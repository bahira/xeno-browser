# XENO-Browser v7 Production-Ready Benchmark Report (2026-12-27)

- **Host**: `Windows-10-10.0.19045-SP0`
- **Python**: `3.10.4`
- **Raw JSON**: [`v7_production_results_2026-12-27.json`](v7_production_results_2026-12-27.json)

| Subsystem | Measured Metric | Result |
|---|---|---:|
| **Incremental Tab Engine** | 50 tabs, `5000` reconciles | **`40.94 µs/op`**, **`0` destroyed** on title update |
| **Chrome Width-Lock Layout** | 12 tabs, `5000` passes | **`10.47 µs/op`** |
| **DailyDriverStore (`history.json`)** | `200` atomic writes (compact, no fsync) | median **`4.59 ms`** (p95 `7.625 ms`, **`209.3 visits/s`**) |
| **`xl_paint` (C99 zero-div + 4px unroll)** | Opaque `1200x1600`, `120` rects | **`1.432 ms`** (**`2933.0 Mpx/s`**) |
| **`xl_paint` (C99 zero-div + 4px unroll)** | Alpha-blend `1200x1600`, `120` rects | **`19.036 ms`** (**`220.6 Mpx/s`**) |
| **`xl_css` (C99 P1 parser)** | `99.3 KiB` (`1200` rules) | **`2.15 ms`** (**`45.1 MB/s`**, **`0.79×`** vs Python regex) |
| **`xl_css_match_style` (C99 cascade)** | 50 rules, specificity + `!important` | **`46.2 µs/element`** |
| **`xl_dom` (C99 P0)** | `index.html` (`29355 B`, `235` nodes) | **`0.556 ms`** (**`50.4 MB/s`**) |
| **`xl_layout_and_cull_buffers`** | `10 000` blocks zero-copy bridge | **`0.077 ms`** |
| **Live `GSUB-SHIELD` (cached `.otf`)** | Anti-phishing URL classification | **`14.73 µs/URL`** (**`67874 URLs/s`**) |
| **Single-Instance Named Pipe IPC** | Local Win32 round-trip | **`0.275 ms`** median |

## Production `--onedir` Build & Native Rust Shell (`native_host_rs/`)

| Artifact | Size | Cold Start | Verification |
|---|---:|---:|---|
| **PyInstaller `--onedir`** (`dist/xeno-browser-windows-x64/`) | `8.57 MB` exe / `59.05 MB` total | **`1 104.5 ms`** | `ONEDIR_SMOKE=PASS` (all 6 C99 DLLs, `405`/`403` guards, `441 044 B` WAV) |
| **Inno Setup 7.1.1 Installer** (`dist/xeno-browser-setup-windows-x64.exe`) | **`24.03 MB`** (`lzma2/ultra64`, PE `MZ=True`) | — | Per-user installer bundling `--onedir` + `xeno-shell.exe` + `WebView2Loader.dll` |
| **Native Rust + WebView2 Browser** (`native_host_rs/target/release/xeno-shell.exe`) | **`422 KB`** (`143×` smaller than `--onedir`) | **`37.58 ms`** cold start (`1 917.6 ms` WebView2 init) | `RUST_SELF_CHECK=PASS` + `RUST_GUI_SMOKE=PASS` + **`RUST_WEBVIEW2_SMOKE=PASS`** (`XENO_WV2_OK`, `cargo clippy -D warnings` 0, `7/7 cargo test`) |

### Direct Static C99 Kernels from Rust (`xeno-shell.exe --bench`, zero ctypes/GIL)

| Kernel | Second run (post-rebuild) | First run |
|---|---:|---:|
| **`xl_dom`** (`index.html`, `29 355 B`) | **`0.269 ms` (`104.1 MB/s`)** | `0.296 ms` (`94.5 MB/s`) |
| **`xl_css`** (`1 200` rules) | **`1.052 ms` (`86.7 MB/s`)** | `0.849 ms` (`107.5 MB/s`) |
| **`xl_paint` opaque** (`1200×1600`, 120 rects) | **`1.355 ms` (`3 100.3 Mpx/s`)** | `0.836 ms` (`5 026.3 Mpx/s`) |
| **`xl_paint` alpha** (`1200×1600`, 120 rects) | **`16.382 ms` (`256.4 Mpx/s`)** | `10.765 ms` (`390.2 Mpx/s`) |
| **`xl_layout_and_cull`** (`10 000` blocks) | **`118.00 µs`** | `87.60 µs` |

