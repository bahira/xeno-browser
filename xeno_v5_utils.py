#!/usr/bin/env python3
"""
XENO-Browser v5.0 — Utilities:
  1. DownloadManager (streaming downloads into ~/Downloads with SHA-256 integrity)
  2. E2E Authenticated Sync Vault (PBKDF2-HMAC-SHA256 + SHA256-CTR + HMAC-SHA256, pure stdlib)
  3. Lightweight PDF Text Extractor (pypdf if available, else stdlib stream fallback)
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


class DownloadManager:
    def __init__(self, download_dir: str | None = None) -> None:
        self.download_dir = download_dir or os.path.join(os.path.expanduser("~"), "Downloads")
        os.makedirs(self.download_dir, exist_ok=True)
        self._lock = threading.Lock()
        self._items: List[Dict[str, Any]] = []

    def save_bytes(self, url: str, data: bytes, suggested_name: str = "") -> Dict[str, Any]:
        t0 = time.perf_counter()
        raw_name = suggested_name or os.path.basename(urllib.parse.urlparse(url).path) or "xeno_download.bin"
        safe = re.sub(r"[^a-zA-Z0-9._-]", "_", raw_name)[:80] or "download.bin"
        dest = os.path.join(self.download_dir, safe)
        base, ext = os.path.splitext(dest)
        idx = 1
        while os.path.exists(dest) and idx < 500:
            dest = f"{base}_{idx}{ext}"
            idx += 1
        with open(dest, "wb") as fh:
            fh.write(data)
        entry = {
            "ts": time.strftime("%H:%M:%S"),
            "filename": os.path.basename(dest),
            "path": dest,
            "url": url,
            "size_kb": round(len(data) / 1024, 1),
            "sha256": hashlib.sha256(data).hexdigest()[:16],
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
    if not passphrase or len(passphrase) < 4:
        raise ValueError("Passphrase must be at least 4 characters")
    salt = os.urandom(16)
    nonce = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 120_000, dklen=64)
    enc_key, mac_key = dk[:32], dk[32:]
    pt = zlib.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), level=6)
    ks = _keystream(enc_key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    tag = hmac.new(mac_key, b"XSYNC1" + salt + nonce + ct, hashlib.sha256).digest()
    blob = b"XSYNC1" + salt + nonce + tag + ct
    return base64.b64encode(blob).decode("ascii")


def decrypt_sync_bundle(b64_blob: str, passphrase: str) -> Dict[str, Any]:
    blob = base64.b64decode(b64_blob.strip())
    if len(blob) < 6 + 16 + 16 + 32 or blob[:6] != b"XSYNC1":
        raise ValueError("Invalid XSYNC1 bundle")
    salt = blob[6:22]
    nonce = blob[22:38]
    tag = blob[38:70]
    ct = blob[70:]
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 120_000, dklen=64)
    enc_key, mac_key = dk[:32], dk[32:]
    expected = hmac.new(mac_key, b"XSYNC1" + salt + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Authentication failed (wrong passphrase or tampered bundle)")
    ks = _keystream(enc_key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks))
    return json.loads(zlib.decompress(pt).decode("utf-8"))


# ---------------------------------------------------------------------------
# Built-in PDF Text Extractor (pypdf if available, else stdlib fallback)
# ---------------------------------------------------------------------------
def extract_pdf_text(raw_pdf: bytes, url: str) -> Dict[str, Any]:
    pages_text: List[str] = []
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(io.BytesIO(raw_pdf))
        for p in reader.pages[:40]:
            t = (p.extract_text() or "").strip()
            if t:
                pages_text.append(t)
    except Exception:
        # Pure-stdlib fallback: extract readable ASCII/UTF-8 text strings from PDF streams
        chunks = re.findall(rb"\(([^()]{4,240})\)", raw_pdf[:512_000])
        decoded = " ".join(c.decode("latin-1", errors="ignore") for c in chunks[:400])
        cleaned = re.sub(r"\s+", " ", decoded).strip()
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
        "title": os.path.basename(urllib.parse.urlparse(url).path) or "PDF Document",
        "blocks": blocks,
        "media": [],
        "link_count": 0,
        "top_links": [],
        "blocked_count": 0,
        "bloat_stripped_pct": 0.0,
        "raw_html_bytes": len(raw_pdf),
    }
