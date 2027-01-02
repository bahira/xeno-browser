#!/usr/bin/env python3
"""XENO-Browser v12.0.0 Spatial UI, Audio Soundscapes, Gestures & Accessibility (pure stdlib).

Implements 19 headless-safe deliverables:
  - #121 SpatialTabBoard (freeform 2D tab canvas, edges, SVG & CSP-safe HTML)
  - #123 build_peek_overlay_js (sandboxed link peek overlay JS)
  - #128 CollaborativeEasel (CRDT-lite LWW easel op log, merge, SVG/HTML)
  - #140 EphemeralBubbleSpec (Little Arc-style ephemeral bubble spec & tracker strip)
  - #148 ArxivPaperToolkit (ID parser, citation graph, PageRank, BibTeX, DOT/SVG)
  - #164 MouseGestureRecognizer (cardinal stroke recognizer & bindings)
  - #165 RockerGestureStateMachine (mouse rocker + wheel tab-switch state machine)
  - #167 synthesize_soundscape_wav (pure WAV PCM16 rain/brown-noise/cafe/lo-fi)
  - #168 UiSoundPackEngine (procedural UI micro-sound packs)
  - #169 ToolbarLayoutStore (persistent drag-drop toolbar customization)
  - #171 NtpWidgetRegistry (modular NTP widget registry + CSP-safe HTML)
  - #172 generate_procedural_wallpaper_svg (deterministic vector wallpapers)
  - #173 SpringPhysics1D (semi-implicit Euler damped harmonic oscillator)
  - #174 build_reading_ruler_js (focus-band reading ruler overlay JS)
  - #177 ContextMenuConfigStore (editable per-context right-click menus)
  - #178 VerticalTabBarLayout (4 px auto-hide vertical tab bar geometry)
  - #363 build_screen_loupe_js (high-contrast screen loupe accessibility JS)
  - #365 export_braille_simplified (Unicode Braille Grade-1 mapper & structured export)
  - #375 build_tab_mindmap_svg (radial two-level tab mind-map SVG)

Security invariants:
  - Zero external dependencies (Python 3.10+ stdlib only).
  - Every HTML builder emits literal STRICT_INTERNAL_CSP_META and escapes all
    untrusted text/attributes via html.escape(..., quote=True), with zero <script>
    tags or inline event handlers.
  - Every SVG builder escapes all untrusted text/tooltips, validates colors and
    finite coordinates, and emits zero <script> tags or event handlers.
  - Every JS builder uses DOM APIs (createElement / textContent / setAttribute),
    never innerHTML / outerHTML / eval / new Function / document.write.
"""

from __future__ import annotations

import collections
import dataclasses
import html
import io
import json
import math
import os
import random
import re
import struct
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import uuid
import wave
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

STRICT_INTERNAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"
STRICT_INTERNAL_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
)

SOUNDSCAPE_PRESETS: Tuple[str, ...] = ("rain", "brown-noise", "cafe", "lo-fi")
WALLPAPER_STYLES: Tuple[str, ...] = ("aurora", "topo", "mesh", "geometric", "starfield", "waves")

__all__ = [
    "STRICT_INTERNAL_CSP",
    "STRICT_INTERNAL_CSP_META",
    "SOUNDSCAPE_PRESETS",
    "WALLPAPER_STYLES",
    "BoardCard",
    "BoardEdge",
    "SpatialTabBoard",
    "build_peek_overlay_js",
    "EaselOp",
    "CollaborativeEasel",
    "EphemeralBubbleSpec",
    "ArxivPaper",
    "ArxivPaperToolkit",
    "MouseGestureRecognizer",
    "RockerGestureStateMachine",
    "synthesize_soundscape_wav",
    "UiSoundPackEngine",
    "ToolbarLayoutStore",
    "NtpWidgetRegistry",
    "generate_procedural_wallpaper_svg",
    "SpringPhysics1D",
    "build_reading_ruler_js",
    "ContextMenuConfigStore",
    "VerticalTabBarLayout",
    "build_screen_loupe_js",
    "text_to_braille",
    "export_braille_simplified",
    "build_tab_mindmap_svg",
]

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_TRACKING_PARAMS: frozenset[str] = frozenset({
    "fbclid",
    "gclid",
    "dclid",
    "gbraid",
    "wbraid",
    "mc_cid",
    "mc_eid",
    "ref_src",
    "igshid",
    "msclkid",
})
_DEFAULT_PALETTE: Tuple[str, ...] = (
    "#0f172a",
    "#1e293b",
    "#38bdf8",
    "#6366f1",
    "#2dd4bf",
    "#f43f5e",
    "#f59e0b",
    "#a78bfa",
)


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _safe_color(color: Any, default: str = "#38bdf8") -> str:
    s = str(color or "").strip()
    return s if _HEX_COLOR_RE.match(s) else default


def _safe_float(
    value: Any,
    default: float = 0.0,
    lo: Optional[float] = None,
    hi: Optional[float] = None,
) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    if lo is not None and v < lo:
        v = lo
    if hi is not None and v > hi:
        v = hi
    return v


def _safe_int(
    value: Any,
    default: int = 0,
    lo: Optional[int] = None,
    hi: Optional[int] = None,
) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    if lo is not None and v < lo:
        v = lo
    if hi is not None and v > hi:
        v = hi
    return v


def _safe_url(url: Any, *, allow_xeno: bool = False) -> str:
    raw = str(url or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError("Invalid URL")
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError as exc:
        raise ValueError("Malformed URL") from exc
    scheme = (parsed.scheme or "").lower()
    allowed = ("http", "https", "xeno") if allow_xeno else ("http", "https")
    if scheme not in allowed:
        raise ValueError(f"Unsupported URL scheme: {scheme!r}")
    if scheme != "xeno" and not parsed.hostname:
        raise ValueError("URL must include a hostname")
    return raw


def _js_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e")


def _truncate(text: Any, limit: int = 36) -> str:
    s = _CTRL_RE.sub(" ", str(text or "")).strip()
    if len(s) <= limit:
        return s
    return s[: max(1, limit - 1)] + "\u2026"


def _atomic_write_json(path: str, payload: Any) -> None:
    target = os.path.abspath(path)
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_v12_", suffix=".tmp", dir=parent)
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


def _wrap_csp_html(title: str, body_html: str, css: str = "") -> str:
    base_css = (
        "body{margin:0;font-family:system-ui,-apple-system,Segoe UI,sans-serif;"
        "background:#0b1120;color:#e2e8f0;line-height:1.45;}"
        ".xeno-card{background:#111827;border:1px solid #334155;border-radius:10px;padding:12px;}"
        "h1,h2,h3{margin:0 0 8px 0;color:#f8fafc;}"
        "a{color:#38bdf8;text-decoration:none;}"
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n'
        '<meta charset="utf-8">\n'
        f"{STRICT_INTERNAL_CSP_META}\n"
        f"<title>{_esc(title)}</title>\n"
        f"<style>{base_css}{css}</style>\n"
        "</head>\n<body>\n"
        f"{body_html}\n"
        "</body>\n</html>\n"
    )


def _strip_tracking_params(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    kept = [
        (k, v)
        for k, v in pairs
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(kept, doseq=True)))


def _encode_pcm16_wav(samples: Sequence[int], sample_rate: int, *, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        packed = struct.pack(f"<{len(samples)}h", *samples)
        wf.writeframes(packed)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# #121 SpatialTabBoard
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class BoardCard:
    card_id: str
    title: str
    url: str
    x: float = 40.0
    y: float = 40.0
    width: float = 240.0
    height: float = 136.0
    color: str = "#38bdf8"
    note: str = ""
    group: str = ""
    z_index: int = 1
    created_at: float = dataclasses.field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BoardCard:
        return cls(
            card_id=str(data["card_id"]),
            title=str(data.get("title", "")),
            url=_safe_url(data["url"], allow_xeno=True),
            x=_safe_float(data.get("x", 40.0), 40.0),
            y=_safe_float(data.get("y", 40.0), 40.0),
            width=_safe_float(data.get("width", 240.0), 240.0, lo=80.0, hi=2400.0),
            height=_safe_float(data.get("height", 136.0), 136.0, lo=60.0, hi=1800.0),
            color=_safe_color(data.get("color"), "#38bdf8"),
            note=str(data.get("note", "")),
            group=str(data.get("group", "")),
            z_index=_safe_int(data.get("z_index", 1), 1),
            created_at=_safe_float(data.get("created_at", time.time()), time.time()),
        )


@dataclasses.dataclass
class BoardEdge:
    edge_id: str
    src_id: str
    dst_id: str
    label: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BoardEdge:
        return cls(
            edge_id=str(data["edge_id"]),
            src_id=str(data["src_id"]),
            dst_id=str(data["dst_id"]),
            label=str(data.get("label", "")),
        )


class SpatialTabBoard:
    """#121 Freeform 2D spatial board for organizing tabs, notes, and links."""

    def __init__(
        self,
        name: str = "Main Board",
        *,
        storage_path: Optional[str] = None,
    ) -> None:
        self.name = str(name or "Main Board").strip()
        self.storage_path = storage_path
        self.pan_x: float = 0.0
        self.pan_y: float = 0.0
        self.zoom: float = 1.0
        self._cards: Dict[str, BoardCard] = {}
        self._edges: Dict[str, BoardEdge] = {}
        self._z_counter: int = 1
        if storage_path and os.path.isfile(storage_path):
            self.load()

    def add_card(
        self,
        title: str,
        url: str,
        *,
        x: float = 40.0,
        y: float = 40.0,
        width: float = 240.0,
        height: float = 136.0,
        color: str = "#38bdf8",
        note: str = "",
        group: str = "",
        card_id: Optional[str] = None,
    ) -> BoardCard:
        clean_url = _safe_url(url, allow_xeno=True)
        cid = str(card_id or uuid.uuid4().hex[:10])
        if cid in self._cards:
            raise ValueError(f"Duplicate card_id: {cid!r}")
        self._z_counter += 1
        card = BoardCard(
            card_id=cid,
            title=str(title or clean_url).strip(),
            url=clean_url,
            x=_safe_float(x, 40.0),
            y=_safe_float(y, 40.0),
            width=_safe_float(width, 240.0, lo=80.0, hi=2400.0),
            height=_safe_float(height, 136.0, lo=60.0, hi=1800.0),
            color=_safe_color(color, "#38bdf8"),
            note=str(note or ""),
            group=str(group or ""),
            z_index=self._z_counter,
        )
        self._cards[cid] = card
        return card

    def get_card(self, card_id: str) -> Optional[BoardCard]:
        return self._cards.get(card_id)

    def list_cards(self, *, group: Optional[str] = None) -> List[BoardCard]:
        cards = sorted(self._cards.values(), key=lambda c: c.z_index)
        if group is not None:
            cards = [c for c in cards if c.group == group]
        return cards

    def move_card(self, card_id: str, x: float, y: float, *, snap_grid: float = 0.0) -> BoardCard:
        card = self._cards[card_id]
        nx = _safe_float(x, card.x)
        ny = _safe_float(y, card.y)
        grid = _safe_float(snap_grid, 0.0, lo=0.0, hi=512.0)
        if grid > 0.0:
            nx = round(nx / grid) * grid
            ny = round(ny / grid) * grid
        card.x = nx
        card.y = ny
        self._z_counter += 1
        card.z_index = self._z_counter
        return card

    def resize_card(self, card_id: str, width: float, height: float) -> BoardCard:
        card = self._cards[card_id]
        card.width = _safe_float(width, card.width, lo=80.0, hi=2400.0)
        card.height = _safe_float(height, card.height, lo=60.0, hi=1800.0)
        return card

    def update_card(
        self,
        card_id: str,
        *,
        title: Optional[str] = None,
        note: Optional[str] = None,
        color: Optional[str] = None,
        group: Optional[str] = None,
    ) -> BoardCard:
        card = self._cards[card_id]
        if title is not None:
            card.title = str(title)
        if note is not None:
            card.note = str(note)
        if color is not None:
            card.color = _safe_color(color, card.color)
        if group is not None:
            card.group = str(group)
        return card

    def remove_card(self, card_id: str) -> bool:
        if card_id not in self._cards:
            return False
        del self._cards[card_id]
        stale = [eid for eid, e in self._edges.items() if e.src_id == card_id or e.dst_id == card_id]
        for eid in stale:
            del self._edges[eid]
        return True

    def connect(self, src_id: str, dst_id: str, label: str = "") -> BoardEdge:
        if src_id not in self._cards or dst_id not in self._cards:
            raise KeyError("Both src_id and dst_id must exist on the board")
        if src_id == dst_id:
            raise ValueError("Self-loop edges are not allowed")
        for edge in self._edges.values():
            if edge.src_id == src_id and edge.dst_id == dst_id:
                edge.label = str(label)
                return edge
        eid = uuid.uuid4().hex[:10]
        edge = BoardEdge(edge_id=eid, src_id=src_id, dst_id=dst_id, label=str(label))
        self._edges[eid] = edge
        return edge

    def disconnect(self, edge_id: str) -> bool:
        return self._edges.pop(edge_id, None) is not None

    def list_edges(self) -> List[BoardEdge]:
        return list(self._edges.values())

    def auto_arrange_grid(
        self,
        *,
        columns: int = 4,
        gap: float = 24.0,
        margin: float = 36.0,
        card_w: float = 240.0,
        card_h: float = 136.0,
    ) -> None:
        cols = max(1, _safe_int(columns, 4, lo=1, hi=16))
        g = _safe_float(gap, 24.0, lo=0.0, hi=200.0)
        m = _safe_float(margin, 36.0, lo=0.0, hi=400.0)
        w = _safe_float(card_w, 240.0, lo=80.0, hi=1200.0)
        h = _safe_float(card_h, 136.0, lo=60.0, hi=900.0)
        for idx, card in enumerate(self.list_cards()):
            r, c = divmod(idx, cols)
            card.x = m + c * (w + g)
            card.y = m + r * (h + g)
            card.width = w
            card.height = h

    def set_viewport(self, pan_x: float, pan_y: float, zoom: float) -> Tuple[float, float, float]:
        self.pan_x = _safe_float(pan_x, self.pan_x, lo=-1e5, hi=1e5)
        self.pan_y = _safe_float(pan_y, self.pan_y, lo=-1e5, hi=1e5)
        self.zoom = _safe_float(zoom, self.zoom, lo=0.1, hi=4.0)
        return (self.pan_x, self.pan_y, self.zoom)

    def hit_test(self, x: float, y: float) -> Optional[BoardCard]:
        px = _safe_float(x, 0.0)
        py = _safe_float(y, 0.0)
        for card in sorted(self._cards.values(), key=lambda c: c.z_index, reverse=True):
            if card.x <= px <= card.x + card.width and card.y <= py <= card.y + card.height:
                return card
        return None

    def export_dict(self) -> Dict[str, Any]:
        return {
            "schema": 1,
            "name": self.name,
            "viewport": {"pan_x": self.pan_x, "pan_y": self.pan_y, "zoom": self.zoom},
            "cards": [c.to_dict() for c in self.list_cards()],
            "edges": [e.to_dict() for e in self._edges.values()],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, storage_path: Optional[str] = None) -> SpatialTabBoard:
        board = cls(str(data.get("name", "Main Board")), storage_path=None)
        board.storage_path = storage_path
        vp = data.get("viewport")
        if isinstance(vp, Mapping):
            board.set_viewport(
                _safe_float(vp.get("pan_x", 0.0)),
                _safe_float(vp.get("pan_y", 0.0)),
                _safe_float(vp.get("zoom", 1.0), 1.0),
            )
        max_z = 1
        for raw_c in data.get("cards") or []:
            if not isinstance(raw_c, Mapping):
                continue
            card = BoardCard.from_dict(raw_c)
            board._cards[card.card_id] = card
            if card.z_index > max_z:
                max_z = card.z_index
        board._z_counter = max_z
        for raw_e in data.get("edges") or []:
            if not isinstance(raw_e, Mapping):
                continue
            edge = BoardEdge.from_dict(raw_e)
            if edge.src_id in board._cards and edge.dst_id in board._cards:
                board._edges[edge.edge_id] = edge
        return board

    def save(self, path: Optional[str] = None) -> str:
        target = path or self.storage_path
        if not target:
            raise ValueError("No storage path configured for SpatialTabBoard")
        _atomic_write_json(target, self.export_dict())
        return target

    def load(self, path: Optional[str] = None) -> None:
        target = path or self.storage_path
        if not target:
            return
        data = _read_json_dict(target)
        if not data:
            return
        loaded = SpatialTabBoard.from_dict(data, storage_path=target)
        self.name = loaded.name
        self.pan_x, self.pan_y, self.zoom = loaded.pan_x, loaded.pan_y, loaded.zoom
        self._cards = loaded._cards
        self._edges = loaded._edges
        self._z_counter = loaded._z_counter

    def to_svg(self, *, width: int = 1280, height: int = 720) -> str:
        w = _safe_int(width, 1280, lo=200, hi=4096)
        h = _safe_int(height, 720, lo=160, hi=3072)
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{_esc(self.name)}">',
            f"<title>{_esc(self.name)}</title>",
            '<rect width="100%" height="100%" fill="#0b1120"/>',
            '<defs><pattern id="xeno-grid" width="32" height="32" patternUnits="userSpaceOnUse">'
            '<path d="M 32 0 L 0 0 0 32" fill="none" stroke="#1e293b" stroke-width="1"/></pattern></defs>',
            '<rect width="100%" height="100%" fill="url(#xeno-grid)"/>',
        ]
        for edge in self._edges.values():
            src = self._cards.get(edge.src_id)
            dst = self._cards.get(edge.dst_id)
            if src is None or dst is None:
                continue
            x1 = (src.x + src.width / 2.0) * self.zoom + self.pan_x
            y1 = (src.y + src.height / 2.0) * self.zoom + self.pan_y
            x2 = (dst.x + dst.width / 2.0) * self.zoom + self.pan_x
            y2 = (dst.y + dst.height / 2.0) * self.zoom + self.pan_y
            mx = (x1 + x2) / 2.0
            my = (y1 + y2) / 2.0
            parts.append(
                f'<path d="M {x1:.1f} {y1:.1f} Q {mx:.1f} {y1:.1f} {x2:.1f} {y2:.1f}" '
                'fill="none" stroke="#475569" stroke-width="2" stroke-linecap="round"/>'
            )
            if edge.label:
                parts.append(
                    f'<text x="{mx:.1f}" y="{my - 6:.1f}" fill="#94a3b8" font-size="11" '
                    f'text-anchor="middle" font-family="system-ui,sans-serif">{_esc(_truncate(edge.label, 28))}</text>'
                )
        for card in self.list_cards():
            cx = card.x * self.zoom + self.pan_x
            cy = card.y * self.zoom + self.pan_y
            cw = card.width * self.zoom
            ch = card.height * self.zoom
            parts.append(
                f'<g><title>{_esc(card.title)} ({_esc(card.url)})</title>'
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cw:.1f}" height="{ch:.1f}" rx="10" '
                f'fill="#111827" stroke="{_safe_color(card.color)}" stroke-width="2"/>'
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cw:.1f}" height="28" rx="10" '
                f'fill="{_safe_color(card.color)}" fill-opacity="0.22"/>'
                f'<text x="{cx + 12:.1f}" y="{cy + 19:.1f}" fill="#f8fafc" font-size="13" '
                f'font-weight="600" font-family="system-ui,sans-serif">{_esc(_truncate(card.title, 30))}</text>'
                f'<text x="{cx + 12:.1f}" y="{cy + 46:.1f}" fill="#94a3b8" font-size="11" '
                f'font-family="monospace">{_esc(_truncate(card.url, 34))}</text>'
            )
            if card.note:
                parts.append(
                    f'<text x="{cx + 12:.1f}" y="{cy + 70:.1f}" fill="#cbd5e1" font-size="11" '
                    f'font-family="system-ui,sans-serif">{_esc(_truncate(card.note, 34))}</text>'
                )
            parts.append("</g>")
        parts.append("</svg>")
        return "\n".join(parts)

    def to_html(self, title: Optional[str] = None) -> str:
        heading = title or self.name
        cards_html: List[str] = []
        for card in self.list_cards():
            note_html = f'<p class="note">{_esc(card.note)}</p>' if card.note else ""
            group_html = f'<span class="badge">{_esc(card.group)}</span>' if card.group else ""
            cards_html.append(
                f'<article class="xeno-card" style="border-top:3px solid {_safe_color(card.color)}">'
                f"<h3>{_esc(card.title)} {group_html}</h3>"
                f'<a href="{_esc(card.url)}" rel="noopener noreferrer">{_esc(_truncate(card.url, 64))}</a>'
                f"{note_html}</article>"
            )
        svg = self.to_svg(width=1120, height=620)
        body = (
            f'<main style="padding:20px;max-width:1200px;margin:0 auto;">'
            f"<h1>{_esc(heading)}</h1>"
            f'<div style="margin:12px 0;overflow:auto;border:1px solid #1e293b;border-radius:12px;">{svg}</div>'
            f'<section style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;">'
            f'{"".join(cards_html)}</section></main>'
        )
        css = (
            ".badge{font-size:11px;padding:2px 6px;border-radius:999px;background:#1e293b;color:#93c5fd;}"
            ".note{margin:6px 0 0 0;font-size:13px;color:#cbd5e1;}"
        )
        return _wrap_csp_html(heading, body, css)


# ---------------------------------------------------------------------------
# #123 build_peek_overlay_js
# ---------------------------------------------------------------------------


def build_peek_overlay_js(
    *,
    max_width_pct: int = 72,
    max_height_pct: int = 78,
    allow_external_hosts: Sequence[str] = (),
    close_on_escape: bool = True,
    border_color: str = "#38bdf8",
    blur_px: int = 6,
) -> str:
    """#123 Build sandboxed link-peek overlay JS using safe DOM APIs only."""
    cfg = {
        "maxWidthPct": _safe_int(max_width_pct, 72, lo=30, hi=95),
        "maxHeightPct": _safe_int(max_height_pct, 78, lo=30, hi=95),
        "allowHosts": [str(h).strip().lower().lstrip(".") for h in allow_external_hosts if str(h).strip()],
        "closeOnEscape": bool(close_on_escape),
        "borderColor": _safe_color(border_color, "#38bdf8"),
        "blurPx": _safe_int(blur_px, 6, lo=0, hi=24),
    }
    return (
        "(() => {\n"
        f"  const CFG = {_js_json(cfg)};\n"
        "  if (window.__xenoPeekInstalled) return;\n"
        "  window.__xenoPeekInstalled = true;\n"
        "  let backdrop = null;\n"
        "  function isAllowedUrl(raw) {\n"
        "    try {\n"
        "      const u = new URL(String(raw || ''), location.href);\n"
        "      if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;\n"
        "      if (CFG.allowHosts.length > 0) {\n"
        "        const h = u.hostname.toLowerCase();\n"
        "        const ok = h === location.hostname.toLowerCase() || CFG.allowHosts.some(a => h === a || h.endsWith('.' + a));\n"
        "        if (!ok) return null;\n"
        "      }\n"
        "      return u.toString();\n"
        "    } catch (_) { return null; }\n"
        "  }\n"
        "  function closePeek() {\n"
        "    if (backdrop && backdrop.parentNode) backdrop.parentNode.removeChild(backdrop);\n"
        "    backdrop = null;\n"
        "  }\n"
        "  function openPeek(rawUrl) {\n"
        "    const safeUrl = isAllowedUrl(rawUrl);\n"
        "    if (!safeUrl) return false;\n"
        "    closePeek();\n"
        "    backdrop = document.createElement('div');\n"
        "    backdrop.setAttribute('data-xeno-peek', '1');\n"
        "    backdrop.setAttribute('role', 'dialog');\n"
        "    backdrop.setAttribute('aria-modal', 'true');\n"
        "    backdrop.style.cssText = 'position:fixed;inset:0;z-index:2147483640;display:flex;align-items:center;justify-content:center;background:rgba(2,6,23,0.68);backdrop-filter:blur(' + CFG.blurPx + 'px);';\n"
        "    const card = document.createElement('div');\n"
        "    card.style.cssText = 'width:' + CFG.maxWidthPct + 'vw;height:' + CFG.maxHeightPct + 'vh;display:flex;flex-direction:column;background:#0f172a;border:2px solid ' + CFG.borderColor + ';border-radius:14px;overflow:hidden;box-shadow:0 24px 64px rgba(0,0,0,0.6);';\n"
        "    const bar = document.createElement('div');\n"
        "    bar.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:8px 12px;background:#111827;color:#e2e8f0;font:12px/1.4 system-ui,sans-serif;';\n"
        "    const label = document.createElement('span');\n"
        "    label.textContent = safeUrl;\n"
        "    label.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:75%;';\n"
        "    const closeBtn = document.createElement('button');\n"
        "    closeBtn.type = 'button';\n"
        "    closeBtn.textContent = 'Close';\n"
        "    closeBtn.style.cssText = 'background:#1e293b;color:#f8fafc;border:1px solid #334155;border-radius:6px;padding:4px 10px;cursor:pointer;';\n"
        "    closeBtn.addEventListener('click', closePeek);\n"
        "    const frame = document.createElement('iframe');\n"
        "    frame.setAttribute('sandbox', 'allow-same-origin allow-forms');\n"
        "    frame.setAttribute('referrerpolicy', 'no-referrer');\n"
        "    frame.setAttribute('src', safeUrl);\n"
        "    frame.style.cssText = 'flex:1;width:100%;border:0;background:#fff;';\n"
        "    bar.appendChild(label);\n"
        "    bar.appendChild(closeBtn);\n"
        "    card.appendChild(bar);\n"
        "    card.appendChild(frame);\n"
        "    backdrop.appendChild(card);\n"
        "    backdrop.addEventListener('click', (ev) => { if (ev.target === backdrop) closePeek(); });\n"
        "    document.documentElement.appendChild(backdrop);\n"
        "    return true;\n"
        "  }\n"
        "  if (CFG.closeOnEscape) {\n"
        "    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && backdrop) closePeek(); });\n"
        "  }\n"
        "  document.addEventListener('click', (ev) => {\n"
        "    if (!ev.altKey) return;\n"
        "    const anchor = ev.target && ev.target.closest ? ev.target.closest('a[href]') : null;\n"
        "    if (!anchor) return;\n"
        "    if (openPeek(anchor.getAttribute('href'))) ev.preventDefault();\n"
        "  });\n"
        "  window.__xenoPeek = { open: openPeek, close: closePeek };\n"
        "})();"
    )


# ---------------------------------------------------------------------------
# #128 CollaborativeEasel (CRDT-lite LWW op log)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class EaselOp:
    op_id: str
    author: str
    clock: int
    item_id: str
    kind: str
    payload: Dict[str, Any]
    ts: float
    tombstone: bool = False

    def order_key(self) -> Tuple[int, str, str]:
        return (self.clock, self.author, self.op_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "op_id": self.op_id,
            "author": self.author,
            "clock": self.clock,
            "item_id": self.item_id,
            "kind": self.kind,
            "payload": dict(self.payload),
            "ts": self.ts,
            "tombstone": self.tombstone,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> EaselOp:
        payload_raw = data.get("payload")
        payload = dict(payload_raw) if isinstance(payload_raw, Mapping) else {}
        return cls(
            op_id=str(data["op_id"]),
            author=str(data["author"]),
            clock=_safe_int(data.get("clock", 0), 0, lo=0),
            item_id=str(data["item_id"]),
            kind=str(data.get("kind", "sticky")),
            payload=payload,
            ts=_safe_float(data.get("ts", 0.0), 0.0),
            tombstone=bool(data.get("tombstone", False)),
        )


class CollaborativeEasel:
    """#128 CRDT-lite Last-Write-Wins collaborative easel with deterministic merge."""

    def __init__(self, easel_id: str = "easel-main", *, author: str = "local") -> None:
        self.easel_id = str(easel_id or "easel-main")
        self.author = str(author or "local")
        self._clock: int = 0
        self._ops: Dict[str, EaselOp] = {}
        self._winners: Dict[str, EaselOp] = {}

    def _next_op(
        self,
        item_id: str,
        kind: str,
        payload: Dict[str, Any],
        *,
        tombstone: bool = False,
    ) -> EaselOp:
        self._clock += 1
        op = EaselOp(
            op_id=f"{self.author}-{self._clock}-{uuid.uuid4().hex[:6]}",
            author=self.author,
            clock=self._clock,
            item_id=item_id,
            kind=kind,
            payload=payload,
            ts=time.time(),
            tombstone=tombstone,
        )
        self._apply(op)
        return op

    def _apply(self, op: EaselOp) -> bool:
        if op.op_id in self._ops:
            return False
        self._ops[op.op_id] = op
        if op.clock > self._clock:
            self._clock = op.clock
        current = self._winners.get(op.item_id)
        if current is None or op.order_key() > current.order_key():
            self._winners[op.item_id] = op
        return True

    def add_sticky(
        self,
        text: str,
        x: float,
        y: float,
        *,
        color: str = "#fef08a",
        width: float = 180.0,
        height: float = 120.0,
        item_id: Optional[str] = None,
    ) -> str:
        iid = str(item_id or uuid.uuid4().hex[:10])
        self._next_op(
            iid,
            "sticky",
            {
                "text": str(text),
                "x": _safe_float(x, 0.0),
                "y": _safe_float(y, 0.0),
                "width": _safe_float(width, 180.0, lo=40.0, hi=1200.0),
                "height": _safe_float(height, 120.0, lo=40.0, hi=900.0),
                "color": _safe_color(color, "#fef08a"),
            },
        )
        return iid

    def add_rect(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        label: str = "",
        color: str = "#38bdf8",
        item_id: Optional[str] = None,
    ) -> str:
        iid = str(item_id or uuid.uuid4().hex[:10])
        self._next_op(
            iid,
            "rect",
            {
                "label": str(label),
                "x": _safe_float(x, 0.0),
                "y": _safe_float(y, 0.0),
                "width": _safe_float(width, 120.0, lo=4.0, hi=2400.0),
                "height": _safe_float(height, 80.0, lo=4.0, hi=1800.0),
                "color": _safe_color(color, "#38bdf8"),
            },
        )
        return iid

    def add_text(
        self,
        text: str,
        x: float,
        y: float,
        *,
        color: str = "#e2e8f0",
        size: int = 16,
        item_id: Optional[str] = None,
    ) -> str:
        iid = str(item_id or uuid.uuid4().hex[:10])
        self._next_op(
            iid,
            "text",
            {
                "text": str(text),
                "x": _safe_float(x, 0.0),
                "y": _safe_float(y, 0.0),
                "color": _safe_color(color, "#e2e8f0"),
                "size": _safe_int(size, 16, lo=8, hi=96),
            },
        )
        return iid

    def add_stroke(
        self,
        points: Sequence[Tuple[float, float]],
        *,
        color: str = "#f43f5e",
        width: float = 2.5,
        item_id: Optional[str] = None,
    ) -> str:
        iid = str(item_id or uuid.uuid4().hex[:10])
        clean_pts = [[_safe_float(px), _safe_float(py)] for px, py in points]
        self._next_op(
            iid,
            "stroke",
            {
                "points": clean_pts,
                "color": _safe_color(color, "#f43f5e"),
                "width": _safe_float(width, 2.5, lo=0.5, hi=40.0),
            },
        )
        return iid

    def move_item(self, item_id: str, x: float, y: float) -> bool:
        cur = self._winners.get(item_id)
        if cur is None or cur.tombstone:
            return False
        payload = dict(cur.payload)
        payload["x"] = _safe_float(x, 0.0)
        payload["y"] = _safe_float(y, 0.0)
        self._next_op(item_id, cur.kind, payload)
        return True

    def delete_item(self, item_id: str) -> bool:
        cur = self._winners.get(item_id)
        if cur is None or cur.tombstone:
            return False
        self._next_op(item_id, cur.kind, {}, tombstone=True)
        return True

    def get_active_items(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for iid, op in sorted(self._winners.items(), key=lambda kv: kv[1].order_key()):
            if not op.tombstone:
                out[iid] = {"item_id": iid, "kind": op.kind, "author": op.author, "clock": op.clock, **op.payload}
        return out

    def export_ops(self) -> List[Dict[str, Any]]:
        return [op.to_dict() for op in sorted(self._ops.values(), key=lambda o: o.order_key())]

    def merge_ops(self, remote_ops: Iterable[Union[EaselOp, Mapping[str, Any]]]) -> int:
        applied = 0
        for raw in remote_ops:
            op = raw if isinstance(raw, EaselOp) else EaselOp.from_dict(raw)
            if self._apply(op):
                applied += 1
        return applied

    def export_snapshot(self) -> Dict[str, Any]:
        return {
            "easel_id": self.easel_id,
            "author": self.author,
            "clock": self._clock,
            "ops": self.export_ops(),
            "items": self.get_active_items(),
        }

    def to_svg(self, *, width: int = 1024, height: int = 640) -> str:
        w = _safe_int(width, 1024, lo=200, hi=4096)
        h = _safe_int(height, 640, lo=160, hi=3072)
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{_esc(self.easel_id)}">',
            f"<title>{_esc(self.easel_id)}</title>",
            '<rect width="100%" height="100%" fill="#0f172a"/>',
        ]
        for item in self.get_active_items().values():
            kind = item["kind"]
            if kind == "sticky":
                x, y = _safe_float(item.get("x")), _safe_float(item.get("y"))
                iw = _safe_float(item.get("width", 180.0), 180.0, lo=40.0)
                ih = _safe_float(item.get("height", 120.0), 120.0, lo=40.0)
                col = _safe_color(item.get("color"), "#fef08a")
                parts.append(
                    f'<g><rect x="{x:.1f}" y="{y:.1f}" width="{iw:.1f}" height="{ih:.1f}" rx="8" fill="{col}" fill-opacity="0.92"/>'
                    f'<text x="{x + 10:.1f}" y="{y + 24:.1f}" fill="#0f172a" font-size="13" font-family="system-ui,sans-serif">'
                    f'{_esc(_truncate(item.get("text", ""), 32))}</text></g>'
                )
            elif kind == "rect":
                x, y = _safe_float(item.get("x")), _safe_float(item.get("y"))
                iw = _safe_float(item.get("width", 120.0), 120.0, lo=4.0)
                ih = _safe_float(item.get("height", 80.0), 80.0, lo=4.0)
                col = _safe_color(item.get("color"), "#38bdf8")
                lbl = _esc(_truncate(item.get("label", ""), 28))
                parts.append(
                    f'<g><rect x="{x:.1f}" y="{y:.1f}" width="{iw:.1f}" height="{ih:.1f}" rx="6" '
                    f'fill="{col}" fill-opacity="0.18" stroke="{col}" stroke-width="2"/>'
                    f'<text x="{x + 8:.1f}" y="{y + 22:.1f}" fill="#e2e8f0" font-size="12" font-family="system-ui,sans-serif">{lbl}</text></g>'
                )
            elif kind == "text":
                x, y = _safe_float(item.get("x")), _safe_float(item.get("y"))
                col = _safe_color(item.get("color"), "#e2e8f0")
                sz = _safe_int(item.get("size", 16), 16, lo=8, hi=96)
                parts.append(
                    f'<text x="{x:.1f}" y="{y:.1f}" fill="{col}" font-size="{sz}" font-family="system-ui,sans-serif">'
                    f'{_esc(item.get("text", ""))}</text>'
                )
            elif kind == "stroke":
                pts = item.get("points") or []
                coord_str = " ".join(
                    f"{_safe_float(p[0]):.1f},{_safe_float(p[1]):.1f}"
                    for p in pts
                    if isinstance(p, (list, tuple)) and len(p) >= 2
                )
                if coord_str:
                    col = _safe_color(item.get("color"), "#f43f5e")
                    sw = _safe_float(item.get("width", 2.5), 2.5, lo=0.5, hi=40.0)
                    parts.append(
                        f'<polyline points="{coord_str}" fill="none" stroke="{col}" stroke-width="{sw:.1f}" '
                        'stroke-linecap="round" stroke-linejoin="round"/>'
                    )
        parts.append("</svg>")
        return "\n".join(parts)

    def to_html(self, title: Optional[str] = None) -> str:
        heading = title or f"Easel: {self.easel_id}"
        body = (
            '<main style="padding:20px;max-width:1100px;margin:0 auto;">'
            f"<h1>{_esc(heading)}</h1>"
            f'<p style="color:#94a3b8;font-size:13px;">Items: {len(self.get_active_items())} | Ops: {len(self._ops)} | Clock: {self._clock}</p>'
            f'<div style="border:1px solid #1e293b;border-radius:12px;overflow:auto;">{self.to_svg()}</div>'
            "</main>"
        )
        return _wrap_csp_html(heading, body)


# ---------------------------------------------------------------------------
# #140 EphemeralBubbleSpec
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class EphemeralBubbleSpec:
    """#140 Little Arc-style ephemeral quick-preview bubble specification."""

    url: str
    width: int = 440
    height: int = 580
    x: Optional[int] = None
    y: Optional[int] = None
    ttl_seconds: float = 300.0
    origin_app: str = "external"
    profile: str = "ephemeral"
    always_on_top: bool = True
    auto_promote_on_navigate: bool = True
    strip_tracking_params: bool = True
    created_at: float = dataclasses.field(default_factory=time.time)

    def __post_init__(self) -> None:
        self.url = _safe_url(self.url)
        self.width = _safe_int(self.width, 440, lo=260, hi=1920)
        self.height = _safe_int(self.height, 580, lo=240, hi=1440)
        self.ttl_seconds = _safe_float(self.ttl_seconds, 300.0, lo=5.0, hi=86400.0)
        self.created_at = _safe_float(self.created_at, time.time())
        self.origin_app = str(self.origin_app or "external").strip()
        self.profile = str(self.profile or "ephemeral").strip()

    @property
    def expires_at(self) -> float:
        return self.created_at + self.ttl_seconds

    def cleaned_url(self) -> str:
        return _strip_tracking_params(self.url) if self.strip_tracking_params else self.url

    def is_expired(self, now: Optional[float] = None) -> bool:
        t = time.time() if now is None else _safe_float(now)
        return t >= self.expires_at

    def remaining_seconds(self, now: Optional[float] = None) -> float:
        t = time.time() if now is None else _safe_float(now)
        return max(0.0, self.expires_at - t)

    def promote_to_tab(self) -> Dict[str, Any]:
        return {
            "url": self.cleaned_url(),
            "profile": "default",
            "promoted_from": "ephemeral_bubble",
            "origin_app": self.origin_app,
            "promoted_at": time.time(),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "cleaned_url": self.cleaned_url(),
            "width": self.width,
            "height": self.height,
            "x": self.x,
            "y": self.y,
            "ttl_seconds": self.ttl_seconds,
            "origin_app": self.origin_app,
            "profile": self.profile,
            "always_on_top": self.always_on_top,
            "auto_promote_on_navigate": self.auto_promote_on_navigate,
            "strip_tracking_params": self.strip_tracking_params,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> EphemeralBubbleSpec:
        return cls(
            url=str(data["url"]),
            width=_safe_int(data.get("width", 440), 440),
            height=_safe_int(data.get("height", 580), 580),
            x=_safe_int(data["x"]) if data.get("x") is not None else None,
            y=_safe_int(data["y"]) if data.get("y") is not None else None,
            ttl_seconds=_safe_float(data.get("ttl_seconds", 300.0), 300.0),
            origin_app=str(data.get("origin_app", "external")),
            profile=str(data.get("profile", "ephemeral")),
            always_on_top=bool(data.get("always_on_top", True)),
            auto_promote_on_navigate=bool(data.get("auto_promote_on_navigate", True)),
            strip_tracking_params=bool(data.get("strip_tracking_params", True)),
            created_at=_safe_float(data.get("created_at", time.time()), time.time()),
        )


# ---------------------------------------------------------------------------
# #148 ArxivPaperToolkit
# ---------------------------------------------------------------------------

_ARXIV_MODERN_RE = re.compile(r"(?<![A-Za-z0-9])(?:arXiv:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?)(?![A-Za-z0-9])", re.IGNORECASE)
_ARXIV_LEGACY_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:arXiv:\s*)?([a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_ARXIV_URL_PATH_RE = re.compile(
    r"^/(?:abs|pdf|html|src|e-print|format)/([a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?|\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?/?$",
    re.IGNORECASE,
)


@dataclasses.dataclass
class ArxivPaper:
    arxiv_id: str
    title: str = ""
    authors: Tuple[str, ...] = ()
    year: Optional[int] = None
    categories: Tuple[str, ...] = ()
    abstract: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "arxiv_id": self.arxiv_id,
            "title": self.title,
            "authors": list(self.authors),
            "year": self.year,
            "categories": list(self.categories),
            "abstract": self.abstract,
        }


class ArxivPaperToolkit:
    """#148 ArXiv ID parser, links builder, and citation graph analyzer."""

    def __init__(self) -> None:
        self._papers: Dict[str, ArxivPaper] = {}
        self._outgoing: Dict[str, Set[str]] = collections.defaultdict(set)
        self._incoming: Dict[str, Set[str]] = collections.defaultdict(set)

    @staticmethod
    def _strip_version(arxiv_id: str) -> str:
        return re.sub(r"v\d+$", "", arxiv_id)

    @classmethod
    def parse_arxiv_id(cls, text_or_url: str) -> Optional[str]:
        raw = str(text_or_url or "").strip()
        if not raw:
            return None
        if "://" in raw:
            try:
                parsed = urllib.parse.urlparse(raw)
            except ValueError:
                return None
            host = (parsed.hostname or "").lower().rstrip(".")
            if host == "arxiv.org" or host.endswith(".arxiv.org"):
                m = _ARXIV_URL_PATH_RE.match(parsed.path or "")
                if m:
                    return m.group(1)
        m_mod = _ARXIV_MODERN_RE.search(raw)
        if m_mod:
            return m_mod.group(1)
        m_leg = _ARXIV_LEGACY_RE.search(raw)
        if m_leg:
            return m_leg.group(1)
        return None

    @classmethod
    def extract_arxiv_ids(cls, text: str) -> List[str]:
        raw = str(text or "")
        found: List[Tuple[int, str]] = []
        for m in _ARXIV_MODERN_RE.finditer(raw):
            found.append((m.start(), m.group(1)))
        for m in _ARXIV_LEGACY_RE.finditer(raw):
            found.append((m.start(), m.group(1)))
        found.sort(key=lambda pair: pair[0])
        seen: Set[str] = set()
        result: List[str] = []
        for _, aid in found:
            if aid not in seen:
                seen.add(aid)
                result.append(aid)
        return result

    @classmethod
    def build_links(cls, text_or_id: str) -> Dict[str, str]:
        aid = cls.parse_arxiv_id(text_or_id)
        if not aid:
            raise ValueError(f"Invalid ArXiv identifier: {text_or_id!r}")
        return {
            "id": aid,
            "abs": f"https://arxiv.org/abs/{aid}",
            "pdf": f"https://arxiv.org/pdf/{aid}.pdf",
            "html": f"https://arxiv.org/html/{aid}",
            "source": f"https://arxiv.org/e-print/{aid}",
        }

    def add_paper(
        self,
        arxiv_id: str,
        *,
        title: str = "",
        authors: Sequence[str] = (),
        year: Optional[int] = None,
        categories: Sequence[str] = (),
        abstract: str = "",
    ) -> ArxivPaper:
        parsed = self.parse_arxiv_id(arxiv_id)
        if not parsed:
            raise ValueError(f"Invalid ArXiv ID: {arxiv_id!r}")
        base_id = self._strip_version(parsed)
        inferred_year = year
        if inferred_year is None and re.match(r"^\d{4}\.", base_id):
            inferred_year = 2000 + int(base_id[:2])
        paper = ArxivPaper(
            arxiv_id=base_id,
            title=str(title or base_id),
            authors=tuple(str(a) for a in authors),
            year=inferred_year,
            categories=tuple(str(c) for c in categories),
            abstract=str(abstract or ""),
        )
        self._papers[base_id] = paper
        self._outgoing.setdefault(base_id, set())
        self._incoming.setdefault(base_id, set())
        return paper

    def get_paper(self, arxiv_id: str) -> Optional[ArxivPaper]:
        parsed = self.parse_arxiv_id(arxiv_id)
        if not parsed:
            return None
        return self._papers.get(self._strip_version(parsed))

    def list_papers(self) -> List[ArxivPaper]:
        return [self._papers[k] for k in sorted(self._papers)]

    def add_citation(self, src_id: str, dst_id: str) -> Tuple[str, str]:
        p_src = self.parse_arxiv_id(src_id)
        p_dst = self.parse_arxiv_id(dst_id)
        if not p_src or not p_dst:
            raise ValueError("Invalid source or destination ArXiv ID")
        s = self._strip_version(p_src)
        d = self._strip_version(p_dst)
        if s == d:
            raise ValueError("Paper cannot cite itself")
        if s not in self._papers:
            self.add_paper(s)
        if d not in self._papers:
            self.add_paper(d)
        self._outgoing[s].add(d)
        self._incoming[d].add(s)
        return (s, d)

    def citations_of(self, arxiv_id: str) -> List[str]:
        parsed = self.parse_arxiv_id(arxiv_id)
        if not parsed:
            return []
        return sorted(self._outgoing.get(self._strip_version(parsed), set()))

    def cited_by(self, arxiv_id: str) -> List[str]:
        parsed = self.parse_arxiv_id(arxiv_id)
        if not parsed:
            return []
        return sorted(self._incoming.get(self._strip_version(parsed), set()))

    def citation_counts(self) -> Dict[str, Dict[str, int]]:
        return {
            aid: {"in": len(self._incoming.get(aid, set())), "out": len(self._outgoing.get(aid, set()))}
            for aid in sorted(self._papers)
        }

    def top_cited(self, limit: int = 10) -> List[Tuple[str, int]]:
        ranked = sorted(
            ((aid, len(self._incoming.get(aid, set()))) for aid in self._papers),
            key=lambda kv: (-kv[1], kv[0]),
        )
        return ranked[: max(0, int(limit))]

    def find_citation_path(self, src_id: str, dst_id: str) -> Optional[List[str]]:
        p_src = self.parse_arxiv_id(src_id)
        p_dst = self.parse_arxiv_id(dst_id)
        if not p_src or not p_dst:
            return None
        s, d = self._strip_version(p_src), self._strip_version(p_dst)
        if s not in self._papers or d not in self._papers:
            return None
        if s == d:
            return [s]
        queue: collections.deque[List[str]] = collections.deque([[s]])
        visited: Set[str] = {s}
        while queue:
            path = queue.popleft()
            tail = path[-1]
            for nxt in sorted(self._outgoing.get(tail, set())):
                if nxt == d:
                    return path + [nxt]
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(path + [nxt])
        return None

    def pagerank(self, *, damping: float = 0.85, iterations: int = 30) -> Dict[str, float]:
        nodes = sorted(self._papers)
        n = len(nodes)
        if n == 0:
            return {}
        d = _safe_float(damping, 0.85, lo=0.05, hi=0.99)
        iters = _safe_int(iterations, 30, lo=1, hi=200)
        rank = {u: 1.0 / n for u in nodes}
        for _ in range(iters):
            sink_mass = sum(rank[u] for u in nodes if not self._outgoing.get(u))
            new_rank: Dict[str, float] = {}
            base = (1.0 - d) / n + d * sink_mass / n
            for u in nodes:
                inbound = sum(
                    rank[v] / len(self._outgoing[v])
                    for v in self._incoming.get(u, set())
                    if self._outgoing.get(v)
                )
                new_rank[u] = base + d * inbound
            rank = new_rank
        return {k: round(v, 6) for k, v in rank.items()}

    def export_bibtex(self, arxiv_id: str) -> str:
        paper = self.get_paper(arxiv_id)
        if paper is None:
            raise KeyError(f"Unknown paper: {arxiv_id!r}")
        key = "arxiv_" + re.sub(r"[^a-zA-Z0-9]+", "_", paper.arxiv_id)
        authors = " and ".join(paper.authors) if paper.authors else "Unknown"
        year = str(paper.year or "")
        primary_class = paper.categories[0] if paper.categories else ""
        lines = [
            f"@misc{{{key},",
            f"  title = {{{paper.title}}},",
            f"  author = {{{authors}}},",
            f"  year = {{{year}}},",
            f"  eprint = {{{paper.arxiv_id}}},",
            "  archivePrefix = {arXiv},",
        ]
        if primary_class:
            lines.append(f"  primaryClass = {{{primary_class}}},")
        lines.append(f"  url = {{https://arxiv.org/abs/{paper.arxiv_id}}}")
        lines.append("}")
        return "\n".join(lines)

    def to_dot(self) -> str:
        lines = ["digraph ArxivCitations {", '  rankdir=LR;', '  node [shape=box, style=rounded];']
        for aid in sorted(self._papers):
            p = self._papers[aid]
            lbl = f"{aid}\\n{_truncate(p.title, 32)}".replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'  "{aid}" [label="{lbl}"];')
        for src in sorted(self._outgoing):
            for dst in sorted(self._outgoing[src]):
                lines.append(f'  "{src}" -> "{dst}";')
        lines.append("}")
        return "\n".join(lines)

    def to_svg(self, *, width: int = 960, height: int = 520) -> str:
        w = _safe_int(width, 960, lo=240, hi=4096)
        h = _safe_int(height, 520, lo=180, hi=3072)
        nodes = sorted(self._papers)
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="ArXiv Citation Graph">',
            "<title>ArXiv Citation Graph</title>",
            '<rect width="100%" height="100%" fill="#0b1120"/>',
            '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
            '<path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b"/></marker></defs>',
        ]
        if nodes:
            pos: Dict[str, Tuple[float, float]] = {}
            cx, cy = w / 2.0, h / 2.0
            rx, ry = max(80.0, w * 0.36), max(60.0, h * 0.34)
            for idx, aid in enumerate(nodes):
                angle = (2.0 * math.pi * idx) / len(nodes) - math.pi / 2.0
                pos[aid] = (cx + rx * math.cos(angle), cy + ry * math.sin(angle))
            for src in sorted(self._outgoing):
                sx, sy = pos[src]
                for dst in sorted(self._outgoing[src]):
                    dx, dy = pos[dst]
                    parts.append(
                        f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{dx:.1f}" y2="{dy:.1f}" '
                        'stroke="#475569" stroke-width="1.6" marker-end="url(#arr)"/>'
                    )
            for aid in nodes:
                px, py = pos[aid]
                p = self._papers[aid]
                in_deg = len(self._incoming.get(aid, set()))
                parts.append(
                    f'<g><title>{_esc(aid)}: {_esc(p.title)} ({in_deg} cited)</title>'
                    f'<rect x="{px - 68:.1f}" y="{py - 22:.1f}" width="136" height="44" rx="8" '
                    'fill="#111827" stroke="#38bdf8" stroke-width="1.8"/>'
                    f'<text x="{px:.1f}" y="{py - 4:.1f}" fill="#38bdf8" font-size="11" text-anchor="middle" font-family="monospace">{_esc(aid)}</text>'
                    f'<text x="{px:.1f}" y="{py + 12:.1f}" fill="#cbd5e1" font-size="10" text-anchor="middle" font-family="system-ui,sans-serif">{_esc(_truncate(p.title, 20))}</text>'
                    "</g>"
                )
        parts.append("</svg>")
        return "\n".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "papers": [p.to_dict() for p in self.list_papers()],
            "edges": [[s, d] for s in sorted(self._outgoing) for d in sorted(self._outgoing[s])],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ArxivPaperToolkit:
        kit = cls()
        for raw_p in data.get("papers") or []:
            if isinstance(raw_p, Mapping) and raw_p.get("arxiv_id"):
                kit.add_paper(
                    str(raw_p["arxiv_id"]),
                    title=str(raw_p.get("title", "")),
                    authors=list(raw_p.get("authors") or ()),
                    year=_safe_int(raw_p["year"]) if raw_p.get("year") is not None else None,
                    categories=list(raw_p.get("categories") or ()),
                    abstract=str(raw_p.get("abstract", "")),
                )
        for edge in data.get("edges") or []:
            if isinstance(edge, (list, tuple)) and len(edge) == 2 and edge[0] != edge[1]:
                kit.add_citation(str(edge[0]), str(edge[1]))
        return kit


# ---------------------------------------------------------------------------
# #164 MouseGestureRecognizer
# ---------------------------------------------------------------------------

_DEFAULT_MOUSE_GESTURES: Dict[str, str] = {
    "L": "back",
    "R": "forward",
    "D": "new_tab",
    "DR": "close_tab",
    "DU": "reload",
    "U": "scroll_top",
    "UD": "reload_hard",
    "LR": "reopen_tab",
    "RU": "next_tab",
    "LU": "prev_tab",
}


class MouseGestureRecognizer:
    """#164 Cardinal mouse gesture recognizer mapping pointer trails to actions."""

    def __init__(
        self,
        *,
        min_segment_px: float = 24.0,
        max_moves: int = 6,
        bindings: Optional[Mapping[str, str]] = None,
    ) -> None:
        self.min_segment_px = _safe_float(min_segment_px, 24.0, lo=4.0, hi=500.0)
        self.max_moves = _safe_int(max_moves, 6, lo=1, hi=16)
        self._bindings: Dict[str, str] = dict(_DEFAULT_MOUSE_GESTURES)
        if bindings:
            for k, v in bindings.items():
                self.bind(str(k), str(v))

    def recognize(self, points: Sequence[Tuple[float, float]]) -> str:
        if len(points) < 2:
            return ""
        dirs: List[str] = []
        ax, ay = _safe_float(points[0][0]), _safe_float(points[0][1])
        for raw_pt in points[1:]:
            if len(raw_pt) < 2:
                continue
            px, py = _safe_float(raw_pt[0]), _safe_float(raw_pt[1])
            dx = px - ax
            dy = py - ay
            dist = math.hypot(dx, dy)
            if dist < self.min_segment_px:
                continue
            if abs(dx) >= abs(dy):
                direction = "R" if dx > 0 else "L"
            else:
                direction = "D" if dy > 0 else "U"
            if not dirs or dirs[-1] != direction:
                dirs.append(direction)
                if len(dirs) >= self.max_moves:
                    break
            ax, ay = px, py
        return "".join(dirs)

    def resolve(self, points: Sequence[Tuple[float, float]]) -> Optional[str]:
        seq = self.recognize(points)
        return self._bindings.get(seq) if seq else None

    def bind(self, gesture: str, action: str) -> None:
        norm = str(gesture or "").strip().upper()
        if not norm or any(ch not in "UDLR" for ch in norm):
            raise ValueError(f"Invalid gesture sequence: {gesture!r}")
        self._bindings[norm] = str(action).strip()

    def unbind(self, gesture: str) -> bool:
        return self._bindings.pop(str(gesture or "").strip().upper(), None) is not None

    def list_bindings(self) -> Dict[str, str]:
        return dict(sorted(self._bindings.items()))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "min_segment_px": self.min_segment_px,
            "max_moves": self.max_moves,
            "bindings": self.list_bindings(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MouseGestureRecognizer:
        return cls(
            min_segment_px=_safe_float(data.get("min_segment_px", 24.0), 24.0),
            max_moves=_safe_int(data.get("max_moves", 6), 6),
            bindings=dict(data.get("bindings") or {}),
        )


# ---------------------------------------------------------------------------
# #165 RockerGestureStateMachine
# ---------------------------------------------------------------------------


class RockerGestureStateMachine:
    """#165 Rocker gesture (LMB+RMB / RMB+LMB) and right-click wheel state machine."""

    def __init__(
        self,
        *,
        left_then_right: str = "forward",
        right_then_left: str = "back",
        right_wheel_up: str = "prev_tab",
        right_wheel_down: str = "next_tab",
    ) -> None:
        self.left_then_right = str(left_then_right)
        self.right_then_left = str(right_then_left)
        self.right_wheel_up = str(right_wheel_up)
        self.right_wheel_down = str(right_wheel_down)
        self._left_down = False
        self._right_down = False
        self._rocker_fired = False
        self._suppress_ctx = False

    @property
    def state(self) -> Dict[str, bool]:
        return {
            "left_down": self._left_down,
            "right_down": self._right_down,
            "rocker_fired": self._rocker_fired,
            "suppress_context_menu": self._suppress_ctx,
        }

    def press(self, button: str) -> Optional[str]:
        btn = str(button or "").strip().lower()
        if btn == "left":
            self._left_down = True
            if self._right_down:
                self._rocker_fired = True
                self._suppress_ctx = True
                return self.right_then_left
            return None
        if btn == "right":
            self._right_down = True
            if self._left_down:
                self._rocker_fired = True
                self._suppress_ctx = True
                return self.left_then_right
            return None
        raise ValueError(f"Unsupported button: {button!r}")

    def release(self, button: str) -> Dict[str, Any]:
        btn = str(button or "").strip().lower()
        suppress = False
        if btn == "left":
            self._left_down = False
        elif btn == "right":
            self._right_down = False
            suppress = self._suppress_ctx
            self._suppress_ctx = False
        else:
            raise ValueError(f"Unsupported button: {button!r}")
        if not self._left_down and not self._right_down:
            self._rocker_fired = False
        return {"button": btn, "suppress_context_menu": suppress, "rocker_active": self._rocker_fired}

    def wheel(self, delta_y: float) -> Optional[str]:
        if not self._right_down or self._left_down:
            return None
        dy = _safe_float(delta_y, 0.0)
        if dy == 0.0:
            return None
        self._suppress_ctx = True
        self._rocker_fired = True
        return self.right_wheel_up if dy > 0 else self.right_wheel_down

    def reset(self) -> None:
        self._left_down = False
        self._right_down = False
        self._rocker_fired = False
        self._suppress_ctx = False


# ---------------------------------------------------------------------------
# #167 synthesize_soundscape_wav
# ---------------------------------------------------------------------------


def _normalize_soundscape_name(preset: str) -> str:
    p = str(preset or "").strip().lower().replace("_", "-")
    aliases = {"brown": "brown-noise", "lofi": "lo-fi", "rainstorm": "rain", "coffee": "cafe"}
    p = aliases.get(p, p)
    if p not in SOUNDSCAPE_PRESETS:
        raise ValueError(f"Unknown soundscape preset {preset!r}; expected one of {SOUNDSCAPE_PRESETS}")
    return p


def synthesize_soundscape_wav(
    preset: str = "rain",
    duration_s: float = 2.0,
    *,
    sample_rate: int = 22050,
    volume: float = 0.5,
    seed: int = 42,
    stereo: bool = False,
) -> bytes:
    """#167 Synthesize ambient soundscape PCM16 WAV bytes (rain, brown-noise, cafe, lo-fi)."""
    kind = _normalize_soundscape_name(preset)
    dur = _safe_float(duration_s, 2.0, lo=0.05, hi=60.0)
    sr = _safe_int(sample_rate, 22050, lo=8000, hi=48000)
    vol = _safe_float(volume, 0.5, lo=0.0, hi=1.0)
    n_frames = max(1, int(round(dur * sr)))
    rng = random.Random(int(seed))
    fade_len = min(int(sr * 0.025), n_frames // 4)
    two_pi_over_sr = (2.0 * math.pi) / sr

    samples_l: List[float] = []
    if kind == "rain":
        lp1 = 0.0
        drop_env = 0.0
        for i in range(n_frames):
            white = rng.uniform(-1.0, 1.0)
            lp1 = 0.82 * lp1 + 0.18 * white
            swell = 0.72 + 0.28 * math.sin(i * two_pi_over_sr * 0.21)
            if rng.random() < 0.0018:
                drop_env = 0.65 + rng.random() * 0.35
            drop_env *= 0.992
            samples_l.append((lp1 * 0.55 + white * 0.16) * swell + white * drop_env * 0.22)
    elif kind == "brown-noise":
        acc = 0.0
        prev = 0.0
        dc_y = 0.0
        for _ in range(n_frames):
            acc += rng.uniform(-1.0, 1.0) * 0.08
            acc = max(-1.5, min(1.5, acc * 0.995))
            # One-pole DC blocker
            dc_y = acc - prev + 0.995 * dc_y
            prev = acc
            samples_l.append(math.tanh(dc_y * 1.1) * 0.75)
    elif kind == "cafe":
        lp_a = 0.0
        lp_b = 0.0
        chime_env = 0.0
        chime_phase = 0.0
        chime_freq = 1480.0
        for i in range(n_frames):
            w = rng.uniform(-1.0, 1.0)
            lp_a = 0.94 * lp_a + 0.06 * w
            lp_b = 0.75 * lp_b + 0.25 * math.sin(i * two_pi_over_sr * (145.0 + 35.0 * math.sin(i * two_pi_over_sr * 0.7)))
            murmur = (lp_a * 1.35 + lp_b * 0.08) * (0.7 + 0.3 * math.sin(i * two_pi_over_sr * 0.43))
            if rng.random() < 0.00025:
                chime_env = 0.22
                chime_freq = rng.choice((1320.0, 1660.0, 1980.0))
            chime_phase += two_pi_over_sr * chime_freq
            chime_env *= 0.9982
            samples_l.append(murmur * 0.65 + math.sin(chime_phase) * chime_env * 0.35)
    else:  # lo-fi
        chords = (
            (220.0, 261.63, 329.63, 392.0),  # Am7
            (174.61, 220.0, 261.63, 329.63),  # Fmaj7
            (196.0, 246.94, 293.66, 349.23),  # G7
            (130.81, 164.81, 196.0, 246.94),  # Cmaj7
        )
        bar_len = max(1, int(sr * 1.5))
        lp = 0.0
        for i in range(n_frames):
            chord = chords[(i // bar_len) % len(chords)]
            pos_in_bar = (i % bar_len) / float(bar_len)
            env = min(1.0, pos_in_bar * 12.0) * math.exp(-pos_in_bar * 1.4)
            wobble = 1.0 + 0.003 * math.sin(i * two_pi_over_sr * 2.2)
            tone = 0.0
            for f in chord:
                t = i * two_pi_over_sr * f * wobble
                tone += math.sin(t) + 0.22 * math.sin(2.0 * t)
            tone = (tone / (len(chord) * 1.3)) * env
            crackle = rng.uniform(-0.35, 0.35) if rng.random() < 0.0012 else rng.uniform(-0.015, 0.015)
            raw = tone * 0.72 + crackle
            lp = 0.68 * lp + 0.32 * raw
            samples_l.append(lp)

    pcm: List[int] = []
    for i, val in enumerate(samples_l):
        gain = vol
        if fade_len > 0:
            if i < fade_len:
                gain *= i / fade_len
            elif i >= n_frames - fade_len:
                gain *= (n_frames - 1 - i) / fade_len
        s_l = max(-32767, min(32767, int(round(val * gain * 32767.0))))
        pcm.append(s_l)
        if stereo:
            prev_idx = max(0, i - 17)
            s_r = max(-32767, min(32767, int(round(samples_l[prev_idx] * gain * 32767.0))))
            pcm.append(s_r)
    return _encode_pcm16_wav(pcm, sr, channels=2 if stereo else 1)


# ---------------------------------------------------------------------------
# #168 UiSoundPackEngine
# ---------------------------------------------------------------------------

_UI_SOUND_EVENTS: Dict[str, Tuple[Tuple[float, float, str], ...]] = {
    "click": ((980.0, 0.025, "sine"),),
    "hover": ((640.0, 0.018, "sine"),),
    "tab_open": ((440.0, 0.04, "sine"), (660.0, 0.055, "sine")),
    "tab_close": ((520.0, 0.035, "sine"), (340.0, 0.05, "sine")),
    "bookmark": ((587.33, 0.04, "tri"), (880.0, 0.07, "tri")),
    "notify": ((659.25, 0.06, "sine"), (987.77, 0.09, "sine")),
    "success": ((523.25, 0.05, "tri"), (659.25, 0.05, "tri"), (783.99, 0.09, "tri")),
    "error": ((260.0, 0.07, "sq"), (195.0, 0.11, "sq")),
    "focus_chime": ((396.0, 0.12, "sine"), (528.0, 0.18, "sine")),
}

_UI_PACK_MODIFIERS: Dict[str, Dict[str, Any]] = {
    "minimal": {"freq_mult": 1.0, "dur_mult": 0.85, "wave": "sine", "muted": False},
    "warm": {"freq_mult": 0.86, "dur_mult": 1.25, "wave": "tri", "muted": False},
    "retro": {"freq_mult": 1.18, "dur_mult": 0.9, "wave": "sq", "muted": False},
    "silent": {"freq_mult": 1.0, "dur_mult": 1.0, "wave": "sine", "muted": True},
}


class UiSoundPackEngine:
    """#168 Synthesized UI feedback sound pack engine."""

    def __init__(self, pack: str = "minimal", *, volume: float = 0.35, enabled: bool = True) -> None:
        self.pack = "minimal"
        self.volume = _safe_float(volume, 0.35, lo=0.0, hi=1.0)
        self.enabled = bool(enabled)
        self._cache: Dict[Tuple[str, str, int, int], bytes] = {}
        self.set_pack(pack)

    def set_pack(self, name: str) -> None:
        key = str(name or "").strip().lower()
        if key not in _UI_PACK_MODIFIERS:
            raise ValueError(f"Unknown UI sound pack: {name!r}")
        self.pack = key

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def set_volume(self, volume: float) -> None:
        self.volume = _safe_float(volume, self.volume, lo=0.0, hi=1.0)

    def list_packs(self) -> List[str]:
        return sorted(_UI_PACK_MODIFIERS)

    def list_events(self) -> List[str]:
        return sorted(_UI_SOUND_EVENTS)

    def event_spec(self, event: str) -> Dict[str, Any]:
        ev = str(event or "").strip().lower()
        if ev not in _UI_SOUND_EVENTS:
            raise ValueError(f"Unknown UI sound event: {event!r}")
        mod = _UI_PACK_MODIFIERS[self.pack]
        notes = [
            {"freq_hz": round(f * mod["freq_mult"], 2), "duration_s": round(d * mod["dur_mult"], 4), "wave": mod["wave"]}
            for f, d, _ in _UI_SOUND_EVENTS[ev]
        ]
        return {"pack": self.pack, "event": ev, "muted": bool(mod["muted"] or not self.enabled), "notes": notes}

    def render_event_wav(self, event: str, *, sample_rate: int = 22050) -> bytes:
        ev = str(event or "").strip().lower()
        if ev not in _UI_SOUND_EVENTS:
            raise ValueError(f"Unknown UI sound event: {event!r}")
        sr = _safe_int(sample_rate, 22050, lo=8000, hi=48000)
        mod = _UI_PACK_MODIFIERS[self.pack]
        if not self.enabled or mod["muted"] or self.volume <= 0.0:
            return _encode_pcm16_wav([0] * max(1, sr // 100), sr)
        vol_bucket = int(round(self.volume * 100))
        cache_key = (self.pack, ev, sr, vol_bucket)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        pcm: List[int] = []
        two_pi_sr = (2.0 * math.pi) / sr
        for freq, dur, _ in _UI_SOUND_EVENTS[ev]:
            f = freq * mod["freq_mult"]
            n = max(1, int(round(dur * mod["dur_mult"] * sr)))
            wave_kind = mod["wave"]
            for i in range(n):
                phase = i * two_pi_sr * f
                if wave_kind == "sq":
                    raw = 0.55 if math.sin(phase) >= 0 else -0.55
                elif wave_kind == "tri":
                    raw = (2.0 / math.pi) * math.asin(math.sin(phase))
                else:
                    raw = math.sin(phase)
                t_norm = i / float(n)
                env = min(1.0, t_norm * 18.0) * math.exp(-t_norm * 4.5)
                pcm.append(max(-32767, min(32767, int(round(raw * env * self.volume * 32767.0)))))
        wav = _encode_pcm16_wav(pcm, sr)
        self._cache[cache_key] = wav
        return wav


# ---------------------------------------------------------------------------
# #169 ToolbarLayoutStore
# ---------------------------------------------------------------------------

_TOOLBAR_REGIONS: Tuple[str, ...] = ("left", "center", "right", "overflow")
_DEFAULT_TOOLBAR_LAYOUT: Dict[str, List[str]] = {
    "left": ["back", "forward", "reload", "home"],
    "center": ["omnibox"],
    "right": ["shield", "reader", "bookmarks", "downloads", "extensions", "menu"],
    "overflow": ["soundscape", "loupe", "easel"],
}


class ToolbarLayoutStore:
    """#169 Persistent drag-and-drop toolbar layout configuration store."""

    def __init__(self, storage_path: Optional[str] = None) -> None:
        self.storage_path = storage_path
        self._layout: Dict[str, List[str]] = {r: list(v) for r, v in _DEFAULT_TOOLBAR_LAYOUT.items()}
        self._hidden: Set[str] = set()
        if storage_path and os.path.isfile(storage_path):
            self.load()

    def get_layout(self, *, include_hidden: bool = False) -> Dict[str, List[str]]:
        if include_hidden:
            return {r: list(self._layout[r]) for r in _TOOLBAR_REGIONS}
        return {r: [item for item in self._layout[r] if item not in self._hidden] for r in _TOOLBAR_REGIONS}

    def _find_item(self, item_id: str) -> Optional[str]:
        for r in _TOOLBAR_REGIONS:
            if item_id in self._layout[r]:
                return r
        return None

    def add_item(self, item_id: str, region: str = "right", index: Optional[int] = None) -> None:
        iid = str(item_id or "").strip()
        if not iid or _CTRL_RE.search(iid):
            raise ValueError(f"Invalid toolbar item id: {item_id!r}")
        if region not in _TOOLBAR_REGIONS:
            raise ValueError(f"Invalid toolbar region: {region!r}")
        existing = self._find_item(iid)
        if existing is not None:
            self._layout[existing].remove(iid)
        target = self._layout[region]
        if index is None:
            target.append(iid)
        else:
            target.insert(max(0, min(len(target), int(index))), iid)
        self._hidden.discard(iid)

    def move_item(self, item_id: str, target_region: str, index: Optional[int] = None) -> None:
        if target_region not in _TOOLBAR_REGIONS:
            raise ValueError(f"Invalid toolbar region: {target_region!r}")
        cur = self._find_item(item_id)
        if cur is None:
            raise KeyError(f"Toolbar item not found: {item_id!r}")
        self._layout[cur].remove(item_id)
        dest = self._layout[target_region]
        if index is None:
            dest.append(item_id)
        else:
            dest.insert(max(0, min(len(dest), int(index))), item_id)

    def remove_item(self, item_id: str) -> bool:
        cur = self._find_item(item_id)
        if cur is None:
            return False
        self._layout[cur].remove(item_id)
        self._hidden.discard(item_id)
        return True

    def reorder(self, region: str, ordered_ids: Sequence[str]) -> None:
        if region not in _TOOLBAR_REGIONS:
            raise ValueError(f"Invalid toolbar region: {region!r}")
        current = set(self._layout[region])
        new_order = [iid for iid in ordered_ids if iid in current]
        remaining = [iid for iid in self._layout[region] if iid not in new_order]
        self._layout[region] = new_order + remaining

    def hide_item(self, item_id: str) -> None:
        if self._find_item(item_id) is None:
            raise KeyError(f"Toolbar item not found: {item_id!r}")
        self._hidden.add(item_id)

    def show_item(self, item_id: str) -> None:
        self._hidden.discard(item_id)

    def reset_default(self) -> None:
        self._layout = {r: list(v) for r, v in _DEFAULT_TOOLBAR_LAYOUT.items()}
        self._hidden.clear()

    def validate(self) -> List[str]:
        issues: List[str] = []
        seen: Set[str] = set()
        for r in _TOOLBAR_REGIONS:
            for item in self._layout[r]:
                if item in seen:
                    issues.append(f"Duplicate item {item!r}")
                seen.add(item)
        if "omnibox" not in seen:
            issues.append("Missing required item 'omnibox'")
        return issues

    def save(self, path: Optional[str] = None) -> str:
        target = path or self.storage_path
        if not target:
            raise ValueError("No storage path configured for ToolbarLayoutStore")
        _atomic_write_json(target, {"schema": 1, "layout": self._layout, "hidden": sorted(self._hidden)})
        return target

    def load(self, path: Optional[str] = None) -> None:
        target = path or self.storage_path
        if not target:
            return
        data = _read_json_dict(target)
        if not data:
            return
        raw_layout = data.get("layout")
        if isinstance(raw_layout, Mapping):
            seen: Set[str] = set()
            fresh: Dict[str, List[str]] = {r: [] for r in _TOOLBAR_REGIONS}
            for r in _TOOLBAR_REGIONS:
                for item in raw_layout.get(r) or []:
                    iid = str(item).strip()
                    if iid and iid not in seen:
                        seen.add(iid)
                        fresh[r].append(iid)
            self._layout = fresh
        raw_hidden = data.get("hidden")
        if isinstance(raw_hidden, list):
            self._hidden = {str(h) for h in raw_hidden}


# ---------------------------------------------------------------------------
# #171 NtpWidgetRegistry
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class _NtpWidgetEntry:
    widget_id: str
    title: str
    enabled: bool
    order: int
    size: str
    config: Dict[str, Any]
    renderer: Optional[Callable[[Dict[str, Any], Mapping[str, Any]], str]] = None


def _default_widget_renderer(title: str, cfg: Dict[str, Any], ctx: Mapping[str, Any]) -> str:
    body = cfg.get("text") or ctx.get("summary") or f"{title} ready"
    return f'<p style="margin:0;color:#cbd5e1;font-size:13px;">{_esc(body)}</p>'


class NtpWidgetRegistry:
    """#171 Modular New Tab Page widget registry with CSP-safe HTML rendering."""

    def __init__(self, *, register_defaults: bool = True) -> None:
        self._widgets: Dict[str, _NtpWidgetEntry] = {}
        self._next_order = 0
        if register_defaults:
            for wid, title, size, cfg in (
                ("clock", "Clock", "sm", {"format": "24h"}),
                ("search", "Quick Search", "lg", {"placeholder": "Search offline or web"}),
                ("bookmarks", "Pinned Bookmarks", "md", {"limit": 8}),
                ("stats", "Privacy & Energy", "md", {"show_blocked": True}),
                ("notes", "Scratchpad", "md", {"text": ""}),
                ("soundscape", "Ambient Soundscape", "sm", {"preset": "rain"}),
                ("tasks", "Focus Tasks", "md", {"items": []}),
            ):
                self.register(wid, title=title, size=size, default_config=cfg)

    def register(
        self,
        widget_id: str,
        *,
        title: str,
        size: str = "md",
        default_config: Optional[Mapping[str, Any]] = None,
        enabled: bool = True,
        renderer: Optional[Callable[[Dict[str, Any], Mapping[str, Any]], str]] = None,
    ) -> None:
        wid = str(widget_id or "").strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9_\-]{0,47}$", wid):
            raise ValueError(f"Invalid widget_id: {widget_id!r}")
        sz = str(size or "md").lower()
        if sz not in ("sm", "md", "lg", "full"):
            raise ValueError(f"Invalid widget size: {size!r}")
        order = self._widgets[wid].order if wid in self._widgets else self._next_order
        if wid not in self._widgets:
            self._next_order += 1
        self._widgets[wid] = _NtpWidgetEntry(
            widget_id=wid,
            title=str(title or wid),
            enabled=bool(enabled),
            order=order,
            size=sz,
            config=dict(default_config or {}),
            renderer=renderer,
        )

    def unregister(self, widget_id: str) -> bool:
        return self._widgets.pop(str(widget_id).lower(), None) is not None

    def enable(self, widget_id: str) -> None:
        self._widgets[str(widget_id).lower()].enabled = True

    def disable(self, widget_id: str) -> None:
        self._widgets[str(widget_id).lower()].enabled = False

    def configure(self, widget_id: str, config: Mapping[str, Any]) -> Dict[str, Any]:
        entry = self._widgets[str(widget_id).lower()]
        entry.config.update(dict(config))
        return dict(entry.config)

    def reorder(self, ordered_ids: Sequence[str]) -> None:
        seen: Set[str] = set()
        idx = 0
        for raw in ordered_ids:
            wid = str(raw).lower()
            if wid in self._widgets and wid not in seen:
                self._widgets[wid].order = idx
                seen.add(wid)
                idx += 1
        for entry in sorted(self._widgets.values(), key=lambda e: e.order):
            if entry.widget_id not in seen:
                entry.order = idx
                idx += 1

    def list_widgets(self, *, enabled_only: bool = False) -> List[Dict[str, Any]]:
        entries = sorted(self._widgets.values(), key=lambda e: e.order)
        if enabled_only:
            entries = [e for e in entries if e.enabled]
        return [
            {
                "widget_id": e.widget_id,
                "title": e.title,
                "enabled": e.enabled,
                "order": e.order,
                "size": e.size,
                "config": dict(e.config),
            }
            for e in entries
        ]

    def render_widget_html(self, widget_id: str, context: Optional[Mapping[str, Any]] = None) -> str:
        entry = self._widgets[str(widget_id).lower()]
        ctx = dict(context or {})
        if entry.renderer is not None:
            inner = str(entry.renderer(dict(entry.config), ctx))
            # Escape any raw script/event tags if a custom renderer forgot
            if re.search(r"<\s*script\b|\bon[a-z]+\s*=", inner, re.IGNORECASE):
                inner = f"<p>{_esc(inner)}</p>"
        else:
            inner = _default_widget_renderer(entry.title, entry.config, ctx)
        span = {"sm": 1, "md": 2, "lg": 3, "full": 4}[entry.size]
        return (
            f'<section class="xeno-card" data-widget="{_esc(entry.widget_id)}" '
            f'style="grid-column:span {span};">'
            f"<h2>{_esc(entry.title)}</h2>{inner}</section>"
        )

    def render_dashboard_html(
        self,
        context: Optional[Mapping[str, Any]] = None,
        *,
        title: str = "XENO New Tab",
    ) -> str:
        cards = [
            self.render_widget_html(w["widget_id"], context)
            for w in self.list_widgets(enabled_only=True)
        ]
        body = (
            '<main style="padding:28px;max-width:1200px;margin:0 auto;">'
            f"<h1>{_esc(title)}</h1>"
            '<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin-top:16px;">'
            f'{"".join(cards)}</div></main>'
        )
        return _wrap_csp_html(title, body)

    def export_state(self) -> Dict[str, Any]:
        return {"schema": 1, "widgets": self.list_widgets(enabled_only=False)}

    def import_state(self, data: Mapping[str, Any]) -> None:
        raw_list = data.get("widgets")
        if not isinstance(raw_list, list):
            return
        for raw in raw_list:
            if not isinstance(raw, Mapping):
                continue
            wid = str(raw.get("widget_id", "")).lower()
            if wid in self._widgets:
                entry = self._widgets[wid]
                entry.enabled = bool(raw.get("enabled", entry.enabled))
                entry.order = _safe_int(raw.get("order", entry.order), entry.order, lo=0)
                if isinstance(raw.get("config"), Mapping):
                    entry.config.update(dict(raw["config"]))


# ---------------------------------------------------------------------------
# #172 generate_procedural_wallpaper_svg
# ---------------------------------------------------------------------------


def generate_procedural_wallpaper_svg(
    *,
    style: str = "aurora",
    seed: int = 1337,
    width: int = 1920,
    height: int = 1080,
    palette: Optional[Sequence[str]] = None,
    title: str = "",
) -> str:
    """#172 Deterministic procedural vector wallpaper SVG (zero scripts/refs)."""
    st = str(style or "aurora").strip().lower()
    if st not in WALLPAPER_STYLES:
        raise ValueError(f"Unknown wallpaper style {style!r}; expected one of {WALLPAPER_STYLES}")
    w = _safe_int(width, 1920, lo=64, hi=7680)
    h = _safe_int(height, 1080, lo=64, hi=4320)
    rng = random.Random(int(seed))
    colors = [_safe_color(c) for c in (palette or _DEFAULT_PALETTE) if str(c).strip()]
    if len(colors) < 3:
        colors = list(_DEFAULT_PALETTE)
    bg0, bg1 = colors[0], colors[1]
    accents = colors[2:]
    label = title or f"XENO Wallpaper ({st}, seed {seed})"

    defs: List[str] = [
        f'<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{bg0}"/><stop offset="100%" stop-color="{bg1}"/></linearGradient>'
    ]
    shapes: List[str] = ['<rect width="100%" height="100%" fill="url(#bg)"/>']

    if st == "aurora":
        for i in range(4):
            c = accents[i % len(accents)]
            cx = rng.uniform(0.15, 0.85) * w
            cy = rng.uniform(0.15, 0.75) * h
            r = rng.uniform(0.32, 0.62) * max(w, h)
            defs.append(
                f'<radialGradient id="rg{i}" cx="50%" cy="50%" r="50%">'
                f'<stop offset="0%" stop-color="{c}" stop-opacity="0.48"/>'
                f'<stop offset="100%" stop-color="{c}" stop-opacity="0"/></radialGradient>'
            )
            shapes.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="url(#rg{i})"/>')
    elif st == "topo":
        for ring in range(14):
            c = accents[ring % len(accents)]
            y_base = (ring / 13.0) * h
            pts = []
            for s in range(0, 21):
                x = (s / 20.0) * w
                amp = 28.0 + ring * 3.0
                y = y_base + math.sin(s * 0.55 + rng.uniform(0.0, 0.4) + ring * 0.4) * amp
                pts.append(f"{x:.1f},{y:.1f}")
            shapes.append(
                f'<polyline points="{" ".join(pts)}" fill="none" stroke="{c}" stroke-opacity="0.32" stroke-width="2"/>'
            )
    elif st == "mesh":
        for _ in range(18):
            c = rng.choice(accents)
            poly_pts = " ".join(f"{rng.uniform(-0.1, 1.1) * w:.1f},{rng.uniform(-0.1, 1.1) * h:.1f}" for _ in range(3))
            shapes.append(f'<polygon points="{poly_pts}" fill="{c}" fill-opacity="{rng.uniform(0.08, 0.28):.2f}"/>')
    elif st == "geometric":
        step = max(48, min(w, h) // 8)
        for gy in range(0, h + step, step):
            for gx in range(0, w + step, step):
                c = rng.choice(accents)
                if rng.random() > 0.35:
                    shapes.append(
                        f'<rect x="{gx + 4}" y="{gy + 4}" width="{step - 8}" height="{step - 8}" '
                        f'rx="{step // 5}" fill="{c}" fill-opacity="{rng.uniform(0.06, 0.24):.2f}"/>'
                    )
    elif st == "starfield":
        for _ in range(140):
            sx = rng.uniform(0.0, w)
            sy = rng.uniform(0.0, h)
            sr = rng.uniform(0.8, 3.2)
            c = rng.choice(accents) if rng.random() < 0.25 else "#f8fafc"
            shapes.append(
                f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="{sr:.1f}" fill="{c}" fill-opacity="{rng.uniform(0.25, 0.9):.2f}"/>'
            )
    else:  # waves
        for i in range(6):
            c = accents[i % len(accents)]
            yb = h * (0.35 + i * 0.11)
            cp1 = yb - rng.uniform(40, 180)
            cp2 = yb + rng.uniform(40, 180)
            d = f"M 0 {yb:.1f} C {w * 0.33:.1f} {cp1:.1f}, {w * 0.66:.1f} {cp2:.1f}, {w} {yb:.1f} L {w} {h} L 0 {h} Z"
            shapes.append(f'<path d="{d}" fill="{c}" fill-opacity="{0.14 + i * 0.04:.2f}"/>')

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{_esc(label)}">'
        f"<title>{_esc(label)}</title>"
        f"<defs>{''.join(defs)}</defs>"
        f"{''.join(shapes)}</svg>"
    )


# ---------------------------------------------------------------------------
# #173 SpringPhysics1D
# ---------------------------------------------------------------------------


class SpringPhysics1D:
    """#173 Stable 1D damped harmonic oscillator for spring micro-animations."""

    def __init__(
        self,
        *,
        position: float = 0.0,
        target: float = 0.0,
        velocity: float = 0.0,
        stiffness: float = 180.0,
        damping: float = 22.0,
        mass: float = 1.0,
        rest_epsilon: float = 1e-3,
    ) -> None:
        self.position = _safe_float(position, 0.0)
        self.target = _safe_float(target, 0.0)
        self.velocity = _safe_float(velocity, 0.0)
        self.stiffness = _safe_float(stiffness, 180.0, lo=1.0, hi=5000.0)
        self.damping = _safe_float(damping, 22.0, lo=0.0, hi=500.0)
        self.mass = _safe_float(mass, 1.0, lo=0.01, hi=100.0)
        self.rest_epsilon = _safe_float(rest_epsilon, 1e-3, lo=1e-6, hi=1.0)

    def set_target(self, target: float) -> None:
        self.target = _safe_float(target, self.target)

    def impulse(self, dv: float) -> None:
        self.velocity += _safe_float(dv, 0.0)

    def snap(self, position: float) -> None:
        p = _safe_float(position, self.position)
        self.position = p
        self.target = p
        self.velocity = 0.0

    def damping_ratio(self) -> float:
        return self.damping / (2.0 * math.sqrt(self.stiffness * self.mass))

    def regime(self) -> str:
        zeta = self.damping_ratio()
        if abs(zeta - 1.0) < 0.02:
            return "critically_damped"
        return "underdamped" if zeta < 1.0 else "overdamped"

    def is_settled(self) -> bool:
        return abs(self.position - self.target) <= self.rest_epsilon and abs(self.velocity) <= self.rest_epsilon

    def step(self, dt: float) -> float:
        remaining = _safe_float(dt, 0.0, lo=0.0, hi=1.0)
        max_sub = 1.0 / 120.0
        while remaining > 0.0:
            h = min(remaining, max_sub)
            force = -self.stiffness * (self.position - self.target) - self.damping * self.velocity
            accel = force / self.mass
            self.velocity += accel * h
            self.position += self.velocity * h
            remaining -= h
        if self.is_settled():
            self.position = self.target
            self.velocity = 0.0
        return self.position

    def simulate(self, duration_s: float, *, fps: int = 60) -> List[float]:
        dur = _safe_float(duration_s, 1.0, lo=0.01, hi=30.0)
        rate = _safe_int(fps, 60, lo=10, hi=240)
        frames = max(1, int(round(dur * rate)))
        dt = 1.0 / rate
        return [self.step(dt) for _ in range(frames)]

    @classmethod
    def from_preset(cls, preset: str, *, position: float = 0.0, target: float = 1.0) -> SpringPhysics1D:
        table = {
            "default": (180.0, 22.0, 1.0),
            "snappy": (320.0, 30.0, 1.0),
            "gentle": (120.0, 18.0, 1.0),
            "bouncy": (240.0, 11.0, 1.0),
        }
        key = str(preset or "default").strip().lower()
        if key not in table:
            raise ValueError(f"Unknown spring preset: {preset!r}")
        k, c, m = table[key]
        return cls(position=position, target=target, stiffness=k, damping=c, mass=m)


# ---------------------------------------------------------------------------
# #174 build_reading_ruler_js
# ---------------------------------------------------------------------------


def build_reading_ruler_js(
    *,
    band_height_px: int = 44,
    dim_opacity: float = 0.48,
    accent_color: str = "#38bdf8",
    initial_enabled: bool = True,
) -> str:
    """#174 Build focus-band reading ruler cursor overlay JS (DOM APIs only)."""
    cfg = {
        "bandHeight": _safe_int(band_height_px, 44, lo=16, hi=240),
        "dimOpacity": _safe_float(dim_opacity, 0.48, lo=0.05, hi=0.9),
        "accentColor": _safe_color(accent_color, "#38bdf8"),
        "enabled": bool(initial_enabled),
    }
    return (
        "(() => {\n"
        f"  const CFG = {_js_json(cfg)};\n"
        "  if (window.__xenoRuler) { window.__xenoRuler.setEnabled(CFG.enabled); return; }\n"
        "  let y = Math.round(window.innerHeight * 0.4);\n"
        "  let enabled = CFG.enabled;\n"
        "  const topShade = document.createElement('div');\n"
        "  const botShade = document.createElement('div');\n"
        "  const band = document.createElement('div');\n"
        "  const base = 'position:fixed;left:0;right:0;pointer-events:none;z-index:2147483635;';\n"
        "  topShade.setAttribute('data-xeno-ruler', 'top');\n"
        "  botShade.setAttribute('data-xeno-ruler', 'bottom');\n"
        "  band.setAttribute('data-xeno-ruler', 'band');\n"
        "  function paint() {\n"
        "    const disp = enabled ? 'block' : 'none';\n"
        "    const topH = Math.max(0, y - Math.floor(CFG.bandHeight / 2));\n"
        "    const botTop = topH + CFG.bandHeight;\n"
        "    topShade.style.cssText = base + 'display:' + disp + ';top:0;height:' + topH + 'px;background:rgba(2,6,23,' + CFG.dimOpacity + ');';\n"
        "    botShade.style.cssText = base + 'display:' + disp + ';top:' + botTop + 'px;bottom:0;background:rgba(2,6,23,' + CFG.dimOpacity + ');';\n"
        "    band.style.cssText = base + 'display:' + disp + ';top:' + topH + 'px;height:' + CFG.bandHeight + 'px;border-top:1px solid ' + CFG.accentColor + ';border-bottom:1px solid ' + CFG.accentColor + ';';\n"
        "  }\n"
        "  document.documentElement.appendChild(topShade);\n"
        "  document.documentElement.appendChild(band);\n"
        "  document.documentElement.appendChild(botShade);\n"
        "  paint();\n"
        "  document.addEventListener('mousemove', (ev) => { y = ev.clientY; if (enabled) paint(); }, { passive: true });\n"
        "  document.addEventListener('keydown', (ev) => {\n"
        "    if (ev.key === 'Escape' && enabled) { enabled = false; paint(); }\n"
        "  });\n"
        "  window.__xenoRuler = {\n"
        "    setEnabled(flag) { enabled = !!flag; paint(); },\n"
        "    toggle() { enabled = !enabled; paint(); return enabled; },\n"
        "    moveTo(ny) { y = Math.max(0, Math.min(window.innerHeight, Number(ny) || 0)); paint(); }\n"
        "  };\n"
        "})();"
    )


# ---------------------------------------------------------------------------
# #177 ContextMenuConfigStore
# ---------------------------------------------------------------------------

_DEFAULT_CONTEXT_MENUS: Dict[str, List[Dict[str, Any]]] = {
    "page": [
        {"id": "back", "label": "Back", "command": "nav.back", "shortcut": "Alt+Left", "enabled": True, "separator_before": False},
        {"id": "forward", "label": "Forward", "command": "nav.forward", "shortcut": "Alt+Right", "enabled": True, "separator_before": False},
        {"id": "reload", "label": "Reload", "command": "nav.reload", "shortcut": "Ctrl+R", "enabled": True, "separator_before": False},
        {"id": "reader", "label": "Toggle Reader Mode", "command": "view.reader", "shortcut": "", "enabled": True, "separator_before": True},
        {"id": "inspect", "label": "Inspect Element", "command": "devtools.inspect", "shortcut": "F12", "enabled": True, "separator_before": True},
    ],
    "link": [
        {"id": "open_tab", "label": "Open in New Tab", "command": "tab.open_link", "shortcut": "", "enabled": True, "separator_before": False},
        {"id": "peek", "label": "Peek Link", "command": "tab.peek_link", "shortcut": "Alt+Click", "enabled": True, "separator_before": False},
        {"id": "copy_link", "label": "Copy Clean URL", "command": "link.copy_clean", "shortcut": "", "enabled": True, "separator_before": True},
    ],
    "image": [
        {"id": "save_img", "label": "Save Image As...", "command": "media.save_image", "shortcut": "", "enabled": True, "separator_before": False},
        {"id": "copy_img_url", "label": "Copy Image URL", "command": "media.copy_url", "shortcut": "", "enabled": True, "separator_before": False},
    ],
    "selection": [
        {"id": "copy", "label": "Copy", "command": "edit.copy", "shortcut": "Ctrl+C", "enabled": True, "separator_before": False},
        {"id": "search_sel", "label": "Search Selected Text", "command": "search.selection", "shortcut": "", "enabled": True, "separator_before": True},
        {"id": "braille_export", "label": "Export as Braille", "command": "a11y.braille_export", "shortcut": "", "enabled": True, "separator_before": False},
    ],
    "tab": [
        {"id": "pin", "label": "Pin / Unpin Tab", "command": "tab.toggle_pin", "shortcut": "", "enabled": True, "separator_before": False},
        {"id": "snooze", "label": "Snooze Tab", "command": "tab.snooze", "shortcut": "", "enabled": True, "separator_before": False},
        {"id": "close", "label": "Close Tab", "command": "tab.close", "shortcut": "Ctrl+W", "enabled": True, "separator_before": True},
    ],
    "editable": [
        {"id": "cut", "label": "Cut", "command": "edit.cut", "shortcut": "Ctrl+X", "enabled": True, "separator_before": False},
        {"id": "copy", "label": "Copy", "command": "edit.copy", "shortcut": "Ctrl+C", "enabled": True, "separator_before": False},
        {"id": "paste", "label": "Paste", "command": "edit.paste", "shortcut": "Ctrl+V", "enabled": True, "separator_before": False},
    ],
}


class ContextMenuConfigStore:
    """#177 Editable right-click context menu configuration store."""

    def __init__(self, storage_path: Optional[str] = None) -> None:
        self.storage_path = storage_path
        self._menus: Dict[str, List[Dict[str, Any]]] = {
            ctx: [dict(item) for item in items] for ctx, items in _DEFAULT_CONTEXT_MENUS.items()
        }
        if storage_path and os.path.isfile(storage_path):
            self.load()

    def list_contexts(self) -> List[str]:
        return sorted(self._menus)

    def get_menu(self, context: str, *, include_disabled: bool = False) -> List[Dict[str, Any]]:
        ctx = str(context or "").strip().lower()
        if ctx not in self._menus:
            raise KeyError(f"Unknown context menu: {context!r}")
        items = self._menus[ctx]
        if include_disabled:
            return [dict(i) for i in items]
        return [dict(i) for i in items if i.get("enabled", True)]

    def add_item(
        self,
        context: str,
        item_id: str,
        label: str,
        command: str,
        *,
        index: Optional[int] = None,
        shortcut: str = "",
        enabled: bool = True,
        separator_before: bool = False,
    ) -> Dict[str, Any]:
        ctx = str(context or "").strip().lower()
        if ctx not in self._menus:
            raise KeyError(f"Unknown context menu: {context!r}")
        iid = str(item_id or "").strip()
        if not iid or _CTRL_RE.search(iid):
            raise ValueError(f"Invalid menu item id: {item_id!r}")
        if any(i["id"] == iid for i in self._menus[ctx]):
            raise ValueError(f"Duplicate item {iid!r} in context {ctx!r}")
        entry = {
            "id": iid,
            "label": str(label or iid),
            "command": str(command or ""),
            "shortcut": str(shortcut or ""),
            "enabled": bool(enabled),
            "separator_before": bool(separator_before),
        }
        target = self._menus[ctx]
        if index is None:
            target.append(entry)
        else:
            target.insert(max(0, min(len(target), int(index))), entry)
        return dict(entry)

    def remove_item(self, context: str, item_id: str) -> bool:
        ctx = str(context or "").strip().lower()
        if ctx not in self._menus:
            return False
        before = len(self._menus[ctx])
        self._menus[ctx] = [i for i in self._menus[ctx] if i["id"] != item_id]
        return len(self._menus[ctx]) < before

    def set_enabled(self, context: str, item_id: str, enabled: bool) -> None:
        ctx = str(context or "").strip().lower()
        for item in self._menus[ctx]:
            if item["id"] == item_id:
                item["enabled"] = bool(enabled)
                return
        raise KeyError(f"Item {item_id!r} not found in context {ctx!r}")

    def move_item(self, context: str, item_id: str, new_index: int) -> None:
        ctx = str(context or "").strip().lower()
        items = self._menus[ctx]
        found_idx = next((idx for idx, it in enumerate(items) if it["id"] == item_id), None)
        if found_idx is None:
            raise KeyError(f"Item {item_id!r} not found in context {ctx!r}")
        entry = items.pop(found_idx)
        items.insert(max(0, min(len(items), int(new_index))), entry)

    def reset_context(self, context: Optional[str] = None) -> None:
        if context is None:
            self._menus = {ctx: [dict(i) for i in items] for ctx, items in _DEFAULT_CONTEXT_MENUS.items()}
            return
        ctx = str(context).strip().lower()
        if ctx not in _DEFAULT_CONTEXT_MENUS:
            raise KeyError(f"Unknown context menu: {context!r}")
        self._menus[ctx] = [dict(i) for i in _DEFAULT_CONTEXT_MENUS[ctx]]

    def save(self, path: Optional[str] = None) -> str:
        target = path or self.storage_path
        if not target:
            raise ValueError("No storage path configured for ContextMenuConfigStore")
        _atomic_write_json(target, {"schema": 1, "menus": self._menus})
        return target

    def load(self, path: Optional[str] = None) -> None:
        target = path or self.storage_path
        if not target:
            return
        data = _read_json_dict(target)
        if not data or not isinstance(data.get("menus"), Mapping):
            return
        for ctx, raw_items in data["menus"].items():
            if ctx in _DEFAULT_CONTEXT_MENUS and isinstance(raw_items, list):
                cleaned: List[Dict[str, Any]] = []
                seen: Set[str] = set()
                for item in raw_items:
                    if isinstance(item, Mapping) and item.get("id"):
                        iid = str(item["id"])
                        if iid in seen:
                            continue
                        seen.add(iid)
                        cleaned.append({
                            "id": iid,
                            "label": str(item.get("label", iid)),
                            "command": str(item.get("command", "")),
                            "shortcut": str(item.get("shortcut", "")),
                            "enabled": bool(item.get("enabled", True)),
                            "separator_before": bool(item.get("separator_before", False)),
                        })
                self._menus[ctx] = cleaned


# ---------------------------------------------------------------------------
# #178 VerticalTabBarLayout
# ---------------------------------------------------------------------------


class VerticalTabBarLayout:
    """#178 4 px auto-hide vertical tab bar layout and dwell state controller."""

    def __init__(
        self,
        *,
        collapsed_trigger_px: int = 4,
        expanded_width_px: int = 248,
        pinned_width_px: int = 260,
        edge: str = "left",
        dwell_open_ms: int = 140,
        dwell_close_ms: int = 260,
        row_height_px: int = 34,
        header_height_px: int = 40,
        pinned: bool = False,
    ) -> None:
        self.collapsed_trigger_px = _safe_int(collapsed_trigger_px, 4, lo=1, hi=24)
        self.expanded_width_px = _safe_int(expanded_width_px, 248, lo=160, hi=480)
        self.pinned_width_px = _safe_int(pinned_width_px, 260, lo=160, hi=480)
        norm_edge = str(edge or "left").strip().lower()
        if norm_edge not in ("left", "right"):
            raise ValueError(f"Edge must be 'left' or 'right', got {edge!r}")
        self.edge = norm_edge
        self.dwell_open_ms = _safe_int(dwell_open_ms, 140, lo=0, hi=2000)
        self.dwell_close_ms = _safe_int(dwell_close_ms, 260, lo=0, hi=2000)
        self.row_height_px = _safe_int(row_height_px, 34, lo=22, hi=64)
        self.header_height_px = _safe_int(header_height_px, 40, lo=24, hi=96)
        self.pinned = bool(pinned)
        self.expanded = bool(pinned)
        self._dwell_acc_ms: float = 0.0

    def set_pinned(self, pinned: bool) -> None:
        self.pinned = bool(pinned)
        if self.pinned:
            self.expanded = True
        self._dwell_acc_ms = 0.0

    def toggle_pin(self) -> bool:
        self.set_pinned(not self.pinned)
        return self.pinned

    def on_pointer_move(self, x: float, viewport_width: int, dt_ms: float = 16.0) -> Dict[str, Any]:
        vw = _safe_int(viewport_width, 1280, lo=200, hi=7680)
        px = _safe_float(x, 0.0)
        dt = _safe_float(dt_ms, 16.0, lo=0.0, hi=5000.0)
        if self.pinned:
            self.expanded = True
            self._dwell_acc_ms = 0.0
            return {"expanded": True, "pinned": True, "width_px": self.pinned_width_px}

        in_trigger = px <= self.collapsed_trigger_px if self.edge == "left" else px >= (vw - self.collapsed_trigger_px)
        in_bar = px <= self.expanded_width_px if self.edge == "left" else px >= (vw - self.expanded_width_px)

        if not self.expanded:
            if in_trigger:
                self._dwell_acc_ms += dt
                if self._dwell_acc_ms >= self.dwell_open_ms:
                    self.expanded = True
                    self._dwell_acc_ms = 0.0
            else:
                self._dwell_acc_ms = 0.0
        else:
            if in_bar:
                self._dwell_acc_ms = 0.0
            else:
                self._dwell_acc_ms += dt
                if self._dwell_acc_ms >= self.dwell_close_ms:
                    self.expanded = False
                    self._dwell_acc_ms = 0.0

        eff_w = self.expanded_width_px if self.expanded else self.collapsed_trigger_px
        return {"expanded": self.expanded, "pinned": False, "width_px": eff_w}

    def compute_rects(
        self,
        viewport_width: int,
        viewport_height: int,
        tab_count: int,
        *,
        scroll_y: float = 0.0,
    ) -> Dict[str, Any]:
        vw = _safe_int(viewport_width, 1280, lo=200, hi=7680)
        vh = _safe_int(viewport_height, 720, lo=160, hi=4320)
        count = _safe_int(tab_count, 0, lo=0, hi=5000)
        eff_w = self.pinned_width_px if self.pinned else (self.expanded_width_px if self.expanded else self.collapsed_trigger_px)

        if self.edge == "left":
            trigger_rect = {"x": 0, "y": 0, "width": self.collapsed_trigger_px, "height": vh}
            bar_rect = {"x": 0, "y": 0, "width": eff_w, "height": vh}
            content_x = self.pinned_width_px if self.pinned else self.collapsed_trigger_px
        else:
            trigger_rect = {"x": vw - self.collapsed_trigger_px, "y": 0, "width": self.collapsed_trigger_px, "height": vh}
            bar_rect = {"x": vw - eff_w, "y": 0, "width": eff_w, "height": vh}
            content_x = 0

        content_w = max(0, vw - (self.pinned_width_px if self.pinned else self.collapsed_trigger_px))
        avail_h = max(0, vh - self.header_height_px)
        first_idx = max(0, int(_safe_float(scroll_y, 0.0, lo=0.0) // self.row_height_px))
        visible_rows = (avail_h // self.row_height_px) + 1
        last_idx = min(count, first_idx + visible_rows)
        slots = [
            {
                "index": idx,
                "y": int(self.header_height_px + idx * self.row_height_px - _safe_float(scroll_y, 0.0, lo=0.0)),
                "height": self.row_height_px,
            }
            for idx in range(first_idx, last_idx)
        ]
        return {
            "edge": self.edge,
            "pinned": self.pinned,
            "expanded": self.expanded,
            "is_auto_hidden": (not self.pinned and not self.expanded),
            "effective_width_px": eff_w,
            "trigger_rect": trigger_rect,
            "bar_rect": bar_rect,
            "content_rect": {"x": content_x, "y": 0, "width": content_w, "height": vh},
            "visible_tab_slots": slots,
        }

    def to_css_vars(self) -> Dict[str, str]:
        eff_w = self.pinned_width_px if self.pinned else (self.expanded_width_px if self.expanded else self.collapsed_trigger_px)
        return {
            "--xeno-vtab-trigger": f"{self.collapsed_trigger_px}px",
            "--xeno-vtab-width": f"{eff_w}px",
            "--xeno-vtab-row-height": f"{self.row_height_px}px",
            "--xeno-vtab-edge": self.edge,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collapsed_trigger_px": self.collapsed_trigger_px,
            "expanded_width_px": self.expanded_width_px,
            "pinned_width_px": self.pinned_width_px,
            "edge": self.edge,
            "dwell_open_ms": self.dwell_open_ms,
            "dwell_close_ms": self.dwell_close_ms,
            "row_height_px": self.row_height_px,
            "header_height_px": self.header_height_px,
            "pinned": self.pinned,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> VerticalTabBarLayout:
        return cls(
            collapsed_trigger_px=_safe_int(data.get("collapsed_trigger_px", 4), 4),
            expanded_width_px=_safe_int(data.get("expanded_width_px", 248), 248),
            pinned_width_px=_safe_int(data.get("pinned_width_px", 260), 260),
            edge=str(data.get("edge", "left")),
            dwell_open_ms=_safe_int(data.get("dwell_open_ms", 140), 140),
            dwell_close_ms=_safe_int(data.get("dwell_close_ms", 260), 260),
            row_height_px=_safe_int(data.get("row_height_px", 34), 34),
            header_height_px=_safe_int(data.get("header_height_px", 40), 40),
            pinned=bool(data.get("pinned", False)),
        )


# ---------------------------------------------------------------------------
# #363 build_screen_loupe_js
# ---------------------------------------------------------------------------


def build_screen_loupe_js(
    *,
    zoom: float = 2.5,
    diameter_px: int = 220,
    contrast: float = 1.35,
    invert: bool = False,
    border_color: str = "#facc15",
    shape: str = "circle",
    keyboard_step_px: int = 24,
) -> str:
    """#363 Build high-contrast screen loupe accessibility overlay JS (DOM APIs only)."""
    sh = str(shape or "circle").strip().lower()
    if sh not in ("circle", "rect"):
        sh = "circle"
    cfg = {
        "zoom": _safe_float(zoom, 2.5, lo=1.25, hi=8.0),
        "diameter": _safe_int(diameter_px, 220, lo=100, hi=600),
        "contrast": _safe_float(contrast, 1.35, lo=1.0, hi=3.0),
        "invert": bool(invert),
        "borderColor": _safe_color(border_color, "#facc15"),
        "radius": "50%" if sh == "circle" else "12px",
        "step": _safe_int(keyboard_step_px, 24, lo=4, hi=120),
    }
    return (
        "(() => {\n"
        f"  const CFG = {_js_json(cfg)};\n"
        "  if (window.__xenoLoupe) { window.__xenoLoupe.toggle(); return; }\n"
        "  let active = true;\n"
        "  let x = Math.round(window.innerWidth / 2);\n"
        "  let y = Math.round(window.innerHeight / 2);\n"
        "  const lens = document.createElement('div');\n"
        "  lens.setAttribute('data-xeno-loupe', '1');\n"
        "  lens.setAttribute('aria-hidden', 'true');\n"
        "  const badge = document.createElement('span');\n"
        "  badge.style.cssText = 'position:absolute;bottom:6px;left:50%;transform:translateX(-50%);background:#0f172a;color:' + CFG.borderColor + ';font:700 11px/1 system-ui,sans-serif;padding:2px 6px;border-radius:999px;';\n"
        "  badge.textContent = CFG.zoom.toFixed(1) + 'x';\n"
        "  lens.appendChild(badge);\n"
        "  function paint() {\n"
        "    const half = Math.round(CFG.diameter / 2);\n"
        "    const filter = 'contrast(' + CFG.contrast + ')' + (CFG.invert ? ' invert(1)' : '');\n"
        "    lens.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483638;display:' + (active ? 'block' : 'none') + ';left:' + (x - half) + 'px;top:' + (y - half) + 'px;width:' + CFG.diameter + 'px;height:' + CFG.diameter + 'px;border-radius:' + CFG.radius + ';border:3px solid ' + CFG.borderColor + ';box-shadow:0 0 0 2px #000,0 12px 32px rgba(0,0,0,0.55);backdrop-filter:' + filter + ' brightness(1.08);background:rgba(255,255,255,0.03);';\n"
        "  }\n"
        "  document.documentElement.appendChild(lens);\n"
        "  paint();\n"
        "  document.addEventListener('mousemove', (ev) => { x = ev.clientX; y = ev.clientY; if (active) paint(); }, { passive: true });\n"
        "  document.addEventListener('keydown', (ev) => {\n"
        "    if (!active) return;\n"
        "    if (ev.key === 'Escape') { active = false; paint(); return; }\n"
        "    if (ev.altKey && ev.key === 'ArrowRight') { x += CFG.step; paint(); }\n"
        "    else if (ev.altKey && ev.key === 'ArrowLeft') { x -= CFG.step; paint(); }\n"
        "    else if (ev.altKey && ev.key === 'ArrowDown') { y += CFG.step; paint(); }\n"
        "    else if (ev.altKey && ev.key === 'ArrowUp') { y -= CFG.step; paint(); }\n"
        "  });\n"
        "  window.__xenoLoupe = {\n"
        "    setActive(flag) { active = !!flag; paint(); },\n"
        "    toggle() { active = !active; paint(); return active; },\n"
        "    setZoom(z) { CFG.zoom = Math.max(1.25, Math.min(8.0, Number(z) || 2.5)); badge.textContent = CFG.zoom.toFixed(1) + 'x'; paint(); }\n"
        "  };\n"
        "})();"
    )


# ---------------------------------------------------------------------------
# #365 export_braille_simplified (Unicode Braille Grade-1)
# ---------------------------------------------------------------------------

_BRAILLE_LETTERS: Dict[str, int] = {
    "a": 0x01, "b": 0x03, "c": 0x09, "d": 0x19, "e": 0x11,
    "f": 0x0B, "g": 0x1B, "h": 0x13, "i": 0x0A, "j": 0x1A,
    "k": 0x05, "l": 0x07, "m": 0x0D, "n": 0x1D, "o": 0x15,
    "p": 0x0F, "q": 0x1F, "r": 0x17, "s": 0x0E, "t": 0x1E,
    "u": 0x25, "v": 0x27, "w": 0x3A, "x": 0x2D, "y": 0x3D,
    "z": 0x35,
}
_BRAILLE_DIGITS: Dict[str, int] = {
    "1": 0x01, "2": 0x03, "3": 0x09, "4": 0x19, "5": 0x11,
    "6": 0x0B, "7": 0x1B, "8": 0x13, "9": 0x0A, "0": 0x1A,
}
_BRAILLE_PUNCT: Dict[str, int] = {
    ".": 0x32, ",": 0x02, ";": 0x06, ":": 0x12, "?": 0x26,
    "!": 0x16, "-": 0x24, "'": 0x04, "(": 0x36, ")": 0x36,
    "/": 0x0C,
}
_BRAILLE_CAP_SIGN = chr(0x2800 + 0x20)
_BRAILLE_NUM_SIGN = chr(0x2800 + 0x3C)
_BRAILLE_ASCII_MAP = (
    " A1B'K2L@CIF/MSP\"E3H9O6R^DJG>NTQ,*5<-U8V.%[$+X!&;:4\\0Z7(_?W]#Y)="
)


def _fold_latin(ch: str) -> str:
    if ord(ch) < 128:
        return ch
    decomposed = unicodedata.normalize("NFKD", ch)
    ascii_only = "".join(c for c in decomposed if ord(c) < 128 and not unicodedata.combining(c))
    return ascii_only if ascii_only else ch


def text_to_braille(text: str) -> str:
    """Convert plain text to Unicode Grade-1 Braille patterns (U+2800..U+283F)."""
    raw = str(text or "")
    out: List[str] = []
    in_number = False
    open_quote = True
    for ch in raw:
        folded = _fold_latin(ch)
        for sub in folded:
            if sub in (" ", "\t"):
                out.append(" ")
                in_number = False
            elif sub in ("\r", "\n"):
                out.append("\n")
                in_number = False
            elif sub in _BRAILLE_DIGITS:
                if not in_number:
                    out.append(_BRAILLE_NUM_SIGN)
                    in_number = True
                out.append(chr(0x2800 + _BRAILLE_DIGITS[sub]))
            elif sub.isalpha() and sub.lower() in _BRAILLE_LETTERS:
                in_number = False
                if sub.isupper():
                    out.append(_BRAILLE_CAP_SIGN)
                out.append(chr(0x2800 + _BRAILLE_LETTERS[sub.lower()]))
            elif sub == '"':
                in_number = False
                out.append(chr(0x2800 + (0x26 if open_quote else 0x34)))
                open_quote = not open_quote
            elif sub in _BRAILLE_PUNCT:
                # Period/comma inside numbers keep numeric context only for separators
                if sub not in (".", ","):
                    in_number = False
                out.append(chr(0x2800 + _BRAILLE_PUNCT[sub]))
            else:
                in_number = False
                out.append(sub)
    return "".join(out)


def _unicode_braille_to_brf(braille_text: str) -> str:
    out: List[str] = []
    for ch in braille_text:
        cp = ord(ch)
        if 0x2800 <= cp <= 0x283F:
            out.append(_BRAILLE_ASCII_MAP[cp - 0x2800])
        else:
            out.append(ch)
    return "".join(out)


def _wrap_braille_lines(text: str, width: int) -> List[str]:
    lines: List[str] = []
    for para in text.split("\n"):
        if not para.strip():
            lines.append("")
            continue
        words = para.split(" ")
        cur = ""
        for word in words:
            if not cur:
                if len(word) <= width:
                    cur = word
                else:
                    for i in range(0, len(word), width):
                        lines.append(word[i : i + width])
                    cur = ""
            elif len(cur) + 1 + len(word) <= width:
                cur = f"{cur} {word}"
            else:
                lines.append(cur)
                if len(word) <= width:
                    cur = word
                else:
                    for i in range(0, len(word), width):
                        lines.append(word[i : i + width])
                    cur = ""
        if cur:
            lines.append(cur)
    return lines


def export_braille_simplified(
    content: Union[str, Mapping[str, Any]],
    *,
    max_line_width: int = 40,
    include_ascii_brf: bool = False,
    include_header: bool = True,
) -> Dict[str, Any]:
    """#365 Export plain text or structured document dict as Grade-1 Unicode Braille."""
    width = _safe_int(max_line_width, 40, lo=16, hi=80)
    title = ""
    segments: List[str] = []
    source_chars = 0

    if isinstance(content, Mapping):
        title = str(content.get("title", "")).strip()
        if title and include_header:
            br_title = text_to_braille(title)
            segments.append(br_title)
            segments.append(chr(0x2800 + 0x24) * min(width, max(8, len(br_title))))
            source_chars += len(title)
        url = str(content.get("url", "")).strip()
        if url and include_header:
            segments.append(text_to_braille(url))
            source_chars += len(url)
        blocks = content.get("blocks") or content.get("sections") or []
        if isinstance(blocks, Sequence) and not isinstance(blocks, (str, bytes)):
            for blk in blocks:
                if isinstance(blk, Mapping):
                    tag = str(blk.get("tag", "p")).lower()
                    txt = str(blk.get("text", "")).strip()
                    if not txt:
                        continue
                    source_chars += len(txt)
                    if tag in ("h1", "h2", "h3"):
                        segments.append("")
                        segments.append(text_to_braille(txt))
                    elif tag in ("li", "item"):
                        segments.append(f"{chr(0x2800 + 0x24)} {text_to_braille(txt)}")
                    else:
                        segments.append(text_to_braille(txt))
                elif blk:
                    s = str(blk).strip()
                    if s:
                        source_chars += len(s)
                        segments.append(text_to_braille(s))
        elif content.get("text"):
            s = str(content["text"])
            source_chars += len(s)
            segments.append(text_to_braille(s))
    else:
        raw = str(content or "")
        source_chars = len(raw)
        segments.append(text_to_braille(raw))

    lines: List[str] = []
    for seg in segments:
        lines.extend(_wrap_braille_lines(seg, width))
    unicode_out = "\n".join(lines)
    cell_count = sum(1 for ch in unicode_out if 0x2800 <= ord(ch) <= 0x28FF)
    result: Dict[str, Any] = {
        "title": title,
        "unicode": unicode_out,
        "lines": lines,
        "line_count": len(lines),
        "cell_count": cell_count,
        "max_line_width": width,
        "source_chars": source_chars,
    }
    if include_ascii_brf:
        result["ascii_brf"] = _unicode_braille_to_brf(unicode_out)
    return result


# ---------------------------------------------------------------------------
# #375 build_tab_mindmap_svg
# ---------------------------------------------------------------------------


def _tab_group_key(tab: Mapping[str, Any], group_by: str) -> str:
    explicit = str(tab.get("group", "")).strip()
    if group_by == "group" and explicit:
        return explicit
    if group_by == "auto" and explicit:
        return explicit
    url = str(tab.get("url", "")).strip()
    if url:
        try:
            host = (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".")
            if host.startswith("www."):
                host = host[4:]
            if host:
                return host
        except ValueError:
            pass
    return explicit or "other"


def build_tab_mindmap_svg(
    tabs: Sequence[Mapping[str, Any]],
    *,
    root_title: str = "Open Tabs",
    width: int = 1200,
    height: int = 760,
    group_by: str = "auto",
) -> str:
    """#375 Build radial two-level tab mind-map SVG (XSS-escaped, zero scripts)."""
    w = _safe_int(width, 1200, lo=320, hi=4096)
    h = _safe_int(height, 760, lo=240, hi=3072)
    cx, cy = w / 2.0, h / 2.0
    grouped: Dict[str, List[Mapping[str, Any]]] = collections.OrderedDict()
    for tab in tabs:
        if not isinstance(tab, Mapping):
            continue
        key = _tab_group_key(tab, group_by)
        grouped.setdefault(key, []).append(tab)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{_esc(root_title)}">',
        f"<title>{_esc(root_title)}</title>",
        '<rect width="100%" height="100%" fill="#0b1120"/>',
    ]

    groups = list(grouped.items())
    n_groups = len(groups)
    g_rx = max(110.0, w * 0.23)
    g_ry = max(90.0, h * 0.24)
    leaf_r = max(85.0, min(w, h) * 0.16)

    for g_idx, (g_name, g_tabs) in enumerate(groups):
        color = _DEFAULT_PALETTE[2 + (g_idx % (len(_DEFAULT_PALETTE) - 2))]
        angle = (2.0 * math.pi * g_idx) / max(1, n_groups) - math.pi / 2.0
        gx = cx + g_rx * math.cos(angle)
        gy = cy + g_ry * math.sin(angle)
        mx = (cx + gx) / 2.0
        parts.append(
            f'<path d="M {cx:.1f} {cy:.1f} Q {mx:.1f} {cy:.1f} {gx:.1f} {gy:.1f}" '
            f'fill="none" stroke="{color}" stroke-width="2.4" stroke-opacity="0.7"/>'
        )
        n_leaves = len(g_tabs)
        spread = min(math.pi * 0.65, max(0.35, 0.28 * max(1, n_leaves - 1)))
        for l_idx, tab in enumerate(g_tabs):
            if n_leaves == 1:
                la = angle
            else:
                la = angle - spread / 2.0 + (spread * l_idx) / (n_leaves - 1)
            lx = max(90.0, min(w - 90.0, gx + leaf_r * math.cos(la)))
            ly = max(28.0, min(h - 28.0, gy + leaf_r * math.sin(la)))
            t_title = str(tab.get("title") or tab.get("url") or "Untitled")
            t_url = str(tab.get("url") or "")
            parts.append(
                f'<line x1="{gx:.1f}" y1="{gy:.1f}" x2="{lx:.1f}" y2="{ly:.1f}" '
                f'stroke="{color}" stroke-width="1.4" stroke-opacity="0.5"/>'
                f'<g><title>{_esc(t_title)} ({_esc(t_url)})</title>'
                f'<rect x="{lx - 76:.1f}" y="{ly - 14:.1f}" width="152" height="28" rx="6" '
                f'fill="#111827" stroke="{color}" stroke-width="1.2"/>'
                f'<text x="{lx:.1f}" y="{ly + 4:.1f}" fill="#e2e8f0" font-size="11" text-anchor="middle" '
                f'font-family="system-ui,sans-serif">{_esc(_truncate(t_title, 22))}</text></g>'
            )
        parts.append(
            f'<g><title>{_esc(g_name)} ({n_leaves} tabs)</title>'
            f'<rect x="{gx - 66:.1f}" y="{gy - 18:.1f}" width="132" height="36" rx="18" '
            f'fill="{color}" fill-opacity="0.22" stroke="{color}" stroke-width="2"/>'
            f'<text x="{gx:.1f}" y="{gy + 4:.1f}" fill="#f8fafc" font-size="12" font-weight="600" '
            f'text-anchor="middle" font-family="system-ui,sans-serif">{_esc(_truncate(g_name, 16))} ({n_leaves})</text></g>'
        )

    parts.append(
        f'<g><rect x="{cx - 78:.1f}" y="{cy - 24:.1f}" width="156" height="48" rx="24" '
        'fill="#1e293b" stroke="#38bdf8" stroke-width="2.6"/>'
        f'<text x="{cx:.1f}" y="{cy + 5:.1f}" fill="#f8fafc" font-size="14" font-weight="700" '
        f'text-anchor="middle" font-family="system-ui,sans-serif">{_esc(_truncate(root_title, 18))}</text></g>'
    )
    parts.append("</svg>")
    return "\n".join(parts)
