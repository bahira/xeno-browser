import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest

import mcp_server

TOKEN = "test-token"


class _FakeApi(BaseHTTPRequestHandler):
    """Minimal stand-in for XENO-Browser's local token-authenticated API."""

    def log_message(self, *args):  # silence test output
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        if self.headers.get("X-Xeno-Token") != TOKEN:
            self._send(403, {"error": "invalid or missing X-Xeno-Token"})
            return False
        return True

    def do_GET(self):
        if not self._authorized():
            return
        if self.path.startswith("/api/health"):
            self._send(200, {"status": "ok", "version": "6.7.0"})
        elif self.path.startswith("/api/search"):
            self._send(200, {"results": [{"url": "https://xeno.local/a", "score": 0.9}]})
        elif self.path == "/api/xvm":
            self._send(200, {"resident_bytes": 128, "pages": 1})
        elif self.path == "/api/sessions":
            self._send(200, {"sessions": []})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._authorized():
            return
        n = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        if self.path == "/api/navigate":
            self._send(200, {"url": payload.get("url"), "title": "T", "fetch_ms": 1.5,
                             "blocks": [{"tag": "p", "text": 'hello <script>alert("x")</script>'}]})
        elif self.path == "/api/prefetch":
            self._send(200, {"queued": True})
        elif self.path == "/api/open-native":
            self._send(200, {"opened": True, "url": payload.get("url")})
        else:
            self._send(404, {"error": "not found"})


@pytest.fixture()
def fake_api():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeApi)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _api(base, token=TOKEN):
    return mcp_server.XenoApi(base, token, timeout=5.0)


def _call(srv, name, arguments=None, msg_id=1):
    req = {"jsonrpc": "2.0", "id": msg_id, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}}
    resp = srv.handle(req)
    assert resp is not None
    return resp


def _req(srv, msg):
    resp = srv.handle(msg)
    assert resp is not None
    return resp


def _line(srv, text):
    resp = srv.handle_line(text)
    assert resp is not None
    return resp


def test_initialize_negotiates_known_version_and_lists_tools():
    srv = mcp_server.McpServer()
    known = _req(srv, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    assert known["result"]["protocolVersion"] == "2025-06-18"
    assert known["result"]["serverInfo"]["name"] == mcp_server.SERVER_NAME
    assert "tools" in known["result"]["capabilities"]

    unknown = _req(srv, {"jsonrpc": "2.0", "id": 2, "method": "initialize",
                         "params": {"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    assert unknown["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSIONS[0] == "2025-11-25"

    tools = _req(srv, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    names = {t["name"] for t in tools["result"]["tools"]}
    assert names == {"xeno_health", "xeno_navigate", "xeno_prefetch", "xeno_search", "xeno_xvm_stats", "xeno_open_native", "xeno_sessions"}
    for t in tools["result"]["tools"]:
        assert t["inputSchema"]["type"] == "object"


def test_notifications_get_no_response():
    srv = mcp_server.McpServer()
    assert srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert srv.handle_line("") is None


def test_tool_calls_roundtrip_against_real_api(fake_api):
    srv = mcp_server.McpServer(api=_api(fake_api))
    health = _call(srv, "xeno_health")
    assert health["result"]["isError"] is False
    assert '"status": "ok"' in health["result"]["content"][0]["text"]

    nav = _call(srv, "xeno_navigate", {"url": "https://example.com/x"})
    assert nav["result"]["isError"] is False
    assert "example.com/x" in nav["result"]["content"][0]["text"]

    assert _call(srv, "xeno_prefetch", {"url": "https://example.com/y"})["result"]["isError"] is False
    assert _call(srv, "xeno_search", {"query": "xeno bf16"})["result"]["isError"] is False
    assert _call(srv, "xeno_xvm_stats")["result"]["isError"] is False
    assert _call(srv, "xeno_sessions")["result"]["isError"] is False


def test_wrong_token_is_a_tool_error_not_a_crash(fake_api):
    srv = mcp_server.McpServer(api=_api(fake_api, token="wrong"))
    resp = _call(srv, "xeno_health")
    assert resp["result"]["isError"] is True
    assert "HTTP 403" in resp["result"]["content"][0]["text"]
    assert "wrong" not in resp["result"]["content"][0]["text"]  # the token itself never leaks


def test_api_down_is_a_tool_error(fake_api):
    srv = mcp_server.McpServer(api=mcp_server.XenoApi("http://127.0.0.1:1", TOKEN, timeout=2.0))
    resp = _call(srv, "xeno_health")
    assert resp["result"]["isError"] is True
    assert "Cannot reach" in resp["result"]["content"][0]["text"]


def test_bad_tool_and_bad_params_are_jsonrpc_errors():
    srv = mcp_server.McpServer()
    assert _call(srv, "nope")["error"]["code"] == -32602
    bad_args = _req(srv, {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "xeno_health", "arguments": "oops"}})
    assert bad_args["error"]["code"] == -32602


def test_missing_url_argument_is_reported_as_tool_error(fake_api):
    srv = mcp_server.McpServer(api=_api(fake_api))
    resp = _call(srv, "xeno_navigate", {})
    assert resp["result"]["isError"] is True
    assert "url" in resp["result"]["content"][0]["text"]


def test_parse_error_invalid_request_and_unknown_method():
    srv = mcp_server.McpServer()
    assert _line(srv, "not json")["error"]["code"] == -32700
    assert _line(srv, "[1, 2]")["error"]["code"] == -32600
    assert _req(srv, {"jsonrpc": "2.0", "id": 9, "method": "nope"})["error"]["code"] == -32601


def test_unhandled_dispatch_exception_becomes_internal_error(monkeypatch):
    srv = mcp_server.McpServer(api=object())  # type: ignore[arg-type]

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(mcp_server, "call_tool", boom)
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "xeno_health", "arguments": {}}}
    resp = _line(srv, json.dumps(req))
    assert resp["error"]["code"] == -32603
    assert "boom" in resp["error"]["message"]


def test_navigate_default_render_is_text_without_artifact(fake_api):
    srv = mcp_server.McpServer(api=_api(fake_api))
    resp = _call(srv, "xeno_navigate", {"url": "https://example.com/x"})
    text = resp["result"]["content"][0]["text"]
    assert resp["result"]["isError"] is False
    assert "artifact_path" not in text


def test_navigate_html_render_writes_escaped_artifact(fake_api, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    srv = mcp_server.McpServer(api=_api(fake_api))
    resp = _call(srv, "xeno_navigate", {"url": "https://example.com/x", "render": "html"})
    assert resp["result"]["isError"] is False
    summary = json.loads(resp["result"]["content"][0]["text"])
    assert summary["url"] == "https://example.com/x"
    artifact = summary["artifact_path"]
    assert artifact.startswith(str(tmp_path))
    assert os.path.isfile(artifact)
    page = open(artifact, encoding="utf-8").read()
    assert 'hello &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;' in page  # content escaped
    assert "<script>alert" not in page


def test_invalid_render_value_is_a_tool_error(fake_api):
    srv = mcp_server.McpServer(api=_api(fake_api))
    resp = _call(srv, "xeno_navigate", {"url": "https://example.com/x", "render": "pdf"})
    assert resp["result"]["isError"] is True
    assert "render" in resp["result"]["content"][0]["text"]


def test_open_native_tool(fake_api):
    srv = mcp_server.McpServer(api=_api(fake_api))
    resp = _call(srv, "xeno_open_native", {"url": "https://example.com/live"})
    assert resp["result"]["isError"] is False
    assert "https://example.com/live" in resp["result"]["content"][0]["text"]


def test_large_results_are_truncated(fake_api):
    big = "x" * (mcp_server.MAX_TOOL_TEXT + 500)
    api = _api(fake_api)
    api.get = lambda path: {"blob": big}
    srv = mcp_server.McpServer(api=api)
    text = _call(srv, "xeno_xvm_stats")["result"]["content"][0]["text"]
    assert len(text) < mcp_server.MAX_TOOL_TEXT + 200
    assert "truncated" in text
