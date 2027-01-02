//! Native Win32 Obsidian Dark Multi-Workspace, Multi-Tab WebView2 Browser Shell.
//! Full v12.0.0 daily-driver mastery in pure Rust + C99 COM + 7 static C99 kernels (zero Python, zero GIL).

use std::collections::HashMap;
use std::env;
use std::ffi::c_void;
use std::fs;
use std::path::{Path, PathBuf};
use std::ptr;
use std::sync::mpsc::Receiver;
use std::time::{Duration, Instant};

use crate::ipc::{self, PipeMessage, PipeRequest, WM_IPC_CMD};
use crate::kernels;
use crate::store::{
    extract_host, now_unix_secs, origin_key, permission_kind_label, Bookmark, HistoryEntry,
    SessionTab, ShellStore,
};
use crate::tabs::{favicon_monogram, favicon_pill_color, TabHit, TabStrip};
#[cfg(feature_webview2)]
use crate::webview2::{self, TabCreateCallbacks, WebViewEnv, WebViewTab};

const WS_OVERLAPPEDWINDOW: u32 = 0x00CF_0000;
const WS_VISIBLE: u32 = 0x1000_0000;
const WS_CHILD: u32 = 0x4000_0000;
const WS_BORDER: u32 = 0x0080_0000;
const WS_POPUP: u32 = 0x8000_0000;
const WS_CAPTION: u32 = 0x00C0_0000;
const WS_SYSMENU: u32 = 0x0008_0000;
const WS_MAXIMIZE: u32 = 0x0100_0000;
const WS_VSCROLL: u32 = 0x0020_0000;
const ES_AUTOHSCROLL: u32 = 0x0080;
const ES_MULTILINE: u32 = 0x0004;
const ES_AUTOVSCROLL: u32 = 0x0040;
const ES_WANTRETURN: u32 = 0x1000;
const LBS_NOTIFY: u32 = 0x0001;
const CS_HREDRAW: u32 = 0x0002;
const CS_VREDRAW: u32 = 0x0001;
const SW_SHOW: i32 = 5;
const SW_SHOWNA: i32 = 8;
const SW_HIDE: i32 = 0;

const WM_DESTROY: u32 = 0x0002;
const WM_SIZE: u32 = 0x0005;
const WM_PAINT: u32 = 0x000F;
const WM_CLOSE: u32 = 0x0010;
const WM_QUERYENDSESSION: u32 = 0x0011;
const WM_QUIT: u32 = 0x0012;
const WM_ERASEBKGND: u32 = 0x0014;
const WM_SYSCOLORCHANGE: u32 = 0x0015;
const WM_ENDSESSION: u32 = 0x0016;
const WM_SETTINGCHANGE: u32 = 0x001A;
const WM_SETFONT: u32 = 0x0030;
const WM_KEYDOWN: u32 = 0x0100;
const WM_KEYUP: u32 = 0x0101;
const WM_CHAR: u32 = 0x0102;
const WM_SYSKEYDOWN: u32 = 0x0104;
const WM_COMMAND: u32 = 0x0111;
const WM_TIMER: u32 = 0x0113;
const WM_GESTURE: u32 = 0x0119;
const WM_CTLCOLOREDIT: u32 = 0x0133;
const WM_CTLCOLORLISTBOX: u32 = 0x0134;
const WM_CTLCOLORBTN: u32 = 0x0135;
const WM_CTLCOLORSTATIC: u32 = 0x0138;
const WM_MOUSEMOVE: u32 = 0x0200;
const WM_LBUTTONDOWN: u32 = 0x0201;
const WM_LBUTTONUP: u32 = 0x0202;
const WM_RBUTTONUP: u32 = 0x0205;
const WM_MBUTTONDOWN: u32 = 0x0207;
const WM_MBUTTONUP: u32 = 0x0208;
const WM_MOUSEWHEEL: u32 = 0x020A;
const WM_XBUTTONDOWN: u32 = 0x020B;
const WM_MOUSELEAVE: u32 = 0x02A3;
const WM_CAPTURECHANGED: u32 = 0x0215;
const WM_DPICHANGED: u32 = 0x02E0;
const WM_APPCOMMAND: u32 = 0x0319;
const XBUTTON1: usize = 0x0001;
const XBUTTON2: usize = 0x0002;
const APPCOMMAND_BROWSER_BACKWARD: usize = 1;
const APPCOMMAND_BROWSER_FORWARD: usize = 2;
const APPCOMMAND_BROWSER_REFRESH: usize = 3;
const APPCOMMAND_BROWSER_STOP: usize = 4;
const APPCOMMAND_BROWSER_HOME: usize = 7;
const MONITOR_DEFAULTTONEAREST: u32 = 2;

const EN_CHANGE: usize = 0x0300;
const LBN_DBLCLK: usize = 2;
const BN_CLICKED: usize = 0;
const LB_ADDSTRING: u32 = 0x0180;
const LB_RESETCONTENT: u32 = 0x0184;
const LB_SETCURSEL: u32 = 0x0186;
const LB_GETCURSEL: u32 = 0x0188;
const LB_GETCOUNT: u32 = 0x018B;

const VK_SHIFT: i32 = 0x10;
const VK_CONTROL: i32 = 0x11;
const VK_MENU: i32 = 0x12;
const VK_TAB: usize = 0x09;
const VK_RETURN: usize = 0x0D;
const VK_ESCAPE: usize = 0x1B;
const VK_SPACE: usize = 0x20;
const VK_LEFT: usize = 0x25;
const VK_UP: usize = 0x26;
const VK_RIGHT: usize = 0x27;
const VK_DOWN: usize = 0x28;
const VK_DELETE: usize = 0x2E;
const VK_0: usize = 0x30;
const VK_1: usize = 0x31;
const VK_9: usize = 0x39;
const VK_A: usize = 0x41;
const VK_B: usize = 0x42;
const VK_D: usize = 0x44;
const VK_E: usize = 0x45;
const VK_F: usize = 0x46;
const VK_G: usize = 0x47;
const VK_H: usize = 0x48;
const VK_I: usize = 0x49;
const VK_J: usize = 0x4A;
const VK_K: usize = 0x4B;
const VK_L: usize = 0x4C;
const VK_M: usize = 0x4D;
const VK_N: usize = 0x4E;
const VK_P: usize = 0x50;
const VK_R: usize = 0x52;
const VK_S: usize = 0x53;
const VK_T: usize = 0x54;
const VK_W: usize = 0x57;
const VK_Z: usize = 0x5A;
const VK_F5: usize = 0x74;
const VK_F6: usize = 0x75;
const VK_F11: usize = 0x7A;
const VK_F12: usize = 0x7B;
const VK_NUMPAD0: usize = 0x60;
const VK_ADD: usize = 0x6B;
const VK_SUBTRACT: usize = 0x6D;
const VK_OEM_PLUS: usize = 0xBB;
const VK_OEM_COMMA: usize = 0xBC;
const VK_OEM_MINUS: usize = 0xBD;
const VK_OEM_2: usize = 0xBF;
const VK_OEM_5: usize = 0xDC;

const BM_GETCHECK: u32 = 0x00F0;
const BM_SETCHECK: u32 = 0x00F1;
const BST_CHECKED: usize = 1;
const BS_AUTOCHECKBOX: u32 = 0x0003;
const MB_YESNOCANCEL: u32 = 0x0003;
const MB_ICONQUESTION: u32 = 0x0020;
const MB_DEFBUTTON2: u32 = 0x0100;
const IDYES: i32 = 6;
const IDNO: i32 = 7;
const PS_SOLID: i32 = 0;
const GR_GDIOBJECTS: u32 = 0;
const GR_USEROBJECTS: u32 = 1;
const FW_NORMAL: i32 = 400;
const DEFAULT_CHARSET: u32 = 1;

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
const STATUS_BAR_H: i32 = 22;
const SPLIT_DIV_W: i32 = 4;
const WS_PILLS_W: i32 = 100;
const USERSCRIPT_MAX_BYTES: u64 = 128 * 1024;
const TIMER_IDLE_ID: usize = 7001;
const TIMER_IDLE_MS: u32 = 2000;
const TIMER_DRAG_SCROLL_ID: usize = 7002;
const TIMER_DRAG_SCROLL_MS: u32 = 50;
const TIMER_GAMEPAD_ID: usize = 7003;
const TIMER_GAMEPAD_MS: u32 = 50;
const ENUM_CURRENT_SETTINGS: u32 = u32::MAX;
const RRF_RT_REG_DWORD: u32 = 0x0000_0010;
const HKEY_CURRENT_USER: usize = 0x8000_0001;
pub const GID_BEGIN: u32 = 1;
pub const GID_END: u32 = 2;
pub const GID_ZOOM: u32 = 3;
pub const GID_PAN: u32 = 4;
pub const GF_BEGIN: u32 = 0x0000_0001;
pub const GF_END: u32 = 0x0000_0004;
pub const XINPUT_GAMEPAD_DPAD_UP: u16 = 0x0001;
pub const XINPUT_GAMEPAD_DPAD_DOWN: u16 = 0x0002;
pub const XINPUT_GAMEPAD_DPAD_LEFT: u16 = 0x0004;
pub const XINPUT_GAMEPAD_DPAD_RIGHT: u16 = 0x0008;
pub const XINPUT_GAMEPAD_START: u16 = 0x0010;
pub const XINPUT_GAMEPAD_BACK: u16 = 0x0020;
pub const XINPUT_GAMEPAD_LEFT_SHOULDER: u16 = 0x0100;
pub const XINPUT_GAMEPAD_RIGHT_SHOULDER: u16 = 0x0200;
pub const XINPUT_GAMEPAD_A: u16 = 0x1000;
pub const XINPUT_GAMEPAD_B: u16 = 0x2000;
pub const XINPUT_GAMEPAD_X: u16 = 0x4000;
pub const XINPUT_GAMEPAD_Y: u16 = 0x8000;
const SPI_GETHIGHCONTRAST: u32 = 0x0042;
const HCF_HIGHCONTRASTON: u32 = 0x0001;
const AC_SRC_OVER: u8 = 0x00;
pub const TAB_DETACH_DRAG_PX: i32 = 40;
pub const DRAG_SCROLL_EDGE_PX: i32 = 28;
pub const DRAG_SCROLL_STEP_PX: i32 = 24;
pub const APP_USER_MODEL_ID: &str = "Bahira.XenoBrowser";

const TME_LEAVE: u32 = 0x0002;
const GWLP_USERDATA: i32 = -21;
const GWLP_WNDPROC: i32 = -4;
const GWL_EXSTYLE: i32 = -20;
const GWL_STYLE: i32 = -16;
const WS_EX_LAYERED: isize = 0x0008_0000;
const LWA_ALPHA: u32 = 0x0000_0002;
const HWND_TOPMOST: isize = -1;
const HWND_NOTOPMOST: isize = -2;
const SWP_NOSIZE: u32 = 0x0001;
const SWP_NOMOVE: u32 = 0x0002;
pub const DWMWA_SYSTEMBACKDROP_TYPE: u32 = 38;
pub const DWMSBT_AUTO: i32 = 0;
pub const DWMSBT_NONE: i32 = 1;
pub const DWMSBT_MAINWINDOW: i32 = 2;
pub const DWMSBT_TRANSIENTWINDOW: i32 = 3;
pub const DWMSBT_TABBEDWINDOW: i32 = 4;
pub const PROCESS_POWER_THROTTLING_CURRENT_VERSION: u32 = 1;
pub const PROCESS_POWER_THROTTLING_EXECUTION_SPEED: u32 = 0x1;
const PROCESS_POWER_THROTTLING_CLASS: u32 = 4;
const IDC_ARROW: usize = 32512;
const PM_REMOVE: u32 = 0x0001;
const MF_STRING: u32 = 0x0000;
const MF_SEPARATOR: u32 = 0x0800;
const TPM_RETURNCMD: u32 = 0x0100;
const TPM_NONOTIFY: u32 = 0x0080;
const SWP_FRAMECHANGED: u32 = 0x0020;
const SWP_NOZORDER: u32 = 0x0004;
const SWP_NOACTIVATE: u32 = 0x0010;

const CMD_NEW_RIGHT: u32 = 101;
const CMD_DUPLICATE: u32 = 102;
const CMD_PIN: u32 = 103;
const CMD_MUTE: u32 = 104;
const CMD_CLOSE_RIGHT: u32 = 105;
const CMD_CLOSE_OTHERS: u32 = 106;
const CMD_CLOSE: u32 = 107;
const CMD_REOPEN: u32 = 108;
const CMD_DETACH: u32 = 109;
const CMD_TOGGLE_ADBLOCK: u32 = 110;
const CMD_ADD_READING: u32 = 111;
const CMD_READER: u32 = 112;
const CMD_GROUP_BRASS: u32 = 121;
const CMD_GROUP_CYAN: u32 = 122;
const CMD_GROUP_EMERALD: u32 = 123;
const CMD_GROUP_ROSE: u32 = 124;
const CMD_GROUP_VIOLET: u32 = 125;
const CMD_GROUP_CLEAR: u32 = 126;

const MID_OPEN: usize = 201;
const MID_CLEAR: usize = 202;
const MID_SAVE: usize = 203;
const MID_CLOSE: usize = 204;
const MID_ACT1: usize = 205;
const MID_ACT2: usize = 206;
const MID_ACT3: usize = 207;
const MID_LIST: usize = 210;
const MID_SEARCH: usize = 211;
const OMNI_LIST_ID: usize = 301;

const WORKSPACES: [(&str, &str, u32); 3] = [
    ("perso", "P", rgb(242, 201, 125)),
    ("travail", "T", rgb(56, 189, 248)),
    ("dev", "D", rgb(52, 211, 153)),
];

const SHORTCUT_LINES: [&str; 27] = [
    "Ctrl+T              New tab",
    "Ctrl+Shift+N        Detach active tab to new window",
    "Ctrl+Shift+I        New InPrivate tab [P]",
    "Ctrl+Shift+G        Quick domain switcher (by origin)",
    "Ctrl+W              Close current tab",
    "Ctrl+Shift+T        Reopen closed tab",
    "Ctrl+Shift+H        Recently closed tabs picker (25)",
    "Ctrl+Shift+Delete   Clear browsing data modal",
    "Ctrl+Shift+P        Capture PNG screenshot",
    "Tab / Shift+Tab     Cycle toolbar/tabs focus (F6/Alt+D)",
    "Shift+Esc           Native Tab Task Manager",
    "Ctrl+L              Focus address bar (calc + frecency)",
    "Ctrl+K              Command palette & actions",
    "Ctrl+F              Find in page",
    "Ctrl+\\              Toggle Split-View dual pane",
    "Ctrl+Shift+D        Toggle Force Dark CSS",
    "Ctrl+Shift+R        Reading List modal",
    "Ctrl+Shift+E        Per-domain scratchpad notes",
    "Ctrl+Shift+S        Named session snapshots",
    "Ctrl+Alt+R          C99 XL-Engine Offline Reader",
    "Ctrl+P              Print current tab",
    "Ctrl+H              History modal",
    "Ctrl+J              Downloads modal",
    "Ctrl+,              Settings modal",
    "Ctrl+/              Keyboard shortcuts cheat-sheet",
    "Ctrl+M / Ctrl+D     Mute tab / Bookmark page",
    "XBUTTON1/2, Alt+←/→ Back / Forward (F11 Full, F12 Dev)",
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

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct MonitorInfo {
    cb_size: u32,
    rc_monitor: Rect,
    rc_work: Rect,
    dw_flags: u32,
}

#[repr(C)]
struct HighContrastW {
    cb_size: u32,
    dw_flags: u32,
    lpsz_default_scheme: *mut u16,
}

#[repr(C)]
#[derive(Default)]
struct ProcessMemoryCounters {
    cb: u32,
    page_fault_count: u32,
    peak_working_set_size: usize,
    working_set_size: usize,
    quota_peak_paged_pool_usage: usize,
    quota_paged_pool_usage: usize,
    quota_peak_non_paged_pool_usage: usize,
    quota_non_paged_pool_usage: usize,
    pagefile_usage: usize,
    peak_pagefile_usage: usize,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct BlendFunction {
    blend_op: u8,
    blend_flags: u8,
    source_constant_alpha: u8,
    alpha_format: u8,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct FileTime {
    dw_low_date_time: u32,
    dw_high_date_time: u32,
}

#[repr(C)]
struct DevModeW {
    dm_device_name: [u16; 32],
    dm_spec_version: u16,
    dm_driver_version: u16,
    dm_size: u16,
    dm_driver_extra: u16,
    dm_fields: u32,
    dm_union: [u8; 16],
    dm_color: i16,
    dm_duplex: i16,
    dm_y_resolution: i16,
    dm_tt_option: i16,
    dm_collate: i16,
    dm_form_name: [u16; 32],
    dm_log_pixels: u16,
    dm_bits_per_pel: u32,
    dm_pels_width: u32,
    dm_pels_height: u32,
    dm_display_flags: u32,
    dm_display_frequency: u32,
    dm_icm_method: u32,
    dm_icm_intent: u32,
    dm_media_type: u32,
    dm_dither_type: u32,
    dm_reserved1: u32,
    dm_reserved2: u32,
    dm_panning_width: u32,
    dm_panning_height: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct XInputGamepad {
    w_buttons: u16,
    b_left_trigger: u8,
    b_right_trigger: u8,
    s_thumb_lx: i16,
    s_thumb_ly: i16,
    s_thumb_rx: i16,
    s_thumb_ry: i16,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct XInputState {
    dw_packet_number: u32,
    gamepad: XInputGamepad,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct PointsS {
    x: i16,
    y: i16,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct GestureInfo {
    cb_size: u32,
    dw_flags: u32,
    dw_id: u32,
    hwnd_target: *mut c_void,
    pts_location: PointsS,
    dw_instance_id: u32,
    dw_sequence_id: u32,
    ull_arguments: u64,
    cb_extra_args: u32,
}

impl Default for GestureInfo {
    fn default() -> Self {
        Self {
            cb_size: std::mem::size_of::<Self>() as u32,
            dw_flags: 0,
            dw_id: 0,
            hwnd_target: ptr::null_mut(),
            pts_location: PointsS::default(),
            dw_instance_id: 0,
            dw_sequence_id: 0,
            ull_arguments: 0,
            cb_extra_args: 0,
        }
    }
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
    fn ClientToScreen(hwnd: *mut c_void, pt: *mut Point) -> i32;
    fn MoveWindow(hwnd: *mut c_void, x: i32, y: i32, w: i32, h: i32, repaint: i32) -> i32;
    fn SetWindowPos(
        hwnd: *mut c_void,
        after: *mut c_void,
        x: i32,
        y: i32,
        cx: i32,
        cy: i32,
        flags: u32,
    ) -> i32;
    fn SetLayeredWindowAttributes(
        hwnd: *mut c_void,
        cr_key: u32,
        b_alpha: u8,
        dw_flags: u32,
    ) -> i32;
    fn SetFocus(hwnd: *mut c_void) -> *mut c_void;
    fn GetFocus() -> *mut c_void;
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
    fn SetTimer(
        hwnd: *mut c_void,
        id: usize,
        elapse: u32,
        func: Option<unsafe extern "system" fn(*mut c_void, u32, usize, u32)>,
    ) -> usize;
    fn KillTimer(hwnd: *mut c_void, id: usize) -> i32;
    fn FillRect(hdc: *mut c_void, rect: *const Rect, brush: *mut c_void) -> i32;
    fn DrawTextW(hdc: *mut c_void, text: *const u16, count: i32, rect: *mut Rect, fmt: u32) -> i32;
    fn CreateSolidBrush(color: u32) -> *mut c_void;
    fn CreatePen(style: i32, width: i32, color: u32) -> *mut c_void;
    fn RoundRect(
        hdc: *mut c_void,
        left: i32,
        top: i32,
        right: i32,
        bottom: i32,
        width: i32,
        height: i32,
    ) -> i32;
    fn GetCurrentProcess() -> *mut c_void;
    fn GetGuiResources(h_process: *mut c_void, ui_flags: u32) -> u32;
    fn SetCapture(hwnd: *mut c_void) -> *mut c_void;
    fn ReleaseCapture() -> i32;
    fn SystemParametersInfoW(
        ui_action: u32,
        ui_param: u32,
        pv_param: *mut c_void,
        f_win_ini: u32,
    ) -> i32;
    fn QueryPerformanceCounter(lp_performance_count: *mut i64) -> i32;
    fn QueryPerformanceFrequency(lp_frequency: *mut i64) -> i32;
    fn LoadLibraryW(name: *const u16) -> *mut c_void;
    fn GetProcAddress(module: *mut c_void, proc_name: *const std::ffi::c_char) -> *mut c_void;
    fn FreeLibrary(module: *mut c_void) -> i32;
    fn CreateCompatibleDC(hdc: *mut c_void) -> *mut c_void;
    fn CreateCompatibleBitmap(hdc: *mut c_void, w: i32, h: i32) -> *mut c_void;
    fn CreateDIBSection(
        hdc: *mut c_void,
        pbmi: *const BitmapInfo,
        usage: u32,
        ppv_bits: *mut *mut c_void,
        h_section: *mut c_void,
        offset: u32,
    ) -> *mut c_void;
    fn GetProcessTimes(
        h_process: *mut c_void,
        creation_time: *mut FileTime,
        exit_time: *mut FileTime,
        kernel_time: *mut FileTime,
        user_time: *mut FileTime,
    ) -> i32;
    fn EnumDisplayMonitors(
        hdc: *mut c_void,
        lprc_clip: *const Rect,
        lpfn_enum: Option<unsafe extern "system" fn(*mut c_void, *mut c_void, *mut Rect, isize) -> i32>,
        dw_data: isize,
    ) -> i32;
    fn EnumDisplaySettingsW(
        device_name: *const u16,
        mode_num: u32,
        dev_mode: *mut DevModeW,
    ) -> i32;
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
    fn MonitorFromRect(lprc: *const Rect, dw_flags: u32) -> *mut c_void;
    fn GetMonitorInfoW(h_monitor: *mut c_void, lpmi: *mut MonitorInfo) -> i32;
    fn GetDpiForWindow(hwnd: *mut c_void) -> u32;
    fn SetForegroundWindow(hwnd: *mut c_void) -> i32;
    #[cfg(feature_webview2)]
    fn MessageBoxW(
        hwnd: *mut c_void,
        text: *const u16,
        caption: *const u16,
        utype: u32,
    ) -> i32;
    fn CreateFontW(
        height: i32,
        width: i32,
        escapement: i32,
        orientation: i32,
        weight: i32,
        italic: u32,
        underline: u32,
        strikeout: u32,
        charset: u32,
        out_precision: u32,
        clip_precision: u32,
        quality: u32,
        pitch_and_family: u32,
        face_name: *const u16,
    ) -> *mut c_void;
    #[cfg(feature_webview2)]
    fn Sleep(ms: u32);
}

const fn rgb(r: u32, g: u32, b: u32) -> u32 {
    r | (g << 8) | (b << 16)
}

fn to_wide_nul(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn get_window_text(hwnd: *mut c_void) -> String {
    if hwnd.is_null() {
        return String::new();
    }
    let len = unsafe { GetWindowTextLengthW(hwnd) };
    if len <= 0 {
        return String::new();
    }
    let mut buf = vec![0_u16; (len + 1) as usize];
    let got = unsafe { GetWindowTextW(hwnd, buf.as_mut_ptr(), len + 1) };
    if got > 0 {
        String::from_utf16_lossy(&buf[..got as usize])
    } else {
        String::new()
    }
}

pub fn group_color(group_id: Option<u8>) -> Option<(&'static str, u32)> {
    match group_id {
        Some(1) => Some(("Brass", rgb(242, 201, 125))),
        Some(2) => Some(("Cyan", rgb(56, 189, 248))),
        Some(3) => Some(("Emerald", rgb(52, 211, 153))),
        Some(4) => Some(("Rose", rgb(244, 63, 94))),
        Some(5) => Some(("Violet", rgb(167, 139, 250))),
        _ => None,
    }
}

fn url_encode_query(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(b as char);
            }
            b' ' => out.push('+'),
            other => {
                out.push('%');
                const HEX: &[u8; 16] = b"0123456789ABCDEF";
                out.push(HEX[(other >> 4) as usize] as char);
                out.push(HEX[(other & 0x0F) as usize] as char);
            }
        }
    }
    out
}

fn format_search_url(engine: &str, query: &str) -> String {
    let enc = url_encode_query(query);
    if engine.contains("{q}") {
        engine.replace("{q}", &enc)
    } else {
        format!("{engine}{enc}")
    }
}

fn hex_val(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

fn percent_decode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let (Some(hi), Some(lo)) = (hex_val(bytes[i + 1]), hex_val(bytes[i + 2])) {
                out.push((hi << 4) | lo);
                i += 3;
                continue;
            }
        }
        if bytes[i] == b'+' {
            out.push(b' ');
        } else {
            out.push(bytes[i]);
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn split_url_parts(url: &str) -> (&str, &str, &str) {
    let (before_hash, hash) = match url.find('#') {
        Some(pos) => (&url[..pos], &url[pos..]),
        None => (url, ""),
    };
    let (base, query) = match before_hash.find('?') {
        Some(pos) => (&before_hash[..pos], &before_hash[pos + 1..]),
        None => (before_hash, ""),
    };
    (base, query, hash)
}

fn find_query_param<'a>(query: &'a str, key: &str) -> Option<&'a str> {
    for pair in query.split('&') {
        if let Some((k, v)) = pair.split_once('=') {
            if k.eq_ignore_ascii_case(key) && !v.is_empty() {
                return Some(v);
            }
        }
    }
    None
}

fn is_safe_http_url(url: &str) -> bool {
    let low = url.trim().to_ascii_lowercase();
    low.starts_with("http://") || low.starts_with("https://")
}

/// Unwraps known redirect wrappers safely (refuses non-http/https targets).
pub fn unwrap_redirect_url(url: &str) -> String {
    let mut cur = url.trim().to_owned();
    for _ in 0..3 {
        let Some(host) = extract_host(&cur) else {
            break;
        };
        let (base, query, _hash) = split_url_parts(&cur);
        if query.is_empty() {
            break;
        }
        let path_low = base
            .find("://")
            .map(|p| &base[p + 3..])
            .and_then(|rest| rest.find('/').map(|s| &rest[s..]))
            .unwrap_or("/")
            .to_ascii_lowercase();

        let encoded_target = if (host == "google.com" || host.ends_with(".google.com"))
            && path_low.starts_with("/url")
        {
            find_query_param(query, "q").or_else(|| find_query_param(query, "url"))
        } else if (host == "l.facebook.com" || host == "lm.facebook.com")
            && path_low.starts_with("/l.php")
        {
            find_query_param(query, "u")
        } else if host == "out.reddit.com"
            || host == "safelinks.protection.outlook.com"
            || host.ends_with(".safelinks.protection.outlook.com")
        {
            find_query_param(query, "url")
        } else {
            None
        };

        let Some(raw_target) = encoded_target else {
            break;
        };
        let decoded = percent_decode(raw_target);
        let decoded_trim = decoded.trim();
        if !is_safe_http_url(decoded_trim) {
            // Refuse unsafe unwrapped target (javascript:, data:, file:, etc.)
            break;
        }
        if decoded_trim == cur {
            break;
        }
        cur = decoded_trim.to_owned();
    }
    cur
}

fn is_tracking_param(key: &str) -> bool {
    let low = key.to_ascii_lowercase();
    low.starts_with("utm_")
        || matches!(
            low.as_str(),
            "fbclid" | "gclid" | "msclkid" | "mc_eid" | "igshid" | "si"
        )
}

/// Strips tracking query parameters (`utm_*`, `fbclid`, `gclid`, `msclkid`, `mc_eid`, `igshid`, `si`).
pub fn strip_tracking_params(url: &str) -> (String, usize) {
    let (base, query, hash) = split_url_parts(url);
    if query.is_empty() {
        return (url.to_owned(), 0);
    }
    let mut kept: Vec<&str> = Vec::new();
    let mut stripped = 0_usize;
    for pair in query.split('&') {
        if pair.is_empty() {
            continue;
        }
        let key = pair.split_once('=').map(|(k, _)| k).unwrap_or(pair);
        if is_tracking_param(key) {
            stripped += 1;
        } else {
            kept.push(pair);
        }
    }
    if stripped == 0 {
        return (url.to_owned(), 0);
    }
    let out = if kept.is_empty() {
        format!("{base}{hash}")
    } else {
        format!("{base}?{}{hash}", kept.join("&"))
    };
    (out, stripped)
}

/// Smart redirect unwrapper followed by tracking-param stripping.
pub fn sanitize_nav_url(url: &str) -> (String, usize) {
    if !is_safe_http_url(url) {
        return (url.to_owned(), 0);
    }
    let unwrapped = unwrap_redirect_url(url);
    strip_tracking_params(&unwrapped)
}

// Pure-Rust safe instant math evaluator (`+ - * / ( ) %`, `0x` hex -> dec). No eval/shell.
struct CalcParser<'a> {
    src: &'a [u8],
    pos: usize,
    depth: usize,
    saw_hex: bool,
    saw_op_or_hex: bool,
}

impl<'a> CalcParser<'a> {
    fn skip_ws(&mut self) {
        while self.pos < self.src.len() && self.src[self.pos].is_ascii_whitespace() {
            self.pos += 1;
        }
    }

    fn parse_expr(&mut self) -> Option<f64> {
        let mut acc = self.parse_term()?;
        loop {
            self.skip_ws();
            let Some(&op) = self.src.get(self.pos) else {
                break;
            };
            if op != b'+' && op != b'-' {
                break;
            }
            self.pos += 1;
            self.saw_op_or_hex = true;
            let rhs = self.parse_term()?;
            acc = if op == b'+' { acc + rhs } else { acc - rhs };
            if !acc.is_finite() {
                return None;
            }
        }
        Some(acc)
    }

    fn parse_term(&mut self) -> Option<f64> {
        let mut acc = self.parse_unary()?;
        loop {
            self.skip_ws();
            let Some(&op) = self.src.get(self.pos) else {
                break;
            };
            if op != b'*' && op != b'/' && op != b'%' {
                break;
            }
            self.pos += 1;
            self.saw_op_or_hex = true;
            let rhs = self.parse_unary()?;
            acc = match op {
                b'*' => acc * rhs,
                b'/' => {
                    if rhs.abs() == 0.0 {
                        return None;
                    }
                    acc / rhs
                }
                b'%' => {
                    if rhs.abs() == 0.0 {
                        return None;
                    }
                    acc % rhs
                }
                _ => return None,
            };
            if !acc.is_finite() {
                return None;
            }
        }
        Some(acc)
    }

    fn parse_unary(&mut self) -> Option<f64> {
        self.skip_ws();
        self.depth += 1;
        if self.depth > 32 {
            return None;
        }
        let val = match self.src.get(self.pos).copied() {
            Some(b'+') => {
                self.pos += 1;
                self.parse_unary()
            }
            Some(b'-') => {
                self.pos += 1;
                self.saw_op_or_hex = true;
                self.parse_unary().map(|v| -v)
            }
            _ => self.parse_primary(),
        };
        self.depth -= 1;
        val
    }

    fn parse_primary(&mut self) -> Option<f64> {
        self.skip_ws();
        if self.src.get(self.pos) == Some(&b'(') {
            self.pos += 1;
            self.saw_op_or_hex = true;
            let v = self.parse_expr()?;
            self.skip_ws();
            if self.src.get(self.pos) != Some(&b')') {
                return None;
            }
            self.pos += 1;
            return Some(v);
        }
        // Hex literal: 0x...
        if self.src.get(self.pos) == Some(&b'0')
            && matches!(self.src.get(self.pos + 1), Some(b'x') | Some(b'X'))
        {
            self.pos += 2;
            let start = self.pos;
            let mut acc: u64 = 0;
            while let Some(&b) = self.src.get(self.pos) {
                if let Some(d) = hex_val(b) {
                    acc = acc.checked_mul(16)?.checked_add(u64::from(d))?;
                    self.pos += 1;
                } else {
                    break;
                }
            }
            if self.pos == start {
                return None;
            }
            self.saw_hex = true;
            self.saw_op_or_hex = true;
            return Some(acc as f64);
        }
        // Decimal number
        let start = self.pos;
        let mut saw_dot = false;
        while let Some(&b) = self.src.get(self.pos) {
            if b.is_ascii_digit() {
                self.pos += 1;
            } else if b == b'.' && !saw_dot {
                saw_dot = true;
                self.pos += 1;
            } else {
                break;
            }
        }
        if self.pos == start {
            return None;
        }
        let s = std::str::from_utf8(&self.src[start..self.pos]).ok()?;
        let v = s.parse::<f64>().ok()?;
        v.is_finite().then_some(v)
    }
}

fn format_number_clean(v: f64) -> String {
    if !v.is_finite() {
        return String::new();
    }
    let clean = if v.abs() < 1e-12 { 0.0 } else { v };
    if (clean - clean.round()).abs() < 1e-9 && clean.abs() < 1e15 {
        format!("{:.0}", clean.round())
    } else {
        let s = format!("{clean:.8}");
        s.trim_end_matches('0').trim_end_matches('.').to_owned()
    }
}

/// Evaluates safe arithmetic / hex expressions for the omnibox instant calculator.
/// Returns `Some((dropdown_label, plain_result))` when valid.
pub fn format_calc_result(raw: &str) -> Option<(String, String)> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.len() > 128 {
        return None;
    }
    let expr = trimmed.strip_prefix('=').map(str::trim).unwrap_or(trimmed);
    if expr.is_empty() || !expr.bytes().any(|b| b.is_ascii_digit()) {
        return None;
    }
    let mut parser = CalcParser {
        src: expr.as_bytes(),
        pos: 0,
        depth: 0,
        saw_hex: false,
        saw_op_or_hex: false,
    };
    let val = parser.parse_expr()?;
    parser.skip_ws();
    if parser.pos != parser.src.len() || !parser.saw_op_or_hex || !val.is_finite() {
        return None;
    }
    let plain = format_number_clean(val);
    if plain.is_empty() {
        return None;
    }
    let label = if parser.saw_hex && val >= 0.0 && val <= (u64::MAX as f64) && (val - val.round()).abs() < 1e-9 {
        let iv = val.round() as u64;
        format!("[=] {plain}  (0x{iv:X})")
    } else {
        format!("[=] {plain}")
    };
    Some((label, plain))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum AppAction {
    Back,
    Forward,
    Refresh,
    Stop,
    Home,
}

fn map_xbutton(w_param: usize) -> Option<AppAction> {
    let btn = (w_param >> 16) & 0xFFFF;
    match btn {
        XBUTTON1 => Some(AppAction::Back),
        XBUTTON2 => Some(AppAction::Forward),
        _ => None,
    }
}

fn map_appcommand(l_param: isize) -> Option<AppAction> {
    let cmd = (((l_param >> 16) & 0xFFFF) as usize) & 0x0FFF;
    match cmd {
        APPCOMMAND_BROWSER_BACKWARD => Some(AppAction::Back),
        APPCOMMAND_BROWSER_FORWARD => Some(AppAction::Forward),
        APPCOMMAND_BROWSER_REFRESH => Some(AppAction::Refresh),
        APPCOMMAND_BROWSER_STOP => Some(AppAction::Stop),
        APPCOMMAND_BROWSER_HOME => Some(AppAction::Home),
        _ => None,
    }
}

fn clamp_rect_to_work_area(rc: Rect, work: Rect) -> Rect {
    let work_w = (work.right - work.left).max(1);
    let work_h = (work.bottom - work.top).max(1);
    let w = (rc.right - rc.left).clamp(400.min(work_w), work_w);
    let h = (rc.bottom - rc.top).clamp(300.min(work_h), work_h);
    let left = rc.left.clamp(work.left, work.right - w);
    let top = rc.top.clamp(work.top, work.bottom - h);
    Rect {
        left,
        top,
        right: left + w,
        bottom: top + h,
    }
}

unsafe fn clamp_to_nearest_monitor(rc: Rect) -> Rect {
    let hmon = MonitorFromRect(&rc, MONITOR_DEFAULTTONEAREST);
    if hmon.is_null() {
        return rc;
    }
    let mut mi = MonitorInfo {
        cb_size: std::mem::size_of::<MonitorInfo>() as u32,
        ..MonitorInfo::default()
    };
    if GetMonitorInfoW(hmon, &mut mi) != 0 {
        clamp_rect_to_work_area(rc, mi.rc_work)
    } else {
        rc
    }
}

fn rgba_to_bgra_inplace(fb: &mut [u8]) {
    for px in fb.chunks_exact_mut(4) {
        px.swap(0, 2);
    }
}

fn build_reader_html(
    title: &str,
    url: &str,
    note: &str,
    blocked_count: u64,
    adblock_paused: bool,
) -> String {
    let t = html_escape(if title.trim().is_empty() {
        "XENO Offline Reader"
    } else {
        title.trim()
    });
    let u = html_escape(url.trim());
    let shield = if adblock_paused {
        "PAUSED (allowlisted)"
    } else {
        "ACTIVE"
    };
    let note_block = if note.trim().is_empty() {
        String::new()
    } else {
        format!(
            "<div style=\"padding:12px;margin-bottom:14px;background:#161b26;border:1px solid #2a3040;color:#f3efe6;\"><b>Domain Note:</b> {}</div>",
            html_escape(note.trim())
        )
    };
    format!(
        "<!doctype html><html><body style=\"background:#06070a;color:#f3efe6;padding:24px;\">\
        <div style=\"padding:20px;margin-bottom:16px;background:#0d1017;border:1px solid #2a3040;\">\
        <h1 style=\"color:#f2c97d;margin-bottom:8px;\">{t}</h1>\
        <p style=\"color:#9ba4b5;margin-bottom:8px;\">{u}</p>\
        <p style=\"color:#34d399;\">C99 XL-Engine Offline Reader · Shield: {shield} · Blocked: {blocked_count}</p>\
        </div>\
        {note_block}\
        <div style=\"padding:20px;background:#0d1017;border:1px solid #202634;\">\
        <p style=\"color:#f3efe6;margin-bottom:10px;\">Rendered directly by statically linked C99 xl_layout_paint_doc into a 32-bit Win32 DIB canvas via StretchDIBits.</p>\
        <p style=\"color:#8e96a8;\">Zero browser process overhead · Press Esc to close · Mouse wheel to scroll.</p>\
        </div></body></html>"
    )
}

fn normalize_url_with_engine(raw: &str, search_engine: &str) -> String {
    let s = raw.trim();
    if s.is_empty() || s.eq_ignore_ascii_case("xeno://newtab") {
        return "xeno://newtab".to_owned();
    }
    if let Some((bang, rest)) = s.split_once(' ') {
        let q = rest.trim();
        if !q.is_empty() {
            let enc = url_encode_query(q);
            match bang.to_ascii_lowercase().as_str() {
                "!gh" => return format!("https://github.com/search?q={enc}"),
                "!w" => return format!("https://en.wikipedia.org/w/index.php?search={enc}"),
                "!yt" => return format!("https://www.youtube.com/results?search_query={enc}"),
                "!mdn" => return format!("https://developer.mozilla.org/en-US/search?q={enc}"),
                "!so" => return format!("https://stackoverflow.com/search?q={enc}"),
                "!ddg" => return format!("https://duckduckgo.com/?q={enc}"),
                _ => {}
            }
        }
    }
    let low = s.to_ascii_lowercase();
    if low.starts_with("http://") || low.starts_with("https://") {
        return sanitize_nav_url(s).0;
    }
    if low.starts_with("data:") || low == "about:blank" {
        return s.to_owned();
    }
    if s.contains(' ') || !s.contains('.') {
        return format_search_url(search_engine, s);
    }
    sanitize_nav_url(&format!("https://{s}")).0
}

#[cfg(test)]
fn normalize_url(raw: &str) -> String {
    normalize_url_with_engine(raw, crate::store::DEFAULT_SEARCH_ENGINE)
}

fn html_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for ch in s.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#39;"),
            _ => out.push(ch),
        }
    }
    out
}

fn build_newtab_html(
    ws_id: &str,
    bookmarks: &[Bookmark],
    tab_count: usize,
    blocked: u64,
    downloads: usize,
    history: usize,
    search_engine: &str,
) -> String {
    let mut cards = String::new();
    for bm in bookmarks.iter().take(12) {
        let title = html_escape(&bm.title);
        let url = html_escape(&bm.url);
        let initial = html_escape(
            &bm.title
                .chars()
                .next()
                .map(|c| c.to_ascii_uppercase().to_string())
                .unwrap_or_else(|| "?".to_owned()),
        );
        cards.push_str(&format!(
            "<a class=\"card\" href=\"{url}\"><div class=\"ic\">{initial}</div><div class=\"nm\">{title}</div></a>"
        ));
    }
    let ws = html_escape(&ws_id.to_ascii_uppercase());
    let engine_js = json_escape_str(search_engine);
    format!(
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>XENO New Tab</title>\
        <style>body{{margin:0;background:#06070a;color:#f3efe6;font-family:'Segoe UI',system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;padding:56px 24px;}}\
        h1{{letter-spacing:.28em;font-size:28px;margin:0 0 6px;color:#f2c97d;}}\
        .sub{{font-size:12px;color:#8e96a8;margin-bottom:28px;letter-spacing:.08em;}}\
        form{{width:min(620px,92vw);margin-bottom:32px;display:flex;gap:8px;}}\
        input{{flex:1;background:#0d1017;border:1px solid #2a3040;border-radius:10px;padding:12px 16px;color:#f3efe6;font-size:15px;outline:none;}}\
        input:focus{{border-color:#f2c97d;}}\
        .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(128px,1fr));gap:12px;width:min(760px,92vw);}}\
        .card{{background:#0d1017;border:1px solid #202634;border-radius:12px;padding:16px 12px;text-decoration:none;color:#f3efe6;display:flex;flex-direction:column;align-items:center;gap:8px;}}\
        .card:hover{{border-color:#f2c97d;background:#161b26;}}\
        .ic{{width:36px;height:36px;border-radius:9px;background:#241e12;color:#f2c97d;display:flex;align-items:center;justify-content:center;font-weight:700;}}\
        .nm{{font-size:12px;max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}}\
        .stats{{display:flex;gap:14px;flex-wrap:wrap;justify-content:center;margin-top:34px;font-size:12px;color:#9ba4b5;}}\
        .pill{{background:#0d1017;border:1px solid #202634;border-radius:999px;padding:6px 14px;}}\
        .pill b{{color:#34d399;}}</style></head><body>\
        <h1>XENO</h1><div class=\"sub\">OBSIDIAN SPEED DIAL · WORKSPACE {ws}</div>\
        <form onsubmit=\"const v=this.q.value.trim();if(!v)return false;const e={engine_js};location.href=e.includes('{{q}}')?e.replace('{{q}}',encodeURIComponent(v)):e+encodeURIComponent(v);return false;\">\
        <input name=\"q\" placeholder=\"Search the web or try !gh !w !yt !mdn !so !ddg in the address bar...\" autofocus></form>\
        <div class=\"grid\">{cards}</div>\
        <div class=\"stats\">\
        <span class=\"pill\">Tabs: <b>{tab_count}</b></span>\
        <span class=\"pill\">Shield Blocked: <b>{blocked}</b></span>\
        <span class=\"pill\">History: <b>{history}</b></span>\
        <span class=\"pill\">Downloads: <b>{downloads}</b></span>\
        </div></body></html>"
    )
}

fn build_force_dark_js(enable: bool) -> &'static str {
    if enable {
        "(() => { try { let s = document.getElementById('__xeno_dark'); if (!s) { s = document.createElement('style'); s.id = '__xeno_dark'; s.textContent = 'html{filter:invert(0.92) hue-rotate(180deg)!important;background:#0a0c12!important;}img,video,picture,canvas,svg{filter:invert(1) hue-rotate(180deg)!important;}'; (document.head || document.documentElement).appendChild(s); } } catch(_) {} })()"
    } else {
        "(() => { try { const s = document.getElementById('__xeno_dark'); if (s) s.remove(); } catch(_) {} })()"
    }
}

/// Strictly clicks Reject / Decline / Refuse / Only Necessary cookie-banner buttons.
/// Never clicks positive consent controls. Idempotent via window flags.
pub fn build_cookie_auto_reject_js(enable: bool) -> &'static str {
    if !enable {
        return "(() => { try { window.__xenoCookieRejectOn = false; if (window.__xenoCookieRejectObs) { window.__xenoCookieRejectObs.disconnect(); window.__xenoCookieRejectObs = null; } } catch(_) {} })()";
    }
    "(() => { try { \
window.__xenoCookieRejectOn = true; \
if (window.__xenoCookieRejectInstalled) return; \
window.__xenoCookieRejectInstalled = true; \
const SELECTORS = ['#onetrust-reject-all-handler','.ot-pc-refuse-all-handler','#CybotCookiebotDialogBodyButtonDecline','[data-testid=\"reject-all\"]','[data-cookiebanner=\"reject_button\"]','[data-role=\"reject\"]']; \
const EXACT_REJECT = /^(reject|reject all|reject non-essential|reject optional|reject cookies|decline|decline all|decline cookies|refuse|refuse all|refuse non-essential|only necessary|necessary only|essential only|only essential|strictly necessary only|use necessary only|tout refuser|refuser|refuser tout|continuer sans|uniquement n[e\\u00e9]cessaires|seulement n[e\\u00e9]cessaires|alle ablehnen|ablehnen|nur notwendige|nur erforderliche|rechazar|rechazar todo|solo necesarias|[u\\u00fa]nicamente necesarias|rifiuta|rifiuta tutto|solo necessari)$/i; \
const BANNER_HINT = /(cookie|consent|gdpr|onetrust|cookiebot|didomi|cmp|privacy|banner)/i; \
let clicks = 0; let timer = null; \
const isVisible = (el) => { if (!el) return false; const r = el.getBoundingClientRect(); if (r.width <= 0 || r.height <= 0) return false; const st = getComputedStyle(el); return st.display !== 'none' && st.visibility !== 'hidden' && st.opacity !== '0'; }; \
const inBanner = (el) => { let cur = el; for (let i = 0; i < 8 && cur; i++) { const idc = ((cur.id || '') + ' ' + (typeof cur.className === 'string' ? cur.className : '') + ' ' + (cur.getAttribute && cur.getAttribute('role') || '')).toLowerCase(); if (BANNER_HINT.test(idc)) return true; cur = cur.parentElement; } return false; }; \
const scan = () => { \
if (!window.__xenoCookieRejectOn || clicks >= 5) return; \
for (const sel of SELECTORS) { const el = document.querySelector(sel); if (el && isVisible(el)) { clicks++; el.click(); return; } } \
const cands = document.querySelectorAll('button, [role=\"button\"], input[type=\"button\"], a'); \
for (let i = 0; i < cands.length && i < 200; i++) { \
const el = cands[i]; if (!isVisible(el) || !inBanner(el)) continue; \
const raw = ((el.innerText || el.value || el.getAttribute('aria-label') || '')).replace(/\\s+/g, ' ').trim(); \
if (raw && raw.length <= 48 && EXACT_REJECT.test(raw)) { clicks++; el.click(); return; } \
} }; \
const schedule = () => { if (!window.__xenoCookieRejectOn || timer) return; timer = setTimeout(() => { timer = null; scan(); }, 250); }; \
scan(); \
if (document.documentElement) { const obs = new MutationObserver(schedule); obs.observe(document.documentElement, { childList: true, subtree: true }); window.__xenoCookieRejectObs = obs; setTimeout(() => { if (window.__xenoCookieRejectObs === obs) { obs.disconnect(); window.__xenoCookieRejectObs = null; } }, 15000); } \
} catch(_) {} })()"
}

/// Optional deterministic fingerprint normalization script. Returns empty string when disabled.
pub fn build_fingerprint_guard_js(enable: bool) -> &'static str {
    if !enable {
        return "";
    }
    "(() => { try { \
if (window.__xenoFpGuardInstalled) return; \
window.__xenoFpGuardInstalled = true; \
const seedStr = (location && location.origin) || 'xeno'; \
let seed = 2166136261 >>> 0; \
for (let i = 0; i < seedStr.length; i++) { seed ^= seedStr.charCodeAt(i); seed = Math.imul(seed, 16777619) >>> 0; } \
const noise = (n) => (((seed ^ (n * 2654435761)) >>> 0) % 3) - 1; \
try { Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 4, configurable: true }); } catch(_) {} \
try { Object.defineProperty(navigator, 'deviceMemory', { get: () => 4, configurable: true }); } catch(_) {} \
if (typeof CanvasRenderingContext2D !== 'undefined' && CanvasRenderingContext2D.prototype.getImageData) { \
const orig = CanvasRenderingContext2D.prototype.getImageData; \
CanvasRenderingContext2D.prototype.getImageData = function() { \
const img = orig.apply(this, arguments); \
try { const d = img && img.data; if (d && d.length >= 16) { for (let i = 2; i < Math.min(d.length, 64); i += 16) { d[i] = Math.max(0, Math.min(255, d[i] + noise(i))); } } } catch(_) {} \
return img; }; } \
if (typeof WebGLRenderingContext !== 'undefined' && WebGLRenderingContext.prototype.getParameter) { \
const origGl = WebGLRenderingContext.prototype.getParameter; \
WebGLRenderingContext.prototype.getParameter = function(p) { \
if (p === 0x9245) return 'Generic Vendor'; \
if (p === 0x9246) return 'Generic Renderer'; \
return origGl.apply(this, arguments); }; } \
if (typeof AudioBuffer !== 'undefined' && AudioBuffer.prototype.getChannelData) { \
const origAud = AudioBuffer.prototype.getChannelData; \
AudioBuffer.prototype.getChannelData = function() { \
const buf = origAud.apply(this, arguments); \
try { if (buf && buf.length > 0 && !this.__xenoAudNoised) { this.__xenoAudNoised = true; buf[0] = buf[0] + noise(7) * 1e-7; } } catch(_) {} \
return buf; }; } \
} catch(_) {} })()"
}

/// Returns `(gdi_objects, user_objects)` owned by the current process via Win32 `GetGuiResources`.
pub fn get_gui_resources() -> (u32, u32) {
    #[cfg(windows)]
    unsafe {
        let proc_h = GetCurrentProcess();
        let gdi = GetGuiResources(proc_h, GR_GDIOBJECTS);
        let usr = GetGuiResources(proc_h, GR_USEROBJECTS);
        (gdi, usr)
    }
    #[cfg(not(windows))]
    {
        (0, 0)
    }
}

pub fn qpc_now() -> Option<i64> {
    #[cfg(windows)]
    unsafe {
        let mut val = 0_i64;
        if QueryPerformanceCounter(&mut val) != 0 {
            Some(val)
        } else {
            None
        }
    }
    #[cfg(not(windows))]
    {
        None
    }
}

pub fn qpc_freq() -> Option<i64> {
    #[cfg(windows)]
    unsafe {
        let mut val = 0_i64;
        if QueryPerformanceFrequency(&mut val) != 0 && val > 0 {
            Some(val)
        } else {
            None
        }
    }
    #[cfg(not(windows))]
    {
        None
    }
}

pub fn qpc_elapsed_ms(start: i64, end: i64, freq: i64) -> f64 {
    if freq <= 0 || end < start {
        return 0.0;
    }
    ((end - start) as f64) * 1000.0 / (freq as f64)
}

pub fn working_set_bytes_to_kb(bytes: usize) -> u64 {
    (bytes as u64) / 1024
}

/// Converts Win32 `GetProcessTimes` kernel + user FILETIME `(low, high)` pairs (100ns ticks) to ms.
pub fn filetime_pair_to_cpu_ms(kernel: (u32, u32), user: (u32, u32)) -> f64 {
    let k = (u64::from(kernel.1) << 32) | u64::from(kernel.0);
    let u = (u64::from(user.1) << 32) | u64::from(user.0);
    (k.saturating_add(u) as f64) / 10_000.0
}

pub fn format_cpu_ms(ms: f64) -> String {
    let clean = if ms.is_finite() && ms >= 0.0 { ms } else { 0.0 };
    format!("{clean:.2}")
}

/// Returns total process CPU time (kernel + user) in milliseconds via `GetProcessTimes`.
pub fn get_process_cpu_ms() -> f64 {
    #[cfg(windows)]
    unsafe {
        let mut creation = FileTime::default();
        let mut exit = FileTime::default();
        let mut kernel = FileTime::default();
        let mut user = FileTime::default();
        if GetProcessTimes(
            GetCurrentProcess(),
            &mut creation,
            &mut exit,
            &mut kernel,
            &mut user,
        ) != 0
        {
            filetime_pair_to_cpu_ms(
                (kernel.dw_low_date_time, kernel.dw_high_date_time),
                (user.dw_low_date_time, user.dw_high_date_time),
            )
        } else {
            0.0
        }
    }
    #[cfg(not(windows))]
    {
        0.0
    }
}

pub const fn normalize_refresh_hz(raw: u32) -> u32 {
    if raw >= 2 { raw } else { 0 }
}

pub fn format_refresh_hz(hz: u32) -> String {
    let norm = normalize_refresh_hz(hz);
    if norm > 0 {
        norm.to_string()
    } else {
        "unknown".to_owned()
    }
}

/// Reads the primary monitor refresh rate in Hz via `EnumDisplaySettingsW`.
pub fn get_monitor_refresh_hz() -> u32 {
    #[cfg(windows)]
    unsafe {
        let mut dm: DevModeW = std::mem::zeroed();
        dm.dm_size = std::mem::size_of::<DevModeW>() as u16;
        if EnumDisplaySettingsW(ptr::null(), ENUM_CURRENT_SETTINGS, &mut dm) != 0 {
            normalize_refresh_hz(dm.dm_display_frequency)
        } else {
            0
        }
    }
    #[cfg(not(windows))]
    {
        0
    }
}

#[cfg(windows)]
unsafe fn probe_dll_symbol(dll_name: &str, sym: &std::ffi::CStr) -> bool {
    let wide = to_wide_nul(dll_name);
    let hmod = LoadLibraryW(wide.as_ptr());
    if hmod.is_null() {
        return false;
    }
    let ok = !GetProcAddress(hmod, sym.as_ptr()).is_null();
    FreeLibrary(hmod);
    ok
}

/// Dynamically probes `d2d1.dll` (`D2D1CreateFactory`) and `dwrite.dll` (`DWriteCreateFactory`).
pub fn probe_d2d_dwrite() -> (bool, bool) {
    #[cfg(windows)]
    unsafe {
        (
            probe_dll_symbol("d2d1.dll", c"D2D1CreateFactory"),
            probe_dll_symbol("dwrite.dll", c"DWriteCreateFactory"),
        )
    }
    #[cfg(not(windows))]
    {
        (false, false)
    }
}

/// Dynamically probes `dxgi.dll` (`CreateDXGIFactory1`) and `vulkan-1.dll` (`vkCreateInstance`).
pub fn probe_gpu_api() -> (bool, bool) {
    #[cfg(windows)]
    unsafe {
        (
            probe_dll_symbol("dxgi.dll", c"CreateDXGIFactory1"),
            probe_dll_symbol("vulkan-1.dll", c"vkCreateInstance"),
        )
    }
    #[cfg(not(windows))]
    {
        (false, false)
    }
}

pub const fn format_d2d_dwrite_status(has_d2d: bool, has_dwrite: bool) -> &'static str {
    match (has_d2d, has_dwrite) {
        (true, true) => "OK",
        (true, false) => "D2D_ONLY",
        (false, true) => "DWRITE_ONLY",
        (false, false) => "MISSING",
    }
}

pub const fn format_gpu_api_status(has_dxgi: bool, has_vulkan: bool) -> &'static str {
    match (has_dxgi, has_vulkan) {
        (true, true) => "DXGI+VULKAN",
        (true, false) => "DXGI",
        (false, true) => "VULKAN",
        (false, false) => "NONE",
    }
}

pub fn resolve_compositor_backend(pref: &str, d2d_dwrite_ok: bool) -> &'static str {
    match crate::store::normalize_compositor(pref) {
        "d2d" | "auto" if d2d_dwrite_ok => "d2d",
        _ => "gdi",
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DoubleBufferPlan {
    pub width: i32,
    pub height: i32,
    pub backend: &'static str,
    pub use_dib: bool,
}

pub fn resolve_double_buffer_plan(
    cw: i32,
    ch: i32,
    compositor_pref: &str,
    d2d_available: bool,
) -> DoubleBufferPlan {
    DoubleBufferPlan {
        width: cw.max(1),
        height: ch.max(1),
        backend: resolve_compositor_backend(compositor_pref, d2d_available),
        use_dib: true,
    }
}

/// Parses DWM `AccentColor` REG_DWORD (`0xAABBGGRR`) into Win32 `COLORREF` (`0x00BBGGRR`).
pub const fn parse_dwm_accent_abgr(raw: u32) -> u32 {
    raw & 0x00FF_FFFF
}

/// Parses DWM `ColorizationColor` REG_DWORD (`0xAARRGGBB`) into Win32 `COLORREF` (`0x00BBGGRR`).
pub const fn parse_dwm_colorization_argb(raw: u32) -> u32 {
    rgb((raw >> 16) & 0xFF, (raw >> 8) & 0xFF, raw & 0xFF)
}

pub const fn parse_apps_use_light_theme(raw: u32) -> bool {
    raw != 0
}

#[cfg(windows)]
fn read_hkcu_dword(subkey: &str, value_name: &str) -> Option<u32> {
    unsafe {
        type RegGetValueWFn = unsafe extern "system" fn(
            *mut c_void,
            *const u16,
            *const u16,
            u32,
            *mut u32,
            *mut c_void,
            *mut u32,
        ) -> i32;
        let dll = to_wide_nul("advapi32.dll");
        let hmod = LoadLibraryW(dll.as_ptr());
        if hmod.is_null() {
            return None;
        }
        let sym = GetProcAddress(hmod, c"RegGetValueW".as_ptr());
        let out = if !sym.is_null() {
            let func: RegGetValueWFn = std::mem::transmute(sym);
            let sk = to_wide_nul(subkey);
            let vn = to_wide_nul(value_name);
            let mut data = 0_u32;
            let mut data_sz = std::mem::size_of::<u32>() as u32;
            if func(
                HKEY_CURRENT_USER as *mut c_void,
                sk.as_ptr(),
                vn.as_ptr(),
                RRF_RT_REG_DWORD,
                ptr::null_mut(),
                (&mut data as *mut u32).cast(),
                &mut data_sz,
            ) == 0
                && data_sz == 4
            {
                Some(data)
            } else {
                None
            }
        } else {
            None
        };
        FreeLibrary(hmod);
        out
    }
}

/// Reads Windows DWM accent color from `HKCU\SOFTWARE\Microsoft\Windows\DWM`.
pub fn read_system_accent_color() -> Option<u32> {
    #[cfg(windows)]
    {
        if let Some(abgr) = read_hkcu_dword("SOFTWARE\\Microsoft\\Windows\\DWM", "AccentColor") {
            return Some(parse_dwm_accent_abgr(abgr));
        }
        read_hkcu_dword("SOFTWARE\\Microsoft\\Windows\\DWM", "ColorizationColor")
            .map(parse_dwm_colorization_argb)
    }
    #[cfg(not(windows))]
    {
        None
    }
}

/// Reads `AppsUseLightTheme` from `HKCU\...\Themes\Personalize`.
pub fn read_apps_use_light_theme() -> Option<bool> {
    #[cfg(windows)]
    {
        read_hkcu_dword(
            "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
            "AppsUseLightTheme",
        )
        .map(parse_apps_use_light_theme)
    }
    #[cfg(not(windows))]
    {
        None
    }
}

#[cfg(windows)]
unsafe extern "system" fn enum_monitor_cb(
    hmon: *mut c_void,
    _hdc: *mut c_void,
    rc: *mut Rect,
    data: isize,
) -> i32 {
    let out = &mut *(data as *mut Vec<(i32, i32, i32, i32)>);
    let mut mi = MonitorInfo {
        cb_size: std::mem::size_of::<MonitorInfo>() as u32,
        ..MonitorInfo::default()
    };
    if GetMonitorInfoW(hmon, &mut mi) != 0 {
        let r = mi.rc_monitor;
        out.push((r.left, r.top, r.right, r.bottom));
    } else if !rc.is_null() {
        let r = *rc;
        out.push((r.left, r.top, r.right, r.bottom));
    }
    1
}

/// Enumerates active monitor bounds `(left, top, right, bottom)` via `EnumDisplayMonitors`.
pub fn enumerate_monitor_rects() -> Vec<(i32, i32, i32, i32)> {
    #[cfg(windows)]
    unsafe {
        let mut rects: Vec<(i32, i32, i32, i32)> = Vec::new();
        let _ = EnumDisplayMonitors(
            ptr::null_mut(),
            ptr::null(),
            Some(enum_monitor_cb),
            (&mut rects as *mut Vec<(i32, i32, i32, i32)>) as isize,
        );
        if rects.is_empty() {
            let w = GetSystemMetrics(0).max(640);
            let h = GetSystemMetrics(1).max(480);
            rects.push((0, 0, w, h));
        }
        rects
    }
    #[cfg(not(windows))]
    {
        vec![(0, 0, 1280, 820)]
    }
}

pub fn current_monitor_topology_key() -> String {
    crate::store::format_topology_key(&enumerate_monitor_rects())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GamepadAction {
    PrevTab,
    NextTab,
    Back,
    Reload,
    NewTab,
    Activate,
    HistoryBack,
    HistoryForward,
    ScrollUp,
    ScrollDown,
    FocusAddressBar,
    CloseTab,
}

/// Edge-triggered XInput button mapping (fires only on newly pressed bits `curr & !prev`).
pub fn map_xinput_buttons(prev: u16, curr: u16) -> Vec<GamepadAction> {
    let pressed = curr & !prev;
    if pressed == 0 {
        return Vec::new();
    }
    let table: [(u16, GamepadAction); 12] = [
        (XINPUT_GAMEPAD_LEFT_SHOULDER, GamepadAction::PrevTab),
        (XINPUT_GAMEPAD_RIGHT_SHOULDER, GamepadAction::NextTab),
        (XINPUT_GAMEPAD_B, GamepadAction::Back),
        (XINPUT_GAMEPAD_X, GamepadAction::Reload),
        (XINPUT_GAMEPAD_Y, GamepadAction::NewTab),
        (XINPUT_GAMEPAD_A, GamepadAction::Activate),
        (XINPUT_GAMEPAD_DPAD_LEFT, GamepadAction::HistoryBack),
        (XINPUT_GAMEPAD_DPAD_RIGHT, GamepadAction::HistoryForward),
        (XINPUT_GAMEPAD_DPAD_UP, GamepadAction::ScrollUp),
        (XINPUT_GAMEPAD_DPAD_DOWN, GamepadAction::ScrollDown),
        (XINPUT_GAMEPAD_START, GamepadAction::FocusAddressBar),
        (XINPUT_GAMEPAD_BACK, GamepadAction::CloseTab),
    ];
    let mut actions = Vec::new();
    for (mask, action) in table {
        if (pressed & mask) != 0 {
            actions.push(action);
        }
    }
    actions
}

type XInputGetStateFn = unsafe extern "system" fn(u32, *mut XInputState) -> u32;

struct XInputController {
    hmod: *mut c_void,
    get_state: Option<XInputGetStateFn>,
    prev_buttons: u16,
}

impl XInputController {
    fn unavailable() -> Self {
        Self {
            hmod: ptr::null_mut(),
            get_state: None,
            prev_buttons: 0,
        }
    }

    fn try_load() -> Self {
        #[cfg(windows)]
        unsafe {
            for dll_name in ["xinput1_4.dll", "xinput9_1_0.dll"] {
                let wide = to_wide_nul(dll_name);
                let hmod = LoadLibraryW(wide.as_ptr());
                if hmod.is_null() {
                    continue;
                }
                let sym = GetProcAddress(hmod, c"XInputGetState".as_ptr());
                if !sym.is_null() {
                    let func: XInputGetStateFn = std::mem::transmute(sym);
                    return Self {
                        hmod,
                        get_state: Some(func),
                        prev_buttons: 0,
                    };
                }
                FreeLibrary(hmod);
            }
            Self::unavailable()
        }
        #[cfg(not(windows))]
        {
            Self::unavailable()
        }
    }

    fn is_available(&self) -> bool {
        self.get_state.is_some()
    }

    fn poll_actions(&mut self) -> Vec<GamepadAction> {
        let Some(get_state) = self.get_state else {
            return Vec::new();
        };
        let mut st = XInputState::default();
        let rc = unsafe { get_state(0, &mut st) };
        if rc != 0 {
            self.prev_buttons = 0;
            return Vec::new();
        }
        let curr = st.gamepad.w_buttons;
        let actions = map_xinput_buttons(self.prev_buttons, curr);
        self.prev_buttons = curr;
        actions
    }
}

impl Drop for XInputController {
    fn drop(&mut self) {
        #[cfg(windows)]
        if !self.hmod.is_null() {
            unsafe {
                FreeLibrary(self.hmod);
            }
            self.hmod = ptr::null_mut();
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum GestureAction {
    Back,
    Forward,
    ZoomDelta(f64),
}

#[derive(Debug, Clone, Copy, Default)]
pub struct GestureTracker {
    pan_active: bool,
    pan_start_x: i32,
    pan_start_y: i32,
    zoom_active: bool,
    zoom_last_dist: u64,
}

impl GestureTracker {
    pub fn process(
        &mut self,
        dw_id: u32,
        dw_flags: u32,
        pt_x: i32,
        pt_y: i32,
        ull_arguments: u64,
    ) -> Option<GestureAction> {
        match dw_id {
            GID_PAN => {
                if (dw_flags & GF_BEGIN) != 0 {
                    self.pan_active = true;
                    self.pan_start_x = pt_x;
                    self.pan_start_y = pt_y;
                    return None;
                }
                if (dw_flags & GF_END) != 0 && self.pan_active {
                    let dx = pt_x - self.pan_start_x;
                    let dy = pt_y - self.pan_start_y;
                    self.pan_active = false;
                    if dx.abs() >= 80 && dx.abs() > dy.abs().saturating_mul(2) {
                        return Some(if dx > 0 {
                            GestureAction::Back
                        } else {
                            GestureAction::Forward
                        });
                    }
                }
                None
            }
            GID_ZOOM => {
                let dist = ull_arguments & 0xFFFF_FFFF;
                if (dw_flags & GF_BEGIN) != 0 {
                    self.zoom_active = true;
                    self.zoom_last_dist = dist;
                    return None;
                }
                let mut action = None;
                if self.zoom_active && self.zoom_last_dist > 0 && dist > 0 {
                    let ratio = (dist as f64) / (self.zoom_last_dist as f64);
                    if (ratio - 1.0).abs() >= 0.08 {
                        let delta = ((ratio - 1.0) * 0.5).clamp(-0.3, 0.3);
                        self.zoom_last_dist = dist;
                        action = Some(GestureAction::ZoomDelta(delta));
                    }
                }
                if (dw_flags & GF_END) != 0 {
                    self.zoom_active = false;
                    self.zoom_last_dist = 0;
                }
                action
            }
            GID_BEGIN | GID_END => {
                if dw_id == GID_END {
                    self.pan_active = false;
                    self.zoom_active = false;
                    self.zoom_last_dist = 0;
                }
                None
            }
            _ => None,
        }
    }
}

#[cfg(windows)]
fn decode_wm_gesture(l_param: isize) -> Option<(u32, u32, i32, i32, u64)> {
    unsafe {
        type GetGestureInfoFn = unsafe extern "system" fn(isize, *mut GestureInfo) -> i32;
        type CloseGestureInfoHandleFn = unsafe extern "system" fn(isize) -> i32;
        let user32 = to_wide_nul("user32.dll");
        let hmod = GetModuleHandleW(user32.as_ptr());
        if hmod.is_null() {
            return None;
        }
        let get_sym = GetProcAddress(hmod, c"GetGestureInfo".as_ptr());
        let close_sym = GetProcAddress(hmod, c"CloseGestureInfoHandle".as_ptr());
        if get_sym.is_null() || close_sym.is_null() {
            return None;
        }
        let get_fn: GetGestureInfoFn = std::mem::transmute(get_sym);
        let close_fn: CloseGestureInfoHandleFn = std::mem::transmute(close_sym);
        let mut gi = GestureInfo::default();
        let ok = get_fn(l_param, &mut gi) != 0;
        let _ = close_fn(l_param);
        if ok {
            Some((
                gi.dw_id,
                gi.dw_flags,
                i32::from(gi.pts_location.x),
                i32::from(gi.pts_location.y),
                gi.ull_arguments,
            ))
        } else {
            None
        }
    }
}

struct DoubleBufferGuard {
    mem_dc: *mut c_void,
    bmp: *mut c_void,
    old_bmp: *mut c_void,
}

impl DoubleBufferGuard {
    unsafe fn new(ref_hdc: *mut c_void, cw: i32, ch: i32, use_dib: bool) -> Option<Self> {
        let w = cw.max(1);
        let h = ch.max(1);
        let mem_dc = CreateCompatibleDC(ref_hdc);
        if mem_dc.is_null() {
            return None;
        }
        let mut bmp = ptr::null_mut();
        if use_dib {
            let bmi = BitmapInfo {
                bmi_header: BitmapInfoHeader {
                    bi_size: std::mem::size_of::<BitmapInfoHeader>() as u32,
                    bi_width: w,
                    bi_height: -h,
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
            let mut bits: *mut c_void = ptr::null_mut();
            bmp = CreateDIBSection(ref_hdc, &bmi, DIB_RGB_COLORS, &mut bits, ptr::null_mut(), 0);
        }
        if bmp.is_null() {
            bmp = CreateCompatibleBitmap(ref_hdc, w, h);
        }
        if bmp.is_null() {
            DeleteDC(mem_dc);
            return None;
        }
        let old_bmp = SelectObject(mem_dc, bmp);
        Some(Self {
            mem_dc,
            bmp,
            old_bmp,
        })
    }

    fn hdc(&self) -> *mut c_void {
        self.mem_dc
    }
}

impl Drop for DoubleBufferGuard {
    fn drop(&mut self) {
        unsafe {
            if !self.mem_dc.is_null() && !self.old_bmp.is_null() {
                SelectObject(self.mem_dc, self.old_bmp);
            }
            if !self.bmp.is_null() {
                DeleteObject(self.bmp);
            }
            if !self.mem_dc.is_null() {
                DeleteDC(self.mem_dc);
            }
        }
    }
}

/// Queries the current process working set (RSS) in KiB via dynamic `K32GetProcessMemoryInfo` / `psapi.dll`.
pub fn get_process_rss_kb() -> u64 {
    #[cfg(windows)]
    unsafe {
        type GetMemInfoFn = unsafe extern "system" fn(
            *mut c_void,
            *mut ProcessMemoryCounters,
            u32,
        ) -> i32;
        let k32_name = to_wide_nul("kernel32.dll");
        let k32 = GetModuleHandleW(k32_name.as_ptr());
        let mut proc_ptr: *mut c_void = ptr::null_mut();
        if !k32.is_null() {
            proc_ptr = GetProcAddress(k32, c"K32GetProcessMemoryInfo".as_ptr());
        }
        let mut psapi_loaded: *mut c_void = ptr::null_mut();
        if proc_ptr.is_null() {
            let psapi_name = to_wide_nul("psapi.dll");
            psapi_loaded = LoadLibraryW(psapi_name.as_ptr());
            if !psapi_loaded.is_null() {
                proc_ptr = GetProcAddress(psapi_loaded, c"GetProcessMemoryInfo".as_ptr());
            }
        }
        let mut rss_kb = 0_u64;
        if !proc_ptr.is_null() {
            let func: GetMemInfoFn = std::mem::transmute(proc_ptr);
            let mut pmc = ProcessMemoryCounters {
                cb: std::mem::size_of::<ProcessMemoryCounters>() as u32,
                ..ProcessMemoryCounters::default()
            };
            if func(GetCurrentProcess(), &mut pmc, pmc.cb) != 0 {
                rss_kb = working_set_bytes_to_kb(pmc.working_set_size);
            }
        }
        if !psapi_loaded.is_null() {
            FreeLibrary(psapi_loaded);
        }
        rss_kb
    }
    #[cfg(not(windows))]
    {
        0
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct JumpListTask {
    pub id: &'static str,
    pub title: &'static str,
    pub args: &'static str,
    pub description: &'static str,
}

pub fn jump_list_tasks() -> [JumpListTask; 4] {
    [
        JumpListTask {
            id: "new-tab",
            title: "New Tab",
            args: "--new-window",
            description: "Open a new XENO-Browser window",
        },
        JumpListTask {
            id: "inprivate",
            title: "InPrivate",
            args: "--ephemeral",
            description: "Browse without saving history or session",
        },
        JumpListTask {
            id: "ephemeral",
            title: "Ephemeral",
            args: "--ephemeral --new-window",
            description: "Isolated temporary profile wiped on exit",
        },
        JumpListTask {
            id: "offline-reader",
            title: "Offline Reader",
            args: "--reader",
            description: "Open C99 XL-Engine Offline Reader",
        },
    ]
}

/// Dynamically sets the Windows AppUserModelID via `shell32.dll` (`graceful fallback` if unavailable).
pub fn set_app_user_model_id(aumid: &str) -> bool {
    #[cfg(windows)]
    unsafe {
        type SetAumidFn = unsafe extern "system" fn(*const u16) -> i32;
        if aumid.trim().is_empty() {
            return false;
        }
        let dll_name = to_wide_nul("shell32.dll");
        let shell32 = LoadLibraryW(dll_name.as_ptr());
        if shell32.is_null() {
            return false;
        }
        let sym = GetProcAddress(
            shell32,
            c"SetCurrentProcessExplicitAppUserModelID".as_ptr(),
        );
        let ok = if !sym.is_null() {
            let func: SetAumidFn = std::mem::transmute(sym);
            let w = to_wide_nul(aumid);
            func(w.as_ptr()) == 0
        } else {
            false
        };
        FreeLibrary(shell32);
        ok
    }
    #[cfg(not(windows))]
    {
        let _ = aumid;
        false
    }
}

pub fn format_jumplist_report(aumid_ok: bool) -> String {
    let tasks = jump_list_tasks();
    let mut out = format!(
        "jumplist.aumid={APP_USER_MODEL_ID}\n\
         jumplist.aumid_status={}\n\
         jumplist.task_count={}\n",
        if aumid_ok { "OK" } else { "FALLBACK" },
        tasks.len()
    );
    for (i, t) in tasks.iter().enumerate() {
        out.push_str(&format!(
            "jumplist.task.{i}={}|{}|{}|{}\n",
            t.id, t.title, t.args, t.description
        ));
    }
    out.push_str("RUST_JUMPLIST=PASS");
    out
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ThemePalette {
    pub high_contrast: bool,
    pub bg: u32,
    pub nav_bg: u32,
    pub tab_bg: u32,
    pub tab_hover: u32,
    pub tab_active: u32,
    pub border: u32,
    pub text_primary: u32,
    pub text_muted: u32,
    pub text_disabled: u32,
    pub accent: u32,
    pub focus_ring: u32,
    pub loading_bar: u32,
    pub shield_ok: u32,
    pub shield_paused: u32,
    pub private_fg: u32,
    pub edit_bg: u32,
    pub status_fg: u32,
}

impl ThemePalette {
    pub const fn dark() -> Self {
        Self {
            high_contrast: false,
            bg: rgb(6, 7, 10),
            nav_bg: rgb(13, 16, 23),
            tab_bg: rgb(16, 20, 28),
            tab_hover: rgb(28, 33, 46),
            tab_active: rgb(36, 30, 18),
            border: rgb(38, 42, 54),
            text_primary: rgb(243, 239, 230),
            text_muted: rgb(145, 152, 170),
            text_disabled: rgb(82, 88, 102),
            accent: rgb(242, 201, 125),
            focus_ring: rgb(242, 201, 125),
            loading_bar: rgb(56, 189, 248),
            shield_ok: rgb(52, 211, 153),
            shield_paused: rgb(242, 201, 125),
            private_fg: rgb(167, 139, 250),
            edit_bg: rgb(10, 12, 18),
            status_fg: rgb(203, 210, 224),
        }
    }

    pub const fn high_contrast() -> Self {
        Self {
            high_contrast: true,
            bg: rgb(0, 0, 0),
            nav_bg: rgb(0, 0, 0),
            tab_bg: rgb(0, 0, 0),
            tab_hover: rgb(32, 32, 32),
            tab_active: rgb(0, 0, 128),
            border: rgb(255, 255, 255),
            text_primary: rgb(255, 255, 255),
            text_muted: rgb(255, 255, 255),
            text_disabled: rgb(160, 160, 160),
            accent: rgb(255, 255, 0),
            focus_ring: rgb(255, 255, 0),
            loading_bar: rgb(0, 255, 255),
            shield_ok: rgb(0, 255, 0),
            shield_paused: rgb(255, 255, 0),
            private_fg: rgb(0, 255, 255),
            edit_bg: rgb(0, 0, 0),
            status_fg: rgb(255, 255, 255),
        }
    }

    #[cfg(test)]
    pub const fn for_mode(hc: bool) -> Self {
        if hc {
            Self::high_contrast()
        } else {
            Self::dark()
        }
    }

    pub const fn amoled() -> Self {
        Self {
            high_contrast: false,
            bg: rgb(0, 0, 0),
            nav_bg: rgb(0, 0, 0),
            tab_bg: rgb(0, 0, 0),
            tab_hover: rgb(18, 20, 26),
            tab_active: rgb(24, 20, 12),
            border: rgb(32, 34, 42),
            text_primary: rgb(243, 239, 230),
            text_muted: rgb(145, 152, 170),
            text_disabled: rgb(82, 88, 102),
            accent: rgb(242, 201, 125),
            focus_ring: rgb(242, 201, 125),
            loading_bar: rgb(56, 189, 248),
            shield_ok: rgb(52, 211, 153),
            shield_paused: rgb(242, 201, 125),
            private_fg: rgb(167, 139, 250),
            edit_bg: rgb(0, 0, 0),
            status_fg: rgb(203, 210, 224),
        }
    }

    pub fn from_system_accent(accent_colorref: u32, light_theme: bool) -> Self {
        let accent = accent_colorref & 0x00FF_FFFF;
        if light_theme {
            Self {
                high_contrast: false,
                bg: rgb(244, 245, 248),
                nav_bg: rgb(255, 255, 255),
                tab_bg: rgb(232, 235, 242),
                tab_hover: rgb(218, 223, 234),
                tab_active: blend_colorref(rgb(255, 255, 255), accent, 48),
                border: rgb(206, 212, 224),
                text_primary: rgb(18, 22, 30),
                text_muted: rgb(88, 96, 114),
                text_disabled: rgb(148, 156, 172),
                accent,
                focus_ring: accent,
                loading_bar: accent,
                shield_ok: rgb(16, 148, 102),
                shield_paused: rgb(186, 128, 24),
                private_fg: rgb(118, 82, 210),
                edit_bg: rgb(255, 255, 255),
                status_fg: rgb(32, 38, 52),
            }
        } else {
            let mut base = Self::dark();
            base.accent = accent;
            base.focus_ring = accent;
            base.loading_bar = accent;
            base.tab_active = blend_colorref(base.bg, accent, 54);
            base
        }
    }

    pub fn system_accent() -> Self {
        let accent = read_system_accent_color().unwrap_or(rgb(242, 201, 125));
        let light = read_apps_use_light_theme().unwrap_or(false);
        Self::from_system_accent(accent, light)
    }

    pub fn for_theme(name: &str, os_hc: bool) -> Self {
        if os_hc {
            return Self::high_contrast();
        }
        match crate::store::normalize_theme_name(name) {
            "amoled" => Self::amoled(),
            "high_contrast" => Self::high_contrast(),
            "system" => Self::system_accent(),
            _ => Self::dark(),
        }
    }
}

pub fn density_scale_factor(density: &str) -> f32 {
    match crate::store::normalize_ui_density(density) {
        "compact" => 0.85,
        "touch" => 1.25,
        _ => 1.0,
    }
}

pub const fn mirror_x_rect(left: i32, right: i32, container_w: i32, rtl: bool) -> (i32, i32) {
    if rtl {
        (container_w - right, container_w - left)
    } else {
        (left, right)
    }
}

const fn mirror_rect(rc: Rect, container_w: i32, rtl: bool) -> Rect {
    let (left, right) = mirror_x_rect(rc.left, rc.right, container_w, rtl);
    Rect {
        left,
        top: rc.top,
        right,
        bottom: rc.bottom,
    }
}

pub fn tab_strip_x_rtl(x: i32, pills_w: i32, win_w: i32, rtl: bool) -> i32 {
    let mx = if rtl { win_w - 1 - x } else { x };
    mx - pills_w
}

#[allow(clippy::too_many_arguments)]
pub const fn chrome_height_for(
    tab_h: i32,
    nav_h: i32,
    bm_h: i32,
    find_h: i32,
    show_bookmarks: bool,
    show_find: bool,
    zen_mode: bool,
    app_mode: bool,
) -> i32 {
    if zen_mode || app_mode {
        0
    } else {
        tab_h
            + nav_h
            + if show_bookmarks { bm_h } else { 0 }
            + if show_find { find_h } else { 0 }
    }
}

pub fn format_taskbar_badge_title(tab_count: usize, active_downloads: usize) -> String {
    if active_downloads > 0 {
        format!(
            "({active_downloads}↓) [{tab_count}] XENO-Browser {}",
            crate::SHELL_VERSION
        )
    } else {
        format!("[{tab_count}] XENO-Browser {}", crate::SHELL_VERSION)
    }
}

pub fn backdrop_type_from_str(name: &str) -> i32 {
    match name.trim().to_ascii_lowercase().as_str() {
        "mica" => DWMSBT_MAINWINDOW,
        "acrylic" => DWMSBT_TRANSIENTWINDOW,
        "tabbed" | "mica_alt" | "mica-alt" => DWMSBT_TABBEDWINDOW,
        "auto" => DWMSBT_AUTO,
        _ => DWMSBT_NONE,
    }
}

/// Applies Windows 11 Mica/Acrylic (`DWMWA_SYSTEMBACKDROP_TYPE=38`) via dynamic `dwmapi.dll`.
/// Gracefully returns `false` on Windows 10 or non-Windows platforms.
pub fn apply_window_backdrop(hwnd: *mut c_void, backdrop_type: i32) -> bool {
    #[cfg(windows)]
    unsafe {
        if hwnd.is_null() || !(0..=4).contains(&backdrop_type) {
            return false;
        }
        type DwmSetAttrFn =
            unsafe extern "system" fn(*mut c_void, u32, *const c_void, u32) -> i32;
        let dll = to_wide_nul("dwmapi.dll");
        let hmod = LoadLibraryW(dll.as_ptr());
        if hmod.is_null() {
            return false;
        }
        let sym = GetProcAddress(hmod, c"DwmSetWindowAttribute".as_ptr());
        let ok = if !sym.is_null() {
            let func: DwmSetAttrFn = std::mem::transmute(sym);
            let val = backdrop_type;
            func(
                hwnd,
                DWMWA_SYSTEMBACKDROP_TYPE,
                (&val as *const i32).cast(),
                4,
            ) == 0
        } else {
            false
        };
        FreeLibrary(hmod);
        ok
    }
    #[cfg(not(windows))]
    {
        let _ = (hwnd, backdrop_type);
        false
    }
}

#[repr(C)]
struct ProcessPowerThrottlingState {
    version: u32,
    control_mask: u32,
    state_mask: u32,
}

pub const fn eco_qos_state(enable: bool) -> (u32, u32, u32) {
    (
        PROCESS_POWER_THROTTLING_CURRENT_VERSION,
        PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
        if enable {
            PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        } else {
            0
        },
    )
}

fn apply_eco_qos_raw(control_mask: u32, state_mask: u32) -> bool {
    #[cfg(windows)]
    unsafe {
        type SetProcInfoFn =
            unsafe extern "system" fn(*mut c_void, u32, *const c_void, u32) -> i32;
        let dll = to_wide_nul("kernel32.dll");
        let hmod = LoadLibraryW(dll.as_ptr());
        if hmod.is_null() {
            return false;
        }
        let sym = GetProcAddress(hmod, c"SetProcessInformation".as_ptr());
        let ok = if !sym.is_null() {
            let func: SetProcInfoFn = std::mem::transmute(sym);
            let st = ProcessPowerThrottlingState {
                version: PROCESS_POWER_THROTTLING_CURRENT_VERSION,
                control_mask,
                state_mask,
            };
            func(
                GetCurrentProcess(),
                PROCESS_POWER_THROTTLING_CLASS,
                (&st as *const ProcessPowerThrottlingState).cast(),
                std::mem::size_of::<ProcessPowerThrottlingState>() as u32,
            ) != 0
        } else {
            false
        };
        FreeLibrary(hmod);
        ok
    }
    #[cfg(not(windows))]
    {
        let _ = (control_mask, state_mask);
        false
    }
}

pub fn set_eco_qos(enable: bool) -> bool {
    let (_, ctrl, state) = eco_qos_state(enable);
    apply_eco_qos_raw(ctrl, state)
}

pub fn probe_eco_qos() -> bool {
    apply_eco_qos_raw(0, 0)
}

pub const fn clamp_opacity_pct(pct: u8) -> u8 {
    if pct < 50 {
        50
    } else if pct > 100 {
        100
    } else {
        pct
    }
}

pub const fn opacity_pct_to_alpha(pct: u8) -> u8 {
    let c = clamp_opacity_pct(pct) as u16;
    ((c * 255 + 50) / 100) as u8
}

pub fn set_window_topmost(hwnd: *mut c_void, topmost: bool) -> bool {
    if hwnd.is_null() {
        return false;
    }
    let after = if topmost { HWND_TOPMOST } else { HWND_NOTOPMOST };
    unsafe { SetWindowPos(hwnd, after as *mut c_void, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE) != 0 }
}

pub fn set_window_opacity(hwnd: *mut c_void, pct: u8) -> u8 {
    let clamped = clamp_opacity_pct(pct);
    if hwnd.is_null() {
        return clamped;
    }
    unsafe {
        let ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        if clamped < 100 {
            if (ex & WS_EX_LAYERED) == 0 {
                SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED);
            }
            SetLayeredWindowAttributes(hwnd, 0, opacity_pct_to_alpha(clamped), LWA_ALPHA);
        } else if (ex & WS_EX_LAYERED) != 0 {
            SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA);
            SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & !WS_EX_LAYERED);
        }
    }
    clamped
}

pub struct LaunchOptions<'a> {
    pub smoke_mode: bool,
    pub portable: bool,
    pub open_url: Option<&'a str>,
    pub proxy_server: Option<&'a str>,
    pub ephemeral: bool,
    pub ephemeral_dir: Option<&'a Path>,
    pub open_reader: bool,
    pub app_mode: bool,
    pub topmost: bool,
    pub opacity_pct: u8,
    pub backdrop_type: i32,
}

impl LaunchOptions<'_> {
    pub const fn smoke() -> Self {
        Self {
            smoke_mode: true,
            portable: false,
            open_url: None,
            proxy_server: None,
            ephemeral: false,
            ephemeral_dir: None,
            open_reader: false,
            app_mode: false,
            topmost: false,
            opacity_pct: 100,
            backdrop_type: DWMSBT_NONE,
        }
    }
}

pub fn detect_high_contrast() -> bool {
    #[cfg(windows)]
    unsafe {
        let mut hc = HighContrastW {
            cb_size: std::mem::size_of::<HighContrastW>() as u32,
            dw_flags: 0,
            lpsz_default_scheme: ptr::null_mut(),
        };
        if SystemParametersInfoW(
            SPI_GETHIGHCONTRAST,
            hc.cb_size,
            (&mut hc as *mut HighContrastW).cast(),
            0,
        ) != 0
        {
            return (hc.dw_flags & HCF_HIGHCONTRASTON) != 0;
        }
        false
    }
    #[cfg(not(windows))]
    {
        false
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ChromeMetrics {
    pub dpi_scale_pct: u32,
    pub tab_bar_h: i32,
    pub nav_bar_h: i32,
    pub bm_bar_h: i32,
    pub find_bar_h: i32,
    pub status_bar_h: i32,
    pub ws_pills_w: i32,
    pub ws_pill_step: i32,
    pub ws_pill_w: i32,
    pub font_h: i32,
    pub pad_x: i32,
    pub nav_btn_w: i32,
    pub nav_btn_gap: i32,
    pub star_btn_w: i32,
    pub shield_btn_w: i32,
    pub url_left: i32,
    pub right_reserve: i32,
    pub split_div_w: i32,
    pub tab_min_w: i32,
    pub tab_max_w: i32,
    pub tab_pin_w: i32,
    pub tab_gap: i32,
    pub tab_new_w: i32,
    pub tab_close_w: i32,
    pub find_lbl_w: i32,
    pub find_btn_w: i32,
}

impl ChromeMetrics {
    pub fn for_scale_and_density(raw_scale: f32, density: &str) -> Self {
        Self::for_scale(raw_scale * density_scale_factor(density))
    }

    pub fn for_scale(raw_scale: f32) -> Self {
        let s = raw_scale.clamp(0.75, 4.0);
        let pad_x = scale_px(8, s);
        let nav_btn_w = scale_px(28, s);
        let nav_btn_gap = scale_px(4, s);
        let star_btn_w = scale_px(32, s);
        let shield_btn_w = scale_px(102, s);
        let ws_pill_step = scale_px(30, s);
        let ws_pill_w = scale_px(27, s);
        let ws_pills_w = (pad_x - scale_px(2, s)) + 3 * ws_pill_step + scale_px(4, s);
        let url_left = pad_x + 3 * nav_btn_w + 3 * nav_btn_gap + scale_px(6, s);
        let right_reserve = pad_x + shield_btn_w + nav_btn_gap + star_btn_w + scale_px(8, s);
        Self {
            dpi_scale_pct: (s * 100.0).round() as u32,
            tab_bar_h: scale_px(TAB_BAR_H, s),
            nav_bar_h: scale_px(NAV_BAR_H, s),
            bm_bar_h: scale_px(BM_BAR_H, s),
            find_bar_h: scale_px(FIND_BAR_H, s),
            status_bar_h: scale_px(STATUS_BAR_H, s),
            ws_pills_w: ws_pills_w.max(scale_px(WS_PILLS_W, s)),
            ws_pill_step,
            ws_pill_w,
            font_h: scale_px(13, s),
            pad_x,
            nav_btn_w,
            nav_btn_gap,
            star_btn_w,
            shield_btn_w,
            url_left,
            right_reserve,
            split_div_w: scale_px(SPLIT_DIV_W, s),
            tab_min_w: scale_px(92, s),
            tab_max_w: scale_px(216, s),
            tab_pin_w: scale_px(58, s),
            tab_gap: scale_px(3, s),
            tab_new_w: scale_px(30, s),
            tab_close_w: scale_px(22, s),
            find_lbl_w: scale_px(54, s),
            find_btn_w: scale_px(32, s),
        }
    }
}

/// Validates a tab URL before passing it to a detached sibling `xeno-shell.exe --url <url>`.
pub fn validate_detach_url(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.len() > 4096 || trimmed.starts_with('-') {
        return None;
    }
    if trimmed.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return None;
    }
    let low = trimmed.to_ascii_lowercase();
    if low.starts_with("http://") || low.starts_with("https://") {
        Some(trimmed.to_owned())
    } else {
        None
    }
}

pub fn can_detach_tab(tab_count: usize, url: &str) -> Option<String> {
    if tab_count <= 1 {
        return None;
    }
    validate_detach_url(url)
}

pub fn should_detach_on_drag(y: i32, tab_bar_h: i32, dpi_scale: f32) -> bool {
    let threshold = scale_px(TAB_DETACH_DRAG_PX, dpi_scale);
    y > tab_bar_h + threshold || y < -threshold
}

pub fn drag_auto_scroll_delta(strip_x: i32, avail_w: i32, edge_px: i32, step_px: i32) -> i32 {
    if avail_w <= 0 || edge_px <= 0 {
        return 0;
    }
    if strip_x < edge_px {
        -step_px
    } else if strip_x > avail_w - edge_px {
        step_px
    } else {
        0
    }
}

fn compute_drag_ghost_rect(
    cursor_x: i32,
    cursor_y: i32,
    tab_w: i32,
    tab_h: i32,
    pills_w: i32,
    win_w: i32,
) -> Rect {
    let gw = tab_w.clamp(72, 180);
    let gh = (tab_h - 8).max(20);
    let left = (cursor_x - gw / 2).clamp(pills_w, (win_w - gw).max(pills_w));
    let top = (cursor_y - gh / 2).clamp(2, (tab_h - gh - 2).max(2));
    Rect {
        left,
        top,
        right: left + gw,
        bottom: top + gh,
    }
}

pub fn blend_colorref(bg: u32, fg: u32, alpha: u8) -> u32 {
    let a = u32::from(alpha);
    let inv = 255 - a;
    let r = ((bg & 0xFF) * inv + (fg & 0xFF) * a) / 255;
    let g = (((bg >> 8) & 0xFF) * inv + ((fg >> 8) & 0xFF) * a) / 255;
    let b = (((bg >> 16) & 0xFF) * inv + ((fg >> 16) & 0xFF) * a) / 255;
    rgb(r, g, b)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DomainSwitchEntry {
    pub ws_idx: usize,
    pub tab_idx: usize,
    pub origin: String,
    pub title: String,
    pub url: String,
}

/// Filters open tabs strictly by origin (or host fallback), sorted alphabetically by origin then title.
pub fn filter_tabs_by_origin<'a>(
    tabs: impl IntoIterator<Item = (usize, usize, &'a str, &'a str)>,
    query: &str,
) -> Vec<DomainSwitchEntry> {
    let q = query.trim().to_ascii_lowercase();
    let mut out = Vec::new();
    for (ws_idx, tab_idx, title, url) in tabs {
        let origin = origin_key(url)
            .or_else(|| extract_host(url))
            .unwrap_or_else(|| url.to_owned());
        if q.is_empty() || origin.to_ascii_lowercase().contains(&q) {
            out.push(DomainSwitchEntry {
                ws_idx,
                tab_idx,
                origin,
                title: title.to_owned(),
                url: url.to_owned(),
            });
        }
    }
    out.sort_by(|a, b| a.origin.cmp(&b.origin).then_with(|| a.title.cmp(&b.title)));
    out
}

fn wrap_userscript_js(src: &str) -> String {
    format!("(() => {{ try {{\n{src}\n}} catch(e) {{ console.error('[xeno-us]', e); }} }})();")
}

fn load_userscripts(profile_dir: &Path) -> Vec<(String, String)> {
    let dir = profile_dir.join("userscripts");
    let Ok(rd) = fs::read_dir(&dir) else {
        return Vec::new();
    };
    let mut entries: Vec<(String, PathBuf)> = Vec::new();
    for entry in rd.flatten() {
        let path = entry.path();
        if !path.is_file() {
            continue;
        }
        let name = path
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("")
            .to_owned();
        if !name.ends_with(".user.js") {
            continue;
        }
        let Ok(meta) = fs::metadata(&path) else {
            continue;
        };
        if meta.len() == 0 || meta.len() > USERSCRIPT_MAX_BYTES {
            continue;
        }
        entries.push((name, path));
    }
    entries.sort_by(|a, b| a.0.cmp(&b.0));
    let mut out = Vec::with_capacity(entries.len());
    for (name, path) in entries {
        if let Ok(code) = fs::read_to_string(&path) {
            out.push((name, code));
        }
    }
    out
}

fn frecency_score(
    title: &str,
    url: &str,
    ts: u64,
    visits: u32,
    is_bookmarked: bool,
    now_ts: u64,
    query_low: &str,
) -> u64 {
    let age = now_ts.saturating_sub(ts);
    let recency: u64 = if ts == 0 {
        15
    } else if age < 3600 {
        100
    } else if age < 86_400 {
        80
    } else if age < 7 * 86_400 {
        50
    } else if age < 30 * 86_400 {
        30
    } else {
        10
    };
    let freq_boost = (u64::from(visits.min(50))) * 4;
    let bm_boost = if is_bookmarked { 60 } else { 0 };
    let t_low = title.to_ascii_lowercase();
    let u_low = url.to_ascii_lowercase();
    let match_boost: u64 = if t_low.starts_with(query_low)
        || u_low.starts_with(query_low)
        || extract_host(url).is_some_and(|h| h.starts_with(query_low))
    {
        40
    } else {
        10
    };
    recency + freq_boost + bm_boost + match_boost
}

fn autocomplete_matches_frecency(
    query: &str,
    bookmarks: &[Bookmark],
    history: &[HistoryEntry],
    now_ts: u64,
    limit: usize,
) -> Vec<(String, String)> {
    if limit == 0 {
        return Vec::new();
    }
    let mut out = Vec::new();
    if let Some((calc_label, calc_val)) = format_calc_result(query) {
        out.push((calc_label, format!("xeno://calc:{calc_val}")));
    }
    let q = query.trim().to_ascii_lowercase();
    if q.is_empty() || out.len() >= limit {
        return out;
    }

    let mut ranked: Vec<(u64, String, String)> = Vec::new();
    let mut seen: Vec<String> = Vec::new();

    for h in history {
        if (h.title.to_ascii_lowercase().contains(&q) || h.url.to_ascii_lowercase().contains(&q))
            && !seen.iter().any(|s| s == &h.url)
        {
            let bm = bookmarks.iter().any(|b| b.url == h.url);
            let score = frecency_score(&h.title, &h.url, h.ts, h.visits, bm, now_ts, &q);
            let tag = if bm { "★" } else { "H" };
            seen.push(h.url.clone());
            ranked.push((score, format!("[{tag}] {} — {}", h.title, h.url), h.url.clone()));
        }
    }
    for bm in bookmarks {
        if (bm.title.to_ascii_lowercase().contains(&q)
            || bm.url.to_ascii_lowercase().contains(&q))
            && !seen.iter().any(|s| s == &bm.url)
        {
            let score = frecency_score(&bm.title, &bm.url, now_ts, 2, true, now_ts, &q);
            seen.push(bm.url.clone());
            ranked.push((score, format!("[★] {} — {}", bm.title, bm.url), bm.url.clone()));
        }
    }
    ranked.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    let rem = limit.saturating_sub(out.len());
    for (_, label, url) in ranked.into_iter().take(rem) {
        out.push((label, url));
    }
    out
}

#[cfg(test)]
fn autocomplete_matches(
    query: &str,
    bookmarks: &[Bookmark],
    history: &[HistoryEntry],
    limit: usize,
) -> Vec<(String, String)> {
    autocomplete_matches_frecency(query, bookmarks, history, now_unix_secs(), limit)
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

pub fn default_profile_dir(portable: bool) -> PathBuf {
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
    Modal(ModalKind),
    Action(PaletteAction),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum PaletteAction {
    ToggleAdblockPause,
    OpenReader,
    CaptureScreenshot,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum FocusZone {
    TabStrip,
    NavBack,
    NavForward,
    NavReload,
    Omnibox,
    StarButton,
    ShieldButton,
    WebView,
}

pub fn compute_dpi_scale(dpi_y: u16) -> f32 {
    if dpi_y == 0 {
        return 1.0;
    }
    ((dpi_y as f32) / 96.0).clamp(0.75, 4.0)
}

fn scale_px(px: i32, scale: f32) -> i32 {
    ((px as f32) * scale).round().max(1.0) as i32
}

fn window_dpi_scale(hwnd: *mut c_void) -> f32 {
    if hwnd.is_null() {
        return 1.0;
    }
    compute_dpi_scale(unsafe { GetDpiForWindow(hwnd) } as u16)
}

fn next_focus_zone(cur: FocusZone, reverse: bool) -> FocusZone {
    const ORDER: [FocusZone; 8] = [
        FocusZone::TabStrip,
        FocusZone::NavBack,
        FocusZone::NavForward,
        FocusZone::NavReload,
        FocusZone::Omnibox,
        FocusZone::StarButton,
        FocusZone::ShieldButton,
        FocusZone::WebView,
    ];
    let pos = ORDER.iter().position(|&z| z == cur).unwrap_or(0);
    if reverse {
        ORDER[(pos + ORDER.len() - 1) % ORDER.len()]
    } else {
        ORDER[(pos + 1) % ORDER.len()]
    }
}

pub fn screenshot_path(profile_dir: &Path, ts: u64) -> PathBuf {
    profile_dir
        .join("screenshots")
        .join(format!("xeno_shot_{ts}.png"))
}

pub fn build_proxy_browser_args(proxy: &str) -> String {
    format!("--proxy-server={proxy} --force-webrtc-ip-handling-policy=disable_non_proxied_udp")
}

pub fn build_browser_args(proxy: Option<&str>, ephemeral: bool) -> Option<String> {
    let mut parts = Vec::new();
    if let Some(p) = proxy.filter(|s| !s.trim().is_empty()) {
        parts.push(build_proxy_browser_args(p));
    }
    if ephemeral {
        parts.push("--disable-sync --no-first-run --disable-background-networking".to_owned());
    }
    (!parts.is_empty()).then(|| parts.join(" "))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ModalKind {
    History,
    Downloads,
    Settings,
    Shortcuts,
    ClosedTabs,
    TaskManager,
    ReadingList,
    Snapshots,
    DomainNotes,
    ClearData,
    DomainSwitcher,
}

struct ShellState {
    hwnd: *mut c_void,
    url_edit: *mut c_void,
    orig_edit_proc: Option<WndProcFn>,
    suppress_omni_change: bool,
    omni_popup: *mut c_void,
    omni_list: *mut c_void,
    omni_urls: Vec<String>,
    show_omni: bool,
    find_edit: *mut c_void,
    orig_find_proc: Option<WndProcFn>,
    pal_edit: *mut c_void,
    orig_pal_proc: Option<WndProcFn>,
    pal_list: *mut c_void,
    show_palette: bool,
    pal_items: Vec<PaletteTarget>,
    modal_hwnd: *mut c_void,
    modal_kind: Option<ModalKind>,
    modal_search: *mut c_void,
    modal_list: *mut c_void,
    modal_urls: Vec<String>,
    modal_s1: *mut c_void,
    modal_s2: *mut c_void,
    modal_s3: *mut c_void,
    modal_checks: [*mut c_void; 6],
    modal_status: *mut c_void,
    modal_refs: Vec<(usize, usize)>,
    reader_hwnd: *mut c_void,
    reader_scroll_y: f32,
    reader_fb: Vec<u8>,
    reader_html: String,
    edit_bg_brush: *mut c_void,
    modal_bg_brush: *mut c_void,
    ui_font: *mut c_void,
    theme: ThemePalette,
    metrics: ChromeMetrics,
    dpi_scale: f32,
    focus_zone: FocusZone,
    ipc_rx: Option<Receiver<PipeMessage>>,
    strips: [TabStrip; 3],
    ws_idx: usize,
    split_tab_id: Option<u64>,
    split_ratio: f32,
    store: ShellStore,
    show_bookmarks: bool,
    show_find: bool,
    fullscreen: bool,
    zen_mode: bool,
    app_mode: bool,
    topmost: bool,
    opacity_pct: u8,
    active_downloads: usize,
    ephemeral: bool,
    shutdown_flushed: bool,
    saved_style: isize,
    saved_rect: Rect,
    hover_tab: Option<usize>,
    hover_url: String,
    status_notice: Option<(String, Instant)>,
    last_status_shown: bool,
    started_at: Instant,
    drag_src: Option<usize>,
    drag_dst: Option<usize>,
    drag_start_x: i32,
    drag_cur_x: i32,
    drag_cur_y: i32,
    drag_scroll_timer: bool,
    dragging: bool,
    tracking_leave: bool,
    width: i32,
    height: i32,
    viewport_fb: Vec<u8>,
    blocked_count: u64,
    xinput: XInputController,
    gesture: GestureTracker,
    d2d_available: bool,
    #[cfg(feature_webview2)]
    smoke_target_title: Option<String>,
    #[cfg(feature_webview2)]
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
        s2.add_tab(
            "xeno-browser",
            "https://github.com/bahira/xeno-browser",
            false,
            false,
            true,
        );

        let (has_d2d, has_dwrite) = probe_d2d_dwrite();
        let theme = ThemePalette::for_theme(&store.settings.theme, detect_high_contrast());
        let metrics = ChromeMetrics::for_scale_and_density(1.0, &store.settings.ui_density);
        Self {
            hwnd: ptr::null_mut(),
            url_edit: ptr::null_mut(),
            orig_edit_proc: None,
            suppress_omni_change: false,
            omni_popup: ptr::null_mut(),
            omni_list: ptr::null_mut(),
            omni_urls: Vec::new(),
            show_omni: false,
            find_edit: ptr::null_mut(),
            orig_find_proc: None,
            pal_edit: ptr::null_mut(),
            orig_pal_proc: None,
            pal_list: ptr::null_mut(),
            show_palette: false,
            pal_items: Vec::new(),
            modal_hwnd: ptr::null_mut(),
            modal_kind: None,
            modal_search: ptr::null_mut(),
            modal_list: ptr::null_mut(),
            modal_urls: Vec::new(),
            modal_s1: ptr::null_mut(),
            modal_s2: ptr::null_mut(),
            modal_s3: ptr::null_mut(),
            modal_checks: [ptr::null_mut(); 6],
            modal_status: ptr::null_mut(),
            modal_refs: Vec::new(),
            reader_hwnd: ptr::null_mut(),
            reader_scroll_y: 0.0,
            reader_fb: Vec::new(),
            reader_html: String::new(),
            edit_bg_brush: unsafe { CreateSolidBrush(theme.edit_bg) },
            modal_bg_brush: unsafe { CreateSolidBrush(theme.nav_bg) },
            ui_font: ptr::null_mut(),
            theme,
            metrics,
            dpi_scale: 1.0,
            focus_zone: FocusZone::WebView,
            ipc_rx: None,
            strips: [s0, s1, s2],
            ws_idx: 0,
            split_tab_id: None,
            split_ratio: 0.5,
            store,
            show_bookmarks: true,
            show_find: false,
            fullscreen: false,
            zen_mode: false,
            app_mode: false,
            topmost: false,
            opacity_pct: 100,
            active_downloads: 0,
            ephemeral: false,
            shutdown_flushed: false,
            saved_style: 0,
            saved_rect: Rect::default(),
            hover_tab: None,
            hover_url: String::new(),
            status_notice: None,
            last_status_shown: false,
            started_at: Instant::now(),
            drag_src: None,
            drag_dst: None,
            drag_start_x: 0,
            drag_cur_x: 0,
            drag_cur_y: 0,
            drag_scroll_timer: false,
            dragging: false,
            tracking_leave: false,
            width,
            height,
            viewport_fb: Vec::new(),
            blocked_count: 0,
            xinput: XInputController::unavailable(),
            gesture: GestureTracker::default(),
            d2d_available: has_d2d && has_dwrite,
            #[cfg(feature_webview2)]
            smoke_target_title: None,
            #[cfg(feature_webview2)]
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

    fn now_tick(&self) -> f32 {
        self.started_at.elapsed().as_secs_f32()
    }

    fn status_visible(&self) -> bool {
        !self.hover_url.is_empty() || self.status_notice.is_some()
    }

    fn current_status_text(&self) -> Option<&str> {
        if let Some((txt, _)) = &self.status_notice {
            return Some(txt.as_str());
        }
        if !self.hover_url.is_empty() {
            return Some(self.hover_url.as_str());
        }
        None
    }

    fn set_status_notice(&mut self, text: &str) {
        self.status_notice = Some((text.to_owned(), Instant::now() + Duration::from_secs(4)));
        let vis = self.status_visible();
        if vis != self.last_status_shown {
            self.last_status_shown = vis;
            self.sync_webviews();
        }
        invalidate_bottom_bar(self.hwnd, self.width, self.height);
    }

    fn tab_bar_h(&self) -> i32 {
        self.metrics.tab_bar_h
    }

    fn nav_bar_h(&self) -> i32 {
        self.metrics.nav_bar_h
    }

    fn bm_bar_h(&self) -> i32 {
        self.metrics.bm_bar_h
    }

    fn find_bar_h(&self) -> i32 {
        self.metrics.find_bar_h
    }

    fn status_bar_h(&self) -> i32 {
        self.metrics.status_bar_h
    }

    fn apply_dpi(&mut self, dpi_y: u16) {
        self.dpi_scale = compute_dpi_scale(dpi_y);
        self.metrics = ChromeMetrics::for_scale_and_density(
            self.dpi_scale,
            &self.store.settings.ui_density,
        );
        let m = self.metrics;
        for s in &mut self.strips {
            s.apply_dpi_metrics(
                m.tab_min_w,
                m.tab_max_w,
                m.tab_pin_w,
                m.tab_gap,
                m.tab_new_w,
                m.tab_close_w,
            );
        }
        self.recreate_ui_font();
        self.layout_children();
        invalidate_all(self.hwnd, self.width, self.height);
    }

    fn refresh_theme(&mut self) {
        let next =
            ThemePalette::for_theme(&self.store.settings.theme, detect_high_contrast());
        if next == self.theme {
            return;
        }
        self.theme = next;
        unsafe {
            let new_edit = CreateSolidBrush(next.edit_bg);
            if !new_edit.is_null() {
                if !self.edit_bg_brush.is_null() {
                    DeleteObject(self.edit_bg_brush);
                }
                self.edit_bg_brush = new_edit;
            }
            let new_modal = CreateSolidBrush(next.nav_bg);
            if !new_modal.is_null() {
                if !self.modal_bg_brush.is_null() {
                    DeleteObject(self.modal_bg_brush);
                }
                self.modal_bg_brush = new_modal;
            }
        }
        invalidate_all(self.hwnd, self.width, self.height);
    }

    fn recreate_ui_font(&mut self) {
        unsafe {
            let h_px = -self.metrics.font_h;
            let face = to_wide_nul("Segoe UI");
            let new_font = CreateFontW(
                h_px,
                0,
                0,
                0,
                FW_NORMAL,
                0,
                0,
                0,
                DEFAULT_CHARSET,
                0,
                0,
                0,
                0,
                face.as_ptr(),
            );
            if new_font.is_null() {
                return;
            }
            // Bind the new font to every child control before releasing the old HFONT.
            for h in [
                self.url_edit,
                self.find_edit,
                self.pal_edit,
                self.pal_list,
                self.omni_list,
            ] {
                if !h.is_null() {
                    SendMessageW(h, WM_SETFONT, new_font as usize, 1);
                }
            }
            let old_font = self.ui_font;
            self.ui_font = new_font;
            if !old_font.is_null() {
                DeleteObject(old_font);
            }
        }
    }

    fn focus_omnibox(&mut self) {
        self.focus_zone = FocusZone::Omnibox;
        if !self.url_edit.is_null() {
            unsafe {
                SetFocus(self.url_edit);
                SendMessageW(self.url_edit, EM_SETSEL, 0, -1);
            }
        }
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn cycle_chrome_focus(&mut self, reverse: bool) {
        self.focus_zone = next_focus_zone(self.focus_zone, reverse);
        match self.focus_zone {
            FocusZone::Omnibox => self.focus_omnibox(),
            FocusZone::WebView => {
                self.hide_omni();
                unsafe { SetFocus(self.hwnd) };
                #[cfg(feature_webview2)]
                if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = self.wv_tabs.get(&aid) {
                        wvt.focus();
                    }
                }
                invalidate_chrome(self.hwnd, self.width, self.chrome_h());
            }
            FocusZone::TabStrip
            | FocusZone::NavBack
            | FocusZone::NavForward
            | FocusZone::NavReload
            | FocusZone::StarButton
            | FocusZone::ShieldButton => {
                self.hide_omni();
                unsafe { SetFocus(self.hwnd) };
                invalidate_chrome(self.hwnd, self.width, self.chrome_h());
            }
        }
    }

    fn activate_focused_zone(&mut self) {
        match self.focus_zone {
            FocusZone::NavBack => {
                #[cfg(feature_webview2)]
                if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = self.wv_tabs.get(&aid) {
                        wvt.go_back();
                    }
                }
            }
            FocusZone::NavForward => {
                #[cfg(feature_webview2)]
                if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = self.wv_tabs.get(&aid) {
                        wvt.go_forward();
                    }
                }
            }
            FocusZone::NavReload => {
                #[cfg(feature_webview2)]
                if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = self.wv_tabs.get(&aid) {
                        wvt.reload();
                    }
                }
            }
            FocusZone::StarButton => {
                if let Some(tab) = self.strip().active_tab() {
                    let (t, u) = (tab.title.clone(), tab.url.clone());
                    self.store.toggle_bookmark(self.ws_id(), &t, &u);
                    invalidate_chrome(self.hwnd, self.width, self.chrome_h());
                }
            }
            FocusZone::ShieldButton => self.toggle_adblock_active(),
            FocusZone::Omnibox => self.focus_omnibox(),
            FocusZone::TabStrip | FocusZone::WebView => {}
        }
    }

    fn end_tab_drag(&mut self, hwnd: *mut c_void) {
        if self.drag_scroll_timer && !hwnd.is_null() {
            unsafe { KillTimer(hwnd, TIMER_DRAG_SCROLL_ID) };
            self.drag_scroll_timer = false;
        }
        self.drag_src = None;
        self.drag_dst = None;
        self.dragging = false;
    }

    fn detach_tab(&mut self, idx: usize) -> bool {
        let Some(url) = self.strip().tabs().get(idx).map(|t| t.url.clone()) else {
            return false;
        };
        if self.strip().tabs().len() <= 1 {
            self.set_status_notice("Cannot detach the only open tab");
            return false;
        }
        let Some(safe_url) = can_detach_tab(self.strip().tabs().len(), &url) else {
            self.set_status_notice("Only http/https tabs can be detached");
            return false;
        };
        let Ok(exe) = env::current_exe() else {
            return false;
        };
        if std::process::Command::new(exe)
            .args(["--new-window", "--url", &safe_url])
            .spawn()
            .is_ok()
        {
            self.close_tab_and_webview(idx, true);
            self.set_status_notice("Detached tab to new window");
            true
        } else {
            self.set_status_notice("Failed to spawn detached window");
            false
        }
    }

    fn go_back_active(&self) {
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            if let Some(wvt) = self.wv_tabs.get(&aid) {
                wvt.go_back();
            }
        }
    }

    fn go_forward_active(&self) {
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            if let Some(wvt) = self.wv_tabs.get(&aid) {
                wvt.go_forward();
            }
        }
    }

    fn reload_active(&self) {
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            if let Some(wvt) = self.wv_tabs.get(&aid) {
                wvt.reload();
            }
        }
    }

    fn poll_gamepad(&mut self) {
        let actions = self.xinput.poll_actions();
        for action in actions {
            match action {
                GamepadAction::PrevTab => {
                    let len = self.strip().tabs().len();
                    if len > 1 {
                        let next = (self.strip().active_idx() + len - 1) % len;
                        self.select_tab_in_current_ws(next);
                    }
                }
                GamepadAction::NextTab => {
                    let len = self.strip().tabs().len();
                    if len > 1 {
                        let next = (self.strip().active_idx() + 1) % len;
                        self.select_tab_in_current_ws(next);
                    }
                }
                GamepadAction::Back | GamepadAction::HistoryBack => self.go_back_active(),
                GamepadAction::HistoryForward => self.go_forward_active(),
                GamepadAction::Reload => self.reload_active(),
                GamepadAction::NewTab => {
                    let hp = self.store.settings.homepage.clone();
                    self.open_new_tab(&hp, false, false);
                }
                GamepadAction::Activate => self.activate_focused_zone(),
                GamepadAction::ScrollUp | GamepadAction::ScrollDown => {
                    #[cfg(feature_webview2)]
                    if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                        if let Some(wvt) = self.wv_tabs.get(&aid) {
                            let dy = if matches!(action, GamepadAction::ScrollUp) {
                                -240
                            } else {
                                240
                            };
                            wvt.exec_script(&format!("window.scrollBy(0,{dy});"));
                        }
                    }
                }
                GamepadAction::FocusAddressBar => self.focus_omnibox(),
                GamepadAction::CloseTab => {
                    self.close_tab_and_webview(self.strip().active_idx(), false);
                }
            }
        }
    }

    fn save_window_rect_for_topology(&mut self) {
        if self.ephemeral || self.fullscreen || self.hwnd.is_null() {
            return;
        }
        let mut rc = Rect::default();
        if unsafe { GetWindowRect(self.hwnd, &mut rc) } == 0 {
            return;
        }
        let wrect = crate::store::WindowRect {
            left: rc.left,
            top: rc.top,
            right: rc.right,
            bottom: rc.bottom,
        };
        if crate::store::is_valid_window_rect(wrect) {
            let key = current_monitor_topology_key();
            let _ = self.store.set_window_rect(&key, wrect);
        }
    }

    fn flush_before_shutdown(&mut self, end_session: bool) {
        if self.ephemeral {
            if end_session {
                #[cfg(feature_webview2)]
                {
                    self.wv_pending.clear();
                    self.wv_tabs.clear();
                    self.wv_env = None;
                }
                let root = self.store.root_dir().to_path_buf();
                let _ = crate::cleanup_ephemeral_profile_dir(&root, &env::temp_dir());
            }
            return;
        }
        if !self.shutdown_flushed || end_session {
            self.save_session();
            self.save_window_rect_for_topology();
            self.store.save_settings();
            self.shutdown_flushed = true;
        }
    }

    fn populate_modal_domain_switcher(&mut self, query: &str) {
        if self.modal_list.is_null() {
            return;
        }
        unsafe { SendMessageW(self.modal_list, LB_RESETCONTENT, 0, 0) };
        self.modal_refs.clear();
        self.modal_urls.clear();
        let entries = {
            let mut raw = Vec::new();
            for (wi, st) in self.strips.iter().enumerate() {
                for (ti, t) in st.tabs().iter().enumerate() {
                    raw.push((wi, ti, t.title.as_str(), t.url.as_str()));
                }
            }
            filter_tabs_by_origin(raw, query)
        };
        for e in entries {
            let glyph = WORKSPACES[e.ws_idx].1;
            let line = format!("[{glyph}] {}  —  {}", e.origin, e.title);
            let w = to_wide_nul(&line);
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            self.modal_refs.push((e.ws_idx, e.tab_idx));
            self.modal_urls.push(e.url);
        }
        if !self.modal_refs.is_empty() {
            unsafe { SendMessageW(self.modal_list, LB_SETCURSEL, 0, 0) };
        }
    }

    fn capture_active_screenshot(&mut self) {
        let dir = self.store.root_dir().join("screenshots");
        if fs::create_dir_all(&dir).is_err() {
            self.set_status_notice("Screenshot failed: could not create folder");
            return;
        }
        let path = screenshot_path(self.store.root_dir(), now_unix_secs());
        #[cfg(feature_webview2)]
        {
            let Some(aid) = self.strip().active_tab().map(|t| t.id) else {
                self.set_status_notice("Screenshot failed: no active tab");
                return;
            };
            let Some(wvt) = self.wv_tabs.get(&aid) else {
                self.set_status_notice("Screenshot unavailable: WebView2 not ready");
                return;
            };
            match wvt.capture_png(&path.to_string_lossy()) {
                Ok(()) => {
                    let name = path
                        .file_name()
                        .and_then(|n| n.to_str())
                        .unwrap_or("xeno_shot.png");
                    self.set_status_notice(&format!("Screenshot saved: {name}"));
                }
                Err(rc) => {
                    self.set_status_notice(&format!("Screenshot failed (hr=0x{rc:08x})"));
                }
            }
        }
        #[cfg(not(feature_webview2))]
        {
            let _ = path;
            self.set_status_notice("Screenshot unavailable without WebView2");
        }
    }

    fn handle_ipc_requests(&mut self) {
        let msgs: Vec<PipeMessage> = match self.ipc_rx.as_ref() {
            Some(rx) => rx.try_iter().collect(),
            None => return,
        };
        for msg in msgs {
            let reply = match msg.req {
                PipeRequest::LegacyOpenUrl(url) => {
                    if !url.trim().is_empty() {
                        self.open_new_tab(&url, false, true);
                    }
                    unsafe { SetForegroundWindow(self.hwnd) };
                    "OK".to_owned()
                }
                PipeRequest::Cmd { op, arg } => self.exec_ipc_cmd(&op, &arg),
                PipeRequest::Invalid => r#"{"ok":false,"error":"invalid"}"#.to_owned(),
            };
            let _ = msg.reply.send(reply);
        }
    }

    fn exec_ipc_cmd(&mut self, op: &str, arg: &str) -> String {
        match op {
            "status" => {
                let total_tabs: usize = self.strips.iter().map(|s| s.tabs().len()).sum();
                format!(
                    r#"{{"ok":true,"version":"{}","ws":"{}","tabs":{total_tabs},"blocked":{}}}"#,
                    crate::SHELL_VERSION_NUM,
                    ipc::json_escape(self.ws_id()),
                    self.blocked_count
                )
            }
            "list-tabs" => {
                let mut entries = Vec::new();
                for (wi, (wid, _, _)) in WORKSPACES.iter().enumerate() {
                    let aidx = self.strips[wi].active_idx();
                    for (ti, t) in self.strips[wi].tabs().iter().enumerate() {
                        entries.push(format!(
                            r#"{{"ws":"{}","id":{},"active":{},"title":"{}","url":"{}"}}"#,
                            ipc::json_escape(wid),
                            t.id,
                            wi == self.ws_idx && ti == aidx,
                            ipc::json_escape(&t.title),
                            ipc::json_escape(&t.url)
                        ));
                    }
                }
                format!(r#"{{"ok":true,"tabs":[{}]}}"#, entries.join(","))
            }
            "open" => {
                self.open_new_tab(arg, false, true);
                unsafe { SetForegroundWindow(self.hwnd) };
                r#"{"ok":true,"op":"open"}"#.to_owned()
            }
            "new-private" => {
                let hp = self.store.settings.homepage.clone();
                self.open_new_tab(&hp, true, true);
                unsafe { SetForegroundWindow(self.hwnd) };
                r#"{"ok":true,"op":"new-private"}"#.to_owned()
            }
            "reload" => {
                #[cfg(feature_webview2)]
                if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = self.wv_tabs.get(&aid) {
                        wvt.reload();
                    }
                }
                r#"{"ok":true,"op":"reload"}"#.to_owned()
            }
            "switch-ws" => {
                let target = match arg.trim().to_ascii_lowercase().as_str() {
                    "perso" | "0" => Some(0),
                    "travail" | "1" => Some(1),
                    "dev" | "2" => Some(2),
                    _ => None,
                };
                if let Some(idx) = target {
                    self.switch_workspace(idx);
                    format!(r#"{{"ok":true,"ws":"{}"}}"#, ipc::json_escape(self.ws_id()))
                } else {
                    r#"{"ok":false,"error":"unknown_workspace"}"#.to_owned()
                }
            }
            _ => r#"{"ok":false,"error":"unknown_op"}"#.to_owned(),
        }
    }

    fn rtl_ui(&self) -> bool {
        self.store.settings.rtl_ui
    }

    fn chrome_hidden(&self) -> bool {
        self.zen_mode || self.app_mode
    }

    fn chrome_h(&self) -> i32 {
        chrome_height_for(
            self.tab_bar_h(),
            self.nav_bar_h(),
            self.bm_bar_h(),
            self.find_bar_h(),
            self.show_bookmarks,
            self.show_find,
            self.zen_mode,
            self.app_mode,
        )
    }

    fn update_window_title(&self) {
        if self.hwnd.is_null() {
            return;
        }
        let total_tabs: usize = self.strips.iter().map(|s| s.tabs().len()).sum();
        let mut title = format_taskbar_badge_title(total_tabs, self.active_downloads);
        if self.ephemeral {
            title.push_str(" [Ephemeral]");
        }
        if self.app_mode {
            title.push_str(" [App]");
        }
        if self.topmost {
            title.push_str(" [Top]");
        }
        let wide = to_wide_nul(&title);
        unsafe { SetWindowTextW(self.hwnd, wide.as_ptr()) };
    }

    fn toggle_zen_mode(&mut self) {
        if self.app_mode {
            return;
        }
        self.zen_mode = !self.zen_mode;
        if self.zen_mode {
            self.hide_omni();
            self.show_palette = false;
            self.show_find = false;
        }
        self.layout_children();
        invalidate_all(self.hwnd, self.width, self.height);
    }

    fn toggle_topmost(&mut self) {
        self.topmost = !self.topmost;
        let _ = set_window_topmost(self.hwnd, self.topmost);
        self.update_window_title();
        self.set_status_notice(if self.topmost {
            "Always-on-Top ON"
        } else {
            "Always-on-Top OFF"
        });
    }

    fn status_h(&self) -> i32 {
        if self.status_visible() {
            self.status_bar_h()
        } else {
            0
        }
    }

    fn tab_bar_avail_w(&self) -> i32 {
        (self.width - self.metrics.ws_pills_w).max(160)
    }

    fn nav_btn_rect(&self, idx: i32) -> Rect {
        let m = self.metrics;
        let lx = m.pad_x + idx * (m.nav_btn_w + m.nav_btn_gap);
        let pad_v = scale_px(5, self.dpi_scale);
        mirror_rect(
            Rect {
                left: lx,
                top: m.tab_bar_h + pad_v,
                right: lx + m.nav_btn_w,
                bottom: m.tab_bar_h + m.nav_bar_h - pad_v,
            },
            self.width,
            self.rtl_ui(),
        )
    }

    fn star_btn_rect(&self) -> Rect {
        let m = self.metrics;
        let pad_v = scale_px(5, self.dpi_scale);
        let right = self.width - m.pad_x - m.shield_btn_w - m.nav_btn_gap;
        mirror_rect(
            Rect {
                left: right - m.star_btn_w,
                top: m.tab_bar_h + pad_v,
                right,
                bottom: m.tab_bar_h + m.nav_bar_h - pad_v,
            },
            self.width,
            self.rtl_ui(),
        )
    }

    fn shield_btn_rect(&self) -> Rect {
        let m = self.metrics;
        let pad_v = scale_px(5, self.dpi_scale);
        let right = self.width - m.pad_x;
        mirror_rect(
            Rect {
                left: right - m.shield_btn_w,
                top: m.tab_bar_h + pad_v,
                right,
                bottom: m.tab_bar_h + m.nav_bar_h - pad_v,
            },
            self.width,
            self.rtl_ui(),
        )
    }

    fn url_bar_rect(&self) -> (i32, i32, i32, i32) {
        let m = self.metrics;
        let pad_v = scale_px(6, self.dpi_scale);
        let x = m.url_left;
        let y = m.tab_bar_h + pad_v;
        let w = (self.width - x - m.right_reserve).max(80);
        let h = (m.nav_bar_h - 2 * pad_v).max(18);
        let (mx, _) = mirror_x_rect(x, x + w, self.width, self.rtl_ui());
        (mx, y, w, h)
    }

    fn find_bar_y(&self) -> i32 {
        self.tab_bar_h()
            + self.nav_bar_h()
            + if self.show_bookmarks {
                self.bm_bar_h()
            } else {
                0
            }
    }

    fn active_split_pair(&self) -> Option<(u64, u64)> {
        let active_id = self.strip().active_tab()?.id;
        let split_id = self.split_tab_id?;
        if split_id == active_id {
            return None;
        }
        if !self.strip().tabs().iter().any(|t| t.id == split_id) {
            return None;
        }
        Some((active_id, split_id))
    }

    fn split_left_w(&self) -> i32 {
        let vw = self.width.max(1);
        let div_w = self.metrics.split_div_w;
        let raw = ((vw - div_w) as f32 * self.split_ratio).round() as i32;
        raw.clamp(120, (vw - div_w - 120).max(120))
    }

    fn build_ntp_for_ws(&self, ws_idx: usize) -> String {
        let ws_id = WORKSPACES[ws_idx].0;
        let bms = self
            .store
            .bookmarks
            .get(ws_id)
            .map(Vec::as_slice)
            .unwrap_or(&[]);
        build_newtab_html(
            ws_id,
            bms,
            self.strips[ws_idx].tabs().len(),
            self.blocked_count,
            self.store.downloads.len(),
            self.store.history.len(),
            &self.store.settings.search_engine,
        )
    }

    fn layout_children(&self) {
        let hidden = self.chrome_hidden();
        if !self.url_edit.is_null() {
            if hidden {
                unsafe { ShowWindow(self.url_edit, SW_HIDE) };
            } else {
                let (x, y, w, h) = self.url_bar_rect();
                unsafe {
                    MoveWindow(self.url_edit, x, y, w, h, 1);
                    ShowWindow(self.url_edit, SW_SHOW);
                }
            }
        }
        if !self.find_edit.is_null() {
            if self.show_find && !hidden {
                let m = self.metrics;
                let fy = self.find_bar_y() + scale_px(4, self.dpi_scale);
                let left = m.pad_x + m.find_lbl_w + scale_px(4, self.dpi_scale);
                let right_res = 3 * m.find_btn_w + 3 * m.nav_btn_gap + m.pad_x + scale_px(6, self.dpi_scale);
                let fw = (self.width - left - right_res).max(100);
                let (fl, _) = mirror_x_rect(left, left + fw, self.width, self.rtl_ui());
                unsafe {
                    MoveWindow(
                        self.find_edit,
                        fl,
                        fy,
                        fw,
                        (self.find_bar_h() - scale_px(8, self.dpi_scale)).max(16),
                        1,
                    );
                    ShowWindow(self.find_edit, SW_SHOW);
                }
            } else {
                unsafe { ShowWindow(self.find_edit, SW_HIDE) };
            }
        }
        if !self.pal_edit.is_null() && !self.pal_list.is_null() {
            if self.show_palette && !hidden {
                let pw = (self.width - 120).clamp(320, 680);
                let px = (self.width - pw) / 2;
                let py = self.tab_bar_h() + self.nav_bar_h() + 10;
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
        if self.show_omni {
            self.position_omni_popup();
        }
        self.sync_webviews();
    }

    fn sync_url_bar(&mut self) {
        if self.url_edit.is_null() {
            return;
        }
        if let Some(wide) = self.strip().active_tab().map(|t| to_wide_nul(&t.url)) {
            self.suppress_omni_change = true;
            unsafe { SetWindowTextW(self.url_edit, wide.as_ptr()) };
            self.suppress_omni_change = false;
        }
    }

    fn position_omni_popup(&self) {
        if self.omni_popup.is_null() || self.omni_list.is_null() || self.hwnd.is_null() {
            return;
        }
        let (x, y, w, h) = self.url_bar_rect();
        let mut pt = Point { x, y: y + h };
        unsafe { ClientToScreen(self.hwnd, &mut pt) };
        let rows = (self.omni_urls.len() as i32).clamp(1, 8);
        let ph = rows * 20 + 6;
        unsafe {
            SetWindowPos(
                self.omni_popup,
                ptr::null_mut(),
                pt.x,
                pt.y,
                w,
                ph,
                SWP_NOZORDER | SWP_NOACTIVATE,
            );
            MoveWindow(self.omni_list, 0, 0, w, ph, 1);
        }
    }

    fn hide_omni(&mut self) {
        if !self.show_omni {
            return;
        }
        self.show_omni = false;
        if !self.omni_popup.is_null() {
            unsafe { ShowWindow(self.omni_popup, SW_HIDE) };
        }
    }

    fn refresh_omni(&mut self, query: &str) {
        if self.omni_popup.is_null() || self.omni_list.is_null() {
            return;
        }
        let bms = self
            .store
            .bookmarks
            .get(self.ws_id())
            .map(Vec::as_slice)
            .unwrap_or(&[]);
        let matches = autocomplete_matches_frecency(query, bms, &self.store.history, now_unix_secs(), 8);
        if matches.is_empty() {
            self.hide_omni();
            return;
        }
        self.omni_urls.clear();
        unsafe { SendMessageW(self.omni_list, LB_RESETCONTENT, 0, 0) };
        for (label, url) in matches {
            let w = to_wide_nul(&label);
            unsafe { SendMessageW(self.omni_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            self.omni_urls.push(url);
        }
        self.show_omni = true;
        self.position_omni_popup();
        unsafe { ShowWindow(self.omni_popup, SW_SHOWNA) };
    }

    fn accept_omni_or_url(&mut self, fallback: &str) {
        let sel = if self.show_omni && !self.omni_list.is_null() {
            unsafe { SendMessageW(self.omni_list, LB_GETCURSEL, 0, 0) as i32 }
        } else {
            -1
        };
        let target = if sel >= 0 {
            self.omni_urls
                .get(sel as usize)
                .cloned()
                .unwrap_or_else(|| fallback.to_owned())
        } else {
            fallback.to_owned()
        };
        self.hide_omni();
        if let Some(val) = target.strip_prefix("xeno://calc:") {
            if !self.url_edit.is_null() {
                let w = to_wide_nul(val);
                self.suppress_omni_change = true;
                unsafe { SetWindowTextW(self.url_edit, w.as_ptr()) };
                self.suppress_omni_change = false;
            }
            self.set_status_notice(&format!("Calculator result: {val}"));
            return;
        }
        self.navigate_active(&target);
    }

    fn sync_shield_state(&self) {
        let paused = self
            .strip()
            .active_tab()
            .is_some_and(|t| self.store.is_adblock_paused(&t.url));
        #[cfg(feature_webview2)]
        webview2::set_shield_paused(paused);
        let _ = paused;
    }

    fn toggle_adblock_active(&mut self) {
        let Some(url) = self.strip().active_tab().map(|t| t.url.clone()) else {
            return;
        };
        let Some(host) = extract_host(&url) else {
            self.set_status_notice("Adblock pause applies to http/https sites");
            return;
        };
        let paused = self.store.toggle_adblock_paused(&url);
        self.sync_shield_state();
        let msg = if paused {
            format!("Shield PAUSED on {host}")
        } else {
            format!("Shield ACTIVE on {host}")
        };
        self.set_status_notice(&msg);
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn sync_webviews(&self) {
        #[cfg(feature_webview2)]
        {
            let ch = self.chrome_h();
            let vw = self.width.max(1);
            let vh = (self.height - ch - self.status_h()).max(1);
            if let Some((left_id, right_id)) = self.active_split_pair() {
                let lw = self.split_left_w();
                let rx = lw + self.metrics.split_div_w;
                let rw = (vw - rx).max(1);
                for (&tid, wvt) in &self.wv_tabs {
                    if tid == left_id {
                        wvt.set_visible(true);
                        wvt.set_bounds(0, ch, lw, vh);
                    } else if tid == right_id {
                        wvt.set_visible(true);
                        wvt.set_bounds(rx, ch, rw, vh);
                    } else {
                        wvt.set_visible(false);
                    }
                }
            } else {
                let active_id = self.strip().active_tab().map(|t| t.id);
                for (&tid, wvt) in &self.wv_tabs {
                    let is_active = active_id == Some(tid);
                    wvt.set_visible(is_active);
                    if is_active {
                        wvt.set_bounds(0, ch, vw, vh);
                    }
                }
            }
        }
    }

    fn switch_workspace(&mut self, idx: usize) {
        if idx >= WORKSPACES.len() || idx == self.ws_idx {
            return;
        }
        self.hide_omni();
        self.ws_idx = idx;
        self.split_tab_id = None;
        self.hover_tab = None;
        self.drag_src = None;
        self.drag_dst = None;
        self.dragging = false;
        let now = self.now_tick();
        self.strip_mut().touch_active(now);
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            self.ensure_tab_webview(aid);
        }
        self.sync_webviews();
        self.sync_shield_state();
        self.sync_url_bar();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn select_tab_in_current_ws(&mut self, idx: usize) {
        self.hide_omni();
        let now = self.now_tick();
        self.strip_mut().select(idx);
        self.strip_mut().wake_tab(idx, now);
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            self.ensure_tab_webview(aid);
        }
        self.sync_webviews();
        self.sync_shield_state();
        self.sync_url_bar();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn open_new_tab(&mut self, url: &str, in_private: bool, adjacent: bool) {
        self.hide_omni();
        let in_private = in_private || self.ephemeral;
        let norm = normalize_url_with_engine(url, &self.store.settings.search_engine);
        let title = if norm == "xeno://newtab" {
            if in_private {
                "InPrivate"
            } else {
                "New Tab"
            }
        } else {
            &norm
        };
        let tid = self
            .strip_mut()
            .add_tab_ex(title, &norm, false, adjacent, true, in_private);
        let now = self.now_tick();
        self.strip_mut().touch_active(now);
        #[cfg(feature_webview2)]
        self.ensure_tab_webview(tid);
        let _ = tid;
        self.sync_webviews();
        self.sync_url_bar();
        if in_private {
            self.set_status_notice("InPrivate tab opened (excluded from history & session)");
        }
        self.update_window_title();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn toggle_split_view(&mut self) {
        if self.split_tab_id.is_some() {
            self.split_tab_id = None;
            self.sync_webviews();
            self.set_status_notice("Split view OFF");
            invalidate_all(self.hwnd, self.width, self.height);
            return;
        }
        let active_idx = self.strip().active_idx();
        let other_id = if let Some(next_tab) = self
            .strip()
            .tabs()
            .iter()
            .enumerate()
            .find(|(i, _)| *i != active_idx)
            .map(|(_, t)| t.id)
        {
            next_tab
        } else {
            let hp = self.store.settings.homepage.clone();
            let norm = normalize_url_with_engine(&hp, &self.store.settings.search_engine);
            let title = if norm == "xeno://newtab" {
                "New Tab"
            } else {
                &norm
            };
            self.strip_mut().add_tab(title, &norm, false, true, false)
        };
        self.split_tab_id = Some(other_id);
        #[cfg(feature_webview2)]
        {
            if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                self.ensure_tab_webview(aid);
            }
            self.ensure_tab_webview(other_id);
        }
        self.sync_webviews();
        self.set_status_notice("Split view ON (Ctrl+\\ to close)");
        invalidate_all(self.hwnd, self.width, self.height);
    }

    fn save_session(&self) {
        if self.ephemeral {
            return;
        }
        let mut items = Vec::new();
        for (wi, (ws_id, _, _)) in WORKSPACES.iter().enumerate() {
            let st = &self.strips[wi];
            let aidx = st.active_idx();
            for (ti, tab) in st.tabs().iter().enumerate() {
                if tab.in_private {
                    continue;
                }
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
        let Some((url, in_private)) = self
            .strips
            .iter()
            .flat_map(|s| s.tabs())
            .find(|t| t.id == tab_id)
            .map(|t| (t.url.clone(), t.in_private || self.ephemeral))
        else {
            return;
        };
        let init_url = if url == "xeno://newtab" {
            "about:blank"
        } else {
            url.as_str()
        };
        let visible = self.strip().active_tab().map(|t| t.id) == Some(tab_id)
            || self.split_tab_id == Some(tab_id);
        let ch = self.chrome_h();
        let vw = self.width.max(1);
        let vh = (self.height - ch - self.status_h()).max(1);
        let hwnd = self.hwnd;
        let ctx = (self as *mut ShellState).cast::<c_void>();
        let started = if let Some(env) = unsafe { (*ctx.cast::<ShellState>()).wv_env.as_ref() } {
            env.create_tab_ex(
                hwnd,
                tab_id,
                init_url,
                0,
                ch,
                vw,
                vh,
                visible,
                in_private,
                TabCreateCallbacks {
                    on_ready: cb_tab_ready,
                    on_title: cb_title,
                    on_source: cb_source,
                    on_new_win: cb_new_win,
                    on_blocked: cb_blocked,
                    on_loading: cb_loading,
                    on_process_failed: cb_process_failed,
                    on_download: cb_download,
                    on_audio: cb_audio,
                    on_status: cb_status,
                    on_permission: cb_permission,
                    on_favicon: cb_favicon,
                },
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
            if self.split_tab_id == Some(*id) {
                self.split_tab_id = None;
            }
            self.wv_pending.remove(id);
            self.wv_tabs.remove(id);
        }
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            self.ensure_tab_webview(aid);
        }
        self.sync_webviews();
        self.sync_url_bar();
        self.update_window_title();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    #[cfg(not(feature_webview2))]
    fn drop_closed_ids(&mut self, ids: &[u64]) {
        for id in ids {
            if self.split_tab_id == Some(*id) {
                self.split_tab_id = None;
            }
        }
        self.sync_url_bar();
        self.update_window_title();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn close_tab_and_webview(&mut self, idx: usize, from_mouse: bool) {
        if let Some(closed) = self.strip_mut().close_tab(idx, from_mouse) {
            self.drop_closed_ids(&[closed.id]);
        }
    }

    fn navigate_active(&mut self, raw: &str) {
        let url = normalize_url_with_engine(raw, &self.store.settings.search_engine);
        let aidx = self.strip().active_idx();
        let Some(active_id) = self.strip().active_tab().map(|t| t.id) else {
            return;
        };
        self.strip_mut().set_url(aidx, &url);
        let now = self.now_tick();
        self.strip_mut().wake_tab(aidx, now);
        #[cfg(feature_webview2)]
        {
            if url == "xeno://newtab" {
                let html = self.build_ntp_for_ws(self.ws_idx);
                if let Some(wvt) = self.wv_tabs.get(&active_id) {
                    wvt.navigate_html(&html);
                } else {
                    self.ensure_tab_webview(active_id);
                }
            } else if let Some(wvt) = self.wv_tabs.get(&active_id) {
                wvt.navigate(&url);
                wvt.set_zoom(self.store.get_zoom(&url));
            } else {
                self.ensure_tab_webview(active_id);
            }
        }
        let _ = active_id;
        self.sync_shield_state();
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
        self.set_status_notice(&format!("Zoom: {}%", (saved * 100.0).round() as i32));
        let _ = tid;
    }

    fn toggle_force_dark_active(&mut self) {
        let aidx = self.strip().active_idx();
        let Some((tid, url, cur_dark, in_private)) = self
            .strip()
            .active_tab()
            .map(|t| (t.id, t.url.clone(), t.force_dark, t.in_private))
        else {
            return;
        };
        let next = if url.starts_with("http://") || url.starts_with("https://") {
            if in_private {
                !cur_dark
            } else {
                self.store.toggle_force_dark(&url, true)
            }
        } else {
            !cur_dark
        };
        self.strip_mut().set_force_dark(aidx, next);
        #[cfg(feature_webview2)]
        if let Some(wvt) = self.wv_tabs.get(&tid) {
            wvt.exec_script(build_force_dark_js(next));
        }
        let _ = tid;
        self.set_status_notice(if next {
            "Force Dark ON (Ctrl+Shift+D)"
        } else {
            "Force Dark OFF"
        });
    }

    fn run_idle_sleep_tick(&mut self) {
        let mut need_relayout = false;
        if let Some((_, exp)) = &self.status_notice {
            if Instant::now() >= *exp {
                self.status_notice = None;
                let vis = self.status_visible();
                if vis != self.last_status_shown {
                    self.last_status_shown = vis;
                    need_relayout = true;
                }
                invalidate_bottom_bar(self.hwnd, self.width, self.height);
            }
        }
        if need_relayout {
            self.sync_webviews();
        }

        let mins = self.store.settings.auto_sleep_minutes;
        if mins == 0 {
            return;
        }
        let idle_secs = (mins as f32) * 60.0;
        let now = self.now_tick();
        let split_id = self.split_tab_id;
        let mut slept_ids = Vec::new();
        for wi in 0..WORKSPACES.len() {
            let ns_hosts = self.store.never_sleep_hosts.clone();
            let candidates = self.strips[wi].sleep_idle_tabs_with(now, idle_secs, 2, |u| {
                extract_host(u).is_some_and(|h| {
                    ns_hosts
                        .iter()
                        .any(|d| h == *d || h.ends_with(&format!(".{d}")))
                })
            });
            for id in candidates {
                if split_id == Some(id) {
                    if let Some(idx) = self.strips[wi].tabs().iter().position(|t| t.id == id) {
                        self.strips[wi].wake_tab(idx, now);
                    }
                    continue;
                }
                slept_ids.push(id);
            }
        }
        if !slept_ids.is_empty() {
            #[cfg(feature_webview2)]
            for id in &slept_ids {
                self.wv_tabs.remove(id);
                self.wv_pending.remove(id);
            }
            self.set_status_notice(&format!("Auto-slept {} idle tab(s)", slept_ids.len()));
            invalidate_tab_bar(self.hwnd, self.width);
        }
    }

    fn toggle_fullscreen(&mut self) {
        unsafe {
            if !self.fullscreen {
                self.saved_style = GetWindowLongPtrW(self.hwnd, GWL_STYLE);
                GetWindowRect(self.hwnd, &mut self.saved_rect);
                let sw = GetSystemMetrics(0);
                let sh = GetSystemMetrics(1);
                SetWindowLongPtrW(self.hwnd, GWL_STYLE, (WS_POPUP | WS_VISIBLE) as isize);
                SetWindowPos(
                    self.hwnd,
                    ptr::null_mut(),
                    0,
                    0,
                    sw,
                    sh,
                    SWP_FRAMECHANGED | SWP_NOZORDER,
                );
                self.fullscreen = true;
                self.zen_mode = true;
                self.hide_omni();
                self.show_palette = false;
                self.show_find = false;
            } else {
                let restore = if self.saved_style != 0 {
                    self.saved_style
                } else {
                    (WS_OVERLAPPEDWINDOW | WS_VISIBLE | WS_MAXIMIZE) as isize
                };
                SetWindowLongPtrW(self.hwnd, GWL_STYLE, restore);
                let clamped = clamp_to_nearest_monitor(self.saved_rect);
                let w = (clamped.right - clamped.left).max(400);
                let h = (clamped.bottom - clamped.top).max(300);
                SetWindowPos(
                    self.hwnd,
                    ptr::null_mut(),
                    clamped.left,
                    clamped.top,
                    w,
                    h,
                    SWP_FRAMECHANGED | SWP_NOZORDER,
                );
                self.fullscreen = false;
                self.zen_mode = false;
            }
        }
        self.layout_children();
        invalidate_all(self.hwnd, self.width, self.height);
    }

    fn toggle_palette(&mut self, open: bool) {
        self.hide_omni();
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
                        PaletteTarget::Tab {
                            ws_idx: wi,
                            tab_idx: ti,
                        },
                    );
                }
            }
        }
        for (wid, glyph, _col) in WORKSPACES {
            if let Some(list) = self.store.bookmarks.get(wid) {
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
        let actions: [(&str, PaletteTarget); 10] = [
            (
                "[CMD] Quick Domain Switcher (Ctrl+Shift+G)",
                PaletteTarget::Modal(ModalKind::DomainSwitcher),
            ),
            (
                "[CMD] Recently Closed Tabs (Ctrl+Shift+H)",
                PaletteTarget::Modal(ModalKind::ClosedTabs),
            ),
            (
                "[CMD] Clear Browsing Data (Ctrl+Shift+Delete)",
                PaletteTarget::Modal(ModalKind::ClearData),
            ),
            (
                "[CMD] Capture Screenshot PNG (Ctrl+Shift+P)",
                PaletteTarget::Action(PaletteAction::CaptureScreenshot),
            ),
            (
                "[CMD] Tab Task Manager & Deduplicate (Shift+Esc)",
                PaletteTarget::Modal(ModalKind::TaskManager),
            ),
            (
                "[CMD] Reading List (Ctrl+Shift+R)",
                PaletteTarget::Modal(ModalKind::ReadingList),
            ),
            (
                "[CMD] Named Session Snapshots (Ctrl+Shift+S)",
                PaletteTarget::Modal(ModalKind::Snapshots),
            ),
            (
                "[CMD] Per-Domain Scratchpad Notes (Ctrl+Shift+E)",
                PaletteTarget::Modal(ModalKind::DomainNotes),
            ),
            (
                "[CMD] C99 XL-Engine Offline Reader (Ctrl+Alt+R)",
                PaletteTarget::Action(PaletteAction::OpenReader),
            ),
            (
                "[CMD] Pause/Resume Adblock Shield on Site",
                PaletteTarget::Action(PaletteAction::ToggleAdblockPause),
            ),
        ];
        for (lbl, tgt) in actions {
            if q.is_empty() || lbl.to_ascii_lowercase().contains(&q) {
                push_row(lbl, tgt);
            }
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
        let typed = get_window_text(self.pal_edit);
        self.toggle_palette(false);
        match chosen {
            Some(PaletteTarget::Tab { ws_idx, tab_idx }) => {
                if ws_idx != self.ws_idx {
                    self.switch_workspace(ws_idx);
                }
                self.select_tab_in_current_ws(tab_idx);
            }
            Some(PaletteTarget::Url(u)) => self.navigate_active(&u),
            Some(PaletteTarget::Modal(k)) => self.open_modal(k),
            Some(PaletteTarget::Action(PaletteAction::ToggleAdblockPause)) => {
                self.toggle_adblock_active();
            }
            Some(PaletteTarget::Action(PaletteAction::OpenReader)) => {
                self.open_reader_window();
            }
            Some(PaletteTarget::Action(PaletteAction::CaptureScreenshot)) => {
                self.capture_active_screenshot();
            }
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
        let q = get_window_text(self.find_edit);
        let js = build_find_js(&q, direction);
        #[cfg(feature_webview2)]
        if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
            if let Some(wvt) = self.wv_tabs.get(&aid) {
                wvt.exec_script(&js);
            }
        }
        let _ = js;
    }

    fn close_modal(&mut self) {
        if !self.modal_hwnd.is_null() {
            let mh = self.modal_hwnd;
            self.modal_hwnd = ptr::null_mut();
            self.modal_kind = None;
            self.modal_search = ptr::null_mut();
            self.modal_list = ptr::null_mut();
            self.modal_urls.clear();
            self.modal_s1 = ptr::null_mut();
            self.modal_s2 = ptr::null_mut();
            self.modal_s3 = ptr::null_mut();
            self.modal_checks = [ptr::null_mut(); 6];
            self.modal_status = ptr::null_mut();
            self.modal_refs.clear();
            unsafe {
                SetWindowLongPtrW(mh, GWLP_USERDATA, 0);
                DestroyWindow(mh);
            }
        }
    }

    fn close_reader_window(&mut self) {
        if !self.reader_hwnd.is_null() {
            let rh = self.reader_hwnd;
            self.reader_hwnd = ptr::null_mut();
            unsafe {
                SetWindowLongPtrW(rh, GWLP_USERDATA, 0);
                DestroyWindow(rh);
            }
        }
    }

    fn open_reader_window(&mut self) {
        self.close_reader_window();
        let (title, url) = self
            .strip()
            .active_tab()
            .map(|t| (t.title.clone(), t.url.clone()))
            .unwrap_or_else(|| ("XENO Offline Reader".to_owned(), "xeno://newtab".to_owned()));
        let note = self.store.get_domain_note(&url).to_owned();
        let paused = self.store.is_adblock_paused(&url);
        self.reader_html = build_reader_html(&title, &url, &note, self.blocked_count, paused);
        self.reader_scroll_y = 0.0;

        let mut prc = Rect::default();
        unsafe { GetWindowRect(self.hwnd, &mut prc) };
        let rw = 760_i32;
        let rh = 520_i32;
        let raw_rc = Rect {
            left: prc.left + ((prc.right - prc.left) - rw) / 2,
            top: prc.top + ((prc.bottom - prc.top) - rh) / 2,
            right: prc.left + ((prc.right - prc.left) + rw) / 2,
            bottom: prc.top + ((prc.bottom - prc.top) + rh) / 2,
        };
        unsafe {
            let rc = clamp_to_nearest_monitor(raw_rc);
            let h_inst = GetModuleHandleW(ptr::null());
            let cls = to_wide_nul("XenoReaderClass");
            let wt = to_wide_nul("XENO — C99 XL-Engine Offline Reader (Ctrl+Alt+R)");
            let hwnd = CreateWindowExW(
                0,
                cls.as_ptr(),
                wt.as_ptr(),
                WS_POPUP | WS_CAPTION | WS_SYSMENU | WS_VISIBLE | WS_BORDER,
                rc.left,
                rc.top,
                (rc.right - rc.left).max(400),
                (rc.bottom - rc.top).max(300),
                self.hwnd,
                ptr::null_mut(),
                h_inst,
                ptr::null_mut(),
            );
            if hwnd.is_null() {
                return;
            }
            apply_dwm_dark(hwnd);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, (self as *mut ShellState) as isize);
            self.reader_hwnd = hwnd;
            UpdateWindow(hwnd);
        }
    }

    fn populate_modal_closed_tabs(&mut self) {
        if self.modal_list.is_null() {
            return;
        }
        unsafe { SendMessageW(self.modal_list, LB_RESETCONTENT, 0, 0) };
        let closed = self.strip().closed_tabs();
        if closed.is_empty() {
            let w = to_wide_nul("(No recently closed tabs)");
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            return;
        }
        let now = now_unix_secs();
        for (i, c) in closed.iter().rev().take(25).enumerate() {
            let age = now.saturating_sub(c.closed_ts);
            let ago = if age < 60 {
                format!("{age}s ago")
            } else if age < 3600 {
                format!("{}m ago", age / 60)
            } else {
                format!("{}h ago", age / 3600)
            };
            let lbl = format!("{}. {} ({ago})  —  {}", i + 1, c.title, c.url);
            let w = to_wide_nul(&lbl);
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
        }
        unsafe { SendMessageW(self.modal_list, LB_SETCURSEL, 0, 0) };
    }

    fn populate_modal_task_manager(&mut self) {
        if self.modal_list.is_null() {
            return;
        }
        self.modal_refs.clear();
        unsafe { SendMessageW(self.modal_list, LB_RESETCONTENT, 0, 0) };
        for (wi, (_wid, glyph, _col)) in WORKSPACES.iter().enumerate() {
            let aidx = self.strips[wi].active_idx();
            for (ti, tab) in self.strips[wi].tabs().iter().enumerate() {
                let mut flags = String::new();
                if wi == self.ws_idx && ti == aidx {
                    flags.push_str("[ACT]");
                }
                if tab.sleeping {
                    flags.push_str("[z]");
                }
                if tab.in_private {
                    flags.push_str("[P]");
                }
                if tab.is_playing_audio {
                    flags.push_str("[♪]");
                } else if tab.muted {
                    flags.push_str("[M]");
                }
                if !tab.crash_timestamps.is_empty() {
                    flags.push_str(&format!("[!{}]", tab.crash_timestamps.len()));
                }
                if self.store.is_never_sleep(&tab.url) {
                    flags.push_str("[NS]");
                }
                if flags.is_empty() {
                    flags.push_str("[OK]");
                }
                let lbl = format!("[{glyph}] {flags} {}  —  {}", tab.title, tab.url);
                let w = to_wide_nul(&lbl);
                unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
                self.modal_refs.push((wi, ti));
            }
        }
        if !self.modal_refs.is_empty() {
            unsafe { SendMessageW(self.modal_list, LB_SETCURSEL, 0, 0) };
        }
    }

    fn populate_modal_reading_list(&mut self) {
        if self.modal_list.is_null() {
            return;
        }
        self.modal_urls.clear();
        unsafe { SendMessageW(self.modal_list, LB_RESETCONTENT, 0, 0) };
        if self.store.reading_list.is_empty() {
            let w = to_wide_nul("(Reading list empty — click Add Current)");
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            return;
        }
        for item in &self.store.reading_list {
            let mark = if item.read { "[✓]" } else { "[ ]" };
            let lbl = format!("{mark} {}  —  {}", item.title, item.url);
            let w = to_wide_nul(&lbl);
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            self.modal_urls.push(item.url.clone());
        }
        unsafe { SendMessageW(self.modal_list, LB_SETCURSEL, 0, 0) };
    }

    fn populate_modal_snapshots(&mut self) {
        if self.modal_list.is_null() {
            return;
        }
        unsafe { SendMessageW(self.modal_list, LB_RESETCONTENT, 0, 0) };
        if self.store.snapshots.is_empty() {
            let w = to_wide_nul("(No saved snapshots yet)");
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            return;
        }
        for snap in &self.store.snapshots {
            let lbl = format!("{}  ({} tab(s))", snap.name, snap.tabs.len());
            let w = to_wide_nul(&lbl);
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
        }
        unsafe { SendMessageW(self.modal_list, LB_SETCURSEL, 0, 0) };
    }

    fn collect_session_tabs(&self) -> Vec<SessionTab> {
        let mut items = Vec::new();
        for (wi, (ws_id, _, _)) in WORKSPACES.iter().enumerate() {
            let st = &self.strips[wi];
            let aidx = st.active_idx();
            for (ti, tab) in st.tabs().iter().enumerate() {
                if tab.in_private {
                    continue;
                }
                items.push(SessionTab {
                    ws_id: (*ws_id).to_owned(),
                    pinned: tab.pinned,
                    active: ti == aidx,
                    title: tab.title.clone(),
                    url: tab.url.clone(),
                });
            }
        }
        items
    }

    fn restore_session_tabs(&mut self, saved: &[SessionTab]) {
        if saved.is_empty() {
            return;
        }
        for (wi, (ws_id, _, _)) in WORKSPACES.iter().enumerate() {
            let ws_saved: Vec<&SessionTab> =
                saved.iter().filter(|t| t.ws_id == *ws_id).collect();
            if !ws_saved.is_empty() {
                let mut restored = TabStrip::new();
                for t in ws_saved {
                    restored.add_tab(&t.title, &t.url, t.pinned, false, t.active);
                }
                self.strips[wi] = restored;
            }
        }
        self.split_tab_id = None;
        #[cfg(feature_webview2)]
        {
            self.wv_tabs.clear();
            self.wv_pending.clear();
            if let Some(aid) = self.strip().active_tab().map(|t| t.id) {
                self.ensure_tab_webview(aid);
            }
        }
        self.sync_webviews();
        self.sync_shield_state();
        self.sync_url_bar();
        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
    }

    fn populate_modal_history(&mut self, query: &str) {
        if self.modal_list.is_null() {
            return;
        }
        let q = query.trim().to_ascii_lowercase();
        self.modal_urls.clear();
        unsafe { SendMessageW(self.modal_list, LB_RESETCONTENT, 0, 0) };
        for h in &self.store.history {
            if !q.is_empty()
                && !h.title.to_ascii_lowercase().contains(&q)
                && !h.url.to_ascii_lowercase().contains(&q)
            {
                continue;
            }
            let lbl = format!("{}  —  {}", h.title, h.url);
            let w = to_wide_nul(&lbl);
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            self.modal_urls.push(h.url.clone());
        }
        if !self.modal_urls.is_empty() {
            unsafe { SendMessageW(self.modal_list, LB_SETCURSEL, 0, 0) };
        }
    }

    fn populate_modal_downloads(&mut self) {
        if self.modal_list.is_null() {
            return;
        }
        self.modal_urls.clear();
        unsafe { SendMessageW(self.modal_list, LB_RESETCONTENT, 0, 0) };
        if self.store.downloads.is_empty() {
            let w = to_wide_nul("(No downloads captured yet)");
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            return;
        }
        for d in &self.store.downloads {
            let lbl = format!("{}  ->  {}", d.uri, d.path);
            let w = to_wide_nul(&lbl);
            unsafe { SendMessageW(self.modal_list, LB_ADDSTRING, 0, w.as_ptr() as isize) };
            self.modal_urls.push(d.uri.clone());
        }
    }

    fn open_modal(&mut self, kind: ModalKind) {
        self.hide_omni();
        if self.modal_kind == Some(kind) {
            self.close_modal();
            return;
        }
        self.close_modal();

        let (title, mw, mh) = match kind {
            ModalKind::History => ("XENO — History (Ctrl+H)", 640, 420),
            ModalKind::Downloads => ("XENO — Downloads (Ctrl+J)", 640, 380),
            ModalKind::Settings => ("XENO — Settings (Ctrl+,)", 540, 346),
            ModalKind::Shortcuts => ("XENO — Keyboard Shortcuts (Ctrl+/)", 560, 470),
            ModalKind::ClosedTabs => ("XENO — Recently Closed Tabs (Ctrl+Shift+H)", 640, 400),
            ModalKind::TaskManager => ("XENO — Tab Task Manager (Shift+Esc)", 700, 420),
            ModalKind::ReadingList => ("XENO — Reading List (Ctrl+Shift+R)", 660, 420),
            ModalKind::Snapshots => ("XENO — Named Session Snapshots (Ctrl+Shift+S)", 600, 380),
            ModalKind::DomainNotes => ("XENO — Per-Domain Scratchpad Notes (Ctrl+Shift+E)", 560, 360),
            ModalKind::ClearData => ("XENO — Clear Browsing Data (Ctrl+Shift+Delete)", 460, 340),
            ModalKind::DomainSwitcher => ("XENO — Quick Domain Switcher (Ctrl+Shift+G)", 620, 400),
        };
        let mut prc = Rect::default();
        unsafe { GetWindowRect(self.hwnd, &mut prc) };
        let raw_rc = Rect {
            left: prc.left + ((prc.right - prc.left) - mw) / 2,
            top: prc.top + ((prc.bottom - prc.top) - mh) / 2,
            right: prc.left + ((prc.right - prc.left) + mw) / 2,
            bottom: prc.top + ((prc.bottom - prc.top) + mh) / 2,
        };
        let mrc = unsafe { clamp_to_nearest_monitor(raw_rc) };
        let mx = mrc.left;
        let my = mrc.top;

        unsafe {
            let h_inst = GetModuleHandleW(ptr::null());
            let cls = to_wide_nul("XenoModalClass");
            let wt = to_wide_nul(title);
            let dlg = CreateWindowExW(
                0,
                cls.as_ptr(),
                wt.as_ptr(),
                WS_POPUP | WS_CAPTION | WS_SYSMENU | WS_VISIBLE | WS_BORDER,
                mx.max(40),
                my.max(40),
                mw,
                mh,
                self.hwnd,
                ptr::null_mut(),
                h_inst,
                ptr::null_mut(),
            );
            if dlg.is_null() {
                return;
            }
            apply_dwm_dark(dlg);
            SetWindowLongPtrW(dlg, GWLP_USERDATA, (self as *mut ShellState) as isize);
            self.modal_hwnd = dlg;
            self.modal_kind = Some(kind);

            let edit_cls = to_wide_nul("EDIT");
            let lb_cls = to_wide_nul("LISTBOX");
            let btn_cls = to_wide_nul("BUTTON");
            let st_cls = to_wide_nul("STATIC");
            let empty = to_wide_nul("");

            let make_btn = |lbl: &str, id: usize, bx: i32, by: i32, bw: i32| {
                let lw = to_wide_nul(lbl);
                CreateWindowExW(
                    0,
                    btn_cls.as_ptr(),
                    lw.as_ptr(),
                    WS_CHILD | WS_VISIBLE,
                    bx,
                    by,
                    bw,
                    28,
                    dlg,
                    id as *mut c_void,
                    h_inst,
                    ptr::null_mut(),
                );
            };

            match kind {
                ModalKind::History => {
                    let se = CreateWindowExW(
                        0,
                        edit_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
                        14,
                        12,
                        mw - 42,
                        26,
                        dlg,
                        MID_SEARCH as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
                        14,
                        46,
                        mw - 42,
                        mh - 128,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_search = se;
                    self.modal_list = lb;
                    make_btn("Open", MID_OPEN, 14, mh - 74, 88);
                    make_btn("Clear", MID_CLEAR, 110, mh - 74, 88);
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                    self.populate_modal_history("");
                    SetFocus(se);
                }
                ModalKind::Downloads => {
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
                        14,
                        14,
                        mw - 42,
                        mh - 96,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_list = lb;
                    make_btn("Clear", MID_CLEAR, 14, mh - 74, 88);
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                    self.populate_modal_downloads();
                }
                ModalKind::Settings => {
                    let labels = [
                        ("Search engine ({q}):", 18),
                        ("Homepage URL:", 76),
                        ("Auto-sleep minutes (0=off):", 134),
                    ];
                    for (txt, ly) in labels {
                        let lw = to_wide_nul(txt);
                        CreateWindowExW(
                            0,
                            st_cls.as_ptr(),
                            lw.as_ptr(),
                            WS_CHILD | WS_VISIBLE,
                            16,
                            ly,
                            mw - 48,
                            20,
                            dlg,
                            ptr::null_mut(),
                            h_inst,
                            ptr::null_mut(),
                        );
                    }
                    let se_val = to_wide_nul(&self.store.settings.search_engine);
                    let hp_val = to_wide_nul(&self.store.settings.homepage);
                    let sl_val = to_wide_nul(&self.store.settings.auto_sleep_minutes.to_string());
                    self.modal_s1 = CreateWindowExW(
                        0,
                        edit_cls.as_ptr(),
                        se_val.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
                        16,
                        40,
                        mw - 48,
                        26,
                        dlg,
                        ptr::null_mut(),
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_s2 = CreateWindowExW(
                        0,
                        edit_cls.as_ptr(),
                        hp_val.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
                        16,
                        98,
                        mw - 48,
                        26,
                        dlg,
                        ptr::null_mut(),
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_s3 = CreateWindowExW(
                        0,
                        edit_cls.as_ptr(),
                        sl_val.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
                        16,
                        156,
                        140,
                        26,
                        dlg,
                        ptr::null_mut(),
                        h_inst,
                        ptr::null_mut(),
                    );
                    let priv_checks: [(&str, bool); 2] = [
                        (
                            "Auto-reject cookie banners (strict reject/decline only)",
                            self.store.settings.cookie_auto_reject,
                        ),
                        (
                            "Fingerprint guard (canvas/WebGL/audio normalization)",
                            self.store.settings.fingerprint_guard,
                        ),
                    ];
                    for (i, (label, checked)) in priv_checks.iter().enumerate() {
                        let lw = to_wide_nul(label);
                        let cb = CreateWindowExW(
                            0,
                            btn_cls.as_ptr(),
                            lw.as_ptr(),
                            WS_CHILD | WS_VISIBLE | BS_AUTOCHECKBOX,
                            16,
                            196 + (i as i32) * 28,
                            mw - 48,
                            24,
                            dlg,
                            ptr::null_mut(),
                            h_inst,
                            ptr::null_mut(),
                        );
                        if *checked && !cb.is_null() {
                            SendMessageW(cb, BM_SETCHECK, BST_CHECKED, 0);
                        }
                        self.modal_checks[i] = cb;
                    }
                    make_btn("Save", MID_SAVE, 16, mh - 74, 92);
                    make_btn("Close", MID_CLOSE, mw - 118, mh - 74, 88);
                    SetFocus(self.modal_s1);
                }
                ModalKind::Shortcuts => {
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL,
                        14,
                        14,
                        mw - 42,
                        mh - 96,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    for line in SHORTCUT_LINES {
                        let w = to_wide_nul(line);
                        SendMessageW(lb, LB_ADDSTRING, 0, w.as_ptr() as isize);
                    }
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                }
                ModalKind::ClosedTabs => {
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
                        14,
                        14,
                        mw - 42,
                        mh - 96,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_list = lb;
                    make_btn("Restore", MID_OPEN, 14, mh - 74, 92);
                    make_btn("Clear", MID_CLEAR, 114, mh - 74, 88);
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                    self.populate_modal_closed_tabs();
                }
                ModalKind::TaskManager => {
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
                        14,
                        14,
                        mw - 42,
                        mh - 96,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_list = lb;
                    make_btn("Sleep/Wake", MID_ACT1, 14, mh - 74, 108);
                    make_btn("Close Tab", MID_ACT2, 130, mh - 74, 98);
                    make_btn("Deduplicate", MID_ACT3, 236, mh - 74, 110);
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                    self.populate_modal_task_manager();
                }
                ModalKind::ReadingList => {
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
                        14,
                        14,
                        mw - 42,
                        mh - 96,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_list = lb;
                    make_btn("Add Current", MID_ACT1, 14, mh - 74, 108);
                    make_btn("Open", MID_OPEN, 130, mh - 74, 78);
                    make_btn("Toggle Read", MID_ACT2, 216, mh - 74, 104);
                    make_btn("Remove", MID_ACT3, 328, mh - 74, 84);
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                    self.populate_modal_reading_list();
                }
                ModalKind::Snapshots => {
                    let se = CreateWindowExW(
                        0,
                        edit_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
                        14,
                        12,
                        mw - 156,
                        26,
                        dlg,
                        MID_SEARCH as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_search = se;
                    make_btn("Save Snap", MID_SAVE, mw - 132, 11, 104);
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
                        14,
                        46,
                        mw - 42,
                        mh - 128,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_list = lb;
                    make_btn("Restore", MID_OPEN, 14, mh - 74, 92);
                    make_btn("Delete", MID_ACT3, 114, mh - 74, 88);
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                    self.populate_modal_snapshots();
                    SetFocus(se);
                }
                ModalKind::DomainNotes => {
                    let cur_url = self
                        .strip()
                        .active_tab()
                        .map(|t| t.url.clone())
                        .unwrap_or_default();
                    let host_label = extract_host(&cur_url)
                        .map(|h| format!("Notes for {h}:"))
                        .unwrap_or_else(|| "Notes (navigate to an http/https site):".to_owned());
                    let lw = to_wide_nul(&host_label);
                    CreateWindowExW(
                        0,
                        st_cls.as_ptr(),
                        lw.as_ptr(),
                        WS_CHILD | WS_VISIBLE,
                        16,
                        14,
                        mw - 48,
                        20,
                        dlg,
                        ptr::null_mut(),
                        h_inst,
                        ptr::null_mut(),
                    );
                    let existing = to_wide_nul(self.store.get_domain_note(&cur_url));
                    let ed = CreateWindowExW(
                        0,
                        edit_cls.as_ptr(),
                        existing.as_ptr(),
                        WS_CHILD
                            | WS_VISIBLE
                            | WS_BORDER
                            | WS_VSCROLL
                            | ES_MULTILINE
                            | ES_AUTOVSCROLL
                            | ES_WANTRETURN,
                        16,
                        40,
                        mw - 48,
                        mh - 124,
                        dlg,
                        MID_SEARCH as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_s1 = ed;
                    make_btn("Save", MID_SAVE, 16, mh - 74, 88);
                    make_btn("Clear", MID_CLEAR, 112, mh - 74, 88);
                    make_btn("Close", MID_CLOSE, mw - 118, mh - 74, 88);
                    SetFocus(ed);
                }
                ModalKind::ClearData => {
                    let hdr = to_wide_nul("Select browsing data to purge permanently:");
                    CreateWindowExW(
                        0,
                        st_cls.as_ptr(),
                        hdr.as_ptr(),
                        WS_CHILD | WS_VISIBLE,
                        18,
                        16,
                        mw - 48,
                        22,
                        dlg,
                        ptr::null_mut(),
                        h_inst,
                        ptr::null_mut(),
                    );
                    let items: [(&str, bool); 6] = [
                        ("History (visited URLs)", true),
                        ("Downloads list", true),
                        ("Per-origin Zoom levels", false),
                        ("Force Dark origins", false),
                        ("Site Permissions", true),
                        ("Per-Domain Notes", false),
                    ];
                    for (i, (label, checked)) in items.iter().enumerate() {
                        let lw = to_wide_nul(label);
                        let cb = CreateWindowExW(
                            0,
                            btn_cls.as_ptr(),
                            lw.as_ptr(),
                            WS_CHILD | WS_VISIBLE | BS_AUTOCHECKBOX,
                            24,
                            46 + (i as i32) * 30,
                            mw - 60,
                            24,
                            dlg,
                            ptr::null_mut(),
                            h_inst,
                            ptr::null_mut(),
                        );
                        if *checked && !cb.is_null() {
                            SendMessageW(cb, BM_SETCHECK, BST_CHECKED, 0);
                        }
                        self.modal_checks[i] = cb;
                    }
                    self.modal_status = CreateWindowExW(
                        0,
                        st_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE,
                        18,
                        232,
                        mw - 48,
                        22,
                        dlg,
                        ptr::null_mut(),
                        h_inst,
                        ptr::null_mut(),
                    );
                    make_btn("Purge", MID_SAVE, 18, mh - 74, 96);
                    make_btn("Close", MID_CLOSE, mw - 118, mh - 74, 88);
                }
                ModalKind::DomainSwitcher => {
                    let se = CreateWindowExW(
                        0,
                        edit_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL,
                        14,
                        12,
                        mw - 42,
                        26,
                        dlg,
                        MID_SEARCH as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    let lb = CreateWindowExW(
                        0,
                        lb_cls.as_ptr(),
                        empty.as_ptr(),
                        WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | LBS_NOTIFY,
                        14,
                        46,
                        mw - 42,
                        mh - 128,
                        dlg,
                        MID_LIST as *mut c_void,
                        h_inst,
                        ptr::null_mut(),
                    );
                    self.modal_search = se;
                    self.modal_list = lb;
                    make_btn("Switch", MID_OPEN, 14, mh - 74, 92);
                    make_btn("Close", MID_CLOSE, mw - 116, mh - 74, 88);
                    self.populate_modal_domain_switcher("");
                    SetFocus(se);
                }
            }
        }
    }

    fn render_fallback_viewport(&mut self) {
        let ch = self.chrome_h();
        let vw = self.width.max(1) as u32;
        let vh = (self.height - ch - self.status_h()).max(1) as u32;
        let need = (vw as usize).saturating_mul(vh as usize).saturating_mul(4);
        self.viewport_fb.resize(need, 0);
        self.viewport_fb.fill(0);
        let html = br#"<body><section style="padding:24px;background:#0d1017;margin-bottom:16px;"><h1 style="height:36px;background:#241e12;">XENO</h1><p style="height:20px;background:#161b26;">Rust + WebView2 + 7x C99 XL-Engine</p></section><article style="width:60%;height:120px;background:#121722;"></article></body>"#;
        let _ = kernels::layout_paint_doc(html, b"", &mut self.viewport_fb, vw, vh, 0.0);
        rgba_to_bgra_inplace(&mut self.viewport_fb);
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
            let is_paused = self
                .strip()
                .tabs()
                .get(idx)
                .is_some_and(|t| self.store.is_adblock_paused(&t.url));
            let pin_lbl = if is_pinned { "Unpin tab" } else { "Pin tab" };
            let mute_lbl = if is_muted { "Unmute tab" } else { "Mute tab" };
            let shield_lbl = if is_paused {
                "Resume Shield on this site"
            } else {
                "Pause Shield on this site"
            };
            let entries = [
                (MF_STRING, CMD_NEW_RIGHT as usize, "New tab to the right"),
                (MF_STRING, CMD_DUPLICATE as usize, "Duplicate tab"),
                (MF_STRING, CMD_DETACH as usize, "Detach to new window"),
                (MF_STRING, CMD_PIN as usize, pin_lbl),
                (MF_STRING, CMD_MUTE as usize, mute_lbl),
                (MF_STRING, CMD_TOGGLE_ADBLOCK as usize, shield_lbl),
                (MF_STRING, CMD_ADD_READING as usize, "Add to Reading List"),
                (MF_STRING, CMD_READER as usize, "Open XL Offline Reader"),
                (MF_SEPARATOR, 0, ""),
                (MF_STRING, CMD_GROUP_BRASS as usize, "Group: Brass"),
                (MF_STRING, CMD_GROUP_CYAN as usize, "Group: Cyan"),
                (MF_STRING, CMD_GROUP_EMERALD as usize, "Group: Emerald"),
                (MF_STRING, CMD_GROUP_ROSE as usize, "Group: Rose"),
                (MF_STRING, CMD_GROUP_VIOLET as usize, "Group: Violet"),
                (MF_STRING, CMD_GROUP_CLEAR as usize, "Group: Clear"),
                (MF_SEPARATOR, 0, ""),
                (MF_STRING, CMD_REOPEN as usize, "Reopen closed tab"),
                (MF_STRING, CMD_CLOSE_RIGHT as usize, "Close tabs to the right"),
                (MF_STRING, CMD_CLOSE_OTHERS as usize, "Close other tabs"),
                (MF_STRING, CMD_CLOSE as usize, "Close tab"),
            ];
            for (flags, id, label) in entries {
                let w = to_wide_nul(label);
                AppendMenuW(
                    menu,
                    flags,
                    id,
                    if label.is_empty() {
                        ptr::null()
                    } else {
                        w.as_ptr()
                    },
                );
            }
            let mut pt = Point { x: 0, y: 0 };
            GetCursorPos(&mut pt);
            let cmd = TrackPopupMenu(
                menu,
                TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x,
                pt.y,
                0,
                self.hwnd,
                ptr::null(),
            ) as u32;
            DestroyMenu(menu);

            match cmd {
                CMD_NEW_RIGHT => {
                    let hp = self.store.settings.homepage.clone();
                    self.open_new_tab(&hp, false, true);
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
                    self.detach_tab(idx);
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
                        let wi = self.ws_idx;
                        let pills_w = self.metrics.ws_pills_w;
                        invalidate_tab_rect(self.hwnd, &mut self.strips[wi], idx, self.width, pills_w);
                    }
                }
                CMD_TOGGLE_ADBLOCK => {
                    if let Some(url) = self.strip().tabs().get(idx).map(|t| t.url.clone()) {
                        let paused = self.store.toggle_adblock_paused(&url);
                        self.sync_shield_state();
                        if let Some(host) = extract_host(&url) {
                            let msg = if paused {
                                format!("Shield PAUSED on {host}")
                            } else {
                                format!("Shield ACTIVE on {host}")
                            };
                            self.set_status_notice(&msg);
                        }
                        invalidate_chrome(self.hwnd, self.width, self.chrome_h());
                    }
                }
                CMD_ADD_READING => {
                    if let Some((t, u)) = self
                        .strip()
                        .tabs()
                        .get(idx)
                        .map(|t| (t.title.clone(), t.url.clone()))
                    {
                        if self.store.add_reading_item(&t, &u) {
                            self.set_status_notice("Added to Reading List");
                        } else {
                            self.set_status_notice("Already in Reading List or unsupported URL");
                        }
                    }
                }
                CMD_READER => {
                    self.select_tab_in_current_ws(idx);
                    self.open_reader_window();
                }
                CMD_GROUP_BRASS => {
                    self.strip_mut().set_group(idx, Some(1));
                    invalidate_tab_bar(self.hwnd, self.width);
                }
                CMD_GROUP_CYAN => {
                    self.strip_mut().set_group(idx, Some(2));
                    invalidate_tab_bar(self.hwnd, self.width);
                }
                CMD_GROUP_EMERALD => {
                    self.strip_mut().set_group(idx, Some(3));
                    invalidate_tab_bar(self.hwnd, self.width);
                }
                CMD_GROUP_ROSE => {
                    self.strip_mut().set_group(idx, Some(4));
                    invalidate_tab_bar(self.hwnd, self.width);
                }
                CMD_GROUP_VIOLET => {
                    self.strip_mut().set_group(idx, Some(5));
                    invalidate_tab_bar(self.hwnd, self.width);
                }
                CMD_GROUP_CLEAR => {
                    self.strip_mut().set_group(idx, None);
                    invalidate_tab_bar(self.hwnd, self.width);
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
                    let ids: Vec<u64> = self
                        .strip_mut()
                        .close_right(idx)
                        .into_iter()
                        .map(|t| t.id)
                        .collect();
                    if !ids.is_empty() {
                        self.drop_closed_ids(&ids);
                    }
                }
                CMD_CLOSE_OTHERS => {
                    let ids: Vec<u64> = self
                        .strip_mut()
                        .close_others(idx)
                        .into_iter()
                        .map(|t| t.id)
                        .collect();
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
        self.close_reader_window();
        self.close_modal();
        if !self.omni_popup.is_null() {
            unsafe {
                SetWindowLongPtrW(self.omni_popup, GWLP_USERDATA, 0);
                DestroyWindow(self.omni_popup);
            }
            self.omni_popup = ptr::null_mut();
        }
        #[cfg(feature_webview2)]
        {
            self.wv_tabs.clear();
            self.wv_env = None;
        }
        if !self.edit_bg_brush.is_null() {
            unsafe { DeleteObject(self.edit_bg_brush) };
            self.edit_bg_brush = ptr::null_mut();
        }
        if !self.modal_bg_brush.is_null() {
            unsafe { DeleteObject(self.modal_bg_brush) };
            self.modal_bg_brush = ptr::null_mut();
        }
        if !self.ui_font.is_null() {
            unsafe { DeleteObject(self.ui_font) };
            self.ui_font = ptr::null_mut();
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
    let exists = state
        .strips
        .iter()
        .any(|s| s.tabs().iter().any(|t| t.id == tab_id));
    if !exists {
        drop(tab_obj);
        return;
    }
    let mut ntp_html: Option<String> = None;
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        let (url, muted, in_private) = {
            let t = &state.strips[wi].tabs()[ti];
            (t.url.clone(), t.muted, t.in_private)
        };
        if url == "xeno://newtab" {
            ntp_html = Some(state.build_ntp_for_ws(wi));
        } else {
            let z = state.store.get_zoom(&url);
            if (z - 1.0).abs() > 0.001 {
                tab_obj.set_zoom(z);
            }
            if !in_private && state.store.is_force_dark(&url) {
                state.strips[wi].set_force_dark(ti, true);
                tab_obj.exec_script(build_force_dark_js(true));
            }
        }
        if state.store.settings.cookie_auto_reject {
            tab_obj.add_doc_script(build_cookie_auto_reject_js(true));
        }
        if state.store.settings.fingerprint_guard {
            tab_obj.add_doc_script(build_fingerprint_guard_js(true));
        }
        if muted {
            tab_obj.set_muted(true);
        }
        let (cb, cf) = tab_obj.nav_state();
        state.strips[wi].set_nav_state(ti, cb, cf);
        state.strips[wi].set_playing_audio(ti, tab_obj.is_playing_audio());
    }
    if let Some(html) = ntp_html {
        tab_obj.navigate_html(&html);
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
    let title =
        String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned();
    if let Some(target) = &state.smoke_target_title {
        if title == *target {
            state.smoke_matched_title = Some(title.clone());
        }
    }
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        state.strips[wi].set_title(ti, &title);
        let (url, in_private) = {
            let t = &state.strips[wi].tabs()[ti];
            (t.url.clone(), t.in_private)
        };
        if !in_private && !state.ephemeral && (url.starts_with("http://") || url.starts_with("https://")) {
            state.store.record_visit(&title, &url);
        }
        if wi == state.ws_idx {
            let pills_w = state.metrics.ws_pills_w;
            invalidate_tab_rect(state.hwnd, &mut state.strips[wi], ti, state.width, pills_w);
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_source(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() || utf8.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let url =
        String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned();
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        let keep_ntp = url == "about:blank" && state.strips[wi].tabs()[ti].url == "xeno://newtab";
        if !keep_ntp {
            state.strips[wi].set_url(ti, &url);
        }
        let (cb, cf) = state
            .wv_tabs
            .get(&tab_id)
            .map(WebViewTab::nav_state)
            .unwrap_or((false, false));
        state.strips[wi].set_nav_state(ti, cb, cf);
        if !state.strips[wi].tabs()[ti].in_private
            && (url.starts_with("http://") || url.starts_with("https://"))
        {
            let fd = state.store.is_force_dark(&url);
            state.strips[wi].set_force_dark(ti, fd);
        }
        if wi == state.ws_idx && ti == state.strips[wi].active_idx() {
            state.sync_url_bar();
            invalidate_chrome(state.hwnd, state.width, state.chrome_h());
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_new_win(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() || utf8.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let url =
        String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned();
    let in_private = state
        .find_tab_mut(tab_id)
        .is_some_and(|(wi, ti)| state.strips[wi].tabs()[ti].in_private);
    state.open_new_tab(&url, in_private, true);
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
        let prev_nav = {
            let t = &state.strips[wi].tabs()[ti];
            (t.can_go_back, t.can_go_forward)
        };
        let mut nav_changed = false;
        state.strips[wi].set_loading(ti, is_loading != 0);
        if is_loading == 0 {
            let (url, force_dark, in_private) = {
                let t = &state.strips[wi].tabs()[ti];
                (t.url.clone(), t.force_dark, t.in_private)
            };
            if let Some(wvt) = state.wv_tabs.get(&tab_id) {
                let (cb, cf) = wvt.nav_state();
                let playing = wvt.is_playing_audio();
                let should_dark = force_dark
                    || (!in_private
                        && (url.starts_with("http://") || url.starts_with("https://"))
                        && state.store.is_force_dark(&url));
                if url.starts_with("http://") || url.starts_with("https://") {
                    if should_dark {
                        wvt.exec_script(build_force_dark_js(true));
                    }
                    if state.store.settings.cookie_auto_reject {
                        wvt.exec_script(build_cookie_auto_reject_js(true));
                    }
                    if state.store.settings.fingerprint_guard {
                        wvt.exec_script(build_fingerprint_guard_js(true));
                    }
                    let scripts = load_userscripts(state.store.root_dir());
                    for (_name, code) in scripts {
                        wvt.exec_script(&wrap_userscript_js(&code));
                    }
                }
                state.strips[wi].set_nav_state(ti, cb, cf);
                state.strips[wi].set_playing_audio(ti, playing);
                nav_changed = (cb, cf) != prev_nav;
            }
        }
        if wi == state.ws_idx {
            let pills_w = state.metrics.ws_pills_w;
            invalidate_tab_rect(state.hwnd, &mut state.strips[wi], ti, state.width, pills_w);
            if nav_changed && ti == state.strips[wi].active_idx() {
                invalidate_nav_bar(state.hwnd, state.width, state.metrics.tab_bar_h, state.metrics.nav_bar_h);
            }
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_process_failed(ctx: *mut c_void, tab_id: u64, _kind: i32) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let now = now_unix_secs();
    let allow = if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        let ok = state.strips[wi].check_crash_reload(ti, now);
        state.strips[wi].set_loading(ti, false);
        ok
    } else {
        false
    };
    if allow {
        if let Some(wvt) = state.wv_tabs.get(&tab_id) {
            wvt.reload();
        }
        state.set_status_notice("Tab process crashed — auto-reloaded");
    } else {
        state.set_status_notice("Tab crashed >3x in 30s — auto-reload paused");
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_download(
    ctx: *mut c_void,
    tab_id: u64,
    uri_utf8: *const u8,
    uri_len: usize,
    path_utf8: *const u8,
    path_len: usize,
) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let uri = if uri_utf8.is_null() || uri_len == 0 {
        String::new()
    } else {
        String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(uri_utf8, uri_len) })
            .into_owned()
    };
    let path = if path_utf8.is_null() || path_len == 0 {
        String::new()
    } else {
        String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(path_utf8, path_len) })
            .into_owned()
    };
    let in_private = state
        .find_tab_mut(tab_id)
        .is_some_and(|(wi, ti)| state.strips[wi].tabs()[ti].in_private);
    if !in_private && !state.ephemeral {
        state.store.record_download(&uri, &path);
    }
    let display = if !path.is_empty() {
        Path::new(&path)
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or(&path)
            .to_owned()
    } else {
        uri
    };
    state.set_status_notice(&format!("Download started: {display}"));
}

#[cfg(feature_webview2)]
extern "C" fn cb_audio(ctx: *mut c_void, tab_id: u64, is_playing: i32) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        state.strips[wi].set_playing_audio(ti, is_playing != 0);
        if wi == state.ws_idx {
            let pills_w = state.metrics.ws_pills_w;
            invalidate_tab_rect(state.hwnd, &mut state.strips[wi], ti, state.width, pills_w);
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_status(ctx: *mut c_void, _tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let txt = if utf8.is_null() || len == 0 {
        String::new()
    } else {
        String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned()
    };
    if state.hover_url == txt {
        return;
    }
    state.hover_url = txt;
    let vis = state.status_visible();
    if vis != state.last_status_shown {
        state.last_status_shown = vis;
        state.sync_webviews();
    }
    invalidate_bottom_bar(state.hwnd, state.width, state.height);
}

#[cfg(feature_webview2)]
extern "C" fn cb_permission(
    ctx: *mut c_void,
    tab_id: u64,
    origin_utf8: *const u8,
    origin_len: usize,
    kind: i32,
    is_user_initiated: i32,
) -> i32 {
    let _ = is_user_initiated;
    if ctx.is_null() || origin_utf8.is_null() || origin_len == 0 || kind <= 0 {
        return 2; // Safe default: deny
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let uri = String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(origin_utf8, origin_len) })
        .into_owned();
    let Some(orig) = origin_key(&uri) else {
        return 2;
    };
    if let Some(saved) = state.store.get_permission(&uri, kind) {
        if saved == 1 || saved == 2 {
            return saved;
        }
    }
    let in_private = state
        .find_tab_mut(tab_id)
        .is_some_and(|(wi, ti)| state.strips[wi].tabs()[ti].in_private);
    let label = permission_kind_label(kind);
    let text = format!(
        "{orig} requests permission for: {label}\n\nYes = Allow & Remember\nNo = Deny & Remember\nCancel = Deny once"
    );
    let caption = to_wide_nul("XENO — Site Permission Request");
    let body = to_wide_nul(&text);
    let ans = unsafe {
        MessageBoxW(
            state.hwnd,
            body.as_ptr(),
            caption.as_ptr(),
            MB_YESNOCANCEL | MB_ICONQUESTION | MB_DEFBUTTON2,
        )
    };
    match ans {
        IDYES => {
            if !in_private && !state.ephemeral {
                state.store.set_permission(&uri, kind, 1);
            }
            state.set_status_notice(&format!("Allowed {label} for {orig}"));
            1
        }
        IDNO => {
            if !in_private && !state.ephemeral {
                state.store.set_permission(&uri, kind, 2);
            }
            state.set_status_notice(&format!("Denied {label} for {orig}"));
            2
        }
        _ => {
            state.set_status_notice(&format!("Denied {label} once for {orig}"));
            2
        }
    }
}

#[cfg(feature_webview2)]
extern "C" fn cb_favicon(ctx: *mut c_void, tab_id: u64, utf8: *const u8, len: usize) {
    if ctx.is_null() {
        return;
    }
    let state = unsafe { &mut *(ctx.cast::<ShellState>()) };
    let uri = if utf8.is_null() || len == 0 {
        String::new()
    } else {
        String::from_utf8_lossy(unsafe { std::slice::from_raw_parts(utf8, len) }).into_owned()
    };
    if let Some((wi, ti)) = state.find_tab_mut(tab_id) {
        let prev = state.strips[wi].tabs()[ti].favicon_uri.clone();
        state.strips[wi].set_favicon_uri(ti, &uri);
        if wi == state.ws_idx && state.strips[wi].tabs()[ti].favicon_uri != prev {
            let pills_w = state.metrics.ws_pills_w;
            invalidate_tab_rect(state.hwnd, &mut state.strips[wi], ti, state.width, pills_w);
        }
    }
}

fn tab_dirty_rect(
    strip: &mut TabStrip,
    idx: usize,
    win_w: i32,
    tab_h: i32,
    pills_w: i32,
) -> Option<Rect> {
    let avail = (win_w - pills_w).max(160);
    let (l, r) = strip.tab_span(idx, avail)?;
    let left = (pills_w + l - 2).max(pills_w);
    let right = (pills_w + r + 2).min(win_w.max(1));
    if right <= left {
        return None;
    }
    Some(Rect {
        left,
        top: 0,
        right,
        bottom: tab_h.max(1),
    })
}

fn invalidate_tab_rect(
    hwnd: *mut c_void,
    strip: &mut TabStrip,
    idx: usize,
    win_w: i32,
    pills_w: i32,
) {
    if hwnd.is_null() {
        return;
    }
    let th = scale_px(TAB_BAR_H, window_dpi_scale(hwnd));
    if let Some(rc) = tab_dirty_rect(strip, idx, win_w, th, pills_w) {
        unsafe { InvalidateRect(hwnd, &rc, 0) };
    }
}

fn invalidate_nav_bar(hwnd: *mut c_void, w: i32, tab_h: i32, nav_h: i32) {
    if hwnd.is_null() {
        return;
    }
    let rc = Rect {
        left: 0,
        top: tab_h.max(0),
        right: w.max(1),
        bottom: (tab_h + nav_h).max(tab_h + 1),
    };
    unsafe { InvalidateRect(hwnd, &rc, 0) };
}

fn invalidate_tab_bar(hwnd: *mut c_void, w: i32) {
    if hwnd.is_null() {
        return;
    }
    let th = scale_px(TAB_BAR_H, window_dpi_scale(hwnd));
    let rc = Rect {
        left: 0,
        top: 0,
        right: w.max(1),
        bottom: th,
    };
    unsafe { InvalidateRect(hwnd, &rc, 0) };
}

fn invalidate_chrome(hwnd: *mut c_void, w: i32, ch: i32) {
    if hwnd.is_null() {
        return;
    }
    let th = scale_px(TAB_BAR_H, window_dpi_scale(hwnd));
    let rc = Rect {
        left: 0,
        top: 0,
        right: w.max(1),
        bottom: ch.max(th),
    };
    unsafe { InvalidateRect(hwnd, &rc, 0) };
}

fn invalidate_bottom_bar(hwnd: *mut c_void, w: i32, h: i32) {
    if hwnd.is_null() {
        return;
    }
    let sh = scale_px(STATUS_BAR_H, window_dpi_scale(hwnd));
    let rc = Rect {
        left: 0,
        top: (h - sh - 2).max(0),
        right: w.max(1),
        bottom: h.max(1),
    };
    unsafe { InvalidateRect(hwnd, &rc, 0) };
}

fn invalidate_all(hwnd: *mut c_void, w: i32, h: i32) {
    if hwnd.is_null() {
        return;
    }
    let rc = Rect {
        left: 0,
        top: 0,
        right: w.max(1),
        bottom: h.max(1),
    };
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
        if msg == WM_SYSKEYDOWN {
            let alt = (GetKeyState(VK_MENU) as u16 & 0x8000) != 0;
            if alt && w_param == VK_D {
                state.focus_omnibox();
                return 0;
            }
        }
        if msg == WM_KEYDOWN {
            if w_param == VK_F6 {
                let shift = (GetKeyState(VK_SHIFT) as u16 & 0x8000) != 0;
                state.cycle_chrome_focus(shift);
                return 0;
            }
            if w_param == VK_TAB && !state.show_omni {
                let ctrl = (GetKeyState(VK_CONTROL) as u16 & 0x8000) != 0;
                let alt = (GetKeyState(VK_MENU) as u16 & 0x8000) != 0;
                if !ctrl && !alt {
                    let shift = (GetKeyState(VK_SHIFT) as u16 & 0x8000) != 0;
                    state.cycle_chrome_focus(shift);
                    return 0;
                }
            }
            if w_param == VK_RETURN {
                let raw = get_window_text(hwnd);
                state.accept_omni_or_url(&raw);
                return 0;
            }
            if w_param == VK_ESCAPE && state.show_omni {
                state.hide_omni();
                return 0;
            }
            if state.show_omni && (w_param == VK_DOWN || w_param == VK_UP) {
                let cnt = SendMessageW(state.omni_list, LB_GETCOUNT, 0, 0) as i32;
                if cnt > 0 {
                    let cur = SendMessageW(state.omni_list, LB_GETCURSEL, 0, 0) as i32;
                    let next = if w_param == VK_DOWN {
                        if cur < 0 { 0 } else { (cur + 1).min(cnt - 1) }
                    } else if cur <= 0 {
                        0
                    } else {
                        cur - 1
                    };
                    SendMessageW(state.omni_list, LB_SETCURSEL, next as usize, 0);
                }
                return 0;
            }
        }
        if msg == WM_CHAR && (w_param == VK_RETURN || (w_param == VK_ESCAPE && state.show_omni)) {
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

unsafe extern "system" fn omni_popup_proc(
    hwnd: *mut c_void,
    msg: u32,
    w_param: usize,
    l_param: isize,
) -> isize {
    let ptr_state = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut ShellState;
    if !ptr_state.is_null() {
        let state = &mut *ptr_state;
        match msg {
            WM_CTLCOLORLISTBOX => {
                let hdc = w_param as *mut c_void;
                SetTextColor(hdc, rgb(243, 239, 230));
                SetBkColor(hdc, rgb(10, 12, 18));
                return state.edit_bg_brush as isize;
            }
            WM_COMMAND => {
                let id = w_param & 0xFFFF;
                let code = (w_param >> 16) & 0xFFFF;
                if id == OMNI_LIST_ID && code == LBN_DBLCLK {
                    let sel = SendMessageW(state.omni_list, LB_GETCURSEL, 0, 0) as i32;
                    if sel >= 0 {
                        if let Some(url) = state.omni_urls.get(sel as usize).cloned() {
                            state.hide_omni();
                            state.navigate_active(&url);
                        }
                    }
                    return 0;
                }
            }
            _ => {}
        }
    }
    DefWindowProcW(hwnd, msg, w_param, l_param)
}

unsafe extern "system" fn reader_proc(
    hwnd: *mut c_void,
    msg: u32,
    w_param: usize,
    l_param: isize,
) -> isize {
    let ptr_state = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut ShellState;
    if !ptr_state.is_null() {
        let state = &mut *ptr_state;
        match msg {
            WM_CLOSE => {
                state.close_reader_window();
                return 0;
            }
            WM_KEYDOWN if w_param == VK_ESCAPE => {
                state.close_reader_window();
                return 0;
            }
            WM_ERASEBKGND => return 1,
            WM_MOUSEWHEEL => {
                let delta = ((w_param >> 16) & 0xFFFF) as i16 as i32;
                state.reader_scroll_y =
                    (state.reader_scroll_y + if delta > 0 { -48.0 } else { 48.0 }).clamp(0.0, 2000.0);
                InvalidateRect(hwnd, ptr::null(), 0);
                return 0;
            }
            WM_SIZE => {
                InvalidateRect(hwnd, ptr::null(), 0);
                return 0;
            }
            WM_PAINT => {
                let mut ps = std::mem::zeroed::<PaintStruct>();
                let hdc = BeginPaint(hwnd, &mut ps);
                let mut rc = Rect::default();
                GetClientRect(hwnd, &mut rc);
                let cw = (rc.right - rc.left).max(1) as u32;
                let ch = (rc.bottom - rc.top).max(1) as u32;
                let need = (cw as usize).saturating_mul(ch as usize).saturating_mul(4);
                state.reader_fb.resize(need, 0);
                state.reader_fb.fill(0);
                let _ = kernels::layout_paint_doc(
                    state.reader_html.as_bytes(),
                    b"",
                    &mut state.reader_fb,
                    cw,
                    ch,
                    state.reader_scroll_y,
                );
                rgba_to_bgra_inplace(&mut state.reader_fb);
                let bmi = BitmapInfo {
                    bmi_header: BitmapInfoHeader {
                        bi_size: std::mem::size_of::<BitmapInfoHeader>() as u32,
                        bi_width: cw as i32,
                        bi_height: -(ch as i32),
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
                    0,
                    cw as i32,
                    ch as i32,
                    0,
                    0,
                    cw as i32,
                    ch as i32,
                    state.reader_fb.as_ptr().cast(),
                    &bmi,
                    DIB_RGB_COLORS,
                    SRCCOPY,
                );
                EndPaint(hwnd, &ps);
                return 0;
            }
            _ => {}
        }
    }
    DefWindowProcW(hwnd, msg, w_param, l_param)
}

unsafe extern "system" fn modal_proc(
    hwnd: *mut c_void,
    msg: u32,
    w_param: usize,
    l_param: isize,
) -> isize {
    let ptr_state = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut ShellState;
    if !ptr_state.is_null() {
        let state = &mut *ptr_state;
        match msg {
            WM_CLOSE => {
                state.close_modal();
                return 0;
            }
            WM_KEYDOWN if w_param == VK_ESCAPE => {
                state.close_modal();
                return 0;
            }
            WM_ERASEBKGND => {
                let hdc = w_param as *mut c_void;
                let mut rc = Rect::default();
                GetClientRect(hwnd, &mut rc);
                FillRect(hdc, &rc, state.modal_bg_brush);
                return 1;
            }
            WM_CTLCOLORSTATIC => {
                let hdc = w_param as *mut c_void;
                SetTextColor(hdc, rgb(242, 201, 125));
                SetBkColor(hdc, rgb(13, 16, 23));
                return state.modal_bg_brush as isize;
            }
            WM_CTLCOLOREDIT | WM_CTLCOLORLISTBOX => {
                let hdc = w_param as *mut c_void;
                SetTextColor(hdc, rgb(243, 239, 230));
                SetBkColor(hdc, rgb(10, 12, 18));
                return state.edit_bg_brush as isize;
            }
            WM_CTLCOLORBTN => {
                let hdc = w_param as *mut c_void;
                SetTextColor(hdc, rgb(243, 239, 230));
                SetBkColor(hdc, rgb(13, 16, 23));
                return state.modal_bg_brush as isize;
            }
            WM_COMMAND => {
                let id = w_param & 0xFFFF;
                let code = (w_param >> 16) & 0xFFFF;
                if id == MID_SEARCH && code == EN_CHANGE {
                    if state.modal_kind == Some(ModalKind::History) {
                        let q = get_window_text(state.modal_search);
                        state.populate_modal_history(&q);
                        return 0;
                    }
                    if state.modal_kind == Some(ModalKind::DomainSwitcher) {
                        let q = get_window_text(state.modal_search);
                        state.populate_modal_domain_switcher(&q);
                        return 0;
                    }
                }
                if (id == MID_LIST && code == LBN_DBLCLK)
                    || (id == MID_OPEN && code == BN_CLICKED)
                {
                    let sel = SendMessageW(state.modal_list, LB_GETCURSEL, 0, 0) as i32;
                    match state.modal_kind {
                        Some(ModalKind::History) | Some(ModalKind::ReadingList) if sel >= 0 => {
                            if let Some(url) = state.modal_urls.get(sel as usize).cloned() {
                                state.close_modal();
                                state.navigate_active(&url);
                            }
                        }
                        Some(ModalKind::DomainSwitcher) if sel >= 0 => {
                            if let Some(&(wi, ti)) = state.modal_refs.get(sel as usize) {
                                state.close_modal();
                                if wi != state.ws_idx {
                                    state.switch_workspace(wi);
                                }
                                state.select_tab_in_current_ws(ti);
                            }
                        }
                        Some(ModalKind::ClosedTabs) if sel >= 0 => {
                            if let Some(tid) = state.strip_mut().reopen_closed_at(sel as usize) {
                                #[cfg(feature_webview2)]
                                state.ensure_tab_webview(tid);
                                let _ = tid;
                                state.sync_webviews();
                                state.sync_shield_state();
                                state.sync_url_bar();
                                invalidate_chrome(state.hwnd, state.width, state.chrome_h());
                                state.populate_modal_closed_tabs();
                            }
                        }
                        Some(ModalKind::Snapshots) if sel >= 0 => {
                            if let Some(tabs) = state
                                .store
                                .snapshots
                                .get(sel as usize)
                                .map(|s| s.tabs.clone())
                            {
                                state.close_modal();
                                state.restore_session_tabs(&tabs);
                                state.set_status_notice("Session snapshot restored");
                            }
                        }
                        _ => {}
                    }
                    return 0;
                }
                if id == MID_ACT1 && code == BN_CLICKED {
                    match state.modal_kind {
                        Some(ModalKind::TaskManager) => {
                            let sel = SendMessageW(state.modal_list, LB_GETCURSEL, 0, 0) as i32;
                            if sel >= 0 {
                                if let Some(&(wi, ti)) = state.modal_refs.get(sel as usize) {
                                    let is_sleeping = state.strips[wi]
                                        .tabs()
                                        .get(ti)
                                        .is_some_and(|t| t.sleeping);
                                    if is_sleeping {
                                        let now = state.now_tick();
                                        state.strips[wi].wake_tab(ti, now);
                                    } else if !(wi == state.ws_idx
                                        && ti == state.strips[wi].active_idx())
                                    {
                                        state.strips[wi].set_sleeping(ti, true);
                                        #[cfg(feature_webview2)]
                                        if let Some(tid) =
                                            state.strips[wi].tabs().get(ti).map(|t| t.id)
                                        {
                                            state.wv_tabs.remove(&tid);
                                            state.wv_pending.remove(&tid);
                                        }
                                    }
                                    state.populate_modal_task_manager();
                                    invalidate_tab_bar(state.hwnd, state.width);
                                }
                            }
                        }
                        Some(ModalKind::ReadingList) => {
                            if let Some((t, u)) = state
                                .strip()
                                .active_tab()
                                .map(|t| (t.title.clone(), t.url.clone()))
                            {
                                let added = state.store.add_reading_item(&t, &u);
                                state.populate_modal_reading_list();
                                state.set_status_notice(if added {
                                    "Added to Reading List"
                                } else {
                                    "Already in Reading List or unsupported URL"
                                });
                            }
                        }
                        _ => {}
                    }
                    return 0;
                }
                if id == MID_ACT2 && code == BN_CLICKED {
                    let sel = SendMessageW(state.modal_list, LB_GETCURSEL, 0, 0) as i32;
                    match state.modal_kind {
                        Some(ModalKind::TaskManager) if sel >= 0 => {
                            if let Some(&(wi, ti)) = state.modal_refs.get(sel as usize) {
                                if state.strips[wi].tabs().len() > 1 {
                                    if wi == state.ws_idx {
                                        state.close_tab_and_webview(ti, false);
                                    } else if let Some(c) = state.strips[wi].close_tab(ti, false) {
                                        state.drop_closed_ids(&[c.id]);
                                    }
                                    state.populate_modal_task_manager();
                                }
                            }
                        }
                        Some(ModalKind::ReadingList) if sel >= 0 => {
                            let _ = state.store.toggle_reading_done(sel as usize);
                            state.populate_modal_reading_list();
                        }
                        _ => {}
                    }
                    return 0;
                }
                if id == MID_ACT3 && code == BN_CLICKED {
                    let sel = SendMessageW(state.modal_list, LB_GETCURSEL, 0, 0) as i32;
                    match state.modal_kind {
                        Some(ModalKind::TaskManager) => {
                            let mut total = 0_usize;
                            for wi in 0..WORKSPACES.len() {
                                let ids: Vec<u64> = state.strips[wi]
                                    .deduplicate_tabs()
                                    .into_iter()
                                    .map(|t| t.id)
                                    .collect();
                                if !ids.is_empty() {
                                    total += ids.len();
                                    state.drop_closed_ids(&ids);
                                }
                            }
                            state.populate_modal_task_manager();
                            state.set_status_notice(&format!("Deduplicated {total} tab(s)"));
                        }
                        Some(ModalKind::ReadingList) if sel >= 0 => {
                            let _ = state.store.remove_reading_item(sel as usize);
                            state.populate_modal_reading_list();
                        }
                        Some(ModalKind::Snapshots) if sel >= 0 => {
                            let _ = state.store.delete_snapshot(sel as usize);
                            state.populate_modal_snapshots();
                        }
                        _ => {}
                    }
                    return 0;
                }
                if id == MID_CLEAR && code == BN_CLICKED {
                    match state.modal_kind {
                        Some(ModalKind::History) => {
                            state.store.clear_history();
                            state.populate_modal_history("");
                            state.set_status_notice("History cleared");
                        }
                        Some(ModalKind::Downloads) => {
                            state.store.clear_downloads();
                            state.populate_modal_downloads();
                            state.set_status_notice("Downloads list cleared");
                        }
                        Some(ModalKind::ClosedTabs) => {
                            state.strip_mut().clear_closed_tabs();
                            state.populate_modal_closed_tabs();
                            state.set_status_notice("Closed tabs cleared");
                        }
                        Some(ModalKind::DomainNotes) => {
                            if let Some(u) = state.strip().active_tab().map(|t| t.url.clone()) {
                                state.store.set_domain_note(&u, "");
                                let empty = to_wide_nul("");
                                SetWindowTextW(state.modal_s1, empty.as_ptr());
                                state.set_status_notice("Domain note cleared");
                            }
                        }
                        _ => {}
                    }
                    return 0;
                }
                if id == MID_SAVE && code == BN_CLICKED {
                    match state.modal_kind {
                        Some(ModalKind::Settings) => {
                            let se = get_window_text(state.modal_s1).trim().to_owned();
                            let hp = get_window_text(state.modal_s2).trim().to_owned();
                            let sl = get_window_text(state.modal_s3)
                                .trim()
                                .parse::<u32>()
                                .unwrap_or(state.store.settings.auto_sleep_minutes)
                                .clamp(0, 240);
                            let car = !state.modal_checks[0].is_null()
                                && (SendMessageW(state.modal_checks[0], BM_GETCHECK, 0, 0) as usize
                                    == BST_CHECKED);
                            let fpg = !state.modal_checks[1].is_null()
                                && (SendMessageW(state.modal_checks[1], BM_GETCHECK, 0, 0) as usize
                                    == BST_CHECKED);
                            if !se.is_empty() {
                                state.store.settings.search_engine = se;
                            }
                            if !hp.is_empty() {
                                state.store.settings.homepage = hp;
                            }
                            state.store.settings.auto_sleep_minutes = sl;
                            state.store.settings.cookie_auto_reject = car;
                            state.store.settings.fingerprint_guard = fpg;
                            state.store.save_settings();
                            #[cfg(feature_webview2)]
                            {
                                let car_js = build_cookie_auto_reject_js(car);
                                for wvt in state.wv_tabs.values() {
                                    wvt.exec_script(car_js);
                                }
                            }
                            state.close_modal();
                            state.set_status_notice("Settings saved");
                        }
                        Some(ModalKind::Snapshots) => {
                            let name = get_window_text(state.modal_search).trim().to_owned();
                            let tabs = state.collect_session_tabs();
                            if state.store.save_snapshot(&name, &tabs) {
                                let empty = to_wide_nul("");
                                SetWindowTextW(state.modal_search, empty.as_ptr());
                                state.populate_modal_snapshots();
                                state.set_status_notice(&format!("Snapshot saved: {name}"));
                            } else {
                                state.set_status_notice("Enter a snapshot name");
                            }
                        }
                        Some(ModalKind::DomainNotes) => {
                            if let Some(u) = state.strip().active_tab().map(|t| t.url.clone()) {
                                let note = get_window_text(state.modal_s1);
                                if state.store.set_domain_note(&u, &note) {
                                    state.set_status_notice("Domain note saved");
                                }
                            }
                            state.close_modal();
                        }
                        Some(ModalKind::ClearData) => {
                            let mut cleared = Vec::new();
                            let is_chk = |idx: usize| -> bool {
                                let h = state.modal_checks[idx];
                                !h.is_null()
                                    && SendMessageW(h, BM_GETCHECK, 0, 0) == BST_CHECKED as isize
                            };
                            if is_chk(0) {
                                state.store.clear_history();
                                cleared.push("History");
                            }
                            if is_chk(1) {
                                state.store.clear_downloads();
                                cleared.push("Downloads");
                            }
                            if is_chk(2) {
                                state.store.clear_zooms();
                                cleared.push("Zooms");
                            }
                            if is_chk(3) {
                                state.store.clear_force_dark();
                                cleared.push("Force Dark");
                            }
                            if is_chk(4) {
                                state.store.clear_permissions();
                                cleared.push("Permissions");
                            }
                            if is_chk(5) {
                                state.store.clear_domain_notes();
                                cleared.push("Notes");
                            }
                            let msg = if cleared.is_empty() {
                                "Select at least one item to purge.".to_owned()
                            } else {
                                format!("Purged: {}", cleared.join(", "))
                            };
                            if !state.modal_status.is_null() {
                                let wm = to_wide_nul(&msg);
                                SetWindowTextW(state.modal_status, wm.as_ptr());
                            }
                            if !cleared.is_empty() {
                                state.set_status_notice(&msg);
                            }
                        }
                        _ => {}
                    }
                    return 0;
                }
                if id == MID_CLOSE && code == BN_CLICKED {
                    state.close_modal();
                    return 0;
                }
            }
            _ => {}
        }
    }
    DefWindowProcW(hwnd, msg, w_param, l_param)
}

unsafe fn draw_focus_outline(hdc: *mut c_void, rc: Rect, brush: *mut c_void, thickness: i32) {
    let t = thickness.max(1);
    let top_l = Rect { left: rc.left, top: rc.top, right: rc.right, bottom: rc.top + t };
    let bot_l = Rect { left: rc.left, top: rc.bottom - t, right: rc.right, bottom: rc.bottom };
    let lft_l = Rect { left: rc.left, top: rc.top, right: rc.left + t, bottom: rc.bottom };
    let rgt_l = Rect { left: rc.right - t, top: rc.top, right: rc.right, bottom: rc.bottom };
    FillRect(hdc, &top_l, brush);
    FillRect(hdc, &bot_l, brush);
    FillRect(hdc, &lft_l, brush);
    FillRect(hdc, &rgt_l, brush);
}

/// Paints a translucent rounded drag-ghost pill over the tab strip with strict GDI cleanup.
unsafe fn paint_drag_ghost(
    mem_dc: *mut c_void,
    ref_hdc: *mut c_void,
    ghost_rc: Rect,
    label: &str,
    theme: ThemePalette,
    detaching: bool,
    font: *mut c_void,
) {
    let gw = (ghost_rc.right - ghost_rc.left).max(1);
    let gh = (ghost_rc.bottom - ghost_rc.top).max(1);
    let fill_col = if detaching {
        blend_colorref(theme.bg, theme.accent, 110)
    } else {
        blend_colorref(theme.bg, theme.tab_active, 210)
    };
    let border_col = if detaching {
        theme.accent
    } else {
        theme.loading_bar
    };

    let draw_pill = |target_dc: *mut c_void, rc: Rect| {
        let gbr = CreateSolidBrush(fill_col);
        let gpen = CreatePen(PS_SOLID, if theme.high_contrast { 2 } else { 1 }, border_col);
        let old_br = SelectObject(target_dc, gbr);
        let old_pen = SelectObject(target_dc, gpen);
        RoundRect(target_dc, rc.left, rc.top, rc.right, rc.bottom, 8, 8);
        SelectObject(target_dc, old_br);
        SelectObject(target_dc, old_pen);
        DeleteObject(gbr);
        DeleteObject(gpen);
        let old_f = if !font.is_null() {
            SelectObject(target_dc, font)
        } else {
            ptr::null_mut()
        };
        SetBkMode(target_dc, TRANSPARENT);
        let txt_rc = Rect {
            left: rc.left + 8,
            top: rc.top,
            right: (rc.right - 8).max(rc.left + 9),
            bottom: rc.bottom,
        };
        draw_wide_text(
            target_dc,
            label,
            txt_rc,
            theme.text_primary,
            DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS,
        );
        if !old_f.is_null() {
            SelectObject(target_dc, old_f);
        }
    };

    let mut blended = false;
    let msimg_name = to_wide_nul("msimg32.dll");
    let msimg = LoadLibraryW(msimg_name.as_ptr());
    if !msimg.is_null() {
        let sym = GetProcAddress(msimg, c"AlphaBlend".as_ptr());
        if !sym.is_null() {
            type AlphaBlendFn = unsafe extern "system" fn(
                *mut c_void,
                i32,
                i32,
                i32,
                i32,
                *mut c_void,
                i32,
                i32,
                i32,
                i32,
                u32,
            ) -> i32;
            let alpha_blend: AlphaBlendFn = std::mem::transmute(sym);
            let ghost_dc = CreateCompatibleDC(ref_hdc);
            if !ghost_dc.is_null() {
                let ghost_bmp = CreateCompatibleBitmap(ref_hdc, gw, gh);
                if !ghost_bmp.is_null() {
                    let old_bmp = SelectObject(ghost_dc, ghost_bmp);
                    let local_rc = Rect {
                        left: 0,
                        top: 0,
                        right: gw,
                        bottom: gh,
                    };
                    let bg_br = CreateSolidBrush(theme.bg);
                    FillRect(ghost_dc, &local_rc, bg_br);
                    DeleteObject(bg_br);
                    draw_pill(ghost_dc, local_rc);
                    let bf = BlendFunction {
                        blend_op: AC_SRC_OVER,
                        blend_flags: 0,
                        source_constant_alpha: 192,
                        alpha_format: 0,
                    };
                    let bf_packed = u32::from_le_bytes([
                        bf.blend_op,
                        bf.blend_flags,
                        bf.source_constant_alpha,
                        bf.alpha_format,
                    ]);
                    blended = alpha_blend(
                        mem_dc,
                        ghost_rc.left,
                        ghost_rc.top,
                        gw,
                        gh,
                        ghost_dc,
                        0,
                        0,
                        gw,
                        gh,
                        bf_packed,
                    ) != 0;
                    SelectObject(ghost_dc, old_bmp);
                    DeleteObject(ghost_bmp);
                }
                DeleteDC(ghost_dc);
            }
        }
        FreeLibrary(msimg);
    }
    if !blended {
        draw_pill(mem_dc, ghost_rc);
    }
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
    let m = state.metrics;
    let theme = state.theme;
    let chrome_h = state.chrome_h();
    let tab_h = m.tab_bar_h;
    let nav_h = m.nav_bar_h;
    let bm_h = m.bm_bar_h;
    let find_h = m.find_bar_h;
    let status_bar_h = m.status_bar_h;
    let rtl = state.rtl_ui();

    let br_bg = CreateSolidBrush(theme.bg);
    let br_nav = CreateSolidBrush(theme.nav_bg);
    let br_tab = CreateSolidBrush(theme.tab_bg);
    let br_hover = CreateSolidBrush(theme.tab_hover);
    let br_active = CreateSolidBrush(theme.tab_active);
    let br_accent = CreateSolidBrush(if theme.high_contrast {
        theme.accent
    } else {
        state.ws_accent()
    });
    let br_cyan = CreateSolidBrush(theme.loading_bar);
    let br_border = CreateSolidBrush(theme.border);
    let br_focus = CreateSolidBrush(theme.focus_ring);
    let db_plan = resolve_double_buffer_plan(cw, ch, &state.store.settings.compositor, state.d2d_available);
    let db_guard = DoubleBufferGuard::new(hdc, db_plan.width, db_plan.height, db_plan.use_dib);
    let mem_dc = db_guard.as_ref().map_or(hdc, DoubleBufferGuard::hdc);
    let old_font = if !state.ui_font.is_null() {
        SelectObject(mem_dc, state.ui_font)
    } else {
        ptr::null_mut()
    };

    if chrome_h > 0 {
    // 1. Tab bar
    let bar_rc = Rect {
        left: 0,
        top: 0,
        right: cw,
        bottom: tab_h,
    };
    FillRect(mem_dc, &bar_rc, br_bg);
    SetBkMode(mem_dc, TRANSPARENT);

    let ws_top = scale_px(6, state.dpi_scale);
    for (wi, (_wid, glyph, col)) in WORKSPACES.iter().enumerate() {
        let px0 = scale_px(6, state.dpi_scale) + (wi as i32) * m.ws_pill_step;
        let prc = mirror_rect(
            Rect {
                left: px0,
                top: ws_top,
                right: px0 + m.ws_pill_w,
                bottom: tab_h - scale_px(4, state.dpi_scale),
            },
            cw,
            rtl,
        );
        FillRect(mem_dc, &prc, if wi == state.ws_idx { br_active } else { br_tab });
        if theme.high_contrast {
            draw_focus_outline(mem_dc, prc, br_border, 1);
        }
        if wi == state.ws_idx {
            let bar_col = if theme.high_contrast { theme.accent } else { *col };
            let line_br = CreateSolidBrush(bar_col);
            let lrc = mirror_rect(
                Rect {
                    left: px0,
                    top: tab_h - scale_px(6, state.dpi_scale),
                    right: px0 + m.ws_pill_w,
                    bottom: tab_h - scale_px(4, state.dpi_scale),
                },
                cw,
                rtl,
            );
            FillRect(mem_dc, &lrc, line_br);
            DeleteObject(line_br);
        }
        draw_wide_text(
            mem_dc,
            glyph,
            prc,
            if wi == state.ws_idx {
                if theme.high_contrast {
                    theme.accent
                } else {
                    *col
                }
            } else {
                theme.text_muted
            },
            DT_CENTER | DT_VCENTER | DT_SINGLELINE,
        );
    }

    let avail_w = state.tab_bar_avail_w();
    let accent_col = if theme.high_contrast {
        theme.accent
    } else {
        state.ws_accent()
    };
    let (widths, _overflow) = state.strip_mut().compute_widths(avail_w);
    let active_idx = state.strip().active_idx();
    let can_close = state.strip().tabs().len() > 1;
    let mut x = m.ws_pills_w + scale_px(8, state.dpi_scale) - state.strip().scroll_x;
    let mut drop_x: Option<i32> = None;
    let mut drag_ghost_info: Option<(i32, String)> = None;
    let pill_sz = scale_px(14, state.dpi_scale);

    for (idx, (tab, w)) in state.strip().tabs().iter().zip(widths.iter()).enumerate() {
        let is_cur = idx == active_idx;
        let is_split = state.split_tab_id == Some(tab.id);
        let is_hov = state.hover_tab == Some(idx);
        let tab_rc = mirror_rect(
            Rect {
                left: x,
                top: ws_top,
                right: x + *w,
                bottom: tab_h - 2,
            },
            cw,
            rtl,
        );
        if state.dragging && state.drag_src == Some(idx) {
            drag_ghost_info = Some((*w, tab.title.clone()));
        }
        FillRect(
            mem_dc,
            &tab_rc,
            if is_cur {
                br_active
            } else if is_hov {
                br_hover
            } else {
                br_tab
            },
        );
        if theme.high_contrast {
            draw_focus_outline(mem_dc, tab_rc, if is_cur { br_focus } else { br_border }, 1);
        }
        if let Some((_gname, gcol)) = group_color(tab.group_id) {
            let gbr = CreateSolidBrush(gcol);
            let grc = Rect {
                left: tab_rc.left,
                top: ws_top,
                right: tab_rc.right,
                bottom: ws_top + scale_px(3, state.dpi_scale),
            };
            FillRect(mem_dc, &grc, gbr);
            DeleteObject(gbr);
        } else if tab.loading {
            let acc_rc = Rect {
                left: tab_rc.left,
                top: ws_top,
                right: tab_rc.right,
                bottom: ws_top + 2,
            };
            FillRect(mem_dc, &acc_rc, br_cyan);
        } else if is_cur || is_split {
            let acc_rc = Rect {
                left: tab_rc.left,
                top: ws_top,
                right: tab_rc.right,
                bottom: ws_top + 2,
            };
            FillRect(mem_dc, &acc_rc, br_accent);
        }
        if state.dragging && state.drag_dst == Some(idx) {
            drop_x = Some(if rtl { tab_rc.right - 1 } else { tab_rc.left - 2 });
        }
        let fg = if tab.sleeping {
            theme.text_disabled
        } else if tab.in_private {
            theme.private_fg
        } else if is_cur {
            accent_col
        } else {
            theme.text_muted
        };
        let pill_py = ws_top + ((tab_h - ws_top - 2) - pill_sz).max(0) / 2;
        let pill_col = favicon_pill_color(&tab.url, &tab.title, &tab.favicon_uri);
        let pill_border = if !tab.favicon_uri.is_empty() {
            theme.text_primary
        } else {
            pill_col
        };
        let draw_favicon_pill = |hdc_t: *mut c_void, px: i32| {
            let pill_br = CreateSolidBrush(pill_col);
            let pill_pen = CreatePen(PS_SOLID, 1, pill_border);
            let old_br = SelectObject(hdc_t, pill_br);
            let old_pen = SelectObject(hdc_t, pill_pen);
            RoundRect(hdc_t, px, pill_py, px + pill_sz, pill_py + pill_sz, 5, 5);
            SelectObject(hdc_t, old_br);
            SelectObject(hdc_t, old_pen);
            DeleteObject(pill_br);
            DeleteObject(pill_pen);
            let mono = favicon_monogram(&tab.title, &tab.url);
            let mut mbuf = [0_u8; 4];
            let mstr = mono.encode_utf8(&mut mbuf);
            let prc = Rect {
                left: px,
                top: pill_py,
                right: px + pill_sz,
                bottom: pill_py + pill_sz,
            };
            draw_wide_text(
                hdc_t,
                mstr,
                prc,
                rgb(10, 12, 18),
                DT_CENTER | DT_VCENTER | DT_SINGLELINE,
            );
        };
        if tab.pinned {
            if tab.in_private || tab.is_playing_audio || tab.muted {
                let pl = if tab.in_private {
                    "P"
                } else if tab.is_playing_audio {
                    "♪"
                } else {
                    "M"
                };
                draw_wide_text(mem_dc, pl, tab_rc, fg, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            } else {
                draw_favicon_pill(mem_dc, tab_rc.left + (*w - pill_sz) / 2);
            }
        } else {
            let text_left_ltr = if *w >= scale_px(64, state.dpi_scale) {
                let pad_l = scale_px(8, state.dpi_scale);
                let (pl, _) = mirror_x_rect(x + pad_l, x + pad_l + pill_sz, cw, rtl);
                draw_favicon_pill(mem_dc, pl);
                x + pad_l + pill_sz + scale_px(4, state.dpi_scale)
            } else {
                x + scale_px(10, state.dpi_scale)
            };
            let mut prefix = String::new();
            if tab.in_private {
                prefix.push_str("[P] ");
            }
            if tab.sleeping {
                prefix.push_str("[z] ");
            }
            if tab.is_playing_audio {
                prefix.push_str("[♪] ");
            } else if tab.muted {
                prefix.push_str("[M] ");
            }
            let label = format!("{prefix}{}", tab.title);
            let right_pad = if can_close { m.tab_close_w + 2 } else { 8 };
            let tr = mirror_rect(
                Rect {
                    left: text_left_ltr,
                    top: ws_top,
                    right: (x + *w - right_pad).max(text_left_ltr + 2),
                    bottom: tab_h - 2,
                },
                cw,
                rtl,
            );
            draw_wide_text(
                mem_dc,
                &label,
                tr,
                fg,
                DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS,
            );
            if can_close {
                let xr = mirror_rect(
                    Rect {
                        left: x + *w - m.tab_close_w,
                        top: ws_top,
                        right: x + *w - 2,
                        bottom: tab_h - 2,
                    },
                    cw,
                    rtl,
                );
                draw_wide_text(
                    mem_dc,
                    "×",
                    xr,
                    theme.text_muted,
                    DT_CENTER | DT_VCENTER | DT_SINGLELINE,
                );
            }
        }
        x += *w + state.strip().gap;
    }

    if let Some(dx) = drop_x {
        let ind = Rect {
            left: dx,
            top: scale_px(4, state.dpi_scale),
            right: dx + 3,
            bottom: tab_h - 2,
        };
        FillRect(mem_dc, &ind, br_accent);
    }

    let plus_x = x
        .min(cw - state.strip().new_tab_w - 6)
        .max(m.ws_pills_w + scale_px(8, state.dpi_scale));
    let plus_rc = mirror_rect(
        Rect {
            left: plus_x,
            top: ws_top,
            right: plus_x + state.strip().new_tab_w,
            bottom: tab_h - 2,
        },
        cw,
        rtl,
    );
    FillRect(mem_dc, &plus_rc, br_tab);
    if theme.high_contrast {
        draw_focus_outline(mem_dc, plus_rc, br_border, 1);
    }
    draw_wide_text(
        mem_dc,
        "+",
        plus_rc,
        accent_col,
        DT_CENTER | DT_VCENTER | DT_SINGLELINE,
    );

    if let Some((ghost_w, title)) = drag_ghost_info {
        let detaching = should_detach_on_drag(state.drag_cur_y, tab_h, state.dpi_scale);
        let ghost_label = if detaching {
            format!("↗ Detach: {title}")
        } else {
            title
        };
        let ghost_rc = compute_drag_ghost_rect(
            state.drag_cur_x,
            state.drag_cur_y,
            ghost_w,
            tab_h,
            m.ws_pills_w,
            cw,
        );
        paint_drag_ghost(
            mem_dc,
            hdc,
            ghost_rc,
            &ghost_label,
            theme,
            detaching,
            state.ui_font,
        );
    }

    // Accessible focus ring on TabStrip
    if state.focus_zone == FocusZone::TabStrip {
        let tab_focus_rc = mirror_rect(
            Rect {
                left: m.ws_pills_w + 2,
                top: 2,
                right: cw - 2,
                bottom: tab_h,
            },
            cw,
            rtl,
        );
        draw_focus_outline(mem_dc, tab_focus_rc, br_focus, 2);
    }

    // 2. Nav bar (fully DPI-scaled via ChromeMetrics)
    let nav_rc = Rect {
        left: 0,
        top: tab_h,
        right: cw,
        bottom: tab_h + nav_h,
    };
    FillRect(mem_dc, &nav_rc, br_nav);
    let (can_back, can_fwd) = state
        .strip()
        .active_tab()
        .map(|t| (t.can_go_back, t.can_go_forward))
        .unwrap_or((false, false));
    let nav_defs = [
        (0, "←", can_back, FocusZone::NavBack),
        (1, "→", can_fwd, FocusZone::NavForward),
        (2, "↻", true, FocusZone::NavReload),
    ];
    for (idx, glyph, enabled, zone) in nav_defs {
        let rc = state.nav_btn_rect(idx);
        FillRect(mem_dc, &rc, br_tab);
        if theme.high_contrast {
            draw_focus_outline(mem_dc, rc, br_border, 1);
        }
        if state.focus_zone == zone {
            let f_rc = Rect {
                left: rc.left - 2,
                top: rc.top - 2,
                right: rc.right + 2,
                bottom: rc.bottom + 2,
            };
            draw_focus_outline(mem_dc, f_rc, br_focus, 2);
        }
        draw_wide_text(
            mem_dc,
            glyph,
            rc,
            if enabled {
                theme.text_primary
            } else {
                theme.text_disabled
            },
            DT_CENTER | DT_VCENTER | DT_SINGLELINE,
        );
    }

    // Accessible focus ring around Omnibox
    if state.focus_zone == FocusZone::Omnibox || GetFocus() == state.url_edit {
        let (ox, oy, ow, oh) = state.url_bar_rect();
        let ring = Rect {
            left: ox - 2,
            top: oy - 2,
            right: ox + ow + 2,
            bottom: oy + oh + 2,
        };
        draw_focus_outline(mem_dc, ring, br_focus, 2);
    }

    let is_bm = state
        .strip()
        .active_tab()
        .is_some_and(|t| state.store.is_bookmarked(state.ws_id(), &t.url));
    let star_rc = state.star_btn_rect();
    FillRect(mem_dc, &star_rc, br_tab);
    if theme.high_contrast {
        draw_focus_outline(mem_dc, star_rc, br_border, 1);
    }
    if state.focus_zone == FocusZone::StarButton {
        let f_rc = Rect {
            left: star_rc.left - 2,
            top: star_rc.top - 2,
            right: star_rc.right + 2,
            bottom: star_rc.bottom + 2,
        };
        draw_focus_outline(mem_dc, f_rc, br_focus, 2);
    }
    draw_wide_text(
        mem_dc,
        if is_bm { "★" } else { "☆" },
        star_rc,
        if is_bm { accent_col } else { theme.text_muted },
        DT_CENTER | DT_VCENTER | DT_SINGLELINE,
    );

    let shield_paused = state
        .strip()
        .active_tab()
        .is_some_and(|t| state.store.is_adblock_paused(&t.url));
    let shield_rc = state.shield_btn_rect();
    FillRect(mem_dc, &shield_rc, br_tab);
    if theme.high_contrast {
        draw_focus_outline(mem_dc, shield_rc, br_border, 1);
    }
    if state.focus_zone == FocusZone::ShieldButton {
        let f_rc = Rect {
            left: shield_rc.left - 2,
            top: shield_rc.top - 2,
            right: shield_rc.right + 2,
            bottom: shield_rc.bottom + 2,
        };
        draw_focus_outline(mem_dc, f_rc, br_focus, 2);
    }
    draw_wide_text(
        mem_dc,
        &if shield_paused {
            format!("PAUSED {}", state.blocked_count)
        } else {
            format!("SHIELD {}", state.blocked_count)
        },
        shield_rc,
        if shield_paused {
            theme.shield_paused
        } else {
            theme.shield_ok
        },
        DT_CENTER | DT_VCENTER | DT_SINGLELINE,
    );

    // 3. Bookmarks bar
    let mut y_cur = tab_h + nav_h;
    if state.show_bookmarks {
        let bm_rc = Rect {
            left: 0,
            top: y_cur,
            right: cw,
            bottom: y_cur + bm_h,
        };
        FillRect(mem_dc, &bm_rc, br_bg);
        let mut bx = m.pad_x;
        let bm_gap = scale_px(6, state.dpi_scale);
        let bm_pad_v = scale_px(3, state.dpi_scale);
        if let Some(list) = state.store.bookmarks.get(state.ws_id()) {
            for bm in list.iter().take(12) {
                let bw = scale_px(
                    ((bm.title.chars().count() as i32) * 7 + 22).clamp(64, 150),
                    state.dpi_scale,
                );
                if bx + bw > cw - m.pad_x {
                    break;
                }
                let rc = mirror_rect(
                    Rect {
                        left: bx,
                        top: y_cur + bm_pad_v,
                        right: bx + bw,
                        bottom: y_cur + bm_h - bm_pad_v,
                    },
                    cw,
                    rtl,
                );
                FillRect(mem_dc, &rc, br_tab);
                if theme.high_contrast {
                    draw_focus_outline(mem_dc, rc, br_border, 1);
                }
                draw_wide_text(
                    mem_dc,
                    &bm.title,
                    rc,
                    accent_col,
                    DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS,
                );
                bx += bw + bm_gap;
            }
        }
        y_cur += bm_h;
    }

    // 4. Find bar
    if state.show_find {
        let f_rc = Rect {
            left: 0,
            top: y_cur,
            right: cw,
            bottom: y_cur + find_h,
        };
        FillRect(mem_dc, &f_rc, br_nav);
        let lbl_rc = mirror_rect(
            Rect {
                left: m.pad_x,
                top: y_cur,
                right: m.pad_x + m.find_lbl_w,
                bottom: y_cur + find_h,
            },
            cw,
            rtl,
        );
        draw_wide_text(
            mem_dc,
            "Find:",
            lbl_rc,
            theme.text_muted,
            DT_LEFT | DT_VCENTER | DT_SINGLELINE,
        );
        let fv = scale_px(4, state.dpi_scale);
        let cls_r = cw - m.pad_x;
        let cls_rc = mirror_rect(
            Rect {
                left: cls_r - m.find_btn_w,
                top: y_cur + fv,
                right: cls_r,
                bottom: y_cur + find_h - fv,
            },
            cw,
            rtl,
        );
        let next_r = cls_r - m.find_btn_w - m.nav_btn_gap;
        let next_rc = mirror_rect(
            Rect {
                left: next_r - m.find_btn_w,
                top: y_cur + fv,
                right: next_r,
                bottom: y_cur + find_h - fv,
            },
            cw,
            rtl,
        );
        let prev_r = next_r - m.find_btn_w - m.nav_btn_gap;
        let prev_rc = mirror_rect(
            Rect {
                left: prev_r - m.find_btn_w,
                top: y_cur + fv,
                right: prev_r,
                bottom: y_cur + find_h - fv,
            },
            cw,
            rtl,
        );
        FillRect(mem_dc, &prev_rc, br_tab);
        FillRect(mem_dc, &next_rc, br_tab);
        FillRect(mem_dc, &cls_rc, br_tab);
        draw_wide_text(mem_dc, "↑", prev_rc, theme.text_primary, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        draw_wide_text(mem_dc, "↓", next_rc, theme.text_primary, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        draw_wide_text(mem_dc, "×", cls_rc, accent_col, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
    }

    let sep_rc = Rect {
        left: 0,
        top: chrome_h - 1,
        right: cw,
        bottom: chrome_h,
    };
    FillRect(mem_dc, &sep_rc, br_border);
    } // if chrome_h > 0

    // 5. Split-View Obsidian/Brass divider
    let status_h = state.status_h();
    let split_div_x = if state.active_split_pair().is_some() {
        let lw = state.split_left_w();
        let div_rc = Rect {
            left: lw,
            top: chrome_h,
            right: lw + m.split_div_w,
            bottom: (ch - status_h).max(chrome_h),
        };
        FillRect(mem_dc, &div_rc, br_border);
        let center_rc = Rect {
            left: lw + 1,
            top: chrome_h + 24,
            right: lw + m.split_div_w - 1,
            bottom: (ch - status_h - 24).max(chrome_h + 24),
        };
        FillRect(mem_dc, &center_rc, br_accent);
        Some(lw)
    } else {
        None
    };

    // 6. XL-Engine P2 fallback viewport when WebView2 controller isn't attached yet
    #[cfg(feature_webview2)]
    let has_active_wv = state
        .strip()
        .active_tab()
        .is_some_and(|t| state.wv_tabs.contains_key(&t.id));
    #[cfg(not(feature_webview2))]
    let has_active_wv = false;

    if !has_active_wv && ch > chrome_h + status_h {
        state.render_fallback_viewport();
        let vh = ch - chrome_h - status_h;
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
            mem_dc,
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

    // 7. Compact Obsidian hover URL / notice status bar at bottom-left
    let status_top_opt = if let Some(stxt) = state.current_status_text() {
        let s_top = (ch - status_bar_h).max(chrome_h);
        let bg_rc = Rect {
            left: 0,
            top: s_top,
            right: cw,
            bottom: ch,
        };
        FillRect(mem_dc, &bg_rc, br_bg);
        let pill_w = ((stxt.chars().count() as i32) * 7 + 20).clamp(120, cw - 8);
        let pill_rc = Rect {
            left: 4,
            top: s_top + 1,
            right: pill_w,
            bottom: ch - 1,
        };
        FillRect(mem_dc, &pill_rc, br_nav);
        let txt_rc = Rect {
            left: 10,
            top: s_top + 1,
            right: pill_w - 6,
            bottom: ch - 1,
        };
        SetBkMode(mem_dc, TRANSPARENT);
        draw_wide_text(
            mem_dc,
            stxt,
            txt_rc,
            theme.status_fg,
            DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS,
        );
        Some(s_top)
    } else {
        None
    };

    if db_guard.is_some() {
        if !has_active_wv {
            // Single atomic full-client DIB/bitmap flip (zero flicker).
            BitBlt(hdc, 0, 0, cw, ch, mem_dc, 0, 0, SRCCOPY);
        } else {
            // Preserve native child WebView2 surfaces by flipping only shell regions.
            if chrome_h > 0 {
                BitBlt(hdc, 0, 0, cw, chrome_h, mem_dc, 0, 0, SRCCOPY);
            }
            if let Some(lw) = split_div_x {
                let div_h = (ch - status_h - chrome_h).max(0);
                if div_h > 0 {
                    BitBlt(hdc, lw, chrome_h, m.split_div_w, div_h, mem_dc, lw, chrome_h, SRCCOPY);
                }
            }
            if let Some(s_top) = status_top_opt {
                let s_h = (ch - s_top).max(0);
                if s_h > 0 {
                    BitBlt(hdc, 0, s_top, cw, s_h, mem_dc, 0, s_top, SRCCOPY);
                }
            }
        }
    }

    if !old_font.is_null() {
        SelectObject(mem_dc, old_font);
    }
    drop(db_guard);

    DeleteObject(br_bg);
    DeleteObject(br_nav);
    DeleteObject(br_tab);
    DeleteObject(br_hover);
    DeleteObject(br_active);
    DeleteObject(br_accent);
    DeleteObject(br_cyan);
    DeleteObject(br_border);
    DeleteObject(br_focus);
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
        WM_IPC_CMD => {
            state.handle_ipc_requests();
            0
        }
        WM_DPICHANGED => {
            let dpi_y = ((w_param >> 16) & 0xFFFF) as u16;
            if l_param != 0 {
                let sug = &*(l_param as *const Rect);
                SetWindowPos(
                    hwnd,
                    ptr::null_mut(),
                    sug.left,
                    sug.top,
                    (sug.right - sug.left).max(1),
                    (sug.bottom - sug.top).max(1),
                    SWP_NOZORDER | SWP_NOACTIVATE,
                );
            }
            let mut rc = Rect::default();
            GetClientRect(hwnd, &mut rc);
            state.width = (rc.right - rc.left).max(1);
            state.height = (rc.bottom - rc.top).max(1);
            state.apply_dpi(dpi_y);
            0
        }
        WM_SYSCOLORCHANGE | WM_SETTINGCHANGE => {
            state.refresh_theme();
            0
        }
        WM_TIMER if w_param == TIMER_IDLE_ID => {
            state.run_idle_sleep_tick();
            0
        }
        WM_TIMER if w_param == TIMER_GAMEPAD_ID => {
            state.poll_gamepad();
            0
        }
        WM_GESTURE => {
            #[cfg(windows)]
            if let Some((dw_id, dw_flags, pt_x, pt_y, args)) = decode_wm_gesture(l_param) {
                if let Some(act) = state.gesture.process(dw_id, dw_flags, pt_x, pt_y, args) {
                    match act {
                        GestureAction::Back => state.go_back_active(),
                        GestureAction::Forward => state.go_forward_active(),
                        GestureAction::ZoomDelta(delta) => state.adjust_zoom(delta, false),
                    }
                    return 0;
                }
            }
            DefWindowProcW(hwnd, msg, w_param, l_param)
        }
        WM_TIMER if w_param == TIMER_DRAG_SCROLL_ID => {
            if state.dragging {
                let avail = state.tab_bar_avail_w();
                let sx = tab_strip_x_rtl(
                    state.drag_cur_x,
                    state.metrics.ws_pills_w,
                    state.width,
                    state.rtl_ui(),
                );
                let edge = scale_px(DRAG_SCROLL_EDGE_PX, state.dpi_scale);
                let step = scale_px(DRAG_SCROLL_STEP_PX, state.dpi_scale);
                let delta = drag_auto_scroll_delta(sx, avail, edge, step);
                if delta != 0 && state.strip_mut().scroll_by(delta, avail) {
                    invalidate_tab_bar(hwnd, state.width);
                }
            } else {
                KillTimer(hwnd, TIMER_DRAG_SCROLL_ID);
                state.drag_scroll_timer = false;
            }
            0
        }
        WM_CTLCOLOREDIT | WM_CTLCOLORLISTBOX => {
            let hdc = w_param as *mut c_void;
            SetTextColor(hdc, state.theme.text_primary);
            SetBkColor(hdc, state.theme.edit_bg);
            state.edit_bg_brush as isize
        }
        WM_COMMAND => {
            let code = (w_param >> 16) & 0xFFFF;
            let ctrl_hwnd = l_param as *mut c_void;
            if code == EN_CHANGE
                && !state.pal_edit.is_null()
                && ctrl_hwnd == state.pal_edit
                && state.show_palette
            {
                let q = get_window_text(state.pal_edit);
                state.refresh_palette(&q);
            } else if code == EN_CHANGE
                && !state.url_edit.is_null()
                && ctrl_hwnd == state.url_edit
                && !state.suppress_omni_change
                && GetFocus() == state.url_edit
            {
                let q = get_window_text(state.url_edit);
                state.refresh_omni(&q);
            }
            0
        }
        WM_SIZE => {
            let mut rc = Rect::default();
            GetClientRect(hwnd, &mut rc);
            state.width = (rc.right - rc.left).max(1);
            state.height = (rc.bottom - rc.top).max(1);
            state.layout_children();
            invalidate_all(hwnd, state.width, state.height);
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
            state.drag_cur_x = x;
            state.drag_cur_y = y;
            let pills_w = state.metrics.ws_pills_w;
            let avail = state.tab_bar_avail_w();
            let th = state.tab_bar_h();
            let rtl = state.rtl_ui();
            let in_strip = if rtl { x < state.width - pills_w } else { x >= pills_w };
            let sx = tab_strip_x_rtl(x, pills_w, state.width, rtl);
            let new_hov = if !state.chrome_hidden() && in_strip {
                match state
                    .strip_mut()
                    .hit_test(sx, y.clamp(0, (th - 1).max(0)), avail, th)
                {
                    TabHit::Select(i) | TabHit::Close(i) => Some(i),
                    _ => None,
                }
            } else {
                None
            };
            if state.drag_src.is_some()
                && ((x - state.drag_start_x).abs() > 6 || should_detach_on_drag(y, th, state.dpi_scale))
            {
                state.dragging = true;
                state.drag_dst = new_hov;
                let edge = scale_px(DRAG_SCROLL_EDGE_PX, state.dpi_scale);
                let step = scale_px(DRAG_SCROLL_STEP_PX, state.dpi_scale);
                let delta = drag_auto_scroll_delta(sx, avail, edge, step);
                if delta != 0 {
                    let _ = state.strip_mut().scroll_by(delta, avail);
                    if !state.drag_scroll_timer {
                        SetTimer(hwnd, TIMER_DRAG_SCROLL_ID, TIMER_DRAG_SCROLL_MS, None);
                        state.drag_scroll_timer = true;
                    }
                } else if state.drag_scroll_timer {
                    KillTimer(hwnd, TIMER_DRAG_SCROLL_ID);
                    state.drag_scroll_timer = false;
                }
                invalidate_tab_bar(hwnd, state.width);
            } else if new_hov != state.hover_tab {
                state.hover_tab = new_hov;
                invalidate_tab_bar(hwnd, state.width);
            }
            0
        }
        WM_CAPTURECHANGED => {
            if state.dragging || state.drag_src.is_some() {
                state.end_tab_drag(hwnd);
                invalidate_tab_bar(hwnd, state.width);
            }
            0
        }
        WM_MOUSELEAVE => {
            state.tracking_leave = false;
            state.hover_tab = None;
            if !state.dragging {
                state.end_tab_drag(hwnd);
            }
            state.strip_mut().unlock_width();
            invalidate_tab_bar(hwnd, state.width);
            0
        }
        WM_LBUTTONDOWN => {
            if state.chrome_hidden() {
                return 0;
            }
            let (x, y) = lparam_xy(l_param);
            let th = state.tab_bar_h();
            let pills_w = state.metrics.ws_pills_w;
            let rtl = state.rtl_ui();
            let in_strip = if rtl { x < state.width - pills_w } else { x >= pills_w };
            if y < th && in_strip {
                let avail = state.tab_bar_avail_w();
                let sx = tab_strip_x_rtl(x, pills_w, state.width, rtl);
                if let TabHit::Select(i) = state.strip_mut().hit_test(sx, y, avail, th) {
                    state.drag_src = Some(i);
                    state.drag_dst = Some(i);
                    state.drag_start_x = x;
                    state.drag_cur_x = x;
                    state.drag_cur_y = y;
                    state.dragging = false;
                    SetCapture(hwnd);
                }
            }
            0
        }
        WM_LBUTTONUP => {
            let (x, y) = lparam_xy(l_param);
            let m = state.metrics;
            let th = m.tab_bar_h;
            let nh = m.nav_bar_h;
            let bh = m.bm_bar_h;
            let fh = m.find_bar_h;
            let rtl = state.rtl_ui();
            if state.drag_src.is_some() || state.dragging {
                ReleaseCapture();
            }
            if state.dragging {
                let src = state.drag_src;
                let dst = state.drag_dst;
                state.end_tab_drag(hwnd);
                if should_detach_on_drag(y, th, state.dpi_scale) {
                    if let Some(s) = src {
                        state.detach_tab(s);
                    }
                } else if let (Some(s), Some(d)) = (src, dst) {
                    state.strip_mut().reorder(s, d);
                }
                invalidate_tab_bar(hwnd, state.width);
                return 0;
            }
            state.end_tab_drag(hwnd);
            if state.chrome_hidden() {
                return 0;
            }

            let in_pills = if rtl {
                x >= state.width - m.ws_pills_w
            } else {
                x < m.ws_pills_w
            };
            if y < th && in_pills {
                let px = if rtl { state.width - 1 - x } else { x };
                let wi = ((px - scale_px(6, state.dpi_scale)) / m.ws_pill_step)
                    .clamp(0, (WORKSPACES.len() - 1) as i32) as usize;
                state.switch_workspace(wi);
                return 0;
            }
            if (th..th + nh).contains(&y) {
                let shield_rc = state.shield_btn_rect();
                if x >= shield_rc.left && x < shield_rc.right {
                    state.toggle_adblock_active();
                    return 0;
                }
                let star_rc = state.star_btn_rect();
                if x >= star_rc.left && x < star_rc.right {
                    if let Some(tab) = state.strip().active_tab() {
                        let (t, u) = (tab.title.clone(), tab.url.clone());
                        state.store.toggle_bookmark(state.ws_id(), &t, &u);
                        invalidate_chrome(hwnd, state.width, state.chrome_h());
                    }
                    return 0;
                }
                #[cfg(feature_webview2)]
                if let Some((aid, cb, cf)) = state
                    .strip()
                    .active_tab()
                    .map(|t| (t.id, t.can_go_back, t.can_go_forward))
                {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        let b0 = state.nav_btn_rect(0);
                        let b1 = state.nav_btn_rect(1);
                        let b2 = state.nav_btn_rect(2);
                        if x >= b0.left && x < b0.right && cb {
                            wvt.go_back();
                        } else if x >= b1.left && x < b1.right && cf {
                            wvt.go_forward();
                        } else if x >= b2.left && x < b2.right {
                            wvt.reload();
                        }
                    }
                }
                return 0;
            }
            let bm_top = th + nh;
            if state.show_bookmarks && (bm_top..bm_top + bh).contains(&y) {
                let mut bx = m.pad_x;
                let bm_gap = scale_px(6, state.dpi_scale);
                let clicked_url = state.store.bookmarks.get(state.ws_id()).and_then(|list| {
                    for bm in list.iter().take(12) {
                        let bw = scale_px(
                            ((bm.title.chars().count() as i32) * 7 + 22).clamp(64, 150),
                            state.dpi_scale,
                        );
                        let (bl, br) = mirror_x_rect(bx, bx + bw, state.width, rtl);
                        if x >= bl && x < br {
                            return Some(bm.url.clone());
                        }
                        bx += bw + bm_gap;
                    }
                    None
                });
                if let Some(u) = clicked_url {
                    state.navigate_active(&u);
                }
                return 0;
            }
            let fy = state.find_bar_y();
            if state.show_find && (fy..fy + fh).contains(&y) {
                let cls_r = state.width - m.pad_x;
                let (cls_l, cls_r2) = mirror_x_rect(cls_r - m.find_btn_w, cls_r, state.width, rtl);
                let next_r = cls_r - m.find_btn_w - m.nav_btn_gap;
                let (next_l, next_r2) =
                    mirror_x_rect(next_r - m.find_btn_w, next_r, state.width, rtl);
                let prev_r = next_r - m.find_btn_w - m.nav_btn_gap;
                let (prev_l, prev_r2) =
                    mirror_x_rect(prev_r - m.find_btn_w, prev_r, state.width, rtl);
                if x >= prev_l && x < prev_r2 {
                    state.run_find_direction(-1);
                } else if x >= next_l && x < next_r2 {
                    state.run_find_direction(1);
                } else if x >= cls_l && x < cls_r2 {
                    state.toggle_find(false);
                }
                return 0;
            }
            let avail = state.tab_bar_avail_w();
            let sx = tab_strip_x_rtl(x, m.ws_pills_w, state.width, rtl);
            match state.strip_mut().hit_test(sx, y, avail, th) {
                TabHit::Select(i) => state.select_tab_in_current_ws(i),
                TabHit::Close(i) => state.close_tab_and_webview(i, true),
                TabHit::NewTab => {
                    let hp = state.store.settings.homepage.clone();
                    state.open_new_tab(&hp, false, false);
                }
                TabHit::None => {}
            }
            0
        }
        WM_RBUTTONUP => {
            if state.chrome_hidden() {
                return 0;
            }
            let (x, y) = lparam_xy(l_param);
            let th = state.tab_bar_h();
            let pills_w = state.metrics.ws_pills_w;
            let rtl = state.rtl_ui();
            let in_strip = if rtl { x < state.width - pills_w } else { x >= pills_w };
            if y < th && in_strip {
                let avail = state.tab_bar_avail_w();
                let sx = tab_strip_x_rtl(x, pills_w, state.width, rtl);
                let hit = match state.strip_mut().hit_test(sx, y, avail, th) {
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
            if state.chrome_hidden() {
                return 0;
            }
            let (x, y) = lparam_xy(l_param);
            let avail = state.tab_bar_avail_w();
            let th = state.tab_bar_h();
            let pills_w = state.metrics.ws_pills_w;
            let rtl = state.rtl_ui();
            let in_strip = if rtl { x < state.width - pills_w } else { x >= pills_w };
            let idx = if in_strip {
                let sx = tab_strip_x_rtl(x, pills_w, state.width, rtl);
                match state.strip_mut().hit_test(sx, y, avail, th) {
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
            if state.chrome_hidden() {
                return 0;
            }
            let (x, y) = lparam_xy(l_param);
            let avail = state.tab_bar_avail_w();
            let th = state.tab_bar_h();
            let pills_w = state.metrics.ws_pills_w;
            let rtl = state.rtl_ui();
            let in_strip = if rtl { x < state.width - pills_w } else { x >= pills_w };
            let idx = if in_strip {
                let sx = tab_strip_x_rtl(x, pills_w, state.width, rtl);
                match state.strip_mut().hit_test(sx, y, avail, th) {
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
            if state.chrome_hidden() {
                return 0;
            }
            let delta = ((w_param >> 16) & 0xFFFF) as i16 as i32;
            state.strip_mut().scroll_x =
                (state.strip().scroll_x + if delta > 0 { -96 } else { 96 }).max(0);
            invalidate_tab_bar(hwnd, state.width);
            0
        }
        WM_XBUTTONDOWN => {
            if let Some(act) = map_xbutton(w_param) {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        match act {
                            AppAction::Back => wvt.go_back(),
                            AppAction::Forward => wvt.go_forward(),
                            _ => {}
                        }
                    }
                }
                let _ = act;
                return 1;
            }
            0
        }
        WM_APPCOMMAND => {
            if let Some(act) = map_appcommand(l_param) {
                match act {
                    AppAction::Home => {
                        let hp = state.store.settings.homepage.clone();
                        state.navigate_active(&hp);
                    }
                    _ => {
                        #[cfg(feature_webview2)]
                        if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                            if let Some(wvt) = state.wv_tabs.get(&aid) {
                                match act {
                                    AppAction::Back => wvt.go_back(),
                                    AppAction::Forward => wvt.go_forward(),
                                    AppAction::Refresh => wvt.reload(),
                                    AppAction::Stop => wvt.stop(),
                                    AppAction::Home => {}
                                }
                            }
                        }
                    }
                }
                return 1;
            }
            DefWindowProcW(hwnd, msg, w_param, l_param)
        }
        WM_SYSKEYDOWN => {
            let alt = (GetKeyState(VK_MENU) as u16 & 0x8000) != 0;
            if alt && w_param == VK_D {
                state.focus_omnibox();
                return 0;
            }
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
            let alt = (GetKeyState(VK_MENU) as u16 & 0x8000) != 0;
            if w_param == VK_F11 {
                state.toggle_fullscreen();
            } else if w_param == VK_F6 || (!ctrl && !alt && w_param == VK_TAB) {
                state.cycle_chrome_focus(shift);
            } else if !ctrl
                && !alt
                && (w_param == VK_RETURN || w_param == VK_SPACE)
                && matches!(
                    state.focus_zone,
                    FocusZone::NavBack
                        | FocusZone::NavForward
                        | FocusZone::NavReload
                        | FocusZone::StarButton
                        | FocusZone::ShieldButton
                )
            {
                state.activate_focused_zone();
            } else if state.focus_zone == FocusZone::TabStrip
                && !ctrl
                && !alt
                && (w_param == VK_LEFT || w_param == VK_RIGHT)
                && !state.strip().tabs().is_empty()
            {
                let len = state.strip().tabs().len();
                let next = if w_param == VK_LEFT {
                    (state.strip().active_idx() + len - 1) % len
                } else {
                    (state.strip().active_idx() + 1) % len
                };
                state.select_tab_in_current_ws(next);
            } else if w_param == VK_F12 {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        wvt.open_devtools();
                    }
                }
            } else if ctrl && shift && w_param == VK_DELETE {
                state.open_modal(ModalKind::ClearData);
            } else if ctrl && shift && w_param == VK_P {
                state.capture_active_screenshot();
            } else if ctrl && alt && w_param == VK_Z {
                state.toggle_zen_mode();
            } else if ctrl && shift && w_param == VK_A {
                state.toggle_topmost();
            } else if ctrl && alt && w_param == VK_R {
                state.open_reader_window();
            } else if ctrl && shift && w_param == VK_H {
                state.open_modal(ModalKind::ClosedTabs);
            } else if ctrl && shift && w_param == VK_R {
                state.open_modal(ModalKind::ReadingList);
            } else if ctrl && shift && w_param == VK_E {
                state.open_modal(ModalKind::DomainNotes);
            } else if ctrl && shift && w_param == VK_S {
                state.open_modal(ModalKind::Snapshots);
            } else if shift && w_param == VK_ESCAPE {
                state.open_modal(ModalKind::TaskManager);
            } else if w_param == VK_F5 || (ctrl && w_param == VK_R) {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        wvt.reload();
                    }
                }
            } else if ctrl && shift && w_param == VK_N {
                state.detach_tab(state.strip().active_idx());
            } else if ctrl && shift && w_param == VK_I {
                let hp = state.store.settings.homepage.clone();
                state.open_new_tab(&hp, true, true);
            } else if ctrl && shift && w_param == VK_G {
                state.open_modal(ModalKind::DomainSwitcher);
            } else if ctrl && shift && w_param == VK_D {
                state.toggle_force_dark_active();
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
            } else if ctrl && w_param == VK_OEM_5 {
                state.toggle_split_view();
            } else if ctrl && w_param == VK_P {
                #[cfg(feature_webview2)]
                if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                    if let Some(wvt) = state.wv_tabs.get(&aid) {
                        wvt.print();
                    }
                }
                state.set_status_notice("Print dialog requested");
            } else if ctrl && w_param == VK_H {
                state.open_modal(ModalKind::History);
            } else if ctrl && w_param == VK_J {
                state.open_modal(ModalKind::Downloads);
            } else if ctrl && w_param == VK_OEM_COMMA {
                state.open_modal(ModalKind::Settings);
            } else if ctrl && w_param == VK_OEM_2 {
                state.open_modal(ModalKind::Shortcuts);
            } else if ctrl && w_param == VK_T {
                let hp = state.store.settings.homepage.clone();
                state.open_new_tab(&hp, false, false);
            } else if ctrl && w_param == VK_W {
                state.close_tab_and_webview(state.strip().active_idx(), false);
            } else if ctrl && w_param == VK_L && !state.url_edit.is_null() {
                state.focus_omnibox();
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
                    let wi = state.ws_idx;
                    let pills_w = state.metrics.ws_pills_w;
                    invalidate_tab_rect(hwnd, &mut state.strips[wi], aidx, state.width, pills_w);
                }
            } else if ctrl && (w_param == VK_OEM_PLUS || w_param == VK_ADD) {
                state.adjust_zoom(0.1, false);
            } else if ctrl && (w_param == VK_OEM_MINUS || w_param == VK_SUBTRACT) {
                state.adjust_zoom(-0.1, false);
            } else if ctrl && (w_param == VK_0 || w_param == VK_NUMPAD0) {
                state.adjust_zoom(0.0, true);
            } else if ctrl && w_param == VK_TAB {
                if let Some(next_idx) = state.strip_mut().begin_or_step_mru_cycle(shift) {
                    state.hide_omni();
                    let now = state.now_tick();
                    state.strip_mut().wake_tab(next_idx, now);
                    #[cfg(feature_webview2)]
                    if let Some(aid) = state.strip().active_tab().map(|t| t.id) {
                        state.ensure_tab_webview(aid);
                    }
                    state.sync_webviews();
                    state.sync_shield_state();
                    state.sync_url_bar();
                    invalidate_chrome(hwnd, state.width, state.chrome_h());
                }
            } else if ctrl && (VK_1..=VK_9).contains(&w_param) && !state.strip().tabs().is_empty() {
                let len = state.strip().tabs().len();
                let target = if w_param == VK_9 {
                    len - 1
                } else {
                    (w_param - VK_1).min(len - 1)
                };
                state.select_tab_in_current_ws(target);
            } else if w_param == VK_ESCAPE {
                if !state.modal_hwnd.is_null() {
                    state.close_modal();
                } else if state.show_omni {
                    state.hide_omni();
                } else if state.show_palette {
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
        WM_KEYUP => {
            if w_param == VK_CONTROL as usize {
                state.strip_mut().commit_mru_cycle();
            }
            0
        }
        WM_QUERYENDSESSION => {
            state.flush_before_shutdown(false);
            1
        }
        WM_ENDSESSION => {
            if w_param != 0 {
                KillTimer(hwnd, TIMER_IDLE_ID);
                KillTimer(hwnd, TIMER_GAMEPAD_ID);
                state.end_tab_drag(hwnd);
                state.close_modal();
                state.flush_before_shutdown(true);
            }
            0
        }
        WM_DESTROY => {
            KillTimer(hwnd, TIMER_IDLE_ID);
            KillTimer(hwnd, TIMER_GAMEPAD_ID);
            state.end_tab_drag(hwnd);
            state.close_modal();
            state.save_window_rect_for_topology();
            state.save_session();
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, w_param, l_param),
    }
}

unsafe fn create_host_window(
    opts: &LaunchOptions<'_>,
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

    let omni_cls = to_wide_nul("XenoOmniPopupClass");
    let owc = WndClassW {
        style: 0,
        lpfn_wnd_proc: Some(omni_popup_proc),
        cb_cls_extra: 0,
        cb_wnd_extra: 0,
        h_instance: h_inst,
        h_icon: ptr::null_mut(),
        h_cursor: LoadCursorW(ptr::null_mut(), IDC_ARROW),
        h_br_background: ptr::null_mut(),
        lpsz_menu_name: ptr::null(),
        lpsz_class_name: omni_cls.as_ptr(),
    };
    let _ = RegisterClassW(&owc);

    let modal_cls = to_wide_nul("XenoModalClass");
    let mwc = WndClassW {
        style: 0,
        lpfn_wnd_proc: Some(modal_proc),
        cb_cls_extra: 0,
        cb_wnd_extra: 0,
        h_instance: h_inst,
        h_icon: ptr::null_mut(),
        h_cursor: LoadCursorW(ptr::null_mut(), IDC_ARROW),
        h_br_background: ptr::null_mut(),
        lpsz_menu_name: ptr::null(),
        lpsz_class_name: modal_cls.as_ptr(),
    };
    let _ = RegisterClassW(&mwc);

    let reader_cls = to_wide_nul("XenoReaderClass");
    let rwc = WndClassW {
        style: CS_HREDRAW | CS_VREDRAW,
        lpfn_wnd_proc: Some(reader_proc),
        cb_cls_extra: 0,
        cb_wnd_extra: 0,
        h_instance: h_inst,
        h_icon: ptr::null_mut(),
        h_cursor: LoadCursorW(ptr::null_mut(), IDC_ARROW),
        h_br_background: ptr::null_mut(),
        lpsz_menu_name: ptr::null(),
        lpsz_class_name: reader_cls.as_ptr(),
    };
    let _ = RegisterClassW(&rwc);

    let title_str = if opts.ephemeral {
        format!("XENO-Browser Native Rust + WebView2 ({}) [Ephemeral]", crate::SHELL_VERSION)
    } else {
        format!("XENO-Browser Native Rust + WebView2 ({})", crate::SHELL_VERSION)
    };
    let title = to_wide_nul(&title_str);
    let (x, y, w, h) = if opts.smoke_mode {
        (-32000, -32000, 1080, 680)
    } else {
        (100, 80, 1280, 820)
    };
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
    state.app_mode = opts.app_mode;
    state.topmost = opts.topmost;
    state.opacity_pct = clamp_opacity_pct(opts.opacity_pct);
    if !opts.smoke_mode {
        let monitors = enumerate_monitor_rects();
        let topo_key = crate::store::format_topology_key(&monitors);
        if let Some(saved_rect) = state.store.get_window_rect(&topo_key) {
            let clamped = crate::store::clamp_rect_to_monitors(saved_rect, &monitors);
            SetWindowPos(
                hwnd,
                ptr::null_mut(),
                clamped.left,
                clamped.top,
                clamped.width(),
                clamped.height(),
                SWP_NOZORDER | SWP_NOACTIVATE,
            );
            state.width = clamped.width();
            state.height = clamped.height();
        }
    }
    state.dpi_scale = window_dpi_scale(hwnd);
    state.metrics = ChromeMetrics::for_scale_and_density(
        state.dpi_scale,
        &state.store.settings.ui_density,
    );
    let m0 = state.metrics;
    for s in &mut state.strips {
        s.apply_dpi_metrics(
            m0.tab_min_w,
            m0.tab_max_w,
            m0.tab_pin_w,
            m0.tab_gap,
            m0.tab_new_w,
            m0.tab_close_w,
        );
    }

    let edit_cls = to_wide_nul("EDIT");
    let lb_cls = to_wide_nul("LISTBOX");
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

    let omni_popup = CreateWindowExW(
        0,
        omni_cls.as_ptr(),
        empty.as_ptr(),
        WS_POPUP | WS_BORDER,
        0,
        0,
        400,
        120,
        hwnd,
        ptr::null_mut(),
        h_inst,
        ptr::null_mut(),
    );
    if !omni_popup.is_null() {
        let omni_list = CreateWindowExW(
            0,
            lb_cls.as_ptr(),
            empty.as_ptr(),
            WS_CHILD | WS_VISIBLE | WS_VSCROLL | LBS_NOTIFY,
            0,
            0,
            400,
            120,
            omni_popup,
            OMNI_LIST_ID as *mut c_void,
            h_inst,
            ptr::null_mut(),
        );
        state.omni_popup = omni_popup;
        state.omni_list = omni_list;
        SetWindowLongPtrW(omni_popup, GWLP_USERDATA, (&mut *state as *mut ShellState) as isize);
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
    state.recreate_ui_font();
    SetTimer(hwnd, TIMER_IDLE_ID, TIMER_IDLE_MS, None);
    state.sync_url_bar();
    state.layout_children();
    apply_dwm_dark(hwnd);
    if opts.backdrop_type != DWMSBT_NONE {
        let _ = apply_window_backdrop(hwnd, opts.backdrop_type);
    }
    if opts.topmost {
        let _ = set_window_topmost(hwnd, true);
    }
    if state.opacity_pct < 100 {
        let _ = set_window_opacity(hwnd, state.opacity_pct);
    }
    state.update_window_title();
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);
    Ok((hwnd, state))
}

pub fn run_shell(opts: LaunchOptions<'_>) -> Result<(), &'static str> {
    let _ = set_app_user_model_id(APP_USER_MODEL_ID);
    let profile_dir = if opts.smoke_mode {
        env::temp_dir().join(format!("xeno_rs_gui_smoke_{}", std::process::id()))
    } else if opts.ephemeral {
        opts.ephemeral_dir
            .map(Path::to_path_buf)
            .ok_or("ephemeral mode requires an isolated temp profile dir")?
    } else {
        default_profile_dir(opts.portable)
    };
    let tabs = if opts.app_mode {
        let app_url = opts.open_url.unwrap_or("xeno://newtab");
        vec![(app_url, app_url, false, true)]
    } else {
        vec![
            ("Pin", "https://github.com/bahira/xeno", true, false),
            ("Left", "https://news.ycombinator.com", false, false),
            (
                "XENO-Browser",
                "https://github.com/bahira/xeno-browser",
                false,
                true,
            ),
            ("MDN Docs", "https://developer.mozilla.org", false, false),
        ]
    };
    unsafe {
        let (hwnd, mut state) = create_host_window(&opts, profile_dir.clone(), tabs)?;
        if opts.ephemeral {
            state.ephemeral = true;
            // Rebuild initial workspace strips with in_private=true for ephemeral burn-on-close mode.
            let mut priv_strips = [TabStrip::new(), TabStrip::new(), TabStrip::new()];
            for (priv_strip, src_strip) in priv_strips.iter_mut().zip(state.strips.iter()) {
                let active_idx = src_strip.active_idx();
                for (ti, t) in src_strip.tabs().iter().enumerate() {
                    priv_strip.add_tab_ex(&t.title, &t.url, t.pinned, false, ti == active_idx, true);
                }
            }
            state.strips = priv_strips;
        }
        if opts.smoke_mode {
            let active_id = state.strip().active_tab().map(|t| t.id).unwrap_or(0);
            let avail = state.tab_bar_avail_w();
            let pills_w = state.metrics.ws_pills_w;
            let (widths, _) = state.strip_mut().compute_widths(avail);
            let left_center_x = pills_w + scale_px(8, state.dpi_scale) + widths[0] + state.strip().gap + widths[1] / 2;
            let lp = (left_center_x as isize) | (16_isize << 16);
            wnd_proc(hwnd, WM_MBUTTONDOWN, 0, lp);
            wnd_proc(hwnd, WM_MBUTTONUP, 0, lp);
            let stayed_on_active = state.strip().active_tab().map(|t| t.id) == Some(active_id);
            let width_locked = state.strip().locked_normal_width().is_some();
            wnd_proc(hwnd, WM_MOUSELEAVE, 0, 0);
            let width_unlocked = state.strip().locked_normal_width().is_none();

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
            state.toggle_split_view();
            let split_on = state.active_split_pair().is_some();
            state.toggle_split_view();
            let split_off = state.active_split_pair().is_none();
            state.open_new_tab("https://private.example", true, true);
            let priv_flag = state.strip().active_tab().is_some_and(|t| t.in_private);
            state.save_session();
            let saved_has_priv = state
                .store
                .load_session()
                .iter()
                .any(|t| t.url == "https://private.example");
            let ntp_ok = state.build_ntp_for_ws(0).contains("OBSIDIAN SPEED DIAL");
            state.render_fallback_viewport();
            let fb_ok = !state.viewport_fb.is_empty();
            let calc_ok = format_calc_result("0xff + 1")
                .is_some_and(|(_, v)| v == "256");
            let redir_ok = sanitize_nav_url(
                "https://www.google.com/url?q=https%3A%2F%2Fexample.com%2Fp%3Futm_source%3Dx%26a%3D1",
            )
            .0 == "https://example.com/p?a=1";
            let reader_ok = build_reader_html("Doc", "https://example.com", "Note", 5, false)
                .contains("xl_layout_paint_doc");
            // Warm up across both DPI scales so Windows initializes lazy GDI font/glyph caches
            // (e.g. 96 DPI 13px fallback glyph cache on high-DPI hosts), then verify strictly 0 delta.
            InvalidateRect(hwnd, ptr::null(), 0);
            paint_shell(hwnd, &mut state);
            state.dragging = true;
            state.drag_src = Some(0);
            state.drag_dst = Some(1);
            state.drag_cur_x = 320;
            state.drag_cur_y = 18;
            state.apply_dpi(144);
            InvalidateRect(hwnd, ptr::null(), 0);
            paint_shell(hwnd, &mut state);
            state.apply_dpi(96);
            InvalidateRect(hwnd, ptr::null(), 0);
            paint_shell(hwnd, &mut state);
            let (gdi_before, usr_before) = get_gui_resources();
            for i in 0..10 {
                if i == 3 {
                    state.apply_dpi(144);
                } else if i == 6 {
                    state.apply_dpi(96);
                }
                InvalidateRect(hwnd, ptr::null(), 0);
                paint_shell(hwnd, &mut state);
            }
            state.end_tab_drag(hwnd);
            let (gdi_after, usr_after) = get_gui_resources();
            let gdi_ok = gdi_after <= gdi_before && usr_after <= usr_before;
            let priv_defaults_ok = state.store.settings.cookie_auto_reject
                && !state.store.settings.fingerprint_guard;

            SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
            drop(state);
            DestroyWindow(hwnd);
            let _ = fs::remove_dir_all(&profile_dir);
            if !gdi_ok {
                eprintln!(
                    "smoke gdi delta: gdi {gdi_before} -> {gdi_after}, user {usr_before} -> {usr_after}"
                );
                return Err("smoke GDI/USER handle leak detected");
            }
            if !priv_defaults_ok {
                return Err("smoke privacy defaults mismatch");
            }
            if !stayed_on_active
                || !width_locked
                || !width_unlocked
                || !reopened
                || !ws_ok
                || !find_on
                || !pal_on
                || !split_on
                || !split_off
                || !priv_flag
                || saved_has_priv
                || !ntp_ok
                || !fb_ok
                || !calc_ok
                || !redir_ok
                || !reader_ok
            {
                return Err("smoke invariant failed");
            }
            return Ok(());
        }

        if !opts.ephemeral && !opts.app_mode {
            let saved = state.store.load_session();
            if !saved.is_empty() {
                for (wi, (ws_id, _, _)) in WORKSPACES.iter().enumerate() {
                    let ws_saved: Vec<&SessionTab> =
                        saved.iter().filter(|t| t.ws_id == *ws_id).collect();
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
        }
        if !opts.app_mode {
            if let Some(u) = opts.open_url {
                if !u.trim().is_empty() {
                    state.open_new_tab(u, opts.ephemeral, true);
                }
            }
        }
        if opts.open_reader {
            state.open_reader_window();
        }
        state.update_window_title();

        if !opts.ephemeral {
            state.ipc_rx = Some(ipc::start_pipe_server("default", hwnd));
        }
        state.xinput = XInputController::try_load();
        if state.xinput.is_available() {
            SetTimer(hwnd, TIMER_GAMEPAD_ID, TIMER_GAMEPAD_MS, None);
        }

        #[cfg(feature_webview2)]
        {
            let _ = fs::create_dir_all(&profile_dir);
            let _ = webview2::init_runtime();
            let browser_args = build_browser_args(opts.proxy_server, opts.ephemeral);
            let ctx = (&mut *state as *mut ShellState).cast::<c_void>();
            let _ = webview2::create_env_with_args(
                &profile_dir.to_string_lossy(),
                browser_args.as_deref(),
                cb_env_ready,
                ctx,
            );
        }
        #[cfg(not(feature_webview2))]
        let _ = opts.proxy_server;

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
        let smoke_opts = LaunchOptions::smoke();
        let (hwnd, mut state) = create_host_window(&smoke_opts, temp_prof.clone(), tabs)?;
        state.smoke_target_title = Some("XENO_WV2_OK".to_owned());

        webview2::init_runtime().map_err(|_| "WebView2Loader init failed")?;
        let ctx = (&mut *state as *mut ShellState).cast::<c_void>();
        webview2::create_env_with_args(&temp_prof.to_string_lossy(), None, cb_env_ready, ctx)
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalize_url_supports_all_search_bangs_and_newtab() {
        assert_eq!(normalize_url("xeno://newtab"), "xeno://newtab");
        assert_eq!(
            normalize_url("!gh rust webview2"),
            "https://github.com/search?q=rust+webview2"
        );
        assert_eq!(
            normalize_url("!w Obsidian"),
            "https://en.wikipedia.org/w/index.php?search=Obsidian"
        );
        assert_eq!(
            normalize_url("!yt lofi"),
            "https://www.youtube.com/results?search_query=lofi"
        );
        assert_eq!(
            normalize_url("!mdn range"),
            "https://developer.mozilla.org/en-US/search?q=range"
        );
        assert_eq!(
            normalize_url("!so win32"),
            "https://stackoverflow.com/search?q=win32"
        );
        assert_eq!(
            normalize_url("!ddg privacy"),
            "https://duckduckgo.com/?q=privacy"
        );
        assert_eq!(
            normalize_url_with_engine("rust lang", "https://duckduckgo.com/?q={q}"),
            "https://duckduckgo.com/?q=rust+lang"
        );
    }

    #[test]
    fn newtab_html_escapes_untrusted_bookmark_data() {
        let bms = vec![Bookmark {
            title: "<script>alert(1)</script>".to_owned(),
            url: "https://example.com/?a=1&b=\"x\"".to_owned(),
        }];
        let html = build_newtab_html(
            "dev",
            &bms,
            3,
            42,
            2,
            10,
            crate::store::DEFAULT_SEARCH_ENGINE,
        );
        assert!(!html.contains("<script>alert(1)</script>"));
        assert!(html.contains("&lt;script&gt;alert(1)&lt;/script&gt;"));
        assert!(html.contains("Shield Blocked: <b>42</b>"));
        assert!(html.contains("DEV"));
    }

    #[test]
    fn userscripts_loader_sorts_wraps_and_enforces_128kb_cap() {
        let dir = env::temp_dir().join(format!("xeno_rs_us_{}", std::process::id()));
        let us_dir = dir.join("userscripts");
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&us_dir).unwrap();
        fs::write(us_dir.join("b.user.js"), "console.log('b');").unwrap();
        fs::write(us_dir.join("a.user.js"), "console.log('a');").unwrap();
        fs::write(us_dir.join("ignore.js"), "console.log('no');").unwrap();
        fs::write(us_dir.join("big.user.js"), vec![b'a'; (USERSCRIPT_MAX_BYTES + 1) as usize])
            .unwrap();

        let loaded = load_userscripts(&dir);
        assert_eq!(loaded.len(), 2);
        assert_eq!(loaded[0].0, "a.user.js");
        assert_eq!(loaded[1].0, "b.user.js");
        let wrapped = wrap_userscript_js(&loaded[0].1);
        assert!(wrapped.contains("try {"));
        assert!(wrapped.contains("console.log('a');"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn force_dark_js_injects_and_removes_style_id() {
        let on = build_force_dark_js(true);
        let off = build_force_dark_js(false);
        assert!(on.contains("__xeno_dark"));
        assert!(on.contains("invert(0.92)"));
        assert!(off.contains("remove()"));
    }

    #[test]
    fn autocomplete_matches_dedupes_bookmarks_and_history() {
        let bms = vec![Bookmark {
            title: "GitHub".to_owned(),
            url: "https://github.com/".to_owned(),
        }];
        let hist = vec![
            HistoryEntry {
                ts: 1,
                visits: 1,
                title: "GitHub Dup".to_owned(),
                url: "https://github.com/".to_owned(),
            },
            HistoryEntry {
                ts: 2,
                visits: 1,
                title: "GitLab".to_owned(),
                url: "https://gitlab.com/".to_owned(),
            },
        ];
        let m = autocomplete_matches("git", &bms, &hist, 8);
        assert_eq!(m.len(), 2);
        assert_eq!(m[0].1, "https://github.com/");
        assert_eq!(m[1].1, "https://gitlab.com/");
    }

    #[test]
    fn group_color_maps_all_five_colors() {
        assert_eq!(group_color(Some(1)).map(|x| x.0), Some("Brass"));
        assert_eq!(group_color(Some(2)).map(|x| x.0), Some("Cyan"));
        assert_eq!(group_color(Some(3)).map(|x| x.0), Some("Emerald"));
        assert_eq!(group_color(Some(4)).map(|x| x.0), Some("Rose"));
        assert_eq!(group_color(Some(5)).map(|x| x.0), Some("Violet"));
        assert_eq!(group_color(Some(0)), None);
        assert_eq!(group_color(None), None);
    }

    #[test]
    fn calc_evaluator_handles_ops_parens_mod_hex_and_errors() {
        assert_eq!(
            format_calc_result("(2 + 3) * 4 - 6 / 2").map(|x| x.1),
            Some("17".to_owned())
        );
        assert_eq!(
            format_calc_result("17 % 5").map(|x| x.1),
            Some("2".to_owned())
        );
        assert_eq!(
            format_calc_result("-3 * (4 + 2)").map(|x| x.1),
            Some("-18".to_owned())
        );
        let hex_res = format_calc_result("0xFF");
        assert!(hex_res.is_some_and(|(lbl, val)| val == "255" && lbl.contains("0xFF")));
        assert_eq!(
            format_calc_result("0x10 + 4").map(|x| x.1),
            Some("20".to_owned())
        );
        assert!(format_calc_result("1 / 0").is_none());
        assert!(format_calc_result("10 % 0").is_none());
        assert!(format_calc_result("https://github.com").is_none());
        assert!(format_calc_result("rust").is_none());
        assert!(format_calc_result("42").is_none());
    }

    #[test]
    fn omnibox_frecency_places_calc_first_and_ranks_by_visits_and_recency() {
        let now = 1_700_000_000_u64;
        let bms = vec![Bookmark {
            title: "Docs".to_owned(),
            url: "https://docs.example/".to_owned(),
        }];
        let hist = vec![
            HistoryEntry {
                ts: now - 30 * 86_400,
                visits: 1,
                title: "Docs Old".to_owned(),
                url: "https://old.docs.example/".to_owned(),
            },
            HistoryEntry {
                ts: now - 120,
                visits: 18,
                title: "Docs Frequent".to_owned(),
                url: "https://freq.docs.example/".to_owned(),
            },
        ];
        let ranked = autocomplete_matches_frecency("docs", &bms, &hist, now, 5);
        assert_eq!(ranked[0].1, "https://freq.docs.example/");
        assert!(ranked.iter().any(|(_, u)| u == "https://docs.example/"));

        let calc = autocomplete_matches_frecency("6 * 7", &bms, &hist, now, 5);
        assert_eq!(calc[0].0, "[=] 42");
        assert_eq!(calc[0].1, "xeno://calc:42");
    }

    #[test]
    fn redirect_unwrapper_handles_major_wrappers_and_blocks_unsafe_schemes() {
        let g = "https://www.google.com/url?q=https%3A%2F%2Fexample.com%2Fdocs%3Futm_source%3Dgg%26id%3D7";
        assert_eq!(sanitize_nav_url(g), ("https://example.com/docs?id=7".to_owned(), 1));

        let fb = "https://l.facebook.com/l.php?u=https%3A%2F%2Frust-lang.org%2F%3Ffbclid%3Dabc123&h=xyz";
        assert_eq!(sanitize_nav_url(fb), ("https://rust-lang.org/".to_owned(), 1));

        let rd = "https://out.reddit.com/?url=https%3A%2F%2Fnews.ycombinator.com%2F%3Fgclid%3D99";
        assert_eq!(
            sanitize_nav_url(rd),
            ("https://news.ycombinator.com/".to_owned(), 1)
        );

        let ol = "https://eur01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fgithub.com%2F%3Fmc_eid%3D1%26igshid%3D2%26si%3D3%26msclkid%3D4";
        assert_eq!(sanitize_nav_url(ol), ("https://github.com/".to_owned(), 4));

        // Refuse unsafe unwrapped targets (javascript:, data:, file:)
        let evil = "https://www.google.com/url?q=javascript%3Aalert(1)";
        assert_eq!(unwrap_redirect_url(evil), evil);
        let evil_data = "https://l.facebook.com/l.php?u=data%3Atext%2Fhtml%2C%3Cscript%3E";
        assert_eq!(unwrap_redirect_url(evil_data), evil_data);
    }

    #[test]
    fn tracking_stripper_preserves_fragment_and_functional_params() {
        let (clean, count) = strip_tracking_params(
            "https://example.com/watch?v=123&utm_campaign=x&utm_medium=y&si=z#t=42",
        );
        assert_eq!(clean, "https://example.com/watch?v=123#t=42");
        assert_eq!(count, 3);
    }

    #[test]
    fn xbutton_and_appcommand_map_correctly() {
        assert_eq!(map_xbutton(XBUTTON1 << 16), Some(AppAction::Back));
        assert_eq!(map_xbutton(XBUTTON2 << 16), Some(AppAction::Forward));
        assert_eq!(map_xbutton(0), None);
        assert_eq!(
            map_appcommand((APPCOMMAND_BROWSER_BACKWARD as isize) << 16),
            Some(AppAction::Back)
        );
        assert_eq!(
            map_appcommand(((APPCOMMAND_BROWSER_FORWARD | 0x8000) as isize) << 16),
            Some(AppAction::Forward)
        );
        assert_eq!(
            map_appcommand((APPCOMMAND_BROWSER_REFRESH as isize) << 16),
            Some(AppAction::Refresh)
        );
        assert_eq!(
            map_appcommand((APPCOMMAND_BROWSER_STOP as isize) << 16),
            Some(AppAction::Stop)
        );
        assert_eq!(
            map_appcommand((APPCOMMAND_BROWSER_HOME as isize) << 16),
            Some(AppAction::Home)
        );
    }

    #[test]
    fn monitor_clamping_keeps_window_inside_work_area() {
        let work = Rect {
            left: 0,
            top: 0,
            right: 1920,
            bottom: 1040,
        };
        let off = Rect {
            left: -500,
            top: -200,
            right: 780,
            bottom: 620,
        };
        let c = clamp_rect_to_work_area(off, work);
        assert_eq!(c.left, 0);
        assert_eq!(c.top, 0);
        assert_eq!(c.right, 1280);
        assert_eq!(c.bottom, 820);

        let huge = Rect {
            left: 1500,
            top: 900,
            right: 4000,
            bottom: 2400,
        };
        let c2 = clamp_rect_to_work_area(huge, work);
        assert_eq!(c2.left, 0);
        assert_eq!(c2.top, 0);
        assert_eq!(c2.right, 1920);
        assert_eq!(c2.bottom, 1040);
    }

    #[test]
    fn reader_html_escapes_fields_and_rgba_swap_works() {
        let html = build_reader_html("<img src=x>", "https://ex.com/?a=1", "<b>note</b>", 9, true);
        assert!(!html.contains("<img src=x>"));
        assert!(html.contains("&lt;img src=x&gt;"));
        assert!(html.contains("&lt;b&gt;note&lt;/b&gt;"));
        assert!(html.contains("PAUSED"));

        let mut px = [0xF2_u8, 0xC9, 0x7D, 0xFF];
        rgba_to_bgra_inplace(&mut px);
        assert_eq!(px, [0x7D, 0xC9, 0xF2, 0xFF]);
    }

    #[test]
    fn dpi_scale_computes_and_clamps() {
        assert!((compute_dpi_scale(0) - 1.0).abs() < 0.001);
        assert!((compute_dpi_scale(96) - 1.0).abs() < 0.001);
        assert!((compute_dpi_scale(144) - 1.5).abs() < 0.001);
        assert!((compute_dpi_scale(192) - 2.0).abs() < 0.001);
        assert!((compute_dpi_scale(48) - 0.75).abs() < 0.001);
        assert!((compute_dpi_scale(960) - 4.0).abs() < 0.001);
    }

    #[test]
    fn focus_zone_cycles_forward_and_reverse() {
        let mut z = FocusZone::TabStrip;
        let expected_fwd = [
            FocusZone::NavBack,
            FocusZone::NavForward,
            FocusZone::NavReload,
            FocusZone::Omnibox,
            FocusZone::StarButton,
            FocusZone::ShieldButton,
            FocusZone::WebView,
            FocusZone::TabStrip,
        ];
        for exp in expected_fwd {
            z = next_focus_zone(z, false);
            assert_eq!(z, exp);
        }
        for exp in expected_fwd.iter().rev().skip(1) {
            z = next_focus_zone(z, true);
            assert_eq!(z, *exp);
        }
        z = next_focus_zone(z, true);
        assert_eq!(z, FocusZone::TabStrip);
    }

    #[test]
    fn screenshot_path_formats_cleanly() {
        let p = screenshot_path(Path::new("C:\\profile"), 1_700_000_000);
        assert_eq!(
            p,
            Path::new("C:\\profile")
                .join("screenshots")
                .join("xeno_shot_1700000000.png")
        );
    }

    #[test]
    fn build_proxy_browser_args_disables_non_proxied_udp() {
        let args = build_proxy_browser_args("socks5h://127.0.0.1:9050");
        assert!(args.contains("--proxy-server=socks5h://127.0.0.1:9050"));
        assert!(args.contains("--force-webrtc-ip-handling-policy=disable_non_proxied_udp"));
    }

    #[test]
    fn build_browser_args_combines_proxy_and_ephemeral() {
        assert_eq!(build_browser_args(None, false), None);
        let eph = build_browser_args(None, true).unwrap();
        assert!(eph.contains("--disable-sync"));
        assert!(eph.contains("--no-first-run"));
        let both = build_browser_args(Some("socks5h://127.0.0.1:9050"), true).unwrap();
        assert!(both.contains("--proxy-server=socks5h://127.0.0.1:9050"));
        assert!(both.contains("--disable-sync"));
    }

    #[test]
    fn cookie_auto_reject_js_strictly_targets_reject_never_positive() {
        let on = build_cookie_auto_reject_js(true);
        let low = on.to_ascii_lowercase();
        assert!(low.contains("reject"));
        assert!(low.contains("decline"));
        assert!(low.contains("refuse"));
        assert!(low.contains("only necessary"));
        assert!(low.contains("tout refuser"));
        assert!(low.contains("alle ablehnen"));
        assert!(low.contains("rechazar"));
        assert!(!low.contains("accept"));
        assert!(!low.contains("allow"));
        assert!(!low.contains("agree"));
        assert!(!low.contains("accepter"));
        assert!(!low.contains("akzeptieren"));
        assert!(!low.contains("aceptar"));

        let off = build_cookie_auto_reject_js(false);
        assert!(off.contains("__xenoCookieRejectOn = false"));
        assert!(off.contains("disconnect()"));
    }

    #[test]
    fn fingerprint_guard_js_empty_when_disabled_and_idempotent_when_enabled() {
        assert_eq!(build_fingerprint_guard_js(false), "");
        let on = build_fingerprint_guard_js(true);
        assert!(on.contains("__xenoFpGuardInstalled"));
        assert!(on.contains("hardwareConcurrency"));
        assert!(on.contains("getImageData"));
        assert!(on.contains("WebGLRenderingContext"));
        assert!(on.contains("AudioBuffer"));
    }

    #[test]
    fn get_gui_resources_returns_without_panic() {
        let (gdi, usr) = get_gui_resources();
        // On Windows CLI test runner values are valid u32 counts (>= 0).
        let _ = (gdi, usr);
    }

    #[test]
    fn theme_palette_distinguishes_dark_and_high_contrast() {
        let dark = ThemePalette::for_mode(false);
        let hc = ThemePalette::for_mode(true);
        assert!(!dark.high_contrast);
        assert!(hc.high_contrast);
        assert_eq!(hc.bg, rgb(0, 0, 0));
        assert_eq!(hc.text_primary, rgb(255, 255, 255));
        assert_eq!(hc.focus_ring, rgb(255, 255, 0));
        assert_ne!(dark.border, hc.border);
        let _ = detect_high_contrast();
    }

    #[test]
    fn chrome_metrics_rescale_without_clipping_across_dpi_100_to_200() {
        for dpi_y in [96_u16, 120, 144, 168, 192] {
            let scale = compute_dpi_scale(dpi_y);
            let m = ChromeMetrics::for_scale(scale);
            let min_win_w = scale_px(640, scale);
            assert!(m.tab_bar_h >= 38);
            assert!(m.nav_bar_h >= 36);
            assert!(m.ws_pills_w >= m.ws_pill_step * 3);
            assert!(m.url_left + scale_px(80, scale) <= min_win_w - m.right_reserve);
            assert!(m.font_h >= 13);
        }
        let m1 = ChromeMetrics::for_scale(1.0);
        let m2 = ChromeMetrics::for_scale(2.0);
        assert_eq!(m2.dpi_scale_pct, 200);
        assert_eq!(m2.tab_bar_h, m1.tab_bar_h * 2);
        assert_eq!(m2.tab_close_w, m1.tab_close_w * 2);
    }

    #[test]
    fn tab_dirty_rect_targets_single_tab_and_skips_offscreen() {
        let mut strip = TabStrip::new();
        for i in 0..6 {
            strip.add_tab(&format!("T{i}"), &format!("https://t{i}.example"), false, false, i == 0);
        }
        let r0 = tab_dirty_rect(&mut strip, 0, 1000, 38, 100);
        let r1 = tab_dirty_rect(&mut strip, 1, 1000, 38, 100);
        assert!(r0.is_some() && r1.is_some());
        if let (Some(a), Some(b)) = (r0, r1) {
            assert_eq!(a.top, 0);
            assert_eq!(a.bottom, 38);
            assert!(a.left >= 100);
            assert!(a.right < 1000);
            assert!(b.left > a.left);
        }
        assert!(tab_dirty_rect(&mut strip, 99, 1000, 38, 100).is_none());
        assert!(tab_dirty_rect(&mut strip, 5, 300, 38, 100).is_none());
    }

    #[test]
    fn detach_url_and_tab_count_guards_validate_safely() {
        assert_eq!(
            validate_detach_url("https://example.com/path?a=1"),
            Some("https://example.com/path?a=1".to_owned())
        );
        assert_eq!(
            validate_detach_url("http://localhost:3000"),
            Some("http://localhost:3000".to_owned())
        );
        assert!(validate_detach_url("javascript:alert(1)").is_none());
        assert!(validate_detach_url("file:///C:/secret").is_none());
        assert!(validate_detach_url("xeno://newtab").is_none());
        assert!(validate_detach_url("https://example.com/a b").is_none());
        assert!(validate_detach_url("--flag").is_none());
        assert!(can_detach_tab(1, "https://example.com").is_none());
        assert!(can_detach_tab(2, "https://example.com").is_some());
        assert!(can_detach_tab(2, "data:text/html,<x>").is_none());
    }

    #[test]
    fn should_detach_on_drag_checks_40px_scaled_threshold() {
        assert!(!should_detach_on_drag(38 + 40, 38, 1.0));
        assert!(should_detach_on_drag(38 + 41, 38, 1.0));
        assert!(!should_detach_on_drag(-40, 38, 1.0));
        assert!(should_detach_on_drag(-41, 38, 1.0));
        assert!(!should_detach_on_drag(76 + 60, 76, 2.0));
        assert!(should_detach_on_drag(76 + 81, 76, 2.0));
    }

    #[test]
    fn drag_auto_scroll_ghost_rect_and_blend_math() {
        assert_eq!(drag_auto_scroll_delta(10, 400, 28, 24), -24);
        assert_eq!(drag_auto_scroll_delta(200, 400, 28, 24), 0);
        assert_eq!(drag_auto_scroll_delta(390, 400, 28, 24), 24);
        assert_eq!(drag_auto_scroll_delta(10, 0, 28, 24), 0);

        let rc = compute_drag_ghost_rect(50, 200, 140, 38, 100, 800);
        assert_eq!(rc.left, 100);
        assert_eq!(rc.right, 240);
        assert_eq!(rc.top, 6);
        assert_eq!(rc.bottom, 36);

        let mid = blend_colorref(rgb(0, 0, 0), rgb(255, 100, 50), 128);
        assert!((mid & 0xFF) >= 127 && (mid & 0xFF) <= 129);
    }

    #[test]
    fn jump_list_tasks_define_all_four_required_entries() {
        assert_eq!(APP_USER_MODEL_ID, "Bahira.XenoBrowser");
        let tasks = jump_list_tasks();
        assert_eq!(tasks.len(), 4);
        let ids: Vec<&str> = tasks.iter().map(|t| t.id).collect();
        assert_eq!(ids, vec!["new-tab", "inprivate", "ephemeral", "offline-reader"]);
        assert!(tasks.iter().all(|t| !t.title.is_empty() && !t.args.is_empty()));
    }

    #[test]
    fn filter_tabs_by_origin_matches_origin_only_and_sorts() {
        let tabs = [
            (0_usize, 0_usize, "GitHub Notes", "https://notes.example/page"),
            (1, 0, "Repo", "https://github.com/bahira/xeno"),
            (2, 1, "Issues", "https://github.com/bahira/xeno/issues"),
            (0, 1, "Docs", "https://developer.mozilla.org/en-US/"),
        ];
        let gh = filter_tabs_by_origin(tabs, "github.com");
        assert_eq!(gh.len(), 2);
        assert_eq!(gh[0].title, "Issues");
        assert_eq!(gh[1].title, "Repo");
        assert!(gh.iter().all(|e| e.origin == "https://github.com"));

        let all = filter_tabs_by_origin(tabs, "");
        assert_eq!(all.len(), 4);
        assert_eq!(all[0].origin, "https://developer.mozilla.org");
    }

    #[test]
    fn qpc_and_rss_helpers_compute_valid_metrics() {
        assert!((qpc_elapsed_ms(1000, 1500, 1000) - 500.0).abs() < 0.001);
        assert!((qpc_elapsed_ms(1500, 1000, 1000) - 0.0).abs() < 0.001);
        assert!((qpc_elapsed_ms(0, 1000, 0) - 0.0).abs() < 0.001);
        assert_eq!(working_set_bytes_to_kb(1024 * 42), 42);
        assert_eq!(working_set_bytes_to_kb(1023), 0);
        let rss = get_process_rss_kb();
        assert!(rss > 0);
        assert!(qpc_now().is_some());
        assert!(qpc_freq().is_some());
    }

    #[test]
    fn chrome_height_for_hides_chrome_in_zen_and_app_modes() {
        assert_eq!(chrome_height_for(38, 36, 28, 30, true, false, false, false), 102);
        assert_eq!(chrome_height_for(38, 36, 28, 30, true, true, false, false), 132);
        assert_eq!(chrome_height_for(38, 36, 28, 30, true, true, true, false), 0);
        assert_eq!(chrome_height_for(38, 36, 28, 30, true, true, false, true), 0);
    }

    #[test]
    fn backdrop_type_from_str_maps_win11_dwm_values() {
        assert_eq!(backdrop_type_from_str("mica"), DWMSBT_MAINWINDOW);
        assert_eq!(backdrop_type_from_str("Acrylic"), DWMSBT_TRANSIENTWINDOW);
        assert_eq!(backdrop_type_from_str("tabbed"), DWMSBT_TABBEDWINDOW);
        assert_eq!(backdrop_type_from_str("auto"), DWMSBT_AUTO);
        assert_eq!(backdrop_type_from_str("none"), DWMSBT_NONE);
        assert_eq!(backdrop_type_from_str("invalid"), DWMSBT_NONE);
        assert!(!apply_window_backdrop(ptr::null_mut(), DWMSBT_MAINWINDOW));
    }

    #[test]
    fn eco_qos_state_and_probe_return_without_panic() {
        assert_eq!(eco_qos_state(true), (1, 1, 1));
        assert_eq!(eco_qos_state(false), (1, 1, 0));
        let _ = probe_eco_qos();
    }

    #[test]
    fn opacity_helpers_clamp_50_to_100_and_map_alpha() {
        assert_eq!(clamp_opacity_pct(0), 50);
        assert_eq!(clamp_opacity_pct(50), 50);
        assert_eq!(clamp_opacity_pct(75), 75);
        assert_eq!(clamp_opacity_pct(100), 100);
        assert_eq!(clamp_opacity_pct(250), 100);
        assert_eq!(opacity_pct_to_alpha(100), 255);
        assert_eq!(opacity_pct_to_alpha(50), 128);
        assert_eq!(opacity_pct_to_alpha(10), 128);
    }

    #[test]
    fn theme_palette_amoled_uses_pure_black_and_for_theme_selects() {
        let am = ThemePalette::amoled();
        assert_eq!(am.bg, rgb(0, 0, 0));
        assert_eq!(am.nav_bg, rgb(0, 0, 0));
        assert_eq!(am.tab_bg, rgb(0, 0, 0));
        assert_eq!(am.edit_bg, rgb(0, 0, 0));
        assert_eq!(ThemePalette::for_theme("amoled", false), am);
        assert_eq!(ThemePalette::for_theme("amoled", true), ThemePalette::high_contrast());
        assert_eq!(ThemePalette::for_theme("obsidian", false), ThemePalette::dark());
        assert_eq!(ThemePalette::for_theme("high_contrast", false), ThemePalette::high_contrast());
    }

    #[test]
    fn mirror_x_rect_and_mirror_rect_handle_ltr_and_rtl() {
        assert_eq!(mirror_x_rect(10, 110, 1000, false), (10, 110));
        assert_eq!(mirror_x_rect(10, 110, 1000, true), (890, 990));
        let rc = Rect { left: 20, top: 5, right: 120, bottom: 35 };
        let mrc = mirror_rect(rc, 500, true);
        assert_eq!((mrc.left, mrc.top, mrc.right, mrc.bottom), (380, 5, 480, 35));
    }

    #[test]
    fn tab_strip_x_rtl_maps_window_x_to_strip_coords() {
        assert_eq!(tab_strip_x_rtl(108, 100, 1000, false), 8);
        assert_eq!(tab_strip_x_rtl(891, 100, 1000, true), 8);
        assert_eq!(tab_strip_x_rtl(772, 100, 1000, true), 127);
    }

    #[test]
    fn chrome_metrics_density_scales_compact_normal_touch() {
        assert!((density_scale_factor("compact") - 0.85).abs() < 0.001);
        assert!((density_scale_factor("normal") - 1.0).abs() < 0.001);
        assert!((density_scale_factor("touch") - 1.25).abs() < 0.001);
        let c = ChromeMetrics::for_scale_and_density(1.0, "compact");
        let n = ChromeMetrics::for_scale_and_density(1.0, "normal");
        let t = ChromeMetrics::for_scale_and_density(1.0, "touch");
        assert!(c.tab_bar_h < n.tab_bar_h);
        assert!(n.tab_bar_h < t.tab_bar_h);
        assert!(c.nav_bar_h < n.nav_bar_h && n.nav_bar_h < t.nav_bar_h);
    }

    #[test]
    fn format_taskbar_badge_title_includes_tabs_downloads_and_version() {
        let idle = format_taskbar_badge_title(4, 0);
        assert_eq!(idle, format!("[4] XENO-Browser {}", crate::SHELL_VERSION));
        let busy = format_taskbar_badge_title(6, 2);
        assert_eq!(busy, format!("(2↓) [6] XENO-Browser {}", crate::SHELL_VERSION));
    }

    #[test]
    fn app_mode_url_guard_accepts_http_https_only() {
        assert!(validate_detach_url("https://docs.rs/").is_some());
        assert!(validate_detach_url("http://127.0.0.1:8080/app").is_some());
        assert!(validate_detach_url("javascript:alert(1)").is_none());
        assert!(validate_detach_url("data:text/html,hi").is_none());
        assert!(validate_detach_url("file:///C:/Windows").is_none());
    }

    #[test]
    fn window_topmost_and_opacity_null_hwnd_safe() {
        assert!(!set_window_topmost(ptr::null_mut(), true));
        assert!(!set_window_topmost(ptr::null_mut(), false));
        assert_eq!(set_window_opacity(ptr::null_mut(), 30), 50);
        assert_eq!(set_window_opacity(ptr::null_mut(), 80), 80);
        assert_eq!(set_window_opacity(ptr::null_mut(), 120), 100);
    }

    #[test]
    fn double_buffer_plan_clamps_dims_and_resolves_compositor_fallback() {
        let p_auto_d2d = resolve_double_buffer_plan(0, -10, "auto", true);
        assert_eq!(p_auto_d2d.width, 1);
        assert_eq!(p_auto_d2d.height, 1);
        assert_eq!(p_auto_d2d.backend, "d2d");
        assert!(p_auto_d2d.use_dib);

        let p_d2d_fallback = resolve_double_buffer_plan(1280, 720, "d2d", false);
        assert_eq!(p_d2d_fallback.backend, "gdi");
        assert_eq!(resolve_compositor_backend("gdi", true), "gdi");
        assert_eq!(resolve_compositor_backend("auto", false), "gdi");
    }

    #[test]
    fn d2d_dwrite_and_gpu_api_formatters_and_probes() {
        assert_eq!(format_d2d_dwrite_status(true, true), "OK");
        assert_eq!(format_d2d_dwrite_status(true, false), "D2D_ONLY");
        assert_eq!(format_d2d_dwrite_status(false, true), "DWRITE_ONLY");
        assert_eq!(format_d2d_dwrite_status(false, false), "MISSING");

        assert_eq!(format_gpu_api_status(true, true), "DXGI+VULKAN");
        assert_eq!(format_gpu_api_status(true, false), "DXGI");
        assert_eq!(format_gpu_api_status(false, true), "VULKAN");
        assert_eq!(format_gpu_api_status(false, false), "NONE");

        let _ = probe_d2d_dwrite();
        let _ = probe_gpu_api();
    }

    #[test]
    fn dwm_accent_and_light_theme_parsers_and_palette() {
        assert_eq!(parse_dwm_accent_abgr(0xFF7D_C9F2), rgb(0xF2, 0xC9, 0x7D));
        assert_eq!(parse_dwm_colorization_argb(0xCCF2_C97D), rgb(0xF2, 0xC9, 0x7D));
        assert!(!parse_apps_use_light_theme(0));
        assert!(parse_apps_use_light_theme(1));

        let dark = ThemePalette::from_system_accent(rgb(100, 180, 255), false);
        assert_eq!(dark.accent, rgb(100, 180, 255));
        assert_eq!(dark.bg, ThemePalette::dark().bg);

        let light = ThemePalette::from_system_accent(rgb(40, 120, 220), true);
        assert_eq!(light.accent, rgb(40, 120, 220));
        assert_ne!(light.bg, ThemePalette::dark().bg);

        let sys = ThemePalette::system_accent();
        assert_eq!(ThemePalette::for_theme("system", true), ThemePalette::high_contrast());
        let _ = sys.accent;
    }

    #[test]
    fn devmode_size_and_refresh_hz_helpers() {
        assert_eq!(std::mem::size_of::<DevModeW>(), 220);
        assert_eq!(normalize_refresh_hz(0), 0);
        assert_eq!(normalize_refresh_hz(1), 0);
        assert_eq!(normalize_refresh_hz(144), 144);
        assert_eq!(format_refresh_hz(0), "unknown");
        assert_eq!(format_refresh_hz(1), "unknown");
        assert_eq!(format_refresh_hz(60), "60");
        let _ = get_monitor_refresh_hz();
    }

    #[test]
    fn process_cpu_time_filetime_math_and_formatter() {
        assert!((filetime_pair_to_cpu_ms((10_000, 0), (25_000, 0)) - 3.5).abs() < 0.001);
        assert!((filetime_pair_to_cpu_ms((0, 1), (0, 0)) - 429_496.729_6).abs() < 0.01);
        assert_eq!(format_cpu_ms(12.345), "12.35");
        assert_eq!(format_cpu_ms(-5.0), "0.00");
        assert_eq!(format_cpu_ms(f64::NAN), "0.00");
        assert!(get_process_cpu_ms() >= 0.0);
    }

    #[test]
    fn xinput_button_mapping_is_edge_triggered_and_covers_nav() {
        assert!(map_xinput_buttons(0, 0).is_empty());
        assert_eq!(
            map_xinput_buttons(0, XINPUT_GAMEPAD_LEFT_SHOULDER),
            vec![GamepadAction::PrevTab]
        );
        assert_eq!(
            map_xinput_buttons(0, XINPUT_GAMEPAD_RIGHT_SHOULDER),
            vec![GamepadAction::NextTab]
        );
        // Holding the same button emits no duplicate event.
        assert!(map_xinput_buttons(XINPUT_GAMEPAD_LEFT_SHOULDER, XINPUT_GAMEPAD_LEFT_SHOULDER).is_empty());
        let combo = map_xinput_buttons(
            XINPUT_GAMEPAD_A,
            XINPUT_GAMEPAD_A | XINPUT_GAMEPAD_B | XINPUT_GAMEPAD_DPAD_RIGHT | XINPUT_GAMEPAD_START,
        );
        assert_eq!(
            combo,
            vec![
                GamepadAction::Back,
                GamepadAction::HistoryForward,
                GamepadAction::FocusAddressBar,
            ]
        );
        let mut noop = XInputController::unavailable();
        assert!(!noop.is_available());
        assert!(noop.poll_actions().is_empty());
    }

    #[test]
    fn gesture_info_size_and_swipe_pinch_logic() {
        assert_eq!(std::mem::size_of::<GestureInfo>(), 56);
        let mut tr = GestureTracker::default();
        assert_eq!(tr.process(GID_PAN, GF_BEGIN, 100, 200, 0), None);
        assert_eq!(tr.process(GID_PAN, GF_END, 220, 205, 0), Some(GestureAction::Back));

        assert_eq!(tr.process(GID_PAN, GF_BEGIN, 300, 200, 0), None);
        assert_eq!(tr.process(GID_PAN, GF_END, 180, 202, 0), Some(GestureAction::Forward));

        // Vertical scroll or short swipe ignored.
        assert_eq!(tr.process(GID_PAN, GF_BEGIN, 200, 100, 0), None);
        assert_eq!(tr.process(GID_PAN, GF_END, 290, 220, 0), None);
        assert_eq!(tr.process(GID_PAN, GF_BEGIN, 200, 200, 0), None);
        assert_eq!(tr.process(GID_PAN, GF_END, 230, 200, 0), None);

        // Pinch zoom in & out.
        assert_eq!(tr.process(GID_ZOOM, GF_BEGIN, 0, 0, 100), None);
        assert!(matches!(
            tr.process(GID_ZOOM, 0, 0, 0, 120),
            Some(GestureAction::ZoomDelta(d)) if d > 0.0
        ));
        assert!(matches!(
            tr.process(GID_ZOOM, GF_END, 0, 0, 90),
            Some(GestureAction::ZoomDelta(d)) if d < 0.0
        ));
        assert_eq!(tr.process(GID_END, 0, 0, 0, 0), None);
    }

    #[test]
    fn enumerate_monitor_rects_and_topology_key_are_valid() {
        let rects = enumerate_monitor_rects();
        assert!(!rects.is_empty());
        for (l, t, r, b) in rects {
            assert!(r > l && b > t);
        }
        let key = current_monitor_topology_key();
        assert_eq!(key.len(), 16);
        assert!(key.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn double_buffer_guard_handles_null_dc_safely() {
        let guard = unsafe { DoubleBufferGuard::new(ptr::null_mut(), 16, 16, true) };
        drop(guard);
    }

    #[test]
    fn xinput_all_remaining_buttons_map_distinctly() {
        assert_eq!(map_xinput_buttons(0, XINPUT_GAMEPAD_X), vec![GamepadAction::Reload]);
        assert_eq!(map_xinput_buttons(0, XINPUT_GAMEPAD_Y), vec![GamepadAction::NewTab]);
        assert_eq!(map_xinput_buttons(0, XINPUT_GAMEPAD_A), vec![GamepadAction::Activate]);
        assert_eq!(map_xinput_buttons(0, XINPUT_GAMEPAD_BACK), vec![GamepadAction::CloseTab]);
        assert_eq!(map_xinput_buttons(0, XINPUT_GAMEPAD_DPAD_UP), vec![GamepadAction::ScrollUp]);
        assert_eq!(map_xinput_buttons(0, XINPUT_GAMEPAD_DPAD_DOWN), vec![GamepadAction::ScrollDown]);
        assert_eq!(map_xinput_buttons(0, XINPUT_GAMEPAD_DPAD_LEFT), vec![GamepadAction::HistoryBack]);
    }

    #[test]
    fn gesture_tracker_ignores_small_pinch_and_resets_on_end() {
        let mut tr = GestureTracker::default();
        assert_eq!(tr.process(GID_ZOOM, GF_BEGIN, 0, 0, 100), None);
        // 3% zoom change is below the 8% threshold.
        assert_eq!(tr.process(GID_ZOOM, 0, 0, 0, 103), None);
        assert_eq!(tr.process(GID_ZOOM, GF_END, 0, 0, 104), None);
        // After GID_END, further pan end without begin is a no-op.
        assert_eq!(tr.process(GID_PAN, GF_END, 500, 100, 0), None);
        assert_eq!(tr.process(GID_BEGIN, 0, 0, 0, 0), None);
        assert_eq!(tr.process(99, 0, 0, 0, 0), None);
    }

    #[test]
    fn compositor_backend_covers_all_preferences() {
        assert_eq!(resolve_compositor_backend("auto", true), "d2d");
        assert_eq!(resolve_compositor_backend("d2d", true), "d2d");
        assert_eq!(resolve_compositor_backend("gdi", true), "gdi");
        assert_eq!(resolve_compositor_backend("d2d", false), "gdi");
        assert_eq!(resolve_compositor_backend("bogus", true), "d2d");
        assert_eq!(resolve_compositor_backend("bogus", false), "gdi");
    }
}
