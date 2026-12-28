use std::env;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    println!("cargo::rustc-check-cfg=cfg(feature_webview2)");

    let manifest_dir = match env::var("CARGO_MANIFEST_DIR") {
        Ok(val) => PathBuf::from(val),
        Err(err) => panic!("CARGO_MANIFEST_DIR missing: {err}"),
    };
    let out_dir = match env::var("OUT_DIR") {
        Ok(val) => PathBuf::from(val),
        Err(err) => panic!("OUT_DIR missing: {err}"),
    };
    let kernels_dir = manifest_dir.join("..").join("kernels");
    let sdk_dir = manifest_dir.join("sdk");
    let c_src_dir = manifest_dir.join("c_src");

    let sources = [
        "xl_browser_runtime.c",
        "xl_html_shield.c",
        "xeno_media_codec.c",
        "xl_dom.c",
        "xl_paint.c",
        "xl_css.c",
        "xl_layout.c",
    ];

    println!("cargo:rerun-if-changed={}", kernels_dir.join("xeno_kernels.h").display());
    println!("cargo:rerun-if-changed={}", kernels_dir.join("html_entities.inc").display());

    let mut objects = Vec::with_capacity(sources.len() + 1);
    for src_name in sources {
        let src_path = kernels_dir.join(src_name);
        println!("cargo:rerun-if-changed={}", src_path.display());

        let stem = src_name.trim_end_matches(".c");
        let obj_path = out_dir.join(format!("{stem}.o"));
        let status = Command::new("gcc")
            .args([
                "-O3",
                "-std=c99",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wmissing-prototypes",
                "-I",
            ])
            .arg(&kernels_dir)
            .arg("-c")
            .arg(&src_path)
            .arg("-o")
            .arg(&obj_path)
            .status()
            .unwrap_or_else(|e| panic!("Failed to spawn gcc for {src_name}: {e}"));
        if !status.success() {
            panic!("gcc failed on {src_name} with status {status}");
        }
        objects.push(obj_path);
    }

    let is_windows = env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows");
    let wv2_header = sdk_dir.join("WebView2.h");
    let wv2_loader = sdk_dir.join("WebView2Loader.dll");
    let wv2_c = c_src_dir.join("wv2_bridge.c");
    let has_wv2 = is_windows && wv2_header.is_file() && wv2_loader.is_file() && wv2_c.is_file();

    if has_wv2 {
        println!("cargo:rerun-if-changed={}", wv2_c.display());
        println!("cargo:rerun-if-changed={}", c_src_dir.join("wv2_bridge.h").display());
        let wv2_obj = out_dir.join("wv2_bridge.o");
        let status = Command::new("gcc")
            .args([
                "-O3",
                "-std=c99",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wmissing-prototypes",
                "-I",
            ])
            .arg(&kernels_dir)
            .arg("-I")
            .arg(&c_src_dir)
            .arg("-isystem")
            .arg(&sdk_dir)
            .arg("-c")
            .arg(&wv2_c)
            .arg("-o")
            .arg(&wv2_obj)
            .status()
            .unwrap_or_else(|e| panic!("Failed to spawn gcc for wv2_bridge.c: {e}"));
        if !status.success() {
            panic!("gcc failed on wv2_bridge.c with status {status}");
        }
        objects.push(wv2_obj);
        println!("cargo:rustc-cfg=feature_webview2");

        // Place WebView2Loader.dll beside the final executable (target/{debug,release}/).
        if let Some(target_profile_dir) = out_dir.ancestors().nth(3) {
            let dst = target_profile_dir.join("WebView2Loader.dll");
            let _ = fs::copy(&wv2_loader, &dst);
        }
    }

    let lib_path = out_dir.join("libxeno_kernels.a");
    let mut ar_cmd = Command::new("ar");
    ar_cmd.arg("rcs").arg(&lib_path);
    for obj in &objects {
        ar_cmd.arg(obj);
    }
    let ar_status = ar_cmd
        .status()
        .unwrap_or_else(|e| panic!("Failed to spawn ar: {e}"));
    if !ar_status.success() {
        panic!("ar failed with status {ar_status}");
    }

    println!("cargo:rustc-link-search=native={}", out_dir.display());
    println!("cargo:rustc-link-lib=static=xeno_kernels");

    if is_windows {
        println!("cargo:rustc-link-lib=user32");
        println!("cargo:rustc-link-lib=gdi32");
        println!("cargo:rustc-link-lib=dwmapi");
        println!("cargo:rustc-link-lib=kernel32");
        if has_wv2 {
            println!("cargo:rustc-link-lib=ole32");
            println!("cargo:rustc-link-lib=uuid");
        }
    }
}
