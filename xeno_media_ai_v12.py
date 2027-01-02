#!/usr/bin/env python3
"""XENO-Browser v12.0.0 Media, Local AI, Offline Archives & Network Proxy Engines.

Pure stdlib, headless-safe, zero external dependencies:
  - #116 render_xl_boxes_to_pdf
  - #142 LocalPageQA
  - #144 OfflineTranslator
  - #145 LocalTtsEngine
  - #146 LocalWhisperBridge
  - #150 analyze_multitab_synthesis
  - #152 MediaLibraryStore
  - #153 SponsorBlockClient
  - #154 MiniAudioSidebarState
  - #156 encode_gif89a_frames
  - #157 measure_pcm16_loudness_lufs / apply_replaygain_pcm16
  - #192 PluginSandboxRunner
  - #340 ZimArchiveReader / build_minimal_zim_bytes
  - #364 VoiceCommandRouter
  - #373 DictationEngine
  - #378 VoiceMemoStore
  - #385 LightweightChatClient
  - #391 LocalDevProxyServer
"""

from __future__ import annotations

import collections
import dataclasses
import fnmatch
import hashlib
import io
import ipaddress
import json
import lzma
import math
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

if sys.platform != "win32":
    import resource as _posix_resource
else:
    _posix_resource = None

__all__ = [
    "render_xl_boxes_to_pdf",
    "LocalPageQA",
    "OfflineTranslator",
    "LocalTtsEngine",
    "LocalWhisperBridge",
    "analyze_multitab_synthesis",
    "MediaLibraryStore",
    "SponsorBlockClient",
    "MiniAudioSidebarState",
    "encode_gif89a_frames",
    "measure_pcm16_loudness_lufs",
    "apply_replaygain_pcm16",
    "PluginSandboxRunner",
    "ZimArchiveReader",
    "build_minimal_zim_bytes",
    "VoiceCommandRouter",
    "DictationEngine",
    "VoiceMemoStore",
    "LightweightChatClient",
    "LocalDevProxyServer",
]

_WORD_RE = re.compile(r"[a-zA-Z0-9\u00C0-\u024F\u0600-\u06FF]+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟])\s+|\n+")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_MEMO_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_WHISPER_LANG_RE = re.compile(r"^(?:auto|[a-z]{2,3}(?:-[A-Z]{2})?)$")

_STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from", "has", "have",
    "in", "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "were",
    "will", "with", "what", "when", "where", "which", "who", "how", "why", "does", "do",
    "can", "could", "would", "should", "not", "no", "we", "you", "they", "he", "she",
    "le", "la", "les", "un", "une", "des", "de", "du", "et", "est", "en", "dans", "pour",
    "que", "qui", "sur", "avec", "par", "pas", "plus", "ce", "cette", "ces", "au", "aux",
}

_LOOPBACK_HOSTS: Set[str] = {"127.0.0.1", "localhost", "::1"}
_SAFE_ENV_KEYS_DEFAULT: Set[str] = {"LANG", "LC_ALL", "TZ"}
_ALLOWED_WHISPER_FLAGS: Set[str] = {
    "-nt", "--no-timestamps", "-otxt", "-osrt", "-ovtt", "-oj", "-np", "--no-prints",
    "-tr", "--translate", "-ml", "-sow", "--split-on-word",
}


def _atomic_write_json(path: str | Path, data: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".xeno_tmp_", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _validate_loopback_http_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Only http/https URLs are allowed, got {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise ValueError("URL userinfo is not allowed")
    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        try:
            ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError(f"Non-loopback host rejected by SSRF guard: {host!r}") from exc
        if not ip.is_loopback:
            raise ValueError(f"Non-loopback IP rejected by SSRF guard: {host!r}")
    return url


def _validate_origin_url(origin: str) -> str:
    if not isinstance(origin, str) or not origin or _CTRL_RE.search(origin):
        raise ValueError("Invalid origin URL")
    parsed = urllib.parse.urlparse(origin.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Origin scheme must be http/https, got {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise ValueError("Origin URL must not include credentials")
    if not parsed.hostname:
        raise ValueError("Origin URL must include a hostname")
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = parsed.port
    default_port = 80 if parsed.scheme == "http" else 443
    if port is not None and port != default_port:
        return f"{parsed.scheme}://{host}:{port}"
    return f"{parsed.scheme}://{host}"


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _tokenize_content(text: str) -> List[str]:
    out: List[str] = []
    for m in _WORD_RE.finditer(text.lower()):
        tok = m.group(0)
        if len(tok) >= 2 and tok not in _STOPWORDS:
            out.append(tok)
    return out


def _normalize_rgb_float(color: Any, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    if color is None:
        return default
    if isinstance(color, str):
        s = color.strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            try:
                return (
                    int(s[0:2], 16) / 255.0,
                    int(s[2:4], 16) / 255.0,
                    int(s[4:6], 16) / 255.0,
                )
            except ValueError:
                return default
        return default
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        vals = [float(color[0]), float(color[1]), float(color[2])]
        if any(v > 1.0 for v in vals):
            vals = [v / 255.0 for v in vals]
        return (
            max(0.0, min(1.0, vals[0])),
            max(0.0, min(1.0, vals[1])),
            max(0.0, min(1.0, vals[2])),
        )
    return default


def _pdf_escape_string(text: str) -> bytes:
    """Escape text as a PDF 1.4 literal string (Latin-1/WinAnsi safe, UTF-16BE fallback)."""
    clean = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    try:
        raw = clean.encode("latin-1")
    except UnicodeEncodeError:
        raw = b"\xfe\xff" + clean.encode("utf-16-be")
    out = bytearray(b"(")
    for b in raw:
        if b in (0x28, 0x29, 0x5C):  # (, ), \
            out.append(0x5C)
        out.append(b)
    out.append(0x29)
    return bytes(out)


# ===========================================================================
# #116 render_xl_boxes_to_pdf
# ===========================================================================

def _normalize_pdf_pages(pages_or_boxes: Any) -> List[Dict[str, Any]]:
    default_w, default_h = 612.0, 792.0
    if pages_or_boxes is None:
        return [{"width": default_w, "height": default_h, "boxes": []}]
    if isinstance(pages_or_boxes, Mapping):
        if "pages" in pages_or_boxes and isinstance(pages_or_boxes["pages"], Sequence):
            return _normalize_pdf_pages(pages_or_boxes["pages"])
        if "boxes" in pages_or_boxes:
            return [{
                "width": float(pages_or_boxes.get("width", default_w)),
                "height": float(pages_or_boxes.get("height", default_h)),
                "boxes": list(pages_or_boxes["boxes"]),
            }]
        return [{"width": default_w, "height": default_h, "boxes": [dict(pages_or_boxes)]}]
    if isinstance(pages_or_boxes, (str, bytes)):
        txt = pages_or_boxes.decode("utf-8", errors="replace") if isinstance(pages_or_boxes, bytes) else pages_or_boxes
        return [{"width": default_w, "height": default_h, "boxes": [{"x": 48, "y": 48, "w": 516, "h": 18, "text": txt}]}]
    seq = list(pages_or_boxes)
    if not seq:
        return [{"width": default_w, "height": default_h, "boxes": []}]
    first = seq[0]
    if isinstance(first, Mapping) and "boxes" in first:
        pages: List[Dict[str, Any]] = []
        for p in seq:
            if isinstance(p, Mapping):
                pages.append({
                    "width": max(72.0, float(p.get("width", default_w))),
                    "height": max(72.0, float(p.get("height", default_h))),
                    "boxes": list(p.get("boxes", ())),
                })
        return pages or [{"width": default_w, "height": default_h, "boxes": []}]
    if isinstance(first, (list, tuple)):
        return [
            {"width": default_w, "height": default_h, "boxes": list(p)}
            for p in seq
            if isinstance(p, (list, tuple))
        ] or [{"width": default_w, "height": default_h, "boxes": []}]
    return [{"width": default_w, "height": default_h, "boxes": seq}]


def render_xl_boxes_to_pdf(pages_or_boxes: Any, title: str = "") -> bytes:
    """Render XENO XL layout boxes into a spec-compliant multi-page ``%PDF-1.4`` document."""
    pages = _normalize_pdf_pages(pages_or_boxes)
    objects: List[bytes] = []

    def _add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # Reserve IDs: 1=Catalog, 2=Pages, 3=Font, 4=Info
    objects.extend([b"", b"", b"", b""])

    page_obj_ids: List[int] = []
    for page in pages:
        pw = float(page["width"])
        ph = float(page["height"])
        cmds: List[bytes] = []
        cursor_y = 48.0
        for item in page["boxes"]:
            if isinstance(item, str):
                box: Dict[str, Any] = {"x": 48.0, "y": cursor_y, "w": max(100.0, pw - 96.0), "h": 18.0, "text": item}
                cursor_y += 20.0
            elif isinstance(item, Mapping):
                box = dict(item)
            else:
                continue
            x = float(box.get("x", 48.0))
            y = float(box.get("y", cursor_y))
            w = max(0.0, float(box.get("w", box.get("width", 200.0))))
            h = max(0.0, float(box.get("h", box.get("height", 20.0))))
            font_size = max(4.0, min(144.0, float(box.get("font_size", 12.0 if box.get("kind") != "heading" else 18.0))))
            bg = box.get("bg_color", box.get("fill"))
            border = box.get("border_color", box.get("stroke"))
            text = str(box.get("text", "") or "")
            fg = _normalize_rgb_float(box.get("color", box.get("fg_color")), (0.0, 0.0, 0.0))
            pdf_y = ph - y - h

            if bg is not None:
                br, bg_g, bb = _normalize_rgb_float(bg, (1.0, 1.0, 1.0))
                cmds.append(f"q {br:.3f} {bg_g:.3f} {bb:.3f} rg {x:.2f} {pdf_y:.2f} {w:.2f} {h:.2f} re f Q".encode("ascii"))
            if border is not None:
                sr, sg, sb = _normalize_rgb_float(border, (0.2, 0.2, 0.2))
                lw = max(0.25, float(box.get("border_width", 1.0)))
                cmds.append(
                    f"q {lw:.2f} w {sr:.3f} {sg:.3f} {sb:.3f} RG {x:.2f} {pdf_y:.2f} {w:.2f} {h:.2f} re S Q".encode("ascii")
                )
            if text:
                lines = text.splitlines() or [text]
                line_step = font_size * 1.25
                cmds.append(f"q {fg[0]:.3f} {fg[1]:.3f} {fg[2]:.3f} rg BT /F1 {font_size:.2f} Tf".encode("ascii"))
                for li, line in enumerate(lines):
                    tx = x + float(box.get("pad_x", 2.0 if bg is not None else 0.0))
                    ty = ph - y - font_size - (li * line_step)
                    cmds.append(b"1 0 0 1 " + f"{tx:.2f} {ty:.2f} Tm ".encode("ascii") + _pdf_escape_string(line) + b" Tj")
                cmds.append(b"ET Q")
            cursor_y = max(cursor_y, y + max(h, font_size * 1.4))

        stream = b"\n".join(cmds) + (b"\n" if cmds else b"")
        content_id = _add_obj(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream"
        )
        page_id = _add_obj(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.2f} {ph:.2f}] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_obj_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>".encode("ascii")
    objects[2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    info_title = _pdf_escape_string(title or "XENO-Browser Export")
    objects[3] = b"<< /Title " + info_title + b" /Producer (XENO-Browser v12.0.0) >>"

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: List[int] = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_offset = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 4 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buf)


# ===========================================================================
# #142 LocalPageQA
# ===========================================================================

@dataclasses.dataclass
class _QaChunk:
    doc_id: str
    title: str
    url: str
    text: str
    start: int
    end: int
    tokens: List[str]
    tf: collections.Counter[str]


class LocalPageQA:
    """Grounded local extractive Q&A over page/PDF chunks with citation offsets."""

    def __init__(
        self,
        endpoint_url: Optional[str] = None,
        *,
        timeout_s: float = 5.0,
        max_chunk_chars: int = 480,
        overlap_chars: int = 80,
        llm_hook: Optional[Callable[[str, List[Dict[str, Any]]], Optional[str]]] = None,
    ) -> None:
        self.endpoint_url = _validate_loopback_http_url(endpoint_url) if endpoint_url else None
        self.timeout_s = max(0.5, min(60.0, float(timeout_s)))
        self.max_chunk_chars = max(80, int(max_chunk_chars))
        self.overlap_chars = max(0, min(self.max_chunk_chars // 2, int(overlap_chars)))
        self.llm_hook = llm_hook
        self._chunks: List[_QaChunk] = []
        self._docs: Dict[str, str] = {}
        self._df: collections.Counter[str] = collections.Counter()

    def clear(self) -> None:
        self._chunks.clear()
        self._docs.clear()
        self._df.clear()

    def index_document(self, doc_id: str, text: str, *, title: str = "", url: str = "") -> int:
        if not doc_id or not isinstance(doc_id, str):
            raise ValueError("doc_id must be a non-empty string")
        raw = str(text or "")
        self._docs[doc_id] = raw
        # Remove prior chunks for same doc_id
        self._chunks = [c for c in self._chunks if c.doc_id != doc_id]
        if not raw.strip():
            self._rebuild_df()
            return 0
        step = max(1, self.max_chunk_chars - self.overlap_chars)
        added = 0
        pos = 0
        n = len(raw)
        while pos < n:
            end = min(n, pos + self.max_chunk_chars)
            if end < n:
                sp = raw.rfind(" ", pos + self.max_chunk_chars // 2, end)
                if sp > pos:
                    end = sp
            chunk_text = raw[pos:end]
            if chunk_text.strip():
                toks = _tokenize_content(chunk_text)
                self._chunks.append(
                    _QaChunk(
                        doc_id=doc_id,
                        title=title or doc_id,
                        url=url,
                        text=chunk_text,
                        start=pos,
                        end=end,
                        tokens=toks,
                        tf=collections.Counter(toks),
                    )
                )
                added += 1
            if end >= n:
                break
            pos = max(pos + 1, end - self.overlap_chars if end - self.overlap_chars > pos else pos + step)
        self._rebuild_df()
        return added

    def _rebuild_df(self) -> None:
        df: collections.Counter[str] = collections.Counter()
        for ch in self._chunks:
            for tok in set(ch.tokens):
                df[tok] += 1
        self._df = df

    def _best_sentence_span(self, doc_id: str, chunk: _QaChunk, q_tokens: List[str]) -> Tuple[str, int, int, float]:
        q_set = set(q_tokens)
        best_sent = chunk.text.strip()
        best_start = chunk.start
        best_end = chunk.end
        best_score = -1.0
        cursor = 0
        for m in re.finditer(r"[^.!?\n]+[.!?]?", chunk.text):
            seg = m.group(0)
            stripped = seg.strip()
            if not stripped:
                continue
            lead = seg.find(stripped)
            s_start = chunk.start + m.start() + lead
            s_end = s_start + len(stripped)
            s_toks = set(_tokenize_content(stripped))
            overlap = len(s_toks & q_set)
            score = overlap * 2.0 + (0.2 if q_tokens and q_tokens[0] in stripped.lower() else 0.0)
            if score > best_score:
                best_score = score
                best_sent = stripped
                best_start = s_start
                best_end = s_end
            cursor = m.end()
        _ = cursor
        full_doc = self._docs.get(doc_id, "")
        if full_doc and 0 <= best_start <= best_end <= len(full_doc):
            best_sent = full_doc[best_start:best_end]
        return best_sent, best_start, best_end, max(0.0, best_score)

    def ask(self, question: str, *, top_k: int = 3, use_endpoint: bool = False) -> Dict[str, Any]:
        q = str(question or "").strip()
        if not q or not self._chunks:
            return {
                "question": q,
                "answer": "",
                "confidence": 0.0,
                "citations": [],
                "grounded": False,
                "mode": "extractive",
            }
        q_toks = _tokenize_content(q)
        if not q_toks:
            q_toks = [m.group(0).lower() for m in _WORD_RE.finditer(q)]
        total_chunks = len(self._chunks)
        avg_len = sum(len(c.tokens) for c in self._chunks) / max(1, total_chunks)
        k1, b = 1.5, 0.75
        q_low = q.lower()

        scored: List[Tuple[float, _QaChunk]] = []
        for ch in self._chunks:
            dl = max(1, len(ch.tokens))
            score = 0.0
            for qt in q_toks:
                tf = ch.tf.get(qt, 0)
                if tf <= 0:
                    continue
                df = self._df.get(qt, 0)
                idf = math.log((total_chunks - df + 0.5) / (df + 0.5) + 1.0)
                score += idf * ((tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / max(1.0, avg_len))))
            if len(q_low) >= 4 and q_low in ch.text.lower():
                score += 2.5
            if score > 0.0:
                scored.append((score, ch))
        scored.sort(key=lambda item: -item[0])
        top = scored[: max(1, top_k)]
        if not top:
            return {
                "question": q,
                "answer": "No grounded answer found in indexed content.",
                "confidence": 0.0,
                "citations": [],
                "grounded": False,
                "mode": "extractive",
            }

        citations: List[Dict[str, Any]] = []
        for sc, ch in top:
            quote, s_off, e_off, _ = self._best_sentence_span(ch.doc_id, ch, q_toks)
            citations.append({
                "doc_id": ch.doc_id,
                "title": ch.title,
                "url": ch.url,
                "quote": quote,
                "start": s_off,
                "end": e_off,
                "chunk_start": ch.start,
                "chunk_end": ch.end,
                "score": round(sc, 4),
            })

        best_score = top[0][0]
        confidence = round(min(1.0, best_score / (best_score + 2.0)), 3)
        answer = citations[0]["quote"]
        mode = "extractive"

        if self.llm_hook is not None:
            try:
                hook_ans = self.llm_hook(q, citations)
                if isinstance(hook_ans, str) and hook_ans.strip():
                    answer = hook_ans.strip()
                    mode = "llm-hook"
            except Exception:
                pass
        elif use_endpoint and self.endpoint_url:
            body = json.dumps({
                "question": q,
                "context": [c["quote"] for c in citations],
                "citations": citations,
            }).encode("utf-8")
            req = urllib.request.Request(
                self.endpoint_url,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    raw_resp = resp.read(65536).decode("utf-8", errors="replace")
                parsed = json.loads(raw_resp)
                llm_txt = parsed.get("answer") or parsed.get("response") or ""
                if isinstance(llm_txt, str) and llm_txt.strip():
                    answer = llm_txt.strip()
                    mode = "local-llm-endpoint"
            except (urllib.error.URLError, TimeoutError, ValueError, OSError):
                pass

        return {
            "question": q,
            "answer": answer,
            "confidence": confidence,
            "citations": citations,
            "grounded": True,
            "mode": mode,
        }


# ===========================================================================
# #144 OfflineTranslator
# ===========================================================================

_SUPPORTED_LANGS: Set[str] = {"en", "fr", "de", "es", "ar"}

_BASE_LEXICON: List[Tuple[str, str, str, str, str]] = [
    # (en, fr, de, es, ar)
    ("good morning", "bonjour", "guten morgen", "buenos días", "صباح الخير"),
    ("good evening", "bonsoir", "guten abend", "buenas noches", "مساء الخير"),
    ("thank you", "merci", "danke", "gracias", "شكرا"),
    ("please", "s'il vous plaît", "bitte", "por favor", "من فضلك"),
    ("open settings", "ouvrir les paramètres", "einstellungen öffnen", "abrir configuración", "افتح الإعدادات"),
    ("new tab", "nouvel onglet", "neuer tab", "nueva pestaña", "علامة تبويب جديدة"),
    ("close tab", "fermer l'onglet", "tab schließen", "cerrar pestaña", "أغلق علامة التبويب"),
    ("privacy shield", "bouclier de confidentialité", "datenschutzschild", "escudo de privacidad", "درع الخصوصية"),
    ("dark mode", "mode sombre", "dunkelmodus", "modo oscuro", "الوضع الداكن"),
    ("light mode", "mode clair", "hellmodus", "modo claro", "الوضع الفاتح"),
    ("hello", "bonjour", "hallo", "hola", "مرحبا"),
    ("world", "monde", "welt", "mundo", "العالم"),
    ("browser", "navigateur", "browser", "navegador", "متصفح"),
    ("page", "page", "seite", "página", "صفحة"),
    ("search", "rechercher", "suchen", "buscar", "بحث"),
    ("settings", "paramètres", "einstellungen", "configuración", "إعدادات"),
    ("history", "historique", "verlauf", "historial", "السجل"),
    ("bookmark", "favori", "lesezeichen", "marcador", "إشارة مرجعية"),
    ("bookmarks", "favoris", "lesezeichen", "marcadores", "الإشارات المرجعية"),
    ("download", "télécharger", "herunterladen", "descargar", "تنزيل"),
    ("security", "sécurité", "sicherheit", "seguridad", "الأمان"),
    ("privacy", "confidentialité", "datenschutz", "privacidad", "الخصوصية"),
    ("open", "ouvrir", "öffnen", "abrir", "افتح"),
    ("close", "fermer", "schließen", "cerrar", "أغلق"),
    ("save", "enregistrer", "speichern", "guardar", "حفظ"),
    ("delete", "supprimer", "löschen", "eliminar", "حذف"),
    ("help", "aide", "hilfe", "ayuda", "مساعدة"),
    ("home", "accueil", "startseite", "inicio", "الرئيسية"),
    ("back", "retour", "zurück", "atrás", "رجوع"),
    ("forward", "suivant", "vorwärts", "adelante", "تقدم"),
    ("reload", "recharger", "neu laden", "recargar", "إعادة تحميل"),
    ("tab", "onglet", "tab", "pestaña", "تبويب"),
    ("window", "fenêtre", "fenster", "ventana", "نافذة"),
    ("network", "réseau", "netzwerk", "red", "شبكة"),
    ("offline", "hors ligne", "offline", "sin conexión", "دون اتصال"),
    ("fast", "rapide", "schnell", "rápido", "سريع"),
    ("safe", "sûr", "sicher", "seguro", "آمن"),
    ("local", "local", "lokal", "local", "محلي"),
    ("audio", "audio", "audio", "audio", "صوت"),
    ("video", "vidéo", "video", "vídeo", "فيديو"),
    ("yes", "oui", "ja", "sí", "نعم"),
    ("no", "non", "nein", "no", "لا"),
    ("read", "lire", "lesen", "leer", "اقرأ"),
    ("file", "fichier", "datei", "archivo", "ملف"),
    ("password", "mot de passe", "passwort", "contraseña", "كلمة المرور"),
    ("language", "langue", "sprache", "idioma", "اللغة"),
    ("translation", "traduction", "übersetzung", "traducción", "ترجمة"),
    ("summary", "résumé", "zusammenfassung", "resumen", "ملخص"),
    ("document", "document", "dokument", "documento", "مستند"),
]

_LANG_STOP_HINTS: Dict[str, Set[str]] = {
    "en": {"the", "and", "is", "of", "open", "settings", "browser", "hello", "thank", "please"},
    "fr": {"le", "la", "les", "de", "et", "est", "bonjour", "merci", "navigateur", "paramètres", "mode"},
    "de": {"der", "die", "das", "und", "ist", "hallo", "danke", "bitte", "öffnen", "einstellungen", "seite"},
    "es": {"el", "la", "los", "las", "y", "es", "hola", "gracias", "navegador", "configuración", "abrir"},
}


def _norm_lang(code: str) -> str:
    c = str(code or "").strip().lower().replace("_", "-")
    base = c.split("-", 1)[0]
    if base == "auto":
        return "auto"
    if base not in _SUPPORTED_LANGS:
        raise ValueError(f"Unsupported language {code!r}; expected one of {sorted(_SUPPORTED_LANGS)}")
    return base


class OfflineTranslator:
    """Offline phrase/glossary EN/FR/DE/ES/AR translator with optional local model hook."""

    def __init__(self, *, model_hook: Optional[Callable[[str, str, str], Optional[str]]] = None) -> None:
        self.model_hook = model_hook
        self._pairs: Dict[Tuple[str, str], Dict[str, str]] = {}
        lang_order = ("en", "fr", "de", "es", "ar")
        for row in _BASE_LEXICON:
            for i, s_lang in enumerate(lang_order):
                for j, d_lang in enumerate(lang_order):
                    if i == j:
                        continue
                    self._pairs.setdefault((s_lang, d_lang), {})[row[i].lower()] = row[j]

    def add_glossary_entry(self, src_lang: str, dst_lang: str, source: str, target: str) -> None:
        sl = _norm_lang(src_lang)
        dl = _norm_lang(dst_lang)
        if sl == "auto" or dl == "auto":
            raise ValueError("Glossary entries require explicit source and target languages")
        s_key = str(source or "").strip().lower()
        t_val = str(target or "").strip()
        if not s_key or not t_val:
            raise ValueError("Glossary source and target must be non-empty")
        self._pairs.setdefault((sl, dl), {})[s_key] = t_val

    def detect_language(self, text: str) -> str:
        raw = str(text or "")
        if any("\u0600" <= ch <= "\u06FF" for ch in raw):
            return "ar"
        words = [m.group(0).lower() for m in _WORD_RE.finditer(raw)]
        scores = {lang: 0 for lang in ("en", "fr", "de", "es")}
        for w in words:
            for lang, hints in _LANG_STOP_HINTS.items():
                if w in hints:
                    scores[lang] += 2
            for lang in ("fr", "de", "es"):
                lex = self._pairs.get((lang, "en"), {})
                if w in lex:
                    scores[lang] += 1
            if w in self._pairs.get(("en", "fr"), {}):
                scores["en"] += 1
        if any(ch in raw for ch in "äöüßÄÖÜ"):
            scores["de"] += 2
        if any(ch in raw for ch in "éèêàçœÉÈÊÀÇŒ"):
            scores["fr"] += 2
        if any(ch in raw for ch in "ñ¿¡áíóúÑ"):
            scores["es"] += 2
        best_lang = max(scores, key=lambda k: (scores[k], k == "en"))
        return best_lang

    def _apply_case(self, src: str, dst: str, dst_lang: str) -> str:
        if dst_lang == "ar" or not src or not dst:
            return dst
        if src.isupper() and len(src) > 1:
            return dst.upper()
        if src[0].isupper():
            return dst[0].upper() + dst[1:]
        return dst

    def translate(self, text: str, target_lang: str, source_lang: str = "auto") -> Dict[str, Any]:
        dst_lang = _norm_lang(target_lang)
        if dst_lang == "auto":
            raise ValueError("target_lang cannot be 'auto'")
        src_lang = _norm_lang(source_lang)
        raw = str(text or "")
        if src_lang == "auto":
            src_lang = self.detect_language(raw)

        if not raw.strip() or src_lang == dst_lang:
            return {
                "text": raw,
                "source_lang": src_lang,
                "target_lang": dst_lang,
                "engine": "identity",
                "matched_terms": 0,
                "coverage": 1.0 if raw.strip() else 0.0,
                "rtl": dst_lang == "ar",
            }

        if self.model_hook is not None:
            try:
                res = self.model_hook(raw, src_lang, dst_lang)
                if isinstance(res, str) and res.strip():
                    return {
                        "text": res,
                        "source_lang": src_lang,
                        "target_lang": dst_lang,
                        "engine": "local-model-hook",
                        "matched_terms": 1,
                        "coverage": 1.0,
                        "rtl": dst_lang == "ar",
                    }
            except Exception:
                pass

        glossary = self._pairs.get((src_lang, dst_lang), {})
        if not glossary:
            return {
                "text": raw,
                "source_lang": src_lang,
                "target_lang": dst_lang,
                "engine": "offline-glossary",
                "matched_terms": 0,
                "coverage": 0.0,
                "rtl": dst_lang == "ar",
            }

        keys_sorted = sorted(glossary.keys(), key=len, reverse=True)
        out = raw
        matched_terms = 0
        matched_words = 0
        total_words = max(1, len(_WORD_RE.findall(raw)))
        used_spans: List[Tuple[int, int]] = []

        # Build single alternating regex so replaced targets are never re-translated.
        pattern = re.compile(
            r"(?<![A-Za-z0-9\u00C0-\u024F\u0600-\u06FF])("
            + "|".join(re.escape(k) for k in keys_sorted)
            + r")(?![A-Za-z0-9\u00C0-\u024F\u0600-\u06FF])",
            flags=re.IGNORECASE,
        )

        def _repl(match: re.Match[str]) -> str:
            nonlocal matched_terms, matched_words
            orig = match.group(0)
            tr = glossary.get(orig.lower())
            if tr is None:
                return orig
            matched_terms += 1
            matched_words += max(1, len(_WORD_RE.findall(orig)))
            used_spans.append(match.span())
            return self._apply_case(orig, tr, dst_lang)

        out = pattern.sub(_repl, out)
        return {
            "text": out,
            "source_lang": src_lang,
            "target_lang": dst_lang,
            "engine": "offline-glossary",
            "matched_terms": matched_terms,
            "coverage": round(min(1.0, matched_words / total_words), 3),
            "rtl": dst_lang == "ar",
        }


# ===========================================================================
# #145 LocalTtsEngine
# ===========================================================================

class LocalTtsEngine:
    """Pure-Python SAPI / espeak / Piper command builder + safe fallback WAV plan."""

    _VALID_BACKENDS = {"auto", "sapi", "espeak", "espeak-ng", "piper", "fallback"}

    def detect_backends(self) -> Dict[str, Any]:
        espeak_ng = shutil.which("espeak-ng")
        espeak = shutil.which("espeak")
        piper = shutil.which("piper")
        ps = shutil.which("powershell.exe") or shutil.which("powershell")
        sapi = sys.platform == "win32" and bool(ps)
        preferred = (
            "piper" if piper else "espeak-ng" if espeak_ng else "espeak" if espeak else "sapi" if sapi else "fallback"
        )
        return {
            "sapi": sapi,
            "espeak-ng": bool(espeak_ng),
            "espeak": bool(espeak),
            "piper": bool(piper),
            "paths": {
                "sapi": ps if sapi else None,
                "espeak-ng": espeak_ng,
                "espeak": espeak,
                "piper": piper,
            },
            "preferred": preferred,
        }

    def build_command(
        self,
        text: str,
        *,
        backend: str = "auto",
        voice: str = "",
        rate: float = 1.0,
        output_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_text = str(text or "").strip()
        if not clean_text or "\x00" in clean_text:
            raise ValueError("TTS text must be non-empty and free of NUL bytes")
        if voice and (_CTRL_RE.search(voice) or len(voice) > 128):
            raise ValueError("Invalid voice identifier")
        bk = str(backend or "auto").strip().lower()
        if bk not in self._VALID_BACKENDS:
            raise ValueError(f"Unsupported TTS backend {bk!r}")
        if bk == "auto":
            bk = str(self.detect_backends()["preferred"])
        clamped_rate = max(0.5, min(2.0, float(rate)))
        if output_path is not None:
            if not output_path or "\x00" in output_path or ".." in Path(output_path).parts:
                raise ValueError("Unsafe TTS output_path")

        if bk == "sapi":
            # Read text & parameters strictly from env vars so zero script injection is possible.
            rate_int = max(-10, min(10, int(round((clamped_rate - 1.0) * 10))))
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Rate = {rate_int}; "
                "if ($env:XENO_TTS_VOICE) { $s.SelectVoice($env:XENO_TTS_VOICE) }; "
                "if ($env:XENO_TTS_OUT) { $s.SetOutputToWaveFile($env:XENO_TTS_OUT) }; "
                "$s.Speak($env:XENO_TTS_TEXT)"
            )
            env_vars = {"XENO_TTS_TEXT": clean_text}
            if voice:
                env_vars["XENO_TTS_VOICE"] = voice
            if output_path:
                env_vars["XENO_TTS_OUT"] = output_path
            return {
                "backend": "sapi",
                "argv": ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                "stdin_text": None,
                "env_vars": env_vars,
                "shell": False,
                "rate": clamped_rate,
                "output_path": output_path,
            }

        if bk in ("espeak", "espeak-ng"):
            wpm = int(round(175 * clamped_rate))
            argv = [bk, "-s", str(wpm)]
            if voice:
                argv.extend(["-v", voice])
            if output_path:
                argv.extend(["-w", output_path])
            argv.append("--")
            argv.append(clean_text)
            return {
                "backend": bk,
                "argv": argv,
                "stdin_text": None,
                "env_vars": {},
                "shell": False,
                "rate": clamped_rate,
                "output_path": output_path,
            }

        if bk == "piper":
            argv = ["piper", "--length_scale", f"{1.0 / clamped_rate:.3f}"]
            if voice:
                argv.extend(["--model", voice])
            if output_path:
                argv.extend(["--output_file", output_path])
            return {
                "backend": "piper",
                "argv": argv,
                "stdin_text": clean_text,
                "env_vars": {},
                "shell": False,
                "rate": clamped_rate,
                "output_path": output_path,
            }

        return {
            "backend": "fallback",
            "argv": [],
            "stdin_text": None,
            "env_vars": {},
            "shell": False,
            "rate": clamped_rate,
            "output_path": output_path,
            "plan": self.build_speech_plan(clean_text),
        }

    def build_speech_plan(
        self,
        text: str,
        *,
        sample_rate: int = 22050,
        base_freq_hz: float = 220.0,
    ) -> Dict[str, Any]:
        sr = max(8000, min(96000, int(sample_rate)))
        base_f = max(80.0, min(880.0, float(base_freq_hz)))
        words = _WORD_RE.findall(str(text or ""))
        segments: List[Dict[str, Any]] = []
        cursor_ms = 0
        for idx, word in enumerate(words):
            dur_ms = max(90, min(420, 60 + len(word) * 38))
            pitch_mod = 1.0 + (0.08 * math.sin(idx * 0.9)) + (0.04 if len(word) > 6 else 0.0)
            segments.append({
                "word": word,
                "start_ms": cursor_ms,
                "duration_ms": dur_ms,
                "freq_hz": round(base_f * pitch_mod, 2),
                "amplitude": 0.35,
            })
            cursor_ms += dur_ms + 35
        return {
            "sample_rate": sr,
            "base_freq_hz": base_f,
            "total_duration_ms": cursor_ms,
            "segments": segments,
        }

    def synthesize_fallback_wav(
        self,
        text: str,
        *,
        sample_rate: int = 22050,
        base_freq_hz: float = 220.0,
    ) -> bytes:
        plan = self.build_speech_plan(text, sample_rate=sample_rate, base_freq_hz=base_freq_hz)
        sr = int(plan["sample_rate"])
        total_ms = max(120, int(plan["total_duration_ms"]))
        total_samples = int(sr * (total_ms / 1000.0))
        pcm = bytearray(total_samples * 2)
        for seg in plan["segments"]:
            start_idx = int(sr * (seg["start_ms"] / 1000.0))
            count = int(sr * (seg["duration_ms"] / 1000.0))
            freq = float(seg["freq_hz"])
            amp = float(seg["amplitude"]) * 32767.0
            fade = max(1, min(count // 4, int(sr * 0.01)))
            for i in range(count):
                pos = start_idx + i
                if pos >= total_samples:
                    break
                env = 1.0
                if i < fade:
                    env = i / fade
                elif i >= count - fade:
                    env = (count - 1 - i) / fade
                sample = math.sin(2.0 * math.pi * freq * (i / sr)) * amp * env
                val = max(-32768, min(32767, int(round(sample))))
                struct.pack_into("<h", pcm, pos * 2, val)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(bytes(pcm))
        return buf.getvalue()


# ===========================================================================
# #146 LocalWhisperBridge
# ===========================================================================

_SRT_TIME_RE = re.compile(
    r"^\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})"
)


def _parse_ts_ms(hours: Optional[str], minutes: str, seconds: str, millis: str) -> int:
    h = int(hours) if hours is not None else 0
    return ((h * 3600) + (int(minutes) * 60) + int(seconds)) * 1000 + int(millis)


def _parse_srt_cues(text: str) -> List[Dict[str, Any]]:
    raw = str(text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", raw.strip())
    cues: List[Dict[str, Any]] = []
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        idx = len(cues) + 1
        time_line_pos = 0
        if lines[0].strip().isdigit() and len(lines) >= 2:
            idx = int(lines[0].strip())
            time_line_pos = 1
        m = _SRT_TIME_RE.match(lines[time_line_pos])
        if not m:
            continue
        start_ms = _parse_ts_ms(m.group(1), m.group(2), m.group(3), m.group(4))
        end_ms = _parse_ts_ms(m.group(5), m.group(6), m.group(7), m.group(8))
        cue_text = "\n".join(lines[time_line_pos + 1 :]).strip()
        if end_ms >= start_ms:
            cues.append({"index": idx, "start_ms": start_ms, "end_ms": end_ms, "text": cue_text})
    return cues


def _parse_vtt_cues(text: str) -> List[Dict[str, Any]]:
    raw = str(text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", raw.strip())
    cues: List[Dict[str, Any]] = []
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        head = lines[0].strip()
        if head.startswith("WEBVTT") or head.startswith("NOTE") or head.startswith("STYLE") or head.startswith("REGION"):
            continue
        time_line_pos = 0
        if "-->" not in lines[0] and len(lines) >= 2 and "-->" in lines[1]:
            time_line_pos = 1
        m = _SRT_TIME_RE.match(lines[time_line_pos])
        if not m:
            continue
        start_ms = _parse_ts_ms(m.group(1), m.group(2), m.group(3), m.group(4))
        end_ms = _parse_ts_ms(m.group(5), m.group(6), m.group(7), m.group(8))
        cue_text = "\n".join(lines[time_line_pos + 1 :]).strip()
        if end_ms >= start_ms:
            cues.append({"index": len(cues) + 1, "start_ms": start_ms, "end_ms": end_ms, "text": cue_text})
    return cues


class LocalWhisperBridge:
    """Validated ``whisper.cpp`` CLI invocation planner and SRT/VTT transcript parser."""

    def validate_model_path(self, model_path: str) -> str:
        p = str(model_path or "").strip()
        if not p or _CTRL_RE.search(p):
            raise ValueError("Invalid whisper model path")
        if ".." in Path(p).parts:
            raise ValueError("Path traversal rejected in whisper model path")
        return p

    def _validate_audio_path(self, audio_path: str) -> str:
        p = str(audio_path or "").strip()
        if not p or _CTRL_RE.search(p):
            raise ValueError("Invalid audio path")
        if ".." in Path(p).parts:
            raise ValueError("Path traversal rejected in audio path")
        return p

    def build_command(
        self,
        audio_path: str,
        model_path: str,
        *,
        binary: str = "whisper-cli",
        language: str = "auto",
        threads: int = 4,
        output_format: str = "srt",
        translate: bool = False,
        extra_flags: Optional[Sequence[str]] = None,
    ) -> List[str]:
        bin_name = str(binary or "").strip()
        if not bin_name or _CTRL_RE.search(bin_name) or any(ch in bin_name for ch in ";&|`$<>"):
            raise ValueError("Invalid whisper binary")
        clean_audio = self._validate_audio_path(audio_path)
        clean_model = self.validate_model_path(model_path)
        lang = str(language or "auto").strip()
        if not _WHISPER_LANG_RE.match(lang):
            raise ValueError(f"Invalid whisper language code: {lang!r}")
        if isinstance(threads, bool) or not isinstance(threads, int) or not (1 <= threads <= 128):
            raise ValueError("threads must be an integer between 1 and 128")
        fmt = str(output_format or "srt").strip().lower()
        fmt_flags = {"txt": "-otxt", "srt": "-osrt", "vtt": "-ovtt", "json": "-oj"}
        if fmt not in fmt_flags:
            raise ValueError(f"Unsupported output_format {fmt!r}; expected one of {sorted(fmt_flags)}")

        argv = [bin_name, "-m", clean_model, "-f", clean_audio, "-l", lang, "-t", str(threads), fmt_flags[fmt]]
        if translate:
            argv.append("-tr")
        for flag in extra_flags or ():
            f = str(flag)
            if f not in _ALLOWED_WHISPER_FLAGS:
                raise ValueError(f"Disallowed whisper flag: {f!r}")
            if f not in argv:
                argv.append(f)
        return argv

    def plan_transcription(
        self,
        audio_path: str,
        model_path: str,
        *,
        binary: str = "whisper-cli",
        language: str = "auto",
        threads: int = 4,
        output_format: str = "srt",
        translate: bool = False,
        extra_flags: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        argv = self.build_command(
            audio_path,
            model_path,
            binary=binary,
            language=language,
            threads=threads,
            output_format=output_format,
            translate=translate,
            extra_flags=extra_flags,
        )
        return {
            "argv": argv,
            "shell": False,
            "output_format": output_format.lower(),
            "language": language,
            "threads": threads,
            "binary_available": bool(shutil.which(binary)),
        }

    def parse_srt(self, text: str) -> List[Dict[str, Any]]:
        return _parse_srt_cues(text)

    def parse_vtt(self, text: str) -> List[Dict[str, Any]]:
        return _parse_vtt_cues(text)

    def parse_transcript(self, text: str) -> List[Dict[str, Any]]:
        if str(text or "").lstrip("\ufeff").lstrip().startswith("WEBVTT"):
            return self.parse_vtt(text)
        return self.parse_srt(text)


# ===========================================================================
# #150 analyze_multitab_synthesis
# ===========================================================================

_NEGATION_RE = re.compile(r"\b(?:not|never|no|none|false|denied|without|cannot|won't|isn't|aren't)\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?%?\b")


def analyze_multitab_synthesis(pages: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Analyze cross-tab consensus, divergence, and redundancy across open pages."""
    norm_pages: List[Dict[str, Any]] = []
    for idx, p in enumerate(pages or ()):
        title = str(p.get("title", "") or "")
        url = str(p.get("url", p.get("tab_id", f"tab-{idx}")) or f"tab-{idx}")
        text = str(p.get("text", "") or "")
        toks = _tokenize_content(f"{title} {text}")
        tok_set = set(toks)
        tf = collections.Counter(toks)
        nums = set(_NUMBER_RE.findall(text))
        has_neg = bool(_NEGATION_RE.search(text))
        norm_pages.append({
            "index": idx,
            "url": url,
            "title": title,
            "tokens": tok_set,
            "tf": tf,
            "numbers": nums,
            "has_negation": has_neg,
        })

    n = len(norm_pages)
    if n == 0:
        return {
            "tab_count": 0,
            "consensus": [],
            "divergence": [],
            "redundant_pairs": [],
            "redundancy_score": 0.0,
            "summary": "No tabs provided.",
        }

    term_tabs: Dict[str, List[int]] = collections.defaultdict(list)
    for pg in norm_pages:
        for tok in pg["tokens"]:
            term_tabs[tok].append(pg["index"])

    consensus: List[Dict[str, Any]] = []
    unique_by_tab: Dict[int, List[str]] = collections.defaultdict(list)
    for term, indices in sorted(term_tabs.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(indices) >= 2:
            consensus.append({
                "term": term,
                "tab_indices": indices,
                "urls": [norm_pages[i]["url"] for i in indices],
                "support_ratio": round(len(indices) / n, 3),
            })
        elif n >= 2:
            unique_by_tab[indices[0]].append(term)

    divergence: List[Dict[str, Any]] = []
    if n >= 2:
        # Detect numeric/negation polarity divergence on overlapping topics.
        for i in range(n):
            for j in range(i + 1, n):
                shared = norm_pages[i]["tokens"] & norm_pages[j]["tokens"]
                if len(shared) < 2:
                    continue
                if norm_pages[i]["has_negation"] != norm_pages[j]["has_negation"]:
                    divergence.append({
                        "kind": "polarity",
                        "tab_indices": [i, j],
                        "urls": [norm_pages[i]["url"], norm_pages[j]["url"]],
                        "shared_terms": sorted(shared)[:8],
                    })
                ni, nj = norm_pages[i]["numbers"], norm_pages[j]["numbers"]
                if ni and nj and ni != nj:
                    divergence.append({
                        "kind": "numeric",
                        "tab_indices": [i, j],
                        "urls": [norm_pages[i]["url"], norm_pages[j]["url"]],
                        "values": [sorted(ni)[:6], sorted(nj)[:6]],
                        "shared_terms": sorted(shared)[:8],
                    })
        for idx, terms in sorted(unique_by_tab.items()):
            if terms:
                divergence.append({
                    "kind": "unique_terms",
                    "tab_indices": [idx],
                    "urls": [norm_pages[idx]["url"]],
                    "terms": sorted(terms)[:10],
                })

    redundant_pairs: List[Dict[str, Any]] = []
    sim_sum = 0.0
    pair_count = 0
    for i in range(n):
        for j in range(i + 1, n):
            a, b = norm_pages[i]["tokens"], norm_pages[j]["tokens"]
            union = a | b
            jaccard = (len(a & b) / len(union)) if union else 0.0
            sim_sum += jaccard
            pair_count += 1
            if jaccard >= 0.5:
                redundant_pairs.append({
                    "tab_indices": [i, j],
                    "urls": [norm_pages[i]["url"], norm_pages[j]["url"]],
                    "similarity": round(jaccard, 3),
                })

    redundancy_score = round(sim_sum / pair_count, 3) if pair_count else 0.0
    top_consensus = ", ".join(c["term"] for c in consensus[:5]) or "none"
    summary = (
        f"Analyzed {n} tab(s): {len(consensus)} consensus term(s) [{top_consensus}], "
        f"{len(divergence)} divergence signal(s), {len(redundant_pairs)} redundant pair(s)."
    )
    return {
        "tab_count": n,
        "consensus": consensus[:40],
        "divergence": divergence[:40],
        "redundant_pairs": redundant_pairs,
        "redundancy_score": redundancy_score,
        "summary": summary,
    }


# ===========================================================================
# #152 MediaLibraryStore
# ===========================================================================

class MediaLibraryStore:
    """Offline JSON media metadata catalog with playlists and resume positions."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._items: Dict[str, Dict[str, Any]] = {}
        self._playlists: Dict[str, List[str]] = {}
        self._resume: Dict[str, int] = {}
        self.reload()

    def reload(self) -> None:
        with self._lock:
            if not self.path.is_file():
                self._items = {}
                self._playlists = {}
                self._resume = {}
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._items = dict(data.get("items", {}))
            self._playlists = {k: list(v) for k, v in dict(data.get("playlists", {})).items()}
            self._resume = {k: int(v) for k, v in dict(data.get("resume", {})).items()}

    def save(self) -> None:
        with self._lock:
            _atomic_write_json(
                self.path,
                {
                    "version": 1,
                    "items": self._items,
                    "playlists": self._playlists,
                    "resume": self._resume,
                },
            )

    def add_item(
        self,
        media_id: str,
        title: str,
        uri: str,
        *,
        media_type: str = "video",
        duration_ms: int = 0,
        artist: str = "",
        album: str = "",
        tags: Optional[Sequence[str]] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        mid = str(media_id or "").strip()
        if not mid or _CTRL_RE.search(mid):
            raise ValueError("media_id must be a non-empty safe string")
        clean_uri = str(uri or "").strip()
        if not clean_uri or _CTRL_RE.search(clean_uri):
            raise ValueError("uri must be non-empty")
        low_uri = clean_uri.lower()
        if low_uri.startswith(("javascript:", "vbscript:", "data:")):
            raise ValueError(f"Disallowed media URI scheme: {clean_uri!r}")
        entry = {
            "media_id": mid,
            "title": str(title or mid),
            "uri": clean_uri,
            "media_type": str(media_type or "video"),
            "duration_ms": max(0, int(duration_ms)),
            "artist": str(artist or ""),
            "album": str(album or ""),
            "tags": [str(t) for t in (tags or ())],
            "metadata": dict(metadata or {}),
            "added_ts": time.time(),
        }
        with self._lock:
            self._items[mid] = entry
            self.save()
        return dict(entry)

    def get_item(self, media_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            item = self._items.get(media_id)
            if item is None:
                return None
            out = dict(item)
            out["resume_ms"] = self._resume.get(media_id, 0)
            return out

    def remove_item(self, media_id: str) -> bool:
        with self._lock:
            if media_id not in self._items:
                return False
            del self._items[media_id]
            self._resume.pop(media_id, None)
            for pl_items in self._playlists.values():
                if media_id in pl_items:
                    pl_items[:] = [x for x in pl_items if x != media_id]
            self.save()
            return True

    def list_items(self, *, media_type: Optional[str] = None, query: Optional[str] = None) -> List[Dict[str, Any]]:
        q_low = (query or "").strip().lower()
        with self._lock:
            out: List[Dict[str, Any]] = []
            for mid, item in self._items.items():
                if media_type and item.get("media_type") != media_type:
                    continue
                if q_low:
                    hay = f"{item.get('title', '')} {item.get('artist', '')} {item.get('album', '')} {' '.join(item.get('tags', ()))}".lower()
                    if q_low not in hay:
                        continue
                row = dict(item)
                row["resume_ms"] = self._resume.get(mid, 0)
                out.append(row)
            return out

    def set_resume_position(self, media_id: str, position_ms: int) -> int:
        with self._lock:
            if media_id not in self._items:
                raise KeyError(f"Unknown media_id: {media_id!r}")
            dur = int(self._items[media_id].get("duration_ms", 0))
            pos = max(0, int(position_ms))
            if dur > 0:
                pos = min(pos, dur)
            self._resume[media_id] = pos
            self.save()
            return pos

    def get_resume_position(self, media_id: str) -> int:
        with self._lock:
            return self._resume.get(media_id, 0)

    def create_playlist(self, name: str, item_ids: Optional[Sequence[str]] = None) -> List[str]:
        pl_name = str(name or "").strip()
        if not pl_name or _CTRL_RE.search(pl_name):
            raise ValueError("Playlist name must be non-empty")
        with self._lock:
            ids = [mid for mid in (item_ids or ()) if mid in self._items]
            self._playlists[pl_name] = ids
            self.save()
            return list(ids)

    def add_to_playlist(self, name: str, media_id: str) -> List[str]:
        with self._lock:
            if media_id not in self._items:
                raise KeyError(f"Unknown media_id: {media_id!r}")
            pl = self._playlists.setdefault(name, [])
            if media_id not in pl:
                pl.append(media_id)
            self.save()
            return list(pl)

    def remove_from_playlist(self, name: str, media_id: str) -> bool:
        with self._lock:
            pl = self._playlists.get(name)
            if pl is None or media_id not in pl:
                return False
            pl.remove(media_id)
            self.save()
            return True

    def get_playlist(self, name: str) -> Optional[List[str]]:
        with self._lock:
            pl = self._playlists.get(name)
            return list(pl) if pl is not None else None

    def list_playlists(self) -> Dict[str, List[str]]:
        with self._lock:
            return {k: list(v) for k, v in self._playlists.items()}

    def delete_playlist(self, name: str) -> bool:
        with self._lock:
            if name not in self._playlists:
                return False
            del self._playlists[name]
            self.save()
            return True


# ===========================================================================
# #153 SponsorBlockClient
# ===========================================================================

class SponsorBlockClient:
    """Privacy-hashed (k-anonymity prefix) SponsorBlock URL/segment parser & skip matcher."""

    DEFAULT_CATEGORIES: Tuple[str, ...] = ("sponsor", "selfpromo", "interaction", "intro", "outro")

    @staticmethod
    def extract_video_id(url_or_id: str) -> Optional[str]:
        s = str(url_or_id or "").strip()
        if not s:
            return None
        if _YOUTUBE_ID_RE.match(s):
            return s
        parsed = urllib.parse.urlparse(s)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host == "youtu.be":
            vid = parsed.path.lstrip("/").split("/", 1)[0]
            return vid if _YOUTUBE_ID_RE.match(vid) else None
        if host in ("youtube.com", "m.youtube.com", "youtube-nocookie.com"):
            qs = urllib.parse.parse_qs(parsed.query)
            if "v" in qs and qs["v"]:
                vid = qs["v"][0]
                if _YOUTUBE_ID_RE.match(vid):
                    return vid
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) >= 2 and parts[0] in ("embed", "shorts", "live", "v"):
                if _YOUTUBE_ID_RE.match(parts[1]):
                    return parts[1]
        return None

    @staticmethod
    def hash_prefix(video_id: str, prefix_len: int = 4) -> str:
        if not video_id or not _YOUTUBE_ID_RE.match(video_id):
            raise ValueError(f"Invalid video ID: {video_id!r}")
        plen = max(4, min(32, int(prefix_len)))
        return hashlib.sha256(video_id.encode("utf-8")).hexdigest()[:plen]

    def build_lookup_url(
        self,
        video_id_or_url: str,
        *,
        categories: Optional[Sequence[str]] = None,
        prefix_len: int = 4,
        base_url: str = "https://sponsor.ajay.app",
    ) -> Dict[str, Any]:
        vid = self.extract_video_id(video_id_or_url)
        if not vid:
            raise ValueError(f"Could not extract YouTube video ID from {video_id_or_url!r}")
        parsed_base = urllib.parse.urlparse(base_url)
        if parsed_base.scheme != "https":
            _validate_loopback_http_url(base_url)
        prefix = self.hash_prefix(vid, prefix_len=prefix_len)
        cats = list(categories or self.DEFAULT_CATEGORIES)
        query = urllib.parse.urlencode({"categories": json.dumps(cats, separators=(",", ":"))})
        url = f"{base_url.rstrip('/')}/api/skipSegments/{prefix}?{query}"
        return {"video_id": vid, "hash_prefix": prefix, "categories": cats, "url": url}

    def parse_segments_response(
        self,
        payload: Union[str, Sequence[Mapping[str, Any]]],
        *,
        video_id: Optional[str] = None,
        categories: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        data = json.loads(payload) if isinstance(payload, str) else payload
        if not isinstance(data, list):
            return []
        cat_filter = set(categories) if categories else None
        raw_segments: List[Mapping[str, Any]] = []
        for entry in data:
            if not isinstance(entry, Mapping):
                continue
            if "segments" in entry and isinstance(entry["segments"], list):
                evid = str(entry.get("videoID", ""))
                if video_id and evid and evid != video_id:
                    continue
                for seg in entry["segments"]:
                    if isinstance(seg, Mapping):
                        raw_segments.append(seg)
            elif "segment" in entry:
                raw_segments.append(entry)

        out: List[Dict[str, Any]] = []
        for seg in raw_segments:
            bounds = seg.get("segment")
            if not isinstance(bounds, (list, tuple)) or len(bounds) < 2:
                continue
            try:
                start = float(bounds[0])
                end = float(bounds[1])
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(start) and math.isfinite(end)) or start < 0.0 or end <= start:
                continue
            cat = str(seg.get("category", "sponsor"))
            if cat_filter and cat not in cat_filter:
                continue
            out.append({
                "uuid": str(seg.get("UUID", "")),
                "start": round(start, 3),
                "end": round(end, 3),
                "category": cat,
                "action_type": str(seg.get("actionType", "skip")),
            })
        out.sort(key=lambda s: (s["start"], s["end"]))
        return out

    def find_skip_range(
        self,
        position_s: float,
        segments: Sequence[Mapping[str, Any]],
        *,
        categories: Optional[Sequence[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        pos = float(position_s)
        cat_filter = set(categories) if categories else None
        for seg in segments:
            start = float(seg["start"])
            end = float(seg["end"])
            cat = str(seg.get("category", "sponsor"))
            if cat_filter and cat not in cat_filter:
                continue
            if start <= pos < end:
                return {
                    "start": start,
                    "end": end,
                    "skip_to": end,
                    "category": cat,
                    "action_type": str(seg.get("action_type", "skip")),
                }
        return None

    @staticmethod
    def compute_skipped_seconds(segments: Sequence[Mapping[str, Any]]) -> float:
        intervals = sorted(
            (float(s["start"]), float(s["end"]))
            for s in segments
            if float(s["end"]) > float(s["start"])
        )
        if not intervals:
            return 0.0
        merged: List[List[float]] = [[intervals[0][0], intervals[0][1]]]
        for s, e in intervals[1:]:
            if s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        return round(sum(e - s for s, e in merged), 3)


# ===========================================================================
# #154 MiniAudioSidebarState
# ===========================================================================

class MiniAudioSidebarState:
    """Persistent queue, playback, volume, mute, shuffle, rate, and repeat state."""

    _REPEAT_MODES = {"off", "one", "all"}

    def __init__(self, path: Optional[str | Path] = None) -> None:
        self.path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self.queue: List[Dict[str, Any]] = []
        self.current_index: int = -1
        self.playing: bool = False
        self.position_ms: int = 0
        self.volume: float = 0.8
        self.muted: bool = False
        self.repeat: str = "off"
        self.shuffle: bool = False
        self.rate: float = 1.0
        if self.path is not None and self.path.is_file():
            self.load()

    def _persist(self) -> None:
        if self.path is not None:
            _atomic_write_json(self.path, self.snapshot())

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "queue": [dict(t) for t in self.queue],
                "current_index": self.current_index,
                "playing": self.playing,
                "position_ms": self.position_ms,
                "volume": self.volume,
                "muted": self.muted,
                "repeat": self.repeat,
                "shuffle": self.shuffle,
                "rate": self.rate,
            }

    def save(self) -> None:
        with self._lock:
            self._persist()

    def load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        with self._lock:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.queue = [dict(t) for t in data.get("queue", [])]
            idx = int(data.get("current_index", -1))
            self.current_index = idx if -1 <= idx < len(self.queue) else (0 if self.queue else -1)
            self.playing = bool(data.get("playing", False))
            self.position_ms = max(0, int(data.get("position_ms", 0)))
            self.volume = max(0.0, min(1.0, float(data.get("volume", 0.8))))
            self.muted = bool(data.get("muted", False))
            rep = str(data.get("repeat", "off"))
            self.repeat = rep if rep in self._REPEAT_MODES else "off"
            self.shuffle = bool(data.get("shuffle", False))
            self.rate = max(0.25, min(4.0, float(data.get("rate", 1.0))))

    def enqueue(self, track: Mapping[str, Any]) -> int:
        item = dict(track)
        item.setdefault("id", uuid.uuid4().hex[:12])
        item.setdefault("title", str(item.get("uri", "Track")))
        item.setdefault("duration_ms", 0)
        with self._lock:
            self.queue.append(item)
            if self.current_index == -1:
                self.current_index = 0
            idx = len(self.queue) - 1
            self._persist()
            return idx

    def remove(self, index_or_id: Union[int, str]) -> bool:
        with self._lock:
            if isinstance(index_or_id, int) and not isinstance(index_or_id, bool):
                if not (0 <= index_or_id < len(self.queue)):
                    return False
                rem_idx = index_or_id
            else:
                rem_idx = next((i for i, t in enumerate(self.queue) if t.get("id") == index_or_id), -1)
                if rem_idx < 0:
                    return False
            self.queue.pop(rem_idx)
            if not self.queue:
                self.current_index = -1
                self.playing = False
                self.position_ms = 0
            elif rem_idx < self.current_index:
                self.current_index -= 1
            elif rem_idx == self.current_index:
                self.current_index = min(self.current_index, len(self.queue) - 1)
                self.position_ms = 0
            self._persist()
            return True

    def clear_queue(self) -> None:
        with self._lock:
            self.queue.clear()
            self.current_index = -1
            self.playing = False
            self.position_ms = 0
            self._persist()

    def current_track(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if 0 <= self.current_index < len(self.queue):
                return dict(self.queue[self.current_index])
            return None

    def play(self) -> bool:
        with self._lock:
            if not self.queue:
                return False
            if self.current_index < 0:
                self.current_index = 0
            self.playing = True
            self._persist()
            return True

    def pause(self) -> None:
        with self._lock:
            self.playing = False
            self._persist()

    def toggle_play(self) -> bool:
        with self._lock:
            if self.playing:
                self.pause()
                return False
            return self.play()

    def next_track(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.queue:
                return None
            if self.repeat == "one":
                self.position_ms = 0
            elif self.current_index + 1 < len(self.queue):
                self.current_index += 1
                self.position_ms = 0
            elif self.repeat == "all":
                self.current_index = 0
                self.position_ms = 0
            else:
                self.playing = False
                self._persist()
                return None
            self._persist()
            return dict(self.queue[self.current_index])

    def prev_track(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.queue:
                return None
            if self.position_ms > 3000:
                self.position_ms = 0
            elif self.current_index > 0:
                self.current_index -= 1
                self.position_ms = 0
            elif self.repeat == "all":
                self.current_index = len(self.queue) - 1
                self.position_ms = 0
            else:
                self.position_ms = 0
            self._persist()
            return dict(self.queue[self.current_index])

    def seek(self, position_ms: int) -> int:
        with self._lock:
            pos = max(0, int(position_ms))
            tr = self.current_track()
            dur = int(tr.get("duration_ms", 0)) if tr else 0
            if dur > 0:
                pos = min(pos, dur)
            self.position_ms = pos
            self._persist()
            return pos

    def set_volume(self, volume: float) -> float:
        with self._lock:
            self.volume = round(max(0.0, min(1.0, float(volume))), 3)
            self._persist()
            return self.volume

    def toggle_mute(self) -> bool:
        with self._lock:
            self.muted = not self.muted
            self._persist()
            return self.muted

    def set_repeat(self, mode: str) -> str:
        m = str(mode or "off").strip().lower()
        if m not in self._REPEAT_MODES:
            raise ValueError(f"Invalid repeat mode {m!r}; expected one of {sorted(self._REPEAT_MODES)}")
        with self._lock:
            self.repeat = m
            self._persist()
            return self.repeat

    def set_shuffle(self, enabled: bool) -> bool:
        with self._lock:
            self.shuffle = bool(enabled)
            self._persist()
            return self.shuffle

    def set_rate(self, rate: float) -> float:
        with self._lock:
            self.rate = round(max(0.25, min(4.0, float(rate))), 2)
            self._persist()
            return self.rate


# ===========================================================================
# #156 encode_gif89a_frames (real LZW animated GIF89a)
# ===========================================================================

def _normalize_gif_frame(frame: Any, width: int, height: int) -> List[Tuple[int, int, int]]:
    expected = width * height
    if isinstance(frame, (bytes, bytearray, memoryview)):
        raw = bytes(frame)
        if len(raw) == expected * 3:
            return [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
        if len(raw) == expected * 4:
            return [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 4)]
        raise ValueError(f"Raw frame byte length {len(raw)} does not match {width}x{height} RGB/RGBA")
    rows = list(frame)
    if len(rows) == height and rows and isinstance(rows[0], (list, tuple)) and len(rows[0]) == width and isinstance(rows[0][0], (list, tuple)):
        pixels: List[Tuple[int, int, int]] = []
        for row in rows:
            for px in row:
                pixels.append((int(px[0]) & 0xFF, int(px[1]) & 0xFF, int(px[2]) & 0xFF))
        return pixels
    if len(rows) != expected:
        raise ValueError(f"Frame pixel count {len(rows)} != {expected}")
    return [(int(px[0]) & 0xFF, int(px[1]) & 0xFF, int(px[2]) & 0xFF) for px in rows]


def _lzw_compress_gif(indices: Sequence[int], min_code_size: int) -> bytes:
    """Variable-bit-width LSB-first GIF LZW compressor (RFC/CompuServe GIF89a spec)."""
    clear_code = 1 << min_code_size
    eoi_code = clear_code + 1
    code_size = min_code_size + 1
    next_code = eoi_code + 1
    max_table = 4096

    table: Dict[Tuple[int, ...], int] = {(i,): i for i in range(clear_code)}
    out = bytearray()
    bit_buf = 0
    bit_count = 0

    def _emit(code: int, nbits: int) -> None:
        nonlocal bit_buf, bit_count
        bit_buf |= code << bit_count
        bit_count += nbits
        while bit_count >= 8:
            out.append(bit_buf & 0xFF)
            bit_buf >>= 8
            bit_count -= 8

    _emit(clear_code, code_size)
    if not indices:
        _emit(eoi_code, code_size)
        if bit_count > 0:
            out.append(bit_buf & 0xFF)
        return bytes(out)

    w: Tuple[int, ...] = (indices[0],)
    for k in indices[1:]:
        wk = w + (k,)
        if wk in table:
            w = wk
        else:
            _emit(table[w], code_size)
            if next_code < max_table:
                table[wk] = next_code
                next_code += 1
                if next_code > (1 << code_size) and code_size < 12:
                    code_size += 1
            else:
                _emit(clear_code, code_size)
                table = {(i,): i for i in range(clear_code)}
                code_size = min_code_size + 1
                next_code = eoi_code + 1
            w = (k,)

    _emit(table[w], code_size)
    _emit(eoi_code, code_size)
    if bit_count > 0:
        out.append(bit_buf & 0xFF)
    return bytes(out)


def _pack_gif_subblocks(data: bytes) -> bytes:
    out = bytearray()
    pos = 0
    n = len(data)
    while pos < n:
        chunk = data[pos : pos + 255]
        out.append(len(chunk))
        out.extend(chunk)
        pos += len(chunk)
    out.append(0)
    return bytes(out)


def encode_gif89a_frames(
    frames: Sequence[Any],
    width: int,
    height: int,
    delay_cs: int = 10,
    *,
    loop: int = 0,
) -> bytes:
    """Encode RGB/RGBA frames into a real LZW-compressed animated ``GIF89a`` byte stream."""
    if isinstance(width, bool) or isinstance(height, bool) or not (1 <= width <= 4096) or not (1 <= height <= 4096):
        raise ValueError("width and height must be integers in 1..4096")
    if not frames:
        raise ValueError("At least one frame is required")
    delay = max(0, min(65535, int(delay_cs)))
    loop_count = max(0, min(65535, int(loop)))

    norm_frames = [_normalize_gif_frame(fr, width, height) for fr in frames]
    unique_colors: List[Tuple[int, int, int]] = []
    seen_colors: Set[Tuple[int, int, int]] = set()
    for fr in norm_frames:
        for px in fr:
            if px not in seen_colors:
                seen_colors.add(px)
                unique_colors.append(px)
                if len(unique_colors) > 256:
                    break
        if len(unique_colors) > 256:
            break

    if len(unique_colors) <= 256:
        palette = list(unique_colors)
        color_to_idx = {c: i for i, c in enumerate(palette)}
        use_quant = False
    else:
        # Deterministic 6x6x6 RGB cube (216 colors) + padding to 256.
        palette = [(r * 51, g * 51, b * 51) for r in range(6) for g in range(6) for b in range(6)]
        color_to_idx = {c: i for i, c in enumerate(palette)}
        use_quant = True

    min_entries = max(4, len(palette))
    gct_bits = 1
    while (1 << (gct_bits + 1)) < min_entries and gct_bits < 7:
        gct_bits += 1
    table_size = 1 << (gct_bits + 1)
    while len(palette) < table_size:
        palette.append((0, 0, 0))

    min_code_size = max(2, gct_bits + 1)
    # Header + Logical Screen Descriptor
    packed_lsd = 0x80 | (7 << 4) | gct_bits  # GCT flag=1, color res=8-bit(7), sort=0, size=gct_bits
    out = bytearray(b"GIF89a")
    out.extend(struct.pack("<HHBBB", width, height, packed_lsd, 0, 0))
    for r, g, b in palette[:table_size]:
        out.extend((r, g, b))

    # Netscape 2.0 Application Extension for looping animations
    if len(norm_frames) > 1 or loop_count >= 0:
        out.extend(b"\x21\xff\x0bNETSCAPE2.0\x03\x01")
        out.extend(struct.pack("<H", loop_count))
        out.append(0x00)

    for fr in norm_frames:
        if use_quant:
            indices = [
                (min(5, (r + 25) // 51) * 36) + (min(5, (g + 25) // 51) * 6) + min(5, (b + 25) // 51)
                for r, g, b in fr
            ]
        else:
            indices = [color_to_idx[px] for px in fr]
        # Graphic Control Extension (disposal=2 restore bg, no transparency)
        out.extend(struct.pack("<BBBBHBB", 0x21, 0xF9, 0x04, 0x08, delay, 0x00, 0x00))
        # Image Descriptor
        out.extend(struct.pack("<BHHHHB", 0x2C, 0, 0, width, height, 0x00))
        out.append(min_code_size)
        lzw_bytes = _lzw_compress_gif(indices, min_code_size)
        out.extend(_pack_gif_subblocks(lzw_bytes))

    out.append(0x3B)  # Trailer ';'
    return bytes(out)


# ===========================================================================
# #157 measure_pcm16_loudness_lufs / apply_replaygain_pcm16
# ===========================================================================

def _bs1770_biquad_coeffs(sample_rate: float) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """Compute ITU-R BS.1770-4 K-weighting pre-filter & RLB high-pass biquad coefficients."""
    fs = float(sample_rate)
    # Stage 1: high-shelf filter
    f0 = 1681.974450955533
    g_db = 3.999843853973347
    q = 0.7071752369554196
    k = math.tan(math.pi * f0 / fs)
    vh = 10.0 ** (g_db / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    stage1 = (
        (vh + vb * k / q + k * k) / a0,
        2.0 * (k * k - vh) / a0,
        (vh - vb * k / q + k * k) / a0,
        2.0 * (k * k - 1.0) / a0,
        (1.0 - k / q + k * k) / a0,
    )
    # Stage 2: RLB high-pass filter
    f0_2 = 38.13547087602444
    q2 = 0.5003270373238773
    k2 = math.tan(math.pi * f0_2 / fs)
    a0_2 = 1.0 + k2 / q2 + k2 * k2
    stage2 = (
        1.0,
        -2.0,
        1.0,
        2.0 * (k2 * k2 - 1.0) / a0_2,
        (1.0 - k2 / q2 + k2 * k2) / a0_2,
    )
    return stage1, stage2


def _apply_biquad(samples: Sequence[float], coeffs: Tuple[float, ...]) -> List[float]:
    b0, b1, b2, a1, a2 = coeffs
    x1 = x2 = y1 = y2 = 0.0
    out: List[float] = []
    for x in samples:
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1 = x1, x
        y2, y1 = y1, y
        out.append(y)
    return out


def measure_pcm16_loudness_lufs(
    pcm_bytes: bytes,
    sample_rate: int = 48000,
    *,
    channels: int = 1,
) -> Dict[str, Any]:
    """Measure integrated loudness (ITU-R BS.1770-4 K-weighted LUFS), RMS, and peak dBFS."""
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if channels not in (1, 2):
        raise ValueError("channels must be 1 or 2")
    raw = bytes(pcm_bytes)
    frame_bytes = 2 * channels
    if len(raw) % frame_bytes != 0:
        raise ValueError("pcm_bytes length must be aligned to 16-bit sample frames")
    sample_count = len(raw) // 2
    if sample_count == 0:
        return {
            "lufs": -70.0,
            "rms_dbfs": -120.0,
            "peak_dbfs": -120.0,
            "sample_count": 0,
            "duration_s": 0.0,
            "is_silence": True,
        }
    ints = struct.unpack(f"<{sample_count}h", raw)
    peak = max(abs(v) for v in ints) / 32768.0
    sq_sum = sum((v / 32768.0) ** 2 for v in ints)
    rms = math.sqrt(sq_sum / sample_count)
    if peak == 0.0:
        return {
            "lufs": -70.0,
            "rms_dbfs": -120.0,
            "peak_dbfs": -120.0,
            "sample_count": sample_count,
            "duration_s": round(sample_count / (sample_rate * channels), 4),
            "is_silence": True,
        }

    s1, s2 = _bs1770_biquad_coeffs(sample_rate)
    chan_filtered: List[List[float]] = []
    for ch in range(channels):
        ch_samples = [ints[i] / 32768.0 for i in range(ch, sample_count, channels)]
        chan_filtered.append(_apply_biquad(_apply_biquad(ch_samples, s1), s2))

    n_frames = len(chan_filtered[0])
    block_len = int(round(0.4 * sample_rate))
    hop_len = max(1, int(round(0.1 * sample_rate)))
    if n_frames < block_len:
        ms = sum(sum(x * x for x in ch) / max(1, n_frames) for ch in chan_filtered)
        lufs = -0.691 + 10.0 * math.log10(max(ms, 1e-12))
    else:
        block_energies: List[float] = []
        for start in range(0, n_frames - block_len + 1, hop_len):
            ms = sum(
                sum(ch[i] * ch[i] for i in range(start, start + block_len)) / block_len
                for ch in chan_filtered
            )
            block_energies.append(ms)
        abs_thresh = 10.0 ** ((-70.0 + 0.691) / 10.0)
        gated = [e for e in block_energies if e >= abs_thresh]
        if not gated:
            lufs = -70.0
        else:
            ungated_mean = sum(gated) / len(gated)
            rel_thresh = ungated_mean * (10.0 ** (-10.0 / 10.0))
            final_blocks = [e for e in gated if e >= rel_thresh]
            mean_e = sum(final_blocks) / max(1, len(final_blocks))
            lufs = -0.691 + 10.0 * math.log10(max(mean_e, 1e-12))

    return {
        "lufs": round(max(-70.0, lufs), 2),
        "rms_dbfs": round(20.0 * math.log10(max(rms, 1e-6)), 2),
        "peak_dbfs": round(20.0 * math.log10(max(peak, 1e-6)), 2),
        "sample_count": sample_count,
        "duration_s": round(n_frames / sample_rate, 4),
        "is_silence": False,
    }


def apply_replaygain_pcm16(
    pcm_bytes: bytes,
    target_lufs: float = -14.0,
    *,
    sample_rate: int = 48000,
    channels: int = 1,
    peak_limit_db: float = -1.0,
) -> bytes:
    """Apply loudness-normalized ReplayGain with peak ceiling protection to PCM16 audio."""
    raw = bytes(pcm_bytes)
    stats = measure_pcm16_loudness_lufs(raw, sample_rate=sample_rate, channels=channels)
    if stats["is_silence"] or stats["sample_count"] == 0:
        return raw
    gain_db = float(target_lufs) - float(stats["lufs"])
    # Prevent clipping beyond peak_limit_db.
    max_gain_db = float(peak_limit_db) - float(stats["peak_dbfs"])
    effective_gain_db = min(gain_db, max_gain_db)
    scale = 10.0 ** (effective_gain_db / 20.0)
    ints = struct.unpack(f"<{stats['sample_count']}h", raw)
    out = [max(-32768, min(32767, int(round(v * scale)))) for v in ints]
    return struct.pack(f"<{len(out)}h", *out)


# ===========================================================================
# #192 PluginSandboxRunner
# ===========================================================================

class PluginSandboxRunner:
    """Bounded subprocess JSON runner with env stripping, timeout, and output caps."""

    def __init__(
        self,
        *,
        allowed_env_keys: Optional[Iterable[str]] = None,
        timeout_s: float = 5.0,
        max_output_bytes: int = 262144,
        memory_limit_mb: int = 128,
        allowed_executables: Optional[Iterable[str]] = None,
    ) -> None:
        self.allowed_env_keys: Set[str] = {str(k) for k in (allowed_env_keys or ())}
        self.timeout_s = max(0.1, min(60.0, float(timeout_s)))
        self.max_output_bytes = max(1024, int(max_output_bytes))
        self.memory_limit_mb = max(16, int(memory_limit_mb))
        self.allowed_executables: Optional[Set[str]] = (
            {os.path.basename(str(x)).lower() for x in allowed_executables}
            if allowed_executables is not None
            else None
        )

    def build_sanitized_env(self, extra_env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
        env: Dict[str, str] = {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        }
        keep = set(_SAFE_ENV_KEYS_DEFAULT) | self.allowed_env_keys
        if sys.platform == "win32":
            keep.update({"SYSTEMROOT", "WINDIR"})
        for key in keep:
            val = os.environ.get(key)
            if val is not None:
                env[key] = val
        if extra_env:
            for k, v in extra_env.items():
                if k in self.allowed_env_keys:
                    env[str(k)] = str(v)
        return env

    def run_json(
        self,
        cmd: Sequence[str],
        payload: Any = None,
        *,
        cwd: Optional[str | Path] = None,
        timeout_s: Optional[float] = None,
        extra_env: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        argv = [str(a) for a in cmd]
        if not argv or any("\x00" in a for a in argv):
            raise ValueError("cmd must be a non-empty sequence of strings without NUL bytes")
        if self.allowed_executables is not None:
            exe_base = os.path.basename(argv[0]).lower()
            if exe_base not in self.allowed_executables:
                raise PermissionError(f"Executable {exe_base!r} is not in sandbox allowlist")
        eff_timeout = max(0.1, min(60.0, float(timeout_s if timeout_s is not None else self.timeout_s)))
        env = self.build_sanitized_env(extra_env)
        stdin_bytes = json.dumps(payload).encode("utf-8") if payload is not None else b""

        preexec_fn: Optional[Callable[[], None]] = None
        memory_enforced = False
        if _posix_resource is not None:
            limit_bytes = self.memory_limit_mb * 1024 * 1024

            def _apply_limits() -> None:
                try:
                    _posix_resource.setrlimit(_posix_resource.RLIMIT_AS, (limit_bytes, limit_bytes))
                except (OSError, ValueError):
                    pass

            preexec_fn = _apply_limits
            memory_enforced = True

        t0 = time.monotonic()
        popen_kwargs: Dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": env,
            "cwd": str(cwd) if cwd is not None else None,
            "shell": False,
        }
        if preexec_fn is not None:
            popen_kwargs["preexec_fn"] = preexec_fn
        elif sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.Popen(argv, **popen_kwargs)
        timed_out = False
        try:
            stdout_b, stderr_b = proc.communicate(input=stdin_bytes, timeout=eff_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            stdout_b, stderr_b = proc.communicate()

        dur_ms = round((time.monotonic() - t0) * 1000.0, 2)
        truncated = len(stdout_b) > self.max_output_bytes or len(stderr_b) > self.max_output_bytes
        stdout_b = stdout_b[: self.max_output_bytes]
        stderr_s = stderr_b[: self.max_output_bytes].decode("utf-8", errors="replace")

        result: Any = None
        json_ok = False
        if not timed_out and not truncated and stdout_b.strip():
            try:
                result = json.loads(stdout_b.decode("utf-8"))
                json_ok = True
            except (UnicodeDecodeError, ValueError):
                json_ok = False

        return {
            "ok": (not timed_out) and (not truncated) and proc.returncode == 0 and json_ok,
            "returncode": proc.returncode,
            "result": result,
            "stdout_preview": stdout_b[:512].decode("utf-8", errors="replace"),
            "stderr": stderr_s,
            "timed_out": timed_out,
            "truncated": truncated,
            "duration_ms": dur_ms,
            "memory_limit_mb": self.memory_limit_mb,
            "memory_enforced": memory_enforced,
        }


# ===========================================================================
# #340 ZimArchiveReader / build_minimal_zim_bytes (Kiwix openZIM format)
# ===========================================================================

_ZIM_MAGIC = b"ZIM\x04"
_ZIM_HEADER_STRUCT = struct.Struct("<4sHH16sIIQQQQIIQ")  # 80 bytes
_ZIM_DIR_CONTENT_STRUCT = struct.Struct("<HBBIII")  # 16 bytes
_ZIM_DIR_REDIRECT_STRUCT = struct.Struct("<HBBII")  # 12 bytes
_ZIM_NO_PAGE = 0xFFFFFFFF


def build_minimal_zim_bytes(
    entries: Sequence[Mapping[str, Any]],
    *,
    main_page_url: Optional[str] = None,
    compressed: bool = False,
) -> bytes:
    """Build a spec-compliant minimal Kiwix ZIM binary archive for testing and offline packing."""
    norm_entries = list(entries or ())
    mime_list: List[str] = []
    mime_to_idx: Dict[str, int] = {}
    blobs: List[bytes] = []
    dir_specs: List[Dict[str, Any]] = []

    for ent in norm_entries:
        url = str(ent["url"])
        title = str(ent.get("title", url))
        ns = str(ent.get("namespace", "C"))[:1].encode("ascii", errors="replace") or b"C"
        if "redirect_to" in ent and ent["redirect_to"] is not None:
            dir_specs.append({
                "kind": "redirect",
                "url": url,
                "title": title,
                "ns": ns,
                "redirect_to": str(ent["redirect_to"]),
            })
        else:
            mime = str(ent.get("mime", "text/html"))
            if mime not in mime_to_idx:
                mime_to_idx[mime] = len(mime_list)
                mime_list.append(mime)
            raw_content = ent.get("content", b"")
            if isinstance(raw_content, str):
                content_b = raw_content.encode("utf-8")
            else:
                content_b = bytes(raw_content)
            blob_idx = len(blobs)
            blobs.append(content_b)
            dir_specs.append({
                "kind": "content",
                "url": url,
                "title": title,
                "ns": ns,
                "mime_idx": mime_to_idx[mime],
                "blob_idx": blob_idx,
            })

    # Sort directory entries by (namespace, url) per ZIM spec.
    dir_specs.sort(key=lambda d: (d["ns"], d["url"].encode("utf-8")))
    url_to_index: Dict[str, int] = {d["url"]: i for i, d in enumerate(dir_specs)}

    mime_section = b"".join(m.encode("utf-8") + b"\x00" for m in mime_list) + b"\x00"
    dir_blobs: List[bytes] = []
    for d in dir_specs:
        url_b = d["url"].encode("utf-8") + b"\x00"
        title_b = d["title"].encode("utf-8") + b"\x00"
        if d["kind"] == "redirect":
            redir_idx = url_to_index.get(d["redirect_to"], 0)
            hdr = _ZIM_DIR_REDIRECT_STRUCT.pack(0xFFFF, 0, d["ns"][0], 0, redir_idx)
        else:
            hdr = _ZIM_DIR_CONTENT_STRUCT.pack(d["mime_idx"], 0, d["ns"][0], 0, 0, d["blob_idx"])
        dir_blobs.append(hdr + url_b + title_b)

    # Single cluster containing all content blobs
    cluster_blobs: List[bytes] = []
    if blobs:
        num_blobs = len(blobs)
        table_size = (num_blobs + 1) * 4
        offsets: List[int] = []
        cursor = table_size
        for b in blobs:
            offsets.append(cursor)
            cursor += len(b)
        offsets.append(cursor)
        payload = b"".join(struct.pack("<I", off) for off in offsets) + b"".join(blobs)
        if compressed:
            cluster_blobs.append(bytes([4]) + lzma.compress(payload, format=lzma.FORMAT_XZ))
        else:
            cluster_blobs.append(bytes([1]) + payload)

    article_count = len(dir_blobs)
    cluster_count = len(cluster_blobs)
    mime_list_pos = _ZIM_HEADER_STRUCT.size
    url_ptr_pos = mime_list_pos + len(mime_section)
    title_ptr_pos = url_ptr_pos + article_count * 8
    cluster_ptr_pos = title_ptr_pos + article_count * 4
    dir_start_pos = cluster_ptr_pos + cluster_count * 8

    url_ptrs: List[int] = []
    pos = dir_start_pos
    for db in dir_blobs:
        url_ptrs.append(pos)
        pos += len(db)
    cluster_ptrs: List[int] = []
    for cb in cluster_blobs:
        cluster_ptrs.append(pos)
        pos += len(cb)
    checksum_pos = pos

    title_indices = sorted(range(article_count), key=lambda i: dir_specs[i]["title"].lower())
    main_page_idx = url_to_index.get(main_page_url, _ZIM_NO_PAGE) if main_page_url else _ZIM_NO_PAGE
    zim_uuid = hashlib.sha256(b"xeno-zim-v12").digest()[:16]

    header = _ZIM_HEADER_STRUCT.pack(
        _ZIM_MAGIC,
        6,
        0,
        zim_uuid,
        article_count,
        cluster_count,
        url_ptr_pos,
        title_ptr_pos,
        cluster_ptr_pos,
        mime_list_pos,
        main_page_idx,
        _ZIM_NO_PAGE,
        checksum_pos,
    )
    body = bytearray(header)
    body.extend(mime_section)
    for ptr in url_ptrs:
        body.extend(struct.pack("<Q", ptr))
    for tidx in title_indices:
        body.extend(struct.pack("<I", tidx))
    for cptr in cluster_ptrs:
        body.extend(struct.pack("<Q", cptr))
    for db in dir_blobs:
        body.extend(db)
    for cb in cluster_blobs:
        body.extend(cb)
    checksum = hashlib.md5(bytes(body)).digest()
    body.extend(checksum)
    return bytes(body)


class ZimArchiveReader:
    """Bounds-checked reader for Kiwix openZIM header, directory entries, and clusters."""

    def __init__(self, source: Union[str, Path, bytes, bytearray]) -> None:
        self._owns_bytes = True
        if isinstance(source, (bytes, bytearray)):
            self._data = bytes(source)
        else:
            p = Path(source)
            self._data = p.read_bytes()
        if len(self._data) < _ZIM_HEADER_STRUCT.size:
            raise ValueError("ZIM archive is truncated (< 80-byte header)")
        fields = _ZIM_HEADER_STRUCT.unpack_from(self._data, 0)
        if fields[0] != _ZIM_MAGIC:
            raise ValueError(f"Invalid ZIM magic: {fields[0]!r}")
        self.header: Dict[str, Any] = {
            "magic": fields[0].decode("latin-1"),
            "major_version": fields[1],
            "minor_version": fields[2],
            "uuid": fields[3].hex(),
            "article_count": fields[4],
            "cluster_count": fields[5],
            "url_ptr_pos": fields[6],
            "title_ptr_pos": fields[7],
            "cluster_ptr_pos": fields[8],
            "mime_list_pos": fields[9],
            "main_page": fields[10],
            "layout_page": fields[11],
            "checksum_pos": fields[12],
        }
        self._validate_header_bounds()
        self.mime_types = self._read_mime_list()
        self._entries = self._read_directory_entries()

    def __enter__(self) -> "ZimArchiveReader":
        return self

    def __exit__(self, *_exc: Any) -> None:
        return None

    def _validate_header_bounds(self) -> None:
        size = len(self._data)
        h = self.header
        if h["url_ptr_pos"] + h["article_count"] * 8 > size:
            raise ValueError("ZIM urlPtrPos table exceeds file bounds")
        if h["cluster_ptr_pos"] + h["cluster_count"] * 8 > size:
            raise ValueError("ZIM clusterPtrPos table exceeds file bounds")
        if h["mime_list_pos"] >= size:
            raise ValueError("ZIM mimeListPos exceeds file bounds")
        if h["checksum_pos"] + 16 > size:
            raise ValueError("ZIM checksumPos exceeds file bounds")

    def _read_cstr(self, pos: int) -> Tuple[bytes, int]:
        end = self._data.find(b"\x00", pos)
        if end == -1:
            raise ValueError(f"Unterminated C-string at offset {pos}")
        return self._data[pos:end], end + 1

    def _read_mime_list(self) -> List[str]:
        pos = int(self.header["mime_list_pos"])
        mimes: List[str] = []
        while pos < len(self._data):
            raw, pos = self._read_cstr(pos)
            if not raw:
                break
            mimes.append(raw.decode("utf-8", errors="replace"))
        return mimes

    def _read_directory_entries(self) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        url_ptr_pos = int(self.header["url_ptr_pos"])
        size = len(self._data)
        for i in range(int(self.header["article_count"])):
            ptr = struct.unpack_from("<Q", self._data, url_ptr_pos + i * 8)[0]
            if ptr + 4 > size:
                raise ValueError(f"Directory pointer {i} out of bounds")
            mime_idx = struct.unpack_from("<H", self._data, ptr)[0]
            if mime_idx == 0xFFFF:
                if ptr + _ZIM_DIR_REDIRECT_STRUCT.size > size:
                    raise ValueError("Truncated ZIM redirect directory entry")
                _, param_len, ns_byte, revision, redir_idx = _ZIM_DIR_REDIRECT_STRUCT.unpack_from(self._data, ptr)
                cur = ptr + _ZIM_DIR_REDIRECT_STRUCT.size
                url_b, cur = self._read_cstr(cur)
                title_b, cur = self._read_cstr(cur)
                url = url_b.decode("utf-8", errors="replace")
                title = title_b.decode("utf-8", errors="replace") or url
                entries.append({
                    "index": i,
                    "is_redirect": True,
                    "mime": None,
                    "namespace": chr(ns_byte),
                    "revision": revision,
                    "redirect_index": redir_idx,
                    "url": url,
                    "title": title,
                })
            else:
                if ptr + _ZIM_DIR_CONTENT_STRUCT.size > size:
                    raise ValueError("Truncated ZIM content directory entry")
                _, param_len, ns_byte, revision, cluster_no, blob_no = _ZIM_DIR_CONTENT_STRUCT.unpack_from(self._data, ptr)
                cur = ptr + _ZIM_DIR_CONTENT_STRUCT.size
                url_b, cur = self._read_cstr(cur)
                title_b, cur = self._read_cstr(cur)
                url = url_b.decode("utf-8", errors="replace")
                title = title_b.decode("utf-8", errors="replace") or url
                mime = self.mime_types[mime_idx] if mime_idx < len(self.mime_types) else "application/octet-stream"
                entries.append({
                    "index": i,
                    "is_redirect": False,
                    "mime": mime,
                    "namespace": chr(ns_byte),
                    "revision": revision,
                    "cluster_number": cluster_no,
                    "blob_number": blob_no,
                    "url": url,
                    "title": title,
                })
            _ = param_len
        return entries

    def _read_cluster_blob(self, cluster_no: int, blob_no: int) -> bytes:
        c_count = int(self.header["cluster_count"])
        if not (0 <= cluster_no < c_count):
            raise IndexError(f"Cluster number {cluster_no} out of range")
        c_ptr_pos = int(self.header["cluster_ptr_pos"])
        start = struct.unpack_from("<Q", self._data, c_ptr_pos + cluster_no * 8)[0]
        if cluster_no + 1 < c_count:
            end = struct.unpack_from("<Q", self._data, c_ptr_pos + (cluster_no + 1) * 8)[0]
        else:
            end = int(self.header["checksum_pos"])
        if start >= end or end > len(self._data):
            raise ValueError("Invalid ZIM cluster bounds")
        info = self._data[start]
        comp_type = info & 0x0F
        is_extended = bool(info & 0x10)
        raw_cluster = self._data[start + 1 : end]
        if comp_type in (0, 1):
            payload = raw_cluster
        elif comp_type == 4:
            payload = lzma.decompress(raw_cluster)
        else:
            raise NotImplementedError(f"Unsupported ZIM cluster compression type: {comp_type}")
        off_size = 8 if is_extended else 4
        fmt = "<Q" if is_extended else "<I"
        if len(payload) < off_size * 2:
            raise ValueError("ZIM cluster offset table truncated")
        first_off = struct.unpack_from(fmt, payload, 0)[0]
        if first_off % off_size != 0 or first_off > len(payload):
            raise ValueError("Invalid ZIM cluster first offset")
        num_blobs = (first_off // off_size) - 1
        if not (0 <= blob_no < num_blobs):
            raise IndexError(f"Blob number {blob_no} out of range (0..{num_blobs - 1})")
        b_start = struct.unpack_from(fmt, payload, blob_no * off_size)[0]
        b_end = struct.unpack_from(fmt, payload, (blob_no + 1) * off_size)[0]
        if b_start > b_end or b_end > len(payload):
            raise ValueError("Invalid ZIM blob slice bounds")
        return payload[b_start:b_end]

    @property
    def entry_count(self) -> int:
        return len(self._entries)

    def verify_checksum(self) -> bool:
        cpos = int(self.header["checksum_pos"])
        stored = self._data[cpos : cpos + 16]
        calc = hashlib.md5(self._data[:cpos]).digest()
        return stored == calc

    def list_entries(self) -> List[Dict[str, Any]]:
        return [dict(e) for e in self._entries]

    def get_entry(self, url: str, *, namespace: Optional[str] = None) -> Optional[Dict[str, Any]]:
        for ent in self._entries:
            if ent["url"] == url and (namespace is None or ent["namespace"] == namespace):
                return dict(ent)
        return None

    def get_content(self, url: str, *, namespace: Optional[str] = None, follow_redirects: bool = True) -> Optional[bytes]:
        ent = self.get_entry(url, namespace=namespace)
        if ent is None:
            return None
        seen: Set[int] = set()
        while ent["is_redirect"]:
            if not follow_redirects:
                return None
            idx = int(ent["redirect_index"])
            if idx in seen or not (0 <= idx < len(self._entries)):
                return None
            seen.add(idx)
            ent = dict(self._entries[idx])
        return self._read_cluster_blob(int(ent["cluster_number"]), int(ent["blob_number"]))

    def get_main_page(self) -> Optional[Dict[str, Any]]:
        mp = int(self.header["main_page"])
        if mp == _ZIM_NO_PAGE or not (0 <= mp < len(self._entries)):
            return None
        ent = dict(self._entries[mp])
        content = self.get_content(ent["url"], namespace=ent["namespace"])
        ent["content"] = content
        return ent

    def search_titles(self, query: str) -> List[Dict[str, Any]]:
        q_low = str(query or "").strip().lower()
        if not q_low:
            return []
        return [dict(e) for e in self._entries if q_low in e["title"].lower() or q_low in e["url"].lower()]


# ===========================================================================
# #364 VoiceCommandRouter
# ===========================================================================

_VOICE_PATTERNS: List[Tuple[str, str, str]] = [
    # (intent, lang, regex)
    ("navigate", "en", r"^(?:go to|open|navigate to)\s+(?P<target>.+)$"),
    ("navigate", "fr", r"^(?:va sur|aller sur|ouvre|ouvrir)\s+(?P<target>.+)$"),
    ("search", "en", r"^(?:search for|search|look up)\s+(?P<query>.+)$"),
    ("search", "fr", r"^(?:recherche|cherche|rechercher)\s+(?P<query>.+)$"),
    ("new_tab", "en", r"^(?:open )?new tab$"),
    ("new_tab", "fr", r"^(?:ouvre un |ouvrir un )?nouvel onglet$"),
    ("close_tab", "en", r"^close(?: this| the)? tab$"),
    ("close_tab", "fr", r"^ferme(?:r)?(?: l'| cet )?onglet$"),
    ("reload", "en", r"^(?:reload|refresh)(?: page| tab)?$"),
    ("reload", "fr", r"^(?:recharge(?:r)?|actualise(?:r)?)(?: la page)?$"),
    ("back", "en", r"^(?:go )?back$"),
    ("back", "fr", r"^(?:retour|page precedente)$"),
    ("forward", "en", r"^(?:go )?forward$"),
    ("forward", "fr", r"^(?:avance(?:r)?|page suivante)$"),
    ("bookmark", "en", r"^(?:bookmark|save)(?: this| the)? page$"),
    ("bookmark", "fr", r"^(?:ajoute(?:r)? aux favoris|met(?:s)? en favori)$"),
    ("zoom_in", "en", r"^zoom in$"),
    ("zoom_in", "fr", r"^zoom(?:er)? avant$"),
    ("zoom_out", "en", r"^zoom out$"),
    ("zoom_out", "fr", r"^zoom(?:er)? arriere$"),
    ("zoom_reset", "en", r"^(?:reset zoom|normal zoom)$"),
    ("zoom_reset", "fr", r"^(?:reinitialise(?:r)? le zoom|zoom normal)$"),
    ("scroll_down", "en", r"^scroll down$"),
    ("scroll_down", "fr", r"^(?:descend(?:s|re)?|defiler vers le bas)$"),
    ("scroll_up", "en", r"^scroll up$"),
    ("scroll_up", "fr", r"^(?:monte(?:r)?|defiler vers le haut)$"),
    ("mute", "en", r"^mute(?: tab| audio)?$"),
    ("mute", "fr", r"^(?:coupe(?:r)? le son|muet)$"),
    ("unmute", "en", r"^unmute(?: tab| audio)?$"),
    ("unmute", "fr", r"^reactive(?:r)? le son$"),
    ("find", "en", r"^find\s+(?P<query>.+)$"),
    ("find", "fr", r"^trouve(?:r)?\s+(?P<query>.+)$"),
    ("open_settings", "en", r"^(?:open )?settings$"),
    ("open_settings", "fr", r"^(?:ouvre(?:r)? les |ouvrir les )?parametres$"),
    ("read_aloud", "en", r"^read(?: this| the)?(?: page)? aloud$"),
    ("read_aloud", "fr", r"^lis(?: la page)? a voix haute$"),
    ("dark_mode", "en", r"^(?:enable |switch to )?dark mode$"),
    ("dark_mode", "fr", r"^(?:active(?:r)? le )?mode sombre$"),
    ("light_mode", "en", r"^(?:enable |switch to )?light mode$"),
    ("light_mode", "fr", r"^(?:active(?:r)? le )?mode clair$"),
    ("screenshot", "en", r"^(?:take(?: a)? )?screenshot$"),
    ("screenshot", "fr", r"^(?:prends une |faire une )?capture(?: d'ecran)?$"),
]


class VoiceCommandRouter:
    """Deterministic multilingual EN/FR hands-free browser command router."""

    def __init__(self) -> None:
        self._compiled: List[Tuple[str, str, re.Pattern[str]]] = [
            (intent, lang, re.compile(pat, re.IGNORECASE))
            for intent, lang, pat in _VOICE_PATTERNS
        ]

    def match(self, utterance: str) -> Dict[str, Any]:
        raw = str(utterance or "").strip()
        norm = _strip_accents(raw).lower()
        norm = re.sub(r"[.!?,;]+$", "", norm).strip()
        norm = re.sub(r"\s+", " ", norm)
        if not norm:
            return {"matched": False, "intent": None, "lang": None, "args": {}, "confidence": 0.0, "raw": raw}

        # Check specific non-parameterized phrases first if they collide with "open ..." / "search ..."
        for intent, lang, pat in self._compiled:
            if intent in ("navigate", "search", "find"):
                continue
            m = pat.match(norm)
            if m:
                return {
                    "matched": True,
                    "intent": intent,
                    "lang": lang,
                    "args": {k: v.strip() for k, v in m.groupdict().items() if v},
                    "confidence": 0.98,
                    "raw": raw,
                }
        for intent, lang, pat in self._compiled:
            if intent not in ("navigate", "search", "find"):
                continue
            m = pat.match(norm)
            if m:
                args = {k: v.strip() for k, v in m.groupdict().items() if v}
                return {
                    "matched": True,
                    "intent": intent,
                    "lang": lang,
                    "args": args,
                    "confidence": 0.92,
                    "raw": raw,
                }
        return {"matched": False, "intent": None, "lang": None, "args": {}, "confidence": 0.0, "raw": raw}


# ===========================================================================
# #373 DictationEngine
# ===========================================================================

_DICTATION_TOKENS: List[Tuple[str, str]] = [
    ("point d'interrogation", "?"),
    ("point d'exclamation", "!"),
    ("nouveau paragraphe", "\n\n"),
    ("nouvelle ligne", "\n"),
    ("question mark", "?"),
    ("exclamation mark", "!"),
    ("exclamation point", "!"),
    ("new paragraph", "\n\n"),
    ("new line", "\n"),
    ("point-virgule", ";"),
    ("deux points", ":"),
    ("full stop", "."),
    ("semicolon", ";"),
    ("open quote", '"'),
    ("close quote", '"'),
    ("open paren", "("),
    ("close paren", ")"),
    ("open parenthesis", "("),
    ("close parenthesis", ")"),
    ("virgule", ","),
    ("period", "."),
    ("comma", ","),
    ("colon", ":"),
    ("point", "."),
    ("dash", "—"),
    ("tiret", "—"),
]


class DictationEngine:
    """Punctuation and voice-token post-processor for long dictation inputs."""

    def __init__(self) -> None:
        self._buffer: str = ""
        self._token_re = re.compile(
            r"(?i)(?<!\w)(" + "|".join(re.escape(k) for k, _ in sorted(_DICTATION_TOKENS, key=lambda x: -len(x[0]))) + r")(?!\w)"
        )
        self._token_map = {k.lower(): v for k, v in _DICTATION_TOKENS}

    def reset(self) -> None:
        self._buffer = ""

    def get_text(self) -> str:
        return self._buffer

    def append(self, chunk: str) -> str:
        combined = f"{self._buffer} {chunk}".strip() if self._buffer else str(chunk or "")
        self._buffer = self.process(combined)
        return self._buffer

    def process(self, text: str) -> str:
        raw = str(text or "").strip()
        if not raw:
            return ""
        # Handle inline undo tokens ("undo that", "scratch that") removing prior word.
        raw = re.sub(r"(?i)\s*\S+\s+(?:undo that|scratch that)\b", "", raw)
        # Replace spoken punctuation phrases
        out = self._token_re.sub(lambda m: f" {self._token_map[m.group(0).lower()]} ", raw)
        # Collapse extra spaces around punctuation
        out = re.sub(r"[ \t]+([.,?!:;)])", r"\1", out)
        out = re.sub(r"([(\"])[ \t]+", r"\1", out)
        out = re.sub(r"[ \t]+(\n)", r"\1", out)
        out = re.sub(r"(\n)[ \t]+", r"\1", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        # Ensure single space after punctuation when followed by word char
        out = re.sub(r"([.,?!:;])([^\s\n\"')\]])", r"\1 \2", out)
        # Auto-capitalize start and after sentence terminators / newlines
        result_chars = list(out.strip())
        cap_next = True
        for i, ch in enumerate(result_chars):
            if cap_next and ch.isalpha():
                result_chars[i] = ch.upper()
                cap_next = False
            elif ch in ".!?\n":
                cap_next = True
            elif not ch.isspace() and ch not in "\"'(":
                cap_next = False
        return "".join(result_chars)


# ===========================================================================
# #378 VoiceMemoStore
# ===========================================================================

_XAUD_MAGIC = b"XAUD"
_XAUD_VERSION = 1


class VoiceMemoStore:
    """Local ``.xaud`` / ``.wav`` voice memo store linked to validated URL origins."""

    def __init__(self, dir_path: str | Path) -> None:
        self.dir_path = Path(dir_path).resolve()
        self.dir_path.mkdir(parents=True, exist_ok=True)
        self._index_path = self.dir_path / "index.json"
        self._lock = threading.RLock()
        self._index: Dict[str, Dict[str, Any]] = {}
        self._load_index()

    def _load_index(self) -> None:
        with self._lock:
            if self._index_path.is_file():
                self._index = dict(json.loads(self._index_path.read_text(encoding="utf-8")).get("memos", {}))
            else:
                self._index = {}

    def _save_index(self) -> None:
        _atomic_write_json(self._index_path, {"version": 1, "memos": self._index})

    def _safe_memo_path(self, memo_id: str, ext: str) -> Path:
        if not _MEMO_ID_RE.match(memo_id):
            raise ValueError(f"Unsafe memo_id rejected: {memo_id!r}")
        if ext not in ("xaud", "wav"):
            raise ValueError(f"Unsupported memo format: {ext!r}")
        base_real = os.path.realpath(str(self.dir_path))
        target = self.dir_path / f"{memo_id}.{ext}"
        target_real = os.path.realpath(str(target))
        if os.path.commonpath([base_real, target_real]) != base_real:
            raise ValueError("Path traversal rejected in VoiceMemoStore")
        return Path(target_real)

    def save_memo(
        self,
        audio_bytes: bytes,
        origin: str,
        *,
        fmt: str = "xaud",
        title: str = "",
        memo_id: Optional[str] = None,
        sample_rate: int = 22050,
        channels: int = 1,
        duration_ms: int = 0,
    ) -> Dict[str, Any]:
        clean_origin = _validate_origin_url(origin)
        ext = str(fmt or "xaud").strip().lower().lstrip(".")
        mid = memo_id if memo_id is not None else uuid.uuid4().hex
        path = self._safe_memo_path(mid, ext)
        payload = bytes(audio_bytes)
        if not payload:
            raise ValueError("audio_bytes must be non-empty")
        digest = hashlib.sha256(payload).hexdigest()
        created_ts = time.time()
        meta: Dict[str, Any] = {
            "memo_id": mid,
            "origin": clean_origin,
            "title": str(title or f"Memo {mid[:8]}"),
            "format": ext,
            "filename": path.name,
            "sample_rate": int(sample_rate),
            "channels": int(channels),
            "duration_ms": max(0, int(duration_ms)),
            "audio_bytes": len(payload),
            "sha256": digest,
            "created_ts": created_ts,
        }
        if ext == "xaud":
            hdr_b = json.dumps(meta, separators=(",", ":"), sort_keys=True).encode("utf-8")
            disk_bytes = _XAUD_MAGIC + bytes([_XAUD_VERSION]) + struct.pack("<I", len(hdr_b)) + hdr_b + payload
        else:
            disk_bytes = payload
        with self._lock:
            fd, tmp_name = tempfile.mkstemp(prefix=".memo_", suffix=f".{ext}", dir=str(self.dir_path))
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(disk_bytes)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
            self._index[mid] = meta
            self._save_index()
        return dict(meta)

    def get_memo(self, memo_id: str) -> Optional[Dict[str, Any]]:
        if not _MEMO_ID_RE.match(str(memo_id or "")):
            raise ValueError(f"Unsafe memo_id rejected: {memo_id!r}")
        with self._lock:
            meta = self._index.get(memo_id)
            return dict(meta) if meta is not None else None

    def read_audio(self, memo_id: str) -> bytes:
        meta = self.get_memo(memo_id)
        if meta is None:
            raise KeyError(f"Unknown memo_id: {memo_id!r}")
        path = self._safe_memo_path(memo_id, str(meta["format"]))
        raw = path.read_bytes()
        if meta["format"] == "xaud":
            if len(raw) < 9 or raw[:4] != _XAUD_MAGIC or raw[4] != _XAUD_VERSION:
                raise ValueError("Corrupt .xaud memo header")
            hdr_len = struct.unpack_from("<I", raw, 5)[0]
            if 9 + hdr_len > len(raw):
                raise ValueError("Truncated .xaud memo envelope")
            audio = raw[9 + hdr_len :]
        else:
            audio = raw
        if hashlib.sha256(audio).hexdigest() != meta["sha256"]:
            raise ValueError("Voice memo SHA-256 integrity mismatch")
        return audio

    def list_memos(self, *, origin: Optional[str] = None) -> List[Dict[str, Any]]:
        norm_origin = _validate_origin_url(origin) if origin else None
        with self._lock:
            return [
                dict(m)
                for m in sorted(self._index.values(), key=lambda x: x.get("created_ts", 0.0), reverse=True)
                if norm_origin is None or m.get("origin") == norm_origin
            ]

    def delete_memo(self, memo_id: str) -> bool:
        if not _MEMO_ID_RE.match(str(memo_id or "")):
            raise ValueError(f"Unsafe memo_id rejected: {memo_id!r}")
        with self._lock:
            meta = self._index.pop(memo_id, None)
            if meta is None:
                return False
            path = self._safe_memo_path(memo_id, str(meta["format"]))
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            self._save_index()
            return True


# ===========================================================================
# #385 LightweightChatClient (IRC RFC 1459 + Matrix /sync parser)
# ===========================================================================

class LightweightChatClient:
    """Pure-Python IRC RFC 1459 message parser/formatter and Matrix ``/sync`` event parser."""

    @staticmethod
    def parse_irc_line(line: str) -> Dict[str, Any]:
        raw = str(line or "").rstrip("\r\n")
        if not raw or "\r" in raw or "\n" in raw or "\x00" in raw:
            raise ValueError("Invalid IRC line")
        tags: Dict[str, str] = {}
        rest = raw
        if rest.startswith("@"):
            if " " not in rest:
                raise ValueError("Malformed IRCv3 tag section")
            tag_part, rest = rest[1:].split(" ", 1)
            rest = rest.lstrip(" ")
            for item in tag_part.split(";"):
                if not item:
                    continue
                if "=" in item:
                    k, v = item.split("=", 1)
                    tags[k] = v
                else:
                    tags[item] = ""
        prefix: Optional[str] = None
        nick: Optional[str] = None
        user: Optional[str] = None
        host: Optional[str] = None
        if rest.startswith(":"):
            if " " not in rest:
                raise ValueError("Malformed IRC prefix")
            prefix, rest = rest[1:].split(" ", 1)
            rest = rest.lstrip(" ")
            m = re.match(r"^([^!@]+)(?:!([^@]+))?(?:@(.+))?$", prefix)
            if m:
                nick, user, host = m.group(1), m.group(2), m.group(3)
        if not rest:
            raise ValueError("Missing IRC command")
        trailing: Optional[str] = None
        if " :" in rest:
            head, trailing = rest.split(" :", 1)
        else:
            head = rest
        parts = [p for p in head.split(" ") if p != ""]
        if not parts:
            raise ValueError("Missing IRC command")
        command = parts[0].upper()
        params = parts[1:]
        if trailing is not None:
            params.append(trailing)
        return {
            "tags": tags,
            "prefix": prefix,
            "nick": nick,
            "user": user,
            "host": host,
            "command": command,
            "params": params,
            "trailing": trailing,
        }

    @staticmethod
    def format_irc_message(
        command: str,
        *params: str,
        prefix: Optional[str] = None,
        tags: Optional[Mapping[str, str]] = None,
    ) -> str:
        cmd = str(command or "").strip().upper()
        if not cmd or not re.match(r"^(?:[A-Z]+|\d{3})$", cmd):
            raise ValueError(f"Invalid IRC command: {command!r}")

        def _check_clean(val: str) -> str:
            if "\r" in val or "\n" in val or "\x00" in val:
                raise ValueError("CRLF/NUL injection rejected in IRC message")
            return val

        chunks: List[str] = []
        if tags:
            tag_items = [
                f"{_check_clean(str(k))}={_check_clean(str(v))}" if v != "" else _check_clean(str(k))
                for k, v in tags.items()
            ]
            chunks.append("@" + ";".join(tag_items))
        if prefix:
            chunks.append(":" + _check_clean(str(prefix)))
        chunks.append(cmd)
        plist = [_check_clean(str(p)) for p in params]
        for i, p in enumerate(plist):
            is_last = i == len(plist) - 1
            if is_last and (not p or " " in p or p.startswith(":")):
                chunks.append(":" + p)
            else:
                if " " in p:
                    raise ValueError("Non-trailing IRC parameter cannot contain spaces")
                chunks.append(p)
        msg = " ".join(chunks) + "\r\n"
        if len(msg.encode("utf-8")) > 512:
            raise ValueError("IRC message exceeds RFC 1459 512-byte limit")
        return msg

    @classmethod
    def format_irc_privmsg(cls, target: str, text: str) -> str:
        return cls.format_irc_message("PRIVMSG", target, text)

    @classmethod
    def format_irc_nick(cls, nick: str) -> str:
        return cls.format_irc_message("NICK", nick)

    @classmethod
    def format_irc_join(cls, channel: str) -> str:
        return cls.format_irc_message("JOIN", channel)

    @staticmethod
    def parse_matrix_sync(sync_json: Union[str, Mapping[str, Any]]) -> Dict[str, Any]:
        data = json.loads(sync_json) if isinstance(sync_json, str) else sync_json
        if not isinstance(data, Mapping):
            raise ValueError("Matrix /sync payload must be a JSON object")
        next_batch = str(data.get("next_batch", "") or "")
        rooms_raw = data.get("rooms")
        rooms: Mapping[str, Any] = rooms_raw if isinstance(rooms_raw, Mapping) else {}
        joined_raw = rooms.get("join")
        joined: Mapping[str, Any] = joined_raw if isinstance(joined_raw, Mapping) else {}
        invited_raw = rooms.get("invite")
        invited: Mapping[str, Any] = invited_raw if isinstance(invited_raw, Mapping) else {}
        left_raw = rooms.get("leave")
        left: Mapping[str, Any] = left_raw if isinstance(left_raw, Mapping) else {}

        messages: List[Dict[str, Any]] = []
        state_events: List[Dict[str, Any]] = []
        for room_id, room_obj in joined.items():
            if not isinstance(room_obj, Mapping):
                continue
            tl_raw = room_obj.get("timeline")
            timeline: Mapping[str, Any] = tl_raw if isinstance(tl_raw, Mapping) else {}
            for ev in timeline.get("events", ()) or ():
                if not isinstance(ev, Mapping):
                    continue
                ct_raw = ev.get("content")
                content: Mapping[str, Any] = ct_raw if isinstance(ct_raw, Mapping) else {}
                messages.append({
                    "room_id": str(room_id),
                    "event_id": str(ev.get("event_id", "")),
                    "type": str(ev.get("type", "")),
                    "sender": str(ev.get("sender", "")),
                    "body": str(content.get("body", "")),
                    "msgtype": str(content.get("msgtype", "")),
                    "origin_server_ts": int(ev.get("origin_server_ts", 0) or 0),
                })
            st_raw = room_obj.get("state")
            state: Mapping[str, Any] = st_raw if isinstance(st_raw, Mapping) else {}
            for ev in state.get("events", ()) or ():
                if isinstance(ev, Mapping):
                    state_events.append({
                        "room_id": str(room_id),
                        "type": str(ev.get("type", "")),
                        "sender": str(ev.get("sender", "")),
                        "state_key": str(ev.get("state_key", "")),
                    })

        return {
            "next_batch": next_batch,
            "joined_rooms": sorted(str(k) for k in joined.keys()),
            "invited_rooms": sorted(str(k) for k in invited.keys()),
            "left_rooms": sorted(str(k) for k in left.keys()),
            "messages": messages,
            "state_events": state_events,
        }


# ===========================================================================
# #391 LocalDevProxyServer (127.0.0.1 RFC 1928 SOCKS5 + HTTP CONNECT)
# ===========================================================================

class LocalDevProxyServer:
    """Loopback RFC 1928 SOCKS5 + HTTP ``CONNECT`` proxy server with domain routing rules."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        default_action: str = "allow",
        allow_loopback_targets: bool = False,
        connect_timeout_s: float = 5.0,
    ) -> None:
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("LocalDevProxyServer may only bind to loopback (127.0.0.1)")
        if default_action not in ("allow", "block"):
            raise ValueError("default_action must be 'allow' or 'block'")
        self.host = "127.0.0.1"
        self.requested_port = int(port)
        self.port: int = 0
        self.default_action = default_action
        self.allow_loopback_targets = bool(allow_loopback_targets)
        self.connect_timeout_s = max(0.5, float(connect_timeout_s))
        self._rules: List[Tuple[str, str]] = []
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._server_sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._client_threads: List[threading.Thread] = []
        self._stats = {
            "connections": 0,
            "socks5_connections": 0,
            "http_connect_connections": 0,
            "blocked": 0,
            "errors": 0,
            "active_tunnels": 0,
        }

    def add_rule(self, pattern: str, action: str) -> None:
        pat = str(pattern or "").strip().lower()
        act = str(action or "").strip()
        if not pat:
            raise ValueError("Rule pattern must be non-empty")
        if act not in ("allow", "block", "direct") and not act.startswith("redirect:"):
            raise ValueError(f"Unsupported routing action: {act!r}")
        if act.startswith("redirect:"):
            parts = act.split(":")
            if len(parts) != 3 or not parts[1] or not parts[2].isdigit():
                raise ValueError("redirect rule must be formatted as 'redirect:<host>:<port>'")
        with self._lock:
            self._rules.append((pat, act))

    def evaluate_route(self, dest_host: str, dest_port: int) -> Tuple[str, str, int]:
        h = str(dest_host or "").strip().lower().rstrip(".")
        with self._lock:
            rules = list(self._rules)
        matched_action: Optional[str] = None
        for pat, act in rules:
            if h == pat or fnmatch.fnmatchcase(h, pat):
                matched_action = act
                break
        if matched_action is None:
            matched_action = self.default_action
        if matched_action == "block":
            return "block", h, dest_port
        if matched_action.startswith("redirect:"):
            _, r_host, r_port_s = matched_action.split(":", 2)
            return "redirect", r_host, int(r_port_s)
        # SSRF guard on unredirected targets
        if not self.allow_loopback_targets:
            if h in _LOOPBACK_HOSTS:
                return "block", h, dest_port
            try:
                ip = ipaddress.ip_address(h)
                if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
                    return "block", h, dest_port
            except ValueError:
                pass
        return "allow", h, dest_port

    def start(self) -> int:
        with self._lock:
            if self._server_sock is not None:
                return self.port
            self._stop_event.clear()
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self.host, self.requested_port))
            srv.listen(64)
            srv.settimeout(0.2)
            self._server_sock = srv
            self.port = int(srv.getsockname()[1])
            self._accept_thread = threading.Thread(target=self._accept_loop, name="xeno-dev-proxy", daemon=True)
            self._accept_thread.start()
            return self.port

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            srv = self._server_sock
            self._server_sock = None
            threads = list(self._client_threads)
            accept_t = self._accept_thread
            self._accept_thread = None
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        if accept_t is not None and accept_t.is_alive():
            accept_t.join(timeout=2.0)
        for t in threads:
            if t.is_alive():
                t.join(timeout=1.5)
        with self._lock:
            self._client_threads = [t for t in self._client_threads if t.is_alive()]

    def __enter__(self) -> "LocalDevProxyServer":
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.stop()

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._stats)

    def _inc_stat(self, key: str, delta: int = 1) -> None:
        with self._lock:
            self._stats[key] = self._stats.get(key, 0) + delta

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                srv = self._server_sock
            if srv is None:
                break
            try:
                conn, _addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_client, args=(conn,), daemon=True)
            with self._lock:
                self._client_threads = [x for x in self._client_threads if x.is_alive()]
                self._client_threads.append(t)
            t.start()

    @staticmethod
    def _recv_exact(sock: socket.socket, count: int) -> bytes:
        buf = bytearray()
        while len(buf) < count:
            chunk = sock.recv(count - len(buf))
            if not chunk:
                raise EOFError("Client closed connection")
            buf.extend(chunk)
        return bytes(buf)

    def _handle_client(self, client: socket.socket) -> None:
        self._inc_stat("connections")
        upstream: Optional[socket.socket] = None
        try:
            client.settimeout(self.connect_timeout_s)
            first = client.recv(1)
            if not first:
                return
            if first == b"\x05":
                self._inc_stat("socks5_connections")
                upstream = self._negotiate_socks5(client)
            else:
                self._inc_stat("http_connect_connections")
                upstream = self._negotiate_http_connect(client, first)
            if upstream is not None:
                self._relay(client, upstream)
        except Exception:
            self._inc_stat("errors")
        finally:
            if upstream is not None:
                try:
                    upstream.close()
                except OSError:
                    pass
            try:
                client.close()
            except OSError:
                pass

    def _negotiate_socks5(self, client: socket.socket) -> Optional[socket.socket]:
        nmethods = self._recv_exact(client, 1)[0]
        methods = self._recv_exact(client, nmethods)
        if 0x00 not in methods:
            client.sendall(b"\x05\xff")
            return None
        client.sendall(b"\x05\x00")
        ver, cmd, _rsv, atyp = self._recv_exact(client, 4)
        if ver != 0x05 or cmd != 0x01:
            client.sendall(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
            return None
        if atyp == 0x01:  # IPv4
            dest_host = socket.inet_ntoa(self._recv_exact(client, 4))
        elif atyp == 0x03:  # Domain
            dlen = self._recv_exact(client, 1)[0]
            dest_host = self._recv_exact(client, dlen).decode("idna")
        elif atyp == 0x04:  # IPv6
            dest_host = socket.inet_ntop(socket.AF_INET6, self._recv_exact(client, 16))
        else:
            client.sendall(b"\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00")
            return None
        dest_port = struct.unpack("!H", self._recv_exact(client, 2))[0]

        decision, target_host, target_port = self.evaluate_route(dest_host, dest_port)
        if decision == "block":
            self._inc_stat("blocked")
            client.sendall(b"\x05\x02\x00\x01\x00\x00\x00\x00\x00\x00")
            return None
        try:
            upstream = socket.create_connection((target_host, target_port), timeout=self.connect_timeout_s)
        except OSError:
            client.sendall(b"\x05\x05\x00\x01\x00\x00\x00\x00\x00\x00")
            return None
        client.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
        return upstream

    def _negotiate_http_connect(self, client: socket.socket, first_byte: bytes) -> Optional[socket.socket]:
        data = bytearray(first_byte)
        while b"\r\n\r\n" not in data and len(data) < 8192:
            chunk = client.recv(1024)
            if not chunk:
                break
            data.extend(chunk)
        head = data.decode("latin-1", errors="replace").split("\r\n", 1)[0]
        parts = head.split(" ")
        if len(parts) < 2 or parts[0].upper() != "CONNECT":
            client.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
            return None
        target = parts[1]
        if target.startswith("["):
            end_b = target.find("]")
            if end_b == -1 or end_b + 2 > len(target) or target[end_b + 1] != ":":
                client.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
                return None
            dest_host = target[1:end_b]
            port_s = target[end_b + 2 :]
        elif ":" in target:
            dest_host, port_s = target.rsplit(":", 1)
        else:
            dest_host, port_s = target, "443"
        try:
            dest_port = int(port_s)
        except ValueError:
            client.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
            return None

        decision, target_host, target_port = self.evaluate_route(dest_host, dest_port)
        if decision == "block":
            self._inc_stat("blocked")
            client.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
            return None
        try:
            upstream = socket.create_connection((target_host, target_port), timeout=self.connect_timeout_s)
        except OSError:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            return None
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        return upstream

    def _relay(self, a: socket.socket, b: socket.socket) -> None:
        self._inc_stat("active_tunnels", 1)
        sockets = [a, b]
        try:
            while not self._stop_event.is_set():
                readable, _, exceptional = select.select(sockets, [], sockets, 0.2)
                if exceptional:
                    break
                for src in readable:
                    dst = b if src is a else a
                    data = src.recv(16384)
                    if not data:
                        return
                    dst.sendall(data)
        except OSError:
            return
        finally:
            self._inc_stat("active_tunnels", -1)
