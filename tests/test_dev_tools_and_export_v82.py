"""Tests for v8.2 diagnostics export, package manifests, checksums, dev tools, and bookmark repair."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from tools.gen_pkg_manifests import (
    generate_scoop_manifest,
    generate_winget_manifest,
    main as gen_manifests_main,
    parse_sha256sums,
)
from xeno_diagnostics_export import export_diagnostics_zip, scrub_text_for_export
from xeno_power_features import BookmarkFolderTree, deduplicate_and_repair_bookmarks
from xeno_security_audit import compute_file_hashes, verify_file_checksum
from xeno_smart_ux import dev_tool_transform, extract_code_snippets, tables_to_csv


def _make_fake_jwt(exp_delta: float) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    payload_obj = {"sub": "user-123", "exp": int(time.time() + exp_delta)}
    payload = base64.urlsafe_b64encode(json.dumps(payload_obj).encode()).rstrip(b"=").decode()
    sig = base64.urlsafe_b64encode(b"unsigned-placeholder").rstrip(b"=").decode()
    return f"{header}.{payload}.{sig}"


def test_diagnostics_scrub_and_zip_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USERNAME", "AliceTestUser")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\AliceTestUser")

    # Dynamically construct synthetic secrets so static secret scanners stay clean.
    fake_api_key = "sk-" + "TestKey0123456789ABCDEF"
    fake_bearer = "Bear" + "er " + "tok_abcdef1234567890"
    extra_tok = "INTERNAL_CUSTOM_9988"

    raw = (
        r"Error in C:\Users\AliceTestUser\AppData\Local\Xeno\profile by AliceTestUser "
        f"calling http://192.168.1.50:8080/admin?k=1 and https://example.com/search?secret=yes "
        f"key={fake_api_key} auth={fake_bearer} tag={extra_tok}"
    )
    scrubbed = scrub_text_for_export(raw, extra_tokens=[extra_tok])
    assert "AliceTestUser" not in scrubbed
    assert "192.168.1.50" not in scrubbed
    assert "secret=yes" not in scrubbed
    assert fake_api_key not in scrubbed
    assert "tok_abcdef1234567890" not in scrubbed
    assert extra_tok not in scrubbed
    assert "<USER_HOME>" in scrubbed
    assert "<PRIVATE_URL>" in scrubbed
    assert "[REDACTED_QUERY]" in scrubbed
    assert "<REDACTED_TOKEN>" in scrubbed

    zip_path = tmp_path / "diag_bundle.zip"
    info = {
        "version": "8.2.0",
        "profile_dir": r"C:\Users\AliceTestUser\profile",
        "token": fake_api_key,
        "tabs": 5,
    }
    logs = [
        f"Connected to http://localhost:9222/json as AliceTestUser {extra_tok}",
        f"Header: {fake_bearer}",
    ]
    result = export_diagnostics_zip(zip_path, info=info, logs=logs, extra_tokens=[extra_tok])
    assert os.path.isfile(result["path"])
    assert result["size_bytes"] > 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert names == {"summary.json", "logs_redacted.txt", "manifest.txt"}
        summary_bytes = zf.read("summary.json")
        logs_bytes = zf.read("logs_redacted.txt")
        manifest_text = zf.read("manifest.txt").decode("utf-8")

    summary_text = summary_bytes.decode("utf-8")
    logs_text = logs_bytes.decode("utf-8")
    assert "AliceTestUser" not in summary_text
    assert fake_api_key not in summary_text
    assert "localhost:9222" not in logs_text
    assert extra_tok not in logs_text
    assert json.loads(summary_text)["tabs"] == 5

    assert hashlib.sha256(summary_bytes).hexdigest() in manifest_text
    assert hashlib.sha256(logs_bytes).hexdigest() in manifest_text


def test_pkg_manifest_generator_and_cli(tmp_path: Path) -> None:
    setup_sha = "a1" * 32
    exe_sha = "b2" * 32
    sums_text = (
        "# Release checksums\n"
        f"{setup_sha}  XENO-Browser-8.2.0-Setup.exe\n"
        f"{exe_sha} *./XENO-Browser-8.2.0.exe\n"
    )
    parsed = parse_sha256sums(sums_text)
    assert parsed == {
        "XENO-Browser-8.2.0-Setup.exe": setup_sha,
        "XENO-Browser-8.2.0.exe": exe_sha,
    }

    winget = generate_winget_manifest("8.2.0", setup_sha, repo="bahira/xeno-browser")
    assert set(winget.keys()) == {"version", "installer", "locale"}
    assert "PackageVersion: 8.2.0" in winget["version"]
    assert f"InstallerSha256: {setup_sha.upper()}" in winget["installer"]
    assert "ManifestType: defaultLocale" in winget["locale"]

    scoop_str = generate_scoop_manifest("8.2.0", exe_sha, repo="bahira/xeno-browser")
    scoop_doc = json.loads(scoop_str)
    assert scoop_doc["version"] == "8.2.0"
    assert scoop_doc["architecture"]["64bit"]["hash"] == exe_sha

    sums_file = tmp_path / "SHA256SUMS"
    sums_file.write_text(sums_text, encoding="utf-8")
    out_dir = tmp_path / "manifests"
    rc = gen_manifests_main(["--version", "8.2.0", "--sums-file", str(sums_file), "--out-dir", str(out_dir)])
    assert rc == 0
    assert (out_dir / "winget" / "Bahira.XenoBrowser.yaml").is_file()
    assert (out_dir / "winget" / "Bahira.XenoBrowser.installer.yaml").is_file()
    assert (out_dir / "winget" / "Bahira.XenoBrowser.locale.en-US.yaml").is_file()
    assert (out_dir / "scoop" / "xeno-browser.json").is_file()

    with pytest.raises(ValueError):
        generate_winget_manifest("8.2.0\nEvil: true", setup_sha)


def test_streaming_file_hashes_and_checksum_verification(tmp_path: Path) -> None:
    payload = b"XENO-CHECK-" * 15000  # > 128 KB so multiple 64 KB chunks are exercised
    target = tmp_path / "artifact.bin"
    target.write_bytes(payload)

    expected_256 = hashlib.sha256(payload).hexdigest()
    expected_512 = hashlib.sha512(payload).hexdigest()
    hashes = compute_file_hashes(target)
    assert hashes["sha256"] == expected_256
    assert hashes["sha512"] == expected_512
    assert hashes["size_bytes"] == str(len(payload))

    v256 = verify_file_checksum(target, expected_256.upper())
    assert v256["valid"] is True
    assert v256["algorithm"] == "sha256"

    v512 = verify_file_checksum(target, f"sha512:{expected_512}")
    assert v512["valid"] is True
    assert v512["algorithm"] == "sha512"

    bad = verify_file_checksum(target, "0" * 64)
    assert bad["valid"] is False

    with pytest.raises(ValueError):
        verify_file_checksum(target, "not-a-hash")


def test_extract_code_snippets_and_tables_to_csv() -> None:
    html_doc = (
        '<pre><code class="language-python">x = 1 &lt; 2 &amp;&amp; print(&quot;hi&quot;)</code></pre>'
        '<pre class="lang-rust"><code>fn main() {}</code></pre>'
        "<pre><code>plain</code></pre>"
    )
    snippets = extract_code_snippets(html_doc, max_snippets=2)
    assert len(snippets) == 2
    assert snippets[0]["language"] == "python"
    assert snippets[0]["code"] == 'x = 1 < 2 && print("hi")'
    assert snippets[1]["language"] == "rust"
    assert snippets[1]["code"] == "fn main() {}"

    csvs = tables_to_csv([[["Name", "Note"], ["Alice", 'a, "b"'], ["Bob", "ok"]]])
    assert len(csvs) == 1
    assert csvs[0] == 'Name,Note\r\nAlice,"a, ""b"""\r\nBob,ok\r\n'


def test_dev_tool_transform_modes_and_xxe_rejection() -> None:
    b64 = dev_tool_transform("base64_encode", "hello xeno")
    assert b64["ok"] is True
    decoded = dev_tool_transform("base64_decode", b64["output"])
    assert decoded["output"] == "hello xeno"

    j = dev_tool_transform("json_pretty", '{"b":2,"a":1}')
    assert j["output"] == '{\n  "a": 1,\n  "b": 2\n}'

    xml_ok = dev_tool_transform("xml_pretty", "<root><item>1</item></root>")
    assert "<item>1</item>" in xml_ok["output"]

    xxe_payload = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><foo>&xxe;</foo>'
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        dev_tool_transform("xml_pretty", xxe_payload)

    jwt_valid = dev_tool_transform("jwt_decode", _make_fake_jwt(3600))
    assert jwt_valid["signature_verified"] is False
    assert jwt_valid["exp_status"] == "valid"
    assert "user-123" in jwt_valid["payload"]

    jwt_exp = dev_tool_transform("jwt_decode", _make_fake_jwt(-3600))
    assert jwt_exp["exp_status"] == "expired"
    assert jwt_exp["signature_verified"] is False

    with pytest.raises(ValueError):
        dev_tool_transform("unknown_mode", "abc")


def test_deduplicate_and_repair_bookmarks(tmp_path: Path) -> None:
    tree = BookmarkFolderTree(str(tmp_path / "bookmarks.json"))
    bm_keep = tree.add_bookmark("https://example.com/docs/", title="Docs")
    # Inject duplicates, empty title, and dangerous schemes directly to simulate legacy corruption.
    tree._bookmarks["dup1"] = {
        "id": "dup1",
        "url": "https://EXAMPLE.com/docs#section",
        "title": "Duplicate",
        "folder_id": tree.ROOT_ID,
        "created_at": bm_keep["created_at"] + 5,
    }
    tree._bookmarks["empty_title"] = {
        "id": "empty_title",
        "url": "https://sub.rust-lang.org/learn",
        "title": "   ",
        "folder_id": tree.ROOT_ID,
        "created_at": bm_keep["created_at"] + 6,
    }
    tree._bookmarks["evil_js"] = {
        "id": "evil_js",
        "url": "javascript:alert(1)",
        "title": "Bad",
        "folder_id": tree.ROOT_ID,
        "created_at": bm_keep["created_at"] + 7,
    }
    tree._bookmarks["evil_data"] = {
        "id": "evil_data",
        "url": "data:text/html,<script>1</script>",
        "title": "Bad Data",
        "folder_id": tree.ROOT_ID,
        "created_at": bm_keep["created_at"] + 8,
    }

    stats = deduplicate_and_repair_bookmarks(tree)
    assert stats == {
        "duplicates_removed": 1,
        "invalid_removed": 2,
        "titles_repaired": 1,
        "remaining": 2,
    }
    all_bms = tree.search("")
    urls = {b["url"] for b in all_bms}
    assert urls == {"https://example.com/docs/", "https://sub.rust-lang.org/learn"}
    repaired = [b for b in all_bms if "rust-lang.org" in b["url"]][0]
    assert repaired["title"] == "sub.rust-lang.org"
