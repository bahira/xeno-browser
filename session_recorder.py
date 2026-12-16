#!/usr/bin/env python3
"""
XENO-Browser v2.1 — Session Telemetry & Bug Anomaly Recorder.

Logs every navigation across diverse web formats (HTML5/SSR, SPA/JS, OAuth/Login,
JSON API, Media/Video, Plain Text) into structured JSONL files under logs/sessions/,
detects real compatibility issues (X-Frame-Options, CSP frame-ancestors, JS-gated
OAuth/Google login, empty SPA shells, slow fetches), and exposes session analytics.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional

AUTH_DOMAINS = (
    "accounts.google.com",
    "mail.google.com",
    "myaccount.google.com",
    "drive.google.com",
    "docs.google.com",
    "login.microsoftonline.com",
    "login.live.com",
    "github.com/login",
    "github.com/session",
    "discord.com/login",
    "x.com/i/flow/login",
    "auth.",
    "sso.",
    "oauth",
)


def classify_site_format(
    url: str,
    content_type: str,
    raw_html_bytes: int,
    blocks_total: int,
    media_count: int,
    x_frame_options: str = "",
    csp: str = "",
) -> Dict[str, Any]:
    low_url = url.lower()
    low_ct = (content_type or "").lower()
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()

    is_auth = any(tok in low_url for tok in AUTH_DOMAINS) or "signin" in low_url or "login" in low_url
    if "application/json" in low_ct:
        fmt = "json_api"
    elif "text/plain" in low_ct or "text/markdown" in low_ct:
        fmt = "plain_text"
    elif "youtube.com" in host or "youtu.be" in host or "vimeo.com" in host:
        fmt = "media_video_spa"
    elif is_auth:
        fmt = "oauth_login"
    elif blocks_total <= 3 and raw_html_bytes > 8000:
        fmt = "spa_js_heavy"
    else:
        fmt = "html_ssr"

    xfo_low = (x_frame_options or "").lower()
    csp_low = (csp or "").lower()
    iframe_blocked = (
        "deny" in xfo_low
        or "sameorigin" in xfo_low
        or "frame-ancestors 'none'" in csp_low
        or "frame-ancestors 'self'" in csp_low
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
    def __init__(self, logs_dir: str) -> None:
        self.logs_dir = logs_dir
        os.makedirs(self.logs_dir, exist_ok=True)
        self.session_id = time.strftime("%Y%m%d_%H%M%S")
        self.log_path = os.path.join(self.logs_dir, f"session_{self.session_id}.jsonl")
        self._lock = threading.Lock()
        self._events: List[Dict[str, Any]] = []

    def record(self, event: Dict[str, Any]) -> Dict[str, Any]:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "session_id": self.session_id,
            **event,
        }
        with self._lock:
            self._events.append(entry)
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
            "total_events": len(ev),
            "by_format": by_format,
            "total_anomalies": total_anomalies,
            "anomaly_counts": anomaly_counts,
            "recent": ev[-25:],
        }
