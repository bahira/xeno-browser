# XENO-Browser v11.0.0 — Full Architectural Cartography

> **Baseline measured**: commit `9034bb3` (HEAD after Wave 1 v11.0 merges `25178a4`, `f12fb6b`, `bb76a7f`, `a293f24`, `9034bb3`, plus upstream MCP sanitizer `7f6f5d6`/`735525e`), on `2027-01-02`.
> **Top-400 honest status**: **`309 / 400`** shipped (`99/100` v8 Must + `50/100` v8 Nice + `100/100` v8.1 Must + `60/100` v8.1 Nice) · **`91 / 400`** remaining Backlog (`1` Must-Have `#70` Authenticode + `50` v8 Nice + `40` v8.1 Nice). See [MASTER_AUDIT_TOP200_v8.md](MASTER_AUDIT_TOP200_v8.md) and [MASTER_AUDIT_TOP200_INEDITS_v8.1.md](MASTER_AUDIT_TOP200_INEDITS_v8.1.md).
> **Wave 2 note**: Host-level integration (`xeno_host_commands.py`, `xeno_native_host.py`, `xeno_updater.py`, `xeno-browser.spec`, `.shift-left.json`) lands on the parallel `host-integrator-v11` lane; this cartography documents the exact repository state at `9034bb3` plus the v11.0.0 manifest/audit updates.

---

## 1. Architectural Map

```mermaid
flowchart TD
    User["User / Desktop / CLI / LLM Agent"] --> PyHost["Python / WinForms Host (xeno_native_host.py)"]
    User --> RustShell["Rust Win32 Shell (xeno-shell.exe v11.0.0)"]
    User --> CLI["Remote & Offline CLI (tools/xeno_cli.py)"]
    User --> MCP["MCP Server (mcp_server.py: 21 stdio + HTTP/SSE)"]

    RustShell --> WV2Bridge["C99 COM Bridge (wv2_bridge.c)"]
    WV2Bridge --> EdgeWV2["Edge WebView2 GPU Lane (Live Apps & WebGL)"]
    RustShell --> RustStore["Rust Store & Tabs (store.rs / tabs.rs / ipc.rs)"]
    RustShell --> Kernels

    CLI --> IPC["Win32 Named Pipe / Loopback HTTP API"]
    MCP --> PromptGuard["Context Sanitizer (prompt_guard.py)"]
    MCP --> IPC
    IPC --> PyServer["HTTP Server & Reader Lane (xeno_browser.py)"]

    PyHost --> UXLayer["UX, Themes & Workspaces (v8-v11 Modules)"]
    PyHost --> SecLayer["Security, Privacy & Crypto (v8-v11 Modules)"]
    PyHost --> SciProto["Science & Alt Protocols (v11 Modules)"]
    PyServer --> OfflineReader["P4 Offline Reader (xeno_offline_reader.py)"]
    PyServer --> XVM["XVM 2 MiB Arena + Zero-Copy mmap Vault"]

    UXLayer --> DailyStore["Storage (SQLite WAL+FTS5 / Vault v3 / XSYNC2)"]
    SecLayer --> DailyStore
    SciProto --> OfflineReader
    OfflineReader --> Kernels

    subgraph Kernels["7 Static/Shared Native C99 Kernels (Zero -lm, 31 Benchmarks)"]
        direction LR
        K1["xl_browser / xl_html_shield"]
        K2["xl_dom / xl_css / xl_layout"]
        K3["xl_paint / xeno_media (XMG2, XMT1, XMD1)"]
    end

    Kernels --> Parity["GCC 15.2 / FTLC 0.4.28 / UBSan (sink=4245438238)"]
```

---

## 2. Script-Measured LOC Inventory (`9034bb3`)

All counts below were measured directly by Python script on the repository tree (excluding `target/`, `sdk/`, `__pycache__/`, `.git/`, `dist/`, `build/`).

| Layer / Directory | Extensions | Files | Total Lines (LOC) | Bytes |
|---|---|---:|---:|---:|
| **Root Python (`*.py`)** | `.py` | `38` | `50 372` | `2 067 542` |
| **Rust Shell (`native_host_rs/`)** | `.rs`, `.c`, `.h`, `.toml` | `11` | `15 835` | `566 269` |
| **C99 & XL Kernels (`kernels/`)** | `.c`, `.h`, `.inc`, `.xl` | `13` | `12 220` | `437 434` |
| **Plugins (`modules/`)** | `.py` | `3` | `121` | `3 883` |
| **Tooling & Packaging (`tools/`)** | `.py`, `.c`, `.h`, `.iss`, `.ps1`, `.sh` | `13` | `3 700` | `144 747` |
| **Test Suite (`tests/`)** | `.py` | `56` | `17 524` | `724 794` |
| **Benchmarks (`benchmarks/`)** | `.py`, `.c`, `.h`, `.html`, `.md`, `.json` | `17` | `2 728` | `110 341` |
| **Documentation (`docs/`)** *(pre-CARTOGRAPHY_v11)* | `.md` | `12` | `2 262` | `272 825` |
| **Tracked Code + Docs Subtotal** | *(above layers)* | **`163`** | **`104 762`** | **`4 327 835`** |

### Largest Core Source Files (Measured)

| File | LOC | Bytes | Role |
|---|---:|---:|---|
| `xeno_native_host.py` | `12 112` | `524 536` | WinForms/WebView2 desktop host (decomposition ongoing via `xeno_host_dialogs.py`, Wave 2 `xeno_host_commands.py`) |
| `native_host_rs/src/win32_shell.rs` | `8 988` | `332 046` | Win32 GDI Obsidian/AMOLED/High-Contrast shell, MRU, Zen, `--app`, Mica, EcoQoS, RTL, DPI v2, Jump List |
| `xeno_science_v11.py` | `3 811` | `149 663` | 17 offline scientific & engineering viewers, SVG renderers & calculators (`#322`–`#339`) |
| `xeno_workspace_ux_v11.py` | `3 657` | `139 892` | Workspaces, BM25 RAG, extractive TL;DR, themes/AMOLED, Vim hints, importers & accessibility (`#122`–`#380`) |
| `xeno_browser.py` | `3 389` | `155 472` | Loopback HTTP API server, Reader lane, Media Theater, Podcast mode |
| `kernels/xl_css.c` | `3 098` | `104 195` | C99 CSS parser (`var()`, `hsl`, `calc()`, `@media`, pseudo, `grid-template-columns`, 2D `transform`) |
| `xeno_protocols_v11.py` | `2 704` | `109 504` | Gemini/Gopher/IPFS local/ActivityPub/OPDS/OPML/WebMCP/HAR/Element Picker/signed recipes (`#182`–`#400`) |
| `kernels/xl_layout.c` | `2 581` | `103 487` | C99 box/flex/grid/table/position/z-index/transform layout & `xl_layout_paint_dirty` |
| `kernels/xl_paint.c` | `1 891` | `66 408` | C99 RGBA8 zero-`-lm` paint, AA text, box-shadow, SVG path, LRU glyph cache, Bayer dither, Lanczos-2 |
| `xeno_power_features.py` | `1 804` | `69 606` | Bangs, Speed Dial NTP (CSP meta), Reading List, QR SVG, Notes, RSS/Atom, JSON/MD viewer (CSP meta) |
| `native_host_rs/c_src/wv2_bridge.c` | `1 746` | `54 378` | Pure C99 Edge WebView2 COM bridge (InPrivate, Downloads, Print, Favicons, Proxy, CapturePreview) |
| `xeno_ux_v10.py` | `1 721` | `67 341` | `STRICT_INTERNAL_CSP`, async favicon pool, `ProfileManager`, typography/UA/identity/protocol stores |
| `xeno_smart_ux.py` | `1 683` | `67 654` | Instant calc, frecency, `FormDraftStore`, `UnifiedKnowledgeIndex`, `SAFE_PAGE_TRANSFORMS`, dev tools |
| `native_host_rs/src/store.rs` | `1 637` | `60 124` | Atomic `.bak` persistence (`theme`, `rtl_ui`, `ui_density`, `permissions.tsv`, zoom, dark origins) |
| `kernels/xeno_media_codec.c` | `1 602` | `61 527` | `tANS-11` 5-lane codec (`XMG2`, `XAUD`, `XBIN`, `XMT1` 64×64 tiles, `XMD1` inter-frame delta) |
| `xeno_telemetry_v10.py` | `1 568` | `62 679` | RSS budget, cold-start profiler, crash ring-buffer, JSON log rotation, watchdog, cache GC |
| `xeno_privacy_v9.py` | `1 549` | `63 800` | Storage inspector/purge, TLS inspector, bounce purger, Referrer-Policy, WebRTC mask, burn-on-close |
| `xeno_crypto_v11.py` | `1 000` | `43 479` | Merkle log, GF(256) Shamir, aliases, hash ring, CRDT, crypto-shredding, duress, SSH, TTL, Diceware, zeroize |

---

## 3. What We Have in `v11.0.0`

| Subsystem | Verified State (`9034bb3`) | Key Artifacts & Evidence |
|---|---|---|
| **7 Native C99 Kernels (Zero `-lm`)** | **31 benchmarked kernels**, GCC 15.2 `-O3` = FTLC `0.4.28 -O3` = FTLC `0.4.28 -O1 -fsanitize=undefined` | **`ALL_KERNELS_OK|sink=4245438238`**; all 7 DLLs `<= 300 000 B` (`xl_browser` `40 511 B`, `xl_html_shield` `48 423 B`, `xeno_media` `68 737 B`, `xl_dom` `81 712 B`, `xl_paint` `103 774 B`, `xl_css` `106 640 B`, `xl_layout` `228 740 B`); `pytest` XL v11+v9 **`28 passed in 1.02s`**. |
| **Rust/WebView2 Shell (`xeno-shell.exe`)** | **`v11.0.0`**, **`901 120 B` (`880 KB`)**, **`0` external crates**, **`0` production `.unwrap()`** | **`106/106 cargo test` (`0.33s`)**, `clippy --all-targets -- -D warnings` clean, `--self-check` PASS, `--doctor` (`rss_kb=5252`, `startup_ms=0.14`, `eco_qos=OK`, `gdi_objects=0`, `user_objects=1`), `--smoke-gui` PASS, `--jumplist` (`task_count=4`). |
| **MCP Server + Context Guard** | **`21` stdio tools** + **`3` `xeno://` resources** + loopback **`McpHttpSseServer`** | `mcp_server.py` (incl. `xeno_sanitize_context` backed by `prompt_guard.py` from `7f6f5d6`), Bearer `hmac.compare_digest`, Host/Origin guard, `/sse`, `/message`, `/health`; **`64 passed`** (protocols/crypto/MCP suite). |
| **Python / WinForms Desktop Host** | Dual-lane hybrid host + extracted dialogs/CLI | `xeno_native_host.py`, `xeno_browser.py`, `xeno_host_dialogs.py` (strict CSP), `xeno_offline_reader.py` (strict CSP), `tools/xeno_cli.py` (`health`, `navigate`, `tabs`, `search`, `export-docs`, `offline-render`, `doctor`). |
| **Security, Privacy & Local-First Crypto** | Pure-stdlib defense-in-depth | `xeno_adblock.py` (EasyList v2), `xeno_gsub_shield.py`, `xeno_pdf_shield.py` (`sanitize_pdf_bytes`), `xeno_password_vault.py` (DPAPI + TOTP + `VaultSessionLock` + `SecureNote`), `xeno_security_audit.py` (`A+`–`F`, IDN, PNA, Bloom, `PhishingAllowlistStore`), `xeno_privacy_v9.py`, `xeno_network_profile.py` (Tor `ControlPort` + `TorLifecycleManager`*, bridges*), `xeno_crypto_v11.py` (**13 exports**). |
| **Science, Protocols & Workspace UX** | Pure-stdlib offline toolchains (zero CDN) | `xeno_science_v11.py` (**32 exports**, 17 tools), `xeno_protocols_v11.py` (**35 exports**, alt protocols/WebMCP/HAR/Element Picker/signed recipes/corpus), `xeno_workspace_ux_v11.py` (**43 exports**, workspaces/BM25 RAG/TL;DR/AMOLED/Vim/importers/accessibility), `xeno_power_features.py` (direct CSP meta), `xeno_sqlite_store.py` (WAL+FTS5), `xeno_sync_v3.py` (`XSYNC2`). |
| **XVM Storage & Packaging** | `2 MiB` RAM cap + zero-copy `memoryview` | `xvm_arena.py`, `xvm_mmap_vault.py` (`get_view`/`BufferError` guard), `xeno-browser.spec`, `tools/xeno_installer.iss` (`11.0.0`), `tools/build_linux_pkg.py`, `tools/gen_pkg_manifests.py`, `tools/check_ci_budgets.py`, `tools/verify_gui_v9.py`. |

*\*External Tor (`tor.exe`) and pluggable transport (`lyrebird`/`snowflake-client`) binaries are intentionally not bundled in the repository.*

---

## 4. What Was Missing Before `v11.0.0` vs What `v11.0.0` Shipped

| Domain | Missing at `v10.0.0` (`15137ee` / `735525e`) | Shipped in `v11.0.0` Wave 1 (`25178a4`–`9034bb3`) |
|---|---|---|
| **XL-Engine C99** | 24 kernels (still linked `-lm` for `xl_paint`/`xl_css`/`xl_layout`); no CSS Grid, SVG path, 2D transform, glyph cache, tile delta, Bayer dithering, or Lanczos-2 resampler. | **31 zero-`-lm` kernels** (`sink=4245438238` across GCC, FTLC, FTLC UBSan): `#106` Grid, `#109` SVG path, `#112` 2D transform, `#343` LRU glyph cache (`12.3×`–`13.0×` vs `xl_paint_text_aa`), `#344` `XMD1` tile delta, `#353` Bayer 4×4 dither, `#354` bilinear/Lanczos-2; direct CSP meta in `xeno_offline_reader.py`. |
| **Rust `xeno-shell.exe`** | `v10.0.0` (`891 904 B`, `84` tests): no MRU `Ctrl+Tab`, no Zen mode, no `--app` kiosk, no Mica/Acrylic, no EcoQoS, no Always-on-Top/opacity, no AMOLED theme, no RTL mirror, no `ui_density`, no taskbar badge formatter. | **`v11.0.0` (`901 120 B`, `106` tests, `0` crates)**: shipped `#132`, `#133`, `#138`, `#161`/`#377`, `#163` (opt-in `dwmapi.dll`), `#170`, `#179`, `#351` (`kernel32.dll` EcoQoS), `#370`, `#380`; fixed DPI switch `+1` GDI delta. |
| **Protocols, MCP & CLI** | Stdio MCP only (21 tools after `7f6f5d6`), no remote/offline CLI, no Gemini/Gopher/IPFS/ActivityPub/OPDS/OPML/WebMCP/Element Picker/signed recipes/HAR/Zensical. | `xeno_protocols_v11.py` (**35 exports**), `McpHttpSseServer` loopback HTTP/SSE (`#388`), `tools/xeno_cli.py` (`#190`), `xeno_sanitize_context` (`prompt_guard.py`, upstream `7f6f5d6`). |
| **Local-First Crypto** | DPAPI Vault v3 & `XSYNC2` only; no Merkle log, Shamir secret sharing, disposable aliases, hash ring, CRDT, crypto-shredding, duress vault, SSH key store, TTL vault, Diceware, or explicit zeroization helper. | `xeno_crypto_v11.py` (**13 exports**): `#306`, `#307`, `#309`, `#310`, `#311`, `#312`, `#313`, `#317`, `#318`, `#319`, `#320`. |
| **Science & Engineering** | JSON/MD viewer & CSV table extraction only; no offline scientific viewers/calculators. | `xeno_science_v11.py` (**32 exports**, **17 tools**): `#322`–`#337`, `#339` (strict CSP, XXE-safe XML, SQLite `mode=ro`, zero-extraction archive inspection). |
| **Workspaces, UX & A11y** | Basic tab groups & dark theme; no auto-archive, split grid, scheduled spaces, CSS boosts, fuzzy actions, timeline, topic grouping, BM25 RAG, TL;DR, RSVP, Anki TSV, AMOLED/theme tokens, Vim hints, bookmark importers, or accessibility filters. | `xeno_workspace_ux_v11.py` (**43 exports**): 39 workspace/AI/reading/theme/ergonomics/accessibility capabilities + literal CSP meta directly inside `xeno_power_features.py` NTP & JSON/MD builders. |
| **Top-400 Audit Score** | `208 / 400` (`199/200` Must + `9/200` Nice). | **`309 / 400`** (`199/200` Must + `110/200` Nice; `+101` Nice-to-Have delivered in Wave 1). |

---

## 5. Honest Table of Remaining Backlog Items (`91 / 400`)

Every unshipped item from `MASTER_AUDIT_TOP200_v8.md` (`1` Must + `50` Nice) and `MASTER_AUDIT_TOP200_INEDITS_v8.1.md` (`40` Nice) is categorized honestly below.

| Category | Count | Item IDs & Honest Reason Remaining in Backlog |
|---|---:|---|
| **External / Legal** | `1` | **`#70`** *(Must-Have, issue `#7`)*: Windows Authenticode code signing (`signtool` step exists in `release-binaries.yml`, blocked awaiting external paid certificate secrets). |
| **Hardware, GPU & OS-Specific** | `19` | **`#104`** Direct2D/DirectWrite GPU backend · **`#105`** WebGPU/Vulkan compositor · **`#118`** AVX2/NEON SIMD kernels · **`#162`** OS sunset/accent dynamic theme sync · **`#180`** Multi-monitor topology layouts · **`#195`** WebAuthn/Passkeys & Windows Hello bridge · **`#303`** TPM 2.0 CNG key sealing · **`#304`** Windows Hello biometric unlock · **`#305`** YubiKey/FIDO2 HMAC-Secret · **`#349`** Huge pages for `xvm_arena` · **`#350`** NVMe DirectStorage / unbuffered I/O · **`#352`** VRR 60–240 Hz frame pacing · **`#355`** HDR / ICC color management · **`#356`** Per-tab CPU wakeup Watt telemetry · **`#361`** Windows Ink / stylus annotations · **`#371`** XInput gamepad mode · **`#372`** Multi-finger touch/pinch gestures · **`#374`** Detached large subtitle window · **`#360`** `DELAYLOAD` non-critical DLLs. |
| **Heavy ML, WASM & External Engines** | `16` | **`#101`** QuickJS ES2023 runtime (P5) · **`#110`** Native C99 PNG/JPEG/WebP decoder · **`#119`** Sandboxed Wasm runtime · **`#142`** Contextual page/PDF Q&A with local LLM · **`#144`** Offline neural translation model · **`#145`** Piper neural TTS · **`#146`** Whisper.cpp local transcription · **`#150`** Multi-tab bias/synthesis LLM · **`#156`** Tab video/GIF recorder · **`#192`** Wasm/subprocess plugin sandbox · **`#340`** Kiwix/ZIM archive reader · **`#364`** Offline voice commands · **`#373`** Local dictation · **`#378`** Local `.xaud` voice memos · **`#385`** Matrix/IRC bridge panel · **`#391`** Programmable local SOCKS5/HTTP dev proxy. |
| **Cryptography & Network Verification** | `8` | **`#193`** LAN P2P E2E `XSYNC2` sync · **`#197`** Phone tab sharing E2E relay · **`#301`** Post-quantum hybrid ML-KEM+X25519 `XSYNC3` · **`#302`** ML-DSA update manifest signatures · **`#308`** PGP/age key generator · **`#314`** Ed25519 XVM snapshot signing · **`#315`** DANE/TLSA lookup · **`#316`** SCT Certificate Transparency audit. |
| **XL-Engine, Media & Performance Polish** | `21` | **`#103`** Bidi/Unicode shaping C99 · **`#113`** Canvas text selection/copy · **`#114`** CSS vsync animations · **`#115`** XL DOM inspector · **`#116`** XL PDF pagination · **`#117`** Multi-column e-book layout · **`#120`** SSIM/delta-E diff vs WebView2 (50 sites) · **`#152`** Offline Media Theater library · **`#153`** SponsorBlock · **`#154`** Persistent mini audio sidebar · **`#157`** ReplayGain/EBU R128 loudness · **`#321`** Pure C99 LaTeX/MathML typesetter · **`#341`** Lock-free multi-thread `xl_layout` arena · **`#342`** VBlank double-buffered DIB flip · **`#345`** C99 polyphase audio resampler · **`#346`** C99 FFT spectrogram · **`#347`** PGO on `xeno-shell.exe` · **`#348`** BOLT/ThinLTO on 7 DLLs · **`#357`** Echo cancellation/HPF · **`#358`** Work-stealing C99 `XMG2` pool · **`#359`** Valgrind Callgrind/cachegrind CI budget. |
| **Spatial UI, DevTools & Ecosystem Polish** | `26` | **`#121`** Spatial Tab Boards · **`#123`** Peek overlay · **`#128`** Collaborative Easels · **`#140`** Little Arc bubble · **`#148`** Advanced ArXiv citation graph · **`#164`** Mouse gestures · **`#165`** Rocker gestures · **`#167`** Local ambient soundscapes · **`#168`** UI sound packs · **`#169`** Drag-drop toolbar customization · **`#171`** Modular NTP widgets · **`#172`** Procedural/XMG2 NTP wallpapers · **`#173`** Spring micro-animations · **`#174`** Reading ruler cursor · **`#177`** Editable context menus · **`#178`** 4 px auto-hide vertical tab bar · **`#186`** Filtered JS console sidebar · **`#189`** Tab latency/offline emulator · **`#191`** Signed local module marketplace · **`#196`** Native Messaging bridge · **`#200`** `mod_*.py` author SDK/fuzz template · **`#338`** LaTeX extraction helper · **`#363`** High-contrast screen loupe · **`#365`** Braille structured export · **`#375`** Tab mind-map view · **`#394`** Interactive WebSocket/SSE dev client. |

> **Reconciliation check**: `1 + 19 + 16 + 8 + 21 + 26 = 91` (`#70` + `50` v8 Nice + `40` v8.1 Nice). Zero item hidden or double-counted!

---

## 6. Key Honest Scope Boundaries in `v11.0.0`

- **Single-purpose pure-stdlib v11 modules**: several `v11.0` Nice-to-Have capabilities ship clean, secure, headless-safe engines or subsets rather than heavy external runtimes:
  - `#106`/`#109`/`#112`: basic C99 subsets (`xl_css_parse_grid_cols`, `xl_paint_svg_path`, `xl_css_parse_transform`), not full Chromium parity.
  - `#141` (`summarize_text_extractive`): TF+position extractive TL;DR (no Ollama/llama.cpp). `#143` (`LocalRagIndex`): Okapi BM25 (no dense vector embeddings).
  - `#155` (`export_anki_tsv`): TSV only (no `.apkg`). `#158` (`build_single_file_archive`): strict-CSP single-file HTML (no MHTML).
  - `#163`: opt-in Windows 11 Mica/Acrylic via dynamic `dwmapi.dll` (`DWMWA_SYSTEMBACKDROP_TYPE=38`, graceful Win10 fallback).
  - `#194` (`import_external_browser_bookmarks`): bookmarks JSON/Netscape HTML only (not history/cookies/open tabs).
  - `#320` (`zeroize_bytearray` + `check_memory_hardening`): `ctypes.memset` zeroization + read-only OS diagnostics (no active `VirtualLock`/`SecureZeroMemory` pinning).
  - `#324` (`inspect_sqlite_readonly`): SQLite `mode=ro` only (no Parquet/DuckDB).
  - `#328` (`parse_mol_v2000`, `validate_basic_smiles`): MOL V2000 + basic SMILES syntax validation (no SDF/V3000).
  - `#332` (`parse_gpx`, `render_geojson_to_svg`): GPX/GeoJSON only (no TopoJSON).
  - `#333` (`parse_diagram_graph`, `render_diagram_svg`): Mermaid flowchart + Graphviz DOT subset (no PlantUML).
  - `#381`/`#382` (`fetch_gemini`, `fetch_gopher`): TLS TOFU pinning + Gemtext / anti-CRLF plain-text Gophermap HTML renderers (strict CSP).
  - `#396` (`build_read_it_later_request`): request builders for Wallabag/Linkding/Shaarli (no background sync daemon).
- **WebGL / Three.js / Auth**: interactive apps continue to route automatically to Edge WebView2 GPU (`xeno-browser` / `xeno-shell.exe`). XENO never bypasses CAPTCHAs or anti-bot checks.
