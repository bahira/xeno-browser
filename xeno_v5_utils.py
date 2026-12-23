#!/usr/bin/env python3
"""
XENO-Browser v5.0 — Utilities:
  1. DownloadManager (streaming downloads into ~/Downloads with SHA-256 integrity)
  2. E2E Authenticated Sync Vault (XSYNC2: PBKDF2-HMAC-SHA256 600k + SHA256-CTR + HMAC-SHA256,
     backward-compatible XSYNC1 decrypt, pure stdlib)
  3. Lightweight PDF Text Extractor (pypdf if available, else printable-text stdlib fallback)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import re
import threading
import time
import urllib.parse
import zlib
from typing import Any, Dict, List

_WIN32_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

SYNC_MAGIC_V1 = b"XSYNC1"
SYNC_MAGIC_V2 = b"XSYNC2"
SYNC_KDF_ITERS_V1 = 120_000
SYNC_KDF_ITERS_V2 = 600_000
MIN_SYNC_PASSPHRASE_LEN = 12
MAX_SYNC_BUNDLE_B64 = 4 * 1024 * 1024
MAX_SYNC_PLAINTEXT_BYTES = 2 * 1024 * 1024
MAX_PDF_BYTES = 16 * 1024 * 1024


def _sanitize_download_filename(raw_name: str) -> str:
    leaf = os.path.basename((raw_name or "").replace("\\", "/"))
    leaf = re.sub(r"[\x00-\x1f\x7f]", "", leaf)
    safe = re.sub(r"[^a-zA-Z0-9._-]", "_", leaf).strip(" .")
    if not safe or safe in (".", ".."):
        safe = "download.bin"
    safe = safe[:80].rstrip(" .") or "download.bin"
    stem = safe.split(".", 1)[0].lower()
    if stem in _WIN32_RESERVED_NAMES:
        safe = f"_{safe}"[:80]
    return safe


class DownloadManager:
    def __init__(self, download_dir: str | None = None) -> None:
        self.download_dir = download_dir or os.path.join(os.path.expanduser("~"), "Downloads")
        os.makedirs(self.download_dir, exist_ok=True)
        self._lock = threading.Lock()
        self._items: List[Dict[str, Any]] = []

    def save_bytes(self, url: str, data: bytes, suggested_name: str = "") -> Dict[str, Any]:
        t0 = time.perf_counter()
        raw_name = suggested_name or os.path.basename(urllib.parse.urlparse(url).path) or "xeno_download.bin"
        safe = _sanitize_download_filename(raw_name)
        base_dir = os.path.realpath(self.download_dir)
        base_name, ext = os.path.splitext(safe)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
        dest = ""
        for idx in range(500):
            cand_name = safe if idx == 0 else f"{base_name}_{idx}{ext}"
            cand = os.path.join(self.download_dir, cand_name)
            real_cand = os.path.realpath(cand)
            if os.path.commonpath([base_dir, real_cand]) != base_dir:
                raise ValueError(f"Unsafe download destination rejected: {cand_name!r}")
            try:
                fd = os.open(cand, flags, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            dest = cand
            break
        if not dest:
            raise RuntimeError("Download filename collision limit reached (500)")

        full_sha = hashlib.sha256(data).hexdigest()
        entry = {
            "ts": time.strftime("%H:%M:%S"),
            "filename": os.path.basename(dest),
            "path": dest,
            "url": url,
            "size_kb": round(len(data) / 1024, 1),
            # Full 64-char SHA-256 digest (sha256_full alias kept for compatibility).
            "sha256": full_sha,
            "sha256_full": full_sha,
            "ms": round((time.perf_counter() - t0) * 1e3, 1),
            "status": "completed",
        }
        with self._lock:
            self._items.append(entry)
        return entry

    def list_items(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(reversed(self._items[-40:]))


# ---------------------------------------------------------------------------
# Authenticated E2E Sync Bundle (PBKDF2-HMAC-SHA256 + SHA256-CTR + HMAC-SHA256)
# ---------------------------------------------------------------------------
def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    ctr = 0
    while len(out) < length:
        out.extend(hashlib.sha256(enc_key + nonce + ctr.to_bytes(4, "big")).digest())
        ctr += 1
    return bytes(out[:length])


def encrypt_sync_bundle(payload: Dict[str, Any], passphrase: str) -> str:
    if not isinstance(payload, dict):
        raise ValueError("Sync payload must be a JSON object")
    if not isinstance(passphrase, str) or len(passphrase) < MIN_SYNC_PASSPHRASE_LEN:
        raise ValueError(f"Passphrase must be at least {MIN_SYNC_PASSPHRASE_LEN} characters")
    salt = os.urandom(16)
    nonce = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, SYNC_KDF_ITERS_V2, dklen=64)
    enc_key, mac_key = dk[:32], dk[32:]
    raw_json = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(raw_json) > MAX_SYNC_PLAINTEXT_BYTES:
        raise ValueError(f"Sync payload exceeds {MAX_SYNC_PLAINTEXT_BYTES} bytes")
    pt = zlib.compress(raw_json, level=6)
    ks = _keystream(enc_key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    tag = hmac.new(mac_key, SYNC_MAGIC_V2 + salt + nonce + ct, hashlib.sha256).digest()
    blob = SYNC_MAGIC_V2 + salt + nonce + tag + ct
    return base64.b64encode(blob).decode("ascii")


def decrypt_sync_bundle(b64_blob: str, passphrase: str) -> Dict[str, Any]:
    if not isinstance(b64_blob, str) or not isinstance(passphrase, str):
        raise ValueError("Bundle and passphrase must be strings")
    stripped = b64_blob.strip()
    if len(stripped) > MAX_SYNC_BUNDLE_B64:
        raise ValueError("Sync bundle exceeds maximum allowed size")
    try:
        blob = base64.b64decode(stripped, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 sync bundle") from exc
    if len(blob) < 6 + 16 + 16 + 32:
        raise ValueError("Invalid sync bundle length")
    magic = blob[:6]
    if magic == SYNC_MAGIC_V2:
        iters = SYNC_KDF_ITERS_V2
    elif magic == SYNC_MAGIC_V1:
        iters = SYNC_KDF_ITERS_V1
    else:
        raise ValueError("Invalid sync bundle header (expected XSYNC2 or XSYNC1)")
    salt = blob[6:22]
    nonce = blob[22:38]
    tag = blob[38:70]
    ct = blob[70:]
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iters, dklen=64)
    enc_key, mac_key = dk[:32], dk[32:]
    expected = hmac.new(mac_key, magic + salt + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Authentication failed (wrong passphrase or tampered bundle)")
    ks = _keystream(enc_key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks))
    try:
        decomp = zlib.decompressobj()
        raw = decomp.decompress(pt, MAX_SYNC_PLAINTEXT_BYTES + 1)
        if len(raw) > MAX_SYNC_PLAINTEXT_BYTES or decomp.unconsumed_tail:
            raise ValueError("Decompressed sync payload exceeds size limit")
        tail = decomp.flush()
        if len(raw) + len(tail) > MAX_SYNC_PLAINTEXT_BYTES or not decomp.eof:
            raise ValueError("Decompressed sync payload invalid or too large")
        raw += tail
        obj = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Corrupt sync bundle payload") from exc
    if not isinstance(obj, dict):
        raise ValueError("Decrypted sync bundle must be a JSON object")
    return obj


# ---------------------------------------------------------------------------
# Built-in PDF Text Extractor (pypdf if available, else printable stdlib fallback)
# ---------------------------------------------------------------------------
def _is_readable_pdf_chunk(chunk: bytes) -> bool:
    if len(chunk) < 4:
        return False
    printable = sum(1 for b in chunk if 32 <= b <= 126 or b in (9, 10, 13))
    if printable / len(chunk) < 0.9:
        return False
    letters = sum(1 for b in chunk if (65 <= b <= 90) or (97 <= b <= 122))
    return letters >= 2


def extract_pdf_text(raw_pdf: bytes, url: str) -> Dict[str, Any]:
    title = os.path.basename(urllib.parse.urlparse(url).path) or "PDF Document"
    if len(raw_pdf) > MAX_PDF_BYTES:
        return {
            "url": url,
            "title": title,
            "blocks": [{
                "tag": "p",
                "text": f"PDF document ({len(raw_pdf)//1024} KB) exceeds inline extraction cap ({MAX_PDF_BYTES // (1024 * 1024)} MB).",
                "links": [],
                "height": 36.0,
                "margin": 10.0,
            }],
            "media": [],
            "link_count": 0,
            "top_links": [],
            "blocked_count": 0,
            "bloat_stripped_pct": 0.0,
            "raw_html_bytes": len(raw_pdf),
        }

    pages_text: List[str] = []
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(raw_pdf))
        for p in reader.pages[:40]:
            t = (p.extract_text() or "").strip()
            if t:
                pages_text.append(t)
    except Exception:
        # Pure-stdlib fallback: keep only readable printable ASCII text strings
        chunks = re.findall(rb"\(([^()]{4,240})\)", raw_pdf[:512_000])
        readable = [c.decode("ascii", errors="ignore") for c in chunks[:400] if _is_readable_pdf_chunk(c)]
        cleaned = re.sub(r"\s+", " ", " ".join(readable)).strip()
        if cleaned:
            pages_text.append(cleaned)

    blocks = []
    for idx, pt in enumerate(pages_text[:30], 1):
        blocks.append({"tag": "h2", "text": f"PDF Page {idx}", "links": [], "height": 30.0, "margin": 14.0})
        for para in re.split(r"\n{2,}", pt)[:20]:
            s = re.sub(r"\s+", " ", para).strip()
            if s:
                blocks.append({"tag": "p", "text": s[:2500], "links": [], "height": 42.0, "margin": 10.0})

    if not blocks:
        blocks = [{"tag": "p", "text": f"PDF document ({len(raw_pdf)//1024} KB). Click Download to save locally.", "links": [], "height": 36.0, "margin": 10.0}]

    return {
        "url": url,
        "title": title,
        "blocks": blocks,
        "media": [],
        "link_count": 0,
        "top_links": [],
        "blocked_count": 0,
        "bloat_stripped_pct": 0.0,
        "raw_html_bytes": len(raw_pdf),
    }
