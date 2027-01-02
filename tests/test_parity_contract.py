"""#300 Cross-shell parity contract between Python host, Rust xeno-shell, and C99 kernels."""

from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_native_host as host
from xeno_power_features import DEFAULT_BANGS


def _read(rel_path: str) -> str:
    with open(os.path.join(ROOT, rel_path), "r", encoding="utf-8") as fh:
        return fh.read()


def test_parity_version_strings():
    import xeno_updater

    host_src = _read("xeno_native_host.py")
    assert 'XENO_CURRENT_VERSION = "v10.0.0"' in host_src
    assert xeno_updater.CURRENT_VERSION == "v10.0.0"

    cargo_src = _read("native_host_rs/Cargo.toml")
    assert 'version = "10.0.0"' in cargo_src

    rust_main_src = _read("native_host_rs/src/main.rs")
    assert 'SHELL_VERSION: &str = "v10.0.0"' in rust_main_src


def test_parity_v9_privacy_defaults():
    store_src = _read("native_host_rs/src/store.rs")
    assert "DEFAULT_COOKIE_AUTO_REJECT: bool = true;" in store_src
    assert "DEFAULT_FINGERPRINT_GUARD: bool = false;" in store_src
    assert host.DEFAULT_COOKIE_AUTO_REJECT is True
    assert host.DEFAULT_FINGERPRINT_GUARD is False

    import tempfile

    with tempfile.TemporaryDirectory() as td:
        defaults = host.load_host_prefs(td)
    assert defaults["cookie_auto_reject"] is True
    assert defaults["fingerprint_guard"] is False


def test_parity_shared_default_search_bangs():
    shared_bangs = ("!gh", "!w", "!yt", "!mdn", "!so", "!ddg")
    rust_src = _read("native_host_rs/src/win32_shell.rs")
    for bang in shared_bangs:
        assert bang in DEFAULT_BANGS, f"Missing {bang} in Python DEFAULT_BANGS"
        assert f'"{bang}" =>' in rust_src, f"Missing {bang} in Rust win32_shell.rs"


def test_parity_key_shortcuts():
    rust_src = _read("native_host_rs/src/win32_shell.rs")
    # Label in Rust shortcut cheat-sheet + Python match_shortcut expectation
    parity_map = [
        ("Ctrl+Shift+N", (True, True, False, "N"), "private_tab"),
        ("Ctrl+Shift+D", (True, True, False, "D"), "force_dark"),
        ("Ctrl+Shift+R", (True, True, False, "R"), "reading_list"),
        ("Ctrl+Shift+E", (True, True, False, "E"), "domain_notes"),
        ("Ctrl+Shift+H", (True, True, False, "H"), "closed_tabs_picker"),
        ("Shift+Esc", (False, True, False, "Escape"), "task_manager"),
        ("Ctrl+P", (True, False, False, "P"), "print"),
        ("Ctrl+H", (True, False, False, "H"), "history"),
        ("Ctrl+J", (True, False, False, "J"), "downloads"),
        ("Ctrl+/", (True, False, False, "OemQuestion"), "shortcuts_help"),
    ]
    for label, combo, expected_action in parity_map:
        assert label in rust_src, f"Missing {label} in Rust win32_shell.rs"
        assert host.match_shortcut(*combo) == expected_action, f"Mismatch for {label} in Python"

    # Ctrl+Alt+R is documented in Rust for the C99 XL-Engine reader;
    # Python intentionally blocks Ctrl+Alt+* for French AZERTY AltGr safety.
    assert "Ctrl+Alt+R" in rust_src
    assert host.match_shortcut(True, False, True, "R") is None


def test_parity_seven_c99_kernels_header_vs_spec():
    header_src = _read("kernels/xeno_kernels.h")
    spec_src = _read("xeno-browser.spec")

    declared_c_sources = re.findall(r"/\*\s*kernels/([a-z0-9_]+\.c)", header_src)
    assert len(declared_c_sources) == 7, f"Expected 7 kernels in header, got {declared_c_sources}"

    expected_dll_basenames = {
        "xl_browser_runtime.c": "xl_browser",
        "xl_html_shield.c": "xl_html_shield",
        "xl_dom.c": "xl_dom",
        "xl_css.c": "xl_css",
        "xl_paint.c": "xl_paint",
        "xl_layout.c": "xl_layout",
        "xeno_media_codec.c": "xeno_media",
    }
    assert set(declared_c_sources) == set(expected_dll_basenames.keys())

    for base in expected_dll_basenames.values():
        assert f"kernels/{base}.dll" in spec_src, f"Missing Windows DLL for {base} in xeno-browser.spec"
        assert f"kernels/lib{base}.so" in spec_src, f"Missing Linux .so for {base} in xeno-browser.spec"
        assert f"kernels/lib{base}.dylib" in spec_src, f"Missing macOS .dylib for {base} in xeno-browser.spec"
