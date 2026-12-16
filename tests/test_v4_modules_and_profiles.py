import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from prefs_store import PrefsStore, sanitize_profile_name
from xeno_browser import XenoBrowserEngine
from xeno_modules import ModuleManager


def test_module_manager_discovers_runs_and_toggles_builtin_modules():
    mm = ModuleManager([os.path.join(ROOT, "modules")])
    ids = {m["id"] for m in mm.list_modules()}
    assert {"url-cleaner", "reading-time", "research-companion"}.issubset(ids)

    # Privacy URL Cleaner strips utm_source + fbclid
    dirty = "https://example.com/post?id=42&utm_source=twitter&fbclid=abc123"
    cleaned = mm.apply_url_hooks(dirty)
    assert cleaned == "https://example.com/post?id=42"

    # Toggle OFF -> URL passes through untouched
    mm.toggle("url-cleaner")
    assert mm.apply_url_hooks(dirty) == dirty
    mm.toggle("url-cleaner")

    # Reading time + ArXiv companion hooks
    doc = {
        "url": "https://arxiv.org/abs/2501.12345",
        "title": "Test Paper",
        "blocks": [{"tag": "p", "text": "word " * 250, "links": []}],
    }
    out = mm.apply_document_hooks(doc)
    assert "min read" in out.get("reading_stats", "")
    assert any("ArXiv Companion" in b.get("text", "") for b in out["blocks"])


def test_chromium_bookmark_importer_and_profile_sanitization(tmp_path):
    assert sanitize_profile_name("Work / 2026!") == "work2026"
    assert sanitize_profile_name("") == "default"

    bm_file = tmp_path / "Chrome" / "Default" / "Bookmarks"
    bm_file.parent.mkdir(parents=True)
    bm_file.write_text(json.dumps({
        "roots": {
            "bookmark_bar": {
                "type": "folder",
                "children": [
                    {"type": "url", "name": "Rust Docs", "url": "https://doc.rust-lang.org/"},
                    {"type": "url", "name": "PyPI XENO", "url": "https://pypi.org/project/xenocodec/"},
                ],
            }
        }
    }), encoding="utf-8")

    prefs = PrefsStore(str(tmp_path / "prefs.json"))
    res = prefs.import_chromium_bookmarks(custom_paths=[str(bm_file)])
    assert res["imported"] == 2
    # Second import deduplicates cleanly
    res2 = prefs.import_chromium_bookmarks(custom_paths=[str(bm_file)])
    assert res2["imported"] == 0


def test_http_403_triggers_clean_human_verification_handoff():
    class _CFHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><title>Just a moment...</title><body>Checking your browser</body></html>")

    srv = HTTPServer(("127.0.0.1", 0), _CFHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    eng = XenoBrowserEngine(xvm_budget_bytes=64 * 1024, profile="test403")
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/protected"
        res = eng.navigate(url, speculate=False)
        assert res["diagnostics"]["format"] == "human_verification"
        assert res["diagnostics"]["requires_live_webview"] is True
        assert "HTTP 403" in res["title"]
    finally:
        eng.close()
        srv.shutdown()
        srv.server_close()


def test_v42_true_dark_mode_and_power_user_controls():
    from xeno_browser import BROWSER_HTML, _apply_windows_dark_titlebar

    assert "color-scheme: dark; background: #06070a;" in BROWSER_HTML
    assert "background:#fff;" not in BROWSER_HTML
    for token in ("findBar", "zoomOutBtn", "zoomInBtn", "copyMdBtn", "exportBmBtn", "reopenClosedTab", "bm-x"):
        assert token in BROWSER_HTML
    assert callable(_apply_windows_dark_titlebar)
