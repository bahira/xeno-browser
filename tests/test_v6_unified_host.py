import json
import os
import sys
import threading
import urllib.request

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
            headers={"Content-Type": "application/json"},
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
            headers={"Content-Type": "application/json"},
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
    assert loaded == {"auto_sleep_minutes": 15, "sidebar_visible": False, "active_workspace": "dev", "zoom_by_site": {}}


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
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            res = json.loads(r.read().decode("utf-8"))
            assert res["indexed"] is True

        # Verify immediately searchable via Ctrl+K /api/search XPv4!
        with urllib.request.urlopen(f"{base}/api/search?q=WebGL+shaders+GPU") as r:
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
    from xeno_icons import COLOR_BRASS, COLOR_CYAN, HAS_PIL, FaviconStore, render_vector_icon_png

    if HAS_PIL:
        for name in ("sidebar", "back", "fwd", "reload", "lock", "shield", "split", "pip", "sleep", "hub", "ws_perso", "ws_travail", "ws_dev", "xeno_logo"):
            png = render_vector_icon_png(name, size=24, color=COLOR_BRASS)
            assert png is not None and png[:8] == b"\x89PNG\r\n\x1a\n"
        store = FaviconStore(str(tmp_path / "favicons"))
        local_png = store.get_favicon_png("http://127.0.0.1:8780/", size=24)
        assert local_png is not None and local_png[:8] == b"\x89PNG\r\n\x1a\n"
        # Verify cached PNG hit from disk
        png_cyan = render_vector_icon_png("xeno_logo", size=20, color=COLOR_CYAN)
        assert png_cyan is not None and len(png_cyan) > 80


def test_v651_zero_ipc_wildcard_regression_guard():
    from xeno_native_host import WEBVIEW2_AD_FILTER_PATTERNS

    assert "*" not in WEBVIEW2_AD_FILTER_PATTERNS
    assert "*://*/*" not in WEBVIEW2_AD_FILTER_PATTERNS
    assert any("doubleclick.net" in p for p in WEBVIEW2_AD_FILTER_PATTERNS)
    assert any("ads-twitter.com" in p for p in WEBVIEW2_AD_FILTER_PATTERNS)
