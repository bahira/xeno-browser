# XL-Engine — moteur de rendu maison (style Servo)

**Statut** : plan 2026-12-25. Première brique livrée : `kernels/xl_dom.c` (HTML → DOM).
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
