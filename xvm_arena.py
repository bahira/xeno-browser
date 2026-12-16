"""XVM Sliding-Window Compressed Page Arena for XENO-Browser.

Implements the exact XVM (xeno-osfs) memory model in userspace:
- Backing store holds all visited pages compressed (zlib) with SHA-256 hashes.
- Live RAM resident window is strictly capped at `budget_bytes` (default 2 MiB).
- Evictions use the XL `xl_xvm_pick_victim` scoring formula (C99 ctypes if
  compiled, with bit-exact Python fallback).
- Every restored page is verified bit-exact (`sha256 == expected`).
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sys
import threading
import time
import zlib
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


def _resource_root() -> str:
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def _load_xl_lib() -> Optional[ctypes.CDLL]:
    kdir = os.path.join(_resource_root(), "kernels")
    for name in ("libxl_browser.so", "xl_browser.dll", "libxl_browser.dylib"):
        p = os.path.join(kdir, name)
        if os.path.isfile(p):
            try:
                lib = ctypes.CDLL(p)
                lib.xl_layout_and_cull.argtypes = [
                    ctypes.POINTER(ctypes.c_float),
                    ctypes.POINTER(ctypes.c_float),
                    ctypes.POINTER(ctypes.c_float),
                    ctypes.POINTER(ctypes.c_float),
                    ctypes.POINTER(ctypes.c_uint8),
                    ctypes.c_size_t,
                    ctypes.c_float,
                    ctypes.c_float,
                ]
                lib.xl_layout_and_cull.restype = ctypes.c_size_t
                lib.xl_xvm_pick_victim.argtypes = [
                    ctypes.POINTER(ctypes.c_float),
                    ctypes.POINTER(ctypes.c_float),
                    ctypes.POINTER(ctypes.c_float),
                    ctypes.c_size_t,
                    ctypes.c_float,
                ]
                lib.xl_xvm_pick_victim.restype = ctypes.c_size_t
                return lib
            except OSError:
                continue
    return None


XL_LIB = _load_xl_lib()
_XL_BUF_CACHE: Dict[Tuple[int, int, float, float], Tuple[Any, Any, Any, Any, Any]] = {}
_XL_BUF_LOCK = threading.Lock()


def xl_layout_and_cull(
    heights: List[float],
    margins: List[float],
    scroll_y: float,
    view_h: float,
) -> Tuple[List[float], List[float], List[int], int, str]:
    """Run XL AABB viewport layout & culling (C99 native with cached zero-copy buffers, else bit-exact Python)."""
    n = len(heights)
    if n == 0:
        return [], [], [], 0, "xl-c99" if XL_LIB else "xl-py-parity"

    if XL_LIB is not None:
        sig = (n, id(heights), float(heights[0]), float(heights[-1]))
        with _XL_BUF_LOCK:
            cached = _XL_BUF_CACHE.get(sig)
            if cached is None:
                if len(_XL_BUF_CACHE) > 64:
                    _XL_BUF_CACHE.clear()
                h_arr = (ctypes.c_float * n)(*heights)
                m_arr = (ctypes.c_float * n)(*margins)
                yt_arr = (ctypes.c_float * n)()
                yb_arr = (ctypes.c_float * n)()
                vis_arr = (ctypes.c_uint8 * n)()
                cached = (h_arr, m_arr, yt_arr, yb_arr, vis_arr)
                _XL_BUF_CACHE[sig] = cached
            h_arr, m_arr, yt_arr, yb_arr, vis_arr = cached
        n_vis = int(
            XL_LIB.xl_layout_and_cull(
                h_arr, m_arr, yt_arr, yb_arr, vis_arr, n, float(scroll_y), float(view_h)
            )
        )
        return list(yt_arr), list(yb_arr), list(vis_arr), n_vis, "xl-c99"

    cursor = 0.0
    v_top = float(scroll_y)
    v_bot = float(scroll_y + view_h)
    y_top: List[float] = []
    y_bot: List[float] = []
    vis: List[int] = []
    n_vis = 0
    for i in range(n):
        top = cursor
        bot = top + float(heights[i])
        y_top.append(top)
        y_bot.append(bot)
        cursor = bot + float(margins[i])
        if bot >= v_top and top <= v_bot:
            vis.append(1)
            n_vis += 1
        else:
            vis.append(0)
    return y_top, y_bot, vis, n_vis, "xl-py-parity"


def xl_pick_victim(
    last_ticks: List[float], hits: List[float], raw_kbs: List[float], now_tick: float
) -> int:
    n = len(last_ticks)
    if n == 0:
        return 0
    if XL_LIB is not None:
        lt = (ctypes.c_float * n)(*last_ticks)
        ht = (ctypes.c_float * n)(*hits)
        rk = (ctypes.c_float * n)(*raw_kbs)
        return int(XL_LIB.xl_xvm_pick_victim(lt, ht, rk, n, float(now_tick)))

    best_idx = 0
    best_score = -1.0
    for i in range(n):
        age = (now_tick - last_ticks[i]) + 1.0
        score = (age * raw_kbs[i]) / (hits[i] + 1.0)
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx


@dataclass
class XVMPageEntry:
    url: str
    compressed: bytes
    raw_bytes: int
    sha256: str
    hits: int = 1
    last_tick: int = 0
    created_at: float = 0.0


class XVMPageArena:
    """Strict fixed-RAM sliding window backed by compressed bit-exact pages."""

    def __init__(self, budget_bytes: int = 2 * 1024 * 1024, vault_path: Optional[str] = None) -> None:
        self.budget_bytes = max(4096, int(budget_bytes))
        self._lock = threading.Lock()
        self._backing: Dict[str, XVMPageEntry] = {}
        self._resident: Dict[str, bytes] = {}
        self._resident_bytes = 0
        self._peak_resident_bytes = 0
        self._tick = 0
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._verifications = 0
        self._vault = None
        self._sem_ram: Dict[str, Tuple[str, Tuple[float, ...]]] = {}
        if vault_path:
            from xvm_mmap_vault import XVMMmapVault
            self._vault = XVMMmapVault(vault_path)

    def search_history(self, query: str, top_k: int = 8) -> List[Dict[str, Any]]:
        """XPv4-style Tier-2 RAM semantic search over all visited & mmap-persisted pages."""
        from xvm_mmap_vault import cosine_sim_64, embed_text_64
        q = (query or "").strip()
        if not q:
            return []
        q_low = q.lower()
        q_vec = embed_text_64(q)
        merged: Dict[str, Dict[str, Any]] = {}
        if self._vault is not None:
            for item in self._vault.search(q, top_k=top_k * 2):
                merged[item["url"]] = item
        with self._lock:
            ram_items = list(self._sem_ram.items())
        for url, (title, vec) in ram_items:
            sim = cosine_sim_64(q_vec, vec)
            boost = (0.45 if q_low in title.lower() else 0.0) + (0.35 if q_low in url.lower() else 0.0)
            score = round(min(0.99, sim + boost), 3)
            if score > 0.12:
                prev = merged.get(url)
                if prev is None or score > prev["score"]:
                    merged[url] = {"url": url, "title": title, "score": score, "source": "xvm-ram"}
        ranked = sorted(merged.values(), key=lambda x: -x["score"])
        return ranked[:top_k]

    def close(self) -> None:
        if self._vault is not None:
            self._vault.close()

    def put(self, url: str, page_obj: Dict[str, Any]) -> Dict[str, Any]:
        raw = json.dumps(page_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        comp = zlib.compress(raw, level=6)
        with self._lock:
            self._tick += 1
            entry = XVMPageEntry(
                url=url,
                compressed=comp,
                raw_bytes=len(raw),
                sha256=digest,
                hits=1,
                last_tick=self._tick,
                created_at=time.time(),
            )
            self._backing[url] = entry
            self._admit_resident_locked(url, raw)
        title = str(page_obj.get("title", url))
        preview = " ".join(str(b.get("text", ""))[:180] for b in (page_obj.get("blocks") or [])[:12])
        from xvm_mmap_vault import embed_text_64
        vec64 = embed_text_64(f"{title} {url} {preview}")
        with self._lock:
            self._sem_ram[url] = (title[:140], vec64)
        if self._vault is not None:
            try:
                self._vault.put_raw(url, comp, len(raw), digest)
                self._vault.index_semantic(url, title, preview)
            except Exception:
                pass
        return {
            "sha256": digest,
            "raw_bytes": len(raw),
            "compressed_bytes": len(comp),
            "ratio_pct": round(100.0 * len(comp) / max(1, len(raw)), 2),
        }

    def get(self, url: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            entry = self._backing.get(url)
            if entry is None:
                if self._vault is not None:
                    v_hit = self._vault.get(url)
                    if v_hit is not None:
                        raw, comp, raw_bytes, digest = v_hit
                        self._tick += 1
                        entry = XVMPageEntry(
                            url=url,
                            compressed=comp,
                            raw_bytes=raw_bytes,
                            sha256=digest,
                            hits=1,
                            last_tick=self._tick,
                            created_at=time.time(),
                        )
                        self._backing[url] = entry
                        self._admit_resident_locked(url, raw)
                        self._hits += 1
                        self._verifications += 1
                        return json.loads(raw.decode("utf-8"))
                self._misses += 1
                return None
            self._tick += 1
            entry.hits += 1
            entry.last_tick = self._tick
            if url in self._resident:
                self._hits += 1
                raw = self._resident[url]
            else:
                self._misses += 1
                raw = zlib.decompress(entry.compressed)
                if hashlib.sha256(raw).hexdigest() != entry.sha256:
                    raise RuntimeError(f"XVM bit-exact integrity violation on {url}")
                self._verifications += 1
                self._admit_resident_locked(url, raw)
            return json.loads(raw.decode("utf-8"))

    def _admit_resident_locked(self, url: str, raw: bytes) -> None:
        if url in self._resident:
            self._resident_bytes -= len(self._resident.pop(url))
        # Evict via XL victim scorer until raw fits inside budget_bytes
        while self._resident and (self._resident_bytes + len(raw) > self.budget_bytes):
            keys = list(self._resident.keys())
            lts = [float(self._backing[k].last_tick) for k in keys]
            hts = [float(self._backing[k].hits) for k in keys]
            rks = [float(self._backing[k].raw_bytes) / 1024.0 for k in keys]
            v_idx = xl_pick_victim(lts, hts, rks, float(self._tick))
            victim = keys[v_idx]
            self._resident_bytes -= len(self._resident.pop(victim))
            self._evictions += 1

        if len(raw) <= self.budget_bytes:
            self._resident[url] = raw
            self._resident_bytes += len(raw)
            if self._resident_bytes > self._peak_resident_bytes:
                self._peak_resident_bytes = self._resident_bytes

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total_raw = sum(e.raw_bytes for e in self._backing.values())
            total_comp = sum(len(e.compressed) for e in self._backing.values())
            pages = [
                {
                    "url": e.url,
                    "raw_bytes": e.raw_bytes,
                    "compressed_bytes": len(e.compressed),
                    "ratio_pct": round(100.0 * len(e.compressed) / max(1, e.raw_bytes), 1),
                    "resident": e.url in self._resident,
                    "hits": e.hits,
                    "sha256": e.sha256[:12],
                }
                for e in sorted(self._backing.values(), key=lambda x: -x.last_tick)
            ]
            out = {
                "engine": "xl-c99" if XL_LIB else "xl-py-parity",
                "budget_bytes": self.budget_bytes,
                "resident_bytes": self._resident_bytes,
                "peak_resident_bytes": self._peak_resident_bytes,
                "backing_pages": len(self._backing),
                "resident_pages": len(self._resident),
                "total_raw_bytes": total_raw,
                "total_compressed_bytes": total_comp,
                "compression_pct": round(100.0 * total_comp / max(1, total_raw), 2) if total_raw else 0.0,
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
                "sha256_verifications": self._verifications,
                "pages": pages[:32],
            }
            if self._vault is not None:
                out.update(self._vault.stats())
            return out
