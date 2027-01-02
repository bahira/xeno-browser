"""Comprehensive tests for xeno_workspace_ux_v11.py and strict CSP in xeno_power_features.py."""

from __future__ import annotations

import base64
import datetime
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_power_features as pf
import xeno_workspace_ux_v11 as ux

STRICT_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
)

XSS_PAYLOADS = (
    "<script>alert(1)</script>",
    "</style><img src=x onerror=alert(1)>",
    '<svg onload="alert(1)"><text>hi</text></svg>',
    'javascript:alert(1)',
)


def _assert_csp_and_no_xss(doc: str) -> None:
    assert STRICT_CSP_META in doc
    low = doc.lower()
    assert "<script" not in low
    assert "onerror=" not in low
    assert "onload=" not in low
    assert "<iframe" not in low
    assert "<svg" not in low
    assert 'href="javascript:' not in low
    assert "href='javascript:" not in low


# ---------------------------------------------------------------------------
# Direct CSP meta additions in xeno_power_features.py
# ---------------------------------------------------------------------------


def test_power_features_emit_literal_strict_csp_meta() -> None:
    ntp = pf.build_speed_dial_ntp_html(
        tiles=[{"title": "Docs", "url": "https://example.com"}],
        stats={"Blocked": 10},
        recent_tabs=[{"title": "Tab", "url": "https://example.org"}],
        theme="obsidian",
    )
    assert STRICT_CSP_META in ntp

    json_doc = pf.format_json_or_markdown_html('{"ok": true}', "json")
    assert STRICT_CSP_META in json_doc

    md_doc = pf.format_json_or_markdown_html("# Hello\n\nworld", "markdown")
    assert STRICT_CSP_META in md_doc


# ---------------------------------------------------------------------------
# Workspaces & Tabs (#122 - #139)
# ---------------------------------------------------------------------------


def test_tab_auto_archiver(tmp_path) -> None:
    path = tmp_path / "archiver.json"
    arch = ux.TabAutoArchiver(max_idle_seconds=3600.0, storage_path=str(path), exempt_domains=["docs.example.com"])
    now = 10_000.0
    tabs = [
        {"id": "stale", "url": "https://news.example.com/1", "title": "Old", "last_active_at": now - 7200},
        {"id": "fresh", "url": "https://news.example.com/2", "title": "New", "last_active_at": now - 600},
        {"id": "pin", "url": "https://old.example.com", "pinned": True, "last_active_at": now - 99999},
        {"id": "aud", "url": "https://media.example.com", "audible": True, "last_active_at": now - 99999},
        {"id": "ex", "url": "https://sub.docs.example.com/ref", "last_active_at": now - 99999},
    ]
    ev = arch.evaluate(tabs, now=now)
    assert [t["id"] for t in ev["to_archive"]] == ["stale"]
    assert len(ev["active"]) == 4

    archived = arch.archive_stale(tabs, now=now)
    assert len(archived) == 1 and archived[0]["id"] == "stale"

    reloaded = ux.TabAutoArchiver(storage_path=str(path))
    assert len(reloaded.list_archived()) == 1
    restored = reloaded.restore("stale")
    assert restored is not None and restored["url"] == "https://news.example.com/1"
    assert reloaded.list_archived() == []

    reloaded.archive_stale(tabs, now=now)
    assert reloaded.prune_archived(max_age_seconds=100.0, now=now + 50.0) == 0
    assert reloaded.prune_archived(max_age_seconds=100.0, now=now + 200.0) == 1


def test_split_grid_layout() -> None:
    g22 = ux.SplitGridLayout("2x2", gap_px=10)
    rects = g22.compute_rects(1010, 610)
    assert len(rects) == 4
    assert rects[0] == {"index": 0, "row": 0, "col": 0, "x": 0, "y": 0, "width": 500, "height": 300}
    assert rects[3] == {"index": 3, "row": 1, "col": 1, "x": 510, "y": 310, "width": 500, "height": 300}
    assert "display: grid" in g22.build_css_grid()

    g3 = ux.SplitGridLayout("3-col", gap_px=6, col_ratios=(1, 2, 1))
    r3 = g3.compute_rects(412, 500)
    assert len(r3) == 3
    assert r3[1]["width"] == 200
    slots = g3.assign_tabs(["a", "b"])
    assert [s["tab_id"] for s in slots] == ["a", "b", None]

    with pytest.raises(ValueError):
        ux.SplitGridLayout("4x4")
    with pytest.raises(ValueError):
        g22.compute_rects(0, 500)
    with pytest.raises(ValueError):
        ux.SplitGridLayout("2x2", gap_px=-1)


def test_scheduled_space_router(tmp_path) -> None:
    path = tmp_path / "router.json"
    router = ux.ScheduledSpaceRouter(default_space="personal", storage_path=str(path))
    r_work = router.add_rule("work", start_time="09:00", end_time="17:00", days=[0, 1, 2, 3, 4], priority=10)
    router.add_rule("deep-focus", start_time="22:00", end_time="06:00", days=[0, 1, 2, 3, 4, 5, 6], priority=5)
    router.add_rule("research", start_time="00:00", end_time="23:59", priority=20, url_patterns=["*.arxiv.org"])

    mon_10 = datetime.datetime(2027, 1, 4, 10, 30)  # Monday
    sat_10 = datetime.datetime(2027, 1, 9, 10, 30)  # Saturday
    tue_02 = datetime.datetime(2027, 1, 5, 2, 0)    # Overnight window
    assert router.resolve_space(mon_10) == "work"
    assert router.resolve_space(sat_10) == "personal"
    assert router.resolve_space(tue_02) == "deep-focus"
    assert router.resolve_space(sat_10, url="https://www.arxiv.org/abs/1234") == "research"

    reloaded = ux.ScheduledSpaceRouter(storage_path=str(path))
    assert reloaded.resolve_space(mon_10) == "work"
    assert reloaded.remove_rule(r_work["id"]) is True
    assert reloaded.resolve_space(mon_10) == "personal"


def test_pinned_favorite_folders(tmp_path) -> None:
    path = tmp_path / "favs.json"
    favs = ux.PinnedFavoriteFolders(storage_path=str(path))
    favs.pin_folder("f1", "Dev", space="work", color="#d4a359")
    favs.pin_folder("f2", "Ops", space="work")
    favs.add_item("f1", "https://github.com", "GitHub")
    with pytest.raises(ValueError):
        favs.add_item("f1", "javascript:alert(1)", "Evil")

    ordered = favs.reorder(["f2", "f1"], space="work")
    assert [f["folder_id"] for f in ordered] == ["f2", "f1"]

    reloaded = ux.PinnedFavoriteFolders(storage_path=str(path))
    assert len(reloaded.list_folders(space="work")[1]["items"]) == 1
    assert reloaded.remove_item("f1", "https://github.com") is True
    assert reloaded.unpin_folder("f2", space="personal") is False
    assert reloaded.unpin_folder("f2", space="work") is True


def test_site_visual_boost_store_css_only(tmp_path) -> None:
    path = tmp_path / "boosts.json"
    store = ux.SiteVisualBoostStore(storage_path=str(path))
    store.set_boost(
        "https://Example.com/article",
        "body { background: #111; }",
        hidden_selectors=[".banner", "#cookie-bar"],
        font_family="Inter",
        font_scale=1.1,
    )
    css = store.compile_css("example.com")
    assert ".banner, #cookie-bar { display: none !important; }" in css
    assert "font-size: 110.0% !important;" in css
    assert "background: #111;" in css

    assert store.toggle("example.com", False) is True
    assert store.compile_css("example.com") == ""

    for bad_css in (
        "body { background: url(javascript:alert(1)); }",
        "body { width: expression(alert(1)); }",
        "@import url(https://evil.test/x.css);",
        "</style><script>alert(1)</script>",
    ):
        with pytest.raises(ValueError):
            store.set_boost("evil.example", bad_css)

    reloaded = ux.SiteVisualBoostStore(storage_path=str(path))
    assert reloaded.get_boost("example.com") is not None
    assert reloaded.delete("example.com") is True


def test_fuzzy_rank_visual_timeline_and_topic_grouping() -> None:
    cmds = [
        {"id": "new_tab", "title": "New Tab", "category": "Tabs", "keys": "Ctrl+T"},
        {"id": "zen", "title": "Toggle Zen Mode", "category": "View", "keys": "F11", "keywords": ["focus"]},
        {"id": "dark", "title": "Force Dark Reader", "category": "Theme"},
    ]
    ranked = ux.fuzzy_rank_commands("zmd", cmds)
    assert ranked and ranked[0]["id"] == "zen"
    assert ranked[0]["match_positions"]
    assert len(ux.fuzzy_rank_commands("", cmds, limit=2)) == 2

    events = [
        {"timestamp": 1_700_000_100, "url": "https://example.com/a", "title": "<script>alert(1)</script>"},
        {"timestamp": 1_700_000_200, "url": "javascript:alert(1)", "title": "Bad"},
        {"timestamp": 1_700_010_000, "url": "https://github.com/xeno", "title": "XENO"},
    ]
    tl = ux.build_visual_timeline(events, bucket_minutes=60, include_html=True)
    assert tl["total_events"] == 3
    assert len(tl["buckets"]) == 2
    _assert_csp_and_no_xss(tl["html"])
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in tl["html"]

    tabs = [
        {"url": "https://docs.python.org/3/library/re.html", "title": "Python regex library docs"},
        {"url": "https://docs.python.org/3/library/json.html", "title": "Python json library docs"},
        {"url": "https://www.rust-lang.org/learn", "title": "Rust programming language guide"},
        {"url": "https://doc.rust-lang.org/book/", "title": "Rust language book tutorial"},
        {"url": "https://weather.example/paris", "title": "Paris weekend forecast"},
    ]
    groups = ux.auto_group_tabs_by_topic(tabs, min_group_size=2)
    assert len(groups) >= 2
    grouped_urls = [{t["url"] for t in g["tabs"]} for g in groups]
    assert any("https://docs.python.org/3/library/re.html" in s and "https://docs.python.org/3/library/json.html" in s for s in grouped_urls)


def test_mru_zen_text_fragment_snooze_sync_tree_webapp_obsidian(tmp_path) -> None:
    # #132 MruTabStack
    mru = ux.MruTabStack(["t1", "t2", "t3"])
    assert mru.current() == "t3"
    mru.visit("t1")
    assert mru.order() == ["t1", "t3", "t2"]
    assert mru.cycle(1) == "t3"
    assert mru.cycle(-1) == "t2"
    mru.sync(["t2", "t4"])
    assert mru.order() == ["t2", "t4"]
    assert ux.MruTabStack.from_list(mru.to_list()).order() == ["t2", "t4"]

    # #133 ZenModeState
    zen = ux.ZenModeState(dim_background=True)
    assert zen.visible_chrome()["tab_bar"] is True
    assert zen.build_css() == ""
    assert zen.toggle() is True
    assert zen.visible_chrome()["tab_bar"] is False
    assert "display: none !important" in zen.build_css()
    assert ux.ZenModeState.from_dict(zen.to_dict()).enabled is True

    # #134 Text Fragments
    url = ux.build_text_fragment_url(
        "https://example.com/article",
        "hello world",
        text_end="goodbye",
        prefix="Start",
        suffix="End",
    )
    parsed = ux.parse_text_fragment(url)
    assert parsed == [{"prefix": "Start", "text_start": "hello world", "text_end": "goodbye", "suffix": "End"}]
    with pytest.raises(ValueError):
        ux.build_text_fragment_url("javascript:alert(1)", "x")

    # #135 TabSnoozeStore
    snooze = ux.TabSnoozeStore(storage_path=str(tmp_path / "snooze.json"))
    item = snooze.snooze("https://example.com/later", "Later", duration="1h", now=1000.0)
    assert snooze.pop_due(now=2000.0) == []
    assert snooze.reschedule(item["id"], 1500.0) is not None
    due = snooze.pop_due(now=1600.0)
    assert len(due) == 1 and due[0]["id"] == item["id"]

    # #136 Sync Scroll JS
    js_on = ux.build_sync_scroll_js(True, channel="pane-sync", axis="both")
    js_off = ux.build_sync_scroll_js(False)
    assert "BroadcastChannel" in js_on and "syncing" in js_on
    assert "__xenoSyncScrollCleanup" in js_off
    with pytest.raises(ValueError):
        ux.build_sync_scroll_js(True, axis="diag")

    # #137 TabTreeModel
    tree = ux.TabTreeModel()
    tree.add_tab("r1", "Root 1")
    tree.add_tab("c1", "Child 1", parent_id="r1")
    tree.add_tab("g1", "Grandchild 1", parent_id="c1")
    assert len(tree.flatten_visible()) == 3
    tree.toggle_collapsed("r1", True)
    assert [n["id"] for n in tree.flatten_visible()] == ["r1"]
    tree.toggle_collapsed("r1", False)
    with pytest.raises(ValueError):
        tree.reparent("r1", "g1")
    removed = tree.remove_tab("c1", cascade=False)
    assert removed == ["c1"]
    assert [n["id"] for n in tree.flatten_visible()] == ["r1", "g1"]
    assert ux.TabTreeModel.from_dict(tree.to_dict()).get_subtree_ids("r1") == ["r1", "g1"]

    # #138 WebAppWindowSpec
    spec = ux.WebAppWindowSpec.from_manifest(
        {"name": "My App", "start_url": "/app"},
        "https://app.example.com/index.html",
    )
    assert spec.url == "https://app.example.com/app"
    assert spec.to_cli_args()[:2] == ["--app", "https://app.example.com/app"]
    with pytest.raises(ValueError):
        ux.WebAppWindowSpec(url="file:///etc/passwd")

    # #139 Obsidian clip
    clip = ux.export_obsidian_clip(
        "https://example.com/post",
        "Line\nTitle",
        "Body text.",
        tags=["ai", "research"],
        highlights=["Key insight"],
        author="Ada",
    )
    assert clip.startswith("---\n")
    assert 'title: "Line Title"' in clip
    assert "## Highlights" in clip and "> Key insight" in clip


# ---------------------------------------------------------------------------
# Local AI, Reading & Archive (#141 - #160)
# ---------------------------------------------------------------------------


def test_extractive_summary_local_rag_highlights_rsvp_anki_archive_audit(tmp_path) -> None:
    # #141 Extractive summary
    text = (
        "XENO browser delivers fast C99 layout rendering and strict sandboxing. "
        "It uses zero external dependencies for local indexing and privacy protection. "
        "Today the weather in another town was mild and cloudy. "
        "Local C99 layout rendering keeps memory consumption dramatically low."
    )
    summ = ux.summarize_text_extractive(text, max_sentences=2)
    assert len(summ["sentences"]) == 2
    assert "layout" in summ["keywords"] or "rendering" in summ["keywords"]
    assert 0.0 < summ["compression_ratio"] <= 1.0

    # #143 LocalRagIndex BM25
    rag = ux.LocalRagIndex()
    rag.index_xvm_pages([{"id": "1", "url": "https://x.test/a", "title": "Rust Shell", "content": "Win32 WebView2 shell with EcoQoS and Mica."}])
    rag.index_reading_list([{"id": "2", "url": "https://x.test/b", "title": "Privacy Guide", "excerpt": "Block trackers and enable GPC headers.", "tags": ["privacy"]}])
    rag.index_notes({"github.com": "Remember to benchmark C99 Lanczos resampling."})
    assert rag.count() == 3
    hits = rag.search("EcoQoS Mica")
    assert hits and hits[0]["source"] == "xvm"
    assert rag.search("Lanczos", source="notes")[0]["source"] == "notes"
    rag_path = tmp_path / "rag.json"
    rag.save(str(rag_path))
    rag2 = ux.LocalRagIndex()
    rag2.load(str(rag_path))
    assert rag2.count() == 3 and rag2.search("trackers")[0]["source"] == "reading_list"

    # #147 AnnotationHighlightStore
    hl = ux.AnnotationHighlightStore(storage_path=str(tmp_path / "highlights.json"))
    rec = hl.add_highlight("https://example.com/p#sec1", "Important quote", note="check", color="emerald")
    assert len(hl.list_for_url("https://example.com/p#sec2")) == 1
    assert hl.update_note(rec["id"], "updated note") is True
    assert "Important quote" in hl.export_markdown("https://example.com/p")
    assert hl.search("updated")[0]["note"] == "updated note"
    assert hl.delete(rec["id"]) is True

    # #151 RSVP tokenize
    toks = ux.rsvp_tokenize("I read extraordinary, clear text.\n\nNext.", wpm=300)
    assert toks[0]["orp_index"] == 0  # "I"
    assert toks[1]["orp_index"] == 1  # "read"
    assert toks[2]["focal"] == toks[2]["word"][toks[2]["orp_index"]]
    # Sentence/paragraph breaks pause longer than plain words
    assert toks[4]["delay_ms"] > toks[1]["delay_ms"]

    # #155 Anki TSV
    tsv = ux.export_anki_tsv(
        [{"front": "<b>Q1</b>\tline\n2", "back": "A1", "tags": ["cs", "web dev"]}],
        deck="XENO",
    )
    assert tsv.startswith("#separator:tab\n")
    assert "#deck:XENO\n" in tsv
    assert "&lt;b&gt;Q1&lt;/b&gt; line<br>2\tA1\tcs web_dev" in tsv

    # #158 Single-file archive
    png_bytes = b"\x89PNG\r\n\x1a\n"
    arch_html = ux.build_single_file_archive(
        '<h1>Hi</h1><script>alert(1)</script><img src="logo.png" onerror="alert(2)">'
        '<a href="javascript:alert(3)">bad</a><a href="https://example.com">ok</a>',
        url="https://example.com/page",
        title="<script>evil</script>",
        resources={"logo.png": png_bytes},
        inline_css="h1 { color: #d4a359; }",
    )
    _assert_csp_and_no_xss(arch_html)
    expected_b64 = base64.b64encode(png_bytes).decode("ascii")
    assert f"data:image/png;base64,{expected_b64}" in arch_html
    assert "https://example.com" in arch_html

    # #160 Bookmark health audit (offline + injected probe)
    audit = ux.audit_bookmarks_health(
        [
            {"url": "https://example.com/a#1", "title": "A"},
            {"url": "https://example.com/a/#2", "title": ""},
            {"url": "http://insecure.example/?utm_source=x", "title": "HTTP"},
            {"url": "javascript:alert(1)", "title": "Evil"},
            {"url": "https://dead.example/", "title": "Dead"},
        ],
        probe_fn=lambda u: {"status": 404} if "dead.example" in u else {"status": 200},
    )
    assert len(audit["duplicates"]) == 1
    assert len(audit["insecure_http"]) == 1
    assert len(audit["invalid_or_dangerous"]) == 1
    assert len(audit["missing_titles"]) == 1
    assert len(audit["tracking_params"]) == 1
    assert len(audit["broken"]) == 1
    assert 0 <= audit["health_score"] < 100


# ---------------------------------------------------------------------------
# Themes, Ergonomics & Importers (#161/#377, #166, #170, #175, #176, #194, #198)
# ---------------------------------------------------------------------------


def test_themes_vim_density_typography_shortcuts_importers_dashboard(tmp_path) -> None:
    # #161 / #377 Theme presets & AMOLED
    assert ux.THEME_PRESETS["amoled"]["bg"] == "#000000"
    for name, tokens in ux.THEME_PRESETS.items():
        res = ux.validate_theme_tokens(tokens)
        assert res["valid"] is True, f"{name}: {res}"
        assert res["wcag_aa_ok"] is True, f"{name}: {res}"
    bad = ux.validate_theme_tokens({"bg": "not-a-color"})
    assert bad["valid"] is False and bad["errors"]

    # #166 Vim hints JS
    vim_js = ux.build_vim_hints_js(alphabet="asdfgh", max_hints=50)
    assert "textContent" in vim_js and "innerHTML" not in vim_js
    with pytest.raises(ValueError):
        ux.build_vim_hints_js(alphabet="a")

    # #170 UI density profiles
    assert set(ux.UI_DENSITY_PROFILES) == {"compact", "normal", "touch"}
    assert ux.UI_DENSITY_PROFILES["compact"]["tab_height_px"] < ux.UI_DENSITY_PROFILES["normal"]["tab_height_px"] < ux.UI_DENSITY_PROFILES["touch"]["tab_height_px"]

    # #175 Typography presets
    labels = {v["label"] for v in ux.TYPOGRAPHY_PRESETS.values()}
    assert {"OpenDyslexic", "Atkinson Hyperlegible", "Inter", "JetBrains Mono"}.issubset(labels)

    # #176 ShortcutBindingStore with French AZERTY AltGr guard
    sc = ux.ShortcutBindingStore(storage_path=str(tmp_path / "shortcuts.json"))
    for altgr_chord in ("Ctrl+Alt+E", "Ctrl+Alt+A", "Ctrl+Alt+2", "Ctrl+Alt+0", "Ctrl+Alt+Shift+Q"):
        assert sc.is_altgr_conflict(altgr_chord) is True
        with pytest.raises(ValueError, match="AltGr"):
            sc.bind("custom", altgr_chord)
    assert sc.bind("custom_safe", "Alt+Shift+G") == "Alt+Shift+G"
    with pytest.raises(ValueError, match="already bound"):
        sc.bind("dup_action", "Alt+Shift+G")
    assert sc.bind("dup_action", "Alt+Shift+G", replace=True) == "Alt+Shift+G"
    assert sc.find_by_combo("alt+shift+g") == "dup_action"

    # #194 Bookmark importers: Chromium, Firefox, Netscape HTML
    chromium_json = json.dumps({
        "roots": {
            "bookmark_bar": {
                "name": "Bookmarks bar",
                "children": [
                    {"type": "url", "name": "Example", "url": "https://example.com", "date_added": "13300000000000000"},
                    {"type": "url", "name": "Evil", "url": "javascript:alert(1)"},
                ],
            }
        }
    })
    cr_bms = ux.import_external_browser_bookmarks(chromium_json)
    assert len(cr_bms) == 1 and cr_bms[0]["source"] == "chromium_json"

    ff_json = {
        "title": "root",
        "children": [
            {"title": "Dev", "children": [{"title": "Rust", "uri": "https://www.rust-lang.org", "dateAdded": 1_700_000_000_000_000}]},
            {"title": "Bad", "uri": "data:text/html,<script>1</script>"},
        ],
    }
    ff_bms = ux.import_external_browser_bookmarks(ff_json)
    assert len(ff_bms) == 1 and ff_bms[0]["folder"] == "root/Dev"

    netscape_html = (
        "<!DOCTYPE NETSCAPE-Bookmark-file-1><DL><p>"
        "<DT><H3>Reading</H3><DL><p>"
        '<DT><A HREF="https://docs.python.org/3/" ADD_DATE="1700000000">Python Docs</A>'
        '<DT><A HREF="javascript:alert(1)">Bad</A>'
        "</DL><p></DL><p>"
    )
    ns_bms = ux.import_external_browser_bookmarks(netscape_html)
    assert len(ns_bms) == 1 and ns_bms[0]["folder"] == "Reading" and ns_bms[0]["title"] == "Python Docs"

    # #198 Privacy & energy dashboard
    dash = ux.compute_privacy_energy_dashboard({
        "blocked_trackers": 120,
        "blocked_ads": 30,
        "blocked_scripts": 10,
        "sleeping_tabs": 8,
        "active_tabs": 4,
        "session_hours": 3.0,
        "dark_amoled_hours": 2.0,
        "eco_qos_enabled": True,
    })
    assert dash["trackers_blocked_total"] == 160
    assert dash["data_saved_mb"] > 0 and dash["estimated_energy_saved_wh"] > 0
    assert 0 <= dash["privacy_score"] <= 100 and 0 <= dash["eco_score"] <= 100


# ---------------------------------------------------------------------------
# Accessibility (#362, #366, #367, #368, #369, #370, #376, #379, #380)
# ---------------------------------------------------------------------------


def test_accessibility_suite(tmp_path) -> None:
    # #362 Colorblind filters
    for mode in ("protanopia", "deuteranopia", "tritanopia"):
        css = ux.build_colorblind_filter_css(mode, intensity=0.8)
        assert "data:image/svg+xml;base64," in css
    assert "grayscale(" in ux.build_colorblind_filter_css("achromatopsia", intensity=1.0)
    assert ux.build_colorblind_filter_css("none") == ""
    with pytest.raises(ValueError):
        ux.build_colorblind_filter_css("unknown")

    # #366 Freeze animations
    freeze = ux.build_freeze_animations_css()
    assert "animation-duration: 0.001ms !important" in freeze
    assert "transition-duration: 0.001ms !important" in freeze

    # #367 Bionic reading HTML (XSS-safe + strict CSP)
    for payload in XSS_PAYLOADS:
        bionic = ux.transform_bionic_reading_html(
            f'<p>Reading {payload} <code>keep_raw</code> <a href="{payload}">click</a></p>'
        )
        _assert_csp_and_no_xss(bionic)
        assert '<strong class="xeno-bionic">Read</strong>ing' in bionic
        assert "<code>keep_raw</code>" in bionic

    # #368 Night Kelvin CSS
    assert ux.build_night_kelvin_css(6500) == ""
    warm = ux.build_night_kelvin_css(2700, strength=0.8)
    assert "rgba(" in warm and "multiply" in warm

    # #369 Pomodoro + 20-20-20 Eye Care timer
    timer = ux.PomodoroEyeCareTimer(
        work_seconds=1500,
        short_break_seconds=300,
        long_break_seconds=900,
        cycles_before_long=2,
        eye_interval_seconds=1200,
    )
    timer.start(now=0.0)
    t1 = timer.tick(now=1205.0)
    assert "eye_break_20_20_20" in t1["alerts"] and t1["eye_break_due"] is True
    timer.acknowledge_eye_break(now=1205.0)
    assert timer.state()["eye_break_due"] is False
    t2 = timer.tick(now=1501.0)
    assert "short_break_start" in t2["alerts"] and t2["phase"] == "short_break"
    timer.tick(now=1802.0)  # back to work
    t3 = timer.tick(now=3303.0)
    assert "long_break_start" in t3["alerts"] and t3["phase"] == "long_break"

    # #370 WindowPinOpacityConfig
    pin = ux.WindowPinOpacityConfig(always_on_top=True, opacity=20, only_when_unfocused=True)
    assert pin.opacity == 50  # clamped to 50..100
    assert pin.effective_opacity(focused=True) == 100
    assert pin.effective_opacity(focused=False) == 50
    assert pin.to_cli_args() == ["--topmost", "--opacity", "50"]
    assert ux.WindowPinOpacityConfig.from_dict(pin.to_dict()) == pin

    # #376 WCAG SC 1.4.12 spacing profile store
    wcag = ux.WcagSpacingProfileStore(storage_path=str(tmp_path / "wcag.json"))
    prof = wcag.set_profile("https://example.com/a", line_height=1.0, letter_spacing_em=0.0)
    assert wcag.meets_sc_1_4_12(prof) is True  # clamped up to SC 1.4.12 minimums
    wcss = wcag.build_css("example.com")
    assert "line-height: 1.5 !important" in wcss
    assert "letter-spacing: 0.12em !important" in wcss
    assert "word-spacing: 0.16em !important" in wcss
    assert "margin-bottom: 2.0em !important" in wcss

    # #379 Unsaved forms check
    guard = ux.check_unsaved_forms_before_close(
        [
            {"id": "1", "url": "https://clean.example", "title": "Clean"},
            {"id": "2", "url": "https://form.example/edit#top", "title": "Form"},
            {"id": "3", "url": "https://mail.example", "has_unsaved_form": True},
        ],
        draft_urls=["https://form.example/edit"],
    )
    assert guard["can_close"] is False and guard["should_confirm"] is True and guard["dirty_count"] == 2
    assert ux.check_unsaved_forms_before_close([{"id": "1", "url": "https://clean.example"}])["can_close"] is True

    # #380 RTL layout mirror
    mirrored = ux.compute_rtl_layout_mirror(
        [{"id": "back", "x": 10, "y": 4, "width": 30, "height": 30}],
        container_width=400,
        rtl=True,
    )
    assert mirrored[0]["x"] == 360 and mirrored[0]["width"] == 30
    ltr = ux.compute_rtl_layout_mirror(
        [{"id": "back", "x": 10, "y": 4, "width": 30, "height": 30}],
        container_width=400,
        rtl=False,
    )
    assert ltr[0]["x"] == 10
    with pytest.raises(ValueError):
        ux.compute_rtl_layout_mirror([], container_width=-1)
