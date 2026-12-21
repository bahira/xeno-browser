"""Synergy tests for M6 (XENO-PDF-SHIELD), M7 (XENO-GSUB-SHIELD + html_shield.xl),
and M8 (XMVP zero-residual MV frames + H.264 §8.4.2.3.2 integer bipred CNN).
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
import tempfile
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import xeno_gsub_shield
import xeno_media
import xeno_pdf_shield
from xvm_arena import XVMPageArena


def _make_pdf(ps_body: bytes, extra_dict: bytes = b"") -> bytes:
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R " + extra_dict + b">>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 64 64] /Resources << /Shading << /S 4 0 R >> >> /Contents 6 0 R >>",
        b"<< /ShadingType 1 /ColorSpace /DeviceRGB /Domain [0 1 0 1] /Function 5 0 R >>",
        b"<< /FunctionType 4 /Domain [0 1 0 1] /Range [0 1 0 1 0 1] /Length "
        + str(len(ps_body)).encode()
        + b" >>\nstream\n"
        + ps_body
        + b"\nendstream",
        b"<< /Length 5 >>\nstream\n/S sh\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for i, b in enumerate(objs, 1):
        offs.append(len(out))
        out.extend(f"{i} 0 obj\n".encode() + b + b"\nendobj\n")
    xp = len(out)
    out.extend(f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode())
    for o in offs[1:]:
        out.extend(f"{o:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xp}\n%%EOF\n".encode())
    return bytes(out)


def test_m6_xeno_pdf_shield_blocks_js_and_renders_type4_to_xvm():
    # Forbidden /JS, hex-escaped /J#53, /OpenAction, /Launch, /EmbeddedFiles
    bad_js = _make_pdf(b"{ 1 0 0 }", b"/OpenAction << /S /JS /JS (alert(1)) >> ")
    res = xeno_pdf_shield.audit_pdf_bytes(bad_js)
    assert res.safe is False
    assert "/OpenAction" in res.blocked_names and "/JS" in res.blocked_names

    bad_hex = _make_pdf(b"{ 1 0 0 }", b"/J#53 (x) ")
    assert xeno_pdf_shield.audit_pdf_bytes(bad_hex).safe is False

    # Valid shader: (x, y) -> (x, y, 1-x)
    good = _make_pdf(b"{ exch dup 1 exch sub 3 -1 roll exch }")
    # Simpler clean Type 4 (x, y -> x, y, 0.5)
    good = _make_pdf(b"{ 0.5 }")
    arena = XVMPageArena(budget_bytes=256 * 1024)
    rendered = xeno_pdf_shield.render_type4_ppm_and_cache(good, arena, "pdf://grad", width=16, height=16)
    assert rendered["audit"].safe is True
    assert rendered["audit"].image_count == 0
    assert rendered["ppm_bytes"].startswith(b"P6\n16 16\n255\n")
    cached = arena.get("pdf://grad")
    assert cached is not None and cached["ppm_sha256"]

    # Reject disallowed PostScript operator & stack > 100
    with pytest.raises(ValueError):
        xeno_pdf_shield.eval_type4_sandboxed("{ exec }", 0.5, 0.5)
    with pytest.raises(ValueError):
        xeno_pdf_shield.eval_type4_sandboxed("{ " + " ".join(["1"] * 105) + " }", 0.5, 0.5)


def test_m7_xeno_gsub_shield_otf_roundtrip_and_parity():
    otf, meta = xeno_gsub_shield.build_gsub_shield_otf()
    assert otf[:4] == b"\x00\x01\x00\x00"
    assert b"GSUB" in otf and len(otf) > 200
    shaper = xeno_gsub_shield.GSUBShieldShaper(otf, meta)

    cases = [
        ("https://github.com/bahira/xeno-browser", "badge.SAFE"),
        ("https://ads.doubleclick.net/track", "badge.TRACKER"),
        ("https://www.google-analytics.com/collect", "badge.TRACKER"),
        ("https://paypal-login.evil/signin", "badge.PHISH"),
        ("https://doubleclick.net/x?next=secure-verify.xyz", "badge.PHISH"),
        ("https://example.org/hello", "badge.SAFE"),
    ]
    for url, want in cases:
        assert shaper.classify(url) == want, (url, want)

    # Verify kernels/html_shield.xl compiles with xeno-lang/xlc.py if present in workspace
    xlc_path = os.path.join(os.path.dirname(ROOT), "xeno-lang", "xlc.py")
    xl_src = os.path.join(ROOT, "kernels", "html_shield.xl")
    if os.path.isfile(xlc_path):
        with tempfile.TemporaryDirectory() as td:
            out_c = os.path.join(td, "html_shield_out.c")
            proc = subprocess.run(
                [sys.executable, xlc_path, xl_src, "-o", out_c],
                capture_output=True, text=True, check=False,
            )
            assert proc.returncode == 0, proc.stderr + proc.stdout
            assert os.path.isfile(out_c) and os.path.getsize(out_c) > 100


@pytest.mark.skipif(not xeno_media.is_native_available(), reason="native xeno_media .so not built")
def test_m8_xmvp_and_h264_bipred_cnn_exact():
    # 1. XMVP uniform 720p (160x90 = 14,400 8x8 blocks) -> 20 bytes (< 64 B, < 10 kbps @ 30fps!)
    w_b, h_b = 160, 90
    n = w_b * h_b
    dx = [2] * n
    dy = [-1] * n
    rf = [0] * n
    blob = xeno_media.pack_mv_frame(dx, dy, rf, w_b, h_b)
    assert len(blob) == 20 and len(blob) < 64
    assert (len(blob) * 8 * 30) / 1000.0 < 10.0
    dx2, dy2, rf2, wo, ho = xeno_media.unpack_mv_frame(blob)
    assert (wo, ho) == (w_b, h_b) and dx2 == dx and dy2 == dy and rf2 == rf

    # RLE mode roundtrip
    dx_r = [0] * (n // 2) + [3] * (n - n // 2)
    dy_r = [1] * (n // 2) + [-2] * (n - n // 2)
    rf_r = [0] * n
    blob_r = xeno_media.pack_mv_frame(dx_r, dy_r, rf_r, w_b, h_b)
    assert len(blob_r) < 300
    assert xeno_media.unpack_mv_frame(blob_r)[:3] == (dx_r, dy_r, rf_r)

    # Raw mode roundtrip + CRC tamper rejection
    rng = random.Random(123)
    dx_x = [rng.randint(-128, 127) for _ in range(128)]
    dy_x = [rng.randint(-128, 127) for _ in range(128)]
    rf_x = [rng.randint(0, 3) for _ in range(128)]
    blob_x = xeno_media.pack_mv_frame(dx_x, dy_x, rf_x, 16, 8)
    assert xeno_media.unpack_mv_frame(blob_x)[:3] == (dx_x, dy_x, rf_x)
    tampered = bytearray(blob_x)
    tampered[-1] ^= 1
    with pytest.raises(RuntimeError):
        xeno_media.unpack_mv_frame(bytes(tampered))

    # 2. H.264 §8.4.2.3.2 bipred conv3x3 exact parity (0 diff vs Python) + 4-layer denoiser
    W, H = 64, 48
    img = bytes(rng.randint(0, 255) for _ in range(W * H))
    for w0, w1, r, off in ((40, 24, 6, 0), (-12, 76, 6, 3), (32, 32, 6, -5)):
        got = xeno_media.h264_bipred_conv3x3(img, W, H, w0, w1, r, off)
        exp = bytearray(W * H)
        rnd = (1 << (r - 1)) if r > 0 else 0
        for y in range(H):
            ym = y - 1 if y > 0 else 0
            yp = y + 1 if y + 1 < H else H - 1
            for x in range(W):
                xm = x - 1 if x > 0 else 0
                xp = x + 1 if x + 1 < W else W - 1
                p0 = img[y * W + x]
                s8 = (
                    img[ym * W + xm] + img[ym * W + x] + img[ym * W + xp]
                    + img[y * W + xm] + img[y * W + xp]
                    + img[yp * W + xm] + img[yp * W + x] + img[yp * W + xp]
                )
                p1 = (s8 + 4) >> 3
                val = ((w0 * p0 + w1 * p1 + rnd) >> r) + off
                exp[y * W + x] = 0 if val < 0 else (255 if val > 255 else val)
        assert got == bytes(exp)

    denoised = xeno_media.h264_denoise_cnn4(img, W, H)
    assert len(denoised) == W * H
    # Variance strictly reduced after 4-layer denoising
    def _var(buf: bytes) -> float:
        mean = sum(buf) / len(buf)
        return sum((b - mean) ** 2 for b in buf) / len(buf)
    assert _var(denoised) < _var(img)


def test_m7_gsub_lookup_type6_chaining_context_and_adblock_helper():
    import xeno_adblock

    otf, meta = xeno_gsub_shield.build_gsub_shield_otf()
    shaper = xeno_gsub_shield.GSUBShieldShaper(otf, meta)
    # Verify LookupType 6 Format 3 chaining rules were parsed from binary GSUB
    assert len(shaper.chain_rules) >= 1
    assert len(shaper.single_subst) >= 1

    # Contextual chaining: login + verify/confirm -> badge.PHISH; benign login alone -> badge.SAFE
    assert shaper.classify("https://example.org/login?next=verify") == "badge.PHISH"
    assert shaper.classify("https://example.org/login/confirm") == "badge.PHISH"
    assert shaper.classify("https://example.org/login") == "badge.SAFE"
    assert shaper.classify("https://example.org/account?state=suspended") == "badge.PHISH"

    # Opt-in adblock helper
    assert xeno_adblock.classify_url_gsub("https://doubleclick.net/ad") == "badge.TRACKER"
    assert xeno_adblock.classify_url_gsub("https://example.org/login/verify") == "badge.PHISH"
    assert xeno_adblock.classify_url_gsub("https://github.com/bahira/xeno-browser") == "badge.SAFE"


def test_m6_live_browser_pdf_shield_integration():
    import xeno_browser

    arena = XVMPageArena(budget_bytes=256 * 1024)
    # Dangerous /JS PDF gets warning block and increments blocked_count
    bad_pdf = _make_pdf(b"{ 1 0 0 }", b"/OpenAction << /S /JS /JS (alert(1)) >> ")
    doc_bad = {"url": "https://evil.example/a.pdf", "blocks": [], "blocked_count": 0}
    xeno_browser._apply_pdf_shield_to_doc(doc_bad, bad_pdf, doc_bad["url"], arena=arena)
    assert doc_bad["pdf_audit"]["safe"] is False
    assert "/JS" in doc_bad["pdf_audit"]["blocked_tokens"]
    assert doc_bad["blocked_count"] >= 2
    assert "XENO-PDF-SHIELD" in doc_bad["blocks"][0]["text"]

    # Clean Type 4 shader PDF passes audit and renders into XVMPageArena
    good_pdf = _make_pdf(b"{ 0.5 }")
    doc_good = {"url": "https://good.example/g.pdf", "blocks": [], "blocked_count": 0}
    xeno_browser._apply_pdf_shield_to_doc(doc_good, good_pdf, doc_good["url"], arena=arena)
    assert doc_good["pdf_audit"]["safe"] is True
    assert doc_good["pdf_audit"]["has_type4"] is True
    assert doc_good["pdf_audit"]["pdf_type4_rendered"] is True
    assert arena.get("pdf-type4://https://good.example/g.pdf") is not None
