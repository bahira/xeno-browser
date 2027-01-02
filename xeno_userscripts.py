"""Zero-dependency userscripts engine for XENO-Browser.

Stores per-profile JavaScript snippets with strict ``@match`` URL patterns,
size limits, and safe IIFE error isolation so users can customize sites on
WebView2 (which does not support Chrome CRX extensions).
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.parse
import uuid
from typing import Any, Dict, Iterator, List, Optional, Tuple

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

USERSCRIPTS_FILENAME = "userscripts.json"
USERSCRIPTS_LOCK_FILENAME = ".userscripts.lock"
MAX_USERSCRIPTS = 100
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


def _parse_pattern_parts(pattern: str) -> Optional[Tuple[str, str, Optional[str], str]]:
    """Parse a userscript pattern into (scheme, host_pat, port_pat, path_pat), or None if invalid."""
    pat = str(pattern or "").strip()
    if not pat or _CTRL_RE.search(pat):
        return None
    if pat in ("*", "<all_urls>", "*://*/*"):
        return ("*", "*", "*", "/*")

    low_pat = pat.lower()
    if "://" in low_pat:
        scheme, rest = low_pat.split("://", 1)
        if scheme not in ("*", "http", "https") or not rest:
            return None
        if "/" in rest:
            auth, path_raw = rest.split("/", 1)
            path_pat = "/" + path_raw
        else:
            # Disallow host-boundary-crossing trailing '*' (e.g. https://github.com*):
            # treat it strictly as a path wildcard on the exact host.
            if rest.endswith("*") and "*" not in rest[:-1]:
                auth = rest[:-1]
                path_pat = "/*"
            else:
                auth = rest
                path_pat = "/*"
        if not auth or "@" in auth or "\\" in auth or "?" in auth or "#" in auth:
            return None
        if auth.startswith("["):
            end_b = auth.find("]")
            if end_b == -1:
                return None
            host_pat = auth[1:end_b]
            tail = auth[end_b + 1 :]
            if not host_pat:
                return None
            if tail == "":
                port_pat: Optional[str] = None
            elif tail.startswith(":"):
                port_pat = tail[1:]
                if not port_pat:
                    return None
            else:
                return None
        elif ":" in auth:
            host_pat, port_pat = auth.rsplit(":", 1)
            if not host_pat or not port_pat:
                return None
        else:
            host_pat = auth
            port_pat = None
        if port_pat is not None and port_pat != "*":
            if not port_pat.isdigit():
                return None
            pnum = int(port_pat)
            if not (1 <= pnum <= 65535):
                return None
            port_pat = str(pnum)
        if host_pat != "*":
            if "*" in host_pat:
                if not host_pat.startswith("*."):
                    return None
                apex = host_pat[2:]
                if not apex or "*" in apex or "." not in apex or apex.startswith(".") or apex.endswith("."):
                    return None
            elif host_pat.startswith(".") or host_pat.endswith("."):
                return None
        return (scheme, host_pat, port_pat, path_pat)

    # Bare hostname pattern (optional *. prefix)
    if "@" in low_pat or "/" in low_pat or "\\" in low_pat or "?" in low_pat or "#" in low_pat:
        return None
    if ":" in low_pat and not low_pat.startswith("["):
        host_pat, port_pat = low_pat.rsplit(":", 1)
        if not host_pat or not port_pat or (port_pat != "*" and (not port_pat.isdigit() or not (1 <= int(port_pat) <= 65535))):
            return None
    else:
        host_pat = low_pat.strip("[]")
        port_pat = "*"
    if not host_pat:
        return None
    if host_pat != "*":
        if "*" in host_pat:
            if not host_pat.startswith("*."):
                return None
            apex = host_pat[2:]
            if not apex or "*" in apex or "." not in apex or apex.startswith(".") or apex.endswith("."):
                return None
    return ("*", host_pat, port_pat, "/*")


def is_valid_url_pattern(pattern: str) -> bool:
    """Return True if ``pattern`` is a syntactically valid safe userscript URL pattern."""
    return _parse_pattern_parts(pattern) is not None


def _host_matches(url_host: str, host_pat: str) -> bool:
    if host_pat == "*":
        return True
    uh = url_host.rstrip(".")
    hp = host_pat.rstrip(".")
    if hp.startswith("*."):
        apex = hp[2:]
        return uh == apex or uh.endswith("." + apex)
    return uh == hp


def match_url_pattern(pattern: str, url: str) -> bool:
    """Safely match a userscript pattern against an http(s) URL with strict host/port boundaries."""
    parts = _parse_pattern_parts(pattern)
    raw_u = str(url or "").strip()
    if parts is None or not raw_u or _CTRL_RE.search(raw_u):
        return False
    low_u = raw_u.lower()
    if not low_u.startswith(("http://", "https://")):
        return False
    parsed = urllib.parse.urlsplit(low_u)
    scheme = parsed.scheme
    if scheme not in ("http", "https"):
        return False
    if not parsed.netloc or "@" in parsed.netloc or "\\" in parsed.netloc or parsed.username is not None:
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    try:
        raw_port = parsed.port
    except ValueError:
        return False
    url_port = raw_port if raw_port is not None else _DEFAULT_PORTS[scheme]

    pat_scheme, pat_host, pat_port, pat_path = parts
    if pat_scheme != "*" and scheme != pat_scheme:
        return False
    if not _host_matches(host, pat_host):
        return False
    if pat_port == "*":
        pass
    elif pat_port is not None:
        if url_port != int(pat_port):
            return False
    else:
        if url_port != _DEFAULT_PORTS[scheme]:
            return False
    path_and_query = parsed.path or "/"
    if parsed.query:
        path_and_query += "?" + parsed.query
    return fnmatch.fnmatchcase(path_and_query, pat_path)


def wrap_userscript_js(name: str, code: str) -> str:
    """Wrap userscript JS in an isolated IIFE with try/catch error containment."""
    label = json.dumps(str(name or "userscript")).replace("<", "\\u003c")
    body = str(code or "")
    return f"(() => {{ try {{\n{body}\n}} catch (err) {{ try {{ console.warn('[xeno-userscript]', {label}, err); }} catch (_) {{}} }} }})();"


def _chmod_600(path: str) -> None:
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _backup_corrupt_file(path: str) -> str:
    bak_path = f"{path}.corrupt.{int(time.time())}.bak"
    seq = 1
    while os.path.exists(bak_path):
        bak_path = f"{path}.corrupt.{int(time.time())}.{seq}.bak"
        seq += 1
    shutil.copyfile(path, bak_path)
    _chmod_600(bak_path)
    return bak_path


@contextlib.contextmanager
def _file_lock(lock_path: str) -> Iterator[None]:
    parent = os.path.dirname(os.path.abspath(lock_path))
    os.makedirs(parent, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if sys.platform == "win32":
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _atomic_write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".xeno_us_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        _chmod_600(tmp)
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
        self.lock_path = os.path.join(self.profile_dir, USERSCRIPTS_LOCK_FILENAME)

    def _load_locked(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except Exception as exc:
            bak = _backup_corrupt_file(self.path)
            raise ValueError(f"Corrupted userscripts JSON (backed up to {bak}): {exc}") from exc
        if not isinstance(doc, dict) or not isinstance(doc.get("scripts"), list):
            bak = _backup_corrupt_file(self.path)
            raise ValueError(f"Invalid userscripts schema (backed up to {bak})")
        items = doc["scripts"]
        if any(not isinstance(x, dict) for x in items):
            bak = _backup_corrupt_file(self.path)
            raise ValueError(f"Invalid userscripts entry type (backed up to {bak})")
        return [dict(x) for x in items]

    def _load(self) -> List[Dict[str, Any]]:
        with _file_lock(self.lock_path):
            return self._load_locked()

    def _save_locked(self, items: List[Dict[str, Any]]) -> None:
        _atomic_write_json(self.path, {"version": 1, "scripts": items})

    def _save(self, items: List[Dict[str, Any]]) -> None:
        with _file_lock(self.lock_path):
            self._save_locked(items)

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
        if not clean_name or _CTRL_RE.search(clean_name):
            raise ValueError("Script name must be non-empty and free of control characters")
        if not clean_pat or _CTRL_RE.search(clean_pat) or not is_valid_url_pattern(clean_pat):
            raise ValueError("Invalid match pattern")
        if not clean_code.strip():
            raise ValueError("Script code must be non-empty")
        if len(clean_code.encode("utf-8")) > MAX_USERSCRIPT_BYTES:
            raise ValueError(f"Script exceeds {MAX_USERSCRIPT_BYTES} bytes limit")

        with _file_lock(self.lock_path):
            items = self._load_locked()
            now_ts = time.time()
            found = next((x for x in items if x.get("name") == clean_name), None)
            if found is not None:
                found["match"] = clean_pat
                found["code"] = clean_code
                found["enabled"] = bool(enabled)
                found["updated_ts"] = now_ts
                rec = found
            else:
                if len(items) >= MAX_USERSCRIPTS:
                    raise ValueError(f"Userscript limit ({MAX_USERSCRIPTS}) reached")
                rec = {
                    "id": uuid.uuid4().hex,
                    "name": clean_name,
                    "match": clean_pat,
                    "code": clean_code,
                    "enabled": bool(enabled),
                    "updated_ts": now_ts,
                }
                items.append(rec)
            self._save_locked(items)
            return dict(rec)

    def toggle_script(self, script_id: str) -> bool:
        tid = str(script_id or "").strip()
        with _file_lock(self.lock_path):
            items = self._load_locked()
            for x in items:
                if str(x.get("id") or "") == tid:
                    new_state = not bool(x.get("enabled", True))
                    x["enabled"] = new_state
                    x["updated_ts"] = time.time()
                    self._save_locked(items)
                    return new_state
            return False

    def delete_script(self, script_id: str) -> bool:
        tid = str(script_id or "").strip()
        with _file_lock(self.lock_path):
            items = self._load_locked()
            kept = [x for x in items if str(x.get("id") or "") != tid]
            if len(kept) == len(items):
                return False
            self._save_locked(kept)
            return True

    def replace_all(self, scripts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Validate and atomically replace userscripts, returning rejected entries."""
        cleaned: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []
        for idx, s in enumerate(scripts):
            if not isinstance(s, dict):
                rejected.append({"index": idx, "reason": "invalid_entry"})
                continue
            if len(cleaned) >= MAX_USERSCRIPTS:
                rejected.append({"index": idx, "name": str(s.get("name") or "")[:64], "reason": "limit_exceeded"})
                continue
            raw_name = str(s.get("name") or "").strip()
            raw_pat = str(s.get("match") or "").strip()
            code = str(s.get("code") or "")
            if not raw_name or _CTRL_RE.search(raw_name):
                rejected.append({"index": idx, "name": raw_name[:64], "reason": "invalid_name"})
                continue
            if not raw_pat or _CTRL_RE.search(raw_pat) or not is_valid_url_pattern(raw_pat):
                rejected.append({"index": idx, "name": raw_name[:64], "reason": "invalid_match"})
                continue
            if len(raw_pat) > 256:
                rejected.append({"index": idx, "name": raw_name[:64], "reason": "match_too_long"})
                continue
            if not code.strip():
                rejected.append({"index": idx, "name": raw_name[:64], "reason": "empty_code"})
                continue
            if len(code.encode("utf-8")) > MAX_USERSCRIPT_BYTES:
                rejected.append({"index": idx, "name": raw_name[:64], "reason": "code_too_large"})
                continue
            cleaned.append(
                {
                    "id": str(s.get("id") or uuid.uuid4().hex),
                    "name": raw_name[:64],
                    "match": raw_pat,
                    "code": code,
                    "enabled": bool(s.get("enabled", True)),
                    "updated_ts": float(s.get("updated_ts") or time.time()),
                }
            )
        self._save(cleaned)
        return rejected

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
