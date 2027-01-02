#!/usr/bin/env python3
"""Pure-Python dialog formatters and builders extracted from xeno_native_host.py (#81).

Zero WinForms/GUI side effects on import so this module is safe to import on
headless Linux CI, unit tests, and Wave 2 host integration alike.

Includes:
  - Extracted pure-Python formatters/builders from ``xeno_native_host.py``
    (offline error page, shortcuts cheat-sheet, downloads, history, bookmarks,
    settings summary, site info text, tab badge, zoom badge).
  - New v9.0 HTML & text dialog formatters (CSP-locked, XSS-escaped):
      * Site storage inspection/purge report (#69)
      * TLS certificate inspector report (#71)
      * Privacy toggles summary (#265 / #273 / #277)
      * Diagnostics & GDI/USER handle summary (#285)
      * Integrity verification report (#278)
  - New v10.0 HTML & text dialog formatters (strict CSP, XSS-escaped):
      * Process memory budget report (#83)
      * Cold-start timing report (#84)
      * Crash dump ring-buffer viewer (#90)
      * Unified knowledge search results (#297)
      * Profiles summary (#98)
      * Domain switcher quick list (#218)
"""

from __future__ import annotations

import html
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "CSP_HEADER_VALUE",
    "DEFAULT_HOST_SHORTCUTS",
    "safe_byte_count",
    "download_progress_pct",
    "format_download_row",
    "format_downloads_table_text",
    "format_history_row",
    "format_history_table_text",
    "format_bookmarks_table_text",
    "format_settings_summary_text",
    "format_shortcuts_help_text",
    "format_site_info_text",
    "format_tab_badge",
    "format_zoom_badge",
    "build_offline_error_html",
    "format_site_storage_report_text",
    "format_site_storage_report_html",
    "format_tls_certificate_report_text",
    "format_tls_certificate_report_html",
    "format_privacy_toggles_text",
    "format_privacy_toggles_html",
    "format_diagnostics_gui_summary_text",
    "format_diagnostics_gui_summary_html",
    "format_integrity_report_text",
    "format_integrity_report_html",
    "format_memory_budget_text",
    "format_memory_budget_html",
    "format_cold_start_text",
    "format_cold_start_html",
    "format_crash_dumps_text",
    "format_crash_dumps_html",
    "format_unified_search_text",
    "format_unified_search_html",
    "format_profiles_summary_text",
    "format_profiles_summary_html",
    "format_domain_switcher_text",
]

CSP_HEADER_VALUE = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"
)

DEFAULT_HOST_SHORTCUTS: Tuple[Tuple[str, str], ...] = (
    ("Ctrl+Shift+D", "Toggle Force-Dark mode for current site"),
    ("Ctrl+Shift+R", "Open Reading List"),
    ("Ctrl+Shift+E", "Open Per-Domain Scratchpad Notes"),
    ("Shift+Esc", "Open Tab Task Manager & Duplicates"),
    ("Ctrl+Shift+S", "Capture Page Screenshot (PNG)"),
    ("Ctrl+Shift+O", "Open Bookmark Folders Manager"),
    ("Ctrl+Shift+V", "Paste-and-Go in Omnibox"),
    ("Ctrl+/", "Show this Keyboard Shortcuts Cheat-Sheet"),
)

_BASE_CSS = (
    "body{background:#06070a;color:#ece6da;font-family:'Segoe UI',system-ui,sans-serif;"
    "margin:0;padding:24px;line-height:1.45}"
    "h1{color:#d4af6a;font-size:20px;font-weight:600;margin:0 0 14px}"
    "h2{color:#d4af6a;font-size:14px;font-weight:600;margin:18px 0 8px;text-transform:uppercase;letter-spacing:.05em}"
    ".card{background:#101218;border:1px solid #232734;border-radius:8px;padding:16px;margin-bottom:14px}"
    ".meta{color:#9aa1b2;font-size:12px;margin-bottom:12px}"
    "table{width:100%;border-collapse:collapse;font-size:13px}"
    "th,td{text-align:left;padding:7px 10px;border-bottom:1px solid #1e2230;vertical-align:top}"
    "th{color:#9aa1b2;font-weight:500;width:30%}"
    "code{font-family:Consolas,'Cascadia Mono',monospace;color:#38bdf8;word-break:break-word}"
    ".badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600}"
    ".ok{background:#0f2f24;color:#46d39a;border:1px solid #1f5f46}"
    ".warn{background:#33240b;color:#f59e0b;border:1px solid #6b4c14}"
    ".err{background:#351215;color:#f87171;border:1px solid #6e2328}"
    ".muted{background:#1b1f2a;color:#9aa1b2;border:1px solid #2c3242}"
    "ul{margin:6px 0 0;padding-left:18px}li{margin:3px 0}"
)


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _is_safe_http_url(raw_url: str) -> bool:
    stripped = str(raw_url or "").strip()
    if not stripped or any(ord(ch) < 32 or ord(ch) == 127 for ch in stripped):
        return False
    return stripped.lower().startswith(("http://", "https://"))


def _wrap_html(title: str, body: str) -> str:
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{CSP_HEADER_VALUE}">'
        f"<title>{_esc(title)}</title>"
        f"<style>{_BASE_CSS}</style></head><body>{body}</body></html>"
    )


def _format_bytes(count: int) -> str:
    n = max(0, int(count))
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024.0:.1f} KiB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024.0 * 1024.0):.2f} MiB"
    return f"{n / (1024.0 * 1024.0 * 1024.0):.2f} GiB"


def _flatten_dn(value: Any) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, str):
        return value.strip() or "N/A"
    if isinstance(value, Mapping):
        parts = [f"{k}={v}" for k, v in value.items() if str(v or "").strip()]
        return ", ".join(parts) if parts else "N/A"
    if isinstance(value, (list, tuple)):
        parts = []
        for item in value:
            if isinstance(item, (list, tuple)):
                if len(item) == 2 and isinstance(item[0], str):
                    parts.append(f"{item[0]}={item[1]}")
                else:
                    nested = _flatten_dn(item)
                    if nested != "N/A":
                        parts.append(nested)
            else:
                text = str(item).strip()
                if text:
                    parts.append(text)
        return ", ".join(parts) if parts else "N/A"
    return str(value).strip() or "N/A"


def _entry_list(value: Any) -> List[str]:
    if isinstance(value, Mapping):
        return [str(k) for k in value.keys()]
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    return []


def _entry_count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(value))
    if isinstance(value, Mapping):
        if "count" in value and isinstance(value["count"], (int, float)) and not isinstance(value["count"], bool):
            return max(0, int(value["count"]))
        if "keys" in value and isinstance(value["keys"], (list, tuple)):
            return len(value["keys"])
        return len(value)
    if isinstance(value, (list, tuple, set)):
        return len(value)
    if isinstance(value, str) and value.strip():
        return len([p for p in value.split(";") if p.strip()])
    return 0


def _entry_bytes(value: Any) -> Optional[int]:
    if isinstance(value, Mapping) and "bytes" in value:
        return safe_byte_count(value.get("bytes"))
    return None


def safe_byte_count(val: Any) -> int:
    """Convert potentially None/invalid WebView2 byte counters to a non-negative int."""
    if val is None or isinstance(val, bool):
        return 0
    try:
        n = int(float(val))
    except (TypeError, ValueError, OverflowError):
        return 0
    return n if n > 0 else 0


def download_progress_pct(bytes_received: Any, bytes_total: Any) -> Optional[int]:
    """Return clamped 0..100 integer progress percentage, or None when total is unknown."""
    total = safe_byte_count(bytes_total)
    if total <= 0:
        return None
    recv = safe_byte_count(bytes_received)
    return max(0, min(100, int((recv * 100) // total)))


def format_download_row(entry: Mapping[str, Any]) -> str:
    """Format a download store record for display in the Downloads dialog."""
    state = str(entry.get("state") or "")[:11]
    recv = safe_byte_count(entry.get("bytes_received"))
    total = safe_byte_count(entry.get("bytes_total"))
    pct = download_progress_pct(recv, total)
    pct_str = f"{pct:3d}%" if pct is not None else " --%"
    mb = float(recv) / (1024.0 * 1024.0)
    tot_mb = float(total) / (1024.0 * 1024.0)
    path = str(entry.get("path") or "")
    return f"{state:<11} {pct_str}  {mb:6.1f}/{tot_mb:6.1f} MB  {path}"


def format_downloads_table_text(entries: Sequence[Mapping[str, Any]]) -> str:
    """Format a list of download entries for plain-text display."""
    if not entries:
        return "No downloads recorded."
    return "\n".join(format_download_row(entry) for entry in entries)


def format_history_row(entry: Mapping[str, Any]) -> str:
    """Format a single history entry for display in the History dialog."""
    raw_ts = entry.get("ts")
    try:
        ts_int = int(raw_ts) if raw_ts is not None and not isinstance(raw_ts, bool) else 0
        ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts_int))
    except (TypeError, ValueError, OSError, OverflowError):
        ts = "?"
    title = str(entry.get("title") or "")[:48]
    url = str(entry.get("url") or "")[:70]
    return f"{ts}  {title:<48}  {url}"


def format_history_table_text(entries: Sequence[Mapping[str, Any]]) -> str:
    """Format history rows for plain-text display."""
    if not entries:
        return "No history entries found."
    return "\n".join(format_history_row(entry) for entry in entries)


def format_bookmarks_table_text(bookmarks: Sequence[Mapping[str, Any]]) -> str:
    """Format bookmarks into a clean plain-text table."""
    if not bookmarks:
        return "No bookmarks saved."
    lines: List[str] = []
    for bm in bookmarks:
        folder = str(bm.get("folder") or "").strip()
        title = str(bm.get("title") or bm.get("url") or "Untitled").strip()[:48]
        url = str(bm.get("url") or "").strip()
        prefix = f"[{folder}] " if folder else ""
        lines.append(f"{prefix}{title:<48}  {url}")
    return "\n".join(lines)


def format_settings_summary_text(prefs: Mapping[str, Any]) -> str:
    """Build a concise plain-text summary of active host preferences."""
    custom_ws = prefs.get("custom_workspaces")
    ws_count = len(custom_ws) if isinstance(custom_ws, (list, tuple)) else 0
    dark_origins = prefs.get("force_dark_origins")
    dark_count = len(dark_origins) if isinstance(dark_origins, (list, tuple)) else 0
    lines = [
        "=== XENO SETTINGS SUMMARY ===",
        f"  Active workspace:       {prefs.get('active_workspace', 'perso')}",
        f"  Custom workspaces:      {ws_count}",
        f"  Auto-sleep (min):       {prefs.get('auto_sleep_minutes', 10)}",
        f"  DoH preset:             {prefs.get('doh_preset', 'off')}",
        f"  Strip tracking params:  {'ON' if prefs.get('strip_tracking_params', True) else 'OFF'}",
        f"  Mute background tabs:   {'ON' if prefs.get('mute_background_tabs', False) else 'OFF'}",
        f"  Fingerprint guard:      {'ON' if prefs.get('fingerprint_guard', False) else 'OFF'}",
        f"  Cookie auto-reject:     {'ON' if prefs.get('cookie_auto_reject', True) else 'OFF'}",
        f"  Sidebar visible:        {'ON' if prefs.get('sidebar_visible', True) else 'OFF'}",
        f"  Top tabs visible:       {'ON' if prefs.get('top_tabs_visible', True) else 'OFF'}",
        f"  Force-dark origins:     {dark_count}",
    ]
    return "\n".join(lines)


def format_shortcuts_help_text(
    catalog: Sequence[Mapping[str, Any]] = (),
    extra_sections: Optional[Sequence[Tuple[str, Sequence[Tuple[str, str]]]]] = None,
    *,
    line_sep: str = "\r\n",
) -> str:
    """Format keyboard shortcuts catalog plus integrated host shortcuts."""
    lines_out: List[str] = []
    for cat in catalog:
        lines_out.append(f"=== {str(cat.get('category') or '').upper()} ===")
        for item in cat.get("items") or []:
            keys = str(item.get("keys") or "")
            action = str(item.get("action") or "")
            lines_out.append(f"  {keys:<22}  {action}")
        lines_out.append("")
    sections: Sequence[Tuple[str, Sequence[Tuple[str, str]]]] = (
        extra_sections
        if extra_sections is not None
        else (("V8.0 INTEGRATED HOST", DEFAULT_HOST_SHORTCUTS),)
    )
    for sec_title, items in sections:
        lines_out.append(f"=== {str(sec_title).upper()} ===")
        for keys, act_desc in items:
            lines_out.append(f"  {str(keys):<22}  {act_desc}")
        lines_out.append("")
    return line_sep.join(lines_out).rstrip("\r\n")


def format_site_info_text(
    info: Mapping[str, Any],
    sec_audit: Optional[Mapping[str, Any]] = None,
    *,
    shield_blocked_total: int = 0,
    tracker_stripped_total: int = 0,
) -> str:
    """Format Site Info & Shield stats for display inside the Site Info dialog."""
    audit = sec_audit or {}
    raw_hdr = audit.get("headers")
    raw_homo = audit.get("homograph")
    hdr_audit: Mapping[str, Any] = raw_hdr if isinstance(raw_hdr, Mapping) else {}
    homo_audit: Mapping[str, Any] = raw_homo if isinstance(raw_homo, Mapping) else {}
    hdr_note = ""
    if homo_audit.get("suspicious"):
        hdr_note = f"\nIDN SPOOF RISK: {homo_audit.get('warning') or homo_audit.get('display_host') or ''}"
    elif homo_audit.get("punycode"):
        hdr_note = f"\nPunycode: {homo_audit.get('display_host') or ''}"
    elif hdr_audit.get("findings"):
        findings = hdr_audit.get("findings")
        if isinstance(findings, (list, tuple)) and findings:
            hdr_note = f"\n- {str(findings[0])[:64]}"
    zoom_val = float(info.get("zoom") or 1.0)
    gpc_label = "Sec-GPC: 1" if info.get("gpc_enabled", True) else "Off"
    return (
        f"Ads/trackers blocked (site): {int(info.get('blocked_count') or 0)}  (total: {int(shield_blocked_total)})\n"
        f"Tracking params stripped (site): {int(info.get('tracker_stripped') or 0)}  (total: {int(tracker_stripped_total)})\n"
        f"Global Privacy Control: {gpc_label}   |   Zoom: {int(round(zoom_val * 100))}%"
        f"{hdr_note}"
    )


def format_tab_badge(private: bool = False, muted: bool = False, pinned: bool = False) -> str:
    """Compose tab indicator badges so pinned, private, and muted never hide each other."""
    parts: List[str] = []
    if pinned:
        parts.append("📌")
    if private:
        parts.append("🕶")
    if muted:
        parts.append("🔇")
    return (" " + " ".join(parts) + " ") if parts else " "


def format_zoom_badge(zoom: float) -> str:
    """Return a compact omnibox zoom badge (e.g. '110%') when zoom != 1.0, else ''."""
    try:
        z = float(zoom)
    except (TypeError, ValueError):
        return ""
    if not (0.25 <= z <= 5.0) or abs(z - 1.0) < 0.005:
        return ""
    return f"{int(round(z * 100))}%"


def build_offline_error_html(url: str, error_status: str = "") -> str:
    """Dark, asset-free error page shown when a navigation fails (offline, DNS, refused...).

    The URL and status are HTML-escaped; the retry link only targets http(s) URLs.
    """
    raw_url = str(url or "")
    safe_url = _esc(raw_url)
    status_str = str(error_status or "")
    safe_status = _esc(
        status_str if status_str not in ("", "Unknown") else "Connection failed"
    )
    retry = (
        f'<a class="btn" href="{safe_url}">Retry</a>'
        if _is_safe_http_url(raw_url)
        else ""
    )
    body = (
        "<h1>This page could not be loaded</h1>"
        f"<p><code>{safe_url}</code></p>"
        f"<p>Reason: {safe_status}. Check your connection or proxy settings, then retry.</p>"
        f"{retry}"
    )
    return _wrap_html("Page unavailable", body)


# ---------------------------------------------------------------------------
# v9.0 Dialog Report Formatters (text + CSP-locked, XSS-escaped HTML)
# ---------------------------------------------------------------------------


def _extract_storage_rows(snapshot: Mapping[str, Any]) -> List[Tuple[str, int, Optional[int], List[str]]]:
    buckets: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
        ("localStorage", ("localStorage", "local_storage")),
        ("sessionStorage", ("sessionStorage", "session_storage")),
        ("Cookies", ("cookies",)),
        ("IndexedDB", ("indexedDB", "indexed_db", "indexeddb")),
        ("Cache API", ("caches", "cache_storage", "cacheStorage")),
        ("Service Workers", ("serviceWorkers", "service_workers")),
    )
    rows: List[Tuple[str, int, Optional[int], List[str]]] = []
    for label, aliases in buckets:
        found: Any = None
        has_key = False
        for key in aliases:
            if key in snapshot:
                found = snapshot[key]
                has_key = True
                break
        if not has_key:
            continue
        count = _entry_count(found)
        n_bytes = _entry_bytes(found)
        names: List[str] = []
        if isinstance(found, Mapping) and isinstance(found.get("keys"), (list, tuple)):
            names = [str(k) for k in found["keys"][:20]]
        elif isinstance(found, Mapping) and "count" not in found:
            names = [str(k) for k in list(found.keys())[:20]]
        elif isinstance(found, (list, tuple, set)):
            names = [str(v) for v in list(found)[:20]]
        rows.append((label, count, n_bytes, names))
    return rows


def format_site_storage_report_text(
    origin: str,
    snapshot: Mapping[str, Any],
    purged: Optional[Mapping[str, Any]] = None,
) -> str:
    """Format a plain-text site storage inspection & optional purge report (#69)."""
    safe_origin = str(origin or "").strip() or "(unknown origin)"
    lines = [f"=== SITE STORAGE REPORT: {safe_origin} ==="]
    rows = _extract_storage_rows(snapshot)
    if not rows:
        lines.append("  No storage buckets reported.")
    for label, count, n_bytes, names in rows:
        byte_part = f" ({_format_bytes(n_bytes)})" if n_bytes is not None else ""
        lines.append(f"  {label:<18} {count} item(s){byte_part}")
        if names:
            lines.append(f"    keys: {', '.join(names)}")
    if "usage_bytes" in snapshot or "quota_bytes" in snapshot:
        usage = safe_byte_count(snapshot.get("usage_bytes"))
        quota = safe_byte_count(snapshot.get("quota_bytes"))
        if quota > 0:
            lines.append(f"  Quota usage:       {_format_bytes(usage)} / {_format_bytes(quota)}")
        else:
            lines.append(f"  Quota usage:       {_format_bytes(usage)}")
    if snapshot.get("error"):
        lines.append(f"  Error:             {snapshot['error']}")
    if purged is not None:
        lines.append("")
        lines.append("--- PURGE RESULT ---")
        for key, val in purged.items():
            lines.append(f"  {str(key):<18} {val}")
    return "\n".join(lines)


def format_site_storage_report_html(
    origin: str,
    snapshot: Mapping[str, Any],
    purged: Optional[Mapping[str, Any]] = None,
) -> str:
    """Format a CSP-locked, XSS-escaped HTML site storage report (#69)."""
    safe_origin = _esc(str(origin or "").strip() or "(unknown origin)")
    rows = _extract_storage_rows(snapshot)
    row_html_parts: List[str] = []
    for label, count, n_bytes, names in rows:
        detail = f"{count} item(s)"
        if n_bytes is not None:
            detail += f" &middot; {_esc(_format_bytes(n_bytes))}"
        if names:
            key_list = ", ".join(f"<code>{_esc(n)}</code>" for n in names)
            detail += f"<div class='meta'>{key_list}</div>"
        row_html_parts.append(f"<tr><th>{_esc(label)}</th><td>{detail}</td></tr>")
    if not row_html_parts:
        row_html_parts.append("<tr><td colspan='2'>No storage buckets reported.</td></tr>")

    if "usage_bytes" in snapshot or "quota_bytes" in snapshot:
        usage = safe_byte_count(snapshot.get("usage_bytes"))
        quota = safe_byte_count(snapshot.get("quota_bytes"))
        qtext = f"{_format_bytes(usage)} / {_format_bytes(quota)}" if quota > 0 else _format_bytes(usage)
        row_html_parts.append(f"<tr><th>Quota</th><td>{_esc(qtext)}</td></tr>")

    err_html = ""
    if snapshot.get("error"):
        err_html = f"<div class='card'><span class='badge err'>ERROR</span> {_esc(snapshot['error'])}</div>"

    purge_html = ""
    if purged is not None:
        p_rows = "".join(
            f"<tr><th>{_esc(k)}</th><td>{_esc(v)}</td></tr>" for k, v in purged.items()
        )
        p_rows_html = p_rows or "<tr><td colspan='2'>No actions recorded.</td></tr>"
        purge_html = (
            "<div class='card'><h2>Purge Result</h2>"
            f"<table>{p_rows_html}</table></div>"
        )

    body = (
        "<h1>Site Storage Inspector</h1>"
        f"<div class='meta'>Origin: <code>{safe_origin}</code></div>"
        f"{err_html}"
        f"<div class='card'><h2>Buckets</h2><table>{''.join(row_html_parts)}</table></div>"
        f"{purge_html}"
    )
    return _wrap_html("Site Storage Inspector", body)


def _format_cipher(cipher: Any) -> str:
    if isinstance(cipher, (list, tuple)) and cipher:
        return " / ".join(str(p) for p in cipher)
    return str(cipher).strip() if cipher else "N/A"


def _cert_status_label(cert: Mapping[str, Any]) -> Tuple[str, str]:
    if cert.get("error"):
        return "ERROR", "err"
    if cert.get("expired"):
        return "EXPIRED", "err"
    if cert.get("self_signed_hint"):
        return "SELF-SIGNED", "warn"
    days = cert.get("days_remaining")
    if isinstance(days, (int, float)) and not isinstance(days, bool) and days <= 14:
        return "EXPIRING SOON", "warn"
    return "VALID", "ok"


def format_tls_certificate_report_text(cert: Mapping[str, Any]) -> str:
    """Format a plain-text TLS certificate inspection report (#71)."""
    status, _cls = _cert_status_label(cert)
    host = str(cert.get("host") or cert.get("url") or "(unknown host)")
    san_list = _entry_list(cert.get("san"))
    days_raw = cert.get("days_remaining")
    days_str = f"{int(days_raw)} days" if isinstance(days_raw, (int, float)) and not isinstance(days_raw, bool) else "N/A"
    lines = [
        f"=== TLS CERTIFICATE: {host} [{status}] ===",
        f"  Subject:         {_flatten_dn(cert.get('subject'))}",
        f"  Issuer:          {_flatten_dn(cert.get('issuer'))}",
        f"  SAN:             {', '.join(san_list) if san_list else 'None'}",
        f"  Valid from:      {cert.get('not_before') or 'N/A'}",
        f"  Valid until:     {cert.get('not_after') or 'N/A'}",
        f"  Days remaining:  {days_str}",
        f"  Protocol:        {cert.get('protocol') or 'N/A'}",
        f"  Cipher:          {_format_cipher(cert.get('cipher'))}",
        f"  Expired:         {'YES' if cert.get('expired') else 'NO'}",
        f"  Self-signed:     {'YES' if cert.get('self_signed_hint') else 'NO'}",
    ]
    if cert.get("fingerprint_sha256"):
        lines.append(f"  SHA-256:         {cert['fingerprint_sha256']}")
    if cert.get("error"):
        lines.append(f"  Error:           {cert['error']}")
    return "\n".join(lines)


def format_tls_certificate_report_html(cert: Mapping[str, Any]) -> str:
    """Format a CSP-locked, XSS-escaped HTML TLS certificate inspection report (#71)."""
    status, badge_cls = _cert_status_label(cert)
    host = _esc(cert.get("host") or cert.get("url") or "(unknown host)")
    san_list = _entry_list(cert.get("san"))
    san_html = (
        ", ".join(f"<code>{_esc(s)}</code>" for s in san_list)
        if san_list
        else "None"
    )
    days_raw = cert.get("days_remaining")
    days_str = (
        f"{int(days_raw)} day(s)"
        if isinstance(days_raw, (int, float)) and not isinstance(days_raw, bool)
        else "N/A"
    )
    rows = [
        ("Subject", f"<code>{_esc(_flatten_dn(cert.get('subject')))}</code>"),
        ("Issuer", f"<code>{_esc(_flatten_dn(cert.get('issuer')))}</code>"),
        ("SAN", san_html),
        ("Valid from", _esc(cert.get("not_before") or "N/A")),
        ("Valid until", _esc(cert.get("not_after") or "N/A")),
        ("Days remaining", _esc(days_str)),
        ("Protocol", _esc(cert.get("protocol") or "N/A")),
        ("Cipher", f"<code>{_esc(_format_cipher(cert.get('cipher')))}</code>"),
        ("Expired", "YES" if cert.get("expired") else "NO"),
        ("Self-signed hint", "YES" if cert.get("self_signed_hint") else "NO"),
    ]
    if cert.get("fingerprint_sha256"):
        rows.append(("SHA-256", f"<code>{_esc(cert['fingerprint_sha256'])}</code>"))
    rows_html = "".join(f"<tr><th>{_esc(k)}</th><td>{v}</td></tr>" for k, v in rows)
    err_html = ""
    if cert.get("error"):
        err_html = f"<div class='card'><span class='badge err'>ERROR</span> {_esc(cert['error'])}</div>"
    body = (
        f"<h1>TLS Certificate Inspector <span class='badge {badge_cls}'>{_esc(status)}</span></h1>"
        f"<div class='meta'>Host: <code>{host}</code></div>"
        f"{err_html}"
        f"<div class='card'><table>{rows_html}</table></div>"
    )
    return _wrap_html("TLS Certificate Inspector", body)


def _privacy_toggle_rows(
    prefs: Mapping[str, Any],
    *,
    ephemeral: bool = False,
    burn_targets: int = 0,
) -> List[Tuple[str, str, str]]:
    fp_on = bool(prefs.get("fingerprint_guard", False))
    cookie_on = bool(prefs.get("cookie_auto_reject", True))
    eph_on = bool(ephemeral or prefs.get("ephemeral", False) or prefs.get("burn_on_close", False))
    strip_on = bool(prefs.get("strip_tracking_params", True))
    gpc_on = bool(prefs.get("gpc_enabled", True))
    doh = str(prefs.get("doh_preset") or "off").strip().lower()
    mute_bg = bool(prefs.get("mute_background_tabs", False))
    return [
        ("Fingerprint guard (#265)", "ON" if fp_on else "OFF", "ok" if fp_on else "muted"),
        ("Cookie auto-reject (#273)", "ON" if cookie_on else "OFF", "ok" if cookie_on else "warn"),
        (
            "Burn-on-close / Ephemeral (#277)",
            f"ON ({max(0, int(burn_targets))} target(s))" if eph_on else "OFF",
            "ok" if eph_on else "muted",
        ),
        ("Strip tracking params", "ON" if strip_on else "OFF", "ok" if strip_on else "warn"),
        ("Global Privacy Control", "Sec-GPC: 1" if gpc_on else "OFF", "ok" if gpc_on else "warn"),
        ("DNS-over-HTTPS preset", doh.upper(), "ok" if doh != "off" else "muted"),
        ("Mute background tabs", "ON" if mute_bg else "OFF", "ok" if mute_bg else "muted"),
    ]


def format_privacy_toggles_text(
    prefs: Mapping[str, Any],
    *,
    ephemeral: bool = False,
    burn_targets: int = 0,
) -> str:
    """Format a plain-text summary of v9.0 privacy toggles (#265/#273/#277)."""
    rows = _privacy_toggle_rows(prefs, ephemeral=ephemeral, burn_targets=burn_targets)
    lines = ["=== PRIVACY & SHIELD TOGGLES ==="]
    for label, state, _cls in rows:
        lines.append(f"  {label:<34} {state}")
    return "\n".join(lines)


def format_privacy_toggles_html(
    prefs: Mapping[str, Any],
    *,
    ephemeral: bool = False,
    burn_targets: int = 0,
) -> str:
    """Format a CSP-locked HTML summary of v9.0 privacy toggles (#265/#273/#277)."""
    rows = _privacy_toggle_rows(prefs, ephemeral=ephemeral, burn_targets=burn_targets)
    rows_html = "".join(
        f"<tr><th>{_esc(label)}</th><td><span class='badge {cls}'>{_esc(state)}</span></td></tr>"
        for label, state, cls in rows
    )
    body = (
        "<h1>Privacy &amp; Shield Summary</h1>"
        f"<div class='card'><table>{rows_html}</table></div>"
    )
    return _wrap_html("Privacy & Shield Summary", body)


def _gui_handle_assessment(
    gui_resources: Optional[Mapping[str, Any]],
    *,
    gdi_warn_threshold: int = 2000,
    user_warn_threshold: int = 1500,
) -> Tuple[str, str, Optional[int], Optional[int]]:
    if not gui_resources or not bool(gui_resources.get("supported", False)):
        return "UNAVAILABLE", "muted", None, None
    gdi = int(gui_resources.get("gdi_objects") or 0)
    usr = int(gui_resources.get("user_objects") or 0)
    if gdi >= gdi_warn_threshold or usr >= user_warn_threshold:
        return "WARNING", "warn", gdi, usr
    return "OK", "ok", gdi, usr


def format_diagnostics_gui_summary_text(
    info: Mapping[str, Any],
    gui_resources: Optional[Mapping[str, Any]] = None,
    *,
    gdi_warn_threshold: int = 2000,
    user_warn_threshold: int = 1500,
) -> str:
    """Format diagnostics & Win32 GDI/USER handle summary as plain text (#285)."""
    status, _cls, gdi, usr = _gui_handle_assessment(
        gui_resources,
        gdi_warn_threshold=gdi_warn_threshold,
        user_warn_threshold=user_warn_threshold,
    )
    lines = ["=== XENO DIAGNOSTICS & GUI HANDLES ==="]
    for key, val in info.items():
        lines.append(f"  {str(key):<28} {val}")
    lines.append("")
    lines.append(f"--- GUI RESOURCES [{status}] ---")
    if gdi is None or usr is None:
        lines.append("  GDI/USER handle counters unavailable on this platform.")
    else:
        lines.append(f"  GDI objects:                 {gdi} (warn >= {gdi_warn_threshold})")
        lines.append(f"  USER objects:                {usr} (warn >= {user_warn_threshold})")
    return "\n".join(lines)


def format_diagnostics_gui_summary_html(
    info: Mapping[str, Any],
    gui_resources: Optional[Mapping[str, Any]] = None,
    *,
    gdi_warn_threshold: int = 2000,
    user_warn_threshold: int = 1500,
) -> str:
    """Format diagnostics & Win32 GDI/USER handle summary as CSP-locked HTML (#285)."""
    status, badge_cls, gdi, usr = _gui_handle_assessment(
        gui_resources,
        gdi_warn_threshold=gdi_warn_threshold,
        user_warn_threshold=user_warn_threshold,
    )
    info_rows = "".join(
        f"<tr><th>{_esc(k)}</th><td><code>{_esc(v)}</code></td></tr>" for k, v in info.items()
    )
    if gdi is None or usr is None:
        gui_rows = "<tr><td colspan='2'>GDI/USER handle counters unavailable on this platform.</td></tr>"
    else:
        gdi_cls = "warn" if gdi >= gdi_warn_threshold else "ok"
        usr_cls = "warn" if usr >= user_warn_threshold else "ok"
        gui_rows = (
            f"<tr><th>GDI objects</th><td><span class='badge {gdi_cls}'>{gdi}</span> (warn &ge; {gdi_warn_threshold})</td></tr>"
            f"<tr><th>USER objects</th><td><span class='badge {usr_cls}'>{usr}</span> (warn &ge; {user_warn_threshold})</td></tr>"
        )
    info_rows_html = info_rows or "<tr><td colspan='2'>No runtime info supplied.</td></tr>"
    body = (
        f"<h1>Diagnostics &amp; GUI Handles <span class='badge {badge_cls}'>{_esc(status)}</span></h1>"
        f"<div class='card'><h2>GUI Resources (#285)</h2><table>{gui_rows}</table></div>"
        f"<div class='card'><h2>Runtime Info</h2><table>{info_rows_html}</table></div>"
    )
    return _wrap_html("Diagnostics & GUI Handles", body)


def _normalize_mismatch_item(item: Any) -> str:
    if isinstance(item, Mapping):
        path = str(item.get("path") or item.get("file") or "?")
        exp = str(item.get("expected") or "")
        act = str(item.get("actual") or "")
        if exp or act:
            return f"{path} (expected {exp[:12]}..., got {act[:12]}...)"
        return path
    return str(item)


def format_integrity_report_text(result: Mapping[str, Any]) -> str:
    """Format a plain-text DLL/module integrity verification report (#278)."""
    verified_raw = result.get("verified")
    if isinstance(verified_raw, (int, float)) and not isinstance(verified_raw, bool):
        verified_count = max(0, int(verified_raw))
    else:
        verified_count = len(_entry_list(verified_raw))
    missing = _entry_list(result.get("missing"))
    mismatched_raw = result.get("mismatched") if "mismatched" in result else result.get("tampered")
    mismatched = (
        [_normalize_mismatch_item(x) for x in mismatched_raw]
        if isinstance(mismatched_raw, (list, tuple))
        else []
    )
    extra = _entry_list(result.get("extra") if "extra" in result else result.get("unexpected"))
    errors = _entry_list(result.get("errors"))
    is_ok = bool(result.get("ok", result.get("valid", not (missing or mismatched or errors))))
    status = "VERIFIED" if is_ok else "FAILED"
    algo = str(result.get("algorithm") or "SHA-256")
    lines = [
        f"=== INTEGRITY REPORT [{status}] ({algo}) ===",
        f"  Verified files:  {verified_count}",
        f"  Missing files:   {len(missing)}",
        f"  Mismatched:      {len(mismatched)}",
        f"  Extra files:     {len(extra)}",
    ]
    if missing:
        lines.append("  Missing:")
        lines.extend(f"    - {m}" for m in missing)
    if mismatched:
        lines.append("  Mismatched:")
        lines.extend(f"    - {m}" for m in mismatched)
    if extra:
        lines.append("  Extra:")
        lines.extend(f"    - {m}" for m in extra)
    if errors:
        lines.append("  Errors:")
        lines.extend(f"    - {e}" for e in errors)
    return "\n".join(lines)


def format_integrity_report_html(result: Mapping[str, Any]) -> str:
    """Format a CSP-locked, XSS-escaped HTML integrity verification report (#278)."""
    verified_raw = result.get("verified")
    if isinstance(verified_raw, (int, float)) and not isinstance(verified_raw, bool):
        verified_count = max(0, int(verified_raw))
    else:
        verified_count = len(_entry_list(verified_raw))
    missing = _entry_list(result.get("missing"))
    mismatched_raw = result.get("mismatched") if "mismatched" in result else result.get("tampered")
    mismatched = (
        [_normalize_mismatch_item(x) for x in mismatched_raw]
        if isinstance(mismatched_raw, (list, tuple))
        else []
    )
    extra = _entry_list(result.get("extra") if "extra" in result else result.get("unexpected"))
    errors = _entry_list(result.get("errors"))
    is_ok = bool(result.get("ok", result.get("valid", not (missing or mismatched or errors))))
    status = "VERIFIED" if is_ok else "FAILED"
    badge_cls = "ok" if is_ok else "err"
    algo = _esc(result.get("algorithm") or "SHA-256")

    def _list_card(title: str, items: List[str], cls: str) -> str:
        if not items:
            return ""
        lis = "".join(f"<li><code>{_esc(it)}</code></li>" for it in items)
        return f"<div class='card'><h2><span class='badge {cls}'>{len(items)}</span> {_esc(title)}</h2><ul>{lis}</ul></div>"

    body = (
        f"<h1>Integrity Verification <span class='badge {badge_cls}'>{status}</span></h1>"
        f"<div class='meta'>Algorithm: <code>{algo}</code></div>"
        "<div class='card'><table>"
        f"<tr><th>Verified</th><td>{verified_count}</td></tr>"
        f"<tr><th>Missing</th><td>{len(missing)}</td></tr>"
        f"<tr><th>Mismatched</th><td>{len(mismatched)}</td></tr>"
        f"<tr><th>Extra</th><td>{len(extra)}</td></tr>"
        "</table></div>"
        f"{_list_card('Missing Files', missing, 'err')}"
        f"{_list_card('Mismatched Files', mismatched, 'err')}"
        f"{_list_card('Extra Files', extra, 'warn')}"
        f"{_list_card('Errors', errors, 'err')}"
    )
    return _wrap_html("Integrity Verification", body)


# ---------------------------------------------------------------------------
# v10.0 Dialog Report Formatters (text + strict CSP, XSS-escaped HTML)
# ---------------------------------------------------------------------------


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if num != num or num in (float("inf"), float("-inf")):
        return default
    return num


def _memory_budget_fields(report: Mapping[str, Any]) -> Dict[str, Any]:
    supported = bool(report.get("supported", True))
    rss_bytes_raw = report.get("rss_bytes")
    if rss_bytes_raw is not None:
        rss_bytes = safe_byte_count(rss_bytes_raw)
        rss_mb = rss_bytes / (1024.0 * 1024.0)
    else:
        rss_mb = max(0.0, _safe_float(report.get("rss_mb"), 0.0))
        rss_bytes = int(round(rss_mb * 1024.0 * 1024.0))
    xvm_bytes = safe_byte_count(report.get("xvm_bytes"))
    budget_mb = max(0.0, _safe_float(report.get("budget_mb"), 150.0))
    raw_tabs = report.get("tab_count")
    tab_count: Optional[int] = None
    if raw_tabs is not None and not isinstance(raw_tabs, bool):
        try:
            tab_count = max(0, int(raw_tabs))
        except (TypeError, ValueError):
            tab_count = None
    headroom_mb = _safe_float(report.get("headroom_mb"), budget_mb - rss_mb)
    if not supported:
        status, badge_cls = "UNAVAILABLE", "muted"
    elif report.get("error"):
        status, badge_cls = "ERROR", "err"
    else:
        ok = bool(report.get("ok", rss_mb <= budget_mb))
        status, badge_cls = ("WITHIN BUDGET", "ok") if ok else ("OVER BUDGET", "warn")
    per_tab_mb = (rss_mb / tab_count) if (tab_count is not None and tab_count > 0) else None
    raw_items = report.get("processes") if "processes" in report else report.get("entries")
    items: List[Mapping[str, Any]] = [
        item for item in (raw_items or ()) if isinstance(item, Mapping)
    ] if isinstance(raw_items, (list, tuple)) else []
    return {
        "supported": supported,
        "status": status,
        "badge_cls": badge_cls,
        "rss_bytes": rss_bytes,
        "rss_mb": rss_mb,
        "xvm_bytes": xvm_bytes,
        "budget_mb": budget_mb,
        "headroom_mb": headroom_mb,
        "tab_count": tab_count,
        "per_tab_mb": per_tab_mb,
        "items": items,
        "error": str(report.get("error") or ""),
        "note": str(report.get("note") or ""),
    }


def format_memory_budget_text(report: Mapping[str, Any]) -> str:
    """Format a plain-text process tree RSS & memory budget report (#83)."""
    f = _memory_budget_fields(report)
    lines = [
        f"=== MEMORY BUDGET [{f['status']}] ===",
        f"  Total RSS:       {f['rss_mb']:.2f} MiB ({_format_bytes(f['rss_bytes'])})",
        f"  Budget:          {f['budget_mb']:.2f} MiB",
        f"  Headroom:        {f['headroom_mb']:+.2f} MiB",
        f"  XVM Arena:       {_format_bytes(f['xvm_bytes'])}",
    ]
    if f["tab_count"] is not None:
        lines.append(f"  Tab count:       {f['tab_count']}")
    if f["per_tab_mb"] is not None:
        lines.append(f"  Avg per tab:     {f['per_tab_mb']:.2f} MiB")
    if f["items"]:
        lines.append("  Breakdown:")
        for item in f["items"]:
            label = str(item.get("name") or item.get("tab") or item.get("pid") or "item")
            if "rss_bytes" in item:
                val_str = _format_bytes(safe_byte_count(item.get("rss_bytes")))
            else:
                val_str = f"{_safe_float(item.get('rss_mb'), 0.0):.2f} MiB"
            level = str(item.get("level") or "").strip()
            suffix = f" [{level.upper()}]" if level else ""
            lines.append(f"    - {label}: {val_str}{suffix}")
    if f["note"]:
        lines.append(f"  Note:            {f['note']}")
    if f["error"]:
        lines.append(f"  Error:           {f['error']}")
    return "\n".join(lines)


def format_memory_budget_html(report: Mapping[str, Any]) -> str:
    """Format a strict-CSP, XSS-escaped HTML memory budget report (#83)."""
    f = _memory_budget_fields(report)
    rows = [
        ("Total RSS", f"{f['rss_mb']:.2f} MiB ({_esc(_format_bytes(f['rss_bytes']))})"),
        ("Budget", f"{f['budget_mb']:.2f} MiB"),
        ("Headroom", f"{f['headroom_mb']:+.2f} MiB"),
        ("XVM Arena", _esc(_format_bytes(f["xvm_bytes"]))),
    ]
    if f["tab_count"] is not None:
        rows.append(("Tab count", str(f["tab_count"])))
    if f["per_tab_mb"] is not None:
        rows.append(("Avg per tab", f"{f['per_tab_mb']:.2f} MiB"))
    if f["note"]:
        rows.append(("Note", _esc(f["note"])))
    rows_html = "".join(f"<tr><th>{_esc(k)}</th><td>{v}</td></tr>" for k, v in rows)

    err_html = ""
    if f["error"]:
        err_html = f"<div class='card'><span class='badge err'>ERROR</span> {_esc(f['error'])}</div>"

    breakdown_html = ""
    if f["items"]:
        b_rows: List[str] = []
        for item in f["items"]:
            label = _esc(item.get("name") or item.get("tab") or item.get("pid") or "item")
            if "rss_bytes" in item:
                val_str = _esc(_format_bytes(safe_byte_count(item.get("rss_bytes"))))
            else:
                val_str = f"{_safe_float(item.get('rss_mb'), 0.0):.2f} MiB"
            level = str(item.get("level") or "").strip().lower()
            if level in ("crit", "critical"):
                badge = f" <span class='badge err'>{_esc(level.upper())}</span>"
            elif level == "warn":
                badge = f" <span class='badge warn'>{_esc(level.upper())}</span>"
            elif level:
                badge = f" <span class='badge muted'>{_esc(level.upper())}</span>"
            else:
                badge = ""
            b_rows.append(f"<tr><th><code>{label}</code></th><td>{val_str}{badge}</td></tr>")
        breakdown_html = f"<div class='card'><h2>Breakdown</h2><table>{''.join(b_rows)}</table></div>"

    body = (
        f"<h1>Memory Budget <span class='badge {f['badge_cls']}'>{_esc(f['status'])}</span></h1>"
        f"{err_html}"
        f"<div class='card'><table>{rows_html}</table></div>"
        f"{breakdown_html}"
    )
    return _wrap_html("Memory Budget", body)


def _cold_start_fields(
    summary: Mapping[str, Any],
    *,
    budget_ms: Optional[float] = None,
) -> Dict[str, Any]:
    raw_phases = summary.get("phases")
    phases: List[Tuple[str, float]] = []
    if isinstance(raw_phases, Mapping):
        for name, val in raw_phases.items():
            phases.append((str(name), max(0.0, _safe_float(val, 0.0))))
    elif isinstance(raw_phases, (list, tuple)):
        for item in raw_phases:
            if isinstance(item, Mapping):
                pname = str(item.get("phase") or item.get("name") or "phase")
                pval = item.get("ms")
                if pval is None:
                    pval = item.get("elapsed_ms")
                if pval is None:
                    pval = item.get("duration_ms")
                phases.append((pname, max(0.0, _safe_float(pval, 0.0))))
    total_raw = summary.get("total_ms")
    if total_raw is None:
        total_ms = sum(ms for _n, ms in phases)
    else:
        total_ms = max(0.0, _safe_float(total_raw, 0.0))
    eff_budget = max(
        0.0,
        _safe_float(
            budget_ms if budget_ms is not None else summary.get("budget_ms"),
            400.0,
        ),
    )
    if summary.get("error"):
        status, badge_cls = "ERROR", "err"
    else:
        raw_ok = summary.get("meets_budget", summary.get("ok"))
        ok = (total_ms <= eff_budget) if (budget_ms is not None or raw_ok is None) else bool(raw_ok)
        status, badge_cls = ("PASS", "ok") if ok else ("OVER BUDGET", "warn")
    return {
        "total_ms": total_ms,
        "budget_ms": eff_budget,
        "headroom_ms": eff_budget - total_ms,
        "phases": phases,
        "status": status,
        "badge_cls": badge_cls,
        "error": str(summary.get("error") or ""),
    }


def format_cold_start_text(
    summary: Mapping[str, Any],
    *,
    budget_ms: Optional[float] = None,
) -> str:
    """Format a plain-text cold-start phase timing report (#84)."""
    f = _cold_start_fields(summary, budget_ms=budget_ms)
    lines = [
        f"=== COLD START TIMING [{f['status']}] ===",
        f"  Total elapsed:   {f['total_ms']:.2f} ms",
        f"  Budget:          {f['budget_ms']:.2f} ms",
        f"  Headroom:        {f['headroom_ms']:+.2f} ms",
    ]
    if f["phases"]:
        lines.append("  Phases:")
        for name, ms in f["phases"]:
            lines.append(f"    - {name:<24} {ms:.2f} ms")
    else:
        lines.append("  No phases recorded.")
    if f["error"]:
        lines.append(f"  Error:           {f['error']}")
    return "\n".join(lines)


def format_cold_start_html(
    summary: Mapping[str, Any],
    *,
    budget_ms: Optional[float] = None,
) -> str:
    """Format a strict-CSP, XSS-escaped HTML cold-start timing report (#84)."""
    f = _cold_start_fields(summary, budget_ms=budget_ms)
    phase_rows = "".join(
        f"<tr><th><code>{_esc(name)}</code></th><td>{ms:.2f} ms</td></tr>"
        for name, ms in f["phases"]
    )
    phase_html = phase_rows or "<tr><td colspan='2'>No phases recorded.</td></tr>"
    err_html = ""
    if f["error"]:
        err_html = f"<div class='card'><span class='badge err'>ERROR</span> {_esc(f['error'])}</div>"
    body = (
        f"<h1>Cold-Start Timing <span class='badge {f['badge_cls']}'>{_esc(f['status'])}</span></h1>"
        f"{err_html}"
        "<div class='card'><table>"
        f"<tr><th>Total elapsed</th><td>{f['total_ms']:.2f} ms</td></tr>"
        f"<tr><th>Budget</th><td>{f['budget_ms']:.2f} ms</td></tr>"
        f"<tr><th>Headroom</th><td>{f['headroom_ms']:+.2f} ms</td></tr>"
        "</table></div>"
        f"<div class='card'><h2>Phases</h2><table>{phase_html}</table></div>"
    )
    return _wrap_html("Cold-Start Timing", body)


def _dump_entry_fields(entry: Mapping[str, Any]) -> Dict[str, str]:
    ts = str(entry.get("timestamp") or entry.get("ts") or entry.get("created_at") or "unknown")
    name = str(entry.get("filename") or entry.get("name") or entry.get("path") or "crash.json")
    kind = str(entry.get("exception") or entry.get("type") or entry.get("kind") or "Error")
    msg = str(entry.get("message") or entry.get("reason") or entry.get("summary") or "")
    minidump = str(entry.get("minidump") or entry.get("dump_path") or "")
    redacted = "redacted" if entry.get("redacted", True) else "unredacted"
    return {
        "ts": ts,
        "name": name,
        "kind": kind,
        "msg": msg,
        "minidump": minidump,
        "redacted": redacted,
    }


def format_crash_dumps_text(
    dumps: Sequence[Mapping[str, Any]],
    *,
    dump_dir: str = "",
    max_files: Optional[int] = None,
) -> str:
    """Format a plain-text summary of crash ring-buffer dumps (#90)."""
    cap_note = f" (max {int(max_files)})" if max_files is not None else ""
    lines = [f"=== CRASH DUMPS ({len(dumps)} file(s){cap_note}) ==="]
    if dump_dir:
        lines.append(f"  Directory:       {dump_dir}")
    if not dumps:
        lines.append("  No crash dumps recorded.")
        return "\n".join(lines)
    for entry in dumps:
        d = _dump_entry_fields(entry)
        lines.append(f"  - [{d['ts']}] {d['name']} ({d['kind']}, {d['redacted']})")
        if d["msg"]:
            lines.append(f"      {d['msg']}")
        if d["minidump"]:
            lines.append(f"      minidump: {d['minidump']}")
    return "\n".join(lines)


def format_crash_dumps_html(
    dumps: Sequence[Mapping[str, Any]],
    *,
    dump_dir: str = "",
    max_files: Optional[int] = None,
) -> str:
    """Format a strict-CSP, XSS-escaped HTML crash dump viewer (#90)."""
    meta_parts: List[str] = [f"{len(dumps)} dump(s)"]
    if max_files is not None:
        meta_parts.append(f"ring cap: {int(max_files)}")
    if dump_dir:
        meta_parts.append(f"dir: <code>{_esc(dump_dir)}</code>")
    meta_html = f"<div class='meta'>{' &middot; '.join(meta_parts)}</div>"

    if not dumps:
        card_html = "<div class='card'>No crash dumps recorded.</div>"
    else:
        rows: List[str] = []
        for entry in dumps:
            d = _dump_entry_fields(entry)
            badge_cls = "ok" if d["redacted"] == "redacted" else "warn"
            detail = f"<div><code>{_esc(d['name'])}</code> <span class='badge {badge_cls}'>{_esc(d['redacted'].upper())}</span></div>"
            if d["msg"]:
                detail += f"<div class='meta'>{_esc(d['msg'])}</div>"
            if d["minidump"]:
                detail += f"<div class='meta'>minidump: <code>{_esc(d['minidump'])}</code></div>"
            rows.append(
                f"<tr><th>{_esc(d['ts'])}<div class='meta'>{_esc(d['kind'])}</div></th><td>{detail}</td></tr>"
            )
        card_html = f"<div class='card'><table>{''.join(rows)}</table></div>"

    body = f"<h1>Crash Dumps</h1>{meta_html}{card_html}"
    return _wrap_html("Crash Dumps", body)


def format_unified_search_text(
    query: str,
    results: Sequence[Mapping[str, Any]],
) -> str:
    """Format federated unified knowledge search results as plain text (#297)."""
    q = str(query or "").strip()
    lines = [f"=== UNIFIED SEARCH: {q or '(all)'} ({len(results)} result(s)) ==="]
    if not results:
        lines.append("  No matching entries found.")
        return "\n".join(lines)
    for item in results:
        kind = str(item.get("kind") or "item").upper()
        title = str(item.get("title") or item.get("url") or "Untitled")
        url = str(item.get("url") or "")
        snippet = str(item.get("snippet") or "")
        score_raw = item.get("score")
        score_part = f" [{_safe_float(score_raw, 0.0):.2f}]" if score_raw is not None else ""
        lines.append(f"  [{kind}]{score_part} {title}")
        if url:
            lines.append(f"    {url}")
        if snippet:
            lines.append(f"    {snippet}")
    return "\n".join(lines)


def format_unified_search_html(
    query: str,
    results: Sequence[Mapping[str, Any]],
) -> str:
    """Format federated unified knowledge search results as strict-CSP HTML (#297)."""
    q = str(query or "").strip()
    meta_html = f"<div class='meta'>Query: <code>{_esc(q or '(all)')}</code> &middot; {len(results)} result(s)</div>"
    if not results:
        content = "<div class='card'>No matching entries found.</div>"
    else:
        rows: List[str] = []
        for item in results:
            kind = _esc(str(item.get("kind") or "item").upper())
            title = _esc(item.get("title") or item.get("url") or "Untitled")
            raw_url = str(item.get("url") or "")
            safe_url_text = _esc(raw_url)
            snippet = _esc(item.get("snippet") or "")
            score_raw = item.get("score")
            score_html = (
                f" <span class='badge muted'>{_safe_float(score_raw, 0.0):.2f}</span>"
                if score_raw is not None
                else ""
            )
            url_html = ""
            if raw_url:
                if _is_safe_http_url(raw_url):
                    url_html = f"<div><a href=\"{safe_url_text}\"><code>{safe_url_text}</code></a></div>"
                else:
                    url_html = f"<div><code>{safe_url_text}</code></div>"
            snip_html = f"<div class='meta'>{snippet}</div>" if snippet else ""
            rows.append(
                f"<tr><th><span class='badge ok'>{kind}</span>{score_html}</th>"
                f"<td><strong>{title}</strong>{url_html}{snip_html}</td></tr>"
            )
        content = f"<div class='card'><table>{''.join(rows)}</table></div>"

    body = f"<h1>Unified Search</h1>{meta_html}{content}"
    return _wrap_html("Unified Search", body)


def _normalize_profile_entry(item: Any, active_profile: str) -> Dict[str, Any]:
    if isinstance(item, Mapping):
        slug = str(item.get("slug") or item.get("id") or item.get("name") or "default")
        name = str(item.get("name") or slug)
        path = str(item.get("path") or item.get("dir") or "")
        is_active = bool(item.get("active")) or (bool(active_profile) and slug == active_profile)
        is_default = bool(item.get("is_default")) or slug == "default"
        size_bytes = safe_byte_count(item.get("size_bytes")) if "size_bytes" in item else None
    else:
        slug = str(item)
        name = slug
        path = ""
        is_active = bool(active_profile) and slug == active_profile
        is_default = slug == "default"
        size_bytes = None
    return {
        "slug": slug,
        "name": name,
        "path": path,
        "is_active": is_active,
        "is_default": is_default,
        "size_bytes": size_bytes,
    }


def format_profiles_summary_text(
    profiles: Sequence[Any],
    *,
    active_profile: str = "",
    root_dir: str = "",
) -> str:
    """Format a plain-text browser profiles summary (#98)."""
    lines = [f"=== PROFILES ({len(profiles)}) ==="]
    if root_dir:
        lines.append(f"  Root dir:        {root_dir}")
    if active_profile:
        lines.append(f"  Active profile:  {active_profile}")
    if not profiles:
        lines.append("  No profiles found.")
        return "\n".join(lines)
    for raw in profiles:
        p = _normalize_profile_entry(raw, active_profile)
        flags: List[str] = []
        if p["is_active"]:
            flags.append("ACTIVE")
        if p["is_default"]:
            flags.append("DEFAULT")
        flag_str = f" [{', '.join(flags)}]" if flags else ""
        size_str = f" ({_format_bytes(p['size_bytes'])})" if p["size_bytes"] is not None else ""
        lines.append(f"  - {p['slug']} ({p['name']}){flag_str}{size_str}")
        if p["path"]:
            lines.append(f"      {p['path']}")
    return "\n".join(lines)


def format_profiles_summary_html(
    profiles: Sequence[Any],
    *,
    active_profile: str = "",
    root_dir: str = "",
) -> str:
    """Format a strict-CSP, XSS-escaped HTML browser profiles summary (#98)."""
    meta_parts = [f"{len(profiles)} profile(s)"]
    if active_profile:
        meta_parts.append(f"active: <code>{_esc(active_profile)}</code>")
    if root_dir:
        meta_parts.append(f"root: <code>{_esc(root_dir)}</code>")
    meta_html = f"<div class='meta'>{' &middot; '.join(meta_parts)}</div>"

    if not profiles:
        card_html = "<div class='card'>No profiles found.</div>"
    else:
        rows: List[str] = []
        for raw in profiles:
            p = _normalize_profile_entry(raw, active_profile)
            badges = ""
            if p["is_active"]:
                badges += " <span class='badge ok'>ACTIVE</span>"
            if p["is_default"]:
                badges += " <span class='badge muted'>DEFAULT</span>"
            size_html = (
                f" &middot; {_esc(_format_bytes(p['size_bytes']))}"
                if p["size_bytes"] is not None
                else ""
            )
            path_html = f"<div class='meta'><code>{_esc(p['path'])}</code></div>" if p["path"] else ""
            rows.append(
                f"<tr><th><code>{_esc(p['slug'])}</code></th>"
                f"<td>{_esc(p['name'])}{badges}{size_html}{path_html}</td></tr>"
            )
        card_html = f"<div class='card'><table>{''.join(rows)}</table></div>"

    body = f"<h1>Profiles Summary</h1>{meta_html}{card_html}"
    return _wrap_html("Profiles Summary", body)


def format_domain_switcher_text(
    groups_or_tabs: Any,
    query: str = "",
) -> str:
    """Format open tabs grouped by domain/origin for quick switching (#218)."""
    grouped: List[Tuple[str, List[Mapping[str, Any]]]] = []
    if isinstance(groups_or_tabs, Mapping):
        for domain, tabs in groups_or_tabs.items():
            if isinstance(tabs, (list, tuple)):
                grouped.append(
                    (str(domain), [t for t in tabs if isinstance(t, Mapping)])
                )
    elif isinstance(groups_or_tabs, (list, tuple)):
        if groups_or_tabs and all(
            isinstance(item, Mapping) and isinstance(item.get("tabs"), (list, tuple))
            for item in groups_or_tabs
        ):
            for grp in groups_or_tabs:
                domain = str(grp.get("domain") or grp.get("origin") or "(other)")
                grouped.append(
                    (domain, [t for t in grp["tabs"] if isinstance(t, Mapping)])
                )
        else:
            buckets: Dict[str, List[Mapping[str, Any]]] = {}
            for tab in groups_or_tabs:
                if not isinstance(tab, Mapping):
                    continue
                domain = str(tab.get("domain") or tab.get("origin") or "(other)")
                buckets.setdefault(domain, []).append(tab)
            grouped = list(buckets.items())

    total_tabs = sum(len(tabs) for _d, tabs in grouped)
    q = str(query or "").strip()
    header_filter = f" filter={q!r}" if q else ""
    lines = [f"=== DOMAIN SWITCHER ({total_tabs} tab(s), {len(grouped)} domain(s){header_filter}) ==="]
    if total_tabs == 0:
        lines.append("  No matching open tabs.")
        return "\n".join(lines)

    for domain, tabs in grouped:
        lines.append(f"  [{domain}] ({len(tabs)})")
        for tab in tabs:
            marker = "*" if tab.get("active") else " "
            idx = tab.get("index", tab.get("id"))
            idx_str = f"#{idx} " if idx is not None else ""
            title = str(tab.get("title") or tab.get("url") or "Untitled")
            url = str(tab.get("url") or "")
            lines.append(f"    {marker} {idx_str}{title}")
            if url:
                lines.append(f"        {url}")
    return "\n".join(lines)
