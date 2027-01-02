"""Integration tests for XENO-Browser v10.0.0 wiring in xeno_native_host.py."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import sys
import time
import zipfile
import zlib
from typing import Any, Dict

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_native_host as host
import xeno_updater
from xvm_mmap_vault import XVMMmapVault


def _extract_fn_sources(path: str) -> Dict[str, str]:
    """Fast O(N) line-slicing AST extractor."""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    lines = src.splitlines(keepends=True)
    tree = ast.parse(src, filename=path)
    out: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.end_lineno is not None:
            out[node.name] = "".join(lines[node.lineno - 1 : node.end_lineno])
    return out


def test_v10_version_packaging_shift_left_and_palette():
    host_src = open(os.path.join(ROOT, "xeno_native_host.py"), "r", encoding="utf-8").read()
    assert 'XENO_CURRENT_VERSION = "v11.0.0"' in host_src
    assert host.XENO_CURRENT_VERSION == "v11.0.0"
    assert xeno_updater.CURRENT_VERSION == "v11.0.0"
    assert "v11.0.0" in xeno_updater.USER_AGENT

    spec_src = open(os.path.join(ROOT, "xeno-browser.spec"), "r", encoding="utf-8").read()
    for mod in ("xeno_telemetry_v10", "xeno_ux_v10"):
        assert f'"{mod}"' in spec_src, f"Missing {mod} in xeno-browser.spec"

    sl = json.loads(open(os.path.join(ROOT, ".shift-left.json"), "r", encoding="utf-8").read())
    py_mods = sl.get("python_modules", [])
    for mod_file in ("xeno_telemetry_v10.py", "xeno_ux_v10.py"):
        assert mod_file in py_mods, f"Missing {mod_file} in .shift-left.json"
    v10_tests = sl.get("v10_tests", [])
    assert "tests/test_v10_integration.py" in v10_tests
    assert "tests/test_parity_contract.py" in v10_tests

    cmd_ids = {c.get("id") for c in host.PALETTE_COMMANDS}
    assert {
        "domain_switcher",
        "unified_search",
        "profiles_manager",
        "cold_start_report",
        "crash_dumps",
        "page_transforms",
        "export_profile",
    } <= cmd_ids


def test_v10_strict_csp_on_all_internal_pages_and_xss_audit(tmp_path):
    strict = host.STRICT_INTERNAL_CSP
    assert strict == "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"

    ntp = host.render_speed_dial_ntp(
        [{"title": "GitHub <script>x</script>", "url": "https://github.com/"}],
        stats={"Tabs": 3},
    )
    assert strict in ntp
    assert host.audit_host_internal_page(ntp, page_name="ntp")["ok"] is True

    diag = host.render_diagnostics_page({"version": "v10.0.0", "xss": "<script>alert(1)</script>"})
    assert strict in diag
    assert "<script>alert(1)</script>" not in diag
    assert host.audit_host_internal_page(diag, page_name="diagnostics")["ok"] is True

    err = host.build_offline_error_html("https://example.org/?a=<b>", "offline")
    assert strict in err
    assert host.audit_host_internal_page(err, page_name="offline_error")["ok"] is True

    js_page = host.render_json_or_markdown_page('{"k": "<script>1</script>"}', content_type="json")
    assert strict in js_page
    assert "<script>1</script>" not in js_page
    assert host.audit_host_internal_page(js_page, page_name="json_viewer")["ok"] is True

    md_page = host.render_json_or_markdown_page("# Title\n\n<script>bad()</script>", content_type="markdown")
    assert strict in md_page
    assert "<script>bad()</script>" not in md_page
    assert host.audit_host_internal_page(md_page, page_name="md_viewer")["ok"] is True

    vault_path = str(tmp_path / "xvm_vault.mmap")
    vault = XVMMmapVault(vault_path)
    try:
        payload = json.dumps(
            {"title": "Offline v10", "html": "<html><body><h1>Hi</h1><p>Safe text.</p></body></html>"}
        ).encode("utf-8")
        vault.put_raw(
            "https://example.org/v10",
            zlib.compress(payload),
            len(payload),
            hashlib.sha256(payload).hexdigest(),
        )
    finally:
        vault.close()

    off_view = host.render_offline_reader_view("https://example.org/v10", vault_or_path=vault_path)
    assert off_view["ok"] is True
    assert strict in off_view["safe_html"]
    assert host.audit_host_internal_page(off_view["safe_html"], page_name="offline_reader")["ok"] is True


def test_v10_telemetry_budget_profiler_crash_logger_watchdog_and_portable_profile(tmp_path):
    budget = host.collect_memory_budget(tab_count=10, budget_mb=200.0)
    assert "rss_mb" in budget or "rss" in budget
    mem_rep = host.render_memory_budget_report(budget)
    assert mem_rep["text"]
    assert host.STRICT_INTERNAL_CSP in mem_rep["html"]

    prof = host.create_cold_start_profiler()
    assert prof is not None
    prof.mark("init")
    prof.mark("shown")
    summary = prof.summary()
    cs_rep = host.render_cold_start_report(summary, budget_ms=400.0)
    assert cs_rep["text"]
    assert host.STRICT_INTERNAL_CSP in cs_rep["html"]

    crash_dir = tmp_path / "crashes"
    ring = host.create_crash_ring_buffer(str(crash_dir), max_files=3)
    assert ring is not None
    fake_tok = "gh" + "p_" + "Z" * 30
    ring.write_crash_report(f"boom token={fake_tok}", category="ui")
    dumps = ring.list_reports()
    assert len(dumps) == 1
    assert fake_tok not in json.dumps(dumps)
    cd_rep = host.render_crash_dumps_report(dumps, dump_dir=str(crash_dir), max_files=3)
    assert cd_rep["text"]
    assert host.STRICT_INTERNAL_CSP in cd_rep["html"]

    log_dir = tmp_path / "logs"
    logger = host.create_structured_logger(str(log_dir))
    assert logger is not None
    logger.info("startup", {"version": "v10.0.0"})
    assert logger.read_recent(limit=5)

    wd = host.create_ui_heartbeat_watchdog(stall_threshold_ms=500.0, poll_interval_ms=50.0)
    assert wd is not None
    wd.start()
    wd.beat()
    wd.stop()
    assert isinstance(wd.get_stalls(), list)

    prof_dir = tmp_path / "profile"
    prof_dir.mkdir()
    stale = prof_dir / "orphan.tmp"
    stale.write_bytes(b"stale")
    old_ts = time.time() - 48 * 3600
    os.utime(stale, (old_ts, old_ts))
    sweep = host.run_startup_cache_sweep(str(prof_dir), max_age_hours=24.0)
    assert not stale.exists()
    assert sweep

    diff = host.diff_host_profile_configs({"a": 1, "b": 2}, {"b": 3, "c": 4})
    assert "c" in diff["added"] and "a" in diff["removed"] and "b" in diff["changed"]
    merged = host.merge_host_profile_configs({"a": 1, "b": 2}, {"b": 3, "c": 4}, prefer="overlay")
    assert merged == {"a": 1, "b": 3, "c": 4}

    (prof_dir / "host_prefs.json").write_text('{"auto_sleep_minutes": 10}', encoding="utf-8")
    zip_out = tmp_path / "portable.zip"
    exp = host.export_host_portable_profile(str(prof_dir), str(zip_out), include_vault=False)
    assert zip_out.is_file()
    assert exp
    with zipfile.ZipFile(zip_out, "r") as zf:
        assert zf.namelist()
    restored = tmp_path / "restored"
    imp = host.import_host_portable_profile(str(zip_out), str(restored))
    assert imp
    assert (restored / "host_prefs.json").is_file()


def test_v10_ux_stores_clipboard_domain_switcher_and_offline_recovery(tmp_path):
    pool = host.create_preview_favicon_pool(max_workers=2, max_cache=16, fetcher=lambda _u: b"PNG")
    assert pool is not None
    try:
        assert pool.fetch_sync("http://abc123.onion/favicon.ico") is None
        assert pool.fetch_sync("http://127.0.0.1/favicon.ico") is None
    finally:
        pool.shutdown()

    typo = host.create_site_typography_store(str(tmp_path / "typo.json"))
    assert typo is not None
    typo.set("https://example.org", text_scale=1.2, min_font_px=14)
    assert typo.build_js_for_origin("https://example.org")
    assert host.build_host_text_zoom_js(1.15, 13)

    ident = host.create_identity_profile_store(str(tmp_path / "ids.json"), use_dpapi=False)
    assert ident is not None
    added = ident.add_profile({"label": "Work", "email": "alice@example.org", "name": "Alice"})
    raw_disk = (tmp_path / "ids.json").read_text(encoding="utf-8")
    assert "alice@example.org" not in raw_disk
    assert ident.get_profile(added["id"])["email"] == "alice@example.org"

    assert host.suggest_clipboard_url("  https://example.org/docs  ") == "https://example.org/docs"
    assert host.suggest_clipboard_url("javascript:alert(1)") is None
    assert host.suggest_clipboard_url("https://example.org/docs", current_url="https://example.org/docs") is None

    presets = host.get_ua_presets()
    assert {"default", "chrome_win", "firefox_linux", "mobile_android", "legacy_intranet"} <= set(presets.keys())
    ua_store = host.create_domain_ua_store(str(tmp_path / "ua.json"))
    assert ua_store is not None
    ua_store.set_preset("https://legacy.example.org", "firefox_linux")
    ov = ua_store.get_override("https://legacy.example.org/page")
    assert ov is not None and "Firefox" in ov.get("user_agent", "")

    proto = host.create_protocol_handler_registry(str(tmp_path / "proto.json"))
    assert proto is not None
    proto.register("mailto", "https://mail.example.org/compose?to=%s", policy="ask")
    assert proto.resolve("mailto:bob@example.org") is not None
    with pytest.raises(ValueError):
        proto.register("javascript", "https://evil.example/%s")

    tabs = [
        {"title": "Docs", "url": "https://docs.python.org/3/"},
        {"title": "Repo", "url": "https://github.com/bahira/xeno"},
        {"title": "Issues", "url": "https://github.com/bahira/xeno-browser/issues"},
    ]
    filtered = host.filter_tabs_by_domain(tabs, query="github")
    assert filtered
    sw_txt = host.render_domain_switcher_report(tabs, query="github")
    assert "github.com" in sw_txt

    wm = host.create_tab_memory_watermark_monitor(warn_mb=250.0, crit_mb=500.0)
    assert wm is not None
    wm_eval = wm.evaluate({"t1": 100.0, "t2": 300.0, "t3": 600.0})
    assert wm_eval

    vault_path = str(tmp_path / "rec_vault.mmap")
    vault = XVMMmapVault(vault_path)
    try:
        payload = b"cached-html"
        vault.put_raw("https://offline.example.org", zlib.compress(payload), len(payload), hashlib.sha256(payload).hexdigest())
        rec = host.recover_startup_offline_tabs(["https://offline.example.org", "https://missing.example.org"], vault)
        assert rec
    finally:
        vault.close()

    pm = host.create_profile_manager(str(tmp_path / "profiles"))
    assert pm is not None
    pm.create_profile("research-1", display_name="Research")
    profs = pm.list_profiles()
    p_rep = host.render_profiles_summary_report(profs, active_profile="default", root_dir=str(tmp_path / "profiles"))
    assert "research-1" in p_rep["text"]
    assert host.STRICT_INTERNAL_CSP in p_rep["html"]


def test_v10_privacy_smart_ux_phishing_bounded_http_and_tor(tmp_path):
    bd = host.create_bounce_tracking_detector()
    assert bd is not None
    bd.record_redirect("https://tracker.example", "https://dest.example", had_user_interaction=False)
    assert isinstance(bd.build_bounce_purge_plan(), list)

    assert "strict-origin-when-cross-origin" in host.get_valid_referrer_policies()
    assert host.compute_referrer_header("https://a.example/secret", "https://b.example/x", policy="no-referrer") is None
    assert "referrer" in host.build_host_referrer_policy_js().lower()
    assert "enumerateDevices" in host.build_host_webrtc_mask_js(enabled=True)

    hits = host.search_unified_knowledge(
        "rust",
        bookmarks=[{"title": "Rust Book", "url": "https://doc.rust-lang.org/book/"}],
        reading_list=[{"title": "Rust Nomicon", "url": "https://doc.rust-lang.org/nomicon/"}],
        notes={"example.org": "Rust tips"},
        history=[{"title": "Cargo", "url": "https://doc.rust-lang.org/cargo/"}],
    )
    assert hits
    us_rep = host.render_unified_search_report("rust", hits)
    assert "Rust" in us_rep["text"]
    assert host.STRICT_INTERNAL_CSP in us_rep["html"]

    transforms = host.get_safe_page_transforms()
    assert {"readable_width", "strip_sticky", "high_contrast_prose", "print_clean", "outline_headings", "hide_images"} <= set(transforms.keys())
    tr_js = host.build_safe_page_transform_js("readable_width")
    assert tr_js and "eval(" not in tr_js

    allow = host.create_phishing_allowlist_store(str(tmp_path / "phish.json"))
    assert allow is not None
    allow.add("safe.example.org", reason="false_positive")
    assert allow.is_allowed("safe.example.org") is True

    buf = io.BytesIO(b"hello-v10")
    assert host.read_host_http_stream_bounded(buf, max_bytes=1024, chunk_size=4) == b"hello-v10"
    with pytest.raises(ValueError):
        host.read_host_http_stream_bounded(io.BytesIO(b"x" * 100), max_bytes=10, chunk_size=4)

    presets = host.get_tor_bridge_presets()
    assert "obfs4" in presets and "snowflake" in presets
    lines = host.build_tor_bridge_lines(["obfs4 192.0.2.1:443 AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA cert=abc iat-mode=0"])
    assert lines
    tor_mgr = host.create_tor_lifecycle_manager(str(tmp_path / "tor_prof"))
    assert tor_mgr is not None
    assert "SocksPort" in tor_mgr.generate_torrc()


def test_v10_chrome_shortcuts_altgr_tab_update_uia_dpi_and_session_end():
    assert host.match_shortcut(True, True, False, "G") == "domain_switcher"
    # French AZERTY AltGr safety MUST remain intact
    assert host.match_shortcut(True, False, True, "R") is None
    assert host.match_shortcut(True, False, True, "G") is None
    assert host.match_shortcut(True, True, True, "G") is None

    patch_info = host.compute_targeted_tab_update(
        {"id": 7, "title": "Loaded", "playing_audio": True, "loading": False},
        is_active=True,
    )
    assert patch_info["id"] == 7
    assert patch_info["playing_audio"] is True
    assert patch_info["rebuild_strip"] is False

    assert isinstance(host.detect_high_contrast_mode(), bool)

    class _FakeCtrl:
        AccessibleName = ""
        TabStop = False
        TabIndex = 0

    ctrl = _FakeCtrl()
    host.apply_control_accessibility(ctrl, "Address Bar", tab_stop=True, tab_index=5)
    assert ctrl.AccessibleName == "Address Bar"
    assert ctrl.TabStop is True
    assert ctrl.TabIndex == 5

    dpi = host.compute_dpi_rescale_metrics(1.0, 144)
    assert dpi["changed"] is True
    assert dpi["new_scale"] == 1.5
    assert dpi["min_width"] == 1350

    events: list[str] = []
    drained_flag = [False]

    class _FakeBurn:
        def burn(self) -> None:
            events.append("burn")

    class _FakeWd:
        def stop(self) -> None:
            events.append("watchdog")

    class _FakePool:
        def shutdown(self) -> None:
            events.append("pool")

    class _FakeLog:
        def info(self, cat: str, payload: Any) -> None:
            events.append(f"log:{cat}")

    res1 = host.perform_session_end_drain(
        save_sessions_fn=lambda: events.append("sessions"),
        save_prefs_fn=lambda: events.append("prefs"),
        burn_registry=_FakeBurn(),
        watchdog=_FakeWd(),
        favicon_pool=_FakePool(),
        logger=_FakeLog(),
        done_flag=drained_flag,
    )
    assert res1["already_drained"] is False
    assert res1["errors"] == []
    assert {"sessions", "prefs", "watchdog", "pool", "burn", "log:session_end"} <= set(events)

    res2 = host.perform_session_end_drain(
        save_sessions_fn=lambda: events.append("duplicate"),
        done_flag=drained_flag,
    )
    assert res2["already_drained"] is True
    assert "duplicate" not in events

    assert host.WM_QUERYENDSESSION == 0x0011
    assert host.WM_ENDSESSION == 0x0016
    assert host.WM_DPICHANGED == 0x02E0

    fns = _extract_fn_sources(os.path.join(ROOT, "xeno_native_host.py"))
    assert "_update_single_tab_ui" in fns
    assert "SessionEnding" in fns["_run_unified_win32_host_sta"]
    assert "DpiChanged" in fns["_run_unified_win32_host_sta"]
    assert "collect_memory_budget" in fns["open_task_manager_dialog"]
    assert "collect_memory_budget" in fns["_build_current_diagnostics_html"]
    assert "run_startup_cache_sweep" in fns["_run_unified_win32_host_sta"]
