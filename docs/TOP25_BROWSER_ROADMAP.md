# XENO-Browser — Top 25 Must-Haves Roadmap (`v4.2` → `v5.0`, historical Tiers 1–4; Tier 5 refreshed `2026-12-23`)

> Prioritized engineering checklist for flawless OS integration, dark-mode polish, daily-driver UX, and XL+XVM native performance.

## Tier 1 — OS Integration & True Dark Polish *(Shipped in v4.2.0)*
1. ✅ **Windows DWM Immersive Dark Titlebar** (`DwmSetWindowAttribute` `DWMWA_USE_IMMERSIVE_DARK_MODE=20` + `DWMWA_CAPTION_COLOR=35` set to `#06070a` Obsidian) — zero white OS chrome.
2. ✅ **Zero-White-Flash Dark Mode Everywhere** (`html, body, iframe { color-scheme: dark; background: #06070a; }` + `--force-dark-mode` on Native Live windows).
3. ✅ **Desktop / Start Menu Shortcut Installer (`--install-shortcut`)** — creates a native Windows `.lnk` with `assets/xeno_browser.ico`.
4. ✅ **Bespoke Obsidian & Warm Brass Scrollbars + Smooth Transitions** across all panes and overlays.
5. ✅ **Multi-Profile Isolation (`--profile default / work / perso`)** with isolated WebView2 cookies, `xvm_vault.mmap`, and `prefs.json`.

## Tier 2 — Power-User Daily Navigation *(Shipped in v4.2.0)*
6. ✅ **In-Page Find Bar (`Ctrl+F`)** with live match count, Enter/Shift+Enter navigation, and Escape dismiss.
7. ✅ **Reopen Closed Tab (`Ctrl+Shift+T`)** + **`Ctrl+W` Close Tab** + **`Ctrl+Tab` Cycle Tabs**.
8. ✅ **Reader Typography Zoom (`A-` / `A+` / `Ctrl+0`)** persisted cleanly across sessions.
9. ✅ **1-Click Copy Clean Markdown (`📋 MD`)** from any Reader article (GitHub, Wikipedia, ArXiv, blogs).
10. ✅ **Bookmark Quick-Remove (`×` on hover)** + **1-Click Chrome/Edge Import (`📥 Import`)** + **JSON Export (`📤 Export`)**.
11. ✅ **Auto-Hybrid Live GPU Routing (`Always-Live`)** for Google Search + Gemini AI Overview, Gmail, Three.js WebGL, Figma, and OAuth.
12. ✅ **Smart HTTP `403`/`503` Cloudflare Hand-off** to Native WebView2 window (zero anti-bot bypass, seamless human verification).

## Tier 3 — Modularity, Media & Reading *(Shipped in v3.2–v4.1)*
13. ✅ **Modular Extension Engine (`🧩 Modules`)** with hot-toggleable `modules/mod_*.py` plugins (`url-cleaner`, `reading-time`, `research-companion`).
14. ✅ **Offline Reader-to-Audio Podcast Mode (`🔊 Listen`)** with Play/Pause/Stop & `0.8×–2.0×` speed control.
15. ✅ **Zero-Bloat Media Theater** (YouTube `youtube-nocookie.com`, Vimeo, HTML5 video/audio `0.5×–2.5×`, Image Lightbox).
16. ✅ **5-Second Tenor Choir Jingle (`♫ Jingle`)** decoded on-the-fly in C99 from `assets/xeno_jingle.xaud` (`XENO-MEDIA v2`).

## Tier 4 — Native C99 / XL / `mmap` Core *(Shipped in v2.0–v4.0)*
17. ✅ **XL C99 AABB Viewport Culling** (`56.2 µs` / `450.1×` vs Python, zero-copy cached `ctypes` buffers).
18. ✅ **XL C99 HTML & Ad-Shield Scanner** (`66.9%` raw bytes stripped in `6.27 ms`, `1.67×–2.53×` parse).
19. ✅ **XENO-MEDIA v2 (`XMG2` RLE+`tANS-11` & `XAUD`)** (`11.40×` lossless UI at `100.7 MB/s`, `CRC32` bit-exact).
20. ✅ **XVM `mmap` Persistent Disk Vault + `XPv4` 64-D Semantic `Ctrl+K` Search** (`64 µs` SHA-256 restore, `30 MB` RSS = `69.3×` lighter than Chrome).
21. ✅ **Thread-Safe Per-Origin HTTP/1.1 Keep-Alive + Gzip Pool** (`5.56×` faster Cold Fetch on GitHub).

## Tier 5 — Next Horizon *(refreshed 2026-12-23, see `docs/STATUS_2026-12-22.md`)*
22. ◐ **Native C99 / Rust Host Shell** — PARTIAL: native Win32/WebView2 host shipped in v6.0 (`xeno_native_host.py`, unified multi-tab), but the distributed binary is still a PyInstaller wrapper (`v6.7.0` CI Windows exe was `14.4 MB`; local Pillow+`pypdf`-bundled `xeno-browser.spec` build on `2026-12-23` is `~33 MB`, not `< 3 MB`).
23. ◐ **Windows Authenticode Code Signing** — Conditional `signtool` step added in `.github/workflows/release-binaries.yml:195-208` (step-scoped `WINDOWS_CERT_PFX_BASE64` / `WINDOWS_CERT_PASSWORD`), still awaiting a paid certificate secret.
24. ✅ **True Embedded Multi-Tab WebView2 Child Surfaces** — shipped in v6.0 (unified native multi-tab host, shared cookies, 26/26 PASS).
25. ✅ **Split-View Dual Pane** — shipped in v6.2 (native Split-View + floating Always-on-Top PiP, 29/29 PASS).
