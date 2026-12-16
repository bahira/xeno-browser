#!/usr/bin/env python3
"""
XENO-Browser v6.1 — Unified Native Win32 / WebView2 Multi-Tab Host.

Features:
  - ONE single native dark Obsidian Windows window (DWM Immersive Dark Titlebar #06070a)
  - Shared CoreWebView2Environment across ALL tabs (persistent cookies on x.com, Google, Gmail, GitHub)
  - Global native shortcuts: Ctrl+T, Ctrl+W, Ctrl+L, Ctrl+Tab, F5, F11 (fullscreen), Ctrl+Shift+B (bookmarks)
  - Automatic tab session restore across restarts (session_tabs.json)
  - Tab Hibernation (💤 Sleep -> captures DOM to XVM mmap & frees WebView2 RAM; wakes on click!)
  - Slim 2px Cyan/Brass loading indicator + 🔒 HTTPS status badge + 1-click native Bookmarks bar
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


def save_session_tabs(path: str, urls: List[str], active_idx: int, local_prefix: str = "") -> None:
    cleaned = [u for u in urls if u and (not local_prefix or not u.startswith(local_prefix))]
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"urls": cleaned[:24], "active": max(0, active_idx)}, fh, indent=2)


def load_session_tabs(path: str) -> List[str]:
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        urls = [str(u) for u in (data.get("urls") or []) if isinstance(u, str) and u.startswith(("http://", "https://"))]
        return urls[:24]
    except Exception:
        return []


def run_unified_win32_host(local_server_url: str, profile_dir: str, profile_name: str = "default") -> bool:
    """Launch the unified multi-tab native Win32 + WebView2 host."""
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
        from System.Drawing import Color, Font, FontStyle, Icon, Size  # type: ignore
        from System.Windows.Forms import (  # type: ignore
            Application,
            BorderStyle,
            Button,
            DockStyle,
            FlatStyle,
            FlowDirection,
            FlowLayoutPanel,
            Form,
            FormBorderStyle,
            FormWindowState,
            Keys,
            Label,
            Padding,
            Panel,
            TextBox,
        )
        from Microsoft.Web.WebView2.Core import CoreWebView2Environment  # type: ignore
        from Microsoft.Web.WebView2.WinForms import WebView2  # type: ignore
    except Exception as exc:
        print(f"[xeno-host v6.1] Native WinForms/WebView2 host unavailable ({exc})", flush=True)
        return False

    os.makedirs(profile_dir, exist_ok=True)
    session_file = os.path.join(profile_dir, "session_tabs.json")
    c_bg = Color.FromArgb(6, 7, 10)
    c_bar = Color.FromArgb(13, 16, 23)
    c_btn = Color.FromArgb(22, 26, 36)
    c_active = Color.FromArgb(36, 30, 18)
    c_brass = Color.FromArgb(242, 201, 125)
    c_cyan = Color.FromArgb(56, 189, 248)
    c_emerald = Color.FromArgb(52, 211, 153)
    c_text = Color.FromArgb(243, 239, 230)
    c_muted = Color.FromArgb(139, 147, 167)

    f_ui = Font("Segoe UI", 9.0, FontStyle.Bold)
    f_small = Font("Segoe UI", 8.0, FontStyle.Regular)
    f_mono = Font("Consolas", 10.0, FontStyle.Regular)

    form = Form()
    form.Text = f"XENO-Browser v6.1 — Unified Native WebView2 + XL/XVM [{profile_name}]"
    form.Size = Size(1380, 880)
    form.MinimumSize = Size(860, 560)
    form.BackColor = c_bg
    form.ForeColor = c_text
    form.KeyPreview = True

    root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    ico_path = os.path.join(root, "assets", "xeno_browser.ico")
    if os.path.isfile(ico_path):
        try:
            form.Icon = Icon(ico_path)
        except Exception:
            pass

    def make_btn(text: str, width: int = 72, fg: Any = None, bg: Any = None, height: int = 28, font: Any = None) -> Any:
        b = Button()
        b.Text = text
        b.Width = width
        b.Height = height
        b.FlatStyle = FlatStyle.Flat
        b.FlatAppearance.BorderSize = 1
        b.FlatAppearance.BorderColor = Color.FromArgb(58, 48, 32)
        b.BackColor = bg or c_btn
        b.ForeColor = fg or c_text
        b.Font = font or f_ui
        b.Margin = Padding(2, 2, 2, 2)
        return b

    top_panel = Panel()
    top_panel.Dock = DockStyle.Top
    top_panel.Height = 104
    top_panel.BackColor = c_bar

    tab_strip = FlowLayoutPanel()
    tab_strip.Dock = DockStyle.Top
    tab_strip.Height = 34
    tab_strip.BackColor = c_bg
    tab_strip.FlowDirection = FlowDirection.LeftToRight
    tab_strip.WrapContents = False
    tab_strip.Padding = Padding(6, 2, 6, 0)

    nav_bar = FlowLayoutPanel()
    nav_bar.Dock = DockStyle.Top
    nav_bar.Height = 36
    nav_bar.BackColor = c_bar
    nav_bar.FlowDirection = FlowDirection.LeftToRight
    nav_bar.WrapContents = False
    nav_bar.Padding = Padding(6, 3, 6, 2)

    bm_strip = FlowLayoutPanel()
    bm_strip.Dock = DockStyle.Top
    bm_strip.Height = 30
    bm_strip.BackColor = Color.FromArgb(9, 11, 16)
    bm_strip.FlowDirection = FlowDirection.LeftToRight
    bm_strip.WrapContents = False
    bm_strip.Padding = Padding(8, 2, 8, 2)

    # Slim 2px loading indicator bar
    load_bar = Panel()
    load_bar.Dock = DockStyle.Top
    load_bar.Height = 2
    load_bar.BackColor = c_bar

    content_host = Panel()
    content_host.Dock = DockStyle.Fill
    content_host.BackColor = c_bg

    btn_back = make_btn("◀", 32)
    btn_fwd = make_btn("▶", 32)
    btn_reload = make_btn("↻", 32)
    lock_lbl = Label()
    lock_lbl.Text = "🔒"
    lock_lbl.Width = 24
    lock_lbl.Height = 26
    lock_lbl.ForeColor = c_emerald
    lock_lbl.Font = f_ui
    lock_lbl.Margin = Padding(3, 6, 0, 0)

    url_box = TextBox()
    url_box.Width = 600
    url_box.Height = 26
    url_box.BackColor = c_bg
    url_box.ForeColor = c_text
    url_box.BorderStyle = BorderStyle.FixedSingle
    url_box.Font = f_mono
    url_box.Margin = Padding(2, 4, 4, 3)

    btn_go = make_btn("GO", 44, fg=c_brass)
    btn_extract = make_btn("⚡ XL+XVM", 84, fg=c_cyan)
    btn_sleep = make_btn("💤 Sleep", 74, fg=c_muted)
    btn_hub = make_btn("⚙ Hub", 64, fg=c_brass)
    btn_jingle = make_btn("♫", 32, fg=c_brass)

    for ctrl in (btn_back, btn_fwd, btn_reload, lock_lbl, url_box, btn_go, btn_extract, btn_sleep, btn_hub, btn_jingle):
        nav_bar.Controls.Add(ctrl)

    top_panel.Controls.Add(load_bar)
    top_panel.Controls.Add(bm_strip)
    top_panel.Controls.Add(nav_bar)
    top_panel.Controls.Add(tab_strip)
    form.Controls.Add(content_host)
    form.Controls.Add(top_panel)

    env_holder: Dict[str, Any] = {"env": None}
    tabs: List[Dict[str, Any]] = []
    active_idx = [0]
    is_fullscreen = [False]
    bm_visible = [True]

    btn_new_tab = make_btn("+ Tab", 56, fg=c_brass)

    def _update_lock(u: str) -> None:
        if (u or "").startswith("https://"):
            lock_lbl.Text = "🔒"
            lock_lbl.ForeColor = c_emerald
        elif (u or "").startswith("http://127.0.0.1"):
            lock_lbl.Text = "⚡"
            lock_lbl.ForeColor = c_brass
        else:
            lock_lbl.Text = "⚠"
            lock_lbl.ForeColor = c_muted

    def _resize_url_box(_s: Any = None, _e: Any = None) -> None:
        url_box.Width = max(220, form.ClientSize.Width - 470)

    form.Resize += _resize_url_box

    def load_native_bookmarks() -> None:
        def _job() -> None:
            try:
                with urllib.request.urlopen(local_server_url.rstrip("/") + "/api/prefs", timeout=3.0) as r:
                    data = json.loads(r.read().decode("utf-8"))
                bms = data.get("bookmarks") or []

                def _ui() -> None:
                    bm_strip.Controls.Clear()
                    for b in bms[:12]:
                        u = str(b.get("url", ""))
                        t = str(b.get("title", u))[:18]
                        bb = make_btn(t, max(74, min(140, len(t) * 8 + 18)), fg=c_brass, bg=Color.FromArgb(18, 20, 28), height=22, font=f_small)
                        bb.Click += (lambda target: (lambda _s, _e: navigate_active(target)))(u)
                        bm_strip.Controls.Add(bb)

                form.BeginInvoke(System.Action(_ui))
            except Exception:
                pass
        threading.Thread(target=_job, daemon=True).start()

    def refresh_tab_strip() -> None:
        tab_strip.Controls.Clear()
        for idx, t in enumerate(tabs):
            is_cur = (idx == active_idx[0])
            prefix = "💤 " if t.get("sleeping") else ""
            lbl = (prefix + (t["title"] or t["url"] or "Tab"))[:22]
            if len(tabs) > 1:
                lbl += "  ×"
            tb = make_btn(lbl, 164, fg=c_brass if is_cur else c_muted, bg=c_active if is_cur else c_btn)

            def _make_click(i: int):
                def _on_click(sender: Any, _ev: Any) -> None:
                    if len(tabs) > 1 and sender.PointToClient(Form.MousePosition).X > sender.Width - 26:
                        close_tab(i)
                    else:
                        switch_tab(i)
                return _on_click

            tb.Click += _make_click(idx)
            tab_strip.Controls.Add(tb)
        tab_strip.Controls.Add(btn_new_tab)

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
                        try:
                            from Microsoft.Web.WebView2.Core import CoreWebView2PreferredColorScheme  # type: ignore
                            core.Profile.PreferredColorScheme = CoreWebView2PreferredColorScheme.Dark
                        except Exception:
                            pass

                        def _on_start(_s: Any, _e: Any) -> None:
                            load_bar.BackColor = c_cyan

                        def _on_done(_s: Any, _e: Any) -> None:
                            load_bar.BackColor = c_bar

                        def _on_nav(_s: Any, _e: Any) -> None:
                            u = str(core.Source or "")
                            tab["url"] = u
                            if tabs and active_idx[0] < len(tabs) and tabs[active_idx[0]] is tab:
                                url_box.Text = u
                                _update_lock(u)

                        def _on_title(_s: Any, _e: Any) -> None:
                            tab["title"] = str(core.DocumentTitle or tab["url"])
                            refresh_tab_strip()

                        def _on_new_win(_s: Any, e: Any) -> None:
                            try:
                                uri = str(e.Uri or "")
                                if uri:
                                    e.Handled = True
                                    add_tab(uri, switch=True)
                            except Exception:
                                pass

                        core.NavigationStarting += _on_start
                        core.NavigationCompleted += _on_done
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

    def wake_tab(tab: Dict[str, Any]) -> None:
        if not tab.get("sleeping"):
            return
        wv = WebView2()
        wv.Dock = DockStyle.Fill
        wv.DefaultBackgroundColor = c_bg
        content_host.Controls.Add(wv)
        tab["wv"] = wv
        tab["sleeping"] = False
        _init_tab_webview(tab, tab["url"])

    def sleep_active_tab(_s: Any = None, _e: Any = None) -> None:
        if not tabs:
            return
        cur = tabs[active_idx[0]]
        if cur.get("sleeping") or cur["wv"] is None:
            return
        # Save live DOM to XVM mmap before freeing WebView2 memory!
        core = cur["wv"].CoreWebView2
        if core is not None:
            try:
                cur_url = str(core.Source or cur["url"])
                cur_title = str(core.DocumentTitle or cur_url)
                t = core.ExecuteScriptAsync("document.documentElement.outerHTML")

                def _save(tk: Any) -> None:
                    try:
                        html = json.loads(str(tk.Result or '""'))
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
                t.ContinueWith(System.Action[System.Threading.Tasks.Task[System.String]](_save))
            except Exception:
                pass
        try:
            content_host.Controls.Remove(cur["wv"])
            cur["wv"].Dispose()
        except Exception:
            pass
        cur["wv"] = None
        cur["sleeping"] = True
        refresh_tab_strip()

    def switch_tab(idx: int) -> None:
        if not tabs:
            return
        idx = max(0, min(len(tabs) - 1, idx))
        active_idx[0] = idx
        cur = tabs[idx]
        if cur.get("sleeping"):
            wake_tab(cur)
        for i, t in enumerate(tabs):
            if t["wv"] is not None:
                t["wv"].Visible = (i == idx)
        url_box.Text = cur["url"]
        _update_lock(cur["url"])
        refresh_tab_strip()

    def close_tab(idx: int) -> None:
        if len(tabs) <= 1:
            return
        t = tabs.pop(idx)
        try:
            if t["wv"] is not None:
                content_host.Controls.Remove(t["wv"])
                t["wv"].Dispose()
        except Exception:
            pass
        if active_idx[0] >= len(tabs):
            active_idx[0] = len(tabs) - 1
        switch_tab(active_idx[0])

    def add_tab(url: str, switch: bool = True) -> None:
        wv = WebView2()
        wv.Dock = DockStyle.Fill
        wv.DefaultBackgroundColor = c_bg
        wv.Visible = False
        content_host.Controls.Add(wv)
        tab = {"wv": wv, "url": url, "title": urllib.parse.urlparse(url).hostname or "XENO", "sleeping": False}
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
        if cur.get("sleeping"):
            cur["url"] = u
            wake_tab(cur)
            return
        cur["url"] = u
        url_box.Text = u
        _update_lock(u)
        try:
            if cur["wv"] is not None and cur["wv"].CoreWebView2 is not None:
                cur["wv"].CoreWebView2.Navigate(u)
        except Exception:
            pass

    def extract_live_dom_to_xeno(_s: Any = None, _e: Any = None) -> None:
        if not tabs:
            return
        cur = tabs[active_idx[0]]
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

    def toggle_fullscreen() -> None:
        is_fullscreen[0] = not is_fullscreen[0]
        if is_fullscreen[0]:
            top_panel.Visible = False
            form.FormBorderStyle = getattr(FormBorderStyle, "None")
            form.WindowState = FormWindowState.Maximized
        else:
            top_panel.Visible = True
            form.FormBorderStyle = FormBorderStyle.Sizable
            form.WindowState = FormWindowState.Normal

    def toggle_bookmarks_bar() -> None:
        bm_visible[0] = not bm_visible[0]
        bm_strip.Visible = bm_visible[0]
        top_panel.Height = 104 if bm_visible[0] else 74

    btn_new_tab.Click += lambda _s, _e: add_tab("https://www.google.com/", switch=True)
    btn_go.Click += lambda _s, _e: navigate_active(url_box.Text)
    btn_back.Click += lambda _s, _e: tabs[active_idx[0]]["wv"].GoBack() if tabs and tabs[active_idx[0]]["wv"] and tabs[active_idx[0]]["wv"].CanGoBack else None
    btn_fwd.Click += lambda _s, _e: tabs[active_idx[0]]["wv"].GoForward() if tabs and tabs[active_idx[0]]["wv"] and tabs[active_idx[0]]["wv"].CanGoForward else None
    btn_reload.Click += lambda _s, _e: tabs[active_idx[0]]["wv"].Reload() if tabs and tabs[active_idx[0]]["wv"] else None
    btn_extract.Click += extract_live_dom_to_xeno
    btn_sleep.Click += sleep_active_tab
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

    def _global_keydown(_s: Any, e: Any) -> None:
        if e.Control and e.Shift and e.KeyCode == Keys.B:
            e.SuppressKeyPress = True
            toggle_bookmarks_bar()
        elif e.Control and e.KeyCode == Keys.T:
            e.SuppressKeyPress = True
            add_tab("https://www.google.com/", switch=True)
        elif e.Control and e.KeyCode == Keys.W:
            e.SuppressKeyPress = True
            close_tab(active_idx[0])
        elif e.Control and e.KeyCode == Keys.L:
            e.SuppressKeyPress = True
            url_box.Focus()
            url_box.SelectAll()
        elif e.Control and e.KeyCode == Keys.Tab:
            e.SuppressKeyPress = True
            if tabs:
                switch_tab((active_idx[0] + 1) % len(tabs))
        elif e.KeyCode == Keys.F5:
            e.SuppressKeyPress = True
            if tabs and tabs[active_idx[0]]["wv"]:
                tabs[active_idx[0]]["wv"].Reload()
        elif e.KeyCode == Keys.F11:
            e.SuppressKeyPress = True
            toggle_fullscreen()

    form.KeyDown += _global_keydown

    def _on_closing(_s: Any, _e: Any) -> None:
        try:
            save_session_tabs(session_file, [t["url"] for t in tabs], active_idx[0], local_prefix=local_server_url.rstrip("/"))
        except Exception:
            pass

    def _on_shown(_s: Any, _e: Any) -> None:
        _apply_dwm_dark_to_hwnd(int(form.Handle.ToInt64()))
        _resize_url_box()
        load_native_bookmarks()
        add_tab(local_server_url, switch=True)
        saved = load_session_tabs(session_file)
        if saved:
            for u in saved[:8]:
                add_tab(u, switch=False)
        else:
            add_tab("https://www.google.com/", switch=False)

    form.FormClosing += _on_closing
    form.Shown += _on_shown
    Application.EnableVisualStyles()
    Application.Run(form)
    return True
