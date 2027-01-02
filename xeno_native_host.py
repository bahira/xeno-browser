#!/usr/bin/env python3
r"""
XENO-Browser v6.7+ — Unified Native Win32 / WebView2 Power-User Host.

Features:
  - ONE single native dark Obsidian Windows window (DWM Immersive Dark Titlebar #06070a)
  - Native WebView2 Network Adblock Shield (WebResourceRequested) with live blocked counter & 1-click toggle
  - Global Ctrl+K Command Palette & XPv4 Semantic Search Overlay across all Workspaces + XVM History
  - Collapsible Arc-Style Vertical Sidebar (Ctrl+B / ☰) + Hot-Switchable Workspaces
    (Perso / Travail / Dev), each with isolated CoreWebView2Environment cookies & bookmarks
  - Intelligent Auto-Sleep (configurable 5m / 10m / 15m / 30m / Off): automatically captures
    idle tabs' DOM to XVM mmap and disposes WebView2 controls to keep RAM < 150 MB
  - Native Side-by-Side Split-View (◫ Split / Ctrl+\) with 2 live WebView2 panes sharing workspace cookies
  - Floating Always-on-Top Picture-in-Picture (📺 PiP / Ctrl+Shift+P) with workspace cookies & opacity toggle
  - Global native shortcuts: Ctrl+K, Ctrl+T, Ctrl+W, Ctrl+L, Ctrl+Tab, Ctrl+B, Ctrl+\, Ctrl+Shift+P, F5, F11, Ctrl+Shift+B
"""

from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from xeno_tabs_state import (
    TAB_GROUP_COLORS,
    assign_tab_group,
    clamp_reorder_target,
    clear_tab_group,
    compute_drop_indicator_x,
    compute_insert_index,
    compute_locked_top_tab_widths,
    detach_tab_command,
    format_grouped_title,
    next_active_after_close,
    reconcile_tab_ops,
    should_trigger_middle_close,
)

try:
    from xeno_daily_driver import normalize_origin as _dd_normalize_origin
except Exception:
    _dd_normalize_origin = None  # type: ignore

try:
    from xeno_updater import CURRENT_VERSION as XENO_CURRENT_VERSION
except Exception:
    XENO_CURRENT_VERSION = "v12.0.0"

try:
    from xeno_power_features import (
        BookmarkFolderTree as _BookmarkFolderTreeCls,
        DomainNotesStore as _DomainNotesStoreCls,
        ReadingListStore as _ReadingListStoreCls,
        SHORTCUTS_CATALOG as _SHORTCUTS_CATALOG,
        SearchBangsEngine as _SearchBangsEngineCls,
        SessionSnapshotStore as _SessionSnapshotStoreCls,
        build_force_dark_toggle_js as _pf_build_force_dark_toggle_js,
        build_site_info_summary as _pf_build_site_info_summary,
        build_speed_dial_ntp_html as _pf_build_speed_dial_ntp_html,
        deduplicate_and_repair_bookmarks as _pf_deduplicate_and_repair_bookmarks,
        encode_qr_matrix as _pf_encode_qr_matrix,
        estimate_tab_memory_mb as _pf_estimate_tab_memory_mb,
        find_duplicate_tabs as _pf_find_duplicate_tabs,
        format_json_or_markdown_html as _pf_format_json_or_markdown_html,
        list_audio_tabs as _pf_list_audio_tabs,
    )
    _DEFAULT_BANGS_ENGINE: Any = _SearchBangsEngineCls()
except Exception:
    _BookmarkFolderTreeCls = None  # type: ignore[assignment,misc]
    _DomainNotesStoreCls = None  # type: ignore[assignment,misc]
    _ReadingListStoreCls = None  # type: ignore[assignment,misc]
    _SHORTCUTS_CATALOG = ()
    _SearchBangsEngineCls = None  # type: ignore[assignment,misc]
    _SessionSnapshotStoreCls = None  # type: ignore[assignment,misc]
    _pf_build_force_dark_toggle_js = None  # type: ignore[assignment]
    _pf_build_site_info_summary = None  # type: ignore[assignment]
    _pf_build_speed_dial_ntp_html = None  # type: ignore[assignment]
    _pf_deduplicate_and_repair_bookmarks = None  # type: ignore[assignment]
    _pf_encode_qr_matrix = None  # type: ignore[assignment]
    _pf_estimate_tab_memory_mb = None  # type: ignore[assignment]
    _pf_find_duplicate_tabs = None  # type: ignore[assignment]
    _pf_format_json_or_markdown_html = None  # type: ignore[assignment]
    _pf_list_audio_tabs = None  # type: ignore[assignment]
    _DEFAULT_BANGS_ENGINE = None

try:
    from xeno_adblock import AdblockEngine as _AdblockEngineCls
except Exception:
    _AdblockEngineCls = None  # type: ignore[assignment,misc]

try:
    from xeno_network_profile import (
        OBFS4_PRESET as _np_OBFS4_PRESET,
        SNOWFLAKE_PRESET as _np_SNOWFLAKE_PRESET,
        TorLifecycleManager as _TorLifecycleManagerCls,
        format_bridge_torrc_lines as _np_format_bridge_torrc_lines,
        strip_tracking_params as _np_strip_tracking_params,
    )
except Exception:
    _np_OBFS4_PRESET = {}
    _np_SNOWFLAKE_PRESET = {}
    _TorLifecycleManagerCls = None  # type: ignore[assignment,misc]
    _np_format_bridge_torrc_lines = None  # type: ignore[assignment]
    _np_strip_tracking_params = None  # type: ignore[assignment]

try:
    from xeno_security_audit import (
        PhishingAllowlistStore as _PhishingAllowlistStoreCls,
        check_navigation_firewall as _sa_check_navigation_firewall,
        compute_file_hashes as _sa_compute_file_hashes,
        detect_homograph_spoof as _sa_detect_homograph_spoof,
        grade_security_headers as _sa_grade_security_headers,
        inspect_download_filename as _sa_inspect_download_filename,
        read_http_stream_bounded as _sa_read_http_stream_bounded,
        redact_secrets as _sa_redact_secrets,
        verify_file_checksum as _sa_verify_file_checksum,
    )
except Exception:
    _PhishingAllowlistStoreCls = None  # type: ignore[assignment,misc]
    _sa_check_navigation_firewall = None  # type: ignore[assignment]
    _sa_compute_file_hashes = None  # type: ignore[assignment]
    _sa_detect_homograph_spoof = None  # type: ignore[assignment]
    _sa_grade_security_headers = None  # type: ignore[assignment]
    _sa_inspect_download_filename = None  # type: ignore[assignment]
    _sa_read_http_stream_bounded = None  # type: ignore[assignment]
    _sa_redact_secrets = None  # type: ignore[assignment]
    _sa_verify_file_checksum = None  # type: ignore[assignment]

try:
    from xeno_smart_ux import (
        SAFE_PAGE_TRANSFORMS as _ux_SAFE_PAGE_TRANSFORMS,
        UnifiedKnowledgeIndex as _UnifiedKnowledgeIndexCls,
        build_clean_print_css as _ux_build_clean_print_css,
        build_diagnostics_html as _ux_build_diagnostics_html,
        dev_tool_transform as _ux_dev_tool_transform,
        eval_omnibox_instant as _ux_eval_omnibox_instant,
        get_safe_page_transform_js as _ux_get_safe_page_transform_js,
        rank_omnibox_frecency as _ux_rank_omnibox_frecency,
        should_exempt_from_sleep as _ux_should_exempt_from_sleep,
        unwrap_redirect_url as _ux_unwrap_redirect_url,
    )
except Exception:
    _ux_SAFE_PAGE_TRANSFORMS = {}
    _UnifiedKnowledgeIndexCls = None  # type: ignore[assignment,misc]
    _ux_build_clean_print_css = None  # type: ignore[assignment]
    _ux_build_diagnostics_html = None  # type: ignore[assignment]
    _ux_dev_tool_transform = None  # type: ignore[assignment]
    _ux_eval_omnibox_instant = None  # type: ignore[assignment]
    _ux_get_safe_page_transform_js = None  # type: ignore[assignment]
    _ux_rank_omnibox_frecency = None  # type: ignore[assignment]
    _ux_should_exempt_from_sleep = None  # type: ignore[assignment]
    _ux_unwrap_redirect_url = None  # type: ignore[assignment]

try:
    from xeno_sqlite_store import XenoSqliteStore as _XenoSqliteStoreCls
except Exception:
    _XenoSqliteStoreCls = None  # type: ignore[assignment,misc]

try:
    from xeno_sync_v3 import (
        LocalFolderSyncAdapter as _LocalFolderSyncAdapterCls,
        SyncRecord as _SyncRecordCls,
        compute_sync_diff as _sync_v3_compute_diff,
        merge_sync_records as _sync_v3_merge_records,
    )
except Exception:
    _LocalFolderSyncAdapterCls = None  # type: ignore[assignment,misc]
    _SyncRecordCls = None  # type: ignore[assignment,misc]
    _sync_v3_compute_diff = None  # type: ignore[assignment]
    _sync_v3_merge_records = None  # type: ignore[assignment]

try:
    from xeno_diagnostics_export import export_diagnostics_zip as _diag_export_zip
except Exception:
    _diag_export_zip = None  # type: ignore[assignment]

try:
    from xeno_password_vault import VaultSessionLock as _VaultSessionLockCls
except Exception:
    _VaultSessionLockCls = None  # type: ignore[assignment,misc]

try:
    from xeno_host_dialogs import (
        build_offline_error_html as _hd_build_offline_error_html,
        download_progress_pct as _hd_download_progress_pct,
        format_cold_start_html as _hd_format_cold_start_html,
        format_cold_start_text as _hd_format_cold_start_text,
        format_crash_dumps_html as _hd_format_crash_dumps_html,
        format_crash_dumps_text as _hd_format_crash_dumps_text,
        format_diagnostics_gui_summary_html as _hd_format_diagnostics_gui_summary_html,
        format_diagnostics_gui_summary_text as _hd_format_diagnostics_gui_summary_text,
        format_domain_switcher_text as _hd_format_domain_switcher_text,
        format_download_row as _hd_format_download_row,
        format_integrity_report_html as _hd_format_integrity_report_html,
        format_integrity_report_text as _hd_format_integrity_report_text,
        format_memory_budget_html as _hd_format_memory_budget_html,
        format_memory_budget_text as _hd_format_memory_budget_text,
        format_privacy_toggles_html as _hd_format_privacy_toggles_html,
        format_privacy_toggles_text as _hd_format_privacy_toggles_text,
        format_profiles_summary_html as _hd_format_profiles_summary_html,
        format_profiles_summary_text as _hd_format_profiles_summary_text,
        format_shortcuts_help_text as _hd_format_shortcuts_help_text,
        format_site_info_text as _hd_format_site_info_text,
        format_site_storage_report_html as _hd_format_site_storage_report_html,
        format_site_storage_report_text as _hd_format_site_storage_report_text,
        format_tab_badge as _hd_format_tab_badge,
        format_tls_certificate_report_html as _hd_format_tls_certificate_report_html,
        format_tls_certificate_report_text as _hd_format_tls_certificate_report_text,
        format_unified_search_html as _hd_format_unified_search_html,
        format_unified_search_text as _hd_format_unified_search_text,
        format_zoom_badge as _hd_format_zoom_badge,
        safe_byte_count as _hd_safe_byte_count,
    )
except Exception:
    _hd_build_offline_error_html = None  # type: ignore[assignment]
    _hd_download_progress_pct = None  # type: ignore[assignment]
    _hd_format_cold_start_html = None  # type: ignore[assignment]
    _hd_format_cold_start_text = None  # type: ignore[assignment]
    _hd_format_crash_dumps_html = None  # type: ignore[assignment]
    _hd_format_crash_dumps_text = None  # type: ignore[assignment]
    _hd_format_diagnostics_gui_summary_html = None  # type: ignore[assignment]
    _hd_format_diagnostics_gui_summary_text = None  # type: ignore[assignment]
    _hd_format_domain_switcher_text = None  # type: ignore[assignment]
    _hd_format_download_row = None  # type: ignore[assignment]
    _hd_format_integrity_report_html = None  # type: ignore[assignment]
    _hd_format_integrity_report_text = None  # type: ignore[assignment]
    _hd_format_memory_budget_html = None  # type: ignore[assignment]
    _hd_format_memory_budget_text = None  # type: ignore[assignment]
    _hd_format_privacy_toggles_html = None  # type: ignore[assignment]
    _hd_format_privacy_toggles_text = None  # type: ignore[assignment]
    _hd_format_profiles_summary_html = None  # type: ignore[assignment]
    _hd_format_profiles_summary_text = None  # type: ignore[assignment]
    _hd_format_shortcuts_help_text = None  # type: ignore[assignment]
    _hd_format_site_info_text = None  # type: ignore[assignment]
    _hd_format_site_storage_report_html = None  # type: ignore[assignment]
    _hd_format_site_storage_report_text = None  # type: ignore[assignment]
    _hd_format_tab_badge = None  # type: ignore[assignment]
    _hd_format_tls_certificate_report_html = None  # type: ignore[assignment]
    _hd_format_tls_certificate_report_text = None  # type: ignore[assignment]
    _hd_format_unified_search_html = None  # type: ignore[assignment]
    _hd_format_unified_search_text = None  # type: ignore[assignment]
    _hd_format_zoom_badge = None  # type: ignore[assignment]
    _hd_safe_byte_count = None  # type: ignore[assignment]

try:
    from xeno_privacy_v9 import (
        BounceTrackingDetector as _BounceTrackingDetectorCls,
        BurnOnCloseRegistry as _BurnOnCloseRegistryCls,
        VALID_REFERRER_POLICIES as _pv9_VALID_REFERRER_POLICIES,
        build_cookie_auto_reject_js as _pv9_build_cookie_auto_reject_js,
        build_fingerprint_guard_js as _pv9_build_fingerprint_guard_js,
        build_referrer_policy_js as _pv9_build_referrer_policy_js,
        build_storage_inspect_js as _pv9_build_storage_inspect_js,
        build_storage_purge_js as _pv9_build_storage_purge_js,
        build_webrtc_device_mask_js as _pv9_build_webrtc_device_mask_js,
        enforce_referrer_header as _pv9_enforce_referrer_header,
        generate_integrity_manifest as _pv9_generate_integrity_manifest,
        get_process_gui_resources as _pv9_get_process_gui_resources,
        inspect_tls_certificate as _pv9_inspect_tls_certificate,
        validate_storage_origin as _pv9_validate_storage_origin,
        verify_integrity_manifest as _pv9_verify_integrity_manifest,
    )
except Exception:
    _BounceTrackingDetectorCls = None  # type: ignore[assignment,misc]
    _BurnOnCloseRegistryCls = None  # type: ignore[assignment,misc]
    _pv9_VALID_REFERRER_POLICIES = frozenset({"strict-origin-when-cross-origin", "no-referrer"})
    _pv9_build_cookie_auto_reject_js = None  # type: ignore[assignment]
    _pv9_build_fingerprint_guard_js = None  # type: ignore[assignment]
    _pv9_build_referrer_policy_js = None  # type: ignore[assignment]
    _pv9_build_storage_inspect_js = None  # type: ignore[assignment]
    _pv9_build_storage_purge_js = None  # type: ignore[assignment]
    _pv9_build_webrtc_device_mask_js = None  # type: ignore[assignment]
    _pv9_enforce_referrer_header = None  # type: ignore[assignment]
    _pv9_generate_integrity_manifest = None  # type: ignore[assignment]
    _pv9_get_process_gui_resources = None  # type: ignore[assignment]
    _pv9_inspect_tls_certificate = None  # type: ignore[assignment]
    _pv9_validate_storage_origin = None  # type: ignore[assignment]
    _pv9_verify_integrity_manifest = None  # type: ignore[assignment]

try:
    from xeno_offline_reader import (
        OfflineReader as _OfflineReaderCls,
        list_cached_urls as _or_list_cached_urls,
        render_offline_page as _or_render_offline_page,
    )
except Exception:
    _OfflineReaderCls = None  # type: ignore[assignment,misc]
    _or_list_cached_urls = None  # type: ignore[assignment]
    _or_render_offline_page = None  # type: ignore[assignment]

try:
    from xeno_telemetry_v10 import (
        ColdStartProfiler as _ColdStartProfilerCls,
        CrashRingBuffer as _CrashRingBufferCls,
        StructuredJsonLogger as _StructuredJsonLoggerCls,
        UiHeartbeatWatchdog as _UiHeartbeatWatchdogCls,
        diff_profile_configs as _tel_diff_profile_configs,
        evaluate_memory_budget as _tel_evaluate_memory_budget,
        export_portable_profile as _tel_export_portable_profile,
        import_portable_profile as _tel_import_portable_profile,
        measure_process_tree_rss as _tel_measure_process_tree_rss,
        merge_profile_configs as _tel_merge_profile_configs,
        sweep_obsolete_caches as _tel_sweep_obsolete_caches,
    )
except Exception:
    _ColdStartProfilerCls = None  # type: ignore[assignment,misc]
    _CrashRingBufferCls = None  # type: ignore[assignment,misc]
    _StructuredJsonLoggerCls = None  # type: ignore[assignment,misc]
    _UiHeartbeatWatchdogCls = None  # type: ignore[assignment,misc]
    _tel_diff_profile_configs = None  # type: ignore[assignment]
    _tel_evaluate_memory_budget = None  # type: ignore[assignment]
    _tel_export_portable_profile = None  # type: ignore[assignment]
    _tel_import_portable_profile = None  # type: ignore[assignment]
    _tel_measure_process_tree_rss = None  # type: ignore[assignment]
    _tel_merge_profile_configs = None  # type: ignore[assignment]
    _tel_sweep_obsolete_caches = None  # type: ignore[assignment]

try:
    from xeno_ux_v10 import (
        AsyncPreviewFaviconPool as _AsyncPreviewFaviconPoolCls,
        DomainUserAgentStore as _DomainUserAgentStoreCls,
        IdentityProfileStore as _IdentityProfileStoreCls,
        ProfileManager as _ProfileManagerCls,
        ProtocolHandlerRegistry as _ProtocolHandlerRegistryCls,
        STRICT_INTERNAL_CSP as _ux10_STRICT_INTERNAL_CSP,
        SiteTypographyStore as _SiteTypographyStoreCls,
        TabMemoryWatermarkMonitor as _TabMemoryWatermarkMonitorCls,
        UA_PRESETS as _ux10_UA_PRESETS,
        audit_internal_page_csp_and_xss as _ux10_audit_internal_page_csp_and_xss,
        build_text_zoom_js as _ux10_build_text_zoom_js,
        extract_clipboard_url_suggestion as _ux10_extract_clipboard_url_suggestion,
        filter_open_tabs_by_domain as _ux10_filter_open_tabs_by_domain,
        inject_strict_csp as _ux10_inject_strict_csp,
        recover_offline_tabs_from_xvm as _ux10_recover_offline_tabs_from_xvm,
    )
except Exception:
    _AsyncPreviewFaviconPoolCls = None  # type: ignore[assignment,misc]
    _DomainUserAgentStoreCls = None  # type: ignore[assignment,misc]
    _IdentityProfileStoreCls = None  # type: ignore[assignment,misc]
    _ProfileManagerCls = None  # type: ignore[assignment,misc]
    _ProtocolHandlerRegistryCls = None  # type: ignore[assignment,misc]
    _ux10_STRICT_INTERNAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"
    _SiteTypographyStoreCls = None  # type: ignore[assignment,misc]
    _TabMemoryWatermarkMonitorCls = None  # type: ignore[assignment,misc]
    _ux10_UA_PRESETS = {}
    _ux10_audit_internal_page_csp_and_xss = None  # type: ignore[assignment]
    _ux10_build_text_zoom_js = None  # type: ignore[assignment]
    _ux10_extract_clipboard_url_suggestion = None  # type: ignore[assignment]
    _ux10_filter_open_tabs_by_domain = None  # type: ignore[assignment]
    _ux10_inject_strict_csp = None  # type: ignore[assignment]
    _ux10_recover_offline_tabs_from_xvm = None  # type: ignore[assignment]

try:
    from xeno_host_commands import (
        V11_COMMAND_CATALOG as _V11_COMMAND_CATALOG,
        V12_COMMAND_CATALOG as _V12_COMMAND_CATALOG,
        apply_bionic_reading as _v11_apply_bionic_reading,
        build_window_pin_opacity as _v11_build_window_pin_opacity,
        check_dirty_forms_close as _v11_check_dirty_forms_close,
        compute_rtl_mirror as _v11_compute_rtl_mirror,
        create_mru_tab_stack as _v11_create_mru_tab_stack,
        create_pomodoro_timer as _v11_create_pomodoro_timer,
        create_zen_mode_state as _v11_create_zen_mode_state,
        dispatch_v11_command as _v11_dispatch_command,
        dispatch_v12_command as _v12_dispatch_command,
        get_element_picker_js as _v11_get_element_picker_js,
        get_theme_palette as _v11_get_theme_palette,
        is_v11_command as _v11_is_command,
        is_v12_command as _v12_is_command,
        toggle_zen_mode as _v11_toggle_zen_mode,
    )
except Exception:
    _V11_COMMAND_CATALOG = []
    _V12_COMMAND_CATALOG = []
    _v11_apply_bionic_reading = None  # type: ignore[assignment]
    _v11_build_window_pin_opacity = None  # type: ignore[assignment]
    _v11_check_dirty_forms_close = None  # type: ignore[assignment]
    _v11_compute_rtl_mirror = None  # type: ignore[assignment]
    _v11_create_mru_tab_stack = None  # type: ignore[assignment]
    _v11_create_pomodoro_timer = None  # type: ignore[assignment]
    _v11_create_zen_mode_state = None  # type: ignore[assignment]
    _v11_dispatch_command = None  # type: ignore[assignment]
    _v12_dispatch_command = None  # type: ignore[assignment]
    _v11_get_element_picker_js = None  # type: ignore[assignment]
    _v11_get_theme_palette = None  # type: ignore[assignment]
    _v11_is_command = None  # type: ignore[assignment]
    _v12_is_command = None  # type: ignore[assignment]
    _v11_toggle_zen_mode = None  # type: ignore[assignment]

VALID_HOST_THEMES: frozenset[str] = frozenset({"obsidian", "amoled", "light", "slate", "nord", "high_contrast"})

STRICT_INTERNAL_CSP: str = _ux10_STRICT_INTERNAL_CSP
WM_QUERYENDSESSION: int = 0x0011
WM_ENDSESSION: int = 0x0016
WM_DPICHANGED: int = 0x02E0
SPI_GETHIGHCONTRAST: int = 0x0042
HCF_HIGHCONTRASTON: int = 0x00000001

DEFAULT_FINGERPRINT_GUARD: bool = False  # #265 strictly opt-in
DEFAULT_COOKIE_AUTO_REJECT: bool = True  # #273 strictly reject-only


AUTO_SLEEP_CHOICES: Tuple[int, ...] = (5, 10, 15, 30, 0)  # 0 = Off
WORKSPACE_ICONS: Dict[str, str] = {"perso": "ws_perso", "travail": "ws_travail", "dev": "ws_dev"}
WORKSPACE_SHORT_NAMES: Dict[str, str] = {"perso": " Perso", "travail": " Travail", "dev": " Dev"}

WORKSPACE_DEFS: List[Dict[str, Any]] = [
    {
        "id": "perso",
        "label": "🏠 Perso",
        "accent_rgb": (242, 201, 125),  # Brass
        "default_bookmarks": [
            {"title": "Google", "url": "https://www.google.com/"},
            {"title": "X / Twitter", "url": "https://x.com/"},
            {"title": "YouTube", "url": "https://www.youtube.com/"},
            {"title": "Gmail", "url": "https://mail.google.com/"},
        ],
    },
    {
        "id": "travail",
        "label": "💼 Travail",
        "accent_rgb": (56, 189, 248),  # Cyan
        "default_bookmarks": [
            {"title": "GitHub", "url": "https://github.com/"},
            {"title": "Google Docs", "url": "https://docs.google.com/"},
            {"title": "Calendar", "url": "https://calendar.google.com/"},
            {"title": "Notion", "url": "https://www.notion.so/"},
        ],
    },
    {
        "id": "dev",
        "label": "⚡ Dev",
        "accent_rgb": (52, 211, 153),  # Emerald
        "default_bookmarks": [
            {"title": "bahira/xeno", "url": "https://github.com/bahira/xeno"},
            {"title": "xeno-browser", "url": "https://github.com/bahira/xeno-browser"},
            {"title": "Hacker News", "url": "https://news.ycombinator.com/"},
            {"title": "MDN Docs", "url": "https://developer.mozilla.org/"},
        ],
    },
]


def enable_hidpi_awareness() -> str:
    """Enable Per-Monitor V2 HiDPI awareness on Windows BEFORE any GUI/WebView2 creation.
    Prevents Windows bitmap upscaling so native chrome text and WebView2 render razor-sharp.
    """
    if sys.platform != "win32":
        return "non-win32"
    try:
        user32 = ctypes.windll.user32
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except Exception:
        pass
    try:
        shcore = ctypes.windll.shcore
        if shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor-v1"
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        return "system-aware"
    except Exception:
        return "unaware"


def _apply_dwm_dark_to_hwnd(hwnd: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        fn = dwmapi.DwmSetWindowAttribute
        fn.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        fn.restype = ctypes.c_long
        h = ctypes.c_void_p(int(hwnd))
        dark = ctypes.c_int(1)
        caption_bgr = ctypes.c_int(0x000A0706)  # #06070a
        text_bgr = ctypes.c_int(0x00E6EFF3)     # #f3efe6
        fn(h, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        fn(h, 19, ctypes.byref(dark), ctypes.sizeof(dark))
        fn(h, 35, ctypes.byref(caption_bgr), ctypes.sizeof(caption_bgr))
        fn(h, 36, ctypes.byref(text_bgr), ctypes.sizeof(text_bgr))
    except Exception:
        pass


def build_offline_error_html(url: str, error_status: str = "") -> str:
    """Dark, asset-free error page shown when a navigation fails (offline, DNS, refused...).

    The URL and status are HTML-escaped; the retry link only targets http(s) URLs.
    """
    if _hd_build_offline_error_html is not None:
        return apply_strict_internal_csp(_hd_build_offline_error_html(url, error_status))
    import html as _html

    safe_url = _html.escape(str(url or ""), quote=True)
    safe_status = _html.escape(
        str(error_status) if str(error_status or "") not in ("", "Unknown") else "Connection failed",
        quote=True,
    )
    retry = (
        f'<a class="btn" href="{safe_url}">Retry</a>'
        if str(url or "").lower().startswith(("http://", "https://"))
        else ""
    )
    return apply_strict_internal_csp(
        "<!doctype html><html><head><meta charset='utf-8'><title>Page unavailable</title>"
        "<style>body{background:#06070a;color:#f3efe6;font-family:Segoe UI,sans-serif;padding:72px}"
        "h1{color:#f2c97d;font-weight:600}code{color:#38bdf8;word-break:break-all}"
        ".btn{display:inline-block;margin-top:24px;padding:10px 22px;border:1px solid #f2c97d;"
        "color:#f2c97d;text-decoration:none;border-radius:4px}p{color:#8b93a7}</style></head><body>"
        f"<h1>This page could not be loaded</h1><p><code>{safe_url}</code></p>"
        f"<p>Reason: {safe_status}. Check your connection or proxy settings, then retry.</p>{retry}"
        "</body></html>"
    )


def should_auto_reload_process_failed(
    kind: str,
    reason: str,
    is_closing: bool,
    is_disposed: bool,
    recent_reload_ts: List[float],
    now_ts: float,
    *,
    max_reloads: int = 3,
    window_s: float = 30.0,
) -> Tuple[bool, List[float]]:
    """Decide whether a WebView2 ProcessFailed event should trigger Reload().

    Skips reloads during teardown/disposal, for Terminated exits, and for
    GpuProcessExited (WebView2 recovers GPU itself). Rate-limits recoveries to
    at most ``max_reloads`` within ``window_s`` seconds.
    """
    kept = [t for t in recent_reload_ts if (now_ts - t) <= window_s]
    if is_closing or is_disposed:
        return False, kept
    kind_l = str(kind or "").lower()
    reason_l = str(reason or "").lower()
    if kind_l == "gpuprocessexited" or reason_l == "terminated":
        return False, kept
    if len(kept) >= max_reloads:
        return False, kept
    kept.append(now_ts)
    return True, kept


TRANSIENT_AUTO_RETRY_ERRORS = frozenset({
    "ConnectionAborted",
    "ConnectionReset",
})


def should_show_offline_error_page(
    ok: bool,
    url: str,
    err_status: str,
    last_err_url: str,
    *,
    is_closing: bool = False,
    nav_id: int = 0,
    active_nav_id: int = 0,
) -> bool:
    """Guard NavigateToString(offline error page) against teardown, aborts, stale navs, and loops."""
    if ok or is_closing:
        return False
    if nav_id and active_nav_id and nav_id != active_nav_id:
        return False
    u_str = str(url or "")
    if not u_str.startswith(("http://", "https://")):
        return False
    if str(err_status or "") in ("OperationCanceled", "ConnectionAborted"):
        return False
    if last_err_url and last_err_url == u_str:
        return False
    return True


def should_auto_retry_nav_error(
    err_status: str,
    target_url: str,
    *,
    is_closing: bool = False,
    nav_id: int = 0,
    active_nav_id: int = 0,
    nav_committed: bool = False,
    current_source: str = "",
    recent_download: bool = False,
    recent_user_stop: bool = False,
    last_retry_url: str = "",
    last_retry_ts: float = 0.0,
    now_ts: float = 0.0,
    cooldown_s: float = 8.0,
) -> bool:
    """Return True when a transient network error should silently auto-retry once."""
    if is_closing or recent_download or recent_user_stop:
        return False
    status_s = str(err_status or "")
    if status_s not in TRANSIENT_AUTO_RETRY_ERRORS:
        return False
    u_str = str(target_url or "")
    if not u_str.startswith(("http://", "https://")):
        return False
    if nav_id and active_nav_id and nav_id != active_nav_id:
        return False
    if last_retry_url and last_retry_url == u_str and (now_ts - last_retry_ts) < cooldown_s:
        return False
    if status_s == "ConnectionAborted":
        if nav_committed:
            return False
        src_s = str(current_source or "")
        if src_s and src_s != "about:blank" and not src_s.startswith("data:text/html") and src_s != u_str:
            return False
    return True


CLEAR_FIND_IN_PAGE_JS = (
    "(() => {"
    " try {"
    "  if (window.CSS && CSS.highlights) {"
    "   CSS.highlights.delete('xeno-find');"
    "   CSS.highlights.delete('xeno-find-cur');"
    "  }"
    "  window.__xenoFindState = {q: '', idx: 0};"
    " } catch (_) {}"
    " return JSON.stringify({total: 0, current: 0});"
    "})()"
)


def build_find_in_page_js(
    query: str,
    direction: int = 0,
    case_sensitive: bool = False,
    use_regex: bool = False,
) -> str:
    """Build safe JS for XENO dark in-page Find using CSS Custom Highlights API.

    Encodes ``query`` with ``json.dumps`` (escaping ``<``) and never interpolates raw text.
    Supports optional ``case_sensitive`` (``Aa``) and safe ``try/catch`` ``use_regex`` (``.*``).
    Returns JSON ``{total, current}`` where ``current`` is 1-based (0 when no matches).
    """
    q_json = json.dumps(str(query or "")).replace("<", "\\u003c")
    dir_int = -1 if direction < 0 else (1 if direction > 0 else 0)
    cs_js = "true" if case_sensitive else "false"
    rx_js = "true" if use_regex else "false"
    return (
        "(() => {"
        f" const q = {q_json};"
        f" const dir = {dir_int};"
        f" const cs = {cs_js};"
        f" const rx = {rx_js};"
        " if (!q || !document.body) {"
        "  try { if (window.CSS && CSS.highlights) { CSS.highlights.delete('xeno-find'); CSS.highlights.delete('xeno-find-cur'); } } catch (_) {}"
        "  window.__xenoFindState = {q: '', cs: false, rx: false, idx: 0};"
        "  return JSON.stringify({total: 0, current: 0});"
        " }"
        " let re = null;"
        " if (rx) {"
        "  try { re = new RegExp(q, cs ? 'g' : 'gi'); }"
        "  catch (_) {"
        "   try { if (window.CSS && CSS.highlights) { CSS.highlights.delete('xeno-find'); CSS.highlights.delete('xeno-find-cur'); } } catch (_e) {}"
        "   return JSON.stringify({total: 0, current: 0, invalid_regex: true});"
        "  }"
        " }"
        " const qNeedle = cs ? q : q.toLowerCase();"
        " const qLen = qNeedle.length;"
        " if (!window.CSS || !CSS.highlights || typeof Highlight === 'undefined') {"
        "  const ok = !rx && !!(window.find && window.find(q, cs, dir < 0, true));"
        "  return JSON.stringify({total: ok ? 1 : 0, current: ok ? 1 : 0});"
        " }"
        " if (!document.getElementById('__xeno_find_style')) {"
        "  const st = document.createElement('style');"
        "  st.id = '__xeno_find_style';"
        "  st.textContent = '::highlight(xeno-find){background:rgba(242,201,125,0.35);color:#fff}::highlight(xeno-find-cur){background:#f2c97d;color:#06070a}';"
        "  (document.head || document.documentElement).appendChild(st);"
        " }"
        " const skip = {SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, TEMPLATE: 1};"
        " const ranges = [];"
        " const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {"
        "  acceptNode(node) {"
        "   const p = node.parentElement;"
        "   if (!p || skip[p.tagName]) return NodeFilter.FILTER_REJECT;"
        "   return NodeFilter.FILTER_ACCEPT;"
        "  }"
        " });"
        " let node;"
        " while ((node = walker.nextNode()) && ranges.length < 2000) {"
        "  const val = node.nodeValue || '';"
        "  if (re) {"
        "   re.lastIndex = 0;"
        "   let m;"
        "   while (ranges.length < 2000 && (m = re.exec(val)) !== null) {"
        "    if (!m[0].length) { if (re.lastIndex >= val.length) break; re.lastIndex++; continue; }"
        "    try {"
        "     const r = new Range();"
        "     r.setStart(node, m.index);"
        "     r.setEnd(node, Math.min(val.length, m.index + m[0].length));"
        "     ranges.push(r);"
        "    } catch (_) {}"
        "   }"
        "  } else {"
        "   const hay = cs ? val : val.toLowerCase();"
        "   let pos = 0;"
        "   while (ranges.length < 2000) {"
        "    const hit = hay.indexOf(qNeedle, pos);"
        "    if (hit < 0) break;"
        "    try {"
        "     const r = new Range();"
        "     r.setStart(node, hit);"
        "     r.setEnd(node, Math.min(val.length, hit + qLen));"
        "     ranges.push(r);"
        "    } catch (_) {}"
        "    pos = hit + Math.max(1, qLen);"
        "   }"
        "  }"
        " }"
        " CSS.highlights.delete('xeno-find');"
        " CSS.highlights.delete('xeno-find-cur');"
        " if (!ranges.length) {"
        "  window.__xenoFindState = {q, cs, rx, idx: 0};"
        "  return JSON.stringify({total: 0, current: 0});"
        " }"
        " const prev = window.__xenoFindState || {q: '', cs: false, rx: false, idx: 0};"
        " const same = (prev.q === q && prev.cs === cs && prev.rx === rx);"
        " let idx = same ? (prev.idx + dir) : 0;"
        " idx = ((idx % ranges.length) + ranges.length) % ranges.length;"
        " window.__xenoFindState = {q, cs, rx, idx};"
        " const active = ranges[idx];"
        " CSS.highlights.set('xeno-find', new Highlight(...ranges));"
        " CSS.highlights.set('xeno-find-cur', new Highlight(active));"
        " try {"
        "  const el = active.startContainer.nodeType === 1 ? active.startContainer : active.startContainer.parentElement;"
        "  if (el && el.scrollIntoView) el.scrollIntoView({block: 'center', behavior: 'nearest'});"
        " } catch (_) {}"
        " return JSON.stringify({total: ranges.length, current: idx + 1});"
        "})()"
    )


def eval_instant_answer(query: str) -> Optional[Dict[str, str]]:
    """Evaluate omnibox math/base/percent/unit instant answer via xeno_smart_ux (no eval)."""
    if _ux_eval_omnibox_instant is None:
        return None
    try:
        return _ux_eval_omnibox_instant(str(query or ""))
    except Exception:
        return None


def check_host_navigation_firewall(url: str) -> Tuple[bool, str]:
    """Validate a navigation URL against dangerous schemes and embedded userinfo phishing."""
    if _sa_check_navigation_firewall is None:
        raw = str(url or "").strip().lower()
        if raw.startswith(("javascript:", "vbscript:", "file:")):
            return False, "blocked_scheme"
        return True, "ok"
    try:
        ok, reason = _sa_check_navigation_firewall(str(url or ""))
        return bool(ok), str(reason)
    except Exception:
        return False, "firewall_error"


def build_site_security_audit(
    url: str,
    headers: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Combine IDN homograph check and HTTP security header grade for Site Info popover."""
    raw_url = str(url or "")
    homograph: Dict[str, Any] = {
        "suspicious": False,
        "punycode": False,
        "mixed_scripts": False,
        "display_host": "",
        "scripts": [],
        "warning": "",
    }
    if _sa_detect_homograph_spoof is not None and raw_url:
        try:
            homograph = dict(_sa_detect_homograph_spoof(raw_url))
        except Exception:
            pass
    header_grade: Dict[str, Any] = {
        "grade": "N/A",
        "score": 0,
        "findings": [],
        "present": [],
        "missing": [],
    }
    if _sa_grade_security_headers is not None and headers is not None:
        try:
            header_grade = dict(_sa_grade_security_headers(headers, url=raw_url))
        except Exception:
            pass
    return {"homograph": homograph, "headers": header_grade}


def build_print_inject_js() -> str:
    """Return JS that injects clean @media print CSS into the active document before printing."""
    css = ""
    if _ux_build_clean_print_css is not None:
        try:
            css = _ux_build_clean_print_css()
        except Exception:
            css = ""
    if not css:
        return "(() => false)()"
    css_json = json.dumps(css).replace("<", "\\u003c")
    return (
        "(() => {"
        " try {"
        "  let st = document.getElementById('__xeno_clean_print_css');"
        "  if (!st) {"
        "   st = document.createElement('style');"
        "   st.id = '__xeno_clean_print_css';"
        "   (document.head || document.documentElement).appendChild(st);"
        "  }"
        f"  st.textContent = {css_json};"
        "  return true;"
        " } catch (_) { return false; }"
        "})()"
    )


def sanitize_diagnostics_text(text: str) -> Tuple[str, int]:
    """Redact API keys, tokens, PEM keys, and password parameters from exported diagnostics."""
    if _sa_redact_secrets is None:
        return str(text or ""), 0
    try:
        return _sa_redact_secrets(str(text or ""))
    except Exception:
        return str(text or ""), 0


def _redact_diagnostics_value(val: Any) -> Any:
    if isinstance(val, str):
        redacted, _n = sanitize_diagnostics_text(val)
        return redacted
    if isinstance(val, Mapping):
        return {str(k): _redact_diagnostics_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_redact_diagnostics_value(v) for v in val]
    if isinstance(val, tuple):
        return [_redact_diagnostics_value(v) for v in val]
    return val


def render_diagnostics_page(info: Optional[Mapping[str, Any]] = None) -> str:
    """Render CSP-locked Obsidian & Warm Brass HTML for ``xeno://diagnostics`` with redacted secrets."""
    payload: Dict[str, Any] = (
        dict(_redact_diagnostics_value(dict(info)))
        if info is not None
        else {
            "version": XENO_CURRENT_VERSION,
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "gui_resources": collect_gui_resources(),
        }
    )
    gui_res = payload.get("gui_resources")
    if isinstance(gui_res, Mapping) and _hd_format_diagnostics_gui_summary_html is not None:
        try:
            display_info = {k: v for k, v in payload.items() if k != "gui_resources"}
            return apply_strict_internal_csp(_hd_format_diagnostics_gui_summary_html(display_info, gui_res))
        except Exception:
            pass
    if _ux_build_diagnostics_html is not None:
        try:
            return apply_strict_internal_csp(_ux_build_diagnostics_html(payload))
        except Exception:
            pass
    import html as _html

    rows = "".join(
        f"<tr><th>{_html.escape(str(k), quote=True)}</th><td><code>{_html.escape(str(v), quote=True)}</code></td></tr>"
        for k, v in payload.items()
    )
    return apply_strict_internal_csp(
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>XENO Diagnostics</title></head>"
        "<body style='background:#06070a;color:#ece6da;font-family:system-ui'>"
        f"<h1>xeno://diagnostics</h1><table>{rows}</table></body></html>"
    )


# ---------------------------------------------------------------------------
# v9.0.0 Privacy, Integrity, GUI Metrics & P4 Offline Reader Helpers
# ---------------------------------------------------------------------------


def build_site_storage_inspect_script(origin: Optional[str] = None) -> str:
    """Build a JS snippet to inspect site storage metadata safely (#69)."""
    if origin is not None and _pv9_validate_storage_origin is not None:
        origin = _pv9_validate_storage_origin(origin)
    if _pv9_build_storage_inspect_js is not None:
        return _pv9_build_storage_inspect_js(origin)
    return "(() => ({ ok: false, reason: 'unavailable' }))()"


def build_site_storage_purge_script(
    origin: str,
    *,
    include_indexeddb: bool = True,
    include_caches: bool = True,
) -> str:
    """Build a JS snippet that purges site storage strictly for matching ``origin`` (#69)."""
    if _pv9_build_storage_purge_js is not None:
        return _pv9_build_storage_purge_js(
            origin,
            include_indexeddb=include_indexeddb,
            include_caches=include_caches,
        )
    raise RuntimeError("xeno_privacy_v9 module unavailable")


def render_site_storage_report(
    origin: str,
    snapshot: Mapping[str, Any],
    purged: Optional[Mapping[str, Any]] = None,
) -> Dict[str, str]:
    """Format site storage inspection/purge report as text and CSP-locked HTML (#69)."""
    if _hd_format_site_storage_report_text is not None and _hd_format_site_storage_report_html is not None:
        return {
            "text": _hd_format_site_storage_report_text(origin, snapshot, purged),
            "html": _hd_format_site_storage_report_html(origin, snapshot, purged),
        }
    return {"text": f"Site storage for {origin}: {dict(snapshot)}", "html": build_offline_error_html(origin, "Formatter unavailable")}


def inspect_site_tls_certificate(
    url_or_host: str,
    *,
    port: int = 443,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Inspect a remote server's TLS certificate via stdlib ssl/socket (#71)."""
    if _pv9_inspect_tls_certificate is not None:
        return _pv9_inspect_tls_certificate(url_or_host, port=port, timeout=timeout)
    return {
        "host": str(url_or_host or ""),
        "port": port,
        "subject": {},
        "issuer": {},
        "san": [],
        "not_before": None,
        "not_after": None,
        "days_remaining": None,
        "protocol": None,
        "cipher": None,
        "expired": None,
        "self_signed_hint": None,
        "error": "xeno_privacy_v9 module unavailable",
    }


def render_tls_certificate_report(cert: Mapping[str, Any]) -> Dict[str, str]:
    """Format TLS certificate inspection report as text and CSP-locked HTML (#71)."""
    if _hd_format_tls_certificate_report_text is not None and _hd_format_tls_certificate_report_html is not None:
        return {
            "text": _hd_format_tls_certificate_report_text(cert),
            "html": _hd_format_tls_certificate_report_html(cert),
        }
    return {"text": f"TLS certificate: {dict(cert)}", "html": ""}


def build_fingerprint_guard_script(enabled: bool = DEFAULT_FINGERPRINT_GUARD) -> str:
    """Build opt-in JS fingerprint guard snippet (#265; default OFF)."""
    if _pv9_build_fingerprint_guard_js is not None:
        return _pv9_build_fingerprint_guard_js(bool(enabled))
    return "(() => {})()"


def build_cookie_auto_reject_script(enabled: bool = DEFAULT_COOKIE_AUTO_REJECT) -> str:
    """Build strictly reject-only cookie banner auto-reject JS (#273; default ON)."""
    if _pv9_build_cookie_auto_reject_js is not None:
        return _pv9_build_cookie_auto_reject_js(bool(enabled))
    return "(() => {})()"


def render_privacy_toggles_report(
    prefs: Mapping[str, Any],
    *,
    ephemeral: bool = False,
    burn_targets: int = 0,
) -> Dict[str, str]:
    """Format v9.0 privacy toggles summary as text and CSP-locked HTML (#265/#273/#277)."""
    if _hd_format_privacy_toggles_text is not None and _hd_format_privacy_toggles_html is not None:
        return {
            "text": _hd_format_privacy_toggles_text(prefs, ephemeral=ephemeral, burn_targets=burn_targets),
            "html": _hd_format_privacy_toggles_html(prefs, ephemeral=ephemeral, burn_targets=burn_targets),
        }
    return {"text": f"Privacy toggles: {dict(prefs)}", "html": ""}


def create_burn_on_close_registry(allowed_base: Optional[str] = None) -> Any:
    """Create a BurnOnCloseRegistry scoped to ``allowed_base`` (#277)."""
    if _BurnOnCloseRegistryCls is None:
        return None
    return _BurnOnCloseRegistryCls(allowed_base=allowed_base)


def generate_host_integrity_manifest(
    paths: Sequence[str],
    base_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a SHA-256 integrity manifest for host DLLs/modules (#278)."""
    if _pv9_generate_integrity_manifest is None:
        raise RuntimeError("xeno_privacy_v9 module unavailable")
    return _pv9_generate_integrity_manifest(paths, base_dir=base_dir)


def verify_host_integrity_manifest(
    manifest: Mapping[str, Any],
    base_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify host DLLs/modules against a SHA-256 integrity manifest (#278)."""
    if _pv9_verify_integrity_manifest is None:
        return {
            "ok": False,
            "verified": [],
            "missing": [],
            "tampered": [],
            "errors": ["xeno_privacy_v9 module unavailable"],
        }
    return _pv9_verify_integrity_manifest(manifest, base_dir=base_dir)


def render_integrity_report(result: Mapping[str, Any]) -> Dict[str, str]:
    """Format integrity verification report as text and CSP-locked HTML (#278)."""
    if _hd_format_integrity_report_text is not None and _hd_format_integrity_report_html is not None:
        return {
            "text": _hd_format_integrity_report_text(result),
            "html": _hd_format_integrity_report_html(result),
        }
    return {"text": f"Integrity: {dict(result)}", "html": ""}


def collect_gui_resources(pid: Optional[int] = None) -> Dict[str, Any]:
    """Query Win32 GDI/USER handle counts via user32.GetGuiResources (#285)."""
    if _pv9_get_process_gui_resources is not None:
        return dict(_pv9_get_process_gui_resources(pid=pid))
    return {"gdi_objects": 0, "user_objects": 0, "supported": False}


def render_diagnostics_gui_report(
    info: Mapping[str, Any],
    gui_resources: Optional[Mapping[str, Any]] = None,
) -> Dict[str, str]:
    """Format diagnostics & Win32 GDI/USER handle summary as text and HTML (#285)."""
    redacted_info = _redact_diagnostics_value(dict(info))
    res = dict(gui_resources) if gui_resources is not None else collect_gui_resources()
    if _hd_format_diagnostics_gui_summary_text is not None and _hd_format_diagnostics_gui_summary_html is not None:
        return {
            "text": _hd_format_diagnostics_gui_summary_text(redacted_info, res),
            "html": _hd_format_diagnostics_gui_summary_html(redacted_info, res),
        }
    return {"text": str(redacted_info), "html": render_diagnostics_page(redacted_info)}


def _default_offline_vault_path(profile_dir: str) -> str:
    """Locate the canonical XVMMmapVault backing file inside ``profile_dir``."""
    nested = os.path.join(profile_dir, "XVMVault", "xvm_vault.mmap")
    if os.path.isfile(nested):
        return nested
    flat = os.path.join(profile_dir, "xvm_vault.mmap")
    if os.path.isfile(flat):
        return flat
    return nested


def list_offline_reader_urls(vault_or_path: Any) -> List[str]:
    """List sorted cached URLs available to the P4 offline reader (#57)."""
    if vault_or_path is None or _or_list_cached_urls is None:
        return []
    if isinstance(vault_or_path, str):
        if not os.path.isfile(vault_or_path) or _OfflineReaderCls is None:
            return []
        reader = _OfflineReaderCls(vault_or_path)
        try:
            return list(reader.list_urls())
        finally:
            reader.close()
    try:
        return list(_or_list_cached_urls(vault_or_path))
    except Exception:
        return []


def render_offline_reader_view(
    url: str,
    *,
    vault_or_path: Any = None,
    width: int = 800,
    height: int = 600,
    emit_png: bool = False,
) -> Dict[str, Any]:
    """Render a cached page via XL-Engine P4 offline reader, falling back cleanly (#57).

    In Rust xeno-shell this view is bound to ``Ctrl+Alt+R``. Python preserves
    ``Ctrl+Alt+*`` rejection inside :func:`match_shortcut` for French AZERTY AltGr safety.
    """
    clean_url = str(url or "").strip()
    if vault_or_path is None or _or_render_offline_page is None:
        reason = "offline_reader_unavailable" if _or_render_offline_page is None else "no_vault"
        return {
            "ok": False,
            "url": clean_url,
            "fallback": True,
            "backend": "fallback",
            "safe_html": build_offline_error_html(clean_url, reason),
            "error": reason,
        }
    if isinstance(vault_or_path, str):
        if not os.path.isfile(vault_or_path):
            return {
                "ok": False,
                "url": clean_url,
                "fallback": True,
                "backend": "fallback",
                "safe_html": build_offline_error_html(clean_url, "vault_missing"),
                "error": "vault_missing",
            }
        if _OfflineReaderCls is None:
            return {
                "ok": False,
                "url": clean_url,
                "fallback": True,
                "backend": "fallback",
                "safe_html": build_offline_error_html(clean_url, "offline_reader_unavailable"),
                "error": "offline_reader_unavailable",
            }
        reader = _OfflineReaderCls(vault_or_path)
        try:
            res = reader.render(clean_url, width=width, height=height, emit_png=emit_png)
        finally:
            reader.close()
    else:
        try:
            res = _or_render_offline_page(
                vault_or_path,
                clean_url,
                width=width,
                height=height,
                emit_png=emit_png,
            )
        except Exception as exc:
            return {
                "ok": False,
                "url": clean_url,
                "fallback": True,
                "backend": "fallback",
                "safe_html": build_offline_error_html(clean_url, str(exc)),
                "error": str(exc),
            }
    if getattr(res, "ok", False):
        payload = res.to_dict(include_binary=emit_png)
        if "safe_html" in payload and isinstance(payload["safe_html"], str):
            payload["safe_html"] = apply_strict_internal_csp(payload["safe_html"])
        payload["fallback"] = False
        return payload
    err = str(getattr(res, "error", None) or "not_found")
    return {
        "ok": False,
        "url": clean_url,
        "fallback": True,
        "backend": "fallback",
        "safe_html": build_offline_error_html(clean_url, err),
        "error": err,
    }


# ---------------------------------------------------------------------------
# v10.0.0 Telemetry, Strict CSP, Privacy/UX Stores, Network/Tor & Chrome Helpers
# ---------------------------------------------------------------------------


def apply_strict_internal_csp(html_doc: str) -> str:
    """Inject or enforce ``STRICT_INTERNAL_CSP`` on internal HTML documents (#76/#289)."""
    doc = str(html_doc or "")
    if _ux10_inject_strict_csp is not None:
        return _ux10_inject_strict_csp(doc)
    meta_tag = f'<meta http-equiv="Content-Security-Policy" content="{STRICT_INTERNAL_CSP}">'
    if re.search(r"<meta\b[^>]*http-equiv\s*=\s*['\"]?content-security-policy['\"]?[^>]*>", doc, re.I):
        return re.sub(
            r"<meta\b[^>]*http-equiv\s*=\s*['\"]?content-security-policy['\"]?[^>]*>",
            lambda _m: meta_tag,
            doc,
            count=1,
            flags=re.I,
        )
    head_m = re.search(r"<head\b[^>]*>", doc, re.I)
    if head_m:
        return f"{doc[:head_m.end()]}\n{meta_tag}{doc[head_m.end():]}"
    return f"<head>\n{meta_tag}\n</head>\n{doc}"


def audit_host_internal_page(html_doc: str, page_name: str = "") -> Dict[str, Any]:
    """Audit an internal HTML page for strict CSP presence and XSS hazards (#289)."""
    if _ux10_audit_internal_page_csp_and_xss is not None:
        return dict(_ux10_audit_internal_page_csp_and_xss(html_doc, page_name=page_name))
    has_csp = STRICT_INTERNAL_CSP in str(html_doc or "")
    return {"ok": has_csp, "page_name": page_name, "issues": [] if has_csp else ["missing_strict_csp"]}


def render_json_or_markdown_page(raw_text: str, content_type: str = "json") -> str:
    """Render formatted JSON/Markdown wrapped with strict internal CSP (#76)."""
    if _pf_format_json_or_markdown_html is not None:
        return apply_strict_internal_csp(_pf_format_json_or_markdown_html(raw_text, content_type=content_type))
    import html as _html

    escaped = _html.escape(str(raw_text or ""), quote=True)
    return apply_strict_internal_csp(
        f"<!doctype html><html><head><meta charset='utf-8'><title>XENO Viewer</title></head>"
        f"<body style='background:#06070a;color:#ece6da'><pre>{escaped}</pre></body></html>"
    )


def collect_memory_budget(
    tab_count: int = 20,
    budget_mb: float = 150.0,
    pid: Optional[int] = None,
    xvm_bytes: int = 0,
) -> Dict[str, Any]:
    """Measure process-tree RSS and evaluate against the host memory budget (#83)."""
    if _tel_measure_process_tree_rss is not None and _tel_evaluate_memory_budget is not None:
        rss_info = _tel_measure_process_tree_rss(pid=pid, xvm_bytes=xvm_bytes)
        rss_bytes = int(rss_info.get("total_rss_bytes", rss_info.get("rss_bytes", 0)) or 0)
        budget_info = dict(_tel_evaluate_memory_budget(rss_bytes, tab_count=tab_count, budget_mb=budget_mb))
        budget_info["rss"] = rss_info
        return budget_info
    return {
        "rss_bytes": 0,
        "rss_mb": 0.0,
        "budget_mb": float(budget_mb),
        "tab_count": int(tab_count),
        "within_budget": True,
        "rss": {"supported": False},
    }


def render_memory_budget_report(report: Mapping[str, Any]) -> Dict[str, str]:
    """Format memory budget evaluation as text and CSP-locked HTML (#83)."""
    if _hd_format_memory_budget_text is not None and _hd_format_memory_budget_html is not None:
        return {
            "text": _hd_format_memory_budget_text(report),
            "html": apply_strict_internal_csp(_hd_format_memory_budget_html(report)),
        }
    return {"text": f"Memory budget: {dict(report)}", "html": render_diagnostics_page(report)}


def create_cold_start_profiler() -> Any:
    """Create a ColdStartProfiler instance (#84)."""
    if _ColdStartProfilerCls is None:
        return None
    return _ColdStartProfilerCls()


def render_cold_start_report(summary: Mapping[str, Any], *, budget_ms: float = 400.0) -> Dict[str, str]:
    """Format cold-start profiling summary as text and CSP-locked HTML (#84)."""
    if _hd_format_cold_start_text is not None and _hd_format_cold_start_html is not None:
        return {
            "text": _hd_format_cold_start_text(summary, budget_ms=budget_ms),
            "html": apply_strict_internal_csp(_hd_format_cold_start_html(summary, budget_ms=budget_ms)),
        }
    return {"text": f"Cold start: {dict(summary)}", "html": render_diagnostics_page(summary)}


def create_crash_ring_buffer(dump_dir: str, max_files: int = 10) -> Any:
    """Create a CrashRingBuffer scoped to ``dump_dir`` (#90)."""
    if _CrashRingBufferCls is None:
        return None
    return _CrashRingBufferCls(dump_dir, max_files=max_files)


def render_crash_dumps_report(
    dumps: Sequence[Mapping[str, Any]],
    *,
    dump_dir: str = "",
    max_files: Optional[int] = None,
) -> Dict[str, str]:
    """Format crash ring-buffer entries as text and CSP-locked HTML (#90)."""
    if _hd_format_crash_dumps_text is not None and _hd_format_crash_dumps_html is not None:
        return {
            "text": _hd_format_crash_dumps_text(dumps, dump_dir=dump_dir, max_files=max_files),
            "html": apply_strict_internal_csp(_hd_format_crash_dumps_html(dumps, dump_dir=dump_dir, max_files=max_files)),
        }
    return {"text": f"Crash dumps: {len(dumps)}", "html": render_diagnostics_page({"crash_count": len(dumps)})}


def create_structured_logger(log_dir: str, filename: str = "xeno_host.jsonl") -> Any:
    """Create a rotating StructuredJsonLogger (#91)."""
    if _StructuredJsonLoggerCls is None:
        return None
    return _StructuredJsonLoggerCls(log_dir, filename=filename)


def create_ui_heartbeat_watchdog(
    stall_threshold_ms: float = 500.0,
    poll_interval_ms: float = 100.0,
    on_stall: Any = None,
) -> Any:
    """Create a UiHeartbeatWatchdog thread guard (#282)."""
    if _UiHeartbeatWatchdogCls is None:
        return None
    return _UiHeartbeatWatchdogCls(
        stall_threshold_ms=stall_threshold_ms,
        poll_interval_ms=poll_interval_ms,
        on_stall=on_stall,
    )


def run_startup_cache_sweep(
    profile_dir: str,
    max_age_hours: float = 24.0,
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Sweep stale temp/orphan cache files safely at startup (#290)."""
    if _tel_sweep_obsolete_caches is None:
        return {"removed": [], "bytes_freed": 0, "skipped": True}
    return dict(_tel_sweep_obsolete_caches(profile_dir, max_age_hours=max_age_hours, dry_run=dry_run))


def diff_host_profile_configs(left: Mapping[str, Any], right: Mapping[str, Any]) -> Dict[str, Any]:
    """Compute a structured diff between two profile config dicts (#291)."""
    if _tel_diff_profile_configs is None:
        return {"added": {}, "removed": {}, "changed": {}}
    return dict(_tel_diff_profile_configs(left, right))


def merge_host_profile_configs(
    base: Mapping[str, Any],
    overlay: Mapping[str, Any],
    prefer: str = "overlay",
) -> Dict[str, Any]:
    """Deterministically merge two profile config dicts (#291)."""
    if _tel_merge_profile_configs is None:
        merged = dict(base)
        if prefer == "overlay":
            merged.update(overlay)
        else:
            for k, v in overlay.items():
                merged.setdefault(k, v)
        return merged
    return dict(_tel_merge_profile_configs(base, overlay, prefer=prefer))


def export_host_portable_profile(
    profile_dir: str,
    zip_path: str,
    include_vault: bool = False,
) -> Dict[str, Any]:
    """Export a versioned SHA-256 verified portable profile archive (#97)."""
    if _tel_export_portable_profile is None:
        raise RuntimeError("xeno_telemetry_v10 module unavailable")
    return dict(_tel_export_portable_profile(profile_dir, zip_path, include_vault=include_vault))


def import_host_portable_profile(zip_path: str, target_dir: str) -> Dict[str, Any]:
    """Import and verify a portable profile archive with ZipSlip defense (#97)."""
    if _tel_import_portable_profile is None:
        raise RuntimeError("xeno_telemetry_v10 module unavailable")
    return dict(_tel_import_portable_profile(zip_path, target_dir))


def create_preview_favicon_pool(
    max_workers: int = 2,
    max_cache: int = 128,
    fetcher: Any = None,
) -> Any:
    """Create a bounded AsyncPreviewFaviconPool respecting private/.onion bypass (#86)."""
    if _AsyncPreviewFaviconPoolCls is None:
        return None
    return _AsyncPreviewFaviconPoolCls(max_workers=max_workers, max_cache=max_cache, fetcher=fetcher)


def create_site_typography_store(path: str) -> Any:
    """Create a per-origin SiteTypographyStore (#205)."""
    if _SiteTypographyStoreCls is None:
        return None
    return _SiteTypographyStoreCls(path)


def build_host_text_zoom_js(text_scale: float = 1.0, min_font_px: int = 0) -> str:
    """Build text-only zoom & minimum font floor script (#205)."""
    if _ux10_build_text_zoom_js is None:
        return "(() => {})()"
    return _ux10_build_text_zoom_js(text_scale=text_scale, min_font_px=min_font_px)


def create_identity_profile_store(path: str, **kwargs: Any) -> Any:
    """Create an encrypted IdentityProfileStore (#207)."""
    if _IdentityProfileStoreCls is None:
        return None
    return _IdentityProfileStoreCls(path, **kwargs)


def suggest_clipboard_url(clipboard_text: str, current_url: str = "") -> Optional[str]:
    """Validate and extract a clean clipboard URL suggestion (#211)."""
    if _ux10_extract_clipboard_url_suggestion is None:
        return None
    return _ux10_extract_clipboard_url_suggestion(clipboard_text, current_url=current_url)


def get_ua_presets() -> Dict[str, Dict[str, str]]:
    """Return available per-domain User-Agent presets (#212)."""
    return {k: dict(v) for k, v in _ux10_UA_PRESETS.items()}


def create_domain_ua_store(path: str) -> Any:
    """Create a DomainUserAgentStore (#212)."""
    if _DomainUserAgentStoreCls is None:
        return None
    return _DomainUserAgentStoreCls(path)


def create_protocol_handler_registry(path: str) -> Any:
    """Create a ProtocolHandlerRegistry blocking dangerous schemes (#215)."""
    if _ProtocolHandlerRegistryCls is None:
        return None
    return _ProtocolHandlerRegistryCls(path)


def filter_tabs_by_domain(tabs: Sequence[Mapping[str, Any]], query: str = "") -> List[Dict[str, Any]]:
    """Group and rank open tabs by origin/domain for ``Ctrl+Shift+G`` (#218)."""
    if _ux10_filter_open_tabs_by_domain is None:
        return []
    return list(_ux10_filter_open_tabs_by_domain(tabs, query=query))


def render_domain_switcher_report(tabs: Sequence[Mapping[str, Any]], query: str = "") -> str:
    """Format grouped domain switcher output for ``Ctrl+Shift+G`` (#218)."""
    grouped = filter_tabs_by_domain(tabs, query=query)
    if _hd_format_domain_switcher_text is not None:
        return _hd_format_domain_switcher_text(grouped, query=query)
    return f"{len(grouped)} domain group(s)"


def create_tab_memory_watermark_monitor(warn_mb: float = 250.0, crit_mb: float = 500.0) -> Any:
    """Create a TabMemoryWatermarkMonitor (#219)."""
    if _TabMemoryWatermarkMonitorCls is None:
        return None
    return _TabMemoryWatermarkMonitorCls(warn_mb=warn_mb, crit_mb=crit_mb)


def recover_startup_offline_tabs(urls: Sequence[str], vault: Any) -> Dict[str, Any]:
    """Recover cached offline tabs from XVMMmapVault when starting offline (#220)."""
    if _ux10_recover_offline_tabs_from_xvm is None:
        return {"recovered": [], "missing": list(urls)}
    return dict(_ux10_recover_offline_tabs_from_xvm(urls, vault))


def create_profile_manager(root_dir: str) -> Any:
    """Create a multi-profile ProfileManager with strict slug validation (#98)."""
    if _ProfileManagerCls is None:
        return None
    return _ProfileManagerCls(root_dir)


def render_profiles_summary_report(
    profiles: Sequence[Any],
    *,
    active_profile: str = "",
    root_dir: str = "",
) -> Dict[str, str]:
    """Format multi-profile summary as text and CSP-locked HTML (#98)."""
    if _hd_format_profiles_summary_text is not None and _hd_format_profiles_summary_html is not None:
        return {
            "text": _hd_format_profiles_summary_text(profiles, active_profile=active_profile, root_dir=root_dir),
            "html": apply_strict_internal_csp(
                _hd_format_profiles_summary_html(profiles, active_profile=active_profile, root_dir=root_dir)
            ),
        }
    return {"text": f"Profiles: {len(profiles)}", "html": render_diagnostics_page({"profiles": len(profiles)})}


def create_bounce_tracking_detector() -> Any:
    """Create a BounceTrackingDetector for redirect-only tracker detection (#267)."""
    if _BounceTrackingDetectorCls is None:
        return None
    return _BounceTrackingDetectorCls()


def get_valid_referrer_policies() -> frozenset[str]:
    """Return allowed Referrer-Policy values (#272)."""
    return frozenset(_pv9_VALID_REFERRER_POLICIES)


def compute_referrer_header(
    source_url: str,
    target_url: str,
    policy: str = "strict-origin-when-cross-origin",
) -> Optional[str]:
    """Compute enforced Referer header under ``policy`` (#272)."""
    if _pv9_enforce_referrer_header is None:
        return None
    return _pv9_enforce_referrer_header(source_url, target_url, policy=policy)


def build_host_referrer_policy_js(policy: str = "strict-origin-when-cross-origin") -> str:
    """Build Referrer-Policy meta enforcement JS (#272)."""
    if _pv9_build_referrer_policy_js is None:
        return "(() => {})()"
    return _pv9_build_referrer_policy_js(policy=policy)


def build_host_webrtc_mask_js(enabled: bool = True) -> str:
    """Build WebRTC enumerateDevices label/deviceId masking JS (#276)."""
    if _pv9_build_webrtc_device_mask_js is None:
        return "(() => {})()"
    return _pv9_build_webrtc_device_mask_js(enabled=bool(enabled))


def search_unified_knowledge(
    query: str,
    *,
    bookmarks: Optional[Sequence[Mapping[str, Any]]] = None,
    reading_list: Optional[Sequence[Mapping[str, Any]]] = None,
    notes: Any = None,
    history: Optional[Sequence[Mapping[str, Any]]] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Run federated search across bookmarks, reading list, notes, and history (#297)."""
    if _UnifiedKnowledgeIndexCls is None:
        return []
    return list(
        _UnifiedKnowledgeIndexCls().search(
            query,
            bookmarks=bookmarks,
            reading_list=reading_list,
            notes=notes,
            history=history,
            limit=limit,
        )
    )


def render_unified_search_report(query: str, results: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """Format federated knowledge search results as text and CSP-locked HTML (#297)."""
    if _hd_format_unified_search_text is not None and _hd_format_unified_search_html is not None:
        return {
            "text": _hd_format_unified_search_text(query, results),
            "html": apply_strict_internal_csp(_hd_format_unified_search_html(query, results)),
        }
    return {"text": f"Search '{query}': {len(results)} result(s)", "html": render_diagnostics_page({"query": query})}


def get_safe_page_transforms() -> Dict[str, Any]:
    """Return declarative static page transforms catalog (#298)."""
    return dict(_ux_SAFE_PAGE_TRANSFORMS)


def build_safe_page_transform_js(name: str) -> str:
    """Return static declarative JS for a safe page transform (#298)."""
    if _ux_get_safe_page_transform_js is None:
        raise RuntimeError("xeno_smart_ux module unavailable")
    return _ux_get_safe_page_transform_js(name)


def create_phishing_allowlist_store(path: str) -> Any:
    """Create a persistent PhishingAllowlistStore (#79)."""
    if _PhishingAllowlistStoreCls is None:
        return None
    return _PhishingAllowlistStoreCls(path)


def read_host_http_stream_bounded(
    response: Any,
    max_bytes: int = 5 * 1024 * 1024,
    chunk_size: int = 16384,
    chunk_timeout_s: float = 10.0,
) -> bytes:
    """Read an HTTP response stream with strict byte and chunk timeout caps (#287)."""
    if _sa_read_http_stream_bounded is None:
        raise RuntimeError("xeno_security_audit module unavailable")
    return _sa_read_http_stream_bounded(
        response,
        max_bytes=max_bytes,
        chunk_size=chunk_size,
        chunk_timeout_s=chunk_timeout_s,
    )


def get_tor_bridge_presets() -> Dict[str, Dict[str, Any]]:
    """Return obfs4 and Snowflake Tor bridge presets (#73)."""
    out: Dict[str, Dict[str, Any]] = {}
    if _np_OBFS4_PRESET:
        out["obfs4"] = dict(_np_OBFS4_PRESET)
    if _np_SNOWFLAKE_PRESET:
        out["snowflake"] = dict(_np_SNOWFLAKE_PRESET)
    return out


def build_tor_bridge_lines(
    bridges: Sequence[str],
    transport_bin_map: Optional[Mapping[str, str]] = None,
) -> List[str]:
    """Validate and format Tor bridge torrc lines (#73)."""
    if _np_format_bridge_torrc_lines is None:
        raise RuntimeError("xeno_network_profile module unavailable")
    return list(_np_format_bridge_torrc_lines(bridges, transport_bin_map=transport_bin_map))


def create_tor_lifecycle_manager(
    profile_dir: str,
    tor_binary: Optional[str] = None,
    **kwargs: Any,
) -> Any:
    """Create a TorLifecycleManager for SHA-256 verified on-demand Tor (#72)."""
    if _TorLifecycleManagerCls is None:
        return None
    return _TorLifecycleManagerCls(profile_dir, tor_binary=tor_binary, **kwargs)


def compute_targeted_tab_update(tab: Mapping[str, Any], is_active: bool = False) -> Dict[str, Any]:
    """Build a minimal single-tab visual patch avoiding full tab-strip rebuild (#82)."""
    return {
        "id": int(tab.get("id") or 0),
        "title": str(tab.get("title") or tab.get("url") or "New Tab"),
        "favicon_uri": str(tab.get("favicon_uri") or ""),
        "playing_audio": bool(tab.get("playing_audio")),
        "loading": bool(tab.get("loading")),
        "muted": bool(tab.get("muted")),
        "sleeping": bool(tab.get("sleeping")),
        "active": bool(is_active),
        "rebuild_strip": False,
    }


def detect_high_contrast_mode() -> bool:
    """Detect Windows High-Contrast theme via SystemParametersInfoW (#88)."""
    if sys.platform != "win32":
        return False
    try:
        class _HIGHCONTRASTW(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_uint),
                ("dwFlags", ctypes.c_uint),
                ("lpszDefaultScheme", ctypes.c_wchar_p),
            ]

        hc = _HIGHCONTRASTW()
        hc.cbSize = ctypes.sizeof(_HIGHCONTRASTW)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETHIGHCONTRAST,
            hc.cbSize,
            ctypes.byref(hc),
            0,
        )
        return bool(ok) and bool(hc.dwFlags & HCF_HIGHCONTRASTON)
    except Exception:
        return False


def apply_control_accessibility(
    ctrl: Any,
    name: str,
    *,
    tab_stop: bool = True,
    tab_index: Optional[int] = None,
) -> None:
    """Assign AccessibleName, keyboard TabStop, and optional TabIndex safely (#88)."""
    if ctrl is None:
        return
    try:
        ctrl.AccessibleName = str(name)
    except Exception:
        pass
    try:
        ctrl.TabStop = bool(tab_stop)
    except Exception:
        pass
    if tab_index is not None:
        try:
            ctrl.TabIndex = max(0, int(tab_index))
        except Exception:
            pass


def compute_dpi_rescale_metrics(old_dpi_scale: float, new_dpi: int) -> Dict[str, Any]:
    """Compute bounded chrome rescale metrics for WM_DPICHANGED / DpiChanged (#89)."""
    old_s = max(1.0, float(old_dpi_scale or 1.0))
    dpi_i = max(96, min(288, int(new_dpi or 96)))
    new_s = round(max(1.0, min(3.0, dpi_i / 96.0)), 3)
    ratio = new_s / old_s
    return {
        "old_scale": old_s,
        "new_scale": new_s,
        "new_dpi": dpi_i,
        "ratio": ratio,
        "changed": abs(new_s - old_s) >= 0.01,
        "min_width": int(round(900 * new_s)),
        "min_height": int(round(580 * new_s)),
        "nav_height": int(round(44 * new_s)),
        "top_tab_height": int(round(36 * new_s)),
    }


def perform_session_end_drain(
    *,
    save_sessions_fn: Any = None,
    save_prefs_fn: Any = None,
    burn_registry: Any = None,
    watchdog: Any = None,
    favicon_pool: Any = None,
    logger: Any = None,
    done_flag: Optional[List[bool]] = None,
) -> Dict[str, Any]:
    """Flush sessions, prefs, background workers, and ephemeral data on OS shutdown (#292)."""
    if done_flag is not None and done_flag[0]:
        return {"already_drained": True, "errors": []}
    if done_flag is not None:
        done_flag[0] = True
    errors: List[str] = []
    steps: List[str] = []
    for label, fn in (
        ("sessions", save_sessions_fn),
        ("prefs", save_prefs_fn),
        ("watchdog", getattr(watchdog, "stop", None) if watchdog is not None else None),
        ("favicon_pool", getattr(favicon_pool, "shutdown", None) if favicon_pool is not None else None),
        ("burn_registry", getattr(burn_registry, "burn", None) if burn_registry is not None else None),
    ):
        if callable(fn):
            try:
                fn()
                steps.append(label)
            except Exception as exc:
                errors.append(f"{label}:{exc}")
    if logger is not None and hasattr(logger, "info"):
        try:
            logger.info("session_end", {"steps": steps, "errors": errors})
            steps.append("logger")
        except Exception as exc:
            errors.append(f"logger:{exc}")
    return {"already_drained": False, "steps": steps, "errors": errors}


# --- v11.0.0 Direct Host Helpers (delegated to xeno_host_commands, #81) ---
def is_v11_host_command(cmd_id: str) -> bool:
    """Return True if ``cmd_id`` is registered in ``V11_COMMAND_CATALOG``."""
    return bool(_v11_is_command(cmd_id)) if _v11_is_command is not None else False


def dispatch_v11_host_command(cmd_id: str, context: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Safely dispatch a v11 command id via ``xeno_host_commands``."""
    if _v11_dispatch_command is None:
        return {"ok": False, "cmd_id": cmd_id, "error": "xeno_host_commands unavailable"}
    return _v11_dispatch_command(cmd_id, context)


def is_v12_host_command(cmd_id: str) -> bool:
    """Return True if ``cmd_id`` is registered in ``V12_COMMAND_CATALOG``."""
    return bool(_v12_is_command(cmd_id)) if _v12_is_command is not None else False


def dispatch_v12_host_command(cmd_id: str, context: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Safely dispatch a v12 command id via ``xeno_host_commands``."""
    if _v12_dispatch_command is None:
        return {"ok": False, "cmd_id": cmd_id, "error": "xeno_host_commands unavailable"}
    return _v12_dispatch_command(cmd_id, context)


def create_host_zen_mode_state(**kwargs: Any) -> Any:
    """Create a ``ZenModeState`` for focus/Zen chrome toggling (#133)."""
    return _v11_create_zen_mode_state(**kwargs) if _v11_create_zen_mode_state is not None else None


def toggle_host_zen_mode(state: Any) -> bool:
    """Toggle a ``ZenModeState`` instance and return its new state (#133)."""
    return bool(_v11_toggle_zen_mode(state)) if _v11_toggle_zen_mode is not None else False


def create_host_mru_tab_stack(initial: Optional[Sequence[str]] = None) -> Any:
    """Create an ``MruTabStack`` for ``Ctrl+Tab`` MRU switching (#132)."""
    return _v11_create_mru_tab_stack(initial) if _v11_create_mru_tab_stack is not None else None


def get_host_theme_palette(theme_name: str = "obsidian") -> Dict[str, str]:
    """Return named theme tokens including AMOLED Pure Black ``#000000`` (#377)."""
    if _v11_get_theme_palette is not None:
        return dict(_v11_get_theme_palette(theme_name))
    return {"bg": "#000000" if (theme_name or "").strip().lower() == "amoled" else "#06070a"}


def compute_host_rtl_mirror(
    rects: Sequence[Mapping[str, Any]],
    container_width: int,
    *,
    rtl: bool = True,
) -> List[Dict[str, Any]]:
    """Mirror horizontal layout rects for RTL UI mode (#380)."""
    if _v11_compute_rtl_mirror is None:
        return [dict(r) for r in rects]
    return list(_v11_compute_rtl_mirror(rects, container_width, rtl=rtl))


def create_host_window_pin_opacity(
    always_on_top: bool = False,
    opacity: int = 100,
    **kwargs: Any,
) -> Any:
    """Create a validated ``WindowPinOpacityConfig`` (#370)."""
    if _v11_build_window_pin_opacity is None:
        return None
    return _v11_build_window_pin_opacity(always_on_top=always_on_top, opacity=opacity, **kwargs)


def check_host_unsaved_forms_before_close(
    tabs: Sequence[Mapping[str, Any]],
    draft_urls: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Check whether tabs hold unsaved form drafts prior to closing (#379)."""
    if _v11_check_dirty_forms_close is None:
        dirty = [dict(t) for t in tabs if t.get("has_unsaved_form") or t.get("dirty_form")]
        return {
            "can_close": not bool(dirty),
            "should_confirm": bool(dirty),
            "dirty_count": len(dirty),
            "dirty_tabs": dirty,
            "message": f"{len(dirty)} tab(s) have unsaved form changes. Close anyway?" if dirty else "All tabs are safe to close.",
        }
    return dict(_v11_check_dirty_forms_close(tabs, draft_urls=draft_urls))


def create_host_pomodoro_timer(**kwargs: Any) -> Any:
    """Create a ``PomodoroEyeCareTimer`` (Pomodoro + 20-20-20, #369)."""
    return _v11_create_pomodoro_timer(**kwargs) if _v11_create_pomodoro_timer is not None else None


def transform_host_bionic_reading(
    raw_html: str,
    *,
    fixation_ratio: float = 0.45,
    min_word_len: int = 2,
) -> str:
    """Apply XSS-safe Bionic Reading HTML transformation (#367)."""
    if _v11_apply_bionic_reading is None:
        return str(raw_html)
    return _v11_apply_bionic_reading(raw_html, fixation_ratio=fixation_ratio, min_word_len=min_word_len)


def build_host_element_picker_js(*, max_selector_depth: int = 5) -> str:
    """Return Element Picker cosmetic Adblock rule JS (#398)."""
    if _v11_get_element_picker_js is None:
        return "(() => {})()"
    return _v11_get_element_picker_js(max_selector_depth=max_selector_depth)


def inspect_host_download(path: str, mime_type: str = "") -> Dict[str, Any]:
    """Inspect a download filename for RTL override, double extensions, and MIME mismatch."""
    raw = str(path or "")
    if _sa_inspect_download_filename is not None:
        try:
            return dict(_sa_inspect_download_filename(raw, mime_type=mime_type))
        except Exception:
            pass
    ext = os.path.splitext(raw.strip())[1].lower() if raw.strip() else ""
    dangerous = ext in DANGEROUS_DOWNLOAD_EXTS
    return {
        "safe": not dangerous,
        "risk": "high" if dangerous else "low",
        "filename": os.path.basename(raw),
        "reasons": [f"Dangerous executable/script extension: {ext}."] if dangerous else [],
        "double_extension": False,
        "rtl_override": "\u202e" in raw,
        "dangerous_extension": dangerous,
        "mime_mismatch": False,
    }


def normalize_nav_url_with_meta(
    raw: str,
    search_template: str = "",
    *,
    strip_trackers: bool = True,
    bangs_engine: Any = None,
) -> Tuple[str, List[str]]:
    """Normalize omnibox input with xeno://newtab, Search Bangs (!gh, !w…), and tracker stripping."""
    s = (raw or "").strip()
    if not s:
        return "https://www.google.com/", []
    if s.lower().startswith("xeno://newtab"):
        return "xeno://newtab", []
    if s.lower().startswith("xeno://diagnostics"):
        return "xeno://diagnostics", []
    if s.lower().startswith("xeno://offline"):
        return "xeno://offline", []
    engine = bangs_engine if bangs_engine is not None else _DEFAULT_BANGS_ENGINE
    if engine is not None and "!" in s and not s.startswith(("http://", "https://")):
        try:
            resolved = engine.resolve_bang(s)
        except Exception:
            resolved = None
        if resolved:
            return resolved, []
    if s.startswith(("http://", "https://")):
        url = s
    elif " " not in s and ("." in s or s.startswith(("localhost", "127.0.0.1"))):
        scheme = "http://" if s.startswith(("localhost", "127.0.0.1")) else "https://"
        url = scheme + s
    else:
        tpl = search_template if "{q}" in (search_template or "") else "https://www.google.com/search?q={q}"
        url = tpl.replace("{q}", urllib.parse.quote_plus(s))
    if _ux_unwrap_redirect_url is not None and url.lower().startswith(("http://", "https://")):
        try:
            unwrapped, did_unwrap = _ux_unwrap_redirect_url(url)
            if did_unwrap and str(unwrapped).lower().startswith(("http://", "https://")):
                url = str(unwrapped)
        except Exception:
            pass
    removed: List[str] = []
    if strip_trackers and _np_strip_tracking_params is not None:
        try:
            url, removed = _np_strip_tracking_params(url)
        except Exception:
            removed = []
    return url, list(removed)


def _normalize_nav_url(
    raw: str,
    search_template: str = "",
    *,
    strip_trackers: bool = False,
    bangs_engine: Any = None,
) -> str:
    url, _removed = normalize_nav_url_with_meta(
        raw,
        search_template,
        strip_trackers=strip_trackers,
        bangs_engine=bangs_engine,
    )
    return url


def render_speed_dial_ntp(
    bookmarks: Sequence[Mapping[str, Any]],
    stats: Optional[Mapping[str, Any]] = None,
    recent_tabs: Optional[Sequence[Mapping[str, Any]]] = None,
    theme: str = "obsidian",
) -> str:
    """Render standalone Obsidian & Warm Brass Speed Dial HTML for ``xeno://newtab``."""
    if _pf_build_speed_dial_ntp_html is not None:
        return apply_strict_internal_csp(
            _pf_build_speed_dial_ntp_html(bookmarks, stats=stats, recent_tabs=recent_tabs, theme=theme)
        )
    return apply_strict_internal_csp(
        "<!doctype html><html><head><meta charset='utf-8'></head>"
        "<body style='background:#0b0c0f;color:#f2ede4;font-family:sans-serif;padding:40px'>"
        "<h1>XENO — New Tab</h1><p>xeno://newtab</p></body></html>"
    )


def build_adblock_cosmetic_js(engine: Any, url: str) -> str:
    """Build safe JS injecting cosmetic hiding CSS when Adblock v2 is active for ``url``."""
    if engine is None or not url:
        return ""
    try:
        host = (urllib.parse.urlparse(url).hostname or "").rstrip(".").lower()
        if not host:
            return ""
        css = str(engine.build_cosmetic_css(host) or "")
    except Exception:
        return ""
    if not css:
        return ""
    css_json = json.dumps(css).replace("<", "\\u003c")
    return (
        "(() => {"
        " const id = 'xeno-adblock-cosmetic';"
        " let el = document.getElementById(id);"
        " if (!el) { el = document.createElement('style'); el.id = id;"
        " (document.head || document.documentElement).appendChild(el); }"
        f" el.textContent = {css_json};"
        " return true;"
        "})()"
    )


def toggle_adblock_site_pause(engine: Any, url: str) -> bool:
    """Toggle per-site Adblock v2 allowlist pause for ``url``; returns new paused state."""
    if engine is None or not url:
        return False
    try:
        if engine.is_site_paused(url):
            engine.resume_site(url)
            return False
        engine.pause_site(url)
        return True
    except ValueError:
        return False


def build_site_info_for_url(
    url: str,
    *,
    engine: Any = None,
    blocked_count: int = 0,
    permissions: Optional[Mapping[str, Any]] = None,
    zoom: float = 1.0,
    force_dark: bool = False,
    tracker_stripped: int = 0,
) -> Dict[str, Any]:
    """Build a Site Info summary dict wired to AdblockEngine pause state."""
    paused = False
    if engine is not None and url:
        try:
            paused = bool(engine.is_site_paused(url))
        except Exception:
            paused = False
    if _pf_build_site_info_summary is not None:
        return _pf_build_site_info_summary(
            url,
            blocked_count=blocked_count,
            adblock_paused=paused,
            permissions=permissions,
            zoom=zoom,
            force_dark=force_dark,
            tracker_stripped=tracker_stripped,
        )
    return {
        "url": str(url or ""),
        "scheme": urllib.parse.urlparse(str(url or "")).scheme.lower(),
        "host": (urllib.parse.urlparse(str(url or "")).hostname or "").lower(),
        "origin": _normalize_origin_url(str(url or "")),
        "is_secure": str(url or "").lower().startswith(("https://", "xeno://")),
        "is_onion": False,
        "connection_label": "Secure" if str(url or "").lower().startswith("https://") else "HTTP",
        "blocked_count": max(0, int(blocked_count)),
        "tracker_stripped": max(0, int(tracker_stripped)),
        "adblock_paused": paused,
        "permissions": dict(permissions) if permissions else {},
        "zoom": round(float(zoom), 2),
        "force_dark": bool(force_dark),
        "gpc_enabled": True,
    }


def toggle_tab_group_collapsed(tabs: List[Dict[str, Any]], group_name: str) -> bool:
    """Toggle ``group_collapsed`` for all tabs in ``group_name`` preserving color & pin order."""
    target = str(group_name or "").strip().lower()
    if not target:
        return False
    matched = [t for t in tabs if str(t.get("group") or "").strip().lower() == target]
    if not matched:
        return False
    new_state = not all(bool(t.get("group_collapsed")) for t in matched)
    for t in matched:
        t["group_collapsed"] = new_state
    return new_state


def is_tab_group_collapsed(tabs: Sequence[Mapping[str, Any]], group_name: str) -> bool:
    """Return True if tabs in ``group_name`` are currently collapsed."""
    target = str(group_name or "").strip().lower()
    if not target:
        return False
    matched = [t for t in tabs if str(t.get("group") or "").strip().lower() == target]
    return bool(matched) and all(bool(t.get("group_collapsed")) for t in matched)


def build_visible_tab_indices(tabs: Sequence[Mapping[str, Any]], active_idx: int) -> List[int]:
    """Return tab indices visible when collapsed groups hide non-active, non-pinned tabs."""
    out: List[int] = []
    for idx, tab in enumerate(tabs):
        grp = str(tab.get("group") or "").strip()
        if grp and bool(tab.get("group_collapsed")) and idx != active_idx and not bool(tab.get("pinned")):
            continue
        out.append(idx)
    return out


DOH_PRESETS: Dict[str, str] = {
    "off": "",
    "quad9": "https://dns.quad9.net/dns-query",
    "cloudflare": "https://cloudflare-dns.com/dns-query",
    "mullvad": "https://dns.mullvad.net/dns-query",
    "adguard": "https://dns.adguard-dns.com/dns-query",
}


def resolve_doh_preset(preset: str) -> str:
    """Return the DoH HTTPS template URL for a preset key (empty string for 'off'/unknown)."""
    return DOH_PRESETS.get(str(preset or "").strip().lower(), "")


def format_zoom_badge(zoom: float) -> str:
    """Return a compact omnibox zoom badge (e.g. '110%') when zoom != 1.0, else ''."""
    if _hd_format_zoom_badge is not None:
        return _hd_format_zoom_badge(zoom)
    try:
        z = float(zoom)
    except (TypeError, ValueError):
        return ""
    if not (0.25 <= z <= 5.0) or abs(z - 1.0) < 0.005:
        return ""
    return f"{int(round(z * 100))}%"


def normalize_custom_workspaces(raw: Any) -> List[Dict[str, Any]]:
    """Sanitize persisted custom workspace definitions, excluding built-in IDs."""
    if not isinstance(raw, list):
        return []
    builtin_ids = {str(w["id"]) for w in WORKSPACE_DEFS}
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        raw_id = str(item.get("id") or item.get("label") or "").strip()
        if not raw_id:
            continue
        wid = sanitize_workspace_id(raw_id)
        if wid in builtin_ids or wid in seen:
            continue
        label = str(item.get("label") or wid.capitalize()).strip()[:40]
        if not label:
            continue
        rgb_raw = item.get("accent_rgb")
        if isinstance(rgb_raw, (list, tuple)) and len(rgb_raw) == 3:
            try:
                rgb: Tuple[int, int, int] = (
                    max(0, min(255, int(rgb_raw[0]))),
                    max(0, min(255, int(rgb_raw[1]))),
                    max(0, min(255, int(rgb_raw[2]))),
                )
            except (TypeError, ValueError):
                rgb = (242, 201, 125)
        else:
            rgb = (242, 201, 125)
        seen.add(wid)
        out.append({"id": wid, "label": label, "accent_rgb": list(rgb)})
        if len(out) >= 16:
            break
    return out


def add_custom_workspace(
    prefs: Dict[str, Any],
    name: str,
    accent_rgb: Tuple[int, int, int] = (242, 201, 125),
) -> Dict[str, Any]:
    """Add a custom workspace entry into ``prefs['custom_workspaces']`` and return it."""
    label = str(name or "").strip()[:40]
    if not label:
        raise ValueError("Workspace name must be non-empty")
    existing = normalize_custom_workspaces(prefs.get("custom_workspaces"))
    builtin_ids = {str(w["id"]) for w in WORKSPACE_DEFS}
    used_ids = builtin_ids | {str(w["id"]) for w in existing}
    base_id = sanitize_workspace_id(label)
    cand_id = base_id
    suffix = 2
    while cand_id in used_ids:
        cand_id = f"{base_id}-{suffix}"
        suffix += 1
    entry: Dict[str, Any] = {
        "id": cand_id,
        "label": label,
        "accent_rgb": [
            max(0, min(255, int(accent_rgb[0]))),
            max(0, min(255, int(accent_rgb[1]))),
            max(0, min(255, int(accent_rgb[2]))),
        ],
    }
    existing.append(entry)
    prefs["custom_workspaces"] = existing
    return dict(entry)


def rename_custom_workspace(prefs: Dict[str, Any], ws_id: str, new_name: str) -> bool:
    """Rename a custom workspace in ``prefs['custom_workspaces']``. Returns True if updated."""
    target = sanitize_workspace_id(ws_id)
    label = str(new_name or "").strip()[:40]
    if not label:
        raise ValueError("Workspace name must be non-empty")
    existing = normalize_custom_workspaces(prefs.get("custom_workspaces"))
    updated = False
    for item in existing:
        if item["id"] == target:
            item["label"] = label
            updated = True
            break
    if updated:
        prefs["custom_workspaces"] = existing
    return updated


def sanitize_workspace_id(ws_id: str) -> str:
    clean = re.sub(r"[^a-z0-9_-]", "", (ws_id or "perso").strip().lower())
    return clean or "perso"


def workspace_profile_dir(base_profile_dir: str, workspace_id: str) -> str:
    ws = sanitize_workspace_id(workspace_id)
    return os.path.join(base_profile_dir, "workspaces", ws)


def get_workspace_def(
    workspace_id: str,
    custom_workspaces: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    ws = sanitize_workspace_id(workspace_id)
    for item in WORKSPACE_DEFS:
        if item["id"] == ws:
            return item
    if custom_workspaces:
        for cw in custom_workspaces:
            if sanitize_workspace_id(str(cw.get("id") or "")) == ws:
                return dict(cw)
    return WORKSPACE_DEFS[0]


def verify_download_sha256(path: str, expected: str = "") -> Dict[str, Any]:
    """Compute SHA-256/SHA-512 for a download or verify against an expected checksum."""
    exp = str(expected or "").strip()
    if exp:
        if _sa_verify_file_checksum is None:
            raise RuntimeError("xeno_security_audit.verify_file_checksum unavailable")
        return dict(_sa_verify_file_checksum(path, exp))
    if _sa_compute_file_hashes is None:
        raise RuntimeError("xeno_security_audit.compute_file_hashes unavailable")
    return dict(_sa_compute_file_hashes(path))


def open_history_sqlite(profile_dir: str) -> Any:
    """Open profile SQLite WAL+FTS5 store and idempotently migrate legacy JSON files."""
    if _XenoSqliteStoreCls is None:
        return None
    base = os.path.abspath(profile_dir)
    os.makedirs(base, exist_ok=True)
    db_path = os.path.join(base, "xeno_history.sqlite3")
    store = _XenoSqliteStoreCls(db_path)
    hist_json = os.path.join(base, "history.json")
    dl_json = os.path.join(base, "downloads.json")
    if os.path.isfile(hist_json) or os.path.isfile(dl_json):
        store.migrate_from_json(
            history_path=hist_json if os.path.isfile(hist_json) else None,
            downloads_path=dl_json if os.path.isfile(dl_json) else None,
        )
    return store


def search_history_fts(store: Any, query: str, limit: int = 500) -> List[Dict[str, Any]]:
    """Query SQLite WAL+FTS5 history with ``site:``, ``before:``, and ``after:`` DSL."""
    if store is None:
        return []
    return list(store.search_history(query=query, limit=limit))


def create_vault_session_lock(idle_seconds: float = 300.0) -> Any:
    """Create a VaultSessionLock guard (default 5-minute idle auto-lock)."""
    if _VaultSessionLockCls is None:
        return None
    return _VaultSessionLockCls(idle_seconds=idle_seconds)


def run_folder_sync_v3(
    folder_path: str,
    passphrase: str,
    local_records: Sequence[Any],
) -> Dict[str, Any]:
    """Run an encrypted LWW incremental Sync v3 pass against a local folder."""
    if _LocalFolderSyncAdapterCls is None or _sync_v3_merge_records is None:
        raise RuntimeError("xeno_sync_v3 unavailable")
    adapter = _LocalFolderSyncAdapterCls(folder_path)
    return dict(adapter.sync_with(local_records, passphrase))


def export_host_diagnostics_bundle(
    output_path: str,
    info: Mapping[str, Any],
    logs: Sequence[str] = (),
) -> Dict[str, Any]:
    """Write an anonymized diagnostics .zip bundle with secret/path scrubbing."""
    if _diag_export_zip is None:
        raise RuntimeError("xeno_diagnostics_export unavailable")
    return dict(_diag_export_zip(output_path, info, logs=logs))


def run_dev_tool(mode: str, text: str) -> Dict[str, Any]:
    """Run offline dev tool transform (jwt_decode, base64_encode/decode, json_pretty, xml_pretty)."""
    if _ux_dev_tool_transform is None:
        raise RuntimeError("xeno_smart_ux.dev_tool_transform unavailable")
    return dict(_ux_dev_tool_transform(mode, text))


def _atomic_write_json(path: str, payload: Any, indent: int = 2) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=parent or None)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=indent)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _normalize_origin_url(url: str) -> str:
    if _dd_normalize_origin is not None:
        return str(_dd_normalize_origin(url) or "")
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urllib.parse.urlsplit(raw)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return ""
    if not host:
        return ""
    scheme = (parts.scheme or "https").lower()
    if (scheme == "https" and port == 443) or (scheme == "http" and port == 80):
        port = None
    netloc = host if port is None else f"{host}:{port}"
    return f"{scheme}://{netloc}"


def compute_nav_layout(
    client_width: int,
    pad_left: int,
    pad_right: int,
    left_widths: List[int],
    right_widths: List[int],
    url_margin_h: int = 0,
    min_url_width: int = 140,
) -> Dict[str, Any]:
    """Deterministic manual layout for the nav bar: left group, flexible URL box, right group."""
    w_left = sum(max(0, int(w)) for w in left_widths)
    w_right = sum(max(0, int(w)) for w in right_widths)
    avail = int(client_width) - int(pad_left) - int(pad_right)
    url_width = max(int(min_url_width), avail - w_left - w_right - int(url_margin_h))
    left_xs: List[int] = []
    x = int(pad_left)
    for w in left_widths:
        left_xs.append(x)
        x += max(0, int(w))
    url_x = x
    right_xs: List[int] = []
    xr = int(client_width) - int(pad_right) - w_right
    for w in right_widths:
        right_xs.append(xr)
        xr += max(0, int(w))
    return {
        "left_xs": left_xs,
        "url_x": url_x,
        "url_width": url_width,
        "right_xs": right_xs,
    }


def clamp_window_bounds(
    bounds: Dict[str, Any],
    work_areas: List[Tuple[int, int, int, int]],
    min_w: int = 900,
    min_h: int = 580,
) -> Dict[str, Any]:
    """Clamp restored window bounds to the intersecting display's working area."""
    if not work_areas:
        work_areas = [(0, 0, max(1440, min_w), max(900, min_h))]
    try:
        req_w = int(bounds.get("width") or 0)
    except (TypeError, ValueError):
        req_w = 0
    try:
        req_h = int(bounds.get("height") or 0)
    except (TypeError, ValueError):
        req_h = 0
    has_xy = "x" in bounds and "y" in bounds and bounds.get("x") is not None and bounds.get("y") is not None
    req_x: Optional[int] = None
    req_y: Optional[int] = None
    if has_xy:
        try:
            req_x = int(bounds["x"])
            req_y = int(bounds["y"])
        except (TypeError, ValueError):
            req_x = req_y = None

    chosen = work_areas[0]
    if req_x is not None and req_y is not None:
        cx = req_x + max(1, req_w) // 2
        cy = req_y + max(1, req_h) // 2
        for wa in work_areas:
            wx, wy, ww, wh = wa
            if wx <= cx < wx + ww and wy <= cy < wy + wh:
                chosen = wa
                break

    wx, wy, ww, wh = chosen
    eff_min_w = min(max(1, int(min_w)), max(1, ww))
    eff_min_h = min(max(1, int(min_h)), max(1, wh))
    w = max(eff_min_w, min(req_w if req_w > 0 else ww, max(1, ww)))
    h = max(eff_min_h, min(req_h if req_h > 0 else wh, max(1, wh)))

    out_x: Optional[int] = None
    out_y: Optional[int] = None
    if req_x is not None and req_y is not None:
        out_x = max(wx, min(req_x, wx + max(0, ww - w)))
        out_y = max(wy, min(req_y, wy + max(0, wh - h)))

    return {
        "width": w,
        "height": h,
        "x": out_x,
        "y": out_y,
        "maximized": bool(bounds.get("maximized") is True),
    }


def filter_history_suggestions(
    rows: List[Dict[str, Any]],
    limit: int = 8,
    query: str = "",
) -> List[Tuple[str, str]]:
    """Deduplicate history rows by URL, rank by frecency, and format up to ``limit`` (label, url) suggestions."""
    out: List[Tuple[str, str]] = []
    seen = set()
    cap = max(0, int(limit))
    if cap == 0:
        return out
    deduped: List[Dict[str, Any]] = []
    now_ts = time.time()
    for row in rows:
        if not isinstance(row, dict):
            continue
        u = str(row.get("url") or "").strip()
        if not u or u in seen:
            continue
        seen.add(u)
        title = str(row.get("title") or "").strip()
        raw_visits = row.get("visits", row.get("visit_count", 1))
        try:
            visits = max(1, int(raw_visits or 1))
        except (TypeError, ValueError):
            visits = 1
        age_hours = 0.0
        if "age_hours" in row:
            try:
                age_hours = max(0.0, float(row.get("age_hours") or 0.0))
            except (TypeError, ValueError):
                age_hours = 0.0
        else:
            ts_val = row.get("last_visit", row.get("visited_at", row.get("ts")))
            if isinstance(ts_val, (int, float)) and ts_val > 0:
                age_hours = max(0.0, (now_ts - float(ts_val)) / 3600.0)
        deduped.append({
            "url": u,
            "title": title,
            "visits": visits,
            "age_hours": age_hours,
            "typed": bool(row.get("typed", False)),
            "bookmarked": bool(row.get("bookmarked", False)),
        })
    if _ux_rank_omnibox_frecency is not None and deduped:
        try:
            ranked = _ux_rank_omnibox_frecency(deduped, query=query, limit=cap)
        except Exception:
            ranked = deduped[:cap]
    else:
        ranked = deduped[:cap]
    for item in ranked[:cap]:
        u = str(item.get("url") or "")
        label = str(item.get("title") or "").strip()[:48] or u
        out.append((label, u))
    return out


def should_index_tab(
    url: str,
    *,
    private: bool,
    local_prefix: str = "",
    last_indexed_ts: float = 0.0,
    now_ts: float = 0.0,
    cooldown_sec: float = 120.0,
    persist_allowed: bool = True,
) -> bool:
    """Return True only when a tab navigation is safe and due for XPv4 indexing."""
    if private or not persist_allowed:
        return False
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return False
    pref = (local_prefix or "").rstrip("/")
    if pref and u.startswith(pref):
        return False
    if last_indexed_ts > 0.0 and (float(now_ts) - float(last_indexed_ts)) <= float(cooldown_sec):
        return False
    return True


def safe_byte_count(val: Any) -> int:
    """Convert potentially None/invalid WebView2 byte counters to a non-negative int."""
    if _hd_safe_byte_count is not None:
        return _hd_safe_byte_count(val)
    if val is None or isinstance(val, bool):
        return 0
    try:
        n = int(float(val))
    except (TypeError, ValueError, OverflowError):
        return 0
    return n if n > 0 else 0


def download_progress_pct(bytes_received: Any, bytes_total: Any) -> Optional[int]:
    """Return clamped 0..100 integer progress percentage, or None when total is unknown."""
    if _hd_download_progress_pct is not None:
        return _hd_download_progress_pct(bytes_received, bytes_total)
    total = safe_byte_count(bytes_total)
    if total <= 0:
        return None
    recv = safe_byte_count(bytes_received)
    return max(0, min(100, int((recv * 100) // total)))


def format_download_row(entry: Dict[str, Any]) -> str:
    """Format a download store record for display in the Downloads dialog."""
    if _hd_format_download_row is not None:
        return _hd_format_download_row(entry)
    state = str(entry.get("state") or "")[:11]
    recv = safe_byte_count(entry.get("bytes_received"))
    total = safe_byte_count(entry.get("bytes_total"))
    pct = download_progress_pct(recv, total)
    pct_str = f"{pct:3d}%" if pct is not None else " --%"
    mb = float(recv) / (1024.0 * 1024.0)
    tot_mb = float(total) / (1024.0 * 1024.0)
    path = str(entry.get("path") or "")
    return f"{state:<11} {pct_str}  {mb:6.1f}/{tot_mb:6.1f} MB  {path}"


_SAFE_HOVER_SCHEMES = ("http://", "https://", "mailto:", "ftp://")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]+")
DANGEROUS_DOWNLOAD_EXTS: Tuple[str, ...] = (".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".lnk", ".scr")
MAX_INGEST_DOM_BYTES: int = 2 * 1024 * 1024 - 4096


def sanitize_hover_url(raw: Any) -> str:
    """Sanitize a hovered link URL received from page JS before displaying in chrome UI."""
    if not isinstance(raw, str):
        return ""
    cleaned = _CTRL_CHARS_RE.sub("", raw).strip()
    if not cleaned or not cleaned.lower().startswith(_SAFE_HOVER_SCHEMES):
        return ""
    return cleaned[:240]


def is_dangerous_download_ext(path: str, mime_type: str = "") -> bool:
    """Return True for executable/script extensions, RTL override, double ext, or MIME mismatch."""
    if not isinstance(path, str) or not path.strip():
        return False
    if os.path.splitext(path.strip())[1].lower() in DANGEROUS_DOWNLOAD_EXTS:
        return True
    info = inspect_host_download(path, mime_type=mime_type)
    return not bool(info.get("safe", True))


def _build_ingest_dom_payload(url: str, title: str, html: str, max_bytes: int = MAX_INGEST_DOM_BYTES) -> bytes:
    """Serialize an /api/ingest-dom JSON payload guaranteed to stay within ``max_bytes``."""
    safe_url = str(url or "")
    safe_title = str(title or "")
    safe_html = str(html or "")
    cap = max(256, int(max_bytes))
    encoded = json.dumps({"url": safe_url, "title": safe_title, "html": safe_html}).encode("utf-8")
    if len(encoded) <= cap:
        return encoded
    lo, hi = 0, len(safe_html)
    best = json.dumps({"url": safe_url, "title": safe_title, "html": ""}).encode("utf-8")
    if len(best) > cap:
        return best
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = json.dumps({"url": safe_url, "title": safe_title, "html": safe_html[:mid]}).encode("utf-8")
        if len(cand) <= cap:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def resolve_env_args_plan(prof: Any, base_args: str, probe_fn: Any = None) -> Tuple[bool, str, str]:
    """Resolve WebView2 browser args fail-closed for a workspace NetworkProfile.

    Returns ``(ok, browser_args, error_reason)``.
    - Missing/None profile fails closed.
    - Dead Tor proxy (regardless of kill_switch) or unhealthy kill-switch proxy fails closed.
    - Any error in ``build_browser_args`` on a proxied kind fails closed even when ``kill_switch=False``.
    """
    if prof is None:
        return False, "", "Workspace network profile is unavailable (fail-closed)."

    try:
        import xeno_network_profile as _np
        proxied_kinds = getattr(_np, "PROXIED_KINDS", frozenset({"socks5", "http", "tor", "warp"}))
        builder = getattr(_np, "build_browser_args", None)
        default_probe = getattr(_np, "probe_proxy_health", None)
    except Exception as exc:
        return False, "", f"xeno_network_profile module unavailable (fail-closed): {exc}"

    is_dict = isinstance(prof, dict)
    kind = str(prof.get("kind", "") if is_dict else getattr(prof, "kind", "")).strip().lower()
    kill_sw = bool(prof.get("kill_switch", False) if is_dict else getattr(prof, "kill_switch", False))
    is_proxied = kind in proxied_kinds

    active_probe = probe_fn if probe_fn is not None else default_probe
    if (kill_sw or kind == "tor") and active_probe is not None:
        try:
            health = active_probe(prof)
        except Exception as exc:
            health = {"ok": False, "error": str(exc)}
        healthy = bool(health.get("ok", True)) if isinstance(health, dict) else bool(health)
        if not healthy:
            err = (
                str(health.get("reason") or health.get("error") or "Proxy health check failed")
                if isinstance(health, dict)
                else "Proxy health check failed"
            )
            return False, "", f"Proxy kill-switch blocked direct connection: {err}"

    if builder is None:
        if kill_sw or is_proxied:
            return False, "", f"build_browser_args unavailable for proxied profile kind={kind!r}"
        return True, base_args, ""

    try:
        built = builder(prof, base_args)
    except Exception as exc:
        if kill_sw or is_proxied:
            return False, "", f"Proxy arg build failed for kind={kind!r}: {exc}"
        return False, "", f"Network profile arg build failed for kind={kind!r}: {exc}"

    if isinstance(built, str) and built.strip():
        return True, built, ""
    if isinstance(built, (list, tuple)):
        joined = " ".join(str(x) for x in built if x).strip()
        if joined:
            return True, joined, ""
    if kill_sw or is_proxied:
        return False, "", f"Empty browser args returned for proxied profile kind={kind!r}"
    return True, base_args, ""


def is_bookmarked(bookmarks: List[Dict[str, Any]], url: str) -> bool:
    """Return True if ``url`` is present in ``bookmarks``."""
    target = (url or "").strip()
    if not target:
        return False
    return any(str(b.get("url") or "").strip() == target for b in bookmarks if isinstance(b, dict))


def toggle_bookmark(
    bookmarks: List[Dict[str, str]],
    url: str,
    title: str = "",
) -> Tuple[List[Dict[str, str]], bool]:
    """Toggle ``url`` in ``bookmarks``. Returns ``(updated_list, is_now_bookmarked)``."""
    target = (url or "").strip()
    if not target:
        return [dict(b) for b in bookmarks], False
    if is_bookmarked(bookmarks, target):
        return [dict(b) for b in bookmarks if str(b.get("url") or "").strip() != target], False
    label = (title or target).strip()[:24] or target[:24]
    return [{"title": label, "url": target}] + [dict(b) for b in bookmarks], True


def filter_session_tabs(
    tabs: List[Dict[str, Any]],
    local_prefix: str = "",
    active_idx: int = 0,
) -> Tuple[List[str], int]:
    """Drop private/local/empty tabs and remap ``active_idx`` to the surviving list."""
    pref = (local_prefix or "").rstrip("/")
    kept: List[str] = []
    new_active: Optional[int] = None
    last_kept_before_active = 0
    for idx, tab in enumerate(tabs):
        if not isinstance(tab, dict) or tab.get("private"):
            continue
        u = str(tab.get("url") or "").strip()
        if not u or (pref and u.startswith(pref)):
            continue
        pos = len(kept)
        kept.append(u)
        if idx == active_idx:
            new_active = pos
        elif idx < active_idx:
            last_kept_before_active = pos
    if not kept:
        return [], 0
    if new_active is None:
        new_active = last_kept_before_active
    kept = kept[:24]
    new_active = max(0, min(len(kept) - 1, new_active))
    return kept, new_active


def format_tab_badge(private: bool = False, muted: bool = False, pinned: bool = False) -> str:
    """Compose tab indicator badges so pinned, private, and muted never hide each other."""
    if _hd_format_tab_badge is not None:
        return _hd_format_tab_badge(private=private, muted=muted, pinned=pinned)
    parts: List[str] = []
    if pinned:
        parts.append("📌")
    if private:
        parts.append("🕶")
    if muted:
        parts.append("🔇")
    return (" " + " ".join(parts) + " ") if parts else " "


def compute_top_panel_height(
    top_tabs_visible: bool,
    bm_visible: bool,
    *,
    tab_h: int = 36,
    nav_h: int = 44,
    bm_h: int = 38,
    load_h: int = 2,
) -> int:
    """Compute exact height for the stacked top chrome panel."""
    return (int(tab_h) if top_tabs_visible else 0) + int(nav_h) + (int(bm_h) if bm_visible else 0) + int(load_h)


def compute_top_tab_widths(
    available_width: int,
    tabs: List[Dict[str, Any]],
    *,
    min_w: int = 92,
    max_w: int = 216,
    pin_w: int = 58,
    gap: int = 3,
) -> Dict[str, Any]:
    """Compute horizontal tab button widths (pinned stay compact; normal shrink cleanly)."""
    if not tabs:
        return {"widths": [], "total_width": 0, "overflow": False}
    avail = max(0, int(available_width))
    n_tabs = len(tabs)
    gaps_total = max(0, n_tabs - 1) * int(gap)
    pinned_flags = [bool(t.get("pinned")) for t in tabs]
    n_pinned = sum(1 for p in pinned_flags if p)
    n_normal = n_tabs - n_pinned
    rem = avail - n_pinned * int(pin_w) - gaps_total
    if n_normal > 0:
        raw_w = rem // n_normal
        norm_w = max(int(min_w), min(int(max_w), raw_w))
    else:
        norm_w = 0
    widths = [int(pin_w) if is_p else norm_w for is_p in pinned_flags]
    total_w = sum(widths) + gaps_total
    return {"widths": widths, "total_width": total_w, "overflow": total_w > avail}


def toggle_pin_and_reorder(tabs: List[Dict[str, Any]], idx: int, active_idx: int) -> int:
    """Toggle pinned state of ``tabs[idx]``, stably move pinned tabs to front, remap active_idx."""
    if not (0 <= idx < len(tabs)):
        return max(0, min(len(tabs) - 1, active_idx)) if tabs else 0
    active_tab = tabs[active_idx] if 0 <= active_idx < len(tabs) else None
    tabs[idx]["pinned"] = not bool(tabs[idx].get("pinned"))
    pinned_list = [t for t in tabs if t.get("pinned")]
    normal_list = [t for t in tabs if not t.get("pinned")]
    tabs[:] = pinned_list + normal_list
    if active_tab is None:
        return 0
    return next((k for k, t in enumerate(tabs) if t is active_tab), 0)


def indices_to_close_right(tabs: List[Dict[str, Any]], idx: int) -> List[int]:
    """Return descending tab indices strictly to the right of ``idx``, skipping pinned tabs."""
    if not (0 <= idx < len(tabs)):
        return []
    return [i for i in range(len(tabs) - 1, idx, -1) if not tabs[i].get("pinned")]


def indices_to_close_others(tabs: List[Dict[str, Any]], idx: int) -> List[int]:
    """Return descending tab indices other than ``idx``, skipping pinned tabs."""
    if not (0 <= idx < len(tabs)):
        return []
    return [i for i in range(len(tabs) - 1, -1, -1) if i != idx and not tabs[i].get("pinned")]


_DIGIT_KEY_MAP: Dict[str, str] = {f"D{i}": f"tab_{i}" for i in range(1, 10)}


def match_shortcut(ctrl: bool, shift: bool, alt: bool, key_name: str) -> Optional[str]:
    """Map keyboard modifiers + WinForms Keys name to an action, enforcing modifier exclusivity.

    Crucially, ``Ctrl+Alt`` (Windows French AZERTY AltGr) NEVER triggers ``Ctrl+*`` or ``Alt+*`` shortcuts.
    """
    if ctrl and alt:
        return None
    k = (key_name or "").strip()
    if not k:
        return None

    if not ctrl and not shift and not alt:
        if k == "Escape":
            return "escape"
        if k == "F5":
            return "reload"
        if k == "F11":
            return "fullscreen"
        return None

    if not ctrl and shift and not alt:
        if k == "Escape":
            return "task_manager"
        return None

    if alt and not ctrl and not shift:
        if k == "Left":
            return "back"
        if k == "Right":
            return "forward"
        return None

    if ctrl and shift and not alt:
        if k == "B":
            return "toggle_bookmarks"
        if k == "P":
            return "open_pip"
        if k == "N":
            return "private_tab"
        if k == "T":
            return "reopen_tab"
        if k == "H":
            return "closed_tabs_picker"
        if k == "Tab":
            return "prev_tab"
        if k == "Delete":
            return "clear_data"
        if k == "U":
            return "toggle_top_tabs"
        if k == "M":
            return "passwords"
        if k == "J":
            return "userscripts"
        if k == "Y":
            return "sync"
        if k == "D":
            return "force_dark"
        if k == "R":
            return "reading_list"
        if k == "E":
            return "domain_notes"
        if k == "G":
            return "domain_switcher"
        if k == "S":
            return "screenshot"
        if k == "O":
            return "bookmark_manager"
        if k == "V":
            return "paste_and_go"
        if k in ("Oemplus", "Add"):
            return "zoom_in"
        return None

    if ctrl and not shift and not alt:
        if k in _DIGIT_KEY_MAP:
            return _DIGIT_KEY_MAP[k]
        if k in ("Oemplus", "Add"):
            return "zoom_in"
        if k in ("OemMinus", "Subtract"):
            return "zoom_out"
        if k in ("D0", "NumPad0"):
            return "zoom_reset"
        if k in ("OemPipe", "Oem5"):
            return "toggle_split"
        if k in ("OemQuestion", "Oem2", "Divide"):
            return "shortcuts_help"
        return {
            "F": "find_page",
            "P": "print",
            "H": "history",
            "J": "downloads",
            "Oemcomma": "settings",
            "K": "command_palette",
            "B": "toggle_sidebar",
            "T": "new_tab",
            "W": "close_tab",
            "L": "focus_url",
            "Tab": "next_tab",
            "R": "reload",
            "D": "toggle_bookmark",
        }.get(k)

    return None


def build_clear_plan(
    *,
    history: bool = False,
    downloads: bool = False,
    permissions: bool = False,
    site_data: bool = False,
) -> Dict[str, bool]:
    """Normalize selected Clear Browsing Data checkboxes into an explicit action plan."""
    return {
        "clear_history": bool(history),
        "clear_downloads": bool(downloads),
        "clear_permissions": bool(permissions),
        "clear_site_data": bool(site_data),
    }


def should_prompt_session_restore(clean_exit: bool, startup_pref: str, saved_urls: List[str]) -> bool:
    """Return True when startup should offer a non-blocking session restore prompt."""
    if not saved_urls:
        return False
    if not clean_exit:
        return True
    return (startup_pref or "").strip().lower() == "ask"


def load_host_prefs(base_profile_dir: str) -> Dict[str, Any]:
    path = os.path.join(base_profile_dir, "host_prefs.json")
    defaults: Dict[str, Any] = {
        "auto_sleep_minutes": 10,
        "sidebar_visible": True,
        "top_tabs_visible": True,
        "active_workspace": "perso",
        "zoom_by_site": {},
        "window_bounds": {},
        "strip_tracking_params": True,
        "force_dark_origins": [],
        "mute_background_tabs": False,
        "fingerprint_guard": DEFAULT_FINGERPRINT_GUARD,
        "cookie_auto_reject": DEFAULT_COOKIE_AUTO_REJECT,
        "custom_workspaces": [],
        "doh_preset": "off",
        "theme": "obsidian",
        "rtl_ui": False,
        "zen_mode": False,
        "always_on_top": False,
        "window_opacity": 100,
    }
    if not os.path.isfile(path):
        return dict(defaults)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return dict(defaults)
        out = dict(defaults)
        if isinstance(data.get("auto_sleep_minutes"), int) and not isinstance(data.get("auto_sleep_minutes"), bool) and data["auto_sleep_minutes"] >= 0:
            out["auto_sleep_minutes"] = data["auto_sleep_minutes"]
        if isinstance(data.get("sidebar_visible"), bool):
            out["sidebar_visible"] = data["sidebar_visible"]
        if isinstance(data.get("top_tabs_visible"), bool):
            out["top_tabs_visible"] = data["top_tabs_visible"]
        if isinstance(data.get("strip_tracking_params"), bool):
            out["strip_tracking_params"] = data["strip_tracking_params"]
        if isinstance(data.get("mute_background_tabs"), bool):
            out["mute_background_tabs"] = data["mute_background_tabs"]
        if isinstance(data.get("fingerprint_guard"), bool):
            out["fingerprint_guard"] = data["fingerprint_guard"]
        if isinstance(data.get("cookie_auto_reject"), bool):
            out["cookie_auto_reject"] = data["cookie_auto_reject"]
        if isinstance(data.get("force_dark_origins"), list):
            out["force_dark_origins"] = [
                str(o).strip() for o in data["force_dark_origins"] if isinstance(o, str) and str(o).strip()
            ][:512]
        if isinstance(data.get("custom_workspaces"), list):
            out["custom_workspaces"] = normalize_custom_workspaces(data["custom_workspaces"])
        if isinstance(data.get("doh_preset"), str):
            dp = data["doh_preset"].strip().lower()
            out["doh_preset"] = dp if dp in DOH_PRESETS else "off"
        if isinstance(data.get("theme"), str):
            th = data["theme"].strip().lower()
            out["theme"] = th if th in VALID_HOST_THEMES else "obsidian"
        if isinstance(data.get("rtl_ui"), bool):
            out["rtl_ui"] = data["rtl_ui"]
        if isinstance(data.get("zen_mode"), bool):
            out["zen_mode"] = data["zen_mode"]
        if isinstance(data.get("always_on_top"), bool):
            out["always_on_top"] = data["always_on_top"]
        if isinstance(data.get("window_opacity"), int) and not isinstance(data.get("window_opacity"), bool):
            out["window_opacity"] = max(50, min(100, data["window_opacity"]))
        if isinstance(data.get("active_workspace"), str):
            out["active_workspace"] = sanitize_workspace_id(data["active_workspace"])
        if isinstance(data.get("zoom_by_site"), dict):
            clean_zoom = {}
            for k, v in data["zoom_by_site"].items():
                try:
                    z = float(v)
                except (TypeError, ValueError):
                    continue
                if isinstance(k, str) and k and 0.25 <= z <= 5.0:
                    clean_zoom[k] = round(z, 2)
            out["zoom_by_site"] = clean_zoom
        if isinstance(data.get("window_bounds"), dict):
            wb = data["window_bounds"]
            clean_wb: Dict[str, Any] = {}
            for k in ("width", "height"):
                try:
                    v = int(wb.get(k) or 0)
                except (TypeError, ValueError):
                    v = 0
                if v > 0:
                    clean_wb[k] = v
            for k in ("x", "y"):
                if k in wb and wb.get(k) is not None and not isinstance(wb.get(k), bool):
                    try:
                        clean_wb[k] = int(wb[k])
                    except (TypeError, ValueError):
                        pass
            if wb.get("maximized") is True:
                clean_wb["maximized"] = True
            out["window_bounds"] = clean_wb
        return out
    except Exception:
        return dict(defaults)


def save_host_prefs(base_profile_dir: str, prefs: Dict[str, Any]) -> None:
    path = os.path.join(base_profile_dir, "host_prefs.json")
    _atomic_write_json(path, prefs, indent=2)


def load_workspace_bookmarks(base_profile_dir: str, workspace_id: str) -> List[Dict[str, str]]:
    ws_dir = workspace_profile_dir(base_profile_dir, workspace_id)
    path = os.path.join(ws_dir, "bookmarks.json")
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                cleaned = [
                    {"title": str(b.get("title", "")), "url": str(b.get("url", ""))}
                    for b in data
                    if isinstance(b, dict) and b.get("url")
                ]
                return cleaned
        except Exception:
            pass
    return [dict(b) for b in get_workspace_def(workspace_id)["default_bookmarks"]]


def save_workspace_bookmarks(base_profile_dir: str, workspace_id: str, bookmarks: List[Dict[str, str]]) -> None:
    ws_dir = workspace_profile_dir(base_profile_dir, workspace_id)
    path = os.path.join(ws_dir, "bookmarks.json")
    _atomic_write_json(path, bookmarks[:24], indent=2)


def find_idle_tabs_to_sleep(
    tabs: List[Dict[str, Any]],
    active_idx: int,
    now_ts: float,
    idle_minutes: int,
    protected_urls_prefix: str = "",
    sleep_whitelist: Optional[Sequence[str]] = None,
) -> List[int]:
    """Return tab indices eligible for automatic XVM mmap hibernation."""
    if idle_minutes <= 0:
        return []
    threshold_sec = float(idle_minutes) * 60.0
    due: List[int] = []
    for idx, t in enumerate(tabs):
        if idx == active_idx:
            continue
        if t.get("sleeping") or t.get("pinned"):
            continue
        url = str(t.get("url") or "")
        if protected_urls_prefix and url.startswith(protected_urls_prefix):
            continue
        if _ux_should_exempt_from_sleep is not None and url:
            try:
                if _ux_should_exempt_from_sleep(url, custom_whitelist=sleep_whitelist):
                    continue
            except Exception:
                pass
        last_ts = float(t.get("last_active_ts", now_ts))
        if (now_ts - last_ts) >= threshold_sec:
            due.append(idx)
    return due


def next_auto_sleep_minutes(current: int) -> int:
    try:
        i = AUTO_SLEEP_CHOICES.index(current)
        return AUTO_SLEEP_CHOICES[(i + 1) % len(AUTO_SLEEP_CHOICES)]
    except ValueError:
        return AUTO_SLEEP_CHOICES[0]


_LIVE_AD_EXTRA_HOSTS: Tuple[str, ...] = (
    "ads.tiktok.com",
    "ads.linkedin.com",
    "pagead2.googlesyndication.com",
    "adservice.google.com",
    "googleads.g.doubleclick.net",
    "static.ads-twitter.com",
)
_LIVE_AD_PATH_RE = re.compile(
    r"(/pagead/|/api/stats/ads|/ptracking\b|/adserver|/doubleclick|/ads/js/)",
    re.IGNORECASE,
)


WEBVIEW2_GPU_PERF_ARGS = (
    "--enable-gpu-rasterization --enable-zero-copy --ignore-gpu-blocklist "
    "--enable-accelerated-2d-canvas --enable-smooth-scrolling"
)

# Targeted WebView2 network filter patterns ONLY for ad/tracker hosts & endpoints.
# NEVER use wildcard "*" here: wildcard intercepts every clean image/video/GraphQL
# request across IPC + Python GIL and causes scroll stutter on heavy SPAs like X.com!
WEBVIEW2_AD_FILTER_PATTERNS: Tuple[str, ...] = (
    "*://*.doubleclick.net/*",
    "*://*.googlesyndication.com/*",
    "*://*.googleadservices.com/*",
    "*://*.googletagmanager.com/*",
    "*://*.google-analytics.com/*",
    "*://*.analytics.google.com/*",
    "*://*.adservice.google.com/*",
    "*://*.ads.twitter.com/*",
    "*://*.ads-twitter.com/*",
    "*://*.taboola.com/*",
    "*://*.outbrain.com/*",
    "*://*.criteo.com/*",
    "*://*.adnxs.com/*",
    "*://*.amazon-adsystem.com/*",
    "*://*.hotjar.com/*",
    "*://*.scorecardresearch.com/*",
    "*://*.quantserve.com/*",
    "*://*.pubmatic.com/*",
    "*://*.rubiconproject.com/*",
    "*://*.openx.net/*",
    "*://*.adsrvr.org/*",
    "*://*.moatads.com/*",
    "*://*.ads.tiktok.com/*",
    "*://*.ads.linkedin.com/*",
    "*://*/pagead/*",
    "*://*/api/stats/ads*",
)

try:
    from xl_html_shield import is_url_blocked_native as _c99_url_is_blocked
except Exception:
    _c99_url_is_blocked = None  # type: ignore


def should_block_webview_request(url: str) -> bool:
    """Fast, safe network-level ad/tracker filter for Live WebView2 tabs (C99 native fast-path)."""
    if not url:
        return False
    if _c99_url_is_blocked is not None:
        res = _c99_url_is_blocked(url)
        if res is not None:
            return res
    u = url.strip().lower()
    if not u.startswith(("http://", "https://")):
        return False
    parsed = urllib.parse.urlparse(u)
    host = (parsed.hostname or "").lower()
    if not host or host in ("127.0.0.1", "localhost") or host.endswith("githubassets.com"):
        return False
    try:
        from xeno_adblock import BLOCKED_HOST_TOKENS
        hosts = BLOCKED_HOST_TOKENS + _LIVE_AD_EXTRA_HOSTS
    except Exception:
        hosts = _LIVE_AD_EXTRA_HOSTS
    for tok in hosts:
        if host == tok or host.endswith("." + tok):
            return True
    if _LIVE_AD_PATH_RE.search(parsed.path or ""):
        return True
    return False


PALETTE_COMMANDS: List[Dict[str, str]] = [
    {"kind": "cmd", "id": "toggle_split", "label": "◫ Toggle Native Split-View (Ctrl+\\)", "keywords": "split side view dual"},
    {"kind": "cmd", "id": "open_pip", "label": "📺 Open Floating Picture-in-Picture (Ctrl+Shift+P)", "keywords": "pip video floating topmost"},
    {"kind": "cmd", "id": "sleep_tab", "label": "💤 Sleep Active Tab to XVM mmap", "keywords": "sleep hibernate ram xvm"},
    {"kind": "cmd", "id": "toggle_shield", "label": "🛡 Toggle Live WebView2 Network Adblock Shield", "keywords": "adblock shield tracker ads"},
    {"kind": "cmd", "id": "toggle_sidebar", "label": "☰ Toggle Arc Vertical Sidebar (Ctrl+B)", "keywords": "sidebar arc panel"},
    {"kind": "cmd", "id": "toggle_top_tabs", "label": "🗂 Toggle Top Tab Bar (Ctrl+Shift+U)", "keywords": "top tabs horizontal chrome strip bar"},
    {"kind": "cmd", "id": "extract_dom", "label": "⚡ Extract Live Logged-In DOM to XL+XVM Reader", "keywords": "extract reader dom xl xvm"},
    {"kind": "cmd", "id": "ws_perso", "label": "🏠 Switch Workspace → Perso", "keywords": "workspace perso profile"},
    {"kind": "cmd", "id": "ws_travail", "label": "💼 Switch Workspace → Travail", "keywords": "workspace travail work profile"},
    {"kind": "cmd", "id": "ws_dev", "label": "⚡ Switch Workspace → Dev", "keywords": "workspace dev code profile"},
    {"kind": "cmd", "id": "find_page", "label": "🔎 Find in Page (Ctrl+F)", "keywords": "find search page"},
    {"kind": "cmd", "id": "print_page", "label": "🖨 Print Page (Ctrl+P)", "keywords": "print pdf paper"},
    {"kind": "cmd", "id": "zoom_in", "label": "🔍 Zoom In (Ctrl++)", "keywords": "zoom in bigger"},
    {"kind": "cmd", "id": "zoom_out", "label": "🔍 Zoom Out (Ctrl+-)", "keywords": "zoom out smaller"},
    {"kind": "cmd", "id": "zoom_reset", "label": "🔍 Reset Zoom (Ctrl+0)", "keywords": "zoom reset 100"},
    {"kind": "cmd", "id": "open_settings", "label": "⚙ Settings (Ctrl+,)", "keywords": "settings preferences options"},
    {"kind": "cmd", "id": "open_permissions", "label": "🔒 Manage Site Permissions", "keywords": "permissions camera mic allow block site"},
    {"kind": "cmd", "id": "open_passwords", "label": "🔑 Encrypted Password Vault & Generator (Ctrl+Shift+M)", "keywords": "passwords vault autofill login credentials generator"},
    {"kind": "cmd", "id": "open_userscripts", "label": "🧩 Userscripts Manager (Ctrl+Shift+J)", "keywords": "userscripts extensions js customize"},
    {"kind": "cmd", "id": "open_sync", "label": "🔐 Encrypted E2EE Sync XSYNC2 (Ctrl+Shift+Y)", "keywords": "sync backup export import xsync encrypted"},
    {"kind": "cmd", "id": "clear_data", "label": "🧹 Clear Browsing Data (Ctrl+Shift+Delete)", "keywords": "clear delete history cache cookies browsing data"},
    {"kind": "cmd", "id": "open_history", "label": "🕘 History (Ctrl+H)", "keywords": "history visited"},
    {"kind": "cmd", "id": "open_downloads", "label": "⬇ Downloads (Ctrl+J)", "keywords": "downloads files"},
    {"kind": "cmd", "id": "private_tab", "label": "🕶 New Private Tab (Ctrl+Shift+N)", "keywords": "private incognito inprivate"},
    {"kind": "cmd", "id": "reopen_tab", "label": "↩ Reopen Closed Tab (Ctrl+Shift+T)", "keywords": "reopen undo close tab"},
    {"kind": "cmd", "id": "check_updates", "label": "⬆ Check for Updates", "keywords": "update upgrade release version"},
    {"kind": "cmd", "id": "toggle_fullscreen", "label": "⛶ Toggle Fullscreen (F11)", "keywords": "fullscreen f11 immersive"},
    {"kind": "cmd", "id": "open_ntp", "label": "✦ Open Speed Dial New Tab (xeno://newtab)", "keywords": "newtab speed dial obsidian home"},
    {"kind": "cmd", "id": "site_info", "label": "🛡 Site Info & Privacy Shield Popover", "keywords": "site info lock tls privacy shield pause"},
    {"kind": "cmd", "id": "force_dark", "label": "🌙 Toggle Force-Dark Mode (Ctrl+Shift+D)", "keywords": "dark mode theme force invert"},
    {"kind": "cmd", "id": "reading_list", "label": "📚 Reading List (Ctrl+Shift+R)", "keywords": "reading list later articles save"},
    {"kind": "cmd", "id": "domain_notes", "label": "📝 Domain Scratchpad Notes (Ctrl+Shift+E)", "keywords": "notes scratchpad markdown domain"},
    {"kind": "cmd", "id": "task_manager", "label": "📊 Tab Task Manager & Duplicates (Shift+Esc)", "keywords": "task manager memory ram duplicates sleep"},
    {"kind": "cmd", "id": "screenshot", "label": "📸 Capture Page Screenshot (Ctrl+Shift+S)", "keywords": "screenshot capture png image"},
    {"kind": "cmd", "id": "shortcuts_help", "label": "⌨ Keyboard Shortcuts Cheat-Sheet (Ctrl+/)", "keywords": "shortcuts help keys catalog"},
    {"kind": "cmd", "id": "bookmark_manager", "label": "⭐ Bookmark Folders Manager (Ctrl+Shift+O)", "keywords": "bookmarks folders manager tree"},
    {"kind": "cmd", "id": "paste_and_go", "label": "📋 Paste and Go (Ctrl+Shift+V)", "keywords": "paste go clipboard url"},
    {"kind": "cmd", "id": "session_snapshots", "label": "💾 Named Session Snapshots", "keywords": "session snapshots save restore workspace"},
    {"kind": "cmd", "id": "media_hub", "label": "🎵 Media Controls Hub (Audio Tabs)", "keywords": "media audio mute playing sound hub"},
    {"kind": "cmd", "id": "qr_share", "label": "▣ Share Page via QR Code", "keywords": "qr code share mobile scan link"},
    {"kind": "cmd", "id": "closed_tabs_picker", "label": "↺ Recently Closed Tabs Picker (Ctrl+Shift+H)", "keywords": "closed tabs restore reopen history picker"},
    {"kind": "cmd", "id": "open_diagnostics", "label": "🩺 Open System Diagnostics (xeno://diagnostics)", "keywords": "diagnostics health system info status"},
    {"kind": "cmd", "id": "export_diagnostics", "label": "📦 Export Anonymized Diagnostics (.zip)", "keywords": "diagnostics export zip support bundle anonymized logs"},
    {"kind": "cmd", "id": "manage_workspaces", "label": "🗂 Manage Custom Workspaces (Add / Rename)", "keywords": "workspace custom add rename create manage"},
    {"kind": "cmd", "id": "dev_tools", "label": "🧰 Offline Dev Tools (JWT / Base64 / JSON / XML)", "keywords": "devtools jwt base64 json xml format decode encode"},
    {"kind": "cmd", "id": "offline_reader", "label": "📖 Offline Vault Reader (P4 XL-Engine · xeno://offline · Rust Ctrl+Alt+R)", "keywords": "offline reader vault xl cache p4 ctrl+alt+r"},
    {"kind": "cmd", "id": "verify_integrity", "label": "🔐 Verify Host DLL/Module Integrity (SHA-256)", "keywords": "integrity sha256 manifest verify dll security"},
    {"kind": "cmd", "id": "privacy_summary", "label": "🛡 Privacy & Shield Toggles Summary", "keywords": "privacy cookie fingerprint burn ephemeral summary"},
    {"kind": "cmd", "id": "domain_switcher", "label": "🌐 Quick Domain Tab Switcher (Ctrl+Shift+G)", "keywords": "domain switcher tabs group filter ctrl+shift+g"},
    {"kind": "cmd", "id": "unified_search", "label": "🔎 Unified Knowledge Search (Bookmarks / List / Notes / History)", "keywords": "unified search knowledge bookmarks notes reading history"},
    {"kind": "cmd", "id": "profiles_manager", "label": "👤 Profiles Manager (Multi-Profile)", "keywords": "profiles manager multi switch create"},
    {"kind": "cmd", "id": "cold_start_report", "label": "⏱ Cold-Start Profiler & Telemetry Report", "keywords": "cold start profiler boot latency telemetry"},
    {"kind": "cmd", "id": "crash_dumps", "label": "🧯 Crash Reports Ring-Buffer", "keywords": "crash dump ring buffer diagnostics logs"},
    {"kind": "cmd", "id": "page_transforms", "label": "✨ Safe Page Transforms (Readable / Print / Outline)", "keywords": "page transform readable contrast sticky outline print"},
    {"kind": "cmd", "id": "export_profile", "label": "📤 Export Portable Profile (.zip)", "keywords": "export portable profile zip backup migrate"},
]

if _V11_COMMAND_CATALOG or _V12_COMMAND_CATALOG:
    _existing_pal_ids = {c["id"] for c in PALETTE_COMMANDS}
    for _ext_cmd in (*_V11_COMMAND_CATALOG, *_V12_COMMAND_CATALOG):
        if _ext_cmd["id"] not in _existing_pal_ids:
            PALETTE_COMMANDS.append(dict(_ext_cmd))
            _existing_pal_ids.add(_ext_cmd["id"])


def build_command_palette_results(
    query: str,
    workspace_tabs: Dict[str, List[Dict[str, Any]]],
    history_hits: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Merge instant calc answers, open tabs across workspaces, XPv4 semantic history, and quick commands."""
    q = (query or "").strip().lower()
    out: List[Dict[str, Any]] = []

    # 0. Instant math / base / percent / unit calculator (#203)
    if q:
        instant = eval_instant_answer(query)
        if instant is not None:
            out.append({
                "kind": "calc",
                "result": instant["result"],
                "expression": instant["expression"],
                "label": f"= {instant['result']}   [{instant['kind']} · {instant['expression']}]",
            })

    # 1. Matching open/sleeping tabs across all workspaces
    for ws_id, tlist in workspace_tabs.items():
        for idx, t in enumerate(tlist):
            title = str(t.get("title") or t.get("url") or "Tab")
            url = str(t.get("url") or "")
            if not q or q in title.lower() or q in url.lower() or q in ws_id:
                icon = "💤" if t.get("sleeping") else "⬡"
                out.append({
                    "kind": "tab",
                    "ws_id": ws_id,
                    "idx": idx,
                    "url": url,
                    "label": f"{icon} [{ws_id.upper()}] {title[:42]} — {url[:44]}",
                })

    # 2. XPv4 semantic history hits
    for h in (history_hits or [])[:6]:
        u = str(h.get("url") or "")
        if not u:
            continue
        hit_title = str(h.get("title") or u)
        score = float(h.get("score", 0.0))
        out.append({
            "kind": "history",
            "url": u,
            "label": f"⚡ XPv4 ({score:.2f}) {hit_title[:42]} — {u[:44]}",
        })

    # 3. Quick commands
    for c in PALETTE_COMMANDS:
        if not q or q in c["label"].lower() or q in c["keywords"]:
            out.append(dict(c))

    # 4. Direct URL / Google search fallback if query is non-empty
    if q:
        out.append({
            "kind": "navigate",
            "url": _normalize_nav_url(query),
            "label": f"🌐 Ouvrir / Rechercher : {query}",
        })

    return out[:18]


def save_session_tabs(
    path: str,
    urls: List[str],
    active_idx: int,
    local_prefix: str = "",
    clean_exit: bool = True,
) -> None:
    fake_tabs = [{"url": u, "private": False} for u in urls]
    cleaned, remapped = filter_session_tabs(fake_tabs, local_prefix=local_prefix, active_idx=active_idx)
    _atomic_write_json(path, {"urls": cleaned, "active": remapped, "clean_exit": bool(clean_exit)}, indent=2)


def load_session_state(path: str) -> Tuple[List[str], int]:
    if not os.path.isfile(path):
        return [], 0
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return [], 0
        raw_urls = data.get("urls")
        urls = (
            [str(u) for u in raw_urls if isinstance(u, str) and u.startswith(("http://", "https://"))][:24]
            if isinstance(raw_urls, list)
            else []
        )
        try:
            active = int(data.get("active") or 0)
        except (TypeError, ValueError):
            active = 0
        if urls:
            active = max(0, min(len(urls) - 1, active))
        else:
            active = 0
        return urls, active
    except Exception:
        return [], 0


def load_session_clean_exit(path: str) -> bool:
    if not os.path.isfile(path):
        return True
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return True
        return bool(data.get("clean_exit", True))
    except Exception:
        return True


def load_session_tabs(path: str) -> List[str]:
    return load_session_state(path)[0]


def run_unified_win32_host(
    local_server_url: str,
    profile_dir: str,
    profile_name: str = "default",
    open_url: str = "",
    api_token: str = "",
) -> bool:
    """Launch the unified multi-workspace native Win32 + WebView2 host on a dedicated .NET STA thread."""
    if sys.platform != "win32":
        return False
    dpi_mode = enable_hidpi_awareness()
    print(f"[xeno-host] HiDPI mode = {dpi_mode}", flush=True)
    try:
        import clr
        import webview

        libdir = os.path.join(os.path.dirname(webview.__file__), "lib")
        core_dll = os.path.join(libdir, "Microsoft.Web.WebView2.Core.dll")
        wf_dll = os.path.join(libdir, "Microsoft.Web.WebView2.WinForms.dll")
        if not (os.path.isfile(core_dll) and os.path.isfile(wf_dll)):
            return False

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        clr.AddReference(core_dll)
        clr.AddReference(wf_dll)
        import System
    except Exception as exc:
        print(f"[xeno-host v6.3] Native WinForms/WebView2 host unavailable ({exc})", flush=True)
        return False

    result = [False]

    def _sta_entry() -> None:
        try:
            result[0] = _run_unified_win32_host_sta(
                local_server_url,
                profile_dir,
                profile_name,
                open_url,
                api_token=api_token,
            )
        except Exception as exc:
            print(f"[xeno-host v6.3] STA host crashed: {exc}", flush=True)

    # WebView2 CoreWebView2Environment.CreateAsync REQUIRES an STA COM apartment (prevents RPC_E_CHANGED_MODE).
    sta = System.Threading.Thread(System.Threading.ThreadStart(_sta_entry))
    sta.SetApartmentState(System.Threading.ApartmentState.STA)
    sta.Start()
    sta.Join()
    return result[0]


def _run_unified_win32_host_sta(
    local_server_url: str,
    profile_dir: str,
    profile_name: str = "default",
    open_url: str = "",
    api_token: str = "",
) -> bool:
    """Runs inside a dedicated .NET STA thread."""
    try:
        import System
        from System.Drawing import Bitmap, Color, ContentAlignment, Font, FontStyle, Icon, Point, Size
        from System.IO import MemoryStream
        from System.Windows.Forms import (
            Application,
            AutoScaleMode,
            BorderStyle,
            Button,
            CheckBox,
            Clipboard,
            ComboBox,
            ComboBoxStyle,
            ContextMenuStrip,
            Cursors,
            DialogResult,
            DockStyle,
            DragDropEffects,
            FlatStyle,
            FlowDirection,
            FlowLayoutPanel,
            Form,
            FormBorderStyle,
            FormStartPosition,
            FormWindowState,
            Keys,
            Label,
            ListBox,
            MessageBox,
            MessageBoxButtons,
            MessageBoxDefaultButton,
            MessageBoxIcon,
            MouseButtons,
            Orientation,
            Padding,
            Panel,
            PictureBox,
            PictureBoxSizeMode,
            Screen,
            ScrollBars,
            SplitContainer,
            TextBox,
            TextImageRelation,
            Timer,
            ToolStripMenuItem,
            ToolStripSeparator,
            ToolTip,
        )
        from Microsoft.Web.WebView2.Core import (
            CoreWebView2ContextMenuItemKind,
            CoreWebView2Environment,
            CoreWebView2WebResourceContext,
        )
        from Microsoft.Web.WebView2.WinForms import WebView2
    except Exception as exc:
        print(f"[xeno-host v6.3] STA import failed ({exc})", flush=True)
        return False

    try:
        from Microsoft.Web.WebView2.Core import CoreWebView2EnvironmentOptions
    except Exception:
        CoreWebView2EnvironmentOptions = None

    os.makedirs(profile_dir, exist_ok=True)
    cold_start_profiler: Any = create_cold_start_profiler()
    if cold_start_profiler is not None:
        try:
            cold_start_profiler.mark("init")
        except Exception:
            pass
    try:
        run_startup_cache_sweep(profile_dir)
    except Exception:
        pass
    crash_ring: Any = None
    json_logger: Any = None
    ui_watchdog: Any = None
    preview_favicon_pool: Any = None
    typography_store: Any = None
    identity_store: Any = None
    domain_ua_store: Any = None
    protocol_registry: Any = None
    tab_mem_monitor: Any = None
    profile_mgr: Any = None
    bounce_detector: Any = None
    phish_allowlist: Any = None
    tor_mgr: Any = None
    try:
        crash_ring = create_crash_ring_buffer(os.path.join(profile_dir, "crashes"))
        json_logger = create_structured_logger(os.path.join(profile_dir, "logs"))
        ui_watchdog = create_ui_heartbeat_watchdog()
        preview_favicon_pool = create_preview_favicon_pool()
        typography_store = create_site_typography_store(os.path.join(profile_dir, "typography.json"))
        identity_store = create_identity_profile_store(os.path.join(profile_dir, "identities.json"))
        domain_ua_store = create_domain_ua_store(os.path.join(profile_dir, "domain_ua.json"))
        protocol_registry = create_protocol_handler_registry(os.path.join(profile_dir, "protocol_handlers.json"))
        tab_mem_monitor = create_tab_memory_watermark_monitor()
        profile_mgr = create_profile_manager(os.path.dirname(profile_dir) or profile_dir)
        bounce_detector = create_bounce_tracking_detector()
        phish_allowlist = create_phishing_allowlist_store(os.path.join(profile_dir, "phishing_allowlist.json"))
        tor_mgr = create_tor_lifecycle_manager(profile_dir)
    except Exception as exc:
        print(f"[xeno-host] v10 store init partial: {exc}", flush=True)
    session_end_drained: List[bool] = [False]
    high_contrast_active = detect_high_contrast_mode()
    if high_contrast_active:
        print("[xeno-host] High-contrast theme detected (#88)", flush=True)
    _ = (identity_store, domain_ua_store, protocol_registry, tab_mem_monitor, profile_mgr, tor_mgr)
    if cold_start_profiler is not None:
        try:
            cold_start_profiler.mark("stores")
        except Exception:
            pass
    host_prefs = load_host_prefs(profile_dir)
    try:
        from xeno_daily_driver import DailyDriverStore
        daily: Any = DailyDriverStore(profile_dir)
    except Exception as exc:
        daily = None
        print(f"[xeno-host] daily-driver store disabled: {exc}", flush=True)

    _netprof: Any = None
    try:
        import xeno_network_profile as _netprof
    except Exception as exc:
        _netprof = None
        print(f"[xeno-host] xeno_network_profile unavailable: {exc}", flush=True)

    _gsub_shield: Any = None
    try:
        import xeno_gsub_shield as _gsub_shield
    except Exception:
        _gsub_shield = None

    from xeno_password_vault import (
        PasswordVault,
        audit_vault_entries,
        build_autofill_login_js,
        export_csv,
        generate_strong_password,
        generate_totp,
        import_csv,
        totp_seconds_remaining,
    )

    pw_vault = PasswordVault(profile_dir)
    vault_session_lock: Any = create_vault_session_lock(idle_seconds=300.0)
    history_sqlite_holder: List[Any] = [None]
    try:
        history_sqlite_holder[0] = open_history_sqlite(profile_dir)
    except Exception as exc:
        print(f"[xeno-host] SQLite WAL+FTS5 history init error: {exc}", flush=True)

    adblock_engine: Any = None
    if _AdblockEngineCls is not None:
        try:
            adblock_engine = _AdblockEngineCls(state_path=os.path.join(profile_dir, "adblock_v2.json"))
        except Exception as exc:
            print(f"[xeno-host] AdblockEngine v2 init error: {exc}", flush=True)

    burn_registry: Any = None
    try:
        burn_registry = create_burn_on_close_registry()
    except Exception as exc:
        print(f"[xeno-host] BurnOnCloseRegistry init error: {exc}", flush=True)

    reading_list_store: Any = (
        _ReadingListStoreCls(storage_path=os.path.join(profile_dir, "reading_list.json"))
        if _ReadingListStoreCls is not None
        else None
    )
    domain_notes_store: Any = (
        _DomainNotesStoreCls(storage_path=os.path.join(profile_dir, "domain_notes.json"))
        if _DomainNotesStoreCls is not None
        else None
    )
    session_snapshots_store: Any = (
        _SessionSnapshotStoreCls(storage_path=os.path.join(profile_dir, "session_snapshots.json"))
        if _SessionSnapshotStoreCls is not None
        else None
    )
    bookmark_tree_store: Any = None
    if _BookmarkFolderTreeCls is not None:
        try:
            bm_tree_path = os.path.join(profile_dir, "bookmark_tree.json")
            bm_existed = os.path.isfile(bm_tree_path)
            bookmark_tree_store = _BookmarkFolderTreeCls(storage_path=bm_tree_path)
            if not bm_existed:
                for _wdef in WORKSPACE_DEFS:
                    _wid_m = str(_wdef["id"])
                    _flat_bms = load_workspace_bookmarks(profile_dir, _wid_m)
                    bookmark_tree_store.migrate_flat_bookmarks(_flat_bms, default_folder_name=_wid_m.capitalize())
        except Exception as exc:
            print(f"[xeno-host] BookmarkFolderTree init error: {exc}", flush=True)

    from xeno_userscripts import UserScriptStore, wrap_userscript_js

    userscripts = UserScriptStore(profile_dir)

    phish_bypass_hosts: set[str] = set()
    ipc_server_holder: List[Any] = [None]

    _clean_api_token = (api_token or "").strip()

    def _api_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        hdrs: Dict[str, str] = dict(extra or {})
        if _clean_api_token:
            hdrs["X-Xeno-Token"] = _clean_api_token
        return hdrs

    def _ws_network_profile(ws_id: str) -> Any:
        if _netprof is None or daily is None or not hasattr(_netprof, "load_network_profile"):
            return None
        try:
            return _netprof.load_network_profile(daily, ws_id)
        except Exception as exc:
            print(f"[xeno-host] load_network_profile({ws_id}) error: {exc}", flush=True)
            return None

    def _ws_persist_allowed(ws_id: str) -> bool:
        if _netprof is None or daily is None or not hasattr(_netprof, "should_persist_data"):
            return False
        prof = _ws_network_profile(ws_id)
        if prof is None:
            return False
        try:
            return bool(_netprof.should_persist_data(prof))
        except Exception:
            return False

    def _is_onion_target(url: str) -> bool:
        if _netprof is not None and hasattr(_netprof, "is_onion_url"):
            try:
                return bool(_netprof.is_onion_url(url))
            except Exception:
                return True
        try:
            h = (urllib.parse.urlparse(url or "").hostname or "").rstrip(".").lower()
            return h.endswith(".onion")
        except ValueError:
            return True

    def _check_onion_nav(url: str, ws_id: str) -> Tuple[bool, str]:
        if _netprof is None or daily is None or not hasattr(_netprof, "check_onion_navigation"):
            return False, "Network privacy profile unavailable; navigation blocked (fail-closed)."
        prof = _ws_network_profile(ws_id)
        if prof is None:
            return False, f"Network profile for workspace '{ws_id}' unavailable; navigation blocked (fail-closed)."
        try:
            res = _netprof.check_onion_navigation(url, prof)
        except Exception as exc:
            return False, f"Onion navigation blocked: {exc}"
        if isinstance(res, tuple) and len(res) >= 1:
            return bool(res[0]), str(res[1] if len(res) > 1 else "")
        if isinstance(res, dict):
            ok = bool(res.get("allowed", res.get("ok", False)))
            return ok, str(res.get("reason") or res.get("error") or "")
        if isinstance(res, bool):
            return res, ""
        return False, "Unexpected onion navigation check result (fail-closed)."

    c_bg = Color.FromArgb(6, 7, 10)
    c_bar = Color.FromArgb(13, 16, 23)
    c_side = Color.FromArgb(9, 11, 16)
    c_btn = Color.FromArgb(22, 26, 36)
    c_active = Color.FromArgb(36, 30, 18)
    c_brass = Color.FromArgb(242, 201, 125)
    c_cyan = Color.FromArgb(56, 189, 248)
    c_emerald = Color.FromArgb(52, 211, 153)
    c_amber = Color.FromArgb(245, 158, 11)
    c_text = Color.FromArgb(243, 239, 230)
    c_muted = Color.FromArgb(139, 147, 167)

    f_ui = Font("Segoe UI", 9.0, FontStyle.Bold)
    f_small = Font("Segoe UI", 8.0, FontStyle.Regular)
    f_mono = Font("Consolas", 10.0, FontStyle.Regular)

    try:
        Application.EnableVisualStyles()
        Application.SetCompatibleTextRenderingDefault(False)
    except Exception:
        pass

    form = Form()
    form.AutoScaleMode = getattr(AutoScaleMode, "None")
    dpi_scale = 1.0
    try:
        _windll = getattr(ctypes, "windll", None)
        if _windll is not None:
            sys_dpi = int(_windll.user32.GetDpiForSystem())
            if sys_dpi >= 96:
                dpi_scale = float(sys_dpi) / 96.0
    except Exception:
        try:
            dpi_scale = max(1.0, float(form.DeviceDpi) / 96.0)
        except Exception:
            dpi_scale = 1.0
    print(f"[xeno-host] DPI scale = {dpi_scale:.2f}x", flush=True)

    def px(v: int) -> int:
        return int(round(v * dpi_scale))

    form.Text = f"XENO-Browser {XENO_CURRENT_VERSION} — Unified Native Host · HiDPI · C99 Shield · Arc Workspaces [{profile_name}]"
    form.MinimumSize = Size(px(900), px(580))
    form.StartPosition = FormStartPosition.CenterScreen
    form.WindowState = FormWindowState.Normal
    try:
        _work_areas = [
            (int(s.WorkingArea.X), int(s.WorkingArea.Y), int(s.WorkingArea.Width), int(s.WorkingArea.Height))
            for s in Screen.AllScreens
        ]
    except Exception:
        try:
            _wa0 = Screen.PrimaryScreen.WorkingArea
            _work_areas = [(int(_wa0.X), int(_wa0.Y), int(_wa0.Width), int(_wa0.Height))]
        except Exception:
            _work_areas = [(0, 0, px(1440), px(900))]
    try:
        _wb = dict(host_prefs.get("window_bounds") or {})
        if not _wb.get("width"):
            _wb["width"] = px(1440)
        if not _wb.get("height"):
            _wb["height"] = px(900)
        _clamped = clamp_window_bounds(_wb, _work_areas, min_w=px(900), min_h=px(580))
        form.Size = Size(_clamped["width"], _clamped["height"])
        if _clamped["x"] is not None and _clamped["y"] is not None:
            form.StartPosition = FormStartPosition.Manual
            form.Location = Point(_clamped["x"], _clamped["y"])
        if _clamped["maximized"]:
            form.WindowState = FormWindowState.Maximized
    except Exception:
        form.Size = Size(px(1440), px(900))
    form.BackColor = c_bg
    form.ForeColor = c_text
    form.KeyPreview = True
    form.HandleCreated += lambda _s2, _e2: _apply_dwm_dark_to_hwnd(int(form.Handle.ToInt64()))

    from xeno_icons import (
        COLOR_AMBER,
        COLOR_BRASS,
        COLOR_CYAN,
        COLOR_EMERALD,
        COLOR_MUTED,
        COLOR_TEXT,
        FaviconStore,
        render_vector_icon_png,
    )

    fav_store = FaviconStore(os.path.join(profile_dir, "favicons"))
    _vec_bmp_cache: Dict[str, Any] = {}
    _fav_bmp_cache: "OrderedDict[str, Any]" = OrderedDict()
    _retired_bmps: List[Any] = []
    _fav_inflight: Dict[str, List[Any]] = {}
    _MAX_FAV_BMP_CACHE = 256

    def _fav_cache_get(key: str) -> Any:
        bmp = _fav_bmp_cache.get(key)
        if bmp is not None:
            _fav_bmp_cache.move_to_end(key)
        return bmp

    def _fav_cache_put(key: str, bmp: Any, *, replace: bool = False) -> Any:
        if bmp is None:
            return None
        old = _fav_bmp_cache.get(key)
        if old is not None and old is not bmp:
            if not replace:
                _fav_bmp_cache.move_to_end(key)
                try:
                    bmp.Dispose()
                except Exception:
                    pass
                return old
            _retired_bmps.append(old)
        _fav_bmp_cache[key] = bmp
        _fav_bmp_cache.move_to_end(key)
        while len(_fav_bmp_cache) > _MAX_FAV_BMP_CACHE:
            _ev_k, ev_bmp = _fav_bmp_cache.popitem(last=False)
            if ev_bmp is not None:
                _retired_bmps.append(ev_bmp)
        return bmp

    def _png_to_bmp(png_bytes: Optional[bytes]) -> Any:
        if not png_bytes:
            return None
        ms = None
        tmp = None
        try:
            ms = MemoryStream(png_bytes)
            tmp = Bitmap(ms)
            return Bitmap(tmp)
        except Exception:
            return None
        finally:
            if tmp is not None:
                try:
                    tmp.Dispose()
                except Exception:
                    pass
            if ms is not None:
                try:
                    ms.Dispose()
                except Exception:
                    pass

    def _vec_bmp(name: str, rgb: Tuple[int, int, int] = COLOR_TEXT, sz: int = 16) -> Any:
        key = f"vec:{name}:{rgb}:{sz}"
        if key in _vec_bmp_cache:
            return _vec_bmp_cache[key]
        bmp = _png_to_bmp(render_vector_icon_png(name, size=px(sz), color=rgb))
        if bmp is not None:
            _vec_bmp_cache[key] = bmp
        return bmp

    def _enable_double_buffer(ctrl: Any) -> None:
        try:
            from System.Reflection import BindingFlags
            prop = ctrl.GetType().GetProperty(
                "DoubleBuffered",
                BindingFlags.Instance | BindingFlags.NonPublic,
            )
            if prop is not None:
                prop.SetValue(ctrl, True, None)
        except Exception:
            pass

    @contextmanager
    def _freeze_redraw(ctrl: Any) -> Iterator[None]:
        hwnd = 0
        try:
            if ctrl is None or ctrl.IsDisposed:
                yield
                return
            ctrl.SuspendLayout()
            if sys.platform == "win32" and ctrl.IsHandleCreated:
                hwnd = int(ctrl.Handle.ToInt64())
                if hwnd:
                    ctypes.windll.user32.SendMessageW(ctypes.c_void_p(hwnd), 0x000B, 0, 0)
        except Exception:
            hwnd = 0
        try:
            yield
        finally:
            try:
                if ctrl is not None and not ctrl.IsDisposed:
                    if hwnd and sys.platform == "win32":
                        ctypes.windll.user32.SendMessageW(ctypes.c_void_p(hwnd), 0x000B, 1, 0)
                    ctrl.ResumeLayout(True)
                    ctrl.Invalidate(True)
            except Exception:
                pass

    root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    icon_keepalive: List[Any] = []
    png_path = os.path.join(root, "assets", "xeno_browser_icon.png")
    ico_path = os.path.join(root, "assets", "xeno_browser.ico")
    try:
        if os.path.isfile(png_path):
            _ibmp = Bitmap(png_path)
            icon_keepalive.append(_ibmp)
            form.Icon = Icon.FromHandle(_ibmp.GetHicon())
        elif os.path.isfile(ico_path):
            form.Icon = Icon(ico_path)
    except Exception:
        pass

    def make_btn(
        text: str,
        width: int = 72,
        fg: Any = None,
        bg: Any = None,
        height: int = 32,
        font: Any = None,
        align: Any = None,
        icon: Any = None,
    ) -> Any:
        b = Button()
        b.Text = text
        b.Width = px(width)
        b.Height = px(height)
        b.FlatStyle = FlatStyle.Flat
        b.FlatAppearance.BorderSize = 1
        b.FlatAppearance.BorderColor = Color.FromArgb(52, 46, 36)
        # FlatStyle.Flat defaults to light system hover/press fills, which look broken on a dark UI.
        b.FlatAppearance.MouseOverBackColor = Color.FromArgb(38, 44, 60)
        b.FlatAppearance.MouseDownBackColor = Color.FromArgb(52, 46, 36)
        b.BackColor = bg or c_btn
        b.ForeColor = fg or c_text
        b.Font = font or f_ui
        b.UseCompatibleTextRendering = False
        b.AutoEllipsis = True
        b.Margin = Padding(px(2), px(3), px(2), px(3))
        if icon is not None:
            b.Image = icon
            if text:
                # Image+text laid out as one centered unit; TextAlign=MiddleLeft would draw
                # the text under the icon (overlap).
                b.ImageAlign = ContentAlignment.MiddleCenter
                b.TextImageRelation = TextImageRelation.ImageBeforeText
                b.TextAlign = ContentAlignment.MiddleCenter
                b.Padding = Padding(px(4), 0, px(4), 0)
            else:
                b.ImageAlign = ContentAlignment.MiddleCenter
                b.Padding = Padding(0, 0, 0, 0)
        elif align is not None:
            b.TextAlign = align
        return b

    # --- Top Bar (Top Tabs + Nav + Bookmarks + 2px Progress) ---
    top_tabs_visible = [bool(host_prefs.get("top_tabs_visible", True))]
    bm_visible = [True]
    top_tab_scroll = [0]

    tab_tooltip = ToolTip()
    tab_tooltip.AutoPopDelay = 5000
    tab_tooltip.InitialDelay = 400
    tab_tooltip.ReshowDelay = 150
    tab_tooltip.ShowAlways = True

    top_panel = Panel()
    top_panel.Dock = DockStyle.Top
    top_panel.Height = px(compute_top_panel_height(top_tabs_visible[0], bm_visible[0]))
    top_panel.BackColor = c_bar

    top_tab_bar = Panel()
    top_tab_bar.Dock = DockStyle.Top
    top_tab_bar.Height = px(36)
    top_tab_bar.BackColor = c_bg
    top_tab_bar.Padding = Padding(px(6), px(4), px(6), px(0))
    top_tab_bar.Visible = top_tabs_visible[0]

    btn_top_ws = make_btn(
        WORKSPACE_SHORT_NAMES.get("perso", " Perso"),
        96,
        fg=c_brass,
        bg=c_side,
        height=28,
        font=f_small,
        icon=_vec_bmp(WORKSPACE_ICONS.get("perso", "ws_perso"), COLOR_BRASS, 14),
    )
    top_tabs_host = Panel()
    top_tabs_host.BackColor = c_bg
    top_tabs_host.Height = px(30)
    _enable_double_buffer(top_tab_bar)
    _enable_double_buffer(top_tabs_host)
    drop_indicator = Panel()
    drop_indicator.BackColor = c_brass
    drop_indicator.Size = Size(max(2, px(2)), px(26))
    drop_indicator.Visible = False
    top_tabs_host.Controls.Add(drop_indicator)
    btn_top_scroll_l = make_btn("‹", 24, fg=c_muted, bg=c_side, height=28, font=f_small)
    btn_top_scroll_l.Visible = False
    btn_top_scroll_r = make_btn("›", 24, fg=c_muted, bg=c_side, height=28, font=f_small)
    btn_top_scroll_r.Visible = False
    btn_top_new_tab = make_btn("", 30, fg=c_brass, bg=c_side, height=28, icon=_vec_bmp("plus", COLOR_BRASS, 13))

    for _tc in (btn_top_ws, top_tabs_host, btn_top_scroll_l, btn_top_scroll_r, btn_top_new_tab):
        top_tab_bar.Controls.Add(_tc)

    nav_bar = Panel()
    nav_bar.Dock = DockStyle.Top
    nav_bar.Height = px(44)
    nav_bar.BackColor = c_bar
    nav_bar.Padding = Padding(px(6), px(4), px(6), px(2))

    bm_strip = FlowLayoutPanel()
    bm_strip.Dock = DockStyle.Top
    bm_strip.Height = px(38)
    bm_strip.BackColor = c_side
    bm_strip.FlowDirection = FlowDirection.LeftToRight
    bm_strip.WrapContents = False
    bm_strip.Padding = Padding(px(8), px(3), px(8), px(3))
    _enable_double_buffer(bm_strip)

    load_bar = Panel()
    load_bar.Dock = DockStyle.Top
    load_bar.Height = max(2, px(2))
    load_bar.BackColor = c_bar

    btn_sidebar = make_btn("", 34, fg=c_brass, height=32, icon=_vec_bmp("sidebar", COLOR_BRASS, 15))
    btn_back = make_btn("", 32, height=32, icon=_vec_bmp("back", COLOR_TEXT, 14))
    btn_fwd = make_btn("", 32, height=32, icon=_vec_bmp("fwd", COLOR_TEXT, 14))
    btn_reload = make_btn("", 32, height=32, icon=_vec_bmp("reload", COLOR_TEXT, 14))

    lock_pic = PictureBox()
    lock_pic.Width = px(24)
    lock_pic.Height = px(30)
    lock_pic.SizeMode = PictureBoxSizeMode.CenterImage
    lock_pic.Margin = Padding(px(3), px(4), px(1), 0)
    lock_pic.Image = _vec_bmp("lock", COLOR_EMERALD, 15)
    lock_pic.Cursor = Cursors.Hand

    url_box = TextBox()
    url_box.Width = px(520)
    url_box.Height = px(30)
    url_box.BackColor = c_bg
    url_box.ForeColor = c_text
    url_box.BorderStyle = BorderStyle.FixedSingle
    url_box.Font = f_mono
    url_box.Margin = Padding(px(2), px(6), px(4), px(3))

    btn_zoom_badge = make_btn("", 50, fg=c_cyan, height=28, font=f_small)
    btn_zoom_badge.Visible = False
    btn_star = make_btn("", 32, fg=c_brass, height=32, icon=_vec_bmp("star", COLOR_BRASS, 14))
    btn_go = make_btn("GO", 42, fg=c_brass, height=32)
    btn_cmdk = make_btn(" K", 48, fg=c_brass, height=32, icon=_vec_bmp("cmdk", COLOR_BRASS, 13))
    btn_shield = make_btn(" 0", 58, fg=c_emerald, height=32, icon=_vec_bmp("shield", COLOR_EMERALD, 14))
    btn_split = make_btn(" Split", 72, fg=c_cyan, height=32, icon=_vec_bmp("split", COLOR_CYAN, 14))
    btn_pip = make_btn(" PiP", 66, fg=c_emerald, height=32, icon=_vec_bmp("pip", COLOR_EMERALD, 14))
    btn_extract = make_btn(" XL", 58, fg=c_cyan, height=32, icon=_vec_bmp("bolt", COLOR_CYAN, 14))
    btn_sleep = make_btn("", 34, fg=c_muted, height=32, icon=_vec_bmp("sleep", COLOR_MUTED, 14))
    btn_hub = make_btn(" Hub", 76, fg=c_brass, height=32, icon=_vec_bmp("hub", COLOR_BRASS, 14))
    btn_jingle = make_btn("", 32, fg=c_brass, height=32, icon=_vec_bmp("music", COLOR_BRASS, 14))

    for _tab_idx, (_a_ctrl, _a_name) in enumerate((
        (btn_top_ws, "Switch Workspace"),
        (btn_top_scroll_l, "Scroll Tabs Left"),
        (btn_top_scroll_r, "Scroll Tabs Right"),
        (btn_top_new_tab, "New Tab"),
        (btn_sidebar, "Toggle Sidebar"),
        (url_box, "Address Bar"),
        (btn_star, "Bookmark Page"),
        (btn_shield, "Adblock Shield"),
    )):
        apply_control_accessibility(_a_ctrl, _a_name, tab_stop=True, tab_index=_tab_idx)

    nav_left = [btn_sidebar, btn_back, btn_fwd, btn_reload, lock_pic]
    nav_right = [btn_zoom_badge, btn_star, btn_go, btn_cmdk, btn_shield, btn_split, btn_pip, btn_extract, btn_sleep, btn_hub, btn_jingle]

    for ctrl in (
        btn_sidebar, btn_back, btn_fwd, btn_reload, lock_pic,
        url_box, btn_zoom_badge, btn_star, btn_go, btn_cmdk, btn_shield, btn_split, btn_pip,
        btn_extract, btn_sleep, btn_hub, btn_jingle,
    ):
        nav_bar.Controls.Add(ctrl)

    top_panel.Controls.Add(load_bar)
    top_panel.Controls.Add(bm_strip)
    top_panel.Controls.Add(nav_bar)
    # LAST added DockStyle.Top sits at the very top of top_panel (Chrome-style tab strip above nav_bar).
    top_panel.Controls.Add(top_tab_bar)

    # --- Collapsible Arc-Style Vertical Sidebar ---
    sidebar_panel = Panel()
    sidebar_panel.Dock = DockStyle.Left
    sidebar_panel.Width = px(256)
    sidebar_panel.BackColor = c_side
    sidebar_panel.Padding = Padding(px(6), px(6), px(6), px(6))
    sidebar_panel.Visible = bool(host_prefs.get("sidebar_visible", True))

    ws_bar = FlowLayoutPanel()
    ws_bar.Dock = DockStyle.Top
    ws_bar.Height = px(40)
    ws_bar.BackColor = c_side
    ws_bar.FlowDirection = FlowDirection.LeftToRight
    ws_bar.WrapContents = False

    ws_header = Label()
    ws_header.Dock = DockStyle.Top
    ws_header.Height = px(26)
    ws_header.ForeColor = c_brass
    ws_header.Font = f_small
    ws_header.TextAlign = ContentAlignment.MiddleLeft
    ws_header.Text = "WORKSPACE · PERSO"

    sidebar_tabs_panel = FlowLayoutPanel()
    sidebar_tabs_panel.Dock = DockStyle.Fill
    sidebar_tabs_panel.BackColor = c_side
    sidebar_tabs_panel.FlowDirection = FlowDirection.TopDown
    sidebar_tabs_panel.WrapContents = False
    sidebar_tabs_panel.AutoScroll = True
    _enable_double_buffer(sidebar_tabs_panel)

    sidebar_footer = Panel()
    sidebar_footer.Dock = DockStyle.Bottom
    sidebar_footer.Height = px(82)
    sidebar_footer.BackColor = c_side
    sidebar_footer.Padding = Padding(0, px(4), 0, px(4))

    btn_new_tab_side = make_btn(" Nouvel onglet (Ctrl+T)", 238, fg=c_brass, bg=c_btn, height=34, icon=_vec_bmp("plus", COLOR_BRASS, 13))
    btn_new_tab_side.Dock = DockStyle.Top

    btn_autosleep = make_btn(" Auto-Sleep: 10m", 238, fg=c_cyan, bg=Color.FromArgb(16, 20, 30), height=34, font=f_small, icon=_vec_bmp("sleep", COLOR_CYAN, 13))
    btn_autosleep.Dock = DockStyle.Bottom

    sidebar_footer.Controls.Add(btn_new_tab_side)
    sidebar_footer.Controls.Add(btn_autosleep)

    sidebar_panel.Controls.Add(sidebar_tabs_panel)
    sidebar_panel.Controls.Add(ws_header)
    sidebar_panel.Controls.Add(ws_bar)
    sidebar_panel.Controls.Add(sidebar_footer)

    # --- Main SplitContainer (Primary Pane + Native Split-View Pane) ---
    split_container = SplitContainer()
    split_container.Dock = DockStyle.Fill
    split_container.Orientation = Orientation.Vertical
    split_container.BackColor = Color.FromArgb(42, 48, 64)
    split_container.SplitterWidth = max(4, px(4))
    split_container.Panel1.BackColor = c_bg
    split_container.Panel2.BackColor = c_bg
    split_container.Panel2Collapsed = True

    primary_host = Panel()
    primary_host.Dock = DockStyle.Fill
    primary_host.BackColor = c_bg
    split_container.Panel1.Controls.Add(primary_host)

    hover_bar = Label()
    hover_bar.Dock = DockStyle.Bottom
    hover_bar.Height = px(22)
    hover_bar.BackColor = Color.FromArgb(16, 20, 28)
    hover_bar.ForeColor = c_muted
    hover_bar.Font = f_small
    hover_bar.TextAlign = ContentAlignment.MiddleLeft
    hover_bar.Padding = Padding(px(8), 0, px(8), 0)
    hover_bar.AutoEllipsis = True
    hover_bar.Visible = False

    # Non-blocking Download Toast / Shelf Bar (#12)
    latest_dl_path = [""]
    download_shelf = Panel()
    download_shelf.Dock = DockStyle.Bottom
    download_shelf.Height = px(32)
    download_shelf.BackColor = Color.FromArgb(14, 18, 28)
    download_shelf.Padding = Padding(px(8), px(3), px(8), px(3))
    download_shelf.Visible = False

    btn_dl_dismiss = make_btn("×", 28, fg=c_muted, height=24, font=f_small)
    btn_dl_dismiss.Dock = DockStyle.Right
    btn_dl_open_folder = make_btn("Open Folder", 96, fg=c_cyan, height=24, font=f_small)
    btn_dl_open_folder.Dock = DockStyle.Right
    btn_dl_open_file = make_btn("Open File", 82, fg=c_emerald, height=24, font=f_small)
    btn_dl_open_file.Dock = DockStyle.Right
    lbl_dl_shelf = Label()
    lbl_dl_shelf.Dock = DockStyle.Fill
    lbl_dl_shelf.ForeColor = c_text
    lbl_dl_shelf.Font = f_small
    lbl_dl_shelf.TextAlign = ContentAlignment.MiddleLeft
    lbl_dl_shelf.AutoEllipsis = True
    lbl_dl_shelf.Text = ""

    download_shelf.Controls.Add(lbl_dl_shelf)
    download_shelf.Controls.Add(btn_dl_open_file)
    download_shelf.Controls.Add(btn_dl_open_folder)
    download_shelf.Controls.Add(btn_dl_dismiss)

    def _update_download_shelf(dl_path: str, state_label: str) -> None:
        if not dl_path:
            return
        latest_dl_path[0] = dl_path
        fname = os.path.basename(dl_path)
        st_low = str(state_label or "").lower()
        status_txt = "Completed" if "completed" in st_low else ("Interrupted" if "interrupted" in st_low else "Downloading…")
        icon_txt = "✓" if "completed" in st_low else ("!" if "interrupted" in st_low else "⬇")
        fg_col = c_emerald if "completed" in st_low else (c_amber if "interrupted" in st_low else c_cyan)

        def _apply_shelf() -> None:
            if download_shelf.IsDisposed:
                return
            lbl_dl_shelf.Text = f"{icon_txt} {fname} — {status_txt}"
            lbl_dl_shelf.ForeColor = fg_col
            download_shelf.Visible = True
            download_shelf.BringToFront()

        _ui_dispatch(form, _apply_shelf)

    def _dl_shelf_open_file(_s: Any = None, _e: Any = None) -> None:
        p = latest_dl_path[0]
        if not p:
            return
        try:
            if os.path.isfile(p):
                if is_dangerous_download_ext(p):
                    dl_audit = inspect_host_download(p)
                    dl_reasons = "\n".join(str(r) for r in (dl_audit.get("reasons") or []))
                    warn_detail = f"\n{dl_reasons}" if dl_reasons else ""
                    if MessageBox.Show(
                        f"This file triggered a security warning ({os.path.basename(p)}).{warn_detail}\n\nOpen it anyway?",
                        "XENO Security Warning",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Warning,
                    ) != DialogResult.Yes:
                        return
                _startfile = getattr(os, "startfile", None)
                if _startfile is not None:
                    _startfile(p)
        except Exception as exc:
            MessageBox.Show(str(exc), "XENO Downloads", MessageBoxButtons.OK, MessageBoxIcon.Warning)

    def _dl_shelf_open_folder(_s: Any = None, _e: Any = None) -> None:
        p = latest_dl_path[0]
        target_dir = os.path.dirname(p) if p else os.path.join(profile_dir, "downloads")
        try:
            os.makedirs(target_dir, exist_ok=True)
            _startfile = getattr(os, "startfile", None)
            if _startfile is not None:
                _startfile(target_dir)
        except Exception as exc:
            MessageBox.Show(str(exc), "XENO Downloads", MessageBoxButtons.OK, MessageBoxIcon.Warning)

    btn_dl_open_file.Click += _dl_shelf_open_file
    btn_dl_open_folder.Click += _dl_shelf_open_folder
    btn_dl_dismiss.Click += lambda _s, _e: setattr(download_shelf, "Visible", False)

    primary_host.Controls.Add(download_shelf)
    primary_host.Controls.Add(hover_bar)

    # Dark XENO In-Page Find Bar (Ctrl+F)
    find_bar = Panel()
    find_bar.Dock = DockStyle.Top
    find_bar.Height = px(36)
    find_bar.BackColor = Color.FromArgb(20, 24, 36)
    find_bar.Padding = Padding(px(8), px(5), px(8), px(5))
    find_bar.Visible = False

    find_box = TextBox()
    find_box.Width = px(220)
    find_box.Height = px(24)
    find_box.Location = Point(px(8), px(6))
    find_box.BackColor = c_bg
    find_box.ForeColor = c_text
    find_box.BorderStyle = BorderStyle.FixedSingle
    find_box.Font = f_mono

    find_case_sensitive = [False]
    find_use_regex = [False]

    btn_find_cs = make_btn("Aa", 34, fg=c_muted, height=26, font=f_small)
    btn_find_cs.Location = Point(px(234), px(5))
    btn_find_rx = make_btn(".*", 34, fg=c_muted, height=26, font=f_small)
    btn_find_rx.Location = Point(px(272), px(5))

    find_count_lbl = Label()
    find_count_lbl.Text = "0 / 0"
    find_count_lbl.Location = Point(px(312), px(7))
    find_count_lbl.Size = Size(px(86), px(22))
    find_count_lbl.ForeColor = c_muted
    find_count_lbl.Font = f_small
    find_count_lbl.TextAlign = ContentAlignment.MiddleCenter

    btn_find_prev = make_btn("▲", 32, fg=c_text, height=26, font=f_small)
    btn_find_prev.Location = Point(px(402), px(5))
    btn_find_next = make_btn("▼", 32, fg=c_text, height=26, font=f_small)
    btn_find_next.Location = Point(px(438), px(5))
    btn_find_close = make_btn("×", 28, fg=c_muted, height=26, font=f_small)
    btn_find_close.Location = Point(px(474), px(5))

    for _fc in (find_box, btn_find_cs, btn_find_rx, find_count_lbl, btn_find_prev, btn_find_next, btn_find_close):
        find_bar.Controls.Add(_fc)
    primary_host.Controls.Add(find_bar)

    find_timer = Timer()
    find_timer.Interval = 120

    # Non-blocking crash / "ask" session restore bar
    restore_bar = Panel()
    restore_bar.Dock = DockStyle.Top
    restore_bar.Height = px(36)
    restore_bar.BackColor = Color.FromArgb(24, 28, 40)
    restore_bar.Visible = False

    restore_lbl = Label()
    restore_lbl.Dock = DockStyle.Fill
    restore_lbl.ForeColor = c_brass
    restore_lbl.Font = f_small
    restore_lbl.TextAlign = ContentAlignment.MiddleLeft
    restore_lbl.Padding = Padding(px(12), 0, px(8), 0)

    restore_btns = FlowLayoutPanel()
    restore_btns.Dock = DockStyle.Right
    restore_btns.Width = px(240)
    restore_btns.FlowDirection = FlowDirection.RightToLeft
    restore_btns.WrapContents = False
    restore_btns.Padding = Padding(px(4), px(3), px(8), px(3))

    btn_restore_dismiss = make_btn("Dismiss", 80, fg=c_muted, height=26, font=f_small)
    btn_restore_go = make_btn("Restore tabs", 110, fg=c_emerald, height=26, font=f_small)
    restore_btns.Controls.Add(btn_restore_dismiss)
    restore_btns.Controls.Add(btn_restore_go)
    restore_bar.Controls.Add(restore_lbl)
    restore_bar.Controls.Add(restore_btns)

    # Non-intrusive Onion-Location notice bar (1-click open)
    onion_banner = Panel()
    onion_banner.Dock = DockStyle.Top
    onion_banner.Height = px(32)
    onion_banner.BackColor = Color.FromArgb(26, 20, 38)
    onion_banner.Visible = False
    onion_target_url = [""]

    onion_lbl = Label()
    onion_lbl.Dock = DockStyle.Fill
    onion_lbl.ForeColor = c_brass
    onion_lbl.Font = f_small
    onion_lbl.TextAlign = ContentAlignment.MiddleLeft
    onion_lbl.Padding = Padding(px(12), 0, px(8), 0)
    onion_lbl.Text = "Onion-Location available for this site."

    onion_btns = FlowLayoutPanel()
    onion_btns.Dock = DockStyle.Right
    onion_btns.Width = px(180)
    onion_btns.FlowDirection = FlowDirection.RightToLeft
    onion_btns.WrapContents = False
    onion_btns.Padding = Padding(px(4), px(2), px(8), px(2))

    btn_onion_close = make_btn("×", 28, fg=c_muted, height=24, font=f_small)
    btn_onion_open = make_btn("Open .onion", 110, fg=c_brass, height=24, font=f_small)
    onion_btns.Controls.Add(btn_onion_close)
    onion_btns.Controls.Add(btn_onion_open)
    onion_banner.Controls.Add(onion_lbl)
    onion_banner.Controls.Add(onion_btns)

    btn_onion_close.Click += lambda _s, _e: setattr(onion_banner, "Visible", False)

    def _on_onion_open(_s: Any = None, _e: Any = None) -> None:
        target_o = onion_target_url[0]
        onion_banner.Visible = False
        if target_o:
            add_tab(target_o, switch=True, ws_id=current_ws[0])

    btn_onion_open.Click += _on_onion_open

    # Secondary Split-View Chrome + WebView2 container
    split_top = FlowLayoutPanel()
    split_top.Dock = DockStyle.Top
    split_top.Height = px(32)
    split_top.BackColor = c_bar
    split_top.FlowDirection = FlowDirection.LeftToRight
    split_top.WrapContents = False
    split_top.Padding = Padding(px(4), px(2), px(4), px(2))

    split_url_box = TextBox()
    split_url_box.Width = px(320)
    split_url_box.Height = px(24)
    split_url_box.BackColor = c_bg
    split_url_box.ForeColor = c_text
    split_url_box.BorderStyle = BorderStyle.FixedSingle
    split_url_box.Font = f_mono
    split_url_box.Text = "https://x.com/"

    btn_split_go = make_btn("GO", 38, fg=c_cyan, height=24)
    btn_split_close = make_btn("×", 28, fg=c_muted, height=24)
    split_top.Controls.Add(split_url_box)
    split_top.Controls.Add(btn_split_go)
    split_top.Controls.Add(btn_split_close)

    split_wv_host = Panel()
    split_wv_host.Dock = DockStyle.Fill
    split_wv_host.BackColor = c_bg
    split_container.Panel2.Controls.Add(split_wv_host)
    split_container.Panel2.Controls.Add(split_top)

    # Add to form in proper Dock order
    form.Controls.Add(split_container)
    form.Controls.Add(sidebar_panel)
    form.Controls.Add(onion_banner)
    form.Controls.Add(restore_bar)
    form.Controls.Add(top_panel)

    # --- Runtime State ---
    env_lock = threading.RLock()
    env_cache: Dict[str, Any] = {}
    env_waiters: Dict[str, List[Any]] = {}
    env_create_in_flight = [False]
    env_pending_queue: List[str] = []
    dl_lock = threading.Lock()
    active_downloads: Dict[str, Any] = {}
    pending_restore: Dict[str, Any] = {"ws_id": "", "urls": [], "active": 0}
    workspace_tabs: Dict[str, List[Dict[str, Any]]] = {w["id"]: [] for w in WORKSPACE_DEFS}
    workspace_active: Dict[str, int] = {w["id"]: 0 for w in WORKSPACE_DEFS}
    current_ws = [host_prefs.get("active_workspace", "perso")]
    if current_ws[0] not in workspace_tabs:
        current_ws[0] = "perso"

    is_fullscreen = [False]
    zen_state = create_host_zen_mode_state(enabled=bool(host_prefs.get("zen_mode", False)))
    mru_stack = create_host_mru_tab_stack()
    pomodoro_timer = create_host_pomodoro_timer()
    pin_opacity_cfg = create_host_window_pin_opacity(
        always_on_top=bool(host_prefs.get("always_on_top", False)),
        opacity=int(host_prefs.get("window_opacity", 100)),
    )
    active_theme = [str(host_prefs.get("theme", "obsidian"))]
    rtl_ui_enabled = [bool(host_prefs.get("rtl_ui", False))]
    host_closing = [False]
    ws_icon_cache: Dict[str, Any] = {}
    manual_fs = [False]
    element_fs = [False]
    split_open = [False]
    shield_enabled = [True]
    shield_blocked = [0]
    blocked_by_origin: Dict[str, int] = {}
    tracker_stripped_total = [0]
    tracker_stripped_by_origin: Dict[str, int] = {}
    force_dark_origins: set[str] = set(host_prefs.get("force_dark_origins") or [])
    strip_trackers_enabled = [bool(host_prefs.get("strip_tracking_params", True))]
    mute_background_tabs_enabled = [bool(host_prefs.get("mute_background_tabs", False))]
    fingerprint_guard_enabled = [bool(host_prefs.get("fingerprint_guard", DEFAULT_FINGERPRINT_GUARD))]
    cookie_auto_reject_enabled = [bool(host_prefs.get("cookie_auto_reject", DEFAULT_COOKIE_AUTO_REJECT))]
    security_headers_by_origin: Dict[str, Dict[str, str]] = {}
    vault_totp_secrets: Dict[str, str] = {}
    split_wv_holder: Dict[str, Any] = {"wv": None, "ws": None}
    pip_forms: List[Any] = []
    layout_timers: List[Any] = []
    ws_buttons: Dict[str, Any] = {}
    closed_tabs: List[Dict[str, Any]] = []
    _next_tab_id = [1]

    def _alloc_tab_id() -> int:
        tid = _next_tab_id[0]
        _next_tab_id[0] = tid + 1
        return tid

    top_tab_widgets: Dict[int, Dict[str, Any]] = {}
    side_tab_widgets: Dict[int, Dict[str, Any]] = {}
    locked_tab_width: List[Optional[int]] = [None]
    last_normal_tab_width: List[int] = [px(160)]
    mid_down_tab_id: List[Optional[int]] = [None]
    _dirty_tabs: Dict[int, Dict[str, Any]] = {}
    _refresh_timer = Timer()
    _refresh_timer.Interval = 50
    _refresh_pending = [False]

    def _flush_sidebar_refresh(_s: Any = None, _e: Any = None) -> None:
        if form.IsDisposed:
            return
        _refresh_timer.Stop()
        _refresh_pending[0] = False
        if _dirty_tabs:
            to_update = list(_dirty_tabs.values())
            _dirty_tabs.clear()
            for t_upd in to_update:
                if t_upd.get("ws_id") == current_ws[0]:
                    _update_single_tab_widget(t_upd)
        else:
            refresh_sidebar_tabs()

    _refresh_timer.Tick += _flush_sidebar_refresh

    def schedule_tab_update(tab: Dict[str, Any]) -> None:
        # In-place update for title/audio/loading changes: zero sibling rebuild!
        tid = int(tab.get("id") or 0)
        if tid:
            _dirty_tabs[tid] = tab
            if not _refresh_pending[0]:
                _refresh_pending[0] = True
                _refresh_timer.Start()

    def schedule_sidebar_refresh() -> None:
        if not _refresh_pending[0]:
            _refresh_pending[0] = True
            _refresh_timer.Start()

    def _cur_tabs() -> List[Dict[str, Any]]:
        return workspace_tabs[current_ws[0]]

    def _cur_idx() -> int:
        return workspace_active[current_ws[0]]

    def _set_cur_idx(val: int) -> None:
        workspace_active[current_ws[0]] = val

    def _ws_accent_color(ws_id: str) -> Any:
        r, g, b = get_workspace_def(ws_id)["accent_rgb"]
        return Color.FromArgb(r, g, b)

    def _ui_dispatch(ctrl: Any, fn: Any) -> bool:
        try:
            if ctrl is None or ctrl.IsDisposed or not ctrl.IsHandleCreated:
                return False
            if ctrl.InvokeRequired:
                def _run_safely() -> None:
                    try:
                        if not ctrl.IsDisposed:
                            fn()
                    except Exception as inner_exc:
                        print(f"[xeno-host] ui_dispatch callback error: {inner_exc}", flush=True)
                ctrl.BeginInvoke(System.Action(_run_safely))
            else:
                fn()
            return True
        except Exception as exc:
            print(f"[xeno-host] ui_dispatch error: {exc}", flush=True)
            return False

    def _ui_dispatch_async(ctrl: Any, fn: Any) -> bool:
        try:
            if ctrl is None or ctrl.IsDisposed or not ctrl.IsHandleCreated:
                return False

            def _run_safely() -> None:
                try:
                    if not ctrl.IsDisposed:
                        fn()
                except Exception as inner_exc:
                    print(f"[xeno-host] ui_dispatch_async callback error: {inner_exc}", flush=True)

            ctrl.BeginInvoke(System.Action(_run_safely))
            return True
        except Exception as exc:
            print(f"[xeno-host] ui_dispatch_async error: {exc}", flush=True)
            return False

    def _clear_and_dispose(panel: Any) -> None:
        try:
            children = list(panel.Controls)
        except Exception:
            children = []
        try:
            panel.Controls.Clear()
        except Exception:
            pass
        for child in children:
            try:
                cms = getattr(child, "ContextMenuStrip", None)
                if cms is not None and not cms.IsDisposed:
                    cms.Dispose()
            except Exception:
                pass
            try:
                if child is not None and not child.IsDisposed:
                    child.Dispose()
            except Exception:
                pass

    def _build_current_ntp_html() -> str:
        ws_id = current_ws[0]
        bms = load_workspace_bookmarks(profile_dir, ws_id)
        recent = [
            {"title": str(t.get("title") or t.get("url") or "Tab"), "url": str(t.get("url") or "")}
            for t in reversed(_cur_tabs()[:10])
            if str(t.get("url") or "").startswith(("http://", "https://"))
        ][:6]
        stats_map: Dict[str, Any] = {
            "Tabs": len(_cur_tabs()),
            "Ads Blocked": shield_blocked[0],
            "Trackers Stripped": tracker_stripped_total[0],
            "Workspace": ws_id.upper(),
        }
        return render_speed_dial_ntp(bms, stats=stats_map, recent_tabs=recent, theme="obsidian")

    def _update_lock(u: str) -> None:
        if (u or "").startswith("https://") or (u or "").lower().startswith("xeno://"):
            lock_pic.Image = _vec_bmp("lock", COLOR_EMERALD, 15)
        elif (u or "").startswith("http://127.0.0.1"):
            lock_pic.Image = _vec_bmp("bolt", COLOR_BRASS, 15)
        else:
            lock_pic.Image = _vec_bmp("warn", COLOR_AMBER, 15)

    def _update_star_btn(u: str = "") -> None:
        try:
            target = u
            if not target:
                tl = _cur_tabs()
                if tl and _cur_idx() < len(tl):
                    target = str(tl[_cur_idx()].get("url") or "")
            bms = load_workspace_bookmarks(profile_dir, current_ws[0])
            active = is_bookmarked(bms, target)
            if active:
                btn_star.Image = _vec_bmp("star", COLOR_BRASS, 14)
                btn_star.BackColor = c_active
                btn_star.FlatAppearance.BorderColor = c_brass
            else:
                btn_star.Image = _vec_bmp("star", COLOR_MUTED, 14)
                btn_star.BackColor = c_btn
                btn_star.FlatAppearance.BorderColor = Color.FromArgb(52, 46, 36)
        except Exception:
            pass

    def _resize_url_box(_s: Any = None, _e: Any = None) -> None:
        # Deterministic layout via pure compute_nav_layout so no button is ever clipped.
        try:
            pad = nav_bar.Padding
            left_w = [int(c.Width + c.Margin.Horizontal) for c in nav_left]
            right_w = [int(c.Width + c.Margin.Horizontal) if c.Visible else 0 for c in nav_right]
            layout = compute_nav_layout(
                int(nav_bar.ClientSize.Width),
                int(pad.Left),
                int(pad.Right),
                left_w,
                right_w,
                url_margin_h=int(url_box.Margin.Horizontal),
                min_url_width=px(140),
            )
            url_box.Width = layout["url_width"]
            for c, lx in zip(nav_left, layout["left_xs"]):
                c.Location = Point(lx + c.Margin.Left, pad.Top + c.Margin.Top)
            url_box.Location = Point(layout["url_x"] + url_box.Margin.Left, pad.Top + url_box.Margin.Top)
            for c, rx in zip(nav_right, layout["right_xs"]):
                c.Location = Point(rx + c.Margin.Left, pad.Top + c.Margin.Top)
        except Exception as _exc:
            print(f"[xeno-host] resize_url_box error: {_exc}", flush=True)
        try:
            if url_suggest.Visible:
                _hide_suggest()
        except Exception:
            pass
        if not split_container.Panel2Collapsed:
            split_url_box.Width = max(px(140), split_container.Panel2.Width - px(104))
        try:
            _layout_top_tabs()
        except Exception:
            pass

    zoom_map: Dict[str, float] = host_prefs.setdefault("zoom_by_site", {})

    def _site_origin(u: str) -> str:
        return _normalize_origin_url(u)

    def _default_zoom() -> float:
        try:
            val = float(daily.get_setting("zoom_default", 1.0)) if daily is not None else 1.0
            return max(0.25, min(5.0, val))
        except Exception:
            return 1.0

    def _zoom_for(u: str) -> float:
        try:
            origin = _site_origin(u)
            if origin in zoom_map:
                return max(0.25, min(5.0, float(zoom_map[origin])))
            return _default_zoom()
        except Exception:
            return 1.0

    def _update_zoom_badge(z: float) -> None:
        badge_txt = format_zoom_badge(z)
        was_vis = bool(btn_zoom_badge.Visible)
        btn_zoom_badge.Text = badge_txt
        btn_zoom_badge.Visible = bool(badge_txt)
        if bool(badge_txt) != was_vis:
            _resize_url_box()

    def _apply_site_zoom(wv: Any, u: str, tab_obj: Optional[Dict[str, Any]] = None) -> None:
        try:
            eph_z = tab_obj.get("_ephemeral_zoom") if tab_obj is not None else None
            target_z = float(eph_z) if isinstance(eph_z, (int, float)) else _zoom_for(u)
            if wv is not None and not wv.IsDisposed:
                wv.ZoomFactor = target_z
            _ui_dispatch(form, lambda z_val=target_z: _update_zoom_badge(z_val))
        except Exception:
            pass

    def _zoom_active(delta: float) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        t = tlist[_cur_idx()]
        ws_id = current_ws[0]
        is_ephemeral = bool(t.get("private")) or not _ws_persist_allowed(ws_id)
        cur_z = float(t["_ephemeral_zoom"]) if isinstance(t.get("_ephemeral_zoom"), (int, float)) else _zoom_for(str(t.get("url") or ""))
        z = 1.0 if delta == 0 else max(0.25, min(5.0, cur_z + delta))
        if is_ephemeral:
            t["_ephemeral_zoom"] = round(z, 2)
            _apply_site_zoom(t.get("wv"), str(t.get("url") or ""), t)
            return
        origin = _site_origin(str(t.get("url") or ""))
        if not origin:
            return
        if abs(z - 1.0) < 1e-6:
            zoom_map.pop(origin, None)
        else:
            zoom_map[origin] = round(z, 2)
        host_prefs["zoom_by_site"] = zoom_map
        save_host_prefs(profile_dir, host_prefs)
        _apply_site_zoom(t.get("wv"), str(t.get("url") or ""), t)

    def _home_url() -> str:
        try:
            return str(daily.get_setting("home_page") or "https://github.com/bahira/xeno") if daily is not None else "https://github.com/bahira/xeno"
        except Exception:
            return "https://github.com/bahira/xeno"

    def _print_active() -> None:
        try:
            tlist = _cur_tabs()
            if tlist and _cur_idx() < len(tlist):
                wv = tlist[_cur_idx()].get("wv")
                if wv is not None and wv.CoreWebView2 is not None:
                    try:
                        wv.CoreWebView2.ExecuteScriptAsync(build_print_inject_js())
                    except Exception:
                        pass
                    wv.CoreWebView2.ShowPrintUI()
        except Exception as exc:
            print(f"[xeno-host] print error: {exc}", flush=True)

    def _build_current_diagnostics_html() -> str:
        t_counts = {wid: len(tl) for wid, tl in workspace_tabs.items()}
        sleeping_cnt = sum(1 for tl in workspace_tabs.values() for t in tl if t.get("sleeping"))
        info_map: Dict[str, Any] = {
            "version": XENO_CURRENT_VERSION,
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "active_workspace": current_ws[0],
            "tabs_by_workspace": t_counts,
            "sleeping_tabs": sleeping_cnt,
            "closed_tabs_history": len(closed_tabs),
            "shield_enabled": bool(shield_enabled[0]),
            "shield_blocked_total": int(shield_blocked[0]),
            "trackers_stripped_total": int(tracker_stripped_total[0]),
            "strip_tracking_params": bool(strip_trackers_enabled[0]),
            "mute_background_tabs": bool(mute_background_tabs_enabled[0]),
            "fingerprint_guard": bool(fingerprint_guard_enabled[0]),
            "cookie_auto_reject": bool(cookie_auto_reject_enabled[0]),
            "auto_sleep_minutes": int(host_prefs.get("auto_sleep_minutes", 10)),
            "force_dark_origins": len(force_dark_origins),
            "profile_dir": profile_dir,
            "dpi_scale": round(float(dpi_scale), 2),
            "high_contrast": bool(high_contrast_active),
            "gui_resources": collect_gui_resources(),
            "memory_budget": collect_memory_budget(tab_count=sum(t_counts.values())),
        }
        return render_diagnostics_page(info_map)

    def _check_updates_interactive() -> None:
        def _worker() -> None:
            try:
                from xeno_updater import check_latest_release
                info = check_latest_release()
            except Exception as exc:
                info = {"error": str(exc)}

            def _ui() -> None:
                if "error" in info:
                    MessageBox.Show(f"Update check failed: {info['error']}", "XENO", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                    return
                if not info.get("update_available"):
                    MessageBox.Show(f"XENO {info.get('current')} is up to date.", "XENO", MessageBoxButtons.OK, MessageBoxIcon.Information)
                    return
                if MessageBox.Show(
                    f"XENO {info.get('latest_tag')} is available (current {info.get('current')}). Install now?",
                    "XENO Update",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question,
                ) != DialogResult.Yes:
                    return
                if not info.get("is_frozen"):
                    MessageBox.Show("Dev mode: run `git pull` manually, then restart.", "XENO", MessageBoxButtons.OK, MessageBoxIcon.Information)
                    return

                def _apply() -> None:
                    updated_ok = False
                    try:
                        from xeno_updater import apply_self_update
                        res = apply_self_update()
                        updated_ok = bool(res.get("updated"))
                        msg = "Update installed. XENO will restart." if updated_ok else str(res.get("reason") or res)
                    except Exception as exc:
                        msg = f"Update failed: {exc}"

                    def _show() -> None:
                        MessageBox.Show(msg, "XENO Update", MessageBoxButtons.OK, MessageBoxIcon.Information)
                        if updated_ok:
                            _ui_dispatch_async(form, form.Close)

                    _ui_dispatch(form, _show)

                threading.Thread(target=_apply, daemon=True).start()

            _ui_dispatch(form, _ui)

        threading.Thread(target=_worker, daemon=True).start()

    def _update_shield_btn() -> None:
        if shield_enabled[0]:
            btn_shield.Text = f" {shield_blocked[0]}"
            btn_shield.ForeColor = c_emerald
            btn_shield.Image = _vec_bmp("shield", COLOR_EMERALD, 14)
        else:
            btn_shield.Text = " OFF"
            btn_shield.ForeColor = c_muted
            btn_shield.Image = _vec_bmp("shield", COLOR_MUTED, 14)

    def toggle_shield(_s: Any = None, _e: Any = None) -> None:
        shield_enabled[0] = not shield_enabled[0]
        _update_shield_btn()

    shield_handlers: List[Any] = []

    def _attach_network_shield(core: Any, env: Any, state_holder: Optional[Dict[str, Any]] = None) -> None:
        try:
            # Register ONLY targeted ad/tracker patterns so clean traffic (X.com tweets,
            # images, HLS videos, GraphQL, Three.js) runs at 100% native C++ speed with ZERO IPC/GIL overhead!
            for pat in WEBVIEW2_AD_FILTER_PATTERNS:
                core.AddWebResourceRequestedFilter(pat, CoreWebView2WebResourceContext.All)

            def _on_req(_s: Any, args: Any) -> None:
                if not shield_enabled[0]:
                    return
                try:
                    uri = str(args.Request.Uri or "")
                    doc_url = ""
                    try:
                        doc_url = str(core.Source or "")
                    except Exception:
                        doc_url = ""
                    blocked = False
                    reason = "builtin"
                    matched_rule = ""
                    if adblock_engine is not None:
                        if doc_url and adblock_engine.is_site_paused(doc_url):
                            return
                        blocked, reason, matched_rule = adblock_engine.evaluate_url(uri, doc_url)
                        if not blocked and should_block_webview_request(uri):
                            blocked, reason, matched_rule = True, "builtin", "builtin_filter"
                    else:
                        blocked = should_block_webview_request(uri)
                    if blocked:
                        args.Response = env.CreateWebResourceResponse(None, 403, "Blocked by XENO Shield", "")
                        shield_blocked[0] += 1
                        doc_orig = _site_origin(doc_url)
                        if doc_orig:
                            blocked_by_origin[doc_orig] = blocked_by_origin.get(doc_orig, 0) + 1
                        if adblock_engine is not None:
                            try:
                                adblock_engine.record_blocked(uri, document_url=doc_url, reason=reason, rule=matched_rule)
                            except Exception:
                                pass
                        if shield_blocked[0] <= 20 or shield_blocked[0] % 5 == 0:
                            _ui_dispatch(form, _update_shield_btn)
                except Exception as exc:
                    print(f"[xeno-host] shield req error: {exc}", flush=True)

            if state_holder is not None:
                state_holder.setdefault("_shield_handlers", []).append(_on_req)
            else:
                shield_handlers.append(_on_req)
            core.WebResourceRequested += _on_req
        except Exception as exc:
            print(f"[xeno-host] attach shield error: {exc}", flush=True)

    def make_dark_menu(entries: List[Any]) -> Any:
        cms = ContextMenuStrip()
        cms.BackColor = Color.FromArgb(16, 20, 28)
        cms.ForeColor = c_text
        cms.Font = f_small
        cms.ShowImageMargin = False
        for entry in entries:
            if entry is None:
                cms.Items.Add(ToolStripSeparator())
                continue
            lbl, cb = entry
            mi = ToolStripMenuItem(lbl)
            mi.BackColor = Color.FromArgb(16, 20, 28)
            mi.ForeColor = c_text
            mi.Click += (lambda fn: (lambda _s, _e: fn()))(cb)
            cms.Items.Add(mi)
        return cms

    def _copy_text(txt: str) -> None:
        try:
            if txt:
                Clipboard.SetText(txt)
        except Exception:
            pass

    def _paste_and_go() -> None:
        try:
            if Clipboard.ContainsText():
                txt = str(Clipboard.GetText() or "").strip()
                if txt:
                    navigate_active(txt)
        except Exception:
            pass

    url_box.ContextMenuStrip = make_dark_menu([
        ("Coller et aller (Paste && Go)", _paste_and_go),
        None,
        ("Copier l'URL", lambda: _copy_text(url_box.Text)),
        ("Couper", lambda: url_box.Cut()),
        ("Coller", lambda: url_box.Paste()),
        ("Tout sélectionner", lambda: url_box.SelectAll()),
    ])

    def _attach_webview_context_menu(
        core: Any,
        env: Any,
        ws_id: str,
        private: bool = False,
        state_holder: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            core.Settings.AreDefaultContextMenusEnabled = True
            core.Settings.AreDevToolsEnabled = True

            def _on_ctx(_s: Any, args: Any) -> None:
                try:
                    items = args.MenuItems
                    target = args.ContextMenuTarget
                    sep = env.CreateContextMenuItem("", None, CoreWebView2ContextMenuItemKind.Separator)
                    items.Add(sep)

                    if target is not None and bool(target.HasLinkUri):
                        link_uri = str(target.LinkUri or "")
                        if link_uri:
                            m_tab = env.CreateContextMenuItem("⚡ Ouvrir dans un nouvel onglet XENO", None, CoreWebView2ContextMenuItemKind.Command)
                            m_tab.CustomItemSelected += (lambda u: (lambda _s2, _e2: add_tab(u, switch=True, ws_id=ws_id, private=private, adjacent=True)))(link_uri)
                            items.Add(m_tab)

                            m_bg = env.CreateContextMenuItem("↗ Ouvrir en arrière-plan", None, CoreWebView2ContextMenuItemKind.Command)
                            m_bg.CustomItemSelected += (lambda u: (lambda _s2, _e2: add_tab(u, switch=False, ws_id=ws_id, private=private, adjacent=True)))(link_uri)
                            items.Add(m_bg)

                            m_sp = env.CreateContextMenuItem("◫ Ouvrir le lien dans Split-View", None, CoreWebView2ContextMenuItemKind.Command)

                            def _open_link_split(u: str, priv: bool = private) -> None:
                                split_url_box.Text = u
                                if not split_open[0]:
                                    split_open[0] = True
                                    split_container.Panel2Collapsed = False
                                    btn_split.BackColor = c_active
                                    try:
                                        split_container.SplitterDistance = max(px(320), split_container.Width // 2)
                                    except Exception:
                                        pass
                                    _resize_url_box()
                                _ensure_split_webview(u, private=priv)

                            m_sp.CustomItemSelected += (lambda u: (lambda _s2, _e2: _open_link_split(u)))(link_uri)
                            items.Add(m_sp)

                    m_xl = env.CreateContextMenuItem("⚡ Extraire la page vers XL+XVM Reader", None, CoreWebView2ContextMenuItemKind.Command)
                    m_xl.CustomItemSelected += lambda _s2, _e2: extract_live_dom_to_xeno()
                    items.Add(m_xl)

                    m_pip = env.CreateContextMenuItem("📺 Détacher en PiP flottant (Always-on-Top)", None, CoreWebView2ContextMenuItemKind.Command)
                    m_pip.CustomItemSelected += lambda _s2, _e2, priv=private: open_floating_pip(private=priv)
                    items.Add(m_pip)

                    m_slp = env.CreateContextMenuItem("💤 Mettre cet onglet en veille (XVM mmap)", None, CoreWebView2ContextMenuItemKind.Command)
                    m_slp.CustomItemSelected += lambda _s2, _e2: sleep_active_tab()
                    items.Add(m_slp)

                    m_bm = env.CreateContextMenuItem("★ Ajouter aux favoris du Workspace", None, CoreWebView2ContextMenuItemKind.Command)
                    m_bm.CustomItemSelected += lambda _s2, _e2: bookmark_active_tab()
                    items.Add(m_bm)
                except Exception as exc:
                    print(f"[xeno-host] context menu error: {exc}", flush=True)

            if state_holder is not None:
                state_holder.setdefault("_shield_handlers", []).append(_on_ctx)
            else:
                shield_handlers.append(_on_ctx)
            core.ContextMenuRequested += _on_ctx
        except Exception as exc:
            print(f"[xeno-host] attach context menu error: {exc}", flush=True)

    form.Resize += _resize_url_box

    def _update_autosleep_label() -> None:
        mins = int(host_prefs.get("auto_sleep_minutes", 10))
        sleeping_total = sum(1 for ws_list in workspace_tabs.values() for t in ws_list if t.get("sleeping"))
        total_tabs = sum(len(ws_list) for ws_list in workspace_tabs.values())
        if mins <= 0:
            btn_autosleep.Text = f"💤 Auto-Sleep: Off ({sleeping_total}/{total_tabs})"
            btn_autosleep.ForeColor = c_muted
        else:
            btn_autosleep.Text = f"💤 Auto: {mins}m ({sleeping_total}/{total_tabs} XVM)"
            btn_autosleep.ForeColor = c_cyan

    def _get_cached_fav_bmp(url: str, favicon_uri: str = "", private: bool = False, ws_id: Optional[str] = None) -> Any:
        eff_ws = ws_id or current_ws[0]
        if private or not _ws_persist_allowed(eff_ws) or _is_onion_target(url):
            return _vec_bmp("xeno_logo", COLOR_MUTED, 15)
        host = FaviconStore._host_key(url)
        key = f"fav:{eff_ws}:{host}"
        cached = _fav_cache_get(key)
        if cached is not None:
            return cached
        return _vec_bmp("xeno_logo", COLOR_BRASS, 15)

    def _fetch_favicon_async(
        url: str,
        favicon_uri: str = "",
        on_loaded: Any = None,
        private: bool = False,
        ws_id: Optional[str] = None,
    ) -> None:
        eff_ws = ws_id or current_ws[0]
        if private or not _ws_persist_allowed(eff_ws):
            return
        if _is_onion_target(url) or (favicon_uri and _is_onion_target(favicon_uri)):
            return
        prof = _ws_network_profile(eff_ws)
        if prof is None:
            return
        prof_kind = str(prof.get("kind", "") if isinstance(prof, dict) else getattr(prof, "kind", "")).strip().lower()
        allow_s2 = (prof_kind == "direct")
        allow_disk = _ws_persist_allowed(eff_ws)
        host = FaviconStore._host_key(url)
        key = f"fav:{eff_ws}:{host}"
        cached_bmp = _fav_cache_get(key) if allow_disk else None
        if cached_bmp is not None and not favicon_uri:
            if on_loaded:
                try:
                    on_loaded(cached_bmp)
                except Exception:
                    pass
            return

        inflight_key = f"{key}|{favicon_uri}"
        if inflight_key in _fav_inflight:
            if on_loaded is not None:
                _fav_inflight[inflight_key].append(on_loaded)
            return
        _fav_inflight[inflight_key] = [on_loaded] if on_loaded is not None else []

        def _worker() -> None:
            png: Optional[bytes] = None
            if preview_favicon_pool is not None and allow_disk and allow_s2 and not favicon_uri:
                try:
                    cached_bytes = preview_favicon_pool.get_cached(url)
                    if cached_bytes is not None:
                        png = cached_bytes
                except Exception:
                    png = None
            if not png:
                png = fav_store.get_favicon_png(
                    url,
                    favicon_uri=favicon_uri,
                    size=px(16),
                    allow_google_s2=allow_s2,
                    allow_disk_cache=allow_disk,
                )

            def _apply() -> None:
                callbacks = _fav_inflight.pop(inflight_key, [])
                if not png or host_closing[0] or form.IsDisposed:
                    return
                bmp = _png_to_bmp(png)
                if bmp is None:
                    return
                if allow_disk:
                    bmp = _fav_cache_put(key, bmp, replace=bool(favicon_uri))
                else:
                    _retired_bmps.append(bmp)
                if bmp is None:
                    return
                for cb in callbacks:
                    try:
                        cb(bmp)
                    except Exception:
                        pass

            _ui_dispatch(form, _apply)

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_workspace_bookmarks() -> None:
        ws_id = current_ws[0]
        accent = _ws_accent_color(ws_id)
        bms = load_workspace_bookmarks(profile_dir, ws_id)
        with _freeze_redraw(bm_strip):
            _clear_and_dispose(bm_strip)
            for b in bms[:14]:
                u = str(b.get("url", ""))
                t = str(b.get("title", u))[:18]
                bb = make_btn(
                    " " + t,
                    max(94, min(170, len(t) * 8 + 42)),
                    fg=accent,
                    bg=Color.FromArgb(18, 20, 28),
                    height=28,
                    font=f_small,
                    icon=_get_cached_fav_bmp(u, ws_id=ws_id),
                )
                bb.Click += (lambda target: (lambda _s, _e: navigate_active(target)))(u)

                def _bm_mouse_up(sender: Any, ev: Any, target: str = u) -> None:
                    if ev.Button == MouseButtons.Middle:
                        try:
                            if sender.ClientRectangle.Contains(ev.Location):
                                _ui_dispatch_async(form, lambda tgt=target: add_tab(tgt, switch=False, adjacent=True))
                        except Exception:
                            pass

                bb.MouseUp += _bm_mouse_up

                def _remove_bm(target_url: str, wid_b: str = ws_id) -> None:
                    cur_bms = load_workspace_bookmarks(profile_dir, wid_b)
                    new_bms = [item for item in cur_bms if item.get("url") != target_url]
                    save_workspace_bookmarks(profile_dir, wid_b, new_bms)
                    refresh_workspace_bookmarks()
                    _update_star_btn()

                def _open_bm_split(target_url: str) -> None:
                    split_url_box.Text = target_url
                    if not split_open[0]:
                        split_open[0] = True
                        split_container.Panel2Collapsed = False
                        btn_split.BackColor = c_active
                        try:
                            split_container.SplitterDistance = max(px(320), split_container.Width // 2)
                        except Exception:
                            pass
                        _resize_url_box()
                    _ensure_split_webview(target_url, private=False)

                bb.ContextMenuStrip = make_dark_menu([
                    ("Ouvrir dans un nouvel onglet", (lambda target: lambda: add_tab(target, switch=True, adjacent=True))(u)),
                    ("Ouvrir en arrière-plan", (lambda target: lambda: add_tab(target, switch=False, adjacent=True))(u)),
                    ("Ouvrir dans Split-View", (lambda target: lambda: _open_bm_split(target))(u)),
                    ("Copier l'URL", (lambda target: lambda: _copy_text(target))(u)),
                    None,
                    ("Supprimer ce favori", (lambda target: lambda: _remove_bm(target))(u)),
                ])
                bm_strip.Controls.Add(bb)
                _fetch_favicon_async(
                    u,
                    on_loaded=(lambda btn: (lambda bmp: setattr(btn, "Image", bmp) if not btn.IsDisposed else None))(bb),
                    ws_id=ws_id,
                )

    def _sync_top_panel_height() -> None:
        top_panel.Height = compute_top_panel_height(
            top_tabs_visible[0],
            bm_visible[0],
            tab_h=px(36),
            nav_h=px(44),
            bm_h=px(38),
            load_h=max(2, px(2)),
        )

    def _index_of_tab_id(tid: int, ws_id: Optional[str] = None) -> int:
        tl = workspace_tabs.get(ws_id or current_ws[0], [])
        for k, item in enumerate(tl):
            if int(item.get("id") or 0) == tid:
                return k
        return -1

    def _dispose_tab_widget(reg: Dict[int, Dict[str, Any]], parent: Any, tid: int) -> None:
        w = reg.pop(tid, None)
        if not w:
            return
        pnl = w.get("panel")
        try:
            if parent is not None and pnl is not None and not parent.IsDisposed:
                parent.Controls.Remove(pnl)
        except Exception:
            pass
        cms = w.get("cms")
        if cms is not None:
            try:
                if not cms.IsDisposed:
                    cms.Dispose()
            except Exception:
                pass
        if pnl is not None:
            try:
                if not pnl.IsDisposed:
                    pnl.Dispose()
            except Exception:
                pass

    def _layout_top_tabs() -> None:
        if not top_tab_bar.Visible:
            return
        tlist = _cur_tabs()
        pad = top_tab_bar.Padding
        total_bar_w = int(top_tab_bar.ClientSize.Width)
        ws_w = int(btn_top_ws.Width)
        new_w = int(btn_top_new_tab.Width)
        scr_w = int(btn_top_scroll_l.Width)
        gap_px = px(3)

        btn_top_ws.Location = Point(pad.Left, pad.Top)
        tabs_x = pad.Left + ws_w + px(6)
        avail_no_scroll = max(px(80), total_bar_w - pad.Right - tabs_x - px(4) - new_w)
        plan = compute_locked_top_tab_widths(
            avail_no_scroll,
            tlist,
            locked_normal_w=locked_tab_width[0],
            min_w=px(92),
            max_w=px(216),
            pin_w=px(58),
            gap=gap_px,
        )
        overflow = bool(plan["overflow"])
        if overflow:
            avail_w = max(px(80), total_bar_w - pad.Right - tabs_x - 2 * (scr_w + px(2)) - px(4) - new_w)
            plan = compute_locked_top_tab_widths(
                avail_w,
                tlist,
                locked_normal_w=locked_tab_width[0],
                min_w=px(92),
                max_w=px(216),
                pin_w=px(58),
                gap=gap_px,
            )
        else:
            avail_w = avail_no_scroll

        widths: List[int] = list(plan["widths"])
        if int(plan["normal_width"]) > 0:
            last_normal_tab_width[0] = int(plan["normal_width"])
        total_tabs_w = int(plan["total_width"])
        max_scroll = max(0, total_tabs_w - avail_w)
        top_tab_scroll[0] = max(0, min(max_scroll, top_tab_scroll[0]))

        aidx = _cur_idx()
        if overflow and 0 <= aidx < len(widths):
            tab_start = sum(widths[:aidx]) + aidx * gap_px
            tab_end = tab_start + widths[aidx]
            if tab_start < top_tab_scroll[0]:
                top_tab_scroll[0] = tab_start
            elif tab_end > top_tab_scroll[0] + avail_w:
                top_tab_scroll[0] = max(0, min(max_scroll, tab_end - avail_w))

        host_w = avail_w if overflow else total_tabs_w
        top_tabs_host.Location = Point(tabs_x, pad.Top)
        top_tabs_host.Size = Size(max(0, host_w), px(30))

        tab_h = px(28)
        x_cur = -top_tab_scroll[0]
        for t_item, w_t in zip(tlist, widths):
            tid = int(t_item.get("id") or 0)
            w = top_tab_widgets.get(tid)
            if w is None:
                continue
            pnl = w["panel"]
            if pnl.Left != x_cur or pnl.Top != 0 or pnl.Width != w_t or pnl.Height != tab_h:
                pnl.SetBounds(x_cur, 0, w_t, tab_h)
            _layout_tab_widget_inner(w, w_t, tab_h, bool(t_item.get("pinned")), len(tlist))
            x_cur += w_t + gap_px

        btn_top_scroll_l.Visible = overflow
        btn_top_scroll_r.Visible = overflow
        if overflow:
            btn_top_scroll_l.Location = Point(tabs_x + host_w + px(2), pad.Top)
            btn_top_scroll_r.Location = Point(tabs_x + host_w + px(2) + scr_w + px(2), pad.Top)
            new_x = tabs_x + host_w + 2 * (scr_w + px(2)) + px(4)
        else:
            new_x = tabs_x + host_w + px(4)
        new_x = min(new_x, max(tabs_x, total_bar_w - pad.Right - new_w))
        btn_top_new_tab.Location = Point(new_x, pad.Top)

    def _layout_tab_widget_inner(w: Dict[str, Any], total_w: int, total_h: int, is_pinned: bool, tab_count: int) -> None:
        show_close = (not is_pinned) and tab_count > 1
        show_audio = bool(w["tab_ref"].get("playing_audio") or w["tab_ref"].get("muted"))
        icon_sz = px(16)
        close_sz = px(18)
        audio_sz = px(18)
        pad_x = px(6)
        y_mid = (total_h - icon_sz) // 2

        w["close"].Visible = show_close
        w["audio"].Visible = show_audio and (not is_pinned or total_w >= px(48))

        if is_pinned:
            if w["audio"].Visible:
                w["icon"].SetBounds(max(px(4), (total_w - icon_sz - audio_sz) // 2), y_mid, icon_sz, icon_sz)
                w["audio"].SetBounds(w["icon"].Right + px(2), (total_h - audio_sz) // 2, audio_sz, audio_sz)
            else:
                w["icon"].SetBounds((total_w - icon_sz) // 2, y_mid, icon_sz, icon_sz)
            w["title"].Visible = False
        else:
            w["title"].Visible = True
            w["icon"].SetBounds(pad_x, y_mid, icon_sz, icon_sz)
            right_edge = total_w - px(4)
            if show_close:
                w["close"].SetBounds(right_edge - close_sz, (total_h - close_sz) // 2, close_sz, close_sz)
                right_edge = w["close"].Left - px(2)
            if w["audio"].Visible:
                w["audio"].SetBounds(right_edge - audio_sz, (total_h - audio_sz) // 2, audio_sz, audio_sz)
                right_edge = w["audio"].Left - px(2)
            title_x = w["icon"].Right + px(5)
            title_w = max(px(12), right_edge - title_x)
            w["title"].SetBounds(title_x, px(1), title_w, total_h - px(2))

        accent_bar = w.get("accent")
        if accent_bar is not None:
            if w["is_top"]:
                accent_bar.SetBounds(0, 0, total_w, max(2, px(2)))
            else:
                accent_bar.SetBounds(0, 0, max(3, px(3)), total_h)

    def _build_tab_context_menu(tid: int, ws_id: str) -> Any:
        def _reload_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl) and tl[i]["wv"] is not None:
                tl[i]["wv"].Reload()

        def _dup_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl):
                add_tab(tl[i]["url"], switch=True, private=bool(tl[i].get("private")), adjacent=True)

        def _pin_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl):
                new_active = toggle_pin_and_reorder(tl, i, _cur_idx())
                _set_cur_idx(new_active)
                locked_tab_width[0] = None
                refresh_sidebar_tabs()

        def _pip_tid() -> None:
            i = _index_of_tab_id(tid)
            if i >= 0:
                switch_tab(i)
                open_floating_pip()

        def _split_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl):
                priv_t = bool(tl[i].get("private"))
                split_url_box.Text = tl[i]["url"]
                if not split_open[0]:
                    split_open[0] = True
                    split_container.Panel2Collapsed = False
                    btn_split.BackColor = c_active
                    try:
                        split_container.SplitterDistance = max(px(320), split_container.Width // 2)
                    except Exception:
                        pass
                    _resize_url_box()
                _ensure_split_webview(tl[i]["url"], private=priv_t)

        def _mute_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl):
                _toggle_mute_tab(tl[i])

        def _sleep_tid() -> None:
            i = _index_of_tab_id(tid)
            if i >= 0:
                sleep_tab(i, current_ws[0])

        def _copy_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl):
                _copy_text(str(tl[i].get("url") or ""))

        def _close_right_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if i >= 0:
                close_tabs_batch(indices_to_close_right(tl, i))

        def _close_others_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if i >= 0:
                close_tabs_batch(indices_to_close_others(tl, i))

        def _close_tid() -> None:
            close_tab_by_id(tid, from_mouse=True)

        def _detach_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if not (0 <= i < len(tl)):
                return
            u_det = str(tl[i].get("url") or "")
            is_frozen = bool(getattr(sys, "frozen", False))
            script_p = None if is_frozen else os.path.join(os.path.dirname(os.path.abspath(__file__)), "xeno_browser.py")
            cmd = detach_tab_command(sys.executable, script_p, u_det)
            if not cmd:
                MessageBox.Show("Only http/https tabs can be detached to a new window.", "XENO", MessageBoxButtons.OK, MessageBoxIcon.Information)
                return
            try:
                subprocess.Popen(cmd, close_fds=True)
                if len(tl) > 1:
                    close_tab_by_id(tid, from_mouse=True)
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Detach Tab", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _group_tid(color_key: str) -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if not (0 <= i < len(tl)):
                return
            t_obj = tl[i]
            d_g = _dialog_form("Assign Tab Group", 360, 150)
            lbl_g = Label()
            lbl_g.Text = f"Group name ({color_key}):"
            lbl_g.SetBounds(px(14), px(16), px(320), px(20))
            lbl_g.ForeColor = c_muted
            tb_g = TextBox()
            tb_g.SetBounds(px(14), px(42), px(316), px(24))
            tb_g.BackColor = c_bg
            tb_g.ForeColor = c_text
            tb_g.Font = f_mono
            tb_g.BorderStyle = BorderStyle.FixedSingle
            tb_g.Text = str(t_obj.get("group") or color_key.capitalize())
            b_ok = make_btn("Apply", 96, fg=c_emerald, height=28)
            b_ok.SetBounds(px(130), px(82), px(96), px(28))
            b_ca = make_btn("Cancel", 96, fg=c_muted, height=28)
            b_ca.SetBounds(px(234), px(82), px(96), px(28))

            def _apply_grp(_s2: Any = None, _e2: Any = None) -> None:
                assign_tab_group(t_obj, tb_g.Text, color_key)
                _update_single_tab_widget(t_obj)
                d_g.Close()

            b_ok.Click += _apply_grp
            b_ca.Click += lambda _s2, _e2: d_g.Close()
            d_g.AcceptButton = b_ok
            d_g.CancelButton = b_ca
            d_g.Controls.Add(lbl_g)
            d_g.Controls.Add(tb_g)
            d_g.Controls.Add(b_ok)
            d_g.Controls.Add(b_ca)
            d_g.ShowDialog(form)

        def _ungroup_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl):
                clear_tab_group(tl[i])
                _update_single_tab_widget(tl[i])

        def _toggle_group_collapse_tid() -> None:
            tl = _cur_tabs()
            i = _index_of_tab_id(tid)
            if 0 <= i < len(tl):
                grp = str(tl[i].get("group") or "")
                if grp:
                    toggle_tab_group_collapsed(tl, grp)
                    refresh_sidebar_tabs()

        i_now = _index_of_tab_id(tid, ws_id)
        t_now = workspace_tabs.get(ws_id, [])[i_now] if 0 <= i_now < len(workspace_tabs.get(ws_id, [])) else {}
        entries_m: List[Any] = [
            ("Recharger l'onglet", _reload_tid),
            ("Dupliquer l'onglet", _dup_tid),
            ("Détacher dans une nouvelle fenêtre", _detach_tid),
            ("Ouvrir dans Split-View", _split_tid),
            ("Détacher en PiP flottant", _pip_tid),
            ("Désépingler" if t_now.get("pinned") else "Épingler (protéger d'Auto-Sleep)", _pin_tid),
            ("Rétablir le son" if t_now.get("muted") else "Couper le son", _mute_tid),
            ("Grouper (Cyan)…", lambda: _group_tid("cyan")),
            ("Grouper (Brass)…", lambda: _group_tid("brass")),
            ("Grouper (Emerald)…", lambda: _group_tid("emerald")),
        ]
        if t_now.get("group"):
            _g_name = str(t_now.get("group") or "")
            _is_col = is_tab_group_collapsed(workspace_tabs.get(ws_id, []), _g_name)
            entries_m.append(("Développer le groupe" if _is_col else "Réduire le groupe", _toggle_group_collapse_tid))
            entries_m.append(("Retirer du groupe", _ungroup_tid))
        entries_m.extend([
            ("Mettre en veille (XVM mmap)", _sleep_tid),
            ("Copier l'URL", _copy_tid),
            None,
            ("Fermer les onglets à droite", _close_right_tid),
            ("Fermer les autres onglets", _close_others_tid),
            ("Fermer l'onglet", _close_tid),
        ])
        return make_dark_menu(entries_m)

    def _toggle_mute_tab(tab: Dict[str, Any]) -> None:
        want = not bool(tab.get("muted"))
        tab["muted"] = want
        wv2 = tab.get("wv")
        try:
            if wv2 is not None and wv2.CoreWebView2 is not None:
                wv2.CoreWebView2.IsMuted = want
        except Exception:
            pass
        _update_single_tab_widget(tab)

    def _show_drop_indicator(dst_idx: int) -> None:
        if not top_tab_bar.Visible:
            return
        tlist = _cur_tabs()
        widths = [top_tab_widgets[int(t["id"])]["panel"].Width for t in tlist if int(t["id"]) in top_tab_widgets]
        ind_x = compute_drop_indicator_x(widths, dst_idx, px(3), top_tab_scroll[0])
        drop_indicator.SetBounds(ind_x, px(1), max(2, px(2)), px(26))
        drop_indicator.Visible = True
        drop_indicator.BringToFront()

    def _hide_drop_indicator() -> None:
        if drop_indicator.Visible:
            drop_indicator.Visible = False

    def _create_tab_widget(tab: Dict[str, Any], ws_id: str, *, is_top: bool) -> Dict[str, Any]:
        tid = int(tab["id"])
        pnl = Panel()
        _enable_double_buffer(pnl)
        pnl.Height = px(28 if is_top else 34)
        pnl.Width = px(160 if is_top else 234)
        pnl.Margin = Padding(0, 0, 0, 0) if is_top else Padding(px(2), px(2), px(2), px(2))
        pnl.Cursor = Cursors.Hand
        pnl.BackColor = Color.FromArgb(16, 20, 28) if is_top else c_btn

        accent_bar = Panel()
        accent_bar.BackColor = c_brass
        accent_bar.Visible = False

        pic = PictureBox()
        pic.Size = Size(px(16), px(16))
        pic.SizeMode = PictureBoxSizeMode.CenterImage
        pic.BackColor = Color.Transparent
        pic.Cursor = Cursors.Hand

        lbl = Label()
        lbl.AutoEllipsis = True
        lbl.TextAlign = ContentAlignment.MiddleLeft
        lbl.Font = f_small
        lbl.ForeColor = c_muted
        lbl.BackColor = Color.Transparent
        lbl.Cursor = Cursors.Hand
        lbl.UseMnemonic = False

        btn_audio = Button()
        btn_audio.FlatStyle = FlatStyle.Flat
        btn_audio.FlatAppearance.BorderSize = 0
        btn_audio.FlatAppearance.MouseOverBackColor = Color.FromArgb(52, 60, 80)
        btn_audio.BackColor = Color.Transparent
        btn_audio.ForeColor = c_cyan
        btn_audio.Font = f_small
        btn_audio.Text = "🔊"
        btn_audio.Cursor = Cursors.Hand
        btn_audio.TabStop = False
        btn_audio.Visible = False
        btn_audio.Padding = Padding(0, 0, 0, 0)
        btn_audio.Click += lambda _s, _e, t_ref=tab: _toggle_mute_tab(t_ref)

        btn_close = Button()
        btn_close.FlatStyle = FlatStyle.Flat
        btn_close.FlatAppearance.BorderSize = 0
        btn_close.FlatAppearance.MouseOverBackColor = Color.FromArgb(92, 34, 42)
        btn_close.FlatAppearance.MouseDownBackColor = Color.FromArgb(128, 40, 48)
        btn_close.BackColor = Color.Transparent
        btn_close.ForeColor = c_muted
        btn_close.Font = f_small
        btn_close.Text = "×"
        btn_close.Cursor = Cursors.Hand
        btn_close.TabStop = False
        btn_close.Padding = Padding(0, 0, 0, 0)
        btn_close.Click += lambda _s, _e, t_id=tid: _ui_dispatch_async(form, lambda: close_tab_by_id(t_id, from_mouse=True))

        pnl.Controls.Add(accent_bar)
        pnl.Controls.Add(pic)
        pnl.Controls.Add(lbl)
        pnl.Controls.Add(btn_audio)
        pnl.Controls.Add(btn_close)

        drag_state: Dict[str, Any] = {"pt": None, "dragged": False}

        def _set_hover(active_hover: bool) -> None:
            if pnl.IsDisposed:
                return
            i_cur = _index_of_tab_id(tid)
            is_cur = (i_cur == _cur_idx() and i_cur >= 0)
            if active_hover:
                pnl.BackColor = Color.FromArgb(48, 40, 24) if is_cur else Color.FromArgb(28, 33, 46)
                if not btn_close.IsDisposed:
                    btn_close.ForeColor = c_text
            else:
                pnl.BackColor = c_active if is_cur else (Color.FromArgb(16, 20, 28) if is_top else c_btn)
                if not btn_close.IsDisposed:
                    btn_close.ForeColor = c_muted

        def _on_mouse_down(_sender: Any, ev: Any) -> None:
            if ev.Button == MouseButtons.Middle:
                mid_down_tab_id[0] = tid
                drag_state["pt"] = None
            elif ev.Button == MouseButtons.Left:
                drag_state["pt"] = ev.Location
                drag_state["dragged"] = False

        def _on_mouse_move(sender: Any, ev: Any) -> None:
            pt = drag_state["pt"]
            if pt is None or ev.Button != MouseButtons.Left:
                return
            if abs(ev.X - pt.X) > 6 or abs(ev.Y - pt.Y) > 6:
                drag_state["pt"] = None
                drag_state["dragged"] = True
                try:
                    sender.DoDragDrop(f"xeno-tab:{current_ws[0]}:{tid}", DragDropEffects.Move)
                except Exception:
                    pass
                finally:
                    _hide_drop_indicator()

        def _on_mouse_up(_sender: Any, ev: Any) -> None:
            if ev.Button == MouseButtons.Middle:
                down_id = mid_down_tab_id[0]
                mid_down_tab_id[0] = None
                try:
                    in_bounds = bool(pnl.ClientRectangle.Contains(pnl.PointToClient(Form.MousePosition)))
                except Exception:
                    in_bounds = False
                if should_trigger_middle_close(down_id, tid, in_bounds, len(_cur_tabs())):
                    _ui_dispatch_async(form, lambda: close_tab_by_id(tid, from_mouse=True))
                return
            if ev.Button == MouseButtons.Left:
                was_drag = bool(drag_state["dragged"])
                drag_state["pt"] = None
                drag_state["dragged"] = False
                if not was_drag:
                    i_now = _index_of_tab_id(tid)
                    if i_now >= 0:
                        switch_tab(i_now)

        def _on_drag_enter(_sender: Any, ev: Any) -> None:
            try:
                raw_d = str(ev.Data.GetData("System.String") or "")
            except Exception:
                raw_d = ""
            prefix = f"xeno-tab:{current_ws[0]}:"
            if raw_d.startswith(prefix):
                ev.Effect = DragDropEffects.Move
                if is_top:
                    try:
                        src_tid = int(raw_d[len(prefix):])
                        tl = _cur_tabs()
                        src_i = _index_of_tab_id(src_tid)
                        dst_i = clamp_reorder_target(tl, src_i, _index_of_tab_id(tid))
                        _show_drop_indicator(dst_i)
                    except Exception:
                        pass
            else:
                ev.Effect = getattr(DragDropEffects, "None")

        def _on_drag_leave(_sender: Any, _ev: Any) -> None:
            _hide_drop_indicator()

        def _on_drag_drop(_sender: Any, ev: Any) -> None:
            _hide_drop_indicator()
            try:
                raw_d = str(ev.Data.GetData("System.String") or "")
            except Exception:
                return
            prefix = f"xeno-tab:{current_ws[0]}:"
            if not raw_d.startswith(prefix):
                return
            try:
                src_tid = int(raw_d[len(prefix):])
            except ValueError:
                return
            tl = _cur_tabs()
            src = _index_of_tab_id(src_tid)
            dst_raw = _index_of_tab_id(tid)
            if src < 0 or dst_raw < 0:
                return
            dst = clamp_reorder_target(tl, src, dst_raw)
            if src == dst:
                return
            active_tab = tl[_cur_idx()]
            moved = tl.pop(src)
            tl.insert(dst, moved)
            new_idx = next((k for k, x in enumerate(tl) if x is active_tab), 0)
            _set_cur_idx(new_idx)
            _ui_dispatch_async(form, refresh_sidebar_tabs)

        for hit_ctrl in (pnl, pic, lbl):
            hit_ctrl.MouseDown += _on_mouse_down
            hit_ctrl.MouseMove += _on_mouse_move
            hit_ctrl.MouseUp += _on_mouse_up
            hit_ctrl.MouseEnter += lambda _s, _e: _set_hover(True)
            hit_ctrl.MouseLeave += lambda _s, _e: _set_hover(False)
            hit_ctrl.AllowDrop = True
            hit_ctrl.DragEnter += _on_drag_enter
            hit_ctrl.DragOver += _on_drag_enter
            hit_ctrl.DragLeave += _on_drag_leave
            hit_ctrl.DragDrop += _on_drag_drop

        def _on_right_click(_s: Any, ev: Any) -> None:
            if ev.Button == MouseButtons.Right:
                new_cms = _build_tab_context_menu(tid, current_ws[0])
                old_cms = w_rec.get("cms")
                w_rec["cms"] = new_cms
                if old_cms is not None and old_cms is not new_cms:
                    try:
                        if not old_cms.IsDisposed:
                            old_cms.Dispose()
                    except Exception:
                        pass
                new_cms.Show(pnl, pnl.PointToClient(Form.MousePosition))

        for hit_ctrl in (pnl, pic, lbl):
            hit_ctrl.MouseUp += _on_right_click

        w_rec: Dict[str, Any] = {
            "id": tid,
            "is_top": is_top,
            "panel": pnl,
            "accent": accent_bar,
            "icon": pic,
            "audio": btn_audio,
            "title": lbl,
            "close": btn_close,
            "cms": None,
            "tab_ref": tab,
            "fav_url": "",
        }
        return w_rec

    def _update_tab_widget_visual(w: Dict[str, Any], tab: Dict[str, Any], is_cur: bool, ws_id: str, accent: Any, tab_count: int) -> None:
        is_top = bool(w["is_top"])
        is_pinned = bool(tab.get("pinned"))
        is_muted = bool(tab.get("muted"))
        is_playing = bool(tab.get("playing_audio"))
        is_loading = bool(tab.get("loading"))
        is_private = bool(tab.get("private"))

        pnl = w["panel"]
        target_bg = c_active if is_cur else (Color.FromArgb(16, 20, 28) if is_top else c_btn)
        if pnl.BackColor != target_bg:
            pnl.BackColor = target_bg

        acc = w["accent"]
        grp_name = str(tab.get("group") or "")
        grp_col_key = str(tab.get("group_color") or "")
        if is_loading:
            acc.BackColor = c_cyan
            acc.Visible = True
        elif grp_name and grp_col_key in TAB_GROUP_COLORS:
            gr, gg, gb = TAB_GROUP_COLORS[grp_col_key]
            acc.BackColor = Color.FromArgb(gr, gg, gb)
            acc.Visible = True
        elif is_cur:
            acc.BackColor = accent
            acc.Visible = True
        else:
            acc.Visible = False

        badge = format_tab_badge(private=is_private, muted=False, pinned=False)
        title_txt = str(tab.get("title") or tab.get("url") or "Tab")
        want_title = (badge.strip() + " " + title_txt).strip() if badge.strip() else title_txt
        want_title = format_grouped_title(want_title, grp_name)
        lbl = w["title"]
        if lbl.Text != want_title:
            lbl.Text = want_title
        want_fg = accent if is_cur else c_muted
        if lbl.ForeColor != want_fg:
            lbl.ForeColor = want_fg
        want_font = f_ui if is_cur else f_small
        if lbl.Font is not want_font:
            lbl.Font = want_font

        audio_btn = w["audio"]
        audio_txt = "🔇" if is_muted else "🔊"
        if audio_btn.Text != audio_txt:
            audio_btn.Text = audio_txt
        audio_fg = c_amber if is_muted else c_cyan
        if audio_btn.ForeColor != audio_fg:
            audio_btn.ForeColor = audio_fg
        audio_btn.Visible = is_muted or is_playing

        icon_bmp = (
            _vec_bmp("sleep", COLOR_MUTED, 15)
            if tab.get("sleeping")
            else _get_cached_fav_bmp(tab["url"], tab.get("favicon_uri", ""), private=is_private, ws_id=ws_id)
        )
        if w["icon"].Image is not icon_bmp:
            w["icon"].Image = icon_bmp

        tip_txt = f"{title_txt}\n{tab.get('url') or ''}"[:240]
        if w.get("tip") != tip_txt:
            w["tip"] = tip_txt
            tab_tooltip.SetToolTip(pnl, tip_txt)
            tab_tooltip.SetToolTip(lbl, tip_txt)
            tab_tooltip.SetToolTip(w["icon"], tip_txt)

        if not is_top:
            _layout_tab_widget_inner(w, pnl.Width, pnl.Height, is_pinned, tab_count)
        else:
            _layout_tab_widget_inner(w, pnl.Width, pnl.Height, is_pinned, tab_count)

    def _update_single_tab_widget(tab: Dict[str, Any]) -> None:
        ws_id = current_ws[0]
        tlist = _cur_tabs()
        tid = int(tab.get("id") or 0)
        idx = _index_of_tab_id(tid, ws_id)
        if idx < 0:
            return
        is_cur = (idx == _cur_idx())
        accent = _ws_accent_color(ws_id)
        for reg in (side_tab_widgets, top_tab_widgets):
            w = reg.get(tid)
            if w is not None and not w["panel"].IsDisposed:
                _update_tab_widget_visual(w, tab, is_cur, ws_id, accent, len(tlist))

    def _update_single_tab_ui(tab: Dict[str, Any]) -> Dict[str, Any]:
        """Targeted single-tab chrome update avoiding full tab-strip rebuild (#82)."""
        tid = int(tab.get("id") or 0)
        idx = _index_of_tab_id(tid, current_ws[0])
        _update_single_tab_widget(tab)
        return compute_targeted_tab_update(tab, is_active=(idx >= 0 and idx == _cur_idx()))

    def refresh_sidebar_tabs() -> None:
        ws_id = current_ws[0]
        accent = _ws_accent_color(ws_id)
        ws_def = get_workspace_def(ws_id)
        tlist = _cur_tabs()
        aidx = _cur_idx()
        ws_header.Text = f"{ws_def['id'].upper()}  ·  {len(tlist)} ONGLETS"
        ws_header.ForeColor = accent
        btn_top_ws.Text = WORKSPACE_SHORT_NAMES.get(ws_id, f" {ws_def['label']}")
        btn_top_ws.ForeColor = accent
        if ws_id not in ws_icon_cache:
            ws_icon_cache[ws_id] = _vec_bmp(WORKSPACE_ICONS.get(ws_id, "xeno_logo"), ws_def["accent_rgb"], 14)
        btn_top_ws.Image = ws_icon_cache[ws_id]

        for wid, wbtn in ws_buttons.items():
            is_sel = (wid == ws_id)
            wbtn.BackColor = c_active if is_sel else c_btn
            wbtn.ForeColor = _ws_accent_color(wid) if is_sel else c_muted

        desired_ids = [int(t["id"]) for t in tlist]
        cur_side_ids = list(side_tab_widgets.keys())
        cur_top_ids = list(top_tab_widgets.keys())
        side_diff = reconcile_tab_ops(cur_side_ids, desired_ids)
        top_diff = reconcile_tab_ops(cur_top_ids, desired_ids)

        if side_diff["remove_ids"] or side_diff["add_ids"] or side_diff["order_changed"]:
            with _freeze_redraw(sidebar_tabs_panel):
                for rem_id in side_diff["remove_ids"]:
                    _dispose_tab_widget(side_tab_widgets, sidebar_tabs_panel, rem_id)
                for t in tlist:
                    tid = int(t["id"])
                    if tid not in side_tab_widgets:
                        w_s = _create_tab_widget(t, ws_id, is_top=False)
                        side_tab_widgets[tid] = w_s
                        sidebar_tabs_panel.Controls.Add(w_s["panel"])
                # Re-sync child order in place (zero destroy!)
                for pos, tid in enumerate(desired_ids):
                    ws_ord = side_tab_widgets.get(tid)
                    if ws_ord is not None:
                        sidebar_tabs_panel.Controls.SetChildIndex(ws_ord["panel"], pos)
                # Rebuild Ordered mapping matching desired_ids
                ordered_side = {tid: side_tab_widgets[tid] for tid in desired_ids if tid in side_tab_widgets}
                side_tab_widgets.clear()
                side_tab_widgets.update(ordered_side)

        if top_diff["remove_ids"] or top_diff["add_ids"] or top_diff["order_changed"]:
            with _freeze_redraw(top_tabs_host):
                for rem_id in top_diff["remove_ids"]:
                    _dispose_tab_widget(top_tab_widgets, top_tabs_host, rem_id)
                for t in tlist:
                    tid = int(t["id"])
                    if tid not in top_tab_widgets:
                        w_t = _create_tab_widget(t, ws_id, is_top=True)
                        top_tab_widgets[tid] = w_t
                        top_tabs_host.Controls.Add(w_t["panel"])
                ordered_top = {tid: top_tab_widgets[tid] for tid in desired_ids if tid in top_tab_widgets}
                top_tab_widgets.clear()
                top_tab_widgets.update(ordered_top)
                drop_indicator.BringToFront()

        visible_indices = set(build_visible_tab_indices(tlist, aidx))
        for idx, t in enumerate(tlist):
            tid = int(t["id"])
            is_cur = (idx == aidx)
            is_vis = (idx in visible_indices)
            ws_cur = side_tab_widgets.get(tid)
            wt_cur = top_tab_widgets.get(tid)
            if ws_cur is not None:
                ws_cur["panel"].Visible = is_vis
                if is_vis:
                    _update_tab_widget_visual(ws_cur, t, is_cur, ws_id, accent, len(tlist))
            if wt_cur is not None:
                wt_cur["panel"].Visible = is_vis
                if is_vis:
                    _update_tab_widget_visual(wt_cur, t, is_cur, ws_id, accent, len(tlist))
            if not t.get("sleeping") and not t.get("private"):
                fav_key = f"{t['url']}|{t.get('favicon_uri', '')}"
                if (wt_cur is not None and wt_cur.get("fav_url") != fav_key) or (ws_cur is not None and ws_cur.get("fav_url") != fav_key):
                    if wt_cur is not None:
                        wt_cur["fav_url"] = fav_key
                    if ws_cur is not None:
                        ws_cur["fav_url"] = fav_key

                    def _make_fav_applier(t_id_f: int) -> Any:
                        def _apply_fav(bmp: Any) -> None:
                            for reg in (side_tab_widgets, top_tab_widgets):
                                wr = reg.get(t_id_f)
                                if wr is not None and not wr["icon"].IsDisposed:
                                    wr["icon"].Image = bmp
                        return _apply_fav

                    _fetch_favicon_async(
                        t["url"],
                        favicon_uri=t.get("favicon_uri", ""),
                        on_loaded=_make_fav_applier(tid),
                        private=bool(t.get("private")),
                        ws_id=ws_id,
                    )
        _layout_top_tabs()
        _update_autosleep_label()

    def _begin_env_creation(ws_id: str) -> None:
        ws_dir = workspace_profile_dir(profile_dir, ws_id)
        os.makedirs(ws_dir, exist_ok=True)

        def _finish_ws_failure(msg: str) -> None:
            print(f"[xeno-host] env blocked/failed for {ws_id}: {msg}", flush=True)
            with env_lock:
                env_waiters.pop(ws_id, None)
                next_ws = env_pending_queue.pop(0) if env_pending_queue else None
                if next_ws is None:
                    env_create_in_flight[0] = False
            _ui_dispatch(form, lambda m=msg: MessageBox.Show(m, "XENO Network Privacy", MessageBoxButtons.OK, MessageBoxIcon.Error))
            if next_ws is not None:
                _begin_env_creation(next_ws)

        def _probe_and_create() -> None:
            prof = _ws_network_profile(ws_id)
            ok_plan, browser_args, plan_err = resolve_env_args_plan(prof, WEBVIEW2_GPU_PERF_ARGS)
            if not ok_plan:
                _finish_ws_failure(f"Workspace '{ws_id}' network privacy blocked startup:\n{plan_err}")
                return

            def _do_create_on_ui() -> None:
                try:
                    env_task = None
                    if CoreWebView2EnvironmentOptions is not None:
                        try:
                            env_opts = CoreWebView2EnvironmentOptions()
                            env_opts.AdditionalBrowserArguments = browser_args
                            env_task = CoreWebView2Environment.CreateAsync(None, ws_dir, env_opts)
                        except Exception as opts_exc:
                            print(f"[xeno-host] CoreWebView2EnvironmentOptions fallback ({ws_id}): {opts_exc}", flush=True)
                            env_task = None
                    if env_task is None:
                        prev_env_args = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")
                        try:
                            os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = browser_args
                            env_task = CoreWebView2Environment.CreateAsync(None, ws_dir, None)
                        finally:
                            if prev_env_args is None:
                                os.environ.pop("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", None)
                            else:
                                os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = prev_env_args
                except Exception as exc:
                    _finish_ws_failure(f"CreateAsync error ({ws_id}): {exc}")
                    return

                def _after_env(t_env: Any) -> None:
                    try:
                        if t_env.IsFaulted:
                            _finish_ws_failure(f"CreateAsync faulted for {ws_id}: {t_env.Exception}")
                            return
                        env = t_env.Result
                        with env_lock:
                            env_cache[ws_id] = env
                            cbs = env_waiters.pop(ws_id, [])
                            next_ws = env_pending_queue.pop(0) if env_pending_queue else None
                            if next_ws is None:
                                env_create_in_flight[0] = False

                        def _dispatch_on_ui() -> None:
                            for cb in cbs:
                                try:
                                    cb(env)
                                except Exception as cb_exc:
                                    print(f"[xeno-host] env callback error ({ws_id}): {cb_exc}", flush=True)

                        _ui_dispatch(form, _dispatch_on_ui)
                        if next_ws is not None:
                            _begin_env_creation(next_ws)
                    except Exception as exc:
                        _finish_ws_failure(f"_after_env error ({ws_id}): {exc}")

                env_task.ContinueWith(System.Action[System.Threading.Tasks.Task[CoreWebView2Environment]](_after_env))

            if not _ui_dispatch(form, _do_create_on_ui):
                with env_lock:
                    env_waiters.pop(ws_id, None)
                    env_pending_queue.clear()
                    env_create_in_flight[0] = False

        threading.Thread(target=_probe_and_create, daemon=True).start()

    def _get_or_create_env(ws_id: str, on_ready: Any) -> None:
        """Create ONE serialized CoreWebView2Environment per workspace and invoke on_ready on UI STA."""
        with env_lock:
            cached_env = env_cache.get(ws_id)
            if cached_env is not None:
                pass
            elif ws_id in env_waiters:
                env_waiters[ws_id].append(on_ready)
                return
            else:
                env_waiters[ws_id] = [on_ready]
                if env_create_in_flight[0]:
                    if ws_id not in env_pending_queue:
                        env_pending_queue.append(ws_id)
                    return
                env_create_in_flight[0] = True
                cached_env = None

        if cached_env is not None:
            _ui_dispatch(form, lambda: on_ready(cached_env))
            return
        _begin_env_creation(ws_id)

    def _configure_webview_security(
        wv: Any,
        core: Any,
        env: Any,
        ws_id: str,
        private: bool,
        *,
        initial_url: str = "",
        owner_form: Any = None,
        state_holder: Optional[Dict[str, Any]] = None,
        on_nav_start: Any = None,
        on_reload_fallback: Any = None,
    ) -> bool:
        """Apply shared security, privacy, permission, download, crash, fullscreen,
        shortcut, ad-shield, and context-menu guards to main tabs, Split-View, and PiP.
        Returns True when ``initial_url`` (if non-empty) is allowed to navigate.
        """
        eff_form = owner_form if owner_form is not None else form

        def _on_start(_s: Any, args: Any) -> None:
            try:
                req_uri = str(getattr(args, "Uri", "") or "")
            except Exception:
                req_uri = ""
            if req_uri:
                fw_ok, fw_reason = check_host_navigation_firewall(req_uri)
                if not fw_ok:
                    try:
                        args.Cancel = True
                    except Exception:
                        pass
                    msg_fw = f"Navigation blocked by XENO Firewall ({fw_reason})."
                    _ui_dispatch(eff_form, lambda m=msg_fw: MessageBox.Show(m, "XENO Security Firewall", MessageBoxButtons.OK, MessageBoxIcon.Warning))
                    return
                allowed_onion, onion_reason = _check_onion_nav(req_uri, ws_id)
                if not allowed_onion:
                    try:
                        args.Cancel = True
                    except Exception:
                        pass
                    msg_o = onion_reason or "Navigation to .onion is blocked under this workspace network profile."
                    _ui_dispatch(eff_form, lambda m=msg_o: MessageBox.Show(m, "XENO Network Privacy", MessageBoxButtons.OK, MessageBoxIcon.Warning))
                    return
                if bounce_detector is not None and req_uri.lower().startswith(("http://", "https://")):
                    try:
                        _b_orig = _site_origin(req_uri)
                        if _b_orig:
                            bounce_detector.record_redirect(_b_orig, _b_orig, had_user_interaction=False)
                    except Exception:
                        pass
                if (
                    _gsub_shield is not None
                    and req_uri.lower().startswith(("http://", "https://"))
                    and (daily is None or bool(daily.get_setting("phishing_shield", True)))
                ):
                    try:
                        host_p = (urllib.parse.urlparse(req_uri).hostname or "").lower()
                        allowlisted = bool(phish_allowlist is not None and phish_allowlist.is_allowed(host_p))
                        if host_p and host_p not in phish_bypass_hosts and not allowlisted:
                            verdict = _gsub_shield.check_url_phishing_shield(req_uri)
                            if verdict.get("blocked"):
                                args.Cancel = True

                                def _prompt_phish(u_ph: str = req_uri, h_ph: str = host_p) -> None:
                                    ans = MessageBox.Show(
                                        f"XENO GSUB-SHIELD blocked a suspected phishing URL:\n\n{u_ph}\n\n"
                                        "Choose No (Recommended) to stay safe, or Yes to proceed for this session.",
                                        "XENO Anti-Phishing Shield",
                                        MessageBoxButtons.YesNo,
                                        MessageBoxIcon.Warning,
                                        MessageBoxDefaultButton.Button2,
                                    )
                                    if ans == DialogResult.Yes:
                                        phish_bypass_hosts.add(h_ph)
                                        if phish_allowlist is not None:
                                            try:
                                                phish_allowlist.add(h_ph, reason="user_bypass")
                                            except Exception:
                                                pass
                                        try:
                                            if core is not None:
                                                core.Navigate(u_ph)
                                        except Exception:
                                            pass

                                _ui_dispatch_async(eff_form, _prompt_phish)
                                return
                    except Exception:
                        pass
            if on_nav_start is not None:
                try:
                    on_nav_start(_s, args)
                except Exception:
                    pass

        def _on_accel(_s: Any, args: Any) -> None:
            try:
                from Microsoft.Web.WebView2.Core import CoreWebView2KeyEventKind
                if args.KeyEventKind not in (CoreWebView2KeyEventKind.KeyDown, CoreWebView2KeyEventKind.SystemKeyDown):
                    return
                vk = int(args.VirtualKey)
                key_obj = Keys(vk)
                from System.Windows.Forms import Control as _WfCtrl
                mods = _WfCtrl.ModifierKeys
                is_ctrl = bool(mods & Keys.Control)
                is_shift = bool(mods & Keys.Shift)
                is_alt = bool(mods & Keys.Alt)
                action = match_shortcut(is_ctrl, is_shift, is_alt, str(key_obj))
                if not action or action == "escape":
                    return
                if _dispatch_shortcut_action(action):
                    args.Handled = True
            except Exception:
                pass

        proc_reload_ts: List[float] = []

        def _on_failed(_s: Any, e: Any) -> None:
            kind_s = ""
            reason_s = ""
            exit_s = ""
            try:
                kind_s = str(getattr(e, "ProcessFailedKind", "") or "")
                reason_s = str(getattr(e, "Reason", "") or "")
                exit_s = str(getattr(e, "ExitCode", "") or "")
                print(
                    f"[xeno-host] PROCESS FAILED ({ws_id}): kind={kind_s} reason={reason_s} exit={exit_s}",
                    flush=True,
                )
            except Exception:
                pass

            nonlocal proc_reload_ts
            is_disp = False
            try:
                is_disp = bool(eff_form.IsDisposed or (wv is not None and wv.IsDisposed))
            except Exception:
                is_disp = True
            should_reload, proc_reload_ts = should_auto_reload_process_failed(
                kind_s,
                reason_s,
                host_closing[0],
                is_disp,
                proc_reload_ts,
                time.time(),
            )
            if not should_reload:
                return

            def _recover() -> None:
                if host_closing[0]:
                    return
                try:
                    if wv is not None and not wv.IsDisposed:
                        wv.Reload()
                        return
                except Exception:
                    pass
                if on_reload_fallback is not None:
                    try:
                        on_reload_fallback()
                    except Exception:
                        pass

            _ui_dispatch(eff_form, _recover)

        def _on_perm(_s: Any, args: Any) -> None:
            try:
                if daily is None:
                    return
                origin = str(args.Uri or "")
                kind = str(args.PermissionKind or "").lower()
                decision = daily.permission_for(origin, kind)
                if decision not in ("allow", "block"):
                    return
                from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState
                args.State = (
                    CoreWebView2PermissionState.Allow
                    if decision == "allow"
                    else CoreWebView2PermissionState.Deny
                )
                args.Handled = True
            except Exception:
                pass

        def _on_download(_s: Any, args: Any) -> None:
            try:
                op = args.DownloadOperation
                if op is None:
                    return
                if state_holder is not None:
                    state_holder["_last_download_ts"] = time.time()
                path_holder = [str(args.ResultFilePath or "")]
                if path_holder[0]:
                    dl_check = inspect_host_download(path_holder[0])
                    if dl_check.get("rtl_override") or dl_check.get("double_extension"):
                        dl_warn = (
                            f"Suspicious download filename detected: {dl_check.get('filename')}\n\n"
                            + "\n".join(str(r) for r in dl_check.get("reasons") or [])
                        )
                        _ui_dispatch_async(
                            eff_form,
                            lambda m=dl_warn: MessageBox.Show(m, "XENO Download Guard", MessageBoxButtons.OK, MessageBoxIcon.Warning),
                        )
                dl_handlers = state_holder.setdefault("_dl_handlers", []) if state_holder is not None else []
                state_cb_ref: List[Any] = []

                def _record() -> str:
                    cur_path = str(args.ResultFilePath or path_holder[0] or "")
                    path_holder[0] = cur_path
                    state_str = str(op.State)
                    if cur_path:
                        _update_download_shelf(cur_path, state_str)
                    if daily is not None and cur_path and not private and _ws_persist_allowed(ws_id):
                        try:
                            daily.record_download(
                                str(op.Uri or ""),
                                cur_path,
                                state_str,
                                safe_byte_count(op.TotalBytesToReceive),
                                safe_byte_count(op.BytesReceived),
                            )
                        except Exception as dl_exc:
                            print(f"[xeno-host] download record error: {dl_exc}", flush=True)
                    return state_str

                init_state = _record()
                init_low = init_state.lower()
                if path_holder[0] and "completed" not in init_low and "interrupted" not in init_low:
                    with dl_lock:
                        active_downloads[path_holder[0]] = op

                def _on_state(_s2: Any, _e2: Any) -> None:
                    try:
                        st = _record()
                        st_low = st.lower()
                        if "completed" in st_low or "interrupted" in st_low:
                            try:
                                op.StateChanged -= _on_state
                            except Exception:
                                pass
                            if state_cb_ref and state_cb_ref[0] in dl_handlers:
                                dl_handlers.remove(state_cb_ref[0])
                            if path_holder[0]:
                                with dl_lock:
                                    active_downloads.pop(path_holder[0], None)
                    except Exception as st_exc:
                        print(f"[xeno-host] download state error: {st_exc}", flush=True)

                state_cb_ref.append(_on_state)
                if "completed" not in init_low and "interrupted" not in init_low:
                    op.StateChanged += _on_state
                    dl_handlers.append(_on_state)
            except Exception as exc:
                print(f"[xeno-host] download starting error: {exc}", flush=True)

        def _on_fs_element(_s: Any, _e: Any) -> None:
            try:
                on = bool(core.ContainsFullScreenElement)
            except Exception:
                on = False
            if eff_form is form:
                element_fs[0] = on
                _ui_dispatch(form, lambda: _set_fullscreen(manual_fs[0] or element_fs[0]))
            else:
                def _apply_pip_fs() -> None:
                    try:
                        if eff_form is None or eff_form.IsDisposed:
                            return
                        if on:
                            eff_form.FormBorderStyle = getattr(FormBorderStyle, "None")
                            eff_form.WindowState = FormWindowState.Maximized
                        else:
                            eff_form.WindowState = FormWindowState.Normal
                            eff_form.FormBorderStyle = FormBorderStyle.Sizable
                    except Exception:
                        pass

                _ui_dispatch(eff_form, _apply_pip_fs)

        def _on_resp_received(_s: Any, args: Any) -> None:
            try:
                req_obj = getattr(args, "Request", None)
                resp_obj = getattr(args, "Response", None)
                if req_obj is None or resp_obj is None:
                    return
                src_uri = str(getattr(req_obj, "Uri", "") or "")
                hdrs = getattr(resp_obj, "Headers", None)
                if hdrs is None:
                    return
                orig_r = _site_origin(src_uri)
                if orig_r and src_uri.lower().startswith(("http://", "https://")):
                    captured: Dict[str, str] = {}
                    for _hn in (
                        "Strict-Transport-Security",
                        "Content-Security-Policy",
                        "X-Frame-Options",
                        "X-Content-Type-Options",
                        "Referrer-Policy",
                        "Permissions-Policy",
                        "Cross-Origin-Opener-Policy",
                        "Cross-Origin-Embedder-Policy",
                    ):
                        try:
                            if hdrs.Contains(_hn):
                                captured[_hn] = str(hdrs.GetHeader(_hn) or "")
                        except Exception:
                            pass
                    if captured or orig_r not in security_headers_by_origin:
                        if len(security_headers_by_origin) >= 256 and orig_r not in security_headers_by_origin:
                            security_headers_by_origin.pop(next(iter(security_headers_by_origin)), None)
                        security_headers_by_origin[orig_r] = captured
                if _netprof is None or not hasattr(_netprof, "parse_onion_location_header"):
                    return
                if not src_uri.lower().startswith("https://"):
                    return
                onion_hdr = ""
                try:
                    if hdrs.Contains("Onion-Location"):
                        onion_hdr = str(hdrs.GetHeader("Onion-Location") or "")
                except Exception:
                    onion_hdr = ""
                if not onion_hdr:
                    return
                parsed_onion = _netprof.parse_onion_location_header(onion_hdr, src_uri)
                if not parsed_onion:
                    return

                def _show_onion_banner(target_o: str = str(parsed_onion)) -> None:
                    onion_target_url[0] = target_o
                    onion_lbl.Text = f"🧅 .onion available: {target_o[:84]}"
                    onion_banner.Visible = True

                _ui_dispatch(eff_form, _show_onion_banner)
            except Exception:
                pass

        sec_tuple = (_on_start, _on_accel, _on_failed, _on_perm, _on_download, _on_fs_element, _on_resp_received)
        if state_holder is not None:
            state_holder["_sec_handlers"] = sec_tuple
        else:
            shield_handlers.append(sec_tuple)

        core.NavigationStarting += _on_start
        try:
            core.WebResourceResponseReceived += _on_resp_received
        except Exception:
            pass
        try:
            core.ProcessFailed += _on_failed
        except Exception:
            pass
        try:
            core.PermissionRequested += _on_perm
            core.DownloadStarting += _on_download
        except Exception:
            pass
        try:
            core.ContainsFullScreenElementChanged += _on_fs_element
        except Exception:
            pass
        try:
            # AcceleratorKeyPressed lives on the WinForms WebView2 control's CoreWebView2Controller in newer SDKs
            _ctrl = getattr(wv, "CoreWebView2Controller", None)
            if _ctrl is not None:
                _ctrl.AcceleratorKeyPressed += _on_accel
        except Exception:
            pass
        _attach_network_shield(core, env, state_holder=state_holder)
        _attach_webview_context_menu(core, env, ws_id, private=private, state_holder=state_holder)

        if initial_url:
            allowed_init, init_reason = _check_onion_nav(initial_url, ws_id)
            if not allowed_init:
                msg_i = init_reason or "Navigation to .onion is blocked under this workspace network profile."
                _ui_dispatch(eff_form, lambda m=msg_i: MessageBox.Show(m, "XENO Network Privacy", MessageBoxButtons.OK, MessageBoxIcon.Warning))
                return False
        return True

    def _init_tab_webview(tab: Dict[str, Any], initial_url: str, ws_id: str) -> None:
        wv = tab["wv"]

        def _with_env(env: Any) -> None:
            # Always runs on WinForms STA UI thread!
            try:
                if wv.IsDisposed:
                    return
                if tab.get("private"):
                    opts = env.CreateCoreWebView2ControllerOptions()
                    opts.IsInPrivateModeEnabled = True
                    tab["_controller_options"] = opts
                    init_task = wv.EnsureCoreWebView2Async(env, opts)
                else:
                    init_task = wv.EnsureCoreWebView2Async(env)
            except Exception as exc:
                print(f"[xeno-host] EnsureCoreWebView2Async error ({initial_url}): {exc}", flush=True)
                return

            def _after_init(t_init: Any) -> None:
                if t_init.IsFaulted:
                    print(f"[xeno-host] EnsureCoreWebView2Async faulted: {t_init.Exception}", flush=True)
                    return

                def _ui_ready() -> None:
                    try:
                        if wv.IsDisposed:
                            return
                        wv.DefaultBackgroundColor = c_bg
                        core = wv.CoreWebView2
                        if core is None:
                            print(f"[xeno-host] CoreWebView2 is None for {initial_url}", flush=True)
                            return
                        core.Settings.AreDefaultContextMenusEnabled = True
                        core.Settings.AreDevToolsEnabled = True
                        core.Settings.IsStatusBarEnabled = False
                        try:
                            pw_auto = bool(daily.get_setting("password_autosave", True)) if daily is not None else True
                            gen_auto = bool(daily.get_setting("general_autofill", True)) if daily is not None else True
                            core.Settings.IsPasswordAutosaveEnabled = pw_auto
                            core.Settings.IsGeneralAutofillEnabled = gen_auto
                        except Exception:
                            pass
                        try:
                            core.IsMuted = bool(tab.get("muted"))
                        except Exception:
                            pass
                        _apply_site_zoom(wv, initial_url, tab)
                        try:
                            _hover_js = (
                                "(() => {"
                                "if (window.__xenoHoverInstalled) return;"
                                "window.__xenoHoverInstalled = true;"
                                "let last = '';"
                                "const post = (u) => { if (u === last) return; last = u; "
                                "try { window.chrome.webview.postMessage({type:'hover_url', url:u}); } catch (_) {} };"
                                "document.addEventListener('mouseover', (e) => {"
                                "const a = e.target && e.target.closest ? e.target.closest('a[href]') : null;"
                                "post(a ? (a.href || '') : '');"
                                "}, {passive: true, capture: true});"
                                "document.addEventListener('mouseout', (e) => {"
                                "if (!e.relatedTarget) post('');"
                                "}, {passive: true, capture: true});"
                                "})();"
                            )
                            core.AddScriptToExecuteOnDocumentCreatedAsync(_hover_js)
                        except Exception:
                            pass
                        try:
                            if cookie_auto_reject_enabled[0]:
                                core.AddScriptToExecuteOnDocumentCreatedAsync(
                                    build_cookie_auto_reject_script(True)
                                )
                        except Exception:
                            pass
                        try:
                            if fingerprint_guard_enabled[0]:
                                core.AddScriptToExecuteOnDocumentCreatedAsync(
                                    build_fingerprint_guard_script(True)
                                )
                        except Exception:
                            pass
                        try:
                            core.AddScriptToExecuteOnDocumentCreatedAsync(build_host_referrer_policy_js())
                        except Exception:
                            pass
                        try:
                            core.AddScriptToExecuteOnDocumentCreatedAsync(
                                build_host_webrtc_mask_js(enabled=bool(fingerprint_guard_enabled[0]))
                            )
                        except Exception:
                            pass
                        try:
                            if typography_store is not None and initial_url:
                                _typo_js = typography_store.build_js_for_origin(_site_origin(initial_url))
                                if _typo_js:
                                    core.AddScriptToExecuteOnDocumentCreatedAsync(_typo_js)
                        except Exception:
                            pass
                        try:
                            dl_dir = os.path.join(profile_dir, "downloads")
                            if daily is not None:
                                dl_dir = str(daily.get_setting("download_dir") or "") or dl_dir
                            os.makedirs(dl_dir, exist_ok=True)
                            core.Profile.DefaultDownloadFolderPath = dl_dir
                        except Exception:
                            pass
                        try:
                            from Microsoft.Web.WebView2.Core import CoreWebView2PreferredColorScheme
                            core.Profile.PreferredColorScheme = CoreWebView2PreferredColorScheme.Dark
                        except Exception:
                            pass

                        def _on_tab_nav_start(_s: Any, args: Any) -> None:
                            try:
                                nav_id = int(getattr(args, "NavigationId", 0) or 0)
                            except Exception:
                                nav_id = 0
                            try:
                                req_uri = str(getattr(args, "Uri", "") or "")
                            except Exception:
                                req_uri = ""
                            if nav_id:
                                tab["_active_nav_id"] = nav_id
                            if req_uri.startswith(("http://", "https://")):
                                tab["_pending_nav_url"] = req_uri
                            tab["_nav_committed"] = False
                            tab["loading"] = True
                            schedule_tab_update(tab)
                            load_bar.BackColor = _ws_accent_color(current_ws[0])
                            if current_ws[0] == ws_id and _cur_tabs() and _cur_idx() < len(_cur_tabs()) and _cur_tabs()[_cur_idx()] is tab:
                                hover_bar.Visible = False

                        def _on_content_loading(_s: Any, args: Any) -> None:
                            try:
                                nav_id = int(getattr(args, "NavigationId", 0) or 0)
                            except Exception:
                                nav_id = 0
                            active_id = int(tab.get("_active_nav_id") or 0)
                            if not nav_id or not active_id or nav_id == active_id:
                                tab["_nav_committed"] = True

                        indexed_urls: Dict[str, float] = {}

                        def _on_done(_s: Any, e: Any) -> None:
                            try:
                                nav_id = int(getattr(e, "NavigationId", 0) or 0)
                            except Exception:
                                nav_id = 0
                            active_nav_id = int(tab.get("_active_nav_id") or 0)
                            if nav_id and active_nav_id and nav_id != active_nav_id:
                                return
                            tab["loading"] = False
                            schedule_tab_update(tab)
                            load_bar.BackColor = c_bar
                            try:
                                ok = bool(e.IsSuccess)
                                cur_src = str(core.Source or "")
                                u_now = cur_src or tab["url"]
                                target_url = str(tab.get("_pending_nav_url") or u_now)
                                _apply_site_zoom(wv, u_now, tab)
                                persist_ok = _ws_persist_allowed(ws_id)
                                print(f"[xeno-host] NAV {'OK' if ok else 'ERR'} ({ws_id}): {target_url if not ok else u_now}", flush=True)
                                if ok and u_now.startswith(("http://", "https://")):
                                    tab["_err_page_for"] = ""
                                    tab["_last_retry_url"] = ""
                                    tab["_pending_nav_url"] = ""
                                elif not ok:
                                    err_status = str(getattr(e, "WebErrorStatus", "") or "")
                                    now_ts = time.time()
                                    recent_dl = (now_ts - float(tab.get("_last_download_ts") or 0.0)) < 2.5
                                    recent_stop = (now_ts - float(tab.get("_last_stop_ts") or 0.0)) < 2.0
                                    if should_auto_retry_nav_error(
                                        err_status,
                                        target_url,
                                        is_closing=host_closing[0],
                                        nav_id=nav_id,
                                        active_nav_id=active_nav_id,
                                        nav_committed=bool(tab.get("_nav_committed")),
                                        current_source=cur_src,
                                        recent_download=recent_dl,
                                        recent_user_stop=recent_stop,
                                        last_retry_url=str(tab.get("_last_retry_url") or ""),
                                        last_retry_ts=float(tab.get("_last_retry_ts") or 0.0),
                                        now_ts=now_ts,
                                    ):
                                        tab["_last_retry_url"] = target_url
                                        tab["_last_retry_ts"] = now_ts
                                        tab["_err_page_for"] = ""
                                        retry_u = target_url
                                        _rt = Timer()
                                        _rt.Interval = 150

                                        def _retry_tick(_s_r: Any, _e_r: Any) -> None:
                                            try:
                                                _rt.Stop()
                                                _rt.Dispose()
                                            except Exception:
                                                pass
                                            try:
                                                if _rt in layout_timers:
                                                    layout_timers.remove(_rt)
                                            except ValueError:
                                                pass
                                            if host_closing[0]:
                                                return
                                            try:
                                                if not wv.IsDisposed and wv.CoreWebView2 is not None:
                                                    print(f"[xeno-host] AUTO-RETRY ({ws_id}, {err_status}): {retry_u}", flush=True)
                                                    wv.CoreWebView2.Navigate(retry_u)
                                            except Exception:
                                                pass

                                        _rt.Tick += _retry_tick
                                        _rt.Start()
                                        layout_timers.append(_rt)
                                        return
                                    if should_show_offline_error_page(
                                        ok,
                                        target_url,
                                        err_status,
                                        str(tab.get("_err_page_for") or ""),
                                        is_closing=host_closing[0],
                                        nav_id=nav_id,
                                        active_nav_id=active_nav_id,
                                    ):
                                        tab["_err_page_for"] = target_url
                                        try:
                                            _off_res = render_offline_reader_view(
                                                target_url,
                                                vault_or_path=_default_offline_vault_path(profile_dir),
                                                emit_png=False,
                                            )
                                            _err_html = (
                                                str(_off_res.get("safe_html") or "")
                                                if _off_res.get("ok")
                                                else build_offline_error_html(target_url, err_status)
                                            )
                                            core.NavigateToString(_err_html)
                                        except Exception as err_exc:
                                            print(f"[xeno-host] error page failed: {err_exc}", flush=True)
                                        return
                                if (
                                    ok
                                    and daily is not None
                                    and persist_ok
                                    and not tab.get("private")
                                    and u_now.startswith(("http://", "https://"))
                                    and not u_now.startswith(local_server_url.rstrip("/"))
                                ):
                                    hist_title = str(core.DocumentTitle or tab["title"] or "")
                                    threading.Thread(
                                        target=lambda u=u_now, t=hist_title: daily.record_visit(u, t),
                                        daemon=True,
                                    ).start()
                                if ok and not tab.get("private") and u_now.startswith(("http://", "https://")):
                                    for _us in userscripts.matching_scripts_for_url(u_now):
                                        try:
                                            core.ExecuteScriptAsync(wrap_userscript_js(_us["name"], _us["code"]))
                                        except Exception:
                                            pass
                                # Adblock v2 cosmetic CSS hiding & per-origin Force Dark mode
                                if ok and u_now.startswith(("http://", "https://")):
                                    if shield_enabled[0] and adblock_engine is not None:
                                        _cos_js = build_adblock_cosmetic_js(adblock_engine, u_now)
                                        if _cos_js:
                                            try:
                                                core.ExecuteScriptAsync(_cos_js)
                                            except Exception:
                                                pass
                                    if _pf_build_force_dark_toggle_js is not None:
                                        _orig_fd = _site_origin(u_now)
                                        if _orig_fd and _orig_fd in force_dark_origins:
                                            try:
                                                core.ExecuteScriptAsync(_pf_build_force_dark_toggle_js(True))
                                            except Exception:
                                                pass
                                # Silent background XPv4 semantic auto-indexing for Ctrl+K (never for private/non-persist tabs!).
                                now_t = time.time()
                                if ok and should_index_tab(
                                    u_now,
                                    private=bool(tab.get("private")),
                                    local_prefix=local_server_url.rstrip("/"),
                                    last_indexed_ts=indexed_urls.get(u_now, 0.0),
                                    now_ts=now_t,
                                    persist_allowed=persist_ok,
                                ):
                                    indexed_urls[u_now] = now_t
                                    js = 'JSON.stringify({title: document.title || "", text: (document.body ? document.body.innerText : "").slice(0, 3500)})'
                                    tk = core.ExecuteScriptAsync(js)

                                    def _send_snippet(res_tk: Any) -> None:
                                        try:
                                            raw_s = json.loads(str(res_tk.Result or '""'))
                                            info = json.loads(raw_s) if isinstance(raw_s, str) and raw_s else {}
                                            txt = str(info.get("text") or "").strip()
                                            if len(txt) >= 24:
                                                req = urllib.request.Request(
                                                    local_server_url.rstrip("/") + "/api/index-snippet",
                                                    data=json.dumps({
                                                        "url": u_now,
                                                        "title": str(info.get("title") or tab["title"] or u_now),
                                                        "text": txt,
                                                    }).encode("utf-8"),
                                                    headers=_api_headers({"Content-Type": "application/json"}),
                                                    method="POST",
                                                )
                                                urllib.request.urlopen(req, timeout=3.0).read()
                                        except Exception:
                                            pass

                                    tk.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_send_snippet))
                            except Exception:
                                pass

                        def _on_nav(_s: Any, _e: Any) -> None:
                            u = str(core.Source or "")
                            if u.startswith(("data:text/html", "about:blank")):
                                return  # keep the failed URL / xeno://newtab while NavigateToString HTML is shown
                            tab["url"] = u
                            tab["last_active_ts"] = time.time()
                            if current_ws[0] == ws_id and _cur_tabs() and _cur_idx() < len(_cur_tabs()) and _cur_tabs()[_cur_idx()] is tab:
                                url_box.Text = u
                                _update_lock(u)
                                _update_star_btn(u)

                        def _on_title(_s: Any, _e: Any) -> None:
                            new_t = str(core.DocumentTitle or tab["url"])
                            if new_t != tab["title"]:
                                tab["title"] = new_t
                                if current_ws[0] == ws_id:
                                    schedule_tab_update(tab)

                        def _on_audio_playing(_s: Any, _e: Any) -> None:
                            try:
                                playing = bool(core.IsDocumentPlayingAudio)
                            except Exception:
                                playing = False
                            if playing != bool(tab.get("playing_audio")):
                                tab["playing_audio"] = playing
                                if current_ws[0] == ws_id:
                                    schedule_tab_update(tab)

                        def _on_new_win(_s: Any, e: Any) -> None:
                            try:
                                uri = str(e.Uri or "")
                                if uri:
                                    e.Handled = True
                                    add_tab(uri, switch=True, ws_id=ws_id, private=bool(tab.get("private")), adjacent=True)
                            except Exception:
                                pass

                        def _on_favicon(_s: Any, _e: Any) -> None:
                            if tab.get("private"):
                                return
                            try:
                                furi = str(core.FaviconUri or "")
                                if furi:
                                    tab["favicon_uri"] = furi
                                    tid_f = int(tab.get("id") or 0)

                                    def _apply_tab_icon(bmp: Any) -> None:
                                        if current_ws[0] != ws_id:
                                            return
                                        for reg in (side_tab_widgets, top_tab_widgets):
                                            wr = reg.get(tid_f)
                                            if wr is not None and not wr["icon"].IsDisposed:
                                                wr["icon"].Image = bmp

                                    _fetch_favicon_async(
                                        tab["url"],
                                        favicon_uri=furi,
                                        on_loaded=_apply_tab_icon,
                                        private=bool(tab.get("private")),
                                        ws_id=ws_id,
                                    )
                            except Exception:
                                pass

                        def _on_web_msg(_s: Any, args: Any) -> None:
                            try:
                                raw_json = str(args.WebMessageAsJson or "")
                                if not raw_json:
                                    return
                                payload = json.loads(raw_json)
                                if not isinstance(payload, dict) or payload.get("type") != "hover_url":
                                    return
                                clean_u = sanitize_hover_url(payload.get("url"))

                                def _show_hover() -> None:
                                    if current_ws[0] != ws_id:
                                        return
                                    tl = _cur_tabs()
                                    if not tl or _cur_idx() >= len(tl) or tl[_cur_idx()] is not tab:
                                        return
                                    if clean_u:
                                        hover_bar.Text = clean_u
                                        hover_bar.Visible = True
                                        hover_bar.BringToFront()
                                    else:
                                        hover_bar.Visible = False

                                _ui_dispatch(form, _show_hover)
                            except Exception:
                                pass

                        # Keep strong Python references so GC never collects event handlers
                        tab["_handlers"] = (_on_done, _on_nav, _on_title, _on_new_win, _on_favicon, _on_web_msg, _on_audio_playing, _on_content_loading)
                        core.NavigationCompleted += _on_done
                        try:
                            core.ContentLoading += _on_content_loading
                        except Exception:
                            pass
                        core.SourceChanged += _on_nav
                        core.DocumentTitleChanged += _on_title
                        core.NewWindowRequested += _on_new_win
                        try:
                            core.IsDocumentPlayingAudioChanged += _on_audio_playing
                        except Exception:
                            pass
                        try:
                            core.WebMessageReceived += _on_web_msg
                        except Exception:
                            pass
                        try:
                            core.FaviconChanged += _on_favicon
                        except Exception:
                            pass

                        def _tab_crash_fallback() -> None:
                            try:
                                add_tab(tab["url"], switch=True, ws_id=ws_id, private=bool(tab.get("private")))
                            except Exception:
                                pass

                        if _configure_webview_security(
                            wv,
                            core,
                            env,
                            ws_id,
                            bool(tab.get("private")),
                            initial_url=initial_url,
                            owner_form=form,
                            state_holder=tab,
                            on_nav_start=_on_tab_nav_start,
                            on_reload_fallback=_tab_crash_fallback,
                        ):
                            if str(initial_url or "").lower().startswith("xeno://newtab"):
                                tab["url"] = "xeno://newtab"
                                tab["title"] = "XENO — New Tab"
                                core.NavigateToString(_build_current_ntp_html())
                            elif str(initial_url or "").lower().startswith("xeno://diagnostics"):
                                tab["url"] = "xeno://diagnostics"
                                tab["title"] = "XENO — Diagnostics"
                                core.NavigateToString(_build_current_diagnostics_html())
                            else:
                                core.Navigate(initial_url)
                    except Exception as exc:
                        print(f"[xeno-host] _ui_ready error ({initial_url}): {exc}", flush=True)

                _ui_dispatch(form, _ui_ready)

            init_task.ContinueWith(System.Action[System.Threading.Tasks.Task](_after_init))

        _get_or_create_env(ws_id, _with_env)

    def wake_tab(tab: Dict[str, Any], ws_id: str) -> None:
        if not tab.get("sleeping"):
            return
        wv = WebView2()
        wv.Dock = DockStyle.Fill
        wv.DefaultBackgroundColor = c_bg
        primary_host.Controls.Add(wv)
        tab["wv"] = wv
        tab["sleeping"] = False
        tab["last_active_ts"] = time.time()
        _init_tab_webview(tab, tab["url"], ws_id)

    def sleep_tab(idx: int, ws_id: Optional[str] = None) -> None:
        target_ws = ws_id or current_ws[0]
        tlist = workspace_tabs[target_ws]
        if idx < 0 or idx >= len(tlist):
            return
        tab = tlist[idx]
        if tab.get("sleeping") or tab["wv"] is None:
            return
        core = tab["wv"].CoreWebView2
        if core is not None and not tab.get("private") and _ws_persist_allowed(target_ws):
            try:
                cur_url = str(core.Source or tab["url"])
                cur_title = str(core.DocumentTitle or cur_url)
                tk = core.ExecuteScriptAsync("document.documentElement.outerHTML")

                def _save(task_res: Any) -> None:
                    try:
                        html = json.loads(str(task_res.Result or '""'))
                        if isinstance(html, str) and html:
                            body = _build_ingest_dom_payload(cur_url, cur_title, html)
                            req = urllib.request.Request(
                                local_server_url.rstrip("/") + "/api/ingest-dom",
                                data=body,
                                headers=_api_headers({"Content-Type": "application/json"}),
                                method="POST",
                            )
                            with urllib.request.urlopen(req, timeout=5.0) as resp:
                                resp.read()
                                status = int(getattr(resp, "status", 200))
                                if not (200 <= status < 300):
                                    print(f"[xeno-host] sleep_tab ingest-dom HTTP {status} for {cur_url}", flush=True)
                    except urllib.error.HTTPError as http_exc:
                        print(f"[xeno-host] sleep_tab ingest-dom HTTP {http_exc.code} for {cur_url}: {http_exc.reason}", flush=True)
                    except Exception as exc:
                        print(f"[xeno-host] sleep_tab ingest-dom error for {cur_url}: {exc}", flush=True)

                tk.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_save))
            except Exception:
                pass
        tab.pop("_handlers", None)
        tab.pop("_sec_handlers", None)
        tab.pop("_shield_handlers", None)
        tab.pop("_dl_handlers", None)
        try:
            primary_host.Controls.Remove(tab["wv"])
            tab["wv"].Dispose()
        except Exception:
            pass
        tab["wv"] = None
        tab["sleeping"] = True
        tab["loading"] = False
        tab["playing_audio"] = False
        if target_ws == current_ws[0]:
            _update_single_tab_widget(tab)
            _update_autosleep_label()

    def sleep_active_tab(_s: Any = None, _e: Any = None) -> None:
        sleep_tab(_cur_idx(), current_ws[0])

    def _hide_all_primary_webviews() -> None:
        for ws_list in workspace_tabs.values():
            for t in ws_list:
                if t["wv"] is not None:
                    t["wv"].Visible = False

    def switch_tab(idx: int) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        idx = max(0, min(len(tlist) - 1, idx))
        _set_cur_idx(idx)
        cur = tlist[idx]
        cur["last_active_ts"] = time.time()
        if mru_stack is not None:
            try:
                mru_stack.visit(f"{current_ws[0]}:{int(cur.get('id') or idx)}")
            except Exception:
                pass
        if cur.get("sleeping"):
            wake_tab(cur, current_ws[0])
        _hide_all_primary_webviews()
        if cur["wv"] is not None:
            cur["wv"].Visible = True
            _apply_site_zoom(cur["wv"], cur["url"], cur)
        url_box.Text = cur["url"]
        hover_bar.Visible = False
        _update_lock(cur["url"])
        _update_star_btn(cur["url"])
        _eph_cur_z = cur.get("_ephemeral_zoom")
        _update_zoom_badge(float(_eph_cur_z) if isinstance(_eph_cur_z, (int, float)) else _zoom_for(cur["url"]))
        refresh_sidebar_tabs()
        if find_bar.Visible:
            if find_box.Text.strip():
                _run_find(0)
            else:
                find_count_lbl.Text = "0 / 0"

    def _dispose_closed_tab(t: Dict[str, Any], ws_id: str) -> None:
        if not t.get("private") and _ws_persist_allowed(ws_id):
            closed_tabs.append({
                "url": str(t.get("url") or ""),
                "title": str(t.get("title") or ""),
                "ws_id": ws_id,
                "private": False,
                "closed_at": time.time(),
            })
            del closed_tabs[:-25]
        t.pop("_handlers", None)
        t.pop("_sec_handlers", None)
        t.pop("_shield_handlers", None)
        t.pop("_dl_handlers", None)
        tid = int(t.get("id") or 0)
        _dirty_tabs.pop(tid, None)
        try:
            if t["wv"] is not None:
                primary_host.Controls.Remove(t["wv"])
                t["wv"].Dispose()
        except Exception:
            pass
        t["wv"] = None
        if ws_id == current_ws[0]:
            _dispose_tab_widget(side_tab_widgets, sidebar_tabs_panel, tid)
            _dispose_tab_widget(top_tab_widgets, top_tabs_host, tid)

    def close_tab(idx: int, *, from_mouse: bool = False) -> None:
        tlist = _cur_tabs()
        if len(tlist) <= 1 or not (0 <= idx < len(tlist)):
            return
        if from_mouse and top_tab_bar.Visible and not tlist[idx].get("pinned") and locked_tab_width[0] is None:
            locked_tab_width[0] = last_normal_tab_width[0]
        old_active = _cur_idx()
        was_active = (idx == old_active)
        t = tlist.pop(idx)
        _dispose_closed_tab(t, current_ws[0])
        new_active = next_active_after_close(old_active, idx, len(tlist))
        _set_cur_idx(new_active)
        if was_active:
            switch_tab(new_active)
        else:
            # Inactive tab closed: NEVER disturb url_box, hover_bar, find_bar, or active WebView!
            if len(tlist) == 1:
                _update_single_tab_widget(tlist[0])
            _layout_top_tabs()
            _update_autosleep_label()
        try:
            _play_ui_sound("close")
        except Exception:
            pass

    def close_tab_by_id(tid: int, *, from_mouse: bool = False) -> None:
        idx = _index_of_tab_id(tid)
        if idx >= 0:
            close_tab(idx, from_mouse=from_mouse)

    def close_tabs_batch(indices: List[int]) -> None:
        tlist = _cur_tabs()
        if len(tlist) <= 1 or not indices:
            return
        uniq = sorted({i for i in indices if 0 <= i < len(tlist)}, reverse=True)
        # Always keep at least one tab open.
        if len(uniq) >= len(tlist):
            uniq = uniq[:-1]
        if not uniq:
            return
        active_tab = tlist[_cur_idx()]
        was_active_closed = False
        ws_id = current_ws[0]
        with _freeze_redraw(top_tabs_host), _freeze_redraw(sidebar_tabs_panel):
            for i in uniq:
                if tlist[i] is active_tab:
                    was_active_closed = True
                t_pop = tlist.pop(i)
                _dispose_closed_tab(t_pop, ws_id)
        if was_active_closed:
            new_active = max(0, min(len(tlist) - 1, _cur_idx()))
            switch_tab(new_active)
        else:
            new_active = next((k for k, item in enumerate(tlist) if item is active_tab), 0)
            _set_cur_idx(new_active)
            if len(tlist) == 1:
                _update_single_tab_widget(tlist[0])
            _layout_top_tabs()
            _update_autosleep_label()
        try:
            _play_ui_sound("close")
        except Exception:
            pass

    def reopen_closed_tab() -> None:
        while closed_tabs:
            rec = closed_tabs.pop()
            u = str(rec.get("url") or "")
            if not u:
                continue
            ws = str(rec.get("ws_id") or current_ws[0])
            if ws != current_ws[0]:
                switch_workspace(ws)
            add_tab(u, switch=True, private=bool(rec.get("private")))
            return

    def add_tab(
        url: str,
        switch: bool = True,
        ws_id: Optional[str] = None,
        private: bool = False,
        adjacent: bool = False,
    ) -> None:
        target_ws = ws_id or current_ws[0]
        locked_tab_width[0] = None
        wv = WebView2()
        wv.Dock = DockStyle.Fill
        wv.DefaultBackgroundColor = c_bg
        wv.Visible = False
        primary_host.Controls.Add(wv)
        tab = {
            "id": _alloc_tab_id(),
            "ws_id": target_ws,
            "wv": wv,
            "url": url,
            "title": urllib.parse.urlparse(url).hostname or "XENO",
            "sleeping": False,
            "pinned": False,
            "private": private,
            "muted": bool((not switch) and mute_background_tabs_enabled[0]),
            "playing_audio": False,
            "loading": False,
            "last_active_ts": time.time(),
        }
        tlist = workspace_tabs[target_ws]
        pos = compute_insert_index(tlist, workspace_active[target_ws], adjacent=adjacent)
        tlist.insert(pos, tab)
        if not switch and pos <= workspace_active[target_ws] and len(tlist) > 1:
            workspace_active[target_ws] += 1
        if target_ws == current_ws[0]:
            if switch:
                switch_tab(pos)
            else:
                refresh_sidebar_tabs()
        _init_tab_webview(tab, url, target_ws)
        try:
            _play_ui_sound("tab")
        except Exception:
            pass

    def add_sleeping_tab(url: str, ws_id: str) -> None:
        workspace_tabs[ws_id].append({
            "id": _alloc_tab_id(),
            "ws_id": ws_id,
            "wv": None,
            "url": url,
            "title": urllib.parse.urlparse(url).hostname or "XENO",
            "sleeping": True,
            "pinned": False,
            "private": False,
            "playing_audio": False,
            "loading": False,
            "last_active_ts": time.time(),
        })

    def switch_workspace(ws_id: str) -> None:
        ws_id = sanitize_workspace_id(ws_id)
        if ws_id not in workspace_tabs:
            return
        current_ws[0] = ws_id
        locked_tab_width[0] = None
        host_prefs["active_workspace"] = ws_id
        save_host_prefs(profile_dir, host_prefs)

        if not workspace_tabs[ws_id]:
            ws_session = os.path.join(workspace_profile_dir(profile_dir, ws_id), "session_tabs.json")
            saved, saved_active = load_session_state(ws_session)
            if saved:
                for u in saved:
                    add_sleeping_tab(u, ws_id)
                workspace_active[ws_id] = max(0, min(len(workspace_tabs[ws_id]) - 1, saved_active))
                switch_tab(workspace_active[ws_id])
            else:
                bms = load_workspace_bookmarks(profile_dir, ws_id)
                first_url = bms[0]["url"] if bms else _home_url()
                add_tab(first_url, switch=True, ws_id=ws_id)
        else:
            switch_tab(_cur_idx())
        refresh_workspace_bookmarks()
        refresh_sidebar_tabs()

    def navigate_active(raw: str) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        se_tpl = str(daily.get_setting("search_engine") or "") if daily is not None else ""
        u, stripped_params = normalize_nav_url_with_meta(
            raw,
            se_tpl,
            strip_trackers=strip_trackers_enabled[0],
        )
        if stripped_params:
            tracker_stripped_total[0] += len(stripped_params)
            orig_s = _site_origin(u)
            if orig_s:
                tracker_stripped_by_origin[orig_s] = tracker_stripped_by_origin.get(orig_s, 0) + len(stripped_params)
        if u.lower().startswith("xeno://newtab"):
            cur = tlist[_cur_idx()]
            cur["last_active_ts"] = time.time()
            cur["url"] = "xeno://newtab"
            cur["title"] = "XENO — New Tab"
            cur["_err_page_for"] = ""
            url_box.Text = "xeno://newtab"
            _update_lock("xeno://newtab")
            _update_star_btn("xeno://newtab")
            if cur.get("sleeping"):
                wake_tab(cur, current_ws[0])
                return
            try:
                if cur["wv"] is not None and cur["wv"].CoreWebView2 is not None:
                    cur["wv"].CoreWebView2.NavigateToString(_build_current_ntp_html())
            except Exception:
                pass
            return
        if u.lower().startswith("xeno://diagnostics"):
            cur = tlist[_cur_idx()]
            cur["last_active_ts"] = time.time()
            cur["url"] = "xeno://diagnostics"
            cur["title"] = "XENO — Diagnostics"
            cur["_err_page_for"] = ""
            url_box.Text = "xeno://diagnostics"
            _update_lock("xeno://diagnostics")
            _update_star_btn("xeno://diagnostics")
            if cur.get("sleeping"):
                wake_tab(cur, current_ws[0])
                return
            try:
                if cur["wv"] is not None and cur["wv"].CoreWebView2 is not None:
                    cur["wv"].CoreWebView2.NavigateToString(_build_current_diagnostics_html())
            except Exception:
                pass
            return
        if u.lower().startswith("xeno://offline"):
            cur = tlist[_cur_idx()]
            cur["last_active_ts"] = time.time()
            cur["url"] = "xeno://offline"
            cur["title"] = "XENO — Offline Reader"
            cur["_err_page_for"] = ""
            url_box.Text = "xeno://offline"
            _update_lock("xeno://offline")
            _update_star_btn("xeno://offline")
            if cur.get("sleeping"):
                wake_tab(cur, current_ws[0])
                return
            try:
                if cur["wv"] is not None and cur["wv"].CoreWebView2 is not None:
                    _q_off = urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get("url", [""])[0]
                    _off_view = render_offline_reader_view(
                        _q_off,
                        vault_or_path=_default_offline_vault_path(profile_dir),
                        emit_png=False,
                    )
                    cur["wv"].CoreWebView2.NavigateToString(
                        str(_off_view.get("safe_html") or build_offline_error_html(_q_off, "not_found"))
                    )
            except Exception:
                pass
            return
        fw_ok, fw_reason = check_host_navigation_firewall(u)
        if not fw_ok:
            MessageBox.Show(
                f"Navigation blocked by XENO Security Firewall ({fw_reason}).",
                "XENO Security Firewall",
                MessageBoxButtons.OK,
                MessageBoxIcon.Warning,
            )
            return
        allowed_onion, onion_reason = _check_onion_nav(u, current_ws[0])
        if not allowed_onion:
            MessageBox.Show(
                onion_reason or "Navigation to .onion is blocked under this workspace network profile.",
                "XENO Network Privacy",
                MessageBoxButtons.OK,
                MessageBoxIcon.Warning,
            )
            return
        cur = tlist[_cur_idx()]
        cur["last_active_ts"] = time.time()
        if cur.get("sleeping"):
            cur["url"] = u
            wake_tab(cur, current_ws[0])
            return
        cur["url"] = u
        cur["_err_page_for"] = ""
        cur["_last_retry_url"] = ""
        url_box.Text = u
        _update_lock(u)
        _update_star_btn(u)
        try:
            if cur["wv"] is not None and cur["wv"].CoreWebView2 is not None:
                cur["wv"].CoreWebView2.Navigate(u)
        except Exception:
            pass

    def bookmark_active_tab(_s: Any = None, _e: Any = None) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        cur = tlist[_cur_idx()]
        ws_id = current_ws[0]
        bms = load_workspace_bookmarks(profile_dir, ws_id)
        updated, _added = toggle_bookmark(bms, cur["url"], title=cur.get("title") or cur["url"])
        save_workspace_bookmarks(profile_dir, ws_id, updated)
        refresh_workspace_bookmarks()
        _update_star_btn(cur["url"])

    # --- Native Split-View (2 live WebView2 panes side-by-side) ---
    def _ensure_split_webview(initial_url: str, private: Optional[bool] = None) -> None:
        ws_id = current_ws[0]
        if private is None:
            tl = _cur_tabs()
            use_private = bool(tl[_cur_idx()].get("private")) if tl and _cur_idx() < len(tl) else False
        else:
            use_private = bool(private)
        if (
            split_wv_holder["wv"] is not None
            and split_wv_holder["ws"] == ws_id
            and bool(split_wv_holder.get("private")) == use_private
        ):
            allowed_nav, nav_reason = _check_onion_nav(initial_url, ws_id)
            if not allowed_nav:
                MessageBox.Show(
                    nav_reason or "Navigation to .onion is blocked under this workspace network profile.",
                    "XENO Network Privacy",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning,
                )
                return
            try:
                if split_wv_holder["wv"].CoreWebView2 is not None:
                    split_wv_holder["wv"].CoreWebView2.Navigate(initial_url)
            except Exception:
                pass
            return
        if split_wv_holder["wv"] is not None:
            try:
                split_wv_host.Controls.Remove(split_wv_holder["wv"])
                split_wv_holder["wv"].Dispose()
            except Exception:
                pass
        swv = WebView2()
        swv.Dock = DockStyle.Fill
        swv.DefaultBackgroundColor = c_bg
        split_wv_host.Controls.Add(swv)
        split_wv_holder["wv"] = swv
        split_wv_holder["ws"] = ws_id
        split_wv_holder["private"] = use_private

        def _with_env(env: Any) -> None:
            try:
                if swv.IsDisposed:
                    return
                if use_private:
                    opts = env.CreateCoreWebView2ControllerOptions()
                    opts.IsInPrivateModeEnabled = True
                    split_wv_holder["_controller_options"] = opts
                    t_init = swv.EnsureCoreWebView2Async(env, opts)
                else:
                    split_wv_holder.pop("_controller_options", None)
                    t_init = swv.EnsureCoreWebView2Async(env)
            except Exception as exc:
                print(f"[xeno-host] split EnsureCoreWebView2Async error: {exc}", flush=True)
                return

            def _ready(_t: Any) -> None:
                def _ui() -> None:
                    try:
                        if swv.IsDisposed:
                            return
                        swv.DefaultBackgroundColor = c_bg
                        core = swv.CoreWebView2
                        if core is not None:
                            def _on_split_src(_s: Any, _e: Any) -> None:
                                if not split_url_box.IsDisposed:
                                    split_url_box.Text = str(core.Source or "")

                            split_wv_holder["_src_handler"] = _on_split_src
                            core.SourceChanged += _on_split_src
                            if _configure_webview_security(
                                swv,
                                core,
                                env,
                                ws_id,
                                use_private,
                                initial_url=initial_url,
                                owner_form=form,
                                state_holder=split_wv_holder,
                            ):
                                core.Navigate(initial_url)
                    except Exception as exc:
                        print(f"[xeno-host] split _ui error: {exc}", flush=True)
                _ui_dispatch(form, _ui)

            t_init.ContinueWith(System.Action[System.Threading.Tasks.Task](_ready))

        _get_or_create_env(ws_id, _with_env)

    def toggle_split_view(_s: Any = None, _e: Any = None) -> None:
        split_open[0] = not split_open[0]
        split_container.Panel2Collapsed = not split_open[0]
        btn_split.BackColor = c_active if split_open[0] else c_btn
        if split_open[0]:
            try:
                split_container.SplitterDistance = max(px(320), split_container.Width // 2)
            except Exception:
                pass
            tl = _cur_tabs()
            cur_priv = bool(tl[_cur_idx()].get("private")) if tl and _cur_idx() < len(tl) else False
            _ensure_split_webview(_normalize_nav_url(split_url_box.Text), private=cur_priv)
            _resize_url_box()

    # --- Floating Always-on-Top Picture-in-Picture (PiP) ---
    def open_floating_pip(_s: Any = None, _e: Any = None, private: Optional[bool] = None) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        cur = tlist[_cur_idx()]
        pip_url = cur["url"]
        ws_id = current_ws[0]
        pip_private = bool(cur.get("private")) if private is None else bool(private)

        pf = Form()
        pf_prefix = "🕶 XENO PiP" if pip_private else "📺 XENO PiP"
        pf.Text = f"{pf_prefix} — {(cur['title'] or pip_url)[:36]}"
        pf.Size = Size(px(540), px(330))
        pf.MinimumSize = Size(px(320), px(200))
        pf.BackColor = c_bg
        pf.ForeColor = c_text
        pf.TopMost = True
        try:
            if form.Icon is not None:
                pf.Icon = form.Icon
        except Exception:
            pass
        pf.HandleCreated += lambda _s2, _e2: _apply_dwm_dark_to_hwnd(int(pf.Handle.ToInt64()))

        pbar = FlowLayoutPanel()
        pbar.Dock = DockStyle.Top
        pbar.Height = px(28)
        pbar.BackColor = c_bar
        pbar.FlowDirection = FlowDirection.LeftToRight
        pbar.WrapContents = False

        btn_pin = make_btn("📌 TopMost: ON", 104, fg=c_emerald, height=22, font=f_small)
        btn_alpha = make_btn("◐ 100%", 60, fg=c_cyan, height=22, font=f_small)
        btn_ret = make_btn("↩ Retour onglet", 102, fg=c_brass, height=22, font=f_small)

        def _toggle_top(_s2: Any, _e2: Any) -> None:
            pf.TopMost = not pf.TopMost
            btn_pin.Text = "📌 TopMost: ON" if pf.TopMost else "📌 TopMost: OFF"
            btn_pin.ForeColor = c_emerald if pf.TopMost else c_muted

        def _toggle_alpha(_s2: Any, _e2: Any) -> None:
            pf.Opacity = 0.85 if pf.Opacity > 0.95 else 1.0
            btn_alpha.Text = "◐ 85%" if pf.Opacity < 0.95 else "◐ 100%"

        def _return_tab(_s2: Any, _e2: Any) -> None:
            try:
                u_now = str(pwv.CoreWebView2.Source or pip_url) if pwv.CoreWebView2 is not None else pip_url
                add_tab(u_now, switch=True, ws_id=ws_id, private=pip_private)
                pf.Close()
            except Exception:
                pass

        btn_pin.Click += _toggle_top
        btn_alpha.Click += _toggle_alpha
        btn_ret.Click += _return_tab
        pbar.Controls.Add(btn_pin)
        pbar.Controls.Add(btn_alpha)
        pbar.Controls.Add(btn_ret)

        pwv = WebView2()
        pwv.Dock = DockStyle.Fill
        pwv.DefaultBackgroundColor = c_bg
        pf.Controls.Add(pwv)
        pf.Controls.Add(pbar)
        pf_opts_ref: List[Any] = []

        pf_state: Dict[str, Any] = {}

        def _pip_closed(_s2: Any, _e2: Any) -> None:
            try:
                if pf in pip_forms:
                    pip_forms.remove(pf)
            except ValueError:
                pass
            try:
                if not pwv.IsDisposed:
                    pwv.Dispose()
            except Exception:
                pass

        def _pip_shown(_s2: Any, _e2: Any) -> None:
            _apply_dwm_dark_to_hwnd(int(pf.Handle.ToInt64()))

            def _with_env(env: Any) -> None:
                if pf.IsDisposed or pwv.IsDisposed:
                    return
                if pip_private:
                    opts = env.CreateCoreWebView2ControllerOptions()
                    opts.IsInPrivateModeEnabled = True
                    pf_opts_ref.append(opts)
                    ti = pwv.EnsureCoreWebView2Async(env, opts)
                else:
                    ti = pwv.EnsureCoreWebView2Async(env)

                def _done(t_init: Any) -> None:
                    try:
                        if t_init.IsFaulted:
                            print(f"[xeno-host] pip EnsureCoreWebView2Async faulted: {t_init.Exception}", flush=True)
                            return
                    except Exception:
                        pass

                    def _ui() -> None:
                        try:
                            if pwv.IsDisposed:
                                return
                            pwv.DefaultBackgroundColor = c_bg
                            if pwv.CoreWebView2 is not None:
                                if _configure_webview_security(
                                    pwv,
                                    pwv.CoreWebView2,
                                    env,
                                    ws_id,
                                    pip_private,
                                    initial_url=pip_url,
                                    owner_form=pf,
                                    state_holder=pf_state,
                                ):
                                    pwv.CoreWebView2.Navigate(pip_url)
                                    print(f"[xeno-host] PIP NAV OK: {pip_url}", flush=True)
                        except Exception as exc:
                            print(f"[xeno-host] pip _ui error: {exc}", flush=True)
                    _ui_dispatch(pf, _ui)

                pf_state["_init_task"] = ti
                ti.ContinueWith(System.Action[System.Threading.Tasks.Task](_done))

            _get_or_create_env(ws_id, _with_env)

        pf.FormClosed += _pip_closed
        pf.Shown += _pip_shown
        pip_forms.append(pf)
        pf.Show()

    def extract_live_dom_to_xeno(_s: Any = None, _e: Any = None) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        cur = tlist[_cur_idx()]
        ws_id = current_ws[0]
        if cur.get("private") or not _ws_persist_allowed(ws_id):
            MessageBox.Show(
                "Reader extraction is disabled for Private and ephemeral/Tor workspaces.",
                "XENO Privacy",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information,
            )
            return
        if cur["wv"] is None or cur["wv"].CoreWebView2 is None:
            return
        core = cur["wv"].CoreWebView2
        cur_url = str(core.Source or cur["url"])
        cur_title = str(core.DocumentTitle or cur_url)
        task = core.ExecuteScriptAsync("document.documentElement.outerHTML")

        def _done(t: Any) -> None:
            try:
                html = json.loads(str(t.Result or '""'))
                if isinstance(html, str) and html:
                    body = _build_ingest_dom_payload(cur_url, cur_title, html)
                    req = urllib.request.Request(
                        local_server_url.rstrip("/") + "/api/ingest-dom",
                        data=body,
                        headers=_api_headers({"Content-Type": "application/json"}),
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=8.0) as resp:
                        resp.read()
                        status = int(getattr(resp, "status", 200))
                        if not (200 <= status < 300):
                            print(f"[xeno-host] extract ingest-dom HTTP {status} for {cur_url}", flush=True)
                            return
                    reader_url = local_server_url.rstrip("/") + "/?open=" + urllib.parse.quote(cur_url, safe="")
                    _ui_dispatch(form, lambda: add_tab(reader_url, switch=True))
            except urllib.error.HTTPError as http_exc:
                print(f"[xeno-host] extract ingest-dom HTTP {http_exc.code} for {cur_url}: {http_exc.reason}", flush=True)
            except Exception as exc:
                print(f"[xeno-host] extract ingest-dom error for {cur_url}: {exc}", flush=True)

        task.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_done))

    def toggle_sidebar(_s: Any = None, _e: Any = None) -> None:
        sidebar_panel.Visible = not sidebar_panel.Visible
        host_prefs["sidebar_visible"] = bool(sidebar_panel.Visible)
        save_host_prefs(profile_dir, host_prefs)
        try:
            if url_suggest.Visible:
                _hide_suggest()
        except Exception:
            pass
        _resize_url_box()

    def toggle_top_tabs(_s: Any = None, _e: Any = None) -> None:
        top_tabs_visible[0] = not top_tabs_visible[0]
        top_tab_bar.Visible = top_tabs_visible[0]
        host_prefs["top_tabs_visible"] = bool(top_tabs_visible[0])
        save_host_prefs(profile_dir, host_prefs)
        _sync_top_panel_height()
        _layout_top_tabs()
        _resize_url_box()

    def _set_fullscreen(on: bool) -> None:
        on = bool(on)
        if bool(is_fullscreen[0]) == on:
            return
        is_fullscreen[0] = on
        if on:
            form.WindowState = FormWindowState.Normal
            form.FormBorderStyle = getattr(FormBorderStyle, "None")
            top_panel.Visible = False
            sidebar_panel.Visible = False
            form.WindowState = FormWindowState.Maximized
        else:
            form.WindowState = FormWindowState.Normal
            form.FormBorderStyle = FormBorderStyle.Sizable
            top_panel.Visible = True
            top_tab_bar.Visible = top_tabs_visible[0]
            sidebar_panel.Visible = bool(host_prefs.get("sidebar_visible", True))
            _sync_top_panel_height()
            _resize_url_box()

    def toggle_fullscreen() -> None:
        manual_fs[0] = not manual_fs[0]
        _set_fullscreen(manual_fs[0] or element_fs[0])

    def toggle_zen_ui() -> None:
        zen_on = toggle_host_zen_mode(zen_state) if zen_state is not None else (not bool(is_fullscreen[0]))
        host_prefs["zen_mode"] = bool(zen_on)
        save_host_prefs(profile_dir, host_prefs)
        _set_fullscreen(bool(zen_on) or element_fs[0])

    def toggle_amoled_theme() -> None:
        next_theme = "obsidian" if active_theme[0] == "amoled" else "amoled"
        active_theme[0] = next_theme
        pal_toks = get_host_theme_palette(next_theme)
        bg_hex = pal_toks.get("bg", "#000000").lstrip("#")
        try:
            r, g, b = int(bg_hex[0:2], 16), int(bg_hex[2:4], 16), int(bg_hex[4:6], 16)
            form.BackColor = Color.FromArgb(r, g, b)
        except Exception:
            pass
        host_prefs["theme"] = next_theme
        save_host_prefs(profile_dir, host_prefs)

    def toggle_rtl_ui() -> None:
        rtl_ui_enabled[0] = not rtl_ui_enabled[0]
        host_prefs["rtl_ui"] = bool(rtl_ui_enabled[0])
        save_host_prefs(profile_dir, host_prefs)
        try:
            _ = compute_host_rtl_mirror([], int(form.ClientSize.Width), rtl=rtl_ui_enabled[0])
        except Exception:
            pass
        _resize_url_box()

    def toggle_always_on_top_ui(opacity: Optional[int] = None) -> None:
        nonlocal pin_opacity_cfg
        want_top = not bool(getattr(form, "TopMost", False))
        cur_op = int(opacity if opacity is not None else host_prefs.get("window_opacity", 100))
        pin_opacity_cfg = create_host_window_pin_opacity(always_on_top=want_top, opacity=cur_op)
        eff_op = int(pin_opacity_cfg.effective_opacity()) if pin_opacity_cfg is not None else max(50, min(100, cur_op))
        try:
            form.TopMost = want_top
            form.Opacity = float(eff_op) / 100.0
        except Exception:
            pass
        host_prefs["always_on_top"] = want_top
        host_prefs["window_opacity"] = eff_op
        save_host_prefs(profile_dir, host_prefs)

    def _cycle_mru_tab(step: int) -> None:
        tl_mru = _cur_tabs()
        if not tl_mru:
            return
        if mru_stack is not None and len(tl_mru) > 1:
            try:
                ws_now = current_ws[0]
                key_to_idx = {f"{ws_now}:{int(t.get('id') or i)}": i for i, t in enumerate(tl_mru)}
                mru_stack.sync(list(key_to_idx.keys()))
                target_key = mru_stack.cycle(steps=step)
                if target_key in key_to_idx:
                    switch_tab(key_to_idx[target_key])
                    return
            except Exception:
                pass
        switch_tab((_cur_idx() + step) % len(tl_mru))

    def toggle_bookmarks_bar() -> None:
        bm_visible[0] = not bm_visible[0]
        bm_strip.Visible = bm_visible[0]
        _sync_top_panel_height()

    def cycle_autosleep(_s: Any = None, _e: Any = None) -> None:
        host_prefs["auto_sleep_minutes"] = next_auto_sleep_minutes(int(host_prefs.get("auto_sleep_minutes", 10)))
        save_host_prefs(profile_dir, host_prefs)
        _update_autosleep_label()

    # --- Global Ctrl+K Command Palette & XPv4 Semantic Search Overlay ---
    def open_command_palette(_s: Any = None, _e: Any = None) -> None:
        pal = Form()
        pal.FormBorderStyle = getattr(FormBorderStyle, "None")
        pal.StartPosition = FormStartPosition.CenterParent
        pal.Size = Size(px(680), px(420))
        pal.BackColor = Color.FromArgb(14, 17, 25)
        pal.ForeColor = c_text
        pal.TopMost = True
        pal.Padding = Padding(px(12), px(12), px(12), px(12))

        hdr = Label()
        hdr.Dock = DockStyle.Top
        hdr.Height = px(22)
        hdr.Text = "⌘K  XENO COMMAND PALETTE & XPv4 SEMANTIC SEARCH  (Enter = Go · Esc = Close)"
        hdr.ForeColor = c_brass
        hdr.Font = f_small

        qbox = TextBox()
        qbox.Dock = DockStyle.Top
        qbox.Height = px(30)
        qbox.BackColor = c_bg
        qbox.ForeColor = c_text
        qbox.Font = f_mono
        qbox.BorderStyle = BorderStyle.FixedSingle

        lbox = ListBox()
        lbox.Dock = DockStyle.Fill
        lbox.BackColor = c_side
        lbox.ForeColor = c_text
        lbox.Font = f_ui
        lbox.BorderStyle = getattr(BorderStyle, "None")
        lbox.ItemHeight = px(26)

        pal.Controls.Add(lbox)
        pal.Controls.Add(qbox)
        pal.Controls.Add(hdr)

        items_state: List[Dict[str, Any]] = []
        xpv4_gen = [0]
        debounce_timer = Timer()
        debounce_timer.Interval = 150

        def _render_list(history_hits: Optional[List[Dict[str, Any]]] = None) -> None:
            res = build_command_palette_results(qbox.Text, workspace_tabs, history_hits=history_hits)
            items_state.clear()
            items_state.extend(res)
            lbox.BeginUpdate()
            try:
                lbox.Items.Clear()
                for r in items_state:
                    lbox.Items.Add(r["label"])
                if lbox.Items.Count > 0:
                    lbox.SelectedIndex = 0
            finally:
                lbox.EndUpdate()

        def _fetch_xpv4(q_text: str, gen: int) -> None:
            if len(q_text.strip()) < 2:
                return
            try:
                u = local_server_url.rstrip("/") + "/api/search?q=" + urllib.parse.quote(q_text.strip())
                req = urllib.request.Request(u, headers=_api_headers())
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                hits = data.get("results") or []
                if hits and gen == xpv4_gen[0] and not pal.IsDisposed:
                    def _refresh_if_gen(h_arg: List[Dict[str, Any]] = hits, g_arg: int = gen) -> None:
                        if g_arg == xpv4_gen[0]:
                            _render_list(h_arg)

                    _ui_dispatch(pal, _refresh_if_gen)
            except Exception:
                pass

        def _on_debounce_tick(_s2: Any, _e2: Any) -> None:
            debounce_timer.Stop()
            if pal.IsDisposed:
                return
            threading.Thread(target=_fetch_xpv4, args=(qbox.Text, xpv4_gen[0]), daemon=True).start()

        debounce_timer.Tick += _on_debounce_tick

        def _on_text(_s2: Any, _e2: Any) -> None:
            xpv4_gen[0] += 1
            _render_list()
            debounce_timer.Stop()
            if len(qbox.Text.strip()) >= 2:
                debounce_timer.Start()

        def _pal_closed(_s2: Any, _e2: Any) -> None:
            try:
                debounce_timer.Stop()
                debounce_timer.Dispose()
            except Exception:
                pass

        def _execute_selected() -> None:
            idx = lbox.SelectedIndex
            if idx < 0 or idx >= len(items_state):
                pal.Close()
                return
            item = items_state[idx]
            pal.Close()
            kind = item.get("kind")
            if kind == "calc":
                try:
                    from System.Windows.Forms import Clipboard
                    Clipboard.SetText(str(item.get("result") or ""))
                except Exception:
                    pass
                return
            if kind == "tab":
                ws_t = item["ws_id"]
                if ws_t != current_ws[0]:
                    switch_workspace(ws_t)
                switch_tab(int(item["idx"]))
            elif kind in ("history", "navigate"):
                add_tab(item["url"], switch=True)
            elif kind == "cmd":
                cid = item.get("id")
                if cid == "toggle_split":
                    toggle_split_view()
                elif cid == "open_pip":
                    open_floating_pip()
                elif cid == "sleep_tab":
                    sleep_active_tab()
                elif cid == "toggle_shield":
                    toggle_shield()
                elif cid == "toggle_sidebar":
                    toggle_sidebar()
                elif cid == "toggle_top_tabs":
                    toggle_top_tabs()
                elif cid == "extract_dom":
                    extract_live_dom_to_xeno()
                elif cid == "find_page":
                    open_find_bar()
                elif cid == "print_page":
                    _print_active()
                elif cid == "zoom_in":
                    _zoom_active(+0.1)
                elif cid == "zoom_out":
                    _zoom_active(-0.1)
                elif cid == "zoom_reset":
                    _zoom_active(0.0)
                elif cid == "open_settings":
                    open_settings_dialog()
                elif cid == "open_permissions":
                    open_permissions_dialog()
                elif cid == "open_passwords":
                    open_passwords_dialog()
                elif cid == "open_userscripts":
                    open_userscripts_dialog()
                elif cid == "open_sync":
                    open_sync_dialog()
                elif cid == "clear_data":
                    open_clear_data_dialog()
                elif cid == "open_history":
                    open_history_dialog()
                elif cid == "open_downloads":
                    open_downloads_dialog()
                elif cid == "private_tab":
                    open_private_tab()
                elif cid == "reopen_tab":
                    reopen_closed_tab()
                elif cid == "check_updates":
                    _check_updates_interactive()
                elif cid == "toggle_fullscreen":
                    toggle_fullscreen()
                elif cid == "open_ntp":
                    add_tab("xeno://newtab", switch=True)
                elif cid == "site_info":
                    open_site_info_dialog()
                elif cid == "force_dark":
                    toggle_force_dark_active()
                elif cid == "reading_list":
                    open_reading_list_dialog()
                elif cid == "domain_notes":
                    open_domain_notes_dialog()
                elif cid == "task_manager":
                    open_task_manager_dialog()
                elif cid == "screenshot":
                    capture_screenshot_active()
                elif cid == "shortcuts_help":
                    open_shortcuts_help_dialog()
                elif cid == "bookmark_manager":
                    open_bookmark_manager_dialog()
                elif cid == "paste_and_go":
                    _paste_and_go()
                elif cid == "session_snapshots":
                    open_session_snapshots_dialog()
                elif cid == "media_hub":
                    open_media_hub_dialog()
                elif cid == "qr_share":
                    open_qr_share_dialog()
                elif cid == "closed_tabs_picker":
                    open_closed_tabs_picker_dialog()
                elif cid == "open_diagnostics":
                    add_tab("xeno://diagnostics", switch=True)
                elif cid == "export_diagnostics":
                    export_diagnostics_interactive()
                elif cid == "manage_workspaces":
                    open_workspaces_dialog()
                elif cid == "dev_tools":
                    open_dev_tools_dialog()
                elif cid == "offline_reader":
                    open_offline_reader_dialog()
                elif cid == "verify_integrity":
                    verify_integrity_interactive()
                elif cid == "privacy_summary":
                    open_privacy_summary_dialog()
                elif cid == "domain_switcher":
                    open_domain_switcher_dialog()
                elif cid == "unified_search":
                    open_unified_search_dialog()
                elif cid == "profiles_manager":
                    open_profiles_manager_dialog()
                elif cid == "cold_start_report":
                    open_cold_start_dialog()
                elif cid == "crash_dumps":
                    open_crash_dumps_dialog()
                elif cid == "page_transforms":
                    open_page_transforms_dialog()
                elif cid == "export_profile":
                    export_portable_profile_interactive()
                elif cid and is_v11_host_command(cid):
                    if cid == "v11_zen_mode":
                        toggle_zen_ui()
                    elif cid == "v11_theme_amoled":
                        toggle_amoled_theme()
                    elif cid == "v11_rtl_mirror":
                        toggle_rtl_ui()
                    elif cid == "v11_window_pin_opacity":
                        toggle_always_on_top_ui()
                    elif cid == "v11_mru_stack":
                        _cycle_mru_tab(1)
                    elif cid == "v11_element_picker":
                        core_ep = _active_core()
                        if core_ep is not None:
                            try:
                                core_ep.ExecuteScriptAsync(build_host_element_picker_js())
                            except Exception:
                                pass
                    else:
                        v11_ctx: Dict[str, Any] = {"tabs": _cur_tabs(), "timer": pomodoro_timer}
                        if cid == "v11_pomodoro_eye_care":
                            v11_ctx["action"] = "start"
                        elif cid == "v11_bionic_reading":
                            tl_bio = _cur_tabs()
                            t_title = str(tl_bio[_cur_idx()].get("title") or "") if tl_bio and 0 <= _cur_idx() < len(tl_bio) else ""
                            v11_ctx["html"] = f"<p>{t_title or 'Bionic reading ready.'}</p>"
                        v11_res = dispatch_v11_host_command(cid, v11_ctx)
                        if not v11_res.get("ok"):
                            MessageBox.Show(str(v11_res.get("error") or "Command failed"), "XENO v11", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                elif cid and is_v12_host_command(cid):
                    v12_res = dispatch_v12_host_command(cid, {"tabs": _cur_tabs()})
                    if not v12_res.get("ok"):
                        MessageBox.Show(str(v12_res.get("error") or "Command failed"), "XENO v12", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                elif cid and cid.startswith("ws_"):
                    switch_workspace(cid[3:])

        def _pal_keydown(_s2: Any, e2: Any) -> None:
            if e2.KeyCode == Keys.Escape:
                e2.SuppressKeyPress = True
                pal.Close()
            elif e2.KeyCode == Keys.Enter:
                e2.SuppressKeyPress = True
                _execute_selected()
            elif e2.KeyCode == Keys.Down and lbox.Items.Count > 0:
                e2.SuppressKeyPress = True
                lbox.SelectedIndex = (lbox.SelectedIndex + 1) % lbox.Items.Count
            elif e2.KeyCode == Keys.Up and lbox.Items.Count > 0:
                e2.SuppressKeyPress = True
                lbox.SelectedIndex = (lbox.SelectedIndex - 1) % lbox.Items.Count

        def _on_pal_shown(_s2: Any, _e2: Any) -> None:
            _render_list()
            qbox.Focus()

        qbox.TextChanged += _on_text
        qbox.KeyDown += _pal_keydown
        lbox.DoubleClick += lambda _s2, _e2: _execute_selected()
        lbox.KeyDown += _pal_keydown
        pal.FormClosed += _pal_closed
        pal.Shown += _on_pal_shown
        pal.ShowDialog(form)

    # --- Daily-driver dialogs: Settings / Permissions / Clear Data / History / Downloads ---
    def _dialog_form(title: str, w: int, h: int) -> Any:
        d = Form()
        d.Text = title
        d.Size = Size(px(w), px(h))
        d.StartPosition = FormStartPosition.CenterParent
        d.BackColor = c_side
        d.ForeColor = c_text
        d.Font = f_ui
        d.MinimizeBox = False
        d.MaximizeBox = False
        d.FormBorderStyle = FormBorderStyle.FixedDialog
        try:
            if form.Icon is not None:
                d.Icon = form.Icon
        except Exception:
            pass
        d.HandleCreated += lambda _s2, _e2: _apply_dwm_dark_to_hwnd(int(d.Handle.ToInt64()))
        d.Shown += lambda _s2, _e2: _apply_dwm_dark_to_hwnd(int(d.Handle.ToInt64()))
        return d

    def _apply_live_settings() -> None:
        if daily is None:
            return
        try:
            dl = str(daily.get_setting("download_dir") or "") or os.path.join(profile_dir, "downloads")
            os.makedirs(dl, exist_ok=True)
        except Exception:
            dl = os.path.join(profile_dir, "downloads")
        pw = bool(daily.get_setting("password_autosave", True))
        gen = bool(daily.get_setting("general_autofill", True))
        for tlist in workspace_tabs.values():
            for t in tlist:
                wv2 = t.get("wv")
                try:
                    if wv2 is not None and not wv2.IsDisposed:
                        _apply_site_zoom(wv2, str(t.get("url") or ""))
                        if wv2.CoreWebView2 is not None:
                            wv2.CoreWebView2.Profile.DefaultDownloadFolderPath = dl
                            wv2.CoreWebView2.Settings.IsPasswordAutosaveEnabled = pw
                            wv2.CoreWebView2.Settings.IsGeneralAutofillEnabled = gen
                except Exception:
                    pass

    def toggle_force_dark_active(_s: Any = None, _e: Any = None) -> None:
        tlist = _cur_tabs()
        if not tlist or not (0 <= _cur_idx() < len(tlist)):
            return
        cur = tlist[_cur_idx()]
        orig = _site_origin(str(cur.get("url") or ""))
        if not orig:
            return
        if orig in force_dark_origins:
            force_dark_origins.discard(orig)
            enabled = False
        else:
            force_dark_origins.add(orig)
            enabled = True
        if not cur.get("private") and _ws_persist_allowed(current_ws[0]):
            host_prefs["force_dark_origins"] = sorted(force_dark_origins)
            save_host_prefs(profile_dir, host_prefs)
        if _pf_build_force_dark_toggle_js is not None:
            core = _active_core()
            if core is not None:
                try:
                    core.ExecuteScriptAsync(_pf_build_force_dark_toggle_js(enabled))
                except Exception:
                    pass

    def open_offline_reader_dialog(_s: Any = None, _e: Any = None) -> None:
        vault_path = _default_offline_vault_path(profile_dir)
        cached_urls = list_offline_reader_urls(vault_path)
        if not cached_urls:
            MessageBox.Show(
                f"No cached pages found in XVM vault:\n{vault_path}",
                "XENO Offline Reader (P4 XL-Engine)",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information,
            )
            return
        d = _dialog_form("XENO Offline Vault Reader (P4 XL-Engine)", 680, 420)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        for cu in cached_urls:
            lb.Items.Add(cu)
        if lb.Items.Count > 0:
            lb.SelectedIndex = 0
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)

        def _open_selected(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if not (0 <= sel < len(cached_urls)):
                return
            target_u = cached_urls[sel]
            view = render_offline_reader_view(target_u, vault_or_path=vault_path, emit_png=False)
            d.Close()
            core = _active_core()
            if core is not None:
                try:
                    core.NavigateToString(str(view.get("safe_html") or build_offline_error_html(target_u, "not_found")))
                except Exception:
                    pass

        b_op = make_btn("Open Cached Page", 150, fg=c_emerald, height=30)
        b_op.SetBounds(px(10), px(7), px(150), px(30))
        b_op.Click += _open_selected
        b_cl = make_btn("Close", 90, fg=c_muted, height=30)
        b_cl.SetBounds(px(570), px(7), px(90), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_op)
        bot.Controls.Add(b_cl)
        d.CancelButton = b_cl
        lb.DoubleClick += _open_selected
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.ShowDialog(form)

    def verify_integrity_interactive(_s: Any = None, _e: Any = None) -> None:
        app_root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        kdir = os.path.join(app_root, "kernels")
        targets: List[str] = []
        if os.path.isdir(kdir):
            for fn in sorted(os.listdir(kdir)):
                if fn.lower().endswith((".dll", ".so", ".dylib")):
                    targets.append(os.path.join(kdir, fn))
        if not targets:
            MessageBox.Show("No kernel binaries found to verify.", "XENO Integrity", MessageBoxButtons.OK, MessageBoxIcon.Information)
            return
        try:
            manifest = generate_host_integrity_manifest(targets, base_dir=app_root)
            result = verify_host_integrity_manifest(manifest, base_dir=app_root)
            report = render_integrity_report(result)
            MessageBox.Show(
                report["text"],
                "XENO Integrity Verification (SHA-256)",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information if result.get("ok") else MessageBoxIcon.Warning,
            )
        except Exception as exc:
            MessageBox.Show(str(exc), "XENO Integrity Verification", MessageBoxButtons.OK, MessageBoxIcon.Warning)

    def open_privacy_summary_dialog(_s: Any = None, _e: Any = None) -> None:
        burn_count = len(getattr(burn_registry, "registered", ())) if burn_registry is not None else 0
        report = render_privacy_toggles_report(host_prefs, ephemeral=False, burn_targets=burn_count)
        MessageBox.Show(report["text"], "XENO Privacy & Shield Summary", MessageBoxButtons.OK, MessageBoxIcon.Information)

    def open_domain_switcher_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Quick Domain Switcher (Ctrl+Shift+G)", 680, 420)
        qbox = TextBox()
        qbox.Dock = DockStyle.Top
        qbox.BackColor = c_bar
        qbox.ForeColor = c_text
        qbox.Font = f_mono
        out = TextBox()
        out.Multiline = True
        out.ReadOnly = True
        out.Dock = DockStyle.Fill
        out.ScrollBars = ScrollBars.Vertical
        out.BackColor = c_bg
        out.ForeColor = c_text
        out.Font = f_mono

        def _refresh_groups(_s2: Any = None, _e2: Any = None) -> None:
            flat = [
                {"ws_id": wid, "idx": i, "title": str(t.get("title") or ""), "url": str(t.get("url") or "")}
                for wid, tl in workspace_tabs.items()
                for i, t in enumerate(tl)
            ]
            out.Text = render_domain_switcher_report(flat, query=str(qbox.Text or ""))

        qbox.TextChanged += _refresh_groups
        d.Controls.Add(out)
        d.Controls.Add(qbox)
        d.Shown += _refresh_groups
        d.ShowDialog(form)

    def open_unified_search_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Unified Knowledge Search", 720, 460)
        qbox = TextBox()
        qbox.Dock = DockStyle.Top
        qbox.BackColor = c_bar
        qbox.ForeColor = c_text
        qbox.Font = f_mono
        out = TextBox()
        out.Multiline = True
        out.ReadOnly = True
        out.Dock = DockStyle.Fill
        out.ScrollBars = ScrollBars.Vertical
        out.BackColor = c_bg
        out.ForeColor = c_text
        out.Font = f_mono

        def _run_search(_s2: Any = None, _e2: Any = None) -> None:
            q = str(qbox.Text or "").strip()
            bms = load_workspace_bookmarks(profile_dir, current_ws[0])
            rlist = reading_list_store.list_items() if reading_list_store is not None and hasattr(reading_list_store, "list_items") else []
            notes_map = domain_notes_store.list_notes() if domain_notes_store is not None and hasattr(domain_notes_store, "list_notes") else {}
            hist = daily.list_history(limit=200) if daily is not None and hasattr(daily, "list_history") else []
            hits = search_unified_knowledge(q, bookmarks=bms, reading_list=rlist, notes=notes_map, history=hist)
            out.Text = render_unified_search_report(q, hits)["text"]

        qbox.TextChanged += _run_search
        d.Controls.Add(out)
        d.Controls.Add(qbox)
        d.Shown += _run_search
        d.ShowDialog(form)

    def open_profiles_manager_dialog(_s: Any = None, _e: Any = None) -> None:
        profs = profile_mgr.list_profiles() if profile_mgr is not None else []
        rep = render_profiles_summary_report(
            profs,
            active_profile=profile_name,
            root_dir=str(getattr(profile_mgr, "root_dir", "") or ""),
        )
        MessageBox.Show(rep["text"], "XENO Profiles Manager", MessageBoxButtons.OK, MessageBoxIcon.Information)

    def open_cold_start_dialog(_s: Any = None, _e: Any = None) -> None:
        summary = cold_start_profiler.summary() if cold_start_profiler is not None else {"total_ms": 0.0, "phases": {}}
        rep = render_cold_start_report(summary)
        MessageBox.Show(rep["text"], "XENO Cold-Start Profiler", MessageBoxButtons.OK, MessageBoxIcon.Information)

    def open_crash_dumps_dialog(_s: Any = None, _e: Any = None) -> None:
        dumps = crash_ring.list_reports() if crash_ring is not None else []
        ddir = os.path.join(profile_dir, "crashes")
        rep = render_crash_dumps_report(dumps, dump_dir=ddir, max_files=10)
        MessageBox.Show(rep["text"], "XENO Crash Reports Ring-Buffer", MessageBoxButtons.OK, MessageBoxIcon.Information)

    def open_page_transforms_dialog(_s: Any = None, _e: Any = None) -> None:
        transforms = get_safe_page_transforms()
        if not transforms:
            MessageBox.Show("No safe page transforms available.", "XENO Page Transforms", MessageBoxButtons.OK, MessageBoxIcon.Information)
            return
        d = _dialog_form("XENO Safe Page Transforms", 420, 320)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        names = list(transforms.keys())
        for n in names:
            lb.Items.Add(n)
        if lb.Items.Count > 0:
            lb.SelectedIndex = 0
        btn = make_btn("Apply Transform", 140, fg=c_emerald, height=30)
        btn.Dock = DockStyle.Bottom

        def _apply_tr(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(names):
                core = _active_core()
                if core is not None:
                    try:
                        core.ExecuteScriptAsync(build_safe_page_transform_js(names[sel]))
                    except Exception:
                        pass
                d.Close()

        btn.Click += _apply_tr
        lb.DoubleClick += _apply_tr
        d.Controls.Add(lb)
        d.Controls.Add(btn)
        d.ShowDialog(form)

    def export_portable_profile_interactive(_s: Any = None, _e: Any = None) -> None:
        try:
            out_zip = os.path.join(profile_dir, f"xeno_profile_export_{int(time.time())}.zip")
            res = export_host_portable_profile(profile_dir, out_zip, include_vault=False)
            MessageBox.Show(
                f"Exported portable profile to:\n{out_zip}\nFiles: {res.get('file_count', 0)}",
                "XENO Export Portable Profile",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information,
            )
        except Exception as exc:
            MessageBox.Show(str(exc), "XENO Export Portable Profile", MessageBoxButtons.OK, MessageBoxIcon.Warning)

    def export_diagnostics_interactive(_s: Any = None, _e: Any = None) -> None:
        if _diag_export_zip is None:
            MessageBox.Show("Diagnostics exporter unavailable.", "XENO Diagnostics", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        try:
            from System.Windows.Forms import SaveFileDialog
            sfd = SaveFileDialog()
            sfd.Filter = "ZIP archives (*.zip)|*.zip"
            sfd.FileName = "xeno-diagnostics.zip"
            if sfd.ShowDialog(form) != DialogResult.OK:
                return
            info: Dict[str, Any] = {
                "version": XENO_CURRENT_VERSION,
                "platform": sys.platform,
                "python": sys.version.split()[0],
                "active_workspace": current_ws[0],
                "tab_counts": {k: len(v) for k, v in workspace_tabs.items()},
                "shield_enabled": bool(shield_enabled[0]),
                "shield_blocked": int(shield_blocked[0]),
                "doh_preset": str(host_prefs.get("doh_preset", "off")),
                "custom_workspaces_count": len(host_prefs.get("custom_workspaces") or []),
            }
            res = export_host_diagnostics_bundle(str(sfd.FileName), info, logs=[])
            MessageBox.Show(
                f"Exported anonymized diagnostics bundle:\n{res['path']}\n\nSHA-256: {res['sha256']}\nSize: {res['size_bytes']} bytes",
                "XENO Diagnostics Export",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information,
            )
        except Exception as exc:
            MessageBox.Show(str(exc), "XENO Diagnostics Export", MessageBoxButtons.OK, MessageBoxIcon.Warning)

    def open_workspaces_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Custom Workspaces", 600, 400)
        top_p = Panel()
        top_p.Dock = DockStyle.Top
        top_p.Height = px(44)
        top_p.BackColor = c_bar
        tb_name = TextBox()
        tb_name.SetBounds(px(10), px(10), px(290), px(24))
        tb_name.BackColor = c_bg
        tb_name.ForeColor = c_text
        tb_name.Font = f_mono
        tb_name.BorderStyle = BorderStyle.FixedSingle
        b_add = make_btn("Add", 90, fg=c_emerald, height=26, font=f_small)
        b_add.SetBounds(px(308), px(9), px(90), px(26))
        b_ren = make_btn("Rename", 90, fg=c_cyan, height=26, font=f_small)
        b_ren.SetBounds(px(406), px(9), px(90), px(26))
        top_p.Controls.Add(tb_name)
        top_p.Controls.Add(b_add)
        top_p.Controls.Add(b_ren)

        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        rows_cw: List[Dict[str, Any]] = []

        def _refresh_cw() -> None:
            rows_cw[:] = normalize_custom_workspaces(host_prefs.get("custom_workspaces"))
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for w in rows_cw:
                    lb.Items.Add(f"{w['id']:<18}  |  {w['label']}")
            finally:
                lb.EndUpdate()

        def _do_add(_s2: Any = None, _e2: Any = None) -> None:
            nm = tb_name.Text.strip()
            if not nm:
                return
            try:
                add_custom_workspace(host_prefs, nm)
                save_host_prefs(profile_dir, host_prefs)
                tb_name.Text = ""
                _refresh_cw()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Workspaces", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _do_ren(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            nm = tb_name.Text.strip()
            if 0 <= idx < len(rows_cw) and nm:
                try:
                    rename_custom_workspace(host_prefs, str(rows_cw[idx]["id"]), nm)
                    save_host_prefs(profile_dir, host_prefs)
                    tb_name.Text = ""
                    _refresh_cw()
                except Exception as exc:
                    MessageBox.Show(str(exc), "XENO Workspaces", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(42)
        b_cl = make_btn("Close", 90, fg=c_muted, height=28)
        b_cl.SetBounds(px(490), px(7), px(90), px(28))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_cl)
        b_add.Click += _do_add
        b_ren.Click += _do_ren
        d.CancelButton = b_cl
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.Controls.Add(top_p)
        d.Shown += lambda _s2, _e2: _refresh_cw()
        d.ShowDialog(form)

    def open_dev_tools_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Offline Dev Tools (JWT / Base64 / JSON / XML)", 780, 540)
        top_p = Panel()
        top_p.Dock = DockStyle.Top
        top_p.Height = px(44)
        top_p.BackColor = c_bar
        cb_mode = ComboBox()
        cb_mode.DropDownStyle = ComboBoxStyle.DropDownList
        cb_mode.SetBounds(px(10), px(10), px(190), px(24))
        cb_mode.BackColor = c_bg
        cb_mode.ForeColor = c_text
        _dt_modes = ("json_pretty", "xml_pretty", "base64_encode", "base64_decode", "jwt_decode")
        for m_name in _dt_modes:
            cb_mode.Items.Add(m_name)
        cb_mode.SelectedIndex = 0
        b_run = make_btn("Transform", 110, fg=c_emerald, height=26, font=f_small)
        b_run.SetBounds(px(210), px(9), px(110), px(26))
        b_cp = make_btn("Copy Output", 116, fg=c_cyan, height=26, font=f_small)
        b_cp.SetBounds(px(328), px(9), px(116), px(26))
        top_p.Controls.Add(cb_mode)
        top_p.Controls.Add(b_run)
        top_p.Controls.Add(b_cp)

        lbl_in = Label()
        lbl_in.Dock = DockStyle.Top
        lbl_in.Height = px(20)
        lbl_in.Text = "  Input (offline — zero network calls; JWT signatures are NOT verified)"
        lbl_in.ForeColor = c_muted
        lbl_in.Font = f_small

        tb_in = TextBox()
        tb_in.Multiline = True
        tb_in.ScrollBars = ScrollBars.Vertical
        tb_in.Dock = DockStyle.Top
        tb_in.Height = px(180)
        tb_in.BackColor = c_bg
        tb_in.ForeColor = c_text
        tb_in.Font = f_mono
        tb_in.BorderStyle = BorderStyle.FixedSingle

        tb_out = TextBox()
        tb_out.Multiline = True
        tb_out.ReadOnly = True
        tb_out.ScrollBars = ScrollBars.Vertical
        tb_out.Dock = DockStyle.Fill
        tb_out.BackColor = c_bg
        tb_out.ForeColor = c_cyan
        tb_out.Font = f_mono
        tb_out.BorderStyle = BorderStyle.FixedSingle

        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(42)
        b_cl = make_btn("Close", 90, fg=c_muted, height=28)
        b_cl.SetBounds(px(668), px(7), px(90), px(28))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_cl)

        def _do_run(_s2: Any = None, _e2: Any = None) -> None:
            mode_s = str(cb_mode.SelectedItem or "json_pretty")
            try:
                res = run_dev_tool(mode_s, tb_in.Text)
                tb_out.Text = str(res.get("output") or "")
                tb_out.ForeColor = c_cyan
            except Exception as exc:
                tb_out.Text = f"Error: {exc}"
                tb_out.ForeColor = c_amber

        b_run.Click += _do_run
        b_cp.Click += lambda _s2, _e2: _copy_text(tb_out.Text)
        d.CancelButton = b_cl
        d.Controls.Add(tb_out)
        d.Controls.Add(tb_in)
        d.Controls.Add(lbl_in)
        d.Controls.Add(bot)
        d.Controls.Add(top_p)
        d.ShowDialog(form)

    def open_qr_share_dialog(_s: Any = None, _e: Any = None) -> None:
        tlist = _cur_tabs()
        cur_u = str(tlist[_cur_idx()].get("url") or "") if tlist and 0 <= _cur_idx() < len(tlist) else ""
        if not cur_u or not cur_u.startswith(("http://", "https://")):
            MessageBox.Show("Open an http:// or https:// page to share a QR code.", "XENO QR Share", MessageBoxButtons.OK, MessageBoxIcon.Information)
            return
        if _pf_encode_qr_matrix is None:
            MessageBox.Show("QR encoder module is unavailable.", "XENO QR Share", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        try:
            matrix = _pf_encode_qr_matrix(cur_u)
        except Exception as exc:
            MessageBox.Show(f"Could not encode URL as QR code:\n{exc}", "XENO QR Share", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        quiet = 2
        mod_n = len(matrix)
        total_m = mod_n + 2 * quiet
        cell_px = max(4, min(10, 260 // max(1, total_m)))
        img_px = total_m * cell_px
        qr_bmp: Any = None
        try:
            qr_bmp = Bitmap(img_px, img_px)
            from System.Drawing import Brushes, Graphics
            g = Graphics.FromImage(qr_bmp)
            try:
                g.FillRectangle(Brushes.White, 0, 0, img_px, img_px)
                for r_i, row_m in enumerate(matrix):
                    for c_i, cell_v in enumerate(row_m):
                        if cell_v:
                            g.FillRectangle(Brushes.Black, (c_i + quiet) * cell_px, (r_i + quiet) * cell_px, cell_px, cell_px)
            finally:
                g.Dispose()
        except Exception as exc:
            MessageBox.Show(f"Failed to render QR bitmap: {exc}", "XENO QR Share", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return

        d = _dialog_form("XENO QR Code Share", 380, 420)
        pic_qr = PictureBox()
        pic_qr.Image = qr_bmp
        pic_qr.SizeMode = PictureBoxSizeMode.CenterImage
        pic_qr.Dock = DockStyle.Fill
        pic_qr.BackColor = c_bg
        lbl_u = Label()
        lbl_u.Dock = DockStyle.Top
        lbl_u.Height = px(44)
        lbl_u.Padding = Padding(px(10), px(8), px(10), px(4))
        lbl_u.ForeColor = c_brass
        lbl_u.Font = f_small
        lbl_u.Text = cur_u[:120]
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        b_cp = make_btn("Copy URL", 110, fg=c_cyan, height=28)
        b_cp.SetBounds(px(12), px(8), px(110), px(28))
        b_cp.Click += lambda _s2, _e2: _copy_text(cur_u)
        b_cl = make_btn("Close", 90, fg=c_muted, height=28)
        b_cl.SetBounds(px(266), px(8), px(90), px(28))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_cp)
        bot.Controls.Add(b_cl)
        d.CancelButton = b_cl
        d.Controls.Add(pic_qr)
        d.Controls.Add(bot)
        d.Controls.Add(lbl_u)
        d.FormClosed += lambda _s2, _e2: _retired_bmps.append(qr_bmp)
        d.ShowDialog(form)

    def open_site_info_dialog(_s: Any = None, _e: Any = None) -> None:
        tlist = _cur_tabs()
        cur = tlist[_cur_idx()] if tlist and 0 <= _cur_idx() < len(tlist) else {}
        cur_u = str(cur.get("url") or "")
        orig = _site_origin(cur_u)
        perms_for_site: Dict[str, Any] = {}
        if daily is not None and orig:
            try:
                for p in daily.list_permissions():
                    if str(p.get("origin") or "") == orig:
                        perms_for_site[str(p.get("kind") or "")] = str(p.get("decision") or "")
            except Exception:
                pass
        info = build_site_info_for_url(
            cur_u,
            engine=adblock_engine,
            blocked_count=blocked_by_origin.get(orig, 0),
            permissions=perms_for_site,
            zoom=_zoom_for(cur_u),
            force_dark=(orig in force_dark_origins),
            tracker_stripped=tracker_stripped_by_origin.get(orig, 0),
        )
        d = _dialog_form("XENO Site Info & Shield", 460, 400)
        p_main = Panel()
        p_main.Dock = DockStyle.Fill
        p_main.Padding = Padding(px(14), px(12), px(14), px(12))
        d.Controls.Add(p_main)

        sec_audit = build_site_security_audit(cur_u, security_headers_by_origin.get(orig))
        hdr_audit = sec_audit.get("headers") or {}
        homo_audit = sec_audit.get("homograph") or {}
        hdr_grade = str(hdr_audit.get("grade") or "N/A")
        hdr_score = int(hdr_audit.get("score") or 0)
        hdr_note = ""
        if homo_audit.get("suspicious"):
            hdr_note = f"\n⚠ IDN SPOOF RISK: {homo_audit.get('warning') or homo_audit.get('display_host')}"
        elif homo_audit.get("punycode"):
            hdr_note = f"\nℹ Punycode: {homo_audit.get('display_host')}"
        elif hdr_audit.get("findings"):
            hdr_note = f"\n• {str(hdr_audit['findings'][0])[:64]}"

        lbl_conn = Label()
        lbl_conn.SetBounds(px(14), px(12), px(420), px(24))
        lbl_conn.Font = f_ui
        lbl_conn.ForeColor = c_amber if homo_audit.get("suspicious") else (c_emerald if info["is_secure"] else c_amber)
        lbl_conn.Text = f"●  {info['connection_label']}   ·   Headers: {hdr_grade} ({hdr_score}/100)"

        lbl_host = Label()
        lbl_host.SetBounds(px(14), px(38), px(420), px(22))
        lbl_host.Font = f_mono
        lbl_host.ForeColor = c_text
        lbl_host.Text = info["origin"] or info["host"] or cur_u[:60]

        lbl_stats = Label()
        lbl_stats.SetBounds(px(14), px(68), px(420), px(82))
        lbl_stats.Font = f_small
        lbl_stats.ForeColor = c_amber if homo_audit.get("suspicious") else c_muted
        if _hd_format_site_info_text is not None:
            lbl_stats.Text = _hd_format_site_info_text(
                info,
                sec_audit,
                shield_blocked_total=int(shield_blocked[0]),
                tracker_stripped_total=int(tracker_stripped_total[0]),
            )
        else:
            lbl_stats.Text = (
                f"Ads/trackers blocked (site): {info['blocked_count']}  (total: {shield_blocked[0]})\n"
                f"Tracking params stripped (site): {info['tracker_stripped']}  (total: {tracker_stripped_total[0]})\n"
                f"Global Privacy Control: {'Sec-GPC: 1' if info['gpc_enabled'] else 'Off'}   ·   "
                f"Zoom: {int(round(info['zoom'] * 100))}%"
                f"{hdr_note}"
            )

        b_pause = make_btn(
            "Resume Shield" if info["adblock_paused"] else "Pause Shield",
            140,
            fg=c_emerald if info["adblock_paused"] else c_amber,
            height=30,
        )
        b_pause.SetBounds(px(14), px(162), px(140), px(30))

        def _do_pause(_s2: Any = None, _e2: Any = None) -> None:
            now_paused = toggle_adblock_site_pause(adblock_engine, cur_u)
            b_pause.Text = "Resume Shield" if now_paused else "Pause Shield"
            b_pause.ForeColor = c_emerald if now_paused else c_amber

        b_pause.Click += _do_pause

        b_dark = make_btn(
            "Force Dark: ON" if info["force_dark"] else "Force Dark: OFF",
            140,
            fg=c_brass if info["force_dark"] else c_muted,
            height=30,
        )
        b_dark.SetBounds(px(164), px(162), px(140), px(30))

        def _do_dark(_s2: Any = None, _e2: Any = None) -> None:
            toggle_force_dark_active()
            on_now = orig in force_dark_origins
            b_dark.Text = "Force Dark: ON" if on_now else "Force Dark: OFF"
            b_dark.ForeColor = c_brass if on_now else c_muted

        b_dark.Click += _do_dark

        b_zreset = make_btn("Reset Zoom", 118, fg=c_cyan, height=30)
        b_zreset.SetBounds(px(314), px(162), px(118), px(30))
        b_zreset.Click += lambda _s2, _e2: _zoom_active(0.0)

        b_qr = make_btn("QR Code Share", 140, fg=c_brass, height=30)
        b_qr.SetBounds(px(14), px(204), px(140), px(30))

        def _open_qr_from_info(_s2: Any = None, _e2: Any = None) -> None:
            d.Close()
            open_qr_share_dialog()

        b_qr.Click += _open_qr_from_info

        b_perms_open = make_btn("Open Permissions Manager", 200, fg=c_cyan, height=30)
        b_perms_open.SetBounds(px(164), px(204), px(200), px(30))

        def _open_perms_from_info(_s2: Any = None, _e2: Any = None) -> None:
            d.Close()
            open_permissions_dialog()

        b_perms_open.Click += _open_perms_from_info

        b_tls = make_btn("TLS Cert (#71)", 140, fg=c_emerald, height=30)
        b_tls.SetBounds(px(14), px(246), px(140), px(30))

        def _inspect_tls(_s2: Any = None, _e2: Any = None) -> None:
            if not orig or not orig.lower().startswith("https://"):
                MessageBox.Show("TLS inspection is available on https:// origins.", "XENO TLS Certificate", MessageBoxButtons.OK, MessageBoxIcon.Information)
                return

            def _tls_worker() -> None:
                cert = inspect_site_tls_certificate(orig)
                rep = render_tls_certificate_report(cert)
                _ui_dispatch(
                    form,
                    lambda: MessageBox.Show(
                        rep["text"],
                        "XENO TLS Certificate Inspector",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Warning if cert.get("error") or cert.get("expired") else MessageBoxIcon.Information,
                    ),
                )

            threading.Thread(target=_tls_worker, daemon=True).start()

        b_tls.Click += _inspect_tls

        b_storage = make_btn("Site Storage", 140, fg=c_amber, height=30)
        b_storage.SetBounds(px(164), px(246), px(140), px(30))

        def _inspect_storage(_s2: Any = None, _e2: Any = None) -> None:
            core = _active_core()
            if core is None or not orig or not orig.lower().startswith(("http://", "https://")):
                MessageBox.Show("Site storage inspection requires an active http(s) tab.", "XENO Site Storage", MessageBoxButtons.OK, MessageBoxIcon.Information)
                return
            try:
                js_insp = build_site_storage_inspect_script(orig)
                task_s = core.ExecuteScriptAsync(js_insp)
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Site Storage", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return

            def _on_storage(res_tk: Any) -> None:
                try:
                    snap = json.loads(str(res_tk.Result or "{}"))
                    if not isinstance(snap, dict):
                        snap = {"error": "Unexpected snapshot"}
                except Exception as exc:
                    snap = {"error": str(exc)}
                rep = render_site_storage_report(orig, snap)

                def _prompt_purge() -> None:
                    ans = MessageBox.Show(
                        rep["text"] + "\n\nPurge storage for this origin?",
                        "XENO Site Storage Inspector",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Question,
                    )
                    if ans == DialogResult.Yes:
                        try:
                            core.ExecuteScriptAsync(build_site_storage_purge_script(orig))
                        except Exception:
                            pass

                _ui_dispatch(form, _prompt_purge)

            task_s.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_on_storage))

        b_storage.Click += _inspect_storage

        b_integrity = make_btn("Integrity", 118, fg=c_brass, height=30)
        b_integrity.SetBounds(px(314), px(246), px(118), px(30))
        b_integrity.Click += verify_integrity_interactive

        b_cl = make_btn("Close", 96, fg=c_muted, height=30)
        b_cl.SetBounds(px(336), px(292), px(96), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        d.CancelButton = b_cl
        for _ctrl_s in (lbl_conn, lbl_host, lbl_stats, b_pause, b_dark, b_zreset, b_qr, b_perms_open, b_tls, b_storage, b_integrity, b_cl):
            p_main.Controls.Add(_ctrl_s)
        d.ShowDialog(form)

    def open_closed_tabs_picker_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Recently Closed Tabs (Ctrl+Shift+H)", 720, 440)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        idx_map: List[int] = []

        def _refresh() -> None:
            lb.Items.Clear()
            idx_map.clear()
            for orig_i in range(len(closed_tabs) - 1, -1, -1):
                rec = closed_tabs[orig_i]
                u = str(rec.get("url") or "")
                ttl = str(rec.get("title") or u)[:38]
                ws = str(rec.get("ws_id") or current_ws[0]).upper()
                lb.Items.Add(f"[{ws}] {ttl} — {u[:64]}")
                idx_map.append(orig_i)
            if lb.Items.Count > 0:
                lb.SelectedIndex = 0
            else:
                lb.Items.Add("(No recently closed tabs)")

        def _restore_selected(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if not (0 <= sel < len(idx_map)):
                return
            orig_i = idx_map[sel]
            if not (0 <= orig_i < len(closed_tabs)):
                return
            rec = closed_tabs.pop(orig_i)
            u = str(rec.get("url") or "")
            ws = str(rec.get("ws_id") or current_ws[0])
            d.Close()
            if u:
                if ws != current_ws[0]:
                    switch_workspace(ws)
                add_tab(u, switch=True, private=bool(rec.get("private")))

        def _clear_closed(_s2: Any = None, _e2: Any = None) -> None:
            closed_tabs.clear()
            _refresh()

        def _on_key(_s2: Any, e2: Any) -> None:
            if e2.KeyCode == Keys.Enter:
                e2.SuppressKeyPress = True
                _restore_selected()

        lb.DoubleClick += _restore_selected
        lb.KeyDown += _on_key
        b_res = make_btn("Restore Tab", 120, fg=c_brass, height=30)
        b_res.SetBounds(px(12), px(7), px(120), px(30))
        b_res.Click += _restore_selected
        b_clr = make_btn("Clear List", 110, fg=c_amber, height=30)
        b_clr.SetBounds(px(140), px(7), px(110), px(30))
        b_clr.Click += _clear_closed
        b_cl = make_btn("Close", 90, fg=c_muted, height=30)
        b_cl.SetBounds(px(610), px(7), px(90), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        d.CancelButton = b_cl
        bot.Controls.Add(b_res)
        bot.Controls.Add(b_clr)
        bot.Controls.Add(b_cl)
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        _refresh()
        d.ShowDialog(form)

    def open_reading_list_dialog(_s: Any = None, _e: Any = None) -> None:
        if reading_list_store is None:
            MessageBox.Show("Reading List store unavailable.", "XENO Reading List", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        d = _dialog_form("XENO Reading List (Ctrl+Shift+R)", 760, 480)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        items_state: List[Dict[str, Any]] = []

        def _refresh() -> None:
            items_state[:] = reading_list_store.list_articles()
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for it in items_state:
                    mark = "✓" if it.get("read") else "●"
                    lb.Items.Add(f"{mark}  {str(it.get('title') or '')[:44]:<44}  |  {str(it.get('url') or '')}")
            finally:
                lb.EndUpdate()

        def _add_cur(_s2: Any = None, _e2: Any = None) -> None:
            tl = _cur_tabs()
            if not tl or not (0 <= _cur_idx() < len(tl)):
                return
            cur_t = tl[_cur_idx()]
            try:
                reading_list_store.add(str(cur_t.get("url") or ""), title=str(cur_t.get("title") or ""))
                _refresh()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Reading List", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _sel_item() -> Optional[Dict[str, Any]]:
            idx = lb.SelectedIndex
            return items_state[idx] if 0 <= idx < len(items_state) else None

        def _open_sel(_s2: Any = None, _e2: Any = None) -> None:
            it = _sel_item()
            if it:
                add_tab(str(it["url"]), switch=True)
                d.Close()

        def _toggle_read(_s2: Any = None, _e2: Any = None) -> None:
            it = _sel_item()
            if it:
                reading_list_store.mark_read(it["id"], not bool(it.get("read")))
                _refresh()

        def _del_sel(_s2: Any = None, _e2: Any = None) -> None:
            it = _sel_item()
            if it:
                reading_list_store.delete(it["id"])
                _refresh()

        b_add = make_btn("Add current page", 140, fg=c_emerald, height=30)
        b_add.SetBounds(px(8), px(7), px(140), px(30))
        b_add.Click += _add_cur
        b_open = make_btn("Open", 88, fg=c_cyan, height=30)
        b_open.SetBounds(px(156), px(7), px(88), px(30))
        b_open.Click += _open_sel
        b_mark = make_btn("Toggle Read", 110, fg=c_brass, height=30)
        b_mark.SetBounds(px(252), px(7), px(110), px(30))
        b_mark.Click += _toggle_read
        b_rem = make_btn("Remove", 90, fg=c_amber, height=30)
        b_rem.SetBounds(px(370), px(7), px(90), px(30))
        b_rem.Click += _del_sel
        b_cl = make_btn("Close", 90, fg=c_muted, height=30)
        b_cl.SetBounds(px(646), px(7), px(90), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        for _b in (b_add, b_open, b_mark, b_rem, b_cl):
            bot.Controls.Add(_b)
        d.CancelButton = b_cl
        lb.DoubleClick += _open_sel
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def open_domain_notes_dialog(_s: Any = None, _e: Any = None) -> None:
        if domain_notes_store is None:
            MessageBox.Show("Domain Notes store unavailable.", "XENO Notes", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        tl = _cur_tabs()
        cur_u = str(tl[_cur_idx()].get("url") or "") if tl and 0 <= _cur_idx() < len(tl) else ""
        host_key = (urllib.parse.urlparse(cur_u).hostname or "").lower().rstrip(".") or "global"
        d = _dialog_form(f"XENO Scratchpad — {host_key} (Ctrl+Shift+E)", 640, 440)
        lbl_h = Label()
        lbl_h.Dock = DockStyle.Top
        lbl_h.Height = px(28)
        lbl_h.ForeColor = c_brass
        lbl_h.Padding = Padding(px(10), px(6), px(10), px(2))
        lbl_h.Text = f"Markdown notes for: {host_key}"
        tb_note = TextBox()
        tb_note.Dock = DockStyle.Fill
        tb_note.Multiline = True
        tb_note.ScrollBars = ScrollBars.Vertical
        tb_note.BackColor = c_bg
        tb_note.ForeColor = c_text
        tb_note.Font = f_mono
        tb_note.BorderStyle = BorderStyle.FixedSingle
        tb_note.Text = domain_notes_store.get_global_note() if host_key == "global" else domain_notes_store.get_note(host_key)
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)

        def _save_note(_s2: Any = None, _e2: Any = None) -> None:
            if host_key == "global":
                domain_notes_store.set_global_note(tb_note.Text)
            else:
                domain_notes_store.set_note(host_key, tb_note.Text)
            d.Close()

        def _clear_note(_s2: Any = None, _e2: Any = None) -> None:
            tb_note.Text = ""
            if host_key == "global":
                domain_notes_store.set_global_note("")
            else:
                domain_notes_store.delete_note(host_key)

        b_sv = make_btn("Save", 100, fg=c_emerald, height=30)
        b_sv.SetBounds(px(8), px(7), px(100), px(30))
        b_sv.Click += _save_note
        b_cr = make_btn("Clear", 90, fg=c_amber, height=30)
        b_cr.SetBounds(px(116), px(7), px(90), px(30))
        b_cr.Click += _clear_note
        b_cl = make_btn("Close", 90, fg=c_muted, height=30)
        b_cl.SetBounds(px(526), px(7), px(90), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_sv)
        bot.Controls.Add(b_cr)
        bot.Controls.Add(b_cl)
        d.CancelButton = b_cl
        d.Controls.Add(tb_note)
        d.Controls.Add(bot)
        d.Controls.Add(lbl_h)
        d.ShowDialog(form)

    def open_task_manager_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Tab Task Manager & Duplicates (Shift+Esc)", 820, 500)
        lbl_mem = Label()
        lbl_mem.Dock = DockStyle.Top
        lbl_mem.Height = px(30)
        lbl_mem.ForeColor = c_brass
        lbl_mem.Padding = Padding(px(10), px(6), px(10), px(4))
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        rows_ref: List[Tuple[str, int]] = []

        def _refresh() -> None:
            all_tab_dicts: List[Dict[str, Any]] = []
            rows_ref.clear()
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for wid, tl in workspace_tabs.items():
                    for idx, t in enumerate(tl):
                        td: Dict[str, Any] = {
                            "url": str(t.get("url") or ""),
                            "title": str(t.get("title") or ""),
                            "suspended": bool(t.get("sleeping")),
                            "audible": bool(t.get("playing_audio")),
                        }
                        all_tab_dicts.append(td)
                        est_single = _pf_estimate_tab_memory_mb([td]) if _pf_estimate_tab_memory_mb is not None else 0.0
                        state_s = "SLEEP" if t.get("sleeping") else ("AUDIO" if t.get("playing_audio") else "LIVE ")
                        lb.Items.Add(f"[{wid.upper():<7}] {state_s}  {est_single:5.0f} MB  |  {td['title'][:36]:<36}  |  {td['url'][:48]}")
                        rows_ref.append((wid, idx))
            finally:
                lb.EndUpdate()
            total_mb = _pf_estimate_tab_memory_mb(all_tab_dicts) if _pf_estimate_tab_memory_mb is not None else 0.0
            dups = _pf_find_duplicate_tabs(all_tab_dicts) if _pf_find_duplicate_tabs is not None else []
            dup_count = sum(max(0, len(g) - 1) for g in dups)
            gui_res = collect_gui_resources()
            mem_budget = collect_memory_budget(tab_count=len(all_tab_dicts))
            if gui_res.get("supported"):
                gui_txt = f"   ·   GDI: {gui_res['gdi_objects']}   ·   USER: {gui_res['user_objects']}"
            else:
                gui_txt = "   ·   GDI/USER: n/a"
            budget_txt = (
                f"   ·   Budget: {mem_budget.get('rss_mb', 0.0):.1f}/{mem_budget.get('budget_mb', 150.0):.0f} MB"
                f" [{'OK' if mem_budget.get('within_budget', True) else 'OVER'}]"
            )
            lbl_mem.Text = (
                f"Tabs: {len(all_tab_dicts)}   ·   Est. RAM: {total_mb:.1f} MB   ·   "
                f"Duplicate tabs: {dup_count}{gui_txt}{budget_txt}"
            )

        def _dedupe(_s2: Any = None, _e2: Any = None) -> None:
            tl = _cur_tabs()
            seen_u: set[str] = set()
            to_close: List[int] = []
            for idx, t in enumerate(tl):
                if t.get("pinned"):
                    continue
                u = str(t.get("url") or "").split("#", 1)[0].strip().lower()
                if u and u in seen_u:
                    to_close.append(idx)
                elif u:
                    seen_u.add(u)
            if to_close:
                close_tabs_batch(sorted(to_close, reverse=True))
            _refresh()

        def _sleep_idle(_s2: Any = None, _e2: Any = None) -> None:
            tl = _cur_tabs()
            aidx = _cur_idx()
            local_pref = local_server_url.rstrip("/")
            for idx in range(len(tl)):
                t = tl[idx]
                if idx == aidx or t.get("pinned") or t.get("sleeping"):
                    continue
                if str(t.get("url") or "").startswith(local_pref):
                    continue
                sleep_tab(idx, current_ws[0])
            _refresh()

        def _jump(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(rows_ref):
                wid, idx = rows_ref[sel]
                if wid != current_ws[0]:
                    switch_workspace(wid)
                switch_tab(idx)
                d.Close()

        b_dd = make_btn("Close Duplicates", 140, fg=c_amber, height=30)
        b_dd.SetBounds(px(8), px(7), px(140), px(30))
        b_dd.Click += _dedupe
        b_sl = make_btn("Sleep Idle Tabs", 140, fg=c_cyan, height=30)
        b_sl.SetBounds(px(156), px(7), px(140), px(30))
        b_sl.Click += _sleep_idle
        b_jp = make_btn("Switch To", 100, fg=c_emerald, height=30)
        b_jp.SetBounds(px(304), px(7), px(100), px(30))
        b_jp.Click += _jump
        b_cl = make_btn("Close", 90, fg=c_muted, height=30)
        b_cl.SetBounds(px(706), px(7), px(90), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        for _b in (b_dd, b_sl, b_jp, b_cl):
            bot.Controls.Add(_b)
        d.CancelButton = b_cl
        lb.DoubleClick += _jump
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.Controls.Add(lbl_mem)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def capture_screenshot_active(_s: Any = None, _e: Any = None) -> None:
        core = _active_core()
        if core is None:
            MessageBox.Show("No active WebView2 tab to capture.", "XENO Screenshot", MessageBoxButtons.OK, MessageBoxIcon.Information)
            return
        shots_dir = os.path.join(profile_dir, "downloads", "Screenshots")
        os.makedirs(shots_dir, exist_ok=True)
        out_path = os.path.join(shots_dir, f"xeno-shot-{int(time.time())}.png")
        try:
            from System.IO import FileMode, FileStream
            from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
            fs = FileStream(out_path, FileMode.Create)
            tk = core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, fs)

            def _after_shot(t_s: Any) -> None:
                try:
                    fs.Dispose()
                except Exception:
                    pass
                failed = False
                try:
                    failed = bool(t_s.IsFaulted)
                except Exception:
                    pass
                msg = f"Screenshot saved to:\n{out_path}" if not failed else "Screenshot capture failed."
                _ui_dispatch(form, lambda m=msg: MessageBox.Show(m, "XENO Screenshot", MessageBoxButtons.OK, MessageBoxIcon.Information))

            tk.ContinueWith(System.Action[System.Threading.Tasks.Task](_after_shot))
        except Exception as exc:
            MessageBox.Show(f"CapturePreviewAsync unavailable:\n{exc}", "XENO Screenshot", MessageBoxButtons.OK, MessageBoxIcon.Warning)

    def open_shortcuts_help_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Keyboard Shortcuts (Ctrl+/)", 640, 520)
        tb = TextBox()
        tb.Dock = DockStyle.Fill
        tb.Multiline = True
        tb.ReadOnly = True
        tb.ScrollBars = ScrollBars.Vertical
        tb.BackColor = c_bg
        tb.ForeColor = c_text
        tb.Font = f_mono
        tb.BorderStyle = BorderStyle.FixedSingle
        if _hd_format_shortcuts_help_text is not None:
            tb.Text = _hd_format_shortcuts_help_text(_SHORTCUTS_CATALOG)
        else:
            lines_out: List[str] = []
            for cat in _SHORTCUTS_CATALOG:
                lines_out.append(f"=== {str(cat.get('category') or '').upper()} ===")
                for item in cat.get("items") or []:
                    lines_out.append(f"  {str(item.get('keys') or ''):<22}  {item.get('action') or ''}")
                lines_out.append("")
            lines_out.append("=== V8.0 INTEGRATED HOST ===")
            for ks, act_desc in (
                ("Ctrl+Shift+D", "Toggle Force-Dark mode for current site"),
                ("Ctrl+Shift+R", "Open Reading List"),
                ("Ctrl+Shift+E", "Open Per-Domain Scratchpad Notes"),
                ("Shift+Esc", "Open Tab Task Manager & Duplicates"),
                ("Ctrl+Shift+S", "Capture Page Screenshot (PNG)"),
                ("Ctrl+Shift+O", "Open Bookmark Folders Manager"),
                ("Ctrl+Shift+V", "Paste-and-Go in Omnibox"),
                ("Ctrl+/", "Show this Keyboard Shortcuts Cheat-Sheet"),
            ):
                lines_out.append(f"  {ks:<22}  {act_desc}")
            tb.Text = "\r\n".join(lines_out)
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        b_cl = make_btn("Close", 96, fg=c_brass, height=30)
        b_cl.SetBounds(px(520), px(7), px(96), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_cl)
        d.CancelButton = b_cl
        d.Controls.Add(tb)
        d.Controls.Add(bot)
        d.ShowDialog(form)

    def open_bookmark_manager_dialog(_s: Any = None, _e: Any = None) -> None:
        if bookmark_tree_store is None:
            MessageBox.Show("Bookmark Folder Tree store unavailable.", "XENO Bookmarks", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        d = _dialog_form("XENO Bookmark Folders Manager (Ctrl+Shift+O)", 780, 500)
        top_p = Panel()
        top_p.Dock = DockStyle.Top
        top_p.Height = px(40)
        top_p.BackColor = c_bar
        tb_q = TextBox()
        tb_q.SetBounds(px(10), px(8), px(300), px(24))
        tb_q.BackColor = c_bg
        tb_q.ForeColor = c_text
        tb_q.Font = f_mono
        tb_q.BorderStyle = BorderStyle.FixedSingle
        tb_folder = TextBox()
        tb_folder.SetBounds(px(320), px(8), px(180), px(24))
        tb_folder.BackColor = c_bg
        tb_folder.ForeColor = c_text
        tb_folder.Font = f_mono
        tb_folder.BorderStyle = BorderStyle.FixedSingle
        tb_folder.Text = "Reading"
        b_add_f = make_btn("New Folder", 110, fg=c_brass, height=26, font=f_small)
        b_add_f.SetBounds(px(508), px(7), px(110), px(26))
        b_add_cur = make_btn("Bookmark Tab", 128, fg=c_emerald, height=26, font=f_small)
        b_add_cur.SetBounds(px(626), px(7), px(128), px(26))
        for _w_bm in (tb_q, tb_folder, b_add_f, b_add_cur):
            top_p.Controls.Add(_w_bm)

        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        bm_rows: List[Dict[str, Any]] = []

        def _refresh() -> None:
            bm_rows[:] = bookmark_tree_store.search(tb_q.Text)
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for bm in bm_rows:
                    lb.Items.Add(f"{str(bm.get('title') or '')[:38]:<38}  |  {bm.get('url') or ''}")
            finally:
                lb.EndUpdate()

        def _new_folder(_s2: Any = None, _e2: Any = None) -> None:
            fn = tb_folder.Text.strip()
            if fn:
                try:
                    bookmark_tree_store.add_folder(fn)
                    MessageBox.Show(f"Created folder '{fn}'.", "XENO Bookmarks", MessageBoxButtons.OK, MessageBoxIcon.Information)
                except Exception as exc:
                    MessageBox.Show(str(exc), "XENO Bookmarks", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _bm_cur(_s2: Any = None, _e2: Any = None) -> None:
            tl = _cur_tabs()
            if not tl or not (0 <= _cur_idx() < len(tl)):
                return
            cur_t = tl[_cur_idx()]
            try:
                bookmark_tree_store.add_bookmark(str(cur_t.get("url") or ""), title=str(cur_t.get("title") or ""))
                _refresh()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Bookmarks", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _open_bm(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(bm_rows):
                add_tab(str(bm_rows[sel]["url"]), switch=True)
                d.Close()

        def _del_bm(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(bm_rows):
                bookmark_tree_store.delete_bookmark(str(bm_rows[sel]["id"]))
                _refresh()

        def _dedup_bm(_s2: Any = None, _e2: Any = None) -> None:
            if _pf_deduplicate_and_repair_bookmarks is None:
                MessageBox.Show("Bookmark deduplication helper unavailable.", "XENO Bookmarks", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            try:
                rep = _pf_deduplicate_and_repair_bookmarks(bookmark_tree_store)
                _refresh()
                MessageBox.Show(
                    f"Duplicates removed: {rep['duplicates_removed']}\n"
                    f"Invalid removed: {rep['invalid_removed']}\n"
                    f"Titles repaired: {rep['titles_repaired']}\n"
                    f"Remaining: {rep['remaining']}",
                    "XENO Deduplicate Bookmarks",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information,
                )
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Bookmarks", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        tb_q.TextChanged += lambda _s2, _e2: _refresh()
        b_add_f.Click += _new_folder
        b_add_cur.Click += _bm_cur
        b_op = make_btn("Open", 92, fg=c_cyan, height=30)
        b_op.SetBounds(px(8), px(7), px(92), px(30))
        b_op.Click += _open_bm
        b_dl = make_btn("Delete", 92, fg=c_amber, height=30)
        b_dl.SetBounds(px(108), px(7), px(92), px(30))
        b_dl.Click += _del_bm
        b_dedup = make_btn("Deduplicate", 112, fg=c_emerald, height=30)
        b_dedup.SetBounds(px(208), px(7), px(112), px(30))
        b_dedup.Click += _dedup_bm
        b_cl = make_btn("Close", 92, fg=c_muted, height=30)
        b_cl.SetBounds(px(664), px(7), px(92), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_op)
        bot.Controls.Add(b_dl)
        bot.Controls.Add(b_dedup)
        bot.Controls.Add(b_cl)
        d.CancelButton = b_cl
        lb.DoubleClick += _open_bm
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.Controls.Add(top_p)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def open_session_snapshots_dialog(_s: Any = None, _e: Any = None) -> None:
        if session_snapshots_store is None:
            MessageBox.Show("Session Snapshots store unavailable.", "XENO Snapshots", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        d = _dialog_form("XENO Named Session Snapshots", 700, 440)
        top_p = Panel()
        top_p.Dock = DockStyle.Top
        top_p.Height = px(40)
        top_p.BackColor = c_bar
        tb_name = TextBox()
        tb_name.SetBounds(px(10), px(8), px(480), px(24))
        tb_name.BackColor = c_bg
        tb_name.ForeColor = c_text
        tb_name.Font = f_mono
        tb_name.BorderStyle = BorderStyle.FixedSingle
        tb_name.Text = f"{current_ws[0]}-{int(time.time()) % 10000}"
        b_sv = make_btn("Save Current Tabs", 170, fg=c_emerald, height=26, font=f_small)
        b_sv.SetBounds(px(500), px(7), px(170), px(26))
        top_p.Controls.Add(tb_name)
        top_p.Controls.Add(b_sv)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        snaps_ref: List[Dict[str, Any]] = []

        def _refresh() -> None:
            snaps_ref[:] = session_snapshots_store.list_snapshots()
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for sn in snaps_ref:
                    lb.Items.Add(f"[{sn.get('workspace', 'default'):<8}] {str(sn.get('name') or ''):<30}  ({len(sn.get('tabs') or [])} tabs)")
            finally:
                lb.EndUpdate()

        def _save_snap(_s2: Any = None, _e2: Any = None) -> None:
            nm = tb_name.Text.strip()
            if not nm:
                return
            tabs_pay = [
                {"url": str(t.get("url") or ""), "title": str(t.get("title") or ""), "pinned": bool(t.get("pinned"))}
                for t in _cur_tabs()
                if not t.get("private")
            ]
            try:
                session_snapshots_store.save_snapshot(nm, tabs_pay, workspace=current_ws[0])
                _refresh()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Snapshots", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _restore_snap(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(snaps_ref):
                snap = session_snapshots_store.restore_snapshot(str(snaps_ref[sel]["id"]))
                if snap:
                    for t_s in snap.get("tabs") or []:
                        u = str(t_s.get("url") or "")
                        if u:
                            add_sleeping_tab(u, current_ws[0])
                    refresh_sidebar_tabs()
                    d.Close()

        def _del_snap(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(snaps_ref):
                session_snapshots_store.delete_snapshot(str(snaps_ref[sel]["id"]))
                _refresh()

        b_sv.Click += _save_snap
        b_res = make_btn("Restore Snapshot", 148, fg=c_cyan, height=30)
        b_res.SetBounds(px(8), px(7), px(148), px(30))
        b_res.Click += _restore_snap
        b_del = make_btn("Delete", 92, fg=c_amber, height=30)
        b_del.SetBounds(px(164), px(7), px(92), px(30))
        b_del.Click += _del_snap
        b_cl = make_btn("Close", 92, fg=c_muted, height=30)
        b_cl.SetBounds(px(584), px(7), px(92), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_res)
        bot.Controls.Add(b_del)
        bot.Controls.Add(b_cl)
        d.CancelButton = b_cl
        lb.DoubleClick += _restore_snap
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.Controls.Add(top_p)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def open_media_hub_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Media Controls Hub", 680, 380)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        media_refs: List[Tuple[str, int, Dict[str, Any]]] = []

        def _refresh() -> None:
            media_refs.clear()
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for wid, tl in workspace_tabs.items():
                    for idx, t in enumerate(tl):
                        cand = [{"playing_audio": bool(t.get("playing_audio"))}]
                        hits = _pf_list_audio_tabs(cand) if _pf_list_audio_tabs is not None else (cand if t.get("playing_audio") else [])
                        if hits or t.get("muted"):
                            st = "MUTED  " if t.get("muted") else "PLAYING"
                            lb.Items.Add(f"[{wid.upper():<7}] {st}  |  {str(t.get('title') or '')[:38]:<38}  |  {t.get('url') or ''}")
                            media_refs.append((wid, idx, t))
                if not media_refs:
                    lb.Items.Add("No tabs currently playing audio.")
            finally:
                lb.EndUpdate()

        def _jump(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(media_refs):
                wid, idx, _t = media_refs[sel]
                if wid != current_ws[0]:
                    switch_workspace(wid)
                switch_tab(idx)
                d.Close()

        def _mute(_s2: Any = None, _e2: Any = None) -> None:
            sel = lb.SelectedIndex
            if 0 <= sel < len(media_refs):
                _toggle_mute_tab(media_refs[sel][2])
                _refresh()

        b_jp = make_btn("Jump to Tab", 120, fg=c_emerald, height=30)
        b_jp.SetBounds(px(8), px(7), px(120), px(30))
        b_jp.Click += _jump
        b_mt = make_btn("Mute / Unmute", 130, fg=c_brass, height=30)
        b_mt.SetBounds(px(136), px(7), px(130), px(30))
        b_mt.Click += _mute
        b_cl = make_btn("Close", 92, fg=c_muted, height=30)
        b_cl.SetBounds(px(564), px(7), px(92), px(30))
        b_cl.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_jp)
        bot.Controls.Add(b_mt)
        bot.Controls.Add(b_cl)
        d.CancelButton = b_cl
        lb.DoubleClick += _jump
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def open_permissions_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Site Permissions", 780, 480)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle

        add_bar = Panel()
        add_bar.Dock = DockStyle.Top
        add_bar.Height = px(42)
        add_bar.BackColor = c_bar
        tb_origin = TextBox()
        tb_origin.SetBounds(px(8), px(9), px(310), px(24))
        tb_origin.BackColor = c_bg
        tb_origin.ForeColor = c_text
        tb_origin.Font = f_mono
        tb_origin.BorderStyle = BorderStyle.FixedSingle
        tb_origin.Text = (
            _site_origin(_cur_tabs()[_cur_idx()]["url"])
            if _cur_tabs() and _cur_idx() < len(_cur_tabs())
            else "https://"
        )
        cb_kind = ComboBox()
        cb_kind.DropDownStyle = ComboBoxStyle.DropDown
        cb_kind.SetBounds(px(326), px(9), px(150), px(24))
        cb_kind.BackColor = c_bg
        cb_kind.ForeColor = c_text
        cb_kind.Font = f_mono
        for _pk in (
            "camera",
            "microphone",
            "geolocation",
            "notifications",
            "clipboardread",
            "autoplay",
            "localfonts",
            "midi",
        ):
            cb_kind.Items.Add(_pk)
        cb_kind.Text = "camera"
        cb_dec = ComboBox()
        cb_dec.DropDownStyle = ComboBoxStyle.DropDownList
        cb_dec.SetBounds(px(484), px(9), px(96), px(24))
        cb_dec.BackColor = c_bg
        cb_dec.ForeColor = c_text
        cb_dec.Items.Add("allow")
        cb_dec.Items.Add("block")
        cb_dec.SelectedIndex = 0
        b_add = make_btn("Add / Set", 104, fg=c_emerald, height=26, font=f_small)
        b_add.SetBounds(px(590), px(8), px(104), px(26))
        add_bar.Controls.Add(tb_origin)
        add_bar.Controls.Add(cb_kind)
        add_bar.Controls.Add(cb_dec)
        add_bar.Controls.Add(b_add)

        bottom = Panel()
        bottom.Dock = DockStyle.Bottom
        bottom.Height = px(44)
        items_state: List[Dict[str, str]] = []

        def _refresh() -> None:
            items_state[:] = daily.list_permissions() if daily is not None else []
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for it in items_state:
                    lb.Items.Add(f"{it['decision'].upper():<6}  {it['kind']:<18}  {it['origin']}")
            finally:
                lb.EndUpdate()

        def _add(_s2: Any = None, _e2: Any = None) -> None:
            if daily is None:
                return
            try:
                daily.set_permission(tb_origin.Text.strip(), cb_kind.Text.strip(), str(cb_dec.SelectedItem or "allow"))
                _refresh()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Permissions", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _toggle(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if daily is None or not (0 <= idx < len(items_state)):
                return
            it = items_state[idx]
            new_dec = "block" if it["decision"] == "allow" else "allow"
            daily.set_permission(it["origin"], it["kind"], new_dec)
            _refresh()

        def _remove(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if daily is None or not (0 <= idx < len(items_state)):
                return
            it = items_state[idx]
            daily.remove_permission(it["origin"], it["kind"])
            _refresh()

        def _clear(_s2: Any = None, _e2: Any = None) -> None:
            if daily is None:
                return
            if MessageBox.Show("Clear all site permissions?", "XENO", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes:
                daily.clear_permissions()
                _refresh()

        b_add.Click += _add
        b_toggle = make_btn("Toggle", 100, fg=c_cyan, height=30)
        b_toggle.SetBounds(px(8), px(6), px(100), px(30))
        b_toggle.Click += _toggle
        b_rem = make_btn("Remove", 100, fg=c_amber, height=30)
        b_rem.SetBounds(px(116), px(6), px(100), px(30))
        b_rem.Click += _remove
        b_clear = make_btn("Clear all", 100, fg=c_amber, height=30)
        b_clear.SetBounds(px(224), px(6), px(100), px(30))
        b_clear.Click += _clear
        b_close = make_btn("Close", 90, fg=c_muted, height=30)
        b_close.SetBounds(px(668), px(6), px(90), px(30))
        b_close.Click += lambda _s2, _e2: d.Close()
        bottom.Controls.Add(b_toggle)
        bottom.Controls.Add(b_rem)
        bottom.Controls.Add(b_clear)
        bottom.Controls.Add(b_close)
        d.CancelButton = b_close
        d.Controls.Add(lb)
        d.Controls.Add(bottom)
        d.Controls.Add(add_bar)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def open_passwords_dialog(_s: Any = None, _e: Any = None) -> None:
        if vault_session_lock is not None and vault_session_lock.is_locked():
            vault_session_lock.unlock()
        d = _dialog_form(f"XENO Encrypted Password Vault v3 ({pw_vault.backend_name.upper()})", 900, 580)

        search_bar = Panel()
        search_bar.Dock = DockStyle.Top
        search_bar.Height = px(38)
        search_bar.BackColor = c_bg
        lbl_q = Label()
        lbl_q.Text = "Search"
        lbl_q.SetBounds(px(10), px(10), px(58), px(20))
        lbl_q.ForeColor = c_muted
        tb_q = TextBox()
        tb_q.SetBounds(px(72), px(7), px(540), px(24))
        tb_q.BackColor = c_bar
        tb_q.ForeColor = c_text
        tb_q.Font = f_mono
        tb_q.BorderStyle = BorderStyle.FixedSingle
        lbl_totp = Label()
        lbl_totp.SetBounds(px(624), px(10), px(260), px(20))
        lbl_totp.ForeColor = c_brass
        lbl_totp.Font = f_mono
        lbl_totp.Text = "2FA: select entry"
        search_bar.Controls.Add(lbl_q)
        search_bar.Controls.Add(tb_q)
        search_bar.Controls.Add(lbl_totp)

        add_bar = Panel()
        add_bar.Dock = DockStyle.Top
        add_bar.Height = px(44)
        add_bar.BackColor = c_bar
        tb_origin = TextBox()
        tb_origin.SetBounds(px(8), px(10), px(210), px(24))
        tb_origin.BackColor = c_bg
        tb_origin.ForeColor = c_text
        tb_origin.Font = f_mono
        tb_origin.BorderStyle = BorderStyle.FixedSingle
        cur_u = (
            _cur_tabs()[_cur_idx()]["url"]
            if _cur_tabs() and 0 <= _cur_idx() < len(_cur_tabs())
            else "https://"
        )
        tb_origin.Text = _site_origin(cur_u) or "https://"
        tb_user = TextBox()
        tb_user.SetBounds(px(224), px(10), px(150), px(24))
        tb_user.BackColor = c_bg
        tb_user.ForeColor = c_text
        tb_user.Font = f_mono
        tb_user.BorderStyle = BorderStyle.FixedSingle
        tb_pass = TextBox()
        tb_pass.SetBounds(px(380), px(10), px(150), px(24))
        tb_pass.BackColor = c_bg
        tb_pass.ForeColor = c_text
        tb_pass.Font = f_mono
        tb_pass.BorderStyle = BorderStyle.FixedSingle
        tb_pass.UseSystemPasswordChar = True
        tb_totp_in = TextBox()
        tb_totp_in.SetBounds(px(536), px(10), px(146), px(24))
        tb_totp_in.BackColor = c_bg
        tb_totp_in.ForeColor = c_brass
        tb_totp_in.Font = f_mono
        tb_totp_in.BorderStyle = BorderStyle.FixedSingle
        b_gen = make_btn("Generate", 88, fg=c_cyan, height=26, font=f_small)
        b_gen.SetBounds(px(690), px(9), px(88), px(26))
        b_save = make_btn("Save", 88, fg=c_emerald, height=26, font=f_small)
        b_save.SetBounds(px(786), px(9), px(88), px(26))
        add_bar.Controls.Add(tb_origin)
        add_bar.Controls.Add(tb_user)
        add_bar.Controls.Add(tb_pass)
        add_bar.Controls.Add(tb_totp_in)
        add_bar.Controls.Add(b_gen)
        add_bar.Controls.Add(b_save)

        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle

        bottom = Panel()
        bottom.Dock = DockStyle.Bottom
        bottom.Height = px(78)
        items_state: List[Dict[str, Any]] = []

        def _selected() -> Optional[Dict[str, Any]]:
            idx = lb.SelectedIndex
            if 0 <= idx < len(items_state):
                return items_state[idx]
            return None

        def _vault_is_locked() -> bool:
            return bool(vault_session_lock is not None and vault_session_lock.is_locked())

        def _vault_touch() -> None:
            if vault_session_lock is not None:
                vault_session_lock.touch()

        def _apply_locked_ui() -> None:
            lb.Items.Clear()
            items_state.clear()
            tb_pass.Text = ""
            lbl_totp.Text = "LOCKED (idle 5m) — click Unlock"
            lbl_totp.ForeColor = c_amber

        def _update_totp_lbl(_s2: Any = None, _e2: Any = None) -> None:
            if _vault_is_locked():
                _apply_locked_ui()
                return
            lbl_totp.ForeColor = c_brass
            it = _selected()
            sec = ""
            if it is not None:
                sec = vault_totp_secrets.get(str(it["id"]), "")
            if not sec:
                sec = tb_totp_in.Text.strip()
            if not sec:
                lbl_totp.Text = "2FA: none"
                return
            try:
                code = generate_totp(sec)
                rem = totp_seconds_remaining()
                lbl_totp.Text = f"2FA: {code} ({rem}s)"
            except Exception:
                lbl_totp.Text = "2FA: invalid secret"

        totp_timer = Timer()
        totp_timer.Interval = 1000
        totp_timer.Tick += _update_totp_lbl

        def _refresh() -> None:
            if _vault_is_locked():
                _apply_locked_ui()
                return
            _vault_touch()
            items_state[:] = pw_vault.list_credentials(tb_q.Text)
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for it in items_state:
                    badge_2fa = " [2FA]" if it["id"] in vault_totp_secrets else ""
                    lb.Items.Add(f"{it['origin']:<38}  |  {it['username']}{badge_2fa}")
            finally:
                lb.EndUpdate()
            _update_totp_lbl()

        def _gen(_s2: Any = None, _e2: Any = None) -> None:
            tb_pass.UseSystemPasswordChar = False
            tb_pass.Text = generate_strong_password(20, symbols=True)

        def _save(_s2: Any = None, _e2: Any = None) -> None:
            try:
                rec = pw_vault.save_credential(tb_origin.Text, tb_user.Text, tb_pass.Text)
                sec = tb_totp_in.Text.strip()
                if sec:
                    generate_totp(sec)
                    vault_totp_secrets[str(rec["id"])] = sec
                tb_pass.Text = ""
                tb_totp_in.Text = ""
                tb_pass.UseSystemPasswordChar = True
                _refresh()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Password Vault", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _autofill(_s2: Any = None, _e2: Any = None) -> None:
            it = _selected()
            core = _active_core()
            if it is None or core is None:
                return
            tab_origin = _site_origin(str(core.Source or ""))
            if tab_origin and tab_origin != it["origin"]:
                ans = MessageBox.Show(
                    f"Active tab is {tab_origin}\nbut this login is for {it['origin']}.\n\nAutofill anyway?",
                    "XENO Password Vault",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2,
                )
                if ans != DialogResult.Yes:
                    return
            pw = pw_vault.get_password(it["id"])
            if not pw:
                return
            try:
                core.ExecuteScriptAsync(build_autofill_login_js(it["username"], pw, it["origin"]))
                d.Close()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Password Vault", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _copy_user(_s2: Any = None, _e2: Any = None) -> None:
            it = _selected()
            if it is not None:
                _copy_text(it["username"])

        def _copy_totp(_s2: Any = None, _e2: Any = None) -> None:
            it = _selected()
            sec = vault_totp_secrets.get(str(it["id"]), "") if it is not None else tb_totp_in.Text.strip()
            if not sec:
                return
            try:
                _copy_text(generate_totp(sec))
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO 2FA", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _copy_pass(_s2: Any = None, _e2: Any = None) -> None:
            it = _selected()
            if it is None:
                return
            pw = pw_vault.get_password(it["id"])
            if not pw:
                return
            _copy_text(pw)
            copied_pw = pw
            _ctmr = Timer()
            _ctmr.Interval = 20_000

            def _clear_clip(_s_c: Any, _e_c: Any) -> None:
                try:
                    _ctmr.Stop()
                    _ctmr.Dispose()
                except Exception:
                    pass
                try:
                    if _ctmr in layout_timers:
                        layout_timers.remove(_ctmr)
                except ValueError:
                    pass
                try:
                    if Clipboard.GetText() == copied_pw:
                        Clipboard.Clear()
                except Exception:
                    pass

            _ctmr.Tick += _clear_clip
            _ctmr.Start()
            layout_timers.append(_ctmr)

        def _health_audit(_s2: Any = None, _e2: Any = None) -> None:
            rows = pw_vault.list_credentials()
            payload = [
                {
                    "id": r["id"],
                    "origin": r["origin"],
                    "username": r["username"],
                    "password": pw_vault.get_password(r["id"]) or "",
                }
                for r in rows
            ]
            rep = audit_vault_entries(payload)
            msg = (
                f"Health Score: {rep['score']} / 100\n"
                f"Total Entries: {rep['total']}\n\n"
                f"Weak: {rep['weak']}   Fair: {rep['fair']}   Strong: {rep['strong']}   Excellent: {rep['excellent']}\n"
                f"Reused: {rep['reused_count']}   Short: {rep['short_count']}   Common: {rep['common_count']}\n\n"
                "(Offline audit — no plaintext passwords exposed.)"
            )
            MessageBox.Show(msg, "XENO Password Health Audit", MessageBoxButtons.OK, MessageBoxIcon.Information)

        def _do_import_csv(_s2: Any = None, _e2: Any = None) -> None:
            try:
                from System.Windows.Forms import OpenFileDialog
                ofd = OpenFileDialog()
                ofd.Filter = "CSV files (*.csv)|*.csv|All files (*.*)|*.*"
                if ofd.ShowDialog(d) != DialogResult.OK:
                    return
                with open(str(ofd.FileName), "r", encoding="utf-8") as fh:
                    recs = import_csv(fh.read())
                count = 0
                for rec in recs:
                    try:
                        saved = pw_vault.save_credential(rec["url"], rec["username"], rec["password"])
                        if rec.get("totp"):
                            vault_totp_secrets[str(saved["id"])] = str(rec["totp"])
                        count += 1
                    except Exception:
                        continue
                _refresh()
                MessageBox.Show(f"Imported {count} credential(s).", "XENO Vault CSV Import", MessageBoxButtons.OK, MessageBoxIcon.Information)
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Vault CSV Import", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _do_export_csv(_s2: Any = None, _e2: Any = None) -> None:
            try:
                from System.Windows.Forms import SaveFileDialog
                sfd = SaveFileDialog()
                sfd.Filter = "CSV files (*.csv)|*.csv"
                sfd.FileName = "xeno-vault-export.csv"
                if sfd.ShowDialog(d) != DialogResult.OK:
                    return
                rows = pw_vault.list_credentials()
                payload = [
                    {
                        "url": r["origin"],
                        "username": r["username"],
                        "password": pw_vault.get_password(r["id"]) or "",
                        "totp": vault_totp_secrets.get(str(r["id"]), ""),
                    }
                    for r in rows
                ]
                csv_out = export_csv(payload, format="bitwarden", neutralize_formulas=True)
                with open(str(sfd.FileName), "w", encoding="utf-8") as fh:
                    fh.write(csv_out)
                MessageBox.Show(f"Exported {len(payload)} credential(s) to CSV.", "XENO Vault CSV Export", MessageBoxButtons.OK, MessageBoxIcon.Information)
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Vault CSV Export", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _delete(_s2: Any = None, _e2: Any = None) -> None:
            it = _selected()
            if it is None:
                return
            if MessageBox.Show(
                f"Delete saved login for {it['origin']} ({it['username']})?",
                "XENO Password Vault",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Warning,
            ) == DialogResult.Yes:
                vault_totp_secrets.pop(str(it["id"]), None)
                pw_vault.delete_credential(it["id"])
                _refresh()

        def _clear_all(_s2: Any = None, _e2: Any = None) -> None:
            if MessageBox.Show(
                "Delete ALL saved logins from the encrypted vault?",
                "XENO Password Vault",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Warning,
            ) == DialogResult.Yes:
                vault_totp_secrets.clear()
                pw_vault.clear()
                _refresh()

        tb_q.TextChanged += lambda _s2, _e2: _refresh()
        lb.SelectedIndexChanged += _update_totp_lbl
        b_gen.Click += _gen
        b_save.Click += _save
        b_fill = make_btn("Autofill tab", 110, fg=c_emerald, height=28)
        b_fill.SetBounds(px(8), px(6), px(110), px(28))
        b_fill.Click += _autofill
        b_cp_p = make_btn("Copy pass", 96, fg=c_cyan, height=28)
        b_cp_p.SetBounds(px(124), px(6), px(96), px(28))
        b_cp_p.Click += _copy_pass
        b_cp_u = make_btn("Copy user", 96, fg=c_text, height=28)
        b_cp_u.SetBounds(px(226), px(6), px(96), px(28))
        b_cp_u.Click += _copy_user
        b_cp_2fa = make_btn("Copy 2FA", 96, fg=c_brass, height=28)
        b_cp_2fa.SetBounds(px(328), px(6), px(96), px(28))
        b_cp_2fa.Click += _copy_totp
        b_del = make_btn("Delete", 84, fg=c_amber, height=28)
        b_del.SetBounds(px(430), px(6), px(84), px(28))
        b_del.Click += _delete
        b_clr = make_btn("Clear all", 90, fg=c_amber, height=28)
        b_clr.SetBounds(px(520), px(6), px(90), px(28))
        b_clr.Click += _clear_all
        def _open_secure_notes(_s2: Any = None, _e2: Any = None) -> None:
            _vault_touch()
            nd = _dialog_form("XENO Vault v3 — Secure Notes", 680, 440)
            ntop = Panel()
            ntop.Dock = DockStyle.Top
            ntop.Height = px(38)
            ntop.BackColor = c_bar
            tb_ntitle = TextBox()
            tb_ntitle.SetBounds(px(10), px(7), px(410), px(24))
            tb_ntitle.BackColor = c_bg
            tb_ntitle.ForeColor = c_text
            tb_ntitle.Font = f_mono
            tb_ntitle.BorderStyle = BorderStyle.FixedSingle
            b_nsave = make_btn("Save Note", 104, fg=c_emerald, height=26, font=f_small)
            b_nsave.SetBounds(px(430), px(6), px(104), px(26))
            b_ndel = make_btn("Delete", 96, fg=c_amber, height=26, font=f_small)
            b_ndel.SetBounds(px(542), px(6), px(96), px(26))
            ntop.Controls.Add(tb_ntitle)
            ntop.Controls.Add(b_nsave)
            ntop.Controls.Add(b_ndel)
            nlb = ListBox()
            nlb.Dock = DockStyle.Left
            nlb.Width = px(220)
            nlb.BackColor = c_bg
            nlb.ForeColor = c_text
            nlb.Font = f_mono
            tb_nbody = TextBox()
            tb_nbody.Multiline = True
            tb_nbody.ScrollBars = ScrollBars.Vertical
            tb_nbody.Dock = DockStyle.Fill
            tb_nbody.BackColor = c_bg
            tb_nbody.ForeColor = c_text
            tb_nbody.Font = f_mono
            n_rows: List[Any] = []

            def _nref() -> None:
                n_rows[:] = pw_vault.list_secure_notes()
                nlb.Items.Clear()
                for n in n_rows:
                    nlb.Items.Add(n.title)

            def _nsel(_s3: Any = None, _e3: Any = None) -> None:
                idx = nlb.SelectedIndex
                if 0 <= idx < len(n_rows):
                    tb_ntitle.Text = n_rows[idx].title
                    tb_nbody.Text = n_rows[idx].body

            def _nsv(_s3: Any = None, _e3: Any = None) -> None:
                try:
                    pw_vault.save_secure_note(tb_ntitle.Text, tb_nbody.Text)
                    _nref()
                except Exception as exc:
                    MessageBox.Show(str(exc), "XENO Secure Notes", MessageBoxButtons.OK, MessageBoxIcon.Warning)

            def _ndl(_s3: Any = None, _e3: Any = None) -> None:
                idx = nlb.SelectedIndex
                if 0 <= idx < len(n_rows):
                    pw_vault.delete_secure_note(n_rows[idx].id)
                    tb_ntitle.Text = ""
                    tb_nbody.Text = ""
                    _nref()

            nlb.SelectedIndexChanged += _nsel
            b_nsave.Click += _nsv
            b_ndel.Click += _ndl
            nd.Controls.Add(tb_nbody)
            nd.Controls.Add(nlb)
            nd.Controls.Add(ntop)
            nd.Shown += lambda _s3, _e3: _nref()
            nd.ShowDialog(d)

        def _open_recovery_codes(_s2: Any = None, _e2: Any = None) -> None:
            _vault_touch()
            rd = _dialog_form("XENO Vault v3 — 2FA Recovery Codes", 680, 420)
            rtop = Panel()
            rtop.Dock = DockStyle.Top
            rtop.Height = px(38)
            rtop.BackColor = c_bar
            tb_svc = TextBox()
            tb_svc.SetBounds(px(10), px(7), px(310), px(24))
            tb_svc.BackColor = c_bg
            tb_svc.ForeColor = c_text
            tb_svc.Font = f_mono
            tb_svc.BorderStyle = BorderStyle.FixedSingle
            b_rsave = make_btn("Save Codes", 104, fg=c_emerald, height=26, font=f_small)
            b_rsave.SetBounds(px(330), px(6), px(104), px(26))
            b_rused = make_btn("Mark 1st Used", 118, fg=c_cyan, height=26, font=f_small)
            b_rused.SetBounds(px(442), px(6), px(118), px(26))
            b_rdel = make_btn("Delete", 84, fg=c_amber, height=26, font=f_small)
            b_rdel.SetBounds(px(568), px(6), px(84), px(26))
            rtop.Controls.Add(tb_svc)
            rtop.Controls.Add(b_rsave)
            rtop.Controls.Add(b_rused)
            rtop.Controls.Add(b_rdel)
            rlb = ListBox()
            rlb.Dock = DockStyle.Left
            rlb.Width = px(220)
            rlb.BackColor = c_bg
            rlb.ForeColor = c_text
            rlb.Font = f_mono
            tb_codes = TextBox()
            tb_codes.Multiline = True
            tb_codes.ScrollBars = ScrollBars.Vertical
            tb_codes.Dock = DockStyle.Fill
            tb_codes.BackColor = c_bg
            tb_codes.ForeColor = c_brass
            tb_codes.Font = f_mono
            r_rows: List[Any] = []

            def _rref() -> None:
                r_rows[:] = pw_vault.list_recovery_codes()
                rlb.Items.Clear()
                for rc in r_rows:
                    rlb.Items.Add(f"{rc.service} ({len(rc.codes_remaining)} left)")

            def _rsel(_s3: Any = None, _e3: Any = None) -> None:
                idx = rlb.SelectedIndex
                if 0 <= idx < len(r_rows):
                    tb_svc.Text = r_rows[idx].service
                    tb_codes.Text = "\r\n".join(r_rows[idx].codes_remaining)

            def _rsv(_s3: Any = None, _e3: Any = None) -> None:
                codes = [ln.strip() for ln in tb_codes.Text.splitlines() if ln.strip()]
                try:
                    pw_vault.save_recovery_codes(tb_svc.Text, codes)
                    _rref()
                except Exception as exc:
                    MessageBox.Show(str(exc), "XENO Recovery Codes", MessageBoxButtons.OK, MessageBoxIcon.Warning)

            def _rmark(_s3: Any = None, _e3: Any = None) -> None:
                idx = rlb.SelectedIndex
                if 0 <= idx < len(r_rows) and r_rows[idx].codes_remaining:
                    pw_vault.mark_recovery_code_used(r_rows[idx].id, r_rows[idx].codes_remaining[0])
                    _rref()

            def _rdl(_s3: Any = None, _e3: Any = None) -> None:
                idx = rlb.SelectedIndex
                if 0 <= idx < len(r_rows):
                    pw_vault.delete_recovery_codes(r_rows[idx].id)
                    tb_svc.Text = ""
                    tb_codes.Text = ""
                    _rref()

            rlb.SelectedIndexChanged += _rsel
            b_rsave.Click += _rsv
            b_rused.Click += _rmark
            b_rdel.Click += _rdl
            rd.Controls.Add(tb_codes)
            rd.Controls.Add(rlb)
            rd.Controls.Add(rtop)
            rd.Shown += lambda _s3, _e3: _rref()
            rd.ShowDialog(d)

        def _toggle_vault_lock(_s2: Any = None, _e2: Any = None) -> None:
            if vault_session_lock is None:
                return
            if vault_session_lock.is_locked():
                vault_session_lock.unlock()
                _refresh()
            else:
                vault_session_lock.lock()
                _apply_locked_ui()

        b_audit = make_btn("Health Audit", 118, fg=c_emerald, height=28)
        b_audit.SetBounds(px(8), px(40), px(118), px(28))
        b_audit.Click += _health_audit
        b_imp = make_btn("Import CSV", 110, fg=c_cyan, height=28)
        b_imp.SetBounds(px(134), px(40), px(110), px(28))
        b_imp.Click += _do_import_csv
        b_exp = make_btn("Export CSV", 110, fg=c_brass, height=28)
        b_exp.SetBounds(px(252), px(40), px(110), px(28))
        b_exp.Click += _do_export_csv
        b_notes = make_btn("Secure Notes", 116, fg=c_cyan, height=28)
        b_notes.SetBounds(px(370), px(40), px(116), px(28))
        b_notes.Click += _open_secure_notes
        b_recov = make_btn("Recovery Codes", 128, fg=c_brass, height=28)
        b_recov.SetBounds(px(494), px(40), px(128), px(28))
        b_recov.Click += _open_recovery_codes
        b_lock = make_btn("Lock / Unlock", 118, fg=c_amber, height=28)
        b_lock.SetBounds(px(630), px(40), px(118), px(28))
        b_lock.Click += _toggle_vault_lock
        b_close = make_btn("Close", 90, fg=c_muted, height=28)
        b_close.SetBounds(px(786), px(40), px(90), px(28))
        b_close.Click += lambda _s2, _e2: d.Close()
        for _btn_v in (b_fill, b_cp_p, b_cp_u, b_cp_2fa, b_del, b_clr, b_audit, b_imp, b_exp, b_notes, b_recov, b_lock, b_close):
            bottom.Controls.Add(_btn_v)
        d.CancelButton = b_close
        d.Controls.Add(lb)
        d.Controls.Add(bottom)
        d.Controls.Add(add_bar)
        d.Controls.Add(search_bar)

        def _on_pw_shown(_s2: Any = None, _e2: Any = None) -> None:
            _refresh()
            totp_timer.Start()

        def _on_pw_closed(_s2: Any = None, _e2: Any = None) -> None:
            try:
                totp_timer.Stop()
                totp_timer.Dispose()
            except Exception:
                pass

        d.Shown += _on_pw_shown
        d.FormClosed += _on_pw_closed
        d.ShowDialog(form)

    def open_userscripts_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Userscripts Manager (Ctrl+Shift+J)", 800, 560)
        top_p = Panel()
        top_p.Dock = DockStyle.Top
        top_p.Height = px(154)
        top_p.BackColor = c_bar
        lbl_n = Label()
        lbl_n.Text = "Name"
        lbl_n.SetBounds(px(10), px(12), px(60), px(20))
        lbl_n.ForeColor = c_muted
        tb_n = TextBox()
        tb_n.SetBounds(px(74), px(8), px(240), px(24))
        tb_n.BackColor = c_bg
        tb_n.ForeColor = c_text
        tb_n.Font = f_mono
        tb_n.BorderStyle = BorderStyle.FixedSingle
        lbl_m = Label()
        lbl_m.Text = "@match"
        lbl_m.SetBounds(px(330), px(12), px(64), px(20))
        lbl_m.ForeColor = c_muted
        tb_m = TextBox()
        tb_m.SetBounds(px(398), px(8), px(290), px(24))
        tb_m.BackColor = c_bg
        tb_m.ForeColor = c_text
        tb_m.Font = f_mono
        tb_m.BorderStyle = BorderStyle.FixedSingle
        tb_m.Text = "*://*.example.com/*"
        b_save = make_btn("Save", 82, fg=c_emerald, height=26, font=f_small)
        b_save.SetBounds(px(698), px(7), px(82), px(26))
        tb_code = TextBox()
        tb_code.Multiline = True
        tb_code.ScrollBars = ScrollBars.Vertical
        tb_code.SetBounds(px(10), px(42), px(770), px(102))
        tb_code.BackColor = c_bg
        tb_code.ForeColor = c_cyan
        tb_code.Font = f_mono
        tb_code.BorderStyle = BorderStyle.FixedSingle
        tb_code.Text = "// document.body.style.borderTop = '3px solid #f2c97d';"
        top_p.Controls.Add(lbl_n)
        top_p.Controls.Add(tb_n)
        top_p.Controls.Add(lbl_m)
        top_p.Controls.Add(tb_m)
        top_p.Controls.Add(b_save)
        top_p.Controls.Add(tb_code)

        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle

        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        items_us: List[Dict[str, Any]] = []

        def _refresh() -> None:
            items_us[:] = userscripts.list_scripts()
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for it in items_us:
                    st = "ON " if it.get("enabled", True) else "OFF"
                    lb.Items.Add(f"[{st}]  {str(it.get('name', '')):<24}  {str(it.get('match', ''))}")
            finally:
                lb.EndUpdate()

        def _save(_s2: Any = None, _e2: Any = None) -> None:
            try:
                userscripts.save_script(tb_n.Text, tb_m.Text, tb_code.Text)
                _refresh()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Userscripts", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _toggle(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if 0 <= idx < len(items_us):
                userscripts.toggle_script(str(items_us[idx].get("id") or ""))
                _refresh()

        def _del(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if 0 <= idx < len(items_us):
                userscripts.delete_script(str(items_us[idx].get("id") or ""))
                _refresh()

        b_save.Click += _save
        b_tog = make_btn("Toggle ON/OFF", 128, fg=c_cyan, height=30)
        b_tog.SetBounds(px(8), px(6), px(128), px(30))
        b_tog.Click += _toggle
        b_del = make_btn("Delete", 92, fg=c_amber, height=30)
        b_del.SetBounds(px(144), px(6), px(92), px(30))
        b_del.Click += _del
        b_cls = make_btn("Close", 90, fg=c_muted, height=30)
        b_cls.SetBounds(px(690), px(6), px(90), px(30))
        b_cls.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(b_tog)
        bot.Controls.Add(b_del)
        bot.Controls.Add(b_cls)
        d.CancelButton = b_cls
        d.Controls.Add(lb)
        d.Controls.Add(bot)
        d.Controls.Add(top_p)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def open_sync_dialog(_s: Any = None, _e: Any = None) -> None:
        from xeno_v5_utils import decrypt_sync_bundle, encrypt_sync_bundle

        d = _dialog_form("XENO Encrypted E2EE Sync (XSYNC2 — Ctrl+Shift+Y)", 760, 480)
        top_p = Panel()
        top_p.Dock = DockStyle.Top
        top_p.Height = px(48)
        top_p.BackColor = c_bar
        lbl_pw = Label()
        lbl_pw.Text = "Passphrase"
        lbl_pw.SetBounds(px(10), px(14), px(90), px(20))
        lbl_pw.ForeColor = c_muted
        tb_pw = TextBox()
        tb_pw.SetBounds(px(106), px(10), px(320), px(24))
        tb_pw.BackColor = c_bg
        tb_pw.ForeColor = c_text
        tb_pw.Font = f_mono
        tb_pw.BorderStyle = BorderStyle.FixedSingle
        tb_pw.UseSystemPasswordChar = True
        b_exp = make_btn("Export XSYNC2", 140, fg=c_emerald, height=28, font=f_small)
        b_exp.SetBounds(px(438), px(9), px(140), px(28))
        b_imp = make_btn("Import & Apply", 140, fg=c_cyan, height=28, font=f_small)
        b_imp.SetBounds(px(588), px(9), px(140), px(28))
        top_p.Controls.Add(lbl_pw)
        top_p.Controls.Add(tb_pw)
        top_p.Controls.Add(b_exp)
        top_p.Controls.Add(b_imp)

        # Sync v3 Incremental Folder Sync bar (#77)
        folder_p = Panel()
        folder_p.Dock = DockStyle.Top
        folder_p.Height = px(40)
        folder_p.BackColor = c_side
        lbl_sf = Label()
        lbl_sf.Text = "Folder v3"
        lbl_sf.SetBounds(px(10), px(11), px(90), px(20))
        lbl_sf.ForeColor = c_muted
        tb_sync_folder = TextBox()
        tb_sync_folder.SetBounds(px(106), px(8), px(320), px(24))
        tb_sync_folder.BackColor = c_bg
        tb_sync_folder.ForeColor = c_text
        tb_sync_folder.Font = f_mono
        tb_sync_folder.BorderStyle = BorderStyle.FixedSingle
        tb_sync_folder.Text = os.path.join(profile_dir, "sync_v3")
        b_browse_sf = make_btn("Browse…", 100, fg=c_brass, height=26, font=f_small)
        b_browse_sf.SetBounds(px(438), px(7), px(100), px(26))
        b_sync_v3 = make_btn("Sync Folder v3", 180, fg=c_emerald, height=26, font=f_small)
        b_sync_v3.SetBounds(px(548), px(7), px(180), px(26))
        folder_p.Controls.Add(lbl_sf)
        folder_p.Controls.Add(tb_sync_folder)
        folder_p.Controls.Add(b_browse_sf)
        folder_p.Controls.Add(b_sync_v3)

        tb_blob = TextBox()
        tb_blob.Multiline = True
        tb_blob.ScrollBars = ScrollBars.Vertical
        tb_blob.Dock = DockStyle.Fill
        tb_blob.BackColor = c_bg
        tb_blob.ForeColor = c_cyan
        tb_blob.Font = f_mono
        tb_blob.BorderStyle = BorderStyle.FixedSingle

        bot = Panel()
        bot.Dock = DockStyle.Bottom
        bot.Height = px(44)
        lbl_st = Label()
        lbl_st.Text = "AES/PBKDF2-authenticated XSYNC2 bundle (bookmarks, settings, permissions, userscripts)."
        lbl_st.SetBounds(px(12), px(12), px(610), px(20))
        lbl_st.ForeColor = c_muted
        b_cls = make_btn("Close", 90, fg=c_muted, height=30)
        b_cls.SetBounds(px(646), px(6), px(90), px(30))
        b_cls.Click += lambda _s2, _e2: d.Close()
        bot.Controls.Add(lbl_st)
        bot.Controls.Add(b_cls)

        def _do_export(_s2: Any = None, _e2: Any = None) -> None:
            pw_s = tb_pw.Text
            if len(pw_s) < 6:
                MessageBox.Show("Use a passphrase of at least 6 characters.", "XENO Sync", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            try:
                payload: Dict[str, Any] = {
                    "version": 2,
                    "bookmarks": {
                        wdef["id"]: load_workspace_bookmarks(profile_dir, wdef["id"])
                        for wdef in WORKSPACE_DEFS
                    },
                    "settings": dict(daily.list_settings()) if daily is not None and hasattr(daily, "list_settings") else {},
                    "permissions": daily.list_permissions() if daily is not None else [],
                    "userscripts": userscripts.list_scripts(),
                }
                blob = encrypt_sync_bundle(payload, pw_s)
                tb_blob.Text = blob
                _copy_text(blob)
                lbl_st.Text = f"Exported & copied ({len(blob)} chars)."
                lbl_st.ForeColor = c_emerald
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Sync Export", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _do_import(_s2: Any = None, _e2: Any = None) -> None:
            try:
                dec = decrypt_sync_bundle(tb_blob.Text.strip(), tb_pw.Text)
                if not isinstance(dec, dict):
                    raise ValueError("Invalid sync payload")
                bms_map = dec.get("bookmarks")
                if isinstance(bms_map, dict):
                    for wid_i, bm_list in bms_map.items():
                        if isinstance(bm_list, list):
                            save_workspace_bookmarks(profile_dir, str(wid_i), bm_list)
                    refresh_workspace_bookmarks()
                if daily is not None and isinstance(dec.get("permissions"), list):
                    for p_it in dec["permissions"]:
                        if isinstance(p_it, dict) and p_it.get("origin") and p_it.get("kind") and p_it.get("decision"):
                            try:
                                daily.set_permission(p_it["origin"], p_it["kind"], p_it["decision"])
                            except Exception:
                                pass
                if isinstance(dec.get("userscripts"), list):
                    userscripts.replace_all(dec["userscripts"])
                lbl_st.Text = "Sync bundle decrypted & applied!"
                lbl_st.ForeColor = c_emerald
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Sync Import", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _do_browse_sync(_s2: Any = None, _e2: Any = None) -> None:
            try:
                from System.Windows.Forms import FolderBrowserDialog
                fbd = FolderBrowserDialog()
                fbd.SelectedPath = tb_sync_folder.Text.strip() or profile_dir
                if fbd.ShowDialog(d) == DialogResult.OK and fbd.SelectedPath:
                    tb_sync_folder.Text = str(fbd.SelectedPath)
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Sync v3", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _do_folder_sync_v3(_s2: Any = None, _e2: Any = None) -> None:
            if _SyncRecordCls is None or _LocalFolderSyncAdapterCls is None:
                MessageBox.Show("xeno_sync_v3 module unavailable.", "XENO Sync v3", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            pw_s = tb_pw.Text
            if len(pw_s) < 6:
                MessageBox.Show("Use a passphrase of at least 6 characters.", "XENO Sync v3", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            target_dir = tb_sync_folder.Text.strip()
            if not target_dir:
                MessageBox.Show("Choose a sync folder first.", "XENO Sync v3", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            try:
                now_ts = time.time()
                local_recs: List[Any] = [
                    _SyncRecordCls(
                        collection="bookmarks",
                        key=wdef["id"],
                        value=load_workspace_bookmarks(profile_dir, wdef["id"]),
                        updated_at=now_ts,
                    )
                    for wdef in WORKSPACE_DEFS
                ]
                local_recs.append(
                    _SyncRecordCls(
                        collection="settings",
                        key="host_prefs_sync",
                        value={
                            "doh_preset": host_prefs.get("doh_preset", "off"),
                            "strip_tracking_params": bool(host_prefs.get("strip_tracking_params", True)),
                            "custom_workspaces": host_prefs.get("custom_workspaces", []),
                        },
                        updated_at=now_ts,
                    )
                )
                res = run_folder_sync_v3(target_dir, pw_s, local_recs)
                merged_map = res.get("merged") or {}
                for rec_obj in merged_map.values():
                    if getattr(rec_obj, "collection", "") == "bookmarks" and not getattr(rec_obj, "tombstone", False):
                        if isinstance(rec_obj.value, list):
                            save_workspace_bookmarks(profile_dir, str(rec_obj.key), rec_obj.value)
                refresh_workspace_bookmarks()
                lbl_st.Text = (
                    f"Sync v3 OK: pushed {len(res['to_push'])}, pulled {len(res['to_pull'])}, "
                    f"conflicts {res['conflicts_resolved']}."
                )
                lbl_st.ForeColor = c_emerald
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Sync v3", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        b_exp.Click += _do_export
        b_imp.Click += _do_import
        b_browse_sf.Click += _do_browse_sync
        b_sync_v3.Click += _do_folder_sync_v3
        d.CancelButton = b_cls
        d.Controls.Add(tb_blob)
        d.Controls.Add(bot)
        d.Controls.Add(folder_p)
        d.Controls.Add(top_p)
        d.ShowDialog(form)

    def open_clear_data_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("Clear Browsing Data (Ctrl+Shift+Delete)", 520, 310)
        panel = Panel()
        panel.Dock = DockStyle.Fill
        d.Controls.Add(panel)

        chk_hist = CheckBox()
        chk_hist.Text = "Browsing history"
        chk_hist.Checked = True
        chk_hist.SetBounds(px(24), px(20), px(440), px(26))
        chk_hist.ForeColor = c_text

        chk_dl = CheckBox()
        chk_dl.Text = "Download history"
        chk_dl.Checked = False
        chk_dl.SetBounds(px(24), px(52), px(440), px(26))
        chk_dl.ForeColor = c_text

        chk_perm = CheckBox()
        chk_perm.Text = "Site permissions (camera, mic, etc.)"
        chk_perm.Checked = False
        chk_perm.SetBounds(px(24), px(84), px(440), px(26))
        chk_perm.ForeColor = c_text

        chk_site = CheckBox()
        chk_site.Text = "Cache, cookies & site data (loaded workspaces only — signs you out)"
        chk_site.Checked = False
        chk_site.SetBounds(px(24), px(116), px(468), px(26))
        chk_site.ForeColor = c_amber

        status_lbl = Label()
        status_lbl.Text = ""
        status_lbl.SetBounds(px(24), px(152), px(468), px(50))
        status_lbl.ForeColor = c_cyan
        status_lbl.Font = f_small

        b_clear = make_btn("Clear selected", 136, fg=c_amber, height=32)
        b_clear.SetBounds(px(24), px(214), px(136), px(32))
        b_close = make_btn("Close", 96, fg=c_muted, height=32)
        b_close.SetBounds(px(396), px(214), px(96), px(32))
        b_close.Click += lambda _s2, _e2: d.Close()

        def _do_clear(_s2: Any = None, _e2: Any = None) -> None:
            plan = build_clear_plan(
                history=bool(chk_hist.Checked),
                downloads=bool(chk_dl.Checked),
                permissions=bool(chk_perm.Checked),
                site_data=bool(chk_site.Checked),
            )
            if not any(plan.values()):
                status_lbl.Text = "Nothing selected."
                return
            if plan["clear_site_data"]:
                if MessageBox.Show(
                    "Clear cache, cookies and site data for all currently loaded workspaces? Unopened/sleeping workspaces will not be cleared.",
                    "XENO",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning,
                ) != DialogResult.Yes:
                    return
            done_parts: List[str] = []
            if daily is not None:
                if plan["clear_history"]:
                    daily.clear_history()
                    done_parts.append("history")
                if plan["clear_downloads"]:
                    daily.clear_downloads()
                    done_parts.append("downloads")
                if plan["clear_permissions"]:
                    daily.clear_permissions()
                    done_parts.append("permissions")
            if plan["clear_site_data"]:
                unique_profiles: Dict[str, Any] = {}
                for wid_p, tlist_p in workspace_tabs.items():
                    if wid_p in unique_profiles:
                        continue
                    for t_p in tlist_p:
                        wv_p = t_p.get("wv")
                        try:
                            if wv_p is not None and not wv_p.IsDisposed and wv_p.CoreWebView2 is not None:
                                unique_profiles[wid_p] = wv_p.CoreWebView2.Profile
                                break
                        except Exception:
                            pass
                cleared_names = sorted(unique_profiles.keys())
                unloaded_names = sorted(wid_p for wid_p in workspace_tabs.keys() if wid_p not in unique_profiles)
                unloaded_note = (
                    f" Not loaded (skipped): {', '.join(unloaded_names)}."
                    if unloaded_names
                    else ""
                )
                if not unique_profiles:
                    status_lbl.Text = (
                        f"Cleared: {', '.join(done_parts) or 'none'}."
                        f" No live workspace profiles loaded.{unloaded_note}"
                    )
                    return
                clear_lock = threading.Lock()
                remaining = [len(unique_profiles)]
                failed: List[str] = []
                status_lbl.Text = f"Clearing site data for: {', '.join(cleared_names)}..."
                for wid_p, prof_p in unique_profiles.items():
                    try:
                        tk = prof_p.ClearBrowsingDataAsync()

                        def _on_cleared(t_res: Any, w_name: str = wid_p) -> None:
                            err_flag = bool(getattr(t_res, "IsFaulted", False))
                            if err_flag:
                                print(f"[xeno-host] ClearBrowsingData fault ({w_name}): {t_res.Exception}", flush=True)
                            with clear_lock:
                                if err_flag:
                                    failed.append(w_name)
                                remaining[0] -= 1
                                rem_now = remaining[0]
                                fail_list = list(failed)
                            if rem_now <= 0:
                                ok_ws = [w for w in cleared_names if w not in fail_list]
                                parts_txt = ", ".join(done_parts + ([f"site data ({', '.join(ok_ws)})"] if ok_ws else []))
                                summary = f"Cleared: {parts_txt or 'none'}."
                                if fail_list:
                                    summary += f" Failed: {', '.join(fail_list)}."
                                summary += unloaded_note
                                _ui_dispatch(d, lambda s=summary: setattr(status_lbl, "Text", s))

                        tk.ContinueWith(System.Action[System.Threading.Tasks.Task](_on_cleared))
                    except Exception as exc:
                        with clear_lock:
                            failed.append(wid_p)
                            remaining[0] -= 1
                        print(f"[xeno-host] ClearBrowsingData error ({wid_p}): {exc}", flush=True)
                with clear_lock:
                    rem_after = remaining[0]
                    fail_after = list(failed)
                if rem_after <= 0:
                    ok_ws = [w for w in cleared_names if w not in fail_after]
                    parts_txt = ", ".join(done_parts + ([f"site data ({', '.join(ok_ws)})"] if ok_ws else []))
                    summary_now = f"Cleared: {parts_txt or 'none'}."
                    if fail_after:
                        summary_now += f" Failed: {', '.join(fail_after)}."
                    status_lbl.Text = summary_now + unloaded_note
            else:
                status_lbl.Text = "Cleared: " + ", ".join(done_parts) + "."

        b_clear.Click += _do_clear
        for c in (chk_hist, chk_dl, chk_perm, chk_site, status_lbl, b_clear, b_close):
            panel.Controls.Add(c)
        d.AcceptButton = b_clear
        d.CancelButton = b_close
        d.ShowDialog(form)

    def open_settings_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Settings", 760, 730)
        panel = Panel()
        panel.Dock = DockStyle.Fill
        panel.AutoScroll = True
        d.Controls.Add(panel)
        entries = [
            ("search_engine", "Search engine ({q})"),
            ("home_page", "Home page (http/https)"),
            ("download_dir", "Download folder"),
        ]
        boxes: Dict[str, Any] = {}
        y = 16
        for key, text in entries:
            lbl = Label()
            lbl.Text = text
            lbl.SetBounds(px(14), px(y + 4), px(190), px(22))
            lbl.ForeColor = c_muted
            tb = TextBox()
            tb.SetBounds(px(210), px(y), px(520), px(24))
            tb.BackColor = c_bg
            tb.ForeColor = c_text
            tb.BorderStyle = BorderStyle.FixedSingle
            tb.Font = f_mono
            try:
                tb.Text = str(daily.get_setting(key, "") if daily is not None else "")
            except Exception:
                pass
            panel.Controls.Add(lbl)
            panel.Controls.Add(tb)
            boxes[key] = tb
            y += 36

        # Startup mode + Default zoom row
        lbl_startup = Label()
        lbl_startup.Text = "On startup"
        lbl_startup.SetBounds(px(14), px(y + 4), px(190), px(22))
        lbl_startup.ForeColor = c_muted
        cb_startup = ComboBox()
        cb_startup.DropDownStyle = ComboBoxStyle.DropDownList
        cb_startup.SetBounds(px(210), px(y), px(180), px(24))
        cb_startup.BackColor = c_bg
        cb_startup.ForeColor = c_text
        for mode in ("restore", "home", "ask"):
            cb_startup.Items.Add(mode)
        cur_startup = str(daily.get_setting("startup", "restore") if daily is not None else "restore")
        cb_startup.SelectedIndex = ("restore", "home", "ask").index(cur_startup) if cur_startup in ("restore", "home", "ask") else 0

        lbl_zoom = Label()
        lbl_zoom.Text = "Default zoom (0.25–5.0)"
        lbl_zoom.SetBounds(px(420), px(y + 4), px(180), px(22))
        lbl_zoom.ForeColor = c_muted
        tb_zoom = TextBox()
        tb_zoom.SetBounds(px(610), px(y), px(120), px(24))
        tb_zoom.BackColor = c_bg
        tb_zoom.ForeColor = c_text
        tb_zoom.BorderStyle = BorderStyle.FixedSingle
        tb_zoom.Font = f_mono
        tb_zoom.Text = str(_default_zoom())
        panel.Controls.Add(lbl_startup)
        panel.Controls.Add(cb_startup)
        panel.Controls.Add(lbl_zoom)
        panel.Controls.Add(tb_zoom)
        y += 38

        chk = CheckBox()
        chk.Text = "Save passwords"
        chk.SetBounds(px(210), px(y), px(170), px(24))
        chk.ForeColor = c_text
        try:
            chk.Checked = bool(daily.get_setting("password_autosave", True)) if daily is not None else True
        except Exception:
            chk.Checked = True
        panel.Controls.Add(chk)

        chk_af = CheckBox()
        chk_af.Text = "General autofill"
        chk_af.SetBounds(px(390), px(y), px(170), px(24))
        chk_af.ForeColor = c_text
        try:
            chk_af.Checked = bool(daily.get_setting("general_autofill", True)) if daily is not None else True
        except Exception:
            chk_af.Checked = True
        panel.Controls.Add(chk_af)

        chk_snd = CheckBox()
        chk_snd.Text = "UI sounds"
        chk_snd.SetBounds(px(570), px(y), px(160), px(24))
        chk_snd.ForeColor = c_text
        try:
            chk_snd.Checked = bool(daily.get_setting("ui_sounds", True)) if daily is not None else True
        except Exception:
            chk_snd.Checked = True
        panel.Controls.Add(chk_snd)
        y += 28

        chk_top_tabs = CheckBox()
        chk_top_tabs.Text = "Top tab bar (Ctrl+Shift+U)"
        chk_top_tabs.SetBounds(px(210), px(y), px(230), px(24))
        chk_top_tabs.ForeColor = c_text
        chk_top_tabs.Checked = bool(top_tabs_visible[0])
        panel.Controls.Add(chk_top_tabs)

        chk_phish = CheckBox()
        chk_phish.Text = "Anti-phishing GSUB-SHIELD"
        chk_phish.SetBounds(px(450), px(y), px(260), px(24))
        chk_phish.ForeColor = c_text
        try:
            chk_phish.Checked = bool(daily.get_setting("phishing_shield", True)) if daily is not None else True
        except Exception:
            chk_phish.Checked = True
        panel.Controls.Add(chk_phish)
        y += 28

        chk_strip = CheckBox()
        chk_strip.Text = "Strip tracking URL params (utm_*, fbclid, gclid)"
        chk_strip.SetBounds(px(210), px(y), px(440), px(24))
        chk_strip.ForeColor = c_text
        chk_strip.Checked = bool(strip_trackers_enabled[0])
        panel.Controls.Add(chk_strip)
        y += 28

        chk_mute_bg = CheckBox()
        chk_mute_bg.Text = "Mute newly opened background tabs"
        chk_mute_bg.SetBounds(px(210), px(y), px(440), px(24))
        chk_mute_bg.ForeColor = c_text
        chk_mute_bg.Checked = bool(mute_background_tabs_enabled[0])
        panel.Controls.Add(chk_mute_bg)
        y += 28

        chk_cookie_reject = CheckBox()
        chk_cookie_reject.Text = "Auto-reject cookie banners (strictly reject-only)"
        chk_cookie_reject.SetBounds(px(210), px(y), px(440), px(24))
        chk_cookie_reject.ForeColor = c_text
        chk_cookie_reject.Checked = bool(cookie_auto_reject_enabled[0])
        panel.Controls.Add(chk_cookie_reject)
        y += 28

        chk_fp_guard = CheckBox()
        chk_fp_guard.Text = "Fingerprint guard (canvas/WebGL/audio/CPU, opt-in)"
        chk_fp_guard.SetBounds(px(210), px(y), px(440), px(24))
        chk_fp_guard.ForeColor = c_text
        chk_fp_guard.Checked = bool(fingerprint_guard_enabled[0])
        panel.Controls.Add(chk_fp_guard)
        y += 32

        lbl_ab_rules = Label()
        lbl_ab_rules.Text = "Adblock custom rules (1/line)"
        lbl_ab_rules.SetBounds(px(14), px(y + 4), px(190), px(22))
        lbl_ab_rules.ForeColor = c_muted
        tb_ab_rules = TextBox()
        tb_ab_rules.Multiline = True
        tb_ab_rules.ScrollBars = ScrollBars.Vertical
        tb_ab_rules.SetBounds(px(210), px(y), px(520), px(58))
        tb_ab_rules.BackColor = c_bg
        tb_ab_rules.ForeColor = c_text
        tb_ab_rules.BorderStyle = BorderStyle.FixedSingle
        tb_ab_rules.Font = f_mono
        if adblock_engine is not None:
            try:
                tb_ab_rules.Text = "\r\n".join(adblock_engine.list_custom_rules())
            except Exception:
                pass
        panel.Controls.Add(lbl_ab_rules)
        panel.Controls.Add(tb_ab_rules)
        y += 66

        def _clear(kind: str) -> None:
            if daily is None:
                return
            if MessageBox.Show(f"Clear {kind}?", "XENO", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes:
                return
            if kind == "history":
                daily.clear_history()
            elif kind == "downloads":
                daily.clear_downloads()
            elif kind == "permissions":
                daily.clear_permissions()

        x = 14
        for kind in ("history", "downloads", "permissions"):
            b = make_btn(f"Clear {kind}", 118, fg=c_amber, height=28)
            b.SetBounds(px(x), px(y), px(118), px(28))
            b.Click += (lambda k: lambda _s2, _e2: _clear(k))(kind)
            panel.Controls.Add(b)
            x += 124

        b_upd = make_btn("Check updates", 118, fg=c_cyan, height=28)
        b_upd.SetBounds(px(400), px(y), px(118), px(28))
        b_upd.Click += lambda _s2, _e2: _check_updates_interactive()
        b_wipe = make_btn("Clear browsing data", 150, fg=c_amber, height=28)
        b_wipe.SetBounds(px(524), px(y), px(150), px(28))
        b_wipe.Click += lambda _s2, _e2: open_clear_data_dialog()
        panel.Controls.Add(b_upd)
        panel.Controls.Add(b_wipe)
        y += 36

        b_perms = make_btn("Manage permissions", 150, fg=c_cyan, height=28)
        b_perms.SetBounds(px(14), px(y), px(150), px(28))
        b_perms.Click += lambda _s2, _e2: open_permissions_dialog()
        b_pw = make_btn("Manage passwords", 160, fg=c_emerald, height=28)
        b_pw.SetBounds(px(172), px(y), px(160), px(28))
        b_pw.Click += lambda _s2, _e2: open_passwords_dialog()
        b_us = make_btn("Userscripts", 120, fg=c_brass, height=28)
        b_us.SetBounds(px(340), px(y), px(120), px(28))
        b_us.Click += lambda _s2, _e2: open_userscripts_dialog()
        b_sy = make_btn("Encrypted Sync", 130, fg=c_cyan, height=28)
        b_sy.SetBounds(px(468), px(y), px(130), px(28))
        b_sy.Click += lambda _s2, _e2: open_sync_dialog()
        b_diag_zip = make_btn("Export Diag .zip", 124, fg=c_brass, height=28)
        b_diag_zip.SetBounds(px(606), px(y), px(124), px(28))
        b_diag_zip.Click += export_diagnostics_interactive
        panel.Controls.Add(b_perms)
        panel.Controls.Add(b_pw)
        panel.Controls.Add(b_us)
        panel.Controls.Add(b_sy)
        panel.Controls.Add(b_diag_zip)
        y += 38

        b_ws_mgr = make_btn("Manage Custom Workspaces", 210, fg=c_cyan, height=28)
        b_ws_mgr.SetBounds(px(14), px(y), px(210), px(28))
        b_ws_mgr.Click += open_workspaces_dialog
        b_devt = make_btn("Offline Dev Tools", 150, fg=c_emerald, height=28)
        b_devt.SetBounds(px(232), px(y), px(150), px(28))
        b_devt.Click += open_dev_tools_dialog
        panel.Controls.Add(b_ws_mgr)
        panel.Controls.Add(b_devt)
        y += 42

        # --- Per-Workspace Network Privacy Section ---
        lbl_net_hdr = Label()
        lbl_net_hdr.Text = "NETWORK PRIVACY (per workspace — changes apply after restarting XENO)"
        lbl_net_hdr.SetBounds(px(14), px(y), px(716), px(22))
        lbl_net_hdr.ForeColor = c_brass
        lbl_net_hdr.Font = f_ui
        panel.Controls.Add(lbl_net_hdr)
        y += 28

        lbl_net_ws = Label()
        lbl_net_ws.Text = "Workspace"
        lbl_net_ws.SetBounds(px(14), px(y + 4), px(100), px(22))
        lbl_net_ws.ForeColor = c_muted
        cb_net_ws = ComboBox()
        cb_net_ws.DropDownStyle = ComboBoxStyle.DropDownList
        cb_net_ws.SetBounds(px(120), px(y), px(140), px(24))
        cb_net_ws.BackColor = c_bg
        cb_net_ws.ForeColor = c_text
        _ws_choices = ("perso", "travail", "dev")
        for wid_c in _ws_choices:
            cb_net_ws.Items.Add(wid_c)
        cb_net_ws.SelectedIndex = _ws_choices.index(current_ws[0]) if current_ws[0] in _ws_choices else 0

        lbl_net_kind = Label()
        lbl_net_kind.Text = "Profile kind"
        lbl_net_kind.SetBounds(px(290), px(y + 4), px(100), px(22))
        lbl_net_kind.ForeColor = c_muted
        cb_net_kind = ComboBox()
        cb_net_kind.DropDownStyle = ComboBoxStyle.DropDownList
        cb_net_kind.SetBounds(px(400), px(y), px(180), px(24))
        cb_net_kind.BackColor = c_bg
        cb_net_kind.ForeColor = c_text
        _kind_choices = ("direct", "tor", "socks5", "http", "warp", "system")
        for kc in _kind_choices:
            cb_net_kind.Items.Add(kc)
        panel.Controls.Add(lbl_net_ws)
        panel.Controls.Add(cb_net_ws)
        panel.Controls.Add(lbl_net_kind)
        panel.Controls.Add(cb_net_kind)
        y += 36

        lbl_proxy = Label()
        lbl_proxy.Text = "Proxy URL"
        lbl_proxy.SetBounds(px(14), px(y + 4), px(190), px(22))
        lbl_proxy.ForeColor = c_muted
        tb_proxy_url = TextBox()
        tb_proxy_url.SetBounds(px(210), px(y), px(520), px(24))
        tb_proxy_url.BackColor = c_bg
        tb_proxy_url.ForeColor = c_text
        tb_proxy_url.BorderStyle = BorderStyle.FixedSingle
        tb_proxy_url.Font = f_mono
        panel.Controls.Add(lbl_proxy)
        panel.Controls.Add(tb_proxy_url)
        y += 36

        lbl_doh_p = Label()
        lbl_doh_p.Text = "DoH Preset"
        lbl_doh_p.SetBounds(px(14), px(y + 4), px(190), px(22))
        lbl_doh_p.ForeColor = c_muted
        cb_doh_preset = ComboBox()
        cb_doh_preset.DropDownStyle = ComboBoxStyle.DropDownList
        cb_doh_preset.SetBounds(px(210), px(y), px(200), px(24))
        cb_doh_preset.BackColor = c_bg
        cb_doh_preset.ForeColor = c_text
        _doh_preset_keys = tuple(DOH_PRESETS.keys())
        for _dk in _doh_preset_keys:
            cb_doh_preset.Items.Add(_dk)
        _cur_doh_p = str(host_prefs.get("doh_preset", "off")).strip().lower()
        cb_doh_preset.SelectedIndex = _doh_preset_keys.index(_cur_doh_p) if _cur_doh_p in _doh_preset_keys else 0
        panel.Controls.Add(lbl_doh_p)
        panel.Controls.Add(cb_doh_preset)
        y += 34

        lbl_doh = Label()
        lbl_doh.Text = "DoH template (direct only)"
        lbl_doh.SetBounds(px(14), px(y + 4), px(190), px(22))
        lbl_doh.ForeColor = c_muted
        tb_doh_tpl = TextBox()
        tb_doh_tpl.SetBounds(px(210), px(y), px(520), px(24))
        tb_doh_tpl.BackColor = c_bg
        tb_doh_tpl.ForeColor = c_text
        tb_doh_tpl.BorderStyle = BorderStyle.FixedSingle
        tb_doh_tpl.Font = f_mono
        cb_doh_preset.SelectedIndexChanged += lambda _s2, _e2: setattr(
            tb_doh_tpl,
            "Text",
            resolve_doh_preset(str(cb_doh_preset.SelectedItem or "off")),
        )
        panel.Controls.Add(lbl_doh)
        panel.Controls.Add(tb_doh_tpl)
        y += 36

        b_test_proxy = make_btn("Test Proxy", 104, fg=c_cyan, height=28)
        b_test_proxy.SetBounds(px(210), px(y), px(104), px(28))
        b_detect_warp = make_btn("Detect WARP", 108, fg=c_emerald, height=28)
        b_detect_warp.SetBounds(px(320), px(y), px(108), px(28))
        b_tor_newnym = make_btn("New Tor ID", 98, fg=c_brass, height=28)
        b_tor_newnym.SetBounds(px(434), px(y), px(98), px(28))
        b_tor_circ = make_btn("Circuits", 84, fg=c_brass, height=28)
        b_tor_circ.SetBounds(px(538), px(y), px(84), px(28))
        panel.Controls.Add(b_test_proxy)
        panel.Controls.Add(b_detect_warp)
        panel.Controls.Add(b_tor_newnym)
        panel.Controls.Add(b_tor_circ)
        y += 34
        lbl_net_status = Label()
        lbl_net_status.Text = ""
        lbl_net_status.SetBounds(px(210), px(y), px(520), px(22))
        lbl_net_status.ForeColor = c_cyan
        lbl_net_status.Font = f_small
        panel.Controls.Add(lbl_net_status)
        y += 28

        lbl_tor_warn = Label()
        lbl_tor_warn.Text = ""
        lbl_tor_warn.SetBounds(px(14), px(y), px(716), px(92))
        lbl_tor_warn.ForeColor = c_amber
        lbl_tor_warn.Font = f_small
        panel.Controls.Add(lbl_tor_warn)
        y += 102

        _net_loading = [False]

        def _sync_net_fields(autofill_tor: bool = False) -> None:
            kind_sel = str(cb_net_kind.SelectedItem or "direct")
            if kind_sel in ("direct", "system"):
                tb_proxy_url.Text = ""
                tb_proxy_url.Enabled = False
            else:
                tb_proxy_url.Enabled = True
                if autofill_tor and kind_sel == "tor" and not tb_proxy_url.Text.strip():
                    tb_proxy_url.Text = "socks5h://127.0.0.1:9050"
            if kind_sel == "direct":
                tb_doh_tpl.Enabled = True
            else:
                tb_doh_tpl.Text = ""
                tb_doh_tpl.Enabled = False
            if kind_sel == "tor":
                warn_txt = str(getattr(_netprof, "HONEST_TOR_WARNING", "")) if _netprof is not None else ""
                lbl_tor_warn.Text = warn_txt
                lbl_tor_warn.ForeColor = c_amber
            else:
                lbl_tor_warn.Text = "Note: network profile changes apply on restart. Non-direct profiles disable non-proxied WebRTC UDP."
                lbl_tor_warn.ForeColor = c_muted

        def _load_ws_into_net_ui() -> None:
            _net_loading[0] = True
            try:
                sel_ws = str(cb_net_ws.SelectedItem or current_ws[0])
                prof_loaded = _ws_network_profile(sel_ws)
                if prof_loaded is not None:
                    k_val = str(getattr(prof_loaded, "kind", "direct"))
                    cb_net_kind.SelectedIndex = _kind_choices.index(k_val) if k_val in _kind_choices else 0
                    tb_proxy_url.Text = str(getattr(prof_loaded, "proxy_url", "") or "")
                    tb_doh_tpl.Text = str(getattr(prof_loaded, "doh_template", "") or "")
                else:
                    cb_net_kind.SelectedIndex = 0
                    tb_proxy_url.Text = ""
                    tb_doh_tpl.Text = ""
                lbl_net_status.Text = ""
                _sync_net_fields(autofill_tor=False)
            finally:
                _net_loading[0] = False

        def _on_net_ws_changed(_s2: Any, _e2: Any) -> None:
            _load_ws_into_net_ui()

        def _on_net_kind_changed(_s2: Any, _e2: Any) -> None:
            if _net_loading[0]:
                return
            _sync_net_fields(autofill_tor=True)

        def _build_profile_from_ui(sel_ws: str) -> Any:
            if _netprof is None:
                raise ValueError("xeno_network_profile module is unavailable.")
            k_sel = str(cb_net_kind.SelectedItem or "direct")
            p_url = tb_proxy_url.Text.strip()
            doh_url = tb_doh_tpl.Text.strip()
            if k_sel == "tor":
                prof_obj = _netprof.NetworkProfile(
                    id=sel_ws,
                    kind="tor",
                    proxy_url=p_url or "socks5h://127.0.0.1:9050",
                    bypass_list=(),
                    dns_mode="remote",
                    doh_template="",
                    webrtc_policy="disable_non_proxied_udp",
                    kill_switch=True,
                    disable_quic=True,
                    ephemeral_data=True,
                )
            elif k_sel in ("socks5", "http", "warp"):
                prof_obj = _netprof.NetworkProfile(
                    id=sel_ws,
                    kind=k_sel,
                    proxy_url=p_url,
                    bypass_list=(),
                    dns_mode="remote",
                    doh_template="",
                    webrtc_policy="disable_non_proxied_udp",
                    kill_switch=False,
                    disable_quic=False,
                    ephemeral_data=False,
                )
            elif k_sel == "system":
                prof_obj = _netprof.NetworkProfile(
                    id=sel_ws,
                    kind="system",
                    proxy_url="",
                    bypass_list=(),
                    dns_mode="system",
                    doh_template="",
                    webrtc_policy="disable_non_proxied_udp",
                    kill_switch=False,
                    disable_quic=False,
                    ephemeral_data=False,
                )
            else:
                prof_obj = _netprof.NetworkProfile(
                    id=sel_ws,
                    kind="direct",
                    proxy_url="",
                    bypass_list=(),
                    dns_mode="doh" if doh_url else "system",
                    doh_template=doh_url,
                    webrtc_policy="default",
                    kill_switch=False,
                    disable_quic=False,
                    ephemeral_data=False,
                )
            return prof_obj.validate()

        def _on_test_proxy(_s2: Any = None, _e2: Any = None) -> None:
            sel_ws = str(cb_net_ws.SelectedItem or current_ws[0])
            try:
                cand_prof = _build_profile_from_ui(sel_ws)
            except Exception as exc:
                lbl_net_status.ForeColor = c_amber
                lbl_net_status.Text = f"Invalid: {exc}"
                return
            lbl_net_status.ForeColor = c_cyan
            lbl_net_status.Text = "Probing proxy..."

            def _probe_worker() -> None:
                try:
                    res = _netprof.probe_proxy_health(cand_prof)
                    ok = bool(res.get("ok"))
                    reason = str(res.get("reason") or "")
                except Exception as exc:
                    ok = False
                    reason = str(exc)

                def _show_probe() -> None:
                    lbl_net_status.ForeColor = c_emerald if ok else c_amber
                    lbl_net_status.Text = f"{'OK' if ok else 'FAIL'}: {reason}"

                _ui_dispatch(d, _show_probe)

            threading.Thread(target=_probe_worker, daemon=True).start()

        def _on_detect_warp(_s2: Any = None, _e2: Any = None) -> None:
            if _netprof is None or not hasattr(_netprof, "detect_warp"):
                lbl_net_status.ForeColor = c_amber
                lbl_net_status.Text = "WARP detector unavailable."
                return
            lbl_net_status.ForeColor = c_cyan
            lbl_net_status.Text = "Detecting WARP..."

            def _warp_worker() -> None:
                try:
                    res = _netprof.detect_warp()
                except Exception as exc:
                    res = {"proxy_url": None, "warning": str(exc)}

                def _show_warp() -> None:
                    purl = res.get("proxy_url")
                    if purl:
                        _net_loading[0] = True
                        try:
                            cb_net_kind.SelectedIndex = _kind_choices.index("warp")
                            tb_proxy_url.Text = str(purl)
                            _sync_net_fields(autofill_tor=False)
                        finally:
                            _net_loading[0] = False
                        lbl_net_status.ForeColor = c_emerald
                        lbl_net_status.Text = f"WARP found: {purl}"
                    elif res.get("installed"):
                        lbl_net_status.ForeColor = c_amber
                        lbl_net_status.Text = "WARP installed, proxy not running."
                    else:
                        lbl_net_status.ForeColor = c_muted
                        lbl_net_status.Text = "WARP not detected."

                _ui_dispatch(d, _show_warp)

            threading.Thread(target=_warp_worker, daemon=True).start()

        def _set_net_status(msg_t: str, col_t: Any) -> None:
            lbl_net_status.ForeColor = col_t
            lbl_net_status.Text = msg_t

        def _on_tor_newnym(_s2: Any = None, _e2: Any = None) -> None:
            if _netprof is None or not hasattr(_netprof, "TorControlClient"):
                lbl_net_status.ForeColor = c_amber
                lbl_net_status.Text = "TorControlClient unavailable."
                return
            lbl_net_status.ForeColor = c_cyan
            lbl_net_status.Text = "Requesting NEWNYM..."

            def _newnym_worker() -> None:
                try:
                    with _netprof.TorControlClient(timeout=3.0) as tc:
                        tc.authenticate()
                        tc.signal_newnym()
                    msg_t, col_t = "Tor NEWNYM OK — new circuit requested.", c_emerald
                except Exception as exc:
                    msg_t, col_t = f"Tor NEWNYM failed: {exc}", c_amber
                _ui_dispatch(d, lambda m=msg_t, col=col_t: _set_net_status(m, col))

            threading.Thread(target=_newnym_worker, daemon=True).start()

        def _on_tor_circuits(_s2: Any = None, _e2: Any = None) -> None:
            if _netprof is None or not hasattr(_netprof, "TorControlClient"):
                lbl_net_status.ForeColor = c_amber
                lbl_net_status.Text = "TorControlClient unavailable."
                return
            lbl_net_status.ForeColor = c_cyan
            lbl_net_status.Text = "Querying Tor circuits..."

            def _circ_worker() -> None:
                try:
                    with _netprof.TorControlClient(timeout=3.0) as tc:
                        tc.authenticate()
                        circs = tc.get_circuit_status()
                    built = sum(1 for c in circs if c.get("status") == "BUILT")
                    msg_t, col_t = f"Tor circuits: {len(circs)} total ({built} BUILT)", c_emerald
                except Exception as exc:
                    msg_t, col_t = f"Tor circuit query failed: {exc}", c_amber
                _ui_dispatch(d, lambda m=msg_t, col=col_t: _set_net_status(m, col))

            threading.Thread(target=_circ_worker, daemon=True).start()

        cb_net_ws.SelectedIndexChanged += _on_net_ws_changed
        cb_net_kind.SelectedIndexChanged += _on_net_kind_changed
        b_test_proxy.Click += _on_test_proxy
        b_detect_warp.Click += _on_detect_warp
        b_tor_newnym.Click += _on_tor_newnym
        b_tor_circ.Click += _on_tor_circuits
        _load_ws_into_net_ui()

        def _save(_s2: Any = None, _e2: Any = None) -> None:
            se = boxes["search_engine"].Text.strip()
            hp = boxes["home_page"].Text.strip()
            ddir = boxes["download_dir"].Text.strip()
            if "{q}" not in se:
                MessageBox.Show("Search engine template must contain '{q}'.", "XENO Settings", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            if not hp.startswith(("http://", "https://")):
                MessageBox.Show("Home page must start with http:// or https://.", "XENO Settings", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            try:
                zv = float(tb_zoom.Text.strip())
                if not (0.25 <= zv <= 5.0):
                    raise ValueError("out of range")
            except ValueError:
                MessageBox.Show("Default zoom must be a number between 0.25 and 5.0.", "XENO Settings", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            sel_ws = str(cb_net_ws.SelectedItem or current_ws[0])
            net_prof_obj = None
            if daily is not None and _netprof is not None:
                try:
                    net_prof_obj = _build_profile_from_ui(sel_ws)
                except Exception as exc:
                    MessageBox.Show(str(exc), "XENO Network Privacy", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                    return
            if daily is not None:
                daily.set_setting("search_engine", se)
                daily.set_setting("home_page", hp)
                daily.set_setting("download_dir", ddir)
                daily.set_setting("startup", str(cb_startup.SelectedItem or "restore"))
                daily.set_setting("zoom_default", round(zv, 2))
                daily.set_setting("password_autosave", bool(chk.Checked))
                daily.set_setting("general_autofill", bool(chk_af.Checked))
                daily.set_setting("ui_sounds", bool(chk_snd.Checked))
                daily.set_setting("phishing_shield", bool(chk_phish.Checked))
                if net_prof_obj is not None and _netprof is not None:
                    try:
                        _netprof.save_network_profile(daily, sel_ws, net_prof_obj)
                    except Exception as exc:
                        MessageBox.Show(str(exc), "XENO Network Privacy", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                        return
            strip_trackers_enabled[0] = bool(chk_strip.Checked)
            host_prefs["strip_tracking_params"] = strip_trackers_enabled[0]
            mute_background_tabs_enabled[0] = bool(chk_mute_bg.Checked)
            host_prefs["mute_background_tabs"] = mute_background_tabs_enabled[0]
            cookie_auto_reject_enabled[0] = bool(chk_cookie_reject.Checked)
            host_prefs["cookie_auto_reject"] = cookie_auto_reject_enabled[0]
            fingerprint_guard_enabled[0] = bool(chk_fp_guard.Checked)
            host_prefs["fingerprint_guard"] = fingerprint_guard_enabled[0]
            _sel_doh_p = str(cb_doh_preset.SelectedItem or "off").strip().lower()
            host_prefs["doh_preset"] = _sel_doh_p if _sel_doh_p in DOH_PRESETS else "off"
            save_host_prefs(profile_dir, host_prefs)
            _cur_core_s = _active_core()
            if _cur_core_s is not None:
                try:
                    _cur_core_s.ExecuteScriptAsync(build_cookie_auto_reject_script(cookie_auto_reject_enabled[0]))
                    _cur_core_s.ExecuteScriptAsync(build_fingerprint_guard_script(fingerprint_guard_enabled[0]))
                except Exception:
                    pass
            if adblock_engine is not None:
                try:
                    existing_r = set(adblock_engine.list_custom_rules())
                    wanted_r = [ln.strip() for ln in str(tb_ab_rules.Text or "").splitlines() if ln.strip()]
                    wanted_set = set(wanted_r)
                    for old_r in list(existing_r - wanted_set):
                        adblock_engine.remove_custom_rule(old_r)
                    for new_r in wanted_r:
                        if new_r not in existing_r:
                            adblock_engine.add_custom_rule(new_r)
                except Exception as exc:
                    print(f"[xeno-host] custom adblock rules save error: {exc}", flush=True)
            _apply_live_settings()
            want_top = bool(chk_top_tabs.Checked)
            if want_top != bool(top_tabs_visible[0]):
                top_tabs_visible[0] = want_top
                top_tab_bar.Visible = want_top
                host_prefs["top_tabs_visible"] = want_top
                save_host_prefs(profile_dir, host_prefs)
                _sync_top_panel_height()
                _layout_top_tabs()
                _resize_url_box()
            d.Close()

        btn_save = make_btn("Save", 90, fg=c_brass, height=30)
        btn_save.SetBounds(px(210), px(y), px(90), px(30))
        btn_save.Click += _save
        btn_close = make_btn("Close", 90, fg=c_muted, height=30)
        btn_close.SetBounds(px(640), px(y), px(90), px(30))
        btn_close.Click += lambda _s2, _e2: d.Close()
        panel.Controls.Add(btn_save)
        panel.Controls.Add(btn_close)
        d.AcceptButton = btn_save
        d.CancelButton = btn_close
        d.ShowDialog(form)

    def open_history_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO History — FTS5 Search (site:, before:, after:)", 900, 600)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        q = TextBox()
        q.Dock = DockStyle.Top
        q.BackColor = c_bg
        q.ForeColor = c_text
        q.BorderStyle = BorderStyle.FixedSingle
        q.Font = f_mono
        bottom = Panel()
        bottom.Dock = DockStyle.Bottom
        bottom.Height = px(44)
        items_state: List[Dict[str, Any]] = []

        def _refresh() -> None:
            query_txt = q.Text.strip()
            used_fts = False
            if history_sqlite_holder[0] is not None:
                try:
                    fts_rows = search_history_fts(history_sqlite_holder[0], query_txt, limit=500)
                    if fts_rows or any(tok in query_txt.lower() for tok in ("site:", "before:", "after:")):
                        items_state[:] = fts_rows
                        used_fts = True
                except Exception:
                    used_fts = False
            if not used_fts:
                items_state[:] = daily.list_history(500, q.Text) if daily is not None else []
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                for it in items_state:
                    try:
                        ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(int(it.get("ts") or 0)))
                    except Exception:
                        ts = "?"
                    lb.Items.Add(f"{ts}  {(it.get('title') or '')[:48]:<48}  {(it.get('url') or '')[:70]}")
            finally:
                lb.EndUpdate()

        def _open(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if 0 <= idx < len(items_state):
                add_tab(items_state[idx]["url"], switch=True)
                d.Close()

        def _remove_sel(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if daily is not None and 0 <= idx < len(items_state):
                it = items_state[idx]
                daily.remove_history_entry(str(it.get("url") or ""), ts=int(it.get("ts") or 0))
                _refresh()

        def _clear(_s2: Any = None, _e2: Any = None) -> None:
            if daily is None:
                return
            if MessageBox.Show("Clear all history?", "XENO", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes:
                daily.clear_history()
                _refresh()

        b_open = make_btn("Open", 90, fg=c_brass, height=30)
        b_open.SetBounds(px(8), px(6), px(90), px(30))
        b_open.Click += _open
        b_rem = make_btn("Remove", 90, fg=c_amber, height=30)
        b_rem.SetBounds(px(104), px(6), px(90), px(30))
        b_rem.Click += _remove_sel
        b_clear = make_btn("Clear", 90, fg=c_amber, height=30)
        b_clear.SetBounds(px(200), px(6), px(90), px(30))
        b_clear.Click += _clear
        b_close = make_btn("Close", 90, fg=c_muted, height=30)
        b_close.SetBounds(px(296), px(6), px(90), px(30))
        b_close.Click += lambda _s2, _e2: d.Close()
        bottom.Controls.Add(b_open)
        bottom.Controls.Add(b_rem)
        bottom.Controls.Add(b_clear)
        bottom.Controls.Add(b_close)
        q.TextChanged += lambda _s2, _e2: _refresh()
        lb.DoubleClick += _open
        d.CancelButton = b_close
        d.Controls.Add(lb)
        d.Controls.Add(bottom)
        d.Controls.Add(q)
        def _on_hist_shown(_s2: Any, _e2: Any) -> None:
            _refresh()
            q.Focus()

        d.Shown += _on_hist_shown
        d.ShowDialog(form)

    def open_downloads_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Downloads", 940, 540)
        lb = ListBox()
        lb.Dock = DockStyle.Fill
        lb.BackColor = c_bg
        lb.ForeColor = c_text
        lb.Font = f_mono
        lb.BorderStyle = BorderStyle.FixedSingle
        bottom = Panel()
        bottom.Dock = DockStyle.Bottom
        bottom.Height = px(44)
        items_state: List[Dict[str, Any]] = []
        dl_timer = Timer()
        dl_timer.Interval = 1000

        def _refresh(_s2: Any = None, _e2: Any = None) -> None:
            if d.IsDisposed:
                return
            sel_path = str(items_state[lb.SelectedIndex].get("path") or "") if 0 <= lb.SelectedIndex < len(items_state) else ""
            items_state[:] = daily.list_downloads(300) if daily is not None else []
            lb.BeginUpdate()
            try:
                lb.Items.Clear()
                restore_idx = -1
                for i, it in enumerate(items_state):
                    lb.Items.Add(format_download_row(it))
                    if sel_path and str(it.get("path") or "") == sel_path:
                        restore_idx = i
                if restore_idx >= 0:
                    lb.SelectedIndex = restore_idx
            finally:
                lb.EndUpdate()

        def _open(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if 0 <= idx < len(items_state):
                p = str(items_state[idx].get("path") or "")
                try:
                    if os.path.isfile(p):
                        if is_dangerous_download_ext(p):
                            dl_audit = inspect_host_download(p)
                            dl_reasons = "\n".join(str(r) for r in (dl_audit.get("reasons") or []))
                            warn_detail = f"\n{dl_reasons}" if dl_reasons else ""
                            if MessageBox.Show(
                                f"This file triggered a security warning ({os.path.basename(p)}).{warn_detail}\n\nOpen it anyway?",
                                "XENO Security Warning",
                                MessageBoxButtons.YesNo,
                                MessageBoxIcon.Warning,
                            ) != DialogResult.Yes:
                                return
                        _startfile = getattr(os, "startfile", None)
                        if _startfile is not None:
                            _startfile(p)
                    else:
                        _startfile = getattr(os, "startfile", None)
                        if _startfile is not None:
                            _startfile(os.path.dirname(p) or profile_dir)
                except Exception as exc:
                    MessageBox.Show(str(exc), "XENO", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _cancel(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if not (0 <= idx < len(items_state)):
                return
            p = str(items_state[idx].get("path") or "")
            with dl_lock:
                op = active_downloads.get(p)
            if op is None:
                return
            try:
                op.Cancel()
                _refresh()
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO Downloads", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _remove(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if daily is None or not (0 <= idx < len(items_state)):
                return
            p = str(items_state[idx].get("path") or "")
            daily.remove_download(p)
            _refresh()

        def _folder(_s2: Any = None, _e2: Any = None) -> None:
            try:
                folder = str(daily.get_setting("download_dir") or "") if daily is not None else ""
                folder = folder or os.path.join(profile_dir, "downloads")
                os.makedirs(folder, exist_ok=True)
                _startfile = getattr(os, "startfile", None)
                if _startfile is not None:
                    _startfile(folder)
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _retry(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if not (0 <= idx < len(items_state)):
                return
            u = str(items_state[idx].get("url") or "").strip()
            if not u.startswith(("http://", "https://")):
                MessageBox.Show("Only http/https downloads can be retried.", "XENO Downloads", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            allowed_o, reason_o = _check_onion_nav(u, current_ws[0])
            if not allowed_o:
                MessageBox.Show(reason_o or "Download URL blocked by network profile.", "XENO Network Privacy", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            navigate_active(u)

        def _clear(_s2: Any = None, _e2: Any = None) -> None:
            if daily is None:
                return
            if MessageBox.Show("Clear download list?", "XENO", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes:
                daily.clear_downloads()
                _refresh()

        def _dl_closed(_s2: Any, _e2: Any) -> None:
            try:
                dl_timer.Stop()
                dl_timer.Dispose()
            except Exception:
                pass

        b_open = make_btn("Open", 86, fg=c_brass, height=30)
        b_open.SetBounds(px(8), px(6), px(86), px(30))
        b_open.Click += _open
        b_folder = make_btn("Folder", 86, fg=c_cyan, height=30)
        b_folder.SetBounds(px(100), px(6), px(86), px(30))
        b_folder.Click += _folder
        b_retry = make_btn("Retry", 86, fg=c_emerald, height=30)
        b_retry.SetBounds(px(192), px(6), px(86), px(30))
        b_retry.Click += _retry
        b_cancel = make_btn("Cancel", 86, fg=c_amber, height=30)
        b_cancel.SetBounds(px(284), px(6), px(86), px(30))
        b_cancel.Click += _cancel
        b_rem = make_btn("Remove", 86, fg=c_amber, height=30)
        b_rem.SetBounds(px(376), px(6), px(86), px(30))
        b_rem.Click += _remove
        def _verify_sha256(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if not (0 <= idx < len(items_state)):
                return
            p = str(items_state[idx].get("path") or "")
            if not os.path.isfile(p):
                MessageBox.Show("Downloaded file not found on disk.", "XENO SHA-256", MessageBoxButtons.OK, MessageBoxIcon.Warning)
                return
            try:
                hashes = verify_download_sha256(p)
                _copy_text(str(hashes.get("sha256") or ""))
                MessageBox.Show(
                    f"File: {os.path.basename(p)}\n"
                    f"Size: {hashes.get('size_bytes')} bytes\n\n"
                    f"SHA-256 (copied):\n{hashes.get('sha256')}\n\n"
                    f"SHA-512:\n{hashes.get('sha512')}",
                    "XENO Download SHA-256 Verifier",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information,
                )
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO SHA-256", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        b_clear = make_btn("Clear", 86, fg=c_amber, height=30)
        b_clear.SetBounds(px(468), px(6), px(86), px(30))
        b_clear.Click += _clear
        b_sha = make_btn("Verify SHA-256", 118, fg=c_cyan, height=30)
        b_sha.SetBounds(px(560), px(6), px(118), px(30))
        b_sha.Click += _verify_sha256
        b_close = make_btn("Close", 86, fg=c_muted, height=30)
        b_close.SetBounds(px(686), px(6), px(86), px(30))
        b_close.Click += lambda _s2, _e2: d.Close()
        bottom.Controls.Add(b_open)
        bottom.Controls.Add(b_folder)
        bottom.Controls.Add(b_retry)
        bottom.Controls.Add(b_cancel)
        bottom.Controls.Add(b_rem)
        bottom.Controls.Add(b_clear)
        bottom.Controls.Add(b_sha)
        bottom.Controls.Add(b_close)
        lb.DoubleClick += _open
        dl_timer.Tick += _refresh
        d.FormClosed += _dl_closed
        d.CancelButton = b_close
        d.Controls.Add(lb)
        d.Controls.Add(bottom)
        def _on_dl_shown(_s2: Any, _e2: Any) -> None:
            _refresh()
            dl_timer.Start()

        d.Shown += _on_dl_shown
        d.ShowDialog(form)

    def open_private_tab(_s: Any = None, _e: Any = None) -> None:
        add_tab(_home_url(), switch=True, private=True)

    # Build Workspace Switcher Buttons with crisp vector icons
    for wdef in WORKSPACE_DEFS:
        wid = wdef["id"]
        wb = make_btn(
            WORKSPACE_SHORT_NAMES.get(wid, wid),
            76,
            fg=_ws_accent_color(wid),
            bg=c_btn,
            height=32,
            font=f_small,
            icon=_vec_bmp(WORKSPACE_ICONS.get(wid, "xeno_logo"), wdef["accent_rgb"], 14),
        )
        wb.Click += (lambda target_ws: (lambda _s, _e: switch_workspace(target_ws)))(wid)
        ws_buttons[wid] = wb
        ws_bar.Controls.Add(wb)

    # Wire Events
    lock_pic.Click += open_site_info_dialog
    btn_zoom_badge.Click += lambda _s, _e: _zoom_active(0.0)
    btn_sidebar.Click += toggle_sidebar
    btn_top_new_tab.Click += lambda _s, _e: add_tab(_home_url(), switch=True)
    def _scroll_top_tabs_left(_s: Any, _e: Any) -> None:
        top_tab_scroll[0] = max(0, top_tab_scroll[0] - px(160))
        _layout_top_tabs()

    def _scroll_top_tabs_right(_s: Any, _e: Any) -> None:
        top_tab_scroll[0] = top_tab_scroll[0] + px(160)
        _layout_top_tabs()

    def _on_top_tabs_wheel(_s: Any, ev: Any) -> None:
        delta = int(getattr(ev, "Delta", 0) or 0)
        if delta != 0:
            step = -px(96) if delta > 0 else px(96)
            top_tab_scroll[0] = max(0, top_tab_scroll[0] + step)
            _layout_top_tabs()

    def _on_top_bar_mouse_leave(_s: Any, _e: Any) -> None:
        if locked_tab_width[0] is None:
            return
        try:
            rect = top_tab_bar.RectangleToScreen(top_tab_bar.ClientRectangle)
            if rect.Contains(Form.MousePosition):
                return
        except Exception:
            pass
        locked_tab_width[0] = None
        _layout_top_tabs()

    btn_top_scroll_l.Click += _scroll_top_tabs_left
    btn_top_scroll_r.Click += _scroll_top_tabs_right
    top_tabs_host.DoubleClick += lambda _s, _e: add_tab(_home_url(), switch=True)
    top_tab_bar.DoubleClick += lambda _s, _e: add_tab(_home_url(), switch=True)
    top_tab_bar.MouseWheel += _on_top_tabs_wheel
    top_tabs_host.MouseWheel += _on_top_tabs_wheel
    top_tab_bar.MouseLeave += _on_top_bar_mouse_leave
    top_ws_menu = make_dark_menu([
        (f"{w['label']} workspace", (lambda target_ws: lambda: switch_workspace(target_ws))(w["id"]))
        for w in WORKSPACE_DEFS
    ])
    btn_top_ws.Click += lambda _s, _e: top_ws_menu.Show(btn_top_ws, Point(0, btn_top_ws.Height))

    def _on_new_tab_mid_up(_s: Any, ev: Any) -> None:
        if ev.Button == MouseButtons.Middle:
            _ui_dispatch_async(form, reopen_closed_tab)

    def _on_reload_mid_up(_s: Any, ev: Any) -> None:
        if ev.Button == MouseButtons.Middle:
            tl = _cur_tabs()
            if tl and _cur_idx() < len(tl):
                cur_t = tl[_cur_idx()]
                _ui_dispatch_async(form, lambda u=cur_t["url"], p=bool(cur_t.get("private")): add_tab(u, switch=False, private=p, adjacent=True))

    btn_top_new_tab.MouseUp += _on_new_tab_mid_up
    btn_reload.MouseUp += _on_reload_mid_up

    tab_tooltip.SetToolTip(btn_sidebar, "Toggle Sidebar (Ctrl+B)")
    tab_tooltip.SetToolTip(btn_back, "Back (Alt+Left)")
    tab_tooltip.SetToolTip(btn_fwd, "Forward (Alt+Right)")
    tab_tooltip.SetToolTip(btn_reload, "Reload (Ctrl+R / F5)")
    tab_tooltip.SetToolTip(btn_star, "Bookmark (Ctrl+D)")
    tab_tooltip.SetToolTip(btn_sleep, "Sleep active tab to XVM mmap")
    tab_tooltip.SetToolTip(btn_jingle, "Play XENO jingle")
    tab_tooltip.SetToolTip(btn_top_new_tab, "New tab (Ctrl+T)")
    tab_tooltip.SetToolTip(btn_top_ws, "Switch workspace")
    btn_new_tab_side.Click += lambda _s, _e: add_tab(_home_url(), switch=True)
    btn_autosleep.Click += cycle_autosleep
    btn_star.Click += bookmark_active_tab
    btn_go.Click += lambda _s, _e: navigate_active(url_box.Text)
    btn_cmdk.Click += open_command_palette
    btn_shield.Click += toggle_shield
    btn_back.Click += lambda _s, _e: _nav_active(-1)
    btn_fwd.Click += lambda _s, _e: _nav_active(+1)
    btn_reload.Click += lambda _s, _e: _reload_active()
    btn_split.Click += toggle_split_view
    btn_split_go.Click += lambda _s, _e: _ensure_split_webview(_normalize_nav_url(split_url_box.Text))
    btn_split_close.Click += toggle_split_view
    btn_pip.Click += open_floating_pip
    btn_extract.Click += extract_live_dom_to_xeno
    btn_sleep.Click += sleep_active_tab
    btn_hub.Click += lambda _s, _e: add_tab(local_server_url, switch=True)

    def _play_jingle(_s: Any = None, _e: Any = None) -> None:
        def _worker() -> None:
            wav_bytes = b""
            try:
                req = urllib.request.Request(
                    local_server_url.rstrip("/") + "/assets/xeno_jingle.wav",
                    headers=_api_headers(),
                )
                with urllib.request.urlopen(req, timeout=3.0) as resp:
                    wav_bytes = resp.read(4 * 1024 * 1024)
            except Exception:
                local_wav = os.path.join(root, "assets", "xeno_jingle.wav")
                if os.path.isfile(local_wav):
                    try:
                        with open(local_wav, "rb") as fh:
                            wav_bytes = fh.read(4 * 1024 * 1024)
                    except Exception:
                        wav_bytes = b""
            if not wav_bytes:
                return
            ms = None
            sp = None
            try:
                from System.Media import SoundPlayer
                ms = MemoryStream(wav_bytes)
                sp = SoundPlayer(ms)
                sp.PlaySync()
            except Exception as exc:
                print(f"[xeno-host] jingle playback error: {exc}", flush=True)
            finally:
                try:
                    if sp is not None:
                        sp.Dispose()
                except Exception:
                    pass
                try:
                    if ms is not None:
                        ms.Dispose()
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    btn_jingle.Click += _play_jingle

    def _on_split_url_keydown(_s: Any, e: Any) -> None:
        if e.KeyCode == Keys.Enter:
            e.SuppressKeyPress = True
            _ensure_split_webview(_normalize_nav_url(split_url_box.Text))

    split_url_box.KeyDown += _on_split_url_keydown

    def _active_core() -> Any:
        tl = _cur_tabs()
        if not tl:
            return None
        tab = tl[_cur_idx()]
        wv = tab.get("wv")
        return wv.CoreWebView2 if wv is not None else None

    def _reload_active() -> None:
        tl = _cur_tabs()
        if not tl:
            return
        tab = tl[_cur_idx()]
        tab["_err_page_for"] = ""
        if tab.get("sleeping") or tab.get("wv") is None:
            wake_tab(tab, current_ws[0])
        else:
            tab["wv"].Reload()

    def _nav_active(delta: int) -> None:
        core = _active_core()
        if core is None:
            return
        if delta < 0 and core.CanGoBack:
            core.GoBack()
        elif delta > 0 and core.CanGoForward:
            core.GoForward()

    def _play_ui_sound(kind: str = "info") -> None:
        try:
            if daily is not None and not bool(daily.get_setting("ui_sounds", True)):
                return
            from System.Media import SystemSounds
            snd = {"tab": SystemSounds.Asterisk, "close": SystemSounds.Question, "done": SystemSounds.Exclamation}.get(kind, SystemSounds.Asterisk)
            threading.Thread(target=lambda: snd.Play(), daemon=True).start()
        except Exception:
            pass

    # --- Address-bar autocomplete from history ---
    url_suggest = ListBox()
    url_suggest.Visible = False
    url_suggest.BackColor = c_side
    url_suggest.ForeColor = c_text
    url_suggest.Font = f_mono
    url_suggest.BorderStyle = BorderStyle.FixedSingle
    url_suggest.IntegralHeight = False
    url_suggest.ItemHeight = px(22)
    form.Controls.Add(url_suggest)
    url_suggest_urls: List[str] = []
    url_suggest_calcs: Dict[int, str] = {}

    def _hide_suggest() -> None:
        url_suggest.Visible = False

    def _place_suggest() -> None:
        try:
            pt = url_box.PointToScreen(Point(0, url_box.Height))
            local = form.PointToClient(pt)
            url_suggest.Left = local.X
            url_suggest.Top = local.Y
            url_suggest.Width = url_box.Width
            rows = max(1, url_suggest.Items.Count)
            url_suggest.Height = rows * url_suggest.ItemHeight + px(4)
            url_suggest.BringToFront()
        except Exception:
            pass

    def _update_suggest() -> None:
        if not url_box.Focused:
            _hide_suggest()
            return
        q = url_box.Text.strip()
        if len(q) < 2:
            _hide_suggest()
            return
        tl = _cur_tabs()
        if tl and q == str(tl[_cur_idx()].get("url") or ""):
            _hide_suggest()
            return
        instant = eval_instant_answer(q)
        rows: List[Dict[str, Any]] = []
        if daily is not None:
            try:
                rows = daily.list_history(limit=200, query=q)
            except Exception:
                rows = []
        suggestions = filter_history_suggestions(rows, limit=8, query=q)
        url_suggest.BeginUpdate()
        try:
            url_suggest.Items.Clear()
            url_suggest_urls.clear()
            url_suggest_calcs.clear()
            if instant is not None:
                url_suggest_calcs[0] = instant["result"]
                url_suggest.Items.Add(f"= {instant['result']}  [{instant['kind']}]")
                url_suggest_urls.append("")
            for label, u in suggestions:
                url_suggest.Items.Add(label)
                url_suggest_urls.append(u)
        finally:
            url_suggest.EndUpdate()
        if url_suggest.Items.Count:
            url_suggest.SelectedIndex = 0
            _place_suggest()
            url_suggest.Visible = True
        else:
            _hide_suggest()

    def _accept_suggest() -> bool:
        i = url_suggest.SelectedIndex
        if not url_suggest.Visible or not (0 <= i < len(url_suggest_urls)):
            return False
        if i in url_suggest_calcs:
            calc_val = url_suggest_calcs[i]
            try:
                from System.Windows.Forms import Clipboard
                Clipboard.SetText(calc_val)
            except Exception:
                pass
            _hide_suggest()
            url_box.Text = calc_val
            url_box.SelectAll()
            return True
        u = url_suggest_urls[i]
        _hide_suggest()
        navigate_active(u)
        return True

    def _on_url_key(sender: Any, e: Any) -> None:
        if e.KeyCode == Keys.Down and url_suggest.Visible:
            e.SuppressKeyPress = True
            url_suggest.SelectedIndex = min(len(url_suggest_urls) - 1, url_suggest.SelectedIndex + 1)
        elif e.KeyCode == Keys.Up and url_suggest.Visible:
            e.SuppressKeyPress = True
            url_suggest.SelectedIndex = max(0, url_suggest.SelectedIndex - 1)
        elif e.KeyCode == Keys.Escape:
            e.SuppressKeyPress = True
            _hide_suggest()
        elif e.KeyCode == Keys.Enter:
            e.SuppressKeyPress = True
            if not _accept_suggest():
                _hide_suggest()
                navigate_active(url_box.Text)

    def _on_suggest_mousedown(_s: Any, e: Any) -> None:
        try:
            idx = int(url_suggest.IndexFromPoint(e.Location))
        except Exception:
            idx = -1
        if 0 <= idx < len(url_suggest_urls):
            url_suggest.SelectedIndex = idx
            _accept_suggest()

    def _hide_suggest_if_unfocused() -> None:
        if not url_suggest.IsDisposed and not url_suggest.Focused:
            _hide_suggest()

    url_box.TextChanged += lambda _s, _e: _update_suggest()
    url_box.KeyDown += _on_url_key
    url_box.LostFocus += lambda _s, _e: _ui_dispatch_async(form, _hide_suggest_if_unfocused)
    url_suggest.MouseDown += _on_suggest_mousedown

    def _run_find(direction: int = 0) -> None:
        core = _active_core()
        if core is None:
            find_count_lbl.Text = "0 / 0"
            return
        q = find_box.Text
        js = (
            build_find_in_page_js(
                q,
                direction,
                case_sensitive=find_case_sensitive[0],
                use_regex=find_use_regex[0],
            )
            if q
            else CLEAR_FIND_IN_PAGE_JS
        )
        try:
            tk = core.ExecuteScriptAsync(js)

            def _on_find_res(res_tk: Any) -> None:
                try:
                    raw_r = json.loads(str(res_tk.Result or '""'))
                    info = json.loads(raw_r) if isinstance(raw_r, str) and raw_r else {}
                    bad_rx = bool(info.get("invalid_regex"))
                    tot = int(info.get("total") or 0)
                    cur = int(info.get("current") or 0)
                except Exception:
                    bad_rx, tot, cur = False, 0, 0
                label_txt = "bad regex" if bad_rx else f"{cur} / {tot}"
                _ui_dispatch(form, lambda txt=label_txt: setattr(find_count_lbl, "Text", txt) if not find_count_lbl.IsDisposed else None)

            tk.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_on_find_res))
        except Exception:
            find_count_lbl.Text = "0 / 0"

    def open_find_bar() -> None:
        find_bar.Visible = True
        try:
            find_bar.SendToBack()
        except Exception:
            pass
        find_box.Focus()
        find_box.SelectAll()
        if find_box.Text:
            _run_find(0)
        else:
            find_count_lbl.Text = "0 / 0"

    def close_find_bar() -> None:
        find_timer.Stop()
        find_bar.Visible = False
        find_count_lbl.Text = "0 / 0"
        core = _active_core()
        if core is not None:
            try:
                core.ExecuteScriptAsync(CLEAR_FIND_IN_PAGE_JS)
            except Exception:
                pass

    def _on_find_tick(_s: Any, _e: Any) -> None:
        find_timer.Stop()
        if not form.IsDisposed and find_bar.Visible:
            _run_find(0)

    def _on_find_text(_s: Any, _e: Any) -> None:
        find_timer.Stop()
        find_timer.Start()

    def _on_find_key(_s: Any, e: Any) -> None:
        if e.KeyCode == Keys.Enter:
            e.SuppressKeyPress = True
            find_timer.Stop()
            _run_find(-1 if e.Shift else 1)
        elif e.KeyCode == Keys.Escape:
            e.SuppressKeyPress = True
            close_find_bar()

    def _toggle_find_cs(_s: Any = None, _e: Any = None) -> None:
        find_case_sensitive[0] = not find_case_sensitive[0]
        btn_find_cs.ForeColor = c_brass if find_case_sensitive[0] else c_muted
        if find_box.Text:
            _run_find(0)

    def _toggle_find_rx(_s: Any = None, _e: Any = None) -> None:
        find_use_regex[0] = not find_use_regex[0]
        btn_find_rx.ForeColor = c_brass if find_use_regex[0] else c_muted
        if find_box.Text:
            _run_find(0)

    find_timer.Tick += _on_find_tick
    find_box.TextChanged += _on_find_text
    find_box.KeyDown += _on_find_key
    btn_find_cs.Click += _toggle_find_cs
    btn_find_rx.Click += _toggle_find_rx
    btn_find_prev.Click += lambda _s, _e: _run_find(-1)
    btn_find_next.Click += lambda _s, _e: _run_find(1)
    btn_find_close.Click += lambda _s, _e: close_find_bar()

    def _dispatch_shortcut_action(action: str) -> bool:
        if action == "toggle_bookmarks":
            toggle_bookmarks_bar()
        elif action == "open_pip":
            open_floating_pip()
        elif action == "print":
            _print_active()
        elif action == "find_page":
            open_find_bar()
        elif action == "private_tab":
            open_private_tab()
        elif action == "reopen_tab":
            reopen_closed_tab()
        elif action == "closed_tabs_picker":
            open_closed_tabs_picker_dialog()
        elif action == "clear_data":
            open_clear_data_dialog()
        elif action == "history":
            open_history_dialog()
        elif action == "downloads":
            open_downloads_dialog()
        elif action == "settings":
            open_settings_dialog()
        elif action == "passwords":
            open_passwords_dialog()
        elif action == "userscripts":
            open_userscripts_dialog()
        elif action == "sync":
            open_sync_dialog()
        elif action == "zoom_in":
            _zoom_active(+0.1)
        elif action == "zoom_out":
            _zoom_active(-0.1)
        elif action == "zoom_reset":
            _zoom_active(0.0)
        elif action == "command_palette":
            open_command_palette()
        elif action == "toggle_sidebar":
            toggle_sidebar()
        elif action == "toggle_top_tabs":
            toggle_top_tabs()
        elif action == "toggle_split":
            toggle_split_view()
        elif action == "new_tab":
            add_tab(_home_url(), switch=True)
        elif action == "close_tab":
            close_tab(_cur_idx())
        elif action == "focus_url":
            url_box.Focus()
            url_box.SelectAll()
        elif action == "prev_tab":
            _cycle_mru_tab(-1)
        elif action == "next_tab":
            _cycle_mru_tab(1)
        elif action == "reload":
            _reload_active()
        elif action == "toggle_bookmark":
            bookmark_active_tab()
        elif action == "force_dark":
            toggle_force_dark_active()
        elif action == "reading_list":
            open_reading_list_dialog()
        elif action == "domain_notes":
            open_domain_notes_dialog()
        elif action == "domain_switcher":
            open_domain_switcher_dialog()
        elif action == "task_manager":
            open_task_manager_dialog()
        elif action == "screenshot":
            capture_screenshot_active()
        elif action == "shortcuts_help":
            open_shortcuts_help_dialog()
        elif action == "bookmark_manager":
            open_bookmark_manager_dialog()
        elif action == "paste_and_go":
            _paste_and_go()
        elif action.startswith("tab_"):
            tl = _cur_tabs()
            if tl:
                want = int(action[4:]) - 1
                switch_tab(len(tl) - 1 if want == 8 else min(want, len(tl) - 1))
        elif action == "back":
            _nav_active(-1)
        elif action == "forward":
            _nav_active(+1)
        elif action == "fullscreen":
            toggle_fullscreen()
        elif action == "escape":
            if find_bar.Visible:
                close_find_bar()
                return True
            if url_suggest.Visible:
                _hide_suggest()
                return True
            core = _active_core()
            if core is not None:
                try:
                    tl_stop = _cur_tabs()
                    if tl_stop and 0 <= _cur_idx() < len(tl_stop):
                        tl_stop[_cur_idx()]["_last_stop_ts"] = time.time()
                    core.Stop()
                except Exception:
                    pass
        else:
            return False
        return True

    def _global_keydown(_s: Any, e: Any) -> None:
        action = match_shortcut(bool(e.Control), bool(e.Shift), bool(e.Alt), str(e.KeyCode))
        if not action:
            return
        if action == "escape":
            if find_bar.Visible:
                e.SuppressKeyPress = True
                close_find_bar()
                return
            if url_suggest.Visible:
                e.SuppressKeyPress = True
                _hide_suggest()
                return
            _dispatch_shortcut_action(action)
            return
        e.SuppressKeyPress = True
        _dispatch_shortcut_action(action)

    form.KeyDown += _global_keydown

    # Intelligent Auto-Sleep Timer (checks every 15s across ALL workspaces!)
    auto_sleep_timer = Timer()
    auto_sleep_timer.Interval = 15_000

    def _on_autosleep_tick(_s: Any, _e: Any) -> None:
        mins = int(host_prefs.get("auto_sleep_minutes", 10))
        if mins <= 0:
            return
        now_ts = time.time()
        local_pref = local_server_url.rstrip("/")
        for wid, tlist in workspace_tabs.items():
            aidx = workspace_active[wid] if wid == current_ws[0] else -1
            due = find_idle_tabs_to_sleep(tlist, aidx, now_ts, mins, protected_urls_prefix=local_pref)
            for idx in due:
                sleep_tab(idx, ws_id=wid)

    auto_sleep_timer.Tick += _on_autosleep_tick
    auto_sleep_timer.Start()

    def _on_restore_go(_s: Any = None, _e: Any = None) -> None:
        restore_bar.Visible = False
        ws_r = str(pending_restore.get("ws_id") or current_ws[0])
        urls_r = list(pending_restore.get("urls") or [])
        act_r = int(pending_restore.get("active") or 0)
        pending_restore["urls"] = []
        if not urls_r:
            return
        if ws_r != current_ws[0]:
            switch_workspace(ws_r)
        base_len = len(workspace_tabs[ws_r])
        for u in urls_r:
            add_sleeping_tab(u, ws_r)
        workspace_active[ws_r] = max(0, min(len(workspace_tabs[ws_r]) - 1, base_len + act_r))
        switch_tab(workspace_active[ws_r])

    def _on_restore_dismiss(_s: Any = None, _e: Any = None) -> None:
        restore_bar.Visible = False
        pending_restore["urls"] = []

    btn_restore_go.Click += _on_restore_go
    btn_restore_dismiss.Click += _on_restore_dismiss

    def _save_all_sessions(clean_exit: bool) -> None:
        local_pref = local_server_url.rstrip("/")
        for wid, tlist in workspace_tabs.items():
            if not tlist or not _ws_persist_allowed(wid):
                continue
            ws_sess = os.path.join(workspace_profile_dir(profile_dir, wid), "session_tabs.json")
            kept_urls, remapped_idx = filter_session_tabs(tlist, local_prefix=local_pref, active_idx=workspace_active[wid])
            save_session_tabs(ws_sess, kept_urls, remapped_idx, local_prefix=local_pref, clean_exit=clean_exit)

    def _on_closing(_s: Any, e: Any) -> None:
        if not session_end_drained[0]:
            all_open_tabs = [t for _tl in workspace_tabs.values() for t in _tl]
            dirty_info = check_host_unsaved_forms_before_close(all_open_tabs)
            if dirty_info.get("should_confirm"):
                n_dirty = int(dirty_info.get("dirty_count") or 1)
                if MessageBox.Show(
                    f"{n_dirty} tab(s) may have unsaved form input. Close XENO-Browser anyway?",
                    "Unsaved Changes (#379)",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning,
                ) != DialogResult.Yes:
                    try:
                        e.Cancel = True
                    except Exception:
                        pass
                    return
        host_closing[0] = True
        if ipc_server_holder[0] is not None:
            try:
                ipc_server_holder[0].stop()
            except Exception:
                pass
            ipc_server_holder[0] = None
        try:
            auto_sleep_timer.Stop()
            auto_sleep_timer.Dispose()
        except Exception:
            pass
        for _tmr_fixed in (_refresh_timer, find_timer, heartbeat_timer):
            try:
                _tmr_fixed.Stop()
                _tmr_fixed.Dispose()
            except Exception:
                pass
        try:
            tab_tooltip.Dispose()
        except Exception:
            pass
        try:
            top_ws_menu.Dispose()
        except Exception:
            pass
        for _tid_d in list(side_tab_widgets.keys()):
            _dispose_tab_widget(side_tab_widgets, sidebar_tabs_panel, _tid_d)
        for _tid_d in list(top_tab_widgets.keys()):
            _dispose_tab_widget(top_tab_widgets, top_tabs_host, _tid_d)
        try:
            if not drop_indicator.IsDisposed:
                drop_indicator.Dispose()
        except Exception:
            pass
        shield_handlers.clear()
        for tmr in list(layout_timers):
            try:
                tmr.Stop()
                tmr.Dispose()
            except Exception:
                pass
        layout_timers.clear()
        for pf in list(pip_forms):
            try:
                if pf is not None and not pf.IsDisposed:
                    pf.Close()
            except Exception:
                pass
        pip_forms.clear()
        swv_c = split_wv_holder.get("wv")
        if swv_c is not None:
            try:
                if not swv_c.IsDisposed:
                    swv_c.Dispose()
            except Exception:
                pass
            split_wv_holder["wv"] = None
        try:
            _save_all_sessions(clean_exit=True)
            try:
                rb = form.RestoreBounds if form.WindowState == FormWindowState.Maximized else form.Bounds
                host_prefs["window_bounds"] = {
                    "x": int(rb.X),
                    "y": int(rb.Y),
                    "width": int(rb.Width),
                    "height": int(rb.Height),
                    "maximized": form.WindowState == FormWindowState.Maximized,
                }
            except Exception:
                pass
            save_host_prefs(profile_dir, host_prefs)
        except Exception:
            pass

    def _on_shown(_s: Any, _e: Any) -> None:
        _apply_dwm_dark_to_hwnd(int(form.Handle.ToInt64()))
        _resize_url_box()
        ws_id = current_ws[0]
        ws_sess = os.path.join(workspace_profile_dir(profile_dir, ws_id), "session_tabs.json")
        saved, saved_active = load_session_state(ws_sess)
        clean_exit = load_session_clean_exit(ws_sess)
        startup_pref = str(daily.get_setting("startup", "restore") if daily is not None else "restore")
        if should_prompt_session_restore(clean_exit, startup_pref, saved):
            add_tab(_home_url(), switch=True, ws_id=ws_id)
            pending_restore["ws_id"] = ws_id
            pending_restore["urls"] = saved
            pending_restore["active"] = saved_active
            reason = "Previous session did not exit cleanly." if not clean_exit else "Restore tabs from your last session?"
            restore_lbl.Text = f"{reason} ({len(saved)} tab(s) available)"
            restore_bar.Visible = True
        elif startup_pref == "restore" and saved:
            for u in saved:
                add_sleeping_tab(u, ws_id)
            workspace_active[ws_id] = max(0, min(len(workspace_tabs[ws_id]) - 1, saved_active))
            switch_tab(workspace_active[ws_id])
        else:
            add_tab(_home_url(), switch=True, ws_id=ws_id)
        if open_url:
            add_tab(open_url, switch=True, ws_id=ws_id)
        if sys.platform == "win32":
            try:
                from xeno_single_instance import SingleInstanceServer

                def _on_ipc_open(incoming_url: str) -> None:
                    def _focus_and_open() -> None:
                        try:
                            if form.WindowState == FormWindowState.Minimized:
                                form.WindowState = FormWindowState.Normal
                            form.BringToFront()
                            form.Activate()
                        except Exception:
                            pass
                        if incoming_url:
                            add_tab(incoming_url, switch=True, ws_id=current_ws[0], adjacent=True)

                    _ui_dispatch_async(form, _focus_and_open)

                ipc_srv = SingleInstanceServer(profile_name, _on_ipc_open)
                if ipc_srv.start():
                    ipc_server_holder[0] = ipc_srv
            except Exception as exc:
                print(f"[xeno-host] single-instance IPC disabled: {exc}", flush=True)
        refresh_workspace_bookmarks()
        refresh_sidebar_tabs()
        _update_star_btn()
        try:
            _save_all_sessions(clean_exit=False)
        except Exception:
            pass
        if cold_start_profiler is not None:
            try:
                cold_start_profiler.mark("shown")
            except Exception:
                pass
        if ui_watchdog is not None:
            try:
                ui_watchdog.start()
                ui_watchdog.beat()
                heartbeat_timer.Start()
            except Exception:
                pass
        # DPI/window settling can happen after Shown: re-run the header layout a couple of times.
        for delay in (150, 600):
            _t = Timer()
            _t.Interval = delay

            def _relayout_tick(_sender: Any, _e: Any, tt: Any = _t) -> None:
                try:
                    tt.Stop()
                    tt.Dispose()
                except Exception:
                    pass
                try:
                    if tt in layout_timers:
                        layout_timers.remove(tt)
                except ValueError:
                    pass
                _resize_url_box()

            _t.Tick += _relayout_tick
            _t.Start()
            layout_timers.append(_t)

    heartbeat_timer = Timer()
    heartbeat_timer.Interval = 150

    def _on_heartbeat_tick(_s: Any = None, _e: Any = None) -> None:
        if ui_watchdog is not None:
            try:
                ui_watchdog.beat()
            except Exception:
                pass

    heartbeat_timer.Tick += _on_heartbeat_tick

    def _on_dpi_changed(_s: Any, e: Any) -> None:
        nonlocal dpi_scale
        try:
            new_dpi = int(getattr(e, "DeviceDpiNew", 0) or getattr(form, "DeviceDpi", 96) or 96)
            metrics = compute_dpi_rescale_metrics(dpi_scale, new_dpi)
            if not metrics["changed"]:
                return
            dpi_scale = float(metrics["new_scale"])
            form.MinimumSize = Size(metrics["min_width"], metrics["min_height"])
            _sync_top_panel_height()
            _resize_url_box()
            refresh_sidebar_tabs()
        except Exception:
            pass

    def _on_session_ending(_s: Any, _e: Any) -> None:
        perform_session_end_drain(
            save_sessions_fn=lambda: _save_all_sessions(clean_exit=True),
            save_prefs_fn=lambda: save_host_prefs(profile_dir, host_prefs),
            burn_registry=burn_registry,
            watchdog=ui_watchdog,
            favicon_pool=preview_favicon_pool,
            logger=json_logger,
            done_flag=session_end_drained,
        )

    _sys_events_cls: Any = None
    try:
        from Microsoft.Win32 import SystemEvents as _SysEvents
        _SysEvents.SessionEnding += _on_session_ending
        _sys_events_cls = _SysEvents
    except Exception:
        pass
    try:
        form.DpiChanged += _on_dpi_changed
    except Exception:
        pass

    def _on_closed(_s: Any, _e: Any) -> None:
        if _sys_events_cls is not None:
            try:
                _sys_events_cls.SessionEnding -= _on_session_ending
            except Exception:
                pass
        if history_sqlite_holder[0] is not None:
            try:
                history_sqlite_holder[0].close()
            except Exception:
                pass
            history_sqlite_holder[0] = None
        perform_session_end_drain(
            watchdog=ui_watchdog,
            favicon_pool=preview_favicon_pool,
            logger=json_logger,
            done_flag=session_end_drained,
        )
        if burn_registry is not None:
            try:
                burn_registry.burn()
            except Exception:
                pass
        _fav_inflight.clear()
        for _bmp_collection in (
            list(_fav_bmp_cache.values()),
            list(_vec_bmp_cache.values()),
            list(_retired_bmps),
            list(icon_keepalive),
        ):
            for _bmp_d in _bmp_collection:
                try:
                    if _bmp_d is not None:
                        _bmp_d.Dispose()
                except Exception:
                    pass
        _fav_bmp_cache.clear()
        _vec_bmp_cache.clear()
        _retired_bmps.clear()
        icon_keepalive.clear()

    form.FormClosing += _on_closing
    form.FormClosed += _on_closed
    form.Shown += _on_shown
    Application.Run(form)
    return True
