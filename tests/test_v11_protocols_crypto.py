"""Comprehensive pytest suite for XENO-Browser v11 protocols, crypto, HTTP/SSE MCP, and CLI."""

from __future__ import annotations

import base64
import datetime
import hashlib
import http.client
import json
import math
import struct
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mcp_server
import xeno_crypto_v11 as xc
import xeno_protocols_v11 as xp
from tools import xeno_cli

CSP_LITERAL = (
    '<meta http-equiv="Content-Security-Policy" '
    "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:;\">"
)


def _dyn_secret(tag: str) -> str:
    """Build synthetic credentials dynamically to stay clean for secret scanners."""
    return f"synth_{tag}_" + ("aB3" * 4)


def _make_ssh_ed25519_line(seed_byte: int = 7, comment: str = "dev@xeno.local") -> str:
    def _ssh_str(data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + data

    pub = bytes([(seed_byte + i) % 256 for i in range(32)])
    blob = _ssh_str(b"ssh-ed25519") + _ssh_str(pub)
    b64 = base64.b64encode(blob).decode("ascii")
    return f"ssh-ed25519 {b64} {comment}"


def _make_ssh_rsa_line(mod_bytes_len: int = 256, comment: str = "rsa@xeno.local") -> str:
    def _ssh_str(data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + data

    exp = b"\x01\x00\x01"
    mod = b"\x80" + b"\xab" * (mod_bytes_len - 1)
    blob = _ssh_str(b"ssh-rsa") + _ssh_str(exp) + _ssh_str(mod)
    return f"ssh-rsa {base64.b64encode(blob).decode('ascii')} {comment}"


# ---------------------------------------------------------------------------
# Protocols: Gemini / Gopher / IPFS / ActivityPub
# ---------------------------------------------------------------------------


def test_gemtext_parse_render_and_csp() -> None:
    src = (
        "# Hello <script>alert(1)</script>\n"
        "## Sub\n"
        "### Small\n"
        "=> gemini://example.test/page Safe Link\n"
        "=> javascript:alert(1) Evil Link\n"
        "* Alpha\n"
        "* Beta\n"
        "> Quoted <b>text</b>\n"
        "```py\n"
        "print('<xss>')\n"
        "```\n"
        "Plain text.\n"
    )
    nodes = xp.parse_gemtext(src)
    types = [n["type"] for n in nodes]
    assert types == ["heading", "heading", "heading", "link", "link", "list_item", "list_item", "quote", "preformatted", "text"]

    html_out = xp.render_gemtext_html(src, title="<b>Gem</b>")
    assert CSP_LITERAL in html_out
    assert "<script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "javascript:" not in html_out
    assert "[blocked link]" in html_out
    assert "&lt;b&gt;Gem&lt;/b&gt;" in html_out


def test_gemini_fetch_tofu_and_redirect() -> None:
    cert_a = b"FAKE_CERT_A"
    cert_b = b"FAKE_CERT_B"
    calls: List[str] = []

    def _conn(url: str, _host: str, _port: int, _timeout: float) -> Tuple[bytes, bytes]:
        calls.append(url)
        if url.endswith("/redir"):
            return b"31 gemini://example.test/final\r\n", cert_a
        return b"20 text/gemini; charset=utf-8\r\n# Final\n", cert_a

    store: Dict[str, str] = {}
    res = xp.fetch_gemini("gemini://example.test/redir", tofu_store=store, _connector=_conn)
    assert res["status"] == 20
    assert res["tofu_status"] == "trusted_match"
    assert res["redirects"] == ["gemini://example.test/redir"]
    assert res["body"] == "# Final\n"
    assert "example.test:1965" in store

    # Changed certificate must fail TOFU pinning
    def _evil_conn(_url: str, _host: str, _port: int, _timeout: float) -> Tuple[bytes, bytes]:
        return b"20 text/gemini\r\npwned\n", cert_b

    with pytest.raises(ValueError, match="TOFU"):
        xp.fetch_gemini("gemini://example.test/final", tofu_store=store, _connector=_evil_conn)


def test_gophermap_parse_render_and_fetch_crlf_guard() -> None:
    menu = (
        "iWelcome <script>x</script>\t\terror.host\t1\r\n"
        "1Docs\t/docs\tgopher.example\t70\r\n"
        "3Missing\t\terror.host\t1\r\n"
        "hSite\tURL:https://example.test/home\terror.host\t1\r\n"
        "hBad\tURL:javascript:alert(1)\terror.host\t1\r\n"
        ".\r\n"
    )
    items = xp.parse_gophermap(menu)
    assert len(items) == 5
    assert items[1]["url"] == "gopher://gopher.example/1/docs"
    assert items[3]["url"] == "https://example.test/home"

    rendered = xp.render_gophermap_html(menu, title="Gopher <T>")
    assert CSP_LITERAL in rendered
    assert "<script>" not in rendered
    assert "javascript:" not in rendered
    assert "[ERROR]" in rendered

    class _FakeSock:
        def __init__(self) -> None:
            self.sent = b""
            self._chunks = [b"iHi\t\terror.host\t1\r\n.\r\n"]

        def __enter__(self) -> _FakeSock:
            return self

        def __exit__(self, *_a: Any) -> None:
            pass

        def sendall(self, data: bytes) -> None:
            self.sent += data

        def recv(self, _n: int) -> bytes:
            return self._chunks.pop(0) if self._chunks else b""

    sock = _FakeSock()
    fetched = xp.fetch_gopher("gopher://example.test/1/menu", _socket_factory=lambda _addr, _t: sock)
    assert sock.sent == b"/menu\r\n"
    assert fetched["items"][0]["display"] == "Hi"

    with pytest.raises(ValueError, match="CR/LF|CRLF"):
        xp.fetch_gopher("gopher://example.test/1/bad%0d%0aINJECT")


def test_local_ipfs_resolver_opt_in_and_ssrf_guards() -> None:
    cid = "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"
    with pytest.raises(ValueError, match="disabled"):
        xp.resolve_local_ipfs_url(f"ipfs://{cid}/index.html")

    assert (
        xp.resolve_local_ipfs_url(f"ipfs://{cid}/docs/index.html?v=1", enabled=True)
        == f"http://127.0.0.1:8080/ipfs/{cid}/docs/index.html?v=1"
    )
    for bad_gw in ("http://localhost:8080", "http://127.0.0.2:8080", "http://127.0.0.1:9090", "http://evil.com:8080", "https://127.0.0.1:8080"):
        with pytest.raises(ValueError):
            xp.resolve_local_ipfs_url(f"ipfs://{cid}", enabled=True, gateway=bad_gw)
    with pytest.raises(ValueError, match="traversal"):
        xp.resolve_local_ipfs_url(f"ipfs://{cid}/a/%2e%2e/secret", enabled=True)


def test_activitypub_parse_and_render_safe() -> None:
    feed_json = json.dumps(
        {
            "type": "OrderedCollection",
            "name": "Fediverse <Stream>",
            "orderedItems": [
                {
                    "type": "Create",
                    "actor": {"name": "Alice"},
                    "object": {
                        "type": "Note",
                        "id": "https://social.example/posts/1",
                        "content": "<p>Hello <script>evil()</script>world</p>",
                        "published": "2026-01-01T00:00:00Z",
                    },
                }
            ],
        }
    )
    parsed = xp.parse_activitypub_feed(feed_json)
    assert parsed["items"][0]["actor"] == "Alice"
    assert "evil()" not in parsed["items"][0]["content_text"]
    assert "Hello world" in parsed["items"][0]["content_text"]

    html_out = xp.render_activitypub_html(parsed)
    assert CSP_LITERAL in html_out
    assert "<script>" not in html_out
    assert "Fediverse &lt;Stream&gt;" in html_out


# ---------------------------------------------------------------------------
# Protocols: OPDS / OPML / WebMCP / OpenSearch / Well-known / TLS
# ---------------------------------------------------------------------------


def test_opds_12_atom_20_json_and_xxe_rejection() -> None:
    atom = (
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<id>urn:books</id><title>Library</title>"
        "<entry><id>b1</id><title>Book One</title><author><name>Ada</name></author>"
        '<link rel="http://opds-spec.org/acquisition" href="https://books.example/1.epub" type="application/epub+zip"/>'
        "</entry></feed>"
    )
    c1 = xp.parse_opds_catalog(atom)
    assert c1["format"] == "opds-1.2"
    assert c1["entries"][0]["authors"] == ["Ada"]
    assert len(c1["entries"][0]["acquisition_links"]) == 1

    opds2 = {
        "metadata": {"title": "OPDS2 Books", "identifier": "urn:o2"},
        "publications": [
            {
                "metadata": {"title": "Tome II", "author": {"name": "Grace"}},
                "links": [{"rel": "http://opds-spec.org/acquisition", "href": "https://books.example/2.epub", "type": "application/epub+zip"}],
            }
        ],
    }
    c2 = xp.parse_opds_catalog(opds2)
    assert c2["format"] == "opds-2.0"
    assert c2["entries"][0]["title"] == "Tome II"

    with pytest.raises(ValueError, match="XXE|DTD"):
        xp.parse_opds_catalog('<!DOCTYPE feed [<!ENTITY x "y">]><feed><title>&x;</title></feed>')


def test_opml_import_export_and_xxe_rejection() -> None:
    feeds = [
        {
            "text": "Tech",
            "title": "Tech",
            "children": [
                {"title": "Blog A", "xml_url": "https://blog.example/rss.xml", "html_url": "https://blog.example/"}
            ],
        }
    ]
    xml = xp.export_opml(feeds, title="My Feeds", owner_name="Yuri")
    assert '<?xml version="1.0" encoding="UTF-8"?>' in xml
    parsed = xp.import_opml(xml)
    assert parsed["title"] == "My Feeds"
    assert parsed["flat_feeds"][0]["xml_url"] == "https://blog.example/rss.xml"
    assert parsed["flat_feeds"][0]["category"] == "Tech"

    with pytest.raises(ValueError, match="XXE|DTD"):
        xp.import_opml('<!DOCTYPE opml [<!ENTITY e SYSTEM "file:///etc/passwd">]><opml><body>&e;</body></opml>')


def test_webmcp_extract_and_validate() -> None:
    page = (
        '<form toolname="search_docs" tooldescription="Search docs" action="/api/search" method="GET">'
        '<input name="q" type="text" required toolparamdescription="Query string">'
        "</form>"
        '<form toolname="evil" tooldescription="Evil" action="javascript:alert(1)" method="POST"></form>'
        '<script type="application/webmcp+json">'
        '{"name":"fetch_item","description":"Fetch item","method":"POST","endpoint":"https://example.test/item",'
        '"inputSchema":{"type":"object","properties":{"id":{"type":"integer"}},"required":["id"]}}'
        "</script>"
    )
    actions = xp.extract_webmcp_actions(page)
    assert [a["name"] for a in actions] == ["search_docs", "fetch_item"]
    bad = xp.validate_webmcp_action(
        {"name": "x", "description": "d", "inputSchema": {"type": "object", "properties": {"__proto__": {"type": "string"}}}}
    )
    assert bad["valid"] is False


def test_opensearch_and_well_known_and_tls_authority() -> None:
    os_xml = (
        '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
        "<ShortName>Wiki Search</ShortName>"
        '<Url type="text/html" template="https://wiki.example/search?q={searchTerms}"/>'
        "</OpenSearchDescription>"
    )
    os_res = xp.parse_opensearch_xml(os_xml)
    assert os_res["bang"] == "!wikisearch"
    assert "{searchTerms}" in os_res["bang_template"]

    with pytest.raises(ValueError, match="XXE|DTD"):
        xp.parse_opensearch_xml("<!DOCTYPE x><OpenSearchDescription/>")

    sec_txt = "# Security\nContact: mailto:sec@example.test\nExpires: 2099-12-31T23:59:59Z\n"
    st = xp.parse_security_txt(sec_txt, now=datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc))
    assert st["valid"] is True and st["is_expired"] is False
    wk = xp.parse_well_known_payload("/.well-known/security.txt", sec_txt)
    assert wk["format"] == "rfc9116"
    assert xp.parse_well_known_payload("webfinger", '{"subject":"acct:a@example.test"}')["format"] == "json"

    mk = xp.classify_tls_authority(
        {"issuer": ((("organizationName", "mkcert development CA"),),), "subject": ((("commonName", "app.local"),),)}
    )
    assert mk["category"] == "mkcert" and mk["is_local_dev"] is True and mk["warning"] == ""

    mk_warn = xp.classify_tls_authority(
        {"issuer": {"O": "mkcert"}, "subject": {"CN": "realbank.com"}}
    )
    assert mk_warn["warning"] != ""


# ---------------------------------------------------------------------------
# Protocols: Docs export / RIL / Cache / Picker / Recipe / API / HAR / Discovery
# ---------------------------------------------------------------------------


def test_zensical_mkdocs_export_and_traversal_block(tmp_path: Path) -> None:
    pages = [{"path": "index.md", "title": "Home", "content": "Welcome"}]
    res_z = xp.export_zensical_mkdocs_site(pages, tmp_path / "zsite", site_name="My Docs", engine="zensical")
    assert Path(res_z["config_path"]).name == "zensical.toml"
    assert (tmp_path / "zsite" / "docs" / "index.md").is_file()

    res_m = xp.export_zensical_mkdocs_site(pages, tmp_path / "msite", site_name='Docs: "Q"', engine="mkdocs")
    assert Path(res_m["config_path"]).name == "mkdocs.yml"
    assert "site_name:" in Path(res_m["config_path"]).read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="traversal|Invalid"):
        xp.export_zensical_mkdocs_site([{"path": "../escape.md", "content": "x"}], tmp_path / "bad")


def test_read_it_later_cache_picker_and_recipe_signing() -> None:
    tok = _dyn_secret("ril")
    for svc in ("wallabag", "linkding", "shaarli"):
        req = xp.build_read_it_later_request(svc, "https://ril.example", "https://news.example/1", title="T", tags=["dev"], token=tok)
        assert req["method"] == "POST"
        assert tok not in req["redacted_headers"].get("Authorization", "")
        assert tok not in req["url"]

    cache_ok = xp.analyze_http_cache_headers({"Cache-Control": "public, max-age=3600, immutable", "ETag": '"abc"'})
    assert cache_ok["cacheable"] is True and cache_ok["is_immutable"] is True and cache_ok["score"] == 100
    cache_bad = xp.analyze_http_cache_headers({"Cache-Control": "public, no-store", "Vary": "*"}, is_sensitive=True)
    assert cache_bad["score"] < 50

    js = xp.build_element_picker_js(max_selector_depth=4)
    assert "CSS.escape" in js and "innerHTML" not in js and "xeno_cosmetic_rule" in js

    rkey = _dyn_secret("recipe")
    bundle = xp.sign_recipe_bundle({"name": "clean-news", "steps": ["strip_ads"]}, rkey, key_id="k1")
    assert xp.verify_recipe_bundle(bundle, rkey)["valid"] is True
    tampered = dict(bundle)
    tampered["payload"] = {"name": "clean-news", "steps": ["evil"]}
    assert xp.verify_recipe_bundle(tampered, rkey)["valid"] is False
    assert xp.verify_recipe_bundle(bundle, _dyn_secret("wrong"))["valid"] is False
    assert len(xp.WEB_REGRESSION_CORPUS) >= 12


def test_api_helper_tls_inspector_har_viewports_and_discovery() -> None:
    tok = _dyn_secret("api")
    gql = xp.build_api_request(
        "https://api.example/graphql",
        headers={"Authorization": f"Bearer {tok}"},
        graphql_query="{ viewer { login } }",
        graphql_variables={"n": 1},
    )
    assert gql["method"] == "POST"
    assert gql["redacted_headers"]["Authorization"] == "[REDACTED]"

    resp = xp.format_api_response(200, {"Set-Cookie": "sid=secret"}, '{"ok":true}')
    assert resp["ok"] is True and resp["is_json"] is True and resp["safe_headers"]["Set-Cookie"] == "[REDACTED]"

    sec = xp.inspect_http_and_tls_security(
        "https://example.test/",
        {
            "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
            "Content-Security-Policy": "default-src 'none'",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=()",
        },
        tls_info={"protocol": "TLSv1.3", "cipher": "TLS_AES_256_GCM_SHA384", "cert_days_remaining": 90},
    )
    assert sec["overall_score"] == 100 and sec["grade"] == "A"

    weak_sec = xp.inspect_http_and_tls_security(
        "https://example.test/",
        {},
        tls_info={"protocol": "TLSv1.0", "cipher": "TLS_RSA_WITH_RC4_128_SHA", "cert_days_remaining": -2},
    )
    assert weak_sec["overall_score"] < 30

    har = xp.build_har_archive(
        [
            {
                "url": f"https://example.test/api?token={tok}&page=2",
                "request": {"headers": {"Authorization": f"Bearer {tok}", "Cookie": "a=b"}, "cookies": {"sid": "s1"}},
                "response": {"status": 200, "headers": {"Set-Cookie": "c=d"}, "body": "ok"},
            }
        ]
    )
    har_blob = json.dumps(har)
    assert har["log"]["version"] == "1.2"
    assert tok not in har_blob and "a=b" not in har_blob and "c=d" not in har_blob and "s1" not in har_blob
    assert xp.VIEWPORT_PRESETS["iphone_15"]["mobile"] is True

    rob = xp.parse_robots_txt("User-agent: *\nDisallow: /admin\nSitemap: https://example.test/sitemap.xml\n")
    assert rob["sitemaps"] == ["https://example.test/sitemap.xml"]
    sm = xp.parse_sitemap_xml('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.test/a</loc></url></urlset>')
    assert sm["count"] == 1
    with pytest.raises(ValueError, match="XXE|DTD"):
        xp.parse_sitemap_xml("<!DOCTYPE urlset><urlset/>")
    llms = xp.parse_llms_txt("# Project\n> Great docs\n## Guide\n- [Start](https://example.test/start): Begin here\n")
    assert llms["title"] == "Project" and llms["sections"][0]["links"][0]["title"] == "Start"
    oa = xp.detect_openapi_spec("openapi: 3.1.0\ninfo:\n  title: Demo\n  version: 1.0\npaths:\n  /items:\n    get:\n      summary: list\n")
    assert oa["detected"] is True and oa["format"] == "openapi-3" and "/items" in oa["paths"]


# ---------------------------------------------------------------------------
# Crypto primitives: Merkle / Shamir / Alias / Hash ring / CRDT / Shred / Duress / SSH / TTL / Diceware / Zeroize
# ---------------------------------------------------------------------------


def test_merkle_audit_log_proofs_and_tamper_detection() -> None:
    log = xc.MerkleAuditLog()
    empty_root = log.root_hash()
    assert empty_root == hashlib.sha256(b"").hexdigest()

    for i in range(5):  # odd count exercises promotion path
        idx = log.append({"event": f"nav-{i}", "seq": i})
        assert idx == i
    root = log.root_hash()
    for i in range(5):
        proof = log.inclusion_proof(i)
        assert xc.MerkleAuditLog.verify_proof({"event": f"nav-{i}", "seq": i}, proof, root) is True
        assert xc.MerkleAuditLog.verify_proof({"event": "tampered", "seq": i}, proof, root) is False
    assert log.verify_integrity() is True
    log._entries[2] = b"forged"
    assert log.verify_integrity() is False


def test_shamir_gf256_roundtrip_and_edge_cases() -> None:
    # Verify GF(256) multiplicative inverses across every nonzero byte.
    for a in range(1, 256):
        inv = xc._gf_div(1, a)
        assert xc._gf_mul(a, inv) == 1

    secret = bytes(range(256))  # all byte values including 0x00 and 0xFF
    shares = xc.shamir_split(secret, k=3, n=5)
    assert len(shares) == 5
    # Every 3-of-5 combination recovers bit-exactly
    assert xc.shamir_recover([shares[0], shares[2], shares[4]]) == secret
    assert xc.shamir_recover(shares[1:4]) == secret
    # All 5 shares also recover bit-exactly
    assert xc.shamir_recover(shares) == secret
    # Below threshold must NOT match secret
    assert xc.shamir_recover(shares[:2]) != secret

    with pytest.raises(ValueError):
        xc.shamir_split(b"", 2, 3)
    with pytest.raises(ValueError):
        xc.shamir_split(b"abc", 4, 3)
    with pytest.raises(ValueError):
        xc.shamir_recover([shares[0], shares[0]])


def test_disposable_alias_and_reproducible_hash_ring() -> None:
    mk = _dyn_secret("alias")
    a1 = xc.generate_disposable_alias(mk, "https://Shop.Example/cart", counter=0)
    a2 = xc.generate_disposable_alias(mk, "shop.example", counter=0)
    a3 = xc.generate_disposable_alias(mk, "shop.example", counter=1)
    a4 = xc.generate_disposable_alias(mk, "other.example", counter=0)
    assert a1 == a2 and a1 != a3 and a1 != a4 and "@" in a1

    h1 = hashlib.sha256(b"bin1").hexdigest()
    h2 = hashlib.sha256(b"bin2").hexdigest()
    ok = xc.verify_reproducible_hash_ring(
        [
            {"builder_id": "b1", "artifacts": {"xeno.exe": h1}},
            {"builder_id": "b2", "artifacts": {"xeno.exe": h1}},
        ]
    )
    assert ok["reproducible"] is True and ok["ring_hash"] is not None

    bad = xc.verify_reproducible_hash_ring(
        [
            {"builder_id": "b1", "artifacts": {"xeno.exe": h1}},
            {"builder_id": "b2", "artifacts": {"xeno.exe": h2}},
        ]
    )
    assert bad["reproducible"] is False and "xeno.exe" in bad["mismatches"]


def test_crdt_document_commutativity_add_wins_and_lww() -> None:
    a = xc.CrdtDocument("node-a")
    b = xc.CrdtDocument("node-b")
    a.put("bm1", {"title": "First"})
    b.merge(a)

    # Concurrent delete on A and update on B -> add-wins preserves B's write!
    a.delete("bm1")
    b.put("bm1", {"title": "Updated"})
    b.put("bm2", {"title": "Second"})

    ab = xc.CrdtDocument.from_state(a.to_state()).merge(b)
    ba = xc.CrdtDocument.from_state(b.to_state()).merge(a)
    assert ab.items() == ba.items()
    assert ab.get("bm1") == {"title": "Updated"}
    assert ab.get("bm2") == {"title": "Second"}
    # Idempotence
    before = ab.items()
    ab.merge(b)
    assert ab.items() == before


def test_domain_crypto_shredding_and_duress_router() -> None:
    vault = xc.DomainKeyVault()
    env_a = vault.encrypt("alpha.example", "secret-alpha")
    env_b = vault.encrypt("beta.example", "secret-beta")
    assert vault.decrypt(env_a) == b"secret-alpha"

    tampered = dict(env_a)
    tampered["ciphertext"] = "00" * (len(env_a["ciphertext"]) // 2)
    with pytest.raises(ValueError, match="tag"):
        vault.decrypt(tampered)

    assert vault.shred_domain("alpha.example") is True
    assert vault.is_shredded("alpha.example") is True
    with pytest.raises(KeyError):
        vault.decrypt(env_a)
    # Other domain remains intact
    assert vault.decrypt(env_b) == b"secret-beta"

    real_pw = _dyn_secret("real")
    duress_pw = _dyn_secret("duress")
    router = xc.DuressVaultRouter(
        real_pw,
        duress_pw,
        {"notes": ["real-secret"]},
        {"notes": ["grocery-list"]},
        iterations=10_000,
    )
    r_ok = router.unlock(real_pw)
    d_ok = router.unlock(duress_pw)
    bad = router.unlock(_dyn_secret("nope"))
    assert r_ok.keys() == d_ok.keys() == {"ok", "vault"}
    assert r_ok["ok"] is True and r_ok["vault"]["notes"] == ["real-secret"]
    assert d_ok["ok"] is True and d_ok["vault"]["notes"] == ["grocery-list"]
    assert bad == {"ok": False, "vault": None}


def test_ssh_keystore_ttl_vault_diceware_and_zeroization() -> None:
    store = xc.SshKeyStore()
    ed_line = _make_ssh_ed25519_line(5, "user@xeno")
    rec = store.add(ed_line, label="laptop")
    assert rec["fingerprint"].startswith("SHA256:")
    assert store.verify(ed_line) is True
    assert store.verify(_make_ssh_ed25519_line(9, "other@xeno")) is False
    assert store.add(_make_ssh_rsa_line(256))["key_type"] == "ssh-rsa"
    with pytest.raises(ValueError, match="2048"):
        store.parse_and_validate(_make_ssh_rsa_line(128))

    now = [100.0]
    ttl_vault = xc.ExpiringCredentialVault(clock=lambda: now[0])
    ttl_vault.set("tok", "ephemeral-val", 5.0)
    assert ttl_vault.get("tok") == "ephemeral-val"
    now[0] = 104.9
    assert ttl_vault.active_count() == 1
    now[0] = 105.0
    assert ttl_vault.get("tok") is None
    assert ttl_vault.active_count() == 0

    en = xc.generate_diceware_passphrase(8, language="en")
    fr = xc.generate_diceware_passphrase(8, language="fr")
    assert len(set(xc._DICEWARE_EN)) == 256
    assert len(set(xc._DICEWARE_FR)) == 256
    assert en["entropy_bits"] == pytest.approx(64.0)
    assert fr["entropy_bits"] == pytest.approx(64.0)
    assert len(en["words"]) == 8 and len(fr["words"]) == 8
    assert math.isclose(xc.generate_diceware_passphrase(6, language="mixed")["entropy_bits"], 6 * math.log2(len(set(xc._DICEWARE_EN + xc._DICEWARE_FR))), abs_tol=1e-3)

    buf = bytearray(b"sensitive-key-material")
    assert xc.zeroize_bytearray(buf) == len(buf)
    assert all(b == 0 for b in buf)
    diag = xc.check_memory_hardening()
    assert diag["platform"] == sys.platform
    assert isinstance(diag["recommendations"], list)


# ---------------------------------------------------------------------------
# MCP HTTP/SSE transport (#388)
# ---------------------------------------------------------------------------


def test_mcp_http_sse_server_auth_and_jsonrpc_stream() -> None:
    token = _dyn_secret("mcp_sse")
    with pytest.raises(ValueError, match="127.0.0.1"):
        mcp_server.McpHttpSseServer(host="0.0.0.0", auth_token=token)

    with mcp_server.McpHttpSseServer(auth_token=token, keepalive_interval_s=0.5) as srv:
        assert srv.url.startswith("http://127.0.0.1:")

        # Missing / bad Bearer token -> 401
        for hdrs in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {token}"}):
            req = urllib.request.Request(f"{srv.url}/health", headers=hdrs)
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(req, timeout=3.0)
            assert exc.value.code == 401

        # Foreign Origin -> 403
        req_orig = urllib.request.Request(
            f"{srv.url}/health",
            headers={"Authorization": f"Bearer {token}", "Origin": "https://evil.example"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_orig:
            urllib.request.urlopen(req_orig, timeout=3.0)
        assert exc_orig.value.code == 403

        # Authenticated health + direct POST /message -> 200
        req_ok = urllib.request.Request(f"{srv.url}/health", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req_ok, timeout=3.0) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["tools"] == 21

        # Open real SSE stream, read endpoint event, POST tools/list, receive SSE message event
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5.0)
        try:
            conn.request("GET", "/sse", headers={"Authorization": f"Bearer {token}"})
            sse_resp = conn.getresponse()
            assert sse_resp.status == 200
            ev_line = sse_resp.readline().decode("utf-8").strip()
            data_line = sse_resp.readline().decode("utf-8").strip()
            _blank = sse_resp.readline()
            assert ev_line == "event: endpoint"
            assert data_line.startswith("data: /message?session_id=")
            msg_path = data_line[len("data: ") :]

            rpc_body = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list"}).encode("utf-8")
            post_req = urllib.request.Request(
                f"{srv.url}{msg_path}",
                data=rpc_body,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(post_req, timeout=3.0) as post_resp:
                assert post_resp.status == 202

            ev2 = sse_resp.readline().decode("utf-8").strip()
            data2 = sse_resp.readline().decode("utf-8").strip()
            assert ev2 == "event: message"
            payload = json.loads(data2[len("data: ") :])
            assert payload["id"] == 7
            assert len(payload["result"]["tools"]) == 21
            assert "xeno_sanitize_context" in {t["name"] for t in payload["result"]["tools"]}
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Remote & Offline CLI (#190)
# ---------------------------------------------------------------------------


def test_xeno_cli_json_commands(tmp_path: Path) -> None:
    cli_token = _dyn_secret("cli")

    class _FakeBrowser(BaseHTTPRequestHandler):
        def log_message(self, *_a: Any) -> None:
            pass

        def _send(self, code: int, obj: Dict[str, Any]) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.headers.get("X-Xeno-Token") != cli_token:
                self._send(403, {"error": "denied"})
                return
            if self.path == "/api/health":
                self._send(200, {"status": "ok"})
            elif self.path == "/api/tabs":
                self._send(200, {"tabs": [{"id": 1, "url": "https://example.test"}]})
            elif self.path.startswith("/api/search"):
                self._send(200, {"results": [{"url": "https://example.test/hit"}]})
            else:
                self._send(404, {"error": "missing"})

        def do_POST(self) -> None:
            if self.headers.get("X-Xeno-Token") != cli_token:
                self._send(403, {"error": "denied"})
                return
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
            self._send(200, {"navigated": body.get("url")})

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeBrowser)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        def _run_cli(args: List[str]) -> Tuple[int, Dict[str, Any]]:
            proc = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "xeno_cli.py"), *args],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=15,
            )
            return proc.returncode, json.loads(proc.stdout)

        rc, h = _run_cli(["health", "--json", "--port", str(port), "--token", cli_token])
        assert rc == 0 and h["status"] == "ok"

        rc, h_pre = _run_cli(["--json", "--port", str(port), "--token", cli_token, "health"])
        assert rc == 0 and h_pre["status"] == "ok"

        rc, nav = _run_cli(["navigate", "https://example.test", "--json", "--port", str(port), "--token", cli_token])
        assert rc == 0 and nav["navigated"] == "https://example.test"

        rc, tabs = _run_cli(["tabs", "--json", "--port", str(port), "--token", cli_token])
        assert rc == 0 and len(tabs["tabs"]) == 1

        rc, srch = _run_cli(["search", "xeno", "--json", "--port", str(port), "--token", cli_token])
        assert rc == 0 and len(srch["results"]) == 1

        # Offline docs export
        md_dir = tmp_path / "md"
        md_dir.mkdir()
        (md_dir / "index.md").write_text("# Hello\n\nDocs body.", encoding="utf-8")
        out_docs = tmp_path / "site"
        rc, exp = _run_cli(["export-docs", str(md_dir), "--output", str(out_docs), "--json"])
        assert rc == 0 and exp["engine"] == "zensical" and (out_docs / "zensical.toml").is_file()

        # Offline render
        gmi = tmp_path / "page.gmi"
        gmi.write_text("# Gem <script>x</script>\n=> gemini://example.test/ Go\n", encoding="utf-8")
        rc, rnd = _run_cli(["offline-render", str(gmi), "--json"])
        assert rc == 0 and CSP_LITERAL in rnd["html"] and "<script>" not in rnd["html"]

        # Doctor
        rc, doc = _run_cli(["doctor", "--json", "--port", str(port), "--token", cli_token])
        assert rc == 0 and doc["status"] == "ok" and doc["api_reachable"] is True

        # Token redaction on error
        assert xeno_cli._redact(f"err {cli_token}", cli_token) == "err ***"
    finally:
        httpd.shutdown()
        httpd.server_close()
