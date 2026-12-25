# GOAL 2026-12-25 — Rendre XENO-Browser utilisable par des agents (MCP)

**Objectif** : exposer XENO-Browser aux agents LLM via un serveur MCP minimal (stdio JSON-RPC 2.0, stdlib uniquement) qui enveloppe l'API HTTP locale token-authentifiée existante (`X-Xeno-Token`, SSRF IP pinning), avec tests, doc de lancement headless, et QA verte. Pas de push sans approbation.

## Milestones

| # | Milestone | Quick win | Done criterion |
|---|---|---|---|
| M1 | Inventaire vérifié de l'API HTTP locale | ✅ | `docs/goal/M1-api-surface.md` : chaque route `/api/` de `xeno_browser.py` avec méthode, auth token oui/non, body max, forme de la réponse, `fichier:ligne` à l'appui |
| M2 | Contrat du protocole MCP (stdio) | ✅ | `docs/goal/M2-mcp-protocol.md` : messages JSON-RPC exacts `initialize` / `tools/list` / `tools/call`, négociation de version, codes d'erreur, forme des résultats |
| M3 | `mcp_server.py` (stdlib, aucune dépendance) | | `python mcp_server.py --self-check` passe ; outils `xeno_health`, `xeno_navigate`, `xeno_prefetch`, `xeno_search`, `xeno_xvm_stats`, `xeno_sessions` ; token via `XENO_API_TOKEN` ou `--token` |
| M4 | Tests `tests/test_mcp_server.py` | | Handshake, `tools/list`, `tools/call` OK contre une fausse API locale, token manquant → erreur MCP propre, outil inconnu → erreur, API down → erreur sans crash ; `pytest tests/test_mcp_server.py` vert |
| M5 | Doc d'usage agent + headless | | `README.md` : section « Agent / MCP » avec lancement serveur headless (`--port`) + config du serveur MCP |
| M6 | QA complète + commit local | | `pytest` complet vert, `ruff` 0, `mypy` 0 sur les fichiers touchés, commit local (pas de push) |

## Séquencement
M1 ∥ M2 (subagents en parallèle) → M3 → M4 → M5 → M6.

## Règles
- Faits vérifiés seulement ; chaque chiffre vient d'un run, jamais du texte.
- Subagents : périmètres non chevauchants, findings écrits dans `docs/goal/M*.md`.
- Revue socratique de chaque livrable avant acceptation (Q/A/résolution consignés dans le fichier du milestone).
- Pas de push, pas de PR sans approbation explicite.

## Ledger

| # | Statut | Vérifié | Risque résiduel |
|---|---|---|---|
| M1 | ✅ | `docs/goal/M1-api-surface.md` : toutes les routes GET/POST avec token, caps, formes, `fichier:ligne` ; revue socratique §4, spot-checks orchestrateur OK | Formes de réponses lues dans le code, pas exécutées |
| M2 | ✅ | `docs/goal/M2-mcp-protocol.md` : framing, messages, versions, erreurs, citations `[V]`/`[NV]` ; revue socratique §9 | Client modern-only strict incompatible (accepté) |
| M3 | ✅ | `mcp_server.py` (stdlib, 6 outils) ; `--self-check` OK ; réconcilié avec le profil M2 | Outils non testés contre le vrai browser (seulement une fausse API) |
| M4 | ✅ | `tests/test_mcp_server.py` : 10 tests (handshake, versions, outils, token invalide, API down, erreurs JSON-RPC, troncature) | Pas de test end-to-end avec le process browser réel |
| M5 | ✅ | `README.md` section « Agent Usage (MCP) » : lancement headless, config client, liste d'outils, note sécurité | Exemples non exécutés dans un vrai client MCP |
| M6 | ✅ | `116 passed`, `ruff` 0, `mypy` 0 sur les 5 fichiers touchés ; commit local (pas de push) | Aucun push sans approbation |

## Bilan final

| Milestone | Statut | Ce qui a été vérifié | Risque résiduel |
|---|---|---|---|
| M1 inventaire API | ✅ | Lecture du code + tests, citations fichier:ligne | Pas de run HTTP |
| M2 contrat MCP | ✅ | Pages officielles citées, JSON-RPC 2.0 | Versions legacy anciennes non relues |
| M3 serveur MCP | ✅ | Self-check local + tests unitaires | Pas de test avec le browser réel |
| M4 tests | ✅ | 10 tests verts contre une fausse API locale | Token réel non exercé |
| M5 doc | ✅ | README mis à jour | Config MCP non testée dans un client réel |
| M6 QA + commit | ✅ | Suite complète + linters | Non poussé (attente approbation) |

