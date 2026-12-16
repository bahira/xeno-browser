#!/usr/bin/env python3
"""
XENO-MEDIA v1 Benchmark: 5-Lane GPR-Only tANS-11 (C99) vs PNG & zlib.
Measures real lossless compression ratio, encode MB/s, decode MB/s, and bit-exact parity.
"""

from __future__ import annotations

import io
import json
import os
import statistics
import sys
import time
import wave
import zlib

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_media


def bench_image(label: str, path: str, mode: str = "RGBA", iters: int = 25) -> dict:
    im = Image.open(path).convert(mode)
    w, h = im.size
    bpp = 4 if mode == "RGBA" else 3
    raw = im.tobytes()
    raw_mb = len(raw) / (1024 * 1024)

    # XIMG encode/decode
    t_enc, t_dec = [], []
    packed = b""
    for _ in range(iters):
        t0 = time.perf_counter()
        packed = xeno_media.pack_image(raw, w, h, bpp)
        t_enc.append(time.perf_counter() - t0)
    for _ in range(iters):
        t0 = time.perf_counter()
        restored, uw, uh, ub = xeno_media.unpack_image(packed)
        t_dec.append(time.perf_counter() - t0)
    assert restored == raw and (uw, uh, ub) == (w, h, bpp)

    # PNG encode/decode (Pillow)
    png_enc, png_dec = [], []
    png_bytes = b""
    for _ in range(min(iters, 12)):
        buf = io.BytesIO()
        t0 = time.perf_counter()
        im.save(buf, format="PNG")
        png_enc.append(time.perf_counter() - t0)
        png_bytes = buf.getvalue()
    for _ in range(iters):
        t0 = time.perf_counter()
        im2 = Image.open(io.BytesIO(png_bytes))
        _ = im2.tobytes()
        png_dec.append(time.perf_counter() - t0)

    # zlib level 6 baseline on raw bytes
    z_dec = []
    z_bytes = zlib.compress(raw, level=6)
    for _ in range(iters):
        t0 = time.perf_counter()
        _ = zlib.decompress(z_bytes)
        z_dec.append(time.perf_counter() - t0)

    x_dec_ms = statistics.median(t_dec) * 1e3
    p_dec_ms = statistics.median(png_dec) * 1e3
    z_dec_ms = statistics.median(z_dec) * 1e3
    return {
        "label": label,
        "dims": f"{w}x{h} {mode}",
        "raw_kb": round(len(raw) / 1024, 1),
        "ximg_kb": round(len(packed) / 1024, 1),
        "ximg_ratio_x": round(len(raw) / len(packed), 2),
        "png_kb": round(len(png_bytes) / 1024, 1),
        "zlib_kb": round(len(z_bytes) / 1024, 1),
        "ximg_enc_ms": round(statistics.median(t_enc) * 1e3, 2),
        "ximg_enc_mbs": round(raw_mb / statistics.median(t_enc), 1),
        "ximg_dec_ms": round(x_dec_ms, 2),
        "ximg_dec_mbs": round(raw_mb / statistics.median(t_dec), 1),
        "png_dec_ms": round(p_dec_ms, 2),
        "png_dec_mbs": round(raw_mb / statistics.median(png_dec), 1),
        "zlib_dec_ms": round(z_dec_ms, 2),
        "decode_speedup_vs_png_x": round(p_dec_ms / max(x_dec_ms, 0.001), 2),
        "decode_speedup_vs_zlib_x": round(z_dec_ms / max(x_dec_ms, 0.001), 2),
        "bit_exact": True,
    }


def bench_audio(label: str, wav_path: str, iters: int = 40) -> dict:
    with wave.open(wav_path, "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        pcm = wf.readframes(wf.getnframes())
    dur_s = (len(pcm) // 2) / (sr * ch)
    raw_mb = len(pcm) / (1024 * 1024)

    t_enc, t_dec = [], []
    packed = b""
    for _ in range(iters):
        t0 = time.perf_counter()
        packed = xeno_media.pack_audio_pcm16(pcm, sr, ch)
        t_enc.append(time.perf_counter() - t0)
    for _ in range(iters):
        t0 = time.perf_counter()
        restored, usr, uch = xeno_media.unpack_audio_pcm16(packed)
        t_dec.append(time.perf_counter() - t0)
    assert restored == pcm and (usr, uch) == (sr, ch)

    z_bytes = zlib.compress(pcm, level=6)
    z_dec = []
    for _ in range(iters):
        t0 = time.perf_counter()
        _ = zlib.decompress(z_bytes)
        z_dec.append(time.perf_counter() - t0)

    x_dec_ms = statistics.median(t_dec) * 1e3
    z_dec_ms = statistics.median(z_dec) * 1e3
    return {
        "label": label,
        "format": f"{sr}Hz {ch}ch PCM16 ({dur_s:.2f}s)",
        "raw_kb": round(len(pcm) / 1024, 1),
        "xaud_kb": round(len(packed) / 1024, 1),
        "xaud_ratio_x": round(len(pcm) / len(packed), 2),
        "zlib_kb": round(len(z_bytes) / 1024, 1),
        "xaud_enc_ms": round(statistics.median(t_enc) * 1e3, 2),
        "xaud_enc_mbs": round(raw_mb / statistics.median(t_enc), 1),
        "xaud_dec_ms": round(x_dec_ms, 2),
        "xaud_dec_mbs": round(raw_mb / statistics.median(t_dec), 1),
        "realtime_factor_x": round(dur_s / statistics.median(t_dec), 0),
        "zlib_dec_ms": round(z_dec_ms, 2),
        "decode_speedup_vs_zlib_x": round(z_dec_ms / max(x_dec_ms, 0.001), 2),
        "bit_exact": True,
    }


def main() -> int:
    # Also save native compressed .xaud jingle asset!
    wav_path = os.path.join(ROOT, "assets", "xeno_jingle.wav")
    xaud_path = os.path.join(ROOT, "assets", "xeno_jingle.xaud")
    with open(wav_path, "rb") as fh:
        xaud_blob = xeno_media.pack_wav_bytes(fh.read())
    with open(xaud_path, "wb") as fh:
        fh.write(xaud_blob)

    res = {
        "images": [
            bench_image("SSS Spritesheet (RGBA)", os.path.join(ROOT, "assets", "xeno_icons_sheet.png"), "RGBA"),
            bench_image("Session Diagnostics Board (RGB)", os.path.join(ROOT, "benchmarks", "session_diagnostics_board.png"), "RGB"),
        ],
        "audio": [
            bench_audio("5s Tenor Choir Jingle", wav_path),
        ],
    }
    out = os.path.join(ROOT, "benchmarks", "xeno_media_results_2026-12-16.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=2)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
