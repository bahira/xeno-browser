#!/usr/bin/env python3
"""XENO-Browser v8.2 — Anonymized Diagnostics Bundle Exporter (pure stdlib).

Provides (#80 & #199):
  - scrub_text_for_export: removes OS usernames, home directory paths,
    private/query URLs, caller-supplied extra tokens, and secrets via
    ``xeno_security_audit.redact_secrets``.
  - export_diagnostics_zip: writes an anonymized .zip archive containing
    summary.json, logs_redacted.txt, and manifest.txt (SHA-256 per member).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Set, Union

import xeno_security_audit

MAX_EXPORT_TEXT_BYTES = 2 * 1024 * 1024
MAX_LOG_LINES = 5000

_HOME_PATH_RE = re.compile(
    r"(?i)(?:[A-Z]:[\\/]+Users[\\/]+[^\\/\s\"'<>:|?*]+|/home/[^/\s\"'<>:|?*]+|/Users/[^/\s\"'<>:|?*]+)"
)
_URL_USERINFO_RE = re.compile(r"(?i)(https?://)[^/\s@\"'<>]+@")
_PRIVATE_URL_RE = re.compile(
    r"(?i)https?://(?:\[::1\]|127\.\d{1,3}\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r"|localhost|[a-z0-9-]+\.local|[a-z0-9-]+\.internal)(?::\d{1,5})?(?:/[^\s\"'<>]*)?"
)
_URL_QUERY_RE = re.compile(r"(?i)(https?://[^\s\"'<>?#]+)\?[^\s\"'<>#]+")


def _collect_os_usernames_and_homes() -> tuple[List[str], List[str]]:
    users: Set[str] = set()
    homes: Set[str] = set()

    try:
        login = os.getlogin()
        if login:
            users.add(login.strip())
    except OSError:
        pass

    for env_key in ("USERNAME", "USER", "LOGNAME"):
        val = os.environ.get(env_key, "").strip()
        if val:
            users.add(val)

    for env_key in ("USERPROFILE", "HOME"):
        val = os.environ.get(env_key, "").strip()
        if val:
            homes.add(val.rstrip("\\/"))
            base = os.path.basename(val.rstrip("\\/"))
            if base:
                users.add(base)

    expanded = os.path.expanduser("~").strip()
    if expanded and expanded != "~":
        homes.add(expanded.rstrip("\\/"))
        base = os.path.basename(expanded.rstrip("\\/"))
        if base:
            users.add(base)

    # Sort longest first to avoid partial shadowing.
    sorted_homes = sorted((h for h in homes if len(h) >= 3), key=len, reverse=True)
    sorted_users = sorted((u for u in users if len(u) >= 3), key=len, reverse=True)
    return sorted_users, sorted_homes


def scrub_text_for_export(text: str, extra_tokens: Sequence[str] = ()) -> str:
    """Scrub OS usernames, home paths, private/query URLs, secrets, and extra tokens."""
    out = str(text or "")
    if len(out) > MAX_EXPORT_TEXT_BYTES:
        out = out[:MAX_EXPORT_TEXT_BYTES]

    # 1. Redact structured secrets (PEM, GitHub tokens, sk- keys, AWS keys, Bearer, password=).
    out, _ = xeno_security_audit.redact_secrets(out)

    # 2. Scrub explicit home directory paths (both backslash and forward-slash forms).
    usernames, homes = _collect_os_usernames_and_homes()
    for home in homes:
        for variant in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
            if variant:
                out = re.sub(re.escape(variant), "<USER_HOME>", out, flags=re.IGNORECASE)

    # 3. Scrub generic OS home path patterns (C:\Users\<name>, /home/<name>, /Users/<name>).
    out = _HOME_PATH_RE.sub("<USER_HOME>", out)

    # 4. Scrub URL userinfo, private/internal URLs, and query strings.
    out = _URL_USERINFO_RE.sub(r"\1[REDACTED]@", out)
    out = _PRIVATE_URL_RE.sub("<PRIVATE_URL>", out)
    out = _URL_QUERY_RE.sub(r"\1?[REDACTED_QUERY]", out)

    # 5. Scrub caller-supplied extra tokens.
    clean_tokens = sorted(
        {str(tok).strip() for tok in extra_tokens if tok is not None and len(str(tok).strip()) >= 2},
        key=len,
        reverse=True,
    )
    for tok in clean_tokens:
        out = out.replace(tok, "<REDACTED_TOKEN>")

    # 6. Scrub OS usernames appearing standalone (avoid corrupting unrelated words).
    for uname in usernames:
        pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(uname)}(?![A-Za-z0-9_])", re.IGNORECASE)
        out = pattern.sub("<USER>", out)

    return out


def _scrub_value(value: Any, extra_tokens: Sequence[str], depth: int = 0) -> Any:
    if depth > 16:
        return "<MAX_DEPTH>"
    if isinstance(value, str):
        return scrub_text_for_export(value, extra_tokens=extra_tokens)
    if isinstance(value, Mapping):
        return {
            scrub_text_for_export(str(k), extra_tokens=extra_tokens): _scrub_value(
                v, extra_tokens, depth + 1
            )
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_scrub_value(item, extra_tokens, depth + 1) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return scrub_text_for_export(str(value), extra_tokens=extra_tokens)


def export_diagnostics_zip(
    output_path: Union[str, Path],
    info: Mapping[str, Any],
    logs: Sequence[str] = (),
    extra_tokens: Sequence[str] = (),
) -> Dict[str, Any]:
    """Export an anonymized diagnostics zip with summary.json, logs_redacted.txt, and manifest.txt."""
    out_path = Path(os.path.abspath(str(output_path)))
    os.makedirs(out_path.parent, exist_ok=True)

    scrubbed_info = _scrub_value(dict(info), extra_tokens=extra_tokens)
    summary_bytes = json.dumps(scrubbed_info, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")

    capped_logs = list(logs)[:MAX_LOG_LINES]
    scrubbed_lines = [scrub_text_for_export(str(line), extra_tokens=extra_tokens) for line in capped_logs]
    logs_bytes = ("\n".join(scrubbed_lines) + ("\n" if scrubbed_lines else "")).encode("utf-8")

    summary_sha = hashlib.sha256(summary_bytes).hexdigest()
    logs_sha = hashlib.sha256(logs_bytes).hexdigest()
    manifest_text = (
        f"{summary_sha}  summary.json\n"
        f"{logs_sha}  logs_redacted.txt\n"
    )
    manifest_bytes = manifest_text.encode("utf-8")
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_diag_", suffix=".zip.tmp", dir=str(out_path.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("summary.json", summary_bytes)
            zf.writestr("logs_redacted.txt", logs_bytes)
            zf.writestr("manifest.txt", manifest_bytes)
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, str(out_path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    zip_hasher = hashlib.sha256()
    with out_path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            zip_hasher.update(chunk)

    return {
        "path": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "sha256": zip_hasher.hexdigest(),
        "members": {
            "summary.json": summary_sha,
            "logs_redacted.txt": logs_sha,
            "manifest.txt": manifest_sha,
        },
    }
