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
import logging
import math
import os
import sys
import threading
import time
import zlib
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def _resource_root() -> str:
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


_WIN_SAFE_DLL_MODE = 0x00001100  # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS


def _load_xl_lib() -> Optional[ctypes.CDLL]:
    kdir = os.path.join(_resource_root(), "kernels")
    for name in ("libxl_browser.so", "xl_browser.dll", "libxl_browser.dylib"):
        p = os.path.join(kdir, name)
        if os.path.isfile(p):
            try:
                lib = ctypes.CDLL(p, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(p)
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


import array as _array

XL_LIB = _load_xl_lib()


def xl_layout_and_cull_buffers(
    heights: List[float],
    margins: List[float],
    scroll_y: float,
    view_h: float,
) -> Tuple["_array.array[float]", "_array.array[float]", bytearray, int, str]:
    """Run XL AABB viewport layout & culling and return the raw buffers (no output copies).

    Hot-path variant for callers that only index/iterate the results: saves the
    per-call ``tolist()``/``list()`` copies measured at ~0.5 ms for n=10 000.
    """
    n = len(heights)
    if n == 0:
        return _array.array("f"), _array.array("f"), bytearray(), 0, "xl-c99" if XL_LIB else "xl-py-parity"

    if XL_LIB is not None:
        h_buf = _array.array("f", heights)
        m_buf = _array.array("f", margins)
        yt_buf = _array.array("f", [0.0]) * n
        yb_buf = _array.array("f", [0.0]) * n
        vis_buf = bytearray(n)
        h_arr = (ctypes.c_float * n).from_buffer(h_buf)
        m_arr = (ctypes.c_float * n).from_buffer(m_buf)
        yt_arr = (ctypes.c_float * n).from_buffer(yt_buf)
        yb_arr = (ctypes.c_float * n).from_buffer(yb_buf)
        vis_arr = (ctypes.c_uint8 * n).from_buffer(vis_buf)
        n_vis = int(
            XL_LIB.xl_layout_and_cull(
                h_arr, m_arr, yt_arr, yb_arr, vis_arr, n, float(scroll_y), float(view_h)
            )
        )
        return yt_buf, yb_buf, vis_buf, n_vis, "xl-c99"

    cursor = 0.0
    v_top = float(scroll_y)
    v_h = float(view_h)
    valid_vp = math.isfinite(v_top) and math.isfinite(v_h) and v_h >= 0.0
    v_bot = v_top + v_h if valid_vp else float("nan")
    yt_buf = _array.array("f")
    yb_buf = _array.array("f")
    vis_buf = bytearray()
    n_vis = 0
    for i in range(n):
        hi = float(heights[i])
        mi = float(margins[i])
        top = cursor
        bot = top + hi
        yt_buf.append(top)
        yb_buf.append(bot)
        cursor = bot + mi
        if valid_vp and math.isfinite(top) and math.isfinite(bot) and bot >= v_top and top <= v_bot:
            vis_buf.append(1)
            n_vis += 1
        else:
            vis_buf.append(0)
    return yt_buf, yb_buf, vis_buf, n_vis, "xl-py-parity"


def xl_layout_and_cull(
    heights: List[float],
    margins: List[float],
    scroll_y: float,
    view_h: float,
) -> Tuple[List[float], List[float], List[int], int, str]:
    """Run XL AABB viewport layout & culling (C99 native with thread-safe per-call buffers, else Python)."""
    yt_buf, yb_buf, vis_buf, n_vis, backend = xl_layout_and_cull_buffers(heights, margins, scroll_y, view_h)
    return yt_buf.tolist(), yb_buf.tolist(), list(vis_buf), n_vis, backend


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
    best_score = float("-inf")
    now_f = float(now_tick)
    for i in range(n):
        lt_i = float(last_ticks[i])
        ht_i = float(hits[i])
        rk_i = float(raw_kbs[i])
        if not (math.isfinite(now_f) and math.isfinite(lt_i) and math.isfinite(ht_i) and math.isfinite(rk_i)):
            continue
        age = max(0.0, now_f - lt_i) + 1.0
        score = (age * max(0.0, rk_i)) / (max(0.0, ht_i) + 1.0)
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
    """Strict fixed-RAM sliding window backed by compressed bit-exact pages.

    `budget_bytes` caps uncompressed resident payloads; optional `max_backing_bytes`
    also caps compressed in-RAM `_backing` bytes (LRU eviction, spilling to `vault`
    if attached). Default `max_backing_bytes=None` preserves backward compatibility.
    """

    def __init__(
        self,
        budget_bytes: int = 2 * 1024 * 1024,
        vault_path: Optional[str] = None,
        max_backing_bytes: Optional[int] = None,
    ) -> None:
        self.engine_name: str = "xl-c99" if XL_LIB else "xl-py-parity"
        self.budget_bytes = max(4096, int(budget_bytes))
        self.max_backing_bytes = (
            max(1, int(max_backing_bytes)) if max_backing_bytes is not None else None
        )
        self._lock = threading.Lock()
        self._backing: Dict[str, XVMPageEntry] = {}
        self._backing_bytes = 0
        self._backing_evictions = 0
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

    def _set_backing_locked(self, url: str, entry: XVMPageEntry) -> None:
        prev = self._backing.get(url)
        if prev is not None:
            self._backing_bytes -= len(prev.compressed)
        self._backing[url] = entry
        self._backing_bytes += len(entry.compressed)

    def _enforce_backing_cap_locked(self, protected_url: Optional[str] = None) -> None:
        if self.max_backing_bytes is None:
            return
        while self._backing_bytes > self.max_backing_bytes and self._backing:
            candidates = [k for k in self._backing if k != protected_url]
            if not candidates:
                break
            non_res = [k for k in candidates if k not in self._resident]
            pool = non_res if non_res else candidates
            victim = min(pool, key=lambda k: self._backing[k].last_tick)
            removed = self._backing.pop(victim)
            self._backing_bytes -= len(removed.compressed)
            if victim in self._resident:
                self._resident_bytes -= len(self._resident.pop(victim))
                self._evictions += 1
            self._sem_ram.pop(victim, None)
            self._backing_evictions += 1

    def contains(self, url: str) -> bool:
        """Check whether `url` exists in RAM backing or mmap vault without decompressing or mutating LRU."""
        with self._lock:
            if url in self._backing:
                return True
            if self._vault is not None:
                return self._vault.contains(url)
            return False

    def put(self, url: str, page_obj: Dict[str, Any]) -> Dict[str, Any]:
        raw = json.dumps(page_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        comp = zlib.compress(raw, level=1)
        title = str(page_obj.get("title", url))
        preview = " ".join(str(b.get("text", ""))[:180] for b in (page_obj.get("blocks") or [])[:12])
        from xvm_mmap_vault import embed_text_64
        vec64 = embed_text_64(f"{title} {url} {preview}")
        with self._lock:
            if self._vault is not None:
                try:
                    self._vault.put_raw(url, comp, len(raw), digest)
                    self._vault.index_semantic(url, title, preview, vec=vec64)
                except Exception as exc:
                    logger.warning("XVM vault write failed for %s: %s", url, exc)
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
            self._set_backing_locked(url, entry)
            self._sem_ram[url] = (title[:140], vec64)
            self._admit_resident_locked(url, raw)
            self._enforce_backing_cap_locked(protected_url=url)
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
                        self._set_backing_locked(url, entry)
                        self._admit_resident_locked(url, raw)
                        self._enforce_backing_cap_locked(protected_url=url)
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
        # Oversized single page: never wipe existing resident cache if it cannot fit.
        if len(raw) > self.budget_bytes:
            return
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

        self._resident[url] = raw
        self._resident_bytes += len(raw)
        if self._resident_bytes > self._peak_resident_bytes:
            self._peak_resident_bytes = self._resident_bytes

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total_raw = sum(e.raw_bytes for e in self._backing.values())
            total_comp = self._backing_bytes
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
                "max_backing_bytes": self.max_backing_bytes,
                "resident_bytes": self._resident_bytes,
                "peak_resident_bytes": self._peak_resident_bytes,
                "backing_bytes": self._backing_bytes,
                "backing_evictions": self._backing_evictions,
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
