"""Tests for xeno_adblock.py v2 — EasyList compiler, allowlist, custom rules, event log & cosmetic CSS."""

from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_adblock as ab


def test_easylist_compiler_rules_exceptions_and_third_party():
    rules = [
        "! comment line",
        "# hash comment line",
        "||ads.example.com^",
        "@@||safe.ads.example.com^",
        "||tracker.test^$third-party",
        "||cdn-static.test^$domain=news.example|~exempt.example",
        "##.global-ad",
        "example.com##.site-banner",
        "example.com##.bad { background: url(evil); }",  # must be rejected as unsafe CSS
        "example.com#@#.ignored-exception",
    ]
    net, cos = ab.compile_easylist_rules(rules)
    assert len(net) == 4
    # Unsafe CSS rule and #@# exception must not appear in cosmetic rules
    assert [c.selector for c in cos] == [".global-ad", ".site-banner"]

    eng = ab.AdblockEngine(rules, use_builtin_filter=False)
    assert eng.should_block_url("https://ads.example.com/banner.js", "https://news.example/") is True
    assert eng.should_block_url("https://sub.ads.example.com/p", "https://news.example/") is True
    # Exception overrides block rule
    assert eng.should_block_url("https://safe.ads.example.com/ok.js", "https://news.example/") is False
    # $third-party compares request host vs document host
    assert eng.should_block_url("https://tracker.test/pixel", "https://news.example/") is True
    assert eng.should_block_url("https://tracker.test/pixel", "https://tracker.test/home") is False
    assert eng.should_block_url("https://tracker.test/pixel", "https://sub.tracker.test/home") is False
    # $domain= scoping
    assert eng.should_block_url("https://cdn-static.test/a.js", "https://news.example/") is True
    assert eng.should_block_url("https://cdn-static.test/a.js", "https://other.example/") is False

    # Module-level helper uses engine parameter
    assert ab.should_block_url("https://ads.example.com/x", "https://news.example/", engine=eng) is True
    assert ab.should_block_url("https://example.org/clean", "https://news.example/", engine=eng) is False


def test_per_site_allowlist_and_json_persistence(tmp_path):
    state_file = tmp_path / "adblock_state.json"
    eng = ab.AdblockEngine(["||doubleclick.net^", "##.ad-box", "news.org##.promo"], state_path=str(state_file))

    assert eng.should_block_url("https://doubleclick.net/ad.js", "https://news.org/article") is True
    assert eng.pause_site("https://News.ORG/page") == "news.org"
    assert eng.is_site_paused("https://sub.news.org/") is True
    assert eng.should_block_url("https://doubleclick.net/ad.js", "https://news.org/article") is False
    # Cosmetic CSS also disabled when paused
    assert eng.build_cosmetic_css("news.org") == ""
    # Dangerous schemes remain blocked even when site is paused
    assert eng.should_block_url("javascript:alert(1)", "https://news.org/") is True
    assert eng.should_block_url("data:text/html,<script>1</script>", "https://news.org/") is True

    # Custom rules persist across restart
    assert eng.add_custom_rule("||evil-tracker.io^") is True
    assert eng.add_custom_rule("||evil-tracker.io^") is False
    assert eng.add_custom_rule("! comment only") is False
    assert eng.add_custom_rule("example.com##.x { color: red; }") is False

    reloaded = ab.AdblockEngine(["||doubleclick.net^", "##.ad-box", "news.org##.promo"], state_path=str(state_file))
    assert reloaded.list_paused_sites() == ["news.org"]
    assert reloaded.list_custom_rules() == ["||evil-tracker.io^"]
    assert reloaded.should_block_url("https://evil-tracker.io/t", "https://other.org/") is True

    assert reloaded.remove_custom_rule("||evil-tracker.io^") is True
    assert reloaded.remove_custom_rule("||evil-tracker.io^") is False
    assert reloaded.resume_site("news.org") is True
    assert reloaded.resume_site("news.org") is False
    assert reloaded.is_site_paused("news.org") is False
    assert reloaded.should_block_url("https://doubleclick.net/ad.js", "https://news.org/article") is True

    with pytest.raises(ValueError):
        reloaded.pause_site("")


def test_ring_buffer_blocked_log_and_stats():
    eng = ab.AdblockEngine(["||track.example^"], max_log=5, use_builtin_filter=False)
    for i in range(12):
        assert eng.should_block_url(f"https://track.example/e{i}", "https://site.org/", record=True) is True

    log = eng.get_blocked_log()
    assert len(log) == 5
    # Newest first
    assert log[0]["url"] == "https://track.example/e11"
    assert log[-1]["url"] == "https://track.example/e7"
    assert len(eng.get_blocked_log(limit=2)) == 2

    stats = eng.get_stats()
    assert stats["total_blocked"] == 12
    assert stats["log_size"] == 5
    assert stats["log_capacity"] == 5

    eng.clear_blocked_log()
    assert eng.get_blocked_log() == []


def test_build_cosmetic_css_scoping_and_dedupe():
    eng = ab.AdblockEngine(
        [
            "##.ad-global",
            "##.ad-global",
            "news.com##.paywall-nag",
            "~good.org##.generic-ad",
            "example.com##div.promo > span",
        ],
        use_builtin_filter=False,
    )
    css_news = eng.build_cosmetic_css("https://www.news.com/story")
    assert ".ad-global" in css_news
    assert css_news.count(".ad-global") == 1
    assert ".paywall-nag" in css_news
    assert ".generic-ad" in css_news
    assert "{ display: none !important; }" in css_news

    css_good = eng.build_cosmetic_css("good.org")
    assert ".ad-global" in css_good
    assert ".generic-ad" not in css_good
    assert ".paywall-nag" not in css_good

    # Unsafe '>' is rejected by strict selector filter
    css_ex = eng.build_cosmetic_css("example.com")
    assert "div.promo > span" not in css_ex

    # Module-level wrapper works
    default_css = ab.build_cosmetic_css("example.com")
    assert ".ad-banner" in default_css
    assert "{ display: none !important; }" in default_css


def test_backward_compatibility_existing_api():
    assert ab.is_blocked_url("https://doubleclick.net/ad") is True
    assert ab.is_blocked_url("https://github.com/bahira/xeno-browser") is False
    assert ab.extract_youtube_id("https://youtu.be/aircAruvnKk") == "aircAruvnKk"
    assert ab.extract_vimeo_id("https://vimeo.com/12345678") == "12345678"
    assert ab.classify_media_url("https://example.com/movie.mp4")["kind"] == "video"
