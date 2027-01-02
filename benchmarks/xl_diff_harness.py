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


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_rgba(data: bytes) -> tuple[bytes, int, int]:
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    w = h = bpp = 0
    saw_ihdr = saw_iend = False
    idat = bytearray()
    while pos < len(data):
        if len(data) - pos < 12:
            raise ValueError("Truncated PNG chunk")
        clen = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        cdata = data[pos + 8 : pos + 8 + clen]
        if len(cdata) != clen:
            raise ValueError("Truncated PNG payload")
        stored_crc = struct.unpack(">I", data[pos + 8 + clen : pos + 12 + clen])[0]
        if (zlib.crc32(ctype + cdata) & 0xFFFFFFFF) != stored_crc:
            raise ValueError(f"PNG CRC mismatch in {ctype!r}")
        pos += 12 + clen
        if ctype == b"IHDR":
            w, h, bd, ct, comp, flt, ilace = struct.unpack(">IIBBBBB", cdata)
            if bd != 8 or ct not in (2, 6) or comp != 0 or flt != 0 or ilace != 0:
                raise ValueError("Unsupported PNG IHDR format")
            bpp = 4 if ct == 6 else 3
            saw_ihdr = True
        elif ctype == b"IDAT":
            idat.extend(cdata)
        elif ctype == b"IEND":
            saw_iend = True
            break
    if not saw_ihdr or not saw_iend:
        raise ValueError("Missing IHDR or IEND")
    raw = zlib.decompress(bytes(idat))
    row_bytes = w * bpp
    expected = h * (1 + row_bytes)
    if len(raw) != expected:
        raise ValueError("Unexpected PNG raw size")
    out = bytearray(w * h * 4)
    prev = bytearray(row_bytes)
    for y in range(h):
        rstart = y * (1 + row_bytes)
        ftype = raw[rstart]
        cur = bytearray(raw[rstart + 1 : rstart + 1 + row_bytes])
        if ftype == 1:
            for x in range(bpp, row_bytes):
                cur[x] = (cur[x] + cur[x - bpp]) & 0xFF
        elif ftype == 2:
            for x in range(row_bytes):
                cur[x] = (cur[x] + prev[x]) & 0xFF
        elif ftype == 3:
            for x in range(row_bytes):
                a = cur[x - bpp] if x >= bpp else 0
                cur[x] = (cur[x] + ((a + prev[x]) >> 1)) & 0xFF
        elif ftype == 4:
            for x in range(row_bytes):
                a = cur[x - bpp] if x >= bpp else 0
                c = prev[x - bpp] if x >= bpp else 0
                cur[x] = (cur[x] + _paeth(a, prev[x], c)) & 0xFF
        elif ftype != 0:
            raise ValueError(f"Invalid PNG filter {ftype}")
        dst_off = y * w * 4
        if bpp == 4:
            out[dst_off : dst_off + w * 4] = cur
        else:
            for x in range(w):
                out[dst_off + x * 4 : dst_off + x * 4 + 4] = bytes((cur[x * 3], cur[x * 3 + 1], cur[x * 3 + 2], 255))
        prev = cur
    return bytes(out), w, h


def _srgb_to_lab(r: int, g: int, b: int) -> tuple[float, float, float]:
    def _lin(u: int) -> float:
        s = u / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    def _f(t: float) -> float:
        return t ** (1.0 / 3.0) if t > 0.008856 else (7.787 * t + 16.0 / 116.0)

    lr, lg, lb = _lin(r), _lin(g), _lin(b)
    x = (0.4124564 * lr + 0.3575761 * lg + 0.1804375 * lb) / 0.95047
    y = 0.2126729 * lr + 0.7151522 * lg + 0.0721750 * lb
    z = (0.0193339 * lr + 0.1191920 * lg + 0.9503041 * lb) / 1.08883
    fx, fy, fz = _f(x), _f(y), _f(z)
    return (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz))


def compute_ssim_rgba(img_a: bytes, img_b: bytes, width: int, height: int) -> float:
    """Compute mean luminance SSIM over 8x8 blocks for two RGBA8 images."""
    need = width * height * 4
    if width <= 0 or height <= 0 or len(img_a) < need or len(img_b) < need:
        raise ValueError("Invalid RGBA8 image dimensions or buffer size")
    if img_a[:need] == img_b[:need]:
        return 1.0
    lum_a = [0.299 * img_a[i] + 0.587 * img_a[i + 1] + 0.114 * img_a[i + 2] for i in range(0, need, 4)]
    lum_b = [0.299 * img_b[i] + 0.587 * img_b[i + 1] + 0.114 * img_b[i + 2] for i in range(0, need, 4)]
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    bs = 8
    total = 0.0
    blocks = 0
    for y0 in range(0, height, bs):
        y1 = min(height, y0 + bs)
        for x0 in range(0, width, bs):
            x1 = min(width, x0 + bs)
            n = (y1 - y0) * (x1 - x0)
            sa = sb = 0.0
            for y in range(y0, y1):
                row = y * width
                for x in range(x0, x1):
                    sa += lum_a[row + x]
                    sb += lum_b[row + x]
            ma = sa / n
            mb = sb / n
            va = vb = cov = 0.0
            for y in range(y0, y1):
                row = y * width
                for x in range(x0, x1):
                    da = lum_a[row + x] - ma
                    db = lum_b[row + x] - mb
                    va += da * da
                    vb += db * db
                    cov += da * db
            denom_n = max(1, n - 1)
            va /= denom_n
            vb /= denom_n
            cov /= denom_n
            num = (2.0 * ma * mb + c1) * (2.0 * cov + c2)
            den = (ma * ma + mb * mb + c1) * (va + vb + c2)
            total += num / den
            blocks += 1
    return total / max(1, blocks)


def compute_delta_e(img_a: bytes, img_b: bytes, width: int, height: int) -> float:
    """Compute mean CIE76 Delta-E color difference between two RGBA8 images."""
    need = width * height * 4
    if width <= 0 or height <= 0 or len(img_a) < need or len(img_b) < need:
        raise ValueError("Invalid RGBA8 image dimensions or buffer size")
    if img_a[:need] == img_b[:need]:
        return 0.0
    total = 0.0
    n_px = width * height
    for i in range(0, need, 4):
        if (
            img_a[i] == img_b[i]
            and img_a[i + 1] == img_b[i + 1]
            and img_a[i + 2] == img_b[i + 2]
        ):
            continue
        l1, a1, b1 = _srgb_to_lab(img_a[i], img_a[i + 1], img_a[i + 2])
        l2, a2, b2 = _srgb_to_lab(img_b[i], img_b[i + 1], img_b[i + 2])
        dl, da, db = l1 - l2, a1 - a2, b1 - b2
        total += (dl * dl + da * da + db * db) ** 0.5
    return total / max(1, n_px)


def run_harness(
    out_dir: str,
    width: int,
    height: int,
    compare_dir: str = "",
    min_ssim: float = 0.99,
    max_delta_e: float = 2.0,
) -> int:
    lib = _load_layout_lib()
    media_lib = _load_media_lib()
    os.makedirs(out_dir, exist_ok=True)

    print(f"XL-Diff Harness | viewport={width}x{height} | out_dir={out_dir}")
    hdr = f"{'PAGE':<22} {'BOXES':>6} {'VIS':>5} {'COV%':>7} {'MS':>8} {'DET':>5}"
    if compare_dir:
        hdr += f" {'SSIM':>7} {'dE':>7} {'REG':>5}"
    hdr += "  SHA256"
    print(hdr)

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

        line = f"{name:<22} {painted1:>6} {vis1:>5} {cov:>6.2f}% {ms1:>7.2f} {'OK' if det else 'FAIL':>5}"
        if compare_dir:
            base_png = os.path.join(compare_dir, f"{stem}.png")
            if not os.path.isfile(base_png):
                failures += 1
                line += f" {'MISSING':>7} {'-':>7} {'FAIL':>5}"
            else:
                with open(base_png, "rb") as fh:
                    base_raw, bw, bh = _decode_png_rgba(fh.read())
                if bw != width or bh != height:
                    failures += 1
                    line += f" {'DIM':>7} {'-':>7} {'FAIL':>5}"
                else:
                    ssim = compute_ssim_rgba(base_raw, raw1, width, height)
                    de = compute_delta_e(base_raw, raw1, width, height)
                    reg_ok = ssim >= min_ssim and de <= max_delta_e
                    if not reg_ok:
                        failures += 1
                    line += f" {ssim:>7.4f} {de:>7.3f} {'OK' if reg_ok else 'FAIL':>5}"
        line += f"  {sha1[:16]}"
        print(line)

    if failures > 0:
        tag = "COMPARE_FAILED" if compare_dir else "HARNESS_FAILED"
        print(f"{tag}|failures={failures}", file=sys.stderr)
        return 1
    print("COMPARE_OK" if compare_dir else "ALL_PAGES_OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="XL-Engine P6 visual regression & determinism harness")
    parser.add_argument("--out-dir", default="", help="Output directory for PNG/XMG2 snapshots")
    parser.add_argument("--compare-dir", default="", help="Baseline PNG directory for SSIM/Delta-E regression gate")
    parser.add_argument("--min-ssim", type=float, default=0.99, help="Minimum SSIM threshold")
    parser.add_argument("--max-delta-e", type=float, default=2.0, help="Maximum mean CIE76 Delta-E threshold")
    parser.add_argument("--width", type=int, default=960, help="Viewport width")
    parser.add_argument("--height", type=int, default=540, help="Viewport height")
    args = parser.parse_args()

    if args.width < 64 or args.height < 64:
        print("Invalid viewport dimensions", file=sys.stderr)
        return 2

    if args.out_dir:
        return run_harness(
            args.out_dir,
            args.width,
            args.height,
            compare_dir=args.compare_dir,
            min_ssim=args.min_ssim,
            max_delta_e=args.max_delta_e,
        )

    with tempfile.TemporaryDirectory(prefix="xeno_xl_diff_") as tmpdir:
        return run_harness(
            tmpdir,
            args.width,
            args.height,
            compare_dir=args.compare_dir,
            min_ssim=args.min_ssim,
            max_delta_e=args.max_delta_e,
        )


if __name__ == "__main__":
    raise SystemExit(main())
