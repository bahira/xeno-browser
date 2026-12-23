import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_updater


def test_semver_comparison_and_platform_asset_mapping():
    assert xeno_updater.is_newer_version("v5.2.0", "v5.1.0") is True
    assert xeno_updater.is_newer_version("v6.0.0", "v5.9.9") is True
    assert xeno_updater.is_newer_version("v5.1.0", "v5.1.0") is False
    assert xeno_updater.is_newer_version("v4.9.0", "v5.1.0") is False

    assert xeno_updater.asset_name_for_platform("win32") == "xeno-browser-windows-x64.exe"
    assert xeno_updater.asset_name_for_platform("linux") == "xeno-browser-linux-x64"
    assert xeno_updater.asset_name_for_platform("darwin") == "xeno-browser-macos-arm64"


def test_sha256sums_parser_and_tamper_verification(tmp_path):
    bin_file = tmp_path / "xeno-browser-windows-x64.exe"
    payload = b"XENO-BINARY-PAYLOAD-5.1.0"
    bin_file.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    sums_txt = f"{digest}  xeno-browser-windows-x64.exe\n{'0'*64}  *xeno-browser-linux-x64\n"
    parsed = xeno_updater.parse_sha256sums(sums_txt)
    assert parsed["xeno-browser-windows-x64.exe"] == digest
    assert parsed["xeno-browser-linux-x64"] == "0" * 64

    assert xeno_updater.verify_file_sha256(str(bin_file), digest) is True
    assert xeno_updater.verify_file_sha256(str(bin_file), "f" * 64) is False


def test_validate_update_url_and_win32_swap_command():
    import pytest

    # Valid URLs pass
    assert xeno_updater._validate_update_url("https://api.github.com/repos/bahira/xeno-browser/releases/latest")
    assert xeno_updater._validate_update_url("https://github.com/bahira/xeno-browser/releases/download/v1/app.exe")
    assert xeno_updater._validate_update_url("https://objects.githubusercontent.com/github-production-release-asset-1/x")

    # Reject non-443, userinfo, and wrong repos
    for bad in (
        "https://api.github.com:8443/repos/bahira/xeno-browser/releases/latest",
        "https://user:pass@github.com/bahira/xeno-browser/releases/latest",
        "https://api.github.com/repos/evil/repo/releases/latest",
        "https://github.com/evil/xeno-browser/releases/download/v1/app.exe",
    ):
        with pytest.raises(ValueError):
            xeno_updater._validate_update_url(bad)

    staged = r'C:\tmp\evil"$(calc)&1.new'
    cur_exe = r'C:\Program Files\XENO\'$(id)&xeno.exe'
    cmd, env = xeno_updater._build_win32_swap_command(staged, cur_exe, relaunch=True)
    ps_script = cmd[-1]
    assert staged not in ps_script and cur_exe not in ps_script
    assert "calc" not in ps_script and "$(id)" not in ps_script
    assert env["XENO_STAGED"] == staged
    assert env["XENO_CUR_EXE"] == cur_exe
    assert env["XENO_RELAUNCH"] == "1"
    assert "Move-Item -LiteralPath $src -Destination $dst -Force" in ps_script
    assert "if(!$ok){Remove-Item -LiteralPath $src -Force -ErrorAction SilentlyContinue}" in ps_script

    cmd_no_rel, env_no_rel = xeno_updater._build_win32_swap_command(staged, cur_exe, relaunch=False)
    assert env_no_rel["XENO_RELAUNCH"] == "0"
    assert cmd_no_rel[-1] == ps_script
