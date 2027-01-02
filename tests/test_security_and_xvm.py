"""Regression tests for HTML shield parsing, URL adblock bypasses, XVM cache/bounds, and mmap vault safety."""

from __future__ import annotations

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import xl_html_shield
from xvm_arena import XVMPageArena, xl_layout_and_cull
from xvm_mmap_vault import XVMMmapVault


@pytest.mark.skipif(not xl_html_shield.is_native_available(), reason="native shield .so not built")
def test_url_shield_blocks_userinfo_protocol_relative_and_allowlist_ad_paths():
    assert xl_html_shield.is_url_blocked_native("https://evil.example@doubleclick.net/foo") is True
    assert xl_html_shield.is_url_blocked_native("https://user:pass@doubleclick.net:443/ad") is True
    assert xl_html_shield.is_url_blocked_native("https://doubleclick.net@evil.example/foo") is False
    assert xl_html_shield.is_url_blocked_native("//doubleclick.net/ad") is True
    assert xl_html_shield.is_url_blocked_native("https://sub.githubassets.com/pagead/x") is True
    assert xl_html_shield.is_url_blocked_native("https://github.githubassets.com/assets/app.css") is False
    assert xl_html_shield.is_url_blocked_native("https://localhost/pagead/x") is False


@pytest.mark.skipif(not xl_html_shield.is_native_available(), reason="native shield .so not built")
def test_html_shield_fixes_mismatched_close_self_closing_script_and_nested_noscript():
    c1, _, _ = xl_html_shield.strip_html_bloat("<nav>hidden</script>still_hidden</nav><p>ok</p>")
    assert "hidden" not in c1 and "<p>ok</p>" in c1

    c2, _, _ = xl_html_shield.strip_html_bloat('<script src="evil.js"/>var x=1;</script><p>ok</p>')
    assert "var x=1" not in c2 and "<p>ok</p>" in c2

    c3, _, _ = xl_html_shield.strip_html_bloat(
        '<noscript><script>var s="</noscript>LEAKED";</script>tail</noscript><p>ok</p>'
    )
    assert "LEAKED" not in c3 and "tail" not in c3 and "<p>ok</p>" in c3


def test_xl_layout_and_cull_reflects_in_place_mutations():
    h = [10.0, 20.0, 30.0]
    m = [5.0, 5.0, 5.0]
    _, yb1, _, _, _ = xl_layout_and_cull(h, m, 0.0, 100.0)
    assert yb1 == [10.0, 35.0, 70.0]

    h[1] = 999.0
    m[0] = 500.0
    _, yb2, _, _, _ = xl_layout_and_cull(h, m, 0.0, 100.0)
    assert yb2 == [10.0, 1509.0, 1544.0]


def test_xvm_mmap_vault_handles_corrupt_zlib_and_size_cap():
    with tempfile.TemporaryDirectory() as td:
        vp = os.path.join(td, "vault.mmap")
        arena = XVMPageArena(vault_path=vp)
        arena.put("https://x.local/0", {"text": "A" * 5000})
        arena.put("https://x.local/1", {"text": "B" * 5000})
        arena.close()

        from xvm_mmap_vault import HEADER_STRUCT

        raw = bytearray(open(vp, "rb").read())
        raw[HEADER_STRUCT.size + len(b"https://x.local/0") + 5] ^= 0xFF
        with open(vp, "wb") as fh:
            fh.write(raw)

        v = XVMMmapVault(vp)
        assert v.get("https://x.local/0") is None
        assert v.get("https://x.local/1") is not None
        v.close()

        v_cap = XVMMmapVault(vp, max_decompressed_bytes=1024)
        assert v_cap.get("https://x.local/1") is None
        v_cap.close()


def test_xvm_arena_max_backing_bytes_and_vault_spill():
    rng = random.Random(7)
    cap = 512 * 1024
    with tempfile.TemporaryDirectory() as td:
        vp = os.path.join(td, "spill.mmap")
        arena = XVMPageArena(budget_bytes=256 * 1024, vault_path=vp, max_backing_bytes=cap)
        for i in range(40):
            payload = rng.randbytes(24000).hex()
            arena.put(f"https://cap.local/{i}", {"title": f"P{i}", "blocks": [{"text": payload}]})
        st = arena.stats()
        assert st["resident_bytes"] <= 256 * 1024
        assert st["backing_bytes"] <= cap
        assert st["backing_evictions"] > 0
        # Evicted old page is still transparently restored from mmap vault
        doc0 = arena.get("https://cap.local/0")
        assert doc0 is not None and doc0["title"] == "P0"
        arena.close()


def test_xvm_arena_oversized_page_does_not_wipe_resident_cache():
    arena = XVMPageArena(budget_bytes=64 * 1024)
    arena.put("https://small.local/1", {"text": "A" * 4000})
    assert len(arena._resident) == 1
    arena.put("https://big.local/1", {"text": "B" * (128 * 1024)})
    assert "https://small.local/1" in arena._resident
    assert "https://big.local/1" not in arena._resident
    assert arena.stats()["evictions"] == 0
