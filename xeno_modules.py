#!/usr/bin/env python3
"""
XENO-Browser v4.0 — Modular Extension / Plugin Engine.

Auto-discovers Python modules from `modules/` (and user `%LOCALAPPDATA%/XENO-Browser/modules/`).
Each module exposes a `XENO_MODULE` dict and optional hooks:
  - on_url(url: str) -> str
  - on_document(doc: dict) -> dict
Modules can be toggled ON/OFF live from the `🧩 Modules` tab or via POST /api/modules/toggle.
"""

from __future__ import annotations

import glob
import importlib.util
import os
import threading
from typing import Any, Dict, List


class ModuleManager:
    def __init__(self, search_dirs: List[str]) -> None:
        self.search_dirs = search_dirs
        self._lock = threading.Lock()
        self._modules: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        discovered: Dict[str, Dict[str, Any]] = {}
        for d in self.search_dirs:
            if not d or not os.path.isdir(d):
                continue
            for path in sorted(glob.glob(os.path.join(d, "mod_*.py"))):
                mod_name = os.path.splitext(os.path.basename(path))[0]
                try:
                    spec = importlib.util.spec_from_file_location(f"xeno_ext_{mod_name}", path)
                    if spec is None or spec.loader is None:
                        continue
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    meta = getattr(mod, "XENO_MODULE", None)
                    if not isinstance(meta, dict) or "id" not in meta:
                        continue
                    mid = str(meta["id"])
                    prev_enabled = self._modules.get(mid, {}).get("enabled", bool(meta.get("enabled", True)))
                    discovered[mid] = {
                        "id": mid,
                        "name": str(meta.get("name", mid)),
                        "version": str(meta.get("version", "1.0")),
                        "description": str(meta.get("description", "")),
                        "enabled": prev_enabled,
                        "path": path,
                        "on_url": getattr(mod, "on_url", None),
                        "on_document": getattr(mod, "on_document", None),
                        "runs": 0,
                    }
                except Exception:
                    continue
        with self._lock:
            self._modules = discovered

    def list_modules(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "id": m["id"],
                    "name": m["name"],
                    "version": m["version"],
                    "description": m["description"],
                    "enabled": m["enabled"],
                    "runs": m["runs"],
                    "hooks": [h for h in ("on_url", "on_document") if callable(m[h])],
                }
                for m in self._modules.values()
            ]

    def toggle(self, mod_id: str) -> Dict[str, Any]:
        with self._lock:
            m = self._modules.get(mod_id)
            if not m:
                raise KeyError(f"Unknown module: {mod_id}")
            m["enabled"] = not m["enabled"]
            return {"id": mod_id, "enabled": m["enabled"], "modules": [
                {"id": x["id"], "name": x["name"], "version": x["version"], "description": x["description"], "enabled": x["enabled"], "runs": x["runs"]}
                for x in self._modules.values()
            ]}

    def apply_url_hooks(self, url: str) -> str:
        cur = url
        with self._lock:
            mods = [m for m in self._modules.values() if m["enabled"] and callable(m["on_url"])]
        for m in mods:
            try:
                nxt = m["on_url"](cur)
                if isinstance(nxt, str) and nxt:
                    if nxt != cur:
                        m["runs"] += 1
                    cur = nxt
            except Exception:
                pass
        return cur

    def apply_document_hooks(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        cur = doc
        with self._lock:
            mods = [m for m in self._modules.values() if m["enabled"] and callable(m["on_document"])]
        for m in mods:
            try:
                nxt = m["on_document"](cur)
                if isinstance(nxt, dict):
                    cur = nxt
                    m["runs"] += 1
            except Exception:
                pass
        return cur
