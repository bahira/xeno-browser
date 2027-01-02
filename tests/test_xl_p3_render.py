"""Comprehensive ctypes tests for XL-Engine P3 paint, CSS, flex & text layout."""

from __future__ import annotations

import ctypes
import math
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WIN_SAFE_DLL_MODE = 0x00001100


def _load(stem: str) -> ctypes.CDLL | None:
    kdir = os.path.join(ROOT, "kernels")
    for fname in (f"{stem}.dll", f"lib{stem}.so", f"lib{stem}.dylib"):
        path = os.path.join(kdir, fname)
        if not os.path.isfile(path):
            continue
        return ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(path)
    return None


def _paint_lib() -> ctypes.CDLL:
    lib = _load("xl_paint")
    if lib is None:
        pytest.skip("Native xl_paint library not built")
    lib.xl_paint_text.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    lib.xl_paint_text.restype = ctypes.c_size_t
    lib.xl_paint_border.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_uint32,
    ]
    lib.xl_paint_border.restype = ctypes.c_int
    lib.xl_paint_rounded_rect.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_uint32,
    ]
    lib.xl_paint_rounded_rect.restype = ctypes.c_int
    return lib


def _css_lib() -> ctypes.CDLL:
    lib = _load("xl_css")
    if lib is None:
        pytest.skip("Native xl_css library not built")
    lib.xl_css_match_style.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_css_match_style.restype = ctypes.c_size_t
    lib.xl_css_merge_inline.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_css_merge_inline.restype = ctypes.c_size_t
    lib.xl_css_extract_vars.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_css_extract_vars.restype = ctypes.c_size_t
    lib.xl_css_parse_color.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.xl_css_parse_color.restype = ctypes.c_int
    return lib


def _layout_lib() -> ctypes.CDLL:
    lib = _load("xl_layout")
    if lib is None:
        pytest.skip("Native xl_layout library not built")
    lib.xl_layout_doc_boxes.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    lib.xl_layout_doc_boxes.restype = ctypes.c_size_t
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


def _px(buf: bytearray | bytes, w: int, x: int, y: int) -> tuple[int, int, int, int]:
    i = (y * w + x) * 4
    return (buf[i], buf[i + 1], buf[i + 2], buf[i + 3])


def _count_color(buf: bytearray | bytes, target: tuple[int, int, int, int]) -> int:
    hits = 0
    for i in range(0, len(buf), 4):
        if (buf[i], buf[i + 1], buf[i + 2], buf[i + 3]) == target:
            hits += 1
    return hits


def _parse_style_dict(raw: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in raw.decode("utf-8").strip().splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            out[k] = v
    return out


# ---------------- Paint tests ----------------


def test_paint_text_basic_scale_clamp_and_alpha():
    lib = _paint_lib()
    w, h = 160, 60
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    drawn = int(lib.xl_paint_text(fbuf, w, h, 4.0, 4.0, b"Hello!", 6, 0xFFF2C97D, 2))
    assert drawn == 6
    assert _count_color(fb, (0xF2, 0xC9, 0x7D, 255)) > 40

    # Scale 0 clamps to 1; scale 99 clamps to 8
    fb_s0 = bytearray(80 * 40 * 4)
    fb_s0_buf = (ctypes.c_char * len(fb_s0)).from_buffer(fb_s0)
    assert int(lib.xl_paint_text(fb_s0_buf, 80, 40, 0.0, 0.0, b"A", 1, 0xFFFFFFFF, 0)) == 1
    cnt_s1 = _count_color(fb_s0, (255, 255, 255, 255))

    fb_s99 = bytearray(80 * 80 * 4)
    fb_s99_buf = (ctypes.c_char * len(fb_s99)).from_buffer(fb_s99)
    assert int(lib.xl_paint_text(fb_s99_buf, 80, 80, 0.0, 0.0, b"A", 1, 0xFFFFFFFF, 99)) == 1
    cnt_s8 = _count_color(fb_s99, (255, 255, 255, 255))
    assert cnt_s8 == cnt_s1 * 64

    # Translucent alpha blend onto transparent background (Porter-Duff source-over)
    fb_a = bytearray(20 * 20 * 4)
    fb_a_buf = (ctypes.c_char * len(fb_a)).from_buffer(fb_a)
    assert int(lib.xl_paint_text(fb_a_buf, 20, 20, 0.0, 0.0, b"H", 1, 0x80FFFFFF, 1)) == 1
    assert _count_color(fb_a, (128, 128, 128, 128)) > 0


def test_paint_text_newlines_clipping_and_invalid_inputs():
    lib = _paint_lib()
    fb = bytearray(40 * 30 * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    # Newline moves second line down cleanly
    assert int(lib.xl_paint_text(fbuf, 40, 30, 0.0, 0.0, b"A\nB", 3, 0xFFFFFFFF, 1)) == 2
    assert any(fb[(y * 40 + x) * 4] == 255 for y in range(10, 18) for x in range(8))

    # Completely offscreen / zero alpha / NULL / NaN / Inf / oversized fb
    assert int(lib.xl_paint_text(fbuf, 40, 30, 100.0, 0.0, b"Hi", 2, 0xFFFFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(fbuf, 40, 30, 0.0, -20.0, b"Hi", 2, 0xFFFFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(fbuf, 40, 30, 0.0, 0.0, b"   ", 3, 0xFFFFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(fbuf, 40, 30, 0.0, 0.0, b"Hi", 2, 0x00FFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(None, 40, 30, 0.0, 0.0, b"Hi", 2, 0xFFFFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(fbuf, 40, 30, 0.0, 0.0, None, 2, 0xFFFFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(fbuf, 40, 30, math.nan, 0.0, b"Hi", 2, 0xFFFFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(fbuf, 40, 30, 0.0, math.inf, b"Hi", 2, 0xFFFFFFFF, 1)) == 0
    assert int(lib.xl_paint_text(fbuf, 16385, 1, 0.0, 0.0, b"A", 1, 0xFFFFFFFF, 1)) == 0


def test_paint_border_non_overlapping_and_clipping():
    lib = _paint_lib()
    w, h = 20, 20
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    assert int(lib.xl_paint_border(fbuf, w, h, 2.0, 2.0, 10.0, 10.0, 2.0, 0x80FFFFFF)) == 1
    # Corners must NOT double-blend (should be 128, not ~192)
    assert _px(fb, w, 2, 2) == (128, 128, 128, 128)
    assert _px(fb, w, 11, 2) == (128, 128, 128, 128)
    assert _px(fb, w, 2, 11) == (128, 128, 128, 128)
    assert _px(fb, w, 11, 11) == (128, 128, 128, 128)
    # Interior remains untouched
    assert _px(fb, w, 6, 6) == (0, 0, 0, 0)

    # Offscreen left edge must NOT create phantom border at x=0
    fb2 = bytearray(10 * 10 * 4)
    fb2_buf = (ctypes.c_char * len(fb2)).from_buffer(fb2)
    assert int(lib.xl_paint_border(fb2_buf, 10, 10, -4.0, 2.0, 10.0, 6.0, 1.0, 0xFFFF0000)) == 1
    assert _px(fb2, 10, 0, 5) == (0, 0, 0, 0)
    assert _px(fb2, 10, 5, 5) == (255, 0, 0, 255)

    # Invalid inputs rejected
    assert int(lib.xl_paint_border(fbuf, w, h, 0.0, 0.0, 10.0, 10.0, 0.0, 0xFFFFFFFF)) == 0
    assert int(lib.xl_paint_border(fbuf, w, h, math.nan, 0.0, 10.0, 10.0, 1.0, 0xFFFFFFFF)) == 0
    assert int(lib.xl_paint_border(fbuf, w, h, 0.0, 0.0, -5.0, 10.0, 1.0, 0xFFFFFFFF)) == 0
    assert int(lib.xl_paint_border(fbuf, w, h, 0.0, 0.0, 10.0, 10.0, 1.0, 0x00FFFFFF)) == 0


def test_paint_rounded_rect_corners_center_and_edges():
    lib = _paint_lib()
    w, h = 40, 40
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    assert int(lib.xl_paint_rounded_rect(fbuf, w, h, 4.0, 4.0, 32.0, 32.0, 12.0, 0xFF38BDF8)) == 1
    # Center is filled
    assert _px(fb, w, 20, 20) == (0x38, 0xBD, 0xF8, 255)
    # Four extreme corner pixels are clipped away by radius=12
    assert _px(fb, w, 4, 4) == (0, 0, 0, 0)
    assert _px(fb, w, 35, 4) == (0, 0, 0, 0)
    assert _px(fb, w, 4, 35) == (0, 0, 0, 0)
    assert _px(fb, w, 35, 35) == (0, 0, 0, 0)

    # Zero radius falls back to sharp filled rect
    fb2 = bytearray(10 * 10 * 4)
    fb2_buf = (ctypes.c_char * len(fb2)).from_buffer(fb2)
    assert int(lib.xl_paint_rounded_rect(fb2_buf, 10, 10, 1.0, 1.0, 8.0, 8.0, 0.0, 0xFF112233)) == 1
    assert _px(fb2, 10, 1, 1) == (0x11, 0x22, 0x33, 255)

    # Invalid inputs rejected
    assert int(lib.xl_paint_rounded_rect(fbuf, w, h, 0.0, 0.0, 0.0, 10.0, 4.0, 0xFFFFFFFF)) == 0
    assert int(lib.xl_paint_rounded_rect(fbuf, w, h, math.nan, 0.0, 10.0, 10.0, 4.0, 0xFFFFFFFF)) == 0
    assert int(lib.xl_paint_rounded_rect(fbuf, w, h, 0.0, 0.0, 10.0, 10.0, 4.0, 0x00FFFFFF)) == 0


# ---------------- CSS tests ----------------


def test_css_custom_properties_fallback_and_cycle_guard():
    lib = _css_lib()
    css = b"""
    :root {
        --fg: #f2c97d;
        --chain: var(--fg);
        --a: var(--b);
        --b: var(--a);
    }
    .card {
        color: var(--chain);
        background: var(--missing, rgba(10, 20, 30, 0.5));
        border-color: var(--missing2, var(--fg));
        outline-color: var(--a, #123456);
    }
    """
    vars_out = ctypes.create_string_buffer(1024)
    vn = int(lib.xl_css_extract_vars(css, len(css), vars_out, len(vars_out)))
    assert vn > 0
    vmap = _parse_style_dict(vars_out.raw[:vn])
    assert vmap["--fg"] == "#f2c97d"

    out = ctypes.create_string_buffer(4096)
    n = int(lib.xl_css_match_style(css, len(css), b"div", 3, None, 0, b"card", 4, out, len(out)))
    assert n > 0
    styles = _parse_style_dict(out.raw[:n])
    assert styles["color"] == "#f2c97d"
    assert styles["background"] == "rgba(10, 20, 30, 0.5)"
    assert styles["border-color"] == "#f2c97d"
    # Cycle between --a and --b terminates safely and falls back to #123456
    assert styles["outline-color"] == "#123456"


def test_css_parse_color_rgb_rgba_and_malformed():
    lib = _css_lib()
    col = ctypes.c_uint32(0)

    assert lib.xl_css_parse_color(b"rgb(12, 34, 56)", 15, ctypes.byref(col)) == 1
    assert col.value == 0xFF0C2238

    assert lib.xl_css_parse_color(b"rgba(255, 0, 128, 0.5)", 22, ctypes.byref(col)) == 1
    assert col.value == 0x80FF0080

    assert lib.xl_css_parse_color(b"rgba(300, -5, 100%, 100%)", 25, ctypes.byref(col)) == 1
    assert col.value == 0xFFFF00FF

    for bad in (b"rgb(1, 2)", b"rgba(1, 2, 3)", b"rgb(1, 2, 3", b"#12345", b"notacolor"):
        assert lib.xl_css_parse_color(bad, len(bad), ctypes.byref(col)) == 0


def test_css_shorthand_expansion_em_rem_and_merge_inline():
    lib = _css_lib()
    css = b"""
    .box {
        margin: 1rem 2em;
        padding: 4px 8px 12px 16px;
        margin-left: 5px;
    }
    """
    out = ctypes.create_string_buffer(4096)
    n = int(lib.xl_css_match_style(css, len(css), b"div", 3, None, 0, b"box", 3, out, len(out)))
    assert n > 0
    s = _parse_style_dict(out.raw[:n])
    assert s["margin-top"] == "16px"
    assert s["margin-right"] == "32px"
    assert s["margin-bottom"] == "16px"
    assert s["margin-left"] == "5px"
    assert s["padding-top"] == "4px"
    assert s["padding-right"] == "8px"
    assert s["padding-bottom"] == "12px"
    assert s["padding-left"] == "16px"

    merged = ctypes.create_string_buffer(4096)
    inline = b"margin: 0.5rem; color: #38bdf8;"
    mn = int(lib.xl_css_merge_inline(out.raw[:n], n, inline, len(inline), merged, len(merged)))
    assert mn > 0
    ms = _parse_style_dict(merged.raw[:mn])
    assert ms["margin-top"] == "8px"
    assert ms["margin-left"] == "8px"
    assert ms["color"] == "#38bdf8"


# ---------------- Layout + Flex + Text Paint tests ----------------


def test_layout_style_tag_extraction_border_box_and_minmax():
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b":root { --bg: #102030; }"
        b".bb { box-sizing: border-box; width: 200px; padding: 20px; border: 5px solid #f2c97d; background: var(--bg); }"
        b".clamped { width: 900px; max-width: 300px; }"
        b".grown { width: 50px; min-width: 120px; }"
        b"</style></head><body>"
        b"<div class='bb' style='height: 80px;'>border-box</div>"
        b"<div class='clamped'>clamped</div>"
        b"<div class='grown'>grown</div>"
        b"</body></html>"
    )
    cap = 16
    xs = (ctypes.c_float * cap)()
    ys = (ctypes.c_float * cap)()
    ws = (ctypes.c_float * cap)()
    hs = (ctypes.c_float * cap)()
    cs = (ctypes.c_uint32 * cap)()
    vis = (ctypes.c_uint8 * cap)()
    n = int(lib.xl_layout_doc_boxes(html, len(html), None, 0, 800.0, 0.0, 600.0, xs, ys, ws, hs, cs, vis, cap))
    # html, body, .bb, .clamped, .grown
    assert n == 5
    assert abs(ws[2] - 200.0) < 0.01
    assert abs(hs[2] - 80.0) < 0.01
    assert cs[2] == 0xFF102030
    assert abs(ws[3] - 300.0) < 0.01
    assert abs(ws[4] - 120.0) < 0.01


def test_layout_flex_row_column_gap_and_justify():
    lib = _layout_lib()
    html = (
        b"<body>"
        b"<div style='display:flex;flex-direction:row;gap:10px;justify-content:space-between;width:400px;'>"
        b"<div style='width:80px;height:40px;'>A</div>"
        b"<div style='width:80px;height:40px;'>B</div>"
        b"<div style='width:80px;height:40px;'>C</div>"
        b"</div>"
        b"<div style='display:flex;flex-direction:row;justify-content:center;width:400px;'>"
        b"<div style='width:100px;height:30px;'>X</div>"
        b"</div>"
        b"<div style='display:flex;flex-direction:column;gap:12px;'>"
        b"<div style='height:20px;'>1</div>"
        b"<div style='height:30px;'>2</div>"
        b"</div>"
        b"</body>"
    )
    cap = 32
    xs = (ctypes.c_float * cap)()
    ys = (ctypes.c_float * cap)()
    ws = (ctypes.c_float * cap)()
    hs = (ctypes.c_float * cap)()
    cs = (ctypes.c_uint32 * cap)()
    vis = (ctypes.c_uint8 * cap)()
    n = int(lib.xl_layout_doc_boxes(html, len(html), None, 0, 800.0, 0.0, 600.0, xs, ys, ws, hs, cs, vis, cap))
    # body(0), row1(1), A(2), B(3), C(4), row2(5), X(6), col(7), 1(8), 2(9)
    assert n == 10
    # Row 1 space-between: total child w=240 inside 400 -> gap between A,B,C = 80
    assert abs(ys[2] - ys[3]) < 0.01
    assert abs(xs[2] - xs[1]) < 0.01
    assert abs((xs[3] - (xs[2] + ws[2])) - 80.0) < 0.01
    assert abs((xs[4] + ws[4]) - (xs[1] + ws[1])) < 0.01
    # Row 2 center: X (100px) inside 400px -> offset 150px
    assert abs((xs[6] - xs[5]) - 150.0) < 0.01
    # Column gap=12: item 2 starts at item1.y + 20 + 12
    assert abs(ys[9] - (ys[8] + 20.0 + 12.0)) < 0.01


def test_layout_paint_doc_renders_text_border_and_rounded_corners():
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b"body { background: #06070a; padding: 10px; }"
        b".card { width: 200px; height: 60px; padding: 10px; background: #142038;"
        b" border: 2px solid #f2c97d; border-radius: 12px; color: #34d399; box-sizing: border-box; }"
        b"</style></head><body>"
        b"<div class='card'>XENO TEXT</div>"
        b"</body></html>"
    )
    w, h = 240, 100
    fb = ctypes.create_string_buffer(w * h * 4)
    vis = ctypes.c_size_t(0)
    painted = int(lib.xl_layout_paint_doc(html, len(html), None, 0, fb, w, h, 0.0, ctypes.byref(vis)))
    assert vis.value == 3  # html, body, .card
    assert painted == 3
    raw = fb.raw
    # Card background present
    assert _count_color(raw, (0x14, 0x20, 0x38, 255)) > 1000
    # Gold border pixels present
    assert _count_color(raw, (0xF2, 0xC9, 0x7D, 255)) > 200
    # Real emerald bitmap text glyphs painted inside card
    assert _count_color(raw, (0x34, 0xD3, 0x99, 255)) > 50

    # Edge cases: NaN scroll_y handled safely, NULL fb returns 0
    assert int(lib.xl_layout_paint_doc(html, len(html), None, 0, fb, w, h, math.nan, ctypes.byref(vis))) == 3
    assert int(lib.xl_layout_paint_doc(html, len(html), None, 0, None, w, h, 0.0, ctypes.byref(vis))) == 0
    assert vis.value == 0
