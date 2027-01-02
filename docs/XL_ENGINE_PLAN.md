# XL-Engine — moteur de rendu maison (style Servo)

**Statut (`v8.2.0`, commit `2c4a0a2` sur `main`)** : Briques livrées en ISO C99 pur sans dépendance externe :
- **P0 `kernels/xl_dom.c` (`v8.2`)** : HTML → DOM, entités HTML4 complètes, foster parenting de table, **`xl_dom_extract_meta` (`#257`)** et **`xl_dom_query_selector_all` (`#255`)**.
- **P1 `kernels/xl_css.c` (`v8.2`)** : parseur CSS, commentaires, at-rules, sélecteurs composés, spécificité, `!important` cascade, `:root` / `var(--name, fallback)` itératif anti-cycle (`xl_css_extract_vars`), unités `em` / `rem` (base 16 px), shorthands `margin` / `padding` 1–4 valeurs, `xl_css_merge_inline`, sélecteurs descendants (`A B`), enfants directs (`A > B`) et d'attributs (`[attr]`, `=`, `^=`, `$=`, `*=`) via `xl_css_match_style_ex` (`#241`, `#242`), couleurs `hsl()`/`hsla()`, hex 3/4/8 chiffres (`#rgb`, `#rgba`, `#rrggbbaa`) et 35 noms CSS standards (`#243`), évaluateur `calc()` itératif borné `xl_css_eval_calc` (`#244`), **`xl_css_filter_media` (`@media`, `#108`)**, **`xl_css_match_pseudo` (pseudo-classes structurelles, `#107`)**, et **correction boucle infinie `>` parasite dans `xc_match_attr_selector` (détectée par `#260`)**.
- **P2 `kernels/xl_layout.c` (`v8.2`)** : box layout block/inline, margin collapsing CSS 2.1, `display: none/block/inline`, extraction automatique `<style>...</style>`, fusion inline `style="..."`, `display: flex` (`row`/`column`, `gap`, `justify-content`), `align-items` (`flex-start`/`center`/`flex-end`/`stretch`), `flex-grow`, `flex-wrap: wrap` (`#245`), `box-sizing: border-box`, `min-width` / `max-width`, `opacity` & `visibility: hidden` (`#246`), `text-align` (`left`/`center`/`right`) + word-wrap multi-ligne (`#247`), bordures par côté & `text-decoration: underline` (`#248`), marqueurs UA `<ul>`/`<ol>` (`#251`), `<hr>` & `<blockquote>` (`#252`), hit-testing C99 `xl_layout_hit_test` (`#249`), câblage `xl_css_match_style_ex`, **pile de clipping `overflow: hidden` (`#52`)**, **`position: relative`/`absolute` (`#53`)**, **`z-index` stacking contexts (`#54`)**, **grille `<table>` (`#55`)**, **placeholders `<img>` + `alt` (`#56`)**, et **correction boucle infinie `>` parasite dans `xll_extract_attr` (détectée par `#260`)**.
- **P3 `kernels/xl_paint.c` + `kernels/xl_font.h` (`v8.1`)** : boîtes RGBA8 (division `/255` exacte sans division + déroulage 4 px), police bitmap 8×8 ASCII 32..126 (`xl_font8x8[95][8]`, 95 glyphes), `xl_paint_text`, `xl_paint_border`, `xl_paint_rounded_rect` (sans `sqrt`), peinture ciseaux bornée `xl_paint_boxes_clipped` / `xl_paint_text_clipped` (`#250`), blit vertical `memmove` `xl_paint_scroll_blit` (`#253`), gradient linéaire vertical alpha-blendé `xl_paint_gradient_v` (`#258`).
- **Shield URL dynamique `kernels/xl_html_shield.c` (`v8.1`)** : `xl_url_rules_match` (`#256`) pour règles EasyList simplifiées séparées par `\n` (`||domain^`, `@@||allow^`) sans allocation.
- **CLI statique autonome `tools/xeno_xl_cli.c` (`v8.1`)** : compilé en GCC `-O3` + FTLC `0.4.28 -O3` (`dom`, `css`, `shield`, `render --text`, `inspect`, `svg-boxes` `#259`).
- **P6 `benchmarks/xl_diff_harness.py` & Fuzz `#260`** : corpus 5 pages (**`ALL_PAGES_OK`**, **`0.43–1.98 ms`** en `v8.2`, 2 runs bit-identiques par page) + **`tests/test_xl_differential_fuzz.py` (`#260`)**.
- **Packaging & CI** : les **7 kernels C99** (`xl_browser`, `xl_html_shield`, `xeno_media`, `xl_dom`, `xl_paint`, `xl_css`, `xl_layout`) sont packagés dans `xeno-browser.spec`, liés statiquement dans `native_host_rs/` (`xeno-shell.exe`, **`780 KB` / `799 232 B`**, 0 crate externe, `58/58 cargo test`, lecteur hors-ligne `Ctrl+Alt+R`, `--smoke-webview2` OK), et buildés/testés par `ci.yml` / `release-binaries.yml` (macOS best-effort / nightly uniquement).

**Principe** : posséder toute la chaîne de rendu en C99 natif, réutiliser ce qui existe déjà dans XENO, et n'emprunter que ce qui coûterait des années (moteur JS).

## Non-objectifs (honnêtes)
- Pas de moteur JS maison : QuickJS (phase P5) n'est **pas encore embarqué** en `v8.2.0`.
- Pas de parité Chromium : ce moteur sert la lane lecture XENO ; la lane Live WebView2 reste pour le web interactif.
- Sous-ensembles encore hors périmètre `v8.2.0` : codec tuilé `XMG2` 64×64 (`#254`), états interactifs souris `:hover`/`:focus`/`:active` (seules les pseudo-classes structurelles `xl_css_match_pseudo` sont livrées), repeint incrémental dirty-rect (`#60`), rendu P4 offline bout-en-bout depuis `xvm_mmap_vault.py` côté Python (le shell Rust possède l'aperçu offline `Ctrl+Alt+R`).
- Tout chiffre publié vient d'un run réel, jamais d'une estimation.

## Phases (chacune avec un critère de done vérifiable)

| # | Phase | Contenu | Statut `v8.2.0` | Réutilise |
|---|---|---|---|---|
| P0 | **DOM / parseur HTML** | tokenizer + tree builder + entités HTML4 + foster parenting + `xl_dom_extract_meta` + `xl_dom_query_selector_all` | ✅ Livré | `xl_html_shield.c` |
| P1 | **CSS** | parseur, spécificité, `!important`, `:root`/`var()`, `rgb`/`rgba`/`hsl`/`hsla`, hex 3/4/8, 35 noms, `em`/`rem`, shorthands, `xl_css_merge_inline`, `xl_css_eval_calc`, `xl_css_match_style_ex`, `xl_css_filter_media`, `xl_css_match_pseudo` | ✅ Livré | — |
| P2 | **Layout** | block/inline, margin collapsing, `<style>`, `style="..."`, `display: flex` (`row`/`column`/`gap`/`justify-content`/`align-items`/`flex-grow`/`flex-wrap`), `border-box`, `min/max-width`, `opacity`, `visibility: hidden`, `text-align` + word-wrap, bordures/côté, `underline`, `ul`/`ol`/`hr`/`blockquote`, `overflow: hidden` clip stack, `position: relative`/`absolute`, `z-index`, `<table>` grid, `<img>` + `alt`, `xl_layout_hit_test` | ✅ Livré | `xl_layout_and_cull` |
| P3 | **Paint + compositeur** | RGBA8 zero-div `/255`, font 8×8 (`xl_font.h`), `xl_paint_text`, `xl_paint_border`, `xl_paint_rounded_rect`, `xl_paint_boxes_clipped`, `xl_paint_text_clipped`, `xl_paint_scroll_blit`, `xl_paint_gradient_v` | ✅ Livré | `xeno_media_codec.c` (`XMG2`) |
| P4 | **Réseau + sécurité** | fetch, cache, SSRF pinning, `xl_url_rules_match` + aperçu offline Rust (`Ctrl+Alt+R`) | ☐ Partiel (pipeline UI Python XVM→XL à câbler) | `KeepAliveHTTPPool`, `xvm_mmap_vault.py` |
| P5 | **JS** | embedding QuickJS + DOM bindings minimaux | ☐ Backlog | QuickJS (à vendorer) |
| P6 | **Diff & garde-fous** | harnais déterministe 5 pages (`benchmarks/xl_diff_harness.py`) + fuzz différentiel (`#260`) + parité GCC/FTLC 20 kernels | ✅ Livré (`5/5 ALL_PAGES_OK`, `0.43–1.98 ms` ; diff SSIM vs WebView2 à venir) | `benchmarks/` |

## Règles d'ingénierie
- Chaque module C99 : API `xl_*` déclarée dans `kernels/xeno_kernels.h`, zéro dépendance, pure ISO C99, zéro récursion non bornée, zéro `malloc` non vérifié, NaN/overflow-safe, testé par `ctypes` dans `tests/`.
- Toutes les fonctions internes sont `static` sauf celles exportées `XENO_KERNEL_API`.
- Les 7 DLL sont compilées avec `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared`.
- ABI 100 % rétrocompatible de `v7.2.0` → `v8.0.0` → `v8.1.0` → `v8.2.0`.

## Mesures historiques (`2026-12-25` & `2026-12-27`, Windows 10 x64, MinGW gcc 15.2)

`benchmarks/bench_xl_dom.py` (baseline Python = `html.parser` tokenizer pur) :

| Échantillon | Taille | Nœuds éléments | xl_dom | Python tokenizer | Ratio |
|---|---:|---:|---:|---:|---:|
| `index.html` | 27.6 KiB | 216 | 67.7 MB/s | 5.6 MB/s | **12.1×** |
| `README.md` (texte pur) | 20.9 KiB | 3 | 100.6 MB/s | 157.1 MB/s | 0.6× |
| HTML synthétique | 1.0 MiB | 64 000 | 20.0 MB/s | 0.5 MB/s | **38.8×** |

`v7` Production ([`benchmarks/BENCHMARK_REPORT_v7_2026-12-27.md`](../benchmarks/BENCHMARK_REPORT_v7_2026-12-27.md)) :
- `xl_css.c` : `99.3 KiB` (`1 200` règles) en `2.15 ms` (`45.1 MB/s`) ; `xl_css_match_style` `46.2 µs/élément`.
- `xl_paint.c` : opaque `1200×1600` (120 rects) `1.432 ms` (`2 933 Mpx/s`), alpha-blend `19.036 ms` (`220.6 Mpx/s`).
- `xl_dom.c` : `index.html` (`29 355 B`, 235 nœuds) `0.556 ms` (`50.4 MB/s`).
- `xl_layout_and_cull_buffers` : `10 000` blocs en `0.077 ms`.

## Mesures `v8.0.0` (commit `f1490a4`, Windows 10 x64, `2027-01-02`)

### 1. Parité & benchmarks C99 : GCC `-O3` vs FTLC `0.4.28 -O3` (`benchmarks/bench_kernels_c99.c`)

Déterminisme vérifié bit-exact sur les deux compilateurs : **`ALL_KERNELS_OK|sink=29737411`** (identique GCC et FTLC).

| Kernel | GCC `-O3` | FTLC `0.4.28 -O3` |
|---|---:|---:|
| `xl_dom` | `446.275 ms` (`28.0 MB/s`) | `899.740 ms` (`13.9 MB/s`) |
| `xl_css` | `352.675 ms` (`15.6 MB/s`) | `541.952 ms` (`10.1 MB/s`) |
| `xl_paint_opaque` | `36.635 ms` (`4612.0 Mpx/s`) | `170.485 ms` (`991.1 Mpx/s`) |
| `xl_paint_alpha` | `650.682 ms` (`259.7 Mpx/s`) | `896.955 ms` (`188.4 Mpx/s`) |
| `xl_html_shield` | `14.319 ms` (`349 ops/ms`) | `11.340 ms` (`441 ops/ms`) |
| `xeno_media_xmg2` | `61.036 ms` (`61.4 MB/s`) | `60.388 ms` (`62.1 MB/s`) |
| `xl_layout_cull` | `17.268 ms` (`289.6 Mblk/s`) | `21.654 ms` (`230.9 Mblk/s`) |
| `xl_layout_p2` | `193.782 ms` (`103.2 fps`) | `207.692 ms` (`96.3 fps`) |
| **`xl_paint_text`** *(nouveau v8.0)* | **`7.098 ms` (`3451.7 kglyph/s`)** | **`12.156 ms` (`2015.4 kglyph/s`)** |
| **`xl_paint_rounded_rect`** *(nouveau v8.0)* | **`5.201 ms` (`3199.6 Mpx/s`)** | **`12.546 ms` (`1326.3 Mpx/s`)** |
| **`xl_layout_flex_text`** *(nouveau v8.0)* | **`48.526 ms` (`1236.5 fps`)** | **`93.686 ms` (`640.4 fps`)** |

Parité CLI (`tools/xeno_xl_cli.c`, compilé RC=0 sous GCC `-O3` et FTLC `0.4.28 -O3`) :
- `XL_CLI_RENDER|viewport=640x360|visible=3|painted=3|glyphs=4|out_bytes=2812|ok=1`
- `CLI_XMG_MATCH=True SHA=99561C0AE253CCAD`

### 2. Harnais de régression visuelle P6 (`benchmarks/xl_diff_harness.py`)

**`ALL_PAGES_OK`** — 5/5 pages déterministes (2 runs bit-identiques par page). Latence observée : **`0.54–1.53 ms`** sur `main` (`0.80–2.24 ms` lors de l'exécution sur la branche `xl-engine` sous charge partagée).

| Page corpus | Couverture non-bg | SHA-256 (préfixe 16 hex) |
|---|---:|---|
| `index.html` | `85.56%` | `0ca97efc56c96b19` |
| `flex_cards.html` | `65.12%` | `a095fb85000c02b2` |
| `css_vars_dark.html` | `89.00%` | `e01b95d49a2b61a` |
| `margin_collapse.html` | `88.83%` | `4a49b8fa7df39f36` |
| `inline_table.html` | `90.83%` | `ff494c6c058275c0` |

### 3. Qualité vérifiée (`xl-engine` `f1490a4`)
- 7 DLLs compilées sans warning (`ALL_7_DLLS_OK`, `-Werror -Wmissing-prototypes`).
- Tests XL ctypes/fuzz/sécurité : `49 passed in 0.89s` (incl. `tests/test_xl_p3_render.py`).
- `ruff check benchmarks/xl_diff_harness.py tests/test_xl_p3_render.py` : 0 erreur ; `mypy benchmarks/xl_diff_harness.py` : 0 erreur.

## Mesures `v8.1.0` (commit `c77177e`, Windows 10 x64, `2027-01-02`)

### 1. Parité & benchmarks C99 : GCC `-O3` vs FTLC `0.4.28 -O3` (`benchmarks/bench_kernels_c99.c`)

Déterminisme vérifié bit-exact sur les deux compilateurs : **`ALL_KERNELS_OK|sink=4232537160`** (identique GCC et FTLC).

**FTLC `0.4.28 -O3` bat GCC `-O3` sur 6 benchmarks majeurs** (plus un léger gain `1.03×` sur `xl_paint_scroll_blit`) :
- `xl_css_eval_calc` : **`2.70×`** (`47.754 ms` vs `128.916 ms`)
- `xl_paint_gradient_v` : **`2.05×`** (`145.166 ms` vs `297.740 ms`)
- `xl_dom` : **`1.81×`** (`638.446 ms` vs `1154.031 ms`)
- `xl_layout_hit_test` : **`1.53×`** (`130.926 ms` vs `200.932 ms`)
- `xl_css` : **`1.38×`** débit (`12.4` vs `9.0 MB/s` ; `442.400 ms` vs `613.683 ms`, soit `1.39×` temps)
- `xl_url_rules_match` : **`1.22×`** (`178.036 ms` vs `217.432 ms`)

| Kernel | GCC `-O3` | FTLC `0.4.28 -O3` | Gagnant |
|---|---:|---:|---|
| `xl_dom` | `1154.031 ms` (`10.8 MB/s`) | **`638.446 ms` (`19.6 MB/s`)** | FTLC `1.81×` |
| `xl_css` | `613.683 ms` (`9.0 MB/s`) | **`442.400 ms` (`12.4 MB/s`)** | FTLC `1.38×` |
| `xl_paint_opaque` | **`69.018 ms` (`2448.1 Mpx/s`)** | `185.257 ms` (`912.0 Mpx/s`) | GCC `2.68×` |
| `xl_paint_alpha` | **`1063.461 ms` (`158.9 Mpx/s`)** | `1394.666 ms` (`121.1 Mpx/s`) | GCC `1.31×` |
| `xl_html_shield` | **`9.675 ms` (`517 ops/ms`)** | `12.140 ms` (`412 ops/ms`) | GCC `1.25×` |
| `xeno_media_xmg2` | **`74.145 ms` (`50.6 MB/s`)** | `115.365 ms` (`32.5 MB/s`) | GCC `1.56×` |
| `xl_layout_cull` | **`23.512 ms` (`212.7 Mblk/s`)** | `33.667 ms` (`148.5 Mblk/s`) | GCC `1.43×` |
| `xl_layout_p2` | **`360.789 ms` (`55.4 fps`)** | `560.915 ms` (`35.7 fps`) | GCC `1.55×` |
| `xl_paint_text` | **`15.181 ms` (`1613.9 kglyph/s`)** | `24.910 ms` (`983.6 kglyph/s`) | GCC `1.64×` |
| `xl_paint_rounded_rect` | **`8.792 ms` (`1892.6 Mpx/s`)** | `38.532 ms` (`431.9 Mpx/s`) | GCC `4.38×` |
| `xl_layout_flex_text` | `226.700 ms` (`264.7 fps`) | `228.808 ms` (`262.2 fps`) | Parité (`1.01×`) |
| **`xl_css_eval_calc`** *(nouveau v8.1)* | `128.916 ms` (`776 ops/ms`) | **`47.754 ms` (`2094 ops/ms`)** | **FTLC `2.70×`** |
| **`xl_paint_gradient_v`** *(nouveau v8.1)* | `297.740 ms` (`86.0 Mpx/s`) | **`145.166 ms` (`176.3 Mpx/s`)** | **FTLC `2.05×`** |
| **`xl_paint_scroll_blit`** *(nouveau v8.1)* | `106.228 ms` (`1753.2 Mpx/s`) | **`103.018 ms` (`1807.8 Mpx/s`)** | FTLC `1.03×` |
| **`xl_layout_hit_test`** *(nouveau v8.1)* | `200.932 ms` (`249 ops/ms`) | **`130.926 ms` (`382 ops/ms`)** | **FTLC `1.53×`** |
| **`xl_url_rules_match`** *(nouveau v8.1)* | `217.432 ms` (`690 ops/ms`) | **`178.036 ms` (`843 ops/ms`)** | **FTLC `1.22×`** |

### 2. CLI `tools/xeno_xl_cli.c` & Harnais P6 (`v8.1.0`)
- Sous-commandes vérifiées sous GCC `-O3` et FTLC `0.4.28 -O3` :
  - `XL_CLI_INSPECT|viewport=400x200|boxes=3|visible=3`
  - `XL_CLI_SVG|viewport=400x200|boxes=3|visible=3|ok=1`
  - `XL_CLI_RENDER|viewport=400x200|visible=3|painted=3|glyphs=0|out_bytes=240000|ok=1` (`--text -o _test_render.ppm` ; aucun fichier `--text` parasite créé)
  - FTLC `render --text "XENO" -o ...` : `glyphs=4|ok=1`
- Harnais P6 `benchmarks/xl_diff_harness.py` : **`ALL_PAGES_OK`** (5/5 pages déterministes, **`0.40–1.55 ms`** sur `main`).

### 3. Qualité vérifiée (`xl-engine-v81` `c77177e`)
- 7 DLLs compilées sans warning (`ALL_7_DLLS_OK`, `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes`).
- Suite tests XL (`test_xl_css.py`, `test_xl_layout.py`, `test_xl_paint.py`, `test_xl_p3_render.py`, `test_xl_v81_engine.py`, `test_xl_dom.py`, `test_xl_fuzz.py`, `test_c99_security.py`) : **`58 passed in 1.81s`**.
- `python -m ruff check tests/test_xl_v81_engine.py` : `All checks passed!`.

## Mesures `v8.2.0` (commit `2c4a0a2`, Windows 10 x64, `2027-01-02`)

### 1. Nouvelles capacités & bugfix différentiel (`#260`)
- **DOM (`kernels/xl_dom.c`)** : `xl_dom_extract_meta` (`#257`) et `xl_dom_query_selector_all` (`#255`).
- **CSS (`kernels/xl_css.c`)** : `xl_css_filter_media` (`@media`, `#108`) et `xl_css_match_pseudo` (pseudo-classes structurelles, `#107`).
- **Layout (`kernels/xl_layout.c`)** : pile bornée `overflow: hidden` (`#52`), `position: relative`/`absolute` (`#53`), tri d'empilement `z-index` (`#54`), grille `<table>` (`#55`), boîtes placeholder `<img>` + texte `alt` (`#56`).
- **Bugfix attrapé par le fuzzer différentiel `#260` (`tests/test_xl_differential_fuzz.py`)** : correction d'une boucle infinie latente sur un `>` parasite dans des chaînes d'attributs malformées dans `xll_extract_attr` (`kernels/xl_layout.c`) et `xc_match_attr_selector` (`kernels/xl_css.c`).

### 2. Parité & benchmarks C99 (20 kernels) : GCC `-O3` vs FTLC `0.4.28 -O3` (`benchmarks/bench_kernels_c99.c`)

Déterminisme vérifié bit-exact sur les deux compilateurs : **`ALL_KERNELS_OK|sink=4245073136`** (identique GCC et FTLC).

| Kernel | GCC `-O3` | FTLC `0.4.28 -O3` |
|---|---:|---:|
| `xl_dom` | `384.359 ms` (`32.5 MB/s`) | **`159.092 ms` (`78.6 MB/s`)** |
| `xl_css` | `203.770 ms` (`27.0 MB/s`) | **`156.391 ms` (`35.2 MB/s`)** |
| `xl_paint_opaque` | **`25.234 ms` (`6695.7 Mpx/s`)** | `67.344 ms` (`2508.9 Mpx/s`) |
| `xl_paint_alpha` | **`414.736 ms` (`407.4 Mpx/s`)** | `430.015 ms` (`392.9 Mpx/s`) |
| `xl_html_shield` | **`4.488 ms` (`1114 ops/ms`)** | `6.293 ms` (`794 ops/ms`) |
| `xeno_media_xmg2` | **`32.504 ms` (`115.4 MB/s`)** | `71.184 ms` (`52.7 MB/s`) |
| `xl_layout_cull` | `13.042 ms` (`383.4 Mblk/s`) | **`12.875 ms` (`388.3 Mblk/s`)** |
| `xl_layout_p2` | `259.446 ms` (`77.1 fps`) | **`90.079 ms` (`222.0 fps`)** |
| `xl_paint_text` | **`3.087 ms` (`7937.5 kglyph/s`)** | `4.578 ms` (`5351.8 kglyph/s`) |
| `xl_paint_rounded_rect` | **`2.636 ms` (`6312.1 Mpx/s`)** | `5.546 ms` (`3000.1 Mpx/s`) |
| `xl_layout_flex_text` | **`29.943 ms` (`2003.8 fps`)** | `45.703 ms` (`1312.8 fps`) |
| `xl_css_eval_calc` | **`16.224 ms` (`6164 ops/ms`)** | `16.936 ms` (`5905 ops/ms`) |
| `xl_paint_gradient_v` | `58.356 ms` (`438.7 Mpx/s`) | **`50.653 ms` (`505.4 Mpx/s`)** |
| `xl_paint_scroll_blit` | **`28.578 ms` (`6516.8 Mpx/s`)** | `36.508 ms` (`5101.4 Mpx/s`) |
| `xl_layout_hit_test` | `46.145 ms` (`1084 ops/ms`) | **`44.005 ms` (`1136 ops/ms`)** |
| `xl_url_rules_match` | **`38.961 ms` (`3850 ops/ms`)** | `46.544 ms` (`3223 ops/ms`) |
| **`xl_dom_extract_meta`** *(nouveau v8.2)* | **`63.319 ms` (`316 ops/ms`)** | `99.339 ms` (`201 ops/ms`) |
| **`xl_dom_query_selector_all`** *(nouveau v8.2)* | **`198.186 ms` (`630.6 MB/s`)** | `274.341 ms` (`455.5 MB/s`) |
| **`xl_css_filter_media`** *(nouveau v8.2)* | **`49.437 ms` (`1011 ops/ms`)** | `72.488 ms` (`690 ops/ms`) |
| **`xl_layout_table_pos_z`** *(nouveau v8.2)* | **`20.664 ms` (`2903.6 fps`)** | `36.738 ms` (`1633.2 fps`) |

### 3. Harnais P6 & qualité vérifiée (`xl-engine-v82` `2c4a0a2`)
- 7 DLLs compilées sans warning (`-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared`).
- Suite tests XL v8.2 (`test_xl_v82_backlog.py`, `test_xl_differential_fuzz.py`, + suites XL existantes) : **`71 passed in 0.86s`**.
- Harnais P6 `benchmarks/xl_diff_harness.py` : **`ALL_PAGES_OK`** (**`0.43–1.98 ms`**, 5/5 pages déterministes : `index.html` `85.56%` `90a0f20d91de070b`, `flex_cards.html` `65.12%` `a095fb85000c02b2`, `css_vars_dark.html` `89.00%` `e01b95d449a2b61a`, `margin_collapse.html` `88.83%` `4a49b8fa7df39f36`, `inline_table.html` `90.83%` `ff494c6c058275c0`).
- `ruff check` : `All checks passed!`.
