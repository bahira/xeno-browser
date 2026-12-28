//! Safe Rust wrapper around `c_src/wv2_bridge.c` (pure C99 COM Edge WebView2 host).

#![cfg(feature_webview2)]

use std::ffi::c_void;

pub type EnvCb = extern "C" fn(ctx: *mut c_void, env: *mut c_void, hr: i32);
pub type TabReadyCb =
    extern "C" fn(ctx: *mut c_void, tab_id: u64, ctrl: *mut c_void, wv: *mut c_void, hr: i32);
pub type StrCb = extern "C" fn(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize);
pub type BlockCb = extern "C" fn(ctx: *mut c_void, tab_id: u64);
pub type LoadingCb = extern "C" fn(ctx: *mut c_void, tab_id: u64, is_loading: i32);

extern "C" {
    fn xw2_init() -> i32;
    fn xw2_create_env(user_data_dir: *const u16, cb: EnvCb, ctx: *mut c_void) -> i32;
    fn xw2_create_tab(
        env_ptr: *mut c_void,
        hwnd_ptr: *mut c_void,
        tab_id: u64,
        initial_url: *const u16,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        visible: i32,
        on_ready: TabReadyCb,
        on_title: StrCb,
        on_source: StrCb,
        on_new_win: StrCb,
        on_blocked: BlockCb,
        on_loading: LoadingCb,
        ctx: *mut c_void,
    ) -> i32;
    fn xw2_tab_set_bounds(ctrl_ptr: *mut c_void, x: i32, y: i32, w: i32, h: i32);
    fn xw2_tab_set_visible(ctrl_ptr: *mut c_void, visible: i32);
    fn xw2_tab_set_zoom(ctrl_ptr: *mut c_void, zoom: f64);
    fn xw2_tab_navigate(wv_ptr: *mut c_void, url: *const u16);
    fn xw2_tab_go_back(wv_ptr: *mut c_void);
    fn xw2_tab_go_forward(wv_ptr: *mut c_void);
    fn xw2_tab_reload(wv_ptr: *mut c_void);
    fn xw2_tab_stop(wv_ptr: *mut c_void);
    fn xw2_tab_set_muted(wv_ptr: *mut c_void, muted: i32);
    fn xw2_tab_exec_script(wv_ptr: *mut c_void, js: *const u16);
    fn xw2_tab_open_devtools(wv_ptr: *mut c_void);
    fn xw2_tab_close(ctrl_ptr: *mut c_void, wv_ptr: *mut c_void);
    fn xw2_env_release(env_ptr: *mut c_void);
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

pub fn create_env(user_data_dir: &str, cb: EnvCb, ctx: *mut c_void) -> Result<(), i32> {
    let wide = to_wide_nul(user_data_dir);
    let rc = unsafe { xw2_create_env(wide.as_ptr(), cb, ctx) };
    if rc == 0 {
        Ok(())
    } else {
        Err(rc)
    }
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
    pub fn create_tab(
        &self,
        hwnd: *mut c_void,
        tab_id: u64,
        url: &str,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        visible: bool,
        on_ready: TabReadyCb,
        on_title: StrCb,
        on_source: StrCb,
        on_new_win: StrCb,
        on_blocked: BlockCb,
        on_loading: LoadingCb,
        ctx: *mut c_void,
    ) -> Result<(), i32> {
        let wide_url = to_wide_nul(url);
        let rc = unsafe {
            xw2_create_tab(
                self.raw,
                hwnd,
                tab_id,
                wide_url.as_ptr(),
                x,
                y,
                w,
                h,
                i32::from(visible),
                on_ready,
                on_title,
                on_source,
                on_new_win,
                on_blocked,
                on_loading,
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

    pub fn navigate(&self, url: &str) {
        let wide = to_wide_nul(url);
        unsafe { xw2_tab_navigate(self.wv, wide.as_ptr()) };
    }

    pub fn go_back(&self) {
        unsafe { xw2_tab_go_back(self.wv) };
    }

    pub fn go_forward(&self) {
        unsafe { xw2_tab_go_forward(self.wv) };
    }

    pub fn reload(&self) {
        unsafe { xw2_tab_reload(self.wv) };
    }

    pub fn stop(&self) {
        unsafe { xw2_tab_stop(self.wv) };
    }

    pub fn set_zoom(&self, zoom: f64) {
        unsafe { xw2_tab_set_zoom(self.ctrl, zoom.clamp(0.25, 5.0)) };
    }

    pub fn set_muted(&self, muted: bool) {
        unsafe { xw2_tab_set_muted(self.wv, i32::from(muted)) };
    }

    pub fn exec_script(&self, js: &str) {
        let wide = to_wide_nul(js);
        unsafe { xw2_tab_exec_script(self.wv, wide.as_ptr()) };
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
