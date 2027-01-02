#!/usr/bin/env python3
"""XENO-Browser v12.0.0 (#200) mod_*.py Author SDK: scaffold, validate, and fuzz CLI.

Pure stdlib tool for authoring, statically auditing, and fuzz-testing XENO-Browser
extension modules (`mod_*.py`) before loading them into ModuleManager.

Usage:
    python tools/xeno_mod_sdk.py scaffold my_helper --out-dir modules --json
    python tools/xeno_mod_sdk.py validate modules/mod_my_helper.py --strict --json
    python tools/xeno_mod_sdk.py fuzz modules/mod_my_helper.py --iterations 40 --json
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import importlib.util
import json
import os
import random
import re
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,63}$")
_FILENAME_RE = re.compile(r"^mod_[a-z0-9_]+\.py$")
_REQUIRED_META_KEYS: Tuple[str, ...] = ("id", "name", "version", "description", "enabled")
_BANNED_IMPORTS: frozenset[str] = frozenset({
    "ctypes",
    "cffi",
    "marshal",
    "pickle",
    "pty",
    "shutil",
    "socket",
    "ssl",
    "subprocess",
    "urllib.request",
    "webbrowser",
})
_BANNED_CALLS: frozenset[str] = frozenset({
    "eval",
    "exec",
    "compile",
    "__import__",
    "system",
    "popen",
})
_DANGEROUS_ATTR_CALLS: frozenset[str] = frozenset({
    "os.system",
    "os.popen",
    "os.remove",
    "os.unlink",
    "os.rmdir",
    "shutil.rmtree",
})


def _slugify(raw: str) -> str:
    s = str(raw or "").strip().lower()
    if s.startswith("mod_"):
        s = s[4:]
    if s.endswith(".py"):
        s = s[:-3]
    s = re.sub(r"[^a-z0-9_]+", "_", s).strip("_")
    if not s or not s[0].isalpha():
        s = "mod_" + (s or "plugin")
        s = s[4:] if s[4:5].isalpha() else "x_" + s[4:]
    return s[:48]


def scaffold_module(
    name: str,
    out_dir: str,
    *,
    module_id: Optional[str] = None,
    description: str = "Custom XENO-Browser module.",
    hooks: Sequence[str] = ("url", "document"),
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Generate a clean, typed, safe mod_<slug>.py starter file."""
    slug = _slugify(name)
    if not _SLUG_RE.match(slug):
        raise ValueError(f"Invalid module slug derived from {name!r}: {slug!r}")
    mid = str(module_id or slug.replace("_", "-")).strip().lower()
    if not _ID_RE.match(mid):
        raise ValueError(f"Invalid module id: {mid!r}")
    display_name = " ".join(part.capitalize() for part in slug.split("_"))
    norm_hooks = {str(h).strip().lower() for h in hooks}
    invalid_hooks = norm_hooks - {"url", "document"}
    if invalid_hooks:
        raise ValueError(f"Unsupported hooks: {sorted(invalid_hooks)}")

    base_dir = os.path.realpath(out_dir)
    os.makedirs(base_dir, exist_ok=True)
    target = os.path.realpath(os.path.join(base_dir, f"mod_{slug}.py"))
    if os.path.commonpath([base_dir, target]) != base_dir:
        raise ValueError("Path traversal rejected in scaffold output directory")
    if os.path.exists(target) and not overwrite:
        raise FileExistsError(f"Target module already exists: {target}")

    lines: List[str] = [
        f'"""XENO-Browser Module: {display_name}."""',
        "",
        "from __future__ import annotations",
        "",
        "import urllib.parse",
        "from typing import Any, Dict",
        "",
        "XENO_MODULE: Dict[str, Any] = {",
        f'    "id": {json.dumps(mid)},',
        f'    "name": {json.dumps(display_name)},',
        '    "version": "1.0.0",',
        f'    "description": {json.dumps(str(description))},',
        '    "enabled": True,',
        "}",
        "",
        "",
        "def _is_http_url(url: str) -> bool:",
        '    if not isinstance(url, str) or not url.strip() or "\\x00" in url:',
        "        return False",
        "    try:",
        "        parsed = urllib.parse.urlparse(url.strip())",
        "    except ValueError:",
        "        return False",
        '    return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname)',
    ]

    if "url" in norm_hooks:
        lines.extend([
            "",
            "",
            "def on_url(url: str) -> str:",
            '    """Optionally rewrite or normalize http/https URLs."""',
            "    if not _is_http_url(url):",
            '        return url if isinstance(url, str) else ""',
            "    return url.strip()",
        ])

    if "document" in norm_hooks:
        lines.extend([
            "",
            "",
            "def on_document(doc: Dict[str, Any]) -> Dict[str, Any]:",
            '    """Optionally inspect or enrich a parsed reader document dict."""',
            "    if not isinstance(doc, dict):",
            "        return {}",
            '    url = str(doc.get("url", ""))',
            "    if not _is_http_url(url):",
            "        return doc",
            '    out = dict(doc)',
            '    blocks = out.get("blocks")',
            "    if isinstance(blocks, list):",
            '        out["blocks"] = list(blocks)',
            "    return out",
        ])

    content = "\n".join(lines) + "\n"
    with open(target, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    return {
        "ok": True,
        "path": target,
        "filename": os.path.basename(target),
        "module_id": mid,
        "hooks": sorted(norm_hooks),
        "bytes": len(content.encode("utf-8")),
    }


def _extract_dotted_name(node: ast.AST) -> str:
    parts: List[str] = []
    cur: Optional[ast.AST] = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return ""


def validate_module(path: str, *, strict: bool = False) -> Dict[str, Any]:
    """Statically validate a mod_*.py file via AST without executing it."""
    abs_path = os.path.abspath(path)
    errors: List[str] = []
    warnings: List[str] = []
    hooks: List[str] = []
    module_id: Optional[str] = None
    stats: Dict[str, int] = {"lines": 0, "imports": 0, "functions": 0}

    if not os.path.isfile(abs_path):
        return {"ok": False, "path": abs_path, "module_id": None, "errors": ["file_not_found"], "warnings": [], "hooks": [], "ast_stats": stats}

    base = os.path.basename(abs_path)
    if not _FILENAME_RE.match(base):
        msg = f"filename_must_match_mod_prefix:{base}"
        (errors if strict else warnings).append(msg)

    try:
        with open(abs_path, "r", encoding="utf-8") as fh:
            source = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        return {"ok": False, "path": abs_path, "module_id": None, "errors": [f"read_error:{exc}"], "warnings": [], "hooks": [], "ast_stats": stats}

    stats["lines"] = len(source.splitlines())
    try:
        tree = ast.parse(source, filename=abs_path)
    except SyntaxError as exc:
        return {"ok": False, "path": abs_path, "module_id": None, "errors": [f"syntax_error:line_{exc.lineno}:{exc.msg}"], "warnings": [], "hooks": [], "ast_stats": stats}

    meta_found = False
    meta_dict: Optional[Dict[str, Any]] = None
    for stmt in tree.body:
        target_name = ""
        value_node: Optional[ast.AST] = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            target_name, value_node = stmt.targets[0].id, stmt.value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            target_name, value_node = stmt.target.id, stmt.value
        if target_name == "XENO_MODULE" and value_node is not None:
            meta_found = True
            try:
                lit = ast.literal_eval(value_node)
                if isinstance(lit, dict):
                    meta_dict = lit
                else:
                    errors.append("XENO_MODULE_must_be_dict")
            except (ValueError, SyntaxError):
                errors.append("XENO_MODULE_must_be_static_dict_literal")

    if not meta_found:
        errors.append("missing_XENO_MODULE")
    elif meta_dict is not None:
        missing = [k for k in _REQUIRED_META_KEYS if k not in meta_dict]
        if missing:
            (errors if strict or "id" in missing else warnings).append(f"missing_meta_keys:{','.join(missing)}")
        raw_id = meta_dict.get("id")
        if isinstance(raw_id, str) and _ID_RE.match(raw_id):
            module_id = raw_id
        else:
            errors.append(f"invalid_module_id:{raw_id!r}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            stats["imports"] += len(node.names)
            for alias in node.names:
                root = alias.name.split(".")[0]
                if alias.name in _BANNED_IMPORTS or root in _BANNED_IMPORTS:
                    errors.append(f"banned_import:{alias.name}")
        elif isinstance(node, ast.ImportFrom):
            stats["imports"] += 1
            mod = node.module or ""
            root = mod.split(".")[0]
            if mod in _BANNED_IMPORTS or root in _BANNED_IMPORTS:
                errors.append(f"banned_import:{mod}")
        elif isinstance(node, ast.Call):
            dotted = _extract_dotted_name(node.func)
            if isinstance(node.func, ast.Name) and node.func.id in _BANNED_CALLS:
                errors.append(f"banned_call:{node.func.id}")
            elif dotted in _DANGEROUS_ATTR_CALLS:
                errors.append(f"banned_call:{dotted}")
            elif dotted == "open" or (isinstance(node.func, ast.Name) and node.func.id == "open"):
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    if any(ch in node.args[1].value for ch in ("w", "a", "x", "+")):
                        warnings.append(f"file_write_open_mode:{node.args[1].value}")

    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef):
            stats["functions"] += 1
            if stmt.name in ("on_url", "on_document"):
                hooks.append(stmt.name)
                pos_args = len(stmt.args.args) + len(stmt.args.posonlyargs)
                if pos_args != 1:
                    errors.append(f"hook_{stmt.name}_must_accept_1_positional_arg")

    if strict and not hooks:
        warnings.append("no_hooks_defined")

    ok = len(errors) == 0 and (not strict or len(warnings) == 0)
    return {
        "ok": ok,
        "path": abs_path,
        "module_id": module_id,
        "errors": sorted(set(errors)),
        "warnings": sorted(set(warnings)),
        "hooks": sorted(hooks),
        "ast_stats": stats,
    }


def _build_fuzz_urls(rng: random.Random) -> List[str]:
    base = [
        "",
        "   ",
        "https://example.com/",
        "https://arxiv.org/abs/2401.12345v2?utm_source=x&ref=y#frag",
        "http://sub.domain.test:8080/path/" + ("a" * 512),
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "file:///etc/passwd",
        "https://example.com/\x00null",
        "https://example.com/\u202eetirw",
        "http://[::1]:badport/",
        "not-a-url-at-all",
        "https://example.com/?q=" + rng.choice(["%ZZ", "<img src=x onerror=1>", "a" * 2048]),
    ]
    return base


def _build_fuzz_docs(rng: random.Random) -> List[Dict[str, Any]]:
    return [
        {},
        {"url": ""},
        {"url": "javascript:alert(1)", "blocks": []},
        {"url": "https://arxiv.org/abs/2305.00001", "blocks": [{"tag": "p", "text": "hello world"}]},
        {"url": "https://example.com/article", "blocks": None},
        {"url": "https://example.com/xss", "blocks": [{"tag": "p", "text": "<script>alert(1)</script>"}]},
        {"url": "https://example.com/mixed", "blocks": ["raw-str", 123, None, {"tag": "h1", "text": "\u202eRTL\x00"}]},
        {"url": f"https://example.com/{rng.randint(1, 9999)}", "blocks": [{"tag": "p", "text": "x" * 2048}]},
    ]


def fuzz_module(path: str, *, iterations: int = 40, seed: int = 42) -> Dict[str, Any]:
    """Validate then fuzz a mod_*.py file's on_url/on_document hooks with adversarial inputs."""
    validation = validate_module(path, strict=False)
    if not validation["ok"]:
        return {
            "ok": False,
            "path": os.path.abspath(path),
            "iterations": 0,
            "seed": seed,
            "tested_hooks": [],
            "failures": [{"phase": "static_validate", "error": e} for e in validation["errors"]],
            "max_ms": 0.0,
        }

    abs_path = os.path.abspath(path)
    tag = hashlib.sha256(abs_path.encode("utf-8", errors="ignore")).hexdigest()[:8]
    spec = importlib.util.spec_from_file_location(f"xeno_sdk_fuzz_{tag}", abs_path)
    if spec is None or spec.loader is None:
        return {
            "ok": False,
            "path": abs_path,
            "iterations": 0,
            "seed": seed,
            "tested_hooks": [],
            "failures": [{"phase": "import", "error": "cannot_create_module_spec"}],
            "max_ms": 0.0,
        }

    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:
        return {
            "ok": False,
            "path": abs_path,
            "iterations": 0,
            "seed": seed,
            "tested_hooks": [],
            "failures": [{"phase": "import", "error": f"{type(exc).__name__}:{exc}"}],
            "max_ms": 0.0,
        }

    rng = random.Random(int(seed))
    iters = max(1, min(500, int(iterations)))
    url_corpus = _build_fuzz_urls(rng)
    doc_corpus = _build_fuzz_docs(rng)
    tested_hooks: List[str] = []
    failures: List[Dict[str, Any]] = []
    max_ms = 0.0

    on_url = getattr(mod, "on_url", None)
    if callable(on_url):
        tested_hooks.append("on_url")
        for i in range(iters):
            sample = url_corpus[i % len(url_corpus)]
            t0 = time.perf_counter()
            try:
                res = on_url(sample)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if elapsed_ms > max_ms:
                    max_ms = elapsed_ms
                if not isinstance(res, str):
                    failures.append({"hook": "on_url", "iter": i, "error": f"expected_str_got_{type(res).__name__}"})
            except Exception as exc:
                failures.append({"hook": "on_url", "iter": i, "error": f"{type(exc).__name__}:{exc}"})

    on_doc = getattr(mod, "on_document", None)
    if callable(on_doc):
        tested_hooks.append("on_document")
        for i in range(iters):
            sample_doc = copy.deepcopy(doc_corpus[i % len(doc_corpus)])
            t0 = time.perf_counter()
            try:
                res = on_doc(sample_doc)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if elapsed_ms > max_ms:
                    max_ms = elapsed_ms
                if not isinstance(res, dict):
                    failures.append({"hook": "on_document", "iter": i, "error": f"expected_dict_got_{type(res).__name__}"})
            except Exception as exc:
                failures.append({"hook": "on_document", "iter": i, "error": f"{type(exc).__name__}:{exc}"})

    return {
        "ok": len(failures) == 0,
        "path": abs_path,
        "iterations": iters,
        "seed": int(seed),
        "tested_hooks": tested_hooks,
        "failures": failures,
        "max_ms": round(max_ms, 3),
    }


def _emit(payload: Dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2))
        return
    status = "OK" if payload.get("ok") else "FAIL"
    print(f"[{status}] {payload.get('path', '')}")
    for key in ("errors", "warnings", "failures"):
        items = payload.get(key)
        if items:
            print(f"  {key}: {items}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="xeno_mod_sdk", description="XENO-Browser mod_*.py SDK CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scaf = sub.add_parser("scaffold", help="Generate a new mod_*.py module template")
    p_scaf.add_argument("name", help="Module name/slug (e.g. reading_helper)")
    p_scaf.add_argument("--out-dir", default=".", help="Target directory")
    p_scaf.add_argument("--id", dest="module_id", default=None, help="Explicit XENO_MODULE['id']")
    p_scaf.add_argument("--description", default="Custom XENO-Browser module.")
    p_scaf.add_argument("--with-hooks", default="url,document", help="Comma-separated hooks: url,document")
    p_scaf.add_argument("--overwrite", action="store_true")
    p_scaf.add_argument("--json", action="store_true")

    p_val = sub.add_parser("validate", help="Statically validate a mod_*.py module")
    p_val.add_argument("path", help="Path to mod_*.py file")
    p_val.add_argument("--strict", action="store_true")
    p_val.add_argument("--json", action="store_true")

    p_fuzz = sub.add_parser("fuzz", help="Run adversarial fuzz inputs against module hooks")
    p_fuzz.add_argument("path", help="Path to mod_*.py file")
    p_fuzz.add_argument("--iterations", type=int, default=40)
    p_fuzz.add_argument("--seed", type=int, default=42)
    p_fuzz.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "scaffold":
            hooks = [h.strip() for h in str(args.with_hooks).split(",") if h.strip()]
            res = scaffold_module(
                args.name,
                args.out_dir,
                module_id=args.module_id,
                description=args.description,
                hooks=hooks,
                overwrite=bool(args.overwrite),
            )
            _emit(res, as_json=bool(args.json))
            return 0
        if args.command == "validate":
            res = validate_module(args.path, strict=bool(args.strict))
            _emit(res, as_json=bool(args.json))
            return 0 if res["ok"] else 1
        if args.command == "fuzz":
            res = fuzz_module(args.path, iterations=int(args.iterations), seed=int(args.seed))
            _emit(res, as_json=bool(args.json))
            return 0 if res["ok"] else 1
    except Exception as exc:
        err = {"ok": False, "error": str(exc)}
        _emit(err, as_json=bool(getattr(args, "json", False)))
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
