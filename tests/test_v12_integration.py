"""Integration tests for XENO-Browser v12.0.0 host wiring and xeno_host_commands."""

from __future__ import annotations

import ast
import json
import os
import secrets
import struct
import sys
from typing import Any, Dict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_crypto_pq_v12 as cpq
import xeno_host_commands as hc
import xeno_media_ai_v12 as mai
import xeno_native_host as host
import xeno_updater

V12_MODULES = frozenset(
    {
        "xeno_crypto_pq_v12",
        "xeno_spatial_v12",
        "xeno_devtools_v12",
        "xeno_media_ai_v12",
        "xeno_hw_os_v12",
    }
)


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


def test_v12_version_parity_spec_and_shift_left() -> None:
    host_src = _read("xeno_native_host.py")
    assert 'XENO_CURRENT_VERSION = "v12.0.0"' in host_src
    assert host.XENO_CURRENT_VERSION == "v12.0.0"
    assert xeno_updater.CURRENT_VERSION == "v12.0.0"
    assert "v12.0.0" in xeno_updater.USER_AGENT

    cargo_src = _read("native_host_rs/Cargo.toml")
    assert 'version = "12.0.0"' in cargo_src
    rust_main_src = _read("native_host_rs/src/main.rs")
    assert 'SHELL_VERSION: &str = "v12.0.0"' in rust_main_src
    assert 'SHELL_VERSION_NUM: &str = "12.0.0"' in rust_main_src

    spec_src = _read("xeno-browser.spec")
    for mod in V12_MODULES:
        assert f'"{mod}"' in spec_src, f"Missing {mod} in xeno-browser.spec"

    sl = json.loads(_read(".shift-left.json"))
    py_mods = sl.get("python_modules", [])
    for mod in V12_MODULES:
        assert f"{mod}.py" in py_mods, f"Missing {mod}.py in .shift-left.json"
    v12_tests = sl.get("v12_tests", [])
    for expected in (
        "tests/test_xl_v12_engine.py",
        "tests/test_v12_crypto_pq.py",
        "tests/test_v12_spatial_devtools.py",
        "tests/test_v12_media_ai_hw.py",
        "tests/test_v12_integration.py",
        "tests/test_parity_contract.py",
    ):
        assert expected in v12_tests, f"Missing {expected} in .shift-left.json v12_tests"


def test_v12_catalog_merged_unique_and_searchable() -> None:
    cat_ids = [c["id"] for c in hc.V12_COMMAND_CATALOG]
    assert len(cat_ids) == 65
    assert len(cat_ids) == len(set(cat_ids)), "Duplicate id in V12_COMMAND_CATALOG"
    assert hc.V12_COMMAND_IDS == frozenset(cat_ids)
    assert hc.V12_COMMAND_IDS.isdisjoint(hc.V11_COMMAND_IDS)

    pal_ids = [c["id"] for c in host.PALETTE_COMMANDS]
    assert len(pal_ids) == len(set(pal_ids)), "Duplicate id in PALETTE_COMMANDS"
    assert set(cat_ids) <= set(pal_ids)
    assert hc.V11_COMMAND_IDS <= set(pal_ids)

    for q, expected_id in (
        ("ml-kem", "v12_xsync3_hybrid"),
        ("braille", "v12_braille_export"),
        ("soundscape", "v12_soundscape_wav"),
        ("native messaging", "v12_native_messaging"),
        ("sponsorblock", "v12_sponsorblock"),
        ("gif89a", "v12_gif89a_encode"),
        ("socks5", "v12_local_dev_proxy"),
        ("fido2", "v12_fido2_hmac_secret"),
        ("xinput", "v12_xinput_gamepad"),
    ):
        hits = host.build_command_palette_results(q, {"perso": []})
        hit_ids = {h.get("id") for h in hits if h.get("kind") == "cmd"}
        assert expected_id in hit_ids, f"Query {q!r} did not surface {expected_id}"


def test_v12_dispatch_all_commands_safe_defaults_and_strict_isolation() -> None:
    seen_modules: set[str] = set()
    for cmd_id in hc.V12_COMMAND_IDS:
        res = hc.dispatch_v12_command(cmd_id, {})
        assert res["ok"] is True, f"{cmd_id} failed with empty context: {res}"
        assert res["cmd_id"] == cmd_id
        assert res["module"] in V12_MODULES
        seen_modules.add(res["module"])
        assert isinstance(res["result"], dict)

    assert seen_modules == V12_MODULES

    bad = hc.dispatch_v12_command("v12_does_not_exist", {})
    assert bad["ok"] is False
    assert "Unknown v12 command" in bad["error"]

    cross = hc.dispatch_v12_command("v11_gemini_fetch", {})
    assert cross["ok"] is False
    assert "Unknown v12 command" in cross["error"]

    cross_rev = hc.dispatch_v11_command("v12_xsync3_hybrid", {})
    assert cross_rev["ok"] is False
    assert "Unknown v11 command" in cross_rev["error"]


def test_v12_dispatch_crypto_pq_roundtrips() -> None:
    # XSYNC3 ML-KEM-768 + X25519
    sk, pk = cpq.xsync3_hybrid_keygen()
    enc = hc.dispatch_v12_command("v12_xsync3_hybrid", {"recipient_pk": pk, "payload": {"k": "v12"}})
    assert enc["ok"] and enc["result"]["magic"] == "XSYNC3"
    dec = hc.dispatch_v12_command("v12_xsync3_hybrid", {"b64_blob": enc["result"]["b64_blob"], "recipient_sk": sk})
    assert dec["ok"] and dec["result"]["payload"] == {"k": "v12"}

    # PQ manifest sign & verify
    pq_res = hc.dispatch_v12_command("v12_pq_manifest", {"manifest": {"version": "v12.0.0"}})
    assert pq_res["ok"] and pq_res["result"]["valid"] is True
    ver_res = hc.dispatch_v12_command(
        "v12_pq_manifest",
        {"signed_manifest": pq_res["result"]["signed_manifest"], "public_key": pq_res["result"]["public_key"]},
    )
    assert ver_res["ok"] and ver_res["result"]["valid"] is True

    # Ed25519 XVM snapshot seal & tamper rejection
    seal = hc.dispatch_v12_command("v12_xvm_snapshot_seal", {"snapshot_bytes": b"xvm-data"})
    assert seal["ok"] and seal["result"]["valid"] is True
    tampered = hc.dispatch_v12_command(
        "v12_xvm_snapshot_seal",
        {"snapshot_bytes": b"xvm-evil", "envelope": seal["result"]["envelope"]},
    )
    assert tampered["ok"] and tampered["result"]["valid"] is False

    # age v1 armored roundtrip
    age_sk, age_pk = cpq.age_generate_keypair()
    age_enc = hc.dispatch_v12_command("v12_age_v1", {"plaintext": b"secret-v12", "recipients": age_pk, "armor": True})
    assert age_enc["ok"]
    age_dec = hc.dispatch_v12_command("v12_age_v1", {"ciphertext": age_enc["result"]["ciphertext"], "identities": age_sk})
    assert age_dec["ok"] and age_dec["result"]["plaintext"] == b"secret-v12"

    # DANE/TLSA & ephemeral #fragment share
    tlsa = hc.dispatch_v12_command("v12_dane_tlsa", {"hostname": "example.org", "port": 443})
    assert tlsa["ok"] and tlsa["result"]["query_len"] > 12

    share = hc.dispatch_v12_command("v12_ephemeral_tab_share", {"url": "https://example.org/doc", "title": "Doc"})
    assert share["ok"] and "#" in share["result"]["share_url"]


def test_v12_dispatch_spatial_devtools_media_hw_roundtrips(tmp_path: Any) -> None:
    # Spatial UI
    wav = hc.dispatch_v12_command("v12_soundscape_wav", {"preset": "rain", "duration_s": 0.1})
    assert wav["ok"] and wav["result"]["wav_bytes"][:4] == b"RIFF"

    board = hc.dispatch_v12_command("v12_spatial_tab_board", {"cards": [{"title": "<script>", "url": "https://a.org"}]})
    assert board["ok"] and "Content-Security-Policy" in board["result"]["html"]
    assert "<script>" not in board["result"]["html"]

    braille = hc.dispatch_v12_command("v12_braille_export", {"content": "Hello", "include_ascii_brf": True})
    assert braille["ok"] and braille["result"]["unicode"]

    toolbar = hc.dispatch_v12_command("v12_toolbar_layout", {})
    assert toolbar["ok"] and toolbar["result"]["valid"] is True and toolbar["result"]["errors"] == []

    arxiv = hc.dispatch_v12_command("v12_arxiv_toolkit", {"text": "arXiv:2510.21861"})
    assert arxiv["ok"] and "2510.21861" in arxiv["result"]["bibtex"]

    # DevTools
    secret_key = secrets.token_bytes(32)
    mp_ok = hc.dispatch_v12_command(
        "v12_module_marketplace",
        {"key_id": "k1", "secret": secret_key, "code_bytes": b"print(1)"},
    )
    assert mp_ok["ok"] and mp_ok["result"]["verified"] is True
    mp_bad = hc.dispatch_v12_command(
        "v12_module_marketplace",
        {"key_id": "k1", "secret": secret_key, "code_bytes": b"print(1)", "verify_code_bytes": b"print(2)"},
    )
    assert mp_bad["ok"] and mp_bad["result"]["verified"] is False

    nm = hc.dispatch_v12_command("v12_native_messaging", {"payload": {"op": "ping"}})
    assert nm["ok"] and nm["result"]["decoded"] == {"op": "ping"}

    ws = hc.dispatch_v12_command(
        "v12_realtime_ws_sse",
        {"sse_chunk": "event: tick\ndata: ok\n\n", "ws_message": "hello-ws"},
    )
    assert ws["ok"] and len(ws["result"]["events"]) >= 2

    # Media, Local AI & Proxy
    pdf = hc.dispatch_v12_command("v12_pdf_export", {"pages": [{"text": "Page 1"}]})
    assert pdf["ok"] and pdf["result"]["pdf_bytes"].startswith(b"%PDF-1.4")

    gif = hc.dispatch_v12_command("v12_gif89a_encode", {"width": 2, "height": 2})
    assert gif["ok"] and gif["result"]["gif_bytes"].startswith(b"GIF89a")

    zim_bytes = mai.build_minimal_zim_bytes(
        [{"url": "index.html", "title": "Index", "content": b"<p>Hi</p>", "mimetype": "text/html"}],
        main_page_url="index.html",
    )
    zim = hc.dispatch_v12_command("v12_zim_reader", {"source": zim_bytes})
    assert zim["ok"] and zim["result"]["checksum_ok"] is True

    memo_res = hc.dispatch_v12_command("v12_voice_memo_store", {"dir_path": str(tmp_path / "memos")})
    assert memo_res["ok"] and memo_res["result"]["memos"] == []

    proxy_res = hc.dispatch_v12_command("v12_local_dev_proxy", {"domain": "example.org"})
    assert proxy_res["ok"] and "route" in proxy_res["result"]

    # Hardware & OS
    icc_hdr = struct.pack(">I", 128) + b"\x00" * 32 + b"acsp" + b"\x00" * 88
    icc_res = hc.dispatch_v12_command("v12_icc_color_space", {"rgb": [100, 120, 140], "icc_bytes": icc_hdr})
    assert icc_res["ok"] and icc_res["result"]["converted_rgb"] == (100, 120, 140)
    assert icc_res["result"]["icc_header"]["profile_size"] == 128
    assert icc_res["result"]["icc_header"]["rendering_intent"] == "perceptual"

    ink_bad = hc.dispatch_v12_command(
        "v12_ink_canvas",
        {"color": 'red" onload="alert(1)', "points": [{"x": 1, "y": 2, "pressure": 0.8}]},
    )
    assert ink_bad["ok"] is False and "Unsafe SVG color" in ink_bad["error"]

    ink = hc.dispatch_v12_command(
        "v12_ink_canvas",
        {"color": "#f2c97d", "points": [{"x": 1, "y": 2, "pressure": 0.8}]},
    )
    assert ink["ok"] and "<svg" in ink["result"]["svg"] and "#f2c97d" in ink["result"]["svg"]

    topo = hc.dispatch_v12_command("v12_monitor_topology", {"path": str(tmp_path / "topo.json")})
    assert topo["ok"] and topo["result"]["signature"]

    passkey = hc.dispatch_v12_command("v12_webauthn_passkeys", {"path": str(tmp_path / "pk.json")})
    assert passkey["ok"] and passkey["result"]["rp_entries"] == []

    hello = hc.dispatch_v12_command("v12_windows_hello", {"reason": "unit-test"})
    assert hello["ok"] and isinstance(hello["result"], dict)


def test_v12_host_wiring_and_azerty_altgr_safety() -> None:
    # French AZERTY AltGr safety MUST remain intact
    assert host.match_shortcut(True, False, True, "R") is None
    assert host.match_shortcut(True, False, True, "G") is None
    assert host.match_shortcut(True, True, True, "G") is None
    assert host.match_shortcut(True, False, True, "Tab") is None

    assert host.is_v12_host_command("v12_xsync3_hybrid") is True
    assert host.is_v12_host_command("v11_gemini_fetch") is False
    dispatched = host.dispatch_v12_host_command("v12_energy_estimate", {"cpu_ms": 5.0, "wall_ms": 50.0})
    assert dispatched["ok"] is True and dispatched["module"] == "xeno_hw_os_v12"

    fns = _extract_fn_sources(os.path.join(ROOT, "xeno_native_host.py"))
    assert "is_v12_host_command" in fns["open_command_palette"]
    assert "dispatch_v12_host_command" in fns["open_command_palette"]
