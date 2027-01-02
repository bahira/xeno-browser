"""Comprehensive test suite for XENO-Browser v12.0.0 spatial, devtools, and mod SDK deliverables."""

from __future__ import annotations

import io
import json
import math
import os
import re
import secrets
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any, Dict

import pytest

import tools.xeno_mod_sdk as mod_sdk
import xeno_devtools_v12 as dt
import xeno_spatial_v12 as sp

EXPECTED_CSP = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
_EVENT_HANDLER_RE = re.compile(r"<[^>]*\bon[a-z]+\s*=", re.IGNORECASE)
_SCRIPT_TAG_RE = re.compile(r"<\s*script\b", re.IGNORECASE)
_DANGEROUS_JS_RE = re.compile(r"\b(innerHTML|outerHTML|document\.write|eval|Function)\b")

REPO_ROOT = Path(__file__).resolve().parent.parent


def _assert_safe_html(markup: str, *xss_markers: str) -> None:
    assert EXPECTED_CSP in markup
    assert not _SCRIPT_TAG_RE.search(markup)
    assert not _EVENT_HANDLER_RE.search(markup)
    for marker in xss_markers:
        assert marker not in markup


def _assert_safe_svg(svg: str, *xss_markers: str) -> None:
    assert svg.lstrip().startswith("<svg")
    assert svg.rstrip().endswith("</svg>")
    assert not _SCRIPT_TAG_RE.search(svg)
    assert not _EVENT_HANDLER_RE.search(svg)
    for marker in xss_markers:
        assert marker not in svg


# ---------------------------------------------------------------------------
# xeno_spatial_v12.py (19 items)
# ---------------------------------------------------------------------------


def test_spatial_tab_board_crud_svg_html_and_persistence(tmp_path: Path) -> None:
    store = tmp_path / "board.json"
    board = sp.SpatialTabBoard("Research <script>alert(1)</script>", storage_path=str(store))
    c1 = board.add_card("Paper <img src=x onerror=alert(1)>", "https://arxiv.org/abs/2401.00001", x=12, y=18, note="key")
    c2 = board.add_card("Notes", "https://example.com/notes", x=300, y=100, group="refs")
    with pytest.raises(ValueError):
        board.add_card("Bad", "javascript:alert(1)")

    board.move_card(c1.card_id, 47, 63, snap_grid=16)
    assert (c1.x, c1.y) == (48.0, 64.0)
    board.resize_card(c1.card_id, 280, 150)
    assert board.hit_test(60, 80) is c1
    edge = board.connect(c1.card_id, c2.card_id, label="cites <b onclick=x>")
    assert board.list_edges() == [edge]
    with pytest.raises(ValueError):
        board.connect(c1.card_id, c1.card_id)

    board.set_viewport(10, -5, 1.2)
    svg = board.to_svg()
    _assert_safe_svg(svg, "<script>alert(1)</script>", "<img src=x", "<b onclick=x>")
    assert "&lt;b onclick=x&gt;" in svg
    html_doc = board.to_html()
    _assert_safe_html(html_doc, "<script>alert(1)</script>", "<img src=x", "<b onclick=x>")

    board.save()
    reloaded = sp.SpatialTabBoard(storage_path=str(store))
    assert len(reloaded.list_cards()) == 2
    assert len(reloaded.list_edges()) == 1
    reloaded.auto_arrange_grid(columns=1, gap=20, margin=10, card_w=200, card_h=100)
    cards = reloaded.list_cards()
    assert cards[0].y < cards[1].y
    assert reloaded.remove_card(c1.card_id) is True
    assert reloaded.list_edges() == []


def test_build_peek_overlay_js_safe_dom_and_config() -> None:
    js = sp.build_peek_overlay_js(
        max_width_pct=80,
        max_height_pct=75,
        allow_external_hosts=["arxiv.org"],
        border_color="javascript:alert(1)",
    )
    assert "sandbox" in js
    assert "allow-same-origin allow-forms" in js
    assert "javascript:alert(1)" not in js
    assert "#38bdf8" in js
    assert not _SCRIPT_TAG_RE.search(js)
    assert not _DANGEROUS_JS_RE.search(js)


def test_collaborative_easel_crdt_convergence_and_svg_html() -> None:
    alice = sp.CollaborativeEasel("team-board", author="alice")
    bob = sp.CollaborativeEasel("team-board", author="bob")

    s1 = alice.add_sticky("<script>boom</script>", 10, 20)
    r1 = alice.add_rect(220, 40, 140, 90, label="Box", color="#38bdf8")
    t1 = bob.add_text("Hello world", 40, 200)
    st1 = bob.add_stroke([(0, 0), (50, 50), (100, 20)])

    alice.move_item(s1, 120, 80)
    bob_ops = bob.export_ops()
    alice_ops = alice.export_ops()

    alice.merge_ops(bob_ops)
    bob.merge_ops(alice_ops)
    # Idempotent re-merge applies 0 ops
    assert alice.merge_ops(bob_ops) == 0
    assert set(alice.get_active_items().keys()) == {s1, r1, t1, st1}
    assert alice.get_active_items().keys() == bob.get_active_items().keys()

    alice.delete_item(r1)
    bob.merge_ops(alice.export_ops())
    assert r1 not in bob.get_active_items()

    _assert_safe_svg(alice.to_svg(), "<script>boom</script>")
    _assert_safe_html(alice.to_html(), "<script>boom</script>")


def test_ephemeral_bubble_spec_tracking_strip_and_expiry() -> None:
    spec = sp.EphemeralBubbleSpec(
        url="https://example.com/post?id=42&utm_source=mail&fbclid=abc123",
        width=100,  # clamped to >= 260
        ttl_seconds=60,
        created_at=1000.0,
    )
    assert spec.width == 260
    assert spec.cleaned_url() == "https://example.com/post?id=42"
    assert spec.is_expired(1059.0) is False
    assert spec.is_expired(1060.0) is True
    assert spec.remaining_seconds(1040.0) == pytest.approx(20.0)
    tab = spec.promote_to_tab()
    assert tab["url"] == "https://example.com/post?id=42"
    assert tab["profile"] == "default"
    roundtrip = sp.EphemeralBubbleSpec.from_dict(spec.to_dict())
    assert roundtrip.url == spec.url
    with pytest.raises(ValueError):
        sp.EphemeralBubbleSpec(url="data:text/html,hi")


def test_arxiv_paper_toolkit_parser_graph_pagerank_and_exports() -> None:
    kit = sp.ArxivPaperToolkit()
    assert kit.parse_arxiv_id("https://arxiv.org/pdf/2301.12345v2.pdf") == "2301.12345v2"
    assert kit.parse_arxiv_id("See arXiv:1706.03762 and cs/0102034v1") == "1706.03762"
    assert kit.extract_arxiv_ids("Refs: 1706.03762, arXiv:2301.12345v1, hep-th/9901001, 1706.03762") == [
        "1706.03762",
        "2301.12345v1",
        "hep-th/9901001",
    ]
    links = kit.build_links("2401.00001")
    assert links["pdf"] == "https://arxiv.org/pdf/2401.00001.pdf"

    kit.add_paper("1706.03762", title="Attention Is All You Need", authors=["Vaswani"], categories=["cs.CL"])
    kit.add_paper("2005.14165", title="GPT-3 <script>x</script>", authors=["Brown"])
    kit.add_paper("2302.13971", title="LLaMA", authors=["Touvron"])
    kit.add_citation("2005.14165", "1706.03762")
    kit.add_citation("2302.13971", "2005.14165")
    kit.add_citation("2302.13971", "1706.03762")

    assert kit.top_cited(1) == [("1706.03762", 2)]
    assert kit.find_citation_path("2302.13971", "1706.03762") == ["2302.13971", "1706.03762"]
    pr = kit.pagerank()
    assert pr["1706.03762"] > pr["2302.13971"]
    assert "eprint = {1706.03762}" in kit.export_bibtex("1706.03762")
    assert "digraph ArxivCitations" in kit.to_dot()
    _assert_safe_svg(kit.to_svg(), "<script>x</script>")

    restored = sp.ArxivPaperToolkit.from_dict(kit.to_dict())
    assert restored.cited_by("1706.03762") == ["2005.14165", "2302.13971"]


def test_mouse_gesture_recognizer_and_rocker_state_machine() -> None:
    rec = sp.MouseGestureRecognizer(min_segment_px=20)
    assert rec.recognize([(0, 0), (5, 2), (60, 0)]) == "R"
    assert rec.resolve([(0, 0), (60, 0)]) == "forward"
    assert rec.resolve([(0, 0), (0, 60), (60, 60)]) == "close_tab"
    rec.bind("url", "custom_action")
    assert rec.list_bindings()["URL"] == "custom_action"
    with pytest.raises(ValueError):
        rec.bind("XYZ", "bad")

    rocker = sp.RockerGestureStateMachine()
    assert rocker.press("left") is None
    assert rocker.press("right") == "forward"
    rel_r = rocker.release("right")
    assert rel_r["suppress_context_menu"] is True
    assert rocker.release("left")["suppress_context_menu"] is False

    assert rocker.press("right") is None
    assert rocker.press("left") == "back"
    rocker.release("left")
    assert rocker.release("right")["suppress_context_menu"] is True

    assert rocker.press("right") is None
    assert rocker.wheel(120) == "prev_tab"
    assert rocker.wheel(-120) == "next_tab"
    assert rocker.release("right")["suppress_context_menu"] is True


@pytest.mark.parametrize("preset", sp.SOUNDSCAPE_PRESETS)
def test_synthesize_soundscape_wav_valid_riff_headers(preset: str) -> None:
    wav_bytes = sp.synthesize_soundscape_wav(preset, duration_s=0.25, sample_rate=16000, volume=0.6, seed=7)
    assert wav_bytes[:4] == b"RIFF"
    assert wav_bytes[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() == 4000
        raw = wf.readframes(4000)
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    peak = max(abs(s) for s in samples)
    assert peak > 100

    stereo_wav = sp.synthesize_soundscape_wav(preset, duration_s=0.1, sample_rate=16000, stereo=True)
    with wave.open(io.BytesIO(stereo_wav), "rb") as wf2:
        assert wf2.getnchannels() == 2


def test_ui_sound_pack_engine_and_mute() -> None:
    eng = sp.UiSoundPackEngine("warm", volume=0.5)
    assert "retro" in eng.list_packs()
    assert "tab_open" in eng.list_events()
    wav1 = eng.render_event_wav("click", sample_rate=16000)
    wav2 = eng.render_event_wav("click", sample_rate=16000)
    assert wav1 == wav2 and wav1[:4] == b"RIFF"
    spec = eng.event_spec("bookmark")
    assert spec["muted"] is False and len(spec["notes"]) == 2
    eng.set_pack("silent")
    assert eng.event_spec("click")["muted"] is True
    silent_wav = eng.render_event_wav("click", sample_rate=16000)
    with wave.open(io.BytesIO(silent_wav), "rb") as wf:
        frames = wf.readframes(wf.getnframes())
    assert all(b == 0 for b in frames)


def test_toolbar_layout_store_and_context_menu_config(tmp_path: Path) -> None:
    tb_path = tmp_path / "toolbar.json"
    tb = sp.ToolbarLayoutStore(str(tb_path))
    assert tb.validate() == []
    tb.add_item("pomodoro", "right", index=0)
    tb.move_item("home", "overflow")
    tb.hide_item("downloads")
    assert "downloads" not in tb.get_layout()["right"]
    assert "downloads" in tb.get_layout(include_hidden=True)["right"]
    tb.save()
    tb2 = sp.ToolbarLayoutStore(str(tb_path))
    assert tb2.get_layout()["right"][0] == "pomodoro"
    assert "home" in tb2.get_layout()["overflow"]
    tb2.reset_default()
    assert tb2.validate() == []

    cm_path = tmp_path / "ctx.json"
    cm = sp.ContextMenuConfigStore(str(cm_path))
    cm.add_item("page", "clip_md", "Copy Markdown", "export.md", index=1, shortcut="Ctrl+Shift+M")
    cm.set_enabled("page", "inspect", False)
    assert all(i["id"] != "inspect" for i in cm.get_menu("page"))
    cm.move_item("page", "clip_md", 0)
    assert cm.get_menu("page")[0]["id"] == "clip_md"
    cm.save()
    cm2 = sp.ContextMenuConfigStore(str(cm_path))
    assert cm2.get_menu("page")[0]["id"] == "clip_md"


def test_ntp_widget_registry_csp_and_custom_xss_escape() -> None:
    reg = sp.NtpWidgetRegistry()
    reg.register(
        "evil",
        title="Evil <script>alert(1)</script>",
        renderer=lambda cfg, ctx: '<img src=x onerror="alert(1)"><script>bad()</script>',
    )
    reg.disable("tasks")
    reg.configure("notes", {"text": '<b>bold</b> "quote"'})
    reg.reorder(["clock", "evil"])
    dash = reg.render_dashboard_html(title="My <script>NTP</script>")
    _assert_safe_html(dash, "<script>alert(1)</script>", "<img src=x", "<script>bad()</script>", "<script>NTP</script>")
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in dash
    assert 'data-widget="tasks"' not in dash
    exported = reg.export_state()
    reg2 = sp.NtpWidgetRegistry()
    reg2.import_state(exported)
    assert next(w for w in reg2.list_widgets() if w["widget_id"] == "tasks")["enabled"] is False


@pytest.mark.parametrize("style", sp.WALLPAPER_STYLES)
def test_generate_procedural_wallpaper_svg_deterministic(style: str) -> None:
    s1 = sp.generate_procedural_wallpaper_svg(style=style, seed=99, width=640, height=360, title="BG <script>x</script>")
    s2 = sp.generate_procedural_wallpaper_svg(style=style, seed=99, width=640, height=360, title="BG <script>x</script>")
    assert s1 == s2
    _assert_safe_svg(s1, "<script>x</script>")


def test_spring_physics_1d_convergence_and_regimes() -> None:
    snappy = sp.SpringPhysics1D.from_preset("snappy", position=0.0, target=100.0)
    samples = snappy.simulate(2.0, fps=60)
    assert math.isfinite(samples[-1])
    assert snappy.is_settled()
    assert snappy.position == pytest.approx(100.0)

    bouncy = sp.SpringPhysics1D.from_preset("bouncy", position=0.0, target=1.0)
    assert bouncy.regime() == "underdamped"
    b_samples = bouncy.simulate(1.0, fps=60)
    assert max(b_samples) > 1.0  # genuine overshoot


def test_reading_ruler_and_screen_loupe_js_safe() -> None:
    ruler = sp.build_reading_ruler_js(band_height_px=52, dim_opacity=0.6, accent_color="#22d3ee")
    loupe = sp.build_screen_loupe_js(zoom=3.0, diameter_px=240, invert=True, shape="circle")
    for js in (ruler, loupe):
        assert not _SCRIPT_TAG_RE.search(js)
        assert not _DANGEROUS_JS_RE.search(js)
        assert "createElement" in js


def test_vertical_tab_bar_layout_dwell_and_rects() -> None:
    vtab = sp.VerticalTabBarLayout(collapsed_trigger_px=4, expanded_width_px=240, dwell_open_ms=100, dwell_close_ms=200)
    r0 = vtab.compute_rects(1280, 720, 50)
    assert r0["is_auto_hidden"] is True
    assert r0["trigger_rect"]["width"] == 4
    assert r0["content_rect"]["width"] == 1276

    vtab.on_pointer_move(2, 1280, dt_ms=60)
    assert vtab.expanded is False
    vtab.on_pointer_move(2, 1280, dt_ms=60)
    assert vtab.expanded is True
    assert vtab.compute_rects(1280, 720, 50)["effective_width_px"] == 240

    vtab.on_pointer_move(600, 1280, dt_ms=250)
    assert vtab.expanded is False
    assert vtab.toggle_pin() is True
    assert vtab.compute_rects(1280, 720, 50)["effective_width_px"] == 260
    assert vtab.to_css_vars()["--xeno-vtab-trigger"] == "4px"


def test_export_braille_simplified_grade1_and_brf() -> None:
    # 'a' -> U+2801, 'b' -> U+2803, 'c' -> U+2809, number sign U+283C + 'a' for '1'
    assert sp.text_to_braille("abc") == "\u2801\u2803\u2809"
    assert sp.text_to_braille("12") == "\u283c\u2801\u2803"
    assert sp.text_to_braille("A") == "\u2820\u2801"
    # Accented French folded safely
    assert sp.text_to_braille("é") == "\u2811"

    doc = {
        "title": "XENO Reader",
        "url": "https://example.com/doc",
        "blocks": [
            {"tag": "h2", "text": "Intro 2027"},
            {"tag": "p", "text": "Fast offline reading for everyone."},
            {"tag": "li", "text": "Item 1"},
        ],
    }
    out = sp.export_braille_simplified(doc, max_line_width=24, include_ascii_brf=True)
    assert out["cell_count"] > 0
    assert all(len(line) <= 24 for line in out["lines"])
    assert "ascii_brf" in out and len(out["ascii_brf"]) == len(out["unicode"])


def test_build_tab_mindmap_svg_grouping_and_xss() -> None:
    tabs = [
        {"title": "Home <script>1</script>", "url": "https://github.com/org/repo"},
        {"title": "Issues", "url": "https://github.com/org/repo/issues"},
        {"title": "Paper", "url": "https://arxiv.org/abs/2401.00001", "group": "Research"},
    ]
    svg = sp.build_tab_mindmap_svg(tabs, root_title='Tabs "v12"')
    _assert_safe_svg(svg, "<script>1</script>")
    assert "github.com (2)" in svg
    assert "Research (1)" in svg


# ---------------------------------------------------------------------------
# xeno_devtools_v12.py (6 items)
# ---------------------------------------------------------------------------


def test_js_console_capture_ring_filter_dedupe_and_export() -> None:
    cap = dt.JsConsoleCapture(max_entries=5, dedupe_consecutive=True)
    cap.record("info", "hello", origin="https://a.test", tab_id="t1")
    cap.record("info", "hello", origin="https://a.test", tab_id="t1")
    assert len(cap) == 1
    assert cap.query()[0].count == 2
    for i in range(6):
        cap.record("error" if i % 2 == 0 else "warn", f"msg-{i} <script>x</script>", origin="https://b.test")
    assert len(cap) == 5  # bounded ring buffer
    errs = cap.query(min_level="error", origin="b.test")
    assert len(errs) >= 2
    exported = json.loads(cap.export_json(pretty=True, levels=["error"]))
    assert exported["count"] == len(errs)
    _assert_safe_html(cap.export_html(), "<script>x</script>")


def test_network_throttle_profile_and_shim_js() -> None:
    slow = dt.NetworkThrottleProfile.from_preset("slow_3g")
    # 100 KB at 400 kbps = 2000 ms + 400 ms latency = 2400 ms
    assert slow.estimate_transfer_ms(100_000) == pytest.approx(2400.0)
    offline = dt.NetworkThrottleProfile.from_preset("offline")
    assert math.isinf(offline.estimate_transfer_ms(1024))
    with pytest.raises(ValueError):
        dt.NetworkThrottleProfile("bad", packet_loss_pct=150.0)
    shim = dt.build_throttle_shim_js("lossy_edge", seed=99)
    assert "__xenoThrottleRestore" in shim
    assert not _SCRIPT_TAG_RE.search(shim)
    assert not _DANGEROUS_JS_RE.search(shim)


def test_signed_module_marketplace_verify_tamper_revoke_and_install(tmp_path: Path) -> None:
    secret_key = secrets.token_bytes(32)
    code = b'XENO_MODULE = {"id": "demo-mod", "name": "Demo", "version": "1.0.0", "description": "d", "enabled": True}\n'
    manifest = dt.sign_module_manifest("demo-mod", "1.0.0", code, key_id="publisher-1", secret=secret_key)

    mkt = dt.SignedModuleMarketplace()
    mkt.add_trusted_key("publisher-1", secret_key)
    assert mkt.verify(manifest, code)["ok"] is True

    # Tampered code rejected
    tampered = mkt.verify(manifest, code + b"# evil\n")
    assert tampered["ok"] is False and "digest_mismatch" in tampered["errors"]

    # Tampered metadata rejected
    bad_meta = dict(manifest, metadata={"role": "admin"})
    res_meta = mkt.verify(bad_meta, code)
    assert res_meta["ok"] is False and "signature_mismatch" in res_meta["errors"]

    # Publish & downgrade rejection
    mkt.publish(manifest, code)
    older = dt.sign_module_manifest("demo-mod", "0.9.0", code, key_id="publisher-1", secret=secret_key)
    with pytest.raises(ValueError, match="downgrade"):
        mkt.publish(older, code)

    # Safe install
    installed_path = mkt.install("demo-mod", str(tmp_path / "mods"))
    assert os.path.isfile(installed_path)
    assert Path(installed_path).read_bytes() == code

    # Revoked key blocks subsequent install
    mkt.revoke_key("publisher-1")
    with pytest.raises(ValueError, match="revoked_key"):
        mkt.install("demo-mod", str(tmp_path / "mods2"))


def test_native_messaging_codec_framing_and_bounds() -> None:
    codec = dt.NativeMessagingCodec(max_bytes=256, max_host_bytes=256)
    msg = {"cmd": "ping", "text": "héllo 🌍"}
    wire = codec.encode(msg)
    (plen,) = struct.unpack("<I", wire[:4])
    assert plen == len(wire) - 4

    decoded, rest = codec.decode_bytes(wire + b"tail")
    assert decoded == msg and rest == b"tail"

    stream = io.BytesIO(codec.encode({"a": 1}) + codec.encode({"b": 2}))
    assert codec.read_message(stream) == {"a": 1}
    assert codec.read_message(stream) == {"b": 2}
    assert codec.read_message(stream) is None

    # Bounds and error checks
    with pytest.raises(ValueError, match="exceeds limit"):
        codec.encode({"big": "x" * 400})
    with pytest.raises(ValueError, match="exceeds cap"):
        codec.decode_bytes(struct.pack("<I", 1024) + b"{}")
    with pytest.raises(ValueError, match="zero"):
        codec.decode_bytes(struct.pack("<I", 0))
    with pytest.raises(ValueError, match="Truncated"):
        codec.decode_bytes(b"\x01\x00")
    with pytest.raises(ValueError, match="JSON"):
        codec.encode({"bad": float("nan")})


def test_extract_latex_and_tables() -> None:
    md = (
        "Mass-energy:\n$$E = mc^2$$\n"
        "Inline $a^2 + b^2 = c^2$ and \\(\\omega = 2\\pi f\\), costing $5 and $10.\n"
        "Speed of light c = 2.998e8 m/s, fine structure alpha ≈ 1/137.\n\n"
        "| Name | Value | Share% |\n"
        "| :--- | :---: | ---: |\n"
        "| alpha_1 | 42 | 100% |\n"
        "| beta & gamma | 7 | 50% |\n"
    )
    res = dt.extract_latex_and_tables(md)
    assert res["display_equations"] == ["E = mc^2"]
    assert "a^2 + b^2 = c^2" in res["inline_equations"]
    assert r"\omega = 2\pi f" in res["inline_equations"]
    assert all("and" not in eq for eq in res["inline_equations"])
    assert len(res["tables"]) == 1
    tbl_tex = res["tables"][0]["latex"]
    assert r"\begin{tabular}{lcr}" in tbl_tex
    assert r"alpha\_1" in tbl_tex
    assert r"beta \& gamma" in tbl_tex
    assert r"100\%" in tbl_tex
    assert any(c["symbol"] == "c" and r"10^{8}" in c["latex"] for c in res["constants"])


def test_dev_realtime_client_ws_rfc6455_sse_and_jsonl(tmp_path: Path) -> None:
    # RFC 6455 section 1.3 test vector
    assert dt.compute_ws_accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="

    req, ws_key = dt.build_ws_handshake_request("ws://127.0.0.1:9000/stream?x=1", protocols=["json"])
    assert b"Upgrade: websocket\r\n" in req
    assert ws_key.encode("ascii") in req
    with pytest.raises(ValueError, match="CRLF"):
        dt.build_ws_handshake_request("ws://127.0.0.1/s", headers={"X-Bad": "a\r\nInjected: 1"})

    # 7-bit, 16-bit, and unmasked/masked roundtrip
    client = dt.DevRealtimeClient("ws://127.0.0.1:9000/ws", headers={"Authorization": "Bearer secret-tok"})
    assert client.summary()["headers"]["Authorization"] == "[REDACTED]"

    wire_small = client.send_ws_frame("hello world", masked=True)
    frame_s, tail = client.receive_ws_frame(wire_small, require_masked=True)
    assert frame_s.text == "hello world" and frame_s.masked is True and tail == b""

    big_payload = "A" * 300
    wire_16 = dt.encode_ws_frame(big_payload, masked=False)
    assert wire_16[1] == 126
    frame_16, _ = dt.decode_ws_frame(wire_16, require_masked=False)
    assert frame_16.text == big_payload

    # >64KB payload uses 64-bit extended length (127)
    huge_payload = b"B" * 70000
    wire_64 = dt.encode_ws_frame(huge_payload, opcode=dt.WS_OPCODE_BINARY, masked=True)
    assert (wire_64[1] & 0x7F) == 127
    frame_64, _ = dt.decode_ws_frame(wire_64)
    assert frame_64.payload == huge_payload

    # Close code + control frame bounds
    close_wire = dt.encode_ws_frame(struct.pack("!H", 1000) + b"bye", opcode=dt.WS_OPCODE_CLOSE, masked=False)
    close_frame, _ = dt.decode_ws_frame(close_wire)
    assert close_frame.close_code == 1000
    with pytest.raises(ValueError, match="<= 125"):
        dt.encode_ws_frame(b"x" * 126, opcode=dt.WS_OPCODE_PING)

    # SSE incremental parser (BOM + comment + multi-line data + id + retry)
    evs1 = client.feed_sse("\ufeff: keepalive\r\nevent: tick\r\nid: 42\r\nretry: 1500\r\ndata: line1\r\n")
    assert evs1 == []
    evs2 = client.feed_sse("data: line2\r\n\r\n")
    assert len(evs2) == 1
    assert evs2[0].event == "tick"
    assert evs2[0].data == "line1\nline2"
    assert evs2[0].id == "42"
    assert evs2[0].retry == 1500

    # JSONL save/load roundtrip
    jsonl_file = tmp_path / "rt.jsonl"
    client.save_jsonl(str(jsonl_file))
    rows = dt.DevRealtimeClient.load_jsonl(str(jsonl_file))
    assert len(rows) == 3
    assert "secret-tok" not in jsonl_file.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# tools/xeno_mod_sdk.py (#200)
# ---------------------------------------------------------------------------


def test_xeno_mod_sdk_scaffold_validate_fuzz_and_cli(tmp_path: Path) -> None:
    out_dir = tmp_path / "mods"
    scaf = mod_sdk.scaffold_module("focus_helper", str(out_dir), description="Helper module")
    assert scaf["ok"] is True
    mod_path = scaf["path"]
    assert os.path.basename(mod_path) == "mod_focus_helper.py"

    val = mod_sdk.validate_module(mod_path, strict=True)
    assert val["ok"] is True
    assert val["hooks"] == ["on_document", "on_url"]

    fuz = mod_sdk.fuzz_module(mod_path, iterations=25, seed=123)
    assert fuz["ok"] is True
    assert fuz["failures"] == []

    # Dangerous module rejected statically without executing
    bad_mod = out_dir / "mod_evil.py"
    bad_mod.write_text(
        'import subprocess\nXENO_MODULE = {"id": "evil", "name": "E", "version": "1", "description": "x", "enabled": True}\n'
        "def on_url(url):\n    eval(url)\n    return url\n",
        encoding="utf-8",
    )
    bad_val = mod_sdk.validate_module(str(bad_mod))
    assert bad_val["ok"] is False
    assert "banned_import:subprocess" in bad_val["errors"]
    assert "banned_call:eval" in bad_val["errors"]
    bad_fuzz = mod_sdk.fuzz_module(str(bad_mod))
    assert bad_fuzz["ok"] is False

    # CLI --json smoke check (and validates existing bundled mod_arxiv_companion.py)
    script = str(REPO_ROOT / "tools" / "xeno_mod_sdk.py")
    proc = subprocess.run(
        [sys.executable, script, "validate", str(REPO_ROOT / "modules" / "mod_arxiv_companion.py"), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    cli_res: Dict[str, Any] = json.loads(proc.stdout)
    assert cli_res["ok"] is True
    assert cli_res["module_id"] == "research-companion"

    proc_fuzz = subprocess.run(
        [sys.executable, script, "fuzz", mod_path, "--iterations", "15", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_fuzz.returncode == 0, proc_fuzz.stderr
    assert json.loads(proc_fuzz.stdout)["ok"] is True
