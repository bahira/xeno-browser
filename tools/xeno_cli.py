#!/usr/bin/env python3
"""XENO-Browser v11.0.0 Remote & Offline CLI (pure stdlib).

Subcommands:
  health          Query local XENO-Browser API health
  navigate        Navigate the local browser to an http(s) URL
  tabs            List open browser tabs
  search          Run semantic search over visited pages
  export-docs     Export Markdown files or JSON page specs via Zensical/MkDocs
  offline-render  Render Gemtext, Gophermap, or ActivityPub JSON to strict-CSP HTML
  doctor          Run offline environment, module, and memory-hardening diagnostics

Global options (--json, --port, --token) may appear before or after the subcommand.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


class CliError(RuntimeError):
    """Structured CLI error surfaced cleanly in text or JSON mode."""


def _redact(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


def _validate_port(port: int) -> int:
    if isinstance(port, bool) or not (1 <= int(port) <= 65535):
        raise CliError(f"Invalid port: {port!r} (expected 1..65535)")
    return int(port)


def _api_request(
    port: int,
    token: str,
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 15.0,
) -> Any:
    if not token:
        raise CliError("API token required: pass --token or set XENO_API_TOKEN")
    url = f"http://127.0.0.1:{_validate_port(port)}{path}"
    data = None
    headers = {"X-Xeno-Token": token, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        raise CliError(_redact(f"HTTP {exc.code} on {path}: {body or exc.reason}", token)) from exc
    except urllib.error.URLError as exc:
        raise CliError(_redact(f"Cannot reach 127.0.0.1:{port}: {exc.reason}", token)) from exc
    except json.JSONDecodeError as exc:
        raise CliError(f"Invalid JSON response from API: {exc}") from exc


def _load_doc_pages(source: Path) -> List[Dict[str, Any]]:
    if source.is_file():
        if source.suffix.lower() == ".json":
            raw = json.loads(source.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [dict(item) for item in raw if isinstance(item, dict)]
            raise CliError("JSON docs input must be a list of page objects")
        return [{"path": source.name, "title": source.stem, "content": source.read_text(encoding="utf-8")}]
    if source.is_dir():
        pages: List[Dict[str, Any]] = []
        for md_file in sorted(source.rglob("*.md")):
            rel = md_file.relative_to(source).as_posix()
            pages.append(
                {
                    "path": rel,
                    "title": md_file.stem.replace("-", " ").replace("_", " ").title(),
                    "content": md_file.read_text(encoding="utf-8"),
                }
            )
        if not pages:
            raise CliError(f"No Markdown files found in {source}")
        return pages
    raise CliError(f"Input path does not exist: {source}")


def _detect_offline_format(path: Path, raw_text: str, explicit_fmt: str) -> str:
    fmt = explicit_fmt.strip().lower()
    if fmt != "auto":
        return fmt
    ext = path.suffix.lower()
    if ext in (".gmi", ".gemini"):
        return "gemtext"
    if ext in (".gopher", ".gophermap"):
        return "gopher"
    if ext == ".json" or raw_text.lstrip().startswith("{"):
        return "activitypub"
    if "\t" in raw_text and any(line.startswith(("i", "0", "1", "3", "h")) for line in raw_text.splitlines()):
        return "gopher"
    return "gemtext"


def _run_doctor(port: int, token: str) -> Dict[str, Any]:
    import xeno_crypto_v11

    modules_status: Dict[str, bool] = {}
    for mod_name in ("xeno_protocols_v11", "xeno_crypto_v11", "mcp_server"):
        try:
            importlib.import_module(mod_name)
            modules_status[mod_name] = True
        except Exception:
            modules_status[mod_name] = False

    api_reachable: Optional[bool] = None
    if token:
        try:
            _api_request(port, token, "GET", "/api/health", timeout=2.0)
            api_reachable = True
        except CliError:
            api_reachable = False

    return {
        "status": "ok" if all(modules_status.values()) else "degraded",
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "modules": modules_status,
        "memory_hardening": xeno_crypto_v11.check_memory_hardening(),
        "port": port,
        "api_reachable": api_reachable,
    }


def _emit(data: Any, *, as_json: bool, token: str) -> None:
    if as_json:
        out = json.dumps(data, ensure_ascii=False, indent=2)
    elif isinstance(data, str):
        out = data
    else:
        out = json.dumps(data, ensure_ascii=False, indent=2)
    sys.stdout.write(_redact(out, token) + "\n")


def _build_parser() -> argparse.ArgumentParser:
    # SUPPRESS defaults on subparsers so flags given before OR after subcommands never clobber each other.
    common_sub = argparse.ArgumentParser(add_help=False)
    common_sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Emit machine-readable JSON on stdout")
    common_sub.add_argument("--port", type=int, default=argparse.SUPPRESS, help="Local XENO API port (default: 8780)")
    common_sub.add_argument("--token", default=argparse.SUPPRESS, help="X-Xeno-Token (or XENO_API_TOKEN env var)")

    parser = argparse.ArgumentParser(prog="xeno-cli", description="XENO-Browser v11 remote & offline CLI")
    parser.add_argument("--json", action="store_true", default=False, help="Emit machine-readable JSON on stdout")
    parser.add_argument("--port", type=int, default=8780, help="Local XENO API port (default: 8780)")
    parser.add_argument(
        "--token",
        default=os.environ.get("XENO_API_TOKEN", ""),
        help="X-Xeno-Token (or XENO_API_TOKEN env var)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("health", parents=[common_sub], help="Check local browser API health")

    p_nav = sub.add_parser("navigate", parents=[common_sub], help="Navigate to a URL")
    p_nav.add_argument("url", help="Target http(s) URL")
    p_nav.add_argument("--bypass-cache", action="store_true", help="Skip XVM warm cache")

    sub.add_parser("tabs", parents=[common_sub], help="List open tabs")

    p_search = sub.add_parser("search", parents=[common_sub], help="Search visited pages")
    p_search.add_argument("query", help="Search query string")

    p_docs = sub.add_parser("export-docs", parents=[common_sub], help="Export a Zensical/MkDocs docs site")
    p_docs.add_argument("input", help="Source Markdown file, directory, or JSON page list")
    p_docs.add_argument("--output", required=True, help="Output directory")
    p_docs.add_argument("--engine", choices=("zensical", "mkdocs"), default="zensical")
    p_docs.add_argument("--site-name", default="XENO Docs")
    p_docs.add_argument("--site-url", default="")

    p_render = sub.add_parser("offline-render", parents=[common_sub], help="Render offline Gemtext/Gopher/ActivityPub to HTML")
    p_render.add_argument("input", help="Input file path")
    p_render.add_argument("--format", choices=("auto", "gemtext", "gopher", "activitypub"), default="auto")
    p_render.add_argument("--title", default="XENO Offline Render")
    p_render.add_argument("--output", default="", help="Optional output HTML path")

    sub.add_parser("doctor", parents=[common_sub], help="Run local diagnostics")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "json", False))
    port = int(getattr(args, "port", 8780))
    token = str(getattr(args, "token", "") or "")

    try:
        cmd = str(args.command)
        if cmd == "health":
            res = _api_request(port, token, "GET", "/api/health")
            _emit(res, as_json=as_json, token=token)
        elif cmd == "navigate":
            res = _api_request(
                port,
                token,
                "POST",
                "/api/navigate",
                {"url": str(args.url), "bypass_cache": bool(args.bypass_cache)},
            )
            _emit(res, as_json=as_json, token=token)
        elif cmd == "tabs":
            res = _api_request(port, token, "GET", "/api/tabs")
            _emit(res, as_json=as_json, token=token)
        elif cmd == "search":
            qs = urllib.parse.urlencode({"q": str(args.query)})
            res = _api_request(port, token, "GET", f"/api/search?{qs}")
            _emit(res, as_json=as_json, token=token)
        elif cmd == "export-docs":
            import xeno_protocols_v11

            pages = _load_doc_pages(Path(args.input))
            res = xeno_protocols_v11.export_zensical_mkdocs_site(
                pages,
                args.output,
                site_name=str(args.site_name),
                site_url=str(args.site_url),
                engine=str(args.engine),
            )
            _emit(res, as_json=as_json, token=token)
        elif cmd == "offline-render":
            import xeno_protocols_v11

            src = Path(args.input)
            if not src.is_file():
                raise CliError(f"Input file not found: {src}")
            raw_text = src.read_text(encoding="utf-8")
            fmt = _detect_offline_format(src, raw_text, str(args.format))
            if fmt == "gemtext":
                rendered = xeno_protocols_v11.render_gemtext_html(raw_text, title=str(args.title))
            elif fmt == "gopher":
                rendered = xeno_protocols_v11.render_gophermap_html(raw_text, title=str(args.title))
            else:
                rendered = xeno_protocols_v11.render_activitypub_html(raw_text)

            out_path = str(args.output or "").strip()
            if out_path:
                dst = Path(out_path)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(rendered, encoding="utf-8", newline="\n")
                payload: Dict[str, Any] = {
                    "format": fmt,
                    "output_path": str(dst.resolve()),
                    "bytes": len(rendered.encode("utf-8")),
                }
                _emit(payload, as_json=as_json, token=token)
            elif as_json:
                _emit({"format": fmt, "html": rendered}, as_json=True, token=token)
            else:
                sys.stdout.write(rendered + "\n")
        elif cmd == "doctor":
            _emit(_run_doctor(port, token), as_json=as_json, token=token)
        else:
            raise CliError(f"Unknown command: {cmd}")
        return 0
    except (CliError, ValueError) as exc:
        err_msg = _redact(str(exc), token)
        if as_json:
            sys.stdout.write(json.dumps({"error": err_msg}, ensure_ascii=False) + "\n")
        else:
            sys.stderr.write(f"error: {err_msg}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
