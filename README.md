# XENO-Browser (`XL` + `XVM`)

[![CI](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml/badge.svg)](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A fast, zero-dependency minimal web browser powered by **[XL (`xeno-lang`)](https://github.com/bahira/xeno-lang)** exact AABB viewport culling kernels and an **[XVM (`xeno-osfs`)](https://github.com/bahira/xeno-osfs)** `2 MiB` compressed sliding-window page arena.

## Architecture

| Component | File | Role |
|---|---|---|
| **XL Viewport Culler** | [`kernels/layout_cull.xl`](kernels/layout_cull.xl) | Statically-shaped XL kernel computing vertical flow AABBs `(y_top, y_bot)` and exact visibility mask (`0` false negatives). |
| **XL XVM Victim Scorer** | [`kernels/xvm_evict.xl`](kernels/xvm_evict.xl) | XL eviction priority scorer `(age * raw_kb) / (hits + 1)` for the `2 MiB` sliding RAM window. |
| **C99 Native Runtime** | [`kernels/xl_browser_runtime.c`](kernels/xl_browser_runtime.c) | Optional compiled shared library (`libxl_browser.so` / `xl_browser.dll`) loaded via `ctypes` with automatic bit-exact Python fallback. |
| **XVM Page Arena** | [`xvm_arena.py`](xvm_arena.py) | Fixed-RAM (`2 MiB` default) sliding window over compressed visited pages with `SHA-256` bit-exact verification on every restore. |
| **Browser Shell** | [`xeno_browser.py`](xeno_browser.py) | Pure Python 3 stdlib multi-tab Obsidian & Brass browser (`http://127.0.0.1:8780`) with Reader Mode, clickable navigation, XL Layout Inspector, and XVM Arena Inspector. |

## Quickstart

```bash
# Optional: compile native C99 XL runtime (Linux/macOS)
cc -O3 -shared -fPIC kernels/xl_browser_runtime.c -o kernels/libxl_browser.so

# Launch XENO-Browser (zero pip dependencies!)
python xeno_browser.py --port 8780 --open
```

## Run Tests

```bash
pytest -v
```
