import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
import xl_html_shield
from xeno_browser import parse_html_document
from xvm_arena import XVMPageArena


@pytest.mark.skipif(not xl_html_shield.is_native_available(), reason="Native xl_html_shield not built")
def test_xl_html_shield_c99_strips_bloat_and_preserves_semantics():
    raw = (
        "<html><head><title>XENO Test</title><style>body{color:red;}</style>"
        "<script>const x = '<p>fake</p>'; console.log(x);</script></head>"
        "<body><!-- secret comment --><header><nav><a href='/login'>Sign in</a></nav></header>"
        "<svg><path d='M0 0'/></svg><main><h1>Real Title</h1><p>Clean paragraph.</p></main>"
        "<footer>Footer junk</footer></body></html>"
    )
    clean, blocked, backend = xl_html_shield.strip_html_bloat(raw)
    assert backend == "xl-shield-c99"
    assert blocked >= 6
    assert "console.log" not in clean
    assert "secret comment" not in clean
    assert "Sign in" not in clean
    assert "Footer junk" not in clean
    assert "<h1>Real Title</h1>" in clean
    assert "<p>Clean paragraph.</p>" in clean

    doc = parse_html_document(raw, "https://example.com")
    assert doc["title"] == "XENO Test"
    assert doc["shield_backend"] == "xl-shield-c99"
    assert any("Real Title" in b["text"] for b in doc["blocks"])
    assert not any("Footer junk" in b["text"] for b in doc["blocks"])


def test_xvm_mmap_vault_persists_across_cold_restart(tmp_path):
    vault_file = str(tmp_path / "xvm_vault.mmap")

    # Session 1: ingest 30 pages and close
    arena1 = XVMPageArena(budget_bytes=64 * 1024, vault_path=vault_file)
    expected = {}
    for i in range(30):
        u = f"https://vault.test/doc/{i}"
        obj = {"url": u, "title": f"Doc {i}", "body": f"XENO-MMAP-PAYLOAD-{i}-" * 60}
        expected[u] = obj
        arena1.put(u, obj)
    st1 = arena1.stats()
    assert st1["vault_pages"] == 30
    arena1.close()

    # Session 2 (cold restart): brand new arena mapped directly from disk!
    arena2 = XVMPageArena(budget_bytes=64 * 1024, vault_path=vault_file)
    try:
        st2_init = arena2.stats()
        assert st2_init["backing_pages"] == 0  # 0 payloads loaded into Python RAM at startup!
        assert st2_init["vault_pages"] == 30
        for u, obj in expected.items():
            restored = arena2.get(u)
            assert restored == obj  # 100% SHA-256 bit-exact!
        st2_after = arena2.stats()
        assert st2_after["mmap_hits"] == 30
        assert st2_after["mmap_sha256_verifies"] == 30
        assert st2_after["peak_resident_bytes"] <= 64 * 1024
    finally:
        arena2.close()


def test_xpv4_mmap_semantic_history_search(tmp_path):
    vault_file = str(tmp_path / "sem_vault.mmap")
    arena = XVMPageArena(budget_bytes=128 * 1024, vault_path=vault_file)
    try:
        arena.put(
            "https://en.wikipedia.org/wiki/Bfloat16",
            {"url": "https://en.wikipedia.org/wiki/Bfloat16", "title": "Bfloat16 Floating Point", "blocks": [{"text": "bfloat16 brain floating point machine learning weights compression"}]},
        )
        arena.put(
            "https://github.com/bahira/xeno",
            {"url": "https://github.com/bahira/xeno", "title": "XENO-2765 CUDA Vocab Horizon", "blocks": [{"text": "cuda sm_75 vocab horizon pruning kv holder tensor codec"}]},
        )
        arena.put(
            "https://news.ycombinator.com",
            {"url": "https://news.ycombinator.com", "title": "Hacker News", "blocks": [{"text": "startup technology programming discussion"}]},
        )

        hits = arena.search_history("cuda vocab horizon", top_k=3)
        assert len(hits) >= 1
        assert hits[0]["url"] == "https://github.com/bahira/xeno"

        hits2 = arena.search_history("bfloat16", top_k=3)
        assert len(hits2) >= 1
        assert hits2[0]["url"] == "https://en.wikipedia.org/wiki/Bfloat16"
    finally:
        arena.close()
