#!/usr/bin/env python3
"""
XL HTML & Ad-Shield Python ctypes bridge.
Loads compiled kernels/xl_html_shield.{dll,so,dylib} to strip <script>, <style>,
<svg>, <nav>, <header>, <footer>, <aside>, <form>, and comments at >300 MB/s
before semantic DOM parsing.
"""

from __future__ import annotations

import ctypes
import os
import sys
from typing import Optional, Tuple

_WIN_SAFE_DLL_MODE = 0x00001100  # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS


def _cdll_open(path: str) -> ctypes.CDLL:
    if sys.platform == "win32":
        return ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE)
    return ctypes.CDLL(path)


def _load_shield_lib() -> Optional[ctypes.CDLL]:
    roots = [
        getattr(sys, "_MEIPASS", ""),
        os.path.dirname(os.path.abspath(__file__)),
    ]
    if sys.platform == "win32":
        names = ("xl_html_shield.dll",)
    elif sys.platform == "darwin":
        names = ("libxl_html_shield.dylib",)
    else:
        names = ("libxl_html_shield.so",)
    for r in roots:
        if not r:
            continue
        for name in names:
            p = os.path.join(r, "kernels", name)
            if os.path.isfile(p):
                try:
                    lib = _cdll_open(p)
                    lib.xl_html_shield_strip.argtypes = [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_char_p,
                        ctypes.POINTER(ctypes.c_int32),
                    ]
                    lib.xl_html_shield_strip.restype = ctypes.c_size_t
                    if hasattr(lib, "xl_html_shield_strip_bounded"):
                        lib.xl_html_shield_strip_bounded.argtypes = [
                            ctypes.c_char_p,
                            ctypes.c_size_t,
                            ctypes.c_char_p,
                            ctypes.c_size_t,
                            ctypes.POINTER(ctypes.c_int32),
                        ]
                        lib.xl_html_shield_strip_bounded.restype = ctypes.c_size_t
                    try:
                        lib.xl_url_is_blocked.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
                        lib.xl_url_is_blocked.restype = ctypes.c_int
                    except AttributeError:
                        pass
                    return lib
                except OSError:
                    continue
    return None


SHIELD_LIB = _load_shield_lib()


def is_native_available() -> bool:
    return SHIELD_LIB is not None


def strip_html_bloat(html_text: str) -> Tuple[str, int, str]:
    """
    Strip heavy bloat tags & comments from HTML.
    Returns (clean_html_text, blocked_count, backend_name).
    """
    if SHIELD_LIB is None or not html_text:
        return html_text, 0, "py-fallback"
    raw = html_text.encode("utf-8", errors="replace")
    n = len(raw)
    out = ctypes.create_string_buffer(n + 1)
    blocked = ctypes.c_int32(0)
    if hasattr(SHIELD_LIB, "xl_html_shield_strip_bounded"):
        written = int(SHIELD_LIB.xl_html_shield_strip_bounded(raw, n, out, n, ctypes.byref(blocked)))
    else:
        written = int(SHIELD_LIB.xl_html_shield_strip(raw, n, out, ctypes.byref(blocked)))
    written = max(0, min(n, written))
    return out.raw[:written].decode("utf-8", errors="replace"), int(blocked.value), "xl-shield-c99"


def is_url_blocked_native(url: str) -> Optional[bool]:
    """Zero-allocation C99 URL ad/tracker shield (<200 ns/call). Returns None if C99 symbol unavailable."""
    if SHIELD_LIB is None or not hasattr(SHIELD_LIB, "xl_url_is_blocked"):
        return None
    if not url:
        return False
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        return True
    try:
        raw = url.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        return True
    return bool(SHIELD_LIB.xl_url_is_blocked(raw, len(raw)))
