"""XENO-Browser v8.0 Power Features — pure Python stdlib, typed, atomic JSON persistence.

Includes:
  - SearchBangsEngine (!gh, !w, !yt, !mdn, !so, !ddg, !g, !py, !rs, !npm, !cr, !arxiv, !maps)
  - ReadingListStore
  - BookmarkFolderTree (with migrate_flat_bookmarks)
  - SessionSnapshotStore
  - DomainNotesStore (per-origin Markdown scratchpad + global scratchpad)
  - Tab analysis helpers (duplicates, domain grouping, audio tabs, memory estimate)
  - Obsidian & Warm Brass standalone Speed Dial New Tab Page HTML (xeno://newtab)
  - Smart Force-Dark CSS & toggle JS
  - Pure-Python Byte-mode QR Code v1–v6 (ECC Level L) SVG generator
  - Safe bounded RSS 2.0 / Atom 1.0 parser (rejects DOCTYPE / ENTITY)
  - Safe dark-themed JSON / Markdown HTML viewer
  - Site Info summary builder & SHORTCUTS_CATALOG
"""

from __future__ import annotations

import copy
import html
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CTRL_ALL_RE = re.compile(r"[\x00-\x1f\x7f]")
_XXE_FORBIDDEN_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)
_MAX_FEED_BYTES = 2 * 1024 * 1024


def _atomic_write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_pf_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _read_json(path: str) -> Any:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _normalize_http_url(url: str, *, allow_xeno: bool = False) -> str:
    raw = str(url or "").strip()
    if not raw or _CTRL_ALL_RE.search(raw):
        raise ValueError("Invalid URL")
    parsed = urllib.parse.urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    allowed = ("http", "https", "xeno") if allow_xeno else ("http", "https")
    if scheme not in allowed:
        raise ValueError(f"Unsupported URL scheme: {scheme!r}")
    if scheme != "xeno" and not parsed.hostname:
        raise ValueError("URL must include a hostname")
    return raw


def _safe_href(url: str) -> str:
    raw = str(url or "").strip()
    if not raw or _CTRL_ALL_RE.search(raw):
        return "#"
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return "#"
    if (parsed.scheme or "").lower() in ("http", "https", "xeno"):
        return raw
    return "#"


def _normalize_domain_key(origin_or_host: str) -> str:
    raw = str(origin_or_host or "").strip()
    if not raw or _CTRL_ALL_RE.search(raw):
        raise ValueError("Invalid origin or host")
    if "://" in raw:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower().rstrip(".")
    else:
        cand = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        parsed = urllib.parse.urlparse(f"http://{cand}")
        host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError("Origin or host must be non-empty")
    return host


def _canonical_url_no_fragment(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        split = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw
    scheme = split.scheme.lower()
    host = (split.hostname or "").lower().rstrip(".")
    port = split.port
    default_port = 80 if scheme == "http" else (443 if scheme == "https" else None)
    if host:
        fmt_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
        netloc = f"{fmt_host}:{port}" if (port is not None and port != default_port) else fmt_host
    else:
        netloc = split.netloc
    path = split.path or "/"
    return urllib.parse.urlunsplit((scheme, netloc, path, split.query, ""))


# ---------------------------------------------------------------------------
# 1. Search Bangs Engine
# ---------------------------------------------------------------------------

DEFAULT_BANGS: Dict[str, str] = {
    "!gh": "https://github.com/search?q={query}",
    "!w": "https://en.wikipedia.org/wiki/Special:Search?search={query}",
    "!yt": "https://www.youtube.com/results?search_query={query}",
    "!mdn": "https://developer.mozilla.org/en-US/search?q={query}",
    "!so": "https://stackoverflow.com/search?q={query}",
    "!ddg": "https://duckduckgo.com/?q={query}",
    "!g": "https://www.google.com/search?q={query}",
    "!py": "https://docs.python.org/3/search.html?q={query}",
    "!rs": "https://doc.rust-lang.org/std/?search={query}",
    "!npm": "https://www.npmjs.com/search?q={query}",
    "!cr": "https://crates.io/search?q={query}",
    "!arxiv": "https://arxiv.org/search/?query={query}&searchtype=all",
    "!maps": "https://www.openstreetmap.org/search?query={query}",
}


class SearchBangsEngine:
    """Resolve DuckDuckGo-style ``!bang`` queries with custom user bangs & JSON persistence."""

    def __init__(
        self,
        *,
        custom_bangs: Optional[Mapping[str, str]] = None,
        storage_path: Optional[str] = None,
    ) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._custom: Dict[str, str] = {}
        if custom_bangs:
            for k, v in custom_bangs.items():
                self.add_bang(k, v, _persist=False)
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load(self._storage_path)

    @staticmethod
    def _norm_trigger(trigger: str) -> str:
        t = str(trigger or "").strip().lower()
        if not t:
            raise ValueError("Bang trigger must be non-empty")
        if not t.startswith("!"):
            t = "!" + t
        if not re.match(r"^![a-z0-9_-]{1,24}$", t):
            raise ValueError(f"Invalid bang trigger: {trigger!r}")
        return t

    @staticmethod
    def _validate_template(url_template: str) -> str:
        tmpl = str(url_template or "").strip()
        if not tmpl or _CTRL_ALL_RE.search(tmpl):
            raise ValueError("Invalid bang URL template")
        if "{query}" not in tmpl and "{q}" not in tmpl:
            raise ValueError("Bang URL template must contain {query} or {q} placeholder")
        probe = tmpl.replace("{query}", "test").replace("{q}", "test")
        _normalize_http_url(probe)
        return tmpl

    def add_bang(self, trigger: str, url_template: str, *, _persist: bool = True) -> str:
        key = self._norm_trigger(trigger)
        tmpl = self._validate_template(url_template)
        self._custom[key] = tmpl
        if _persist and self._storage_path:
            self.save()
        return key

    def remove_bang(self, trigger: str) -> bool:
        key = self._norm_trigger(trigger)
        if key not in self._custom:
            return False
        del self._custom[key]
        if self._storage_path:
            self.save()
        return True

    def list_bangs(self) -> Dict[str, str]:
        merged = dict(DEFAULT_BANGS)
        merged.update(self._custom)
        return merged

    def resolve_bang(self, query: str) -> Optional[str]:
        raw = str(query or "").strip()
        if not raw or "!" not in raw:
            return None
        tokens = raw.split()
        if not tokens:
            return None
        bangs = self.list_bangs()
        trigger = ""
        search_terms = ""
        if tokens[0].lower() in bangs:
            trigger = tokens[0].lower()
            search_terms = " ".join(tokens[1:]).strip()
        elif len(tokens) >= 2 and tokens[-1].lower() in bangs:
            trigger = tokens[-1].lower()
            search_terms = " ".join(tokens[:-1]).strip()
        else:
            return None
        tmpl = bangs[trigger]
        encoded = urllib.parse.quote_plus(search_terms)
        return tmpl.replace("{query}", encoded).replace("{q}", encoded)

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for SearchBangsEngine.save()")
        _atomic_write_json(target, {"version": 1, "custom_bangs": dict(self._custom)})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json(target) if target else None
        if not isinstance(doc, dict):
            return
        raw = doc.get("custom_bangs", {})
        if isinstance(raw, dict):
            loaded: Dict[str, str] = {}
            for k, v in raw.items():
                try:
                    loaded[self._norm_trigger(str(k))] = self._validate_template(str(v))
                except ValueError:
                    continue
            self._custom = loaded


# ---------------------------------------------------------------------------
# 2. Reading List Store
# ---------------------------------------------------------------------------


class ReadingListStore:
    """Atomic-JSON-persisted read-later article queue."""

    def __init__(self, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._articles: List[Dict[str, Any]] = []
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load(self._storage_path)

    def add(
        self,
        url: str,
        title: str = "",
        excerpt: str = "",
        tags: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        clean_url = _normalize_http_url(url)
        clean_tags = sorted({str(t).strip().lower() for t in (tags or ()) if str(t).strip()})
        for existing in self._articles:
            if existing.get("url") == clean_url:
                if title:
                    existing["title"] = str(title).strip()
                if excerpt:
                    existing["excerpt"] = str(excerpt).strip()
                if tags is not None:
                    existing["tags"] = clean_tags
                if self._storage_path:
                    self.save()
                return copy.deepcopy(existing)

        item: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "url": clean_url,
            "title": str(title or clean_url).strip(),
            "excerpt": str(excerpt or "").strip(),
            "tags": clean_tags,
            "read": False,
            "created_at": time.time(),
        }
        self._articles.append(item)
        if self._storage_path:
            self.save()
        return copy.deepcopy(item)

    def list_articles(
        self,
        *,
        unread_only: bool = False,
        tag: Optional[str] = None,
        query: str = "",
    ) -> List[Dict[str, Any]]:
        q = str(query or "").strip().lower()
        t_filter = str(tag or "").strip().lower()
        out: List[Dict[str, Any]] = []
        for item in self._articles:
            if unread_only and item.get("read"):
                continue
            if t_filter and t_filter not in item.get("tags", []):
                continue
            if q:
                hay = f"{item.get('title', '')} {item.get('url', '')} {item.get('excerpt', '')}".lower()
                if q not in hay:
                    continue
            out.append(copy.deepcopy(item))
        out.sort(key=lambda r: float(r.get("created_at", 0.0)), reverse=True)
        return out

    def mark_read(self, article_id_or_url: str, read: bool = True) -> bool:
        target = str(article_id_or_url or "").strip()
        for item in self._articles:
            if item.get("id") == target or item.get("url") == target:
                item["read"] = bool(read)
                if self._storage_path:
                    self.save()
                return True
        return False

    def delete(self, article_id_or_url: str) -> bool:
        target = str(article_id_or_url or "").strip()
        before = len(self._articles)
        self._articles = [
            a for a in self._articles if a.get("id") != target and a.get("url") != target
        ]
        changed = len(self._articles) != before
        if changed and self._storage_path:
            self.save()
        return changed

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for ReadingListStore.save()")
        _atomic_write_json(target, {"version": 1, "articles": self._articles})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json(target) if target else None
        if not isinstance(doc, dict):
            return
        raw = doc.get("articles", [])
        if isinstance(raw, list):
            self._articles = [a for a in raw if isinstance(a, dict) and a.get("url")]


# ---------------------------------------------------------------------------
# 3. Bookmark Folder Tree
# ---------------------------------------------------------------------------


class BookmarkFolderTree:
    """Hierarchical folder + bookmark tree with cycle-safe moves & flat migration."""

    ROOT_ID = "root"

    def __init__(self, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._folders: Dict[str, Dict[str, Any]] = {
            self.ROOT_ID: {"id": self.ROOT_ID, "name": "Bookmarks", "parent_id": None}
        }
        self._bookmarks: Dict[str, Dict[str, Any]] = {}
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load(self._storage_path)

    def add_folder(self, name: str, parent_id: str = ROOT_ID) -> Dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Folder name must be non-empty")
        if parent_id not in self._folders:
            raise ValueError(f"Parent folder does not exist: {parent_id!r}")
        fid = uuid.uuid4().hex
        folder = {"id": fid, "name": clean_name, "parent_id": parent_id}
        self._folders[fid] = folder
        if self._storage_path:
            self.save()
        return dict(folder)

    def add_bookmark(self, url: str, title: str = "", folder_id: str = ROOT_ID) -> Dict[str, Any]:
        clean_url = _normalize_http_url(url, allow_xeno=True)
        if folder_id not in self._folders:
            raise ValueError(f"Target folder does not exist: {folder_id!r}")
        bid = uuid.uuid4().hex
        bm: Dict[str, Any] = {
            "id": bid,
            "url": clean_url,
            "title": str(title or clean_url).strip(),
            "folder_id": folder_id,
            "created_at": time.time(),
        }
        self._bookmarks[bid] = bm
        if self._storage_path:
            self.save()
        return dict(bm)

    def move_bookmark(self, bookmark_id: str, target_folder_id: str) -> bool:
        bm = self._bookmarks.get(bookmark_id)
        if bm is None or target_folder_id not in self._folders:
            return False
        bm["folder_id"] = target_folder_id
        if self._storage_path:
            self.save()
        return True

    def _is_descendant(self, candidate_id: str, ancestor_id: str) -> bool:
        cur: Optional[str] = candidate_id
        visited: set[str] = set()
        while cur is not None and cur not in visited:
            if cur == ancestor_id:
                return True
            visited.add(cur)
            node = self._folders.get(cur)
            cur = node.get("parent_id") if node else None
        return False

    def move_folder(self, folder_id: str, target_parent_id: str) -> bool:
        if folder_id == self.ROOT_ID or folder_id not in self._folders:
            return False
        if target_parent_id not in self._folders:
            return False
        if self._is_descendant(target_parent_id, folder_id):
            raise ValueError("Cannot move a folder into itself or one of its descendants")
        self._folders[folder_id]["parent_id"] = target_parent_id
        if self._storage_path:
            self.save()
        return True

    def delete_bookmark(self, bookmark_id: str) -> bool:
        if bookmark_id not in self._bookmarks:
            return False
        del self._bookmarks[bookmark_id]
        if self._storage_path:
            self.save()
        return True

    def delete_folder(self, folder_id: str, *, recursive: bool = True) -> bool:
        if folder_id == self.ROOT_ID or folder_id not in self._folders:
            return False
        to_remove = {folder_id}
        if recursive:
            changed = True
            while changed:
                changed = False
                for fid, fdata in self._folders.items():
                    if fid not in to_remove and fdata.get("parent_id") in to_remove:
                        to_remove.add(fid)
                        changed = True
            self._bookmarks = {
                bid: bm for bid, bm in self._bookmarks.items() if bm.get("folder_id") not in to_remove
            }
        else:
            parent_id = self._folders[folder_id].get("parent_id") or self.ROOT_ID
            for fdata in self._folders.values():
                if fdata.get("parent_id") == folder_id:
                    fdata["parent_id"] = parent_id
            for bm in self._bookmarks.values():
                if bm.get("folder_id") == folder_id:
                    bm["folder_id"] = parent_id
        for fid in to_remove:
            self._folders.pop(fid, None)
        if self._storage_path:
            self.save()
        return True

    def search(self, query: str) -> List[Dict[str, Any]]:
        q = str(query or "").strip().lower()
        out: List[Dict[str, Any]] = []
        for bm in self._bookmarks.values():
            if not q or q in bm.get("title", "").lower() or q in bm.get("url", "").lower():
                out.append(dict(bm))
        out.sort(key=lambda r: float(r.get("created_at", 0.0)), reverse=True)
        return out

    def get_tree(self, folder_id: str = ROOT_ID) -> Dict[str, Any]:
        node = self._folders.get(folder_id)
        if node is None:
            raise ValueError(f"Unknown folder: {folder_id!r}")
        children = [
            self.get_tree(fid)
            for fid, fdata in self._folders.items()
            if fdata.get("parent_id") == folder_id
        ]
        bookmarks = [
            dict(bm) for bm in self._bookmarks.values() if bm.get("folder_id") == folder_id
        ]
        return {
            "id": node["id"],
            "name": node["name"],
            "folders": children,
            "bookmarks": bookmarks,
        }

    def migrate_flat_bookmarks(
        self,
        items: Sequence[Mapping[str, Any]],
        *,
        default_folder_name: str = "Imported",
    ) -> int:
        existing_urls = {bm.get("url") for bm in self._bookmarks.values()}
        folder_by_name: Dict[str, str] = {
            f["name"].lower(): fid
            for fid, f in self._folders.items()
            if f.get("parent_id") == self.ROOT_ID
        }
        migrated = 0
        for item in items:
            raw_url = str(item.get("url") or "").strip()
            if not raw_url:
                continue
            try:
                clean_url = _normalize_http_url(raw_url, allow_xeno=True)
            except ValueError:
                continue
            if clean_url in existing_urls:
                continue
            fname = str(item.get("folder") or default_folder_name or "Imported").strip()
            if not fname:
                fid = self.ROOT_ID
            else:
                key = fname.lower()
                if key not in folder_by_name:
                    created = self.add_folder(fname, parent_id=self.ROOT_ID)
                    folder_by_name[key] = created["id"]
                fid = folder_by_name[key]
            title = str(item.get("title") or clean_url).strip()
            self.add_bookmark(clean_url, title=title, folder_id=fid)
            existing_urls.add(clean_url)
            migrated += 1
        return migrated

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for BookmarkFolderTree.save()")
        _atomic_write_json(
            target,
            {
                "version": 1,
                "folders": list(self._folders.values()),
                "bookmarks": list(self._bookmarks.values()),
            },
        )

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json(target) if target else None
        if not isinstance(doc, dict):
            return
        folders_raw = doc.get("folders", [])
        if isinstance(folders_raw, list):
            folders: Dict[str, Dict[str, Any]] = {
                self.ROOT_ID: {"id": self.ROOT_ID, "name": "Bookmarks", "parent_id": None}
            }
            for f in folders_raw:
                if isinstance(f, dict) and f.get("id") and f.get("id") != self.ROOT_ID:
                    fid = str(f["id"])
                    folders[fid] = {
                        "id": fid,
                        "name": str(f.get("name") or "Folder"),
                        "parent_id": str(f.get("parent_id") or self.ROOT_ID),
                    }
            self._folders = folders
        bookmarks_raw = doc.get("bookmarks", [])
        if isinstance(bookmarks_raw, list):
            bms: Dict[str, Dict[str, Any]] = {}
            for b in bookmarks_raw:
                if isinstance(b, dict) and b.get("id") and b.get("url"):
                    bid = str(b["id"])
                    fid = str(b.get("folder_id") or self.ROOT_ID)
                    if fid not in self._folders:
                        fid = self.ROOT_ID
                    bms[bid] = {
                        "id": bid,
                        "url": str(b["url"]),
                        "title": str(b.get("title") or b["url"]),
                        "folder_id": fid,
                        "created_at": float(b.get("created_at") or 0.0),
                    }
            self._bookmarks = bms


# ---------------------------------------------------------------------------
# 4. Session Snapshot Store
# ---------------------------------------------------------------------------


class SessionSnapshotStore:
    """Save, list, restore, and delete named workspace tab collections."""

    def __init__(self, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._snapshots: List[Dict[str, Any]] = []
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load(self._storage_path)

    def save_snapshot(
        self,
        name: str,
        tabs: Sequence[Mapping[str, Any]],
        workspace: str = "default",
    ) -> Dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Snapshot name must be non-empty")
        clean_ws = str(workspace or "default").strip() or "default"
        clean_tabs = [
            {
                "url": str(t.get("url") or ""),
                "title": str(t.get("title") or ""),
                "pinned": bool(t.get("pinned", False)),
            }
            for t in tabs
            if isinstance(t, Mapping) and str(t.get("url") or "").strip()
        ]
        snap: Dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "name": clean_name,
            "workspace": clean_ws,
            "tabs": clean_tabs,
            "created_at": time.time(),
        }
        self._snapshots.append(snap)
        if self._storage_path:
            self.save()
        return copy.deepcopy(snap)

    def list_snapshots(self, workspace: Optional[str] = None) -> List[Dict[str, Any]]:
        ws_filter = str(workspace).strip() if workspace is not None else None
        out = [
            copy.deepcopy(s)
            for s in self._snapshots
            if ws_filter is None or s.get("workspace") == ws_filter
        ]
        out.sort(key=lambda r: float(r.get("created_at", 0.0)), reverse=True)
        return out

    def restore_snapshot(self, snapshot_id_or_name: str) -> Optional[Dict[str, Any]]:
        target = str(snapshot_id_or_name or "").strip()
        for snap in reversed(self._snapshots):
            if snap.get("id") == target or snap.get("name") == target:
                return copy.deepcopy(snap)
        return None

    def delete_snapshot(self, snapshot_id_or_name: str) -> bool:
        target = str(snapshot_id_or_name or "").strip()
        before = len(self._snapshots)
        self._snapshots = [
            s for s in self._snapshots if s.get("id") != target and s.get("name") != target
        ]
        changed = len(self._snapshots) != before
        if changed and self._storage_path:
            self.save()
        return changed

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for SessionSnapshotStore.save()")
        _atomic_write_json(target, {"version": 1, "snapshots": self._snapshots})

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json(target) if target else None
        if not isinstance(doc, dict):
            return
        raw = doc.get("snapshots", [])
        if isinstance(raw, list):
            self._snapshots = [s for s in raw if isinstance(s, dict) and s.get("name")]


# ---------------------------------------------------------------------------
# 5. Domain Notes Store
# ---------------------------------------------------------------------------


class DomainNotesStore:
    """Persistent Markdown scratchpad per normalized host plus a global scratchpad."""

    GLOBAL_KEY = "__global__"

    def __init__(self, storage_path: Optional[str] = None) -> None:
        self._storage_path = os.path.abspath(storage_path) if storage_path else None
        self._notes: Dict[str, Dict[str, Any]] = {}
        self._global_note: Dict[str, Any] = {"content": "", "updated_at": 0.0}
        if self._storage_path and os.path.isfile(self._storage_path):
            self.load(self._storage_path)

    def set_note(self, origin_or_host: str, markdown: str) -> Dict[str, Any]:
        host = _normalize_domain_key(origin_or_host)
        rec = {"host": host, "content": str(markdown or ""), "updated_at": time.time()}
        self._notes[host] = rec
        if self._storage_path:
            self.save()
        return dict(rec)

    def get_note(self, origin_or_host: str) -> str:
        try:
            host = _normalize_domain_key(origin_or_host)
        except ValueError:
            return ""
        rec = self._notes.get(host)
        return str(rec.get("content", "")) if rec else ""

    def delete_note(self, origin_or_host: str) -> bool:
        try:
            host = _normalize_domain_key(origin_or_host)
        except ValueError:
            return False
        if host not in self._notes:
            return False
        del self._notes[host]
        if self._storage_path:
            self.save()
        return True

    def list_notes(self) -> List[Dict[str, Any]]:
        out = [dict(rec) for rec in self._notes.values()]
        out.sort(key=lambda r: float(r.get("updated_at", 0.0)), reverse=True)
        return out

    def set_global_note(self, markdown: str) -> Dict[str, Any]:
        self._global_note = {"content": str(markdown or ""), "updated_at": time.time()}
        if self._storage_path:
            self.save()
        return dict(self._global_note)

    def get_global_note(self) -> str:
        return str(self._global_note.get("content", ""))

    def save(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        if not target:
            raise ValueError("No storage_path configured for DomainNotesStore.save()")
        _atomic_write_json(
            target,
            {
                "version": 1,
                "global": self._global_note,
                "notes": self._notes,
            },
        )

    def load(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._storage_path
        doc = _read_json(target) if target else None
        if not isinstance(doc, dict):
            return
        glob = doc.get("global")
        if isinstance(glob, dict):
            self._global_note = {
                "content": str(glob.get("content", "")),
                "updated_at": float(glob.get("updated_at", 0.0)),
            }
        raw_notes = doc.get("notes")
        if isinstance(raw_notes, dict):
            loaded: Dict[str, Dict[str, Any]] = {}
            for k, v in raw_notes.items():
                if isinstance(v, dict):
                    loaded[str(k)] = {
                        "host": str(v.get("host") or k),
                        "content": str(v.get("content", "")),
                        "updated_at": float(v.get("updated_at", 0.0)),
                    }
            self._notes = loaded


# ---------------------------------------------------------------------------
# 6. Tab Analysis Helpers
# ---------------------------------------------------------------------------


def find_duplicate_tabs(tabs: Sequence[Mapping[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Return groups of tabs sharing the same canonical URL (fragment ignored)."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for tab in tabs:
        url = str(tab.get("url") or "")
        key = _canonical_url_no_fragment(url)
        if not key:
            continue
        groups.setdefault(key, []).append(dict(tab))
    return [g for g in groups.values() if len(g) >= 2]


def group_tabs_by_domain(tabs: Sequence[Mapping[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Group tabs by normalized hostname (or scheme bucket for internal pages)."""
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for tab in tabs:
        raw_url = str(tab.get("url") or "").strip()
        bucket = "other"
        if raw_url:
            try:
                parsed = urllib.parse.urlparse(raw_url)
                scheme = parsed.scheme.lower()
                host = (parsed.hostname or "").lower().rstrip(".")
                if scheme in ("xeno", "about", "chrome", "edge"):
                    bucket = "internal"
                elif host:
                    bucket = host
            except ValueError:
                bucket = "other"
        grouped.setdefault(bucket, []).append(dict(tab))
    return grouped


def list_audio_tabs(tabs: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Return tabs currently marked as playing audio."""
    return [
        dict(tab)
        for tab in tabs
        if bool(tab.get("audible") or tab.get("playing_audio") or tab.get("has_audio"))
    ]


def estimate_tab_memory_mb(tabs: Sequence[Mapping[str, Any]]) -> float:
    """Estimate combined memory usage in MB for a sequence of tabs."""
    total = 0.0
    for tab in tabs:
        explicit = tab.get("memory_mb")
        if isinstance(explicit, (int, float)) and not isinstance(explicit, bool) and explicit >= 0:
            total += float(explicit)
            continue
        if tab.get("discarded") or tab.get("suspended"):
            total += 8.0
        elif tab.get("audible") or tab.get("playing_audio") or tab.get("has_audio"):
            total += 240.0
        else:
            total += 120.0
    return round(total, 1)


# ---------------------------------------------------------------------------
# 7. Obsidian & Warm Brass Speed Dial New Tab Page (xeno://newtab)
# ---------------------------------------------------------------------------


def build_speed_dial_ntp_html(
    tiles: Sequence[Mapping[str, Any]],
    stats: Optional[Mapping[str, Any]] = None,
    recent_tabs: Optional[Sequence[Mapping[str, Any]]] = None,
    theme: str = "obsidian",
) -> str:
    """Build a standalone zero-external-resource Obsidian & Warm Brass NTP HTML page."""
    theme_name = str(theme or "obsidian").strip().lower()
    if theme_name not in ("obsidian", "light", "slate"):
        theme_name = "obsidian"

    if theme_name == "light":
        bg, surface, border, fg, muted, accent = (
            "#f5f2ec",
            "#ffffff",
            "#ddd4c4",
            "#1c1914",
            "#6b6254",
            "#b47d2b",
        )
    elif theme_name == "slate":
        bg, surface, border, fg, muted, accent = (
            "#10141c",
            "#181f2b",
            "#273142",
            "#eef2f7",
            "#9aa6b8",
            "#d4a359",
        )
    else:
        bg, surface, border, fg, muted, accent = (
            "#0b0c0f",
            "#14161c",
            "#262933",
            "#f2ede4",
            "#9a958b",
            "#d4a359",
        )

    tile_cards: List[str] = []
    for tile in tiles:
        title = html.escape(str(tile.get("title") or tile.get("url") or "Shortcut"), quote=True)
        href = html.escape(_safe_href(str(tile.get("url") or "")), quote=True)
        badge = html.escape(str(tile.get("badge") or str(tile.get("title") or "X")[:1]).upper()[:2], quote=True)
        tile_cards.append(
            f'<a class="tile" href="{href}">'
            f'<span class="tile-badge">{badge}</span>'
            f'<span class="tile-title">{title}</span>'
            f"</a>"
        )
    tiles_html = "\n".join(tile_cards) if tile_cards else '<div class="empty">No pinned tiles yet.</div>'

    stat_items: List[str] = []
    if stats:
        for label, value in stats.items():
            stat_items.append(
                f'<div class="stat"><div class="stat-val">{html.escape(str(value), quote=True)}</div>'
                f'<div class="stat-lbl">{html.escape(str(label), quote=True)}</div></div>'
            )
    stats_html = "\n".join(stat_items)

    recent_items: List[str] = []
    for rt in (recent_tabs or ()):
        rtitle = html.escape(str(rt.get("title") or rt.get("url") or "Untitled"), quote=True)
        rhref = html.escape(_safe_href(str(rt.get("url") or "")), quote=True)
        recent_items.append(f'<li><a href="{rhref}">{rtitle}</a></li>')
    recent_html = (
        f'<section class="recent"><h2>Recent Tabs</h2><ul>{"".join(recent_items)}</ul></section>'
        if recent_items
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="{html.escape(theme_name, quote=True)}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:;">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>XENO — New Tab</title>
<style>
  :root {{
    --bg: {bg}; --surface: {surface}; --border: {border};
    --fg: {fg}; --muted: {muted}; --accent: {accent};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; padding: 48px 24px;
    background: var(--bg); color: var(--fg);
    font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  }}
  main {{ max-width: 920px; margin: 0 auto; }}
  header {{ display: flex; align-items: baseline; justify-content: space-between; margin-bottom: 28px; }}
  h1 {{ margin: 0; font-size: 26px; letter-spacing: 0.08em; color: var(--accent); }}
  .subtitle {{ color: var(--muted); font-size: 13px; }}
  .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin-bottom: 28px; }}
  .stat {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }}
  .stat-val {{ font-size: 22px; font-weight: 600; color: var(--accent); }}
  .stat-lbl {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 14px; }}
  .tile {{
    display: flex; flex-direction: column; align-items: center; gap: 10px;
    padding: 18px 12px; border-radius: 14px; text-decoration: none;
    background: var(--surface); border: 1px solid var(--border); color: var(--fg);
    transition: border-color 140ms ease, transform 140ms ease;
  }}
  .tile:hover {{ border-color: var(--accent); transform: translateY(-2px); }}
  .tile-badge {{
    width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center;
    background: rgba(212, 163, 89, 0.14); color: var(--accent); font-weight: 700;
  }}
  .tile-title {{ font-size: 13px; text-align: center; word-break: break-word; }}
  .recent {{ margin-top: 32px; background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; }}
  .recent h2 {{ margin: 0 0 12px; font-size: 14px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
  .recent ul {{ margin: 0; padding-left: 18px; }}
  .recent li {{ margin: 6px 0; }}
  .recent a {{ color: var(--fg); text-decoration: none; }}
  .recent a:hover {{ color: var(--accent); }}
  .empty {{ color: var(--muted); font-size: 14px; }}
</style>
</head>
<body>
<main>
  <header>
    <h1>XENO</h1>
    <span class="subtitle">Obsidian &amp; Warm Brass · xeno://newtab</span>
  </header>
  {f'<section class="stats">{stats_html}</section>' if stats_html else ''}
  <section class="grid">{tiles_html}</section>
  {recent_html}
</main>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 8. Smart Force-Dark CSS & JS Toggle
# ---------------------------------------------------------------------------


def build_force_dark_css() -> str:
    """Return smart Obsidian dark-reader CSS preserving images, video, canvas & SVG."""
    return (
        "html { background: #0b0c0f !important; filter: invert(0.92) hue-rotate(180deg) !important; }\n"
        "img, video, canvas, svg, picture, iframe, [style*=\"background-image\"] "
        "{ filter: invert(1) hue-rotate(180deg) !important; }\n"
    )


def build_force_dark_toggle_js(enabled: bool) -> str:
    """Return self-contained JS that installs or removes the XENO Force-Dark stylesheet."""
    css_json = json.dumps(build_force_dark_css()).replace("<", "\\u003c")
    if enabled:
        return (
            "(() => {"
            " const id = 'xeno-force-dark';"
            " let el = document.getElementById(id);"
            " if (!el) { el = document.createElement('style'); el.id = id;"
            " (document.head || document.documentElement).appendChild(el); }"
            f" el.textContent = {css_json};"
            " return true;"
            "})()"
        )
    return (
        "(() => {"
        " const el = document.getElementById('xeno-force-dark');"
        " if (el && el.parentNode) el.parentNode.removeChild(el);"
        " return false;"
        "})()"
    )


# ---------------------------------------------------------------------------
# 9. Pure-Python Byte-Mode QR Code v1–v6 (ECC Level L) -> SVG
# ---------------------------------------------------------------------------

# (total_data_codewords, ec_per_block, num_blocks, remainder_bits, alignment_centers)
_QR_SPECS: Dict[int, Tuple[int, int, int, int, Tuple[int, ...]]] = {
    1: (19, 7, 1, 0, ()),
    2: (34, 10, 1, 7, (6, 18)),
    3: (55, 15, 1, 7, (6, 22)),
    4: (80, 20, 1, 7, (6, 26)),
    5: (108, 26, 1, 7, (6, 30)),
    6: (136, 18, 2, 7, (6, 34)),
}

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_remainder(data: Sequence[int], ec_count: int) -> List[int]:
    gen = _rs_generator_poly(ec_count)
    rem = list(data) + [0] * ec_count
    for i in range(len(data)):
        factor = rem[i]
        if factor == 0:
            continue
        for j, coef in enumerate(gen):
            rem[i + j] ^= _gf_mul(coef, factor)
    return rem[len(data) :]


def _qr_choose_version(byte_len: int) -> int:
    for version in range(1, 7):
        data_cw = _QR_SPECS[version][0]
        # Byte mode indicator (4 bits) + length (8 bits) = 12 bits overhead
        max_bytes = (data_cw * 8 - 12) // 8
        if byte_len <= max_bytes:
            return version
    raise ValueError(f"QR payload too large ({byte_len} bytes); max supported for v1-v6 Level L is 134 bytes")


def _qr_build_codewords(payload: bytes, version: int) -> List[int]:
    data_cw, ec_per_block, num_blocks, remainder_bits, _ = _QR_SPECS[version]
    bits: List[int] = []

    def _push(val: int, count: int) -> None:
        for shift in range(count - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _push(0b0100, 4)  # Byte mode
    _push(len(payload), 8)  # Character count indicator (v1–v9)
    for b in payload:
        _push(b, 8)

    max_bits = data_cw * 8
    term_len = min(4, max_bits - len(bits))
    _push(0, term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes = [
        int("".join(str(bit) for bit in bits[i : i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]
    pad_cycle = (0xEC, 0x11)
    pad_idx = 0
    while len(data_bytes) < data_cw:
        data_bytes.append(pad_cycle[pad_idx % 2])
        pad_idx += 1

    block_size = data_cw // num_blocks
    data_blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    for bi in range(num_blocks):
        blk = data_bytes[bi * block_size : (bi + 1) * block_size]
        data_blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_per_block))

    interleaved: List[int] = []
    for i in range(block_size):
        for blk in data_blocks:
            interleaved.append(blk[i])
    for i in range(ec_per_block):
        for eblk in ec_blocks:
            interleaved.append(eblk[i])

    out_bits: List[int] = []
    for cw in interleaved:
        for shift in range(7, -1, -1):
            out_bits.append((cw >> shift) & 1)
    out_bits.extend([0] * remainder_bits)
    return out_bits


def _qr_format_bits(mask: int) -> int:
    # ECC Level L = 0b01
    data = (0b01 << 3) | (mask & 0x07)
    rem = data << 10
    gen = 0x537
    for i in range(4, -1, -1):
        if rem & (1 << (i + 10)):
            rem ^= gen << i
    return ((data << 10) | rem) ^ 0x5412


def _qr_apply_function_patterns(version: int) -> Tuple[List[List[bool]], List[List[bool]]]:
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def _set(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            modules[r][c] = val
            reserved[r][c] = True

    def _place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    is_dark = (
                        dr in (0, 6)
                        or dc in (0, 6)
                        or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    _set(r, c, is_dark)
                else:
                    _set(r, c, False)

    _place_finder(0, 0)
    _place_finder(0, size - 7)
    _place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = (i % 2) == 0
        if not reserved[6][i]:
            _set(6, i, val)
        if not reserved[i][6]:
            _set(i, 6, val)

    # Alignment patterns
    centers = _QR_SPECS[version][4]
    for cr in centers:
        for cc in centers:
            if reserved[cr][cc]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    is_dark = max(abs(dr), abs(dc)) in (0, 2)
                    _set(cr + dr, cc + dc, is_dark)

    # Dark module
    _set(4 * version + 9, 8, True)

    # Reserve format info strips
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    return modules, reserved


def _qr_write_format_info(modules: List[List[bool]], mask: int) -> None:
    size = len(modules)
    fmt = _qr_format_bits(mask)

    def _bit(idx: int) -> bool:
        return bool((fmt >> idx) & 1)

    # Top-left copy (LSB at bit 0)
    tl_row = (0, 1, 2, 3, 4, 5, 7, 8)
    for i, c in enumerate(tl_row):
        modules[8][c] = _bit(14 - i)
    tl_col = (7, 5, 4, 3, 2, 1, 0)
    for i, r in enumerate(tl_col):
        modules[r][8] = _bit(6 - i)

    # Bottom-left & top-right copy
    for i in range(7):
        modules[size - 1 - i][8] = _bit(14 - i)
    for i in range(8):
        modules[8][size - 8 + i] = _bit(7 - i)


def _qr_mask_bit(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _qr_penalty(modules: List[List[bool]]) -> int:
    size = len(modules)
    score = 0
    # Rule 1: runs of 5+
    for is_row in (True, False):
        for i in range(size):
            run_len = 1
            prev = modules[i][0] if is_row else modules[0][i]
            for j in range(1, size):
                cur = modules[i][j] if is_row else modules[j][i]
                if cur == prev:
                    run_len += 1
                else:
                    if run_len >= 5:
                        score += 3 + (run_len - 5)
                    run_len = 1
                    prev = cur
            if run_len >= 5:
                score += 3 + (run_len - 5)
    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = modules[r][c]
            if modules[r][c + 1] == v and modules[r + 1][c] == v and modules[r + 1][c + 1] == v:
                score += 3
    # Rule 3: finder-like patterns
    pat_a = (True, False, True, True, True, False, True, False, False, False, False)
    pat_b = (False, False, False, False, True, False, True, True, True, False, True)
    for is_row in (True, False):
        for i in range(size):
            line = modules[i] if is_row else [modules[r][i] for r in range(size)]
            for j in range(size - 10):
                seg = tuple(line[j : j + 11])
                if seg == pat_a or seg == pat_b:
                    score += 40
    # Rule 4: dark ratio balance
    dark = sum(1 for row in modules for cell in row if cell)
    pct = (dark * 100) // (size * size)
    score += min(abs(pct - 50) // 5, 10) * 10
    return score


def encode_qr_matrix(data: str) -> List[List[bool]]:
    """Encode a UTF-8 string into a QR Code v1–v6 (Level L) boolean matrix."""
    if not isinstance(data, str) or not data:
        raise ValueError("QR data must be a non-empty string")
    payload = data.encode("utf-8")
    version = _qr_choose_version(len(payload))
    size = 17 + 4 * version
    bits = _qr_build_codewords(payload, version)
    base_modules, reserved = _qr_apply_function_patterns(version)

    # Zigzag data placement
    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, 1):
                c = col - dc
                if not reserved[r][c]:
                    base_modules[r][c] = bool(bits[bit_idx]) if bit_idx < len(bits) else False
                    bit_idx += 1
        upward = not upward
        col -= 2

    best_matrix: Optional[List[List[bool]]] = None
    best_penalty = 1 << 30
    for mask in range(8):
        cand = [row[:] for row in base_modules]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and _qr_mask_bit(mask, r, c):
                    cand[r][c] = not cand[r][c]
        _qr_write_format_info(cand, mask)
        pen = _qr_penalty(cand)
        if pen < best_penalty:
            best_penalty = pen
            best_matrix = cand
    assert best_matrix is not None
    return best_matrix


def generate_qr_svg(data: str, box_size: int = 4, border: int = 2) -> str:
    """Emit a self-contained SVG QR code (Byte mode, v1–v6, ECC Level L)."""
    bsize = max(1, int(box_size))
    quiet = max(0, int(border))
    matrix = encode_qr_matrix(data)
    size = len(matrix)
    total = size + 2 * quiet
    px = total * bsize

    cmds: List[str] = []
    for r, row in enumerate(matrix):
        for c, cell in enumerate(row):
            if cell:
                cmds.append(f"M{c + quiet} {r + quiet}h1v1h-1z")
    path_d = "".join(cmds)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="{px}" height="{px}" role="img" aria-label="QR code" shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<path d="{path_d}" fill="#000000"/>'
        f"</svg>"
    )


# ---------------------------------------------------------------------------
# 10. Safe Bounded RSS 2.0 / Atom 1.0 Parser
# ---------------------------------------------------------------------------


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _child_text(elem: ET.Element, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for child in elem:
        if _local_tag(child.tag) in wanted:
            return (child.text or "").strip()
    return ""


def parse_feed_xml(xml_text: str, max_items: int = 50) -> Dict[str, Any]:
    """Safely parse RSS 2.0 or Atom 1.0 XML, rejecting DOCTYPE/ENTITY (XXE mitigation)."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ValueError("Feed XML must be non-empty")
    if len(xml_text.encode("utf-8", errors="replace")) > _MAX_FEED_BYTES:
        raise ValueError("Feed XML exceeds maximum allowed size")
    if _XXE_FORBIDDEN_RE.search(xml_text):
        raise ValueError("Rejected XML containing DOCTYPE or ENTITY declaration")
    cap = max(0, int(max_items))
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid feed XML: {exc}") from exc

    root_name = _local_tag(root.tag)
    items: List[Dict[str, str]] = []

    if root_name == "rss":
        channel = next((c for c in root if _local_tag(c.tag) == "channel"), root)
        feed_title = _child_text(channel, "title")
        feed_desc = _child_text(channel, "description")
        raw_link = _child_text(channel, "link")
        feed_link = _safe_href(raw_link) if raw_link else ""
        if feed_link == "#":
            feed_link = ""
        for entry in channel:
            if _local_tag(entry.tag) != "item":
                continue
            if len(items) >= cap:
                break
            elink_raw = _child_text(entry, "link")
            elink = _safe_href(elink_raw) if elink_raw else ""
            if elink == "#":
                elink = ""
            items.append(
                {
                    "id": _child_text(entry, "guid") or elink,
                    "title": _child_text(entry, "title"),
                    "link": elink,
                    "summary": _child_text(entry, "description"),
                    "published": _child_text(entry, "pubDate"),
                }
            )
        return {
            "format": "rss",
            "title": feed_title,
            "link": feed_link,
            "description": feed_desc,
            "items": items,
        }

    if root_name == "feed":
        feed_title = _child_text(root, "title")
        feed_desc = _child_text(root, "subtitle")
        feed_link = ""
        for child in root:
            if _local_tag(child.tag) == "link":
                href = (child.attrib.get("href") or "").strip()
                if href and _safe_href(href) != "#":
                    feed_link = href
                    break
        for entry in root:
            if _local_tag(entry.tag) != "entry":
                continue
            if len(items) >= cap:
                break
            elink = ""
            for child in entry:
                if _local_tag(child.tag) == "link":
                    href = (child.attrib.get("href") or "").strip()
                    if href and _safe_href(href) != "#":
                        elink = href
                        break
            items.append(
                {
                    "id": _child_text(entry, "id") or elink,
                    "title": _child_text(entry, "title"),
                    "link": elink,
                    "summary": _child_text(entry, "summary", "content"),
                    "published": _child_text(entry, "published", "updated"),
                }
            )
        return {
            "format": "atom",
            "title": feed_title,
            "link": feed_link,
            "description": feed_desc,
            "items": items,
        }

    raise ValueError(f"Unsupported feed root element: {root_name!r}")


# ---------------------------------------------------------------------------
# 11. Safe Dark-Themed JSON / Markdown Viewer HTML
# ---------------------------------------------------------------------------


def _render_safe_inline_md(escaped_line: str) -> str:
    # Input is already html.escape'd so tags cannot break out.
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped_line)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", out)

    def _link_repl(match: re.Match[str]) -> str:
        label, url = match.group(1), html.unescape(match.group(2))
        safe = _safe_href(url)
        if safe == "#":
            return label
        return f'<a href="{html.escape(safe, quote=True)}" rel="noopener noreferrer">{label}</a>'

    out = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link_repl, out)
    return out


def format_json_or_markdown_html(raw_text: str, content_type: str = "json") -> str:
    """Format JSON or Markdown into a safe dark-themed standalone HTML viewer."""
    ctype = str(content_type or "json").strip().lower()
    text = str(raw_text or "")

    if ctype in ("json", "application/json"):
        label = "JSON Viewer"
        try:
            parsed = json.loads(text)
            pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
            body_html = f'<pre class="code">{html.escape(pretty, quote=True)}</pre>'
        except json.JSONDecodeError as exc:
            err = html.escape(str(exc), quote=True)
            body_html = (
                f'<div class="err">Invalid JSON: {err}</div>'
                f'<pre class="code">{html.escape(text, quote=True)}</pre>'
            )
    else:
        label = "Markdown Viewer"
        lines = text.splitlines()
        parts: List[str] = []
        in_code = False
        in_list = False
        for line in lines:
            if line.startswith("```"):
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                if in_code:
                    parts.append("</code></pre>")
                    in_code = False
                else:
                    parts.append('<pre class="code"><code>')
                    in_code = True
                continue
            if in_code:
                parts.append(html.escape(line, quote=True) + "\n")
                continue
            stripped = line.strip()
            if not stripped:
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                continue
            hm = re.match(r"^(#{1,6})\s+(.*)$", stripped)
            if hm:
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                lvl = len(hm.group(1))
                parts.append(f"<h{lvl}>{_render_safe_inline_md(html.escape(hm.group(2), quote=True))}</h{lvl}>")
            elif stripped.startswith(("- ", "* ")):
                if not in_list:
                    parts.append("<ul>")
                    in_list = True
                parts.append(f"<li>{_render_safe_inline_md(html.escape(stripped[2:], quote=True))}</li>")
            elif stripped.startswith("> "):
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                parts.append(f"<blockquote>{_render_safe_inline_md(html.escape(stripped[2:], quote=True))}</blockquote>")
            else:
                if in_list:
                    parts.append("</ul>")
                    in_list = False
                parts.append(f"<p>{_render_safe_inline_md(html.escape(stripped, quote=True))}</p>")
        if in_list:
            parts.append("</ul>")
        if in_code:
            parts.append("</code></pre>")
        body_html = "\n".join(parts)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:;">
<title>XENO — {html.escape(label, quote=True)}</title>
<style>
  body {{ margin: 0; padding: 28px; background: #0b0c0f; color: #f2ede4; font-family: ui-sans-serif, system-ui, sans-serif; line-height: 1.55; }}
  main {{ max-width: 960px; margin: 0 auto; }}
  header {{ color: #d4a359; font-size: 13px; letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: 16px; }}
  pre.code {{ background: #14161c; border: 1px solid #262933; border-radius: 10px; padding: 16px; overflow-x: auto; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 13px; }}
  code {{ background: #1c202a; padding: 2px 5px; border-radius: 4px; font-family: ui-monospace, Consolas, monospace; }}
  pre.code code {{ background: transparent; padding: 0; }}
  blockquote {{ border-left: 3px solid #d4a359; margin: 12px 0; padding: 4px 14px; color: #b9b2a6; }}
  a {{ color: #d4a359; }}
  .err {{ background: #3b1919; border: 1px solid #7f2d2d; color: #ffd4d4; padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; }}
</style>
</head>
<body>
<main>
  <header>{html.escape(label, quote=True)}</header>
  {body_html}
</main>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 12. Site Info Summary
# ---------------------------------------------------------------------------


def build_site_info_summary(
    url: str,
    blocked_count: int = 0,
    adblock_paused: bool = False,
    permissions: Optional[Mapping[str, Any]] = None,
    zoom: float = 1.0,
    force_dark: bool = False,
    tracker_stripped: int = 0,
) -> Dict[str, Any]:
    """Build a structured privacy & connection summary dictionary for a page URL."""
    raw = str(url or "").strip()
    scheme = ""
    host = ""
    origin = ""
    is_onion = False
    if raw:
        try:
            parsed = urllib.parse.urlparse(raw)
            scheme = (parsed.scheme or "").lower()
            host = (parsed.hostname or "").lower().rstrip(".")
            is_onion = host == "onion" or host.endswith(".onion")
            if host and scheme in ("http", "https"):
                port = parsed.port
                default_port = 80 if scheme == "http" else 443
                origin = f"{scheme}://{host}:{port}" if (port is not None and port != default_port) else f"{scheme}://{host}"
            elif scheme == "xeno":
                origin = f"xeno://{parsed.netloc or host}"
        except ValueError:
            pass

    is_secure = scheme == "https" or scheme == "xeno" or is_onion
    if scheme == "xeno":
        conn_label = "Internal XENO page"
    elif is_onion:
        conn_label = "Tor Onion Service"
    elif scheme == "https":
        conn_label = "Secure (HTTPS)"
    elif scheme == "http":
        conn_label = "Not Secure (HTTP)"
    else:
        conn_label = "Local / Unknown"

    return {
        "url": raw,
        "scheme": scheme,
        "host": host,
        "origin": origin,
        "is_secure": is_secure,
        "is_onion": is_onion,
        "connection_label": conn_label,
        "blocked_count": max(0, int(blocked_count)),
        "tracker_stripped": max(0, int(tracker_stripped)),
        "adblock_paused": bool(adblock_paused),
        "permissions": dict(permissions) if permissions else {},
        "zoom": round(float(zoom), 2),
        "force_dark": bool(force_dark),
        "gpc_enabled": True,
    }


# ---------------------------------------------------------------------------
# 13. Keyboard Shortcuts Catalog (Ctrl+/)
# ---------------------------------------------------------------------------

SHORTCUTS_CATALOG: Tuple[Dict[str, Any], ...] = (
    {
        "category": "Navigation",
        "items": [
            {"keys": "Ctrl+L", "action": "Focus address bar / command omnibox"},
            {"keys": "Alt+Left", "action": "Go back"},
            {"keys": "Alt+Right", "action": "Go forward"},
            {"keys": "Ctrl+R / F5", "action": "Reload active tab"},
            {"keys": "Ctrl+Shift+R", "action": "Hard reload bypassing cache"},
            {"keys": "Ctrl+F", "action": "Find in page"},
            {"keys": "Escape", "action": "Stop loading or close active overlay"},
        ],
    },
    {
        "category": "Tabs & Workspaces",
        "items": [
            {"keys": "Ctrl+T", "action": "Open new tab (xeno://newtab)"},
            {"keys": "Ctrl+W", "action": "Close active tab"},
            {"keys": "Ctrl+Shift+T", "action": "Reopen last closed tab"},
            {"keys": "Ctrl+Tab", "action": "Switch to next tab"},
            {"keys": "Ctrl+Shift+Tab", "action": "Switch to previous tab"},
            {"keys": "Ctrl+1..8", "action": "Jump to tab 1..8"},
            {"keys": "Ctrl+9", "action": "Jump to last tab"},
            {"keys": "Ctrl+Shift+K", "action": "Duplicate active tab"},
        ],
    },
    {
        "category": "Privacy & Security",
        "items": [
            {"keys": "Ctrl+Shift+N", "action": "Open ephemeral private window"},
            {"keys": "Ctrl+Shift+M", "action": "Open encrypted Password Vault & TOTP"},
            {"keys": "Ctrl+Shift+Delete", "action": "Clear browsing data"},
            {"keys": "Alt+Shift+T", "action": "Switch workspace to Tor profile / New Identity"},
            {"keys": "Alt+Shift+S", "action": "Toggle Adblock Shield for current site"},
        ],
    },
    {
        "category": "Power Features & Media",
        "items": [
            {"keys": "Ctrl+/", "action": "Open keyboard shortcuts catalog"},
            {"keys": "Ctrl+K", "action": "Open Quick Command Palette / Bangs"},
            {"keys": "Ctrl+D", "action": "Bookmark current page"},
            {"keys": "Ctrl+Shift+D", "action": "Save current tabs as session snapshot"},
            {"keys": "Ctrl+Shift+L", "action": "Save page to Reading List"},
            {"keys": "Alt+Shift+D", "action": "Toggle Force-Dark Reader mode"},
            {"keys": "Alt+Shift+N", "action": "Open Domain Markdown Scratchpad"},
            {"keys": "Ctrl+=", "action": "Zoom in"},
            {"keys": "Ctrl+-", "action": "Zoom out"},
            {"keys": "Ctrl+0", "action": "Reset zoom to 100%"},
        ],
    },
)


# ---------------------------------------------------------------------------
# 14. v8.2 Bookmark Deduplication & Repair (#216)
# ---------------------------------------------------------------------------


def _normalize_bookmark_dedup_key(url: str) -> str:
    canonical = _canonical_url_no_fragment(url)
    if not canonical:
        return ""
    try:
        split = urllib.parse.urlsplit(canonical)
    except ValueError:
        return canonical
    path = split.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((split.scheme, split.netloc, path, split.query, ""))


def deduplicate_and_repair_bookmarks(tree: BookmarkFolderTree) -> Dict[str, int]:
    """Remove invalid/dangerous-scheme & duplicate bookmarks and repair empty titles."""
    seen_keys: set[str] = set()
    kept: Dict[str, Dict[str, Any]] = {}
    duplicates_removed = 0
    invalid_removed = 0
    titles_repaired = 0

    # Sort deterministically by creation time so the oldest bookmark is kept on collision.
    ordered = sorted(
        tree._bookmarks.items(),
        key=lambda pair: (float(pair[1].get("created_at") or 0.0), pair[0]),
    )

    for bid, bm in ordered:
        raw_url = str(bm.get("url") or "").strip()
        try:
            clean_url = _normalize_http_url(raw_url, allow_xeno=True)
        except ValueError:
            invalid_removed += 1
            continue

        dedup_key = _normalize_bookmark_dedup_key(clean_url)
        if not dedup_key:
            invalid_removed += 1
            continue
        if dedup_key in seen_keys:
            duplicates_removed += 1
            continue
        seen_keys.add(dedup_key)

        new_bm = dict(bm)
        new_bm["url"] = clean_url
        if new_bm.get("folder_id") not in tree._folders:
            new_bm["folder_id"] = tree.ROOT_ID

        title = str(new_bm.get("title") or "").strip()
        if not title:
            parsed = urllib.parse.urlparse(clean_url)
            repaired = (parsed.hostname or "").strip() or clean_url
            new_bm["title"] = repaired
            titles_repaired += 1

        kept[bid] = new_bm

    changed = bool(duplicates_removed or invalid_removed or titles_repaired or len(kept) != len(tree._bookmarks))
    tree._bookmarks = kept
    if changed and tree._storage_path:
        tree.save()

    return {
        "duplicates_removed": duplicates_removed,
        "invalid_removed": invalid_removed,
        "titles_repaired": titles_repaired,
        "remaining": len(kept),
    }
