//! Safe Rust wrapper around `c_src/wv2_bridge.c` (pure C99 COM Edge WebView2 host).

#![cfg(feature_webview2)]

use std::ffi::c_void;

pub type EnvCb = extern "C" fn(ctx: *mut c_void, env: *mut c_void, hr: i32);
pub type TabReadyCb =
    extern "C" fn(ctx: *mut c_void, tab_id: u64, ctrl: *mut c_void, wv: *mut c_void, hr: i32);
pub type StrCb = extern "C" fn(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize);
pub type BlockCb = extern "C" fn(ctx: *mut c_void, tab_id: u64);
pub type LoadingCb = extern "C" fn(ctx: *mut c_void, tab_id: u64, is_loading: i32);
pub type ProcessFailedCb = extern "C" fn(ctx: *mut c_void, tab_id: u64, kind: i32);
pub type DownloadCb = extern "C" fn(
    ctx: *mut c_void,
    tab_id: u64,
    uri_utf8: *const u8,
    uri_len: usize,
    path_utf8: *const u8,
    path_len: usize,
);
pub type AudioCb = extern "C" fn(ctx: *mut c_void, tab_id: u64, is_playing: i32);
pub type PermCb = extern "C" fn(
    ctx: *mut c_void,
    tab_id: u64,
    origin_utf8: *const u8,
    origin_len: usize,
    kind: i32,
    is_user_initiated: i32,
) -> i32;

extern "C" {
    fn xw2_init() -> i32;
    fn xw2_create_env_with_args(
        user_data_dir: *const u16,
        browser_args: *const u16,
        cb: EnvCb,
        ctx: *mut c_void,
    ) -> i32;
    fn xw2_create_tab_ex(
        env_ptr: *mut c_void,
        hwnd_ptr: *mut c_void,
        tab_id: u64,
        initial_url: *const u16,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        visible: i32,
        in_private: i32,
        on_ready: TabReadyCb,
        on_title: StrCb,
        on_source: StrCb,
        on_new_win: StrCb,
        on_blocked: BlockCb,
        on_loading: LoadingCb,
        on_process_failed: ProcessFailedCb,
        on_download: DownloadCb,
        on_audio: AudioCb,
        on_status: StrCb,
        on_permission: PermCb,
        on_favicon: StrCb,
        ctx: *mut c_void,
    ) -> i32;
    fn xw2_tab_set_bounds(ctrl_ptr: *mut c_void, x: i32, y: i32, w: i32, h: i32);
    fn xw2_tab_set_visible(ctrl_ptr: *mut c_void, visible: i32);
    fn xw2_tab_focus(ctrl_ptr: *mut c_void);
    fn xw2_tab_set_zoom(ctrl_ptr: *mut c_void, zoom: f64);
    fn xw2_tab_navigate(wv_ptr: *mut c_void, url: *const u16);
    fn xw2_tab_navigate_html(wv_ptr: *mut c_void, html: *const u16);
    fn xw2_tab_go_back(wv_ptr: *mut c_void);
    fn xw2_tab_go_forward(wv_ptr: *mut c_void);
    fn xw2_tab_nav_state(wv_ptr: *mut c_void, can_back: *mut i32, can_fwd: *mut i32);
    fn xw2_tab_reload(wv_ptr: *mut c_void);
    fn xw2_tab_stop(wv_ptr: *mut c_void);
    fn xw2_tab_print(wv_ptr: *mut c_void);
    fn xw2_tab_capture_png(wv_ptr: *mut c_void, path: *const u16) -> i32;
    fn xw2_tab_set_muted(wv_ptr: *mut c_void, muted: i32);
    fn xw2_tab_is_playing_audio(wv_ptr: *mut c_void, is_playing: *mut i32);
    fn xw2_tab_exec_script(wv_ptr: *mut c_void, js: *const u16);
    fn xw2_tab_add_doc_script(wv_ptr: *mut c_void, js: *const u16);
    fn xw2_tab_open_devtools(wv_ptr: *mut c_void);
    fn xw2_tab_close(ctrl_ptr: *mut c_void, wv_ptr: *mut c_void);
    fn xw2_env_release(env_ptr: *mut c_void);
    fn xw2_set_shield_paused(paused: i32);
}

pub fn set_shield_paused(paused: bool) {
    unsafe { xw2_set_shield_paused(i32::from(paused)) };
}

fn to_wide_nul(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

pub fn init_runtime() -> Result<(), i32> {
    let rc = unsafe { xw2_init() };
    if rc == 0 {
        Ok(())
    } else {
        Err(rc)
    }
}

pub fn create_env_with_args(
    user_data_dir: &str,
    browser_args: Option<&str>,
    cb: EnvCb,
    ctx: *mut c_void,
) -> Result<(), i32> {
    let wide_dir = to_wide_nul(user_data_dir);
    let wide_args = browser_args.filter(|s| !s.is_empty()).map(to_wide_nul);
    let args_ptr = wide_args
        .as_ref()
        .map_or(std::ptr::null(), Vec::as_ptr);
    let rc = unsafe { xw2_create_env_with_args(wide_dir.as_ptr(), args_ptr, cb, ctx) };
    if rc == 0 {
        Ok(())
    } else {
        Err(rc)
    }
}

pub struct TabCreateCallbacks {
    pub on_ready: TabReadyCb,
    pub on_title: StrCb,
    pub on_source: StrCb,
    pub on_new_win: StrCb,
    pub on_blocked: BlockCb,
    pub on_loading: LoadingCb,
    pub on_process_failed: ProcessFailedCb,
    pub on_download: DownloadCb,
    pub on_audio: AudioCb,
    pub on_status: StrCb,
    pub on_permission: PermCb,
    pub on_favicon: StrCb,
}

pub struct WebViewEnv {
    raw: *mut c_void,
}

impl WebViewEnv {
    /// # Safety
    /// `raw` must be a valid retained `ICoreWebView2Environment*`.
    pub unsafe fn from_raw(raw: *mut c_void) -> Self {
        Self { raw }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn create_tab_ex(
        &self,
        hwnd: *mut c_void,
        tab_id: u64,
        url: &str,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        visible: bool,
        in_private: bool,
        cbs: TabCreateCallbacks,
        ctx: *mut c_void,
    ) -> Result<(), i32> {
        let wide_url = to_wide_nul(url);
        let rc = unsafe {
            xw2_create_tab_ex(
                self.raw,
                hwnd,
                tab_id,
                wide_url.as_ptr(),
                x,
                y,
                w,
                h,
                i32::from(visible),
                i32::from(in_private),
                cbs.on_ready,
                cbs.on_title,
                cbs.on_source,
                cbs.on_new_win,
                cbs.on_blocked,
                cbs.on_loading,
                cbs.on_process_failed,
                cbs.on_download,
                cbs.on_audio,
                cbs.on_status,
                cbs.on_permission,
                cbs.on_favicon,
                ctx,
            )
        };
        if rc == 0 {
            Ok(())
        } else {
            Err(rc)
        }
    }
}

impl Drop for WebViewEnv {
    fn drop(&mut self) {
        if !self.raw.is_null() {
            unsafe { xw2_env_release(self.raw) };
            self.raw = std::ptr::null_mut();
        }
    }
}

pub struct WebViewTab {
    ctrl: *mut c_void,
    wv: *mut c_void,
}

impl WebViewTab {
    /// # Safety
    /// `ctrl` and `wv` must be retained `ICoreWebView2Controller*` and `ICoreWebView2*`.
    pub unsafe fn from_raw(ctrl: *mut c_void, wv: *mut c_void) -> Self {
        Self { ctrl, wv }
    }

    pub fn set_bounds(&self, x: i32, y: i32, w: i32, h: i32) {
        unsafe { xw2_tab_set_bounds(self.ctrl, x, y, w, h) };
    }

    pub fn set_visible(&self, visible: bool) {
        unsafe { xw2_tab_set_visible(self.ctrl, i32::from(visible)) };
    }

    pub fn focus(&self) {
        unsafe { xw2_tab_focus(self.ctrl) };
    }

    pub fn navigate(&self, url: &str) {
        let wide = to_wide_nul(url);
        unsafe { xw2_tab_navigate(self.wv, wide.as_ptr()) };
    }

    pub fn navigate_html(&self, html: &str) {
        let wide = to_wide_nul(html);
        unsafe { xw2_tab_navigate_html(self.wv, wide.as_ptr()) };
    }

    pub fn go_back(&self) {
        unsafe { xw2_tab_go_back(self.wv) };
    }

    pub fn go_forward(&self) {
        unsafe { xw2_tab_go_forward(self.wv) };
    }

    pub fn nav_state(&self) -> (bool, bool) {
        let mut can_back = 0_i32;
        let mut can_fwd = 0_i32;
        unsafe { xw2_tab_nav_state(self.wv, &mut can_back, &mut can_fwd) };
        (can_back != 0, can_fwd != 0)
    }

    pub fn reload(&self) {
        unsafe { xw2_tab_reload(self.wv) };
    }

    pub fn stop(&self) {
        unsafe { xw2_tab_stop(self.wv) };
    }

    pub fn print(&self) {
        unsafe { xw2_tab_print(self.wv) };
    }

    pub fn capture_png(&self, path: &str) -> Result<(), i32> {
        let wide = to_wide_nul(path);
        let rc = unsafe { xw2_tab_capture_png(self.wv, wide.as_ptr()) };
        if rc == 0 {
            Ok(())
        } else {
            Err(rc)
        }
    }

    pub fn set_zoom(&self, zoom: f64) {
        unsafe { xw2_tab_set_zoom(self.ctrl, zoom.clamp(0.25, 5.0)) };
    }

    pub fn set_muted(&self, muted: bool) {
        unsafe { xw2_tab_set_muted(self.wv, i32::from(muted)) };
    }

    pub fn is_playing_audio(&self) -> bool {
        let mut playing = 0_i32;
        unsafe { xw2_tab_is_playing_audio(self.wv, &mut playing) };
        playing != 0
    }

    pub fn exec_script(&self, js: &str) {
        let wide = to_wide_nul(js);
        unsafe { xw2_tab_exec_script(self.wv, wide.as_ptr()) };
    }

    pub fn add_doc_script(&self, js: &str) {
        if js.is_empty() {
            return;
        }
        let wide = to_wide_nul(js);
        unsafe { xw2_tab_add_doc_script(self.wv, wide.as_ptr()) };
    }

    pub fn open_devtools(&self) {
        unsafe { xw2_tab_open_devtools(self.wv) };
    }
}

impl Drop for WebViewTab {
    fn drop(&mut self) {
        if !self.ctrl.is_null() || !self.wv.is_null() {
            unsafe { xw2_tab_close(self.ctrl, self.wv) };
            self.ctrl = std::ptr::null_mut();
            self.wv = std::ptr::null_mut();
        }
    }
}
