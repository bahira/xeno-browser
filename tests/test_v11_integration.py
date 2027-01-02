"""Integration tests for XENO-Browser v11.0.0 host wiring and xeno_host_commands."""

from __future__ import annotations

import ast
import json
import os
import secrets
import sqlite3
import sys
import zipfile
from typing import Any, Dict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_host_commands as hc
import xeno_native_host as host
import xeno_updater


def _read(rel_path: str) -> str:
    with open(os.path.join(ROOT, rel_path), "r", encoding="utf-8") as fh:
        return fh.read()


def _extract_fn_sources(path: str) -> Dict[str, str]:
    src = open(path, "r", encoding="utf-8").read()
    lines = src.splitlines(keepends=True)
    tree = ast.parse(src, filename=path)
    out: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.end_lineno is not None:
            out[node.name] = "".join(lines[node.lineno - 1 : node.end_lineno])
    return out


def test_v11_version_parity_spec_and_shift_left() -> None:
    host_src = _read("xeno_native_host.py")
    assert 'XENO_CURRENT_VERSION = "v12.0.0"' in host_src
    assert host.XENO_CURRENT_VERSION == "v12.0.0"
    assert xeno_updater.CURRENT_VERSION == "v12.0.0"
    assert "v12.0.0" in xeno_updater.USER_AGENT

    cargo_src = _read("native_host_rs/Cargo.toml")
    assert 'version = "12.0.0"' in cargo_src
    rust_main_src = _read("native_host_rs/src/main.rs")
    assert 'SHELL_VERSION: &str = "v12.0.0"' in rust_main_src

    expected_mods = (
        "prompt_guard",
        "xeno_protocols_v11",
        "xeno_crypto_v11",
        "xeno_science_v11",
        "xeno_workspace_ux_v11",
        "xeno_host_commands",
    )
    spec_src = _read("xeno-browser.spec")
    for mod in expected_mods:
        assert f'"{mod}"' in spec_src, f"Missing {mod} in xeno-browser.spec"

    sl = json.loads(_read(".shift-left.json"))
    py_mods = sl.get("python_modules", [])
    for mod in expected_mods:
        assert f"{mod}.py" in py_mods, f"Missing {mod}.py in .shift-left.json"
    v11_tests = sl.get("v11_tests", [])
    assert "tests/test_v11_integration.py" in v11_tests
    assert "tests/test_parity_contract.py" in v11_tests


def test_v11_catalog_merged_unique_and_searchable() -> None:
    cat_ids = [c["id"] for c in hc.V11_COMMAND_CATALOG]
    assert len(cat_ids) >= 85
    assert len(cat_ids) == len(set(cat_ids)), "Duplicate id in V11_COMMAND_CATALOG"
    assert hc.V11_COMMAND_IDS == frozenset(cat_ids)

    pal_ids = [c["id"] for c in host.PALETTE_COMMANDS]
    assert len(pal_ids) == len(set(pal_ids)), "Duplicate id in PALETTE_COMMANDS"
    assert set(cat_ids) <= set(pal_ids)

    for q, expected_id in (
        ("gemini", "v11_gemini_fetch"),
        ("shamir", "v11_shamir_split"),
        ("flamegraph", "v11_flamegraph"),
        ("amoled", "v11_theme_amoled"),
        ("pomodoro", "v11_pomodoro_eye_care"),
        ("bionic", "v11_bionic_reading"),
        ("element picker", "v11_element_picker"),
    ):
        hits = host.build_command_palette_results(q, {"perso": []})
        hit_ids = {h.get("id") for h in hits if h.get("kind") == "cmd"}
        assert expected_id in hit_ids, f"Query {q!r} did not surface {expected_id}"


def test_v11_dispatch_all_commands_safe_defaults() -> None:
    for cmd_id in hc.V11_COMMAND_IDS:
        res = hc.dispatch_v11_command(cmd_id, {})
        assert res["ok"] is True, f"{cmd_id} failed with empty context: {res}"
        assert res["cmd_id"] == cmd_id
        assert res["module"] in {
            "xeno_protocols_v11",
            "xeno_crypto_v11",
            "xeno_science_v11",
            "xeno_workspace_ux_v11",
        }
        assert isinstance(res["result"], dict)

    bad = hc.dispatch_v11_command("v11_does_not_exist", {})
    assert bad["ok"] is False
    assert "Unknown v11 command" in bad["error"]


def test_v11_dispatch_functional_roundtrips(tmp_path: Any) -> None:
    # Protocols
    ipfs = hc.dispatch_v11_command("v11_ipfs_resolve", {"url": "ipfs://bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"})
    assert ipfs["ok"] and ipfs["result"]["resolved_url"].startswith("http://127.0.0.1:8080/ipfs/")

    blocked_ipfs = hc.dispatch_v11_command("v11_ipfs_resolve", {"url": "ipfs://bafy", "enabled": False})
    assert blocked_ipfs["ok"] is False

    har = hc.dispatch_v11_command(
        "v11_har_export",
        {
            "entries": [
                {
                    "request": {
                        "method": "GET",
                        "url": "https://example.org",
                        "headers": [{"name": "Authorization", "value": "Bearer " + secrets.token_hex(8)}],
                    },
                    "response": {"status": 200, "headers": []},
                }
            ]
        },
    )
    assert har["ok"] and "log" in har["result"]
    assert "REDACTED" in json.dumps(har["result"]).upper()

    recipe_key = secrets.token_bytes(32)
    signed = hc.dispatch_v11_command("v11_recipe_bundle", {"recipe": {"name": "demo"}, "secret_key": recipe_key})
    assert signed["ok"]
    verified = hc.dispatch_v11_command("v11_recipe_bundle", {"bundle": signed["result"], "secret_key": recipe_key})
    assert verified["ok"] and verified["result"]["valid"] is True

    # Crypto
    merkle = hc.dispatch_v11_command("v11_merkle_log", {"entries": ["ev1", "ev2", "ev3"]})
    assert merkle["ok"] and merkle["result"]["valid"] is True and merkle["result"]["first_proof_verified"] is True

    secret_val = secrets.token_bytes(16)
    split_res = hc.dispatch_v11_command("v11_shamir_split", {"secret": secret_val, "k": 2, "n": 3})
    assert split_res["ok"] and len(split_res["result"]["shares"]) == 3
    rec_res = hc.dispatch_v11_command("v11_shamir_split", {"shares": split_res["result"]["shares"][:2]})
    assert rec_res["ok"] and rec_res["result"]["recovered"] == secret_val

    alias = hc.dispatch_v11_command("v11_disposable_alias", {"master_key": secrets.token_bytes(16), "domain": "example.org"})
    assert alias["ok"] and "@" in alias["result"]["alias"]

    p_pass = secrets.token_urlsafe(12)
    d_pass = secrets.token_urlsafe(12)
    duress = hc.dispatch_v11_command(
        "v11_duress_router",
        {
            "primary_passphrase": p_pass,
            "duress_passphrase": d_pass,
            "primary_vault": {"role": "real"},
            "decoy_vault": {"role": "decoy"},
            "passphrase": d_pass,
            "iterations": 10_000,
        },
    )
    assert duress["ok"] and duress["result"]["ok"] is True and duress["result"]["vault"]["role"] == "decoy"

    buf = bytearray(b"sensitive-bytes")
    hard = hc.dispatch_v11_command("v11_memory_hardening", {"buffer": buf})
    assert hard["ok"] and hard["result"]["zeroized_bytes"] == len(buf) and all(b == 0 for b in buf)

    # Science
    db_file = tmp_path / "sample.db"
    conn = sqlite3.connect(db_file)
    try:
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
        conn.execute("INSERT INTO notes (body) VALUES ('hello')")
        conn.commit()
    finally:
        conn.close()
    sq = hc.dispatch_v11_command("v11_sqlite_ro", {"db_path": str(db_file)})
    assert sq["ok"] and "notes" in json.dumps(sq["result"])

    zip_file = tmp_path / "sample.zip"
    with zipfile.ZipFile(zip_file, "w") as zf:
        zf.writestr("../escape.txt", "bad")
    arch = hc.dispatch_v11_command("v11_archive_inspect", {"path": str(zip_file)})
    assert arch["ok"] and arch["result"]["safe"] is False

    ast_diff = hc.dispatch_v11_command(
        "v11_diff_viewer",
        {"mode": "ast", "left": "def f():\n    return 1\n", "right": "def f():\n    return 2\n"},
    )
    assert ast_diff["ok"] and ast_diff["result"]

    # Workspace & UX
    rag = hc.dispatch_v11_command(
        "v11_local_rag",
        {"notes": {"doc1": "quantum cryptography merkle tree"}, "query": "merkle"},
    )
    assert rag["ok"] and rag["result"]["doc_count"] == 1 and rag["result"]["hits"]

    sc = hc.dispatch_v11_command("v11_shortcut_store", {"check_combo": "Ctrl+Alt+R"})
    assert sc["ok"] and sc["result"]["altgr_conflict"] is True


def test_v11_direct_host_helpers_and_prefs(tmp_path: Any) -> None:
    # Zen mode (#133)
    zen = host.create_host_zen_mode_state(enabled=False)
    assert zen is not None
    assert host.toggle_host_zen_mode(zen) is True
    assert zen.visible_chrome()["toolbar"] is False
    assert host.toggle_host_zen_mode(zen) is False

    # MRU stack (#132)
    mru = host.create_host_mru_tab_stack(["perso:1", "perso:2", "perso:3"])
    assert mru is not None
    mru.visit("perso:2")
    assert mru.current() == "perso:2"
    assert mru.peek(1) == "perso:3"

    # AMOLED Pure Black theme (#377)
    amoled = host.get_host_theme_palette("amoled")
    assert amoled["bg"] == "#000000"
    obsidian = host.get_host_theme_palette("obsidian")
    assert obsidian["bg"] == "#0b0c0f"

    # RTL mirror (#380)
    mirrored = host.compute_host_rtl_mirror([{"x": 10, "y": 0, "width": 100, "height": 30}], 500, rtl=True)
    assert mirrored[0]["x"] == 390

    # Always-on-Top / opacity clamping (#370)
    pin = host.create_host_window_pin_opacity(always_on_top=True, opacity=20)
    assert pin is not None
    assert pin.always_on_top is True
    assert pin.effective_opacity() == 50

    # Unsaved form check (#379)
    dirty = host.check_host_unsaved_forms_before_close(
        [{"id": 1, "url": "https://form.example", "has_unsaved_form": True}],
    )
    assert dirty["should_confirm"] is True and dirty["can_close"] is False and dirty["dirty_count"] == 1
    clean = host.check_host_unsaved_forms_before_close([{"id": 1, "url": "https://example.org"}])
    assert clean["should_confirm"] is False and clean["can_close"] is True

    # Pomodoro / 20-20-20 (#369)
    pom = host.create_host_pomodoro_timer()
    assert pom is not None
    st = pom.start()
    assert st["running"] is True

    # Bionic Reading XSS safety (#367)
    bio = host.transform_host_bionic_reading("<p>Hello world <script>alert(1)</script></p>")
    assert "<script>" not in bio
    assert "<strong" in bio and "xeno-bionic" in bio

    # Element Picker JS (#398)
    picker_js = host.build_host_element_picker_js()
    assert isinstance(picker_js, str) and len(picker_js) > 50

    # Host prefs defaults + validation/clamping
    defs = host.load_host_prefs(str(tmp_path))
    assert defs["theme"] == "obsidian"
    assert defs["rtl_ui"] is False
    assert defs["zen_mode"] is False
    assert defs["always_on_top"] is False
    assert defs["window_opacity"] == 100

    host.save_host_prefs(
        str(tmp_path),
        {
            "theme": "amoled",
            "rtl_ui": True,
            "zen_mode": True,
            "always_on_top": True,
            "window_opacity": 12,
        },
    )
    loaded = host.load_host_prefs(str(tmp_path))
    assert loaded["theme"] == "amoled"
    assert loaded["rtl_ui"] is True
    assert loaded["zen_mode"] is True
    assert loaded["always_on_top"] is True
    assert loaded["window_opacity"] == 50

    host.save_host_prefs(str(tmp_path), {"theme": "invalid-theme", "window_opacity": 999})
    clamped = host.load_host_prefs(str(tmp_path))
    assert clamped["theme"] == "obsidian"
    assert clamped["window_opacity"] == 100


def test_v11_host_wiring_and_azerty_altgr_safety() -> None:
    # French AZERTY AltGr safety MUST remain intact
    assert host.match_shortcut(True, False, True, "R") is None
    assert host.match_shortcut(True, False, True, "G") is None
    assert host.match_shortcut(True, True, True, "G") is None
    assert host.match_shortcut(True, False, True, "Tab") is None

    fns = _extract_fn_sources(os.path.join(ROOT, "xeno_native_host.py"))
    for fn_name in (
        "toggle_zen_ui",
        "toggle_amoled_theme",
        "toggle_rtl_ui",
        "toggle_always_on_top_ui",
        "_cycle_mru_tab",
    ):
        assert fn_name in fns, f"Missing wired host helper {fn_name}"

    assert "check_host_unsaved_forms_before_close" in fns["_on_closing"]
    assert "e.Cancel = True" in fns["_on_closing"]
    assert "is_v11_host_command" in fns["open_command_palette"]
    assert "dispatch_v11_host_command" in fns["open_command_palette"]
    assert "mru_stack.visit" in fns["switch_tab"]
