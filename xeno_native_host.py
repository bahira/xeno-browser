#!/usr/bin/env python3
r"""
XENO-Browser v6.3 — Unified Native Win32 / WebView2 Power-User Host.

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

import ctypes
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


AUTO_SLEEP_CHOICES: Tuple[int, ...] = (5, 10, 15, 30, 0)  # 0 = Off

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
        dark = ctypes.c_int(1)
        caption_bgr = ctypes.c_int(0x000A0706)  # #06070a
        text_bgr = ctypes.c_int(0x00E6EFF3)     # #f3efe6
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_bgr), ctypes.sizeof(caption_bgr))
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_bgr), ctypes.sizeof(text_bgr))
    except Exception:
        pass


def _normalize_nav_url(raw: str, search_template: str = "") -> str:
    s = (raw or "").strip()
    if not s:
        return "https://www.google.com/"
    if s.startswith(("http://", "https://")):
        return s
    if " " not in s and ("." in s or s.startswith(("localhost", "127.0.0.1"))):
        scheme = "http://" if s.startswith(("localhost", "127.0.0.1")) else "https://"
        return scheme + s
    tpl = search_template if "{q}" in (search_template or "") else "https://www.google.com/search?q={q}"
    return tpl.replace("{q}", urllib.parse.quote_plus(s))


def sanitize_workspace_id(ws_id: str) -> str:
    clean = re.sub(r"[^a-z0-9_-]", "", (ws_id or "perso").strip().lower())
    return clean or "perso"


def workspace_profile_dir(base_profile_dir: str, workspace_id: str) -> str:
    ws = sanitize_workspace_id(workspace_id)
    return os.path.join(base_profile_dir, "workspaces", ws)


def get_workspace_def(workspace_id: str) -> Dict[str, Any]:
    ws = sanitize_workspace_id(workspace_id)
    for item in WORKSPACE_DEFS:
        if item["id"] == ws:
            return item
    return WORKSPACE_DEFS[0]


def load_host_prefs(base_profile_dir: str) -> Dict[str, Any]:
    path = os.path.join(base_profile_dir, "host_prefs.json")
    defaults = {
        "auto_sleep_minutes": 10,
        "sidebar_visible": True,
        "active_workspace": "perso",
        "zoom_by_site": {},
        "window_bounds": {},
    }
    if not os.path.isfile(path):
        return dict(defaults)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        out = dict(defaults)
        if isinstance(data.get("auto_sleep_minutes"), int) and data["auto_sleep_minutes"] >= 0:
            out["auto_sleep_minutes"] = data["auto_sleep_minutes"]
        if isinstance(data.get("sidebar_visible"), bool):
            out["sidebar_visible"] = data["sidebar_visible"]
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
            clean_wb = {}
            for k in ("width", "height"):
                try:
                    v = int(wb.get(k) or 0)
                except (TypeError, ValueError):
                    v = 0
                if v > 0:
                    clean_wb[k] = v
            if wb.get("maximized") is True:
                clean_wb["maximized"] = True
            out["window_bounds"] = clean_wb
        return out
    except Exception:
        return dict(defaults)


def save_host_prefs(base_profile_dir: str, prefs: Dict[str, Any]) -> None:
    os.makedirs(base_profile_dir, exist_ok=True)
    path = os.path.join(base_profile_dir, "host_prefs.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(prefs, fh, indent=2)


def load_workspace_bookmarks(base_profile_dir: str, workspace_id: str) -> List[Dict[str, str]]:
    ws_dir = workspace_profile_dir(base_profile_dir, workspace_id)
    path = os.path.join(ws_dir, "bookmarks.json")
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list) and data:
                return [{"title": str(b.get("title", "")), "url": str(b.get("url", ""))} for b in data if b.get("url")]
        except Exception:
            pass
    return [dict(b) for b in get_workspace_def(workspace_id)["default_bookmarks"]]


def save_workspace_bookmarks(base_profile_dir: str, workspace_id: str, bookmarks: List[Dict[str, str]]) -> None:
    ws_dir = workspace_profile_dir(base_profile_dir, workspace_id)
    os.makedirs(ws_dir, exist_ok=True)
    path = os.path.join(ws_dir, "bookmarks.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(bookmarks[:24], fh, indent=2)


def find_idle_tabs_to_sleep(
    tabs: List[Dict[str, Any]],
    active_idx: int,
    now_ts: float,
    idle_minutes: int,
    protected_urls_prefix: str = "",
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
    {"kind": "cmd", "id": "open_history", "label": "🕘 History (Ctrl+H)", "keywords": "history visited"},
    {"kind": "cmd", "id": "open_downloads", "label": "⬇ Downloads (Ctrl+J)", "keywords": "downloads files"},
    {"kind": "cmd", "id": "private_tab", "label": "🕶 New Private Tab (Ctrl+Shift+N)", "keywords": "private incognito inprivate"},
    {"kind": "cmd", "id": "reopen_tab", "label": "↩ Reopen Closed Tab (Ctrl+Shift+T)", "keywords": "reopen undo close tab"},
    {"kind": "cmd", "id": "check_updates", "label": "⬆ Check for Updates", "keywords": "update upgrade release version"},
    {"kind": "cmd", "id": "toggle_fullscreen", "label": "⛶ Toggle Fullscreen (F11)", "keywords": "fullscreen f11 immersive"},
]


def build_command_palette_results(
    query: str,
    workspace_tabs: Dict[str, List[Dict[str, Any]]],
    history_hits: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Merge matching tabs across all workspaces, XPv4 semantic history, and quick commands."""
    q = (query or "").strip().lower()
    out: List[Dict[str, Any]] = []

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
        t = str(h.get("title") or u)
        score = float(h.get("score", 0.0))
        out.append({
            "kind": "history",
            "url": u,
            "label": f"⚡ XPv4 ({score:.2f}) {t[:42]} — {u[:44]}",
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


def save_session_tabs(path: str, urls: List[str], active_idx: int, local_prefix: str = "") -> None:
    cleaned = [u for u in urls if u and (not local_prefix or not u.startswith(local_prefix))]
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"urls": cleaned[:24], "active": max(0, active_idx)}, fh, indent=2)


def load_session_state(path: str) -> Tuple[List[str], int]:
    if not os.path.isfile(path):
        return [], 0
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        urls = [str(u) for u in (data.get("urls") or []) if isinstance(u, str) and u.startswith(("http://", "https://"))][:24]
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


def load_session_tabs(path: str) -> List[str]:
    return load_session_state(path)[0]


def run_unified_win32_host(local_server_url: str, profile_dir: str, profile_name: str = "default", open_url: str = "") -> bool:
    """Launch the unified multi-workspace native Win32 + WebView2 host on a dedicated .NET STA thread."""
    if sys.platform != "win32":
        return False
    dpi_mode = enable_hidpi_awareness()
    print(f"[xeno-host] HiDPI mode = {dpi_mode}", flush=True)
    try:
        import clr  # type: ignore
        import webview  # type: ignore

        libdir = os.path.join(os.path.dirname(webview.__file__), "lib")
        core_dll = os.path.join(libdir, "Microsoft.Web.WebView2.Core.dll")
        wf_dll = os.path.join(libdir, "Microsoft.Web.WebView2.WinForms.dll")
        if not (os.path.isfile(core_dll) and os.path.isfile(wf_dll)):
            return False

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        clr.AddReference(core_dll)
        clr.AddReference(wf_dll)
        import System  # type: ignore
    except Exception as exc:
        print(f"[xeno-host v6.3] Native WinForms/WebView2 host unavailable ({exc})", flush=True)
        return False

    result = [False]

    def _sta_entry() -> None:
        try:
            result[0] = _run_unified_win32_host_sta(local_server_url, profile_dir, profile_name, open_url)
        except Exception as exc:
            print(f"[xeno-host v6.3] STA host crashed: {exc}", flush=True)

    # WebView2 CoreWebView2Environment.CreateAsync REQUIRES an STA COM apartment (prevents RPC_E_CHANGED_MODE).
    sta = System.Threading.Thread(System.Threading.ThreadStart(_sta_entry))
    sta.SetApartmentState(System.Threading.ApartmentState.STA)
    sta.Start()
    sta.Join()
    return result[0]


def _run_unified_win32_host_sta(local_server_url: str, profile_dir: str, profile_name: str = "default", open_url: str = "") -> bool:
    """Runs inside a dedicated .NET STA thread."""
    try:
        import System  # type: ignore
        from System.Drawing import Bitmap, Color, ContentAlignment, Font, FontStyle, Icon, Size  # type: ignore
        from System.IO import MemoryStream  # type: ignore
        from System.Windows.Forms import (  # type: ignore
            Application,
            AutoScaleMode,
            BorderStyle,
            Button,
            CheckBox,
            Clipboard,
            ContextMenuStrip,
            DialogResult,
            DockStyle,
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
            MessageBoxIcon,
            Orientation,
            Padding,
            Panel,
            PictureBox,
            PictureBoxSizeMode,
            SendKeys,
            SplitContainer,
            TextBox,
            TextImageRelation,
            Timer,
            ToolStripMenuItem,
            ToolStripSeparator,
        )
        from Microsoft.Web.WebView2.Core import (  # type: ignore
            CoreWebView2ContextMenuItemKind,
            CoreWebView2Environment,
            CoreWebView2EnvironmentOptions,
            CoreWebView2WebResourceContext,
        )
        from Microsoft.Web.WebView2.WinForms import WebView2  # type: ignore
    except Exception as exc:
        print(f"[xeno-host v6.3] STA import failed ({exc})", flush=True)
        return False

    os.makedirs(profile_dir, exist_ok=True)
    host_prefs = load_host_prefs(profile_dir)
    try:
        from xeno_daily_driver import DailyDriverStore
        daily: Any = DailyDriverStore(profile_dir)
    except Exception as exc:
        daily = None
        print(f"[xeno-host] daily-driver store disabled: {exc}", flush=True)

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
        sys_dpi = int(ctypes.windll.user32.GetDpiForSystem())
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

    form.Text = f"XENO-Browser v6.7 — PDF/GSUB Shields · H.264 CNN · Full Context Menus · HiDPI · C99 Shield · Arc Workspaces [{profile_name}]"
    form.Size = Size(px(1440), px(900))
    form.MinimumSize = Size(px(900), px(580))
    try:
        _wb = host_prefs.get("window_bounds") or {}
        _ww, _wh = int(_wb.get("width") or 0), int(_wb.get("height") or 0)
        if _ww >= px(900) and _wh >= px(580):
            form.Size = Size(_ww, _wh)
        if _wb.get("maximized"):
            form.WindowState = FormWindowState.Maximized
    except Exception:
        pass
    form.BackColor = c_bg
    form.ForeColor = c_text
    form.KeyPreview = True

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
    _bmp_cache: Dict[str, Any] = {}

    def _png_to_bmp(png_bytes: Optional[bytes]) -> Any:
        if not png_bytes:
            return None
        try:
            ms = MemoryStream(png_bytes)
            return Bitmap(ms)
        except Exception:
            return None

    def _vec_bmp(name: str, rgb: Tuple[int, int, int] = COLOR_TEXT, sz: int = 16) -> Any:
        key = f"vec:{name}:{rgb}:{sz}"
        if key in _bmp_cache:
            return _bmp_cache[key]
        bmp = _png_to_bmp(render_vector_icon_png(name, size=px(sz), color=rgb))
        if bmp is not None:
            _bmp_cache[key] = bmp
        return bmp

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
        b.BackColor = bg or c_btn
        b.ForeColor = fg or c_text
        b.Font = font or f_ui
        b.UseCompatibleTextRendering = False
        b.AutoEllipsis = True
        b.Margin = Padding(px(2), px(3), px(2), px(3))
        if icon is not None:
            b.Image = icon
            if text:
                b.ImageAlign = ContentAlignment.MiddleLeft
                b.TextImageRelation = TextImageRelation.ImageBeforeText
                b.TextAlign = align or ContentAlignment.MiddleLeft
                b.Padding = Padding(px(5), 0, px(3), 0)
            else:
                b.ImageAlign = ContentAlignment.MiddleCenter
                b.Padding = Padding(0, 0, 0, 0)
        elif align is not None:
            b.TextAlign = align
        return b

    # --- Top Bar (Nav + Bookmarks + 2px Progress) ---
    top_panel = Panel()
    top_panel.Dock = DockStyle.Top
    top_panel.Height = px(84)
    top_panel.BackColor = c_bar

    nav_bar = FlowLayoutPanel()
    nav_bar.Dock = DockStyle.Top
    nav_bar.Height = px(44)
    nav_bar.BackColor = c_bar
    nav_bar.FlowDirection = FlowDirection.LeftToRight
    nav_bar.WrapContents = False
    nav_bar.Padding = Padding(px(6), px(4), px(6), px(2))

    bm_strip = FlowLayoutPanel()
    bm_strip.Dock = DockStyle.Top
    bm_strip.Height = px(38)
    bm_strip.BackColor = c_side
    bm_strip.FlowDirection = FlowDirection.LeftToRight
    bm_strip.WrapContents = False
    bm_strip.Padding = Padding(px(8), px(3), px(8), px(3))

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

    url_box = TextBox()
    url_box.Width = px(520)
    url_box.Height = px(30)
    url_box.BackColor = c_bg
    url_box.ForeColor = c_text
    url_box.BorderStyle = BorderStyle.FixedSingle
    url_box.Font = f_mono
    url_box.Margin = Padding(px(2), px(6), px(4), px(3))

    btn_star = make_btn("", 32, fg=c_brass, height=32, icon=_vec_bmp("star", COLOR_BRASS, 14))
    btn_go = make_btn("GO", 42, fg=c_brass, height=32)
    btn_cmdk = make_btn(" K", 48, fg=c_brass, height=32, icon=_vec_bmp("cmdk", COLOR_BRASS, 13))
    btn_shield = make_btn(" 0", 58, fg=c_emerald, height=32, icon=_vec_bmp("shield", COLOR_EMERALD, 14))
    btn_split = make_btn(" Split", 68, fg=c_cyan, height=32, icon=_vec_bmp("split", COLOR_CYAN, 14))
    btn_pip = make_btn(" PiP", 62, fg=c_emerald, height=32, icon=_vec_bmp("pip", COLOR_EMERALD, 14))
    btn_extract = make_btn(" XL", 56, fg=c_cyan, height=32, icon=_vec_bmp("bolt", COLOR_CYAN, 14))
    btn_sleep = make_btn("", 34, fg=c_muted, height=32, icon=_vec_bmp("sleep", COLOR_MUTED, 14))
    btn_hub = make_btn(" Hub", 62, fg=c_brass, height=32, icon=_vec_bmp("hub", COLOR_BRASS, 14))
    btn_jingle = make_btn("", 32, fg=c_brass, height=32, icon=_vec_bmp("music", COLOR_BRASS, 14))

    for ctrl in (
        btn_sidebar, btn_back, btn_fwd, btn_reload, lock_pic,
        url_box, btn_star, btn_go, btn_cmdk, btn_shield, btn_split, btn_pip,
        btn_extract, btn_sleep, btn_hub, btn_jingle,
    ):
        nav_bar.Controls.Add(ctrl)

    top_panel.Controls.Add(load_bar)
    top_panel.Controls.Add(bm_strip)
    top_panel.Controls.Add(nav_bar)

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
    split_container.SplitterWidth = 4
    split_container.Panel1.BackColor = c_bg
    split_container.Panel2.BackColor = c_bg
    split_container.Panel2Collapsed = True

    primary_host = Panel()
    primary_host.Dock = DockStyle.Fill
    primary_host.BackColor = c_bg
    split_container.Panel1.Controls.Add(primary_host)

    # Secondary Split-View Chrome + WebView2 container
    split_top = FlowLayoutPanel()
    split_top.Dock = DockStyle.Top
    split_top.Height = 32
    split_top.BackColor = c_bar
    split_top.FlowDirection = FlowDirection.LeftToRight
    split_top.WrapContents = False
    split_top.Padding = Padding(4, 2, 4, 2)

    split_url_box = TextBox()
    split_url_box.Width = 320
    split_url_box.Height = 24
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
    form.Controls.Add(top_panel)

    # --- Runtime State ---
    env_cache: Dict[str, Any] = {}
    env_waiters: Dict[str, List[Any]] = {}
    workspace_tabs: Dict[str, List[Dict[str, Any]]] = {w["id"]: [] for w in WORKSPACE_DEFS}
    workspace_active: Dict[str, int] = {w["id"]: 0 for w in WORKSPACE_DEFS}
    current_ws = [host_prefs.get("active_workspace", "perso")]
    if current_ws[0] not in workspace_tabs:
        current_ws[0] = "perso"

    is_fullscreen = [False]
    manual_fs = [False]
    element_fs = [False]
    bm_visible = [True]
    split_open = [False]
    shield_enabled = [True]
    shield_blocked = [0]
    split_wv_holder: Dict[str, Any] = {"wv": None, "ws": None}
    pip_forms: List[Any] = []
    ws_buttons: Dict[str, Any] = {}
    closed_tabs: List[Dict[str, Any]] = []

    def _cur_tabs() -> List[Dict[str, Any]]:
        return workspace_tabs[current_ws[0]]

    def _cur_idx() -> int:
        return workspace_active[current_ws[0]]

    def _set_cur_idx(val: int) -> None:
        workspace_active[current_ws[0]] = val

    def _ws_accent_color(ws_id: str) -> Any:
        r, g, b = get_workspace_def(ws_id)["accent_rgb"]
        return Color.FromArgb(r, g, b)

    def _update_lock(u: str) -> None:
        if (u or "").startswith("https://"):
            lock_pic.Image = _vec_bmp("lock", COLOR_EMERALD, 15)
        elif (u or "").startswith("http://127.0.0.1"):
            lock_pic.Image = _vec_bmp("bolt", COLOR_BRASS, 15)
        else:
            lock_pic.Image = _vec_bmp("warn", COLOR_AMBER, 15)

    def _resize_url_box(_s: Any = None, _e: Any = None) -> None:
        url_box.Width = max(px(180), form.ClientSize.Width - px(745))
        if not split_container.Panel2Collapsed:
            split_url_box.Width = max(px(140), split_container.Panel2.Width - px(104))

    zoom_map: Dict[str, float] = host_prefs.setdefault("zoom_by_site", {})

    def _site_origin(u: str) -> str:
        p = urllib.parse.urlparse(u or "")
        return f"{p.scheme}://{p.netloc}".lower() if p.scheme and p.netloc else ""

    def _zoom_for(u: str) -> float:
        try:
            return max(0.25, min(5.0, float(zoom_map.get(_site_origin(u), 1.0))))
        except Exception:
            return 1.0

    def _apply_site_zoom(wv: Any, u: str) -> None:
        try:
            if wv is not None and not wv.IsDisposed:
                wv.ZoomFactor = _zoom_for(u)
        except Exception:
            pass

    def _zoom_active(delta: float) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        t = tlist[_cur_idx()]
        origin = _site_origin(str(t.get("url") or ""))
        if not origin:
            return
        z = 1.0 if delta == 0 else max(0.25, min(5.0, _zoom_for(t["url"]) + delta))
        if abs(z - 1.0) < 1e-6:
            zoom_map.pop(origin, None)
        else:
            zoom_map[origin] = round(z, 2)
        host_prefs["zoom_by_site"] = zoom_map
        save_host_prefs(profile_dir, host_prefs)
        _apply_site_zoom(t.get("wv"), t["url"])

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
                    wv.CoreWebView2.ShowPrintUI()
        except Exception as exc:
            print(f"[xeno-host] print error: {exc}", flush=True)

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
                    try:
                        from xeno_updater import apply_self_update
                        res = apply_self_update()
                        msg = "Update installed. XENO will restart." if res.get("updated") else str(res.get("reason") or res)
                    except Exception as exc:
                        msg = f"Update failed: {exc}"

                    def _show() -> None:
                        MessageBox.Show(msg, "XENO Update", MessageBoxButtons.OK, MessageBoxIcon.Information)

                    try:
                        form.BeginInvoke(System.Action(_show))
                    except Exception:
                        pass

                threading.Thread(target=_apply, daemon=True).start()

            try:
                form.BeginInvoke(System.Action(_ui))
            except Exception:
                pass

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

    def _attach_network_shield(core: Any, env: Any) -> None:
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
                    if should_block_webview_request(uri):
                        args.Response = env.CreateWebResourceResponse(None, 403, "Blocked by XENO Shield", "")
                        shield_blocked[0] += 1
                        if shield_blocked[0] <= 20 or shield_blocked[0] % 5 == 0:
                            if not form.IsDisposed:
                                form.BeginInvoke(System.Action(_update_shield_btn))
                except Exception as exc:
                    print(f"[xeno-host] shield req error: {exc}", flush=True)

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

    def _attach_webview_context_menu(core: Any, env: Any, ws_id: str) -> None:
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
                            m_tab.CustomItemSelected += (lambda u: (lambda _s2, _e2: add_tab(u, switch=True, ws_id=ws_id)))(link_uri)
                            items.Add(m_tab)

                            m_sp = env.CreateContextMenuItem("◫ Ouvrir le lien dans Split-View", None, CoreWebView2ContextMenuItemKind.Command)
                            def _open_link_split(u: str) -> None:
                                split_url_box.Text = u
                                if not split_open[0]:
                                    toggle_split_view()
                                else:
                                    _ensure_split_webview(u)
                            m_sp.CustomItemSelected += (lambda u: (lambda _s2, _e2: _open_link_split(u)))(link_uri)
                            items.Add(m_sp)

                    m_xl = env.CreateContextMenuItem("⚡ Extraire la page vers XL+XVM Reader", None, CoreWebView2ContextMenuItemKind.Command)
                    m_xl.CustomItemSelected += lambda _s2, _e2: extract_live_dom_to_xeno()
                    items.Add(m_xl)

                    m_pip = env.CreateContextMenuItem("📺 Détacher en PiP flottant (Always-on-Top)", None, CoreWebView2ContextMenuItemKind.Command)
                    m_pip.CustomItemSelected += lambda _s2, _e2: open_floating_pip()
                    items.Add(m_pip)

                    m_slp = env.CreateContextMenuItem("💤 Mettre cet onglet en veille (XVM mmap)", None, CoreWebView2ContextMenuItemKind.Command)
                    m_slp.CustomItemSelected += lambda _s2, _e2: sleep_active_tab()
                    items.Add(m_slp)

                    m_bm = env.CreateContextMenuItem("★ Ajouter aux favoris du Workspace", None, CoreWebView2ContextMenuItemKind.Command)
                    m_bm.CustomItemSelected += lambda _s2, _e2: bookmark_active_tab()
                    items.Add(m_bm)
                except Exception as exc:
                    print(f"[xeno-host] context menu error: {exc}", flush=True)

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

    def _get_cached_fav_bmp(url: str, favicon_uri: str = "") -> Any:
        host = FaviconStore._host_key(url)
        key = f"fav:{host}"
        if key in _bmp_cache:
            return _bmp_cache[key]
        return _vec_bmp("xeno_logo", COLOR_BRASS, 15)

    def _fetch_favicon_async(url: str, favicon_uri: str = "", on_loaded: Any = None) -> None:
        host = FaviconStore._host_key(url)
        key = f"fav:{host}"
        if key in _bmp_cache:
            if on_loaded:
                on_loaded(_bmp_cache[key])
            return

        def _worker() -> None:
            png = fav_store.get_favicon_png(url, favicon_uri=favicon_uri, size=px(16))
            if not png:
                return

            def _apply() -> None:
                bmp = _png_to_bmp(png)
                if bmp is not None:
                    _bmp_cache[key] = bmp
                    if on_loaded:
                        try:
                            on_loaded(bmp)
                        except Exception:
                            pass

            if not form.IsDisposed:
                form.BeginInvoke(System.Action(_apply))

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_workspace_bookmarks() -> None:
        ws_id = current_ws[0]
        accent = _ws_accent_color(ws_id)
        bms = load_workspace_bookmarks(profile_dir, ws_id)
        bm_strip.Controls.Clear()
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
                icon=_get_cached_fav_bmp(u),
            )
            bb.Click += (lambda target: (lambda _s, _e: navigate_active(target)))(u)

            def _remove_bm(target_url: str, wid_b: str = ws_id) -> None:
                cur_bms = load_workspace_bookmarks(profile_dir, wid_b)
                new_bms = [item for item in cur_bms if item.get("url") != target_url]
                save_workspace_bookmarks(profile_dir, wid_b, new_bms)
                refresh_workspace_bookmarks()

            def _open_bm_split(target_url: str) -> None:
                split_url_box.Text = target_url
                if not split_open[0]:
                    toggle_split_view()
                else:
                    _ensure_split_webview(target_url)

            bb.ContextMenuStrip = make_dark_menu([
                ("Ouvrir dans un nouvel onglet", (lambda target: lambda: add_tab(target, switch=True))(u)),
                ("Ouvrir dans Split-View", (lambda target: lambda: _open_bm_split(target))(u)),
                ("Copier l'URL", (lambda target: lambda: _copy_text(target))(u)),
                None,
                ("Supprimer ce favori", (lambda target: lambda: _remove_bm(target))(u)),
            ])
            bm_strip.Controls.Add(bb)
            _fetch_favicon_async(u, on_loaded=(lambda btn: (lambda bmp: setattr(btn, "Image", bmp) if not btn.IsDisposed else None))(bb))

    def refresh_sidebar_tabs() -> None:
        ws_id = current_ws[0]
        accent = _ws_accent_color(ws_id)
        ws_def = get_workspace_def(ws_id)
        ws_header.Text = f"{ws_def['id'].upper()}  ·  {len(_cur_tabs())} ONGLETS"
        ws_header.ForeColor = accent

        for wid, wbtn in ws_buttons.items():
            is_sel = (wid == ws_id)
            wbtn.BackColor = c_active if is_sel else c_btn
            wbtn.ForeColor = _ws_accent_color(wid) if is_sel else c_muted

        sidebar_tabs_panel.Controls.Clear()
        tlist = _cur_tabs()
        aidx = _cur_idx()
        for idx, t in enumerate(tlist):
            is_cur = (idx == aidx)
            lbl = (" 🕶 " if t.get("private") else " ") + (t["title"] or t["url"] or "Tab")[:20]
            if len(tlist) > 1:
                lbl += "  ×"
            tab_icon = _vec_bmp("sleep", COLOR_MUTED, 15) if t.get("sleeping") else _get_cached_fav_bmp(t["url"], t.get("favicon_uri", ""))
            tb = make_btn(
                lbl,
                234,
                fg=accent if is_cur else c_muted,
                bg=c_active if is_cur else c_btn,
                height=34,
                font=f_ui if is_cur else f_small,
                align=ContentAlignment.MiddleLeft,
                icon=tab_icon,
            )

            def _make_click(i: int):
                def _on_click(sender: Any, _ev: Any) -> None:
                    if len(_cur_tabs()) > 1 and sender.PointToClient(Form.MousePosition).X > sender.Width - px(26):
                        close_tab(i)
                    else:
                        switch_tab(i)
                return _on_click

            tb.Click += _make_click(idx)

            def _reload_tab_i(i: int) -> None:
                tl = _cur_tabs()
                if 0 <= i < len(tl) and tl[i]["wv"] is not None:
                    tl[i]["wv"].Reload()

            def _dup_tab_i(i: int) -> None:
                tl = _cur_tabs()
                if 0 <= i < len(tl):
                    add_tab(tl[i]["url"], switch=True)

            def _pin_tab_i(i: int) -> None:
                tl = _cur_tabs()
                if 0 <= i < len(tl):
                    tl[i]["pinned"] = not bool(tl[i].get("pinned"))
                    refresh_sidebar_tabs()

            def _split_tab_i(i: int) -> None:
                tl = _cur_tabs()
                if 0 <= i < len(tl):
                    split_url_box.Text = tl[i]["url"]
                    if not split_open[0]:
                        toggle_split_view()
                    else:
                        _ensure_split_webview(tl[i]["url"])

            tb.ContextMenuStrip = make_dark_menu([
                ("Recharger l'onglet", (lambda i: lambda: _reload_tab_i(i))(idx)),
                ("Dupliquer l'onglet", (lambda i: lambda: _dup_tab_i(i))(idx)),
                ("Ouvrir dans Split-View", (lambda i: lambda: _split_tab_i(i))(idx)),
                ("Désépingler" if t.get("pinned") else "Épingler (protéger d'Auto-Sleep)", (lambda i: lambda: _pin_tab_i(i))(idx)),
                ("Mettre en veille (XVM mmap)", (lambda i: lambda: sleep_tab(i, current_ws[0]))(idx)),
                ("Copier l'URL", (lambda u_t: lambda: _copy_text(u_t))(t["url"])),
                None,
                ("Fermer l'onglet", (lambda i: lambda: close_tab(i))(idx)),
            ])
            sidebar_tabs_panel.Controls.Add(tb)
            if not t.get("sleeping"):
                _fetch_favicon_async(
                    t["url"],
                    favicon_uri=t.get("favicon_uri", ""),
                    on_loaded=(lambda btn: (lambda bmp: setattr(btn, "Image", bmp) if not btn.IsDisposed else None))(tb),
                )
        _update_autosleep_label()

    def _get_or_create_env(ws_id: str, on_ready: Any) -> None:
        """Create ONE CoreWebView2Environment per workspace and ALWAYS invoke on_ready on the UI STA thread."""
        if ws_id in env_cache and env_cache[ws_id] is not None:
            if form.InvokeRequired:
                form.BeginInvoke(System.Action(lambda: on_ready(env_cache[ws_id])))
            else:
                on_ready(env_cache[ws_id])
            return

        if ws_id in env_waiters:
            env_waiters[ws_id].append(on_ready)
            return

        env_waiters[ws_id] = [on_ready]
        ws_dir = workspace_profile_dir(profile_dir, ws_id)
        os.makedirs(ws_dir, exist_ok=True)
        # Set GPU/WebGL perf flags via native WebView2 env var (avoids pythonnet COM ICoreWebView2EnvironmentOptions cast bug)
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = WEBVIEW2_GPU_PERF_ARGS
        env_task = CoreWebView2Environment.CreateAsync(None, ws_dir, None)

        def _after_env(t_env: Any) -> None:
            try:
                if t_env.IsFaulted:
                    print(f"[xeno-host] CreateAsync faulted for {ws_id}: {t_env.Exception}", flush=True)
                    env_waiters.pop(ws_id, None)
                    return
                env = t_env.Result
                env_cache[ws_id] = env

                def _dispatch_on_ui() -> None:
                    cbs = env_waiters.pop(ws_id, [])
                    for cb in cbs:
                        try:
                            cb(env)
                        except Exception as cb_exc:
                            print(f"[xeno-host] env callback error ({ws_id}): {cb_exc}", flush=True)

                if not form.IsDisposed:
                    form.BeginInvoke(System.Action(_dispatch_on_ui))
            except Exception as exc:
                print(f"[xeno-host] _after_env error ({ws_id}): {exc}", flush=True)
                env_waiters.pop(ws_id, None)

        env_task.ContinueWith(System.Action[System.Threading.Tasks.Task[CoreWebView2Environment]](_after_env))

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
                            core.Settings.IsPasswordAutosaveEnabled = pw_auto
                            core.Settings.IsGeneralAutofillEnabled = True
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
                            from Microsoft.Web.WebView2.Core import CoreWebView2PreferredColorScheme  # type: ignore
                            core.Profile.PreferredColorScheme = CoreWebView2PreferredColorScheme.Dark
                        except Exception:
                            pass

                        def _on_start(_s: Any, _e: Any) -> None:
                            load_bar.BackColor = _ws_accent_color(current_ws[0])

                        indexed_urls: Dict[str, float] = {}

                        def _on_done(_s: Any, e: Any) -> None:
                            load_bar.BackColor = c_bar
                            try:
                                ok = bool(e.IsSuccess)
                                u_now = str(core.Source or tab["url"])
                                _apply_site_zoom(wv, u_now)
                                print(f"[xeno-host] NAV {'OK' if ok else 'ERR'} ({ws_id}): {u_now}", flush=True)
                                if (
                                    ok
                                    and daily is not None
                                    and not tab.get("private")
                                    and u_now.startswith(("http://", "https://"))
                                    and not u_now.startswith(local_server_url.rstrip("/"))
                                ):
                                    hist_title = str(core.DocumentTitle or tab["title"] or "")
                                    threading.Thread(
                                        target=lambda u=u_now, t=hist_title: daily.record_visit(u, t),
                                        daemon=True,
                                    ).start()
                                # Silent background XPv4 semantic auto-indexing for Ctrl+K!
                                now_t = time.time()
                                if (
                                    ok
                                    and u_now.startswith(("http://", "https://"))
                                    and not u_now.startswith(local_server_url.rstrip("/"))
                                    and (now_t - indexed_urls.get(u_now, 0.0)) > 120.0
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
                                                    headers={"Content-Type": "application/json"},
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
                            tab["url"] = u
                            tab["last_active_ts"] = time.time()
                            if current_ws[0] == ws_id and _cur_tabs() and _cur_idx() < len(_cur_tabs()) and _cur_tabs()[_cur_idx()] is tab:
                                url_box.Text = u
                                _update_lock(u)

                        def _on_title(_s: Any, _e: Any) -> None:
                            new_t = str(core.DocumentTitle or tab["url"])
                            if new_t != tab["title"]:
                                tab["title"] = new_t
                                if current_ws[0] == ws_id:
                                    refresh_sidebar_tabs()

                        def _on_new_win(_s: Any, e: Any) -> None:
                            try:
                                uri = str(e.Uri or "")
                                if uri:
                                    e.Handled = True
                                    add_tab(uri, switch=True, ws_id=ws_id)
                            except Exception:
                                pass

                        def _on_favicon(_s: Any, _e: Any) -> None:
                            try:
                                furi = str(core.FaviconUri or "")
                                if furi:
                                    tab["favicon_uri"] = furi
                                    _fetch_favicon_async(
                                        tab["url"],
                                        favicon_uri=furi,
                                        on_loaded=lambda _bmp: refresh_sidebar_tabs() if current_ws[0] == ws_id else None,
                                    )
                            except Exception:
                                pass

                        def _on_failed(_s: Any, e: Any) -> None:
                            try:
                                print(
                                    f"[xeno-host] PROCESS FAILED ({ws_id}): kind={e.ProcessFailedKind} reason={e.Reason} exit={e.ExitCode}",
                                    flush=True,
                                )
                            except Exception:
                                pass

                            def _recover() -> None:
                                try:
                                    if not wv.IsDisposed:
                                        wv.Reload()
                                        return
                                except Exception:
                                    pass
                                try:
                                    add_tab(tab["url"], switch=True, ws_id=ws_id)
                                except Exception:
                                    pass

                            try:
                                form.BeginInvoke(System.Action(_recover))
                            except Exception:
                                pass

                        def _on_perm(_s: Any, args: Any) -> None:
                            try:
                                if daily is None:
                                    return
                                origin = str(args.Uri or "")
                                kind = str(args.PermissionKind or "").lower()
                                decision = daily.permission_for(origin, kind)
                                if decision not in ("allow", "block"):
                                    return
                                from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState  # type: ignore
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
                                if daily is None:
                                    return
                                op = args.DownloadOperation
                                if op is None:
                                    return
                                path_holder = [str(args.ResultFilePath or "")]

                                def _record() -> None:
                                    try:
                                        daily.record_download(
                                            str(op.Uri or ""),
                                            str(args.ResultFilePath or path_holder[0]),
                                            str(op.State),
                                            int(op.TotalBytesToReceive),
                                            int(op.BytesReceived),
                                        )
                                    except Exception:
                                        pass

                                _record()

                                def _on_state(_s2: Any, _e2: Any) -> None:
                                    path_holder[0] = str(args.ResultFilePath or path_holder[0])
                                    _record()

                                op.StateChanged += _on_state
                                tab.setdefault("_dl_handlers", []).append(_on_state)
                            except Exception:
                                pass

                        def _on_fs_element(_s: Any, _e: Any) -> None:
                            try:
                                on = bool(core.ContainsFullScreenElement)
                            except Exception:
                                on = False
                            element_fs[0] = on

                            def _apply_fs() -> None:
                                _set_fullscreen(manual_fs[0] or element_fs[0])

                            try:
                                form.BeginInvoke(System.Action(_apply_fs))
                            except Exception:
                                pass

                        # Keep strong Python references so GC never collects event handlers
                        tab["_handlers"] = (
                            _on_start, _on_done, _on_nav, _on_title, _on_new_win, _on_favicon, _on_failed, _on_perm, _on_download, _on_fs_element,
                        )
                        core.NavigationStarting += _on_start
                        core.NavigationCompleted += _on_done
                        core.SourceChanged += _on_nav
                        core.DocumentTitleChanged += _on_title
                        core.NewWindowRequested += _on_new_win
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
                            core.FaviconChanged += _on_favicon
                        except Exception:
                            pass
                        _attach_network_shield(core, env)
                        _attach_webview_context_menu(core, env, ws_id)
                        core.Navigate(initial_url)
                    except Exception as exc:
                        print(f"[xeno-host] _ui_ready error ({initial_url}): {exc}", flush=True)

                if not form.IsDisposed:
                    form.BeginInvoke(System.Action(_ui_ready))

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
        if core is not None:
            try:
                cur_url = str(core.Source or tab["url"])
                cur_title = str(core.DocumentTitle or cur_url)
                tk = core.ExecuteScriptAsync("document.documentElement.outerHTML")

                def _save(task_res: Any) -> None:
                    try:
                        html = json.loads(str(task_res.Result or '""'))
                        if isinstance(html, str) and html:
                            req = urllib.request.Request(
                                local_server_url.rstrip("/") + "/api/ingest-dom",
                                data=json.dumps({"url": cur_url, "title": cur_title, "html": html[:2_000_000]}).encode("utf-8"),
                                headers={"Content-Type": "application/json"},
                                method="POST",
                            )
                            urllib.request.urlopen(req, timeout=5.0).read()
                    except Exception:
                        pass

                tk.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_save))
            except Exception:
                pass
        try:
            primary_host.Controls.Remove(tab["wv"])
            tab["wv"].Dispose()
        except Exception:
            pass
        tab["wv"] = None
        tab["sleeping"] = True
        refresh_sidebar_tabs()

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
        if cur.get("sleeping"):
            wake_tab(cur, current_ws[0])
        _hide_all_primary_webviews()
        if cur["wv"] is not None:
            cur["wv"].Visible = True
            _apply_site_zoom(cur["wv"], cur["url"])
        url_box.Text = cur["url"]
        _update_lock(cur["url"])
        refresh_sidebar_tabs()

    def close_tab(idx: int) -> None:
        tlist = _cur_tabs()
        if len(tlist) <= 1:
            return
        t = tlist.pop(idx)
        closed_tabs.append({"url": str(t.get("url") or ""), "ws_id": current_ws[0], "private": bool(t.get("private"))})
        del closed_tabs[:-25]
        try:
            if t["wv"] is not None:
                primary_host.Controls.Remove(t["wv"])
                t["wv"].Dispose()
        except Exception:
            pass
        if _cur_idx() >= len(tlist):
            _set_cur_idx(len(tlist) - 1)
        switch_tab(_cur_idx())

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

    def add_tab(url: str, switch: bool = True, ws_id: Optional[str] = None, private: bool = False) -> None:
        target_ws = ws_id or current_ws[0]
        wv = WebView2()
        wv.Dock = DockStyle.Fill
        wv.DefaultBackgroundColor = c_bg
        wv.Visible = False
        primary_host.Controls.Add(wv)
        tab = {
            "wv": wv,
            "url": url,
            "title": urllib.parse.urlparse(url).hostname or "XENO",
            "sleeping": False,
            "pinned": False,
            "private": private,
            "last_active_ts": time.time(),
        }
        workspace_tabs[target_ws].append(tab)
        if target_ws == current_ws[0]:
            if switch:
                switch_tab(len(workspace_tabs[target_ws]) - 1)
            else:
                refresh_sidebar_tabs()
        _init_tab_webview(tab, url, target_ws)

    def add_sleeping_tab(url: str, ws_id: str) -> None:
        workspace_tabs[ws_id].append({
            "wv": None,
            "url": url,
            "title": urllib.parse.urlparse(url).hostname or "XENO",
            "sleeping": True,
            "pinned": False,
            "private": False,
            "last_active_ts": time.time(),
        })

    def switch_workspace(ws_id: str) -> None:
        ws_id = sanitize_workspace_id(ws_id)
        if ws_id not in workspace_tabs:
            return
        current_ws[0] = ws_id
        host_prefs["active_workspace"] = ws_id
        save_host_prefs(profile_dir, host_prefs)

        if not workspace_tabs[ws_id]:
            ws_session = os.path.join(workspace_profile_dir(profile_dir, ws_id), "session_tabs.json")
            saved, saved_active = load_session_state(ws_session)
            if saved:
                for u in saved[:8]:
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
        u = _normalize_nav_url(raw, str(daily.get_setting("search_engine") or "") if daily is not None else "")
        cur = tlist[_cur_idx()]
        cur["last_active_ts"] = time.time()
        if cur.get("sleeping"):
            cur["url"] = u
            wake_tab(cur, current_ws[0])
            return
        cur["url"] = u
        url_box.Text = u
        _update_lock(u)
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
        if not any(b.get("url") == cur["url"] for b in bms):
            bms.insert(0, {"title": (cur["title"] or cur["url"])[:20], "url": cur["url"]})
            save_workspace_bookmarks(profile_dir, ws_id, bms)
            refresh_workspace_bookmarks()

    # --- Native Split-View (2 live WebView2 panes side-by-side) ---
    def _ensure_split_webview(initial_url: str) -> None:
        ws_id = current_ws[0]
        if split_wv_holder["wv"] is not None and split_wv_holder["ws"] == ws_id:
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

        def _with_env(env: Any) -> None:
            t_init = swv.EnsureCoreWebView2Async(env)

            def _ready(_t: Any) -> None:
                def _ui() -> None:
                    try:
                        swv.DefaultBackgroundColor = c_bg
                        core = swv.CoreWebView2
                        if core is not None:
                            core.SourceChanged += lambda _s, _e: setattr(split_url_box, "Text", str(core.Source or ""))
                            _attach_network_shield(core, env)
                            _attach_webview_context_menu(core, env, ws_id)
                            core.Navigate(initial_url)
                    except Exception:
                        pass
                form.BeginInvoke(System.Action(_ui))

            t_init.ContinueWith(System.Action[System.Threading.Tasks.Task](_ready))

        _get_or_create_env(ws_id, _with_env)

    def toggle_split_view(_s: Any = None, _e: Any = None) -> None:
        split_open[0] = not split_open[0]
        split_container.Panel2Collapsed = not split_open[0]
        btn_split.BackColor = c_active if split_open[0] else c_btn
        if split_open[0]:
            try:
                split_container.SplitterDistance = max(320, split_container.Width // 2)
            except Exception:
                pass
            _ensure_split_webview(_normalize_nav_url(split_url_box.Text))
            _resize_url_box()

    # --- Floating Always-on-Top Picture-in-Picture (PiP) ---
    def open_floating_pip(_s: Any = None, _e: Any = None) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        cur = tlist[_cur_idx()]
        pip_url = cur["url"]
        ws_id = current_ws[0]

        pf = Form()
        pf.Text = f"📺 XENO PiP — {(cur['title'] or pip_url)[:36]}"
        pf.Size = Size(540, 330)
        pf.MinimumSize = Size(320, 200)
        pf.BackColor = c_bg
        pf.ForeColor = c_text
        pf.TopMost = True

        pbar = FlowLayoutPanel()
        pbar.Dock = DockStyle.Top
        pbar.Height = 28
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
                add_tab(u_now, switch=True, ws_id=ws_id)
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

        def _pip_shown(_s2: Any, _e2: Any) -> None:
            _apply_dwm_dark_to_hwnd(int(pf.Handle.ToInt64()))

            def _with_env(env: Any) -> None:
                ti = pwv.EnsureCoreWebView2Async(env)

                def _done(_t: Any) -> None:
                    def _ui() -> None:
                        try:
                            pwv.DefaultBackgroundColor = c_bg
                            if pwv.CoreWebView2 is not None:
                                _attach_network_shield(pwv.CoreWebView2, env)
                                _attach_webview_context_menu(pwv.CoreWebView2, env, ws_id)
                                pwv.CoreWebView2.Navigate(pip_url)
                        except Exception:
                            pass
                    pf.BeginInvoke(System.Action(_ui))

                ti.ContinueWith(System.Action[System.Threading.Tasks.Task](_done))

            _get_or_create_env(ws_id, _with_env)

        pf.Shown += _pip_shown
        pip_forms.append(pf)
        pf.Show()

    def extract_live_dom_to_xeno(_s: Any = None, _e: Any = None) -> None:
        tlist = _cur_tabs()
        if not tlist:
            return
        cur = tlist[_cur_idx()]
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
                    req = urllib.request.Request(
                        local_server_url.rstrip("/") + "/api/ingest-dom",
                        data=json.dumps({"url": cur_url, "title": cur_title, "html": html[:2_000_000]}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=8.0).read()
                    reader_url = local_server_url.rstrip("/") + "/?open=" + urllib.parse.quote(cur_url, safe="")
                    form.BeginInvoke(System.Action(lambda: add_tab(reader_url, switch=True)))
            except Exception:
                pass

        task.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_done))

    def toggle_sidebar(_s: Any = None, _e: Any = None) -> None:
        sidebar_panel.Visible = not sidebar_panel.Visible
        host_prefs["sidebar_visible"] = bool(sidebar_panel.Visible)
        save_host_prefs(profile_dir, host_prefs)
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
            sidebar_panel.Visible = bool(host_prefs.get("sidebar_visible", True))
            _resize_url_box()

    def toggle_fullscreen() -> None:
        manual_fs[0] = not manual_fs[0]
        _set_fullscreen(manual_fs[0] or element_fs[0])

    def toggle_bookmarks_bar() -> None:
        bm_visible[0] = not bm_visible[0]
        bm_strip.Visible = bm_visible[0]
        top_panel.Height = px(84) if bm_visible[0] else px(46)

    def cycle_autosleep(_s: Any = None, _e: Any = None) -> None:
        host_prefs["auto_sleep_minutes"] = next_auto_sleep_minutes(int(host_prefs.get("auto_sleep_minutes", 10)))
        save_host_prefs(profile_dir, host_prefs)
        _update_autosleep_label()

    # --- Global Ctrl+K Command Palette & XPv4 Semantic Search Overlay ---
    def open_command_palette(_s: Any = None, _e: Any = None) -> None:
        pal = Form()
        pal.FormBorderStyle = getattr(FormBorderStyle, "None")
        pal.StartPosition = FormStartPosition.CenterParent
        pal.Size = Size(680, 420)
        pal.BackColor = Color.FromArgb(14, 17, 25)
        pal.ForeColor = c_text
        pal.TopMost = True
        pal.Padding = Padding(12, 12, 12, 12)

        hdr = Label()
        hdr.Dock = DockStyle.Top
        hdr.Height = 22
        hdr.Text = "⌘K  XENO COMMAND PALETTE & XPv4 SEMANTIC SEARCH  (Enter = Go · Esc = Close)"
        hdr.ForeColor = c_brass
        hdr.Font = f_small

        qbox = TextBox()
        qbox.Dock = DockStyle.Top
        qbox.Height = 30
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
        lbox.ItemHeight = 26

        pal.Controls.Add(lbox)
        pal.Controls.Add(qbox)
        pal.Controls.Add(hdr)

        items_state: List[Dict[str, Any]] = []

        def _render_list(history_hits: Optional[List[Dict[str, Any]]] = None) -> None:
            res = build_command_palette_results(qbox.Text, workspace_tabs, history_hits=history_hits)
            items_state.clear()
            items_state.extend(res)
            lbox.Items.Clear()
            for r in items_state:
                lbox.Items.Add(r["label"])
            if lbox.Items.Count > 0:
                lbox.SelectedIndex = 0

        def _fetch_xpv4(q_text: str) -> None:
            if len(q_text.strip()) < 2:
                return
            try:
                u = local_server_url.rstrip("/") + "/api/search?q=" + urllib.parse.quote(q_text.strip())
                with urllib.request.urlopen(u, timeout=2.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                hits = data.get("results") or []
                if hits and not pal.IsDisposed:
                    pal.BeginInvoke(System.Action(lambda: _render_list(hits)))
            except Exception:
                pass

        def _on_text(_s2: Any, _e2: Any) -> None:
            _render_list()
            threading.Thread(target=_fetch_xpv4, args=(qbox.Text,), daemon=True).start()

        def _execute_selected() -> None:
            idx = lbox.SelectedIndex
            if idx < 0 or idx >= len(items_state):
                pal.Close()
                return
            item = items_state[idx]
            pal.Close()
            kind = item.get("kind")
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
                elif cid == "extract_dom":
                    extract_live_dom_to_xeno()
                elif cid == "find_page":
                    try:
                        tlist = _cur_tabs()
                        wv = tlist[_cur_idx()].get("wv") if tlist else None
                        if wv is not None:
                            wv.Focus()
                            SendKeys.Send("^f")
                    except Exception:
                        pass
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

        qbox.TextChanged += _on_text
        qbox.KeyDown += _pal_keydown
        lbox.DoubleClick += lambda _s2, _e2: _execute_selected()
        lbox.KeyDown += _pal_keydown
        pal.Shown += lambda _s2, _e2: (_render_list(), qbox.Focus())
        pal.ShowDialog(form)

    # --- Daily-driver dialogs: Settings / History / Downloads / Private tab ---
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
        for tlist in workspace_tabs.values():
            for t in tlist:
                wv2 = t.get("wv")
                try:
                    if wv2 is not None and wv2.CoreWebView2 is not None:
                        wv2.CoreWebView2.Profile.DefaultDownloadFolderPath = dl
                        wv2.CoreWebView2.Settings.IsPasswordAutosaveEnabled = pw
                except Exception:
                    pass

    def open_settings_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Settings", 760, 400)
        panel = Panel()
        panel.Dock = DockStyle.Fill
        d.Controls.Add(panel)
        entries = [
            ("search_engine", "Search engine ({q})"),
            ("home_page", "Home page"),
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
            y += 38
        chk = CheckBox()
        chk.Text = "Save passwords"
        chk.SetBounds(px(210), px(y), px(220), px(24))
        chk.ForeColor = c_text
        try:
            chk.Checked = bool(daily.get_setting("password_autosave", True)) if daily is not None else True
        except Exception:
            chk.Checked = True
        panel.Controls.Add(chk)
        y += 44

        def _save(_s2: Any = None, _e2: Any = None) -> None:
            if daily is not None:
                for k, tb in boxes.items():
                    daily.set_setting(k, tb.Text.strip())
                daily.set_setting("password_autosave", bool(chk.Checked))
            _apply_live_settings()
            d.Close()

        btn_save = make_btn("Save", 90, fg=c_brass, height=30)
        btn_save.SetBounds(px(210), px(y), px(90), px(30))
        btn_save.Click += _save
        btn_close = make_btn("Close", 90, fg=c_muted, height=30)
        btn_close.SetBounds(px(640), px(y), px(90), px(30))
        btn_close.Click += lambda _s2, _e2: d.Close()
        panel.Controls.Add(btn_save)
        panel.Controls.Add(btn_close)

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
            b.SetBounds(px(x), px(y + 36), px(118), px(28))
            b.Click += (lambda k: lambda _s2, _e2: _clear(k))(kind)
            panel.Controls.Add(b)
            x += 124

        def _clear_browsing_data(_s2: Any = None, _e2: Any = None) -> None:
            if MessageBox.Show(
                "Clear cache, cookies and site data for ALL sites? You will be logged out everywhere.",
                "XENO",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Warning,
            ) != DialogResult.Yes:
                return
            for tlist in workspace_tabs.values():
                for t in tlist:
                    wv2 = t.get("wv")
                    try:
                        if wv2 is not None and wv2.CoreWebView2 is not None:
                            wv2.CoreWebView2.Profile.ClearBrowsingDataAsync()
                    except Exception:
                        pass

        b_upd = make_btn("Check updates", 118, fg=c_cyan, height=28)
        b_upd.SetBounds(px(400), px(y + 36), px(118), px(28))
        b_upd.Click += lambda _s2, _e2: _check_updates_interactive()
        b_wipe = make_btn("Clear browsing data", 150, fg=c_amber, height=28)
        b_wipe.SetBounds(px(524), px(y + 36), px(150), px(28))
        b_wipe.Click += _clear_browsing_data
        panel.Controls.Add(b_upd)
        panel.Controls.Add(b_wipe)
        d.ShowDialog(form)

    def open_history_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO History", 900, 600)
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
            items_state[:] = daily.list_history(500, q.Text) if daily is not None else []
            lb.Items.Clear()
            for it in items_state:
                try:
                    ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(int(it.get("ts") or 0)))
                except Exception:
                    ts = "?"
                lb.Items.Add(f"{ts}  {(it.get('title') or '')[:48]:<48}  {(it.get('url') or '')[:70]}")

        def _open(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if 0 <= idx < len(items_state):
                add_tab(items_state[idx]["url"], switch=True)
                d.Close()

        def _clear(_s2: Any = None, _e2: Any = None) -> None:
            if daily is None:
                return
            if MessageBox.Show("Clear all history?", "XENO", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes:
                daily.clear_history()
                _refresh()

        b_open = make_btn("Open", 90, fg=c_brass, height=30)
        b_open.SetBounds(px(8), px(6), px(90), px(30))
        b_open.Click += _open
        b_clear = make_btn("Clear", 90, fg=c_amber, height=30)
        b_clear.SetBounds(px(104), px(6), px(90), px(30))
        b_clear.Click += _clear
        b_close = make_btn("Close", 90, fg=c_muted, height=30)
        b_close.SetBounds(px(200), px(6), px(90), px(30))
        b_close.Click += lambda _s2, _e2: d.Close()
        bottom.Controls.Add(b_open)
        bottom.Controls.Add(b_clear)
        bottom.Controls.Add(b_close)
        q.TextChanged += lambda _s2, _e2: _refresh()
        lb.DoubleClick += _open
        d.Controls.Add(lb)
        d.Controls.Add(bottom)
        d.Controls.Add(q)
        d.Shown += lambda _s2, _e2: (_refresh(), q.Focus())
        d.ShowDialog(form)

    def open_downloads_dialog(_s: Any = None, _e: Any = None) -> None:
        d = _dialog_form("XENO Downloads", 900, 540)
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

        def _refresh() -> None:
            items_state[:] = daily.list_downloads(300) if daily is not None else []
            lb.Items.Clear()
            for it in items_state:
                try:
                    mb = float(it.get("bytes_received") or 0) / (1024.0 * 1024.0)
                    tot = float(it.get("bytes_total") or 0) / (1024.0 * 1024.0)
                except Exception:
                    mb, tot = 0.0, 0.0
                lb.Items.Add(f"{(it.get('state') or ''):<11} {mb:7.1f}/{tot:7.1f} MB  {it.get('path')}")

        def _open(_s2: Any = None, _e2: Any = None) -> None:
            idx = lb.SelectedIndex
            if 0 <= idx < len(items_state):
                p = str(items_state[idx].get("path") or "")
                try:
                    if os.path.isfile(p):
                        os.startfile(p)  # type: ignore[attr-defined]
                    else:
                        os.startfile(os.path.dirname(p) or profile_dir)  # type: ignore[attr-defined]
                except Exception as exc:
                    MessageBox.Show(str(exc), "XENO", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _folder(_s2: Any = None, _e2: Any = None) -> None:
            try:
                folder = str(daily.get_setting("download_dir") or "") if daily is not None else ""
                folder = folder or os.path.join(profile_dir, "downloads")
                os.makedirs(folder, exist_ok=True)
                os.startfile(folder)  # type: ignore[attr-defined]
            except Exception as exc:
                MessageBox.Show(str(exc), "XENO", MessageBoxButtons.OK, MessageBoxIcon.Warning)

        def _clear(_s2: Any = None, _e2: Any = None) -> None:
            if daily is None:
                return
            if MessageBox.Show("Clear download list?", "XENO", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes:
                daily.clear_downloads()
                _refresh()

        b_open = make_btn("Open", 90, fg=c_brass, height=30)
        b_open.SetBounds(px(8), px(6), px(90), px(30))
        b_open.Click += _open
        b_folder = make_btn("Folder", 90, fg=c_cyan, height=30)
        b_folder.SetBounds(px(104), px(6), px(90), px(30))
        b_folder.Click += _folder
        b_clear = make_btn("Clear", 90, fg=c_amber, height=30)
        b_clear.SetBounds(px(200), px(6), px(90), px(30))
        b_clear.Click += _clear
        b_close = make_btn("Close", 90, fg=c_muted, height=30)
        b_close.SetBounds(px(296), px(6), px(90), px(30))
        b_close.Click += lambda _s2, _e2: d.Close()
        bottom.Controls.Add(b_open)
        bottom.Controls.Add(b_folder)
        bottom.Controls.Add(b_clear)
        bottom.Controls.Add(b_close)
        lb.DoubleClick += _open
        d.Controls.Add(lb)
        d.Controls.Add(bottom)
        d.Shown += lambda _s2, _e2: _refresh()
        d.ShowDialog(form)

    def open_private_tab(_s: Any = None, _e: Any = None) -> None:
        add_tab(_home_url(), switch=True, private=True)

    # Build Workspace Switcher Buttons with crisp vector icons
    _ws_icon_map = {"perso": "ws_perso", "travail": "ws_travail", "dev": "ws_dev"}
    _ws_short_name = {"perso": " Perso", "travail": " Travail", "dev": " Dev"}
    for wdef in WORKSPACE_DEFS:
        wid = wdef["id"]
        wb = make_btn(
            _ws_short_name.get(wid, wid),
            76,
            fg=_ws_accent_color(wid),
            bg=c_btn,
            height=32,
            font=f_small,
            icon=_vec_bmp(_ws_icon_map.get(wid, "xeno_logo"), wdef["accent_rgb"], 14),
        )
        wb.Click += (lambda target_ws: (lambda _s, _e: switch_workspace(target_ws)))(wid)
        ws_buttons[wid] = wb
        ws_bar.Controls.Add(wb)

    # Wire Events
    btn_sidebar.Click += toggle_sidebar
    btn_new_tab_side.Click += lambda _s, _e: add_tab(_home_url(), switch=True)
    btn_autosleep.Click += cycle_autosleep
    btn_star.Click += bookmark_active_tab
    btn_go.Click += lambda _s, _e: navigate_active(url_box.Text)
    btn_cmdk.Click += open_command_palette
    btn_shield.Click += toggle_shield
    btn_back.Click += lambda _s, _e: _cur_tabs()[_cur_idx()]["wv"].GoBack() if _cur_tabs() and _cur_tabs()[_cur_idx()]["wv"] and _cur_tabs()[_cur_idx()]["wv"].CanGoBack else None
    btn_fwd.Click += lambda _s, _e: _cur_tabs()[_cur_idx()]["wv"].GoForward() if _cur_tabs() and _cur_tabs()[_cur_idx()]["wv"] and _cur_tabs()[_cur_idx()]["wv"].CanGoForward else None
    btn_reload.Click += lambda _s, _e: _cur_tabs()[_cur_idx()]["wv"].Reload() if _cur_tabs() and _cur_tabs()[_cur_idx()]["wv"] else None
    btn_split.Click += toggle_split_view
    btn_split_go.Click += lambda _s, _e: _ensure_split_webview(_normalize_nav_url(split_url_box.Text))
    btn_split_close.Click += toggle_split_view
    btn_pip.Click += open_floating_pip
    btn_extract.Click += extract_live_dom_to_xeno
    btn_sleep.Click += sleep_active_tab
    btn_hub.Click += lambda _s, _e: add_tab(local_server_url, switch=True)
    btn_jingle.Click += lambda _s, _e: threading.Thread(
        target=lambda: urllib.request.urlopen(local_server_url.rstrip("/") + "/assets/xeno_jingle.wav", timeout=3.0).read(),
        daemon=True,
    ).start()

    url_box.KeyDown += lambda _s, e: (setattr(e, "SuppressKeyPress", True), navigate_active(url_box.Text)) if e.KeyCode == Keys.Enter else None
    split_url_box.KeyDown += lambda _s, e: (setattr(e, "SuppressKeyPress", True), _ensure_split_webview(_normalize_nav_url(split_url_box.Text))) if e.KeyCode == Keys.Enter else None

    def _global_keydown(_s: Any, e: Any) -> None:
        if e.Control and e.Shift and e.KeyCode == Keys.B:
            e.SuppressKeyPress = True
            toggle_bookmarks_bar()
        elif e.Control and e.Shift and e.KeyCode == Keys.P:
            e.SuppressKeyPress = True
            open_floating_pip()
        elif e.Control and e.KeyCode == Keys.P:
            e.SuppressKeyPress = True
            _print_active()
        elif e.Control and e.Shift and e.KeyCode == Keys.N:
            e.SuppressKeyPress = True
            open_private_tab()
        elif e.Control and e.Shift and e.KeyCode == Keys.T:
            e.SuppressKeyPress = True
            reopen_closed_tab()
        elif e.Control and e.KeyCode == Keys.H:
            e.SuppressKeyPress = True
            open_history_dialog()
        elif e.Control and e.KeyCode == Keys.J:
            e.SuppressKeyPress = True
            open_downloads_dialog()
        elif e.Control and e.KeyCode == Keys.Oemcomma:
            e.SuppressKeyPress = True
            open_settings_dialog()
        elif e.Control and e.KeyCode in (Keys.Oemplus, Keys.Add):
            e.SuppressKeyPress = True
            _zoom_active(+0.1)
        elif e.Control and e.KeyCode in (Keys.OemMinus, Keys.Subtract):
            e.SuppressKeyPress = True
            _zoom_active(-0.1)
        elif e.Control and e.KeyCode in (Keys.D0, Keys.NumPad0):
            e.SuppressKeyPress = True
            _zoom_active(0.0)
        elif e.Control and e.KeyCode == Keys.K:
            e.SuppressKeyPress = True
            open_command_palette()
        elif e.Control and e.KeyCode == Keys.B:
            e.SuppressKeyPress = True
            toggle_sidebar()
        elif e.Control and e.KeyCode == Keys.OemPipe:
            e.SuppressKeyPress = True
            toggle_split_view()
        elif e.Control and e.KeyCode == Keys.T:
            e.SuppressKeyPress = True
            add_tab(_home_url(), switch=True)
        elif e.Control and e.KeyCode == Keys.W:
            e.SuppressKeyPress = True
            close_tab(_cur_idx())
        elif e.Control and e.KeyCode == Keys.L:
            e.SuppressKeyPress = True
            url_box.Focus()
            url_box.SelectAll()
        elif e.Control and e.KeyCode == Keys.Tab:
            e.SuppressKeyPress = True
            if _cur_tabs():
                switch_tab((_cur_idx() + 1) % len(_cur_tabs()))
        elif e.KeyCode == Keys.F5:
            e.SuppressKeyPress = True
            if _cur_tabs() and _cur_tabs()[_cur_idx()]["wv"]:
                _cur_tabs()[_cur_idx()]["wv"].Reload()
        elif e.KeyCode == Keys.F11:
            e.SuppressKeyPress = True
            toggle_fullscreen()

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

    def _on_closing(_s: Any, _e: Any) -> None:
        try:
            auto_sleep_timer.Stop()
            for wid, tlist in workspace_tabs.items():
                if tlist:
                    ws_sess = os.path.join(workspace_profile_dir(profile_dir, wid), "session_tabs.json")
                    save_session_tabs(ws_sess, [t["url"] for t in tlist if not t.get("private")], workspace_active[wid], local_prefix=local_server_url.rstrip("/"))
            try:
                rb = form.RestoreBounds if form.WindowState == FormWindowState.Maximized else form.Bounds
                host_prefs["window_bounds"] = {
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
        if saved:
            for u in saved[:8]:
                add_sleeping_tab(u, ws_id)
            workspace_active[ws_id] = max(0, min(len(workspace_tabs[ws_id]) - 1, saved_active))
            switch_tab(workspace_active[ws_id])
        else:
            add_tab(_home_url(), switch=True, ws_id=ws_id)
        if open_url:
            add_tab(open_url, switch=True, ws_id=ws_id)
        refresh_workspace_bookmarks()
        refresh_sidebar_tabs()

    form.FormClosing += _on_closing
    form.Shown += _on_shown
    Application.Run(form)
    return True
