# -*- mode: python ; coding: utf-8 -*-
"""Canonical cross-platform PyInstaller spec for XENO-Browser."""

import glob
import os
import sys

if sys.platform == "win32":
    _default_name = "xeno-browser-windows-x64"
    _kernels = [
        ("kernels/xl_browser.dll", "kernels"),
        ("kernels/xl_html_shield.dll", "kernels"),
        ("kernels/xeno_media.dll", "kernels"),
        ("kernels/xl_dom.dll", "kernels"),
        ("kernels/xl_paint.dll", "kernels"),
        ("kernels/xl_css.dll", "kernels"),
        ("kernels/xl_layout.dll", "kernels"),
    ]
    _console = False
    _icon = ["assets/xeno_browser.ico"]
elif sys.platform == "darwin":
    _default_name = "xeno-browser-macos-arm64"
    _kernels = [
        ("kernels/libxl_browser.dylib", "kernels"),
        ("kernels/libxl_html_shield.dylib", "kernels"),
        ("kernels/libxeno_media.dylib", "kernels"),
        ("kernels/libxl_dom.dylib", "kernels"),
        ("kernels/libxl_paint.dylib", "kernels"),
        ("kernels/libxl_css.dylib", "kernels"),
        ("kernels/libxl_layout.dylib", "kernels"),
    ]
    _console = False
    _icon = None
else:
    _default_name = "xeno-browser-linux-x64"
    _kernels = [
        ("kernels/libxl_browser.so", "kernels"),
        ("kernels/libxl_html_shield.so", "kernels"),
        ("kernels/libxeno_media.so", "kernels"),
        ("kernels/libxl_dom.so", "kernels"),
        ("kernels/libxl_paint.so", "kernels"),
        ("kernels/libxl_css.so", "kernels"),
        ("kernels/libxl_layout.so", "kernels"),
    ]
    _console = True
    _icon = None

_bin_name = os.environ.get("XENO_BINARY_NAME", _default_name)
if sys.platform == "win32" and _bin_name.lower().endswith(".exe"):
    _bin_name = _bin_name[:-4]

_module_files = [(p, "modules") for p in sorted(glob.glob(os.path.join("modules", "*.py")))]

_datas = [
    ("assets/xeno_browser.ico", "assets"),
    ("assets/xeno_browser_icon.png", "assets"),
    ("assets/xeno_icons_sheet.png", "assets"),
    ("assets/xeno_jingle.xaud", "assets"),
    ("assets/xeno_jingle.wav", "assets"),
] + _module_files + _kernels

_hiddenimports = [
    "xeno_native_host",
    "xeno_tabs_state",
    "xeno_single_instance",
    "xeno_password_vault",
    "xeno_userscripts",
    "xeno_daily_driver",
    "xeno_network_profile",
    "xeno_icons",
    "xeno_updater",
    "xeno_media",
    "xeno_pdf_shield",
    "xeno_gsub_shield",
    "xl_html_shield",
    "xvm_arena",
    "xvm_mmap_vault",
    "xeno_v5_utils",
    "xeno_adblock",
    "xeno_power_features",
    "xeno_security_audit",
    "xeno_smart_ux",
    "xeno_sqlite_store",
    "xeno_sync_v3",
    "xeno_diagnostics_export",
    "xeno_modules",
    "xeno_offline_reader",
    "xeno_privacy_v9",
    "xeno_host_dialogs",
    "xeno_telemetry_v10",
    "xeno_ux_v10",
    "prompt_guard",
    "xeno_protocols_v11",
    "xeno_crypto_v11",
    "xeno_science_v11",
    "xeno_workspace_ux_v11",
    "xeno_crypto_pq_v12",
    "xeno_spatial_v12",
    "xeno_devtools_v12",
    "xeno_media_ai_v12",
    "xeno_hw_os_v12",
    "xeno_host_commands",
    "session_recorder",
    "prefs_store",
]

a = Analysis(
    ["xeno_browser.py"],
    pathex=[],
    binaries=[],
    datas=_datas,
    hiddenimports=_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["numpy", "tkinter", "pytest", "PyQt5", "PyQt6", "PySide6"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

_bundle_mode = os.environ.get("XENO_BUNDLE_MODE", "onefile").strip().lower()
if _bundle_mode == "onedir":
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=_bin_name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=_console,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=_icon,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name=_bin_name,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=_bin_name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=_console,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=_icon,
    )
