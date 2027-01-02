"""Comprehensive ctypes tests for XENO-Browser v8.2.0 XL-Engine backlog APIs."""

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


def _dom_lib() -> ctypes.CDLL:
    lib = _load("xl_dom")
    if lib is None:
        pytest.skip("Native xl_dom library not built")
    lib.xl_dom_extract_meta.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    lib.xl_dom_extract_meta.restype = ctypes.c_size_t
    lib.xl_dom_query_selector_all.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_size_t,
    ]
    lib.xl_dom_query_selector_all.restype = ctypes.c_size_t
    return lib


def _css_lib() -> ctypes.CDLL:
    lib = _load("xl_css")
    if lib is None:
        pytest.skip("Native xl_css library not built")
    lib.xl_css_filter_media.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_float,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_css_filter_media.restype = ctypes.c_size_t
    lib.xl_css_match_pseudo.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t]
    lib.xl_css_match_pseudo.restype = ctypes.c_int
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


def _px(buf: bytes, w: int, x: int, y: int) -> tuple[int, int, int, int]:
    i = (y * w + x) * 4
    return (buf[i], buf[i + 1], buf[i + 2], buf[i + 3])


def _count_color(buf: bytes, target: tuple[int, int, int, int]) -> int:
    hits = 0
    for i in range(0, len(buf), 4):
        if (buf[i], buf[i + 1], buf[i + 2], buf[i + 3]) == target:
            hits += 1
    return hits


def _parse_kv_lines(raw: bytes) -> tuple[dict[str, str], list[str]]:
    kv: dict[str, str] = {}
    links: list[str] = []
    for line in raw.decode("utf-8").splitlines():
        assert "=" in line
        k, v = line.split("=", 1)
        if k == "LINK":
            links.append(v)
        else:
            kv[k] = v
    return kv, links


# ---------------- #257: xl_dom_extract_meta ----------------


def test_dom_extract_meta_full_and_cap_links():
    lib = _dom_lib()
    anchors = "".join(f'<a href="https://ex.com/{i}">L{i}</a>' for i in range(12))
    html = (
        "<html><head>"
        "<!-- <title>Ignored Comment</title> -->"
        "<script>var fake = '<a href=\"https://evil.example/x\">bad</a>';</script>"
        "<style>.x { content: '<meta name=\"description\" content=\"bad\">'; }</style>"
        "<TITLE>  XENO &amp; XL\n  Engine &#x21; </TITLE>"
        '<meta name="description" content="Pure C99 &quot;fast&quot; engine">'
        '<meta property="og:title" content="OG XENO">'
        '<meta property="og:description" content="OG Desc">'
        '<link rel="canonical" href="https://xeno.dev/home">'
        '<link rel="alternate" type="application/rss+xml" href="https://xeno.dev/rss.xml">'
        "</head><body>" + anchors + "</body></html>"
    ).encode("utf-8")

    out = ctypes.create_string_buffer(4096)
    n = int(lib.xl_dom_extract_meta(html, len(html), out, len(out)))
    assert n > 0
    kv, links = _parse_kv_lines(out.raw[:n])
    assert kv["TITLE"] == "XENO & XL Engine !"
    assert kv["DESC"] == 'Pure C99 "fast" engine'
    assert kv["OG_TITLE"] == "OG XENO"
    assert kv["OG_DESC"] == "OG Desc"
    assert kv["CANONICAL"] == "https://xeno.dev/home"
    assert kv["FEED"] == "https://xeno.dev/rss.xml"
    assert kv["LINK_COUNT"] == "12"
    assert len(links) == 8
    assert links[0] == "https://ex.com/0"
    assert links[7] == "https://ex.com/7"


def test_dom_extract_meta_malformed_and_edge_cases():
    lib = _dom_lib()
    out = ctypes.create_string_buffer(512)

    assert lib.xl_dom_extract_meta(None, 0, out, len(out)) == 0
    assert lib.xl_dom_extract_meta(b"<title>Hi</title>", 17, None, 0) == 0
    assert lib.xl_dom_extract_meta(b"<title>Hi</title>", 17, out, 0) == 0
    assert lib.xl_dom_extract_meta(b"", 0, out, len(out)) == 0

    # Truncated HTML without closing tags / quotes must not crash or emit partial lines
    trunc = b'<title>Partial Title</title><meta name="description" content="unterm'
    n = int(lib.xl_dom_extract_meta(trunc, len(trunc), out, len(out)))
    kv, links = _parse_kv_lines(out.raw[:n])
    assert kv["TITLE"] == "Partial Title"
    assert "DESC" not in kv
    assert kv["LINK_COUNT"] == "0"
    assert links == []

    # Tiny buffer emits nothing rather than overflowing
    tiny = ctypes.create_string_buffer(4)
    assert lib.xl_dom_extract_meta(trunc, len(trunc), tiny, 4) == 0


# ---------------- #255: xl_dom_query_selector_all ----------------


def test_dom_query_selector_all_variants_and_skipping():
    lib = _dom_lib()
    html = (
        b"<!-- <div class='card'>comment</div> -->"
        b"<script><div class='card' id='fake'>in script</div></script>"
        b"<style>.card { color: red; } <p id='s'>in style</p></style>"
        b"<div id='hero' class='card lead'>A</div>"
        b"<p class='card'>B</p>"
        b"<DIV class='other card'>C</DIV>"
        b"<span id='hero2'>D</span>"
    )

    def query(sel: bytes, cap: int = 16) -> tuple[int, list[int]]:
        arr = (ctypes.c_uint32 * max(cap, 1))()
        cnt = int(lib.xl_dom_query_selector_all(html, len(html), sel, len(sel), arr if cap > 0 else None, cap))
        return cnt, [int(arr[i]) for i in range(min(cnt, cap))]

    cnt, offs = query(b"div")
    assert cnt == 2
    assert html[offs[0] : offs[0] + 4] == b"<div"
    assert html[offs[1] : offs[1] + 4] == b"<DIV"

    cnt, offs = query(b".card")
    assert cnt == 3
    assert [html[o : o + 4] for o in offs] == [b"<div", b"<p c", b"<DIV"]

    cnt, offs = query(b"#hero")
    assert cnt == 1
    assert html[offs[0] : offs[0] + 14] == b"<div id='hero'"

    cnt, offs = query(b"div.card")
    assert cnt == 2
    assert [html[o : o + 4] for o in offs] == [b"<div", b"<DIV"]

    cnt, offs = query(b"div#hero")
    assert cnt == 1
    assert html[offs[0] : offs[0] + 14] == b"<div id='hero'"

    cnt, offs = query(b"p#hero")
    assert cnt == 0

    cnt, offs = query(b"*")
    # script, style, div#hero, p.card, DIV.other.card, span#hero2
    assert cnt == 6

    # Count-only with NULL buffer & cap=0
    cnt_only, _ = query(b".card", cap=0)
    assert cnt_only == 3

    # Edge cases: NULL, empty, invalid selectors
    assert lib.xl_dom_query_selector_all(None, 0, b"div", 3, None, 0) == 0
    assert lib.xl_dom_query_selector_all(html, len(html), None, 0, None, 0) == 0
    assert lib.xl_dom_query_selector_all(html, len(html), b"div p", 5, None, 0) == 0
    assert lib.xl_dom_query_selector_all(html, len(html), b".", 1, None, 0) == 0
    assert lib.xl_dom_query_selector_all(html, len(html), b"#", 1, None, 0) == 0


# ---------------- #108: xl_css_filter_media ----------------


def test_css_filter_media_widths_color_scheme_and_nesting():
    lib = _css_lib()
    css = (
        b"body { margin: 0; }\n"
        b"/* lead */ @media (max-width: 600px) { .mobile { display: block; } }\n"
        b"@media (min-width: 800px) { .desktop { display: flex; } }\n"
        b"@media (prefers-color-scheme: dark) {\n"
        b"  body { color: white; }\n"
        b"  @media (min-width: 900px) { .wide-dark { padding: 8px; } }\n"
        b"}\n"
        b"@media (prefers-color-scheme: light) { body { color: black; } }\n"
        b"@media print { .no-print { display: none; } }\n"
    )
    out = ctypes.create_string_buffer(4096)

    def filt(vw: float, dark: int) -> str:
        n = int(lib.xl_css_filter_media(css, len(css), vw, dark, out, len(out)))
        assert n > 0
        return out.raw[:n].decode("utf-8")

    # Mobile + light
    m_light = filt(480.0, 0)
    assert "margin: 0;" in m_light
    assert ".mobile" in m_light
    assert ".desktop" not in m_light
    assert "color: white;" not in m_light
    assert "color: black;" in m_light
    assert ".wide-dark" not in m_light
    assert ".no-print" not in m_light

    # Wide + dark
    w_dark = filt(1024.0, 1)
    assert "margin: 0;" in w_dark
    assert ".mobile" not in w_dark
    assert ".desktop" in w_dark
    assert "color: white;" in w_dark
    assert ".wide-dark" in w_dark
    assert "color: black;" not in w_dark
    assert ".no-print" not in w_dark

    # NaN viewport disables width queries while preserving top-level & prefers-color-scheme
    nan_dark = filt(math.nan, 1)
    assert "margin: 0;" in nan_dark
    assert ".mobile" not in nan_dark
    assert ".desktop" not in nan_dark
    assert "color: white;" in nan_dark

    # Edge cases
    assert lib.xl_css_filter_media(None, 0, 800.0, 0, out, len(out)) == 0
    assert lib.xl_css_filter_media(css, len(css), 800.0, 0, None, 0) == 0
    tiny = ctypes.create_string_buffer(4)
    assert lib.xl_css_filter_media(css, len(css), 800.0, 0, tiny, 4) == 0


# ---------------- #107: xl_css_match_pseudo ----------------


def test_css_match_pseudo_semantics():
    lib = _css_lib()

    def m(p: bytes, idx: int, total: int) -> int:
        return int(lib.xl_css_match_pseudo(p, len(p), idx, total))

    assert m(b"first-child", 0, 4) == 1
    assert m(b":first-child", 0, 4) == 1
    assert m(b"first-child", 1, 4) == 0

    assert m(b"last-child", 3, 4) == 1
    assert m(b"last-child", 2, 4) == 0

    assert m(b"only-child", 0, 1) == 1
    assert m(b"only-child", 0, 2) == 0

    # 1-based CSS semantics: child_idx=0 -> nth-child(1) / odd
    assert m(b"nth-child(odd)", 0, 5) == 1
    assert m(b"nth-child(odd)", 1, 5) == 0
    assert m(b"nth-child(even)", 1, 5) == 1
    assert m(b"nth-child(even)", 2, 5) == 0
    assert m(b"nth-child(1)", 0, 5) == 1
    assert m(b"nth-child(3)", 2, 5) == 1
    assert m(b"nth-child( 3 )", 2, 5) == 1
    assert m(b"nth-child(3)", 3, 5) == 0
    assert m(b"nth-child(0)", 0, 5) == 0

    # Bounds / NULL / malformed
    assert lib.xl_css_match_pseudo(None, 0, 0, 1) == 0
    assert m(b"first-child", 0, 0) == 0
    assert m(b"first-child", 4, 4) == 0
    assert m(b"nth-child(abc)", 0, 4) == 0
    assert m(b"hover", 0, 4) == 0


# ---------------- #52: overflow: hidden clipping ----------------


def test_layout_overflow_hidden_clips_child_strictly():
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b"body { background: #000000; padding: 0; }"
        b".clip { width: 60px; height: 40px; overflow: hidden; background: #101010; }"
        b".child { width: 140px; height: 100px; background: #ff0000; }"
        b"</style></head><body>"
        b"<div class='clip'><div class='child'></div></div>"
        b"</body></html>"
    )
    w, h = 160, 120
    fb = ctypes.create_string_buffer(w * h * 4)
    vis = ctypes.c_size_t(0)
    assert lib.xl_layout_paint_doc(html, len(html), None, 0, fb, w, h, 0.0, ctypes.byref(vis)) > 0
    raw = fb.raw

    # Inside parent [0..59] x [0..39]: child red must appear
    assert _px(raw, w, 10, 10) == (255, 0, 0, 255)
    assert _px(raw, w, 59, 39) == (255, 0, 0, 255)
    # Strictly outside parent: ZERO red pixels may leak!
    leaked = sum(
        1
        for y in range(h)
        for x in range(w)
        if (x >= 60 or y >= 40) and _px(raw, w, x, y) == (255, 0, 0, 255)
    )
    assert leaked == 0


# ---------------- #53 & #54: position: relative/absolute + z-index ----------------


def test_layout_position_absolute_relative_and_z_index():
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b"body { background: #000000; padding: 0; }"
        b".stage { position: relative; left: 10px; top: 20px; width: 160px; height: 100px; background: #111111; }"
        b".hi { position: absolute; left: 15px; top: 10px; width: 60px; height: 40px; background: #ff0000; z-index: 10; }"
        b".lo { position: absolute; left: 15px; top: 10px; width: 60px; height: 40px; background: #0000ff; z-index: 1; }"
        b"</style></head><body>"
        b"<div class='stage'><div class='hi'></div><div class='lo'></div></div>"
        b"</body></html>"
    )
    cap = 16
    xs = (ctypes.c_float * cap)()
    ys = (ctypes.c_float * cap)()
    ws = (ctypes.c_float * cap)()
    hs = (ctypes.c_float * cap)()
    cs = (ctypes.c_uint32 * cap)()
    vis_arr = (ctypes.c_uint8 * cap)()
    n = int(lib.xl_layout_doc_boxes(html, len(html), None, 0, 200.0, 0.0, 150.0, xs, ys, ws, hs, cs, vis_arr, cap))
    # html(0), body(1), stage(2), hi(3), lo(4)
    assert n == 5
    assert abs(xs[2] - 10.0) < 0.1 and abs(ys[2] - 20.0) < 0.1
    assert abs(xs[3] - 25.0) < 0.1 and abs(ys[3] - 30.0) < 0.1
    assert abs(xs[4] - 25.0) < 0.1 and abs(ys[4] - 30.0) < 0.1

    w, h = 200, 150
    fb = ctypes.create_string_buffer(w * h * 4)
    vis = ctypes.c_size_t(0)
    assert lib.xl_layout_paint_doc(html, len(html), None, 0, fb, w, h, 0.0, ctypes.byref(vis)) > 0
    # Even though .lo appears AFTER .hi in DOM, .hi has higher z-index (10 > 1), so red paints on top!
    assert _px(fb.raw, w, 40, 45) == (255, 0, 0, 255)


# ---------------- #55: table/tr/td/th equal-column row grid ----------------


def test_layout_table_equal_columns_and_stacked_rows():
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b"body { padding: 0; }"
        b"table { width: 300px; margin: 0; }"
        b"th, td { height: 24px; }"
        b"</style></head><body>"
        b"<table>"
        b"<tr><th>A</th><th>B</th><th>C</th></tr>"
        b"<tr><td>1</td><td>2</td><td>3</td></tr>"
        b"</table></body></html>"
    )
    cap = 16
    xs = (ctypes.c_float * cap)()
    ys = (ctypes.c_float * cap)()
    ws = (ctypes.c_float * cap)()
    hs = (ctypes.c_float * cap)()
    cs = (ctypes.c_uint32 * cap)()
    vis = (ctypes.c_uint8 * cap)()
    n = int(lib.xl_layout_doc_boxes(html, len(html), None, 0, 400.0, 0.0, 300.0, xs, ys, ws, hs, cs, vis, cap))
    # html(0), body(1), table(2), tr1(3), th(4), th(5), th(6), tr2(7), td(8), td(9), td(10)
    assert n == 11
    # Row 1 cells divide 300px evenly (100px each) side-by-side
    for ci, idx in enumerate((4, 5, 6)):
        assert abs(ws[idx] - 100.0) < 0.2
        assert abs(xs[idx] - (ci * 100.0)) < 0.2
        assert abs(ys[idx] - ys[3]) < 0.2
    # Row 2 stacked cleanly below Row 1
    assert ys[7] >= ys[3] + hs[3] - 0.1
    for ci, idx in enumerate((8, 9, 10)):
        assert abs(ws[idx] - 100.0) < 0.2
        assert abs(xs[idx] - (ci * 100.0)) < 0.2
        assert abs(ys[idx] - ys[7]) < 0.2


# ---------------- #56: img placeholder box + width/height + alt ----------------


def test_layout_img_placeholder_attrs_and_alt_text():
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b"body { background: #000000; padding: 0; }"
        b"img { background: #102030; color: #ffffff; }"
        b"</style></head><body>"
        b"<img width='160' height='48' alt='IMG'>"
        b"<img alt='DEF'>"
        b"</body></html>"
    )
    cap = 8
    xs = (ctypes.c_float * cap)()
    ys = (ctypes.c_float * cap)()
    ws = (ctypes.c_float * cap)()
    hs = (ctypes.c_float * cap)()
    cs = (ctypes.c_uint32 * cap)()
    vis_arr = (ctypes.c_uint8 * cap)()
    n = int(lib.xl_layout_doc_boxes(html, len(html), None, 0, 400.0, 0.0, 300.0, xs, ys, ws, hs, cs, vis_arr, cap))
    # html(0), body(1), img1(2), img2(3)
    assert n == 4
    assert abs(ws[2] - 160.0) < 0.1 and abs(hs[2] - 48.0) < 0.1
    assert abs(ws[3] - 120.0) < 0.1 and abs(hs[3] - 60.0) < 0.1

    w, h = 240, 140
    fb = ctypes.create_string_buffer(w * h * 4)
    vis = ctypes.c_size_t(0)
    assert lib.xl_layout_paint_doc(html, len(html), None, 0, fb, w, h, 0.0, ctypes.byref(vis)) > 0
    # Alt text glyphs painted in pure white inside placeholder boxes
    assert _count_color(fb.raw, (255, 255, 255, 255)) > 15
