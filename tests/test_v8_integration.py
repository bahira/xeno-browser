"""Integration tests for XENO-Browser v8.0 wiring in xeno_native_host.py."""

from __future__ import annotations

import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_native_host as host
from xeno_adblock import AdblockEngine
from xeno_tabs_state import assign_tab_group


def test_v8_version_fallback_and_packaging():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert 'XENO_CURRENT_VERSION = "v10.0.0"' in src

    spec_path = os.path.join(ROOT, "xeno-browser.spec")
    with open(spec_path, "r", encoding="utf-8") as fh:
        spec_src = fh.read()
    assert '"xeno_power_features"' in spec_src

    shift_left_path = os.path.join(ROOT, ".shift-left.json")
    with open(shift_left_path, "r", encoding="utf-8") as fh:
        sl = json.load(fh)
    assert isinstance(sl, dict)
    assert "xeno_power_features.py" in sl.get("python_modules", [])
    assert "tests/test_v8_integration.py" in sl.get("v8_tests", [])


def test_v8_new_shortcuts_no_collisions_and_altgr_safe():
    expected_new = [
        ((True, True, False, "D"), "force_dark"),
        ((True, True, False, "R"), "reading_list"),
        ((True, True, False, "E"), "domain_notes"),
        ((False, True, False, "Escape"), "task_manager"),
        ((True, True, False, "S"), "screenshot"),
        ((True, False, False, "OemQuestion"), "shortcuts_help"),
        ((True, False, False, "Oem2"), "shortcuts_help"),
        ((True, False, False, "Divide"), "shortcuts_help"),
        ((True, True, False, "O"), "bookmark_manager"),
        ((True, True, False, "V"), "paste_and_go"),
    ]
    for (ctrl, shift, alt, key), action in expected_new:
        assert host.match_shortcut(ctrl, shift, alt, key) == action

    # French AZERTY AltGr (Ctrl+Alt) must NEVER trigger any new shortcut
    for key in ("D", "R", "E", "Escape", "S", "OemQuestion", "Oem2", "Divide", "O", "V"):
        assert host.match_shortcut(True, False, True, key) is None
        assert host.match_shortcut(True, True, True, key) is None

    # Existing shortcuts must remain intact with zero collisions
    assert host.match_shortcut(True, False, False, "D") == "toggle_bookmark"
    assert host.match_shortcut(True, False, False, "R") == "reload"
    assert host.match_shortcut(False, False, False, "Escape") == "escape"
    assert host.match_shortcut(True, True, False, "M") == "passwords"
    assert host.match_shortcut(True, False, False, "K") == "command_palette"


def test_v8_search_bangs_newtab_and_tracker_stripping():
    assert host._normalize_nav_url("xeno://newtab") == "xeno://newtab"
    assert host._normalize_nav_url("XENO://NEWTAB/home") == "xeno://newtab"

    gh_url = host._normalize_nav_url("!gh xeno")
    assert gh_url == "https://github.com/search?q=xeno"

    wiki_url = host._normalize_nav_url("!w python")
    assert wiki_url == "https://en.wikipedia.org/wiki/Special:Search?search=python"

    cleaned, stripped = host.normalize_nav_url_with_meta(
        "https://example.com/item?utm_source=x&id=42&fbclid=abc",
        strip_trackers=True,
    )
    assert cleaned == "https://example.com/item?id=42"
    assert "utm_source" in stripped and "fbclid" in stripped

    # Backward-compatible _normalize_nav_url with explicit strip_trackers=True
    assert (
        host._normalize_nav_url("https://example.com/page?utm_medium=email&q=hello", strip_trackers=True)
        == "https://example.com/page?q=hello"
    )
    # Disabled tracker stripping preserves original query
    unstripped, empty_removed = host.normalize_nav_url_with_meta(
        "https://example.com/page?utm_source=x&id=42",
        strip_trackers=False,
    )
    assert unstripped == "https://example.com/page?utm_source=x&id=42"
    assert empty_removed == []


def test_v8_speed_dial_ntp_html():
    html_out = host.render_speed_dial_ntp(
        [{"title": "GitHub", "url": "https://github.com/"}],
        stats={"Tabs": 4, "Ads Blocked": 12},
        recent_tabs=[{"title": "Docs", "url": "https://developer.mozilla.org/"}],
        theme="obsidian",
    )
    assert "<!DOCTYPE html>" in html_out or "<!doctype html>" in html_out.lower()
    assert "xeno://newtab" in html_out
    assert "https://github.com/" in html_out
    assert "Ads Blocked" in html_out
    assert "12" in html_out


def test_v8_adblock_v2_per_site_pause_and_cosmetic_js(tmp_path):
    state_file = str(tmp_path / "adblock_v2.json")
    eng = AdblockEngine(state_path=state_file)
    url = "https://news.example.com/article"

    assert eng.is_site_paused(url) is False
    cos_active = host.build_adblock_cosmetic_js(eng, url)
    assert "xeno-adblock-cosmetic" in cos_active
    assert ".ad-banner" in cos_active

    paused_now = host.toggle_adblock_site_pause(eng, url)
    assert paused_now is True
    assert eng.is_site_paused(url) is True
    assert host.build_adblock_cosmetic_js(eng, url) == ""

    # Confirm state persists cleanly
    eng_reloaded = AdblockEngine(state_path=state_file)
    assert eng_reloaded.is_site_paused(url) is True

    resumed_now = host.toggle_adblock_site_pause(eng_reloaded, url)
    assert resumed_now is False
    assert eng_reloaded.is_site_paused(url) is False


def test_v8_site_info_summary_integration(tmp_path):
    eng = AdblockEngine(state_path=str(tmp_path / "ab.json"))
    eng.pause_site("https://paused.example.com/")

    info_paused = host.build_site_info_for_url(
        "https://paused.example.com/docs",
        engine=eng,
        blocked_count=7,
        tracker_stripped=3,
        zoom=1.25,
        force_dark=True,
        permissions={"camera": "deny"},
    )
    assert info_paused["is_secure"] is True
    assert info_paused["adblock_paused"] is True
    assert info_paused["blocked_count"] == 7
    assert info_paused["tracker_stripped"] == 3
    assert info_paused["force_dark"] is True
    assert info_paused["zoom"] == 1.25
    assert info_paused["permissions"] == {"camera": "deny"}

    info_ntp = host.build_site_info_for_url("xeno://newtab", engine=eng)
    assert info_ntp["is_secure"] is True
    assert info_ntp["adblock_paused"] is False


def test_v8_collapsible_tab_groups_preserve_color_and_pins():
    tabs = [
        {"id": 1, "url": "https://pin.example/", "pinned": True},
        {"id": 2, "url": "https://a.example/", "pinned": False},
        {"id": 3, "url": "https://b.example/", "pinned": False},
        {"id": 4, "url": "https://other.example/", "pinned": False},
    ]
    assign_tab_group(tabs[1], "Research", "emerald")
    assign_tab_group(tabs[2], "Research", "emerald")

    assert host.is_tab_group_collapsed(tabs, "Research") is False
    assert host.build_visible_tab_indices(tabs, active_idx=3) == [0, 1, 2, 3]

    collapsed = host.toggle_tab_group_collapsed(tabs, "Research")
    assert collapsed is True
    assert host.is_tab_group_collapsed(tabs, "research") is True
    # Colors and pinned ordering remain intact
    assert tabs[1]["group_color"] == "emerald"
    assert tabs[2]["group_color"] == "emerald"
    assert tabs[0]["pinned"] is True
    # Non-active tabs in collapsed group are hidden; active tab in group stays visible
    assert host.build_visible_tab_indices(tabs, active_idx=3) == [0, 3]
    assert host.build_visible_tab_indices(tabs, active_idx=1) == [0, 1, 3]

    expanded = host.toggle_tab_group_collapsed(tabs, "Research")
    assert expanded is False
    assert host.build_visible_tab_indices(tabs, active_idx=3) == [0, 1, 2, 3]


def test_v8_palette_commands_and_prefs_defaults(tmp_path):
    ids = [c["id"] for c in host.PALETTE_COMMANDS]
    assert len(ids) == len(set(ids))
    for required in (
        "open_ntp",
        "site_info",
        "force_dark",
        "reading_list",
        "domain_notes",
        "task_manager",
        "screenshot",
        "shortcuts_help",
        "bookmark_manager",
        "paste_and_go",
        "session_snapshots",
        "media_hub",
        "qr_share",
    ):
        assert required in ids

    defaults = host.load_host_prefs(str(tmp_path))
    assert defaults["strip_tracking_params"] is True
    assert defaults["force_dark_origins"] == []

    host.save_host_prefs(
        str(tmp_path),
        {"strip_tracking_params": False, "force_dark_origins": ["https://example.com", 123, ""]},
    )
    loaded = host.load_host_prefs(str(tmp_path))
    assert loaded["strip_tracking_params"] is False
    assert loaded["force_dark_origins"] == ["https://example.com"]


def test_v8_bitmap_safety_preserved():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src, filename=host_path)
    fns = {n.name: (ast.get_source_segment(src, n) or "") for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

    assert "old.Dispose()" not in fns["_fav_cache_put"]
    assert "ev_bmp.Dispose()" not in fns["_fav_cache_put"]
    assert "_retired_bmps.append" in fns["_fav_cache_put"]
    assert "_retired_bmps" in fns["_on_closed"]
    assert "qr_bmp.Dispose()" not in fns["open_qr_share_dialog"]
    assert "_retired_bmps.append(qr_bmp)" in fns["open_qr_share_dialog"]
    assert "form.FormClosed += _on_closed" in src
