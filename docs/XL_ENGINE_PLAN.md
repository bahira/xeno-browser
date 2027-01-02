# XL-Engine — moteur de rendu maison (style Servo)

**Statut (`v8.0.0`, commit `f1490a4`)** : Briques livrées en ISO C99 pur sans dépendance externe :
- **P0 `kernels/xl_dom.c`** : HTML → DOM, entités HTML4 complètes, foster parenting de table.
- **P1 `kernels/xl_css.c` (`v8.0`)** : parseur CSS, commentaires, at-rules, sélecteurs composés, spécificité, `!important` cascade, **propriétés personnalisées `:root` / `var(--name, fallback)` itératif anti-cycle (`xl_css_extract_vars`)**, **couleurs `rgb()` / `rgba()` (`xl_css_parse_color`)**, **unités `em` / `rem` (base 16 px)**, **shorthands `margin` / `padding` 1–4 valeurs**, **`xl_css_merge_inline`**.
- **P2 `kernels/xl_layout.c` (`v8.0`)** : box layout block/inline, margin collapsing CSS 2.1, `display: none/block/inline`, **extraction automatique `<style>...</style>`**, **fusion inline `style="..."`**, **`display: flex` (`flex-direction: row|column`, `gap`, `justify-content: flex-start|center|space-between`)**, **`box-sizing: border-box`**, **`min-width` / `max-width`**, bordures/rayons/couleur de texte et capture de texte par boîte dans `xl_layout_paint_doc`.
- **P3 `kernels/xl_paint.c` + `kernels/xl_font.h` (`v8.0`)** : boîtes RGBA8 (division `/255` exacte sans division + déroulage 4 px), **police bitmap 8×8 ASCII 32..126 (`xl_font8x8[95][8]`, 95 glyphes)**, **`xl_paint_text`** (scale `[1, 8]`, clipping, alpha-blend `xp_div255`), **`xl_paint_border`** (non recouvrant), **`xl_paint_rounded_rect`** (distance au carré sans `sqrt`).
- **CLI statique autonome `tools/xeno_xl_cli.c`** : compilé en GCC `-O3` + FTLC `0.4.28 -O3` (`dom`, `css`, `shield`, `render`, **`--text <label>`** + stat `glyphs=`). Parité bit-exacte vérifiée (`CLI_XMG_MATCH=True SHA=99561C0AE253CCAD`).
- **P6 `benchmarks/xl_diff_harness.py` (`v8.0`)** : harnais de régression visuelle et déterminisme sur un corpus de 5 pages (`ALL_PAGES_OK`, 2 runs bit-identiques par page).
- **Packaging & CI** : les **7 kernels C99** (`xl_browser`, `xl_html_shield`, `xeno_media`, `xl_dom`, `xl_paint`, `xl_css`, `xl_layout`) sont packagés dans `xeno-browser.spec`, liés statiquement dans `native_host_rs/` (`xeno-shell.exe`, 604 KB, 0 crate externe), et buildés/testés par `ci.yml` / `release-binaries.yml` (macOS best-effort / nightly uniquement).

**Principe** : posséder toute la chaîne de rendu en C99 natif, réutiliser ce qui existe déjà dans XENO, et n'emprunter que ce qui coûterait des années (moteur JS).

## Non-objectifs (honnêtes)
- Pas de moteur JS maison : QuickJS (phase P5) n'est **pas encore embarqué** en `v8.0.0`.
- Pas de parité Chromium : ce moteur sert la lane lecture XENO ; la lane Live WebView2 reste pour le web interactif.
- Sous-ensembles CSS/Layout encore hors périmètre `v8.0.0` : `hsl()`/`hsla()`, `align-items` cross-axis, `overflow: hidden` hiérarchique, `position: relative/absolute`, `z-index`, grille `<table>`, placeholders `<img>`, dirty-rect incrémental, rendu P4 offline bout-en-bout depuis `xvm_mmap_vault.py`.
- Tout chiffre publié vient d'un run réel, jamais d'une estimation.

## Phases (chacune avec un critère de done vérifiable)

| # | Phase | Contenu | Statut `v8.0.0` | Réutilise |
|---|---|---|---|---|
| P0 | **DOM / parseur HTML** | tokenizer + tree builder + entités HTML4 + foster parenting | ✅ Livré | `xl_html_shield.c` |
| P1 | **CSS** | parseur, spécificité, `!important`, `:root`/`var()`, `rgb()`/`rgba()`, `em`/`rem`, shorthands, `xl_css_merge_inline` | ✅ Livré (`hsl()` backlog) | — |
| P2 | **Layout** | block/inline, margin collapsing, `<style>`, inline `style="..."`, `display: flex` (`row`/`column`/`gap`/`justify-content`), `border-box`, `min/max-width` | ✅ Livré (`align-items`/grid/overflow backlog) | `xl_layout_and_cull` |
| P3 | **Paint + compositeur** | RGBA8 zero-div `/255`, font 8×8 (`xl_font.h`), `xl_paint_text`, `xl_paint_border`, `xl_paint_rounded_rect` | ✅ Livré | `xeno_media_codec.c` (`XMG2`) |
| P4 | **Réseau + sécurité** | fetch, cache, SSRF pinning + page réelle rendue offline depuis XVM | ☐ Partiel (briques prêtes, pipeline UI à câbler) | `KeepAliveHTTPPool`, `xvm_mmap_vault.py` |
| P5 | **JS** | embedding QuickJS + DOM bindings minimaux | ☐ Backlog | QuickJS (à vendorer) |
| P6 | **Diff & garde-fous** | harnais déterministe 5 pages (`benchmarks/xl_diff_harness.py`) + parité GCC/FTLC | ✅ Livré (`5/5 ALL_PAGES_OK` ; diff vs WebView2 SSIM à venir) | `benchmarks/` |

## Règles d'ingénierie
- Chaque module C99 : API `xl_*` déclarée dans `kernels/xeno_kernels.h`, zéro dépendance, pure ISO C99, zéro récursion non bornée, zéro `malloc` non vérifié, NaN/overflow-safe, testé par `ctypes` dans `tests/`.
- Toutes les fonctions internes sont `static` sauf celles exportées `XENO_KERNEL_API`.
- Les 7 DLL sont compilées avec `-O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared`.
- ABI 100 % rétrocompatible entre `v7.2.0` et `v8.0.0`.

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
