# XENO-Browser v4.0 (`XL` + `XVM mmap` + `XENO-MEDIA v2` + `Modular Extensions`)

[![CI](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml/badge.svg)](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml)
[![Release Binaries](https://github.com/bahira/xeno-browser/actions/workflows/release-binaries.yml/badge.svg)](https://github.com/bahira/xeno-browser/releases)
[![GitHub Pages](https://img.shields.io/badge/Downloads-GitHub%20Pages-e0b05c)](https://bahira.github.io/xeno-browser/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

![XENO-Browser Session Diagnostics & Telemetry](benchmarks/session_diagnostics_board.png)

A zero-bloat, hyper-accelerated desktop & web media browser powered by:
- **[XL (`xeno-lang`)](https://github.com/bahira/xeno-lang)** compiled C99 AABB viewport culling (`xl-c99`, up to **450×** faster than pure Python)
- **[XVM (`xeno-osfs`)](https://github.com/bahira/xeno-osfs)** strict `2 MiB` compressed sliding-window page arena with **SHA-256** bit-exact restoration (**154×–1,454×** XVM HIT speedup)
- **XENO-MEDIA v1 (`tANS-11` 5-lane GPR-only C99)** lossless bit-exact (`memcmp == 0` + `CRC32`) image (`.ximg`) and PCM16 audio (`.xaud`) codec
- **Native Desktop Mode (`.exe`)** via Windows WebView2 / macOS WKWebView / Linux WebKitGTK with persistent profile (`%LOCALAPPDATA%\XENO-Browser\WebView2Profile`) for full **Google / Gmail / GitHub OAuth** sessions
- **Zero-Bloat Media Theater**, **Ad/Tracker Shield** (88%–99.5% bloat stripped), **Session & Bug Recorder** (`📋 Logs`), and the **5-second Tenor Choir Jingle** (`♫ Jingle`, natively decoded on-the-fly from `assets/xeno_jingle.xaud`!)
- **v3.2 Upgrades**: **Reader-to-Audio Podcast Mode** (`🔊 Listen` via native `window.speechSynthesis`), **`KeepAliveHTTPPool`** per-origin socket/TLS reuse, **`XPv4-mmap` `Ctrl+K` Semantic History Search**, and **XENO-MEDIA v2** RLE-tANS hybrid compression.

## Architecture

| Component | File | Role |
|---|---|---|
| **XL Viewport Culler** | [`kernels/layout_cull.xl`](kernels/layout_cull.xl) | Statically-shaped XL kernel computing vertical flow AABBs `(y_top, y_bot)` and exact visibility mask (`0` false negatives). |
| **XL XVM Victim Scorer** | [`kernels/xvm_evict.xl`](kernels/xvm_evict.xl) | XL eviction priority scorer `(age * raw_kb) / (hits + 1)` for the `2 MiB` sliding RAM window. |
| **C99 XL Native Runtime** | [`kernels/xl_browser_runtime.c`](kernels/xl_browser_runtime.c) | Compiled shared library (`xl_browser.dll` / `.so` / `.dylib`) with zero-copy cached `ctypes` buffers + bit-exact Python fallback. |
| **XL HTML & Ad-Shield** | [`kernels/html_shield.xl`](kernels/html_shield.xl) + [`kernels/xl_html_shield.c`](kernels/xl_html_shield.c) | Single-pass C99 raw-byte HTML bloat stripper (`66.9%` bytes stripped in `6.27 ms`, `1.67×–2.53×` faster full HTML parse). |
| **XVM `mmap` Disk Vault** | [`xvm_mmap_vault.py`](xvm_mmap_vault.py) + [`xvm_arena.py`](xvm_arena.py) | Out-of-core Win32 `MapViewOfFile` / POSIX `mmap` persistent vault (`500` pages = `99.1 KB` on disk, `15.2 ms` cold open, **`0.064 ms` (`64 µs`)** zero-copy SHA-256 restore!). |
| **XENO-MEDIA tANS-11 Codec** | [`kernels/xeno_media_codec.c`](kernels/xeno_media_codec.c) + [`xeno_media.py`](xeno_media.py) | 5-lane GPR-only zero-aware 11-bit tANS lossless media codec (`XIMG` Sub-Left RGBA/RGB + `XAUD` Delta+ZigZag PCM16, CRC32 bit-exact). |
| **Session & Bug Recorder** | [`session_recorder.py`](session_recorder.py) + [`tools/analyze_session_logs.py`](tools/analyze_session_logs.py) | Logs every navigation into JSONL, classifies web formats (`html_ssr`, `json_api`, `media_video_spa`, `oauth_login`), and generates annotated diagnostic PNGs. |
| **Browser Shell & Desktop App** | [`xeno_browser.py`](xeno_browser.py) | Multi-tab Obsidian & Warm Brass browser with Reader, `🌐 Live` (WebView2 persistent profile), Media Theater, XL/XVM/Logs inspectors, gzip HTTP fetch, and `♫ Jingle`. |

## Measured & Verified Benchmarks (`2026-12-16`, Windows x64, `gcc -O3`)

### 1. XENO-MEDIA v1 (`tANS-11` 5-Lane C99) — 100% Bit-Exact (`memcmp == 0` + CRC32)

| Asset | Format | Raw Size | XENO Size (Ratio) | Baseline Size | XENO Decode Speed | Speedup vs Baseline |
|---|---|---:|---:|---:|---:|---:|
| **5s Tenor Choir Jingle** (`xeno_jingle.xaud`) | `44.1 kHz` PCM16 | `430.7 KB` | **`298.1 KB` (`1.44×`)** | `391.9 KB` (`zlib`) | **`5.04 ms` (`83.5 MB/s` · `993×` RT)** | **1.26× faster & 24% smaller vs `zlib`** |
| **SSS Spritesheet** (`xeno_icons_sheet`) | `1024×512` RGBA | `2 048.0 KB` | **`673.1 KB` (`3.04×`)** | `480.8 KB` (`PNG`) | **`27.26 ms` (`73.4 MB/s`)** | **1.22× faster decode vs `PNG`** |
| **Diagnostics Board** | `1600×1020` RGB | `4 781.2 KB` | **`617.6 KB` (`7.74×`)** | `216.9 KB` (`PNG`) | **`58.10 ms` (`80.4 MB/s`)** | *Flat UI runs motivate v3.0 RLE-tANS hybrid* |

### 2. Navigation & XL Culling ([Full Report](benchmarks/BENCHMARK_REPORT_2026-12-16.md))

- **XL C99 AABB Culling (10,000 blocks)**: **`56.2 µs`** raw C99 vs `25,296 µs` Python (**450.1×** speedup, `parity_exact = true`).
- **Live Sites (Cold Fetch → XVM HIT)**: GitHub `xeno-browser` **`1,454×`** (`3,086 ms → 2.12 ms`, `99.2%` bloat cut), YouTube Theater **`1,152×`** (`131 ms → 0.11 ms`, `98.5%` bloat cut), Wikipedia BF16 **`154×`**.
- **Standalone Native `.exe`**: **`16.71 MB`** (`--onefile --windowed`), live engine RSS **`31.97 MB`** (~11× lighter than a single Chrome tab).

## Quickstart

```bash
# 1. Compile native C99 XL & XENO-MEDIA libraries
# Linux / macOS:
cc -O3 -Wall -Wextra -Werror -shared -fPIC kernels/xl_browser_runtime.c -o kernels/libxl_browser.so
cc -O3 -Wall -Wextra -Werror -shared -fPIC kernels/xeno_media_codec.c -o kernels/libxeno_media.so

# Windows (MinGW gcc):
gcc -O3 -Wall -Wextra -Werror -shared kernels/xl_browser_runtime.c -o kernels/xl_browser.dll
gcc -O3 -Wall -Wextra -Werror -shared kernels/xeno_media_codec.c -o kernels/xeno_media.dll

# 2. Launch native desktop window (or --server --port 8780)
python xeno_browser.py --desktop
```

## Tests & Benchmarks

```bash
python -m pytest -v
python benchmarks/bench_xeno_browser.py
python benchmarks/bench_xeno_media.py
```
