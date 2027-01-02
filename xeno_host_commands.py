#!/usr/bin/env python3
"""
XENO-Browser v12.0.0 — Centralized v11/v12 Command Palette Catalog & Lazy Dispatcher.

Pure stdlib, headless-safe, zero GUI side effects on import. Decomposes all v11
protocol, cryptography, scientific/engineering, and workspace/UX command definitions
and all v12 PQ-crypto, spatial UI, devtools, media/AI, and hardware/OS command
definitions and dispatchers out of ``xeno_native_host.py`` (#81).

All Wave 1 v11/v12 modules are imported lazily via a strict allowlist so host startup
stays fast and degrades gracefully if an optional module is absent.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

_ALLOWED_MODULES = frozenset(
    {
        "xeno_protocols_v11",
        "xeno_crypto_v11",
        "xeno_science_v11",
        "xeno_workspace_ux_v11",
        "xeno_crypto_pq_v12",
        "xeno_spatial_v12",
        "xeno_devtools_v12",
        "xeno_media_ai_v12",
        "xeno_hw_os_v12",
    }
)

_FALLBACK_THEMES: Dict[str, Dict[str, str]] = {
    "obsidian": {
        "bg": "#0b0c0f",
        "surface": "#0d1017",
        "surface_alt": "#161a24",
        "border": "#242a3a",
        "fg": "#f3efe6",
        "muted": "#8b93a7",
        "accent": "#f2c97d",
        "danger": "#f87171",
        "success": "#34d399",
        "focus_ring": "#38bdf8",
    },
    "amoled": {
        "bg": "#000000",
        "surface": "#08080a",
        "surface_alt": "#121216",
        "border": "#26262e",
        "fg": "#f5f5f5",
        "muted": "#a3a3ad",
        "accent": "#e0b060",
        "danger": "#ff7a82",
        "success": "#80d49e",
        "focus_ring": "#f0c87a",
    },
}

_Handler = Callable[[Mapping[str, Any]], Dict[str, Any]]


def _load_mod(name: str) -> Any:
    if name not in _ALLOWED_MODULES:
        raise ValueError(f"Disallowed command module: {name!r}")
    return importlib.import_module(name)


def _cmd(cmd_id: str, label: str, keywords: str, group: str, item: str) -> Dict[str, str]:
    return {
        "kind": "cmd",
        "id": cmd_id,
        "label": label,
        "keywords": keywords,
        "group": group,
        "item": item,
    }


# ---------------------------------------------------------------------------
# Centralized v11 Command Palette Catalog (88 entries across 4 Wave 1 modules)
# ---------------------------------------------------------------------------

V11_COMMAND_CATALOG: List[Dict[str, str]] = [
    # --- Protocols & DevTools (xeno_protocols_v11) ---
    _cmd("v11_gemini_fetch", "♊ Open/Parse Gemini Gemtext (#381)", "gemini gemtext capsule tofu protocol v11", "protocols", "#381"),
    _cmd("v11_gopher_fetch", "🐹 Open/Parse Gopher Menu (#382)", "gopher gophermap protocol v11", "protocols", "#382"),
    _cmd("v11_ipfs_resolve", "🧊 Resolve Local Opt-In IPFS URL (#383)", "ipfs local 127.0.0.1 gateway cid v11", "protocols", "#383"),
    _cmd("v11_activitypub_read", "📣 Read ActivityPub JSON Feed (#384)", "activitypub fediverse mastodon feed json v11", "protocols", "#384"),
    _cmd("v11_opds_parse", "📚 Parse OPDS 1.2/2.0 Book Catalog (#386)", "opds atom ebook catalog xml json v11", "protocols", "#386"),
    _cmd("v11_opml_sync", "📰 Import/Export OPML Subscriptions (#387)", "opml rss feeds import export xxe safe v11", "protocols", "#387"),
    _cmd("v11_webmcp_extract", "🤖 Extract & Validate WebMCP Actions (#389)", "webmcp declarative actions html validate v11", "protocols", "#389"),
    _cmd("v11_opensearch_parse", "🔎 Parse OpenSearch XML Descriptor (#390)", "opensearch xml bang search engine v11", "protocols", "#390"),
    _cmd("v11_tls_authority", "🔐 Classify Local Dev CA / mkcert (#392)", "tls mkcert dev ca certificate badge v11", "protocols", "#392"),
    _cmd("v11_well_known", "🗂 Parse /.well-known/ & security.txt (#393)", "well-known security.txt rfc9116 v11", "protocols", "#393"),
    _cmd("v11_zensical_export", "📘 Export Zensical / MkDocs Site (#395)", "zensical mkdocs export docs site v11", "protocols", "#395"),
    _cmd("v11_read_it_later", "🔖 Build Wallabag/Linkding/Shaarli Save (#396)", "wallabag linkding shaarli read it later v11", "protocols", "#396"),
    _cmd("v11_cache_headers", "🧮 Analyze HTTP Cache Headers (#397)", "http cache-control etag headers analyze v11", "protocols", "#397"),
    _cmd("v11_element_picker", "🎯 Generate Element Picker Adblock JS (#398)", "element picker cosmetic adblock rule js v11", "protocols", "#398"),
    _cmd("v11_recipe_bundle", "✍ Sign/Verify Declarative Recipe Bundle (#399)", "recipe bundle hmac sign verify sha256 v11", "protocols", "#399"),
    _cmd("v11_web_regression_corpus", "🧪 Synthetic Web Regression Corpus (#400)", "web regression corpus test catalog v11", "protocols", "#400"),
    _cmd("v11_api_client", "🔌 Build Bounded REST/GraphQL Request (#182)", "rest graphql api client request response v11", "protocols", "#182"),
    _cmd("v11_security_tls_inspect", "🛡 Deep HTTP Header & TLS Inspector (#183)", "tls security headers hsts csp inspector v11", "protocols", "#183"),
    _cmd("v11_har_export", "📦 Export Redacted HAR 1.2 Archive (#184)", "har archive export redact cookies auth v11", "protocols", "#184"),
    _cmd("v11_viewport_presets", "📱 Responsive Mobile Viewport Presets (#185)", "viewport mobile responsive presets device v11", "protocols", "#185"),
    _cmd("v11_site_discovery", "🗺 Parse robots / sitemap / llms / OpenAPI (#187)", "robots.txt sitemap.xml llms.txt openapi v11", "protocols", "#187"),
    # --- Cryptography & Security (xeno_crypto_v11) ---
    _cmd("v11_merkle_log", "🌳 Merkle Audit Log & Inclusion Proof (#306)", "merkle audit log root proof verify v11", "crypto", "#306"),
    _cmd("v11_shamir_split", "🔑 Shamir GF(256) Secret Split/Recover (#307)", "shamir gf256 secret sharing threshold split v11", "crypto", "#307"),
    _cmd("v11_disposable_alias", "✉ Generate Disposable Email Alias (#309)", "disposable email alias deterministic hmac v11", "crypto", "#309"),
    _cmd("v11_hash_ring_verify", "🔗 Verify Reproducible-Build Hash Ring (#310)", "reproducible build hash ring manifest verify v11", "crypto", "#310"),
    _cmd("v11_crdt_merge", "🔄 CRDT Document Sync & Merge (#311)", "crdt or-set lww bookmark note sync merge v11", "crypto", "#311"),
    _cmd("v11_crypto_shred", "🔥 Per-Domain Crypto-Shredding Vault (#312)", "crypto shred domain key vault erase v11", "crypto", "#312"),
    _cmd("v11_duress_router", "🎭 Duress Decoy Vault Router (#313)", "duress decoy vault router passphrase v11", "crypto", "#313"),
    _cmd("v11_ssh_keystore", "🗝 SSH Public Key Validator & Fingerprints (#317)", "ssh public key sha256 fingerprint store v11", "crypto", "#317"),
    _cmd("v11_ttl_vault", "⏳ Auto-Expiring TTL Credential Vault (#318)", "ttl expiring credential ephemeral vault v11", "crypto", "#318"),
    _cmd("v11_diceware_gen", "🎲 Generate FR/EN Diceware Passphrase (#319)", "diceware passphrase generator fr en entropy v11", "crypto", "#319"),
    _cmd("v11_memory_hardening", "🧹 Zeroize Buffer & Memory Hardening Check (#320)", "zeroize memory hardening anti-dump buffer v11", "crypto", "#320"),
    # --- Offline Science & Engineering (xeno_science_v11) ---
    _cmd("v11_csv_svg", "📈 Plot CSV Data to Safe SVG (#322)", "csv svg plot chart graph science v11", "science", "#322"),
    _cmd("v11_citation_tool", "📑 Parse BibTeX/RIS & Export CSL/APA (#323)", "bibtex ris csl apa citation reference v11", "science", "#323"),
    _cmd("v11_sqlite_ro", "🗄 Inspect SQLite Database (Read-Only) (#324)", "sqlite mode=ro readonly schema inspect v11", "science", "#324"),
    _cmd("v11_si_units", "⚖ SI Unit Converter & Dimensional Analysis (#325)", "si unit convert dimensional analysis physics v11", "science", "#325"),
    _cmd("v11_ipynb_render", "📓 Render Jupyter .ipynb Safely (CSP) (#326)", "ipynb jupyter notebook html csp safe v11", "science", "#326"),
    _cmd("v11_rfc_render", "📜 Render RFC Text with TOC & Links (#327)", "rfc toc anchors cross-reference html v11", "science", "#327"),
    _cmd("v11_chem_mol_smiles", "🧪 Parse MOL V2000 / Validate SMILES (#328)", "chemistry mol v2000 smiles svg molecule v11", "science", "#328"),
    _cmd("v11_pdb_viewer", "🧬 Inspect PDB Structure & Projection SVG (#329)", "pdb protein structure projection svg bio v11", "science", "#329"),
    _cmd("v11_diff_viewer", "± Diff Text / JSON / Python AST (#330)", "diff text json python ast compare v11", "science", "#330"),
    _cmd("v11_stats_uncertainty", "∑ Descriptive Stats & Uncertainty (#331)", "stats mean median std uncertainty propagation v11", "science", "#331"),
    _cmd("v11_geo_viewer", "🌍 Parse GPX & Render GeoJSON to SVG (#332)", "gpx geojson map svg xxe safe geo v11", "science", "#332"),
    _cmd("v11_diagram_svg", "◇ Parse Mermaid/PlantUML & Render SVG (#333)", "mermaid plantuml diagram graph svg v11", "science", "#333"),
    _cmd("v11_archive_inspect", "📦 Safe ZIP/TAR/WHL Archive Inspector (#334)", "archive zip tar whl zipslip inspect safe v11", "science", "#334"),
    _cmd("v11_encoding_eol", "🔤 Convert Text Encoding & EOL (#335)", "encoding utf-8 latin1 eol crlf lf convert v11", "science", "#335"),
    _cmd("v11_session_log", "⏱ Research Session Log & Laps (#336)", "research session log stopwatch laps jsonl md v11", "science", "#336"),
    _cmd("v11_readability", "📖 Analyze Readability (FK / Gunning Fog) (#337)", "readability flesch kincaid gunning fog text v11", "science", "#337"),
    _cmd("v11_flamegraph", "🔥 Analyze Flamegraph JSON & Render SVG (#339)", "flamegraph profile json svg perf v11", "science", "#339"),
    # --- Workspaces, Reading, Themes & Accessibility (xeno_workspace_ux_v11) ---
    _cmd("v11_auto_archive", "📥 Evaluate Stale Tabs Auto-Archive (#122)", "auto archive stale idle tabs cleanup v11", "workspace_ux", "#122"),
    _cmd("v11_split_grid", "⊞ Compute Split Grid Layout (2x2 / 3-col) (#124)", "split grid 2x2 3-col layout tiles v11", "workspace_ux", "#124"),
    _cmd("v11_scheduled_spaces", "🕐 Resolve Scheduled Workspace Rule (#125)", "scheduled space workspace time router v11", "workspace_ux", "#125"),
    _cmd("v11_pinned_folders", "📌 Pinned Favorite Folders (#126)", "pinned favorite folders space bookmarks v11", "workspace_ux", "#126"),
    _cmd("v11_site_boosts", "🎨 Site Visual CSS Boosts (#127)", "site visual boost css custom style v11", "workspace_ux", "#127"),
    _cmd("v11_fuzzy_rank", "⚡ Fuzzy Rank Palette Commands (#129)", "fuzzy rank command palette score v11", "workspace_ux", "#129"),
    _cmd("v11_visual_timeline", "🗓 Build Visual History Timeline (#130)", "visual timeline buckets history events v11", "workspace_ux", "#130"),
    _cmd("v11_topic_grouping", "🏷 Auto-Group Tabs by Topic (TF-IDF) (#131)", "auto group tabs topic tfidf cluster v11", "workspace_ux", "#131"),
    _cmd("v11_mru_stack", "⇄ MRU Tab Stack Switcher (Ctrl+Tab) (#132)", "mru tab stack ctrl+tab history cycle v11", "workspace_ux", "#132"),
    _cmd("v11_zen_mode", "🧘 Toggle Focus / Zen Mode (#133)", "zen focus distraction free mode chrome v11", "workspace_ux", "#133"),
    _cmd("v11_text_fragment", "🔗 Parse/Build #:~:text= Fragment URL (#134)", "text fragment highlight url scroll v11", "workspace_ux", "#134"),
    _cmd("v11_tab_snooze", "⏰ Tab Snooze Store (#135)", "snooze tab later reminder wake v11", "workspace_ux", "#135"),
    _cmd("v11_sync_scroll", "↕ Synchronized Split-Scroll JS (#136)", "sync scroll split dual pane js v11", "workspace_ux", "#136"),
    _cmd("v11_tab_tree", "🌿 Tree-Style Tab Model (#137)", "tree tabs parent child hierarchy v11", "workspace_ux", "#137"),
    _cmd("v11_webapp_spec", "🪟 Build Standalone WebApp Window Spec (#138)", "webapp app mode kiosk window spec v11", "workspace_ux", "#138"),
    _cmd("v11_obsidian_clip", "💎 Export Obsidian Markdown Clip (#139)", "obsidian clip markdown frontmatter export v11", "workspace_ux", "#139"),
    _cmd("v11_tldr_summary", "✨ Extractive Local TL;DR Summary (#141)", "tldr summary extractive local ai reading v11", "workspace_ux", "#141"),
    _cmd("v11_local_rag", "🧠 Local BM25 RAG Search Index (#143)", "rag bm25 local search index notes reading v11", "workspace_ux", "#143"),
    _cmd("v11_annotations", "🖍 Annotations & Highlights Store (#147)", "annotations highlights quote markdown notes v11", "workspace_ux", "#147"),
    _cmd("v11_rsvp_reader", "⚡ RSVP Speed Reader Tokenizer (ORP) (#151)", "rsvp speed reading tokenize orp wpm v11", "workspace_ux", "#151"),
    _cmd("v11_anki_export", "🃏 Export Anki Flashcards TSV (#155)", "anki flashcards tsv spaced repetition export v11", "workspace_ux", "#155"),
    _cmd("v11_single_file_archive", "🏛 Build Single-File HTML Archive (#158)", "single file archive html inline snapshot v11", "workspace_ux", "#158"),
    _cmd("v11_bookmark_health", "🩺 Audit Bookmarks Health (#160)", "bookmarks health audit broken duplicate v11", "workspace_ux", "#160"),
    _cmd("v11_theme_amoled", "⬛ Switch Theme → AMOLED Pure Black (#377)", "amoled pure black #000000 theme preset v11", "workspace_ux", "#377"),
    _cmd("v11_vim_hints", "⌨ Build Vimium-Style Link Hints JS (#166)", "vim hints keyboard links navigation js v11", "workspace_ux", "#166"),
    _cmd("v11_ui_density", "📏 UI Density Profiles (Compact/Normal/Touch) (#170)", "ui density compact normal touch scaling v11", "workspace_ux", "#170"),
    _cmd("v11_typography_presets", "🔤 Typography Presets (OpenDyslexic/Atkinson) (#175)", "typography opendyslexic atkinson inter mono v11", "workspace_ux", "#175"),
    _cmd("v11_shortcut_store", "⌨ Custom Shortcuts (AZERTY AltGr Guard) (#176)", "shortcut binding custom azerty altgr guard v11", "workspace_ux", "#176"),
    _cmd("v11_import_bookmarks", "📥 Import Browser Bookmarks (Chrome/FF/HTML) (#194)", "import bookmarks chrome firefox brave edge netscape v11", "workspace_ux", "#194"),
    _cmd("v11_privacy_energy_dashboard", "🌱 Privacy & Energy Savings Dashboard (#198)", "privacy energy dashboard savings stats v11", "workspace_ux", "#198"),
    _cmd("v11_colorblind_css", "👁 Colorblind Daltonize CSS Filter (#362)", "colorblind protanopia deuteranopia tritanopia css v11", "workspace_ux", "#362"),
    _cmd("v11_freeze_anims", "❄ Freeze Animations / GIFs CSS (#366)", "freeze animations reduced motion gif css v11", "workspace_ux", "#366"),
    _cmd("v11_bionic_reading", "𝐁 Transform HTML to Bionic Reading (#367)", "bionic reading fixation bold html xss safe v11", "workspace_ux", "#367"),
    _cmd("v11_night_kelvin", "🌇 Night Mode Kelvin Warm Filter CSS (#368)", "night mode kelvin warm blue light css v11", "workspace_ux", "#368"),
    _cmd("v11_pomodoro_eye_care", "🍅 Pomodoro & 20-20-20 Eye Care Timer (#369)", "pomodoro 20-20-20 eye care break timer v11", "workspace_ux", "#369"),
    _cmd("v11_window_pin_opacity", "📌 Always-on-Top & Window Opacity (#370)", "always on top topmost opacity pin window v11", "workspace_ux", "#370"),
    _cmd("v11_wcag_spacing", "♿ WCAG SC 1.4.12 Text Spacing Profile (#376)", "wcag 1.4.12 text spacing accessibility css v11", "workspace_ux", "#376"),
    _cmd("v11_unsaved_forms_check", "⚠ Check Unsaved Forms Before Close (#379)", "unsaved forms dirty close confirmation guard v11", "workspace_ux", "#379"),
    _cmd("v11_rtl_mirror", "⇄ Mirror UI Layout for RTL (#380)", "rtl right to left mirror layout accessibility v11", "workspace_ux", "#380"),
]

V11_COMMAND_IDS: frozenset[str] = frozenset(c["id"] for c in V11_COMMAND_CATALOG)


def is_v11_command(cmd_id: str) -> bool:
    """Return True if ``cmd_id`` belongs to the centralized v11 command catalog."""
    return cmd_id in V11_COMMAND_IDS


# ---------------------------------------------------------------------------
# Direct Host Helpers (headless-safe, delegated from xeno_native_host.py)
# ---------------------------------------------------------------------------


def create_zen_mode_state(**kwargs: Any) -> Any:
    """Instantiate ``ZenModeState`` (#133), or return None if unavailable."""
    try:
        mod = _load_mod("xeno_workspace_ux_v11")
        return mod.ZenModeState(**kwargs)
    except Exception:
        return None


def toggle_zen_mode(state: Any) -> bool:
    """Toggle a ``ZenModeState`` instance and return the new enabled boolean (#133)."""
    if state is None:
        return False
    return bool(state.toggle())


def create_mru_tab_stack(initial: Optional[Sequence[str]] = None) -> Any:
    """Instantiate ``MruTabStack`` (#132), or return None if unavailable."""
    try:
        mod = _load_mod("xeno_workspace_ux_v11")
        return mod.MruTabStack(initial=initial)
    except Exception:
        return None


def get_theme_palette(theme_name: str = "obsidian") -> Dict[str, str]:
    """Return a copy of the named theme palette (incl. ``amoled`` ``#000000``, #377)."""
    key = (theme_name or "obsidian").strip().lower()
    try:
        mod = _load_mod("xeno_workspace_ux_v11")
        presets: Mapping[str, Mapping[str, str]] = mod.THEME_PRESETS
        if key in presets:
            return dict(presets[key])
        return dict(presets["obsidian"])
    except Exception:
        return dict(_FALLBACK_THEMES.get(key, _FALLBACK_THEMES["obsidian"]))


def compute_rtl_mirror(
    rects: Sequence[Mapping[str, Any]],
    container_width: int,
    *,
    rtl: bool = True,
) -> List[Dict[str, Any]]:
    """Mirror layout rectangles horizontally when ``rtl`` is enabled (#380)."""
    mod = _load_mod("xeno_workspace_ux_v11")
    return list(mod.compute_rtl_layout_mirror(rects, container_width, rtl=bool(rtl)))


def build_window_pin_opacity(
    always_on_top: bool = False,
    opacity: int = 100,
    **kwargs: Any,
) -> Any:
    """Create a validated ``WindowPinOpacityConfig`` (#370), or None if unavailable."""
    try:
        mod = _load_mod("xeno_workspace_ux_v11")
        clamped = max(50, min(100, int(opacity)))
        return mod.WindowPinOpacityConfig(
            always_on_top=bool(always_on_top),
            opacity=clamped,
            **kwargs,
        )
    except Exception:
        return None


def check_dirty_forms_close(
    tabs: Sequence[Mapping[str, Any]],
    draft_urls: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Check whether any tabs have unsaved form input before closing (#379)."""
    try:
        mod = _load_mod("xeno_workspace_ux_v11")
        return dict(mod.check_unsaved_forms_before_close(tabs, draft_urls=draft_urls))
    except Exception:
        dirty = [dict(t) for t in tabs if t.get("has_unsaved_form") or t.get("dirty_form")]
        return {
            "can_close": not bool(dirty),
            "should_confirm": bool(dirty),
            "dirty_count": len(dirty),
            "dirty_tabs": dirty,
            "message": f"{len(dirty)} tab(s) have unsaved form changes. Close anyway?" if dirty else "All tabs are safe to close.",
        }


def create_pomodoro_timer(**kwargs: Any) -> Any:
    """Instantiate ``PomodoroEyeCareTimer`` (#369), or return None if unavailable."""
    try:
        mod = _load_mod("xeno_workspace_ux_v11")
        return mod.PomodoroEyeCareTimer(**kwargs)
    except Exception:
        return None


def apply_bionic_reading(
    raw_html: str,
    *,
    fixation_ratio: float = 0.45,
    min_word_len: int = 2,
) -> str:
    """Transform HTML safely for Bionic Reading (#367)."""
    mod = _load_mod("xeno_workspace_ux_v11")
    return str(
        mod.transform_bionic_reading_html(
            raw_html,
            fixation_ratio=fixation_ratio,
            min_word_len=min_word_len,
        )
    )


def get_element_picker_js(*, max_selector_depth: int = 5) -> str:
    """Generate Element Picker cosmetic Adblock rule JS (#398)."""
    mod = _load_mod("xeno_protocols_v11")
    return str(mod.build_element_picker_js(max_selector_depth=max_selector_depth))


# ---------------------------------------------------------------------------
# Lazy Command Handlers
# ---------------------------------------------------------------------------


def _h_gemini(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    if ctx.get("url") and ctx.get("fetch"):
        return dict(p.fetch_gemini(str(ctx["url"]), tofu_store=ctx.get("tofu_store")))
    text = str(ctx.get("gemtext") or "# XENO Gemini\n=> gemini://geminiprotocol.net/ Gemini Project\n")
    return {"lines": p.parse_gemtext(text), "html": p.render_gemtext_html(text, title=str(ctx.get("title") or "Gemini Page"))}


def _h_gopher(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    if ctx.get("url") and ctx.get("fetch"):
        return dict(p.fetch_gopher(str(ctx["url"])))
    text = str(ctx.get("gophermap") or "iXENO Gopher Ready\tfake\t(NULL)\t0\r\n")
    return {"items": p.parse_gophermap(text), "html": p.render_gophermap_html(text, title=str(ctx.get("title") or "Gopher Menu"))}


def _h_ipfs(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    url = str(ctx.get("url") or "ipfs://bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi")
    enabled = bool(ctx.get("enabled", True))
    return {"resolved_url": p.resolve_local_ipfs_url(url, enabled=enabled)}


def _h_activitypub(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    payload = ctx.get("payload") or {"type": "OrderedCollection", "orderedItems": []}
    return {"feed": p.parse_activitypub_feed(payload), "html": p.render_activitypub_html(payload)}


def _h_opds(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    payload = ctx.get("payload") or {"metadata": {"title": "Catalog"}, "publications": []}
    return dict(p.parse_opds_catalog(payload))


def _h_opml(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    if ctx.get("xml"):
        return dict(p.import_opml(ctx["xml"]))
    feeds = ctx.get("feeds") or []
    return {"opml": p.export_opml(feeds, title=str(ctx.get("title") or "XENO Subscriptions"))}


def _h_webmcp(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    if ctx.get("action") is not None:
        return dict(p.validate_webmcp_action(ctx["action"]))
    html_text = str(ctx.get("html") or "")
    return {"actions": p.extract_webmcp_actions(html_text)}


def _h_opensearch(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    xml_text = ctx.get("xml") or (
        '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
        "<ShortName>XENO</ShortName>"
        '<Url type="text/html" template="https://example.org/?q={searchTerms}"/>'
        "</OpenSearchDescription>"
    )
    return dict(p.parse_opensearch_xml(xml_text))


def _h_tls_authority(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    cert_info = ctx.get("cert_info") or {"issuer": "unknown"}
    return dict(p.classify_tls_authority(cert_info))


def _h_well_known(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    kind = str(ctx.get("kind") or "security.txt")
    payload = ctx.get("payload") or "Contact: mailto:security@example.org\n"
    if kind == "security.txt" and isinstance(payload, str):
        return dict(p.parse_security_txt(payload))
    return dict(p.parse_well_known_payload(kind, payload))


def _h_zensical(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    output_dir = ctx.get("output_dir")
    if not output_dir:
        return {"ready": False, "requires": ["output_dir", "pages"]}
    pages = ctx.get("pages") or []
    return dict(
        p.export_zensical_mkdocs_site(
            pages,
            output_dir,
            site_name=str(ctx.get("site_name") or "XENO Docs"),
            engine=str(ctx.get("engine") or "zensical"),
        )
    )


def _h_read_it_later(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    service = str(ctx.get("service") or "linkding")
    instance_url = str(ctx.get("instance_url") or "")
    target_url = str(ctx.get("url") or "")
    if not instance_url or not target_url:
        return {"ready": False, "requires": ["instance_url", "url"]}
    return dict(
        p.build_read_it_later_request(
            service,
            instance_url,
            target_url,
            title=str(ctx.get("title") or ""),
            tags=ctx.get("tags") or (),
            token=str(ctx.get("token") or ""),
        )
    )


def _h_cache_headers(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    headers = ctx.get("headers") or {}
    return dict(p.analyze_http_cache_headers(headers, is_sensitive=bool(ctx.get("is_sensitive", False))))


def _h_element_picker(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    depth = int(ctx.get("max_selector_depth", 5))
    return {"js": get_element_picker_js(max_selector_depth=depth)}


def _h_recipe_bundle(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    secret_key = ctx.get("secret_key")
    if secret_key is None:
        return {"ready": False, "requires": ["secret_key", "bundle|recipe"]}
    if ctx.get("bundle") is not None:
        return dict(p.verify_recipe_bundle(ctx["bundle"], secret_key))
    recipe = ctx.get("recipe") or {}
    return dict(p.sign_recipe_bundle(recipe, secret_key, key_id=str(ctx.get("key_id") or "default")))


def _h_web_regression_corpus(_ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    corpus = list(p.WEB_REGRESSION_CORPUS)
    return {"count": len(corpus), "corpus": corpus}


def _h_api_client(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    if "response_body" in ctx:
        return dict(
            p.format_api_response(
                int(ctx.get("status", 200)),
                ctx.get("headers") or {},
                ctx["response_body"],
            )
        )
    url = str(ctx.get("url") or "https://example.org/api")
    return dict(
        p.build_api_request(
            url,
            method=str(ctx.get("method") or "GET"),
            headers=ctx.get("headers"),
            body=ctx.get("body"),
            graphql_query=ctx.get("graphql_query"),
            graphql_variables=ctx.get("graphql_variables"),
        )
    )


def _h_security_tls(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    url = str(ctx.get("url") or "https://example.org/")
    return dict(p.inspect_http_and_tls_security(url, ctx.get("headers") or {}, tls_info=ctx.get("tls_info")))


def _h_har_export(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    return dict(p.build_har_archive(ctx.get("entries") or []))


def _h_viewport_presets(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    presets = dict(p.VIEWPORT_PRESETS)
    name = str(ctx.get("preset") or "")
    if name and name in presets:
        return {"selected": name, "viewport": presets[name], "presets": presets}
    return {"presets": presets}


def _h_site_discovery(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    p = _load_mod("xeno_protocols_v11")
    kind = str(ctx.get("kind") or "robots").lower()
    payload = ctx.get("payload") or ""
    if kind == "sitemap":
        return dict(p.parse_sitemap_xml(payload))
    if kind == "llms":
        return dict(p.parse_llms_txt(str(payload)))
    if kind == "openapi":
        return dict(p.detect_openapi_spec(payload))
    return dict(p.parse_robots_txt(str(payload)))


def _h_merkle_log(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    log = c.MerkleAuditLog()
    entries = ctx.get("entries") or []
    for item in entries:
        log.append(item)
    root = log.root_hash()
    out: Dict[str, Any] = {"count": len(entries), "root_hash": root, "valid": bool(log.verify_integrity())}
    if entries:
        proof = log.inclusion_proof(0)
        out["first_proof_verified"] = bool(log.verify_proof(entries[0], proof, root))
    return out


def _h_shamir(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    if ctx.get("shares") is not None:
        return {"recovered": c.shamir_recover(ctx["shares"])}
    secret = ctx.get("secret")
    if secret is None:
        return {"ready": False, "requires": ["secret", "k", "n"]}
    raw = secret.encode("utf-8") if isinstance(secret, str) else bytes(secret)
    k = int(ctx.get("k", 2))
    n = int(ctx.get("n", 3))
    return {"shares": c.shamir_split(raw, k, n)}


def _h_disposable_alias(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    master_key = ctx.get("master_key")
    domain = str(ctx.get("domain") or "")
    if master_key is None or not domain:
        return {"ready": False, "requires": ["master_key", "domain"]}
    alias = c.generate_disposable_alias(master_key, domain, int(ctx.get("counter", 0)))
    return {"alias": alias}


def _h_hash_ring(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    manifests = ctx.get("manifests") or []
    if not manifests:
        return {"ready": False, "requires": ["manifests"]}
    return dict(c.verify_reproducible_hash_ring(manifests, min_builders=int(ctx.get("min_builders", 2))))


def _h_crdt_merge(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    left = c.CrdtDocument.from_state(ctx["left"]) if ctx.get("left") else c.CrdtDocument("local")
    if ctx.get("right"):
        right = c.CrdtDocument.from_state(ctx["right"])
        left.merge(right)
    return {"items": left.items(), "keys": left.keys()}


def _h_crypto_shred(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    vault = c.DomainKeyVault()
    domain = str(ctx.get("domain") or "example.org")
    action = str(ctx.get("action") or "status")
    if action == "shred":
        shredded = vault.shred_domain(domain)
        return {"domain": domain, "shredded": bool(shredded)}
    return {"active_domains": vault.active_domains(), "is_shredded": vault.is_shredded(domain)}


def _h_duress_router(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    required = ("primary_passphrase", "duress_passphrase", "primary_vault", "decoy_vault", "passphrase")
    if any(k not in ctx for k in required):
        return {"ready": False, "requires": list(required)}
    router = c.DuressVaultRouter(
        str(ctx["primary_passphrase"]),
        str(ctx["duress_passphrase"]),
        ctx["primary_vault"],
        ctx["decoy_vault"],
        iterations=int(ctx.get("iterations", 120_000)),
    )
    return dict(router.unlock(str(ctx["passphrase"])))


def _h_ssh_keystore(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    store = c.SshKeyStore()
    pub = ctx.get("public_key")
    if pub:
        return dict(store.add(str(pub), label=str(ctx.get("label") or "")))
    return {"keys": store.list_keys()}


def _h_ttl_vault(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    vault = c.ExpiringCredentialVault()
    return {"active_count": vault.active_count(), "purged": vault.purge_expired()}


def _h_diceware(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    return dict(
        c.generate_diceware_passphrase(
            int(ctx.get("num_words", 6)),
            language=str(ctx.get("language") or "en"),
            separator=str(ctx.get("separator") or "-"),
        )
    )


def _h_memory_hardening(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_v11")
    out = dict(c.check_memory_hardening())
    if "buffer" in ctx and isinstance(ctx["buffer"], bytearray):
        out["zeroized_bytes"] = c.zeroize_bytearray(ctx["buffer"])
    return out


def _h_csv_svg(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    csv_text = str(ctx.get("csv") or "x,y\n1,2\n2,4\n3,3\n")
    return {"svg": s.plot_csv_to_svg(csv_text, x_col=ctx.get("x_col"), y_cols=ctx.get("y_cols"), title=str(ctx.get("title") or ""))}


def _h_citation(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    if ctx.get("ris"):
        entries = s.parse_ris(str(ctx["ris"]))
    else:
        bib = str(ctx.get("bibtex") or "@article{k2027,title={XENO},author={Ada Lovelace},year={2027}}")
        entries = s.parse_bibtex(bib)
    style = str(ctx.get("style") or "apa")
    return {
        "entries": entries,
        "csl_json": s.export_csl_json(entries),
        "formatted": [s.format_citation(e, style=style) for e in entries],
    }


def _h_sqlite_ro(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    db_path = ctx.get("db_path")
    if not db_path:
        return {"ready": False, "requires": ["db_path"]}
    return dict(s.inspect_sqlite_readonly(db_path, max_rows=int(ctx.get("max_rows", 50))))


def _h_si_units(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    if ctx.get("expr"):
        return dict(s.dimensional_analysis(str(ctx["expr"])))
    val = float(ctx.get("value", 1.0))
    src = str(ctx.get("src_unit") or "km")
    dst = str(ctx.get("dst_unit") or "m")
    return {"value": s.convert_si_unit(val, src, dst), "src_unit": src, "dst_unit": dst}


def _h_ipynb(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    nb = ctx.get("ipynb") or {"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    return {"html": s.render_ipynb_to_html(nb)}


def _h_rfc(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    return {"html": s.render_rfc_to_html(str(ctx.get("rfc_text") or "1. Introduction\n   Sample RFC text.\n"))}


def _h_chem(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    if ctx.get("mol_text"):
        mol = s.parse_mol_v2000(str(ctx["mol_text"]))
        return {"mol": mol, "svg": s.render_mol_to_svg(mol)}
    return dict(s.validate_basic_smiles(str(ctx.get("smiles") or "CCO")))


def _h_pdb(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    pdb_text = str(ctx.get("pdb_text") or "")
    if not pdb_text:
        return {"ready": False, "requires": ["pdb_text"]}
    data = s.inspect_pdb_structure(pdb_text)
    return {"pdb": data, "svg": s.render_pdb_projection_svg(data)}


def _h_diff(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    mode = str(ctx.get("mode") or "text").lower()
    left = ctx.get("left", "")
    right = ctx.get("right", "")
    if mode == "json":
        return dict(s.diff_json_objects(left, right))
    if mode == "ast":
        return dict(s.diff_python_ast(str(left), str(right)))
    return dict(s.diff_texts(str(left), str(right)))


def _h_stats(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    if "op" in ctx:
        return dict(
            s.propagate_uncertainty(
                str(ctx["op"]),
                float(ctx["a"]),
                float(ctx["da"]),
                float(ctx["b"]),
                float(ctx["db"]),
            )
        )
    vals = ctx.get("values") or [1.0, 2.0, 3.0]
    return dict(s.compute_descriptive_stats(vals))


def _h_geo(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    if ctx.get("gpx_xml"):
        return dict(s.parse_gpx(ctx["gpx_xml"]))
    geojson = ctx.get("geojson") or {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [2.35, 48.85]}, "properties": {"name": "Paris"}}],
    }
    return {"svg": s.render_geojson_to_svg(geojson)}


def _h_diagram(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    text = str(ctx.get("text") or "graph LR\n  A[Start] --> B[End]\n")
    kind = str(ctx.get("kind") or "mermaid")
    graph = s.parse_diagram_graph(text, kind=kind)
    return {"graph": graph, "svg": s.render_diagram_svg(graph)}


def _h_archive(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    path = ctx.get("path")
    if not path:
        return {"ready": False, "requires": ["path"]}
    return dict(s.inspect_archive_safe(path))


def _h_encoding_eol(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    return dict(
        s.convert_text_encoding_and_eol(
            ctx.get("data", ""),
            src_enc=str(ctx.get("src_enc") or "utf-8"),
            dst_enc=str(ctx.get("dst_enc") or "utf-8"),
            eol=str(ctx.get("eol") or "lf"),
        )
    )


def _h_session_log(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    path = ctx.get("path")
    if not path:
        return {"ready": False, "requires": ["path"]}
    log = s.ResearchSessionLog(path, metadata=ctx.get("metadata"))
    if ctx.get("lap_label"):
        log.lap(str(ctx["lap_label"]), note=str(ctx.get("note") or ""))
    return {"events": log.events(), "markdown": log.export_markdown()}


def _h_readability(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    text = str(ctx.get("text") or "XENO Browser keeps browsing fast, local, and private.")
    return dict(s.analyze_readability(text, lang=str(ctx.get("lang") or "en")))


def _h_flamegraph(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_science_v11")
    profile = ctx.get("profile") or {"name": "root", "value": 1, "children": []}
    analysis = s.analyze_flamegraph_json(profile)
    return {"analysis": analysis, "svg": s.render_flamebar_svg(analysis)}


def _h_auto_archive(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    archiver = w.TabAutoArchiver(max_idle_seconds=float(ctx.get("max_idle_seconds", 86400.0)))
    return dict(archiver.evaluate(ctx.get("tabs") or [], now=ctx.get("now")))


def _h_split_grid(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    layout = w.SplitGridLayout(mode=str(ctx.get("mode") or "2x2"), gap_px=int(ctx.get("gap_px", 4)))
    return {
        "rects": layout.compute_rects(int(ctx.get("width", 1280)), int(ctx.get("height", 720))),
        "css": layout.build_css_grid(),
    }


def _h_scheduled_spaces(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    router = w.ScheduledSpaceRouter(default_space=str(ctx.get("default_space") or "personal"))
    for rule in ctx.get("rules") or ():
        if isinstance(rule, Mapping):
            router.add_rule(str(rule.get("space") or "personal"), start_time=str(rule.get("start_time") or "09:00"), end_time=str(rule.get("end_time") or "17:00"))
    return {"space": router.resolve_space(when=ctx.get("when"), url=str(ctx.get("url") or ""))}


def _h_pinned_folders(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    store = w.PinnedFavoriteFolders(storage_path=ctx.get("storage_path"))
    return {"folders": store.list_folders(space=ctx.get("space"))}


def _h_site_boosts(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    store = w.SiteVisualBoostStore(storage_path=ctx.get("storage_path"))
    url = str(ctx.get("url") or "")
    return {"css": store.compile_css(url) if url else "", "boosts": store.list_boosts()}


def _h_fuzzy_rank(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    cmds = ctx.get("commands") or V11_COMMAND_CATALOG
    return {"results": w.fuzzy_rank_commands(str(ctx.get("query") or ""), cmds, limit=int(ctx.get("limit", 10)))}


def _h_visual_timeline(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return dict(
        w.build_visual_timeline(
            ctx.get("events") or [],
            bucket_minutes=int(ctx.get("bucket_minutes", 60)),
            include_html=bool(ctx.get("include_html", False)),
        )
    )


def _h_topic_grouping(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"groups": w.auto_group_tabs_by_topic(ctx.get("tabs") or [])}


def _h_mru_stack(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    stack = create_mru_tab_stack(ctx.get("tabs"))
    if stack is None:
        raise RuntimeError("MruTabStack unavailable")
    if ctx.get("visit"):
        stack.visit(str(ctx["visit"]))
    return {"order": stack.order(), "current": stack.current(), "next": stack.peek(1)}


def _h_zen_mode(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    state = ctx.get("state") or create_zen_mode_state(enabled=bool(ctx.get("enabled", False)))
    if state is None:
        raise RuntimeError("ZenModeState unavailable")
    enabled = toggle_zen_mode(state) if ctx.get("toggle", True) else bool(state.enabled)
    return {"enabled": enabled, "chrome": state.visible_chrome(), "css": state.build_css()}


def _h_text_fragment(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    url = str(ctx.get("url") or "https://example.org/")
    if ctx.get("text_start"):
        built = w.build_text_fragment_url(url, str(ctx["text_start"]), text_end=ctx.get("text_end"))
        return {"url": built, "fragments": w.parse_text_fragment(built)}
    return {"fragments": w.parse_text_fragment(url)}


def _h_tab_snooze(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    store = w.TabSnoozeStore(storage_path=ctx.get("storage_path"))
    return {"snoozed": store.list_snoozed(), "due": store.pop_due(now=ctx.get("now"))}


def _h_sync_scroll(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"js": w.build_sync_scroll_js(enabled=bool(ctx.get("enabled", True)))}


def _h_tab_tree(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    model = w.TabTreeModel.from_dict(ctx["tree"]) if ctx.get("tree") else w.TabTreeModel()
    return {"visible": model.flatten_visible()}


def _h_webapp_spec(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    spec = w.WebAppWindowSpec(
        url=str(ctx.get("url") or "https://example.org/"),
        title=str(ctx.get("title") or "XENO App"),
        width=int(ctx.get("width", 1200)),
        height=int(ctx.get("height", 800)),
    )
    return {"spec": spec.to_dict(), "cli_args": spec.to_cli_args()}


def _h_obsidian_clip(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    md = w.export_obsidian_clip(
        str(ctx.get("url") or "https://example.org/"),
        str(ctx.get("title") or "Untitled"),
        str(ctx.get("content_md") or ""),
        tags=ctx.get("tags"),
        highlights=ctx.get("highlights"),
    )
    return {"markdown": md}


def _h_tldr_summary(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    text = str(ctx.get("text") or "XENO Browser is local-first. It prioritizes speed and privacy.")
    return dict(w.summarize_text_extractive(text, max_sentences=int(ctx.get("max_sentences", 3))))


def _h_local_rag(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    idx = w.LocalRagIndex()
    if ctx.get("notes"):
        idx.index_notes(ctx["notes"])
    if ctx.get("reading_list"):
        idx.index_reading_list(ctx["reading_list"])
    if ctx.get("pages"):
        idx.index_xvm_pages(ctx["pages"])
    query = str(ctx.get("query") or "")
    hits = idx.search(query, top_k=int(ctx.get("limit", 10))) if query else []
    return {"doc_count": idx.count(), "hits": hits}


def _h_annotations(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    store = w.AnnotationHighlightStore(storage_path=ctx.get("storage_path"))
    return {"highlights": store.list_all(), "markdown": store.export_markdown(url=ctx.get("url"))}


def _h_rsvp(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"tokens": w.rsvp_tokenize(str(ctx.get("text") or "Focus on the focal point."), wpm=int(ctx.get("wpm", 300)))}


def _h_anki(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"tsv": w.export_anki_tsv(ctx.get("cards") or [], deck=str(ctx.get("deck") or ""))}


def _h_single_file_archive(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    html_out = w.build_single_file_archive(
        str(ctx.get("html") or "<p>Snapshot</p>"),
        url=str(ctx.get("url") or ""),
        title=str(ctx.get("title") or "Snapshot"),
        resources=ctx.get("resources"),
    )
    return {"html": html_out}


def _h_bookmark_health(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return dict(w.audit_bookmarks_health(ctx.get("bookmarks") or [], probe_fn=ctx.get("probe_fn")))


def _h_theme_amoled(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    name = str(ctx.get("theme") or "amoled")
    tokens = get_theme_palette(name)
    return {"theme": name, "tokens": tokens, "validation": w.validate_theme_tokens(tokens)}


def _h_vim_hints(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"js": w.build_vim_hints_js(max_hints=int(ctx.get("max_hints", 200)))}


def _h_ui_density(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    profiles = dict(w.UI_DENSITY_PROFILES)
    selected = str(ctx.get("profile") or "normal")
    return {"selected": selected if selected in profiles else "normal", "profiles": profiles}


def _h_typography(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    presets = dict(w.TYPOGRAPHY_PRESETS)
    selected = str(ctx.get("preset") or "")
    out: Dict[str, Any] = {"presets": presets}
    if selected and selected in presets:
        out["selected"] = presets[selected]
    return out


def _h_shortcut_store(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    store = w.ShortcutBindingStore(storage_path=ctx.get("storage_path"), azerty_altgr_guard=True)
    if ctx.get("check_combo"):
        combo = str(ctx["check_combo"])
        return {"combo": combo, "altgr_conflict": store.is_altgr_conflict(combo)}
    return {"bindings": store.list_bindings()}


def _h_import_bookmarks(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    raw = ctx.get("raw_data") or ""
    if not raw:
        return {"bookmarks": []}
    return {"bookmarks": w.import_external_browser_bookmarks(raw, source_format=str(ctx.get("source_format") or "auto"))}


def _h_privacy_energy(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return dict(w.compute_privacy_energy_dashboard(ctx.get("stats") or {}))


def _h_colorblind_css(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"css": w.build_colorblind_filter_css(str(ctx.get("mode") or "none"), intensity=float(ctx.get("intensity", 1.0)))}


def _h_freeze_anims(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"css": w.build_freeze_animations_css(freeze_gifs_hint=bool(ctx.get("freeze_gifs_hint", True)))}


def _h_bionic(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    html_in = str(ctx.get("html") or "<p>Bionic reading highlights initial word stems.</p>")
    return {
        "html": apply_bionic_reading(
            html_in,
            fixation_ratio=float(ctx.get("fixation_ratio", 0.45)),
            min_word_len=int(ctx.get("min_word_len", 2)),
        )
    }


def _h_night_kelvin(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    return {"css": w.build_night_kelvin_css(int(ctx.get("kelvin", 4500)), strength=float(ctx.get("strength", 1.0)))}


def _h_pomodoro(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    timer = ctx.get("timer") or create_pomodoro_timer()
    if timer is None:
        raise RuntimeError("PomodoroEyeCareTimer unavailable")
    action = str(ctx.get("action") or "state")
    if action == "start":
        return dict(timer.start())
    if action == "pause":
        return dict(timer.pause())
    if action == "reset":
        return dict(timer.reset())
    if action == "ack_eye":
        return dict(timer.acknowledge_eye_break())
    return dict(timer.state())


def _h_window_pin_opacity(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    cfg = build_window_pin_opacity(
        always_on_top=bool(ctx.get("always_on_top", True)),
        opacity=int(ctx.get("opacity", 100)),
    )
    if cfg is None:
        raise RuntimeError("WindowPinOpacityConfig unavailable")
    return {"config": cfg.to_dict(), "cli_args": cfg.to_cli_args()}


def _h_wcag_spacing(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    w = _load_mod("xeno_workspace_ux_v11")
    store = w.WcagSpacingProfileStore(storage_path=ctx.get("storage_path"))
    domain = str(ctx.get("domain") or "__global__")
    return {"css": store.build_css(domain), "profiles": store.list_profiles()}


def _h_unsaved_forms(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    return check_dirty_forms_close(ctx.get("tabs") or [], draft_urls=ctx.get("draft_urls"))


def _h_rtl_mirror(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    rects = ctx.get("rects") or []
    width = int(ctx.get("container_width", 1200))
    return {"rects": compute_rtl_mirror(rects, width, rtl=bool(ctx.get("rtl", True)))}


_DISPATCH_TABLE: Dict[str, Tuple[str, _Handler]] = {
    # Protocols
    "v11_gemini_fetch": ("xeno_protocols_v11", _h_gemini),
    "v11_gopher_fetch": ("xeno_protocols_v11", _h_gopher),
    "v11_ipfs_resolve": ("xeno_protocols_v11", _h_ipfs),
    "v11_activitypub_read": ("xeno_protocols_v11", _h_activitypub),
    "v11_opds_parse": ("xeno_protocols_v11", _h_opds),
    "v11_opml_sync": ("xeno_protocols_v11", _h_opml),
    "v11_webmcp_extract": ("xeno_protocols_v11", _h_webmcp),
    "v11_opensearch_parse": ("xeno_protocols_v11", _h_opensearch),
    "v11_tls_authority": ("xeno_protocols_v11", _h_tls_authority),
    "v11_well_known": ("xeno_protocols_v11", _h_well_known),
    "v11_zensical_export": ("xeno_protocols_v11", _h_zensical),
    "v11_read_it_later": ("xeno_protocols_v11", _h_read_it_later),
    "v11_cache_headers": ("xeno_protocols_v11", _h_cache_headers),
    "v11_element_picker": ("xeno_protocols_v11", _h_element_picker),
    "v11_recipe_bundle": ("xeno_protocols_v11", _h_recipe_bundle),
    "v11_web_regression_corpus": ("xeno_protocols_v11", _h_web_regression_corpus),
    "v11_api_client": ("xeno_protocols_v11", _h_api_client),
    "v11_security_tls_inspect": ("xeno_protocols_v11", _h_security_tls),
    "v11_har_export": ("xeno_protocols_v11", _h_har_export),
    "v11_viewport_presets": ("xeno_protocols_v11", _h_viewport_presets),
    "v11_site_discovery": ("xeno_protocols_v11", _h_site_discovery),
    # Crypto
    "v11_merkle_log": ("xeno_crypto_v11", _h_merkle_log),
    "v11_shamir_split": ("xeno_crypto_v11", _h_shamir),
    "v11_disposable_alias": ("xeno_crypto_v11", _h_disposable_alias),
    "v11_hash_ring_verify": ("xeno_crypto_v11", _h_hash_ring),
    "v11_crdt_merge": ("xeno_crypto_v11", _h_crdt_merge),
    "v11_crypto_shred": ("xeno_crypto_v11", _h_crypto_shred),
    "v11_duress_router": ("xeno_crypto_v11", _h_duress_router),
    "v11_ssh_keystore": ("xeno_crypto_v11", _h_ssh_keystore),
    "v11_ttl_vault": ("xeno_crypto_v11", _h_ttl_vault),
    "v11_diceware_gen": ("xeno_crypto_v11", _h_diceware),
    "v11_memory_hardening": ("xeno_crypto_v11", _h_memory_hardening),
    # Science
    "v11_csv_svg": ("xeno_science_v11", _h_csv_svg),
    "v11_citation_tool": ("xeno_science_v11", _h_citation),
    "v11_sqlite_ro": ("xeno_science_v11", _h_sqlite_ro),
    "v11_si_units": ("xeno_science_v11", _h_si_units),
    "v11_ipynb_render": ("xeno_science_v11", _h_ipynb),
    "v11_rfc_render": ("xeno_science_v11", _h_rfc),
    "v11_chem_mol_smiles": ("xeno_science_v11", _h_chem),
    "v11_pdb_viewer": ("xeno_science_v11", _h_pdb),
    "v11_diff_viewer": ("xeno_science_v11", _h_diff),
    "v11_stats_uncertainty": ("xeno_science_v11", _h_stats),
    "v11_geo_viewer": ("xeno_science_v11", _h_geo),
    "v11_diagram_svg": ("xeno_science_v11", _h_diagram),
    "v11_archive_inspect": ("xeno_science_v11", _h_archive),
    "v11_encoding_eol": ("xeno_science_v11", _h_encoding_eol),
    "v11_session_log": ("xeno_science_v11", _h_session_log),
    "v11_readability": ("xeno_science_v11", _h_readability),
    "v11_flamegraph": ("xeno_science_v11", _h_flamegraph),
    # Workspace & UX
    "v11_auto_archive": ("xeno_workspace_ux_v11", _h_auto_archive),
    "v11_split_grid": ("xeno_workspace_ux_v11", _h_split_grid),
    "v11_scheduled_spaces": ("xeno_workspace_ux_v11", _h_scheduled_spaces),
    "v11_pinned_folders": ("xeno_workspace_ux_v11", _h_pinned_folders),
    "v11_site_boosts": ("xeno_workspace_ux_v11", _h_site_boosts),
    "v11_fuzzy_rank": ("xeno_workspace_ux_v11", _h_fuzzy_rank),
    "v11_visual_timeline": ("xeno_workspace_ux_v11", _h_visual_timeline),
    "v11_topic_grouping": ("xeno_workspace_ux_v11", _h_topic_grouping),
    "v11_mru_stack": ("xeno_workspace_ux_v11", _h_mru_stack),
    "v11_zen_mode": ("xeno_workspace_ux_v11", _h_zen_mode),
    "v11_text_fragment": ("xeno_workspace_ux_v11", _h_text_fragment),
    "v11_tab_snooze": ("xeno_workspace_ux_v11", _h_tab_snooze),
    "v11_sync_scroll": ("xeno_workspace_ux_v11", _h_sync_scroll),
    "v11_tab_tree": ("xeno_workspace_ux_v11", _h_tab_tree),
    "v11_webapp_spec": ("xeno_workspace_ux_v11", _h_webapp_spec),
    "v11_obsidian_clip": ("xeno_workspace_ux_v11", _h_obsidian_clip),
    "v11_tldr_summary": ("xeno_workspace_ux_v11", _h_tldr_summary),
    "v11_local_rag": ("xeno_workspace_ux_v11", _h_local_rag),
    "v11_annotations": ("xeno_workspace_ux_v11", _h_annotations),
    "v11_rsvp_reader": ("xeno_workspace_ux_v11", _h_rsvp),
    "v11_anki_export": ("xeno_workspace_ux_v11", _h_anki),
    "v11_single_file_archive": ("xeno_workspace_ux_v11", _h_single_file_archive),
    "v11_bookmark_health": ("xeno_workspace_ux_v11", _h_bookmark_health),
    "v11_theme_amoled": ("xeno_workspace_ux_v11", _h_theme_amoled),
    "v11_vim_hints": ("xeno_workspace_ux_v11", _h_vim_hints),
    "v11_ui_density": ("xeno_workspace_ux_v11", _h_ui_density),
    "v11_typography_presets": ("xeno_workspace_ux_v11", _h_typography),
    "v11_shortcut_store": ("xeno_workspace_ux_v11", _h_shortcut_store),
    "v11_import_bookmarks": ("xeno_workspace_ux_v11", _h_import_bookmarks),
    "v11_privacy_energy_dashboard": ("xeno_workspace_ux_v11", _h_privacy_energy),
    "v11_colorblind_css": ("xeno_workspace_ux_v11", _h_colorblind_css),
    "v11_freeze_anims": ("xeno_workspace_ux_v11", _h_freeze_anims),
    "v11_bionic_reading": ("xeno_workspace_ux_v11", _h_bionic),
    "v11_night_kelvin": ("xeno_workspace_ux_v11", _h_night_kelvin),
    "v11_pomodoro_eye_care": ("xeno_workspace_ux_v11", _h_pomodoro),
    "v11_window_pin_opacity": ("xeno_workspace_ux_v11", _h_window_pin_opacity),
    "v11_wcag_spacing": ("xeno_workspace_ux_v11", _h_wcag_spacing),
    "v11_unsaved_forms_check": ("xeno_workspace_ux_v11", _h_unsaved_forms),
    "v11_rtl_mirror": ("xeno_workspace_ux_v11", _h_rtl_mirror),
}


def dispatch_v11_command(
    cmd_id: str,
    context: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Safely dispatch a v11 command id via lazy allowlisted module imports."""
    entry = _DISPATCH_TABLE.get(cmd_id)
    if entry is None:
        return {
            "ok": False,
            "cmd_id": cmd_id,
            "error": f"Unknown v11 command: {cmd_id!r}",
        }
    module_name, handler = entry
    ctx = context if context is not None else {}
    try:
        result = handler(ctx)
        return {
            "ok": True,
            "cmd_id": cmd_id,
            "module": module_name,
            "result": result,
        }
    except Exception as exc:
        return {
            "ok": False,
            "cmd_id": cmd_id,
            "module": module_name,
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# Centralized v12 Command Palette Catalog (65 entries across 5 Wave 1 modules)
# ---------------------------------------------------------------------------

V12_COMMAND_CATALOG: List[Dict[str, str]] = [
    # --- Post-Quantum Crypto & Network (xeno_crypto_pq_v12, 8 items) ---
    _cmd("v12_xsync3_hybrid", "🔐 XSYNC3 ML-KEM-768 + X25519 Hybrid Sync (#301)", "xsync3 ml-kem kyber x25519 post-quantum hybrid sync v12", "crypto_pq", "#301"),
    _cmd("v12_pq_manifest", "✍ PQ WOTS+/Merkle + Ed25519 Manifest Sign/Verify (#302)", "pq post-quantum wots merkle ed25519 manifest signature v12", "crypto_pq", "#302"),
    _cmd("v12_xvm_snapshot_seal", "🛡 Ed25519 XVM Snapshot Seal/Verify (#314)", "ed25519 xvm snapshot seal verify rfc8032 v12", "crypto_pq", "#314"),
    _cmd("v12_age_v1", "🗝 age v1 Encrypt/Decrypt (X25519 Armor) (#308)", "age v1 encrypt decrypt x25519 armor v12", "crypto_pq", "#308"),
    _cmd("v12_dane_tlsa", "🌐 DANE / TLSA DNS Query & Cert Match (#315)", "dane tlsa dns query certificate verify v12", "crypto_pq", "#315"),
    _cmd("v12_ct_sct_audit", "📜 Certificate Transparency SCT Auditor (#316)", "certificate transparency sct rfc6962 audit v12", "crypto_pq", "#316"),
    _cmd("v12_lan_p2p_sync", "📡 Encrypted LAN P2P Direct Sync (#193)", "lan p2p direct sync xsync3 local network v12", "crypto_pq", "#193"),
    _cmd("v12_ephemeral_tab_share", "📱 Ephemeral #fragment Tab-to-Phone Share (#197)", "ephemeral fragment tab phone share e2ee v12", "crypto_pq", "#197"),
    # --- Spatial UI, Audio & Accessibility (xeno_spatial_v12, 19 items) ---
    _cmd("v12_spatial_tab_board", "🗂 Spatial Tab Board Canvas SVG/HTML (#121)", "spatial tab board canvas cards svg html v12", "spatial", "#121"),
    _cmd("v12_peek_overlay", "👁 Build Peek Overlay Preview JS (#123)", "peek overlay preview modal js arc v12", "spatial", "#123"),
    _cmd("v12_collab_easel", "🎨 Collaborative Easel CRDT Canvas (#128)", "collaborative easel crdt canvas sticky rect svg v12", "spatial", "#128"),
    _cmd("v12_ephemeral_bubble", "🫧 Little Arc Ephemeral Bubble Spec (#140)", "little arc ephemeral bubble window spec v12", "spatial", "#140"),
    _cmd("v12_arxiv_toolkit", "📄 ArXiv Paper Citation Graph Toolkit (#148)", "arxiv paper citation graph pagerank bibtex svg v12", "spatial", "#148"),
    _cmd("v12_mouse_gestures", "🖱 Mouse Gesture Recognizer (#164)", "mouse gesture trail recognizer bind v12", "spatial", "#164"),
    _cmd("v12_rocker_gestures", "⇄ Rocker Gesture State Machine (#165)", "rocker gesture wheel left right back forward v12", "spatial", "#165"),
    _cmd("v12_soundscape_wav", "🌧 Synthesize Ambient Soundscape WAV (#167)", "soundscape wav rain brown noise cafe lofi ambient v12", "spatial", "#167"),
    _cmd("v12_ui_sound_pack", "🔔 UI Sound Pack Synthesizer (#168)", "ui sound pack minimal synth wav click chime v12", "spatial", "#168"),
    _cmd("v12_toolbar_layout", "🔧 Customizable Toolbar Layout Store (#169)", "toolbar layout customize reorder hide show v12", "spatial", "#169"),
    _cmd("v12_ntp_widgets", "🧩 NTP Widget Registry Dashboard (#171)", "ntp new tab widget registry dashboard html v12", "spatial", "#171"),
    _cmd("v12_wallpaper_svg", "🌌 Generate Procedural Wallpaper SVG (#172)", "procedural wallpaper svg aurora mesh grid v12", "spatial", "#172"),
    _cmd("v12_spring_physics", "🌀 Spring Physics 1D Motion Stepper (#173)", "spring physics animation damping motion stepper v12", "spatial", "#173"),
    _cmd("v12_reading_ruler", "📏 Build Reading Ruler Focus Band JS (#174)", "reading ruler focus band accessibility js v12", "spatial", "#174"),
    _cmd("v12_context_menu_cfg", "📋 Context Menu Config Store (#177)", "context menu config customize items v12", "spatial", "#177"),
    _cmd("v12_vertical_tab_bar", "◧ Vertical Auto-Hide Tab Bar Layout (#178)", "vertical tab bar layout auto hide sidebar v12", "spatial", "#178"),
    _cmd("v12_screen_loupe", "🔍 Build Screen Loupe Magnifier JS (#363)", "screen loupe magnifier zoom accessibility js v12", "spatial", "#363"),
    _cmd("v12_braille_export", "⠿ Export Simplified Unicode Braille (#365)", "braille unicode brf export accessibility v12", "spatial", "#365"),
    _cmd("v12_tab_mindmap_svg", "🧠 Build Open-Tabs Mind-Map SVG (#375)", "tab mindmap svg graph cluster visual v12", "spatial", "#375"),
    # --- DevTools & Realtime (xeno_devtools_v12, 6 items) ---
    _cmd("v12_js_console_capture", "🖥 JS Console Capture Ring Buffer (#186)", "js console capture log ring buffer json html v12", "devtools", "#186"),
    _cmd("v12_network_throttle", "🐌 Network Throttle Profile & Shim JS (#189)", "network throttle latency bandwidth offline shim js v12", "devtools", "#189"),
    _cmd("v12_module_marketplace", "🛒 Signed Module Marketplace Verify (#191)", "signed module marketplace hmac sha256 verify v12", "devtools", "#191"),
    _cmd("v12_native_messaging", "📨 Native Messaging 4-Byte LE Codec (#196)", "native messaging webextension codec framing json v12", "devtools", "#196"),
    _cmd("v12_latex_table_extract", "∑ Extract LaTeX Equations & Tables (#338)", "latex equation markdown table extract science v12", "devtools", "#338"),
    _cmd("v12_realtime_ws_sse", "⚡ WebSocket RFC 6455 & SSE Client (#394)", "websocket rfc6455 sse realtime frame jsonl v12", "devtools", "#394"),
    # --- Media, Local AI & Proxy (xeno_media_ai_v12, 18 items) ---
    _cmd("v12_pdf_export", "📕 Export XL Boxes to Multi-Page PDF-1.4 (#116)", "pdf export 1.4 xref xl boxes print v12", "media_ai", "#116"),
    _cmd("v12_local_page_qa", "❓ Local Grounded Page Q&A (#142)", "local page qa extractive citations offline ai v12", "media_ai", "#142"),
    _cmd("v12_offline_translator", "🌍 Offline Phrase/Glossary Translator (#144)", "offline translator en fr de es ar glossary v12", "media_ai", "#144"),
    _cmd("v12_local_tts", "🔊 Local TTS Engine (SAPI/espeak/Piper/WAV) (#145)", "tts text to speech sapi espeak piper wav v12", "media_ai", "#145"),
    _cmd("v12_whisper_bridge", "🎙 Local Whisper.cpp Planner & SRT/VTT (#146)", "whisper cpp stt transcript srt vtt v12", "media_ai", "#146"),
    _cmd("v12_multitab_synthesis", "📊 Multi-Tab Consensus & Divergence (#150)", "multitab synthesis consensus divergence redundancy v12", "media_ai", "#150"),
    _cmd("v12_media_library", "🎬 Offline Media Library & Playlists (#152)", "media library playlists resume store v12", "media_ai", "#152"),
    _cmd("v12_sponsorblock", "⏭ SponsorBlock Privacy-Hashed Skipper (#153)", "sponsorblock k-anonymity hash skip segments v12", "media_ai", "#153"),
    _cmd("v12_mini_audio_sidebar", "🎵 Mini Audio Sidebar Queue State (#154)", "mini audio sidebar queue player volume repeat v12", "media_ai", "#154"),
    _cmd("v12_gif89a_encode", "🎞 Animated GIF89a LZW Encoder (#156)", "gif gif89a lzw animated encode frames v12", "media_ai", "#156"),
    _cmd("v12_lufs_replaygain", "🎚 PCM16 LUFS Loudness & ReplayGain (#157)", "lufs replaygain loudness pcm16 audio normalize v12", "media_ai", "#157"),
    _cmd("v12_plugin_sandbox", "📦 Bounded Plugin Sandbox Runner (#192)", "plugin sandbox subprocess memory timeout env v12", "media_ai", "#192"),
    _cmd("v12_zim_reader", "📚 Kiwix ZIM Offline Archive Reader (#340)", "zim kiwix wikipedia offline archive reader v12", "media_ai", "#340"),
    _cmd("v12_voice_commands", "🗣 Voice Command Router (EN/FR) (#364)", "voice command router hands free en fr intent v12", "media_ai", "#364"),
    _cmd("v12_dictation_engine", "✍ Dictation Punctuation Post-Processor (#373)", "dictation punctuation voice token processor v12", "media_ai", "#373"),
    _cmd("v12_voice_memo_store", "🎧 Local Voice Memo Store (.xaud/WAV) (#378)", "voice memo store xaud wav url origin v12", "media_ai", "#378"),
    _cmd("v12_irc_matrix_chat", "💬 IRC RFC 1459 & Matrix /sync Parser (#385)", "irc matrix sync chat lightweight client v12", "media_ai", "#385"),
    _cmd("v12_local_dev_proxy", "🔀 Local SOCKS5 / HTTP CONNECT Proxy (#391)", "socks5 http connect local dev proxy routes v12", "media_ai", "#391"),
    # --- Hardware, OS & Security Probes (xeno_hw_os_v12, 14 items) ---
    _cmd("v12_accent_solar_theme", "🌅 System Accent & Solar Theme (#162)", "windows dwm accent solar theme sunrise sunset v12", "hw_os", "#162"),
    _cmd("v12_monitor_topology", "🖥 Monitor Topology Geometry Store (#180)", "monitor topology signature geometry save restore v12", "hw_os", "#180"),
    _cmd("v12_webauthn_passkeys", "🪪 WebAuthn & Passkey Metadata Probe (#195)", "webauthn passkey metadata rp credential probe v12", "hw_os", "#195"),
    _cmd("v12_tpm2_probe", "🔒 TPM 2.0 / CNG Hardware Probe (#303)", "tpm 2.0 cng hardware security probe v12", "hw_os", "#303"),
    _cmd("v12_windows_hello", "👤 Windows Hello Unlock Probe (#304)", "windows hello biometric unlock prompt v12", "hw_os", "#304"),
    _cmd("v12_fido2_hmac_secret", "🔑 FIDO2 hmac-secret Request/Parse (#305)", "fido2 hmac-secret ctap2 webauthn vault v12", "hw_os", "#305"),
    _cmd("v12_hugepage_info", "🧠 Huge-Page Memory Allocation Info (#349)", "hugepage large pages memory buffer info v12", "hw_os", "#349"),
    _cmd("v12_refresh_rates", "⚡ Monitor Refresh Rates Probe (VRR) (#352)", "monitor refresh rate hz vrr display probe v12", "hw_os", "#352"),
    _cmd("v12_icc_color_space", "🎨 ICC Profile Parse & RGB Convert (#355)", "icc color profile parse srgb display-p3 convert v12", "hw_os", "#355"),
    _cmd("v12_energy_estimate", "🔋 Process Energy / Power Estimate (#356)", "energy power watts joules cpu wakeups estimate v12", "hw_os", "#356"),
    _cmd("v12_lazy_dll_loader", "⚙ Lazy Allowlisted DLL Loader (#360)", "lazy dll loader ctypes winmode allowlist v12", "hw_os", "#360"),
    _cmd("v12_ink_canvas", "✒ Stylus Ink Stroke Canvas SVG (#361)", "ink stroke stylus pressure tilt svg canvas v12", "hw_os", "#361"),
    _cmd("v12_xinput_gamepad", "🎮 XInput Gamepad Navigation Controller (#371)", "xinput gamepad controller probe buttons map v12", "hw_os", "#371"),
    _cmd("v12_subtitle_overlay", "💬 Subtitle Overlay (SRT/VTT) Formatter (#374)", "subtitle overlay srt vtt caption accessibility v12", "hw_os", "#374"),
]

V12_COMMAND_IDS: frozenset[str] = frozenset(c["id"] for c in V12_COMMAND_CATALOG)


def is_v12_command(cmd_id: str) -> bool:
    """Return True if ``cmd_id`` belongs to the centralized v12 command catalog."""
    return cmd_id in V12_COMMAND_IDS


# --- Lazy v12 Handlers: xeno_crypto_pq_v12 ---


def _h12_xsync3_hybrid(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    if ctx.get("b64_blob") and ctx.get("recipient_sk"):
        return {"payload": c.xsync3_decrypt_bundle(str(ctx["b64_blob"]), bytes(ctx["recipient_sk"]), aad=bytes(ctx.get("aad") or b""))}
    sk = ctx.get("recipient_sk")
    pk = ctx.get("recipient_pk")
    if pk is None:
        sk, pk = c.xsync3_hybrid_keygen()
    raw_payload = ctx.get("payload")
    payload: Mapping[str, Any] = raw_payload if isinstance(raw_payload, Mapping) else {"source": "xeno-v12"}
    aad = bytes(ctx.get("aad") or b"")
    blob = c.xsync3_encrypt_bundle(payload, bytes(pk), aad=aad)
    out: Dict[str, Any] = {"magic": c.XSYNC3_MAGIC.decode("ascii"), "version": c.XSYNC3_VERSION.decode("ascii"), "blob_len": len(blob), "b64_blob": blob}
    if sk is not None:
        decrypted = c.xsync3_decrypt_bundle(blob, bytes(sk), aad=aad)
        out["roundtrip_ok"] = decrypted == dict(payload)
    return out


def _h12_pq_manifest(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    if ctx.get("signed_manifest") is not None and ctx.get("public_key") is not None:
        return {"valid": bool(c.pq_verify_manifest(ctx["signed_manifest"], ctx["public_key"]))}
    manifest = ctx.get("manifest") if isinstance(ctx.get("manifest"), Mapping) else {"version": "v12.0.0"}
    sk = ctx.get("secret_key")
    pk = ctx.get("public_key")
    if sk is None or pk is None:
        sk, pk = c.pq_keygen(tree_height=int(ctx.get("tree_height", 2)))
    signed = c.pq_sign_manifest(manifest, sk)
    return {"signed_manifest": signed, "public_key": pk, "valid": bool(c.pq_verify_manifest(signed, pk))}


def _h12_xvm_snapshot_seal(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    raw = ctx.get("snapshot_bytes")
    data = bytes(raw) if raw is not None else b"xvm-snapshot-v12"
    if ctx.get("envelope") is not None:
        expected_pk = bytes(ctx["expected_public_key"]) if ctx.get("expected_public_key") is not None else None
        return {"valid": bool(c.verify_xvm_snapshot(data, ctx["envelope"], expected_public_key=expected_pk))}
    sk, pk = c.ed25519_keygen(bytes(ctx["seed"]) if ctx.get("seed") is not None else None)
    envelope = c.seal_xvm_snapshot(data, sk, metadata=ctx.get("metadata"))
    return {"envelope": envelope, "public_key_hex": pk.hex(), "valid": bool(c.verify_xvm_snapshot(data, envelope, expected_public_key=pk))}


def _h12_age_v1(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    if ctx.get("ciphertext") is not None and ctx.get("identities") is not None:
        ct = ctx["ciphertext"].encode("ascii") if isinstance(ctx["ciphertext"], str) else bytes(ctx["ciphertext"])
        return {"plaintext": c.age_decrypt(ct, ctx["identities"])}
    raw = ctx.get("plaintext")
    pt = raw.encode("utf-8") if isinstance(raw, str) else (bytes(raw) if raw is not None else b"xeno-age-v12")
    recipients = ctx.get("recipients")
    identity = None
    if recipients is None:
        identity, pub = c.age_generate_keypair()
        recipients = pub
    armor = bool(ctx.get("armor", True))
    ct = c.age_encrypt(pt, recipients, armor=armor)
    out: Dict[str, Any] = {"ciphertext": ct, "recipient": recipients if isinstance(recipients, str) else list(recipients)}
    if identity is not None:
        out["roundtrip_ok"] = c.age_decrypt(ct, identity) == pt
    return out


def _h12_dane_tlsa(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    if ctx.get("rdata") is not None:
        rec = c.parse_tlsa_rr(bytes(ctx["rdata"]))
        out: Dict[str, Any] = {"record": rec}
        if ctx.get("cert_der") is not None:
            spki = bytes(ctx["spki_der"]) if ctx.get("spki_der") is not None else None
            out["verified"] = bool(c.verify_cert_against_tlsa(bytes(ctx["cert_der"]), rec, spki_der=spki))
        return out
    hostname = str(ctx.get("hostname") or "example.org")
    port = int(ctx.get("port", 443))
    proto = str(ctx.get("proto") or "tcp")
    query = c.build_tlsa_dns_query(hostname, port=port, proto=proto)
    return {"hostname": hostname, "port": port, "proto": proto, "query_len": len(query), "query_bytes": query}


def _h12_ct_sct_audit(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    scts = c.parse_sct_list(bytes(ctx["raw_sct_list"])) if ctx.get("raw_sct_list") is not None else list(ctx.get("scts") or ())
    return dict(c.audit_certificate_transparency(scts, min_scts=int(ctx.get("min_scts", 2)), min_distinct_logs=int(ctx.get("min_distinct_logs", 2))))


def _h12_lan_p2p_sync(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    if ctx.get("host") and ctx.get("port") and ctx.get("payload") is not None:
        client = c.LanP2pSyncClient(str(ctx["host"]), int(ctx["port"]), pre_shared_key=ctx.get("pre_shared_key"))
        return dict(client.send_sync_bundle(ctx["payload"]))
    return {"ready": False, "requires": ["host", "port", "payload"], "protocol": "XSYNC3", "server_cls": c.LanP2pSyncServer.__name__}


def _h12_ephemeral_tab_share(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    c = _load_mod("xeno_crypto_pq_v12")
    if ctx.get("share_url") and ctx.get("server_payload") is not None:
        return dict(c.decrypt_ephemeral_tab_share(str(ctx["share_url"]), ctx["server_payload"], now=ctx.get("now")))
    url = str(ctx.get("url") or "https://example.org/")
    share = c.create_ephemeral_tab_share(url, title=str(ctx.get("title") or "Shared Tab"), content=str(ctx.get("content") or ""), ttl_seconds=int(ctx.get("ttl_seconds", 900)))
    return dict(share)


# --- Lazy v12 Handlers: xeno_spatial_v12 ---


def _h12_spatial_tab_board(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    board = s.SpatialTabBoard(name=str(ctx.get("name") or "Main Board"), storage_path=ctx.get("storage_path"))
    for card in ctx.get("cards") or ():
        if isinstance(card, Mapping):
            board.add_card(str(card.get("title") or "Tab"), str(card.get("url") or "https://example.org/"))
    return {"cards": board.list_cards(), "svg": board.to_svg(), "html": board.to_html()}


def _h12_peek_overlay(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    return {"js": s.build_peek_overlay_js(max_width_pct=int(ctx.get("max_width_pct", 72)), max_height_pct=int(ctx.get("max_height_pct", 78)), close_on_escape=bool(ctx.get("close_on_escape", True)))}


def _h12_collab_easel(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    easel = s.CollaborativeEasel(easel_id=str(ctx.get("easel_id") or "easel-main"), author=str(ctx.get("author") or "local"))
    if ctx.get("sticky_text"):
        easel.add_sticky(str(ctx["sticky_text"]), float(ctx.get("x", 40.0)), float(ctx.get("y", 40.0)))
    return {"items": easel.get_active_items(), "svg": easel.to_svg(), "html": easel.to_html()}


def _h12_ephemeral_bubble(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    spec = s.EphemeralBubbleSpec(str(ctx.get("url") or "https://example.org/"), width=int(ctx.get("width", 440)), height=int(ctx.get("height", 580)), ttl_seconds=float(ctx.get("ttl_seconds", 300.0)))
    return {"spec": spec.to_dict(), "cleaned_url": spec.cleaned_url(), "expired": spec.is_expired()}


def _h12_arxiv_toolkit(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    tk = s.ArxivPaperToolkit()
    text = str(ctx.get("text") or "See arXiv:2510.21861 for details.")
    ids = tk.extract_arxiv_ids(text)
    for aid in ids:
        tk.add_paper(aid, title=str(ctx.get("title") or aid))
    return {"arxiv_ids": ids, "papers": tk.list_papers(), "bibtex": "\n\n".join(tk.export_bibtex(aid) for aid in ids), "svg": tk.to_svg()}


def _h12_mouse_gestures(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    rec = s.MouseGestureRecognizer()
    points = ctx.get("points") or ((0, 0), (-60, 0))
    gesture = rec.recognize(points)
    return {"gesture": gesture, "action": rec.resolve(points), "bindings": rec.list_bindings()}


def _h12_rocker_gestures(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    sm = s.RockerGestureStateMachine()
    action = None
    if ctx.get("sequence") == "right_left":
        sm.press("right")
        action = sm.press("left")
    elif ctx.get("sequence") == "left_right":
        sm.press("left")
        action = sm.press("right")
    return {"action": action}


def _h12_soundscape_wav(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    preset = str(ctx.get("preset") or "rain")
    wav = s.synthesize_soundscape_wav(preset=preset, duration_s=float(ctx.get("duration_s", 0.25)), sample_rate=int(ctx.get("sample_rate", 22050)), volume=float(ctx.get("volume", 0.5)))
    return {"preset": preset, "presets": list(s.SOUNDSCAPE_PRESETS), "wav_bytes": wav, "byte_len": len(wav)}


def _h12_ui_sound_pack(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    eng = s.UiSoundPackEngine(pack=str(ctx.get("pack") or "minimal"))
    event = str(ctx.get("event") or eng.list_events()[0])
    wav = eng.render_event_wav(event)
    return {"packs": eng.list_packs(), "events": eng.list_events(), "event": event, "wav_len": len(wav)}


def _h12_toolbar_layout(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    store = s.ToolbarLayoutStore(storage_path=ctx.get("storage_path"))
    errors = store.validate()
    return {"layout": store.get_layout(), "valid": not errors, "errors": errors}


def _h12_ntp_widgets(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    reg = s.NtpWidgetRegistry(register_defaults=True)
    return {"widgets": reg.list_widgets(), "html": reg.render_dashboard_html()}


def _h12_wallpaper_svg(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    style = str(ctx.get("style") or "aurora")
    svg = s.generate_procedural_wallpaper_svg(style=style, seed=int(ctx.get("seed", 1337)), width=int(ctx.get("width", 1280)), height=int(ctx.get("height", 720)))
    return {"style": style, "styles": list(s.WALLPAPER_STYLES), "svg": svg}


def _h12_spring_physics(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    sp = s.SpringPhysics1D(position=float(ctx.get("position", 0.0)), target=float(ctx.get("target", 1.0)))
    pos = sp.step(float(ctx.get("dt", 0.016)))
    return {"position": pos, "velocity": sp.velocity, "regime": sp.regime(), "settled": sp.is_settled()}


def _h12_reading_ruler(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    return {"js": s.build_reading_ruler_js(band_height_px=int(ctx.get("band_height_px", 44)), dim_opacity=float(ctx.get("dim_opacity", 0.48)))}


def _h12_context_menu_cfg(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    store = s.ContextMenuConfigStore(storage_path=ctx.get("storage_path"))
    contexts = store.list_contexts()
    selected = str(ctx.get("context") or (contexts[0] if contexts else "page"))
    return {"contexts": contexts, "menu": store.get_menu(selected)}


def _h12_vertical_tab_bar(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    layout = s.VerticalTabBarLayout(edge=str(ctx.get("edge") or "left"), pinned=bool(ctx.get("pinned", False)))
    return {"rects": layout.compute_rects(int(ctx.get("viewport_w", 1280)), int(ctx.get("viewport_h", 720)), int(ctx.get("tab_count", 5))), "css_vars": layout.to_css_vars()}


def _h12_screen_loupe(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    return {"js": s.build_screen_loupe_js(zoom=float(ctx.get("zoom", 2.5)), diameter_px=int(ctx.get("diameter_px", 220)))}


def _h12_braille_export(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    content = ctx.get("content") if ctx.get("content") is not None else "XENO Browser v12"
    return dict(s.export_braille_simplified(content, max_line_width=int(ctx.get("max_line_width", 40)), include_ascii_brf=bool(ctx.get("include_ascii_brf", False))))


def _h12_tab_mindmap_svg(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    s = _load_mod("xeno_spatial_v12")
    tabs = list(ctx.get("tabs") or ())
    return {"svg": s.build_tab_mindmap_svg(tabs, root_title=str(ctx.get("root_title") or "Open Tabs"))}


# --- Lazy v12 Handlers: xeno_devtools_v12 ---


def _h12_js_console_capture(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    d = _load_mod("xeno_devtools_v12")
    cap = d.JsConsoleCapture(max_entries=int(ctx.get("max_entries", 1000)))
    for entry in ctx.get("entries") or ():
        if isinstance(entry, Mapping):
            cap.record(str(entry.get("level") or "log"), str(entry.get("message") or ""), origin=str(entry.get("origin") or "about:blank"))
    return {"counts": cap.counts_by_level(), "json": cap.export_json(), "html": cap.export_html()}


def _h12_network_throttle(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    d = _load_mod("xeno_devtools_v12")
    preset = str(ctx.get("preset") or "fast_3g")
    profile = d.NetworkThrottleProfile.from_preset(preset if preset in d.NETWORK_THROTTLE_PRESETS else next(iter(d.NETWORK_THROTTLE_PRESETS)))
    return {"profile": profile.to_dict(), "presets": sorted(d.NETWORK_THROTTLE_PRESETS.keys()), "shim_js": d.build_throttle_shim_js(profile)}


def _h12_module_marketplace(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    d = _load_mod("xeno_devtools_v12")
    mp = d.SignedModuleMarketplace()
    if ctx.get("secret") is not None and ctx.get("key_id") and ctx.get("code_bytes") is not None:
        key_id = str(ctx["key_id"])
        secret = bytes(ctx["secret"])
        mp.add_trusted_key(key_id, secret)
        manifest = d.sign_module_manifest(str(ctx.get("module_id") or "demo_mod"), str(ctx.get("version") or "1.0.0"), bytes(ctx["code_bytes"]), key_id=key_id, secret=secret)
        verify_code = bytes(ctx.get("verify_code_bytes", ctx["code_bytes"]))
        ver = mp.verify(manifest, verify_code)
        return {"manifest": manifest, "verified": bool(ver.get("ok")), "verification": ver, "catalog": mp.export_catalog()}
    return {"modules": mp.list_modules(), "catalog": mp.export_catalog()}


def _h12_native_messaging(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    d = _load_mod("xeno_devtools_v12")
    codec = d.NativeMessagingCodec(max_bytes=int(ctx.get("max_bytes", 1048576)))
    if ctx.get("raw_bytes") is not None:
        msg, rest = codec.decode_bytes(bytes(ctx["raw_bytes"]))
        return {"message": msg, "remaining_len": len(rest)}
    payload = ctx.get("payload") if ctx.get("payload") is not None else {"type": "ping"}
    encoded = codec.encode(payload)
    decoded, _ = codec.decode_bytes(encoded)
    return {"encoded": encoded, "byte_len": len(encoded), "decoded": decoded}


def _h12_latex_table_extract(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    d = _load_mod("xeno_devtools_v12")
    text = str(ctx.get("text") or "| k | v |\n| - | - |\n| a | 1 |\n")
    return dict(d.extract_latex_and_tables(text))


def _h12_realtime_ws_sse(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    d = _load_mod("xeno_devtools_v12")
    client = d.DevRealtimeClient(endpoint=str(ctx.get("endpoint") or "ws://127.0.0.1:8080/ws"))
    if ctx.get("sse_chunk"):
        client.feed_sse(str(ctx["sse_chunk"]))
        client.flush_sse()
    if ctx.get("ws_message") is not None:
        frame = d.encode_ws_frame(str(ctx["ws_message"]), masked=True)
        client.receive_ws_frame(frame)
    return {"summary": client.summary(), "events": client.events()}


# --- Lazy v12 Handlers: xeno_media_ai_v12 ---


def _h12_pdf_export(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    pages = ctx.get("pages") or [{"text": "XENO-Browser v12 PDF Export"}]
    pdf = m.render_xl_boxes_to_pdf(pages, title=str(ctx.get("title") or "XENO Export"))
    return {"pdf_bytes": pdf, "byte_len": len(pdf), "header": pdf[:8].decode("ascii", errors="replace")}


def _h12_local_page_qa(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    qa = m.LocalPageQA()
    doc_text = str(ctx.get("text") or "XENO Browser runs local-first with zero external dependencies.")
    qa.index_document(str(ctx.get("doc_id") or "doc1"), doc_text, title=str(ctx.get("title") or "Page"))
    question = str(ctx.get("question") or "How does XENO run?")
    return dict(qa.ask(question, top_k=int(ctx.get("top_k", 3)), use_endpoint=False))


def _h12_offline_translator(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    tr = m.OfflineTranslator()
    text = str(ctx.get("text") or "hello world")
    target = str(ctx.get("target_lang") or "fr")
    return dict(tr.translate(text, target_lang=target, source_lang=str(ctx.get("source_lang") or "auto")))


def _h12_local_tts(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    eng = m.LocalTtsEngine()
    text = str(ctx.get("text") or "XENO Browser ready")
    plan = eng.build_speech_plan(text)
    out: Dict[str, Any] = {"backends": eng.detect_backends(), "plan": plan}
    if ctx.get("synthesize_wav"):
        out["wav_bytes"] = eng.synthesize_fallback_wav(text)
    return out


def _h12_whisper_bridge(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    wb = m.LocalWhisperBridge()
    transcript = str(ctx.get("transcript") or "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHello XENO\n")
    return {"cues": wb.parse_transcript(transcript)}


def _h12_multitab_synthesis(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    pages = ctx.get("pages") or [{"url": "https://a.example", "title": "A", "text": "fast private browser"}]
    return dict(m.analyze_multitab_synthesis(pages))


def _h12_media_library(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    path = ctx.get("path")
    if not path:
        return {"ready": False, "requires": ["path"]}
    store = m.MediaLibraryStore(path)
    return {"items": store.list_items(), "playlists": store.list_playlists()}


def _h12_sponsorblock(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    sb = m.SponsorBlockClient()
    vid = str(ctx.get("video_id") or "dQw4w9WgXcQ")
    return dict(sb.build_lookup_url(vid))


def _h12_mini_audio_sidebar(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    state = m.MiniAudioSidebarState(path=ctx.get("path"))
    return dict(state.snapshot())


def _h12_gif89a_encode(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    w = int(ctx.get("width", 2))
    h = int(ctx.get("height", 2))
    frames = ctx.get("frames") or [bytes([242, 201, 125, 255]) * (w * h)]
    gif = m.encode_gif89a_frames(frames, w, h, delay_cs=int(ctx.get("delay_cs", 10)))
    return {"gif_bytes": gif, "byte_len": len(gif), "header": gif[:6].decode("ascii", errors="replace")}


def _h12_lufs_replaygain(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    pcm = bytes(ctx["pcm_bytes"]) if ctx.get("pcm_bytes") is not None else (b"\x00\x10" * 480)
    sr = int(ctx.get("sample_rate", 48000))
    metrics = m.measure_pcm16_loudness_lufs(pcm, sample_rate=sr)
    out: Dict[str, Any] = {"metrics": metrics}
    if ctx.get("apply_gain"):
        out["normalized_pcm"] = m.apply_replaygain_pcm16(pcm, target_lufs=float(ctx.get("target_lufs", -14.0)), sample_rate=sr)
    return out


def _h12_plugin_sandbox(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    runner = m.PluginSandboxRunner(timeout_s=float(ctx.get("timeout_s", 5.0)), memory_limit_mb=int(ctx.get("memory_limit_mb", 128)))
    if ctx.get("cmd"):
        return dict(runner.run_json(ctx["cmd"], ctx.get("payload")))
    return {"ready": False, "requires": ["cmd"], "timeout_s": runner.timeout_s, "memory_limit_mb": runner.memory_limit_mb}


def _h12_zim_reader(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    source = ctx.get("source")
    if source is None:
        source = m.build_minimal_zim_bytes([{"url": "index.html", "title": "Home", "content": b"<p>XENO</p>", "mimetype": "text/html"}], main_page_url="index.html")
    reader = m.ZimArchiveReader(source)
    return {"entries": reader.list_entries(), "checksum_ok": bool(reader.verify_checksum())}


def _h12_voice_commands(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    router = m.VoiceCommandRouter()
    return dict(router.match(str(ctx.get("utterance") or "new tab")))


def _h12_dictation_engine(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    eng = m.DictationEngine()
    return {"text": eng.process(str(ctx.get("text") or "hello comma xeno period"))}


def _h12_voice_memo_store(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    dir_path = ctx.get("dir_path")
    if not dir_path:
        return {"ready": False, "requires": ["dir_path"]}
    store = m.VoiceMemoStore(dir_path)
    return {"memos": store.list_memos()}


def _h12_irc_matrix_chat(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    client = m.LightweightChatClient()
    if ctx.get("matrix_sync") is not None:
        return dict(client.parse_matrix_sync(ctx["matrix_sync"]))
    line = str(ctx.get("irc_line") or ":xeno!u@localhost PRIVMSG #xeno :hello")
    return {"parsed": client.parse_irc_line(line)}


def _h12_local_dev_proxy(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    m = _load_mod("xeno_media_ai_v12")
    proxy = m.LocalDevProxyServer(host=str(ctx.get("host") or "127.0.0.1"), port=int(ctx.get("port", 0)), default_action=str(ctx.get("default_action") or "allow"))
    domain = str(ctx.get("domain") or "example.org")
    dest_port = int(ctx.get("dest_port", 443))
    return {"route": proxy.evaluate_route(domain, dest_port), "stats": proxy.stats()}


# --- Lazy v12 Handlers: xeno_hw_os_v12 ---


def _h12_accent_solar_theme(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    return {
        "system": h.get_windows_accent_and_theme(),
        "solar": h.compute_solar_theme(float(ctx.get("lat", 48.8566)), float(ctx.get("lon", 2.3522)), dt=ctx.get("dt")),
    }


def _h12_monitor_topology(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    sig = h.compute_topology_signature(ctx.get("monitors") or [{"id": "primary", "x": 0, "y": 0, "w": 1920, "h": 1080}])
    path = ctx.get("path")
    if not path:
        return {"ready": False, "requires": ["path"], "signature": sig}
    store = h.MonitorTopologyStore(path)
    return {"signature": sig, "signatures": store.list_signatures()}


def _h12_webauthn_passkeys(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    probe = h.probe_webauthn_and_passkeys()
    path = ctx.get("path")
    if not path:
        return {"probe": probe, "ready_for_store": False}
    store = h.PasskeyMetadataStore(path)
    return {"probe": probe, "rp_entries": store.list_for_rp(str(ctx.get("rp_id") or ""))}


def _h12_tpm2_probe(_ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    return dict(h.probe_tpm2_cng())


def _h12_windows_hello(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    return dict(h.prompt_windows_hello_unlock(reason=str(ctx.get("reason") or "XENO Vault"), allow_ui=bool(ctx.get("allow_ui", False))))


def _h12_fido2_hmac_secret(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    if ctx.get("response") is not None:
        return dict(h.parse_fido2_hmac_secret_response(ctx["response"]))
    salt1 = bytes(ctx.get("salt1") or (b"\x01" * 32))
    cred = bytes(ctx.get("credential_id") or (b"\x02" * 16))
    return dict(h.build_fido2_hmac_secret_request(str(ctx.get("rp_id") or "xeno.local"), cred, salt1))


def _h12_hugepage_info(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    return dict(h.allocate_hugepage_buffer_info(int(ctx.get("size_bytes", 2 * 1024 * 1024))))


def _h12_refresh_rates(_ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    return {"monitors": h.detect_monitor_refresh_rates()}


def _h12_icc_color_space(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    rgb_raw = ctx.get("rgb") or (128, 128, 128)
    rgb = (int(rgb_raw[0]), int(rgb_raw[1]), int(rgb_raw[2]))
    out: Dict[str, Any] = {"converted_rgb": h.convert_color_space_rgb(rgb, profile=str(ctx.get("profile") or "srgb"), source_profile=str(ctx.get("source_profile") or "srgb"))}
    if ctx.get("icc_bytes") is not None:
        out["icc_header"] = h.parse_icc_profile_header(bytes(ctx["icc_bytes"]))
    return out


def _h12_energy_estimate(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    return dict(h.measure_process_energy_estimate(float(ctx.get("cpu_ms", 10.0)), float(ctx.get("wall_ms", 100.0)), wakeups=int(ctx.get("wakeups", 0))))


def _h12_lazy_dll_loader(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    allowed = tuple(ctx.get("allowed_dlls") or ("kernel32.dll",))
    loader = h.LazyDllLoader(allowed)
    check = str(ctx.get("check_dll") or allowed[0])
    return {"allowed": loader.is_allowed(check), "loaded": loader.loaded_names()}


def _h12_ink_canvas(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    canvas = h.InkStrokeCanvas()
    pts = ctx.get("points") or ()
    if pts:
        canvas.begin_stroke(color=str(ctx.get("color") or "#f2c97d"))
        for p in pts:
            if isinstance(p, Mapping):
                canvas.add_point(float(p.get("x", 0.0)), float(p.get("y", 0.0)), pressure=float(p.get("pressure", 0.5)))
        canvas.end_stroke()
    return {"svg": canvas.to_svg()}


def _h12_xinput_gamepad(_ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    ctrl = h.XInputGamepadController()
    return {"probe": ctrl.probe()}


def _h12_subtitle_overlay(ctx: Mapping[str, Any]) -> Dict[str, Any]:
    h = _load_mod("xeno_hw_os_v12")
    ctrl = h.SubtitleOverlayController()
    text = str(ctx.get("subtitles") or "1\n00:00:00,000 --> 00:00:05,000\nXENO Browser v12\n")
    ctrl.load_text(text)
    t_s = float(ctx.get("time_s", 1.0))
    return {"cue": ctrl.cue_at(t_s), "overlay": ctrl.format_overlay(t_s)}


_DISPATCH_TABLE_V12: Dict[str, Tuple[str, _Handler]] = {
    # Crypto PQ & Net
    "v12_xsync3_hybrid": ("xeno_crypto_pq_v12", _h12_xsync3_hybrid),
    "v12_pq_manifest": ("xeno_crypto_pq_v12", _h12_pq_manifest),
    "v12_xvm_snapshot_seal": ("xeno_crypto_pq_v12", _h12_xvm_snapshot_seal),
    "v12_age_v1": ("xeno_crypto_pq_v12", _h12_age_v1),
    "v12_dane_tlsa": ("xeno_crypto_pq_v12", _h12_dane_tlsa),
    "v12_ct_sct_audit": ("xeno_crypto_pq_v12", _h12_ct_sct_audit),
    "v12_lan_p2p_sync": ("xeno_crypto_pq_v12", _h12_lan_p2p_sync),
    "v12_ephemeral_tab_share": ("xeno_crypto_pq_v12", _h12_ephemeral_tab_share),
    # Spatial UI & Accessibility
    "v12_spatial_tab_board": ("xeno_spatial_v12", _h12_spatial_tab_board),
    "v12_peek_overlay": ("xeno_spatial_v12", _h12_peek_overlay),
    "v12_collab_easel": ("xeno_spatial_v12", _h12_collab_easel),
    "v12_ephemeral_bubble": ("xeno_spatial_v12", _h12_ephemeral_bubble),
    "v12_arxiv_toolkit": ("xeno_spatial_v12", _h12_arxiv_toolkit),
    "v12_mouse_gestures": ("xeno_spatial_v12", _h12_mouse_gestures),
    "v12_rocker_gestures": ("xeno_spatial_v12", _h12_rocker_gestures),
    "v12_soundscape_wav": ("xeno_spatial_v12", _h12_soundscape_wav),
    "v12_ui_sound_pack": ("xeno_spatial_v12", _h12_ui_sound_pack),
    "v12_toolbar_layout": ("xeno_spatial_v12", _h12_toolbar_layout),
    "v12_ntp_widgets": ("xeno_spatial_v12", _h12_ntp_widgets),
    "v12_wallpaper_svg": ("xeno_spatial_v12", _h12_wallpaper_svg),
    "v12_spring_physics": ("xeno_spatial_v12", _h12_spring_physics),
    "v12_reading_ruler": ("xeno_spatial_v12", _h12_reading_ruler),
    "v12_context_menu_cfg": ("xeno_spatial_v12", _h12_context_menu_cfg),
    "v12_vertical_tab_bar": ("xeno_spatial_v12", _h12_vertical_tab_bar),
    "v12_screen_loupe": ("xeno_spatial_v12", _h12_screen_loupe),
    "v12_braille_export": ("xeno_spatial_v12", _h12_braille_export),
    "v12_tab_mindmap_svg": ("xeno_spatial_v12", _h12_tab_mindmap_svg),
    # DevTools & Realtime
    "v12_js_console_capture": ("xeno_devtools_v12", _h12_js_console_capture),
    "v12_network_throttle": ("xeno_devtools_v12", _h12_network_throttle),
    "v12_module_marketplace": ("xeno_devtools_v12", _h12_module_marketplace),
    "v12_native_messaging": ("xeno_devtools_v12", _h12_native_messaging),
    "v12_latex_table_extract": ("xeno_devtools_v12", _h12_latex_table_extract),
    "v12_realtime_ws_sse": ("xeno_devtools_v12", _h12_realtime_ws_sse),
    # Media, Local AI & Proxy
    "v12_pdf_export": ("xeno_media_ai_v12", _h12_pdf_export),
    "v12_local_page_qa": ("xeno_media_ai_v12", _h12_local_page_qa),
    "v12_offline_translator": ("xeno_media_ai_v12", _h12_offline_translator),
    "v12_local_tts": ("xeno_media_ai_v12", _h12_local_tts),
    "v12_whisper_bridge": ("xeno_media_ai_v12", _h12_whisper_bridge),
    "v12_multitab_synthesis": ("xeno_media_ai_v12", _h12_multitab_synthesis),
    "v12_media_library": ("xeno_media_ai_v12", _h12_media_library),
    "v12_sponsorblock": ("xeno_media_ai_v12", _h12_sponsorblock),
    "v12_mini_audio_sidebar": ("xeno_media_ai_v12", _h12_mini_audio_sidebar),
    "v12_gif89a_encode": ("xeno_media_ai_v12", _h12_gif89a_encode),
    "v12_lufs_replaygain": ("xeno_media_ai_v12", _h12_lufs_replaygain),
    "v12_plugin_sandbox": ("xeno_media_ai_v12", _h12_plugin_sandbox),
    "v12_zim_reader": ("xeno_media_ai_v12", _h12_zim_reader),
    "v12_voice_commands": ("xeno_media_ai_v12", _h12_voice_commands),
    "v12_dictation_engine": ("xeno_media_ai_v12", _h12_dictation_engine),
    "v12_voice_memo_store": ("xeno_media_ai_v12", _h12_voice_memo_store),
    "v12_irc_matrix_chat": ("xeno_media_ai_v12", _h12_irc_matrix_chat),
    "v12_local_dev_proxy": ("xeno_media_ai_v12", _h12_local_dev_proxy),
    # Hardware & OS
    "v12_accent_solar_theme": ("xeno_hw_os_v12", _h12_accent_solar_theme),
    "v12_monitor_topology": ("xeno_hw_os_v12", _h12_monitor_topology),
    "v12_webauthn_passkeys": ("xeno_hw_os_v12", _h12_webauthn_passkeys),
    "v12_tpm2_probe": ("xeno_hw_os_v12", _h12_tpm2_probe),
    "v12_windows_hello": ("xeno_hw_os_v12", _h12_windows_hello),
    "v12_fido2_hmac_secret": ("xeno_hw_os_v12", _h12_fido2_hmac_secret),
    "v12_hugepage_info": ("xeno_hw_os_v12", _h12_hugepage_info),
    "v12_refresh_rates": ("xeno_hw_os_v12", _h12_refresh_rates),
    "v12_icc_color_space": ("xeno_hw_os_v12", _h12_icc_color_space),
    "v12_energy_estimate": ("xeno_hw_os_v12", _h12_energy_estimate),
    "v12_lazy_dll_loader": ("xeno_hw_os_v12", _h12_lazy_dll_loader),
    "v12_ink_canvas": ("xeno_hw_os_v12", _h12_ink_canvas),
    "v12_xinput_gamepad": ("xeno_hw_os_v12", _h12_xinput_gamepad),
    "v12_subtitle_overlay": ("xeno_hw_os_v12", _h12_subtitle_overlay),
}


def dispatch_v12_command(
    cmd_id: str,
    context: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Safely dispatch a v12 command id via lazy allowlisted module imports."""
    entry = _DISPATCH_TABLE_V12.get(cmd_id)
    if entry is None:
        return {
            "ok": False,
            "cmd_id": cmd_id,
            "error": f"Unknown v12 command: {cmd_id!r}",
        }
    module_name, handler = entry
    ctx = context if context is not None else {}
    try:
        result = handler(ctx)
        return {
            "ok": True,
            "cmd_id": cmd_id,
            "module": module_name,
            "result": result,
        }
    except Exception as exc:
        return {
            "ok": False,
            "cmd_id": cmd_id,
            "module": module_name,
            "error": str(exc),
        }


__all__ = [
    "V11_COMMAND_CATALOG",
    "V11_COMMAND_IDS",
    "V12_COMMAND_CATALOG",
    "V12_COMMAND_IDS",
    "apply_bionic_reading",
    "build_window_pin_opacity",
    "check_dirty_forms_close",
    "compute_rtl_mirror",
    "create_mru_tab_stack",
    "create_pomodoro_timer",
    "create_zen_mode_state",
    "dispatch_v11_command",
    "dispatch_v12_command",
    "get_element_picker_js",
    "get_theme_palette",
    "is_v11_command",
    "is_v12_command",
    "toggle_zen_mode",
]
