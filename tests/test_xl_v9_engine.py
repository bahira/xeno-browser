"""Targeted tests for XENO-Browser v9.0.0 XL-Engine upgrades and P4 offline reader."""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import struct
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


def _load(stem: str) -> ctypes.CDLL | None:
    kdir = os.path.join(ROOT, "kernels")
    for fname in (f"{stem}.dll", f"lib{stem}.so", f"lib{stem}.dylib"):
        path = os.path.join(kdir, fname)
        if not os.path.isfile(path):
            continue
        return ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(path)
    return None


def _media_lib() -> ctypes.CDLL:
    lib = _load("xeno_media")
    if lib is None:
        pytest.skip("Native xeno_media library not built")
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
    lib.xeno_media_unpack_tile.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.xeno_media_unpack_tile.restype = ctypes.c_int
    return lib


def _paint_lib() -> ctypes.CDLL:
    lib = _load("xl_paint")
    if lib is None:
        pytest.skip("Native xl_paint library not built")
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
    lib.xl_paint_box_shadow.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
    ]
    lib.xl_paint_box_shadow.restype = ctypes.c_int
    return lib


def _layout_lib() -> ctypes.CDLL:
    lib = _load("xl_layout")
    if lib is None:
        pytest.skip("Native xl_layout library not built")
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


def _make_pattern(w: int, h: int, bpp: int) -> bytes:
    buf = bytearray(w * h * bpp)
    for y in range(h):
        for x in range(w):
            idx = (y * w + x) * bpp
            buf[idx] = (x * 7 + y * 3) & 0xFF
            if bpp >= 3:
                buf[idx + 1] = ((x ^ y) * 5) & 0xFF
                buf[idx + 2] = (y * 11) & 0xFF
            if bpp == 4:
                buf[idx + 3] = 255 if (x + y) % 9 != 0 else 180
    return bytes(buf)


def _crop_tile(raw: bytes, w: int, h: int, bpp: int, tx: int, ty: int) -> tuple[bytes, int, int]:
    x0, y0 = tx * 64, ty * 64
    tw = min(64, w - x0)
    th = min(64, h - y0)
    out = bytearray()
    stride = w * bpp
    for ry in range(th):
        start = (y0 + ry) * stride + x0 * bpp
        out.extend(raw[start : start + tw * bpp])
    return bytes(out), tw, th


def _put_vault_bytes(vault: XVMMmapVault, url: str, raw: bytes) -> str:
    sha = hashlib.sha256(raw).hexdigest()
    comp = zlib.compress(raw, level=6)
    vault.put_raw(url, comp, len(raw), sha)
    return sha


def _px(buf: bytes | bytearray, w: int, x: int, y: int) -> tuple[int, int, int, int]:
    i = (y * w + x) * 4
    return (buf[i], buf[i + 1], buf[i + 2], buf[i + 3])


# ---------------- #254: XMT1 64x64 tiled codec ----------------


@pytest.mark.parametrize(
    ("w", "h", "bpp"),
    [
        (128, 128, 4),
        (130, 67, 4),
        (65, 65, 3),
        (1, 1, 1),
        (64, 13, 4),
    ],
)
def test_xmt1_roundtrip_and_partial_edge_tiles(w: int, h: int, bpp: int) -> None:
    lib = _media_lib()
    raw = _make_pattern(w, h, bpp)
    bound = int(lib.xeno_media_tiled_bound(w, h, bpp))
    assert bound > 40
    dst = ctypes.create_string_buffer(bound)
    n = int(lib.xeno_media_pack_tiled_image(raw, w, h, bpp, dst, bound))
    assert n > 40
    blob = dst.raw[:n]
    assert blob[:4] == b"XMT1"

    tiles_x = (w - 1) // 64 + 1
    tiles_y = (h - 1) // 64 + 1
    for ty in range(tiles_y):
        for tx in range(tiles_x):
            expected, exp_tw, exp_th = _crop_tile(raw, w, h, bpp, tx, ty)
            out = ctypes.create_string_buffer(64 * 64 * bpp)
            tw_o, th_o, bpp_o = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
            rc = int(
                lib.xeno_media_unpack_tile(
                    blob,
                    n,
                    tx,
                    ty,
                    out,
                    len(out),
                    ctypes.byref(tw_o),
                    ctypes.byref(th_o),
                    ctypes.byref(bpp_o),
                )
            )
            assert rc == 0
            assert (tw_o.value, th_o.value, bpp_o.value) == (exp_tw, exp_th, bpp)
            assert out.raw[: exp_tw * exp_th * bpp] == expected


def test_xmt1_overflow_corrupt_and_bounds_rejection() -> None:
    lib = _media_lib()

    assert int(lib.xeno_media_tiled_bound(0, 64, 4)) == 0
    assert int(lib.xeno_media_tiled_bound(64, 0, 4)) == 0
    assert int(lib.xeno_media_tiled_bound(64, 64, 2)) == 0
    assert int(lib.xeno_media_tiled_bound(0xFFFFFFFF, 0xFFFFFFFF, 4)) == 0
    assert int(lib.xeno_media_tiled_bound(16384, 16384, 4)) == 0

    w, h, bpp = 130, 67, 4
    raw = _make_pattern(w, h, bpp)
    bound = int(lib.xeno_media_tiled_bound(w, h, bpp))
    dst = ctypes.create_string_buffer(bound)
    n = int(lib.xeno_media_pack_tiled_image(raw, w, h, bpp, dst, bound))
    blob = dst.raw[:n]

    # Too-small destination cap fails cleanly
    assert int(lib.xeno_media_pack_tiled_image(raw, w, h, bpp, dst, 32)) == 0

    out = ctypes.create_string_buffer(64 * 64 * 4)
    tw_o, th_o, bpp_o = ctypes.c_uint32(77), ctypes.c_uint32(88), ctypes.c_uint32(99)

    def _call_bad(data: bytes, tx: int = 0, ty: int = 0, cap: int = 64 * 64 * 4) -> int:
        return int(
            lib.xeno_media_unpack_tile(
                data,
                len(data),
                tx,
                ty,
                out,
                cap,
                ctypes.byref(tw_o),
                ctypes.byref(th_o),
                ctypes.byref(bpp_o),
            )
        )

    assert _call_bad(blob, tx=3, ty=0) == -5
    assert _call_bad(blob, tx=0, ty=2) == -5
    assert _call_bad(b"NOPE" + blob[4:]) == -2
    assert _call_bad(blob[:20]) == -1
    assert _call_bad(blob + b"\x00") == -6  # trailing byte rejected by directory bounds check
    assert _call_bad(blob, tx=0, ty=0, cap=16) == -4

    # Header/directory CRC flip
    bad_hdr = bytearray(blob)
    bad_hdr[28] ^= 0x01
    assert _call_bad(bytes(bad_hdr)) == -7

    # Tile payload CRC flip
    t0_off = struct.unpack_from("<I", blob, 32)[0]
    bad_tile = bytearray(blob)
    bad_tile[t0_off + 16] ^= 0x01
    assert _call_bad(bytes(bad_tile), tx=0, ty=0) < 0

    # Out-params must never have been mutated on any failure
    assert (tw_o.value, th_o.value, bpp_o.value) == (77, 88, 99)


# ---------------- #102: xl_paint_text_aa ----------------


def test_paint_text_aa_smoothing_and_scissor_clip() -> None:
    lib = _paint_lib()
    w, h = 120, 48
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    drawn = int(lib.xl_paint_text_aa(fbuf, w, h, 8.25, 8.5, b"XENO/", 5, 0xFFF2C97D, 2, 8.0, 8.0, 60.0, 26.0))
    assert drawn > 0

    alphas = {fb[i + 3] for i in range(0, len(fb), 4)}
    # Must contain intermediate anti-aliased alpha coverage values (not strictly 0/255)
    assert any(0 < a < 255 for a in alphas)
    assert max(alphas) > 180

    # Strictly zero pixels modified outside clip rect [8, 68) x [8, 34)
    leaked = sum(
        1
        for y in range(h)
        for x in range(w)
        if not (8 <= x < 68 and 8 <= y < 34) and _px(fb, w, x, y) != (0, 0, 0, 0)
    )
    assert leaked == 0

    # Edge cases
    assert int(lib.xl_paint_text_aa(None, w, h, 0.0, 0.0, b"A", 1, 0xFFFFFFFF, 1, 0.0, 0.0, 20.0, 20.0)) == 0
    assert int(lib.xl_paint_text_aa(fbuf, w, h, math.nan, 0.0, b"A", 1, 0xFFFFFFFF, 1, 0.0, 0.0, 20.0, 20.0)) == 0
    assert int(lib.xl_paint_text_aa(fbuf, w, h, 0.0, 0.0, b"A", 1, 0x00FFFFFF, 1, 0.0, 0.0, 20.0, 20.0)) == 0
    assert int(lib.xl_paint_text_aa(fbuf, w, h, 0.0, 0.0, b"A", 1, 0xFFFFFFFF, 1, 0.0, 0.0, 0.0, 20.0)) == 0
    assert int(lib.xl_paint_text_aa(fbuf, 16385, 1, 0.0, 0.0, b"A", 1, 0xFFFFFFFF, 1, 0.0, 0.0, 20.0, 20.0)) == 0


# ---------------- #111: xl_paint_box_shadow ----------------


def test_paint_box_shadow_falloff_clipping_and_validation() -> None:
    lib = _paint_lib()
    w, h = 120, 100
    fb = bytearray(w * h * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)

    rc = int(
        lib.xl_paint_box_shadow(
            fbuf, w, h,
            30.0, 25.0, 50.0, 40.0, 8.0,
            4.0, 5.0, 10.0, 0.0,
            0xC0000000,
            20.0, 20.0, 75.0, 65.0,
        )
    )
    assert rc == 1

    a_core = _px(fb, w, 59, 50)[3]
    a_edge = _px(fb, w, 84, 50)[3]  # exact right edge of shadow box (30+4+50=84)
    a_blur = _px(fb, w, 89, 50)[3]  # halfway through 10px blur halo
    assert a_core == 0xC0
    assert 0 < a_blur < a_edge < a_core

    # Strictly zero pixels modified outside scissor clip [20, 95) x [20, 85)
    leaked = sum(
        1
        for y in range(h)
        for x in range(w)
        if not (20 <= x < 95 and 20 <= y < 85) and _px(fb, w, x, y) != (0, 0, 0, 0)
    )
    assert leaked == 0

    # Hard shadow (blur=0) and invalid input rejection
    fb2 = bytearray(40 * 40 * 4)
    fb2_buf = (ctypes.c_char * len(fb2)).from_buffer(fb2)
    assert int(lib.xl_paint_box_shadow(fb2_buf, 40, 40, 10.0, 10.0, 20.0, 20.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0xFF112233, 0.0, 0.0, 40.0, 40.0)) == 1
    assert _px(fb2, 40, 15, 15) == (0x11, 0x22, 0x33, 255)
    assert _px(fb2, 40, 9, 15) == (0, 0, 0, 0)

    assert int(lib.xl_paint_box_shadow(fb2_buf, 40, 40, 10.0, 10.0, 0.0, 20.0, 0.0, 0.0, 0.0, 4.0, 0.0, 0xFF000000, 0.0, 0.0, 40.0, 40.0)) == 0
    assert int(lib.xl_paint_box_shadow(fb2_buf, 40, 40, 10.0, 10.0, 20.0, 20.0, 0.0, math.nan, 0.0, 4.0, 0.0, 0xFF000000, 0.0, 0.0, 40.0, 40.0)) == 0
    assert int(lib.xl_paint_box_shadow(fb2_buf, 40, 40, 10.0, 10.0, 20.0, 20.0, 0.0, 0.0, 0.0, 4.0, 0.0, 0x00000000, 0.0, 0.0, 40.0, 40.0)) == 0
    assert int(lib.xl_paint_box_shadow(fb2_buf, 40, 40, 10.0, 10.0, 20.0, 20.0, 0.0, 0.0, 0.0, 4.0, -20.0, 0xFF000000, 0.0, 0.0, 40.0, 40.0)) == 0


# ---------------- #60: xl_layout_paint_dirty ----------------


@pytest.mark.parametrize(
    "rect",
    [
        (25.0, 15.0, 140.0, 90.0),   # straddles rounded card + border + text
        (110.0, 40.0, 180.0, 110.0), # spans across two flex cards
        (0.0, 0.0, 320.0, 200.0),    # full viewport
        (15.0, 110.0, 90.0, 60.0),   # straddles overflow: hidden box
    ],
)
def test_layout_paint_dirty_bit_exact_vs_full(rect: tuple[float, float, float, float]) -> None:
    lib = _layout_lib()
    html = (
        b"<html><head><style>"
        b"body { background: #07090f; padding: 12px; }"
        b".row { display: flex; flex-direction: row; gap: 16px; margin-bottom: 12px; }"
        b".card { width: 120px; height: 70px; padding: 8px; background: #162238;"
        b" border: 2px solid #f2c97d; border-radius: 10px; color: #34d399; box-sizing: border-box; }"
        b".clip { width: 70px; height: 40px; overflow: hidden; background: #1f2937; }"
        b".over { width: 140px; height: 80px; background: rgba(239, 68, 68, 0.8); }"
        b"</style></head><body>"
        b"<div class='row'><div class='card'>ONE</div><div class='card'>TWO</div></div>"
        b"<div class='clip'><div class='over'>CLIP</div></div>"
        b"</body></html>"
    )
    w, h = 320, 200
    fb_full = ctypes.create_string_buffer(w * h * 4)
    fb_dirty = ctypes.create_string_buffer(w * h * 4)
    vis_full = ctypes.c_size_t(0)
    vis_dirty = ctypes.c_size_t(0)

    assert int(lib.xl_layout_paint_doc(html, len(html), None, 0, fb_full, w, h, 0.0, ctypes.byref(vis_full))) > 0
    dx, dy, dw, dh = rect
    painted_d = int(
        lib.xl_layout_paint_dirty(html, len(html), None, 0, fb_dirty, w, h, 0.0, dx, dy, dw, dh, ctypes.byref(vis_dirty))
    )
    assert painted_d > 0
    assert vis_dirty.value > 0

    x0, y0 = int(dx), int(dy)
    x1, y1 = int(dx + dw), int(dy + dh)
    full_raw = fb_full.raw
    dirty_raw = fb_dirty.raw

    for y in range(h):
        row_off = y * w * 4
        if y0 <= y < y1:
            assert dirty_raw[row_off + x0 * 4 : row_off + x1 * 4] == full_raw[row_off + x0 * 4 : row_off + x1 * 4]
            assert dirty_raw[row_off : row_off + x0 * 4] == bytes(x0 * 4)
            assert dirty_raw[row_off + x1 * 4 : row_off + w * 4] == bytes((w - x1) * 4)
        else:
            assert dirty_raw[row_off : row_off + w * 4] == bytes(w * 4)


def test_layout_paint_dirty_invalid_rects() -> None:
    lib = _layout_lib()
    html = b"<body><div style='width:50px;height:50px;background:#fff;'>Hi</div></body>"
    w, h = 80, 80
    fb = ctypes.create_string_buffer(w * h * 4)
    vis = ctypes.c_size_t(99)
    for bad in [(0.0, 0.0, 0.0, 10.0), (0.0, 0.0, -5.0, 10.0), (math.nan, 0.0, 10.0, 10.0), (200.0, 0.0, 10.0, 10.0)]:
        assert int(lib.xl_layout_paint_dirty(html, len(html), None, 0, fb, w, h, 0.0, *bad, ctypes.byref(vis))) == 0
        assert vis.value == 0
    assert fb.raw == bytes(w * h * 4)


# ---------------- #57: xeno_offline_reader.py ----------------


def test_offline_reader_end_to_end_vault(tmp_path: Path) -> None:
    vault_path = str(tmp_path / "reader.mmap")
    vault = XVMMmapVault(vault_path)
    try:
        xss_html = (
            "<html><head><title>Offline &lt;b&gt;Doc&lt;/b&gt;</title>"
            "<meta name='description' content='Cached XVM2 page'>"
            "<style>body{background:#090c14;padding:16px;}h1{color:#f2c97d;}"
            "p{background:#121722;color:#e8ecf4;padding:10px;border-radius:8px;}</style></head>"
            "<body><h1>Hello Offline</h1><p>Readable summary <script>alert(1)</script></p>"
            "<a href='https://example.org/docs'>Docs</a></body></html>"
        )
        payload = json.dumps({"url": "https://xeno.local/page", "title": "Offline <script>x</script>", "html": xss_html}).encode("utf-8")
        sha = _put_vault_bytes(vault, "https://xeno.local/page", payload)

        blocks_payload = json.dumps({"title": "Structured", "blocks": [{"text": "Block one"}, {"text": "Block two"}]}).encode("utf-8")
        _put_vault_bytes(vault, "https://xeno.local/blocks", blocks_payload)
        _put_vault_bytes(vault, "https://xeno.local/raw", b"<html><body><h1>Raw HTML</h1><p>Cached directly</p></body></html>")

        reader = xeno_offline_reader.OfflineReader(vault)
        assert reader.list_urls() == [
            "https://xeno.local/blocks",
            "https://xeno.local/page",
            "https://xeno.local/raw",
        ]

        res = reader.render("https://xeno.local/page", width=320, height=200, emit_png=True, pack_xmt1=True)
        assert res.ok is True
        assert res.sha256 == sha
        assert "Hello Offline" in res.text_summary
        assert "alert(1)" not in res.text_summary
        assert "<script>" not in res.safe_html
        assert "&lt;script&gt;" in res.safe_html
        assert res.png_bytes is not None and res.png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        assert len(res.framebuffer_sha256) == 64

        if xeno_offline_reader._LAYOUT_LIB is not None:
            assert res.backend == "xl-c99"
            assert res.visible_boxes > 0
            assert res.painted_boxes > 0
        else:
            assert res.backend == "python-fallback"

        if xeno_offline_reader._MEDIA_LIB is not None:
            assert res.xmt1_bytes is not None and res.xmt1_bytes[:4] == b"XMT1"

        res_dict = res.to_dict()
        assert res_dict["ok"] is True
        assert res_dict["png_size"] == len(res.png_bytes)

        # Structured blocks JSON and raw HTML entries
        r_blk = reader.render("https://xeno.local/blocks", width=240, height=160, emit_png=True)
        assert r_blk.ok is True and "Block one" in r_blk.text_summary
        r_raw = reader.render("https://xeno.local/raw", width=240, height=160, emit_png=False)
        assert r_raw.ok is True and "Raw HTML" in r_raw.text_summary and r_raw.png_bytes is None

        # Missing & empty entries handled cleanly
        r_miss = reader.render("https://xeno.local/missing")
        assert r_miss.ok is False and r_miss.error == "not_found"
        r_empty = reader.render("   ")
        assert r_empty.ok is False and r_empty.error == "empty_url"

        # Forced pure-Python fallback
        r_py = reader.render("https://xeno.local/page", width=160, height=120, use_native=False)
        assert r_py.ok is True and r_py.backend == "python-fallback" and r_py.png_bytes is not None
    finally:
        vault.close()


def test_offline_reader_cli_fallback_and_png_validation(tmp_path: Path) -> None:
    vault_path = str(tmp_path / "cli.mmap")
    vault = XVMMmapVault(vault_path)
    try:
        _put_vault_bytes(vault, "https://xeno.local/cli", b"<html><body><p>CLI test</p></body></html>")
        cli_script = tmp_path / "fake_cli.py"
        cli_script.write_text(
            f"#!{sys.executable}\nimport json\nprint(json.dumps({{'visible_boxes': 3, 'painted_boxes': 2}}))\n",
            encoding="utf-8",
        )
        # Call helper directly via a tiny batch/wrapper on Windows or python stub on POSIX
        if sys.platform == "win32":
            wrapper = tmp_path / "fake_cli.cmd"
            wrapper.write_text(f'@echo off\r\n"{sys.executable}" "{cli_script}" %*\r\n', encoding="utf-8")
            cli_path = str(wrapper)
        else:
            cli_script.chmod(0o755)
            cli_path = str(cli_script)

        res = xeno_offline_reader.render_offline_page(
            vault,
            "https://xeno.local/cli",
            width=120,
            height=80,
            cli_path=cli_path,
            prefer_cli=True,
            use_native=False,
        )
        assert res.ok is True
        assert res.backend == "xl-cli"
        assert (res.visible_boxes, res.painted_boxes) == (3, 2)
    finally:
        vault.close()

    with pytest.raises(ValueError):
        xeno_offline_reader.encode_rgba_png(b"\x00", 2, 2)
