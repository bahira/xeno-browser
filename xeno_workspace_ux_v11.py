#!/usr/bin/env python3
"""XENO-Browser v11.0.0 Workspace UX, Local RAG, Themes & Accessibility (pure stdlib, headless-safe).

Workspaces & Tabs:
  - #122 TabAutoArchiver
  - #124 SplitGridLayout
  - #125 ScheduledSpaceRouter
  - #126 PinnedFavoriteFolders
  - #127 SiteVisualBoostStore
  - #129 fuzzy_rank_commands
  - #130 build_visual_timeline
  - #131 auto_group_tabs_by_topic
  - #132 MruTabStack
  - #133 ZenModeState
  - #134 parse_text_fragment / build_text_fragment_url
  - #135 TabSnoozeStore
  - #136 build_sync_scroll_js
  - #137 TabTreeModel
  - #138 WebAppWindowSpec
  - #139 export_obsidian_clip

Local AI, Reading & Archive:
  - #141 summarize_text_extractive
  - #143 LocalRagIndex
  - #147 AnnotationHighlightStore
  - #151 rsvp_tokenize
  - #155 export_anki_tsv
  - #158 build_single_file_archive
  - #160 audit_bookmarks_health

Themes, Ergonomics & Importers:
  - #161/#377 THEME_PRESETS (incl. amoled #000000) & validate_theme_tokens
  - #166 build_vim_hints_js
  - #170 UI_DENSITY_PROFILES
  - #175 TYPOGRAPHY_PRESETS
  - #176 ShortcutBindingStore (strict French AZERTY AltGr guard)
  - #194 import_external_browser_bookmarks
  - #198 compute_privacy_energy_dashboard

Accessibility:
  - #362 build_colorblind_filter_css
  - #366 build_freeze_animations_css
  - #367 transform_bionic_reading_html (XSS-safe, strict CSP)
  - #368 build_night_kelvin_css
  - #369 PomodoroEyeCareTimer (20-20-20 + Pomodoro)
  - #370 WindowPinOpacityConfig
  - #376 WcagSpacingProfileStore (SC 1.4.12)
  - #379 check_unsaved_forms_before_close
  - #380 compute_rtl_layout_mirror
"""

from __future__ import annotations

import base64
import collections
import copy
import dataclasses
import datetime
import fnmatch
import html
import html.parser
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.parse
import uuid
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

STRICT_INTERNAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"
STRICT_INTERNAL_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
)

__all__ = [
    "STRICT_INTERNAL_CSP",
    "STRICT_INTERNAL_CSP_META",
    "THEME_PRESETS",
    "TYPOGRAPHY_PRESETS",
    "UI_DENSITY_PROFILES",
    "AnnotationHighlightStore",
    "LocalRagIndex",
    "MruTabStack",
    "PinnedFavoriteFolders",
    "PomodoroEyeCareTimer",
    "ScheduledSpaceRouter",
    "ShortcutBindingStore",
    "SiteVisualBoostStore",
    "SplitGridLayout",
    "TabAutoArchiver",
    "TabSnoozeStore",
    "TabTreeModel",
    "WcagSpacingProfileStore",
    "WebAppWindowSpec",
    "WindowPinOpacityConfig",
    "ZenModeState",
    "audit_bookmarks_health",
    "auto_group_tabs_by_topic",
    "build_colorblind_filter_css",
    "build_freeze_animations_css",
    "build_night_kelvin_css",
    "build_single_file_archive",
    "build_sync_scroll_js",
    "build_text_fragment_url",
    "build_vim_hints_js",
    "build_visual_timeline",
    "check_unsaved_forms_before_close",
    "compute_privacy_energy_dashboard",
    "compute_rtl_layout_mirror",
    "export_anki_tsv",
    "export_obsidian_clip",
    "fuzzy_rank_commands",
    "import_external_browser_bookmarks",
    "parse_text_fragment",
    "rsvp_tokenize",
    "summarize_text_extractive",
    "transform_bionic_reading_html",
    "validate_theme_tokens",
]

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_CTRL_KEEP_NEWLINE_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WORD_RE = re.compile(r"[a-zA-Z0-9\u00C0-\u024F][a-zA-Z0-9\u00C0-\u024F'_-]*")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n{2,}")
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_UNSAFE_CSS_RE = re.compile(
    r"(?:javascript\s*:|vbscript\s*:|expression\s*\(|@import\b|behavior\s*:|-moz-binding\s*:|</\s*style|url\s*\(\s*['\"]?\s*(?!data:image/(?:png|jpeg|gif|webp);base64,))",
    re.IGNORECASE,
)
_SAFE_SELECTOR_RE = re.compile(r"^[a-zA-Z0-9_.#:\[\]=*^$|~>+ ,\"'()-]{1,200}$")
_CHANNEL_RE = re.compile(r"^[a-zA-Z0-9_.:-]{1,64}$")
_TRACKING_PARAMS: Set[str] = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "ref_src",
}
_STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "com", "de", "des",
    "du", "en", "for", "from", "has", "have", "he", "her", "his", "http", "https",
    "in", "into", "is", "it", "its", "la", "le", "les", "more", "new", "not", "of",
    "on", "or", "org", "our", "out", "page", "that", "the", "their", "them", "this",
    "to", "un", "une", "was", "we", "were", "with", "www", "you", "your",
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _atomic_write_json(path: str, payload: Any) -> None:
    target = os.path.abspath(path)
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_v11_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _read_json_dict(path: str) -> Optional[Dict[str, Any]]:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _normalize_url(url: str, *, allow_xeno: bool = False) -> str:
    raw = str(url or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError("Invalid URL")
    parsed = urllib.parse.urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    allowed = ("http", "https", "xeno") if allow_xeno else ("http", "https")
    if scheme not in allowed:
        raise ValueError(f"Unsupported URL scheme: {scheme!r}")
    if scheme != "xeno" and not parsed.hostname:
        raise ValueError("URL must include a hostname")
    return raw


def _safe_href(url: str, *, allow_xeno: bool = True) -> str:
    try:
        return _normalize_url(url, allow_xeno=allow_xeno)
    except ValueError:
        return "#"


def _canonical_url_no_fragment(url: str) -> str:
    raw = str(url or "").strip()
    if not raw or _CTRL_RE.search(raw):
        return ""
    try:
        split = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    scheme = split.scheme.lower()
    host = (split.hostname or "").lower().rstrip(".")
    if not scheme:
        return ""
    try:
        port = split.port
    except ValueError:
        return ""
    default_port = 80 if scheme == "http" else (443 if scheme == "https" else None)
    if host:
        fmt_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
        netloc = f"{fmt_host}:{port}" if (port is not None and port != default_port) else fmt_host
    else:
        netloc = split.netloc
    path = split.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, netloc, path, split.query, ""))


def _normalize_domain(domain_or_url: str) -> str:
    raw = str(domain_or_url or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError("Invalid domain or URL")
    if "://" in raw:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower().rstrip(".")
    else:
        cand = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        parsed = urllib.parse.urlparse(f"https://{cand}")
        host = (parsed.hostname or "").lower().rstrip(".")
    if not host or len(host) > 255 or any(ch in host for ch in ("*", "/", "\\", "@", ";", ",", " ")):
        raise ValueError(f"Invalid hostname: {host!r}")
    return host


def _tokenize(text: str, *, drop_stopwords: bool = True) -> List[str]:
    tokens = [t.lower() for t in _WORD_RE.findall(str(text or ""))]
    if not drop_stopwords:
        return [t for t in tokens if len(t) >= 2]
    return [t for t in tokens if len(t) >= 2 and t not in _STOPWORDS]


def _js_str(value: str) -> str:
    return json.dumps(str(value)).replace("<", "\\u003c").replace(">", "\\u003e")


def _sanitize_css_text(css: str, max_bytes: int = 32768) -> str:
    raw = str(css or "")
    if _CTRL_KEEP_NEWLINE_RE.search(raw):
        raise ValueError("CSS contains control characters")
    if len(raw.encode("utf-8")) > max_bytes:
        raise ValueError(f"CSS exceeds {max_bytes} byte limit")
    if _UNSAFE_CSS_RE.search(raw):
        raise ValueError("CSS contains forbidden construct (script/import/expression/external url)")
    return raw


def _sanitize_css_selector(selector: str) -> str:
    sel = str(selector or "").strip()
    if not sel or _CTRL_RE.search(sel) or not _SAFE_SELECTOR_RE.match(sel):
        raise ValueError(f"Invalid CSS selector: {selector!r}")
    return sel


def _safe_data_image_url(data: bytes, mime: str) -> Optional[str]:
    clean_mime = mime.strip().lower()
    if clean_mime not in ("image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml"):
        return None
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{clean_mime};base64,{b64}"


def _hex_to_rgb(color: str) -> Tuple[int, int, int]:
    c = color.strip()
    if not _HEX_COLOR_RE.match(c):
        raise ValueError(f"Invalid hex color: {color!r}")
    hx = c[1:]
    if len(hx) == 3:
        return (int(hx[0] * 2, 16), int(hx[1] * 2, 16), int(hx[2] * 2, 16))
    return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))


def _relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def _chan(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def _contrast_ratio(c1: str, c2: str) -> float:
    l1 = _relative_luminance(_hex_to_rgb(c1))
    l2 = _relative_luminance(_hex_to_rgb(c2))
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return round((hi + 0.05) / (lo + 0.05), 2)


def _yaml_scalar(value: Any) -> str:
    return json.dumps(str(value if value is not None else ""), ensure_ascii=False)


def _parse_hhmm(value: str) -> int:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(value or ""))
    if not m:
        raise ValueError(f"Invalid HH:MM time: {value!r}")
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Time out of range: {value!r}")
    return hh * 60 + mm


def _wrap_html_doc(title: str, body_html: str, extra_css: str = "") -> str:
    css = (
        "body{margin:0;padding:24px;background:#0b0c0f;color:#f2ede4;"
        "font-family:ui-sans-serif,system-ui,-apple-system,sans-serif;line-height:1.55;}"
        "main{max-width:960px;margin:0 auto;}"
        "a{color:#d4a359;}"
        f"{extra_css}"
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        f"{STRICT_INTERNAL_CSP_META}\n"
        f"<title>{_esc(title)}</title>\n"
        f"<style>{css}</style>\n"
        "</head>\n"
        f"<body><main>{body_html}</main></body>\n"
        "</html>\n"
    )


# ---------------------------------------------------------------------------
# Workspaces & Tabs (#122 - #139)
# ---------------------------------------------------------------------------


class TabAutoArchiver:
    """#122 Auto-archive stale inactive tabs while sparing pinned/audible/exempt tabs."""

    def __init__(
        self,
        max_idle_seconds: float = 86400.0,
        *,
        storage_path: Optional[str] = None,
        exempt_domains: Optional[Sequence[str]] = None,
    ) -> None:
        if max_idle_seconds <= 0:
            raise ValueError("max_idle_seconds must be > 0")
        self.max_idle_seconds = float(max_idle_seconds)
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._exempt_domains: Set[str] = set()
        for d in exempt_domains or ():
            try:
                self._exempt_domains.add(_normalize_domain(d))
            except ValueError:
                continue
        self._archived: List[Dict[str, Any]] = []
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    def _is_exempt(self, tab: Mapping[str, Any]) -> bool:
        if tab.get("pinned") or tab.get("active") or tab.get("audible") or tab.get("playing_audio"):
            return True
        if tab.get("exempt") or tab.get("keep_open"):
            return True
        url = str(tab.get("url") or "")
        if url:
            try:
                host = _normalize_domain(url)
            except ValueError:
                return False
            for dom in self._exempt_domains:
                if host == dom or host.endswith(f".{dom}"):
                    return True
        return False

    def evaluate(
        self,
        tabs: Sequence[Mapping[str, Any]],
        *,
        now: Optional[float] = None,
    ) -> Dict[str, List[Dict[str, Any]]]:
        ts = time.time() if now is None else float(now)
        active: List[Dict[str, Any]] = []
        to_archive: List[Dict[str, Any]] = []
        for tab in tabs:
            rec = copy.deepcopy(dict(tab))
            if self._is_exempt(rec):
                active.append(rec)
                continue
            last_active = float(rec.get("last_active_at", rec.get("created_at", ts)))
            if (ts - last_active) >= self.max_idle_seconds:
                to_archive.append(rec)
            else:
                active.append(rec)
        return {"active": active, "to_archive": to_archive}

    def archive_stale(
        self,
        tabs: Sequence[Mapping[str, Any]],
        *,
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        ts = time.time() if now is None else float(now)
        res = self.evaluate(tabs, now=ts)
        newly: List[Dict[str, Any]] = []
        for item in res["to_archive"]:
            entry = {
                "id": str(item.get("id") or uuid.uuid4().hex),
                "url": str(item.get("url") or ""),
                "title": str(item.get("title") or item.get("url") or ""),
                "space": str(item.get("space") or "default"),
                "archived_at": ts,
            }
            self._archived.append(entry)
            newly.append(copy.deepcopy(entry))
        if newly and self._storage_path:
            self.save()
        return newly

    def list_archived(self) -> List[Dict[str, Any]]:
        out = [copy.deepcopy(a) for a in self._archived]
        out.sort(key=lambda r: float(r.get("archived_at", 0.0)), reverse=True)
        return out

    def restore(self, tab_id_or_url: str) -> Optional[Dict[str, Any]]:
        key = str(tab_id_or_url or "").strip()
        for idx, item in enumerate(self._archived):
            if item.get("id") == key or item.get("url") == key:
                popped = self._archived.pop(idx)
                if self._storage_path:
                    self.save()
                return copy.deepcopy(popped)
        return None

    def prune_archived(
        self,
        max_age_seconds: float = 30 * 86400.0,
        *,
        now: Optional[float] = None,
    ) -> int:
        ts = time.time() if now is None else float(now)
        before = len(self._archived)
        self._archived = [
            a for a in self._archived if (ts - float(a.get("archived_at", ts))) < max_age_seconds
        ]
        removed = before - len(self._archived)
        if removed and self._storage_path:
            self.save()
        return removed

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for TabAutoArchiver.save()")
        _atomic_write_json(
            target,
            {
                "version": 1,
                "max_idle_seconds": self.max_idle_seconds,
                "exempt_domains": sorted(self._exempt_domains),
                "archived": self._archived,
            },
        )

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        raw_idle = doc.get("max_idle_seconds")
        if isinstance(raw_idle, (int, float)) and not isinstance(raw_idle, bool) and float(raw_idle) > 0:
            self.max_idle_seconds = float(raw_idle)
        raw_arch = doc.get("archived", [])
        if isinstance(raw_arch, list):
            self._archived = [a for a in raw_arch if isinstance(a, dict) and a.get("url")]
        raw_ex = doc.get("exempt_domains", [])
        if isinstance(raw_ex, list):
            for d in raw_ex:
                try:
                    self._exempt_domains.add(_normalize_domain(str(d)))
                except ValueError:
                    continue


class SplitGridLayout:
    """#124 Split-view grid layout calculator supporting 1x1, 1x2, 2x1, 2x2, and 3-col."""

    SUPPORTED_MODES: Dict[str, Tuple[int, int]] = {
        "1x1": (1, 1),
        "1x2": (1, 2),
        "2x1": (2, 1),
        "2x2": (2, 2),
        "3-col": (1, 3),
    }

    def __init__(
        self,
        mode: str = "2x2",
        *,
        gap_px: int = 4,
        col_ratios: Optional[Sequence[float]] = None,
        row_ratios: Optional[Sequence[float]] = None,
    ) -> None:
        norm = str(mode or "").strip().lower().replace("_", "-")
        if norm == "3col":
            norm = "3-col"
        if norm not in self.SUPPORTED_MODES:
            raise ValueError(f"Unsupported split grid mode: {mode!r}")
        if gap_px < 0:
            raise ValueError("gap_px must be >= 0")
        rows, cols = self.SUPPORTED_MODES[norm]
        self.mode = norm
        self.rows = rows
        self.cols = cols
        self.gap_px = int(gap_px)
        self.col_ratios = self._norm_ratios(col_ratios, cols)
        self.row_ratios = self._norm_ratios(row_ratios, rows)

    @staticmethod
    def _norm_ratios(ratios: Optional[Sequence[float]], count: int) -> Tuple[float, ...]:
        if ratios is None:
            return tuple(1.0 / count for _ in range(count))
        vals = [float(v) for v in ratios]
        if len(vals) != count or any(v <= 0 or not math.isfinite(v) for v in vals):
            raise ValueError(f"Expected {count} positive finite ratios")
        total = sum(vals)
        return tuple(v / total for v in vals)

    def compute_rects(self, total_width: int, total_height: int) -> List[Dict[str, int]]:
        w = int(total_width)
        h = int(total_height)
        if w <= 0 or h <= 0:
            raise ValueError("Viewport dimensions must be positive")
        avail_w = max(0, w - self.gap_px * (self.cols - 1))
        avail_h = max(0, h - self.gap_px * (self.rows - 1))

        col_widths = [int(avail_w * r) for r in self.col_ratios]
        if col_widths:
            col_widths[-1] += avail_w - sum(col_widths)
        row_heights = [int(avail_h * r) for r in self.row_ratios]
        if row_heights:
            row_heights[-1] += avail_h - sum(row_heights)

        rects: List[Dict[str, int]] = []
        y = 0
        idx = 0
        for r in range(self.rows):
            x = 0
            rh = max(0, row_heights[r])
            for c in range(self.cols):
                cw = max(0, col_widths[c])
                rects.append(
                    {"index": idx, "row": r, "col": c, "x": x, "y": y, "width": cw, "height": rh}
                )
                x += cw + self.gap_px
                idx += 1
            y += rh + self.gap_px
        return rects

    def assign_tabs(self, tab_ids: Sequence[str]) -> List[Dict[str, Any]]:
        capacity = self.rows * self.cols
        slots: List[Dict[str, Any]] = []
        for i in range(capacity):
            slots.append(
                {
                    "index": i,
                    "row": i // self.cols,
                    "col": i % self.cols,
                    "tab_id": str(tab_ids[i]) if i < len(tab_ids) else None,
                }
            )
        return slots

    def build_css_grid(self) -> str:
        cols_css = " ".join(f"{r:.4f}fr" for r in self.col_ratios)
        rows_css = " ".join(f"{r:.4f}fr" for r in self.row_ratios)
        return (
            f"display: grid; grid-template-columns: {cols_css}; "
            f"grid-template-rows: {rows_css}; gap: {self.gap_px}px;"
        )


class ScheduledSpaceRouter:
    """#125 Time-of-day, weekday & URL-pattern router assigning active workspace."""

    def __init__(self, *, default_space: str = "personal", storage_path: Optional[str] = None) -> None:
        self.default_space = str(default_space or "personal").strip() or "personal"
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._rules: List[Dict[str, Any]] = []
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    def add_rule(
        self,
        space: str,
        *,
        start_time: str = "09:00",
        end_time: str = "17:00",
        days: Optional[Sequence[int]] = None,
        priority: int = 0,
        name: str = "",
        url_patterns: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        clean_space = str(space or "").strip()
        if not clean_space:
            raise ValueError("space must be non-empty")
        start_min = _parse_hhmm(start_time)
        end_min = _parse_hhmm(end_time)
        clean_days = sorted({int(d) for d in (days if days is not None else range(7))})
        if any(d < 0 or d > 6 for d in clean_days):
            raise ValueError("days entries must be in 0..6 (Mon=0..Sun=6)")
        rule: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "name": str(name or f"{clean_space} ({start_time}-{end_time})").strip(),
            "space": clean_space,
            "start_time": f"{start_min // 60:02d}:{start_min % 60:02d}",
            "end_time": f"{end_min // 60:02d}:{end_min % 60:02d}",
            "days": clean_days,
            "priority": int(priority),
            "url_patterns": [str(p).strip().lower() for p in (url_patterns or ()) if str(p).strip()],
        }
        self._rules.append(rule)
        if self._storage_path:
            self.save()
        return copy.deepcopy(rule)

    def remove_rule(self, rule_id: str) -> bool:
        before = len(self._rules)
        self._rules = [r for r in self._rules if r.get("id") != rule_id]
        changed = len(self._rules) != before
        if changed and self._storage_path:
            self.save()
        return changed

    def list_rules(self) -> List[Dict[str, Any]]:
        return [copy.deepcopy(r) for r in sorted(self._rules, key=lambda x: -int(x.get("priority", 0)))]

    def resolve_space(
        self,
        when: Optional[datetime.datetime] = None,
        *,
        url: str = "",
    ) -> str:
        dt = when if when is not None else datetime.datetime.now()
        cur_min = dt.hour * 60 + dt.minute
        weekday = dt.weekday()
        url_low = str(url or "").strip().lower()
        host_low = ""
        if url_low:
            try:
                host_low = _normalize_domain(url_low)
            except ValueError:
                host_low = ""

        candidates = sorted(self._rules, key=lambda x: int(x.get("priority", 0)), reverse=True)
        for rule in candidates:
            days = rule.get("days", list(range(7)))
            start_min = _parse_hhmm(rule["start_time"])
            end_min = _parse_hhmm(rule["end_time"])
            if start_min <= end_min:
                time_ok = weekday in days and start_min <= cur_min < end_min
            else:
                # Overnight window (e.g., 22:00 - 06:00)
                prev_day = (weekday - 1) % 7
                time_ok = (weekday in days and cur_min >= start_min) or (prev_day in days and cur_min < end_min)
            if not time_ok:
                continue
            patterns = rule.get("url_patterns") or []
            if patterns:
                if not url_low:
                    continue
                if not any(
                    fnmatch.fnmatch(host_low, p) or fnmatch.fnmatch(url_low, p) for p in patterns
                ):
                    continue
            return str(rule["space"])
        return self.default_space

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for ScheduledSpaceRouter.save()")
        _atomic_write_json(target, {"version": 1, "default_space": self.default_space, "rules": self._rules})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        if isinstance(doc.get("default_space"), str) and doc["default_space"].strip():
            self.default_space = doc["default_space"].strip()
        raw = doc.get("rules", [])
        if isinstance(raw, list):
            self._rules = [r for r in raw if isinstance(r, dict) and r.get("space") and r.get("start_time") and r.get("end_time")]


class PinnedFavoriteFolders:
    """#126 Arc-style pinned favorite folders per workspace."""

    def __init__(self, *, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._folders: Dict[str, Dict[str, Any]] = {}
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    def pin_folder(
        self,
        folder_id: str,
        title: str,
        *,
        space: str = "default",
        color: str = "#d4a359",
        order: Optional[int] = None,
    ) -> Dict[str, Any]:
        fid = str(folder_id or "").strip()
        clean_title = str(title or "").strip()
        if not fid or not clean_title:
            raise ValueError("folder_id and title must be non-empty")
        clean_color = color if _HEX_COLOR_RE.match(str(color or "")) else "#d4a359"
        existing = self._folders.get(fid)
        pos = int(order) if order is not None else (
            int(existing["order"]) if existing else len(self._folders)
        )
        folder: Dict[str, Any] = {
            "folder_id": fid,
            "title": clean_title,
            "space": str(space or "default").strip() or "default",
            "color": clean_color,
            "order": pos,
            "items": copy.deepcopy(existing["items"]) if existing else [],
        }
        self._folders[fid] = folder
        if self._storage_path:
            self.save()
        return copy.deepcopy(folder)

    def unpin_folder(self, folder_id: str, *, space: Optional[str] = None) -> bool:
        rec = self._folders.get(folder_id)
        if not rec:
            return False
        if space is not None and rec.get("space") != space:
            return False
        del self._folders[folder_id]
        if self._storage_path:
            self.save()
        return True

    def add_item(self, folder_id: str, url: str, title: str = "") -> Dict[str, Any]:
        folder = self._folders.get(folder_id)
        if not folder:
            raise KeyError(f"Unknown pinned folder: {folder_id!r}")
        clean_url = _normalize_url(url, allow_xeno=True)
        for it in folder["items"]:
            if it["url"] == clean_url:
                if title:
                    it["title"] = str(title).strip()
                if self._storage_path:
                    self.save()
                return copy.deepcopy(it)
        item = {"url": clean_url, "title": str(title or clean_url).strip()}
        folder["items"].append(item)
        if self._storage_path:
            self.save()
        return copy.deepcopy(item)

    def remove_item(self, folder_id: str, url: str) -> bool:
        folder = self._folders.get(folder_id)
        if not folder:
            return False
        before = len(folder["items"])
        folder["items"] = [i for i in folder["items"] if i.get("url") != url]
        changed = len(folder["items"]) != before
        if changed and self._storage_path:
            self.save()
        return changed

    def reorder(self, folder_ids: Sequence[str], *, space: str = "default") -> List[Dict[str, Any]]:
        pos = 0
        for fid in folder_ids:
            rec = self._folders.get(fid)
            if rec and rec.get("space") == space:
                rec["order"] = pos
                pos += 1
        for rec in sorted(self._folders.values(), key=lambda x: int(x.get("order", 0))):
            if rec.get("space") == space and rec["folder_id"] not in folder_ids:
                rec["order"] = pos
                pos += 1
        if self._storage_path:
            self.save()
        return self.list_folders(space=space)

    def list_folders(self, *, space: Optional[str] = None) -> List[Dict[str, Any]]:
        out = [
            copy.deepcopy(f)
            for f in self._folders.values()
            if space is None or f.get("space") == space
        ]
        out.sort(key=lambda x: (int(x.get("order", 0)), str(x.get("title", ""))))
        return out

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for PinnedFavoriteFolders.save()")
        _atomic_write_json(target, {"version": 1, "folders": list(self._folders.values())})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        raw = doc.get("folders", [])
        if isinstance(raw, list):
            self._folders = {
                str(f["folder_id"]): f
                for f in raw
                if isinstance(f, dict) and f.get("folder_id") and f.get("title")
            }


class SiteVisualBoostStore:
    """#127 CSS-only per-domain visual boosts (strictly zero JavaScript)."""

    def __init__(self, *, storage_path: Optional[str] = None, max_css_bytes: int = 32768) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._max_css_bytes = int(max_css_bytes)
        self._boosts: Dict[str, Dict[str, Any]] = {}
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    def set_boost(
        self,
        domain_or_url: str,
        css: str = "",
        *,
        enabled: bool = True,
        hidden_selectors: Optional[Sequence[str]] = None,
        font_family: str = "",
        font_scale: float = 1.0,
    ) -> Dict[str, Any]:
        host = _normalize_domain(domain_or_url)
        clean_css = _sanitize_css_text(css, max_bytes=self._max_css_bytes)
        clean_selectors = [_sanitize_css_selector(s) for s in (hidden_selectors or ())]
        clean_font = str(font_family or "").strip()
        if clean_font and (_CTRL_RE.search(clean_font) or ";" in clean_font or "{" in clean_font or "}" in clean_font):
            raise ValueError("Invalid font_family")
        scale = float(font_scale)
        if not (0.5 <= scale <= 3.0):
            raise ValueError("font_scale must be within [0.5, 3.0]")
        rec: Dict[str, Any] = {
            "domain": host,
            "enabled": bool(enabled),
            "css": clean_css,
            "hidden_selectors": clean_selectors,
            "font_family": clean_font,
            "font_scale": round(scale, 3),
            "updated_at": time.time(),
        }
        self._boosts[host] = rec
        if self._storage_path:
            self.save()
        return copy.deepcopy(rec)

    def get_boost(self, domain_or_url: str) -> Optional[Dict[str, Any]]:
        try:
            host = _normalize_domain(domain_or_url)
        except ValueError:
            return None
        rec = self._boosts.get(host)
        return copy.deepcopy(rec) if rec else None

    def compile_css(self, domain_or_url: str) -> str:
        rec = self.get_boost(domain_or_url)
        if not rec or not rec.get("enabled"):
            return ""
        parts: List[str] = []
        sels = rec.get("hidden_selectors") or []
        if sels:
            parts.append(f"{', '.join(sels)} {{ display: none !important; }}")
        font_rules: List[str] = []
        if rec.get("font_family"):
            safe_font = rec["font_family"].replace('"', "").replace("'", "")
            font_rules.append(f'font-family: "{safe_font}", sans-serif !important;')
        scale = float(rec.get("font_scale", 1.0))
        if abs(scale - 1.0) > 1e-4:
            font_rules.append(f"font-size: {scale * 100:.1f}% !important;")
        if font_rules:
            parts.append(f"html, body {{ {' '.join(font_rules)} }}")
        if rec.get("css"):
            parts.append(str(rec["css"]).strip())
        return "\n".join(parts)

    def toggle(self, domain_or_url: str, enabled: bool) -> bool:
        try:
            host = _normalize_domain(domain_or_url)
        except ValueError:
            return False
        rec = self._boosts.get(host)
        if not rec:
            return False
        rec["enabled"] = bool(enabled)
        rec["updated_at"] = time.time()
        if self._storage_path:
            self.save()
        return True

    def delete(self, domain_or_url: str) -> bool:
        try:
            host = _normalize_domain(domain_or_url)
        except ValueError:
            return False
        if host not in self._boosts:
            return False
        del self._boosts[host]
        if self._storage_path:
            self.save()
        return True

    def list_boosts(self) -> List[Dict[str, Any]]:
        return [copy.deepcopy(self._boosts[k]) for k in sorted(self._boosts)]

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for SiteVisualBoostStore.save()")
        _atomic_write_json(target, {"version": 1, "boosts": self._boosts})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        raw = doc.get("boosts", {})
        if isinstance(raw, dict):
            loaded: Dict[str, Dict[str, Any]] = {}
            for k, v in raw.items():
                if not isinstance(v, dict):
                    continue
                try:
                    host = _normalize_domain(str(k))
                    css = _sanitize_css_text(str(v.get("css") or ""), max_bytes=self._max_css_bytes)
                    sels = [_sanitize_css_selector(s) for s in (v.get("hidden_selectors") or ())]
                except ValueError:
                    continue
                loaded[host] = {
                    "domain": host,
                    "enabled": bool(v.get("enabled", True)),
                    "css": css,
                    "hidden_selectors": sels,
                    "font_family": str(v.get("font_family") or ""),
                    "font_scale": float(v.get("font_scale", 1.0)),
                    "updated_at": float(v.get("updated_at", 0.0)),
                }
            self._boosts = loaded


def _subsequence_score(needle: str, haystack: str) -> Tuple[float, List[int]]:
    if not needle:
        return (0.0, [])
    low_h = haystack.lower()
    pos = low_h.find(needle)
    if pos >= 0:
        positions = list(range(pos, pos + len(needle)))
        score = 40.0
        if pos == 0:
            score += 30.0
        elif low_h[pos - 1] in " -_/:":
            score += 18.0
        if needle == low_h:
            score += 40.0
        score += max(0.0, 15.0 - pos * 0.5)
        return (score, positions)

    # Greedy subsequence match with boundary & adjacency bonuses
    positions = []
    idx = 0
    score = 0.0
    prev = -2
    for ch in needle:
        found = low_h.find(ch, idx)
        if found < 0:
            return (0.0, [])
        positions.append(found)
        score += 5.0
        if found == prev + 1:
            score += 6.0
        if found == 0 or low_h[found - 1] in " -_/:":
            score += 8.0
        prev = found
        idx = found + 1
    gap_penalty = (positions[-1] - positions[0] + 1 - len(needle)) * 0.5
    return (max(1.0, score - gap_penalty), positions)


def fuzzy_rank_commands(
    query: str,
    commands: Sequence[Mapping[str, Any]],
    *,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """#129 Fuzzy-rank command palette entries by label, category, keywords & shortcut."""
    q = str(query or "").strip().lower()
    cap = max(0, int(limit))
    if cap == 0:
        return []
    ranked: List[Dict[str, Any]] = []
    for cmd in commands:
        item = copy.deepcopy(dict(cmd))
        label = str(item.get("title") or item.get("label") or item.get("id") or "")
        cat = str(item.get("category") or "")
        keywords = " ".join(str(k) for k in (item.get("keywords") or ()))
        keys = str(item.get("keys") or item.get("shortcut") or "")
        boost = float(item.get("priority", 0.0)) + min(10.0, float(item.get("usage_count", 0.0)) * 0.5)
        if not q:
            item["score"] = round(boost, 3)
            item["match_positions"] = []
            ranked.append(item)
            continue

        s_label, pos_label = _subsequence_score(q, label)
        s_cat, _ = _subsequence_score(q, cat)
        s_kw, _ = _subsequence_score(q, keywords)
        s_keys, _ = _subsequence_score(q, keys)
        token_bonus = 0.0
        tokens = q.split()
        hay_all = f"{label} {cat} {keywords} {keys}".lower()
        if len(tokens) > 1 and all(t in hay_all for t in tokens):
            token_bonus = 25.0
        best = max(s_label * 1.4, s_kw * 1.0, s_cat * 0.8, s_keys * 0.9, token_bonus)
        if best <= 0.0:
            continue
        item["score"] = round(best + token_bonus + boost * 0.25, 3)
        item["match_positions"] = pos_label
        ranked.append(item)

    ranked.sort(
        key=lambda r: (-float(r["score"]), str(r.get("title") or r.get("label") or r.get("id") or "").lower())
    )
    return ranked[:cap]


def build_visual_timeline(
    events: Sequence[Mapping[str, Any]],
    *,
    bucket_minutes: int = 60,
    include_html: bool = False,
) -> Dict[str, Any]:
    """#130 Aggregate browsing events into chronological buckets with optional strict-CSP HTML."""
    bmin = max(1, int(bucket_minutes))
    bsec = bmin * 60
    buckets_map: Dict[int, List[Dict[str, Any]]] = collections.defaultdict(list)
    domain_counts: collections.Counter[str] = collections.Counter()

    for ev in events:
        ts = float(ev.get("timestamp", ev.get("ts", 0.0)))
        url = str(ev.get("url") or "")
        title = str(ev.get("title") or url or "Untitled")
        host = "internal"
        if url:
            try:
                parsed = urllib.parse.urlparse(url)
                if parsed.scheme.lower() in ("http", "https") and parsed.hostname:
                    host = parsed.hostname.lower().rstrip(".")
                elif parsed.scheme.lower() == "xeno":
                    host = "xeno"
            except ValueError:
                host = "other"
        domain_counts[host] += 1
        bucket_key = int(ts // bsec) * bsec
        buckets_map[bucket_key].append(
            {
                "timestamp": ts,
                "url": _safe_href(url) if url else "",
                "title": title,
                "domain": host,
            }
        )

    buckets: List[Dict[str, Any]] = []
    for bkey in sorted(buckets_map.keys(), reverse=True):
        items = sorted(buckets_map[bkey], key=lambda x: x["timestamp"], reverse=True)
        label = datetime.datetime.fromtimestamp(bkey, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        buckets.append(
            {
                "bucket_start": float(bkey),
                "label": label,
                "count": len(items),
                "items": items,
            }
        )

    result: Dict[str, Any] = {
        "total_events": len(events),
        "bucket_minutes": bmin,
        "domains": dict(domain_counts.most_common()),
        "buckets": buckets,
    }
    if include_html:
        sections: List[str] = ["<h1>Browsing Timeline</h1>"]
        for b in buckets:
            rows = "".join(
                f'<li><span class="dom">{_esc(it["domain"])}</span> '
                f'<a href="{_esc(_safe_href(it["url"]))}">{_esc(it["title"])}</a></li>'
                for it in b["items"]
            )
            sections.append(
                f'<section><h2>{_esc(b["label"])} ({b["count"]})</h2><ul>{rows}</ul></section>'
            )
        result["html"] = _wrap_html_doc(
            "XENO Timeline",
            "\n".join(sections),
            ".dom{color:#d4a359;font-size:12px;margin-right:8px;}ul{padding-left:18px;}",
        )
    return result


def auto_group_tabs_by_topic(
    tabs: Sequence[Mapping[str, Any]],
    *,
    min_group_size: int = 2,
    max_groups: int = 12,
    similarity_threshold: float = 0.22,
) -> List[Dict[str, Any]]:
    """#131 Local pure-stdlib TF-IDF cosine + domain clustering for open tabs."""
    if not tabs:
        return []
    n = len(tabs)
    doc_tokens: List[List[str]] = []
    doc_hosts: List[str] = []
    df: collections.Counter[str] = collections.Counter()

    for tab in tabs:
        url = str(tab.get("url") or "")
        title = str(tab.get("title") or "")
        host = ""
        path_text = ""
        if url:
            try:
                p = urllib.parse.urlparse(url)
                host = (p.hostname or "").lower().rstrip(".")
                path_text = p.path.replace("/", " ").replace("-", " ").replace("_", " ")
            except ValueError:
                pass
        toks = _tokenize(f"{title} {host.replace('.', ' ')} {path_text}")
        doc_tokens.append(toks)
        doc_hosts.append(host)
        for t in set(toks):
            df[t] += 1

    # Compute TF-IDF vectors
    vecs: List[Dict[str, float]] = []
    for toks in doc_tokens:
        if not toks:
            vecs.append({})
            continue
        tf = collections.Counter(toks)
        vec: Dict[str, float] = {}
        for term, count in tf.items():
            idf = math.log((n + 1.0) / (df[term] + 1.0)) + 1.0
            vec[term] = (1.0 + math.log(count)) * idf
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vecs.append({k: v / norm for k, v in vec.items()})

    def _sim(i: int, j: int) -> float:
        vi, vj = vecs[i], vecs[j]
        cos = sum(val * vj[k] for k, val in vi.items() if k in vj) if vi and vj else 0.0
        if doc_hosts[i] and doc_hosts[i] == doc_hosts[j]:
            cos = min(1.0, cos + 0.35)
        return cos

    clusters: List[List[int]] = []
    assigned = [False] * n
    for i in range(n):
        if assigned[i]:
            continue
        cluster = [i]
        assigned[i] = True
        for j in range(i + 1, n):
            if assigned[j]:
                continue
            if max(_sim(j, member) for member in cluster) >= similarity_threshold:
                cluster.append(j)
                assigned[j] = True
        clusters.append(cluster)

    groups: List[Dict[str, Any]] = []
    for idxs in clusters:
        if len(idxs) < min_group_size:
            continue
        kw_scores: Dict[str, float] = collections.defaultdict(float)
        for i in idxs:
            for k, v in vecs[i].items():
                kw_scores[k] += v
        top_kws = [k for k, _ in sorted(kw_scores.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        hosts = collections.Counter(doc_hosts[i] for i in idxs if doc_hosts[i])
        top_host = hosts.most_common(1)[0][0] if hosts else ""
        label = top_kws[0].title() if top_kws else (top_host or "Group")
        pair_sims = [
            _sim(idxs[a], idxs[b])
            for a in range(len(idxs))
            for b in range(a + 1, len(idxs))
        ]
        cohesion = round(sum(pair_sims) / len(pair_sims), 3) if pair_sims else 1.0
        groups.append(
            {
                "group_id": f"grp-{len(groups) + 1}",
                "label": label,
                "keywords": top_kws,
                "cohesion": cohesion,
                "tabs": [copy.deepcopy(dict(tabs[i])) for i in idxs],
            }
        )

    groups.sort(key=lambda g: (-len(g["tabs"]), -float(g["cohesion"]), g["label"]))
    return groups[: max(0, int(max_groups))]


class MruTabStack:
    """#132 Most-recently-used tab stack with Ctrl+Tab / Ctrl+Shift+Tab cycling."""

    def __init__(self, initial: Optional[Sequence[str]] = None) -> None:
        self._stack: List[str] = []
        if initial:
            for tid in initial:
                self.visit(tid)

    def visit(self, tab_id: str) -> None:
        tid = str(tab_id or "").strip()
        if not tid:
            return
        if tid in self._stack:
            self._stack.remove(tid)
        self._stack.insert(0, tid)

    def remove(self, tab_id: str) -> bool:
        tid = str(tab_id or "").strip()
        if tid not in self._stack:
            return False
        self._stack.remove(tid)
        return True

    def current(self) -> Optional[str]:
        return self._stack[0] if self._stack else None

    def peek(self, offset: int = 1) -> Optional[str]:
        if not self._stack:
            return None
        return self._stack[offset % len(self._stack)]

    def cycle(self, steps: int = 1, *, from_tab: Optional[str] = None) -> Optional[str]:
        if not self._stack:
            return None
        base_idx = 0
        if from_tab is not None and from_tab in self._stack:
            base_idx = self._stack.index(from_tab)
        return self._stack[(base_idx + int(steps)) % len(self._stack)]

    def sync(self, open_tab_ids: Sequence[str]) -> None:
        alive = {str(t) for t in open_tab_ids}
        self._stack = [t for t in self._stack if t in alive]
        for tid in open_tab_ids:
            s = str(tid)
            if s and s not in self._stack:
                self._stack.append(s)

    def order(self) -> List[str]:
        return list(self._stack)

    def clear(self) -> None:
        self._stack.clear()

    def to_list(self) -> List[str]:
        return list(self._stack)

    @classmethod
    def from_list(cls, items: Sequence[str]) -> MruTabStack:
        obj = cls()
        seen: Set[str] = set()
        for tid in items:
            s = str(tid or "").strip()
            if s and s not in seen:
                seen.add(s)
                obj._stack.append(s)
        return obj


@dataclasses.dataclass
class ZenModeState:
    """#133 Focus / Zen mode chrome visibility state."""

    enabled: bool = False
    hide_tab_bar: bool = True
    hide_toolbar: bool = True
    hide_bookmarks: bool = True
    hide_sidebar: bool = True
    hide_status_bar: bool = True
    dim_background: bool = False

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        return self.enabled

    def enter(self) -> None:
        self.enabled = True

    def exit(self) -> None:
        self.enabled = False

    def visible_chrome(self) -> Dict[str, bool]:
        if not self.enabled:
            return {
                "tab_bar": True,
                "toolbar": True,
                "bookmarks": True,
                "sidebar": True,
                "status_bar": True,
            }
        return {
            "tab_bar": not self.hide_tab_bar,
            "toolbar": not self.hide_toolbar,
            "bookmarks": not self.hide_bookmarks,
            "sidebar": not self.hide_sidebar,
            "status_bar": not self.hide_status_bar,
        }

    def build_css(self) -> str:
        if not self.enabled:
            return ""
        hidden: List[str] = []
        vis = self.visible_chrome()
        for part, shown in vis.items():
            if not shown:
                hidden.append(f".xeno-{part.replace('_', '-')}")
        rules: List[str] = []
        if hidden:
            rules.append(f"{', '.join(hidden)} {{ display: none !important; }}")
        if self.dim_background:
            rules.append("body { background: #000000 !important; }")
        return "\n".join(rules)

    def to_dict(self) -> Dict[str, bool]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ZenModeState:
        return cls(
            enabled=bool(data.get("enabled", False)),
            hide_tab_bar=bool(data.get("hide_tab_bar", True)),
            hide_toolbar=bool(data.get("hide_toolbar", True)),
            hide_bookmarks=bool(data.get("hide_bookmarks", True)),
            hide_sidebar=bool(data.get("hide_sidebar", True)),
            hide_status_bar=bool(data.get("hide_status_bar", True)),
            dim_background=bool(data.get("dim_background", False)),
        )


def parse_text_fragment(url: str) -> List[Dict[str, Optional[str]]]:
    """#134 Parse W3C ``#:~:text=`` Scroll-to-Text Fragment directives from a URL."""
    raw = str(url or "")
    if ":~:text=" not in raw:
        return []
    frag = raw.split(":~:", 1)[1]
    directives: List[Dict[str, Optional[str]]] = []
    for part in frag.split("&"):
        if not part.startswith("text="):
            continue
        spec = part[5:]
        if not spec:
            continue
        prefix: Optional[str] = None
        suffix: Optional[str] = None
        text_end: Optional[str] = None
        tokens = spec.split(",")
        if tokens and tokens[0].endswith("-"):
            prefix = urllib.parse.unquote(tokens.pop(0)[:-1])
        if tokens and tokens[-1].startswith("-"):
            suffix = urllib.parse.unquote(tokens.pop()[1:])
        if not tokens:
            continue
        text_start = urllib.parse.unquote(tokens[0])
        if len(tokens) >= 2:
            text_end = urllib.parse.unquote(tokens[1])
        directives.append(
            {
                "prefix": prefix,
                "text_start": text_start,
                "text_end": text_end,
                "suffix": suffix,
            }
        )
    return directives


def build_text_fragment_url(
    url: str,
    text_start: str,
    *,
    text_end: Optional[str] = None,
    prefix: Optional[str] = None,
    suffix: Optional[str] = None,
) -> str:
    """#134 Build a validated URL carrying a W3C ``#:~:text=`` fragment directive."""
    clean_url = _normalize_url(url, allow_xeno=True)
    start = str(text_start or "").strip()
    if not start:
        raise ValueError("text_start must be non-empty")

    def _enc(val: str) -> str:
        return urllib.parse.quote(val, safe="").replace("-", "%2D").replace(",", "%2C")

    parts: List[str] = []
    if prefix:
        parts.append(f"{_enc(prefix)}-")
    parts.append(_enc(start))
    if text_end:
        parts.append(_enc(text_end))
    if suffix:
        parts.append(f"-{_enc(suffix)}")
    base = clean_url.split(":~:", 1)[0]
    if "#" in base:
        return f"{base}:~:text={','.join(parts)}"
    return f"{base}#:~:text={','.join(parts)}"


class TabSnoozeStore:
    """#135 Snooze tabs to reappear at a scheduled wake-up timestamp."""

    _PRESETS_SEC: Dict[str, float] = {
        "30m": 1800.0,
        "1h": 3600.0,
        "3h": 10800.0,
        "6h": 21600.0,
        "tomorrow": 86400.0,
        "1d": 86400.0,
        "weekend": 3 * 86400.0,
        "1w": 7 * 86400.0,
    }

    def __init__(self, *, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._items: List[Dict[str, Any]] = []
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    def snooze(
        self,
        url: str,
        title: str = "",
        *,
        wake_at: Optional[float] = None,
        duration: Optional[Union[str, float]] = None,
        now: Optional[float] = None,
        note: str = "",
    ) -> Dict[str, Any]:
        clean_url = _normalize_url(url, allow_xeno=True)
        ts = time.time() if now is None else float(now)
        if wake_at is not None:
            target = float(wake_at)
        elif duration is not None:
            if isinstance(duration, str):
                key = duration.strip().lower()
                if key not in self._PRESETS_SEC:
                    raise ValueError(f"Unknown snooze duration preset: {duration!r}")
                target = ts + self._PRESETS_SEC[key]
            else:
                if float(duration) <= 0:
                    raise ValueError("duration must be > 0")
                target = ts + float(duration)
        else:
            target = ts + self._PRESETS_SEC["1h"]

        item: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "url": clean_url,
            "title": str(title or clean_url).strip(),
            "note": str(note or "").strip(),
            "snoozed_at": ts,
            "wake_at": target,
        }
        self._items.append(item)
        if self._storage_path:
            self.save()
        return copy.deepcopy(item)

    def pop_due(self, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
        ts = time.time() if now is None else float(now)
        due: List[Dict[str, Any]] = []
        keep: List[Dict[str, Any]] = []
        for it in self._items:
            if float(it.get("wake_at", 0.0)) <= ts:
                due.append(copy.deepcopy(it))
            else:
                keep.append(it)
        if due:
            self._items = keep
            if self._storage_path:
                self.save()
        due.sort(key=lambda x: float(x.get("wake_at", 0.0)))
        return due

    def list_snoozed(self) -> List[Dict[str, Any]]:
        return [copy.deepcopy(i) for i in sorted(self._items, key=lambda x: float(x.get("wake_at", 0.0)))]

    def cancel(self, snooze_id_or_url: str) -> bool:
        key = str(snooze_id_or_url or "").strip()
        before = len(self._items)
        self._items = [i for i in self._items if i.get("id") != key and i.get("url") != key]
        changed = len(self._items) != before
        if changed and self._storage_path:
            self.save()
        return changed

    def reschedule(self, snooze_id: str, wake_at: float) -> Optional[Dict[str, Any]]:
        for it in self._items:
            if it.get("id") == snooze_id:
                it["wake_at"] = float(wake_at)
                if self._storage_path:
                    self.save()
                return copy.deepcopy(it)
        return None

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for TabSnoozeStore.save()")
        _atomic_write_json(target, {"version": 1, "items": self._items})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        raw = doc.get("items", [])
        if isinstance(raw, list):
            self._items = [i for i in raw if isinstance(i, dict) and i.get("id") and i.get("url")]


def build_sync_scroll_js(
    enabled: bool = True,
    *,
    channel: str = "xeno-sync-scroll",
    axis: str = "y",
) -> str:
    """#136 Build loop-safe BroadcastChannel synchronized scrolling JS for split panes."""
    chan = str(channel or "").strip()
    if not _CHANNEL_RE.match(chan):
        raise ValueError(f"Invalid sync scroll channel: {channel!r}")
    ax = str(axis or "y").strip().lower()
    if ax not in ("x", "y", "both"):
        raise ValueError(f"Invalid sync scroll axis: {axis!r}")
    if not enabled:
        return (
            "(() => {"
            " const k = '__xenoSyncScrollCleanup';"
            " if (typeof window[k] === 'function') { window[k](); delete window[k]; }"
            " return false;"
            "})()"
        )
    chan_json = _js_str(chan)
    ax_json = _js_str(ax)
    return (
        "(() => {"
        " const k = '__xenoSyncScrollCleanup';"
        " if (typeof window[k] === 'function') window[k]();"
        f" const ch = new BroadcastChannel({chan_json});"
        f" const axis = {ax_json};"
        " let syncing = false;"
        " const ratio = (pos, max) => (max > 0 ? pos / max : 0);"
        " const onScroll = () => {"
        " if (syncing) return;"
        " const de = document.documentElement;"
        " ch.postMessage({"
        " rx: ratio(window.scrollX, de.scrollWidth - window.innerWidth),"
        " ry: ratio(window.scrollY, de.scrollHeight - window.innerHeight)"
        " });"
        " };"
        " const onMsg = (ev) => {"
        " const d = ev && ev.data;"
        " if (!d || typeof d !== 'object') return;"
        " const de = document.documentElement;"
        " syncing = true;"
        " const nx = (axis === 'x' || axis === 'both') ? Math.max(0, d.rx || 0) * Math.max(0, de.scrollWidth - window.innerWidth) : window.scrollX;"
        " const ny = (axis === 'y' || axis === 'both') ? Math.max(0, d.ry || 0) * Math.max(0, de.scrollHeight - window.innerHeight) : window.scrollY;"
        " window.scrollTo({ left: nx, top: ny, behavior: 'instant' });"
        " requestAnimationFrame(() => { syncing = false; });"
        " };"
        " window.addEventListener('scroll', onScroll, { passive: true });"
        " ch.addEventListener('message', onMsg);"
        " window[k] = () => { window.removeEventListener('scroll', onScroll); ch.close(); };"
        " return true;"
        "})()"
    )


class TabTreeModel:
    """#137 Hierarchical parent-child vertical tab tree with collapse & cycle-safe reparenting."""

    def __init__(self) -> None:
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._root_order: List[str] = []

    def add_tab(
        self,
        tab_id: str,
        title: str = "",
        url: str = "",
        *,
        parent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = str(tab_id or "").strip()
        if not tid:
            raise ValueError("tab_id must be non-empty")
        if parent_id is not None and parent_id not in self._nodes:
            raise ValueError(f"Unknown parent_id: {parent_id!r}")
        if tid in self._nodes:
            raise ValueError(f"Tab already exists: {tid!r}")
        node: Dict[str, Any] = {
            "id": tid,
            "title": str(title or url or tid),
            "url": str(url or ""),
            "parent_id": parent_id,
            "children": [],
            "collapsed": False,
        }
        self._nodes[tid] = node
        if parent_id is None:
            self._root_order.append(tid)
        else:
            self._nodes[parent_id]["children"].append(tid)
        return copy.deepcopy(node)

    def _is_descendant(self, candidate_id: str, ancestor_id: str) -> bool:
        cur: Optional[str] = candidate_id
        seen: Set[str] = set()
        while cur is not None and cur not in seen:
            if cur == ancestor_id:
                return True
            seen.add(cur)
            node = self._nodes.get(cur)
            cur = node["parent_id"] if node else None
        return False

    def reparent(self, tab_id: str, new_parent_id: Optional[str]) -> bool:
        node = self._nodes.get(tab_id)
        if not node:
            return False
        if new_parent_id is not None:
            if new_parent_id not in self._nodes:
                raise ValueError(f"Unknown parent_id: {new_parent_id!r}")
            if self._is_descendant(new_parent_id, tab_id):
                raise ValueError("Cannot reparent tab under itself or a descendant")
        old_parent = node["parent_id"]
        if old_parent == new_parent_id:
            return True
        if old_parent is None:
            if tab_id in self._root_order:
                self._root_order.remove(tab_id)
        else:
            children = self._nodes[old_parent]["children"]
            if tab_id in children:
                children.remove(tab_id)
        node["parent_id"] = new_parent_id
        if new_parent_id is None:
            self._root_order.append(tab_id)
        else:
            self._nodes[new_parent_id]["children"].append(tab_id)
        return True

    def toggle_collapsed(self, tab_id: str, collapsed: Optional[bool] = None) -> bool:
        node = self._nodes.get(tab_id)
        if not node:
            raise KeyError(f"Unknown tab_id: {tab_id!r}")
        node["collapsed"] = (not node["collapsed"]) if collapsed is None else bool(collapsed)
        return bool(node["collapsed"])

    def get_subtree_ids(self, tab_id: str) -> List[str]:
        if tab_id not in self._nodes:
            return []
        out: List[str] = []
        stack = [tab_id]
        while stack:
            cur = stack.pop(0)
            out.append(cur)
            stack = list(self._nodes[cur]["children"]) + stack
        return out

    def remove_tab(self, tab_id: str, *, cascade: bool = False) -> List[str]:
        node = self._nodes.get(tab_id)
        if not node:
            return []
        if cascade:
            removed = self.get_subtree_ids(tab_id)
            parent = node["parent_id"]
            if parent is None:
                self._root_order = [t for t in self._root_order if t != tab_id]
            else:
                self._nodes[parent]["children"] = [t for t in self._nodes[parent]["children"] if t != tab_id]
            for rid in removed:
                self._nodes.pop(rid, None)
            return removed

        parent = node["parent_id"]
        kids = list(node["children"])
        if parent is None:
            idx = self._root_order.index(tab_id) if tab_id in self._root_order else len(self._root_order)
            self._root_order = [t for t in self._root_order if t != tab_id]
            for offset, kid in enumerate(kids):
                self._nodes[kid]["parent_id"] = None
                self._root_order.insert(idx + offset, kid)
        else:
            p_kids = self._nodes[parent]["children"]
            idx = p_kids.index(tab_id) if tab_id in p_kids else len(p_kids)
            p_kids[:] = [t for t in p_kids if t != tab_id]
            for offset, kid in enumerate(kids):
                self._nodes[kid]["parent_id"] = parent
                p_kids.insert(idx + offset, kid)
        del self._nodes[tab_id]
        return [tab_id]

    def get_children(self, parent_id: Optional[str]) -> List[Dict[str, Any]]:
        ids = self._root_order if parent_id is None else self._nodes.get(parent_id, {}).get("children", [])
        return [copy.deepcopy(self._nodes[i]) for i in ids if i in self._nodes]

    def flatten_visible(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []

        def _walk(tid: str, depth: int) -> None:
            node = self._nodes.get(tid)
            if not node:
                return
            out.append(
                {
                    "id": node["id"],
                    "title": node["title"],
                    "url": node["url"],
                    "parent_id": node["parent_id"],
                    "depth": depth,
                    "collapsed": bool(node["collapsed"]),
                    "child_count": len(node["children"]),
                }
            )
            if not node["collapsed"]:
                for kid in node["children"]:
                    _walk(kid, depth + 1)

        for root_id in self._root_order:
            _walk(root_id, 0)
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root_order": list(self._root_order),
            "nodes": copy.deepcopy(self._nodes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TabTreeModel:
        model = cls()
        raw_nodes = data.get("nodes", {})
        if isinstance(raw_nodes, dict):
            model._nodes = copy.deepcopy(raw_nodes)
        raw_roots = data.get("root_order", [])
        if isinstance(raw_roots, list):
            model._root_order = [str(r) for r in raw_roots if str(r) in model._nodes]
        return model


@dataclasses.dataclass
class WebAppWindowSpec:
    """#138 Minimal chromeless PWA / WebApp window specification."""

    url: str
    title: str = "XENO App"
    width: int = 1200
    height: int = 800
    app_id: str = ""
    isolated_profile: bool = True
    always_on_top: bool = False
    frameless: bool = False
    start_maximized: bool = False
    allowed_origins: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self.url = _normalize_url(self.url, allow_xeno=False)
        self.title = str(self.title or "XENO App").strip() or "XENO App"
        self.width = max(320, min(7680, int(self.width)))
        self.height = max(240, min(4320, int(self.height)))
        if not self.app_id:
            host = (urllib.parse.urlparse(self.url).hostname or "app").lower()
            slug = re.sub(r"[^a-z0-9-]+", "-", host).strip("-") or "app"
            self.app_id = f"xeno-app-{slug}"
        if not self.allowed_origins:
            p = urllib.parse.urlparse(self.url)
            self.allowed_origins = (f"{p.scheme.lower()}://{p.netloc.lower()}",)

    def to_cli_args(self) -> List[str]:
        args = ["--app", self.url]
        if self.always_on_top:
            args.append("--topmost")
        if self.isolated_profile:
            args.extend(["--profile", self.app_id])
        return args

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_manifest(cls, manifest: Mapping[str, Any], start_url: str) -> WebAppWindowSpec:
        base = _normalize_url(start_url, allow_xeno=False)
        rel_start = str(manifest.get("start_url") or "")
        resolved = urllib.parse.urljoin(base, rel_start) if rel_start else base
        title = str(manifest.get("short_name") or manifest.get("name") or "XENO App")
        return cls(url=resolved, title=title)


def export_obsidian_clip(
    url: str,
    title: str,
    content_md: str,
    *,
    tags: Optional[Sequence[str]] = None,
    highlights: Optional[Sequence[str]] = None,
    author: str = "",
    created_at: Optional[str] = None,
    source_note: str = "",
) -> str:
    """#139 Export clipped page content as Obsidian-ready Markdown with YAML frontmatter."""
    clean_url = _safe_href(url, allow_xeno=False)
    clean_title = _CTRL_RE.sub(" ", str(title or "Untitled")).strip() or "Untitled"
    clean_author = _CTRL_RE.sub(" ", str(author or "")).strip()
    ts_str = created_at or datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    clean_tags = sorted(
        {
            re.sub(r"[^a-zA-Z0-9_/-]+", "-", str(t).strip().lstrip("#")).strip("-")
            for t in (tags or ("web-clip",))
            if str(t).strip()
        }
    )

    fm_lines = [
        "---",
        f"title: {_yaml_scalar(clean_title)}",
        f"source: {_yaml_scalar(clean_url)}",
        f"created: {_yaml_scalar(ts_str)}",
    ]
    if clean_author:
        fm_lines.append(f"author: {_yaml_scalar(clean_author)}")
    if source_note:
        fm_lines.append(f"note: {_yaml_scalar(_CTRL_RE.sub(' ', source_note).strip())}")
    fm_lines.append("tags:")
    for tag in clean_tags:
        fm_lines.append(f"  - {_yaml_scalar(tag)}")
    fm_lines.append("---")

    body_parts = ["\n".join(fm_lines), "", f"# {clean_title}", ""]
    body_text = str(content_md or "").strip()
    if body_text:
        body_parts.append(body_text)
        body_parts.append("")
    if highlights:
        body_parts.append("## Highlights")
        body_parts.append("")
        for hl in highlights:
            txt = str(hl or "").strip()
            if txt:
                quoted = "\n".join(f"> {ln}" for ln in txt.splitlines())
                body_parts.append(quoted)
                body_parts.append("")
    return "\n".join(body_parts).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Local AI, Reading & Archive (#141 - #160)
# ---------------------------------------------------------------------------


def summarize_text_extractive(
    text: str,
    *,
    max_sentences: int = 3,
    max_chars: int = 800,
) -> Dict[str, Any]:
    """#141 Pure-stdlib offline extractive TL;DR summarizer (TF-weighted + position bias)."""
    raw = str(text or "").strip()
    if not raw:
        return {
            "summary": "",
            "sentences": [],
            "keywords": [],
            "compression_ratio": 0.0,
            "sentence_count": 0,
        }
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(raw) if s.strip()]
    if not sentences:
        sentences = [raw]
    limit_n = max(1, int(max_sentences))
    char_cap = max(40, int(max_chars))

    global_tf: collections.Counter[str] = collections.Counter()
    sent_toks: List[List[str]] = []
    for s in sentences:
        toks = _tokenize(s)
        sent_toks.append(toks)
        global_tf.update(toks)

    max_tf = max(global_tf.values(), default=1)
    weights = {t: c / max_tf for t, c in global_tf.items()}
    keywords = [t for t, _ in global_tf.most_common(6)]

    scored: List[Tuple[float, int, str]] = []
    for idx, (sent, toks) in enumerate(zip(sentences, sent_toks)):
        if not toks:
            score = 0.0
        else:
            # Blend term importance, mild length preference, and lead-sentence bias.
            uniq = set(toks)
            score = sum(weights[t] for t in uniq) / (len(uniq) ** 0.4)
            if idx == 0:
                score *= 1.25
            elif idx == 1:
                score *= 1.1
            if len(toks) < 4:
                score *= 0.65
        scored.append((score, idx, sent))

    top_idxs = {idx for _, idx, _ in sorted(scored, key=lambda x: (-x[0], x[1]))[:limit_n]}
    chosen: List[str] = []
    total_len = 0
    for idx, sent in enumerate(sentences):
        if idx not in top_idxs:
            continue
        added = len(sent) + (1 if chosen else 0)
        if chosen and total_len + added > char_cap:
            break
        chosen.append(sent[:char_cap] if not chosen and len(sent) > char_cap else sent)
        total_len += added

    summary = " ".join(chosen)
    ratio = round(len(summary) / max(1, len(raw)), 3)
    return {
        "summary": summary,
        "sentences": chosen,
        "keywords": keywords,
        "compression_ratio": ratio,
        "sentence_count": len(sentences),
    }


class LocalRagIndex:
    """#143 Offline Okapi BM25 search index across XVM pages, Reading List, and Notes."""

    def __init__(self, *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = float(k1)
        self.b = float(b)
        self._docs: Dict[str, Dict[str, Any]] = {}
        self._doc_tf: Dict[str, collections.Counter[str]] = {}
        self._doc_len: Dict[str, int] = {}
        self._df: collections.Counter[str] = collections.Counter()

    def _rebuild_df(self) -> None:
        df: collections.Counter[str] = collections.Counter()
        for tf in self._doc_tf.values():
            for term in tf:
                df[term] += 1
        self._df = df

    def add_document(
        self,
        doc_id: str,
        text: str,
        *,
        title: str = "",
        source: str = "notes",
        url: str = "",
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> None:
        did = str(doc_id or "").strip()
        if not did:
            raise ValueError("doc_id must be non-empty")
        if did in self._docs:
            self.remove_document(did)
        combined = f"{title} {title} {text}"
        toks = _tokenize(combined)
        tf = collections.Counter(toks)
        self._docs[did] = {
            "id": did,
            "title": str(title or did),
            "text": str(text or ""),
            "source": str(source or "notes").lower(),
            "url": str(url or ""),
            "metadata": copy.deepcopy(dict(metadata)) if metadata else {},
        }
        self._doc_tf[did] = tf
        self._doc_len[did] = len(toks)
        for term in tf:
            self._df[term] += 1

    def remove_document(self, doc_id: str) -> bool:
        if doc_id not in self._docs:
            return False
        tf = self._doc_tf.pop(doc_id, None)
        if tf:
            for term in tf:
                self._df[term] -= 1
                if self._df[term] <= 0:
                    del self._df[term]
        self._doc_len.pop(doc_id, None)
        del self._docs[doc_id]
        return True

    def index_reading_list(self, items: Sequence[Mapping[str, Any]]) -> int:
        count = 0
        for item in items:
            url = str(item.get("url") or "")
            did = f"rl:{item.get('id') or url}"
            title = str(item.get("title") or url)
            text = f"{item.get('excerpt') or ''} {' '.join(str(t) for t in (item.get('tags') or ()))}"
            self.add_document(did, text, title=title, source="reading_list", url=url)
            count += 1
        return count

    def index_notes(self, notes: Union[Mapping[str, str], Sequence[Mapping[str, Any]]]) -> int:
        count = 0
        if isinstance(notes, Mapping):
            for host, body in notes.items():
                self.add_document(f"note:{host}", str(body), title=f"Note: {host}", source="notes", url=f"https://{host}")
                count += 1
        else:
            for rec in notes:
                host = str(rec.get("host") or rec.get("id") or count)
                body = str(rec.get("content") or rec.get("text") or "")
                self.add_document(f"note:{host}", body, title=str(rec.get("title") or f"Note: {host}"), source="notes")
                count += 1
        return count

    def index_xvm_pages(self, pages: Sequence[Mapping[str, Any]]) -> int:
        count = 0
        for page in pages:
            url = str(page.get("url") or "")
            did = f"xvm:{page.get('id') or url}"
            title = str(page.get("title") or url)
            text = str(page.get("content") or page.get("text") or page.get("html") or "")
            self.add_document(did, text, title=title, source="xvm", url=url)
            count += 1
        return count

    def search(
        self,
        query: str,
        *,
        top_k: int = 10,
        source: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        q_terms = _tokenize(query)
        n_docs = len(self._docs)
        if not q_terms or n_docs == 0 or top_k <= 0:
            return []
        src_filter = source.strip().lower() if source else None
        avg_dl = sum(self._doc_len.values()) / max(1, n_docs)

        hits: List[Dict[str, Any]] = []
        for did, doc in self._docs.items():
            if src_filter and doc["source"] != src_filter:
                continue
            tf = self._doc_tf[did]
            dl = self._doc_len[did]
            score = 0.0
            for term in set(q_terms):
                f = tf.get(term, 0)
                if f == 0:
                    continue
                df_t = self._df.get(term, 0)
                idf = math.log(((n_docs - df_t + 0.5) / (df_t + 0.5)) + 1.0)
                denom = f + self.k1 * (1.0 - self.b + self.b * (dl / max(avg_dl, 1e-6)))
                score += idf * ((f * (self.k1 + 1.0)) / denom)
            if score > 0.0:
                text = doc["text"]
                snippet = text[:200]
                low_text = text.lower()
                for t in q_terms:
                    pos = low_text.find(t)
                    if pos >= 0:
                        start = max(0, pos - 40)
                        snippet = text[start : start + 200]
                        break
                hits.append(
                    {
                        "id": did,
                        "title": doc["title"],
                        "source": doc["source"],
                        "url": doc["url"],
                        "score": round(score, 4),
                        "snippet": snippet,
                        "metadata": copy.deepcopy(doc["metadata"]),
                    }
                )
        hits.sort(key=lambda h: (-float(h["score"]), h["id"]))
        return hits[: int(top_k)]

    def clear(self) -> None:
        self._docs.clear()
        self._doc_tf.clear()
        self._doc_len.clear()
        self._df.clear()

    def count(self) -> int:
        return len(self._docs)

    def save(self, path: str) -> None:
        _atomic_write_json(path, {"version": 1, "k1": self.k1, "b": self.b, "docs": list(self._docs.values())})

    def load(self, path: str) -> None:
        doc = _read_json_dict(path)
        if not doc:
            return
        self.clear()
        for item in doc.get("docs", []):
            if isinstance(item, dict) and item.get("id"):
                self.add_document(
                    str(item["id"]),
                    str(item.get("text") or ""),
                    title=str(item.get("title") or ""),
                    source=str(item.get("source") or "notes"),
                    url=str(item.get("url") or ""),
                    metadata=item.get("metadata") if isinstance(item.get("metadata"), dict) else None,
                )
        self._rebuild_df()


class AnnotationHighlightStore:
    """#147 Persistent per-URL highlights and margin annotations."""

    VALID_COLORS: Tuple[str, ...] = ("brass", "amber", "emerald", "sky", "rose")

    def __init__(self, *, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._items: Dict[str, Dict[str, Any]] = {}
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    def add_highlight(
        self,
        url: str,
        quote: str,
        *,
        note: str = "",
        color: str = "brass",
        selector: str = "",
        tags: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        clean_url = _canonical_url_no_fragment(_normalize_url(url, allow_xeno=True))
        clean_quote = str(quote or "").strip()
        if not clean_quote:
            raise ValueError("quote must be non-empty")
        col = str(color or "brass").strip().lower()
        if col not in self.VALID_COLORS:
            col = "brass"
        hid = uuid.uuid4().hex
        rec: Dict[str, Any] = {
            "id": hid,
            "url": clean_url,
            "quote": clean_quote,
            "note": str(note or "").strip(),
            "color": col,
            "selector": str(selector or "").strip(),
            "tags": sorted({str(t).strip().lower() for t in (tags or ()) if str(t).strip()}),
            "created_at": time.time(),
        }
        self._items[hid] = rec
        if self._storage_path:
            self.save()
        return copy.deepcopy(rec)

    def update_note(self, highlight_id: str, note: str) -> bool:
        rec = self._items.get(highlight_id)
        if not rec:
            return False
        rec["note"] = str(note or "").strip()
        if self._storage_path:
            self.save()
        return True

    def delete(self, highlight_id: str) -> bool:
        if highlight_id not in self._items:
            return False
        del self._items[highlight_id]
        if self._storage_path:
            self.save()
        return True

    def list_for_url(self, url: str) -> List[Dict[str, Any]]:
        key = _canonical_url_no_fragment(url)
        out = [copy.deepcopy(r) for r in self._items.values() if r.get("url") == key]
        out.sort(key=lambda x: float(x.get("created_at", 0.0)))
        return out

    def search(self, query: str) -> List[Dict[str, Any]]:
        q = str(query or "").strip().lower()
        out = [
            copy.deepcopy(r)
            for r in self._items.values()
            if not q or q in r["quote"].lower() or q in r["note"].lower() or q in r["url"].lower()
        ]
        out.sort(key=lambda x: float(x.get("created_at", 0.0)), reverse=True)
        return out

    def list_all(self) -> List[Dict[str, Any]]:
        return self.search("")

    def export_markdown(self, url: Optional[str] = None) -> str:
        records = self.list_for_url(url) if url else self.list_all()
        lines: List[str] = ["# Annotations", ""]
        for rec in records:
            lines.append(f"- Source: {rec['url']} ({rec['color']})")
            for ql in rec["quote"].splitlines():
                lines.append(f"  > {ql}")
            if rec["note"]:
                lines.append(f"  Note: {rec['note']}")
        return "\n".join(lines).rstrip() + "\n"

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for AnnotationHighlightStore.save()")
        _atomic_write_json(target, {"version": 1, "items": list(self._items.values())})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        raw = doc.get("items", [])
        if isinstance(raw, list):
            self._items = {str(r["id"]): r for r in raw if isinstance(r, dict) and r.get("id") and r.get("url")}


def _orp_index(word: str) -> int:
    core_len = len(word.strip(".,;:!?\"'()[]{}—–-"))
    if core_len <= 1:
        return 0
    if core_len <= 5:
        return 1
    if core_len <= 9:
        return 2
    if core_len <= 13:
        return 3
    return 4


def rsvp_tokenize(text: str, *, wpm: int = 300) -> List[Dict[str, Any]]:
    """#151 Tokenize text for RSVP speed-reading with ORP focal index and pacing delays."""
    speed = max(60, min(1500, int(wpm)))
    base_ms = 60000.0 / speed
    tokens: List[Dict[str, Any]] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", str(text or "")) if p.strip()]
    for pi, para in enumerate(paragraphs):
        words = para.split()
        for wi, word in enumerate(words):
            idx = min(_orp_index(word), max(0, len(word) - 1))
            mult = 1.0
            if len(word) >= 10:
                mult += 0.2
            if word.endswith((".", "!", "?")):
                mult *= 2.2
            elif word.endswith((",", ";", ":")):
                mult *= 1.5
            if wi == len(words) - 1 and pi < len(paragraphs) - 1:
                mult = max(mult, 2.8)
            tokens.append(
                {
                    "word": word,
                    "orp_index": idx,
                    "prefix": word[:idx],
                    "focal": word[idx : idx + 1],
                    "suffix": word[idx + 1 :],
                    "delay_ms": int(round(base_ms * mult)),
                }
            )
    return tokens


def export_anki_tsv(
    cards: Sequence[Mapping[str, Any]],
    *,
    include_header: bool = True,
    deck: str = "",
) -> str:
    """#155 Export flashcards as safe Anki-importable TSV (single-line sanitized fields)."""

    def _clean_field(val: Any) -> str:
        s = _CTRL_KEEP_NEWLINE_RE.sub("", str(val if val is not None else ""))
        return s.replace("\t", " ").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>").strip()

    lines: List[str] = []
    if include_header:
        lines.append("#separator:tab")
        lines.append("#html:true")
        if deck:
            lines.append(f"#deck:{_clean_field(deck)}")
        lines.append("#tags column:3")
    for card in cards:
        front = html.escape(_clean_field(card.get("front") or card.get("question") or ""), quote=True).replace("&lt;br&gt;", "<br>")
        back = html.escape(_clean_field(card.get("back") or card.get("answer") or ""), quote=True).replace("&lt;br&gt;", "<br>")
        raw_tags = card.get("tags") or ()
        if isinstance(raw_tags, str):
            tags = " ".join(re.sub(r"\s+", "_", t) for t in raw_tags.split(",") if t.strip())
        else:
            tags = " ".join(re.sub(r"\s+", "_", str(t).strip()) for t in raw_tags if str(t).strip())
        if not front and not back:
            continue
        lines.append(f"{front}\t{back}\t{tags}")
    return "\n".join(lines) + ("\n" if lines else "")


_STRIP_SUBTREE_TAGS: Set[str] = {"script", "style", "iframe", "object", "embed", "noscript", "svg", "math", "form"}
_VOID_HTML_TAGS: Set[str] = {"area", "base", "br", "col", "hr", "img", "input", "meta", "link", "source"}


class _SafeHtmlSanitizer(html.parser.HTMLParser):
    """Allowlist HTML sanitizer that strips scripts, handlers, unsafe URLs, and embeds."""

    def __init__(
        self,
        *,
        allowed_tags: Set[str],
        resources: Optional[Mapping[str, bytes]] = None,
        bionic: bool = False,
        fixation_ratio: float = 0.45,
        min_word_len: int = 2,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.allowed_tags = allowed_tags
        self.resources = resources or {}
        self.bionic = bionic
        self.fixation_ratio = max(0.1, min(0.9, float(fixation_ratio)))
        self.min_word_len = max(1, int(min_word_len))
        self.parts: List[str] = []
        self._skip_depth = 0
        self._skip_tag_stack: List[str] = []
        self._no_bionic_depth = 0

    def _bionic_text(self, text: str) -> str:
        out: List[str] = []
        last = 0
        for m in _WORD_RE.finditer(text):
            out.append(_esc(text[last : m.start()]))
            w = m.group(0)
            if len(w) < self.min_word_len:
                out.append(_esc(w))
            else:
                k = max(1, min(len(w) - 1 if len(w) > 1 else 1, int(math.ceil(len(w) * self.fixation_ratio))))
                out.append(f'<strong class="xeno-bionic">{_esc(w[:k])}</strong>{_esc(w[k:])}')
            last = m.end()
        out.append(_esc(text[last:]))
        return "".join(out)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in _STRIP_SUBTREE_TAGS:
            self._skip_depth += 1
            self._skip_tag_stack.append(t)
            return
        if self._skip_depth > 0:
            return
        if t in ("code", "pre", "kbd", "samp"):
            self._no_bionic_depth += 1
        if t not in self.allowed_tags:
            return
        safe_attrs: List[str] = []
        for name, val in attrs:
            aname = name.lower()
            if aname.startswith("on") or aname in ("style", "srcdoc", "formaction"):
                continue
            aval = str(val or "")
            if aname == "href":
                safe_u = _safe_href(aval, allow_xeno=False)
                if safe_u == "#":
                    continue
                safe_attrs.append(f'href="{_esc(safe_u)}"')
                safe_attrs.append('rel="noopener noreferrer"')
            elif aname == "src" and t == "img":
                inlined = self._resolve_img_src(aval)
                if inlined:
                    safe_attrs.append(f'src="{_esc(inlined)}"')
            elif aname in ("alt", "title", "class", "id", "colspan", "rowspan"):
                if not _CTRL_RE.search(aval):
                    safe_attrs.append(f'{aname}="{_esc(aval)}"')
        attr_str = (" " + " ".join(safe_attrs)) if safe_attrs else ""
        self.parts.append(f"<{t}{attr_str}>")

    def _resolve_img_src(self, src: str) -> Optional[str]:
        raw = src.strip()
        if not raw or _CTRL_RE.search(raw):
            return None
        if raw.startswith("data:image/") and ";base64," in raw:
            prefix = raw.split(";", 1)[0].lower()
            if prefix in ("data:image/png", "data:image/jpeg", "data:image/gif", "data:image/webp"):
                return raw
            return None
        blob = self.resources.get(raw)
        if blob is not None:
            ext = raw.rsplit(".", 1)[-1].lower() if "." in raw else "png"
            mime_map = {
                "png": "image/png",
                "jpg": "image/jpeg",
                "jpeg": "image/jpeg",
                "gif": "image/gif",
                "webp": "image/webp",
                "svg": "image/svg+xml",
            }
            return _safe_data_image_url(blob, mime_map.get(ext, "image/png"))
        return None

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_depth > 0:
            if self._skip_tag_stack and self._skip_tag_stack[-1] == t:
                self._skip_tag_stack.pop()
                self._skip_depth -= 1
            return
        if t in ("code", "pre", "kbd", "samp") and self._no_bionic_depth > 0:
            self._no_bionic_depth -= 1
        if t in self.allowed_tags and t not in _VOID_HTML_TAGS:
            self.parts.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self.bionic and self._no_bionic_depth == 0:
            self.parts.append(self._bionic_text(data))
        else:
            self.parts.append(_esc(data))

    def get_html(self) -> str:
        return "".join(self.parts)


_ARCHIVE_ALLOWED_TAGS: Set[str] = {
    "article", "aside", "blockquote", "br", "caption", "code", "dd", "div", "dl", "dt",
    "em", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5", "h6", "header", "footer",
    "hr", "img", "li", "main", "mark", "nav", "ol", "p", "pre", "q", "s", "section",
    "small", "span", "strong", "sub", "sup", "table", "tbody", "td", "th", "thead", "tr",
    "u", "ul", "a", "b", "i",
}


def build_single_file_archive(
    html_content: str,
    *,
    url: str = "",
    title: str = "",
    resources: Optional[Mapping[str, bytes]] = None,
    inline_css: str = "",
    captured_at: Optional[str] = None,
) -> str:
    """#158 Build a self-contained single-file HTML archive with strict CSP and data: images."""
    sanitizer = _SafeHtmlSanitizer(allowed_tags=_ARCHIVE_ALLOWED_TAGS, resources=resources)
    sanitizer.feed(str(html_content or ""))
    sanitizer.close()
    safe_body = sanitizer.get_html()

    clean_title = str(title or "Archived Page").strip() or "Archived Page"
    clean_url = _safe_href(url, allow_xeno=False) if url else ""
    ts_str = captured_at or datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    banner_parts = [f"<strong>{_esc(clean_title)}</strong>", f"<span>Archived: {_esc(ts_str)}</span>"]
    if clean_url and clean_url != "#":
        banner_parts.append(f'<a href="{_esc(clean_url)}" rel="noopener noreferrer">{_esc(clean_url)}</a>')
    banner = f'<header class="xeno-archive-meta">{" · ".join(banner_parts)}</header>'
    extra_css = (
        ".xeno-archive-meta{padding:12px 16px;margin-bottom:20px;border:1px solid #262933;"
        "border-radius:10px;background:#14161c;font-size:13px;color:#9a958b;}"
        "img{max-width:100%;height:auto;}"
    )
    if inline_css:
        extra_css += "\n" + _sanitize_css_text(inline_css)
    return _wrap_html_doc(clean_title, f"{banner}\n<article>{safe_body}</article>", extra_css)


def audit_bookmarks_health(
    bookmarks: Sequence[Mapping[str, Any]],
    *,
    probe_fn: Optional[Callable[[str], Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """#160 Offline-first bookmark health audit (duplicates, schemes, HTTP, trackers, optional probe)."""
    seen: Dict[str, int] = {}
    duplicates: List[Dict[str, Any]] = []
    insecure_http: List[Dict[str, Any]] = []
    invalid_or_dangerous: List[Dict[str, Any]] = []
    missing_titles: List[Dict[str, Any]] = []
    tracking_params: List[Dict[str, Any]] = []
    broken: List[Dict[str, Any]] = []

    for idx, bm in enumerate(bookmarks):
        raw_url = str(bm.get("url") or "").strip()
        title = str(bm.get("title") or "").strip()
        try:
            clean = _normalize_url(raw_url, allow_xeno=True)
        except ValueError as exc:
            invalid_or_dangerous.append({"index": idx, "url": raw_url, "reason": str(exc)})
            continue

        if not title:
            missing_titles.append({"index": idx, "url": clean})

        parsed = urllib.parse.urlsplit(clean)
        if parsed.scheme.lower() == "http":
            insecure_http.append({"index": idx, "url": clean})

        q_keys = {k.lower() for k, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
        found_trackers = sorted(q_keys & _TRACKING_PARAMS)
        if found_trackers:
            tracking_params.append({"index": idx, "url": clean, "params": found_trackers})

        dedup_key = _canonical_url_no_fragment(clean)
        if dedup_key in seen:
            duplicates.append({"index": idx, "duplicate_of": seen[dedup_key], "url": clean})
        else:
            seen[dedup_key] = idx

        if probe_fn is not None and parsed.scheme.lower() in ("http", "https"):
            res = probe_fn(clean)
            status = int(res.get("status", 0))
            if status >= 400 or status == 0 or res.get("error"):
                broken.append({"index": idx, "url": clean, "status": status, "error": str(res.get("error") or "")})

    total = max(1, len(bookmarks))
    penalties = (
        len(invalid_or_dangerous) * 15
        + len(broken) * 12
        + len(duplicates) * 5
        + len(insecure_http) * 4
        + len(tracking_params) * 2
        + len(missing_titles) * 2
    )
    health_score = max(0, min(100, 100 - int(round(penalties * (10.0 / max(10.0, float(total)))))))
    return {
        "total": len(bookmarks),
        "duplicates": duplicates,
        "insecure_http": insecure_http,
        "invalid_or_dangerous": invalid_or_dangerous,
        "missing_titles": missing_titles,
        "tracking_params": tracking_params,
        "broken": broken,
        "health_score": health_score,
    }


# ---------------------------------------------------------------------------
# Themes, Ergonomics & Importers (#161/#377, #166, #170, #175, #176, #194, #198)
# ---------------------------------------------------------------------------

THEME_PRESETS: Dict[str, Dict[str, str]] = {
    "obsidian": {
        "bg": "#0b0c0f",
        "surface": "#14161c",
        "surface_alt": "#1c202a",
        "border": "#262933",
        "fg": "#f2ede4",
        "muted": "#a6a094",
        "accent": "#d4a359",
        "danger": "#f07178",
        "success": "#7ec699",
        "focus_ring": "#e2b870",
    },
    "amoled": {
        "bg": "#000000",
        "surface": "#08080a",
        "surface_alt": "#121216",
        "border": "#26262e",
        "fg": "#f5f5f5",
        "muted": "#a3a3ad",
        "accent": "#e0b060",
        "danger": "#ff7a82",
        "success": "#80d49e",
        "focus_ring": "#f0c87a",
    },
    "light": {
        "bg": "#f5f2ec",
        "surface": "#ffffff",
        "surface_alt": "#ede7dc",
        "border": "#d6ccbb",
        "fg": "#1c1914",
        "muted": "#5c5346",
        "accent": "#8c5c17",
        "danger": "#b3261e",
        "success": "#1e6e42",
        "focus_ring": "#734b11",
    },
    "slate": {
        "bg": "#10141c",
        "surface": "#181f2b",
        "surface_alt": "#222b3b",
        "border": "#2f3b52",
        "fg": "#eef2f7",
        "muted": "#9aa8be",
        "accent": "#d4a359",
        "danger": "#f07178",
        "success": "#7ec699",
        "focus_ring": "#e5bd77",
    },
    "nord": {
        "bg": "#2e3440",
        "surface": "#3b4252",
        "surface_alt": "#434c5e",
        "border": "#4c566a",
        "fg": "#eceff4",
        "muted": "#c5cdd9",
        "accent": "#88c0d0",
        "danger": "#e08892",
        "success": "#a3be8c",
        "focus_ring": "#8fbcbb",
    },
    "high_contrast": {
        "bg": "#000000",
        "surface": "#000000",
        "surface_alt": "#141414",
        "border": "#ffffff",
        "fg": "#ffffff",
        "muted": "#e5e5e5",
        "accent": "#ffd400",
        "danger": "#ff6b6b",
        "success": "#6eff8f",
        "focus_ring": "#00ffff",
    },
}

_REQUIRED_THEME_KEYS: Tuple[str, ...] = ("bg", "surface", "border", "fg", "muted", "accent")


def validate_theme_tokens(tokens: Mapping[str, Any]) -> Dict[str, Any]:
    """#161/#377 Validate theme hex color tokens and compute WCAG 2.1 contrast ratios."""
    errors: List[str] = []
    for key in _REQUIRED_THEME_KEYS:
        val = tokens.get(key)
        if not isinstance(val, str) or not _HEX_COLOR_RE.match(val.strip()):
            errors.append(f"Missing or invalid hex color for {key!r}: {val!r}")
    for key, val in tokens.items():
        if key not in _REQUIRED_THEME_KEYS and isinstance(val, str) and val.startswith("#"):
            if not _HEX_COLOR_RE.match(val.strip()):
                errors.append(f"Invalid hex color for {key!r}: {val!r}")

    contrast: Dict[str, float] = {}
    if not errors:
        contrast["fg_bg"] = _contrast_ratio(str(tokens["fg"]), str(tokens["bg"]))
        contrast["muted_bg"] = _contrast_ratio(str(tokens["muted"]), str(tokens["bg"]))
        contrast["accent_bg"] = _contrast_ratio(str(tokens["accent"]), str(tokens["bg"]))
        contrast["fg_surface"] = _contrast_ratio(str(tokens["fg"]), str(tokens["surface"]))
    wcag_aa = bool(contrast) and contrast["fg_bg"] >= 4.5 and contrast["muted_bg"] >= 4.5
    wcag_aaa = bool(contrast) and contrast["fg_bg"] >= 7.0
    return {
        "valid": not errors,
        "errors": errors,
        "contrast": contrast,
        "wcag_aa_ok": wcag_aa,
        "wcag_aaa_ok": wcag_aaa,
    }


def build_vim_hints_js(*, alphabet: str = "asdfghjklqwertyuiop", max_hints: int = 200) -> str:
    """#166 Generate self-contained Vimium-style link hint overlay JS (textContent only)."""
    clean_alpha = "".join(dict.fromkeys(ch for ch in str(alphabet).lower() if ch.isalpha()))
    if len(clean_alpha) < 2:
        raise ValueError("alphabet must contain at least 2 distinct letters")
    cap = max(1, min(1000, int(max_hints)))
    alpha_js = _js_str(clean_alpha)
    return (
        "(() => {"
        " const id = 'xeno-vim-hints';"
        " const prev = document.getElementById(id);"
        " if (prev) { prev.remove(); return 0; }"
        f" const alpha = {alpha_js};"
        f" const cap = {cap};"
        " const els = Array.from(document.querySelectorAll('a[href],button,input,select,textarea,[role=button]'))"
        " .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < window.innerHeight; })"
        " .slice(0, cap);"
        " const makeCodes = (n) => {"
        " const len = Math.max(1, Math.ceil(Math.log(Math.max(n, 2)) / Math.log(alpha.length)));"
        " const out = [];"
        " for (let i = 0; i < n; i++) { let v = i, s = ''; for (let k = 0; k < len; k++) { s = alpha[v % alpha.length] + s; v = Math.floor(v / alpha.length); } out.push(s); }"
        " return out;"
        " };"
        " const codes = makeCodes(els.length);"
        " const host = document.createElement('div');"
        " host.id = id;"
        " host.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;';"
        " const map = {};"
        " els.forEach((el, i) => {"
        " const r = el.getBoundingClientRect();"
        " const tag = document.createElement('span');"
        " tag.textContent = codes[i].toUpperCase();"
        " tag.style.cssText = 'position:fixed;background:#d4a359;color:#0b0c0f;font:700 11px monospace;padding:1px 4px;border-radius:3px;left:' + Math.max(0, r.left) + 'px;top:' + Math.max(0, r.top) + 'px;';"
        " host.appendChild(tag); map[codes[i]] = el;"
        " });"
        " document.body.appendChild(host);"
        " let buf = '';"
        " const cleanup = () => { host.remove(); window.removeEventListener('keydown', onKey, true); };"
        " const onKey = (e) => {"
        " if (e.key === 'Escape') { e.preventDefault(); cleanup(); return; }"
        " if (e.key.length === 1 && alpha.includes(e.key.toLowerCase())) {"
        " e.preventDefault(); buf += e.key.toLowerCase();"
        " if (map[buf]) { const target = map[buf]; cleanup(); target.focus(); target.click(); }"
        " }"
        " };"
        " window.addEventListener('keydown', onKey, true);"
        " return els.length;"
        "})()"
    )


UI_DENSITY_PROFILES: Dict[str, Dict[str, Union[int, float]]] = {
    "compact": {
        "tab_height_px": 28,
        "toolbar_height_px": 34,
        "bookmark_bar_height_px": 24,
        "padding_x_px": 8,
        "padding_y_px": 4,
        "font_size_px": 12,
        "icon_size_px": 14,
        "min_target_px": 24,
        "radius_px": 6,
        "gap_px": 4,
    },
    "normal": {
        "tab_height_px": 34,
        "toolbar_height_px": 40,
        "bookmark_bar_height_px": 28,
        "padding_x_px": 12,
        "padding_y_px": 6,
        "font_size_px": 13,
        "icon_size_px": 16,
        "min_target_px": 32,
        "radius_px": 8,
        "gap_px": 6,
    },
    "touch": {
        "tab_height_px": 44,
        "toolbar_height_px": 50,
        "bookmark_bar_height_px": 38,
        "padding_x_px": 16,
        "padding_y_px": 10,
        "font_size_px": 15,
        "icon_size_px": 20,
        "min_target_px": 44,
        "radius_px": 12,
        "gap_px": 10,
    },
}

TYPOGRAPHY_PRESETS: Dict[str, Dict[str, Any]] = {
    "opendyslexic": {
        "label": "OpenDyslexic",
        "font_family": "OpenDyslexic",
        "css_stack": '"OpenDyslexic", "Comic Sans MS", system-ui, sans-serif',
        "line_height": 1.65,
        "letter_spacing_em": 0.08,
        "word_spacing_em": 0.18,
        "font_size_px": 16,
        "category": "accessibility",
    },
    "atkinson_hyperlegible": {
        "label": "Atkinson Hyperlegible",
        "font_family": "Atkinson Hyperlegible",
        "css_stack": '"Atkinson Hyperlegible", "Segoe UI", system-ui, sans-serif',
        "line_height": 1.55,
        "letter_spacing_em": 0.04,
        "word_spacing_em": 0.1,
        "font_size_px": 16,
        "category": "accessibility",
    },
    "inter": {
        "label": "Inter",
        "font_family": "Inter",
        "css_stack": '"Inter", ui-sans-serif, system-ui, -apple-system, sans-serif',
        "line_height": 1.5,
        "letter_spacing_em": 0.0,
        "word_spacing_em": 0.0,
        "font_size_px": 15,
        "category": "sans",
    },
    "jetbrains_mono": {
        "label": "JetBrains Mono",
        "font_family": "JetBrains Mono",
        "css_stack": '"JetBrains Mono", ui-monospace, SFMono-Regular, Consolas, monospace',
        "line_height": 1.5,
        "letter_spacing_em": 0.0,
        "word_spacing_em": 0.0,
        "font_size_px": 14,
        "category": "monospace",
    },
}


class ShortcutBindingStore:
    """#176 Customizable keyboard shortcut store with strict French AZERTY AltGr protection."""

    _ALTGR_HAZARD_KEYS: Set[str] = set("0123456789") | {"-", "=", "[", "]", ";", "'", ",", ".", "/"}
    DEFAULT_BINDINGS: Dict[str, str] = {
        "new_tab": "Ctrl+T",
        "close_tab": "Ctrl+W",
        "reopen_tab": "Ctrl+Shift+T",
        "focus_omnibox": "Ctrl+L",
        "command_palette": "Ctrl+K",
        "zen_mode": "F11",
        "next_tab_mru": "Ctrl+Tab",
        "prev_tab_mru": "Ctrl+Shift+Tab",
        "toggle_force_dark": "Alt+Shift+D",
        "toggle_always_on_top": "Ctrl+Shift+A",
        "shortcuts_catalog": "Ctrl+/",
    }

    def __init__(
        self,
        *,
        storage_path: Optional[str] = None,
        azerty_altgr_guard: bool = True,
    ) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self.azerty_altgr_guard = bool(azerty_altgr_guard)
        self._bindings: Dict[str, str] = dict(self.DEFAULT_BINDINGS)
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    @staticmethod
    def _normalize_combo(combo: str) -> Tuple[Tuple[str, ...], str, str]:
        parts = [p.strip() for p in str(combo or "").split("+") if p.strip()]
        if not parts:
            raise ValueError("Shortcut combo must be non-empty")
        mods: Set[str] = set()
        key = ""
        for p in parts:
            low = p.lower()
            if low in ("ctrl", "control"):
                mods.add("Ctrl")
            elif low == "alt":
                mods.add("Alt")
            elif low == "shift":
                mods.add("Shift")
            elif low in ("meta", "cmd", "super", "win"):
                mods.add("Meta")
            else:
                if key:
                    raise ValueError(f"Multiple non-modifier keys in combo: {combo!r}")
                if re.match(r"^f([1-9]|1[0-2])$", low):
                    key = low.upper()
                elif len(p) == 1:
                    key = p.upper()
                else:
                    key = p[:1].upper() + p[1:].lower()
        if not key:
            raise ValueError(f"Shortcut combo missing key: {combo!r}")
        ordered = tuple(m for m in ("Ctrl", "Alt", "Shift", "Meta") if m in mods)
        formatted = "+".join((*ordered, key))
        return (ordered, key, formatted)

    @classmethod
    def is_altgr_conflict(cls, combo: str) -> bool:
        """Return True if ``combo`` collides with Windows French AZERTY AltGr (Ctrl+Alt+<key>)."""
        mods, key, _ = cls._normalize_combo(combo)
        if "Ctrl" in mods and "Alt" in mods:
            # On Windows French AZERTY keyboards, AltGr emits Ctrl+Alt.
            # Guard all Ctrl+Alt+<single letter> and AltGr symbol/digit keys (e.g. €, ~, #, {, [, |, `, \, ^, @, ], }).
            if len(key) == 1 and (key.isalpha() or key in cls._ALTGR_HAZARD_KEYS):
                return True
        return False

    def bind(self, action: str, combo: str, *, replace: bool = False) -> str:
        act = str(action or "").strip()
        if not act:
            raise ValueError("action must be non-empty")
        _, _, norm = self._normalize_combo(combo)
        if self.azerty_altgr_guard and self.is_altgr_conflict(norm):
            raise ValueError(f"Shortcut {norm!r} conflicts with French AZERTY AltGr chord")
        for existing_act, existing_combo in list(self._bindings.items()):
            if existing_act != act and existing_combo.lower() == norm.lower():
                if not replace:
                    raise ValueError(f"Shortcut {norm!r} already bound to {existing_act!r}")
                del self._bindings[existing_act]
        self._bindings[act] = norm
        if self._storage_path:
            self.save()
        return norm

    def unbind(self, action: str) -> bool:
        if action not in self._bindings:
            return False
        del self._bindings[action]
        if self._storage_path:
            self.save()
        return True

    def get(self, action: str) -> Optional[str]:
        return self._bindings.get(action)

    def find_by_combo(self, combo: str) -> Optional[str]:
        _, _, norm = self._normalize_combo(combo)
        for act, val in self._bindings.items():
            if val.lower() == norm.lower():
                return act
        return None

    def list_bindings(self) -> Dict[str, str]:
        return dict(self._bindings)

    def reset(self) -> None:
        self._bindings = dict(self.DEFAULT_BINDINGS)
        if self._storage_path:
            self.save()

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for ShortcutBindingStore.save()")
        _atomic_write_json(target, {"version": 1, "bindings": self._bindings})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        raw = doc.get("bindings", {})
        if isinstance(raw, dict):
            loaded = dict(self.DEFAULT_BINDINGS)
            for act, combo in raw.items():
                try:
                    _, _, norm = self._normalize_combo(str(combo))
                    if self.azerty_altgr_guard and self.is_altgr_conflict(norm):
                        continue
                    loaded[str(act)] = norm
                except ValueError:
                    continue
            self._bindings = loaded


class _NetscapeBookmarkParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.folder_stack: List[str] = []
        self.items: List[Dict[str, Any]] = []
        self._in_h3 = False
        self._in_a = False
        self._cur_href = ""
        self._cur_added = 0.0
        self._buf: List[str] = []
        self._pending_folder: Optional[str] = None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs}
        if t == "dl" and self._pending_folder is not None:
            self.folder_stack.append(self._pending_folder)
            self._pending_folder = None
        elif t == "h3":
            self._in_h3 = True
            self._buf = []
        elif t == "a":
            self._in_a = True
            self._cur_href = amap.get("href", "")
            raw_add = amap.get("add_date", "0")
            try:
                self._cur_added = float(raw_add)
            except ValueError:
                self._cur_added = 0.0
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "h3" and self._in_h3:
            self._pending_folder = "".join(self._buf).strip() or "Folder"
            self._in_h3 = False
        elif t == "a" and self._in_a:
            title = "".join(self._buf).strip()
            self._in_a = False
            try:
                clean_url = _normalize_url(self._cur_href, allow_xeno=False)
            except ValueError:
                return
            self.items.append(
                {
                    "url": clean_url,
                    "title": title or clean_url,
                    "folder": "/".join(self.folder_stack) or "Imported",
                    "added_at": self._cur_added,
                    "source": "netscape_html",
                }
            )
        elif t == "dl" and self.folder_stack:
            self.folder_stack.pop()

    def handle_data(self, data: str) -> None:
        if self._in_h3 or self._in_a:
            self._buf.append(data)


def _walk_chromium_bookmarks(node: Mapping[str, Any], folder: str, out: List[Dict[str, Any]]) -> None:
    ntype = str(node.get("type") or "").lower()
    name = str(node.get("name") or "").strip()
    if ntype == "url" and node.get("url"):
        try:
            clean_url = _normalize_url(str(node["url"]), allow_xeno=False)
        except ValueError:
            return
        raw_added = node.get("date_added", 0)
        try:
            # Chromium epoch microseconds since 1601-01-01 UTC
            added_ts = (int(raw_added) / 1_000_000.0) - 11644473600.0 if int(raw_added) > 0 else 0.0
        except (ValueError, TypeError):
            added_ts = 0.0
        out.append(
            {
                "url": clean_url,
                "title": name or clean_url,
                "folder": folder or "Imported",
                "added_at": max(0.0, added_ts),
                "source": "chromium_json",
            }
        )
    elif isinstance(node.get("children"), list):
        sub = f"{folder}/{name}".strip("/") if name else folder
        for child in node["children"]:
            if isinstance(child, Mapping):
                _walk_chromium_bookmarks(child, sub, out)


def _walk_firefox_bookmarks(node: Mapping[str, Any], folder: str, out: List[Dict[str, Any]]) -> None:
    title = str(node.get("title") or "").strip()
    uri = node.get("uri")
    if uri:
        try:
            clean_url = _normalize_url(str(uri), allow_xeno=False)
        except ValueError:
            return
        raw_added = node.get("dateAdded", 0)
        try:
            added_ts = float(raw_added) / 1_000_000.0 if float(raw_added) > 1e12 else float(raw_added)
        except (ValueError, TypeError):
            added_ts = 0.0
        out.append(
            {
                "url": clean_url,
                "title": title or clean_url,
                "folder": folder or "Imported",
                "added_at": max(0.0, added_ts),
                "source": "firefox_json",
            }
        )
    elif isinstance(node.get("children"), list):
        sub = f"{folder}/{title}".strip("/") if title else folder
        for child in node["children"]:
            if isinstance(child, Mapping):
                _walk_firefox_bookmarks(child, sub, out)


def import_external_browser_bookmarks(
    raw_data: Union[str, bytes, Mapping[str, Any]],
    *,
    source_format: str = "auto",
) -> List[Dict[str, Any]]:
    """#194 Import bookmarks from Firefox/Chrome/Brave/Edge/Vivaldi JSON or Netscape HTML."""
    fmt = str(source_format or "auto").strip().lower()
    if isinstance(raw_data, bytes):
        text = raw_data.decode("utf-8", errors="replace")
        obj: Optional[Mapping[str, Any]] = None
    elif isinstance(raw_data, Mapping):
        text = ""
        obj = raw_data
    else:
        text = str(raw_data or "")
        obj = None

    if fmt in ("auto", "netscape", "html") and obj is None:
        stripped = text.lstrip()
        if fmt in ("netscape", "html") or stripped.startswith("<"):
            parser = _NetscapeBookmarkParser()
            parser.feed(text)
            parser.close()
            return parser.items

    if obj is None:
        parsed = json.loads(text)
        if not isinstance(parsed, Mapping):
            raise ValueError("Bookmark JSON root must be an object")
        obj = parsed

    out: List[Dict[str, Any]] = []
    if fmt in ("chromium", "chrome", "brave", "edge", "vivaldi") or (fmt == "auto" and isinstance(obj.get("roots"), Mapping)):
        roots = obj.get("roots", {})
        if isinstance(roots, Mapping):
            for _rk, rnode in roots.items():
                if isinstance(rnode, Mapping):
                    _walk_chromium_bookmarks(rnode, "", out)
        return out
    if fmt == "firefox" or (fmt == "auto" and ("children" in obj or obj.get("type") == "text/x-moz-place-container")):
        _walk_firefox_bookmarks(obj, "", out)
        return out
    raise ValueError(f"Unrecognized bookmark export format: {source_format!r}")


def compute_privacy_energy_dashboard(stats: Mapping[str, Any]) -> Dict[str, Any]:
    """#198 Compute local privacy & energy savings dashboard metrics (deterministic, offline)."""
    blocked_trackers = max(0, int(stats.get("blocked_trackers", 0)))
    blocked_ads = max(0, int(stats.get("blocked_ads", 0)))
    blocked_scripts = max(0, int(stats.get("blocked_scripts", 0)))
    sleeping_tabs = max(0, int(stats.get("sleeping_tabs", 0)))
    active_tabs = max(0, int(stats.get("active_tabs", 0)))
    session_hours = max(0.0, float(stats.get("session_hours", 1.0)))
    dark_amoled_hours = max(0.0, float(stats.get("dark_amoled_hours", 0.0)))
    eco_qos = bool(stats.get("eco_qos_enabled", False))

    explicit_bytes = stats.get("bytes_saved")
    if isinstance(explicit_bytes, (int, float)) and explicit_bytes >= 0:
        bytes_saved = float(explicit_bytes)
    else:
        bytes_saved = blocked_trackers * 45_000.0 + blocked_ads * 320_000.0 + blocked_scripts * 85_000.0

    data_saved_mb = round(bytes_saved / (1024.0 * 1024.0), 3)
    memory_saved_mb = round(sleeping_tabs * 112.0, 1)
    # Conservative estimates: ~0.06 Wh/MB network+decode avoided, ~0.8 Wh per sleeping tab-hour,
    # ~0.4 Wh/h OLED black savings, ~0.75 Wh/h EcoQoS background throttling.
    energy_wh = (
        data_saved_mb * 0.06
        + sleeping_tabs * session_hours * 0.8
        + dark_amoled_hours * 0.4
        + (session_hours * 0.75 if eco_qos else 0.0)
    )
    energy_wh = round(energy_wh, 3)
    co2_g = round(energy_wh * 0.4, 3)

    total_blocked = blocked_trackers + blocked_ads + blocked_scripts
    privacy_score = min(100, 40 + min(45, total_blocked) + (15 if stats.get("gpc_enabled", True) else 0))
    total_tabs = max(1, sleeping_tabs + active_tabs)
    eco_score = min(
        100,
        int(round(30 + (sleeping_tabs / total_tabs) * 40 + (15 if eco_qos else 0) + min(15, dark_amoled_hours * 3))),
    )
    return {
        "trackers_blocked_total": total_blocked,
        "data_saved_mb": data_saved_mb,
        "memory_saved_mb": memory_saved_mb,
        "estimated_energy_saved_wh": energy_wh,
        "estimated_co2_saved_g": co2_g,
        "privacy_score": privacy_score,
        "eco_score": eco_score,
    }


# ---------------------------------------------------------------------------
# Accessibility (#362, #366, #367, #368, #369, #370, #376, #379, #380)
# ---------------------------------------------------------------------------

# Machado et al. (2009) severity=1.0 RGB color-deficiency simulation matrices (4x5 feColorMatrix)
_CVD_MATRICES: Dict[str, Tuple[float, ...]] = {
    "protanopia": (
        0.152286, 1.052583, -0.204868, 0.0, 0.0,
        0.114503, 0.786281,  0.099216, 0.0, 0.0,
        -0.003882, -0.048116, 1.051998, 0.0, 0.0,
        0.0, 0.0, 0.0, 1.0, 0.0,
    ),
    "deuteranopia": (
        0.367322, 0.860646, -0.227968, 0.0, 0.0,
        0.280085, 0.672501,  0.047413, 0.0, 0.0,
        -0.011820, 0.042940, 0.968881, 0.0, 0.0,
        0.0, 0.0, 0.0, 1.0, 0.0,
    ),
    "tritanopia": (
        1.255528, -0.076749, -0.178779, 0.0, 0.0,
        -0.078411, 0.930809,  0.147602, 0.0, 0.0,
        0.004733,  0.691367,  0.303900, 0.0, 0.0,
        0.0, 0.0, 0.0, 1.0, 0.0,
    ),
}
_IDENTITY_MATRIX: Tuple[float, ...] = (
    1.0, 0.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 0.0, 1.0, 0.0,
)


def build_colorblind_filter_css(mode: str = "none", *, intensity: float = 1.0) -> str:
    """#362 Return self-contained CSS filter for Protanopia, Deuteranopia, Tritanopia, or Achromatopsia."""
    m = str(mode or "none").strip().lower()
    amt = max(0.0, min(1.0, float(intensity)))
    if m == "none" or amt == 0.0:
        return ""
    if m == "achromatopsia":
        return f"html {{ filter: grayscale({amt:.3f}) !important; }}"
    if m not in _CVD_MATRICES:
        raise ValueError(f"Unsupported colorblind mode: {mode!r}")
    mat = _CVD_MATRICES[m]
    blended = [
        _IDENTITY_MATRIX[i] * (1.0 - amt) + mat[i] * amt for i in range(20)
    ]
    vals = " ".join(f"{v:.6f}" for v in blended)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<filter id="f">'
        f'<feColorMatrix type="matrix" values="{vals}"/>'
        "</filter></svg>"
    )
    b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f'html {{ filter: url("data:image/svg+xml;base64,{b64}#f") !important; }}'


def build_freeze_animations_css(*, freeze_gifs_hint: bool = True) -> str:
    """#366 CSS disabling transitions, animations, smooth scroll, and blinking effects."""
    css = (
        "*, *::before, *::after {\n"
        "  animation-duration: 0.001ms !important;\n"
        "  animation-iteration-count: 1 !important;\n"
        "  animation-play-state: paused !important;\n"
        "  transition-duration: 0.001ms !important;\n"
        "  transition-delay: 0ms !important;\n"
        "  scroll-behavior: auto !important;\n"
        "}\n"
        "marquee, blink { animation: none !important; }\n"
    )
    if freeze_gifs_hint:
        css += 'img[src$=".gif" i] { opacity: 0.999; outline: 1px dashed rgba(212,163,89,0.45); }\n'
    return css


_BIONIC_ALLOWED_TAGS: Set[str] = {
    "article", "blockquote", "br", "code", "div", "em", "h1", "h2", "h3", "h4", "h5", "h6",
    "li", "ol", "p", "pre", "kbd", "samp", "section", "span", "strong", "u", "ul", "a", "b", "i",
}


def transform_bionic_reading_html(
    raw_html: str,
    *,
    fixation_ratio: float = 0.45,
    min_word_len: int = 2,
) -> str:
    """#367 XSS-safe Bionic Reading HTML transformer emitting strict CSP meta."""
    parser = _SafeHtmlSanitizer(
        allowed_tags=_BIONIC_ALLOWED_TAGS,
        bionic=True,
        fixation_ratio=fixation_ratio,
        min_word_len=min_word_len,
    )
    parser.feed(str(raw_html or ""))
    parser.close()
    return _wrap_html_doc(
        "XENO Bionic Reading",
        f'<article class="xeno-bionic-doc">{parser.get_html()}</article>',
        ".xeno-bionic{font-weight:700;color:#ffffff;}",
    )


def _kelvin_to_rgb(kelvin: int) -> Tuple[int, int, int]:
    temp = max(1900.0, min(6500.0, float(kelvin))) / 100.0
    if temp <= 66.0:
        r = 255.0
        g = 99.4708025861 * math.log(temp) - 161.1195681661
        if temp <= 19.0:
            b = 0.0
        else:
            b = 138.5177312231 * math.log(temp - 10.0) - 305.0447927307
    else:
        r, g, b = 255.0, 255.0, 255.0
    return (
        max(0, min(255, int(round(r)))),
        max(0, min(255, int(round(g)))),
        max(0, min(255, int(round(b)))),
    )


def build_night_kelvin_css(kelvin: int = 4500, *, strength: float = 1.0) -> str:
    """#368 Build warm night-light CSS tint overlay for color temperature in 1900K..6500K."""
    k = max(1900, min(6500, int(kelvin)))
    amt = max(0.0, min(1.0, float(strength)))
    if k >= 6500 or amt == 0.0:
        return ""
    r, g, b = _kelvin_to_rgb(k)
    warmth = (6500.0 - k) / (6500.0 - 1900.0)
    alpha = round(min(0.45, warmth * 0.42 * amt), 3)
    return (
        "html::after {\n"
        '  content: ""; position: fixed; inset: 0; pointer-events: none; z-index: 2147483646;\n'
        f"  background: rgba({r}, {g}, {b}, {alpha}); mix-blend-mode: multiply;\n"
        "}\n"
    )


class PomodoroEyeCareTimer:
    """#369 Combined Pomodoro cycle + 20-20-20 eye-care reminder state machine."""

    def __init__(
        self,
        *,
        work_seconds: float = 25 * 60,
        short_break_seconds: float = 5 * 60,
        long_break_seconds: float = 15 * 60,
        cycles_before_long: int = 4,
        eye_interval_seconds: float = 20 * 60,
        eye_break_seconds: float = 20.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.work_seconds = max(1.0, float(work_seconds))
        self.short_break_seconds = max(1.0, float(short_break_seconds))
        self.long_break_seconds = max(1.0, float(long_break_seconds))
        self.cycles_before_long = max(1, int(cycles_before_long))
        self.eye_interval_seconds = max(1.0, float(eye_interval_seconds))
        self.eye_break_seconds = max(1.0, float(eye_break_seconds))
        self._clock = clock
        self.phase: str = "idle"  # idle | work | short_break | long_break
        self.running: bool = False
        self.completed_pomodoros: int = 0
        self._phase_remaining: float = self.work_seconds
        self._eye_elapsed: float = 0.0
        self._eye_due: bool = False
        self._last_ts: Optional[float] = None

    def start(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        ts = self._clock() if now is None else float(now)
        self.phase = "work"
        self.running = True
        self._phase_remaining = self.work_seconds
        self._eye_elapsed = 0.0
        self._eye_due = False
        self._last_ts = ts
        return self.state(now=ts)

    def pause(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        ts = self._clock() if now is None else float(now)
        self.tick(now=ts)
        self.running = False
        self._last_ts = None
        return self.state(now=ts)

    def resume(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        ts = self._clock() if now is None else float(now)
        if self.phase == "idle":
            return self.start(now=ts)
        self.running = True
        self._last_ts = ts
        return self.state(now=ts)

    def reset(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        self.phase = "idle"
        self.running = False
        self.completed_pomodoros = 0
        self._phase_remaining = self.work_seconds
        self._eye_elapsed = 0.0
        self._eye_due = False
        self._last_ts = None
        return self.state(now=now)

    def acknowledge_eye_break(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        self._eye_due = False
        self._eye_elapsed = 0.0
        return self.state(now=now)

    def tick(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        ts = self._clock() if now is None else float(now)
        alerts: List[str] = []
        if self.running and self._last_ts is not None:
            dt = max(0.0, ts - self._last_ts)
            self._last_ts = ts
            self._phase_remaining -= dt
            if self.phase == "work":
                self._eye_elapsed += dt
                if not self._eye_due and self._eye_elapsed >= self.eye_interval_seconds:
                    self._eye_due = True
                    alerts.append("eye_break_20_20_20")
            if self._phase_remaining <= 0.0:
                if self.phase == "work":
                    self.completed_pomodoros += 1
                    if self.completed_pomodoros % self.cycles_before_long == 0:
                        self.phase = "long_break"
                        self._phase_remaining = self.long_break_seconds
                        alerts.append("long_break_start")
                    else:
                        self.phase = "short_break"
                        self._phase_remaining = self.short_break_seconds
                        alerts.append("short_break_start")
                    self._eye_due = False
                    self._eye_elapsed = 0.0
                else:
                    self.phase = "work"
                    self._phase_remaining = self.work_seconds
                    alerts.append("work_start")
        snap = self.state(now=ts)
        snap["alerts"] = alerts
        return snap

    def state(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        return {
            "phase": self.phase,
            "running": self.running,
            "remaining_seconds": round(max(0.0, self._phase_remaining), 2),
            "completed_pomodoros": self.completed_pomodoros,
            "eye_break_due": self._eye_due,
            "eye_break_seconds": self.eye_break_seconds,
            "eye_seconds_until_due": round(max(0.0, self.eye_interval_seconds - self._eye_elapsed), 2),
        }


@dataclasses.dataclass
class WindowPinOpacityConfig:
    """#370 Always-on-Top window pinning and opacity configuration (50..100%)."""

    always_on_top: bool = False
    opacity: int = 100
    click_through: bool = False
    only_when_unfocused: bool = False

    def __post_init__(self) -> None:
        self.opacity = max(50, min(100, int(self.opacity)))

    def effective_opacity(self, *, focused: bool = True) -> int:
        if self.only_when_unfocused and focused:
            return 100
        return self.opacity

    def opacity_alpha(self, *, focused: bool = True) -> float:
        return round(self.effective_opacity(focused=focused) / 100.0, 2)

    def to_cli_args(self) -> List[str]:
        args: List[str] = []
        if self.always_on_top:
            args.append("--topmost")
        if self.opacity < 100:
            args.extend(["--opacity", str(self.opacity)])
        return args

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> WindowPinOpacityConfig:
        return cls(
            always_on_top=bool(data.get("always_on_top", False)),
            opacity=int(data.get("opacity", 100)),
            click_through=bool(data.get("click_through", False)),
            only_when_unfocused=bool(data.get("only_when_unfocused", False)),
        )


class WcagSpacingProfileStore:
    """#376 WCAG 2.1 SC 1.4.12 Text Spacing profiles (global + per-domain overrides)."""

    GLOBAL_KEY = "__global__"
    MIN_LINE_HEIGHT = 1.5
    MIN_PARAGRAPH_SPACING_EM = 2.0
    MIN_LETTER_SPACING_EM = 0.12
    MIN_WORD_SPACING_EM = 0.16

    def __init__(self, *, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._profiles: Dict[str, Dict[str, Any]] = {}
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    def _norm_key(self, domain_or_url: str) -> str:
        raw = str(domain_or_url or self.GLOBAL_KEY).strip()
        if not raw or raw == self.GLOBAL_KEY:
            return self.GLOBAL_KEY
        return _normalize_domain(raw)

    @classmethod
    def meets_sc_1_4_12(cls, profile: Mapping[str, Any]) -> bool:
        return (
            float(profile.get("line_height", 0.0)) >= cls.MIN_LINE_HEIGHT
            and float(profile.get("paragraph_spacing_em", 0.0)) >= cls.MIN_PARAGRAPH_SPACING_EM
            and float(profile.get("letter_spacing_em", 0.0)) >= cls.MIN_LETTER_SPACING_EM
            and float(profile.get("word_spacing_em", 0.0)) >= cls.MIN_WORD_SPACING_EM
        )

    def set_profile(
        self,
        domain_or_url: str = GLOBAL_KEY,
        *,
        enabled: bool = True,
        line_height: float = 1.5,
        paragraph_spacing_em: float = 2.0,
        letter_spacing_em: float = 0.12,
        word_spacing_em: float = 0.16,
        enforce_wcag_minimums: bool = True,
    ) -> Dict[str, Any]:
        key = self._norm_key(domain_or_url)
        lh = float(line_height)
        ps = float(paragraph_spacing_em)
        ls = float(letter_spacing_em)
        ws = float(word_spacing_em)
        if enforce_wcag_minimums:
            lh = max(self.MIN_LINE_HEIGHT, lh)
            ps = max(self.MIN_PARAGRAPH_SPACING_EM, ps)
            ls = max(self.MIN_LETTER_SPACING_EM, ls)
            ws = max(self.MIN_WORD_SPACING_EM, ws)
        rec = {
            "scope": key,
            "enabled": bool(enabled),
            "line_height": round(lh, 3),
            "paragraph_spacing_em": round(ps, 3),
            "letter_spacing_em": round(ls, 3),
            "word_spacing_em": round(ws, 3),
        }
        self._profiles[key] = rec
        if self._storage_path:
            self.save()
        return copy.deepcopy(rec)

    def get_profile(self, domain_or_url: str = GLOBAL_KEY) -> Optional[Dict[str, Any]]:
        try:
            key = self._norm_key(domain_or_url)
        except ValueError:
            key = self.GLOBAL_KEY
        rec = self._profiles.get(key) or self._profiles.get(self.GLOBAL_KEY)
        return copy.deepcopy(rec) if rec else None

    def build_css(self, domain_or_url: str = GLOBAL_KEY) -> str:
        prof = self.get_profile(domain_or_url)
        if not prof or not prof.get("enabled"):
            return ""
        return (
            "body, p, li, dd, dt, blockquote, td, th {\n"
            f"  line-height: {prof['line_height']} !important;\n"
            f"  letter-spacing: {prof['letter_spacing_em']}em !important;\n"
            f"  word-spacing: {prof['word_spacing_em']}em !important;\n"
            "}\n"
            f"p {{ margin-bottom: {prof['paragraph_spacing_em']}em !important; }}\n"
        )

    def delete_profile(self, domain_or_url: str) -> bool:
        try:
            key = self._norm_key(domain_or_url)
        except ValueError:
            return False
        if key not in self._profiles:
            return False
        del self._profiles[key]
        if self._storage_path:
            self.save()
        return True

    def list_profiles(self) -> List[Dict[str, Any]]:
        return [copy.deepcopy(self._profiles[k]) for k in sorted(self._profiles)]

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for WcagSpacingProfileStore.save()")
        _atomic_write_json(target, {"version": 1, "profiles": self._profiles})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json_dict(target) if target else None
        if not doc:
            return
        raw = doc.get("profiles", {})
        if isinstance(raw, dict):
            self._profiles = {str(k): v for k, v in raw.items() if isinstance(v, dict)}


def check_unsaved_forms_before_close(
    tabs: Sequence[Mapping[str, Any]],
    *,
    draft_urls: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """#379 Warn before closing tabs containing unsaved form edits or active drafts."""
    draft_keys = {_canonical_url_no_fragment(u) for u in (draft_urls or ()) if _canonical_url_no_fragment(u)}
    dirty_tabs: List[Dict[str, Any]] = []
    for idx, tab in enumerate(tabs):
        url = str(tab.get("url") or "")
        canon = _canonical_url_no_fragment(url)
        reasons: List[str] = []
        if tab.get("has_unsaved_form") or tab.get("form_dirty") or tab.get("unsaved_changes"):
            reasons.append("dirty_form")
        fields = tab.get("dirty_fields")
        if isinstance(fields, (list, tuple, set)) and len(fields) > 0:
            reasons.append(f"dirty_fields:{len(fields)}")
        if canon and canon in draft_keys:
            reasons.append("saved_draft")
        if reasons:
            dirty_tabs.append(
                {
                    "index": idx,
                    "id": str(tab.get("id") or idx),
                    "title": str(tab.get("title") or url or "Untitled"),
                    "url": url,
                    "reasons": reasons,
                }
            )
    count = len(dirty_tabs)
    should_confirm = count > 0
    msg = (
        f"{count} tab(s) have unsaved form changes. Close anyway?"
        if should_confirm
        else "All tabs are safe to close."
    )
    return {
        "can_close": not should_confirm,
        "should_confirm": should_confirm,
        "dirty_count": count,
        "dirty_tabs": dirty_tabs,
        "message": msg,
    }


def compute_rtl_layout_mirror(
    rects: Sequence[Mapping[str, Any]],
    container_width: int,
    *,
    rtl: bool = True,
) -> List[Dict[str, Any]]:
    """#380 Horizontally mirror layout rectangles inside ``[0, container_width]`` for RTL UI."""
    cw = int(container_width)
    if cw < 0:
        raise ValueError("container_width must be >= 0")
    out: List[Dict[str, Any]] = []
    for rect in rects:
        rec = copy.deepcopy(dict(rect))
        x = int(rec.get("x", 0))
        w = int(rec.get("width", 0))
        if rtl:
            rec["x"] = max(0, cw - (x + w))
        out.append(rec)
    return out
