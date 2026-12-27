//! Native Win32 Obsidian Dark Multi-Tab WebView2 Browser Shell (zero Python, zero GIL).

use std::collections::HashMap;
use std::env;
use std::ffi::c_void;
use std::fs;
use std::path::PathBuf;
use std::ptr;
use std::time::{Duration, Instant};

use crate::kernels;
use crate::tabs::{TabHit, TabStrip};
#[cfg(feature_webview2)]
use crate::webview2::{self, WebViewEnv, WebViewTab};

const WS_OVERLAPPEDWINDOW: u32 = 0x00CF_0000;
const WS_VISIBLE: u32 = 0x1000_0000;
const WS_CHILD: u32 = 0x4000_0000;
const WS_BORDER: u32 = 0x0080_0000;
const ES_AUTOHSCROLL: u32 = 0x0080;
const CS_HREDRAW: u32 = 0x0002;
const CS_VREDRAW: u32 = 0x0001;
const SW_SHOW: i32 = 5;
const WM_DESTROY: u32 = 0x0002;
const WM_SIZE: u32 = 0x0005;
const WM_PAINT: u32 = 0x000F;
const WM_ERASEBKGND: u32 = 0x0014;
const WM_KEYDOWN: u32 = 0x0100;
const WM_CHAR: u32 = 0x0102;
const WM_CTLCOLOREDIT: u32 = 0x0133;
const WM_MOUSEMOVE: u32 = 0x0200;
const WM_LBUTTONUP: u32 = 0x0202;
const WM_MBUTTONDOWN: u32 = 0x0207;
const WM_MBUTTONUP: u32 = 0x0208;
const WM_MOUSEWHEEL: u32 = 0x020A;
const WM_MOUSELEAVE: u32 = 0x02A3;
const VK_CONTROL: i32 = 0x11;
const VK_TAB: usize = 0x09;
const VK_RETURN: usize = 0x0D;
const VK_ESCAPE: usize = 0x1B;
const VK_L: usize = 0x4C;
const VK_R: usize = 0x52;
const VK_T: usize = 0x54;
const VK_W: usize = 0x57;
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
const CHROME_H: i32 = TAB_BAR_H + NAV_BAR_H;
const TME_LEAVE: u32 = 0x0002;
const GWLP_USERDATA: i32 = -21;
const GWLP_WNDPROC: i32 = -4;
const IDC_ARROW: usize = 32512;
const PM_REMOVE: u32 = 0x0001;
const WM_QUIT: u32 = 0x0012;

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
    fn MoveWindow(hwnd: *mut c_void, x: i32, y: i32, w: i32, h: i32, repaint: i32) -> i32;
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
    fn LoadCursorW(instance: *mut c_void, name: usize) -> *mut c_void;
    fn SetWindowLongPtrW(hwnd: *mut c_void, index: i32, new_long: isize) -> isize;
    fn GetWindowLongPtrW(hwnd: *mut c_void, index: i32) -> isize;
    fn GetParent(hwnd: *mut c_void) -> *mut c_void;
    fn TrackMouseEvent(tme: *mut TrackMouseEvent) -> i32;
    fn SetProcessDpiAwarenessContext(value: isize) -> i32;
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

fn normalize_url(raw: &str) -> String {
    let s = raw.trim();
    if s.is_empty() {
        return "https://github.com/bahira/xeno".to_owned();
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

fn default_profile_dir() -> PathBuf {
    let base = env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| env::temp_dir());
    base.join("XENO-Browser").join("rust_shell_profile")
}

struct ShellState {
    hwnd: *mut c_void,
    url_edit: *mut c_void,
    orig_edit_proc: Option<WndProcFn>,
    edit_bg_brush: *mut c_void,
    strip: TabStrip,
    hover_tab: Option<usize>,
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
    fn new(width: i32, height: i32, initial_tabs: Vec<(&str, &str, bool, bool)>) -> Self {
        let mut strip = TabStrip::new();
        for (title, url, pinned, switch) in initial_tabs {
            strip.add_tab(title, url, pinned, false, switch);
        }
        Self {
            hwnd: ptr::null_mut(),
            url_edit: ptr::null_mut(),
            orig_edit_proc: None,
            edit_bg_brush: unsafe { CreateSolidBrush(rgb(10, 12, 18)) },
            strip,
            hover_tab: None,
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

    fn url_bar_rect(&self) -> (i32, i32, i32, i32) {
        let shield_w = 104;
        let x = 114;
        let y = TAB_BAR_H + 6;
        let w = (self.width - x - shield_w - 14).max(80);
        let h = NAV_BAR_H - 12;
        (x, y, w, h)
    }

    fn layout_children(&self) {
        if !self.url_edit.is_null() {
            let (x, y, w, h) = self.url_bar_rect();
            unsafe { MoveWindow(self.url_edit, x, y, w, h, 1) };
        }
        self.sync_webviews();
    }

    fn sync_url_bar(&self) {
        if self.url_edit.is_null() {
            return;
        }
        if let Some(active) = self.strip.active_tab() {
            let wide: Vec<u16> = active.url.encode_utf16().chain(std::iter::once(0)).collect();
            unsafe { SetWindowTextW(self.url_edit, wide.as_ptr()) };
        }
    }

    fn sync_webviews(&self) {
        #[cfg(feature_webview2)]
        {
            let active_id = self.strip.active_tab().map(|t| t.id);
            let vw = self.width.max(1);
            let vh = (self.height - CHROME_H).max(1);
            for (&tid, wvt) in &self.wv_tabs {
                let is_active = active_id == Some(tid);
                wvt.set_visible(is_active);
                if is_active {
                    wvt.set_bounds(0, CHROME_H, vw, vh);
                }
            }
        }
    }

    #[cfg(feature_webview2)]
    fn ensure_tab_webview(&mut self, tab_id: u64) {
        if self.wv_tabs.contains_key(&tab_id) || self.wv_pending.contains_key(&tab_id) {
            return;
        }
        let Some(url) = self.strip.tabs().iter().find(|t| t.id == tab_id).map(|t| t.url.clone()) else {
            return;
        };
        let visible = self.strip.active_tab().map(|t| t.id) == Some(tab_id);
        let vw = self.width.max(1);
        let vh = (self.height - CHROME_H).max(1);
        let hwnd = self.hwnd;
        let ctx = (self as *mut ShellState).cast::<c_void>();
        let started = if let Some(env) = unsafe { (*ctx.cast::<ShellState>()).wv_env.as_ref() } {
            env.create_tab(
                hwnd,
                tab_id,
                &url,
                0,
                CHROME_H,
                vw,
                vh,
                visible,
                cb_tab_ready,
                cb_title,
                cb_source,
                cb_new_win,
                cb_blocked,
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
    fn close_tab_and_webview(&mut self, idx: usize, from_mouse: bool) {
        if let Some(closed) = self.strip.close_tab(idx, from_mouse) {
            self.wv_pending.remove(&closed.id);
            self.wv_tabs.remove(&closed.id);
            if let Some(aid) = self.strip.active_tab().map(|t| t.id) {
                self.ensure_tab_webview(aid);
            }
            self.sync_webviews();
            self.sync_url_bar();
            invalidate_chrome(self.hwnd, self.width);
        }
    }

    #[cfg(not(feature_webview2))]
    fn close_tab_and_webview(&mut self, idx: usize, from_mouse: bool) {
        if self.strip.close_tab(idx, from_mouse).is_some() {
            self.sync_url_bar();
            invalidate_chrome(self.hwnd, self.width);
        }
    }

    #[cfg(feature_webview2)]
    fn navigate_active(&mut self, raw: &str) {
        let url = normalize_url(raw);
        let active_id = if let Some(t) = self.strip.active_tab().map(|t| t.id) {
            t
        } else {
            return;
        };
        if let Some(t) = self.strip.tabs().iter().position(|x| x.id == active_id) {
            self.strip.select(t);
        }
        if let Some(wvt) = self.wv_tabs.get(&active_id) {
            wvt.navigate(&url);
        } else {
            self.ensure_tab_webview(active_id);
        }
        self.sync_url_bar();
    }

    #[cfg(not(feature_webview2))]
    fn navigate_active(&mut self, raw: &str) {
        let _ = normalize_url(raw);
        self.sync_url_bar();
    }

    fn render_fallback_viewport(&mut self) {
        let vw = self.width.max(1) as u32;
        let vh = (self.height - CHROME_H).max(1) as u32;
        let need = (vw as usize).saturating_mul(vh as usize).saturating_mul(4);
        self.viewport_fb.resize(need, 0);
        let _ = kernels::paint_boxes(
            &mut self.viewport_fb,
            vw,
            vh,
            &[0.0, 32.0, 32.0],
            &[0.0, 28.0, 118.0],
            &[vw as f32, (vw as f32 - 64.0).max(40.0), (vw as f32 - 64.0).max(40.0)],
            &[vh as f32, 68.0, 160.0],
            &[0xFF0A0706, 0xFF1A140F, 0xFF16110D],
        );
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
    if let Some(aid) = state.strip.active_tab().map(|t| t.id) {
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
    // Tab might have been closed before controller finished initializing.
    if !state.strip.tabs().iter().any(|t| t.id == tab_id) {
        drop(tab_obj);
        return;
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
    let idx_opt = state.strip.tabs().iter().position(|t| t.id == tab_id);
    if let Some(idx) = idx_opt {
        state.strip.set_title(idx, &title);
        invalidate_tab_bar(state.hwnd, state.width);
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_source(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() || utf8.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let url = String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned();
    if let Some(idx) = state.strip.tabs().iter().position(|t| t.id == tab_id) {
        state.strip.set_url(idx, &url);
        if idx == state.strip.active_idx() {
            state.sync_url_bar();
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
    let tid = state.strip.add_tab(&url, &url, false, true, true);
    state.ensure_tab_webview(tid);
    state.sync_webviews();
    state.sync_url_bar();
    invalidate_chrome(state.hwnd, state.width);
}

#[cfg(feature_webview2)]
extern "C" fn cb_blocked(ctx: *mut c_void, _tab_id: u64) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    state.blocked_count = state.blocked_count.saturating_add(1);
    invalidate_chrome(state.hwnd, state.width);
}

fn invalidate_tab_bar(hwnd: *mut c_void, w: i32) {
    if hwnd.is_null() {
        return;
    }
    let rc = Rect { left: 0, top: 0, right: w.max(1), bottom: TAB_BAR_H };
    unsafe { InvalidateRect(hwnd, &rc, 0) };
}

fn invalidate_chrome(hwnd: *mut c_void, w: i32) {
    if hwnd.is_null() {
        return;
    }
    let rc = Rect { left: 0, top: 0, right: w.max(1), bottom: CHROME_H };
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

unsafe fn paint_shell(hwnd: *mut c_void, state: &mut ShellState) {
    let mut ps = std::mem::zeroed::<PaintStruct>();
    let hdc = BeginPaint(hwnd, &mut ps);
    let mut client = Rect::default();
    GetClientRect(hwnd, &mut client);
    let cw = (client.right - client.left).max(1);
    let ch = (client.bottom - client.top).max(1);
    state.width = cw;
    state.height = ch;

    let mem_dc = CreateCompatibleDC(hdc);
    let bmp = CreateCompatibleBitmap(hdc, cw, CHROME_H);
    let old_obj = SelectObject(mem_dc, bmp);

    let br_bg = CreateSolidBrush(rgb(6, 7, 10));
    let br_nav = CreateSolidBrush(rgb(13, 16, 23));
    let br_tab = CreateSolidBrush(rgb(16, 20, 28));
    let br_hover = CreateSolidBrush(rgb(28, 33, 46));
    let br_active = CreateSolidBrush(rgb(36, 30, 18));
    let br_brass = CreateSolidBrush(rgb(242, 201, 125));
    let br_border = CreateSolidBrush(rgb(38, 42, 54));

    // 1. Tab bar (y = 0..TAB_BAR_H)
    let bar_rc = Rect { left: 0, top: 0, right: cw, bottom: TAB_BAR_H };
    FillRect(mem_dc, &bar_rc, br_bg);
    SetBkMode(mem_dc, TRANSPARENT);

    let (widths, _overflow) = state.strip.compute_widths(cw);
    let active_idx = state.strip.active_idx();
    let can_close = state.strip.tabs().len() > 1;
    let mut x = 8 - state.strip.scroll_x;
    for (idx, (tab, w)) in state.strip.tabs().iter().zip(widths.iter()).enumerate() {
        let is_cur = idx == active_idx;
        let is_hov = state.hover_tab == Some(idx);
        let tab_rc = Rect { left: x, top: 6, right: x + *w, bottom: TAB_BAR_H - 2 };
        FillRect(mem_dc, &tab_rc, if is_cur { br_active } else if is_hov { br_hover } else { br_tab });
        if is_cur {
            let acc_rc = Rect { left: x, top: 6, right: x + *w, bottom: 8 };
            FillRect(mem_dc, &acc_rc, br_brass);
        }
        let fg = if is_cur { rgb(242, 201, 125) } else { rgb(175, 182, 198) };
        if tab.pinned {
            draw_wide_text(mem_dc, "PIN", tab_rc, fg, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        } else {
            let tr = Rect {
                left: x + 10,
                top: 6,
                right: (x + *w - if can_close { 24 } else { 8 }).max(x + 12),
                bottom: TAB_BAR_H - 2,
            };
            draw_wide_text(mem_dc, &tab.title, tr, fg, DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS);
            if can_close {
                let xr = Rect { left: x + *w - 22, top: 6, right: x + *w - 2, bottom: TAB_BAR_H - 2 };
                draw_wide_text(mem_dc, "×", xr, rgb(145, 152, 170), DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            }
        }
        x += *w + state.strip.gap;
    }

    let plus_x = x.min(cw - state.strip.new_tab_w - 6).max(8);
    let plus_rc = Rect { left: plus_x, top: 6, right: plus_x + state.strip.new_tab_w, bottom: TAB_BAR_H - 2 };
    FillRect(mem_dc, &plus_rc, br_tab);
    draw_wide_text(mem_dc, "+", plus_rc, rgb(242, 201, 125), DT_CENTER | DT_VCENTER | DT_SINGLELINE);

    // 2. Nav bar (y = TAB_BAR_H..CHROME_H)
    let nav_rc = Rect { left: 0, top: TAB_BAR_H, right: cw, bottom: CHROME_H };
    FillRect(mem_dc, &nav_rc, br_nav);
    let nav_btns = [(8, 36, "←"), (40, 68, "→"), (72, 104, "↻")];
    for (lx, rx, glyph) in nav_btns {
        let rc = Rect { left: lx, top: TAB_BAR_H + 5, right: rx, bottom: CHROME_H - 5 };
        FillRect(mem_dc, &rc, br_tab);
        draw_wide_text(mem_dc, glyph, rc, rgb(243, 239, 230), DT_CENTER | DT_VCENTER | DT_SINGLELINE);
    }
    let shield_rc = Rect { left: cw - 110, top: TAB_BAR_H + 5, right: cw - 8, bottom: CHROME_H - 5 };
    FillRect(mem_dc, &shield_rc, br_tab);
    draw_wide_text(
        mem_dc,
        &format!("SHIELD {}", state.blocked_count),
        shield_rc,
        rgb(52, 211, 153),
        DT_CENTER | DT_VCENTER | DT_SINGLELINE,
    );

    let sep_rc = Rect { left: 0, top: CHROME_H - 1, right: cw, bottom: CHROME_H };
    FillRect(mem_dc, &sep_rc, br_border);

    BitBlt(hdc, 0, 0, cw, CHROME_H, mem_dc, 0, 0, SRCCOPY);

    // 3. Fallback viewport when WebView2 controller isn't attached yet
    #[cfg(feature_webview2)]
    let has_active_wv = state
        .strip
        .active_tab()
        .is_some_and(|t| state.wv_tabs.contains_key(&t.id));
    #[cfg(not(feature_webview2))]
    let has_active_wv = false;

    if !has_active_wv && ch > CHROME_H {
        state.render_fallback_viewport();
        let vh = ch - CHROME_H;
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
            CHROME_H,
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
    DeleteObject(br_brass);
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
        WM_CTLCOLOREDIT => {
            let hdc = w_param as *mut c_void;
            SetTextColor(hdc, rgb(243, 239, 230));
            SetBkColor(hdc, rgb(10, 12, 18));
            state.edit_bg_brush as isize
        }
        WM_SIZE => {
            let mut rc = Rect::default();
            GetClientRect(hwnd, &mut rc);
            state.width = (rc.right - rc.left).max(1);
            state.height = (rc.bottom - rc.top).max(1);
            state.layout_children();
            invalidate_chrome(hwnd, state.width);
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
            let new_hov = match state.strip.hit_test(x, y, state.width, TAB_BAR_H) {
                TabHit::Select(i) | TabHit::Close(i) => Some(i),
                _ => None,
            };
            if new_hov != state.hover_tab {
                state.hover_tab = new_hov;
                invalidate_tab_bar(hwnd, state.width);
            }
            0
        }
        WM_MOUSELEAVE => {
            state.tracking_leave = false;
            state.hover_tab = None;
            state.strip.unlock_width();
            invalidate_tab_bar(hwnd, state.width);
            0
        }
        WM_LBUTTONUP => {
            let (x, y) = lparam_xy(l_param);
            if (TAB_BAR_H..CHROME_H).contains(&y) {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip.active_tab().map(|t| t.id) {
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
            match state.strip.hit_test(x, y, state.width, TAB_BAR_H) {
                TabHit::Select(i) => {
                    state.strip.select(i);
                    #[cfg(feature_webview2)]
                    if let Some(aid) = state.strip.active_tab().map(|t| t.id) {
                        state.ensure_tab_webview(aid);
                    }
                    state.sync_webviews();
                    state.sync_url_bar();
                    invalidate_chrome(hwnd, state.width);
                }
                TabHit::Close(i) => state.close_tab_and_webview(i, true),
                TabHit::NewTab => {
                    let tid = state.strip.add_tab("New Tab", "https://github.com/bahira/xeno", false, false, true);
                    #[cfg(feature_webview2)]
                    state.ensure_tab_webview(tid);
                    let _ = tid;
                    state.sync_webviews();
                    state.sync_url_bar();
                    invalidate_chrome(hwnd, state.width);
                }
                TabHit::None => {}
            }
            0
        }
        WM_MBUTTONDOWN => {
            let (x, y) = lparam_xy(l_param);
            let idx = match state.strip.hit_test(x, y, state.width, TAB_BAR_H) {
                TabHit::Select(i) | TabHit::Close(i) => Some(i),
                _ => None,
            };
            state.strip.middle_down(idx);
            0
        }
        WM_MBUTTONUP => {
            let (x, y) = lparam_xy(l_param);
            let idx = match state.strip.hit_test(x, y, state.width, TAB_BAR_H) {
                TabHit::Select(i) | TabHit::Close(i) => Some(i),
                _ => None,
            };
            if let Some(closed) = state.strip.middle_up(idx) {
                #[cfg(feature_webview2)]
                {
                    state.wv_pending.remove(&closed.id);
                    state.wv_tabs.remove(&closed.id);
                    if let Some(aid) = state.strip.active_tab().map(|t| t.id) {
                        state.ensure_tab_webview(aid);
                    }
                }
                let _ = closed;
                state.sync_webviews();
                state.sync_url_bar();
                invalidate_chrome(hwnd, state.width);
            }
            0
        }
        WM_MOUSEWHEEL => {
            let delta = ((w_param >> 16) & 0xFFFF) as i16 as i32;
            state.strip.scroll_x = (state.strip.scroll_x + if delta > 0 { -96 } else { 96 }).max(0);
            invalidate_tab_bar(hwnd, state.width);
            0
        }
        WM_KEYDOWN => {
            let ctrl = (GetKeyState(VK_CONTROL) as u16 & 0x8000) != 0;
            if ctrl && w_param == VK_T {
                let tid = state.strip.add_tab("New Tab", "https://github.com/bahira/xeno", false, false, true);
                #[cfg(feature_webview2)]
                state.ensure_tab_webview(tid);
                let _ = tid;
                state.sync_webviews();
                state.sync_url_bar();
                invalidate_chrome(hwnd, state.width);
            } else if ctrl && w_param == VK_W {
                state.close_tab_and_webview(state.strip.active_idx(), false);
            } else if ctrl && w_param == VK_L && !state.url_edit.is_null() {
                SetFocus(state.url_edit);
                SendMessageW(state.url_edit, EM_SETSEL, 0, -1);
            } else if ctrl && w_param == VK_R {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip.active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        wvt.reload();
                    }
                }
            } else if ctrl && w_param == VK_TAB && !state.strip.tabs().is_empty() {
                let next = (state.strip.active_idx() + 1) % state.strip.tabs().len();
                state.strip.select(next);
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip.active_tab().map(|t| t.id) {
                    state.ensure_tab_webview(aid);
                }
                state.sync_webviews();
                state.sync_url_bar();
                invalidate_chrome(hwnd, state.width);
            } else if w_param == VK_ESCAPE {
                DestroyWindow(hwnd);
            }
            0
        }
        WM_DESTROY => {
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, w_param, l_param),
    }
}

unsafe fn create_host_window(
    smoke_mode: bool,
    initial_tabs: Vec<(&str, &str, bool, bool)>,
) -> Result<(*mut c_void, Box<ShellState>), &'static str> {
    SetProcessDpiAwarenessContext(-4);
    let h_inst = GetModuleHandleW(ptr::null());
    let cls_name: Vec<u16> = "XenoRustShellClass\0".encode_utf16().collect();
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
    let title: Vec<u16> = "XENO-Browser Native Rust + WebView2\0".encode_utf16().collect();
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

    let mut state = Box::new(ShellState::new(w, h, initial_tabs));
    state.hwnd = hwnd;

    let edit_cls: Vec<u16> = "EDIT\0".encode_utf16().collect();
    let empty: Vec<u16> = "\0".encode_utf16().collect();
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

    SetWindowLongPtrW(hwnd, GWLP_USERDATA, (&mut *state as *mut ShellState) as isize);
    state.sync_url_bar();
    apply_dwm_dark(hwnd);
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);
    Ok((hwnd, state))
}

pub fn run_shell(smoke_mode: bool) -> Result<(), &'static str> {
    let tabs = vec![
        ("Pin", "https://github.com/bahira/xeno", true, false),
        ("Left", "https://news.ycombinator.com", false, false),
        ("XENO-Browser", "https://github.com/bahira/xeno-browser", false, true),
        ("MDN Docs", "https://developer.mozilla.org", false, false),
    ];
    unsafe {
        let (hwnd, mut state) = create_host_window(smoke_mode, tabs)?;
        if smoke_mode {
            let active_id = state.strip.active_tab().map(|t| t.id).unwrap_or(0);
            let (widths, _) = state.strip.compute_widths(state.width);
            let left_center_x = 8 + widths[0] + state.strip.gap + widths[1] / 2;
            let lp = (left_center_x as isize) | (16_isize << 16);
            wnd_proc(hwnd, WM_MBUTTONDOWN, 0, lp);
            wnd_proc(hwnd, WM_MBUTTONUP, 0, lp);
            let stayed_on_active = state.strip.active_tab().map(|t| t.id) == Some(active_id);
            let width_locked = state.strip.locked_normal_width().is_some();
            wnd_proc(hwnd, WM_MOUSELEAVE, 0, 0);
            let width_unlocked = state.strip.locked_normal_width().is_none();
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
            drop(state);
            DestroyWindow(hwnd);
            if !stayed_on_active || !width_locked || !width_unlocked {
                return Err("smoke invariant failed");
            }
            return Ok(());
        }

        #[cfg(feature_webview2)]
        {
            let prof = default_profile_dir();
            let _ = fs::create_dir_all(&prof);
            let _ = webview2::init_runtime();
            let ctx = (&mut *state as *mut ShellState).cast::<c_void>();
            let _ = webview2::create_env(&prof.to_string_lossy(), cb_env_ready, ctx);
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
        let (hwnd, mut state) = create_host_window(true, tabs)?;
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
        // Also verify closing left inactive tab preserves active WebView2 tab!
        let active_id = state.strip.active_tab().map(|t| t.id).unwrap_or(0);
        state.close_tab_and_webview(0, true);
        let kept_active = state.strip.active_tab().map(|t| t.id) == Some(active_id);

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
