# M1 — Inventaire vérifié de l'API HTTP locale

**Périmètre** : API HTTP locale de `xeno_browser.py` (classe `BrowserHandler` l.2474, `BrowserServer` l.2880)
et tests qui l'appellent. **Méthode** : lecture seule du code et des tests, aucun serveur lancé,
aucune requête réseau, aucun chiffre mesuré. Ancre de reproductibilité : commit `d96ef87`
(`xeno_browser.py` et les 3 fichiers de test sont propres dans `git status` ; `docs/goal/` est non suivi).

Chaque affirmation ci-dessous cite `fichier:ligne`. Les formes « body/réponse » sont celles que le code
sérialise ; les détails internes des helpers hors périmètre sont listés en section 3.

---

## 1. Tableau des routes

Légende token : **oui** = `X-Xeno-Token` exigé ; **non** = aucun contrôle de token sur cette route.
Le contrôle `Host` s'applique à **toutes** les requêtes, GET comme POST (`xeno_browser.py:2596`, `:2704`).
`Origin` n'est contrôlé que sur les POST (`xeno_browser.py:2707`).

### 1.1 GET (`do_GET`, `xeno_browser.py:2595-2701`)

Body max : **n/a** — `do_GET` ne lit jamais le corps (`xeno_browser.py:2595-2701`, aucun `rfile.read`).

| Route | Méthode | Token | Body max | Body JSON | Réponse JSON | Preuve |
|---|---|---|---|---|---|---|
| `/`, `/index.html` | GET | non | n/a | aucun | HTML (`text/html; charset=utf-8`) avec le token embarqué (meta échappée + JS échappé) | `xeno_browser.py:2612-2614`, `:2463-2471` ; test `tests/test_core_security_hardening.py:43-55`, `:524-529` |
| `/assets/xeno_icons_sheet.png` | GET | non | n/a | aucun | PNG (`image/png`) ou 404 `{"error":"asset missing"}` | `xeno_browser.py:2615-2622` ; test `tests/test_xeno_browser.py:126-127` |
| `/assets/xeno_jingle.wav` | GET | non | n/a | aucun | `audio/wav` (xaud natif ou wav) ou 404 `{"error":"jingle missing"}` | `xeno_browser.py:2623-2645` |
| `/api/downloads` | GET | **oui** | n/a | aucun | `{"download_dir": str, "items": …}` | `xeno_browser.py:2646-2647`, liste auth `:100`, contrôle `:2608-2610` ; test `tests/test_core_security_hardening.py:563-576` |
| `/api/modules` | GET | **oui** | n/a | aucun | `{"profile": …, "modules": …}` | `xeno_browser.py:2648-2649`, `:103`, `:2608-2610` ; test `tests/test_core_security_hardening.py:563-576` |
| `/api/prefs` | GET | **oui** | n/a | aucun | `engine.prefs.get()` sérialisé | `xeno_browser.py:2650-2651`, `:98`, `:2608-2610` ; test `tests/test_core_security_hardening.py:563-576` |
| `/api/update-check` | GET | non | n/a | aucun | `check_latest_release(...)` ou repli `{"current", "latest_tag", "update_available"}` | `xeno_browser.py:2652-2657` (absent de `AUTH_REQUIRED_GET_PATHS` `:97-104`) |
| `/api/search?q=…` | GET | **oui** | n/a | aucun | `{"query": q, "results": …}` | `xeno_browser.py:2658-2662`, `:101`, `:2608-2610` ; tests `tests/test_v6_unified_host.py:210-216`, `tests/test_core_security_hardening.py:563-576` |
| `/api/sessions` | GET | **oui** | n/a | aucun | `engine.recorder.summary()` sérialisé | `xeno_browser.py:2663-2664`, `:99`, `:2608-2610` ; test `tests/test_core_security_hardening.py:563-576` |
| `/api/xvm` | GET | **oui** | n/a | aucun | `arena.stats()` + `prefetched_count` + `total_blocked` | `xeno_browser.py:2665-2670`, `:102`, `:2608-2610` ; test `tests/test_core_security_hardening.py:563-576` |
| `/api/health` | GET | non | n/a | aucun | `{"status":"ok","version","profile","modules_loaded","xeno_media","xl_browser","xl_html_shield","url_shield"}` | `xeno_browser.py:2671-2699` (absent de `:97-104`) ; tests `tests/test_core_security_hardening.py:553-560`, `tests/test_v6_unified_host.py:219-221` |
| chemin de `POST_ONLY_PATHS` (`:80-95`) | GET | non (405 avant le contrôle token) | n/a | aucun | 405 `{"error":"method not allowed"}` + en-tête `Allow: POST` | `xeno_browser.py:2600-2607` ; test `tests/test_core_security_hardening.py:58-65` |
| tout autre chemin | GET | non | n/a | aucun | 404 `{"error":"not found"}` | `xeno_browser.py:2700-2701` |

Note : le chemin est parsé sans la query (`urllib.parse.urlparse(self.path).path`, `xeno_browser.py:2599`),
donc `/api/search?q=x` est bien routé sur `/api/search` (liste auth `:101`).

### 1.2 POST (`do_POST`, `xeno_browser.py:2703-2877`)

Ordre des contrôles avant tout traitement : Host (`:2704-2706`) → Origin (`:2707-2709`) → token si
`path.startswith("/api/")` (`:2711-2713`) → lecture du corps (`:2714-2717`). Le corps est lu **avant** le
dispatch : même un chemin inconnu subit les limites de taille (`:2714-2715`).

Body max : `_POST_MAX_LENGTHS` = 4 MiB pour `/api/ingest-dom` (`:107`), 4 MiB + 65536 pour
`/api/sync/import` (`:108`) ; **65536 octets** par défaut pour tous les autres POST (`:110`).
Absence de `Content-Length` ou `Content-Length: 0` → corps traité comme `b"{}"` (`:2560-2562`, `:2571-2572`).

| Route | Méthode | Token | Body max | Body JSON (champs lus) | Réponse JSON | Preuve |
|---|---|---|---|---|---|---|
| `/api/navigate` | POST | **oui** | 65536 | `{"url": str, "scroll_y": float, "view_h": float, "bypass_cache": bool}` (défauts `""`, `0.0`, `820.0`, `false`) | résultat de `engine.navigate()` : clés de 1er niveau `url,title,from_xvm,fetch_ms,raw_html_bytes,blocked_count,bloat_stripped_pct,link_count,media,pack_meta,reading_stats,diagnostics,xl,blocks,xvm` ; toute exception → 502 `{"error":"<Type>: <msg>"}` | `xeno_browser.py:2719-2731` ; réponse `:1161-1185` ; tests `tests/test_xeno_browser.py:145-155`, `tests/test_v6_unified_host.py:51-60` |
| `/api/prefetch` | POST | **oui** | 65536 | `{"url": str}` (défaut `""`) | `{"queued": bool}` ; erreur → 400 `{"error": str}` | `xeno_browser.py:2732-2738` ; tests `tests/test_xeno_browser.py:130-137`, `tests/test_core_security_hardening.py:68-74`, `:85-95`, `:97-116`, `:578-597` |
| `/api/ingest-dom` | POST | **oui** | **4 MiB** (`:107`) | `{"url": str, "html": str, "title"?: str}` (défauts `https://live.local`, `""`, titre tronqué à 160) | `{"ingested": true, "url", "blocks": int, "pack_meta"}` ; erreur → 400 `{"error": str}` | `xeno_browser.py:2739-2753` ; tests `tests/test_v6_unified_host.py:39-48`, `tests/test_core_security_hardening.py:599-606` |
| `/api/index-snippet` | POST | **oui** | 65536 | `{"url": str, "title"?: str, "text": str}` (titre défaut = url, tronqué 160 ; texte tronqué 4000) | `{"indexed": true, "url", "pack_meta"}` ou `{"indexed": false}` si URL non http(s) ou texte vide ; erreur → 400 `{"error": str}` | `xeno_browser.py:2754-2787` ; tests `tests/test_core_security_hardening.py:118-135`, `tests/test_v6_unified_host.py:199-207` |
| `/api/update-apply` | POST | **oui** | 65536 | aucun champ lu (corps ignoré) | résultat de `apply_self_update(...)` ; erreur → 400 `{"updated": false, "reason": str}` | `xeno_browser.py:2788-2803` ; 405 en GET testé `tests/test_core_security_hardening.py:58-65` |
| `/api/download` | POST | **oui** | 65536 | `{"url": str}` (défaut `""`) | item renvoyé par `engine.downloads.save_bytes(...)` ; erreur → 400 `{"error": str}` | `xeno_browser.py:2804-2818` ; 405 en GET testé `tests/test_core_security_hardening.py:58-65` |
| `/api/prefs/pin` | POST | **oui** | 65536 | `{"url": str, "title": str}` (défauts `""`) | résultat de `engine.prefs.toggle_pin_offline(...)` | `xeno_browser.py:2819-2825` |
| `/api/sync/export` | POST | **oui** | 65536 | `{"passphrase": str}` (défaut `""`) | `{"ok": true, "bundle": …}` ; erreur → 400 `{"ok": false, "error": str}` | `xeno_browser.py:2826-2832` ; 405 en GET testé `tests/test_core_security_hardening.py:58-65` |
| `/api/sync/import` | POST | **oui** | **4 MiB + 65536** (`:108`) | `{"bundle": str, "passphrase": str}` (défauts `""`) | `{"ok": true, "prefs": …}` ; erreur → 400 `{"ok": false, "error": str}` | `xeno_browser.py:2833-2840` |
| `/api/modules/toggle` | POST | **oui** | 65536 | `{"id": str}` (défaut `""`) | résultat de `engine.modules.toggle(...)` | `xeno_browser.py:2841-2847` |
| `/api/prefs/import-bookmarks` | POST | **oui** | 65536 | aucun champ lu | résultat de `engine.prefs.import_chromium_bookmarks()` ; erreur → 400 `{"error": str}` | `xeno_browser.py:2848-2853` |
| `/api/prefs/bookmark` | POST | **oui** | 65536 | `{"url": str, "title": str}` (défauts `""`) | résultat de `engine.prefs.toggle_bookmark(...)` | `xeno_browser.py:2854-2860` |
| `/api/prefs/always-live` | POST | **oui** | 65536 | `{"url": str}` (défaut `""`) | résultat de `engine.prefs.toggle_always_live(...)` | `xeno_browser.py:2861-2867` |
| `/api/open-native` | POST | **oui** | 65536 | `{"url": str}` (défaut `https://accounts.google.com`) | `{"opened": bool, "url": str}` ; erreur → 400 `{"error": str}` | `xeno_browser.py:2868-2875` |
| autre `/api/...` | POST | **oui** (contrôle avant le 404) | 65536 | lu puis ignoré | 404 `{"error":"not found"}` | `xeno_browser.py:2711-2715`, `:2876-2877` |
| hors `/api/` | POST | non | 65536 | lu puis ignoré | 404 `{"error":"not found"}` | `xeno_browser.py:2711` (condition `startswith("/api/")`), `:2876-2877` |

Seuls `do_GET` (`:2595`) et `do_POST` (`:2703`) sont définis dans `xeno_browser.py` (grep `def do_` : 2 occurrences).

---

## 2. Contrôles de sécurité appliqués

### 2.1 Token `X-Xeno-Token`
- Génération : `XENO_API_TOKEN` si fourni, sinon `secrets.token_urlsafe(32)` (`xeno_browser.py:116-119`) ;
  format imposé `^[A-Za-z0-9._~-]{16,128}$` (`:111`, `:120-121`) ; assigné au serveur `:2893`.
- Validation : en-tête `X-Xeno-Token` comparé en temps constant `hmac.compare_digest` (`:2545-2550`).
- POST : exigé sur **tout** chemin commençant par `/api/` (`:2711-2713`), avant lecture du corps.
- GET : exigé uniquement pour `AUTH_REQUIRED_GET_PATHS` = `prefs, sessions, downloads, search, xvm, modules` (`:97-104`, `:2608-2610`).
- Le token est embarqué dans la page `/` (meta HTML échappée + JS échappé) (`:2463-2471`, `:2613-2614`).

### 2.2 En-tête `Host` (anti DNS-rebinding)
- `_validate_host_header` (`xeno_browser.py:2498-2525`) : `Host` obligatoire (`:2500-2501`), rejet des
  espaces et de `@/?#\` (`:2502-2503`), rejet userinfo/chemin/query/fragment (`:2506-2514`), hôte dans
  la liste autorisée (`:2519-2520`), **port effectif = port du serveur** (`:2521-2524`, port 80 si absent).
- Liste autorisée : loopback `127.0.0.1, localhost, ::1` (`:78`) + hôtes additionnels + hôte de bind (`:2480-2486`, `:2895-2899`).
- Appliqué en premier sur GET (`:2596-2598`) et POST (`:2704-2706`).
- Tests : `Host` malformés → 403 (`tests/test_core_security_hardening.py:537-551`), `Host: evil.attacker.example` → 403 (`:77-82`).

### 2.3 Origine / CSRF
- Pas de jeton CSRF dédié : la défense repose sur `Origin` + en-tête custom `X-Xeno-Token`.
- `_validate_origin_header` (`xeno_browser.py:2527-2543`) : `Origin` **absent** → accepté (`:2529-2530`) ;
  `null` → rejeté (`:2531-2532`) ; schéma limité à http/https et hôte autorisé (`:2539-2540`) ; port, s'il
  est présent, égal au port serveur (`:2541-2542`). Appliqué uniquement aux POST (`:2707-2709`).
- Test : `Origin: https://evil.example` → 403 (`tests/test_core_security_hardening.py:85-95`).

### 2.4 Cadre strict du corps (anti-smuggling / anti-DoS)
- `Transfer-Encoding` présent → 400 (`xeno_browser.py:2553-2555`).
- Plusieurs en-têtes `Content-Length` → 400 (`:2556-2559`).
- `Content-Length` non ASCII/chiffres (ex. `-5`, `1_000`) → 400 (`:2563-2566`).
- Dépassement de la limite de la route → 413 (`:2567-2570`).
- Corps tronqué → 400 (`:2573-2576`).
- Tests : 400 négatif, 413 999999, 400 `Transfer-Encoding`, 400 `1_000` (`tests/test_core_security_hardening.py:97-116`, `:578-597`).

### 2.5 Limites de constantes
- `MAX_HTTP_BODY_BYTES = 3 MiB` et `MAX_DECOMPRESSED_BODY_BYTES = 16 MiB` (`xeno_browser.py:75-76`) sont
  des bornes des **téléchargements sortants** (`:817-820`, `:235-262`, appel `:932`), **pas** des corps des requêtes
  entrantes locales (celles-ci : `:106-110`). `MAX_PREFETCH_INFLIGHT = 32` (`:77`, utilisé `:1011`).

### 2.6 SSRF et épinglage IP
- `_resolve_and_validate_url` (`xeno_browser.py:187-232`) : schéma http(s) uniquement (`:125-136`, `:194-195`),
  port 1-65535 (`:200-201`), rejet des ports bloqués (`:202-203`), rejet des IP littérales interdites
  (`:208-212`), résolution DNS puis **chaque** IP résolue est vérifiée (`:216-230`).
- `_is_forbidden_ip` (`:145-184`) : bloque loopback sauf autorisation explicite (`:174-175`), non-global
  (`:176-177`), privé/link-local/multicast/reserved/unspecified (`:178-184`), `169.254.169.254`
  (métadonnées cloud, `:172-173`), IPv4-mapped/Sixtofour/Teredo/NAT64 récursivement (`:153-171`).
- **Épinglage** : la connexion se fait sur l'IP validée (`resolved_ip`) et non sur une re-résolution, en
  conservant le `Host`/SNI d'origine : `_PinnedHTTPConnection` (`:636-650`), `_PinnedHTTPSConnection`
  (`:653-683`), clé de pool `(scheme, host, port, pin_ip)` (`:721-738`, `:740-742`), boucle de `get` (`:776-863`).
- Redirections : chaque saut est revalidé (`:788-791`), et quitter le loopback révoque définitivement
  l'autorisation loopback pour les sauts suivants (`:792-794`, `:836-841`).
- Usage par route : `/api/download` force `allow_loopback=False` et bloque le port du serveur
  (`:2808-2814`) ; `/api/navigate` et `/api/prefetch` utilisent `engine.allow_direct_loopback`, qui vaut
  **True par défaut** (`:975`, `:978`, `:1021`, `:1065-1066`) mais bloquent le port du serveur
  (`:2901-2904` → `:1014`, `:1062`).
- Test : `file://`, `169.254.169.254`, `10.0.0.1`, `127.0.0.1:8780`, `[::ffff:169.254.169.254]`, `[::1]:8780`
  rejetés par `KeepAliveHTTPPool.get` sans `allow_loopback` (`tests/test_core_security_hardening.py:142-153`).

### 2.7 Restriction de bind
- `main()` refuse un `--host` non-loopback sans `--allow-remote` ni `XENO_API_TOKEN` (`xeno_browser.py:3206-3214`),
  et émet un avertissement sinon (`:3215-3219`).

### 2.8 En-têtes de réponse
- HTML : `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`
  (`xeno_browser.py:2583-2586`) ; autres contenus : `nosniff` (`:2587-2588`). Test : `tests/test_core_security_hardening.py:43-50`.

---

## 3. Non vérifié

- **Exécution** : aucun test ni serveur n'a été lancé (interdiction de lancer le browser). Les formes de
  payload « confirmées » le sont par la lecture des tests, pas par exécution. Aucune mesure, aucun run.
- **Formes internes des réponses des helpers** (modules hors périmètre de lecture) : `prefs.get()`,
  `recorder.summary()`, `arena.stats()`, `modules.list_modules()`, `downloads.save_bytes()`,
  `apply_self_update()`, `check_latest_release()`, `toggle_pin_offline()`, `toggle_bookmark()`,
  `toggle_always_live()`, `import_chromium_bookmarks()`, `merge_synced()`, `encrypt/decrypt_sync_bundle()`,
  `_open_persistent_live_window()`. Seul le point d'appel est cité ; le schéma profond n'est pas vérifié.
- **Méthodes autres que GET/POST** : aucun `do_HEAD/do_PUT/do_DELETE/do_OPTIONS` n'est défini dans
  `xeno_browser.py` ; le comportement par défaut de `BaseHTTPRequestHandler` (probablement 501) n'a pas été vérifié ici.
- **CSRF** : absence de jeton CSRF dédié constatée ; l'efficacité réelle d'`Origin` + en-tête custom n'est
  couverte que par le test lu `tests/test_core_security_hardening.py:85-95`. `Origin` absent étant accepté
  (`xeno_browser.py:2529-2530`), le comportement derrière un proxy qui réécrirait `Host`/`Origin` n'est pas vérifié.
- **`/api/update-apply`** : l'effet réel (mise à jour + arrêt/relance, `xeno_browser.py:2790-2801`) n'est pas vérifié.
- **SSRF anti-rebinding** : neutralisation d'un changement DNS entre résolution et connexion non testée à
  l'exécution ; garantie seulement par construction du code lu (`:643-650`, `:671-683`).
- **Bornes de corps** : `MAX_HTTP_BODY_BYTES`/`MAX_DECOMPRESSED_BODY_BYTES` comme bornes de réponse sortante
  non exercées ici ; les limites entrantes `:106-110` sont celles des tests lus, pas d'un run.
- **Routes sans test lu** : `/api/update-check`, `/` et assets, succès de `/api/download`, `/api/prefs/pin`,
  succès de `/api/sync/export`, `/api/sync/import`, `/api/modules/toggle`, `/api/prefs/import-bookmarks`,
  `/api/prefs/bookmark`, `/api/prefs/always-live`, `/api/open-native`, succès de `/api/update-apply`.

---

## 4. Revue socratique (orchestrateur, 2026-12-25)

**Q : Qu'as-tu vérifié exactement ?**
R : Lecture seule du code et des tests au commit `d96ef87` ; aucun serveur lancé, aucune requête réseau.

**Q : Quel chiffre vient d'un run, lequel vient du texte ?**
R : Aucun ne vient d'un run. Les limites (`65536`, `4 MiB`, `4 MiB + 65536`) et les gates token sont lus dans le code (`xeno_browser.py:106-110`, `:2608-2610`, `:2711-2713`).

**Q : Qu'est-ce qui falsifierait l'inventaire ?**
R : Un run du serveur frappant chaque route (hors périmètre de la milestone), ou une divergence entre le code lu et le binaire distribué.

**Q : Qu'est-ce que tu n'as pas vérifié ?**
R : Les schémas internes des helpers, les méthodes autres que GET/POST, l'anti-rebinding DNS à l'exécution, les routes sans test lu (§3).

**Spot-checks de l'orchestrateur** : `top_k=8` est codé en dur dans `/api/search` (`xeno_browser.py:2661`), donc l'outil MCP n'expose pas `top_k` ; les caps de body `:107-108` et la liste GET token-requise `:98-103` correspondent bien au document.

**Résolution : ACCEPTÉ** comme inventaire statique. Risque résiduel : les formes de réponses n'ont pas été exercées à l'exécution.

