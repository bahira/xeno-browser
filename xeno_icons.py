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
import ipaddress
import os
import socket
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from typing import Callable, Dict, Optional, Tuple

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except Exception:
    HAS_PIL = False

MAX_FAVICON_PIXELS = 16_777_216
if HAS_PIL:
    _cur_max_pixels = getattr(Image, "MAX_IMAGE_PIXELS", None)
    if _cur_max_pixels is None or _cur_max_pixels > MAX_FAVICON_PIXELS:
        Image.MAX_IMAGE_PIXELS = MAX_FAVICON_PIXELS

RGB = Tuple[int, int, int]

COLOR_BRASS: RGB = (242, 201, 125)
COLOR_CYAN: RGB = (56, 189, 248)
COLOR_EMERALD: RGB = (52, 211, 153)
COLOR_TEXT: RGB = (243, 239, 230)
COLOR_MUTED: RGB = (148, 163, 184)
COLOR_AMBER: RGB = (251, 191, 36)

NEGATIVE_CACHE_TTL_SEC = 300.0
_ICON_LOCK = threading.RLock()
_ICON_CACHE: Dict[Tuple[str, int, RGB], bytes] = {}


def render_vector_icon_png(name: str, size: int = 20, color: RGB = COLOR_TEXT) -> Optional[bytes]:
    """Render a 2x-supersampled anti-aliased vector icon as RGBA PNG bytes."""
    if not HAS_PIL:
        return None
    size = max(12, min(64, int(size)))
    key = (name, size, color)
    with _ICON_LOCK:
        cached = _ICON_CACHE.get(key)
        if cached is not None:
            return cached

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
    with _ICON_LOCK:
        _ICON_CACHE[key] = data
    return data


def _is_valid_png(data: bytes) -> bool:
    if not data or data[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    if not HAS_PIL:
        return True
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width < 4 or im.height < 4 or im.width * im.height > MAX_FAVICON_PIXELS:
                return False
            im.load()
            return im.format == "PNG"
    except Exception:
        return False


def _atomic_write_bytes(path: str, data: bytes) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".fav-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _normalize_image_bytes_to_png(raw: bytes, size: int) -> Optional[bytes]:
    if not HAS_PIL or not raw:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            if opened.width < 4 or opened.height < 4 or opened.width * opened.height > MAX_FAVICON_PIXELS:
                return None
            opened.load()
            im = opened.convert("RGBA")
        im = im.resize((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        data = buf.getvalue()
        return data if _is_valid_png(data) else None
    except Exception:
        return None


def _is_forbidden_ip_obj(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if str(ip_obj) == "169.254.169.254":
        return True
    return bool(
        ip_obj.is_loopback
        or ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _origin_without_userinfo(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url or "")
    except ValueError:
        return ""
    scheme = (parsed.scheme or "https").lower()
    if scheme not in ("http", "https"):
        return ""
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return ""
    try:
        port = parsed.port
    except ValueError:
        return ""
    fmt_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        return f"{scheme}://{fmt_host}"
    return f"{scheme}://{fmt_host}:{port}"


def _is_safe_favicon_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    u = url.strip()
    if not u:
        return False
    try:
        from xeno_browser import is_safe_http_url
        if not is_safe_http_url(u):
            return False
    except Exception:
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in u):
            return False
    try:
        parsed = urllib.parse.urlparse(u)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host:
        return False
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".onion")):
        return False
    # Reject standard and legacy IPv4 encodings (decimal/octal/hex/short forms) if forbidden.
    try:
        if _is_forbidden_ip_obj(ipaddress.ip_address(host)):
            return False
        return True
    except ValueError:
        pass
    try:
        packed = socket.inet_aton(host)
        if _is_forbidden_ip_obj(ipaddress.IPv4Address(packed)):
            return False
    except OSError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme.lower() == "https" else 80), type=socket.SOCK_STREAM)
    except OSError:
        return True
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip_str = str(sockaddr[0]).split("%", 1)[0]
        try:
            if _is_forbidden_ip_obj(ipaddress.ip_address(ip_str)):
                return False
        except ValueError:
            return False
    return True


def _open_favicon_url(
    req: urllib.request.Request,
    timeout: float,
    validator: Callable[[str], bool],
):
    if getattr(urllib.request.urlopen, "__module__", "") != "urllib.request":
        return urllib.request.urlopen(req, timeout=timeout)

    class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req_in, fp, code, msg, headers, newurl):
            abs_url = urllib.parse.urljoin(req_in.full_url, newurl)
            if not validator(abs_url):
                raise urllib.error.URLError(f"Blocked unsafe favicon redirect: {abs_url}")
            return super().redirect_request(req_in, fp, code, msg, headers, abs_url)

    opener = urllib.request.build_opener(_SafeRedirectHandler())
    return opener.open(req, timeout=timeout)


class FaviconStore:
    """Thread-safe disk + memory cache for crisp website favicons."""

    def __init__(self, cache_dir: str, negative_ttl_sec: float = NEGATIVE_CACHE_TTL_SEC) -> None:
        self.cache_dir = cache_dir
        os.makedirs(self.cache_dir, exist_ok=True)
        self._lock = threading.RLock()
        self._mem: Dict[Tuple[str, int], bytes] = {}
        self._neg: Dict[Tuple[str, int], float] = {}
        self._negative_ttl_sec = max(0.0, float(negative_ttl_sec))

    @staticmethod
    def _host_key(url: str) -> str:
        try:
            parsed = urllib.parse.urlparse(url or "")
            return (parsed.hostname or "").rstrip(".").lower()
        except ValueError:
            return ""

    def get_favicon_png(
        self,
        url: str,
        favicon_uri: str = "",
        size: int = 20,
        timeout: float = 3.5,
        *,
        allow_google_s2: bool = True,
        allow_disk_cache: bool = True,
        url_validator: Optional[Callable[[str], bool]] = None,
        skip_fetch: bool = False,
    ) -> Optional[bytes]:
        size = max(12, min(64, int(size)))
        host = self._host_key(url)
        if not host or host in ("127.0.0.1", "localhost", "::1") or host.endswith((".localhost", ".local", ".onion")):
            return render_vector_icon_png("xeno_logo", size=size, color=COLOR_BRASS)

        mem_key = (host, size)
        now = time.monotonic()
        if allow_disk_cache:
            with self._lock:
                cached = self._mem.get(mem_key)
                if cached is not None:
                    return cached
                neg_exp = self._neg.get(mem_key)
                if neg_exp is not None:
                    if now < neg_exp:
                        return render_vector_icon_png("xeno_logo", size=size, color=COLOR_CYAN)
                    self._neg.pop(mem_key, None)

        fname = hashlib.sha1(f"{host}:{size}".encode("utf-8")).hexdigest()[:16] + ".png"
        disk_path = os.path.join(self.cache_dir, fname)
        if allow_disk_cache and os.path.isfile(disk_path):
            try:
                with open(disk_path, "rb") as fh:
                    data = fh.read()
                if _is_valid_png(data):
                    with self._lock:
                        self._mem[mem_key] = data
                    return data
                try:
                    os.unlink(disk_path)
                except OSError:
                    pass
            except Exception:
                pass

        if skip_fetch:
            return render_vector_icon_png("xeno_logo", size=size, color=COLOR_CYAN)

        def _is_allowed(cand_url: str) -> bool:
            if not _is_safe_favicon_url(cand_url):
                return False
            if url_validator is not None:
                try:
                    if not bool(url_validator(cand_url)):
                        return False
                except Exception:
                    return False
            return True

        # Candidate URLs: live WebView2 FaviconUri -> optional Google high-res S2 -> origin /favicon.ico (userinfo stripped)
        origin = _origin_without_userinfo(url)
        candidates = []
        if favicon_uri and favicon_uri.startswith(("http://", "https://")):
            candidates.append(favicon_uri)
        if allow_google_s2:
            candidates.append(f"https://www.google.com/s2/favicons?domain={urllib.parse.quote(host)}&sz=64")
        if origin:
            candidates.append(f"{origin}/favicon.ico")

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"}
        for cand in candidates:
            if not _is_allowed(cand):
                continue
            try:
                req = urllib.request.Request(cand, headers=headers)
                with _open_favicon_url(req, timeout=timeout, validator=_is_allowed) as resp:
                    final_url = getattr(resp, "geturl", lambda: cand)()
                    if isinstance(final_url, str) and final_url and final_url != cand and not _is_allowed(final_url):
                        continue
                    raw = resp.read(256 * 1024)
                png = _normalize_image_bytes_to_png(raw, size=size)
                if png:
                    if allow_disk_cache:
                        with self._lock:
                            self._mem[mem_key] = png
                            self._neg.pop(mem_key, None)
                        try:
                            _atomic_write_bytes(disk_path, png)
                        except Exception:
                            pass
                    return png
            except Exception:
                continue

        if allow_disk_cache and self._negative_ttl_sec > 0.0:
            with self._lock:
                self._neg[mem_key] = time.monotonic() + self._negative_ttl_sec
        return render_vector_icon_png("xeno_logo", size=size, color=COLOR_CYAN)
