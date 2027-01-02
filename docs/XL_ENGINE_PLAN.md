# XL-Engine — moteur de rendu maison (style Servo)

**Statut (`v12.0.0`, commit `66be0cc` sur HEAD)** : Briques livrées en ISO C99 pur **sans `-lm` ni dépendance externe** (**43 kernels** benchmarkés bit-exacts **`ALL_KERNELS_OK|sink=4262399378`** sous GCC 15.2 `-O3`, FTLC `0.4.28 -O3` et FTLC `0.4.28 -O1 -fsanitize=undefined`) :
- **P0 `kernels/xl_dom.c` (`v8.2`)** : HTML → DOM, entités HTML4 complètes, foster parenting de table, **`xl_dom_extract_meta` (`#257`)** et **`xl_dom_query_selector_all` (`#255`)**.
- **P1 `kernels/xl_css.c` (`v8.2`)** : parseur CSS, commentaires, at-rules, sélecteurs composés, spécificité, `!important` cascade, `:root` / `var(--name, fallback)` itératif anti-cycle (`xl_css_extract_vars`), unités `em` / `rem` (base 16 px), shorthands `margin` / `padding` 1–4 valeurs, `xl_css_merge_inline`, sélecteurs descendants (`A B`), enfants directs (`A > B`) et d'attributs (`[attr]`, `=`, `^=`, `$=`, `*=`) via `xl_css_match_style_ex` (`#241`, `#242`), couleurs `hsl()`/`hsla()`, hex 3/4/8 chiffres (`#rgb`, `#rgba`, `#rrggbbaa`) et 35 noms CSS standards (`#243`), évaluateur `calc()` itératif borné `xl_css_eval_calc` (`#244`), **`xl_css_filter_media` (`@media`, `#108`)**, **`xl_css_match_pseudo` (pseudo-classes structurelles, `#107`)**, et **correction boucle infinie `>` parasite dans `xc_match_attr_selector` (détectée par `#260`)**.
- **P2 `kernels/xl_layout.c` (`v9.0`)** : box layout block/inline, margin collapsing CSS 2.1, `display: none/block/inline`, extraction automatique `<style>...</style>`, fusion inline `style="..."`, `display: flex` (`row`/`column`, `gap`, `justify-content`), `align-items` (`flex-start`/`center`/`flex-end`/`stretch`), `flex-grow`, `flex-wrap: wrap` (`#245`), `box-sizing: border-box`, `min-width` / `max-width`, `opacity` & `visibility: hidden` (`#246`), `text-align` (`left`/`center`/`right`) + word-wrap multi-ligne (`#247`), bordures par côté & `text-decoration: underline` (`#248`), marqueurs UA `<ul>`/`<ol>` (`#251`), `<hr>` & `<blockquote>` (`#252`), hit-testing C99 `xl_layout_hit_test` (`#249`), câblage `xl_css_match_style_ex`, pile de clipping `overflow: hidden` (`#52`), `position: relative`/`absolute` (`#53`), `z-index` stacking contexts (`#54`), grille `<table>` (`#55`), placeholders `<img>` + `alt` (`#56`), correction boucle infinie `>` parasite (`#260`), et **`xl_layout_paint_dirty` (`#60`, équivalence bit-exacte dirty-rect, 0 octet touché hors zone)**.
- **P3 `kernels/xl_paint.c` + `kernels/xl_font.h` (`v9.0`)** : boîtes RGBA8 (division `/255` exacte sans division + déroulage 4 px), police bitmap 8×8 ASCII 32..126 (`xl_font8x8[95][8]`, 95 glyphes), `xl_paint_text`, `xl_paint_border`, `xl_paint_rounded_rect` (sans `sqrt`), peinture ciseaux bornée `xl_paint_boxes_clipped` / `xl_paint_text_clipped` (`#250`), blit vertical `memmove` `xl_paint_scroll_blit` (`#253`), gradient linéaire vertical alpha-blendé `xl_paint_gradient_v` (`#258`), **`xl_paint_text_aa` (`#102`, 2×2 supersamplé bilinéaire + préservation des stems, floor sans branche)**, et **`xl_paint_box_shadow` (`#111`, smoothstep SDF + cœur plat rapide + ciseaux stricts)**.
- **P4 `xeno_offline_reader.py` & codec tuilé `XMT1` (`v9.0`)** : lecteur hors-ligne P4 (`#57` : `OfflineReader`, `render_offline_page`, `list_cached_urls`, `encode_rgba_png`, `winmode=0x00001100`, CLI fallback, `html.escape`) + **`XMT1` 64×64 (`#254`)** dans `kernels/xeno_media_codec.c` (`xeno_media_tiled_bound`, `xeno_media_pack_tiled_image`, `xeno_media_unpack_tile`, tuiles partielles, CRC32 en-tête+répertoire).
- **Shield URL dynamique `kernels/xl_html_shield.c` (`v8.1`)** : `xl_url_rules_match` (`#256`) pour règles EasyList simplifiées séparées par `\n` (`||domain^`, `@@||allow^`) sans allocation.
- **CLI statique autonome `tools/xeno_xl_cli.c` (`v8.1`)** : compilé en GCC `-O3` + FTLC `0.4.28 -O3` (`dom`, `css`, `shield`, `render --text`, `inspect`, `svg-boxes` `#259`).
- **P6 `benchmarks/xl_diff_harness.py` & Fuzz `#260`** : corpus 5 pages (**`ALL_PAGES_OK`**, **`0.43–1.98 ms`** en `v8.2`, 2 runs bit-identiques par page) + **`tests/test_xl_differential_fuzz.py` (`#260`)** + **`tests/test_xl_v9_engine.py` (`15 passed in 0.60s`)** + parité **24 kernels** GCC 15.2 `-O3` vs FTLC `0.4.28 -O3` (**`ALL_KERNELS_OK|sink=4245305704`**).
- **Packaging & CI** : les **7 kernels C99** (`xl_browser`, `xl_html_shield`, `xeno_media`, `xl_dom`, `xl_paint`, `xl_css`, `xl_layout`, tous **`<= 350 000 B`**, zéro `-lm`) sont packagés dans `xeno-browser.spec`, liés statiquement dans `native_host_rs/` (`xeno-shell.exe` `v12.0.0`, **`935 KB` / `957 952 B`**, 0 crate externe, `122/122 cargo test`, double-buffered DIB flip `#342`, D2D/DXGI/Vulkan/VRR/CPU doctor, lecteur hors-ligne `Ctrl+Alt+R`, favicons `ICoreWebView2_15`, `--ephemeral`, `--app`, Mica opt-in, EcoQoS `eco_qos=OK`, Always-on-Top/opacity, AMOLED, RTL, XInput, `WM_GESTURE`, `--doctor`, `--smoke-gui` PASS), et buildés/testés par `ci.yml` / `release-binaries.yml` (`build-macos` découplé non bloquant).
- **Delta `v11.0.0` (`9034bb3`)** : CSS `grid-template-columns` (`#106`, `xl_css_parse_grid_cols`), décodeur SVG path minimal sans libm (`#109`, `xl_paint_svg_path`), `transform` 2D (`#112`, `xl_css_parse_transform`), cache LRU de glyphes rasterisés (`#343`, `xl_glyph_cache_t`, `xl_glyph_cache_init`, `xl_glyph_cache_draw_text`), compression delta inter-frames `XMD1` 64×64 (`#344`, `xeno_media_tile_delta_bound`, `xeno_media_pack_tile_delta`, `xeno_media_unpack_tile_delta`), dithering ordonné Bayer 4×4 (`#353`, `xl_paint_gradient_v_dithered`), rééchantillonnage bilinéaire/Lanczos-2 sans libm (`#354`, `xl_paint_resample_bilinear`, `xl_paint_resample_lanczos2`), et méta CSP stricte littérale dans `xeno_offline_reader._build_safe_reader_html`.
- **Delta `v12.0.0` (`66be0cc`)** : **12 nouveaux kernels zéro-`-lm` (`31 → 43`)** — interpréteur JS-subset (`#101`, `xl_js_eval`), VM Wasm MVP `i32` (`#119`, `xl_wasm_run`), allocateur bump-arena + huge-page hint (`#341`/`#349`, `xl_arena_t`, `xl_arena_init`, `xl_arena_alloc`, `xl_arena_reset`, `xl_arena_hint_hugepages`), décodeurs QOI + PNG stored-DEFLATE (`#110`, `xeno_img_decode_qoi`, `xeno_img_decode_png_stored`), rééchantillonneur audio polyphase Q15 (`#345`, `xeno_audio_resample_polyphase`), FFT radix-2 (`#346`, `xeno_audio_fft_magnitude`), HPF 80 Hz + NLMS AEC (`#357`, `xeno_audio_hpf_aec`), file work-stealing de tuiles (`#358`, `xeno_tile_job_t`, `xeno_tile_deque_t`, `xeno_media_decode_tiles_deque`), Bidi UTF-8 arabe/hébreu (`#103`, `xl_bidi_reorder_utf8`), inspecteur DOM JSON (`#115`, `xl_dom_inspect_tree`), transitions CSS cubic-bezier & lerp ARGB (`#114`, `XL_TIMING_*`, `xl_css_eval_transition`, `xl_css_lerp_argb`), sélection texte canvas (`#113`, `xl_layout_select_text_range`), pagination multi-colonnes e-book (`#117`, `xl_page_col_t`, `xl_layout_paginate_columns`), compositeur maths LaTeX (`#321`, `xl_math_box_t`, `xl_math_layout_expr`), chemins rapides AVX2/NEON gardés (`#118`), gate SSIM/ΔE `--compare-dir` (`#120`, `benchmarks/xl_diff_harness.py`), et builder `-flto` + `llvm-bolt` optionnel (`#348`, `tools/build_c99_lto.py`).

**Principe** : posséder toute la chaîne de rendu en C99 natif, réutiliser ce qui existe déjà dans XENO, et n'emprunter que ce qui coûterait des années (moteur JS complet ES2023).

## Non-objectifs (honnêtes)
- **Portée des VM P5 (`v12.0.0`)** : `xl_js_eval` (`#101`) est un interpréteur **sous-ensemble JS** minimal (`let`/`var`, `if`/`while`, arithmétique/logique, `document.title`, cap 100k ops) et `xl_wasm_run` (`#119`) une VM **Wasm MVP `i32`** (mémoire linéaire sandboxée + cap de fuel) — ni QuickJS ES2023 complet ni WASI/GC/SIMD.
- Pas de parité Chromium : ce moteur sert la lane lecture XENO ; la lane Live WebView2 reste pour le web interactif.
- Sous-ensembles honnêtes `v12.0.0` : rendu bitmap 8×8 AA 2×2 (pas TrueType/OpenType complet), décodeurs image `#110` limités à QOI + PNG stored-DEFLATE (JPEG/WebP/PNG compressé via Pillow/WebView2), `#103` inversion de runs RTL arabe/hébreu (pas HarfBuzz complet), `#118` AVX2/NEON gardés `#if defined(__AVX2__) && !defined(__FTLC__)` avec repli scalaire vérifié bit-exact, `#120` gate SSIM/ΔE `--compare-dir` sans corpus Chromium de 50 sites embarqué, `#341` arène bump monotone isolée par tâche.
- Tout chiffre publié vient d'un run réel, jamais d'une estimation.

## Phases (chacune avec un critère de done vérifiable)

| # | Phase | Contenu | Statut `v12.0.0` | Réutilise |
|---|---|---|---|---|
| P0 | **DOM / parseur HTML** | tokenizer + tree builder + entités HTML4 + foster parenting + `xl_dom_extract_meta` + `xl_dom_query_selector_all` + **`xl_bidi_reorder_utf8` (`#103`)** + **`xl_dom_inspect_tree` (`#115`)** | ✅ Livré (`v12.0.0`) | `xl_html_shield.c` |
| P1 | **CSS** | parseur, spécificité, `!important`, `:root`/`var()`, `rgb`/`rgba`/`hsl`/`hsla`, hex 3/4/8, 35 noms, `em`/`rem`, shorthands, `xl_css_merge_inline`, `xl_css_eval_calc`, `xl_css_match_style_ex`, `xl_css_filter_media`, `xl_css_match_pseudo`, `xl_css_parse_grid_cols`, `xl_css_parse_transform`, **`xl_css_eval_transition` / `xl_css_lerp_argb` (`#114`)** | ✅ Livré (`v12.0.0`) | — |
| P2 | **Layout** | block/inline, margin collapsing, `<style>`, `style="..."`, `flex`, `grid` basique, `border-box`, `min/max-width`, `opacity`, `visibility`, `text-align` + word-wrap, bordures/côté, `underline`, `ul`/`ol`/`hr`/`blockquote`, `overflow: hidden`, `position`, `z-index`, `<table>`, `<img>`, `hit_test`, `paint_dirty`, `transform`, **`select_text_range` (`#113`)**, **`paginate_columns` (`#117`)**, **`math_layout_expr` (`#321`)**, **`xl_arena_*` (`#341`/`#349`)** | ✅ Livré (`v12.0.0`) | `xl_layout_and_cull` |
| P3 | **Paint + compositeur + média** | RGBA8 zero-div `/255`, font 8×8, `text`, `border`, `rounded_rect`, clipped paint, `scroll_blit`, `gradient_v`, `text_aa`, `box_shadow`, `svg_path`, `glyph_cache`, `gradient_v_dithered`, `resample_bilinear`/`lanczos2`, `XMT1`/`XMD1`, **`QOI/PNG stored` (`#110`)**, **`AVX2/NEON gardé` (`#118`)**, **`resample_polyphase` (`#345`)**, **`fft_magnitude` (`#346`)**, **`hpf_aec` (`#357`)**, **`decode_tiles_deque` (`#358`)** | ✅ Livré (`v12.0.0`) | `xeno_media_codec.c` (`XMG2`/`XMT1`/`XMD1`) |
| P4 | **Réseau + sécurité + offline** | fetch, cache, SSRF pinning, `xl_url_rules_match`, aperçu offline Rust (`Ctrl+Alt+R`), `xeno_offline_reader.py` (`#57` + CSP stricte `v11.0`) | ✅ Livré | `KeepAliveHTTPPool`, `xvm_mmap_vault.py` |
| P5 | **JS / Wasm sandboxés** | **`xl_js_eval` (`#101`, sous-ensemble JS C99 pur)** + **`xl_wasm_run` (`#119`, VM Wasm MVP `i32` C99 pure)** | ✅ Livré (`v12.0.0`, sous-ensembles purs C99) | `xl_browser_runtime.c` |
| P6 | **Diff & garde-fous** | harnais déterministe 5 pages + **`SSIM/ΔE --compare-dir` (`#120`)** + fuzz différentiel (`#260`) + **`build_c99_lto.py` (`#348`)** + parité GCC/FTLC/UBSan **43 kernels zéro-`-lm` (`sink=4262399378`)** | ✅ Livré (`v12.0.0`) | `benchmarks/` |

## Règles d'ingénierie
- Chaque module C99 : API `xl_*` déclarée dans `kernels/xeno_kernels.h`, zéro dépendance, pure ISO C99, zéro récursion non bornée, zéro `malloc` non vérifié, NaN/overflow-safe, testé par `ctypes` dans `tests/`.
- Toutes les fonctions internes sont `static` sauf celles exportées `XENO_KERNEL_API`.
- Les 7 DLL sont compilées avec `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared`.
- ABI 100 % rétrocompatible de `v7.2.0` → `v8.0.0` → `v8.1.0` → `v8.2.0` → `v9.0.0` → `v11.0.0` → `v12.0.0`.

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

## Mesures `v9.0.0` (commit `6a0fc63`, branche source `dde5d69`, Windows 10 x64, `2027-01-02`)

### 1. Nouvelles briques XL-Engine v9.0 (`#57`, `#60`, `#102`, `#111`, `#254`)
- **Codec tuilé `XMT1` 64×64 (`#254`, `kernels/xeno_media_codec.c`)** : `xeno_media_tiled_bound(w, h, bpp)`, `xeno_media_pack_tiled_image(...)`, `xeno_media_unpack_tile(...)` (tuiles partielles en bordure, CRC32 en-tête+répertoire, vérification de répertoire contigu, out-params différés en cas d'erreur).
- **Texte anti-aliasé (`#102`, `kernels/xl_paint.c`)** : `xl_paint_text_aa(..., scale, clip_x, clip_y, clip_w, clip_h)` — supersampling 2×2 bilinéaire + préservation des stems, floor sans branche (**`9.2×`** d'accélération sur GCC).
- **Ombres portées (`#111`, `kernels/xl_paint.c`)** : `xl_paint_box_shadow(..., radius, offset_x, offset_y, blur, spread, argb, clip_x, clip_y, clip_w, clip_h)` — chute smoothstep SDF, remplissage rapide cœur plat, clipping ciseaux strict.
- **Repeint incrémental dirty-rect (`#60`, `kernels/xl_layout.c`)** : `xl_layout_paint_dirty(..., scroll_y, dirty_x, dirty_y, dirty_w, dirty_h, visible_out)` — buffer décalé pour équivalence bit-exacte dans le rectangle invalide, **zéro octet touché hors zone**.
- **Lecteur hors-ligne P4 (`#57`, `xeno_offline_reader.py`)** : `OfflineRenderResult` (`.to_dict(include_binary=False)`), `OfflineReader`, `render_offline_page(..., emit_png=True, pack_xmt1=False, prefer_cli=False, use_native=True)`, `list_cached_urls`, `encode_rgba_png` ; charge `kernels/xl_layout.dll`, `kernels/xl_dom.dll`, `kernels/xeno_media.dll` (`winmode=0x00001100`), fallback CLI `shell=False` et pur Python, échappement strict `html.escape(..., quote=True)`.

### 2. Parité & benchmarks C99 (24 kernels) : GCC 15.2 `-O3` vs FTLC `0.4.28 -O3` (`benchmarks/bench_kernels_c99.c`)

Déterminisme vérifié bit-exact sur les deux compilateurs : **`ALL_KERNELS_OK|sink=4245305704`** (identique GCC et FTLC).

| # | Kernel | GCC 15.2 `-O3` | FTLC `0.4.28 -O3` |
|---:|---|---:|---:|
| 1 | `xl_dom` | `386.689 ms` (`32.3 MB/s`) | `412.262 ms` (`30.3 MB/s`) |
| 2 | `xl_css` | `226.245 ms` (`24.3 MB/s`) | `170.069 ms` (`32.3 MB/s`) |
| 3 | `xl_paint_opaque` | `29.691 ms` (`5690.7 Mpx/s`) | `70.931 ms` (`2382.0 Mpx/s`) |
| 4 | `xl_paint_alpha` | `442.025 ms` (`382.2 Mpx/s`) | `498.674 ms` (`338.8 Mpx/s`) |
| 5 | `xl_html_shield` | `4.204 ms` (`1189 ops/ms`) | `3.526 ms` (`1418 ops/ms`) |
| 6 | `xeno_media_xmg2` | `33.250 ms` (`112.8 MB/s`) | `36.070 ms` (`104.0 MB/s`) |
| 7 | `xl_layout_cull` | `11.304 ms` (`442.3 Mblk/s`) | `11.955 ms` (`418.2 Mblk/s`) |
| 8 | `xl_layout_p2` | `111.318 ms` (`179.7 fps`) | `105.839 ms` (`189.0 fps`) |
| 9 | `xl_paint_text` | `3.017 ms` (`8120.4 kglyph/s`) | `5.188 ms` (`4722.3 kglyph/s`) |
| 10 | `xl_paint_rounded_rect` | `2.638 ms` (`6309.0 Mpx/s`) | `6.338 ms` (`2625.6 Mpx/s`) |
| 11 | `xl_layout_flex_text` | `36.985 ms` (`1622.3 fps`) | `50.286 ms` (`1193.2 fps`) |
| 12 | `xl_css_eval_calc` | `20.183 ms` (`4955 ops/ms`) | `17.888 ms` (`5590 ops/ms`) |
| 13 | `xl_paint_gradient_v` | `65.746 ms` (`389.4 Mpx/s`) | `68.197 ms` (`375.4 Mpx/s`) |
| 14 | `xl_paint_scroll_blit` | `40.358 ms` (`4614.7 Mpx/s`) | `35.976 ms` (`5176.7 Mpx/s`) |
| 15 | `xl_layout_hit_test` | `38.717 ms` (`1291 ops/ms`) | `31.783 ms` (`1573 ops/ms`) |
| 16 | `xl_url_rules_match` | `47.435 ms` (`3162 ops/ms`) | `51.560 ms` (`2909 ops/ms`) |
| 17 | `xl_dom_extract_meta` | `55.558 ms` (`360 ops/ms`) | `82.803 ms` (`242 ops/ms`) |
| 18 | `xl_dom_query_selector_all` | `185.079 ms` (`675.2 MB/s`) | `361.632 ms` (`345.6 MB/s`) |
| 19 | `xl_css_filter_media` | `53.067 ms` (`942 ops/ms`) | `188.796 ms` (`265 ops/ms`) |
| 20 | `xl_layout_table_pos_z` | `20.622 ms` (`2909.5 fps`) | `60.604 ms` (`990.0 fps`) |
| 21 | **`xeno_media_xmt1`** *(nouveau v9.0)* | `39.412 ms` (`95.1 MB/s`) | `79.373 ms` (`47.2 MB/s`) |
| 22 | **`xl_paint_text_aa`** *(nouveau v9.0)* | `129.949 ms` (`50.8 kglyph/s`) | `258.040 ms` (`25.6 kglyph/s`) |
| 23 | **`xl_paint_box_shadow`** *(nouveau v9.0)* | `47.734 ms` (`94.3 Mpx/s`) | `86.329 ms` (`52.2 Mpx/s`) |
| 24 | **`xl_layout_paint_dirty`** *(nouveau v9.0)* | `27.718 ms` (`2164.7 fps`) | `40.436 ms` (`1483.8 fps`) |

### 3. Qualité vérifiée (`xl-engine-v9` `6a0fc63`)
- 7 DLLs compilées sans warning (`gcc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared`, `-lm` pour `xl_paint`, `xl_css`, `xl_layout`).
- `python -m pytest tests/test_xl_v9_engine.py -q` : **`15 passed in 0.60s`** (`PYTEST_RC=0`).
- `python -m ruff check xeno_offline_reader.py tests/test_xl_v9_engine.py` : `All checks passed!` (`RUFF_RC=0`).
- `python -m mypy --explicit-package-bases --ignore-missing-imports --no-error-summary xeno_offline_reader.py tests/test_xl_v9_engine.py` : clean (`MYPY_RC=0`).

## Mesures `v11.0.0` (commit `9034bb3`, Windows 10 x64, `2027-01-02`)

### 1. Nouvelles briques XL-Engine v11.0 (`#106`, `#109`, `#112`, `#343`, `#344`, `#353`, `#354`) — zéro `-lm`
- **CSS Grid (`#106`, `kernels/xl_css.c` + `kernels/xl_layout.c`)** : `xl_css_parse_grid_cols(val, n, track_vals, is_fr, cap)` (`px`, `em`, `rem`, `fr`, `repeat(N, ...)`), benchmark `xl_layout_grid` (correctif `*inner_h_out = total_h` pour hauteur de conteneur grille).
- **SVG Path minimal (`#109`, `kernels/xl_paint.c`)** : `xl_paint_svg_path(fb, fb_w, fb_h, path_d, path_len, fill_argb, stroke_argb, stroke_w, clip_x, clip_y, clip_w, clip_h)` — rastériseur stroke/fill AA sans `libm`.
- **Transform 2D (`#112`, `kernels/xl_css.c` + `kernels/xl_layout.c`)** : `xl_css_parse_transform(val, n, tx_out, ty_out, sx_out, sy_out)` (`translate`, `scale`, `translateX/Y`, `scaleX/Y`, `none`), benchmark `xl_layout_transform`.
- **Cache LRU de glyphes (`#343`, `kernels/xl_paint.c`)** : struct `xl_glyph_cache_t` (`64` slots, échelle max `4`), `xl_glyph_cache_init(cache)`, `xl_glyph_cache_draw_text(...)` — évite le supersampling 2×2 redondant (**`12.3×` GCC / `13.0×` FTLC** plus rapide que `xl_paint_text_aa`).
- **Compression delta inter-frames `XMD1` (`#344`, `kernels/xeno_media_codec.c`)** : `xeno_media_tile_delta_bound(w, h, bpp)`, `xeno_media_pack_tile_delta(...)`, `xeno_media_unpack_tile_delta(...)` sur tuiles 64×64.
- **Dithering ordonné Bayer 4×4 (`#353`, `kernels/xl_paint.c`)** : `xl_paint_gradient_v_dithered(fb, fb_w, fb_h, x, y, w, h, top_argb, bot_argb)` réduisant le *color banding* Obsidian 8-bit.
- **Rééchantillonnage bilinéaire & Lanczos-2 (`#354`, `kernels/xl_paint.c`)** : `xl_paint_resample_bilinear(...)` et `xl_paint_resample_lanczos2(...)` sans `libm` (correctif factorielles Horner `xp_sin_pi_d`).
- **CSP stricte (`xeno_offline_reader.py`)** : balise littérale `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:;">` intégrée dans `_build_safe_reader_html`.

### 2. Tailles des 7 DLL C99 (GCC 15.2 `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes`, **zéro `-lm`**, budget `<= 300 000 B`)

| DLL | Taille exacte (octets) | Statut budget (`<= 300 000 B`) |
|---|---:|---|
| `xl_browser.dll` | `40 511 B` | ✅ PASS |
| `xl_html_shield.dll` | `48 423 B` | ✅ PASS |
| `xeno_media.dll` | `68 737 B` | ✅ PASS |
| `xl_dom.dll` | `81 712 B` | ✅ PASS |
| `xl_paint.dll` | `103 774 B` | ✅ PASS |
| `xl_css.dll` | `106 640 B` | ✅ PASS |
| `xl_layout.dll` | `228 740 B` | ✅ PASS |

### 3. Parité 31 kernels zéro-`-lm` : GCC 15.2 `-O3` vs FTLC `0.4.28 -O3` vs FTLC `0.4.28 -O1 -fsanitize=undefined`

Déterminisme vérifié bit-exact sur les **3 builds** (`benchmarks/bench_kernels_c99.c`, **zéro `-lm`**, **31 kernels** : les 24 kernels `v9.0` + 7 nouveaux `v11.0`) :
- **GCC 15.2 `-O3`** : **`ALL_KERNELS_OK|sink=4245438238`**
- **FTLC `0.4.28 -O3`** : **`ALL_KERNELS_OK|sink=4245438238`**
- **FTLC `0.4.28 -O1 -fsanitize=undefined`** : **`ALL_KERNELS_OK|sink=4245438238`**

Liste complète des **31 kernels** vérifiés : `xl_dom`, `xl_css`, `xl_paint_opaque`, `xl_paint_alpha`, `xl_html_shield`, `xeno_media_xmg2`, `xl_layout_cull`, `xl_layout_p2`, `xl_paint_text`, `xl_paint_rounded_rect`, `xl_layout_flex_text`, `xl_css_eval_calc`, `xl_paint_gradient_v`, `xl_paint_scroll_blit`, `xl_layout_hit_test`, `xl_url_rules_match`, `xl_dom_extract_meta`, `xl_dom_query_selector_all`, `xl_css_filter_media`, `xl_layout_table_pos_z`, `xeno_media_xmt1`, `xl_paint_text_aa`, `xl_paint_box_shadow`, `xl_layout_paint_dirty`, **`xl_layout_grid`**, **`xl_paint_svg_path`**, **`xl_layout_transform`**, **`xl_glyph_cache_draw_text`**, **`xeno_media_xmd1`**, **`xl_paint_gradient_v_dithered`**, **`xl_paint_resample_lanczos2`**.

Mesures clés des **7 nouveaux kernels `v11.0`** (source : rapport `xl-engine-v11` board `#89`, `9034bb3`) :

| # | Kernel | GCC 15.2 `-O3` | FTLC `0.4.28 -O3` | FTLC `0.4.28 -O1 -fsanitize=undefined` |
|---:|---|---:|---:|---:|
| 25 | **`xl_layout_grid`** (`#106`) | `12.762 ms` (`16 ops/ms`) | `4.443 ms` (`45 ops/ms`) | `8.011 ms` (`25 ops/ms`) |
| 26 | **`xl_paint_svg_path`** (`#109`) | `10.834 ms` (`2 ops/ms`) | `16.177 ms` (`1 ops/ms`) | `25.192 ms` (`1 ops/ms`) |
| 27 | **`xl_layout_transform`** (`#112`) | `12.589 ms` (`16 ops/ms`) | `1.904 ms` (`105 ops/ms`) | `5.059 ms` (`40 ops/ms`) |
| 28 | **`xl_glyph_cache_draw_text`** (`#343`) | `15.552 ms` (`488.7 kglyph/s`) | `11.907 ms` (`638.3 kglyph/s`) | `23.323 ms` (`325.9 kglyph/s`) |
| 29 | **`xeno_media_xmd1`** (`#344`) | `27.632 ms` (`135.7 MB/s`) | `29.612 ms` (`126.6 MB/s`) | `48.393 ms` (`77.5 MB/s`) |
| 30 | **`xl_paint_gradient_v_dithered`** (`#353`) | `116.957 ms` (`218.9 Mpx/s`) | `72.757 ms` (`351.9 Mpx/s`) | `140.166 ms` (`182.6 Mpx/s`) |
| 31 | **`xl_paint_resample_lanczos2`** (`#354`) | `33.320 ms` (`16.6 Mpx/s`) | `31.288 ms` (`17.7 Mpx/s`) | `89.280 ms` (`6.2 Mpx/s`) |

*(Gain cache glyphes vs `xl_paint_text_aa` dans le même run : `39.8 kglyph/s` GCC / `49.0 kglyph/s` FTLC → **`12.3×` GCC / `13.0×` FTLC**.)*

### 4. Qualité vérifiée (`xl-engine-v11` `9034bb3`)
- `pytest tests/test_xl_v11_engine.py tests/test_xl_v9_engine.py -q` : **`28 passed in 1.02s`** (exit 0).
- `ruff check xeno_offline_reader.py tests/test_xl_v11_engine.py` : `All checks passed!`.
- `mypy --explicit-package-bases --ignore-missing-imports --no-error-summary xeno_offline_reader.py` : 0 erreur (Win & `--platform linux`).
- Symboles exportés vérifiés par `objdump -p` (24 kernels antérieurs préservés + nouveaux symboles dans `xl_css.dll`/`xl_layout.dll`/`xl_paint.dll`/`xeno_media.dll`).

## Mesures `v12.0.0` (commit `66be0cc`, Windows 10 x64, `2027-01-02`)

### 1. Nouvelles briques XL-Engine v12.0 (17 items C99/harness/LTO + helper `#349`, **zéro `-lm`**)
- **`kernels/xl_browser_runtime.c`** :
  - **`#101` `xl_js_eval`** : interpréteur sous-ensemble JS minimal (nombres, chaînes, `let`/`var`, `if`/`while`, arithmétique/logique, `document.title`, cap 100k ops).
  - **`#119` `xl_wasm_run`** : VM binaire WebAssembly MVP (`\0asm` v1, sections Type/Function/Memory/Export/Code, ops `i32`/locals/`if`/`loop`/`br`, mémoire linéaire sandboxée + fuel cap).
  - **`#341` `xl_arena_t` / `xl_arena_init` / `xl_arena_alloc` / `xl_arena_reset`** : allocateur bump-arena monotone (isolation par tâche sans mutex).
  - **`#349` `xl_arena_hint_hugepages`** : utilitaire portable d'indice huge-pages avec repli sûr.
- **`kernels/xeno_media_codec.c`** :
  - **`#110` `xeno_img_decode_qoi` & `xeno_img_decode_png_stored`** : décodeur QOI pur C99 + PNG stored-DEFLATE (vérifications CRC/bornes).
  - **`#345` `xeno_audio_resample_polyphase`** : rééchantillonneur PCM16 polyphase windowed-sinc Q15 zéro-`libm`.
  - **`#346` `xeno_audio_fft_magnitude`** : FFT radix-2 itérative Cooley-Tukey + fenêtre Hann (puissances de 2 jusqu'à 1024).
  - **`#357` `xeno_audio_hpf_aec`** : filtre passe-haut biquad 80 Hz + annuleur d'écho adaptatif NLMS.
  - **`#358` `xeno_tile_job_t` / `xeno_tile_deque_t` / `xeno_media_decode_tiles_deque`** : file work-stealing bornée + dépaqueteur de tuiles par lot.
- **`kernels/xl_dom.c`** :
  - **`#103` `xl_bidi_reorder_utf8`** : décodage UTF-8 + inversion de runs RTL arabe/hébreu.
  - **`#115` `xl_dom_inspect_tree`** : export JSON structuré de l'arbre DOM.
- **`kernels/xl_css.c`** :
  - **`#114` `XL_TIMING_*` / `xl_css_eval_transition` / `xl_css_lerp_argb`** : interpolateur linear/ease/cubic-bezier & interpolation ARGB.
- **`kernels/xl_layout.c`** :
  - **`#113` `xl_layout_select_text_range`** : hit-test de sélection texte sur le canvas XL.
  - **`#117` `xl_page_col_t` / `xl_layout_paginate_columns`** : pagination multi-colonnes e-book.
  - **`#321` `xl_math_box_t` / `xl_math_layout_expr`** : compositeur de formules LaTeX pur C99 (`\frac`, `^`, `_`, `\sqrt`, symboles grecs).
- **`#118` Fast-paths SIMD AVX2/NEON gardés** (`kernels/xl_paint.c` `xp_fill_span` & `kernels/xeno_media_codec.c` `xeno_media_h264_bipred_conv3x3`) : gardés sous `#if defined(__AVX2__) && !defined(__FTLC__)` et `#elif (defined(__ARM_NEON) || defined(__ARM_NEON__)) && !defined(__FTLC__)`, vérifiés **bit-exacts** avec le repli scalaire.
- **`#120` Diff visuel SSIM/ΔE** (`benchmarks/xl_diff_harness.py`) : `compute_ssim_rgba`, `compute_delta_e` et flag `--compare-dir` (comportement par défaut `ALL_PAGES_OK` préservé).
- **`#348` Optimiseur `-flto` / `llvm-bolt` optionnel** (`tools/build_c99_lto.py`) : build des 7 bibliothèques partagées avec `-flto` vérifié (`<= 350 000 B` chacune).

### 2. Tailles des 7 DLL C99 (GCC 15.2 `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes`, **zéro `-lm`**, budget `<= 350 000 B`, board `#112`)

| DLL | Taille exacte (octets) | Statut budget (`<= 350 000 B`) |
|---|---:|---|
| `xl_browser.dll` | `74 729 B` | ✅ PASS |
| `xl_html_shield.dll` | `48 423 B` | ✅ PASS |
| `xeno_media.dll` | `84 352 B` | ✅ PASS |
| `xl_dom.dll` | `85 489 B` | ✅ PASS |
| `xl_paint.dll` | `103 774 B` | ✅ PASS |
| `xl_css.dll` | `108 417 B` | ✅ PASS |
| `xl_layout.dll` | `239 996 B` | ✅ PASS |

### 3. Parité 43 kernels zéro-`-lm` : GCC 15.2 `-O3` vs FTLC `0.4.28 -O3` vs FTLC `0.4.28 -O1 -fsanitize=undefined`

Déterminisme vérifié **bit-exact** sur les **3 builds** (`benchmarks/bench_kernels_c99.c`, **zéro `-lm`**, **43 lignes `BENCH|`** — les 31 kernels `v11.0` + 12 nouveaux `v12.0`) :
- **GCC 15.2 `-O3`** : **`ALL_KERNELS_OK|sink=4262399378`** (43 `BENCH|`)
- **FTLC `0.4.28 -O3`** : **`ALL_KERNELS_OK|sink=4262399378`** (43 `BENCH|`)
- **FTLC `0.4.28 -O1 -fsanitize=undefined`** : **`ALL_KERNELS_OK|sink=4262399378`** (0 hit UBSan)

Liste complète et vérifiée des **43 kernels** (`benchmarks/bench_kernels_c99.c`) :
1. `xl_dom` · 2. `xl_css` · 3. `xl_paint_opaque` · 4. `xl_paint_alpha` · 5. `xl_html_shield` · 6. `xeno_media_xmg2` · 7. `xl_layout_cull` · 8. `xl_layout_p2` · 9. `xl_paint_text` · 10. `xl_paint_rounded_rect` · 11. `xl_layout_flex_text` · 12. `xl_css_eval_calc` · 13. `xl_paint_gradient_v` · 14. `xl_paint_scroll_blit` · 15. `xl_layout_hit_test` · 16. `xl_url_rules_match` · 17. `xl_dom_extract_meta` · 18. `xl_dom_query_selector_all` · 19. `xl_css_filter_media` · 20. `xl_layout_table_pos_z` · 21. `xeno_media_xmt1` · 22. `xl_paint_text_aa` · 23. `xl_paint_box_shadow` · 24. `xl_layout_paint_dirty` · 25. `xl_layout_grid` · 26. `xl_paint_svg_path` · 27. `xl_layout_transform` · 28. `xl_glyph_cache_draw_text` · 29. `xeno_media_xmd1` · 30. `xl_paint_gradient_v_dithered` · 31. `xl_paint_resample_lanczos2` · **32. `xl_js_eval`** · **33. `xl_wasm_run`** · **34. `xl_arena`** · **35. `xeno_img_qoi_png`** · **36. `xeno_audio_resample_polyphase`** · **37. `xeno_audio_fft_magnitude`** · **38. `xeno_audio_hpf_aec`** · **39. `xeno_media_decode_tiles_deque`** · **40. `xl_bidi_reorder_utf8`** · **41. `xl_dom_inspect_tree`** · **42. `xl_css_transition`** · **43. `xl_layout_select_paginate_math`**.

### 4. Qualité vérifiée (`xl-c99-v12` `66be0cc`, board `#112`)
- `python -m pytest tests/test_xl_v12_engine.py tests/test_xl_v11_engine.py tests/test_xl_v9_engine.py -q` : **`40 passed in 176.90s`** (incl. build `-flto` des 7 DLLs).
- `python -m ruff check benchmarks/xl_diff_harness.py tools/build_c99_lto.py tests/test_xl_v12_engine.py` : `All checks passed!`.
- `python -m mypy --explicit-package-bases --ignore-missing-imports --no-error-summary benchmarks/xl_diff_harness.py tools/build_c99_lto.py` (Win & `--platform linux`) : exit 0 (0 erreur).
