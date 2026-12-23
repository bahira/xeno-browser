import json
import os
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_daily_driver as dd


def test_defaults_merge_and_default_download_dir(tmp_path):
    profile = tmp_path / "profile"
    store = dd.DailyDriverStore(str(profile))

    assert store.all_settings() == dd.DEFAULT_SETTINGS
    assert store.get_setting("search_engine") == dd.DEFAULT_SETTINGS["search_engine"]
    assert store.get_setting("missing") is None
    assert store.get_setting("missing", "fallback") == "fallback"
    assert dd.default_download_dir(str(profile)) == os.path.join(str(profile), "downloads")

    store.set_setting("zoom_default", 1.5)
    settings = store.all_settings()
    assert settings["zoom_default"] == 1.5
    assert settings["home_page"] == dd.DEFAULT_SETTINGS["home_page"]

    # A partial settings file still merges over the defaults.
    settings_path = profile / "daily_driver" / "settings.json"
    settings_path.write_text(json.dumps({"zoom_default": 2.0}), encoding="utf-8")
    merged = dd.DailyDriverStore(str(profile))
    assert merged.get_setting("zoom_default") == 2.0
    assert merged.get_setting("home_page") == dd.DEFAULT_SETTINGS["home_page"]


def test_settings_persist_across_instances(tmp_path):
    profile = tmp_path / "profile"
    first = dd.DailyDriverStore(str(profile))
    first.set_setting("search_engine", "https://duckduckgo.com/?q={q}")
    first.set_setting("custom_key", {"nested": [1, 2]})

    second = dd.DailyDriverStore(str(profile))
    assert second.get_setting("search_engine") == "https://duckduckgo.com/?q={q}"
    assert second.get_setting("custom_key") == {"nested": [1, 2]}
    assert second.get_setting("startup") == "restore"


def test_history_order_dedupe_cap_query_clear(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    store = dd.DailyDriverStore(str(profile))

    store.record_visit("https://a.example/one", "Alpha")
    store.record_visit("https://b.example/two", "Beta")
    items = store.list_history()
    assert [i["url"] for i in items] == ["https://b.example/two", "https://a.example/one"]
    assert set(items[0]) == {"url", "title", "ts"}

    # Consecutive identical URL within the window collapses into one entry.
    store.record_visit("https://b.example/two", "Beta updated")
    items = store.list_history()
    assert len(items) == 2
    assert items[0]["title"] == "Beta updated"

    # Same URL after the window is a new entry.
    store._history[0]["ts"] -= 120
    store.record_visit("https://b.example/two", "Beta later")
    assert len(store.list_history()) == 3

    # Non-consecutive duplicates are kept.
    store.record_visit("https://a.example/one")
    assert len(store.list_history()) == 4

    # Query is a case-insensitive substring on url or title.
    assert [i["url"] for i in store.list_history(query="ALPHA")] == ["https://a.example/one"]
    assert [i["url"] for i in store.list_history(query="example/two")] == [
        "https://b.example/two",
        "https://b.example/two",
    ]

    # Limit applies after filtering.
    assert len(store.list_history(limit=2)) == 2
    assert store.list_history(limit=0) == []

    # Cap (lowered for the test) drops the oldest entries.
    monkeypatch.setattr(dd, "HISTORY_LIMIT", 3)
    store.record_visit("https://c.example/three")
    capped = store.list_history()
    assert len(capped) == 3
    assert capped[0]["url"] == "https://c.example/three"

    store.clear_history()
    assert store.list_history() == []
    assert dd.DailyDriverStore(str(profile)).list_history() == []


def test_permissions_normalize_set_get_invalid_clear(tmp_path):
    profile = tmp_path / "profile"
    store = dd.DailyDriverStore(str(profile))

    assert store.permission_for("https://meet.google.com", "camera") is None
    store.set_permission("HTTPS://Meet.Google.com/some/path/", "Camera", "allow")
    assert store.permission_for("https://meet.google.com", "camera") == "allow"
    assert store.permission_for("https://meet.google.com/", "CAMERA") == "allow"

    store.set_permission("https://meet.google.com", "camera", "block")
    assert store.permission_for("https://meet.google.com", "camera") == "block"

    with pytest.raises(ValueError):
        store.set_permission("https://meet.google.com", "camera", "maybe")
    assert store.permission_for("https://meet.google.com", "camera") == "block"

    reloaded = dd.DailyDriverStore(str(profile))
    assert reloaded.permission_for("https://meet.google.com", "camera") == "block"

    store.clear_permissions()
    assert store.permission_for("https://meet.google.com", "camera") is None
    assert dd.DailyDriverStore(str(profile)).permission_for("https://meet.google.com", "camera") is None


def test_download_upsert_list_limit_cap_clear(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    first_path = str(tmp_path / "a.zip")
    second_path = str(tmp_path / "b.zip")
    store = dd.DailyDriverStore(str(profile))

    store.record_download("https://x.example/a.zip", first_path, "in_progress", 100, 10)
    store.record_download("https://x.example/b.zip", second_path, "completed", 200, 200)
    items = store.list_downloads()
    assert [i["path"] for i in items] == [second_path, first_path]
    assert set(items[0]) == {"url", "path", "state", "ts", "bytes_total", "bytes_received"}

    # Same path updates the existing entry and moves it to the front.
    store.record_download("https://x.example/a.zip", first_path, "completed", 100, 100)
    items = store.list_downloads()
    assert len(items) == 2
    assert items[0]["path"] == first_path
    assert items[0]["state"] == "completed"
    assert items[0]["bytes_received"] == 100

    assert len(store.list_downloads(limit=1)) == 1
    assert store.list_downloads(limit=0) == []

    # Cap (lowered for the test) keeps only the newest entries.
    monkeypatch.setattr(dd, "DOWNLOAD_LIMIT", 3)
    for index in range(4):
        store.record_download("https://x.example/c", str(tmp_path / f"c{index}.bin"), "completed")
    capped = store.list_downloads()
    assert len(capped) == 3
    assert capped[0]["path"] == str(tmp_path / "c3.bin")

    reloaded = dd.DailyDriverStore(str(profile))
    assert len(reloaded.list_downloads()) == 3

    store.clear_downloads()
    assert store.list_downloads() == []
    assert dd.DailyDriverStore(str(profile)).list_downloads() == []


def test_storage_files_are_atomic_and_valid_json(tmp_path):
    profile = tmp_path / "profile"
    store = dd.DailyDriverStore(str(profile))
    store.set_setting("startup", "home")
    store.record_visit("https://example.com", "Example")
    store.set_permission("https://example.com", "camera", "allow")
    store.record_download("https://example.com/f", str(tmp_path / "f.bin"), "completed", 1, 1)

    storage = profile / "daily_driver"
    for name in ("settings.json", "history.json", "permissions.json", "downloads.json"):
        path = storage / name
        assert path.is_file()
        with open(path, encoding="utf-8") as fh:
            json.load(fh)

    leftovers = [p.name for p in storage.iterdir() if p.name.startswith(".tmp-")]
    assert leftovers == []


def test_thread_safety_smoke(tmp_path):
    profile = tmp_path / "profile"
    store = dd.DailyDriverStore(str(profile))
    errors = []

    def worker(worker_id):
        try:
            for index in range(50):
                store.record_visit(f"https://t.example/{worker_id}/{index}", f"T{worker_id}-{index}")
        except Exception as exc:  # pragma: no cover - only on a real race
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(store.list_history(limit=1000)) == 200
    assert len(dd.DailyDriverStore(str(profile)).list_history(limit=1000)) == 200
