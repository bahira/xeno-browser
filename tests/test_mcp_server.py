import json
import os
import queue
import subprocess
import sys
import threading
import urllib.parse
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
            # Echoes the token in a 200 body: the server must redact it before the client sees it.
            self._send(200, {"status": "ok", "version": "6.7.0", "echo": self.headers.get("X-Xeno-Token")})
        elif self.path == "/api/echo-token":
            # Deliberately echoes the secret in an error body: the client must redact it.
            self._send(500, {"error": f"bad header X-Xeno-Token: {self.headers.get('X-Xeno-Token')}"})
        elif self.path.startswith("/api/search"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q", [""])[0]
            self._send(200, {"results": [{"url": "https://xeno.local/a", "score": 0.9}], "query": q})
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


# -- real stdio transport (subprocess) --------------------------------------


def _spawn_stdio(base_url, token=TOKEN, extra_env=None):
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)  # prove the server forces UTF-8 itself
    env.update(extra_env or {})
    return subprocess.Popen(
        [sys.executable, "mcp_server.py", "--token", token, "--base-url", base_url],
        cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )


def _pump_stdout(proc):
    """Read the child's stdout on a thread so tests can wait with a timeout instead of blocking."""
    q: queue.Queue[bytes] = queue.Queue()
    stdout = proc.stdout
    assert stdout is not None

    def _pump():
        for line in stdout:
            q.put(line)
        q.put(b"")  # EOF marker

    threading.Thread(target=_pump, daemon=True).start()
    return q


def _send(proc, msg):
    stdin = proc.stdin
    assert stdin is not None
    stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
    stdin.flush()


def _recv(q, timeout=30.0):
    raw = q.get(timeout=timeout)
    assert raw, "server closed stdout before answering"
    return json.loads(raw.decode("utf-8"))


def _shutdown(proc):
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except OSError:
            pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def test_stdio_subprocess_serves_real_jsonrpc_loop(fake_api):
    proc = _spawn_stdio(fake_api)
    try:
        q = _pump_stdout(proc)
        _send(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "pytest", "version": "0"}}})
        init = _recv(q)
        assert init["id"] == 1
        assert init["result"]["protocolVersion"] == "2025-06-18"
        assert init["result"]["serverInfo"]["name"] == mcp_server.SERVER_NAME

        _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        _send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        listed = _recv(q)
        assert listed["id"] == 2
        assert "xeno_health" in {t["name"] for t in listed["result"]["tools"]}

        _send(proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                     "params": {"name": "xeno_health", "arguments": {}}})
        health = _recv(q)
        assert health["id"] == 3
        assert health["result"]["isError"] is False
        assert '"status": "ok"' in health["result"]["content"][0]["text"]
        assert TOKEN not in json.dumps([init, listed, health])  # never on stdout
    finally:
        _shutdown(proc)
    assert proc.returncode == 0


def test_stdio_eof_on_stdin_exits_zero(fake_api):
    proc = _spawn_stdio(fake_api)
    assert proc.stdin is not None
    proc.stdin.close()
    assert proc.wait(timeout=30) == 0


def test_stdio_closed_stdout_exits_cleanly(fake_api):
    proc = _spawn_stdio(fake_api)
    assert proc.stdout is not None
    proc.stdout.close()  # client stops reading: the next write hits a broken pipe
    _send(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    _shutdown(proc)
    assert proc.returncode == 0
    stderr_pipe = proc.stderr
    assert stderr_pipe is not None
    stderr = stderr_pipe.read().decode("utf-8", errors="replace")
    assert "Traceback" not in stderr
    assert TOKEN not in stderr


def test_version_flag_prints_name_and_version():
    out = subprocess.run([sys.executable, "mcp_server.py", "--version"], cwd=ROOT,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0
    assert out.stdout.strip() == f"{mcp_server.SERVER_NAME} {mcp_server.SERVER_VERSION}"


def test_token_never_leaks_in_api_error(fake_api):
    api = mcp_server.XenoApi(fake_api, TOKEN, timeout=5.0)
    with pytest.raises(mcp_server.ApiError) as excinfo:
        api.get("/api/echo-token")
    message = str(excinfo.value)
    assert TOKEN not in message
    assert "***" in message


def test_token_never_leaks_in_successful_tool_result(fake_api):
    srv = mcp_server.McpServer(api=_api(fake_api))
    resp = _call(srv, "xeno_health")
    text = resp["result"]["content"][0]["text"]
    assert resp["result"]["isError"] is False
    assert TOKEN not in text
    assert "***" in text  # the nominal path is redacted too, not only HTTP errors


@pytest.mark.parametrize("extra_env", [None, {"PYTHONIOENCODING": "cp1252"}],
                         ids=["no-env", "legacy-cp1252-console"])
def test_stdio_roundtrips_non_ascii(fake_api, extra_env):
    # This host already defaults pipes to UTF-8, so the cp1252 case is what proves that
    # _force_utf8_stdio() wins over a legacy console encoding.
    query = "café 日本語"
    proc = _spawn_stdio(fake_api, extra_env=extra_env)
    try:
        q = _pump_stdout(proc)
        _send(proc, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "xeno_search", "arguments": {"query": query}}})
        resp = _recv(q)
        text = resp["result"]["content"][0]["text"]
        assert resp["result"]["isError"] is False
        assert query in text  # stdin decoded and stdout encoded as UTF-8 by the server itself
    finally:
        _shutdown(proc)
    assert proc.returncode == 0
