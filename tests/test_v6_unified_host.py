import ast
import io
import json
import os
import sys
import threading
import urllib.request
from unittest.mock import patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_browser import BrowserServer, XenoBrowserEngine
from xeno_native_host import _normalize_nav_url


def test_native_host_url_normalization():
    assert _normalize_nav_url("x.com") == "https://x.com"
    assert _normalize_nav_url("https://google.com") == "https://google.com"
    assert _normalize_nav_url("127.0.0.1:8780") == "http://127.0.0.1:8780"
    assert _normalize_nav_url("metaphor refantazio soundtrack") == "https://www.google.com/search?q=metaphor+refantazio+soundtrack"


def test_live_logged_in_dom_ingestion_into_xvm_and_semantic_search():
    eng = XenoBrowserEngine(xvm_budget_bytes=128 * 1024, profile="test_v6")
    srv = BrowserServer(("127.0.0.1", 0), eng)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        # Simulate live logged-in DOM captured from X.com inside embedded WebView2
        payload = {
            "url": "https://x.com/home",
            "title": "Home / X (Logged In)",
            "html": "<html><head><title>Home / X</title></head><body><script>evil()</script><main><h1>Following Feed</h1><p>XENO-Browser v6 unified WebView2 cookies work seamlessly on X!</p></main></body></html>",
        }
        req = urllib.request.Request(
            f"{base}/api/ingest-dom",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            res = json.loads(r.read().decode("utf-8"))
            assert res["ingested"] is True
            assert res["blocks"] >= 2

        # Verify it is now instantly in XVM RAM (0ms HIT) & searchable in Ctrl+K XPv4!
        nav_req = urllib.request.Request(
            f"{base}/api/navigate",
            data=json.dumps({"url": "https://x.com/home"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token},
            method="POST",
        )
        with urllib.request.urlopen(nav_req) as r:
            nav = json.loads(r.read().decode("utf-8"))
            assert nav["from_xvm"] is True
            assert any("Following Feed" in b["text"] for b in nav["blocks"])

        hits = eng.arena.search_history("Following Feed WebView2", top_k=3)
        assert len(hits) >= 1 and hits[0]["url"] == "https://x.com/home"
    finally:
        srv.shutdown()
        srv.server_close()
        eng.close()


def test_session_tabs_save_and_restore(tmp_path):
    from xeno_native_host import load_session_tabs, save_session_tabs

    sf = str(tmp_path / "session_tabs.json")
    save_session_tabs(
        sf,
        ["http://127.0.0.1:8780/", "https://x.com/home", "https://www.google.com/", "https://threejs.org/"],
        active_idx=1,
        local_prefix="http://127.0.0.1:8780",
    )
    restored = load_session_tabs(sf)
    assert restored == ["https://x.com/home", "https://www.google.com/", "https://threejs.org/"]


def test_v62_intelligent_auto_sleep_selection_and_cycle():
    from xeno_native_host import find_idle_tabs_to_sleep, next_auto_sleep_minutes

    now = 10_000.0
    tabs = [
        {"url": "http://127.0.0.1:8780/", "sleeping": False, "pinned": False, "last_active_ts": now - 9999},  # local protected
        {"url": "https://x.com/home", "sleeping": False, "pinned": False, "last_active_ts": now - 900},        # active -> protected
        {"url": "https://news.ycombinator.com/", "sleeping": False, "pinned": False, "last_active_ts": now - 650},  # idle > 10m -> SLEEP
        {"url": "https://github.com/bahira/xeno", "sleeping": False, "pinned": True, "last_active_ts": now - 900},  # pinned -> protected
        {"url": "https://threejs.org/", "sleeping": False, "pinned": False, "last_active_ts": now - 120},      # recent -> keep
        {"url": "https://youtube.com/", "sleeping": True, "pinned": False, "last_active_ts": now - 2000},      # already sleeping
    ]
    due = find_idle_tabs_to_sleep(tabs, active_idx=1, now_ts=now, idle_minutes=10, protected_urls_prefix="http://127.0.0.1:8780")
    assert due == [2]
    assert find_idle_tabs_to_sleep(tabs, active_idx=1, now_ts=now, idle_minutes=0) == []

    assert next_auto_sleep_minutes(5) == 10
    assert next_auto_sleep_minutes(30) == 0
    assert next_auto_sleep_minutes(0) == 5


def test_v62_workspaces_isolation_bookmarks_and_host_prefs(tmp_path):
    from xeno_native_host import (
        load_host_prefs,
        load_workspace_bookmarks,
        save_host_prefs,
        save_workspace_bookmarks,
        workspace_profile_dir,
    )

    base = str(tmp_path)
    p_perso = workspace_profile_dir(base, "perso")
    p_travail = workspace_profile_dir(base, "Travail")
    p_dev = workspace_profile_dir(base, "dev/../../evil")
    assert p_perso != p_travail
    assert os.path.basename(p_dev) == "devevil"

    # Isolated bookmarks per workspace
    save_workspace_bookmarks(base, "travail", [{"title": "Sprint Board", "url": "https://linear.app/"}])
    bm_travail = load_workspace_bookmarks(base, "travail")
    bm_perso = load_workspace_bookmarks(base, "perso")
    assert bm_travail[0]["title"] == "Sprint Board"
    assert all(b["title"] != "Sprint Board" for b in bm_perso)

    # Host prefs persistence (sidebar + auto-sleep + active workspace)
    save_host_prefs(base, {"auto_sleep_minutes": 15, "sidebar_visible": False, "active_workspace": "dev"})
    loaded = load_host_prefs(base)
    assert loaded == {
        "auto_sleep_minutes": 15,
        "sidebar_visible": False,
        "top_tabs_visible": True,
        "active_workspace": "dev",
        "zoom_by_site": {},
        "window_bounds": {},
        "strip_tracking_params": True,
        "force_dark_origins": [],
        "mute_background_tabs": False,
        "fingerprint_guard": False,
        "cookie_auto_reject": True,
        "custom_workspaces": [],
        "doh_preset": "off",
        "theme": "obsidian",
        "rtl_ui": False,
        "zen_mode": False,
        "always_on_top": False,
        "window_opacity": 100,
    }


def test_v63_native_webview2_network_adblock_shield():
    from xeno_native_host import should_block_webview_request

    # Must block real ad networks & trackers
    assert should_block_webview_request("https://googleads.g.doubleclick.net/pagead/id") is True
    assert should_block_webview_request("https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js") is True
    assert should_block_webview_request("https://www.youtube.com/api/stats/ads?v=abc") is True
    assert should_block_webview_request("https://static.ads-twitter.com/uwt.js") is True
    assert should_block_webview_request("https://cdn.taboola.com/libtrc/feed.js") is True

    # Must NEVER break localhost, GitHub assets, YouTube video playback, Google, or X
    assert should_block_webview_request("http://127.0.0.1:8780/api/health") is False
    assert should_block_webview_request("https://github.githubassets.com/assets/app.css") is False
    assert should_block_webview_request("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is False
    assert should_block_webview_request("https://x.com/home") is False
    assert should_block_webview_request("https://accounts.google.com/v3/signin") is False


def test_v63_global_ctrl_k_command_palette_and_xpv4_merge():
    from xeno_native_host import build_command_palette_results

    ws_tabs = {
        "perso": [{"title": "YouTube Music", "url": "https://music.youtube.com/", "sleeping": False}],
        "dev": [{"title": "bahira/xeno", "url": "https://github.com/bahira/xeno", "sleeping": True}],
    }
    xpv4_hits = [
        {"url": "https://arxiv.org/abs/2501.00001", "title": "XENO BF16 Lossless Paper", "score": 0.94},
    ]
    res = build_command_palette_results("xeno", ws_tabs, history_hits=xpv4_hits)
    kinds = [r["kind"] for r in res]
    assert "tab" in kinds
    assert "history" in kinds
    assert "navigate" in kinds
    assert any("bahira/xeno" in r["label"] and "💤" in r["label"] for r in res)

    cmd_res = build_command_palette_results("split", ws_tabs)
    assert any(r.get("kind") == "cmd" and r.get("id") == "toggle_split" for r in cmd_res)


def test_v64_c99_native_url_shield_and_gpu_args():
    import xl_html_shield
    from xeno_native_host import WEBVIEW2_GPU_PERF_ARGS, should_block_webview_request

    assert "--enable-gpu-rasterization" in WEBVIEW2_GPU_PERF_ARGS
    assert "--enable-zero-copy" in WEBVIEW2_GPU_PERF_ARGS
    native_res = xl_html_shield.is_url_blocked_native("https://googleads.g.doubleclick.net/pagead/id")
    if native_res is not None:
        assert native_res is True
        assert xl_html_shield.is_url_blocked_native("https://x.com/home") is False
        assert xl_html_shield.is_url_blocked_native("https://github.githubassets.com/assets/app.css") is False
    assert should_block_webview_request("https://googleads.g.doubleclick.net/pagead/id") is True
    assert should_block_webview_request("https://x.com/home") is False


def test_v64_live_background_xpv4_index_snippet_endpoint():
    eng = XenoBrowserEngine(xvm_budget_bytes=128 * 1024, profile="test_v64")
    srv = BrowserServer(("127.0.0.1", 0), eng)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        payload = {
            "url": "https://threejs.org/examples/",
            "title": "Three.js WebGL GPU Examples",
            "text": "Interactive WebGL shaders, instanced meshes, bloom postprocessing and 60fps GPU rasterization.",
        }
        req = urllib.request.Request(
            f"{base}/api/index-snippet",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            res = json.loads(r.read().decode("utf-8"))
            assert res["indexed"] is True

        # Verify immediately searchable via Ctrl+K /api/search XPv4!
        s_req = urllib.request.Request(
            f"{base}/api/search?q=WebGL+shaders+GPU",
            headers={"X-Xeno-Token": srv.api_token},
        )
        with urllib.request.urlopen(s_req) as r:
            sres = json.loads(r.read().decode("utf-8"))
            assert any(h["url"] == "https://threejs.org/examples/" for h in sres["results"])

        # Verify /api/health reports url_shield backend
        with urllib.request.urlopen(f"{base}/api/health") as r:
            h = json.loads(r.read().decode("utf-8"))
            assert h["url_shield"] in ("xl-url-shield-c99", "py-fallback")
    finally:
        srv.shutdown()
        srv.server_close()
        eng.close()


def test_v65_hidpi_vector_icons_and_favicon_store(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    from xeno_icons import COLOR_BRASS, COLOR_CYAN, FaviconStore, render_vector_icon_png

    for name in ("sidebar", "back", "fwd", "reload", "lock", "shield", "split", "pip", "sleep", "hub", "ws_perso", "ws_travail", "ws_dev", "xeno_logo"):
        png = render_vector_icon_png(name, size=24, color=COLOR_BRASS)
        assert png is not None and png[:8] == b"\x89PNG\r\n\x1a\n"
    store = FaviconStore(str(tmp_path / "favicons"))
    local_png = store.get_favicon_png("http://127.0.0.1:8780/", size=24)
    assert local_png is not None and local_png[:8] == b"\x89PNG\r\n\x1a\n"
    # Verify rendered icon output is valid PNG
    png_cyan = render_vector_icon_png("xeno_logo", size=20, color=COLOR_CYAN)
    assert png_cyan is not None and len(png_cyan) > 80

    # Corrupt/truncated PNG on disk must be rejected & evicted, not cached in _mem.
    import hashlib
    host = "corrupt.example"
    fname = hashlib.sha1(f"{host}:20".encode("utf-8")).hexdigest()[:16] + ".png"
    disk_path = tmp_path / "favicons" / fname
    disk_path.write_bytes(b"\x89PNG\r\n\x1a\nTRUNCATED_JUNK")

    buf = io.BytesIO()
    Image.new("RGBA", (16, 16), (56, 189, 248, 255)).save(buf, format="PNG")
    good_png = buf.getvalue()

    class _Resp:
        def __init__(self, data):
            self._data = data

        def read(self, _n=-1):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    calls = []

    def _fake_urlopen(req, timeout=3.5):
        calls.append(req.full_url if hasattr(req, "full_url") else str(req))
        return _Resp(good_png)

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        fetched = store.get_favicon_png(f"https://{host}/", size=20)
    assert fetched is not None and fetched[:8] == b"\x89PNG\r\n\x1a\n"
    assert fetched != b"\x89PNG\r\n\x1a\nTRUNCATED_JUNK"
    assert len(calls) == 1
    assert not list((tmp_path / "favicons").glob(".fav-*.tmp"))

    # Negative cache prevents hammering failed remote hosts within TTL.
    fail_calls = []

    def _always_fail(req, timeout=3.5):
        fail_calls.append(1)
        raise OSError("network down")

    neg_store = FaviconStore(str(tmp_path / "favicons_neg"), negative_ttl_sec=60.0)
    with patch("urllib.request.urlopen", side_effect=_always_fail):
        res1 = neg_store.get_favicon_png("https://offline.example/", size=20)
        count_first = len(fail_calls)
        res2 = neg_store.get_favicon_png("https://offline.example/", size=20)
    assert res1 is not None and res2 is not None
    assert count_first >= 1
    assert len(fail_calls) == count_first

    # Thread-safety smoke across concurrent icon renders and favicon lookups.
    errs = []

    def _worker(idx):
        try:
            for k in range(10):
                assert render_vector_icon_png("xeno_logo", size=16 + (k % 4), color=COLOR_BRASS) is not None
                assert store.get_favicon_png(f"https://{host}/?i={idx}-{k}", size=20) is not None
        except Exception as exc:
            errs.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errs == []


def test_v651_zero_ipc_wildcard_regression_guard():
    from xeno_native_host import WEBVIEW2_AD_FILTER_PATTERNS

    assert "*" not in WEBVIEW2_AD_FILTER_PATTERNS
    assert "*://*/*" not in WEBVIEW2_AD_FILTER_PATTERNS
    assert any("doubleclick.net" in p for p in WEBVIEW2_AD_FILTER_PATTERNS)
    assert any("ads-twitter.com" in p for p in WEBVIEW2_AD_FILTER_PATTERNS)


def test_round1_pure_helpers_shortcuts_azerty_and_session():
    from xeno_native_host import (
        build_clear_plan,
        clamp_window_bounds,
        compute_nav_layout,
        download_progress_pct,
        filter_history_suggestions,
        filter_session_tabs,
        format_download_row,
        format_tab_badge,
        is_bookmarked,
        match_shortcut,
        safe_byte_count,
        sanitize_hover_url,
        should_index_tab,
        should_prompt_session_restore,
        toggle_bookmark,
    )

    # French AZERTY AltGr (Ctrl+Alt) must NEVER trigger Ctrl+* or Alt+* shortcuts.
    for key in ("D0", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "Left", "Right", "K", "T", "W", "OemPipe"):
        assert match_shortcut(True, False, True, key) is None
        assert match_shortcut(True, True, True, key) is None

    assert match_shortcut(True, False, False, "K") == "command_palette"
    assert match_shortcut(True, True, False, "K") is None
    assert match_shortcut(True, True, False, "Delete") == "clear_data"
    assert match_shortcut(True, True, False, "Tab") == "prev_tab"
    assert match_shortcut(True, False, False, "Tab") == "next_tab"
    assert match_shortcut(True, False, False, "OemPipe") == "toggle_split"
    assert match_shortcut(True, False, False, "Oem5") == "toggle_split"
    assert match_shortcut(True, False, False, "D") == "toggle_bookmark"
    assert match_shortcut(True, False, False, "D1") == "tab_1"
    assert match_shortcut(True, False, False, "D9") == "tab_9"
    assert match_shortcut(False, False, True, "Left") == "back"
    assert match_shortcut(False, False, True, "Right") == "forward"
    assert match_shortcut(False, False, False, "Escape") == "escape"
    assert match_shortcut(False, True, False, "Escape") == "task_manager"
    assert match_shortcut(False, False, False, "F5") == "reload"
    assert match_shortcut(False, False, False, "F11") == "fullscreen"

    # Session active-index remap when private/local tabs precede the active tab.
    tabs = [
        {"url": "http://127.0.0.1:8780/hub", "private": False},
        {"url": "https://secret.example/", "private": True},
        {"url": "https://alpha.example/", "private": False},
        {"url": "https://beta.example/", "private": False},
    ]
    kept, active = filter_session_tabs(tabs, local_prefix="http://127.0.0.1:8780", active_idx=3)
    assert kept == ["https://alpha.example/", "https://beta.example/"]
    assert active == 1
    assert filter_session_tabs([{"url": "https://priv.example", "private": True}], active_idx=0) == ([], 0)

    # Bookmarks active state + toggle.
    bms = [{"title": "Example", "url": "https://example.com/"}]
    assert is_bookmarked(bms, "https://example.com/") is True
    assert is_bookmarked(bms, "https://other.example/") is False
    bms2, added = toggle_bookmark(bms, "https://new.example/", title="New Site")
    assert added is True and is_bookmarked(bms2, "https://new.example/") is True
    bms3, added2 = toggle_bookmark(bms2, "https://new.example/", title="New Site")
    assert added2 is False and is_bookmarked(bms3, "https://new.example/") is False

    # Nav layout.
    layout = compute_nav_layout(1200, 6, 6, [34, 32], [50, 60], url_margin_h=6, min_url_width=140)
    assert layout["left_xs"] == [6, 40]
    assert layout["url_x"] == 72
    assert layout["url_width"] == 1200 - 12 - 66 - 110 - 6
    assert layout["right_xs"] == [1084, 1134]
    narrow = compute_nav_layout(200, 6, 6, [100], [100], url_margin_h=6, min_url_width=140)
    assert narrow["url_width"] == 140

    # Window bounds clamping across multi-monitor AllScreens.
    screens = [(0, 0, 1920, 1040), (1920, 0, 1280, 980)]
    c1 = clamp_window_bounds({"width": 3000, "height": 2000, "maximized": True}, screens, min_w=900, min_h=580)
    assert c1["width"] == 1920 and c1["height"] == 1040 and c1["maximized"] is True
    c2 = clamp_window_bounds({"x": 2200, "y": 50, "width": 1400, "height": 900}, screens, min_w=900, min_h=580)
    assert c2["width"] == 1280 and c2["height"] == 900 and c2["x"] == 1920

    # History autocomplete dedupe + limit.
    sug = filter_history_suggestions(
        [
            {"url": "https://a.example", "title": "A"},
            {"url": "https://a.example", "title": "A dup"},
            {"url": "", "title": "empty"},
            {"url": "https://b.example", "title": ""},
        ],
        limit=2,
    )
    assert sug == [("A", "https://a.example"), ("https://b.example", "https://b.example")]

    # Indexing gate.
    assert should_index_tab("https://x.com", private=True) is False
    assert should_index_tab("https://x.com", private=False, persist_allowed=False) is False
    assert should_index_tab("http://127.0.0.1:8780/", private=False, local_prefix="http://127.0.0.1:8780") is False
    assert should_index_tab("https://x.com", private=False, last_indexed_ts=100.0, now_ts=150.0, cooldown_sec=120.0) is False
    assert should_index_tab("https://x.com", private=False, last_indexed_ts=100.0, now_ts=250.0, cooldown_sec=120.0) is True
    assert should_index_tab("file:///etc/passwd", private=False) is False

    # Download helpers (safe None/invalid byte counts).
    assert safe_byte_count(None) == 0
    assert safe_byte_count(-5) == 0
    assert safe_byte_count("bad") == 0
    assert safe_byte_count(True) == 0
    assert safe_byte_count(1024.9) == 1024
    assert download_progress_pct(50, None) is None
    assert download_progress_pct(50, 0) is None
    assert download_progress_pct(50, 200) == 25
    assert download_progress_pct(300, 200) == 100
    assert "--%" in format_download_row({"state": "InProgress", "bytes_received": 1024, "bytes_total": None, "path": "a.bin"})
    assert " 50%" in format_download_row({"state": "InProgress", "bytes_received": 1024, "bytes_total": 2048, "path": "a.bin"})

    # Hover URL sanitization.
    assert sanitize_hover_url("https://example.com/a\r\nb") == "https://example.com/ab"
    assert sanitize_hover_url("javascript:alert(1)") == ""
    assert sanitize_hover_url("data:text/html,hi") == ""
    assert sanitize_hover_url(None) == ""
    assert len(sanitize_hover_url("https://example.com/" + "a" * 500)) == 240

    # Badges compose BOTH private and muted.
    badge_both = format_tab_badge(private=True, muted=True)
    assert "🕶" in badge_both and "🔇" in badge_both

    # Clear plan & crash-restore prompt.
    assert build_clear_plan(history=True, site_data=True) == {
        "clear_history": True,
        "clear_downloads": False,
        "clear_permissions": False,
        "clear_site_data": True,
    }
    assert should_prompt_session_restore(True, "restore", ["https://a.example"]) is False
    assert should_prompt_session_restore(False, "restore", ["https://a.example"]) is True
    assert should_prompt_session_restore(True, "ask", ["https://a.example"]) is True
    assert should_prompt_session_restore(False, "ask", []) is False


def test_round1_session_and_host_prefs_invalid_inputs(tmp_path):
    from xeno_native_host import load_host_prefs, load_session_clean_exit, load_session_state, save_session_tabs

    sf = tmp_path / "session_tabs.json"
    sf.write_text('["not-a-dict"]', encoding="utf-8")
    assert load_session_state(str(sf)) == ([], 0)
    assert load_session_clean_exit(str(sf)) is True

    sf.write_text("{corrupt", encoding="utf-8")
    assert load_session_state(str(sf)) == ([], 0)
    assert load_session_clean_exit(str(sf)) is True

    save_session_tabs(
        str(sf),
        ["http://127.0.0.1:8780/", "https://one.example/", "https://two.example/"],
        active_idx=2,
        local_prefix="http://127.0.0.1:8780",
        clean_exit=False,
    )
    assert load_session_state(str(sf)) == (["https://one.example/", "https://two.example/"], 1)
    assert load_session_clean_exit(str(sf)) is False

    pf = tmp_path / "host_prefs.json"
    pf.write_text('["not-a-dict"]', encoding="utf-8")
    defaults = load_host_prefs(str(tmp_path))
    assert defaults["auto_sleep_minutes"] == 10 and defaults["active_workspace"] == "perso"
    pf.write_text(
        json.dumps({
            "auto_sleep_minutes": True,
            "zoom_by_site": {"https://a.example": "bad", "https://b.example": 99},
            "window_bounds": {"width": "nope", "x": 100, "y": False},
        }),
        encoding="utf-8",
    )
    cleaned = load_host_prefs(str(tmp_path))
    assert cleaned["auto_sleep_minutes"] == 10
    assert cleaned["zoom_by_site"] == {}
    assert cleaned["window_bounds"] == {"x": 100}


def test_round1_winforms_delegate_arity_ast_guard():
    """Guard against B1-style Delegate arity mismatches on WinForms 2-arg events."""
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        source = fh.read()
    tree = ast.parse(source, filename=host_path)

    checked_events = {"Tick", "KeyDown", "MouseDown", "LostFocus", "DragDrop"}
    checked_count = 0
    bad = []

    def _collect_local_defs(stmts, out):
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out[stmt.name] = len(stmt.args.args)
                continue
            if isinstance(stmt, ast.ClassDef):
                continue
            for attr in ("body", "orelse", "finalbody"):
                sub = getattr(stmt, attr, None)
                if isinstance(sub, list):
                    _collect_local_defs(sub, out)
            handlers = getattr(stmt, "handlers", None)
            if isinstance(handlers, list):
                for h in handlers:
                    if isinstance(h.body, list):
                        _collect_local_defs(h.body, out)

    def _visit(node, scope_stack):
        nonlocal checked_count
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            local_defs = {}
            body = getattr(node, "body", [])
            _collect_local_defs(body, local_defs)
            new_stack = scope_stack + [local_defs]
            for child in body:
                _visit(child, new_stack)
            return

        if (
            isinstance(node, ast.AugAssign)
            and isinstance(node.op, ast.Add)
            and isinstance(node.target, ast.Attribute)
            and node.target.attr in checked_events
        ):
            checked_count += 1
            rhs = node.value
            if isinstance(rhs, ast.Lambda):
                n_args = len(rhs.args.args)
                if n_args != 2:
                    bad.append((node.lineno, node.target.attr, f"lambda({n_args})"))
            elif isinstance(rhs, ast.Name):
                n_args = None
                for env in reversed(scope_stack):
                    if rhs.id in env:
                        n_args = env[rhs.id]
                        break
                if n_args is None or n_args < 2:
                    bad.append((node.lineno, node.target.attr, f"{rhs.id}({n_args})"))

        for child in ast.iter_child_nodes(node):
            _visit(child, scope_stack)

    _visit(tree, [])
    assert checked_count >= 10
    assert bad == [], f"WinForms delegate arity mismatches: {bad}"


def test_round1_api_token_signature():
    import inspect
    from xeno_native_host import _run_unified_win32_host_sta, run_unified_win32_host

    assert "api_token" in inspect.signature(run_unified_win32_host).parameters
    assert "api_token" in inspect.signature(_run_unified_win32_host_sta).parameters


def test_round2_sanitize_hover_url_strips_bidi_and_zero_width():
    from xeno_native_host import sanitize_hover_url

    poisoned = "https://ex\u200bamp\u200cle.com/\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202emoc\u2066\u2067\u2068\u2069\ufeff/ok"
    assert sanitize_hover_url(poisoned) == "https://example.com/moc/ok"
    assert sanitize_hover_url("\u202ejavascript:alert(1)") == ""
    assert sanitize_hover_url("\ufeff\u200bhttps://clean.example/path") == "https://clean.example/path"


def test_round2_resolve_env_args_plan_fail_closed():
    from types import SimpleNamespace
    from xeno_native_host import resolve_env_args_plan
    from xeno_network_profile import NetworkProfile

    # None profile must fail closed.
    ok, args, err = resolve_env_args_plan(None, "--base")
    assert ok is False and args == "" and "unavailable" in err.lower()

    # Dead Tor proxy (kill_switch=True) fails closed.
    tor_prof = NetworkProfile(
        id="tor_ws",
        kind="tor",
        proxy_url="socks5h://127.0.0.1:9050",
        dns_mode="remote",
        webrtc_policy="disable_non_proxied_udp",
        kill_switch=True,
        disable_quic=True,
        ephemeral_data=True,
    )
    ok, args, err = resolve_env_args_plan(
        tor_prof,
        "--gpu",
        probe_fn=lambda _p: {"ok": False, "reason": "proxy_unreachable"},
    )
    assert ok is False and args == "" and "proxy_unreachable" in err

    # Even if an unvalidated Tor object has kill_switch=False, dead Tor still fails closed.
    tor_fake = SimpleNamespace(kind="tor", proxy_url="socks5h://127.0.0.1:9050", kill_switch=False)
    ok, args, err = resolve_env_args_plan(
        tor_fake,
        "--gpu",
        probe_fn=lambda _p: {"ok": False, "reason": "tor_down"},
    )
    assert ok is False and args == "" and "tor_down" in err

    # build_browser_args raising on ANY PROXIED_KINDS fails closed even with kill_switch=False.
    for pkind in ("socks5", "http", "tor", "warp"):
        bad_prof = SimpleNamespace(kind=pkind, proxy_url="bad://invalid", kill_switch=False)
        ok, args, err = resolve_env_args_plan(bad_prof, "--gpu", probe_fn=lambda _p: {"ok": True})
        assert ok is False and args == "" and pkind in err

    # Healthy direct & healthy Tor succeed with expected args.
    direct_prof = NetworkProfile(id="perso", kind="direct")
    ok, args, err = resolve_env_args_plan(direct_prof, "--gpu")
    assert ok is True and args == "--gpu" and err == ""

    ok, args, err = resolve_env_args_plan(tor_prof, "--gpu", probe_fn=lambda _p: {"ok": True, "reason": "socks5_ready"})
    assert ok is True and err == ""
    assert "--proxy-server=socks5://127.0.0.1:9050" in args
    assert "--host-resolver-rules=" in args
    assert "--disable-quic" in args


def test_round2_favicon_store_privacy_ssrf_and_pixel_guard(tmp_path):
    pytest.importorskip("PIL")
    import struct
    import zlib
    from PIL import Image
    from xeno_icons import MAX_FAVICON_PIXELS, FaviconStore, _is_valid_png, _normalize_image_bytes_to_png

    assert MAX_FAVICON_PIXELS == 16_777_216

    # Build minimal PNG header claiming 5000x5000 (25M pixels > 16,777,216) without allocating memory.
    ihdr_data = struct.pack(">IIBBBBB", 5000, 5000, 8, 6, 0, 0, 0)
    ihdr_crc = zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF
    iend_crc = zlib.crc32(b"IEND") & 0xFFFFFFFF
    bomb_png = (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", len(ihdr_data))
        + b"IHDR"
        + ihdr_data
        + struct.pack(">I", ihdr_crc)
        + struct.pack(">I", 0)
        + b"IEND"
        + struct.pack(">I", iend_crc)
    )
    assert _is_valid_png(bomb_png) is False
    assert _normalize_image_bytes_to_png(bomb_png, size=20) is None

    buf = io.BytesIO()
    Image.new("RGBA", (16, 16), (52, 211, 153, 255)).save(buf, format="PNG")
    good_png = buf.getvalue()

    class _Resp:
        def __init__(self, data, url=""):
            self._data = data
            self._url = url

        def read(self, _n=-1):
            return self._data

        def geturl(self):
            return self._url

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    cache_dir = tmp_path / "fav_r2"
    store = FaviconStore(str(cache_dir))

    # Userinfo stripped, allow_google_s2=False, allow_disk_cache=False.
    calls = []

    def _fake_urlopen(req, timeout=3.5):
        u = req.full_url if hasattr(req, "full_url") else str(req)
        calls.append(u)
        return _Resp(good_png, url=u)

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        out = store.get_favicon_png(
            "https://alice:secret@privacy.example:8443/account",
            favicon_uri="http://169.254.169.254/latest/meta-data/icon.ico",
            size=20,
            allow_google_s2=False,
            allow_disk_cache=False,
        )
    assert out is not None and out[:8] == b"\x89PNG\r\n\x1a\n"
    assert calls == ["https://privacy.example:8443/favicon.ico"]
    assert all("alice" not in c and "secret" not in c for c in calls)
    assert all("google.com/s2" not in c for c in calls)
    assert all("169.254.169.254" not in c for c in calls)
    assert list(cache_dir.glob("*.png")) == []

    # skip_fetch=True and custom url_validator block outbound requests.
    calls.clear()
    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        store.get_favicon_png("https://blocked.example/", size=20, skip_fetch=True)
        store.get_favicon_png("https://blocked.example/", size=20, allow_google_s2=False, url_validator=lambda _u: False)
        store.get_favicon_png("http://10.0.0.5/page", size=20, allow_google_s2=False)
        store.get_favicon_png("http://[::1]/page", size=20, allow_google_s2=False)
    assert calls == []


def test_round2_session_restore_preserves_more_than_8_tabs(tmp_path):
    from xeno_native_host import load_session_state, save_session_tabs

    sf = str(tmp_path / "session_12.json")
    urls = [f"https://tab{i}.example/page" for i in range(12)]
    save_session_tabs(sf, urls, active_idx=10)
    restored, active = load_session_state(sf)
    assert len(restored) == 12
    assert restored == urls
    assert active == 10

    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        source = fh.read()
    assert "saved[:8]" not in source
    assert "urls_r[:8]" not in source


def test_round2_async_dispatch_dragdrop_lostfocus_and_helpers():
    from xeno_native_host import _build_ingest_dom_payload, is_dangerous_download_ext

    # Payload byte cap holds even with heavily escaped characters.
    huge_html = "<div>" + ("\\\"\u2603" * 700_000) + "</div>"
    body = _build_ingest_dom_payload("https://example.com/", "Huge", huge_html)
    assert len(body) <= 2 * 1024 * 1024 - 4096
    parsed = json.loads(body.decode("utf-8"))
    assert parsed["url"] == "https://example.com/"

    for ext in (".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".lnk", ".scr"):
        assert is_dangerous_download_ext(f"C:\\Downloads\\payload{ext.upper()}") is True
    assert is_dangerous_download_ext("C:\\Downloads\\report.pdf") is False
    assert is_dangerous_download_ext("C:\\Downloads\\image.png") is False

    # AST guard: _on_drag_drop and url_box.LostFocus must use _ui_dispatch_async.
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        source = fh.read()
    tree = ast.parse(source, filename=host_path)

    found_drag_drop = False
    drag_drop_uses_async = False
    found_lost_focus = False
    lost_focus_uses_async = False

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_on_drag_drop":
            found_drag_drop = True
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    assert sub.func.id != "_ui_dispatch", "_on_drag_drop must not use sync _ui_dispatch"
                    if sub.func.id == "_ui_dispatch_async":
                        drag_drop_uses_async = True
        if (
            isinstance(node, ast.AugAssign)
            and isinstance(node.op, ast.Add)
            and isinstance(node.target, ast.Attribute)
            and node.target.attr == "LostFocus"
            and isinstance(node.target.value, ast.Name)
            and node.target.value.id == "url_box"
        ):
            found_lost_focus = True
            for sub in ast.walk(node.value):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    assert sub.func.id != "_ui_dispatch", "url_box.LostFocus must not use sync _ui_dispatch"
                    if sub.func.id == "_ui_dispatch_async":
                        lost_focus_uses_async = True

    assert found_drag_drop and drag_drop_uses_async
    assert found_lost_focus and lost_focus_uses_async


def test_round3_offline_error_page_escapes_and_retry_only_for_http():
    from xeno_native_host import build_offline_error_html

    page = build_offline_error_html('https://ex.com/?q="<script>alert(1)</script>', "ConnectionRefused<b>")
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page and "ConnectionRefused&lt;b&gt;" in page
    assert 'class="btn" href="https://ex.com/' in page
    no_retry = build_offline_error_html("javascript:alert(1)", "X")
    assert 'class="btn"' not in no_retry


def test_round3_find_bar_js_and_shortcut():
    from xeno_native_host import CLEAR_FIND_IN_PAGE_JS, build_find_in_page_js, match_shortcut

    assert match_shortcut(True, False, False, "F") == "find_page"
    assert match_shortcut(True, False, True, "F") is None  # AZERTY AltGr protection

    js = build_find_in_page_js('hello "world"</script>\n', direction=1)
    assert "CSS.highlights" in js
    assert "const dir = 1;" in js
    assert "</script>" not in js
    assert '\\u003c/script>' in js
    assert 'hello \\"world\\"' in js
    assert "xeno-find" in CLEAR_FIND_IN_PAGE_JS
    assert "xeno-find-cur" in CLEAR_FIND_IN_PAGE_JS

    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        source = fh.read()
    tree = ast.parse(source, filename=host_path)
    closing_fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_on_closing":
            closing_fn = node
            break
    assert closing_fn is not None
    closing_src = ast.get_source_segment(source, closing_fn) or ""
    assert "_refresh_timer" in closing_src and "find_timer" in closing_src
    assert ".Stop()" in closing_src and ".Dispose()" in closing_src


def test_round4_top_tabs_layout_pin_reorder_and_close_helpers(tmp_path):
    from xeno_native_host import (
        compute_top_panel_height,
        compute_top_tab_widths,
        format_tab_badge,
        indices_to_close_others,
        indices_to_close_right,
        load_host_prefs,
        match_shortcut,
        save_host_prefs,
        toggle_pin_and_reorder,
    )

    # Top panel height combinations
    assert compute_top_panel_height(True, True) == 120
    assert compute_top_panel_height(True, False) == 82
    assert compute_top_panel_height(False, True) == 84
    assert compute_top_panel_height(False, False) == 46

    # Tab width calculation: normal shrink, pinned stay compact, overflow detected
    tabs_small = [{"pinned": True}, {"pinned": False}, {"pinned": False}]
    plan_fit = compute_top_tab_widths(600, tabs_small, min_w=92, max_w=216, pin_w=58, gap=3)
    assert plan_fit["widths"][0] == 58
    assert plan_fit["widths"][1] == 216
    assert plan_fit["overflow"] is False

    tabs_many = [{"pinned": True}] + [{"pinned": False} for _ in range(10)]
    plan_ovf = compute_top_tab_widths(500, tabs_many, min_w=92, max_w=216, pin_w=58, gap=3)
    assert plan_ovf["widths"][0] == 58
    assert all(w == 92 for w in plan_ovf["widths"][1:])
    assert plan_ovf["overflow"] is True

    # Badge composition includes pinned + private + muted
    badge = format_tab_badge(private=True, muted=True, pinned=True)
    assert "📌" in badge and "🕶" in badge and "🔇" in badge

    # Pin & stable reorder remaps active_idx cleanly
    t0, t1, t2, t3 = ({"id": 0, "pinned": False}, {"id": 1, "pinned": False}, {"id": 2, "pinned": False}, {"id": 3, "pinned": False})
    tl = [t0, t1, t2, t3]
    new_act = toggle_pin_and_reorder(tl, idx=2, active_idx=1)
    assert [x["id"] for x in tl] == [2, 0, 1, 3]
    assert tl[new_act] is t1
    # Unpinning moves tab after remaining pinned tabs
    new_act2 = toggle_pin_and_reorder(tl, idx=0, active_idx=new_act)
    assert tl[0]["pinned"] is False
    assert tl[new_act2] is t1

    # Close right & close others skip pinned tabs and return descending order
    t_mix = [{"pinned": True}, {"pinned": False}, {"pinned": True}, {"pinned": False}, {"pinned": False}]
    assert indices_to_close_right(t_mix, 1) == [4, 3]
    assert indices_to_close_others(t_mix, 3) == [4, 1]

    # Ctrl+Shift+U shortcut (and AZERTY AltGr protection)
    assert match_shortcut(True, True, False, "U") == "toggle_top_tabs"
    assert match_shortcut(True, True, True, "U") is None

    # host_prefs validates top_tabs_visible bool
    save_host_prefs(str(tmp_path), {"top_tabs_visible": False})
    assert load_host_prefs(str(tmp_path))["top_tabs_visible"] is False
    with open(tmp_path / "host_prefs.json", "w", encoding="utf-8") as fh:
        fh.write('{"top_tabs_visible": "invalid"}')
    assert load_host_prefs(str(tmp_path))["top_tabs_visible"] is True

    # Ensure tab_tooltip is disposed in _on_closing
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        source = fh.read()
    tree = ast.parse(source, filename=host_path)
    closing_fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_on_closing"
    )
    closing_src = ast.get_source_segment(source, closing_fn) or ""
    assert "tab_tooltip.Dispose()" in closing_src
    assert "host_closing[0] = True" in closing_src


def test_round4_teardown_reload_and_error_page_guards():
    from xeno_native_host import should_auto_reload_process_failed, should_show_offline_error_page

    # Skips Terminated exits, GpuProcessExited, closing, and disposed states
    ok, ts = should_auto_reload_process_failed("RenderProcessExited", "Terminated", False, False, [], 100.0)
    assert ok is False and ts == []
    ok, ts = should_auto_reload_process_failed("GpuProcessExited", "Crashed", False, False, [], 100.0)
    assert ok is False and ts == []
    ok, ts = should_auto_reload_process_failed("RenderProcessExited", "Crashed", True, False, [], 100.0)
    assert ok is False and ts == []
    ok, ts = should_auto_reload_process_failed("RenderProcessExited", "Crashed", False, True, [], 100.0)
    assert ok is False and ts == []

    # Rate-limits crash recoveries to 3 per 30s window
    ts_hist = []
    for t_now in (10.0, 15.0, 20.0):
        ok, ts_hist = should_auto_reload_process_failed("RenderProcessExited", "Crashed", False, False, ts_hist, t_now)
        assert ok is True
    ok, ts_hist = should_auto_reload_process_failed("RenderProcessExited", "Crashed", False, False, ts_hist, 25.0)
    assert ok is False and len(ts_hist) == 3
    ok, ts_hist = should_auto_reload_process_failed("RenderProcessExited", "Crashed", False, False, ts_hist, 45.0)
    assert ok is True

    # Offline error page guard prevents teardown and NavigateToString recursion loops
    assert should_show_offline_error_page(False, "https://example.com/", "HostNameNotResolved", "") is True
    assert should_show_offline_error_page(True, "https://example.com/", "", "") is False
    assert should_show_offline_error_page(False, "https://example.com/", "OperationCanceled", "") is False
    assert should_show_offline_error_page(False, "https://example.com/", "ConnectionReset", "https://example.com/") is False
    assert should_show_offline_error_page(False, "https://example.com/", "ConnectionReset", "", is_closing=True) is False
    assert should_show_offline_error_page(False, "about:blank", "Unknown", "") is False
    assert should_show_offline_error_page(False, "https://github.com/bahira/xeno-browser", "ConnectionAborted", "") is False
    assert should_show_offline_error_page(False, "https://example.com/", "HostNameNotResolved", "", nav_id=1, active_nav_id=2) is False


def test_transient_nav_auto_retry_guards():
    from xeno_native_host import should_auto_retry_nav_error

    gh = "https://github.com/bahira/xeno-browser"
    assert should_auto_retry_nav_error("ConnectionAborted", gh, current_source="about:blank", now_ts=100.0) is True
    assert should_auto_retry_nav_error("ConnectionAborted", gh, current_source=gh, now_ts=100.0) is True
    assert should_auto_retry_nav_error("ConnectionAborted", "https://github.com/other", current_source=gh, now_ts=100.0) is False
    assert should_auto_retry_nav_error("ConnectionAborted", gh, nav_committed=True, now_ts=100.0) is False
    assert should_auto_retry_nav_error("ConnectionAborted", gh, recent_download=True, now_ts=100.0) is False
    assert should_auto_retry_nav_error("ConnectionAborted", gh, recent_user_stop=True, now_ts=100.0) is False
    assert should_auto_retry_nav_error("ConnectionAborted", gh, nav_id=1, active_nav_id=2, now_ts=100.0) is False
    assert should_auto_retry_nav_error("ConnectionAborted", gh, is_closing=True, now_ts=100.0) is False
    assert (
        should_auto_retry_nav_error(
            "ConnectionReset", gh, last_retry_url=gh, last_retry_ts=96.0, now_ts=100.0
        )
        is False
    )
    assert (
        should_auto_retry_nav_error(
            "ConnectionReset", gh, last_retry_url=gh, last_retry_ts=96.0, now_ts=110.0
        )
        is True
    )
    assert should_auto_retry_nav_error("HostNameNotResolved", "https://nope.invalid", now_ts=100.0) is False


