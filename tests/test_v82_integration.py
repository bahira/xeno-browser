"""Integration tests for XENO-Browser v8.2.0 wiring in xeno_native_host.py."""

from __future__ import annotations

import ast
import base64
import json
import os
import sys
import zipfile
from typing import Dict

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_native_host as host
from xeno_sync_v3 import SyncRecord


def _extract_fn_sources(path: str) -> Dict[str, str]:
    """Fast O(N) line-slicing AST extractor (never uses O(N^2) ast.get_source_segment)."""
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    lines = src.splitlines(keepends=True)
    tree = ast.parse(src, filename=path)
    out: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.end_lineno is not None:
            out[node.name] = "".join(lines[node.lineno - 1 : node.end_lineno])
    return out


def test_v82_version_packaging_and_shift_left():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert 'XENO_CURRENT_VERSION = "v12.0.0"' in src

    spec_path = os.path.join(ROOT, "xeno-browser.spec")
    with open(spec_path, "r", encoding="utf-8") as fh:
        spec_src = fh.read()
    for mod in ("xeno_sqlite_store", "xeno_sync_v3", "xeno_diagnostics_export"):
        assert f'"{mod}"' in spec_src

    sl_path = os.path.join(ROOT, ".shift-left.json")
    with open(sl_path, "r", encoding="utf-8") as fh:
        sl = json.load(fh)
    py_mods = sl.get("python_modules", [])
    for mod_file in ("xeno_sqlite_store.py", "xeno_sync_v3.py", "xeno_diagnostics_export.py"):
        assert mod_file in py_mods
    assert "tests/test_v82_integration.py" in sl.get("v82_tests", [])

    cmd_ids = {c.get("id") for c in host.PALETTE_COMMANDS}
    assert "export_diagnostics" in cmd_ids
    assert "manage_workspaces" in cmd_ids
    assert "dev_tools" in cmd_ids


def test_v82_doh_presets_and_pref_persistence(tmp_path):
    assert set(host.DOH_PRESETS.keys()) == {"off", "quad9", "cloudflare", "mullvad", "adguard"}
    assert host.resolve_doh_preset("off") == ""
    assert host.resolve_doh_preset("quad9").startswith("https://")
    assert host.resolve_doh_preset("cloudflare").startswith("https://")
    assert host.resolve_doh_preset("mullvad").startswith("https://")
    assert host.resolve_doh_preset("adguard").startswith("https://")
    assert host.resolve_doh_preset("unknown") == ""

    defaults = host.load_host_prefs(str(tmp_path))
    assert defaults["doh_preset"] == "off"
    assert defaults["custom_workspaces"] == []

    host.save_host_prefs(str(tmp_path), {"doh_preset": "mullvad"})
    assert host.load_host_prefs(str(tmp_path))["doh_preset"] == "mullvad"

    host.save_host_prefs(str(tmp_path), {"doh_preset": "invalid-provider"})
    assert host.load_host_prefs(str(tmp_path))["doh_preset"] == "off"


def test_v82_custom_workspaces_crud_and_persistence(tmp_path):
    prefs = host.load_host_prefs(str(tmp_path))
    added = host.add_custom_workspace(prefs, "Research Lab", (56, 189, 248))
    assert added["label"] == "Research Lab"
    assert added["id"] == "researchlab"
    assert len(prefs["custom_workspaces"]) == 1

    # Duplicate name receives a unique sanitized id
    added2 = host.add_custom_workspace(prefs, "Research Lab")
    assert added2["id"] != added["id"]

    # Built-in id collisions are avoided
    added_perso = host.add_custom_workspace(prefs, "perso")
    assert added_perso["id"] != "perso"

    assert host.rename_custom_workspace(prefs, added["id"], "AI Research") is True
    assert host.rename_custom_workspace(prefs, "nonexistent", "Nope") is False

    wdef = host.get_workspace_def(added["id"], prefs["custom_workspaces"])
    assert wdef["label"] == "AI Research"

    host.save_host_prefs(str(tmp_path), prefs)
    reloaded = host.load_host_prefs(str(tmp_path))
    assert any(w["id"] == added["id"] and w["label"] == "AI Research" for w in reloaded["custom_workspaces"])


def test_v82_format_zoom_badge():
    assert host.format_zoom_badge(1.0) == ""
    assert host.format_zoom_badge(1.001) == ""
    assert host.format_zoom_badge(1.1) == "110%"
    assert host.format_zoom_badge(0.9) == "90%"
    assert host.format_zoom_badge(1.25) == "125%"
    assert host.format_zoom_badge("bad") == ""  # type: ignore[arg-type]


def test_v82_sqlite_wal_migration_and_fts5_helper(tmp_path):
    hist_path = tmp_path / "history.json"
    dl_path = tmp_path / "downloads.json"
    hist_path.write_text(
        json.dumps([
            {"url": "https://docs.python.org/3/library/sqlite3.html", "title": "SQLite Python Docs", "ts": 1735689600},
            {"url": "https://example.org/notes", "title": "Example Notes", "ts": 1704067200},
        ]),
        encoding="utf-8",
    )
    dl_path.write_text(
        json.dumps([
            {"url": "https://example.org/app.zip", "filename": "app.zip", "path": "/tmp/app.zip", "size_bytes": 1024, "ts": 1735689600}
        ]),
        encoding="utf-8",
    )

    store = host.open_history_sqlite(str(tmp_path))
    assert store is not None
    try:
        assert store.journal_mode == "wal"
        rows_site = host.search_history_fts(store, "site:docs.python.org sqlite")
        assert len(rows_site) == 1
        assert rows_site[0]["url"] == "https://docs.python.org/3/library/sqlite3.html"

        rows_after = host.search_history_fts(store, "after:2024-06-01")
        assert len(rows_after) == 1
        assert "python.org" in rows_after[0]["url"]

        rows_before = host.search_history_fts(store, "before:2024-06-01")
        assert len(rows_before) == 1
        assert "example.org" in rows_before[0]["url"]

        assert len(store.list_downloads()) == 1
    finally:
        store.close()

    # Re-opening must be idempotent (no duplicate downloads)
    store2 = host.open_history_sqlite(str(tmp_path))
    assert store2 is not None
    try:
        assert len(store2.list_downloads()) == 1
    finally:
        store2.close()


def test_v82_verify_download_sha256_helper(tmp_path):
    f = tmp_path / "sample.bin"
    f.write_bytes(b"xeno-v8.2-integrity")
    hashes = host.verify_download_sha256(str(f))
    assert len(hashes["sha256"]) == 64
    assert len(hashes["sha512"]) == 128

    ok = host.verify_download_sha256(str(f), hashes["sha256"])
    assert ok["valid"] is True and ok["algorithm"] == "sha256"

    bad = host.verify_download_sha256(str(f), "0" * 64)
    assert bad["valid"] is False


def test_v82_export_diagnostics_zip_helper(tmp_path):
    fake_tok = "gh" + "p_" + "Z" * 30
    out_zip = tmp_path / "diag.zip"
    res = host.export_host_diagnostics_bundle(
        str(out_zip),
        {"version": "v8.2.0", "token": fake_tok},
        logs=[f"bearer_token={fake_tok}"],
    )
    assert os.path.isfile(res["path"])
    assert len(res["sha256"]) == 64
    with zipfile.ZipFile(str(out_zip), "r") as zf:
        names = set(zf.namelist())
        assert {"summary.json", "logs_redacted.txt", "manifest.txt"} <= names
        summary = zf.read("summary.json").decode("utf-8")
        assert fake_tok not in summary
        assert "[REDACTED_GITHUB_TOKEN]" in summary


def test_v82_dev_tool_transform_helper():
    b64 = host.run_dev_tool("base64_encode", "xeno82")
    assert b64["ok"] is True
    assert host.run_dev_tool("base64_decode", b64["output"])["output"] == "xeno82"

    jp = host.run_dev_tool("json_pretty", '{"b":2,"a":1}')
    assert jp["ok"] is True and '"a": 1' in jp["output"]

    xp = host.run_dev_tool("xml_pretty", "<root><item>ok</item></root>")
    assert xp["ok"] is True and "<item>ok</item>" in xp["output"]

    hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode("ascii").rstrip("=")
    pld = base64.urlsafe_b64encode(b'{"sub":"alice"}').decode("ascii").rstrip("=")
    jwt_res = host.run_dev_tool("jwt_decode", f"{hdr}.{pld}.sig")
    assert jwt_res["ok"] is True
    assert jwt_res["signature_verified"] is False
    assert "alice" in jwt_res["payload"]

    with pytest.raises(ValueError):
        host.run_dev_tool("xml_pretty", "<!DOCTYPE foo [<!ENTITY x 'y'>]><foo>&x;</foo>")


def test_v82_vault_session_lock_helper():
    lock = host.create_vault_session_lock(idle_seconds=300.0)
    assert lock is not None
    assert lock.is_locked(now=100.0) is True
    lock.unlock(now=100.0)
    assert lock.is_locked(now=250.0) is False
    assert lock.touch(now=250.0) is True
    assert lock.is_locked(now=549.0) is False
    assert lock.is_locked(now=550.0) is True


def test_v82_folder_sync_v3_helper(tmp_path):
    rec = SyncRecord(collection="bookmarks", key="perso", value=[{"url": "https://example.com"}], updated_at=100.0)
    res = host.run_folder_sync_v3(str(tmp_path / "sync"), "test-passphrase-123", [rec])
    assert len(res["to_push"]) == 1
    assert os.path.isfile(res["bundle_path"])
    assert "bookmarks:perso" in res["merged"]


def test_v82_bitmap_safety_preserved():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    fns = _extract_fn_sources(host_path)

    assert "old.Dispose()" not in fns["_fav_cache_put"]
    assert "ev_bmp.Dispose()" not in fns["_fav_cache_put"]
    assert "_retired_bmps.append" in fns["_fav_cache_put"]
    assert "_retired_bmps" in fns["_on_closed"]
    assert "qr_bmp.Dispose()" not in fns["open_qr_share_dialog"]
    assert "_retired_bmps.append(qr_bmp)" in fns["open_qr_share_dialog"]

    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "form.FormClosed += _on_closed" in src
    assert "download_shelf" in src
    assert "btn_zoom_badge" in src
    assert "deduplicate_and_repair_bookmarks" in src
    assert "open_dev_tools_dialog" in src
    assert "open_workspaces_dialog" in src
    assert "export_diagnostics_interactive" in src
