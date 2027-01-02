# Security Policy

## Supported Versions

Fixes land on the `main` branch only.

| Version | Supported |
|---|---|
| `main` (`9.0.0`) | Yes |
| Older releases / commits | No |

## Reporting a Vulnerability

Report security vulnerabilities privately via GitHub Security Advisories:
<https://github.com/bahira/xeno-browser/security/advisories/new>

Please do **not** open a public issue or publish a working exploit before a fix is released. Include the version/commit SHA, OS/architecture, affected component, a minimal reproduction, and observed impact.

## Scope

In scope:

- Python desktop/media browser, MCP server, and storage/sync components (`xeno_browser.py`, `mcp_server.py`, `modules/`, `prefs_store.py`, `xeno_adblock.py`, `xeno_media.py`): sandbox/isolation bypasses, SQLite/delta/vault parsing bugs, command injection, or crashes on hostile input.
- Native C99 runtimes (`kernels/`) and native shells/hosts (`native_host/`, `native_host_rs/`): memory-safety issues, integer overflows, out-of-bounds access, or unsafe IPC.
- Release packaging and manifests.

Out of scope:

- Performance differences across machines or explicitly backlogged items documented in `README.md` (e.g., Authenticode signing, Tor Expert Bundle).

## Clean-Room & Secrets Invariants

- Clean-room MIT codebase (`LICENSE`).
- No secrets (tokens, API keys, credentials, private signing keys) may be committed to this repository or bundled in release artifacts. If you discover an exposed secret, report it privately via the advisory link above without quoting its value in a public issue.
