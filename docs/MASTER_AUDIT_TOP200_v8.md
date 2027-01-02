# XENO-Browser v8.0 — Audit Master & Roadmap Top 200 (`#1`–`#200`)

> **Base auditée** : commit `781e601` (`v7.2.0`), mise à jour release **`v8.0.0`** (`6ea853c`, `bdab918`, `f1490a4`, `160d0f4`, `5b6ddd5`), delta **`v8.2.0`** (`696f2ad`, `2653c6d`, `2c4a0a2`), delta **`v9.0.0`** (`05b98e7`, `1ee3c56`, `a317cea`, `6a0fc63`, `349225a`), delta **`v10.0.0`** (`83c46e1`, `694bb24`, `e2416cc`, `7b08e7b`, `bf9e137`, `f469402`, `15137ee`), puis delta **`v11.0.0`** (`25178a4`, `f12fb6b`, `bb76a7f`, `a293f24`, `9034bb3` + amont `7f6f5d6`/`735525e`), le `2027-01-02`.
> **Périmètre vérifié** : `xeno_native_host.py`, `xeno_host_dialogs.py`, `xeno_offline_reader.py`, `xeno_privacy_v9.py`, `xeno_ux_v10.py`, `xeno_telemetry_v10.py`, `xeno_updater.py`, `xeno_browser.py`, `mcp_server.py`, modules `xeno_*.py`, `kernels/`, `native_host_rs/`, `tools/`, `benchmarks/`, `tests/`, `docs/`, `.github/workflows/`.
> **Hors périmètre** : `test-macos` (best-effort / `workflow_dispatch` & `schedule` uniquement) ; `build-macos` dans `release-binaries.yml` est désormais découplé et non bloquant (`continue-on-error: true`, `timeout-minutes: 15`).
> **Convention de statut** : `✅ Livré v8.0` = `v8.0.0` ; `✅ Livré v8.2` = `v8.2.0` ; `✅ Livré v9.0` = `v9.0.0` ; `✅ Livré v10.0` = `v10.0.0` ; `✅ Livré v11.0` = `v11.0.0` ; `☐ Backlog` = non livré dans ce cycle.

> **Résumé cumulé `v11.0.0` (réellement livré — recalculé par script)**
>
> - **Top 100 Must-Have (`#1`–`#100`)** : **`99 / 100`** livrés (**`57`** `✅ Livré v8.0` + **`16`** `✅ Livré v8.2` + **`9`** `✅ Livré v9.0` + **`17`** `✅ Livré v10.0`) · **`1 / 100`** `☐ Backlog` (`#70` Authenticode externe, issue `#7`) — 0 doublon, 0 trou
>   - **Pilier A (`#1`–`#20` UX Core)** : `20/20` livrés (`17` v8.0 + `#12`, `#17`, `#18` v8.2) · `0` backlog
>   - **Pilier B (`#21`–`#40` Rust `xeno-shell.exe`)** : `20/20` livrés (`18` v8.0 + `#40` v8.2 + `#39` v9.0 — `871 KB` / `891 904 B` en v10.0, 0 crate externe, `84/84 cargo test`, `--doctor`/`--smoke-gui`/`--jumplist` OK) · `0` backlog
>   - **Pilier C (`#41`–`#60` XL-Engine C99)** : `20/20` livrés (`13` v8.0 + `#52`–`#56` v8.2 + `#57`, `#60` v9.0 — 7 DLLs, 24 kernels `sink=4245305704`, P4 `xeno_offline_reader.py`) · `0` backlog
>   - **Pilier D (`#61`–`#80` Sécurité / Privacy / Vault / Tor)** : `19/20` livrés (`8` v8.0 + `#74`, `#75`, `#77`, `#78`, `#80` v8.2 + `#69`, `#71` v9.0 + `#72`, `#73`, `#76`, `#79` v10.0) · `1` backlog (`#70`)
>   - **Pilier E (`#81`–`#92` Architecture / Perf)** : `12/12` livrés (`#85` v8.2 + `#81` partiel, `#92` v9.0 + `#82`–`#84`, `#86`–`#91` v10.0) · `0` backlog
>   - **Pilier F (`#93`–`#100` Distribution / MCP / Docs)** : `8/8` livrés (`#100` v8.0 + `#94` v8.2 + `#93`, `#95` v9.0 + `#96`–`#99` v10.0) · `0` backlog
> - **Top 100 Nice-to-Have (`#101`–`#200`)** : **`50 / 100`** livrés (**`1`** `✅ Livré v8.0` + **`6`** `✅ Livré v8.2` + **`2`** `✅ Livré v9.0` + **`41`** `✅ Livré v11.0`) · **`50 / 100`** `☐ Backlog`.
> - **Précisions honnêtes** :
>   - `*` `#19` (RSS/Atom `parse_feed_xml`) et `#20` (`format_json_or_markdown_html`) disposent de leurs moteurs testés dans `xeno_power_features.py` ; l'auto-détection MIME native dans WebView2 reste à câbler ultérieurement.
>   - `#39` livre `ICoreWebView2_15` (`FaviconChanged`/`get_FaviconUri`) et une pastille GDI 14×14/monogramme sans fuite dans `xeno-shell.exe` (`a317cea`) ; le cache bitmap disque distant reste hors périmètre.
>   - `#44` couvre `rgb()`/`rgba()` (complété en `v8.1` par `hsl()`/`hsla()` via `#243`). `#49` couvre `display: flex` `row`/`column`, `gap`, `justify-content` (complété en `v8.1` par `align-items`/`flex-grow`/`flex-wrap` via `#245`). `#65` expose `GLOBAL_PRIVACY_CONTROL_HEADER` / `build_privacy_headers`.
>   - `#70` (**Authenticode**, issue `#7`) reste honnêtement en `☐ Backlog` : certificat commercial externe requis (`WINDOWS_CERT_PFX_BASE64` / `WINDOWS_CERT_PASSWORD`).
>   - `#72` (**Tor Lifecycle Manager**) : livre `TorLifecycleManager` (vérification SHA-256 du binaire, génération `torrc`, nettoyage des PID orphelins, start/stop/status) ; **le binaire Tor est téléchargé/fourni à la demande par l'utilisateur ou l'environnement et n'est pas embarqué dans le dépôt**.
>   - `#73` (**Bridges `obfs4`/`Snowflake`**) : livre les presets `OBFS4_PRESET`/`SNOWFLAKE_PRESET` et le générateur `torrc` validé (`format_bridge_torrc_lines`) ; **les binaires de transport externes (`lyrebird`/`snowflake-client`) ne sont pas embarqués dans le dépôt**.
>   - `#76` (**CSP stricte interne**) : `STRICT_INTERNAL_CSP` + `inject_strict_csp` (`xeno_ux_v10.py`, `694bb24`) et balise `<meta http-equiv="Content-Security-Policy">` stricte généralisée sur tous les formateurs HTML de `xeno_host_dialogs.py` (`83c46e1`) ; les générateurs externes (`xeno_power_features.py`, `xeno_offline_reader.py`) restent échappés XSS et sont enveloppés lors de l'intégration hôte Wave 2 (`host-integrator-v10`).
>   - `#77` livre le moteur incrémental LWW/tombstones et l'adaptateur dossier local chiffré `XSYNC2` (`xeno_sync_v3.py`), pas encore un client réseau WebDAV complet. `#85` livre le store SQLite WAL+FTS5 + DSL `site:`/`before:`/`after:` (`xeno_sqlite_store.py`) avec migration JSON idempotente.
>   - `#81` est une **décomposition partielle honnête** (`xeno_host_dialogs.py`, enrichi en `v10.0` de 6 formateurs CSP stricts) ; la sortie complète de `ui_tabs`/`wv2_controller`/`host_sync` hors de `xeno_native_host.py` reste incrémentale.
>   - `#95` livre le builder pure-stdlib `.deb` + `AppDir` (`tools/build_linux_pkg.py`) ; le smoke-check `AppImage` dans `release-binaries.yml` reste à brancher.
>   - `#102` livre l'anti-aliasing texte `xl_paint_text_aa` (supersampling 2×2 bilinéaire + préservation des stems sur police bitmap 8×8, pas un moteur TrueType/OpenType complet). `#107` couvre les pseudo-classes structurelles via `xl_css_match_pseudo`. `#188` couvre `jwt_decode`, `base64_encode`/`decode`, `xml_pretty` (anti-XXE) et `json_pretty` (pas YAML).
>   - Précisions honnêtes `v11.0` : `#141` extractif pur stdlib (pas Ollama/llama.cpp), `#143` Okapi BM25 (pas embeddings), `#155` TSV (pas `.apkg`), `#158` HTML mono-fichier (pas MHTML), `#163` Win11 Mica opt-in `dwmapi.dll` (fallback Win10), `#194` favoris JSON/HTML uniquement (pas historique/cookies/onglets). QuickJS (`#101`), Wasm (`#119`), GPU/hardware et `#70` Authenticode externe restent honnêtement en `☐ Backlog`.

---

## 1. Audit Exécutif d'Architecture (`v7.2.0`)

### 1.1 Inventaire mesuré du dépôt

- **Suite de tests (vérifiée au `2027-01-02`)** :
  - **Python (`pytest`)** : baseline `v7.2.0` **`182 passed`** (23 fichiers), portée à **28 fichiers** `tests/test_*.py` en Wave 1 `v8.0` (`49 passed` XL-Engine `f1490a4`, `66 passed` privacy-power `6ea853c`).
  - **Rust (`cargo test`)** : **`24 passed`** dans `native_host_rs/` (`bdab918`, contre `11 passed` en `v7.2.0`).
- **CI/CD (`.github/workflows/`)** :
  - `ci.yml` : **Windows**, **Linux**, **Rust + WebView2 shell (`test-rust-shell`)** et **FTLC différentiel (`bench-ftlc-linux`)** **verts** (job `test-macos` volontairement limité à nightly/dispatch).
  - `release-binaries.yml` : `preflight`, `build-binary` (PyInstaller via `xeno-browser.spec`), `publish-release` (avec étape `signtool` conditionnelle en attente de certificat).
  - `shift-left.yml` : porte qualité PR/push.
- **7 kernels C99 natifs (`kernels/`, compilés `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes`)** :
  - Packagés dans `xeno-browser.spec` : `xl_browser.dll`, `xl_html_shield.dll`, `xeno_media.dll`, `xl_dom.dll`, `xl_paint.dll`, `xl_css.dll`, `xl_layout.dll`.
  - Contrat unifié : `kernels/xeno_kernels.h` (216 lignes, 4 771 B).
- **Shell natif Rust `xeno-shell.exe` (`native_host_rs/`)** :
  - **`604 KB` (`618 496 B`, `< 850 KB`)** en build release (`bdab918`, `opt-level = "z"`, `lto = true`, `codegen-units = 1`, `strip = true`, `panic = "abort"`), **0 crate externe** (`[dependencies]` vide dans `Cargo.toml`), `clippy -D warnings` 0 warning, `24/24 cargo test`.
  - Pont COM Edge WebView2 en C99 pur (`native_host_rs/c_src/wv2_bridge.c`, **1 246 lignes**).
- **Hôte desktop PyInstaller** :
  - Spec canonique `xeno-browser.spec` embarquant les **7 DLL C99**, Pillow, `pypdf`, les assets et `modules/*.py` (`mod_arxiv_companion.py`, `mod_reading_time.py`, `mod_url_cleaner.py`).

### 1.2 Tailles de fichiers et nombres de lignes exacts (mesurés)

| Sous-système | Fichier | Lignes | Octets | Rôle réel dans `v7.2.0` |
|---|---|---:|---:|---|
| Hôte natif (Py/WinForms) | `xeno_native_host.py` | **7 334** | 309 344 | Monolithe UI, tabs, WebView2, dialogues, shortcuts, sync *(Wave 2 en cours)* |
| Lane serveur / Reader | `xeno_browser.py` | **3 389** | 155 490 | Serveur HTTP local, Media Theater, Podcast, API MCP |
| Shell Rust (Win32) | `native_host_rs/src/win32_shell.rs` | **4 269** | — | Shell Win32 Obsidian v8 : InPrivate, Split-View, NTP, Tab Groups, modales |
| Power Features Python | `xeno_power_features.py` | **1 725** | — | Bangs, Reading List, Folders, Snapshots, Notes, NTP, QR SVG, RSS, JSON/MD |
| CSS C99 (P1) | `kernels/xl_css.c` | **1 509** | — | Parseur CSS, `:root`/`var()`, `rgb`/`rgba`, `em`/`rem`, shorthands, inline merge |
| Layout C99 (P2) | `kernels/xl_layout.c` | **1 466** | — | Block/inline, `<style>`, `style="..."`, `flex`, `border-box`, `xl_layout_paint_doc` |
| Pont COM WebView2 | `native_host_rs/c_src/wv2_bridge.c` | **1 246** | 39 471 | Interface COM pure C99 (InPrivate, ProcessFailed, Downloads, Print, Audio) |
| Codec média C99 | `kernels/xeno_media_codec.c` | **1 047** | 39 329 | `tANS-11` 5-lane (`XMG2`, `XAUD`, `XBIN`, `XMVP`, bipred) |
| Coffre mots de passe | `xeno_password_vault.py` | **868** | — | DPAPI + RFC 6238 TOTP 2FA, audit force/réutilisation, import/export CSV |
| Profils réseau / Tor | `xeno_network_profile.py` | **832** | — | `NetworkProfile`, `TorControlClient` live, `Onion-Location`, `strip_tracking_params`, `Sec-GPC` |
| Adblock v2 | `xeno_adblock.py` | **771** | — | EasyList (`||domain^`, `@@`, `$third-party`, `##`), allowlist par site, ring-buffer |
| DOM C99 (P0) | `kernels/xl_dom.c` | **730** | 28 125 | HTML→DOM, entités HTML4 (`html_entities.inc`), foster parenting |
| Store Rust | `native_host_rs/src/store.rs` | **637** | 22 035 | Persistance atomique (favoris, historique, session, zoom, settings, downloads, dark) |
| Tabs Rust | `native_host_rs/src/tabs.rs` | **635** | 21 558 | InPrivate, groupes, auto-sleep C99, anti-boucle crash 3/30 s |
| Anti-phishing GSUB | `xeno_gsub_shield.py` | **606** | 26 289 | Classifieur OpenType GSUB (opt-in) |
| Paint C99 (P3) | `kernels/xl_paint.c` | **466** | — | RGBA8 zero-div + `xl_paint_text`, `xl_paint_border`, `xl_paint_rounded_rect` |
| Icônes vectorielles | `xeno_icons.py` | **445** | 18 043 | Générateur d'icônes Pillow embarquées |
| FFI Rust ↔ C99 | `native_host_rs/src/kernels.rs` | **437** | 12 543 | Liaisons statiques (incl. `xl_xvm_pick_victim`) |
| Serveur MCP stdio | `mcp_server.py` | **428** | 19 524 | 7 outils JSON-RPC 2.0 (`xeno_health`, `navigate`, `search`…) |
| Arène XVM | `xvm_arena.py` | **418** | 17 140 | Fenêtre RAM 2 MiB + recherche sémantique `XPv4` |
| Préférences | `prefs_store.py` | **392** | 15 882 | Profils isolés, favoris, règles `Always-Live` |
| HTML/URL Shield C99 | `kernels/xl_html_shield.c` | **385** | 14 187 | Stripper mono-passe HTML + `xl_url_is_blocked` |
| Médias Python | `xeno_media.py` | **372** | 18 126 | Bridge `xeno_media.dll` |
| Daily-driver JSON | `xeno_daily_driver.py` | **357** | 14 605 | Settings, history (cap 5000), permissions, downloads (cap 500) |
| PDF Shield | `xeno_pdf_shield.py` | **355** | 12 531 | Lecture / assainissement PDF via `pypdf` |
| Auto-updater | `xeno_updater.py` | **309** | 12 179 | `CURRENT_VERSION = "v8.0.0"`, vérif SHA-256 fail-closed |
| Harness P6 XL | `benchmarks/xl_diff_harness.py` | **300** | 12 847 | 5 pages déterministes `ALL_PAGES_OK` (0.54–1.53 ms `main`) |
| Bench C99 | `benchmarks/bench_kernels_c99.c` | **289** | 11 264 | Harness déterministe GCC vs FTLC `0.4.28` (`sink=29737411`) |
| Single-instance IPC | `xeno_single_instance.py` | **263** | 10 584 | Named Pipe Win32 (`PIPE_REJECT_REMOTE_CLIENTS`) |
| Wrapper WebView2 Rust | `native_host_rs/src/webview2.rs` | **263** | 7 758 | FFI `xw2_*` (InPrivate, ProcessFailed, Downloads, Print, Audio, HTML) |
| Sync E2EE | `xeno_v5_utils.py` | **260** | 10 592 | Bundles `XSYNC2` (600k PBKDF2) / lecture `XSYNC1` |
| Vault mmap | `xvm_mmap_vault.py` | **255** | 10 141 | Coffre disque `mmap` + vérif SHA-256 |
| Session recorder | `session_recorder.py` | **252** | 8 663 | Journalisation de sessions |
| CLI XL-Engine | `tools/xeno_xl_cli.c` | **239** | 8 362 | CLI statique GCC/FTLC (`dom`, `css`, `shield`, `render --text`) |
| Helpers onglets | `xeno_tabs_state.py` | **221** | 7 971 | Réconciliation diff, width-lock, `TAB_GROUP_COLORS` |
| Entrypoint Rust | `native_host_rs/src/main.rs` | **219** | 8 545 | Boot + `--self-check` + `--smoke-gui` |
| Userscripts | `xeno_userscripts.py` | **206** | 7 587 | Store JSON `@match` + wrap IIFE (cap 128 KB) |
| Modules | `xeno_modules.py` | **200** | 8 352 | Plugins `mod_*.py` hot-toggleables |
| Police bitmap C99 | `kernels/xl_font.h` | **113** | — | 95 glyphes ASCII 8×8 (codes 32..126) |
| Runtime XL C99 | `kernels/xl_browser_runtime.c` | **80** | 2 576 | `xl_layout_and_cull`, `xl_xvm_pick_victim` |

### 1.3 Dette structurelle honnête (`v7.2.0`)

1. **Monolithe `xeno_native_host.py` (7 334 lignes / 309 KB)** : UI WinForms, 12 dialogues `open_*`, cycle de vie WebView2, gestionnaire d'onglets, raccourcis clavier, sync `XSYNC2` et téléchargements cohabitent dans un seul fichier difficile à tester unitairement hors Windows.
2. **Monolithe `xeno_browser.py` (3 389 lignes / 155 KB)** : serveur HTTP, routeur REST, lane Reader, Podcast et Media Theater fortement couplés ; plusieurs fonctionnalités (ex. `xl_html_shield`, `xvm_mmap_vault`, `mod_*.py`) restent cantonnées à cette lane et absentes de l'hôte natif.
3. **Grossissement de `native_host_rs/src/win32_shell.rs` (2 312 lignes / 87 KB)** : tout le rendu GDI, la boucle Win32 et les modales résident dans un seul module ; `xl_xvm_pick_victim` n'est même pas encore lié dans `kernels.rs`, et `webview2.rs` ne gère ni `InPrivate`, ni `ProcessFailed`, ni `DownloadStarting`, ni `ShowPrintUI`.
4. **Certificat Authenticode (`#7`) toujours ouvert** : l'étape `signtool` existe dans `release-binaries.yml`, mais sans secrets `WINDOWS_CERT_PFX_BASE64` / `WINDOWS_CERT_PASSWORD`, les binaires Windows restent non signés (avertissements SmartScreen).
5. **Absence de runtime Tor Expert Bundle live** : `xeno_network_profile.py` sait générer un `torrc` et parser les états, mais aucun binaire `tor.exe` ni transport enfichable (`lyrebird`/`snowflake-client`) n'est embarqué, et aucun client TCP `ControlPort` (`9051`) actif n'existe en `v7.2.0`.
6. **XL-Engine limité aux boîtes colorées & P5 QuickJS non embarqué** : `xl_paint.c` ne sait ni rasteriser de texte ni dessiner des bordures/coins arrondis ; `xl_css.c` ignore `var()`, `rgb()`/`rgba()`/`hsl()`, `em`/`rem` et les shorthands ; `xl_layout.c` ignore `<style>` embarqué, `style="..."` inline et `display: flex`. QuickJS (P5) et la comparaison automatisée P6 ne sont pas encore intégrés.
7. **Persistance JSON plate sans SQLite WAL** : `git grep sqlite3` retourne 0 occurrence dans tout le dépôt ; `history.json` (cap 5 000) et `downloads.json` (cap 500) sont réécrits intégralement à chaque mutation dans `xeno_daily_driver.py`.
8. **Dérive documentaire & métadonnées** : `README.md` affiche encore `v6.8+`, `6x C99` et `168/168 PASS` (au lieu de `v7.2.0`, `7 kernels C99` et `182 passed` + `11 passed`), `native_host_rs/Cargo.toml` mentionne `all 6 C99 kernels`, et le docstring de `xeno_native_host.py` indique `v6.7+`.
9. **Protection anti-phishing & adblock incomplets** : `xeno_adblock.py` ne supporte pas la syntaxe EasyList (`||domain^`, `$third-party`, `@@`, `##` cosmétique) ni la pause par site ; `xeno_password_vault.py` n'a ni TOTP 2FA, ni audit de force/réutilisation, ni import/export CSV.

---

## 2. Top 100 MUST HAVE (`#1`–`#100`)

### Pilier A — Core Browser UX & Chrome/Arc Parity (`#1`–`#20`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #1 | **Groupes d'onglets repliables (Collapsible Tab Groups)** : pastille d'en-tête cliquable (nom + compteur + couleur), repli/dépli, drag inter-groupes et persistance session. | Wave 2 `host-integrator` : toggle d'état replié dans les helpers & menu contextuel. | ✅ Livré v8.0 |
| #2 | **Dossiers & gestionnaire de favoris (Bookmark Folder Tree)** : arborescence hiérarchique, déplacement/recherche, migration depuis les favoris plats existants (`BookmarkFolderTree`). | `xeno_power_features.py` (`6ea853c`) + modale `Ctrl+Shift+O` (`host-integrator`). | ✅ Livré v8.0 |
| #3 | **Liste de lecture (Reading List)** : sauvegarde d'articles (`url`, `title`, `excerpt`, `tags`, `read`, `created_at`), filtrage lu/non-lu, intégration Reader (`ReadingListStore`). | `xeno_power_features.py` (`6ea853c`) + modale `Ctrl+Shift+R` (`host-integrator`). | ✅ Livré v8.0 |
| #4 | **Search Bangs personnalisés** : 13 bangs par défaut (`!gh`, `!w`, `!yt`, `!mdn`, `!so`, `!ddg`, `!g`, `!py`, `!rs`, `!npm`, `!cr`, `!arxiv`, `!maps`) + bangs utilisateur (`SearchBangsEngine`). | `xeno_power_features.py` (`6ea853c`) + câblage `_normalize_nav_url` (`host-integrator`). | ✅ Livré v8.0 |
| #5 | **Nouvel onglet Obsidian Speed Dial (`xeno://newtab`)** : page autonome sans ressource externe avec tuiles favoris, stats locales et onglets récents, `html.escape` strict (`build_speed_dial_ntp_html`). | `xeno_power_features.py` (`6ea853c`) + `NavigateToString` (`host-integrator`). | ✅ Livré v8.0 |
| #6 | **Outil de capture d'écran (Screenshot Tool)** : capture viewport visible ou pleine page via CDP/WebView2 `CapturePreview` + sauvegarde PNG/XMG2 et copie presse-papiers. | `Ctrl+Shift+S` via WebView2 `CapturePreviewAsync` + fallback sûr (`host-integrator`). | ✅ Livré v8.0 |
| #7 | **Popover Site Info (cadenas omnibox)** : panneau consolidé origine, TLS, cookies/permissions, compteur bloqué, zoom, état force-dark et trackers nettoyés (`build_site_info_summary`). | `xeno_power_features.py` (`6ea853c`) + popover cadenas (`host-integrator`). | ✅ Livré v8.0 |
| #8 | **Force Dark par site (Dark Reader natif)** : feuille CSS Obsidian préservant `img`/`video`/`canvas`/`svg` + toggle mémorisé par origine (`build_force_dark_css`, `build_force_dark_toggle_js`). | `xeno_power_features.py` (`6ea853c`) + `Ctrl+Shift+D` (`host-integrator`). | ✅ Livré v8.0 |
| #9 | **Gestionnaire de tâches des onglets (`Shift+Esc`)** : liste en direct des onglets, état actif/endormi, audio et mémoire estimée (`estimate_tab_memory_mb`) + dédup/sleep ciblé. | `xeno_power_features.py` (`6ea853c`) + modale `Shift+Esc` (`host-integrator`). | ✅ Livré v8.0 |
| #10 | **Détecteur d'onglets en double & groupement par domaine** : détection des URLs normalisées dupliquées, fermeture en 1 clic et tri/regroupement auto (`find_duplicate_tabs`, `group_tabs_by_domain`). | `xeno_power_features.py` (`6ea853c`) + dédup 1 clic dans `Shift+Esc` (`host-integrator`). | ✅ Livré v8.0 |
| #11 | **Hub de contrôle média global** : vue centralisée de tous les onglets lisant de l'audio/vidéo (`list_audio_tabs`) avec mute/focus instantané. | `xeno_power_features.py` (`6ea853c`) + Palette `Ctrl+K` (`host-integrator`). | ✅ Livré v8.0 |
| #12 | **Étagère / toast de téléchargements** : notification transitoire en bas de fenêtre avec barre de progression, ouverture rapide et bouton d'accès à `Ctrl+J`. | Barre/étagère non bloquante câblée dans `xeno_native_host.py` (`host-integrator-v82`, `Open File`, `Open Folder`, `×`). | ✅ Livré v8.2 |
| #13 | **Paste-and-Go / Paste-and-Search** : entrée menu contextuel omnibox (et raccourci) qui colle le presse-papiers et lance immédiatement la navigation ou recherche. | `Ctrl+Shift+V` dans l'omnibox (`host-integrator`). | ✅ Livré v8.0 |
| #14 | **Snapshots de session nommés** : sauvegarder, lister, restaurer et supprimer des collections d'onglets nommées par workspace (`SessionSnapshotStore`). | `xeno_power_features.py` (`6ea853c`) + Palette `Ctrl+K` (`host-integrator`). | ✅ Livré v8.0 |
| #15 | **Notes Scratchpad par onglet / domaine** : bloc-notes Markdown persistant indexé par origine normalisée + scratchpad global (`DomainNotesStore`). | `xeno_power_features.py` (`6ea853c`) + modale `Ctrl+Shift+E` (`host-integrator`). | ✅ Livré v8.0 |
| #16 | **Aide-mémoire raccourcis clavier (`Ctrl+/`)** : catalogue complet catégorisé (`SHORTCUTS_CATALOG`) affiché dans une modale sombre filtrable. | `xeno_power_features.py` (`6ea853c`) + modale `Ctrl+/` (`host-integrator`). | ✅ Livré v8.0 |
| #17 | **Workspaces personnalisés (CRUD & icônes)** : création/renommage/suppression, choix d'icône/couleur d'accent et profil réseau dédié depuis l'UI. | Helpers CRUD `add_custom_workspace` / `rename_custom_workspace` persistés dans `host_prefs["custom_workspaces"]` + `Ctrl+K`/Settings (`host-integrator-v82`). | ✅ Livré v8.2 |
| #18 | **Indicateur de zoom persistant dans l'omnibox** : badge cliquable (`110%`, `90%`) visible uniquement si ≠ `100%`, avec boutons `−`/`+`/`Reset`. | Badge cliquable `format_zoom_badge` visible uniquement si zoom ≠ `100%` (clic reset `100%`, `host-integrator-v82`). | ✅ Livré v8.2 |
| #19 | **Détecteur & lecteur RSS/Atom local** : détection `<link rel="alternate" type="application/rss+xml">`, parseur borné anti-XXE (`parse_feed_xml`) et vue lecture propre. | Moteur backend `parse_feed_xml` livré (`6ea853c`) ; auto-détection UI à venir. | ✅ Livré v8.0 |
| #20 | **Pretty-viewer JSON / Markdown intégré** : détection MIME `application/json` / `text/markdown`, rendu HTML sombre sûr (`format_json_or_markdown_html`, `html.escape`). | Moteur backend `format_json_or_markdown_html` livré (`6ea853c`) ; auto-détection MIME à venir. | ✅ Livré v8.0 |

### Pilier B — Rust `xeno-shell.exe` Daily-Driver Parity (`#21`–`#40`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #21 | **Onglets InPrivate (`Ctrl+Shift+N`)** : `xw2_create_tab_ex` via `ICoreWebView2Environment10::CreateCoreWebView2ControllerOptions` + `put_IsInPrivateModeEnabled(TRUE)`, badge `[P]`, exclus de l'historique et de la session. | Livré dans `bdab918` (`wv2_bridge.c`, `webview2.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #22 | **Récupération `ProcessFailed` anti-boucle** : callback COM `xw2_process_failed_cb` déclenchant auto-reload borné (max 3 reloads / 30 s) via `should_auto_reload_crash`. | Livré dans `bdab918` (`wv2_bridge.c`, `tabs.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #23 | **Capture `DownloadStarting` & modale `Ctrl+J`** : callback `xw2_download_cb` enregistrant URI et chemin cible dans `store.rs` + liste et purge dans `win32_shell.rs`. | Livré dans `bdab918` (`wv2_bridge.c`, `store.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #24 | **Split-View natif double panneau (`Ctrl+\`)** : second volet WebView2 côte à côte avec séparateur Obsidian/Brass 4 px et bascule propre. | Livré dans `bdab918` (`win32_shell.rs`). | ✅ Livré v8.0 |
| #25 | **Barre d'URL au survol (hover status bar)** : bandeau sombre compact en bas à gauche affichant l'URL survolée ou les notices transitoires. | Livré dans `bdab918` (`StatusBarTextChanged`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #26 | **Autocomplétion omnibox (historique + favoris)** : liste déroulante sous l'omnibox pilotée au clavier (`↑`/`↓`/`Entrée`/`Échap`) + bangs `!gh`/`!w`/`!yt`/`!mdn`/`!so`/`!ddg`. | Livré dans `bdab918` (`WS_POPUP`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #27 | **Impression native (`Ctrl+P`)** : `xw2_tab_print` via `ICoreWebView2_16::ShowPrintUI` avec fallback JS `window.print()`. | Livré dans `bdab918` (`wv2_bridge.c`, `webview2.rs`). | ✅ Livré v8.0 |
| #28 | **Toggle Force Dark par onglet/origine (`Ctrl+Shift+D`)** : injection/retrait `<style id="__xeno_dark">` et persistance `force_dark_origins` dans `store.rs`. | Livré dans `bdab918` (`store.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #29 | **NTP Speed Dial `xeno://newtab` dans Rust** : `xw2_tab_navigate_html` (`NavigateToString`) rendant les favoris du workspace et stats locales (HTML échappé). | Livré dans `bdab918` (`wv2_bridge.c`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #30 | **Auto-Sleep d'onglets via C99 `xl_xvm_pick_victim`** : liaison dans `src/kernels.rs` pour endormir automatiquement les onglets inactifs (hors actif/épinglé/audio). | Livré dans `bdab918` (`kernels.rs`, `tabs.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #31 | **Groupes d'onglets 5 couleurs dans `xeno-shell`** : `group_id` (`Brass`, `Cyan`, `Emerald`, `Rose`, `Violet`), menu contextuel et liseré supérieur coloré sur chaque onglet groupé. | Livré dans `bdab918` (`tabs.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #32 | **Modale Historique (`Ctrl+H`)** : champ de recherche `EDIT` + `LISTBOX` + boutons Ouvrir/Purger alimentés par `store.rs`. | Livré dans `bdab918` (`store.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #33 | **Modale Paramètres (`Ctrl+,`)** : configuration `search_engine`, `homepage` et `auto_sleep_minutes` persistée atomiquement. | Livré dans `bdab918` (`store.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #34 | **Modale Aide raccourcis (`Ctrl+/`)** : aide-mémoire Obsidian des raccourcis `xeno-shell`. | Livré dans `bdab918` (`win32_shell.rs`). | ✅ Livré v8.0 |
| #35 | **Injection userscripts (`<profile>/userscripts/*.user.js`)** : chargement borné (128 KB) et injection IIFE `try/catch` sur navigation terminée. | Livré dans `bdab918` (`win32_shell.rs`). | ✅ Livré v8.0 |
| #36 | **État visuel Back/Forward (`xw2_tab_nav_state`)** : synchronisation des boutons `←`/`→` avec `can_go_back` et `can_go_forward` réels. | Livré dans `bdab918` (`wv2_bridge.c`, `webview2.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #37 | **Persistance du zoom par site (`Ctrl+±/0`)** : lecture/écriture effective de la map zoom par origine dans `store.rs` lors des navigations. | Livré dans `bdab918` (`store.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #38 | **Indicateur audio `[♪]` & mute contextuel** : `xw2_tab_is_playing_audio` via `ICoreWebView2_8::get_IsDocumentPlayingAudio` + badge `[♪]` et menu Couper le son. | Livré dans `bdab918` (`wv2_bridge.c`, `webview2.rs`, `win32_shell.rs`). | ✅ Livré v8.0 |
| #39 | **Favicons natifs dans la barre d'onglets Rust** : récupération via `ICoreWebView2_15::get_FaviconUri` + cache LRU disque/mémoire GDI sécurisé (cap taille/pixels). | Livré dans `a317cea` (`wv2_bridge.c`, `tabs.rs`, `win32_shell.rs` : `QueryInterface` `ICoreWebView2_15` fallback gracieux, `add_FaviconChanged`/`get_FaviconUri`, pastille GDI 14×14/monogramme sans fuite ; cache bitmap disque distant ultérieur). | ✅ Livré v9.0 |
| #40 | **Handler `PermissionRequested` persistant en Rust** : interception caméra/micro/géoloc/notifications/clipboard avec prompt natif et persistance allow/block par origine dans `store.rs`. | Livré dans `2653c6d` (`wv2_bridge.c`, `store.rs` `permissions.tsv` atomique `.bak`, `win32_shell.rs`). | ✅ Livré v8.2 |

### Pilier C — XL-Engine C99 Rendering Core P0–P6 (`#41`–`#60`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #41 | **Rasteriseur texte bitmap C99 (`xl_font.h` + `xl_paint_text`)** : police 8×8 ASCII 32..126 (`xl_font8x8[95][8]`), scale `[1,8]`, clipping framebuffer et alpha-blend via `xp_div255`. | Livré dans `f1490a4` (`3451.7 kglyph/s` GCC, `2015.4 kglyph/s` FTLC). | ✅ Livré v8.0 |
| #42 | **Bordures & rectangles arrondis C99** : `xl_paint_border` et `xl_paint_rounded_rect` (distance au carré sans `sqrt`) dans `xl_paint.c` / `xeno_kernels.h`. | Livré dans `f1490a4` (`3199.6 Mpx/s` GCC, `1326.3 Mpx/s` FTLC). | ✅ Livré v8.0 |
| #43 | **CSS custom properties (`var(--name, fallback)`)** : collecte `--var: value;` (`:root` / règles), résolution bornée anti-cycle et `xl_css_extract_vars`. | Livré dans `f1490a4` (`kernels/xl_css.c`). | ✅ Livré v8.0 |
| #44 | **Couleurs CSS `rgb()`, `rgba()` (`hsl()` à venir)** : parseur numérique borné sans alloc `xl_css_parse_color` dans `xl_css.c`. | `rgb()`/`rgba()`/`%` livrés dans `f1490a4` (`hsl()`/`hsla()` encore hors périmètre). | ✅ Livré v8.0 |
| #45 | **Unités relatives CSS `em` et `rem`** : résolution par rapport à `16px` pour tailles, marges, paddings et gaps. | Livré dans `f1490a4` (`kernels/xl_css.c`). | ✅ Livré v8.0 |
| #46 | **Expansion des shorthands CSS (`margin` / `padding`)** : dépliage 1-à-4 valeurs (`top/right/bottom/left`) dans le pipeline CSS/layout C99. | Livré dans `f1490a4` (`kernels/xl_css.c`). | ✅ Livré v8.0 |
| #47 | **Fusion d'attributs inline `style="..."` (`xl_css_merge_inline`)** : extraction des styles inline sur balises ouvrantes et surcharge des règles CSS matchées. | Livré dans `f1490a4` (`xl_css.c`, `xl_layout.c`). | ✅ Livré v8.0 |
| #48 | **Extraction automatique `<style>...</style>` embarquée** : scan borné du HTML dans `xl_layout.c` fusionné avec la feuille CSS externe passée en paramètre. | Livré dans `f1490a4` (`kernels/xl_layout.c`). | ✅ Livré v8.0 |
| #49 | **Layout `display: flex` (`row`/`column`, `gap`, `justify-content`)** : placement linéaire mono-ligne en C99 pur (`align-items` cross-axis à venir). | `row`/`column`/`gap`/`justify-content` livrés dans `f1490a4` (`1236.5 fps` GCC). | ✅ Livré v8.0 |
| #50 | **`box-sizing: border-box`** : inclusion des bordures et paddings dans la largeur/hauteur déclarée lors du calcul de boîtes. | Livré dans `f1490a4` (`kernels/xl_layout.c`). | ✅ Livré v8.0 |
| #51 | **Contraintes `min-width` / `max-width`** : clamping déterministe et NaN-safe des largeurs de boîtes dans `xl_layout.c`. | Livré dans `f1490a4` (`kernels/xl_layout.c`). | ✅ Livré v8.0 |
| #52 | **Clipping `overflow: hidden` hiérarchique** : pile bornée de rectangles de découpe (`clip_rect`) transmise à `xl_paint_*` pour masquer les débordements enfants. | Livré dans `2c4a0a2` (`kernels/xl_layout.c`, pile bornée clip stack). | ✅ Livré v8.2 |
| #53 | **`position: relative` et `position: absolute`** : décalages `top/left/right/bottom` par rapport au bloc englobant positionné le plus proche (hors flux). | Livré dans `2c4a0a2` (`kernels/xl_layout.c`). | ✅ Livré v8.2 |
| #54 | **Empilement `z-index` (stacking contexts)** : tri stable des boîtes peintes par couche `z-index` (sans `malloc` non borné). | Livré dans `2c4a0a2` (`kernels/xl_layout.c`, `xl_layout_table_pos_z`). | ✅ Livré v8.2 |
| #55 | **Grille de cellules de tableau (`<table>`/`<tr>`/`<td>`/`<th>`)** : calcul de colonnes homogènes, alignement vertical et bordures de cellules. | Livré dans `2c4a0a2` (`kernels/xl_layout.c`). | ✅ Livré v8.2 |
| #56 | **Boîtes placeholder `<img>` avec dimensions & texte `alt`** : réservation de taille (`width`/`height`), cadre Obsidian discret et rendu texte `alt` via `xl_paint_text`. | Livré dans `2c4a0a2` (`kernels/xl_layout.c`). | ✅ Livré v8.2 |
| #57 | **Rendu de page offline P4 depuis `xvm_mmap_vault.py`** : flux complet `XVM mmap` → `xl_html_shield` → `xl_layout_paint_doc` → `XMG2` affiché dans la lane Reader sans réseau. | Livré dans `6a0fc63` (`xeno_offline_reader.py` : `OfflineReader`, `render_offline_page`, `list_cached_urls`, `encode_rgba_png`, `XMT1` optionnel, `winmode=0x00001100`, CLI fallback, `html.escape`) ; câblage `Ctrl+Alt+R` Wave 2 `host-integrator-v9`. | ✅ Livré v9.0 |
| #58 | **Harnais de régression visuelle P6 (`benchmarks/xl_diff_harness.py`)** : corpus 5 pages rendu via `xl_layout.dll`, snapshots PNG/XMG2, SHA-256, couverture pixels non-bg, latence et déterminisme 2 runs (`ALL_PAGES_OK`). | Livré dans `f1490a4` (`5/5 ALL_PAGES_OK`, `0.54–1.53 ms` sur `main`). | ✅ Livré v8.0 |
| #59 | **Couverture différentielle FTLC (`xeno_xl_cli.c` + `bench_kernels_c99.c`)** : benchmarks `xl_paint_text`, `xl_paint_rounded_rect`, `xl_layout_flex_text` et option `--text` à parité bit-exacte `sink=` GCC `-O3` vs FTLC `0.4.28 -O3`. | Livré dans `f1490a4` (`ALL_KERNELS_OK|sink=29737411`, `CLI_XMG_MATCH=True`). | ✅ Livré v8.0 |
| #60 | **Repeint incrémental par dirty-rect** : suivi des régions invalidées lors du scroll ou de mises à jour locales afin d'éviter la re-rastérisation complète du framebuffer. | Livré dans `6a0fc63` (`xl_layout_paint_dirty` dans `kernels/xl_layout.c` : équivalence bit-exacte dans la dirty-rect, 0 octet touché hors zone, `2164.7 fps` GCC / `1483.8 fps` FTLC). | ✅ Livré v9.0 |

### Pilier D — Security, Privacy, Vault & Network (`#61`–`#80`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #61 | **Adblock v2 syntaxe EasyList** : règles `||domain^`, exceptions `@@||allow^`, modificateur `$third-party`, masquage cosmétique `domain##.sel` / `##.sel`, pause par site, règles custom et ring-buffer des blocages (`xeno_adblock.py`). | Livré dans `6ea853c` + câblage Site Info / Settings (`host-integrator`). | ✅ Livré v8.0 |
| #62 | **Client live Tor `ControlPort` (`TorControlClient`)** : client TCP pur Python (`127.0.0.1:9051`), timeouts bornés, auth null/password/cookie hex, `SIGNAL NEWNYM`, `bootstrap-status` et `circuit-status` (`xeno_network_profile.py`). | Livré dans `6ea853c` (testé serveur loopback) + boutons `NEWNYM` (`host-integrator`). | ✅ Livré v8.0 |
| #63 | **Détection & bandeau `Onion-Location` live** : parseur strict `parse_onion_location_header` / `is_valid_onion_host` + branchement sur `WebResourceResponseReceived` proposant la bascule `.onion`. | Parseur livré dans `6ea853c` + bandeau live (`host-integrator`). | ✅ Livré v8.0 |
| #64 | **Nettoyeur de paramètres de tracking URL (`strip_tracking_params`)** : suppression `utm_*`, `fbclid`, `gclid`, `dclid`, `msclkid`, `mc_eid`, `yclid`, `igshid`, `si`, `ref_src`, `_hsenc`, `_hsmi`, `spm` en préservant le reste de la requête et le fragment. | Livré dans `6ea853c` + toggle Settings (`host-integrator`). | ✅ Livré v8.0 |
| #65 | **En-tête `Sec-GPC: 1` (Global Privacy Control)** : constante `GLOBAL_PRIVACY_CONTROL_HEADER` et builder `build_privacy_headers(enable_gpc=True)` injectables dans les profils privacy/requêtes. | Helper livré dans `6ea853c` (`xeno_network_profile.py`). | ✅ Livré v8.0 |
| #66 | **Vault v2 — RFC 6238 TOTP 2FA** : `generate_totp`, `totp_seconds_remaining`, `parse_otpauth_uri` (SHA1/SHA256/SHA512, 6–8 chiffres, base32 tolérant), vérifié sur les vecteurs officiels RFC 6238 (`xeno_password_vault.py`). | Livré dans `6ea853c` + UI `Ctrl+Shift+M` (`host-integrator`). | ✅ Livré v8.0 |
| #67 | **Audit hors-ligne de force & réutilisation des mots de passe** : `audit_vault_entries` calculant entropie en bits, paliers (`weak`/`fair`/`strong`/`excellent`), alertes court/courant et groupes de mots de passe réutilisés sans exposer le clair. | Livré dans `6ea853c` + UI `Ctrl+Shift+M` (`host-integrator`). | ✅ Livré v8.0 |
| #68 | **Import / Export CSV Chrome & Bitwarden** : `import_csv` (détection auto Chrome/Bitwarden + champ `login_totp`) et `export_csv` (échappement RFC 4180 + option anti-injection de formule Excel). | Livré dans `6ea853c` + UI `Ctrl+Shift+M` (`host-integrator`). | ✅ Livré v8.0 |
| #69 | **Inspecteur Cookies & Site-Storage** : UI listant cookies, `localStorage`, `IndexedDB` et cache par origine avec suppression granulaire (au-delà du `Clear All` global). | Livré dans `1ee3c56` (`xeno_privacy_v9.py` : `validate_storage_origin`, `build_storage_inspect_js`, `build_storage_purge_js`) + `05b98e7` (`xeno_host_dialogs.py` formateurs HTML/texte) ; câblage UI Wave 2 `host-integrator-v9`. | ✅ Livré v9.0 |
| #70 | **Signature de code Authenticode (`#7`)** : acquisition du certificat externe et activation des secrets `WINDOWS_CERT_PFX_BASE64` / `WINDOWS_CERT_PASSWORD` pour supprimer SmartScreen. | Bloqué externe : étape `signtool` présente dans `release-binaries.yml`, mais non signée faute de certificat. | ☐ Backlog |
| #71 | **Visualiseur de détails de certificat TLS** : modale affichant émetteur, SANs, validité, chaîne et algorithme de signature du site actif (complétant le popover Site Info). | Livré dans `1ee3c56` (`xeno_privacy_v9.py` : `inspect_tls_certificate` sujet/émetteur/SAN/validité/protocole/cipher/expiré/auto-signé) + `05b98e7` (`xeno_host_dialogs.py` formateurs) ; câblage Site Info Wave 2 `host-integrator-v9`. | ✅ Livré v9.0 |
| #72 | **Gestionnaire de cycle de vie Tor Expert Bundle** : téléchargement vérifié SHA-256 à la demande, démarrage/arrêt propre de `tor.exe` sous `<profile>/tor/`, attente bootstrap 100 %, zéro processus orphelin. | Livré dans `e2416cc` (`xeno_network_profile.py` : `TorLifecycleManager` vérificateur SHA-256, `torrc`, `cleanup_orphan_pid`, `start`/`stop`/`status`, `parse_bootstrap_line`). *(Portée honnête : binaire Tor fourni/téléchargé à la demande par l'utilisateur/env, non embarqué.)* | ✅ Livré v10.0 |
| #73 | **Transports enfichables bridges `obfs4` / `Snowflake`** : support de `lyrebird` / `snowflake-client` avec presets `Bridge` et `ClientTransportPlugin` dans le `torrc` généré. | Livré dans `e2416cc` (`xeno_network_profile.py` : `OBFS4_PRESET`, `SNOWFLAKE_PRESET`, `BRIDGE_PRESETS`, `format_bridge_torrc_lines`). *(Portée honnête : binaires de transport externes `lyrebird`/`snowflake-client` non embarqués.)* | ✅ Livré v10.0 |
| #74 | **Sélecteur de presets DoH (DNS-over-HTTPS)** : choix rapide Quad9 / Cloudflare / Mullvad / AdGuard / personnalisé appliqué via `--dns-over-https-templates` en mode direct. | `DOH_PRESETS` (`off`, `quad9`, `cloudflare`, `mullvad`, `adguard`) + sélecteur Settings (`host-integrator-v82`). | ✅ Livré v8.2 |
| #75 | **Vérificateur SHA-256 des téléchargements** : calcul asynchrone de l'empreinte après téléchargement dans `Ctrl+J` + champ de comparaison/collage pour vérifier un checksum attendu. | Helpers streaming `compute_file_hashes` / `verify_file_checksum` (`696f2ad`, `xeno_security_audit.py`) + bouton `Ctrl+J` (`host-integrator-v82`). | ✅ Livré v8.2 |
| #76 | **CSP stricte sur les pages internes (`xeno://` & Reader)** : politique `default-src 'none'; style-src 'unsafe-inline'; img-src data:` vérifiée automatiquement par tests sur NTP, erreurs hors-ligne et viewer JSON/MD. | Livré dans `694bb24` (`xeno_ux_v10.py` : `STRICT_INTERNAL_CSP`, `inject_strict_csp`, `audit_internal_page_csp_and_xss`) et `83c46e1` (`xeno_host_dialogs.py` : `<meta http-equiv="Content-Security-Policy">` stricte sur tous les formateurs HTML + tests golden). *(Wrappers externes câblés en Wave 2 `host-integrator-v10`.)* | ✅ Livré v10.0 |
| #77 | **Sync E2EE incrémentale & cible WebDAV / dossier partagé** : calcul de diff par enregistrement (`tombstones` + horodatage) sur `XSYNC2` et synchronisation directe WebDAV / dossier local/cloud. | `xeno_sync_v3.py` (`696f2ad`, LWW/tombstones `SyncRecord`, `compute_sync_diff`, `LocalFolderSyncAdapter` chiffré `XSYNC2`) + câblage `Ctrl+Shift+Y` (`host-integrator-v82`). *(Transport réseau WebDAV distant hors périmètre v8.2.)* | ✅ Livré v8.2 |
| #78 | **Permissions sandboxées pour userscripts** : déclaration `@grant` restreinte, origine autorisée et révocation par script avant injection dans la page. | Livré dans `696f2ad` (`xeno_userscripts.py` : `ALLOWED_GRANTS`, `parse_grants`, `validate_script_grants`, allow/revoke par origine). | ✅ Livré v8.2 |
| #79 | **Phishing / `GSUB-SHIELD` actif par défaut avec opt-out propre** : télémétrie locale de faux positifs, liste d'exceptions utilisateur par domaine et rappel clair de l'état de protection. | Livré dans `e2416cc` (`xeno_security_audit.py` : `PhishingAllowlistStore` atomique `.bak`, `record_false_positive`, `is_allowed`, `telemetry`). | ✅ Livré v10.0 |
| #80 | **Assainisseur de diagnostics de crash (Crash Sanitizer)** : export de rapport technique purgeant automatiquement URLs privées, tokens, cookies, noms d'utilisateur OS et chemins sensibles avant partage. | Livré dans `696f2ad` (`xeno_diagnostics_export.py` : `scrub_text_for_export`, `export_diagnostics_zip` + `redact_secrets`). | ✅ Livré v8.2 |

### Pilier E — Architecture, Modularity & Performance (`#81`–`#92`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #81 | **Décomposer le monolithe `xeno_native_host.py` (7 334 lignes)** : extraire des sous-modules cohésifs (`ui_tabs`, `ui_dialogs`, `ui_omnibox`, `wv2_controller`, `host_state`, `host_sync`) sans changer le comportement. | Partiel livré dans `05b98e7` (`xeno_host_dialogs.py`, 815 lignes pure-stdlib : 13 helpers extraits + 5 formateurs v9.0, `CSP_HEADER_VALUE`) ; découpage complet des autres modules encore en cours. | ✅ Livré v9.0 |
| #82 | **Éliminer les repeints complets de barre d'onglets** : garantir que le changement de titre, favicon, audio ou loading d'un seul onglet n'invalide que le contrôle/rect concerné (Python & Rust). | Livré dans `7b08e7b` (`native_host_rs/src/win32_shell.rs` : `invalidate_tab_rect(hwnd, idx)` via `InvalidateRect` sur titre/favicon/audio/loading/mute). *(Helper Python `_update_single_tab_ui` câblé en Wave 2 `host-integrator-v10`.)* | ✅ Livré v10.0 |
| #83 | **Télémétrie budget mémoire (`< 150 MB` avec 20 onglets endormis)** : sonde RSS parent + enfants WebView2 + `xvm_arena`, exposée dans `Shift+Esc` et vérifiable par bench reproductible. | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `measure_process_tree_rss`, `evaluate_memory_budget`), `7b08e7b` (`xeno-shell.exe --doctor` `doctor.rss_kb=5348`) et `83c46e1` (`xeno_host_dialogs.py` `format_memory_budget_*`). | ✅ Livré v10.0 |
| #84 | **Profilage cold-start (`< 400 ms` cible)** : instrumentation phase par phase (import Python, init DLL, Win32 HWND, premier rendu, WebView2 env) avec budget CI. | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `ColdStartProfiler`), `7b08e7b` (`xeno-shell.exe --doctor` `doctor.startup_ms=0.13` via `QueryPerformanceCounter`) et `83c46e1` (`xeno_host_dialogs.py` `format_cold_start_*`). | ✅ Livré v10.0 |
| #85 | **Migration SQLite WAL pour historiques volumineux** : remplacer la réécriture intégrale JSON (`history.json`, `downloads.json`) par SQLite en mode `WAL` avec index FTS5 et migration auto depuis JSON. | Livré dans `696f2ad` (`xeno_sqlite_store.py` : `WAL`, `FTS5` + fallback `LIKE`, DSL `site:`/`before:`/`after:`, migration JSON idempotente) + câblage `Ctrl+H` (`host-integrator-v82`). | ✅ Livré v8.2 |
| #86 | **Pipeline async favicons & aperçus d'onglets** : pool worker borné hors thread UI avec file priorisée, retry backoff, respect strict du mode privé/`.onion` et éviction LRU. | Livré dans `694bb24` (`xeno_ux_v10.py` : `AsyncPreviewFaviconPool` borné, file priorisée, retry backoff, bypass strict privé/`.onion`, éviction LRU, `shutdown`). | ✅ Livré v10.0 |
| #87 | **Cache `XMG2` zero-copy** : lecture directe par `memoryview` / mapping persistant sans copie intermédiaire `bytes` lors de la restauration d'images/tuiles XL. | Livré dans `e2416cc` (`xvm_mmap_vault.py` : `get_view`/`open_view`/`iter_views`/`release_view` retournant `memoryview`, garde `active_views` `BufferError` avant remap/close). | ✅ Livré v10.0 |
| #88 | **Accessibilité Win32 / UIA & thème haut contraste** : `AccessibleName` / rôles UIA complets sur boutons et onglets, navigation focus `Tab` 100 % clavier et respect de `HighContrast`. | Livré dans `7b08e7b` (`native_host_rs/src/win32_shell.rs` : `SPI_GETHIGHCONTRAST`, `ThemePalette` dark/high-contrast, focus ring 8 zones `Tab`/`Shift+Tab`). *(Attributs UIA Python câblés en Wave 2 `host-integrator-v10`.)* | ✅ Livré v10.0 |
| #89 | **Rescaling dynamique DPI Per-Monitor v2** : gestion de `WM_DPICHANGED` sans flou ni bouton rogné lors du déplacement de la fenêtre entre deux écrans (100 % ↔ 175 % / 200 %). | Livré dans `7b08e7b` (`native_host_rs/src/win32_shell.rs` : `WM_DPICHANGED` recréation polices GDI sans fuite + `ChromeMetrics`/`TabStrip` `100%..200%`, vérifié `--smoke-gui`). | ✅ Livré v10.0 |
| #90 | **Ring-buffer de minidumps crash** : capture structurée des exceptions fatales natives/Python (limité à N fichiers récents, purge auto) couplée au sanitizer `#80`. | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `CrashRingBuffer` `write_crash_report`/`write_minidump`/`list_reports`/`prune`) + `83c46e1` (`xeno_host_dialogs.py` `format_crash_dumps_*`). | ✅ Livré v10.0 |
| #91 | **Rotation de logs JSON structurés** : remplacer les logs texte/stderr disparates par des événements JSON horodatés (catégorie, gravité, taille bornée, rotation N fichiers). | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `StructuredJsonLogger` borné avec rotation `log`/`info`/`warning`/`error`/`read_recent`). | ✅ Livré v10.0 |
| #92 | **Suite de régression GUI déterministe** : scripts smoke reproductibles vérifiant 0 bouton rogné, drag-drop, split-view, Ctrl+F, InPrivate, crash recovery et teardown propre sans stderr. | Livré dans `05b98e7` (`tools/verify_gui_v9.py` : matrice DPI 100–200 %, `GetGuiResources` `gui_delta=0`/`user_delta=0`, `--shell-path`, `--json`) + `a317cea` (`xeno-shell.exe --smoke-gui` PASS). | ✅ Livré v9.0 |

### Pilier F — Distribution, AI/MCP & Ecosystem (`#93`–`#100`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #93 | **Auto-updater par patch binaire / delta** : téléchargement de diff signé/SHA-256 entre versions proches (avec fallback complet sur `xeno_updater.py`) pour réduire la bande passante. | Livré dans `1ee3c56` (`xeno_updater.py` `CURRENT_VERSION = "v9.0.0"` : format `XDLT1`, `create_delta_patch`/`apply_delta_patch` bornés `MAX_DELTA_BYTES`/`MAX_DELTA_OPS`, fallback complet intact). | ✅ Livré v9.0 |
| #94 | **Manifestes `winget` & `Scoop`** : génération automatisée à chaque release GitHub avec SHA-256 synchronisé depuis `SHA256SUMS.txt` pour installation en 1 commande. | Livré dans `696f2ad` (`tools/gen_pkg_manifests.py` : YAML `winget` + JSON `Scoop` synchronisés depuis `SHA256SUMS.txt`). | ✅ Livré v8.2 |
| #95 | **Packaging Linux `AppImage` & `.deb`** : métadonnées `.desktop`, icônes hicolor, libs `.so` C99 embarquées et smoke-check d'installation dans `release-binaries.yml`. | Livré dans `1ee3c56` (`tools/build_linux_pkg.py` pure-stdlib : `render_deb_control`, `render_desktop_entry`, `render_apprun_script`, `build_deb_staging`, `package_deb_archive`, `build_appdir_staging` ; smoke AppImage CI à finaliser). | ✅ Livré v9.0 |
| #96 | **Serveur MCP complet (onglets, DOM & rendu XL)** : étendre `mcp_server.py` au-delà des 7 outils actuels (`list_tabs`, `close_tab`, `dom_dump`, `xl_render_snapshot`, `reading_list`, `notes`). | Livré dans `e2416cc` (`mcp_server.py` : 20 outils au total — ajout `list_tabs`, `close_tab`, `dom_dump`, `xl_render_snapshot`, `reading_list`, `domain_notes`, `unified_search` + 3 ressources `xeno://*`, `SELF-CHECK OK`). | ✅ Livré v10.0 |
| #97 | **Migrateur de profil portable** : assistant import/export complet (favoris, historique, mots de passe CSV/XSYNC2, userscripts, settings, règles adblock) entre installs standard et `--portable`. | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `export_portable_profile`, `import_portable_profile` avec manifeste `PROFILE_EXPORT_FORMAT` et option `include_vault`). | ✅ Livré v10.0 |
| #98 | **Menu sélecteur multi-profils en direct** : switcher graphique créant/chargeant des profils totalement isolés (`--profile <name>`) sans passer par la ligne de commande. | Livré dans `694bb24` (`xeno_ux_v10.py` : `ProfileManager` slug strict anti-traversal) et `83c46e1` (`xeno_host_dialogs.py` : `format_profiles_summary_*`). | ✅ Livré v10.0 |
| #99 | **Gate de régression de benchmark en CI** : seuil automatisé sur les benchs C99/FTLC, taille binaire `xeno-shell.exe` (`< 850 KB`) et diff visuel XL-Engine P6 bloquant les régressions majeures. | Livré dans `83c46e1` (`tools/check_ci_budgets.py` + `.github/workflows/ci.yml` : parité sink GCC/FTLC, planchers `xl_layout_p2`/`xl_paint_opaque`/`xl_layout_paint_dirty`, budgets `xeno-shell.exe <= 960 000 B` & noyaux C99 `<= 300 000 B`). | ✅ Livré v10.0 |
| #100 | **Synchronisation changelog utilisateur & documentation** : `README.md` (`v8.0.0`, `7x C99`), `docs/XL_ENGINE_PLAN.md`, `docs/MASTER_AUDIT_TOP200_v8.md`, `pyproject.toml`, `xeno_updater.py`, `tools/xeno_installer.iss`. | Livré par `docs-release` (`v8.0.0`). *(Note : `native_host_rs/Cargo.toml` hors périmètre `docs-release`.)* | ✅ Livré v8.0 |

---

## 3. Top 100 NICE TO HAVE (`#101`–`#200`)

### Catégorie 1 — Next-Gen XL-Engine, QuickJS P5, Direct2D/WebGPU & Native Fonts (`#101`–`#120`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #101 | **Embedding QuickJS (Phase P5)** : runtime ES2023 léger vendoré dans `kernels/` avec bindings DOM minimaux (`getElementById`, `textContent`, `addEventListener`). | Next-Gen XL-Engine |
| #102 | **Rasteriseur de polices vectorielles / texte anti-aliasé (`xl_paint_text_aa`) — `✅ Livré v9.0`** : `xl_paint_text_aa` (`6a0fc63`, `kernels/xl_paint.c`) livre le supersampling 2×2 bilinéaire + préservation des stems, floor sans branche (`50.8 kglyph/s` GCC / `25.6 kglyph/s` FTLC) *(police bitmap 8×8 ; parsing vectoriel TrueType/OpenType complet hors périmètre v9.0)*. | Next-Gen XL-Engine |
| #103 | **Pipeline texte bidi & shaping Unicode minimal** : support arabe, hébreu, ligatures et fallback UTF-8 CJK dans `xl_paint.c`. | Next-Gen XL-Engine |
| #104 | **Backend GPU Direct2D / DirectWrite (Windows)** : accélération matérielle optionnelle des boîtes, arrondis, ombres et texte produits par `xl_layout.c`. | Next-Gen XL-Engine |
| #105 | **Backend GPU WebGPU / Vulkan (cross-platform)** : compositeur de tuiles XL-Engine portable Linux/Windows pour scroll 120 Hz. | Next-Gen XL-Engine |
| #106 | **Support `display: grid` basique en C99** — `✅ Livré v11.0` : `xl_css_parse_grid_cols` / `xl_layout_grid` (`9034bb3`, `kernels/xl_css.c` + `xl_layout.c`, zéro `-lm`, sous-ensemble `px`/`em`/`rem`/`fr`/`repeat(N, ...)`) *(portée d'origine : pistes `fr`/`px`/`auto`, `grid-template-columns` et `gap` pour pages modernes sans fallback WebView2.)* | Next-Gen XL-Engine |
| #107 | **Pseudo-classes CSS structurelles (`xl_css_match_pseudo`) — `✅ Livré v8.2`** : helper C99 `xl_css_match_pseudo` livré dans `2c4a0a2` (`kernels/xl_css.c`) ; les états interactifs souris (`:hover`/`:focus`/`:active`) restent hors périmètre. | Next-Gen XL-Engine |
| #108 | **Media queries CSS (`@media (max-width)` / `prefers-color-scheme`) — `✅ Livré v8.2`** : helper C99 `xl_css_filter_media` livré dans `2c4a0a2` (`kernels/xl_css.c`). | Next-Gen XL-Engine |
| #109 | **Décodeur SVG path minimal en C99** — `✅ Livré v11.0` : `xl_paint_svg_path` (`9034bb3`, `kernels/xl_paint.c`, zéro `-lm`, stroke/fill AA minimal) *(portée d'origine : rendu des icônes vectorielles simples (`rect`, `circle`, `line`, `path` basique) dans le framebuffer XL.)* | Next-Gen XL-Engine |
| #110 | **Décodeur d'images natif léger (PNG/JPEG/WebP subset)** : affichage d'images inline dans la lane Reader C99 pure sans dépendance Pillow. | Next-Gen XL-Engine |
| #111 | **Box shadows & dégradés linéaires CSS (`xl_paint_box_shadow`) — `✅ Livré v9.0`** : `xl_paint_box_shadow` (`6a0fc63`, `kernels/xl_paint.c`, smoothstep SDF + cœur plat rapide + ciseaux stricts, `94.3 Mpx/s` GCC / `52.2 Mpx/s` FTLC) complétant `xl_paint_gradient_v` (v8.1 `#258`). | Next-Gen XL-Engine |
| #112 | **CSS `transform: translate / scale` 2D** — `✅ Livré v11.0` : `xl_css_parse_transform` / `xl_layout_transform` (`9034bb3`, `kernels/xl_css.c` + `xl_layout.c`, zéro `-lm`, `translate`/`scale`/`none` 2D) *(portée d'origine : matrice affine simple appliquée au compositeur sans relayout complet.)* | Next-Gen XL-Engine |
| #113 | **Sélection de texte & copie depuis le canvas XL-Engine** : hit-testing caractère par caractère sur le layout textuel pour `Ctrl+C` natif. | Next-Gen XL-Engine |
| #114 | **Animations CSS & transitions à 60/120 fps** : interpolation `opacity`/`transform`/`color` pilotée par vsync dans `xl_paint`. | Next-Gen XL-Engine |
| #115 | **Débogueur / Inspector DOM XL-Engine intégré** : arbre DOM, styles calculés et boîtes `x/y/w/h` surlignées en survol dans un panneau latéral. | Next-Gen XL-Engine |
| #116 | **Mode impression PDF depuis XL-Engine** : pagination CSS (`page-break-inside: avoid`) et export PDF vectoriel propre d'un article Reader. | Next-Gen XL-Engine |
| #117 | **Moteur de pagination type e-book (colonnes multiples)** : lecture sans scroll vertical façon liseuse sur les longs articles Wikipédia/ArXiv. | Next-Gen XL-Engine |
| #118 | **SIMD AVX2/NEON optionnel sur `xl_paint` et `xeno_media_codec`** : accélération vectorielle guardée avec fallback C99 scalaire bit-exact. | Next-Gen XL-Engine |
| #119 | **Moteur Wasm sandboxé léger** : exécution d'extensions ou de modules de rendu compilés en WebAssembly isolé mémoire. | Next-Gen XL-Engine |
| #120 | **Diff pixel-à-pixel automatisé XL-Engine vs WebView2** : heatmap SSIM/delta-E intégrée au rapport P6 sur un corpus élargi de 50 sites. | Next-Gen XL-Engine |

### Catégorie 2 — Spatial Canvas, Workspaces & Arc-like Productivity (`#121`–`#140`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #121 | **Canvas spatial infini (Tab Boards / Miro-like)** : disposer des cartes d'onglets, notes et captures sur un plan 2D zoomable par projet. | Spatial & Workspaces |
| #122 | **Auto-archive des onglets inactifs (façon Arc)** — `✅ Livré v11.0` : `TabAutoArchiver` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : archivage automatique après 12h/24h/7j avec tiroir d'archives recherchable.)* | Spatial & Workspaces |
| #123 | **Peek overlay (`Shift+Clic` / survol prolongé)** : aperçu flottant d'un lien par-dessus la page active sans polluer la barre d'onglets. | Spatial & Workspaces |
| #124 | **Split-View en grille 2×2 / 3 colonnes** — `✅ Livré v11.0` : `SplitGridLayout` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : dispositions multiples mémorisables par groupe d'onglets pour recherche comparative.)* | Spatial & Workspaces |
| #125 | **Espaces contextuels programmés (Focus / Travail / Perso)** — `✅ Livré v11.0` : `ScheduledSpaceRouter` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : bascule automatique de workspace et de règles de blocage selon l'heure ou le réseau Wi-Fi.)* | Spatial & Workspaces |
| #126 | **Dossiers de favoris épinglés persistants (Arc Favorites)** — `✅ Livré v11.0` : `PinnedFavoriteFolders` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : grille d'icônes toujours visible en haut de la barre latérale quel que soit le workspace.)* | Spatial & Workspaces |
| #127 | **Boosts visuels par site** — `✅ Livré v11.0` : `SiteVisualBoostStore` (`25178a4`, `xeno_workspace_ux_v11.py`, CSS-only boosts) *(portée d'origine : éditeur rapide CSS/JS/police/couleur d'accent pour remodeler n'importe quel domaine en 2 clics.)* | Spatial & Workspaces |
| #128 | **Easels collaboratifs exportables** : planches mêlant extraits web capturés, flèches et annotations Markdown exportables en HTML autonome. | Spatial & Workspaces |
| #129 | **Barre de commandes unifiée omnipotente (`Ctrl+K` Actions)** — `✅ Livré v11.0` : `fuzzy_rank_commands` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : actions système, snippets, macros, conversion d'unités, calculatrice et timer Pomodoro intégrés.)* | Spatial & Workspaces |
| #130 | **Chronologie visuelle de navigation (Visual Timeline)** — `✅ Livré v11.0` : `build_visual_timeline` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : frise chronologique par domaine et par heure avec miniatures XMG2 locales.)* | Spatial & Workspaces |
| #131 | **Groupement automatique intelligent des onglets par sujet** — `✅ Livré v11.0` : `auto_group_tabs_by_topic` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : regroupement local par mots-clés/TF-IDF ou domaine sans cloud.)* | Spatial & Workspaces |
| #132 | **Quick-switcher visuel `Ctrl+Tab` MRU** — `✅ Livré v11.0` : `MruTabStack` (`25178a4`, `xeno_workspace_ux_v11.py`) + `Ctrl+Tab`/`Ctrl+Shift+Tab` Rust (`a293f24`, `tabs.rs`/`win32_shell.rs`) *(portée d'origine : overlay central de vignettes classées par récence d'utilisation.)* | Spatial & Workspaces |
| #133 | **Mode Focus / Zen plein écran** — `✅ Livré v11.0` : `ZenModeState` (`25178a4`, `xeno_workspace_ux_v11.py`) + `F11`/`Ctrl+Alt+Z` Rust (`a293f24`, `win32_shell.rs`) *(portée d'origine : masquage instantané de toute la chrome + bloqueur de distractions paramétrable par durée.)* | Spatial & Workspaces |
| #134 | **Liens profonds / Scroll-to-Text Fragments (`#:~:text=`)** — `✅ Livré v11.0` : `parse_text_fragment` / `build_text_fragment_url` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : partage et réouverture d'un article exactement au passage surligné.)* | Spatial & Workspaces |
| #135 | **Rappels de lecture différée (« Snooze Tab »)** — `✅ Livré v11.0` : `TabSnoozeStore` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : masquer un onglet et le faire réapparaître automatiquement ce soir, demain ou lundi.)* | Spatial & Workspaces |
| #136 | **Comparateur côte-à-côte de deux pages avec scroll synchronisé** — `✅ Livré v11.0` : `build_sync_scroll_js` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : idéal pour comparer des docs d'API, changelogs ou RFC.)* | Spatial & Workspaces |
| #137 | **Arborescence d'onglets (Tree Style Tabs)** — `✅ Livré v11.0` : `TabTreeModel` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : relation parent/enfant basée sur les liens ouverts en arrière-plan, repliable par branche.)* | Spatial & Workspaces |
| #138 | **Mode kiosque / fenêtre dédiée WebApp (PWA-like)** — `✅ Livré v11.0` : `WebAppWindowSpec` (`25178a4`, `xeno_workspace_ux_v11.py`) + `--app <url>` Rust (`a293f24`, `main.rs`/`win32_shell.rs`) *(portée d'origine : lancer n'importe quelle URL en fenêtre épurée avec raccourci bureau et profil isolé.)* | Spatial & Workspaces |
| #139 | **Capture de clips web horodatés vers Obsidian / Notion local** — `✅ Livré v11.0` : `export_obsidian_clip` (`25178a4`, `xeno_workspace_ux_v11.py`, Markdown frontmatter YAML local) *(portée d'origine : export Markdown structuré (frontmatter YAML, URL source, date, extraits).)* | Spatial & Workspaces |
| #140 | **Mini-vue d'onglets en bulle flottante (Little Arc)** : fenêtre éphémère déclenchée par clic externe (Slack/Discord/mail) promotionnable en onglet principal. | Spatial & Workspaces |

### Catégorie 3 — Local AI, Research Companion & Offline Media Theater (`#141`–`#160`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #141 | **Résumé local de page & TL;DR hors-ligne** — `✅ Livré v11.0` : `summarize_text_extractive` (`25178a4`, `xeno_workspace_ux_v11.py`, TL;DR extractif TF pur stdlib ; pas d'Ollama/llama.cpp) *(portée d'origine : intégration optionnelle Ollama / llama.cpp local (`127.0.0.1`) sans envoi de données vers un cloud.)* | Local AI & Media |
| #142 | **Q&A contextuel sur la page ou le PDF actif** : panneau latéral interrogeant le texte extrait (`xl_dom` / `xeno_pdf_shield`) avec citations cliquables. | Local AI & Media |
| #143 | **RAG local sur le coffre `XVM mmap` & la Reading List** — `✅ Livré v11.0` : `LocalRagIndex` (`25178a4`, `xeno_workspace_ux_v11.py`, Okapi BM25 pur stdlib ; pas d'embeddings vectoriels) *(portée d'origine : recherche sémantique vectorielle hybride BM25 + embeddings locaux sur tout son historique lu.)* | Local AI & Media |
| #144 | **Traduction hors-ligne locale (modèle compact)** : traduction de paragraphes sélectionnés ou d'articles complets en local. | Local AI & Media |
| #145 | **Lecture vocale neurale locale (TTS Piper/SAPI amélioré)** : évolution du mode Podcast `🔊 Listen` avec voix naturelles et export `.xaud`/`.mp3`. | Local AI & Media |
| #146 | **Transcription locale de vidéos/podcasts (Whisper.cpp optionnel)** : sous-titres synchronisés et recherche plein texte dans l'audio. | Local AI & Media |
| #147 | **Annotation & surlignage multi-couleurs sur PDF et articles** — `✅ Livré v11.0` : `AnnotationHighlightStore` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : persistance locale des surlignages et export Markdown/BibTeX.)* | Local AI & Media |
| #148 | **Compagnon ArXiv avancé** : extraction de références BibTeX, navigation entre citations et aperçu des figures sans quitter l'article. | Local AI & Media |
| #149 | **Extracteur de tableaux CSV/TSV/JSON (`tables_to_csv`) — `✅ Livré v8.2`** : conversion RFC 4180 livrée dans `696f2ad` (`xeno_smart_ux.py`). | Local AI & Media |
| #150 | **Détection de biais / redondance & synthèse multi-onglets** : comparer les points convergents et divergents sur 3 à 5 onglets ouverts. | Local AI & Media |
| #151 | **Mode lecture rapide RSVP (affichage mot à mot)** — `✅ Livré v11.0` : `rsvp_tokenize` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : vitesse réglable 200–900 mots/min pour digérer rapidement des articles techniques.)* | Local AI & Media |
| #152 | **Bibliothèque Media Theater hors-ligne** : file de lecture audio/vidéo locale, chapitres, vitesse `0.5×–3.0×` et égaliseur audio simple. | Local AI & Media |
| #153 | **Support SponsorBlock optionnel dans Media Theater** : saut automatique des segments sponsorisés/intros via base locale ou API opt-in. | Local AI & Media |
| #154 | **Mini-lecteur audio persistant en barre latérale** : contrôle Play/Pause/±15s continu pendant la navigation dans d'autres onglets. | Local AI & Media |
| #155 | **Générateur de fiches mémoire (flashcards Anki export)** — `✅ Livré v11.0` : `export_anki_tsv` (`25178a4`, `xeno_workspace_ux_v11.py`, TSV uniquement ; pas de `.apkg`) *(portée d'origine : transformation d'extraits surlignés en cartes `.tsv` / `.apkg`.)* | Local AI & Media |
| #156 | **Capture vidéo/GIF locale d'un onglet (encodage léger)** : enregistrement d'une démo bug ou interaction UI sans logiciel externe. | Local AI & Media |
| #157 | **Normalisation loudness (ReplayGain/EBU R128) dans Media Theater** : volume homogène entre podcasts et vidéos YouTube. | Local AI & Media |
| #158 | **Archive complète multi-format (MHTML / single-file HTML / XVM)** — `✅ Livré v11.0` : `build_single_file_archive` (`25178a4`, `xeno_workspace_ux_v11.py`, HTML autonome CSP stricte + `data:` ; pas de MHTML) *(portée d'origine : sauvegarde fidèle d'une page avec images intégrées pour lecture 100 % offline.)* | Local AI & Media |
| #159 | **Extraction automatique de code snippets (`extract_code_snippets`) — `✅ Livré v8.2`** : extraction `<pre><code>` avec classe langage et texte déséchappé dans `696f2ad` (`xeno_smart_ux.py`). | Local AI & Media |
| #160 | **Assistant de tri automatique des favoris & détection des liens morts** — `✅ Livré v11.0` : `audit_bookmarks_health` (`25178a4`, `xeno_workspace_ux_v11.py`, audit hors-ligne + sonde optionnelle) *(portée d'origine : vérification périodique opt-in (HEAD) des favoris obsolètes avec suggestion d'archive Wayback.)* | Local AI & Media |

### Catégorie 4 — Customization, Themes, Soundscapes & Mouse Gestures (`#161`–`#180`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #161 | **Moteur de thèmes complet (tokens JSON/CSS)** — `✅ Livré v11.0` : `THEME_PRESETS` / `validate_theme_tokens` (`25178a4`, `xeno_workspace_ux_v11.py`) + `ThemePalette::for_theme()` Rust (`a293f24`) *(portée d'origine : thèmes officiels (Obsidian Brass, Solarized Dark, Nord, Gruvbox, Daylight Paper) + éditeur de palette live.)* | Customization & UX |
| #162 | **Thèmes dynamiques synchronisés avec l'accent Windows / heure** : bascule clair/sombre auto au coucher du soleil. | Customization & UX |
| #163 | **Transparence Windows 11 Mica / Acrylic optionnelle** — `✅ Livré v11.0` : `DwmSetWindowAttribute` `DWMWA_SYSTEMBACKDROP_TYPE=38` opt-in Win11 Mica/Acrylic via `dwmapi.dll` dynamique (`a293f24`, fallback gracieux Win10) *(portée d'origine : intégration DWM avancée sur la barre de titre et la barre latérale.)* | Customization & UX |
| #164 | **Gestes souris (Mouse Gestures)** : clic-droit + glissé configurable (retour, suivant, fermer, rouvrir, scroll haut/bas). | Customization & UX |
| #165 | **Rocker gestures souris** : clic-droit+gauche pour Back, clic-gauche+droit pour Forward (style Opera classique). | Customization & UX |
| #166 | **Navigation clavier intégrale façon Vim (Hint Mode)** — `✅ Livré v11.0` : `build_vim_hints_js` (`25178a4`, `xeno_workspace_ux_v11.py`, `textContent` uniquement) *(portée d'origine : labels alphabétiques `f` sur chaque lien/bouton, `j`/`k`, `gg`/`G`, `H`/`L`, `/`.)* | Customization & UX |
| #167 | **Soundscapes d'ambiance générés localement** : pluie, bruit brun, café, synthé ambient doux via `xeno_media`/WebAudio (zéro streaming externe). | Customization & UX |
| #168 | **Packs de sons UI personnalisables** : remplacement optionnel des sons discrets d'ouverture/fermeture d'onglet (`Obsidian`, `Mechanical`, `Silent`). | Customization & UX |
| #169 | **Personnalisation complète de la barre d'outils** : drag & drop pour réorganiser, masquer ou ajouter des boutons dans la toolbar. | Customization & UX |
| #170 | **Densité UI configurable (Compact / Normal / Touch)** — `✅ Livré v11.0` : `UI_DENSITY_PROFILES` (`25178a4`, `xeno_workspace_ux_v11.py`) + `ui_density` scaling `ChromeMetrics` Rust (`a293f24`) *(portée d'origine : ajustement instantané des hauteurs de barres, paddings et tailles de police.)* | Customization & UX |
| #171 | **Widgets modulaires sur la Speed Dial NTP** : horloge minimaliste, météo opt-in, tâches du jour, stats de bande passante économisée. | Customization & UX |
| #172 | **Fonds d'écran locaux/procéduraux pour la NTP** : dégradés shader CSS ou images locales compressées en `XMG2`. | Customization & UX |
| #173 | **Animations micro-interactions physiques** : ressorts légers sur ouverture/fermeture/réordonnancement d'onglets (respectant `prefers-reduced-motion`). | Customization & UX |
| #174 | **Curseur de lecture & mode règle horizontale** : bande de focalisation anti-fatigue visuelle pour lecture prolongée de specs/logs. | Customization & UX |
| #175 | **Profil typographique global (OpenDyslexic, Atkinson, Inter, JetBrains Mono)** — `✅ Livré v11.0` : `TYPOGRAPHY_PRESETS` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : forçage optionnel de police et d'interligne en mode lecture.)* | Customization & UX |
| #176 | **Éditeur graphique de raccourcis clavier** — `✅ Livré v11.0` : `ShortcutBindingStore` (`25178a4`, `xeno_workspace_ux_v11.py`, garde stricte AltGr AZERTY) *(portée d'origine : remapping complet de tous les bindings avec détection immédiate des conflits.)* | Customization & UX |
| #177 | **Menus contextuels épurables** : masquer les entrées inutilisées ou épingler des actions/userscripts favoris au premier niveau. | Customization & UX |
| #178 | **Affichage barre d'onglets verticale auto-hide ultra-fine** : barre repliée à 4 px s'étendant instantanément au survol bord gauche. | Customization & UX |
| #179 | **Badge dynamique taskbar Windows (compteur onglets/téléchargements)** — `✅ Livré v11.0` : `format_taskbar_badge_title(tab_count, active_downloads)` (`a293f24`, `win32_shell.rs`) *(portée d'origine : progression de téléchargement directement visible dans l'icône de la barre des tâches.)* | Customization & UX |
| #180 | **Multi-écrans : sauvegarde de disposition par topologie moniteurs** : restaurer taille et position selon la configuration docké / portable. | Customization & UX |

### Catégorie 5 — Developer/Power-User Tools, Sync & Community Ecosystem (`#181`–`#200`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #181 | **Partage d'URL par QR Code SVG pur Python (`generate_qr_svg`) — `✅ Livré v8.0`** : `encode_qr_matrix` + `generate_qr_svg` Byte-mode v1–v6 Level L livrés dans `xeno_power_features.py` (`6ea853c`, câblage `host-integrator` sans dépendance réseau). | DevTools & Ecosystem |
| #182 | **Client API REST / GraphQL minimal intégré** — `✅ Livré v11.0` : `build_api_request` / `format_api_response` (`bb76a7f`, `xeno_protocols_v11.py`) *(portée d'origine : rejouer, éditer et comparer une requête HTTP capturée depuis l'onglet actif.)* | DevTools & Ecosystem |
| #183 | **Inspecteur d'en-têtes sécurité HTTP & TLS (CSP, HSTS, COOP/COEP)** — `✅ Livré v11.0` : `inspect_http_and_tls_security` (`bb76a7f`, `xeno_protocols_v11.py`) *(portée d'origine : note pédagogique par site directement accessible depuis Site Info.)* | DevTools & Ecosystem |
| #184 | **Enregistreur / export HAR local** — `✅ Livré v11.0` : `build_har_archive` (`bb76a7f`, `xeno_protocols_v11.py`, HAR 1.2) *(portée d'origine : capture des requêtes réseau d'un onglet au format HAR 1.2 standard pour debug.)* | DevTools & Ecosystem |
| #185 | **Sélecteur d'émulation mobile / responsive viewports** — `✅ Livré v11.0` : `VIEWPORT_PRESETS` (`bb76a7f`, `xeno_protocols_v11.py`) *(portée d'origine : bascule rapide presets téléphone/tablette avec User-Agent et DPR émulés.)* | DevTools & Ecosystem |
| #186 | **Capture de console JS filtrée en panneau latéral léger** : voir erreurs/warnings sans ouvrir tout le DevTools Chromium. | DevTools & Ecosystem |
| #187 | **Détecteur de flux OpenAPI / Sitemap / `robots.txt` / `llms.txt`** — `✅ Livré v11.0` : `detect_openapi_spec` / `parse_robots_txt` / `parse_sitemap_xml` / `parse_llms_txt` (`bb76a7f`, `xeno_protocols_v11.py`) *(portée d'origine : raccourci rapide dans la barre d'outils pour les développeurs et chercheurs.)* | DevTools & Ecosystem |
| #188 | **Formatteur / validateur XML, JWT, JSON et Base64 hors-ligne (`dev_tool_transform`) — `✅ Livré v8.2`** : modes `jwt_decode`, `base64_encode`/`decode`, `xml_pretty` (anti-XXE) et `json_pretty` livrés dans `696f2ad` (`xeno_smart_ux.py`) + modale `Ctrl+K` (`host-integrator-v82`). *(YAML non inclus.)* | DevTools & Ecosystem |
| #189 | **Émulateur de latence / mode offline simulé par onglet** : tester le comportement des apps locales sans couper le réseau global. | DevTools & Ecosystem |
| #190 | **CLI de contrôle à distance (`xeno-cli`)** — `✅ Livré v11.0` : `tools/xeno_cli.py` (`bb76a7f`, sous-commandes `health`, `navigate`, `tabs`, `search`, `export-docs`, `offline-render`, `doctor`) *(portée d'origine : ouvrir/lister/rechercher/capturer des onglets depuis PowerShell/Bash via le Named Pipe IPC existant.)* | DevTools & Ecosystem |
| #191 | **Marketplace local signé de userscripts & modules `mod_*.py`** : registre JSON vérifié SHA-256/signature avec mise à jour en 1 clic. | DevTools & Ecosystem |
| #192 | **Sandbox WASM/subprocess pour plugins communautaires** : isolation mémoire/système de fichiers pour exécuter des modules tiers sans risque. | DevTools & Ecosystem |
| #193 | **Sync P2P LAN directe chiffrée (appareil à appareil)** : appairage QR Code + transfert `XSYNC2` direct sur le réseau local sans serveur tiers. | DevTools & Ecosystem |
| #194 | **Pont d'import complet depuis Firefox / Brave / Arc / Vivaldi** — `✅ Livré v11.0` : `import_external_browser_bookmarks` (`25178a4`, `xeno_workspace_ux_v11.py`, favoris JSON/Netscape HTML Firefox/Chrome/Brave/Edge/Vivaldi ; pas d'historique/cookies/onglets) *(portée d'origine : migration favoris, historique, cookies non chiffrés et onglets ouverts.)* | DevTools & Ecosystem |
| #195 | **Gestionnaire de clés Passkeys / WebAuthn local ou pont Windows Hello** : support renforcé des logins modernes sans mot de passe. | DevTools & Ecosystem |
| #196 | **Intégration Native Messaging bidirectionnelle** : dialoguer avec des utilitaires desktop locaux (Bitwarden CLI, KeePassXC, yt-dlp). | DevTools & Ecosystem |
| #197 | **Partage d'onglet vers téléphone via service éphémère chiffré E2E** : canal optionnel auto-expirant sans compte obligatoire. | DevTools & Ecosystem |
| #198 | **Tableau de bord « Impact Vie Privée & Énergie »** — `✅ Livré v11.0` : `compute_privacy_energy_dashboard` (`25178a4`, `xeno_workspace_ux_v11.py`) *(portée d'origine : métriques mensuelles locales (octets économisés par `xl-shield`, trackers bloqués, RAM économisée par Auto-Sleep).)* | DevTools & Ecosystem |
| #199 | **Export de session reproductible anonymisé (`.zip`) — `✅ Livré v8.2`** : `export_diagnostics_zip` (`696f2ad`, `xeno_diagnostics_export.py`) génère `summary.json`, `logs_redacted.txt` et `manifest.txt` SHA-256. | DevTools & Ecosystem |
| #200 | **SDK de documentation & tests Fuzz/CI pour auteurs de modules `mod_*.py`** : gabarit officiel, linter de sécurité et suite pytest prête à l'emploi. | DevTools & Ecosystem |

---

## 4. Matrice d'Exécution Swarm v8.0

Mapping exact des items `✅ Livré v8.0` entre la **Wave 1** (mergée sur `main`) et la **Wave 2** (`host-integrator` & `docs-release`).

| Agent Swarm | Vague | Commit / Statut | `#IDs` livrés | Livrables clés |
|---|---|---|---|---|
| **`auditor`** *(base)* | Wave 1 | `2e1938f` (mergé) | Audit `#1`–`#200` | Baseline mesurée `v7.2.0`, dette honnête, Top 100 Must-Have + Top 100 Nice-to-Have |
| **`xl-engine`** | Wave 1 | `f1490a4` (mergé) | `#41`–`#51`, `#58`, `#59` | Font 8×8 `xl_paint_text`, bordures/arrondis, CSS `var()`/`rgb()`/`rgba()`/`em`/`rem`/shorthand/`style="..."`/`<style>`, `display: flex`, `border-box`, `min/max-width`, harness P6 (`ALL_PAGES_OK`), GCC vs FTLC (`sink=29737411`) |
| **`privacy-power`** | Wave 1 | `6ea853c` (mergé) | `#61`–`#68` + backends `#2`–`#5`, `#7`–`#11`, `#14`–`#16`, `#19`, `#20`, `#181` | Adblock v2 EasyList, Vault v2 RFC 6238 TOTP/audit/CSV, Tor `ControlPort` live client, `Sec-GPC: 1`, `strip_tracking_params`, `xeno_power_features.py` (`66 passed`) |
| **`rust-shell`** | Wave 1 | `bdab918` (mergé) | `#21`–`#38` | Parité daily-driver `xeno-shell.exe` (`604 KB`, 0 crate externe, `24/24 cargo test`) : InPrivate, `ProcessFailed`, Downloads, Split-View, NTP, Tab Groups, Auto-Sleep C99 `xl_xvm_pick_victim`, modales `Ctrl+H/J/,//`, userscripts, zoom, audio `[♪]` |
| **`host-integrator`** | Wave 2 | En cours (parallèle) | `#1`, `#6`, `#9`, `#13` + câblage UI de `#2`–`#5`, `#7`, `#8`, `#10`, `#11`, `#14`–`#16`, `#61`–`#64`, `#66`–`#68` (+ `#181`) | Connexion des modules Wave 1 et contrôles UX dans `xeno_native_host.py`, `xeno-browser.spec`, `.shift-left.json`, `tests/test_v8_integration.py` |
| **`docs-release`** | Wave 2 | Release `v8.0.0` | `#100` | Bump `v8.0.0` (`pyproject.toml`, `xeno_updater.py`, `tools/xeno_installer.iss`), sync `docs/XL_ENGINE_PLAN.md`, `docs/MASTER_AUDIT_TOP200_v8.md`, `README.md` |

> **Rappel de discipline (`v11.0.0`)** : **`1/100`** Must-Have (`#70` Authenticode externe, issue `#7`) et **`50/100`** Nice-to-Have (`#101`, `#103`–`#105`, `#110`, `#113`–`#121`, `#123`, `#128`, `#140`, `#142`, `#144`–`#146`, `#148`, `#150`, `#152`–`#154`, `#156`, `#157`, `#162`, `#164`, `#165`, `#167`–`#169`, `#171`–`#174`, `#177`, `#178`, `#180`, `#186`, `#189`, `#191`–`#193`, `#195`–`#197`, `#200`) restent honnêtement en `☐ Backlog`. Voir [CARTOGRAPHY_v11.md](CARTOGRAPHY_v11.md).

### Delta Swarm `v8.2.0` (additions sur `#1`–`#200`)

| Agent Swarm | Commit / Statut | `#IDs` livrés (`#1`–`#200`) | Livrables clés |
|---|---|---|---|
| **`sqlite-sync-sec`** | `696f2ad` (mergé) | `#75`, `#77`, `#78`, `#80`, `#85`, `#94` + `#149`, `#159`, `#188`, `#199` | `xeno_sqlite_store.py` (WAL+FTS5+DSL), `xeno_sync_v3.py` (LWW/tombstones `XSYNC2`), `xeno_diagnostics_export.py` (`.zip` anonymisé), `tools/gen_pkg_manifests.py` (`winget`/`Scoop`), `xeno_userscripts.py` `@grant`, checksums streaming SHA-256/512, `tables_to_csv`, `extract_code_snippets`, `dev_tool_transform` (`72 passed`) |
| **`rust-shell-v82`** | `2653c6d` (mergé) | `#40` | `PermissionRequested` persistant (`permissions.tsv` `.bak`) dans `xeno-shell.exe` (`780 KB`, 0 crate, `58/58 cargo test`, `--smoke-webview2` OK) |
| **`xl-engine-v82`** | `2c4a0a2` (mergé) | `#52`–`#56` + `#107`, `#108` | `overflow: hidden` clip stack, `position: relative/absolute`, `z-index`, `<table>` grid, `<img>` + `alt`, `xl_css_match_pseudo`, `xl_css_filter_media` (`ALL_PAGES_OK`, `sink=4245073136`) |
| **`host-integrator-v82`** | `v8.2.0` (mergé) | `#12`, `#17`, `#18`, `#74` + câblage UI `#75`, `#77`, `#80`/`#199`, `#85`, `#188` | Étagère téléchargements, badge zoom omnibox, CRUD workspaces, `DOH_PRESETS`, `Ctrl+J` SHA-256, `Ctrl+H` FTS5, `Ctrl+Shift+Y` Sync v3, `Ctrl+K` Dev Tools & export `.zip` |
| **`docs-release-v82`** | `v8.2.0` (mergé) | Sync release `v8.2.0` | Bump `8.2.0` / `v8.2.0`, sync docs |

### Delta Swarm `v9.0.0` (additions sur `#1`–`#200`)

| Agent Swarm | Commit / Statut | `#IDs` livrés (`#1`–`#200`) | Livrables clés |
|---|---|---|---|
| **`release-ci-decomposer`** | `05b98e7` (mergé) | `#81` (partiel), `#92` | `release-binaries.yml` (`build-macos` non bloquant `continue-on-error: true`, `timeout-minutes: 15`, `gen_pkg_manifests.py`), `xeno_host_dialogs.py` (815 L, 13 helpers + 5 formateurs v9), `tools/verify_gui_v9.py` (DPI 100–200 %, `gui_delta=0`, `user_delta=0`, `13 passed`) |
| **`privacy-v9`** | `1ee3c56` (mergé) | `#69`, `#71`, `#93`, `#95` | `xeno_privacy_v9.py` (storage inspect/purge, TLS inspector), `xeno_updater.py` (`v9.0.0`, `XDLT1` delta patcher), `tools/build_linux_pkg.py` (`.deb`/`AppDir`), `13 passed` |
| **`rust-shell-v9`** | `a317cea` (mergé) | `#39` | `xeno-shell.exe` **`837 KB` (`857 088 B`)**, 0 crate, **`71/71 cargo test`**, `clippy -D warnings` 0 warning, `ICoreWebView2_15` favicons (pastille 14×14/monogramme), `--doctor`, `--smoke-gui` PASS |
| **`xl-engine-v9`** | `6a0fc63` (mergé) | `#57`, `#60` + `#102`, `#111` | `xeno_offline_reader.py` P4, `xl_layout_paint_dirty`, `xl_paint_text_aa`, `xl_paint_box_shadow`, 24 kernels GCC 15.2 vs FTLC `0.4.28` (`sink=4245305704`), `15 passed` |
| **`host-integrator-v9`** | En cours (parallèle) | Câblage UI `#57`, `#69`, `#71`, `#81` | Câblage `Ctrl+Alt+R`, storage/TLS Site Info, `xeno_host_dialogs`, `xeno-browser.spec`, `tests/test_v9_integration.py` |
| **`docs-release-v9`** | Release `v9.0.0` | Sync release `v9.0.0` | Bump `9.0.0` / `v9.0.0` (`pyproject.toml`, `tools/xeno_installer.iss`, `README.md`), sync `docs/XL_ENGINE_PLAN.md`, `docs/MASTER_AUDIT_TOP200_v8.md`, `docs/MASTER_AUDIT_TOP200_INEDITS_v8.1.md` |

### Delta Swarm `v10.0.0` (additions sur `#1`–`#200`)

| Agent Swarm | Commit / Statut | `#IDs` livrés (`#1`–`#200`) | Livrables clés |
|---|---|---|---|
| **`ci-bench-qa-v10`** | `83c46e1` (mergé) | `#76` (formateurs CSP), `#99` | `tools/check_ci_budgets.py`, `.github/workflows/ci.yml` (parité sink GCC/FTLC + planchers + budget `xeno-shell.exe <= 960 000 B`), `xeno_host_dialogs.py` (CSP stricte + 6 formateurs v10), `tests/test_v10_ci_budgets_and_golden.py` (`28 passed`, `CI_YAML_OK`) |
| **`privacy-ux-v10`** | `694bb24` (mergé) | `#76`, `#86`, `#98` | `xeno_ux_v10.py` (`STRICT_INTERNAL_CSP`/`inject_strict_csp`, `AsyncPreviewFaviconPool`, `ProfileManager`), `42 passed`, `ruff`/`mypy` Win+Linux 0 erreur |
| **`reliability-v10`** | `e2416cc` (mergé) | `#72`*, `#73`*, `#79`, `#83`, `#84`, `#87`, `#90`, `#91`, `#96`, `#97` | `xeno_telemetry_v10.py`, `xvm_mmap_vault.py` (`get_view` zero-copy), `xeno_security_audit.py` (`PhishingAllowlistStore`), `xeno_network_profile.py` (`TorLifecycleManager`*, `OBFS4_PRESET`/`SNOWFLAKE_PRESET`*), `mcp_server.py` (20 outils, `SELF-CHECK OK`), `53 passed, 4 skipped` |
| **`rust-shell-v10`** | `7b08e7b` (mergé) | `#82`, `#88`, `#89` (+ métriques `#83`/`#84`) | `xeno-shell.exe` **`871 KB` (`891 904 B`)**, 0 crate externe, **`84/84 cargo test`**, `clippy -D warnings` 0 warning, `invalidate_tab_rect`, `SPI_GETHIGHCONTRAST`/`ThemePalette`, `WM_DPICHANGED` DPI v2, `--doctor` (`rss_kb=5348`, `startup_ms=0.13`), `--smoke-gui`, `--jumplist` |
| **`host-integrator-v10`** | En cours (parallèle) | Câblage UI Wave 1 + `v10.0.0` | Intégration `xeno_telemetry_v10.py`, `xeno_ux_v10.py`, wrappers CSP externes, `_update_single_tab_ui`, UIA/DPI/`WM_QUERYENDSESSION`, `xeno-browser.spec`, `.shift-left.json`, `tests/test_parity_contract.py` & `tests/test_v10_integration.py` |
| **`docs-release-v10`** | Release `v10.0.0` | Sync release `v10.0.0` | Bump `10.0.0` / `v10.0.0` (`pyproject.toml`, `tools/xeno_installer.iss`, `README.md`), sync `docs/MASTER_AUDIT_TOP200_v8.md` (`99/100` Must + `9/100` Nice) & `docs/MASTER_AUDIT_TOP200_INEDITS_v8.1.md` (`100/100` Must + `0/100` Nice) |

### Delta Swarm `v11.0.0` (additions sur `#1`–`#200`)

| Agent Swarm | Commit / Statut | `#IDs` livrés (`#1`–`#200`) | Livrables clés |
|---|---|---|---|
| **`workspace-ux-v11`** | `25178a4` (mergé) | `#122`, `#124`–`#127`, `#129`–`#139`, `#141`, `#143`, `#147`, `#151`, `#155`, `#158`, `#160`, `#161`, `#166`, `#170`, `#175`, `#176`, `#194`, `#198` (**30**) | `xeno_workspace_ux_v11.py` (43 exports, CSP stricte, AZERTY AltGr-safe), CSP directe dans `xeno_power_features.py` (`35 passed`) |
| **`protocols-crypto-v11`** | `bb76a7f` (mergé) | `#182`–`#185`, `#187`, `#190` (**6**) | `xeno_protocols_v11.py` (35 exports), `tools/xeno_cli.py`, `McpHttpSseServer` (`64 passed`) |
| **`rust-shell-v11`** | `a293f24` (mergé) | `#163`, `#179` (**2**) + impl. Rust `#132`/`#133`/`#138`/`#161`/`#170` | `xeno-shell.exe` **`880 KB` (`901 120 B`)**, `0` crate externe, **`106/106 cargo test`**, `clippy -D warnings` clean, `--doctor`/`--smoke-gui`/`--jumplist` PASS |
| **`xl-engine-v11`** | `9034bb3` (mergé) | `#106`, `#109`, `#112` (**3**) | 31 kernels zéro-`-lm`, GCC/FTLC/UBSan **`ALL_KERNELS_OK\|sink=4245438238`**, 7 DLLs `<= 300 000 B`, `28 passed` |
| **`docs-cartography-v11`** | Release `v11.0.0` | Sync release `v11.0.0` | `docs/CARTOGRAPHY_v11.md`, bump `11.0.0` (`pyproject.toml`, `tools/xeno_installer.iss`, `README.md`), sync `XL_ENGINE_PLAN.md` & Top-400 (`99/100` Must + `50/100` Nice) |
