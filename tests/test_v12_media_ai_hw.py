"""Comprehensive pytest suite for XENO-Browser v12.0.0 media, AI, archives, proxy, HW/OS probes & XVM prefetch."""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import math
import re
import socket
import struct
import sys
import threading
import wave
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import List, Tuple

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import xeno_hw_os_v12 as hw
import xeno_media_ai_v12 as ma
from xvm_mmap_vault import RECORD_MAGIC, XVMMmapVault


# ---------------------------------------------------------------------------
# Helpers: independent GIF89a LZW decoder & sine wave generator
# ---------------------------------------------------------------------------

def _make_sine_pcm16(freq_hz: float, duration_s: float, sample_rate: int = 48000, amplitude: float = 0.25) -> bytes:
    n = int(round(duration_s * sample_rate))
    amp = amplitude * 32767.0
    samples = [max(-32768, min(32767, int(round(math.sin(2.0 * math.pi * freq_hz * i / sample_rate) * amp)))) for i in range(n)]
    return struct.pack(f"<{n}h", *samples)


def _decode_gif89a_frames(data: bytes) -> Tuple[int, int, List[List[Tuple[int, int, int]]]]:
    """Minimal independent GIF89a parser + LSB-first LZW decoder for roundtrip validation."""
    assert data[:6] == b"GIF89a"
    assert data[-1:] == b";"
    w, h, packed, _bg, _ar = struct.unpack_from("<HHBBB", data, 6)
    pos = 13
    gct: List[Tuple[int, int, int]] = []
    if packed & 0x80:
        gct_size = 1 << ((packed & 0x07) + 1)
        for _ in range(gct_size):
            gct.append((data[pos], data[pos + 1], data[pos + 2]))
            pos += 3
    frames: List[List[Tuple[int, int, int]]] = []
    while pos < len(data):
        intro = data[pos]
        pos += 1
        if intro == 0x3B:
            break
        if intro == 0x21:  # Extension
            pos += 1  # label
            while True:
                blk_len = data[pos]
                pos += 1
                if blk_len == 0:
                    break
                pos += blk_len
            continue
        if intro == 0x2C:  # Image descriptor
            _lx, _ty, iw, ih, _lp = struct.unpack_from("<HHHHB", data, pos)
            pos += 9
            min_code_size = data[pos]
            pos += 1
            raw_lzw = bytearray()
            while True:
                blk_len = data[pos]
                pos += 1
                if blk_len == 0:
                    break
                raw_lzw.extend(data[pos : pos + blk_len])
                pos += blk_len
            # LZW decode
            clear_code = 1 << min_code_size
            eoi_code = clear_code + 1
            code_size = min_code_size + 1
            bit_pos = 0
            bit_total = len(raw_lzw) * 8

            def _read_bits(nbits: int) -> int:
                nonlocal bit_pos
                val = 0
                for b in range(nbits):
                    if bit_pos >= bit_total:
                        return eoi_code
                    byte_i = bit_pos >> 3
                    bit_i = bit_pos & 7
                    if raw_lzw[byte_i] & (1 << bit_i):
                        val |= 1 << b
                    bit_pos += 1
                return val

            table: List[List[int]] = [[i] for i in range(clear_code)] + [[], []]
            out_idx: List[int] = []
            prev: List[int] | None = None
            while True:
                code = _read_bits(code_size)
                if code == clear_code:
                    table = [[i] for i in range(clear_code)] + [[], []]
                    code_size = min_code_size + 1
                    prev = None
                    continue
                if code == eoi_code:
                    break
                if code < len(table):
                    entry = list(table[code])
                elif code == len(table) and prev is not None:
                    entry = prev + [prev[0]]
                else:
                    raise AssertionError(f"Corrupt LZW code {code}")
                out_idx.extend(entry)
                if prev is not None and len(table) < 4096:
                    table.append(prev + [entry[0]])
                    if len(table) == (1 << code_size) and code_size < 12:
                        code_size += 1
                prev = entry
            assert len(out_idx) == iw * ih
            frames.append([gct[idx] for idx in out_idx])
    return w, h, frames


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _build_icc_header(*, profile_size: int = 512, color_space: bytes = b"RGB ", intent: int = 1) -> bytes:
    hdr = bytearray(128)
    struct.pack_into(">I", hdr, 0, profile_size)
    hdr[4:8] = b"XENO"
    hdr[8] = 4
    hdr[9] = 0x30  # 4.3.0
    hdr[12:16] = b"mntr"
    hdr[16:20] = color_space
    hdr[20:24] = b"XYZ "
    struct.pack_into(">6H", hdr, 24, 2027, 1, 2, 12, 30, 0)
    hdr[36:40] = b"acsp"
    hdr[40:44] = b"MSFT"
    struct.pack_into(">I", hdr, 64, intent)
    struct.pack_into(">3i", hdr, 68, int(0.9642 * 65536), int(1.0 * 65536), int(0.8249 * 65536))
    hdr[80:84] = b"XENO"
    return bytes(hdr)


# ---------------------------------------------------------------------------
# #116 PDF Writer
# ---------------------------------------------------------------------------

def test_render_xl_boxes_to_pdf_multipage_and_valid_xref() -> None:
    pages = [
        [
            {"x": 40, "y": 40, "w": 520, "h": 30, "text": "Title (Page 1) \\ Café", "kind": "heading", "bg_color": "#EEF2FF", "border_color": (0.1, 0.2, 0.8)},
            {"x": 40, "y": 90, "w": 520, "h": 40, "text": "Line A\nLine B", "font_size": 12},
        ],
        [
            {"x": 40, "y": 50, "w": 300, "h": 24, "text": "Unicode 日本語 test"},
        ],
    ]
    pdf = ma.render_xl_boxes_to_pdf(pages, title="XENO Report (v12)")
    assert pdf.startswith(b"%PDF-1.4\n")
    assert pdf.rstrip().endswith(b"%%EOF")

    m = re.search(rb"startxref\n(\d+)\n%%EOF\s*$", pdf)
    assert m is not None
    xref_off = int(m.group(1))
    assert pdf[xref_off : xref_off + 5] == b"xref\n"

    xref_block = pdf[xref_off:].decode("ascii")
    lines = xref_block.splitlines()
    assert lines[0] == "xref"
    first_id, count = map(int, lines[1].split())
    assert first_id == 0
    assert count >= 6
    assert lines[2].startswith("0000000000 65535 f")
    for obj_id in range(1, count):
        entry_line = lines[2 + obj_id]
        off = int(entry_line[:10])
        assert entry_line[17:18] == "n"
        assert pdf[off : off + len(f"{obj_id} 0 obj\n")] == f"{obj_id} 0 obj\n".encode("ascii")
    assert b"/Count 2" in pdf

    empty_pdf = ma.render_xl_boxes_to_pdf([])
    assert empty_pdf.startswith(b"%PDF-1.4\n")
    assert b"/Count 1" in empty_pdf


# ---------------------------------------------------------------------------
# #142 LocalPageQA
# ---------------------------------------------------------------------------

def test_local_page_qa_citations_ssrf_and_hook() -> None:
    doc = (
        "XENO-Browser uses an append-only XVM2 vault with CRC32C checksums. "
        "Zero-copy memoryview slices keep RAM usage below 150 MB even with many tabs. "
        "Local Q&A provides exact citation character offsets into source documents."
    )
    qa = ma.LocalPageQA()
    assert qa.index_document("d1", doc, title="Architecture", url="https://xeno.local/arch") >= 1
    res = qa.ask("How does the vault ensure checksum integrity?")
    assert res["grounded"] is True
    assert res["mode"] == "extractive"
    assert res["citations"]
    cit = res["citations"][0]
    assert doc[cit["start"] : cit["end"]] == cit["quote"]
    assert "CRC32C" in cit["quote"]

    # SSRF guard rejects non-loopback endpoint
    with pytest.raises(ValueError):
        ma.LocalPageQA(endpoint_url="http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValueError):
        ma.LocalPageQA(endpoint_url="https://example.com/llm")

    # Local LLM hook override
    qa_hook = ma.LocalPageQA(llm_hook=lambda q, cits: f"Grounded({len(cits)}): {q}")
    qa_hook.index_document("d1", doc)
    hres = qa_hook.ask("CRC32C vault")
    assert hres["mode"] == "llm-hook"
    assert hres["answer"].startswith("Grounded(")

    # Loopback HTTP endpoint hook
    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            body = json.dumps({"answer": "Verified from loopback LLM."}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        qa_ep = ma.LocalPageQA(endpoint_url=f"http://127.0.0.1:{srv.server_address[1]}/qa")
        qa_ep.index_document("d1", doc)
        ep_res = qa_ep.ask("XVM2 CRC32C", use_endpoint=True)
        assert ep_res["mode"] == "local-llm-endpoint"
        assert ep_res["answer"] == "Verified from loopback LLM."
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# #144 OfflineTranslator
# ---------------------------------------------------------------------------

def test_offline_translator_multilang_and_hook() -> None:
    tr = ma.OfflineTranslator()
    assert tr.translate("Hello world, dark mode", "fr")["text"] == "Bonjour monde, mode sombre"
    assert tr.translate("Open settings", "de")["text"] == "Einstellungen öffnen"
    assert tr.translate("Privacy shield", "es")["text"] == "Escudo de privacidad"
    ar_res = tr.translate("Hello browser", "ar", source_lang="en")
    assert ar_res["rtl"] is True
    assert "مرحبا" in ar_res["text"]
    assert tr.detect_language("مرحبا بالعالم") == "ar"
    assert tr.detect_language("Bonjour, les paramètres du navigateur") == "fr"

    tr.add_glossary_entry("en", "fr", "zero-copy", "zéro-copie")
    assert "zéro-copie" in tr.translate("zero-copy", "fr", source_lang="en")["text"]

    hooked = ma.OfflineTranslator(model_hook=lambda txt, s, d: f"[{s}->{d}] {txt}")
    assert hooked.translate("Fast", "es", source_lang="en")["engine"] == "local-model-hook"

    with pytest.raises(ValueError):
        tr.translate("Hello", "xx")


# ---------------------------------------------------------------------------
# #145 LocalTtsEngine
# ---------------------------------------------------------------------------

def test_local_tts_engine_commands_and_fallback_wav() -> None:
    tts = ma.LocalTtsEngine()
    backends = tts.detect_backends()
    assert backends["preferred"] in {"piper", "espeak-ng", "espeak", "sapi", "fallback"}

    sapi_cmd = tts.build_command("Hello $(whoami)", backend="sapi", rate=1.2)
    assert sapi_cmd["shell"] is False
    assert sapi_cmd["env_vars"]["XENO_TTS_TEXT"] == "Hello $(whoami)"
    # User text must NOT be interpolated into PowerShell script command string
    assert "$(whoami)" not in " ".join(sapi_cmd["argv"])

    espeak_cmd = tts.build_command("Test", backend="espeak-ng", voice="en", output_path="out.wav")
    assert espeak_cmd["argv"][0] == "espeak-ng"
    assert "--" in espeak_cmd["argv"]

    piper_cmd = tts.build_command("Read aloud", backend="piper", voice="model.onnx")
    assert piper_cmd["stdin_text"] == "Read aloud"

    with pytest.raises(ValueError):
        tts.build_command("Hi", backend="espeak", output_path="../escape.wav")

    wav_bytes = tts.synthesize_fallback_wav("Hello XENO")
    assert wav_bytes[:4] == b"RIFF"
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getnframes() > 1000


# ---------------------------------------------------------------------------
# #146 LocalWhisperBridge
# ---------------------------------------------------------------------------

def test_local_whisper_bridge_cli_and_parsers() -> None:
    wb = ma.LocalWhisperBridge()
    plan = wb.plan_transcription("audio.wav", "models/ggml-base.bin", language="fr", threads=4, output_format="vtt", extra_flags=["-nt"])
    assert plan["shell"] is False
    assert "-ovtt" in plan["argv"]
    assert "-nt" in plan["argv"]

    with pytest.raises(ValueError):
        wb.build_command("../secret.wav", "model.bin")
    with pytest.raises(ValueError):
        wb.build_command("a.wav", "model.bin", extra_flags=["--exec-evil"])
    with pytest.raises(ValueError):
        wb.build_command("a.wav", "model.bin", language="en;rm -rf /")

    srt = "1\n00:00:01,000 --> 00:00:03,500\nHello world\n\n2\n00:00:04,000 --> 00:00:06,250\nSecond line\n"
    srt_cues = wb.parse_transcript(srt)
    assert len(srt_cues) == 2
    assert srt_cues[0]["start_ms"] == 1000 and srt_cues[0]["end_ms"] == 3500

    vtt = "WEBVTT\n\nNOTE ignore me\n\n00:02.100 --> 00:05.400 align:start\nCaption text\n"
    vtt_cues = wb.parse_transcript(vtt)
    assert len(vtt_cues) == 1
    assert vtt_cues[0]["start_ms"] == 2100 and vtt_cues[0]["text"] == "Caption text"


# ---------------------------------------------------------------------------
# #150 analyze_multitab_synthesis
# ---------------------------------------------------------------------------

def test_analyze_multitab_synthesis() -> None:
    pages = [
        {"url": "https://a.example", "title": "Battery Study", "text": "Browser uses 120 MB memory and achieves fast startup."},
        {"url": "https://b.example", "title": "Battery Study Copy", "text": "Browser uses 120 MB memory and achieves fast startup."},
        {"url": "https://c.example", "title": "Critique", "text": "Browser does not use 240 MB memory and remains efficient."},
    ]
    res = ma.analyze_multitab_synthesis(pages)
    assert res["tab_count"] == 3
    consensus_terms = {c["term"] for c in res["consensus"]}
    assert {"browser", "memory"}.issubset(consensus_terms)
    kinds = {d["kind"] for d in res["divergence"]}
    assert "polarity" in kinds
    assert "numeric" in kinds
    assert len(res["redundant_pairs"]) >= 1


# ---------------------------------------------------------------------------
# #152 MediaLibraryStore
# ---------------------------------------------------------------------------

def test_media_library_store_persistence(tmp_path: Path) -> None:
    db = tmp_path / "media.json"
    store = ma.MediaLibraryStore(db)
    store.add_item("m1", "Documentary", "https://media.example/doc.mp4", duration_ms=120000, tags=["science"])
    store.set_resume_position("m1", 999999)
    assert store.get_resume_position("m1") == 120000
    store.create_playlist("Watch Later", ["m1"])

    reloaded = ma.MediaLibraryStore(db)
    assert reloaded.get_item("m1")["resume_ms"] == 120000
    assert reloaded.get_playlist("Watch Later") == ["m1"]
    assert len(reloaded.list_items(query="science")) == 1

    with pytest.raises(ValueError):
        reloaded.add_item("bad", "Evil", "javascript:alert(1)")
    assert reloaded.remove_item("m1") is True
    assert reloaded.get_playlist("Watch Later") == []


# ---------------------------------------------------------------------------
# #153 SponsorBlockClient
# ---------------------------------------------------------------------------

def test_sponsorblock_client_k_anonymity_and_skip() -> None:
    sb = ma.SponsorBlockClient()
    vid = "dQw4w9WgXcQ"
    assert sb.extract_video_id(f"https://www.youtube.com/watch?v={vid}&t=10s") == vid
    assert sb.extract_video_id(f"https://youtu.be/{vid}") == vid
    assert sb.extract_video_id(f"https://youtube.com/shorts/{vid}") == vid

    req = sb.build_lookup_url(f"https://youtu.be/{vid}", prefix_len=4)
    expected_prefix = hashlib.sha256(vid.encode("utf-8")).hexdigest()[:4]
    assert req["hash_prefix"] == expected_prefix
    assert vid not in req["url"]  # privacy k-anonymity: full ID never leaked in URL

    payload = [
        {"videoID": "otherVideo1", "segments": [{"segment": [1, 5], "category": "sponsor"}]},
        {"videoID": vid, "segments": [{"segment": [10.0, 25.0], "category": "sponsor"}, {"segment": [20.0, 30.0], "category": "selfpromo"}, {"segment": [50.0, 40.0], "category": "intro"}]},
    ]
    segs = sb.parse_segments_response(payload, video_id=vid)
    assert len(segs) == 2
    assert sb.compute_skipped_seconds(segs) == 20.0
    hit = sb.find_skip_range(12.5, segs)
    assert hit is not None and hit["skip_to"] == 25.0
    assert sb.find_skip_range(5.0, segs) is None


# ---------------------------------------------------------------------------
# #154 MiniAudioSidebarState
# ---------------------------------------------------------------------------

def test_mini_audio_sidebar_state(tmp_path: Path) -> None:
    p = tmp_path / "audio_state.json"
    st = ma.MiniAudioSidebarState(p)
    st.enqueue({"id": "t1", "title": "One", "duration_ms": 5000})
    st.enqueue({"id": "t2", "title": "Two", "duration_ms": 8000})
    assert st.play() is True
    assert st.next_track()["id"] == "t2"
    st.set_repeat("all")
    assert st.next_track()["id"] == "t1"
    st.set_volume(1.5)
    assert st.volume == 1.0
    st.set_rate(2.0)
    st.seek(2500)

    restored = ma.MiniAudioSidebarState(p)
    assert restored.current_track()["id"] == "t1"
    assert restored.position_ms == 2500
    assert restored.repeat == "all"
    assert restored.rate == 2.0


# ---------------------------------------------------------------------------
# #156 GIF89a LZW Encoder
# ---------------------------------------------------------------------------

def test_encode_gif89a_frames_real_lzw_roundtrip() -> None:
    w, h = 8, 6
    red, grn, blu, wht = (255, 0, 0), (0, 200, 0), (0, 0, 255), (255, 255, 255)
    f1 = [red if (x + y) % 2 == 0 else wht for y in range(h) for x in range(w)]
    f2 = [grn if x < w // 2 else blu for y in range(h) for x in range(w)]
    gif = ma.encode_gif89a_frames([f1, f2], w, h, delay_cs=12, loop=0)
    assert gif[:6] == b"GIF89a"
    assert b"NETSCAPE2.0" in gif
    dw, dh, decoded = _decode_gif89a_frames(gif)
    assert (dw, dh) == (w, h)
    assert len(decoded) == 2
    assert decoded[0] == f1
    assert decoded[1] == f2

    # Also validate raw RGB bytes path
    raw_f = bytes(c for px in f1 for c in px)
    gif_raw = ma.encode_gif89a_frames([raw_f], w, h)
    assert _decode_gif89a_frames(gif_raw)[2][0] == f1


# ---------------------------------------------------------------------------
# #157 Loudness LUFS & ReplayGain
# ---------------------------------------------------------------------------

def test_pcm16_loudness_lufs_and_replaygain() -> None:
    silence = b"\x00" * 48000
    s_stat = ma.measure_pcm16_loudness_lufs(silence, 48000)
    assert s_stat["is_silence"] is True
    assert ma.apply_replaygain_pcm16(silence, -14.0) == silence

    quiet_pcm = _make_sine_pcm16(1000.0, 1.0, sample_rate=48000, amplitude=0.05)
    q_stat = ma.measure_pcm16_loudness_lufs(quiet_pcm, 48000)
    assert -35.0 < q_stat["lufs"] < -20.0

    norm_pcm = ma.apply_replaygain_pcm16(quiet_pcm, target_lufs=-14.0, sample_rate=48000, peak_limit_db=-1.0)
    assert len(norm_pcm) == len(quiet_pcm)
    n_stat = ma.measure_pcm16_loudness_lufs(norm_pcm, 48000)
    assert abs(n_stat["lufs"] - (-14.0)) < 1.5
    assert n_stat["peak_dbfs"] <= -0.9


# ---------------------------------------------------------------------------
# #192 PluginSandboxRunner
# ---------------------------------------------------------------------------

def test_plugin_sandbox_runner_json_env_strip_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_name = "XENO_SYNTH_" + "TOK"
    secret_val = "tok_" + "987654321"
    monkeypatch.setenv(secret_name, secret_val)

    runner = ma.PluginSandboxRunner(timeout_s=3.0, allowed_env_keys=["XENO_ALLOWED_FLAG"])
    env = runner.build_sanitized_env({"XENO_ALLOWED_FLAG": "yes", secret_name: "nope"})
    assert secret_name not in env
    assert env["XENO_ALLOWED_FLAG"] == "yes"

    code = (
        "import json, os, sys; "
        "d = json.loads(sys.stdin.read()); "
        f"print(json.dumps({{'echo': d, 'leaked': {secret_name!r} in os.environ}}))"
    )
    res = runner.run_json([sys.executable, "-c", code], {"x": 42})
    assert res["ok"] is True
    assert res["result"] == {"echo": {"x": 42}, "leaked": False}

    t_res = runner.run_json([sys.executable, "-c", "import time; time.sleep(5)"], timeout_s=0.3)
    assert t_res["timed_out"] is True
    assert t_res["ok"] is False

    restricted = ma.PluginSandboxRunner(allowed_executables=["echo"])
    with pytest.raises(PermissionError):
        restricted.run_json([sys.executable, "-c", "print('{}')"])


# ---------------------------------------------------------------------------
# #340 ZIM Archive Reader & Builder
# ---------------------------------------------------------------------------

def test_zim_archive_roundtrip_and_xz() -> None:
    entries = [
        {"url": "index.html", "title": "Home", "content": "<h1>Welcome to XENO</h1>", "mime": "text/html"},
        {"url": "about.txt", "title": "About", "content": b"Offline encyclopedia", "mime": "text/plain"},
        {"url": "home", "title": "Home Redirect", "redirect_to": "index.html"},
    ]
    for compressed in (False, True):
        blob = ma.build_minimal_zim_bytes(entries, main_page_url="index.html", compressed=compressed)
        with ma.ZimArchiveReader(blob) as reader:
            assert reader.verify_checksum() is True
            assert reader.entry_count == 3
            assert reader.header["major_version"] == 6
            mp = reader.get_main_page()
            assert mp is not None and mp["content"] == b"<h1>Welcome to XENO</h1>"
            assert reader.get_content("home") == b"<h1>Welcome to XENO</h1>"
            assert reader.get_content("about.txt") == b"Offline encyclopedia"
            hits = reader.search_titles("about")
            assert len(hits) == 1 and hits[0]["url"] == "about.txt"

    with pytest.raises(ValueError):
        ma.ZimArchiveReader(b"NOPE" + b"\x00" * 100)
    with pytest.raises(ValueError):
        ma.ZimArchiveReader(b"ZIM\x04short")


# ---------------------------------------------------------------------------
# #364 VoiceCommandRouter & #373 DictationEngine
# ---------------------------------------------------------------------------

def test_voice_command_router_and_dictation() -> None:
    router = ma.VoiceCommandRouter()
    assert router.match("Open new tab")["intent"] == "new_tab"
    assert router.match("nouvel onglet")["intent"] == "new_tab"
    assert router.match("ferme l'onglet")["intent"] == "close_tab"
    assert router.match("va sur example.com")["args"]["target"] == "example.com"
    assert router.match("recherche météo paris")["args"]["query"] == "meteo paris"
    assert router.match("mode sombre")["intent"] == "dark_mode"
    assert router.match("blabla inconnu")["matched"] is False

    dictation = ma.DictationEngine()
    out = dictation.process("hello comma world period new line how are you question mark")
    assert out == "Hello, world.\nHow are you?"
    fr = dictation.process("bonjour virgule test oops undo that point")
    assert fr == "Bonjour, test."


# ---------------------------------------------------------------------------
# #378 VoiceMemoStore
# ---------------------------------------------------------------------------

def test_voice_memo_store_xaud_wav_and_guards(tmp_path: Path) -> None:
    store = ma.VoiceMemoStore(tmp_path / "memos")
    audio = b"RIFFfakewavdata123456"
    m_xaud = store.save_memo(audio, "https://Example.COM:443/article?x=1", fmt="xaud", title="Note 1", memo_id="memo_01")
    assert m_xaud["origin"] == "https://example.com"
    assert store.read_audio("memo_01") == audio

    m_wav = store.save_memo(audio, "http://127.0.0.1:8080/page", fmt="wav", memo_id="memo_02")
    assert m_wav["format"] == "wav"
    assert store.read_audio("memo_02") == audio
    assert len(store.list_memos(origin="https://example.com")) == 1
    assert store.delete_memo("memo_01") is True

    with pytest.raises(ValueError):
        store.save_memo(audio, "https://example.com", memo_id="../escape")
    with pytest.raises(ValueError):
        store.save_memo(audio, "javascript:alert(1)")


# ---------------------------------------------------------------------------
# #385 LightweightChatClient (IRC + Matrix)
# ---------------------------------------------------------------------------

def test_lightweight_chat_client_irc_and_matrix() -> None:
    msg = ma.LightweightChatClient.format_irc_message(
        "PRIVMSG", "#xeno", "Hello world!", prefix="alice!u@h", tags={"time": "2027-01-02T12:00:00Z"}
    )
    assert msg.endswith("\r\n")
    parsed = ma.LightweightChatClient.parse_irc_line(msg)
    assert parsed["command"] == "PRIVMSG"
    assert parsed["nick"] == "alice"
    assert parsed["params"] == ["#xeno", "Hello world!"]
    assert parsed["tags"]["time"] == "2027-01-02T12:00:00Z"

    with pytest.raises(ValueError):
        ma.LightweightChatClient.format_irc_privmsg("#xeno", "evil\r\nQUIT :pwn")

    sync = {
        "next_batch": "s123",
        "rooms": {
            "join": {
                "!r1:example.org": {
                    "timeline": {
                        "events": [
                            {
                                "event_id": "$e1",
                                "type": "m.room.message",
                                "sender": "@alice:example.org",
                                "origin_server_ts": 1700000000,
                                "content": {"msgtype": "m.text", "body": "Hi Matrix"},
                            }
                        ]
                    }
                }
            },
            "invite": {"!r2:example.org": {}},
        },
    }
    parsed_mx = ma.LightweightChatClient.parse_matrix_sync(json.dumps(sync))
    assert parsed_mx["next_batch"] == "s123"
    assert parsed_mx["joined_rooms"] == ["!r1:example.org"]
    assert parsed_mx["invited_rooms"] == ["!r2:example.org"]
    assert parsed_mx["messages"][0]["body"] == "Hi Matrix"


# ---------------------------------------------------------------------------
# #391 LocalDevProxyServer (SOCKS5 + HTTP CONNECT live loopback)
# ---------------------------------------------------------------------------

def test_local_dev_proxy_socks5_and_http_connect() -> None:
    # Start local echo TCP server
    echo_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    echo_srv.bind(("127.0.0.1", 0))
    echo_srv.listen(8)
    echo_port = int(echo_srv.getsockname()[1])
    stop_echo = threading.Event()

    def _echo_loop() -> None:
        echo_srv.settimeout(0.2)
        while not stop_echo.is_set():
            try:
                c, _ = echo_srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                data = c.recv(4096)
                if data:
                    c.sendall(b"ECHO:" + data)
            finally:
                c.close()

    echo_t = threading.Thread(target=_echo_loop, daemon=True)
    echo_t.start()

    try:
        with ma.LocalDevProxyServer(allow_loopback_targets=True) as proxy:
            proxy.add_rule("blocked.test", "block")
            proxy.add_rule("*.redir.test", f"redirect:127.0.0.1:{echo_port}")

            # 1. HTTP CONNECT allowed (redirected domain)
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=3.0) as s:
                s.sendall(b"CONNECT app.redir.test:443 HTTP/1.1\r\nHost: app.redir.test:443\r\n\r\n")
                resp = s.recv(1024)
                assert b"200 Connection Established" in resp
                s.sendall(b"ping-http")
                assert s.recv(1024) == b"ECHO:ping-http"

            # 2. HTTP CONNECT blocked
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=3.0) as s:
                s.sendall(b"CONNECT blocked.test:443 HTTP/1.1\r\nHost: blocked.test:443\r\n\r\n")
                assert b"403 Forbidden" in s.recv(1024)

            # 3. SOCKS5 IPv4 CONNECT
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=3.0) as s:
                s.sendall(b"\x05\x01\x00")
                assert s.recv(2) == b"\x05\x00"
                req = b"\x05\x01\x00\x01" + socket.inet_aton("127.0.0.1") + struct.pack("!H", echo_port)
                s.sendall(req)
                reply = s.recv(10)
                assert reply[:2] == b"\x05\x00"
                s.sendall(b"ping-socks5")
                assert s.recv(1024) == b"ECHO:ping-socks5"

            # 4. SOCKS5 domain blocked
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=3.0) as s:
                s.sendall(b"\x05\x01\x00")
                assert s.recv(2) == b"\x05\x00"
                dom = b"blocked.test"
                s.sendall(b"\x05\x01\x00\x03" + bytes([len(dom)]) + dom + struct.pack("!H", 443))
                reply = s.recv(10)
                assert reply[:2] == b"\x05\x02"

            stats = proxy.stats()
            assert stats["socks5_connections"] == 2
            assert stats["http_connect_connections"] == 2
            assert stats["blocked"] == 2

        with pytest.raises(ValueError):
            ma.LocalDevProxyServer(host="0.0.0.0")
    finally:
        stop_echo.set()
        echo_srv.close()
        echo_t.join(timeout=2.0)


# ---------------------------------------------------------------------------
# xeno_hw_os_v12 tests (#162, #180, #195, #303, #304, #305, #349, #352, #355, #356, #360, #361, #371, #374)
# ---------------------------------------------------------------------------

def test_theme_accent_and_solar() -> None:
    assert hw.parse_dwm_color(0xFF0078D4, is_abgr=False) == "#0078D4"
    assert hw.parse_dwm_color(0xFFD47800, is_abgr=True) == "#0078D4"
    accent = hw.get_windows_accent_and_theme()
    assert re.match(r"^#[0-9A-F]{6}$", accent["accent_hex"])
    assert accent["theme"] in {"light", "dark"}

    noon_paris = datetime.datetime(2027, 6, 21, 12, 0, tzinfo=datetime.timezone.utc)
    midnight_paris = datetime.datetime(2027, 12, 21, 0, 0, tzinfo=datetime.timezone.utc)
    day = hw.compute_solar_theme(48.8566, 2.3522, noon_paris)
    night = hw.compute_solar_theme(48.8566, 2.3522, midnight_paris)
    assert day["theme"] == "light" and day["elevation_deg"] > 50.0
    assert night["theme"] == "dark" and night["elevation_deg"] < -30.0


def test_monitor_topology_store(tmp_path: Path) -> None:
    store = hw.MonitorTopologyStore(tmp_path / "topo.json")
    mons = [
        {"id": "M1", "x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 1.0, "primary": True},
        {"id": "M2", "x": 1920, "y": 0, "width": 2560, "height": 1440, "scale": 1.25, "primary": False},
    ]
    sig = store.save_geometry(mons, {"x": 100, "y": 100, "width": 1200, "height": 800, "maximized": False})
    assert sig == hw.compute_topology_signature(list(reversed(mons)))
    restored = store.restore_geometry(mons)
    assert restored is not None and restored["width"] == 1200

    # Offscreen window gets clamped onto primary monitor
    store.save_geometry(mons, {"x": 99999, "y": 99999, "width": 1000, "height": 700})
    clamped = store.restore_geometry(mons, clamp_to_visible=True)
    assert clamped is not None and clamped["x"] == 0 and clamped["y"] == 0


def test_passkey_metadata_tpm_hello_and_fido2(tmp_path: Path) -> None:
    wa = hw.probe_webauthn_and_passkeys()
    assert isinstance(wa["available"], bool)

    pstore = hw.PasskeyMetadataStore(tmp_path / "passkeys.json")
    rec = pstore.register("example.com", "cred_abc", user_handle=b"uid-1", transports=["internal"])
    assert rec["rp_id"] == "example.com"
    assert pstore.record_assertion("cred_abc", new_sign_count=5)["sign_count"] == 5
    with pytest.raises(ValueError):
        pstore.record_assertion("cred_abc", new_sign_count=2)
    with pytest.raises(ValueError):
        pstore.register("example.com", "cred_bad", extra_metadata={"private_" + "key": "nope"})

    tpm = hw.probe_tpm2_cng()
    assert isinstance(tpm["available"], bool)

    hello = hw.prompt_windows_hello_unlock("Unlock vault", allow_ui=False)
    assert hello["status"] == "headless_fallback" and hello["unlocked"] is False

    salt1 = hashlib.sha256(b"salt-one").digest()
    salt2 = hashlib.sha256(b"salt-two").digest()
    req = hw.build_fido2_hmac_secret_request("xeno.local", b"\x01\x02\x03", salt1, salt2)
    assert req["extensions"]["hmac-secret"] is True

    out1 = bytes(range(32))
    out2 = bytes(range(32, 64))
    parsed = hw.parse_fido2_hmac_secret_response(
        {"clientExtensionResults": {"hmacGetSecret": {"output1": _b64u(out1), "output2": _b64u(out2)}}}
    )
    assert parsed["output1"] == out1 and parsed["output2"] == out2

    parsed_raw = hw.parse_fido2_hmac_secret_response({"extensions": {"hmac-secret": out1 + out2}})
    assert parsed_raw["output1"] == out1 and parsed_raw["output2"] == out2

    with pytest.raises(ValueError):
        hw.build_fido2_hmac_secret_request("xeno.local", b"\x01", b"short")


def test_hugepages_refresh_icc_color_and_energy() -> None:
    hp = hw.allocate_hugepage_buffer_info(3 * 1024 * 1024)
    assert hp["aligned_size_bytes"] >= hp["requested_bytes"]
    assert hp["allocated"] is False

    rates = hw.detect_monitor_refresh_rates()
    assert len(rates) >= 1 and rates[0]["refresh_hz"] >= 1

    icc = _build_icc_header(profile_size=640, color_space=b"RGB ", intent=1)
    hdr = hw.parse_icc_profile_header(icc)
    assert hdr["profile_size"] == 640
    assert hdr["version"] == "4.3.0"
    assert hdr["color_space"] == "RGB"
    assert hdr["rendering_intent"] == "relative_colorimetric"
    with pytest.raises(ValueError):
        hw.parse_icc_profile_header(b"bad")

    assert hw.convert_color_space_rgb((255, 255, 255), "display_p3") == (255, 255, 255)
    p3_red = hw.convert_color_space_rgb((255, 0, 0), "display_p3", source_profile="srgb")
    assert p3_red[0] > p3_red[1] and p3_red[0] > 200
    rt = hw.convert_color_space_rgb(p3_red, "srgb", source_profile="display_p3")
    assert max(abs(a - b) for a, b in zip(rt, (255, 0, 0))) <= 4

    energy = hw.measure_process_energy_estimate(500.0, 2000.0, wakeups=100)
    assert energy["energy_mj"] > 0.0
    assert energy["cpu_utilization"] == pytest.approx(0.25, abs=0.001)


def test_lazy_dll_ink_xinput_and_subtitle_overlay() -> None:
    loader = hw.LazyDllLoader(["kernel32.dll"])
    assert loader.is_loaded("kernel32.dll") is False
    with pytest.raises(PermissionError):
        loader.load("evil.dll")
    with pytest.raises(ValueError):
        hw.LazyDllLoader(["../bad.dll"])
    if sys.platform == "win32":
        assert loader.load("kernel32.dll") is not None
        assert loader.is_loaded("kernel32.dll") is True

    canvas = hw.InkStrokeCanvas()
    canvas.begin_stroke(color="#FF3366", width=3.0, tool="marker")
    canvas.add_point(10, 20, pressure=0.2, tilt_x=15.0)
    canvas.add_point(50, 80, pressure=0.9, tilt_x=-10.0)
    canvas.end_stroke()
    svg = canvas.to_svg(200, 150, title='<script>alert("xss")</script>')
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg
    assert 'stroke="#FF3366"' in svg
    with pytest.raises(ValueError):
        canvas.begin_stroke(color="url(javascript:alert(1))")

    gp = hw.XInputGamepadController()
    assert isinstance(gp.probe()["available"], bool)
    acts = gp.map_state_to_actions(
        gp.A | gp.RIGHT_SHOULDER,
        right_trigger=200,
        thumb_ly=20000,
        thumb_rx=100,  # inside deadzone
    )
    names = {a["action"] for a in acts}
    assert {"activate", "next_tab", "zoom_in", "smooth_scroll"}.issubset(names)
    assert "cursor_move" not in names

    ov = hw.SubtitleOverlayController()
    ov.set_style(font_size_px=40, position="top", max_chars_per_line=24)
    count = ov.load_text("WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n<b>Hello</b> accessibility overlay test\n")
    assert count == 1
    out = ov.format_overlay(2000)
    assert out["active"] is True
    assert "<b>" not in out["html"]
    assert "&lt;b&gt;Hello&lt;/b&gt;" in out["html"]
    assert "font-size:40px" in out["html"]
    assert ov.format_overlay(5000)["active"] is False


# ---------------------------------------------------------------------------
# xvm_mmap_vault.py #350 prefetch_keys & preserved v11 APIs
# ---------------------------------------------------------------------------

def test_xvm_mmap_vault_prefetch_and_api_preservation(tmp_path: Path) -> None:
    vault_path = tmp_path / "vault.mmap"
    vault = XVMMmapVault(str(vault_path))
    try:
        keys = []
        for i in range(5):
            raw = json.dumps({"idx": i, "payload": "Z" * 1024}).encode("utf-8")
            comp = zlib.compress(raw)
            sha = hashlib.sha256(raw).hexdigest()
            url = f"https://example.com/page/{i}"
            vault.put_raw(url, comp, len(raw), sha)
            keys.append(url)

        # Verify XVM2 magic on disk
        assert vault_path.read_bytes()[:4] == RECORD_MAGIC

        # Empty prefetch is safe no-op
        assert vault.prefetch_keys([])["method"] == "noop"

        # Real prefetch on present + missing keys
        res = vault.prefetch_keys(keys + ["https://missing.example/404", keys[0]])
        assert res["requested"] == 6
        assert res["found"] == 5
        assert res["missing"] == 1
        assert res["method"] in {"win32_prefetch_virtual_memory", "posix_fadvise", "fallback"}

        # Ensure prefetch did NOT leak any buffer export: put_raw/close must succeed cleanly
        extra = b'{"extra": true}'
        vault.put_raw("https://example.com/extra", zlib.compress(extra), len(extra), hashlib.sha256(extra).hexdigest())

        # BufferError guard on active get_view slice must remain intact
        view = vault.get_view(keys[0])
        assert view is not None
        with pytest.raises(BufferError):
            vault.close()
        vault.release_view(view)
        assert vault.stats()["active_views"] == 0
    finally:
        vault.close()
