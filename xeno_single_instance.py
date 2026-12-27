"""Single-instance Windows Named Pipe IPC for XENO-Browser.

Allows clicking an external link (when XENO is the default browser) to focus the
existing window and open the URL in a new tab instead of spawning a second
process. Uses ``PIPE_REJECT_REMOTE_CLIENTS`` so only local clients can connect,
and strictly validates incoming URLs and payload sizes.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import threading
from typing import Callable, Optional

MAX_IPC_PAYLOAD_BYTES = 4096
_SAFE_PIPE_PART_RE = re.compile(r"[^A-Za-z0-9_-]+")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_ALLOWED_SCHEMES = ("http://", "https://", "file://")

# Win32 constants
_PIPE_ACCESS_DUPLEX = 0x00000003
_PIPE_TYPE_BYTE = 0x00000000
_PIPE_READMODE_BYTE = 0x00000000
_PIPE_WAIT = 0x00000000
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_OPEN_EXISTING = 3
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_ERROR_PIPE_CONNECTED = 535


def get_pipe_name(profile_name: str = "default") -> str:
    """Return a user- and profile-scoped Win32 Named Pipe path."""
    raw_user = os.environ.get("USERNAME") or os.environ.get("USER") or "local"
    safe_user = _SAFE_PIPE_PART_RE.sub("_", raw_user).strip("_")[:32] or "local"
    safe_prof = _SAFE_PIPE_PART_RE.sub("_", str(profile_name or "default")).strip("_")[:32] or "default"
    return rf"\\.\pipe\XenoBrowser_{safe_user}_{safe_prof}"


def validate_ipc_url(raw_url: object) -> Optional[str]:
    """Validate an IPC open_url target.

    Returns ``""`` for a valid focus-only request, a normalized URL string for a
    valid navigation request, or ``None`` if the URL is invalid/rejected.
    """
    if raw_url is None:
        return ""
    if not isinstance(raw_url, str):
        return None
    if len(raw_url) > MAX_IPC_PAYLOAD_BYTES:
        return None
    if _CTRL_RE.search(raw_url):
        return None
    u = raw_url.strip()
    if not u:
        return ""
    if not u.lower().startswith(_ALLOWED_SCHEMES):
        return None
    return u


def parse_ipc_message(raw: bytes) -> Optional[str]:
    """Parse and validate an incoming IPC JSON command. Returns URL (or '' for focus) or None."""
    if not raw or len(raw) > MAX_IPC_PAYLOAD_BYTES:
        return None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("action") != "open_url":
        return None
    return validate_ipc_url(payload.get("url", ""))


def _kernel32_handle(val: int) -> ctypes.c_void_p:
    return ctypes.c_void_p(val)


def try_forward_to_existing_instance(
    profile_name: str = "default",
    url: str = "",
    timeout_ms: int = 250,
) -> bool:
    """Attempt to forward ``url`` (or focus) to an already-running instance.

    Returns ``True`` if an existing instance accepted the message, else ``False``.
    """
    if sys.platform != "win32":
        return False
    clean_url = validate_ipc_url(url)
    if clean_url is None:
        return False
    pipe_name = get_pipe_name(profile_name)
    kernel32 = ctypes.windll.kernel32
    kernel32.WaitNamedPipeW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
    kernel32.WaitNamedPipeW.restype = ctypes.c_int
    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.WriteFile.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
    ]
    kernel32.WriteFile.restype = ctypes.c_int
    kernel32.ReadFile.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
    ]
    kernel32.ReadFile.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int

    handle = kernel32.CreateFileW(
        pipe_name, _GENERIC_READ | _GENERIC_WRITE, 0, None, _OPEN_EXISTING, 0, None
    )
    if not handle or handle == _INVALID_HANDLE_VALUE:
        if not kernel32.WaitNamedPipeW(pipe_name, max(1, int(timeout_ms))):
            return False
        handle = kernel32.CreateFileW(
            pipe_name, _GENERIC_READ | _GENERIC_WRITE, 0, None, _OPEN_EXISTING, 0, None
        )
        if not handle or handle == _INVALID_HANDLE_VALUE:
            return False

    try:
        data = json.dumps({"action": "open_url", "url": clean_url}).encode("utf-8")
        if len(data) > MAX_IPC_PAYLOAD_BYTES:
            return False
        written = ctypes.c_uint32(0)
        if not kernel32.WriteFile(handle, data, len(data), ctypes.byref(written), None):
            return False
        buf = ctypes.create_string_buffer(64)
        n_read = ctypes.c_uint32(0)
        if kernel32.ReadFile(handle, buf, 64, ctypes.byref(n_read), None) and n_read.value > 0:
            return buf.raw[: n_read.value].startswith(b"OK")
        return False
    finally:
        kernel32.CloseHandle(handle)


class SingleInstanceServer:
    """Background Win32 Named Pipe server that receives external URL opens & focus commands."""

    def __init__(self, profile_name: str, on_open_url: Callable[[str], None]) -> None:
        self.profile_name = profile_name
        self.pipe_name = get_pipe_name(profile_name)
        self._on_open_url = on_open_url
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        if sys.platform != "win32":
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._serve_loop, name="xeno-ipc", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_evt.set()
        if sys.platform == "win32" and self._thread is not None and self._thread.is_alive():
            # Unblock a pending ConnectNamedPipe call with a harmless empty open.
            try:
                k32 = ctypes.windll.kernel32
                k32.CreateFileW.argtypes = [
                    ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                    ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                ]
                k32.CreateFileW.restype = ctypes.c_void_p
                k32.CloseHandle.argtypes = [ctypes.c_void_p]
                k32.CloseHandle.restype = ctypes.c_int
                h = k32.CreateFileW(
                    self.pipe_name, _GENERIC_READ | _GENERIC_WRITE, 0, None, _OPEN_EXISTING, 0, None
                )
                if h and h != _INVALID_HANDLE_VALUE:
                    k32.CloseHandle(h)
            except Exception:
                pass
            self._thread.join(timeout=1.0)

    def _serve_loop(self) -> None:
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        k32.CreateNamedPipeW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ]
        k32.CreateNamedPipeW.restype = ctypes.c_void_p
        k32.ConnectNamedPipe.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.ConnectNamedPipe.restype = ctypes.c_int
        k32.ReadFile.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
        ]
        k32.ReadFile.restype = ctypes.c_int
        k32.WriteFile.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
        ]
        k32.WriteFile.restype = ctypes.c_int
        k32.FlushFileBuffers.argtypes = [ctypes.c_void_p]
        k32.FlushFileBuffers.restype = ctypes.c_int
        k32.DisconnectNamedPipe.argtypes = [ctypes.c_void_p]
        k32.DisconnectNamedPipe.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int
        k32.GetLastError.argtypes = []
        k32.GetLastError.restype = ctypes.c_uint32

        pipe_mode = _PIPE_TYPE_BYTE | _PIPE_READMODE_BYTE | _PIPE_WAIT | _PIPE_REJECT_REMOTE_CLIENTS
        handle = k32.CreateNamedPipeW(
            self.pipe_name,
            _PIPE_ACCESS_DUPLEX,
            pipe_mode,
            1,
            MAX_IPC_PAYLOAD_BYTES,
            MAX_IPC_PAYLOAD_BYTES,
            0,
            None,
        )
        if not handle or handle == _INVALID_HANDLE_VALUE:
            return
        try:
            while not self._stop_evt.is_set():
                connected = bool(k32.ConnectNamedPipe(handle, None)) or k32.GetLastError() == _ERROR_PIPE_CONNECTED
                if self._stop_evt.is_set():
                    break
                if connected:
                    try:
                        buf = ctypes.create_string_buffer(MAX_IPC_PAYLOAD_BYTES + 1)
                        n_read = ctypes.c_uint32(0)
                        if k32.ReadFile(handle, buf, MAX_IPC_PAYLOAD_BYTES + 1, ctypes.byref(n_read), None) and n_read.value > 0:
                            url = parse_ipc_message(buf.raw[: n_read.value])
                            if url is not None:
                                reply = b"OK\n"
                                try:
                                    self._on_open_url(url)
                                except Exception:
                                    reply = b"ERR\n"
                            else:
                                reply = b"ERR\n"
                            written = ctypes.c_uint32(0)
                            k32.WriteFile(handle, reply, len(reply), ctypes.byref(written), None)
                            k32.FlushFileBuffers(handle)
                    finally:
                        try:
                            k32.DisconnectNamedPipe(handle)
                        except Exception:
                            pass
        finally:
            k32.CloseHandle(handle)
