"""Zero-dependency userscripts engine for XENO-Browser.

Stores per-profile JavaScript snippets with strict ``@match`` URL patterns,
size limits, and safe IIFE error isolation so users can customize sites on
WebView2 (which does not support Chrome CRX extensions).
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import tempfile
import time
import urllib.parse
import uuid
from typing import Any, Dict, List

USERSCRIPTS_FILENAME = "userscripts.json"
MAX_USERSCRIPT_BYTES = 131_072
ALLOWED_GRANTS: frozenset[str] = frozenset({"none", "XENO_notify", "XENO_clipboard"})
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_META_BLOCK_RE = re.compile(
    r"//\s*==UserScript==(.*?)//\s*==/UserScript==",
    re.DOTALL | re.IGNORECASE,
)
_GRANT_LINE_RE = re.compile(r"^\s*//\s*@grant\s+(\S+)\s*$", re.MULTILINE)
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _normalize_origin(url_or_origin: str) -> str:
    raw = str(url_or_origin or "").strip()
    if not raw or _CTRL_RE.search(raw):
        return ""
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return ""
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return ""
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return ""
    try:
        port = parsed.port
    except ValueError:
        return ""
    fmt_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{fmt_host}:{port}"
    return f"{scheme}://{fmt_host}"


def parse_grants(source: str) -> List[str]:
    """Parse ``// @grant`` directives from a userscript metadata header block."""
    raw = str(source or "")
    m = _META_BLOCK_RE.search(raw)
    if not m:
        return []
    header = m.group(1)
    seen: set[str] = set()
    grants: List[str] = []
    for gm in _GRANT_LINE_RE.finditer(header):
        grant = gm.group(1).strip()
        if grant and grant not in seen:
            seen.add(grant)
            grants.append(grant)
    return grants


def validate_script_grants(source: str) -> Dict[str, Any]:
    """Validate ``@grant`` directives against ``ALLOWED_GRANTS``."""
    grants = parse_grants(source)
    allowed = [g for g in grants if g in ALLOWED_GRANTS]
    disallowed = [g for g in grants if g not in ALLOWED_GRANTS]
    return {
        "valid": len(disallowed) == 0,
        "grants": grants,
        "allowed": allowed,
        "disallowed": disallowed,
    }


def match_url_pattern(pattern: str, url: str) -> bool:
    """Safely match a userscript pattern against an http(s) URL."""
    pat = str(pattern or "").strip()
    raw_u = str(url or "").strip()
    if not pat or not raw_u or _CTRL_RE.search(pat) or _CTRL_RE.search(raw_u):
        return False
    low_u = raw_u.lower()
    if not low_u.startswith(("http://", "https://")):
        return False
    if pat in ("*", "<all_urls>", "*://*/*"):
        return True
    parsed = urllib.parse.urlparse(low_u)
    host = parsed.hostname or ""
    if not host:
        return False
    low_pat = pat.lower()
    if low_pat.startswith("*://"):
        cand = "*://" + host + (parsed.path or "/")
        if parsed.query:
            cand += "?" + parsed.query
        if fnmatch.fnmatchcase(cand, low_pat):
            return True
        # Match Chrome/Tampermonkey semantics: *://*.example.com/* also matches apex example.com.
        if low_pat.startswith("*://*."):
            apex_pat = "*://" + low_pat[len("*://*."):]
            if fnmatch.fnmatchcase(cand, apex_pat):
                return True
        return False
    if low_pat.startswith(("http://", "https://")):
        return fnmatch.fnmatchcase(low_u, low_pat)
    return fnmatch.fnmatchcase(host, low_pat)


def wrap_userscript_js(name: str, code: str) -> str:
    """Wrap userscript JS in an isolated IIFE with try/catch error containment."""
    label = json.dumps(str(name or "userscript")).replace("<", "\\u003c")
    body = str(code or "")
    return f"(() => {{ try {{\n{body}\n}} catch (err) {{ try {{ console.warn('[xeno-userscript]', {label}, err); }} catch (_) {{}} }} }})();"


def _atomic_write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".xeno_us_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class UserScriptStore:
    """Profile-scoped persistent userscript store."""

    def __init__(self, profile_dir: str) -> None:
        self.profile_dir = os.path.abspath(profile_dir)
        self.path = os.path.join(self.profile_dir, USERSCRIPTS_FILENAME)

    def _load(self) -> List[Dict[str, Any]]:
        if not os.path.isfile(self.path):
            return []
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            items = doc.get("scripts", []) if isinstance(doc, dict) else []
            return [x for x in items if isinstance(x, dict)]
        except Exception:
            return []

    def _save(self, items: List[Dict[str, Any]]) -> None:
        _atomic_write_json(self.path, {"version": 1, "scripts": items})

    def list_scripts(self) -> List[Dict[str, Any]]:
        items = self._load()
        items.sort(key=lambda r: float(r.get("updated_ts") or 0.0), reverse=True)
        return items

    def save_script(
        self,
        name: str,
        match_pattern: str,
        code: str,
        *,
        enabled: bool = True,
    ) -> Dict[str, Any]:
        clean_name = " ".join(str(name or "").split()).strip()[:64]
        clean_pat = str(match_pattern or "").strip()[:256]
        clean_code = str(code or "")
        if not clean_name:
            raise ValueError("Script name must be non-empty")
        if not clean_pat or _CTRL_RE.search(clean_pat):
            raise ValueError("Invalid match pattern")
        if not clean_code.strip():
            raise ValueError("Script code must be non-empty")
        if len(clean_code.encode("utf-8")) > MAX_USERSCRIPT_BYTES:
            raise ValueError(f"Script exceeds {MAX_USERSCRIPT_BYTES} bytes limit")

        items = self._load()
        now_ts = time.time()
        found = next((x for x in items if x.get("name") == clean_name), None)
        if found is not None:
            found["match"] = clean_pat
            found["code"] = clean_code
            found["enabled"] = bool(enabled)
            found["updated_ts"] = now_ts
            rec = found
        else:
            rec = {
                "id": uuid.uuid4().hex,
                "name": clean_name,
                "match": clean_pat,
                "code": clean_code,
                "enabled": bool(enabled),
                "updated_ts": now_ts,
            }
            items.append(rec)
        self._save(items)
        return dict(rec)

    def toggle_script(self, script_id: str) -> bool:
        tid = str(script_id or "").strip()
        items = self._load()
        for x in items:
            if str(x.get("id") or "") == tid:
                new_state = not bool(x.get("enabled", True))
                x["enabled"] = new_state
                x["updated_ts"] = time.time()
                self._save(items)
                return new_state
        return False

    def delete_script(self, script_id: str) -> bool:
        tid = str(script_id or "").strip()
        items = self._load()
        kept = [x for x in items if str(x.get("id") or "") != tid]
        if len(kept) == len(items):
            return False
        self._save(kept)
        return True

    def replace_all(self, scripts: List[Dict[str, Any]]) -> None:
        cleaned: List[Dict[str, Any]] = []
        for s in scripts[:100]:
            if not isinstance(s, dict):
                continue
            name = str(s.get("name") or "").strip()[:64]
            pat = str(s.get("match") or "").strip()[:256]
            code = str(s.get("code") or "")
            if not name or not pat or not code.strip():
                continue
            if len(code.encode("utf-8")) > MAX_USERSCRIPT_BYTES:
                continue
            cleaned.append(
                {
                    "id": str(s.get("id") or uuid.uuid4().hex),
                    "name": name,
                    "match": pat,
                    "code": code,
                    "enabled": bool(s.get("enabled", True)),
                    "updated_ts": float(s.get("updated_ts") or time.time()),
                }
            )
        self._save(cleaned)

    def matching_scripts_for_url(self, url: str) -> List[Dict[str, str]]:
        norm_origin = _normalize_origin(url)
        out: List[Dict[str, str]] = []
        for s in self._load():
            if not bool(s.get("enabled", True)):
                continue
            revoked = {str(o) for o in (s.get("revoked_origins") or []) if o}
            if norm_origin and norm_origin in revoked:
                continue
            allowed = {str(o) for o in (s.get("allowed_origins") or []) if o}
            if allowed and norm_origin not in allowed:
                continue
            if match_url_pattern(str(s.get("match") or ""), url):
                out.append(
                    {
                        "name": str(s.get("name") or ""),
                        "code": str(s.get("code") or ""),
                    }
                )
        return out

    def allow_script_origin(self, script_id: str, origin: str) -> bool:
        tid = str(script_id or "").strip()
        norm_origin = _normalize_origin(origin)
        if not tid or not norm_origin:
            return False
        items = self._load()
        for x in items:
            if str(x.get("id") or "") == tid:
                allowed = [str(o) for o in (x.get("allowed_origins") or []) if o]
                if norm_origin not in allowed:
                    allowed.append(norm_origin)
                revoked = [str(o) for o in (x.get("revoked_origins") or []) if o and str(o) != norm_origin]
                x["allowed_origins"] = allowed
                x["revoked_origins"] = revoked
                x["updated_ts"] = time.time()
                self._save(items)
                return True
        return False

    def revoke_script_origin(self, script_id: str, origin: str) -> bool:
        tid = str(script_id or "").strip()
        norm_origin = _normalize_origin(origin)
        if not tid or not norm_origin:
            return False
        items = self._load()
        for x in items:
            if str(x.get("id") or "") == tid:
                revoked = [str(o) for o in (x.get("revoked_origins") or []) if o]
                if norm_origin not in revoked:
                    revoked.append(norm_origin)
                allowed = [str(o) for o in (x.get("allowed_origins") or []) if o and str(o) != norm_origin]
                x["revoked_origins"] = revoked
                x["allowed_origins"] = allowed
                x["updated_ts"] = time.time()
                self._save(items)
                return True
        return False

    def is_origin_allowed_for_script(self, script_id: str, origin: str) -> bool:
        tid = str(script_id or "").strip()
        norm_origin = _normalize_origin(origin)
        if not tid or not norm_origin:
            return False
        for x in self._load():
            if str(x.get("id") or "") == tid:
                revoked = {str(o) for o in (x.get("revoked_origins") or []) if o}
                if norm_origin in revoked:
                    return False
                allowed = {str(o) for o in (x.get("allowed_origins") or []) if o}
                if allowed:
                    return norm_origin in allowed
                return match_url_pattern(str(x.get("match") or ""), norm_origin + "/")
        return False
