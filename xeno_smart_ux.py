#!/usr/bin/env python3
"""XENO-Browser v8.1 Smart UX, Persistence & Structured Intelligence (stdlib only).

Provides:
  - #203 eval_omnibox_instant: safe recursive-descent calc, base, percent & unit converter
  - #204 score_frecency & rank_omnibox_frecency
  - #208 should_exempt_from_sleep: tab sleeping whitelist
  - #209 unwrap_redirect_url: safe redirect tracker unwrapper
  - #210 categorize_download & resolve_download_collision
  - #214 FormDraftStore: bounded atomic draft store refusing private windows
  - #217 build_clean_print_css: @media print decluttering stylesheet
  - #281 VersionedJsonStore: schema version + migrations + .bak recovery
  - #283 EventBus: thread-safe typed pub/sub with subscriber error isolation
  - #284 PerfTelemetry: bounded ring-buffer percentiles (p50/p95/p99/max)
  - #295 extract_structured_page: title, OG, JSON-LD, canonical, feeds & tables
  - #296 run_recipe: declarative bounded step runner
  - #299 build_diagnostics_html: Obsidian & Warm Brass xeno://diagnostics page
"""

from __future__ import annotations

import base64
import collections
import copy
import csv
import fnmatch
import html
import html.parser
import io
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import xml.dom.minidom
import xml.etree.ElementTree as ET
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Sequence, Tuple

MAX_CALC_LEN = 256
MAX_CALC_DEPTH = 48
MAX_HTML_BYTES = 2 * 1024 * 1024
MAX_TABLES = 32
MAX_TABLE_ROWS = 200
MAX_JSON_LD = 32
MAX_LINKS = 500
MAX_RECIPE_STEPS = 16
MAX_DRAFT_VALUE_BYTES = 64 * 1024
MAX_DRAFT_ENTRIES = 200
MAX_EVENT_ERRORS = 50

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

# ---------------------------------------------------------------------------
# #203 Safe Omnibox Instant Evaluator (NO eval())
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"\s*(?:(\d+(?:\.\d*)?|\.\d+)(?:[eE]([+-]?\d+))?|([+\-*/^%()]))")


class _CalcError(ValueError):
    pass


class _SafeCalcParser:
    """Recursive-descent arithmetic parser supporting + - * / ^ % ( ) and unary +/-."""

    def __init__(self, expr: str) -> None:
        self.tokens: List[Tuple[str, str]] = []
        pos = 0
        n = len(expr)
        while pos < n:
            if expr[pos].isspace():
                pos += 1
                continue
            m = _TOKEN_RE.match(expr, pos)
            if not m:
                raise _CalcError("unexpected token")
            if m.group(1) is not None:
                num_str = m.group(1) + (f"e{m.group(2)}" if m.group(2) is not None else "")
                self.tokens.append(("NUM", num_str))
            else:
                self.tokens.append(("OP", m.group(3)))
            pos = m.end()
        if not self.tokens:
            raise _CalcError("empty")
        self.idx = 0

    def _peek(self) -> Optional[Tuple[str, str]]:
        return self.tokens[self.idx] if self.idx < len(self.tokens) else None

    def _consume(self) -> Tuple[str, str]:
        tok = self.tokens[self.idx]
        self.idx += 1
        return tok

    def parse(self) -> float:
        val = self._parse_expr(0)
        if self.idx != len(self.tokens):
            raise _CalcError("trailing tokens")
        if not math.isfinite(val):
            raise _CalcError("non-finite result")
        return val

    def _parse_expr(self, depth: int) -> float:
        if depth > MAX_CALC_DEPTH:
            raise _CalcError("too deep")
        left = self._parse_term(depth + 1)
        while True:
            tok = self._peek()
            if tok is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
                op = self._consume()[1]
                right = self._parse_term(depth + 1)
                left = left + right if op == "+" else left - right
                if not math.isfinite(left):
                    raise _CalcError("overflow")
            else:
                break
        return left

    def _parse_term(self, depth: int) -> float:
        if depth > MAX_CALC_DEPTH:
            raise _CalcError("too deep")
        left = self._parse_unary(depth + 1)
        while True:
            tok = self._peek()
            if tok is not None and tok[0] == "OP" and tok[1] in ("*", "/", "%"):
                op = self._consume()[1]
                right = self._parse_unary(depth + 1)
                if op == "*":
                    left *= right
                elif op == "/":
                    if right == 0.0:
                        raise _CalcError("division by zero")
                    left /= right
                else:
                    if right == 0.0:
                        raise _CalcError("modulo by zero")
                    left %= right
                if not math.isfinite(left):
                    raise _CalcError("overflow")
            else:
                break
        return left

    def _parse_unary(self, depth: int) -> float:
        if depth > MAX_CALC_DEPTH:
            raise _CalcError("too deep")
        tok = self._peek()
        if tok is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = self._consume()[1]
            val = self._parse_unary(depth + 1)
            return -val if op == "-" else val
        return self._parse_power(depth + 1)

    def _parse_power(self, depth: int) -> float:
        if depth > MAX_CALC_DEPTH:
            raise _CalcError("too deep")
        base = self._parse_primary(depth + 1)
        tok = self._peek()
        if tok is not None and tok[0] == "OP" and tok[1] == "^":
            self._consume()
            exp = self._parse_unary(depth + 1)
            if abs(exp) > 1000.0 or (abs(base) > 1e100 and exp > 2.0):
                raise _CalcError("exponent out of range")
            try:
                res = math.pow(base, exp)
            except (OverflowError, ValueError) as exc:
                raise _CalcError("power error") from exc
            if not math.isfinite(res):
                raise _CalcError("overflow")
            return res
        return base

    def _parse_primary(self, depth: int) -> float:
        if depth > MAX_CALC_DEPTH:
            raise _CalcError("too deep")
        tok = self._peek()
        if tok is None:
            raise _CalcError("unexpected EOF")
        if tok[0] == "NUM":
            self._consume()
            val = float(tok[1])
            if not math.isfinite(val):
                raise _CalcError("non-finite literal")
            return val
        if tok == ("OP", "("):
            self._consume()
            val = self._parse_expr(depth + 1)
            close = self._peek()
            if close != ("OP", ")"):
                raise _CalcError("missing closing paren")
            self._consume()
            return val
        raise _CalcError("unexpected symbol")


def _fmt_number(val: float) -> str:
    if abs(val) < 1e15 and abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:.6f}".rstrip("0").rstrip(".")


_BASE_CONV_RE = re.compile(
    r"^\s*(0[xX][0-9a-fA-F]+|0[bB][01]+|0[oO][0-7]+|[+-]?\d+)\s+(?:to|in)\s+(dec|decimal|hex|bin|binary|oct|octal)\s*$",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*%\s*of\s*([+-]?\d+(?:\.\d+)?)\s*$", re.IGNORECASE)
_UNIT_RE = re.compile(
    r"^\s*([+-]?\d+(?:\.\d+)?)\s*(c|f|km|mi|kg|lb|lbs|m|ft|gb|mb|px|rem)\s+(?:to|in)\s+(c|f|km|mi|kg|lb|lbs|m|ft|gb|mb|px|rem)\s*$",
    re.IGNORECASE,
)


def _convert_unit(val: float, src: str, dst: str) -> Optional[float]:
    s = "lb" if src == "lbs" else src
    d = "lb" if dst == "lbs" else dst
    if s == d:
        return val
    pair = (s, d)
    if pair == ("c", "f"):
        return val * 9.0 / 5.0 + 32.0
    if pair == ("f", "c"):
        return (val - 32.0) * 5.0 / 9.0
    factors: Dict[Tuple[str, str], float] = {
        ("km", "mi"): 0.621371192,
        ("mi", "km"): 1.609344,
        ("kg", "lb"): 2.20462262,
        ("lb", "kg"): 0.45359237,
        ("m", "ft"): 3.2808399,
        ("ft", "m"): 0.3048,
        ("gb", "mb"): 1024.0,
        ("mb", "gb"): 1.0 / 1024.0,
        ("px", "rem"): 1.0 / 16.0,
        ("rem", "px"): 16.0,
    }
    mul = factors.get(pair)
    return val * mul if mul is not None else None


def eval_omnibox_instant(query: str) -> Optional[Dict[str, str]]:
    """Evaluate safe omnibox instant answers (calc, base, percent, units) without eval()."""
    if not isinstance(query, str):
        return None
    raw = query.strip()
    if not raw or len(raw) > MAX_CALC_LEN or _CTRL_RE.search(raw):
        return None

    # 1. Base conversion
    mb = _BASE_CONV_RE.match(raw)
    if mb:
        num_txt, target = mb.group(1), mb.group(2).lower()
        try:
            n = int(num_txt, 0)
        except ValueError:
            return None
        if abs(n) > (1 << 128):
            return None
        if target in ("dec", "decimal"):
            res = str(n)
        elif target == "hex":
            res = hex(n)
        elif target in ("bin", "binary"):
            res = bin(n)
        else:
            res = oct(n)
        return {"kind": "base", "expression": raw, "result": res}

    # 2. Percentage
    mp = _PERCENT_RE.match(raw)
    if mp:
        pct = float(mp.group(1))
        base = float(mp.group(2))
        val = (pct / 100.0) * base
        if not math.isfinite(val):
            return None
        return {"kind": "percent", "expression": raw, "result": _fmt_number(val)}

    # 3. Unit conversion
    mu = _UNIT_RE.match(raw)
    if mu:
        val = float(mu.group(1))
        src, dst = mu.group(2).lower(), mu.group(3).lower()
        conv = _convert_unit(val, src, dst)
        if conv is None or not math.isfinite(conv):
            return None
        return {"kind": "unit", "expression": raw, "result": f"{_fmt_number(conv)} {dst}"}

    # 4. Safe arithmetic (must contain at least one operator or hex/paren? require digit + operator to avoid plain words/numbers)
    if not re.fullmatch(r"[0-9+\-*/^%().eE\s]+", raw):
        return None
    if not any(op in raw for op in "+-*/^%"):
        return None
    try:
        parser = _SafeCalcParser(raw)
        val = parser.parse()
    except _CalcError:
        return None
    return {"kind": "calc", "expression": raw, "result": _fmt_number(val)}


# ---------------------------------------------------------------------------
# #204 Frecency Scorer & Omnibox Ranker
# ---------------------------------------------------------------------------


def score_frecency(
    visits: int,
    age_hours: float,
    typed: bool = False,
    bookmarked: bool = False,
) -> float:
    """Compute a bounded, decaying frecency score for history/bookmark items."""
    v = max(0, int(visits))
    age = max(0.0, float(age_hours)) if math.isfinite(age_hours) else 1e6
    if age <= 4.0:
        recency = 1.0
    elif age <= 24.0:
        recency = 0.8
    elif age <= 168.0:
        recency = 0.55
    elif age <= 720.0:
        recency = 0.35
    else:
        recency = 0.15
    # Smooth exponential micro-decay within buckets
    recency *= math.exp(-age / 2160.0)
    freq = math.log1p(v) * 20.0
    bonus = (15.0 if typed else 0.0) + (20.0 if bookmarked else 0.0)
    return round((freq + bonus) * recency, 4)


def rank_omnibox_frecency(
    items: Sequence[Mapping[str, Any]],
    query: str = "",
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """Filter and rank omnibox candidates by frecency and query relevance."""
    q = str(query or "").strip().lower()
    cap = max(0, int(limit))
    ranked: List[Tuple[float, Dict[str, Any]]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        url = str(item.get("url") or "")
        title = str(item.get("title") or "")
        hay_url = url.lower()
        hay_title = title.lower()
        match_boost = 0.0
        if q:
            if q in hay_url or q in hay_title:
                if hay_title.startswith(q) or hay_url.startswith(q):
                    match_boost = 25.0
                else:
                    match_boost = 10.0
            else:
                continue
        sc = score_frecency(
            visits=int(item.get("visits", 0)),
            age_hours=float(item.get("age_hours", 0.0)),
            typed=bool(item.get("typed", False)),
            bookmarked=bool(item.get("bookmarked", False)),
        )
        entry = dict(item)
        entry["frecency"] = round(sc + match_boost, 4)
        ranked.append((entry["frecency"], entry))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [entry for _, entry in ranked[:cap]]


# ---------------------------------------------------------------------------
# #208 Sleep Exemption Whitelist
# ---------------------------------------------------------------------------

DEFAULT_SLEEP_EXEMPT_HOSTS: Tuple[str, ...] = (
    "localhost",
    "127.0.0.1",
    "::1",
    "meet.google.com",
    "discord.com",
    "teams.microsoft.com",
)


def _norm_host(url_or_host: str) -> str:
    raw = str(url_or_host or "").strip()
    if not raw or _CTRL_RE.search(raw):
        return ""
    if "://" in raw:
        try:
            parsed = urllib.parse.urlparse(raw)
        except ValueError:
            return ""
        return (parsed.hostname or "").rstrip(".").lower().strip("[]")
    cand = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    try:
        parsed = urllib.parse.urlparse(f"http://{cand}")
    except ValueError:
        return ""
    return (parsed.hostname or "").rstrip(".").lower().strip("[]")


def should_exempt_from_sleep(url: str, custom_whitelist: Optional[Sequence[str]] = None) -> bool:
    """Return True if a tab URL must never be suspended/slept."""
    host = _norm_host(url)
    if not host:
        return False
    if host.endswith(".localhost"):
        return True
    patterns: List[str] = list(DEFAULT_SLEEP_EXEMPT_HOSTS)
    if custom_whitelist:
        patterns.extend(str(p).strip().lower().strip("[]").rstrip(".") for p in custom_whitelist if p)
    for pat in patterns:
        if not pat:
            continue
        if "*" in pat or "?" in pat:
            if fnmatch.fnmatchcase(host, pat):
                return True
        elif host == pat or (pat not in ("127.0.0.1", "::1") and host.endswith("." + pat)):
            return True
    return False


# ---------------------------------------------------------------------------
# #209 Safe Redirect Unwrapper
# ---------------------------------------------------------------------------

_REDIRECT_RULES: Tuple[Tuple[str, Tuple[str, ...], Tuple[str, ...]], ...] = (
    ("google.com", ("/url",), ("q", "url")),
    ("l.facebook.com", ("/l.php",), ("u",)),
    ("lm.facebook.com", ("/l.php",), ("u",)),
    ("out.reddit.com", ("", "/"), ("url",)),
    ("safelinks.protection.outlook.com", ("", "/"), ("url",)),
    ("youtube.com", ("/redirect",), ("q",)),
)


def _is_safe_http_target(candidate: str) -> bool:
    raw = str(candidate or "").strip()
    if not raw or _CTRL_RE.search(raw):
        return False
    try:
        p = urllib.parse.urlparse(raw)
    except ValueError:
        return False
    return p.scheme.lower() in ("http", "https") and bool(p.hostname)


def unwrap_redirect_url(url: str) -> Tuple[str, bool]:
    """Unwrap known tracking redirectors if and only if the target is safe http(s)."""
    current = str(url or "").strip()
    if not current or _CTRL_RE.search(current):
        return current, False
    unwrapped_any = False
    for _hop in range(3):
        try:
            parsed = urllib.parse.urlparse(current)
        except ValueError:
            break
        if parsed.scheme.lower() not in ("http", "https"):
            break
        host = (parsed.hostname or "").rstrip(".").lower()
        path = parsed.path or ""
        matched_target: Optional[str] = None
        for r_host, r_paths, r_params in _REDIRECT_RULES:
            if host == r_host or host.endswith("." + r_host):
                if path in r_paths or "" in r_paths:
                    qs = urllib.parse.parse_qs(parsed.query)
                    for key in r_params:
                        vals = qs.get(key)
                        if vals and vals[0]:
                            matched_target = vals[0].strip()
                            break
                    if matched_target is not None:
                        break
        if matched_target and _is_safe_http_target(matched_target):
            current = matched_target
            unwrapped_any = True
        else:
            break
    return current, unwrapped_any


# ---------------------------------------------------------------------------
# #210 Download Categorizer & Collision Resolver
# ---------------------------------------------------------------------------

_CATEGORY_MAP: Dict[str, str] = {
    **{e: "documents" for e in (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".rtf", ".odt", ".csv")},
    **{e: "images" for e in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".avif", ".tiff")},
    **{e: "videos" for e in (".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v")},
    **{e: "audio" for e in (".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus")},
    **{e: "archives" for e in (".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar")},
    **{e: "code" for e in (".py", ".rs", ".js", ".ts", ".c", ".h", ".cpp", ".go", ".java", ".html", ".css", ".sh", ".ps1")},
    **{e: "data" for e in (".json", ".xml", ".yaml", ".yml", ".toml", ".sqlite", ".db", ".parquet")},
    **{e: "installers" for e in (".exe", ".msi", ".dmg", ".deb", ".rpm", ".appimage", ".pkg")},
}


def categorize_download(filename: str) -> str:
    """Return a clean download category bucket for a filename."""
    base = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip().lower()
    if "." not in base:
        return "other"
    ext = "." + base.rsplit(".", 1)[-1]
    return _CATEGORY_MAP.get(ext, "other")


def resolve_download_collision(target_dir: str, filename: str) -> str:
    """Return a collision-free absolute path inside target_dir."""
    safe_name = str(filename or "download").replace("\\", "/").rsplit("/", 1)[-1].strip()
    safe_name = _CTRL_RE.sub("", safe_name)
    if not safe_name or safe_name in (".", ".."):
        safe_name = "download"
    base_dir = os.path.abspath(target_dir)
    cand = os.path.join(base_dir, safe_name)
    if not os.path.exists(cand):
        return cand
    if "." in safe_name and not safe_name.startswith("."):
        stem, ext = safe_name.rsplit(".", 1)
        ext = "." + ext
    else:
        stem, ext = safe_name, ""
    for n in range(1, 10000):
        cand = os.path.join(base_dir, f"{stem} ({n}){ext}")
        if not os.path.exists(cand):
            return cand
    return os.path.join(base_dir, f"{stem}-{uuid.uuid4().hex[:8]}{ext}")


# ---------------------------------------------------------------------------
# Atomic JSON helper
# ---------------------------------------------------------------------------


def _atomic_write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_ux_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# #214 FormDraftStore (Strict Private Window Refusal + TTL)
# ---------------------------------------------------------------------------


class FormDraftStore:
    """Bounded atomic form-draft store keyed by origin + field with strict private refusal."""

    def __init__(
        self,
        storage_path: Optional[str] = None,
        *,
        ttl_seconds: float = 86400.0,
        max_entries: int = MAX_DRAFT_ENTRIES,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._ttl = max(1.0, float(ttl_seconds))
        self._max_entries = max(1, int(max_entries))
        self._clock: Callable[[], float] = clock or time.time
        self._drafts: Dict[str, Dict[str, Any]] = {}
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load()

    @staticmethod
    def _make_key(origin: str, field: str) -> str:
        o = _norm_host(origin)
        f = str(field or "").strip().lower()[:128]
        if not o or not f:
            raise ValueError("origin and field must be non-empty")
        return f"{o}::{f}"

    def save_draft(self, origin: str, field: str, value: str, *, in_private: bool = False) -> bool:
        if in_private:
            return False
        key = self._make_key(origin, field)
        text = str(value or "")
        if len(text.encode("utf-8", errors="ignore")) > MAX_DRAFT_VALUE_BYTES:
            raise ValueError("Draft value exceeds maximum allowed size")
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            if key not in self._drafts and len(self._drafts) >= self._max_entries:
                oldest = min(self._drafts, key=lambda k: float(self._drafts[k].get("updated_at", 0.0)))
                self._drafts.pop(oldest, None)
            self._drafts[key] = {
                "origin": _norm_host(origin),
                "field": str(field).strip().lower()[:128],
                "value": text,
                "updated_at": now,
            }
            if self._storage_path:
                _atomic_write_json(self._storage_path, {"version": 1, "drafts": self._drafts})
        return True

    def get_draft(self, origin: str, field: str, *, in_private: bool = False) -> Optional[str]:
        if in_private:
            return None
        try:
            key = self._make_key(origin, field)
        except ValueError:
            return None
        with self._lock:
            self._prune_locked(self._clock())
            rec = self._drafts.get(key)
            return str(rec["value"]) if rec is not None else None

    def delete_draft(self, origin: str, field: str) -> bool:
        try:
            key = self._make_key(origin, field)
        except ValueError:
            return False
        with self._lock:
            removed = self._drafts.pop(key, None) is not None
            if removed and self._storage_path:
                _atomic_write_json(self._storage_path, {"version": 1, "drafts": self._drafts})
            return removed

    def clear_origin(self, origin: str) -> int:
        host = _norm_host(origin)
        with self._lock:
            keys = [k for k, v in self._drafts.items() if v.get("origin") == host]
            for k in keys:
                self._drafts.pop(k, None)
            if keys and self._storage_path:
                _atomic_write_json(self._storage_path, {"version": 1, "drafts": self._drafts})
            return len(keys)

    def _prune_locked(self, now: float) -> int:
        expired = [k for k, v in self._drafts.items() if now - float(v.get("updated_at", 0.0)) > self._ttl]
        for k in expired:
            self._drafts.pop(k, None)
        return len(expired)

    def prune_expired(self) -> int:
        with self._lock:
            n = self._prune_locked(self._clock())
            if n and self._storage_path:
                _atomic_write_json(self._storage_path, {"version": 1, "drafts": self._drafts})
            return n

    def list_drafts(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._prune_locked(self._clock())
            return [copy.deepcopy(v) for v in self._drafts.values()]

    def load(self) -> None:
        if not self._storage_path or not os.path.isfile(self._storage_path):
            return
        try:
            with open(self._storage_path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(doc, dict) and isinstance(doc.get("drafts"), dict):
            with self._lock:
                loaded: Dict[str, Dict[str, Any]] = {}
                for k, v in doc["drafts"].items():
                    if isinstance(v, dict) and "value" in v:
                        loaded[str(k)] = dict(v)
                self._drafts = loaded
                self._prune_locked(self._clock())


# ---------------------------------------------------------------------------
# #217 Clean Print CSS
# ---------------------------------------------------------------------------


def build_clean_print_css() -> str:
    """Return a clean @media print stylesheet stripping nav/ads/sidebars/sticky chrome."""
    return (
        "@media print {\n"
        "  *, *::before, *::after { background: transparent !important; color: #111 !important; box-shadow: none !important; }\n"
        "  nav, aside, footer.site-footer, .navbar, .nav, .sidebar, .ad, .ads, .ad-banner, .advertisement,\n"
        "  .cookie-banner, .newsletter-popup, .sticky, [data-sticky], .social-share, iframe { display: none !important; }\n"
        "  body { font: 11pt/1.55 Georgia, 'Times New Roman', serif; margin: 1.5cm; max-width: none !important; }\n"
        "  main, article { width: 100% !important; max-width: none !important; margin: 0 !important; padding: 0 !important; }\n"
        "  h1, h2, h3 { page-break-after: avoid; break-after: avoid; }\n"
        "  pre, blockquote, table, figure, img { page-break-inside: avoid; break-inside: avoid; max-width: 100% !important; }\n"
        "  a[href^='http']::after { content: ' (' attr(href) ')'; font-size: 9pt; color: #444 !important; }\n"
        "}\n"
    )


# ---------------------------------------------------------------------------
# #281 VersionedJsonStore (Schema Version + Migrations + .bak Recovery)
# ---------------------------------------------------------------------------


class VersionedJsonStore:
    """Crash-safe atomic JSON store with schema_version, migrations, .bak backup & recovery."""

    def __init__(
        self,
        path: str,
        *,
        schema_version: int = 1,
        default_factory: Optional[Callable[[], Dict[str, Any]]] = None,
        migrations: Optional[Mapping[int, Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.path = os.path.abspath(path)
        self.backup_path = self.path + ".bak"
        self.schema_version = int(schema_version)
        self._default_factory: Callable[[], Dict[str, Any]] = default_factory or dict
        self._migrations: Dict[int, Callable[[Dict[str, Any]], Dict[str, Any]]] = dict(migrations or {})
        self.recovered_from_backup = False

    def _migrate(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        ver = int(doc.get("schema_version", 1))
        data = doc
        while ver < self.schema_version:
            fn = self._migrations.get(ver)
            if fn is None:
                break
            data = dict(fn(copy.deepcopy(data)))
            ver = int(data.get("schema_version", ver + 1))
            data["schema_version"] = ver
        data["schema_version"] = self.schema_version
        return data

    def _try_read(self, file_path: str) -> Optional[Dict[str, Any]]:
        if not os.path.isfile(file_path):
            return None
        try:
            with open(file_path, "r", encoding="utf-8") as fh:
                parsed = json.load(fh)
        except (OSError, json.JSONDecodeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def load(self) -> Dict[str, Any]:
        with self._lock:
            self.recovered_from_backup = False
            primary = self._try_read(self.path)
            if primary is not None:
                return self._migrate(primary)
            backup = self._try_read(self.backup_path)
            if backup is not None:
                self.recovered_from_backup = True
                migrated = self._migrate(backup)
                _atomic_write_json(self.path, migrated)
                return migrated
            fresh = dict(self._default_factory())
            fresh["schema_version"] = self.schema_version
            return fresh

    def save(self, data: Mapping[str, Any]) -> None:
        with self._lock:
            payload = dict(data)
            payload["schema_version"] = self.schema_version
            # Rotate existing valid primary file to .bak before atomic replace.
            if os.path.isfile(self.path) and self._try_read(self.path) is not None:
                try:
                    with open(self.path, "rb") as src:
                        raw = src.read()
                    parent = os.path.dirname(self.backup_path)
                    os.makedirs(parent, exist_ok=True)
                    fd, tmp_bak = tempfile.mkstemp(prefix=".xeno_bak_", suffix=".tmp", dir=parent)
                    try:
                        with os.fdopen(fd, "wb") as dst:
                            dst.write(raw)
                        os.replace(tmp_bak, self.backup_path)
                    except Exception:
                        try:
                            os.unlink(tmp_bak)
                        except OSError:
                            pass
                        raise
                except OSError:
                    pass
            _atomic_write_json(self.path, payload)


# ---------------------------------------------------------------------------
# #283 Thread-Safe EventBus with Error Isolation
# ---------------------------------------------------------------------------


class EventBus:
    """Thread-safe typed pub/sub event bus isolating subscriber exceptions."""

    def __init__(self, *, max_errors: int = MAX_EVENT_ERRORS) -> None:
        self._lock = threading.RLock()
        self._subs: Dict[str, List[Tuple[str, Callable[[Any], None]]]] = {}
        self._errors: Deque[Dict[str, str]] = collections.deque(maxlen=max(1, int(max_errors)))

    def subscribe(self, event: str, handler: Callable[[Any], None]) -> str:
        ev = str(event or "").strip()
        if not ev:
            raise ValueError("Event name must be non-empty")
        token = uuid.uuid4().hex
        with self._lock:
            self._subs.setdefault(ev, []).append((token, handler))
        return token

    def unsubscribe(self, event_or_token: str, handler: Optional[Callable[[Any], None]] = None) -> bool:
        key = str(event_or_token or "").strip()
        removed = False
        with self._lock:
            if handler is not None:
                entries = self._subs.get(key)
                if entries:
                    new_entries = [(t, h) for t, h in entries if h is not handler]
                    removed = len(new_entries) != len(entries)
                    if new_entries:
                        self._subs[key] = new_entries
                    else:
                        self._subs.pop(key, None)
            else:
                for ev in list(self._subs.keys()):
                    entries = self._subs[ev]
                    new_entries = [(t, h) for t, h in entries if t != key]
                    if len(new_entries) != len(entries):
                        removed = True
                        if new_entries:
                            self._subs[ev] = new_entries
                        else:
                            self._subs.pop(ev, None)
        return removed

    def emit(self, event: str, payload: Any = None) -> int:
        ev = str(event or "").strip()
        with self._lock:
            handlers = [h for _, h in self._subs.get(ev, ())]
        ok_count = 0
        for h in handlers:
            try:
                h(payload)
                ok_count += 1
            except Exception as exc:
                with self._lock:
                    self._errors.append({"event": ev, "error": f"{type(exc).__name__}: {exc}"})
        return ok_count

    @property
    def last_errors(self) -> List[Dict[str, str]]:
        with self._lock:
            return list(self._errors)


# ---------------------------------------------------------------------------
# #284 Bounded PerfTelemetry Ring Buffer
# ---------------------------------------------------------------------------


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    idx = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    frac = idx - lo
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac)


class PerfTelemetry:
    """Thread-safe bounded ring-buffer telemetry tracker returning count, p50, p95, p99, max."""

    def __init__(self, capacity: int = 512) -> None:
        self._lock = threading.RLock()
        self._capacity = max(1, int(capacity))
        self._series: Dict[str, Deque[float]] = {}

    def record(self, metric: str, value: float) -> None:
        name = str(metric or "").strip()
        if not name:
            return
        fv = float(value)
        if not math.isfinite(fv):
            return
        with self._lock:
            buf = self._series.get(name)
            if buf is None:
                buf = collections.deque(maxlen=self._capacity)
                self._series[name] = buf
            buf.append(fv)

    def stats(self, metric: str) -> Dict[str, Any]:
        with self._lock:
            buf = self._series.get(metric)
            vals = sorted(buf) if buf else []
        if not vals:
            return {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
        return {
            "count": len(vals),
            "p50": round(_percentile(vals, 50.0), 4),
            "p95": round(_percentile(vals, 95.0), 4),
            "p99": round(_percentile(vals, 99.0), 4),
            "max": round(float(vals[-1]), 4),
        }

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            keys = list(self._series.keys())
        return {k: self.stats(k) for k in sorted(keys)}

    def reset(self, metric: Optional[str] = None) -> None:
        with self._lock:
            if metric is None:
                self._series.clear()
            else:
                self._series.pop(metric, None)


# ---------------------------------------------------------------------------
# #295 Structured Page Extractor
# ---------------------------------------------------------------------------


def _resolve_safe_url(href: str, base_url: str) -> str:
    raw = str(href or "").strip()
    if not raw or _CTRL_RE.search(raw):
        return ""
    joined = urllib.parse.urljoin(base_url, raw) if base_url else raw
    try:
        p = urllib.parse.urlparse(joined)
    except ValueError:
        return ""
    if p.scheme.lower() in ("http", "https") and p.hostname:
        return joined
    return ""


class _StructuredHTMLParser(html.parser.HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.in_title = False
        self.title_parts: List[str] = []
        self.description = ""
        self.canonical = ""
        self.og: Dict[str, str] = {}
        self.feeds: List[Dict[str, str]] = []
        self.in_json_ld = False
        self.json_ld_parts: List[str] = []
        self.json_ld: List[Any] = []
        self.tables: List[List[List[str]]] = []
        self._in_table = False
        self._cur_table: List[List[str]] = []
        self._in_row = False
        self._cur_row: List[str] = []
        self._in_cell = False
        self._cell_parts: List[str] = []
        self.links: List[str] = []
        self._seen_links: set[str] = set()

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs if k}
        if t == "title":
            self.in_title = True
        elif t == "meta":
            prop = ad.get("property", "").strip().lower()
            name = ad.get("name", "").strip().lower()
            content = ad.get("content", "").strip()
            if prop.startswith("og:") and content:
                self.og[prop] = content
            elif name == "description" and content and not self.description:
                self.description = content
        elif t == "link":
            rel = ad.get("rel", "").strip().lower()
            href = _resolve_safe_url(ad.get("href", ""), self.base_url)
            if rel == "canonical" and href and not self.canonical:
                self.canonical = href
            elif "alternate" in rel.split():
                ltype = ad.get("type", "").strip().lower()
                if ltype in ("application/rss+xml", "application/atom+xml", "application/xml") and href:
                    self.feeds.append({"title": ad.get("title", "").strip(), "type": ltype, "url": href})
        elif t == "script":
            stype = ad.get("type", "").strip().lower().split(";", 1)[0]
            if stype == "application/ld+json" and len(self.json_ld) < MAX_JSON_LD:
                self.in_json_ld = True
                self.json_ld_parts = []
        elif t == "table" and len(self.tables) < MAX_TABLES:
            self._in_table = True
            self._cur_table = []
        elif t == "tr" and self._in_table and len(self._cur_table) < MAX_TABLE_ROWS:
            self._in_row = True
            self._cur_row = []
        elif t in ("td", "th") and self._in_row:
            self._in_cell = True
            self._cell_parts = []
        elif t == "a" and len(self.links) < MAX_LINKS:
            href = _resolve_safe_url(ad.get("href", ""), self.base_url)
            if href and href not in self._seen_links:
                self._seen_links.add(href)
                self.links.append(href)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        elif t == "script" and self.in_json_ld:
            self.in_json_ld = False
            blob = "".join(self.json_ld_parts).strip()
            if blob and len(blob) <= 256 * 1024:
                try:
                    self.json_ld.append(json.loads(blob))
                except (json.JSONDecodeError, ValueError):
                    pass
            self.json_ld_parts = []
        elif t in ("td", "th") and self._in_cell:
            self._in_cell = False
            text = " ".join("".join(self._cell_parts).split())
            self._cur_row.append(text)
            self._cell_parts = []
        elif t == "tr" and self._in_row:
            self._in_row = False
            if self._cur_row:
                self._cur_table.append(self._cur_row)
            self._cur_row = []
        elif t == "table" and self._in_table:
            self._in_table = False
            if self._cur_table:
                self.tables.append(self._cur_table)
            self._cur_table = []

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_json_ld:
            self.json_ld_parts.append(data)
        if self._in_cell:
            self._cell_parts.append(data)


def extract_structured_page(html_text: str, base_url: str = "") -> Dict[str, Any]:
    """Safely extract title, OG metadata, description, JSON-LD, canonical, feeds, tables, and links."""
    raw = str(html_text or "")
    if len(raw) > MAX_HTML_BYTES:
        raw = raw[:MAX_HTML_BYTES]
    parser = _StructuredHTMLParser(base_url=str(base_url or ""))
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        pass
    title = " ".join("".join(parser.title_parts).split())
    return {
        "title": title,
        "description": parser.description,
        "canonical": parser.canonical,
        "og": parser.og,
        "json_ld": parser.json_ld,
        "feeds": parser.feeds,
        "tables": parser.tables,
        "links": parser.links,
    }


# ---------------------------------------------------------------------------
# #296 Declarative Safe Recipe Runner
# ---------------------------------------------------------------------------

_ALLOWED_RECIPE_STEPS = frozenset({
    "strip_tracking",
    "extract_structured",
    "extract_links",
    "extract_tables",
    "redact_secrets",
    "security_audit",
})


def run_recipe(recipe: Dict[str, Any], html_text: str, url: str = "") -> Dict[str, Any]:
    """Run a bounded sequence of safe, offline data extraction/sanitization steps."""
    if not isinstance(recipe, dict):
        raise ValueError("recipe must be a dict")
    raw_steps = recipe.get("steps")
    if not isinstance(raw_steps, list):
        raise ValueError("recipe['steps'] must be a list")
    if len(raw_steps) > MAX_RECIPE_STEPS:
        raise ValueError(f"recipe exceeds maximum {MAX_RECIPE_STEPS} steps")

    cur_url = str(url or "")
    cur_text = str(html_text or "")
    if len(cur_text) > MAX_HTML_BYTES:
        cur_text = cur_text[:MAX_HTML_BYTES]

    executed: List[str] = []
    results: Dict[str, Any] = {}
    cached_structured: Optional[Dict[str, Any]] = None

    for item in raw_steps:
        if isinstance(item, str):
            step_name = item.strip()
            params: Dict[str, Any] = {}
        elif isinstance(item, dict):
            step_name = str(item.get("op") or item.get("step") or "").strip()
            params = item
        else:
            raise ValueError(f"Invalid recipe step: {item!r}")

        if step_name not in _ALLOWED_RECIPE_STEPS:
            raise ValueError(f"Unknown recipe step: {step_name!r}")

        if step_name == "strip_tracking":
            from modules import mod_url_cleaner

            unwrapped, _ = unwrap_redirect_url(cur_url)
            cur_url = mod_url_cleaner.on_url(unwrapped)
            results["strip_tracking"] = cur_url
        elif step_name == "extract_structured":
            cached_structured = extract_structured_page(cur_text, base_url=cur_url)
            results["extract_structured"] = cached_structured
        elif step_name == "extract_links":
            if cached_structured is None:
                cached_structured = extract_structured_page(cur_text, base_url=cur_url)
            results["extract_links"] = list(cached_structured["links"])
        elif step_name == "extract_tables":
            if cached_structured is None:
                cached_structured = extract_structured_page(cur_text, base_url=cur_url)
            results["extract_tables"] = copy.deepcopy(cached_structured["tables"])
        elif step_name == "redact_secrets":
            import xeno_security_audit

            redacted, count = xeno_security_audit.redact_secrets(cur_text)
            cur_text = redacted
            cached_structured = None
            results["redact_secrets"] = {"redactions": count, "text": cur_text}
        elif step_name == "security_audit":
            import xeno_security_audit

            raw_hdrs = params.get("headers")
            hdrs: Dict[str, str] = (
                {str(k): str(v) for k, v in raw_hdrs.items()}
                if isinstance(raw_hdrs, Mapping)
                else {}
            )
            results["security_audit"] = {
                "headers": xeno_security_audit.grade_security_headers(hdrs, url=cur_url),
                "homograph": xeno_security_audit.detect_homograph_spoof(cur_url),
                "firewall": list(xeno_security_audit.check_navigation_firewall(cur_url)) if cur_url else [False, "empty_url"],
            }
        executed.append(step_name)

    return {
        "ok": True,
        "name": str(recipe.get("name") or "recipe"),
        "url": cur_url,
        "steps": executed,
        "results": results,
    }


# ---------------------------------------------------------------------------
# #299 Diagnostics HTML Page (Obsidian & Warm Brass, Strict CSP + Escaping)
# ---------------------------------------------------------------------------


def build_diagnostics_html(info: Mapping[str, Any]) -> str:
    """Render an Obsidian & Warm Brass xeno://diagnostics HTML page with strict CSP & escaping."""
    rows: List[str] = []
    for k, v in info.items():
        ek = html.escape(str(k), quote=True)
        if isinstance(v, (dict, list, tuple)):
            val_str = json.dumps(v, ensure_ascii=False, indent=2)
            ev = f"<pre>{html.escape(val_str, quote=True)}</pre>"
        else:
            ev = f"<code>{html.escape(str(v), quote=True)}</code>"
        rows.append(f"<tr><th>{ek}</th><td>{ev}</td></tr>")
    table_body = "\n".join(rows) if rows else "<tr><td colspan='2'>No diagnostics data.</td></tr>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>XENO Diagnostics</title>
<style>
  body {{ margin: 0; padding: 32px; background: #06070a; color: #ece6da; font: 14px/1.5 ui-sans-serif, system-ui, sans-serif; }}
  main {{ max-width: 960px; margin: 0 auto; }}
  header {{ border-bottom: 1px solid #3f3422; padding-bottom: 14px; margin-bottom: 22px; }}
  h1 {{ margin: 0; color: #e0b05c; font-size: 22px; letter-spacing: 0.04em; }}
  p.sub {{ margin: 6px 0 0; color: #9c9282; font-size: 13px; }}
  table {{ width: 100%; border-collapse: collapse; background: #0e1015; border: 1px solid #2b2720; border-radius: 10px; overflow: hidden; }}
  th, td {{ text-align: left; vertical-align: top; padding: 10px 14px; border-bottom: 1px solid #1e2028; }}
  th {{ width: 240px; color: #d4a359; font-weight: 600; word-break: break-word; }}
  td {{ color: #e6e1d6; word-break: break-word; }}
  code, pre {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12.5px; margin: 0; }}
  pre {{ white-space: pre-wrap; background: #14171f; padding: 8px 10px; border-radius: 6px; }}
</style>
</head>
<body>
<main>
  <header>
    <h1>xeno://diagnostics</h1>
    <p class="sub">XENO-Browser v8.1.0 &mdash; Local Runtime Diagnostics (CSP Locked)</p>
  </header>
  <table>
    <tbody>
      {table_body}
    </tbody>
  </table>
</main>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# v8.2 (#149, #159, #188) Code Snippets, Tables->CSV & Offline Dev Tools
# ---------------------------------------------------------------------------

_CODE_LANG_RE = re.compile(r"\b(?:language|lang)-([A-Za-z0-9_+-]+)\b", re.IGNORECASE)
_XXE_FORBIDDEN_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
MAX_DEV_TOOL_BYTES = 1024 * 1024


class _CodeSnippetParser(html.parser.HTMLParser):
    def __init__(self, max_snippets: int) -> None:
        super().__init__(convert_charrefs=True)
        self.max_snippets = max(0, int(max_snippets))
        self.snippets: List[Dict[str, str]] = []
        self._pre_depth = 0
        self._pre_lang = ""
        self._in_code = False
        self._code_lang = ""
        self._buf: List[str] = []

    @staticmethod
    def _lang_from_attrs(attrs: List[Tuple[str, Optional[str]]]) -> str:
        for k, v in attrs:
            if k and k.lower() == "class" and v:
                m = _CODE_LANG_RE.search(v)
                if m:
                    return m.group(1).lower()
            if k and k.lower() in ("data-lang", "data-language") and v:
                return v.strip().lower()[:32]
        return ""

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "pre":
            self._pre_depth += 1
            if self._pre_depth == 1:
                self._pre_lang = self._lang_from_attrs(attrs)
        elif t == "code" and self._pre_depth > 0 and not self._in_code:
            if len(self.snippets) < self.max_snippets:
                self._in_code = True
                self._code_lang = self._lang_from_attrs(attrs) or self._pre_lang
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "code" and self._in_code:
            self._in_code = False
            text = "".join(self._buf)
            self.snippets.append({"language": self._code_lang, "code": text})
            self._buf = []
            self._code_lang = ""
        elif t == "pre" and self._pre_depth > 0:
            self._pre_depth -= 1
            if self._pre_depth == 0:
                self._pre_lang = ""

    def handle_data(self, data: str) -> None:
        if self._in_code:
            self._buf.append(data)


def extract_code_snippets(html_text: str, max_snippets: int = 50) -> List[Dict[str, str]]:
    """Extract ``<pre><code>`` blocks with detected language class and unescaped code text."""
    raw = str(html_text or "")
    if len(raw) > MAX_HTML_BYTES:
        raw = raw[:MAX_HTML_BYTES]
    cap = max(0, int(max_snippets))
    if cap == 0:
        return []
    parser = _CodeSnippetParser(max_snippets=cap)
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        pass
    return parser.snippets[:cap]


def tables_to_csv(tables: Sequence[Sequence[Sequence[str]]]) -> List[str]:
    """Convert extracted 2D HTML tables into RFC 4180 CSV strings."""
    out: List[str] = []
    for table in tables:
        buf = io.StringIO()
        writer = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        for row in table:
            writer.writerow([str(cell) for cell in row])
        out.append(buf.getvalue())
    return out


def _b64url_decode_bytes(segment: str) -> bytes:
    cleaned = segment.strip()
    if not cleaned:
        raise ValueError("Empty base64url segment")
    pad = "=" * ((-len(cleaned)) % 4)
    return base64.urlsafe_b64decode((cleaned + pad).encode("ascii"))


def dev_tool_transform(mode: str, text: str) -> Dict[str, Any]:
    """Run offline developer utility transforms (no network, XXE-safe, NO JWT verification)."""
    m = str(mode or "").strip().lower()
    raw = str(text if text is not None else "")
    if len(raw.encode("utf-8", errors="ignore")) > MAX_DEV_TOOL_BYTES:
        raise ValueError("Input exceeds maximum allowed size (1 MiB)")

    if m == "jwt_decode":
        parts = raw.strip().split(".")
        if len(parts) != 3:
            raise ValueError("Invalid JWT format: expected 3 dot-separated segments")
        header_obj = json.loads(_b64url_decode_bytes(parts[0]).decode("utf-8"))
        payload_obj = json.loads(_b64url_decode_bytes(parts[1]).decode("utf-8"))
        exp_status = "missing"
        if isinstance(payload_obj, Mapping) and "exp" in payload_obj:
            exp_raw = payload_obj["exp"]
            if isinstance(exp_raw, (int, float)) and not isinstance(exp_raw, bool) and math.isfinite(float(exp_raw)):
                exp_status = "expired" if time.time() >= float(exp_raw) else "valid"
            else:
                exp_status = "invalid"
        header_pretty = json.dumps(header_obj, indent=2, sort_keys=True, ensure_ascii=False)
        payload_pretty = json.dumps(payload_obj, indent=2, sort_keys=True, ensure_ascii=False)
        return {
            "mode": "jwt_decode",
            "ok": True,
            "header": header_pretty,
            "payload": payload_pretty,
            "exp_status": exp_status,
            "signature_verified": False,
            "warning": "Signature is NOT verified (offline decode only).",
            "output": f"HEADER:\n{header_pretty}\n\nPAYLOAD:\n{payload_pretty}\n\nEXP: {exp_status} (signature NOT verified)",
        }

    if m == "base64_encode":
        encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
        return {"mode": "base64_encode", "ok": True, "output": encoded}

    if m == "base64_decode":
        compact = re.sub(r"\s+", "", raw)
        decoded_bytes = base64.b64decode(compact.encode("ascii"), validate=True)
        return {"mode": "base64_decode", "ok": True, "output": decoded_bytes.decode("utf-8")}

    if m == "xml_pretty":
        if _XXE_FORBIDDEN_RE.search(raw):
            raise ValueError("Rejected XML containing DOCTYPE or ENTITY declaration")
        root = ET.fromstring(raw)
        xml_bytes = ET.tostring(root, encoding="utf-8")
        dom = xml.dom.minidom.parseString(xml_bytes)
        pretty = dom.toprettyxml(indent="  ")
        lines = [line for line in pretty.splitlines() if line.strip()]
        return {"mode": "xml_pretty", "ok": True, "output": "\n".join(lines)}

    if m == "json_pretty":
        parsed = json.loads(raw)
        pretty_json = json.dumps(parsed, indent=2, sort_keys=True, ensure_ascii=False)
        return {"mode": "json_pretty", "ok": True, "output": pretty_json}

    raise ValueError(
        f"Unsupported dev tool mode: {mode!r} "
        "(expected jwt_decode, base64_encode, base64_decode, xml_pretty, or json_pretty)"
    )


# ---------------------------------------------------------------------------
# v10.0.0 (#297, #298) UnifiedKnowledgeIndex & Safe Declarative Page Transforms
# ---------------------------------------------------------------------------

_MAX_SNIPPET_LEN = 180


def _make_snippet(text: str, terms: Sequence[str]) -> str:
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    if len(clean) <= _MAX_SNIPPET_LEN:
        return clean
    low = clean.lower()
    hit = -1
    for term in terms:
        pos = low.find(term)
        if pos >= 0:
            hit = pos
            break
    if hit <= 0:
        return clean[: _MAX_SNIPPET_LEN - 3].rstrip() + "..."
    start = max(0, hit - 45)
    end = min(len(clean), start + _MAX_SNIPPET_LEN - 6)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end].strip()}{suffix}"


class UnifiedKnowledgeIndex:
    """Federated ranked search across bookmarks, reading list, notes, and history (#297)."""

    _KIND_BASE_BOOST: Dict[str, float] = {
        "bookmark": 3.0,
        "reading_list": 2.0,
        "note": 2.5,
        "history": 1.0,
    }

    def search(
        self,
        query: str,
        bookmarks: Optional[Sequence[Mapping[str, Any]]] = None,
        reading_list: Optional[Sequence[Mapping[str, Any]]] = None,
        notes: Optional[Any] = None,
        history: Optional[Sequence[Mapping[str, Any]]] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        cap = max(0, int(limit))
        if cap == 0:
            return []
        q_raw = str(query or "").strip().lower()
        terms = [t for t in q_raw.split() if t]

        candidates: List[Dict[str, Any]] = []
        for item in bookmarks or ():
            if isinstance(item, Mapping):
                tags = item.get("tags")
                tags_txt = " ".join(str(t) for t in tags) if isinstance(tags, (list, tuple)) else str(tags or "")
                folder = str(item.get("folder") or "")
                candidates.append({
                    "kind": "bookmark",
                    "title": str(item.get("title") or item.get("url") or ""),
                    "url": str(item.get("url") or ""),
                    "body": " ".join(part for part in (folder, tags_txt, str(item.get("description") or "")) if part),
                    "frecency_bonus": 0.0,
                })

        for item in reading_list or ():
            if isinstance(item, Mapping):
                body = " ".join(
                    str(item.get(k) or "")
                    for k in ("excerpt", "summary", "content", "description", "status")
                    if item.get(k)
                )
                candidates.append({
                    "kind": "reading_list",
                    "title": str(item.get("title") or item.get("url") or ""),
                    "url": str(item.get("url") or ""),
                    "body": body,
                    "frecency_bonus": 0.0,
                })

        if isinstance(notes, Mapping):
            for key, val in notes.items():
                if isinstance(val, Mapping):
                    text = str(val.get("text") or val.get("body") or val.get("note") or val.get("content") or "")
                    title = str(val.get("title") or key)
                    url = str(val.get("url") or (key if "://" in str(key) else f"https://{key}"))
                else:
                    text = str(val or "")
                    title = str(key)
                    url = str(key) if "://" in str(key) else f"https://{key}"
                candidates.append({
                    "kind": "note",
                    "title": title,
                    "url": url,
                    "body": text,
                    "frecency_bonus": 0.0,
                })
        elif notes is not None:
            for item in notes:
                if isinstance(item, Mapping):
                    domain_or_url = str(item.get("url") or item.get("domain") or "")
                    body = str(item.get("text") or item.get("body") or item.get("note") or item.get("content") or "")
                    candidates.append({
                        "kind": "note",
                        "title": str(item.get("title") or domain_or_url or "Note"),
                        "url": domain_or_url,
                        "body": body,
                        "frecency_bonus": 0.0,
                    })

        for item in history or ():
            if isinstance(item, Mapping):
                try:
                    visits = int(item.get("visits", 1))
                except (TypeError, ValueError):
                    visits = 1
                try:
                    age_h = float(item.get("age_hours", 24.0))
                except (TypeError, ValueError):
                    age_h = 24.0
                frec = score_frecency(
                    visits=visits,
                    age_hours=age_h,
                    typed=bool(item.get("typed", False)),
                    bookmarked=bool(item.get("bookmarked", False)),
                )
                candidates.append({
                    "kind": "history",
                    "title": str(item.get("title") or item.get("url") or ""),
                    "url": str(item.get("url") or ""),
                    "body": str(item.get("snippet") or item.get("description") or ""),
                    "frecency_bonus": min(12.0, frec * 0.12),
                })

        best_by_key: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        for cand in candidates:
            kind = cand["kind"]
            title = cand["title"]
            url = cand["url"]
            body = cand["body"]
            t_low = title.lower()
            u_low = url.lower()
            b_low = body.lower()

            if not q_raw:
                score = self._KIND_BASE_BOOST.get(kind, 1.0) + float(cand["frecency_bonus"])
            else:
                score = 0.0
                matched_terms = 0
                if q_raw in t_low:
                    score += 40.0
                    if t_low.startswith(q_raw):
                        score += 12.0
                if q_raw in u_low:
                    score += 25.0
                if q_raw in b_low:
                    score += 20.0
                for term in terms:
                    hit = False
                    if term in t_low:
                        score += 14.0 if t_low.startswith(term) else 10.0
                        hit = True
                    if term in u_low:
                        score += 7.0
                        hit = True
                    if term in b_low:
                        score += 5.0
                        hit = True
                    if hit:
                        matched_terms += 1
                if matched_terms == 0:
                    continue
                if matched_terms == len(terms):
                    score += 15.0
                score += self._KIND_BASE_BOOST.get(kind, 1.0) + float(cand["frecency_bonus"])

            snippet_src = body if body else url
            record = {
                "kind": kind,
                "title": title,
                "url": url,
                "snippet": _make_snippet(snippet_src, terms),
                "score": round(score, 4),
            }
            dedupe_key = (kind, url.lower(), title.lower())
            prev = best_by_key.get(dedupe_key)
            if prev is None or record["score"] > prev["score"]:
                best_by_key[dedupe_key] = record

        ranked = sorted(
            best_by_key.values(),
            key=lambda r: (-float(r["score"]), str(r["kind"]), str(r["title"]).lower()),
        )
        return ranked[:cap]


SAFE_PAGE_TRANSFORMS: Dict[str, Dict[str, str]] = {
    "readable_width": {
        "name": "readable_width",
        "label": "Readable Width",
        "description": "Centers main reading content to a comfortable 72ch measure.",
        "css": (
            "main, article, [role='main'], .content, .post, .article { "
            "max-width: 72ch !important; margin-left: auto !important; margin-right: auto !important; "
            "padding-left: 1.5rem !important; padding-right: 1.5rem !important; line-height: 1.65 !important; }\n"
            "p, li, blockquote { max-width: 72ch !important; line-height: 1.65 !important; }"
        ),
    },
    "strip_sticky": {
        "name": "strip_sticky",
        "label": "Strip Sticky Chrome",
        "description": "Converts fixed/sticky bars to static flow and hides common floating overlays.",
        "css": (
            "header, nav, footer, [style*='position: fixed'], [style*='position:fixed'], "
            "[style*='position: sticky'], [style*='position:sticky'], .sticky, .fixed-top, .fixed-bottom, "
            "[data-sticky], .floating-bar { position: static !important; top: auto !important; bottom: auto !important; }\n"
            ".cookie-banner, .newsletter-popup, .paywall-overlay { display: none !important; }"
        ),
    },
    "high_contrast_prose": {
        "name": "high_contrast_prose",
        "label": "High Contrast Prose",
        "description": "Applies high-contrast Obsidian & Warm Brass colors to prose and links.",
        "css": (
            "html, body, main, article { background: #0a0b0e !important; color: #f5f2ea !important; }\n"
            "p, li, dd, dt, td, th, h1, h2, h3, h4, h5, h6, blockquote { color: #f5f2ea !important; }\n"
            "a { color: #f0c46c !important; text-decoration: underline !important; }\n"
            "a:focus, button:focus { outline: 2px solid #f0c46c !important; outline-offset: 2px !important; }"
        ),
    },
    "print_clean": {
        "name": "print_clean",
        "label": "Print Clean",
        "description": "Applies decluttered print-friendly styling hiding ads, nav, and sidebars.",
        "css": (
            "nav, aside, .navbar, .nav, .sidebar, .ad, .ads, .ad-banner, .advertisement, "
            ".cookie-banner, .newsletter-popup, .social-share { display: none !important; }\n"
            + build_clean_print_css()
        ),
    },
    "outline_headings": {
        "name": "outline_headings",
        "label": "Outline Headings",
        "description": "Highlights document heading hierarchy with left brass accent rules.",
        "css": (
            "h1, h2, h3, h4, h5, h6 { border-left: 4px solid #e0b05c !important; "
            "padding: 4px 10px !important; margin-top: 1.2em !important; "
            "background: rgba(224, 176, 92, 0.12) !important; }\n"
            "h1 { border-left-width: 6px !important; }\n"
            "h3, h4, h5, h6 { border-left-color: #9c7a3e !important; }"
        ),
    },
    "hide_images": {
        "name": "hide_images",
        "label": "Hide Images",
        "description": "Hides images and video frames for calm, low-distraction reading.",
        "css": (
            "img, picture, video, canvas.hero-media { display: none !important; }\n"
            "figure > figcaption { display: block !important; font-style: italic !important; opacity: 0.85 !important; }"
        ),
    },
}


def get_safe_page_transform_js(name: str) -> str:
    """Return static declarative CSS injection JS for a built-in safe page transform (#298)."""
    key = str(name or "").strip().lower()
    spec = SAFE_PAGE_TRANSFORMS.get(key)
    if spec is None:
        raise ValueError(
            f"Unknown safe page transform: {name!r} "
            f"(available: {', '.join(sorted(SAFE_PAGE_TRANSFORMS.keys()))})"
        )
    style_id_json = json.dumps(f"xeno-transform-{key}")
    css_json = json.dumps(spec["css"])
    return (
        "(() => {\n"
        "  try {\n"
        f"    const id = {style_id_json};\n"
        f"    const css = {css_json};\n"
        "    if (!document || typeof document.createElement !== 'function') return false;\n"
        "    let el = document.getElementById(id);\n"
        "    if (!el) {\n"
        "      el = document.createElement('style');\n"
        "      el.id = id;\n"
        "      el.setAttribute('data-xeno-transform', id);\n"
        "      const parent = document.head || document.documentElement;\n"
        "      if (!parent || typeof parent.appendChild !== 'function') return false;\n"
        "      parent.appendChild(el);\n"
        "    }\n"
        "    el.textContent = css;\n"
        "    return true;\n"
        "  } catch (_err) { return false; }\n"
        "})()"
    )
