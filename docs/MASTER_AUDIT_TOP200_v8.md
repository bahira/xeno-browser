# XENO-Browser v8.0 — Audit Master & Roadmap Top 200 (`#1`–`#200`)

> **Base auditée** : commit `781e601` (`v7.2.0`), branche `main`, audit exécuté le `2027-01-02`.
> **Périmètre vérifié** : `xeno_native_host.py`, `xeno_browser.py`, modules `xeno_*.py`, `kernels/`, `native_host_rs/`, `tools/`, `benchmarks/`, `tests/`, `docs/`, `.github/workflows/`.
> **Hors périmètre** : `test-macos` (planifié uniquement sur `workflow_dispatch` / `schedule` depuis `d899e61` pour éviter les timeouts de file d'attente `macos-latest`).
> **Convention de statut** : `🔄 v8.0 Swarm` = brique en cours de développement dans la Wave 1 ou d'intégration Wave 2 du swarm v8.0 ; `☐ Backlog` = non démarré dans ce cycle.

---

## 1. Audit Exécutif d'Architecture (`v7.2.0`)

### 1.1 Inventaire mesuré du dépôt

- **Suite de tests (baseline vérifiée le `2027-01-02`)** :
  - **Python (`pytest`)** : **`182 passed`** sur **23 fichiers** de tests (`tests/test_*.py`).
  - **Rust (`cargo test`)** : **`11 passed`** dans `native_host_rs/`.
- **CI/CD (`.github/workflows/`)** :
  - `ci.yml` : **Windows**, **Linux**, **Rust + WebView2 shell (`test-rust-shell`)** et **FTLC différentiel (`bench-ftlc-linux`)** **verts** (job `test-macos` volontairement limité à nightly/dispatch).
  - `release-binaries.yml` : `preflight`, `build-binary` (PyInstaller via `xeno-browser.spec`), `publish-release` (avec étape `signtool` conditionnelle en attente de certificat).
  - `shift-left.yml` : porte qualité PR/push.
- **7 kernels C99 natifs (`kernels/`, compilés `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes`)** :
  - Packagés dans `xeno-browser.spec` : `xl_browser.dll`, `xl_html_shield.dll`, `xeno_media.dll`, `xl_dom.dll`, `xl_paint.dll`, `xl_css.dll`, `xl_layout.dll`.
  - Contrat unifié : `kernels/xeno_kernels.h` (216 lignes, 4 771 B).
- **Shell natif Rust `xeno-shell.exe` (`native_host_rs/`)** :
  - **`~566 KB`** en build release (`opt-level = "z"`, `lto = true`, `codegen-units = 1`, `strip = true`, `panic = "abort"`), **0 crate externe** (`[dependencies]` vide dans `Cargo.toml`).
  - Pont COM Edge WebView2 en C99 pur (`native_host_rs/c_src/wv2_bridge.c`, 830 lignes).
- **Hôte desktop PyInstaller** :
  - Spec canonique `xeno-browser.spec` embarquant les **7 DLL C99**, Pillow, `pypdf`, les assets et `modules/*.py` (`mod_arxiv_companion.py`, `mod_reading_time.py`, `mod_url_cleaner.py`).

### 1.2 Tailles de fichiers et nombres de lignes exacts (mesurés)

| Sous-système | Fichier | Lignes | Octets | Rôle réel dans `v7.2.0` |
|---|---|---:|---:|---|
| Hôte natif (Py/WinForms) | `xeno_native_host.py` | **7 334** | 309 344 | Monolithe UI, tabs, WebView2, dialogues, shortcuts, sync |
| Lane serveur / Reader | `xeno_browser.py` | **3 389** | 155 490 | Serveur HTTP local, Media Theater, Podcast, API MCP |
| Shell Rust (Win32) | `native_host_rs/src/win32_shell.rs` | **2 312** | 87 220 | Shell Win32 Obsidian + onglets + omnibox + Ctrl+K |
| Codec média C99 | `kernels/xeno_media_codec.c` | **1 047** | 39 329 | `tANS-11` 5-lane (`XMG2`, `XAUD`, `XBIN`, `XMVP`, bipred) |
| Layout C99 (P2) | `kernels/xl_layout.c` | **863** | 32 241 | Block/inline, margin collapsing, `xl_layout_paint_doc` |
| Pont COM WebView2 | `native_host_rs/c_src/wv2_bridge.c` | **830** | 25 576 | Interface COM pure C99 vers Edge WebView2 |
| DOM C99 (P0) | `kernels/xl_dom.c` | **730** | 28 125 | HTML→DOM, entités HTML4 (`html_entities.inc`), foster parenting |
| CSS C99 (P1) | `kernels/xl_css.c` | **685** | 21 681 | Parseur CSS, spécificité, cascade `!important` |
| Anti-phishing GSUB | `xeno_gsub_shield.py` | **606** | 26 289 | Classifieur OpenType GSUB (opt-in) |
| Profils réseau / Tor | `xeno_network_profile.py` | **578** | 24 090 | `NetworkProfile`, `torrc`, détection WARP, kill-switch |
| Icônes vectorielles | `xeno_icons.py` | **445** | 18 043 | Générateur d'icônes Pillow embarquées |
| Tabs Rust | `native_host_rs/src/tabs.rs` | **441** | 14 397 | Modèle d'onglets `xeno-shell` |
| Serveur MCP stdio | `mcp_server.py` | **428** | 19 524 | 7 outils JSON-RPC 2.0 (`xeno_health`, `navigate`, `search`…) |
| Arène XVM | `xvm_arena.py` | **418** | 17 140 | Fenêtre RAM 2 MiB + recherche sémantique `XPv4` |
| FFI Rust ↔ C99 | `native_host_rs/src/kernels.rs` | **415** | 11 941 | Liaisons statiques (note : `xl_xvm_pick_victim` pas encore lié) |
| Coffre mots de passe | `xeno_password_vault.py` | **397** | 15 766 | DPAPI Windows + fallback PBKDF2/CTR/HMAC POSIX |
| Store Rust | `native_host_rs/src/store.rs` | **395** | 13 559 | Persistance TSV atomique (favoris, historique, session, zoom) |
| Préférences | `prefs_store.py` | **392** | 15 882 | Profils isolés, favoris, règles `Always-Live` |
| HTML/URL Shield C99 | `kernels/xl_html_shield.c` | **385** | 14 187 | Stripper mono-passe HTML + `xl_url_is_blocked` |
| Médias Python | `xeno_media.py` | **372** | 18 126 | Bridge `xeno_media.dll` |
| Daily-driver JSON | `xeno_daily_driver.py` | **357** | 14 605 | Settings, history (cap 5000), permissions, downloads (cap 500) |
| PDF Shield | `xeno_pdf_shield.py` | **355** | 12 531 | Lecture / assainissement PDF via `pypdf` |
| Auto-updater | `xeno_updater.py` | **309** | 12 179 | `CURRENT_VERSION = "v7.2.0"`, vérif SHA-256 fail-closed |
| Single-instance IPC | `xeno_single_instance.py` | **263** | 10 584 | Named Pipe Win32 (`PIPE_REJECT_REMOTE_CLIENTS`) |
| Sync E2EE | `xeno_v5_utils.py` | **260** | 10 592 | Bundles `XSYNC2` (600k PBKDF2) / lecture `XSYNC1` |
| Vault mmap | `xvm_mmap_vault.py` | **255** | 10 141 | Coffre disque `mmap` + vérif SHA-256 |
| Session recorder | `session_recorder.py` | **252** | 8 663 | Journalisation de sessions |
| CLI XL-Engine | `tools/xeno_xl_cli.c` | **226** | 7 805 | CLI statique GCC/FTLC (`dom`, `css`, `shield`, `render`) |
| Bench C99 | `benchmarks/bench_kernels_c99.c` | **225** | 8 357 | Harness déterministe GCC vs FTLC `0.4.28` |
| Adblock | `xeno_adblock.py` | **222** | 6 866 | Liste de tokens statique + regex path (sans EasyList) |
| Helpers onglets | `xeno_tabs_state.py` | **221** | 7 971 | Réconciliation diff, width-lock, `TAB_GROUP_COLORS` plats |
| Entrypoint Rust | `native_host_rs/src/main.rs` | **219** | 8 545 | Boot + `--self-check` |
| Wrapper WebView2 Rust | `native_host_rs/src/webview2.rs` | **208** | 5 867 | FFI `xw2_*` sans InPrivate/ProcessFailed/Downloads |
| Userscripts | `xeno_userscripts.py` | **206** | 7 587 | Store JSON `@match` + wrap IIFE (cap 128 KB) |
| Modules | `xeno_modules.py` | **200** | 8 352 | Plugins `mod_*.py` hot-toggleables |
| Paint C99 (P3) | `kernels/xl_paint.c` | **139** | 5 308 | Boîtes RGBA8 uniquement (zéro texte, zéro bordure/rayon) |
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
| #1 | **Groupes d'onglets repliables (Collapsible Tab Groups)** : pastille d'en-tête cliquable (nom + compteur + couleur), repli/dépli, drag inter-groupes et persistance session. | Partiel : `xeno_tabs_state.py` ne fournit que des tags plats `TAB_GROUP_COLORS` + préfixe `[group]` dans `xeno_native_host.py`. | ☐ Backlog |
| #2 | **Dossiers & gestionnaire de favoris (Bookmark Folder Tree)** : arborescence hiérarchique, déplacement/recherche, migration depuis les favoris plats existants (`BookmarkFolderTree`). | Manquant : favoris stockés à plat sans dossiers ni gestionnaire dédié. | 🔄 v8.0 Swarm |
| #3 | **Liste de lecture (Reading List)** : sauvegarde d'articles (`url`, `title`, `excerpt`, `tags`, `read`, `created_at`), filtrage lu/non-lu, intégration Reader (`ReadingListStore`). | Manquant : aucune occurrence de `reading_list` dans l'hôte natif. | 🔄 v8.0 Swarm |
| #4 | **Search Bangs personnalisés** : 13 bangs par défaut (`!gh`, `!w`, `!yt`, `!mdn`, `!so`, `!ddg`, `!g`, `!py`, `!rs`, `!npm`, `!cr`, `!arxiv`, `!maps`) + bangs utilisateur (`SearchBangsEngine`). | Manquant dans `xeno_native_host.py` (seules 2 mentions isolées dans `xeno_browser.py`). | 🔄 v8.0 Swarm |
| #5 | **Nouvel onglet Obsidian Speed Dial (`xeno://newtab`)** : page autonome sans ressource externe avec tuiles favoris, stats locales et onglets récents, `html.escape` strict (`build_speed_dial_ntp_html`). | Manquant : pas de NTP Speed Dial Obsidian dédiée. | 🔄 v8.0 Swarm |
| #6 | **Outil de capture d'écran (Screenshot Tool)** : capture viewport visible ou pleine page via CDP/WebView2 `CapturePreview` + sauvegarde PNG/XMG2 et copie presse-papiers. | Manquant : 0 occurrence de `screenshot` dans `xeno_native_host.py`. | ☐ Backlog |
| #7 | **Popover Site Info (cadenas omnibox)** : panneau consolidé origine, TLS, cookies/permissions, compteur bloqué, zoom, état force-dark et trackers nettoyés (`build_site_info_summary`). | Partiel : l'omnibox n'affiche qu'une icône de sécurité statique (`_update_lock`) sans popover d'actions. | 🔄 v8.0 Swarm |
| #8 | **Force Dark par site (Dark Reader natif)** : feuille CSS Obsidian préservant `img`/`video`/`canvas`/`svg` + toggle mémorisé par origine (`build_force_dark_css`, `build_force_dark_toggle_js`). | Manquant : 0 occurrence de `force_dark` dans l'hôte natif. | 🔄 v8.0 Swarm |
| #9 | **Gestionnaire de tâches des onglets (`Shift+Esc`)** : liste en direct des onglets, PID renderer WebView2, état actif/endormi, audio et mémoire estimée (`estimate_tab_memory_mb`) + kill/sleep ciblé. | Manquant : 0 occurrence de `Shift+Esc` dans `xeno_native_host.py`. | ☐ Backlog |
| #10 | **Détecteur d'onglets en double & groupement par domaine** : détection des URLs normalisées dupliquées, fermeture en 1 clic et tri/regroupement auto (`find_duplicate_tabs`, `group_tabs_by_domain`). | Manquant : aucune UI ni helper dédié (1 seule mention texte de `duplicate` dans `xeno_native_host.py`). | 🔄 v8.0 Swarm |
| #11 | **Hub de contrôle média global** : vue centralisée de tous les onglets lisant de l'audio/vidéo (`list_audio_tabs`) avec mute/focus/PiP instantané. | Partiel : badge `🔊`/`🔇` par onglet seulement, pas de hub central. | 🔄 v8.0 Swarm |
| #12 | **Étagère / toast de téléchargements** : notification transitoire en bas de fenêtre avec barre de progression, ouverture rapide et bouton d'accès à `Ctrl+J`. | Partiel : dialogue modal `Ctrl+J` existant dans `xeno_native_host.py`, mais pas d'étagère/toast non bloquant. | ☐ Backlog |
| #13 | **Paste-and-Go / Paste-and-Search** : entrée menu contextuel omnibox (et raccourci) qui colle le presse-papiers et lance immédiatement la navigation ou recherche. | Manquant : non implémenté dans la barre d'adresse native. | ☐ Backlog |
| #14 | **Snapshots de session nommés** : sauvegarder, lister, restaurer et supprimer des collections d'onglets nommées par workspace (`SessionSnapshotStore`). | Partiel : seule la session automatique courante (`session_tabs.json`) est sauvegardée. | 🔄 v8.0 Swarm |
| #15 | **Notes Scratchpad par onglet / domaine** : bloc-notes Markdown persistant indexé par origine normalisée + scratchpad global (`DomainNotesStore`). | Manquant : aucune occurrence de `scratchpad` dans `xeno_native_host.py`. | 🔄 v8.0 Swarm |
| #16 | **Aide-mémoire raccourcis clavier (`Ctrl+/`)** : catalogue complet catégorisé (`SHORTCUTS_CATALOG`) affiché dans une modale sombre filtrable. | Manquant : 0 occurrence de `Ctrl+/` dans `xeno_native_host.py`. | 🔄 v8.0 Swarm |
| #17 | **Workspaces personnalisés (CRUD & icônes)** : création/renommage/suppression, choix d'icône/couleur d'accent et profil réseau dédié depuis l'UI. | Partiel : workspaces présents, mais peu personnalisables sans édition JSON. | ☐ Backlog |
| #18 | **Indicateur de zoom persistant dans l'omnibox** : badge cliquable (`110%`, `90%`) visible uniquement si ≠ `100%`, avec boutons `−`/`+`/`Reset`. | Partiel : raccourcis `Ctrl+±/0` et persistance par site existent, sans badge omnibox permanent. | ☐ Backlog |
| #19 | **Détecteur & lecteur RSS/Atom local** : détection `<link rel="alternate" type="application/rss+xml">`, parseur borné anti-XXE (`parse_feed_xml`) et vue lecture propre. | Manquant : 0 occurrence `rss`/`feed` dans `xeno_native_host.py`. | 🔄 v8.0 Swarm |
| #20 | **Pretty-viewer JSON / Markdown intégré** : détection MIME `application/json` / `text/markdown`, rendu HTML sombre sûr (`format_json_or_markdown_html`, `html.escape`). | Manquant : affichage brut navigateur pour les fichiers/réponses JSON ou `.md`. | 🔄 v8.0 Swarm |

### Pilier B — Rust `xeno-shell.exe` Daily-Driver Parity (`#21`–`#40`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #21 | **Onglets InPrivate (`Ctrl+Shift+N`)** : `xw2_create_tab_ex` via `ICoreWebView2Environment10::CreateCoreWebView2ControllerOptions` + `put_IsInPrivateModeEnabled(TRUE)`, badge `[P]`, exclus de l'historique et de la session. | Manquant dans `native_host_rs/c_src/wv2_bridge.c` et `src/webview2.rs`. | 🔄 v8.0 Swarm |
| #22 | **Récupération `ProcessFailed` anti-boucle** : callback COM `xw2_process_failed_cb` déclenchant auto-reload borné (max 3 reloads / 30 s) via `should_auto_reload_crash`. | Manquant dans `native_host_rs/` (seul `xeno_native_host.py` gère `ProcessFailed`). | 🔄 v8.0 Swarm |
| #23 | **Capture `DownloadStarting` & modale `Ctrl+J`** : callback `xw2_download_cb` enregistrant URI et chemin cible dans `store.rs` + liste et purge dans `win32_shell.rs`. | Manquant dans `native_host_rs/`. | 🔄 v8.0 Swarm |
| #24 | **Split-View natif double panneau (`Ctrl+\`)** : second volet WebView2 côte à côte avec séparateur Obsidian/Brass 4 px et bascule propre. | Manquant dans `native_host_rs/src/win32_shell.rs`. | 🔄 v8.0 Swarm |
| #25 | **Barre d'URL au survol (hover status bar)** : bandeau sombre compact en bas à gauche affichant l'URL survolée ou les notices transitoires. | Manquant dans `win32_shell.rs`. | 🔄 v8.0 Swarm |
| #26 | **Autocomplétion omnibox (historique + favoris)** : liste déroulante sous l'omnibox pilotée au clavier (`↑`/`↓`/`Entrée`/`Échap`) + bangs `!gh`/`!w`/`!yt`/`!mdn`/`!so`/`!ddg`. | Manquant dans `win32_shell.rs`. | 🔄 v8.0 Swarm |
| #27 | **Impression native (`Ctrl+P`)** : `xw2_tab_print` via `ICoreWebView2_16::ShowPrintUI` avec fallback JS `window.print()`. | Manquant dans `wv2_bridge.c` et `webview2.rs`. | 🔄 v8.0 Swarm |
| #28 | **Toggle Force Dark par onglet/origine (`Ctrl+Shift+D`)** : injection/retrait `<style id="__xeno_dark">` et persistance `force_dark_origins` dans `store.rs`. | Manquant dans `native_host_rs/`. | 🔄 v8.0 Swarm |
| #29 | **NTP Speed Dial `xeno://newtab` dans Rust** : `xw2_tab_navigate_html` (`NavigateToString`) rendant les favoris du workspace et stats locales (HTML échappé). | Manquant dans `native_host_rs/`. | 🔄 v8.0 Swarm |
| #30 | **Auto-Sleep d'onglets via C99 `xl_xvm_pick_victim`** : lier `xl_xvm_pick_victim` dans `src/kernels.rs` pour endormir automatiquement les onglets inactifs (hors actif/épinglé/audio). | Manquant : `kernels.rs` ne déclare pas encore `xl_xvm_pick_victim` malgré sa présence dans `xl_browser_runtime.c`. | 🔄 v8.0 Swarm |
| #31 | **Groupes d'onglets 5 couleurs dans `xeno-shell`** : `group_id` (`Brass`, `Cyan`, `Emerald`, `Rose`, `Violet`), menu contextuel et liseré supérieur coloré sur chaque onglet groupé. | Manquant dans `tabs.rs` et `win32_shell.rs`. | 🔄 v8.0 Swarm |
| #32 | **Modale Historique (`Ctrl+H`)** : champ de recherche `EDIT` + `LISTBOX` + boutons Ouvrir/Purger alimentés par `store.rs`. | Manquant dans `win32_shell.rs`. | 🔄 v8.0 Swarm |
| #33 | **Modale Paramètres (`Ctrl+,`)** : configuration `search_engine`, `homepage` et `auto_sleep_minutes` persistée atomiquement. | Manquant dans `win32_shell.rs`. | 🔄 v8.0 Swarm |
| #34 | **Modale Aide raccourcis (`Ctrl+/`)** : aide-mémoire Obsidian des raccourcis `xeno-shell`. | Manquant dans `win32_shell.rs`. | 🔄 v8.0 Swarm |
| #35 | **Injection userscripts (`<profile>/userscripts/*.user.js`)** : chargement borné (128 KB) et injection IIFE `try/catch` sur navigation terminée. | Manquant dans `native_host_rs/` (existant uniquement côté Python via `xeno_userscripts.py`). | 🔄 v8.0 Swarm |
| #36 | **État visuel Back/Forward (`xw2_tab_nav_state`)** : synchronisation des boutons `←`/`→` avec `can_go_back` et `can_go_forward` réels. | Manquant : les boutons Back/Forward n'exposent pas leur état actif/inactif. | 🔄 v8.0 Swarm |
| #37 | **Persistance du zoom par site (`Ctrl+±/0`)** : lecture/écriture effective de la map zoom par origine dans `store.rs` lors des navigations. | Partiel : `store.rs` contient l'ébauche `origin_key`/zoom, non câblée complètement aux événements tab. | 🔄 v8.0 Swarm |
| #38 | **Indicateur audio `[♪]` & mute contextuel** : `xw2_tab_is_playing_audio` via `ICoreWebView2_8::get_IsDocumentPlayingAudio` + badge `[♪]` et menu Couper le son. | Partiel : `xw2_tab_set_muted` existe, mais aucune détection de lecture audio active. | 🔄 v8.0 Swarm |
| #39 | **Favicons natifs dans la barre d'onglets Rust** : récupération via `ICoreWebView2_15::get_FaviconUri` + cache LRU disque/mémoire GDI sécurisé (cap taille/pixels). | Manquant dans `native_host_rs/`. | ☐ Backlog |
| #40 | **Handler `PermissionRequested` persistant en Rust** : interception caméra/micro/géoloc/notifications/clipboard avec prompt natif et persistance allow/block par origine dans `store.rs`. | Manquant dans `wv2_bridge.c` et `store.rs`. | ☐ Backlog |

### Pilier C — XL-Engine C99 Rendering Core P0–P6 (`#41`–`#60`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #41 | **Rasteriseur texte bitmap C99 (`xl_font.h` + `xl_paint_text`)** : police 8×8 ASCII 32..126 (`xl_font8x8[95][8]`), scale `[1,8]`, clipping framebuffer et alpha-blend via `xp_div255`. | Manquant : `kernels/xl_paint.c` ne dessine que des rectangles unis (`xl_paint_boxes`). | 🔄 v8.0 Swarm |
| #42 | **Bordures & rectangles arrondis C99** : `xl_paint_border` et `xl_paint_rounded_rect` (distance au carré sans `sqrt`) dans `xl_paint.c` / `xeno_kernels.h`. | Manquant dans `kernels/xl_paint.c`. | 🔄 v8.0 Swarm |
| #43 | **CSS custom properties (`var(--name, fallback)`)** : collecte `--var: value;` (`:root` / règles), résolution bornée anti-cycle et `xl_css_extract_vars`. | Manquant dans `kernels/xl_css.c`. | 🔄 v8.0 Swarm |
| #44 | **Couleurs CSS `rgb()`, `rgba()` et `hsl()`** : parseur numérique borné sans alloc dans `xl_css.c` (`rgb`/`rgba` en Wave 1 ; `hsl()`/`hsla()` en extension). | Manquant : seuls les formats hex et mots-clés basiques sont supportés en `v7.2.0`. | 🔄 v8.0 Swarm |
| #45 | **Unités relatives CSS `em` et `rem`** : résolution par rapport à `16px` (puis `font-size` hérité) pour tailles, marges, paddings et gaps. | Manquant dans `kernels/xl_css.c` et `kernels/xl_layout.c`. | 🔄 v8.0 Swarm |
| #46 | **Expansion des shorthands CSS (`margin` / `padding`)** : dépliage 1-à-4 valeurs (`top/right/bottom/left`) dans le pipeline CSS/layout C99. | Manquant dans `kernels/xl_css.c`. | 🔄 v8.0 Swarm |
| #47 | **Fusion d'attributs inline `style="..."` (`xl_css_merge_inline`)** : extraction des styles inline sur balises ouvrantes et surcharge des règles CSS matchées. | Manquant dans `kernels/xl_css.c` et `kernels/xl_layout.c`. | 🔄 v8.0 Swarm |
| #48 | **Extraction automatique `<style>...</style>` embarquée** : scan borné du HTML dans `xl_layout.c` fusionné avec la feuille CSS externe passée en paramètre. | Manquant : `xl_layout_doc_boxes` ne lit que le buffer `css` passé explicitement. | 🔄 v8.0 Swarm |
| #49 | **Layout `display: flex` (`row`/`column`, `gap`, `justify-content`, `align-items`)** : placement linéaire mono-ligne en C99 pur (Wave 1 : direction/gap/justify ; `align-items` cross-axis à compléter). | Manquant : `xl_layout.c` gère uniquement `none`, `block` et `inline`. | 🔄 v8.0 Swarm |
| #50 | **`box-sizing: border-box`** : inclusion des bordures et paddings dans la largeur/hauteur déclarée lors du calcul de boîtes. | Manquant dans `kernels/xl_layout.c`. | 🔄 v8.0 Swarm |
| #51 | **Contraintes `min-width` / `max-width`** : clamping déterministe et NaN-safe des largeurs de boîtes dans `xl_layout.c`. | Manquant dans `kernels/xl_layout.c`. | 🔄 v8.0 Swarm |
| #52 | **Clipping `overflow: hidden` hiérarchique** : pile bornée de rectangles de découpe (`clip_rect`) transmise à `xl_paint_*` pour masquer les débordements enfants. | Manquant dans `xl_layout.c` et `xl_paint.c`. | ☐ Backlog |
| #53 | **`position: relative` et `position: absolute`** : décalages `top/left/right/bottom` par rapport au bloc englobant positionné le plus proche (hors flux). | Manquant dans `kernels/xl_layout.c`. | ☐ Backlog |
| #54 | **Empilement `z-index` (stacking contexts)** : tri stable des boîtes peintes par couche `z-index` (sans `malloc` non borné). | Manquant : ordre peinture strictement document-order. | ☐ Backlog |
| #55 | **Grille de cellules de tableau (`<table>`/`<tr>`/`<td>`/`<th>`)** : calcul de colonnes homogènes, alignement vertical et bordures de cellules. | Manquant : `xl_dom.c` gère déjà le foster parenting HTML4, mais `xl_layout.c` n'a pas de layout tabulaire. | ☐ Backlog |
| #56 | **Boîtes placeholder `<img>` avec dimensions & texte `alt`** : réservation de taille (`width`/`height`), cadre Obsidian discret et rendu texte `alt` via `xl_paint_text`. | Manquant dans `kernels/xl_layout.c`. | ☐ Backlog |
| #57 | **Rendu de page offline P4 depuis `xvm_mmap_vault.py`** : flux complet `XVM mmap` → `xl_html_shield` → `xl_layout_paint_doc` → `XMG2` affiché dans la lane Reader sans réseau. | Partiel : les briques isolées existent, le câblage end-to-end de la phase P4 dans l'UI n'est pas finalisé. | ☐ Backlog |
| #58 | **Harnais de régression visuelle P6 (`benchmarks/xl_diff_harness.py`)** : corpus 5 pages rendu via `xl_layout.dll`, snapshots PNG/XMG2, SHA-256, couverture pixels non-bg, latence et déterminisme 2 runs (`ALL_PAGES_OK`). | Manquant : seul un script d'aperçu ponctuel (`tools/xl_engine_preview.py`) existe. | 🔄 v8.0 Swarm |
| #59 | **Couverture différentielle FTLC (`xeno_xl_cli.c` + `bench_kernels_c99.c`)** : benchmarks `xl_paint_text`, `xl_paint_rounded_rect`, `xl_layout_flex_text` et option `--text` à parité bit-exacte `sink=` GCC `-O3` vs FTLC `0.4.28 -O3`. | Partiel : CLI/bench existent pour P0–P2 ; pas encore étendus au texte/bordures/flex. | 🔄 v8.0 Swarm |
| #60 | **Repeint incrémental par dirty-rect** : suivi des régions invalidées lors du scroll ou de mises à jour locales afin d'éviter la re-rastérisation complète du framebuffer. | Manquant : `xl_layout_paint_doc` repeint intégralement tout le viewport à chaque appel. | ☐ Backlog |

### Pilier D — Security, Privacy, Vault & Network (`#61`–`#80`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #61 | **Adblock v2 syntaxe EasyList** : règles `||domain^`, exceptions `@@||allow^`, modificateur `$third-party`, masquage cosmétique `domain##.sel` / `##.sel`, pause par site, règles custom et ring-buffer des blocages (`xeno_adblock.py`). | Partiel : liste statique `BLOCKED_HOST_TOKENS` + regex path uniquement, zéro exception ni cosmétique. | 🔄 v8.0 Swarm |
| #62 | **Client live Tor `ControlPort` (`TorControlClient`)** : client TCP pur Python (`127.0.0.1:9051`), timeouts bornés, auth null/password/cookie hex, `SIGNAL NEWNYM`, `bootstrap-status` et `circuit-status` (`xeno_network_profile.py`). | Manquant : parseurs statiques présents, aucun client socket live. | 🔄 v8.0 Swarm |
| #63 | **Détection & bandeau `Onion-Location` live** : parseur strict `parse_onion_location_header` / `is_valid_onion_host` + branchement sur `WebResourceResponseReceived` proposant la bascule `.onion`. | Partiel : helper d'extraction présent ; pas de bandeau live câblé dans l'hôte natif. | 🔄 v8.0 Swarm |
| #64 | **Nettoyeur de paramètres de tracking URL (`strip_tracking_params`)** : suppression `utm_*`, `fbclid`, `gclid`, `dclid`, `msclkid`, `mc_eid`, `yclid`, `igshid`, `si`, `ref_src`, `_hsenc`, `_hsmi`, `spm` en préservant le reste de la requête et le fragment. | Partiel : présent seulement comme plugin opt-in `modules/mod_url_cleaner.py` côté serveur. | 🔄 v8.0 Swarm |
| #65 | **En-tête `Sec-GPC: 1` (Global Privacy Control)** : constante `GLOBAL_PRIVACY_CONTROL_HEADER` et builder `build_privacy_headers(enable_gpc=True)` injectables dans les profils privacy/requêtes. | Manquant : 0 occurrence de `Sec-GPC` dans `xeno_network_profile.py` et les hôtes. | 🔄 v8.0 Swarm |
| #66 | **Vault v2 — RFC 6238 TOTP 2FA** : `generate_totp`, `totp_seconds_remaining`, `parse_otpauth_uri` (SHA1/SHA256/SHA512, 6–8 chiffres, base32 tolérant), vérifié sur les vecteurs officiels RFC 6238 (`xeno_password_vault.py`). | Manquant : coffre DPAPI stockant uniquement `username`/`password`. | 🔄 v8.0 Swarm |
| #67 | **Audit hors-ligne de force & réutilisation des mots de passe** : `audit_vault_entries` calculant entropie en bits, paliers (`weak`/`fair`/`strong`/`excellent`), alertes court/courant et groupes de mots de passe réutilisés sans exposer le clair. | Manquant dans `xeno_password_vault.py`. | 🔄 v8.0 Swarm |
| #68 | **Import / Export CSV Chrome & Bitwarden** : `import_csv` (détection auto Chrome/Bitwarden + champ `login_totp`) et `export_csv` (échappement RFC 4180 + option anti-injection de formule Excel). | Manquant dans `xeno_password_vault.py`. | 🔄 v8.0 Swarm |
| #69 | **Inspecteur Cookies & Site-Storage** : UI listant cookies, `localStorage`, `IndexedDB` et cache par origine avec suppression granulaire (au-delà du `Clear All` global). | Manquant : seul `open_clear_data_dialog` (tout purger) existe. | ☐ Backlog |
| #70 | **Signature de code Authenticode (`#7`)** : acquisition du certificat externe et activation des secrets `WINDOWS_CERT_PFX_BASE64` / `WINDOWS_CERT_PASSWORD` pour supprimer SmartScreen. | Bloqué externe : étape `signtool` présente dans `release-binaries.yml`, mais non signée faute de certificat. | ☐ Backlog |
| #71 | **Visualiseur de détails de certificat TLS** : modale affichant émetteur, SANs, validité, chaîne et algorithme de signature du site actif (complétant le popover Site Info). | Manquant : indicateur binaire sécurisé/non-sécurisé seulement. | ☐ Backlog |
| #72 | **Gestionnaire de cycle de vie Tor Expert Bundle** : téléchargement vérifié SHA-256 à la demande, démarrage/arrêt propre de `tor.exe` sous `<profile>/tor/`, attente bootstrap 100 %, zéro processus orphelin. | Manquant : documenté dans `TOP10_NETWORK_PRIVACY_2026-12-23.md`, aucun binaire ni manager. | ☐ Backlog |
| #73 | **Transports enfichables bridges `obfs4` / `Snowflake`** : support de `lyrebird` / `snowflake-client` avec presets `Bridge` et `ClientTransportPlugin` dans le `torrc` généré. | Manquant : pas de binaires ni d'UI de bridges. | ☐ Backlog |
| #74 | **Sélecteur de presets DoH (DNS-over-HTTPS)** : choix rapide Quad9 / Cloudflare / Mullvad / AdGuard / personnalisé appliqué via `--dns-over-https-templates` en mode direct. | Partiel : l'argument Chromium est prévu dans le modèle `NetworkProfile`, mais sans UI de presets. | ☐ Backlog |
| #75 | **Vérificateur SHA-256 des téléchargements** : calcul asynchrone de l'empreinte après téléchargement dans `Ctrl+J` + champ de comparaison/collage pour vérifier un checksum attendu. | Manquant : `xeno_updater.py` vérifie l'auto-update, pas les téléchargements utilisateur. | ☐ Backlog |
| #76 | **CSP stricte sur les pages internes (`xeno://` & Reader)** : politique `default-src 'none'; style-src 'unsafe-inline'; img-src data:` vérifiée automatiquement par tests sur NTP, erreurs hors-ligne et viewer JSON/MD. | Partiel : `html.escape` est appliqué, mais les en-têtes/meta CSP ne sont pas généralisés partout. | ☐ Backlog |
| #77 | **Sync E2EE incrémentale & cible WebDAV / dossier partagé** : calcul de diff par enregistrement (`tombstones` + horodatage) sur `XSYNC2` et synchronisation directe WebDAV / dossier local/cloud. | Partiel : `xeno_v5_utils.py` gère l'export/import de bundle complet `XSYNC2`, sans diff ni transport WebDAV. | ☐ Backlog |
| #78 | **Permissions sandboxées pour userscripts** : déclaration `@grant` restreinte, origine autorisée et révocation par script avant injection dans la page. | Partiel : `xeno_userscripts.py` isole les erreurs par IIFE `try/catch`, sans modèle de permissions/capabilities. | ☐ Backlog |
| #79 | **Phishing / `GSUB-SHIELD` actif par défaut avec opt-out propre** : télémétrie locale de faux positifs, liste d'exceptions utilisateur par domaine et rappel clair de l'état de protection. | Partiel : `phishing_shield: True` dans `DEFAULT_SETTINGS` et prompt actif dans l'hôte, mais sans allowlist de faux positifs persistée. | ☐ Backlog |
| #80 | **Assainisseur de diagnostics de crash (Crash Sanitizer)** : export de rapport technique purgeant automatiquement URLs privées, tokens, cookies, noms d'utilisateur OS et chemins sensibles avant partage. | Manquant : `session_recorder.py` journalise localement sans filtre d'export anonymisé. | ☐ Backlog |

### Pilier E — Architecture, Modularity & Performance (`#81`–`#92`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #81 | **Décomposer le monolithe `xeno_native_host.py` (7 334 lignes)** : extraire des sous-modules cohésifs (`ui_tabs`, `ui_dialogs`, `ui_omnibox`, `wv2_controller`, `host_state`, `host_sync`) sans changer le comportement. | Dette majeure : 7 334 lignes (309 KB) dans un seul fichier. | ☐ Backlog |
| #82 | **Éliminer les repeints complets de barre d'onglets** : garantir que le changement de titre, favicon, audio ou loading d'un seul onglet n'invalide que le contrôle/rect concerné (Python & Rust). | Partiel : `reconcile_tab_ops` limite les montages/démontages, mais plusieurs transitions déclenchent encore des rafraîchissements larges. | ☐ Backlog |
| #83 | **Télémétrie budget mémoire (`< 150 MB` avec 20 onglets endormis)** : sonde RSS parent + enfants WebView2 + `xvm_arena`, exposée dans `Shift+Esc` et vérifiable par bench reproductible. | Non mesuré sur `v7.2.0` (seules des mesures historiques `v4.1` de 30 MB bare engine existent). | ☐ Backlog |
| #84 | **Profilage cold-start (`< 400 ms` cible)** : instrumentation phase par phase (import Python, init DLL, Win32 HWND, premier rendu, WebView2 env) avec budget CI. | Partiel : cold-start `xeno-shell.exe` déjà très bas (~38 ms en `v7.x`), hôte PyInstaller `onedir` encore > 1 100 ms. | ☐ Backlog |
| #85 | **Migration SQLite WAL pour historiques volumineux** : remplacer la réécriture intégrale JSON (`history.json`, `downloads.json`) par SQLite en mode `WAL` avec index FTS5 et migration auto depuis JSON. | Manquant : 0 usage de `sqlite3` dans le dépôt ; cap figé à 5 000 entrées JSON dans `xeno_daily_driver.py`. | ☐ Backlog |
| #86 | **Pipeline async favicons & aperçus d'onglets** : pool worker borné hors thread UI avec file priorisée, retry backoff, respect strict du mode privé/`.onion` et éviction LRU. | Partiel : `FaviconStore` existe dans `xeno_native_host.py` avec gardes SSRF, mais pas d'aperçus d'onglets ni pipeline unifié Rust/Python. | ☐ Backlog |
| #87 | **Cache `XMG2` zero-copy** : lecture directe par `memoryview` / mapping persistant sans copie intermédiaire `bytes` lors de la restauration d'images/tuiles XL. | Partiel : `xvm_mmap_vault.py` repose sur `mmap` mais retourne une copie `bytes` en Python. | ☐ Backlog |
| #88 | **Accessibilité Win32 / UIA & thème haut contraste** : `AccessibleName` / rôles UIA complets sur boutons et onglets, navigation focus `Tab` 100 % clavier et respect de `HighContrast`. | Partiel : raccourcis clavier avancés, mais pas d'audit UIA ni de palette haut contraste Windows. | ☐ Backlog |
| #89 | **Rescaling dynamique DPI Per-Monitor v2** : gestion de `WM_DPICHANGED` sans flou ni bouton rogné lors du déplacement de la fenêtre entre deux écrans (100 % ↔ 175 % / 200 %). | Partiel : vérifié à DPI fixe 1.75× uniquement (`docs/UI_UX_CHROME_GAP_2026-12-23.md`). | ☐ Backlog |
| #90 | **Ring-buffer de minidumps crash** : capture structurée des exceptions fatales natives/Python (limité à N fichiers récents, purge auto) couplée au sanitizer `#80`. | Manquant : aucune capture `minidump` dans le dépôt. | ☐ Backlog |
| #91 | **Rotation de logs JSON structurés** : remplacer les logs texte/stderr disparates par des événements JSON horodatés (catégorie, gravité, taille bornée, rotation N fichiers). | Partiel : `session_recorder.py` journalise les sessions de navigation mais pas le cycle de vie complet de l'hôte natif. | ☐ Backlog |
| #92 | **Suite de régression GUI déterministe** : scripts smoke reproductibles vérifiant 0 bouton rogné, drag-drop, split-view, Ctrl+F, InPrivate, crash recovery et teardown propre sans stderr. | Partiel : `tools/verify_gui_v7.py` existe mais ne couvre pas les nouveaux écrans/modales v8 ni `xeno-shell.exe` complet. | ☐ Backlog |

### Pilier F — Distribution, AI/MCP & Ecosystem (`#93`–`#100`)

| #ID | Titre & portée concrète | État réel `v7.2.0` | Statut |
|---|---|---|---|
| #93 | **Auto-updater par patch binaire / delta** : téléchargement de diff signé/SHA-256 entre versions proches (avec fallback complet sur `xeno_updater.py`) pour réduire la bande passante. | Partiel : `xeno_updater.py` télécharge systématiquement l'exécutable complet (0 logique delta). | ☐ Backlog |
| #94 | **Manifestes `winget` & `Scoop`** : génération automatisée à chaque release GitHub avec SHA-256 synchronisé depuis `SHA256SUMS.txt` pour installation en 1 commande. | Manquant : seul l'installeur Inno Setup (`tools/xeno_installer.iss`) et `tools/install_xeno.ps1` existent. | ☐ Backlog |
| #95 | **Packaging Linux `AppImage` & `.deb`** : métadonnées `.desktop`, icônes hicolor, libs `.so` C99 embarquées et smoke-check d'installation dans `release-binaries.yml`. | Manquant : seul un binaire PyInstaller brut `xeno-browser-linux-x64` est produit. | ☐ Backlog |
| #96 | **Serveur MCP complet (onglets, DOM & rendu XL)** : étendre `mcp_server.py` au-delà des 7 outils actuels (`list_tabs`, `close_tab`, `dom_dump`, `xl_render_snapshot`, `reading_list`, `notes`). | Partiel : `mcp_server.py` expose 7 outils liés uniquement à la lane serveur HTTP (`health`, `navigate`, `prefetch`, `search`, `xvm_stats`, `open_native`, `sessions`). | ☐ Backlog |
| #97 | **Migrateur de profil portable** : assistant import/export complet (favoris, historique, mots de passe CSV/XSYNC2, userscripts, settings, règles adblock) entre installs standard et `--portable`. | Partiel : `--portable` existe, mais sans outil guidé de migration de profil. | ☐ Backlog |
| #98 | **Menu sélecteur multi-profils en direct** : switcher graphique créant/chargeant des profils totalement isolés (`--profile <name>`) sans passer par la ligne de commande. | Partiel : `prefs_store.py` supporte `--profile`, mais l'hôte natif ne propose pas de sélecteur de profil. | ☐ Backlog |
| #99 | **Gate de régression de benchmark en CI** : seuil automatisé sur les benchs C99/FTLC, taille binaire `xeno-shell.exe` (`< 850 KB`) et diff visuel XL-Engine P6 bloquant les régressions majeures. | Partiel : `bench-ftlc-linux` tourne en CI, sans seuil automatique de rejet sur les latences/tailles de rendu. | ☐ Backlog |
| #100 | **Synchronisation changelog utilisateur & documentation** : mettre à jour `README.md` (`v6.8+` → `v8.0`, `6x` → `7x C99`, compteurs tests), docstrings (`v6.7+`), `Cargo.toml` et générer un `CHANGELOG.md` lisible. | Dérive confirmée : `README.md`, `Cargo.toml` et le docstring de `xeno_native_host.py` sont en retard sur `v7.2.0`. | ☐ Backlog |

---

## 3. Top 100 NICE TO HAVE (`#101`–`#200`)

### Catégorie 1 — Next-Gen XL-Engine, QuickJS P5, Direct2D/WebGPU & Native Fonts (`#101`–`#120`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #101 | **Embedding QuickJS (Phase P5)** : runtime ES2023 léger vendoré dans `kernels/` avec bindings DOM minimaux (`getElementById`, `textContent`, `addEventListener`). | Next-Gen XL-Engine |
| #102 | **Rasteriseur de polices vectorielles TrueType/OpenType (`stb_truetype`-like C99)** : glyphes sub-pixel anti-aliasés remplaçant progressivement le bitmap 8×8. | Next-Gen XL-Engine |
| #103 | **Pipeline texte bidi & shaping Unicode minimal** : support arabe, hébreu, ligatures et fallback UTF-8 CJK dans `xl_paint.c`. | Next-Gen XL-Engine |
| #104 | **Backend GPU Direct2D / DirectWrite (Windows)** : accélération matérielle optionnelle des boîtes, arrondis, ombres et texte produits par `xl_layout.c`. | Next-Gen XL-Engine |
| #105 | **Backend GPU WebGPU / Vulkan (cross-platform)** : compositeur de tuiles XL-Engine portable Linux/Windows pour scroll 120 Hz. | Next-Gen XL-Engine |
| #106 | **Support `display: grid` basique en C99** : pistes `fr`/`px`/`auto`, `grid-template-columns` et `gap` pour pages modernes sans fallback WebView2. | Next-Gen XL-Engine |
| #107 | **Pseudo-classes CSS dynamiques (`:hover`, `:focus`, `:active`, `:nth-child`)** : re-match ciblé et invalidation locale au survol souris. | Next-Gen XL-Engine |
| #108 | **Media queries CSS (`@media (max-width)` / `prefers-color-scheme`)** : adaptation responsive native dans `xl_css.c`. | Next-Gen XL-Engine |
| #109 | **Décodeur SVG path minimal en C99** : rendu des icônes vectorielles simples (`rect`, `circle`, `line`, `path` basique) dans le framebuffer XL. | Next-Gen XL-Engine |
| #110 | **Décodeur d'images natif léger (PNG/JPEG/WebP subset)** : affichage d'images inline dans la lane Reader C99 pure sans dépendance Pillow. | Next-Gen XL-Engine |
| #111 | **Box shadows & dégradés linéaires CSS** : `box-shadow` (blur approché séparable) et `linear-gradient()` dans `xl_paint.c`. | Next-Gen XL-Engine |
| #112 | **CSS `transform: translate / scale` 2D** : matrice affine simple appliquée au compositeur sans relayout complet. | Next-Gen XL-Engine |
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
| #122 | **Auto-archive des onglets inactifs (façon Arc)** : archivage automatique après 12h/24h/7j avec tiroir d'archives recherchable. | Spatial & Workspaces |
| #123 | **Peek overlay (`Shift+Clic` / survol prolongé)** : aperçu flottant d'un lien par-dessus la page active sans polluer la barre d'onglets. | Spatial & Workspaces |
| #124 | **Split-View en grille 2×2 / 3 colonnes** : dispositions multiples mémorisables par groupe d'onglets pour recherche comparative. | Spatial & Workspaces |
| #125 | **Espaces contextuels programmés (Focus / Travail / Perso)** : bascule automatique de workspace et de règles de blocage selon l'heure ou le réseau Wi-Fi. | Spatial & Workspaces |
| #126 | **Dossiers de favoris épinglés persistants (Arc Favorites)** : grille d'icônes toujours visible en haut de la barre latérale quel que soit le workspace. | Spatial & Workspaces |
| #127 | **Boosts visuels par site** : éditeur rapide CSS/JS/police/couleur d'accent pour remodeler n'importe quel domaine en 2 clics. | Spatial & Workspaces |
| #128 | **Easels collaboratifs exportables** : planches mêlant extraits web capturés, flèches et annotations Markdown exportables en HTML autonome. | Spatial & Workspaces |
| #129 | **Barre de commandes unifiée omnipotente (`Ctrl+K` Actions)** : actions système, snippets, macros, conversion d'unités, calculatrice et timer Pomodoro intégrés. | Spatial & Workspaces |
| #130 | **Chronologie visuelle de navigation (Visual Timeline)** : frise chronologique par domaine et par heure avec miniatures XMG2 locales. | Spatial & Workspaces |
| #131 | **Groupement automatique intelligent des onglets par sujet** : regroupement local par mots-clés/TF-IDF ou domaine sans cloud. | Spatial & Workspaces |
| #132 | **Quick-switcher visuel `Ctrl+Tab` MRU** : overlay central de vignettes classées par récence d'utilisation. | Spatial & Workspaces |
| #133 | **Mode Focus / Zen plein écran** : masquage instantané de toute la chrome + bloqueur de distractions paramétrable par durée. | Spatial & Workspaces |
| #134 | **Liens profonds / Scroll-to-Text Fragments (`#:~:text=`)** : partage et réouverture d'un article exactement au passage surligné. | Spatial & Workspaces |
| #135 | **Rappels de lecture différée (« Snooze Tab »)** : masquer un onglet et le faire réapparaître automatiquement ce soir, demain ou lundi. | Spatial & Workspaces |
| #136 | **Comparateur côte-à-côte de deux pages avec scroll synchronisé** : idéal pour comparer des docs d'API, changelogs ou RFC. | Spatial & Workspaces |
| #137 | **Arborescence d'onglets (Tree Style Tabs)** : relation parent/enfant basée sur les liens ouverts en arrière-plan, repliable par branche. | Spatial & Workspaces |
| #138 | **Mode kiosque / fenêtre dédiée WebApp (PWA-like)** : lancer n'importe quelle URL en fenêtre épurée avec raccourci bureau et profil isolé. | Spatial & Workspaces |
| #139 | **Capture de clips web horodatés vers Obsidian / Notion local** : export Markdown structuré (frontmatter YAML, URL source, date, extraits). | Spatial & Workspaces |
| #140 | **Mini-vue d'onglets en bulle flottante (Little Arc)** : fenêtre éphémère déclenchée par clic externe (Slack/Discord/mail) promotionnable en onglet principal. | Spatial & Workspaces |

### Catégorie 3 — Local AI, Research Companion & Offline Media Theater (`#141`–`#160`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #141 | **Résumé local de page & TL;DR hors-ligne** : intégration optionnelle Ollama / llama.cpp local (`127.0.0.1`) sans envoi de données vers un cloud. | Local AI & Media |
| #142 | **Q&A contextuel sur la page ou le PDF actif** : panneau latéral interrogeant le texte extrait (`xl_dom` / `xeno_pdf_shield`) avec citations cliquables. | Local AI & Media |
| #143 | **RAG local sur le coffre `XVM mmap` & la Reading List** : recherche sémantique vectorielle hybride BM25 + embeddings locaux sur tout son historique lu. | Local AI & Media |
| #144 | **Traduction hors-ligne locale (modèle compact)** : traduction de paragraphes sélectionnés ou d'articles complets en local. | Local AI & Media |
| #145 | **Lecture vocale neurale locale (TTS Piper/SAPI amélioré)** : évolution du mode Podcast `🔊 Listen` avec voix naturelles et export `.xaud`/`.mp3`. | Local AI & Media |
| #146 | **Transcription locale de vidéos/podcasts (Whisper.cpp optionnel)** : sous-titres synchronisés et recherche plein texte dans l'audio. | Local AI & Media |
| #147 | **Annotation & surlignage multi-couleurs sur PDF et articles** : persistance locale des surlignages et export Markdown/BibTeX. | Local AI & Media |
| #148 | **Compagnon ArXiv avancé** : extraction de références BibTeX, navigation entre citations et aperçu des figures sans quitter l'article. | Local AI & Media |
| #149 | **Extracteur de tableaux CSV/TSV/JSON depuis n'importe quelle page** : détection de `<table>` HTML et export en 1 clic. | Local AI & Media |
| #150 | **Détection de biais / redondance & synthèse multi-onglets** : comparer les points convergents et divergents sur 3 à 5 onglets ouverts. | Local AI & Media |
| #151 | **Mode lecture rapide RSVP (affichage mot à mot)** : vitesse réglable 200–900 mots/min pour digérer rapidement des articles techniques. | Local AI & Media |
| #152 | **Bibliothèque Media Theater hors-ligne** : file de lecture audio/vidéo locale, chapitres, vitesse `0.5×–3.0×` et égaliseur audio simple. | Local AI & Media |
| #153 | **Support SponsorBlock optionnel dans Media Theater** : saut automatique des segments sponsorisés/intros via base locale ou API opt-in. | Local AI & Media |
| #154 | **Mini-lecteur audio persistant en barre latérale** : contrôle Play/Pause/±15s continu pendant la navigation dans d'autres onglets. | Local AI & Media |
| #155 | **Générateur de fiches mémoire (flashcards Anki export)** : transformation d'extraits surlignés en cartes `.tsv` / `.apkg`. | Local AI & Media |
| #156 | **Capture vidéo/GIF locale d'un onglet (encodage léger)** : enregistrement d'une démo bug ou interaction UI sans logiciel externe. | Local AI & Media |
| #157 | **Normalisation loudness (ReplayGain/EBU R128) dans Media Theater** : volume homogène entre podcasts et vidéos YouTube. | Local AI & Media |
| #158 | **Archive complète multi-format (MHTML / single-file HTML / XVM)** : sauvegarde fidèle d'une page avec images intégrées pour lecture 100 % offline. | Local AI & Media |
| #159 | **Extraction automatique de code snippets & copie typée** : index de tous les blocs `<pre><code>` d'une doc avec bouton Exécuter/Copier. | Local AI & Media |
| #160 | **Assistant de tri automatique des favoris & détection des liens morts** : vérification périodique opt-in (HEAD) des favoris obsolètes avec suggestion d'archive Wayback. | Local AI & Media |

### Catégorie 4 — Customization, Themes, Soundscapes & Mouse Gestures (`#161`–`#180`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #161 | **Moteur de thèmes complet (tokens JSON/CSS)** : thèmes officiels (Obsidian Brass, Solarized Dark, Nord, Gruvbox, Daylight Paper) + éditeur de palette live. | Customization & UX |
| #162 | **Thèmes dynamiques synchronisés avec l'accent Windows / heure** : bascule clair/sombre auto au coucher du soleil. | Customization & UX |
| #163 | **Transparence Windows 11 Mica / Acrylic optionnelle** : intégration DWM avancée sur la barre de titre et la barre latérale. | Customization & UX |
| #164 | **Gestes souris (Mouse Gestures)** : clic-droit + glissé configurable (retour, suivant, fermer, rouvrir, scroll haut/bas). | Customization & UX |
| #165 | **Rocker gestures souris** : clic-droit+gauche pour Back, clic-gauche+droit pour Forward (style Opera classique). | Customization & UX |
| #166 | **Navigation clavier intégrale façon Vim (Hint Mode)** : labels alphabétiques `f` sur chaque lien/bouton, `j`/`k`, `gg`/`G`, `H`/`L`, `/`. | Customization & UX |
| #167 | **Soundscapes d'ambiance générés localement** : pluie, bruit brun, café, synthé ambient doux via `xeno_media`/WebAudio (zéro streaming externe). | Customization & UX |
| #168 | **Packs de sons UI personnalisables** : remplacement optionnel des sons discrets d'ouverture/fermeture d'onglet (`Obsidian`, `Mechanical`, `Silent`). | Customization & UX |
| #169 | **Personnalisation complète de la barre d'outils** : drag & drop pour réorganiser, masquer ou ajouter des boutons dans la toolbar. | Customization & UX |
| #170 | **Densité UI configurable (Compact / Normal / Touch)** : ajustement instantané des hauteurs de barres, paddings et tailles de police. | Customization & UX |
| #171 | **Widgets modulaires sur la Speed Dial NTP** : horloge minimaliste, météo opt-in, tâches du jour, stats de bande passante économisée. | Customization & UX |
| #172 | **Fonds d'écran locaux/procéduraux pour la NTP** : dégradés shader CSS ou images locales compressées en `XMG2`. | Customization & UX |
| #173 | **Animations micro-interactions physiques** : ressorts légers sur ouverture/fermeture/réordonnancement d'onglets (respectant `prefers-reduced-motion`). | Customization & UX |
| #174 | **Curseur de lecture & mode règle horizontale** : bande de focalisation anti-fatigue visuelle pour lecture prolongée de specs/logs. | Customization & UX |
| #175 | **Profil typographique global (OpenDyslexic, Atkinson, Inter, JetBrains Mono)** : forçage optionnel de police et d'interligne en mode lecture. | Customization & UX |
| #176 | **Éditeur graphique de raccourcis clavier** : remapping complet de tous les bindings avec détection immédiate des conflits. | Customization & UX |
| #177 | **Menus contextuels épurables** : masquer les entrées inutilisées ou épingler des actions/userscripts favoris au premier niveau. | Customization & UX |
| #178 | **Affichage barre d'onglets verticale auto-hide ultra-fine** : barre repliée à 4 px s'étendant instantanément au survol bord gauche. | Customization & UX |
| #179 | **Badge dynamique taskbar Windows (compteur onglets/téléchargements)** : progression de téléchargement directement visible dans l'icône de la barre des tâches. | Customization & UX |
| #180 | **Multi-écrans : sauvegarde de disposition par topologie moniteurs** : restaurer taille et position selon la configuration docké / portable. | Customization & UX |

### Catégorie 5 — Developer/Power-User Tools, Sync & Community Ecosystem (`#181`–`#200`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #181 | **Partage d'URL par QR Code SVG pur Python (`generate_qr_svg`)** : bouton omnibox affichant le QR code de l'onglet actif pour transfert mobile instantané (sans dépendance réseau). | DevTools & Ecosystem |
| #182 | **Client API REST / GraphQL minimal intégré** : rejouer, éditer et comparer une requête HTTP capturée depuis l'onglet actif. | DevTools & Ecosystem |
| #183 | **Inspecteur d'en-têtes sécurité HTTP & TLS (CSP, HSTS, COOP/COEP)** : note pédagogique par site directement accessible depuis Site Info. | DevTools & Ecosystem |
| #184 | **Enregistreur / export HAR local** : capture des requêtes réseau d'un onglet au format HAR 1.2 standard pour debug. | DevTools & Ecosystem |
| #185 | **Sélecteur d'émulation mobile / responsive viewports** : bascule rapide presets téléphone/tablette avec User-Agent et DPR émulés. | DevTools & Ecosystem |
| #186 | **Capture de console JS filtrée en panneau latéral léger** : voir erreurs/warnings sans ouvrir tout le DevTools Chromium. | DevTools & Ecosystem |
| #187 | **Détecteur de flux OpenAPI / Sitemap / `robots.txt` / `llms.txt`** : raccourci rapide dans la barre d'outils pour les développeurs et chercheurs. | DevTools & Ecosystem |
| #188 | **Formatteur / validateur XML, YAML, JWT et Base64 hors-ligne** : outils de dev intégrés à la palette `Ctrl+K`. | DevTools & Ecosystem |
| #189 | **Émulateur de latence / mode offline simulé par onglet** : tester le comportement des apps locales sans couper le réseau global. | DevTools & Ecosystem |
| #190 | **CLI de contrôle à distance (`xeno-cli`)** : ouvrir/lister/rechercher/capturer des onglets depuis PowerShell/Bash via le Named Pipe IPC existant. | DevTools & Ecosystem |
| #191 | **Marketplace local signé de userscripts & modules `mod_*.py`** : registre JSON vérifié SHA-256/signature avec mise à jour en 1 clic. | DevTools & Ecosystem |
| #192 | **Sandbox WASM/subprocess pour plugins communautaires** : isolation mémoire/système de fichiers pour exécuter des modules tiers sans risque. | DevTools & Ecosystem |
| #193 | **Sync P2P LAN directe chiffrée (appareil à appareil)** : appairage QR Code + transfert `XSYNC2` direct sur le réseau local sans serveur tiers. | DevTools & Ecosystem |
| #194 | **Pont d'import complet depuis Firefox / Brave / Arc / Vivaldi** : migration favoris, historique, cookies non chiffrés et onglets ouverts. | DevTools & Ecosystem |
| #195 | **Gestionnaire de clés Passkeys / WebAuthn local ou pont Windows Hello** : support renforcé des logins modernes sans mot de passe. | DevTools & Ecosystem |
| #196 | **Intégration Native Messaging bidirectionnelle** : dialoguer avec des utilitaires desktop locaux (Bitwarden CLI, KeePassXC, yt-dlp). | DevTools & Ecosystem |
| #197 | **Partage d'onglet vers téléphone via service éphémère chiffré E2E** : canal optionnel auto-expirant sans compte obligatoire. | DevTools & Ecosystem |
| #198 | **Tableau de bord « Impact Vie Privée & Énergie »** : métriques mensuelles locales (octets économisés par `xl-shield`, trackers bloqués, RAM économisée par Auto-Sleep). | DevTools & Ecosystem |
| #199 | **Export de session reproductible pour bug reports** : bundle zip anonymisé (`version`, `flags`, `stats`, `XL diff`) prêt à joindre à une issue GitHub. | DevTools & Ecosystem |
| #200 | **SDK de documentation & tests Fuzz/CI pour auteurs de modules `mod_*.py`** : gabarit officiel, linter de sécurité et suite pytest prête à l'emploi. | DevTools & Ecosystem |

---

## 4. Matrice d'Exécution Swarm v8.0

Mapping exact des items `🔄 v8.0 Swarm` entre les agents de la **Wave 1** (parallèle, fichiers disjoints) et la **Wave 2** (`host-integrator`).

| Agent Swarm | Vague | Fichiers possédés (exclusifs) | `#IDs` couverts | Livrables clés |
|---|---|---|---|---|
| **`auditor`** *(ce document)* | Wave 1 | `docs/MASTER_AUDIT_TOP200_v8.md` | Audit global `#1`–`#200` | Baseline mesurée `v7.2.0`, dette honnête, Top 100 Must-Have + Top 100 Nice-to-Have |
| **`xl-engine`** | Wave 1 | `kernels/xl_font.h`, `kernels/xeno_kernels.h`, `kernels/xl_paint.c`, `kernels/xl_css.c`, `kernels/xl_layout.c`, `tools/xeno_xl_cli.c`, `benchmarks/bench_kernels_c99.c`, `benchmarks/xl_diff_harness.py`, `tests/test_xl_p3_render.py` | `#41`, `#42`, `#43`, `#44`, `#45`, `#46`, `#47`, `#48`, `#49`, `#50`, `#51`, `#58`, `#59` | Font 8×8 `xl_paint_text`, bordures/arrondis, CSS `var()`/`rgb()`/`rgba()`/`em`/`rem`/shorthand/`style="..."`/`<style>`, `display: flex`, `border-box`, `min/max-width`, harness P6, bench/CLI GCC vs FTLC |
| **`privacy-power`** | Wave 1 | `xeno_adblock.py`, `xeno_password_vault.py`, `xeno_network_profile.py`, `xeno_power_features.py`, `tests/test_adblock_v2.py`, `tests/test_vault_v2.py`, `tests/test_tor_control_live.py`, `tests/test_power_features.py` | `#61`, `#62`, `#63` *(parseur)*, `#64`, `#65`, `#66`, `#67`, `#68` + moteurs backend `#2`, `#3`, `#4`, `#5`, `#7`, `#8`, `#10`, `#11`, `#14`, `#15`, `#16`, `#19`, `#20` *(+ helper QR `#181`)* | Adblock v2 EasyList, Vault v2 RFC 6238 TOTP/audit/CSV, Tor `ControlPort` live client, `Sec-GPC: 1`, `strip_tracking_params`, `xeno_power_features.py` (bangs, reading list, folders, snapshots, notes, NTP, force-dark, QR SVG, RSS, JSON/MD) |
| **`rust-shell`** | Wave 1 | `native_host_rs/c_src/wv2_bridge.h`, `native_host_rs/c_src/wv2_bridge.c`, `native_host_rs/src/webview2.rs`, `native_host_rs/src/tabs.rs`, `native_host_rs/src/store.rs`, `native_host_rs/src/win32_shell.rs`, `native_host_rs/src/main.rs`, `native_host_rs/src/kernels.rs` | `#21`, `#22`, `#23`, `#24`, `#25`, `#26`, `#27`, `#28`, `#29`, `#30`, `#31`, `#32`, `#33`, `#34`, `#35`, `#36`, `#37`, `#38` | Parité daily-driver `xeno-shell.exe` (`< 850 KB`, 0 crate externe, `≥ 22` tests Rust) : InPrivate, `ProcessFailed`, Downloads, Split-View, NTP, Tab Groups, Auto-Sleep C99 `xl_xvm_pick_victim`, modales `Ctrl+H/J/,//`, userscripts, zoom, audio `[♪]` |
| **`host-integrator`** | Wave 2 | Câblage dans `xeno_native_host.py` (+ tests d'intégration) après merge Wave 1 | Câblage UI de `#2`, `#3`, `#4`, `#5`, `#7`, `#8`, `#10`, `#11`, `#14`, `#15`, `#16`, `#19`, `#20`, `#61`–`#68` *(incl. listener live `Onion-Location` `#63`)* | Connexion des modules `privacy-power` et des contrôles UX dans l'hôte desktop unifié Win32/WebView2 + vérification non-régression `pytest` |

> **Rappel de discipline** : les items marqués `☐ Backlog` (`#1`, `#6`, `#9`, `#12`, `#13`, `#17`, `#18`, `#39`, `#40`, `#52`–`#57`, `#60`, `#69`–`#100`) et l'ensemble des `#101`–`#200` restent planifiés pour les vagues suivantes (post-v8.0 Wave 2) afin de garder chaque merge mesurable, isolé et vérifié.
