# GOAL 2026-12-25 (2) — Production-ready : XL-Engine P0/P3 + serveur MCP

> Remplace le plan GOAL précédent (MCP initial, livré et poussé : issues #27–#32, commits `1bc2d69`..`853b1fd`).

**Objectif** : rendre « production ready » les deux sous-systèmes construits aujourd'hui, avec un périmètre borné et vérifiable : les briques moteur C99 (`xl_dom`, `xl_paint`) et le serveur MCP (`mcp_server.py`). Ce n'est pas une promesse de parité navigateur : les phases P1+ du moteur restent planifiées dans `docs/XL_ENGINE_PLAN.md`.

## Milestones

| # | Milestone | Quick win | Done criterion |
|---|---|---|---|
| M1 | Robustesse C : fuzz déterministe `xl_dom` / `xl_paint` | ✅ | Test paramétré (~200 entrées adversariales seedées : bytes aléatoires, HTML tronqué à chaque position, entités/attributs cassés, NUL, UTF-8 invalide, nesting > cap, géométries NaN/∞) : aucun crash, invariants tenus, tout correctif découvert est appliqué et testé |
| M2 | Packaging & release des kernels moteur | ✅ | `xeno-browser.spec` embarque `xl_dom`/`xl_paint` ; `release-binaries.yml` les build sur les 3 OS ; YAML/JSON valides |
| M3 | HTML : foster parenting (contenu de table) | | `<table>text<b>x</b><tr><td>y</td></tr></table>` place texte et `<b>` avant la table (comme les navigateurs), `<td>` reste dans la table ; tests dédiés |
| M4 | MCP production : boucle stdio testée en subprocess + polish | | `pytest` lance le vrai process `mcp_server.py` (fausse API locale), échange initialize/tools/list/tools/call sur stdin/stdout ; EOF propre, `--version`, pas de traceback sur pipe cassé |
| M5 | Docs + QA complète + commit local | | README/plan à jour, `pytest` complet vert, ruff 0, mypy 0, commit local (pas de push sans approbation) |

## Séquencement
M1 (moi, C) ∥ M4 (subagent, Python) → M3 (moi, C ; même fichier que M1 donc séquentiel) → M2 (moi, spec/CI) → M5.

## Règles
- Chiffres mesurés uniquement ; tout écart est documenté dans `docs/XL_ENGINE_PLAN.md` ou `docs/goal/M4-mcp-production.md`.
- Revue socratique de chaque livrable de subagent avant acceptation.
- Pas de push, pas de PR sans approbation explicite.

## Ledger

| # | Statut | Vérifié | Risque résiduel |
|---|---|---|---|
| M1 | ✅ | `tests/test_xl_fuzz.py` (4 tests, ~250 entrées adversariales seedées) : aucun crash, invariants dump/nodes, tout-ou-rien du buffer de sortie ; a trouvé et fait corriger l'échappement des contrôles whitespace dans les valeurs d'attribut (`&#10;` etc.) | Fuzz déterministe, pas de fuzzer aléatoire continu |
| M2 | ✅ | `xeno-browser.spec` embarque `xl_dom`/`xl_paint` (3 plateformes) ; `release-binaries.yml` les build sur les 3 OS ; YAML valide + syntaxe spec OK | Pas de build PyInstaller complet exécuté localement |
| M3 | ✅ | Foster parenting `<table>` (texte, `<b>`, `<div>` déplacés avant la table ; whitespace reste dedans ; `<td>` conteneur normal) + tests dédiés | Pas d'adoption agency ni de tags implicites html/head/body |
| M4 | ✅ | Boucle stdio réelle en subprocess, broken pipe, EOF, `--version`, redaction du token (succès + erreur), UTF-8 forcé : 22 tests, revérifiés par le lead ; revue socratique dans `docs/goal/M4-mcp-production.md` §5 | Client MCP tiers non testé ; POSIX/Ctrl+C non exécutés |
| M5 | ✅ | **153 passed**, ruff 0, mypy 0 sur 10 fichiers ; commit local (pas de push sans approbation) | Rien de poussé |
