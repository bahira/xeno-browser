<div align="center">

# XENO-Browser v5.0

**Auto-Hybrid Hyper-Accelerated Desktop & Media Browser — 3 Native C99 Runtimes (`XL` + `XENO-MEDIA v2`) · `XVM mmap` · Split-View · PDF Reader · Offline Pins · E2E Sync · Windows DWM Dark Mode**

[![CI](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml/badge.svg)](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml)
[![Release Binaries](https://github.com/bahira/xeno-browser/actions/workflows/release-binaries.yml/badge.svg)](https://github.com/bahira/xeno-browser/releases)
[![GitHub Pages](https://img.shields.io/badge/Downloads-GitHub%20Pages-e0b05c)](https://bahira.github.io/xeno-browser/)
[![Native C99](https://img.shields.io/badge/Runtimes-3x%20C99%20(-O3%20-Werror)-38bdf8)](kernels/)
[![Tests](https://img.shields.io/badge/pytest-22%2F22%20PASS-10b981)](tests/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**[Download Binaries (`bahira.github.io/xeno-browser`)](https://bahira.github.io/xeno-browser/)** · **[Quickstart](#quickstart)** · **[XENO vs Chrome Benchmark](#xeno-browser-v41-vs-chrome--threejs-webgl)** · **[Architecture](#architecture)** · **[Modular Extensions](#modular-extension-system)** · **[Honest Limits](#honest-limits--webgl--threejs)**

![XENO-Browser v5.0 Animated Showcase](assets/xeno_demo.gif)

</div>

---

## Why XENO-Browser? (Auto-Hybrid Dual-Engine Architecture)

Modern browsers spend **2+ GB of RAM** keeping heavy JS bundles alive across tabs you are only reading. **XENO-Browser v4.1** splits the web cleanly into two lanes:

1. **⚡ Turbo XL + XVM Lane (Reading, Docs, GitHub, Wikipedia, ArXiv, HN, Media Theater)**
   - Strips **88%–99.5%** of trackers, scripts, and chrome in native C99 (`xl-shield-c99`), culls off-screen DOM blocks in **`56 µs` (`450×` vs Python)**, and stores every visited page inside a strict **`2 MiB` RAM window + `mmap` persistent disk vault (`64 µs` SHA-256 bit-exact restore)**.
2. **🌐 Auto-Live Native WebView2 GPU Lane (Google Search, Gemini AI Overview, Gmail, Three.js / WebGL, OAuth, Cloudflare)**
   - Interactive web apps, Google Search + Gemini AI Overviews, WebGL/Three.js 3D canvases, and Cloudflare human-verification pages automatically route to **Native Edge WebView2 / WKWebView** with an **isolated persistent profile** (`%LOCALAPPDATA%\XENO-Browser\profiles\<profile>\WebView2Profile`) — giving full Chromium GPU performance without bloating your reading tabs.

---

## XENO-Browser v4.1 vs Chrome & Three.js WebGL

> **100% measured on the same Windows 10 x64 machine (`2026-12-16`)** — raw JSON: [`benchmarks/xeno_vs_chrome_v41_2026-12-16.json`](benchmarks/xeno_vs_chrome_v41_2026-12-16.json).

### 1. Memory Footprint (Live RSS on Host)

| Browser / Engine | Active Processes | Measured Live RSS RAM | Ratio vs XENO |
|---|---:|---:|---:|
| **XENO-Browser v4.1 Engine** (`XL` + `XVM 2 MiB` + `mmap`) | `1` | **`30.0 MB`** | **`1.0×` (baseline)** |
| **Microsoft Edge** (live host baseline) | `5` | `225.8 MB` | `7.5×` heavier |
| **Google Chrome** (live host session) | `19` | `2 077.7 MB` (`2.08 GB`) | **`69.3×` heavier** |

### 2. Real-Site Speed & Bloat Reduction (`KeepAliveHTTPPool` + `gzip` + `xl-shield-c99` + `XVM`)

| Site | Routing Lane | Bloat Stripped | Cold Fetch (v4.1) | XVM Warm HIT | Speedup |
|---|---|---:|---:|---:|---:|
| **GitHub (`bahira/xeno`)** | ⚡ Turbo XL+XVM | **96.9 %** | `977.7 ms` *(5.56× faster than v2.0)* | **`4.13 ms`** | **236.6×** |
| **Wikipedia (`Bfloat16`)** | ⚡ Turbo XL+XVM | **93.0 %** | `312.0 ms` *(2.67× faster than v2.0)* | **`6.26 ms`** | **49.8×** |
| **Hacker News** | ⚡ Turbo XL+XVM | **88.0 %** | `703.5 ms` *(2.33× faster than v2.0)* | **`4.95 ms`** | **142.2×** |
| **YouTube Theater** | 🎬 Media Theater | **98.5 %** | `190.2 ms` | **`1.50 ms`** | **126.9×** |
| **Google Search (`?q=xeno+bf16`)** | 🌐 **Auto-Live WebView2 GPU** | — | Auto-routed to Native WebView2 | Full Search Bar + Gemini AI Overview | Native GPU |
| **Three.js (`threejs.org`)** | 🌐 **Auto-Live WebView2 GPU** | — | Auto-routed to Native WebView2 | Native Blink/V8/Direct3D11 WebGL | **Same FPS as Chrome** |

### 3. Native C99 Kernels & XENO-MEDIA v2 (`tANS-11` 5-Lane Lossless)

| Subsystem | Native C99 Library | Measured Performance | Integrity |
|---|---|---|---|
| **XL AABB Viewport Culler** | [`kernels/xl_browser_runtime.c`](kernels/xl_browser_runtime.c) | **`56.2 µs`** (10k blocks, **`450.1×`** vs Python) | `parity_exact = true` |
| **XL HTML & Ad-Shield** | [`kernels/xl_html_shield.c`](kernels/xl_html_shield.c) | **`66.9 %`** raw bytes stripped in `6.27 ms` (`1.67×–2.53×` parse) | Exact semantic parity |
| **XENO-MEDIA v2 (`XMG2` Image)** | [`kernels/xeno_media_codec.c`](kernels/xeno_media_codec.c) | **`11.40×`** lossless UI (`100.7 MB/s`), **`3.67×`** RGBA (beats `zlib`) | `memcmp == 0` + `CRC32` |
| **XENO-MEDIA v2 (`XAUD` Audio)** | [`kernels/xeno_media_codec.c`](kernels/xeno_media_codec.c) | **`1.44×`** (`-24 %` vs `zlib`), **`636×–993×`** realtime | `memcmp == 0` + `CRC32` |
| **XVM `mmap` Disk Vault** | [`xvm_mmap_vault.py`](xvm_mmap_vault.py) | `500` pages = `99.1 KB` disk · **`64 µs`** zero-copy restore | `SHA-256` bit-exact |

---

## Architecture

| Component | File | Role |
|---|---|---|
| **XL C99 Layout & Eviction** | [`kernels/layout_cull.xl`](kernels/layout_cull.xl) · [`kernels/xl_browser_runtime.c`](kernels/xl_browser_runtime.c) | Statically-shaped AABB culling + XVM victim scorer with zero-copy cached `ctypes` buffers. |
| **XL C99 HTML Shield** | [`kernels/html_shield.xl`](kernels/html_shield.xl) · [`kernels/xl_html_shield.c`](kernels/xl_html_shield.c) | Single-pass raw-byte stripper for `<script>`, `<style>`, `<svg>`, `<nav>`, `<header>`, `<footer>`, `<aside>`, `<form>`, comments. |
| **XENO-MEDIA v2 Codec** | [`kernels/xeno_media_codec.c`](kernels/xeno_media_codec.c) · [`xeno_media.py`](xeno_media.py) | 5-lane GPR-only `tANS-11` lossless codec (`XMG2` RLE+Sub-Left RGBA/RGB & `XAUD` Delta+ZigZag PCM16). Decodes the 5s Tenor Choir Jingle on-the-fly. |
| **XVM `mmap` + `XPv4` Search** | [`xvm_mmap_vault.py`](xvm_mmap_vault.py) · [`xvm_arena.py`](xvm_arena.py) | Strict 2 MiB RAM window + OS `mmap` disk vault + 64-D Tier-2 RAM semantic search in `Ctrl+K`. |
| **Modular Extensions** | [`xeno_modules.py`](xeno_modules.py) · [`modules/`](modules/) | Auto-discovered hot-toggleable `mod_*.py` plugins (`on_url`, `on_document`). |
| **Multi-Profiles & Prefs** | [`prefs_store.py`](prefs_store.py) | Isolated profiles (`--profile work`), persistent bookmarks (`★`), 1-click Chrome/Edge bookmark importer (`📥 Import`), and `Always-Live` domain rules. |
| **Desktop Shell & Podcast** | [`xeno_browser.py`](xeno_browser.py) | Native WebView2 desktop `.exe`, Keep-Alive HTTP pool, Media Theater, `🔊 Listen` offline Podcast Mode (`0.8×–2.0×`), and `📋 Logs` Session Recorder. |

---

## Modular Extension System

Drop any `mod_<name>.py` file into `modules/` (or `%LOCALAPPDATA%\XENO-Browser\modules\`) and toggle it live in **`🧩 Modules`**:

```python
XENO_MODULE = {
    "id": "my-extension",
    "name": "My Custom Module",
    "version": "1.0",
    "description": "Transforms URLs or Reader documents on the fly.",
    "enabled": True,
}

def on_url(url: str) -> str:
    return url  # e.g. rewrite or strip tracking params

def on_document(doc: dict) -> dict:
    return doc  # e.g. inject annotations, stats, or research links
```

Built-in modules included: **Privacy URL Cleaner** (`utm_*`/`fbclid`/`gclid`), **Reading Time & Word Stats**, and **ArXiv & GitHub Research Companion**.

---

## Quickstart

```bash
# 1. Compile the 3 native C99 runtimes (Linux/macOS)
cc -O3 -Wall -Wextra -Werror -shared -fPIC kernels/xl_browser_runtime.c -o kernels/libxl_browser.so
cc -O3 -Wall -Wextra -Werror -shared -fPIC kernels/xl_html_shield.c     -o kernels/libxl_html_shield.so
cc -O3 -Wall -Wextra -Werror -shared -fPIC kernels/xeno_media_codec.c   -o kernels/libxeno_media.so

# 2. Launch native desktop window (with isolated profile + persistent XVM mmap vault)
python xeno_browser.py --desktop --profile default

# 3. Run full test suite (17/17 PASS) & benchmarks
python -m pytest -v
python benchmarks/bench_xeno_vs_chrome.py
```

---

## Honest Limits & WebGL / Three.js

- **Three.js / WebGL / Shaders**: Reader mode strips JS and cannot run WebGL. In **Auto-Live Native WebView2 mode**, XENO-Browser delegates rendering to Edge Chromium's hardware-accelerated **Blink + V8 + Direct3D11/ANGLE GPU pipeline** — so **Three.js FPS is identical to Chrome/Edge (not magically faster per WebGL frame)**, while XENO's real advantage is keeping all your *other* reading/reference tabs at **~30 MB RSS instead of 2+ GB**!
- **Cloudflare / Anti-Bot / Google Login**: XENO never attempts to bypass CAPTCHAs or anti-bot checks. Sites returning HTTP `403`/`503` or listed in `Always-Live` (`google.com`, `accounts.google.com`, `threejs.org`, etc.) automatically hand off to the real **Native WebView2** window where you sign in or complete human verification normally with persistent cookies.
- **Part of the [XENO-2765 Ecosystem (`bahira/xeno`)](https://github.com/bahira/xeno)** · [`xenocodec` on PyPI](https://pypi.org/project/xenocodec/)
