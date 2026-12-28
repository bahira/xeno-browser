#!/usr/bin/env python3
"""XL-Engine preview: HTML -> DOM (C99) -> block layout (XL C99) -> box paint (C99) -> XMG2 + PNG.

Honest scope: this is a P2/P3 *spike* rendering a wireframe of block boxes. There
is no text shaping or glyph rasterization yet (P3+), and block heights come from a
tag-based heuristic until real layout measures text with fonts (P2).

Usage:
  python tools/xl_engine_preview.py index.html docs/engine/index_top.png --viewport 1200x1600
  python tools/xl_engine_preview.py index.html out.png --viewport 1200x1600 --scroll 600 --xmg
"""

import argparse
import colorsys
import ctypes
import hashlib
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_media  # noqa: E402
from xvm_arena import xl_layout_and_cull_buffers  # noqa: E402

_WIN_SAFE_DLL_MODE = 0x00001100
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# Never rendered as boxes by a real engine.
_NON_RENDERED = {"script", "style", "head", "meta", "title", "link", "base"}


def _load_lib(names, configure):
    kdir = os.path.join(ROOT, "kernels")
    for name in names:
        path = os.path.join(kdir, name)
        if not os.path.isfile(path):
            continue
        lib = ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(path)
        configure(lib)
        return lib
    raise RuntimeError(f"Native kernel not built: tried {names} in {kdir}")


def _dom_lib():
    def cfg(lib):
        lib.xl_dom_dump.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
        lib.xl_dom_dump.restype = ctypes.c_size_t
    return _load_lib(("xl_dom.dll", "libxl_dom.so", "libxl_dom.dylib"), cfg)


def _paint_lib():
    def cfg(lib):
        lib.xl_paint_boxes.argtypes = [
            ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
        ]
        lib.xl_paint_boxes.restype = ctypes.c_int
    return _load_lib(("xl_paint.dll", "libxl_paint.so", "libxl_paint.dylib"), cfg)


def _layout_p2_lib():
    def cfg(lib):
        lib.xl_layout_paint_doc.argtypes = [
            ctypes.c_char_p, ctypes.c_size_t,
            ctypes.c_char_p, ctypes.c_size_t,
            ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.c_float, ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.xl_layout_paint_doc.restype = ctypes.c_int
    return _load_lib(("xl_layout.dll", "libxl_layout.so", "libxl_layout.dylib"), cfg)


def dom_dump(lib, html: bytes) -> str:
    cap = len(html) * 4 + 65536
    out = ctypes.create_string_buffer(cap)
    n = int(lib.xl_dom_dump(html, len(html), out, cap))
    if n == 0 and html:
        raise RuntimeError("xl_dom_dump failed")
    return out.raw[:n].decode("utf-8")


def parse_dump(dump: str):
    """Rebuild a flat document-order node list (depth, tag, own text length) from the canonical dump."""
    root: dict = {"tag": "#root", "children": [], "text_len": 0, "depth": -1}
    stack = [root]
    for raw in dump.splitlines():
        if not raw.strip():
            continue
        depth = (len(raw) - len(raw.lstrip(" "))) // 2
        line = raw.strip()
        if line.startswith("</"):
            if len(stack) > 1:
                stack.pop()
            continue
        if line.startswith("<"):
            gt = line.find(">")
            tag = line[1:gt].split(" ")[0].lower() if gt > 1 else "?"
            node: dict = {"tag": tag, "children": [], "text_len": 0, "depth": depth}
            rest = line[gt + 1:]
            closed_inline = rest.endswith(f"</{tag}>")
            if closed_inline:
                node["text_len"] = len(rest[: -(len(tag) + 3)])
            stack[-1]["children"].append(node)
            if not closed_inline and tag not in _VOID:
                stack.append(node)
        else:
            stack[-1]["text_len"] += len(line)
    flat: list = []

    def walk(node):
        for child in node["children"]:
            flat.append(child)
            walk(child)

    walk(root)
    return flat


def block_height(tag: str, text_len: int) -> float:
    base = {"h1": 40.0, "h2": 34.0, "h3": 30.0, "p": 24.0, "li": 22.0, "pre": 16.0,
            "blockquote": 24.0, "img": 60.0, "br": 8.0, "hr": 12.0}.get(tag, 20.0)
    lines = max(1, -(-text_len // 90))
    return base + 18.0 * (lines - 1)


def block_margin(tag: str) -> float:
    return {"p": 10.0, "li": 4.0, "h1": 14.0, "h2": 12.0, "h3": 10.0, "div": 2.0}.get(tag, 6.0)


def tag_color(tag: str, alpha: int) -> int:
    digest = hashlib.sha256(tag.encode()).digest()
    hue = digest[0] / 255.0
    r, g, b = colorsys.hsv_to_rgb(hue, 0.55, 0.95)
    return (alpha << 24) | (int(r * 255) << 16) | (int(g * 255) << 8) | int(b * 255)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="XL-Engine block wireframe preview")
    ap.add_argument("html", help="HTML file to preview")
    ap.add_argument("png", help="output PNG path")
    ap.add_argument("--viewport", default="1200x1600", help="WxH framebuffer size (default 1200x1600)")
    ap.add_argument("--scroll", type=float, default=0.0, help="viewport scroll offset")
    ap.add_argument("--xmg", action="store_true", help="also write the XMG2-encoded framebuffer next to the PNG")
    ap.add_argument("--p2", action="store_true", help="render via real C99 P2 xl_layout_paint_doc (HTML+CSS -> paint)")
    ap.add_argument("--css", default="", help="optional CSS stylesheet path when --p2 is set")
    args = ap.parse_args(argv)

    width, height = (int(v) for v in args.viewport.lower().split("x"))
    with open(args.html, "rb") as fh:
        html = fh.read()

    if args.p2:
        css_bytes = b""
        if args.css:
            with open(args.css, "rb") as cfh:
                css_bytes = cfh.read()
        fb = bytearray(width * height * 4)
        fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)
        vis_c = ctypes.c_size_t(0)
        p2 = _layout_p2_lib()
        t0 = time.perf_counter()
        painted = int(p2.xl_layout_paint_doc(
            html, len(html),
            css_bytes if css_bytes else None, len(css_bytes),
            fbuf, width, height, args.scroll, ctypes.byref(vis_c),
        ))
        t_p2 = (time.perf_counter() - t0) * 1e3
        fb_sha = hashlib.sha256(bytes(fb)).hexdigest()[:16]
        xmg = xeno_media.pack_image(bytes(fb), width, height, 4) if xeno_media.is_native_available() else b""
        from PIL import Image
        os.makedirs(os.path.dirname(os.path.abspath(args.png)), exist_ok=True)
        Image.frombytes("RGBA", (width, height), bytes(fb)).save(args.png)
        if args.xmg and xmg:
            with open(os.path.splitext(args.png)[0] + ".xmg", "wb") as fh:
                fh.write(xmg)
        print(f"{args.html} -> {args.png} (P2 C99 layout+paint)")
        print(f"  visible={vis_c.value} painted={painted} p2_ms={t_p2:.2f} sha256={fb_sha} xmg={len(xmg)}B")
        return 0

    t0 = time.perf_counter()
    dump = dom_dump(_dom_lib(), html)
    t_dom = (time.perf_counter() - t0) * 1e6
    nodes = [n for n in parse_dump(dump) if n["tag"] not in _NON_RENDERED]

    heights = [block_height(n["tag"], n["text_len"]) for n in nodes]
    margins = [block_margin(n["tag"]) for n in nodes]
    t0 = time.perf_counter()
    y_top, y_bot, vis, n_vis, backend = xl_layout_and_cull_buffers(heights, margins, args.scroll, float(height))
    t_layout = (time.perf_counter() - t0) * 1e6

    xs, ys, ws, hs, cs = [0.0], [0.0], [float(width)], [float(height)], [0xFF0A0C10]
    for i, node in enumerate(nodes):
        if not vis[i]:
            continue
        depth = min(node["depth"], 24)
        x = 14.0 + 7.0 * depth
        w = max(30.0, width - 28.0 - 14.0 * depth)
        y = y_top[i] - args.scroll
        h = max(2.0, y_bot[i] - y_top[i])
        xs.extend((x, x))
        ys.extend((y, y))
        ws.extend((w, 2.0))
        hs.extend((h, h))
        cs.extend((tag_color(node["tag"], 60), tag_color(node["tag"], 220)))

    fb = bytearray(width * height * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)
    arr = lambda vals, t: (t * max(1, len(vals)))(*vals)  # noqa: E731
    paint = _paint_lib()
    t0 = time.perf_counter()
    painted = int(paint.xl_paint_boxes(
        fbuf, width, height,
        arr(xs, ctypes.c_float), arr(ys, ctypes.c_float), arr(ws, ctypes.c_float), arr(hs, ctypes.c_float),
        arr(cs, ctypes.c_uint32), len(xs),
    ))
    t_paint = (time.perf_counter() - t0) * 1e6

    t0 = time.perf_counter()
    xmg = xeno_media.pack_image(bytes(fb), width, height, 4) if xeno_media.is_native_available() else b""
    t_xmg = (time.perf_counter() - t0) * 1e3

    from PIL import Image
    t0 = time.perf_counter()
    os.makedirs(os.path.dirname(os.path.abspath(args.png)), exist_ok=True)
    Image.frombytes("RGBA", (width, height), bytes(fb)).save(args.png)
    t_png = (time.perf_counter() - t0) * 1e3
    if args.xmg and xmg:
        with open(os.path.splitext(args.png)[0] + ".xmg", "wb") as fh:
            fh.write(xmg)

    print(f"{args.html} -> {args.png}")
    print(f"  blocks={len(nodes)} visible={n_vis} painted={painted} backend={backend} viewport={width}x{height} scroll={args.scroll:g}")
    print(f"  dom={t_dom:.0f}us layout={t_layout:.0f}us paint={t_paint:.0f}us xmg={t_xmg:.2f}ms({len(xmg)}B) png={t_png:.1f}ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
