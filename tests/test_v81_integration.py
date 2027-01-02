"""Integration tests for XENO-Browser v8.1.0 wiring in xeno_native_host.py."""

from __future__ import annotations

import ast
import json
import os
import sys
from typing import Dict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_native_host as host


def _extract_fn_sources(path: str) -> Dict[str, str]:
    """Fast O(N) line-slicing AST extractor (never uses O(N^2) ast.get_source_segment)."""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    lines = src.splitlines(keepends=True)
    tree = ast.parse(src, filename=path)
    out: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.end_lineno is not None:
            out[node.name] = "".join(lines[node.lineno - 1 : node.end_lineno])
    return out


def test_v81_version_fallback_packaging_and_shift_left():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert 'XENO_CURRENT_VERSION = "v10.0.0"' in src

    spec_path = os.path.join(ROOT, "xeno-browser.spec")
    with open(spec_path, "r", encoding="utf-8") as fh:
        spec_src = fh.read()
    assert '"xeno_security_audit"' in spec_src
    assert '"xeno_smart_ux"' in spec_src

    sl_path = os.path.join(ROOT, ".shift-left.json")
    with open(sl_path, "r", encoding="utf-8") as fh:
        sl = json.load(fh)
    py_mods = sl.get("python_modules", [])
    assert "xeno_security_audit.py" in py_mods
    assert "xeno_smart_ux.py" in py_mods
    v81_tests = sl.get("v81_tests", [])
    for expected in (
        "tests/test_security_audit_v81.py",
        "tests/test_smart_ux_v81.py",
        "tests/test_mcp_v2_resources.py",
        "tests/test_chaos_faults_v81.py",
        "tests/test_xl_v81_engine.py",
        "tests/test_v81_integration.py",
        "tests/test_parity_contract.py",
    ):
        assert expected in v81_tests
        assert os.path.isfile(os.path.join(ROOT, expected))


def test_v81_closed_tabs_picker_shortcut_and_altgr_safety():
    assert host.match_shortcut(True, True, False, "H") == "closed_tabs_picker"
    # Existing Ctrl+Shift+T and Ctrl+H remain intact with zero collision
    assert host.match_shortcut(True, True, False, "T") == "reopen_tab"
    assert host.match_shortcut(True, False, False, "H") == "history"
    # French AZERTY AltGr (Ctrl+Alt) must NEVER trigger shortcuts
    assert host.match_shortcut(True, False, True, "H") is None
    assert host.match_shortcut(True, True, True, "H") is None
    assert host.match_shortcut(True, False, True, "R") is None


def test_v81_omnibox_instant_calc_and_palette():
    res = host.eval_instant_answer("21 * 2")
    assert res is not None and res["result"] == "42"

    base_res = host.eval_instant_answer("255 to hex")
    assert base_res is not None and base_res["result"] == "0xff"

    unit_res = host.eval_instant_answer("100 c to f")
    assert unit_res is not None and "212" in unit_res["result"]

    palette = host.build_command_palette_results("6 * 7", {"perso": []})
    assert palette
    assert palette[0]["kind"] == "calc"
    assert palette[0]["result"] == "42"

    cmd_ids = {c.get("id") for c in host.PALETTE_COMMANDS}
    assert "closed_tabs_picker" in cmd_ids
    assert "open_diagnostics" in cmd_ids


def test_v81_frecency_history_suggestions_and_fallback():
    # Legacy rows lacking visit counts must not raise
    legacy = [
        {"title": "Alpha", "url": "https://alpha.example/"},
        {"title": "Alpha Dup", "url": "https://alpha.example/"},
        {"title": "Beta", "url": "https://beta.example/"},
    ]
    out_legacy = host.filter_history_suggestions(legacy, limit=8)
    assert len(out_legacy) == 2
    assert {u for _, u in out_legacy} == {"https://alpha.example/", "https://beta.example/"}

    # Frequent + recent item ranks ahead of stale low-visit item
    ranked_rows = [
        {"title": "Old Rare", "url": "https://old.example/", "visits": 1, "age_hours": 500.0},
        {"title": "Hot Recent", "url": "https://hot.example/", "visits": 50, "age_hours": 0.5, "typed": True},
    ]
    out_ranked = host.filter_history_suggestions(ranked_rows, limit=8)
    assert out_ranked[0][1] == "https://hot.example/"


def test_v81_redirect_unwrapper_inside_normalize_nav_url_with_meta():
    wrapped = "https://www.google.com/url?q=https%3A%2F%2Fexample.com%2Fdoc%3Futm_source%3Dmail%26id%3D7"
    cleaned, stripped = host.normalize_nav_url_with_meta(wrapped, strip_trackers=True)
    assert cleaned == "https://example.com/doc?id=7"
    assert "utm_source" in stripped

    # Unsafe javascript: redirect target must NEVER be unwrapped
    unsafe_wrap = "https://www.google.com/url?q=javascript%3Aalert(1)"
    safe_out, _ = host.normalize_nav_url_with_meta(unsafe_wrap, strip_trackers=True)
    assert not safe_out.lower().startswith("javascript:")

    # xeno://diagnostics resolves directly
    diag_url, diag_stripped = host.normalize_nav_url_with_meta("XENO://DIAGNOSTICS/health")
    assert diag_url == "xeno://diagnostics"
    assert diag_stripped == []


def test_v81_never_sleep_whitelist_in_find_idle_tabs_to_sleep():
    now = 20_000.0
    tabs = [
        {"url": "https://meet.google.com/abc-def", "sleeping": False, "pinned": False, "last_active_ts": now - 9999},
        {"url": "https://discord.com/channels/1", "sleeping": False, "pinned": False, "last_active_ts": now - 9999},
        {"url": "https://custom.keep.example/work", "sleeping": False, "pinned": False, "last_active_ts": now - 9999},
        {"url": "https://news.ycombinator.com/", "sleeping": False, "pinned": False, "last_active_ts": now - 9999},
    ]
    due = host.find_idle_tabs_to_sleep(
        tabs,
        active_idx=3,
        now_ts=now,
        idle_minutes=10,
        sleep_whitelist=["custom.keep.example"],
    )
    assert due == []

    # Active moved elsewhere -> only non-whitelisted tab sleeps
    due2 = host.find_idle_tabs_to_sleep(
        tabs,
        active_idx=0,
        now_ts=now,
        idle_minutes=10,
        sleep_whitelist=["custom.keep.example"],
    )
    assert due2 == [3]


def test_v81_find_in_page_js_case_sensitive_and_regex():
    js_default = host.build_find_in_page_js("Hello")
    assert "const cs = false;" in js_default
    assert "const rx = false;" in js_default
    assert "CSS.highlights" in js_default

    js_cs = host.build_find_in_page_js("Hello", direction=1, case_sensitive=True)
    assert "const cs = true;" in js_cs
    assert "const rx = false;" in js_cs
    assert "const dir = 1;" in js_cs

    js_rx = host.build_find_in_page_js(r"foo\d+</script>", direction=-1, case_sensitive=True, use_regex=True)
    assert "const cs = true;" in js_rx
    assert "const rx = true;" in js_rx
    assert "new RegExp(q" in js_rx
    assert "invalid_regex: true" in js_rx
    assert "catch (_)" in js_rx
    assert "</script>" not in js_rx
    assert "\\u003c/script>" in js_rx


def test_v81_navigation_firewall_and_site_security_audit():
    ok_https, _ = host.check_host_navigation_firewall("https://example.com/")
    assert ok_https is True

    ok_js, reason_js = host.check_host_navigation_firewall("javascript:alert(1)")
    assert ok_js is False and "javascript" in reason_js

    ok_auth, reason_auth = host.check_host_navigation_firewall("https://user:pass@evil.example/login")
    assert ok_auth is False and reason_auth == "embedded_credentials"

    ok_data, _ = host.check_host_navigation_firewall("data:text/html,<script>alert(1)</script>")
    assert ok_data is False

    audit = host.build_site_security_audit(
        "https://xn--pple-43d.com/",
        headers={
            "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
            "Content-Security-Policy": "default-src 'self'",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=()",
            "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Embedder-Policy": "require-corp",
        },
    )
    assert audit["homograph"]["punycode"] is True
    assert audit["headers"]["grade"] == "A+"


def test_v81_download_filename_deception_guard():
    assert host.is_dangerous_download_ext("report.pdf") is False
    assert host.is_dangerous_download_ext("invoice.pdf.exe") is True
    assert host.is_dangerous_download_ext("document\u202efdp.exe") is True

    dbl = host.inspect_host_download("invoice.pdf.exe")
    assert dbl["safe"] is False and dbl["double_extension"] is True

    rtl = host.inspect_host_download("photo\u202egnp.scr")
    assert rtl["safe"] is False and rtl["rtl_override"] is True


def test_v81_diagnostics_html_csp_and_secret_redaction():
    fake_tok = "gh" + "p_" + "A" * 30
    raw_html = host.render_diagnostics_page({
        "version": "v8.1.0",
        "token": fake_tok,
        "xss": "<script>alert(1)</script>",
    })
    assert "Content-Security-Policy" in raw_html
    assert "default-src 'none'" in raw_html
    assert fake_tok not in raw_html
    assert "[REDACTED_GITHUB_TOKEN]" in raw_html
    assert "<script>alert(1)</script>" not in raw_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in raw_html

    print_js = host.build_print_inject_js()
    assert "__xeno_clean_print_css" in print_js
    assert "@media print" in print_js


def test_v81_mute_background_tabs_pref_default_and_persistence(tmp_path):
    defaults = host.load_host_prefs(str(tmp_path))
    assert defaults["mute_background_tabs"] is False

    host.save_host_prefs(str(tmp_path), {"mute_background_tabs": True})
    assert host.load_host_prefs(str(tmp_path))["mute_background_tabs"] is True

    host.save_host_prefs(str(tmp_path), {"mute_background_tabs": "not-a-bool"})
    assert host.load_host_prefs(str(tmp_path))["mute_background_tabs"] is False


def test_v81_bitmap_safety_preserved():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    fns = _extract_fn_sources(host_path)

    assert "old.Dispose()" not in fns["_fav_cache_put"]
    assert "ev_bmp.Dispose()" not in fns["_fav_cache_put"]
    assert "_retired_bmps.append" in fns["_fav_cache_put"]
    assert "_retired_bmps" in fns["_on_closed"]
    assert "qr_bmp.Dispose()" not in fns["open_qr_share_dialog"]
    assert "_retired_bmps.append(qr_bmp)" in fns["open_qr_share_dialog"]

    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "form.FormClosed += _on_closed" in src
