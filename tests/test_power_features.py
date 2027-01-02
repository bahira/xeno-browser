"""Tests for xeno_power_features.py — bangs, reading list, bookmarks, snapshots, notes,
tab helpers, NTP HTML, force-dark, QR SVG, safe RSS/Atom parser, viewer HTML & catalog."""

from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_power_features as pf


def test_search_bangs_engine_defaults_custom_and_persistence(tmp_path):
    path = tmp_path / "bangs.json"
    eng = pf.SearchBangsEngine(storage_path=str(path))
    for b in ("!gh", "!w", "!yt", "!mdn", "!so", "!ddg", "!g", "!py", "!rs", "!npm", "!cr", "!arxiv", "!maps"):
        assert b in eng.list_bangs()

    assert eng.resolve_bang("!gh xeno browser") == "https://github.com/search?q=xeno+browser"
    assert eng.resolve_bang("rust vec !rs") == "https://doc.rust-lang.org/std/?search=rust+vec"
    assert eng.resolve_bang("plain query without bang") is None
    assert eng.resolve_bang("!unknown term") is None

    eng.add_bang("docs", "https://docs.example.com/?s={query}")
    assert eng.resolve_bang("!docs hello world") == "https://docs.example.com/?s=hello+world"

    reloaded = pf.SearchBangsEngine(storage_path=str(path))
    assert reloaded.resolve_bang("!docs persisted") == "https://docs.example.com/?s=persisted"
    assert reloaded.remove_bang("!docs") is True
    assert reloaded.remove_bang("!docs") is False

    with pytest.raises(ValueError):
        eng.add_bang("!bad", "javascript:alert('{query}')")
    with pytest.raises(ValueError):
        eng.add_bang("!noplaceholder", "https://example.com/")


def test_reading_list_store_persistence(tmp_path):
    path = tmp_path / "reading_list.json"
    rl = pf.ReadingListStore(str(path))
    a1 = rl.add("https://example.com/post-1", title="Post 1", excerpt="Hello", tags=["Python", "Dev"])
    rl.add("https://example.com/post-2", title="Post 2", tags=["rust"])
    assert len(rl.list_articles()) == 2
    assert len(rl.list_articles(tag="python")) == 1
    assert len(rl.list_articles(query="hello")) == 1

    assert rl.mark_read(a1["id"], True) is True
    assert len(rl.list_articles(unread_only=True)) == 1

    reloaded = pf.ReadingListStore(str(path))
    assert len(reloaded.list_articles()) == 2
    assert reloaded.delete(a1["id"]) is True
    assert len(reloaded.list_articles()) == 1


def test_bookmark_folder_tree_and_migration(tmp_path):
    path = tmp_path / "bookmarks.json"
    tree = pf.BookmarkFolderTree(str(path))
    dev = tree.add_folder("Dev")
    sub = tree.add_folder("Python", parent_id=dev["id"])
    bm = tree.add_bookmark("https://docs.python.org/3/", title="Python Docs", folder_id=sub["id"])

    # Cycle protection
    with pytest.raises(ValueError):
        tree.move_folder(dev["id"], sub["id"])

    assert tree.move_bookmark(bm["id"], dev["id"]) is True
    assert len(tree.search("python")) == 1

    migrated = tree.migrate_flat_bookmarks([
        {"url": "https://docs.python.org/3/", "title": "Dup"},  # duplicate skipped
        {"url": "https://example.com/a", "title": "Example A", "folder": "News"},
        {"url": "javascript:alert(1)", "title": "Unsafe"},  # unsafe skipped
        {"url": "https://example.com/b", "title": "Example B"},
    ])
    assert migrated == 2

    reloaded = pf.BookmarkFolderTree(str(path))
    root = reloaded.get_tree()
    assert len(root["folders"]) >= 3
    assert reloaded.delete_folder(dev["id"], recursive=True) is True
    assert reloaded.delete_folder(pf.BookmarkFolderTree.ROOT_ID) is False


def test_session_snapshot_store_and_domain_notes(tmp_path):
    snap_path = tmp_path / "snapshots.json"
    ss = pf.SessionSnapshotStore(str(snap_path))
    s1 = ss.save_snapshot(
        "Morning Research",
        [{"url": "https://github.com", "title": "GH"}, {"url": "https://arxiv.org", "title": "arXiv", "pinned": True}],
        workspace="work",
    )
    assert len(ss.list_snapshots(workspace="work")) == 1
    assert len(ss.list_snapshots(workspace="personal")) == 0

    reloaded_ss = pf.SessionSnapshotStore(str(snap_path))
    restored = reloaded_ss.restore_snapshot(s1["id"])
    assert restored is not None and len(restored["tabs"]) == 2
    assert reloaded_ss.delete_snapshot("Morning Research") is True
    assert reloaded_ss.restore_snapshot(s1["id"]) is None

    notes_path = tmp_path / "notes.json"
    dn = pf.DomainNotesStore(str(notes_path))
    dn.set_note("https://GitHub.com/bahira/xeno", "# Todo\n- check PR")
    dn.set_global_note("Global scratchpad")

    reloaded_dn = pf.DomainNotesStore(str(notes_path))
    assert reloaded_dn.get_note("github.com") == "# Todo\n- check PR"
    assert reloaded_dn.get_global_note() == "Global scratchpad"
    assert len(reloaded_dn.list_notes()) == 1
    assert reloaded_dn.delete_note("https://github.com") is True
    assert reloaded_dn.get_note("github.com") == ""


def test_tab_analysis_helpers():
    tabs = [
        {"url": "https://example.com/a#one", "title": "A1"},
        {"url": "https://example.com/a#two", "title": "A2"},
        {"url": "https://youtube.com/watch?v=123", "title": "YT", "audible": True},
        {"url": "https://news.org/", "title": "News", "discarded": True},
        {"url": "xeno://newtab", "title": "NTP", "memory_mb": 20},
    ]
    dups = pf.find_duplicate_tabs(tabs)
    assert len(dups) == 1 and len(dups[0]) == 2
    grouped = pf.group_tabs_by_domain(tabs)
    assert len(grouped["example.com"]) == 2
    assert "internal" in grouped
    assert len(pf.list_audio_tabs(tabs)) == 1
    # 120 + 120 + 240 + 8 + 20 = 508.0
    assert pf.estimate_tab_memory_mb(tabs) == 508.0


def test_speed_dial_ntp_html_and_force_dark():
    doc = pf.build_speed_dial_ntp_html(
        tiles=[
            {"title": '<script>alert(1)</script>', "url": "https://example.com/?a=1&b=2"},
            {"title": "Bad", "url": "javascript:alert(1)"},
        ],
        stats={"Blocked": 42, "<XSS>": '<b>1</b>'},
        recent_tabs=[{"title": "Tab & Co", "url": "https://github.com"}],
        theme="obsidian",
    )
    assert "<script>alert(1)</script>" not in doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in doc
    assert "javascript:alert(1)" not in doc
    assert "&lt;XSS&gt;" in doc
    # Zero external URLs loaded in stylesheets/scripts
    assert "<script src=" not in doc
    assert "<link rel=\"stylesheet\"" not in doc

    css = pf.build_force_dark_css()
    assert "invert(" in css and "img" in css and "video" in css and "svg" in css
    js_on = pf.build_force_dark_toggle_js(True)
    js_off = pf.build_force_dark_toggle_js(False)
    assert "xeno-force-dark" in js_on and "createElement('style')" in js_on
    assert "removeChild" in js_off


def _has_finder_pattern(matrix: list[list[bool]], top: int, left: int) -> bool:
    for r in range(7):
        for c in range(7):
            expected = r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4)
            if matrix[top + r][left + c] != expected:
                return False
    return True


def test_qr_code_svg_and_matrix_structure():
    # Known ISO/IEC 18004 format info vector for ECC=L, mask=0
    assert pf._qr_format_bits(0) == 0x77C4

    for sample, expected_size in [
        ("hello", 21),                  # v1
        ("https://example.com/12345", 25),  # v2
        ("A" * 100, 37),                # v5
        ("B" * 120, 41),                # v6 (2 RS blocks)
    ]:
        mat = pf.encode_qr_matrix(sample)
        assert len(mat) == expected_size and all(len(row) == expected_size for row in mat)
        assert _has_finder_pattern(mat, 0, 0)
        assert _has_finder_pattern(mat, 0, expected_size - 7)
        assert _has_finder_pattern(mat, expected_size - 7, 0)

    svg = pf.generate_qr_svg("https://xeno.browser/", box_size=4, border=2)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert root.attrib["role"] == "img"
    assert len(list(root)) == 2  # background rect + merged path

    with pytest.raises(ValueError):
        pf.generate_qr_svg("")
    with pytest.raises(ValueError):
        pf.generate_qr_svg("X" * 200)


def test_parse_feed_xml_rss_atom_and_xxe_rejection():
    rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <title>XENO News</title>
      <link>https://xeno.example/</link>
      <description>Updates</description>
      <item><title>v8</title><link>https://xeno.example/v8</link><description>Release</description><pubDate>2027-01-01</pubDate></item>
      <item><title>bad</title><link>javascript:alert(1)</link><description>x</description></item>
    </channel></rss>"""
    parsed_rss = pf.parse_feed_xml(rss, max_items=10)
    assert parsed_rss["format"] == "rss"
    assert parsed_rss["title"] == "XENO News"
    assert len(parsed_rss["items"]) == 2
    assert parsed_rss["items"][1]["link"] == ""  # javascript: link neutralized

    atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>Atom Feed</title>
      <link href="https://atom.example/"/>
      <entry><id>1</id><title>Entry 1</title><link href="https://atom.example/1"/><summary>Hi</summary><updated>2027-01-02</updated></entry>
      <entry><id>2</id><title>Entry 2</title><link href="https://atom.example/2"/></entry>
    </feed>"""
    parsed_atom = pf.parse_feed_xml(atom, max_items=1)
    assert parsed_atom["format"] == "atom"
    assert len(parsed_atom["items"]) == 1
    assert parsed_atom["items"][0]["link"] == "https://atom.example/1"

    xxe = '<!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]><rss><channel><title>&xxe;</title></channel></rss>'
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        pf.parse_feed_xml(xxe)


def test_format_json_markdown_site_info_and_shortcuts():
    json_html = pf.format_json_or_markdown_html('{"k":"<script>x</script>"}', "json")
    assert "<script>x</script>" not in json_html
    assert "&lt;script&gt;x&lt;/script&gt;" in json_html

    bad_json_html = pf.format_json_or_markdown_html("{bad", "json")
    assert "Invalid JSON" in bad_json_html

    md_html = pf.format_json_or_markdown_html(
        "# Title\n\n- <img src=x onerror=alert(1)>\n- [OK](https://example.com) and [Bad](javascript:1)\n\n```py\nprint('<hi>')\n```",
        "markdown",
    )
    assert "<img src=x" not in md_html
    assert "javascript:1" not in md_html
    assert "<h1>Title</h1>" in md_html
    assert "https://example.com" in md_html

    info = pf.build_site_info_summary(
        "https://duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion/search",
        blocked_count=7,
        adblock_paused=False,
        permissions={"camera": "block"},
        zoom=1.25,
        force_dark=True,
        tracker_stripped=3,
    )
    assert info["is_onion"] is True and info["is_secure"] is True
    assert info["blocked_count"] == 7 and info["tracker_stripped"] == 3
    assert info["gpc_enabled"] is True and info["zoom"] == 1.25

    all_keys = [item["keys"] for cat in pf.SHORTCUTS_CATALOG for item in cat["items"]]
    assert "Ctrl+/" in all_keys
    assert "Ctrl+L" in all_keys
    assert "Ctrl+Shift+M" in all_keys
