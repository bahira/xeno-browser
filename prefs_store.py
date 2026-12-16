#!/usr/bin/env python3
"""
XENO-Browser v3.3 — Persistent User Preferences Store (Bookmarks + Always-Live Domains).
Saved atomically to %LOCALAPPDATA%/XENO-Browser/prefs.json (or custom path).
"""

from __future__ import annotations

import json
import os
import threading
import urllib.parse
from typing import Any, Dict, List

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


class PrefsStore:
    def __init__(self, path: str) -> None:
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = {
            "bookmarks": list(DEFAULT_BOOKMARKS),
            "always_live": list(DEFAULT_ALWAYS_LIVE),
        }
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded.get("bookmarks"), list):
                self._data["bookmarks"] = loaded["bookmarks"][:64]
            if isinstance(loaded.get("always_live"), list):
                self._data["always_live"] = [str(d).lower() for d in loaded["always_live"][:128]]
        except Exception:
            pass

    def _save_locked(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "bookmarks": list(self._data["bookmarks"]),
                "always_live": list(self._data["always_live"]),
                "path": self.path,
            }

    def toggle_bookmark(self, url: str, title: str = "") -> Dict[str, Any]:
        u = url.strip()
        with self._lock:
            bms = self._data["bookmarks"]
            existing = [b for b in bms if b.get("url") == u]
            if existing:
                self._data["bookmarks"] = [b for b in bms if b.get("url") != u]
                starred = False
            else:
                lbl = (title or urllib.parse.urlparse(u).hostname or u).strip()[:32]
                bms.append({"title": lbl, "url": u})
                starred = True
            self._save_locked()
            return {"starred": starred, "bookmarks": list(self._data["bookmarks"])}

    def toggle_always_live(self, domain_or_url: str) -> Dict[str, Any]:
        host = (urllib.parse.urlparse(domain_or_url).hostname or domain_or_url).strip().lower()
        with self._lock:
            lst = self._data["always_live"]
            if host in lst:
                lst.remove(host)
                enabled = False
            elif host:
                lst.append(host)
                enabled = True
            else:
                enabled = False
            self._save_locked()
            return {"domain": host, "enabled": enabled, "always_live": list(lst)}

    def is_always_live(self, url: str) -> bool:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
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

        def _walk(node: Any) -> None:
            if isinstance(node, dict):
                if node.get("type") == "url" and isinstance(node.get("url"), str):
                    u = node["url"].strip()
                    if u.startswith(("http://", "https://")):
                        found_items.append({
                            "title": str(node.get("name", u))[:32],
                            "url": u,
                        })
                for child in node.get("children", []) or []:
                    _walk(child)

        for p in paths:
            if p and os.path.isfile(p):
                try:
                    with open(p, "r", encoding="utf-8", errors="replace") as fh:
                        tree = json.load(fh)
                    roots = tree.get("roots", {})
                    for rnode in roots.values():
                        _walk(rnode)
                    sources.append(os.path.basename(os.path.dirname(os.path.dirname(p))))
                except Exception:
                    continue

        added = 0
        with self._lock:
            existing = {b.get("url") for b in self._data["bookmarks"]}
            for item in found_items:
                if added >= limit or len(self._data["bookmarks"]) >= 64:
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
                "bookmarks": list(self._data["bookmarks"]),
            }


def sanitize_profile_name(name: str) -> str:
    clean = "".join(c for c in (name or "default").lower() if c.isalnum() or c in ("-", "_"))
    return clean[:32] or "default"

