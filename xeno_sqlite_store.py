#!/usr/bin/env python3
"""XENO-Browser v8.2 — SQLite WAL + FTS5 persistent store (pure stdlib).

Provides:
  - #85  XenoSqliteStore: WAL-mode SQLite storage with FTS5 history indexing
         (graceful LIKE fallback if FTS5 is unavailable), downloads CRUD, and
         lossless idempotent migration from legacy history.json/downloads.json.
  - #386 Query DSL for search_history: site:example.com, after:YYYY-MM-DD,
         before:YYYY-MM-DD, and parameterized FTS5/LIKE free-text matching.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

MAX_URL_LEN = 4096
MAX_TITLE_LEN = 1024
MAX_WORKSPACE_LEN = 64
MAX_QUERY_LEN = 512
MAX_LIMIT = 1000
MAX_MIGRATION_FILE_BYTES = 32 * 1024 * 1024

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_FTS_TOKEN_RE = re.compile(r"[0-9A-Za-z_]+")


def _clean_text(value: Any, max_len: int) -> str:
    s = _CTRL_RE.sub(" ", str(value if value is not None else "")).strip()
    return s[:max_len]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_date_utc(date_str: str) -> Optional[float]:
    m = _DATE_RE.match(date_str.strip())
    if not m:
        return None
    try:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        dt = _dt.datetime(year, month, day, tzinfo=_dt.timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _parse_legacy_ts(raw_ts: Any) -> float:
    if isinstance(raw_ts, (int, float)):
        return float(raw_ts) if raw_ts >= 0 else 0.0
    if isinstance(raw_ts, str):
        s = raw_ts.strip()
        if not s:
            return 0.0
        try:
            return float(s)
        except ValueError:
            pass
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        try:
            parsed = _dt.datetime.fromisoformat(iso)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=_dt.timezone.utc)
            return parsed.timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _extract_host(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlparse(raw if "://" in raw else f"https://{raw}")
        return (parsed.hostname or "").rstrip(".").lower()
    except ValueError:
        return ""


def _host_matches_site(url: str, site_filter: str) -> bool:
    host = _extract_host(url)
    target = site_filter.strip().rstrip(".").lower()
    if target.startswith("*."):
        target = target[2:]
    if not host or not target:
        return False
    return host == target or host.endswith("." + target)


def _split_dsl_tokens(query: str) -> List[str]:
    tokens: List[str] = []
    cur: List[str] = []
    in_quote = False
    for ch in query:
        if ch == '"':
            in_quote = not in_quote
            continue
        if ch.isspace() and not in_quote:
            if cur:
                tokens.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))
    return tokens


def _parse_search_query(query: str) -> Tuple[List[str], Optional[float], Optional[float], List[str]]:
    raw = _clean_text(query, MAX_QUERY_LEN)
    if not raw:
        return [], None, None, []
    sites: List[str] = []
    after_ts: Optional[float] = None
    before_ts: Optional[float] = None
    terms: List[str] = []

    for tok in _split_dsl_tokens(raw):
        low = tok.lower()
        if low.startswith("site:"):
            val = tok[5:].strip().strip('"').lower()
            host = _extract_host(val) if "://" in val else val.split("/", 1)[0].rstrip(".")
            if host:
                sites.append(host)
            continue
        if low.startswith("after:"):
            parsed = _parse_date_utc(tok[6:])
            if parsed is not None:
                after_ts = max(after_ts, parsed) if after_ts is not None else parsed
                continue
        if low.startswith("before:"):
            parsed = _parse_date_utc(tok[7:])
            if parsed is not None:
                before_ts = min(before_ts, parsed) if before_ts is not None else parsed
                continue
        terms.append(tok)

    return sites, after_ts, before_ts, terms


def _build_fts5_match_expr(terms: List[str]) -> Optional[str]:
    parts: List[str] = []
    for term in terms:
        subtokens = _FTS_TOKEN_RE.findall(term)
        for sub in subtokens:
            if sub:
                escaped = sub.replace('"', '""')
                parts.append(f'"{escaped}"*')
    if not parts:
        return None
    return " AND ".join(parts)


class XenoSqliteStore:
    """Thread-safe pure-stdlib SQLite WAL store with FTS5 history search & downloads CRUD."""

    def __init__(self, db_path: Union[str, Path]) -> None:
        raw_path = str(db_path)
        self.is_memory = raw_path == ":memory:"
        self.db_path = raw_path if self.is_memory else os.path.abspath(raw_path)
        if not self.is_memory:
            parent = os.path.dirname(self.db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._fts5_enabled = False
        self._init_pragmas_and_schema()

    def _init_pragmas_and_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL DEFAULT '',
                    ts REAL NOT NULL,
                    visits INTEGER NOT NULL DEFAULT 1,
                    workspace TEXT NOT NULL DEFAULT 'default'
                );
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_ts ON history(ts DESC);"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_ws ON history(workspace, ts DESC);"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS downloads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    path TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    sha256 TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'completed',
                    ts REAL NOT NULL
                );
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_downloads_ts ON downloads(ts DESC);"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS _migrations_seen (
                    digest TEXT PRIMARY KEY
                );
                """
            )
            self._init_fts5()
            self._conn.commit()

    def _init_fts5(self) -> None:
        try:
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS history_fts USING fts5(
                    url,
                    title,
                    workspace,
                    content='history',
                    content_rowid='id'
                );
                """
            )
            self._conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS history_ai AFTER INSERT ON history BEGIN
                    INSERT INTO history_fts(rowid, url, title, workspace)
                    VALUES (new.id, new.url, new.title, new.workspace);
                END;
                """
            )
            self._conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS history_ad AFTER DELETE ON history BEGIN
                    INSERT INTO history_fts(history_fts, rowid, url, title, workspace)
                    VALUES ('delete', old.id, old.url, old.title, old.workspace);
                END;
                """
            )
            self._conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS history_au AFTER UPDATE ON history BEGIN
                    INSERT INTO history_fts(history_fts, rowid, url, title, workspace)
                    VALUES ('delete', old.id, old.url, old.title, old.workspace);
                    INSERT INTO history_fts(rowid, url, title, workspace)
                    VALUES (new.id, new.url, new.title, new.workspace);
                END;
                """
            )
            self._fts5_enabled = True
        except sqlite3.OperationalError:
            self._fts5_enabled = False

    @property
    def fts5_enabled(self) -> bool:
        return self._fts5_enabled

    @property
    def journal_mode(self) -> str:
        with self._lock:
            row = self._conn.execute("PRAGMA journal_mode;").fetchone()
            return str(row[0]).lower() if row is not None else ""

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("XenoSqliteStore is closed")

    def add_history(
        self,
        url: str,
        title: str = "",
        ts: Optional[float] = None,
        workspace: str = "default",
        visits: int = 1,
    ) -> int:
        clean_url = _clean_text(url, MAX_URL_LEN)
        if not clean_url:
            raise ValueError("History URL must be non-empty")
        clean_title = _clean_text(title, MAX_TITLE_LEN)
        clean_ws = _clean_text(workspace, MAX_WORKSPACE_LEN) or "default"
        visit_inc = max(1, int(visits))
        when = float(ts) if ts is not None else time.time()

        with self._lock:
            self._ensure_open()
            cur = self._conn.execute(
                """
                INSERT INTO history (url, title, ts, visits, workspace)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    title = CASE WHEN excluded.title != '' THEN excluded.title ELSE history.title END,
                    ts = CASE WHEN excluded.ts >= history.ts THEN excluded.ts ELSE history.ts END,
                    visits = history.visits + excluded.visits,
                    workspace = excluded.workspace
                RETURNING id;
                """,
                (clean_url, clean_title, when, visit_inc, clean_ws),
            )
            row = cur.fetchone()
            self._conn.commit()
            return int(row[0]) if row is not None else 0

    def search_history(
        self,
        query: str = "",
        workspace: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        cap = max(1, min(MAX_LIMIT, int(limit)))
        sites, after_ts, before_ts, terms = _parse_search_query(query)
        ws_clean = _clean_text(workspace, MAX_WORKSPACE_LEN) if workspace is not None else None

        clauses: List[str] = []
        params: List[Any] = []
        use_fts = False

        if ws_clean is not None and ws_clean != "":
            clauses.append("h.workspace = ?")
            params.append(ws_clean)
        if after_ts is not None:
            clauses.append("h.ts >= ?")
            params.append(after_ts)
        if before_ts is not None:
            clauses.append("h.ts < ?")
            params.append(before_ts)
        for site in sites:
            clauses.append("LOWER(h.url) LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(site)}%")

        if terms:
            if self._fts5_enabled:
                fts_expr = _build_fts5_match_expr(terms)
                if fts_expr is not None:
                    use_fts = True
                    clauses.append("history_fts MATCH ?")
                    params.append(fts_expr)
                else:
                    # Query terms contained only punctuation/symbols; safely match literally via LIKE.
                    for term in terms:
                        pat = f"%{_escape_like(term.lower())}%"
                        clauses.append("(LOWER(h.url) LIKE ? ESCAPE '\\' OR LOWER(h.title) LIKE ? ESCAPE '\\')")
                        params.extend([pat, pat])
            else:
                for term in terms:
                    pat = f"%{_escape_like(term.lower())}%"
                    clauses.append("(LOWER(h.url) LIKE ? ESCAPE '\\' OR LOWER(h.title) LIKE ? ESCAPE '\\')")
                    params.extend([pat, pat])

        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        # Over-fetch slightly when site: filters are present so exact hostname filtering keeps up to `limit` hits.
        fetch_cap = cap if not sites else min(MAX_LIMIT * 4, cap * 4)

        def _run_sql(with_fts: bool) -> List[sqlite3.Row]:
            if with_fts:
                sql = (
                    "SELECT h.id, h.url, h.title, h.ts, h.visits, h.workspace "
                    "FROM history_fts "
                    "JOIN history AS h ON h.id = history_fts.rowid"
                    f"{where_sql} "
                    "ORDER BY h.ts DESC, h.id DESC "
                    "LIMIT ?;"
                )
            else:
                sql = (
                    "SELECT h.id, h.url, h.title, h.ts, h.visits, h.workspace "
                    "FROM history AS h"
                    f"{where_sql} "
                    "ORDER BY h.ts DESC, h.id DESC "
                    "LIMIT ?;"
                )
            return self._conn.execute(sql, (*params, fetch_cap)).fetchall()

        with self._lock:
            self._ensure_open()
            try:
                rows = _run_sql(use_fts)
            except sqlite3.OperationalError:
                if not use_fts:
                    raise
                # Graceful LIKE fallback if FTS5 rejects a query expression.
                fallback_clauses: List[str] = []
                fallback_params: List[Any] = []
                if ws_clean is not None and ws_clean != "":
                    fallback_clauses.append("h.workspace = ?")
                    fallback_params.append(ws_clean)
                if after_ts is not None:
                    fallback_clauses.append("h.ts >= ?")
                    fallback_params.append(after_ts)
                if before_ts is not None:
                    fallback_clauses.append("h.ts < ?")
                    fallback_params.append(before_ts)
                for site in sites:
                    fallback_clauses.append("LOWER(h.url) LIKE ? ESCAPE '\\'")
                    fallback_params.append(f"%{_escape_like(site)}%")
                for term in terms:
                    pat = f"%{_escape_like(term.lower())}%"
                    fallback_clauses.append("(LOWER(h.url) LIKE ? ESCAPE '\\' OR LOWER(h.title) LIKE ? ESCAPE '\\')")
                    fallback_params.extend([pat, pat])
                fb_where = (" WHERE " + " AND ".join(fallback_clauses)) if fallback_clauses else ""
                fb_sql = (
                    "SELECT h.id, h.url, h.title, h.ts, h.visits, h.workspace "
                    "FROM history AS h"
                    f"{fb_where} "
                    "ORDER BY h.ts DESC, h.id DESC "
                    "LIMIT ?;"
                )
                rows = self._conn.execute(fb_sql, (*fallback_params, fetch_cap)).fetchall()

        out: List[Dict[str, Any]] = []
        for row in rows:
            url_val = str(row["url"])
            if sites and not any(_host_matches_site(url_val, s) for s in sites):
                continue
            out.append(
                {
                    "id": int(row["id"]),
                    "url": url_val,
                    "title": str(row["title"]),
                    "ts": float(row["ts"]),
                    "visits": int(row["visits"]),
                    "workspace": str(row["workspace"]),
                }
            )
            if len(out) >= cap:
                break
        return out

    def clear_history(self, workspace: Optional[str] = None) -> int:
        with self._lock:
            self._ensure_open()
            if workspace is None:
                cur = self._conn.execute("DELETE FROM history;")
            else:
                ws_clean = _clean_text(workspace, MAX_WORKSPACE_LEN) or "default"
                cur = self._conn.execute("DELETE FROM history WHERE workspace = ?;", (ws_clean,))
            self._conn.commit()
            return int(cur.rowcount) if cur.rowcount >= 0 else 0

    def add_download(
        self,
        url: str,
        filename: str,
        path: str,
        size_bytes: int = 0,
        sha256: str = "",
        status: str = "completed",
        ts: Optional[float] = None,
    ) -> int:
        clean_url = _clean_text(url, MAX_URL_LEN)
        clean_name = _clean_text(filename, 260) or "download.bin"
        clean_path = _clean_text(path, 1024)
        clean_size = max(0, int(size_bytes))
        clean_sha = _clean_text(sha256, 128).lower()
        clean_status = _clean_text(status, 32) or "completed"
        when = float(ts) if ts is not None else time.time()

        with self._lock:
            self._ensure_open()
            cur = self._conn.execute(
                """
                INSERT INTO downloads (url, filename, path, size_bytes, sha256, status, ts)
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (clean_url, clean_name, clean_path, clean_size, clean_sha, clean_status, when),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def list_downloads(self, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        cap = max(1, min(MAX_LIMIT, int(limit)))
        with self._lock:
            self._ensure_open()
            if status is not None and status.strip():
                rows = self._conn.execute(
                    """
                    SELECT id, url, filename, path, size_bytes, sha256, status, ts
                    FROM downloads
                    WHERE status = ?
                    ORDER BY ts DESC, id DESC
                    LIMIT ?;
                    """,
                    (_clean_text(status, 32), cap),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, url, filename, path, size_bytes, sha256, status, ts
                    FROM downloads
                    ORDER BY ts DESC, id DESC
                    LIMIT ?;
                    """,
                    (cap,),
                ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "url": str(r["url"]),
                "filename": str(r["filename"]),
                "path": str(r["path"]),
                "size_bytes": int(r["size_bytes"]),
                "sha256": str(r["sha256"]),
                "status": str(r["status"]),
                "ts": float(r["ts"]),
            }
            for r in rows
        ]

    def delete_download(self, download_id: int) -> bool:
        with self._lock:
            self._ensure_open()
            cur = self._conn.execute("DELETE FROM downloads WHERE id = ?;", (int(download_id),))
            self._conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def _load_json_entries(path: Union[str, Path], keys: Tuple[str, ...]) -> List[Dict[str, Any]]:
        p = Path(path)
        if not p.is_file():
            return []
        if p.stat().st_size > MAX_MIGRATION_FILE_BYTES:
            raise ValueError(f"Migration file exceeds {MAX_MIGRATION_FILE_BYTES} bytes: {p}")
        with p.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        raw_items: Any = None
        if isinstance(data, list):
            raw_items = data
        elif isinstance(data, dict):
            for k in keys:
                if isinstance(data.get(k), list):
                    raw_items = data[k]
                    break
        if not isinstance(raw_items, list):
            return []
        return [item for item in raw_items if isinstance(item, dict)]

    @staticmethod
    def _migration_digest(kind: str, canonical: Dict[str, Any]) -> str:
        blob = json.dumps({"kind": kind, "entry": canonical}, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    def migrate_from_json(
        self,
        history_path: Optional[Union[str, Path]] = None,
        downloads_path: Optional[Union[str, Path]] = None,
    ) -> Dict[str, int]:
        """Losslessly and idempotently migrate legacy history.json and downloads.json."""
        history_migrated = 0
        history_skipped = 0
        downloads_migrated = 0
        downloads_skipped = 0

        with self._lock:
            self._ensure_open()
            if history_path is not None:
                items = self._load_json_entries(history_path, ("history", "items", "entries"))
                for item in items:
                    url = _clean_text(item.get("url") or "", MAX_URL_LEN)
                    if not url:
                        history_skipped += 1
                        continue
                    title = _clean_text(item.get("title") or "", MAX_TITLE_LEN)
                    ws = _clean_text(item.get("workspace") or "default", MAX_WORKSPACE_LEN) or "default"
                    ts_val = _parse_legacy_ts(item.get("ts"))
                    try:
                        visits = max(1, int(item.get("visits", 1)))
                    except (TypeError, ValueError):
                        visits = 1
                    canonical = {
                        "url": url,
                        "title": title,
                        "ts": ts_val,
                        "visits": visits,
                        "workspace": ws,
                    }
                    digest = self._migration_digest("history", canonical)
                    exists = self._conn.execute(
                        "SELECT 1 FROM _migrations_seen WHERE digest = ?;", (digest,)
                    ).fetchone()
                    if exists is not None:
                        history_skipped += 1
                        continue
                    self._conn.execute(
                        """
                        INSERT INTO history (url, title, ts, visits, workspace)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(url) DO UPDATE SET
                            title = CASE WHEN excluded.title != '' THEN excluded.title ELSE history.title END,
                            ts = CASE WHEN excluded.ts >= history.ts THEN excluded.ts ELSE history.ts END,
                            visits = history.visits + excluded.visits,
                            workspace = excluded.workspace;
                        """,
                        (url, title, ts_val, visits, ws),
                    )
                    self._conn.execute(
                        "INSERT INTO _migrations_seen (digest) VALUES (?);", (digest,)
                    )
                    history_migrated += 1

            if downloads_path is not None:
                items = self._load_json_entries(downloads_path, ("downloads", "items", "entries"))
                for item in items:
                    url = _clean_text(item.get("url") or "", MAX_URL_LEN)
                    filename = _clean_text(item.get("filename") or "", 260) or "download.bin"
                    dl_path = _clean_text(item.get("path") or "", 1024)
                    if "size_bytes" in item and item["size_bytes"] is not None:
                        try:
                            size_bytes = max(0, int(item["size_bytes"]))
                        except (TypeError, ValueError):
                            size_bytes = 0
                    elif "size_kb" in item and item["size_kb"] is not None:
                        try:
                            size_bytes = max(0, int(round(float(item["size_kb"]) * 1024)))
                        except (TypeError, ValueError):
                            size_bytes = 0
                    else:
                        size_bytes = 0
                    sha = _clean_text(item.get("sha256_full") or item.get("sha256") or "", 128).lower()
                    status = _clean_text(item.get("status") or "completed", 32) or "completed"
                    ts_val = _parse_legacy_ts(item.get("ts"))
                    canonical = {
                        "url": url,
                        "filename": filename,
                        "path": dl_path,
                        "size_bytes": size_bytes,
                        "sha256": sha,
                        "status": status,
                        "ts": ts_val,
                    }
                    digest = self._migration_digest("download", canonical)
                    exists = self._conn.execute(
                        "SELECT 1 FROM _migrations_seen WHERE digest = ?;", (digest,)
                    ).fetchone()
                    if exists is not None:
                        downloads_skipped += 1
                        continue
                    self._conn.execute(
                        """
                        INSERT INTO downloads (url, filename, path, size_bytes, sha256, status, ts)
                        VALUES (?, ?, ?, ?, ?, ?, ?);
                        """,
                        (url, filename, dl_path, size_bytes, sha, status, ts_val),
                    )
                    self._conn.execute(
                        "INSERT INTO _migrations_seen (digest) VALUES (?);", (digest,)
                    )
                    downloads_migrated += 1

            self._conn.commit()

        return {
            "history_migrated": history_migrated,
            "downloads_migrated": downloads_migrated,
            "history_skipped": history_skipped,
            "downloads_skipped": downloads_skipped,
        }

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._conn.close()

    def __enter__(self) -> "XenoSqliteStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
