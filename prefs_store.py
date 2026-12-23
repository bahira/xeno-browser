#!/usr/bin/env python3
"""
XENO-Browser v3.3 — Persistent User Preferences Store (Bookmarks + Always-Live Domains).
Saved atomically to %LOCALAPPDATA%/XENO-Browser/prefs.json (or custom path).
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import urllib.parse
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_BOOKMARKS = 64
MAX_ALWAYS_LIVE = 128
MAX_PINNED_OFFLINE = 64
MAX_URL_LENGTH = 2048
MAX_IMPORT_DEPTH = 16
MAX_IMPORT_SCAN = 2000
MAX_BOOKMARKS_FILE_BYTES = 16 * 1024 * 1024

_WIN32_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

DEFAULT_BOOKMARKS: List[Dict[str, str]] = [
    {"title": "XENO Core", "url": "https://github.com/bahira/xeno"},
    {"title": "xeno-browser", "url": "https://github.com/bahira/xeno-browser"},
    {"title": "Hacker News", "url": "https://news.ycombinator.com"},
    {"title": "Wiki BF16", "url": "https://en.wikipedia.org/wiki/Bfloat16_floating-point_format"},
    {"title": "YT Theater Demo", "url": "https://www.youtube.com/watch?v=aircAruvnKk"},
]

DEFAULT_ALWAYS_LIVE: List[str] = [
    "google.com",
    "www.google.com",
    "www.google.fr",
    "gemini.google.com",
    "accounts.google.com",
    "mail.google.com",
    "docs.google.com",
    "drive.google.com",
    "threejs.org",
    "shadertoy.com",
    "codepen.io",
    "figma.com",
    "chatgpt.com",
    "claude.ai",
    "discord.com",
    "x.com",
]


def _validate_http_url(url: str) -> Optional[str]:
    if not isinstance(url, str):
        return None
    u = url.strip()
    if not u or len(u) > MAX_URL_LENGTH:
        return None
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in u):
        return None
    try:
        parsed = urllib.parse.urlparse(u)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return None
    return u


def _normalize_domain(domain_or_url: str) -> str:
    if not isinstance(domain_or_url, str):
        return ""
    raw = domain_or_url.strip()
    if not raw or len(raw) > MAX_URL_LENGTH:
        return ""
    try:
        parsed = urllib.parse.urlparse(raw if "://" in raw else f"https://{raw}")
        host = (parsed.hostname or "").rstrip(".").lower()
    except ValueError:
        return ""
    if not host or len(host) > 253 or any(ch.isspace() or ord(ch) < 0x20 for ch in host):
        return ""
    return host


def _sanitize_bookmark_list(raw: Any, cap: int, title_len: int) -> List[Dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, str]] = []
    seen = set()
    for item in raw:
        if len(out) >= cap:
            break
        if not isinstance(item, dict):
            continue
        u = _validate_http_url(item.get("url", ""))
        if not u or u in seen:
            continue
        title = item.get("title", u)
        if not isinstance(title, str):
            title = u
        out.append({"title": title.strip()[:title_len] or u[:title_len], "url": u})
        seen.add(u)
    return out


def _sanitize_domain_list(raw: Any, cap: int) -> List[str]:
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    seen = set()
    for item in raw:
        if len(out) >= cap:
            break
        if not isinstance(item, str):
            continue
        host = _normalize_domain(item)
        if host and host not in seen:
            out.append(host)
            seen.add(host)
    return out


class PrefsStore:
    def __init__(self, path: str) -> None:
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = {
            "bookmarks": list(DEFAULT_BOOKMARKS),
            "always_live": list(DEFAULT_ALWAYS_LIVE),
            "pinned_offline": [],
        }
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if not isinstance(loaded, dict):
                raise ValueError("prefs.json root must be a JSON object")
            if "bookmarks" in loaded:
                self._data["bookmarks"] = _sanitize_bookmark_list(loaded["bookmarks"], MAX_BOOKMARKS, 64)
            if "always_live" in loaded:
                self._data["always_live"] = _sanitize_domain_list(loaded["always_live"], MAX_ALWAYS_LIVE)
            if "pinned_offline" in loaded:
                self._data["pinned_offline"] = _sanitize_bookmark_list(
                    loaded["pinned_offline"], MAX_PINNED_OFFLINE, 64
                )
        except Exception as exc:
            logger.warning("Corrupt prefs file %s (%s); backing up and using defaults", self.path, exc)
            backup = f"{self.path}.corrupt"
            try:
                os.replace(self.path, backup)
            except OSError as bk_exc:
                logger.warning("Failed to back up corrupt prefs file %s: %s", self.path, bk_exc)

    def _save_locked(self) -> None:
        parent = os.path.dirname(os.path.abspath(self.path)) or "."
        fd, tmp = tempfile.mkstemp(prefix=".prefs_", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, indent=2, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass
            raise

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "bookmarks": [dict(b) for b in self._data["bookmarks"]],
                "always_live": list(self._data["always_live"]),
                "pinned_offline": [dict(p) for p in self._data.get("pinned_offline", [])],
                "path": self.path,
            }

    def toggle_pin_offline(self, url: str, title: str = "") -> Dict[str, Any]:
        u = _validate_http_url(url)
        if not u:
            raise ValueError("Only valid http/https URLs can be pinned offline")
        with self._lock:
            pins = self._data.setdefault("pinned_offline", [])
            if any(p.get("url") == u for p in pins):
                self._data["pinned_offline"] = [p for p in pins if p.get("url") != u]
                pinned = False
            else:
                if len(pins) >= MAX_PINNED_OFFLINE:
                    raise ValueError(f"Offline pin limit reached ({MAX_PINNED_OFFLINE})")
                pins.append({"url": u, "title": (str(title or u).strip() or u)[:64]})
                pinned = True
            self._save_locked()
            return {"pinned": pinned, "pinned_offline": [dict(p) for p in self._data["pinned_offline"]]}

    def merge_synced(self, incoming: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(incoming, dict):
            raise ValueError("Synced preferences payload must be a JSON object")
        with self._lock:
            if isinstance(incoming.get("bookmarks"), list):
                bms = self._data["bookmarks"]
                have = {b.get("url") for b in bms}
                for b in incoming["bookmarks"]:
                    if len(bms) >= MAX_BOOKMARKS:
                        break
                    if not isinstance(b, dict):
                        continue
                    u = _validate_http_url(b.get("url", ""))
                    if u and u not in have:
                        raw_title = b.get("title", u)
                        lbl = (raw_title if isinstance(raw_title, str) else u).strip()[:32] or u[:32]
                        bms.append({"title": lbl, "url": u})
                        have.add(u)
            if isinstance(incoming.get("always_live"), list):
                s = set(self._data["always_live"])
                for d in incoming["always_live"]:
                    if len(s) >= MAX_ALWAYS_LIVE:
                        break
                    if not isinstance(d, str):
                        continue
                    host = _normalize_domain(d)
                    if host:
                        s.add(host)
                self._data["always_live"] = sorted(s)[:MAX_ALWAYS_LIVE]
            if isinstance(incoming.get("pinned_offline"), list):
                pins = self._data.setdefault("pinned_offline", [])
                have_p = {p.get("url") for p in pins}
                for p in incoming["pinned_offline"]:
                    if len(pins) >= MAX_PINNED_OFFLINE:
                        break
                    if not isinstance(p, dict):
                        continue
                    u = _validate_http_url(p.get("url", ""))
                    if u and u not in have_p:
                        raw_title = p.get("title", u)
                        lbl = (raw_title if isinstance(raw_title, str) else u).strip()[:64] or u[:64]
                        pins.append({"url": u, "title": lbl})
                        have_p.add(u)
            self._save_locked()
            return self.get()

    def toggle_bookmark(self, url: str, title: str = "") -> Dict[str, Any]:
        u = _validate_http_url(url)
        if not u:
            raise ValueError("Only valid http/https URLs can be bookmarked")
        with self._lock:
            bms = self._data["bookmarks"]
            if any(b.get("url") == u for b in bms):
                self._data["bookmarks"] = [b for b in bms if b.get("url") != u]
                starred = False
            else:
                if len(bms) >= MAX_BOOKMARKS:
                    raise ValueError(f"Bookmark limit reached ({MAX_BOOKMARKS})")
                lbl = (str(title or "").strip() or urllib.parse.urlparse(u).hostname or u).strip()[:32]
                bms.append({"title": lbl, "url": u})
                starred = True
            self._save_locked()
            return {"starred": starred, "bookmarks": [dict(b) for b in self._data["bookmarks"]]}

    def toggle_always_live(self, domain_or_url: str) -> Dict[str, Any]:
        host = _normalize_domain(domain_or_url)
        with self._lock:
            lst = self._data["always_live"]
            if host in lst:
                lst.remove(host)
                enabled = False
            elif host:
                if len(lst) >= MAX_ALWAYS_LIVE:
                    raise ValueError(f"Always-live domain limit reached ({MAX_ALWAYS_LIVE})")
                lst.append(host)
                enabled = True
            else:
                enabled = False
            self._save_locked()
            return {"domain": host, "enabled": enabled, "always_live": list(lst)}

    def is_always_live(self, url: str) -> bool:
        try:
            host = (urllib.parse.urlparse(url).hostname or "").rstrip(".").lower()
        except ValueError:
            return False
        with self._lock:
            return host in self._data["always_live"]

    def import_chromium_bookmarks(self, custom_paths: List[str] | None = None, limit: int = 32) -> Dict[str, Any]:
        """
        Safely import non-encrypted bookmarks from Chrome / Edge JSON Bookmarks files.
        Never touches encrypted passwords or cookies.
        """
        paths = list(custom_paths or [])
        if not paths:
            local = os.environ.get("LOCALAPPDATA", "")
            home = os.path.expanduser("~")
            paths = [
                os.path.join(local, r"Google\Chrome\User Data\Default\Bookmarks"),
                os.path.join(local, r"Microsoft\Edge\User Data\Default\Bookmarks"),
                os.path.join(home, ".config/google-chrome/Default/Bookmarks"),
                os.path.join(home, ".config/chromium/Default/Bookmarks"),
                os.path.join(home, "Library/Application Support/Google/Chrome/Default/Bookmarks"),
            ]

        found_items: List[Dict[str, str]] = []
        sources: List[str] = []
        scanned = [0]

        def _walk(node: Any, depth: int = 0) -> None:
            if depth > MAX_IMPORT_DEPTH or scanned[0] >= MAX_IMPORT_SCAN or len(found_items) >= MAX_BOOKMARKS * 4:
                return
            if not isinstance(node, dict):
                return
            scanned[0] += 1
            if node.get("type") == "url" and isinstance(node.get("url"), str):
                u = _validate_http_url(node["url"])
                if u:
                    raw_name = node.get("name", u)
                    lbl = (raw_name if isinstance(raw_name, str) else u).strip()[:32] or u[:32]
                    found_items.append({"title": lbl, "url": u})
            children = node.get("children")
            if isinstance(children, list):
                for child in children:
                    _walk(child, depth + 1)

        for p in paths:
            if p and not os.path.islink(p) and os.path.isfile(p):
                try:
                    if os.path.getsize(p) > MAX_BOOKMARKS_FILE_BYTES:
                        logger.warning(
                            "Skipping oversized Chromium bookmarks file %s (>%d bytes)",
                            p,
                            MAX_BOOKMARKS_FILE_BYTES,
                        )
                        continue
                    with open(p, "r", encoding="utf-8", errors="replace") as fh:
                        raw_text = fh.read(MAX_BOOKMARKS_FILE_BYTES + 1)
                    if len(raw_text) > MAX_BOOKMARKS_FILE_BYTES:
                        logger.warning("Skipping oversized Chromium bookmarks file %s", p)
                        continue
                    tree = json.loads(raw_text)
                    if not isinstance(tree, dict):
                        continue
                    roots = tree.get("roots", {})
                    if isinstance(roots, dict):
                        for rnode in roots.values():
                            _walk(rnode, 0)
                    sources.append(os.path.basename(os.path.dirname(os.path.dirname(p))))
                except Exception as exc:
                    logger.warning("Failed to import Chromium bookmarks from %s: %s", p, exc)
                    continue

        added = 0
        with self._lock:
            existing = {b.get("url") for b in self._data["bookmarks"]}
            for item in found_items:
                if added >= limit or len(self._data["bookmarks"]) >= MAX_BOOKMARKS:
                    break
                if item["url"] not in existing:
                    self._data["bookmarks"].append(item)
                    existing.add(item["url"])
                    added += 1
            if added > 0:
                self._save_locked()
            return {
                "imported": added,
                "total": len(self._data["bookmarks"]),
                "sources": sources,
                "bookmarks": [dict(b) for b in self._data["bookmarks"]],
            }


def sanitize_profile_name(name: str) -> str:
    clean = "".join(c for c in (name or "default").lower() if c.isalnum() or c in ("-", "_"))
    clean = clean[:32] or "default"
    if clean in _WIN32_RESERVED_NAMES:
        clean = f"{clean}_profile"[:32]
    return clean
