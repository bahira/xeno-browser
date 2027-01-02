"""Integration tests for XENO-Browser v9.0.0 wiring in xeno_native_host.py."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
import zlib
from typing import Dict
from unittest.mock import patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_native_host as host
import xeno_updater
from xvm_mmap_vault import XVMMmapVault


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


def test_v9_version_packaging_and_shift_left():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        host_src = fh.read()
    assert 'XENO_CURRENT_VERSION = "v10.0.0"' in host_src
    assert host.XENO_CURRENT_VERSION == "v10.0.0"
    assert xeno_updater.CURRENT_VERSION == "v10.0.0"
    assert "v8.2.0" not in host_src

    spec_path = os.path.join(ROOT, "xeno-browser.spec")
    with open(spec_path, "r", encoding="utf-8") as fh:
        spec_src = fh.read()
    for mod in ("xeno_offline_reader", "xeno_privacy_v9", "xeno_host_dialogs"):
        assert f'"{mod}"' in spec_src, f"Missing {mod} in xeno-browser.spec hiddenimports"

    sl_path = os.path.join(ROOT, ".shift-left.json")
    with open(sl_path, "r", encoding="utf-8") as fh:
        sl = json.load(fh)
    py_mods = sl.get("python_modules", [])
    for mod_file in ("xeno_offline_reader.py", "xeno_privacy_v9.py", "xeno_host_dialogs.py"):
        assert mod_file in py_mods, f"Missing {mod_file} in .shift-left.json python_modules"
    assert "tests/test_v9_integration.py" in sl.get("v9_tests", [])

    cmd_ids = {c.get("id") for c in host.PALETTE_COMMANDS}
    assert {"offline_reader", "verify_integrity", "privacy_summary"} <= cmd_ids


def test_v9_host_dialogs_delegation():
    assert host.safe_byte_count("42") == 42
    assert host.safe_byte_count(-5) == 0
    assert host.download_progress_pct(50, 200) == 25
    assert host.download_progress_pct(50, 0) is None
    assert "50%" in host.format_download_row(
        {"state": "in_progress", "bytes_received": 512, "bytes_total": 1024, "path": "a.zip"}
    )
    assert host.format_zoom_badge(1.25) == "125%"
    assert host.format_zoom_badge(1.0) == ""
    badge = host.format_tab_badge(private=True, muted=True, pinned=True)
    assert "📌" in badge and "🕶" in badge and "🔇" in badge

    err_html = host.build_offline_error_html("https://example.org/?q=<b>1</b>", "Offline<x>")
    assert "Content-Security-Policy" in err_html
    assert "<b>1</b>" not in err_html
    assert "&lt;b&gt;1&lt;/b&gt;" in err_html


def test_v9_site_storage_inspect_purge_and_reports():
    js_inspect = host.build_site_storage_inspect_script("https://Example.COM:443")
    assert "https://example.com" in js_inspect
    assert "origin_mismatch" in js_inspect
    assert "localStorage" in js_inspect

    js_purge = host.build_site_storage_purge_script("https://example.com")
    assert "https://example.com" in js_purge
    assert "origin_mismatch" in js_purge

    with pytest.raises(ValueError):
        host.build_site_storage_inspect_script("javascript:alert(1)")
    with pytest.raises(ValueError):
        host.build_site_storage_purge_script("https://*.example.com")

    rep = host.render_site_storage_report(
        "https://example.com",
        {
            "localStorage": {"count": 2, "bytes": 128, "keys": ["theme", "<script>x</script>"]},
            "cookies": {"count": 1, "keys": ["sid"]},
        },
        purged={"localStorage": True, "cookies": 1},
    )
    assert "localStorage" in rep["text"]
    assert "PURGE RESULT" in rep["text"]
    assert "Content-Security-Policy" in rep["html"]
    assert "<script>x</script>" not in rep["html"]
    assert "&lt;script&gt;x&lt;/script&gt;" in rep["html"]


def test_v9_tls_cert_inspector_and_site_info_wiring():
    bad = host.inspect_site_tls_certificate("http://example.com")
    assert bad["error"]

    fake_cert = {
        "host": "example.com",
        "port": 443,
        "subject": {"CN": "example.com"},
        "issuer": {"CN": "Example CA"},
        "san": ["example.com", "www.example.com"],
        "not_before": "2026-01-01T00:00:00+00:00",
        "not_after": "2027-12-31T00:00:00+00:00",
        "days_remaining": 365,
        "protocol": "TLSv1.3",
        "cipher": "TLS_AES_256_GCM_SHA384",
        "expired": False,
        "self_signed_hint": False,
        "error": None,
    }
    with patch.object(host, "_pv9_inspect_tls_certificate", return_value=fake_cert):
        cert = host.inspect_site_tls_certificate("https://example.com")
    assert cert["protocol"] == "TLSv1.3"
    rep = host.render_tls_certificate_report(cert)
    assert "VALID" in rep["text"]
    assert "TLSv1.3" in rep["text"]
    assert "Content-Security-Policy" in rep["html"]
    assert "example.com" in rep["html"]

    fns = _extract_fn_sources(os.path.join(ROOT, "xeno_native_host.py"))
    si_src = fns["open_site_info_dialog"]
    assert "inspect_site_tls_certificate" in si_src
    assert "render_tls_certificate_report" in si_src
    assert "build_site_storage_inspect_script" in si_src
    assert "build_site_storage_purge_script" in si_src
    assert "render_site_storage_report" in si_src
    assert "verify_integrity_interactive" in si_src


def test_v9_privacy_prefs_defaults_and_scripts(tmp_path):
    assert host.DEFAULT_FINGERPRINT_GUARD is False
    assert host.DEFAULT_COOKIE_AUTO_REJECT is True

    defaults = host.load_host_prefs(str(tmp_path))
    assert defaults["fingerprint_guard"] is False
    assert defaults["cookie_auto_reject"] is True

    host.save_host_prefs(str(tmp_path), {"fingerprint_guard": True, "cookie_auto_reject": False})
    loaded = host.load_host_prefs(str(tmp_path))
    assert loaded["fingerprint_guard"] is True
    assert loaded["cookie_auto_reject"] is False

    # Invalid types revert strictly to safe defaults
    host.save_host_prefs(str(tmp_path), {"fingerprint_guard": "yes", "cookie_auto_reject": 0})
    bad_loaded = host.load_host_prefs(str(tmp_path))
    assert bad_loaded["fingerprint_guard"] is False
    assert bad_loaded["cookie_auto_reject"] is True

    fp_off = host.build_fingerprint_guard_script(False)
    assert "__xenoFingerprintGuardEnabled = false" in fp_off
    fp_on = host.build_fingerprint_guard_script(True)
    assert "__xenoFingerprintGuardInstalled" in fp_on
    assert "hardwareConcurrency" in fp_on

    car_on = host.build_cookie_auto_reject_script(True)
    car_low = car_on.lower()
    assert "__xenocookieautorejectinstalled" in car_low
    assert "reject all" in car_low
    for forbidden in ("accept all", "allow all", "tout accepter", "alle akzeptieren", "aceptar todo"):
        assert forbidden not in car_low

    car_off = host.build_cookie_auto_reject_script(False)
    assert "__xenoCookieAutoRejectEnabled = false" in car_off

    tog = host.render_privacy_toggles_report(defaults, ephemeral=True, burn_targets=2)
    assert "Fingerprint guard" in tog["text"] and "OFF" in tog["text"]
    assert "Cookie auto-reject" in tog["text"] and "ON" in tog["text"]
    assert "2 target(s)" in tog["text"]
    assert "Content-Security-Policy" in tog["html"]


def test_v9_burn_on_close_registry_and_host_wiring(tmp_path):
    reg = host.create_burn_on_close_registry(allowed_base=str(tmp_path))
    assert reg is not None
    burn_dir = reg.register_temp_dir("xeno_test_burn_")
    secret = burn_dir / "ephemeral.tmp"
    secret.write_bytes(b"transient-session-secret")
    assert secret.exists()

    summary = reg.burn()
    assert not summary["errors"]
    assert not burn_dir.exists()
    assert not secret.exists()

    fns = _extract_fn_sources(os.path.join(ROOT, "xeno_native_host.py"))
    assert "create_burn_on_close_registry" in fns["_run_unified_win32_host_sta"]
    assert "burn_registry.burn()" in fns["_on_closed"]


def test_v9_integrity_manifest_and_report(tmp_path):
    mod_file = tmp_path / "dummy_kernel.dll"
    mod_file.write_bytes(b"kernel-payload-v9")

    manifest = host.generate_host_integrity_manifest([str(mod_file)], base_dir=str(tmp_path))
    assert manifest["algorithm"] == "sha256"
    ok_res = host.verify_host_integrity_manifest(manifest, base_dir=str(tmp_path))
    assert ok_res["ok"] is True
    assert "dummy_kernel.dll" in ok_res["verified"]

    ok_rep = host.render_integrity_report(ok_res)
    assert "VERIFIED" in ok_rep["text"]
    assert "Content-Security-Policy" in ok_rep["html"]

    mod_file.write_bytes(b"tampered-payload")
    bad_res = host.verify_host_integrity_manifest(manifest, base_dir=str(tmp_path))
    assert bad_res["ok"] is False
    assert "dummy_kernel.dll" in bad_res["tampered"]
    bad_rep = host.render_integrity_report(bad_res)
    assert "FAILED" in bad_rep["text"]
    assert "dummy_kernel.dll" in bad_rep["html"]


def test_v9_gui_resources_in_diagnostics_and_task_manager():
    fake_gui = {"gdi_objects": 123, "user_objects": 45, "supported": True}
    fake_tok = "gh" + "p_" + "Q" * 30
    with patch.object(host, "_pv9_get_process_gui_resources", return_value=fake_gui):
        res = host.collect_gui_resources()
    assert res == fake_gui

    diag_html = host.render_diagnostics_page(
        {
            "version": "v10.0.0",
            "token": fake_tok,
            "xss": "<img src=x onerror=alert(1)>",
            "gui_resources": fake_gui,
        }
    )
    assert "Content-Security-Policy" in diag_html
    assert "123" in diag_html and "45" in diag_html
    assert fake_tok not in diag_html
    assert "[REDACTED_GITHUB_TOKEN]" in diag_html
    assert "<img src=x onerror=alert(1)>" not in diag_html

    gui_rep = host.render_diagnostics_gui_report({"version": "v10.0.0", "token": fake_tok}, fake_gui)
    assert "GDI objects" in gui_rep["text"] and "123" in gui_rep["text"]
    assert fake_tok not in gui_rep["text"]
    assert "Content-Security-Policy" in gui_rep["html"]

    fns = _extract_fn_sources(os.path.join(ROOT, "xeno_native_host.py"))
    assert "collect_gui_resources" in fns["_build_current_diagnostics_html"]
    assert "collect_gui_resources" in fns["open_task_manager_dialog"]
    assert "GDI:" in fns["open_task_manager_dialog"]
    assert "USER:" in fns["open_task_manager_dialog"]


def test_v9_offline_reader_vault_and_fallback(tmp_path):
    assert host._normalize_nav_url("xeno://offline") == "xeno://offline"
    # French AZERTY AltGr safety must remain intact in Python match_shortcut
    assert host.match_shortcut(True, False, True, "R") is None

    # Missing vault file falls back gracefully
    missing_vault = host.render_offline_reader_view(
        "https://example.org/doc",
        vault_or_path=str(tmp_path / "missing.mmap"),
    )
    assert missing_vault["ok"] is False
    assert missing_vault["fallback"] is True
    assert "Content-Security-Policy" in missing_vault["safe_html"]

    # Real XVMMmapVault round-trip
    vault_path = str(tmp_path / "xvm_vault.mmap")
    vault = XVMMmapVault(vault_path)
    try:
        payload = json.dumps(
            {
                "title": "XENO P4 Offline Doc",
                "html": "<html><head><title>XENO P4 Offline Doc</title></head><body><h1>Hello P4</h1><p>Cached offline body.</p></body></html>",
            }
        ).encode("utf-8")
        vault.put_raw(
            "https://example.org/doc",
            zlib.compress(payload),
            len(payload),
            hashlib.sha256(payload).hexdigest(),
        )
    finally:
        vault.close()

    urls = host.list_offline_reader_urls(vault_path)
    assert urls == ["https://example.org/doc"]

    rendered = host.render_offline_reader_view(
        "https://example.org/doc",
        vault_or_path=vault_path,
        width=320,
        height=240,
        emit_png=False,
    )
    assert rendered["ok"] is True
    assert rendered["fallback"] is False
    assert rendered["title"] == "XENO P4 Offline Doc"
    assert "Cached offline body." in rendered["safe_html"]

    missing_entry = host.render_offline_reader_view(
        "https://example.org/not-cached",
        vault_or_path=vault_path,
        emit_png=False,
    )
    assert missing_entry["ok"] is False
    assert missing_entry["fallback"] is True
    assert "Content-Security-Policy" in missing_entry["safe_html"]


def test_v9_bitmap_safety_preserved():
    fns = _extract_fn_sources(os.path.join(ROOT, "xeno_native_host.py"))
    assert "old.Dispose()" not in fns["_fav_cache_put"]
    assert "ev_bmp.Dispose()" not in fns["_fav_cache_put"]
    assert "_retired_bmps.append" in fns["_fav_cache_put"]
    assert "_retired_bmps" in fns["_on_closed"]
    assert "qr_bmp.Dispose()" not in fns["open_qr_share_dialog"]
    assert "_retired_bmps.append(qr_bmp)" in fns["open_qr_share_dialog"]
