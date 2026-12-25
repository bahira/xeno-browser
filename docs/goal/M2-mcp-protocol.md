# M2 — Contrat protocolaire MCP (stdio, JSON-RPC 2.0)

**Date** : 2026-12-25
**Statut** : livrable de référence pour M3 (`mcp_server.py`) et M4 (tests).
**Portée** : serveur MCP minimal en Python stdlib, transport stdio, outils de browser. Pas de HTTP, pas d'OAuth, pas de ressources/prompts.

**Sources vérifiées le jour même** (pages officielles) :
- MCP 2026-07-28 (révision courante) : `basic/index`, `basic/versioning`, `basic/transports/stdio`, `server/tools`, `server/discover`.
- MCP 2025-06-18 : `basic/index`, `basic/lifecycle`, `basic/transports`, `server/tools`, `basic/utilities/ping`, `changelog`.
- JSON-RPC 2.0 : https://www.jsonrpc.org/specification (§4, §5, §5.1, §6).
- Liste des révisions publiées : https://modelcontextprotocol.io/llms.txt.

**Convention** : chaque affirmation est marquée `[V: <version>]` quand elle est vérifiée sur la page officielle de cette version, `[NV]` sinon (voir §7). Les exemples JSON sont indentés pour la lecture ; sur le fil stdio, chaque message tient sur **une seule ligne** (§1).

---

## 0. Profil retenu pour M3 (décision de projet, pas une règle MCP)

| Choix | Décision | Raison |
|---|---|---|
| Ère protocolaire | **legacy** : handshake `initialize` / `notifications/initialized` | C'est ce que demandent 2025-06-18 et 2025-11-25 `[V: 2026-07-28 basic/versioning]`, et ce que fait tout client qui n'est pas modern-only. |
| Ère moderne (2026-07-28) | **non implémentée en M3** (option : `server/discover` seul) | Un client moderne sur stdio sonde d'abord `server/discover` et retombe sur `initialize` si la réponse n'est pas une erreur moderne reconnue `[V: 2026-07-28 basic/transports/stdio §Backward Compatibility]`. Un serveur legacy reste donc utilisable par les clients dual-era. |
| Versions acceptées | `2025-06-18`, `2025-11-25` (écho) ; défaut `2025-11-25` | Règle d'écho de §4.2 `[V: 2025-06-18 basic/lifecycle §Version Negotiation]`. |
| Capacités annoncées | `{"tools": {}}` uniquement | Ne jamais déclarer ce qu'on n'implémente pas `[V: 2025-06-18 basic/lifecycle §Capability Negotiation]`. |
| `listChanged` | omis (jamais de `notifications/tools/list_changed`) | `listChanged` est optionnel `[V: 2025-06-18 server/tools §Capabilities]`. |
| Codes d'erreur MCP modernes (`-32020..-32022`) | jamais émis en M3 | Réservés à l'ère moderne `[V: 2026-07-28 basic/index §Error Codes]`. |

**Risque résiduel** : un client *modern-only* (2026-07-28 strict) échouera contre un serveur legacy ; la matrice de compatibilité le documente explicitement `[V: 2026-07-28 basic/versioning §Compatibility Matrix]`. Ce risque est accepté pour M3.

---

## 1. Framing stdio

Source : `[V: 2025-06-18 basic/transports §stdio]`, `[V: 2026-07-28 basic/transports/stdio]`.

- Le client lance le serveur comme sous-processus.
- Le serveur lit les messages JSON-RPC sur **stdin** et écrit sur **stdout**.
- Encodage **UTF-8** obligatoire `[V: 2025-06-18 basic/transports]`.
- **Un message par ligne**, délimité par un newline. Un message **ne DOIT PAS** contenir de newline embarqué.
- Le serveur **DOIT** n'écrire sur stdout **que** des messages MCP valides. Logs, traces et erreurs vont sur **stderr** (UTF-8, libre).
- Le client ne doit écrire que des messages MCP sur stdin.
- Pas d'en-tête `Content-Length` (contrairement à LSP), pas de trame binaire : juste du JSONL.
- Pas de batching : retiré du protocole en 2025-06-18 `[V: 2025-06-18 changelog §Major changes 1]`. Un tableau JSON reçu en entrée est une requête invalide (§5).

Ce qu'un vrai échange ressemble, octet pour octet (2 lignes, chacune terminée par `\n`) :

```
{"jsonrpc":"2.0","id":1,"method":"ping"}
{"jsonrpc":"2.0","id":1,"result":{}}
```

Côté Python stdlib : `sys.stdin` en UTF-8, une boucle `for line in sys.stdin`, `json.loads(line)`, puis `sys.stdout.write(json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n")` et `flush()` après chaque message. `json.dumps` sans indentation n'émet jamais de newline réel (les `\n` des chaînes sont échappés). Fin de stdin = EOF = arrêt propre du serveur `[V: 2026-07-28 basic/transports/stdio §Shutdown]`.

---

## 2. Règles de base des messages JSON-RPC 2.0

Sources : `[V: 2025-06-18 basic/index §Messages]`, `[V: 2026-07-28 basic/index §Messages]`, JSON-RPC 2.0 §4–5.

**Requête**
```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
```
- `id` : string ou entier. MCP ajoute : **jamais `null`** (contrairement à JSON-RPC de base) `[V: 2025-06-18 basic/index]`.
- `params` : optionnel, **objet par nom** (`{[key: string]: unknown}`) ; MCP n'utilise pas les paramètres positionnels (tableau) `[V: 2025-06-18 basic/index]`.

**Réponse**
```json
{"jsonrpc": "2.0", "id": 1, "result": {}}
```
- Même `id` que la requête.
- Exactement **un** de `result` ou `error` (jamais les deux) `[V: JSON-RPC §5]`.
- `id: null` uniquement quand l'id de la requête n'a pas pu être lu (parse error / invalid request) `[V: JSON-RPC §5]`.

**Notification**
```json
{"jsonrpc": "2.0", "method": "notifications/initialized"}
```
- Pas d'`id`. Le récepteur **ne DOIT PAS** répondre, même en cas d'erreur `[V: 2025-06-18 basic/index §Notifications]`.

**Interdits pratiques pour M3** : répondre à une notification ; envoyer deux réponses pour un même `id` ; réutiliser un `id` déjà utilisé dans la session `[V: 2025-06-18 basic/index]` ; écrire autre chose que du JSON-RPC sur stdout.

---

## 3. Messages du serveur minimal

### 3.1 `initialize` (legacy) et sa réponse

Source : `[V: 2025-06-18 basic/lifecycle §Initialization]`.

**Requête client**
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": "2025-06-18",
    "capabilities": {
      "roots": {"listChanged": true},
      "sampling": {},
      "elicitation": {}
    },
    "clientInfo": {
      "name": "ExampleClient",
      "title": "Example Client Display Name",
      "version": "1.0.0"
    }
  }
}
```
- `protocolVersion`, `capabilities`, `clientInfo` sont obligatoires dans la requête `[V: 2025-06-18 basic/lifecycle]`.
- `clientInfo` est un `Implementation` : `name` et `version` requis, `title` optionnel `[V: 2025-06-18 changelog §Other schema changes 3]`.

**Réponse serveur** (adaptée à M3 : serveur d'outils uniquement)
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "protocolVersion": "2025-06-18",
    "capabilities": {
      "tools": {}
    },
    "serverInfo": {
      "name": "xeno-browser-mcp",
      "title": "XENO Browser MCP",
      "version": "0.1.0"
    },
    "instructions": "Outils pour piloter XENO-Browser : naviguer, précharger, rechercher. Les erreurs d'outil sont renvoyées avec isError=true."
  }
}
```
- `protocolVersion`, `capabilities`, `serverInfo` sont obligatoires ; `instructions` est optionnel `[V: 2025-06-18 basic/lifecycle]`.
- Règles d'ordre : le client **NE DEVRAIT PAS** envoyer d'autre requête que `ping` avant la réponse à `initialize` ; le serveur **NE DEVRAIT PAS** envoyer de requête autre que `ping`/logging avant `notifications/initialized` `[V: 2025-06-18 basic/lifecycle]`.

**Variante d'erreur montrée par la spec** (négociation refusée ; voir §4) `[V: 2025-06-18 basic/lifecycle §Error Handling]` :
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "error": {
    "code": -32602,
    "message": "Unsupported protocol version",
    "data": {"supported": ["2024-11-05"], "requested": "1.0.0"}
  }
}
```

### 3.2 `notifications/initialized`

Source : `[V: 2025-06-18 basic/lifecycle §Initialization]`.

```json
{"jsonrpc": "2.0", "method": "notifications/initialized"}
```
- Envoyée par le client après la réponse à `initialize`.
- **Aucune réponse** du serveur. Le serveur passe en phase « operation ».

### 3.3 `ping`

Source : `[V: 2025-06-18 basic/utilities/ping §Message Format]`.

**Requête** (client ou serveur ; sans paramètres)
```json
{"jsonrpc": "2.0", "id": "123", "method": "ping"}
```

**Réponse** (obligatoire, résultat vide)
```json
{"jsonrpc": "2.0", "id": "123", "result": {}}
```
- Le récepteur **DOIT** répondre promptement avec `result: {}`.
- Optionnel en M3 mais trivial et utile aux clients qui sondent la connexion. En 2026-07-28, `ping` n'apparaît plus dans l'index de la spec `[NV]` (§7).

### 3.4 `tools/list`

Source : `[V: 2025-06-18 server/tools §Listing Tools]`.

**Requête**
```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/list",
  "params": {"cursor": "optional-cursor-value"}
}
```
- `params` et `cursor` sont optionnels (pagination) `[V: 2025-06-18 server/tools]`.

**Réponse**
```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "tools": [
      {
        "name": "xeno_navigate",
        "title": "Navigate",
        "description": "Ouvre une URL dans XENO-Browser et renvoie le titre et l'URL finale.",
        "inputSchema": {
          "type": "object",
          "properties": {
            "url": {"type": "string", "description": "URL absolue http(s)"},
            "wait_ms": {"type": "integer", "minimum": 0, "description": "Attente supplémentaire avant lecture de la page"}
          },
          "required": ["url"],
          "additionalProperties": false
        }
      }
    ],
    "nextCursor": "next-page-cursor"
  }
}
```
- `tools` est obligatoire ; `nextCursor` est optionnel et absent sur la dernière page `[V: 2025-06-18 server/tools]`.
- `inputSchema` : **objet JSON Schema valide** (jamais `null`) ; sans `$schema`, le dialecte par défaut est 2020-12 `[V: 2026-07-28 basic/index §JSON Schema Usage]`. Pour un outil sans paramètre : `{"type": "object", "additionalProperties": false}` `[V: 2026-07-28 server/tools §Tool]`.
- Noms d'outils : 1–128 caractères, `[A-Za-z0-9_.-]`, uniques dans le serveur `[V: 2026-07-28 server/tools §Tool Names]` (`xeno_health`, `xeno_navigate`, `xeno_prefetch`, `xeno_search`, `xeno_xvm_stats`, `xeno_sessions` sont valides).
- Un serveur qui déclare `tools` **DOIT** répondre à `tools/list` `[V: 2026-07-28 server/tools §Capabilities]`.
- En 2026-07-28, le résultat contient en plus `resultType: "complete"` (et éventuellement `ttlMs`/`cacheScope`) `[V: 2026-07-28 server/tools §Listing Tools]`. En legacy, pas de `resultType` `[V: 2025-06-18 server/tools]`.

### 3.5 `tools/call`

Source : `[V: 2025-06-18 server/tools §Calling Tools]`, `[V: 2026-07-28 server/tools §Calling Tools]`.

**Requête**
```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "tools/call",
  "params": {
    "name": "xeno_navigate",
    "arguments": {"url": "https://example.com", "wait_ms": 500}
  }
}
```
- `name` est obligatoire ; `arguments` est un objet optionnel `[V: 2025-06-18 server/tools]`.

**Réponse succès**
```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "result": {
    "content": [
      {"type": "text", "text": "https://example.com/ — Example Domain"}
    ],
    "structuredContent": {"url": "https://example.com/", "title": "Example Domain"},
    "isError": false
  }
}
```
- `content` : liste de blocs de contenu. Types en 2025-06-18 : `text`, `image`, `audio`, `resource_link`, `resource` `[V: 2025-06-18 server/tools §Tool Result]`.
  - Texte : `{"type": "text", "text": "..."}`
  - Image (screenshot) : `{"type": "image", "data": "<base64>", "mimeType": "image/png"}`
- `structuredContent` est optionnel ; si l'outil déclare un `outputSchema`, le résultat structuré **DOIT** y être conforme `[V: 2025-06-18 server/tools §Output Schema]`.
- `isError` : booléen optionnel (défaut `false`).
- En 2026-07-28, le résultat contient `resultType: "complete"` `[V: 2026-07-28 server/tools §Calling Tools]`.

**Réponse erreur d'exécution d'outil** (l'outil existe et a tourné, mais a échoué)
```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "result": {
    "content": [
      {"type": "text", "text": "Échec de navigation : connexion refusée sur http://127.0.0.1:8787"}
    ],
    "isError": true
  }
}
```

**Réponse erreur de protocole** (l'outil n'existe pas)
```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "error": {"code": -32602, "message": "Unknown tool: xeno_nope"}
}
```

### 3.6 `server/discover` (ère moderne 2026-07-28, optionnel en M3)

Source : `[V: 2026-07-28 server/discover]`. Un serveur moderne **DOIT** l'implémenter ; il n'existe pas en legacy.

**Requête**
```json
{
  "jsonrpc": "2.0",
  "id": "discover-1",
  "method": "server/discover",
  "params": {
    "_meta": {
      "io.modelcontextprotocol/protocolVersion": "2026-07-28",
      "io.modelcontextprotocol/clientInfo": {"name": "ExampleClient", "version": "1.0.0"},
      "io.modelcontextprotocol/clientCapabilities": {}
    }
  }
}
```

**Réponse**
```json
{
  "jsonrpc": "2.0",
  "id": "discover-1",
  "result": {
    "resultType": "complete",
    "supportedVersions": ["2026-07-28"],
    "capabilities": {"tools": {}},
    "_meta": {
      "io.modelcontextprotocol/serverInfo": {"name": "xeno-browser-mcp", "version": "0.1.0"}
    },
    "instructions": "Outils pour piloter XENO-Browser.",
    "ttlMs": 3600000,
    "cacheScope": "public"
  }
}
```
Si M3 ne l'implémente pas : répondre `-32601 Method not found` à `server/discover`, ce qui fait retomber un client dual-era sur `initialize` `[V: 2026-07-28 basic/transports/stdio §Backward Compatibility]`.

---

## 4. Versions de protocole et négociation

### 4.1 Révisions valides aujourd'hui

Révisions publiées, toutes présentes sur le site officiel au 2026-12-25 `[V: llms.txt]` :

| Révision | Ère (terminologie 2026-07-28) | Modèle legacy/moderne |
|---|---|---|
| `2026-07-28` | **moderne** (courante) | métadonnées par requête, pas de handshake |
| `2025-11-25` | legacy | handshake `initialize` |
| `2025-06-18` | legacy | handshake `initialize` |
| `2025-03-26` | legacy | handshake `initialize` |
| `2024-11-05` | legacy | handshake `initialize` |

- « Modern » = révision `2026-07-28` et suivantes ; « legacy » = `2025-11-25` et antérieures `[V: 2026-07-28 basic/versioning §Terminology]`.
- La révision `draft` existe sur le site mais n'est pas une version publiée stable : ne pas la cibler.

### 4.2 Règle legacy (M3)

Source : `[V: 2025-06-18 basic/lifecycle §Version Negotiation]`.

1. Le client **DOIT** envoyer une version qu'il supporte, de préférence la plus récente.
2. Si le serveur supporte la version demandée, il **DOIT** répondre **exactement** cette version.
3. Sinon, il **DOIT** répondre avec une autre version qu'il supporte, de préférence la sienne la plus récente.
4. Si le client ne supporte pas la version renvoyée, il **DEVRAIT** se déconnecter.

Conséquence pour M3 : si `protocolVersion` vaut `2025-06-18` ou `2025-11-25`, répondre la même valeur ; sinon répondre `2025-11-25`. Ne jamais répondre `2026-07-28` dans `initialize` si l'on n'implémente pas le modèle moderne.

La spec montre aussi une variante d'erreur `-32602` avec `data.supported` / `data.requested` (§3.1) : c'est un exemple de gestion d'erreur, pas la règle normative de négociation. M3 suit la règle d'écho.

### 4.3 Règle moderne (2026-07-28, hors M3)

Source : `[V: 2026-07-28 basic/versioning §Protocol Version Negotiation]`.

- Plus de handshake : **chaque** requête porte `params._meta["io.modelcontextprotocol/protocolVersion"]` (obligatoire), `io.modelcontextprotocol/clientCapabilities` (obligatoire) et éventuellement `clientInfo`.
- Version inconnue ou non supportée → erreur **`-32022`** (`UnsupportedProtocolVersionError`) :
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "error": {
    "code": -32022,
    "message": "Unsupported protocol version",
    "data": {"supported": ["2026-07-28", "2025-11-25"], "requested": "1900-01-01"}
  }
}
```
- Le client **DEVRAIT** retenter avec une version de `data.supported`, ou remonter l'erreur.
- Un champ `_meta` obligatoire manquant → `-32602` (Invalid params) `[V: 2026-07-28 basic/index §Per-request protocol fields]`.

### 4.4 Règle de détection d'ère (rappel)

Un client dual-era sur stdio envoie `server/discover` d'abord `[V: 2026-07-28 basic/transports/stdio §Backward Compatibility]` :
- `DiscoverResult` → serveur moderne ;
- erreur moderne reconnue (`-32022`) → serveur moderne, retenter avec une version supportée ;
- **toute autre erreur** (dont `-32601`) ou timeout → serveur legacy, basculer sur `initialize`.

C'est cette dernière branche qui rend un serveur legacy-only encore utilisable par les clients récents.

---

## 5. Codes d'erreur et `isError`

### 5.1 Codes JSON-RPC standard

Source : `[V: JSON-RPC 2.0 §5.1]`.

| Code | Nom | Sens | Quand l'utiliser dans M3 |
|---|---|---|---|
| `-32700` | Parse error | JSON invalide reçu | la ligne stdin n'est pas du JSON parsable |
| `-32600` | Invalid Request | JSON valide mais pas un objet Request valide | `jsonrpc` absent/≠"2.0", `method` absent ou non-string, `id` null, tableau JSON (batch interdit) |
| `-32601` | Method not found | Méthode inconnue / indisponible | `resources/list`, `prompts/list`, `server/discover`, `initialize` reçu hors legacy… |
| `-32602` | Invalid params | Paramètres invalides | outil inconnu, `name` manquant, `arguments` non-objet, `_meta` obligatoire manquant (moderne) |
| `-32603` | Internal error | Erreur interne non gérée | exception Python non attrapée dans le dispatch |
| `-32000..-32099` | Server error | Réservé aux erreurs serveur définies par l'implémentation | voir §5.2 |

- Pour `-32700` et `-32600`, la réponse porte `"id": null` `[V: JSON-RPC §5]`.
- Une notification qui échoue ne reçoit **aucune** réponse `[V: JSON-RPC §4.1]`.

### 5.2 Espace `-32000..-32099` côté MCP

Source : `[V: 2026-07-28 basic/index §Error Codes]`.

- `-32000..-32019` : legacy, ne pas émettre de nouveau code ici. Exception connue : `-32002` (resource not found) utilisé par `2025-11-25` et avant, remplacé par `-32602` ; les clients **DEVRAIENT** encore l'accepter des vieux serveurs.
- `-32020..-32099` : réservé à la spec MCP, uniquement les codes définis :
  - `-32020` `HeaderMismatch`
  - `-32021` `MissingRequiredClientCapability`
  - `-32022` `UnsupportedProtocolVersion`
- `-32042` (URL elicitation required) : `2025-11-25` uniquement, ne pas émettre.
- Nouveaux codes applicatifs : hors de `-32768..-32000`.

M3 n'émet que les codes standard (§5.1) ; `-32022` n'est émis que par une implémentation moderne.

### 5.3 `tools/call` : erreur JSON-RPC ou `isError: true` ?

Les deux mécanismes existent et la spec distingue (source `[V: 2025-06-18 server/tools §Error Handling]`, `[V: 2026-07-28 server/tools §Error Handling]`) :

| Situation | Mécanisme | Exemple |
|---|---|---|
| Outil inconnu | **Erreur JSON-RPC** `-32602` | `{"code": -32602, "message": "Unknown tool: xeno_nope"}` |
| Requête malformée (name manquant, arguments non-objet) | **Erreur JSON-RPC** `-32602` | |
| Bug/exception du serveur | **Erreur JSON-RPC** `-32603` | |
| L'outil s'exécute mais échoue (API en panne, HTTP non-2xx, timeout, token absent/invalide, URL invalide au sens métier) | **`isError: true`** dans `result` | `content: [{"type":"text","text":"..."}], isError: true` |
| Validation sémantique des arguments (date passée, valeur hors borne) | **`isError: true`** en 2026-07-28 | corrigeable par le modèle |

- En 2025-06-18, « Invalid arguments » figurait aussi côté erreurs de protocole ; en 2026-07-28, la validation d'entrée est explicitement une erreur d'exécution d'outil `[V: 2026-07-28 server/tools §Error Handling]` (cf. SEP-1303).
- **Décision M3** : réserver les erreurs JSON-RPC à l'enveloppe (outil inconnu, params malformés, bug interne) et renvoyer `isError: true` pour tout échec après acceptation de l'appel (token manquant, API down, échec de navigation). Les clients des deux ères savent lire `isError` ; le modèle peut se corriger.
- `-32601` ne concerne **pas** un outil inconnu (c'est `-32602`) : `-32601` est pour une **méthode RPC** inconnue.

---

## 6. Boucle minimale du serveur (récapitulatif)

| Entrée (une ligne JSON) | Sortie |
|---|---|
| `initialize` | réponse `InitializeResult` (§3.1), écho de version (§4.2) |
| `notifications/initialized` | rien |
| `ping` | `result: {}` |
| `tools/list` | `result.tools[]` (§3.4) |
| `tools/call` outil connu | `result.content[]`, `isError` selon §5.3 |
| `tools/call` outil inconnu | erreur `-32602` |
| méthode inconnue (requête) | erreur `-32601` |
| notification inconnue | rien |
| JSON invalide | erreur `-32700`, `id: null` |
| objet non-Request | erreur `-32600`, `id: null` |
| exception non gérée | erreur `-32603` |
| EOF sur stdin | sortie propre (exit 0) |

Logs et diagnostics : **stderr uniquement**.

---

## 7. Non vérifié

Marqué `[NV]` dans le document :

- **Pages 2025-11-25 non lues ligne à ligne** : les formes legacy de ce document viennent de 2025-06-18. La continuité du handshake en 2025-11-25 est vérifiée indirectement par la terminologie « `initialize` handshake (`2025-11-25` and earlier) » de la page versioning 2026-07-28, mais pas par la page lifecycle 2025-11-25 elle-même (extensions éventuelles, tasks, etc. non examinées).
- **2025-03-26 et 2024-11-05** : listées comme révisions publiées, contenu non examiné. Leurs détails de handshake peuvent différer (ex. batching présent avant 2025-06-18 `[V: 2025-06-18 changelog]`).
- **`ping` en 2026-07-28** : absent de l'index de la spec moderne consulté. Je n'ai pas vérifié s'il a été supprimé, déprécié ou déplacé ; en legacy il est pleinement spécifié.
- **Batching en 2026-07-28** : la page stdio parle de « each message is a single JSON-RPC request, notification, or response » et 2025-06-18 a retiré le batching, mais je n'ai pas lu de page 2026-07-28 qui l'interdise explicitement.
- **Comportement des clients réels** (Inspector, Claude Desktop, clients d'agents) contre un serveur legacy-only : non testé ici ; seule la matrice de compatibilité théorique de la spec est citée.
- **Détails du schéma TypeScript/JSON 2026-07-28** (`resultType`, `ttlMs`, `cacheScope`, champs `_meta` par requête) : cités depuis les pages de prose, pas depuis `schema.ts`.
- **La révision `draft`** : non examinée.

---

## 8. Sources

| Sujet | URL |
|---|---|
| Base JSON-RPC/MCP 2026-07-28 | https://modelcontextprotocol.io/specification/2026-07-28/basic/index |
| Versioning 2026-07-28 | https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning |
| stdio 2026-07-28 | https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio |
| Tools 2026-07-28 | https://modelcontextprotocol.io/specification/2026-07-28/server/tools |
| Discovery 2026-07-28 | https://modelcontextprotocol.io/specification/2026-07-28/server/discover |
| Base JSON-RPC/MCP 2025-06-18 | https://modelcontextprotocol.io/specification/2025-06-18/basic/index |
| Lifecycle 2025-06-18 | https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle |
| Transports 2025-06-18 | https://modelcontextprotocol.io/specification/2025-06-18/basic/transports |
| Tools 2025-06-18 | https://modelcontextprotocol.io/specification/2025-06-18/server/tools |
| Ping 2025-06-18 | https://modelcontextprotocol.io/specification/2025-06-18/basic/utilities/ping |
| Changelog 2025-06-18 | https://modelcontextprotocol.io/specification/2025-06-18/changelog |
| JSON-RPC 2.0 | https://www.jsonrpc.org/specification |
| Index des docs MCP | https://modelcontextprotocol.io/llms.txt |

---

## 9. Revue socratique (orchestrateur, 2026-12-25)

**Q : Qu'as-tu vérifié exactement ?**
R : Les pages officielles citées, avec marqueur `[V]` par affirmation, plus JSON-RPC 2.0 ; le reste est marqué `[NV]`.

**Q : Quelle affirmation ne vient pas d'une lecture directe ?**
R : Les formes legacy de `2025-11-25` (déduites de `2025-06-18`), `ping` en 2026-07-28, le batching en 2026-07-28, et le comportement des clients réels (§7).

**Q : Qu'est-ce qui falsifierait la règle de négociation retenue ?**
R : La lecture de `2025-06-18 basic/lifecycle §Version Negotiation` (déjà citée) ou un client réel qui se déconnecte après un écho de version. Non testé ici.

**Q : Pourquoi ne pas cibler directement `2026-07-28` ?**
R : L'ère moderne supprime le handshake au profit de `_meta` obligatoire par requête ; un client moderne sur stdio retombe sur `initialize` quand `server/discover` renvoie `-32601`, donc le profil legacy reste utilisable avec moins de surface.

**Résolution : ACCEPTÉ.** `mcp_server.py` a été réconcilié avec le profil §0 : versions acceptées `2025-11-25` / `2025-06-18` (défaut `2025-11-25`), `capabilities: {"tools": {}}` sans `listChanged`, `serverInfo.title`, `instructions`, et `-32603` sur exception non gérée du dispatch. Risque résiduel : un client *modern-only* strict échouera (documenté §0).

