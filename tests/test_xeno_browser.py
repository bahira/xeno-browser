import json
import os
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from xeno_adblock import classify_media_url, is_blocked_url
from xeno_browser import BrowserServer, XenoBrowserEngine, normalize_input_url, parse_html_document
from xvm_arena import XVMPageArena, xl_layout_and_cull, xl_layout_and_cull_buffers


def test_adblock_and_media_classifier():
    assert is_blocked_url("https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js")
    assert is_blocked_url("https://www.google-analytics.com/collect")
    assert not is_blocked_url("https://github.com/bahira/xeno")

    yt = classify_media_url("https://www.youtube.com/watch?v=aircAruvnKk", "3Blue1Brown")
    assert yt is not None and yt["kind"] == "youtube" and yt["id"] == "aircAruvnKk"
    assert "youtube-nocookie.com/embed/aircAruvnKk" in yt["embed"]

    mp4 = classify_media_url("https://cdn.example.com/demo.mp4")
    assert mp4 is not None and mp4["kind"] == "video"

    mp3 = classify_media_url("https://cdn.example.com/podcast.mp3")
    assert mp3 is not None and mp3["kind"] == "audio"

    assert "github.com/search?q=xeno" in normalize_input_url("!gh xeno")
    assert "wikipedia.org" in normalize_input_url("!w bfloat16")


def test_html_parser_blocks_trackers_and_extracts_media():
    sample = """
    <html><head><title>XENO Media Test</title><style>body{color:red}</style></head>
    <body>
      <header><nav><h2>Navigation Menu</h2><img src="https://github.githubassets.com/assets/promo.png" /></nav></header>
      <h1>Hello XENO</h1>
      <script>alert('bad')</script>
      <img src="https://www.google-analytics.com/pixel.gif" width="1" height="1" />
      <img src="https://img.shields.io/badge/CI-pass-green" />
      <img src="/hero.png" alt="Hero" />
      <p>Watch <a href="https://youtu.be/aircAruvnKk">Demo Video</a> or <a href="https://doubleclick.net/ad">Ad</a>.</p>
      <video src="/clip.mp4"></video>
      <pre>fn main() {}</pre>
      <footer><p>Site Footer</p></footer>
    </body></html>
    """
    doc = parse_html_document(sample, "https://example.com/start")
    assert doc["title"] == "XENO Media Test"
    assert doc["blocked_count"] >= 6
    kinds = {m["kind"] for m in doc["media"]}
    assert {"image", "youtube", "video"}.issubset(kinds)
    img_urls = [m["url"] for m in doc["media"] if m["kind"] == "image"]
    assert img_urls == ["https://example.com/hero.png"]
    assert all("Navigation Menu" not in b["text"] and "Site Footer" not in b["text"] for b in doc["blocks"])
    assert all("alert" not in b["text"] for b in doc["blocks"])


def test_xl_aabb_viewport_culling_exact():
    heights = [100.0] * 100
    margins = [0.0] * 100
    y_top, y_bot, vis, n_vis, backend = xl_layout_and_cull(heights, margins, scroll_y=500.0, view_h=300.0)
    for i in range(100):
        expected = 1 if (y_bot[i] >= 500.0 and y_top[i] <= 800.0) else 0
        assert vis[i] == expected
    assert n_vis == sum(vis) and n_vis < 10
    assert backend in ("xl-c99", "xl-py-parity")


def test_xl_buffers_variant_matches_list_api_without_copies():
    heights = [26.0 + (i % 5) * 6.0 for i in range(500)]
    margins = [10.0] * 500
    yt_l, yb_l, vis_l, n_l, eng_l = xl_layout_and_cull(heights, margins, 1500.0, 860.0)
    yt_b, yb_b, vis_b, n_b, eng_b = xl_layout_and_cull_buffers(heights, margins, 1500.0, 860.0)
    assert (eng_b, n_b) == (eng_l, n_l)
    assert yt_b.tolist() == yt_l and yb_b.tolist() == yb_l and list(vis_b) == vis_l
    assert isinstance(vis_b, bytearray)  # no list() copy on the hot path
    # Empty document edge case
    assert xl_layout_and_cull_buffers([], [], 0.0, 100.0)[3] == 0


def test_xvm_arena_strict_budget_and_bit_exact_restore():
    arena = XVMPageArena(budget_bytes=8192)
    payloads = {}
    for i in range(12):
        url = f"https://example.com/page-{i}"
        obj = {"url": url, "title": f"Page {i}", "text": (f"XENO-block-{i}-" * 220)}
        payloads[url] = obj
        arena.put(url, obj)

    st = arena.stats()
    assert st["peak_resident_bytes"] <= 8192
    assert st["evictions"] > 0
    assert st["backing_pages"] == 12
    for url, expected in payloads.items():
        assert arena.get(url) == expected
    assert arena.stats()["sha256_verifications"] > 0


def test_browser_server_prefetch_and_end_to_end_local():
    class _FixtureHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = b"<html><head><title>Fixture</title></head><body><h1>Fixture Page</h1><p>Works offline.</p></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    fix = HTTPServer(("127.0.0.1", 0), _FixtureHandler)
    threading.Thread(target=fix.serve_forever, daemon=True).start()

    engine = XenoBrowserEngine(xvm_budget_bytes=64 * 1024)
    srv = BrowserServer(("127.0.0.1", 0), engine)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        target_url = f"http://127.0.0.1:{fix.server_address[1]}/prefetched"

        with urllib.request.urlopen(f"{base}/assets/xeno_icons_sheet.png") as r:
            assert r.status == 200 and r.headers.get("Content-Type") == "image/png"

        # Speculative hover prefetch -> warms XVM arena before click!
        pf_req = urllib.request.Request(
            f"{base}/api/prefetch",
            data=json.dumps({"url": target_url}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token},
            method="POST",
        )
        with urllib.request.urlopen(pf_req) as r:
            assert json.loads(r.read().decode("utf-8"))["queued"] is True

        # Wait briefly for background prefetch thread to populate XVM
        for _ in range(30):
            if engine.arena.get(target_url) is not None:
                break
            time.sleep(0.05)

        nav_req = urllib.request.Request(
            f"{base}/api/navigate",
            data=json.dumps({"url": target_url}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token},
            method="POST",
        )
        with urllib.request.urlopen(nav_req) as r:
            d = json.loads(r.read().decode("utf-8"))
            assert d["from_xvm"] is True
            assert d["fetch_ms"] == 0.0
            assert d["title"] == "Fixture"
    finally:
        srv.shutdown()
        srv.server_close()
        engine.close()
        fix.shutdown()
        fix.server_close()


def test_session_classifier_auth_forms_and_no_false_positives():
    from session_recorder import classify_site_format

    # Google OAuth -> oauth_login + requires_live_webview
    g = classify_site_format(
        "https://accounts.google.com/v3/signin", "text/html", 20000, 2, 1, x_frame_options="DENY"
    )
    assert g["format"] == "oauth_login"
    assert g["requires_live_webview"] is True
    assert any(a["code"] == "OAUTH_REQUIRES_LIVE_WEBVIEW" for a in g["anomalies"])

    # Public JSON API with X-Frame-Options -> must NOT false-positive as requires_live_webview
    api = classify_site_format(
        "https://api.github.com/repos/bahira/xeno-browser", "application/json", 5500, 1, 0, x_frame_options="deny"
    )
    assert api["format"] == "json_api"
    assert api["requires_live_webview"] is False

    # Stripped form page (0 blocks, 0 media) -> EMPTY_EXTRACTION + requires_live_webview
    frm = classify_site_format("https://httpbin.org/forms/post", "text/html", 1200, 0, 0)
    assert frm["requires_live_webview"] is True
    assert any(a["code"] == "EMPTY_EXTRACTION" for a in frm["anomalies"])


def test_table_cell_delimiter_and_jingle_endpoint():
    from xeno_browser import parse_html_document

    doc = parse_html_document("<table><tr><th>Name</th><th>Status</th></tr><tr><td>XENO</td><td>PASS</td></tr></table>", "https://example.com")
    texts = [b["text"] for b in doc["blocks"]]
    assert any("Name" in t and "|" in t and "Status" in t for t in texts)
    assert any("XENO" in t and "|" in t and "PASS" in t for t in texts)

    engine = XenoBrowserEngine(xvm_budget_bytes=64 * 1024)
    srv = BrowserServer(("127.0.0.1", 0), engine)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with urllib.request.urlopen(f"{base}/assets/xeno_jingle.wav") as r:
            assert r.status == 200
            assert r.headers.get("Content-Type") == "audio/wav"
            data = r.read()
            assert data[:4] == b"RIFF" and len(data) > 44
    finally:
        srv.shutdown()
        srv.server_close()
        engine.close()


def test_reader_to_audio_podcast_ui_served():
    engine = XenoBrowserEngine(xvm_budget_bytes=64 * 1024)
    srv = BrowserServer(("127.0.0.1", 0), engine)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with urllib.request.urlopen(f"{base}/") as r:
            assert r.status == 200
            html = r.read().decode("utf-8")
            assert 'id="listenBtn"' in html
            assert "🔊 Listen" in html
            assert "speechSynthesis" in html
            assert 'id="ttsBar"' in html
            assert 'id="ttsProgress"' in html
    finally:
        srv.shutdown()
        srv.server_close()
        engine.close()


def test_prefs_bookmarks_and_always_live_persistence(tmp_path):
    from prefs_store import PrefsStore

    p = str(tmp_path / "prefs.json")
    s1 = PrefsStore(p)
    assert s1.is_always_live("https://accounts.google.com/v3/signin") is True
    r1 = s1.toggle_bookmark("https://arxiv.org/abs/2501.00001", "ArXiv Paper")
    assert r1["starred"] is True
    r2 = s1.toggle_always_live("https://github.com/bahira/xeno")
    assert r2["enabled"] is True and r2["domain"] == "github.com"

    # Reload from disk -> must persist!
    s2 = PrefsStore(p)
    assert any(b["url"] == "https://arxiv.org/abs/2501.00001" for b in s2.get()["bookmarks"])
    assert s2.is_always_live("https://github.com/bahira/xeno") is True

def test_main_argparse_error_without_console_streams(monkeypatch):
    # PyInstaller --windowed: stdout/stderr are None; a bad CLI argument must exit
    # cleanly with SystemExit instead of crashing on AttributeError('NoneType' . write).
    import pytest
    import xeno_browser

    monkeypatch.setattr(sys, "argv", ["xeno_browser.py", "--not-a-real-flag"])
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    with pytest.raises(SystemExit):
        xeno_browser.main()
