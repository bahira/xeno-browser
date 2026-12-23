"""Security, overflow, bounds, alignment, and concurrency tests for C99 kernels & bridges."""

from __future__ import annotations

import concurrent.futures
import ctypes
import math
import os
import struct
import sys
import zlib

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_media
import xl_html_shield


def _load_xl_browser_lib() -> ctypes.CDLL | None:
    for name in ("xl_browser.dll", "libxl_browser.so", "libxl_browser.dylib"):
        path = os.path.join(ROOT, "kernels", name)
        if os.path.isfile(path):
            kwargs = {"winmode": 0x00001100} if sys.platform == "win32" else {}
            lib = ctypes.CDLL(path, **kwargs)
            lib.xl_layout_and_cull.argtypes = [
                ctypes.POINTER(ctypes.c_float),
                ctypes.POINTER(ctypes.c_float),
                ctypes.POINTER(ctypes.c_float),
                ctypes.POINTER(ctypes.c_float),
                ctypes.POINTER(ctypes.c_uint8),
                ctypes.c_size_t,
                ctypes.c_float,
                ctypes.c_float,
            ]
            lib.xl_layout_and_cull.restype = ctypes.c_size_t
            lib.xl_xvm_pick_victim.argtypes = [
                ctypes.POINTER(ctypes.c_float),
                ctypes.POINTER(ctypes.c_float),
                ctypes.POINTER(ctypes.c_float),
                ctypes.c_size_t,
                ctypes.c_float,
            ]
            lib.xl_xvm_pick_victim.restype = ctypes.c_size_t
            return lib
    return None


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_xeno_media_rejects_overflow_and_crafted_headers():
    lib = xeno_media.MEDIA_LIB
    assert lib is not None

    # Direct C99 bound overflow checks (bypassing Python wrapper guards)
    assert int(lib.xeno_media_image_bound(0xFFFFFFFF, 0xFFFFFFFF, 4)) == 0
    assert int(lib.xeno_media_image_bound(1, 1, 2)) == 0
    assert int(lib.xeno_media_image_bound(0, 10, 4)) == 0
    assert int(lib.xeno_media_mv_bound(0xFFFFFFFF, 2)) == 0
    assert int(lib.xeno_media_mv_bound(0, 10)) == 0
    assert int(lib.xeno_media_audio_bound(ctypes.c_size_t(-1).value)) == 0

    # Python wrapper header cap checks before allocation
    bad_img = b"XIMG" + struct.pack("<IIII", 0xFFFFFFFF, 0xFFFFFFFF, 4, 0) + b"\x00\x00"
    with pytest.raises(ValueError):
        xeno_media.unpack_image(bad_img)

    oversized_dim = b"XIMG" + struct.pack("<IIII", 16385, 1, 4, 0) + b"\x00\x00"
    with pytest.raises(ValueError):
        xeno_media.unpack_image(oversized_dim)

    bad_bpp = b"XIMG" + struct.pack("<IIII", 4, 4, 2, 0) + b"\x00\x00"
    with pytest.raises(ValueError):
        xeno_media.unpack_image(bad_bpp)

    huge_xaud = b"XAUD" + struct.pack("<IIII", xeno_media.MAX_AUDIO_SAMPLES + 1, 44100, 1, 0) + b"\x00\x00"
    with pytest.raises(ValueError):
        xeno_media.unpack_audio_pcm16(huge_xaud)

    huge_xmvp = b"XMVP" + struct.pack("<IIIB", 10000, 10000, 0, 0) + b"\x00\x00\x00"
    with pytest.raises(ValueError):
        xeno_media.unpack_mv_frame(huge_xmvp)

    with pytest.raises(ValueError):
        xeno_media.pack_mv_frame([200], [0], [0], 1, 1)


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_xeno_media_rejects_malformed_tans11_streams():
    def _wrap_ximg(plane: bytes, w: int = 8, h: int = 8, bpp: int = 1) -> bytes:
        hdr = b"XIMG" + struct.pack("<IIII", w, h, bpp, 0)
        return hdr + plane

    # Truncated plane
    with pytest.raises(RuntimeError):
        xeno_media.unpack_image(_wrap_ximg(b"\x01\x01"))

    # Mode 0x01 with n_syms == 1 (invalid; mode 0xFF must be used)
    one_sym = bytes([0x01, 0x00, 0x41, 0x00, 0x08]) + b"\x00" * 24
    with pytest.raises(RuntimeError):
        xeno_media.unpack_image(_wrap_ximg(one_sym))

    # Zero-frequency symbol in mode 0x01
    zero_freq = bytes([0x01, 0x01, 0x41, 0x00, 0x00, 0x42, 0x00, 0x08]) + b"\x00" * 24
    with pytest.raises(RuntimeError):
        xeno_media.unpack_image(_wrap_ximg(zero_freq))

    # Duplicate symbol in mode 0x01
    dup_sym = bytes([0x01, 0x01, 0x41, 0x00, 0x04, 0x41, 0x00, 0x04]) + b"\x00" * 24
    with pytest.raises(RuntimeError):
        xeno_media.unpack_image(_wrap_ximg(dup_sym))

    # Invalid bit_off > 7
    bad_bitoff = bytes([0x01, 0x01, 0x41, 0x00, 0x04, 0x42, 0x00, 0x04]) + b"\x00" * 10 + bytes([9]) + struct.pack("<I", 0) + b"\x00" * 8
    with pytest.raises(RuntimeError):
        xeno_media.unpack_image(_wrap_ximg(bad_bitoff))

    # Huge slen overflowing src_len
    huge_slen = bytes([0x01, 0x01, 0x41, 0x00, 0x04, 0x42, 0x00, 0x04]) + b"\x00" * 10 + bytes([0]) + struct.pack("<I", 0xFFFFFFFF) + b"\x00" * 8
    with pytest.raises(RuntimeError):
        xeno_media.unpack_image(_wrap_ximg(huge_slen))

    # XMG2 with n_run > n_sym must fail without mutating out-params
    lib = xeno_media.MEDIA_LIB
    assert lib is not None
    bad_xmg2 = b"XMG2" + struct.pack("<IIIIII", 8, 8, 1, 0, 4, 5) + b"\x00" * 8
    out_buf = ctypes.create_string_buffer(64)
    w_o, h_o, b_o = ctypes.c_uint32(99), ctypes.c_uint32(88), ctypes.c_uint32(77)
    assert int(lib.xeno_media_unpack_image(bad_xmg2, len(bad_xmg2), out_buf, 64, ctypes.byref(w_o), ctypes.byref(h_o), ctypes.byref(b_o))) == -4
    assert (w_o.value, h_o.value, b_o.value) == (99, 88, 77)

    # XAUD shorter than 22 bytes rejected by Python wrapper
    short_xaud = b"XAUD" + struct.pack("<IIII", 0, 44100, 1, 0) + b"\x00"
    with pytest.raises(ValueError):
        xeno_media.unpack_audio_pcm16(short_xaud)

    # Deferred out-params on corrupt XAUD and XMVP CRC mismatch
    valid_xaud = xeno_media.pack_audio_pcm16(b"\x01\x00\x02\x00\x03\x00\x04\x00", 48000, 2)
    bad_xaud = bytearray(valid_xaud)
    bad_xaud[16] ^= 0x01
    pcm_out = ctypes.create_string_buffer(8)
    sr_o, ch_o = ctypes.c_uint32(12345), ctypes.c_uint32(7)
    assert int(lib.xeno_media_unpack_audio_pcm16(bytes(bad_xaud), len(bad_xaud), pcm_out, 4, ctypes.byref(sr_o), ctypes.byref(ch_o))) == -7
    assert (sr_o.value, ch_o.value) == (12345, 7)

    valid_xmvp = xeno_media.pack_mv_frame([1, 1, 1, 1], [-1, -1, -1, -1], [0, 0, 0, 0], 2, 2)
    bad_xmvp = bytearray(valid_xmvp)
    bad_xmvp[12] ^= 0x01
    dx_a = (ctypes.c_int8 * 4)()
    dy_a = (ctypes.c_int8 * 4)()
    rf_a = (ctypes.c_uint8 * 4)()
    wb_o, hb_o = ctypes.c_uint32(55), ctypes.c_uint32(66)
    assert int(lib.xeno_media_unpack_mv_frame(bytes(bad_xmvp), len(bad_xmvp), dx_a, dy_a, rf_a, 4, ctypes.byref(wb_o), ctypes.byref(hb_o))) == -11
    assert (wb_o.value, hb_o.value) == (55, 66)


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_xeno_media_bipred_overflow_overlap_and_null():
    lib = xeno_media.MEDIA_LIB
    assert lib is not None

    buf = ctypes.create_string_buffer(16)
    out = ctypes.create_string_buffer(16)
    # NULL pointers
    assert int(lib.xeno_media_h264_bipred_conv3x3(None, 4, 4, 32, 32, 6, 0, out)) == -1
    assert int(lib.xeno_media_h264_bipred_conv3x3(buf, 4, 4, 32, 32, 6, 0, None)) == -1
    # In-place overlap
    assert int(lib.xeno_media_h264_bipred_conv3x3(buf, 4, 4, 32, 32, 6, 0, buf)) == -1
    # Partial overlap
    buf_ptr = ctypes.cast(buf, ctypes.c_void_p).value
    assert buf_ptr is not None
    assert int(lib.xeno_media_h264_bipred_conv3x3(buf, 3, 3, 32, 32, 6, 0, ctypes.c_char_p(buf_ptr + 1))) == -1
    # Width*height overflow in int32
    assert int(lib.xeno_media_h264_bipred_conv3x3(buf, 0x40000000, 4, 32, 32, 6, 0, out)) == -1

    # Extreme signed weights (must not overflow int32 or produce UB)
    plane = bytes([0, 64, 128, 192, 255, 1, 2, 3, 4])
    res_min = xeno_media.h264_bipred_conv3x3(plane, 3, 3, -2147483648, -2147483648, 6, -100)
    assert res_min == b"\x00" * 9
    res_max = xeno_media.h264_bipred_conv3x3(plane, 3, 3, 2147483647, 2147483647, 0, 2147483647)
    assert all(b in (0, 255) for b in res_max)

    # int32_t overflow rejection on w0, w1, offset
    with pytest.raises(ValueError):
        xeno_media.h264_bipred_conv3x3(plane, 3, 3, 2147483648, 0, 6, 0)
    with pytest.raises(ValueError):
        xeno_media.h264_bipred_conv3x3(plane, 3, 3, 0, -2147483649, 6, 0)
    with pytest.raises(ValueError):
        xeno_media.h264_bipred_conv3x3(plane, 3, 3, 32, 32, 6, 2147483648)


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_xeno_media_unaligned_pcm16_and_int16_min_delta():
    lib = xeno_media.MEDIA_LIB
    assert lib is not None

    samples = [-32768, 32767, -32768, 0, 32767, -1, 1, -32768]
    raw_pcm = struct.pack("<" + "h" * len(samples), *samples)
    # Place PCM payload at +1 byte unaligned offset inside ctypes buffers
    in_buf = ctypes.create_string_buffer(b"\xAA" + raw_pcm + b"\xBB")
    out_buf = ctypes.create_string_buffer(len(raw_pcm) + 2)
    dst_cap = int(lib.xeno_media_audio_bound(len(samples)))
    dst = ctypes.create_string_buffer(dst_cap)

    in_ptr = ctypes.c_char_p(ctypes.addressof(in_buf) + 1)
    out_ptr = ctypes.c_char_p(ctypes.addressof(out_buf) + 1)
    written = int(lib.xeno_media_pack_audio_pcm16(in_ptr, len(samples), 48000, 2, dst, dst_cap))
    assert written > 0
    sr_o, ch_o = ctypes.c_uint32(), ctypes.c_uint32()
    rc = int(lib.xeno_media_unpack_audio_pcm16(dst, written, out_ptr, len(samples), ctypes.byref(sr_o), ctypes.byref(ch_o)))
    assert rc == 0
    assert (sr_o.value, ch_o.value) == (48000, 2)
    assert out_buf.raw[1 : 1 + len(raw_pcm)] == raw_pcm

    # Also verify exact IEEE CRC32 stored in XIMG header matches zlib.crc32
    px = bytes(range(64))
    packed = xeno_media.pack_image(px, 4, 4, 4)
    stored_crc = struct.unpack_from("<I", packed, 16)[0]
    assert stored_crc == (zlib.crc32(px) & 0xFFFFFFFF)


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_xeno_media_concurrent_crc32_and_roundtrip():
    payloads = [bytes([(i * 17 + k * 31) & 0xFF for k in range(256)]) for i in range(8)]

    def _roundtrip(idx: int) -> bool:
        raw = payloads[idx]
        blob = xeno_media.pack_image(raw, 8, 8, 4)
        out, w, h, bpp = xeno_media.unpack_image(blob)
        return (w, h, bpp) == (8, 8, 4) and out == raw

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_roundtrip, range(8)))
    assert all(results)


@pytest.mark.skipif(not xl_html_shield.is_native_available(), reason="Native xl_html_shield not built")
def test_xl_html_shield_url_bypasses_and_fail_closed():
    assert xl_html_shield.is_url_blocked_native("https://doubleclick.net./ad.js") is True
    assert xl_html_shield.is_url_blocked_native("https://sub.githubassets.com./assets/app.css") is False
    assert xl_html_shield.is_url_blocked_native("https://localhost./pagead/x") is False
    assert xl_html_shield.is_url_blocked_native("https://evil.com\\@doubleclick.net") is False
    assert xl_html_shield.is_url_blocked_native("https://doubleclick.net\\@evil.com") is True
    assert xl_html_shield.is_url_blocked_native("http://[::1]:8080/pagead/x") is False
    assert xl_html_shield.is_url_blocked_native("https://[2001:db8::1]/pagead/x") is True
    assert xl_html_shield.is_url_blocked_native("https://[::1/ad") is False
    # Malformed UTF-8 surrogate and embedded NUL / ASCII control chars fail closed
    assert xl_html_shield.is_url_blocked_native("https://example.com/\ud800") is True
    assert xl_html_shield.is_url_blocked_native("https://example.com/\x00doubleclick.net") is True
    assert xl_html_shield.is_url_blocked_native("\r\n") is True
    assert xl_html_shield.is_url_blocked_native("https://example.com/\x7fpath") is True
    # Leading/trailing spaces stripped in C99 xl_url_is_blocked; ads-twitter.com subdomains blocked
    assert xl_html_shield.is_url_blocked_native(" https://doubleclick.net") is True
    assert xl_html_shield.is_url_blocked_native("   https://doubleclick.net/ad.js   ") is True
    assert xl_html_shield.is_url_blocked_native("https://ads-twitter.com/pixel") is True
    assert xl_html_shield.is_url_blocked_native("https://static.ads-twitter.com/uwt.js") is True
    assert xl_html_shield.is_url_blocked_native("https://sub.ads-twitter.com/track") is True
    # Direct C99 whitespace-trim check with tab/CRLF
    lib = xl_html_shield.SHIELD_LIB
    assert lib is not None
    ws_url = b"\t\r\n https://doubleclick.net/ad \f\v\n"
    assert int(lib.xl_url_is_blocked(ws_url, len(ws_url))) == 1


@pytest.mark.skipif(not xl_html_shield.is_native_available(), reason="Native xl_html_shield not built")
def test_xl_html_shield_overflow_depth_inplace_and_bounded():
    # Mismatched closing tag when depth > 64 must NOT pop skip_stack or clear overflow_depth
    deep_leak = (
        "<noscript>"
        + ("<nav>" * 63)
        + "<aside>"
        + "</noscript>"
        + "<p>MUST_STAY_HIDDEN</p>"
        + "</aside>"
        + ("</nav>" * 63)
        + "</noscript>"
        + "<p>VISIBLE</p>"
    )
    clean, _, backend = xl_html_shield.strip_html_bloat(deep_leak)
    assert backend == "xl-shield-c99"
    assert "MUST_STAY_HIDDEN" not in clean
    assert "<p>VISIBLE</p>" in clean

    # Balanced 70-deep nesting unwinds cleanly
    balanced = ("<noscript>" * 70) + "secret" + ("</noscript>" * 70) + "<p>ok</p>"
    clean_b, _, _ = xl_html_shield.strip_html_bloat(balanced)
    assert "secret" not in clean_b
    assert "<p>ok</p>" in clean_b

    # HTML5 form-feed ('\f') whitespace delimiter & raw-text quoted '>' closing tag
    ff_clean, ff_blk, _ = xl_html_shield.strip_html_bloat('<script\fx=1>var a=1;</script x="><p>after</p>')
    assert ff_blk == 1
    assert ff_clean == "<p>after</p>"
    ff_style, ff_sblk, _ = xl_html_shield.strip_html_bloat('<style\fmedia="all">body{}</style x="><p>ok</p>')
    assert ff_sblk == 1
    assert ff_style == "<p>ok</p>"

    # In-place out == html and bounded truncation canary check via direct ctypes
    lib = xl_html_shield.SHIELD_LIB
    assert lib is not None
    raw = b"<script>alert(1)</script><p>hello world</p>"
    buf = ctypes.create_string_buffer(raw)
    blocked = ctypes.c_int32(0)
    written = int(lib.xl_html_shield_strip(buf, len(raw), buf, ctypes.byref(blocked)))
    assert blocked.value == 1
    assert buf.raw[:written] == b"<p>hello world</p>"

    canary = ctypes.create_string_buffer(b"Z" * 16, 16)
    written_b = int(lib.xl_html_shield_strip_bounded(raw, len(raw), canary, 5, ctypes.byref(blocked)))
    assert written_b == 5
    assert canary.raw[:5] == b"<p>he"
    assert canary.raw[5:] == b"Z" * 11


def test_xl_browser_runtime_null_nan_and_negative_guards():
    lib = _load_xl_browser_lib()
    if lib is None:
        pytest.skip("Native xl_browser library not built")

    # NULL / n=0 guards
    assert int(lib.xl_layout_and_cull(None, None, None, None, None, 0, 0.0, 100.0)) == 0
    assert int(lib.xl_layout_and_cull(None, None, None, None, None, 3, 0.0, 100.0)) == 0
    assert int(lib.xl_xvm_pick_victim(None, None, None, 0, 10.0)) == 0
    assert int(lib.xl_xvm_pick_victim(None, None, None, 3, 10.0)) == 0

    # Negative view_h & NaN scroll_y yield 0 visible blocks while computing layout
    h = (ctypes.c_float * 2)(100.0, 100.0)
    m = (ctypes.c_float * 2)(10.0, 10.0)
    yt = (ctypes.c_float * 2)()
    yb = (ctypes.c_float * 2)()
    vis = (ctypes.c_uint8 * 2)(9, 9)
    assert int(lib.xl_layout_and_cull(h, m, yt, yb, vis, 2, 10.0, -5.0)) == 0
    assert list(vis) == [0, 0]
    assert list(yt) == [0.0, 110.0]
    assert list(yb) == [100.0, 210.0]

    assert int(lib.xl_layout_and_cull(h, m, yt, yb, vis, 2, math.nan, 100.0)) == 0
    assert list(vis) == [0, 0]

    # hits == -1.0 (would divide by zero without guard), NaN slot 0 skipped for valid slot 1
    lt = (ctypes.c_float * 2)(0.0, 0.0)
    ht = (ctypes.c_float * 2)(-1.0, 0.0)
    kb = (ctypes.c_float * 2)(math.nan, 50.0)
    assert int(lib.xl_xvm_pick_victim(lt, ht, kb, 2, 10.0)) == 1
