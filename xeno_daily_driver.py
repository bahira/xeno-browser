"""XENO-Browser daily-driver persistence: settings, history, permissions, downloads.

Dependency-free JSON storage under ``<profile_dir>/daily_driver`` with atomic
writes (tempfile + ``os.replace``).  Each ``DailyDriverStore`` instance is
guarded by an ``RLock`` and is safe to share between threads.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import urllib.parse
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    "search_engine": "https://www.google.com/search?q={q}",
    "home_page": "https://github.com/bahira/xeno",
    "download_dir": "",          # empty -> <profile_dir>/downloads
    "startup": "restore",        # "restore" | "home" | "ask"
    "password_autosave": True,
    "general_autofill": True,
    "zoom_default": 1.0,
    "ui_sounds": True,
    "phishing_shield": True,
}

HISTORY_LIMIT = 5000
HISTORY_DEDUPE_WINDOW = 60.0
DOWNLOAD_LIMIT = 500

_PERMISSION_DECISIONS = ("allow", "block")
_STARTUP_MODES = ("restore", "home", "ask")


def _validate_setting(key: str, value: Any) -> Any:
    """Normalize known setting keys to safe values; pass custom keys through."""
    if key == "startup":
        val = str(value or "").strip().lower()
        return val if val in _STARTUP_MODES else str(DEFAULT_SETTINGS["startup"])
    if key == "zoom_default":
        try:
            z = float(value)
        except (TypeError, ValueError):
            return float(DEFAULT_SETTINGS["zoom_default"])
        if z != z or z <= 0.0:  # NaN or non-positive
            return float(DEFAULT_SETTINGS["zoom_default"])
        return round(max(0.25, min(5.0, z)), 2)
    if key in ("password_autosave", "general_autofill", "ui_sounds", "phishing_shield"):
        return bool(value)
    if key == "search_engine":
        s = str(value or "").strip()
        return s if s and "{q}" in s else str(DEFAULT_SETTINGS["search_engine"])
    if key == "home_page":
        s = str(value or "").strip()
        return s if s.startswith(("http://", "https://")) else str(DEFAULT_SETTINGS["home_page"])
    if key == "download_dir":
        return str(value).strip() if isinstance(value, str) else ""
    return value


def default_download_dir(profile_dir: str) -> str:
    """Return the default download directory for a profile (caller creates it)."""
    return os.path.join(profile_dir, "downloads")


def _normalize_origin(origin: str) -> str:
    """Lowercase scheme+host, drop path/query/fragment/trailing slash."""
    raw = (origin or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urllib.parse.urlsplit(raw)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return ""
    if not host:
        return ""
    scheme = (parts.scheme or "https").lower()
    if (scheme == "https" and port == 443) or (scheme == "http" and port == 80):
        port = None
    netloc = host if port is None else f"{host}:{port}"
    return f"{scheme}://{netloc}"


normalize_origin = _normalize_origin


class DailyDriverStore:
    """Thread-safe JSON-backed store for daily-driver browser state."""

    def __init__(self, profile_dir: str) -> None:
        self.profile_dir = os.path.abspath(os.fspath(profile_dir))
        self.storage_dir = os.path.join(self.profile_dir, "daily_driver")
        os.makedirs(self.storage_dir, exist_ok=True)

        self._lock = threading.RLock()
        self._settings_path = os.path.join(self.storage_dir, "settings.json")
        self._history_path = os.path.join(self.storage_dir, "history.json")
        self._permissions_path = os.path.join(self.storage_dir, "permissions.json")
        self._downloads_path = os.path.join(self.storage_dir, "downloads.json")

        self._settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._history: list[dict[str, Any]] = []
        self._permissions: dict[str, dict[str, str]] = {}
        self._downloads: list[dict[str, Any]] = []
        self._load_all()

    # ------------------------------------------------------------------ storage

    def _load_json(self, path: str, fallback: Any) -> Any:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return fallback

    def _atomic_write(self, path: str, payload: Any, *, compact: bool = False, fsync: bool = True) -> None:
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=self.storage_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                if compact:
                    json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
                else:
                    json.dump(payload, fh, ensure_ascii=False, indent=1)
                fh.flush()
                if fsync:
                    os.fsync(fh.fileno())
            os.replace(tmp_path, path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def _load_all(self) -> None:
        loaded_settings = self._load_json(self._settings_path, {})
        if isinstance(loaded_settings, dict):
            for k, v in loaded_settings.items():
                self._settings[k] = _validate_setting(str(k), v)

        loaded_history = self._load_json(self._history_path, [])
        if isinstance(loaded_history, list):
            history: list[dict[str, Any]] = []
            for item in loaded_history:
                if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                    continue
                history.append({
                    "url": item["url"],
                    "title": str(item.get("title") or ""),
                    "ts": int(item.get("ts") or 0),
                })
            self._history = history[:HISTORY_LIMIT]

        loaded_permissions = self._load_json(self._permissions_path, {})
        if isinstance(loaded_permissions, dict):
            for origin, kinds in loaded_permissions.items():
                if not isinstance(kinds, dict):
                    continue
                key = _normalize_origin(str(origin))
                clean = {
                    str(kind).lower(): decision
                    for kind, decision in kinds.items()
                    if decision in _PERMISSION_DECISIONS
                }
                if key and clean:
                    self._permissions[key] = clean

        loaded_downloads = self._load_json(self._downloads_path, [])
        if isinstance(loaded_downloads, list):
            downloads: list[dict[str, Any]] = []
            for item in loaded_downloads:
                if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                    continue
                downloads.append({
                    "url": str(item.get("url") or ""),
                    "path": item["path"],
                    "state": str(item.get("state") or ""),
                    "ts": int(item.get("ts") or 0),
                    "bytes_total": int(item.get("bytes_total") or 0),
                    "bytes_received": int(item.get("bytes_received") or 0),
                })
            self._downloads = downloads[:DOWNLOAD_LIMIT]

    # ---------------------------------------------------------------- settings

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        clean_val = _validate_setting(key, value)
        with self._lock:
            self._settings[key] = clean_val
            self._atomic_write(self._settings_path, self._settings)

    def all_settings(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._settings)

    # ----------------------------------------------------------------- history

    def record_visit(self, url: str, title: str = "") -> None:
        clean_url = (url or "").strip()
        if not clean_url:
            return
        clean_title = (title or "").strip()
        now = int(time.time())
        with self._lock:
            if self._history:
                newest = self._history[0]
                if newest["url"] == clean_url and now - newest["ts"] <= HISTORY_DEDUPE_WINDOW:
                    if clean_title and newest["title"] != clean_title:
                        newest["title"] = clean_title
                        self._atomic_write(self._history_path, self._history, compact=True, fsync=False)
                    return
            self._history.insert(0, {"url": clean_url, "title": clean_title, "ts": now})
            del self._history[HISTORY_LIMIT:]
            self._atomic_write(self._history_path, self._history, compact=True, fsync=False)

    def list_history(self, limit: int = 500, query: str = "") -> list[dict[str, Any]]:
        needle = (query or "").strip().lower()
        with self._lock:
            items = self._history
            if needle:
                items = [
                    entry for entry in items
                    if needle in entry["url"].lower() or needle in entry["title"].lower()
                ]
            items = items[: max(0, int(limit))]
            return [dict(entry) for entry in items]

    def remove_history_entry(self, url: str, ts: int | None = None) -> int:
        clean_url = (url or "").strip()
        if not clean_url:
            return 0
        target_ts = None if ts is None else int(ts)
        with self._lock:
            before = len(self._history)
            self._history = [
                entry for entry in self._history
                if not (entry["url"] == clean_url and (target_ts is None or entry["ts"] == target_ts))
            ]
            removed = before - len(self._history)
            if removed > 0:
                self._atomic_write(self._history_path, self._history)
            return removed

    def clear_history(self) -> None:
        with self._lock:
            self._history = []
            self._atomic_write(self._history_path, self._history)

    # ------------------------------------------------------------- permissions

    def permission_for(self, origin: str, kind: str) -> str | None:
        origin_key = _normalize_origin(origin)
        kind_key = (kind or "").strip().lower()
        with self._lock:
            return self._permissions.get(origin_key, {}).get(kind_key)

    def set_permission(self, origin: str, kind: str, decision: str) -> None:
        if decision not in _PERMISSION_DECISIONS:
            raise ValueError(f"decision must be 'allow' or 'block', got {decision!r}")
        origin_key = _normalize_origin(origin)
        if not origin_key:
            raise ValueError("origin must be a non-empty URL or host")
        kind_key = (kind or "").strip().lower()
        if not kind_key:
            raise ValueError("kind must be non-empty")
        with self._lock:
            self._permissions.setdefault(origin_key, {})[kind_key] = decision
            self._atomic_write(self._permissions_path, self._permissions)

    def list_permissions(self) -> list[dict[str, str]]:
        with self._lock:
            out: list[dict[str, str]] = []
            for origin in sorted(self._permissions):
                kinds = self._permissions[origin]
                for kind in sorted(kinds):
                    out.append({"origin": origin, "kind": kind, "decision": kinds[kind]})
            return out

    def remove_permission(self, origin: str, kind: str) -> bool:
        origin_key = _normalize_origin(origin)
        kind_key = (kind or "").strip().lower()
        if not origin_key or not kind_key:
            return False
        with self._lock:
            kinds = self._permissions.get(origin_key)
            if not kinds or kind_key not in kinds:
                return False
            del kinds[kind_key]
            if not kinds:
                del self._permissions[origin_key]
            self._atomic_write(self._permissions_path, self._permissions)
            return True

    def clear_permissions(self) -> None:
        with self._lock:
            self._permissions = {}
            self._atomic_write(self._permissions_path, self._permissions)

    # ---------------------------------------------------------------- downloads

    def record_download(
        self,
        url: str,
        path: str,
        state: str,
        bytes_total: int = 0,
        bytes_received: int = 0,
    ) -> None:
        clean_path = (path or "").strip()
        if not clean_path:
            raise ValueError("path must be non-empty")
        entry = {
            "url": (url or "").strip(),
            "path": clean_path,
            "state": str(state),
            "ts": int(time.time()),
            "bytes_total": max(0, int(bytes_total or 0)),
            "bytes_received": max(0, int(bytes_received or 0)),
        }
        with self._lock:
            self._downloads = [item for item in self._downloads if item.get("path") != clean_path]
            self._downloads.insert(0, entry)
            del self._downloads[DOWNLOAD_LIMIT:]
            self._atomic_write(self._downloads_path, self._downloads, compact=True, fsync=False)

    def list_downloads(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            items = self._downloads[: max(0, int(limit))]
            return [dict(entry) for entry in items]

    def remove_download(self, path: str) -> bool:
        clean_path = (path or "").strip()
        if not clean_path:
            return False
        with self._lock:
            before = len(self._downloads)
            self._downloads = [item for item in self._downloads if item.get("path") != clean_path]
            removed = before - len(self._downloads)
            if removed > 0:
                self._atomic_write(self._downloads_path, self._downloads)
            return removed > 0

    def clear_downloads(self) -> None:
        with self._lock:
            self._downloads = []
            self._atomic_write(self._downloads_path, self._downloads)
