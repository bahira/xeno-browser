#!/usr/bin/env python3
"""XENO-Browser v10.0.0 Telemetry, Crash Ring-Buffer, Watchdog & Profile Ops (pure stdlib).

Windows + Linux safe; zero third-party dependencies.

Provides:
  - #83  measure_process_tree_rss, evaluate_memory_budget
  - #84  ColdStartProfiler
  - #90  CrashRingBuffer
  - #91  StructuredJsonLogger
  - #97  export_portable_profile, import_portable_profile
  - #282 UiHeartbeatWatchdog
  - #290 sweep_obsolete_caches
  - #291 diff_profile_configs, merge_profile_configs
"""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import stat
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Set, Tuple, Union

import xeno_security_audit

PROFILE_EXPORT_FORMAT = "XENO_PROFILE_V1"
PROFILE_EXPORT_VERSION = 1
PROFILE_MANIFEST_NAME = "manifest.json"
PROFILE_ARCHIVE_PREFIX = "profile/"

CRASH_SCHEMA = "XENO_CRASH_V1"

MAX_EXPORT_FILES = 10000
MAX_EXPORT_TOTAL_BYTES = 256 * 1024 * 1024
MAX_EXPORT_MEMBER_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_STALL_HISTORY = 100
MAX_LOG_READ_LINES = 5000
MAX_REDACT_DEPTH = 12
MAX_COMPRESSION_RATIO = 200.0

_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_SAFE_LOG_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SAFE_CATEGORY_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,64}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_DRIVE_ABS_RE = re.compile(r"^[A-Za-z]:")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_VM_READ = 0x0010
_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_MINIDUMP_NORMAL = 0x00000000

_ORPHAN_SUFFIXES = (".bak.tmp", ".tmp", ".part")
_CACHE_DIR_NAMES = frozenset({
    "cache",
    "caches",
    "code cache",
    "gpucache",
    "xvm_cache",
    "shader_cache",
    "dawncache",
})
_VAULT_FILENAMES = frozenset({
    "vault.key",
    "passwords.json",
    "passwords.vault",
    "control_auth_cookie",
})
_VAULT_SUFFIXES = (".key", ".pem")
_EXPORT_SKIP_SUFFIXES = (".lock", ".tmp", ".part", ".bak.tmp")

__all__ = [
    "CRASH_SCHEMA",
    "PROFILE_ARCHIVE_PREFIX",
    "PROFILE_EXPORT_FORMAT",
    "PROFILE_EXPORT_VERSION",
    "PROFILE_MANIFEST_NAME",
    "ColdStartProfiler",
    "CrashRingBuffer",
    "StructuredJsonLogger",
    "UiHeartbeatWatchdog",
    "diff_profile_configs",
    "evaluate_memory_budget",
    "export_portable_profile",
    "import_portable_profile",
    "measure_process_tree_rss",
    "merge_profile_configs",
    "sweep_obsolete_caches",
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _is_root_path(path: Path) -> bool:
    s = str(path)
    if not s:
        return True
    if path == path.parent:
        return True
    if path.anchor and path.anchor == s:
        return True
    return len(path.parts) <= 1


def _is_symlink_or_reparse(path: Union[str, os.PathLike[str]]) -> bool:
    p = Path(path)
    try:
        if p.is_symlink() or os.path.islink(p):
            return True
    except OSError:
        return True
    is_junction_fn = getattr(os.path, "isjunction", None)
    if callable(is_junction_fn):
        try:
            if is_junction_fn(p):
                return True
        except OSError:
            return True
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs and (attrs & _REPARSE_ATTR):
        return True
    reparse_tag = getattr(st, "st_reparse_tag", 0)
    if reparse_tag:
        return True
    return False


def _validate_safe_dir(raw_dir: Union[str, os.PathLike[str]], label: str = "directory") -> Path:
    raw_str = os.fspath(raw_dir)
    if not isinstance(raw_str, str) or not raw_str.strip():
        raise ValueError(f"{label} must be a non-empty path")
    if "\x00" in raw_str:
        raise ValueError(f"NUL byte rejected in {label}")
    raw_path = Path(raw_str)
    if ".." in raw_path.parts:
        raise ValueError(f"Path traversal ('..') rejected in {label}: {raw_str!r}")
    if _is_root_path(raw_path):
        raise ValueError(f"Refusing filesystem root as {label}: {raw_str!r}")
    abs_path = Path(os.path.abspath(raw_str))
    if _is_root_path(abs_path):
        raise ValueError(f"Refusing resolved filesystem root as {label}: {abs_path}")

    # Check every existing prefix component for symlinks / NTFS junctions / reparse points.
    # Start at the directory itself and walk up to stop before unrelated OS root links
    # like /var -> /private/var on macOS, while checking the requested path and parent chain.
    if _is_symlink_or_reparse(abs_path):
        raise ValueError(f"Refusing symlink or reparse point as {label}: {abs_path}")
    cur = abs_path
    while True:
        parent = cur.parent
        if parent == cur or _is_root_path(parent):
            break
        if _is_symlink_or_reparse(parent):
            # Allow standard system temp symlinks only if not directly the requested directory?
            # Strict rule: refuse symlink/reparse parents inside user-supplied paths.
            raise ValueError(f"Refusing symlink or reparse point in {label} path: {parent}")
        cur = parent

    resolved = abs_path.resolve(strict=False)
    if _is_root_path(resolved):
        raise ValueError(f"Refusing resolved filesystem root as {label}: {resolved}")
    return abs_path


def _is_within_base(candidate: Path, base: Path) -> bool:
    try:
        candidate.resolve(strict=False).relative_to(base.resolve(strict=False))
        return True
    except ValueError:
        return False


def _redact_obj(value: Any, depth: int = 0) -> Tuple[Any, int]:
    if depth > MAX_REDACT_DEPTH:
        return "<max_depth>", 0
    if isinstance(value, str):
        return xeno_security_audit.redact_secrets(value)
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        total = 0
        for k, v in value.items():
            rk, ck = xeno_security_audit.redact_secrets(str(k))
            rv, cv = _redact_obj(v, depth + 1)
            out[rk] = rv
            total += ck + cv
        return out, total
    if isinstance(value, (list, tuple)):
        items: List[Any] = []
        total = 0
        for item in value:
            ri, ci = _redact_obj(item, depth + 1)
            items.append(ri)
            total += ci
        return items, total
    if isinstance(value, (int, float, bool)) or value is None:
        return value, 0
    return xeno_security_audit.redact_secrets(repr(value))


def _atomic_write_bytes(target: Path, data: bytes, mode: int = 0o600) -> None:
    if _is_symlink_or_reparse(target):
        raise ValueError(f"Refusing to overwrite symlink or reparse point: {target}")
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(parent))
    try:
        try:
            os.chmod(tmp_name, mode)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        if _is_symlink_or_reparse(target):
            raise ValueError(f"Refusing to replace symlink or reparse point: {target}")
        os.replace(tmp_name, str(target))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _deepcopy_jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _deepcopy_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_deepcopy_jsonable(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_deepcopy_jsonable(v) for v in value)
    if isinstance(value, dict):
        return {k: _deepcopy_jsonable(v) for k, v in value.items()}
    return value


# ---------------------------------------------------------------------------
# #83 Process-Tree RSS Measurement & Memory Budget Evaluator
# ---------------------------------------------------------------------------


def _descendant_pids(root_pid: int, ppid_map: Mapping[int, int]) -> List[int]:
    children: Dict[int, List[int]] = {}
    for child, parent in ppid_map.items():
        if child != parent:
            children.setdefault(parent, []).append(child)
    ordered: List[int] = []
    seen: Set[int] = set()
    stack: Deque[int] = deque([root_pid])
    while stack:
        cur = stack.popleft()
        if cur in seen or cur <= 0:
            continue
        seen.add(cur)
        ordered.append(cur)
        for nxt in sorted(children.get(cur, ())):
            if nxt not in seen:
                stack.append(nxt)
    return ordered


def _win32_collect_tree_rss(root_pid: int) -> Tuple[List[int], int, bool]:
    windll_factory = getattr(ctypes, "WinDLL", None)
    if windll_factory is None:
        return [root_pid], 0, False

    try:
        kernel32 = windll_factory("kernel32", use_last_error=True)
    except OSError:
        return [root_pid], 0, False

    psapi: Any = None
    try:
        psapi = windll_factory("psapi", use_last_error=True)
    except OSError:
        psapi = None

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32),
            ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32),
            ("pcPriClassBase", ctypes.c_int32),
            ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_uint32),
            ("PageFaultCount", ctypes.c_uint32),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    ppid_map: Dict[int, int] = {}
    snap = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snap and snap != _INVALID_HANDLE_VALUE:
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                ppid_map[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)

    pids = _descendant_pids(root_pid, ppid_map) if ppid_map else [root_pid]
    get_mem_fn = getattr(psapi, "GetProcessMemoryInfo", None) if psapi is not None else None
    if get_mem_fn is None:
        get_mem_fn = getattr(kernel32, "K32GetProcessMemoryInfo", None)
    if get_mem_fn is None:
        return pids, 0, False

    total_rss = 0
    any_ok = False
    for proc_pid in pids:
        handle = kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ,
            False,
            int(proc_pid),
        )
        if not handle:
            handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(proc_pid))
        if not handle:
            continue
        try:
            pmc = _PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
            if get_mem_fn(handle, ctypes.byref(pmc), pmc.cb):
                total_rss += int(pmc.WorkingSetSize)
                any_ok = True
        finally:
            kernel32.CloseHandle(handle)
    return pids, total_rss, any_ok


def _procfs_collect_tree_rss(root_pid: int, proc_root: str = "/proc") -> Tuple[List[int], int, bool]:
    base = Path(proc_root)
    if not base.is_dir():
        return [root_pid], 0, False

    ppid_map: Dict[int, int] = {}
    rss_map: Dict[int, int] = {}
    try:
        entries = list(os.scandir(base))
    except OSError:
        return [root_pid], 0, False

    for entry in entries:
        if not entry.name.isdigit():
            continue
        cur_pid = int(entry.name)
        status_path = base / entry.name / "status"
        try:
            text = status_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith("PPid:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    ppid_map[cur_pid] = int(parts[1])
            elif line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    rss_map[cur_pid] = int(parts[1]) * 1024

    if root_pid not in rss_map and root_pid not in ppid_map:
        return [root_pid], 0, False

    pids = _descendant_pids(root_pid, ppid_map) if ppid_map else [root_pid]
    total_rss = sum(rss_map.get(p, 0) for p in pids)
    return pids, total_rss, True


def measure_process_tree_rss(pid: Optional[int] = None, xvm_bytes: int = 0) -> Dict[str, Any]:
    """Measure RSS for ``pid`` (default current process) plus descendants and XVM bytes."""
    if pid is None:
        target_pid = os.getpid()
    else:
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise ValueError(f"pid must be a positive integer, got {pid!r}")
        target_pid = pid
    if isinstance(xvm_bytes, bool) or not isinstance(xvm_bytes, int):
        raise ValueError(f"xvm_bytes must be an integer, got {xvm_bytes!r}")
    xvm = max(0, xvm_bytes)

    pids = [target_pid]
    proc_rss = 0
    method = "fallback"

    try:
        if sys.platform == "win32":
            pids, proc_rss, ok = _win32_collect_tree_rss(target_pid)
            if ok:
                method = "win32"
        elif os.path.isdir("/proc"):
            pids, proc_rss, ok = _procfs_collect_tree_rss(target_pid)
            if ok:
                method = "procfs"
    except Exception:
        pids = [target_pid]
        proc_rss = 0
        method = "fallback"

    total = proc_rss + xvm
    return {
        "pid": target_pid,
        "pids": pids,
        "process_count": len(pids),
        "process_rss_bytes": proc_rss,
        "xvm_bytes": xvm,
        "total_rss_bytes": total,
        "rss_mb": round(proc_rss / (1024 * 1024), 3),
        "total_mb": round(total / (1024 * 1024), 3),
        "platform": sys.platform,
        "method": method,
    }


def evaluate_memory_budget(
    rss_bytes: int,
    tab_count: int = 20,
    budget_mb: float = 150.0,
) -> Dict[str, Any]:
    """Evaluate measured RSS bytes against a tab-count memory budget."""
    if isinstance(rss_bytes, bool) or not isinstance(rss_bytes, int) or rss_bytes < 0:
        raise ValueError(f"rss_bytes must be a non-negative integer, got {rss_bytes!r}")
    if isinstance(tab_count, bool) or not isinstance(tab_count, int) or tab_count < 0:
        raise ValueError(f"tab_count must be a non-negative integer, got {tab_count!r}")
    if isinstance(budget_mb, bool) or not isinstance(budget_mb, (int, float)):
        raise ValueError(f"budget_mb must be a positive finite number, got {budget_mb!r}")
    budget_val = float(budget_mb)
    if not math.isfinite(budget_val) or budget_val <= 0.0:
        raise ValueError(f"budget_mb must be a positive finite number, got {budget_mb!r}")

    budget_bytes = int(budget_val * 1024 * 1024)
    rss_mb = rss_bytes / (1024 * 1024)
    headroom_mb = budget_val - rss_mb
    utilization_pct = (rss_mb / budget_val) * 100.0
    per_tab_mb = (rss_mb / tab_count) if tab_count > 0 else rss_mb
    within_budget = rss_bytes <= budget_bytes
    if not within_budget:
        status = "exceeded"
    elif utilization_pct >= 85.0:
        status = "warning"
    else:
        status = "ok"

    return {
        "rss_bytes": rss_bytes,
        "rss_mb": round(rss_mb, 3),
        "budget_mb": round(budget_val, 3),
        "budget_bytes": budget_bytes,
        "tab_count": tab_count,
        "per_tab_mb": round(per_tab_mb, 3),
        "headroom_mb": round(headroom_mb, 3),
        "utilization_pct": round(utilization_pct, 2),
        "within_budget": within_budget,
        "status": status,
    }


# ---------------------------------------------------------------------------
# #84 Cold-Start Profiler
# ---------------------------------------------------------------------------


class ColdStartProfiler:
    """Thread-safe monotonic phase profiler for cold-start timing budgets."""

    def __init__(self, start_ns: Optional[int] = None) -> None:
        self._lock = threading.Lock()
        self._t0_ns: int = time.perf_counter_ns() if start_ns is None else int(start_ns)
        self._last_ns: int = self._t0_ns
        self._phases: List[Dict[str, Any]] = []

    def mark(self, phase: str) -> float:
        name = str(phase or "").strip()
        if not name:
            raise ValueError("phase name must be non-empty")
        now_ns = time.perf_counter_ns()
        with self._lock:
            elapsed_ms = max(0.0, (now_ns - self._t0_ns) / 1_000_000.0)
            delta_ms = max(0.0, (now_ns - self._last_ns) / 1_000_000.0)
            self._last_ns = now_ns
            self._phases.append({
                "phase": name,
                "elapsed_ms": round(elapsed_ms, 3),
                "delta_ms": round(delta_ms, 3),
            })
        return round(elapsed_ms, 3)

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            phases = [dict(p) for p in self._phases]
            if phases:
                total_ms = float(phases[-1]["elapsed_ms"])
            else:
                total_ms = round(max(0.0, (time.perf_counter_ns() - self._t0_ns) / 1_000_000.0), 3)
        phase_deltas = {p["phase"]: p["delta_ms"] for p in phases}
        phase_elapsed = {p["phase"]: p["elapsed_ms"] for p in phases}
        return {
            "total_ms": round(total_ms, 3),
            "phases": phases,
            "phase_deltas_ms": phase_deltas,
            "phase_elapsed_ms": phase_elapsed,
            "phase_count": len(phases),
        }

    def meets_budget(self, budget_ms: float = 400.0) -> bool:
        if isinstance(budget_ms, bool) or not isinstance(budget_ms, (int, float)):
            raise ValueError(f"budget_ms must be a positive finite number, got {budget_ms!r}")
        limit = float(budget_ms)
        if not math.isfinite(limit) or limit <= 0.0:
            raise ValueError(f"budget_ms must be a positive finite number, got {budget_ms!r}")
        return float(self.summary()["total_ms"]) <= limit


# ---------------------------------------------------------------------------
# #90 Crash Ring-Buffer (JSON + guarded Win32 MiniDumpWriteDump)
# ---------------------------------------------------------------------------


def _write_win32_minidump(target: Path, pid: int) -> Dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "path": str(target), "reason": "unsupported_platform"}
    windll_factory = getattr(ctypes, "WinDLL", None)
    if windll_factory is None:
        return {"ok": False, "path": str(target), "reason": "windll_unavailable"}
    if _is_symlink_or_reparse(target):
        return {"ok": False, "path": str(target), "reason": "symlink_refused"}

    try:
        kernel32 = windll_factory("kernel32", use_last_error=True)
        dbghelp = windll_factory("dbghelp", use_last_error=True)
    except OSError as exc:
        return {"ok": False, "path": str(target), "reason": f"dll_load_failed:{exc}"}

    proc_handle = None
    file_obj = None
    try:
        proc_handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ, False, int(pid))
        if not proc_handle:
            return {"ok": False, "path": str(target), "reason": f"open_process_failed:{ctypes.get_last_error()}"}

        import msvcrt

        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
        fd = os.open(str(target), flags, 0o600)
        file_obj = os.fdopen(fd, "wb")
        win_handle = msvcrt.get_osfhandle(file_obj.fileno())
        ok = bool(
            dbghelp.MiniDumpWriteDump(
                proc_handle,
                ctypes.c_uint32(int(pid)),
                ctypes.c_void_p(win_handle),
                ctypes.c_uint32(_MINIDUMP_NORMAL),
                None,
                None,
                None,
            )
        )
        file_obj.flush()
        if not ok:
            return {"ok": False, "path": str(target), "reason": f"minidump_failed:{ctypes.get_last_error()}"}
        return {"ok": True, "path": str(target), "reason": "ok"}
    except Exception as exc:
        return {"ok": False, "path": str(target), "reason": f"exception:{exc}"}
    finally:
        if file_obj is not None:
            try:
                file_obj.close()
            except OSError:
                pass
        if proc_handle:
            try:
                kernel32.CloseHandle(proc_handle)
            except Exception:
                pass


class CrashRingBuffer:
    """Bounded crash report ring-buffer with secret redaction and symlink defense."""

    def __init__(self, dump_dir: Union[str, os.PathLike[str]], max_files: int = 10) -> None:
        if isinstance(max_files, bool) or not isinstance(max_files, int) or max_files < 1:
            raise ValueError(f"max_files must be >= 1, got {max_files!r}")
        self.dump_dir: Path = _validate_safe_dir(dump_dir, "dump_dir")
        self.dump_dir.mkdir(parents=True, exist_ok=True)
        self.max_files = max_files
        self._lock = threading.Lock()
        self._seq = 0

    def _safe_entries(self, suffix: str) -> List[Tuple[int, str, Path]]:
        out: List[Tuple[int, str, Path]] = []
        if not self.dump_dir.is_dir() or _is_symlink_or_reparse(self.dump_dir):
            return out
        try:
            with os.scandir(self.dump_dir) as it:
                for entry in it:
                    if not entry.name.startswith("crash_") or not entry.name.endswith(suffix):
                        continue
                    p = self.dump_dir / entry.name
                    if _is_symlink_or_reparse(p):
                        continue
                    if not _is_within_base(p, self.dump_dir):
                        continue
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    out.append((int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))), entry.name, p))
        except OSError:
            return []
        out.sort(key=lambda item: (item[0], item[1]))
        return out

    def prune(self) -> int:
        """Delete oldest crash reports/dumps so each type stays <= ``max_files``."""
        deleted = 0
        with self._lock:
            for suffix in (".json", ".dmp"):
                entries = self._safe_entries(suffix)
                excess = len(entries) - self.max_files
                if excess <= 0:
                    continue
                for _ts, _name, path in entries[:excess]:
                    if _is_symlink_or_reparse(path) or not _is_within_base(path, self.dump_dir):
                        continue
                    try:
                        os.unlink(path)
                        deleted += 1
                    except OSError:
                        continue
        return deleted

    def write_minidump(
        self,
        output_path: Union[str, os.PathLike[str]],
        pid: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Guarded Windows dbghelp.MiniDumpWriteDump wrapper constrained to ``dump_dir``."""
        raw_out = os.fspath(output_path)
        if not isinstance(raw_out, str) or not raw_out.strip() or "\x00" in raw_out:
            raise ValueError("output_path must be a non-empty valid path")
        cand = Path(raw_out)
        if ".." in cand.parts:
            raise ValueError("Path traversal rejected in minidump output_path")
        target = cand if cand.is_absolute() else (self.dump_dir / cand)
        if not _is_within_base(target, self.dump_dir):
            raise ValueError("minidump output_path must remain inside dump_dir")
        if _is_symlink_or_reparse(target) or _is_symlink_or_reparse(target.parent):
            raise ValueError("Refusing symlink or reparse point for minidump output")
        target_pid = os.getpid() if pid is None else int(pid)
        if target_pid <= 0:
            raise ValueError(f"Invalid pid for minidump: {target_pid}")
        res = _write_win32_minidump(target, target_pid)
        self.prune()
        return res

    def write_crash_report(
        self,
        error: Union[str, BaseException],
        *,
        context: Optional[Mapping[str, Any]] = None,
        category: str = "crash",
        include_minidump: bool = False,
    ) -> Path:
        """Write a redacted JSON crash report and prune the ring buffer to ``max_files``."""
        if _is_symlink_or_reparse(self.dump_dir):
            raise ValueError(f"Refusing symlink or reparse point dump_dir: {self.dump_dir}")
        self.dump_dir.mkdir(parents=True, exist_ok=True)

        if isinstance(error, BaseException):
            error_type = type(error).__name__
            raw_msg = str(error)
            raw_tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))
        else:
            error_type = "Error"
            raw_msg = str(error)
            raw_tb = ""

        clean_msg, c1 = xeno_security_audit.redact_secrets(raw_msg)
        clean_tb, c2 = xeno_security_audit.redact_secrets(raw_tb)
        clean_ctx, c3 = _redact_obj(dict(context) if context else {})
        clean_cat = str(category or "crash").strip()
        if not _SAFE_CATEGORY_RE.match(clean_cat):
            clean_cat = "crash"

        with self._lock:
            self._seq += 1
            seq = self._seq
        ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        stem = f"crash_{ts_slug}_{seq:04d}_{secrets.token_hex(4)}"
        report_path = self.dump_dir / f"{stem}.json"

        report: Dict[str, Any] = {
            "schema": CRASH_SCHEMA,
            "timestamp_utc": _utc_now_iso(),
            "pid": os.getpid(),
            "platform": sys.platform,
            "category": clean_cat,
            "error_type": error_type,
            "message": clean_msg,
            "traceback": clean_tb,
            "redactions": c1 + c2 + c3,
            "context": clean_ctx,
        }

        if include_minidump:
            dmp_path = self.dump_dir / f"{stem}.dmp"
            dmp_res = _write_win32_minidump(dmp_path, os.getpid())
            report["minidump"] = dmp_res

        blob = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _atomic_write_bytes(report_path, blob, mode=0o600)
        self.prune()
        return report_path

    def list_reports(self) -> List[Dict[str, Any]]:
        """List stored crash reports newest-first."""
        with self._lock:
            entries = list(reversed(self._safe_entries(".json")))
        out: List[Dict[str, Any]] = []
        for _ts, name, path in entries:
            try:
                data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, dict):
                    out.append({"filename": name, "path": str(path), **data})
            except (OSError, json.JSONDecodeError):
                continue
        return out


# ---------------------------------------------------------------------------
# #91 Structured Rotating JSONL Logger
# ---------------------------------------------------------------------------


class StructuredJsonLogger:
    """Thread-safe rotating JSONL logger writing UTC timestamp, category, level, payload."""

    def __init__(
        self,
        log_dir: Union[str, os.PathLike[str]],
        filename: str = "xeno_host.jsonl",
        max_bytes: int = 262144,
        max_files: int = 5,
    ) -> None:
        if not isinstance(filename, str) or not _SAFE_LOG_FILENAME_RE.match(filename) or ".." in filename:
            raise ValueError(f"Invalid log filename: {filename!r}")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 128:
            raise ValueError(f"max_bytes must be >= 128, got {max_bytes!r}")
        if isinstance(max_files, bool) or not isinstance(max_files, int) or max_files < 1:
            raise ValueError(f"max_files must be >= 1, got {max_files!r}")

        self.log_dir: Path = _validate_safe_dir(log_dir, "log_dir")
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.filename = filename
        self.log_path: Path = self.log_dir / filename
        self.max_bytes = max_bytes
        self.max_files = max_files
        self._lock = threading.Lock()

    def _rotated_path(self, idx: int) -> Path:
        return self.log_dir / f"{self.filename}.{idx}"

    def _rotate_locked(self) -> None:
        max_backups = self.max_files - 1
        if max_backups <= 0:
            if self.log_path.exists() and not _is_symlink_or_reparse(self.log_path):
                try:
                    os.unlink(self.log_path)
                except OSError:
                    pass
            return

        oldest = self._rotated_path(max_backups)
        if oldest.exists() and not _is_symlink_or_reparse(oldest):
            try:
                os.unlink(oldest)
            except OSError:
                pass

        for idx in range(max_backups - 1, 0, -1):
            src = self._rotated_path(idx)
            dst = self._rotated_path(idx + 1)
            if src.exists() and not _is_symlink_or_reparse(src) and not _is_symlink_or_reparse(dst):
                try:
                    os.replace(str(src), str(dst))
                except OSError:
                    pass

        first = self._rotated_path(1)
        if self.log_path.exists() and not _is_symlink_or_reparse(self.log_path) and not _is_symlink_or_reparse(first):
            try:
                os.replace(str(self.log_path), str(first))
            except OSError:
                pass

    def log(
        self,
        category: str,
        level: str,
        payload: Optional[Mapping[str, Any]] = None,
        *,
        message: str = "",
        redact: bool = True,
    ) -> Dict[str, Any]:
        cat = str(category or "general").strip()
        if not _SAFE_CATEGORY_RE.match(cat):
            cat = "general"
        lvl = str(level or "INFO").strip().upper()
        if not lvl or _CTRL_RE.search(lvl):
            lvl = "INFO"

        msg = str(message or "")
        body: Dict[str, Any] = dict(payload) if payload else {}
        if redact:
            msg, _ = xeno_security_audit.redact_secrets(msg)
            body, _ = _redact_obj(body)

        record: Dict[str, Any] = {
            "ts": _utc_now_iso(),
            "category": cat,
            "level": lvl,
            "payload": body,
        }
        if msg:
            record["message"] = msg
        line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

        with self._lock:
            if _is_symlink_or_reparse(self.log_dir) or _is_symlink_or_reparse(self.log_path):
                raise ValueError(f"Refusing symlink or reparse point log path: {self.log_path}")
            self.log_dir.mkdir(parents=True, exist_ok=True)
            try:
                cur_size = os.lstat(self.log_path).st_size
            except FileNotFoundError:
                cur_size = 0
            if cur_size > 0 and (cur_size + len(line) > self.max_bytes):
                self._rotate_locked()

            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            fd = os.open(str(self.log_path), flags, 0o600)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
        return record

    def info(self, category: str, payload: Optional[Mapping[str, Any]] = None, *, message: str = "") -> Dict[str, Any]:
        return self.log(category, "INFO", payload, message=message)

    def warning(self, category: str, payload: Optional[Mapping[str, Any]] = None, *, message: str = "") -> Dict[str, Any]:
        return self.log(category, "WARNING", payload, message=message)

    def error(self, category: str, payload: Optional[Mapping[str, Any]] = None, *, message: str = "") -> Dict[str, Any]:
        return self.log(category, "ERROR", payload, message=message)

    def read_recent(self, limit: int = 100) -> List[Dict[str, Any]]:
        cap = max(1, min(MAX_LOG_READ_LINES, int(limit)))
        files: List[Path] = []
        with self._lock:
            for idx in range(self.max_files - 1, 0, -1):
                rp = self._rotated_path(idx)
                if rp.is_file() and not _is_symlink_or_reparse(rp):
                    files.append(rp)
            if self.log_path.is_file() and not _is_symlink_or_reparse(self.log_path):
                files.append(self.log_path)

            records: Deque[Dict[str, Any]] = deque(maxlen=cap)
            for path in files:
                try:
                    with path.open("r", encoding="utf-8", errors="replace") as fh:
                        for raw in fh:
                            s = raw.strip()
                            if not s:
                                continue
                            try:
                                parsed = json.loads(s)
                            except json.JSONDecodeError:
                                continue
                            if isinstance(parsed, dict):
                                records.append(parsed)
                except OSError:
                    continue
        return list(records)


# ---------------------------------------------------------------------------
# #282 UI Heartbeat Watchdog
# ---------------------------------------------------------------------------


class UiHeartbeatWatchdog:
    """Thread-safe daemon watchdog detecting UI event-loop stalls."""

    def __init__(
        self,
        stall_threshold_ms: float = 500.0,
        poll_interval_ms: float = 100.0,
        *,
        on_stall: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        if isinstance(stall_threshold_ms, bool) or not isinstance(stall_threshold_ms, (int, float)):
            raise ValueError("stall_threshold_ms must be a positive finite number")
        if isinstance(poll_interval_ms, bool) or not isinstance(poll_interval_ms, (int, float)):
            raise ValueError("poll_interval_ms must be a positive finite number")
        st_ms = float(stall_threshold_ms)
        pi_ms = float(poll_interval_ms)
        if not math.isfinite(st_ms) or st_ms <= 0.0:
            raise ValueError("stall_threshold_ms must be > 0")
        if not math.isfinite(pi_ms) or pi_ms <= 0.0:
            raise ValueError("poll_interval_ms must be > 0")

        self.stall_threshold_ms = st_ms
        self.poll_interval_ms = pi_ms
        self._on_stall = on_stall
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_beat_ns = time.perf_counter_ns()
        self._stall_active = False
        self._stalls: Deque[Dict[str, Any]] = deque(maxlen=MAX_STALL_HISTORY)

    def beat(self) -> None:
        now_ns = time.perf_counter_ns()
        with self._lock:
            if self._stall_active and self._stalls:
                self._stalls[-1]["recovered_ms"] = round(max(0.0, (now_ns - self._last_beat_ns) / 1_000_000.0), 3)
            self._last_beat_ns = now_ns
            self._stall_active = False

    def _run(self) -> None:
        interval_s = self.poll_interval_ms / 1000.0
        while not self._stop_event.wait(interval_s):
            now_ns = time.perf_counter_ns()
            event: Optional[Dict[str, Any]] = None
            with self._lock:
                elapsed_ms = (now_ns - self._last_beat_ns) / 1_000_000.0
                if elapsed_ms >= self.stall_threshold_ms:
                    if not self._stall_active:
                        self._stall_active = True
                        event = {
                            "detected_ts": _utc_now_iso(),
                            "elapsed_ms": round(elapsed_ms, 3),
                            "threshold_ms": self.stall_threshold_ms,
                            "recovered_ms": None,
                        }
                        self._stalls.append(event)
                    elif self._stalls:
                        self._stalls[-1]["elapsed_ms"] = round(elapsed_ms, 3)
            if event is not None and self._on_stall is not None:
                try:
                    self._on_stall(dict(event))
                except Exception:
                    pass

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._last_beat_ns = time.perf_counter_ns()
            self._stall_active = False
            thread = threading.Thread(target=self._run, name="xeno-ui-watchdog", daemon=True)
            self._thread = thread
            thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.05, float(timeout)))

    def get_stalls(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._stalls]

    def __enter__(self) -> "UiHeartbeatWatchdog":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# #290 Obsolete Cache & Orphan Temp Sweeper
# ---------------------------------------------------------------------------


def sweep_obsolete_caches(
    profile_dir: Union[str, os.PathLike[str]],
    max_age_hours: float = 24.0,
    *,
    dry_run: bool = False,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Safely sweep orphan temp files and stale cache shards without following symlinks."""
    if isinstance(max_age_hours, bool) or not isinstance(max_age_hours, (int, float)):
        raise ValueError("max_age_hours must be a non-negative finite number")
    age_h = float(max_age_hours)
    if not math.isfinite(age_h) or age_h < 0.0:
        raise ValueError("max_age_hours must be >= 0")

    base = _validate_safe_dir(profile_dir, "profile_dir")
    if not base.is_dir():
        return {
            "profile_dir": str(base),
            "removed_files": [],
            "removed_count": 0,
            "reclaimed_bytes": 0,
            "skipped_links": 0,
            "errors": [],
            "dry_run": bool(dry_run),
        }

    ref_now = time.time() if now is None else float(now)
    cutoff_s = age_h * 3600.0
    removed_files: List[str] = []
    reclaimed_bytes = 0
    skipped_links = 0
    errors: List[str] = []

    stack: List[Tuple[Path, bool]] = [(base, False)]
    while stack:
        cur_dir, in_cache = stack.pop()
        if _is_symlink_or_reparse(cur_dir) or not _is_within_base(cur_dir, base):
            skipped_links += 1
            continue
        try:
            with os.scandir(cur_dir) as it:
                entries = list(it)
        except OSError as exc:
            errors.append(f"{cur_dir}: {exc}")
            continue

        for entry in entries:
            child = cur_dir / entry.name
            if _is_symlink_or_reparse(child):
                skipped_links += 1
                continue
            if not _is_within_base(child, base):
                skipped_links += 1
                continue
            try:
                st = os.lstat(child)
            except OSError as exc:
                errors.append(f"{child}: {exc}")
                continue
            if stat.S_ISDIR(st.st_mode):
                child_in_cache = in_cache or (entry.name.lower() in _CACHE_DIR_NAMES)
                stack.append((child, child_in_cache))
                continue
            if not stat.S_ISREG(st.st_mode):
                continue

            low_name = entry.name.lower()
            is_orphan_tmp = any(low_name.endswith(sfx) for sfx in _ORPHAN_SUFFIXES)
            is_stale_cache = in_cache and not low_name.endswith(".lock") and low_name not in _VAULT_FILENAMES
            if not (is_orphan_tmp or is_stale_cache):
                continue
            age_s = ref_now - float(st.st_mtime)
            if age_s < cutoff_s:
                continue

            size = int(st.st_size)
            rel = child.relative_to(base).as_posix()
            if dry_run:
                removed_files.append(rel)
                reclaimed_bytes += size
                continue
            try:
                if _is_symlink_or_reparse(child):
                    skipped_links += 1
                    continue
                os.unlink(child)
                removed_files.append(rel)
                reclaimed_bytes += size
            except OSError as exc:
                errors.append(f"{child}: {exc}")

    removed_files.sort()
    return {
        "profile_dir": str(base),
        "removed_files": removed_files,
        "removed_count": len(removed_files),
        "reclaimed_bytes": reclaimed_bytes,
        "skipped_links": skipped_links,
        "errors": errors,
        "dry_run": bool(dry_run),
    }


# ---------------------------------------------------------------------------
# #291 Profile Config Diff & Deterministic Merge
# ---------------------------------------------------------------------------


def _diff_recursive(
    left: Mapping[str, Any],
    right: Mapping[str, Any],
    prefix: str,
    added: Dict[str, Any],
    removed: Dict[str, Any],
    changed: Dict[str, Dict[str, Any]],
) -> int:
    unchanged = 0
    all_keys = sorted(set(left.keys()) | set(right.keys()), key=str)
    for key in all_keys:
        full_key = f"{prefix}.{key}" if prefix else str(key)
        in_l = key in left
        in_r = key in right
        if not in_l and in_r:
            added[full_key] = _deepcopy_jsonable(right[key])
        elif in_l and not in_r:
            removed[full_key] = _deepcopy_jsonable(left[key])
        else:
            lv = left[key]
            rv = right[key]
            if isinstance(lv, Mapping) and isinstance(rv, Mapping):
                unchanged += _diff_recursive(lv, rv, full_key, added, removed, changed)
            elif lv == rv and type(lv) is type(rv):
                unchanged += 1
            else:
                changed[full_key] = {
                    "left": _deepcopy_jsonable(lv),
                    "right": _deepcopy_jsonable(rv),
                }
    return unchanged


def diff_profile_configs(left: Mapping[str, Any], right: Mapping[str, Any]) -> Dict[str, Any]:
    """Compute structured recursive diff of added, removed, and changed config keys."""
    if not isinstance(left, Mapping) or not isinstance(right, Mapping):
        raise ValueError("left and right configs must be mappings")
    added: Dict[str, Any] = {}
    removed: Dict[str, Any] = {}
    changed: Dict[str, Dict[str, Any]] = {}
    unchanged_count = _diff_recursive(left, right, "", added, removed, changed)
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged_count": unchanged_count,
    }


def merge_profile_configs(
    base: Mapping[str, Any],
    overlay: Mapping[str, Any],
    prefer: str = "overlay",
) -> Dict[str, Any]:
    """Deterministically deep-merge ``base`` and ``overlay`` mappings without mutation."""
    if not isinstance(base, Mapping) or not isinstance(overlay, Mapping):
        raise ValueError("base and overlay configs must be mappings")
    if prefer not in ("overlay", "base"):
        raise ValueError(f"prefer must be 'overlay' or 'base', got {prefer!r}")

    merged: Dict[str, Any] = {}
    all_keys = sorted(set(base.keys()) | set(overlay.keys()), key=str)
    for key in all_keys:
        if key in base and key not in overlay:
            merged[key] = _deepcopy_jsonable(base[key])
        elif key in overlay and key not in base:
            merged[key] = _deepcopy_jsonable(overlay[key])
        else:
            bv = base[key]
            ov = overlay[key]
            if isinstance(bv, Mapping) and isinstance(ov, Mapping):
                merged[key] = merge_profile_configs(bv, ov, prefer=prefer)
            elif prefer == "overlay":
                merged[key] = _deepcopy_jsonable(ov)
            else:
                merged[key] = _deepcopy_jsonable(bv)
    return merged


# ---------------------------------------------------------------------------
# #97 Portable Profile Export / Import (XENO_PROFILE_V1)
# ---------------------------------------------------------------------------


def _is_safe_rel_posix(rel: str) -> bool:
    if not isinstance(rel, str) or not rel:
        return False
    if "\\" in rel or "\x00" in rel or _CTRL_RE.search(rel):
        return False
    if rel.startswith("/") or _DRIVE_ABS_RE.match(rel):
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return True


def _should_exclude_from_export(rel_posix: str, include_vault: bool) -> bool:
    low = rel_posix.lower()
    base = low.rsplit("/", 1)[-1]
    if any(base.endswith(sfx) for sfx in _EXPORT_SKIP_SUFFIXES):
        return True
    if not include_vault:
        if base in _VAULT_FILENAMES or base.startswith("password_vault") or base.startswith("cookie"):
            if base in _VAULT_FILENAMES or base.startswith("password_vault") or "/tor/" in f"/{low}":
                return True
        if any(base.endswith(sfx) for sfx in _VAULT_SUFFIXES):
            return True
    return False


def _validate_zip_info(info: zipfile.ZipInfo) -> None:
    name = info.filename
    if "\\" in name or "\x00" in name or _CTRL_RE.search(name):
        raise ValueError(f"Unsafe zip member name rejected: {name!r}")
    if name.startswith("/") or _DRIVE_ABS_RE.match(name):
        raise ValueError(f"Absolute zip member path rejected: {name!r}")
    parts = [p for p in name.split("/") if p]
    if any(p == ".." for p in parts):
        raise ValueError(f"ZipSlip traversal rejected: {name!r}")
    unix_mode = (info.external_attr >> 16) & 0o170000
    if unix_mode == stat.S_IFLNK:
        raise ValueError(f"Symlink zip member rejected: {name!r}")
    if info.flag_bits & 0x1:
        raise ValueError(f"Encrypted zip member rejected: {name!r}")


def _sha256_file_stream(path: Path) -> Tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def export_portable_profile(
    profile_dir: Union[str, os.PathLike[str]],
    zip_path: Union[str, os.PathLike[str]],
    include_vault: bool = False,
) -> Dict[str, Any]:
    """Export ``profile_dir`` to a versioned ``XENO_PROFILE_V1`` zip archive with SHA-256 manifest."""
    base = _validate_safe_dir(profile_dir, "profile_dir")
    if not base.is_dir():
        raise FileNotFoundError(f"profile_dir does not exist: {base}")

    raw_zip = os.fspath(zip_path)
    if not isinstance(raw_zip, str) or not raw_zip.strip() or "\x00" in raw_zip:
        raise ValueError("zip_path must be a non-empty valid path")
    zp = Path(os.path.abspath(raw_zip))
    if ".." in Path(raw_zip).parts:
        raise ValueError("Path traversal rejected in zip_path")
    if _is_root_path(zp) or _is_symlink_or_reparse(zp):
        raise ValueError(f"Refusing unsafe zip_path: {zp}")
    _validate_safe_dir(zp.parent, "zip_path parent")
    zp.parent.mkdir(parents=True, exist_ok=True)
    resolved_zip = zp.resolve(strict=False)

    manifest_files: List[Dict[str, Any]] = []
    export_items: List[Tuple[Path, str]] = []
    total_bytes = 0
    skipped_links = 0

    stack: List[Path] = [base]
    while stack:
        cur_dir = stack.pop()
        if _is_symlink_or_reparse(cur_dir) or not _is_within_base(cur_dir, base):
            skipped_links += 1
            continue
        with os.scandir(cur_dir) as it:
            entries = sorted(it, key=lambda e: e.name)
        for entry in entries:
            child = cur_dir / entry.name
            if _is_symlink_or_reparse(child) or not _is_within_base(child, base):
                skipped_links += 1
                continue
            try:
                st = os.lstat(child)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                stack.append(child)
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if child.resolve(strict=False) == resolved_zip:
                continue
            rel = child.relative_to(base).as_posix()
            if not _is_safe_rel_posix(rel):
                continue
            if _should_exclude_from_export(rel, include_vault=bool(include_vault)):
                continue
            if len(export_items) >= MAX_EXPORT_FILES:
                raise ValueError(f"Profile exceeds MAX_EXPORT_FILES ({MAX_EXPORT_FILES})")
            if st.st_size > MAX_EXPORT_MEMBER_BYTES:
                raise ValueError(f"File exceeds MAX_EXPORT_MEMBER_BYTES: {rel}")
            sha_hex, fsize = _sha256_file_stream(child)
            total_bytes += fsize
            if total_bytes > MAX_EXPORT_TOTAL_BYTES:
                raise ValueError(f"Profile exceeds MAX_EXPORT_TOTAL_BYTES ({MAX_EXPORT_TOTAL_BYTES})")
            export_items.append((child, rel))
            manifest_files.append({"path": rel, "size": fsize, "sha256": sha_hex})

    manifest_files.sort(key=lambda r: r["path"])
    export_items.sort(key=lambda pair: pair[1])
    manifest = {
        "format": PROFILE_EXPORT_FORMAT,
        "version": PROFILE_EXPORT_VERSION,
        "created_utc": _utc_now_iso(),
        "include_vault": bool(include_vault),
        "files": manifest_files,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")

    fd, tmp_zip = tempfile.mkstemp(prefix=".xeno_profile_", suffix=".tmp", dir=str(zp.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PROFILE_MANIFEST_NAME, manifest_bytes)
            for src_path, rel in export_items:
                zf.write(str(src_path), arcname=f"{PROFILE_ARCHIVE_PREFIX}{rel}")
        if _is_symlink_or_reparse(zp):
            raise ValueError(f"Refusing to overwrite symlink zip_path: {zp}")
        os.replace(tmp_zip, str(zp))
    except Exception:
        try:
            os.unlink(tmp_zip)
        except OSError:
            pass
        raise

    return {
        "format": PROFILE_EXPORT_FORMAT,
        "version": PROFILE_EXPORT_VERSION,
        "zip_path": str(zp),
        "file_count": len(manifest_files),
        "total_bytes": total_bytes,
        "include_vault": bool(include_vault),
        "skipped_links": skipped_links,
    }


def import_portable_profile(
    zip_path: Union[str, os.PathLike[str]],
    target_dir: Union[str, os.PathLike[str]],
) -> Dict[str, Any]:
    """Validate and import a ``XENO_PROFILE_V1`` archive with strict SHA-256 and ZipSlip defense."""
    raw_zip = os.fspath(zip_path)
    if not isinstance(raw_zip, str) or not raw_zip.strip() or "\x00" in raw_zip:
        raise ValueError("zip_path must be a non-empty valid path")
    zp = Path(os.path.abspath(raw_zip))
    if _is_symlink_or_reparse(zp):
        raise ValueError(f"Refusing symlink or reparse point zip_path: {zp}")
    if not zp.is_file():
        raise FileNotFoundError(f"zip_path does not exist: {zp}")

    dest = _validate_safe_dir(target_dir, "target_dir")

    with zipfile.ZipFile(str(zp), mode="r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_EXPORT_FILES + 1:
            raise ValueError("Archive exceeds maximum entry count")

        seen_names: Set[str] = set()
        manifest_info: Optional[zipfile.ZipInfo] = None
        payload_infos: Dict[str, zipfile.ZipInfo] = {}
        total_declared = 0

        for info in infos:
            _validate_zip_info(info)
            if info.is_dir():
                continue
            name = info.filename
            if name in seen_names:
                raise ValueError(f"Duplicate zip member rejected: {name!r}")
            seen_names.add(name)

            if name == PROFILE_MANIFEST_NAME:
                if info.file_size > MAX_MANIFEST_BYTES:
                    raise ValueError("Manifest exceeds size limit")
                manifest_info = info
                continue

            if not name.startswith(PROFILE_ARCHIVE_PREFIX):
                raise ValueError(f"Unexpected zip member outside '{PROFILE_ARCHIVE_PREFIX}': {name!r}")
            rel = name[len(PROFILE_ARCHIVE_PREFIX) :]
            if not _is_safe_rel_posix(rel):
                raise ValueError(f"Unsafe profile relative path in archive: {rel!r}")
            if info.file_size > MAX_EXPORT_MEMBER_BYTES:
                raise ValueError(f"Archive member exceeds size limit: {rel}")
            if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_COMPRESSION_RATIO:
                raise ValueError(f"Suspicious compression ratio (zip bomb guard): {rel}")
            total_declared += info.file_size
            if total_declared > MAX_EXPORT_TOTAL_BYTES:
                raise ValueError("Archive uncompressed size exceeds limit")
            payload_infos[rel] = info

        if manifest_info is None:
            raise ValueError(f"Missing {PROFILE_MANIFEST_NAME} in profile archive")

        manifest_raw = zf.read(manifest_info)
        if len(manifest_raw) > MAX_MANIFEST_BYTES:
            raise ValueError("Manifest content exceeds size limit")
        try:
            manifest = json.loads(manifest_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid manifest JSON: {exc}") from exc

        if not isinstance(manifest, dict):
            raise ValueError("Manifest must be a JSON object")
        if manifest.get("format") != PROFILE_EXPORT_FORMAT or manifest.get("version") != PROFILE_EXPORT_VERSION:
            raise ValueError(
                f"Unsupported profile archive format: {manifest.get('format')!r} v{manifest.get('version')!r}"
            )
        raw_files = manifest.get("files")
        if not isinstance(raw_files, list) or len(raw_files) > MAX_EXPORT_FILES:
            raise ValueError("Invalid manifest 'files' list")

        expected_entries: Dict[str, Tuple[int, str]] = {}
        for entry in raw_files:
            if not isinstance(entry, dict):
                raise ValueError("Invalid manifest file entry")
            m_rel = entry.get("path")
            size = entry.get("size")
            sha_hex = entry.get("sha256")
            if not isinstance(m_rel, str) or not _is_safe_rel_posix(m_rel):
                raise ValueError(f"Invalid manifest file path: {m_rel!r}")
            if m_rel in expected_entries:
                raise ValueError(f"Duplicate manifest file path: {m_rel!r}")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > MAX_EXPORT_MEMBER_BYTES:
                raise ValueError(f"Invalid manifest file size for {m_rel!r}")
            if not isinstance(sha_hex, str) or not _HEX64_RE.match(sha_hex.lower()):
                raise ValueError(f"Invalid manifest SHA-256 for {m_rel!r}")
            expected_entries[m_rel] = (size, sha_hex.lower())

        if set(expected_entries.keys()) != set(payload_infos.keys()):
            missing = sorted(set(expected_entries.keys()) - set(payload_infos.keys()))
            extra = sorted(set(payload_infos.keys()) - set(expected_entries.keys()))
            raise ValueError(f"Archive/manifest mismatch (missing={missing[:5]}, extra={extra[:5]})")

        # Two-phase staging: stream, hash-verify, and write every member before committing to target_dir.
        dest.mkdir(parents=True, exist_ok=True)
        staging_dir = Path(tempfile.mkdtemp(prefix=".xeno_import_", dir=str(dest.parent)))
        verified_paths: List[Tuple[Path, str]] = []
        total_bytes = 0
        try:
            for rel in sorted(expected_entries.keys()):
                exp_size, exp_sha = expected_entries[rel]
                info = payload_infos[rel]
                staged_file = staging_dir / Path(*rel.split("/"))
                if not _is_within_base(staged_file, staging_dir):
                    raise ValueError(f"Staging traversal rejected: {rel!r}")
                staged_file.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                actual_size = 0
                with zf.open(info, mode="r") as src, staged_file.open("wb") as out:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        actual_size += len(chunk)
                        if actual_size > exp_size or actual_size > MAX_EXPORT_MEMBER_BYTES:
                            raise ValueError(f"Member size exceeded manifest declaration: {rel}")
                        digest.update(chunk)
                        out.write(chunk)
                if actual_size != exp_size:
                    raise ValueError(f"Size mismatch for {rel}: got {actual_size}, expected {exp_size}")
                actual_sha = digest.hexdigest()
                if not hmac.compare_digest(actual_sha.encode("ascii"), exp_sha.encode("ascii")):
                    raise ValueError(f"SHA-256 mismatch for {rel}")
                verified_paths.append((staged_file, rel))
                total_bytes += actual_size

            # Verify no target path or intermediate dir inside target_dir is a symlink/reparse point.
            for _staged, rel in verified_paths:
                final_path = dest / Path(*rel.split("/"))
                if not _is_within_base(final_path, dest):
                    raise ValueError(f"Target traversal rejected: {rel!r}")
                cur = final_path
                while cur != dest:
                    if _is_symlink_or_reparse(cur):
                        raise ValueError(f"Refusing symlink/reparse point at target: {cur}")
                    cur = cur.parent

            for staged_file, rel in verified_paths:
                final_path = dest / Path(*rel.split("/"))
                final_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(str(staged_file), str(final_path))
        finally:
            if staging_dir.exists():
                for root_s, dirs_s, files_s in os.walk(str(staging_dir), topdown=False, followlinks=False):
                    for fn in files_s:
                        try:
                            os.unlink(os.path.join(root_s, fn))
                        except OSError:
                            pass
                    for dn in dirs_s:
                        try:
                            os.rmdir(os.path.join(root_s, dn))
                        except OSError:
                            pass
                try:
                    os.rmdir(str(staging_dir))
                except OSError:
                    pass

    return {
        "format": PROFILE_EXPORT_FORMAT,
        "version": PROFILE_EXPORT_VERSION,
        "target_dir": str(dest),
        "imported_files": len(verified_paths),
        "total_bytes": total_bytes,
        "include_vault": bool(manifest.get("include_vault", False)),
        "files": [rel for _s, rel in verified_paths],
    }
