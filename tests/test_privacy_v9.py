"""Comprehensive tests for XENO-Browser v9.0.0 privacy, delta updater, and Linux packaging."""

from __future__ import annotations

import gzip
import hashlib
import hmac
import io
import os
import re
import shutil
import socket
import ssl
import struct
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_privacy_v9 as pv9
import xeno_updater
from tools import build_linux_pkg as blp


# ---------------------------------------------------------------------------
# #69 Site-storage inspect & purge helpers
# ---------------------------------------------------------------------------

def test_validate_storage_origin_valid_and_invalid() -> None:
    assert pv9.validate_storage_origin("https://Example.COM") == "https://example.com"
    assert pv9.validate_storage_origin("https://example.com:443/") == "https://example.com"
    assert pv9.validate_storage_origin("http://localhost:8080") == "http://localhost:8080"
    assert pv9.validate_storage_origin("http://example.com:80") == "http://example.com"
    assert pv9.validate_storage_origin("https://[::1]:8443") == "https://[::1]:8443"

    for bad in (
        "",
        "   ",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "ftp://example.com",
        "https://user:secret@example.com",
        "https://*.example.com",
        "https://example.com/path",
        "https://example.com?q=1",
        "https://example.com#frag",
        "https://example.com\n",
        "https://example.com:99999",
        "https://example.com:abc",
        "https://bad host.example",
    ):
        with pytest.raises(ValueError):
            pv9.validate_storage_origin(bad)


def test_storage_inspect_and_purge_js_generation() -> None:
    inspect_any = pv9.build_storage_inspect_js()
    assert "const expected = null;" in inspect_any
    assert "local_storage_keys" in inspect_any
    assert "cookie_names" in inspect_any
    assert "indexeddb_databases" in inspect_any
    assert "cache_names" in inspect_any
    assert "cookie_values" not in inspect_any

    inspect_scoped = pv9.build_storage_inspect_js("https://Example.ORG:443")
    assert '"https://example.org"' in inspect_scoped
    assert "origin_mismatch" in inspect_scoped

    purge_full = pv9.build_storage_purge_js("https://Example.ORG:443", include_indexeddb=True, include_caches=True)
    assert '"https://example.org"' in purge_full
    assert "if (true && window.indexedDB" in purge_full
    assert "if (true && window.caches" in purge_full
    assert "window.localStorage.clear()" in purge_full
    assert "window.sessionStorage.clear()" in purge_full

    purge_minimal = pv9.build_storage_purge_js("http://127.0.0.1:8080", include_indexeddb=False, include_caches=False)
    assert '"http://127.0.0.1:8080"' in purge_minimal
    assert "if (false && window.indexedDB" in purge_minimal
    assert "if (false && window.caches" in purge_minimal

    with pytest.raises(ValueError):
        pv9.build_storage_purge_js("https://evil.example/steal?x=1")


# ---------------------------------------------------------------------------
# #71 TLS certificate inspector
# ---------------------------------------------------------------------------

class _FakeTLSSocket:
    def __init__(self, cert: Dict[str, Any], proto: str = "TLSv1.3", cipher: Tuple[str, str, int] = ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)) -> None:
        self._cert = cert
        self._proto = proto
        self._cipher = cipher

    def __enter__(self) -> _FakeTLSSocket:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def getpeercert(self) -> Dict[str, Any]:
        return self._cert

    def version(self) -> str:
        return self._proto

    def cipher(self) -> Tuple[str, str, int]:
        return self._cipher


class _FakeRawSocket:
    def __enter__(self) -> _FakeRawSocket:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None


def _fmt_cert_time(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%b %d %H:%M:%S %Y GMT")


def test_inspect_tls_certificate_mocked_valid_and_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(timezone.utc)
    valid_cert = {
        "subject": ((("commonName", "example.com"),), (("organizationName", "Example Org"),)),
        "issuer": ((("commonName", "Example CA"),),),
        "subjectAltName": (("DNS", "example.com"), ("DNS", "*.example.com"), ("IP Address", "93.184.216.34")),
        "notBefore": _fmt_cert_time(now - timedelta(days=10)),
        "notAfter": _fmt_cert_time(now + timedelta(days=45, hours=2)),
    }

    class _FakeCtx:
        check_hostname = False
        verify_mode = ssl.CERT_NONE

        def wrap_socket(self, sock: Any, server_hostname: str) -> _FakeTLSSocket:
            assert server_hostname == "example.com"
            return _FakeTLSSocket(valid_cert)

    monkeypatch.setattr(ssl, "create_default_context", lambda: _FakeCtx())
    monkeypatch.setattr(socket, "create_connection", lambda addr, timeout=5.0: _FakeRawSocket())

    res = pv9.inspect_tls_certificate("https://example.com:8443/some/path", timeout=3.0)
    assert res["error"] is None
    assert res["host"] == "example.com"
    assert res["port"] == 8443
    assert res["subject"]["commonName"] == "example.com"
    assert res["issuer"]["commonName"] == "Example CA"
    assert "example.com" in res["san"]
    assert "*.example.com" in res["san"]
    assert res["protocol"] == "TLSv1.3"
    assert res["cipher"] == "TLS_AES_256_GCM_SHA384"
    assert res["expired"] is False
    assert res["self_signed_hint"] is False
    assert isinstance(res["days_remaining"], int) and res["days_remaining"] >= 44

    # Self-signed + expired case
    expired_cert = {
        "subject": ((("commonName", "example.com"),),),
        "issuer": ((("commonName", "example.com"),),),
        "subjectAltName": (("DNS", "example.com"),),
        "notBefore": _fmt_cert_time(now - timedelta(days=30)),
        "notAfter": _fmt_cert_time(now - timedelta(days=2)),
    }

    class _ExpiredCtx:
        check_hostname = False
        verify_mode = ssl.CERT_NONE

        def wrap_socket(self, sock: Any, server_hostname: str) -> _FakeTLSSocket:
            return _FakeTLSSocket(expired_cert, proto="TLSv1.2", cipher=("ECDHE-RSA-AES128-GCM-SHA256", "TLSv1.2", 128))

    monkeypatch.setattr(ssl, "create_default_context", lambda: _ExpiredCtx())
    exp_res = pv9.inspect_tls_certificate("example.com")
    assert exp_res["error"] is None
    assert exp_res["expired"] is True
    assert exp_res["self_signed_hint"] is True
    assert exp_res["days_remaining"] is not None and exp_res["days_remaining"] < 0
    assert exp_res["protocol"] == "TLSv1.2"


def test_inspect_tls_certificate_errors_and_closed_localhost() -> None:
    for bad in ("", "http://example.com", "javascript:alert(1)", "bad host; id", "https://u:p@example.com"):
        res = pv9.inspect_tls_certificate(bad)
        assert res["error"]
        assert res["expired"] is None

    assert pv9.inspect_tls_certificate("example.com", port=70000)["error"]
    assert pv9.inspect_tls_certificate("example.com", timeout=0.0)["error"]
    assert pv9.inspect_tls_certificate("example.com", timeout=float("nan"))["error"]

    # Bind and close an ephemeral localhost port so connection fails deterministically.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]

    closed_res = pv9.inspect_tls_certificate("127.0.0.1", port=closed_port, timeout=1.0)
    assert closed_res["host"] == "127.0.0.1"
    assert closed_res["port"] == closed_port
    assert closed_res["error"]


# ---------------------------------------------------------------------------
# #265 Fingerprint guard JS
# ---------------------------------------------------------------------------

def test_fingerprint_guard_js_opt_in_and_idempotent() -> None:
    off_js = pv9.build_fingerprint_guard_js(enabled=False)
    assert "__xenoFingerprintGuardEnabled = false" in off_js
    assert "toDataURL" not in off_js
    assert "hardwareConcurrency" not in off_js
    assert "getParameter" not in off_js

    on_js = pv9.build_fingerprint_guard_js(enabled=True)
    assert "__xenoFingerprintGuardInstalled" in on_js
    assert "__xenoFingerprintGuardEnabled = true" in on_js
    assert "HTMLCanvasElement" in on_js and "toDataURL" in on_js
    assert "CanvasRenderingContext2D" in on_js and "getImageData" in on_js
    assert "WebGLRenderingContext" in on_js and "getParameter" in on_js
    assert "AudioBuffer" in on_js and "getChannelData" in on_js
    assert "hardwareConcurrency" in on_js
    assert "hashOrigin" in on_js


# ---------------------------------------------------------------------------
# #273 Cookie banner auto-reject JS
# ---------------------------------------------------------------------------

def test_cookie_auto_reject_js_strictly_no_accept_keywords() -> None:
    off_js = pv9.build_cookie_auto_reject_js(enabled=False)
    assert "__xenoCookieAutoRejectEnabled = false" in off_js
    assert "disconnect()" in off_js
    assert "MutationObserver" not in off_js

    on_js = pv9.build_cookie_auto_reject_js(enabled=True)
    assert "__xenoCookieAutoRejectInstalled" in on_js
    assert "MutationObserver" in on_js
    assert "MAX_SCANS" in on_js

    # Verify EN/FR/DE/ES reject terms are present.
    low_js = on_js.lower()
    for term in ("reject all", "decline", "tout refuser", "alle ablehnen", "rechazar todo", "only necessary"):
        assert term in low_js

    # Strictly forbid any positive consent/accept/allow verbs anywhere in the emitted JS.
    forbidden = (
        r"\baccept\w*",
        r"\baccepter\w*",
        r"\bakzeptier\w*",
        r"\baceptar\w*",
        r"\ballow\w*",
        r"\bagree\w*",
        r"\bconsent\w*",
        r"\bautoriser\w*",
        r"\bzustimm\w*",
    )
    for js in (off_js, on_js):
        for pat in forbidden:
            assert re.search(pat, js, re.IGNORECASE) is None, f"Forbidden pattern {pat!r} found in cookie auto-reject JS"


# ---------------------------------------------------------------------------
# #277 BurnOnCloseRegistry
# ---------------------------------------------------------------------------

def test_burn_on_close_registry_lifecycle_and_context_manager(tmp_path: Path) -> None:
    base = tmp_path / "ephemeral_root"
    base.mkdir()

    with pv9.BurnOnCloseRegistry(allowed_base=base) as reg:
        f1 = reg.register_temp_file(prefix="sess_", suffix=".tmp")
        f1.write_bytes(b"temporary session data")
        d1 = reg.register_temp_dir(prefix="prof_")
        nested = d1 / "sub" / "cache.bin"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(b"cached bytes")
        assert f1.exists() and nested.exists()
        assert len(reg.registered) == 2

    assert not f1.exists()
    assert not d1.exists()
    assert len(reg.registered) == 0


def test_burn_on_close_registry_refuses_unsafe_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "safe_base"
    base.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")

    # Root base itself must be rejected.
    drive_root = Path(tmp_path.anchor)
    with pytest.raises(ValueError):
        pv9.BurnOnCloseRegistry(allowed_base=drive_root)

    reg = pv9.BurnOnCloseRegistry(allowed_base=base)

    # Reject allowed_base itself, drive root, outside path, and traversal.
    for bad in (
        base,
        drive_root,
        outside,
        base / ".." / "outside.txt",
        base / "sub" / ".." / "x.tmp",
        "",
        "bad\x00path",
    ):
        with pytest.raises(ValueError):
            reg.register(bad)

    with pytest.raises(ValueError):
        reg.register_temp_dir(prefix="../escape")
    with pytest.raises(ValueError):
        reg.register_temp_file(suffix="/bad")

    # Attempt real symlink rejection if OS privileges permit.
    link_path = base / "symlink_to_outside"
    symlink_created = False
    try:
        os.symlink(outside, link_path)
        symlink_created = True
    except (OSError, NotImplementedError):
        symlink_created = False

    if symlink_created:
        with pytest.raises(ValueError):
            reg.register(link_path)
        assert outside.exists()

    # Always verify Windows NTFS junction / reparse-point & swapped-symlink rejection.
    victim = base / "victim.tmp"
    victim.write_text("keep", encoding="utf-8")
    real_lstat = os.lstat

    class _ReparseStat:
        def __init__(self, orig: os.stat_result) -> None:
            self.st_mode = orig.st_mode
            self.st_size = orig.st_size
            self.st_file_attributes = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
            self.st_reparse_tag = 0xA0000003  # IO_REPARSE_TAG_MOUNT_POINT (Python 3.12+ ntpath.isjunction)

    def _fake_lstat(p: Any) -> Any:
        st = real_lstat(p)
        if Path(p) == victim:
            return _ReparseStat(st)
        return st

    monkeypatch.setattr(os, "lstat", _fake_lstat)
    with pytest.raises(ValueError):
        reg.register(victim)
    monkeypatch.setattr(os, "lstat", real_lstat)

    # Simulate symlink swap between register() and burn().
    swapped = base / "swapped.tmp"
    swapped.write_text("hello", encoding="utf-8")
    reg.register(swapped)
    monkeypatch.setattr(os, "lstat", lambda p: _ReparseStat(real_lstat(p)) if Path(p) == swapped else real_lstat(p))
    report = reg.burn()
    assert str(swapped) in report["skipped"]
    assert swapped.exists()
    monkeypatch.setattr(os, "lstat", real_lstat)
    assert outside.exists()


# ---------------------------------------------------------------------------
# #278 Integrity manifest
# ---------------------------------------------------------------------------

def test_integrity_manifest_verify_and_tamper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod_a = tmp_path / "mod_a.dll"
    mod_b = tmp_path / "sub" / "mod_b.bin"
    mod_b.parent.mkdir()
    mod_a.write_bytes(b"module-alpha-bytes")
    mod_b.write_bytes(b"module-beta-bytes-1234")

    manifest = pv9.generate_integrity_manifest([mod_a, mod_b], base_dir=tmp_path)
    assert manifest["algorithm"] == "sha256"
    assert sorted(manifest["files"].keys()) == ["mod_a.dll", "sub/mod_b.bin"]

    # Confirm hmac.compare_digest is called during verification.
    calls: List[Tuple[str, str]] = []
    real_cmp = hmac.compare_digest

    def _spy_cmp(a: Any, b: Any) -> bool:
        calls.append((str(a), str(b)))
        return real_cmp(a, b)

    monkeypatch.setattr(hmac, "compare_digest", _spy_cmp)
    ok_res = pv9.verify_integrity_manifest(manifest, base_dir=tmp_path)
    assert ok_res["ok"] is True
    assert sorted(ok_res["verified"]) == ["mod_a.dll", "sub/mod_b.bin"]
    assert len(calls) == 2

    # Same-size single-byte tamper must fail SHA-256 check.
    mod_a.write_bytes(b"module-alpha-byteX")
    tampered_res = pv9.verify_integrity_manifest(manifest, base_dir=tmp_path)
    assert tampered_res["ok"] is False
    assert tampered_res["tampered"] == ["mod_a.dll"]

    # Missing file detection.
    mod_b.unlink()
    missing_res = pv9.verify_integrity_manifest(manifest, base_dir=tmp_path)
    assert missing_res["ok"] is False
    assert missing_res["missing"] == ["sub/mod_b.bin"]

    # Path traversal in manifest rejected.
    bad_manifest = {"version": 1, "algorithm": "sha256", "files": {"../escape.bin": {"sha256": "0" * 64, "size": 1}}}
    bad_res = pv9.verify_integrity_manifest(bad_manifest, base_dir=tmp_path)
    assert bad_res["ok"] is False
    assert any("path_traversal" in e for e in bad_res["errors"])

    # Outside file rejected during manifest generation.
    outside = tmp_path.parent / "xeno_outside_manifest_test.tmp"
    outside.write_bytes(b"nope")
    try:
        with pytest.raises(ValueError):
            pv9.generate_integrity_manifest([outside], base_dir=tmp_path)
    finally:
        outside.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# #285 get_process_gui_resources
# ---------------------------------------------------------------------------

def test_get_process_gui_resources_windows_and_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    res = pv9.get_process_gui_resources()
    assert set(res.keys()) == {"gdi_objects", "user_objects", "supported"}
    assert isinstance(res["gdi_objects"], int) and res["gdi_objects"] >= 0
    assert isinstance(res["user_objects"], int) and res["user_objects"] >= 0
    if sys.platform == "win32":
        assert res["supported"] is True
    else:
        assert res["supported"] is False

    # Invalid pid fails cleanly.
    assert pv9.get_process_gui_resources(pid=-5) == {"gdi_objects": 0, "user_objects": 0, "supported": False}

    # Simulated non-Windows platform.
    monkeypatch.setattr(sys, "platform", "linux")
    assert pv9.get_process_gui_resources() == {"gdi_objects": 0, "user_objects": 0, "supported": False}


# ---------------------------------------------------------------------------
# #93 XDLT1 delta patcher + version v9.0.0
# ---------------------------------------------------------------------------

def test_updater_version_and_xdlt1_roundtrip() -> None:
    assert xeno_updater.CURRENT_VERSION == "v11.0.0"
    assert "v11.0.0" in xeno_updater.USER_AGENT
    assert xeno_updater.DELTA_MAGIC == b"XDLT1"

    cases = [
        (b"", b""),
        (b"", b"hello world" * 10),
        (b"goodbye world" * 10, b""),
        (b"abc", b"axc"),
        (b"X" * 50, b"X" * 20 + b"Y" * 10 + b"X" * 20),
    ]
    for old_b, new_b in cases:
        patch = xeno_updater.create_delta_patch(old_b, new_b)
        assert patch.startswith(b"XDLT1")
        assert xeno_updater.apply_delta_patch(old_b, patch) == new_b

    # Large binary with localized insert + mutation must yield compact delta.
    base_blob = b"".join(struct.pack("<I", i * 2654435761 & 0xFFFFFFFF) for i in range(4096))
    assert len(base_blob) == 16384

    same_patch = xeno_updater.create_delta_patch(base_blob, base_blob)
    assert len(same_patch) < 128
    assert xeno_updater.apply_delta_patch(base_blob, same_patch) == base_blob

    edited_blob = base_blob[:4096] + b"INSERTED_V9_SECTION!" + base_blob[4096:12000] + b"\xff" * 16 + base_blob[12016:]
    edit_patch = xeno_updater.create_delta_patch(base_blob, edited_blob)
    assert len(edit_patch) < len(edited_blob) // 4
    assert xeno_updater.apply_delta_patch(base_blob, edit_patch) == edited_blob


def test_xdlt1_rejects_corrupt_truncated_and_mismatched_patches() -> None:
    old_b = b"A" * 200 + b"B" * 200 + b"C" * 200
    new_b = b"A" * 200 + b"Z" * 120 + b"C" * 200
    patch = xeno_updater.create_delta_patch(old_b, new_b)

    # Truncated header and truncated body
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, patch[:10])
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, patch[:-1])

    # Wrong magic
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, b"XDLT9" + patch[5:])

    # Wrong format version
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, patch[:5] + b"\x02" + patch[6:])

    # Source mismatch (wrong bytes or wrong length)
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b[:-1] + b"X", patch)
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b + b"!", patch)

    # Bit flip in payload / target digest
    flipped = bytearray(patch)
    flipped[-1] ^= 0x01
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, bytes(flipped))

    # Trailing garbage byte
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, patch + b"\x00")

    # Crafted zero-length COPY op & invalid opcode & out-of-bounds COPY op
    src_sha = hashlib.sha256(old_b).digest()
    dst_sha = hashlib.sha256(old_b).digest()
    hdr = struct.pack("<5sBQQ32s32sI", b"XDLT1", 1, len(old_b), len(old_b), src_sha, dst_sha, 1)
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, hdr + b"\x01" + struct.pack("<QI", 0, 0))
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, hdr + b"\x99")
    with pytest.raises(ValueError):
        xeno_updater.apply_delta_patch(old_b, hdr + b"\x01" + struct.pack("<QI", len(old_b), 10))


# ---------------------------------------------------------------------------
# #95 Linux .deb & AppDir builder
# ---------------------------------------------------------------------------

def _parse_ar_members(data: bytes) -> Dict[str, bytes]:
    assert data.startswith(b"!<arch>\n")
    pos = 8
    members: Dict[str, bytes] = {}
    while pos < len(data):
        hdr = data[pos : pos + 60]
        assert len(hdr) == 60
        name = hdr[:16].decode("ascii").strip()
        size = int(hdr[48:58].decode("ascii").strip())
        pos += 60
        body = data[pos : pos + size]
        assert len(body) == size
        members[name] = body
        pos += size + (size % 2)
    return members


def test_build_linux_deb_and_appdir_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bin = tmp_path / "xeno-browser-linux-x64"
    fake_bin.write_bytes(b"\x7fELF-FAKE-BINARY")
    fake_icon = tmp_path / "icon.png"
    fake_icon.write_bytes(b"\x89PNG\r\n\x1a\nFAKE")

    # Dry-run writes nothing.
    dry_dir = tmp_path / "dry"
    dry_deb = blp.build_deb_staging(dry_dir, version="v9.0.0", binary_path=fake_bin, icon_path=fake_icon, dry_run=True)
    assert dry_deb["dry_run"] is True
    assert not dry_dir.exists()

    # Real .deb staging + deterministic archive build twice.
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    deb1 = blp.build_deb_staging(out1, version="v9.0.0", binary_path=fake_bin, icon_path=fake_icon)
    deb2 = blp.build_deb_staging(out2, version="v9.0.0", binary_path=fake_bin, icon_path=fake_icon)

    ctrl_text = Path(deb1["control_path"]).read_text(encoding="utf-8")
    assert "Package: xeno-browser\n" in ctrl_text
    assert "Version: 9.0.0\n" in ctrl_text
    assert "Architecture: amd64\n" in ctrl_text

    desktop_text = Path(deb1["desktop_path"]).read_text(encoding="utf-8")
    assert "[Desktop Entry]" in desktop_text
    assert "Exec=xeno-browser %U" in desktop_text
    assert "X-AppImage-Version=9.0.0" in desktop_text

    arc1 = blp.package_deb_archive(deb1["staging_dir"], out1 / "pkg.deb")
    arc2 = blp.package_deb_archive(deb2["staging_dir"], out2 / "pkg.deb")
    bytes1 = arc1.read_bytes()
    bytes2 = arc2.read_bytes()
    assert bytes1 == bytes2  # Byte-for-byte deterministic

    members = _parse_ar_members(bytes1)
    assert list(members.keys()) == ["debian-binary", "control.tar.gz", "data.tar.gz"]
    assert members["debian-binary"] == b"2.0\n"

    with gzip.GzipFile(fileobj=io.BytesIO(members["control.tar.gz"])) as gz:
        with tarfile.open(fileobj=gz, mode="r:") as tf:
            assert "./control" in tf.getnames()

    with gzip.GzipFile(fileobj=io.BytesIO(members["data.tar.gz"])) as gz:
        with tarfile.open(fileobj=gz, mode="r:") as tf:
            names = set(tf.getnames())
            assert "./usr/bin/xeno-browser" in names
            assert "./usr/share/applications/xeno-browser.desktop" in names
            assert "./usr/share/icons/hicolor/256x256/apps/xeno-browser.png" in names

    # AppDir staging with unavailable appimagetool hook.
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    app_info = blp.build_appdir_staging(
        tmp_path / "app_out",
        version="9.0.0",
        binary_path=fake_bin,
        icon_path=fake_icon,
        run_appimagetool=True,
    )
    assert app_info["appimagetool_available"] is False
    assert app_info["appimagetool_ran"] is False
    assert app_info["appimage_path"] is None
    apprun_bytes = Path(app_info["apprun_path"]).read_bytes()
    assert b"\r\n" not in apprun_bytes
    assert b"#!/bin/sh\n" in apprun_bytes
    assert b"usr/bin/xeno-browser" in apprun_bytes
    assert Path(app_info["desktop_path"]).is_file()
    assert Path(app_info["binary_path"]).is_file()
    assert Path(app_info["icon_path"]).is_file()

    # Header injection / invalid name rejection.
    with pytest.raises(ValueError):
        blp.render_deb_control("9.0.0\nEvil: true")
    with pytest.raises(ValueError):
        blp.render_deb_control("9.0.0", package_name="../bad")
    with pytest.raises(ValueError):
        blp.render_deb_control("9.0.0", maintainer="Bob\nDepends: evil")

    # CLI end-to-end check.
    cli_out = tmp_path / "cli_out"
    rc = blp.main(
        [
            "--version",
            "9.0.0",
            "--out-dir",
            str(cli_out),
            "--target",
            "all",
            "--binary",
            str(fake_bin),
            "--icon",
            str(fake_icon),
            "--build-deb",
        ]
    )
    assert rc == 0
    assert (cli_out / "xeno-browser_9.0.0_amd64.deb").is_file()
    assert (cli_out / "XENO-Browser.AppDir" / "AppRun").is_file()
