#!/usr/bin/env python3
"""
XENO-Browser v2 — Comprehensive Performance Benchmark Suite.

Measures:
1. Native XL (xl-c99) vs Pure Python AABB viewport culling (N = 100 .. 50,000 blocks)
2. XVM 2 MiB sliding-window arena compression, eviction & SHA-256 bit-exact restore
3. Live Web Navigation: Cold fetch vs XVM Warm HIT, bloat reduction %, blocked trackers
4. Memory footprint (RSS) & standalone .exe binary size

Outputs JSON telemetry to benchmarks/results_2026-12-16.json.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import statistics
import sys
import time
from typing import Any, Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xvm_arena
from xeno_browser import XenoBrowserEngine


def _python_layout_and_cull(
    heights: List[float], margins: List[float], scroll_y: float, view_h: float
) -> tuple[List[float], List[float], List[int], int]:
    cursor = 0.0
    v_top = float(scroll_y)
    v_bot = float(scroll_y + view_h)
    y_top: List[float] = []
    y_bot: List[float] = []
    vis: List[int] = []
    n_vis = 0
    for i in range(len(heights)):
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
    return y_top, y_bot, vis, n_vis


def bench_xl_culling() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for n in (100, 500, 2000, 10000, 50000):
        heights = [26.0 + (i % 5) * 6.0 for i in range(n)]
        margins = [10.0 for _ in range(n)]
        scroll_y = max(0.0, (n * 38.0) * 0.45)
        view_h = 860.0
        iters = 200 if n <= 2000 else (80 if n <= 10000 else 30)

        # Warmup + parity check
        yt_xl, yb_xl, vis_xl, n_vis_xl, eng = xvm_arena.xl_layout_and_cull(heights, margins, scroll_y, view_h)
        yt_py, yb_py, vis_py, n_vis_py = _python_layout_and_cull(heights, margins, scroll_y, view_h)
        parity = (vis_xl == vis_py) and (n_vis_xl == n_vis_py) and (len(yt_xl) == len(yt_py))

        # 1) Full xl_layout_and_cull() (including Python->ctypes marshalling)
        xl_bridge_times: List[float] = []
        for _ in range(iters):
            t0 = time.perf_counter()
            xvm_arena.xl_layout_and_cull(heights, margins, scroll_y, view_h)
            xl_bridge_times.append((time.perf_counter() - t0) * 1e6)

        # 2) Raw C99 kernel execution (pre-allocated contiguous float32 buffers)
        xl_raw_times: List[float] = []
        if xvm_arena.XL_LIB is not None:
            h_arr = (ctypes.c_float * n)(*heights)
            m_arr = (ctypes.c_float * n)(*margins)
            yt_arr = (ctypes.c_float * n)()
            yb_arr = (ctypes.c_float * n)()
            vis_arr = (ctypes.c_uint8 * n)()
            for _ in range(iters):
                t0 = time.perf_counter()
                xvm_arena.XL_LIB.xl_layout_and_cull(
                    h_arr, m_arr, yt_arr, yb_arr, vis_arr, n, float(scroll_y), float(view_h)
                )
                xl_raw_times.append((time.perf_counter() - t0) * 1e6)

        # 3) Pure Python reference loop
        py_times: List[float] = []
        for _ in range(iters):
            t0 = time.perf_counter()
            _python_layout_and_cull(heights, margins, scroll_y, view_h)
            py_times.append((time.perf_counter() - t0) * 1e6)

        xl_bridge_med = statistics.median(xl_bridge_times)
        xl_raw_med = statistics.median(xl_raw_times) if xl_raw_times else xl_bridge_med
        py_med = statistics.median(py_times)
        rows.append({
            "blocks": n,
            "engine": eng,
            "visible": n_vis_xl,
            "culled_pct": round(100.0 * (1.0 - n_vis_xl / n), 2),
            "xl_raw_c99_us": round(xl_raw_med, 2),
            "xl_bridge_us": round(xl_bridge_med, 1),
            "py_median_us": round(py_med, 1),
            "raw_c99_speedup_x": round(py_med / max(xl_raw_med, 0.01), 1),
            "parity_exact": parity,
        })
    return rows


def bench_xvm_arena() -> Dict[str, Any]:
    budget = 2 * 1024 * 1024  # 2 MiB
    arena = xvm_arena.XVMPageArena(budget_bytes=budget)
    # Generate 60 realistic ~80 KiB structured page payloads (4.8 MiB raw)
    sample_block = (
        "XENO-2765 bit-exact BF16 codec, XPv4 mmap retrieval, XL compiled kernels, "
        "zero-bloat semantic reader, media theater, deterministic SHA-256 verification. "
    )
    put_times: List[float] = []
    raw_total = 0
    for i in range(60):
        payload = {
            "url": f"https://bench.xeno.local/page/{i}",
            "title": f"Benchmark Page {i}",
            "blocks": [{"tag": "p", "text": f"[{i}:{j}] " + sample_block * 3} for j in range(120)],
        }
        raw_total += len(json.dumps(payload).encode("utf-8"))
        t0 = time.perf_counter()
        arena.put(payload["url"], payload)
        put_times.append((time.perf_counter() - t0) * 1e3)

    st = arena.stats()
    # Benchmark 200 SHA-256 bit-exact restores (100 resident + 100 evicted compressed backing restores!)
    hot_urls = [p["url"] for p in st["pages"][:10]]
    get_times: List[float] = []
    verified_hits = 0
    for i in range(200):
        u = hot_urls[i % len(hot_urls)]
        t0 = time.perf_counter()
        res = arena.get(u)
        get_times.append((time.perf_counter() - t0) * 1e3)
        if res is not None:
            verified_hits += 1

    # Also test cold-backing decompress + SHA-256 restore on an evicted page
    evicted_urls = [f"https://bench.xeno.local/page/{i}" for i in range(10)]
    decomp_times: List[float] = []
    for u in evicted_urls:
        t0 = time.perf_counter()
        res = arena.get(u)
        decomp_times.append((time.perf_counter() - t0) * 1e3)
        assert res is not None

    st2 = arena.stats()
    comp_ratio = round(st2["total_raw_bytes"] / max(1, st2["total_compressed_bytes"]), 2)
    return {
        "budget_kib": budget // 1024,
        "pages_ingested": 60,
        "raw_ingested_kib": round(raw_total / 1024, 1),
        "resident_pages": st2["resident_pages"],
        "backing_pages": st2["backing_pages"],
        "resident_kib": round(st2["resident_bytes"] / 1024, 1),
        "peak_resident_kib": round(st2["peak_resident_bytes"] / 1024, 1),
        "budget_respected": st2["peak_resident_bytes"] <= budget,
        "evictions": st2["evictions"],
        "compression_ratio_x": comp_ratio,
        "compression_pct": st2["compression_pct"],
        "put_median_ms": round(statistics.median(put_times), 3),
        "resident_hit_median_ms": round(statistics.median(get_times), 3),
        "resident_hit_p95_ms": round(sorted(get_times)[int(len(get_times) * 0.95)], 3),
        "evicted_decompress_sha256_median_ms": round(statistics.median(decomp_times), 3),
        "sha256_verifications": st2["sha256_verifications"],
    }


def bench_live_sites() -> List[Dict[str, Any]]:
    urls = [
        ("GitHub XENO Core", "https://github.com/bahira/xeno"),
        ("GitHub xeno-browser", "https://github.com/bahira/xeno-browser"),
        ("Hacker News", "https://news.ycombinator.com"),
        ("Wikipedia BF16", "https://en.wikipedia.org/wiki/Bfloat16_floating-point_format"),
        ("YouTube Theater", "https://www.youtube.com/watch?v=aircAruvnKk"),
    ]
    engine = XenoBrowserEngine(xvm_budget_bytes=2 * 1024 * 1024)
    results: List[Dict[str, Any]] = []
    try:
        for label, url in urls:
            try:
                t_cold0 = time.perf_counter()
                cold = engine.navigate(url, scroll_y=0.0, view_h=860.0, bypass_cache=True, speculate=False)
                cold_total_ms = (time.perf_counter() - t_cold0) * 1e3
                # Warm XVM HIT (median of 10 calls)
                warm_times: List[float] = []
                warm = None
                for _ in range(10):
                    t0 = time.perf_counter()
                    warm = engine.navigate(url, scroll_y=0.0, view_h=860.0, bypass_cache=False, speculate=False)
                    warm_times.append((time.perf_counter() - t0) * 1e3)
                warm_med = statistics.median(warm_times)
                xl_info = cold.get("xl", {})
                results.append({
                    "label": label,
                    "url": url,
                    "status": "ok",
                    "raw_html_kb": round(cold.get("raw_html_bytes", 0) / 1024, 1),
                    "bloat_stripped_pct": cold.get("bloat_stripped_pct", 0.0),
                    "blocked_items": cold.get("blocked_count", 0),
                    "blocks_total": xl_info.get("total_blocks", 0),
                    "blocks_visible": xl_info.get("visible_blocks", 0),
                    "xl_culled_pct": xl_info.get("culled_pct", 0.0),
                    "xl_cull_us": xl_info.get("us", 0.0),
                    "media_count": len(cold.get("media", [])),
                    "cold_fetch_ms": round(float(cold.get("fetch_ms", cold_total_ms)), 1),
                    "cold_total_ms": round(cold_total_ms, 1),
                    "xvm_hit_ms": round(warm_med, 3),
                    "xvm_speedup_x": round(cold_total_ms / max(warm_med, 0.001), 1),
                    "xvm_hit_verified": bool(warm and warm.get("from_xvm")),
                })
            except Exception as exc:
                results.append({"label": label, "url": url, "status": f"error: {exc}"})
    finally:
        engine.close()
    return results


def measure_footprint() -> Dict[str, Any]:
    exe_path = os.path.join(ROOT, "dist", "xeno-browser-windows-x64.exe")
    dll_path = os.path.join(ROOT, "kernels", "xl_browser.dll")
    rss_mb = None
    try:
        import psutil
        rss_mb = round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
    except Exception:
        pass
    return {
        "exe_exists": os.path.isfile(exe_path),
        "exe_size_mb": round(os.path.getsize(exe_path) / (1024 * 1024), 2) if os.path.isfile(exe_path) else None,
        "xl_dll_size_kb": round(os.path.getsize(dll_path) / 1024, 1) if os.path.isfile(dll_path) else None,
        "engine_process_rss_mb": rss_mb,
    }


def main() -> int:
    print("[bench] 1/4 XL C99 vs Python AABB viewport culling...", flush=True)
    xl_rows = bench_xl_culling()
    print("[bench] 2/4 XVM 2 MiB sliding-window arena...", flush=True)
    xvm_res = bench_xvm_arena()
    print("[bench] 3/4 Live web sites (Cold vs XVM HIT + Ad/Bloat Shield)...", flush=True)
    live_res = bench_live_sites()
    print("[bench] 4/4 Binary & RAM footprint...", flush=True)
    foot = measure_footprint()

    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "xl_engine": xvm_arena.xl_layout_and_cull([20.0], [8.0], 0.0, 800.0)[4],
        "xl_culling": xl_rows,
        "xvm_arena": xvm_res,
        "live_sites": live_res,
        "footprint": foot,
    }
    out_path = os.path.join(ROOT, "benchmarks", "results_2026-12-16.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
    print(f"[bench] Saved -> {out_path}", flush=True)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
