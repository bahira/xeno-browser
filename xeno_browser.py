#!/usr/bin/env python3
"""
XENO-Browser v2.0 — Hyper-Accelerated Minimal & Media Browser (XL + XVM).

Capabilities:
- Native XL (xeno-lang) AABB viewport culling & XVM eviction scoring (xl-c99 / parity)
- XVM 2 MiB Compressed Sliding-Window Page Arena with SHA-256 bit-exact verification
- Speculative Hover & Top-Link Prefetcher (`POST /api/prefetch`) -> 0.0 ms XVM instant hits
- Built-in Ad/Tracker/Bloat Blocker (strips scripts, styles, trackers, 1x1 pixels)
- Media Theater Engine: Privacy-enhanced YouTube/Vimeo Theater Player, HTML5 Video/Audio
  with 0.5x-2.5x speed controls, and full-screen Image Lightbox
- Obsidian & Warm Brass + 4x2 SSS Spritesheet UI with Ctrl+K Command Palette & Bangs

Usage:
    python xeno_browser.py --port 8780 --open
"""

from __future__ import annotations

import argparse
import codecs
import concurrent.futures
import hmac
import html
import inspect
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
if sys.platform == "win32" and "--desktop" in sys.argv:
    try:
        import ctypes as _ct_dpi
        _ct_dpi.windll.user32.SetProcessDpiAwarenessContext.argtypes = [_ct_dpi.c_void_p]
        _ct_dpi.windll.user32.SetProcessDpiAwarenessContext.restype = _ct_dpi.c_bool
        _ct_dpi.windll.user32.SetProcessDpiAwarenessContext(_ct_dpi.c_void_p(-4))
    except Exception:
        pass
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zlib
import http.client
from html.parser import HTMLParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from prefs_store import PrefsStore, sanitize_profile_name
from session_recorder import SessionRecorder, classify_site_format
from xeno_adblock import (
    classify_media_url,
    is_blocked_url,
    is_ui_chrome_image,
)
from xeno_modules import ModuleManager
from xeno_updater import CURRENT_VERSION, apply_self_update, check_latest_release
from xeno_v5_utils import DownloadManager, decrypt_sync_bundle, encrypt_sync_bundle, extract_pdf_text
from xl_html_shield import is_native_available as is_xl_shield_available, strip_html_bloat
from xvm_arena import XVMPageArena, xl_layout_and_cull_buffers

DEFAULT_PORT = 8780
DEFAULT_HOST = "127.0.0.1"
USER_AGENT = f"XENO-Browser/{CURRENT_VERSION} (+https://github.com/bahira/xeno-browser; XL+XVM)"
MAX_HTTP_BODY_BYTES = 3 * 1024 * 1024
MAX_DECOMPRESSED_BODY_BYTES = 16 * 1024 * 1024
MAX_PREFETCH_INFLIGHT = 32
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

POST_ONLY_PATHS = frozenset({
    "/api/navigate",
    "/api/prefetch",
    "/api/ingest-dom",
    "/api/index-snippet",
    "/api/update-apply",
    "/api/download",
    "/api/prefs/pin",
    "/api/sync/export",
    "/api/sync/import",
    "/api/modules/toggle",
    "/api/prefs/import-bookmarks",
    "/api/prefs/bookmark",
    "/api/prefs/always-live",
    "/api/open-native",
})

AUTH_REQUIRED_GET_PATHS = frozenset({
    "/api/prefs",
    "/api/sessions",
    "/api/downloads",
    "/api/search",
    "/api/xvm",
    "/api/modules",
})

_POST_MAX_LENGTHS = {
    "/api/ingest-dom": 4 * 1024 * 1024,
    "/api/sync/import": 4 * 1024 * 1024 + 65536,
}
_DEFAULT_POST_MAX_LENGTH = 65536
_API_TOKEN_RE = re.compile(r"^[A-Za-z0-9._~-]{16,128}$")
_NAT64_WELL_KNOWN = ipaddress.IPv6Network("64:ff9b::/96")
_NAT64_LOCAL_USE = ipaddress.IPv6Network("64:ff9b:1::/48")


def _resolve_api_token(explicit_token: Optional[str] = None) -> str:
    cand = explicit_token if explicit_token is not None else os.environ.get("XENO_API_TOKEN")
    if cand is None or cand == "":
        return secrets.token_urlsafe(32)
    if not isinstance(cand, str) or not _API_TOKEN_RE.match(cand):
        raise ValueError("Invalid XENO_API_TOKEN: must match ^[A-Za-z0-9._~-]{16,128}$")
    return cand


def is_safe_http_url(url: str) -> bool:
    """Allow only clean http/https URLs with a non-empty hostname and no control chars."""
    if not isinstance(url, str):
        return False
    u = url.strip()
    if not u or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in u):
        return False
    try:
        parsed = urllib.parse.urlparse(u)
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname)


def _is_loopback_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return ip_obj.is_loopback


def _is_forbidden_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_loopback: bool,
    _depth: int = 0,
) -> bool:
    if _depth > 4:
        return True
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            return _is_forbidden_ip(ip_obj.ipv4_mapped, allow_loopback=allow_loopback, _depth=_depth + 1)
        if ip_obj.sixtofour is not None:
            if _is_forbidden_ip(ip_obj.sixtofour, allow_loopback=False, _depth=_depth + 1):
                return True
        if ip_obj.teredo is not None:
            t_server, t_client = ip_obj.teredo
            if (
                _is_forbidden_ip(t_server, allow_loopback=False, _depth=_depth + 1)
                or _is_forbidden_ip(t_client, allow_loopback=False, _depth=_depth + 1)
            ):
                return True
        if ip_obj in _NAT64_LOCAL_USE:
            return True
        if ip_obj in _NAT64_WELL_KNOWN:
            embedded = ipaddress.IPv4Address(int(ip_obj) & 0xFFFFFFFF)
            if _is_forbidden_ip(embedded, allow_loopback=False, _depth=_depth + 1):
                return True
    if str(ip_obj) == "169.254.169.254":
        return True
    if ip_obj.is_loopback:
        return not allow_loopback
    if not ip_obj.is_global:
        return True
    return bool(
        ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _resolve_and_validate_url(
    url: str,
    *,
    allow_loopback: bool = False,
    blocked_ports: Set[int] | Tuple[int, ...] = (),
) -> Tuple[str, str, int, str, bool, str]:
    """Validate URL scheme/host/IP against SSRF rules. Returns (scheme, host, port, target, is_loopback, resolved_ip)."""
    if not is_safe_http_url(url):
        raise ValueError(f"Blocked non-http(s) or malformed URL: {url!r}")
    p = urllib.parse.urlparse(url.strip())
    scheme = p.scheme.lower()
    host = (p.hostname or "").rstrip(".").lower()
    port = p.port or (443 if scheme == "https" else 80)
    if not (1 <= port <= 65535):
        raise ValueError(f"Invalid port {port}")
    if port in blocked_ports:
        raise ValueError(f"Blocked request to local XENO server port {port}")
    # Fast-reject literal IPs before DNS lookup
    saw_loopback = False
    resolved_ip = ""
    try:
        lit = ipaddress.ip_address(host)
        if _is_forbidden_ip(lit, allow_loopback=allow_loopback):
            raise ValueError(f"Blocked SSRF target IP {lit}")
        saw_loopback = _is_loopback_ip(lit)
        resolved_ip = str(lit)
    except ValueError as exc:
        if "Blocked SSRF" in str(exc):
            raise
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as dns_exc:
            raise ValueError(f"DNS resolution failed for {host}: {dns_exc}") from dns_exc
        if not infos:
            raise ValueError(f"No IP addresses resolved for {host}")
        for info in infos:
            addr_str = str(info[4][0]).split("%", 1)[0]
            ip_obj = ipaddress.ip_address(addr_str)
            if _is_forbidden_ip(ip_obj, allow_loopback=allow_loopback):
                raise ValueError(f"Blocked SSRF resolved IP {ip_obj} for host {host}")
            if _is_loopback_ip(ip_obj):
                saw_loopback = True
            if not resolved_ip:
                resolved_ip = str(ip_obj)
    target = (p.path or "/") + (f"?{p.query}" if p.query else "")
    return scheme, host, port, target, saw_loopback, resolved_ip


def _bounded_decompress(data: bytes, content_encoding: str, max_bytes: int = MAX_DECOMPRESSED_BODY_BYTES) -> bytes:
    enc = (content_encoding or "").lower()
    wbits_order: Tuple[int, ...]
    if "gzip" in enc:
        wbits_order = (16 + zlib.MAX_WBITS,)
    elif "deflate" in enc:
        wbits_order = (zlib.MAX_WBITS, -zlib.MAX_WBITS)
    else:
        return data
    last_exc: Optional[Exception] = None
    for wb in wbits_order:
        try:
            decomp = zlib.decompressobj(wb)
            out = decomp.decompress(data, max_bytes + 1)
            if len(out) > max_bytes or decomp.unconsumed_tail:
                raise ValueError(f"Decompressed response exceeded {max_bytes} bytes")
            tail = decomp.flush()
            if len(out) + len(tail) > max_bytes:
                raise ValueError(f"Decompressed response exceeded {max_bytes} bytes")
            if not decomp.eof:
                raise ValueError("Truncated compressed response stream")
            return out + tail
        except ValueError:
            raise
        except zlib.error as exc:
            last_exc = exc
            continue
    raise ValueError(f"Corrupt {enc} content encoding: {last_exc}")


def _safe_charset(ctype: str) -> str:
    m_cs = re.search(r"charset=([^\s;]+)", ctype or "", re.IGNORECASE)
    cand = m_cs.group(1).strip("\"'") if m_cs else "utf-8"
    try:
        return codecs.lookup(cand).name
    except LookupError:
        return "utf-8"


# ---------------------------------------------------------------------------
# Semantic HTML5 Parser + Ad/Tracker Blocker + Media Extractor
# ---------------------------------------------------------------------------
class XenoHTMLParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "nav", "header", "footer", "aside", "form"}
    RAW_SKIP_TAGS = {"script", "style", "noscript", "template"}
    BLOCK_TAGS = {"h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote", "tr", "dt", "dd"}

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title = ""
        self._in_title = False
        self._skip_stack: List[str] = []
        self._cur_tag: Optional[str] = None
        self._cur_text: List[str] = []
        self._cur_links: List[Dict[str, str]] = []
        self._active_href: Optional[str] = None
        self._active_link_text: List[str] = []
        self.blocks: List[Dict[str, Any]] = []
        self.all_links: List[Dict[str, str]] = []
        self.media: List[Dict[str, Any]] = []
        self._seen_media: Set[str] = set()
        self.blocked_count = 0

    def _add_media(self, item: Dict[str, Any]) -> None:
        key = item.get("embed") or item.get("url") or item.get("src") or ""
        if key and key not in self._seen_media:
            self._seen_media.add(key)
            self.media.append(item)

    def _flush(self) -> None:
        if not self._cur_tag:
            return
        raw_txt = "".join(self._cur_text)
        txt = raw_txt if self._cur_tag == "pre" else re.sub(r"\s+", " ", raw_txt).strip()
        if txt:
            est_lines = max(1, (len(txt) // 78) + (txt.count("\n") if self._cur_tag == "pre" else 0) + 1)
            line_h = {"h1": 40.0, "h2": 32.0, "h3": 26.0, "h4": 22.0, "pre": 19.0}.get(self._cur_tag, 22.0)
            height = min(640.0, est_lines * line_h + 12.0)
            margin = 18.0 if self._cur_tag in ("h1", "h2", "pre") else 10.0
            self.blocks.append({
                "tag": self._cur_tag,
                "text": txt[:4000],
                "links": self._cur_links[:24],
                "height": round(height, 1),
                "margin": margin,
            })
        self._cur_tag = None
        self._cur_text = []
        self._cur_links = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self._skip_stack:
            if t in self.SKIP_TAGS and self._skip_stack[-1] not in self.RAW_SKIP_TAGS:
                self._skip_stack.append(t)
                self.blocked_count += 1
            return
        if t in self.SKIP_TAGS:
            self._skip_stack.append(t)
            self.blocked_count += 1
            return
        if t == "title":
            self._in_title = True
            return

        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "a":
            href = attr_map.get("href", "").strip()
            if href and not href.startswith(("mailto:", "#")):
                full = urllib.parse.urljoin(self.base_url, href)
                if not is_safe_http_url(full) or is_blocked_url(full):
                    self.blocked_count += 1
                else:
                    self._active_href = full
                    self._active_link_text = []
        elif t == "iframe":
            src = attr_map.get("src", "").strip()
            if src:
                full = urllib.parse.urljoin(self.base_url, src)
                m = classify_media_url(full, attr_map.get("title", "")) if is_safe_http_url(full) else None
                if m:
                    self._add_media(m)
                    self._flush()
                    self.blocks.append({
                        "tag": "media",
                        "media": m,
                        "text": m["title"],
                        "links": [],
                        "height": 340.0,
                        "margin": 16.0,
                    })
                else:
                    self.blocked_count += 1
        elif t in ("video", "audio", "source"):
            src = (attr_map.get("src") or attr_map.get("data-src") or "").strip()
            if src:
                full = urllib.parse.urljoin(self.base_url, src)
                if not is_safe_http_url(full) or is_blocked_url(full):
                    self.blocked_count += 1
                else:
                    kind = "audio" if t == "audio" or "audio" in attr_map.get("type", "") else "video"
                    m = classify_media_url(full) or {"kind": kind, "url": full, "title": full.rsplit("/", 1)[-1]}
                    self._add_media(m)
                    self._flush()
                    self.blocks.append({
                        "tag": "media",
                        "media": m,
                        "text": m["title"],
                        "links": [],
                        "height": 320.0 if m["kind"] != "audio" else 76.0,
                        "margin": 14.0,
                    })
        elif t == "img":
            src = (attr_map.get("src") or attr_map.get("data-src") or "").strip()
            alt = attr_map.get("alt", "").strip()
            w_attr = attr_map.get("width", "")
            h_attr = attr_map.get("height", "")
            if w_attr in ("1", "0") or h_attr in ("1", "0"):
                self.blocked_count += 1
                return
            if src:
                full = urllib.parse.urljoin(self.base_url, src)
                if not is_safe_http_url(full) or is_blocked_url(full) or is_ui_chrome_image(full):
                    self.blocked_count += 1
                    return
                self._add_media({"kind": "image", "url": full, "title": alt or full.rsplit("/", 1)[-1]})
                self._flush()
                self.blocks.append({
                    "tag": "img",
                    "text": alt or full,
                    "src": full,
                    "links": [],
                    "height": 180.0,
                    "margin": 14.0,
                })
        elif t == "hr":
            self._flush()
            self.blocks.append({"tag": "hr", "text": "", "links": [], "height": 8.0, "margin": 14.0})
        elif t in ("td", "th") and self._cur_tag == "tr" and self._cur_text:
            self._cur_text.append("  |  ")
        elif t in self.BLOCK_TAGS:
            self._flush()
            self._cur_tag = t
            self._cur_text = []
            self._cur_links = []
        elif t == "br" and self._cur_tag:
            self._cur_text.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_stack:
            if t == self._skip_stack[-1]:
                self._skip_stack.pop()
            elif self._skip_stack[-1] not in self.RAW_SKIP_TAGS and t in self._skip_stack:
                while self._skip_stack and self._skip_stack[-1] != t:
                    self._skip_stack.pop()
                if self._skip_stack:
                    self._skip_stack.pop()
            return
        if t == "title":
            self._in_title = False
            return
        if t == "a" and self._active_href:
            label = re.sub(r"\s+", " ", "".join(self._active_link_text)).strip()
            if label:
                entry = {"text": label[:120], "href": self._active_href}
                self.all_links.append(entry)
                m = classify_media_url(self._active_href, label)
                if m:
                    self._add_media(m)
                if self._cur_tag:
                    self._cur_links.append(entry)
                else:
                    self.blocks.append({
                        "tag": "link",
                        "text": label[:160],
                        "links": [entry],
                        "height": 28.0,
                        "margin": 6.0,
                    })
            self._active_href = None
            self._active_link_text = []
        elif t in self.BLOCK_TAGS and self._cur_tag == t:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        if self._in_title:
            self.title += data
            return
        if self._active_href is not None:
            self._active_link_text.append(data)
        if self._cur_tag:
            self._cur_text.append(data)


def _apply_pdf_shield_to_doc(
    doc: Dict[str, Any],
    raw_bytes: bytes,
    final_url: str,
    arena: Optional[XVMPageArena] = None,
) -> Dict[str, Any]:
    """Audit raw PDF bytes via XENO-PDF-SHIELD and optionally cache Type-4 preview."""
    try:
        import xeno_pdf_shield
        audit = xeno_pdf_shield.audit_pdf_bytes(raw_bytes)
        has_type4 = bool(audit.type4_streams)
        doc["pdf_audit"] = {
            "safe": audit.safe,
            "blocked_tokens": list(audit.blocked_names),
            "image_count": audit.image_count,
            "has_type4": has_type4,
            "sha256": audit.sha256,
        }
        if not audit.safe:
            doc["blocked_count"] = int(doc.get("blocked_count", 0)) + len(audit.blocked_names)
            warn = {
                "tag": "div",
                "text": (
                    "[XENO-PDF-SHIELD] Blocked active PDF content: "
                    + ", ".join(audit.blocked_names)
                ),
                "links": [],
                "height": 48.0,
                "margin": 8.0,
            }
            doc.setdefault("blocks", []).insert(0, warn)
        elif has_type4 and arena is not None:
            rendered = xeno_pdf_shield.render_type4_ppm_and_cache(
                raw_bytes, arena, f"pdf-type4://{final_url}", width=16, height=16
            )
            doc["pdf_audit"]["pdf_type4_rendered"] = bool(rendered.get("ppm_bytes"))
    except Exception as exc:
        doc["pdf_audit"] = {"safe": False, "error": str(exc), "blocked_tokens": [], "image_count": 0, "has_type4": False}
    return doc


def _parse_pdf_with_shield(
    raw_bytes: bytes,
    final_url: str,
    arena: Optional[XVMPageArena] = None,
) -> Dict[str, Any]:
    """Run XENO-PDF-SHIELD BEFORE invoking pypdf; fail-closed if audit fails or flags active content."""
    title = os.path.basename(urllib.parse.urlparse(final_url).path) or "PDF Document"
    try:
        import xeno_pdf_shield
        audit = xeno_pdf_shield.audit_pdf_bytes(raw_bytes)
    except Exception as exc:
        return {
            "url": final_url,
            "title": title,
            "blocks": [{
                "tag": "div",
                "text": f"[XENO-PDF-SHIELD] PDF audit failed (blocked fail-closed): {exc}",
                "links": [],
                "height": 48.0,
                "margin": 8.0,
            }],
            "media": [],
            "link_count": 0,
            "top_links": [],
            "blocked_count": 1,
            "bloat_stripped_pct": 0.0,
            "raw_html_bytes": len(raw_bytes),
            "pdf_audit": {"safe": False, "error": str(exc), "blocked_tokens": [], "image_count": 0, "has_type4": False},
        }
    has_type4 = bool(audit.type4_streams)
    pdf_audit: Dict[str, Any] = {
        "safe": audit.safe,
        "blocked_tokens": list(audit.blocked_names),
        "image_count": audit.image_count,
        "has_type4": has_type4,
        "sha256": audit.sha256,
    }
    if not audit.safe:
        return {
            "url": final_url,
            "title": title,
            "blocks": [{
                "tag": "div",
                "text": (
                    "[XENO-PDF-SHIELD] Blocked active PDF content: "
                    + ", ".join(audit.blocked_names)
                ),
                "links": [],
                "height": 48.0,
                "margin": 8.0,
            }],
            "media": [],
            "link_count": 0,
            "top_links": [],
            "blocked_count": len(audit.blocked_names),
            "bloat_stripped_pct": 0.0,
            "raw_html_bytes": len(raw_bytes),
            "pdf_audit": pdf_audit,
        }
    doc = extract_pdf_text(raw_bytes, final_url)
    doc["pdf_audit"] = pdf_audit
    if has_type4 and arena is not None:
        try:
            rendered = xeno_pdf_shield.render_type4_ppm_and_cache(
                raw_bytes, arena, f"pdf-type4://{final_url}", width=16, height=16
            )
            doc["pdf_audit"]["pdf_type4_rendered"] = bool(rendered.get("ppm_bytes"))
        except Exception as exc:
            doc["pdf_audit"]["type4_error"] = str(exc)
    return doc


def parse_html_document(raw_html: str, url: str) -> Dict[str, Any]:
    clean_html, shield_blocked, shield_backend = strip_html_bloat(raw_html)
    parser = XenoHTMLParser(url)
    parser.feed(clean_html)
    parser._flush()
    blocks = parser.blocks[:2048]
    title = re.sub(r"\s+", " ", parser.title).strip() or url
    raw_len = max(1, len(raw_html.encode("utf-8", errors="ignore")))
    clean_len = sum(len(b.get("text", "").encode("utf-8", errors="ignore")) for b in blocks)
    bloat_pct = round(max(0.0, min(99.5, 100.0 * (1.0 - clean_len / raw_len))), 1)
    return {
        "url": url,
        "title": title[:160],
        "blocks": blocks,
        "media": parser.media[:64],
        "link_count": len(parser.all_links),
        "top_links": [lnk["href"] for lnk in parser.all_links[:6]],
        "blocked_count": shield_blocked + parser.blocked_count,
        "shield_backend": shield_backend,
        "bloat_stripped_pct": bloat_pct,
        "raw_html_bytes": raw_len,
    }


def normalize_input_url(raw: str) -> str:
    s = raw.strip()
    if not s:
        return "https://github.com/bahira/xeno"
    # Power-user !bang shortcuts
    low = s.lower()
    if low.startswith("!g "):
        return "https://www.google.com/search?q=" + urllib.parse.quote_plus(s[3:].strip())
    if low.startswith("!gh "):
        return "https://github.com/search?q=" + urllib.parse.quote_plus(s[4:].strip())
    if low.startswith("!w "):
        return "https://en.wikipedia.org/wiki/Special:Search?search=" + urllib.parse.quote_plus(s[3:].strip())
    if low.startswith("!yt "):
        return "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus("site:youtube.com " + s[4:].strip())
    if low.startswith("!hn "):
        return "https://hn.algolia.com/?q=" + urllib.parse.quote_plus(s[4:].strip())
    if low.startswith("!ddg "):
        return "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(s[5:].strip())
    if re.match(r"^https?://", s, re.IGNORECASE):
        return s
    if " " not in s and ("." in s or s.startswith("localhost") or s.startswith("127.0.0.1")):
        scheme = "http://" if (s.startswith("localhost") or s.startswith("127.0.0.1")) else "https://"
        return scheme + s
    return "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(s)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection connecting directly to a pre-validated IP literal while preserving Host header."""

    def __init__(self, host: str, port: int, *, pinned_ip: str, timeout: float = 10.0) -> None:
        super().__init__(host, port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._pinned_ip, self.port),
            self.timeout,
            getattr(self, "source_address", None),
        )
        if getattr(self, "_tunnel_host", None):
            getattr(self, "_tunnel")()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection pinned to a pre-validated IP literal with SNI/cert verification on original host."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        pinned_ip: str,
        timeout: float = 10.0,
        context: Optional[ssl.SSLContext] = None,
    ) -> None:
        ctx = context if context is not None else ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=ctx)
        self._pinned_ip = pinned_ip
        self._tls_hostname = host
        self._tls_ctx = ctx

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._pinned_ip, self.port),
            self.timeout,
            getattr(self, "source_address", None),
        )
        tunnel_host = getattr(self, "_tunnel_host", None)
        if tunnel_host:
            server_hostname = str(tunnel_host)
            getattr(self, "_tunnel")()
        else:
            server_hostname = self._tls_hostname
        self.sock = self._tls_ctx.wrap_socket(self.sock, server_hostname=server_hostname)


class KeepAliveHTTPPool:
    """Thread-safe per-origin HTTP/1.1 Keep-Alive + TLS socket reuse pool (zero external deps)."""

    def __init__(self, max_per_origin: int = 4, max_origins: int = 32, idle_ttl: float = 60.0) -> None:
        self._max = max_per_origin
        self._max_origins = max_origins
        self._idle_ttl = idle_ttl
        self._lock = threading.Lock()
        self._pools: Dict[Tuple[str, str, int, str], List[Tuple[http.client.HTTPConnection, float]]] = {}
        self._ssl_ctx = ssl.create_default_context()
        self.reused_count = 0
        self.created_count = 0

    def _evict_stale_locked(self, now: float) -> None:
        to_close: List[http.client.HTTPConnection] = []
        empty_keys: List[Tuple[str, str, int, str]] = []
        for key, lst in self._pools.items():
            fresh = []
            for conn, ts in lst:
                if now - ts <= self._idle_ttl:
                    fresh.append((conn, ts))
                else:
                    to_close.append(conn)
            if fresh:
                self._pools[key] = fresh
            else:
                empty_keys.append(key)
        for key in empty_keys:
            self._pools.pop(key, None)
        for conn in to_close:
            try:
                conn.close()
            except Exception:
                pass

    def _borrow(self, scheme: str, host: str, port: int, timeout: float, resolved_ip: Optional[str] = None) -> http.client.HTTPConnection:
        pin_ip = resolved_ip or host
        key = (scheme, host, port, pin_ip)
        now = time.monotonic()
        with self._lock:
            self._evict_stale_locked(now)
            lst = self._pools.get(key)
            if lst:
                self.reused_count += 1
                conn, _ts = lst.pop()
                if not lst:
                    self._pools.pop(key, None)
                conn.timeout = timeout
                return conn
            self.created_count += 1
        if scheme == "https":
            return _PinnedHTTPSConnection(host, port, pinned_ip=pin_ip, timeout=timeout, context=self._ssl_ctx)
        return _PinnedHTTPConnection(host, port, pinned_ip=pin_ip, timeout=timeout)

    def _release(self, scheme: str, host: str, port: int, conn: http.client.HTTPConnection, resolved_ip: Optional[str] = None) -> None:
        pin_ip = resolved_ip or host
        key = (scheme, host, port, pin_ip)
        now = time.monotonic()
        evicted: List[http.client.HTTPConnection] = []
        with self._lock:
            self._evict_stale_locked(now)
            if key not in self._pools and len(self._pools) >= self._max_origins:
                oldest_key = min(self._pools.keys(), key=lambda k: self._pools[k][0][1])
                for old_conn, _ in self._pools.pop(oldest_key, []):
                    evicted.append(old_conn)
            lst = self._pools.setdefault(key, [])
            if len(lst) < self._max:
                lst.append((conn, now))
                conn = None  # type: ignore[assignment]
        for old_conn in evicted:
            try:
                old_conn.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def close_all(self) -> None:
        with self._lock:
            conns = [c for lst in self._pools.values() for c, _ in lst]
            self._pools.clear()
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass

    def get(
        self,
        url: str,
        headers: Dict[str, str],
        timeout: float = 10.0,
        max_redirects: int = 5,
        *,
        allow_loopback: bool = False,
        blocked_ports: Set[int] | Tuple[int, ...] = (),
    ) -> Tuple[str, Dict[str, str], bytes]:
        cur = url
        cur_allow_loopback = allow_loopback
        for _hop in range(max_redirects + 1):
            scheme, host, port, target, is_lb, resolved_ip = _resolve_and_validate_url(
                cur, allow_loopback=cur_allow_loopback, blocked_ports=blocked_ports
            )
            # Leaving loopback on ANY hop permanently revokes loopback access.
            if not is_lb:
                cur_allow_loopback = False
            last_exc: Optional[Exception] = None
            for attempt in range(2):
                conn = self._borrow(scheme, host, port, timeout, resolved_ip=resolved_ip)
                try:
                    conn.request("GET", target, headers=headers)
                    resp = conn.getresponse()
                    status = resp.status
                    hdrs: Dict[str, str] = {}
                    csp_vals: List[str] = []
                    conn_vals: List[str] = []
                    for k, v in resp.getheaders():
                        kl = k.lower()
                        if kl == "content-security-policy":
                            csp_vals.append(v)
                        elif kl == "connection":
                            conn_vals.append(v)
                        else:
                            hdrs[kl] = v
                    if csp_vals:
                        hdrs["content-security-policy"] = ", ".join(csp_vals)
                    if conn_vals:
                        hdrs["connection"] = ", ".join(conn_vals)
                    body = resp.read(MAX_HTTP_BODY_BYTES + 1)
                    truncated = len(body) > MAX_HTTP_BODY_BYTES
                    if truncated:
                        body = body[:MAX_HTTP_BODY_BYTES]
                    conn_tokens = {
                        tok.strip().lower()
                        for tok in hdrs.get("connection", "").split(",")
                        if tok.strip()
                    }
                    can_reuse = (
                        not truncated
                        and not resp.will_close
                        and "close" not in conn_tokens
                        and resp.isclosed()
                    )
                    if can_reuse:
                        self._release(scheme, host, port, conn, resolved_ip=resolved_ip)
                    else:
                        conn.close()
                    if status in (301, 302, 303, 307, 308) and "location" in hdrs:
                        nxt = urllib.parse.urljoin(cur, hdrs["location"])
                        if not is_safe_http_url(nxt):
                            raise ValueError(f"Blocked redirect to unsafe URL: {nxt!r}")
                        cur = nxt
                        break
                    if status >= 400:
                        raise urllib.error.HTTPError(cur, status, resp.reason, hdrs, None)  # type: ignore[arg-type]
                    return cur, hdrs, body
                except (http.client.RemoteDisconnected, http.client.CannotSendRequest, ConnectionResetError, BrokenPipeError) as exc:
                    last_exc = exc
                    try:
                        conn.close()
                    except Exception:
                        pass
                    if attempt == 0:
                        continue
                    raise
                except Exception:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    raise
            else:
                if last_exc:
                    raise last_exc
        raise RuntimeError("Too many HTTP redirects")


_HTTP_POOL = KeepAliveHTTPPool()


def fetch_and_parse(
    url: str,
    timeout: float = 10.0,
    *,
    allow_loopback: bool = False,
    blocked_ports: Set[int] | Tuple[int, ...] = (),
    arena: Optional[XVMPageArena] = None,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    # Direct media shortcut (YouTube/Vimeo/MP4/MP3) -> ZERO heavy JS page download!
    direct_media = classify_media_url(url)
    if direct_media and direct_media["kind"] in ("youtube", "vimeo", "video", "audio"):
        title = direct_media["title"]
        if direct_media["kind"] == "youtube":
            # Fast lightweight oEmbed title lookup (optional, 2s timeout)
            try:
                oembed = f"https://www.youtube.com/oembed?url={urllib.parse.quote(url, safe='')}&format=json"
                _, _, o_bytes = _HTTP_POOL.get(oembed, headers={"User-Agent": USER_AGENT}, timeout=2.0)
                meta = json.loads(o_bytes.decode("utf-8", errors="replace"))
                title = meta.get("title") or title
                direct_media["title"] = title
                direct_media["author"] = meta.get("author_name", "")
            except Exception:
                pass
        return {
            "url": url,
            "title": title,
            "blocks": [{
                "tag": "media",
                "media": direct_media,
                "text": title,
                "links": [],
                "height": 420.0 if direct_media["kind"] != "audio" else 84.0,
                "margin": 16.0,
            }],
            "media": [direct_media],
            "link_count": 0,
            "top_links": [],
            "blocked_count": 12,  # bypassed full heavy JS bundle
            "bloat_stripped_pct": 98.5,
            "raw_html_bytes": 1024,
            "fetch_ms": round((time.perf_counter() - t0) * 1e3, 1),
            "content_type": "xeno/direct-media",
        }

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Connection": "keep-alive",
    }
    final_url, hdrs, raw_bytes = _HTTP_POOL.get(
        url,
        headers=headers,
        timeout=timeout,
        allow_loopback=allow_loopback,
        blocked_ports=blocked_ports,
    )
    ctype = hdrs.get("content-type", "text/html")
    cenc = hdrs.get("content-encoding", "").lower()
    xfo = hdrs.get("x-frame-options", "")
    csp = hdrs.get("content-security-policy", "")
    if "gzip" in cenc or "deflate" in cenc:
        raw_bytes = _bounded_decompress(raw_bytes, cenc, MAX_DECOMPRESSED_BODY_BYTES)
    charset = _safe_charset(ctype)
    text = raw_bytes.decode(charset, errors="replace")

    fetch_ms = round((time.perf_counter() - t0) * 1e3, 1)
    if "application/pdf" in ctype.lower() or final_url.lower().endswith(".pdf"):
        doc = _parse_pdf_with_shield(raw_bytes, final_url, arena=arena)
    elif "json" in ctype.lower() or "text/plain" in ctype.lower():
        formatted = text
        if "json" in ctype.lower():
            try:
                formatted = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
            except Exception:
                formatted = text
        doc = {
            "url": final_url,
            "title": final_url,
            "blocks": [{"tag": "pre", "text": formatted[:32000], "links": [], "height": 420.0, "margin": 12.0}],
            "media": [],
            "link_count": 0,
            "top_links": [],
            "blocked_count": 0,
            "bloat_stripped_pct": 0.0,
            "raw_html_bytes": len(raw_bytes),
        }
    else:
        doc = parse_html_document(text, final_url)
    doc["fetch_ms"] = fetch_ms
    doc["content_type"] = ctype
    doc["x_frame_options"] = xfo
    doc["csp"] = csp
    return doc


# ---------------------------------------------------------------------------
# Browser Engine State (XVM Arena + XL Culling + Speculative Prefetcher)
# ---------------------------------------------------------------------------
class XenoBrowserEngine:
    def __init__(
        self,
        xvm_budget_bytes: int = 2 * 1024 * 1024,
        vault_path: Optional[str] = None,
        profile: str = "default",
        allow_direct_loopback: bool = True,
    ) -> None:
        self.profile = sanitize_profile_name(profile)
        self.allow_direct_loopback = bool(allow_direct_loopback)
        self.blocked_ports: Set[int] = set()
        self.arena = XVMPageArena(
            budget_bytes=xvm_budget_bytes,
            vault_path=vault_path,
            max_backing_bytes=(32 * 1024 * 1024 if vault_path else None),
        )
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="xvm-prefetch")
        self._inflight: Set[str] = set()
        self._pf_lock = threading.Lock()
        self._closed = False
        self.prefetched_count = 0
        self.total_blocked = 0
        app_root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        if getattr(sys, "frozen", False):
            prof_base = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "XENO-Browser", "profiles", self.profile)
            logs_root = os.path.join(prof_base, "sessions")
            prefs_path = os.path.join(prof_base, "prefs.json")
            user_mods = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "XENO-Browser", "modules")
        else:
            logs_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "sessions", self.profile)
            prefs_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", f"prefs_{self.profile}.json")
            user_mods = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "modules")
        self.recorder = SessionRecorder(logs_root)
        self.prefs = PrefsStore(prefs_path)
        self.modules = ModuleManager([os.path.join(app_root, "modules")], user_dirs=[user_mods])
        self.downloads = DownloadManager()

    def prefetch_async(self, raw_url: str) -> bool:
        url = normalize_input_url(raw_url)
        if not is_safe_http_url(url) or is_blocked_url(url) or self.arena.contains(url):
            return False
        with self._pf_lock:
            if self._closed or url in self._inflight or len(self._inflight) >= MAX_PREFETCH_INFLIGHT:
                return False
            self._inflight.add(url)
            blocked_ports = set(self.blocked_ports)

        def _job() -> None:
            try:
                doc = fetch_and_parse(
                    url,
                    timeout=6.0,
                    allow_loopback=self.allow_direct_loopback,
                    blocked_ports=blocked_ports,
                    arena=self.arena,
                )
                self.arena.put(doc["url"], doc)
                if doc["url"] != url:
                    self.arena.put(url, doc)
                with self._pf_lock:
                    self.prefetched_count += 1
                    self.total_blocked += int(doc.get("blocked_count", 0))
            except Exception:
                pass
            finally:
                with self._pf_lock:
                    self._inflight.discard(url)

        try:
            self._pool.submit(_job)
            return True
        except RuntimeError:
            with self._pf_lock:
                self._inflight.discard(url)
            return False

    def navigate(
        self,
        raw_url: str,
        scroll_y: float = 0.0,
        view_h: float = 820.0,
        bypass_cache: bool = False,
        speculate: bool = True,
    ) -> Dict[str, Any]:
        url = self.modules.apply_url_hooks(normalize_input_url(raw_url))
        from_xvm = False
        doc = None if bypass_cache else self.arena.get(url)
        if doc is not None:
            from_xvm = True
            pack_meta = None
        else:
            try:
                with self._pf_lock:
                    blocked_ports = set(self.blocked_ports)
                doc = fetch_and_parse(
                    url,
                    allow_loopback=self.allow_direct_loopback,
                    blocked_ports=blocked_ports,
                    arena=self.arena,
                )
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 429, 503):
                    doc = {
                        "url": url,
                        "title": f"Human Verification / Protected Site (HTTP {exc.code})",
                        "blocks": [{
                            "tag": "p",
                            "text": f"This site returned HTTP {exc.code} (Cloudflare / anti-bot / JS verification). Open it directly in XENO's Native WebView2 Live Window to complete human verification with persistent cookies.",
                            "links": [],
                            "height": 64.0,
                            "margin": 12.0,
                        }],
                        "media": [],
                        "link_count": 0,
                        "top_links": [],
                        "blocked_count": 0,
                        "bloat_stripped_pct": 0.0,
                        "raw_html_bytes": 0,
                        "fetch_ms": 0.0,
                        "content_type": "text/html",
                        "human_verification_required": True,
                    }
                else:
                    raise
            doc = self.modules.apply_document_hooks(doc)
            if not doc.get("human_verification_required"):
                pack_meta = self.arena.put(doc["url"], doc)
                if doc["url"] != url:
                    self.arena.put(url, doc)
            else:
                pack_meta = None
            with self._pf_lock:
                self.total_blocked += int(doc.get("blocked_count", 0))

        # Speculatively warm the top 2 links in background into XVM!
        if speculate:
            for link in (doc.get("top_links") or [])[:2]:
                self.prefetch_async(link)

        blocks = doc.get("blocks", [])
        heights = [float(b.get("height", 24.0)) for b in blocks]
        margins = [float(b.get("margin", 10.0)) for b in blocks]
        t_xl0 = time.perf_counter()
        y_top, y_bot, vis, n_vis, xl_backend = xl_layout_and_cull_buffers(heights, margins, scroll_y, view_h)
        xl_us = round((time.perf_counter() - t_xl0) * 1e6, 1)

        enriched = [
            {**b, "idx": i, "y_top": round(y_top[i], 1), "y_bot": round(y_bot[i], 1), "visible": bool(vis[i])}
            for i, b in enumerate(blocks)
        ]
        n_total = len(blocks)
        culled_pct = round(100.0 * (1.0 - (n_vis / max(1, n_total))), 1) if n_total else 0.0
        xvm_stats = self.arena.stats()
        with self._pf_lock:
            xvm_stats["prefetched_count"] = self.prefetched_count
            xvm_stats["total_blocked"] = self.total_blocked
        diag = classify_site_format(
            url=doc["url"],
            content_type=doc.get("content_type", "text/html"),
            raw_html_bytes=int(doc.get("raw_html_bytes", 0)),
            blocks_total=n_total,
            media_count=len(doc.get("media", [])),
            x_frame_options=doc.get("x_frame_options", ""),
            csp=doc.get("csp", ""),
        )
        if doc.get("human_verification_required") or self.prefs.is_always_live(doc["url"]):
            diag["requires_live_webview"] = True
            diag["auto_live"] = self.prefs.is_always_live(doc["url"])
        if doc.get("human_verification_required"):
            diag["format"] = "human_verification"
        self.recorder.record({
            "url": doc["url"],
            "title": doc.get("title", "")[:120],
            "status": "ok",
            "from_xvm": from_xvm,
            "fetch_ms": 0.0 if from_xvm else doc.get("fetch_ms", 0.0),
            "content_type": doc.get("content_type", ""),
            "raw_html_bytes": int(doc.get("raw_html_bytes", 0)),
            "bloat_stripped_pct": doc.get("bloat_stripped_pct", 0.0),
            "blocked_count": int(doc.get("blocked_count", 0)),
            "blocks_total": n_total,
            "blocks_visible": n_vis,
            "xl_culled_pct": culled_pct,
            "xl_us": xl_us,
            "media_count": len(doc.get("media", [])),
            "format": diag["format"],
            "domain": diag["domain"],
            "iframe_blocked": diag["iframe_blocked"],
            "requires_live_webview": diag["requires_live_webview"],
            "anomalies": diag["anomalies"],
        })

        return {
            "url": doc["url"],
            "title": doc["title"],
            "from_xvm": from_xvm,
            "fetch_ms": 0.0 if from_xvm else doc.get("fetch_ms", 0.0),
            "raw_html_bytes": doc.get("raw_html_bytes", 0),
            "blocked_count": doc.get("blocked_count", 0),
            "bloat_stripped_pct": doc.get("bloat_stripped_pct", 0.0),
            "link_count": doc.get("link_count", 0),
            "media": doc.get("media", []),
            "pack_meta": pack_meta,
            "reading_stats": doc.get("reading_stats", ""),
            "diagnostics": diag,
            "xl": {
                "backend": xl_backend,
                "us": xl_us,
                "total_blocks": n_total,
                "visible_blocks": n_vis,
                "culled_pct": culled_pct,
                "scroll_y": scroll_y,
                "view_h": view_h,
            },
            "blocks": enriched,
            "xvm": xvm_stats,
        }

    def close(self) -> None:
        with self._pf_lock:
            self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=True)
        _HTTP_POOL.close_all()
        self.arena.close()


# ---------------------------------------------------------------------------
# Obsidian & Brass v2.0 Next-Level Browser UI (Spritesheet + Theater + Ctrl+K)
# ---------------------------------------------------------------------------
BROWSER_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>XENO-Browser __XENO_VERSION__ // Hyper-Accelerator &amp; Media Theater</title>
<meta name="xeno-api-token" content="__XENO_API_TOKEN_META__">
<style>
  :root {
    --bg: #06070a;
    --panel: #0c0e13;
    --panel2: #12151e;
    --text: #f3efe6;
    --muted: #8b93a7;
    --brass: #e0b05c;
    --brass-hi: #f2c97d;
    --cyan: #38bdf8;
    --emerald: #10b981;
    --rose: #f43f5e;
    --border: rgba(224, 176, 92, 0.22);
  }
  * {
    box-sizing: border-box;
    scrollbar-width: thin;
    scrollbar-color: #c89848 #07090e;
  }
  ::-webkit-scrollbar {
    width: 7px;
    height: 5px;
  }
  ::-webkit-scrollbar-track {
    background: #07090e;
    border-left: 1px solid rgba(224, 176, 92, 0.12);
  }
  ::-webkit-scrollbar-thumb {
    background: linear-gradient(180deg, #9c722c, #e0b05c);
    border-radius: 999px;
    border: 1px solid rgba(6, 7, 10, 0.7);
  }
  ::-webkit-scrollbar-thumb:hover {
    background: linear-gradient(180deg, #38bdf8, #e0b05c);
    box-shadow: 0 0 8px rgba(56, 189, 248, 0.55);
  }
  ::-webkit-scrollbar-corner {
    background: #07090e;
  }
  html { color-scheme: dark; background: #06070a; }
  body {
    margin: 0;
    background-color: var(--bg);
    background-image:
      linear-gradient(rgba(224,176,92,0.03) 1px, transparent 1px),
      linear-gradient(90deg, rgba(224,176,92,0.03) 1px, transparent 1px);
    background-size: 32px 32px;
    color: var(--text);
    font-family: "JetBrains Mono", monospace;
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .x-sprite {
    display: inline-block;
    width: var(--sz, 20px);
    height: var(--sz, 20px);
    background-image: url("/assets/xeno_icons_sheet.png");
    background-size: 400% 200%;
    background-repeat: no-repeat;
    vertical-align: middle;
    flex-shrink: 0;
  }
  .i-reactor  { background-position: 0% 0%; }
  .i-xvm      { background-position: 33.333% 0%; }
  .i-vault    { background-position: 66.666% 0%; }
  .i-radar    { background-position: 100% 0%; }
  .i-ci       { background-position: 0% 100%; }
  .i-oriental { background-position: 33.333% 100%; }
  .i-pulse    { background-position: 66.666% 100%; }
  .i-prism    { background-position: 100% 100%; }

  .chrome {
    background: linear-gradient(180deg, #11141c, #0a0c10);
    border-bottom: 1px solid var(--border);
    padding: 8px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .tabs-row { display: flex; align-items: center; gap: 6px; overflow-x: auto; }
  .brand-chip {
    display: inline-flex; align-items: center; gap: 7px;
    font-family: "Syne", sans-serif; font-weight: 800; font-size: 13px;
    color: var(--brass-hi); letter-spacing: 0.05em;
    padding: 4px 10px; border: 1px solid rgba(224,176,92,0.55);
    border-radius: 6px; background: #16130d; margin-right: 4px; white-space: nowrap;
  }
  .tab {
    display: inline-flex; align-items: center; gap: 8px;
    padding: 5px 10px; border-radius: 6px; background: #0d1016;
    border: 1px solid rgba(255,255,255,0.08); color: var(--muted);
    font-size: 11px; cursor: pointer; max-width: 210px; white-space: nowrap;
  }
  .tab.active { background: #171b26; border-color: var(--brass); color: var(--text); }
  .tab-title { overflow: hidden; text-overflow: ellipsis; }
  .tab-x { color: var(--muted); font-weight: 700; padding: 0 3px; }
  .tab-x:hover { color: var(--rose); }
  .nav-row { display: flex; align-items: center; gap: 6px; }
  .nbtn {
    display: inline-flex; align-items: center; gap: 5px;
    border: 1px solid rgba(255,255,255,0.12); border-bottom: 2px solid #000;
    background: linear-gradient(180deg, #1a1e28, #11141c); color: var(--text);
    font-family: inherit; font-size: 11px; font-weight: 600;
    padding: 6px 10px; border-radius: 6px; cursor: pointer; white-space: nowrap;
  }
  .nbtn:hover { border-color: var(--brass); color: var(--brass-hi); }
  .nbtn.active { border-color: var(--cyan); color: var(--cyan); box-shadow: 0 0 10px rgba(56,189,248,0.18); }
  .url-input {
    flex: 1; background: #06070a; border: 1px solid rgba(224,176,92,0.34);
    border-radius: 6px; padding: 7px 12px; color: var(--text);
    font-family: inherit; font-size: 12px; outline: none;
  }
  .url-input:focus { border-color: var(--cyan); box-shadow: 0 0 0 2px rgba(56,189,248,0.18); }
  .bookmarks-row {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; flex-wrap: wrap; font-size: 11px;
  }
  .bm-list { display: flex; gap: 6px; flex-wrap: wrap; }
  .bm {
    padding: 3px 8px; border-radius: 4px; background: rgba(224,176,92,0.08);
    border: 1px solid rgba(224,176,92,0.24); color: var(--brass-hi);
    cursor: pointer; font-size: 10px;
  }
  .bm:hover { background: rgba(224,176,92,0.2); }
  .tel-strip { display: flex; gap: 7px; flex-wrap: wrap; font-size: 10px; }
  .tel-pill {
    padding: 2px 7px; border-radius: 4px; background: #090b10;
    border: 1px solid rgba(56,189,248,0.28); color: var(--cyan);
  }
  .tel-pill.brass { border-color: rgba(224,176,92,0.4); color: var(--brass-hi); }
  .tel-pill.green { border-color: rgba(16,185,129,0.42); color: #34d399; }
  .tel-pill.rose  { border-color: rgba(244,63,94,0.42); color: #fda4af; }
  .tts-bar {
    display: none; align-items: center; gap: 8px; flex-wrap: wrap;
    background: #090b10; border: 1px solid rgba(224,176,92,0.34);
    border-radius: 6px; padding: 5px 10px; font-size: 11px;
  }
  .tts-bar.open { display: flex; }
  .tts-progress { color: var(--cyan); font-size: 11px; margin-left: auto; }

  .viewport-wrap { flex: 1; display: flex; overflow: hidden; min-height: 0; }
  .viewport { flex: 1; overflow-y: auto; padding: 22px 18px 72px; min-width: 0; }
  .split-pane {
    display: none; width: 46%; border-left: 1px solid var(--border);
    background: #07090e; flex-direction: column;
  }
  .split-pane.open { display: flex; }
  .split-head {
    display: flex; align-items: center; gap: 6px; padding: 6px 10px;
    background: #0c0f16; border-bottom: 1px solid var(--border);
  }
  .split-frame { flex: 1; width: 100%; border: none; background: #06070a; color-scheme: dark; }
  .find-bar {
    display: none; align-items: center; gap: 8px; padding: 6px 14px;
    background: #0b0e15; border-bottom: 1px solid rgba(56,189,248,0.35);
    font-size: 11px;
  }
  .find-bar.open { display: flex; }
  .find-bar input {
    background: #06070a; border: 1px solid var(--cyan); border-radius: 5px;
    padding: 4px 9px; color: var(--text); font-family: inherit; font-size: 11px; width: 240px; outline: none;
  }
  .bm-x { margin-left: 5px; color: var(--muted); font-weight: 700; }
  .bm-x:hover { color: var(--rose); }
  .page-sheet {
    max-width: 980px; margin: 0 auto;
    font-size: var(--reader-zoom, 100%);
    background: linear-gradient(180deg, #0e1118, #0a0c10);
    border: 1px solid var(--border); border-radius: 10px;
    padding: 26px 32px; box-shadow: 0 18px 50px rgba(0,0,0,0.55);
  }
  .page-h1 { font-family: "Syne", sans-serif; font-size: 26px; color: var(--brass-hi); margin: 0 0 14px; }
  .page-h2 { font-family: "Syne", sans-serif; font-size: 19px; color: var(--text); margin: 22px 0 10px; border-bottom: 1px solid rgba(224,176,92,0.18); padding-bottom: 5px; }
  .page-h3, .page-h4 { font-family: "Syne", sans-serif; font-size: 15px; color: var(--cyan); margin: 16px 0 6px; }
  .page-p { font-size: 13px; line-height: 1.72; color: #ddd7cb; margin: 0 0 12px; }
  .page-li { font-size: 13px; line-height: 1.65; color: #ddd7cb; margin: 0 0 6px 18px; list-style: square; }
  .page-pre {
    background: #050609; border: 1px solid rgba(56,189,248,0.25);
    border-radius: 6px; padding: 12px 14px; overflow-x: auto;
    font-size: 12px; color: #93c5fd; margin: 12px 0; white-space: pre-wrap;
  }
  .page-quote {
    border-left: 3px solid var(--brass); padding: 8px 14px;
    margin: 12px 0; color: #cbd5e1; background: rgba(224,176,92,0.06);
    overflow-wrap: anywhere; word-break: break-word;
  }
  .page-quote code { overflow-wrap: anywhere; word-break: break-all; color: var(--cyan); }
  .page-links-bar { display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0 10px; }
  .xlink {
    color: var(--cyan); text-decoration: none;
    border-bottom: 1px dashed rgba(56,189,248,0.45);
    cursor: pointer; font-size: 12px;
  }
  .xlink:hover { color: var(--brass-hi); border-bottom-color: var(--brass-hi); }
  .page-img {
    max-width: 100%; max-height: 360px; border-radius: 6px;
    border: 1px solid var(--border); margin: 10px 0; cursor: zoom-in;
  }

  /* === MEDIA THEATER PLAYER === */
  .theater-box {
    background: #050609; border: 1px solid rgba(224,176,92,0.42);
    border-radius: 10px; padding: 12px; margin: 14px 0;
  }
  .theater-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; margin-bottom: 10px; flex-wrap: wrap;
  }
  .theater-title { font-family: "Syne", sans-serif; font-size: 14px; color: var(--brass-hi); }
  .speed-bar { display: flex; gap: 4px; }
  .spd-btn {
    padding: 3px 7px; font-size: 10px; border-radius: 4px;
    border: 1px solid rgba(255,255,255,0.14); background: #11141c;
    color: var(--muted); cursor: pointer; font-family: inherit;
  }
  .spd-btn.on, .spd-btn:hover { border-color: var(--cyan); color: var(--cyan); }
  .theater-frame {
    width: 100%; aspect-ratio: 16 / 9; border: none; border-radius: 6px; background: #000;
  }
  .theater-video {
    width: 100%; max-height: 520px; border-radius: 6px; background: #000;
  }
  .media-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
    gap: 12px; margin-top: 14px;
  }
  .media-card {
    background: #07090e; border: 1px solid var(--border);
    border-radius: 8px; padding: 10px; display: flex; flex-direction: column; gap: 8px;
  }
  .media-card img {
    width: 100%; height: 150px; object-fit: cover; border-radius: 5px; cursor: zoom-in;
  }

  /* === LIGHTBOX & CTRL+K COMMAND PALETTE === */
  .overlay {
    position: fixed; inset: 0; background: rgba(4,5,8,0.86);
    display: none; place-items: center; z-index: 999; padding: 20px;
  }
  .overlay.open { display: grid; }
  .lightbox-img { max-width: 92vw; max-height: 88vh; border-radius: 8px; border: 1px solid var(--brass); }
  .palette {
    width: min(620px, 94vw); background: #0d1017;
    border: 1px solid var(--brass); border-radius: 10px;
    padding: 14px; box-shadow: 0 24px 64px rgba(0,0,0,0.75);
  }
  .palette input {
    width: 100%; background: #06070a; border: 1px solid var(--cyan);
    border-radius: 6px; padding: 10px 12px; color: var(--text);
    font-family: inherit; font-size: 13px; outline: none; margin-bottom: 10px;
  }
  .pal-item {
    padding: 8px 10px; border-radius: 6px; cursor: pointer; font-size: 12px;
    display: flex; justify-content: space-between; color: var(--text);
  }
  .pal-item:hover { background: rgba(224,176,92,0.14); color: var(--brass-hi); }

  .inspector-table { width: 100%; border-collapse: collapse; font-size: 11px; }
  .inspector-table th, .inspector-table td {
    text-align: left; padding: 6px 8px; border-bottom: 1px solid rgba(255,255,255,0.07);
  }
  .inspector-table th { color: var(--brass-hi); }
  .vis-on { color: #34d399; font-weight: 700; }
  .vis-off { color: #64748b; }
</style>
</head>
<body>
  <header class="chrome">
    <div class="tabs-row" id="tabsRow">
      <span class="brand-chip"><span class="x-sprite i-reactor" style="--sz:20px;"></span> XENO-BROWSER __XENO_VERSION__</span>
      <button class="nbtn" id="newTabBtn" title="New Tab (Ctrl+T)">+ Tab</button>
      <button class="nbtn" id="palBtn" title="Command Palette (Ctrl+K)">⌘ Ctrl+K</button>
      <button class="nbtn" id="jingleBtn" title="Play 5s Tenor Choir XENO Jingle">♫ Jingle</button>
      <button class="nbtn" id="listenBtn" title="Reader-to-Audio Podcast Mode (Web Speech API)">🔊 Listen</button>
      <button class="nbtn" id="splitBtn" title="Toggle Split-View Dual Pane">◫ Split</button>
      <button class="nbtn" id="pinBtn" title="Pin / Archive page offline in XVM mmap">📌 Pin</button>
      <button class="nbtn" id="dlBtn" title="Download current URL / View Downloads">⬇</button>
      <button class="nbtn" id="zoomOutBtn" title="Reader Zoom Out (Ctrl+-)">A-</button>
      <button class="nbtn" id="zoomInBtn" title="Reader Zoom In (Ctrl++)">A+</button>
      <button class="nbtn" id="copyMdBtn" title="Copy Clean Markdown of this article">📋 MD</button>
    </div>
    <div class="nav-row">
      <button class="nbtn" id="backBtn" title="Back (Alt+Left)">◀</button>
      <button class="nbtn" id="fwdBtn" title="Forward (Alt+Right)">▶</button>
      <button class="nbtn" id="reloadBtn" title="Reload (bypass XVM)">↻</button>
      <input class="url-input" id="urlInput" placeholder="URL, YouTube link, Google Login, or !yt / !gh / !w / !hn search..." />
      <button class="nbtn" id="goBtn">GO</button>
      <button class="nbtn" id="starBtn" title="Bookmark / Unbookmark this page (★)">★</button>
      <button class="nbtn" id="autoLiveBtn" title="Toggle Always-Live Native mode for this domain">⚡ Live-Rule</button>
      <button class="nbtn active" id="modeReader"><span class="x-sprite i-pulse" style="--sz:15px;"></span> Reader</button>
      <button class="nbtn" id="modeLive" title="Full Interactive Web / Google Login (Native WebView2)">🌐 Live</button>
      <button class="nbtn" id="modeMedia"><span class="x-sprite i-prism" style="--sz:15px;"></span> Theater <span id="mediaCount">(0)</span></button>
      <button class="nbtn" id="modeXl"><span class="x-sprite i-ci" style="--sz:15px;"></span> XL</button>
      <button class="nbtn" id="modeXvm"><span class="x-sprite i-xvm" style="--sz:15px;"></span> XVM</button>
      <button class="nbtn" id="modeLogs" title="Session & Bug Telemetry Logs">📋 Logs</button>
      <button class="nbtn" id="modeMods" title="Modular Extensions & Plugins">🧩 Modules</button>
      <button class="nbtn" id="modeSync" title="Downloads, Offline Pins & E2E Encrypted Sync">🔐 Vault</button>
    </div>
    <div class="bookmarks-row">
      <div class="bm-list" id="bmList">
        <span class="bm" data-url="https://github.com/bahira/xeno">XENO Core</span>
        <span class="bm" data-url="https://github.com/bahira/xeno-browser">xeno-browser</span>
        <span class="bm" data-url="https://news.ycombinator.com">Hacker News</span>
        <span class="bm" data-url="https://en.wikipedia.org/wiki/Bfloat16_floating-point_format">Wiki BF16</span>
        <span class="bm" data-url="https://www.youtube.com/watch?v=aircAruvnKk">YT Theater Demo</span>
      </div>
      <div class="tel-strip">
        <span class="tel-pill brass" id="importBmBtn" style="cursor:pointer;" title="Import Chrome / Edge bookmarks">📥 Import</span>
        <span class="tel-pill" id="exportBmBtn" style="cursor:pointer;" title="Export bookmarks JSON">📤 Export</span>
        <span class="tel-pill green" id="telUpdate" style="display:none;cursor:pointer;">⬆ Update</span>
        <span class="tel-pill rose" id="telShield">SHIELD: 0 blocked</span>
        <span class="tel-pill brass" id="telXl">XL: idle</span>
        <span class="tel-pill" id="telXvm">XVM: 0 / 2048 KB</span>
        <span class="tel-pill green" id="telCache">SHA-256 EXACT</span>
      </div>
    </div>
    <div class="tts-bar" id="ttsBar">
      <span style="color:var(--brass-hi);font-weight:700;">🎙️ Podcast</span>
      <button class="nbtn" id="ttsPlayPauseBtn" title="Play / Pause">⏸ Pause</button>
      <button class="nbtn" id="ttsStopBtn" title="Stop">⏹ Stop</button>
      <div class="speed-bar" id="ttsSpeedBar">
        <button class="spd-btn" data-tts-spd="0.8">0.8x</button>
        <button class="spd-btn on" data-tts-spd="1">1.0x</button>
        <button class="spd-btn" data-tts-spd="1.25">1.25x</button>
        <button class="spd-btn" data-tts-spd="1.5">1.5x</button>
        <button class="spd-btn" data-tts-spd="2">2.0x</button>
      </div>
      <span class="tts-progress" id="ttsProgress">0 / 0 sentences</span>
    </div>
  </header>

  <div class="find-bar" id="findBar">
    <span style="color:var(--cyan);">🔍 Find:</span>
    <input id="findInput" placeholder="Search in page... (Enter / Esc)" />
    <span id="findCount" style="color:var(--muted);">0 matches</span>
    <button class="nbtn" id="findCloseBtn">✕</button>
  </div>

  <div class="viewport-wrap">
    <main class="viewport" id="viewport">
      <div class="page-sheet" id="pageSheet">
        <h1 class="page-h1">XENO-Browser __XENO_VERSION__ Ready</h1>
        <p class="page-p">Hyper-accelerated browsing with <b>3x Native C99 Kernels</b>, <b>XVM mmap Vault</b>, <b>Split-View</b>, <b>PDF Reader</b>, <b>Offline Pins</b>, <b>E2E Sync</b>, and <b>Auto-Live WebView2 GPU</b>.</p>
      </div>
    </main>
    <aside class="split-pane" id="splitPane">
      <div class="split-head">
        <span style="color:var(--brass-hi);font-size:11px;font-weight:700;">◫ SPLIT</span>
        <input class="url-input" id="splitUrlInput" value="https://www.youtube-nocookie.com/embed/aircAruvnKk" style="padding:4px 8px;font-size:11px;" />
        <button class="nbtn" id="splitGoBtn">GO</button>
        <button class="nbtn" id="splitCloseBtn">✕</button>
      </div>
      <iframe class="split-frame" id="splitFrame" src="about:blank" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"></iframe>
    </aside>
  </div>

  <div class="overlay" id="lightbox"><img class="lightbox-img" id="lightboxImg" src="" alt="preview" /></div>

  <div class="overlay" id="palOverlay">
    <div class="palette">
      <input id="palInput" placeholder="Jump to URL, XVM page, or !yt / !gh / !w / !hn search... (Enter)" />
      <div id="palList"></div>
    </div>
  </div>

<script>
(() => {
  const XENO_API_TOKEN = /*__XENO_API_TOKEN_JS__*/"";
  const _origFetch = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const opts = init ? Object.assign({}, init) : {};
    const isReq = typeof Request !== "undefined" && input instanceof Request;
    const method = String(opts.method || (isReq ? input.method : "GET")).toUpperCase();
    const urlStr = typeof input === "string" ? input : (input && input.url ? input.url : "");
    let isSameOriginApi = false;
    try {
      const parsed = new URL(urlStr, window.location.origin);
      isSameOriginApi = parsed.origin === window.location.origin && parsed.pathname.startsWith("/api/");
    } catch (_) {}
    if ((method === "GET" || method === "POST") && isSameOriginApi && XENO_API_TOKEN) {
      const hdrs = new Headers(opts.headers || (isReq ? input.headers : undefined));
      hdrs.set("X-Xeno-Token", XENO_API_TOKEN);
      opts.headers = hdrs;
    }
    return _origFetch(input, opts);
  };
  function safeUrl(raw, allowSameOrigin = true) {
    try {
      const u = new URL(String(raw || ""), window.location.href);
      if (u.protocol !== "http:" && u.protocol !== "https:") return "";
      if (!u.hostname) return "";
      if (!allowSameOrigin) {
        if (u.origin === window.location.origin) return "";
        const h = u.hostname.toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
        if (h === "localhost" || h === "127.0.0.1" || h === "::1" || h === "0.0.0.0" || h.startsWith("127.")) return "";
      }
      return u.href;
    } catch (_) {
      return "";
    }
  }
  let tabs = [{ id: 1, title: "XENO Core", url: "https://github.com/bahira/xeno", history: [], hIdx: -1, data: null }];
  let activeId = 1;
  let nextId = 2;
  let viewMode = "reader";
  const prefetched = new Set();

  const tabsRow = document.getElementById("tabsRow");
  const newTabBtn = document.getElementById("newTabBtn");
  const urlInput = document.getElementById("urlInput");
  const pageSheet = document.getElementById("pageSheet");
  const viewport = document.getElementById("viewport");
  const telShield = document.getElementById("telShield");
  const telXl = document.getElementById("telXl");
  const telXvm = document.getElementById("telXvm");
  const telCache = document.getElementById("telCache");
  const mediaCount = document.getElementById("mediaCount");
  const lightbox = document.getElementById("lightbox");
  const lightboxImg = document.getElementById("lightboxImg");
  const palOverlay = document.getElementById("palOverlay");
  const palInput = document.getElementById("palInput");
  const palList = document.getElementById("palList");
  const listenBtn = document.getElementById("listenBtn");
  const ttsBar = document.getElementById("ttsBar");
  const ttsPlayPauseBtn = document.getElementById("ttsPlayPauseBtn");
  const ttsStopBtn = document.getElementById("ttsStopBtn");
  const ttsProgress = document.getElementById("ttsProgress");
  let ttsSentences = [];
  let ttsIdx = 0;
  let ttsRate = 1.0;
  let ttsActive = false;
  let ttsPaused = false;
  let ttsGen = 0;

  function extractReaderSentences(d) {
    if (!d) return [];
    const out = [];
    const pushText = (txt) => {
      const clean = String(txt || "").replace(/\s+/g, " ").trim();
      if (!clean) return;
      const parts = clean.match(/[^.!?]+[.!?]*/g) || [clean];
      for (const p of parts) {
        const s = p.trim();
        if (s) out.push(s);
      }
    };
    if (d.title) pushText(d.title);
    for (const b of (d.blocks || [])) {
      if (!b || b.tag === "media" || b.tag === "img" || b.tag === "hr" || b.tag === "pre") continue;
      if (b.text) pushText(b.text);
    }
    return out;
  }

  function stopSpeech(hideBar = true) {
    ttsGen++;
    ttsActive = false;
    ttsPaused = false;
    ttsIdx = 0;
    ttsSentences = [];
    if (window.speechSynthesis) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }
    if (listenBtn) listenBtn.classList.remove("active");
    if (ttsPlayPauseBtn) ttsPlayPauseBtn.textContent = "▶ Play";
    if (hideBar && ttsBar) ttsBar.classList.remove("open");
    if (ttsProgress) ttsProgress.textContent = "0 / 0 sentences";
  }

  function speakNext(gen) {
    if (gen !== ttsGen || !ttsActive || !window.speechSynthesis) return;
    if (ttsIdx >= ttsSentences.length) {
      ttsActive = false;
      ttsPaused = false;
      listenBtn.classList.remove("active");
      ttsPlayPauseBtn.textContent = "▶ Play";
      ttsProgress.textContent = `Done (${ttsSentences.length} / ${ttsSentences.length})`;
      return;
    }
    ttsProgress.textContent = `Sentence ${ttsIdx + 1} / ${ttsSentences.length}`;
    const u = new SpeechSynthesisUtterance(ttsSentences[ttsIdx]);
    u.rate = ttsRate;
    u.onend = () => { if (gen !== ttsGen || !ttsActive) return; ttsIdx++; speakNext(gen); };
    u.onerror = () => { if (gen !== ttsGen || !ttsActive) return; ttsIdx++; speakNext(gen); };
    window.speechSynthesis.speak(u);
  }

  function startSpeech() {
    if (!window.speechSynthesis) {
      ttsBar.classList.add("open");
      ttsProgress.textContent = "Web Speech API unavailable";
      return;
    }
    const t = curTab();
    const d = t && t.data;
    ttsSentences = extractReaderSentences(d);
    if (!ttsSentences.length) {
      ttsBar.classList.add("open");
      ttsProgress.textContent = "No readable text";
      return;
    }
    ttsGen++;
    try { window.speechSynthesis.cancel(); } catch (_) {}
    ttsIdx = 0;
    ttsActive = true;
    ttsPaused = false;
    ttsBar.classList.add("open");
    listenBtn.classList.add("active");
    ttsPlayPauseBtn.textContent = "⏸ Pause";
    speakNext(ttsGen);
  }

  function toggleListen() {
    if (ttsActive || ttsBar.classList.contains("open")) stopSpeech(true);
    else startSpeech();
  }

  function togglePlayPause() {
    if (!window.speechSynthesis) return;
    if (!ttsActive) { startSpeech(); return; }
    if (ttsPaused) {
      ttsPaused = false;
      try { window.speechSynthesis.resume(); } catch (_) {}
      ttsPlayPauseBtn.textContent = "⏸ Pause";
    } else {
      ttsPaused = true;
      try { window.speechSynthesis.pause(); } catch (_) {}
      ttsPlayPauseBtn.textContent = "▶ Resume";
    }
  }

  function curTab() { return tabs.find((t) => t.id === activeId) || tabs[0]; }
  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function triggerHoverPrefetch(href) {
    if (!href || prefetched.has(href)) return;
    prefetched.add(href);
    fetch("/api/prefetch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: href }),
    }).catch(() => {});
  }

  const tabEls = new Map();
  let midDownTabId = null;

  function openUrlInTab(rawUrl, switchTo = false, adjacent = true) {
    if (!rawUrl) return;
    const nt = { id: nextId++, title: rawUrl, url: rawUrl, history: [], hIdx: -1, data: null };
    const aIdx = tabs.findIndex((x) => x.id === activeId);
    const pos = adjacent && aIdx >= 0 ? aIdx + 1 : tabs.length;
    tabs.splice(pos, 0, nt);
    if (switchTo) {
      stopSpeech(true);
      activeId = nt.id;
      renderTabs();
      navigate(rawUrl, true, false);
    } else {
      renderTabs();
      fetch("/api/navigate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: rawUrl, scroll_y: 0, view_h: viewport.clientHeight || 820, bypass_cache: false }),
      }).then((r) => r.json()).then((d) => {
        if (d && !d.error) {
          nt.url = d.url || rawUrl;
          nt.title = d.title || nt.url;
          nt.data = d;
          nt.history = [nt.url];
          nt.hIdx = 0;
          updateTabEl(nt);
          if (activeId === nt.id) renderPage();
        }
      }).catch(() => {});
    }
  }

  function closeTabById(tid) {
    if (tabs.length <= 1) return;
    const idx = tabs.findIndex((x) => x.id === tid);
    if (idx < 0) return;
    const wasActive = (tid === activeId);
    const closed = tabs.splice(idx, 1)[0];
    if (closed) closedTabs.push(closed);
    if (wasActive) {
      stopSpeech(true);
      const nextIdx = Math.max(0, Math.min(idx, tabs.length - 1));
      activeId = tabs[nextIdx].id;
      urlInput.value = tabs[nextIdx].url || "";
    }
    const el = tabEls.get(tid);
    if (el) { el.remove(); tabEls.delete(tid); }
    for (const item of tabs) updateTabEl(item);
    if (wasActive) {
      renderPage();
      syncPrefButtons();
    }
  }

  function updateTabEl(t) {
    const el = tabEls.get(t.id);
    if (!el) return;
    el.classList.toggle("active", t.id === activeId);
    const titleEl = el.querySelector(".tab-title");
    const wantTitle = t.title || t.url || "Tab";
    if (titleEl && titleEl.textContent !== wantTitle) titleEl.textContent = wantTitle;
    const xEl = el.querySelector(".tab-x");
    if (xEl) xEl.style.display = tabs.length > 1 ? "" : "none";
  }

  function renderTabs() {
    const alive = new Set(tabs.map((t) => t.id));
    for (const [id, el] of Array.from(tabEls.entries())) {
      if (!alive.has(id)) { el.remove(); tabEls.delete(id); }
    }
    for (const t of tabs) {
      let el = tabEls.get(t.id);
      if (!el) {
        el = document.createElement("div");
        el.className = "tab";
        el.dataset.tabId = String(t.id);
        el.innerHTML = `<span class="tab-title"></span><span class="tab-x" title="Close tab">×</span>`;
        el.addEventListener("mousedown", (e) => {
          if (e.button === 1) {
            e.preventDefault();
            midDownTabId = t.id;
          }
        });
        el.addEventListener("auxclick", (e) => {
          if (e.button === 1) {
            e.preventDefault();
            const ok = midDownTabId === t.id;
            midDownTabId = null;
            if (ok) closeTabById(t.id);
          }
        });
        el.addEventListener("click", (e) => {
          if (e.target.classList.contains("tab-x")) {
            e.stopPropagation();
            closeTabById(t.id);
            return;
          }
          if (activeId !== t.id) {
            stopSpeech(true);
            activeId = t.id;
            urlInput.value = t.url || "";
            for (const item of tabs) updateTabEl(item);
            renderPage();
            syncPrefButtons();
          }
        });
        tabEls.set(t.id, el);
        tabsRow.insertBefore(el, newTabBtn);
      } else {
        const expected = tabs[tabs.indexOf(t) + 1];
        const refNode = expected ? (tabEls.get(expected.id) || newTabBtn) : newTabBtn;
        if (el.nextSibling !== refNode) {
          tabsRow.insertBefore(el, refNode);
        }
      }
      updateTabEl(t);
    }
  }

  async function navigate(rawUrl, pushHist = true, bypass = false) {
    stopSpeech(true);
    const t = curTab();
    urlInput.value = rawUrl;
    pageSheet.innerHTML = `<h1 class="page-h1">Accelerating via XL + XVM...</h1><p class="page-p">${esc(rawUrl)}</p>`;
    try {
      const r = await fetch("/api/navigate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: rawUrl,
          scroll_y: viewport.scrollTop || 0,
          view_h: viewport.clientHeight || 820,
          bypass_cache: bypass,
        }),
      });
      const d = await r.json();
      if (!r.ok || d.error) {
        pageSheet.innerHTML = `<h1 class="page-h1">Navigation Error</h1><pre class="page-pre">${esc(d.error || r.statusText)}</pre>`;
        return;
      }
      t.url = d.url; t.title = d.title || d.url; t.data = d;
      if (pushHist) {
        t.history = t.history.slice(0, t.hIdx + 1);
        t.history.push(d.url);
        t.hIdx = t.history.length - 1;
      }
      urlInput.value = d.url;
      updateTelemetry(d);
      renderTabs();
      if (d.diagnostics && (d.diagnostics.auto_live || d.diagnostics.format === "human_verification")) {
        setMode("live");
        if (window.pywebview && window.pywebview.api && window.pywebview.api.open_live_window) {
          openNativeLive(d.url, d.title || d.url);
        }
      } else {
        renderPage();
      }
      syncPrefButtons();
      viewport.scrollTop = 0;
    } catch (err) {
      pageSheet.innerHTML = `<h1 class="page-h1">Fetch Failed</h1><pre class="page-pre">${esc(err)}</pre>`;
    }
  }

  function updateTelemetry(d) {
    if (!d) return;
    const xl = d.xl || {};
    const xvm = d.xvm || {};
    telShield.textContent = `SHIELD: ${d.blocked_count||0} blocked (${d.bloat_stripped_pct||0}% bloat cut)`;
    telXl.textContent = `XL(${xl.backend}): ${xl.visible_blocks}/${xl.total_blocks} vis (${xl.culled_pct}% culled · ${xl.us}µs)`;
    telXvm.textContent = `XVM: ${Math.round((xvm.resident_bytes||0)/1024)}/${Math.round((xvm.budget_bytes||0)/1024)} KB · PF:${xvm.prefetched_count||0}`;
    telCache.textContent = d.from_xvm ? "⚡ 0.0ms XVM HIT · SHA-256" : `NET ${d.fetch_ms}ms · STORED XVM`;
    mediaCount.textContent = `(${(d.media || []).length})`;
  }

  function renderMediaWidget(m, idx) {
    const safeSrcUrl = safeUrl(m.url, true);
    const safeEmbed = safeUrl(m.embed, false);
    if (m.kind === "youtube" || m.kind === "vimeo") {
      if (!safeEmbed) return "";
      return `<div class="theater-box">
        <div class="theater-head">
          <div class="theater-title">🎬 ${esc(m.title)}</div>
          ${safeSrcUrl ? `<a class="xlink" href="${esc(safeSrcUrl)}" target="_blank" rel="noopener">↗ Source</a>` : ""}
        </div>
        <iframe class="theater-frame" src="${esc(safeEmbed)}" referrerpolicy="no-referrer" sandbox="allow-scripts allow-same-origin allow-presentation allow-popups" allow="accelerometer; autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>
      </div>`;
    }
    if (m.kind === "video") {
      if (!safeSrcUrl) return "";
      const vidId = "xvid_" + idx;
      return `<div class="theater-box">
        <div class="theater-head">
          <div class="theater-title">🎬 ${esc(m.title)}</div>
          <div class="speed-bar">${[0.5,1,1.25,1.5,2,2.5].map((s)=>`<button class="spd-btn ${s===1?'on':''}" data-vid="${vidId}" data-spd="${s}">${s}x</button>`).join("")}</div>
        </div>
        <video id="${vidId}" class="theater-video" controls preload="metadata" src="${esc(safeSrcUrl)}"></video>
      </div>`;
    }
    if (m.kind === "audio") {
      if (!safeSrcUrl) return "";
      const aid = "xaud_" + idx;
      return `<div class="theater-box">
        <div class="theater-head">
          <div class="theater-title">🎧 ${esc(m.title)}</div>
          <div class="speed-bar">${[1,1.25,1.5,2].map((s)=>`<button class="spd-btn ${s===1?'on':''}" data-vid="${aid}" data-spd="${s}">${s}x</button>`).join("")}</div>
        </div>
        <audio id="${aid}" style="width:100%;" controls preload="metadata" src="${esc(safeSrcUrl)}"></audio>
      </div>`;
    }
    return "";
  }

  function bindInteractiveMediaAndLinks() {
    pageSheet.querySelectorAll("a.xlink[data-href]").forEach((a) => {
      const href = a.getAttribute("data-href");
      a.addEventListener("mouseenter", () => triggerHoverPrefetch(href));
      a.addEventListener("mousedown", (e) => { if (e.button === 1) e.preventDefault(); });
      a.addEventListener("auxclick", (e) => {
        if (e.button === 1) {
          e.preventDefault();
          openUrlInTab(href, false, true);
        }
      });
      a.addEventListener("click", (e) => {
        e.preventDefault();
        if (e.ctrlKey || e.metaKey) openUrlInTab(href, false, true);
        else navigate(href, true, false);
      });
    });
    pageSheet.querySelectorAll("img[data-zoom]").forEach((im) => {
      im.addEventListener("click", () => {
        const zu = safeUrl(im.getAttribute("data-zoom"), true);
        if (zu) {
          lightboxImg.src = zu;
          lightbox.classList.add("open");
        }
      });
    });
    pageSheet.querySelectorAll("button.spd-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const el = document.getElementById(btn.getAttribute("data-vid"));
        if (el) el.playbackRate = parseFloat(btn.getAttribute("data-spd"));
        btn.parentElement.querySelectorAll(".spd-btn").forEach((b) => b.classList.remove("on"));
        btn.classList.add("on");
      });
    });
  }

  function renderPage() {
    const t = curTab();
    const d = t && t.data;
    if (!d) return;
    updateTelemetry(d);

    if (viewMode === "media") {
      const list = d.media || [];
      const vids = list.filter((m) => m.kind !== "image");
      const imgs = list.filter((m) => m.kind === "image");
      let out = `<h1 class="page-h1">Zero-Bloat Media Theater</h1>`;
      out += `<p class="page-p">${vids.length} video/audio stream(s) · ${imgs.length} image(s) extracted cleanly (${d.blocked_count||0} trackers/scripts stripped).</p>`;
      vids.forEach((m, i) => { out += renderMediaWidget(m, i); });
      if (imgs.length) {
        out += `<h2 class="page-h2">Image Gallery (Click to Zoom)</h2><div class="media-grid">`;
        imgs.forEach((im) => {
          const iu = safeUrl(im.url, true);
          if (!iu) return;
          out += `<div class="media-card"><img src="${esc(iu)}" data-zoom="${esc(iu)}" alt="${esc(im.title)}" loading="lazy"><div style="font-size:10px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(im.title)}</div></div>`;
        });
        out += `</div>`;
      }
      if (!list.length) out += `<p class="page-p">No media streams detected on this page. Paste any YouTube, Vimeo, MP4, or MP3 URL in the address bar!</p>`;
      pageSheet.innerHTML = out;
      bindInteractiveMediaAndLinks();
      return;
    }

    if (viewMode === "xl") {
      const rows = (d.blocks || []).slice(0, 180).map((b) =>
        `<tr><td>#${b.idx}</td><td>${esc(b.tag)}</td><td>${b.y_top}..${b.y_bot}</td><td class="${b.visible ? 'vis-on' : 'vis-off'}">${b.visible ? 'VISIBLE' : 'CULLED'}</td><td>${esc((b.text||'').slice(0, 72))}</td></tr>`
      ).join("");
      pageSheet.innerHTML = `<h1 class="page-h1">XL AABB Viewport Layout Inspector</h1>
        <p class="page-p">Kernel: <b>${esc(d.xl.backend)}</b> · ${d.xl.visible_blocks}/${d.xl.total_blocks} blocks visible (${d.xl.culled_pct}% culled) in ${d.xl.us} µs.</p>
        <table class="inspector-table"><thead><tr><th>Idx</th><th>Tag</th><th>AABB Y</th><th>Status</th><th>Preview</th></tr></thead><tbody>${rows}</tbody></table>`;
      return;
    }

    if (viewMode === "xvm") {
      const xvm = d.xvm || {};
      const rows = (xvm.pages || []).map((p) =>
        `<tr><td><a class="xlink" data-href="${esc(p.url)}">${esc(p.url.slice(0, 58))}</a></td><td>${Math.round(p.raw_bytes/1024)} KB</td><td>${Math.round(p.compressed_bytes/1024)} KB (${p.ratio_pct}%)</td><td class="${p.resident ? 'vis-on' : 'vis-off'}">${p.resident ? 'RESIDENT' : 'COMPRESSED'}</td><td>${p.hits}</td><td>${esc(p.sha256)}</td></tr>`
      ).join("");
      pageSheet.innerHTML = `<h1 class="page-h1">XVM 2 MiB Sliding-Window Page Arena</h1>
        <p class="page-p">Resident: <b>${Math.round((xvm.resident_bytes||0)/1024)} KB</b> / ${Math.round((xvm.budget_bytes||0)/1024)} KB · Backing pages: <b>${xvm.backing_pages}</b> · Prefetched: <b>${xvm.prefetched_count||0}</b> · Total blocked: <b>${xvm.total_blocked||0}</b> · SHA-256 verifies: ${xvm.sha256_verifications}.</p>
        <table class="inspector-table"><thead><tr><th>URL</th><th>Raw</th><th>Compressed</th><th>State</th><th>Hits</th><th>SHA-256</th></tr></thead><tbody>${rows}</tbody></table>`;
      bindInteractiveMediaAndLinks();
      return;
    }

    if (viewMode === "live") {
      const diag = d.diagnostics || {};
      let out = `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
        <div><h1 class="page-h1" style="margin:0;">🌐 Live Interactive Web Mode</h1>
        <div style="font-size:11px;color:var(--muted);">Format: <b>${esc(diag.format || "html")}</b> · ${diag.iframe_blocked ? "Protected by X-Frame-Options/CSP" : "Embeddable"}</div></div>
        <button class="nbtn active" id="openNativeLiveBtn">🔐 Open Native Live Window (Google / Cookies / Full JS)</button>
      </div>`;
      if (diag.iframe_blocked || diag.requires_live_webview) {
        out += `<div class="page-quote"><b>Auth / SPA Notice:</b> <code>${esc(d.url)}</code> requires a full native Chromium/WebView2 session (cookies, OAuth2, passkeys, or blocked iframe headers). Click <b>Open Native Live Window</b> above to launch it with your persistent XENO-Browser profile (Google, GitHub, Gmail stay signed in!).</div>`;
      } else {
        const liveSrc = safeUrl(d.url, false);
        if (liveSrc) {
          out += `<iframe src="${esc(liveSrc)}" style="width:100%;height:74vh;border:1px solid var(--border);border-radius:8px;background:#06070a;color-scheme:dark;" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"></iframe>`;
        } else {
          out += `<div class="page-quote">Blocked unsafe or local XENO origin inside Live iframe.</div>`;
        }
      }
      pageSheet.innerHTML = out;
      const nb = document.getElementById("openNativeLiveBtn");
      if (nb) nb.onclick = () => openNativeLive(d.url, d.title || d.url);
      return;
    }

    if (viewMode === "logs") {
      pageSheet.innerHTML = `<h1 class="page-h1">📋 Session Telemetry &amp; Bug Recorder</h1><p class="page-p">Loading live session log...</p>`;
      fetch("/api/sessions").then((r) => r.json()).then((s) => {
        const rows = (s.recent || []).slice().reverse().map((e) => {
          const anoms = (e.anomalies || []).map((a) => a.code).join(", ") || "OK";
          return `<tr><td>${esc(e.ts.slice(11))}</td><td><b>${esc(e.format)}</b></td><td>${esc((e.url||"").slice(0,48))}</td><td>${e.fetch_ms}ms</td><td>${e.bloat_stripped_pct}%</td><td class="${anoms === 'OK' ? 'vis-on' : 'vis-off'}">${esc(anoms)}</td></tr>`;
        }).join("");
        pageSheet.innerHTML = `<h1 class="page-h1">📋 Session Telemetry &amp; Bug Recorder</h1>
          <p class="page-p">Session: <b>${esc(s.session_id)}</b> · Events: <b>${s.total_events}</b> · Anomalies detected: <b>${s.total_anomalies}</b> · File: <code>${esc(s.log_path)}</code></p>
          <table class="inspector-table"><thead><tr><th>Time</th><th>Format</th><th>URL</th><th>Latency</th><th>Bloat Cut</th><th>Anomalies</th></tr></thead><tbody>${rows}</tbody></table>`;
      });
      return;
    }

    if (viewMode === "sync") {
      pageSheet.innerHTML = `<h1 class="page-h1">🔐 Offline Pins, Downloads &amp; E2E Sync</h1><p class="page-p">Loading vault state...</p>`;
      Promise.all([fetch("/api/downloads").then((r) => r.json()), fetch("/api/prefs").then((r) => r.json())]).then(([dl, pr]) => {
        const dlRows = (dl.items || []).map((x) =>
          `<tr><td>${esc(x.ts)}</td><td><b>${esc(x.filename)}</b></td><td>${x.size_kb} KB</td><td><code title="${esc(x.sha256)}">${esc(String(x.sha256 || "").slice(0, 16))}</code></td><td>${esc(x.path)}</td></tr>`
        ).join("") || `<tr><td colspan="5" style="color:var(--muted);">No downloads yet — click ⬇ on any URL or PDF.</td></tr>`;
        const pinRows = (pr.pinned_offline || []).map((p) =>
          `<tr><td><a class="xlink" data-href="${esc(p.url)}">📌 ${esc(p.title)}</a></td><td>${esc(p.url.slice(0, 64))}</td></tr>`
        ).join("") || `<tr><td colspan="2" style="color:var(--muted);">No offline pinned pages yet — click 📌 Pin on any article.</td></tr>`;
        pageSheet.innerHTML = `<h1 class="page-h1">🔐 Offline Pins, Downloads &amp; E2E Encrypted Sync</h1>
          <h2 class="page-h2">📌 Pinned Offline Pages (XVM mmap)</h2>
          <table class="inspector-table"><thead><tr><th>Title</th><th>URL</th></tr></thead><tbody>${pinRows}</tbody></table>
          <h2 class="page-h2">⬇ Downloads (${esc(dl.download_dir || "")})</h2>
          <table class="inspector-table"><thead><tr><th>Time</th><th>File</th><th>Size</th><th>SHA-256</th><th>Path</th></tr></thead><tbody>${dlRows}</tbody></table>
          <h2 class="page-h2">🔐 E2E Encrypted Sync (PBKDF2 + HMAC-SHA256)</h2>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
            <input id="syncPass" type="password" class="url-input" placeholder="Passphrase (min 12 chars)..." style="max-width:260px;" />
            <button class="nbtn active" id="syncEncBtn">Export Encrypted Bundle</button>
            <button class="nbtn" id="syncDecBtn">Import Encrypted Bundle</button>
          </div>
          <textarea id="syncBox" rows="4" style="width:100%;background:#06070a;color:var(--cyan);border:1px solid var(--border);border-radius:6px;padding:8px;font-family:inherit;font-size:11px;" placeholder="Encrypted XSYNC1/XSYNC2 bundle appears here..."></textarea>`;
        bindInteractiveMediaAndLinks();
        document.getElementById("syncEncBtn").onclick = async () => {
          const pass = document.getElementById("syncPass").value;
          const r = await fetch("/api/sync/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ passphrase: pass }) });
          const res = await r.json();
          document.getElementById("syncBox").value = res.bundle || res.error || "";
        };
        document.getElementById("syncDecBtn").onclick = async () => {
          const pass = document.getElementById("syncPass").value;
          const bundle = document.getElementById("syncBox").value;
          const r = await fetch("/api/sync/import", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ passphrase: pass, bundle }) });
          const res = await r.json();
          if (res.ok) { await loadPrefs(); renderPage(); }
          else { document.getElementById("syncBox").value = "ERROR: " + (res.error || "failed"); }
        };
      });
      return;
    }

    if (viewMode === "mods") {
      pageSheet.innerHTML = `<h1 class="page-h1">🧩 Modular Extension Engine</h1><p class="page-p">Loading modules...</p>`;
      fetch("/api/modules").then((r) => r.json()).then((m) => {
        const rows = (m.modules || []).map((mod) =>
          `<tr><td><b>${esc(mod.name)}</b> <span style="color:var(--muted);">v${esc(mod.version)}</span></td><td>${esc(mod.description)}</td><td>${mod.runs}</td><td><button class="nbtn ${mod.enabled ? 'active' : ''}" data-mod="${esc(mod.id)}">${mod.enabled ? 'ON' : 'OFF'}</button></td></tr>`
        ).join("");
        pageSheet.innerHTML = `<h1 class="page-h1">🧩 Modular Extension Engine (Profile: ${esc(m.profile || "default")})</h1>
          <p class="page-p">Drop any <code>mod_*.py</code> file into <code>modules/</code> with <code>XENO_MODULE</code> + <code>on_url</code> / <code>on_document</code> hooks to extend XENO-Browser!</p>
          <table class="inspector-table"><thead><tr><th>Module</th><th>Description</th><th>Runs</th><th>State</th></tr></thead><tbody>${rows}</tbody></table>`;
        pageSheet.querySelectorAll("button[data-mod]").forEach((btn) => {
          btn.onclick = async () => {
            await fetch("/api/modules/toggle", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ id: btn.getAttribute("data-mod") }),
            });
            renderPage();
          };
        });
      });
      return;
    }

    // Reader mode
    const diag = d.diagnostics || {};
    const rStats = d.reading_stats ? ` · <span style="color:var(--brass-hi);">${esc(d.reading_stats)}</span>` : "";
    let htmlOut = `<div style="font-size:11px;color:var(--muted);margin-bottom:8px;">${esc(d.url)} · <span style="color:var(--cyan);">${esc(diag.format || "html_ssr")}</span>${rStats}</div>`;
    if (diag.requires_live_webview) {
      htmlOut += `<div class="page-quote" style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <span><b>Interactive / Auth Site Detected (${esc(diag.format)}):</b> For Google sign-in, forms, or full JS apps, open in Native Live WebView2.</span>
        <button class="nbtn active" id="readerNativeBtn">🔐 Open Native Live Window</button>
      </div>`;
    }
    htmlOut += `<h1 class="page-h1">${esc(d.title)}</h1>`;
    let mIdx = 0;
    for (const b of (d.blocks || [])) {
      const tag = b.tag;
      if (tag === "media" && b.media) htmlOut += renderMediaWidget(b.media, mIdx++);
      else if (tag === "h1") htmlOut += `<h1 class="page-h1">${esc(b.text)}</h1>`;
      else if (tag === "h2") htmlOut += `<h2 class="page-h2">${esc(b.text)}</h2>`;
      else if (tag === "h3" || tag === "h4") htmlOut += `<h3 class="page-h3">${esc(b.text)}</h3>`;
      else if (tag === "pre") htmlOut += `<pre class="page-pre">${esc(b.text)}</pre>`;
      else if (tag === "blockquote") htmlOut += `<blockquote class="page-quote">${esc(b.text)}</blockquote>`;
      else if (tag === "hr") htmlOut += `<hr style="border:none;border-top:1px solid var(--border);margin:16px 0;">`;
      else if (tag === "img") {
        const su = safeUrl(b.src, true);
        if (su) htmlOut += `<div><img class="page-img" src="${esc(su)}" data-zoom="${esc(su)}" alt="${esc(b.text)}" loading="lazy"></div>`;
      }
      else if (tag === "link" && b.links && b.links[0]) {
        htmlOut += `<div style="margin:4px 0;"><a class="xlink" data-href="${esc(b.links[0].href)}">↗ ${esc(b.text)}</a></div>`;
      } else if (tag === "li") htmlOut += `<li class="page-li">${esc(b.text)}</li>`;
      else htmlOut += `<p class="page-p">${esc(b.text)}</p>`;

      if (tag !== "link" && b.links && b.links.length > 0) {
        htmlOut += `<div class="page-links-bar">` + b.links.slice(0, 8).map((l) =>
          `<a class="xlink" data-href="${esc(l.href)}">↗ ${esc(l.text)}</a>`
        ).join("") + `</div>`;
      }
    }
    pageSheet.innerHTML = htmlOut;
    const rb = document.getElementById("readerNativeBtn");
    if (rb) rb.onclick = () => openNativeLive(d.url, d.title || d.url);
    bindInteractiveMediaAndLinks();
  }

  async function openNativeLive(url, title) {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.open_live_window) {
      window.pywebview.api.open_live_window(url, title);
      return;
    }
    await fetch("/api/open-native", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, title }),
    });
  }

  let jingleAudio = null;
  function playJingle() {
    try {
      if (jingleAudio) { jingleAudio.pause(); jingleAudio.currentTime = 0; }
      jingleAudio = new Audio("/assets/xeno_jingle.wav");
      jingleAudio.play().catch(() => {});
    } catch (_) {}
  }

  function setMode(m) {
    viewMode = m;
    ["Reader", "Live", "Media", "Xl", "Xvm", "Logs", "Mods", "Sync"].forEach((k) => {
      const el = document.getElementById("mode" + k);
      if (el) el.classList.toggle("active", k.toLowerCase() === m);
    });
    renderPage();
  }

  function openPalette() {
    palOverlay.classList.add("open");
    palInput.value = "";
    renderPalette("");
    palInput.focus();
  }

  let palTimer = null;
  function renderPalette(q, semMatches = []) {
    const t = curTab();
    const pages = (t && t.data && t.data.xvm && t.data.xvm.pages) ? t.data.xvm.pages : [];
    const semItems = (semMatches || []).map((m) => ({
      label: `🧠 [XPv4-mmap · ${Math.round(m.score * 100)}%] ${m.title.slice(0, 44)} — ${m.url.slice(0, 36)}`,
      url: m.url,
    }));
    const presets = [
      ...semItems,
      { label: "!yt <query> — Search YouTube (Theater)", url: "!yt " },
      { label: "!gh <query> — Search GitHub", url: "!gh " },
      { label: "!w <query> — Search Wikipedia", url: "!w " },
      { label: "https://news.ycombinator.com — Hacker News", url: "https://news.ycombinator.com" },
      { label: "https://www.youtube.com/watch?v=aircAruvnKk — YT Theater Demo", url: "https://www.youtube.com/watch?v=aircAruvnKk" },
      ...pages.map((p) => ({ label: `⚡ [XVM 0ms] ${p.url}`, url: p.url })),
    ].filter((x) => !q || x.label.toLowerCase().includes(q.toLowerCase()) || x.label.startsWith("🧠"));
    palList.innerHTML = presets.slice(0, 10).map((x) =>
      `<div class="pal-item" data-u="${esc(x.url)}"><span>${esc(x.label)}</span></div>`
    ).join("");
    palList.querySelectorAll(".pal-item").forEach((el) => {
      el.addEventListener("click", () => {
        const u = el.getAttribute("data-u");
        if (u.endsWith(" ")) { palInput.value = u; palInput.focus(); }
        else { palOverlay.classList.remove("open"); navigate(u, true, false); }
      });
    });
  }

  palInput.addEventListener("input", () => {
    const q = palInput.value.trim();
    renderPalette(q, []);
    if (palTimer) clearTimeout(palTimer);
    if (q.length >= 2 && !q.startsWith("!")) {
      palTimer = setTimeout(async () => {
        try {
          const r = await fetch("/api/search?q=" + encodeURIComponent(q));
          const d = await r.json();
          if (palInput.value.trim() === q) renderPalette(q, d.results || []);
        } catch (_) {}
      }, 60);
    }
  });
  palInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && palInput.value.trim()) {
      palOverlay.classList.remove("open");
      navigate(palInput.value.trim(), true, false);
    }
  });

  lightbox.addEventListener("click", () => lightbox.classList.remove("open"));
  palOverlay.addEventListener("click", (e) => { if (e.target === palOverlay) palOverlay.classList.remove("open"); });

  const closedTabs = [];
  let readerZoom = parseInt(localStorage.getItem("xeno_zoom") || "100", 10);
  function applyZoom(z) {
    readerZoom = Math.max(75, Math.min(160, z));
    document.documentElement.style.setProperty("--reader-zoom", readerZoom + "%");
    try { localStorage.setItem("xeno_zoom", String(readerZoom)); } catch (_) {}
  }
  applyZoom(readerZoom);

  function closeActiveTab() {
    closeTabById(activeId);
  }
  function reopenClosedTab() {
    if (!closedTabs.length) return;
    const prev = closedTabs.pop();
    prev.id = nextId++;
    tabs.push(prev);
    activeId = prev.id;
    renderTabs(); renderPage(); syncPrefButtons();
  }
  function copyCleanMarkdown() {
    const t = curTab();
    const d = t && t.data;
    if (!d) return;
    const lines = [`# ${d.title || d.url}`, `> Source: ${d.url}`, ""];
    for (const b of (d.blocks || [])) {
      if (b.tag === "h1") lines.push(`# ${b.text}`);
      else if (b.tag === "h2") lines.push(`## ${b.text}`);
      else if (b.tag === "h3" || b.tag === "h4") lines.push(`### ${b.text}`);
      else if (b.tag === "li") lines.push(`- ${b.text}`);
      else if (b.tag === "pre") lines.push("```\n" + b.text + "\n```");
      else if (b.tag === "blockquote") lines.push(`> ${b.text}`);
      else if (b.text) lines.push(b.text);
      lines.push("");
    }
    const md = lines.join("\n");
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(md).then(() => {
        const btn = document.getElementById("copyMdBtn");
        btn.textContent = "✓ Copied";
        setTimeout(() => { btn.textContent = "📋 MD"; }, 1800);
      }).catch(() => {});
    }
  }

  const findBar = document.getElementById("findBar");
  const findInput = document.getElementById("findInput");
  const findCount = document.getElementById("findCount");
  function runInPageFind() {
    const q = (findInput.value || "").trim().toLowerCase();
    if (!q) { findCount.textContent = "0 matches"; return; }
    const txt = (pageSheet.innerText || "").toLowerCase();
    let cnt = 0, idx = 0;
    while ((idx = txt.indexOf(q, idx)) !== -1) { cnt++; idx += q.length; }
    findCount.textContent = `${cnt} match${cnt === 1 ? "" : "es"}`;
    if (window.find) { try { window.find(findInput.value, false, false, true); } catch (_) {} }
  }
  findInput.addEventListener("input", runInPageFind);
  findInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); runInPageFind(); }
    if (e.key === "Escape") { findBar.classList.remove("open"); }
  });
  document.getElementById("findCloseBtn").onclick = () => findBar.classList.remove("open");
  document.getElementById("zoomOutBtn").onclick = () => applyZoom(readerZoom - 10);
  document.getElementById("zoomInBtn").onclick = () => applyZoom(readerZoom + 10);
  document.getElementById("copyMdBtn").onclick = copyCleanMarkdown;
  document.getElementById("exportBmBtn").onclick = () => {
    const blob = new Blob([JSON.stringify(userPrefs, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "xeno_browser_bookmarks.json";
    a.click();
  };

  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") { e.preventDefault(); findBar.classList.add("open"); findInput.focus(); findInput.select(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "l") { e.preventDefault(); urlInput.focus(); urlInput.select(); }
    else if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "t") { e.preventDefault(); reopenClosedTab(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "t") { e.preventDefault(); newTabBtn.click(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "w") { e.preventDefault(); closeActiveTab(); }
    else if ((e.ctrlKey || e.metaKey) && (e.key === "=" || e.key === "+")) { e.preventDefault(); applyZoom(readerZoom + 10); }
    else if ((e.ctrlKey || e.metaKey) && e.key === "-") { e.preventDefault(); applyZoom(readerZoom - 10); }
    else if ((e.ctrlKey || e.metaKey) && e.key === "0") { e.preventDefault(); applyZoom(100); }
    else if (e.altKey && e.key === "ArrowLeft") { e.preventDefault(); document.getElementById("backBtn").click(); }
    else if (e.altKey && e.key === "ArrowRight") { e.preventDefault(); document.getElementById("fwdBtn").click(); }
    else if (e.key === "Escape") { lightbox.classList.remove("open"); palOverlay.classList.remove("open"); findBar.classList.remove("open"); }
  });

  let userPrefs = { bookmarks: [], always_live: [] };
  async function loadPrefs() {
    try {
      const r = await fetch("/api/prefs");
      userPrefs = await r.json();
      renderBookmarks();
      syncPrefButtons();
    } catch (_) {}
  }
  function renderBookmarks() {
    const bmList = document.getElementById("bmList");
    if (!bmList || !userPrefs.bookmarks.length) return;
    bmList.innerHTML = userPrefs.bookmarks.map((b) =>
      `<span class="bm" data-url="${esc(b.url)}">${esc(b.title)}<span class="bm-x" data-rm="${esc(b.url)}" title="Remove">×</span></span>`
    ).join("");
    bmList.querySelectorAll(".bm").forEach((el) => {
      el.addEventListener("mousedown", (e) => { if (e.button === 1) e.preventDefault(); });
      el.addEventListener("auxclick", (e) => {
        if (e.button === 1) {
          e.preventDefault();
          openUrlInTab(el.getAttribute("data-url"), false, true);
        }
      });
      el.onclick = async (e) => {
        if (e.target.classList.contains("bm-x")) {
          e.stopPropagation();
          const r = await fetch("/api/prefs/bookmark", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: e.target.getAttribute("data-rm") }),
          });
          const d = await r.json();
          userPrefs.bookmarks = d.bookmarks || userPrefs.bookmarks;
          renderBookmarks(); syncPrefButtons();
          return;
        }
        if (e.ctrlKey || e.metaKey) {
          openUrlInTab(el.getAttribute("data-url"), false, true);
          return;
        }
        navigate(el.getAttribute("data-url"), true, false);
      };
    });
  }
  function syncPrefButtons() {
    const t = curTab();
    const u = (t && t.url) || "";
    let host = "";
    try { host = new URL(u).hostname.toLowerCase(); } catch (_) {}
    const sb = document.getElementById("starBtn");
    const ab = document.getElementById("autoLiveBtn");
    if (sb) sb.classList.toggle("active", userPrefs.bookmarks.some((b) => b.url === u));
    if (ab) ab.classList.toggle("active", host && userPrefs.always_live.includes(host));
  }
  document.getElementById("starBtn").onclick = async () => {
    const t = curTab();
    if (!t || !t.url) return;
    const r = await fetch("/api/prefs/bookmark", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: t.url, title: t.title || t.url }),
    });
    const d = await r.json();
    userPrefs.bookmarks = d.bookmarks || userPrefs.bookmarks;
    renderBookmarks();
    syncPrefButtons();
  };
  document.getElementById("autoLiveBtn").onclick = async () => {
    const t = curTab();
    if (!t || !t.url) return;
    const r = await fetch("/api/prefs/always-live", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: t.url }),
    });
    const d = await r.json();
    userPrefs.always_live = d.always_live || userPrefs.always_live;
    syncPrefButtons();
  };
  fetch("/api/update-check").then((r) => r.json()).then((u) => {
    const el = document.getElementById("telUpdate");
    if (el && u.update_available && u.latest_tag) {
      el.textContent = `⬆ Auto-Update ${u.latest_tag}`;
      el.title = "Click to download, verify SHA-256, and auto-restart";
      el.style.display = "inline-block";
      el.onclick = async () => {
        el.textContent = `⏳ Updating to ${u.latest_tag}...`;
        try {
          const r2 = await fetch("/api/update-apply", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
          const d2 = await r2.json();
          if (d2.updated) {
            el.textContent = d2.restarting ? "✓ Restarting..." : "✓ Updated (restart app)";
          } else {
            el.textContent = `⚠ ${d2.reason || "Update failed"}`;
          }
        } catch (_) { el.textContent = "⚠ Update error"; }
      };
    }
  }).catch(() => {});
  loadPrefs();

  document.getElementById("importBmBtn").onclick = async () => {
    const btn = document.getElementById("importBmBtn");
    btn.textContent = "📥 Importing...";
    try {
      const r = await fetch("/api/prefs/import-bookmarks", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const d = await r.json();
      userPrefs.bookmarks = d.bookmarks || userPrefs.bookmarks;
      renderBookmarks();
      btn.textContent = `📥 +${d.imported || 0} imported`;
      setTimeout(() => { btn.textContent = "📥 Import"; }, 3000);
    } catch (_) { btn.textContent = "📥 Import"; }
  };
  const splitPane = document.getElementById("splitPane");
  const splitFrame = document.getElementById("splitFrame");
  const splitUrlInput = document.getElementById("splitUrlInput");
  document.getElementById("splitBtn").onclick = () => {
    const open = splitPane.classList.toggle("open");
    document.getElementById("splitBtn").classList.toggle("active", open);
    if (open && splitFrame.src === "about:blank") {
      const su = safeUrl(splitUrlInput.value, false);
      if (su) splitFrame.src = su;
    }
  };
  document.getElementById("splitGoBtn").onclick = () => {
    const su = safeUrl(splitUrlInput.value, false);
    if (su) splitFrame.src = su;
  };
  document.getElementById("splitCloseBtn").onclick = () => {
    splitPane.classList.remove("open");
    document.getElementById("splitBtn").classList.remove("active");
  };
  document.getElementById("pinBtn").onclick = async () => {
    const t = curTab();
    if (!t || !t.url) return;
    const r = await fetch("/api/prefs/pin", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: t.url, title: t.title || t.url }),
    });
    const d = await r.json();
    document.getElementById("pinBtn").classList.toggle("active", !!d.pinned);
  };
  document.getElementById("dlBtn").onclick = async () => {
    const t = curTab();
    if (t && t.url) {
      await fetch("/api/download", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: t.url }),
      }).catch(() => {});
    }
    setMode("sync");
  };
  document.getElementById("modeSync").onclick = () => setMode("sync");
  document.getElementById("modeMods").onclick = () => setMode("mods");
  document.getElementById("palBtn").onclick = openPalette;
  document.getElementById("jingleBtn").onclick = playJingle;
  listenBtn.onclick = toggleListen;
  ttsPlayPauseBtn.onclick = togglePlayPause;
  ttsStopBtn.onclick = () => stopSpeech(true);
  document.querySelectorAll("#ttsSpeedBar .spd-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      ttsRate = parseFloat(btn.getAttribute("data-tts-spd")) || 1.0;
      document.querySelectorAll("#ttsSpeedBar .spd-btn").forEach((b) => b.classList.remove("on"));
      btn.classList.add("on");
      if (ttsActive && !ttsPaused && window.speechSynthesis) {
        ttsGen++;
        try { window.speechSynthesis.cancel(); } catch (_) {}
        speakNext(ttsGen);
      }
    });
  });
  window.addEventListener("beforeunload", () => stopSpeech(false));
  document.getElementById("modeReader").onclick = () => setMode("reader");
  document.getElementById("modeLive").onclick = () => setMode("live");
  document.getElementById("modeMedia").onclick = () => setMode("media");
  document.getElementById("modeXl").onclick = () => setMode("xl");
  document.getElementById("modeXvm").onclick = () => setMode("xvm");
  document.getElementById("modeLogs").onclick = () => setMode("logs");
  document.getElementById("goBtn").onclick = () => navigate(urlInput.value, true, false);
  document.getElementById("reloadBtn").onclick = () => navigate(curTab().url, false, true);
  document.getElementById("backBtn").onclick = () => {
    const t = curTab();
    if (t.hIdx > 0) { t.hIdx--; navigate(t.history[t.hIdx], false, false); }
  };
  document.getElementById("fwdBtn").onclick = () => {
    const t = curTab();
    if (t.hIdx + 1 < t.history.length) { t.hIdx++; navigate(t.history[t.hIdx], false, false); }
  };
  urlInput.addEventListener("keydown", (e) => { if (e.key === "Enter") navigate(urlInput.value, true, false); });
  newTabBtn.onclick = () => {
    stopSpeech(true);
    const nt = { id: nextId++, title: "New Tab", url: "https://github.com/bahira/xeno", history: [], hIdx: -1, data: null };
    tabs.push(nt); activeId = nt.id; renderTabs(); navigate(nt.url, true, false);
  };
  document.querySelectorAll(".bm").forEach((b) => {
    b.addEventListener("mouseenter", () => triggerHoverPrefetch(b.getAttribute("data-url")));
    b.addEventListener("click", () => navigate(b.getAttribute("data-url"), true, false));
  });

  renderTabs();
  const initOpen = new URLSearchParams(window.location.search).get("open");
  navigate(initOpen || "https://github.com/bahira/xeno", true, false);
})();
</script>
</body>
</html>
""".replace("__XENO_VERSION__", CURRENT_VERSION)


def _render_browser_html(api_token: str) -> bytes:
    meta_tok = html.escape(api_token, quote=True)
    js_tok = json.dumps(api_token).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    rendered = (
        BROWSER_HTML
        .replace("__XENO_API_TOKEN_META__", meta_tok)
        .replace('/*__XENO_API_TOKEN_JS__*/""', js_tok)
    )
    return rendered.encode("utf-8")


class BrowserHandler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _allowed_hosts(self) -> Set[str]:
        hosts = set(_LOOPBACK_HOSTS)
        extra = getattr(self.server, "allowed_hosts", ())
        for h in extra:
            if h:
                hosts.add(str(h).lower().strip("[]"))
        return hosts

    def _server_port(self) -> int:
        addr = self.server.server_address
        if isinstance(addr, tuple) and len(addr) >= 2:
            return int(addr[1])
        return 0

    def _self_ports(self) -> Set[int]:
        port = self._server_port()
        return {port} if port > 0 else set()

    def _validate_host_header(self) -> bool:
        raw_host = (self.headers.get("Host") or "").strip()
        if not raw_host:
            return False
        if any(ch.isspace() or ch in "@/?#\\" for ch in raw_host):
            return False
        try:
            parsed = urllib.parse.urlparse(f"http://{raw_host}")
            if (
                parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.params
                or parsed.query
                or parsed.fragment
            ):
                return False
            host = (parsed.hostname or "").rstrip(".").lower()
            port = parsed.port
        except ValueError:
            return False
        if host not in self._allowed_hosts():
            return False
        srv_port = self._server_port()
        effective_port = port if port is not None else 80
        if effective_port != srv_port:
            return False
        return True

    def _validate_origin_header(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        if origin.lower() == "null":
            return False
        try:
            parsed = urllib.parse.urlparse(origin)
            host = (parsed.hostname or "").rstrip(".").lower()
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme.lower() not in ("http", "https") or host not in self._allowed_hosts():
            return False
        if port is not None and port != self._server_port():
            return False
        return True

    def _validate_api_token(self) -> bool:
        expected = getattr(self.server, "api_token", "")
        if not expected:
            return False
        provided = (self.headers.get("X-Xeno-Token") or "").strip()
        return bool(provided) and hmac.compare_digest(provided, expected)

    def _read_body_strict(self, max_len: int) -> Optional[bytes]:
        if self.headers.get("Transfer-Encoding") is not None:
            self._send(HTTPStatus.BAD_REQUEST, "application/json", b'{"error":"Transfer-Encoding not supported"}')
            return None
        all_lens = self.headers.get_all("Content-Length") or []
        if len(all_lens) > 1:
            self._send(HTTPStatus.BAD_REQUEST, "application/json", b'{"error":"multiple Content-Length headers"}')
            return None
        raw_len = all_lens[0] if all_lens else None
        if raw_len is None or raw_len.strip() == "":
            return b"{}"
        len_str = raw_len.strip()
        if not (len_str.isascii() and len_str.isdigit()):
            self._send(HTTPStatus.BAD_REQUEST, "application/json", b'{"error":"invalid Content-Length"}')
            return None
        length = int(len_str)
        if length > max_len:
            self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "application/json", b'{"error":"payload too large"}')
            return None
        if length == 0:
            return b"{}"
        data = self.rfile.read(length)
        if len(data) != length:
            self._send(HTTPStatus.BAD_REQUEST, "application/json", b'{"error":"truncated request body"}')
            return None
        return data

    def _send(self, status: int, ctype: str, body: bytes, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if ctype.startswith("text/html"):
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
        else:
            self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not self._validate_host_header():
            self._send(HTTPStatus.FORBIDDEN, "application/json", b'{"error":"forbidden host"}')
            return
        path = urllib.parse.urlparse(self.path).path
        if path in POST_ONLY_PATHS:
            self._send(
                HTTPStatus.METHOD_NOT_ALLOWED,
                "application/json",
                b'{"error":"method not allowed"}',
                {"Allow": "POST"},
            )
            return
        if path in AUTH_REQUIRED_GET_PATHS and not self._validate_api_token():
            self._send(HTTPStatus.FORBIDDEN, "application/json", b'{"error":"invalid or missing X-Xeno-Token"}')
            return
        engine: XenoBrowserEngine = self.server.engine  # type: ignore[attr-defined]
        if path in ("/", "/index.html"):
            api_token = str(getattr(self.server, "api_token", ""))
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", _render_browser_html(api_token))
        elif path == "/assets/xeno_icons_sheet.png":
            root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
            p = os.path.join(root, "assets", "xeno_icons_sheet.png")
            if os.path.isfile(p):
                with open(p, "rb") as fh:
                    self._send(HTTPStatus.OK, "image/png", fh.read(), {"Cache-Control": "public, max-age=3600"})
            else:
                self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"asset missing"}')
        elif path == "/assets/xeno_jingle.wav":
            root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
            xaud_p = os.path.join(root, "assets", "xeno_jingle.xaud")
            wav_p = os.path.join(root, "assets", "xeno_jingle.wav")
            try:
                import xeno_media as _xm
                if _xm.is_native_available() and os.path.isfile(xaud_p):
                    with open(xaud_p, "rb") as fh:
                        wav_bytes = _xm.unpack_xaud_to_wav_bytes(fh.read())
                    self._send(
                        HTTPStatus.OK,
                        "audio/wav",
                        wav_bytes,
                        {"Cache-Control": "public, max-age=3600", "X-Xeno-Codec": "xaud-tans11-5lane"},
                    )
                    return
            except Exception:
                pass
            if os.path.isfile(wav_p):
                with open(wav_p, "rb") as fh:
                    self._send(HTTPStatus.OK, "audio/wav", fh.read(), {"Cache-Control": "public, max-age=3600"})
            else:
                self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"jingle missing"}')
        elif path == "/api/downloads":
            self._send(HTTPStatus.OK, "application/json", json.dumps({"download_dir": engine.downloads.download_dir, "items": engine.downloads.list_items()}, ensure_ascii=False).encode("utf-8"))
        elif path == "/api/modules":
            self._send(HTTPStatus.OK, "application/json", json.dumps({"profile": engine.profile, "modules": engine.modules.list_modules()}, ensure_ascii=False).encode("utf-8"))
        elif path == "/api/prefs":
            self._send(HTTPStatus.OK, "application/json", json.dumps(engine.prefs.get(), ensure_ascii=False).encode("utf-8"))
        elif path == "/api/update-check":
            try:
                info = check_latest_release(current_version=CURRENT_VERSION, timeout=3.0)
            except Exception:
                info = {"current": CURRENT_VERSION, "latest_tag": CURRENT_VERSION, "update_available": False}
            self._send(HTTPStatus.OK, "application/json", json.dumps(info).encode("utf-8"))
        elif path == "/api/search":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            q = (qs.get("q") or [""])[0]
            results = engine.arena.search_history(q, top_k=8)
            self._send(HTTPStatus.OK, "application/json", json.dumps({"query": q, "results": results}, ensure_ascii=False).encode("utf-8"))
        elif path == "/api/sessions":
            self._send(HTTPStatus.OK, "application/json", json.dumps(engine.recorder.summary(), ensure_ascii=False).encode("utf-8"))
        elif path == "/api/xvm":
            st = engine.arena.stats()
            with engine._pf_lock:
                st["prefetched_count"] = engine.prefetched_count
                st["total_blocked"] = engine.total_blocked
            self._send(HTTPStatus.OK, "application/json", json.dumps(st).encode("utf-8"))
        elif path == "/api/health":
            media_backend = "none"
            try:
                import xeno_media as _xm
                if _xm.is_native_available():
                    media_backend = "xeno-tans11-5lane"
            except Exception:
                pass
            url_shield_backend = "py-fallback"
            try:
                import xl_html_shield as _xs
                if _xs.is_url_blocked_native("https://example.com") is not None:
                    url_shield_backend = "xl-url-shield-c99"
            except Exception:
                pass
            self._send(
                HTTPStatus.OK,
                "application/json",
                json.dumps({
                    "status": "ok",
                    "version": CURRENT_VERSION,
                    "profile": engine.profile,
                    "modules_loaded": len(engine.modules.list_modules()),
                    "xeno_media": media_backend,
                    "xl_browser": "xl-c99" if engine.arena.engine_name == "xl-c99" else "xl-py-parity",
                    "xl_html_shield": "xl-shield-c99" if is_xl_shield_available() else "py-fallback",
                    "url_shield": url_shield_backend,
                }).encode("utf-8"),
            )
        else:
            self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not found"}')

    def do_POST(self) -> None:
        if not self._validate_host_header():
            self._send(HTTPStatus.FORBIDDEN, "application/json", b'{"error":"forbidden host"}')
            return
        if not self._validate_origin_header():
            self._send(HTTPStatus.FORBIDDEN, "application/json", b'{"error":"forbidden origin"}')
            return
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/") and not self._validate_api_token():
            self._send(HTTPStatus.FORBIDDEN, "application/json", b'{"error":"invalid or missing X-Xeno-Token"}')
            return
        max_len = _POST_MAX_LENGTHS.get(path, _DEFAULT_POST_MAX_LENGTH)
        raw = self._read_body_strict(max_len)
        if raw is None:
            return
        engine: XenoBrowserEngine = self.server.engine  # type: ignore[attr-defined]
        if path == "/api/navigate":
            try:
                payload = json.loads(raw.decode("utf-8"))
                res = engine.navigate(
                    raw_url=str(payload.get("url", "")),
                    scroll_y=float(payload.get("scroll_y", 0.0)),
                    view_h=float(payload.get("view_h", 820.0)),
                    bypass_cache=bool(payload.get("bypass_cache", False)),
                )
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                err = {"error": f"{type(exc).__name__}: {exc}"}
                self._send(HTTPStatus.BAD_GATEWAY, "application/json", json.dumps(err).encode("utf-8"))
        elif path == "/api/prefetch":
            try:
                payload = json.loads(raw.decode("utf-8"))
                queued = engine.prefetch_async(str(payload.get("url", "")))
                self._send(HTTPStatus.OK, "application/json", json.dumps({"queued": queued}).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/ingest-dom":
            try:
                payload = json.loads(raw.decode("utf-8", errors="replace"))
                u = normalize_input_url(str(payload.get("url", "https://live.local")))
                html_txt = str(payload.get("html", ""))
                doc = parse_html_document(html_txt, u)
                if payload.get("title"):
                    doc["title"] = str(payload["title"])[:160]
                doc["fetch_ms"] = 0.0
                doc["content_type"] = "text/html"
                doc = engine.modules.apply_document_hooks(doc)
                meta = engine.arena.put(u, doc)
                self._send(HTTPStatus.OK, "application/json", json.dumps({"ingested": True, "url": u, "blocks": len(doc["blocks"]), "pack_meta": meta}).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/index-snippet":
            try:
                payload = json.loads(raw.decode("utf-8", errors="replace"))
                u = normalize_input_url(str(payload.get("url", "")))
                title = str(payload.get("title") or u)[:160]
                text = str(payload.get("text") or "")[:4000]
                if is_safe_http_url(u) and text:
                    est_lines = max(1, (len(text) // 78) + 1)
                    height = min(640.0, est_lines * 22.0 + 12.0)
                    doc = {
                        "url": u,
                        "title": title,
                        "blocks": [{
                            "tag": "p",
                            "text": text,
                            "links": [],
                            "height": round(height, 1),
                            "margin": 10.0,
                        }],
                        "media": [],
                        "link_count": 0,
                        "top_links": [],
                        "blocked_count": 0,
                        "bloat_stripped_pct": 0.0,
                        "fetch_ms": 0.0,
                        "content_type": "text/plain",
                        "raw_html_bytes": len(text.encode("utf-8", errors="replace")),
                    }
                    meta = engine.arena.put(u, doc)
                    self._send(HTTPStatus.OK, "application/json", json.dumps({"indexed": True, "url": u, "pack_meta": meta}).encode("utf-8"))
                else:
                    self._send(HTTPStatus.OK, "application/json", json.dumps({"indexed": False}).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/update-apply":
            try:
                res = apply_self_update(current_version=CURRENT_VERSION, relaunch=True)
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
                if res.get("updated") and res.get("restarting"):
                    def _trigger_shutdown() -> None:
                        cb = getattr(self.server, "shutdown_callback", None)
                        if cb is not None:
                            try:
                                cb()
                            except Exception:
                                pass
                        self.server.shutdown()
                    threading.Timer(0.6, _trigger_shutdown).start()
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"updated": False, "reason": str(exc)}).encode("utf-8"))
        elif path == "/api/download":
            try:
                payload = json.loads(raw.decode("utf-8"))
                target_url = normalize_input_url(str(payload.get("url", "")))
                final_u, _, body_b = _HTTP_POOL.get(
                    target_url,
                    headers={"User-Agent": USER_AGENT},
                    timeout=15.0,
                    allow_loopback=False,
                    blocked_ports=self._self_ports(),
                )
                item = engine.downloads.save_bytes(final_u, body_b)
                self._send(HTTPStatus.OK, "application/json", json.dumps(item, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/prefs/pin":
            try:
                payload = json.loads(raw.decode("utf-8"))
                res = engine.prefs.toggle_pin_offline(str(payload.get("url", "")), str(payload.get("title", "")))
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/sync/export":
            try:
                payload = json.loads(raw.decode("utf-8"))
                bundle = encrypt_sync_bundle(engine.prefs.get(), str(payload.get("passphrase", "")))
                self._send(HTTPStatus.OK, "application/json", json.dumps({"ok": True, "bundle": bundle}).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"ok": False, "error": str(exc)}).encode("utf-8"))
        elif path == "/api/sync/import":
            try:
                payload = json.loads(raw.decode("utf-8"))
                dec = decrypt_sync_bundle(str(payload.get("bundle", "")), str(payload.get("passphrase", "")))
                merged = engine.prefs.merge_synced(dec)
                self._send(HTTPStatus.OK, "application/json", json.dumps({"ok": True, "prefs": merged}, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"ok": False, "error": str(exc)}).encode("utf-8"))
        elif path == "/api/modules/toggle":
            try:
                payload = json.loads(raw.decode("utf-8"))
                res = engine.modules.toggle(str(payload.get("id", "")))
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/prefs/import-bookmarks":
            try:
                res = engine.prefs.import_chromium_bookmarks()
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/prefs/bookmark":
            try:
                payload = json.loads(raw.decode("utf-8"))
                res = engine.prefs.toggle_bookmark(str(payload.get("url", "")), str(payload.get("title", "")))
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/prefs/always-live":
            try:
                payload = json.loads(raw.decode("utf-8"))
                res = engine.prefs.toggle_always_live(str(payload.get("url", "")))
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        elif path == "/api/open-native":
            try:
                payload = json.loads(raw.decode("utf-8"))
                target_url = normalize_input_url(str(payload.get("url", "https://accounts.google.com")))
                ok = _open_persistent_live_window(target_url)
                self._send(HTTPStatus.OK, "application/json", json.dumps({"opened": ok, "url": target_url}).encode("utf-8"))
            except Exception as exc:
                self._send(HTTPStatus.BAD_REQUEST, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))
        else:
            self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not found"}')


class BrowserServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        addr: Tuple[str, int],
        engine: XenoBrowserEngine,
        *,
        api_token: Optional[str] = None,
        allowed_hosts: Optional[List[str]] = None,
        shutdown_callback: Optional[Callable[[], None]] = None,
    ) -> None:
        self.engine = engine
        self.api_token = _resolve_api_token(api_token)
        self.shutdown_callback = shutdown_callback
        extra_hosts: List[str] = list(allowed_hosts or [])
        bind_host = str(addr[0] or "").strip().strip("[]").lower()
        if bind_host and bind_host not in ("0.0.0.0", "::"):
            extra_hosts.append(bind_host)
        self.allowed_hosts = tuple(extra_hosts)
        super().__init__(addr, BrowserHandler)
        srv_addr = self.server_address
        if isinstance(srv_addr, tuple) and len(srv_addr) >= 2:
            with engine._pf_lock:
                engine.blocked_ports.add(int(srv_addr[1]))


XenoBrowserServer = BrowserServer


def create_server(
    addr: Tuple[str, int],
    engine: XenoBrowserEngine,
    *,
    api_token: Optional[str] = None,
    allowed_hosts: Optional[List[str]] = None,
    shutdown_callback: Optional[Callable[[], None]] = None,
) -> BrowserServer:
    return BrowserServer(
        addr,
        engine,
        api_token=api_token,
        allowed_hosts=allowed_hosts,
        shutdown_callback=shutdown_callback,
    )


def _find_app_mode_browser() -> Optional[str]:
    """Find a Chromium/Edge binary capable of --app= standalone frameless windows."""
    candidates: List[str] = []
    if sys.platform == "win32":
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
            os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
            os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(pf, r"BraveSoftware\Brave-Browser\Application\brave.exe"),
        ]
    elif sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ]
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


_PORTABLE_MODE = False


def _persistent_profile_dir(name: str = "WebView2Profile") -> str:
    if _PORTABLE_MODE:
        anchor = os.path.abspath(sys.executable) if getattr(sys, "frozen", False) else os.path.abspath(__file__)
        base = os.path.join(os.path.dirname(anchor), "XENO-Portable")
    else:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "XENO-Browser")
    path = os.path.join(base, name)
    os.makedirs(path, exist_ok=True)
    return path


def _apply_windows_dark_titlebar() -> None:
    """Apply true Windows 10/11 DWM Immersive Dark Mode + Obsidian #06070a caption bar."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        pid = os.getpid()

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        dark = ctypes.c_int(1)
        caption_bgr = ctypes.c_int(0x000A0706)
        text_bgr = ctypes.c_int(0x00E6EFF3)

        def _cb(hwnd: int, _lp: int) -> bool:
            wpid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if wpid.value == pid:
                dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
                dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))
                dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_bgr), ctypes.sizeof(caption_bgr))
                dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_bgr), ctypes.sizeof(text_bgr))
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass


def _install_windows_shortcut() -> str:
    """Create a native Windows Desktop .lnk shortcut with the XENO Reactor icon."""
    if sys.platform != "win32":
        return "Windows shortcut installer is Win32-only."
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    lnk = os.path.join(desktop, "XENO-Browser.lnk")
    root = os.path.dirname(os.path.abspath(__file__))
    exe_candidate = os.path.join(root, "dist", "xeno-browser-windows-x64.exe")
    target = sys.executable if getattr(sys, "frozen", False) else (exe_candidate if os.path.isfile(exe_candidate) else sys.executable)
    args = "" if target.lower().endswith("xeno-browser-windows-x64.exe") else f'"{os.path.abspath(__file__)}" --desktop'
    icon = os.path.join(root, "assets", "xeno_browser.ico")
    ps = (
        "$s=(New-Object -COM WScript.Shell).CreateShortcut($env:XENO_LNK);"
        "$s.TargetPath=$env:XENO_TARGET;$s.Arguments=$env:XENO_ARGS;"
        "$s.WorkingDirectory=$env:XENO_ROOT;"
        "if($env:XENO_ICON){$s.IconLocation=$env:XENO_ICON};"
        "$s.Save()"
    )
    ps_env = os.environ.copy()
    ps_env.update({
        "XENO_LNK": lnk,
        "XENO_TARGET": target,
        "XENO_ARGS": args,
        "XENO_ROOT": root,
        "XENO_ICON": icon if os.path.isfile(icon) else "",
    })
    sys_root = os.environ.get("SystemRoot") or r"C:\Windows"
    ps_exe = os.path.join(sys_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not os.path.isfile(ps_exe):
        ps_exe = "powershell.exe"
    subprocess.run([ps_exe, "-NoProfile", "-Command", ps], env=ps_env, check=False)
    return lnk


def _open_persistent_live_window(url: str) -> bool:
    """Open a full Chromium/Edge persistent-profile dark window (Google/OAuth/cookies/WebGL)."""
    if not is_safe_http_url(url):
        return False
    browser_bin = _find_app_mode_browser()
    if browser_bin:
        profile_dir = _persistent_profile_dir("LiveProfile")
        try:
            subprocess.Popen([
                browser_bin,
                f"--app={url}",
                "--window-size=1280,860",
                f"--user-data-dir={profile_dir}",
                "--force-dark-mode",
                "--no-first-run",
                "--no-default-browser-check",
            ])
            return True
        except Exception:
            pass
    webbrowser.open(url)
    return True


class _DesktopBridge:
    def open_live_window(self, url: str, title: str = "XENO-Browser Live") -> bool:
        if not is_safe_http_url(url):
            return False
        try:
            import webview

            w = webview.create_window(
                title=f"XENO Live — {title[:48]}",
                url=url,
                width=1280,
                height=860,
                background_color="#06070a",
            )
            if w is not None:
                try:
                    w.events.shown += lambda: threading.Timer(0.15, _apply_windows_dark_titlebar).start()
                except Exception:
                    pass
            return True
        except Exception:
            return _open_persistent_live_window(url)


def _run_desktop_window(
    url: str,
    profile_name: str = "default",
    open_url: str = "",
    api_token: str = "",
    srv: Optional[BrowserServer] = None,
) -> bool:
    """
    Launch XENO-Browser directly in a standalone unified native dark desktop window.
    Tier 1 (Windows): Unified Multi-Tab Win32 + Shared CoreWebView2Environment host (xeno_native_host.py)
                      — shared cookies across ALL tabs (x.com, Google, Gmail, GitHub) + live DOM -> XL+XVM!
    Tier 2: pywebview single-window WebView2 / WKWebView / WebKitGTK
    Tier 3: Standalone frameless --app= --force-dark-mode window (Edge / Chrome / Brave)
    """
    profile = _persistent_profile_dir(os.path.join("profiles", profile_name, "WebView2Profile"))
    if sys.platform == "win32":
        try:
            from xeno_native_host import run_unified_win32_host

            kwargs: Dict[str, Any] = {
                "profile_dir": profile,
                "profile_name": profile_name,
                "open_url": open_url,
            }
            if "api_token" in inspect.signature(run_unified_win32_host).parameters:
                kwargs["api_token"] = api_token
            if run_unified_win32_host(url, **kwargs):
                return True
        except Exception as exc:
            print(f"[xeno-browser {CURRENT_VERSION}] Unified Win32 host fallback ({exc})", flush=True)

    try:
        import webview

        win = webview.create_window(
            title=f"XENO-Browser {CURRENT_VERSION} — XL + XVM [{profile_name}]",
            url=url,
            width=1340,
            height=880,
            min_size=(820, 560),
            background_color="#06070a",
            text_select=True,
            js_api=_DesktopBridge(),
        )
        if win is not None:
            if srv is not None:
                srv.shutdown_callback = win.destroy
            try:
                win.events.shown += lambda: threading.Timer(0.15, _apply_windows_dark_titlebar).start()
            except Exception:
                pass
        webview.start(private_mode=False, storage_path=profile)
        return True
    except Exception as exc:
        print(f"[xeno-browser {CURRENT_VERSION}] Native webview unavailable ({exc}); trying standalone app window...", flush=True)

    browser_bin = _find_app_mode_browser()
    if browser_bin:
        profile_dir = tempfile.mkdtemp(prefix="xeno_browser_app_")
        try:
            cmd = [
                browser_bin,
                f"--app={url}",
                "--window-size=1340,880",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=TranslateUI",
            ]
            proc = subprocess.Popen(cmd)
            proc.wait()
            return True
        except Exception as exc:
            print(f"[xeno-browser {CURRENT_VERSION}] Standalone app window failed ({exc}); falling back to browser tab.", flush=True)
        finally:
            shutil.rmtree(profile_dir, ignore_errors=True)
    return False


def main() -> int:
    is_frozen = bool(getattr(sys, "frozen", False))
    if sys.stdout is None or sys.stderr is None:
        # PyInstaller --windowed builds have no console streams; argparse would crash
        # with AttributeError on any usage error instead of reporting it.
        _null_stream = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or _null_stream
        sys.stderr = sys.stderr or _null_stream
    ap = argparse.ArgumentParser(description=f"XENO-Browser {CURRENT_VERSION} (XL + XVM + Media Theater)")
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--allow-remote", action="store_true", help="Allow binding to a non-loopback host (requires explicit opt-in or XENO_API_TOKEN)")
    ap.add_argument("--port", type=int, default=None, help="Bind port (default: 0 in desktop mode, 8780 in server mode)")
    ap.add_argument("--xvm-budget-kb", type=int, default=2048, help="XVM live RAM window in KiB (default: 2048)")
    mode_grp = ap.add_mutually_exclusive_group()
    mode_grp.add_argument("--desktop", dest="desktop", action="store_true", default=is_frozen, help="Launch as standalone native desktop window (default for .exe)")
    mode_grp.add_argument("--server", dest="desktop", action="store_false", help="Run as local HTTP server only")
    ap.add_argument("--open", dest="open_browser", action="store_true", default=False, help="Open in default web browser (server mode)")
    ap.add_argument("--persist", dest="persist", action="store_true", default=is_frozen, help="Enable persistent XVM mmap disk vault")
    ap.add_argument("--vault-path", default=None, help="Custom path for XVM mmap vault file")
    ap.add_argument("--profile", default="default", help="Isolated user profile name (default, work, personal, ...)")
    ap.add_argument("--portable", action="store_true", help="Store profile + vault next to the executable (XENO-Portable/)")
    ap.add_argument("--new-instance", action="store_true", help="Force launching a new desktop window instead of forwarding to an existing instance")
    ap.add_argument("--install-shortcut", action="store_true", help="Create a native Windows Desktop shortcut with XENO icon and exit")
    ap.add_argument("--update", action="store_true", help="Check GitHub Releases, verify SHA-256, and self-update executable")
    ap.add_argument("target", nargs="?", default=None, help="URL or file to open (passed by Windows when XENO is the default handler)")
    args = ap.parse_args()
    global _PORTABLE_MODE
    _PORTABLE_MODE = bool(args.portable)

    open_url = ""
    if args.target:
        open_url = args.target
        if not open_url.lower().startswith(("http://", "https://", "file://")):
            open_url = ("file:///" + os.path.abspath(open_url).replace("\\", "/")) if os.path.exists(open_url) else normalize_input_url(open_url)

    if args.update:
        res = apply_self_update(current_version=CURRENT_VERSION, relaunch=False)
        print(json.dumps(res, indent=2), flush=True)
        return 0
    if args.install_shortcut:
        print(f"[xeno-browser] Shortcut created: {_install_windows_shortcut()}", flush=True)
        return 0

    norm_host = (args.host or DEFAULT_HOST).strip().strip("[]").lower()
    if norm_host not in _LOOPBACK_HOSTS:
        if not args.allow_remote and not os.environ.get("XENO_API_TOKEN"):
            print(
                f"[xeno-browser {CURRENT_VERSION}] Refusing non-loopback --host {args.host!r} without --allow-remote or XENO_API_TOKEN.",
                file=sys.stderr,
                flush=True,
            )
            return 2
        print(
            f"[xeno-browser {CURRENT_VERSION}] WARNING: binding to non-loopback host {args.host!r}; ensure X-Xeno-Token protection and firewalling.",
            file=sys.stderr,
            flush=True,
        )

    prof = sanitize_profile_name(args.profile)
    if args.desktop and not args.new_instance and sys.platform == "win32":
        try:
            from xeno_single_instance import try_forward_to_existing_instance
            if try_forward_to_existing_instance(prof, open_url):
                print(f"[xeno-browser {CURRENT_VERSION}] Forwarded launch to running instance (profile={prof}).", flush=True)
                return 0
        except Exception:
            pass
    bind_port = args.port if args.port is not None else (0 if args.desktop else DEFAULT_PORT)
    vault_path = args.vault_path
    if not vault_path and (args.persist or args.desktop):
        vault_path = os.path.join(_persistent_profile_dir(os.path.join("profiles", prof, "XVMVault")), "xvm_vault.mmap")
    engine = XenoBrowserEngine(xvm_budget_bytes=args.xvm_budget_kb * 1024, vault_path=vault_path, profile=prof)
    srv = create_server((args.host, bind_port), engine)
    url = f"http://{args.host}:{srv.server_address[1]}/"
    print(f"[xeno-browser {CURRENT_VERSION}] Serving on {url} | mode = {'desktop' if args.desktop else 'server'} | XVM window = {args.xvm_budget_kb} KiB | XL = {engine.arena.stats()['engine']}", flush=True)

    def _stop(_sig: int, _frm: Any) -> None:
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop)

    if args.desktop:
        srv_thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True)
        srv_thread.start()
        try:
            launched = _run_desktop_window(url, profile_name=prof, open_url=open_url, api_token=srv.api_token, srv=srv)
            if not launched:
                webbrowser.open(url)
                srv_thread.join()
        finally:
            srv.shutdown()
            srv.server_close()
            engine.close()
        return 0

    if args.open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever(poll_interval=0.25)
    finally:
        srv.server_close()
        engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
