#!/usr/bin/env python3
"""XENO-Browser v10.0.0 Privacy, CSP, Stores & UX Helpers (pure stdlib, headless-safe).

Provides:
  - #76/#289 STRICT_INTERNAL_CSP, inject_strict_csp, audit_internal_page_csp_and_xss
  - #86      AsyncPreviewFaviconPool
  - #205     SiteTypographyStore, build_text_zoom_js
  - #207     IdentityProfileStore (DPAPI on Windows / PBKDF2-HMAC-CTR fallback on POSIX)
  - #211     extract_clipboard_url_suggestion
  - #212     UA_PRESETS, DomainUserAgentStore
  - #215     ProtocolHandlerRegistry
  - #218     filter_open_tabs_by_domain
  - #219     TabMemoryWatermarkMonitor
  - #220     recover_offline_tabs_from_xvm
  - #98      ProfileManager
"""

from __future__ import annotations

import base64
import collections
import concurrent.futures
import copy
import ctypes
import hashlib
import heapq
import hmac
import html.parser
import ipaddress
import json
import math
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

import xeno_privacy_v9 as _pv9
import xeno_security_audit as _sec

STRICT_INTERNAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_META_CSP_RE = re.compile(
    r"<meta\b[^>]*http-equiv\s*=\s*['\"]?content-security-policy['\"]?[^>]*>",
    re.IGNORECASE,
)
_HEAD_OPEN_RE = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_HTML_OPEN_RE = re.compile(r"<html\b[^>]*>", re.IGNORECASE)
_DOCTYPE_RE = re.compile(r"<!doctype\b[^>]*>", re.IGNORECASE)

_PROFILE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}\Z")
_WEB_SCHEME_RE = re.compile(r"^web\+[a-z0-9][a-z0-9.+-]{1,31}\Z")
_WINDOWS_RESERVED_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

_DPAPI_IDENTITY_ENTROPY = b"XENO-IdentityProfileStore-v10"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_PBKDF2_ITERS = 100_000
_IDENTITY_AAD = b"XENO-IDENTITY-PROFILE-V10"

BLOCKED_PROTOCOL_SCHEMES: frozenset[str] = frozenset({
    "javascript",
    "file",
    "cmd",
    "vbscript",
    "data",
    "blob",
    "about",
    "chrome",
    "edge",
    "powershell",
    "pwsh",
    "ms-msdt",
    "search-ms",
    "shell",
    "mhtml",
    "jar",
})
VALID_PROTOCOL_POLICIES: frozenset[str] = frozenset({"ask", "allow", "deny"})

_SENSITIVE_QUERY_KEYS: frozenset[str] = frozenset({
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "api_key",
    "apikey",
    "secret",
    "client_secret",
    "password",
    "passwd",
    "pwd",
    "auth",
    "authorization",
    "session",
    "sessionid",
    "jwt",
    "signature",
    "sig",
    "x-amz-signature",
    "private_key",
    "key",
})

UA_PRESETS: Dict[str, Dict[str, str]] = {
    "default": {
        "user_agent": "",
        "sec_ch_ua": "",
        "sec_ch_ua_mobile": "",
        "sec_ch_ua_platform": "",
    },
    "chrome_win": {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "sec_ch_ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        "sec_ch_ua_mobile": "?0",
        "sec_ch_ua_platform": '"Windows"',
    },
    "firefox_linux": {
        "user_agent": (
            "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"
        ),
        "sec_ch_ua": "",
        "sec_ch_ua_mobile": "",
        "sec_ch_ua_platform": "",
    },
    "mobile_android": {
        "user_agent": (
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
        ),
        "sec_ch_ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        "sec_ch_ua_mobile": "?1",
        "sec_ch_ua_platform": '"Android"',
    },
    "legacy_intranet": {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; WOW64; Trident/7.0; rv:11.0) like Gecko"
        ),
        "sec_ch_ua": "",
        "sec_ch_ua_mobile": "",
        "sec_ch_ua_platform": "",
    },
}

__all__ = [
    "BLOCKED_PROTOCOL_SCHEMES",
    "STRICT_INTERNAL_CSP",
    "UA_PRESETS",
    "VALID_PROTOCOL_POLICIES",
    "AsyncPreviewFaviconPool",
    "DomainUserAgentStore",
    "IdentityProfileStore",
    "ProfileManager",
    "ProtocolHandlerRegistry",
    "SiteTypographyStore",
    "TabMemoryWatermarkMonitor",
    "audit_internal_page_csp_and_xss",
    "build_text_zoom_js",
    "extract_clipboard_url_suggestion",
    "filter_open_tabs_by_domain",
    "inject_strict_csp",
    "recover_offline_tabs_from_xvm",
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _chmod_600(path: str) -> None:
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _atomic_write_bytes(path: Union[str, os.PathLike[str]], data: bytes) -> None:
    target = os.path.abspath(os.fspath(path))
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_v10_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        _chmod_600(tmp_path)
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Union[str, os.PathLike[str]], payload: Any) -> None:
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    _atomic_write_bytes(path, raw)


def _read_json_dict(path: Union[str, os.PathLike[str]]) -> Optional[Dict[str, Any]]:
    p = os.fspath(path)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _is_symlink_or_reparse(path: Path) -> bool:
    try:
        if path.is_symlink() or os.path.islink(path):
            return True
    except OSError:
        return True
    is_junction_fn = getattr(os.path, "isjunction", None)
    if callable(is_junction_fn):
        try:
            if is_junction_fn(path):
                return True
        except OSError:
            return True
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs and (attrs & _REPARSE_ATTR))


def _normalize_origin_strict(url_or_origin: str) -> str:
    raw = str(url_or_origin or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError("Invalid origin")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() in ("http", "https") and parsed.hostname:
        host = parsed.hostname.rstrip(".").lower()
        port = parsed.port
        try:
            ip = ipaddress.ip_address(host)
            if isinstance(ip, ipaddress.IPv6Address):
                host = f"[{host}]"
        except ValueError:
            pass
        if port is None or (parsed.scheme.lower() == "http" and port == 80) or (parsed.scheme.lower() == "https" and port == 443):
            return _pv9.validate_storage_origin(f"{parsed.scheme.lower()}://{host}")
        return _pv9.validate_storage_origin(f"{parsed.scheme.lower()}://{host}:{port}")
    return _pv9.validate_storage_origin(raw)


def _extract_domain_strict(domain_or_url: str) -> str:
    raw = str(domain_or_url or "").strip()
    if not raw or len(raw) > 2048 or _CTRL_RE.search(raw) or any(ch.isspace() for ch in raw):
        raise ValueError("Invalid domain or URL")
    if "://" in raw:
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError(f"Unsupported scheme: {parsed.scheme!r}")
        host = (parsed.hostname or "").rstrip(".").lower()
    else:
        cand = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        parsed = urllib.parse.urlparse(f"https://{cand}")
        host = (parsed.hostname or "").rstrip(".").lower()
    if not host or len(host) > 512 or any(ch in host for ch in ("*", "/", "\\", "@", ";", ",")):
        raise ValueError(f"Invalid hostname: {host!r}")
    return host


def _is_blocked_favicon_url(url: str) -> bool:
    if not isinstance(url, str):
        return True
    raw = url.strip()
    if not raw or len(raw) > 4096 or _CTRL_RE.search(raw) or any(ch.isspace() for ch in raw):
        return True
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return True
    if parsed.scheme.lower() not in ("http", "https"):
        return True
    if parsed.username is not None or parsed.password is not None:
        return True
    host = (parsed.hostname or "").rstrip(".").lower().strip("[]")
    if not host:
        return True
    if host in ("onion", "i2p") or host.endswith(".onion") or host.endswith(".i2p"):
        return True
    if _sec._is_private_host(host):
        return True
    return False


# ---------------------------------------------------------------------------
# #76 & #289 Strict Internal CSP Injector & XSS Auditor
# ---------------------------------------------------------------------------


def inject_strict_csp(html_doc: str) -> str:
    """Inject or replace the strict internal CSP ``<meta>`` policy in an HTML document."""
    doc = str(html_doc or "")
    meta_tag = f'<meta http-equiv="Content-Security-Policy" content="{STRICT_INTERNAL_CSP}">'
    if _META_CSP_RE.search(doc):
        return _META_CSP_RE.sub(lambda _m: meta_tag, doc, count=1)
    head_match = _HEAD_OPEN_RE.search(doc)
    if head_match:
        pos = head_match.end()
        return f"{doc[:pos]}\n{meta_tag}{doc[pos:]}"
    html_match = _HTML_OPEN_RE.search(doc)
    if html_match:
        pos = html_match.end()
        return f"{doc[:pos]}\n<head>\n{meta_tag}\n</head>{doc[pos:]}"
    doc_match = _DOCTYPE_RE.search(doc)
    if doc_match:
        pos = doc_match.end()
        return f"{doc[:pos]}\n<head>\n{meta_tag}\n</head>{doc[pos:]}"
    return f"<head>\n{meta_tag}\n</head>\n{doc}"


def _parse_csp_directives(csp_value: str) -> Dict[str, List[str]]:
    directives: Dict[str, List[str]] = {}
    for part in csp_value.split(";"):
        tokens = part.strip().split()
        if not tokens:
            continue
        name = tokens[0].lower()
        directives[name] = [t.lower() for t in tokens[1:]]
    return directives


class _InternalXssAuditParser(html.parser.HTMLParser):
    _URI_ATTRS = frozenset({"href", "src", "action", "formaction", "xlink:href", "poster", "data"})
    _ACTIVE_SUBRESOURCE_TAGS = frozenset({"script", "img", "iframe", "object", "embed", "audio", "video", "source"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.csp_values: List[str] = []
        self.issues: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map: Dict[str, str] = {}
        for k, v in attrs:
            if not k:
                continue
            kl = k.lower()
            val = v or ""
            attr_map[kl] = val
            if kl.startswith("on"):
                self.issues.append(f"inline_event_handler:{t}.{kl}")
            if kl == "srcdoc":
                self.issues.append(f"forbidden_srcdoc:{t}")
            if kl in self._URI_ATTRS:
                collapsed = re.sub(r"[\s\x00-\x1f\x7f]+", "", val).lower()
                if collapsed.startswith(("javascript:", "vbscript:", "data:text/html", "data:application/xhtml+xml", "data:image/svg+xml")):
                    self.issues.append(f"dangerous_uri:{t}.{kl}")
                elif t in self._ACTIVE_SUBRESOURCE_TAGS and collapsed.startswith(("http://", "https://", "//")):
                    self.issues.append(f"external_subresource:{t}.{kl}")
                elif t == "link" and kl == "href":
                    rel = attr_map.get("rel", "").lower()
                    if "stylesheet" in rel and collapsed.startswith(("http://", "https://", "//")):
                        self.issues.append("external_stylesheet:link.href")

        if t == "script":
            self.issues.append("forbidden_script_tag")
        elif t in ("object", "embed", "base"):
            self.issues.append(f"forbidden_tag:{t}")
        elif t == "meta":
            he = attr_map.get("http-equiv", "").strip().lower()
            if he == "content-security-policy":
                self.csp_values.append(attr_map.get("content", "").strip())


def audit_internal_page_csp_and_xss(html_doc: str, page_name: str = "") -> Dict[str, Any]:
    """Audit an internal ``xeno://`` HTML document for strict CSP and XSS hazards."""
    doc = str(html_doc or "")
    parser = _InternalXssAuditParser()
    try:
        parser.feed(doc)
        parser.close()
    except Exception as exc:
        parser.issues.append(f"parse_error:{type(exc).__name__}")

    issues: List[str] = list(parser.issues)
    has_csp = bool(parser.csp_values)
    csp_value = parser.csp_values[0] if has_csp else ""
    csp_strict = False

    if not has_csp:
        issues.append("missing_csp")
    else:
        directives = _parse_csp_directives(csp_value)
        default_src = directives.get("default-src", [])
        script_src = directives.get("script-src", [])
        strict_ok = True
        if default_src != ["'none'"]:
            issues.append("csp_default_src_not_none")
            strict_ok = False
        low_csp = csp_value.lower()
        if "'unsafe-eval'" in low_csp:
            issues.append("csp_allows_unsafe_eval")
            strict_ok = False
        if script_src:
            for tok in script_src:
                if tok in ("'unsafe-inline'", "*", "http:", "https:", "data:", "blob:"):
                    issues.append(f"csp_unsafe_script_src:{tok}")
                    strict_ok = False
        csp_strict = strict_ok

    return {
        "page_name": str(page_name or ""),
        "ok": has_csp and csp_strict and not issues,
        "has_csp": has_csp,
        "csp_strict": csp_strict,
        "csp_value": csp_value,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# #86 Bounded Async Preview/Favicon Worker Pool
# ---------------------------------------------------------------------------


def _default_favicon_fetch(url: str, timeout: float = 4.0, max_bytes: int = 262144) -> Optional[bytes]:
    if _is_blocked_favicon_url(url):
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "XENO-Browser/10.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                return None
            return bytes(data)
    except (urllib.error.URLError, OSError, ValueError):
        return None


class AsyncPreviewFaviconPool:
    """Bounded worker pool with priority queue, retry backoff, LRU cache, and private/.onion bypass (#86)."""

    def __init__(
        self,
        max_workers: int = 2,
        max_cache: int = 128,
        *,
        fetcher: Optional[Callable[[str], Optional[bytes]]] = None,
        max_retries: int = 2,
        backoff_base_s: float = 0.05,
        sleep_fn: Optional[Callable[[float], None]] = None,
    ) -> None:
        self.max_workers = max(1, int(max_workers))
        self.max_cache = max(1, int(max_cache))
        self._fetcher: Callable[[str], Optional[bytes]] = fetcher or _default_favicon_fetch
        self._max_retries = max(0, int(max_retries))
        self._backoff_base_s = max(0.0, float(backoff_base_s))
        self._sleep_fn: Callable[[float], None] = sleep_fn or time.sleep

        self._cond = threading.Condition()
        self._heap: List[Tuple[int, int, str, concurrent.futures.Future[Optional[bytes]]]] = []
        self._inflight: Dict[str, concurrent.futures.Future[Optional[bytes]]] = {}
        self._cache: collections.OrderedDict[str, bytes] = collections.OrderedDict()
        self._seq = 0
        self._stop = False
        self._blocked_private = 0
        self._hits = 0
        self._misses = 0
        self._retries = 0
        self._workers: List[threading.Thread] = []
        for idx in range(self.max_workers):
            t = threading.Thread(
                target=self._worker_loop,
                name=f"xeno-favicon-{idx}",
                daemon=True,
            )
            t.start()
            self._workers.append(t)

    def get_cached(self, url: str) -> Optional[bytes]:
        with self._cond:
            data = self._cache.get(url)
            if data is not None:
                self._cache.move_to_end(url)
            return data

    def _put_cache_locked(self, url: str, data: bytes) -> None:
        self._cache[url] = data
        self._cache.move_to_end(url)
        while len(self._cache) > self.max_cache:
            self._cache.popitem(last=False)

    def submit(self, url: str, priority: int = 10) -> concurrent.futures.Future[Optional[bytes]]:
        fut: concurrent.futures.Future[Optional[bytes]] = concurrent.futures.Future()
        if _is_blocked_favicon_url(url):
            with self._cond:
                self._blocked_private += 1
            fut.set_result(None)
            return fut

        with self._cond:
            if self._stop:
                fut.set_result(None)
                return fut
            cached = self._cache.get(url)
            if cached is not None:
                self._cache.move_to_end(url)
                self._hits += 1
                fut.set_result(cached)
                return fut
            existing = self._inflight.get(url)
            if existing is not None:
                return existing
            self._misses += 1
            self._inflight[url] = fut
            self._seq += 1
            heapq.heappush(self._heap, (int(priority), self._seq, url, fut))
            self._cond.notify()
        return fut

    def fetch_sync(self, url: str, priority: int = 0, timeout: float = 5.0) -> Optional[bytes]:
        return self.submit(url, priority=priority).result(timeout=timeout)

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._heap and not self._stop:
                    self._cond.wait()
                if self._stop and not self._heap:
                    return
                _prio, _seq, url, fut = heapq.heappop(self._heap)
                if self._stop:
                    self._inflight.pop(url, None)
                    if not fut.done():
                        fut.set_result(None)
                    continue

            result: Optional[bytes] = None
            if not _is_blocked_favicon_url(url):
                for attempt in range(self._max_retries + 1):
                    try:
                        fetched = self._fetcher(url)
                        if fetched is not None:
                            result = bytes(fetched)
                            break
                    except Exception:
                        result = None
                    if attempt < self._max_retries:
                        with self._cond:
                            if self._stop:
                                break
                            self._retries += 1
                        delay = self._backoff_base_s * (2 ** attempt)
                        if delay > 0.0:
                            self._sleep_fn(delay)

            with self._cond:
                self._inflight.pop(url, None)
                if result is not None:
                    self._put_cache_locked(url, result)
            if not fut.done():
                fut.set_result(result)

    def stats(self) -> Dict[str, Any]:
        with self._cond:
            return {
                "cache_size": len(self._cache),
                "max_cache": self.max_cache,
                "pending": len(self._heap),
                "max_workers": self.max_workers,
                "blocked_private": self._blocked_private,
                "hits": self._hits,
                "misses": self._misses,
                "retries": self._retries,
                "shutdown": self._stop,
            }

    def shutdown(self, wait: bool = True, timeout: float = 5.0) -> None:
        with self._cond:
            self._stop = True
            while self._heap:
                _prio, _seq, url, fut = heapq.heappop(self._heap)
                self._inflight.pop(url, None)
                if not fut.done():
                    fut.set_result(None)
            self._cond.notify_all()
        if wait:
            deadline = time.monotonic() + max(0.0, float(timeout))
            for t in self._workers:
                rem = max(0.0, deadline - time.monotonic())
                t.join(timeout=rem)

    def __enter__(self) -> AsyncPreviewFaviconPool:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.shutdown(wait=True)


# ---------------------------------------------------------------------------
# #205 Per-Site Text-Only Zoom & Minimum Font Floor
# ---------------------------------------------------------------------------


def _clamp_typography(text_scale: float, min_font_px: Union[int, float]) -> Tuple[float, int]:
    try:
        sc = float(text_scale)
    except (TypeError, ValueError) as exc:
        raise ValueError("text_scale must be numeric") from exc
    if not math.isfinite(sc) or sc < 0.5 or sc > 3.0:
        raise ValueError("text_scale must be between 0.5 and 3.0")
    try:
        mf = int(round(float(min_font_px)))
    except (TypeError, ValueError) as exc:
        raise ValueError("min_font_px must be numeric") from exc
    if mf < 0 or mf > 36:
        raise ValueError("min_font_px must be between 0 and 36")
    return round(sc, 3), mf


def build_text_zoom_js(text_scale: float = 1.0, min_font_px: int = 0) -> str:
    """Build idempotent JS scaling text sizes and enforcing a minimum font floor per origin (#205)."""
    scale, floor_px = _clamp_typography(text_scale, min_font_px)
    scale_json = json.dumps(scale)
    floor_json = json.dumps(floor_px)
    return (
        "(() => {\n"
        "  try {\n"
        f"    const scale = {scale_json};\n"
        f"    const minPx = {floor_json};\n"
        "    if (!document || !document.documentElement) return false;\n"
        "    const styleId = 'xeno-text-zoom-style';\n"
        "    let styleEl = document.getElementById(styleId);\n"
        "    if (scale === 1 && minPx === 0) {\n"
        "      if (styleEl && styleEl.parentNode) styleEl.parentNode.removeChild(styleEl);\n"
        "      const nodes = document.querySelectorAll('[data-xeno-base-font]');\n"
        "      for (const el of nodes) {\n"
        "        el.style.fontSize = el.getAttribute('data-xeno-orig-inline-font') || '';\n"
        "        el.removeAttribute('data-xeno-base-font');\n"
        "        el.removeAttribute('data-xeno-orig-inline-font');\n"
        "      }\n"
        "      window.__xenoTextZoom = { scale: 1, minPx: 0 };\n"
        "      return true;\n"
        "    }\n"
        "    if (!styleEl && typeof document.createElement === 'function') {\n"
        "      styleEl = document.createElement('style');\n"
        "      styleEl.id = styleId;\n"
        "      (document.head || document.documentElement).appendChild(styleEl);\n"
        "    }\n"
        "    if (styleEl) {\n"
        "      styleEl.textContent = 'html, body { -webkit-text-size-adjust: none !important; text-size-adjust: none !important; }';\n"
        "    }\n"
        "    const targets = document.querySelectorAll('body, p, span, a, li, dt, dd, td, th, label, input, textarea, button, h1, h2, h3, h4, h5, h6, code, pre, blockquote');\n"
        "    for (const el of targets) {\n"
        "      let base = parseFloat(el.getAttribute('data-xeno-base-font') || '');\n"
        "      if (!isFinite(base) || base <= 0) {\n"
        "        const cs = window.getComputedStyle(el);\n"
        "        base = parseFloat((cs && cs.fontSize) || '16');\n"
        "        if (!isFinite(base) || base <= 0) continue;\n"
        "        el.setAttribute('data-xeno-base-font', String(base));\n"
        "        el.setAttribute('data-xeno-orig-inline-font', el.style.fontSize || '');\n"
        "      }\n"
        "      const nextPx = Math.max(minPx, base * scale);\n"
        "      el.style.fontSize = nextPx.toFixed(2) + 'px';\n"
        "    }\n"
        "    window.__xenoTextZoom = { scale, minPx };\n"
        "    return true;\n"
        "  } catch (_err) { return false; }\n"
        "})()"
    )


class SiteTypographyStore:
    """Atomic per-origin store for text-only zoom scale and minimum font size floor (#205)."""

    def __init__(self, path: Union[str, os.PathLike[str]]) -> None:
        self._lock = threading.RLock()
        self.path = os.path.abspath(os.fspath(path))
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        doc = _read_json_dict(self.path)
        if not doc:
            return
        raw_sites = doc.get("sites")
        if isinstance(raw_sites, Mapping):
            for origin, cfg in raw_sites.items():
                if not isinstance(cfg, Mapping):
                    continue
                try:
                    canon = _normalize_origin_strict(str(origin))
                    sc, mf = _clamp_typography(cfg.get("text_scale", 1.0), cfg.get("min_font_px", 0))
                    self._entries[canon] = {"text_scale": sc, "min_font_px": mf}
                except ValueError:
                    continue

    def _save_locked(self) -> None:
        _atomic_write_json(self.path, {"version": 1, "sites": dict(sorted(self._entries.items()))})

    def set(self, origin: str, text_scale: float = 1.0, min_font_px: int = 0) -> Dict[str, Any]:
        canon = _normalize_origin_strict(origin)
        sc, mf = _clamp_typography(text_scale, min_font_px)
        with self._lock:
            self._entries[canon] = {"text_scale": sc, "min_font_px": mf}
            self._save_locked()
            return {"origin": canon, "text_scale": sc, "min_font_px": mf}

    def get(self, origin: str) -> Dict[str, Any]:
        try:
            canon = _normalize_origin_strict(origin)
        except ValueError:
            return {"text_scale": 1.0, "min_font_px": 0}
        with self._lock:
            cfg = self._entries.get(canon)
            return dict(cfg) if cfg is not None else {"text_scale": 1.0, "min_font_px": 0}

    def remove(self, origin: str) -> bool:
        try:
            canon = _normalize_origin_strict(origin)
        except ValueError:
            return False
        with self._lock:
            removed = self._entries.pop(canon, None) is not None
            if removed:
                self._save_locked()
            return removed

    def list_all(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in sorted(self._entries.items())}

    def build_js_for_origin(self, origin: str) -> str:
        cfg = self.get(origin)
        return build_text_zoom_js(cfg["text_scale"], cfg["min_font_px"])


# ---------------------------------------------------------------------------
# #207 Encrypted Autofill Identity Profile Store (DPAPI / PBKDF2-HMAC-CTR)
# ---------------------------------------------------------------------------


def _dpapi_protect_bytes(plaintext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("DPAPI is only available on Windows")
    import ctypes.wintypes as wt

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    windll = getattr(ctypes, "windll", None)
    if windll is None:
        raise RuntimeError("DPAPI windll unavailable")
    crypt32 = windll.crypt32
    kernel32 = windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    ent_buf = ctypes.create_string_buffer(_DPAPI_IDENTITY_ENTROPY, len(_DPAPI_IDENTITY_ENTROPY))
    in_blob = _DataBlob(len(plaintext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = _DataBlob(len(_DPAPI_IDENTITY_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DataBlob()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "XENO-Browser Identity Store",
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptProtectData failed (winerr={ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _dpapi_unprotect_bytes(ciphertext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("DPAPI is only available on Windows")
    import ctypes.wintypes as wt

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    windll = getattr(ctypes, "windll", None)
    if windll is None:
        raise RuntimeError("DPAPI windll unavailable")
    crypt32 = windll.crypt32
    kernel32 = windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    ent_buf = ctypes.create_string_buffer(_DPAPI_IDENTITY_ENTROPY, len(_DPAPI_IDENTITY_ENTROPY))
    in_blob = _DataBlob(len(ciphertext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = _DataBlob(len(_DPAPI_IDENTITY_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DataBlob()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptUnprotectData failed (winerr={ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _stream_xor_sha256(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    total = len(data)
    while pos < total:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        chunk_len = min(len(block), total - pos)
        for idx in range(chunk_len):
            out[pos + idx] = data[pos + idx] ^ block[idx]
        pos += chunk_len
        counter += 1
    return bytes(out)


def _derive_stream_keys(master: bytes, salt: bytes) -> Tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", master, salt, _PBKDF2_ITERS, dklen=64)
    return dk[:32], dk[32:]


def _pbkdf2_hmac_encrypt(master: bytes, plaintext: bytes) -> bytes:
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    enc_key, mac_key = _derive_stream_keys(master, salt)
    ct = _stream_xor_sha256(enc_key, nonce, plaintext)
    tag = hmac.new(mac_key, _IDENTITY_AAD + salt + nonce + ct, hashlib.sha256).digest()
    return salt + nonce + tag + ct


def _pbkdf2_hmac_decrypt(master: bytes, blob: bytes) -> bytes:
    if len(blob) < 64:
        raise ValueError("Corrupted identity store ciphertext")
    salt, nonce, tag, ct = blob[:16], blob[16:32], blob[32:64], blob[64:]
    enc_key, mac_key = _derive_stream_keys(master, salt)
    expected = hmac.new(mac_key, _IDENTITY_AAD + salt + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Identity store authentication tag mismatch")
    return _stream_xor_sha256(enc_key, nonce, ct)


class IdentityProfileStore:
    """Encrypted-at-rest autofill identity store (DPAPI on Windows, PBKDF2-HMAC fallback on POSIX) (#207)."""

    _FIELDS = ("label", "name", "address", "city", "postal_code", "country", "email", "phone")

    def __init__(
        self,
        path: Union[str, os.PathLike[str]],
        *,
        master_key: Optional[bytes] = None,
        use_dpapi: Optional[bool] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.path = os.path.abspath(os.fspath(path))
        self._key_path = self.path + ".key"
        self._master_key = bytes(master_key) if master_key is not None else None
        if use_dpapi is None:
            self._use_dpapi = sys.platform == "win32" and self._master_key is None
        else:
            self._use_dpapi = bool(use_dpapi)
        self._profiles: Dict[str, Dict[str, Any]] = {}
        if os.path.isfile(self.path):
            self._load()

    @property
    def backend(self) -> str:
        return "dpapi" if self._use_dpapi else "pbkdf2_hmac_ctr"

    def _get_or_create_master_key(self) -> bytes:
        if self._master_key is not None:
            return self._master_key
        if os.path.isfile(self._key_path):
            with open(self._key_path, "rb") as fh:
                raw = fh.read().strip()
            if len(raw) >= 32:
                self._master_key = raw[:32] if len(raw) == 32 else base64.b64decode(raw)
                return self._master_key
        key = secrets.token_bytes(32)
        _atomic_write_bytes(self._key_path, base64.b64encode(key))
        self._master_key = key
        return key

    def _encrypt(self, plaintext: bytes) -> Dict[str, Any]:
        if self._use_dpapi:
            ct = _dpapi_protect_bytes(plaintext)
            return {"version": 1, "backend": "dpapi", "ciphertext": base64.b64encode(ct).decode("ascii")}
        ct = _pbkdf2_hmac_encrypt(self._get_or_create_master_key(), plaintext)
        return {"version": 1, "backend": "pbkdf2_hmac_ctr", "ciphertext": base64.b64encode(ct).decode("ascii")}

    def _decrypt(self, envelope: Mapping[str, Any]) -> bytes:
        backend = str(envelope.get("backend") or "")
        b64_ct = envelope.get("ciphertext")
        if not isinstance(b64_ct, str) or not b64_ct:
            raise ValueError("Invalid encrypted identity envelope")
        blob = base64.b64decode(b64_ct.encode("ascii"))
        if backend == "dpapi":
            return _dpapi_unprotect_bytes(blob)
        if backend == "pbkdf2_hmac_ctr":
            return _pbkdf2_hmac_decrypt(self._get_or_create_master_key(), blob)
        raise ValueError(f"Unsupported identity encryption backend: {backend!r}")

    def _load(self) -> None:
        env = _read_json_dict(self.path)
        if env is None:
            raise ValueError("Corrupted identity profile store file")
        plain = self._decrypt(env)
        doc = json.loads(plain.decode("utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("profiles"), dict):
            raise ValueError("Invalid decrypted identity payload")
        self._profiles = {
            str(k): dict(v) for k, v in doc["profiles"].items() if isinstance(v, Mapping)
        }

    def _save_locked(self) -> None:
        payload = json.dumps({"version": 1, "profiles": self._profiles}, ensure_ascii=False).encode("utf-8")
        envelope = self._encrypt(payload)
        _atomic_write_json(self.path, envelope)

    def _normalize_profile(self, data: Mapping[str, Any], profile_id: Optional[str] = None) -> Dict[str, Any]:
        pid = str(profile_id or data.get("id") or uuid.uuid4().hex).strip()
        if not pid or _CTRL_RE.search(pid):
            raise ValueError("Invalid profile id")
        rec: Dict[str, Any] = {"id": pid, "updated_at": round(time.time(), 3)}
        for field in self._FIELDS:
            val = str(data.get(field) or "").strip()
            rec[field] = val[:512]
        return rec

    def add_profile(self, profile: Mapping[str, Any]) -> Dict[str, Any]:
        rec = self._normalize_profile(profile)
        with self._lock:
            self._profiles[rec["id"]] = rec
            self._save_locked()
            return copy.deepcopy(rec)

    def update_profile(self, profile_id: str, updates: Mapping[str, Any]) -> Dict[str, Any]:
        pid = str(profile_id or "").strip()
        with self._lock:
            existing = self._profiles.get(pid)
            if existing is None:
                raise KeyError(f"Profile not found: {pid!r}")
            merged = dict(existing)
            for field in self._FIELDS:
                if field in updates:
                    merged[field] = str(updates[field] or "").strip()[:512]
            merged["id"] = pid
            merged["updated_at"] = round(time.time(), 3)
            self._profiles[pid] = merged
            self._save_locked()
            return copy.deepcopy(merged)

    def get_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._profiles.get(str(profile_id or "").strip())
            return copy.deepcopy(rec) if rec is not None else None

    def delete_profile(self, profile_id: str) -> bool:
        pid = str(profile_id or "").strip()
        with self._lock:
            removed = self._profiles.pop(pid, None) is not None
            if removed:
                self._save_locked()
            return removed

    def list_profiles(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(v) for v in self._profiles.values()]


# ---------------------------------------------------------------------------
# #211 Clipboard URL Suggestion Detector
# ---------------------------------------------------------------------------


def _canonical_compare_url(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return url
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").rstrip(".").lower()
    port = parsed.port
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        netloc = host
    else:
        netloc = f"{host}:{port}"
    path = parsed.path or "/"
    query = parsed.query
    frag = parsed.fragment
    return urllib.parse.urlunparse((scheme, netloc, path, "", query, frag))


def extract_clipboard_url_suggestion(clipboard_text: str, current_url: str = "") -> Optional[str]:
    """Return a clean ``http(s)`` URL suggestion from clipboard text, or ``None`` if unsafe/duplicate (#211)."""
    if not isinstance(clipboard_text, str):
        return None
    cleaned = clipboard_text.strip()
    if not cleaned or len(cleaned) > 4096:
        return None
    if _CTRL_RE.search(cleaned) or any(ch.isspace() for ch in cleaned):
        return None
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if not parsed.hostname or any(ch in parsed.hostname for ch in ("\\", " ", "@", ";")):
        return None
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None

    # Reject URLs containing leaked API tokens, bearer strings, PEM keys, or credential query parameters.
    unquoted = urllib.parse.unquote(cleaned)
    if _sec.redact_secrets(cleaned)[1] > 0 or _sec.redact_secrets(unquoted)[1] > 0:
        return None
    for q_key, q_vals in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items():
        if q_key.strip().lower() in _SENSITIVE_QUERY_KEYS:
            if any(len(v) >= 1 for v in q_vals) or q_key.strip().lower() in (
                "password", "passwd", "pwd", "secret", "client_secret", "api_key", "apikey", "private_key",
            ):
                return None

    if current_url and isinstance(current_url, str):
        cur_clean = current_url.strip()
        if cur_clean and _canonical_compare_url(cleaned) == _canonical_compare_url(cur_clean):
            return None
    return cleaned


# ---------------------------------------------------------------------------
# #212 Per-Domain User-Agent & Client Hints Store
# ---------------------------------------------------------------------------


def _build_ua_headers(spec: Mapping[str, str]) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    ua = str(spec.get("user_agent") or "").strip()
    if ua:
        headers["User-Agent"] = ua
    for key, hdr_name in (
        ("sec_ch_ua", "Sec-CH-UA"),
        ("sec_ch_ua_mobile", "Sec-CH-UA-Mobile"),
        ("sec_ch_ua_platform", "Sec-CH-UA-Platform"),
    ):
        val = str(spec.get(key) or "").strip()
        if val:
            headers[hdr_name] = val
    return headers


class DomainUserAgentStore:
    """Atomic per-domain User-Agent and ``Sec-CH-UA`` override store (#212)."""

    def __init__(self, path: Union[str, os.PathLike[str]]) -> None:
        self._lock = threading.RLock()
        self.path = os.path.abspath(os.fspath(path))
        self._overrides: Dict[str, Dict[str, str]] = {}
        self._load()

    def _load(self) -> None:
        doc = _read_json_dict(self.path)
        if not doc:
            return
        raw = doc.get("domains")
        if isinstance(raw, Mapping):
            for dom, cfg in raw.items():
                if not isinstance(cfg, Mapping):
                    continue
                try:
                    clean_dom = _extract_domain_strict(str(dom))
                except ValueError:
                    continue
                preset = str(cfg.get("preset") or "custom")
                if preset in UA_PRESETS and preset != "default":
                    spec = dict(UA_PRESETS[preset])
                else:
                    spec = {
                        "user_agent": str(cfg.get("user_agent") or ""),
                        "sec_ch_ua": str(cfg.get("sec_ch_ua") or ""),
                        "sec_ch_ua_mobile": str(cfg.get("sec_ch_ua_mobile") or ""),
                        "sec_ch_ua_platform": str(cfg.get("sec_ch_ua_platform") or ""),
                    }
                if any(_CTRL_RE.search(v) for v in spec.values()):
                    continue
                spec["preset"] = preset
                self._overrides[clean_dom] = spec

    def _save_locked(self) -> None:
        _atomic_write_json(self.path, {"version": 1, "domains": dict(sorted(self._overrides.items()))})

    def set_preset(self, domain_or_url: str, preset: str) -> Dict[str, Any]:
        dom = _extract_domain_strict(domain_or_url)
        key = str(preset or "").strip().lower()
        if key not in UA_PRESETS:
            raise ValueError(f"Unknown UA preset: {preset!r} (valid: {', '.join(sorted(UA_PRESETS))})")
        with self._lock:
            if key == "default":
                self._overrides.pop(dom, None)
                self._save_locked()
                return {"domain": dom, "preset": "default", "user_agent": "", "headers": {}}
            spec = dict(UA_PRESETS[key])
            spec["preset"] = key
            self._overrides[dom] = spec
            self._save_locked()
            return {"domain": dom, **spec, "headers": _build_ua_headers(spec)}

    def set_custom(
        self,
        domain_or_url: str,
        user_agent: str,
        sec_ch_ua: str = "",
        sec_ch_ua_mobile: str = "",
        sec_ch_ua_platform: str = "",
    ) -> Dict[str, Any]:
        dom = _extract_domain_strict(domain_or_url)
        vals = {
            "user_agent": str(user_agent or "").strip(),
            "sec_ch_ua": str(sec_ch_ua or "").strip(),
            "sec_ch_ua_mobile": str(sec_ch_ua_mobile or "").strip(),
            "sec_ch_ua_platform": str(sec_ch_ua_platform or "").strip(),
        }
        if not vals["user_agent"]:
            raise ValueError("Custom user_agent must be non-empty")
        if any(_CTRL_RE.search(v) for v in vals.values()):
            raise ValueError("Header values must not contain control characters")
        spec = {**vals, "preset": "custom"}
        with self._lock:
            self._overrides[dom] = spec
            self._save_locked()
            return {"domain": dom, **spec, "headers": _build_ua_headers(spec)}

    def remove(self, domain_or_url: str) -> bool:
        try:
            dom = _extract_domain_strict(domain_or_url)
        except ValueError:
            return False
        with self._lock:
            removed = self._overrides.pop(dom, None) is not None
            if removed:
                self._save_locked()
            return removed

    def list_overrides(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {
                dom: {"domain": dom, **spec, "headers": _build_ua_headers(spec)}
                for dom, spec in sorted(self._overrides.items())
            }

    def get_override(self, url: str) -> Optional[Dict[str, Any]]:
        try:
            host = _extract_domain_strict(url)
        except ValueError:
            return None
        with self._lock:
            best_dom = ""
            best_spec: Optional[Dict[str, str]] = None
            for dom, spec in self._overrides.items():
                if host == dom or host.endswith("." + dom):
                    if len(dom) > len(best_dom):
                        best_dom = dom
                        best_spec = spec
            if best_spec is None or not best_spec.get("user_agent"):
                return None
            return {
                "domain": best_dom,
                "preset": best_spec.get("preset", "custom"),
                "user_agent": best_spec["user_agent"],
                "headers": _build_ua_headers(best_spec),
            }


# ---------------------------------------------------------------------------
# #215 Safe Protocol Handler Registry
# ---------------------------------------------------------------------------


def _validate_protocol_scheme(scheme: str) -> str:
    if not isinstance(scheme, str):
        raise ValueError("Scheme must be a string")
    s = scheme.strip().rstrip(":").lower()
    if not s or _CTRL_RE.search(s):
        raise ValueError(f"Invalid scheme: {scheme!r}")
    if s in BLOCKED_PROTOCOL_SCHEMES:
        raise ValueError(f"Dangerous protocol scheme blocked: {s!r}")
    if s in ("mailto", "tel") or _WEB_SCHEME_RE.match(s):
        return s
    raise ValueError(f"Unsupported protocol scheme: {scheme!r} (only mailto:, tel:, web+... allowed)")


class ProtocolHandlerRegistry:
    """Safe registry for ``mailto:``, ``tel:``, and ``web+...`` protocol handlers (#215)."""

    def __init__(self, path: Union[str, os.PathLike[str]]) -> None:
        self._lock = threading.RLock()
        self.path = os.path.abspath(os.fspath(path))
        self._handlers: Dict[str, Dict[str, str]] = {}
        self._load()

    def _load(self) -> None:
        doc = _read_json_dict(self.path)
        if not doc:
            return
        raw = doc.get("handlers")
        if isinstance(raw, Mapping):
            for scheme, cfg in raw.items():
                if not isinstance(cfg, Mapping):
                    continue
                try:
                    clean_scheme = _validate_protocol_scheme(str(scheme))
                    tpl = str(cfg.get("url_template") or "").strip()
                    origin = _normalize_origin_strict(tpl)
                    policy = str(cfg.get("policy") or "ask").strip().lower()
                    if "%s" not in tpl or policy not in VALID_PROTOCOL_POLICIES or _CTRL_RE.search(tpl):
                        continue
                    self._handlers[clean_scheme] = {
                        "scheme": clean_scheme,
                        "url_template": tpl,
                        "origin": origin,
                        "policy": policy,
                        "label": str(cfg.get("label") or clean_scheme)[:80],
                    }
                except ValueError:
                    continue

    def _save_locked(self) -> None:
        _atomic_write_json(self.path, {"version": 1, "handlers": dict(sorted(self._handlers.items()))})

    def register(
        self,
        scheme: str,
        url_template: str,
        *,
        origin: str = "",
        policy: str = "ask",
        label: str = "",
    ) -> Dict[str, Any]:
        clean_scheme = _validate_protocol_scheme(scheme)
        tpl = str(url_template or "").strip()
        if not tpl or len(tpl) > 2048 or _CTRL_RE.search(tpl) or "%s" not in tpl:
            raise ValueError("url_template must be an http(s) URL containing %s")
        parsed = urllib.parse.urlparse(tpl)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise ValueError("url_template must use http:// or https://")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("url_template must not contain userinfo")
        tpl_origin = _normalize_origin_strict(tpl)
        if origin:
            if _normalize_origin_strict(origin) != tpl_origin:
                raise ValueError("url_template must match registering origin")
        pol = str(policy or "ask").strip().lower()
        if pol not in VALID_PROTOCOL_POLICIES:
            raise ValueError(f"Invalid protocol policy: {policy!r}")

        entry = {
            "scheme": clean_scheme,
            "url_template": tpl,
            "origin": tpl_origin,
            "policy": pol,
            "label": str(label or clean_scheme).strip()[:80],
        }
        with self._lock:
            self._handlers[clean_scheme] = entry
            self._save_locked()
            return dict(entry)

    def set_policy(self, scheme: str, policy: str) -> Dict[str, Any]:
        clean_scheme = _validate_protocol_scheme(scheme)
        pol = str(policy or "").strip().lower()
        if pol not in VALID_PROTOCOL_POLICIES:
            raise ValueError(f"Invalid protocol policy: {policy!r}")
        with self._lock:
            entry = self._handlers.get(clean_scheme)
            if entry is None:
                raise KeyError(f"Protocol handler not registered: {clean_scheme!r}")
            entry["policy"] = pol
            self._save_locked()
            return dict(entry)

    def unregister(self, scheme: str) -> bool:
        clean_scheme = _validate_protocol_scheme(scheme)
        with self._lock:
            removed = self._handlers.pop(clean_scheme, None) is not None
            if removed:
                self._save_locked()
            return removed

    def resolve(self, raw_uri: str) -> Optional[Dict[str, Any]]:
        if not isinstance(raw_uri, str):
            return None
        uri = raw_uri.strip()
        if not uri or len(uri) > 4096 or _CTRL_RE.search(uri) or ":" not in uri:
            return None
        raw_scheme = uri.split(":", 1)[0].strip().lower()
        try:
            clean_scheme = _validate_protocol_scheme(raw_scheme)
        except ValueError:
            return None
        with self._lock:
            entry = self._handlers.get(clean_scheme)
            if entry is None:
                return None
            policy = entry["policy"]
            if policy == "deny":
                return None
            encoded = urllib.parse.quote(uri, safe="")
            target_url = entry["url_template"].replace("%s", encoded, 1)
            try:
                if _normalize_origin_strict(target_url) != entry["origin"]:
                    return None
            except ValueError:
                return None
            return {
                "scheme": clean_scheme,
                "uri": uri,
                "target_url": target_url,
                "origin": entry["origin"],
                "policy": policy,
                "allowed": policy == "allow",
                "requires_prompt": policy == "ask",
            }

    def list_handlers(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(v) for _k, v in sorted(self._handlers.items())]


# ---------------------------------------------------------------------------
# #218 Open-Tab Domain Switcher (Ctrl+Shift+G)
# ---------------------------------------------------------------------------


def _tab_origin_and_domain(url: str) -> Tuple[str, str]:
    raw = str(url or "").strip()
    if not raw:
        return "internal", "internal"
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return "internal", "internal"
    scheme = (parsed.scheme or "").lower()
    if scheme in ("http", "https") and parsed.hostname:
        host = parsed.hostname.rstrip(".").lower()
        try:
            origin = _normalize_origin_strict(raw)
        except ValueError:
            origin = f"{scheme}://{host}"
        return origin, host
    if scheme:
        return f"{scheme}://", scheme
    return "internal", "internal"


def filter_open_tabs_by_domain(
    tabs: Sequence[Mapping[str, Any]],
    query: str = "",
) -> List[Dict[str, Any]]:
    """Group open tabs by origin/domain and rank groups by query match score (#218)."""
    q = str(query or "").strip().lower()
    groups: Dict[str, Dict[str, Any]] = {}

    for tab in tabs:
        if not isinstance(tab, Mapping):
            continue
        url = str(tab.get("url") or "")
        title = str(tab.get("title") or "")
        origin, domain = _tab_origin_and_domain(url)
        dom_low = domain.lower()
        org_low = origin.lower()
        title_low = title.lower()
        url_low = url.lower()

        if q:
            tab_score = 0.0
            if q in title_low:
                tab_score += 30.0 if title_low.startswith(q) else 20.0
            if q in url_low:
                tab_score += 10.0
            dom_hit = q in dom_low or q in org_low
            if not dom_hit and tab_score == 0.0:
                continue
        else:
            tab_score = 1.0

        grp = groups.get(origin)
        if grp is None:
            grp_score = 0.0
            if not q:
                grp_score = 1.0
            elif dom_low == q:
                grp_score = 100.0
            elif dom_low.startswith(q):
                grp_score = 60.0
            elif q in dom_low:
                grp_score = 40.0
            elif q in org_low:
                grp_score = 25.0
            grp = {
                "origin": origin,
                "domain": domain,
                "score": grp_score,
                "tabs": [],
            }
            groups[origin] = grp
        grp["tabs"].append(dict(tab))
        if q:
            grp["score"] += tab_score

    out: List[Dict[str, Any]] = []
    for grp in groups.values():
        tab_list = grp["tabs"]
        out.append({
            "origin": grp["origin"],
            "domain": grp["domain"],
            "count": len(tab_list),
            "score": round(float(grp["score"]), 2),
            "tabs": tab_list,
        })
    out.sort(key=lambda g: (-float(g["score"]), -int(g["count"]), str(g["domain"])))
    return out


# ---------------------------------------------------------------------------
# #219 Per-Tab Memory Watermark Monitor
# ---------------------------------------------------------------------------


class TabMemoryWatermarkMonitor:
    """Monitors per-tab RSS memory (MB) and emits ok/warn/critical alerts + sleep recommendations (#219)."""

    def __init__(self, warn_mb: float = 250.0, crit_mb: float = 500.0) -> None:
        warn = float(warn_mb)
        crit = float(crit_mb)
        if not (math.isfinite(warn) and math.isfinite(crit) and 0.0 < warn < crit):
            raise ValueError("Watermarks must satisfy 0 < warn_mb < crit_mb")
        self.warn_mb = warn
        self.crit_mb = crit

    def evaluate(
        self,
        tab_rss_map: Mapping[str, float],
        *,
        exempt_tabs: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        exempt = {str(t) for t in exempt_tabs} if exempt_tabs else set()
        tabs_out: Dict[str, Dict[str, Any]] = {}
        alerts: List[Dict[str, Any]] = []
        sleep_recs: List[Tuple[float, str]] = []
        counts = {"ok": 0, "warn": 0, "critical": 0}
        total_mb = 0.0

        for tab_id, raw_mb in tab_rss_map.items():
            tid = str(tab_id)
            try:
                mb = float(raw_mb)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(mb) or mb < 0.0:
                continue
            total_mb += mb
            is_exempt = tid in exempt
            if mb >= self.crit_mb:
                level = "critical"
                action = "notify_only" if is_exempt else "sleep_now"
                rec = not is_exempt
            elif mb >= self.warn_mb:
                level = "warn"
                action = "monitor" if is_exempt else "sleep_candidate"
                rec = not is_exempt
            else:
                level = "ok"
                action = "none"
                rec = False

            counts[level] += 1
            entry = {
                "tab_id": tid,
                "rss_mb": round(mb, 2),
                "level": level,
                "exempt": is_exempt,
                "sleep_recommended": rec,
                "action": action,
            }
            tabs_out[tid] = entry
            if level != "ok":
                alerts.append(entry)
                if rec:
                    sleep_recs.append((mb, tid))

        alerts.sort(key=lambda a: (-float(a["rss_mb"]), str(a["tab_id"])))
        sleep_recs.sort(key=lambda pair: (-pair[0], pair[1]))
        return {
            "warn_mb": self.warn_mb,
            "crit_mb": self.crit_mb,
            "total_mb": round(total_mb, 2),
            "tabs": tabs_out,
            "alerts": alerts,
            "sleep_recommendations": [tid for _mb, tid in sleep_recs],
            "counts": counts,
        }


# ---------------------------------------------------------------------------
# #220 Offline Tab Recovery from XVMMmapVault
# ---------------------------------------------------------------------------


def recover_offline_tabs_from_xvm(urls: Sequence[str], vault: Any) -> Dict[str, Any]:
    """Resolve cached offline tab entries from an ``XVMMmapVault`` instance at startup (#220)."""
    recovered: List[Dict[str, Any]] = []
    missing: List[str] = []
    errors: List[str] = []
    seen: set[str] = set()

    for raw_url in urls:
        if not isinstance(raw_url, str):
            continue
        url = raw_url.strip()
        if not url or url in seen:
            continue
        seen.add(url)
        if vault is None:
            missing.append(url)
            continue
        try:
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
                missing.append(url)
                continue
        except ValueError:
            missing.append(url)
            continue

        try:
            entry = vault.get(url)
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
            missing.append(url)
            continue

        if not entry or not isinstance(entry, tuple) or len(entry) != 4:
            missing.append(url)
            continue
        raw_bytes, _comp_bytes, raw_size, sha256_hex = entry
        text = raw_bytes.decode("utf-8", errors="replace") if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes)
        title = url
        data: Any = text
        stripped = text.lstrip()
        if stripped.startswith("{"):
            try:
                parsed_json = json.loads(text)
                if isinstance(parsed_json, dict):
                    data = parsed_json
                    title = str(parsed_json.get("title") or url)
            except (json.JSONDecodeError, ValueError):
                pass
        recovered.append({
            "url": url,
            "title": title,
            "raw_bytes": int(raw_size),
            "sha256": str(sha256_hex),
            "offline_source": "xvm-mmap",
            "data": data,
        })

    return {"recovered": recovered, "missing": missing, "errors": errors}


# ---------------------------------------------------------------------------
# #98 Multi-Profile Manager
# ---------------------------------------------------------------------------


class ProfileManager:
    """Manages isolated browser profiles under ``root_dir`` with strict slug validation (#98)."""

    DEFAULT_PROFILE = "default"

    def __init__(self, root_dir: Union[str, os.PathLike[str]]) -> None:
        raw = Path(os.fspath(root_dir))
        if _CTRL_RE.search(str(raw)):
            raise ValueError("root_dir contains control characters")
        self._root_dir = raw.resolve(strict=False)
        self._lock = threading.RLock()
        self._ensure_profile_meta(self.DEFAULT_PROFILE, "Default")

    @property
    def root_dir(self) -> Path:
        return self._root_dir

    def _validate_slug(self, slug: str) -> str:
        if not isinstance(slug, str) or not _PROFILE_SLUG_RE.fullmatch(slug):
            raise ValueError(f"Invalid profile slug: {slug!r} (expected ^[a-z0-9][a-z0-9_-]{{0,31}}$)")
        if slug in _WINDOWS_RESERVED_NAMES:
            raise ValueError(f"Reserved profile slug rejected: {slug!r}")
        return slug

    def _safe_profile_path(self, slug: str) -> Path:
        clean = self._validate_slug(slug)
        candidate = self._root_dir / clean
        if _is_symlink_or_reparse(candidate):
            raise ValueError(f"Refusing symlink or reparse point profile path: {candidate}")
        resolved = candidate.resolve(strict=False)
        if resolved.parent != self._root_dir or resolved.name != clean:
            raise ValueError(f"Profile path escapes root_dir: {slug!r}")
        return resolved

    def _ensure_profile_meta(self, slug: str, display_name: str = "") -> Path:
        pdir = self._safe_profile_path(slug)
        pdir.mkdir(parents=True, exist_ok=True)
        meta_path = pdir / "profile.json"
        if not meta_path.is_file():
            _atomic_write_json(meta_path, {
                "slug": slug,
                "name": (display_name or slug).strip()[:80],
                "created_at": round(time.time(), 3),
                "is_default": slug == self.DEFAULT_PROFILE,
            })
        return pdir

    def list_profiles(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._ensure_profile_meta(self.DEFAULT_PROFILE, "Default")
            profiles: List[Dict[str, Any]] = []
            if not self._root_dir.is_dir():
                return profiles
            for child in self._root_dir.iterdir():
                if _is_symlink_or_reparse(child) or not child.is_dir():
                    continue
                if not _PROFILE_SLUG_RE.fullmatch(child.name) or child.name in _WINDOWS_RESERVED_NAMES:
                    continue
                meta = _read_json_dict(child / "profile.json") or {}
                profiles.append({
                    "slug": child.name,
                    "name": str(meta.get("name") or child.name),
                    "path": str(child),
                    "is_default": child.name == self.DEFAULT_PROFILE,
                    "created_at": meta.get("created_at"),
                })
            profiles.sort(key=lambda p: (0 if p["is_default"] else 1, str(p["slug"])))
            return profiles

    def create_profile(self, slug: str, display_name: str = "") -> Path:
        clean = self._validate_slug(slug)
        with self._lock:
            pdir = self._safe_profile_path(clean)
            if pdir.exists():
                raise FileExistsError(f"Profile already exists: {clean!r}")
            return self._ensure_profile_meta(clean, display_name or clean)

    def get_profile_dir(self, slug: str) -> Path:
        clean = self._validate_slug(slug)
        with self._lock:
            if clean == self.DEFAULT_PROFILE:
                return self._ensure_profile_meta(clean, "Default")
            pdir = self._safe_profile_path(clean)
            if not pdir.is_dir():
                raise FileNotFoundError(f"Profile does not exist: {clean!r}")
            return pdir

    def delete_profile(self, slug: str) -> bool:
        clean = self._validate_slug(slug)
        if clean == self.DEFAULT_PROFILE:
            raise ValueError("Refusing to delete the default profile")
        with self._lock:
            pdir = self._safe_profile_path(clean)
            if not pdir.exists():
                raise FileNotFoundError(f"Profile does not exist: {clean!r}")
            if _is_symlink_or_reparse(pdir) or pdir.parent != self._root_dir:
                raise ValueError(f"Refusing unsafe profile deletion: {clean!r}")
            shutil.rmtree(pdir)
            return True
