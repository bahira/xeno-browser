#!/usr/bin/env python3
"""Tests for release-binaries.yml CI contract, xeno_host_dialogs, and tools/verify_gui_v9."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import verify_gui_v9  # noqa: E402
import xeno_host_dialogs as dlg  # noqa: E402


# ---------------------------------------------------------------------------
# 1. Release workflow YAML contract tests
# ---------------------------------------------------------------------------


def _load_release_workflow() -> Dict[str, Any]:
    wf_path = ROOT / ".github" / "workflows" / "release-binaries.yml"
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _job_steps_text(job: Dict[str, Any]) -> str:
    parts = []
    for step in job.get("steps") or []:
        parts.append(str(step.get("name") or ""))
        parts.append(str(step.get("run") or ""))
        parts.append(str(step.get("uses") or ""))
    return "\n".join(parts)


def test_release_workflow_decouples_macos_non_blocking() -> None:
    wf = _load_release_workflow()
    jobs = wf["jobs"]

    build_bin = jobs["build-binary"]
    matrix_include = build_bin["strategy"]["matrix"]["include"]
    matrix_oses = [item["os"] for item in matrix_include]
    assert "windows-latest" in matrix_oses
    assert "ubuntu-latest" in matrix_oses
    assert "macos-latest" not in matrix_oses

    build_macos = jobs["build-macos"]
    assert build_macos["runs-on"] == "macos-latest"
    assert build_macos["continue-on-error"] is True
    assert build_macos["timeout-minutes"] == 15
    assert "preflight" in build_macos["needs"]


def test_release_workflow_preserves_signing_preflight_and_manifests() -> None:
    wf = _load_release_workflow()
    jobs = wf["jobs"]

    preflight_text = _job_steps_text(jobs["preflight"])
    assert "MyAppVersion" in preflight_text
    assert "tools/xeno_installer.iss" in preflight_text

    build_text = _job_steps_text(jobs["build-binary"])
    assert "Sign Windows binaries before Inno Setup (Authenticode)" in build_text
    assert "https://timestamp.digicert.com" in build_text
    assert "xeno-shell.exe" in build_text
    assert "WebView2Loader.dll" in build_text
    assert "xeno_installer.iss" in build_text

    publish = jobs["publish-release"]
    needs = publish["needs"]
    assert "preflight" in needs
    assert "build-binary" in needs
    cond = str(publish.get("if") or "")
    assert "needs.preflight.result == 'success'" in cond
    assert "needs.build-binary.result == 'success'" in cond
    assert "always()" in cond

    publish_text = _job_steps_text(publish)
    assert "SHA256SUMS.txt" in publish_text
    assert "gen_pkg_manifests.py" in publish_text
    assert "release-manifests/winget/*.yaml" in publish_text
    assert "release-manifests/scoop/*.json" in publish_text

    macos_dl = next(
        step for step in publish["steps"] if step.get("with", {}).get("name") == "xeno-browser-macos-arm64"
    )
    assert macos_dl.get("continue-on-error") is True
    assert "needs.build-macos.result == 'success'" in str(macos_dl.get("if") or "")


# ---------------------------------------------------------------------------
# 2. xeno_host_dialogs unit tests (including XSS escaping)
# ---------------------------------------------------------------------------


def test_extracted_formatters_and_badges() -> None:
    assert dlg.safe_byte_count(None) == 0
    assert dlg.safe_byte_count(True) == 0
    assert dlg.safe_byte_count(-50) == 0
    assert dlg.safe_byte_count("2048.9") == 2048
    assert dlg.download_progress_pct(50, 200) == 25
    assert dlg.download_progress_pct(50, 0) is None
    row = dlg.format_download_row(
        {"state": "completed", "bytes_received": 1024 * 1024, "bytes_total": 2 * 1024 * 1024, "path": "C:/a.zip"}
    )
    assert "completed" in row
    assert " 50%" in row
    assert "C:/a.zip" in row
    assert "No downloads" in dlg.format_downloads_table_text([])

    assert dlg.format_zoom_badge(1.0) == ""
    assert dlg.format_zoom_badge(1.1) == "110%"
    assert dlg.format_zoom_badge(0.1) == ""
    assert dlg.format_zoom_badge(float("nan")) == ""
    assert "📌" in dlg.format_tab_badge(pinned=True, private=True, muted=True)
    assert "🕶" in dlg.format_tab_badge(pinned=True, private=True, muted=True)
    assert "🔇" in dlg.format_tab_badge(pinned=True, private=True, muted=True)
    assert dlg.format_tab_badge() == " "

    shortcuts = dlg.format_shortcuts_help_text(
        [{"category": "Navigation", "items": [{"keys": "Ctrl+T", "action": "New tab"}]}]
    )
    assert "=== NAVIGATION ===" in shortcuts
    assert "Ctrl+T" in shortcuts
    assert "Ctrl+/" in shortcuts

    hist_row = dlg.format_history_row({"ts": 1700000000, "title": "Example", "url": "https://example.com"})
    assert "Example" in hist_row
    assert "https://example.com" in hist_row
    assert "No history" in dlg.format_history_table_text([])

    bm_txt = dlg.format_bookmarks_table_text(
        [{"folder": "Work", "title": "Docs", "url": "https://example.org"}]
    )
    assert "[Work]" in bm_txt
    assert "https://example.org" in bm_txt
    assert "No bookmarks" in dlg.format_bookmarks_table_text([])

    settings_txt = dlg.format_settings_summary_text(
        {"doh_preset": "quad9", "fingerprint_guard": True, "cookie_auto_reject": True, "custom_workspaces": [{"id": "a"}]}
    )
    assert "quad9" in settings_txt
    assert "Custom workspaces:      1" in settings_txt
    assert "Fingerprint guard:      ON" in settings_txt

    site_txt = dlg.format_site_info_text(
        {"blocked_count": 4, "tracker_stripped": 2, "zoom": 1.25, "gpc_enabled": True},
        {"homograph": {"suspicious": True, "warning": "mixed script"}},
        shield_blocked_total=10,
        tracker_stripped_total=5,
    )
    assert "blocked (site): 4" in site_txt
    assert "Zoom: 125%" in site_txt
    assert "mixed script" in site_txt


def test_offline_error_html_escapes_xss_and_blocks_js_scheme() -> None:
    xss_url = 'javascript:alert("<script>1</script>")'
    out = dlg.build_offline_error_html(xss_url, error_status="<img src=x onerror=alert(1)>")
    assert dlg.CSP_HEADER_VALUE in out
    assert "<script>" not in out
    assert "<img " not in out
    assert 'href="javascript:' not in out
    assert "&lt;script&gt;" in out

    http_out = dlg.build_offline_error_html("https://example.com/a?x=1&y=2", "DNS_ERROR")
    assert 'class="btn"' in http_out
    assert "https://example.com/a?x=1&amp;y=2" in http_out


def test_site_storage_report_text_and_html_escaping() -> None:
    origin = 'https://evil.test/"<script>alert(1)</script>'
    snapshot = {
        "localStorage": {"count": 2, "bytes": 4096, "keys": ["theme", "<img onerror=1>"]},
        "sessionStorage": ["s1"],
        "cookies": "a=1; b=2",
        "indexedDB": ["db<script>"],
        "caches": ["v1-cache"],
        "usage_bytes": 8192,
        "quota_bytes": 1024 * 1024,
        "error": "<svg onload=alert(2)>",
    }
    purged = {"localStorage": True, "caches": 1}

    txt = dlg.format_site_storage_report_text(origin, snapshot, purged=purged)
    assert "localStorage" in txt
    assert "4.0 KiB" in txt
    assert "PURGE RESULT" in txt

    html_out = dlg.format_site_storage_report_html(origin, snapshot, purged=purged)
    assert dlg.CSP_HEADER_VALUE in html_out
    assert "<script>" not in html_out
    assert "<img " not in html_out
    assert "<svg " not in html_out
    assert "&lt;script&gt;" in html_out
    assert "&lt;svg onload=alert(2)&gt;" in html_out


def test_tls_certificate_report_text_and_html_escaping() -> None:
    cert = {
        "host": "bad.<script>.example",
        "subject": {"CN": "<b>spoof</b>"},
        "issuer": ((("CN", "CA <script>"),),),
        "san": ["*.example", "a<img>.example"],
        "not_before": "2026-01-01",
        "not_after": "2027-01-01",
        "days_remaining": 10,
        "protocol": "TLSv1.3",
        "cipher": ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256),
        "expired": False,
        "self_signed_hint": True,
        "error": "",
    }
    txt = dlg.format_tls_certificate_report_text(cert)
    assert "SELF-SIGNED" in txt
    assert "TLSv1.3" in txt
    assert "10 days" in txt

    html_out = dlg.format_tls_certificate_report_html(cert)
    assert dlg.CSP_HEADER_VALUE in html_out
    assert "<script>" not in html_out
    assert "<b>spoof</b>" not in html_out
    assert "<img>" not in html_out
    assert "&lt;b&gt;spoof&lt;/b&gt;" in html_out
    assert "SELF-SIGNED" in html_out


def test_privacy_diagnostics_and_integrity_reports() -> None:
    priv_txt = dlg.format_privacy_toggles_text(
        {"fingerprint_guard": True, "cookie_auto_reject": True, "doh_preset": "mullvad"},
        ephemeral=True,
        burn_targets=3,
    )
    assert "Fingerprint guard (#265)" in priv_txt
    assert "ON (3 target(s))" in priv_txt
    assert "MULLVAD" in priv_txt

    priv_html = dlg.format_privacy_toggles_html(
        {"fingerprint_guard": False, "doh_preset": "<script>"},
        ephemeral=False,
    )
    assert dlg.CSP_HEADER_VALUE in priv_html
    assert "<script>" not in priv_html
    assert "&lt;SCRIPT&gt;" in priv_html

    diag_info = {"version": "v9.0.0", "note": "<script>x</script>"}
    diag_txt = dlg.format_diagnostics_gui_summary_text(
        diag_info,
        {"supported": True, "gdi_objects": 2100, "user_objects": 100},
    )
    assert "WARNING" in diag_txt
    assert "2100" in diag_txt

    diag_html = dlg.format_diagnostics_gui_summary_html(
        diag_info,
        {"supported": False},
    )
    assert "UNAVAILABLE" in diag_html
    assert "<script>" not in diag_html

    integrity_result = {
        "ok": False,
        "verified": 5,
        "missing": ["missing_<x>.dll"],
        "mismatched": [{"path": "xl_dom.dll", "expected": "abcdef1234567890", "actual": "0000000000000000"}],
        "extra": ["stray.dll"],
        "errors": ["<img src=x>"],
    }
    int_txt = dlg.format_integrity_report_text(integrity_result)
    assert "FAILED" in int_txt
    assert "missing_<x>.dll" in int_txt
    assert "xl_dom.dll" in int_txt

    int_html = dlg.format_integrity_report_html(integrity_result)
    assert dlg.CSP_HEADER_VALUE in int_html
    assert "<img src=x>" not in int_html
    assert "&lt;x&gt;" in int_html
    assert "&lt;img src=x&gt;" in int_html


# ---------------------------------------------------------------------------
# 3. tools/verify_gui_v9 unit & CLI tests
# ---------------------------------------------------------------------------


def test_verify_gui_dpi_matrix_passes_all_scales() -> None:
    report = verify_gui_v9.verify_dpi_scaling_matrix()
    assert report["ok"] is True, report["errors"]
    assert report["scales"] == [100, 125, 150, 175, 200]
    snaps = report["snapshots"]
    assert snaps[0]["tab_h"] == 36
    assert snaps[-1]["tab_h"] == 72
    assert snaps[-1]["min_win_w"] == 1800
    assert snaps[-1]["min_win_h"] == 1160


def test_verify_gui_dpi_invalid_scale_raises() -> None:
    with pytest.raises(ValueError):
        verify_gui_v9.compute_dpi_layout_snapshot(0.0)


def test_verify_gui_leak_threshold_logic() -> None:
    skipped = verify_gui_v9.evaluate_handle_leak({"supported": False}, {"supported": False})
    assert skipped["ok"] is True
    assert skipped["skipped"] is True

    clean = verify_gui_v9.evaluate_handle_leak(
        {"supported": True, "gdi_objects": 100, "user_objects": 80},
        {"supported": True, "gdi_objects": 105, "user_objects": 82},
        max_gdi_delta=25,
        max_user_delta=25,
    )
    assert clean["ok"] is True
    assert clean["gdi_delta"] == 5
    assert clean["user_delta"] == 2

    leaked = verify_gui_v9.evaluate_handle_leak(
        {"supported": True, "gdi_objects": 100, "user_objects": 80},
        {"supported": True, "gdi_objects": 140, "user_objects": 82},
        max_gdi_delta=25,
        max_user_delta=25,
    )
    assert leaked["ok"] is False
    assert "gdi_delta=40" in leaked["reason"]

    ceiling = verify_gui_v9.evaluate_handle_leak(
        {"supported": True, "gdi_objects": 1995, "user_objects": 10},
        {"supported": True, "gdi_objects": 2000, "user_objects": 10},
        max_gdi_delta=25,
        max_gdi_total=2000,
    )
    assert ceiling["ok"] is False
    assert "gdi_total=2000" in ceiling["reason"]


def test_verify_gui_parse_doctor_metrics() -> None:
    m1 = verify_gui_v9.parse_shell_doctor_metrics("doctor ok\nGDI objects: 42\nUSER objects: 19\n")
    assert m1 == {"gdi_objects": 42, "user_objects": 19, "found": True}

    m2 = verify_gui_v9.parse_shell_doctor_metrics('{"gdi_objects": 7, "user_objects": 11}\n')
    assert m2 == {"gdi_objects": 7, "user_objects": 11, "found": True}

    m3 = verify_gui_v9.parse_shell_doctor_metrics("no metrics here")
    assert m3["found"] is False


def test_verify_gui_missing_shell_path_fails_cleanly(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist-xeno-shell.exe"
    res = verify_gui_v9.run_shell_checks(str(missing))
    assert res["ok"] is False
    assert "not found" in res["error"].lower()


def test_verify_gui_cli_json_output() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "verify_gui_v9.py"), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["dpi_scaling"]["scales"] == [100, 125, 150, 175, 200]
    assert payload["shell_checks"]["skipped"] is True
