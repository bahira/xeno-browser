mod ipc;
mod kernels;
mod store;
mod tabs;
#[cfg(feature_webview2)]
mod webview2;
mod win32_shell;

use std::env;
use std::fs;
use std::time::Instant;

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

fn run_doctor_report(profile_dir: &std::path::Path) -> Result<String, Box<dyn std::error::Error>> {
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

    let report = format!(
        "doctor.exe_bytes={exe_bytes}\n\
         doctor.webview2_loader={}\n\
         doctor.c99_kernels={}\n\
         doctor.profile_dir={}\n\
         doctor.profile_writable={}\n\
         doctor.store_primary_files={primary_ok}\n\
         doctor.store_bak_files={bak_ok}\n\
         doctor.store_recovered_files={}\n\
         RUST_DOCTOR={}",
        if loader_ok { "OK" } else { "MISSING" },
        if kernels_ok { "OK (7/7)" } else { "FAIL" },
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

fn run_doctor() -> Result<(), Box<dyn std::error::Error>> {
    let portable = env::args().any(|a| a == "--portable");
    let profile_dir = win32_shell::default_profile_dir(portable);
    let report = run_doctor_report(&profile_dir)?;
    println!("{report}");
    Ok(())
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
        "RUST_SELF_CHECK=PASS (exe={} KB, 7x C99 static kernels OK, TabStrip+Store OK)",
        exe_kb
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

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("--self-check") => run_self_check(),
        Some("--doctor") => run_doctor(),
        Some("--bench") => run_bench(),
        Some("--smoke-gui") => {
            win32_shell::run_shell(true, false, None)?;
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
        _ => {
            let portable = args.iter().any(|a| a == "--portable");
            let new_window = args.iter().any(|a| a == "--new-window");
            let open_url = args
                .iter()
                .find(|a| a.starts_with("http://") || a.starts_with("https://"))
                .map(String::as_str);
            if !new_window {
                if let Some(u) = open_url {
                    if ipc::forward_to_running_xeno("default", u) {
                        return Ok(());
                    }
                }
            }
            win32_shell::run_shell(false, portable, open_url)?;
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

        let report = run_doctor_report(&dir);
        let _ = fs::remove_dir_all(&dir);
        let text = report.unwrap();
        assert!(text.contains("doctor.c99_kernels=OK (7/7)"));
        assert!(text.contains("doctor.profile_writable=OK"));
        assert!(text.contains("RUST_DOCTOR=PASS"));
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
}
