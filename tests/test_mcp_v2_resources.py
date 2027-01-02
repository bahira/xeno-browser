"""Tests for MCP v2 offline tools & resources (v8.1)."""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_server


def _req(srv: mcp_server.McpServer, msg: dict) -> dict:
    resp = srv.handle(msg)
    assert resp is not None
    return resp


def test_initialize_advertises_resources_and_lists_new_tools():
    srv = mcp_server.McpServer(api=None)
    init = _req(srv, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})
    caps = init["result"]["capabilities"]
    assert "tools" in caps
    assert "resources" in caps

    tools = _req(srv, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in tools["result"]["tools"]}
    expected_all = {
        "xeno_health",
        "xeno_navigate",
        "xeno_prefetch",
        "xeno_search",
        "xeno_xvm_stats",
        "xeno_open_native",
        "xeno_sessions",
        "xeno_security_audit",
        "xeno_clean_url",
        "xeno_eval_omnibox",
        "xeno_extract_structured",
        "xeno_adblock_test",
        "xeno_feed_parse",
        "list_tabs",
        "close_tab",
        "dom_dump",
        "xl_render_snapshot",
        "reading_list",
        "domain_notes",
        "unified_search",
        "xeno_sanitize_context",
    }
    assert names == expected_all
    assert len(names) == 21


def test_offline_tools_work_without_api_client():
    srv = mcp_server.McpServer(api=None)

    def _call(name: str, args: dict) -> dict:
        resp = _req(srv, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        assert resp["result"]["isError"] is False, resp
        return json.loads(resp["result"]["content"][0]["text"])

    sec = _call("xeno_security_audit", {"url": "http://example.com/", "headers": {"X-Frame-Options": "DENY"}})
    assert sec["firewall"]["allowed"] is True
    assert sec["https_upgrade"]["upgraded"] is True
    assert "x-frame-options" in sec["headers"]["present"]

    cleaned = _call("xeno_clean_url", {"url": "https://www.google.com/url?q=https%3A%2F%2Fexample.com%2F%3Futm_source%3Dtest%26a%3D1"})
    assert cleaned["unwrapped"] is True
    assert cleaned["cleaned"] == "https://example.com/?a=1"

    calc = _call("xeno_eval_omnibox", {"query": "12 * (3 + 4)"})
    assert calc["result"]["result"] == "84"

    ext = _call("xeno_extract_structured", {"html": "<title>Hi</title><a href='/x'>X</a>", "base_url": "https://example.com/"})
    assert ext["title"] == "Hi"
    assert ext["links"] == ["https://example.com/x"]

    adb = _call("xeno_adblock_test", {"url": "https://doubleclick.net/ad.js", "document_url": "https://example.com/"})
    assert adb["blocked"] is True

    rss = """<rss version="2.0"><channel><title>Feed</title><item><title>Post</title><link>https://example.com/1</link></item></channel></rss>"""
    parsed = _call("xeno_feed_parse", {"xml": rss})
    assert parsed["format"] == "rss"
    assert parsed["items"][0]["title"] == "Post"


def test_feed_parse_rejects_xxe():
    srv = mcp_server.McpServer(api=None)
    resp = _req(
        srv,
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "xeno_feed_parse", "arguments": {"xml": "<!DOCTYPE foo [<!ENTITY x 'y'>]><rss/>"}},
        },
    )
    assert resp["result"]["isError"] is True
    assert "DOCTYPE" in resp["result"]["content"][0]["text"]


def test_resources_list_and_read():
    srv = mcp_server.McpServer(api=None)
    listed = _req(srv, {"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
    uris = {r["uri"] for r in listed["result"]["resources"]}
    assert uris == {"xeno://shortcuts", "xeno://diagnostics", "xeno://audit-top200"}

    sc = _req(srv, {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "xeno://shortcuts"}})
    sc_item = sc["result"]["contents"][0]
    assert sc_item["mimeType"] == "application/json"
    assert isinstance(json.loads(sc_item["text"]), list)

    diag = _req(srv, {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "xeno://diagnostics"}})
    diag_item = diag["result"]["contents"][0]
    assert diag_item["mimeType"] == "text/html"
    assert "Content-Security-Policy" in diag_item["text"]

    audit = _req(srv, {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "xeno://audit-top200"}})
    audit_item = audit["result"]["contents"][0]
    assert audit_item["mimeType"] == "application/json"
    assert isinstance(json.loads(audit_item["text"]), dict)

    missing = _req(srv, {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "xeno://nope"}})
    assert missing["error"]["code"] == -32002

    bad = _req(srv, {"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {}})
    assert bad["error"]["code"] == -32602
