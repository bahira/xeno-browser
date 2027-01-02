"""P6 Visual Regression & Determinism Diff Harness for XL-Engine C99 renderer.

Renders a 5-page HTML/CSS corpus via kernels/xl_layout.dll into RGBA8
framebuffers, saves PNG (pure-stdlib zlib) and optional XMG2 snapshots (via
kernels/xeno_media.dll when available), reports SHA-256 digests, non-background
pixel coverage, and render latency in ms, and asserts byte-for-byte determinism
across two independent runs per page.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import struct
import sys
import tempfile
import time
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WIN_SAFE_DLL_MODE = 0x00001100

CORPUS: list[tuple[str, bytes, bytes]] = [
    (
        "index.html",
        (
            b"<html><head><title>XENO Obsidian Index</title>"
            b"<style>"
            b"body { background: #07090f; color: #e8ecf4; padding: 24px; }"
            b"h1 { color: #f2c97d; font-size: 32px; margin: 0 0 12px 0; }"
            b"p { background: #121722; padding: 12px 16px; border: 1px solid #2b354a;"
            b" border-radius: 8px; margin-bottom: 12px; }"
            b"a { color: #38bdf8; padding: 4px 8px; border-radius: 4px; }"
            b"</style></head>"
            b"<body>"
            b"<h1>XENO-Browser v8.0</h1>"
            b"<p>Zero-dependency ISO C99 XL-Engine rendering real bitmap glyphs, "
            b"CSS custom properties, flexbox, rounded rects &amp; borders.</p>"
            b"<div><a href='https://example.com'>Docs</a> <a href='https://example.com'>Bench</a></div>"
            b"</body></html>"
        ),
        b"",
    ),
    (
        "flex_cards.html",
        (
            b"<html><head><style>"
            b"body { background: #090c14; padding: 20px; }"
            b".grid { display: flex; flex-direction: row; gap: 16px; justify-content: space-between; margin-bottom: 18px; }"
            b".col { display: flex; flex-direction: column; gap: 10px; width: 320px; }"
            b".card { background: #141b2a; border: 2px solid #f2c97d; border-radius: 12px; padding: 14px; width: 280px; box-sizing: border-box; }"
            b".card h2 { color: #f2c97d; margin: 0 0 6px 0; font-size: 20px; }"
            b".card p { color: #cbd5e1; margin: 0; }"
            b"</style></head><body>"
            b"<div class='grid'>"
            b"<div class='card'><h2>DOM</h2><p>Iterative bounded parser</p></div>"
            b"<div class='card'><h2>CSS</h2><p>Specificity &amp; vars</p></div>"
            b"<div class='card'><h2>Paint</h2><p>Bitmap font &amp; spans</p></div>"
            b"</div>"
            b"<div class='col'>"
            b"<div class='card'><h2>Row A</h2><p>Column flex stack item 1</p></div>"
            b"<div class='card'><h2>Row B</h2><p>Column flex stack item 2</p></div>"
            b"</div></body></html>"
        ),
        b"",
    ),
    (
        "css_vars_dark.html",
        (
            b"<html><body>"
            b"<div class='panel'><h1>Telemetry Dashboard</h1>"
            b"<p class='metric' style='color: var(--ok, #34d399);'>Latency: 1.2 ms</p>"
            b"<p class='metric' style='color: var(--warn, #f59e0b);'>Memory: 42 MB</p>"
            b"<p class='metric' style='color: var(--missing, rgba(56, 189, 248, 0.95));'>Fallback OK</p>"
            b"</div></body></html>"
        ),
        (
            b":root { --bg: #0a0d16; --surface: rgba(20, 28, 44, 0.95); --accent: #f2c97d; --ok: #34d399; }"
            b"body { background: var(--bg); padding: 1.5rem; }"
            b".panel { background: var(--surface); border: 1px solid var(--accent); border-radius: 14px; padding: 1rem 1.5rem; }"
            b"h1 { color: var(--accent); margin: 0 0 12px 0; }"
            b".metric { background: rgba(10, 14, 24, 0.85); padding: 10px 14px; margin: 8px 0; border-radius: 6px; }"
        ),
    ),
    (
        "margin_collapse.html",
        (
            b"<html><head><style>"
            b"body { background: #0b0e14; padding: 20px; }"
            b"article { background: #121722; padding: 12px 16px; border: 1px solid #263044; border-radius: 8px; }"
            b"h2 { margin: 16px 0 24px 0; color: #f2c97d; }"
            b"p { margin: 12px 0 18px 0; color: #e2e8f0; background: #1a2233; padding: 8px 12px; }"
            b"blockquote { margin: 20px 0 10px 0; padding: 10px 14px; background: #0e1420; border: 2px solid #38bdf8; color: #bae6fd; }"
            b"</style></head><body><article>"
            b"<h2>Margin Collapse Article</h2>"
            b"<p>First paragraph with mb=18px colliding against next mt=20px.</p>"
            b"<blockquote>Quoted section verifying CSS 2.1 vertical margin collapsing.</blockquote>"
            b"<p>Closing paragraph inside article container.</p>"
            b"</article></body></html>"
        ),
        b"",
    ),
    (
        "inline_table.html",
        (
            b"<html><body style='background: #080b12; padding: 16px;'>"
            b"<div style='display: flex; flex-direction: row; gap: 4px; margin-bottom: 4px;'>"
            b"<div style='width: 180px; padding: 8px 12px; background: #1f2937; border: 1px solid #f2c97d; color: #f2c97d; box-sizing: border-box;'>Engine</div>"
            b"<div style='width: 180px; padding: 8px 12px; background: #1f2937; border: 1px solid #f2c97d; color: #f2c97d; box-sizing: border-box;'>Language</div>"
            b"<div style='width: 240px; padding: 8px 12px; background: #1f2937; border: 1px solid #f2c97d; color: #f2c97d; box-sizing: border-box;'>Status</div>"
            b"</div>"
            b"<div style='display: flex; flex-direction: row; gap: 4px; margin-bottom: 4px;'>"
            b"<div style='width: 180px; padding: 8px 12px; background: #111827; border: 1px solid #374151; color: #e5e7eb; box-sizing: border-box;'>XL-DOM</div>"
            b"<div style='width: 180px; padding: 8px 12px; background: #111827; border: 1px solid #374151; color: #e5e7eb; box-sizing: border-box;'>ISO C99</div>"
            b"<div style='width: 240px; padding: 8px 12px; background: #111827; border: 1px solid #374151; color: #34d399; box-sizing: border-box;'>Active</div>"
            b"</div>"
            b"<div style='display: flex; flex-direction: row; gap: 4px;'>"
            b"<div style='width: 180px; padding: 8px 12px; background: #111827; border: 1px solid #374151; color: #e5e7eb; box-sizing: border-box;'>XL-Paint</div>"
            b"<div style='width: 180px; padding: 8px 12px; background: #111827; border: 1px solid #374151; color: #e5e7eb; box-sizing: border-box;'>ISO C99</div>"
            b"<div style='width: 240px; padding: 8px 12px; background: #111827; border: 1px solid #374151; color: #38bdf8; box-sizing: border-box;'>Glyphs + RR</div>"
            b"</div>"
            b"</body></html>"
        ),
        b"",
    ),
]


def _load_cdll(stem: str) -> ctypes.CDLL | None:
    kdir = os.path.join(ROOT, "kernels")
    for fname in (f"{stem}.dll", f"lib{stem}.so", f"lib{stem}.dylib"):
        path = os.path.join(kdir, fname)
        if not os.path.isfile(path):
            continue
        if sys.platform == "win32":
            return ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE)
        return ctypes.CDLL(path)
    return None


def _load_layout_lib() -> ctypes.CDLL:
    lib = _load_cdll("xl_layout")
    if lib is None:
        raise RuntimeError("Native xl_layout library not found in kernels/")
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
    return lib


def _load_media_lib() -> ctypes.CDLL | None:
    lib = _load_cdll("xeno_media")
    if lib is None:
        return None
    lib.xeno_media_image_bound.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
    lib.xeno_media_image_bound.restype = ctypes.c_size_t
    lib.xeno_media_pack_image.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xeno_media_pack_image.restype = ctypes.c_size_t
    return lib


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def _encode_png_rgba(fb: bytes, w: int, h: int) -> bytes:
    stride = w * 4
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        start = y * stride
        rows.extend(fb[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _non_bg_coverage(fb: bytes) -> float:
    total = len(fb) // 4
    if total == 0:
        return 0.0
    bg_r, bg_g, bg_b, bg_a = fb[0], fb[1], fb[2], fb[3]
    non_bg = 0
    for i in range(0, len(fb), 4):
        if fb[i] != bg_r or fb[i + 1] != bg_g or fb[i + 2] != bg_b or fb[i + 3] != bg_a:
            non_bg += 1
    return (non_bg / total) * 100.0


def _render_once(
    lib: ctypes.CDLL,
    html: bytes,
    css: bytes,
    width: int,
    height: int,
) -> tuple[bytes, int, int, float]:
    fb = ctypes.create_string_buffer(width * height * 4)
    vis = ctypes.c_size_t(0)
    t0 = time.perf_counter()
    painted = int(
        lib.xl_layout_paint_doc(
            html,
            len(html),
            css if css else None,
            len(css),
            fb,
            width,
            height,
            0.0,
            ctypes.byref(vis),
        )
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return fb.raw, painted, int(vis.value), elapsed_ms


def run_harness(out_dir: str, width: int, height: int) -> int:
    lib = _load_layout_lib()
    media_lib = _load_media_lib()
    os.makedirs(out_dir, exist_ok=True)

    print(f"XL-Diff Harness | viewport={width}x{height} | out_dir={out_dir}")
    print(f"{'PAGE':<22} {'BOXES':>6} {'VIS':>5} {'COV%':>7} {'MS':>8} {'DET':>5}  SHA256")

    failures = 0
    for name, html, css in CORPUS:
        raw1, painted1, vis1, ms1 = _render_once(lib, html, css, width, height)
        raw2, painted2, vis2, _ = _render_once(lib, html, css, width, height)

        sha1 = hashlib.sha256(raw1).hexdigest()
        sha2 = hashlib.sha256(raw2).hexdigest()
        det = sha1 == sha2 and painted1 == painted2 and vis1 == vis2
        cov = _non_bg_coverage(raw1)

        if not det or painted1 <= 0 or vis1 <= 0:
            failures += 1

        stem = os.path.splitext(name)[0]
        png_path = os.path.join(out_dir, f"{stem}.png")
        with open(png_path, "wb") as fh:
            fh.write(_encode_png_rgba(raw1, width, height))

        if media_lib is not None:
            bound = int(media_lib.xeno_media_image_bound(width, height, 4))
            if bound > 0:
                dst = ctypes.create_string_buffer(bound)
                packed_n = int(media_lib.xeno_media_pack_image(raw1, width, height, 4, dst, bound))
                if packed_n > 0:
                    xmg_path = os.path.join(out_dir, f"{stem}.xmg")
                    with open(xmg_path, "wb") as fh:
                        fh.write(dst.raw[:packed_n])

        print(f"{name:<22} {painted1:>6} {vis1:>5} {cov:>6.2f}% {ms1:>7.2f} {'OK' if det else 'FAIL':>5}  {sha1[:16]}")

    if failures > 0:
        print(f"HARNESS_FAILED|failures={failures}", file=sys.stderr)
        return 1
    print("ALL_PAGES_OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="XL-Engine P6 visual regression & determinism harness")
    parser.add_argument("--out-dir", default="", help="Output directory for PNG/XMG2 snapshots")
    parser.add_argument("--width", type=int, default=960, help="Viewport width")
    parser.add_argument("--height", type=int, default=540, help="Viewport height")
    args = parser.parse_args()

    if args.width < 64 or args.height < 64:
        print("Invalid viewport dimensions", file=sys.stderr)
        return 2

    if args.out_dir:
        return run_harness(args.out_dir, args.width, args.height)

    with tempfile.TemporaryDirectory(prefix="xeno_xl_diff_") as tmpdir:
        return run_harness(tmpdir, args.width, args.height)


if __name__ == "__main__":
    raise SystemExit(main())
