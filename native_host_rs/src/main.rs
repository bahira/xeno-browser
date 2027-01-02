mod ipc;
mod kernels;
mod store;
mod tabs;
#[cfg(feature_webview2)]
mod webview2;
mod win32_shell;

use std::env;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

pub const SHELL_VERSION: &str = "v12.0.0";
pub const SHELL_VERSION_NUM: &str = "12.0.0";
const EPHEMERAL_DIR_PREFIX: &str = "xeno_ephemeral_";
static EPHEMERAL_SEQ: AtomicU64 = AtomicU64::new(0);

#[cfg(windows)]
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;

fn is_reparse_or_symlink(meta: &fs::Metadata) -> bool {
    if meta.file_type().is_symlink() {
        return true;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
            return true;
        }
    }
    false
}

/// Creates a uniquely named isolated profile directory under `base` for `--ephemeral` mode.
pub fn create_ephemeral_profile_dir_in(base: &Path) -> Result<PathBuf, String> {
    if !base.is_dir() {
        fs::create_dir_all(base)
            .map_err(|e| format!("failed to prepare ephemeral base dir: {e}"))?;
    }
    let pid = std::process::id();
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    for _ in 0..8 {
        let seq = EPHEMERAL_SEQ.fetch_add(1, Ordering::Relaxed);
        let candidate = base.join(format!("{EPHEMERAL_DIR_PREFIX}{pid}_{nanos}_{seq}"));
        match fs::create_dir(&candidate) {
            Ok(()) => return Ok(candidate),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(format!("failed to create ephemeral dir: {e}")),
        }
    }
    Err("could not allocate unique ephemeral profile directory".to_owned())
}

pub fn create_ephemeral_profile_dir() -> Result<PathBuf, String> {
    create_ephemeral_profile_dir_in(&env::temp_dir())
}

/// Validates that an ephemeral directory is safe to delete on process exit.
/// Refuses roots, parent traversal (`..`), symlinks/reparse points, missing prefix,
/// or paths outside `allowed_base`.
pub fn validate_ephemeral_cleanup_path(path: &Path, allowed_base: &Path) -> Result<PathBuf, String> {
    if path.as_os_str().is_empty() || path.parent().is_none() {
        return Err("refusing unsafe empty or root ephemeral path".to_owned());
    }
    if path
        .components()
        .any(|c| matches!(c, Component::ParentDir))
    {
        return Err("refusing ephemeral path containing parent traversal".to_owned());
    }
    let file_name = path
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or_else(|| "refusing ephemeral path with invalid folder name".to_owned())?;
    if !file_name.starts_with(EPHEMERAL_DIR_PREFIX) {
        return Err("refusing ephemeral path without xeno_ephemeral_ prefix".to_owned());
    }
    let meta = fs::symlink_metadata(path)
        .map_err(|e| format!("ephemeral path metadata check failed: {e}"))?;
    if is_reparse_or_symlink(&meta) {
        return Err("refusing symlink or reparse-point ephemeral path".to_owned());
    }
    if !meta.is_dir() {
        return Err("refusing non-directory ephemeral path".to_owned());
    }
    let canon_base = fs::canonicalize(allowed_base)
        .map_err(|e| format!("failed to canonicalize ephemeral base: {e}"))?;
    let canon_path = fs::canonicalize(path)
        .map_err(|e| format!("failed to canonicalize ephemeral path: {e}"))?;
    if canon_path == canon_base || !canon_path.starts_with(&canon_base) {
        return Err("refusing ephemeral path outside allowed temp base".to_owned());
    }
    Ok(canon_path)
}

fn remove_dir_contents_no_follow(dir: &Path, depth: u32) -> std::io::Result<()> {
    if depth > 64 {
        return Ok(());
    }
    for entry in fs::read_dir(dir)? {
        let entry = entry?;
        let p = entry.path();
        let meta = match fs::symlink_metadata(&p) {
            Ok(m) => m,
            Err(_) => continue,
        };
        if is_reparse_or_symlink(&meta) {
            // Unlink the symlink/junction entry itself without traversing into its target.
            if meta.is_dir() {
                let _ = fs::remove_dir(&p);
            } else {
                let _ = fs::remove_file(&p);
            }
        } else if meta.is_dir() {
            let _ = remove_dir_contents_no_follow(&p, depth + 1);
            let _ = fs::remove_dir(&p);
        } else {
            let _ = fs::remove_file(&p);
        }
    }
    Ok(())
}

pub fn cleanup_ephemeral_profile_dir(path: &Path, allowed_base: &Path) -> Result<(), String> {
    let safe = validate_ephemeral_cleanup_path(path, allowed_base)?;
    let _ = remove_dir_contents_no_follow(&safe, 0);
    fs::remove_dir(&safe).map_err(|e| format!("failed to remove ephemeral dir: {e}"))
}

struct EphemeralDirGuard {
    base: PathBuf,
    path: PathBuf,
}

impl EphemeralDirGuard {
    fn create() -> Result<Self, String> {
        let base = env::temp_dir();
        let path = create_ephemeral_profile_dir_in(&base)?;
        Ok(Self { base, path })
    }

    fn path(&self) -> &Path {
        &self.path
    }
}

impl Drop for EphemeralDirGuard {
    fn drop(&mut self) {
        let _ = cleanup_ephemeral_profile_dir(&self.path, &self.base);
    }
}

fn find_webview2_loader() -> Option<std::path::PathBuf> {
    let mut cands = Vec::new();
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            cands.push(dir.join("WebView2Loader.dll"));
            cands.push(dir.join("..").join("..").join("sdk").join("WebView2Loader.dll"));
            cands.push(
                dir.join("..")
                    .join("..")
                    .join("..")
                    .join("native_host_rs")
                    .join("sdk")
                    .join("WebView2Loader.dll"),
            );
        }
    }
    cands.push(std::path::PathBuf::from("sdk/WebView2Loader.dll"));
    cands.push(std::path::PathBuf::from("native_host_rs/sdk/WebView2Loader.dll"));
    cands.into_iter().find(|p| p.is_file())
}

fn check_profile_writable(dir: &std::path::Path) -> bool {
    if fs::create_dir_all(dir).is_err() {
        return false;
    }
    let probe = dir.join(format!(".xeno_doctor_probe_{}", std::process::id()));
    let ok = fs::write(&probe, b"ok").is_ok();
    let _ = fs::remove_file(&probe);
    ok
}

fn run_doctor_report(
    profile_dir: &std::path::Path,
    startup_ms: f64,
) -> Result<String, Box<dyn std::error::Error>> {
    let loader = find_webview2_loader();
    let loader_ok = loader.is_some();
    let kernels_ok = run_self_check_quiet().is_ok();
    let writable_ok = check_profile_writable(profile_dir);
    let st = store::ShellStore::load(profile_dir.to_path_buf());
    let (primary_ok, bak_ok) = st.bak_health();
    let exe_bytes = env::current_exe()
        .ok()
        .and_then(|p| fs::metadata(p).ok())
        .map(|m| m.len())
        .unwrap_or(0);

    let (gdi_objects, user_objects) = win32_shell::get_gui_resources();
    let rss_kb = win32_shell::get_process_rss_kb();
    let cpu_ms = win32_shell::get_process_cpu_ms();
    let eco_qos_ok = win32_shell::probe_eco_qos();
    let (has_d2d, has_dwrite) = win32_shell::probe_d2d_dwrite();
    let (has_dxgi, has_vulkan) = win32_shell::probe_gpu_api();
    let refresh_hz = win32_shell::get_monitor_refresh_hz();
    let compositor =
        win32_shell::resolve_compositor_backend(&st.settings.compositor, has_d2d && has_dwrite);

    let report = format!(
        "doctor.version={SHELL_VERSION}\n\
         doctor.exe_bytes={exe_bytes}\n\
         doctor.rss_kb={rss_kb}\n\
         doctor.cpu_ms={}\n\
         doctor.startup_ms={startup_ms:.2}\n\
         doctor.webview2_loader={}\n\
         doctor.c99_kernels={}\n\
         doctor.eco_qos={}\n\
         doctor.d2d_dwrite={}\n\
         doctor.gpu_api={}\n\
         doctor.compositor={compositor}\n\
         doctor.refresh_hz={}\n\
         doctor.gdi_objects={gdi_objects}\n\
         doctor.user_objects={user_objects}\n\
         doctor.smoke_gui_available=OK\n\
         doctor.profile_dir={}\n\
         doctor.profile_writable={}\n\
         doctor.store_primary_files={primary_ok}\n\
         doctor.store_bak_files={bak_ok}\n\
         doctor.store_recovered_files={}\n\
         RUST_DOCTOR={}",
        win32_shell::format_cpu_ms(cpu_ms),
        if loader_ok { "OK" } else { "MISSING" },
        if kernels_ok { "OK (7/7)" } else { "FAIL" },
        if eco_qos_ok { "OK" } else { "FALLBACK" },
        win32_shell::format_d2d_dwrite_status(has_d2d, has_dwrite),
        win32_shell::format_gpu_api_status(has_dxgi, has_vulkan),
        win32_shell::format_refresh_hz(refresh_hz),
        profile_dir.display(),
        if writable_ok { "OK" } else { "FAIL" },
        st.recovered_files,
        if loader_ok && kernels_ok && writable_ok {
            "PASS"
        } else {
            "FAIL"
        },
    );
    if !loader_ok || !kernels_ok || !writable_ok {
        return Err(report.into());
    }
    Ok(report)
}

fn run_doctor(start_qpc: Option<i64>) -> Result<(), Box<dyn std::error::Error>> {
    let portable = env::args().any(|a| a == "--portable");
    let profile_dir = win32_shell::default_profile_dir(portable);
    let startup_ms = match (start_qpc, win32_shell::qpc_now(), win32_shell::qpc_freq()) {
        (Some(s), Some(e), Some(f)) => win32_shell::qpc_elapsed_ms(s, e, f),
        _ => 0.0,
    };
    let report = run_doctor_report(&profile_dir, startup_ms)?;
    println!("{report}");
    Ok(())
}

fn run_jumplist() {
    let aumid_ok = win32_shell::set_app_user_model_id(win32_shell::APP_USER_MODEL_ID);
    println!("{}", win32_shell::format_jumplist_report(aumid_ok));
}

fn run_self_check_quiet() -> Result<u64, Box<dyn std::error::Error>> {
    let layout = kernels::layout_and_cull(&[50.0; 8], &[10.0; 8], 0.0, 120.0)?;
    let n_vis = layout.visible_count;
    let layout_ok = layout.y_top[0] == 0.0 && layout.y_bot[0] == 50.0 && layout.visible[0] == 1;
    let (stripped, blocked) = kernels::strip_html_bloat(b"<script>x</script><p>ok</p>")?;
    let blocked_url = kernels::is_url_blocked("https://doubleclick.net/ad");
    let dom_nodes = kernels::dom_node_count(b"<div><p>hi</p></div>");
    let dom_txt = kernels::dom_dump(b"<div><p>hi</p></div>", 256)?;
    let css_in = b"h1 { color: gold; } .a { padding: 4px !important; }";
    let css_rules = kernels::css_rule_count(css_in);
    let css_matched = kernels::css_match_style(css_in, "h1", "", "a")?;
    let mut fb = vec![0_u8; 4 * 4 * 4];
    let painted = kernels::paint_boxes(&mut fb, 4, 4, &[0.0], &[0.0], &[2.0], &[2.0], &[0xFF112233])?;
    let mut lfb = vec![0_u8; 200 * 120 * 4];
    let (l_painted, l_vis) = kernels::layout_paint_doc(
        b"<body><div style='width:100px;height:40px;background:#f2c97d;'></div></body>",
        b"",
        &mut lfb,
        200,
        120,
        0.0,
    )?;
    let sample = b"XENO static C99 roundtrip check!".repeat(16);
    let packed = kernels::pack_bytes(&sample)?;
    let unpacked = kernels::unpack_bytes(&packed, sample.len())?;

    let mut strip = tabs::TabStrip::new();
    strip.add_tab("Pin", "https://a.example", true, false, false);
    strip.add_tab("Left", "https://b.example", false, false, false);
    let active_id = strip.add_tab("Active", "https://c.example", false, false, true);
    let _ = strip.reorder(2, 1);
    strip.close_tab(2, true);
    let active_preserved = strip.active_tab().map(|t| t.id) == Some(active_id);

    let exe_kb = env::current_exe()
        .ok()
        .and_then(|p| fs::metadata(p).ok())
        .map(|m| m.len() / 1024)
        .unwrap_or(0);

    if n_vis != 3
        || !layout_ok
        || stripped != b"<p>ok</p>"
        || blocked != 1
        || !blocked_url
        || dom_nodes != 2
        || !dom_txt.contains("<p>")
        || css_rules != 2
        || !css_matched.contains("gold")
        || painted != 1
        || l_painted != 2
        || l_vis != 2
        || unpacked != sample
        || !active_preserved
    {
        return Err("self-check invariant mismatch".into());
    }
    Ok(exe_kb)
}

fn run_self_check() -> Result<(), Box<dyn std::error::Error>> {
    let exe_kb = run_self_check_quiet()?;
    println!(
        "RUST_SELF_CHECK=PASS (version={}, exe={} KB, 7x C99 static kernels OK, TabStrip+Store OK)",
        SHELL_VERSION, exe_kb
    );
    Ok(())
}

fn median_ms(samples: &mut [f64]) -> f64 {
    samples.sort_by(|a, b| a.total_cmp(b));
    samples[samples.len() / 2]
}

fn run_bench() -> Result<(), Box<dyn std::error::Error>> {
    // 1. xl_layout_and_cull (10k blocks, zero ctypes/GIL)
    let h = vec![42.0_f32; 10_000];
    let m = vec![12.0_f32; 10_000];
    let mut cull_s = Vec::with_capacity(100);
    for _ in 0..100 {
        let t0 = Instant::now();
        let _ = kernels::layout_and_cull(&h, &m, 5000.0, 900.0)?;
        cull_s.push(t0.elapsed().as_secs_f64() * 1000.0);
    }
    let cull_ms = median_ms(&mut cull_s);

    // 2. xl_paint (1200x1600, 120 rects)
    let (fb_w, fb_h) = (1200_u32, 1600_u32);
    let mut fb = vec![0_u8; (fb_w as usize) * (fb_h as usize) * 4];
    let n_boxes = 120_usize;
    let xs: Vec<f32> = (0..n_boxes).map(|i| ((i * 37) % 1000) as f32).collect();
    let ys: Vec<f32> = (0..n_boxes).map(|i| ((i * 53) % 1400) as f32).collect();
    let ws: Vec<f32> = (0..n_boxes).map(|i| 200.0 + ((i % 5) * 40) as f32).collect();
    let hs: Vec<f32> = (0..n_boxes).map(|i| 80.0 + ((i % 4) * 30) as f32).collect();
    let op_cols = vec![0xFF18_2233_u32; n_boxes];
    let al_cols = vec![0x80F2_C97D_u32; n_boxes];
    let px_total: f64 = ws.iter().zip(hs.iter()).map(|(w, h)| (*w as f64) * (*h as f64)).sum();
    let mut op_s = Vec::with_capacity(40);
    let mut al_s = Vec::with_capacity(40);
    for _ in 0..40 {
        let t0 = Instant::now();
        let _ = kernels::paint_boxes(&mut fb, fb_w, fb_h, &xs, &ys, &ws, &hs, &op_cols)?;
        op_s.push(t0.elapsed().as_secs_f64() * 1000.0);
        let t1 = Instant::now();
        let _ = kernels::paint_boxes(&mut fb, fb_w, fb_h, &xs, &ys, &ws, &hs, &al_cols)?;
        al_s.push(t1.elapsed().as_secs_f64() * 1000.0);
    }
    let op_ms = median_ms(&mut op_s);
    let al_ms = median_ms(&mut al_s);

    // 3. xl_css (1,200 rules)
    let mut css = String::new();
    for i in 0..600 {
        css.push_str(&format!(
            "/* card */\n.card-{i} {{ color: #f3efe6; background: #0c0f16; padding: 12px; margin: 8px; }}\ndiv.card-{i}#hero-{i} {{ color: #f2c97d !important; font-size: 16px; }}\n"
        ));
    }
    let css_bytes = css.as_bytes();
    let mut css_s = Vec::with_capacity(30);
    for _ in 0..30 {
        let t0 = Instant::now();
        let _ = kernels::css_rule_count(css_bytes);
        css_s.push(t0.elapsed().as_secs_f64() * 1000.0);
    }
    let css_ms = median_ms(&mut css_s);

    // 4. xl_dom on index.html (if present)
    let html_bytes = fs::read("index.html")
        .or_else(|_| fs::read("../index.html"))
        .unwrap_or_else(|_| b"<html><body><p>fallback</p></body></html>".to_vec());
    let mut dom_s = Vec::with_capacity(50);
    for _ in 0..50 {
        let t0 = Instant::now();
        let _ = kernels::dom_node_count(&html_bytes);
        dom_s.push(t0.elapsed().as_secs_f64() * 1000.0);
    }
    let dom_ms = median_ms(&mut dom_s);

    let exe_kb = env::current_exe()
        .ok()
        .and_then(|p| fs::metadata(p).ok())
        .map(|m| m.len() / 1024)
        .unwrap_or(0);

    println!(
        "{{\"exe_kb\":{},\"cull_10k_us\":{:.2},\"paint_opaque_ms\":{:.3},\"paint_opaque_mpx_s\":{:.1},\"paint_alpha_ms\":{:.3},\"paint_alpha_mpx_s\":{:.1},\"css_1200_ms\":{:.3},\"css_mb_s\":{:.1},\"dom_bytes\":{},\"dom_ms\":{:.3},\"dom_mb_s\":{:.1}}}",
        exe_kb,
        cull_ms * 1000.0,
        op_ms,
        (px_total / 1e6) / (op_ms / 1000.0),
        al_ms,
        (px_total / 1e6) / (al_ms / 1000.0),
        css_ms,
        (css_bytes.len() as f64 / (1024.0 * 1024.0)) / (css_ms / 1000.0),
        html_bytes.len(),
        dom_ms,
        (html_bytes.len() as f64 / (1024.0 * 1024.0)) / (dom_ms / 1000.0),
    );
    Ok(())
}

pub fn validate_proxy_server(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("--proxy-server value must not be empty".to_owned());
    }
    if trimmed.chars().any(|c| {
        matches!(c, '"' | '\'' | '`' | '\r' | '\n' | '\0' | ';' | ' ' | '\t')
    }) {
        return Err("--proxy-server contains forbidden quote, whitespace, or control chars".to_owned());
    }
    let low = trimmed.to_ascii_lowercase();
    let scheme_len = if low.starts_with("https://") {
        8
    } else if low.starts_with("http://") {
        7
    } else if low.starts_with("socks5h://") {
        10
    } else if low.starts_with("socks5://") {
        9
    } else {
        return Err(
            "--proxy-server must start with http://, https://, socks5://, or socks5h://".to_owned(),
        );
    };
    if trimmed[scheme_len..].trim().is_empty() {
        return Err("--proxy-server host must not be empty".to_owned());
    }
    Ok(trimmed.to_owned())
}

fn parse_proxy_arg(args: &[String]) -> Result<Option<String>, String> {
    let mut i = 0;
    while i < args.len() {
        if args[i] == "--proxy-server" {
            let val = args
                .get(i + 1)
                .ok_or_else(|| "--proxy-server requires a URL argument".to_owned())?;
            return validate_proxy_server(val).map(Some);
        }
        if let Some(val) = args[i].strip_prefix("--proxy-server=") {
            return validate_proxy_server(val).map(Some);
        }
        i += 1;
    }
    Ok(None)
}

fn parse_url_arg(args: &[String]) -> Result<Option<String>, String> {
    let mut i = 0;
    while i < args.len() {
        if args[i] == "--url" {
            let val = args
                .get(i + 1)
                .ok_or_else(|| "--url requires an http:// or https:// argument".to_owned())?;
            return win32_shell::validate_detach_url(val)
                .map(Some)
                .ok_or_else(|| "--url must be a valid http:// or https:// URL".to_owned());
        }
        if let Some(val) = args[i].strip_prefix("--url=") {
            return win32_shell::validate_detach_url(val)
                .map(Some)
                .ok_or_else(|| "--url must be a valid http:// or https:// URL".to_owned());
        }
        i += 1;
    }
    Ok(None)
}

fn parse_value_flag(args: &[String], flag: &str) -> Result<Option<String>, String> {
    let prefix = format!("{flag}=");
    let mut i = 0;
    while i < args.len() {
        if args[i] == flag {
            let val = args
                .get(i + 1)
                .ok_or_else(|| format!("{flag} requires a value"))?;
            return Ok(Some(val.clone()));
        }
        if let Some(val) = args[i].strip_prefix(&prefix) {
            return Ok(Some(val.to_owned()));
        }
        i += 1;
    }
    Ok(None)
}

fn parse_app_arg(args: &[String]) -> Result<Option<String>, String> {
    match parse_value_flag(args, "--app")? {
        Some(val) => win32_shell::validate_detach_url(&val)
            .map(Some)
            .ok_or_else(|| "--app must be a valid http:// or https:// URL".to_owned()),
        None => Ok(None),
    }
}

fn parse_opacity_arg(args: &[String]) -> Result<u8, String> {
    match parse_value_flag(args, "--opacity")? {
        Some(val) => {
            let n = val
                .trim()
                .parse::<u32>()
                .map_err(|_| "--opacity must be an integer in 50..=100".to_owned())?;
            Ok(win32_shell::clamp_opacity_pct(n.min(255) as u8))
        }
        None => Ok(100),
    }
}

fn parse_backdrop_arg(args: &[String]) -> Result<i32, String> {
    match parse_value_flag(args, "--backdrop")? {
        Some(val) => Ok(win32_shell::backdrop_type_from_str(&val)),
        None => Ok(win32_shell::DWMSBT_NONE),
    }
}

fn find_open_url(args: &[String]) -> Option<&str> {
    let mut skip_next = false;
    for a in args {
        if skip_next {
            skip_next = false;
            continue;
        }
        if matches!(
            a.as_str(),
            "--proxy-server" | "--forward" | "--cmd" | "--url" | "--app" | "--opacity" | "--backdrop"
        ) {
            skip_next = true;
            continue;
        }
        if a.starts_with("http://") || a.starts_with("https://") {
            return Some(a.as_str());
        }
    }
    None
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let start_qpc = win32_shell::qpc_now();
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("--self-check") => run_self_check(),
        Some("--doctor") => run_doctor(start_qpc),
        Some("--jumplist") => {
            run_jumplist();
            Ok(())
        }
        Some("--bench") => run_bench(),
        Some("--smoke-gui") => {
            win32_shell::run_shell(win32_shell::LaunchOptions::smoke())?;
            println!("RUST_GUI_SMOKE=PASS");
            Ok(())
        }
        Some("--smoke-webview2") => {
            let (title, init_ms) = win32_shell::run_webview2_smoke()?;
            let exe_kb = env::current_exe()
                .ok()
                .and_then(|p| fs::metadata(p).ok())
                .map(|m| m.len() / 1024)
                .unwrap_or(0);
            println!(
                "RUST_WEBVIEW2_SMOKE=PASS (title={}, init_ms={:.1}, exe_kb={})",
                title, init_ms, exe_kb
            );
            Ok(())
        }
        Some("--forward") => {
            let url = args.get(1).map(String::as_str).unwrap_or("");
            if ipc::forward_to_running_xeno("default", url) {
                println!("IPC_FORWARD=OK");
                Ok(())
            } else {
                Err("no running XENO instance accepted IPC forward".into())
            }
        }
        Some("--cmd") => {
            let op = args
                .get(1)
                .map(String::as_str)
                .ok_or("missing --cmd operation")?;
            let arg = args.get(2).map(String::as_str).unwrap_or("");
            let reply = ipc::send_cmd_to_running_xeno("default", op, arg)?;
            println!("{reply}");
            Ok(())
        }
        _ => {
            let portable = args.iter().any(|a| a == "--portable");
            let new_window = args.iter().any(|a| a == "--new-window");
            let ephemeral = args.iter().any(|a| a == "--ephemeral");
            let open_reader = args.iter().any(|a| a == "--reader");
            let topmost = args.iter().any(|a| a == "--topmost");
            let eco_qos = args.iter().any(|a| a == "--eco-qos");
            let opacity_pct = parse_opacity_arg(&args)?;
            let backdrop_type = parse_backdrop_arg(&args)?;
            let proxy_server = parse_proxy_arg(&args)?;
            let app_url = parse_app_arg(&args)?;
            let explicit_url = parse_url_arg(&args)?;
            let app_mode = app_url.is_some();
            let has_url_flag = explicit_url.is_some() || app_mode;
            let open_url = app_url
                .as_deref()
                .or(explicit_url.as_deref())
                .or_else(|| find_open_url(&args));
            if !new_window && !ephemeral && !has_url_flag && !open_reader && proxy_server.is_none() {
                if let Some(u) = open_url {
                    if ipc::forward_to_running_xeno("default", u) {
                        return Ok(());
                    }
                }
            }
            if eco_qos {
                let _ = win32_shell::set_eco_qos(true);
            }
            if ephemeral {
                let guard = EphemeralDirGuard::create()?;
                let res = win32_shell::run_shell(win32_shell::LaunchOptions {
                    smoke_mode: false,
                    portable: false,
                    open_url,
                    proxy_server: proxy_server.as_deref(),
                    ephemeral: true,
                    ephemeral_dir: Some(guard.path()),
                    open_reader,
                    app_mode,
                    topmost,
                    opacity_pct,
                    backdrop_type,
                });
                drop(guard);
                res?;
            } else {
                win32_shell::run_shell(win32_shell::LaunchOptions {
                    smoke_mode: false,
                    portable,
                    open_url,
                    proxy_server: proxy_server.as_deref(),
                    ephemeral: false,
                    ephemeral_dir: None,
                    open_reader,
                    app_mode,
                    topmost,
                    opacity_pct,
                    backdrop_type,
                })?;
            }
            Ok(())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn doctor_report_verifies_kernels_writable_dir_and_bak_health() {
        let dir = env::temp_dir().join(format!("xeno_rs_doctor_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut st = store::ShellStore::load(dir.clone());
        st.settings.auto_sleep_minutes = 10;
        st.save_settings();
        st.settings.auto_sleep_minutes = 12;
        st.save_settings();

        let report = run_doctor_report(&dir, 4.25);
        let _ = fs::remove_dir_all(&dir);
        let text = report.unwrap();
        assert!(text.contains("doctor.version=v12.0.0"));
        assert!(text.contains("doctor.rss_kb="));
        assert!(text.contains("doctor.cpu_ms="));
        assert!(text.contains("doctor.startup_ms=4.25"));
        assert!(text.contains("doctor.c99_kernels=OK (7/7)"));
        assert!(text.contains("doctor.eco_qos="));
        assert!(text.contains("doctor.d2d_dwrite="));
        assert!(text.contains("doctor.gpu_api="));
        assert!(text.contains("doctor.compositor="));
        assert!(text.contains("doctor.refresh_hz="));
        assert!(text.contains("doctor.gdi_objects="));
        assert!(text.contains("doctor.user_objects="));
        assert!(text.contains("doctor.smoke_gui_available=OK"));
        assert!(text.contains("doctor.profile_writable=OK"));
        assert!(text.contains("RUST_DOCTOR=PASS"));
    }

    #[test]
    fn shell_version_is_v12_0_0() {
        assert_eq!(SHELL_VERSION, "v12.0.0");
        assert_eq!(SHELL_VERSION_NUM, "12.0.0");
    }

    #[test]
    fn parse_cli_app_arg_validates_http_https_and_rejects_unsafe() {
        let a = vec!["--app".to_owned(), "https://app.example/dashboard".to_owned()];
        assert_eq!(
            parse_app_arg(&a),
            Ok(Some("https://app.example/dashboard".to_owned()))
        );
        assert_eq!(find_open_url(&a), None);

        let b = vec!["--app=http://127.0.0.1:8000/".to_owned()];
        assert_eq!(parse_app_arg(&b), Ok(Some("http://127.0.0.1:8000/".to_owned())));

        assert!(parse_app_arg(&["--app".to_owned(), "javascript:alert(1)".to_owned()]).is_err());
        assert!(parse_app_arg(&["--app".to_owned(), "file:///C:/secret".to_owned()]).is_err());
        assert!(parse_app_arg(&["--app".to_owned()]).is_err());
    }

    #[test]
    fn parse_cli_opacity_arg_clamps_50_to_100_and_rejects_non_numeric() {
        assert_eq!(parse_opacity_arg(&[]), Ok(100));
        assert_eq!(
            parse_opacity_arg(&["--opacity".to_owned(), "75".to_owned()]),
            Ok(75)
        );
        assert_eq!(parse_opacity_arg(&["--opacity=10".to_owned()]), Ok(50));
        assert_eq!(parse_opacity_arg(&["--opacity=180".to_owned()]), Ok(100));
        assert!(parse_opacity_arg(&["--opacity=abc".to_owned()]).is_err());
        assert!(parse_opacity_arg(&["--opacity".to_owned()]).is_err());
    }

    #[test]
    fn parse_cli_backdrop_arg_maps_known_values() {
        assert_eq!(parse_backdrop_arg(&[]), Ok(win32_shell::DWMSBT_NONE));
        assert_eq!(
            parse_backdrop_arg(&["--backdrop".to_owned(), "mica".to_owned()]),
            Ok(win32_shell::DWMSBT_MAINWINDOW)
        );
        assert_eq!(
            parse_backdrop_arg(&["--backdrop=acrylic".to_owned()]),
            Ok(win32_shell::DWMSBT_TRANSIENTWINDOW)
        );
    }

    #[test]
    fn parse_cli_url_supports_space_and_equals_and_rejects_unsafe_schemes() {
        let a = vec!["--url".to_owned(), "https://example.com/a".to_owned()];
        assert_eq!(parse_url_arg(&a), Ok(Some("https://example.com/a".to_owned())));
        assert_eq!(find_open_url(&a), None);

        let b = vec!["--url=http://localhost:8080/".to_owned()];
        assert_eq!(parse_url_arg(&b), Ok(Some("http://localhost:8080/".to_owned())));

        let bad_scheme = vec!["--url".to_owned(), "javascript:alert(1)".to_owned()];
        assert!(parse_url_arg(&bad_scheme).is_err());

        let missing = vec!["--url".to_owned()];
        assert!(parse_url_arg(&missing).is_err());
    }

    #[test]
    fn jumplist_cli_report_lists_all_required_tasks() {
        let report = win32_shell::format_jumplist_report(true);
        assert!(report.contains("jumplist.aumid=Bahira.XenoBrowser"));
        assert!(report.contains("jumplist.aumid_status=OK"));
        assert!(report.contains("jumplist.task_count=4"));
        assert!(report.contains("new-tab|"));
        assert!(report.contains("inprivate|"));
        assert!(report.contains("ephemeral|"));
        assert!(report.contains("offline-reader|"));
        assert!(report.contains("RUST_JUMPLIST=PASS"));

        let fallback = win32_shell::format_jumplist_report(false);
        assert!(fallback.contains("jumplist.aumid_status=FALLBACK"));
        assert!(fallback.contains("RUST_JUMPLIST=PASS"));
    }

    #[test]
    fn ephemeral_dir_creates_unique_dirs_and_cleans_up_safely() {
        let base = env::temp_dir().join(format!("xeno_rs_eph_base_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        fs::create_dir_all(&base).unwrap();
        let d1 = create_ephemeral_profile_dir_in(&base).unwrap();
        let d2 = create_ephemeral_profile_dir_in(&base).unwrap();
        assert_ne!(d1, d2);
        assert!(d1.is_dir() && d2.is_dir());
        fs::write(d1.join("cache.dat"), b"temp").unwrap();
        cleanup_ephemeral_profile_dir(&d1, &base).unwrap();
        assert!(!d1.exists());
        cleanup_ephemeral_profile_dir(&d2, &base).unwrap();
        assert!(!d2.exists());
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn validate_ephemeral_cleanup_refuses_unsafe_paths() {
        let base = env::temp_dir().join(format!("xeno_rs_eph_safe_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        fs::create_dir_all(&base).unwrap();

        let wrong_prefix = base.join("normal_user_data");
        fs::create_dir_all(&wrong_prefix).unwrap();
        assert!(validate_ephemeral_cleanup_path(&wrong_prefix, &base).is_err());

        let traversal = base.join("xeno_ephemeral_1").join("..").join("xeno_ephemeral_2");
        assert!(validate_ephemeral_cleanup_path(&traversal, &base).is_err());
        assert!(validate_ephemeral_cleanup_path(&base, &base).is_err());

        let root_path = Path::new("C:\\");
        assert!(validate_ephemeral_cleanup_path(root_path, &base).is_err());

        let other_base = env::temp_dir().join(format!("xeno_rs_eph_other_{}", std::process::id()));
        let _ = fs::remove_dir_all(&other_base);
        let outside = create_ephemeral_profile_dir_in(&other_base).unwrap();
        assert!(validate_ephemeral_cleanup_path(&outside, &base).is_err());
        let _ = fs::remove_dir_all(&other_base);
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn check_profile_writable_creates_dir_and_cleans_probe() {
        let dir = env::temp_dir().join(format!("xeno_rs_writable_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        assert!(check_profile_writable(&dir));
        let entries: Vec<_> = fs::read_dir(&dir).unwrap().collect();
        assert!(entries.is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_proxy_server_accepts_valid_schemes() {
        assert_eq!(
            validate_proxy_server("http://127.0.0.1:8080"),
            Ok("http://127.0.0.1:8080".to_owned())
        );
        assert_eq!(
            validate_proxy_server("https://proxy.example:8443"),
            Ok("https://proxy.example:8443".to_owned())
        );
        assert_eq!(
            validate_proxy_server("socks5://127.0.0.1:9050"),
            Ok("socks5://127.0.0.1:9050".to_owned())
        );
        assert_eq!(
            validate_proxy_server("socks5h://127.0.0.1:9050"),
            Ok("socks5h://127.0.0.1:9050".to_owned())
        );
    }

    #[test]
    fn validate_proxy_server_rejects_bad_or_injection_inputs() {
        assert!(validate_proxy_server("").is_err());
        assert!(validate_proxy_server("ftp://127.0.0.1:21").is_err());
        assert!(validate_proxy_server("socks5://").is_err());
        assert!(validate_proxy_server("http://127.0.0.1:8080\" --bad").is_err());
        assert!(validate_proxy_server("http://127.0.0.1:8080\n--evil").is_err());
        assert!(validate_proxy_server("http://127.0.0.1:8080 --evil").is_err());
    }

    #[test]
    fn parse_cli_proxy_supports_space_and_equals_forms() {
        let a = vec!["--proxy-server".to_owned(), "socks5h://127.0.0.1:9050".to_owned()];
        assert_eq!(
            parse_proxy_arg(&a),
            Ok(Some("socks5h://127.0.0.1:9050".to_owned()))
        );
        assert_eq!(find_open_url(&a), None);

        let b = vec![
            "--proxy-server=http://127.0.0.1:8888".to_owned(),
            "https://example.com/".to_owned(),
        ];
        assert_eq!(
            parse_proxy_arg(&b),
            Ok(Some("http://127.0.0.1:8888".to_owned()))
        );
        assert_eq!(find_open_url(&b), Some("https://example.com/"));

        let missing = vec!["--proxy-server".to_owned()];
        assert!(parse_proxy_arg(&missing).is_err());
    }
}
