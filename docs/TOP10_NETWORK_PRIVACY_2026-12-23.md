# XENO-Browser — Couche réseau privée : analyse & Top 10 technique (2026-12-23)

> Question : « VPN intégré via cloudflared, onion et autres magies noires ? »
> Verdict court : **oui pour un proxy/Tor par workspace**, **non pour un vrai VPN L3 embarqué** sans driver noyau/admin.
> **Statut au 2026-12-23 (après Round 1 & 2)** : la fondation pure-Python et l'intégration UI/WebView2 sont **implémentées** dans [`xeno_network_profile.py`](../xeno_network_profile.py) et [`xeno_native_host.py`](../xeno_native_host.py) (voir §0 ci-dessous). Les binaires/cycles de vie Tor externes restent à livrer.

## 0. État d'implémentation vérifié (Round 1 & 2, 2026-12-23)

| Brique | Statut | Détail vérifié dans le dépôt |
|---|---|---|
| **N1 core (`NetworkProfile`)** | ✅ Implémenté | `xeno_network_profile.py` : dataclass + validation stricte + persistance `DailyDriverStore`, constructeur d'arguments Chromium/WebView2 sûr, `--host-resolver-rules="..."` quoté (`xeno_network_profile.py:248`). |
| **N2 / N5 helpers pure-Python** | ✅ Implémenté | Générateur `torrc`, formatage cookie auth, parseurs bootstrap/circuits, détecteur proxy local Cloudflare WARP, helpers `.onion` / `Onion-Location`, `Referer` trim. |
| **Intégration WebView2 par workspace** | ✅ Implémenté | `CoreWebView2EnvironmentOptions` appliqué par workspace (`xeno_native_host.py:2322-2324`), filtrage `.onion` sur **onglet principal, Split-View et PiP**, kill-switch fail-closed + erreurs proxifiées. |
| **UI Paramètres Network Privacy** | ✅ Implémenté | Boutons **`Test Proxy`**, **`Detect WARP`**, et avertissement honnête `HONEST_TOR_WARNING` verbatim (`xeno_native_host.py:4132-4171`). |
| **Hygiène `FaviconStore`** | ✅ Implémenté | Gardes S2/disque/SSRF, skipping `.onion` et onglets privés/non-persistants (`xeno_native_host.py:1992-2018`). |
| **Cycle de vie `tor.exe`** | ☐ Non implémenté | Aucun binaire `tor.exe` embarqué, ni démarrage/arrêt géré. |
| **`ControlPort` live (`NEWNYM`)** | ☐ Non implémenté | Pas encore de client socket actif vers `ControlPort` 9051. |
| **Listener réponse `Onion-Location`** | ☐ Non implémenté | Parseur présent, mais pas de bandeau live branché sur `WebResourceResponseReceived`. |
| **Binaires bridges `obfs4` / `Snowflake`** | ☐ Non implémenté | Aucun transport enfichable (`lyrebird` / `snowflake-client`) embarqué. |

## 1. Démystification : qui fait quoi

| Brique | Ce que c'est vraiment | VPN ? | Utilisable dans XENO ? |
|---|---|---|---|
| `cloudflared` | Client **Cloudflare Tunnel** : expose un service local, ou `cloudflared access` pour rejoindre une app derrière Cloudflare Access. Aucune anonymisation de la sortie. | ❌ Non | Oui mais sans intérêt pour « cacher » la navigation |
| **Cloudflare WARP** | Client VPN/Zero Trust (WireGuard ou MASQUE) avec un proxy local. C'est le « VPN Cloudflare », pas `cloudflared`. | ✅ Oui (L3) | Détection/proxy local oui ; embarquement = ToS/licence à vérifier |
| **Tor** | Routage en oignon, 3 sauts, TCP uniquement, SOCKS5 local (9050) + contrôle (9051). Résout `.onion`. | ❌ Non (pas un VPN, pas d'IP de sortie unique) | ✅ Oui, le vrai levier « onion » |
| **DoH / DoT** | DNS chiffré (Cloudflare, Quad9…). Cache juste les requêtes DNS. | ❌ Non | ✅ Oui via arguments Chromium |
| **SOCKS5 / HTTP proxy** | Proxy applicatif. DNS distant possible (`socks5h`). | ❌ Non | ✅ Oui, générique |
| **WireGuard / OpenVPN** | VPN L3, nécessite TUN/TAP + droits admin (ou service système). | ✅ Oui | Seulement via tunnel système existant, pas embarqué per-user |

Conclusion : la « magie noire » réaliste = **réseau Tor/proxy par workspace**, pas un VPN. Un vrai VPN embarqué demanderait un driver TUN et des droits administrateur, contraire au modèle per-user actuel.

## 2. Top 10 MUST HAVE techniques

| # | Capacité | Implémentation technique | Acceptance |
|---|---|---|---|
| 1 | **Abstraction `NetworkProfile` par workspace** | `{id, kind: direct\|socks5\|http\|tor\|warp\|system, proxy_url, bypass_list, dns_mode, webrtc_policy, kill_switch}` persistée dans `DailyDriverStore` ; appliquée dans `_get_or_create_env` en complétant `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` **avant** `CreateAsync`. L'env est déjà créé par workspace : isolation naturelle. | Deux workspaces simultanés : l'un direct, l'autre Tor, vérifiés par `check.torproject.org/api/ip`. |
| 2 | **Runtime Tor embarqué géré** | `tor.exe` (Tor Expert Bundle) + `torrc` générés sous `<profile>/tor/`, port SOCKS auto, `ControlPort` avec `CookieAuthentication 1`, démarrage/arrêt à la demande, attente `GETINFO status/bootstrap-phase` = 100 %. | Démarrage < 20 s, arrêt propre, pas de processus orphelin. |
| 3 | **DNS distant + anti-fuite** | En mode proxy : `--proxy-server=socks5://127.0.0.1:<port>`, `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`, désactivation QUIC/UDP, pas de fallback direct. | `webrtc leak test` ne montre jamais l'IP réelle ; résolution `.onion` OK. |
| 4 | **Kill switch fail-closed** | Santé du proxy vérifiée avant création de l'env ; en cas d'échec, page d'erreur XENO et aucune navigation directe. Chromium échoue déjà en `ERR_PROXY_CONNECTION_FAILED` sur SOCKS mort : ajouter un test explicite. | Tuer Tor → aucune requête directe, message clair. |
| 5 | **Isolation de flux par workspace** | Tor `IsolateSOCKSAuth 1` + credentials SOCKS éphémères différents par workspace (`socks5://xeno_<ws>:<token>@127.0.0.1:9050`). Circuits séparés sans multiplier les instances Tor. | Deux workspaces Tor → circuits différents (`GETINFO circuit-status`). |
| 6 | **Support `.onion` + Onion-Location** | Navigation `.onion` autorisée seulement en mode Tor ; lecture de l'en-tête `Onion-Location` via `WebResourceResponseReceived` et bouton « Ouvrir la version onion ». | `http://<addr>.onion` charge ; bandeau Onion-Location sur un site compatible. |
| 7 | **New Identity / contrôle des circuits** | Auth cookie sur le port de contrôle, `SIGNAL NEWNYM`, purge cookies/cache du workspace, `GETINFO circuit-status` pour affichage pédagogique. | Changement d'identité effectif (IP de sortie différente), état visible dans l'UI. |
| 8 | **Bridges / transports enfichables** | `lyrebird` (obfs4) et `snowflake-client` optionnels, `Bridge` + `ClientTransportPlugin` dans `torrc`, presets Obfs4/Snowflake/meek. | Démarrage Tor derrière un réseau qui bloque Tor direct. |
| 9 | **Cloudflare WARP / DoH / ECH en option** | Détection de WARP installé (service/proxy local) et proposition de l'utiliser comme `NetworkProfile` ; DoH (`--dns-over-https-templates`) et ECH via DoH Cloudflare en mode direct. **Ne pas vendre cela comme de l'anonymat.** | WARP détecté/utilisable ; DoH actif et vérifié. |
| 10 | **Hygiène de données & empreinte** | Tor/privé : pas d'historique, pas d'autosave mots de passe, cookies de session, blocage tiers, Referer trim, `ClearBrowsingDataAsync` à la sortie ; avertissement clair : WebView2/Edge n'est **pas** Tor Browser (empreinte JS/HTTP différente). | Sortie de session Tor → aucun cookie/historique persistant ; page d'avertissement au premier lancement. |

## 3. Architecture proposée

```
NetworkProfileStore (DailyDriverStore)
        │
        ├── TorManager: tor.exe + torrc + ControlPort cookie
        ├── WarpDetector: service/proxy local WARP
        └── Direct / Custom SOCKS5 / HTTP

workspace -> NetworkProfile -> browser args -> CoreWebView2Environment (déjà par workspace)
                                  │
                                  ├── --proxy-server=...
                                  ├── --proxy-bypass-list=...
                                  ├── --force-webrtc-ip-handling-policy=disable_non_proxied_udp
                                  └── --dns-over-https-templates=... (mode direct DoH seulement)
```

## 4. Plan par phases

| Phase | Contenu | Effort |
|---|---|---|
| **N0** | Threat model, mentions légales, choix ToS Tor/WARP, doc | 0,5 j |
| **N1** | `NetworkProfile` + proxy custom SOCKS5/HTTP + kill switch + tests unitaires | 2–3 j |
| **N2** | TorManager (tor.exe, torrc, cookie auth), `.onion`, New Identity | 3–4 j |
| **N3** | UI Paramètres (profils par workspace, statut, test, avertissements) + anti-fuite | 2–3 j |
| **N4** | Bridges obfs4/Snowflake, Onion-Location, affichage circuits | 2–3 j |
| **N5** | Détection WARP, DoH/ECH, notices de licence, tests d'intégration | 1–2 j |

Total : **10–15 j** solo. Dépendance externe : binaires Tor Expert Bundle + transports (licences BSD à recopier dans `assets/` ou `tools/tor/`).

## 5. Tests & invariants

- **Unitaires** : construction des arguments proxy (jamais de proxy vide en mode Tor), classification `.onion`, génération `torrc`, auth cookie, fusion des profils, absence de fallback direct.
- **Invariants de sécurité** : `proxy_mode != direct` ⇒ `webrtc_policy == disable_non_proxied_udp` ; `tor_mode` ⇒ `kill_switch` ; `.onion` hors Tor ⇒ refus explicite.
- **Intégration** : `curl --socks5-hostname` pour valider Tor avant de lancer WebView2 ; smoke WebView2 avec proxy et lecture du DOM `check.torproject.org/api/ip` via `ExecuteScriptAsync`.
- **Non testable automatiquement** : fuites réelles de fingerprint, comportement des captchas et des sites bloquant Tor.

## 6. Limites honnêtes

- **Tor ≠ anonymat complet** : WebView2 est Edge/Chromium avec une empreinte propre ; les logins, extensions de police, taille de fenêtre et JavaScript peuvent désanonymiser. Ne pas promettre plus que « routage en oignon + anti-fuite ».
- **UDP/QUIC/WebRTC** ne passent pas par Tor : à désactiver en mode Tor (visio cassée, c'est attendu).
- **Cloudflared n'est pas un VPN** ; WARP est le bon produit Cloudflare mais son embarquement dépend de ses conditions d'utilisation.
- **Pas de VPN L3 embarqué** sans driver TUN/admin ; support du tunnel système existant seulement.
- Le proxy est configuré par variable d'environnement/argument de process : un processus local avec les mêmes droits peut lire les arguments. Pas de secret fort ici.
