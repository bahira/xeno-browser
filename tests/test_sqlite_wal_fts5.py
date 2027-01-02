"""Tests for XenoSqliteStore (WAL mode, FTS5 search, DSL, SQLi safety, JSON migration, downloads CRUD)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from xeno_sqlite_store import XenoSqliteStore


def _utc_ts(year: int, month: int, day: int, hour: int = 12) -> float:
    return dt.datetime(year, month, day, hour, 0, 0, tzinfo=dt.timezone.utc).timestamp()


def test_wal_mode_and_context_manager(tmp_path: Path) -> None:
    db_file = tmp_path / "xeno.db"
    with XenoSqliteStore(db_file) as store:
        assert store.journal_mode == "wal"
        row_id = store.add_history("https://example.com/hello", "Hello World", ts=_utc_ts(2026, 3, 1))
        assert row_id > 0
        hits = store.search_history("hello")
        assert len(hits) == 1
        assert hits[0]["title"] == "Hello World"
        assert hits[0]["visits"] == 1

    with pytest.raises(RuntimeError):
        store.add_history("https://example.com/after-close", "Closed")


def test_upsert_increments_visits_and_preserves_title(tmp_path: Path) -> None:
    with XenoSqliteStore(tmp_path / "hist.db") as store:
        id1 = store.add_history("https://docs.python.org/3/", "Python Docs", ts=_utc_ts(2026, 1, 10))
        id2 = store.add_history("https://docs.python.org/3/", "", ts=_utc_ts(2026, 1, 12), visits=2)
        assert id1 == id2
        res = store.search_history("python")
        assert len(res) == 1
        assert res[0]["visits"] == 3
        assert res[0]["title"] == "Python Docs"
        assert res[0]["ts"] == _utc_ts(2026, 1, 12)


def test_query_dsl_site_after_before_and_workspace(tmp_path: Path) -> None:
    with XenoSqliteStore(tmp_path / "dsl.db") as store:
        store.add_history(
            "https://github.com/bahira/xeno-browser",
            "XENO Repository",
            ts=_utc_ts(2026, 1, 5),
            workspace="dev",
        )
        store.add_history(
            "https://sub.example.com/guide",
            "Subdomain Guide",
            ts=_utc_ts(2026, 2, 10),
            workspace="work",
        )
        store.add_history(
            "https://notexample.com/decoy",
            "Decoy Guide",
            ts=_utc_ts(2026, 2, 10),
            workspace="work",
        )
        store.add_history(
            "https://example.com/archive",
            "Old Archive",
            ts=_utc_ts(2025, 11, 20),
            workspace="work",
        )

        site_hits = store.search_history("site:example.com")
        assert {h["url"] for h in site_hits} == {
            "https://sub.example.com/guide",
            "https://example.com/archive",
        }

        range_hits = store.search_history("site:example.com after:2026-01-01 before:2026-03-01")
        assert [h["url"] for h in range_hits] == ["https://sub.example.com/guide"]

        ws_hits = store.search_history("xeno", workspace="dev")
        assert len(ws_hits) == 1
        assert ws_hits[0]["workspace"] == "dev"
        assert store.search_history("xeno", workspace="work") == []


def test_sql_injection_and_fts_special_chars_safety(tmp_path: Path) -> None:
    with XenoSqliteStore(tmp_path / "sqli.db") as store:
        store.add_history("https://example.com/safe", "Safe Page", ts=_utc_ts(2026, 4, 1))
        payloads = [
            "'; DROP TABLE history; --",
            'foo" OR 1=1 --',
            "site:example.com' OR '1'='1",
            "(((NEAR* \"test",
            "%_\\!@#$^&*()",
        ]
        for payload in payloads:
            res = store.search_history(payload)
            assert isinstance(res, list)
        # Table intact
        assert len(store.search_history("safe")) == 1


def test_like_fallback_when_fts5_disabled(tmp_path: Path) -> None:
    with XenoSqliteStore(tmp_path / "fallback.db") as store:
        store.add_history("https://example.com/rust", "Rust Book", ts=_utc_ts(2026, 5, 1))
        store._fts5_enabled = False
        hits = store.search_history("rust")
        assert len(hits) == 1
        assert hits[0]["title"] == "Rust Book"


def test_clear_history_scoped_and_full(tmp_path: Path) -> None:
    with XenoSqliteStore(tmp_path / "clear.db") as store:
        store.add_history("https://a.example/", "A", workspace="alpha", ts=_utc_ts(2026, 1, 1))
        store.add_history("https://b.example/", "B", workspace="beta", ts=_utc_ts(2026, 1, 2))
        assert store.clear_history(workspace="alpha") == 1
        remaining = store.search_history("")
        assert [r["workspace"] for r in remaining] == ["beta"]
        assert store.clear_history() == 1
        assert store.search_history("") == []


def test_downloads_crud(tmp_path: Path) -> None:
    with XenoSqliteStore(tmp_path / "dl.db") as store:
        id1 = store.add_download(
            url="https://example.com/a.zip",
            filename="a.zip",
            path=str(tmp_path / "a.zip"),
            size_bytes=2048,
            sha256="a" * 64,
            status="completed",
            ts=_utc_ts(2026, 2, 1),
        )
        id2 = store.add_download(
            url="https://example.com/b.bin",
            filename="b.bin",
            path=str(tmp_path / "b.bin"),
            size_bytes=512,
            status="pending",
            ts=_utc_ts(2026, 2, 2),
        )
        assert len(store.list_downloads()) == 2
        assert [d["id"] for d in store.list_downloads(status="pending")] == [id2]
        assert store.delete_download(id1) is True
        assert store.delete_download(id1) is False
        assert [d["id"] for d in store.list_downloads()] == [id2]


def test_idempotent_json_migration(tmp_path: Path) -> None:
    hist_json = tmp_path / "history.json"
    dl_json = tmp_path / "downloads.json"

    hist_json.write_text(
        json.dumps(
            {
                "history": [
                    {
                        "url": "https://example.com/one",
                        "title": "One",
                        "ts": _utc_ts(2026, 3, 10),
                        "visits": 4,
                        "workspace": "research",
                    },
                    {
                        "url": "https://example.com/two",
                        "title": "Two",
                        "ts": "2026-03-11T08:00:00Z",
                        "visits": 1,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    dl_json.write_text(
        json.dumps(
            [
                {
                    "url": "https://example.com/file.pdf",
                    "filename": "file.pdf",
                    "path": "/tmp/file.pdf",
                    "size_kb": 1.5,
                    "sha256_full": "b" * 64,
                    "status": "completed",
                    "ts": _utc_ts(2026, 3, 12),
                }
            ]
        ),
        encoding="utf-8",
    )

    with XenoSqliteStore(tmp_path / "migrated.db") as store:
        first = store.migrate_from_json(history_path=hist_json, downloads_path=dl_json)
        assert first == {
            "history_migrated": 2,
            "downloads_migrated": 1,
            "history_skipped": 0,
            "downloads_skipped": 0,
        }
        second = store.migrate_from_json(history_path=hist_json, downloads_path=dl_json)
        assert second == {
            "history_migrated": 0,
            "downloads_migrated": 0,
            "history_skipped": 2,
            "downloads_skipped": 1,
        }

        one = store.search_history("one")
        assert len(one) == 1
        assert one[0]["visits"] == 4
        assert one[0]["workspace"] == "research"

        dls = store.list_downloads()
        assert len(dls) == 1
        assert dls[0]["size_bytes"] == 1536
        assert dls[0]["sha256"] == "b" * 64
