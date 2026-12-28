# XL-Engine — moteur de rendu maison (style Servo)

**Statut** : plan 2026-12-28. Briques livrées : P0 `kernels/xl_dom.c` (HTML → DOM, entités HTML4 complètes, foster parenting de table), **P1 `kernels/xl_css.c` (CSS parser, commentaires, at-rules, sélecteurs composés, spécificité, `!important` cascade)**, **P2 `kernels/xl_layout.c` (box layout block/inline, margin collapsing CSS 2.1, `display: none/block/inline`, wrapping inline, culling & `xl_layout_paint_doc` bout-en-bout P0/P1 → P2 → P3)**, P3 `kernels/xl_paint.c` (boîtes RGBA8, division `/255` exacte sans division + déroulage 4 px), **CLI statique autonome `tools/xeno_xl_cli.c` (compilé en GCC `-O3` + FTLC `0.4.28 -O3` : `dom`, `css`, `shield`, `render` → XMG2/PPM)**, aperçu `tools/xl_engine_preview.py --p2`, fuzz déterministe `tests/test_xl_fuzz.py`, bench `benchmarks/bench_xl_dom.py` + `benchmarks/bench_v7_production.py` + `benchmarks/bench_kernels_c99.c` (GCC vs FTLC `0.4.28`). Les **7 kernels C99** sont packagés dans `xeno-browser.spec`, liés statiquement dans `native_host_rs/` (`xeno-shell.exe`), et buildés/testés par `ci.yml` / `release-binaries.yml`.
**Principe** : posséder toute la chaîne de rendu en C99 natif, réutiliser ce qui existe déjà dans XENO, et n'emprunter que ce qui coûterait des années (moteur JS).

## Non-objectifs (honnêtes)
- Pas de moteur JS maison : on embarquera QuickJS (ou équivalent) à la phase P5.
- Pas de parité Chromium : ce moteur servira d'abord la lane lecture XENO ; la lane Live WebView2 reste pour le web interactif tant que le moteur n'est pas mûr.
- Pas de promesse de délai : chaque phase est mesurée avant d'être déclarée faite.

## Phases (chacune avec un critère de done vérifiable)

| # | Phase | Contenu | Done | Réutilise |
|---|---|---|---|---|
| P0 | **DOM / parseur HTML** | tokenizer + tree builder + entités HTML de base + auto-fermeture simple | dump canonique déterministe + tests ctypes | `xl_html_shield.c` (pré-nettoyage) |
| P1 | CSS | parseur de feuilles + sélecteurs simples (tag, classe, id) + cascade | computed style sérialisable + tests | `xl_gsub` ? non : rien |
| P2 | Layout | boîtes block/inline, marges qui se collent, mesure de texte approximative | boîte de chaque nœud `x,y,w,h` + tests de géométrie | `xl_layout_and_cull` (AABB, culling) |
| P3 | Paint + compositeur | framebuffer RGB/RGBA → image XMG2, scroll = re-cull | capture PNG d'une page de test | `xeno_media_codec.c` (XMG2), `xvm_arena.py` |
| P4 | Réseau + sécurité | fetch, cache, SSRF pinning déjà là | une page réelle rendue offline depuis XVM | `KeepAliveHTTPPool`, `xvm_mmap_vault.py` |
| P5 | JS | embedding QuickJS + DOM bindings minimaux | un `<script>` de test modifie le DOM | QuickJS (dépendance externe, à vendorer) |
| P6 | Diff & garde-fous | comparaison de notre rendu vs WebView2 sur un corpus, seuils | rapport de divergence reproductible | `benchmarks/` |

## Règles d'ingénierie
- Chaque module C99 : API `xl_*` déclarée dans `kernels/xeno_kernels.h`, zéro dépendance, bornes sur toutes les entrées (taille, profondeur, nodes), testé par ctypes dans `tests/`.
- Pas de récursion non bornée, pas de malloc non vérifié, pas d'écriture hors buffer : les mêmes motifs que `xeno_media_codec.c`.
- Une fonctionnalité n'entre dans le browser (lane lecture) que quand P6 la mesure acceptable.
- Tout chiffre publié vient d'un run, jamais d'une estimation.

## Risques
- Le coût réel est dans P1–P3 (CSS + layout + paint), pas dans P0.
- La fidélité HTML (auto-fermeture, entités, quirks) est un puits : le parseur P0 est volontairement un sous-ensemble documenté.
- JS embedding (P5) ajoute une dépendance externe : décision à prendre le moment venu.

## Mesures (2026-12-25, Windows 10 x64, Python 3.10, MinGW gcc 15.2)

`benchmarks/bench_xl_dom.py` (baseline Python = `html.parser` qui ne fait que tokenizer, donc moins de travail que le chemin natif : majorant optimiste pour Python) :

| Échantillon | Taille | Nœuds éléments | xl_dom | Python tokenizer | Ratio |
|---|---:|---:|---:|---:|---:|
| `index.html` | 27.6 KiB | 216 | 67.7 MB/s | 5.6 MB/s | **12.1×** |
| `README.md` (texte pur) | 20.9 KiB | 3 | 100.6 MB/s | 157.1 MB/s | 0.6× |
| HTML synthétique | 1.0 MiB | 64 000 | 20.0 MB/s | 0.5 MB/s | **38.8×** |

La machine est partagée : les valeurs absolues varient d'un run à l'autre (jusqu'à ~2×) et deux runs ont donné `19.8×`/`23.9×` puis `12.1×`/`38.8×`. La lecture stable est qualitative : xl_dom gagne de loin sur du vrai HTML structuré, perd sur du texte pur sans balises (le scan entité par entité + le dump coûtent plus que le tokenizer Python qui ne fait presque rien). Une passe vectorisée est possible plus tard si P6 la demande.

`tools/xl_engine_preview.py` (viewport 1200×1600, `index.html`) : 209 blocs, 61 visibles, dom ~1.4 ms, layout ~0.2 ms, paint ~4.8 ms, XMG2 67.9 ms (22.5 KB), PNG 69.3 ms.

### Mesures v7 Production (`2026-12-27`, Windows 10 x64, Python 3.10, MinGW gcc 15.2)
Voir [`benchmarks/BENCHMARK_REPORT_v7_2026-12-27.md`](../benchmarks/BENCHMARK_REPORT_v7_2026-12-27.md) :
- **P1 `xl_css.c`** : `99.3 KiB` (`1 200` règles) parsées en **`2.15 ms` (`45.1 MB/s`)** ; `xl_css_match_style` (50 règles, spécificité + `!important`) **`46.2 µs/élément`**.
- **P3 `xl_paint.c` optimisé** (zero-div `/255` bit-exact `[0..65025]` + 4 px unroll) : opaque `1200×1600` (120 rects) **`1.432 ms` (`2 933 Mpx/s`)**, alpha-blend **`19.036 ms` (`220.6 Mpx/s`)**.
- **P0 `xl_dom.c`** : `index.html` (`29 355 B`, 235 nœuds) **`0.556 ms` (`50.4 MB/s`)**.
- **`xl_layout_and_cull_buffers`** : `10 000` blocs en **`0.077 ms`**.

