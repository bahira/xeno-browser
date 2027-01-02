//! Win32 Named Pipe client & server compatible with Python `xeno_single_instance.py`.

use std::env;
use std::ffi::c_void;
use std::ptr;
use std::sync::mpsc::{self, Receiver, Sender, SyncSender};
use std::thread;
use std::time::Duration;

const GENERIC_READ: u32 = 0x8000_0000;
const GENERIC_WRITE: u32 = 0x4000_0000;
const OPEN_EXISTING: u32 = 3;
const PIPE_ACCESS_DUPLEX: u32 = 0x0000_0003;
const PIPE_TYPE_MESSAGE: u32 = 0x0000_0004;
const PIPE_READMODE_MESSAGE: u32 = 0x0000_0002;
const PIPE_WAIT: u32 = 0x0000_0000;
const ERROR_PIPE_CONNECTED: u32 = 535;
const PIPE_BUF_SIZE: u32 = 16 * 1024;
pub const WM_IPC_CMD: u32 = 0x8000 + 42;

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
    fn CreateNamedPipeW(
        name: *const u16,
        open_mode: u32,
        pipe_mode: u32,
        max_instances: u32,
        out_buffer_size: u32,
        in_buffer_size: u32,
        default_timeout: u32,
        security_attrs: *const c_void,
    ) -> *mut c_void;
    fn ConnectNamedPipe(handle: *mut c_void, overlapped: *mut c_void) -> i32;
    fn DisconnectNamedPipe(handle: *mut c_void) -> i32;
    fn FlushFileBuffers(handle: *mut c_void) -> i32;
    fn GetLastError() -> u32;
    fn PostMessageW(hwnd: *mut c_void, msg: u32, w_param: usize, l_param: isize) -> i32;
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

pub fn json_escape(s: &str) -> String {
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

fn json_get_str(json: &str, key: &str) -> Option<String> {
    let needle = format!("\"{key}\"");
    let pos = json.find(&needle)?;
    let rest = json[pos + needle.len()..].trim_start();
    let rest = rest.strip_prefix(':')?.trim_start();
    let mut chars = rest.chars();
    if chars.next()? != '"' {
        return None;
    }
    let mut out = String::new();
    let mut escaped = false;
    for ch in chars {
        if escaped {
            match ch {
                '"' => out.push('"'),
                '\\' => out.push('\\'),
                'n' => out.push('\n'),
                'r' => out.push('\r'),
                't' => out.push('\t'),
                other => out.push(other),
            }
            escaped = false;
        } else if ch == '\\' {
            escaped = true;
        } else if ch == '"' {
            return Some(out);
        } else {
            out.push(ch);
        }
    }
    None
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PipeRequest {
    LegacyOpenUrl(String),
    Cmd { op: String, arg: String },
    Invalid,
}

pub struct PipeMessage {
    pub req: PipeRequest,
    pub reply: SyncSender<String>,
}

pub fn build_cmd_payload(op: &str, arg: &str) -> Result<String, String> {
    let clean_op = op.trim().to_ascii_lowercase();
    let clean_arg = arg.trim();
    match clean_op.as_str() {
        "status" | "list-tabs" | "new-private" | "reload" => Ok(format!(
            r#"{{"action":"cmd","op":"{}","arg":""}}"#,
            json_escape(&clean_op)
        )),
        "open" => {
            if !clean_arg.starts_with("http://")
                && !clean_arg.starts_with("https://")
                && !clean_arg.starts_with("file://")
                && clean_arg != "xeno://newtab"
            {
                return Err("open requires http://, https://, file://, or xeno://newtab".to_owned());
            }
            Ok(format!(
                r#"{{"action":"cmd","op":"open","arg":"{}"}}"#,
                json_escape(clean_arg)
            ))
        }
        "switch-ws" => {
            if clean_arg.is_empty() {
                return Err("switch-ws requires perso|travail|dev or 0..2".to_owned());
            }
            Ok(format!(
                r#"{{"action":"cmd","op":"switch-ws","arg":"{}"}}"#,
                json_escape(clean_arg)
            ))
        }
        _ => Err(format!(
            "unknown --cmd op '{clean_op}' (expected status|list-tabs|open|new-private|reload|switch-ws)"
        )),
    }
}

pub fn parse_pipe_request(raw: &str) -> PipeRequest {
    let action = json_get_str(raw, "action").unwrap_or_default();
    match action.as_str() {
        "open_url" => {
            let url = json_get_str(raw, "url").unwrap_or_default();
            PipeRequest::LegacyOpenUrl(url)
        }
        "cmd" => {
            let op = json_get_str(raw, "op").unwrap_or_default();
            let arg = json_get_str(raw, "arg").unwrap_or_default();
            if op.is_empty() {
                PipeRequest::Invalid
            } else {
                PipeRequest::Cmd { op, arg }
            }
        }
        _ => PipeRequest::Invalid,
    }
}

fn pipe_exchange(profile: &str, payload: &str) -> Option<String> {
    let name_w: Vec<u16> = pipe_name(profile)
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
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
            if WaitNamedPipeW(name_w.as_ptr(), 300) == 0 {
                return None;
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
                return None;
            }
        }
        let mut written = 0_u32;
        let ok_w = WriteFile(
            handle,
            payload.as_ptr(),
            payload.len() as u32,
            &mut written,
            ptr::null_mut(),
        );
        let mut reply = None;
        if ok_w != 0 {
            let mut buf = vec![0_u8; PIPE_BUF_SIZE as usize];
            let mut read = 0_u32;
            if ReadFile(
                handle,
                buf.as_mut_ptr(),
                buf.len() as u32,
                &mut read,
                ptr::null_mut(),
            ) != 0
                && read > 0
            {
                reply = Some(
                    String::from_utf8_lossy(&buf[..read as usize])
                        .trim()
                        .to_owned(),
                );
            }
        }
        CloseHandle(handle);
        reply
    }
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
    let payload = format!(r#"{{"action":"open_url","url":"{}"}}"#, json_escape(trimmed));
    pipe_exchange(profile, &payload).is_some_and(|r| r.starts_with("OK"))
}

pub fn send_cmd_to_running_xeno(profile: &str, op: &str, arg: &str) -> Result<String, String> {
    let payload = build_cmd_payload(op, arg)?;
    pipe_exchange(profile, &payload)
        .ok_or_else(|| "no running XENO instance responded on Named Pipe".to_owned())
}

pub fn start_pipe_server(profile: &str, hwnd: *mut c_void) -> Receiver<PipeMessage> {
    let (tx, rx): (Sender<PipeMessage>, Receiver<PipeMessage>) = mpsc::channel();
    let pname = pipe_name(profile);
    let hwnd_usize = hwnd as usize;
    let _ = thread::Builder::new()
        .name("xeno-ipc-pipe".to_owned())
        .spawn(move || {
            let name_w: Vec<u16> = pname.encode_utf16().chain(std::iter::once(0)).collect();
            let invalid = (-1_isize) as *mut c_void;
            loop {
                let pipe = unsafe {
                    CreateNamedPipeW(
                        name_w.as_ptr(),
                        PIPE_ACCESS_DUPLEX,
                        PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT,
                        1,
                        PIPE_BUF_SIZE,
                        PIPE_BUF_SIZE,
                        1000,
                        ptr::null(),
                    )
                };
                if pipe.is_null() || pipe == invalid {
                    break;
                }
                let connected = unsafe { ConnectNamedPipe(pipe, ptr::null_mut()) };
                let ok_conn = connected != 0 || unsafe { GetLastError() } == ERROR_PIPE_CONNECTED;
                if ok_conn {
                    let mut buf = vec![0_u8; PIPE_BUF_SIZE as usize];
                    let mut read = 0_u32;
                    let ok_r = unsafe {
                        ReadFile(
                            pipe,
                            buf.as_mut_ptr(),
                            buf.len() as u32,
                            &mut read,
                            ptr::null_mut(),
                        )
                    };
                    if ok_r != 0 && read > 0 {
                        let raw = String::from_utf8_lossy(&buf[..read as usize]);
                        let req = parse_pipe_request(&raw);
                        let (reply_tx, reply_rx) = mpsc::sync_channel::<String>(1);
                        let resp = if matches!(req, PipeRequest::Invalid) {
                            r#"{"ok":false,"error":"invalid_request"}"#.to_owned()
                        } else if tx.send(PipeMessage { req, reply: reply_tx }).is_ok() {
                            unsafe {
                                PostMessageW(hwnd_usize as *mut c_void, WM_IPC_CMD, 0, 0);
                            }
                            reply_rx
                                .recv_timeout(Duration::from_secs(2))
                                .unwrap_or_else(|_| r#"{"ok":false,"error":"timeout"}"#.to_owned())
                        } else {
                            unsafe { CloseHandle(pipe) };
                            break;
                        };
                        let mut written = 0_u32;
                        unsafe {
                            WriteFile(
                                pipe,
                                resp.as_ptr(),
                                resp.len() as u32,
                                &mut written,
                                ptr::null_mut(),
                            );
                            FlushFileBuffers(pipe);
                        }
                    }
                    unsafe { DisconnectNamedPipe(pipe) };
                }
                unsafe { CloseHandle(pipe) };
            }
        });
    rx
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pipe_name_sanitizes_user_and_profile() {
        let pn = pipe_name("my profile/!@#");
        assert!(pn.starts_with(r"\\.\pipe\XenoBrowser_"));
        assert!(pn.ends_with("_my_profile"));
    }

    #[test]
    fn build_cmd_payload_validates_ops_and_urls() {
        assert!(build_cmd_payload("status", "").is_ok());
        assert!(build_cmd_payload("list-tabs", "").is_ok());
        assert!(build_cmd_payload("new-private", "").is_ok());
        assert!(build_cmd_payload("reload", "").is_ok());
        assert!(build_cmd_payload("switch-ws", "dev").is_ok());
        assert!(build_cmd_payload("switch-ws", "").is_err());
        assert!(build_cmd_payload("open", "https://example.com").is_ok());
        assert!(build_cmd_payload("open", "xeno://newtab").is_ok());
        assert!(build_cmd_payload("open", "javascript:alert(1)").is_err());
        assert!(build_cmd_payload("delete-all", "").is_err());
    }

    #[test]
    fn parse_pipe_request_handles_legacy_and_cmd() {
        assert_eq!(
            parse_pipe_request(r#"{"action":"open_url","url":"https://a.example/x"}"#),
            PipeRequest::LegacyOpenUrl("https://a.example/x".to_owned())
        );
        assert_eq!(
            parse_pipe_request(r#"{"action":"cmd","op":"switch-ws","arg":"travail"}"#),
            PipeRequest::Cmd {
                op: "switch-ws".to_owned(),
                arg: "travail".to_owned()
            }
        );
        assert_eq!(parse_pipe_request("{}"), PipeRequest::Invalid);
    }

    #[test]
    fn build_cmd_payload_escapes_json_chars() {
        let p = build_cmd_payload("open", "https://example.com/?q=a\"b\\c");
        assert!(p.is_ok());
        let text = p.unwrap_or_default();
        assert!(text.contains(r#"a\"b\\c"#));
    }
}
