"""Targeted tests for XENO-Browser v11.0.0 XL-Engine C99 kernels and CSP reader."""

from __future__ import annotations

import ctypes
import hashlib
import math
import os
import sys
import zlib
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_offline_reader
from xvm_mmap_vault import XVMMmapVault

_WIN_SAFE_DLL_MODE = 0x00001100
_CSP_META = (
    "<meta http-equiv=\"Content-Security-Policy\" "
    "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:;\">"
)

_GLYPH_SLOTS = 64
_GLYPH_MAX_PIX = 34 * 34


class _GlyphEntry(ctypes.Structure):
    _fields_ = [
        ("last_used", ctypes.c_uint32),
        ("valid", ctypes.c_uint8),
        ("ch", ctypes.c_uint8),
        ("scale", ctypes.c_uint8),
        ("qx", ctypes.c_uint8),
        ("qy", ctypes.c_uint8),
        ("w", ctypes.c_uint8),
        ("h", ctypes.c_uint8),
        ("pad", ctypes.c_uint8),
        ("cov", ctypes.c_uint8 * _GLYPH_MAX_PIX),
    ]


class _GlyphCache(ctypes.Structure):
    _fields_ = [
        ("clock", ctypes.c_uint32),
        ("hits", ctypes.c_uint32),
        ("misses", ctypes.c_uint32),
        ("slots", _GlyphEntry * _GLYPH_SLOTS),
    ]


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
    lib.xl_css_parse_grid_cols.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    lib.xl_css_parse_grid_cols.restype = ctypes.c_size_t
    lib.xl_css_parse_transform.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
    ]
    lib.xl_css_parse_transform.restype = ctypes.c_int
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


def _paint_lib() -> ctypes.CDLL:
    lib = _load("xl_paint")
    if lib is None:
        pytest.skip("Native xl_paint library not built")
    lib.xl_paint_svg_path.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
    ]
    lib.xl_paint_svg_path.restype = ctypes.c_int
    lib.xl_paint_text_aa.argtypes = [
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
    lib.xl_paint_text_aa.restype = ctypes.c_size_t
    lib.xl_glyph_cache_init.argtypes = [ctypes.POINTER(_GlyphCache)]
    lib.xl_glyph_cache_init.restype = None
    lib.xl_glyph_cache_draw_text.argtypes = [
        ctypes.POINTER(_GlyphCache),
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
    lib.xl_glyph_cache_draw_text.restype = ctypes.c_size_t
    lib.xl_paint_gradient_v_dithered.argtypes = [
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
    lib.xl_paint_gradient_v_dithered.restype = ctypes.c_int
    lib.xl_paint_resample_bilinear.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    lib.xl_paint_resample_bilinear.restype = ctypes.c_int
    lib.xl_paint_resample_lanczos2.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    lib.xl_paint_resample_lanczos2.restype = ctypes.c_int
    return lib


def _media_lib() -> ctypes.CDLL:
    lib = _load("xeno_media")
    if lib is None:
        pytest.skip("Native xeno_media library not built")
    lib.xeno_media_tile_delta_bound.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
    lib.xeno_media_tile_delta_bound.restype = ctypes.c_size_t
    lib.xeno_media_pack_tile_delta.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xeno_media_pack_tile_delta.restype = ctypes.c_size_t
    lib.xeno_media_unpack_tile_delta.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.xeno_media_unpack_tile_delta.restype = ctypes.c_int
    return lib


def _px(buf: bytes | bytearray, w: int, x: int, y: int) -> tuple[int, int, int, int]:
    i = (y * w + x) * 4
    return (buf[i], buf[i + 1], buf[i + 2], buf[i + 3])


def _make_pattern(w: int, h: int, bpp: int, seed: int = 0) -> bytes:
    buf = bytearray(w * h * bpp)
    for y in range(h):
        for x in range(w):
            idx = (y * w + x) * bpp
            buf[idx] = (x * 7 + y * 3 + seed) & 0xFF
            if bpp >= 3:
                buf[idx + 1] = ((x ^ y) * 5 + seed * 3) & 0xFF
                buf[idx + 2] = (y * 11 + seed) & 0xFF
            if bpp == 4:
                buf[idx + 3] = 255
    return bytes(buf)


def _layout_boxes(html: bytes, vw: float = 620.0, vh: float = 400.0) -> list[tuple[float, float, float, float]]:
    lib = _layout_lib()
    cap = 32
    xs = (ctypes.c_float * cap)()
    ys = (ctypes.c_float * cap)()
    ws = (ctypes.c_float * cap)()
    hs = (ctypes.c_float * cap)()
    cs = (ctypes.c_uint32 * cap)()
    vs = (ctypes.c_uint8 * cap)()
    n = int(lib.xl_layout_doc_boxes(html, len(html), None, 0, vw, 0.0, vh, xs, ys, ws, hs, cs, vs, cap))
    return [(xs[i], ys[i], ws[i], hs[i]) for i in range(min(n, cap))]


# ---------------- #106: CSS display: grid ----------------


def test_css_parse_grid_cols_variants_and_bounds() -> None:
    lib = _css_lib()
    vals = (ctypes.c_float * 16)()
    frs = (ctypes.c_uint8 * 16)()

    spec = b"100px repeat(2, 1fr) 2rem"
    n = int(lib.xl_css_parse_grid_cols(spec, len(spec), vals, frs, 16))
    assert n == 4
    assert [round(vals[i], 2) for i in range(n)] == [100.0, 1.0, 1.0, 32.0]
    assert [frs[i] for i in range(n)] == [0, 1, 1, 0]

    # Multi-track repeat + cap clipping
    spec2 = b"REPEAT(3, 50px 2fr)"
    n2 = int(lib.xl_css_parse_grid_cols(spec2, len(spec2), vals, frs, 4))
    assert n2 == 4
    assert [round(vals[i], 2) for i in range(n2)] == [50.0, 2.0, 50.0, 2.0]
    assert [frs[i] for i in range(n2)] == [0, 1, 0, 1]

    # Rejections & invalid repeat count
    assert int(lib.xl_css_parse_grid_cols(None, 4, vals, frs, 4)) == 0
    assert int(lib.xl_css_parse_grid_cols(b"repeat(999, 1fr)", 16, vals, frs, 16)) == 0
    assert int(lib.xl_css_parse_grid_cols(b"repeat(0, 1fr)", 14, vals, frs, 16)) == 0
    assert int(lib.xl_css_parse_grid_cols(b"0fr -5px auto", 13, vals, frs, 16)) == 0


def test_layout_display_grid_tracks_gap_and_paint() -> None:
    html = (
        b"<style>body{margin:0;padding:0;}"
        b".g{display:grid;grid-template-columns:100px repeat(2, 1fr);gap:12px 10px;width:620px;}"
        b".it{height:40px;background:#38bdf8;}</style>"
        b"<body><div class='g'>"
        b"<div class='it'>A</div><div class='it'>B</div><div class='it'>C</div>"
        b"<div class='it'>D</div><div class='it'>E</div>"
        b"<div style='display:none'>H</div>"
        b"<div class='it'>F</div>"
        b"</div></body>"
    )
    boxes = _layout_boxes(html, vw=620.0, vh=400.0)
    assert len(boxes) == 8  # body, .g, 6 items
    # Available = 620, fixed = 100, col_gaps = 2*10 = 20 -> rem = 500 -> 1fr = 250
    for i, (ex, ey, ew, eh) in enumerate(
        [
            (0.0, 0.0, 100.0, 40.0),
            (110.0, 0.0, 250.0, 40.0),
            (370.0, 0.0, 250.0, 40.0),
            (0.0, 52.0, 100.0, 40.0),
            (110.0, 52.0, 250.0, 40.0),
            (370.0, 52.0, 250.0, 40.0),
        ]
    ):
        gx, gy, gw, gh = boxes[2 + i]
        assert math.isclose(gx, ex, abs_tol=0.1)
        assert math.isclose(gy, ey, abs_tol=0.1)
        assert math.isclose(gw, ew, abs_tol=0.1)
        assert math.isclose(gh, eh, abs_tol=0.1)
    # Grid container height = 40 + 12 + 40 = 92
    assert math.isclose(boxes[1][3], 92.0, abs_tol=0.1)

    # Visual paint sanity
    lib = _layout_lib()
    fb = ctypes.create_string_buffer(620 * 120 * 4)
    vis = ctypes.c_size_t(0)
    assert int(lib.xl_layout_paint_doc(html, len(html), None, 0, fb, 620, 120, 0.0, ctypes.byref(vis))) > 0
    assert vis.value >= 7
    assert _px(fb.raw, 620, 150, 20) == (0x38, 0xBD, 0xF8, 255)
    assert _px(fb.raw, 620, 105, 20)[0] != 0x38  # column gap left unpainted by item


# ---------------- #109: xl_paint_svg_path ----------------


def test_paint_svg_path_commands_aa_and_clip() -> None:
    lib = _paint_lib()
    w, h = 160, 140
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    # Exercise M, m, L, l, H, h, V, v, Q, C, Z
    path_d = b"M 20 20 H 80 l 20 20 v 20 Q 110 100 60 110 C 30 115 15 80 20 40 Z"
    rc = int(lib.xl_paint_svg_path(fbuf, w, h, path_d, len(path_d), 0xCC38BDF8, 0xFFF2C97D, 3.0, 10.0, 10.0, 110.0, 110.0))
    assert rc == 1

    # Interior fill hit and AA edge values present
    assert _px(fb, w, 55, 60)[3] >= 200
    alphas = {fb[i + 3] for i in range(0, len(fb), 4)}
    assert any(0 < a < 255 for a in alphas)

    # Strictly zero leaked pixels outside scissor clip [10, 120) x [10, 120)
    leaked = sum(
        1
        for y in range(h)
        for x in range(w)
        if not (10 <= x < 120 and 10 <= y < 120) and _px(fb, w, x, y) != (0, 0, 0, 0)
    )
    assert leaked == 0

    # Translucent stroke joint must not double-blend above stroke alpha (0x80)
    fb_s = bytearray(80 * 80 * 4)
    fb_sbuf = (ctypes.c_char * len(fb_s)).from_buffer(fb_s)
    corner = b"M 15 40 H 45 V 15"
    assert int(lib.xl_paint_svg_path(fb_sbuf, 80, 80, corner, len(corner), 0x00000000, 0x80FFFFFF, 6.0, 0.0, 0.0, 80.0, 80.0)) == 1
    assert max(fb_s[i + 3] for i in range(0, len(fb_s), 4)) == 0x80

    # Invalid / safety rejections
    assert int(lib.xl_paint_svg_path(None, w, h, path_d, len(path_d), 0xFFFFFFFF, 0, 0.0, 0, 0, w, h)) == 0
    assert int(lib.xl_paint_svg_path(fbuf, w, h, b"", 0, 0xFFFFFFFF, 0, 0.0, 0, 0, w, h)) == 0
    assert int(lib.xl_paint_svg_path(fbuf, w, h, b"X 1 2", 5, 0xFFFFFFFF, 0, 0.0, 0, 0, w, h)) == 0
    assert int(lib.xl_paint_svg_path(fbuf, w, h, path_d, len(path_d), 0x00FFFFFF, 0xFFFFFFFF, math.nan, 0, 0, w, h)) == 0
    assert int(lib.xl_paint_svg_path(fbuf, w, h, b"M 1 1 " * 12000, 72000, 0xFFFFFFFF, 0, 0.0, 0, 0, w, h)) == 0


# ---------------- #112: CSS 2D transform ----------------


def test_css_parse_transform_and_layout_application() -> None:
    lib = _css_lib()
    tx, ty, sx, sy = ctypes.c_float(99), ctypes.c_float(99), ctypes.c_float(99), ctypes.c_float(99)

    s1 = b"translate(10px, 20px) scale(2, 1.5)"
    assert int(lib.xl_css_parse_transform(s1, len(s1), ctypes.byref(tx), ctypes.byref(ty), ctypes.byref(sx), ctypes.byref(sy))) == 1
    assert (tx.value, ty.value, sx.value, sy.value) == (10.0, 20.0, 2.0, 1.5)

    # Order matters: scale(2, 1.5) translate(10px, 20px) -> tx=20, ty=30
    s2 = b"scale(2, 1.5) translate(10px, 20px)"
    assert int(lib.xl_css_parse_transform(s2, len(s2), ctypes.byref(tx), ctypes.byref(ty), ctypes.byref(sx), ctypes.byref(sy))) == 1
    assert (tx.value, ty.value, sx.value, sy.value) == (20.0, 30.0, 2.0, 1.5)

    # Identity + single-axis helpers
    assert int(lib.xl_css_parse_transform(b"none", 4, ctypes.byref(tx), ctypes.byref(ty), ctypes.byref(sx), ctypes.byref(sy))) == 1
    assert (tx.value, ty.value, sx.value, sy.value) == (0.0, 0.0, 1.0, 1.0)
    s3 = b"translateX(1rem) translateY(-4px) scaleX(0.5) scaleY(3)"
    assert int(lib.xl_css_parse_transform(s3, len(s3), ctypes.byref(tx), ctypes.byref(ty), ctypes.byref(sx), ctypes.byref(sy))) == 1
    assert (tx.value, ty.value, sx.value, sy.value) == (16.0, -4.0, 0.5, 3.0)

    # Invalid transforms must fail without mutating out-params
    tx.value, ty.value, sx.value, sy.value = 7.0, 8.0, 9.0, 10.0
    for bad in [b"rotate(45deg)", b"translate(10%)", b"scale(abc)", b"translate(1, 2", b""]:
        assert int(lib.xl_css_parse_transform(bad, len(bad), ctypes.byref(tx), ctypes.byref(ty), ctypes.byref(sx), ctypes.byref(sy))) == 0
    assert (tx.value, ty.value, sx.value, sy.value) == (7.0, 8.0, 9.0, 10.0)

    # Layout application on parent + nested child
    html = (
        b"<style>body{margin:0;padding:0;}"
        b".p{width:100px;height:50px;transform:translate(25px, 15px) scale(2, 1.5);}"
        b".c{width:30px;height:20px;margin-left:10px;}</style>"
        b"<body><div class='p'><div class='c'>X</div></div></body>"
    )
    boxes = _layout_boxes(html, vw=400.0, vh=300.0)
    assert len(boxes) == 3
    assert boxes[1] == pytest.approx((25.0, 15.0, 200.0, 75.0), abs=0.1)
    assert boxes[2] == pytest.approx((45.0, 15.0, 60.0, 30.0), abs=0.1)


# ---------------- #343: Rasterized glyph LRU cache ----------------


def test_glyph_cache_equivalence_hits_eviction_and_clip() -> None:
    lib = _paint_lib()
    w, h = 160, 60
    fb_ref = bytearray(w * h * 4)
    fb_cac = bytearray(w * h * 4)
    ref_b = (ctypes.c_char * len(fb_ref)).from_buffer(fb_ref)
    cac_b = (ctypes.c_char * len(fb_cac)).from_buffer(fb_cac)

    cache = _GlyphCache()
    lib.xl_glyph_cache_init(ctypes.byref(cache))
    assert (cache.hits, cache.misses) == (0, 0)

    txt = b"XENO-v11!"
    d_ref = int(lib.xl_paint_text_aa(ref_b, w, h, 10.25, 12.5, txt, len(txt), 0xFFF2C97D, 2, 10.0, 12.0, 130.0, 30.0))
    d_cac = int(lib.xl_glyph_cache_draw_text(ctypes.byref(cache), cac_b, w, h, 10.25, 12.5, txt, len(txt), 0xFFF2C97D, 2, 10.0, 12.0, 130.0, 30.0))
    assert d_cac == d_ref and d_cac > 0
    assert bytes(fb_cac) == bytes(fb_ref)
    first_misses = cache.misses
    first_hits = cache.hits
    assert first_misses == 8 and first_hits == 1  # '1' repeated once inside txt

    # Repeat draw hits every glyph without any new misses
    lib.xl_glyph_cache_draw_text(ctypes.byref(cache), cac_b, w, h, 10.25, 30.5, txt, len(txt), 0xFF38BDF8, 2, 10.0, 30.0, 130.0, 26.0)
    assert cache.misses == first_misses
    assert cache.hits == first_hits + len(txt)

    # Strictly clipped outside [10, 140) x [12, 56)
    leaked = sum(
        1
        for y in range(h)
        for x in range(w)
        if not (10 <= x < 140 and 12 <= y < 56) and _px(fb_cac, w, x, y) != (0, 0, 0, 0)
    )
    assert leaked == 0

    # LRU eviction: draw 70 distinct printable ASCII glyphs (> 64 slots) wrapped within 160x60 fb
    lib.xl_glyph_cache_init(ctypes.byref(cache))
    raw_chars = bytes(range(33, 103))  # 70 chars
    wrapped = b"\n".join(raw_chars[i : i + 16] for i in range(0, len(raw_chars), 16))
    lib.xl_glyph_cache_draw_text(ctypes.byref(cache), cac_b, w, h, 0.0, 0.0, wrapped, len(wrapped), 0xFFFFFFFF, 1, 0.0, 0.0, 160.0, 60.0)
    m_after = cache.misses
    assert m_after == 70
    # First char ('!') was evicted; redrawing it must miss, while newest char ('f') hits
    lib.xl_glyph_cache_draw_text(ctypes.byref(cache), cac_b, w, h, 0.0, 0.0, b"!", 1, 0xFFFFFFFF, 1, 0.0, 0.0, 40.0, 40.0)
    assert cache.misses == m_after + 1
    h_before = cache.hits
    lib.xl_glyph_cache_draw_text(ctypes.byref(cache), cac_b, w, h, 0.0, 0.0, raw_chars[-1:], 1, 0xFFFFFFFF, 1, 0.0, 0.0, 40.0, 40.0)
    assert cache.hits == h_before + 1

    # NULL cache & scale > 4 fallback still paint
    fb_fb = bytearray(80 * 80 * 4)
    fb_fbb = (ctypes.c_char * len(fb_fb)).from_buffer(fb_fb)
    assert int(lib.xl_glyph_cache_draw_text(None, fb_fbb, 80, 80, 2.0, 2.0, b"A", 1, 0xFFFFFFFF, 1, 0.0, 0.0, 80.0, 80.0)) == 1
    assert int(lib.xl_glyph_cache_draw_text(ctypes.byref(cache), fb_fbb, 80, 80, 2.0, 2.0, b"B", 1, 0xFFFFFFFF, 5, 0.0, 0.0, 80.0, 80.0)) == 1


# ---------------- #344: XMD1 inter-frame 64x64 tile delta codec ----------------


@pytest.mark.parametrize(("w", "h", "bpp"), [(256, 256, 4), (130, 67, 4), (65, 65, 3), (64, 13, 1)])
def test_xmd1_roundtrip_unchanged_partial_and_inplace(w: int, h: int, bpp: int) -> None:
    lib = _media_lib()
    prev = _make_pattern(w, h, bpp, seed=1)
    bound = int(lib.xeno_media_tile_delta_bound(w, h, bpp))
    assert bound > 40
    dst = ctypes.create_string_buffer(bound)

    # 1. Unchanged frame -> exact header (36) + 1 byte per tile
    n_tiles = ((w - 1) // 64 + 1) * ((h - 1) // 64 + 1)
    n_same = int(lib.xeno_media_pack_tile_delta(prev, prev, w, h, bpp, dst, bound))
    assert n_same == 36 + n_tiles
    assert dst.raw[:4] == b"XMD1"
    out = ctypes.create_string_buffer(len(prev))
    wo, ho, bo = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
    assert int(lib.xeno_media_unpack_tile_delta(prev, dst.raw[:n_same], n_same, out, len(out), ctypes.byref(wo), ctypes.byref(ho), ctypes.byref(bo))) == 0
    assert (wo.value, ho.value, bo.value) == (w, h, bpp)
    assert out.raw == prev

    # 2. Partial edit + in-place unpack
    curr = bytearray(prev)
    for y in range(min(20, h)):
        for x in range(min(20, w)):
            off = (y * w + x) * bpp
            curr[off] = (curr[off] + 33) & 0xFF
    curr_b = bytes(curr)
    n_part = int(lib.xeno_media_pack_tile_delta(prev, curr_b, w, h, bpp, dst, bound))
    assert n_part > 36 + n_tiles
    inplace = ctypes.create_string_buffer(prev, len(prev))
    assert int(lib.xeno_media_unpack_tile_delta(inplace, dst.raw[:n_part], n_part, inplace, len(inplace), ctypes.byref(wo), ctypes.byref(ho), ctypes.byref(bo))) == 0
    assert inplace.raw == curr_b

    # 3. Full scene cut exercises intra fallback cleanly
    cut = _make_pattern(w, h, bpp, seed=97)
    n_cut = int(lib.xeno_media_pack_tile_delta(prev, cut, w, h, bpp, dst, bound))
    assert n_cut > 36
    assert int(lib.xeno_media_unpack_tile_delta(prev, dst.raw[:n_cut], n_cut, out, len(out), ctypes.byref(wo), ctypes.byref(ho), ctypes.byref(bo))) == 0
    assert out.raw == cut


def test_xmd1_overflow_corrupt_and_bounds_rejection() -> None:
    lib = _media_lib()
    assert int(lib.xeno_media_tile_delta_bound(0, 64, 4)) == 0
    assert int(lib.xeno_media_tile_delta_bound(64, 64, 2)) == 0
    assert int(lib.xeno_media_tile_delta_bound(0xFFFFFFFF, 0xFFFFFFFF, 4)) == 0

    w, h, bpp = 128, 64, 4
    prev = _make_pattern(w, h, bpp, seed=3)
    curr = bytearray(prev)
    curr[0] ^= 0x55
    bound = int(lib.xeno_media_tile_delta_bound(w, h, bpp))
    dst = ctypes.create_string_buffer(bound)
    assert int(lib.xeno_media_pack_tile_delta(prev, bytes(curr), w, h, bpp, dst, 16)) == 0
    n = int(lib.xeno_media_pack_tile_delta(prev, bytes(curr), w, h, bpp, dst, bound))
    blob = dst.raw[:n]

    out = ctypes.create_string_buffer(len(prev))
    wo, ho, bo = ctypes.c_uint32(11), ctypes.c_uint32(22), ctypes.c_uint32(33)

    def _dec(p: bytes, data: bytes, cap: int = len(prev)) -> int:
        return int(lib.xeno_media_unpack_tile_delta(p, data, len(data), out, cap, ctypes.byref(wo), ctypes.byref(ho), ctypes.byref(bo)))

    assert _dec(prev, b"NOPE" + blob[4:]) == -2
    assert _dec(prev, blob[:20]) == -1
    assert _dec(prev, blob + b"\x00") == -7  # trailing byte breaks stream CRC
    assert _dec(prev, blob, cap=16) == -4
    bad_crc = bytearray(blob)
    bad_crc[32] ^= 0x01
    assert _dec(prev, bytes(bad_crc)) == -7
    wrong_prev = _make_pattern(w, h, bpp, seed=42)
    assert _dec(wrong_prev, blob) == -8  # full_crc32 detects mismatched reference frame
    assert (wo.value, ho.value, bo.value) == (11, 22, 33)


# ---------------- #353: xl_paint_gradient_v_dithered ----------------


def test_paint_gradient_v_dithered_bayer_and_flat_exactness() -> None:
    lib = _paint_lib()
    w, h = 64, 64
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    # Flat solid stop: zero speckle across every pixel
    assert int(lib.xl_paint_gradient_v_dithered(fbuf, w, h, 0, 0, 64, 64, 0xFF123456, 0xFF123456)) == 1
    assert {_px(fb, w, x, y) for y in range(h) for x in range(w)} == {(0x12, 0x34, 0x56, 255)}

    # Shallow gradient: Bayer 4x4 creates repeating 4x4 dither pattern across fractional rows
    fb2 = bytearray(w * h * 4)
    fb2b = (ctypes.c_char * len(fb2)).from_buffer(fb2)
    assert int(lib.xl_paint_gradient_v_dithered(fb2b, w, h, 0, 0, 64, 64, 0xFF101010, 0xFF202020)) == 1
    row_vals = {_px(fb2, w, x, 10)[0] for x in range(16)}
    assert len(row_vals) >= 2 and max(row_vals) - min(row_vals) <= 1
    # Horizontal period 4
    for x in range(4, 16):
        assert _px(fb2, w, x, 10) == _px(fb2, w, x - 4, 10)
    # Endpoints exact
    assert _px(fb2, w, 0, 0) == (0x10, 0x10, 0x10, 255)
    assert _px(fb2, w, 0, 63) == (0x20, 0x20, 0x20, 255)

    # Rejections
    assert int(lib.xl_paint_gradient_v_dithered(None, w, h, 0, 0, 64, 64, 0xFF000000, 0xFFFFFFFF)) == 0
    assert int(lib.xl_paint_gradient_v_dithered(fb2b, w, h, 0, 0, 0, 64, 0xFF000000, 0xFFFFFFFF)) == 0
    assert int(lib.xl_paint_gradient_v_dithered(fb2b, w, h, 0, 0, 64, 64, 0x00000000, 0x00FFFFFF)) == 0


# ---------------- #354: Zero-libm bilinear & Lanczos-2 resamplers ----------------


def test_resamplers_identity_solid_quality_and_bounds() -> None:
    lib = _paint_lib()
    sw, sh = 16, 16
    src = _make_pattern(sw, sh, 4, seed=5)

    # 1:1 identity exact match for both
    dst_b = ctypes.create_string_buffer(len(src))
    dst_l = ctypes.create_string_buffer(len(src))
    assert int(lib.xl_paint_resample_bilinear(src, sw, sh, dst_b, sw, sh)) == 1
    assert int(lib.xl_paint_resample_lanczos2(src, sw, sh, dst_l, sw, sh)) == 1
    assert dst_b.raw == src
    assert dst_l.raw == src

    # Solid uniform RGBA preserved exactly
    solid = bytes([40, 120, 200, 230]) * (8 * 8)
    s_b = ctypes.create_string_buffer(15 * 13 * 4)
    s_l = ctypes.create_string_buffer(15 * 13 * 4)
    assert int(lib.xl_paint_resample_bilinear(solid, 8, 8, s_b, 15, 13)) == 1
    assert int(lib.xl_paint_resample_lanczos2(solid, 8, 8, s_l, 15, 13)) == 1
    assert s_b.raw == bytes([40, 120, 200, 230]) * (15 * 13)
    assert s_l.raw == bytes([40, 120, 200, 230]) * (15 * 13)

    # Step edge upscale: Lanczos-2 differs from bilinear (sharper lobes)
    step = bytearray(8 * 8 * 4)
    for y in range(8):
        for x in range(8):
            v = 20 if x < 4 else 235
            off = (y * 8 + x) * 4
            step[off : off + 4] = bytes([v, v, v, 255])
    up_b = ctypes.create_string_buffer(24 * 16 * 4)
    up_l = ctypes.create_string_buffer(24 * 16 * 4)
    assert int(lib.xl_paint_resample_bilinear(bytes(step), 8, 8, up_b, 24, 16)) == 1
    assert int(lib.xl_paint_resample_lanczos2(bytes(step), 8, 8, up_l, 24, 16)) == 1
    assert up_b.raw != up_l.raw
    assert _px(up_l.raw, 24, 0, 8)[0] < 30
    assert _px(up_l.raw, 24, 23, 8)[0] > 225

    # Overlap / zero-dim / NULL / oversize rejections
    assert int(lib.xl_paint_resample_bilinear(dst_b, sw, sh, dst_b, sw, sh)) == 0
    assert int(lib.xl_paint_resample_lanczos2(dst_l, sw, sh, dst_l, sw, sh)) == 0
    assert int(lib.xl_paint_resample_bilinear(src, 0, sh, dst_b, sw, sh)) == 0
    assert int(lib.xl_paint_resample_lanczos2(src, sw, sh, dst_l, 16385, 1)) == 0
    assert int(lib.xl_paint_resample_lanczos2(None, sw, sh, dst_l, sw, sh)) == 0


# ---------------- #57 CSP meta assertion in xeno_offline_reader.py ----------------


def test_offline_reader_embeds_strict_csp_meta(tmp_path: Path) -> None:
    html_out = xeno_offline_reader._build_safe_reader_html(
        "CSP Test",
        "https://xeno.local/csp",
        "Body text",
        ["https://example.org"],
    )
    assert _CSP_META in html_out

    vault_path = str(tmp_path / "csp.mmap")
    vault = XVMMmapVault(vault_path)
    try:
        raw = b"<html><head><title>Vault</title></head><body><p>Safe</p></body></html>"
        vault.put_raw("https://xeno.local/csp", zlib.compress(raw), len(raw), hashlib.sha256(raw).hexdigest())
        res = xeno_offline_reader.render_offline_page(vault, "https://xeno.local/csp", use_native=False, emit_png=False)
        assert res.ok is True
        assert _CSP_META in res.safe_html
    finally:
        vault.close()
