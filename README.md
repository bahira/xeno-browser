<div align="center">

# XENO-Browser v10.0.0

**Auto-Hybrid Hyper-Accelerated Desktop & Media Browser — 7 Native C99 Runtimes (`XL` + `xl_dom` + `xl_css` + `xl_layout` + `xl_paint` + `XENO-MEDIA v2` + `XMT1`) · `xeno-shell.exe` Rust/WebView2 (`871 KB`, 0 Crates, 84 Tests) · `199/200` Must-Have Complete · Telemetry & Crash Ring · Tor Lifecycle/Bridges · Zero-Copy XVM · 20-Tool MCP · CI Budgets & Golden XSS/CSP**

[![CI](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml/badge.svg)](https://github.com/bahira/xeno-browser/actions/workflows/ci.yml)
[![Release Binaries](https://github.com/bahira/xeno-browser/actions/workflows/release-binaries.yml/badge.svg)](https://github.com/bahira/xeno-browser/releases)
[![GitHub Pages](https://img.shields.io/badge/Downloads-GitHub%20Pages-e0b05c)](https://bahira.github.io/xeno-browser/)
[![Native C99](https://img.shields.io/badge/Runtimes-7x%20C99%20(-O3%20-Werror)-38bdf8)](kernels/)
[![Rust Shell](https://img.shields.io/badge/xeno--shell-871%20KB%20%7C%200%20crates%20%7C%2084%20tests-f2c97d)](native_host_rs/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**[Download Binaries (`bahira.github.io/xeno-browser`)](https://bahira.github.io/xeno-browser/)** · **[What's New in v10.0.0](#whats-new-in-v1000)** · **[Quickstart](#quickstart)** · **[Audit v8.1–v10.0 Inédits](docs/MASTER_AUDIT_TOP200_INEDITS_v8.1.md)** · **[Audit v8.0–v10.0](docs/MASTER_AUDIT_TOP200_v8.md)** · **[Architecture](#architecture)**

![XENO-Browser v10.0.0 Animated Showcase](assets/xeno_demo.gif)

</div>

---

## What's New in v10.0.0

Cumulative progress tracked honestly across `#1–#400`: **`99/100`** Must-Have + **`9/100`** Nice-to-Have in [`docs/MASTER_AUDIT_TOP200_v8.md`](docs/MASTER_AUDIT_TOP200_v8.md), and **`100/100`** Inédits Must-Have + **`0/100`** Inédits Nice-to-Have in [`docs/MASTER_AUDIT_TOP200_INEDITS_v8.1.md`](docs/MASTER_AUDIT_TOP200_INEDITS_v8.1.md) (**`199/200`** Must-Have complete, **`208/400`** total shipped; external paid Authenticode cert `#70` / issue `#7` and prospective Nice-to-Have items incl. `#101` QuickJS and `#386` OPDS remain honestly in Backlog).

- **Telemetry, Crash Ring, Watchdog, Zero-Copy XVM, Tor Lifecycle/Bridges & 20-Tool MCP (`e2416cc`)**:
  - [`xeno_telemetry_v10.py`](xeno_telemetry_v10.py): `measure_process_tree_rss` & `evaluate_memory_budget` (`#83`), `ColdStartProfiler` (`#84`), `CrashRingBuffer` with minidump pruning (`#90`), `StructuredJsonLogger` rotation (`#91`), `UiHeartbeatWatchdog` stall detection (`#282`), `sweep_obsolete_caches` `.tmp`/stale GC (`#290`), `diff_profile_configs` / `merge_profile_configs` (`#291`), and `export_portable_profile` / `import_portable_profile` (`#97`).
  - [`xvm_mmap_vault.py`](xvm_mmap_vault.py) (`#87`): zero-copy `get_view()` / `open_view()` / `iter_views()` / `release_view()` returning `memoryview` with atomic `active_views` `BufferError` guard before remap/close.
  - [`xeno_network_profile.py`](xeno_network_profile.py) (`#72`, `#73`): `TorLifecycleManager` (SHA-256 binary verifier, `torrc` generator, orphan PID cleanup, start/stop/status; **on-demand user/env Tor binary — not bundled**) plus `OBFS4_PRESET` / `SNOWFLAKE_PRESET` and `format_bridge_torrc_lines` (**external transport binaries `lyrebird`/`snowflake-client` not bundled**).
  - [`xeno_security_audit.py`](xeno_security_audit.py): `PhishingAllowlistStore` with false-positive telemetry & `.bak` rollback (`#79`), plus `read_http_stream_bounded` (`#287`).
  - [`mcp_server.py`](mcp_server.py) (`#96`): expanded from `13` to **`20` tools** (`list_tabs`, `close_tab`, `dom_dump`, `xl_render_snapshot`, `reading_list`, `domain_notes`, `unified_search`) plus `3` `xeno://*` resources — **`53 passed, 4 skipped`** (`tests/test_v10_reliability_and_mcp.py`, etc.), `SELF-CHECK OK`, `ruff`/`mypy` (Win + Linux) 0 errors.
- **Privacy v10, UX v10 Stores, Unified Search & Safe Transforms (`694bb24`)**:
  - [`xeno_privacy_v9.py`](xeno_privacy_v9.py): `BounceTrackingDetector` (`#267`), `VALID_REFERRER_POLICIES` / `enforce_referrer_header` / `build_referrer_policy_js` (`#272`), and idempotent `build_webrtc_device_mask_js` (`#276`).
  - [`xeno_ux_v10.py`](xeno_ux_v10.py): `STRICT_INTERNAL_CSP` / `inject_strict_csp` / `audit_internal_page_csp_and_xss` (`#76`, `#289`), `AsyncPreviewFaviconPool` with private/`.onion` bypass (`#86`), `ProfileManager` (`#98`), `SiteTypographyStore` / `build_text_zoom_js` (`#205`), DPAPI/PBKDF2 `IdentityProfileStore` (`#207`), `extract_clipboard_url_suggestion` (`#211`), `DomainUserAgentStore` / `UA_PRESETS` (`#212`), `ProtocolHandlerRegistry` (`#215`), `filter_open_tabs_by_domain` (`#218`), `TabMemoryWatermarkMonitor` (`#219`), and `recover_offline_tabs_from_xvm` (`#220`).
  - [`xeno_smart_ux.py`](xeno_smart_ux.py): `UnifiedKnowledgeIndex` (`#297`) and static declarative `SAFE_PAGE_TRANSFORMS` / `get_safe_page_transform_js` (`#298`) — **`42 passed in 2.78s`**, `ruff`/`mypy` (Win + Linux) 0 errors.
- **Rust `xeno-shell.exe` v10.0 (`7b08e7b`)**:
  - **`871 KB` (`891 904 B`, `< 960 000 B` budget)**, **0 external crates**, **0 production `.unwrap()`**, **`84/84 cargo test`**, `clippy --all-targets -- -D warnings` 0 warnings, **`--self-check`**, **`--doctor`** (`RUST_DOCTOR=PASS`, `rss_kb=5348`, `startup_ms=0.13`, `gdi_objects=0`, `user_objects=1`), **`--smoke-gui`** (`RUST_GUI_SMOKE=PASS`), and **`--jumplist`** (`RUST_JUMPLIST=PASS`, `task_count=4`).
  - Single-tab dirty-rect invalidation (`#82`), `SPI_GETHIGHCONTRAST` + `ThemePalette` + 8-zone `Tab`/`Shift+Tab` focus ring (`#88`), dynamic `WM_DPICHANGED` Per-Monitor DPI v2 font/chrome rescaling (`#89`), tab detach via `Ctrl+Shift+N` or vertical drag `> 40px` (`#202`, InPrivate moved to `Ctrl+Shift+I`), drag auto-scroll + `AlphaBlend` translucent drag-ghost pill (`#224`), dynamic `shell32.dll` AUMID + Jump List (`#230`), `WM_QUERYENDSESSION`/`WM_ENDSESSION` clean flush (`#292`), `Ctrl+Shift+G` quick domain switcher (`#218`), and RSS/startup timing in `--doctor` (`#83`, `#84`).
- **CI Bench & Size Budgets + Golden XSS/CSP Suite (`83c46e1`)**:
  - [`tools/check_ci_budgets.py`](tools/check_ci_budgets.py) (`#99`, `#288`): pure-stdlib benchmark floor + GCC/FTLC sink parity checker (`xl_layout_p2 >= 40 fps`, `xl_paint_opaque >= 200 Mpx/s`, `xl_layout_paint_dirty >= 100 fps`) and artifact size budget gate (`xeno-shell.exe <= 960 000 B`, C99 kernels `<= 300 000 B` each) with Markdown/JSON diff tables.
  - [`.github/workflows/ci.yml`](.github/workflows/ci.yml): wired `check_ci_budgets.py` into `bench-ftlc-linux` and `test-rust-shell` (`$GITHUB_STEP_SUMMARY` reports, `pyyaml` retained, `test-macos` gated on dispatch/schedule).
  - [`xeno_host_dialogs.py`](xeno_host_dialogs.py): strict `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:;">` on all HTML builders plus v10 formatters (`#83`, `#84`, `#90`, `#98`, `#218`, `#297`).
  - [`tests/test_v10_ci_budgets_and_golden.py`](tests/test_v10_ci_budgets_and_golden.py) (`#76`, `#289`): golden XSS/CSP test suite + budget/CI contract tests — **`28 passed in 1.22s`**, `ruff`/`mypy` (Win + Linux) 0 errors, `CI_YAML_OK`.
- **Previous `v9.0.0` / `v8.2.0` / `v8.1.0` / `v8.0.0` highlights** *(still active)*: P4 offline reader (`xeno_offline_reader.py`), `XMT1` 64×64 tiles, `xl_paint_text_aa`/`xl_paint_box_shadow`/`xl_layout_paint_dirty` (24-kernel GCC 15.2 vs FTLC `0.4.28` parity `sink=4245305704`), `ICoreWebView2_15` favicons, `--ephemeral`, `XDLT1` delta updater, Linux `.deb`/`AppDir` builder, `verify_gui_v9.py`, non-blocking `build-macos` in `release-binaries.yml`, SQLite `WAL`+`FTS5` (`xeno_sqlite_store.py`), Sync v3 LWW/tombstones (`xeno_sync_v3.py`), anonymized diagnostics `.zip`, `winget`/`Scoop` manifest generator, Vault v3 (RFC 6238 TOTP, `VaultSessionLock`, `SecureNote`, `RecoveryCodeSet`), userscripts `@grant`, streaming SHA-256/512, header grader `A+`–`F`, IDN/PNA firewall, `sanitize_pdf_bytes`, Adblock v2 EasyList, Tor `ControlPort` live client, and Power Suite (`xeno_power_features.py`).

> **CI / Platform note**: Windows, Linux, Rust (`xeno-shell`), and FTLC differential workflows are green. **`build-macos` in `release-binaries.yml` is decoupled and non-blocking (`continue-on-error: true`, `timeout-minutes: 15`)**; `test-macos` in `ci.yml` remains best-effort / nightly-dispatch only.

---

## Why XENO-Browser? (Auto-Hybrid Dual-Engine Architecture)

Modern browsers spend **2+ GB of RAM** keeping heavy JS bundles alive across tabs you are only reading. **XENO-Browser v6.7+** splits the web cleanly into two lanes:

1. **⚡ Turbo XL + XVM Lane (Reading, Docs, GitHub, Wikipedia, ArXiv, HN, Media Theater)**
   - Strips **88%–99.5%** of trackers, scripts, and chrome in native C99 (`xl-shield-c99`), culls off-screen DOM blocks in **`56 µs` (`450×` vs Python, historical `v2.0`/`v4.1` baseline)**, and stores every visited page inside a strict **`2 MiB` RAM window + `mmap` persistent disk vault (`64 µs` SHA-256 bit-exact restore; Python `mmap` slicing returns `bytes` copy)**.
2. **🌐 Auto-Live Native WebView2 GPU Lane (Google Search, Gemini AI Overview, Gmail, Three.js / WebGL, OAuth, Cloudflare)**
   - Interactive web apps, Google Search + Gemini AI Overviews, WebGL/Three.js 3D canvases, and Cloudflare human-verification pages automatically route to **Native Edge WebView2 / WKWebView** with an **isolated persistent profile** (`%LOCALAPPDATA%\XENO-Browser\profiles\<profile>\WebView2Profile`) — giving full Chromium GPU performance without bloating your reading tabs.

---

## XENO-Browser v4.1 vs Chrome & Three.js WebGL

> **Historical `v4.1` benchmark — 100% measured on the same Windows 10 x64 machine (`2026-12-16`)** (not re-measured on `v6.7+`) — raw JSON: [`benchmarks/xeno_vs_chrome_v41_2026-12-16.json`](benchmarks/xeno_vs_chrome_v41_2026-12-16.json).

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
| **XVM `mmap` Disk Vault** | [`xvm_mmap_vault.py`](xvm_mmap_vault.py) | `500` pages = `99.1 KB` disk · **`64 µs`** `mmap`-backed restore (`bytes` copy) | `SHA-256` bit-exact |

---

## Architecture

| Component | File | Role |
|---|---|---|
| **XL C99 Layout & Eviction** | [`kernels/layout_cull.xl`](kernels/layout_cull.xl) · [`kernels/xl_browser_runtime.c`](kernels/xl_browser_runtime.c) | Statically-shaped AABB culling + XVM victim scorer with zero-copy cached `ctypes` buffers. |
| **XL C99 HTML Shield** | [`kernels/html_shield.xl`](kernels/html_shield.xl) · [`kernels/xl_html_shield.c`](kernels/xl_html_shield.c) | Single-pass raw-byte stripper for `<script>`, `<style>`, `<svg>`, `<nav>`, `<header>`, `<footer>`, `<aside>`, `<form>`, comments. |
| **XENO-MEDIA v2 Codec** | [`kernels/xeno_media_codec.c`](kernels/xeno_media_codec.c) · [`xeno_media.py`](xeno_media.py) | 5-lane GPR-only `tANS-11` lossless codec (`XMG2` RLE+Sub-Left RGBA/RGB, `XAUD` Delta+ZigZag PCM16, `XBIN` generic byte stream for any format). Decodes the 5s Tenor Choir Jingle on-the-fly. |
| **XVM `mmap` + `XPv4` Search** | [`xvm_mmap_vault.py`](xvm_mmap_vault.py) · [`xvm_arena.py`](xvm_arena.py) | Strict 2 MiB RAM window + OS `mmap` disk vault + 64-D Tier-2 RAM semantic search in `Ctrl+K`. |
| **Modular Extensions** | [`xeno_modules.py`](xeno_modules.py) · [`modules/`](modules/) | Auto-discovered hot-toggleable `mod_*.py` plugins (`on_url`, `on_document`). |
| **Multi-Profiles & Prefs** | [`prefs_store.py`](prefs_store.py) | Isolated profiles (`--profile work`), persistent bookmarks (`★`), 1-click Chrome/Edge bookmark importer (`📥 Import`), and `Always-Live` domain rules. |
| **Desktop Shell & Podcast** | [`xeno_browser.py`](xeno_browser.py) | Native WebView2 desktop `.exe` (with `X-Xeno-Token` API auth & SSRF IP pinning), Keep-Alive HTTP pool, Media Theater, `🔊 Listen` offline Podcast Mode (`0.8×–2.0×`), and `📋 Logs` Session Recorder. |
| **Daily-Driver Store & UI** | [`xeno_daily_driver.py`](xeno_daily_driver.py) · [`xeno_tabs_state.py`](xeno_tabs_state.py) · [`xeno_single_instance.py`](xeno_single_instance.py) · [`xeno_native_host.py`](xeno_native_host.py) | Chrome-grade **incremental double-buffered composite tabs** (zero full-UI rebuild on open/close/title/audio/loading, `MouseUp` middle-click close on normal & pinned tabs, middle-click background open on bookmarks/links, width-lock during sequential close, live `🔊`/`🔇` audio toggle, real `×` close button, drop insertion bar, mousewheel overflow scroll), **Single-Instance Win32 Named Pipe IPC** (`PIPE_REJECT_REMOTE_CLIENTS`, `--new-instance` opt-out), live **GSUB-SHIELD** anti-phishing prompt, bounded LRU favicon bitmap cache, compact atomic JSON history/downloads writes, dark `Ctrl+F` find bar, permissions presets, and `--portable` mode. |
| **XL-Engine C99 P0–P4 & P6** | [`kernels/xl_dom.c`](kernels/xl_dom.c) · [`kernels/xl_css.c`](kernels/xl_css.c) · [`kernels/xl_layout.c`](kernels/xl_layout.c) · [`kernels/xl_paint.c`](kernels/xl_paint.c) · [`kernels/xl_font.h`](kernels/xl_font.h) · [`xeno_offline_reader.py`](xeno_offline_reader.py) | ISO C99 HTML→DOM, CSS (`var()`, `hsl`, `calc()`, `@media`, pseudo), `<style>`/`flex`/`overflow`/`position`/`z-index`/`<table>`/`<img>`, `xl_paint_text_aa`, `xl_paint_box_shadow`, `xl_layout_paint_dirty`, `XMT1` 64×64 tiles, P4 offline reader, 24-kernel parity (`sink=4245305704`). See [`docs/XL_ENGINE_PLAN.md`](docs/XL_ENGINE_PLAN.md). |
| **Security Audit, Privacy v10 & Smart UX** | [`xeno_security_audit.py`](xeno_security_audit.py) · [`xeno_privacy_v9.py`](xeno_privacy_v9.py) · [`xeno_ux_v10.py`](xeno_ux_v10.py) · [`xeno_smart_ux.py`](xeno_smart_ux.py) · [`xeno_pdf_shield.py`](xeno_pdf_shield.py) · [`xeno_diagnostics_export.py`](xeno_diagnostics_export.py) | Header grader `A+`–`F`, IDN/PNA firewall, Bloom filter, `PhishingAllowlistStore`, `read_http_stream_bounded`, streaming SHA-256/512, storage inspect/purge, TLS cert inspector, `fingerprint_guard`, reject-only `cookie_auto_reject`, `BounceTrackingDetector`, `Referrer-Policy`, WebRTC mask, UX v10 stores (`SiteTypography`, `IdentityProfile`, `DomainUserAgent`, `ProtocolHandler`, `ProfileManager`), `UnifiedKnowledgeIndex`, `SAFE_PAGE_TRANSFORMS`, and anonymized `.zip`. |
| **Telemetry & Reliability v10** | [`xeno_telemetry_v10.py`](xeno_telemetry_v10.py) · [`xvm_mmap_vault.py`](xvm_mmap_vault.py) | Process-tree RSS & memory budget (`#83`), `ColdStartProfiler` (`#84`), `CrashRingBuffer` (`#90`), `StructuredJsonLogger` (`#91`), `UiHeartbeatWatchdog` (`#282`), cache/`.tmp` sweeper (`#290`), profile diff/merge (`#291`), portable profile migrator (`#97`), and zero-copy `XVMMmapVault.get_view()` (`#87`). |
| **SQLite WAL+FTS5 & Sync v3 (v8.2)** | [`xeno_sqlite_store.py`](xeno_sqlite_store.py) · [`xeno_sync_v3.py`](xeno_sync_v3.py) · [`xeno_v5_utils.py`](xeno_v5_utils.py) | Pure-stdlib SQLite `WAL` + `FTS5` (`site:`/`before:`/`after:` DSL + JSON migration); incremental LWW/tombstone diff sync over `XSYNC2` (`PBKDF2 600k` + SHA256-CTR + HMAC-SHA256) + local folder adapter. |
| **Network Privacy & Tor Lifecycle** | [`xeno_network_profile.py`](xeno_network_profile.py) | Per-workspace `NetworkProfile`, live TCP `TorControlClient`, `TorLifecycleManager` (SHA-256 verifier, `torrc`, orphan PID cleanup; binary not bundled), `OBFS4_PRESET`/`SNOWFLAKE_PRESET` bridge presets (external transports not bundled), `Onion-Location`, `strip_tracking_params`, `Sec-GPC: 1`, kill-switch, and honest warning (*Tor provides onion routing + anti-leak, NOT full anonymity; WebView2 is not Tor Browser*). |
| **Power Suite, Adblock, Vault v3 & Grants** | [`xeno_power_features.py`](xeno_power_features.py) · [`xeno_adblock.py`](xeno_adblock.py) · [`xeno_password_vault.py`](xeno_password_vault.py) · [`xeno_userscripts.py`](xeno_userscripts.py) | Bangs, Speed Dial NTP, QR SVG, Reading List, Snapshots, Notes, bookmark dedup/repair, RSS/Atom, JSON/MD viewer; EasyList Adblock v2; DPAPI Vault v3 (RFC 6238 TOTP, audit, CSV, `VaultSessionLock`, `SecureNote`, `RecoveryCodeSet`); userscripts `@grant` validation & origin revocation. |
| **Packaging & Tooling** | [`xeno-browser.spec`](xeno-browser.spec) · [`tools/xeno_installer.iss`](tools/xeno_installer.iss) · [`tools/gen_pkg_manifests.py`](tools/gen_pkg_manifests.py) · [`tools/build_linux_pkg.py`](tools/build_linux_pkg.py) · [`tools/verify_gui_v9.py`](tools/verify_gui_v9.py) · [`tools/check_ci_budgets.py`](tools/check_ci_budgets.py) · [`xeno_updater.py`](xeno_updater.py) · [`xeno_host_dialogs.py`](xeno_host_dialogs.py) · [`pyproject.toml`](pyproject.toml) | PyInstaller spec (7 C99 DLLs), Inno Setup (`v10.0.0`), `XDLT1` delta updater, `winget`/`Scoop` generator, Linux `.deb`/`AppDir` builder, DPI/GDI QA harness, CI benchmark & artifact size budget gate, CSP-strict dialog formatters, `ruff`, `mypy`. |
| **Native Rust + WebView2 (`xeno-shell`)** | [`native_host_rs/`](native_host_rs/) · [`tools/fetch_webview2_sdk.py`](tools/fetch_webview2_sdk.py) | Zero-dependency Rust Win32 Obsidian Dark **multi-tab Edge WebView2 browser** linking **all 7 C99 kernels statically** + pure C99 COM bridge ([`wv2_bridge.c`](native_host_rs/c_src/wv2_bridge.c)) — **`871 KB` (`891 904 B`)** release `.exe`, **0 external crates**, dirty-rect tabs, high-contrast/UIA focus ring, DPI v2 rescaling, tab detach/ghost, Jump List, `WM_ENDSESSION`, `Ctrl+Shift+G`, `--doctor` (`rss_kb`/`startup_ms`/`GetGuiResources`), `--smoke-gui`, `--jumplist`, **`84/84 cargo test`**. |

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
# 1. Compile all 7 native C99 runtimes (Linux/macOS; macOS builds are best-effort/nightly only)
cc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_browser_runtime.c -o kernels/libxl_browser.so
cc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_html_shield.c     -o kernels/libxl_html_shield.so
cc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xeno_media_codec.c   -o kernels/libxeno_media.so
cc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_dom.c             -o kernels/libxl_dom.so
cc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_paint.c           -o kernels/libxl_paint.so
cc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_css.c             -o kernels/libxl_css.so
cc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC -Ikernels kernels/xl_layout.c kernels/xl_css.c kernels/xl_paint.c -o kernels/libxl_layout.so

# 2. Launch native desktop window (with isolated profile + persistent XVM mmap vault; add --portable to stay local)
python xeno_browser.py --desktop --profile default

# 3. Run full test suite, static checks & P6 XL-Engine diff harness
python -m pytest -q
ruff check .
mypy .
python benchmarks/xl_diff_harness.py
```

---

## Agent Usage (MCP)

`mcp_server.py` is a minimal MCP (Model Context Protocol) stdio server, stdlib-only, that exposes this browser to LLM agents. It speaks newline-delimited JSON-RPC 2.0 and forwards tool calls to the local token-authenticated HTTP API (loopback only, `X-Xeno-Token`).

```bash
# 1. Run the browser headless (server mode, loopback by default) with a known token
$env:XENO_API_TOKEN = "change-me-16-to-128-chars"   # PowerShell (bash: export ...)
python xeno_browser.py --port 8780

# 2. Check the MCP server locally (no network)
python mcp_server.py --self-check

# 3. Point your MCP client at it
```

MCP client config:

```json
{
  "mcpServers": {
    "xeno-browser": {
      "command": "python",
      "args": ["mcp_server.py", "--base-url", "http://127.0.0.1:8780"],
      "env": {"XENO_API_TOKEN": "change-me-16-to-128-chars"}
    }
  }
}
```

Tools exposed (`20` total): **v1 core** (`xeno_health`, `xeno_navigate` with `render: "html"` artifact, `xeno_prefetch`, `xeno_search`, `xeno_xvm_stats`, `xeno_open_native`, `xeno_sessions`) + **v2 offline-safe tools** (`xeno_security_audit`, `xeno_clean_url`, `xeno_eval_omnibox`, `xeno_extract_structured`, `xeno_adblock_test`, `xeno_feed_parse`) + **v10 extended tools** (`list_tabs`, `close_tab`, `dom_dump`, `xl_render_snapshot`, `reading_list`, `domain_notes`, `unified_search`). Resources exposed (`resources/list` & `resources/read`): `xeno://shortcuts`, `xeno://diagnostics`, `xeno://audit-top200`. Tool failures come back as `isError: true` with a readable message; unknown tools are JSON-RPC `-32602`.

Protocol profile: legacy MCP era (`initialize` handshake), accepting `2025-11-25` and `2025-06-18`; modern (2026-07-28) clients fall back automatically. Details and citations: `docs/goal/M2-mcp-protocol.md`. The API surface it wraps is inventoried in `docs/goal/M1-api-surface.md`.

An `opencode.json` project config is included for OpenCode itself (server `xeno-browser`, `protocol: "legacy"`, token read from `XENO_API_TOKEN`): set the token, start the browser with `--port 8780`, and the MCP tools appear in the next OpenCode session.

> Security: keep the API bound to loopback. The token is a capability: anyone who has it can drive the browser. Never expose the port on a network interface without `--allow-remote` and a review of `xeno_network_profile.py`.

---

## Clean-Room Milestones `M6`–`M8` (2026-12-21, PR #4 `eb34f54`) & `v6.7.0` Hardening (2026-12-23)

**`98/98` pytest PASS** (`98 passed, 1 warning in 33.65s`; the 1 warning is Pillow's expected `DecompressionBombWarning` fired by the 25M-pixel test proving the `16,777,216`-pixel favicon cap). **`ruff check .` → 0 errors**, **`mypy` (all 21 source Python files, Linux & Windows) → 0 errors**, and all 3 C99 DLLs rebuilt cleanly with `gcc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes` (0 warnings even under `-pedantic -Wconversion -Wshadow`). Live interactive `GSUB-SHIELD` tester at **[bahira.github.io/xeno-browser](https://bahira.github.io/xeno-browser/)**.

```mermaid
flowchart LR
  Input["Web Page / PDF / URL"] --> PDF["M6 XENO-PDF-SHIELD<br/>blocks /JS & #XX escapes"]
  Input --> GSUB["M7 XENO-GSUB-SHIELD<br/>1 236 B .otf LT4 + LT6 Fmt 3"]
  Input --> Media["M8 XMVP (4.80 kbps) +<br/>H264-BIPRED-CNN (0.78 ms)"]
  PDF --> Arena["XVMPageArena (rss_delta=0.00 MiB)"]
```

| Milestone | Measured Result | Key Capability |
| :--- | :--- | :--- |
| **`M6` `XENO-PDF-SHIELD`** | **Live-wired** (`_apply_pdf_shield_to_doc`) | Blocks `/JS`, `/JavaScript`, `/OpenAction`, `/AA`, `/Launch`, `/RichMedia`, `/EmbeddedFiles` (incl. `#XX` hex escapes); renders safe `/FunctionType 4` PPM into `XVMPageArena` |
| **`M7` `XENO-GSUB-SHIELD`** | **`1 236 B .otf`**, M7: `13.00 µs/call` (`76 920 urls/s`) | OpenType 1.9 `GSUB` `LookupType 4` (`doubleclick.net`, `googlesyndication.com`, `google-analytics.com`, `taboola.com` → `TRACKER`; `paypal-login.evil`, `secure-verify.xyz` → `PHISH`; `github.com`, `arxiv.org` → `SAFE`) + `LookupType 6 Format 3` chaining (`login`+`verify`/`confirm`, `account`+`suspended` → `PHISH`); `utm_*`/`fbclid`/`gclid` are stripped by `modules/mod_url_cleaner.py` |
| **`M8` `XMVP` & `H264-BIPRED-CNN`** | 720p `CBP=0`: **`20 B/frame (4.80 kbps @ 30 fps)`**, **`5 347 / 5 694 FPS`** | ITU-T H.264 §8.4.2.3.2 integer `conv3x3` **`0.78 ms/layer (83.7 Mpx/s, 0 diff)`** |
| **`v6.7.0` Packaging Smoke** | `xeno-browser.spec` (`upx=False`, Pillow + `pypdf` + 3 C99 libs + 5 assets + `modules/*.py`) | `status=ok`, `version=v6.7.0`, `modules_loaded=3`, `xeno_media=xeno-tans11-5lane`, `xl_html_shield=xl-shield-c99`, `url_shield=xl-url-shield-c99`, `xl_browser=xl-c99`, `GET /api/update-apply` → `405`, `POST /api/navigate` no token → `403`, `GET /api/prefs` no token → `403`, `/assets/xeno_jingle.wav` → `200` (`441044 B`) |
| **Linux Runtime & Vault** *(2026-12-21)* | `xl_layout_and_cull` `13.82 → 2.09 ms` (`6.6×` faster bridge) | `xl_html_shield` `387.1 MB/s` C99 (`302.5 MB/s` bridge); `max_backing_bytes=2 MiB` → `rss_delta=0.00 MiB`; `XAUD` `1.44×` (`1 991×` RT) |

## XENO Ecosystem

| Repository | Role | Live GitHub Pages |
| :--- | :--- | :--- |
| **[`bahira/bahira.github.io`](https://github.com/bahira/bahira.github.io)** | Ecosystem Observatory Hub & Top 10 `M1`–`M10` Portal | **[bahira.github.io](https://bahira.github.io/)** |
| **[`bahira/xeno`](https://github.com/bahira/xeno)** | Lossless `BF16` codec, `XPv4-ADAPTIVE`, `XENO-PTE`, `XENO-LAZARUS`, CUDA `sm_75+`, Lean 4 | **[bahira.github.io/xeno](https://bahira.github.io/xeno/)** |
| **[`bahira/xeno-lang`](https://github.com/bahira/xeno-lang)** | `XL` v1.4.2 AI-native language → C99 / AVX-512 `vpternlogd` / CUDA `lop3` / WGSL | **[bahira.github.io/xeno-lang](https://bahira.github.io/xeno-lang/)** |
| **[`bahira/xeno-osfs`](https://github.com/bahira/xeno-osfs)** | Transparent compressed VFS (`LD_PRELOAD` / Win32 IAT), `XENO-PTE`, `XENO-LAZARUS`, `XVM` | **[bahira.github.io/xeno-osfs](https://bahira.github.io/xeno-osfs/)** |
| **[`bahira/SpearVM`](https://github.com/bahira/SpearVM)** | CPU SIMD math, `SPUR-64` & `SPUR-TERNLOG` W^X JIT, `SPUR-KAN`, `XPv4` | **[bahira.github.io/SpearVM](https://bahira.github.io/SpearVM/)** |
| **[`bahira/xeno-browser`](https://github.com/bahira/xeno-browser)** | Auto-hybrid browser, `PDF-SHIELD`, `GSUB-SHIELD`, `XMVP`, `H264-BIPRED-CNN` | **[bahira.github.io/xeno-browser](https://bahira.github.io/xeno-browser/)** |
| **[`bahira/kernel-forge`](https://github.com/bahira/kernel-forge)** | Certified minimax kernels (Bernstein + exact rational) & `KILO-PDF` `/FunctionType 4` | **[bahira.github.io/kernel-forge](https://bahira.github.io/kernel-forge/)** |
| **[`bahira/xeno-kernel`](https://github.com/bahira/xeno-kernel)** | Bare-metal UEFI x86-64 microkernel decoding `XENO` containers (`xeno_core.h`) | **[bahira.github.io/xeno-kernel](https://bahira.github.io/xeno-kernel/)** |

---

## Honest Limits & WebGL / Three.js

- **Three.js / WebGL / Shaders**: Reader mode strips JS and cannot run WebGL. In **Auto-Live Native WebView2 mode**, XENO-Browser delegates rendering to Edge Chromium's hardware-accelerated **Blink + V8 + Direct3D11/ANGLE GPU pipeline** — so **Three.js FPS is identical to Chrome/Edge (not magically faster per WebGL frame)**, while XENO's real advantage is keeping all your *other* reading/reference tabs at **~30 MB RSS instead of 2+ GB**!
- **Cloudflare / Anti-Bot / Google Login**: XENO never attempts to bypass CAPTCHAs or anti-bot checks. Sites returning HTTP `403`/`503` or listed in `Always-Live` (`google.com`, `accounts.google.com`, `threejs.org`, etc.) automatically hand off to the real **Native WebView2** window where you sign in or complete human verification normally with persistent cookies.
- **Win32/WebView2 vs Linux**: `xeno_native_host.py` (multi-tab shared `CoreWebView2Environment`, DWM dark titlebar) and Windows shortcut installer are Win32-only; Linux uses Tier 2 (`pywebview`/WebKitGTK) while all 3 C99 kernels (`kernels/*.c`) and XVM/mmap modules are portable.
- **XVM `_backing` RAM vs `max_backing_bytes`**: `budget_bytes` (default `2 MiB`) caps *uncompressed* `_resident` pages. By default (`max_backing_bytes=None`), compressed `_backing` stays in RAM for fast reload; pass `max_backing_bytes=<bytes>` to strictly cap compressed RAM via LRU eviction (spilling cleanly to the attached `XVMMmapVault`).
- **`kernels/html_shield.xl` status**: Upgraded to **real compilable XL source** in PR #4 (`eb34f54`), alongside the high-speed C99 stripper in `kernels/xl_html_shield.c`.
- **`XBIN` generic lane vs zlib**: `pack_bytes`/`unpack_bytes` give bit-exact + CRC32 coverage of *any* byte format (HTML, CSS, JS, JSON, UTF-8, binary) through the same tANS-11 engine. Measured on this Windows 10 x64 host (Python 3.10, MinGW gcc 15.2, `benchmarks/bench_xeno_media_xbin.py`): packing is **`2.6×–5×` faster** than `zlib.compress(6)` and unpacking is at parity with inflate, but the output is **`1.0×–2.6×` larger than zlib** on text/binaries (`index.html`: `18.8 KiB` vs `8.0 KiB`; WAV: `395.8` vs `391.9 KiB`). The XVM vault therefore keeps `zlib`; `XBIN` is for a uniform zero-dependency container, not for best ratio.
- **Fresh Linux x86_64 measurements (`Intel Xeon @ 2.00 GHz`, GCC 13.3, Python 3.12, branch `fix/xvm-adblock-cache-vault`)**:
  - `xl_layout_and_cull` (`n=10000`): raw C99 `43.3 µs` (`84.1×` vs Python `3638.0 µs`), thread-safe `array.array` bridge `2086.6 µs` (`1.74×` vs Python, up from `0.22×` before fixing the stale `_XL_BUF_CACHE`).
  - `xl_layout_and_cull_buffers` *(2026-12-25, Windows 10 x64, Python 3.10)*: hot-path variant returning the raw `array('f')`/`bytearray` buffers with no output copies: **`-54%` median** vs the list API (same-process A/B, median of 100 calls, `n=10 000`, gc on and off). Absolute bridge times are noisy across runs (`1.7–4.1 ms`), so only the ratio is quoted; the C kernel itself is `41.7 µs`.
  - XVM put/get profile *(same host, 264 KiB page)*: `arena.put` `19–30 ms` dominated by JSON serialization (`~10 ms`), `zlib.compress(6)` (`4–7 ms`), `sha256` (`~1.9 ms`) and vault writes (`~3 ms`); `arena.get` `~1.6 ms` is essentially the `zlib.decompress` floor (`~1.35 ms`). Since 2026-12-25 the arena stores at `zlib` level 1: `compress(1)` `1.89 ms` vs `compress(6)` `3.85 ms` (**`3.3×` faster**, output `+21%` on the bench payload), `arena.put` down to `12.3 ms`. `XBIN` stays the lazy/on-demand lane (any format, fast pack) rather than the vault format.
  - `xl_html_shield` (`1 MiB` HTML): raw C99 `2.71 ms` (`387.1 MB/s`), Python bridge `3.47 ms` (`302.5 MB/s`); `xl_url_is_blocked` ctypes loop `1973.2 ns/call`.
  - `xvm_mmap_vault` (`500` pages = `99.1 KiB` disk): `arena.get` median `55.3 µs` (p95 `628.5 µs`), `vault.get` median `29.0 µs` (p95 `59.2 µs`); note Python `mmap` slicing returns `bytes` (copy), not a zero-copy `memoryview`.
  - `xeno_media` (`XAUD` 5s Tenor Choir): `1.44×` (`298.1` vs `430.7 KB`), `1991×` realtime (`1.11×` vs `zlib`), bit-exact; `XIMG` decode `36.25 ms` (`0.81×` vs PNG, `0.22×` vs `zlib`).
- **Part of the [XENO-2765 Ecosystem (`bahira/xeno`)](https://github.com/bahira/xeno)** · [`xenocodec` on PyPI](https://pypi.org/project/xenocodec/)
