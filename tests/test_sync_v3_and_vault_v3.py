"""Tests for Sync v3 (LWW+tombstones+XSYNC2 folder), Vault v3 (lock+notes+recovery), and Userscript grants."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from xeno_password_vault import PasswordVault, VaultSessionLock
from xeno_sync_v3 import (
    BUNDLE_FILENAME,
    LocalFolderSyncAdapter,
    SyncRecord,
    compute_sync_diff,
    merge_sync_records,
)
from xeno_userscripts import (
    ALLOWED_GRANTS,
    UserScriptStore,
    parse_grants,
    validate_script_grants,
)


def test_sync_v3_lww_merge_and_tombstone_tie_break() -> None:
    local = [
        SyncRecord("bookmarks", "b1", {"url": "https://a.example"}, updated_at=100.0),
        SyncRecord("bookmarks", "b2", {"url": "https://old.example"}, updated_at=100.0),
        SyncRecord("bookmarks", "b3", {"url": "https://tie.example"}, updated_at=200.0, tombstone=False),
        SyncRecord("bookmarks", "local_only", {"url": "https://l.example"}, updated_at=50.0),
    ]
    remote = [
        SyncRecord("bookmarks", "b1", {"url": "https://a.example"}, updated_at=100.0),
        SyncRecord("bookmarks", "b2", {"url": "https://new.example"}, updated_at=150.0),
        SyncRecord("bookmarks", "b3", None, updated_at=200.0, tombstone=True),
        SyncRecord("bookmarks", "remote_only", {"url": "https://r.example"}, updated_at=60.0),
    ]

    diff = compute_sync_diff(local, remote)
    assert diff["conflicts_resolved"] == 2
    assert {r.key for r in diff["to_push"]} == {"local_only"}
    assert {r.key for r in diff["to_pull"]} == {"b2", "b3", "remote_only"}

    merged_ab = merge_sync_records(local, remote)
    merged_ba = merge_sync_records(remote, local)
    assert merged_ab == merged_ba
    assert merged_ab["bookmarks:b2"].value == {"url": "https://new.example"}
    # Exact timestamp tie resolves deterministically in favor of tombstone.
    assert merged_ab["bookmarks:b3"].tombstone is True


def test_local_folder_sync_adapter_roundtrip_and_security(tmp_path: Path) -> None:
    adapter = LocalFolderSyncAdapter(tmp_path / "sync_dir")
    passphrase = "correct-" + "horse-" + "battery-99"
    wrong_pass = "wrong-" + "passphrase-" + "value-00"

    records = [
        SyncRecord("settings", "theme", "obsidian", updated_at=10.0),
        SyncRecord("history", "h1", {"url": "https://xeno.example"}, updated_at=20.0),
    ]
    bundle_path = adapter.write_bundle(records, passphrase)
    assert bundle_path.name == BUNDLE_FILENAME
    assert bundle_path.is_file()
    raw_content = bundle_path.read_text(encoding="ascii")
    assert "obsidian" not in raw_content

    loaded = adapter.read_bundle(passphrase)
    assert loaded["settings:theme"].value == "obsidian"
    assert loaded["history:h1"].updated_at == 20.0

    with pytest.raises(ValueError):
        adapter.read_bundle(wrong_pass)

    with pytest.raises(ValueError):
        adapter.write_bundle(records, passphrase, filename="../escape.xenc")

    with pytest.raises(ValueError):
        adapter.read_bundle(passphrase, filename="..\\escape.xenc")


def test_vault_session_lock_lifecycle() -> None:
    lock = VaultSessionLock(idle_seconds=60.0)
    assert lock.is_locked(now=100.0) is True
    assert lock.seconds_remaining(now=100.0) == 0.0
    assert lock.touch(now=100.0) is False

    lock.unlock(now=100.0)
    assert lock.is_locked(now=120.0) is False
    assert lock.seconds_remaining(now=120.0) == pytest.approx(40.0)

    assert lock.touch(now=140.0) is True
    assert lock.seconds_remaining(now=170.0) == pytest.approx(30.0)

    assert lock.is_locked(now=200.0) is True
    assert lock.seconds_remaining(now=200.0) == 0.0

    lock.unlock(now=300.0)
    lock.lock()
    assert lock.is_locked(now=301.0) is True


def test_vault_secure_notes_and_recovery_codes_encrypted_roundtrip(tmp_path: Path) -> None:
    vault = PasswordVault(str(tmp_path / "profile"))
    secret_phrase = "alpha-" + "bravo-" + "charlie-" + "secret"
    note = vault.save_secure_note("Backup Info", f"Passphrase: {secret_phrase}", tags=["Work", "Backup"])

    # Verify disk storage is encrypted (no plaintext leak).
    notes_raw = (tmp_path / "profile" / "secure_notes.vault.json").read_text(encoding="utf-8")
    assert secret_phrase not in notes_raw
    assert "Backup Info" not in notes_raw
    parsed_doc = json.loads(notes_raw)
    assert parsed_doc["items"][0]["scheme"] in ("dpapi", "hmac-ctr")

    loaded_note = vault.get_secure_note(note.id)
    assert loaded_note is not None
    assert loaded_note.title == "Backup Info"
    assert loaded_note.body == f"Passphrase: {secret_phrase}"
    assert loaded_note.tags == ("backup", "work")
    assert len(vault.list_secure_notes("backup")) == 1
    assert vault.delete_secure_note(note.id) is True
    assert vault.get_secure_note(note.id) is None

    c1 = "REC1-" + "AAAA"
    c2 = "REC2-" + "BBBB"
    codes = vault.save_recovery_codes("ExampleSvc", [c1, c2])
    raw_codes = (tmp_path / "profile" / "recovery_codes.vault.json").read_text(encoding="utf-8")
    assert c1 not in raw_codes
    assert "ExampleSvc" not in raw_codes

    updated = vault.mark_recovery_code_used(codes.id, c1)
    assert updated is not None
    assert updated.codes_used == (c1,)
    assert updated.codes_remaining == (c2,)
    assert len(vault.list_recovery_codes("example")) == 1
    assert vault.delete_recovery_codes(codes.id) is True
    assert vault.get_recovery_codes(codes.id) is None


def test_userscript_grants_and_origin_revocation(tmp_path: Path) -> None:
    assert "none" in ALLOWED_GRANTS
    assert "XENO_notify" in ALLOWED_GRANTS
    assert "XENO_clipboard" in ALLOWED_GRANTS

    good_src = """// ==UserScript==
// @name Demo
// @grant XENO_notify
// @grant XENO_clipboard
// @grant XENO_notify
// ==/UserScript==
console.log('ok');
"""
    assert parse_grants(good_src) == ["XENO_notify", "XENO_clipboard"]
    good_res = validate_script_grants(good_src)
    assert good_res["valid"] is True
    assert good_res["disallowed"] == []

    bad_src = """// ==UserScript==
// @name Bad
// @grant XENO_notify
// @grant GM_xmlhttpRequest
// ==/UserScript==
"""
    bad_res = validate_script_grants(bad_src)
    assert bad_res["valid"] is False
    assert bad_res["allowed"] == ["XENO_notify"]
    assert bad_res["disallowed"] == ["GM_xmlhttpRequest"]

    store = UserScriptStore(str(tmp_path / "us_profile"))
    rec = store.save_script("NightMode", "*://example.com/*", "document.body.dataset.x='1';")
    sid = rec["id"]

    assert store.is_origin_allowed_for_script(sid, "https://example.com") is True
    assert store.is_origin_allowed_for_script(sid, "https://other.org") is False
    assert len(store.matching_scripts_for_url("https://example.com/page")) == 1

    assert store.revoke_script_origin(sid, "https://example.com") is True
    assert store.is_origin_allowed_for_script(sid, "https://example.com") is False
    assert store.matching_scripts_for_url("https://example.com/page") == []

    assert store.allow_script_origin(sid, "https://example.com") is True
    assert store.is_origin_allowed_for_script(sid, "https://example.com") is True
    assert len(store.matching_scripts_for_url("https://example.com/page")) == 1
