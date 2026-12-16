#!/usr/bin/env python3
"""
XENO-Browser v6.0 — Unified Native Win32 / WebView2 Multi-Tab Host.

Solves the separate-popup-window limitation permanently:
  - ONE single native dark Obsidian Windows window (DWM Immersive Dark Titlebar #06070a)
  - Multiple real embedded CoreWebView2 tabs sharing ONE persistent CoreWebView2Environment
    (%LOCALAPPDATA%/XENO-Browser/profiles/<profile>/WebView2Profile)
  - Log into x.com, Google, Gmail, GitHub, YouTube ONCE -> logged in across ALL XENO tabs!
  - Full Google Search + Gemini AI Overview, Cloudflare human check, and 60-144 FPS Three.js WebGL
    work 100% natively inside the main XENO-Browser window!
  - 1-click "⚡ XL+XVM" captures the live logged-in DOM from the active WebView2 tab and feeds it
    into XENO's C99 xl_html_shield + XVM mmap + XPv4 Ctrl+K + Podcast Reader!
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional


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


def _normalize_nav_url(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return "https://www.google.com/"
    if s.startswith(("http://", "https://")):
        return s
    if " " not in s and ("." in s or s.startswith(("localhost", "127.0.0.1"))):
        scheme = "http://" if s.startswith(("localhost", "127.0.0.1")) else "https://"
        return scheme + s
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(s)


def run_unified_win32_host(local_server_url: str, profile_dir: str, profile_name: str = "default") -> bool:
    """
    Launch the unified multi-tab native Win32 + WebView2 host.
    Returns True if it ran to completion; returns False if WinForms/WebView2 is unavailable.
    """
    if sys.platform != "win32":
        return False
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
        from System.Drawing import Color, Font, FontStyle, Icon, Point, Size  # type: ignore
        from System.Windows.Forms import (  # type: ignore
            Application,
            BorderStyle,
            Button,
            DockStyle,
            FlatStyle,
            FlowDirection,
            FlowLayoutPanel,
            Form,
            Keys,
            Padding,
            Panel,
            TextBox,
        )
        from Microsoft.Web.WebView2.Core import CoreWebView2Environment  # type: ignore
        from Microsoft.Web.WebView2.WinForms import WebView2  # type: ignore
    except Exception as exc:
        print(f"[xeno-host v6] Native WinForms/WebView2 host unavailable ({exc})", flush=True)
        return False

    os.makedirs(profile_dir, exist_ok=True)
    c_bg = Color.FromArgb(6, 7, 10)
    c_bar = Color.FromArgb(13, 16, 23)
    c_btn = Color.FromArgb(22, 26, 36)
    c_active = Color.FromArgb(36, 30, 18)
    c_brass = Color.FromArgb(242, 201, 125)
    c_cyan = Color.FromArgb(56, 189, 248)
    c_text = Color.FromArgb(243, 239, 230)
    c_muted = Color.FromArgb(139, 147, 167)

    f_ui = Font("Segoe UI", 9.0, FontStyle.Bold)
    f_mono = Font("Consolas", 10.0, FontStyle.Regular)

    form = Form()
    form.Text = f"XENO-Browser v6.0 — Unified Native WebView2 + XL/XVM [{profile_name}]"
    form.Size = Size(1380, 880)
    form.MinimumSize = Size(860, 560)
    form.BackColor = c_bg
    form.ForeColor = c_text

    # Set XENO Reactor icon if present
    root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    ico_path = os.path.join(root, "assets", "xeno_browser.ico")
    if os.path.isfile(ico_path):
        try:
            form.Icon = Icon(ico_path)
        except Exception:
            pass

    def make_btn(text: str, width: int = 72, fg: Any = None, bg: Any = None) -> Any:
        b = Button()
        b.Text = text
        b.Width = width
        b.Height = 28
        b.FlatStyle = FlatStyle.Flat
        b.FlatAppearance.BorderSize = 1
        b.FlatAppearance.BorderColor = Color.FromArgb(58, 48, 32)
        b.BackColor = bg or c_btn
        b.ForeColor = fg or c_text
        b.Font = f_ui
        b.Margin = Padding(2, 3, 2, 3)
        return b

    # Top container (2 rows: Tab strip + Navigation bar)
    top_panel = Panel()
    top_panel.Dock = DockStyle.Top
    top_panel.Height = 76
    top_panel.BackColor = c_bar

    tab_strip = FlowLayoutPanel()
    tab_strip.Dock = DockStyle.Top
    tab_strip.Height = 36
    tab_strip.BackColor = c_bg
    tab_strip.FlowDirection = FlowDirection.LeftToRight
    tab_strip.WrapContents = False
    tab_strip.Padding = Padding(6, 2, 6, 0)

    nav_bar = FlowLayoutPanel()
    nav_bar.Dock = DockStyle.Fill
    nav_bar.BackColor = c_bar
    nav_bar.FlowDirection = FlowDirection.LeftToRight
    nav_bar.WrapContents = False
    nav_bar.Padding = Padding(6, 3, 6, 3)

    content_host = Panel()
    content_host.Dock = DockStyle.Fill
    content_host.BackColor = c_bg

    btn_back = make_btn("◀", 34)
    btn_fwd = make_btn("▶", 34)
    btn_reload = make_btn("↻", 34)
    url_box = TextBox()
    url_box.Width = 680
    url_box.Height = 26
    url_box.BackColor = c_bg
    url_box.ForeColor = c_text
    url_box.BorderStyle = BorderStyle.FixedSingle
    url_box.Font = f_mono
    url_box.Margin = Padding(4, 4, 4, 3)

    btn_go = make_btn("GO", 46, fg=c_brass)
    btn_extract = make_btn("⚡ XL+XVM", 88, fg=c_cyan)
    btn_hub = make_btn("⚙ XENO Hub", 94, fg=c_brass)
    btn_jingle = make_btn("♫", 34, fg=c_brass)

    nav_bar.Controls.Add(btn_back)
    nav_bar.Controls.Add(btn_fwd)
    nav_bar.Controls.Add(btn_reload)
    nav_bar.Controls.Add(url_box)
    nav_bar.Controls.Add(btn_go)
    nav_bar.Controls.Add(btn_extract)
    nav_bar.Controls.Add(btn_hub)
    nav_bar.Controls.Add(btn_jingle)

    top_panel.Controls.Add(nav_bar)
    top_panel.Controls.Add(tab_strip)
    form.Controls.Add(content_host)
    form.Controls.Add(top_panel)

    # Shared CoreWebView2Environment (ONE cookie jar across ALL tabs!)
    env_holder: Dict[str, Any] = {"env": None}
    tabs: List[Dict[str, Any]] = []
    active_idx = [0]

    btn_new_tab = make_btn("+ Tab", 58, fg=c_brass)

    def _resize_url_box(_s: Any = None, _e: Any = None) -> None:
        w = max(240, form.ClientSize.Width - 410)
        url_box.Width = w

    form.Resize += _resize_url_box

    def refresh_tab_strip() -> None:
        tab_strip.Controls.Clear()
        for idx, t in enumerate(tabs):
            is_cur = (idx == active_idx[0])
            lbl = (t["title"] or t["url"] or "Tab")[:22]
            if len(tabs) > 1:
                lbl += "  ×"
            tb = make_btn(lbl, 168, fg=c_brass if is_cur else c_muted, bg=c_active if is_cur else c_btn)

            def _make_click(i: int):
                def _on_click(sender: Any, ev: Any) -> None:
                    # Clicking far right closes tab when >1 tab
                    if len(tabs) > 1 and sender.PointToClient(Form.MousePosition).X > sender.Width - 26:
                        close_tab(i)
                    else:
                        switch_tab(i)
                return _on_click

            tb.Click += _make_click(idx)
            tab_strip.Controls.Add(tb)
        tab_strip.Controls.Add(btn_new_tab)

    def switch_tab(idx: int) -> None:
        if not tabs:
            return
        idx = max(0, min(len(tabs) - 1, idx))
        active_idx[0] = idx
        for i, t in enumerate(tabs):
            t["wv"].Visible = (i == idx)
        cur = tabs[idx]
        url_box.Text = cur["url"]
        refresh_tab_strip()

    def close_tab(idx: int) -> None:
        if len(tabs) <= 1:
            return
        t = tabs.pop(idx)
        try:
            content_host.Controls.Remove(t["wv"])
            t["wv"].Dispose()
        except Exception:
            pass
        if active_idx[0] >= len(tabs):
            active_idx[0] = len(tabs) - 1
        switch_tab(active_idx[0])

    def _init_tab_webview(tab: Dict[str, Any], initial_url: str) -> None:
        wv = tab["wv"]

        def _after_env(task_env: Any) -> None:
            env = task_env.Result
            env_holder["env"] = env
            init_task = wv.EnsureCoreWebView2Async(env)

            def _after_init(_t: Any) -> None:
                def _ui_ready() -> None:
                    try:
                        wv.DefaultBackgroundColor = c_bg
                        core = wv.CoreWebView2
                        if core is None:
                            return
                        core.Settings.AreDefaultContextMenusEnabled = True
                        core.Settings.AreDevToolsEnabled = True
                        core.Settings.IsStatusBarEnabled = False
                        # Force dark prefers-color-scheme inside WebView2!
                        try:
                            from Microsoft.Web.WebView2.Core import CoreWebView2PreferredColorScheme  # type: ignore
                            core.Profile.PreferredColorScheme = CoreWebView2PreferredColorScheme.Dark
                        except Exception:
                            pass

                        def _on_nav(_s: Any, _e: Any) -> None:
                            u = str(core.Source or "")
                            tab["url"] = u
                            if tabs and active_idx[0] < len(tabs) and tabs[active_idx[0]] is tab:
                                url_box.Text = u

                        def _on_title(_s: Any, _e: Any) -> None:
                            tab["title"] = str(core.DocumentTitle or tab["url"])
                            refresh_tab_strip()

                        def _on_new_win(_s: Any, e: Any) -> None:
                            # Intercept target=_blank popups -> open as a native tab in the SAME window!
                            try:
                                uri = str(e.Uri or "")
                                if uri:
                                    e.Handled = True
                                    add_tab(uri, switch=True)
                            except Exception:
                                pass

                        core.SourceChanged += _on_nav
                        core.DocumentTitleChanged += _on_title
                        core.NewWindowRequested += _on_new_win
                        core.Navigate(initial_url)
                    except Exception:
                        pass

                form.BeginInvoke(System.Action(_ui_ready))

            init_task.ContinueWith(System.Action[System.Threading.Tasks.Task](_after_init))

        if env_holder["env"] is not None:
            class _FakeTask:
                Result = env_holder["env"]
            _after_env(_FakeTask())
        else:
            env_task = CoreWebView2Environment.CreateAsync(None, profile_dir, None)
            env_task.ContinueWith(System.Action[System.Threading.Tasks.Task[CoreWebView2Environment]](_after_env))

    def add_tab(url: str, switch: bool = True) -> None:
        wv = WebView2()
        wv.Dock = DockStyle.Fill
        wv.DefaultBackgroundColor = c_bg
        wv.Visible = False
        content_host.Controls.Add(wv)
        tab = {"wv": wv, "url": url, "title": urllib.parse.urlparse(url).hostname or "XENO"}
        tabs.append(tab)
        if switch:
            switch_tab(len(tabs) - 1)
        else:
            refresh_tab_strip()
        _init_tab_webview(tab, url)

    def navigate_active(raw: str) -> None:
        if not tabs:
            return
        u = _normalize_nav_url(raw)
        cur = tabs[active_idx[0]]
        cur["url"] = u
        url_box.Text = u
        try:
            if cur["wv"].CoreWebView2 is not None:
                cur["wv"].CoreWebView2.Navigate(u)
        except Exception:
            pass

    def extract_live_dom_to_xeno(_s: Any = None, _e: Any = None) -> None:
        """Capture the LIVE logged-in DOM from WebView2 and ingest into XL+XVM Reader!"""
        if not tabs:
            return
        cur = tabs[active_idx[0]]
        core = cur["wv"].CoreWebView2
        if core is None:
            return
        cur_url = str(core.Source or cur["url"])
        cur_title = str(core.DocumentTitle or cur_url)
        task = core.ExecuteScriptAsync("document.documentElement.outerHTML")

        def _done(t: Any) -> None:
            try:
                raw_json = str(t.Result or '""')
                html = json.loads(raw_json)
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

    btn_new_tab.Click += lambda _s, _e: add_tab("https://www.google.com/", switch=True)
    btn_go.Click += lambda _s, _e: navigate_active(url_box.Text)
    btn_back.Click += lambda _s, _e: tabs[active_idx[0]]["wv"].GoBack() if tabs and tabs[active_idx[0]]["wv"].CanGoBack else None
    btn_fwd.Click += lambda _s, _e: tabs[active_idx[0]]["wv"].GoForward() if tabs and tabs[active_idx[0]]["wv"].CanGoForward else None
    btn_reload.Click += lambda _s, _e: tabs[active_idx[0]]["wv"].Reload() if tabs else None
    btn_extract.Click += extract_live_dom_to_xeno
    btn_hub.Click += lambda _s, _e: add_tab(local_server_url, switch=True)
    btn_jingle.Click += lambda _s, _e: threading.Thread(
        target=lambda: urllib.request.urlopen(local_server_url.rstrip("/") + "/assets/xeno_jingle.wav", timeout=3.0).read(),
        daemon=True,
    ).start()

    def _url_keydown(_s: Any, e: Any) -> None:
        if e.KeyCode == Keys.Enter:
            e.SuppressKeyPress = True
            navigate_active(url_box.Text)

    url_box.KeyDown += _url_keydown

    def _on_shown(_s: Any, _e: Any) -> None:
        _apply_dwm_dark_to_hwnd(int(form.Handle.ToInt64()))
        _resize_url_box()
        # Open XENO Hub + Google Ready tab in ONE unified shared-cookie window!
        add_tab(local_server_url, switch=True)
        add_tab("https://www.google.com/", switch=False)

    form.Shown += _on_shown
    Application.EnableVisualStyles()
    Application.Run(form)
    return True
