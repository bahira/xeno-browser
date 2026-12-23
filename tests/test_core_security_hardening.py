"""Security hardening regression tests for Round 1 Builder B fixes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import sys
import threading
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import prefs_store
import session_recorder
import xeno_adblock
import xeno_browser
import xeno_gsub_shield
import xeno_modules
import xeno_pdf_shield
import xeno_updater
import xeno_v5_utils
from modules import mod_arxiv_companion, mod_url_cleaner
from xvm_arena import XVMPageArena
from xvm_mmap_vault import XVMMmapVault


def test_http_get_post_only_405_token_host_origin_and_headers():
    engine = xeno_browser.XenoBrowserEngine(xvm_budget_bytes=64 * 1024, profile="sec_http")
    srv = xeno_browser.create_server(("127.0.0.1", 0), engine)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        # HTML response carries security headers, version, token, and zero Google Fonts CDN
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        assert resp.status == 200
        assert resp.getheader("X-Frame-Options") == "DENY"
        assert resp.getheader("X-Content-Type-Options") == "nosniff"
        assert resp.getheader("Referrer-Policy") == "no-referrer"
        assert "fonts.googleapis.com" not in body
        assert "fonts.gstatic.com" not in body
        assert xeno_updater.CURRENT_VERSION in body
        assert srv.api_token in body
        conn.close()

        # GET to POST-only routes returns 405 + Allow: POST
        for route in ("/api/navigate", "/api/download", "/api/sync/export", "/api/update-apply", "/api/index-snippet"):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", route)
            r = conn.getresponse()
            r.read()
            assert r.status == 405, route
            assert r.getheader("Allow") == "POST"
            conn.close()

        # Missing or wrong X-Xeno-Token -> 403
        for hdrs in ({}, {"X-Xeno-Token": "wrong-token"}):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/prefetch", body=b'{"url":"https://example.com"}', headers={"Content-Type": "application/json", **hdrs})
            r = conn.getresponse()
            r.read()
            assert r.status == 403
            conn.close()

        # Bad Host header -> 403 (DNS rebinding protection)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/health", headers={"Host": "evil.attacker.example"})
        r = conn.getresponse()
        r.read()
        assert r.status == 403
        conn.close()

        # Bad Origin header -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/api/prefetch",
            body=b'{"url":"https://example.com"}',
            headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token, "Origin": "https://evil.example"},
        )
        r = conn.getresponse()
        r.read()
        assert r.status == 403
        conn.close()

        # Strict Content-Length: negative -> 400, oversized -> 413
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/prefetch")
        conn.putheader("X-Xeno-Token", srv.api_token)
        conn.putheader("Content-Length", "-5")
        conn.endheaders()
        r = conn.getresponse()
        r.read()
        assert r.status == 400
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/prefetch")
        conn.putheader("X-Xeno-Token", srv.api_token)
        conn.putheader("Content-Length", str(999999))
        conn.endheaders()
        r = conn.getresponse()
        r.read()
        assert r.status == 413
        conn.close()

        # /api/index-snippet stores canonical block schema
        payload = {"url": "https://canonical.example/doc", "title": "Doc", "text": "Hello canonical block"}
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/api/index-snippet",
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token},
        )
        r = conn.getresponse()
        assert r.status == 200
        r.read()
        conn.close()
        stored = engine.arena.get("https://canonical.example/doc")
        assert stored is not None
        blk = stored["blocks"][0]
        assert set(blk.keys()) >= {"tag", "text", "links", "height", "margin"}
        assert blk["tag"] == "p"
    finally:
        srv.shutdown()
        srv.server_close()
        engine.close()


def test_ssrf_decompression_bomb_and_parser_skip_stack():
    pool = xeno_browser.KeepAliveHTTPPool()
    for bad_url in (
        "file:///etc/passwd",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/admin",
        "http://127.0.0.1:8780/api/health",
        "http://[::ffff:169.254.169.254]/",
        "http://[::1]:8780/",
    ):
        with pytest.raises(ValueError):
            pool.get(bad_url, headers={})

    # Decompression bomb rejected strictly
    bomb = zlib.compress(b"A" * (2 * 1024 * 1024))
    with pytest.raises(ValueError):
        xeno_browser._bounded_decompress(bomb, "deflate", max_bytes=64 * 1024)
    # Corrupt gzip rejected (never returned raw to HTML parser)
    with pytest.raises(ValueError):
        xeno_browser._bounded_decompress(b"not-valid-gzip", "gzip", max_bytes=64 * 1024)
    assert xeno_browser._safe_charset("text/html; charset=bogus-encoding-999") == "utf-8"

    # Keep-Alive pool closes oversized truncated socket instead of pooling it
    class _BigHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            payload = b"X" * (xeno_browser.MAX_HTTP_BODY_BYTES + 4096)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    big_srv = HTTPServer(("127.0.0.1", 0), _BigHandler)
    threading.Thread(target=big_srv.serve_forever, daemon=True).start()
    try:
        p2 = xeno_browser.KeepAliveHTTPPool()
        _, _, body = p2.get(
            f"http://127.0.0.1:{big_srv.server_address[1]}/big",
            headers={},
            allow_loopback=True,
        )
        assert len(body) == xeno_browser.MAX_HTTP_BODY_BYTES
        assert p2._pools == {}
    finally:
        big_srv.shutdown()
        big_srv.server_close()

    # XenoHTMLParser tag stack ignores mismatched close tags & blocks dangerous schemes
    html = (
        '<nav>hidden</script>still_hidden</nav>'
        '<a href="vbscript:msgbox(1)">bad</a>'
        '<img src="data:image/svg+xml,<svg onload=alert(1)>">'
        '<p>Safe visible paragraph</p>'
    )
    doc = xeno_browser.parse_html_document(html, "https://example.com/")
    texts = [b["text"] for b in doc["blocks"]]
    assert any("Safe visible paragraph" in t for t in texts)
    assert all("hidden" not in t for t in texts)
    assert doc["media"] == []

    # prefetch_async uses arena.contains (no LRU hit counter bump)
    eng = xeno_browser.XenoBrowserEngine(xvm_budget_bytes=64 * 1024, profile="pf_nontouch")
    try:
        eng.arena.put("https://cached.example/", {"url": "https://cached.example/", "title": "Cached", "blocks": []})
        hits_before = eng.arena.stats()["hits"]
        assert eng.prefetch_async("https://cached.example/") is False
        assert eng.arena.stats()["hits"] == hits_before
    finally:
        eng.close()


def test_prefs_store_no_deadlock_caps_schemes_and_reserved_names(tmp_path):
    assert prefs_store.sanitize_profile_name("CON") == "con_profile"
    assert prefs_store.sanitize_profile_name("nul") == "nul_profile"
    assert prefs_store.sanitize_profile_name("COM1") == "com1_profile"

    p = tmp_path / "prefs.json"
    p.write_text("{corrupt json", encoding="utf-8")
    store = prefs_store.PrefsStore(str(p))
    assert (tmp_path / "prefs.json.corrupt").is_file()

    # Must reject dangerous schemes
    with pytest.raises(ValueError):
        store.toggle_bookmark("javascript:alert(1)", "bad")
    with pytest.raises(ValueError):
        store.toggle_pin_offline("file:///etc/passwd", "bad")

    # merge_synced must NOT deadlock (RLock) and enforces caps & scheme allowlist
    merged = store.merge_synced({
        "bookmarks": [{"url": "javascript:alert(1)", "title": "xss"}] + [
            {"url": f"https://b.example/{i}", "title": f"B{i}"} for i in range(100)
        ],
        "always_live": [f"d{i}.example" for i in range(200)],
        "pinned_offline": [{"url": f"https://p.example/{i}", "title": f"P{i}"} for i in range(100)],
    })
    assert len(merged["bookmarks"]) == prefs_store.MAX_BOOKMARKS
    assert len(merged["always_live"]) == prefs_store.MAX_ALWAYS_LIVE
    assert len(merged["pinned_offline"]) == prefs_store.MAX_PINNED_OFFLINE
    assert all(b["url"].startswith("https://") for b in merged["bookmarks"])


def test_adblock_bypasses_and_media_host_anchoring():
    assert xeno_adblock.is_blocked_url("https://doubleclick.net:8443/ad") is True
    assert xeno_adblock.is_blocked_url("https://user:pass@doubleclick.net/ad") is True
    assert xeno_adblock.is_blocked_url("vbscript:msgbox(1)") is True
    assert xeno_adblock.is_blocked_url("data:text/html,<script>alert(1)</script>") is True
    assert xeno_adblock.is_blocked_url("data:image/svg+xml,<svg/>") is True
    assert xeno_adblock.is_blocked_url("file:///C:/Windows/win.ini") is True
    assert xeno_adblock.is_blocked_url("https://evil.com/\njavascript:alert(1)") is False
    assert xeno_adblock.is_blocked_url("jav\tascript:alert(1)") is True
    assert xeno_adblock.is_blocked_url("https://github.githubassets.com/assets/app.css") is False

    # Hostname anchoring defeats query-string spoofing
    assert xeno_adblock.extract_youtube_id("https://evil.example/?u=youtube.com/watch?v=aircAruvnKk") is None
    assert xeno_adblock.extract_youtube_id("https://www.youtube.com/watch?v=aircAruvnKk") == "aircAruvnKk"
    assert xeno_adblock.extract_vimeo_id("https://evil.example/?next=vimeo.com/12345678") is None
    assert xeno_adblock.extract_vimeo_id("https://vimeo.com/12345678") == "12345678"


def test_updater_fail_closed_allowlist_and_prerelease_semver(monkeypatch):
    assert xeno_updater.parse_semver("v6.7.0-rc1") < xeno_updater.parse_semver("v6.7.0")
    assert xeno_updater.parse_semver("v6.7.0-alpha.1") < xeno_updater.parse_semver("v6.7.0-beta.1")
    assert xeno_updater.is_newer_version("v6.7.0", "v6.7.0-rc1") is True
    assert xeno_updater.is_newer_version("v6.7.0-rc1", "v6.7.0") is False

    assert xeno_updater.parse_sha256sums("z" * 64 + "  xeno-browser-windows-x64.exe") == {}

    with pytest.raises(ValueError):
        xeno_updater._validate_update_url("http://github.com/bahira/xeno-browser/releases")
    with pytest.raises(ValueError):
        xeno_updater._validate_update_url("https://evil.example/xeno.exe")

    # Frozen mode with missing checksums_url must fail closed
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        xeno_updater,
        "check_latest_release",
        lambda current_version=xeno_updater.CURRENT_VERSION: {
            "current": "v6.0.0",
            "latest_tag": "v9.9.9",
            "update_available": True,
            "release_url": "https://github.com/bahira/xeno-browser/releases",
            "asset_name": xeno_updater.asset_name_for_platform(),
            "download_url": "https://github.com/bahira/xeno-browser/releases/download/v9.9.9/bin",
            "checksums_url": None,
            "is_frozen": True,
        },
    )
    with pytest.raises(RuntimeError, match="SHA256SUMS.txt"):
        xeno_updater.apply_self_update(current_version="v6.0.0", relaunch=False)


def test_v5_utils_download_sanitization_and_xsync2(tmp_path):
    dm = xeno_v5_utils.DownloadManager(str(tmp_path))
    item = dm.save_bytes("https://example.com/CON.txt", b"hello", suggested_name="../../CON.txt.")
    assert item["filename"].startswith("_CON")
    assert len(item["sha256_full"]) == 64
    assert item["sha256"] == item["sha256_full"]

    # Short passphrase rejected
    with pytest.raises(ValueError):
        xeno_v5_utils.encrypt_sync_bundle({"k": "v"}, "short")

    # XSYNC2 roundtrip
    payload = {"bookmarks": [{"title": "X", "url": "https://example.com"}]}
    b2 = xeno_v5_utils.encrypt_sync_bundle(payload, "correct-horse-battery")
    assert base64.b64decode(b2)[:6] == b"XSYNC2"
    assert xeno_v5_utils.decrypt_sync_bundle(b2, "correct-horse-battery") == payload

    # Legacy XSYNC1 decrypt compatibility
    pw = "legacy-secret-pass"
    salt, nonce = os.urandom(16), os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 120_000, dklen=64)
    pt = zlib.compress(json.dumps(payload).encode("utf-8"))
    ks = xeno_v5_utils._keystream(dk[:32], nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    tag = hmac.new(dk[32:], b"XSYNC1" + salt + nonce + ct, hashlib.sha256).digest()
    b1 = base64.b64encode(b"XSYNC1" + salt + nonce + tag + ct).decode("ascii")
    assert xeno_v5_utils.decrypt_sync_bundle(b1, pw) == payload

    # Reject non-dict JSON payload inside PDF/sync bomb or invalid base64
    with pytest.raises(ValueError):
        xeno_v5_utils.decrypt_sync_bundle("!!!not-base64!!!", "correct-horse-battery")


def test_modules_session_recorder_and_builtin_modules(tmp_path):
    user_dir = tmp_path / "user_mods"
    user_dir.mkdir()
    (user_dir / "mod_bad.py").write_text(
        "XENO_MODULE = {'id': 'bad-mod', 'name': 'Bad', 'version': '1.0'}\n"
        "def on_url(u): return 'javascript:alert(1)'\n",
        encoding="utf-8",
    )
    # Disabled by default when user_dirs passed without opt-in
    mm_off = xeno_modules.ModuleManager([], user_dirs=[str(user_dir)], enable_user_modules=False)
    assert mm_off.list_modules() == []

    # Opt-in loads module, rejects unsafe scheme, increments error count
    mm_on = xeno_modules.ModuleManager([], user_dirs=[str(user_dir)], enable_user_modules=True)
    assert mm_on.apply_url_hooks("https://example.com/") == "https://example.com/"
    assert mm_on.list_modules()[0]["errors"] == 1

    # Session recorder: ephemeral writes nothing, redacts secrets, caps deque at 500
    rec = session_recorder.SessionRecorder(str(tmp_path / "never_created"), ephemeral=True)
    ev = rec.record({"url": "https://user:pw@api.example/cb?code=123&token=abc&ok=1"})
    assert "pw" not in ev["url"] and "123" not in ev["url"] and "abc" not in ev["url"]
    assert "ok=1" in ev["url"] and "REDACTED" in ev["url"]
    assert not (tmp_path / "never_created").exists()
    for i in range(550):
        rec.record({"url": f"https://example.com/{i}"})
    assert len(rec.get_events()) == 500

    # No false-positive on "cataloging" / "bloginfo", case-insensitive frame-ancestors
    cls_ok = session_recorder.classify_site_format("https://example.com/cataloging", "text/html", 2000, 10, 0)
    assert cls_ok["format"] == "html_ssr"
    cls_csp = session_recorder.classify_site_format(
        "https://example.com/page", "text/html", 2000, 10, 0, csp="FRAME-ANCESTORS   'NONE'"
    )
    assert cls_csp["iframe_blocked"] is True

    # Built-in module fixes
    assert mod_url_cleaner.on_url("https://example.com/?q=a%20b&si=keep&utm_source=x") == "https://example.com/?q=a%20b&si=keep"
    assert mod_url_cleaner.on_url("https://youtu.be/aircAruvnKk?si=track123&t=10") == "https://youtu.be/aircAruvnKk?t=10"
    doc = {"url": "https://arxiv.org/abs/2501.12345", "blocks": []}
    d1 = mod_arxiv_companion.on_document(doc)
    d2 = mod_arxiv_companion.on_document(d1)
    assert len(d2["blocks"]) == 1
    assert mod_arxiv_companion.on_document({"url": "https://evil.example/arxiv.org/abs/2501.12345", "blocks": []})["blocks"] == []


def test_pdf_shield_gsub_shield_and_vault_hardening(tmp_path):
    # Forbidden /XFA and /ObjStm flagged
    pdf_xfa = b"%PDF-1.4\n1 0 obj\n<< /XFA 2 0 R /ObjStm 3 0 R >>\nendobj\n%%EOF"
    audit = xeno_pdf_shield.audit_pdf_bytes(pdf_xfa)
    assert audit.safe is False
    assert "/XFA" in audit.blocked_names and "/ObjStm" in audit.blocked_names

    # Non-finite Type-4 arithmetic rejected
    with pytest.raises(ValueError):
        xeno_pdf_shield.eval_type4_sandboxed("{ 1e308 1e308 mul 0 0 }", 0.0, 0.0)

    # Render dimension cap enforced
    arena = XVMPageArena(budget_bytes=64 * 1024)
    clean_pdf = b"%PDF-1.4\n1 0 obj\n<< /FunctionType 4 /Domain [0 1 0 1] >>\nstream\n{ 0.5 }\nendstream\nendobj\n%%EOF"
    with pytest.raises(ValueError):
        xeno_pdf_shield.render_type4_ppm_and_cache(clean_pdf, arena, "k", width=2048, height=16)

    # Truncated SFNT rejected cleanly with ValueError
    otf, meta = xeno_gsub_shield.build_gsub_shield_otf()
    for trunc_len in (4, 16, 40, len(otf) // 2):
        with pytest.raises(ValueError):
            xeno_gsub_shield.GSUBShieldShaper(otf[:trunc_len], meta)

    # Vault rejects wrong-length SHA-256 hex
    v = XVMMmapVault(str(tmp_path / "v.mmap"))
    try:
        with pytest.raises(ValueError):
            v.put_raw("https://x.local", b"abc", 3, "aa" * 16)
    finally:
        v.close()


def test_round2_ssrf_cgnat_nat64_6to4_and_teredo():
    pool = xeno_browser.KeepAliveHTTPPool()
    for bad_url in (
        "http://100.64.0.1/",
        "http://100.100.100.200/latest/meta-data/",
        "http://[64:ff9b::127.0.0.1]/",
        "http://[64:ff9b::169.254.169.254]/",
        "http://[64:ff9b:1::1]/",
        "http://[2002:7f00:1::]/",
        "http://[2001:0000:4136:e378:8000:63bf:3fff:fdd2]/",
    ):
        with pytest.raises(ValueError):
            pool.get(bad_url, headers={}, allow_loopback=True)

    # _resolve_and_validate_url returns validated resolved_ip as 6th tuple item
    scheme, host, port, target, is_lb, resolved_ip = xeno_browser._resolve_and_validate_url(
        "http://127.0.0.1:8080/ok", allow_loopback=True
    )
    assert (scheme, host, port, target, is_lb, resolved_ip) == ("http", "127.0.0.1", 8080, "/ok", True, "127.0.0.1")


def test_round2_redirect_bounce_revokes_loopback_and_keepalive_headers(monkeypatch):
    # Loopback -> public -> loopback must be permanently blocked
    class _FakeResp:
        def __init__(self, status, headers, body, will_close=False):
            self.status = status
            self._headers = headers
            self._body = body
            self.reason = "OK"
            self.will_close = will_close
            self._closed = False

        def getheaders(self):
            return list(self._headers)

        def read(self, n=-1):
            self._closed = True
            return self._body

        def isclosed(self):
            return self._closed

    hop_seq = [
        _FakeResp(302, [("Location", "http://public.example/mid")], b""),
        _FakeResp(302, [("Location", "http://127.0.0.1:9999/secret")], b""),
    ]
    used_ips = []

    class _FakeConn:
        def __init__(self, host, port, *, pinned_ip, timeout=10.0):
            self.host = host
            self.port = port
            self.pinned_ip = pinned_ip
            self.timeout = timeout
            self.closed = False

        def request(self, method, target, headers=None):
            used_ips.append((self.host, self.pinned_ip, target))

        def getresponse(self):
            return hop_seq.pop(0)

        def close(self):
            self.closed = True

    def _fake_resolve(url, *, allow_loopback=False, blocked_ports=()):
        if "127.0.0.1" in url:
            if not allow_loopback:
                raise ValueError("Blocked SSRF target IP 127.0.0.1")
            return "http", "127.0.0.1", 9999, "/secret", True, "127.0.0.1"
        return "http", "public.example", 80, "/mid", False, "93.184.216.34"

    with monkeypatch.context() as mp:
        mp.setattr(xeno_browser, "_resolve_and_validate_url", _fake_resolve)
        mp.setattr(xeno_browser, "_PinnedHTTPConnection", _FakeConn)
        pool = xeno_browser.KeepAliveHTTPPool()
        with pytest.raises(ValueError, match="Blocked SSRF"):
            pool.get("http://127.0.0.1:9999/start", headers={}, allow_loopback=True)
        assert used_ips == [("127.0.0.1", "127.0.0.1", "/secret"), ("public.example", "93.184.216.34", "/mid")]

    # Multi-value CSP preserved & multi-token Connection: keep-alive, close prevents pooling
    class _MultiHdrHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", "default-src 'self'")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            self.send_header("Connection", "keep-alive, close")
            self.end_headers()
            self.wfile.write(body)

    srv = HTTPServer(("127.0.0.1", 0), _MultiHdrHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        p2 = xeno_browser.KeepAliveHTTPPool()
        _, hdrs, body = p2.get(f"http://127.0.0.1:{srv.server_address[1]}/csp", headers={}, allow_loopback=True)
        assert body == b"ok"
        assert "default-src 'self'" in hdrs["content-security-policy"]
        assert "frame-ancestors 'none'" in hdrs["content-security-policy"]
        assert p2._pools == {}
    finally:
        srv.shutdown()
        srv.server_close()


def test_round2_http_host_te_cl_get_auth_health_and_token_escaping():
    # Invalid custom token rejected
    with pytest.raises(ValueError):
        xeno_browser._resolve_api_token("short")
    with pytest.raises(ValueError):
        xeno_browser._resolve_api_token("</script><script>alert(1)</script>")

    # Escaping in _render_browser_html
    raw_bad = '</script><img src=x onerror="1">&'
    rendered = xeno_browser._render_browser_html(raw_bad).decode("utf-8")
    assert 'content="&lt;/script&gt;&lt;img src=x onerror=&quot;1&quot;&gt;&amp;"' in rendered
    assert "\\u003c/script\\u003e" in rendered
    assert raw_bad not in rendered

    engine = xeno_browser.XenoBrowserEngine(xvm_budget_bytes=64 * 1024, profile="sec_r2")
    srv = xeno_browser.create_server(("127.0.0.1", 0), engine)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]

        # Malformed Host headers rejected (403)
        for bad_host in (
            f"evil@127.0.0.1:{port}",
            f"127.0.0.1:{port}/path",
            f"127.0.0.1:{port}?q=1",
            f"127.0.0.1:{port}#frag",
            "127.0.0.1:1",
            "127.0.0.1",
        ):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/health", headers={"Host": bad_host})
            r = conn.getresponse()
            r.read()
            assert r.status == 403, bad_host
            conn.close()

        # /api/health unauthenticated and includes xl_browser
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/health")
        r = conn.getresponse()
        health = json.loads(r.read().decode("utf-8"))
        assert r.status == 200
        assert health["xl_browser"] in ("xl-c99", "xl-py-parity")
        conn.close()

        # Sensitive GET routes require X-Xeno-Token
        for route in ("/api/prefs", "/api/sessions", "/api/downloads", "/api/search?q=x", "/api/xvm", "/api/modules"):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", route)
            r = conn.getresponse()
            r.read()
            assert r.status == 403, route
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", route, headers={"X-Xeno-Token": srv.api_token})
            r = conn.getresponse()
            r.read()
            assert r.status == 200, route
            conn.close()

        # Transfer-Encoding rejected (400) & underscore Content-Length rejected (400)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/prefetch")
        conn.putheader("X-Xeno-Token", srv.api_token)
        conn.putheader("Transfer-Encoding", "chunked")
        conn.endheaders()
        r = conn.getresponse()
        r.read()
        assert r.status == 400
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/prefetch")
        conn.putheader("X-Xeno-Token", srv.api_token)
        conn.putheader("Content-Length", "1_000")
        conn.endheaders()
        r = conn.getresponse()
        r.read()
        assert r.status == 400
        conn.close()

        # /api/ingest-dom accepts 2.5 MiB (limit raised to 4 MiB)
        big_dom = json.dumps({"url": "https://dom.example/big", "html": "<p>" + ("a" * (2_500_000)) + "</p>"}).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/api/ingest-dom", body=big_dom, headers={"Content-Type": "application/json", "X-Xeno-Token": srv.api_token})
        r = conn.getresponse()
        r.read()
        assert r.status == 200
        conn.close()

        # UI hardening checks
        assert "Passphrase (min 12 chars)..." in xeno_browser.BROWSER_HTML
        assert 'referrerpolicy="no-referrer"' in xeno_browser.BROWSER_HTML
        assert 'sandbox="allow-scripts allow-same-origin allow-presentation allow-popups"' in xeno_browser.BROWSER_HTML
        assert 'x.sha256 || "").slice(0, 16)' in xeno_browser.BROWSER_HTML
        assert 'h === "::1"' in xeno_browser.BROWSER_HTML
    finally:
        srv.shutdown()
        srv.server_close()
        engine.close()


def test_round2_pdf_shield_runs_before_pypdf(monkeypatch):
    def _must_not_run(*args, **kwargs):
        raise AssertionError("extract_pdf_text must NOT be called for unsafe PDF")

    monkeypatch.setattr(xeno_browser, "extract_pdf_text", _must_not_run)
    bad_pdf = b"%PDF-1.4\n1 0 obj\n<< /JavaScript (app.alert(1)) >>\nendobj\n%%EOF"
    doc = xeno_browser._parse_pdf_with_shield(bad_pdf, "https://example.com/evil.pdf")
    assert doc["pdf_audit"]["safe"] is False
    assert "/JavaScript" in doc["pdf_audit"]["blocked_tokens"]
    assert len(doc["blocks"]) == 1
    assert "XENO-PDF-SHIELD" in doc["blocks"][0]["text"]


def test_round2_adblock_session_prefs_and_xvm_fallback(tmp_path):
    # New data: types blocked
    for bad in (
        "data:application/xhtml+xml,<html/>",
        "data:application/javascript,alert(1)",
        "data:text/xml,<xml/>",
    ):
        assert xeno_adblock.is_blocked_url(bad) is True

    # Fragment & expanded secret key redaction
    rec = session_recorder.SessionRecorder(str(tmp_path / "never"), ephemeral=True)
    u = (
        "https://app.example/cb?refresh_token=r1&client_secret=cs1&session=s1&sessionid=sid1"
        "&sid=s2&csrf=c1&state=st1&nonce=n1&authorization=a1&jwt=j1&oauth_token=o1&samlresponse=sr1"
        "#access_token=at1&id_token=it1&ok=yes"
    )
    ev = rec.record({"url": u})
    for leak in ("r1", "cs1", "sid1", "c1", "st1", "n1", "a1", "j1", "o1", "sr1", "at1", "it1"):
        assert f"={leak}" not in ev["url"], leak
    assert "ok=yes" in ev["url"]
    assert "access_token=REDACTED" in ev["url"]
    assert "id_token=REDACTED" in ev["url"]

    # PrefsStore skips oversized Chromium Bookmarks (>16 MiB)
    big_bm = tmp_path / "Bookmarks"
    big_bm.write_bytes(b"{" + b" " * (prefs_store.MAX_BOOKMARKS_FILE_BYTES + 16) + b"}")
    ps = prefs_store.PrefsStore(str(tmp_path / "prefs.json"))
    res = ps.import_chromium_bookmarks(custom_paths=[str(big_bm)])
    assert res["imported"] == 0

    # xvm_arena Python fallback handles negative view_h, NaN, negative hits & age
    import xvm_arena
    old_lib = xvm_arena.XL_LIB
    xvm_arena.XL_LIB = None
    try:
        _, _, vis_neg, n_neg, backend = xvm_arena.xl_layout_and_cull([10.0, 20.0], [5.0, 5.0], 0.0, -5.0)
        assert backend == "xl-py-parity" and vis_neg == [0, 0] and n_neg == 0
        _, _, vis_nan, n_nan, _ = xvm_arena.xl_layout_and_cull([10.0, 20.0], [5.0, 5.0], float("nan"), 100.0)
        assert vis_nan == [0, 0] and n_nan == 0
        # hits == -1 must NOT raise ZeroDivisionError; negative age clamped cleanly
        idx = xvm_arena.xl_pick_victim([100.0, 1.0], [-1.0, 0.0], [10.0, 50.0], 5.0)
        assert idx in (0, 1)
        idx_zero = xvm_arena.xl_pick_victim([5.0, 5.0], [0.0, 0.0], [0.0, 0.0], 5.0)
        assert idx_zero == 0
    finally:
        xvm_arena.XL_LIB = old_lib
