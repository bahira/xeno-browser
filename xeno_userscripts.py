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
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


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
        out: List[Dict[str, str]] = []
        for s in self._load():
            if not bool(s.get("enabled", True)):
                continue
            if match_url_pattern(str(s.get("match") or ""), url):
                out.append(
                    {
                        "name": str(s.get("name") or ""),
                        "code": str(s.get("code") or ""),
                    }
                )
        return out
