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
import hmac
import html
import json
import os
import queue
import secrets
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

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
                "sanitize": {"type": "boolean", "description": "Sanitize untrusted page text against chat-template injection and invisible chars (default false)"},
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
                "sanitize": {"type": "boolean", "description": "Sanitize untrusted search snippets against chat-template injection and invisible chars (default false)"},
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
    {
        "name": "list_tabs",
        "description": "List open browser tabs (id, title, url, active state).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "close_tab",
        "description": "Close an open browser tab by tab_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tab_id": {"type": ["string", "integer"], "description": "Identifier of the tab to close"},
            },
            "required": ["tab_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dom_dump",
        "description": "Dump a bounded DOM snapshot for the active tab or specified URL/tab_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Optional URL to inspect"},
                "tab_id": {"type": ["string", "integer"], "description": "Optional tab id to inspect"},
                "max_nodes": {"type": "integer", "description": "Maximum DOM nodes to return (1..2000, default 200)"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "xl_render_snapshot",
        "description": "Render an offline XL-Engine snapshot for a cached URL and return layout/hash metadata.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Cached URL to render"},
                "width": {"type": "integer", "description": "Viewport width in px (1..2048, default 800)"},
                "height": {"type": "integer", "description": "Viewport height in px (1..2048, default 600)"},
                "scroll_y": {"type": "number", "description": "Vertical scroll offset (default 0)"},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reading_list",
        "description": "Manage the read-later reading list (list, add, remove, mark_read).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "add", "remove", "mark_read"],
                    "description": "Action to perform (default list)",
                },
                "url": {"type": "string", "description": "Article URL"},
                "title": {"type": "string", "description": "Optional article title"},
                "excerpt": {"type": "string", "description": "Optional article excerpt"},
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional tags for add",
                },
                "article_id": {"type": "string", "description": "Article id for remove/mark_read"},
                "read": {"type": "boolean", "description": "Read flag for mark_read (default true)"},
                "unread_only": {"type": "boolean", "description": "Filter list to unread items"},
                "query": {"type": "string", "description": "Optional search filter for list"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "domain_notes",
        "description": "Manage per-domain Markdown scratchpad notes (list, get, set, delete).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "get", "set", "delete"],
                    "description": "Action to perform (default list)",
                },
                "host": {"type": "string", "description": "Normalized domain/origin host"},
                "markdown": {"type": "string", "description": "Markdown note body for set"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "unified_search",
        "description": "Unified search across history, bookmarks, reading list, notes, and XVM cache.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query string"},
                "limit": {"type": "integer", "description": "Maximum results (1..100, default 20)"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xeno_sanitize_context",
        "description": "Offline untrusted web-context sanitizer: neutralizes chat-template control tags, strips invisible bidi/zero-width chars, redacts secrets/PII, and optionally wraps with a 128-bit CSPRNG sentinel.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Untrusted web text to sanitize"},
                "redact_secrets": {"type": "boolean", "description": "Redact API keys, tokens, and emails (default true)"},
                "wrap_sentinel": {"type": "boolean", "description": "Wrap output in a fresh 128-bit CSPRNG delimiter (default true)"},
            },
            "required": ["text"],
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
    "xeno_sanitize_context",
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


_SANITIZE_FIELDS = frozenset({"title", "text", "snippet", "excerpt", "content"})


def _sanitize_doc_payload(obj: Any, *, wrap_sentinel: bool = False) -> Any:
    import prompt_guard

    stats = {"neutralized_tags_count": 0, "invisible_chars_removed": 0, "redactions_count": 0}
    sentinel: Optional[str] = prompt_guard.generate_slot_sentinel() if wrap_sentinel else None

    def _walk(node: Any) -> Any:
        if isinstance(node, dict):
            out: Dict[str, Any] = {}
            for k, v in node.items():
                if k in _SANITIZE_FIELDS and isinstance(v, str):
                    res = prompt_guard.sanitize_web_context(v, redact_secrets=True, wrap_sentinel=False)
                    stats["neutralized_tags_count"] += len(res["neutralized_tags"])
                    stats["invisible_chars_removed"] += int(res["invisible_chars_removed"])
                    stats["redactions_count"] += int(res["redactions_count"])
                    out[k] = res["sanitized_text"]
                else:
                    out[k] = _walk(v)
            return out
        if isinstance(node, list):
            return [_walk(item) for item in node]
        return node

    cleaned = _walk(obj)
    if isinstance(cleaned, dict):
        cleaned["prompt_guard"] = {
            "sanitized": True,
            "sentinel": sentinel,
            **stats,
        }
    return cleaned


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
        do_sanitize = bool(args.get("sanitize", False))
        payload = {
            "url": url,
            "scroll_y": float(args.get("scroll_y", 0.0)),
            "view_h": float(args.get("view_h", 820.0)),
            "bypass_cache": bool(args.get("bypass_cache", False)),
        }
        doc = api.post("/api/navigate", payload)
        if do_sanitize:
            doc = _sanitize_doc_payload(doc, wrap_sentinel=False)
        if render == "html":
            if not isinstance(doc, dict):
                raise ApiError("xeno_navigate: unexpected API response (not an object)")
            summary = {k: doc.get(k) for k in ("url", "title", "from_xvm", "fetch_ms", "blocked_count", "bloat_stripped_pct", "link_count")}
            summary["blocks"] = len(doc.get("blocks") or [])
            summary["artifact_path"] = _write_artifact(doc)
            if do_sanitize and "prompt_guard" in doc:
                summary["prompt_guard"] = doc["prompt_guard"]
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
        res = api.get(f"/api/search?q={urllib.parse.quote(query)}")
        if bool(args.get("sanitize", False)):
            res = _sanitize_doc_payload(res, wrap_sentinel=False)
        return _truncate(json.dumps(res, ensure_ascii=False))
    if name == "xeno_xvm_stats":
        return _truncate(json.dumps(api.get("/api/xvm"), ensure_ascii=False))
    if name == "xeno_open_native":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xeno_open_native: 'url' is required")
        return _truncate(json.dumps(api.post("/api/open-native", {"url": url}), ensure_ascii=False))
    if name == "xeno_sessions":
        return _truncate(json.dumps(api.get("/api/sessions"), ensure_ascii=False))
    if name == "list_tabs":
        return _truncate(json.dumps(api.get("/api/tabs"), ensure_ascii=False))
    if name == "close_tab":
        tab_id = args.get("tab_id")
        if isinstance(tab_id, bool) or tab_id is None or str(tab_id).strip() == "":
            raise ValueError("close_tab: 'tab_id' is required")
        return _truncate(json.dumps(api.post("/api/tabs/close", {"tab_id": tab_id}), ensure_ascii=False))
    if name == "dom_dump":
        max_nodes = max(1, min(2000, int(args.get("max_nodes", 200))))
        payload_dom: Dict[str, Any] = {"max_nodes": max_nodes}
        if args.get("url"):
            payload_dom["url"] = str(args["url"])
        if args.get("tab_id") is not None and not isinstance(args.get("tab_id"), bool):
            payload_dom["tab_id"] = args["tab_id"]
        return _truncate(json.dumps(api.post("/api/dom-dump", payload_dom), ensure_ascii=False))
    if name == "xl_render_snapshot":
        url = str(args.get("url", ""))
        if not url:
            raise ValueError("xl_render_snapshot: 'url' is required")
        width = max(1, min(2048, int(args.get("width", 800))))
        height = max(1, min(2048, int(args.get("height", 600))))
        scroll_y = float(args.get("scroll_y", 0.0))
        return _truncate(
            json.dumps(
                api.post(
                    "/api/xl-render-snapshot",
                    {"url": url, "width": width, "height": height, "scroll_y": scroll_y},
                ),
                ensure_ascii=False,
            )
        )
    if name == "reading_list":
        action = str(args.get("action", "list"))
        if action not in ("list", "add", "remove", "mark_read"):
            raise ValueError("reading_list: 'action' must be one of list, add, remove, mark_read")
        if action == "list":
            params: Dict[str, str] = {}
            if args.get("unread_only"):
                params["unread_only"] = "1"
            if args.get("query"):
                params["q"] = str(args["query"])
            qs = f"?{urllib.parse.urlencode(params)}" if params else ""
            return _truncate(json.dumps(api.get(f"/api/reading-list{qs}"), ensure_ascii=False))
        rl_payload: Dict[str, Any] = {"action": action}
        if action == "add":
            url = str(args.get("url", "")).strip()
            if not url:
                raise ValueError("reading_list: 'url' is required for action='add'")
            rl_payload["url"] = url
            if args.get("title"):
                rl_payload["title"] = str(args["title"])
            if args.get("excerpt"):
                rl_payload["excerpt"] = str(args["excerpt"])
            if isinstance(args.get("tags"), list):
                rl_payload["tags"] = [str(t) for t in args["tags"]]
        else:
            article_id = str(args.get("article_id", "")).strip()
            url = str(args.get("url", "")).strip()
            if not article_id and not url:
                raise ValueError(f"reading_list: 'article_id' or 'url' is required for action={action!r}")
            if article_id:
                rl_payload["article_id"] = article_id
            if url:
                rl_payload["url"] = url
            if action == "mark_read":
                rl_payload["read"] = bool(args.get("read", True))
        return _truncate(json.dumps(api.post("/api/reading-list", rl_payload), ensure_ascii=False))
    if name == "domain_notes":
        action = str(args.get("action", "list"))
        if action not in ("list", "get", "set", "delete"):
            raise ValueError("domain_notes: 'action' must be one of list, get, set, delete")
        if action == "list":
            return _truncate(json.dumps(api.get("/api/domain-notes"), ensure_ascii=False))
        host = str(args.get("host", "")).strip()
        if not host:
            raise ValueError(f"domain_notes: 'host' is required for action={action!r}")
        if action == "get":
            return _truncate(
                json.dumps(api.get(f"/api/domain-notes?host={urllib.parse.quote(host)}"), ensure_ascii=False)
            )
        dn_payload: Dict[str, Any] = {"action": action, "host": host}
        if action == "set":
            if not isinstance(args.get("markdown"), str):
                raise ValueError("domain_notes: 'markdown' string is required for action='set'")
            dn_payload["markdown"] = args["markdown"]
        return _truncate(json.dumps(api.post("/api/domain-notes", dn_payload), ensure_ascii=False))
    if name == "unified_search":
        query = str(args.get("query", "")).strip()
        if not query:
            raise ValueError("unified_search: 'query' is required")
        limit = max(1, min(100, int(args.get("limit", 20))))
        qs = urllib.parse.urlencode({"q": query, "limit": str(limit)})
        return _truncate(json.dumps(api.get(f"/api/unified-search?{qs}"), ensure_ascii=False))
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
    if name == "xeno_sanitize_context":
        raw_text = args.get("text")
        if not isinstance(raw_text, str):
            raise ValueError("xeno_sanitize_context: 'text' must be a string")
        redact_secrets = bool(args.get("redact_secrets", True))
        wrap_sentinel = bool(args.get("wrap_sentinel", True))
        import prompt_guard

        return _truncate(
            json.dumps(
                prompt_guard.sanitize_web_context(
                    raw_text,
                    redact_secrets=redact_secrets,
                    wrap_sentinel=wrap_sentinel,
                ),
                ensure_ascii=False,
            )
        )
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
                    "Tools to drive XENO-Browser: navigate, prefetch, semantic & unified search, tabs, DOM dump, "
                    "XL render snapshots, reading list, domain notes, XVM stats, sessions, "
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


MAX_SSE_BODY_BYTES = 2 * 1024 * 1024


class McpHttpSseServer:
    """Loopback-only HTTP/SSE JSON-RPC transport for MCP protected by Bearer auth.

    Strictly binds to 127.0.0.1 and authenticates every request with
    ``Authorization: Bearer <token>`` verified via ``hmac.compare_digest``.
    """

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        auth_token: str,
        mcp_server: Optional[McpServer] = None,
        keepalive_interval_s: float = 15.0,
    ) -> None:
        if host != "127.0.0.1":
            raise ValueError("McpHttpSseServer must bind strictly to 127.0.0.1")
        if not isinstance(auth_token, str) or not auth_token.strip():
            raise ValueError("McpHttpSseServer requires a non-empty auth_token")
        if isinstance(port, bool) or not (0 <= int(port) <= 65535):
            raise ValueError(f"Invalid port: {port!r}")
        self.host = "127.0.0.1"
        self._requested_port = int(port)
        self._auth_token = auth_token
        self.mcp_server = mcp_server if mcp_server is not None else McpServer(api=None)
        self._keepalive_interval_s = max(0.2, float(keepalive_interval_s))
        self._sessions: Dict[str, queue.Queue[Optional[str]]] = {}
        self._sessions_lock = threading.Lock()
        self._stopping = threading.Event()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def port(self) -> int:
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self._requested_port

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _redact(self, text: str) -> str:
        return text.replace(self._auth_token, "***") if self._auth_token else text

    def _verify_bearer(self, header_value: Optional[str]) -> bool:
        if not header_value:
            return False
        parts = header_value.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return False
        presented = parts[1].strip()
        if not presented:
            return False
        return hmac.compare_digest(presented.encode("utf-8"), self._auth_token.encode("utf-8"))

    def _verify_host_and_origin(self, host_hdr: Optional[str], origin_hdr: Optional[str]) -> bool:
        if host_hdr:
            allowed_hosts = {self.host, f"{self.host}:{self.port}"}
            if host_hdr.strip().lower() not in allowed_hosts:
                return False
        if origin_hdr:
            parsed = urllib.parse.urlsplit(origin_hdr.strip())
            if parsed.scheme.lower() not in ("http", "https") or (parsed.hostname or "").lower() not in (
                "127.0.0.1",
                "localhost",
            ):
                return False
        return True

    def _register_session(self) -> Tuple[str, queue.Queue[Optional[str]]]:
        sid = secrets.token_hex(16)
        q: queue.Queue[Optional[str]] = queue.Queue(maxsize=128)
        with self._sessions_lock:
            self._sessions[sid] = q
        return sid, q

    def _drop_session(self, sid: str) -> None:
        with self._sessions_lock:
            self._sessions.pop(sid, None)

    def _enqueue_session(self, sid: str, payload: str) -> Tuple[bool, bool]:
        """Return (found, enqueued)."""
        with self._sessions_lock:
            q = self._sessions.get(sid)
        if q is None:
            return False, False
        try:
            q.put_nowait(payload)
            return True, True
        except queue.Full:
            return True, False

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        outer = self

        class _McpSseHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

            def _send_json(self, code: int, payload: Dict[str, Any], extra_headers: Optional[Dict[str, str]] = None) -> None:
                raw = outer._redact(json.dumps(payload, ensure_ascii=False)).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                for hk, hv in (extra_headers or {}).items():
                    self.send_header(hk, hv)
                self.end_headers()
                self.wfile.write(raw)

            def _authorize(self) -> bool:
                if not outer._verify_host_and_origin(self.headers.get("Host"), self.headers.get("Origin")):
                    self._send_json(403, {"error": "forbidden host or origin"})
                    return False
                if not outer._verify_bearer(self.headers.get("Authorization")):
                    self._send_json(
                        401,
                        {"error": "unauthorized"},
                        extra_headers={"WWW-Authenticate": 'Bearer realm="xeno-mcp"'},
                    )
                    return False
                return True

            def do_GET(self) -> None:
                if not self._authorize():
                    return
                parsed = urllib.parse.urlsplit(self.path)
                if parsed.path == "/health":
                    self._send_json(200, {"status": "ok", "transport": "http-sse", "tools": len(TOOLS)})
                    return
                if parsed.path != "/sse":
                    self._send_json(404, {"error": "not found"})
                    return
                sid, q = outer._register_session()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    self.wfile.write(f"event: endpoint\ndata: /message?session_id={sid}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    elapsed = 0.0
                    while not outer._stopping.is_set():
                        try:
                            item = q.get(timeout=0.25)
                            elapsed = 0.0
                        except queue.Empty:
                            elapsed += 0.25
                            if elapsed >= outer._keepalive_interval_s:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
                                elapsed = 0.0
                            continue
                        if item is None:
                            break
                        safe_item = outer._redact(item)
                        self.wfile.write(f"event: message\ndata: {safe_item}\n\n".encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    outer._drop_session(sid)

            def do_POST(self) -> None:
                if not self._authorize():
                    return
                parsed = urllib.parse.urlsplit(self.path)
                if parsed.path != "/message":
                    self._send_json(404, {"error": "not found"})
                    return
                raw_len = self.headers.get("Content-Length")
                try:
                    length = int(raw_len) if raw_len is not None else 0
                except ValueError:
                    self._send_json(400, {"error": "invalid Content-Length"})
                    return
                if length < 0 or length > MAX_SSE_BODY_BYTES:
                    self._send_json(413, {"error": "payload too large"})
                    return
                raw_body = self.rfile.read(length) if length > 0 else b""
                try:
                    msg = json.loads(raw_body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send_json(400, outer.mcp_server._error(None, -32700, "Parse error"))
                    return
                try:
                    resp = outer.mcp_server.handle(msg)
                except Exception as exc:
                    msg_id = msg.get("id") if isinstance(msg, dict) else None
                    resp = outer.mcp_server._error(msg_id, -32603, f"Internal error: {type(exc).__name__}: {exc}")

                qs = urllib.parse.parse_qs(parsed.query)
                sid_list = qs.get("session_id")
                if sid_list:
                    sid = sid_list[0]
                    if resp is None:
                        self._send_json(202, {"accepted": True})
                        return
                    found, enqueued = outer._enqueue_session(sid, json.dumps(resp, ensure_ascii=False))
                    if not found:
                        self._send_json(404, {"error": "unknown session_id"})
                        return
                    if not enqueued:
                        self._send_json(503, {"error": "session queue full"})
                        return
                    self._send_json(202, {"accepted": True, "session_id": sid})
                    return
                if resp is None:
                    self._send_json(202, {"accepted": True})
                    return
                self._send_json(200, resp)

        return _McpSseHandler

    def start(self) -> str:
        if self._httpd is not None:
            return self.url
        self._stopping.clear()
        httpd = ThreadingHTTPServer((self.host, self._requested_port), self._make_handler())
        httpd.daemon_threads = True
        self._httpd = httpd
        t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread = t
        t.start()
        return self.url

    def stop(self) -> None:
        self._stopping.set()
        with self._sessions_lock:
            queues = list(self._sessions.values())
            self._sessions.clear()
        for q in queues:
            try:
                q.put_nowait(None)
            except queue.Full:
                pass
        httpd = self._httpd
        thread = self._thread
        self._httpd = None
        self._thread = None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None:
            thread.join(timeout=3.0)

    def __enter__(self) -> McpHttpSseServer:
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.stop()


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
