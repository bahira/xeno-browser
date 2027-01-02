# XENO-Browser v8.1 — Audit Delta & Backlog Top 200 Inédits (`#201`–`#400`)

> **Base auditée** : commit `8e703cc` (release `v8.0.0`), mise à jour release **`v8.1.0`** (`acdf09d`, `e9c05b3`, `c77177e`, `4c1920a`), delta **`v8.2.0`** (`696f2ad`, `2653c6d`, `2c4a0a2`), delta **`v9.0.0`** (`05b98e7`, `1ee3c56`, `a317cea`, `6a0fc63`, `349225a`), puis delta **`v10.0.0`** (`83c46e1`, `694bb24`, `e2416cc`, `7b08e7b` + `host-integrator-v10`), le `2027-01-02`.
> **Garantie de non-recoupement** : les 200 entrées `#201`–`#400` ci-dessous sont strictement **inédites** par rapport à [MASTER_AUDIT_TOP200_v8.md](MASTER_AUDIT_TOP200_v8.md) (`#1`–`#200`). Aucun titre ni périmètre n'est dupliqué ou reformulé ; lorsque la v8.1/v8.2/v9.0/v10.0 complète une brique antérieure explicitement laissée ouverte, seule l'extension neuve est numérotée.
> **Hors périmètre** : job CI `test-macos` (volontairement limité à `workflow_dispatch` / `schedule`, ignoré pour les portes de release) ; `build-macos` dans `release-binaries.yml` est découplé non bloquant (`continue-on-error: true`, `timeout-minutes: 15`).
> **Convention de statut** : `✅ Livré v8.1` = `v8.1.0` ; `✅ Livré v8.2` = `v8.2.0` ; `✅ Livré v9.0` = `v9.0.0` ; `✅ Livré v10.0` = `v10.0.0` ; `☐ Backlog` = non livré dans ce cycle, planifié post-v10.0.

> **Résumé cumulé `v10.0.0` (réellement livré)**
>
> - **Top 100 Inédits Must-Have (`#201`–`#300`)** : **`100 / 100`** livrés (**`58`** `✅ Livré v8.1` + **`13`** `✅ Livré v8.2` + **`6`** `✅ Livré v9.0` + **`23`** `✅ Livré v10.0`) · **`0 / 100`** `☐ Backlog` (0 doublon, 0 trou, 0 collision avec `#1`–`#200`)
>   - **Pilier A (`#201`–`#220` Navigation avancée, Omnibox & Flux Onglets)** : **`20/20` livrés** (`10` v8.1 + `#216` v8.2 + `9` v10.0) · `0` Backlog
>   - **Pilier B (`#221`–`#240` Rust `xeno-shell.exe` Deep Win32 Mastery)** : **`20/20` livrés** (`12` v8.1 + `#221`, `#232`–`#236` v8.2 + `#224`, `#230` v10.0 — `871 KB` / `891 904 B`, 0 crate externe, `84/84 cargo test`, `RUST_DOCTOR=PASS`, `--smoke-gui` OK, `--jumplist` OK) · `0` Backlog
>   - **Pilier C (`#241`–`#260` XL-Engine C99 Deep Layout, Selectors, Paint & Codecs)** : **`20/20` livrés** (`16` v8.1 + `#255`, `#257`, `#260` v8.2 + `#254` `XMT1` v9.0 — 7 DLLs `-Werror`, GCC 15.2 vs FTLC `0.4.28` 24 kernels `sink=4245305704`) · `0` Backlog
>   - **Pilier D (`#261`–`#280` Zero-Trust Security, Anti-Fingerprint & Forensics)** : **`20/20` livrés** (`10` v8.1 + `#269`, `#270`, `#271` v8.2 + `#265`, `#273`, `#277`, `#278` v9.0 + `#267`, `#272`, `#276` v10.0) · `0` Backlog
>   - **Pilier E (`#281`–`#292` Reliability, Storage, Events & Fault Injection)** : **`12/12` livrés** (`#281`, `#283`, `#284`, `#286` v8.1 + `#285` v9.0 + `#282`, `#287`–`#292` v10.0) · `0` Backlog
>   - **Pilier F (`#293`–`#300` Agentic MCP v2, Structured Extraction & Parity)** : **`8/8` livrés** (`#293`–`#296`, `#299`, `#300` v8.1 + `#297`, `#298` v10.0) · `0` Backlog
> - **Top 100 Inédits Nice-to-Have (`#301`–`#400`)** : **`0 / 100`** livré · **`100 / 100`** `☐ Backlog` (5 catégories prospectives sans chevauchement avec `#101`–`#200`).
> - **Précisions honnêtes** :
>   - **`#386` vérifié** : dans ce catalogue, `#386` désigne **Support OPDS pour catalogues d'ebooks libres** et reste donc **`☐ Backlog`** (le DSL SQLite FTS5 `site:`/`before:`/`after:` livré dans `xeno_sqlite_store.py` `696f2ad` est suivi sous **`#85`** dans `MASTER_AUDIT_TOP200_v8.md`).
>   - **`#271` portée exacte** : `compute_file_hashes` / `verify_file_checksum` (SHA-256/SHA-512 streaming 64 KB, comparaison temps constant `hmac.compare_digest`) sont livrés dans `xeno_security_audit.py` (`696f2ad`) ; l'inspection Authenticode automatique pré-lancement reste un développement ultérieur.
>   - **`#202` raccourci Rust** : dans `xeno-shell.exe` (`7b08e7b`), `Ctrl+Shift+N` détache désormais l'onglet courant (ou drag vertical `> 40 px`) ; le mode InPrivate est basculé sur `Ctrl+Shift+I`.
>   - **Les 100 Nice-to-Have (`#301`–`#400`, incl. `#386` OPDS)** restent honnêtement en `☐ Backlog`. Cumul global Must-Have Top-200 (`#1`–`#100` + `#201`–`#300`) : **`199 / 200`** (seul `#70` Authenticode externe reste en Backlog).

---

## 1. Audit v8.0.0 → v8.1.0 (Baseline vérifiée `8e703cc`)

### 1.1 Métriques mesurées de la baseline `v8.0.0`

| Dimension | Valeur vérifiée (`8e703cc`) | Preuve / Artefact |
|---|---|---|
| **Commit de référence** | `8e703cc` (`v8.0.0`) | Post-merge Wave 1 (`6ea853c`, `bdab918`, `f1490a4`) + Wave 2 (`160d0f4`, `5b6ddd5`) |
| **Tests Python (`pytest`)** | **`235 passed`** | Suite complète verte (couvre `xeno_power_features`, `adblock_v2`, `vault_v2`, `tor_control_live`, `v8_integration`, `xl_*`, `mcp_server`) |
| **Tests Rust (`cargo test`)** | **`24 passed`** | `native_host_rs/` (`stable-x86_64-pc-windows-gnu`, `clippy -D warnings` propre) |
| **Shell natif `xeno-shell.exe`** | **`657 920 B` (`642 KB`)** | 0 crate externe (`[dependencies]` vide), bien sous le budget `< 850 000 B` |
| **Kernels C99 natifs** | **7 DLLs** | `xl_browser`, `xl_html_shield`, `xeno_media`, `xl_dom`, `xl_paint`, `xl_css`, `xl_layout` (`-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes`, parité FTLC `0.4.28`) |
| **Exécutable Windows portable** | **`33 388 821 B`** | `xeno-browser-windows-x64.exe` (build PyInstaller) |
| **Installeur Windows Setup** | **`25 383 320 B`** | `xeno-browser-setup-windows-x64.exe` (Inno Setup `tools/xeno_installer.iss`) |
| **CI principale (`ci.yml`)** | **Verte `#53292537588`** | Jobs Windows, Linux, Rust shell et FTLC différentiel verts (`test-macos` ignoré) |
| **CI Shift-Left (`shift-left.yml`)** | **Verte `#53292537879`** | Portes qualité lint/types/contrats vertes |
| **Score Audit v8.0 (`#1`–`#200`)** | **`57 / 100` Must-Have** + `#181` bonus | `#181` QR Code SVG pur Python livré ; `43` Must-Have et `99` Nice-to-Have v8.0 restent suivis dans `MASTER_AUDIT_TOP200_v8.md` |

### 1.2 Constats honnêtes motivant la vague `v8.1.0`

1. **Profondeur fonctionnelle quotidienne** : la `v8.0.0` a livré les fondations visibles (groupes repliables, Speed Dial, bangs, Force Dark, Vault TOTP, Adblock v2, Task Manager). Les frictions restantes portent sur la finesse d'usage quotidienne : sélecteur d'onglets récemment fermés, évaluation instantanée (calculatrice/bases/unités) dans l'omnibox, classement *frecency*, dépliage des redirections (`google.com/url`, `safelinks`), persistance de brouillons de formulaires et liste blanche anti-sleep.
2. **Écart `xeno-shell.exe` vs hôte Python** : bien que déjà autonome (`642 KB`, 0 crate), le shell Rust manque encore de la gestion `.bak` crash-safe, du sélecteur `Ctrl+Shift+H`, du gestionnaire de tâches `Shift+Esc`, du dépliage de redirections pur Rust, de la pause Adblock par site, des raccourcis souris `XBUTTON1/2`, d'une prévisualisation Reader C99 native (`xl_layout_paint_doc`), du clamping multi-écrans et d'un flag `--doctor`.
3. **Expressivité CSS / Layout / Paint du moteur XL-Engine C99** : le cœur `xl_css.c` / `xl_layout.c` / `xl_paint.c` ne couvre encore ni les sélecteurs descendants/enfants/attributs, ni `hsl()`/`hsla()`/hex court/noms de couleurs, ni `calc()`, ni `align-items`/`flex-grow`/`flex-wrap`, ni `opacity`/`visibility: hidden`, ni le word-wrap multi-ligne, ni le hit-testing C99, ni le blit de scroll, ni les gradients, ni un matcher de règles URL dynamique côté C99.
4. **Défense en profondeur & résilience opérationnelle** : au-delà de l'adblock et du coffre TOTP, il manque un noteur d'en-têtes HTTP (`A+`–`F`), une détection d'homographes IDN/punycode, un pare-feu d'URL/PNA/métadonnées cloud, un assainisseur de presse-papiers anti *paste-jacking*, un inspecteur de noms de téléchargement double-extension/RTL, un filtre Bloom de phishing hors-ligne, un assainisseur PDF profond (`sanitize_pdf_bytes`), un rédacteur de secrets, un stockage versionné avec récupération `.bak`, un bus d'événements typé, une télémétrie p50/p95/p99 et des tests chaos/fault-injection.
5. **MCP v2 & parité inter-shells** : `mcp_server.py` expose encore ses 7 outils v1 sans `resources/list`/`resources/read`, sans extraction structurée JSON-LD/OpenGraph/tables ni recettes déclaratives sûres ; aucun test de contrat automatisé ne vérifie la parité comportementale Python ↔ Rust.

---

## 2. Top 100 INÉDITS MUST HAVE (`#201`–`#300`)

### Pilier A — Navigation avancée, Omnibox & Flux Onglets (`#201`–`#220`)

| #ID | Titre & portée concrète | Écart réel constaté (`8e703cc`) | Statut |
|---|---|---|---|
| #201 | **Sélecteur d'historique d'onglets fermés (Closed-Tab History Picker)** : file bornée des 25–50 derniers onglets fermés avec aperçu URL/domaine/heure, recherche instantanée et réouverture ciblée (`Ctrl+Shift+H`) au lieu du seul `Ctrl+Shift+T` LIFO. | Seule la pile LIFO aveugle `Ctrl+Shift+T` existe sans interface de choix. | ✅ Livré v8.1 |
| #202 | **Détachement et rattachement d'onglets inter-fenêtres (Drag-Out / Drag-In)** : glisser un onglet hors de la barre pour créer une nouvelle fenêtre ou le déposer dans une autre instance via IPC sûr. | Livré dans `7b08e7b` (`native_host_rs/src/win32_shell.rs` : `Ctrl+Shift+N` ou drag vertical `> 40 px` avec `SetCapture`, validation stricte `http`/`https`, lancement `xeno-shell.exe --url`; InPrivate déplacé sur `Ctrl+Shift+I`). | ✅ Livré v10.0 |
| #203 | **Évaluateur instantané omnibox (calculatrice, bases & unités)** : parseur récursif descendant pur Python sans `eval()` (`+ - * / ^ % ( )`, `0xff to dec`, `42 to bin`, `15% of 240`, `c/f`, `km/mi`, `kg/lb`, `m/ft`, `gb/mb`, `px/rem`) via `xeno_smart_ux.py`. | Absent : toute requête non-URL part directement vers le moteur de recherche. | ✅ Livré v8.1 |
| #204 | **Classement Frecency de l'omnibox (`score_frecency` / `rank_omnibox_frecency`)** : pondération déterministe fréquence × récence × saisie directe × favori pour remonter les destinations pertinentes en tête. | Les suggestions actuelles trient par ordre d'apparition brut. | ✅ Livré v8.1 |
| #205 | **Zoom texte seul & plancher de police minimal** : réglage par site augmentant uniquement `font-size` sans grossir les images/médias, plus taille minimale configurable (`min_font_px`) pour sites illisibles. | Livré dans `694bb24` (`xeno_ux_v10.py` : `SiteTypographyStore`, `build_text_zoom_js` échelle texte seule + plancher `min_font_px`). | ✅ Livré v10.0 |
| #206 | **Recherche dans la page avancée (Regex, Casse & Mot entier)** : extensions optionnelles à `Ctrl+F` avec surlignage compté, navigation rapide et garde anti-ReDoS (longueur et complexité bornées). | La recherche intégrée se limite à une sous-chaîne simple insensible à la casse. | ✅ Livré v8.1 |
| #207 | **Profils d'identité de formulaire chiffrés DPAPI** : fiches locales nom/adresse/email/téléphone protégées au repos via DPAPI avec pré-remplissage explicite sur action utilisateur (jamais silencieux). | Livré dans `694bb24` (`xeno_ux_v10.py` : `IdentityProfileStore` DPAPI Windows ou fallback authentifié PBKDF2-HMAC POSIX, écriture atomique, zéro champ clair). | ✅ Livré v10.0 |
| #208 | **Liste blanche anti-veille (`should_exempt_from_sleep`)** : protection explicite de `localhost`, `127.0.0.1`, `[::1]`, `meet.google.com`, `discord.com`, `teams.microsoft.com` et motifs utilisateur contre l'auto-sleep. | L'auto-sleep ne protège que l'onglet actif, épinglé ou audio. | ✅ Livré v8.1 |
| #209 | **Déplieur intelligent de redirections (`unwrap_redirect_url`)** : extraction directe et sûre des cibles derrière `google.com/url?q=`, `l.facebook.com/l.php?u=`, `out.reddit.com?url=`, `safelinks.protection.outlook.com?url=` et `youtube.com/redirect?q=` avec refus strict de schémas non-`http(s)`. | `strip_tracking_params` retire les paramètres de suivi mais ne déballe pas les URLs enveloppées. | ✅ Livré v8.1 |
| #210 | **Catégorisation auto des téléchargements & résolution de collisions** : classement par dossier (`Documents`, `Images`, `Audio`, `Vidéo`, `Archives`, `Code`, `Installeurs`) selon extension/MIME et renommage déterministe anti-écrasement (`resolve_download_collision`). | Tous les téléchargements tombent dans un dossier plat sans vérification de collision. | ✅ Livré v8.1 |
| #211 | **Bandeau intelligent d'URL détectée dans le presse-papiers** : suggestion discrète à l'ouverture d'un nouvel onglet lorsqu'une URL `https://` valide récente est présente dans le presse-papiers (jamais auto-naviguée). | Livré dans `694bb24` (`xeno_ux_v10.py` : `extract_clipboard_url_suggestion` filtrant `http`/`https`, rejet `javascript:`/`file:`/secrets/credentials). | ✅ Livré v10.0 |
| #212 | **Surcharge User-Agent & Client-Hints par domaine** : table d'overrides par origine (compatibilité intranets, anti-blocage navigateur) avec indicateur visuel dans Site Info. | Livré dans `694bb24` (`xeno_ux_v10.py` : `DomainUserAgentStore`, `UA_PRESETS`, `get_override` UA + `Sec-CH-UA`). | ✅ Livré v10.0 |
| #213 | **Mise en sourdine automatique des nouveaux onglets en arrière-plan** : politique opt-in bloquant l'audio des onglets ouverts par `Ctrl+Clic` tant qu'ils n'ont pas reçu le focus au moins une fois. | Le mute reste purement manuel après déclenchement sonore. | ✅ Livré v8.1 |
| #214 | **Récupération auto des brouillons de formulaires (`FormDraftStore`)** : sauvegarde locale bornée à TTL des champs texte longs par `origin + field`, refus strict lorsque `in_private=True` (`save_draft` retourne `False`). | Un crash ou rechargement accidentel détruit tout texte saisi. | ✅ Livré v8.1 |
| #215 | **Registre de gestionnaires de protocoles personnalisés** : gestion graphique des schémas `mailto:`, `tel:`, `magnet:`, `vscode:` avec confirmation explicite avant lancement d'app externe. | Livré dans `694bb24` (`xeno_ux_v10.py` : `ProtocolHandlerRegistry`, `BLOCKED_PROTOCOL_SCHEMES` bloquant `javascript:`/`file:`/`cmd:`/`vbscript:`). | ✅ Livré v10.0 |
| #216 | **Déduplicateur & réparateur de favoris hors-ligne** : normalisation d'URL (casse, trailing slash, tracking), fusion des doublons exacts et détection de dossiers vides ou URLs malformées sans aucun appel réseau. | Livré dans `696f2ad` (`deduplicate_and_repair_bookmarks` dans `xeno_power_features.py`) + bouton `Ctrl+Shift+O` (`host-integrator-v82`). | ✅ Livré v8.2 |
| #217 | **Préréglages CSS d'impression propre (`build_clean_print_css`)** : feuille `@media print` neutralisant navbars, sidebars, bandeaux fixes et publicités, avec marges et typographie lisibles. | L'impression native repose uniquement sur les styles `@media print` parfois absents des sites. | ✅ Livré v8.1 |
| #218 | **Sélecteur rapide de domaine (`Ctrl+Shift+G`)** : saut filtré sur les origines actuellement ouvertes et groupement instantané des onglets partageant le même domaine cible. | Livré dans `694bb24` (`xeno_ux_v10.py` : `filter_open_tabs_by_domain`), `7b08e7b` (`xeno-shell.exe` modale `Ctrl+Shift+G`) et `83c46e1` (`xeno_host_dialogs.py` `format_domain_switcher_text`). | ✅ Livré v10.0 |
| #219 | **Alertes de seuil mémoire par onglet (Watermark Alerts)** : seuils configurables (avertissement / critique) déclenchant une pastille discrète et un bouton « Mettre en veille » sans fermer l'onglet. | Livré dans `694bb24` (`xeno_ux_v10.py` : `TabMemoryWatermarkMonitor` `ok`/`warn`/`critical` + recommandations de mise en veille). | ✅ Livré v10.0 |
| #220 | **Reprise hors-ligne XVM au démarrage** : lorsque le réseau est indisponible au lancement, restauration automatique des onglets ouverts éligibles depuis leur dernière capture `xvm_mmap_vault.py` en bandeau explicite. | Livré dans `694bb24` (`xeno_ux_v10.py` : `recover_offline_tabs_from_xvm`). | ✅ Livré v10.0 |

### Pilier B — Rust `xeno-shell.exe` Deep Win32 Mastery (`#221`–`#240`)

| #ID | Titre & portée concrète | Écart réel constaté (`8e703cc`) | Statut |
|---|---|---|---|
| #221 | **Protocole de commandes bidirectionnel par Named Pipe** : canal IPC Win32 sécurisé (`PIPE_REJECT_REMOTE_CLIENTS`) permettant d'ouvrir des URLs, lister les onglets ou requêter l'état du shell Rust déjà actif. | Livré dans `2653c6d` (`native_host_rs/src/ipc.rs`, `--cmd` client/serveur rétrocompatible `--forward`). | ✅ Livré v8.2 |
| #222 | **Scoreur Frecency & calculatrice instantanée pure Rust** : évaluation arithmétique sans `eval` (`+ - * / ( ) %`, `0x` hex → décimal) et tri *frecency* affichés en haut du dropdown omnibox. | L'autocomplétion `#26` n'offre ni classement *frecency* ni calcul instantané. | ✅ Livré v8.1 |
| #223 | **Sélecteur d'onglets récemment fermés `Ctrl+Shift+H`** : modale native listant jusqu'à 25 onglets fermés avec restauration en 1 clic dans `win32_shell.rs`. | Manquant dans `native_host_rs/`. | ✅ Livré v8.1 |
| #224 | **Auto-scroll & fantôme visuel lors du drag d'onglets** : défilement automatique aux bords de la barre d'onglets et miniature semi-transparente suivant le curseur durant le réordonnancement. | Livré dans `7b08e7b` (`native_host_rs/src/win32_shell.rs` : timer auto-scroll bords + pilule fantôme `AlphaBlend` avec nettoyage GDI strict vérifié par `--smoke-gui`). | ✅ Livré v10.0 |
| #225 | **Liste blanche anti-veille & Task Manager `Shift+Esc`** : exemption des domaines protégés dans `store.rs` + modale native listant état actif/veille/privé/audio/crashes et actions Sleep/Close/Deduplicate. | `xl_xvm_pick_victim` est lié, mais sans liste blanche domaine ni vue Task Manager. | ✅ Livré v8.1 |
| #226 | **Déplieur de redirections & nettoyeur tracking pur Rust** : désenveloppage sûr (`google.com/url`, `l.facebook.com`, `out.reddit.com`, `safelinks`) et retrait `utm_*`/`fbclid`/`gclid`/`msclkid`/`mc_eid`/`igshid`/`si` avant toute navigation. | Absents de `native_host_rs/` en `v8.0.0`. | ✅ Livré v8.1 |
| #227 | **Allowlist Adblock par site & badge compteur live** : persistance `adblock_paused_hosts` dans `store.rs`, compteur des blocages par origine et bascule rapide barre d'outils / menu contextuel. | Pas de contrôle adblock par site dans `xeno-shell.exe`. | ✅ Livré v8.1 |
| #228 | **Reading List & snapshots de session dans `store.rs`** : modale `Ctrl+Shift+R` et sauvegarde/restauration de collections nommées d'onglets côté Rust pur. | Présents uniquement dans le module Python `xeno_power_features.py`. | ✅ Livré v8.1 |
| #229 | **Notes Scratchpad par domaine `Ctrl+Shift+E`** : éditeur modal Obsidian persistant les notes indexées par origine dans `store.rs`. | Absent de `win32_shell.rs`. | ✅ Livré v8.1 |
| #230 | **Jump List Windows native (`ICustomDestinationList`)** : tâches rapides sur l'icône taskbar (Nouvel onglet, Fenêtre InPrivate, Dernier domaine fermé, `--doctor`). | Livré dans `7b08e7b` (`native_host_rs/src/win32_shell.rs` + `main.rs` : `SetCurrentProcessExplicitAppUserModelID("Bahira.XenoBrowser")` dynamique via `shell32.dll` + `--jumplist` `task_count=4` : `new-tab`, `inprivate`, `ephemeral`, `offline-reader`). | ✅ Livré v10.0 |
| #231 | **Boutons souris matériels `XBUTTON1/2` & touches `WM_APPCOMMAND`** : navigation Back/Forward via boutons latéraux souris et touches multimédia `BROWSER_BACKWARD/FORWARD/REFRESH/STOP/HOME`. | Non gérés dans la WndProc de `win32_shell.rs`. | ✅ Livré v8.1 |
| #232 | **Rescaling dynamique `WM_DPICHANGED` dans `win32_shell.rs`** : recalcul à chaud des polices GDI, hauteurs de barre d'onglets, omnibox et zones WebView2 lors du changement d'écran. | Livré dans `2653c6d` (`win32_shell.rs`, rescaling live + recréation des polices). | ✅ Livré v8.2 |
| #233 | **Modale d'effacement des données `Ctrl+Shift+Delete`** : purge sélective (historique, téléchargements, zoom, dark-overrides, notes, cache) avec confirmation explicite côté Rust. | Livré dans `2653c6d` (`win32_shell.rs`, `store.rs`). | ✅ Livré v8.2 |
| #234 | **Proxy réseau / Tor via `ICoreWebView2EnvironmentOptions`** : injection des arguments `--proxy-server` / `--host-resolver-rules` au lancement de l'environnement WebView2 isolé. | Livré dans `2653c6d` (`wv2_bridge.c`, `--proxy-server`, UDP WebRTC non proxifié désactivé). | ✅ Livré v8.2 |
| #235 | **Capture d'écran native `CapturePreview` en Rust** : exposition COM dans `wv2_bridge.c` + écriture PNG directe dans `Downloads` sans dépendance Python. | Livré dans `2653c6d` (`wv2_bridge.c`, `Ctrl+Shift+P`, `shlwapi.dll` dynamique). | ✅ Livré v8.2 |
| #236 | **Traversée complète au clavier avec anneau de focus** : navigation `Tab`/`Shift+Tab`/`F6` entre barre d'onglets, boutons nav, omnibox et vue web avec contour Obsidian/Brass net. | Livré dans `2653c6d` (`win32_shell.rs`, `F6`/`Shift+F6`/`Alt+D` + bordure focus Warm Brass). | ✅ Livré v8.2 |
| #237 | **Sauvegarde `.bak` crash-safe & rollback auto du store** : écriture atomique doublée d'un fichier `.bak` vérifié et récupération automatique transparente si le JSON principal est tronqué ou corrompu. | `store.rs` écrit atomiquement mais ne conserve pas de copie de secours `.bak`. | ✅ Livré v8.1 |
| #238 | **Lecteur hors-ligne C99 XL-Engine (`Ctrl+Alt+R`)** : rendu direct du HTML courant via `xl_layout_paint_doc` lié statiquement dans un canvas DIB Win32 (`StretchDIBits`, fond Obsidian, texte bitmap net). | Le moteur XL-Engine est lié mais réservé au self-check et à `xl_xvm_pick_victim`. | ✅ Livré v8.1 |
| #239 | **Clamping multi-moniteurs `MonitorFromRect`** : vérification que le rectangle de fenêtre restauré intersecte une zone de travail valide (`MONITOR_DEFAULTTONEAREST`) pour éviter toute fenêtre hors écran. | Une géométrie sauvegardée après débranchement d'écran peut rester invisible. | ✅ Livré v8.1 |
| #240 | **CLI d'auto-diagnostic `--doctor`** : option dans `main.rs` vérifiant la présence de `WebView2Loader.dll`, le self-check des 7 kernels C99, l'écriture du dossier profil et l'intégrité `.bak` du store (`RUST_DOCTOR=PASS`). | Seuls `--self-check` et `--smoke-gui` existent dans `main.rs`. | ✅ Livré v8.1 |

### Pilier C — XL-Engine C99 Deep Layout, Selectors, Paint & Codecs (`#241`–`#260`)

| #ID | Titre & portée concrète | Écart réel constaté (`8e703cc`) | Statut |
|---|---|---|---|
| #241 | **Sélecteurs descendants et enfants directs (`A B`, `A > B`)** : extension `xl_css_match_style_ex` évaluant une chaîne d'ancêtres bornée (`"body>div.card>section"`) sans récursion ni allocation non bornée. | `xl_css.c` ne matchait que le sélecteur simple de l'élément cible. | ✅ Livré v8.1 |
| #242 | **Sélecteurs d'attributs CSS (`[attr]`, `=`, `^=`, `$=`, `*=`)** : matching direct sur la chaîne d'attributs HTML brute dans `xl_css_match_style_ex`. | Non supportés dans `xl_css.c`. | ✅ Livré v8.1 |
| #243 | **Couleurs W3C `hsl()`/`hsla()`, hex 3/4/8 chiffres & 30+ noms** : extension de `xl_css_parse_color` pour `#rgb`, `#rgba`, `#rrggbbaa`, conversion HSL→RGB sans libm et palette nommée standard (incl. `transparent`, `rebeccapurple`, `slategray`, `tomato`, `steelblue`, `amber`). | Restait explicitement ouvert après `#44` (`rgb()`/`rgba()` seuls livrés). | ✅ Livré v8.1 |
| #244 | **Évaluateur CSS `calc()` borné (`xl_css_eval_calc`)** : arithmétique itérative `+ - * /` combinant `px`, `%`, `em`, `rem` avec retour `0.0f` sûr sur division par zéro, overflow, NaN ou entrée malformée. | Absent de `kernels/xl_css.c`. | ✅ Livré v8.1 |
| #245 | **Flexbox avancé (`align-items`, `flex-grow`, `flex-wrap`)** : support de `flex-start`/`center`/`flex-end`/`stretch`, distribution de l'espace libre via `flex-grow` et retour à la ligne `flex-wrap: wrap` dans `xl_layout.c`. | Restait explicitement ouvert après `#49` (`row`/`column`/`gap`/`justify-content` seuls). | ✅ Livré v8.1 |
| #246 | **Support `opacity` & `visibility: hidden`** : modulation alpha `[0..1]` sur les boîtes et textes, et réservation de place sans peinture pour `visibility: hidden`. | Ignorés par `xl_layout.c` et `xl_paint.c`. | ✅ Livré v8.1 |
| #247 | **Alignement `text-align` & word-wrapping multi-ligne** : prise en charge `left`/`center`/`right` et découpe déterministe par mots dans la largeur de contenu des boîtes texte. | Le rendu texte 8×8 coupait à la bordure droite sans retour à la ligne. | ✅ Livré v8.1 |
| #248 | **Bordures par côté & `text-decoration: underline`** : largeurs indépendantes `border-top/bottom/left/right` et tracé de soulignement aligné sous la ligne de base bitmap. | Seule une bordure uniforme 4 côtés existait. | ✅ Livré v8.1 |
| #249 | **Hit-testing pur C99 (`xl_layout_hit_test`)** : résolution du nœud visible le plus haut sous `(px, py)` en ordre inverse du peintre (retourne index `>= 0` ou `-1`), NaN/NULL-safe. | Aucune API C99 de correspondance point → boîte. | ✅ Livré v8.1 |
| #250 | **Peinture ciseaux bornée (`xl_paint_boxes_clipped` / `xl_paint_text_clipped`)** : clipping strict sur `(clip_x, clip_y, clip_w, clip_h)` côté rasteriseur RGBA8 sans allocation. | `xl_paint_*` découpait uniquement au bord du framebuffer complet. | ✅ Livré v8.1 |
| #251 | **Marqueurs de listes `<ul>` / `<ol>`** : génération automatique des puces et numéros ordinaux dans les styles UA par défaut de `xl_layout.c`. | Les éléments `<li>` s'empilaient comme de simples blocs sans marqueur. | ✅ Livré v8.1 |
| #252 | **Règles UA `<hr>` & `<blockquote>`** : filet horizontal `1 px` pour `<hr>` et barre d'accent latérale gauche indentée pour `<blockquote>` en C99 pur. | Aucun rendu distinctif pour ces balises sémantiques. | ✅ Livré v8.1 |
| #253 | **Blit de défilement rapide (`xl_paint_scroll_blit`)** : décalage vertical sûr via `memmove` (borné à `[-fb_h, fb_h]`) pour ne repeindre que la bande entrante lors du scroll. | Tout scroll exigeait un effacement et un repeint complet du framebuffer. | ✅ Livré v8.1 |
| #254 | **Codec tuilé `XMG2` / `XMT1` 64×64** : découpe en tuiles indépendantes adressables pour décodage partiel des zones visibles dans la lane Reader/XVM. | Livré dans `6a0fc63` (`kernels/xeno_media_codec.c` : `XMT1` `xeno_media_tiled_bound`, `xeno_media_pack_tiled_image`, `xeno_media_unpack_tile`, tuiles partielles + CRC32, `95.1 MB/s` GCC / `47.2 MB/s` FTLC). | ✅ Livré v9.0 |
| #255 | **API DOM `xl_dom_query_selector_all`** : requête itérative C99 retournant jusqu'à `max_out` index de nœuds correspondant à un sélecteur tag/id/class/attribut sans récursion. | Livré dans `2c4a0a2` (`kernels/xl_dom.c`, `kernels/xeno_kernels.h`, `offsets_out` borné `cap`). | ✅ Livré v8.2 |
| #256 | **Matcher de règles URL dynamique C99 (`xl_url_rules_match`)** : évaluation mono-passe sans alloc d'une liste de règles EasyList simplifiées séparées par `\n` (`||domain^`, `@@||allow^`) dans `xl_html_shield.c`. | `xl_url_is_blocked` reposait sur un ensemble statique compilé. | ✅ Livré v8.1 |
| #257 | **Extracteur mono-passe `xl_dom_extract_meta`** : capture en un seul balayage C99 du `<title>`, `description`, `canonical` et `lang` pour pré-affichage ultra-rapide avant layout complet. | Livré dans `2c4a0a2` (`kernels/xl_dom.c`, `kernels/xeno_kernels.h`). | ✅ Livré v8.2 |
| #258 | **Gradient linéaire vertical (`xl_paint_gradient_v`)** : interpolation alpha-blendée entre `top_rgba` et `bot_rgba` via `xp_div255`, clippée framebuffer, préparant aussi les lignes anti-aliasées. | Seuls les remplissages unis existaient dans `xl_paint.c`. | ✅ Livré v8.1 |
| #259 | **Sous-commandes CLI `inspect` & `svg-boxes` + fix options** : résumé texte `XL_CLI_INSPECT|...`, export SVG filaire des boîtes et correction du parsing des drapeaux avant `-o` dans `tools/xeno_xl_cli.c`. | Le CLI ne gérait que `dom`, `css`, `shield`, `render` et confondait `--text` avant `-o`. | ✅ Livré v8.1 |
| #260 | **Corpus de fuzz différentiel GCC vs FTLC** : graines HTML/CSS/URL/calc dégénérées (profondeur extrême, entités cassées, NaN, overflow) rejouées sous ASan/UBSan et FTLC `0.4.28`. | Livré dans `2c4a0a2` (`tests/test_xl_differential_fuzz.py`, a détecté et corrigé une boucle infinie sur `>` parasite). | ✅ Livré v8.2 |

### Pilier D — Zero-Trust Security, Anti-Fingerprint & Forensics (`#261`–`#280`)

| #ID | Titre & portée concrète | Écart réel constaté (`8e703cc`) | Statut |
|---|---|---|---|
| #261 | **Notateur d'en-têtes de sécurité HTTP `A+`–`F` (`grade_security_headers`)** : scoring objectif de HSTS, CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, COOP/COEP avec liste `present`/`missing`/`findings`. | Aucun moteur quantitatif de notation des en-têtes n'existait. | ✅ Livré v8.1 |
| #262 | **Détecteur d'homographes IDN / Punycode mixte (`detect_homograph_spoof`)** : alerte sur préfixes `xn--` et mélanges de scripts (Latin + Cyrillique/Grec confusables) avec hôte décodé lisible. | `xeno_gsub_shield.py` analyse les glyphes OpenType, pas les noms d'hôtes Punycode mixtes. | ✅ Livré v8.1 |
| #263 | **Pare-feu d'URL / schémas / `userinfo` (`check_navigation_firewall`)** : blocage explicite de `javascript:`, `vbscript:`, `data:text/html`, URLs de phishing `user:pass@host` et caractères de contrôle/nuls. | La validation de schéma était dispersée sans module central réutilisable. | ✅ Livré v8.1 |
| #264 | **Garde Private-Network-Access & métadonnées cloud (`is_private_network_target`)** : blocage des requêtes d'origines publiques vers loopback, RFC1918, link-local et `169.254.169.254`. | Les gardes SSRF existaient sur les favicons, pas comme politique PNA générique. | ✅ Livré v8.1 |
| #265 | **Garde de bruit anti-fingerprint Canvas / Audio** : option opt-in par profil injectant une perturbation déterministe infime par origine sur `toDataURL`/`getChannelData` pour casser la corrélation inter-sites. | Livré dans `1ee3c56` (`xeno_privacy_v9.py` : `build_fingerprint_guard_js(enabled=False)`) + `a317cea` (`xeno-shell.exe` `store.rs` `fingerprint_guard` default `false`, checkbox Settings) ; câblage Python Wave 2 `host-integrator-v9`. | ✅ Livré v9.0 |
| #266 | **Assainisseur de presse-papiers anti *paste-jacking* & Bidi (`sanitize_clipboard_text`)** : suppression des contrôles bidi (`U+202A..U+202E`, `U+2066..U+2069`) / zero-width et détection de commandes shell multi-lignes (`curl ... | sh`, `powershell -enc`, `Invoke-Expression`). | Aucun filtre sur les contenus collés depuis des pages web. | ✅ Livré v8.1 |
| #267 | **Purgeur de cookies de *bounce tracking*** : suppression automatique des cookies déposés par des domaines de redirection intermédiaires jamais visités en première partie. | Livré dans `694bb24` (`xeno_privacy_v9.py` : `BounceTrackingDetector` `record_redirect`/`record_interaction`/`get_bounce_origins`/`build_bounce_purge_plan`). | ✅ Livré v10.0 |
| #268 | **Mode HTTPS-First Upgrade (`plan_https_upgrade`)** : réécriture systématique `http://` → `https://` sauf loopback, `.onion` et exceptions utilisateur explicites. | Aucune planification centralisée d'upgrade HTTPS-First. | ✅ Livré v8.1 |
| #269 | **Verrouillage automatique du coffre après inactivité** : minuterie configurable purgeant la clé/état déverrouillé en mémoire et masquant les champs TOTP/mots de passe après idle. | Livré dans `696f2ad` (`VaultSessionLock` dans `xeno_password_vault.py`) + câblage `Ctrl+Shift+M` (`host-integrator-v82`). | ✅ Livré v8.2 |
| #270 | **Codes de récupération & notes sécurisées dans le coffre** : nouveaux types d'entrées chiffrées DPAPI dédiés aux codes backup 2FA, clés SSH/API et notes confidentielles. | Livré dans `696f2ad` (`SecureNote`, `RecoveryCodeSet`, `SecureNotesStore` dans `xeno_password_vault.py`) + câblage `Ctrl+Shift+M` (`host-integrator-v82`). | ✅ Livré v8.2 |
| #271 | **Pré-contrôle hash / Authenticode des exécutables téléchargés** : inspection locale non-bloquante avant exécution signalant l'absence de signature et comparant l'empreinte aux listes de confiance locales. | Helper streaming SHA-256/SHA-512 & vérification temps constant livrés dans `696f2ad` (`compute_file_hashes`, `verify_file_checksum`, `xeno_security_audit.py`). *(Inspection Authenticode automatique pré-lancement ultérieure.)* | ✅ Livré v8.2 |
| #272 | **Enforceur de politique `Referrer-Policy`** : plafonnement configurable (`strict-origin-when-cross-origin`, `no-referrer` inter-domaines) indépendant des en-têtes serveurs trop permissifs. | Livré dans `694bb24` (`xeno_privacy_v9.py` : `VALID_REFERRER_POLICIES`, `enforce_referrer_header`, `build_referrer_policy_js`). | ✅ Livré v10.0 |
| #273 | **Moteur local de rejet auto des bandeaux cookies** : règles cosmétiques et sélecteurs de refus (« Tout refuser » / « Reject all ») sans appel à une API distante ni acceptation involontaire. | Livré dans `1ee3c56` (`xeno_privacy_v9.py` : `build_cookie_auto_reject_js(enabled=True)`, EN/FR/DE/ES rejet strict uniquement) + `a317cea` (`xeno-shell.exe` `cookie_auto_reject` default `true`, Settings) ; câblage Python Wave 2 `host-integrator-v9`. | ✅ Livré v9.0 |
| #274 | **Détecteur de double extension & tromperie RTL (`inspect_download_filename`)** : alerte sur `rapport.pdf.exe`, `photo.jpg.lnk`, override `\u202e`, extensions exécutables dangereuses (`.hta`, `.scr`, `.vbs`, `.bat`, `.ps1`, `.cmd`, `.msi`, `.exe`, `.lnk`) et incohérence MIME/extension. | Aucun contrôle sémantique du nom de fichier téléchargé. | ✅ Livré v8.1 |
| #275 | **Filtre Bloom anti-phishing hors-ligne (`PhishingBloomFilter`)** : structure `bytearray` compacte pur Python (`k=5` double hachage FNV-1a/SHA-256), chargement de flux et sérialisation binaire `save`/`load`. | Pas de filtrage local ultra-rapide par empreinte probabiliste. | ✅ Livré v8.1 |
| #276 | **Masquage d'énumération des périphériques WebRTC** : restriction des identifiants `mediaDevices.enumerateDevices` et fuite IP locale ICE en mode privacy strict. | Livré dans `694bb24` (`xeno_privacy_v9.py` : `build_webrtc_device_mask_js`, idempotent). | ✅ Livré v10.0 |
| #277 | **Workspaces éphémères *Burn-on-Close*** : profils temporaires stockés en répertoire jetable qui purgent intégralement historique, cookies, stockage site et brouillons dès la fermeture du workspace. | Livré dans `1ee3c56` (`xeno_privacy_v9.py` : `BurnOnCloseRegistry`) + `a317cea` (`xeno-shell.exe --ephemeral` temp `xeno_ephemeral_*`, validation anti-symlink/traversal, suppression RAII, `in_private` forcé) ; câblage Python Wave 2. | ✅ Livré v9.0 |
| #278 | **Audit SHA-256 des DLL/modules au démarrage** : vérification fail-closed d'un manifeste local des 7 DLL C99 et modules `mod_*.py` chargés avant exécution dynamique. | Livré dans `1ee3c56` (`xeno_privacy_v9.py` : `sha256_file_stream`, `generate_integrity_manifest`, `verify_integrity_manifest` via `hmac.compare_digest`) + `05b98e7` (`xeno_host_dialogs.py` formateurs) ; câblage Python Wave 2. | ✅ Livré v9.0 |
| #279 | **Assainisseur PDF profond (`sanitize_pdf_bytes`)** : clonage des pages via `pypdf` en retirant `/OpenAction`, `/AA`, `/Names -> /JavaScript` et actions XFA/JS d'`/AcroForm`, avec rapports `audit_before`/`audit_after`. | `xeno_pdf_shield.py` auditait déjà les PDF sans neutraliser structurellement les actions actives. | ✅ Livré v8.1 |
| #280 | **Rédacteur local zéro-fuite de secrets (`redact_secrets`)** : masquage déterministe de `ghp_*`, `github_pat_*`, `sk-*`, `AKIA[0-9A-Z]{16}`, `Bearer <tok>`, blocs PEM privés et `password=...` dans les URLs/logs. | Complémentaire à `#80` : aucun moteur générique d'anonymisation de secrets n'existait dans le dépôt. | ✅ Livré v8.1 |

### Pilier E — Reliability, Storage, Events & Fault Injection (`#281`–`#292`)

| #ID | Titre & portée concrète | Écart réel constaté (`8e703cc`) | Statut |
|---|---|---|---|
| #281 | **Stockage atomique versionné (`VersionedJsonStore` + `.bak`)** : écriture temp+replace avec `schema_version`, hook de migration, sauvegarde `.bak` automatique et récupération transparente si le fichier principal est corrompu. | Les stores JSON existants ne gèrent ni `schema_version` ni rollback `.bak` automatique. | ✅ Livré v8.1 |
| #282 | **Watchdog détecteur de blocage du thread UI** : fil léger mesurant la latence des *heartbeats* de la boucle WinForms/Win32 et journalisant la pile si un gel dépasse un seuil configurable. | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `UiHeartbeatWatchdog` `beat`/`start`/`stop`/`get_stalls`). | ✅ Livré v10.0 |
| #283 | **Bus d'événements typé thread-safe (`EventBus`)** : `subscribe`/`unsubscribe`/`emit` avec isolation stricte des exceptions abonnées afin qu'un listener défaillant ne bloque jamais la propagation. | Les sous-systèmes communiquent par callbacks ad hoc fortement couplés. | ✅ Livré v8.1 |
| #284 | **Télémétrie de latence locale p50/p95/p99 (`PerfTelemetry`)** : ring-buffer borné par métrique exposant `count`, `p50`, `p95`, `p99` et `max` sans jamais quitter la machine. | Aucune agrégation percentile locale des opérations clés (navigation, adblock, layout, IPC). | ✅ Livré v8.1 |
| #285 | **Porte de détection de fuite de handles GDI/USER (`GetGuiResources`)** : sonde de smoke test Windows vérifiant que l'ouverture/fermeture de N onglets et modales ne fuit ni GDI ni USER handles. | Livré dans `a317cea` (`xeno-shell.exe --doctor` + `--smoke-gui` 0 delta GDI/USER), `05b98e7` (`tools/verify_gui_v9.py` `gui_delta=0`/`user_delta=0`) et `1ee3c56` (`xeno_privacy_v9.py` `get_process_gui_resources`). | ✅ Livré v9.0 |
| #286 | **Suite de tests chaos & injection de fautes (`test_chaos_faults_v81.py`)** : scénarios JSON tronqué → recovery `.bak`, HTML/JSON-LD malformés, payloads surdimensionnés, abonnés `EventBus` hostiles, stress rédaction de secrets et contournements pare-feu. | Aucune suite chaos dédiée n'existait dans `tests/`. | ✅ Livré v8.1 |
| #287 | **Lecteur HTTP streaming borné** : utilitaire central imposant limite d'octets, timeout par chunk et arrêt immédiat sur `Content-Length` aberrant pour flux RSS, JSON, mises à jour et favicon. | Livré dans `e2416cc` (`xeno_security_audit.py` : `read_http_stream_bounded` borné octets/chunks/timeout). | ✅ Livré v10.0 |
| #288 | **Diff automatique de budget de taille d'artefacts en CI** : comparaison PR vs baseline de `xeno-shell.exe`, des 7 DLL C99 et des paquets PyInstaller/Inno Setup avec rapport Markdown synthétique. | Livré dans `83c46e1` (`tools/check_ci_budgets.py` + `.github/workflows/ci.yml` : `--baseline-json`/`--markdown`/`--json`, `xeno-shell.exe <= 960 000 B`, noyaux C99 `<= 300 000 B`). | ✅ Livré v10.0 |
| #289 | **Tests snapshots *golden* XSS / CSP** : vérification automatisée sur toutes les pages générées localement (`newtab`, `diagnostics`, viewer JSON/MD, erreurs) de l'absence d'injection non échappée et de la présence du `<meta>` CSP strict. | Livré dans `83c46e1` (`tests/test_v10_ci_budgets_and_golden.py`) et `694bb24` (`xeno_ux_v10.py` `audit_internal_page_csp_and_xss`). | ✅ Livré v10.0 |
| #290 | **Ramasse-miettes des caches obsolètes & fichiers `.tmp` orphelins** : balayage sûr au démarrage/veille purgeant les temporaires de téléchargement, `.tmp` atomiques abandonnés et vieilles vignettes dépassant un quota disque. | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `sweep_obsolete_caches` avec mode `dry_run`). | ✅ Livré v10.0 |
| #291 | **Outil diff/fusion de configuration de profils** : comparaison structurée de deux profils `settings.json` / règles adblock / bangs avec fusion interactive non destructive. | Livré dans `e2416cc` (`xeno_telemetry_v10.py` : `diff_profile_configs`, `merge_profile_configs`). | ✅ Livré v10.0 |
| #292 | **Arrêt propre `WM_QUERYENDSESSION` / `WM_ENDSESSION`** : drainage rapide des écritures atomiques, des brouillons et de la session avant fermeture/redémarrage Windows. | Livré dans `7b08e7b` (`native_host_rs/src/win32_shell.rs` : handlers `WM_QUERYENDSESSION`/`WM_ENDSESSION` flush atomique + purge éphémère). *(Handler WinForms `SessionEnding` câblé en Wave 2 `host-integrator-v10`.)* | ✅ Livré v10.0 |

### Pilier F — Agentic MCP v2, Structured Extraction & Parity (`#293`–`#300`)

| #ID | Titre & portée concrète | Écart réel constaté (`8e703cc`) | Statut |
|---|---|---|---|
| #293 | **MCP v2 — 6 nouveaux outils sûrs hors-ligne** : ajout à `mcp_server.py` de `xeno_security_audit`, `xeno_clean_url`, `xeno_eval_omnibox`, `xeno_extract_structured`, `xeno_adblock_test` et `xeno_feed_parse` en gardant les 7 outils v1 intact. | `mcp_server.py` se limitait à 7 outils de navigation/santé de base. | ✅ Livré v8.1 |
| #294 | **MCP `resources/list` & `resources/read`** : annonce `"resources": {}` dans `initialize` et exposition JSON-RPC en lecture seule de `xeno://shortcuts`, `xeno://diagnostics` et `xeno://audit-top200`. | Le serveur MCP n'exposait aucune ressource structurée. | ✅ Livré v8.1 |
| #295 | **Extracteur structuré de page (`extract_structured_page`)** : extraction bornée de `<title>`, OpenGraph (`og:*`), `<meta name="description">`, JSON-LD (`application/ld+json` via `json.loads` sûr), lien `canonical`, flux RSS/Atom et tableaux HTML. | Absent de la boîte à outils locale et de MCP. | ✅ Livré v8.1 |
| #296 | **Recettes d'automatisation déclaratives sûres (`run_recipe`)** : exécuteur d'étapes bornées (`strip_tracking`, `extract_structured`, `extract_links`, `extract_tables`, `redact_secrets`, `security_audit`) sans code arbitraire. | Aucune pipeline déclarative composable pour agents ou power-users. | ✅ Livré v8.1 |
| #297 | **Index de recherche unifié des connaissances locales** : requête fédérée unique sur favoris, Reading List, notes de domaine, historique, snapshots et archives XVM avec filtrage par source. | Livré dans `694bb24` (`xeno_smart_ux.py` : `UnifiedKnowledgeIndex`) et `83c46e1` (`xeno_host_dialogs.py` : `format_unified_search_*`). | ✅ Livré v10.0 |
| #298 | **Transformations de page / bookmarklets sûrs** : catalogue déclaratif sans `eval` distant (nettoyage des styles fixes, inversion contraste, extraction liens/images, surlignage termes clés). | Livré dans `694bb24` (`xeno_smart_ux.py` : `SAFE_PAGE_TRANSFORMS`, `get_safe_page_transform_js` 100 % statique, zéro `eval`/script distant). | ✅ Livré v10.0 |
| #299 | **Tableau de bord live `xeno://diagnostics` (`build_diagnostics_html`)** : page Obsidian & Warm Brass autonome listant versions, métriques, état des stores/DLL et santé sécurité (`html.escape` strict + `<meta>` CSP strict). | Aucune page interne centralisée de diagnostic style `chrome://version` / `about:support`. | ✅ Livré v8.1 |
| #300 | **Tests de contrat automatisés de parité Python ↔ Rust** : harnais vérifiant sur les mêmes vecteurs d'entrée (dépliage redirections, stripping tracking, calculatrice, scoring *frecency*, récupération `.bak`) des sorties strictement concordantes entre `xeno_smart_ux.py` et `xeno-shell.exe`. | Les deux shells implémentent des briques proches sans test de parité croisée. | ✅ Livré v8.1 |

---

## 3. Top 100 INÉDITS NICE TO HAVE (`#301`–`#400`)

### Catégorie 1 — Post-Quantum & Local-First Cryptography (`#301`–`#320`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #301 | **Protocole hybride ML-KEM + X25519 pour bundles `XSYNC3`** : enveloppe de chiffrement résistant aux ordinateurs quantiques pour l'export et la synchronisation de profils. | Post-Quantum & Crypto |
| #302 | **Signatures post-quantiques ML-DSA sur les manifestes de mise à jour** : double signature Ed25519 + ML-DSA vérifiée localement par `xeno_updater.py`. | Post-Quantum & Crypto |
| #303 | **Stockage des clés maîtresses lié au TPM 2.0 (Windows CNG)** : scellement matériel optionnel du coffre au-delà du profil utilisateur DPAPI standard. | Post-Quantum & Crypto |
| #304 | **Déverrouillage biométrique Windows Hello du coffre** : authentification empreinte/visage/PIN matériel pour révéler mots de passe et codes TOTP. | Post-Quantum & Crypto |
| #305 | **Pont d'audit matériel YubiKey / FIDO2 HMAC-Secret** : second facteur physique optionnel pour déchiffrer `XSYNC` ou verrouiller le coffre hors-ligne. | Post-Quantum & Crypto |
| #306 | **Journaux d'audit cryptographiques à arbre de Merkle** : journal local inviolable des accès au coffre, modifications de permissions et imports de modules. | Post-Quantum & Crypto |
| #307 | **Partage secret de Shamir (k-sur-n) pour récupération du coffre** : découpage de la phrase de récupération en parts papier/QR stockables séparément. | Post-Quantum & Crypto |
| #308 | **Générateur de clés PGP / age intégré aux formulaires** : signature/chiffrement ponctuel de messages texte ou fichiers sans extension tierce. | Post-Quantum & Crypto |
| #309 | **Alias d'identité mail jetables locaux déterministes** : génération locale d'alias par domaine mappée dans le coffre pour tracer les fuites. | Post-Quantum & Crypto |
| #310 | **Vérificateur local de transparence binaire (reproducible-build hash ring)** : comparaison multi-sources opt-in des empreintes SHA-256 de releases publiées. | Post-Quantum & Crypto |
| #311 | **Réplication CRDT chiffrée bout-en-bout des favoris et notes** : résolution déterministe sans conflit lors d'éditions hors-ligne simultanées sur plusieurs appareils. | Post-Quantum & Crypto |
| #312 | **Effacement cryptographique instantané par domaine (*crypto-shredding*)** : clé dédiée par origine permettant la destruction irréversible de tout son cache/stockage en supprimant une seule clé. | Post-Quantum & Crypto |
| #313 | **Mode coffre *duress* (mot de passe leurre)** : ouverture d'un coffre secondaire inoffensif distinct sans révéler la présence du coffre principal. | Post-Quantum & Crypto |
| #314 | **Scellement des instantanés `XVM` par signature Ed25519** : authentification de l'auteur et de l'intégrité d'archives web partagées entre collègues. | Post-Quantum & Crypto |
| #315 | **Vérification DANE / TLSA optionnelle** : recoupement local de la chaîne TLS avec des empreintes DNSSEC lorsque disponible. | Post-Quantum & Crypto |
| #316 | **Contrôle Certificate Transparency (SCT) détaillé** : alerte pédagogique lorsque la preuve CT d'un domaine sensible est absente ou anormale. | Post-Quantum & Crypto |
| #317 | **Enregistrement local de clés publiques SSH depuis GitHub/GitLab** : vérification de signature de commits ou tarballs consultés directement dans l'UI. | Post-Quantum & Crypto |
| #318 | **Coffre d'identifiants temporaires à auto-expiration** : mots de passe d'invités ou jetons CI effacés automatiquement après une durée ou un nombre de copies. | Post-Quantum & Crypto |
| #319 | **Générateur de secrets Diceware multilingue hors-ligne** : phrases secrètes mémorisables (FR/EN) avec calcul d'entropie exact et zéro dictionnaire externe. | Post-Quantum & Crypto |
| #320 | **Diagnostic mémoire anti-dump pour tampons sensibles** : verrouillage `VirtualLock` et mise à zéro explicite (`SecureZeroMemory` / `RtlZeroMemory`) des clés déchiffrées côté C99/Rust. | Post-Quantum & Crypto |

### Catégorie 2 — Scientific, Academic & Engineering Super-Powers (`#321`–`#340`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #321 | **Compositeur LaTeX / MathML pur C99 offline** : rendu de formules scientifiques `\frac`, `\sum`, `\int`, matrices directement dans la vue Reader sans MathJax externe. | Scientific & Engineering |
| #322 | **Traceur vectoriel local de courbes & CSV** : graphique interactif Zoom/Pan généré localement dès l'ouverture d'un fichier `.csv`/`.tsv` numérique. | Scientific & Engineering |
| #323 | **Gestionnaire bibliographique BibTeX / CSL / RIS intégré** : capture automatique des DOI/ISBN, dédoublonnage et export de bibliographies formatées. | Scientific & Engineering |
| #324 | **Inspecteur de fichiers Parquet / SQLite / DuckDB en lecture seule** : aperçu paginé local des schémas et lignes sans outil tiers. | Scientific & Engineering |
| #325 | **Calculatrice dimensionnelle avec analyse d'unités SI** : propagation automatique d'unités (`N/m^2` → `Pa`, `J/s` → `W`) dans la palette d'outils. | Scientific & Engineering |
| #326 | **Visualiseur local de carnets Jupyter (`.ipynb`) sans serveur** : rendu statique sécurisé des cellules Markdown, code et sorties graphiques embarquées. | Scientific & Engineering |
| #327 | **Lecteur natif de spécifications RFC / IETF / W3C** : détection automatique des sections, table des matières flottante et liens directs vers les références normatives. | Scientific & Engineering |
| #328 | **Visionneuse de structures chimiques SDF / MOL / SMILES 2D** : dessin vectoriel hors-ligne pour fiches chimie/bio consultées en mode Reader. | Scientific & Engineering |
| #329 | **Inspecteur de schémas moléculaires PDB minimaliste** : projection filaire interactive légère d'atomes pour lecture d'articles scientifiques. | Scientific & Engineering |
| #330 | **Comparateur diff textuel/JSON/AST de deux extraits** : mise en évidence côte-à-côte des différences structurelles entre deux versions d'une doc ou d'un JSON. | Scientific & Engineering |
| #331 | **Calculateur d'incertitudes & statistiques descriptives** : moyenne, médiane, écart-type, quantiles et régression linéaire rapide sur une colonne sélectionnée. | Scientific & Engineering |
| #332 | **Visionneuse locale de cartes GeoJSON / TopoJSON / GPX** : rendu vectoriel léger hors-ligne de tracés GPS et zones géographiques. | Scientific & Engineering |
| #333 | **Parseur / inspecteur de diagrammes Mermaid & PlantUML en mode local sûr** : prévisualisation SVG locale dans les pages Markdown sans CDN distant. | Scientific & Engineering |
| #334 | **Lecteur d'archives ZIP / TAR / WHL inspecteur** : navigation de l'arborescence interne d'une archive téléchargée avant toute extraction sur disque. | Scientific & Engineering |
| #335 | **Convertisseur d'encodages texte & fins de ligne** : détection/prévisualisation UTF-8, Latin-1, UTF-16, Shift-JIS et CRLF/LF sur documents locaux. | Scientific & Engineering |
| #336 | **Chronomètre de recherche & journal de sessions expérimentales** : association horodatée d'onglets consultés, hypothèses et résultats exportable en Markdown. | Scientific & Engineering |
| #337 | **Analyseur de lisibilité textuelle local** : indices Flesch/Gunning, densité terminologique et temps de lecture affiné FR/EN hors-ligne. | Scientific & Engineering |
| #338 | **Extraction automatique de constantes, équations et tableaux vers LaTeX** : copie prête à coller dans un article académique. | Scientific & Engineering |
| #339 | **Inspecteur de profils Flamegraph / Speedscope JSON** : navigation zoomable des piles d'appels exportées par des profileurs CPU. | Scientific & Engineering |
| #340 | **Bibliothèque de références hors-ligne Kiwix / ZIM (lecture basique)** : ouverture optionnelle d'archives Wikipédia/StackOverflow locales pour recherche 100 % déconnectée. | Scientific & Engineering |

### Catégorie 3 — Ultra-Low-Latency Silicon, Graphics & Audio (`#341`–`#360`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #341 | **Allocateur d'arène lock-free multi-threads pour `xl_layout`** : séparation mémoire par tâche sans contention mutex entre parse, layout et paint. | Silicon, Graphics & Audio |
| #342 | **Pipeline *double-buffered* sans déchirement dans le canvas DIB** : bascule atomique front/back buffer synchronisée VBlank pour un scroll XL-Engine parfaitement fluide. | Silicon, Graphics & Audio |
| #343 | **Cache de glyphes rasterisés à éviction LRU (atlas texture)** : stockage compact des glyphes déjà rendus pour éviter la re-rastérisation à chaque frame. | Silicon, Graphics & Audio |
| #344 | **Compression delta de tuiles inter-frames dans `xeno_media_codec`** : stockage différentiel des écrans quasi statiques lors de présentations ou lectures vidéo. | Silicon, Graphics & Audio |
| #345 | **Moteur audio C99 de rééchantillonnage polyphase** : lecture vitesse variable préservant la hauteur de voix sans artefacts sur podcasts et cours. | Silicon, Graphics & Audio |
| #346 | **Spectrogramme temps réel ultra-léger** : visualisation FFT C99 discrète pour diagnostic de flux audio et podcasts locaux. | Silicon, Graphics & Audio |
| #347 | **Profilage matériel PGO (*Profile-Guided Optimization*) sur `xeno-shell.exe`** : entraînement reproductible des chemins chauds Rust/C99 pour réduire encore latence et taille. | Silicon, Graphics & Audio |
| #348 | **Optimisation BOLT / ThinLTO sur les 7 DLL C99** : amélioration du placement de code chaud mesurée sur `bench_kernels_c99.c`. | Silicon, Graphics & Audio |
| #349 | **Gestion *huge pages* optionnelle pour `xvm_arena`** : réduction des défauts TLB lors de la navigation sur de très grandes archives XVM. | Silicon, Graphics & Audio |
| #350 | **Pré-chargement prédictif sur disque NVMe (DirectStorage/unbuffered I/O)** : lecture asynchrone des caches XVM volumineux sans saturer la RAM système. | Silicon, Graphics & Audio |
| #351 | **Ordonnancement *EcoQoS* Windows pour onglets endormis/arrière-plan** : abaissement explicite de priorité CPU/énergie des processus onglets non visibles. | Silicon, Graphics & Audio |
| #352 | **Détecteur de rafraîchissement écran variable (VRR 60/120/144/240 Hz)** : adaptation dynamique du budget frame pour les écrans haute fréquence et portables économes. | Silicon, Graphics & Audio |
| #353 | **Dithering ordonné sur gradients XL-Engine** : suppression du *color banding* sur les fonds sombres Obsidian à 8 bits par canal. | Silicon, Graphics & Audio |
| #354 | **Filtrage bilinéaire / Lanczos compact en C99 pur** : redimensionnement haute qualité des aperçus et miniatures `XMG2` sans dépendance Pillow. | Silicon, Graphics & Audio |
| #355 | **Support HDR / gestion colorimétrique ICC basique** : mappage de tons propre pour éviter les couleurs lavées ou brûlées sur écrans wide-gamut. | Silicon, Graphics & Audio |
| #356 | **Mesure de consommation énergétique estimée par onglet (CPU wakeups)** : indicateur Watt-relatif aidant à repérer les onglets gourmands sur batterie. | Silicon, Graphics & Audio |
| #357 | **Annulation d'écho & filtre passe-haut micro local** : nettoyage audio optionnel en lecture locale avant enregistrement de notes vocales. | Silicon, Graphics & Audio |
| #358 | **Pool de threads *work-stealing* pur C99 pour paralléliser les filtres `XMG2`** : exploitation des cœurs P/E modernes sans dépendance OpenMP. | Silicon, Graphics & Audio |
| #359 | **Émulateur de latence mémoire / budget cycle CI (Valgrind Callgrind/cachegrind)** : suivi des *cache misses* L1/LLC sur les boucles chaudes `xl_paint` et `xl_dom`. | Silicon, Graphics & Audio |
| #360 | **Chargement paresseux (`DELAYLOAD`) des DLL non critiques au boot** : démarrage minimal ultra-rapide ouvrant la fenêtre avant l'initialisation des codecs multimédias. | Silicon, Graphics & Audio |

### Catégorie 4 — Ergonomics, Accessibility & Multimodal Flow (`#361`–`#380`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #361 | **Synthèse tactile / stylet Windows Ink sur captures & Reader** : annotations manuscrites fluides avec sensibilité à la pression enregistrées en calque vectoriel local. | Ergonomics & Accessibility |
| #362 | **Mode daltonisme configurable (Protanopie, Deutéranopie, Tritanopie)** : filtres de correction visuelle par onglet ou globaux pour graphiques et tableaux. | Ergonomics & Accessibility |
| #363 | **Loupe d'écran intégrée à fort contraste (`Alt+Loupe`)** : zoom circulaire net autour du curseur sans perturber la mise en page du site. | Ergonomics & Accessibility |
| #364 | **Raccourcis mains libres / commandes vocales hors-ligne locales** : contrôle basique (« nouvel onglet », « onglet suivant », « lire la page ») via reconnaissance locale Windows. | Ergonomics & Accessibility |
| #365 | **Lecture synchronisée Braille / sortie structurée simplifiée** : export propre vers afficheurs Braille rafraîchissables via texte sémantique ordonné. | Ergonomics & Accessibility |
| #366 | **Pause / réduction stricte des GIFs et animations web** : blocage d'animation au premier cadre pour réduire surcharge cognitive et sensibilité vestibulaire. | Ergonomics & Accessibility |
| #367 | **Mode *Bionic Reading* local opt-in** : mise en gras algorithmique des premières syllabes en vue Reader pour accélérer le balayage visuel. | Ergonomics & Accessibility |
| #368 | **Contrôle de température couleur nocturne intégré (anti-lumière bleue)** : teinte chaude progressive appliquée uniquement aux pages web claires le soir. | Ergonomics & Accessibility |
| #369 | **Chronomètre Pomodoro & pauses visuelles 20-20-20 intégrés** : rappels discrets dans la barre de statut sans popups intrusifs. | Ergonomics & Accessibility |
| #370 | **Épinglage de fenêtre *Always-on-Top* et opacité réglable** : idéal pour garder une documentation ou un lecteur vidéo visible au-dessus d'un IDE. | Ergonomics & Accessibility |
| #371 | **Support natif des contrôleurs / manettes (mode salon / TV)** : navigation spatiale directionnelle et zoom grand écran depuis un gamepad XInput. | Ergonomics & Accessibility |
| #372 | **Navigation tactile multi-doigts (swipe Back/Forward, pinch zoom)** : gestes fluides sur trackpads de précision Windows et écrans tactiles. | Ergonomics & Accessibility |
| #373 | **Assistance à la dictée locale dans les champs texte longs** : transcription ponctuelle locale directement dans le bloc-notes ou brouillon sans cloud. | Ergonomics & Accessibility |
| #374 | **Affichage grand format des sous-titres en fenêtre séparée** : bande flottante lisible pour vidéos techniques et conférences. | Ergonomics & Accessibility |
| #375 | **Indicateur visuel d'orientation / carte mentale des onglets liés** : vue légère des redirections et domaines parents aidant à ne pas perdre le fil d'une recherche. | Ergonomics & Accessibility |
| #376 | **Profils d'espacement texte personnalisés (lettres, mots, lignes)** : réglages WCAG SC 1.4.12 mémorisables par domaine dans la vue Reader. | Ergonomics & Accessibility |
| #377 | **Mode lecture nocturne *AMOLED Pure Black* (`#000000`)** : variante à extinction réelle de pixels OLED distincte du thème Obsidian ardoise. | Ergonomics & Accessibility |
| #378 | **Capture rapide de pensée vocale liée à l'URL active** : mémo audio local compact `.xaud` rattaché aux notes du domaine courant. | Ergonomics & Accessibility |
| #379 | **Confirmation anti-fermeture intelligente pour formulaires modifiés** : alerte douce uniquement lorsqu'un `FormDraftStore` non vide serait abandonné sur fermeture fenêtre. | Ergonomics & Accessibility |
| #380 | **Prise en charge complète des langues RTL dans l'interface native** : inversion propre de la barre d'onglets, omnibox et icônes de navigation pour locales arabes/hébraïques. | Ergonomics & Accessibility |

### Catégorie 5 — Federation, Protocols & Dev Ecosystem (`#381`–`#400`)

| #ID | Titre & vision technique | Catégorie |
|---|---|---|
| #381 | **Client natif protocole Gemini (`gemini://`) & Gemtext** : navigateur minimal ultra-rapide et pur C99/Python pour l'écosystème léger sans tracking. | Federation & Protocols |
| #382 | **Support Gopher (`gopher://`) en mode texte pur** : exploration historique sans JS ni pixels via rendu direct XL-Engine. | Federation & Protocols |
| #383 | **Résolution de passerelle IPFS locale (`127.0.0.1:8080`)** : ouverture native des liens `ipfs://` et `ipns://` uniquement via nœud local opt-in vérifié. | Federation & Protocols |
| #384 | **Lecteur ActivityPub / Mastodon / Fediverse en vue propre** : prévisualisation hors-ligne des fils RSS/Atom ou JSON ActivityPub sans compte requis. | Federation & Protocols |
| #385 | **Client léger Matrix / IRC bridge opt-in en panneau latéral** : suivi discret de salons techniques OSS depuis le navigateur sans app Electron. | Federation & Protocols |
| #386 | **Support OPDS pour catalogues d'ebooks libres** : navigation et téléchargement de livres EPUB/PDF publics directement vers la Reading List. | Federation & Protocols |
| #387 | **Agrégateur OPML import/export pour flux RSS/Atom** : synchronisation portable des abonnements de veille entre lecteurs standards. | Federation & Protocols |
| #388 | **Serveur MCP en mode HTTP/SSE loopback authentifié par token** : alternative locale au transport stdio pour clients agents externes autorisés. | Federation & Protocols |
| #389 | **Mode *WebMCP* / schéma d'actions de page standardisé** : découverte sécurisée des actions structurées déclarées par une page avec validation explicite utilisateur. | Federation & Protocols |
| #390 | **Générateur de manifestes OpenSearch automatiques** : ajout en 1 clic de tout site exposant `opensearch.xml` comme Search Bang local. | Federation & Protocols |
| #391 | **Proxy SOCKS5/HTTP programmable local pour tests de dev** : règles de routage par domaine vers des serveurs locaux (`localhost:3000`, conteneurs Docker). | Federation & Protocols |
| #392 | **Détecteur de certificats dev locaux (mkcert / dev CA) avec badge distinct** : différenciation visuelle claire entre TLS public et autorité locale de développement. | Federation & Protocols |
| #393 | **Inspecteur de fichiers `/.well-known/`** : vérification rapide de `security.txt`, `openid-configuration`, `webfinger`, `change-password` et `assetlinks.json`. | Federation & Protocols |
| #394 | **Client WebSocket / SSE léger intégré à la palette dev** : test interactif de connexions temps réel avec journal horodaté et export JSONL. | Federation & Protocols |
| #395 | **Export automatique de documentation locale vers format Zensical / MkDocs** : transformation d'une collection de notes et clips de domaine en site statique navigable. | Federation & Protocols |
| #396 | **Pont *Read-It-Later* self-hosted (Wallabag / Linkding / Shaarli)** : synchronisation optionnelle bidirectionnelle avec les instances auto-hébergées de l'utilisateur. | Federation & Protocols |
| #397 | **Inspecteur & validateur d'en-têtes cache HTTP (`ETag`, `Cache-Control`, `Vary`)** : diagnostic immédiat pour développeurs web et administrateurs CDN. | Federation & Protocols |
| #398 | **Générateur de règles Adblock / uBlock interactif (« Element Picker »)** : sélection visuelle d'un bloc gênant créant automatiquement la règle cosmétique locale `domain##selector`. | Federation & Protocols |
| #399 | **Export de recettes déclaratives `#296` partageables et vérifiables** : fichiers JSON signables permettant à une équipe de partager des pipelines d'extraction sûrs sans code. | Federation & Protocols |
| #400 | **Catalogue de jeux de tests communautaires de non-régression web** : collection reproductible de pages HTML/CSS/SVG/PDF synthétiques permettant aux contributeurs de valider XENO hors-ligne. | Federation & Protocols |

---

## 4. Matrice d'Exécution Swarm v8.1.0

Répartition exacte des **`58 / 100`** items Must-Have inédits `✅ Livré v8.1` (`54` Wave 1 mergés sur `main` + `4` Wave 2 `host-integrator-v81`).

| Agent Swarm | Vague | Commit / Statut | `#IDs` inédits livrés | Livrables clés |
|---|---|---|---|---|
| **`auditor-inedits`** | Wave 1 | `dc763f9` (mergé) | Audit `#201`–`#400` | Audit delta `v8.0.0 → v8.1.0`, 100 Must-Have inédits + 100 Nice-to-Have inédits, 0 collision avec `#1`–`#200` |
| **`xl-engine-v81`** | Wave 1 | `c77177e` (mergé) | `#241`–`#253`, `#256`, `#258`, `#259` (**16**) | Sélecteurs descendants/enfants/attributs (`xl_css_match_style_ex`), `hsl()`/`hsla()`/hex 3-4-8/35 noms, `xl_css_eval_calc`, flex `align-items`/`flex-grow`/`flex-wrap`, `opacity`/`visibility`, word-wrap/`text-align`, bordures/underline/`ul`/`ol`/`hr`/`blockquote`, `xl_layout_hit_test`, peinture clippée, `scroll_blit`, gradient vertical, `xl_url_rules_match`, CLI `inspect`/`svg-boxes`, **`58 passed`**, **`ALL_PAGES_OK` (`0.40–1.55 ms`)**, GCC `-O3` ↔ FTLC `0.4.28` (`sink=4232537160`, FTLC gagne 6 kernels jusqu'à `2.70×`) |
| **`security-infra-mcp`** | Wave 1 | `acdf09d` (mergé) | `#203`, `#204`, `#208`–`#210`, `#214`, `#217`, `#261`–`#264`, `#266`, `#268`, `#274`, `#275`, `#279`, `#280`, `#281`, `#283`, `#284`, `#286`, `#293`–`#296`, `#299` (**26**) | `xeno_security_audit.py` (grader `A+`–`F`, IDN, pare-feu URL/PNA, paste-jacking/bidi, HTTPS-First, double-ext/RTL, Bloom phishing, `redact_secrets`), `xeno_smart_ux.py` (calc, frecency, never-sleep, redirect unwrapper, `FormDraftStore`, print CSS, `VersionedJsonStore` `.bak`, `EventBus`, `PerfTelemetry`, extraction structurée, `run_recipe`, `xeno://diagnostics`), `sanitize_pdf_bytes`, tests chaos, **MCP v2** (`13` outils + `3` ressources `xeno://*`), **`67 passed`**, `SELF-CHECK OK` |
| **`rust-shell-v81`** | Wave 1 | `e9c05b3` (mergé) | `#222`, `#223`, `#225`–`#229`, `#231`, `#237`–`#240` (**12**) | `xeno-shell.exe` **`698 KB` (`715 264 B`)**, **0 crate externe**, **`44/44 cargo test`**, `clippy -D warnings` propre, **`--doctor` (`RUST_DOCTOR=PASS`)**, calc/frecency, picker `Ctrl+Shift+H`, whitelist anti-sleep + Task Manager `Shift+Esc`, redirect unwrapper + tracking stripper, pause adblock par site + badge, Reading List/Snapshots/Notes, `XBUTTON1/2` + `WM_APPCOMMAND`, rollback `.bak`, lecteur C99 XL-Engine `Ctrl+Alt+R`, `MonitorFromRect` |
| **`host-integrator-v81`** | Wave 2 | En cours (parallèle) | `#201`, `#206`, `#213`, `#300` (**4**) + câblage UI Wave 1 | Connexion `xeno_security_audit.py` / `xeno_smart_ux.py` dans `xeno_native_host.py`, picker `Ctrl+Shift+H`, regex/casse `Ctrl+F`, `mute_background_tabs`, `xeno-browser.spec`, `.shift-left.json`, `tests/test_v81_integration.py` et contrat de parité `tests/test_parity_contract.py` |
| **`docs-release-v81`** | Wave 2 | Release `v8.1.0` | Sync release `v8.1.0` | Bump `8.1.0` / `v8.1.0` (`pyproject.toml`, `xeno_updater.py`, `tools/xeno_installer.iss`), sync `docs/XL_ENGINE_PLAN.md`, `docs/MASTER_AUDIT_TOP200_INEDITS_v8.1.md`, `README.md` |

> **Discipline de suivi** : **`100 / 100`** items Must-Have inédits (`#201`–`#300`) sont livrés en `v10.0.0`, tandis que les **`100 / 100`** items Nice-to-Have inédits (`#301`–`#400`, incl. `#386` OPDS) demeurent honnêtement en `☐ Backlog`. Seul **`#70` Authenticode externe** reste en `☐ Backlog` parmi les 200 Must-Have cumulés (**`199/200`**) ; les **`91 / 100`** Nice-to-Have restants de `v8.0` continuent d'être suivis dans [MASTER_AUDIT_TOP200_v8.md](MASTER_AUDIT_TOP200_v8.md) sans duplication.

### Delta Swarm `v8.2.0` (additions sur `#201`–`#400`)

| Agent Swarm | Commit / Statut | `#IDs` inédits livrés (`#201`–`#400`) | Livrables clés |
|---|---|---|---|
| **`sqlite-sync-sec`** | `696f2ad` (mergé) | `#216`, `#269`, `#270`, `#271` (**4**) | `deduplicate_and_repair_bookmarks`, `VaultSessionLock`, `SecureNote`/`RecoveryCodeSet`, `compute_file_hashes`/`verify_file_checksum` (`72 passed`, `ruff`/`mypy` Win+Linux 0 erreur) |
| **`rust-shell-v82`** | `2653c6d` (mergé) | `#221`, `#232`, `#233`, `#234`, `#235`, `#236` (**6**) | `xeno-shell.exe` **`780 KB` (`799 232 B`)**, 0 crate externe, **`58/58 cargo test`**, `clippy -D warnings` propre, `--doctor` & `--smoke-webview2` OK (`init_ms=1573.5`) : IPC `--cmd`, `WM_DPICHANGED`, Clear Data `Ctrl+Shift+Delete`, `--proxy-server`, `CapturePreview` PNG, `F6`/`Alt+D` focus ring |
| **`xl-engine-v82`** | `2c4a0a2` (mergé) | `#255`, `#257`, `#260` (**3**) | `xl_dom_query_selector_all`, `xl_dom_extract_meta`, fuzz différentiel `tests/test_xl_differential_fuzz.py` (bugfix boucle `>` parasite dans `xl_layout.c` & `xl_css.c`), **`71 passed`**, `ALL_PAGES_OK` (`0.43–1.98 ms`), GCC `-O3` ↔ FTLC `0.4.28` (`sink=4245073136`) |
| **`host-integrator-v82`** | `v8.2.0` (mergé) | Câblage UI `#216`, `#269`, `#270` | Câblage `Ctrl+Shift+O` dédup, `Ctrl+Shift+M` Vault v3 (`VaultSessionLock`, `SecureNotesStore`), `tests/test_v82_integration.py` |
| **`docs-release-v82`** | `v8.2.0` (mergé) | Sync release `v8.2.0` | Bump `8.2.0` / `v8.2.0`, sync docs (`#386` OPDS laissé honnêtement en `☐ Backlog`) |

### Delta Swarm `v9.0.0` (additions sur `#201`–`#400`)

| Agent Swarm | Commit / Statut | `#IDs` inédits livrés (`#201`–`#400`) | Livrables clés |
|---|---|---|---|
| **`release-ci-decomposer`** | `05b98e7` (mergé) | Formateurs `#265`/`#273`/`#277`/`#278` + QA `#285` | `tools/verify_gui_v9.py` (`GetGuiResources`, `gui_delta=0`, `user_delta=0`, `13 passed`), `xeno_host_dialogs.py` |
| **`privacy-v9`** | `1ee3c56` (mergé) | `#265`, `#273`, `#277`, `#278` (**4**) + helper `#285` | `xeno_privacy_v9.py` (`build_fingerprint_guard_js`, reject-only `build_cookie_auto_reject_js`, `BurnOnCloseRegistry`, `generate/verify_integrity_manifest`, `get_process_gui_resources`, `13 passed`) |
| **`rust-shell-v9`** | `a317cea` (mergé) | `#285` (**1**) + impl. shell `#265`/`#273`/`#277` | `xeno-shell.exe` **`837 KB` (`857 088 B`)**, 0 crate externe, **`71/71 cargo test`**, `--ephemeral`, `cookie_auto_reject`/`fingerprint_guard`, `--doctor` (`gdi_objects=0`, `user_objects=1`), `--smoke-gui` PASS |
| **`xl-engine-v9`** | `6a0fc63` (mergé) | `#254` (**1**) | `XMT1` 64×64 (`xeno_media_codec.c`, `95.1 MB/s` GCC / `47.2 MB/s` FTLC), 24 kernels GCC 15.2 vs FTLC `0.4.28` (`sink=4245305704`), `15 passed` |
| **`host-integrator-v9`** | En cours (parallèle) | Câblage UI `#265`, `#273`, `#277`, `#278`, `#285` | Intégration `xeno_privacy_v9.py`, `tests/test_parity_contract.py` `v9.0.0`, `tests/test_v9_integration.py` |
| **`docs-release-v9`** | Release `v9.0.0` | Sync release `v9.0.0` | Bump `9.0.0` / `v9.0.0`, sync docs (`#386` OPDS et `#301`–`#400` laissés honnêtement en `☐ Backlog`) |

### Delta Swarm `v10.0.0` (additions sur `#201`–`#400`)

| Agent Swarm | Commit / Statut | `#IDs` inédits livrés (`#201`–`#400`) | Livrables clés |
|---|---|---|---|
| **`ci-bench-qa-v10`** | `83c46e1` (mergé) | `#288`, `#289` (**2**) + formateurs `#218`/`#297` | `tools/check_ci_budgets.py`, `.github/workflows/ci.yml`, `xeno_host_dialogs.py` (CSP stricte + 6 formateurs v10), `tests/test_v10_ci_budgets_and_golden.py` (`28 passed`, `CI_YAML_OK`) |
| **`privacy-ux-v10`** | `694bb24` (mergé) | `#205`, `#207`, `#211`, `#212`, `#215`, `#218`, `#219`, `#220`, `#267`, `#272`, `#276`, `#297`, `#298` (**13**) + audit `#289` | `xeno_privacy_v9.py` (`BounceTrackingDetector`, `Referrer-Policy`, WebRTC mask), `xeno_ux_v10.py` (stores UX v10 + `audit_internal_page_csp_and_xss`), `xeno_smart_ux.py` (`UnifiedKnowledgeIndex`, `SAFE_PAGE_TRANSFORMS`), `42 passed`, `ruff`/`mypy` Win+Linux 0 erreur |
| **`reliability-v10`** | `e2416cc` (mergé) | `#282`, `#287`, `#290`, `#291` (**4**) | `xeno_telemetry_v10.py` (`UiHeartbeatWatchdog`, `sweep_obsolete_caches`, `diff_profile_configs`/`merge_profile_configs`), `xeno_security_audit.py` (`read_http_stream_bounded`), `53 passed, 4 skipped` |
| **`rust-shell-v10`** | `7b08e7b` (mergé) | `#202`, `#224`, `#230`, `#292` (**4**) + modale `#218` | `xeno-shell.exe` **`871 KB` (`891 904 B`)**, 0 crate externe, **`84/84 cargo test`**, `clippy -D warnings` 0 warning, tab detach (`Ctrl+Shift+N`/drag `>40 px`), auto-scroll/ghost, AUMID/Jump List (`--jumplist`), `WM_QUERYENDSESSION`/`WM_ENDSESSION`, `Ctrl+Shift+G` |
| **`host-integrator-v10`** | En cours (parallèle) | Câblage UI Wave 1 + `v10.0.0` | Intégration `xeno_telemetry_v10.py`, `xeno_ux_v10.py`, `xeno_privacy_v9.py`, `xeno_smart_ux.py`, `SessionEnding`, `tests/test_parity_contract.py` & `tests/test_v10_integration.py` |
| **`docs-release-v10`** | Release `v10.0.0` | Sync release `v10.0.0` | Bump `10.0.0` / `v10.0.0`, sync docs (`100/100` Must-Have inédits livrés, `#386` OPDS et `#301`–`#400` laissés honnêtement en `☐ Backlog`) |
