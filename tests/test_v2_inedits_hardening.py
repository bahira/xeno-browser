"""Targeted regression tests for V2 Inedits hardening (IM015, IM045, IM046, IM064, IM065, IM072, IM092, IM093, IM094, IM095)."""

from __future__ import annotations

import base64
import concurrent.futures
import ctypes
import hashlib
import json
import math
import multiprocessing
import os
import stat
import struct
import sys
import time
import zlib

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_gsub_shield
import xeno_media
import xeno_pdf_shield
from xeno_password_vault import PasswordVault, build_autofill_login_js, _hmac_ctr_encrypt
from xeno_userscripts import UserScriptStore, match_url_pattern
from xvm_arena import XVMPageArena
from xvm_mmap_vault import XVMMmapVault


def _load_c_lib(stem: str) -> ctypes.CDLL | None:
    kdir = os.path.join(ROOT, "kernels")
    for fname in (f"{stem}.dll", f"lib{stem}.so", f"lib{stem}.dylib"):
        p = os.path.join(kdir, fname)
        if os.path.isfile(p):
            kwargs = {"winmode": 0x00001100} if sys.platform == "win32" else {}
            return ctypes.CDLL(p, **kwargs)
    return None


def _mp_vault_writer(vault_path: str, prefix: str, count: int) -> None:
    v = XVMMmapVault(vault_path)
    try:
        for i in range(count):
            raw = json.dumps({"k": f"{prefix}-{i}", "v": "X" * 64}).encode("utf-8")
            comp = zlib.compress(raw, level=1)
            digest = hashlib.sha256(raw).hexdigest()
            v.put_raw(f"https://{prefix}.local/{i}", comp, len(raw), digest)
    finally:
        v.close()


# ---- IM015 + IM064: Password Vault & Autofill ----

def test_im015_autofill_js_origin_honeypot_and_form_scoping():
    js = build_autofill_login_js("alice", "s3cr3t!", "https://bank.example:8443/login")
    assert "window.location.origin !== expected" in js
    assert '"https://bank.example:8443"' in js
    assert "opacity" in js
    assert "clipPath" in js
    assert "pointerEvents" in js
    assert "window.innerWidth" in js
    assert "ambiguous_forms" in js
    assert "pw.form.querySelectorAll" in js
    assert "pw.form || document" not in js
    with pytest.raises(ValueError):
        build_autofill_login_js("alice", "s3cr3t!", "javascript:alert(1)")


def test_im064_vault_aad_swap_corrupt_key_json_and_threads(tmp_path):
    v = PasswordVault(str(tmp_path))
    m_bank = v.save_credential("https://bank.example", "alice", "BankSecret!1")
    m_evil = v.save_credential("https://evil.example", "alice", "EvilPass!2")

    # 1. Cross-origin blob swap must fail authentication
    doc = json.loads(open(v.vault_path, "r", encoding="utf-8").read())
    bank_entry = next(e for e in doc["entries"] if e["id"] == m_bank["id"])
    evil_entry = next(e for e in doc["entries"] if e["id"] == m_evil["id"])
    evil_entry["blob"] = bank_entry["blob"]
    with open(v.vault_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    with pytest.raises(ValueError):
        v.get_password(m_evil["id"])

    # Even stripping aad_v cannot downgrade a v2 ciphertext
    evil_entry.pop("aad_v", None)
    with open(v.vault_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    with pytest.raises(ValueError):
        v.get_password(m_evil["id"])

    # 2. Legacy v1 entry (actually encrypted with empty AAD / static DPAPI entropy) still decrypts
    if not v._use_dpapi:
        key = open(v.key_path, "rb").read()
        legacy_blob = base64.b64encode(_hmac_ctr_encrypt(key, b"LegacyPass!9", aad=b"")).decode("ascii")
        legacy_scheme = "hmac-ctr"
    else:
        from xeno_password_vault import _DPAPI_ENTROPY, _dpapi_protect

        legacy_blob = base64.b64encode(_dpapi_protect(b"LegacyPass!9", entropy=_DPAPI_ENTROPY)).decode("ascii")
        legacy_scheme = "dpapi"
    doc_leg = {
        "version": 1,
        "entries": [{
            "id": "legacy1",
            "origin": "https://legacy.example",
            "username": "bob",
            "scheme": legacy_scheme,
            "blob": legacy_blob,
            "updated_ts": 1.0,
        }],
    }
    with open(v.vault_path, "w", encoding="utf-8") as fh:
        json.dump(doc_leg, fh)
    assert v.get_password("legacy1") == "LegacyPass!9"

    # 3. Corrupted vault JSON fails closed without wiping file
    corrupt_dir = tmp_path / "corrupt_json"
    corrupt_dir.mkdir()
    vc = PasswordVault(str(corrupt_dir))
    with open(vc.vault_path, "w", encoding="utf-8") as fh:
        fh.write("{not valid json")
    with pytest.raises(ValueError):
        vc.save_credential("https://a.example", "u", "p")
    assert open(vc.vault_path, "r", encoding="utf-8").read() == "{not valid json"
    assert any(p.name.endswith(".bak") for p in corrupt_dir.iterdir())

    # 4. Truncated vault.key raises without overwriting key (POSIX hmac-ctr backend)
    if not v._use_dpapi:
        bad_key_dir = tmp_path / "bad_key"
        bad_key_dir.mkdir()
        vk = PasswordVault(str(bad_key_dir))
        with open(vk.key_path, "wb") as fh:
            fh.write(b"short")
        os.chmod(vk.key_path, 0o600)
        with pytest.raises(ValueError):
            vk.save_credential("https://a.example", "u", "p")
        assert open(vk.key_path, "rb").read() == b"short"
        assert any(p.name.endswith(".bak") for p in bad_key_dir.iterdir())

    # 5. Open POSIX permissions on vault.key rejected
    if sys.platform != "win32":
        perm_dir = tmp_path / "open_perm"
        perm_dir.mkdir()
        vp = PasswordVault(str(perm_dir))
        with open(vp.key_path, "wb") as fh:
            fh.write(b"\x11" * 32)
        os.chmod(vp.key_path, 0o644)
        with pytest.raises(PermissionError):
            vp.save_credential("https://a.example", "u", "p")

    # 6. 8 concurrent threads preserve 100% of writes
    tdir = tmp_path / "threads"
    vt = PasswordVault(str(tdir))

    def _write_one(idx: int) -> str:
        rec = vt.save_credential(f"https://site{idx}.example", f"user{idx}", f"Pass!{idx}")
        return rec["id"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        ids = list(ex.map(_write_one, range(8)))
    assert len(ids) == 8
    listed = vt.list_credentials()
    assert len(listed) == 8
    for idx in range(8):
        assert vt.get_password(ids[idx]) == f"Pass!{idx}"
    if sys.platform != "win32":
        assert (stat.S_IMODE(os.stat(vt.key_path).st_mode) & 0o077) == 0


# ---- IM045: GSUB Shield ----

def test_im045_gsub_shield_normalization_priority_and_checksums():
    # Percent-encoded and zero-width bypasses blocked
    assert xeno_gsub_shield.check_url_phishing_shield("https://pay%70al-login.evil/")["blocked"] is True
    assert xeno_gsub_shield.check_url_phishing_shield("https://pay%2570al-login.evil/")["blocked"] is True
    assert xeno_gsub_shield.check_url_phishing_shield("https://paypal\u200b-login.evil/")["blocked"] is True
    # Cyrillic homoglyph 'а' (\u0430) folded to 'a'
    assert xeno_gsub_shield.check_url_phishing_shield("https://p\u0430ypal-login.evil/")["blocked"] is True

    # Prose URL with -and- must NOT false-positive as PHISH
    assert xeno_gsub_shield.check_url_phishing_shield(
        "https://github.com/docs/how-to-avoid-login-and-verify"
    ) == {"badge": "badge.SAFE", "blocked": False}

    # Overlapping TRACKER prefix must never mask PHISH
    rules = [("ab.example", "badge.TRACKER"), ("example/phish", "badge.PHISH")]
    otf, meta = xeno_gsub_shield.build_gsub_shield_otf(rules=rules, context_rules=[])
    shaper = xeno_gsub_shield.GSUBShieldShaper(otf, meta)
    assert shaper.classify("https://ab.example/phish") == "badge.PHISH"

    # Tampered SFNT checksum must be rejected
    bad_otf = bytearray(otf)
    bad_otf[-1] ^= 0x01
    with pytest.raises(ValueError):
        xeno_gsub_shield.GSUBShieldShaper(bytes(bad_otf), meta)


# ---- IM072: Userscripts ----

def test_im072_userscripts_host_boundary_port_and_persistence(tmp_path):
    assert match_url_pattern("https://github.com*", "https://github.com/bahira") is True
    assert match_url_pattern("https://github.com*", "https://github.com.evil.com/") is False
    assert match_url_pattern("https://github.com*", "https://github.com@evil.com/") is False
    assert match_url_pattern("*://localhost:8080/*", "http://localhost:8080/app") is True
    assert match_url_pattern("*://localhost:8080/*", "http://localhost:9090/app") is False
    assert match_url_pattern("*://localhost/*", "http://localhost:9090/app") is False
    assert match_url_pattern("*://localhost/*", "http://localhost/") is True

    store = UserScriptStore(str(tmp_path))
    rejected = store.replace_all([
        {"name": "Good", "match": "https://example.com/*", "code": "console.log(1);"},
        {"name": "Ctrl", "match": "https://example.com/\x00*", "code": "console.log(2);"},
        {"name": "BadHost", "match": "https://git*hub.com/*", "code": "console.log(3);"},
    ])
    assert len(rejected) == 2
    assert {r["reason"] for r in rejected} == {"invalid_match"}
    assert len(store.list_scripts()) == 1

    # >100 scripts reported as rejected instead of silently dropped
    many = [
        {"name": f"S{i}", "match": "https://example.com/*", "code": "1;"}
        for i in range(105)
    ]
    rej_many = store.replace_all(many)
    assert len(rej_many) == 5
    assert all(r["reason"] == "limit_exceeded" for r in rej_many)

    # Corrupted JSON is backed up and never overwritten on save_script
    corrupt_dir = tmp_path / "corrupt"
    corrupt_dir.mkdir()
    sc = UserScriptStore(str(corrupt_dir))
    with open(sc.path, "w", encoding="utf-8") as fh:
        fh.write("{corrupt")
    with pytest.raises(ValueError):
        sc.save_script("New", "https://example.com/*", "1;")
    assert open(sc.path, "r", encoding="utf-8").read() == "{corrupt"
    assert any(p.name.endswith(".bak") for p in corrupt_dir.iterdir())


# ---- IM092: PDF Shield ----

def test_im092_pdf_shield_uri_nested_dict_domain_and_budget():
    bad_uri = b"%PDF-1.4\n1 0 obj\n<< /S /URI /URI (javascript:alert(1)) >>\nendobj\n%%EOF"
    res = xeno_pdf_shield.audit_pdf_bytes(bad_uri)
    assert res.safe is False
    assert "/URI" in res.blocked_names

    bad_hex_uri = b"%PDF-1.4\n1 0 obj\n<< /S /URI /U#52I <6a6176617363726970743a616c657274283129> >>\nendobj\n%%EOF"
    assert xeno_pdf_shield.audit_pdf_bytes(bad_hex_uri).safe is False

    bad_data_uri = b"%PDF-1.4\n1 0 obj\n<< /S /URI /URI (data:text/html,<script>1</script>) >>\nendobj\n%%EOF"
    assert xeno_pdf_shield.audit_pdf_bytes(bad_data_uri).safe is False

    # Nested << /Meta << /A 1 >> ... >> extracts Type 4 stream cleanly
    nested = (
        b"%PDF-1.4\n1 0 obj\n"
        b"<< /Meta << /A 1 >> /FunctionType 4 /Domain [0 1 0 1] >>\n"
        b"stream\n{ 0.5 }\nendstream\nendobj\n%%EOF"
    )
    audit_nested = xeno_pdf_shield.audit_pdf_bytes(nested)
    assert audit_nested.safe is True
    assert len(audit_nested.type4_streams) == 1

    # Inverted /Domain rejected
    bad_dom = (
        b"%PDF-1.4\n1 0 obj\n"
        b"<< /FunctionType 4 /Domain [1 0 0 1] >>\n"
        b"stream\n{ 0.5 }\nendstream\nendobj\n%%EOF"
    )
    with pytest.raises(ValueError):
        xeno_pdf_shield.audit_pdf_bytes(bad_dom)

    # 4096 ops x 256x256 rejected fast for CPU budget exceeded
    big_ps = ("{ " + " ".join(["0"] * 4095) + " }").encode("ascii")
    heavy_pdf = (
        b"%PDF-1.4\n1 0 obj\n<< /FunctionType 4 /Domain [0 1 0 1] >>\nstream\n"
        + big_ps
        + b"\nendstream\nendobj\n%%EOF"
    )
    arena = XVMPageArena(budget_bytes=64 * 1024)
    t0 = time.monotonic()
    with pytest.raises(ValueError, match="budget"):
        xeno_pdf_shield.render_type4_ppm_and_cache(heavy_pdf, arena, "pdf://heavy", width=256, height=256)
    assert (time.monotonic() - t0) < 0.1


# ---- IM093: XVM mmap vault ----

def test_im093_xvm_mmap_vault_recovery_sha_check_empty_and_mp(tmp_path):
    vp = str(tmp_path / "vault.mmap")
    v = XVMMmapVault(vp)

    # Invalid sha256 mismatch rejected
    raw0 = b'{"ok":0}'
    comp0 = zlib.compress(raw0)
    with pytest.raises(ValueError):
        v.put_raw("https://bad.local", comp0, len(raw0), "00" * 32)
    with pytest.raises(ValueError):
        v.put_raw("https://neg.local", comp0, -1, hashlib.sha256(raw0).hexdigest())

    # Write record 0, inject garbage crash bytes, write record 1 -> resync recovers record 1
    v.put_raw("https://good.local/0", comp0, len(raw0), hashlib.sha256(raw0).hexdigest())
    v.close()
    with open(vp, "ab") as fh:
        fh.write(b"XVM2\xde\xad\xbe\xef" + b"partial-crash-junk" * 3)
    raw1 = b'{"ok":1}'
    comp1 = zlib.compress(raw1)
    v2 = XVMMmapVault(vp)
    v2.put_raw("https://good.local/1", comp1, len(raw1), hashlib.sha256(raw1).hexdigest())
    v2.close()

    v3 = XVMMmapVault(vp)
    assert v3.get("https://good.local/0")[0] == raw0
    assert v3.get("https://good.local/1")[0] == raw1
    assert v3.stats()["vault_skipped_corrupt"] >= 1
    assert v3.stats()["vault_recovered_records"] >= 1

    # Truncating file to 0 bytes does not crash get() (close mmap first on Windows)
    v3.close()
    with open(vp, "wb"):
        pass
    v4 = XVMMmapVault(vp)
    assert v4.get("https://good.local/missing") is None
    v4.close()

    # Two concurrent writer processes preserve 100% of records
    mvp = str(tmp_path / "mp.mmap")
    p1 = multiprocessing.Process(target=_mp_vault_writer, args=(mvp, "p1", 20))
    p2 = multiprocessing.Process(target=_mp_vault_writer, args=(mvp, "p2", 20))
    p1.start()
    p2.start()
    p1.join(timeout=15)
    p2.join(timeout=15)
    assert p1.exitcode == 0 and p2.exitcode == 0

    vm = XVMMmapVault(mvp)
    try:
        for pref in ("p1", "p2"):
            for i in range(20):
                hit = vm.get(f"https://{pref}.local/{i}")
                assert hit is not None, (pref, i)
    finally:
        vm.close()


# ---- IM046, IM065, IM094, IM095: C99 Kernel Tests ----

def test_im046_paint_inf_porter_duff_and_layout_script():
    paint = _load_c_lib("xl_paint")
    layout = _load_c_lib("xl_layout")
    if paint is None or layout is None:
        pytest.skip("Native xl_paint/xl_layout not built")

    paint.xl_paint_boxes.argtypes = [
        ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
    ]
    paint.xl_paint_boxes.restype = ctypes.c_int

    fb = bytearray(16 * 16 * 4)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)
    xs = (ctypes.c_float * 1)(-1e30)
    ys = (ctypes.c_float * 1)(0.0)
    ws = (ctypes.c_float * 1)(float("inf"))
    hs = (ctypes.c_float * 1)(16.0)
    cs = (ctypes.c_uint32 * 1)(0xFF112233)
    assert paint.xl_paint_boxes(fbuf, 16, 16, xs, ys, ws, hs, cs, 1) == 0

    # Alpha 128 onto transparent (0,0,0,0) yields dst_a == 128
    xs[0] = 0.0
    ws[0] = 4.0
    hs[0] = 4.0
    cs[0] = 0x80FF0000
    assert paint.xl_paint_boxes(fbuf, 16, 16, xs, ys, ws, hs, cs, 1) == 1
    assert tuple(fb[:4]) == (128, 0, 0, 128)

    # Symmetric rounding: x=0.6, w=0.4 -> x0=1, x1=1 (empty)
    fb2 = bytearray(16 * 16 * 4)
    fbuf2 = (ctypes.c_char * len(fb2)).from_buffer(fb2)
    xs[0] = 0.6
    ws[0] = 0.4
    assert paint.xl_paint_boxes(fbuf2, 16, 16, xs, ys, ws, hs, cs, 1) == 0

    # <script> containing "</div>" must NOT close outer <div>
    layout.xl_layout_doc_boxes.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    layout.xl_layout_doc_boxes.restype = ctypes.c_size_t
    html = b'<div style="height:100px"><script>var s="</div>";</script><p style="height:50px"></p></div>'
    cap = 16
    bx = (ctypes.c_float * cap)()
    by = (ctypes.c_float * cap)()
    bw = (ctypes.c_float * cap)()
    bh = (ctypes.c_float * cap)()
    bc = (ctypes.c_uint32 * cap)()
    bv = (ctypes.c_uint8 * cap)()
    n = layout.xl_layout_doc_boxes(html, len(html), None, 0, 800.0, math.nan, 600.0, bx, by, bw, bh, bc, bv, cap)
    assert n == 2
    assert by[1] < 100.0
    assert math.isfinite(by[0]) and math.isfinite(by[1])


def test_im065_css_fail_closed_quotes_and_single_parse_perf():
    css_lib = _load_c_lib("xl_css")
    layout_lib = _load_c_lib("xl_layout")
    if css_lib is None or layout_lib is None:
        pytest.skip("Native xl_css/xl_layout not built")

    css_lib.xl_css_match_style.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
    ]
    css_lib.xl_css_match_style.restype = ctypes.c_size_t
    css_lib.xl_css_rule_count.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    css_lib.xl_css_rule_count.restype = ctypes.c_size_t

    out = ctypes.create_string_buffer(4096)

    c1 = b"div:not(.keep) { display: none; }"
    assert css_lib.xl_css_match_style(c1, len(c1), b"div", 3, None, 0, b"keep", 4, out, len(out)) == 0
    assert css_lib.xl_css_match_style(c1, len(c1), b"div", 3, None, 0, b"other", 5, out, len(out)) > 0

    c2 = b'input[type="hidden"] { color: red; }'
    assert css_lib.xl_css_match_style(c2, len(c2), b"input", 5, None, 0, None, 0, out, len(out)) == 0

    c3 = b".modal > p { width: 10px; }"
    assert css_lib.xl_css_match_style(c3, len(c3), b"p", 1, None, 0, None, 0, out, len(out)) == 0

    c4 = b'a[title="x{y},z"] { color: blue; } div { color: green; }'
    assert css_lib.xl_css_rule_count(c4, len(c4)) == 2

    # Performance sanity: 1000 elements x ~64 KiB CSS finishes well under 1.0s
    big_css = b"".join(f".cls{i} {{ color: #123456; padding: 4px; }}\n".encode() for i in range(1800))
    assert len(big_css) > 60_000
    html = b"<body>" + b"<div class='cls10'>x</div>" * 1000 + b"</body>"
    layout_lib.xl_layout_doc_boxes.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    layout_lib.xl_layout_doc_boxes.restype = ctypes.c_size_t
    cap = 1024
    bx = (ctypes.c_float * cap)()
    by = (ctypes.c_float * cap)()
    bw = (ctypes.c_float * cap)()
    bh = (ctypes.c_float * cap)()
    bc = (ctypes.c_uint32 * cap)()
    bv = (ctypes.c_uint8 * cap)()
    t0 = time.monotonic()
    n = layout_lib.xl_layout_doc_boxes(html, len(html), big_css, len(big_css), 800.0, 0.0, 600.0, bx, by, bw, bh, bc, bv, cap)
    dt = time.monotonic() - t0
    assert n == 1001
    assert dt < 1.0, f"CSS single-parse layout took {dt:.3f}s"


def test_im094_dom_foster_perf_stray_close_and_input_cap():
    dom = _load_c_lib("xl_dom")
    if dom is None:
        pytest.skip("Native xl_dom not built")
    dom.xl_dom_node_count.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    dom.xl_dom_node_count.restype = ctypes.c_size_t

    # 50k stray closing tags handled rapidly without tag buffer growth
    closes = b"</div>" * 50_000
    assert dom.xl_dom_node_count(closes, len(closes)) == 0

    # 20k foster-parented elements complete linearly (< 0.2s)
    foster = b"<table>" + b"<div></div>" * 20_000 + b"</table>"
    t0 = time.monotonic()
    cnt = dom.xl_dom_node_count(foster, len(foster))
    dt = time.monotonic() - t0
    assert cnt == 20_001
    assert dt < 0.2, f"Foster parenting took {dt:.3f}s"

    # Input > XD_MAX_INPUT (8 MiB) rejected cleanly
    assert dom.xl_dom_node_count(b"a", 8 * 1024 * 1024 + 1) == 0


def test_im095_media_codec_mode_ff_xmg2_no_expand_trailing_and_forged():
    if not xeno_media.is_native_available():
        pytest.skip("Native xeno_media not built")
    lib = xeno_media.MEDIA_LIB
    assert lib is not None

    # 1024 zeros packed into dst_cap=64 succeeds with ret == 14 (12B hdr + 2B mode 0xFF)
    zeros = b"\x00" * 1024
    dst = ctypes.create_string_buffer(64)
    ret = int(lib.xeno_media_pack_bytes(zeros, len(zeros), dst, 64))
    assert ret == 14

    # Trailing bytes rejected on XIMG, XBIN, XAUD, XMVP
    img = bytes([0xAA, 0xBB, 0xCC, 0xDD]) * 32
    packed_img = xeno_media.pack_image(img, 8, 4, 4)
    assert len(packed_img) <= 21 + len(img)
    out_img = ctypes.create_string_buffer(len(img))
    wo, ho, bo = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
    assert int(lib.xeno_media_unpack_image(packed_img + b"\x00\x01", len(packed_img) + 2, out_img, len(img), ctypes.byref(wo), ctypes.byref(ho), ctypes.byref(bo))) != 0

    # Sparse pattern triggering XMG2 candidate never exceeds 21 + n
    sparse = bytearray(b"\x00" * 256)
    for i in range(0, 256, 2):
        sparse[i] = (i * 37 + 13) & 0xFF
    packed_sp = xeno_media.pack_image(bytes(sparse), 256, 1, 1)
    assert len(packed_sp) <= 21 + len(sparse)

    # Trailing bytes on XBIN
    pb = xeno_media.pack_bytes(b"hello world")
    out_b = ctypes.create_string_buffer(32)
    assert int(lib.xeno_media_unpack_bytes(pb + b"\xFF", len(pb) + 1, out_b, 32)) != 0

    # Trailing bytes on XMVP
    pmv = xeno_media.pack_mv_frame([1] * 4, [2] * 4, [0] * 4, 2, 2)
    dx_a = (ctypes.c_int8 * 4)()
    dy_a = (ctypes.c_int8 * 4)()
    rf_a = (ctypes.c_uint8 * 4)()
    wb, hb = ctypes.c_uint32(), ctypes.c_uint32()
    assert int(lib.xeno_media_unpack_mv_frame(pmv + b"\x00", len(pmv) + 1, dx_a, dy_a, rf_a, 4, ctypes.byref(wb), ctypes.byref(hb))) != 0

    # Forged 30B XMG2 & 22B XAUD rejected without large allocations
    forged_xmg2 = b"XMG2" + struct.pack("<IIIIII", 8192, 4096, 4, 0, 128 * 1024 * 1024, 128 * 1024 * 1024) + b"\x00\x00"
    big_out = ctypes.create_string_buffer(1)
    assert int(lib.xeno_media_unpack_image(forged_xmg2, len(forged_xmg2), big_out, 1, ctypes.byref(wo), ctypes.byref(ho), ctypes.byref(bo))) != 0

    forged_xaud = b"XAUD" + struct.pack("<IIII", 64_000_000, 48000, 2, 0) + b"\x00\x00"
    sr_o, ch_o = ctypes.c_uint32(), ctypes.c_uint32()
    assert int(lib.xeno_media_unpack_audio_pcm16(forged_xaud, len(forged_xaud), big_out, 1, ctypes.byref(sr_o), ctypes.byref(ch_o))) != 0

    # XAUD rejects sample_rate == 0 and n_samples % channels != 0
    pcm = b"\x01\x00\x02\x00\x03\x00"
    dst_a = ctypes.create_string_buffer(128)
    assert int(lib.xeno_media_pack_audio_pcm16(pcm, 3, 0, 1, dst_a, 128)) == 0
    assert int(lib.xeno_media_pack_audio_pcm16(pcm, 3, 48000, 2, dst_a, 128)) == 0
