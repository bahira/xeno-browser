import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
import xeno_media


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_ximg_bit_exact_roundtrip_and_crc_tamper_detection():
    w, h, bpp = 128, 64, 4
    # Smooth gradient + UI stripes (realistic sprite/HUD pattern)
    px = bytearray(w * h * bpp)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 4
            px[i] = (x * 2) & 0xFF
            px[i + 1] = (y * 3) & 0xFF
            px[i + 2] = 40
            px[i + 3] = 255
    raw = bytes(px)
    packed = xeno_media.pack_image(raw, w, h, bpp)
    assert packed[:4] in (b"XIMG", b"XMG2")
    assert len(packed) < len(raw) * 0.45  # strong lossless compression

    unpacked, uw, uh, ubpp = xeno_media.unpack_image(packed)
    assert (uw, uh, ubpp) == (w, h, bpp)
    assert unpacked == raw  # 100% bit-exact memcmp == 0!

    # Flip 1 bit in CRC32 -> must fail integrity check!
    tampered = bytearray(packed)
    tampered[16] ^= 0x01
    with pytest.raises(RuntimeError):
        xeno_media.unpack_image(bytes(tampered))


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_xaud_bit_exact_roundtrip_on_real_tenor_choir_jingle():
    wav_path = os.path.join(ROOT, "assets", "xeno_jingle.wav")
    assert os.path.isfile(wav_path)
    with open(wav_path, "rb") as fh:
        orig_wav = fh.read()

    xaud = xeno_media.pack_wav_bytes(orig_wav)
    assert xaud[:4] == b"XAUD"
    assert len(xaud) < len(orig_wav) * 0.70  # lossless audio compression

    restored_wav = xeno_media.unpack_xaud_to_wav_bytes(xaud)
    # PCM payload inside restored WAV must be bit-for-bit identical to original WAV PCM
    assert restored_wav[44:] == orig_wav[44:]


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"A",
        b"\x00" * 4096,
        bytes(range(256)) * 8,
        "XENO-Browser : codec générique UTF-8 — accents é à ü ✓".encode("utf-8") * 50,
        b'{"id": "mod", "enabled": true, "tags": ["xvm", "tans", "c99"]}\n' * 100,
    ],
    ids=["empty", "one-byte", "sole-symbol", "all-byte-values", "utf8-text", "json"],
)
def test_xbin_generic_byte_stream_roundtrip(raw):
    blob = xeno_media.pack_bytes(raw)
    assert blob[:4] == b"XBIN"
    assert xeno_media.unpack_bytes(blob) == raw  # bit-exact for ANY format


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="Native xeno_media library not built")
def test_xbin_real_html_page_roundtrip_and_crc_tamper_detection():
    with open(os.path.join(ROOT, "index.html"), "rb") as fh:
        raw = fh.read()
    blob = xeno_media.pack_bytes(raw)
    assert xeno_media.unpack_bytes(blob) == raw

    tampered = bytearray(blob)
    tampered[8] ^= 0x01  # flip a stored CRC32 bit -> must fail integrity check
    with pytest.raises(RuntimeError):
        xeno_media.unpack_bytes(bytes(tampered))

    with pytest.raises(ValueError):
        xeno_media.unpack_bytes(b"NOPE" + blob[4:])
