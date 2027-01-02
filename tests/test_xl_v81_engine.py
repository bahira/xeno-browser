"""Comprehensive ctypes tests for XENO-Browser v8.1.0 XL-Engine C99 APIs."""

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


def _css_lib() -> ctypes.CDLL:
    lib = _load("xl_css")
    if lib is None:
        pytest.skip("Native xl_css library not built")
    lib.xl_css_parse_color.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32)]
    lib.xl_css_parse_color.restype = ctypes.c_int
    lib.xl_css_eval_calc.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_float, ctypes.c_float]
    lib.xl_css_eval_calc.restype = ctypes.c_float
    lib.xl_css_match_style_ex.argtypes = [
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
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_css_match_style_ex.restype = ctypes.c_size_t
    return lib


def _paint_lib() -> ctypes.CDLL:
    lib = _load("xl_paint")
    if lib is None:
        pytest.skip("Native xl_paint library not built")
    lib.xl_paint_boxes_clipped.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_size_t,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
    ]
    lib.xl_paint_boxes_clipped.restype = ctypes.c_int
    lib.xl_paint_text_clipped.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
    ]
    lib.xl_paint_text_clipped.restype = ctypes.c_size_t
    lib.xl_paint_scroll_blit.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_int32,
    ]
    lib.xl_paint_scroll_blit.restype = ctypes.c_int
    lib.xl_paint_gradient_v.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    lib.xl_paint_gradient_v.restype = ctypes.c_int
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
    lib.xl_layout_hit_test.argtypes = [
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
        ctypes.c_float,
        ctypes.c_float,
    ]
    lib.xl_layout_hit_test.restype = ctypes.c_int32
    return lib


def _shield_lib() -> ctypes.CDLL:
    lib = _load("xl_html_shield")
    if lib is None:
        pytest.skip("Native xl_html_shield library not built")
    lib.xl_url_rules_match.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_url_rules_match.restype = ctypes.c_int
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


# ---------------- CSS v8.1: HSL/hex/named colors (#243) ----------------


def test_css_colors_hsl_hsla_hex_and_named():
    lib = _css_lib()
    col = ctypes.c_uint32(0)

    def parse(s: bytes) -> int:
        return int(lib.xl_css_parse_color(s, len(s), ctypes.byref(col)))

    # 3 / 4 / 8-digit hex
    assert parse(b"#f0a") == 1
    assert col.value == 0xFFFF00AA
    assert parse(b"#f0a8") == 1
    assert col.value == 0x88FF00AA
    assert parse(b"#11223344") == 1
    assert col.value == 0x44112233

    # HSL / HSLA primary & wrapped hue
    assert parse(b"hsl(0, 100%, 50%)") == 1
    assert col.value == 0xFFFF0000
    assert parse(b"hsl(120deg, 100%, 50%)") == 1
    assert col.value == 0xFF00FF00
    assert parse(b"hsl(240, 100%, 50%)") == 1
    assert col.value == 0xFF0000FF
    assert parse(b"hsl(-120, 100%, 50%)") == 1
    assert col.value == 0xFF0000FF
    assert parse(b"hsla(0, 100%, 50%, 0.5)") == 1
    assert col.value == 0x80FF0000
    assert parse(b"hsl(180, 100%, 50% / 50%)") == 1
    assert col.value == 0x8000FFFF

    # 30+ named colors (spot-check all added + existing)
    expected = {
        b"white": 0xFFFFFFFF,
        b"black": 0xFF000000,
        b"yellow": 0xFFFFFF00,
        b"magenta": 0xFFFF00FF,
        b"orange": 0xFFFFA500,
        b"purple": 0xFF800080,
        b"pink": 0xFFFFC0CB,
        b"navy": 0xFF000080,
        b"teal": 0xFF008080,
        b"coral": 0xFFFF7F50,
        b"crimson": 0xFFDC143C,
        b"indigo": 0xFF4B0082,
        b"silver": 0xFFC0C0C0,
        b"maroon": 0xFF800000,
        b"olive": 0xFF808000,
        b"lime": 0xFF00FF00,
        b"aqua": 0xFF00FFFF,
        b"fuchsia": 0xFFFF00FF,
        b"rebeccapurple": 0xFF663399,
        b"slategray": 0xFF708090,
        b"tomato": 0xFFFF6347,
        b"steelblue": 0xFF4682B4,
        b"amber": 0xFFF59E0B,
        b"transparent": 0x00000000,
    }
    for name, want in expected.items():
        assert lib.xl_css_parse_color(name, len(name), ctypes.byref(col)) == 1, name
        assert col.value == want, (name, hex(col.value), hex(want))

    # Malformed HSL rejected cleanly
    for bad in (b"hsl(10, 20%)", b"hsla(10, 20%, 30%)", b"hsl(10, 20, 30%)", b"hsl(0, 100%, 50%"):
        assert lib.xl_css_parse_color(bad, len(bad), ctypes.byref(col)) == 0, bad


# ---------------- CSS v8.1: calc(...) evaluator (#244) ----------------


def test_css_eval_calc_and_edge_cases():
    lib = _css_lib()

    assert abs(lib.xl_css_eval_calc(b"calc(10px + 20px)", 17, 400.0, 16.0) - 30.0) < 1e-4
    assert abs(lib.xl_css_eval_calc(b"calc(50% - 2rem)", 16, 400.0, 16.0) - 168.0) < 1e-4
    assert abs(lib.xl_css_eval_calc(b"calc((100% - 2em) / 2 + 12px * 3)", 33, 800.0, 16.0) - 420.0) < 1e-4
    assert abs(lib.xl_css_eval_calc(b"-(10px + 5px)", 13, 100.0, 16.0) - (-15.0)) < 1e-4
    assert abs(lib.xl_css_eval_calc(b"10px + 2 * 3px", 14, 100.0, 16.0) - 16.0) < 1e-4

    # Error / safety cases -> 0.0f
    assert lib.xl_css_eval_calc(None, 0, 100.0, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"", 0, 100.0, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"calc(10px / 0)", 14, 100.0, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"calc(10px +)", 12, 100.0, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"calc((10px + 2px)", 17, 100.0, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"calc(10vw + 5px)", 16, 100.0, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"calc(999999999 * 999999999)", 27, 100.0, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"calc(100%)", 10, math.nan, 16.0) == 0.0
    assert lib.xl_css_eval_calc(b"calc(1rem)", 10, 100.0, math.inf) == 0.0


# ---------------- CSS v8.1: descendant/child/attr selectors (#241/#242) ----------------


def test_css_match_style_ex_combinators_and_attrs():
    lib = _css_lib()
    css = b"""
    div p { color: steelblue; }
    section > p { margin-top: 12px; }
    body > p { margin-bottom: 20px; }
    input[type="text"] { background: white; }
    input[data-id^="ab"] { color: crimson; }
    input[data-id$="yz"] { padding-left: 8px; }
    input[data-id*="mn"] { padding-right: 6px; }
    input[disabled] { opacity: 0.5; }
    """
    out = ctypes.create_string_buffer(4096)

    # Descendant matches div p; direct child section > p matches; body > p does NOT
    anc = b"body>div.card>section"
    n = int(lib.xl_css_match_style_ex(css, len(css), b"p", 1, None, 0, None, 0, anc, len(anc), None, 0, out, len(out)))
    assert n > 0
    s = _parse_style_dict(out.raw[:n])
    assert s["color"] == "steelblue"
    assert s["margin-top"] == "12px"
    assert "margin-bottom" not in s

    # Attribute selectors (=, ^=, $=, *=, presence)
    attrs = b'type="text" data-id="ab-mn-yz" disabled'
    n2 = int(
        lib.xl_css_match_style_ex(
            css,
            len(css),
            b"input",
            5,
            None,
            0,
            None,
            0,
            b"form",
            4,
            attrs,
            len(attrs),
            out,
            len(out),
        )
    )
    assert n2 > 0
    s2 = _parse_style_dict(out.raw[:n2])
    assert s2["background"] == "white"
    assert s2["color"] == "crimson"
    assert s2["padding-left"] == "8px"
    assert s2["padding-right"] == "6px"
    assert s2["opacity"] == "0.5"

    # Without ancestor_path, descendant rule must NOT match in _ex mode
    n3 = int(lib.xl_css_match_style_ex(css, len(css), b"p", 1, None, 0, None, 0, None, 0, None, 0, out, len(out)))
    assert n3 == 0


# ---------------- Paint v8.1: clipped, scroll_blit, gradient_v (#250/#253/#258) ----------------


def test_paint_clipped_boxes_and_text():
    lib = _paint_lib()
    w, h = 40, 30
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    xs = (ctypes.c_float * 1)(0.0)
    ys = (ctypes.c_float * 1)(0.0)
    ws = (ctypes.c_float * 1)(40.0)
    hs = (ctypes.c_float * 1)(30.0)
    cs = (ctypes.c_uint32 * 1)(0xFFFF0000)
    assert lib.xl_paint_boxes_clipped(fbuf, w, h, xs, ys, ws, hs, cs, 1, 10.0, 5.0, 10.0, 10.0) == 1
    assert _px(fb, w, 9, 5) == (0, 0, 0, 0)
    assert _px(fb, w, 10, 5) == (255, 0, 0, 255)
    assert _px(fb, w, 19, 14) == (255, 0, 0, 255)
    assert _px(fb, w, 20, 14) == (0, 0, 0, 0)

    # Zero / NaN clip rect rejected
    assert lib.xl_paint_boxes_clipped(fbuf, w, h, xs, ys, ws, hs, cs, 1, 0.0, 0.0, 0.0, 10.0) == 0
    assert lib.xl_paint_boxes_clipped(fbuf, w, h, xs, ys, ws, hs, cs, 1, math.nan, 0.0, 10.0, 10.0) == 0

    # Clipped text draws only inside scissor
    fb_t = bytearray(64 * 20 * 4)
    fbuf_t = (ctypes.c_char * len(fb_t)).from_buffer(fb_t)
    drawn = lib.xl_paint_text_clipped(fbuf_t, 64, 20, 0.0, 0.0, b"HELLO", 5, 0xFF00FF00, 1, 0.0, 0.0, 16.0, 8.0)
    assert drawn == 2
    assert all(fb_t[(y * 64 + x) * 4 + 1] == 0 for y in range(20) for x in range(16, 64))


def test_paint_scroll_blit_and_gradient_v():
    lib = _paint_lib()
    w, h = 10, 10
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    # Seed row 2 with pure green
    for x in range(w):
        i = (2 * w + x) * 4
        fb[i : i + 4] = b"\x00\xff\x00\xff"

    assert lib.xl_paint_scroll_blit(fbuf, w, h, 0) == 0
    assert lib.xl_paint_scroll_blit(fbuf, w, h, 3) == 3
    assert _px(fb, w, 0, 2) == (0, 0, 0, 0)
    assert _px(fb, w, 0, 5) == (0, 255, 0, 255)

    assert lib.xl_paint_scroll_blit(fbuf, w, h, -2) == 2
    assert _px(fb, w, 0, 3) == (0, 255, 0, 255)
    assert _px(fb, w, 0, 8) == (0, 0, 0, 0)

    # Out-of-range clamp clears fb cleanly
    assert lib.xl_paint_scroll_blit(fbuf, w, h, 999) == h
    assert fb == bytearray(len(fb))
    assert lib.xl_paint_scroll_blit(None, w, h, 1) == 0

    # Vertical gradient: exact endpoints & monotonic ramp
    fb_g = bytearray(8 * 10 * 4)
    fbuf_g = (ctypes.c_char * len(fb_g)).from_buffer(fb_g)
    assert lib.xl_paint_gradient_v(fbuf_g, 8, 10, 0.0, 0.0, 8.0, 10.0, 0xFF000000, 0xFFFFFFFF) == 1
    assert _px(fb_g, 8, 0, 0) == (0, 0, 0, 255)
    assert _px(fb_g, 8, 0, 9) == (255, 255, 255, 255)
    assert 0 < _px(fb_g, 8, 0, 5)[0] < 255
    assert lib.xl_paint_gradient_v(fbuf_g, 8, 10, 0.0, 0.0, 0.0, 10.0, 0xFF000000, 0xFFFFFFFF) == 0
    assert lib.xl_paint_gradient_v(fbuf_g, 8, 10, 0.0, 0.0, 8.0, 10.0, 0x00000000, 0x00FFFFFF) == 0


# ---------------- Layout v8.1: flex wrap/grow/align-items (#245) ----------------


def test_layout_flex_wrap_grow_and_align_items():
    lib = _layout_lib()
    html = (
        b"<body>"
        b"<div style='display:flex;flex-direction:row;width:300px;height:100px;align-items:center;'>"
        b"<div style='flex-grow:1;height:20px;'>A</div>"
        b"<div style='flex-grow:2;height:40px;'>B</div>"
        b"</div>"
        b"<div style='display:flex;flex-direction:row;flex-wrap:wrap;width:200px;gap:10px;'>"
        b"<div style='width:120px;height:30px;'>W1</div>"
        b"<div style='width:120px;height:30px;'>W2</div>"
        b"</div>"
        b"<div style='display:flex;flex-direction:row;width:200px;height:80px;align-items:flex-end;'>"
        b"<div style='width:50px;height:20px;'>E</div>"
        b"</div>"
        b"<div style='display:flex;flex-direction:row;width:200px;height:80px;align-items:stretch;'>"
        b"<div style='width:50px;height:20px;'>S</div>"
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
    # body(0), row1(1), A(2), B(3), wrap(4), W1(5), W2(6), end(7), E(8), stretch(9), S(10)
    assert n == 11
    # flex-grow 1:2 in 300px => 100px and 200px
    assert abs(ws[2] - 100.0) < 0.1
    assert abs(ws[3] - 200.0) < 0.1
    # align-items: center inside 100px => A (h=20) at y+40, B (h=40) at y+30
    assert abs((ys[2] - ys[1]) - 40.0) < 0.1
    assert abs((ys[3] - ys[1]) - 30.0) < 0.1
    # flex-wrap: wrap => W2 wraps to row 2 below W1
    assert abs(xs[5] - xs[6]) < 0.1
    assert abs((ys[6] - ys[5]) - 40.0) < 0.1
    # align-items: flex-end => E (h=20) at y+60
    assert abs((ys[8] - ys[7]) - 60.0) < 0.1
    # align-items: stretch => S stretched to 80px
    assert abs(hs[10] - 80.0) < 0.1


# ---------------- Layout v8.1: opacity, visibility, align, borders, lists (#246-#252) ----------------


def test_layout_opacity_visibility_borders_lists_hr_blockquote_underline():
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b"body { background: #000000; padding: 8px; }"
        b".op { width: 80px; height: 20px; background: #ff0000; opacity: 0.5; }"
        b".vh { width: 80px; height: 20px; background: #00ff00; visibility: hidden; }"
        b".bl { width: 100px; height: 20px; background: #101010; border-left: 4px solid #f2c97d; }"
        b".al { width: 160px; height: 24px; background: #101010; color: #ffffff; text-align: right; text-decoration: underline; }"
        b"</style></head><body>"
        b"<div class='op'></div>"
        b"<div class='vh'></div>"
        b"<div class='bl'></div>"
        b"<div class='al'>HI</div>"
        b"<ul><li>One</li></ul>"
        b"<ol><li>First</li></ol>"
        b"<hr>"
        b"<blockquote>Quote</blockquote>"
        b"</body></html>"
    )
    w, h = 240, 260
    fb = ctypes.create_string_buffer(w * h * 4)
    vis = ctypes.c_size_t(0)
    painted = int(lib.xl_layout_paint_doc(html, len(html), None, 0, fb, w, h, 0.0, ctypes.byref(vis)))
    assert painted > 0 and vis.value > 5
    raw = fb.raw

    # opacity: 0.5 red blended onto black => ~128 red
    assert _count_color(raw, (128, 0, 0, 255)) > 1000
    # visibility: hidden green box must NOT be painted
    assert _count_color(raw, (0, 255, 0, 255)) == 0
    # border-left gold bar present
    assert _count_color(raw, (0xF2, 0xC9, 0x7D, 255)) >= 60
    # blockquote default cyan accent bar present
    assert _count_color(raw, (0x38, 0xBD, 0xF8, 255)) > 20
    # right-aligned white text + underline pixels present on right half
    right_white = sum(1 for y in range(h) for x in range(100, 175) if _px(raw, w, x, y) == (255, 255, 255, 255))
    assert right_white > 10


# ---------------- Layout v8.1: hit-test (#249) ----------------


def test_layout_hit_test_stacking_and_edge_cases():
    lib = _layout_lib()
    xs = (ctypes.c_float * 3)(0.0, 20.0, 30.0)
    ys = (ctypes.c_float * 3)(0.0, 20.0, 30.0)
    ws = (ctypes.c_float * 3)(100.0, 50.0, 40.0)
    hs = (ctypes.c_float * 3)(100.0, 50.0, 40.0)
    vis = (ctypes.c_uint8 * 3)(1, 1, 0)  # box 2 invisible

    assert lib.xl_layout_hit_test(xs, ys, ws, hs, vis, 3, 35.0, 35.0) == 1
    assert lib.xl_layout_hit_test(xs, ys, ws, hs, vis, 3, 5.0, 5.0) == 0
    assert lib.xl_layout_hit_test(xs, ys, ws, hs, vis, 3, 150.0, 5.0) == -1
    assert lib.xl_layout_hit_test(xs, ys, ws, hs, None, 3, 35.0, 35.0) == 2
    assert lib.xl_layout_hit_test(None, ys, ws, hs, vis, 3, 10.0, 10.0) == -1
    assert lib.xl_layout_hit_test(xs, ys, ws, hs, vis, 0, 10.0, 10.0) == -1
    assert lib.xl_layout_hit_test(xs, ys, ws, hs, vis, 3, math.nan, 10.0) == -1


# ---------------- Shield v8.1: xl_url_rules_match (#256) ----------------


def test_url_rules_match_block_exception_and_bounds():
    lib = _shield_lib()
    rules = (
        b"! Comment line\n"
        b"[Adblock Plus 2.0]\n"
        b"||doubleclick.net^\n"
        b"||tracker.example.org^\n"
        b"||ads.site.com/banner^\n"
        b"@@||safe.tracker.example.org^\n"
    )

    def match(url: bytes) -> int:
        return int(lib.xl_url_rules_match(url, len(url), rules, len(rules)))

    assert match(b"https://ads.doubleclick.net/pixel") == 1
    assert match(b"http://doubleclick.net/") == 1
    assert match(b"https://tracker.example.org/collect") == 1
    assert match(b"https://safe.tracker.example.org/ok") == 0
    assert match(b"https://ads.site.com/banner/img.png") == 1
    assert match(b"https://ads.site.com/articles/1") == 0
    assert match(b"https://notdoubleclick.net/") == 0
    assert match(b"https://github.com/bahira/xeno-browser") == 0

    assert lib.xl_url_rules_match(None, 0, rules, len(rules)) == 0
    assert lib.xl_url_rules_match(b"https://doubleclick.net", 23, None, 0) == 0
