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
