# M4 — MCP production-ready au niveau transport

**Date** : 2026-12-25
**Statut** : livré, vérifié par exécution (revue du lead intégrée : encodage UTF-8 forcé, redaction sur le chemin nominal).
**Portée** : `mcp_server.py` et `tests/test_mcp_server.py` uniquement. Aucun autre fichier touché.

---

## 1. Ce qui a changé

### `mcp_server.py`

| Zone | Changement |
|---|---|
| Boucle stdio | La boucle `for line in sys.stdin` de `main()` est extraite dans `_serve_stdio(srv) -> int`. Lecture par `sys.stdin.readline()` (pas de read-ahead de buffer), réponse écrite puis flushée après chaque message. |
| EOF stdin | `readline()` renvoie `""` → `return 0` (exit 0 propre). Déjà le comportement de fait, maintenant explicite et testé. |
| Broken pipe | L'écriture/flush est enveloppée dans `try/except (BrokenPipeError, OSError)` → `_silence_stdout()` puis `return 0`, sans traceback. `_silence_stdout()` fait `dup2` de devnull sur le fd 1 pour que le flush de fin d'interpréteur ne re-lève pas l'erreur (sinon exit code 120). |
| Encodage transport | `_force_utf8_stdio()` appelé en première ligne de `main()` : `reconfigure(encoding="utf-8", errors="replace")` sur stdin et stdout, avec garde `getattr(..., "reconfigure", None)` + `try/except (OSError, ValueError)` pour les flux remplacés (capture pytest, StringIO). MCP/stdio exige UTF-8 ; la console Windows par défaut ne l'est pas. |
| `--version` | `ap.add_argument("--version", action="version", version=f"{SERVER_NAME} {SERVER_VERSION}")` → imprime `xeno-browser-mcp 0.1.0` sur stdout et sort 0, sans token ni réseau. |
| Fuite de token | `XenoApi.redact(text)` remplace le token par `***`. Appliqué à **tout** texte de résultat d'outil au point de passage unique dans `McpServer.handle` (`tools/call`, succès comme erreur, y compris le texte nominal renvoyé par l'API), et aux messages `HTTPError`/`URLError`. Un corps de réponse 200 qui recopie le token est donc masqué avant stdout. |
| Docstring | Usage complété avec `--version`. |

Aucun changement aux schémas d'outils ni au contrat protocolaire de M2.

### `tests/test_mcp_server.py` (14 → 22 cas avec la paramétrisation)

- `test_stdio_subprocess_serves_real_jsonrpc_loop` : lance le **vrai** process
  `[sys.executable, "mcp_server.py", "--token", "test-token", "--base-url", <fausse API>]`,
  cwd = racine du repo, et joue sur stdin/stdout réels : `initialize` (id 1), `notifications/initialized`
  (doit ne rien produire), `tools/list` (id 2), `tools/call xeno_health` (id 3). Lecture non bloquante
  via un thread + `queue.Queue` avec timeout 30 s ; vérifie les `id`, la version négociée, `serverInfo.name`,
  `isError=false`, `"status": "ok"`, et que le token n'apparaît pas sur stdout. Ferme stdin et exige exit 0.
- `test_stdio_eof_on_stdin_exits_zero` : stdin fermé immédiatement → exit 0.
- `test_stdio_closed_stdout_exits_cleanly` : stdout du client fermé avant toute requête (donc aucune
  course possible : le serveur ne peut écrire qu'après), une requête est envoyée, le serveur doit
  mourir proprement : exit 0, pas de `Traceback` sur stderr, pas de token sur stderr.
- `test_version_flag_prints_name_and_version` : `--version` → exit 0, stdout == `xeno-browser-mcp 0.1.0`.
- `test_stdio_roundtrips_non_ascii` (paramétré `no-env` / `legacy-cp1252-console`) : `tools/call xeno_search`
  avec `query = "café 日本語"`, envoyé en UTF-8 brut (pas d'échappement `\u`) et attendu intact dans la
  réponse. Le cas `no-env` tourne sans `PYTHONIOENCODING` ; le cas `cp1252` simule une console Windows
  legacy pour prouver que `_force_utf8_stdio()` gagne.
- `test_token_never_leaks_in_api_error` : la fausse API répond 500 en recopiant le header
  `X-Xeno-Token` reçu ; `ApiError` doit contenir `***` et pas le token.
- `test_token_never_leaks_in_successful_tool_result` : la fausse API répond **200** avec le token reçu
  dans le corps (route `/api/health`) ; le texte MCP final contient `***` et jamais le token.
- La fausse API gagne une route `/api/echo-token` (500 avec le token reçu), écho du token dans `/api/health` (200)
  et écho de la query dans `/api/search` (pour l'aller-retour non-ASCII).

---

## 2. Vérifié par un run (sorties réelles, machine locale, Python 3.10.4)

```
$ python -m pytest tests/test_mcp_server.py -q
......................                                                   [100%]
22 passed in 14.51s

$ python -m ruff check mcp_server.py tests/test_mcp_server.py
All checks passed!

$ python -m mypy mcp_server.py tests/test_mcp_server.py
Success: no issues found in 2 source files
```

Vérifications manuelles complémentaires :

```
$ python mcp_server.py --version
xeno-browser-mcp 0.1.0        (exit 0)

$ (stdin fermé) python mcp_server.py --token t
exit=0   stderr: "xeno-browser-mcp 0.1.0 ready on stdio -> http://127.0.0.1:8780"

$ PYTHONIOENCODING=cp1252 python -c "import sys; sys.stdout.write('日本語')"
UnicodeEncodeError: 'charmap' codec can't encode ...
```

La dernière commande confirme que, sans le correctif, le cas `legacy-cp1252-console` échouerait
réellement (et non par chance) : l'écriture non-ASCII sur un stdout cp1252 lève. Sur cette machine
les pipes sont déjà en UTF-8 par défaut, donc seul le cas cp1252 prouve le correctif.

Circuit stdio complet, broken pipe, EOF, `--version`, encodage UTF-8 et redaction (erreur + succès)
sont couverts par des runs, pas seulement par lecture de code.

---

## 3. Non vérifié

- Pas de run contre un vrai client MCP (Claude Desktop, OpenCode ou autre) : le test subprocess joue
  le rôle du client avec le protocole réel, mais pas un client tiers.
- Pas de run contre le vrai `xeno_browser.py` : la fausse API HTTP couvre les routes utilisées.
- Broken pipe testé sur Windows seulement (localhost). Sur POSIX le mécanisme (SIGPIPE ignoré →
  BrokenPipeError) est le même que celui du try/except, mais pas exécuté ici.
- Pas de test du signal Ctrl+C (KeyboardInterrupt) pendant `readline()`.
- `errors="replace"` sur stdin : un flux d'entrée non-UTF-8 est remplacé silencieusement (U+FFFD)
  plutôt que rejeté ; c'est le compromis demandé (ne jamais planter sur une ligne mal encodée).

---

## 4. Risques

1. **Redaction par remplacement de chaîne** : elle couvre tout le texte des résultats d'outils et les
   erreurs du client HTTP, mais pas les champs structurés hors de ce texte (ex. `error.message` d'une
   erreur interne qui aurait le token dans son type). En pratique le token n'est détenu que par
   `XenoApi`, dont les messages passent tous par `redact()`.
2. **Sortie silencieuse sur broken pipe** : exit 0 sans message ; c'est voulu (le client est parti),
   mais un superviseur ne distinguera pas ce cas d'une fin normale via le code de sortie.
3. `_silence_stdout()` suppose que `sys.stdout` a un fd réel ; sur un stdout remplacé (ex. `StringIO`)
   `fileno()` lève `ValueError`, attrapé → au pire le comportement d'avant.
4. La redaction modifie le contenu en cas de collision : si une page visitée contient littéralement la
   chaîne du token, elle sera affichée `***` (comportement voulu pour un secret).

---

## 5. Revue socratique du lead (2026-12-25)

**Q : Qu'as-tu vérifié exactement ?**
R : Des runs réels (pytest/ruff/mypy) et le vrai process stdio en subprocess, pas seulement de la lecture de code.

**Q : Quel chiffre vient d'un run et lequel vient du texte ?**
R : `22 passed`, ruff et mypy viennent de runs, revérifiés indépendamment par le lead (mêmes résultats).

**Q : Qu'est-ce qui falsifierait ce livrable ?**
R : Un vrai client MCP tiers qui se plaindrait du transport, ou un run POSIX (SIGPIPE) différent de Windows.

**Q : Qu'est-ce que tu n'as pas vérifié ?**
R : Client MCP tiers, vrai `xeno_browser.py`, POSIX, Ctrl+C (§3).

**Résolution : ACCEPTÉ après follow-up.** Les deux risques faibles de la première version (encodage
stdout non forcé, redaction limitée aux erreurs HTTP) ont été corrigés et testés à la demande du lead
(UTF-8 forcé au démarrage, redaction au point unique de `handle()`), puis revérifiés.
