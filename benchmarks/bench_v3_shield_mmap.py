#!/usr/bin/env python3
"""
XENO-Browser v3.0 Benchmark:
  1. XL C99 HTML & Ad-Shield Scanner vs Pure Python html.parser on real 450+ KB GitHub HTML
  2. XVM mmap Persistent Disk Vault cold-start & zero-copy SHA-256 restore over 500 pages
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xl_html_shield
from xeno_browser import XenoHTMLParser, parse_html_document
from xvm_arena import XVMPageArena


def bench_html_shield() -> dict:
    # Fetch real GitHub repo HTML once
    req = urllib.request.Request("https://github.com/bahira/xeno", headers={"User-Agent": "XENO-Bench/3.0"})
    with urllib.request.urlopen(req, timeout=12) as r:
        raw_html = r.read().decode("utf-8", errors="replace")
    raw_bytes = len(raw_html.encode("utf-8"))
    raw_mb = raw_bytes / (1024 * 1024)

    # 1) Raw C99 xl_html_shield_strip speed
    t_c99 = []
    clean_html = ""
    blocked = 0
    for _ in range(40):
        t0 = time.perf_counter()
        clean_html, blocked, backend = xl_html_shield.strip_html_bloat(raw_html)
        t_c99.append(time.perf_counter() - t0)

    # Interleaved comparison (eliminates CPU frequency ramp bias)
    t_with, t_py = [], []
    for _ in range(12):
        t0 = time.perf_counter()
        p = XenoHTMLParser("https://github.com/bahira/xeno")
        p.feed(raw_html)
        p._flush()
        t_py.append(time.perf_counter() - t0)

        t0 = time.perf_counter()
        _ = parse_html_document(raw_html, "https://github.com/bahira/xeno")
        t_with.append(time.perf_counter() - t0)

    c99_ms = statistics.median(t_c99) * 1e3
    with_ms = statistics.median(t_with) * 1e3
    py_ms = statistics.median(t_py) * 1e3
    clean_bytes = len(clean_html.encode("utf-8"))
    return {
        "source": "https://github.com/bahira/xeno",
        "raw_html_kb": round(raw_bytes / 1024, 1),
        "clean_html_kb": round(clean_bytes / 1024, 1),
        "bytes_stripped_pct": round(100.0 * (1.0 - clean_bytes / max(1, raw_bytes)), 1),
        "c99_blocked_tags_comments": blocked,
        "c99_strip_ms": round(c99_ms, 3),
        "c99_strip_mbs": round(raw_mb / statistics.median(t_c99), 1),
        "full_parse_with_xl_shield_ms": round(with_ms, 2),
        "full_parse_pure_python_ms": round(py_ms, 2),
        "parse_speedup_x": round(py_ms / max(with_ms, 0.001), 2),
    }


def bench_mmap_vault() -> dict:
    with tempfile.TemporaryDirectory(prefix="xeno_mmap_bench_") as td:
        vpath = os.path.join(td, "xvm_vault.mmap")
        arena1 = XVMPageArena(budget_bytes=2 * 1024 * 1024, vault_path=vpath)
        for i in range(500):
            arena1.put(
                f"https://history.xeno.local/article/{i}",
                {"url": f"https://history.xeno.local/article/{i}", "title": f"Article {i}", "text": (f"XENO-MMAP-{i} " * 400)},
            )
        disk_kb = arena1.stats()["vault_disk_kb"]
        arena1.close()

        # Measure COLD START mmap index open across 500 persisted pages
        t0 = time.perf_counter()
        arena2 = XVMPageArena(budget_bytes=2 * 1024 * 1024, vault_path=vpath)
        cold_open_ms = (time.perf_counter() - t0) * 1e3

        # Measure 100 random zero-copy mmap SHA-256 restores
        t_rest = []
        for i in range(0, 500, 5):
            t1 = time.perf_counter()
            doc = arena2.get(f"https://history.xeno.local/article/{i}")
            t_rest.append((time.perf_counter() - t1) * 1e3)
            assert doc is not None
        st2 = arena2.stats()
        arena2.close()
        return {
            "persisted_pages": 500,
            "vault_disk_kb": disk_kb,
            "cold_start_mmap_open_ms": round(cold_open_ms, 2),
            "mmap_restore_median_ms": round(statistics.median(t_rest), 3),
            "mmap_restore_p95_ms": round(sorted(t_rest)[int(len(t_rest) * 0.95)], 3),
            "sha256_verifies": st2["mmap_sha256_verifies"],
            "peak_ram_kib": round(st2["peak_resident_bytes"] / 1024, 1),
        }


def main() -> int:
    res = {
        "xl_html_shield": bench_html_shield(),
        "xvm_mmap_vault": bench_mmap_vault(),
    }
    out = os.path.join(ROOT, "benchmarks", "v3_shield_mmap_results_2026-12-16.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=2)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
