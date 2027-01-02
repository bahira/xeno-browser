#!/usr/bin/env python3
"""Minimal MCP (Model Context Protocol) stdio server for XENO-Browser.

Zero dependencies (stdlib only). Speaks newline-delimited JSON-RPC 2.0 on
stdin/stdout and forwards tool calls to the local XENO-Browser HTTP API
(token auth via the X-Xeno-Token header).

Usage:
  python mcp_server.py --token <X-Xeno-Token> [--base-url http://127.0.0.1:8780]
  XENO_API_TOKEN=... python mcp_server.py
  python mcp_server.py --self-check
  python mcp_server.py --version

Never logs to stdout (that is the MCP channel): diagnostics go to stderr.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import sys
import tempfile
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
                "render": {
                    "type": "string",
                    "enum": ["text", "html"],
                    "description": "text (default) returns the full document JSON; html writes a safe HTML artifact file and returns its path",
                },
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
        "name": "xeno_open_native",
        "description": "Open a URL in XENO-Browser's real native WebView2 window (live web lane) and return whether it opened.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "http(s) URL to open natively"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_sessions",
        "description": "Recent browser sessions recorded by the session recorder.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "xeno_security_audit",
        "description": "Offline security audit for HTTP headers, navigation firewall, IDN homograph spoofing, and HTTPS upgrade.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL or hostname to audit"},
                "headers": {"type": "object", "description": "Optional HTTP response headers map"},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_clean_url",
        "description": "Offline redirect unwrapper and tracking-parameter stripper.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "URL to unwrap and clean"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_eval_omnibox",
        "description": "Safe offline omnibox evaluator (arithmetic, base conversion, percentage, units).",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Expression or conversion query"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_extract_structured",
        "description": "Offline HTML structured data extractor (title, OG, JSON-LD, canonical, feeds, tables, links).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "html": {"type": "string", "description": "HTML document text"},
                "base_url": {"type": "string", "description": "Optional base URL for resolving relative links"},
            },
            "required": ["html"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_adblock_test",
        "description": "Offline test whether a request URL is blocked by XENO Adblock v2 rules.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Request URL to test"},
                "document_url": {"type": "string", "description": "Optional document origin URL"},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_feed_parse",
        "description": "Offline XXE-safe RSS 2.0 / Atom 1.0 XML parser.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "xml": {"type": "string", "description": "RSS or Atom XML document"},
                "max_items": {"type": "integer", "description": "Maximum items to return (default 50)"},
            },
            "required": ["xml"],
            "additionalProperties": False,
        },
    },
]

_OFFLINE_TOOLS = frozenset({
    "xeno_security_audit",
    "xeno_clean_url",
    "xeno_eval_omnibox",
    "xeno_extract_structured",
    "xeno_adblock_test",
    "xeno_feed_parse",
})

RESOURCES: List[Dict[str, str]] = [
    {
        "uri": "xeno://shortcuts",
        "name": "Keyboard Shortcuts",
        "description": "XENO-Browser keyboard shortcut catalog.",
        "mimeType": "application/json",
    },
    {
        "uri": "xeno://diagnostics",
        "name": "Runtime Diagnostics",
        "description": "Local XENO-Browser MCP diagnostics page (HTML with strict CSP).",
        "mimeType": "text/html",
    },
    {
        "uri": "xeno://audit-top200",
        "name": "Top-200 Site Audit Report",
        "description": "Summary of the XENO-Browser top-200 compatibility/security audit if present.",
        "mimeType": "application/json",
    },
]


class ApiError(RuntimeError):
    """HTTP/API failure surfaced to the agent as an MCP tool error."""


def _truncate(text: str, limit: int = MAX_TOOL_TEXT) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[... truncated: {len(text) - limit} chars; use a narrower request ...]"


_ARTIFACT_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre", "code"}
_ARTIFACT_CSS = (
    "body{background:#06070a;color:#e7e5e4;font:16px/1.6 system-ui,sans-serif;max-width:860px;margin:0 auto;padding:32px}"
    "header{border-bottom:1px solid #3f3a2f;margin-bottom:24px}h1{color:#e0b05c;font-size:1.6em}"
    ".url{color:#8a8578;font-size:.85em;word-break:break-all}pre{background:#12141a;padding:12px;overflow:auto}"
    "blockquote{border-left:3px solid #e0b05c;margin-left:0;padding-left:16px;color:#c8c3b8}"
)


def _artifact_dir() -> str:
    base = os.environ.get("LOCALAPPDATA")
    path = os.path.join(base, "XENO-Browser", "artifacts") if base else os.path.join(tempfile.gettempdir(), "xeno-browser-artifacts")
    os.makedirs(path, exist_ok=True)
    return path


def _write_artifact(doc: Dict[str, Any]) -> str:
    """Render a navigated document as a self-contained, fully escaped HTML file; return its path."""
    title = html.escape(str(doc.get("title") or doc.get("url") or "XENO page"))
    url = html.escape(str(doc.get("url") or ""))
    body = []
    for block in doc.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        tag = str(block.get("tag", "p")).lower()
        tag = tag if tag in _ARTIFACT_TAGS else "p"
        body.append(f"<{tag}>{html.escape(str(block.get('text', '')))}</{tag}>")
    page = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{title}</title><style>{_ARTIFACT_CSS}</style></head><body>"
        f'<header><h1>{title}</h1><p class="url">{url}</p></header>'
        + "\n".join(body)
        + "</body></html>"
    )
    digest = hashlib.sha256((str(doc.get("url")) + title).encode("utf-8", "ignore")).hexdigest()[:16]
    path = os.path.join(_artifact_dir(), digest + ".html")
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(page)
    except OSError as exc:
        raise ApiError(f"Cannot write artifact {path}: {exc}") from exc
    return path


class XenoApi:
    """Thin client for the local XENO-Browser HTTP API."""

    def __init__(self, base_url: str, token: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def redact(self, text: str) -> str:
        """Keep the token out of every message or tool result sent to the client."""
        return text.replace(self.token, "***") if self.token else text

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
            raise ApiError(self.redact(f"HTTP {exc.code} on {path}: {body or exc.reason}")) from exc
        except urllib.error.URLError as exc:
            raise ApiError(self.redact(f"Cannot reach XENO-Browser API at {self.base_url} ({exc.reason}); is the browser running with --port?")) from exc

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
        render = str(args.get("render", "text"))
        if render not in ("text", "html"):
            raise ValueError("xeno_navigate: 'render' must be 'text' or 'html'")
        payload = {
            "url": url,
            "scroll_y": float(args.get("scroll_y", 0.0)),
            "view_h": float(args.get("view_h", 820.0)),
            "bypass_cache": bool(args.get("bypass_cache", False)),
        }
        doc = api.post("/api/navigate", payload)
        if render == "html":
            if not isinstance(doc, dict):
                raise ApiError("xeno_navigate: unexpected API response (not an object)")
            summary = {k: doc.get(k) for k in ("url", "title", "from_xvm", "fetch_ms", "blocked_count", "bloat_stripped_pct", "link_count")}
            summary["blocks"] = len(doc.get("blocks") or [])
            summary["artifact_path"] = _write_artifact(doc)
            return _truncate(json.dumps(summary, ensure_ascii=False))
        return _truncate(json.dumps(doc, ensure_ascii=False))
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
    if name == "xeno_open_native":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xeno_open_native: 'url' is required")
        return _truncate(json.dumps(api.post("/api/open-native", {"url": url}), ensure_ascii=False))
    if name == "xeno_sessions":
        return _truncate(json.dumps(api.get("/api/sessions"), ensure_ascii=False))
    return _call_offline_tool(name, args)


def _call_offline_tool(name: str, args: Dict[str, Any]) -> str:
    """Execute a safe offline tool that requires no HTTP API connection."""
    if name == "xeno_security_audit":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xeno_security_audit: 'url' is required")
        raw_headers = args.get("headers")
        headers = raw_headers if isinstance(raw_headers, dict) else {}
        import xeno_security_audit

        allowed, reason = xeno_security_audit.check_navigation_firewall(url)
        upgraded, would_upgrade = xeno_security_audit.plan_https_upgrade(url)
        result = {
            "url": url,
            "firewall": {"allowed": allowed, "reason": reason},
            "homograph": xeno_security_audit.detect_homograph_spoof(url),
            "private_network": xeno_security_audit.is_private_network_target(url),
            "https_upgrade": {"url": upgraded, "upgraded": would_upgrade},
            "headers": xeno_security_audit.grade_security_headers(headers, url=url),
        }
        return _truncate(json.dumps(result, ensure_ascii=False))
    if name == "xeno_clean_url":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xeno_clean_url: 'url' is required")
        import xeno_smart_ux
        from modules import mod_url_cleaner

        unwrapped, did_unwrap = xeno_smart_ux.unwrap_redirect_url(url)
        cleaned = mod_url_cleaner.on_url(unwrapped)
        return _truncate(json.dumps({"original": url, "unwrapped": did_unwrap, "cleaned": cleaned}, ensure_ascii=False))
    if name == "xeno_eval_omnibox":
        query = str(args.get("query", ""))
        if not query:
            raise ValueError("xeno_eval_omnibox: 'query' is required")
        import xeno_smart_ux

        ans = xeno_smart_ux.eval_omnibox_instant(query)
        return _truncate(json.dumps({"query": query, "result": ans}, ensure_ascii=False))
    if name == "xeno_extract_structured":
        html_text = args.get("html")
        if not isinstance(html_text, str):
            raise ValueError("xeno_extract_structured: 'html' must be a string")
        base_url = str(args.get("base_url", ""))
        import xeno_smart_ux

        return _truncate(json.dumps(xeno_smart_ux.extract_structured_page(html_text, base_url=base_url), ensure_ascii=False))
    if name == "xeno_adblock_test":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xeno_adblock_test: 'url' is required")
        doc_url = str(args.get("document_url", ""))
        import xeno_adblock

        blocked, reason, rule = xeno_adblock._DEFAULT_ENGINE.evaluate_url(url, doc_url)
        return _truncate(
            json.dumps(
                {"url": url, "document_url": doc_url, "blocked": blocked, "reason": reason, "rule": rule},
                ensure_ascii=False,
            )
        )
    if name == "xeno_feed_parse":
        xml_text = args.get("xml")
        if not isinstance(xml_text, str) or not xml_text.strip():
            raise ValueError("xeno_feed_parse: 'xml' is required")
        max_items = int(args.get("max_items", 50))
        import xeno_power_features

        return _truncate(json.dumps(xeno_power_features.parse_feed_xml(xml_text, max_items=max_items), ensure_ascii=False))
    raise KeyError(name)


def read_resource(uri: str) -> Dict[str, Any]:
    """Resolve one built-in xeno:// MCP resource."""
    if uri == "xeno://shortcuts":
        import xeno_power_features

        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": json.dumps(list(xeno_power_features.SHORTCUTS_CATALOG), ensure_ascii=False, indent=2),
                }
            ]
        }
    if uri == "xeno://diagnostics":
        import xeno_smart_ux

        info = {
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "protocol_versions": list(PROTOCOL_VERSIONS),
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "tool_count": len(TOOLS),
            "resource_count": len(RESOURCES),
        }
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "text/html",
                    "text": xeno_smart_ux.build_diagnostics_html(info),
                }
            ]
        }
    if uri == "xeno://audit-top200":
        root = os.path.dirname(os.path.abspath(__file__))
        candidates = (
            os.path.join(root, "benchmarks", "audit_top200.json"),
            os.path.join(root, "docs", "audit_top200.json"),
        )
        payload: Dict[str, Any] = {"status": "not_generated", "sites_audited": 0, "summary": {}}
        for path in candidates:
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8") as fh:
                        loaded = json.load(fh)
                    if isinstance(loaded, dict):
                        payload = loaded
                        break
                except (OSError, json.JSONDecodeError):
                    pass
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": _truncate(json.dumps(payload, ensure_ascii=False, indent=2)),
                }
            ]
        }
    raise KeyError(uri)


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
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": SERVER_NAME, "title": SERVER_TITLE, "version": SERVER_VERSION},
                "instructions": (
                    "Tools to drive XENO-Browser: navigate, prefetch, semantic search, XVM stats, sessions, "
                    "plus offline security audit, URL cleaner, omnibox evaluator, structured extractor, adblock test, and feed parser. "
                    "Tool failures are returned with isError=true."
                ),
            }
            return self._result(msg_id, result)
        if method == "ping":
            return self._result(msg_id, {})
        if method == "resources/list":
            return self._result(msg_id, {"resources": RESOURCES})
        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or not uri:
                return self._error(msg_id, -32602, "Invalid params: 'uri' is required")
            try:
                res = read_resource(uri)
            except KeyError:
                return self._error(msg_id, -32002, f"Resource not found: {uri}")
            return self._result(msg_id, res)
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
            if self.api is None and name not in _OFFLINE_TOOLS:
                return self._result(msg_id, {"content": [{"type": "text", "text": "API client not configured"}], "isError": True})
            try:
                text = _call_offline_tool(name, args) if name in _OFFLINE_TOOLS and self.api is None else call_tool(self.api, name, args)  # type: ignore[arg-type]
                is_error = False
            except (ApiError, ValueError) as exc:
                text = str(exc)
                is_error = True
            # Single choke point: no tool text (success or error) reaches the client unredacted.
            out_text = self.api.redact(text) if self.api is not None else text
            return self._result(msg_id, {"content": [{"type": "text", "text": out_text}], "isError": is_error})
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


def _force_utf8_stdio() -> None:
    """MCP stdio is UTF-8; Windows consoles default to a legacy code page.

    Guards for replaced streams (pytest capture, StringIO) that have no reconfigure.
    """
    for stream in (sys.stdin, sys.stdout):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _silence_stdout() -> None:
    """Point fd 1 at devnull so the interpreter's shutdown flush cannot re-raise BrokenPipeError."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError):
        pass


def _serve_stdio(srv: McpServer) -> int:
    """The real transport loop: newline-delimited JSON-RPC on stdin/stdout.

    EOF on stdin and a closed stdout pipe both mean "client is gone": exit 0 quietly.
    """
    while True:
        try:
            line = sys.stdin.readline()
        except (OSError, ValueError):
            return 0
        if not line:
            return 0
        resp = srv.handle_line(line)
        if resp is None:
            continue
        try:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        except (BrokenPipeError, OSError):
            _silence_stdout()
            return 0


def main(argv: Optional[List[str]] = None) -> int:
    _force_utf8_stdio()
    ap = argparse.ArgumentParser(description="Minimal MCP stdio server for XENO-Browser")
    ap.add_argument("--base-url", default="http://127.0.0.1:8780", help="XENO-Browser API base URL")
    ap.add_argument("--token", default=os.environ.get("XENO_API_TOKEN", ""), help="X-Xeno-Token (or XENO_API_TOKEN)")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--version", action="version", version=f"{SERVER_NAME} {SERVER_VERSION}",
                    help="Print server name and version to stdout, then exit")
    ap.add_argument("--self-check", action="store_true", help="Validate message handling locally, no network")
    args = ap.parse_args(argv)

    if args.self_check:
        return _self_check()
    if not args.token:
        print("error: --token or XENO_API_TOKEN is required (see the browser settings)", file=sys.stderr)
        return 2

    srv = McpServer(api=XenoApi(args.base_url, args.token, timeout=args.timeout))
    print(f"{SERVER_NAME} {SERVER_VERSION} ready on stdio -> {args.base_url}", file=sys.stderr)
    return _serve_stdio(srv)


if __name__ == "__main__":
    raise SystemExit(main())
