"""Tests for xeno_smart_ux.py (v8.1)."""

from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_smart_ux as ux


def test_eval_omnibox_instant():
    assert ux.eval_omnibox_instant("2 + 3 * (4 ^ 2)")["result"] == "50"  # type: ignore[index]
    assert ux.eval_omnibox_instant("10 % 3")["result"] == "1"  # type: ignore[index]
    assert ux.eval_omnibox_instant("0xff to dec")["result"] == "255"  # type: ignore[index]
    assert ux.eval_omnibox_instant("255 to hex")["result"] == "0xff"  # type: ignore[index]
    assert ux.eval_omnibox_instant("42 to bin")["result"] == "0b101010"  # type: ignore[index]
    assert ux.eval_omnibox_instant("15% of 240")["result"] == "36"  # type: ignore[index]
    assert ux.eval_omnibox_instant("100 c to f")["result"] == "212 f"  # type: ignore[index]
    assert ux.eval_omnibox_instant("32 px to rem")["result"] == "2 rem"  # type: ignore[index]
    assert ux.eval_omnibox_instant("2 gb to mb")["result"] == "2048 mb"  # type: ignore[index]
    assert ux.eval_omnibox_instant("1 / 0") is None
    assert ux.eval_omnibox_instant("__import__('os').system('echo x')") is None
    assert ux.eval_omnibox_instant("hello world") is None


def test_frecency_and_ranking():
    recent = ux.score_frecency(visits=10, age_hours=1.0, typed=True, bookmarked=True)
    stale = ux.score_frecency(visits=10, age_hours=1000.0, typed=False, bookmarked=False)
    assert recent > stale > 0.0

    items = [
        {"url": "https://old.example/", "title": "Old Docs", "visits": 2, "age_hours": 800},
        {"url": "https://docs.python.org/", "title": "Python Docs", "visits": 20, "age_hours": 1, "typed": True},
        {"url": "https://other.example/", "title": "Unrelated", "visits": 100, "age_hours": 0.5},
    ]
    ranked = ux.rank_omnibox_frecency(items, query="docs", limit=5)
    assert len(ranked) == 2
    assert ranked[0]["url"] == "https://docs.python.org/"
    assert ranked[0]["frecency"] > ranked[1]["frecency"]


def test_should_exempt_from_sleep():
    for url in (
        "http://localhost:8780/",
        "http://127.0.0.1:3000/app",
        "http://[::1]:5173/",
        "https://meet.google.com/abc-defg-hij",
        "https://discord.com/channels/@me",
        "https://teams.microsoft.com/",
    ):
        assert ux.should_exempt_from_sleep(url) is True, url
    assert ux.should_exempt_from_sleep("https://news.ycombinator.com/") is False
    assert ux.should_exempt_from_sleep("https://my.internal.corp/app", ["*.internal.corp"]) is True


def test_unwrap_redirect_url():
    assert ux.unwrap_redirect_url(
        "https://www.google.com/url?q=https%3A%2F%2Fexample.com%2Farticle&sa=U"
    ) == ("https://example.com/article", True)
    assert ux.unwrap_redirect_url(
        "https://l.facebook.com/l.php?u=https%3A%2F%2Fexample.org%2Fpage"
    ) == ("https://example.org/page", True)
    assert ux.unwrap_redirect_url(
        "https://out.reddit.com/?url=https%3A%2F%2Frust-lang.org%2F"
    ) == ("https://rust-lang.org/", True)
    assert ux.unwrap_redirect_url(
        "https://nam01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fdocs.rs%2F"
    ) == ("https://docs.rs/", True)
    assert ux.unwrap_redirect_url(
        "https://www.youtube.com/redirect?q=https%3A%2F%2Fgithub.com%2F"
    ) == ("https://github.com/", True)

    # Refuse non-http(s) unwrapped target!
    bad = "https://www.google.com/url?q=javascript%3Aalert(1)"
    assert ux.unwrap_redirect_url(bad) == (bad, False)
    assert ux.unwrap_redirect_url("https://example.com/clean") == ("https://example.com/clean", False)


def test_download_categorizer_and_collision(tmp_path):
    assert ux.categorize_download("paper.PDF") == "documents"
    assert ux.categorize_download("photo.webp") == "images"
    assert ux.categorize_download("clip.mp4") == "videos"
    assert ux.categorize_download("song.flac") == "audio"
    assert ux.categorize_download("bundle.tar.gz") == "archives"
    assert ux.categorize_download("main.rs") == "code"
    assert ux.categorize_download("setup.exe") == "installers"
    assert ux.categorize_download("dump.json") == "data"
    assert ux.categorize_download("mystery.bin") == "other"

    p0 = ux.resolve_download_collision(str(tmp_path), "../evil/report.pdf")
    assert os.path.basename(p0) == "report.pdf"
    (tmp_path / "report.pdf").write_bytes(b"1")
    p1 = ux.resolve_download_collision(str(tmp_path), "report.pdf")
    assert os.path.basename(p1) == "report (1).pdf"
    (tmp_path / "report (1).pdf").write_bytes(b"2")
    p2 = ux.resolve_download_collision(str(tmp_path), "report.pdf")
    assert os.path.basename(p2) == "report (2).pdf"


def test_form_draft_store_private_refusal_and_ttl(tmp_path):
    now = [1000.0]
    path = tmp_path / "drafts.json"
    store = ux.FormDraftStore(str(path), ttl_seconds=60.0, clock=lambda: now[0])

    # Strictly refuses private windows
    assert store.save_draft("https://example.com", "comment", "secret", in_private=True) is False
    assert store.get_draft("https://example.com", "comment") is None
    assert not path.exists()

    assert store.save_draft("https://example.com", "comment", "hello draft", in_private=False) is True
    assert store.get_draft("https://example.com", "comment") == "hello draft"
    assert store.get_draft("https://example.com", "comment", in_private=True) is None

    # TTL expiry
    now[0] += 61.0
    assert store.get_draft("https://example.com", "comment") is None
    assert store.list_drafts() == []


def test_build_clean_print_css():
    css = ux.build_clean_print_css()
    assert "@media print" in css
    assert "display: none !important" in css
    assert ".sidebar" in css


def test_versioned_json_store_migration_and_bak_recovery(tmp_path):
    path = tmp_path / "state.json"
    store = ux.VersionedJsonStore(
        str(path),
        schema_version=2,
        default_factory=lambda: {"items": []},
        migrations={1: lambda d: {"items": d.get("old_items", []), "schema_version": 2}},
    )
    # Seed v1 file
    path.write_text('{"schema_version": 1, "old_items": ["a", "b"]}', encoding="utf-8")
    loaded = store.load()
    assert loaded["schema_version"] == 2
    assert loaded["items"] == ["a", "b"]

    store.save({"items": ["x", "y"]})
    assert os.path.isfile(store.backup_path)
    store.save({"items": ["final"]})

    # Corrupt primary file -> recover automatically from .bak
    path.write_text("{CORRUPT!!!", encoding="utf-8")
    recovered = store.load()
    assert store.recovered_from_backup is True
    assert recovered["items"] == ["x", "y"]


def test_event_bus_and_perf_telemetry():
    bus = ux.EventBus()
    seen: list[object] = []

    def bad_handler(_payload: object) -> None:
        raise RuntimeError("boom")

    tok = bus.subscribe("nav", bad_handler)
    bus.subscribe("nav", seen.append)
    ok = bus.emit("nav", {"url": "https://example.com"})
    assert ok == 1
    assert seen == [{"url": "https://example.com"}]
    assert len(bus.last_errors) == 1
    assert bus.unsubscribe(tok) is True
    assert bus.emit("nav", "second") == 1

    tel = ux.PerfTelemetry(capacity=5)
    for v in (10.0, 20.0, 30.0, 40.0, 50.0, 60.0):
        tel.record("fetch_ms", v)
    st = tel.stats("fetch_ms")
    assert st["count"] == 5  # bounded ring buffer dropped 10.0
    assert st["p50"] == 40.0
    assert st["max"] == 60.0
    assert st["p95"] >= st["p50"]
    assert st["p99"] >= st["p95"]


def test_extract_structured_page_and_run_recipe():
    page_html = """
    <html><head>
      <title>XENO Test Page</title>
      <meta name="description" content="Sample description">
      <meta property="og:title" content="OG XENO">
      <link rel="canonical" href="https://example.com/canonical">
      <link rel="alternate" type="application/rss+xml" title="News" href="/feed.xml">
      <script type="application/ld+json">{"@type": "Article", "name": "Hello"}</script>
      <script type="application/ld+json">{bad json</script>
    </head><body>
      <a href="/about">About</a>
      <a href="javascript:alert(1)">Bad</a>
      <table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
    </body></html>
    """
    data = ux.extract_structured_page(page_html, base_url="https://example.com/docs/")
    assert data["title"] == "XENO Test Page"
    assert data["description"] == "Sample description"
    assert data["canonical"] == "https://example.com/canonical"
    assert data["og"]["og:title"] == "OG XENO"
    assert data["json_ld"] == [{"@type": "Article", "name": "Hello"}]
    assert data["feeds"] == [{"title": "News", "type": "application/rss+xml", "url": "https://example.com/feed.xml"}]
    assert data["tables"] == [[["A", "B"], ["1", "2"]]]
    assert data["links"] == ["https://example.com/about"]

    recipe_out = ux.run_recipe(
        {
            "name": "audit-and-extract",
            "steps": ["strip_tracking", "extract_structured", "extract_links", "extract_tables", "redact_secrets", "security_audit"],
        },
        page_html + " token=ghp_1234567890abcdefghijklmnop",
        url="https://www.google.com/url?q=https%3A%2F%2Fexample.com%2F%3Futm_source%3Dx%26keep%3D1",
    )
    assert recipe_out["ok"] is True
    assert recipe_out["url"] == "https://example.com/?keep=1"
    assert recipe_out["results"]["redact_secrets"]["redactions"] == 1
    assert "ghp_1234567890" not in recipe_out["results"]["redact_secrets"]["text"]
    assert recipe_out["results"]["security_audit"]["firewall"] == [True, "ok"]

    with pytest.raises(ValueError, match="Unknown recipe step"):
        ux.run_recipe({"steps": ["eval_python"]}, page_html)


def test_build_diagnostics_html_escapes_and_csp():
    html_doc = ux.build_diagnostics_html({
        "status": "ok",
        "xss<key>": '<script>alert("xss")</script>',
    })
    assert "Content-Security-Policy" in html_doc
    assert "default-src 'none'" in html_doc
    assert "<script>alert" not in html_doc
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html_doc
    assert "#e0b05c" in html_doc or "#d4a359" in html_doc
