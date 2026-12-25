# XENO-Browser vs Chrome — écart UI/UX (2026-12-23)

> Audit de l'hôte natif (`xeno_native_host.py`). ✅ fait ce jour, ◐ partiel, ☐ pas fait.

## 1. Ce que Chrome a, et où on en est

| Domaine | Fonction Chrome | XENO | Détail |
|---|---|---|---|
| Omnibox | Autocomplétion historique | ✅ | Liste déroulante sous la barre d'URL (↑/↓, Entrée, Échap), 8 suggestions max, dédupliquées, alimentée par `DailyDriverStore.list_history` |
| Omnibox | Indicateur de sécurité | ✅ | Cadenas/éclair/avertissement déjà présent (`_update_lock`) |
| Omnibox | Étoile favori | ✅ | Bouton ★ avec état visuel actif « déjà en favori » (`_update_star_btn`) |
| Onglets | Barre horizontale en haut (style Chrome) | ✅ | `top_tab_bar` (`Ctrl+Shift+U` + case Paramètres `top_tabs_visible`), pastille workspace avec icône vectorielle (`btn_top_ws`), boutons `<`/`>` de défilement sur overflow, double-clic `+`, favicons synchronisés avec la barre latérale |
| Onglets | Onglets épinglés compacts | ✅ | `format_tab_badge` (`📌`), `compute_top_tab_widths` (`pin_w=58`), `toggle_pin_and_reorder` (réordonnancement stable + protection `×`/clic-milieu) |
| Onglets | Fermer au clic-milieu | ✅ | `MouseDown` bouton du milieu (désactivé sur onglets épinglés) |
| Onglets | Réorganiser par drag & drop | ✅ | Seuil 6 px en barre latérale **et** barre horizontale en haut (`TOP_BAR_DRAG_REORDER=PASS` vérifié en GUI réelle) |
| Onglets | Menu contextuel complet | ✅ | `Épingler`, `Détacher en PiP flottant`, `Couper/Rétablir le son`, `Copier l'URL`, `Fermer les onglets à droite` (`indices_to_close_right`), `Fermer les autres onglets` (`indices_to_close_others`, épargne les épinglés) |
| Onglets | Info-bulles (`ToolTip`) | ✅ | `tab_tooltip` partagé sur boutons nav, `+`, pastille workspace et chaque onglet (libéré dans `_on_closing`) |
| Onglets | Indicateur muet + privé | ✅ | Badges composés via `format_tab_badge` (Muted + Private ne se masquent jamais) + `CoreWebView2.IsMuted` |
| Onglets | Aperçu au survol | ☐ | Nécessiterait des captures live par onglet |
| Onglets | Groupes d'onglets | ☐ | Architecture par workspaces différente (choix assumé) |
| Clavier | Ctrl+T/W/L/R, Ctrl+Tab, Ctrl+Shift+Tab, Ctrl+1..9, Ctrl++/`-`/0, Alt+←/→, F5, Échap (stop), Ctrl+D, Ctrl+Shift+T/N/B/P/U, Ctrl+F/P/H/J/K, Ctrl+, , Ctrl+\\ | ✅ | Ajoutés : Ctrl+R, Ctrl+Shift+Tab, Ctrl+1..9, `Ctrl++`/`Ctrl+-`/`Ctrl+0`, Alt+←/→, Échap, Ctrl+D, **`Ctrl+Shift+U` (afficher/masquer la barre d'onglets en haut)** ; F5 réveille un onglet dormant ; correctif `AltGr` AZERTY (`Ctrl+Alt` ignoré) |
| Clavier | `Ctrl+Shift+Suppr` (données) | ✅ | Ouvre `open_clear_data_dialog` (également accessible via Paramètres) |
| Barre d'état | URL survolée | ✅ | `hover_bar` en bas de fenêtre avec filtrage des caractères bidi |
| Téléchargements | Progression / contrôle | ✅ | Dialogue `Ctrl+J` avec rafraîchissement live, `%`, boutons `Cancel` et `Retry`, et confirmation pour exécutables (étagère persistante optionnelle) |
| Permissions | Bulle par site + gestion | ✅ | Handler + store + dialogue Permissions Manager (`open_permissions_dialog`) avec presets (`camera`, `microphone`, `geolocation`, `notifications`, `clipboardread`, `autoplay`, `localfonts`, `midi`) |
| Réseau privé | Paramètres Network Privacy | ✅ | `xeno_network_profile.py` : `Test Proxy`, `Detect WARP`, `HONEST_TOR_WARNING`, `CoreWebView2EnvironmentOptions` par workspace |
| Profil | Avatar / menu profil | ☐ | Workspaces jouent ce rôle |
| Fenêtre | Nouvelle fenêtre (Ctrl+N) | ☐ | Mono-fenêtre par conception |
| Session | Restauration après crash | ✅ | Restauration complète jusqu'à 24 onglets (dormants) + prompt `should_prompt_session_restore` |
| Find | Barre de recherche avec compteur | ✅ | Barre sombre XENO `Ctrl+F` (`find_bar`, `build_find_in_page_js`, `CSS.highlights`), compteur live `i / N`, `Entrée`/`Shift+Entrée`, `Échap` |
| Autres | Sync cloud, extensions, services Google | ☐ | Hors périmètre assumé |

## 2. Ce qui a été corrigé aujourd'hui (header + intégration)

| Problème | Correctif |
|---|---|
| Icônes absentes dans l'exe (build `--windowed` sans Pillow) | Spec canonique trackée `xeno-browser.spec` (Pillow, `pypdf`, 5 assets, `modules/*.py`, 3 libs C99, `upx=False`) ; toutes les icônes vectorielles rendent |
| Boutons clairs au survol sur fond sombre | `MouseOverBackColor`/`MouseDownBackColor` sombres explicites dans `make_btn` |
| Boutons rognés à droite de la barre d'URL | Layout manuel déterministe : contrôles de gauche, barre d'URL extensible, contrôles de droite ancrés au bord droit (aucun bouton ne peut plus être rogné) |
| Fenêtre restaurée plus grande que l'écran (boutons hors champ) | Bornes restaurées clampées à `Screen.PrimaryScreen.WorkingArea` |
| Sons | `ui_sounds` (défaut activé) : son système court à l'ouverture/fermeture d'onglet, case dans Paramètres |

## 3. Vérifié en GUI réelle & restes non vérifiés (2026-12-23)

- ✅ **Vérifié en GUI réelle Windows 10 (DPI 1.75×, captures inspectées)** :
  - Fenêtre principale `Unified Native Host` + WebView2 : rendu sombre, icônes vectorielles Pillow nettes, `0` bouton rogné (`btn_hub` élargi `62 → 76` pour éviter `H...`), étoile favori grise/or.
  - **Drag & drop des onglets à la souris** : `ALPHA_TAB` / `BETA_TAB` réordonnés en direct (`Y=500 → Y=430`), surbrillance or maintenue au survol sur l'onglet actif.
  - **PiP flottant** : ouverture `TopMost: ON`, `100%`, `Retour onglet`, rendu live de `BETA_TAB`, barre de titre sombre DWM + icône XENO (`HandleCreated` + `DwmSetWindowAttribute` 64-bit safe).
  - **Paramètres + Network Privacy** : barre de titre sombre DWM + icône XENO, champs pré-remplis, bascule `tor` → `socks5h://127.0.0.1:9050` + avertissement `HONEST_TOR_WARNING` complet affiché sans rognage.
  - **Audio** : périphérique `Realtek High Definition Audio(SST)` actif (`OK`), clic `btn_jingle` sans erreur et `System.Media.SoundPlayer` sur `assets/xeno_jingle.wav` (`AUDIO_SOUNDPLAYER_OK=True`).
  - **Résilience (testé en réel, 2026-12-23 & 2026-12-25)** : les 3 processus renderer WebView2 ont été tués pendant que l'app tournait → `PROCESS FAILED … RenderProcessExited` journalisé, onglet rechargé (`ALPHA_TAB` revenu), application restée vivante ; navigation vers un port fermé → page d'erreur sombre XENO (`build_offline_error_html`, URL échappée, bouton *Retry*) et URL conservée dans la barre/session. Round 4 ajoute `should_auto_reload_process_failed` (ignore `Terminated` / `GpuProcessExited` / fermeture, max 3 reloads / 30 s) et `should_show_offline_error_page` (stoppe la boucle `NavigateToString`).
  - **Barre d'onglets en haut style Chrome (2026-12-25, DPI 1.75×, 2256×1434)** : testée avec barre latérale ouverte **et** repliée via clic sur `btn_sidebar` (`CLIPPED_BUTTONS=0`, `CLIPPED_BUTTONS_NO_SIDEBAR=0`), pastille `Perso` à icône vectorielle sans emoji en double, favicons synchronisés, drag & drop horizontal validé (`BETA_TAB` déplacé à gauche d'`ALPHA_TAB`, `TOP_BAR_DRAG_REORDER=PASS`), **0 `NAV ERR`** et **0 stderr** à l'arrêt.
- **Non vérifié** :
  - Audibilité physique du jingle (haut-parleurs non écoutés dans cette session) ; les sons UI utilisent `System.Media.SystemSounds` (sons Windows).
  - Test manuel complet de tous les menus contextuels, permissions caméra/micro, impression `Ctrl+P`, et navigation `.onion` avec `tor.exe`.
