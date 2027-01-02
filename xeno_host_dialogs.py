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
"""

from __future__ import annotations

import html
import time
from typing import Any, List, Mapping, Optional, Sequence, Tuple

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
]

CSP_HEADER_VALUE = (
    "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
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


def _wrap_html(title: str, body: str) -> str:
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<meta http-equiv='Content-Security-Policy' content=\"{CSP_HEADER_VALUE}\">"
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
        if raw_url.strip().lower().startswith(("http://", "https://"))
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
