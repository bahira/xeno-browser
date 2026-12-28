import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_layout_lib():
    ext = ".dll" if sys.platform == "win32" else (".dylib" if sys.platform == "darwin" else ".so")
    prefix = "" if sys.platform == "win32" else "lib"
    path = os.path.join(ROOT, "kernels", f"{prefix}xl_layout{ext}")
    lib = ctypes.CDLL(path)
    lib.xl_layout_collapse_margins.argtypes = [
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.c_size_t,
    ]
    lib.xl_layout_collapse_margins.restype = ctypes.c_size_t
    lib.xl_layout_doc_boxes.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    lib.xl_layout_doc_boxes.restype = ctypes.c_size_t
    lib.xl_layout_paint_doc.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_float,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    lib.xl_layout_paint_doc.restype = ctypes.c_int
    return lib


def test_xl_layout_margin_collapsing():
    lib = _load_layout_lib()
    mt = (ctypes.c_float * 4)(10.0, 12.0, 20.0, -4.0)
    mb = (ctypes.c_float * 4)(24.0, 8.0, 10.0, 0.0)
    ht = (ctypes.c_float * 4)(30.0, 40.0, 20.0, 10.0)
    yt = (ctypes.c_float * 4)()
    yb = (ctypes.c_float * 4)()

    assert lib.xl_layout_collapse_margins(mt, mb, ht, yt, yb, 4) == 4
    assert yt[0] == 10.0 and yb[0] == 40.0
    # max(mb[0]=24, mt[1]=12) = 24 -> 40 + 24 = 64
    assert yt[1] == 64.0 and yb[1] == 104.0
    # max(mb[1]=8, mt[2]=20) = 20 -> 104 + 20 = 124
    assert yt[2] == 124.0 and yb[2] == 144.0
    # mixed sign: mb[2]=10 + mt[3]=-4 = +6 -> 144 + 6 = 150
    assert yt[3] == 150.0 and yb[3] == 160.0


def test_xl_layout_doc_css_display_none_and_inline_wrap():
    lib = _load_layout_lib()
    html = (
        b"<html><head><title>Skip</title></head><body>"
        b"<div class='hidden'>nope</div>"
        b"<div id='box'><span>hello world</span><span>second span</span></div>"
        b"<p style='height: 30px; margin-top: 20px; background: #f2c97d;'>ok</p>"
        b"</body></html>"
    )
    css = (
        b".hidden { display: none; }"
        b"#box { width: 220px; padding: 10px; margin-bottom: 12px; background: #102030; }"
        b"span { width: 120px; height: 18px; }"
    )
    cap = 64
    xs = (ctypes.c_float * cap)()
    ys = (ctypes.c_float * cap)()
    ws = (ctypes.c_float * cap)()
    hs = (ctypes.c_float * cap)()
    cs = (ctypes.c_uint32 * cap)()
    vis = (ctypes.c_uint8 * cap)()

    n = lib.xl_layout_doc_boxes(html, len(html), css, len(css), 800.0, 0.0, 600.0, xs, ys, ws, hs, cs, vis, cap)
    # html, body, #box, span1, span2, p (head/title/.hidden excluded)
    assert n == 6
    # #box width = 220 + pad(10+10) = 240
    assert abs(ws[2] - 240.0) < 0.01
    assert cs[2] == 0xFF102030
    # span1 (120) and span2 (120) exceed #box content_w (220), so span2 wraps onto line 2!
    assert abs(xs[3] - xs[4]) < 0.01
    assert ys[4] > ys[3]
    # p color comes from inline style #f2c97d
    assert cs[5] == 0xFFF2C97D
    # margin collapse between #box (mb=12) and p (mt=20) => gap 20
    assert abs(ys[5] - (ys[2] + hs[2] + 20.0)) < 0.01


def test_xl_layout_paint_doc_and_bounds():
    lib = _load_layout_lib()
    html = b"<body><div style='width:200px;height:100px;background:#f2c97d;'></div></body>"
    fb = ctypes.create_string_buffer(320 * 200 * 4)
    vis = ctypes.c_size_t(0)
    painted = lib.xl_layout_paint_doc(html, len(html), None, 0, fb, 320, 200, 0.0, ctypes.byref(vis))
    assert vis.value == 2  # body + div
    assert painted == 2
    # Div starts at (24, 16) due to body default padding (pl=24, pt=16)
    off = (20 * 320 + 30) * 4
    px = tuple(fb.raw[off : off + 4])
    # xl_paint_boxes stores (sr, sg, sb, sa) = (0xF2, 0xC9, 0x7D, 0xFF)
    assert px == (0xF2, 0xC9, 0x7D, 0xFF)

    # Null / empty / zero-dim safety
    assert lib.xl_layout_collapse_margins(None, None, None, None, None, 0) == 0
    assert lib.xl_layout_doc_boxes(None, 0, None, 0, 800.0, 0.0, 600.0, None, None, None, None, None, None, 0) == 0
    assert lib.xl_layout_paint_doc(html, len(html), None, 0, None, 0, 0, 0.0, ctypes.byref(vis)) == 0
    assert vis.value == 0
