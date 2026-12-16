import json
import os
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from xeno_browser import BrowserServer, XenoBrowserEngine, parse_html_document
from xvm_arena import XVMPageArena, xl_layout_and_cull


def test_html_parser_strips_scripts_and_extracts_links():
    sample = """
    <html><head><title>XENO Test</title><style>body{color:red}</style></head>
    <body>
      <h1>Hello XENO</h1>
      <script>alert('bad')</script>
      <p>Read <a href="/docs">Docs</a> now.</p>
      <pre>fn main() {}</pre>
    </body></html>
    """
    doc = parse_html_document(sample, "https://example.com/start")
    assert doc["title"] == "XENO Test"
    tags = [b["tag"] for b in doc["blocks"]]
    assert "h1" in tags and "p" in tags and "pre" in tags
    assert all("alert" not in b["text"] for b in doc["blocks"])
    assert doc["link_count"] == 1
    p_block = [b for b in doc["blocks"] if b["tag"] == "p"][0]
    assert p_block["links"][0]["href"] == "https://example.com/docs"


def test_xl_aabb_viewport_culling_exact():
    heights = [100.0] * 100
    margins = [0.0] * 100
    y_top, y_bot, vis, n_vis, backend = xl_layout_and_cull(heights, margins, scroll_y=500.0, view_h=300.0)
    assert len(y_top) == 100 and len(y_bot) == 100
    # Blocks 4..8 touch [500, 800]: block 4 is [400,500], 5=[500,600], 6=[600,700], 7=[700,800], 8=[800,900]
    for i in range(100):
        expected = 1 if (y_bot[i] >= 500.0 and y_top[i] <= 800.0) else 0
        assert vis[i] == expected
    assert n_vis == sum(vis) and n_vis < 10
    assert backend in ("xl-c99", "xl-py-parity")


def test_xvm_arena_strict_budget_and_bit_exact_restore():
    arena = XVMPageArena(budget_bytes=8192)  # 8 KiB strict window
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
    assert st["compression_pct"] < 25.0

    # Every single evicted page restores bit-exact with SHA-256 verification
    for url, expected in payloads.items():
        restored = arena.get(url)
        assert restored == expected
    assert arena.stats()["sha256_verifications"] > 0


def test_browser_server_end_to_end_local():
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
    ft = threading.Thread(target=fix.serve_forever, daemon=True)
    ft.start()

    engine = XenoBrowserEngine(xvm_budget_bytes=64 * 1024)
    srv = BrowserServer(("127.0.0.1", 0), engine)
    st = threading.Thread(target=srv.serve_forever, daemon=True)
    st.start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with urllib.request.urlopen(f"{base}/") as r:
            assert r.status == 200
            assert b"XENO-BROWSER" in r.read()

        req = urllib.request.Request(
            f"{base}/api/navigate",
            data=json.dumps({"url": f"http://127.0.0.1:{fix.server_address[1]}/test"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            d1 = json.loads(r.read().decode("utf-8"))
            assert d1["title"] == "Fixture"
            assert d1["from_xvm"] is False
            assert d1["xl"]["total_blocks"] >= 2

        # Second navigation hits XVM compressed arena directly
        with urllib.request.urlopen(req) as r:
            d2 = json.loads(r.read().decode("utf-8"))
            assert d2["from_xvm"] is True
            assert d2["title"] == "Fixture"
    finally:
        srv.shutdown(); srv.server_close()
        fix.shutdown(); fix.server_close()
