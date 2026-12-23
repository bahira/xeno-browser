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


def test_new_defaults_and_setting_validation(tmp_path):
    profile = tmp_path / "profile"
    store = dd.DailyDriverStore(str(profile))

    assert dd.DEFAULT_SETTINGS["ui_sounds"] is True
    assert dd.DEFAULT_SETTINGS["general_autofill"] is True
    assert dd.DEFAULT_SETTINGS["startup"] == "restore"
    assert dd.DEFAULT_SETTINGS["zoom_default"] == 1.0

    store.set_setting("startup", "ask")
    assert store.get_setting("startup") == "ask"
    store.set_setting("startup", "invalid-mode")
    assert store.get_setting("startup") == "restore"

    store.set_setting("zoom_default", -2.0)
    assert store.get_setting("zoom_default") == 1.0
    store.set_setting("zoom_default", 0.05)
    assert store.get_setting("zoom_default") == 0.25
    store.set_setting("zoom_default", 9.9)
    assert store.get_setting("zoom_default") == 5.0
    store.set_setting("zoom_default", float("nan"))
    assert store.get_setting("zoom_default") == 1.0
    store.set_setting("zoom_default", "not-a-number")
    assert store.get_setting("zoom_default") == 1.0

    store.set_setting("search_engine", "https://bad.example/no-placeholder")
    assert store.get_setting("search_engine") == dd.DEFAULT_SETTINGS["search_engine"]
    store.set_setting("home_page", "javascript:alert(1)")
    assert store.get_setting("home_page") == dd.DEFAULT_SETTINGS["home_page"]

    store.set_setting("ui_sounds", 0)
    assert store.get_setting("ui_sounds") is False
    store.set_setting("general_autofill", 0)
    assert store.get_setting("general_autofill") is False


def test_list_and_remove_permissions_downloads_and_history(tmp_path):
    profile = tmp_path / "profile"
    store = dd.DailyDriverStore(str(profile))

    store.set_permission("https://b.example:8443/path", "microphone", "block")
    store.set_permission("https://a.example:443/path", "notifications", "allow")
    store.set_permission("https://a.example/", "camera", "allow")

    listed = store.list_permissions()
    assert listed == [
        {"origin": "https://a.example", "kind": "camera", "decision": "allow"},
        {"origin": "https://a.example", "kind": "notifications", "decision": "allow"},
        {"origin": "https://b.example:8443", "kind": "microphone", "decision": "block"},
    ]
    assert store.remove_permission("https://b.example:8443", "microphone") is True
    assert store.remove_permission("https://b.example:8443", "microphone") is False
    assert dd.DailyDriverStore(str(profile)).permission_for("https://b.example:8443", "microphone") is None

    p1 = str(tmp_path / "one.bin")
    p2 = str(tmp_path / "two.bin")
    store.record_download("https://x.example/one.bin", p1, "completed", 10, 10)
    store.record_download("https://x.example/two.bin", p2, "in_progress", 100, 50)
    assert store.remove_download(p1) is True
    assert store.remove_download(p1) is False
    assert [d["path"] for d in dd.DailyDriverStore(str(profile)).list_downloads()] == [p2]

    store.record_visit("https://h1.example", "H1")
    store.record_visit("https://h2.example", "H2")
    store._history[0]["ts"] -= 120
    store.record_visit("https://h2.example", "H2 later")
    latest_ts = store.list_history()[0]["ts"]
    assert store.remove_history_entry("https://h2.example", ts=latest_ts) == 1
    assert len([e for e in store.list_history() if e["url"] == "https://h2.example"]) == 1
    assert store.remove_history_entry("https://h1.example") == 1
    assert store.remove_history_entry("https://missing.example") == 0


def test_normalize_origin_ports_and_corrupt_json_handling(tmp_path):
    assert dd.normalize_origin("https://Example.COM:443/a/b?c=1") == "https://example.com"
    assert dd.normalize_origin("http://Example.COM:80/a") == "http://example.com"
    assert dd.normalize_origin("http://localhost:8780/foo") == "http://localhost:8780"
    assert dd.normalize_origin("https://intranet:8443/path") == "https://intranet:8443"
    assert dd.normalize_origin("") == ""

    profile = tmp_path / "corrupt"
    storage = profile / "daily_driver"
    storage.mkdir(parents=True)
    for name in ("settings.json", "history.json", "permissions.json", "downloads.json"):
        (storage / name).write_text("{not valid json", encoding="utf-8")

    store = dd.DailyDriverStore(str(profile))
    assert store.all_settings() == dd.DEFAULT_SETTINGS
    assert store.list_history() == []
    assert store.list_permissions() == []
    assert store.list_downloads() == []

    # Wrong top-level JSON types also fall back safely.
    (storage / "settings.json").write_text('["bad"]', encoding="utf-8")
    (storage / "history.json").write_text('{"bad": 1}', encoding="utf-8")
    (storage / "permissions.json").write_text('"bad"', encoding="utf-8")
    (storage / "downloads.json").write_text("123", encoding="utf-8")
    store2 = dd.DailyDriverStore(str(profile))
    assert store2.all_settings() == dd.DEFAULT_SETTINGS
    assert store2.list_history() == []
    assert store2.list_permissions() == []
    assert store2.list_downloads() == []
