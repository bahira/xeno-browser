import os
import sys
import struct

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
