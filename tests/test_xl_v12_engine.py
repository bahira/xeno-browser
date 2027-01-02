"""Comprehensive pytest suite for XENO-Browser v12.0.0 C99 kernels & tooling (all 18 deliverables)."""

from __future__ import annotations

import ctypes
import importlib.util
import json
import math
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_WIN_SAFE_DLL_MODE = 0x00001100
_DIFF_PATH = os.path.join(ROOT, "benchmarks", "xl_diff_harness.py")
_LTO_PATH = os.path.join(ROOT, "tools", "build_c99_lto.py")


def _load_module(name: str, path: str) -> object:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_lib(stem: str) -> ctypes.CDLL:
    kdir = os.path.join(ROOT, "kernels")
    for fname in (f"{stem}.dll", f"lib{stem}.so", f"lib{stem}.dylib"):
        path = os.path.join(kdir, fname)
        if os.path.isfile(path):
            return ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(path)
    pytest.skip(f"Native {stem} library not built in kernels/")


class _Arena(ctypes.Structure):
    _fields_ = [
        ("base", ctypes.c_void_p),
        ("cap", ctypes.c_size_t),
        ("off", ctypes.c_size_t),
        ("peak", ctypes.c_size_t),
        ("allocs", ctypes.c_size_t),
    ]


class _TileJob(ctypes.Structure):
    _fields_ = [
        ("tile_x", ctypes.c_uint32),
        ("tile_y", ctypes.c_uint32),
        ("out_w", ctypes.c_uint32),
        ("out_h", ctypes.c_uint32),
        ("bpp", ctypes.c_uint32),
        ("status", ctypes.c_int32),
    ]


class _PageCol(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("w", ctypes.c_float),
        ("h", ctypes.c_float),
        ("page_idx", ctypes.c_uint32),
        ("col_idx", ctypes.c_uint32),
        ("box_start", ctypes.c_uint32),
        ("box_count", ctypes.c_uint32),
    ]


class _MathBox(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("w", ctypes.c_float),
        ("h", ctypes.c_float),
        ("font_scale", ctypes.c_float),
        ("kind", ctypes.c_uint8),
        ("text_len", ctypes.c_uint8),
        ("text", ctypes.c_uint8 * 16),
    ]


def _uleb(v: int) -> bytes:
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _sleb(v: int) -> bytes:
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if (v == 0 and (b & 0x40) == 0) or (v == -1 and (b & 0x40) != 0):
            out.append(b)
            return bytes(out)
        out.append(b | 0x80)


def _wasm_section(sec_id: int, payload: bytes) -> bytes:
    return bytes([sec_id]) + _uleb(len(payload)) + payload


def _build_wasm_module(
    params: int,
    results: int,
    extra_locals: int,
    body: bytes,
    export_name: str = "fn",
    mem_pages: int = 0,
) -> bytes:
    parts = [b"\x00asm\x01\x00\x00\x00"]
    type_p = bytes([1, 0x60, params]) + b"\x7f" * params + bytes([results]) + b"\x7f" * results
    parts.append(_wasm_section(1, type_p))
    parts.append(_wasm_section(3, bytes([1, 0])))
    if mem_pages > 0:
        parts.append(_wasm_section(5, bytes([1, 0]) + _uleb(mem_pages)))
    en = export_name.encode("utf-8")
    parts.append(_wasm_section(7, bytes([1]) + _uleb(len(en)) + en + bytes([0, 0])))
    loc_decl = bytes([1]) + _uleb(extra_locals) + b"\x7f" if extra_locals > 0 else b"\x00"
    fn_body = loc_decl + body + b"\x0b"
    parts.append(_wasm_section(10, bytes([1]) + _uleb(len(fn_body)) + fn_body))
    return b"".join(parts)


def _qoi_encode(pixels: list[tuple[int, int, int, int]], w: int, h: int, channels: int = 4) -> bytes:
    out = bytearray(b"qoif" + struct.pack(">IIBB", w, h, channels, 0))
    table = [(0, 0, 0, 0)] * 64
    pr, pg, pb, pa = 0, 0, 0, 255
    run = 0
    for i, (r, g, b, a) in enumerate(pixels):
        if (r, g, b, a) == (pr, pg, pb, pa):
            run += 1
            if run == 62 or i == len(pixels) - 1:
                out.append(0xC0 | (run - 1))
                run = 0
            continue
        if run > 0:
            out.append(0xC0 | (run - 1))
            run = 0
        idx = (r * 3 + g * 5 + b * 7 + a * 11) & 63
        if table[idx] == (r, g, b, a):
            out.append(idx)
        else:
            table[idx] = (r, g, b, a)
            if a == pa:
                dr, dg, db = (r - pr) & 0xFF, (g - pg) & 0xFF, (b - pb) & 0xFF
                dr = dr - 256 if dr > 127 else dr
                dg = dg - 256 if dg > 127 else dg
                db = db - 256 if db > 127 else db
                if -2 <= dr <= 1 and -2 <= dg <= 1 and -2 <= db <= 1:
                    out.append(0x40 | ((dr + 2) << 4) | ((dg + 2) << 2) | (db + 2))
                else:
                    dr_dg, db_dg = dr - dg, db - dg
                    if -32 <= dg <= 31 and -8 <= dr_dg <= 7 and -8 <= db_dg <= 7:
                        out.append(0x80 | (dg + 32))
                        out.append(((dr_dg + 8) << 4) | (db_dg + 8))
                    else:
                        out.extend((0xFE, r, g, b))
            else:
                out.extend((0xFF, r, g, b, a))
        pr, pg, pb, pa = r, g, b, a
    out.extend(b"\x00\x00\x00\x00\x00\x00\x00\x01")
    return bytes(out)


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _encode_png_stored(rgba: bytes, w: int, h: int, bpp: int = 4, filters: list[int] | None = None) -> bytes:
    raw = bytearray()
    prev = bytearray(w * bpp)
    for y in range(h):
        ftype = filters[y] if filters else 0
        row = bytearray(w * bpp)
        for x in range(w):
            off = (y * w + x) * 4
            row[x * bpp : x * bpp + bpp] = rgba[off : off + bpp]
        enc = bytearray(w * bpp)
        for i in range(w * bpp):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ftype == 0:
                enc[i] = row[i]
            elif ftype == 1:
                enc[i] = (row[i] - a) & 0xFF
            elif ftype == 2:
                enc[i] = (row[i] - b) & 0xFF
            elif ftype == 3:
                enc[i] = (row[i] - ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                enc[i] = (row[i] - _paeth(a, b, c)) & 0xFF
        raw.append(ftype)
        raw.extend(enc)
        prev = row
    z = zlib.compress(bytes(raw), level=0)
    ct = 6 if bpp == 4 else 2
    ihdr = struct.pack(">IIBBBBB", w, h, 8, ct, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", z) + _png_chunk(b"IEND", b"")


# ---------------- #101 xl_js_eval ----------------


def test_js_eval_subset_dom_and_fuel() -> None:
    lib = _load_lib("xl_browser")
    lib.xl_js_eval.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.xl_js_eval.restype = ctypes.c_int

    def run(code: bytes, dom_init: bytes = b"") -> tuple[int, bytes, bytes]:
        dom = ctypes.create_string_buffer(dom_init, 128)
        out = ctypes.create_string_buffer(128)
        rc = int(lib.xl_js_eval(code, len(code), dom, len(dom), out, len(out)))
        return rc, out.raw[: max(0, rc)], dom.value

    rc, out, _ = run(b"let s = 0; var i = 1; while (i <= 10) { s += i; i++; } s * 2;")
    assert rc == 3 and out == b"110"

    rc, out, _ = run(b"let msg = 'XENO' + '-' + 12; if (msg === 'XENO-12' && !false) { msg; } else { 'bad'; }")
    assert rc == 7 and out == b"XENO-12"

    # Plain DOM buffer & HTML <title> DOM buffer
    rc, out, dom = run(b"document.title = 'v12 Ready'; document.title;", b"Old Title")
    assert rc == 9 and out == b"v12 Ready" and dom == b"v12 Ready"

    rc, out, dom = run(b"let old = document.title; document.title = old + '!'; document.title;", b"<html><head><title>Hi</title></head></html>")
    assert out == b"Hi!" and b"<title>Hi!</title>" in dom

    # Fuel exhaustion & break/continue
    rc, _, _ = run(b"while (1) { let x = 1; }")
    assert rc == -3
    rc, out, _ = run(b"let x = 0; let i = 0; while (i < 10) { i++; if (i == 3) continue; if (i == 6) break; x += i; } x;")
    assert out == b"12"  # 1+2+4+5

    # Invalid args / syntax
    assert int(lib.xl_js_eval(None, 4, None, 0, None, 0)) == -1
    assert run(b"let = ;")[0] == -2


# ---------------- #119 xl_wasm_run ----------------


def test_wasm_run_mvp_ops_mem_and_traps() -> None:
    lib = _load_lib("xl_browser")
    lib.xl_wasm_run.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p,
        ctypes.c_int32, ctypes.c_int32, ctypes.POINTER(ctypes.c_int32),
    ]
    lib.xl_wasm_run.restype = ctypes.c_int

    res = ctypes.c_int32(0)

    # add + store/load in sandboxed linear memory + loop sum(1..arg0)
    body = (
        b"\x41\x00\x20\x01\x36\x02\x00"  # mem[0] = arg1
        b"\x41\x01\x21\x02\x41\x00\x21\x03"  # i=1, acc=0
        b"\x03\x40"
        b"\x20\x03\x20\x02\x6a\x21\x03"  # acc += i
        b"\x20\x02\x41\x01\x6a\x22\x02"  # i++
        b"\x20\x00\x4c\x0d\x00\x0b"  # while i <= arg0
        b"\x41\x00\x28\x02\x00\x20\x03\x6a"  # mem[0] + acc
    )
    mod = _build_wasm_module(2, 1, 2, body, "sum_add", mem_pages=1)
    assert int(lib.xl_wasm_run(mod, len(mod), b"sum_add", 10, 100, ctypes.byref(res))) == 0
    assert res.value == 155

    # if/else max(a, b)
    body_if = b"\x20\x00\x20\x01\x4a\x04\x7f\x20\x00\x05\x20\x01\x0b"
    mod_if = _build_wasm_module(2, 1, 0, body_if, "max")
    assert int(lib.xl_wasm_run(mod_if, len(mod_if), b"max", 7, 19, ctypes.byref(res))) == 0
    assert res.value == 19
    assert int(lib.xl_wasm_run(mod_if, len(mod_if), b"max", 42, -5, ctypes.byref(res))) == 0
    assert res.value == 42

    # Traps: div0, OOB memory, fuel cap, bad magic, missing export
    mod_div = _build_wasm_module(2, 1, 0, b"\x20\x00\x20\x01\x6d", "d")
    assert int(lib.xl_wasm_run(mod_div, len(mod_div), b"d", 10, 0, ctypes.byref(res))) == -5

    mod_oob = _build_wasm_module(1, 1, 0, b"\x20\x00\x28\x02\x00", "ld", mem_pages=1)
    assert int(lib.xl_wasm_run(mod_oob, len(mod_oob), b"ld", 65536, 0, ctypes.byref(res))) == -5

    mod_inf = _build_wasm_module(0, 1, 0, b"\x03\x40\x0c\x00\x0b\x41\x00", "spin")
    assert int(lib.xl_wasm_run(mod_inf, len(mod_inf), b"spin", 0, 0, ctypes.byref(res))) == -4

    assert int(lib.xl_wasm_run(b"BAD!\x01\x00\x00\x00", 8, b"x", 0, 0, ctypes.byref(res))) == -1
    assert int(lib.xl_wasm_run(mod_if, len(mod_if), b"nope", 0, 0, ctypes.byref(res))) == -3


# ---------------- #341 & #349 xl_arena ----------------


def test_arena_allocator_and_hugepage_hint() -> None:
    lib = _load_lib("xl_browser")
    lib.xl_arena_init.argtypes = [ctypes.POINTER(_Arena), ctypes.c_void_p, ctypes.c_size_t]
    lib.xl_arena_init.restype = ctypes.c_int
    lib.xl_arena_alloc.argtypes = [ctypes.POINTER(_Arena), ctypes.c_size_t, ctypes.c_size_t]
    lib.xl_arena_alloc.restype = ctypes.c_void_p
    lib.xl_arena_reset.argtypes = [ctypes.POINTER(_Arena)]
    lib.xl_arena_reset.restype = None
    lib.xl_arena_hint_hugepages.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    lib.xl_arena_hint_hugepages.restype = ctypes.c_int

    buf = ctypes.create_string_buffer(256)
    base_addr = ctypes.addressof(buf)
    arena = _Arena()
    assert int(lib.xl_arena_init(ctypes.byref(arena), buf, len(buf))) == 1

    p1 = lib.xl_arena_alloc(ctypes.byref(arena), 13, 16)
    p2 = lib.xl_arena_alloc(ctypes.byref(arena), 40, 64)
    assert p1 and p2
    assert (p1 - base_addr) % 16 == 0
    assert (p2 - base_addr) % 64 == 0
    assert arena.allocs == 2 and arena.peak == arena.off
    assert lib.xl_arena_alloc(ctypes.byref(arena), 16, 3) is None  # non-pow2 align
    assert lib.xl_arena_alloc(ctypes.byref(arena), 512, 8) is None  # overflow

    peak_before = arena.peak
    lib.xl_arena_reset(ctypes.byref(arena))
    assert arena.off == 0 and arena.peak == peak_before
    assert lib.xl_arena_alloc(ctypes.byref(arena), 64, 16) == base_addr

    assert int(lib.xl_arena_hint_hugepages(None, 4096)) == -1
    assert int(lib.xl_arena_hint_hugepages(buf, 0)) == -1
    assert int(lib.xl_arena_hint_hugepages(buf, len(buf))) in (0, 1)


# ---------------- #110 QOI & stored-DEFLATE PNG decoders ----------------


def test_qoi_and_png_stored_decoders() -> None:
    lib = _load_lib("xeno_media")
    lib.xeno_img_decode_qoi.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.xeno_img_decode_qoi.restype = ctypes.c_int
    lib.xeno_img_decode_png_stored.argtypes = lib.xeno_img_decode_qoi.argtypes
    lib.xeno_img_decode_png_stored.restype = ctypes.c_int

    # Exercise ALL QOI ops: RGB, DIFF, LUMA, RUN, INDEX, RGBA
    w, h = 4, 3
    pixels = [
        (10, 20, 30, 255),   # RGB
        (11, 19, 31, 255),   # DIFF
        (11, 19, 31, 255),   # RUN
        (16, 29, 41, 255),   # LUMA
        (10, 20, 30, 255),   # INDEX
        (200, 100, 50, 128), # RGBA
        (200, 100, 50, 128), # RUN
        (200, 100, 50, 128), # RUN
        (10, 20, 30, 255),   # INDEX
        (250, 12, 99, 200),  # RGBA
        (251, 11, 98, 200),  # DIFF
        (0, 0, 0, 0),        # RGBA
    ]
    expected = bytes(c for px in pixels for c in px)
    qoi = _qoi_encode(pixels, w, h, 4)
    out = ctypes.create_string_buffer(len(expected))
    wo, ho = ctypes.c_uint32(0), ctypes.c_uint32(0)
    assert int(lib.xeno_img_decode_qoi(qoi, len(qoi), out, len(out), ctypes.byref(wo), ctypes.byref(ho))) == 0
    assert (wo.value, ho.value) == (w, h) and out.raw == expected

    # Bad QOI end marker / magic / cap
    assert int(lib.xeno_img_decode_qoi(qoi[:-1] + b"\x02", len(qoi), out, len(out), None, None)) == -5
    assert int(lib.xeno_img_decode_qoi(b"NOPE" + qoi[4:], len(qoi), out, len(out), None, None)) == -2
    assert int(lib.xeno_img_decode_qoi(qoi, len(qoi), out, 4, None, None)) == -4

    # PNG stored-DEFLATE exercising all 5 scanline filters (0, 1, 2, 3, 4) for RGBA
    pw, ph = 5, 5
    rgba_b = bytearray()
    for y in range(ph):
        for x in range(pw):
            rgba_b.extend(((x * 37 + y * 19) & 0xFF, ((x * 13) ^ (y * 29)) & 0xFF, (y * 53 + x * 3) & 0xFF, 255 - y * 20))
    rgba = bytes(rgba_b)
    png = _encode_png_stored(rgba, pw, ph, bpp=4, filters=[0, 1, 2, 3, 4])
    pout = ctypes.create_string_buffer(len(rgba))
    assert int(lib.xeno_img_decode_png_stored(png, len(png), pout, len(pout), ctypes.byref(wo), ctypes.byref(ho))) == 0
    assert (wo.value, ho.value) == (pw, ph) and pout.raw == rgba

    # RGB PNG expands alpha to 255
    png_rgb = _encode_png_stored(rgba, pw, ph, bpp=3, filters=[0, 4, 3, 2, 1])
    assert int(lib.xeno_img_decode_png_stored(png_rgb, len(png_rgb), pout, len(pout), ctypes.byref(wo), ctypes.byref(ho))) == 0
    for i in range(0, len(rgba), 4):
        assert pout.raw[i : i + 3] == rgba[i : i + 3] and pout.raw[i + 3] == 255

    # Reject bad CRC & bad signature
    bad_crc = bytearray(png)
    bad_crc[20] ^= 0xFF
    assert int(lib.xeno_img_decode_png_stored(bytes(bad_crc), len(bad_crc), pout, len(pout), None, None)) == -2
    assert int(lib.xeno_img_decode_png_stored(b"x" * 40, 40, pout, len(pout), None, None)) == -1


# ---------------- #345, #346, #357 audio DSP ----------------


def test_audio_resample_fft_and_hpf_aec() -> None:
    lib = _load_lib("xeno_media")
    lib.xeno_audio_resample_polyphase.argtypes = [
        ctypes.POINTER(ctypes.c_int16), ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_int16), ctypes.c_size_t,
    ]
    lib.xeno_audio_resample_polyphase.restype = ctypes.c_size_t
    lib.xeno_audio_fft_magnitude.argtypes = [
        ctypes.POINTER(ctypes.c_int16), ctypes.c_size_t, ctypes.POINTER(ctypes.c_float),
    ]
    lib.xeno_audio_fft_magnitude.restype = ctypes.c_int
    lib.xeno_audio_hpf_aec.argtypes = [
        ctypes.POINTER(ctypes.c_int16), ctypes.POINTER(ctypes.c_int16), ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_int16), ctypes.c_uint32,
    ]
    lib.xeno_audio_hpf_aec.restype = ctypes.c_int

    # #345 DC exactness & 48k -> 44.1k length
    dc_in = (ctypes.c_int16 * 160)(*([1234] * 160))
    dc_out = (ctypes.c_int16 * 200)()
    rn = int(lib.xeno_audio_resample_polyphase(dc_in, 160, 48000, 44100, dc_out, 200))
    assert rn == 147
    assert all(abs(dc_out[i] - 1234) <= 1 for i in range(10, rn - 10))
    assert int(lib.xeno_audio_resample_polyphase(dc_in, 160, 48000, 48000, dc_out, 200)) == 160
    assert int(lib.xeno_audio_resample_polyphase(dc_in, 160, 48000, 96000, dc_out, 100)) == 0

    # #346 FFT pure sine peaks at exact bin 16
    n_fft = 256
    sine = (ctypes.c_int16 * n_fft)(*(int(20000 * math.sin(2.0 * math.pi * 16 * i / n_fft)) for i in range(n_fft)))
    db = (ctypes.c_float * (n_fft // 2))()
    assert int(lib.xeno_audio_fft_magnitude(sine, n_fft, db)) == 0
    peak_bin = max(range(n_fft // 2), key=lambda k: db[k])
    assert peak_bin == 16 and db[16] > -10.0 and db[64] < -40.0
    assert int(lib.xeno_audio_fft_magnitude(sine, 200, db)) == -1  # non-pow2
    assert int(lib.xeno_audio_fft_magnitude(sine, 2048, db)) == -1  # > 1024

    # #357 HPF attenuates DC & NLMS AEC cancels delayed echo
    n = 512
    dc_mic = (ctypes.c_int16 * n)(*([12000] * n))
    hpf_out = (ctypes.c_int16 * n)()
    assert int(lib.xeno_audio_hpf_aec(dc_mic, None, n, hpf_out, 16000)) == 0
    assert abs(hpf_out[-1]) < 200

    ref = (ctypes.c_int16 * n)(*(((i * 97 + (i * i) % 31) % 24000) - 12000 for i in range(n)))
    mic = (ctypes.c_int16 * n)(*(int(ref[i - 4] * 0.6) if i >= 4 else 0 for i in range(n)))
    aec_out = (ctypes.c_int16 * n)()
    assert int(lib.xeno_audio_hpf_aec(mic, ref, n, aec_out, 16000)) == 0
    e_mic = sum(mic[i] * mic[i] for i in range(256, n))
    e_out = sum(aec_out[i] * aec_out[i] for i in range(256, n))
    assert e_out < e_mic * 0.1


# ---------------- #358 xeno_media_decode_tiles_deque ----------------


def test_media_decode_tiles_deque_roundtrip_and_oob() -> None:
    lib = _load_lib("xeno_media")
    lib.xeno_media_tiled_bound.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
    lib.xeno_media_tiled_bound.restype = ctypes.c_size_t
    lib.xeno_media_pack_tiled_image.argtypes = [
        ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.xeno_media_pack_tiled_image.restype = ctypes.c_size_t
    lib.xeno_media_decode_tiles_deque.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(_TileJob), ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
    ]
    lib.xeno_media_decode_tiles_deque.restype = ctypes.c_int

    w, h, bpp = 130, 70, 4
    src = bytearray(w * h * bpp)
    for y in range(h):
        for x in range(w):
            o = (y * w + x) * bpp
            src[o : o + 4] = bytes(((x * 5) & 0xFF, (y * 7) & 0xFF, (x ^ y) & 0xFF, 255))
    bound = int(lib.xeno_media_tiled_bound(w, h, bpp))
    packed = ctypes.create_string_buffer(bound)
    plen = int(lib.xeno_media_pack_tiled_image(bytes(src), w, h, bpp, packed, bound))
    assert plen > 32

    jobs = (_TileJob * 7)()
    idx = 0
    for ty in range(2):
        for tx in range(3):
            jobs[idx].tile_x = tx
            jobs[idx].tile_y = ty
            idx += 1
    jobs[6].tile_x = 99
    jobs[6].tile_y = 99

    out = ctypes.create_string_buffer(len(src))
    ok = int(lib.xeno_media_decode_tiles_deque(packed.raw[:plen], plen, jobs, 7, out, w, h, bpp))
    assert ok == 6
    assert out.raw == bytes(src)
    assert all(jobs[i].status == 0 for i in range(6))
    assert jobs[6].status != 0


# ---------------- #103 & #115 xl_dom ----------------


def test_bidi_reorder_and_dom_inspect_tree() -> None:
    lib = _load_lib("xl_dom")
    lib.xl_bidi_reorder_utf8.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    lib.xl_bidi_reorder_utf8.restype = ctypes.c_size_t
    lib.xl_dom_inspect_tree.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    lib.xl_dom_inspect_tree.restype = ctypes.c_size_t

    def bidi(s: str) -> str:
        raw = s.encode("utf-8")
        out = ctypes.create_string_buffer(len(raw))
        n = int(lib.xl_bidi_reorder_utf8(raw, len(raw), out, len(out)))
        assert n == len(raw)
        return out.raw[:n].decode("utf-8")

    assert bidi("Hello World") == "Hello World"
    assert bidi("אבג") == "גבא"
    assert bidi("abc אבג def") == "abc גבא def"
    assert bidi("א 123 ב") == "ב 123 א"
    assert bidi("مرحبا") == "ابحرم"
    assert int(lib.xl_bidi_reorder_utf8(b"abc", 3, ctypes.create_string_buffer(2), 2)) == 0

    html = b'<div class="card" id="main"><h2>Hi &amp; "Yo"</h2><p>Line\n2</p></div>'
    jbuf = ctypes.create_string_buffer(2048)
    jn = int(lib.xl_dom_inspect_tree(html, len(html), jbuf, len(jbuf)))
    assert jn > 0
    tree = json.loads(jbuf.raw[:jn].decode("utf-8"))
    assert tree["type"] == "root" and tree["nodes"] == 3
    div = tree["children"][0]
    assert div["tag"] == "div" and div["attrs"]["class"] == "card" and div["attrs"]["id"] == "main"
    assert div["children"][0]["tag"] == "h2"


# ---------------- #114 xl_css_eval_transition & lerp_argb ----------------


def test_css_transition_and_lerp_argb() -> None:
    lib = _load_lib("xl_css")
    lib.xl_css_eval_transition.argtypes = [ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_int]
    lib.xl_css_eval_transition.restype = ctypes.c_float
    lib.xl_css_lerp_argb.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_float, ctypes.c_int]
    lib.xl_css_lerp_argb.restype = ctypes.c_uint32

    assert lib.xl_css_eval_transition(10.0, 110.0, 0.0, 0) == pytest.approx(10.0)
    assert lib.xl_css_eval_transition(10.0, 110.0, 1.0, 0) == pytest.approx(110.0)
    assert lib.xl_css_eval_transition(10.0, 110.0, -5.0, 1) == pytest.approx(10.0)
    assert lib.xl_css_eval_transition(10.0, 110.0, 9.0, 1) == pytest.approx(110.0)
    assert lib.xl_css_eval_transition(10.0, 110.0, math.nan, 1) == pytest.approx(10.0)

    mid_lin = lib.xl_css_eval_transition(0.0, 100.0, 0.5, 0)
    mid_ease = lib.xl_css_eval_transition(0.0, 100.0, 0.5, 1)
    mid_in = lib.xl_css_eval_transition(0.0, 100.0, 0.5, 2)
    mid_out = lib.xl_css_eval_transition(0.0, 100.0, 0.5, 3)
    assert mid_lin == pytest.approx(50.0, abs=0.01)
    assert mid_in < mid_lin < mid_out
    assert mid_ease > 70.0

    assert int(lib.xl_css_lerp_argb(0xFF000000, 0xFF00FF80, 0.5, 0)) == 0xFF008040
    assert int(lib.xl_css_lerp_argb(0xFF112233, 0xFF445566, 0.0, 4)) == 0xFF112233
    assert int(lib.xl_css_lerp_argb(0xFF112233, 0xFF445566, 1.0, 4)) == 0xFF445566


# ---------------- #113, #117, #321 xl_layout ----------------


def test_layout_select_paginate_and_math() -> None:
    lib = _load_lib("xl_layout")
    lib.xl_layout_select_text_range.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.c_float, ctypes.c_float,
        ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.xl_layout_select_text_range.restype = ctypes.c_size_t
    lib.xl_layout_paginate_columns.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_float, ctypes.c_float, ctypes.c_uint32, ctypes.c_float,
        ctypes.POINTER(_PageCol), ctypes.c_size_t,
    ]
    lib.xl_layout_paginate_columns.restype = ctypes.c_size_t
    lib.xl_math_layout_expr.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(_MathBox), ctypes.c_size_t,
    ]
    lib.xl_math_layout_expr.restype = ctypes.c_size_t

    html = b"<style>body{margin:0;padding:0;}p{height:60px;margin:0;}</style><body><p>Hello XENO v12</p><p>Page two</p><p>Col three</p></body>"
    sel = ctypes.create_string_buffer(128)
    sn = int(lib.xl_layout_select_text_range(html, len(html), 0.0, 0.0, 80.0, 12.0, 400.0, 300.0, sel, len(sel)))
    assert sn > 0 and sel.value.startswith(b"Hello")

    # Reversed drag coordinates yield identical selection
    sel2 = ctypes.create_string_buffer(128)
    sn2 = int(lib.xl_layout_select_text_range(html, len(html), 80.0, 12.0, 0.0, 0.0, 400.0, 300.0, sel2, len(sel2)))
    assert sn2 == sn and sel2.value == sel.value

    # Multi-column pagination
    cols = (_PageCol * 16)()
    pn = int(lib.xl_layout_paginate_columns(html, len(html), 420.0, 90.0, 2, 20.0, cols, 16))
    assert pn >= 2
    assert cols[0].col_idx == 0 and cols[0].x == pytest.approx(0.0) and cols[0].w == pytest.approx(200.0)
    assert cols[1].col_idx == 1 and cols[1].x == pytest.approx(220.0)
    assert int(lib.xl_layout_paginate_columns(html, len(html), 420.0, 90.0, 0, 20.0, cols, 16)) == 0

    # LaTeX math typesetter
    tex = br"\frac{a+b}{\sqrt{x^2+y_1}}+\alpha\pi\Sigma\infty"
    boxes = (_MathBox * 64)()
    mn = int(lib.xl_math_layout_expr(tex, len(tex), boxes, 64))
    assert mn >= 12
    kinds = {boxes[i].kind for i in range(mn)}
    assert {0, 1, 2, 3}.issubset(kinds)
    texts = [bytes(boxes[i].text[: boxes[i].text_len]).decode("utf-8") for i in range(mn)]
    assert "α" in texts and "π" in texts and "Σ" in texts and "∞" in texts
    assert all(boxes[i].w > 0.0 and boxes[i].h > 0.0 and boxes[i].y >= 0.0 for i in range(mn))
    assert int(lib.xl_math_layout_expr(b"", 0, boxes, 64)) == 0


# ---------------- #118 AVX2 vs scalar bit-exactness ----------------


def test_avx2_matches_scalar_bit_exact(tmp_path: Path) -> None:
    src = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "xeno_kernels.h"
int main(void) {
    uint8_t fb[128 * 32 * 4];
    memset(fb, 0x22, sizeof(fb));
    float x[2] = {3.0f, 7.0f}, y[2] = {2.0f, 5.0f}, w[2] = {97.0f, 83.0f}, h[2] = {19.0f, 17.0f};
    uint32_t c[2] = {0xFF123456u, 0x80ABCDEFu};
    assert(xl_paint_boxes(fb, 128u, 32u, x, y, w, h, c, 2u) == 2);
    uint8_t in_p[64 * 16], out_p[64 * 16];
    for (int i = 0; i < 64 * 16; i++) in_p[i] = (uint8_t)((i * 37) & 0xFF);
    assert(xeno_media_h264_bipred_conv3x3(in_p, 64, 16, 40, 24, 6, -3, out_p) == 0);
    uint32_t h1 = 0u, h2 = 0u;
    for (size_t i = 0; i < sizeof(fb); i++) h1 = h1 * 131u + fb[i];
    for (size_t i = 0; i < sizeof(out_p); i++) h2 = h2 * 131u + out_p[i];
    printf("%u %u\n", h1, h2);
    return 0;
}
"""
    c_file = tmp_path / "avx2_cmp.c"
    c_file.write_text(src, encoding="utf-8")
    exe_s = tmp_path / ("cmp_s.exe" if sys.platform == "win32" else "cmp_s")
    exe_a = tmp_path / ("cmp_a.exe" if sys.platform == "win32" else "cmp_a")
    base_cmd = ["gcc", "-O3", "-std=c99", "-Wall", "-Wextra", "-Werror", "-Ikernels", str(c_file), "kernels/xl_paint.c", "kernels/xeno_media_codec.c"]
    subprocess.run([*base_cmd, "-mno-avx2", "-o", str(exe_s)], cwd=ROOT, check=True)
    subprocess.run([*base_cmd, "-mavx2", "-o", str(exe_a)], cwd=ROOT, check=True)
    out_s = subprocess.run([str(exe_s)], capture_output=True, text=True, check=True).stdout.strip()
    out_a = subprocess.run([str(exe_a)], capture_output=True, text=True, check=True).stdout.strip()
    assert out_s == out_a


# ---------------- #120 xl_diff_harness SSIM & Delta-E ----------------


def test_diff_harness_ssim_delta_e_and_compare_dir(tmp_path: Path) -> None:
    diff_mod = _load_module("xl_diff_harness", _DIFF_PATH)
    w, h = 16, 16
    img_a = bytes([30, 80, 140, 255]) * (w * h)
    img_b = bytes([60, 110, 170, 255]) * (w * h)
    assert diff_mod.compute_ssim_rgba(img_a, img_a, w, h) == pytest.approx(1.0)
    assert diff_mod.compute_delta_e(img_a, img_a, w, h) == pytest.approx(0.0)
    assert diff_mod.compute_ssim_rgba(img_a, img_b, w, h) < 0.99
    assert diff_mod.compute_delta_e(img_a, img_b, w, h) > 5.0

    # End-to-end CLI regression gate (default ALL_PAGES_OK, self-compare OK, perturbed FAIL)
    base_dir = tmp_path / "base"
    run_dir = tmp_path / "run"
    p_def = subprocess.run([sys.executable, _DIFF_PATH, "--out-dir", str(base_dir), "--width", "320", "--height", "180"], capture_output=True, text=True, check=False)
    assert p_def.returncode == 0 and "ALL_PAGES_OK" in p_def.stdout

    p_ok = subprocess.run(
        [sys.executable, _DIFF_PATH, "--out-dir", str(run_dir), "--compare-dir", str(base_dir), "--width", "320", "--height", "180"],
        capture_output=True, text=True, check=False,
    )
    assert p_ok.returncode == 0 and "COMPARE_OK" in p_ok.stdout

    # Replace index.png with solid color -> regression gate must fail
    (base_dir / "index.png").write_bytes(_encode_png_stored(bytes([255, 0, 0, 255]) * (320 * 180), 320, 180))
    p_fail = subprocess.run(
        [sys.executable, _DIFF_PATH, "--out-dir", str(run_dir), "--compare-dir", str(base_dir), "--width", "320", "--height", "180"],
        capture_output=True, text=True, check=False,
    )
    assert p_fail.returncode != 0 and "COMPARE_FAILED" in p_fail.stderr


# ---------------- #348 build_c99_lto.py ----------------


def test_build_c99_lto_dry_run_and_budget(tmp_path: Path) -> None:
    p_dry = subprocess.run(
        [sys.executable, _LTO_PATH, "--dry-run", "--bolt", "--out-dir", str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert p_dry.returncode == 0
    plan = json.loads(p_dry.stdout)
    assert len(plan["targets"]) == 7 and plan["lto"] is True
    assert all(t["status"] == "dry_run" for t in plan["targets"])

    p_build = subprocess.run(
        [sys.executable, _LTO_PATH, "--out-dir", str(tmp_path / "out")],
        capture_output=True, text=True, check=False,
    )
    assert p_build.returncode == 0, p_build.stdout + p_build.stderr
    report = json.loads(p_build.stdout)
    assert len(report["targets"]) == 7
    assert all(t["status"] == "ok" and t["bytes"] <= 350_000 for t in report["targets"])
