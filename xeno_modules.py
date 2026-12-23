#!/usr/bin/env python3
"""
XENO-Browser v4.0 — Modular Extension / Plugin Engine.

Auto-discovers bundled Python modules from `modules/` and (opt-in only via
`XENO_ALLOW_USER_MODULES=1` or explicit `enable_user_modules=True`) user modules
from `%LOCALAPPDATA%/XENO-Browser/modules/`.
Each module exposes a `XENO_MODULE` dict and optional hooks:
  - on_url(url: str) -> str
  - on_document(doc: dict) -> dict
"""

from __future__ import annotations

import glob
import hashlib
import importlib.util
import logging
import os
import threading
import urllib.parse
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _is_http_url(url: str) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname)


class ModuleManager:
    def __init__(
        self,
        search_dirs: List[str],
        *,
        user_dirs: Optional[List[str]] = None,
        enable_user_modules: Optional[bool] = None,
    ) -> None:
        self.search_dirs = list(search_dirs)
        self.user_dirs = list(user_dirs or [])
        if enable_user_modules is None:
            self.enable_user_modules = os.environ.get("XENO_ALLOW_USER_MODULES") == "1"
        else:
            self.enable_user_modules = bool(enable_user_modules)
        self._lock = threading.Lock()
        self._modules: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def _scan_dir(
        self,
        directory: str,
        discovered: Dict[str, Dict[str, Any]],
        prev_snapshot: Dict[str, bool],
        *,
        is_user_dir: bool,
    ) -> None:
        if not directory or not os.path.isdir(directory):
            return
        real_dir = os.path.realpath(directory)
        dir_hash = hashlib.sha256(real_dir.encode("utf-8", errors="ignore")).hexdigest()[:8]
        for path in sorted(glob.glob(os.path.join(directory, "mod_*.py"))):
            if os.path.islink(path):
                logger.warning("Skipping symlinked module path: %s", path)
                continue
            real_path = os.path.realpath(path)
            if os.path.commonpath([real_dir, real_path]) != real_dir:
                logger.warning("Skipping module escaping directory %s: %s", directory, path)
                continue
            mod_name = os.path.splitext(os.path.basename(path))[0]
            fq_name = f"xeno_ext_{'usr' if is_user_dir else 'pkg'}_{dir_hash}_{mod_name}"
            try:
                spec = importlib.util.spec_from_file_location(fq_name, real_path)
                if spec is None or spec.loader is None:
                    continue
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                meta = getattr(mod, "XENO_MODULE", None)
                if not isinstance(meta, dict) or "id" not in meta:
                    continue
                mid = str(meta["id"])
                if is_user_dir and mid in discovered and not discovered[mid].get("is_user_dir"):
                    logger.warning("User module %s (%s) cannot override bundled module %s", path, mid, mid)
                    continue
                prev_enabled = prev_snapshot.get(mid, bool(meta.get("enabled", True)))
                discovered[mid] = {
                    "id": mid,
                    "name": str(meta.get("name", mid)),
                    "version": str(meta.get("version", "1.0")),
                    "description": str(meta.get("description", "")),
                    "enabled": prev_enabled,
                    "path": real_path,
                    "is_user_dir": is_user_dir,
                    "on_url": getattr(mod, "on_url", None),
                    "on_document": getattr(mod, "on_document", None),
                    "runs": 0,
                    "errors": 0,
                }
            except Exception as exc:
                logger.warning("Failed to load module %s: %s", path, exc)
                continue

    def reload(self) -> None:
        with self._lock:
            prev_snapshot = {mid: bool(m.get("enabled", True)) for mid, m in self._modules.items()}
        discovered: Dict[str, Dict[str, Any]] = {}
        for d in self.search_dirs:
            self._scan_dir(d, discovered, prev_snapshot, is_user_dir=False)
        if self.user_dirs:
            if not self.enable_user_modules:
                if any(d and os.path.isdir(d) and glob.glob(os.path.join(d, "mod_*.py")) for d in self.user_dirs):
                    logger.warning(
                        "Skipping non-bundled user modules in %s (set XENO_ALLOW_USER_MODULES=1 to opt in)",
                        self.user_dirs,
                    )
            else:
                logger.warning("Loading non-bundled arbitrary Python user modules from %s", self.user_dirs)
                for d in self.user_dirs:
                    self._scan_dir(d, discovered, prev_snapshot, is_user_dir=True)
        with self._lock:
            self._modules = discovered

    def _serialize_locked(self, m: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": m["id"],
            "name": m["name"],
            "version": m["version"],
            "description": m["description"],
            "enabled": m["enabled"],
            "runs": m["runs"],
            "errors": m["errors"],
            "hooks": [h for h in ("on_url", "on_document") if callable(m[h])],
        }

    def list_modules(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._serialize_locked(m) for m in self._modules.values()]

    def toggle(self, mod_id: str) -> Dict[str, Any]:
        with self._lock:
            m = self._modules.get(mod_id)
            if not m:
                raise KeyError(f"Unknown module: {mod_id}")
            m["enabled"] = not m["enabled"]
            return {
                "id": mod_id,
                "enabled": m["enabled"],
                "modules": [self._serialize_locked(x) for x in self._modules.values()],
            }

    def apply_url_hooks(self, url: str) -> str:
        cur = url
        with self._lock:
            mods = [(m["id"], m["on_url"]) for m in self._modules.values() if m["enabled"] and callable(m["on_url"])]
        for mid, hook in mods:
            try:
                nxt = hook(cur)
                if not isinstance(nxt, str) or not nxt:
                    continue
                if not _is_http_url(nxt):
                    logger.warning("Module %s returned non-http(s) URL %r; ignoring", mid, nxt)
                    with self._lock:
                        if mid in self._modules:
                            self._modules[mid]["errors"] += 1
                    continue
                if nxt != cur:
                    with self._lock:
                        if mid in self._modules:
                            self._modules[mid]["runs"] += 1
                    cur = nxt
            except Exception as exc:
                logger.warning("Module %s on_url hook failed: %s", mid, exc)
                with self._lock:
                    if mid in self._modules:
                        self._modules[mid]["errors"] += 1
        return cur

    def apply_document_hooks(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        cur = doc
        with self._lock:
            mods = [(m["id"], m["on_document"]) for m in self._modules.values() if m["enabled"] and callable(m["on_document"])]
        for mid, hook in mods:
            try:
                nxt = hook(cur)
                if isinstance(nxt, dict):
                    cur = nxt
                    with self._lock:
                        if mid in self._modules:
                            self._modules[mid]["runs"] += 1
            except Exception as exc:
                logger.warning("Module %s on_document hook failed: %s", mid, exc)
                with self._lock:
                    if mid in self._modules:
                        self._modules[mid]["errors"] += 1
        return cur
