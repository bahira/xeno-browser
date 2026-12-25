#!/usr/bin/env python3
"""Minimal MCP (Model Context Protocol) stdio server for XENO-Browser.

Zero dependencies (stdlib only). Speaks newline-delimited JSON-RPC 2.0 on
stdin/stdout and forwards tool calls to the local XENO-Browser HTTP API
(token auth via the X-Xeno-Token header).

Usage:
  python mcp_server.py --token <X-Xeno-Token> [--base-url http://127.0.0.1:8780]
  XENO_API_TOKEN=... python mcp_server.py
  python mcp_server.py --self-check

Never logs to stdout (that is the MCP channel): diagnostics go to stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

SERVER_NAME = "xeno-browser-mcp"
SERVER_TITLE = "XENO Browser MCP"
SERVER_VERSION = "0.1.0"
# Newest first; the first entry is what we answer when the client asks for an unknown version.
# Legacy-era server (initialize handshake): modern 2026-07-28 clients fall back to it.
# See docs/goal/M2-mcp-protocol.md for the negotiated profile.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18")
MAX_TOOL_TEXT = 20000  # chars returned to the agent per tool call (context guard)

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "xeno_health",
        "description": "Backend health of the running XENO-Browser (version, profile, loaded modules, native kernels).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "xeno_navigate",
        "description": "Fetch a URL through XENO-Browser (XL shield + XVM cache) and return the parsed document.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "http(s) URL to open"},
                "scroll_y": {"type": "number", "description": "Viewport scroll offset (default 0)"},
                "view_h": {"type": "number", "description": "Viewport height for visibility culling (default 820)"},
                "bypass_cache": {"type": "boolean", "description": "Skip the XVM warm cache (default false)"},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_prefetch",
        "description": "Warm a URL into the XVM cache in the background (no document returned).",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "http(s) URL to prefetch"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_search",
        "description": "Semantic search over visited pages (XPv4 Tier-2 RAM + mmap vault). The API returns at most 8 results.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language query"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_xvm_stats",
        "description": "XVM page arena statistics: resident/backing bytes, ratios, per-page SHA-256.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "xeno_sessions",
        "description": "Recent browser sessions recorded by the session recorder.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


class ApiError(RuntimeError):
    """HTTP/API failure surfaced to the agent as an MCP tool error."""


def _truncate(text: str, limit: int = MAX_TOOL_TEXT) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[... truncated: {len(text) - limit} chars; use a narrower request ...]"


class XenoApi:
    """Thin client for the local XENO-Browser HTTP API."""

    def __init__(self, base_url: str, token: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Any:
        url = self.base_url + path
        data = None
        headers = {"X-Xeno-Token": self.token, "Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:500]
            raise ApiError(f"HTTP {exc.code} on {path}: {body or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise ApiError(f"Cannot reach XENO-Browser API at {self.base_url} ({exc.reason}); is the browser running with --port?") from exc

    def get(self, path: str) -> Any:
        return self._request("GET", path)

    def post(self, path: str, payload: Dict[str, Any]) -> Any:
        return self._request("POST", path, payload)


def call_tool(api: XenoApi, name: str, args: Dict[str, Any]) -> str:
    """Execute one tool and return its text payload. Raises ApiError/ValueError on failure."""
    if name == "xeno_health":
        return _truncate(json.dumps(api.get("/api/health"), ensure_ascii=False))
    if name == "xeno_navigate":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xeno_navigate: 'url' is required")
        payload = {
            "url": url,
            "scroll_y": float(args.get("scroll_y", 0.0)),
            "view_h": float(args.get("view_h", 820.0)),
            "bypass_cache": bool(args.get("bypass_cache", False)),
        }
        return _truncate(json.dumps(api.post("/api/navigate", payload), ensure_ascii=False))
    if name == "xeno_prefetch":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xeno_prefetch: 'url' is required")
        return _truncate(json.dumps(api.post("/api/prefetch", {"url": url}), ensure_ascii=False))
    if name == "xeno_search":
        query = str(args.get("query", ""))
        if not query:
            raise ValueError("xeno_search: 'query' is required")
        return _truncate(json.dumps(api.get(f"/api/search?q={urllib.parse.quote(query)}"), ensure_ascii=False))
    if name == "xeno_xvm_stats":
        return _truncate(json.dumps(api.get("/api/xvm"), ensure_ascii=False))
    if name == "xeno_sessions":
        return _truncate(json.dumps(api.get("/api/sessions"), ensure_ascii=False))
    raise KeyError(name)


class McpServer:
    """Pure message layer: JSON-RPC in, JSON-RPC out (no I/O), so it is testable."""

    def __init__(self, api: Optional[XenoApi] = None) -> None:
        self.api = api

    # -- helpers -------------------------------------------------------
    @staticmethod
    def _result(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    def _negotiate_version(self, requested: Any) -> str:
        if isinstance(requested, str) and requested in PROTOCOL_VERSIONS:
            return requested
        return PROTOCOL_VERSIONS[0]

    # -- protocol ------------------------------------------------------
    def handle(self, msg: Any) -> Optional[Dict[str, Any]]:
        """Handle one decoded JSON-RPC message; return the response or None for notifications."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            msg_id = msg.get("id") if isinstance(msg, dict) else None
            return self._error(msg_id, -32600, "Invalid Request")
        method = msg["method"]
        msg_id = msg.get("id")
        is_notification = "id" not in msg
        raw_params = msg.get("params")
        params: Dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

        if is_notification:
            return None  # notifications/initialized, notifications/cancelled, ...

        if method == "initialize":
            result = {
                "protocolVersion": self._negotiate_version(params.get("protocolVersion")),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "title": SERVER_TITLE, "version": SERVER_VERSION},
                "instructions": (
                    "Tools to drive XENO-Browser: navigate, prefetch, semantic search, XVM stats, sessions. "
                    "Tool failures are returned with isError=true."
                ),
            }
            return self._result(msg_id, result)
        if method == "ping":
            return self._result(msg_id, {})
        if method == "tools/list":
            return self._result(msg_id, {"tools": TOOLS})
        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments")
            if not isinstance(name, str):
                return self._error(msg_id, -32602, "Invalid params: 'name' is required")
            if args is None:
                args = {}
            if not isinstance(args, dict):
                return self._error(msg_id, -32602, "Invalid params: 'arguments' must be an object")
            if name not in {t["name"] for t in TOOLS}:
                return self._error(msg_id, -32602, f"Unknown tool: {name}")
            if self.api is None:
                return self._result(msg_id, {"content": [{"type": "text", "text": "API client not configured"}], "isError": True})
            try:
                text = call_tool(self.api, name, args)
                return self._result(msg_id, {"content": [{"type": "text", "text": text}], "isError": False})
            except (ApiError, ValueError) as exc:
                return self._result(msg_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
        return self._error(msg_id, -32601, f"Method not found: {method}")

    def handle_line(self, line: str) -> Optional[Dict[str, Any]]:
        """Parse one wire line and handle it; malformed JSON becomes a -32700 error."""
        line = line.strip()
        if not line:
            return None
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            return self._error(None, -32700, "Parse error")
        try:
            return self.handle(msg)
        except Exception as exc:  # never kill the stdio loop on a dispatch bug
            msg_id = msg.get("id") if isinstance(msg, dict) else None
            return self._error(msg_id, -32603, f"Internal error: {type(exc).__name__}: {exc}")


def _self_check() -> int:
    srv = McpServer(api=None)
    init = srv.handle_line('{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"t","version":"0"}}}')
    assert init and init["result"]["protocolVersion"] == "2025-06-18", init
    fallback = srv.handle_line('{"jsonrpc":"2.0","id":5,"method":"initialize","params":{"protocolVersion":"1999-01-01"}}')
    assert fallback and fallback["result"]["protocolVersion"] == PROTOCOL_VERSIONS[0], fallback
    assert srv.handle_line('{"jsonrpc":"2.0","method":"notifications/initialized"}') is None
    tools = srv.handle_line('{"jsonrpc":"2.0","id":2,"method":"tools/list"}')
    assert tools and len(tools["result"]["tools"]) == len(TOOLS), tools
    bad = srv.handle_line('{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"nope","arguments":{}}}')
    assert bad and bad["error"]["code"] == -32602, bad
    parse = srv.handle_line("not json")
    assert parse and parse["error"]["code"] == -32700, parse
    unknown = srv.handle_line('{"jsonrpc":"2.0","id":4,"method":"whatever"}')
    assert unknown and unknown["error"]["code"] == -32601, unknown
    print("SELF-CHECK OK", file=sys.stderr)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Minimal MCP stdio server for XENO-Browser")
    ap.add_argument("--base-url", default="http://127.0.0.1:8780", help="XENO-Browser API base URL")
    ap.add_argument("--token", default=os.environ.get("XENO_API_TOKEN", ""), help="X-Xeno-Token (or XENO_API_TOKEN)")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--self-check", action="store_true", help="Validate message handling locally, no network")
    args = ap.parse_args(argv)

    if args.self_check:
        return _self_check()
    if not args.token:
        print("error: --token or XENO_API_TOKEN is required (see the browser settings)", file=sys.stderr)
        return 2

    srv = McpServer(api=XenoApi(args.base_url, args.token, timeout=args.timeout))
    print(f"{SERVER_NAME} {SERVER_VERSION} ready on stdio -> {args.base_url}", file=sys.stderr)
    for line in sys.stdin:
        resp = srv.handle_line(line)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
