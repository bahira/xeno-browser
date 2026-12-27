#!/usr/bin/env python3
"""Comprehensive v7 Production-Ready benchmark suite for XENO-Browser.

Measures real live performance on this host and writes:
  - benchmarks/v7_production_results_2026-12-27.json
  - benchmarks/BENCHMARK_REPORT_v7_2026-12-27.md
"""

from __future__ import annotations

import array
import ctypes
import json
import os
import platform
import re
import statistics
import sys
import tempfile
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_daily_driver import DailyDriverStore
from xeno_gsub_shield import check_url_phishing_shield
from xeno_single_instance import SingleInstanceServer, try_forward_to_existing_instance
from xeno_tabs_state import compute_locked_top_tab_widths, reconcile_tab_ops
from xvm_arena import xl_layout_and_cull_buffers


def _lib_path(base: str) -> str:
    ext = ".dll" if sys.platform == "win32" else (".dylib" if sys.platform == "darwin" else ".so")
    prefix = "" if sys.platform == "win32" else "lib"
    return os.path.join(ROOT, "kernels", f"{prefix}{base}{ext}")


def bench_tabs() -> dict:
    cur = list(range(1, 51))
    n_iter = 5000
    t0 = time.perf_counter()
    destroyed = 0
    for i in range(n_iter):
        # Simulate title update on 1 tab (incremental: no structural change)
        diff = reconcile_tab_ops(cur, cur)
        destroyed += len(diff["remove_ids"])
        if i % 25 == 0:
            nxt = cur.copy()
            nxt.pop(10)
            nxt.append(10000 + i)
            reconcile_tab_ops(cur, nxt)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    tabs = [{"pinned": (i < 2)} for i in range(12)]
    t1 = time.perf_counter()
    for _ in range(n_iter):
        compute_locked_top_tab_widths(1280, tabs, locked_normal_w=120, min_w=92, max_w=216, pin_w=58, gap=3)
    dt_w_ms = (time.perf_counter() - t1) * 1000.0
    return {
        "iterations": n_iter,
        "reconcile_us_per_op": round((dt_ms * 1000.0) / n_iter, 2),
        "destroyed_on_title_update": destroyed,
        "width_lock_us_per_op": round((dt_w_ms * 1000.0) / n_iter, 2),
    }


def bench_daily_driver() -> dict:
    times_ms = []
    with tempfile.TemporaryDirectory(prefix="xeno_bench_dd_") as td:
        store = DailyDriverStore(td)
        for i in range(200):
            t0 = time.perf_counter()
            store.record_visit(f"https://example.org/page/{i}", f"Page {i}")
            times_ms.append((time.perf_counter() - t0) * 1000.0)
    return {
        "visits": len(times_ms),
        "median_ms": round(statistics.median(times_ms), 3),
        "p95_ms": round(sorted(times_ms)[int(len(times_ms) * 0.95)], 3),
        "visits_per_sec": round(1000.0 / max(1e-6, statistics.mean(times_ms)), 1),
    }


def bench_xl_paint() -> dict:
    lib = ctypes.CDLL(_lib_path("xl_paint"))
    lib.xl_paint_boxes.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_size_t,
    ]
    lib.xl_paint_boxes.restype = ctypes.c_int

    fb_w, fb_h = 1200, 1600
    fb = (ctypes.c_uint8 * (fb_w * fb_h * 4))()
    n_boxes = 120
    xs = (ctypes.c_float * n_boxes)(*[(i * 37) % 1000 for i in range(n_boxes)])
    ys = (ctypes.c_float * n_boxes)(*[(i * 53) % 1400 for i in range(n_boxes)])
    ws = (ctypes.c_float * n_boxes)(*[200.0 + (i % 5) * 40.0 for i in range(n_boxes)])
    hs = (ctypes.c_float * n_boxes)(*[80.0 + (i % 4) * 30.0 for i in range(n_boxes)])
    opaque_cols = (ctypes.c_uint32 * n_boxes)(*[0xFF182233 for _ in range(n_boxes)])
    alpha_cols = (ctypes.c_uint32 * n_boxes)(*[0x80F2C97D for _ in range(n_boxes)])

    px_total = sum(float(ws[i]) * float(hs[i]) for i in range(n_boxes))

    # Warmup
    lib.xl_paint_boxes(fb, fb_w, fb_h, xs, ys, ws, hs, opaque_cols, n_boxes)
    lib.xl_paint_boxes(fb, fb_w, fb_h, xs, ys, ws, hs, alpha_cols, n_boxes)

    op_times = []
    al_times = []
    for _ in range(50):
        t0 = time.perf_counter()
        lib.xl_paint_boxes(fb, fb_w, fb_h, xs, ys, ws, hs, opaque_cols, n_boxes)
        op_times.append((time.perf_counter() - t0) * 1000.0)
        t1 = time.perf_counter()
        lib.xl_paint_boxes(fb, fb_w, fb_h, xs, ys, ws, hs, alpha_cols, n_boxes)
        al_times.append((time.perf_counter() - t1) * 1000.0)

    op_med = statistics.median(op_times)
    al_med = statistics.median(al_times)
    return {
        "viewport": f"{fb_w}x{fb_h}",
        "boxes": n_boxes,
        "opaque_median_ms": round(op_med, 3),
        "opaque_mpx_per_sec": round((px_total / 1e6) / (op_med / 1000.0), 1),
        "alpha_median_ms": round(al_med, 3),
        "alpha_mpx_per_sec": round((px_total / 1e6) / (al_med / 1000.0), 1),
    }


def bench_xl_css() -> dict:
    lib = ctypes.CDLL(_lib_path("xl_css"))
    lib.xl_css_rule_count.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.xl_css_rule_count.restype = ctypes.c_size_t
    lib.xl_css_match_style.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.xl_css_match_style.restype = ctypes.c_size_t

    snippet = (
        "/* card component */\n"
        ".card-{i} {{ color: #f3efe6; background: #0c0f16; padding: 12px; margin: 8px; }}\n"
        "div.card-{i}#hero-{i} {{ color: #f2c97d !important; font-size: 16px; }}\n"
    )
    css = "".join(snippet.format(i=i) for i in range(600)).encode("utf-8")
    css_len = len(css)

    # C99 parse timing
    c_times = []
    for _ in range(30):
        t0 = time.perf_counter()
        rc = lib.xl_css_rule_count(css, css_len)
        c_times.append((time.perf_counter() - t0) * 1000.0)
    c_med = statistics.median(c_times)

    # Python regex baseline
    rule_re = re.compile(r"([^{}]+)\{([^{}]+)\}")
    css_str = css.decode("utf-8")
    py_times = []
    for _ in range(30):
        t0 = time.perf_counter()
        py_rc = len(rule_re.findall(css_str))
        py_times.append((time.perf_counter() - t0) * 1000.0)
    py_med = statistics.median(py_times)

    # Cascade match on a smaller realistic sheet (50 rules)
    small_css = "".join(snippet.format(i=i) for i in range(25)).encode("utf-8")
    out = ctypes.create_string_buffer(2048)
    m_times = []
    for _ in range(100):
        t0 = time.perf_counter()
        lib.xl_css_match_style(small_css, len(small_css), b"div", 3, b"hero-12", 7, b"card-12", 7, out, len(out))
        m_times.append((time.perf_counter() - t0) * 1e6)

    return {
        "stylesheet_kb": round(css_len / 1024.0, 1),
        "c99_rules": int(rc),
        "py_rules": int(py_rc),
        "c99_parse_median_ms": round(c_med, 3),
        "c99_mb_per_sec": round((css_len / (1024.0 * 1024.0)) / (c_med / 1000.0), 1),
        "py_regex_median_ms": round(py_med, 3),
        "speedup_vs_py_regex": round(py_med / max(1e-6, c_med), 2),
        "match_style_50_rules_us": round(statistics.median(m_times), 1),
    }


def bench_xl_dom_and_cull() -> dict:
    dom_lib = ctypes.CDLL(_lib_path("xl_dom"))
    dom_lib.xl_dom_node_count.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    dom_lib.xl_dom_node_count.restype = ctypes.c_size_t
    with open(os.path.join(ROOT, "index.html"), "rb") as fh:
        html = fh.read()
    dom_times = []
    for _ in range(50):
        t0 = time.perf_counter()
        nodes = dom_lib.xl_dom_node_count(html, len(html))
        dom_times.append((time.perf_counter() - t0) * 1000.0)
    dom_med = statistics.median(dom_times)

    n_blocks = 10000
    heights = array.array("f", [42.0] * n_blocks)
    margins = array.array("f", [12.0] * n_blocks)
    cull_times = []
    for _ in range(50):
        t0 = time.perf_counter()
        xl_layout_and_cull_buffers(heights, margins, 5000.0, 900.0)
        cull_times.append((time.perf_counter() - t0) * 1000.0)
    return {
        "index_html_bytes": len(html),
        "xl_dom_nodes": int(nodes),
        "xl_dom_median_ms": round(dom_med, 3),
        "xl_dom_mb_per_sec": round((len(html) / (1024.0 * 1024.0)) / (dom_med / 1000.0), 1),
        "cull_10k_buffers_median_ms": round(statistics.median(cull_times), 3),
    }


def bench_gsub_and_ipc() -> dict:
    # Warm singleton
    check_url_phishing_shield("https://github.com/bahira/xeno")
    t0 = time.perf_counter()
    for _ in range(1000):
        check_url_phishing_shield("https://paypal-login.evil/account")
    gsub_us = ((time.perf_counter() - t0) * 1e6) / 1000.0

    ipc_ms = None
    if sys.platform == "win32":
        prof = f"bench_ipc_{uuid.uuid4().hex[:8]}"
        srv = SingleInstanceServer(prof, lambda _u: None)
        srv.start()
        try:
            deadline = time.time() + 1.0
            while time.time() < deadline:
                if try_forward_to_existing_instance(prof, "", timeout_ms=50):
                    break
                time.sleep(0.01)
            rtts = []
            for _ in range(50):
                t1 = time.perf_counter()
                try_forward_to_existing_instance(prof, "https://github.com/bahira/xeno", timeout_ms=100)
                rtts.append((time.perf_counter() - t1) * 1000.0)
            ipc_ms = round(statistics.median(rtts), 3)
        finally:
            srv.stop()

    return {
        "gsub_shield_us_per_url": round(gsub_us, 2),
        "gsub_urls_per_sec": round(1e6 / max(1e-6, gsub_us), 0),
        "single_instance_ipc_median_ms": ipc_ms,
    }


def main() -> int:
    results = {
        "date": "2026-12-27",
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "tabs": bench_tabs(),
        "daily_driver": bench_daily_driver(),
        "xl_paint": bench_xl_paint(),
        "xl_css": bench_xl_css(),
        "xl_dom_cull": bench_xl_dom_and_cull(),
        "gsub_ipc": bench_gsub_and_ipc(),
    }

    json_path = os.path.join(ROOT, "benchmarks", "v7_production_results_2026-12-27.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)

    t = results["tabs"]
    dd = results["daily_driver"]
    xp = results["xl_paint"]
    xc = results["xl_css"]
    xd = results["xl_dom_cull"]
    gi = results["gsub_ipc"]

    md = f"""# XENO-Browser v7 Production-Ready Benchmark Report (2026-12-27)

- **Host**: `{results['platform']}`
- **Python**: `{results['python']}`
- **Raw JSON**: [`v7_production_results_2026-12-27.json`](v7_production_results_2026-12-27.json)

| Subsystem | Measured Metric | Result |
|---|---|---:|
| **Incremental Tab Engine** | 50 tabs, `{t['iterations']}` reconciles | **`{t['reconcile_us_per_op']} µs/op`**, **`{t['destroyed_on_title_update']}` destroyed** on title update |
| **Chrome Width-Lock Layout** | 12 tabs, `{t['iterations']}` passes | **`{t['width_lock_us_per_op']} µs/op`** |
| **DailyDriverStore (`history.json`)** | `{dd['visits']}` atomic writes (compact, no fsync) | median **`{dd['median_ms']} ms`** (p95 `{dd['p95_ms']} ms`, **`{dd['visits_per_sec']} visits/s`**) |
| **`xl_paint` (C99 zero-div + 4px unroll)** | Opaque `{xp['viewport']}`, `{xp['boxes']}` rects | **`{xp['opaque_median_ms']} ms`** (**`{xp['opaque_mpx_per_sec']} Mpx/s`**) |
| **`xl_paint` (C99 zero-div + 4px unroll)** | Alpha-blend `{xp['viewport']}`, `{xp['boxes']}` rects | **`{xp['alpha_median_ms']} ms`** (**`{xp['alpha_mpx_per_sec']} Mpx/s`**) |
| **`xl_css` (C99 P1 parser)** | `{xc['stylesheet_kb']} KiB` (`{xc['c99_rules']}` rules) | **`{xc['c99_parse_median_ms']} ms`** (**`{xc['c99_mb_per_sec']} MB/s`**, **`{xc['speedup_vs_py_regex']}×`** vs Python regex) |
| **`xl_css_match_style` (C99 cascade)** | 50 rules, specificity + `!important` | **`{xc['match_style_50_rules_us']} µs/element`** |
| **`xl_dom` (C99 P0)** | `index.html` (`{xd['index_html_bytes']} B`, `{xd['xl_dom_nodes']}` nodes) | **`{xd['xl_dom_median_ms']} ms`** (**`{xd['xl_dom_mb_per_sec']} MB/s`**) |
| **`xl_layout_and_cull_buffers`** | `10 000` blocks zero-copy bridge | **`{xd['cull_10k_buffers_median_ms']} ms`** |
| **Live `GSUB-SHIELD` (cached `.otf`)** | Anti-phishing URL classification | **`{gi['gsub_shield_us_per_url']} µs/URL`** (**`{int(gi['gsub_urls_per_sec'])} URLs/s`**) |
| **Single-Instance Named Pipe IPC** | Local Win32 round-trip | **`{gi['single_instance_ipc_median_ms']} ms`** median |
"""
    md_path = os.path.join(ROOT, "benchmarks", "BENCHMARK_REPORT_v7_2026-12-27.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(md)

    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
