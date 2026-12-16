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
