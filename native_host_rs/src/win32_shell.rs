//! Native Win32 Obsidian Dark Multi-Workspace, Multi-Tab WebView2 Browser Shell.
//! Full daily-driver parity in pure Rust + C99 COM + 7 static C99 kernels (zero Python, zero GIL).

use std::collections::HashMap;
use std::env;
use std::ffi::c_void;
use std::fs;
use std::path::PathBuf;
use std::ptr;
use std::time::{Duration, Instant};

use crate::kernels;
use crate::store::{SessionTab, ShellStore};
use crate::tabs::{TabHit, TabStrip};
#[cfg(feature_webview2)]
use crate::webview2::{self, WebViewEnv, WebViewTab};

const WS_OVERLAPPEDWINDOW: u32 = 0x00CF_0000;
const WS_VISIBLE: u32 = 0x1000_0000;
const WS_CHILD: u32 = 0x4000_0000;
const WS_BORDER: u32 = 0x0080_0000;
const WS_POPUP: u32 = 0x8000_0000;
const WS_MAXIMIZE: u32 = 0x0100_0000;
const ES_AUTOHSCROLL: u32 = 0x0080;
const CS_HREDRAW: u32 = 0x0002;
const CS_VREDRAW: u32 = 0x0001;
const SW_SHOW: i32 = 5;
const SW_HIDE: i32 = 0;

const WM_DESTROY: u32 = 0x0002;
const WM_SIZE: u32 = 0x0005;
const WM_PAINT: u32 = 0x000F;
const WM_ERASEBKGND: u32 = 0x0014;
const WM_KEYDOWN: u32 = 0x0100;
const WM_SYSKEYDOWN: u32 = 0x0104;
const WM_CHAR: u32 = 0x0102;
const WM_COMMAND: u32 = 0x0111;
const WM_CTLCOLOREDIT: u32 = 0x0133;
const WM_CTLCOLORLISTBOX: u32 = 0x0134;
const EN_CHANGE: usize = 0x0300;
const LB_ADDSTRING: u32 = 0x0180;
const LB_RESETCONTENT: u32 = 0x0184;
const LB_SETCURSEL: u32 = 0x0186;
const LB_GETCURSEL: u32 = 0x0188;
const LB_GETCOUNT: u32 = 0x018B;
const LBS_NOTIFY: u32 = 0x0001;
const WS_VSCROLL: u32 = 0x0020_0000;
const WM_MOUSEMOVE: u32 = 0x0200;
const WM_LBUTTONDOWN: u32 = 0x0201;
const WM_LBUTTONUP: u32 = 0x0202;
const WM_RBUTTONUP: u32 = 0x0205;
const WM_MBUTTONDOWN: u32 = 0x0207;
const WM_MBUTTONUP: u32 = 0x0208;
const WM_MOUSEWHEEL: u32 = 0x020A;
const WM_MOUSELEAVE: u32 = 0x02A3;
const WM_QUIT: u32 = 0x0012;

const VK_SHIFT: i32 = 0x10;
const VK_CONTROL: i32 = 0x11;
const VK_MENU: i32 = 0x12;
const VK_TAB: usize = 0x09;
const VK_RETURN: usize = 0x0D;
const VK_ESCAPE: usize = 0x1B;
const VK_LEFT: usize = 0x25;
const VK_UP: usize = 0x26;
const VK_RIGHT: usize = 0x27;
const VK_DOWN: usize = 0x28;
const VK_0: usize = 0x30;
const VK_1: usize = 0x31;
const VK_9: usize = 0x39;
const VK_B: usize = 0x42;
const VK_D: usize = 0x44;
const VK_F: usize = 0x46;
const VK_K: usize = 0x4B;
const VK_L: usize = 0x4C;
const VK_M: usize = 0x4D;
const VK_R: usize = 0x52;
const VK_T: usize = 0x54;
const VK_W: usize = 0x57;
const VK_F5: usize = 0x74;
const VK_F11: usize = 0x7A;
const VK_F12: usize = 0x7B;
const VK_OEM_PLUS: usize = 0xBB;
const VK_OEM_MINUS: usize = 0xBD;
const VK_ADD: usize = 0x6B;
const VK_SUBTRACT: usize = 0x6D;
const VK_NUMPAD0: usize = 0x60;

const EM_SETSEL: u32 = 0x00B1;
const SRCCOPY: u32 = 0x00CC_0020;
const DIB_RGB_COLORS: u32 = 0;
const TRANSPARENT: i32 = 1;
const DT_LEFT: u32 = 0x0000;
const DT_CENTER: u32 = 0x0001;
const DT_VCENTER: u32 = 0x0004;
const DT_SINGLELINE: u32 = 0x0020;
const DT_END_ELLIPSIS: u32 = 0x8000;

const TAB_BAR_H: i32 = 38;
const NAV_BAR_H: i32 = 36;
const BM_BAR_H: i32 = 28;
const FIND_BAR_H: i32 = 30;
const WS_PILLS_W: i32 = 100;

const TME_LEAVE: u32 = 0x0002;
const GWLP_USERDATA: i32 = -21;
const GWLP_WNDPROC: i32 = -4;
const GWL_STYLE: i32 = -16;
const IDC_ARROW: usize = 32512;
const PM_REMOVE: u32 = 0x0001;
const MF_STRING: u32 = 0x0000;
const MF_SEPARATOR: u32 = 0x0800;
const TPM_RETURNCMD: u32 = 0x0100;
const TPM_NONOTIFY: u32 = 0x0080;
const SWP_FRAMECHANGED: u32 = 0x0020;
const SWP_NOZORDER: u32 = 0x0004;

const CMD_NEW_RIGHT: u32 = 101;
const CMD_DUPLICATE: u32 = 102;
const CMD_PIN: u32 = 103;
const CMD_MUTE: u32 = 104;
const CMD_CLOSE_RIGHT: u32 = 105;
const CMD_CLOSE_OTHERS: u32 = 106;
const CMD_CLOSE: u32 = 107;
const CMD_REOPEN: u32 = 108;
const CMD_DETACH: u32 = 109;

const WORKSPACES: [(&str, &str, u32); 3] = [
    ("perso", "P", rgb(242, 201, 125)),
    ("travail", "T", rgb(56, 189, 248)),
    ("dev", "D", rgb(52, 211, 153)),
];

#[repr(C)]
struct WndClassW {
    style: u32,
    lpfn_wnd_proc: Option<unsafe extern "system" fn(*mut c_void, u32, usize, isize) -> isize>,
    cb_cls_extra: i32,
    cb_wnd_extra: i32,
    h_instance: *mut c_void,
    h_icon: *mut c_void,
    h_cursor: *mut c_void,
    h_br_background: *mut c_void,
    lpsz_menu_name: *const u16,
    lpsz_class_name: *const u16,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct Rect {
    left: i32,
    top: i32,
    right: i32,
    bottom: i32,
}

#[repr(C)]
struct PaintStruct {
    hdc: *mut c_void,
    f_erase: i32,
    rc_paint: Rect,
    f_restore: i32,
    f_inc_update: i32,
    rgb_reserved: [u8; 32],
}

#[repr(C)]
struct Point {
    x: i32,
    y: i32,
}

#[repr(C)]
struct Msg {
    hwnd: *mut c_void,
    message: u32,
    w_param: usize,
    l_param: isize,
    time: u32,
    pt: Point,
}

#[repr(C)]
struct TrackMouseEvent {
    cb_size: u32,
    dw_flags: u32,
    hwnd_track: *mut c_void,
    dw_hover_time: u32,
}

#[repr(C)]
struct BitmapInfoHeader {
    bi_size: u32,
    bi_width: i32,
    bi_height: i32,
    bi_planes: u16,
    bi_bit_count: u16,
    bi_compression: u32,
    bi_size_image: u32,
    bi_x_pels_per_meter: i32,
    bi_y_pels_per_meter: i32,
    bi_clr_used: u32,
    bi_clr_important: u32,
}

#[repr(C)]
struct BitmapInfo {
    bmi_header: BitmapInfoHeader,
    bmi_colors: [u32; 1],
}

type WndProcFn = unsafe extern "system" fn(*mut c_void, u32, usize, isize) -> isize;

extern "system" {
    fn GetModuleHandleW(name: *const u16) -> *mut c_void;
    fn RegisterClassW(wc: *const WndClassW) -> u16;
    fn CreateWindowExW(
        ex_style: u32,
        class_name: *const u16,
        window_name: *const u16,
        style: u32,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        parent: *mut c_void,
        menu: *mut c_void,
        instance: *mut c_void,
        param: *mut c_void,
    ) -> *mut c_void;
    fn DefWindowProcW(hwnd: *mut c_void, msg: u32, w_param: usize, l_param: isize) -> isize;
    fn CallWindowProcW(
        prev: WndProcFn,
        hwnd: *mut c_void,
        msg: u32,
        w_param: usize,
        l_param: isize,
    ) -> isize;
    fn DestroyWindow(hwnd: *mut c_void) -> i32;
    fn ShowWindow(hwnd: *mut c_void, cmd_show: i32) -> i32;
    fn UpdateWindow(hwnd: *mut c_void) -> i32;
    fn InvalidateRect(hwnd: *mut c_void, rect: *const Rect, erase: i32) -> i32;
    fn GetClientRect(hwnd: *mut c_void, rect: *mut Rect) -> i32;
    fn GetWindowRect(hwnd: *mut c_void, rect: *mut Rect) -> i32;
    fn MoveWindow(hwnd: *mut c_void, x: i32, y: i32, w: i32, h: i32, repaint: i32) -> i32;
    fn SetWindowPos(hwnd: *mut c_void, after: *mut c_void, x: i32, y: i32, cx: i32, cy: i32, flags: u32) -> i32;
    fn SetFocus(hwnd: *mut c_void) -> *mut c_void;
    fn SetWindowTextW(hwnd: *mut c_void, text: *const u16) -> i32;
    fn GetWindowTextLengthW(hwnd: *mut c_void) -> i32;
    fn GetWindowTextW(hwnd: *mut c_void, buf: *mut u16, max_count: i32) -> i32;
    fn SendMessageW(hwnd: *mut c_void, msg: u32, w_param: usize, l_param: isize) -> isize;
    fn BeginPaint(hwnd: *mut c_void, ps: *mut PaintStruct) -> *mut c_void;
    fn EndPaint(hwnd: *mut c_void, ps: *const PaintStruct) -> i32;
    fn GetMessageW(msg: *mut Msg, hwnd: *mut c_void, min: u32, max: u32) -> i32;
    fn PeekMessageW(msg: *mut Msg, hwnd: *mut c_void, min: u32, max: u32, remove: u32) -> i32;
    fn TranslateMessage(msg: *const Msg) -> i32;
    fn DispatchMessageW(msg: *const Msg) -> isize;
    fn PostQuitMessage(code: i32);
    fn GetKeyState(vk: i32) -> i16;
    fn GetCursorPos(pt: *mut Point) -> i32;
    fn LoadCursorW(instance: *mut c_void, name: usize) -> *mut c_void;
    fn SetWindowLongPtrW(hwnd: *mut c_void, index: i32, new_long: isize) -> isize;
    fn GetWindowLongPtrW(hwnd: *mut c_void, index: i32) -> isize;
    fn GetParent(hwnd: *mut c_void) -> *mut c_void;
    fn TrackMouseEvent(tme: *mut TrackMouseEvent) -> i32;
    fn SetProcessDpiAwarenessContext(value: isize) -> i32;
    fn GetSystemMetrics(index: i32) -> i32;
    fn FillRect(hdc: *mut c_void, rect: *const Rect, brush: *mut c_void) -> i32;
    fn DrawTextW(hdc: *mut c_void, text: *const u16, count: i32, rect: *mut Rect, fmt: u32) -> i32;
    fn CreateSolidBrush(color: u32) -> *mut c_void;
    fn CreateCompatibleDC(hdc: *mut c_void) -> *mut c_void;
    fn CreateCompatibleBitmap(hdc: *mut c_void, w: i32, h: i32) -> *mut c_void;
    fn SelectObject(hdc: *mut c_void, obj: *mut c_void) -> *mut c_void;
    fn BitBlt(
        hdc_dst: *mut c_void,
        x_dst: i32,
        y_dst: i32,
        w: i32,
        h: i32,
        hdc_src: *mut c_void,
        x_src: i32,
        y_src: i32,
        rop: u32,
    ) -> i32;
    fn DeleteObject(obj: *mut c_void) -> i32;
    fn DeleteDC(hdc: *mut c_void) -> i32;
    fn SetBkMode(hdc: *mut c_void, mode: i32) -> i32;
    fn SetBkColor(hdc: *mut c_void, color: u32) -> u32;
    fn SetTextColor(hdc: *mut c_void, color: u32) -> u32;
    fn StretchDIBits(
        hdc: *mut c_void,
        x_dest: i32,
        y_dest: i32,
        dest_w: i32,
        dest_h: i32,
        x_src: i32,
        y_src: i32,
        src_w: i32,
        src_h: i32,
        bits: *const c_void,
        bmi: *const BitmapInfo,
        usage: u32,
        rop: u32,
    ) -> i32;
    fn CreatePopupMenu() -> *mut c_void;
    fn AppendMenuW(menu: *mut c_void, flags: u32, id: usize, item: *const u16) -> i32;
    fn TrackPopupMenu(
        menu: *mut c_void,
        flags: u32,
        x: i32,
        y: i32,
        reserved: i32,
        hwnd: *mut c_void,
        rect: *const Rect,
    ) -> i32;
    fn DestroyMenu(menu: *mut c_void) -> i32;
    fn DwmSetWindowAttribute(
        hwnd: *mut c_void,
        attr: u32,
        pv_attr: *const c_void,
        cb_attr: u32,
    ) -> i32;
    fn Sleep(ms: u32);
}

const fn rgb(r: u32, g: u32, b: u32) -> u32 {
    r | (g << 8) | (b << 16)
}

fn to_wide_nul(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn normalize_url(raw: &str) -> String {
    let s = raw.trim();
    if s.is_empty() {
        return "https://github.com/bahira/xeno-browser".to_owned();
    }
    let low = s.to_ascii_lowercase();
    if low.starts_with("http://") || low.starts_with("https://") || low.starts_with("data:") {
        return s.to_owned();
    }
    if s.contains(' ') || !s.contains('.') {
        return format!("https://www.google.com/search?q={}", s.replace(' ', "+"));
    }
    format!("https://{s}")
}

fn json_escape_str(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '<' => out.push_str("\\u003c"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            _ => out.push(ch),
        }
    }
    out.push('"');
    out
}

fn build_find_js(query: &str, direction: i32) -> String {
    if query.is_empty() {
        return "(() => { try { if (window.CSS && CSS.highlights) { CSS.highlights.delete('xeno-find'); CSS.highlights.delete('xeno-find-cur'); } window.__xenoFind = {q:'',idx:0}; } catch(_) {} })()".to_owned();
    }
    let q = json_escape_str(query);
    format!(
        "(() => {{ try {{ const q = {q}.toLowerCase(); if (!window.CSS || !CSS.highlights) {{ window.find({q}, false, {back}, true); return; }} \
        const ranges = []; const w = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT); \
        let n; while ((n = w.nextNode()) && ranges.length < 500) {{ const t = (n.nodeValue || '').toLowerCase(); let p = 0; \
        while ((p = t.indexOf(q, p)) >= 0) {{ const r = new Range(); r.setStart(n, p); r.setEnd(n, p + q.length); ranges.push(r); p += q.length || 1; }} }} \
        const st = window.__xenoFind || {{q:'', idx:0}}; let idx = st.q === q ? st.idx + ({direction}) : 0; \
        if (ranges.length > 0) {{ idx = ((idx % ranges.length) + ranges.length) % ranges.length; }} else {{ idx = 0; }} \
        window.__xenoFind = {{q, idx}}; CSS.highlights.set('xeno-find', new Highlight(...ranges)); \
        if (ranges.length > 0) {{ CSS.highlights.set('xeno-find-cur', new Highlight(ranges[idx])); ranges[idx].startContainer.parentElement?.scrollIntoView({{block:'center'}}); }} \
        else {{ CSS.highlights.delete('xeno-find-cur'); }} }} catch(_) {{}} }})()",
        back = if direction < 0 { "true" } else { "false" }
    )
}

fn default_profile_dir(portable: bool) -> PathBuf {
    if portable {
        if let Ok(exe) = env::current_exe() {
            if let Some(dir) = exe.parent() {
                return dir.join("xeno_rust_data");
            }
        }
    }
    let base = env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| env::temp_dir());
    base.join("XENO-Browser").join("rust_shell_profile")
}

#[derive(Debug, Clone)]
enum PaletteTarget {
    Tab { ws_idx: usize, tab_idx: usize },
    Url(String),
}

struct ShellState {
    hwnd: *mut c_void,
    url_edit: *mut c_void,
    orig_edit_proc: Option<WndProcFn>,
    find_edit: *mut c_void,
    orig_find_proc: Option<WndProcFn>,
    pal_edit: *mut c_void,
    orig_pal_proc: Option<WndProcFn>,
    pal_list: *mut c_void,
    show_palette: bool,
    pal_items: Vec<PaletteTarget>,
    edit_bg_brush: *mut c_void,
    strips: [TabStrip; 3],
    ws_idx: usize,
    store: ShellStore,
    show_bookmarks: bool,
    show_find: bool,
    fullscreen: bool,
    saved_style: isize,
    saved_rect: Rect,
    hover_tab: Option<usize>,
    drag_src: Option<usize>,
    drag_dst: Option<usize>,
    drag_start_x: i32,
    dragging: bool,
    tracking_leave: bool,
    width: i32,
    height: i32,
    viewport_fb: Vec<u8>,
    blocked_count: u64,
    smoke_target_title: Option<String>,
    smoke_matched_title: Option<String>,
    #[cfg(feature_webview2)]
    wv_env: Option<WebViewEnv>,
    #[cfg(feature_webview2)]
    wv_tabs: HashMap<u64, WebViewTab>,
    #[cfg(feature_webview2)]
    wv_pending: HashMap<u64, bool>,
}

impl ShellState {
    fn new(
        width: i32,
        height: i32,
        profile_dir: PathBuf,
        initial_tabs: Vec<(&str, &str, bool, bool)>,
    ) -> Self {
        let store = ShellStore::load(profile_dir);
        let mut s0 = TabStrip::new();
        for (title, url, pinned, switch) in initial_tabs {
            s0.add_tab(title, url, pinned, false, switch);
        }
        let mut s1 = TabStrip::new();
        s1.add_tab("GitHub", "https://github.com/", false, false, true);
        let mut s2 = TabStrip::new();
        s2.add_tab("xeno-browser", "https://github.com/bahira/xeno-browser", false, false, true);

        Self {
            hwnd: ptr::null_mut(),
            url_edit: ptr::null_mut(),
            orig_edit_proc: None,
            find_edit: ptr::null_mut(),
            orig_find_proc: None,
            pal_edit: ptr::null_mut(),
            orig_pal_proc: None,
            pal_list: ptr::null_mut(),
            show_palette: false,
            pal_items: Vec::new(),
            edit_bg_brush: unsafe { CreateSolidBrush(rgb(10, 12, 18)) },
            strips: [s0, s1, s2],
            ws_idx: 0,
            store,
            show_bookmarks: true,
            show_find: false,
            fullscreen: false,
            saved_style: 0,
            saved_rect: Rect::default(),
            hover_tab: None,
            drag_src: None,
            drag_dst: None,
            drag_start_x: 0,
            dragging: false,
            tracking_leave: false,
            width,
            height,
            viewport_fb: Vec::new(),
            blocked_count: 0,
            smoke_target_title: None,
            smoke_matched_title: None,
            #[cfg(feature_webview2)]
            wv_env: None,
            #[cfg(feature_webview2)]
            wv_tabs: HashMap::new(),
            #[cfg(feature_webview2)]
            wv_pending: HashMap::new(),
        }
    }

    fn ws_id(&self) -> &'static str {
        WORKSPACES[self.ws_idx].0
    }

    fn ws_accent(&self) -> u32 {
        WORKSPACES[self.ws_idx].2
    }

    fn strip(&self) -> &TabStrip {
        &self.strips[self.ws_idx]
    }

    fn strip_mut(&mut self) -> &mut TabStrip {
        &mut self.strips[self.ws_idx]
    }

    fn chrome_h(&self) -> i32 {
        TAB_BAR_H
            + NAV_BAR_H
            + if self.show_bookmarks { BM_BAR_H } else { 0 }
            + if self.show_find { FIND_BAR_H } else { 0 }
    }

    fn tab_bar_avail_w(&self) -> i32 {
        (self.width - WS_PILLS_W).max(160)
    }

    fn url_bar_rect(&self) -> (i32, i32, i32, i32) {
        let right_reserve = 148;
        let x = 114;
        let y = TAB_BAR_H + 6;
        let w = (self.width - x - right_reserve - 10).max(80);
        let h = NAV_BAR_H - 12;
        (x, y, w, h)
    }

    fn find_bar_y(&self) -> i32 {
        TAB_BAR_H + NAV_BAR_H + if self.show_bookmarks { BM_BAR_H } else { 0 }
    }

    fn layout_children(&self) {
        if !self.url_edit.is_null() {
            let (x, y, w, h) = self.url_bar_rect();
            unsafe { MoveWindow(self.url_edit, x, y, w, h, 1) };
        }
        if !self.find_edit.is_null() {
            if self.show_find {
                let fy = self.find_bar_y() + 4;
                unsafe {
                    MoveWindow(self.find_edit, 64, fy, (self.width - 180).max(120), FIND_BAR_H - 8, 1);
                    ShowWindow(self.find_edit, SW_SHOW);
                }
            } else {
                unsafe { ShowWindow(self.find_edit, SW_HIDE) };
            }
        }
        if !self.pal_edit.is_null() && !self.pal_list.is_null() {
            if self.show_palette {
                let pw = (self.width - 120).clamp(320, 680);
                let px = (self.width - pw) / 2;
                let py = TAB_BAR_H + NAV_BAR_H + 10;
                unsafe {
                    MoveWindow(self.pal_edit, px, py, pw, 28, 1);
                    MoveWindow(self.pal_list, px, py + 30, pw, 220, 1);
                    ShowWindow(self.pal_edit, SW_SHOW);
                    ShowWindow(self.pal_list, SW_SHOW);
                }
            } else {
                unsafe {
                    ShowWindow(self.pal_edit, SW_HIDE);
                    ShowWindow(self.pal_list, SW_HIDE);
                }
            }
        }
        self.sync_webviews();
    }

    fn sync_url_bar(&self) {
        if self.url_edit.is_null() {
            return;
        }
        if let Some(active) = self.strip().active_tab() {
            let wide = to_wide_nul(&active.url);
            unsafe { SetWindowTextW(self.url_edit, wide.as_ptr()) };
        }
    }

    fn sync_webviews(&self) {
        #[cfg(feature_webview2)]
        {
            let active_id = self.strip().active_tab().map(|t| t.id);
            let ch = self.chrome_h();
            let vw = self.width.max(1);
            let vh = (self.height - ch).max(1);
            for (&tid, wvt) in &self.wv_tabs {
                let is_active = active_id == Some(tid);
                wvt.set_visible(is_active);
                if is_active {
                    wvt.set_bounds(0, ch, vw, vh);
                }
            }
        }
    }

    fn switch_workspace(&mut self, idx: usize) {
        if idx >= WORKSPACES.len() || idx == self.ws_idx {
            return;
        }
        self.ws_idx = idx;
        self.hover_tab = None;
        self.drag_src = None;
        self.drag_dst = None;
        self.dragging = false;
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            self.ensure_tab_webview(aid);
        }
        self.sync_webviews();
        self.sync_url_bar();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn save_session(&self) {
        let mut items = Vec::new();
        for (wi, (ws_id, _, _)) in WORKSPACES.iter().enumerate() {
            let st = &self.strips[wi];
            let aidx = st.active_idx();
            for (ti, tab) in st.tabs().iter().enumerate() {
                items.push(SessionTab {
                    ws_id: (*ws_id).to_owned(),
                    pinned: tab.pinned,
                    active: ti == aidx,
                    title: tab.title.clone(),
                    url: tab.url.clone(),
                });
            }
        }
        self.store.save_session(&items);
    }

    #[cfg(feature_webview2)]
    fn ensure_tab_webview(&mut self, tab_id: u64) {
        if self.wv_tabs.contains_key(&tab_id) || self.wv_pending.contains_key(&tab_id) {
            return;
        }
        let Some(url) = self.strips.iter().flat_map(|s| s.tabs()).find(|t| t.id == tab_id).map(|t| t.url.clone()) else {
            return;
        };
        let visible = self.strip().active_tab().map(|t| t.id) == Some(tab_id);
        let ch = self.chrome_h();
        let vw = self.width.max(1);
        let vh = (self.height - ch).max(1);
        let hwnd = self.hwnd;
        let ctx = (self as *mut ShellState).cast::<c_void>();
        let started = if let Some(env) = unsafe { (*ctx.cast::<ShellState>()).wv_env.as_ref() } {
            env.create_tab(
                hwnd,
                tab_id,
                &url,
                0,
                ch,
                vw,
                vh,
                visible,
                cb_tab_ready,
                cb_title,
                cb_source,
                cb_new_win,
                cb_blocked,
                cb_loading,
                ctx,
            )
            .is_ok()
        } else {
            false
        };
        if started {
            self.wv_pending.insert(tab_id, true);
        }
    }

    #[cfg(feature_webview2)]
    fn drop_closed_ids(&mut self, ids: &[u64]) {
        for id in ids {
            self.wv_pending.remove(id);
            self.wv_tabs.remove(id);
        }
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            self.ensure_tab_webview(aid);
        }
        self.sync_webviews();
        self.sync_url_bar();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    #[cfg(not(feature_webview2))]
    fn drop_closed_ids(&mut self, _ids: &[u64]) {
        self.sync_url_bar();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn close_tab_and_webview(&mut self, idx: usize, from_mouse: bool) {
        if let Some(closed) = self.strip_mut().close_tab(idx, from_mouse) {
            self.drop_closed_ids(&[closed.id]);
        }
    }

    fn navigate_active(&mut self, raw: &str) {
        let url = normalize_url(raw);
        let aidx = self.strip().active_idx();
        let Some(active_id) = self.strip().active_tab().map(|t| t.id) else {
            return;
        };
        self.strip_mut().set_url(aidx, &url);
        #[cfg(feature_webview2)]
        {
            if let Some(wvt) = self.wv_tabs.get(&active_id) {
                wvt.navigate(&url);
                wvt.set_zoom(self.store.get_zoom(&url));
            } else {
                self.ensure_tab_webview(active_id);
            }
        }
        let _ = active_id;
        self.sync_url_bar();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn adjust_zoom(&mut self, delta: f64, reset: bool) {
        let Some(tab) = self.strip().active_tab() else {
            return;
        };
        let url = tab.url.clone();
        let tid = tab.id;
        let next_z = if reset {
            1.0
        } else {
            self.store.get_zoom(&url) + delta
        };
        let saved = self.store.set_zoom(&url, next_z);
        #[cfg(feature_webview2)]
        if let Some(wvt) = self.wv_tabs.get(&tid) {
            wvt.set_zoom(saved);
        }
        let _ = (tid, saved);
    }

    fn toggle_fullscreen(&mut self) {
        unsafe {
            if !self.fullscreen {
                self.saved_style = GetWindowLongPtrW(self.hwnd, GWL_STYLE);
                GetWindowRect(self.hwnd, &mut self.saved_rect);
                let sw = GetSystemMetrics(0);
                let sh = GetSystemMetrics(1);
                SetWindowLongPtrW(self.hwnd, GWL_STYLE, (WS_POPUP | WS_VISIBLE) as isize);
                SetWindowPos(self.hwnd, ptr::null_mut(), 0, 0, sw, sh, SWP_FRAMECHANGED | SWP_NOZORDER);
                self.fullscreen = true;
            } else {
                let restore = if self.saved_style != 0 {
                    self.saved_style
                } else {
                    (WS_OVERLAPPEDWINDOW | WS_VISIBLE | WS_MAXIMIZE) as isize
                };
                SetWindowLongPtrW(self.hwnd, GWL_STYLE, restore);
                let w = (self.saved_rect.right - self.saved_rect.left).max(640);
                let h = (self.saved_rect.bottom - self.saved_rect.top).max(400);
                SetWindowPos(
                    self.hwnd,
                    ptr::null_mut(),
                    self.saved_rect.left,
                    self.saved_rect.top,
                    w,
                    h,
                    SWP_FRAMECHANGED | SWP_NOZORDER,
                );
                self.fullscreen = false;
            }
        }
        self.layout_children();
    }

    fn toggle_palette(&mut self, open: bool) {
        self.show_palette = open;
        self.layout_children();
        if open && !self.pal_edit.is_null() {
            unsafe {
                let empty = to_wide_nul("");
                SetWindowTextW(self.pal_edit, empty.as_ptr());
                self.refresh_palette("");
                SetFocus(self.pal_edit);
            }
        }
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn refresh_palette(&mut self, query: &str) {
        if self.pal_list.is_null() {
            return;
        }
        let q = query.trim().to_ascii_lowercase();
        self.pal_items.clear();
        unsafe { SendMessageW(self.pal_list, LB_RESETCONTENT, 0, 0) };

        let mut push_row = |label: &str, target: PaletteTarget| {
            let wide = to_wide_nul(label);
            unsafe { SendMessageW(self.pal_list, LB_ADDSTRING, 0, wide.as_ptr() as isize) };
            self.pal_items.push(target);
        };

        for (wi, (_wid, glyph, _col)) in WORKSPACES.iter().enumerate() {
            for (ti, tab) in self.strips[wi].tabs().iter().enumerate() {
                if q.is_empty()
                    || tab.title.to_ascii_lowercase().contains(&q)
                    || tab.url.to_ascii_lowercase().contains(&q)
                {
                    push_row(
                        &format!("[{glyph}] {}  —  {}", tab.title, tab.url),
                        PaletteTarget::Tab { ws_idx: wi, tab_idx: ti },
                    );
                }
            }
        }
        for (wi, (wid, glyph, _col)) in WORKSPACES.iter().enumerate() {
            let _ = wi;
            if let Some(list) = self.store.bookmarks.get(*wid) {
                for bm in list {
                    if q.is_empty()
                        || bm.title.to_ascii_lowercase().contains(&q)
                        || bm.url.to_ascii_lowercase().contains(&q)
                    {
                        push_row(
                            &format!("[★ {glyph}] {}  —  {}", bm.title, bm.url),
                            PaletteTarget::Url(bm.url.clone()),
                        );
                    }
                }
            }
        }
        for h in self.store.history.iter().take(20) {
            if !q.is_empty()
                && !h.title.to_ascii_lowercase().contains(&q)
                && !h.url.to_ascii_lowercase().contains(&q)
            {
                continue;
            }
            push_row(
                &format!("[H] {}  —  {}", h.title, h.url),
                PaletteTarget::Url(h.url.clone()),
            );
        }
        if !self.pal_items.is_empty() {
            unsafe { SendMessageW(self.pal_list, LB_SETCURSEL, 0, 0) };
        }
    }

    fn accept_palette(&mut self) {
        let sel = if self.pal_list.is_null() {
            -1
        } else {
            unsafe { SendMessageW(self.pal_list, LB_GETCURSEL, 0, 0) as i32 }
        };
        let chosen = if sel >= 0 {
            self.pal_items.get(sel as usize).cloned()
        } else {
            None
        };
        let typed = if !self.pal_edit.is_null() {
            let len = unsafe { GetWindowTextLengthW(self.pal_edit) };
            if len > 0 {
                let mut buf = vec![0_u16; (len + 1) as usize];
                let got = unsafe { GetWindowTextW(self.pal_edit, buf.as_mut_ptr(), len + 1) };
                if got > 0 {
                    String::from_utf16_lossy(&buf[..got as usize])
                } else {
                    String::new()
                }
            } else {
                String::new()
            }
        } else {
            String::new()
        };
        self.toggle_palette(false);
        match chosen {
            Some(PaletteTarget::Tab { ws_idx, tab_idx }) => {
                if ws_idx != self.ws_idx {
                    self.switch_workspace(ws_idx);
                }
                self.strip_mut().select(tab_idx);
                #[cfg(feature_webview2)]
                if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                    self.ensure_tab_webview(aid);
                }
                self.sync_webviews();
                self.sync_url_bar();
                invalidate_chrome(self.hwnd, self.width, self.chrome_h());
            }
            Some(PaletteTarget::Url(u)) => self.navigate_active(&u),
            None if !typed.trim().is_empty() => self.navigate_active(&typed),
            None => {}
        }
    }

    fn toggle_find(&mut self, open: bool) {
        self.show_find = open;
        if !open {
            #[cfg(feature_webview2)]
            if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                if let Some(wvt) = self.wv_tabs.get(&aid) {
                    wvt.exec_script(&build_find_js("", 0));
                }
            }
        }
        self.layout_children();
        if open && !self.find_edit.is_null() {
            unsafe {
                SetFocus(self.find_edit);
                SendMessageW(self.find_edit, EM_SETSEL, 0, -1);
            }
        }
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn run_find_direction(&self, direction: i32) {
        if self.find_edit.is_null() {
            return;
        }
        let len = unsafe { GetWindowTextLengthW(self.find_edit) };
        let q = if len > 0 {
            let mut buf = vec![0_u16; (len + 1) as usize];
            let got = unsafe { GetWindowTextW(self.find_edit, buf.as_mut_ptr(), len + 1) };
            if got > 0 {
                String::from_utf16_lossy(&buf[..got as usize])
            } else {
                String::new()
            }
        } else {
            String::new()
        };
        let js = build_find_js(&q, direction);
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            if let Some(wvt) = self.wv_tabs.get(&aid) {
                wvt.exec_script(&js);
            }
        }
        let _ = js;
    }

    fn render_fallback_viewport(&mut self) {
        let ch = self.chrome_h();
        let vw = self.width.max(1) as u32;
        let vh = (self.height - ch).max(1) as u32;
        let need = (vw as usize).saturating_mul(vh as usize).saturating_mul(4);
        self.viewport_fb.resize(need, 0);
        // Zero-fill obsidian base then render live through XL-Engine P2 Layout -> P3 Paint!
        self.viewport_fb.fill(0);
        let html = br#"<body><section style="padding:24px;background:#0d1017;margin-bottom:16px;"><h1 style="height:36px;background:#241e12;">XENO</h1><p style="height:20px;background:#161b26;">Rust + WebView2 + 7x C99 XL-Engine</p></section><article style="width:60%;height:120px;background:#121722;"></article></body>"#;
        let _ = kernels::layout_paint_doc(html, b"", &mut self.viewport_fb, vw, vh, 0.0);
    }

    fn find_tab_mut(&mut self, tab_id: u64) -> Option<(usize, usize)> {
        for (wi, st) in self.strips.iter().enumerate() {
            if let Some(ti) = st.tabs().iter().position(|t| t.id == tab_id) {
                return Some((wi, ti));
            }
        }
        None
    }

    fn show_tab_context_menu(&mut self, idx: usize) {
        unsafe {
            let menu = CreatePopupMenu();
            if menu.is_null() {
                return;
            }
            let is_pinned = self.strip().tabs().get(idx).is_some_and(|t| t.pinned);
            let is_muted = self.strip().tabs().get(idx).is_some_and(|t| t.muted);
            let pin_lbl = if is_pinned { "Unpin tab" } else { "Pin tab" };
            let mute_lbl = if is_muted { "Unmute tab" } else { "Mute tab" };
            let entries = [
                (MF_STRING, CMD_NEW_RIGHT as usize, "New tab to the right"),
                (MF_STRING, CMD_DUPLICATE as usize, "Duplicate tab"),
                (MF_STRING, CMD_DETACH as usize, "Detach to new window"),
                (MF_STRING, CMD_PIN as usize, pin_lbl),
                (MF_STRING, CMD_MUTE as usize, mute_lbl),
                (MF_SEPARATOR, 0, ""),
                (MF_STRING, CMD_REOPEN as usize, "Reopen closed tab"),
                (MF_STRING, CMD_CLOSE_RIGHT as usize, "Close tabs to the right"),
                (MF_STRING, CMD_CLOSE_OTHERS as usize, "Close other tabs"),
                (MF_STRING, CMD_CLOSE as usize, "Close tab"),
            ];
            for (flags, id, label) in entries {
                let w = to_wide_nul(label);
                AppendMenuW(menu, flags, id, if label.is_empty() { ptr::null() } else { w.as_ptr() });
            }
            let mut pt = Point { x: 0, y: 0 };
            GetCursorPos(&mut pt);
            let cmd = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, self.hwnd, ptr::null()) as u32;
            DestroyMenu(menu);

            match cmd {
                CMD_NEW_RIGHT => {
                    let tid = self.strip_mut().add_tab("New Tab", "https://github.com/bahira/xeno-browser", false, true, true);
                    #[cfg(feature_webview2)]
                    self.ensure_tab_webview(tid);
                    let _ = tid;
                    self.sync_webviews();
                    self.sync_url_bar();
                    invalidate_chrome(self.hwnd, self.width, self.chrome_h());
                }
                CMD_DUPLICATE => {
                    if let Some(tid) = self.strip_mut().duplicate_tab(idx) {
                        #[cfg(feature_webview2)]
                        self.ensure_tab_webview(tid);
                        let _ = tid;
                        self.sync_webviews();
                        self.sync_url_bar();
                        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
                    }
                }
                CMD_DETACH => {
                    if let Some(url) = self.strip().tabs().get(idx).map(|t| t.url.clone()) {
                        if url.starts_with("http://") || url.starts_with("https://") {
                            if let Ok(exe) = env::current_exe() {
                                if std::process::Command::new(exe)
                                    .args(["--new-window", &url])
                                    .spawn()
                                    .is_ok()
                                    && self.strip().tabs().len() > 1
                                {
                                    self.close_tab_and_webview(idx, true);
                                }
                            }
                        }
                    }
                }
                CMD_PIN => {
                    let _ = self.strip_mut().toggle_pin(idx);
                    invalidate_tab_bar(self.hwnd, self.width);
                }
                CMD_MUTE => {
                    if let Some(muted) = self.strip_mut().toggle_mute(idx) {
                        #[cfg(feature_webview2)]
                        if let Some(tid) = self.strip().tabs().get(idx).map(|t| t.id) {
                            if let Some(wvt) = self.wv_tabs.get(&tid) {
                                wvt.set_muted(muted);
                            }
                        }
                        let _ = muted;
                        invalidate_tab_bar(self.hwnd, self.width);
                    }
                }
                CMD_REOPEN => {
                    if let Some(tid) = self.strip_mut().reopen_closed() {
                        #[cfg(feature_webview2)]
                        self.ensure_tab_webview(tid);
                        let _ = tid;
                        self.sync_webviews();
                        self.sync_url_bar();
                        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
                    }
                }
                CMD_CLOSE_RIGHT => {
                    let ids: Vec<u64> = self.strip_mut().close_right(idx).into_iter().map(|t| t.id).collect();
                    if !ids.is_empty() {
                        self.drop_closed_ids(&ids);
                    }
                }
                CMD_CLOSE_OTHERS => {
                    let ids: Vec<u64> = self.strip_mut().close_others(idx).into_iter().map(|t| t.id).collect();
                    if !ids.is_empty() {
                        self.drop_closed_ids(&ids);
                    }
                }
                CMD_CLOSE => self.close_tab_and_webview(idx, true),
                _ => {}
            }
        }
    }
}

impl Drop for ShellState {
    fn drop(&mut self) {
        #[cfg(feature_webview2)]
        {
            self.wv_tabs.clear();
            self.wv_env = None;
        }
        if !self.edit_bg_brush.is_null() {
            unsafe { DeleteObject(self.edit_bg_brush) };
            self.edit_bg_brush = ptr::null_mut();
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_env_ready(ctx: *mut c_void, env: *mut c_void, hr: i32) {
    if ctx.is_null() || hr < 0 || env.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    state.wv_env = Some(unsafe { WebViewEnv::from_raw(env) });
    if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
        state.ensure_tab_webview(aid);
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_tab_ready(
    ctx: *mut c_void,
    tab_id: u64,
    ctrl: *mut c_void,
    wv: *mut c_void,
    hr: i32,
) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    state.wv_pending.remove(&tab_id);
    if hr < 0 || ctrl.is_null() || wv.is_null() {
        return;
    }
    let tab_obj = unsafe { WebViewTab::from_raw(ctrl, wv) };
    let exists = state.strips.iter().any(|s| s.tabs().iter().any(|t| t.id == tab_id));
    if !exists {
        drop(tab_obj);
        return;
    }
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        let z = state.store.get_zoom(&state.strips[wi].tabs()[ti].url);
        if (z - 1.0).abs() > 0.001 {
            tab_obj.set_zoom(z);
        }
        if state.strips[wi].tabs()[ti].muted {
            tab_obj.set_muted(true);
        }
    }
    state.wv_tabs.insert(tab_id, tab_obj);
    state.sync_webviews();
}

#[cfg(feature_webview2)]
extern "C" fn cb_title(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() || utf8.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let title = String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned();
    if let Some(target) = &state.smoke_target_title {
        if title == *target {
            state.smoke_matched_title = Some(title.clone());
        }
    }
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        state.strips[wi].set_title(ti, &title);
        let url = state.strips[wi].tabs()[ti].url.clone();
        state.store.record_visit(&title, &url);
        if wi == state.ws_idx {
            invalidate_tab_bar(state.hwnd, state.width);
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_source(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() || utf8.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let url = String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned();
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        state.strips[wi].set_url(ti, &url);
        if wi == state.ws_idx && ti == state.strips[wi].active_idx() {
            state.sync_url_bar();
            invalidate_chrome(state.hwnd, state.width, state.chrome_h());
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_new_win(ctx: *mut c_void, _tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() || utf8.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let url = String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned();
    let tid = state.strip_mut().add_tab(&url, &url, false, true, true);
    state.ensure_tab_webview(tid);
    state.sync_webviews();
    state.sync_url_bar();
    invalidate_chrome(state.hwnd, state.width, state.chrome_h());
}

#[cfg(feature_webview2)]
extern "C" fn cb_blocked(ctx: *mut c_void, _tab_id: u64) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    state.blocked_count = state.blocked_count.saturating_add(1);
    invalidate_chrome(state.hwnd, state.width, state.chrome_h());
}

#[cfg(feature_webview2)]
extern "C" fn cb_loading(ctx: *mut c_void, tab_id: u64, is_loading: i32) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        state.strips[wi].set_loading(ti, is_loading != 0);
        if wi == state.ws_idx {
            invalidate_tab_bar(state.hwnd, state.width);
        }
    }
}

fn invalidate_tab_bar(hwnd: *mut c_void, w: i32) {
    if hwnd.is_null() {
        return;
    }
    let rc = Rect { left: 0, top: 0, right: w.max(1), bottom: TAB_BAR_H };
    unsafe { InvalidateRect(hwnd, &rc, 0) };
}

fn invalidate_chrome(hwnd: *mut c_void, w: i32, ch: i32) {
    if hwnd.is_null() {
        return;
    }
    let rc = Rect { left: 0, top: 0, right: w.max(1), bottom: ch.max(TAB_BAR_H) };
    unsafe { InvalidateRect(hwnd, &rc, 0) };
}

unsafe fn apply_dwm_dark(hwnd: *mut c_void) {
    let dark = 1_i32;
    let caption = rgb(6, 7, 10) as i32;
    let text = rgb(243, 239, 230) as i32;
    DwmSetWindowAttribute(hwnd, 20, (&dark as *const i32).cast(), 4);
    DwmSetWindowAttribute(hwnd, 19, (&dark as *const i32).cast(), 4);
    DwmSetWindowAttribute(hwnd, 35, (&caption as *const i32).cast(), 4);
    DwmSetWindowAttribute(hwnd, 36, (&text as *const i32).cast(), 4);
}

unsafe fn draw_wide_text(hdc: *mut c_void, text: &str, mut rect: Rect, color: u32, flags: u32) {
    SetTextColor(hdc, color);
    let wide: Vec<u16> = text.encode_utf16().collect();
    DrawTextW(hdc, wide.as_ptr(), wide.len() as i32, &mut rect, flags);
}

unsafe extern "system" fn edit_proc(
    hwnd: *mut c_void,
    msg: u32,
    w_param: usize,
    l_param: isize,
) -> isize {
    let parent = GetParent(hwnd);
    let ptr_state = if parent.is_null() {
        ptr::null_mut()
    } else {
        GetWindowLongPtrW(parent, GWLP_USERDATA) as *mut ShellState
    };
    if !ptr_state.is_null() {
        let state = &mut *ptr_state;
        if msg == WM_KEYDOWN && w_param == VK_RETURN {
            let len = GetWindowTextLengthW(hwnd);
            if len > 0 {
                let mut buf = vec![0_u16; (len + 1) as usize];
                let got = GetWindowTextW(hwnd, buf.as_mut_ptr(), len + 1);
                if got > 0 {
                    let raw = String::from_utf16_lossy(&buf[..got as usize]);
                    state.navigate_active(&raw);
                }
            }
            return 0;
        }
        if msg == WM_CHAR && w_param == VK_RETURN {
            return 0;
        }
        if let Some(orig) = state.orig_edit_proc {
            return CallWindowProcW(orig, hwnd, msg, w_param, l_param);
        }
    }
    DefWindowProcW(hwnd, msg, w_param, l_param)
}

unsafe extern "system" fn find_proc(
    hwnd: *mut c_void,
    msg: u32,
    w_param: usize,
    l_param: isize,
) -> isize {
    let parent = GetParent(hwnd);
    let ptr_state = if parent.is_null() {
        ptr::null_mut()
    } else {
        GetWindowLongPtrW(parent, GWLP_USERDATA) as *mut ShellState
    };
    if !ptr_state.is_null() {
        let state = &mut *ptr_state;
        if msg == WM_KEYDOWN && w_param == VK_RETURN {
            let shift = (GetKeyState(VK_SHIFT) as u16 & 0x8000) != 0;
            state.run_find_direction(if shift { -1 } else { 1 });
            return 0;
        }
        if msg == WM_KEYDOWN && w_param == VK_ESCAPE {
            state.toggle_find(false);
            return 0;
        }
        if msg == WM_CHAR && (w_param == VK_RETURN || w_param == VK_ESCAPE) {
            return 0;
        }
        if let Some(orig) = state.orig_find_proc {
            return CallWindowProcW(orig, hwnd, msg, w_param, l_param);
        }
    }
    DefWindowProcW(hwnd, msg, w_param, l_param)
}

unsafe extern "system" fn pal_proc(
    hwnd: *mut c_void,
    msg: u32,
    w_param: usize,
    l_param: isize,
) -> isize {
    let parent = GetParent(hwnd);
    let ptr_state = if parent.is_null() {
        ptr::null_mut()
    } else {
        GetWindowLongPtrW(parent, GWLP_USERDATA) as *mut ShellState
    };
    if !ptr_state.is_null() {
        let state = &mut *ptr_state;
        if msg == WM_KEYDOWN {
            if w_param == VK_ESCAPE {
                state.toggle_palette(false);
                return 0;
            }
            if w_param == VK_RETURN {
                state.accept_palette();
                return 0;
            }
            if w_param == VK_DOWN || w_param == VK_UP {
                let cnt = SendMessageW(state.pal_list, LB_GETCOUNT, 0, 0) as i32;
                if cnt > 0 {
                    let cur = SendMessageW(state.pal_list, LB_GETCURSEL, 0, 0) as i32;
                    let next = if w_param == VK_DOWN {
                        (cur + 1).min(cnt - 1)
                    } else {
                        (cur - 1).max(0)
                    };
                    SendMessageW(state.pal_list, LB_SETCURSEL, next as usize, 0);
                }
                return 0;
            }
        }
        if msg == WM_CHAR && (w_param == VK_RETURN || w_param == VK_ESCAPE) {
            return 0;
        }
        if let Some(orig) = state.orig_pal_proc {
            return CallWindowProcW(orig, hwnd, msg, w_param, l_param);
        }
    }
    DefWindowProcW(hwnd, msg, w_param, l_param)
}

fn tab_strip_x(x: i32) -> i32 {
    x - WS_PILLS_W
}

unsafe fn paint_shell(hwnd: *mut c_void, state: &mut ShellState) {
    let mut ps = std::mem::zeroed::<PaintStruct>();
    let hdc = BeginPaint(hwnd, &mut ps);
    let mut client = Rect::default();
    GetClientRect(hwnd, &mut client);
    let cw = (client.right - client.left).max(1);
    let ch = (client.bottom - client.top).max(1);
    state.width = cw;
    state.height = ch;
    let chrome_h = state.chrome_h();

    let mem_dc = CreateCompatibleDC(hdc);
    let bmp = CreateCompatibleBitmap(hdc, cw, chrome_h);
    let old_obj = SelectObject(mem_dc, bmp);

    let br_bg = CreateSolidBrush(rgb(6, 7, 10));
    let br_nav = CreateSolidBrush(rgb(13, 16, 23));
    let br_tab = CreateSolidBrush(rgb(16, 20, 28));
    let br_hover = CreateSolidBrush(rgb(28, 33, 46));
    let br_active = CreateSolidBrush(rgb(36, 30, 18));
    let br_accent = CreateSolidBrush(state.ws_accent());
    let br_cyan = CreateSolidBrush(rgb(56, 189, 248));
    let br_border = CreateSolidBrush(rgb(38, 42, 54));

    // 1. Tab bar (y = 0..TAB_BAR_H)
    let bar_rc = Rect { left: 0, top: 0, right: cw, bottom: TAB_BAR_H };
    FillRect(mem_dc, &bar_rc, br_bg);
    SetBkMode(mem_dc, TRANSPARENT);

    // Workspace switcher pills (P / T / D)
    for (wi, (_wid, glyph, col)) in WORKSPACES.iter().enumerate() {
        let px0 = 6 + (wi as i32) * 30;
        let prc = Rect { left: px0, top: 6, right: px0 + 27, bottom: TAB_BAR_H - 4 };
        FillRect(mem_dc, &prc, if wi == state.ws_idx { br_active } else { br_tab });
        if wi == state.ws_idx {
            let line_br = CreateSolidBrush(*col);
            let lrc = Rect { left: px0, top: TAB_BAR_H - 6, right: px0 + 27, bottom: TAB_BAR_H - 4 };
            FillRect(mem_dc, &lrc, line_br);
            DeleteObject(line_br);
        }
        draw_wide_text(mem_dc, glyph, prc, if wi == state.ws_idx { *col } else { rgb(140, 148, 166) }, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
    }

    let avail_w = state.tab_bar_avail_w();
    let accent_col = state.ws_accent();
    let (widths, _overflow) = state.strip_mut().compute_widths(avail_w);
    let active_idx = state.strip().active_idx();
    let can_close = state.strip().tabs().len() > 1;
    let mut x = WS_PILLS_W + 8 - state.strip().scroll_x;
    let mut drop_x: Option<i32> = None;

    for (idx, (tab, w)) in state.strip().tabs().iter().zip(widths.iter()).enumerate() {
        let is_cur = idx == active_idx;
        let is_hov = state.hover_tab == Some(idx);
        let tab_rc = Rect { left: x, top: 6, right: x + *w, bottom: TAB_BAR_H - 2 };
        FillRect(mem_dc, &tab_rc, if is_cur { br_active } else if is_hov { br_hover } else { br_tab });
        if tab.loading {
            let acc_rc = Rect { left: x, top: 6, right: x + *w, bottom: 8 };
            FillRect(mem_dc, &acc_rc, br_cyan);
        } else if is_cur {
            let acc_rc = Rect { left: x, top: 6, right: x + *w, bottom: 8 };
            FillRect(mem_dc, &acc_rc, br_accent);
        }
        if state.dragging && state.drag_dst == Some(idx) {
            drop_x = Some(x - 2);
        }
        let fg = if is_cur { accent_col } else { rgb(175, 182, 198) };
        if tab.pinned {
            draw_wide_text(mem_dc, if tab.muted { "M" } else { "PIN" }, tab_rc, fg, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        } else {
            let label = if tab.muted {
                format!("[M] {}", tab.title)
            } else {
                tab.title.clone()
            };
            let tr = Rect {
                left: x + 10,
                top: 6,
                right: (x + *w - if can_close { 24 } else { 8 }).max(x + 12),
                bottom: TAB_BAR_H - 2,
            };
            draw_wide_text(mem_dc, &label, tr, fg, DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS);
            if can_close {
                let xr = Rect { left: x + *w - 22, top: 6, right: x + *w - 2, bottom: TAB_BAR_H - 2 };
                draw_wide_text(mem_dc, "×", xr, rgb(145, 152, 170), DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            }
        }
        x += *w + state.strip().gap;
    }

    if let Some(dx) = drop_x {
        let ind = Rect { left: dx, top: 4, right: dx + 3, bottom: TAB_BAR_H - 2 };
        FillRect(mem_dc, &ind, br_accent);
    }

    let plus_x = x.min(cw - state.strip().new_tab_w - 6).max(WS_PILLS_W + 8);
    let plus_rc = Rect { left: plus_x, top: 6, right: plus_x + state.strip().new_tab_w, bottom: TAB_BAR_H - 2 };
    FillRect(mem_dc, &plus_rc, br_tab);
    draw_wide_text(mem_dc, "+", plus_rc, accent_col, DT_CENTER | DT_VCENTER | DT_SINGLELINE);

    // 2. Nav bar (y = TAB_BAR_H..TAB_BAR_H+NAV_BAR_H)
    let nav_rc = Rect { left: 0, top: TAB_BAR_H, right: cw, bottom: TAB_BAR_H + NAV_BAR_H };
    FillRect(mem_dc, &nav_rc, br_nav);
    let nav_btns = [(8, 36, "←"), (40, 68, "→"), (72, 104, "↻")];
    for (lx, rx, glyph) in nav_btns {
        let rc = Rect { left: lx, top: TAB_BAR_H + 5, right: rx, bottom: TAB_BAR_H + NAV_BAR_H - 5 };
        FillRect(mem_dc, &rc, br_tab);
        draw_wide_text(mem_dc, glyph, rc, rgb(243, 239, 230), DT_CENTER | DT_VCENTER | DT_SINGLELINE);
    }

    let is_bm = state
        .strip()
        .active_tab()
        .is_some_and(|t| state.store.is_bookmarked(state.ws_id(), &t.url));
    let star_rc = Rect { left: cw - 148, top: TAB_BAR_H + 5, right: cw - 116, bottom: TAB_BAR_H + NAV_BAR_H - 5 };
    FillRect(mem_dc, &star_rc, br_tab);
    draw_wide_text(
        mem_dc,
        if is_bm { "★" } else { "☆" },
        star_rc,
        if is_bm { accent_col } else { rgb(145, 152, 170) },
        DT_CENTER | DT_VCENTER | DT_SINGLELINE,
    );

    let shield_rc = Rect { left: cw - 110, top: TAB_BAR_H + 5, right: cw - 8, bottom: TAB_BAR_H + NAV_BAR_H - 5 };
    FillRect(mem_dc, &shield_rc, br_tab);
    draw_wide_text(
        mem_dc,
        &format!("SHIELD {}", state.blocked_count),
        shield_rc,
        rgb(52, 211, 153),
        DT_CENTER | DT_VCENTER | DT_SINGLELINE,
    );

    // 3. Bookmarks bar (optional)
    let mut y_cur = TAB_BAR_H + NAV_BAR_H;
    if state.show_bookmarks {
        let bm_rc = Rect { left: 0, top: y_cur, right: cw, bottom: y_cur + BM_BAR_H };
        FillRect(mem_dc, &bm_rc, br_bg);
        let mut bx = 8;
        if let Some(list) = state.store.bookmarks.get(state.ws_id()) {
            for bm in list.iter().take(12) {
                let bw = ((bm.title.chars().count() as i32) * 7 + 22).clamp(64, 150);
                if bx + bw > cw - 8 {
                    break;
                }
                let rc = Rect { left: bx, top: y_cur + 3, right: bx + bw, bottom: y_cur + BM_BAR_H - 3 };
                FillRect(mem_dc, &rc, br_tab);
                draw_wide_text(mem_dc, &bm.title, rc, accent_col, DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS);
                bx += bw + 6;
            }
        }
        y_cur += BM_BAR_H;
    }

    // 4. Find bar (optional)
    if state.show_find {
        let f_rc = Rect { left: 0, top: y_cur, right: cw, bottom: y_cur + FIND_BAR_H };
        FillRect(mem_dc, &f_rc, br_nav);
        let lbl_rc = Rect { left: 8, top: y_cur, right: 60, bottom: y_cur + FIND_BAR_H };
        draw_wide_text(mem_dc, "Find:", lbl_rc, rgb(175, 182, 198), DT_LEFT | DT_VCENTER | DT_SINGLELINE);
        let prev_rc = Rect { left: cw - 110, top: y_cur + 4, right: cw - 78, bottom: y_cur + FIND_BAR_H - 4 };
        let next_rc = Rect { left: cw - 74, top: y_cur + 4, right: cw - 42, bottom: y_cur + FIND_BAR_H - 4 };
        let cls_rc = Rect { left: cw - 38, top: y_cur + 4, right: cw - 8, bottom: y_cur + FIND_BAR_H - 4 };
        FillRect(mem_dc, &prev_rc, br_tab);
        FillRect(mem_dc, &next_rc, br_tab);
        FillRect(mem_dc, &cls_rc, br_tab);
        draw_wide_text(mem_dc, "↑", prev_rc, rgb(243, 239, 230), DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        draw_wide_text(mem_dc, "↓", next_rc, rgb(243, 239, 230), DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        draw_wide_text(mem_dc, "×", cls_rc, rgb(242, 201, 125), DT_CENTER | DT_VCENTER | DT_SINGLELINE);
    }

    let sep_rc = Rect { left: 0, top: chrome_h - 1, right: cw, bottom: chrome_h };
    FillRect(mem_dc, &sep_rc, br_border);

    BitBlt(hdc, 0, 0, cw, chrome_h, mem_dc, 0, 0, SRCCOPY);

    // 5. XL-Engine P2 Layout fallback viewport when WebView2 controller isn't attached yet
    #[cfg(feature_webview2)]
    let has_active_wv = state
        .strip()
        .active_tab()
        .is_some_and(|t| state.wv_tabs.contains_key(&t.id));
    #[cfg(not(feature_webview2))]
    let has_active_wv = false;

    if !has_active_wv && ch > chrome_h {
        state.render_fallback_viewport();
        let vh = ch - chrome_h;
        let bmi = BitmapInfo {
            bmi_header: BitmapInfoHeader {
                bi_size: std::mem::size_of::<BitmapInfoHeader>() as u32,
                bi_width: cw,
                bi_height: -vh,
                bi_planes: 1,
                bi_bit_count: 32,
                bi_compression: 0,
                bi_size_image: 0,
                bi_x_pels_per_meter: 0,
                bi_y_pels_per_meter: 0,
                bi_clr_used: 0,
                bi_clr_important: 0,
            },
            bmi_colors: [0],
        };
        StretchDIBits(
            hdc,
            0,
            chrome_h,
            cw,
            vh,
            0,
            0,
            cw,
            vh,
            state.viewport_fb.as_ptr().cast(),
            &bmi,
            DIB_RGB_COLORS,
            SRCCOPY,
        );
    }

    SelectObject(mem_dc, old_obj);
    DeleteObject(bmp);
    DeleteDC(mem_dc);
    DeleteObject(br_bg);
    DeleteObject(br_nav);
    DeleteObject(br_tab);
    DeleteObject(br_hover);
    DeleteObject(br_active);
    DeleteObject(br_accent);
    DeleteObject(br_cyan);
    DeleteObject(br_border);
    EndPaint(hwnd, &ps);
}

fn lparam_xy(l_param: isize) -> (i32, i32) {
    let x = (l_param & 0xFFFF) as i16 as i32;
    let y = ((l_param >> 16) & 0xFFFF) as i16 as i32;
    (x, y)
}

unsafe extern "system" fn wnd_proc(
    hwnd: *mut c_void,
    msg: u32,
    w_param: usize,
    l_param: isize,
) -> isize {
    let ptr_state = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut ShellState;
    if ptr_state.is_null() {
        return DefWindowProcW(hwnd, msg, w_param, l_param);
    }
    let state = &mut *ptr_state;
    match msg {
        WM_ERASEBKGND => 1,
        WM_CTLCOLOREDIT | WM_CTLCOLORLISTBOX => {
            let hdc = w_param as *mut c_void;
            SetTextColor(hdc, rgb(243, 239, 230));
            SetBkColor(hdc, rgb(10, 12, 18));
            state.edit_bg_brush as isize
        }
        WM_COMMAND => {
            let code = (w_param >> 16) & 0xFFFF;
            let ctrl_hwnd = l_param as *mut c_void;
            if code == EN_CHANGE && !state.pal_edit.is_null() && ctrl_hwnd == state.pal_edit && state.show_palette {
                let len = GetWindowTextLengthW(state.pal_edit);
                let q = if len > 0 {
                    let mut buf = vec![0_u16; (len + 1) as usize];
                    let got = GetWindowTextW(state.pal_edit, buf.as_mut_ptr(), len + 1);
                    if got > 0 {
                        String::from_utf16_lossy(&buf[..got as usize])
                    } else {
                        String::new()
                    }
                } else {
                    String::new()
                };
                state.refresh_palette(&q);
            }
            0
        }
        WM_SIZE => {
            let mut rc = Rect::default();
            GetClientRect(hwnd, &mut rc);
            state.width = (rc.right - rc.left).max(1);
            state.height = (rc.bottom - rc.top).max(1);
            state.layout_children();
            invalidate_chrome(hwnd, state.width, state.chrome_h());
            0
        }
        WM_PAINT => {
            paint_shell(hwnd, state);
            0
        }
        WM_MOUSEMOVE => {
            if !state.tracking_leave {
                let mut tme = TrackMouseEvent {
                    cb_size: std::mem::size_of::<TrackMouseEvent>() as u32,
                    dw_flags: TME_LEAVE,
                    hwnd_track: hwnd,
                    dw_hover_time: 0,
                };
                TrackMouseEvent(&mut tme);
                state.tracking_leave = true;
            }
            let (x, y) = lparam_xy(l_param);
            let avail = state.tab_bar_avail_w();
            let new_hov = if x >= WS_PILLS_W {
                match state.strip_mut().hit_test(tab_strip_x(x), y, avail, TAB_BAR_H) {
                    TabHit::Select(i) | TabHit::Close(i) => Some(i),
                    _ => None,
                }
            } else {
                None
            };
            if state.drag_src.is_some() && (x - state.drag_start_x).abs() > 6 {
                state.dragging = true;
                state.drag_dst = new_hov;
                invalidate_tab_bar(hwnd, state.width);
            } else if new_hov != state.hover_tab {
                state.hover_tab = new_hov;
                invalidate_tab_bar(hwnd, state.width);
            }
            0
        }
        WM_MOUSELEAVE => {
            state.tracking_leave = false;
            state.hover_tab = None;
            state.drag_src = None;
            state.drag_dst = None;
            state.dragging = false;
            state.strip_mut().unlock_width();
            invalidate_tab_bar(hwnd, state.width);
            0
        }
        WM_LBUTTONDOWN => {
            let (x, y) = lparam_xy(l_param);
            if y < TAB_BAR_H && x >= WS_PILLS_W {
                let avail = state.tab_bar_avail_w();
                if let TabHit::Select(i) = state.strip_mut().hit_test(tab_strip_x(x), y, avail, TAB_BAR_H) {
                    state.drag_src = Some(i);
                    state.drag_dst = Some(i);
                    state.drag_start_x = x;
                    state.dragging = false;
                }
            }
            0
        }
        WM_LBUTTONUP => {
            let (x, y) = lparam_xy(l_param);
            if state.dragging {
                if let (Some(src), Some(dst)) = (state.drag_src, state.drag_dst) {
                    state.strip_mut().reorder(src, dst);
                }
                state.drag_src = None;
                state.drag_dst = None;
                state.dragging = false;
                invalidate_tab_bar(hwnd, state.width);
                return 0;
            }
            state.drag_src = None;
            state.drag_dst = None;

            // Workspace pills click
            if y < TAB_BAR_H && x < WS_PILLS_W {
                let wi = ((x - 6) / 30).clamp(0, (WORKSPACES.len() - 1) as i32) as usize;
                state.switch_workspace(wi);
                return 0;
            }
            // Nav bar click
            if (TAB_BAR_H..TAB_BAR_H + NAV_BAR_H).contains(&y) {
                if x >= state.width - 148 && x < state.width - 116 {
                    if let Some(tab) = state.strip().active_tab() {
                        let (t, u) = (tab.title.clone(), tab.url.clone());
                        state.store.toggle_bookmark(state.ws_id(), &t, &u);
                        invalidate_chrome(hwnd, state.width, state.chrome_h());
                    }
                    return 0;
                }
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        if (8..36).contains(&x) {
                            wvt.go_back();
                        } else if (40..68).contains(&x) {
                            wvt.go_forward();
                        } else if (72..104).contains(&x) {
                            wvt.reload();
                        }
                    }
                }
                return 0;
            }
            // Bookmarks bar click
            let bm_top = TAB_BAR_H + NAV_BAR_H;
            if state.show_bookmarks && (bm_top..bm_top + BM_BAR_H).contains(&y) {
                let mut bx = 8;
                let clicked_url = state.store.bookmarks.get(state.ws_id()).and_then(|list| {
                    for bm in list.iter().take(12) {
                        let bw = ((bm.title.chars().count() as i32) * 7 + 22).clamp(64, 150);
                        if x >= bx && x < bx + bw {
                            return Some(bm.url.clone());
                        }
                        bx += bw + 6;
                    }
                    None
                });
                if let Some(u) = clicked_url {
                    state.navigate_active(&u);
                }
                return 0;
            }
            // Find bar buttons click
            let fy = state.find_bar_y();
            if state.show_find && (fy..fy + FIND_BAR_H).contains(&y) {
                if x >= state.width - 110 && x < state.width - 78 {
                    state.run_find_direction(-1);
                } else if x >= state.width - 74 && x < state.width - 42 {
                    state.run_find_direction(1);
                } else if x >= state.width - 38 && x < state.width - 8 {
                    state.toggle_find(false);
                }
                return 0;
            }
            // Tab bar click
            let avail = state.tab_bar_avail_w();
            match state.strip_mut().hit_test(tab_strip_x(x), y, avail, TAB_BAR_H) {
                TabHit::Select(i) => {
                    state.strip_mut().select(i);
                    #[cfg(feature_webview2)]
                    if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                        state.ensure_tab_webview(aid);
                    }
                    state.sync_webviews();
                    state.sync_url_bar();
                    invalidate_chrome(hwnd, state.width, state.chrome_h());
                }
                TabHit::Close(i) => state.close_tab_and_webview(i, true),
                TabHit::NewTab => {
                    let tid = state.strip_mut().add_tab("New Tab", "https://github.com/bahira/xeno-browser", false, false, true);
                    #[cfg(feature_webview2)]
                    state.ensure_tab_webview(tid);
                    let _ = tid;
                    state.sync_webviews();
                    state.sync_url_bar();
                    invalidate_chrome(hwnd, state.width, state.chrome_h());
                }
                TabHit::None => {}
            }
            0
        }
        WM_RBUTTONUP => {
            let (x, y) = lparam_xy(l_param);
            if y < TAB_BAR_H && x >= WS_PILLS_W {
                let avail = state.tab_bar_avail_w();
                let hit = match state.strip_mut().hit_test(tab_strip_x(x), y, avail, TAB_BAR_H) {
                    TabHit::Select(i) | TabHit::Close(i) => Some(i),
                    _ => None,
                };
                if let Some(i) = hit {
                    state.show_tab_context_menu(i);
                }
            }
            0
        }
        WM_MBUTTONDOWN => {
            let (x, y) = lparam_xy(l_param);
            let avail = state.tab_bar_avail_w();
            let idx = if x >= WS_PILLS_W {
                match state.strip_mut().hit_test(tab_strip_x(x), y, avail, TAB_BAR_H) {
                    TabHit::Select(i) | TabHit::Close(i) => Some(i),
                    _ => None,
                }
            } else {
                None
            };
            state.strip_mut().middle_down(idx);
            0
        }
        WM_MBUTTONUP => {
            let (x, y) = lparam_xy(l_param);
            let avail = state.tab_bar_avail_w();
            let idx = if x >= WS_PILLS_W {
                match state.strip_mut().hit_test(tab_strip_x(x), y, avail, TAB_BAR_H) {
                    TabHit::Select(i) | TabHit::Close(i) => Some(i),
                    _ => None,
                }
            } else {
                None
            };
            if let Some(closed) = state.strip_mut().middle_up(idx) {
                state.drop_closed_ids(&[closed.id]);
            }
            0
        }
        WM_MOUSEWHEEL => {
            let delta = ((w_param >> 16) & 0xFFFF) as i16 as i32;
            state.strip_mut().scroll_x = (state.strip().scroll_x + if delta > 0 { -96 } else { 96 }).max(0);
            invalidate_tab_bar(hwnd, state.width);
            0
        }
        WM_SYSKEYDOWN => {
            let alt = (GetKeyState(VK_MENU) as u16 & 0x8000) != 0;
            if alt && (w_param == VK_LEFT || w_param == VK_RIGHT) {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        if w_param == VK_LEFT {
                            wvt.go_back();
                        } else {
                            wvt.go_forward();
                        }
                    }
                }
                return 0;
            }
            DefWindowProcW(hwnd, msg, w_param, l_param)
        }
        WM_KEYDOWN => {
            let ctrl = (GetKeyState(VK_CONTROL) as u16 & 0x8000) != 0;
            let shift = (GetKeyState(VK_SHIFT) as u16 & 0x8000) != 0;
            if w_param == VK_F11 {
                state.toggle_fullscreen();
            } else if w_param == VK_F12 {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        wvt.open_devtools();
                    }
                }
            } else if w_param == VK_F5 || (ctrl && w_param == VK_R) {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        wvt.reload();
                    }
                }
            } else if ctrl && shift && w_param == VK_T {
                if let Some(tid) = state.strip_mut().reopen_closed() {
                    #[cfg(feature_webview2)]
                    state.ensure_tab_webview(tid);
                    let _ = tid;
                    state.sync_webviews();
                    state.sync_url_bar();
                    invalidate_chrome(hwnd, state.width, state.chrome_h());
                }
            } else if ctrl && shift && w_param == VK_B {
                state.show_bookmarks = !state.show_bookmarks;
                state.layout_children();
                invalidate_chrome(hwnd, state.width, state.chrome_h());
            } else if ctrl && w_param == VK_T {
                let tid = state.strip_mut().add_tab("New Tab", "https://github.com/bahira/xeno-browser", false, false, true);
                #[cfg(feature_webview2)]
                state.ensure_tab_webview(tid);
                let _ = tid;
                state.sync_webviews();
                state.sync_url_bar();
                invalidate_chrome(hwnd, state.width, state.chrome_h());
            } else if ctrl && w_param == VK_W {
                state.close_tab_and_webview(state.strip().active_idx(), false);
            } else if ctrl && w_param == VK_L && !state.url_edit.is_null() {
                SetFocus(state.url_edit);
                SendMessageW(state.url_edit, EM_SETSEL, 0, -1);
            } else if ctrl && w_param == VK_K {
                state.toggle_palette(!state.show_palette);
            } else if ctrl && w_param == VK_F {
                state.toggle_find(!state.show_find);
            } else if ctrl && w_param == VK_D {
                if let Some(tab) = state.strip().active_tab() {
                    let (t, u) = (tab.title.clone(), tab.url.clone());
                    state.store.toggle_bookmark(state.ws_id(), &t, &u);
                    invalidate_chrome(hwnd, state.width, state.chrome_h());
                }
            } else if ctrl && w_param == VK_M {
                let aidx = state.strip().active_idx();
                if let Some(muted) = state.strip_mut().toggle_mute(aidx) {
                    #[cfg(feature_webview2)]
                    if let Some(tid) = state.strip().active_tab().map(|t| t.id) {
                        if let Some(wvt) = state.wv_tabs.get(&tid) {
                            wvt.set_muted(muted);
                        }
                    }
                    let _ = muted;
                    invalidate_tab_bar(hwnd, state.width);
                }
            } else if ctrl && (w_param == VK_OEM_PLUS || w_param == VK_ADD) {
                state.adjust_zoom(0.1, false);
            } else if ctrl && (w_param == VK_OEM_MINUS || w_param == VK_SUBTRACT) {
                state.adjust_zoom(-0.1, false);
            } else if ctrl && (w_param == VK_0 || w_param == VK_NUMPAD0) {
                state.adjust_zoom(0.0, true);
            } else if ctrl && w_param == VK_TAB && !state.strip().tabs().is_empty() {
                let len = state.strip().tabs().len();
                let next = if shift {
                    (state.strip().active_idx() + len - 1) % len
                } else {
                    (state.strip().active_idx() + 1) % len
                };
                state.strip_mut().select(next);
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    state.ensure_tab_webview(aid);
                }
                state.sync_webviews();
                state.sync_url_bar();
                invalidate_chrome(hwnd, state.width, state.chrome_h());
            } else if ctrl && (VK_1..=VK_9).contains(&w_param) && !state.strip().tabs().is_empty() {
                let len = state.strip().tabs().len();
                let target = if w_param == VK_9 {
                    len - 1
                } else {
                    (w_param - VK_1).min(len - 1)
                };
                state.strip_mut().select(target);
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    state.ensure_tab_webview(aid);
                }
                state.sync_webviews();
                state.sync_url_bar();
                invalidate_chrome(hwnd, state.width, state.chrome_h());
            } else if w_param == VK_ESCAPE {
                if state.show_palette {
                    state.toggle_palette(false);
                } else if state.show_find {
                    state.toggle_find(false);
                } else {
                    #[cfg(feature_webview2)]
                    if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                        if let Some(wvt) = state.wv_tabs.get(&aid) {
                            wvt.stop();
                        }
                    }
                }
            }
            0
        }
        WM_DESTROY => {
            state.save_session();
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, w_param, l_param),
    }
}

unsafe fn create_host_window(
    smoke_mode: bool,
    profile_dir: PathBuf,
    initial_tabs: Vec<(&str, &str, bool, bool)>,
) -> Result<(*mut c_void, Box<ShellState>), &'static str> {
    SetProcessDpiAwarenessContext(-4);
    let h_inst = GetModuleHandleW(ptr::null());
    let cls_name = to_wide_nul("XenoRustShellClass");
    let wc = WndClassW {
        style: CS_HREDRAW | CS_VREDRAW,
        lpfn_wnd_proc: Some(wnd_proc),
        cb_cls_extra: 0,
        cb_wnd_extra: 0,
        h_instance: h_inst,
        h_icon: ptr::null_mut(),
        h_cursor: LoadCursorW(ptr::null_mut(), IDC_ARROW),
        h_br_background: ptr::null_mut(),
        lpsz_menu_name: ptr::null(),
        lpsz_class_name: cls_name.as_ptr(),
    };
    let _ = RegisterClassW(&wc);
    let title = to_wide_nul("XENO-Browser Native Rust + WebView2 (v7.2.0)");
    let (x, y, w, h) = if smoke_mode { (-32000, -32000, 1080, 680) } else { (100, 80, 1280, 820) };
    let hwnd = CreateWindowExW(
        0,
        cls_name.as_ptr(),
        title.as_ptr(),
        WS_OVERLAPPEDWINDOW | WS_VISIBLE,
        x,
        y,
        w,
        h,
        ptr::null_mut(),
        ptr::null_mut(),
        h_inst,
        ptr::null_mut(),
    );
    if hwnd.is_null() {
        return Err("CreateWindowExW failed");
    }

    let mut state = Box::new(ShellState::new(w, h, profile_dir, initial_tabs));
    state.hwnd = hwnd;

    let edit_cls = to_wide_nul("EDIT");
    let empty = to_wide_nul("");
    let (ex, ey, ew, eh) = state.url_bar_rect();
    let url_edit = CreateWindowExW(
        0,
        edit_cls.as_ptr(),
        empty.as_ptr(),
        WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
        ex,
        ey,
        ew,
        eh,
        hwnd,
        ptr::null_mut(),
        h_inst,
        ptr::null_mut(),
    );
    state.url_edit = url_edit;
    if !url_edit.is_null() {
        let prev = GetWindowLongPtrW(url_edit, GWLP_WNDPROC);
        if prev != 0 {
            let fn_ptr: WndProcFn = std::mem::transmute(prev);
            state.orig_edit_proc = Some(fn_ptr);
            SetWindowLongPtrW(url_edit, GWLP_WNDPROC, edit_proc as *const () as isize);
        }
    }

    let find_edit = CreateWindowExW(
        0,
        edit_cls.as_ptr(),
        empty.as_ptr(),
        WS_CHILD | WS_BORDER | ES_AUTOHSCROLL,
        64,
        state.find_bar_y() + 4,
        240,
        FIND_BAR_H - 8,
        hwnd,
        ptr::null_mut(),
        h_inst,
        ptr::null_mut(),
    );
    state.find_edit = find_edit;
    if !find_edit.is_null() {
        let prev = GetWindowLongPtrW(find_edit, GWLP_WNDPROC);
        if prev != 0 {
            let fn_ptr: WndProcFn = std::mem::transmute(prev);
            state.orig_find_proc = Some(fn_ptr);
            SetWindowLongPtrW(find_edit, GWLP_WNDPROC, find_proc as *const () as isize);
        }
    }

    let pal_edit = CreateWindowExW(
        0,
        edit_cls.as_ptr(),
        empty.as_ptr(),
        WS_CHILD | WS_BORDER | ES_AUTOHSCROLL,
        240,
        84,
        520,
        28,
        hwnd,
        ptr::null_mut(),
        h_inst,
        ptr::null_mut(),
    );
    state.pal_edit = pal_edit;
    if !pal_edit.is_null() {
        let prev = GetWindowLongPtrW(pal_edit, GWLP_WNDPROC);
        if prev != 0 {
            let fn_ptr: WndProcFn = std::mem::transmute(prev);
            state.orig_pal_proc = Some(fn_ptr);
            SetWindowLongPtrW(pal_edit, GWLP_WNDPROC, pal_proc as *const () as isize);
        }
    }

    let lb_cls = to_wide_nul("LISTBOX");
    let pal_list = CreateWindowExW(
        0,
        lb_cls.as_ptr(),
        empty.as_ptr(),
        WS_CHILD | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
        240,
        114,
        520,
        220,
        hwnd,
        ptr::null_mut(),
        h_inst,
        ptr::null_mut(),
    );
    state.pal_list = pal_list;

    SetWindowLongPtrW(hwnd, GWLP_USERDATA, (&mut *state as *mut ShellState) as isize);
    state.sync_url_bar();
    apply_dwm_dark(hwnd);
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);
    Ok((hwnd, state))
}

pub fn run_shell(smoke_mode: bool, portable: bool, open_url: Option<&str>) -> Result<(), &'static str> {
    let profile_dir = if smoke_mode {
        env::temp_dir().join(format!("xeno_rs_gui_smoke_{}", std::process::id()))
    } else {
        default_profile_dir(portable)
    };
    let tabs = vec![
        ("Pin", "https://github.com/bahira/xeno", true, false),
        ("Left", "https://news.ycombinator.com", false, false),
        ("XENO-Browser", "https://github.com/bahira/xeno-browser", false, true),
        ("MDN Docs", "https://developer.mozilla.org", false, false),
    ];
    unsafe {
        let (hwnd, mut state) = create_host_window(smoke_mode, profile_dir.clone(), tabs)?;
        if smoke_mode {
            let active_id = state.strip().active_tab().map(|t| t.id).unwrap_or(0);
            let avail = state.tab_bar_avail_w();
            let (widths, _) = state.strip_mut().compute_widths(avail);
            let left_center_x = WS_PILLS_W + 8 + widths[0] + state.strip().gap + widths[1] / 2;
            let lp = (left_center_x as isize) | (16_isize << 16);
            wnd_proc(hwnd, WM_MBUTTONDOWN, 0, lp);
            wnd_proc(hwnd, WM_MBUTTONUP, 0, lp);
            let stayed_on_active = state.strip().active_tab().map(|t| t.id) == Some(active_id);
            let width_locked = state.strip().locked_normal_width().is_some();
            wnd_proc(hwnd, WM_MOUSELEAVE, 0, 0);
            let width_unlocked = state.strip().locked_normal_width().is_none();

            // Verify reopen, workspace switch, find toggle, and P2 layout fallback paint.
            let reopened = state.strip_mut().reopen_closed().is_some();
            state.switch_workspace(2);
            let ws_ok = state.ws_id() == "dev";
            state.switch_workspace(0);
            state.toggle_find(true);
            let find_on = state.show_find;
            state.toggle_find(false);
            state.toggle_palette(true);
            let pal_on = state.show_palette && !state.pal_items.is_empty();
            state.toggle_palette(false);
            state.render_fallback_viewport();
            let fb_ok = !state.viewport_fb.is_empty();

            SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
            drop(state);
            DestroyWindow(hwnd);
            let _ = fs::remove_dir_all(&profile_dir);
            if !stayed_on_active || !width_locked || !width_unlocked || !reopened || !ws_ok || !find_on || !pal_on || !fb_ok {
                return Err("smoke invariant failed");
            }
            return Ok(());
        }

        // Restore saved session when available, and open any CLI URL on top.
        let saved = state.store.load_session();
        if !saved.is_empty() {
            for (wi, (ws_id, _, _)) in WORKSPACES.iter().enumerate() {
                let ws_saved: Vec<&SessionTab> = saved.iter().filter(|t| t.ws_id == *ws_id).collect();
                if !ws_saved.is_empty() {
                    let mut restored = TabStrip::new();
                    for t in ws_saved {
                        restored.add_tab(&t.title, &t.url, t.pinned, false, t.active);
                    }
                    state.strips[wi] = restored;
                }
            }
            state.sync_url_bar();
        }
        if let Some(u) = open_url {
            if !u.trim().is_empty() {
                let norm = normalize_url(u);
                state.strip_mut().add_tab(&norm, &norm, false, true, true);
                state.sync_url_bar();
            }
        }

        #[cfg(feature_webview2)]
        {
            let _ = fs::create_dir_all(&profile_dir);
            let _ = webview2::init_runtime();
            let ctx = (&mut *state as *mut ShellState).cast::<c_void>();
            let _ = webview2::create_env(&profile_dir.to_string_lossy(), cb_env_ready, ctx);
        }

        let mut msg = std::mem::zeroed::<Msg>();
        while GetMessageW(&mut msg, ptr::null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
        drop(state);
        Ok(())
    }
}

#[cfg(feature_webview2)]
pub fn run_webview2_smoke() -> Result<(String, f64), &'static str> {
    let temp_prof = env::temp_dir().join(format!("xeno_rs_wv2_smoke_{}", std::process::id()));
    let _ = fs::remove_dir_all(&temp_prof);
    let _ = fs::create_dir_all(&temp_prof);

    let tabs = vec![
        ("Left", "about:blank", false, false),
        ("Smoke", "data:text/html,<title>XENO_WV2_OK</title><body style='background:%2306070a;color:%23f2c97d'><h1>Live Rust WebView2</h1></body>", false, true),
    ];

    let t0 = Instant::now();
    let res = unsafe {
        let (hwnd, mut state) = create_host_window(true, temp_prof.clone(), tabs)?;
        state.smoke_target_title = Some("XENO_WV2_OK".to_owned());

        webview2::init_runtime().map_err(|_| "WebView2Loader init failed")?;
        let ctx = (&mut *state as *mut ShellState).cast::<c_void>();
        webview2::create_env(&temp_prof.to_string_lossy(), cb_env_ready, ctx)
            .map_err(|_| "CreateCoreWebView2Environment failed")?;

        let deadline = Instant::now() + Duration::from_secs(15);
        let mut msg = std::mem::zeroed::<Msg>();
        while Instant::now() < deadline && state.smoke_matched_title.is_none() {
            while PeekMessageW(&mut msg, ptr::null_mut(), 0, 0, PM_REMOVE) != 0 {
                if msg.message == WM_QUIT {
                    break;
                }
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
            Sleep(15);
        }

        let matched = state.smoke_matched_title.clone();
        let active_id = state.strip().active_tab().map(|t| t.id).unwrap_or(0);
        state.close_tab_and_webview(0, true);
        let kept_active = state.strip().active_tab().map(|t| t.id) == Some(active_id);

        SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
        drop(state);
        DestroyWindow(hwnd);
        if !kept_active {
            return Err("left-close did not preserve active WebView2 tab");
        }
        matched.ok_or("timed out waiting for DocumentTitleChanged=XENO_WV2_OK")
    };
    let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let _ = fs::remove_dir_all(&temp_prof);
    res.map(|title| (title, elapsed_ms))
}

#[cfg(not(feature_webview2))]
pub fn run_webview2_smoke() -> Result<(String, f64), &'static str> {
    Err("WebView2 SDK not bundled at build time")
}
