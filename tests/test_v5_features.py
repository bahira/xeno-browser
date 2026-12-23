import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
from prefs_store import PrefsStore
from xeno_browser import BROWSER_HTML
from xeno_updater import CURRENT_VERSION
from xeno_v5_utils import DownloadManager, decrypt_sync_bundle, encrypt_sync_bundle, extract_pdf_text


def test_download_manager_saves_with_sha256(tmp_path):
    dm = DownloadManager(str(tmp_path))
    item = dm.save_bytes("https://example.com/paper.pdf", b"%PDF-1.4 sample payload")
    assert item["status"] == "completed"
    assert os.path.isfile(item["path"])
    assert len(item["sha256"]) == 64
    assert item["sha256"] == item["sha256_full"]
    assert len(dm.list_items()) == 1


def test_e2e_sync_bundle_roundtrip_and_tamper_rejection():
    payload = {
        "bookmarks": [{"title": "XENO", "url": "https://github.com/bahira/xeno"}],
        "always_live": ["google.com", "threejs.org"],
        "pinned_offline": [{"title": "BF16", "url": "https://en.wikipedia.org/wiki/Bfloat16"}],
    }
    bundle = encrypt_sync_bundle(payload, "super-secret-2765")
    restored = decrypt_sync_bundle(bundle, "super-secret-2765")
    assert restored == payload

    with pytest.raises(ValueError):
        decrypt_sync_bundle(bundle, "wrong-password")

    # Flip 1 bit in decoded ciphertext -> HMAC-SHA256 must ALWAYS reject!
    import base64
    raw_b = bytearray(base64.b64decode(bundle))
    raw_b[-1] ^= 0x01
    bad = base64.b64encode(bytes(raw_b)).decode("ascii")
    with pytest.raises(ValueError):
        decrypt_sync_bundle(bad, "super-secret-2765")


def test_pdf_text_extractor_and_offline_pinning(tmp_path):
    fake_pdf = b"%PDF-1.4\n1 0 obj\n(XENO-2765 Bit-Exact BF16 Paper)\n(Lossless Compression Benchmarks)\nendobj\n%%EOF"
    doc = extract_pdf_text(fake_pdf, "https://arxiv.org/pdf/2501.00001.pdf")
    assert doc["title"] == "2501.00001.pdf"
    assert any("XENO-2765" in b["text"] for b in doc["blocks"])

    ps = PrefsStore(str(tmp_path / "prefs.json"))
    r = ps.toggle_pin_offline("https://arxiv.org/pdf/2501.00001.pdf", "XENO Paper")
    assert r["pinned"] is True
    assert len(ps.get()["pinned_offline"]) == 1


def test_v50_ui_contains_split_view_downloads_pins_and_sync():
    for tok in ("splitPane", "splitBtn", "pinBtn", "dlBtn", "modeSync", "XSYNC1", f"XENO-BROWSER {CURRENT_VERSION}"):
        assert tok in BROWSER_HTML
