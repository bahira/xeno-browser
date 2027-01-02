#!/usr/bin/env python3
"""
XL-Engine P4 Offline Reader (#57).

Loads cached pages from an ``XVMMmapVault`` (verifying SHA-256 integrity via
the vault), extracts metadata and safe escaped text/HTML previews, renders a
deterministic RGBA8 framebuffer via the compiled C99 XL-Engine DLL (with safe
optional CLI subprocess fallback and pure-Python fallback), and emits a
structured payload ready for ``xeno_native_host.py`` integration.
"""

from __future__ import annotations

import ctypes
import hashlib
import html as html_lib
import json
import math
import os
import struct
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from xvm_mmap_vault import XVMMmapVault

MAX_RENDER_DIM = 4096
DEFAULT_CLI_TIMEOUT_S = 10.0
_WIN_SAFE_DLL_MODE = 0x00001100  # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS
_SKIP_TEXT_TAGS = frozenset({"script", "style", "noscript", "head", "svg"})


@dataclass
class OfflineRenderResult:
    """Structured result returned by the P4 offline reader."""

    ok: bool
    url: str
    title: str = ""
    backend: str = "none"
    width: int = 0
    height: int = 0
    visible_boxes: int = 0
    painted_boxes: int = 0
    render_ms: float = 0.0
    sha256: str = ""
    raw_bytes: int = 0
    compressed_bytes: int = 0
    text_summary: str = ""
    safe_html: str = ""
    png_bytes: Optional[bytes] = None
    framebuffer_sha256: str = ""
    xmt1_bytes: Optional[bytes] = None
    meta: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self, include_binary: bool = False) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "ok": self.ok,
            "url": self.url,
            "title": self.title,
            "backend": self.backend,
            "width": self.width,
            "height": self.height,
            "visible_boxes": self.visible_boxes,
            "painted_boxes": self.painted_boxes,
            "render_ms": round(self.render_ms, 3),
            "sha256": self.sha256,
            "raw_bytes": self.raw_bytes,
            "compressed_bytes": self.compressed_bytes,
            "text_summary": self.text_summary,
            "safe_html": self.safe_html,
            "png_size": len(self.png_bytes) if self.png_bytes is not None else 0,
            "xmt1_size": len(self.xmt1_bytes) if self.xmt1_bytes is not None else 0,
            "framebuffer_sha256": self.framebuffer_sha256,
            "meta": dict(self.meta),
            "error": self.error,
        }
        if include_binary:
            payload["png_bytes"] = self.png_bytes
            payload["xmt1_bytes"] = self.xmt1_bytes
        return payload


class _SafeTextExtractor(HTMLParser):
    """Minimal stdlib HTML parser extracting visible text, title, and links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: List[str] = []
        self.text_parts: List[str] = []
        self.links: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        low = tag.lower()
        if low in _SKIP_TEXT_TAGS:
            self._skip_depth += 1
        if low == "title":
            self._in_title = True
        if low == "a" and self._skip_depth == 0:
            for k, v in attrs:
                if k.lower() == "href" and v and len(self.links) < 16:
                    href = v.strip()
                    if href.startswith(("https://", "http://")):
                        self.links.append(href)
                    break

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in _SKIP_TEXT_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        if low == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        if self._skip_depth == 0:
            self.text_parts.append(cleaned)


def _resource_roots() -> List[str]:
    roots: List[str] = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        roots.append(str(meipass))
    roots.append(os.path.dirname(os.path.abspath(__file__)))
    return roots


def _load_kernel_lib(stem: str) -> Optional[ctypes.CDLL]:
    if sys.platform == "win32":
        names = (f"{stem}.dll",)
    elif sys.platform == "darwin":
        names = (f"lib{stem}.dylib",)
    else:
        names = (f"lib{stem}.so",)
    for root in _resource_roots():
        kdir = os.path.join(root, "kernels")
        for name in names:
            path = os.path.join(kdir, name)
            if not os.path.isfile(path):
                continue
            try:
                if sys.platform == "win32":
                    return ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE)
                return ctypes.CDLL(path)
            except OSError:
                continue
    return None


def _bind_layout_lib() -> Optional[ctypes.CDLL]:
    lib = _load_kernel_lib("xl_layout")
    if lib is None or not hasattr(lib, "xl_layout_paint_doc"):
        return None
    lib.xl_layout_paint_doc.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    lib.xl_layout_paint_doc.restype = ctypes.c_int
    if hasattr(lib, "xl_layout_paint_dirty"):
        lib.xl_layout_paint_dirty.argtypes = [
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.xl_layout_paint_dirty.restype = ctypes.c_int
    return lib


def _bind_dom_lib() -> Optional[ctypes.CDLL]:
    lib = _load_kernel_lib("xl_dom")
    if lib is None or not hasattr(lib, "xl_dom_extract_meta"):
        return None
    lib.xl_dom_extract_meta.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_dom_extract_meta.restype = ctypes.c_size_t
    return lib


def _bind_media_lib() -> Optional[ctypes.CDLL]:
    lib = _load_kernel_lib("xeno_media")
    if lib is None or not hasattr(lib, "xeno_media_tiled_bound"):
        return None
    lib.xeno_media_tiled_bound.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
    lib.xeno_media_tiled_bound.restype = ctypes.c_size_t
    lib.xeno_media_pack_tiled_image.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xeno_media_pack_tiled_image.restype = ctypes.c_size_t
    return lib


_LAYOUT_LIB = _bind_layout_lib()
_DOM_LIB = _bind_dom_lib()
_MEDIA_LIB = _bind_media_lib()


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def encode_rgba_png(rgba: bytes, width: int, height: int) -> bytes:
    """Encode a tightly-packed RGBA8 framebuffer into PNG bytes using stdlib zlib."""
    if width <= 0 or height <= 0 or width > MAX_RENDER_DIM or height > MAX_RENDER_DIM:
        raise ValueError(f"Invalid PNG dimensions: {width}x{height}")
    expected = width * height * 4
    if len(rgba) != expected:
        raise ValueError(f"Expected {expected} RGBA bytes, got {len(rgba)}")
    stride = width * 4
    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)
        start = y * stride
        scanlines.extend(rgba[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(scanlines), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _extract_meta_c99(html_bytes: bytes) -> Dict[str, Any]:
    if _DOM_LIB is None or not html_bytes:
        return {}
    out = ctypes.create_string_buffer(8192)
    n = int(_DOM_LIB.xl_dom_extract_meta(html_bytes, len(html_bytes), out, len(out)))
    if n <= 0:
        return {}
    meta: Dict[str, Any] = {}
    links: List[str] = []
    for line in out.raw[:n].decode("utf-8", errors="replace").splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k == "LINK":
            links.append(v)
        else:
            meta[k.lower()] = v
    if links:
        meta["links"] = links
    return meta


def _parse_text_and_links(html_text: str) -> Tuple[str, str, List[str]]:
    parser = _SafeTextExtractor()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        pass
    title = " ".join(parser.title_parts).strip()
    summary = " ".join(parser.text_parts).strip()
    return title, summary[:4000], parser.links


def _build_safe_reader_html(title: str, url: str, text_summary: str, links: List[str]) -> str:
    esc_title = html_lib.escape(title or url or "Offline Page", quote=True)
    esc_url = html_lib.escape(url, quote=True)
    esc_body = html_lib.escape(text_summary or "(No readable text cached.)", quote=True)
    link_items = "".join(
        f'<li><a href="{html_lib.escape(link, quote=True)}">{html_lib.escape(link, quote=True)}</a></li>'
        for link in links[:12]
    )
    links_section = f"<section><h2>Links</h2><ul>{link_items}</ul></section>" if link_items else ""
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:;\">"
        f"<title>{esc_title}</title>"
        "<style>"
        "body{background:#07090f;color:#e8ecf4;padding:20px;}"
        "h1{color:#f2c97d;margin:0 0 8px 0;font-size:28px;}"
        "h2{color:#38bdf8;margin:14px 0 6px 0;font-size:18px;}"
        "p{background:#121722;padding:12px 16px;border:1px solid #2b354a;border-radius:8px;}"
        ".meta{color:#94a3b8;font-size:12px;margin-bottom:12px;}"
        "a{color:#38bdf8;}"
        "</style></head><body>"
        f"<h1>{esc_title}</h1>"
        f'<div class="meta">{esc_url}</div>'
        f"<p>{esc_body}</p>"
        f"{links_section}"
        "</body></html>"
    )


def _decode_vault_payload(raw_bytes: bytes, url: str) -> Tuple[str, bytes, bytes, str, List[str], Dict[str, Any]]:
    """Decode vault record bytes (JSON page object, raw HTML, or plain text)."""
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text:
        return "", b"", b"", "", [], {}

    # JSON record (standard XENO-Browser / XVMPageArena cache schema)
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            title = str(obj.get("title") or "").strip()
            css_text = str(obj.get("css") or "")
            raw_html = obj.get("html")
            meta: Dict[str, Any] = {}
            if isinstance(obj.get("meta"), dict):
                meta.update(obj["meta"])
            links: List[str] = []
            if isinstance(obj.get("links"), list):
                links = [str(item) for item in obj["links"][:16] if isinstance(item, str)]

            if isinstance(raw_html, str) and raw_html.strip():
                p_title, summary, p_links = _parse_text_and_links(raw_html)
                if not title:
                    title = p_title
                if not links:
                    links = p_links
                render_html = raw_html
            else:
                parts: List[str] = []
                blocks = obj.get("blocks")
                if isinstance(blocks, list):
                    for blk in blocks:
                        if isinstance(blk, dict) and blk.get("text"):
                            parts.append(str(blk["text"]))
                        elif isinstance(blk, str) and blk.strip():
                            parts.append(blk.strip())
                if not parts and obj.get("body"):
                    parts.append(str(obj["body"]))
                summary = " ".join(" ".join(parts).split())[:4000]
                render_html = _build_safe_reader_html(title or url, url, summary, links)

            return title or url, render_html.encode("utf-8"), css_text.encode("utf-8"), summary, links, meta

    # Raw HTML cached directly
    if "<" in text and ">" in text:
        p_title, summary, p_links = _parse_text_and_links(text)
        return p_title or url, text.encode("utf-8"), b"", summary, p_links, {}

    # Plain UTF-8 text fallback (strictly HTML-escaped)
    summary = " ".join(text.split())[:4000]
    safe_doc = _build_safe_reader_html(url, url, summary, [])
    return url, safe_doc.encode("utf-8"), b"", summary, [], {}


def _invoke_cli_renderer(
    cli_path: str,
    html_bytes: bytes,
    width: int,
    height: int,
    timeout_s: float = DEFAULT_CLI_TIMEOUT_S,
) -> Optional[Tuple[bytes, int, int]]:
    """Invoke an optional external XL-Engine CLI safely (shell=False, bounded timeout)."""
    if not cli_path or not os.path.isfile(cli_path):
        return None
    cmd = [cli_path, "--width", str(width), "--height", str(height)]
    try:
        proc = subprocess.run(
            cmd,
            input=html_bytes,
            capture_output=True,
            timeout=max(0.5, float(timeout_s)),
            check=False,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    expected = width * height * 4
    if len(proc.stdout) == expected:
        return proc.stdout, 1, 1
    try:
        parsed = json.loads(proc.stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    vis = int(parsed.get("visible_boxes", 0) or 0)
    pnt = int(parsed.get("painted_boxes", 0) or 0)
    return b"", max(0, vis), max(0, pnt)


def _pack_xmt1_optional(rgba: bytes, width: int, height: int) -> Optional[bytes]:
    if _MEDIA_LIB is None or len(rgba) != width * height * 4:
        return None
    bound = int(_MEDIA_LIB.xeno_media_tiled_bound(width, height, 4))
    if bound <= 0:
        return None
    dst = ctypes.create_string_buffer(bound)
    written = int(_MEDIA_LIB.xeno_media_pack_tiled_image(rgba, width, height, 4, dst, bound))
    if written <= 0:
        return None
    return dst.raw[:written]


def list_cached_urls(vault: XVMMmapVault) -> List[str]:
    """Return sorted list of URLs currently indexed in the vault."""
    lock = getattr(vault, "_lock", None)
    if lock is not None:
        with lock:
            return sorted(getattr(vault, "_index", {}).keys())
    return sorted(getattr(vault, "_index", {}).keys())


def render_offline_page(
    vault: XVMMmapVault,
    url: str,
    *,
    width: int = 800,
    height: int = 600,
    scroll_y: float = 0.0,
    emit_png: bool = True,
    pack_xmt1: bool = False,
    cli_path: Optional[str] = None,
    prefer_cli: bool = False,
    use_native: bool = True,
) -> OfflineRenderResult:
    """Load a cached page from ``vault`` and render it via XL-Engine P4."""
    clean_url = (url or "").strip()
    if not clean_url:
        return OfflineRenderResult(ok=False, url="", error="empty_url")

    w = max(1, min(MAX_RENDER_DIM, int(width)))
    h = max(1, min(MAX_RENDER_DIM, int(height)))
    sy = float(scroll_y) if math.isfinite(scroll_y) else 0.0

    t0 = time.perf_counter()
    try:
        entry = vault.get(clean_url)
    except Exception as exc:
        return OfflineRenderResult(ok=False, url=clean_url, error=f"vault_error:{exc}")

    if entry is None:
        return OfflineRenderResult(ok=False, url=clean_url, error="not_found")

    raw_bytes, comp_blob, raw_len, sha_hex = entry
    if not raw_bytes:
        return OfflineRenderResult(
            ok=False,
            url=clean_url,
            sha256=sha_hex,
            raw_bytes=raw_len,
            compressed_bytes=len(comp_blob),
            error="empty_payload",
        )

    title, html_bytes, css_bytes, summary, links, meta = _decode_vault_payload(raw_bytes, clean_url)
    if not html_bytes:
        return OfflineRenderResult(
            ok=False,
            url=clean_url,
            sha256=sha_hex,
            raw_bytes=raw_len,
            compressed_bytes=len(comp_blob),
            error="empty_content",
        )

    c_meta = _extract_meta_c99(html_bytes) if use_native else {}
    merged_meta: Dict[str, Any] = dict(c_meta)
    merged_meta.update(meta)
    if links and "links" not in merged_meta:
        merged_meta["links"] = links

    safe_html = _build_safe_reader_html(title, clean_url, summary, links)

    backend = "python-fallback"
    fb_bytes = b""
    visible_boxes = 0
    painted_boxes = 0

    def _try_native() -> bool:
        nonlocal backend, fb_bytes, visible_boxes, painted_boxes
        if not use_native or _LAYOUT_LIB is None:
            return False
        fb = ctypes.create_string_buffer(w * h * 4)
        vis_c = ctypes.c_size_t(0)
        painted = int(
            _LAYOUT_LIB.xl_layout_paint_doc(
                html_bytes,
                len(html_bytes),
                css_bytes if css_bytes else None,
                len(css_bytes),
                fb,
                w,
                h,
                sy,
                ctypes.byref(vis_c),
            )
        )
        backend = "xl-c99"
        fb_bytes = fb.raw
        visible_boxes = int(vis_c.value)
        painted_boxes = painted
        return True

    def _try_cli() -> bool:
        nonlocal backend, fb_bytes, visible_boxes, painted_boxes
        if not cli_path:
            return False
        cli_res = _invoke_cli_renderer(cli_path, html_bytes, w, h)
        if cli_res is None:
            return False
        cli_fb, cli_vis, cli_pnt = cli_res
        backend = "xl-cli"
        fb_bytes = cli_fb
        visible_boxes = cli_vis
        painted_boxes = cli_pnt
        return True

    rendered = False
    if prefer_cli:
        rendered = _try_cli() or _try_native()
    else:
        rendered = _try_native() or _try_cli()

    if not rendered:
        # Pure-Python safe fallback: no native DLL/CLI required
        visible_boxes = 1 if summary else 0
        painted_boxes = 0
        if emit_png:
            fb_bytes = b"\x07\x09\x0f\xff" * (w * h)

    png_bytes: Optional[bytes] = None
    xmt1_bytes: Optional[bytes] = None
    fb_sha = ""
    if fb_bytes and len(fb_bytes) == w * h * 4:
        fb_sha = hashlib.sha256(fb_bytes).hexdigest()
        if emit_png:
            png_bytes = encode_rgba_png(fb_bytes, w, h)
        if pack_xmt1:
            xmt1_bytes = _pack_xmt1_optional(fb_bytes, w, h)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return OfflineRenderResult(
        ok=True,
        url=clean_url,
        title=title,
        backend=backend,
        width=w,
        height=h,
        visible_boxes=visible_boxes,
        painted_boxes=painted_boxes,
        render_ms=elapsed_ms,
        sha256=sha_hex,
        raw_bytes=raw_len,
        compressed_bytes=len(comp_blob),
        text_summary=summary,
        safe_html=safe_html,
        png_bytes=png_bytes,
        framebuffer_sha256=fb_sha,
        xmt1_bytes=xmt1_bytes,
        meta=merged_meta,
        error=None,
    )


class OfflineReader:
    """Reusable P4 offline reader bound to an ``XVMMmapVault``."""

    def __init__(self, vault_or_path: XVMMmapVault | str, *, cli_path: Optional[str] = None) -> None:
        self._owns_vault = isinstance(vault_or_path, str)
        self.vault = XVMMmapVault(vault_or_path) if isinstance(vault_or_path, str) else vault_or_path
        self.cli_path = cli_path

    def list_urls(self) -> List[str]:
        return list_cached_urls(self.vault)

    def render(
        self,
        url: str,
        *,
        width: int = 800,
        height: int = 600,
        scroll_y: float = 0.0,
        emit_png: bool = True,
        pack_xmt1: bool = False,
        prefer_cli: bool = False,
        use_native: bool = True,
    ) -> OfflineRenderResult:
        return render_offline_page(
            self.vault,
            url,
            width=width,
            height=height,
            scroll_y=scroll_y,
            emit_png=emit_png,
            pack_xmt1=pack_xmt1,
            cli_path=self.cli_path,
            prefer_cli=prefer_cli,
            use_native=use_native,
        )

    def close(self) -> None:
        if self._owns_vault:
            self.vault.close()
