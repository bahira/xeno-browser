#!/usr/bin/env python3
"""Automated GUI & DPI verification harness for XENO-Browser v9.0 (#92 / #285).

Checks:
  1. DPI scaling layout math across 100%, 125%, 150%, 175%, 200%:
     tab heights, toolbar rects, min window bounds, monotonicity, zero overlaps,
     and zero negative dimensions.
  2. Process GDI/USER handle leak guard via Win32 ``GetGuiResources`` (gracefully
     skipped on non-Windows platforms).
  3. Optional ``xeno-shell.exe --doctor`` and ``--smoke-gui`` execution when
     ``--shell-path`` is passed, parsing any reported GDI/USER handle counts.
  4. Always cleans up temporary directories/files created during verification.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

DPI_SCALES: Tuple[float, ...] = (1.0, 1.25, 1.5, 1.75, 2.0)

BASE_TAB_H = 36
BASE_NAV_H = 44
BASE_BM_H = 38
BASE_LOAD_H = 2
BASE_MIN_WIN_W = 900
BASE_MIN_WIN_H = 580
BASE_PAD_LEFT = 8
BASE_PAD_RIGHT = 8
BASE_LEFT_BTN_WIDTHS: Tuple[int, ...] = (36, 36, 36)
BASE_RIGHT_BTN_WIDTHS: Tuple[int, ...] = (36, 36, 36, 36)
BASE_MIN_URL_W = 140
BASE_TAB_MIN_W = 92
BASE_TAB_MAX_W = 216
BASE_TAB_PIN_W = 58
BASE_TAB_GAP = 3

GR_GDIOBJECTS = 0
GR_USEROBJECTS = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_GDI_METRIC_RE = re.compile(r"(?i)\bgdi(?:_objects|\s+objects|\s+handles)?\s*[:=]\s*(\d+)\b")
_USER_METRIC_RE = re.compile(r"(?i)\buser(?:_objects|\s+objects|\s+handles)?\s*[:=]\s*(\d+)\b")


def px(value: int, scale: float) -> int:
    """Scale a logical pixel value matching ``xeno_native_host.px``."""
    return int(round(value * scale))


def _compute_nav_rects(client_width: int, scale: float) -> List[Dict[str, int]]:
    pad_l = px(BASE_PAD_LEFT, scale)
    pad_r = px(BASE_PAD_RIGHT, scale)
    left_ws = [px(w, scale) for w in BASE_LEFT_BTN_WIDTHS]
    right_ws = [px(w, scale) for w in BASE_RIGHT_BTN_WIDTHS]
    nav_h = px(BASE_NAV_H, scale)
    w_left = sum(left_ws)
    w_right = sum(right_ws)
    avail = int(client_width) - pad_l - pad_r
    min_url = px(BASE_MIN_URL_W, scale)
    url_w = max(min_url, avail - w_left - w_right)

    rects: List[Dict[str, int]] = []
    x = pad_l
    for idx, w in enumerate(left_ws):
        rects.append({"id": idx, "x": x, "y": 0, "w": w, "h": nav_h})
        x += w
    url_x = x
    rects.append({"id": 100, "x": url_x, "y": 0, "w": url_w, "h": nav_h})
    xr = int(client_width) - pad_r - w_right
    for idx, w in enumerate(right_ws):
        rects.append({"id": 200 + idx, "x": xr, "y": 0, "w": w, "h": nav_h})
        xr += w
    return rects


def _compute_tab_rects(client_width: int, scale: float, tab_h: int) -> List[Dict[str, int]]:
    # Sample mix: 1 pinned tab + 3 normal tabs matching chrome tab-bar geometry.
    pinned_flags = (True, False, False, False)
    min_w = px(BASE_TAB_MIN_W, scale)
    max_w = px(BASE_TAB_MAX_W, scale)
    pin_w = px(BASE_TAB_PIN_W, scale)
    gap = px(BASE_TAB_GAP, scale)
    n_pinned = sum(1 for p in pinned_flags if p)
    n_normal = len(pinned_flags) - n_pinned
    gaps_total = max(0, len(pinned_flags) - 1) * gap
    rem = max(0, int(client_width) - n_pinned * pin_w - gaps_total)
    raw_w = rem // n_normal if n_normal > 0 else 0
    norm_w = max(min_w, min(max_w, raw_w))

    rects: List[Dict[str, int]] = []
    x = 0
    for idx, is_pinned in enumerate(pinned_flags):
        w = pin_w if is_pinned else norm_w
        rects.append({"id": idx, "x": x, "y": 0, "w": w, "h": tab_h})
        x += w + gap
    return rects


def _has_horizontal_overlap(rects: Sequence[Mapping[str, int]]) -> Optional[str]:
    ordered = sorted(rects, key=lambda r: (int(r["x"]), int(r["w"])))
    for prev, cur in zip(ordered, ordered[1:]):
        prev_end = int(prev["x"]) + int(prev["w"])
        cur_start = int(cur["x"])
        if prev_end > cur_start:
            return f"rect {prev.get('id')} end={prev_end} overlaps rect {cur.get('id')} start={cur_start}"
    return None


def compute_dpi_layout_snapshot(
    scale: float,
    *,
    logical_viewport_w: int = 1280,
    logical_viewport_h: int = 720,
    top_tabs_visible: bool = True,
    bm_visible: bool = True,
) -> Dict[str, Any]:
    """Compute and validate scaled layout metrics for a single DPI factor."""
    if scale <= 0:
        raise ValueError(f"DPI scale must be positive, got {scale!r}")
    tab_h = px(BASE_TAB_H, scale)
    nav_h = px(BASE_NAV_H, scale)
    bm_h = px(BASE_BM_H, scale)
    load_h = px(BASE_LOAD_H, scale)
    top_panel_h = (tab_h if top_tabs_visible else 0) + nav_h + (bm_h if bm_visible else 0) + load_h
    min_win_w = px(BASE_MIN_WIN_W, scale)
    min_win_h = px(BASE_MIN_WIN_H, scale)
    viewport_w = px(logical_viewport_w, scale)
    viewport_h = px(logical_viewport_h, scale)

    nav_rects = _compute_nav_rects(viewport_w, scale)
    tab_rects = _compute_tab_rects(viewport_w, scale, tab_h)

    errors: List[str] = []
    for name, val in (
        ("tab_h", tab_h),
        ("nav_h", nav_h),
        ("bm_h", bm_h),
        ("load_h", load_h),
        ("top_panel_h", top_panel_h),
        ("min_win_w", min_win_w),
        ("min_win_h", min_win_h),
    ):
        if val <= 0:
            errors.append(f"{name} must be > 0, got {val}")

    if top_panel_h >= min_win_h:
        errors.append(f"top_panel_h={top_panel_h} must be < min_win_h={min_win_h}")
    if top_panel_h >= viewport_h:
        errors.append(f"top_panel_h={top_panel_h} must be < viewport_h={viewport_h}")

    for group_name, rects in (("toolbar", nav_rects), ("tab_strip", tab_rects)):
        for r in rects:
            if r["x"] < 0 or r["y"] < 0 or r["w"] <= 0 or r["h"] <= 0:
                errors.append(f"invalid {group_name} rect: {r}")
            if r["x"] + r["w"] > viewport_w:
                errors.append(f"{group_name} rect exceeds viewport_w={viewport_w}: {r}")
        overlap = _has_horizontal_overlap(rects)
        if overlap:
            errors.append(f"{group_name} overlap: {overlap}")

    # Verify minimum window width still fits toolbar controls + min URL box.
    min_nav_rects = _compute_nav_rects(min_win_w, scale)
    min_overlap = _has_horizontal_overlap(min_nav_rects)
    if min_overlap:
        errors.append(f"min_window toolbar overlap: {min_overlap}")

    return {
        "scale": float(scale),
        "percent": int(round(scale * 100)),
        "tab_h": tab_h,
        "nav_h": nav_h,
        "bm_h": bm_h,
        "load_h": load_h,
        "top_panel_h": top_panel_h,
        "min_win_w": min_win_w,
        "min_win_h": min_win_h,
        "viewport_w": viewport_w,
        "viewport_h": viewport_h,
        "toolbar_rects": nav_rects,
        "tab_rects": tab_rects,
        "ok": not errors,
        "errors": errors,
    }


def verify_dpi_scaling_matrix(scales: Sequence[float] = DPI_SCALES) -> Dict[str, Any]:
    """Validate layout math across all target DPI scales (100%..200%)."""
    snapshots: List[Dict[str, Any]] = []
    errors: List[str] = []
    sorted_scales = sorted(float(s) for s in scales)
    if not sorted_scales:
        return {"ok": False, "scales": [], "snapshots": [], "errors": ["No DPI scales specified"]}

    for s in sorted_scales:
        snap = compute_dpi_layout_snapshot(s)
        snapshots.append(snap)
        if not snap["ok"]:
            errors.extend(f"{snap['percent']}%: {err}" for err in snap["errors"])

    for prev, cur in zip(snapshots, snapshots[1:]):
        for metric in ("tab_h", "nav_h", "top_panel_h", "min_win_w", "min_win_h"):
            if cur[metric] < prev[metric]:
                errors.append(
                    f"non-monotonic {metric}: {prev['percent']}%={prev[metric]} > {cur['percent']}%={cur[metric]}"
                )
        if cur["scale"] > prev["scale"] and cur["min_win_w"] <= prev["min_win_w"]:
            errors.append(
                f"min_win_w did not grow from {prev['percent']}% to {cur['percent']}%"
            )

    return {
        "ok": not errors,
        "scales": [s["percent"] for s in snapshots],
        "snapshots": snapshots,
        "errors": errors,
    }


def get_process_gui_resources(pid: Optional[int] = None) -> Dict[str, Any]:
    """Query Win32 GDI/USER handle counts via ``GetGuiResources``; skip cleanly elsewhere."""
    if sys.platform != "win32":
        return {
            "gdi_objects": 0,
            "user_objects": 0,
            "supported": False,
            "platform": sys.platform,
            "error": "GetGuiResources is only supported on Windows",
        }
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return {
            "gdi_objects": 0,
            "user_objects": 0,
            "supported": False,
            "platform": sys.platform,
            "error": "ctypes.windll unavailable",
        }
    handle: Any = None
    owns_handle = False
    try:
        kernel32 = windll.kernel32
        user32 = windll.user32
        user32.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetGuiResources.restype = ctypes.c_uint
        if pid is None or pid == os.getpid():
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            handle = kernel32.GetCurrentProcess()
        else:
            kernel32.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
            owns_handle = True
        if not handle:
            return {
                "gdi_objects": 0,
                "user_objects": 0,
                "supported": False,
                "platform": sys.platform,
                "error": "Unable to acquire process handle",
            }
        gdi = int(user32.GetGuiResources(handle, GR_GDIOBJECTS))
        usr = int(user32.GetGuiResources(handle, GR_USEROBJECTS))
        return {
            "gdi_objects": gdi,
            "user_objects": usr,
            "supported": True,
            "platform": sys.platform,
            "error": "",
        }
    except Exception as exc:
        return {
            "gdi_objects": 0,
            "user_objects": 0,
            "supported": False,
            "platform": sys.platform,
            "error": str(exc),
        }
    finally:
        if owns_handle and handle:
            try:
                windll.kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                windll.kernel32.CloseHandle(handle)
            except Exception:
                pass


def evaluate_handle_leak(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    *,
    max_gdi_delta: int = 25,
    max_user_delta: int = 25,
    max_gdi_total: int = 2000,
    max_user_total: int = 1500,
) -> Dict[str, Any]:
    """Evaluate GDI/USER handle delta and ceiling thresholds."""
    if not bool(before.get("supported", False)) or not bool(after.get("supported", False)):
        return {
            "ok": True,
            "skipped": True,
            "gdi_delta": 0,
            "user_delta": 0,
            "gdi_total": int(after.get("gdi_objects") or 0),
            "user_total": int(after.get("user_objects") or 0),
            "reason": "GUI handle counters unavailable on this platform",
        }
    gdi_before = int(before.get("gdi_objects") or 0)
    usr_before = int(before.get("user_objects") or 0)
    gdi_after = int(after.get("gdi_objects") or 0)
    usr_after = int(after.get("user_objects") or 0)
    gdi_delta = gdi_after - gdi_before
    usr_delta = usr_after - usr_before

    reasons: List[str] = []
    if gdi_delta > max_gdi_delta:
        reasons.append(f"gdi_delta={gdi_delta} exceeds max_gdi_delta={max_gdi_delta}")
    if usr_delta > max_user_delta:
        reasons.append(f"user_delta={usr_delta} exceeds max_user_delta={max_user_delta}")
    if gdi_after >= max_gdi_total:
        reasons.append(f"gdi_total={gdi_after} >= max_gdi_total={max_gdi_total}")
    if usr_after >= max_user_total:
        reasons.append(f"user_total={usr_after} >= max_user_total={max_user_total}")

    return {
        "ok": not reasons,
        "skipped": False,
        "gdi_delta": gdi_delta,
        "user_delta": usr_delta,
        "gdi_total": gdi_after,
        "user_total": usr_after,
        "reason": "; ".join(reasons) if reasons else "within thresholds",
    }


def parse_shell_doctor_metrics(output: str) -> Dict[str, Any]:
    """Extract GDI/USER handle counts from ``xeno-shell.exe --doctor`` output."""
    text = str(output or "")
    gdi: Optional[int] = None
    usr: Optional[int] = None

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                if gdi is None and isinstance(parsed.get("gdi_objects"), int):
                    gdi = parsed["gdi_objects"]
                if usr is None and isinstance(parsed.get("user_objects"), int):
                    usr = parsed["user_objects"]

    if gdi is None:
        m = _GDI_METRIC_RE.search(text)
        if m:
            gdi = int(m.group(1))
    if usr is None:
        m = _USER_METRIC_RE.search(text)
        if m:
            usr = int(m.group(1))

    return {
        "gdi_objects": gdi,
        "user_objects": usr,
        "found": gdi is not None or usr is not None,
    }


def run_shell_checks(shell_path: str, timeout_s: float = 30.0) -> Dict[str, Any]:
    """Run ``--doctor`` and ``--smoke-gui`` on a provided ``xeno-shell.exe`` path."""
    resolved = os.path.abspath(shell_path)
    if not os.path.isfile(resolved):
        return {
            "ok": False,
            "skipped": False,
            "shell_path": resolved,
            "error": f"Shell binary not found: {resolved}",
            "commands": {},
            "metrics": {"gdi_objects": None, "user_objects": None, "found": False},
        }

    commands: Dict[str, Dict[str, Any]] = {}
    all_ok = True
    doctor_combined = ""

    with tempfile.TemporaryDirectory(prefix="xeno_verify_gui_") as tmp_dir:
        env = dict(os.environ)
        env["TEMP"] = tmp_dir
        env["TMP"] = tmp_dir
        for flag in ("--doctor", "--smoke-gui"):
            try:
                proc = subprocess.run(
                    [resolved, flag],
                    cwd=tmp_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                    check=False,
                )
                combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
                cmd_ok = proc.returncode == 0
                if flag == "--doctor":
                    doctor_combined = combined
                commands[flag] = {
                    "ok": cmd_ok,
                    "returncode": proc.returncode,
                    "stdout_preview": (proc.stdout or "")[:2000],
                    "stderr_preview": (proc.stderr or "")[:1000],
                }
                if not cmd_ok:
                    all_ok = False
            except subprocess.TimeoutExpired:
                commands[flag] = {
                    "ok": False,
                    "returncode": None,
                    "stdout_preview": "",
                    "stderr_preview": f"Timed out after {timeout_s}s",
                }
                all_ok = False
            except OSError as exc:
                commands[flag] = {
                    "ok": False,
                    "returncode": None,
                    "stdout_preview": "",
                    "stderr_preview": str(exc),
                }
                all_ok = False

    metrics = parse_shell_doctor_metrics(doctor_combined)
    return {
        "ok": all_ok,
        "skipped": False,
        "shell_path": resolved,
        "error": "",
        "commands": commands,
        "metrics": metrics,
    }


def run_verification(
    *,
    shell_path: Optional[str] = None,
    max_gdi_delta: int = 25,
    max_user_delta: int = 25,
    timeout_s: float = 30.0,
) -> Dict[str, Any]:
    """Execute the full v9.0 GUI verification suite and return a structured report."""
    gui_before = get_process_gui_resources()
    dpi_report = verify_dpi_scaling_matrix(DPI_SCALES)

    shell_report: Dict[str, Any]
    if shell_path:
        shell_report = run_shell_checks(shell_path, timeout_s=timeout_s)
    else:
        shell_report = {
            "ok": True,
            "skipped": True,
            "shell_path": None,
            "error": "",
            "commands": {},
            "metrics": {"gdi_objects": None, "user_objects": None, "found": False},
        }

    gui_after = get_process_gui_resources()
    leak_report = evaluate_handle_leak(
        gui_before,
        gui_after,
        max_gdi_delta=max_gdi_delta,
        max_user_delta=max_user_delta,
    )

    overall_ok = bool(dpi_report["ok"] and leak_report["ok"] and shell_report["ok"])
    return {
        "ok": overall_ok,
        "platform": sys.platform,
        "dpi_scaling": dpi_report,
        "gui_handles": {
            "before": gui_before,
            "after": gui_after,
            "leak_check": leak_report,
        },
        "shell_checks": shell_report,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify XENO-Browser v9.0 DPI layout math, GDI/USER handle leaks, and optional xeno-shell checks."
    )
    parser.add_argument("--shell-path", default=None, help="Optional path to xeno-shell.exe")
    parser.add_argument("--max-gdi-delta", type=int, default=25, help="Allowed GDI handle delta")
    parser.add_argument("--max-user-delta", type=int, default=25, help="Allowed USER handle delta")
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-command timeout in seconds")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    args = parser.parse_args(argv)

    report = run_verification(
        shell_path=args.shell_path,
        max_gdi_delta=args.max_gdi_delta,
        max_user_delta=args.max_user_delta,
        timeout_s=args.timeout,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status = "PASS" if report["ok"] else "FAIL"
        scales = report["dpi_scaling"]["scales"]
        leak = report["gui_handles"]["leak_check"]
        shell = report["shell_checks"]
        print(f"verify_gui_v9: {status}")
        print(f"  DPI scales checked: {scales} (ok={report['dpi_scaling']['ok']})")
        print(
            f"  GUI handle leak check: ok={leak['ok']} skipped={leak['skipped']} "
            f"gdi_delta={leak['gdi_delta']} user_delta={leak['user_delta']}"
        )
        print(f"  Shell checks: ok={shell['ok']} skipped={shell['skipped']}")
        if report["dpi_scaling"]["errors"]:
            for err in report["dpi_scaling"]["errors"]:
                print(f"  [DPI ERROR] {err}")
        if shell.get("error"):
            print(f"  [SHELL ERROR] {shell['error']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
