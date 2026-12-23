#!/usr/bin/env python3
"""
XENO-Browser v2.1 — Session Telemetry & Bug Anomaly Recorder.

Logs every navigation across diverse web formats (HTML5/SSR, SPA/JS, OAuth/Login,
JSON API, Media/Video, Plain Text) into structured JSONL files under logs/sessions/,
redacts sensitive query parameters and URL userinfo, supports ephemeral in-memory
mode, detects compatibility issues, and exposes session analytics.
"""

from __future__ import annotations

import collections
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from typing import Any, Deque, Dict, List

AUTH_HOST_EXACT = (
    "accounts.google.com",
    "mail.google.com",
    "myaccount.google.com",
    "drive.google.com",
    "docs.google.com",
    "login.microsoftonline.com",
    "login.live.com",
)
AUTH_HOST_PREFIXES = ("auth.", "sso.")
AUTH_HOST_PATHS = (
    ("github.com", "/login"),
    ("github.com", "/session"),
    ("discord.com", "/login"),
    ("x.com", "/i/flow/login"),
)
_AUTH_WORD_RE = re.compile(r"(?:^|[/?&._\-])(?:oauth2?|login|signin|sign-in)(?:$|[/?&._\-])", re.IGNORECASE)
_FRAME_ANCESTORS_RE = re.compile(r"frame-ancestors\s+(?:'none'|'self')", re.IGNORECASE)

SENSITIVE_QUERY_KEYS = frozenset({
    "code",
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "client_secret",
    "session",
    "sessionid",
    "sid",
    "csrf",
    "state",
    "nonce",
    "authorization",
    "jwt",
    "oauth_token",
    "samlresponse",
    "api_key",
    "key",
    "secret",
    "password",
    "auth",
    "sig",
    "signature",
})


def _redact_kv_pairs(raw: str) -> str:
    redacted_parts: List[str] = []
    for item in raw.split("&"):
        if "=" in item:
            k, v = item.split("=", 1)
            k_dec = urllib.parse.unquote_plus(k).lower()
            if k_dec in SENSITIVE_QUERY_KEYS:
                redacted_parts.append(f"{k}=REDACTED")
            else:
                redacted_parts.append(f"{k}={v}")
        else:
            redacted_parts.append(item)
    return "&".join(redacted_parts)


def redact_url(url: str) -> str:
    """Strip userinfo and redact sensitive query and fragment parameters from a URL for safe logging."""
    if not isinstance(url, str) or not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return "<invalid-url>"
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        netloc = f"[{host}]"
    else:
        netloc = host
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    if not netloc:
        netloc = parsed.netloc
        if "@" in netloc:
            netloc = netloc.rsplit("@", 1)[1]

    query = _redact_kv_pairs(parsed.query) if parsed.query else parsed.query
    fragment = parsed.fragment
    if fragment:
        if "?" in fragment:
            frag_prefix, frag_q = fragment.split("?", 1)
            fragment = f"{frag_prefix}?{_redact_kv_pairs(frag_q)}"
        elif "=" in fragment:
            fragment = _redact_kv_pairs(fragment)

    return urllib.parse.urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, query, fragment))


def classify_site_format(
    url: str,
    content_type: str,
    raw_html_bytes: int,
    blocks_total: int,
    media_count: int,
    x_frame_options: str = "",
    csp: str = "",
) -> Dict[str, Any]:
    low_ct = (content_type or "").lower()
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").rstrip(".").lower()
        path = (parsed.path or "").lower()
        query = (parsed.query or "").lower()
    except ValueError:
        host, path, query = "", "", ""

    is_auth = (
        host in AUTH_HOST_EXACT
        or any(host.startswith(pref) for pref in AUTH_HOST_PREFIXES)
        or any((host == h or host.endswith("." + h)) and path.startswith(p) for h, p in AUTH_HOST_PATHS)
        or bool(_AUTH_WORD_RE.search(f"{host}{path}?{query}" if query else f"{host}{path}"))
    )
    if "application/json" in low_ct:
        fmt = "json_api"
    elif "text/plain" in low_ct or "text/markdown" in low_ct:
        fmt = "plain_text"
    elif (
        host in ("youtube.com", "youtu.be", "vimeo.com")
        or host.endswith((".youtube.com", ".vimeo.com"))
    ):
        fmt = "media_video_spa"
    elif is_auth:
        fmt = "oauth_login"
    elif blocks_total <= 3 and raw_html_bytes > 8000:
        fmt = "spa_js_heavy"
    else:
        fmt = "html_ssr"

    xfo_low = (x_frame_options or "").lower()
    iframe_blocked = (
        "deny" in xfo_low
        or "sameorigin" in xfo_low
        or bool(_FRAME_ANCESTORS_RE.search(csp or ""))
    )

    anomalies: List[Dict[str, str]] = []
    if is_auth:
        anomalies.append({
            "code": "OAUTH_REQUIRES_LIVE_WEBVIEW",
            "severity": "high",
            "detail": "OAuth/Login flows require cookies, JS & passkeys — use Native Live WebView2 tab (persistent profile) instead of Reader mode.",
        })
    if iframe_blocked:
        anomalies.append({
            "code": "IFRAME_BLOCKED_BY_HEADER",
            "severity": "medium",
            "detail": f"Site sends X-Frame-Options='{x_frame_options}' or CSP frame-ancestors; cannot render inside HTML <iframe> — use Native WebView2 window.",
        })
    if fmt == "spa_js_heavy":
        anomalies.append({
            "code": "SPA_JS_SHELL_LOW_TEXT",
            "severity": "high",
            "detail": f"Raw HTML is {raw_html_bytes // 1024} KB but only {blocks_total} text blocks extracted (client-side JS hydration required).",
        })
    if blocks_total == 0 and media_count == 0:
        anomalies.append({
            "code": "EMPTY_EXTRACTION",
            "severity": "high",
            "detail": "Zero semantic blocks and zero media items extracted in Reader mode.",
        })

    return {
        "format": fmt,
        "domain": host,
        "iframe_blocked": iframe_blocked,
        "requires_live_webview": bool(is_auth or fmt == "spa_js_heavy" or (blocks_total == 0 and media_count == 0)),
        "anomalies": anomalies,
    }


class SessionRecorder:
    def __init__(self, logs_dir: str, *, ephemeral: bool = False) -> None:
        self.logs_dir = logs_dir
        self.ephemeral = bool(ephemeral)
        if not self.ephemeral:
            os.makedirs(self.logs_dir, exist_ok=True)
        self.session_id = f"{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}"
        self.log_path = "" if self.ephemeral else os.path.join(self.logs_dir, f"session_{self.session_id}.jsonl")
        self._lock = threading.Lock()
        self._events: Deque[Dict[str, Any]] = collections.deque(maxlen=500)

    def record(self, event: Dict[str, Any]) -> Dict[str, Any]:
        safe_event = dict(event)
        for key in ("url", "referer", "referrer"):
            if key in safe_event and isinstance(safe_event[key], str):
                safe_event[key] = redact_url(safe_event[key])
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "session_id": self.session_id,
            **safe_event,
        }
        with self._lock:
            self._events.append(entry)
            if not self.ephemeral and self.log_path:
                with open(self.log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def get_events(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._events)

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            ev = list(self._events)
        by_format: Dict[str, int] = {}
        anomaly_counts: Dict[str, int] = {}
        total_anomalies = 0
        for e in ev:
            fmt = e.get("format", "unknown")
            by_format[fmt] = by_format.get(fmt, 0) + 1
            for a in e.get("anomalies", []):
                code = a.get("code", "UNKNOWN")
                anomaly_counts[code] = anomaly_counts.get(code, 0) + 1
                total_anomalies += 1
        return {
            "session_id": self.session_id,
            "log_path": self.log_path,
            "ephemeral": self.ephemeral,
            "total_events": len(ev),
            "by_format": by_format,
            "total_anomalies": total_anomalies,
            "anomaly_counts": anomaly_counts,
            "recent": ev[-25:],
        }
