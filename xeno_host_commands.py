#!/usr/bin/env python3
"""
XENO-Browser v11.0.0 — Centralized v11 Command Palette Catalog & Lazy Dispatcher.

Pure stdlib, headless-safe, zero GUI side effects on import. Decomposes all v11
protocol, cryptography, scientific/engineering, and workspace/UX command definitions
and dispatchers out of ``xeno_native_host.py`` (#81).

All Wave 1 v11 modules are imported lazily via a strict allowlist so host startup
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
        raise ValueError(f"Disallowed v11 module: {name!r}")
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


__all__ = [
    "V11_COMMAND_CATALOG",
    "V11_COMMAND_IDS",
    "apply_bionic_reading",
    "build_window_pin_opacity",
    "check_dirty_forms_close",
    "compute_rtl_mirror",
    "create_mru_tab_stack",
    "create_pomodoro_timer",
    "create_zen_mode_state",
    "dispatch_v11_command",
    "get_element_picker_js",
    "get_theme_palette",
    "is_v11_command",
    "toggle_zen_mode",
]
