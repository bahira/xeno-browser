#!/usr/bin/env python3
"""
XENO-Browser v12.0.0 — SHA-256 Verified Cross-Platform Self-Updater + XDLT1 Delta Patcher.

Checks GitHub Releases (bahira/xeno-browser), downloads the matching OS binary
and SHA256SUMS.txt, verifies exact cryptographic SHA-256 integrity (fail-closed),
and atomically swaps + relaunches the executable (Win32 PowerShell / POSIX os.replace).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Tuple

REPO = "bahira/xeno-browser"
CURRENT_VERSION = "v12.0.0"
USER_AGENT = f"XENO-Browser/{CURRENT_VERSION} (+https://github.com/{REPO})"

DELTA_MAGIC = b"XDLT1"
DELTA_VERSION = 1
_DELTA_OP_COPY = 1
_DELTA_OP_INSERT = 2
_DELTA_HEADER = struct.Struct("<5sBQQ32s32sI")
_DELTA_COPY_BODY = struct.Struct("<QI")
_DELTA_INSERT_BODY = struct.Struct("<I")
_DELTA_BLOCK_SIZE = 64
MAX_DELTA_BYTES = 250 * 1024 * 1024
MAX_DELTA_OPS = 1_000_000

ALLOWED_UPDATE_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
MAX_DOWNLOAD_BYTES = 250 * 1024 * 1024
MAX_CHECKSUMS_BYTES = 1024 * 1024
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_PRERELEASE_TOKEN_RE = re.compile(r"\d+|[A-Za-z]+")


def _validate_update_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Empty update URL")
    u = url.strip()
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in u):
        raise ValueError("Control characters rejected in update URL")
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Insecure update URL scheme rejected: {parsed.scheme!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Userinfo rejected in update URL")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid port in update URL") from exc
    if port is not None and port != 443:
        raise ValueError(f"Non-443 port rejected in update URL: {port}")
    host = (parsed.hostname or "").rstrip(".").lower()
    if host not in ALLOWED_UPDATE_HOSTS:
        raise ValueError(f"Untrusted update host rejected: {host!r}")
    repo_low = REPO.lower()
    path_low = (parsed.path or "").lower()
    if host == "api.github.com" and not (
        path_low == f"/repos/{repo_low}" or path_low.startswith(f"/repos/{repo_low}/")
    ):
        raise ValueError(f"Untrusted GitHub API repo path rejected: {parsed.path!r}")
    if host == "github.com" and not (
        path_low == f"/{repo_low}" or path_low.startswith(f"/{repo_low}/")
    ):
        raise ValueError(f"Untrusted GitHub repo path rejected: {parsed.path!r}")
    return u


class _ValidatedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        _validate_update_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_update_url(url: str, headers: Dict[str, str], timeout: float) -> Any:
    _validate_update_url(url)
    opener = urllib.request.build_opener(_ValidatedRedirectHandler)
    req = urllib.request.Request(url, headers=headers)
    return opener.open(req, timeout=timeout)


def _parse_prerelease(pre: str) -> Tuple[Tuple[int, Any], ...]:
    tokens: list[Tuple[int, Any]] = []
    for part in pre.split("."):
        if not part:
            continue
        for seg in _PRERELEASE_TOKEN_RE.findall(part):
            if seg.isdigit():
                tokens.append((0, int(seg)))
            else:
                tokens.append((1, seg.lower()))
    return tuple(tokens)


def parse_semver(tag: str) -> Tuple[int, int, int, int, Tuple[Tuple[int, Any], ...]]:
    """Parse SemVer tag so prereleases (e.g. v6.7.0-rc1) sort strictly below v6.7.0."""
    s = (tag or "").strip().lstrip("vV")
    # Strip build metadata (+build.123)
    s = s.split("+", 1)[0]
    if "-" in s:
        core, pre = s.split("-", 1)
    else:
        core, pre = s, ""
    parts = core.split(".")
    nums = []
    for i in range(3):
        if i < len(parts):
            digits = "".join(c for c in parts[i] if c.isdigit())
            nums.append(int(digits) if digits else 0)
        else:
            nums.append(0)
    if pre:
        return (nums[0], nums[1], nums[2], 0, _parse_prerelease(pre))
    return (nums[0], nums[1], nums[2], 1, ())


def is_newer_version(latest_tag: str, current_tag: str = CURRENT_VERSION) -> bool:
    return parse_semver(latest_tag) > parse_semver(current_tag)


def asset_name_for_platform(plat: str | None = None) -> str:
    p = (plat or sys.platform).lower()
    if p == "win32":
        return "xeno-browser-windows-x64.exe"
    if p == "darwin":
        return "xeno-browser-macos-arm64"
    return "xeno-browser-linux-x64"


def parse_sha256sums(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in (text or "").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and _HEX64_RE.match(parts[0]):
            fname = os.path.basename(parts[1].lstrip("*"))
            out[fname] = parts[0].lower()
    return out


def verify_file_sha256(path: str, expected_hex: str) -> bool:
    exp = (expected_hex or "").strip().lower()
    if not _HEX64_RE.match(exp):
        return False
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower() == exp


def check_latest_release(current_version: str = CURRENT_VERSION, timeout: float = 5.0) -> Dict[str, Any]:
    url = f"https://api.github.com/repos/{REPO}/releases/latest"
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    with _open_update_url(url, headers=headers, timeout=timeout) as resp:
        rel = json.loads(resp.read(MAX_CHECKSUMS_BYTES).decode("utf-8", errors="replace"))
    latest = str(rel.get("tag_name", current_version))
    target_asset = asset_name_for_platform()
    dl_url = None
    sums_url = None
    for a in rel.get("assets", []) or []:
        name = str(a.get("name", ""))
        if name == target_asset:
            dl_url = str(a.get("browser_download_url", ""))
        elif name == "SHA256SUMS.txt":
            sums_url = str(a.get("browser_download_url", ""))
    return {
        "current": current_version,
        "latest_tag": latest,
        "update_available": is_newer_version(latest, current_version),
        "release_url": str(rel.get("html_url", f"https://github.com/{REPO}/releases")),
        "asset_name": target_asset,
        "download_url": dl_url,
        "checksums_url": sums_url,
        "is_frozen": bool(getattr(sys, "frozen", False)),
    }


def _download_to(
    url: str,
    dest: str,
    timeout: float = 45.0,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> int:
    total = 0
    with _open_update_url(url, headers={"User-Agent": USER_AGENT}, timeout=timeout) as resp, open(dest, "wb") as fh:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise RuntimeError(f"Update asset exceeded size cap ({max_bytes} bytes)")
            fh.write(chunk)
    return total


def _windows_powershell_exe() -> str:
    sys_root = os.environ.get("SystemRoot") or r"C:\Windows"
    full = os.path.join(sys_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return full if os.path.isfile(full) else "powershell.exe"


def _build_win32_swap_command(staged: str, cur_exe: str, relaunch: bool) -> Tuple[List[str], Dict[str, str]]:
    """Build PowerShell command + env for atomic Win32 exe swap (paths stay strictly in env vars)."""
    ps_script = (
        "$ErrorActionPreference='Stop';"
        "$src=$env:XENO_STAGED;$dst=$env:XENO_CUR_EXE;$ok=$false;"
        "for($i=0;$i -lt 30;$i++){"
        "try{Move-Item -LiteralPath $src -Destination $dst -Force;$ok=$true;break}"
        "catch{Start-Sleep -Milliseconds 300}"
        "};"
        "if(!$ok){Remove-Item -LiteralPath $src -Force -ErrorAction SilentlyContinue};"
        "if($ok -and $env:XENO_RELAUNCH -eq '1'){"
        "Start-Process -FilePath $dst -ArgumentList '--desktop'"
        "}"
    )
    ps_env = os.environ.copy()
    ps_env["XENO_STAGED"] = staged
    ps_env["XENO_CUR_EXE"] = cur_exe
    ps_env["XENO_RELAUNCH"] = "1" if relaunch else "0"
    cmd = [_windows_powershell_exe(), "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_script]
    return cmd, ps_env


def _cleanup_file(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def apply_self_update(current_version: str = CURRENT_VERSION, relaunch: bool = True) -> Dict[str, Any]:
    """
    Download latest release, strictly verify SHA-256 against SHA256SUMS.txt (fail-closed),
    and schedule atomic swap. In non-frozen dev mode, runs `git pull --ff-only`.
    """
    info = check_latest_release(current_version=current_version)
    if not info["update_available"]:
        return {"updated": False, "reason": "already_up_to_date", **info}

    if not getattr(sys, "frozen", False):
        repo_dir = os.path.dirname(os.path.abspath(__file__))
        res = subprocess.run(
            ["git", "-C", repo_dir, "pull", "--ff-only"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return {
            "updated": res.returncode == 0,
            "mode": "git-pull",
            "stdout": res.stdout.strip(),
            "stderr": res.stderr.strip(),
            **info,
        }

    if not info["download_url"]:
        return {"updated": False, "reason": f"asset {info['asset_name']} not found in release {info['latest_tag']}", **info}

    if not info["checksums_url"]:
        raise RuntimeError(f"Missing SHA256SUMS.txt for release {info['latest_tag']} — update aborted (fail-closed)")

    _validate_update_url(info["download_url"])
    _validate_update_url(info["checksums_url"])

    cur_exe = os.path.abspath(sys.executable)
    exe_dir = os.path.dirname(cur_exe) or "."
    fd, staged = tempfile.mkstemp(prefix=".xeno_update_", suffix=".new", dir=exe_dir)
    os.close(fd)
    try:
        _download_to(info["download_url"], staged)
        with _open_update_url(info["checksums_url"], headers={"User-Agent": USER_AGENT}, timeout=15.0) as r:
            sums_bytes = r.read(MAX_CHECKSUMS_BYTES + 1)
        if len(sums_bytes) > MAX_CHECKSUMS_BYTES:
            raise RuntimeError("SHA256SUMS.txt exceeded size limit — update aborted")
        sums = parse_sha256sums(sums_bytes.decode("utf-8", errors="replace"))
        expected = sums.get(info["asset_name"])
        if not expected or not _HEX64_RE.match(expected):
            raise RuntimeError(f"Missing or invalid SHA-256 digest for {info['asset_name']} — update aborted!")
        if not verify_file_sha256(staged, expected):
            raise RuntimeError(f"SHA-256 verification FAILED for {info['asset_name']} — update aborted!")
    except Exception:
        _cleanup_file(staged)
        raise

    if sys.platform == "win32":
        cmd, ps_env = _build_win32_swap_command(staged, cur_exe, relaunch)
        subprocess.Popen(
            cmd,
            env=ps_env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {"updated": True, "mode": "win32-atomic-swap", "restarting": relaunch, **info}

    # POSIX (Linux / macOS): atomic os.replace + safe executable bits without world/group write
    mode = (os.stat(staged).st_mode | stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR) & ~0o022
    os.chmod(staged, mode)
    os.replace(staged, cur_exe)
    if relaunch:
        subprocess.Popen([cur_exe, "--desktop"])
    return {"updated": True, "mode": "posix-atomic-replace", "restarting": relaunch, **info}


def _emit_copy_op(ops: List[Tuple[int, int, int | bytes]], offset: int, length: int) -> None:
    if length <= 0:
        return
    if ops and ops[-1][0] == _DELTA_OP_COPY:
        prev_off = ops[-1][1]
        prev_len = ops[-1][2]
        if isinstance(prev_len, int) and prev_off + prev_len == offset:
            ops[-1] = (_DELTA_OP_COPY, prev_off, prev_len + length)
            return
    ops.append((_DELTA_OP_COPY, offset, length))


def _emit_insert_op(ops: List[Tuple[int, int, int | bytes]], data: bytearray) -> None:
    if not data:
        return
    ops.append((_DELTA_OP_INSERT, 0, bytes(data)))
    data.clear()


def _common_prefix_len(a: bytes, b: bytes) -> int:
    limit = min(len(a), len(b))
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def _common_suffix_len(a: bytes, b: bytes, prefix_len: int) -> int:
    limit = min(len(a), len(b)) - prefix_len
    i = 0
    while i < limit and a[len(a) - 1 - i] == b[len(b) - 1 - i]:
        i += 1
    return i


def create_delta_patch(old_bytes: bytes, new_bytes: bytes, block_size: int = _DELTA_BLOCK_SIZE) -> bytes:
    """Create a deterministic ``XDLT1`` binary delta patch transforming ``old_bytes`` into ``new_bytes``.

    The header stores source/target lengths and raw SHA-256 digests so :func:`apply_delta_patch`
    strictly fails closed on source mismatch, corruption, truncation, or trailing bytes.
    """
    if not isinstance(old_bytes, (bytes, bytearray, memoryview)):
        raise ValueError("old_bytes must be bytes-like")
    if not isinstance(new_bytes, (bytes, bytearray, memoryview)):
        raise ValueError("new_bytes must be bytes-like")
    src = bytes(old_bytes)
    dst = bytes(new_bytes)
    if len(src) > MAX_DELTA_BYTES or len(dst) > MAX_DELTA_BYTES:
        raise ValueError("Delta input exceeds MAX_DELTA_BYTES")
    if block_size < 8 or block_size > 4096:
        raise ValueError("block_size must be between 8 and 4096")

    ops: List[Tuple[int, int, int | bytes]] = []
    src_len = len(src)
    dst_len = len(dst)

    if dst_len == 0:
        pass
    elif src == dst:
        _emit_copy_op(ops, 0, src_len)
    elif src_len < block_size or dst_len < block_size:
        prefix = _common_prefix_len(src, dst)
        suffix = _common_suffix_len(src, dst, prefix)
        if prefix > 0:
            _emit_copy_op(ops, 0, prefix)
        mid = dst[prefix : dst_len - suffix]
        if mid:
            ops.append((_DELTA_OP_INSERT, 0, mid))
        if suffix > 0:
            _emit_copy_op(ops, src_len - suffix, suffix)
    else:
        index: Dict[bytes, int] = {}
        for off in range(0, src_len - block_size + 1, block_size):
            chunk = src[off : off + block_size]
            if chunk not in index:
                index[chunk] = off

        pending = bytearray()
        pos = 0
        while pos < dst_len:
            if pos + block_size <= dst_len:
                cand = dst[pos : pos + block_size]
                match_off = index.get(cand)
                if match_off is not None:
                    _emit_insert_op(ops, pending)
                    match_len = block_size
                    # Extend match forward in fast slices, then byte-by-byte.
                    while pos + match_len + 4096 <= dst_len and match_off + match_len + 4096 <= src_len:
                        if src[match_off + match_len : match_off + match_len + 4096] != dst[pos + match_len : pos + match_len + 4096]:
                            break
                        match_len += 4096
                    while pos + match_len < dst_len and match_off + match_len < src_len:
                        if src[match_off + match_len] != dst[pos + match_len]:
                            break
                        match_len += 1
                    _emit_copy_op(ops, match_off, match_len)
                    pos += match_len
                    continue
            pending.append(dst[pos])
            pos += 1
        _emit_insert_op(ops, pending)

    if len(ops) > MAX_DELTA_OPS:
        raise ValueError(f"Delta patch exceeded MAX_DELTA_OPS ({MAX_DELTA_OPS})")

    src_digest = hashlib.sha256(src).digest()
    dst_digest = hashlib.sha256(dst).digest()
    out = bytearray(_DELTA_HEADER.pack(DELTA_MAGIC, DELTA_VERSION, src_len, dst_len, src_digest, dst_digest, len(ops)))
    for opcode, offset, payload in ops:
        out.append(opcode)
        if opcode == _DELTA_OP_COPY and isinstance(payload, int):
            out.extend(_DELTA_COPY_BODY.pack(offset, payload))
        elif opcode == _DELTA_OP_INSERT and isinstance(payload, bytes):
            out.extend(_DELTA_INSERT_BODY.pack(len(payload)))
            out.extend(payload)
        else:
            raise ValueError("Internal error encoding delta operation")
    return bytes(out)


def apply_delta_patch(old_bytes: bytes, patch_bytes: bytes) -> bytes:
    """Apply and cryptographically verify an ``XDLT1`` binary delta patch.

    Raises ``ValueError`` on any header mismatch, truncation, out-of-bounds offset,
    unknown/empty opcode, trailing data, or source/target SHA-256 mismatch.
    """
    if not isinstance(old_bytes, (bytes, bytearray, memoryview)):
        raise ValueError("old_bytes must be bytes-like")
    if not isinstance(patch_bytes, (bytes, bytearray, memoryview)):
        raise ValueError("patch_bytes must be bytes-like")
    src = bytes(old_bytes)
    patch = bytes(patch_bytes)

    if len(patch) < _DELTA_HEADER.size:
        raise ValueError("Truncated XDLT1 delta patch header")

    magic, version, src_size, dst_size, src_sha, dst_sha, op_count = _DELTA_HEADER.unpack_from(patch, 0)
    if magic != DELTA_MAGIC:
        raise ValueError(f"Invalid delta patch magic: {magic!r}")
    if version != DELTA_VERSION:
        raise ValueError(f"Unsupported delta patch version: {version}")
    if src_size != len(src):
        raise ValueError(f"Source length mismatch: expected {src_size}, got {len(src)}")
    if dst_size > MAX_DELTA_BYTES:
        raise ValueError(f"Declared target size exceeds limit: {dst_size}")
    if op_count > MAX_DELTA_OPS:
        raise ValueError(f"Declared delta op count exceeds limit: {op_count}")

    actual_src_sha = hashlib.sha256(src).digest()
    if not hmac.compare_digest(actual_src_sha, src_sha):
        raise ValueError("Source SHA-256 mismatch for XDLT1 delta patch")

    cursor = _DELTA_HEADER.size
    patch_len = len(patch)
    out = bytearray()

    for _ in range(op_count):
        if cursor >= patch_len:
            raise ValueError("Truncated XDLT1 delta operation stream")
        opcode = patch[cursor]
        cursor += 1
        if opcode == _DELTA_OP_COPY:
            end_hdr = cursor + _DELTA_COPY_BODY.size
            if end_hdr > patch_len:
                raise ValueError("Truncated XDLT1 COPY operation")
            offset, length = _DELTA_COPY_BODY.unpack_from(patch, cursor)
            cursor = end_hdr
            if length == 0:
                raise ValueError("Zero-length XDLT1 COPY operation rejected")
            if offset > src_size or length > src_size - offset:
                raise ValueError("XDLT1 COPY operation exceeds source bounds")
            if length > dst_size - len(out):
                raise ValueError("XDLT1 COPY operation exceeds declared target size")
            out.extend(src[offset : offset + length])
        elif opcode == _DELTA_OP_INSERT:
            end_hdr = cursor + _DELTA_INSERT_BODY.size
            if end_hdr > patch_len:
                raise ValueError("Truncated XDLT1 INSERT header")
            (length,) = _DELTA_INSERT_BODY.unpack_from(patch, cursor)
            cursor = end_hdr
            if length == 0:
                raise ValueError("Zero-length XDLT1 INSERT operation rejected")
            if length > patch_len - cursor:
                raise ValueError("Truncated XDLT1 INSERT payload")
            if length > dst_size - len(out):
                raise ValueError("XDLT1 INSERT operation exceeds declared target size")
            out.extend(patch[cursor : cursor + length])
            cursor += length
        else:
            raise ValueError(f"Unknown XDLT1 opcode: {opcode:#x}")

    if cursor != patch_len:
        raise ValueError("Unexpected trailing bytes after XDLT1 delta stream")
    if len(out) != dst_size:
        raise ValueError(f"Target length mismatch: expected {dst_size}, got {len(out)}")

    result = bytes(out)
    actual_dst_sha = hashlib.sha256(result).digest()
    if not hmac.compare_digest(actual_dst_sha, dst_sha):
        raise ValueError("Target SHA-256 verification failed after applying XDLT1 delta")
    return result
