#!/usr/bin/env python3
"""
XENO-Browser v6.5 — Crisp Supersampled HiDPI Vector Icons & Live Favicon Cache.

Replaces blurry/monochrome WinForms emoji glyphs with 2x-supersampled LANCZOS
anti-aliased vector PNG icons, and fetches/caches real website favicons
(.ico, .png, .webp, .jpg) normalized to crisp RGBA PNGs for tabs & bookmarks.
"""

from __future__ import annotations

import hashlib
import io
import os
import urllib.parse
import urllib.request
from typing import Dict, Optional, Tuple

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except Exception:
    HAS_PIL = False

RGB = Tuple[int, int, int]

COLOR_BRASS: RGB = (242, 201, 125)
COLOR_CYAN: RGB = (56, 189, 248)
COLOR_EMERALD: RGB = (52, 211, 153)
COLOR_TEXT: RGB = (243, 239, 230)
COLOR_MUTED: RGB = (148, 163, 184)
COLOR_AMBER: RGB = (251, 191, 36)

_ICON_CACHE: Dict[Tuple[str, int, RGB], bytes] = {}


def render_vector_icon_png(name: str, size: int = 20, color: RGB = COLOR_TEXT) -> Optional[bytes]:
    """Render a 2x-supersampled anti-aliased vector icon as RGBA PNG bytes."""
    if not HAS_PIL:
        return None
    size = max(12, min(64, int(size)))
    key = (name, size, color)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]

    s = size * 2  # 2x supersampling for silky anti-aliasing
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = (*color, 255)
    w = max(2, s // 11)
    m = s // 6  # margin

    if name == "sidebar":
        d.rounded_rectangle([m, m, s - m, s - m], radius=s // 10, outline=col, width=w)
        split_x = m + (s - 2 * m) // 3
        d.line([(split_x, m), (split_x, s - m)], fill=col, width=w)
    elif name == "back":
        d.line([(s - m - s // 8, m + s // 10), (m + s // 8, s // 2), (s - m - s // 8, s - m - s // 10)], fill=col, width=w + 1, joint="curve")
    elif name == "fwd":
        d.line([(m + s // 8, m + s // 10), (s - m - s // 8, s // 2), (m + s // 8, s - m - s // 10)], fill=col, width=w + 1, joint="curve")
    elif name == "reload":
        d.arc([m, m, s - m, s - m], start=35, end=325, fill=col, width=w)
        # Arrow head
        ax, ay = s - m - s // 10, m + s // 4
        d.polygon([(ax + w * 2, ay - w), (ax + w * 2, ay + w * 2), (ax - w, ay + w)], fill=col)
    elif name == "lock":
        d.arc([m + s // 7, m, s - m - s // 7, s // 2 + s // 10], start=180, end=0, fill=col, width=w)
        d.rounded_rectangle([m + s // 14, s // 2 - s // 14, s - m - s // 14, s - m], radius=s // 12, fill=col)
    elif name == "warn":
        d.polygon([(s // 2, m), (s - m, s - m), (m, s - m)], outline=col, width=w)
        d.line([(s // 2, m + s // 4), (s // 2, s - m - s // 5)], fill=col, width=w)
    elif name == "star":
        import math
        pts = []
        cx, cy = s / 2.0, s / 2.0
        r_out, r_in = (s / 2.0) - m * 0.7, (s / 2.0 - m * 0.7) * 0.44
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = r_out if i % 2 == 0 else r_in
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        d.polygon(pts, fill=col)
    elif name == "cmdk":
        # Magnifying glass
        r = s // 3
        d.ellipse([m, m, m + 2 * r, m + 2 * r], outline=col, width=w)
        d.line([(m + int(r * 1.7), m + int(r * 1.7)), (s - m, s - m)], fill=col, width=w + 1)
    elif name == "shield":
        pts = [(s // 2, m), (s - m, m + s // 7), (s - m - s // 12, s // 2 + s // 8), (s // 2, s - m), (m + s // 12, s // 2 + s // 8), (m, m + s // 7)]
        d.polygon(pts, outline=col, width=w)
        # Checkmark inside shield
        d.line([(s // 2 - s // 7, s // 2), (s // 2 - s // 20, s // 2 + s // 9), (s // 2 + s // 6, s // 2 - s // 9)], fill=col, width=w)
    elif name == "split":
        d.rounded_rectangle([m, m, s - m, s - m], radius=s // 10, outline=col, width=w)
        d.line([(s // 2, m), (s // 2, s - m)], fill=col, width=w)
    elif name == "pip":
        d.rounded_rectangle([m, m, s - m, s - m], radius=s // 10, outline=col, width=w)
        d.rounded_rectangle([s // 2, s // 2, s - m - w, s - m - w], radius=s // 16, fill=col)
    elif name == "bolt":
        pts = [(s // 2 + s // 14, m), (m + s // 10, s // 2 + s // 20), (s // 2, s // 2 + s // 20), (s // 2 - s // 14, s - m), (s - m - s // 10, s // 2 - s // 20), (s // 2, s // 2 - s // 20)]
        d.polygon(pts, fill=col)
    elif name == "sleep":
        # Crescent moon
        d.ellipse([m, m, s - m, s - m], fill=col)
        d.ellipse([m + s // 4, m - s // 12, s - m + s // 4, s - m - s // 12], fill=(0, 0, 0, 0))
    elif name == "hub":
        # Hexagon / gear core
        import math
        cx, cy, r = s / 2.0, s / 2.0, s / 2.0 - m
        pts = [(cx + r * math.cos(math.radians(i * 60 - 30)), cy + r * math.sin(math.radians(i * 60 - 30))) for i in range(6)]
        d.polygon(pts, outline=col, width=w)
        r2 = r * 0.35
        d.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=col)
    elif name == "music":
        d.ellipse([m, s - m - s // 4, m + s // 3, s - m], fill=col)
        d.line([(m + s // 3 - w // 2, s - m - s // 8), (m + s // 3 - w // 2, m + s // 10), (s - m, m)], fill=col, width=w)
    elif name == "plus":
        d.line([(s // 2, m), (s // 2, s - m)], fill=col, width=w + 1)
        d.line([(m, s // 2), (s - m, s // 2)], fill=col, width=w + 1)
    elif name == "ws_perso":
        # House
        d.polygon([(s // 2, m), (s - m, s // 2), (m, s // 2)], outline=col, width=w)
        d.rectangle([m + s // 10, s // 2, s - m - s // 10, s - m], outline=col, width=w)
    elif name == "ws_travail":
        # Briefcase
        d.rounded_rectangle([m, m + s // 6, s - m, s - m], radius=s // 12, outline=col, width=w)
        d.rectangle([s // 2 - s // 7, m, s // 2 + s // 7, m + s // 6], outline=col, width=w)
    elif name == "ws_dev":
        # Code brackets < >
        d.line([(s // 2 - s // 10, m + s // 8), (m, s // 2), (s // 2 - s // 10, s - m - s // 8)], fill=col, width=w)
        d.line([(s // 2 + s // 10, m + s // 8), (s - m, s // 2), (s // 2 + s // 10, s - m - s // 8)], fill=col, width=w)
    else:  # xeno_logo / default diamond emblem
        import math
        cx, cy, r = s / 2.0, s / 2.0, s / 2.0 - m * 0.7
        pts = [(cx + r * math.cos(math.radians(i * 60 - 30)), cy + r * math.sin(math.radians(i * 60 - 30))) for i in range(6)]
        d.polygon(pts, fill=(22, 26, 36, 255), outline=(*COLOR_BRASS, 255), width=w)
        # X inside hexagon
        ir = r * 0.48
        d.line([(cx - ir, cy - ir), (cx + ir, cy + ir)], fill=(*COLOR_CYAN, 255), width=w)
        d.line([(cx + ir, cy - ir), (cx - ir, cy + ir)], fill=(*COLOR_BRASS, 255), width=w)

    out_img = img.resize((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out_img.save(buf, format="PNG")
    data = buf.getvalue()
    _ICON_CACHE[key] = data
    return data


def _normalize_image_bytes_to_png(raw: bytes, size: int) -> Optional[bytes]:
    if not HAS_PIL or not raw:
        return None
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        if im.width < 4 or im.height < 4:
            return None
        im = im.resize((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


class FaviconStore:
    """Thread-safe disk + memory cache for crisp website favicons."""

    def __init__(self, cache_dir: str) -> None:
        self.cache_dir = cache_dir
        os.makedirs(self.cache_dir, exist_ok=True)
        self._mem: Dict[Tuple[str, int], bytes] = {}

    @staticmethod
    def _host_key(url: str) -> str:
        parsed = urllib.parse.urlparse(url or "")
        return (parsed.hostname or "").lower()

    def get_favicon_png(self, url: str, favicon_uri: str = "", size: int = 20, timeout: float = 3.5) -> Optional[bytes]:
        host = self._host_key(url)
        if not host or host in ("127.0.0.1", "localhost"):
            return render_vector_icon_png("xeno_logo", size=size, color=COLOR_BRASS)

        mem_key = (host, size)
        if mem_key in self._mem:
            return self._mem[mem_key]

        fname = hashlib.sha1(f"{host}:{size}".encode("utf-8")).hexdigest()[:16] + ".png"
        disk_path = os.path.join(self.cache_dir, fname)
        if os.path.isfile(disk_path):
            try:
                with open(disk_path, "rb") as fh:
                    data = fh.read()
                if data[:8] == b"\x89PNG\r\n\x1a\n":
                    self._mem[mem_key] = data
                    return data
            except Exception:
                pass

        # Candidate URLs: live WebView2 FaviconUri -> Google high-res S2 -> origin /favicon.ico
        parsed = urllib.parse.urlparse(url)
        origin = f"{parsed.scheme or 'https'}://{parsed.netloc}"
        candidates = []
        if favicon_uri and favicon_uri.startswith(("http://", "https://")):
            candidates.append(favicon_uri)
        candidates.append(f"https://www.google.com/s2/favicons?domain={urllib.parse.quote(host)}&sz=64")
        candidates.append(f"{origin}/favicon.ico")

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"}
        for cand in candidates:
            try:
                req = urllib.request.Request(cand, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read(256 * 1024)
                png = _normalize_image_bytes_to_png(raw, size=size)
                if png:
                    self._mem[mem_key] = png
                    try:
                        with open(disk_path, "wb") as fh:
                            fh.write(png)
                    except Exception:
                        pass
                    return png
            except Exception:
                continue

        return render_vector_icon_png("xeno_logo", size=size, color=COLOR_CYAN)
