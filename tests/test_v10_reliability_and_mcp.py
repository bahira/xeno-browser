"""Comprehensive pytest suite for XENO-Browser v10.0.0 reliability, security, Tor, and MCP tools."""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import sys
import threading
import time
import types
import urllib.parse
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mcp_server
import xeno_network_profile as netp
import xeno_security_audit as sec
import xeno_telemetry_v10 as tel
from xvm_mmap_vault import XVMMmapVault


def _dyn_secrets() -> Dict[str, str]:
    """Construct synthetic secrets dynamically so static secret scanners never flag fixtures."""
    return {
        "gh": "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWx12",
        "sk": "sk-" + "proj" + "0123456789abcdefghij",
        "aws": "AKIA" + "IOSFODNN7EXAMPLE",
        "bearer": "Bearer " + "headerPart.payloadPart.sigPart",
        "pem": (
            "-----BEGIN "
            + "RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA0123456789\n-----END "
            + "RSA PRIVATE KEY-----"
        ),
        "pwd": "Super" + "Secret" + "Pwd99",
    }


def _fake_stat(mode: int, *, file_attributes: int = 0, reparse_tag: int = 0, size: int = 0, mtime: float = 0.0) -> Any:
    return types.SimpleNamespace(
        st_mode=mode,
        st_file_attributes=file_attributes,
        st_reparse_tag=reparse_tag,
        st_size=size,
        st_mtime=mtime,
        st_mtime_ns=int(mtime * 1_000_000_000),
    )


# ---------------------------------------------------------------------------
# #83 Process-tree RSS & Memory budget
# ---------------------------------------------------------------------------


def test_measure_process_tree_rss_real_and_fallbacks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    res = tel.measure_process_tree_rss(xvm_bytes=4096)
    assert res["pid"] == os.getpid()
    assert res["xvm_bytes"] == 4096
    assert res["total_rss_bytes"] == res["process_rss_bytes"] + 4096
    assert res["process_count"] >= 1
    if sys.platform == "win32" or os.path.isdir("/proc"):
        assert res["process_rss_bytes"] > 0

    # Mocked Linux /proc reader with parent -> child -> grandchild tree
    proc = tmp_path / "proc"
    for pid, ppid, vm_kb in ((100, 1, 1024), (200, 100, 2048), (300, 200, 512), (999, 1, 9999)):
        d = proc / str(pid)
        d.mkdir(parents=True)
        (d / "status").write_text(f"Name:\txeno\nPPid:\t{ppid}\nVmRSS:\t{vm_kb} kB\n", encoding="utf-8")
    pids, total_rss, ok = tel._procfs_collect_tree_rss(100, proc_root=str(proc))
    assert ok is True
    assert set(pids) == {100, 200, 300}
    assert total_rss == (1024 + 2048 + 512) * 1024

    # Mocked Win32 collector failure degrades gracefully to fallback
    monkeypatch.setattr(tel, "_win32_collect_tree_rss", lambda _pid: ([_pid], 0, False))
    monkeypatch.setattr(sys, "platform", "win32")
    fb = tel.measure_process_tree_rss(pid=42, xvm_bytes=128)
    assert fb["method"] == "fallback"
    assert fb["total_rss_bytes"] == 128

    with pytest.raises(ValueError):
        tel.measure_process_tree_rss(pid=0)
    with pytest.raises(ValueError):
        tel.measure_process_tree_rss(pid=True)  # type: ignore[arg-type]


def test_evaluate_memory_budget() -> None:
    ok = tel.evaluate_memory_budget(50 * 1024 * 1024, tab_count=20, budget_mb=150.0)
    assert ok["within_budget"] is True
    assert ok["status"] == "ok"
    assert ok["per_tab_mb"] == pytest.approx(2.5, abs=0.01)

    warn = tel.evaluate_memory_budget(135 * 1024 * 1024, tab_count=10, budget_mb=150.0)
    assert warn["within_budget"] is True
    assert warn["status"] == "warning"

    over = tel.evaluate_memory_budget(200 * 1024 * 1024, tab_count=0, budget_mb=150.0)
    assert over["within_budget"] is False
    assert over["status"] == "exceeded"
    assert over["headroom_mb"] < 0
    assert over["per_tab_mb"] == pytest.approx(200.0, abs=0.01)

    with pytest.raises(ValueError):
        tel.evaluate_memory_budget(-1)
    with pytest.raises(ValueError):
        tel.evaluate_memory_budget(1024, budget_mb=0.0)


# ---------------------------------------------------------------------------
# #84 ColdStartProfiler
# ---------------------------------------------------------------------------


def test_cold_start_profiler() -> None:
    prof = tel.ColdStartProfiler()
    t1 = prof.mark("config_load")
    time.sleep(0.01)
    t2 = prof.mark("shell_ready")
    assert t2 >= t1 >= 0.0
    summary = prof.summary()
    assert summary["phase_count"] == 2
    assert summary["total_ms"] == pytest.approx(t2, abs=0.001)
    assert "config_load" in summary["phase_deltas_ms"]
    assert "shell_ready" in summary["phase_elapsed_ms"]
    assert prof.meets_budget(5000.0) is True
    assert prof.meets_budget(0.0001) is False

    with pytest.raises(ValueError):
        prof.mark("   ")
    with pytest.raises(ValueError):
        prof.meets_budget(float("nan"))


# ---------------------------------------------------------------------------
# #90 CrashRingBuffer
# ---------------------------------------------------------------------------


def test_crash_ring_buffer_redaction_pruning_and_security(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secrets_map = _dyn_secrets()
    dump_dir = tmp_path / "crashes"
    ring = tel.CrashRingBuffer(dump_dir, max_files=3)

    report_path: Path = Path()
    for idx in range(5):
        err = RuntimeError(
            f"boom {idx} tok={secrets_map['gh']} ai={secrets_map['sk']} "
            f"https://example.com/?password={secrets_map['pwd']}"
        )
        report_path = ring.write_crash_report(
            err,
            category="host",
            context={"auth": secrets_map["bearer"], "aws": secrets_map["aws"], "key": secrets_map["pem"]},
        )

    assert report_path.is_file()
    json_files = sorted(dump_dir.glob("crash_*.json"))
    assert len(json_files) == 3

    reports = ring.list_reports()
    assert len(reports) == 3
    blob = json.dumps(reports[0])
    assert reports[0]["schema"] == "XENO_CRASH_V1"
    for leaked in (
        secrets_map["gh"],
        secrets_map["sk"],
        secrets_map["aws"],
        secrets_map["pwd"],
        "payloadPart.sigPart",
        "MIIEowIBAAKCAQEA0123456789",
    ):
        assert leaked not in blob
    assert reports[0]["redactions"] >= 6

    # Guarded minidump path traversal / outside dir refused
    with pytest.raises(ValueError):
        ring.write_minidump("../escape.dmp")
    with pytest.raises(ValueError):
        ring.write_minidump(tmp_path / "outside.dmp")

    # Non-win32 minidump degrades cleanly
    monkeypatch.setattr(sys, "platform", "linux")
    res = ring.write_minidump("crash_test.dmp")
    assert res["ok"] is False
    assert res["reason"] == "unsupported_platform"

    # Reject root / traversal / reparse point (with st_reparse_tag for Python 3.12+ Windows)
    root_anchor = Path(dump_dir.anchor)
    with pytest.raises(ValueError):
        tel.CrashRingBuffer(root_anchor)
    with pytest.raises(ValueError):
        tel.CrashRingBuffer(str(dump_dir) + "/../evil")

    real_lstat = os.lstat

    def _mock_reparse_lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path) == dump_dir:
            return _fake_stat(stat.S_IFDIR, file_attributes=0x400, reparse_tag=0xA0000003)
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", _mock_reparse_lstat)
    with pytest.raises(ValueError, match="reparse|symlink"):
        tel.CrashRingBuffer(dump_dir)


# ---------------------------------------------------------------------------
# #91 StructuredJsonLogger
# ---------------------------------------------------------------------------


def test_structured_json_logger_rotation_and_redaction(tmp_path: Path) -> None:
    s = _dyn_secrets()
    log_dir = tmp_path / "logs"
    lg = tel.StructuredJsonLogger(log_dir, filename="xeno_host.jsonl", max_bytes=320, max_files=3)

    for i in range(10):
        lg.info("nav", {"idx": i, "token": s["gh"]}, message=f"visit {i} auth={s['bearer']}")

    all_logs = sorted(log_dir.glob("xeno_host.jsonl*"))
    assert 1 <= len(all_logs) <= 3

    recent = lg.read_recent(limit=20)
    assert len(recent) >= 2
    last = recent[-1]
    assert last["ts"].endswith("Z")
    assert last["category"] == "nav"
    assert last["level"] == "INFO"
    assert s["gh"] not in json.dumps(last)
    assert "payloadPart.sigPart" not in json.dumps(last)

    with pytest.raises(ValueError):
        tel.StructuredJsonLogger(log_dir, filename="../bad.jsonl")
    with pytest.raises(ValueError):
        tel.StructuredJsonLogger(log_dir, filename="a/b.jsonl")


# ---------------------------------------------------------------------------
# #282 UiHeartbeatWatchdog
# ---------------------------------------------------------------------------


def test_ui_heartbeat_watchdog_detects_stall_and_recovers() -> None:
    events: List[Dict[str, Any]] = []
    wd = tel.UiHeartbeatWatchdog(stall_threshold_ms=40.0, poll_interval_ms=15.0, on_stall=events.append)
    wd.start()
    try:
        # Healthy beats produce no stalls
        for _ in range(3):
            wd.beat()
            time.sleep(0.015)
        assert wd.get_stalls() == []

        # Stop beating long enough to trigger a stall
        time.sleep(0.11)
        stalls = wd.get_stalls()
        assert len(stalls) >= 1
        assert stalls[0]["elapsed_ms"] >= 40.0
        assert len(events) >= 1

        # Recovery recorded on next beat
        wd.beat()
        recovered = wd.get_stalls()
        assert recovered[-1]["recovered_ms"] is not None
    finally:
        wd.stop()
        wd.stop()  # idempotent


# ---------------------------------------------------------------------------
# #290 sweep_obsolete_caches
# ---------------------------------------------------------------------------


def test_sweep_obsolete_caches_safety_and_age(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile = tmp_path / "profile"
    cache_dir = profile / "cache"
    cache_dir.mkdir(parents=True)

    now = 1_800_000_000.0
    old_mtime = now - 48 * 3600
    fresh_mtime = now - 60

    old_tmp = profile / "orphan.tmp"
    old_part = profile / "dl.part"
    old_bak_tmp = profile / "prefs.json.bak.tmp"
    keep_bak = profile / "prefs.json.bak"
    keep_prefs = profile / "prefs.json"
    fresh_tmp = profile / "active.tmp"
    old_shard = cache_dir / "shard_01.bin"
    fresh_shard = cache_dir / "shard_02.bin"

    for p, mtime, payload in (
        (old_tmp, old_mtime, b"1234"),
        (old_part, old_mtime, b"123456"),
        (old_bak_tmp, old_mtime, b"12"),
        (keep_bak, old_mtime, b"backup"),
        (keep_prefs, old_mtime, b"{}"),
        (fresh_tmp, fresh_mtime, b"now"),
        (old_shard, old_mtime, b"x" * 100),
        (fresh_shard, fresh_mtime, b"y" * 50),
    ):
        p.write_bytes(payload)
        os.utime(p, (mtime, mtime))

    dry = tel.sweep_obsolete_caches(profile, max_age_hours=24.0, dry_run=True, now=now)
    assert dry["removed_count"] == 4
    assert old_tmp.exists()

    # Simulate a reparse-point child file via os.lstat (include st_reparse_tag for Python 3.12+)
    reparse_tmp = profile / "linked.tmp"
    reparse_tmp.write_bytes(b"linkdata")
    os.utime(reparse_tmp, (old_mtime, old_mtime))
    real_lstat = os.lstat

    def _lstat_with_reparse(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path) == reparse_tmp:
            return _fake_stat(stat.S_IFREG, file_attributes=0x400, reparse_tag=0xA000000C, size=8, mtime=old_mtime)
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", _lstat_with_reparse)
    res = tel.sweep_obsolete_caches(profile, max_age_hours=24.0, dry_run=False, now=now)
    assert res["removed_count"] == 4
    assert res["skipped_links"] >= 1
    assert reparse_tmp.exists()
    assert not old_tmp.exists()
    assert not old_part.exists()
    assert not old_bak_tmp.exists()
    assert not old_shard.exists()
    assert keep_bak.exists()
    assert keep_prefs.exists()
    assert fresh_tmp.exists()
    assert fresh_shard.exists()

    with pytest.raises(ValueError):
        tel.sweep_obsolete_caches(Path(profile.anchor))
    with pytest.raises(ValueError):
        tel.sweep_obsolete_caches(str(profile) + "/../other")


# ---------------------------------------------------------------------------
# #291 diff_profile_configs & merge_profile_configs
# ---------------------------------------------------------------------------


def test_diff_and_merge_profile_configs() -> None:
    left = {"theme": "dark", "network": {"dns": "system", "quic": True}, "removed_key": 1}
    right = {"theme": "high_contrast", "network": {"dns": "remote", "quic": True}, "added_key": [1, 2]}

    diff = tel.diff_profile_configs(left, right)
    assert diff["added"] == {"added_key": [1, 2]}
    assert diff["removed"] == {"removed_key": 1}
    assert diff["changed"] == {
        "network.dns": {"left": "system", "right": "remote"},
        "theme": {"left": "dark", "right": "high_contrast"},
    }
    assert diff["unchanged_count"] == 1

    m_overlay = tel.merge_profile_configs(left, right, prefer="overlay")
    assert m_overlay["theme"] == "high_contrast"
    assert m_overlay["network"] == {"dns": "remote", "quic": True}
    assert m_overlay["removed_key"] == 1
    assert m_overlay["added_key"] == [1, 2]

    m_base = tel.merge_profile_configs(left, right, prefer="base")
    assert m_base["theme"] == "dark"
    assert m_base["network"] == {"dns": "system", "quic": True}
    assert m_base["added_key"] == [1, 2]

    # Non-mutating check
    m_overlay["added_key"].append(99)
    assert right["added_key"] == [1, 2]

    with pytest.raises(ValueError):
        tel.merge_profile_configs(left, right, prefer="invalid")


# ---------------------------------------------------------------------------
# #97 export_portable_profile & import_portable_profile
# ---------------------------------------------------------------------------


def test_portable_profile_export_import_and_defenses(tmp_path: Path) -> None:
    src = tmp_path / "src_profile"
    (src / "sub").mkdir(parents=True)
    (src / "prefs.json").write_text('{"theme":"dark"}', encoding="utf-8")
    (src / "sub" / "notes.md").write_text("# Hello", encoding="utf-8")
    (src / "vault.key").write_bytes(b"\x11" * 32)
    (src / "passwords.json").write_text('{"entries":[]}', encoding="utf-8")
    (src / "cache.tmp").write_text("ignore", encoding="utf-8")

    zip_no_vault = tmp_path / "export_clean.zip"
    exp = tel.export_portable_profile(src, zip_no_vault, include_vault=False)
    assert exp["format"] == "XENO_PROFILE_V1"
    assert exp["file_count"] == 2

    dst = tmp_path / "imported"
    imp = tel.import_portable_profile(zip_no_vault, dst)
    assert imp["imported_files"] == 2
    assert (dst / "prefs.json").read_text(encoding="utf-8") == '{"theme":"dark"}'
    assert (dst / "sub" / "notes.md").read_text(encoding="utf-8") == "# Hello"
    assert not (dst / "vault.key").exists()
    assert not (dst / "passwords.json").exists()

    # Include vault exports secret files when explicitly requested
    zip_with_vault = tmp_path / "export_vault.zip"
    exp_v = tel.export_portable_profile(src, zip_with_vault, include_vault=True)
    assert exp_v["file_count"] == 4

    # Tampered member fails SHA-256 verification and leaves target untouched
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(zip_no_vault, "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename.endswith("prefs.json"):
                data = b'{"theme":"evil"}'
            zout.writestr(info, data)
    dst_tampered = tmp_path / "dst_tampered"
    with pytest.raises(ValueError, match="SHA-256|Size mismatch"):
        tel.import_portable_profile(tampered, dst_tampered)
    assert not (dst_tampered / "prefs.json").exists()

    # ZipSlip traversal entry rejected
    slip_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": "XENO_PROFILE_V1", "version": 1, "files": []}))
        zf.writestr("profile/../escape.txt", b"boom")
    with pytest.raises(ValueError, match="ZipSlip|traversal"):
        tel.import_portable_profile(slip_zip, tmp_path / "dst_slip")

    # Symlink entry inside zip rejected
    sym_zip = tmp_path / "sym.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": "XENO_PROFILE_V1", "version": 1, "files": []}))
        zi = zipfile.ZipInfo("profile/evil_link")
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, b"/etc/passwd")
    with pytest.raises(ValueError, match="Symlink"):
        tel.import_portable_profile(sym_zip, tmp_path / "dst_sym")

    # Unmanifested stowaway entry rejected
    extra_zip = tmp_path / "extra.zip"
    with zipfile.ZipFile(extra_zip, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": "XENO_PROFILE_V1", "version": 1, "files": []}))
        zf.writestr("profile/stowaway.txt", b"sneaky")
    with pytest.raises(ValueError, match="mismatch"):
        tel.import_portable_profile(extra_zip, tmp_path / "dst_extra")


# ---------------------------------------------------------------------------
# #87 XVMMmapVault zero-copy get_view / iter_views
# ---------------------------------------------------------------------------


def test_xvm_mmap_vault_zero_copy_views(tmp_path: Path) -> None:
    vp = tmp_path / "vault.mmap"
    vault = XVMMmapVault(str(vp))
    raw_a = b'{"page":"alpha"}'
    comp_a = zlib.compress(raw_a)
    raw_b = b'{"page":"beta"}'
    comp_b = zlib.compress(raw_b)

    vault.put_raw("https://example.com/a", comp_a, len(raw_a), hashlib.sha256(raw_a).hexdigest())
    vault.put_raw("https://example.com/b", comp_b, len(raw_b), hashlib.sha256(raw_b).hexdigest())

    assert vault.get_view("https://missing.example/") is None

    view_a = vault.get_view("https://example.com/a")
    assert isinstance(view_a, memoryview)
    assert view_a.readonly is True
    assert view_a.tobytes() == comp_a
    assert vault.stats()["active_views"] == 1

    # Attempting to resize/append or close while a zero-copy view is exported raises BufferError safely
    raw_c = b'{"page":"gamma"}'
    comp_c = zlib.compress(raw_c)
    with pytest.raises(BufferError):
        vault.put_raw("https://example.com/c", comp_c, len(raw_c), hashlib.sha256(raw_c).hexdigest())
    with pytest.raises(BufferError):
        vault.close()

    # Releasing view allows put_raw and close cleanly
    vault.release_view(view_a)
    assert vault.stats()["active_views"] == 0

    vault.put_raw("https://example.com/c", comp_c, len(raw_c), hashlib.sha256(raw_c).hexdigest())

    # Existing get() API remains intact
    hit = vault.get("https://example.com/c")
    assert hit is not None and hit[0] == raw_c

    # iter_views yields direct read-only memoryviews for every record
    views = list(vault.iter_views())
    assert len(views) == 3
    by_url = {k: v.tobytes() for k, v in views}
    assert by_url["https://example.com/a"] == comp_a
    assert by_url["https://example.com/b"] == comp_b
    assert by_url["https://example.com/c"] == comp_c
    # Direct .release() also unlocks close() safely
    for _k, v in views:
        v.release()
    vault.close()


# ---------------------------------------------------------------------------
# #79 PhishingAllowlistStore & #287 read_http_stream_bounded
# ---------------------------------------------------------------------------


def test_phishing_allowlist_store_and_bak_atomic(tmp_path: Path) -> None:
    store_path = tmp_path / "allowlist.json"
    store = sec.PhishingAllowlistStore(store_path)
    store.add("https://Benign.Example/login", reason="user_verified", include_subdomains=True)
    assert store.is_allowed("benign.example") is True
    assert store.is_allowed("sub.benign.example") is True
    assert store.is_allowed("evil.example") is False

    # Second write creates .bak backup
    store.record_false_positive("benign.example")
    store.record_false_positive("other.example")
    assert Path(f"{store_path}.bak").is_file()

    reloaded = sec.PhishingAllowlistStore(store_path)
    tel_data = reloaded.telemetry()
    assert tel_data["fp_reports_total"] == 3
    assert tel_data["by_domain"]["benign.example"] == 2
    assert tel_data["by_domain"]["other.example"] == 1
    assert reloaded.remove("benign.example") is True
    assert reloaded.is_allowed("benign.example") is False

    # Corrupt file fails closed and backs up to .bak
    bad_path = tmp_path / "bad_allow.json"
    bad_path.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="Corrupt"):
        sec.PhishingAllowlistStore(bad_path)
    assert bad_path.read_text(encoding="utf-8") == "{broken"
    assert Path(f"{bad_path}.bak").is_file()


class _FakeResponse:
    def __init__(self, chunks: List[bytes], *, headers: Dict[str, str] | None = None, delay_s: float = 0.0) -> None:
        self._chunks = list(chunks)
        self.headers = headers or {}
        self._delay_s = delay_s

    def read(self, _n: int = -1) -> bytes:
        if self._delay_s:
            time.sleep(self._delay_s)
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


def test_read_http_stream_bounded() -> None:
    ok_resp = _FakeResponse([b"hello ", b"world"])
    assert sec.read_http_stream_bounded(ok_resp, max_bytes=32, chunk_size=8, chunk_timeout_s=1.0) == b"hello world"

    # Content-Length early rejection before reading
    cl_resp = _FakeResponse([b"x"], headers={"Content-Length": "999999"})
    with pytest.raises(ValueError, match="Content-Length"):
        sec.read_http_stream_bounded(cl_resp, max_bytes=100)

    # Chunk overflow raises immediately
    big_resp = _FakeResponse([b"a" * 50, b"b" * 60])
    with pytest.raises(ValueError, match="exceeded max_bytes"):
        sec.read_http_stream_bounded(big_resp, max_bytes=100, chunk_size=64)

    # Slow chunk raises TimeoutError immediately
    slow_resp = _FakeResponse([b"a"], delay_s=0.12)
    with pytest.raises(TimeoutError):
        sec.read_http_stream_bounded(slow_resp, max_bytes=100, chunk_timeout_s=0.03)

    # Direct socket timeout converts cleanly to TimeoutError
    class _TimeoutResp:
        headers: Dict[str, str] = {}

        def read(self, _n: int = -1) -> bytes:
            raise OSError("timed out waiting for peer")

    with pytest.raises(TimeoutError):
        sec.read_http_stream_bounded(_TimeoutResp(), max_bytes=100)


# ---------------------------------------------------------------------------
# #72 TorLifecycleManager & #73 Pluggable Transport Bridges
# ---------------------------------------------------------------------------


def test_tor_bridge_presets_and_strict_injection_defense() -> None:
    assert netp.OBFS4_PRESET["transport"] == "obfs4"
    assert netp.SNOWFLAKE_PRESET["transport"] == "snowflake"

    lines = netp.format_bridge_torrc_lines(
        ["obfs4 198.51.100.1:443 FINGERPRINT cert=abc iat-mode=0"],
        transport_bin_map={"obfs4": r"C:\Program Files\Tor\obfs4proxy.exe"},
    )
    assert any(line.startswith("ClientTransportPlugin obfs4 exec ") for line in lines)
    assert "UseBridges 1" in lines
    assert any(line.startswith("Bridge obfs4 198.51.100.1:443 ") for line in lines)

    sf_lines = netp.format_bridge_torrc_lines(
        ["snowflake 192.0.2.3:80 2B280B23E1107BB62ABFC40DDCC8824814F80A72"],
        transport_bin_map={"snowflake": "/usr/bin/snowflake-client"},
    )
    assert any("snowflake-client" in line and "-url " in line for line in sf_lines)

    # Missing transport binary fails closed
    with pytest.raises(ValueError, match="Missing transport plugin"):
        netp.format_bridge_torrc_lines(["obfs4 198.51.100.1:443 ABC"], transport_bin_map={})

    # Newlines & control chars strictly rejected
    for bad in (
        "obfs4 1.2.3.4:443\nControlPort 0.0.0.0:9051",
        "obfs4 1.2.3.4:443\r\nBadDirective 1",
        "obfs4 1.2.3.4:443\x00ABC",
        "obfs4 1.2.3.4:443\tABC",
    ):
        with pytest.raises(ValueError):
            netp.format_bridge_torrc_lines([bad], transport_bin_map={"obfs4": "/usr/bin/obfs4proxy"})


def test_tor_lifecycle_manager_sha_verify_start_stop_and_orphan(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    fake_tor = tmp_path / "tor_bin"
    fake_tor.write_bytes(b"FAKE-TOR-BINARY-CONTENT")
    good_sha = hashlib.sha256(b"FAKE-TOR-BINARY-CONTENT").hexdigest()

    spawned: List[List[str]] = []

    class _FakeProc:
        def __init__(self, cmd: List[str], **_kw: Any) -> None:
            spawned.append(cmd)
            self.pid = 54321
            self._alive = True
            self.stdout = io.StringIO("Bootstrapped 100% (done): Done\n")

        def poll(self) -> int | None:
            return None if self._alive else 0

        def terminate(self) -> None:
            self._alive = False

        def kill(self) -> None:
            self._alive = False

        def wait(self, timeout: float | None = None) -> int:
            return 0

    mgr = netp.TorLifecycleManager(
        profile,
        tor_binary=fake_tor,
        expected_sha256=good_sha,
        socks_port=19050,
        control_port=19051,
        popen_factory=_FakeProc,
    )
    assert mgr.verify_binary()["valid"] is True
    assert mgr.verify_binary(expected_sha256="0" * 64)["valid"] is False

    # Wrong SHA fails closed without spawning Tor
    bad_mgr = netp.TorLifecycleManager(profile, tor_binary=fake_tor, expected_sha256="f" * 64, popen_factory=_FakeProc)
    with pytest.raises(ValueError, match="SHA-256"):
        bad_mgr.start()
    assert spawned == []

    # Plant stale orphan pid file and verify cleanup on start
    mgr.tor_dir.mkdir(parents=True, exist_ok=True)
    mgr.pid_path.write_text("9999999\n", encoding="utf-8")

    st = mgr.start(
        bridges=["obfs4 198.51.100.1:443 ABC cert=xyz iat-mode=0"],
        transport_bin_map={"obfs4": "/usr/bin/obfs4proxy"},
    )
    assert st["running"] is True
    assert st["pid"] == 54321
    assert mgr.torrc_path.is_file()
    torrc_txt = mgr.torrc_path.read_text(encoding="utf-8")
    assert "SocksPort 127.0.0.1:19050 IsolateSOCKSAuth" in torrc_txt
    assert "ClientTransportPlugin obfs4 exec /usr/bin/obfs4proxy" in torrc_txt
    assert "UseBridges 1" in torrc_txt
    assert mgr.pid_path.read_text(encoding="utf-8").strip() == "54321"

    parsed = mgr.parse_bootstrap_line("May 01 12:00:00 [notice] Bootstrapped 100% (done): Done")
    # ControlPort KEY=VAL bootstrap format
    parsed_kv = mgr.parse_bootstrap_line("250-status/bootstrap-phase=NOTICE BOOTSTRAP PROGRESS=100 TAG=done SUMMARY=\"Done\"")
    assert parsed_kv["done"] is True and parsed_kv["progress"] == 100
    assert isinstance(parsed, dict)

    assert mgr.stop() is True
    assert mgr.status()["running"] is False
    assert not mgr.pid_path.exists()


# ---------------------------------------------------------------------------
# #96 Expanded MCP Server tools (preserving original 13 tools + 3 resources)
# ---------------------------------------------------------------------------


_MCP_TOKEN = "mcp-v10-secret-token"


class _FakeV10Api(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    def _send(self, code: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self) -> bool:
        if self.headers.get("X-Xeno-Token") != _MCP_TOKEN:
            self._send(403, {"error": "forbidden"})
            return False
        return True

    def do_GET(self) -> None:
        if not self._auth():
            return
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/api/tabs":
            self._send(200, {"tabs": [{"id": "t1", "url": "https://example.com", "active": True}]})
        elif parsed.path == "/api/reading-list":
            self._send(200, {"items": [], "unread_only": qs.get("unread_only", [""])[0], "q": qs.get("q", [""])[0]})
        elif parsed.path == "/api/domain-notes":
            self._send(200, {"host": qs.get("host", [""])[0], "markdown": "# note"})
        elif parsed.path == "/api/unified-search":
            self._send(200, {"query": qs.get("q", [""])[0], "limit": int(qs.get("limit", ["20"])[0]), "results": [], "echo": _MCP_TOKEN})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._auth():
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        if self.path == "/api/tabs/close":
            self._send(200, {"closed": True, "tab_id": body.get("tab_id")})
        elif self.path == "/api/dom-dump":
            self._send(200, {"nodes": [{"tag": "h1", "text": "Hi"}], "max_nodes": body.get("max_nodes")})
        elif self.path == "/api/xl-render-snapshot":
            self._send(200, {"ok": True, "url": body.get("url"), "width": body.get("width"), "height": body.get("height")})
        elif self.path == "/api/reading-list":
            self._send(200, {"ok": True, "action": body.get("action"), "url": body.get("url")})
        elif self.path == "/api/domain-notes":
            self._send(200, {"ok": True, "action": body.get("action"), "host": body.get("host")})
        else:
            self._send(404, {"error": "not found"})


def test_mcp_server_v10_expanded_tools_and_contracts() -> None:
    http = ThreadingHTTPServer(("127.0.0.1", 0), _FakeV10Api)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{http.server_address[1]}"
        srv = mcp_server.McpServer(api=mcp_server.XenoApi(base, _MCP_TOKEN, timeout=5.0))

        # Preserve original 13 tools + add all 7 v10 tools + preserve 3 resources
        listed = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert listed is not None
        names = {t["name"] for t in listed["result"]["tools"]}
        expected_orig = {
            "xeno_health",
            "xeno_navigate",
            "xeno_prefetch",
            "xeno_search",
            "xeno_xvm_stats",
            "xeno_open_native",
            "xeno_sessions",
            "xeno_security_audit",
            "xeno_clean_url",
            "xeno_eval_omnibox",
            "xeno_extract_structured",
            "xeno_adblock_test",
            "xeno_feed_parse",
        }
        expected_new = {
            "list_tabs",
            "close_tab",
            "dom_dump",
            "xl_render_snapshot",
            "reading_list",
            "domain_notes",
            "unified_search",
            "xeno_sanitize_context",
        }
        assert expected_orig <= names
        assert expected_new <= names
        assert len(names) == 21

        res_list = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
        assert res_list is not None
        assert {r["uri"] for r in res_list["result"]["resources"]} == {
            "xeno://shortcuts",
            "xeno://diagnostics",
            "xeno://audit-top200",
        }

        def _call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
            resp = srv.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": name, "arguments": args}})
            assert resp is not None
            return resp["result"]

        tabs = _call("list_tabs", {})
        assert tabs["isError"] is False and "example.com" in tabs["content"][0]["text"]

        closed = _call("close_tab", {"tab_id": "t1"})
        assert closed["isError"] is False and '"closed": true' in closed["content"][0]["text"]
        assert _call("close_tab", {})["isError"] is True

        dump = _call("dom_dump", {"url": "https://example.com", "max_nodes": 5000})
        assert dump["isError"] is False and '"max_nodes": 2000' in dump["content"][0]["text"]

        snap = _call("xl_render_snapshot", {"url": "https://example.com", "width": 1024, "height": 768})
        assert snap["isError"] is False and '"width": 1024' in snap["content"][0]["text"]
        assert _call("xl_render_snapshot", {})["isError"] is True

        rl_list = _call("reading_list", {"action": "list", "unread_only": True, "query": "rust"})
        assert rl_list["isError"] is False and '"q": "rust"' in rl_list["content"][0]["text"]
        rl_add = _call("reading_list", {"action": "add", "url": "https://example.com/a", "tags": ["news"]})
        assert rl_add["isError"] is False and '"action": "add"' in rl_add["content"][0]["text"]
        assert _call("reading_list", {"action": "bad"})["isError"] is True

        dn_get = _call("domain_notes", {"action": "get", "host": "example.com"})
        assert dn_get["isError"] is False and "example.com" in dn_get["content"][0]["text"]
        dn_set = _call("domain_notes", {"action": "set", "host": "example.com", "markdown": "# hi"})
        assert dn_set["isError"] is False and '"action": "set"' in dn_set["content"][0]["text"]
        assert _call("domain_notes", {"action": "set", "host": "example.com"})["isError"] is True

        us = _call("unified_search", {"query": "xeno", "limit": 999})
        assert us["isError"] is False
        text = us["content"][0]["text"]
        assert '"limit": 100' in text
        assert _MCP_TOKEN not in text  # redacted cleanly
        assert "***" in text
        assert _call("unified_search", {"query": "  "})["isError"] is True

        # api=None returns clean tool error for API tools
        offline_srv = mcp_server.McpServer(api=None)
        resp_off = offline_srv.handle({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "list_tabs", "arguments": {}}})
        assert resp_off is not None and resp_off["result"]["isError"] is True
    finally:
        http.shutdown()
        http.server_close()
