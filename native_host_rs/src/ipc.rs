//! Win32 Named Pipe client compatible with Python `xeno_single_instance.py`.

use std::env;
use std::ffi::c_void;
use std::ptr;

const GENERIC_READ: u32 = 0x8000_0000;
const GENERIC_WRITE: u32 = 0x4000_0000;
const OPEN_EXISTING: u32 = 3;

extern "system" {
    fn CreateFileW(
        name: *const u16,
        desired_access: u32,
        share_mode: u32,
        security_attrs: *const c_void,
        creation_disposition: u32,
        flags_and_attrs: u32,
        template_file: *mut c_void,
    ) -> *mut c_void;
    fn WaitNamedPipeW(name: *const u16, timeout_ms: u32) -> i32;
    fn WriteFile(
        handle: *mut c_void,
        buf: *const u8,
        bytes_to_write: u32,
        bytes_written: *mut u32,
        overlapped: *mut c_void,
    ) -> i32;
    fn ReadFile(
        handle: *mut c_void,
        buf: *mut u8,
        bytes_to_read: u32,
        bytes_read: *mut u32,
        overlapped: *mut c_void,
    ) -> i32;
    fn CloseHandle(handle: *mut c_void) -> i32;
}

fn sanitize_part(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len().min(32));
    for ch in raw.chars() {
        if out.len() >= 32 {
            break;
        }
        if ch.is_ascii_alphanumeric() || ch == '_' || ch == '-' {
            out.push(ch);
        } else if !out.ends_with('_') {
            out.push('_');
        }
    }
    out.trim_matches('_').to_owned()
}

pub fn pipe_name(profile: &str) -> String {
    let user = env::var("USERNAME").unwrap_or_else(|_| "local".to_owned());
    let u = sanitize_part(&user);
    let p = sanitize_part(profile);
    format!(
        r"\\.\pipe\XenoBrowser_{}_{}",
        if u.is_empty() { "local" } else { &u },
        if p.is_empty() { "default" } else { &p }
    )
}

fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {}
            c => out.push(c),
        }
    }
    out
}

pub fn forward_to_running_xeno(profile: &str, url: &str) -> bool {
    let trimmed = url.trim();
    if !trimmed.is_empty()
        && !trimmed.starts_with("http://")
        && !trimmed.starts_with("https://")
        && !trimmed.starts_with("file://")
    {
        return false;
    }
    let name_w: Vec<u16> = pipe_name(profile).encode_utf16().chain(std::iter::once(0)).collect();
    let invalid = (-1_isize) as *mut c_void;
    unsafe {
        let mut handle = CreateFileW(
            name_w.as_ptr(),
            GENERIC_READ | GENERIC_WRITE,
            0,
            ptr::null(),
            OPEN_EXISTING,
            0,
            ptr::null_mut(),
        );
        if handle.is_null() || handle == invalid {
            if WaitNamedPipeW(name_w.as_ptr(), 200) == 0 {
                return false;
            }
            handle = CreateFileW(
                name_w.as_ptr(),
                GENERIC_READ | GENERIC_WRITE,
                0,
                ptr::null(),
                OPEN_EXISTING,
                0,
                ptr::null_mut(),
            );
            if handle.is_null() || handle == invalid {
                return false;
            }
        }
        let payload = format!(r#"{{"action":"open_url","url":"{}"}}"#, json_escape(trimmed));
        let mut written = 0_u32;
        let ok_w = WriteFile(
            handle,
            payload.as_ptr(),
            payload.len() as u32,
            &mut written,
            ptr::null_mut(),
        );
        let mut ok = false;
        if ok_w != 0 {
            let mut buf = [0_u8; 32];
            let mut read = 0_u32;
            if ReadFile(handle, buf.as_mut_ptr(), buf.len() as u32, &mut read, ptr::null_mut()) != 0
                && read > 0
            {
                ok = buf[..read as usize].starts_with(b"OK");
            }
        }
        CloseHandle(handle);
        ok
    }
}
