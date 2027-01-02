# XL-Engine — moteur de rendu maison (style Servo)

**Statut (`v8.1.0`, commit `c77177e` sur `main`)** : Briques livrées en ISO C99 pur sans dépendance externe :
- **P0 `kernels/xl_dom.c`** : HTML → DOM, entités HTML4 complètes, foster parenting de table.
- **P1 `kernels/xl_css.c` (`v8.1`)** : parseur CSS, commentaires, at-rules, sélecteurs composés, spécificité, `!important` cascade, `:root` / `var(--name, fallback)` itératif anti-cycle (`xl_css_extract_vars`), unités `em` / `rem` (base 16 px), shorthands `margin` / `padding` 1–4 valeurs, `xl_css_merge_inline`, **sélecteurs descendants (`A B`), enfants directs (`A > B`) et d'attributs (`[attr]`, `=`, `^=`, `$=`, `*=`) via `xl_css_match_style_ex` (`#241`, `#242`)**, **couleurs `hsl()`/`hsla()`, hex 3/4/8 chiffres (`#rgb`, `#rgba`, `#rrggbbaa`) et 35 noms CSS standards (`#243`)**, **évaluateur `calc()` itératif borné `xl_css_eval_calc` (`#244`)**.
- **P2 `kernels/xl_layout.c` (`v8.1`)** : box layout block/inline, margin collapsing CSS 2.1, `display: none/block/inline`, extraction automatique `<style>...</style>`, fusion inline `style="..."`, `display: flex` (`row`/`column`, `gap`, `justify-content`), **`align-items` (`flex-start`/`center`/`flex-end`/`stretch`), `flex-grow`, `flex-wrap: wrap` (`#245`)**, `box-sizing: border-box`, `min-width` / `max-width`, **`opacity` & `visibility: hidden` (`#246`)**, **`text-align` (`left`/`center`/`right`) + word-wrap multi-ligne (`#247`)**, **bordures par côté (`border-top/bottom/left/right`) & `text-decoration: underline` (`#248`)**, **marqueurs UA `<ul>`/`<ol>` (`#251`), `<hr>` & `<blockquote>` (`#252`)**, **hit-testing C99 `xl_layout_hit_test` en ordre inverse du peintre (`#249`)**, câblage `xl_css_match_style_ex` dans `xl_layout.c`.
- **P3 `kernels/xl_paint.c` + `kernels/xl_font.h` (`v8.1`)** : boîtes RGBA8 (division `/255` exacte sans division + déroulage 4 px), police bitmap 8×8 ASCII 32..126 (`xl_font8x8[95][8]`, 95 glyphes), `xl_paint_text`, `xl_paint_border`, `xl_paint_rounded_rect` (sans `sqrt`), **peinture ciseaux bornée `xl_paint_boxes_clipped` / `xl_paint_text_clipped` (`#250`)**, **blit vertical `memmove` `xl_paint_scroll_blit` (`#253`)**, **gradient linéaire vertical alpha-blendé `xl_paint_gradient_v` (`#258`)**.
- **Shield URL dynamique `kernels/xl_html_shield.c` (`v8.1`)** : **`xl_url_rules_match` (`#256`)** pour règles EasyList simplifiées séparées par `\n` (`||domain^`, `@@||allow^`) sans allocation.
- **CLI statique autonome `tools/xeno_xl_cli.c` (`v8.1`)** : compilé en GCC `-O3` + FTLC `0.4.28 -O3` (`dom`, `css`, `shield`, `render --text`, plus **`inspect`**, **`svg-boxes`** et **fix parsing des options** empêchant `--text` avant `-o` d'être pris comme nom de fichier `#259`).
- **P6 `benchmarks/xl_diff_harness.py`** : harnais de régression visuelle et déterminisme sur un corpus de 5 pages (**`ALL_PAGES_OK`**, **`0.40–1.55 ms`** sur `main` en `v8.1`, 2 runs bit-identiques par page).
- **Packaging & CI** : les **7 kernels C99** (`xl_browser`, `xl_html_shield`, `xeno_media`, `xl_dom`, `xl_paint`, `xl_css`, `xl_layout`) sont packagés dans `xeno-browser.spec`, liés statiquement dans `native_host_rs/` (`xeno-shell.exe`, **`698 KB` / `715 264 B`**, 0 crate externe, `44/44 cargo test`, lecteur hors-ligne `Ctrl+Alt+R` via `xl_layout_paint_doc`), et buildés/testés par `ci.yml` / `release-binaries.yml` (macOS best-effort / nightly uniquement).

**Principe** : posséder toute la chaîne de rendu en C99 natif, réutiliser ce qui existe déjà dans XENO, et n'emprunter que ce qui coûterait des années (moteur JS).

## Non-objectifs (honnêtes)
- Pas de moteur JS maison : QuickJS (phase P5) n'est **pas encore embarqué** en `v8.1.0`.
- Pas de parité Chromium : ce moteur sert la lane lecture XENO ; la lane Live WebView2 reste pour le web interactif.
- Sous-ensembles encore hors périmètre `v8.1.0` : `overflow: hidden` hiérarchique DOM, `position: relative/absolute`, `z-index`, grille `<table>`, placeholders `<img>`, codec tuilé `XMG2` 64×64 (`#254`), `xl_dom_query_selector_all` (`#255`), `xl_dom_extract_meta` (`#257`), corpus de fuzz différentiel complet (`#260`), rendu P4 offline bout-en-bout depuis `xvm_mmap_vault.py` côté Python (le shell Rust possède désormais un aperçu offline `Ctrl+Alt+R`).
- Tout chiffre publié vient d'un run réel, jamais d'une estimation.

## Phases (chacune avec un critère de done vérifiable)

| # | Phase | Contenu | Statut `v8.1.0` | Réutilise |
|---|---|---|---|---|
| P0 | **DOM / parseur HTML** | tokenizer + tree builder + entités HTML4 + foster parenting | ✅ Livré (`query_selector_all` / `extract_meta` backlog) | `xl_html_shield.c` |
| P1 | **CSS** | parseur, spécificité, `!important`, `:root`/`var()`, `rgb`/`rgba`/`hsl`/`hsla`, hex 3/4/8, 35 noms, `em`/`rem`, shorthands, `xl_css_merge_inline`, `xl_css_eval_calc`, `xl_css_match_style_ex` (descendant/enfant/attributs) | ✅ Livré | — |
| P2 | **Layout** | block/inline, margin collapsing, `<style>`, `style="..."`, `display: flex` (`row`/`column`/`gap`/`justify-content`/`align-items`/`flex-grow`/`flex-wrap`), `border-box`, `min/max-width`, `opacity`, `visibility: hidden`, `text-align` + word-wrap, bordures/côté, `underline`, `ul`/`ol`/`hr`/`blockquote`, `xl_layout_hit_test` | ✅ Livré (`overflow`/grid/`position` backlog) | `xl_layout_and_cull` |
| P3 | **Paint + compositeur** | RGBA8 zero-div `/255`, font 8×8 (`xl_font.h`), `xl_paint_text`, `xl_paint_border`, `xl_paint_rounded_rect`, `xl_paint_boxes_clipped`, `xl_paint_text_clipped`, `xl_paint_scroll_blit`, `xl_paint_gradient_v` | ✅ Livré | `xeno_media_codec.c` (`XMG2`) |
| P4 | **Réseau + sécurité** | fetch, cache, SSRF pinning, `xl_url_rules_match` + aperçu offline Rust (`Ctrl+Alt+R`) | ☐ Partiel (pipeline UI Python XVM→XL à câbler) | `KeepAliveHTTPPool`, `xvm_mmap_vault.py` |
| P5 | **JS** | embedding QuickJS + DOM bindings minimaux | ☐ Backlog | QuickJS (à vendorer) |
| P6 | **Diff & garde-fous** | harnais déterministe 5 pages (`benchmarks/xl_diff_harness.py`) + parité GCC/FTLC | ✅ Livré (`5/5 ALL_PAGES_OK`, `0.40–1.55 ms` ; diff SSIM vs WebView2 à venir) | `benchmarks/` |

## Règles d'ingénierie
- Chaque module C99 : API `xl_*` déclarée dans `kernels/xeno_kernels.h`, zéro dépendance, pure ISO C99, zéro récursion non bornée, zéro `malloc` non vérifié, NaN/overflow-safe, testé par `ctypes` dans `tests/`.
- Toutes les fonctions internes sont `static` sauf celles exportées `XENO_KERNEL_API`.
- Les 7 DLL sont compilées avec `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared`.
- ABI 100 % rétrocompatible de `v7.2.0` → `v8.0.0` → `v8.1.0`.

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
