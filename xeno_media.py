#!/usr/bin/env python3
"""
XENO-MEDIA v1 — Python ctypes bridge for the native C99 5-Lane tANS-11 Media Codec.

Provides 100% lossless bit-exact (memcmp == 0 + CRC32) compression and ultra-fast
CPU decoding for:
  - XIMG: RGBA / RGB images, sprites, thumbnails, and framebuffers
  - XAUD: 16-bit PCM audio streams (e.g. XENO-Browser's 5s Tenor Choir Jingle)
"""

from __future__ import annotations

import ctypes
import io
import os
import struct
import sys
import wave
from typing import Optional, Tuple


def _load_media_lib() -> Optional[ctypes.CDLL]:
    roots = [
        getattr(sys, "_MEIPASS", ""),
        os.path.dirname(os.path.abspath(__file__)),
    ]
    names = ["xeno_media.dll", "libxeno_media.so", "libxeno_media.dylib"]
    for r in roots:
        if not r:
            continue
        for name in names:
            p = os.path.join(r, "kernels", name)
            if os.path.isfile(p):
                try:
                    lib = ctypes.CDLL(p)
                    lib.xeno_media_image_bound.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
                    lib.xeno_media_image_bound.restype = ctypes.c_size_t
                    lib.xeno_media_pack_image.argtypes = [
                        ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                        ctypes.c_char_p, ctypes.c_size_t,
                    ]
                    lib.xeno_media_pack_image.restype = ctypes.c_size_t
                    lib.xeno_media_unpack_image.argtypes = [
                        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t,
                        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
                    ]
                    lib.xeno_media_unpack_image.restype = ctypes.c_int

                    lib.xeno_media_audio_bound.argtypes = [ctypes.c_size_t]
                    lib.xeno_media_audio_bound.restype = ctypes.c_size_t
                    lib.xeno_media_pack_audio_pcm16.argtypes = [
                        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32,
                        ctypes.c_char_p, ctypes.c_size_t,
                    ]
                    lib.xeno_media_pack_audio_pcm16.restype = ctypes.c_size_t
                    lib.xeno_media_unpack_audio_pcm16.argtypes = [
                        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t,
                        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
                    ]
                    lib.xeno_media_unpack_audio_pcm16.restype = ctypes.c_int

                    for sym in ("xeno_media_mv_bound", "xeno_media_pack_mv_frame",
                                "xeno_media_unpack_mv_frame", "xeno_media_h264_bipred_conv3x3"):
                        if hasattr(lib, sym):
                            if sym == "xeno_media_mv_bound":
                                lib.xeno_media_mv_bound.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
                                lib.xeno_media_mv_bound.restype = ctypes.c_size_t
                            elif sym == "xeno_media_pack_mv_frame":
                                lib.xeno_media_pack_mv_frame.argtypes = [
                                    ctypes.POINTER(ctypes.c_int8),
                                    ctypes.POINTER(ctypes.c_int8),
                                    ctypes.POINTER(ctypes.c_uint8),
                                    ctypes.c_uint32, ctypes.c_uint32,
                                    ctypes.c_char_p, ctypes.c_size_t,
                                ]
                                lib.xeno_media_pack_mv_frame.restype = ctypes.c_size_t
                            elif sym == "xeno_media_unpack_mv_frame":
                                lib.xeno_media_unpack_mv_frame.argtypes = [
                                    ctypes.c_char_p, ctypes.c_size_t,
                                    ctypes.POINTER(ctypes.c_int8),
                                    ctypes.POINTER(ctypes.c_int8),
                                    ctypes.POINTER(ctypes.c_uint8),
                                    ctypes.c_size_t,
                                    ctypes.POINTER(ctypes.c_uint32),
                                    ctypes.POINTER(ctypes.c_uint32),
                                ]
                                lib.xeno_media_unpack_mv_frame.restype = ctypes.c_int
                            elif sym == "xeno_media_h264_bipred_conv3x3":
                                lib.xeno_media_h264_bipred_conv3x3.argtypes = [
                                    ctypes.c_char_p,
                                    ctypes.c_int32, ctypes.c_int32,
                                    ctypes.c_int32, ctypes.c_int32,
                                    ctypes.c_int32, ctypes.c_int32,
                                    ctypes.c_char_p,
                                ]
                                lib.xeno_media_h264_bipred_conv3x3.restype = ctypes.c_int
                    return lib
                except OSError:
                    continue
    return None


MEDIA_LIB = _load_media_lib()


def is_native_available() -> bool:
    return MEDIA_LIB is not None


def pack_image(pixels: bytes, width: int, height: int, bpp: int = 4) -> bytes:
    if MEDIA_LIB is None:
        raise RuntimeError("Native xeno_media library not compiled/loaded")
    expected = width * height * bpp
    if len(pixels) != expected:
        raise ValueError(f"Expected {expected} pixel bytes, got {len(pixels)}")
    bound = int(MEDIA_LIB.xeno_media_image_bound(width, height, bpp))
    dst = ctypes.create_string_buffer(bound)
    written = int(MEDIA_LIB.xeno_media_pack_image(pixels, width, height, bpp, dst, bound))
    if written == 0:
        raise RuntimeError("xeno_media_pack_image failed")
    return dst.raw[:written]


def unpack_image(blob: bytes) -> Tuple[bytes, int, int, int]:
    if MEDIA_LIB is None:
        raise RuntimeError("Native xeno_media library not compiled/loaded")
    if len(blob) < 20 or blob[:4] not in (b"XIMG", b"XMG2"):
        raise ValueError("Invalid XIMG/XMG2 header")
    w, h, bpp = struct.unpack_from("<III", blob, 4)
    n = w * h * bpp
    out = ctypes.create_string_buffer(n)
    w_o, h_o, b_o = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
    rc = int(MEDIA_LIB.xeno_media_unpack_image(blob, len(blob), out, n, ctypes.byref(w_o), ctypes.byref(h_o), ctypes.byref(b_o)))
    if rc != 0:
        raise RuntimeError(f"xeno_media_unpack_image failed with rc={rc} (CRC32/format error)")
    return out.raw[:n], int(w_o.value), int(h_o.value), int(b_o.value)


def pack_audio_pcm16(pcm_bytes: bytes, sample_rate: int = 44100, channels: int = 1) -> bytes:
    if MEDIA_LIB is None:
        raise RuntimeError("Native xeno_media library not compiled/loaded")
    if len(pcm_bytes) % 2 != 0:
        raise ValueError("PCM16 byte length must be even")
    n_samples = len(pcm_bytes) // 2
    bound = int(MEDIA_LIB.xeno_media_audio_bound(n_samples))
    dst = ctypes.create_string_buffer(bound)
    written = int(MEDIA_LIB.xeno_media_pack_audio_pcm16(pcm_bytes, n_samples, sample_rate, channels, dst, bound))
    if written == 0:
        raise RuntimeError("xeno_media_pack_audio_pcm16 failed")
    return dst.raw[:written]


def unpack_audio_pcm16(blob: bytes) -> Tuple[bytes, int, int]:
    if MEDIA_LIB is None:
        raise RuntimeError("Native xeno_media library not compiled/loaded")
    if len(blob) < 20 or blob[:4] != b"XAUD":
        raise ValueError("Invalid XAUD header")
    n_samples = struct.unpack_from("<I", blob, 4)[0]
    out = ctypes.create_string_buffer(n_samples * 2)
    sr_o, ch_o = ctypes.c_uint32(), ctypes.c_uint32()
    rc = int(MEDIA_LIB.xeno_media_unpack_audio_pcm16(blob, len(blob), out, n_samples, ctypes.byref(sr_o), ctypes.byref(ch_o)))
    if rc != 0:
        raise RuntimeError(f"xeno_media_unpack_audio_pcm16 failed with rc={rc} (CRC32/format error)")
    return out.raw[: n_samples * 2], int(sr_o.value), int(ch_o.value)


def pack_wav_bytes(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise ValueError("Only 16-bit PCM WAV supported")
        sr = wf.getframerate()
        ch = wf.getnchannels()
        pcm = wf.readframes(wf.getnframes())
    return pack_audio_pcm16(pcm, sample_rate=sr, channels=ch)


def unpack_xaud_to_wav_bytes(xaud_blob: bytes) -> bytes:
    pcm, sr, ch = unpack_audio_pcm16(xaud_blob)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm)
    return buf.getvalue()


def pack_mv_frame(mv_dx: list[int], mv_dy: list[int], ref_idx: list[int], w_blk: int, h_blk: int) -> bytes:
    if MEDIA_LIB is None or not hasattr(MEDIA_LIB, "xeno_media_pack_mv_frame"):
        raise RuntimeError("Native xeno_media XMVP symbols not compiled/loaded")
    n = w_blk * h_blk
    if len(mv_dx) != n or len(mv_dy) != n or len(ref_idx) != n:
        raise ValueError("MV arrays must match w_blk * h_blk")
    dx_a = (ctypes.c_int8 * n)(*mv_dx)
    dy_a = (ctypes.c_int8 * n)(*mv_dy)
    rf_a = (ctypes.c_uint8 * n)(*ref_idx)
    bound = int(MEDIA_LIB.xeno_media_mv_bound(w_blk, h_blk))
    dst = ctypes.create_string_buffer(bound)
    written = int(MEDIA_LIB.xeno_media_pack_mv_frame(dx_a, dy_a, rf_a, w_blk, h_blk, dst, bound))
    if written == 0:
        raise RuntimeError("xeno_media_pack_mv_frame failed")
    return dst.raw[:written]


def unpack_mv_frame(blob: bytes) -> Tuple[list[int], list[int], list[int], int, int]:
    if MEDIA_LIB is None or not hasattr(MEDIA_LIB, "xeno_media_unpack_mv_frame"):
        raise RuntimeError("Native xeno_media XMVP symbols not compiled/loaded")
    if len(blob) < 17 or blob[:4] != b"XMVP":
        raise ValueError("Invalid XMVP header")
    w_blk, h_blk = struct.unpack_from("<II", blob, 4)
    n = w_blk * h_blk
    dx_a = (ctypes.c_int8 * n)()
    dy_a = (ctypes.c_int8 * n)()
    rf_a = (ctypes.c_uint8 * n)()
    w_o, h_o = ctypes.c_uint32(), ctypes.c_uint32()
    rc = int(MEDIA_LIB.xeno_media_unpack_mv_frame(blob, len(blob), dx_a, dy_a, rf_a, n, ctypes.byref(w_o), ctypes.byref(h_o)))
    if rc != 0:
        raise RuntimeError(f"xeno_media_unpack_mv_frame failed rc={rc}")
    return list(dx_a), list(dy_a), list(rf_a), int(w_o.value), int(h_o.value)


def h264_bipred_conv3x3(
    plane: bytes, width: int, height: int, w0: int, w1: int, shift_r: int, offset: int
) -> bytes:
    if MEDIA_LIB is None or not hasattr(MEDIA_LIB, "xeno_media_h264_bipred_conv3x3"):
        raise RuntimeError("Native xeno_media H.264 bipred symbol not compiled/loaded")
    if len(plane) != width * height:
        raise ValueError("plane size mismatch")
    out = ctypes.create_string_buffer(len(plane))
    rc = int(MEDIA_LIB.xeno_media_h264_bipred_conv3x3(plane, width, height, w0, w1, shift_r, offset, out))
    if rc != 0:
        raise RuntimeError(f"xeno_media_h264_bipred_conv3x3 failed rc={rc}")
    return out.raw


def h264_denoise_cnn4(plane: bytes, width: int, height: int) -> bytes:
    """4-layer integer denoising CNN built purely from H.264 §8.4.2.3.2 bipred conv3x3."""
    layers = [
        (40, 24, 6, 0),
        (36, 28, 6, 0),
        (32, 32, 6, 0),
        (44, 20, 6, 0),
    ]
    cur = plane
    for w0, w1, r, off in layers:
        cur = h264_bipred_conv3x3(cur, width, height, w0, w1, r, off)
    return cur

