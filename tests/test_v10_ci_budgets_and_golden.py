#!/usr/bin/env python3
"""v10.0 golden XSS/CSP tests, CI budget gate unit tests, and ci.yml contract tests (#76, #99, #288, #289)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import check_ci_budgets as budgets  # noqa: E402
import xeno_host_dialogs as dlg  # noqa: E402
import xeno_offline_reader as offline_reader  # noqa: E402
import xeno_power_features as power_features  # noqa: E402
import xeno_smart_ux as smart_ux  # noqa: E402

STRICT_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
)

HOSTILE_PAYLOADS: Tuple[str, ...] = (
    "<script>alert(1)</script>",
    "javascript:alert(1)",
    "</style><img src=x onerror=alert(1)>",
)


def _assert_no_raw_xss(doc: str, *, allow_js_text: bool = True) -> None:
    low = doc.lower()
    assert "<script" not in low, f"raw <script found in output: {doc[:400]!r}"
    assert "</style><img" not in low, f"style breakout found in output: {doc[:400]!r}"
    assert "<img " not in low, f"raw <img found in output: {doc[:400]!r}"
    assert "<svg " not in low, f"raw <svg found in output: {doc[:400]!r}"
    assert 'href="javascript:' not in low, f"executable javascript href found: {doc[:400]!r}"
    assert "href='javascript:" not in low, f"executable javascript href found: {doc[:400]!r}"
    if not allow_js_text:
        assert "javascript:" not in low


def _assert_strict_csp(doc: str) -> None:
    assert STRICT_CSP_META in doc, f"missing strict CSP meta tag in: {doc[:300]!r}"


# ---------------------------------------------------------------------------
# 1. Golden XSS & CSP suite across xeno_host_dialogs.py
# ---------------------------------------------------------------------------


def _host_dialog_html_cases(payload: str) -> List[Tuple[str, Callable[[], str]]]:
    return [
        (
            "build_offline_error_html",
            lambda: dlg.build_offline_error_html(payload, error_status=payload),
        ),
        (
            "format_site_storage_report_html",
            lambda: dlg.format_site_storage_report_html(
                payload,
                {"localStorage": {"count": 1, "bytes": 64, "keys": [payload]}, "error": payload},
                purged={payload: payload},
            ),
        ),
        (
            "format_tls_certificate_report_html",
            lambda: dlg.format_tls_certificate_report_html(
                {
                    "host": payload,
                    "subject": {"CN": payload},
                    "issuer": {"CN": payload},
                    "san": [payload],
                    "protocol": payload,
                    "cipher": payload,
                    "fingerprint_sha256": payload,
                    "error": payload,
                }
            ),
        ),
        (
            "format_privacy_toggles_html",
            lambda: dlg.format_privacy_toggles_html({"doh_preset": payload}, ephemeral=True, burn_targets=2),
        ),
        (
            "format_diagnostics_gui_summary_html",
            lambda: dlg.format_diagnostics_gui_summary_html(
                {payload: payload},
                {"supported": True, "gdi_objects": 12, "user_objects": 8},
            ),
        ),
        (
            "format_integrity_report_html",
            lambda: dlg.format_integrity_report_html(
                {
                    "ok": False,
                    "algorithm": payload,
                    "verified": 1,
                    "missing": [payload],
                    "mismatched": [{"path": payload, "expected": payload, "actual": payload}],
                    "extra": [payload],
                    "errors": [payload],
                }
            ),
        ),
        (
            "format_memory_budget_html",
            lambda: dlg.format_memory_budget_html(
                {
                    "rss_bytes": 120 * 1024 * 1024,
                    "budget_mb": 150.0,
                    "tab_count": 10,
                    "note": payload,
                    "error": payload,
                    "processes": [{"name": payload, "rss_bytes": 1024, "level": payload}],
                }
            ),
        ),
        (
            "format_cold_start_html",
            lambda: dlg.format_cold_start_html(
                {"total_ms": 210.5, "budget_ms": 400.0, "phases": {payload: 12.3}, "error": payload}
            ),
        ),
        (
            "format_crash_dumps_html",
            lambda: dlg.format_crash_dumps_html(
                [
                    {
                        "timestamp": payload,
                        "filename": payload,
                        "exception": payload,
                        "message": payload,
                        "minidump": payload,
                        "redacted": True,
                    }
                ],
                dump_dir=payload,
                max_files=10,
            ),
        ),
        (
            "format_unified_search_html",
            lambda: dlg.format_unified_search_html(
                payload,
                [{"kind": payload, "title": payload, "url": payload, "snippet": payload, "score": 0.9}],
            ),
        ),
        (
            "format_profiles_summary_html",
            lambda: dlg.format_profiles_summary_html(
                [{"slug": payload, "name": payload, "path": payload, "active": True, "size_bytes": 4096}],
                active_profile=payload,
                root_dir=payload,
            ),
        ),
    ]


def test_every_host_dialog_html_builder_is_covered() -> None:
    discovered = sorted(
        name
        for name in dir(dlg)
        if callable(getattr(dlg, name)) and name.endswith("_html") and not name.startswith("_")
    )
    covered = sorted(name for name, _fn in _host_dialog_html_cases("x"))
    assert covered == discovered


@pytest.mark.parametrize("payload", HOSTILE_PAYLOADS)
def test_host_dialogs_strict_csp_and_xss_golden(payload: str) -> None:
    assert dlg.CSP_HEADER_VALUE == "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"
    for name, builder in _host_dialog_html_cases(payload):
        out = builder()
        _assert_strict_csp(out)
        _assert_no_raw_xss(out)
        if "<" in payload:
            assert "&lt;" in out, f"{name} did not HTML-escape payload {payload!r}"


def test_host_dialog_safe_links_block_javascript_and_ctrl_chars() -> None:
    js_search = dlg.format_unified_search_html(
        "test",
        [
            {"kind": "bookmark", "title": "Bad", "url": "javascript:alert(1)", "snippet": "nope", "score": 1.0},
            {"kind": "bookmark", "title": "Ctrl", "url": "https://ok.test/\nalert(1)", "snippet": "nope", "score": 0.5},
            {"kind": "bookmark", "title": "Good", "url": "https://example.com/?a=1&b=2", "snippet": "ok", "score": 0.8},
        ],
    )
    _assert_strict_csp(js_search)
    _assert_no_raw_xss(js_search)
    assert 'href="https://example.com/?a=1&amp;b=2"' in js_search
    assert 'href="javascript:' not in js_search.lower()
    assert 'href="https://ok.test/' not in js_search

    ctrl_err = dlg.build_offline_error_html("https://example.com/\r\nfoo", "TIMEOUT")
    _assert_strict_csp(ctrl_err)
    assert 'class="btn"' not in ctrl_err


# ---------------------------------------------------------------------------
# 2. Read-only XSS/CSP verification of external HTML generators
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("payload", HOSTILE_PAYLOADS)
def test_external_html_generators_escape_xss_read_only(payload: str) -> None:
    ntp_html = power_features.build_speed_dial_ntp_html(
        tiles=[{"title": payload, "url": payload, "badge": payload}],
        stats={payload: payload},
        recent_tabs=[{"title": payload, "url": payload}],
        theme=payload,
    )
    _assert_no_raw_xss(ntp_html)
    assert "href=\"#\"" in ntp_html or "javascript:" not in ntp_html.lower()

    md_payload = f"# {payload}\n\n[evil]({payload})\n\n- {payload}"
    md_html = power_features.format_json_or_markdown_html(md_payload, content_type="markdown")
    _assert_no_raw_xss(md_html)

    json_html = power_features.format_json_or_markdown_html(json.dumps({"k": payload}), content_type="json")
    _assert_no_raw_xss(json_html)

    # For _build_safe_reader_html, only pass http(s) links to reflect _SafeTextExtractor filtering;
    # hostile payloads still hit title, url, and text_summary.
    reader_html = offline_reader._build_safe_reader_html(
        title=payload,
        url=payload,
        text_summary=payload,
        links=["https://example.com/a?x=1&y=2"],
    )
    _assert_no_raw_xss(reader_html)

    diag_html = smart_ux.build_diagnostics_html({payload: payload, "nested": {"x": payload}})
    assert "Content-Security-Policy" in diag_html
    _assert_no_raw_xss(diag_html)


# ---------------------------------------------------------------------------
# 3. v10 text formatter coverage
# ---------------------------------------------------------------------------


def test_v10_text_formatters() -> None:
    mem_ok = dlg.format_memory_budget_text(
        {
            "rss_bytes": 96 * 1024 * 1024,
            "xvm_bytes": 8 * 1024 * 1024,
            "budget_mb": 150.0,
            "tab_count": 12,
            "processes": [{"name": "xeno-shell.exe", "rss_bytes": 40 * 1024 * 1024, "level": "ok"}],
        }
    )
    assert "WITHIN BUDGET" in mem_ok
    assert "96.00 MiB" in mem_ok
    assert "8.00 MiB" in mem_ok
    assert "xeno-shell.exe" in mem_ok

    mem_over = dlg.format_memory_budget_text({"rss_mb": 220.0, "budget_mb": 150.0})
    assert "OVER BUDGET" in mem_over
    mem_unavail = dlg.format_memory_budget_text({"supported": False})
    assert "UNAVAILABLE" in mem_unavail

    cs_pass = dlg.format_cold_start_text(
        {"phases": [{"phase": "init", "ms": 40.0}, {"phase": "webview", "ms": 120.5}], "budget_ms": 400.0}
    )
    assert "PASS" in cs_pass
    assert "160.50 ms" in cs_pass
    cs_fail = dlg.format_cold_start_text({"total_ms": 550.0}, budget_ms=400.0)
    assert "OVER BUDGET" in cs_fail

    assert "No crash dumps recorded." in dlg.format_crash_dumps_text([])
    dumps_txt = dlg.format_crash_dumps_text(
        [{"ts": "2027-01-01T00:00:00Z", "filename": "c1.json", "exception": "ValueError", "message": "boom", "minidump": "c1.dmp"}],
        dump_dir="C:/dumps",
        max_files=10,
    )
    assert "c1.json" in dumps_txt
    assert "max 10" in dumps_txt
    assert "c1.dmp" in dumps_txt

    assert "No matching entries found." in dlg.format_unified_search_text("abc", [])
    search_txt = dlg.format_unified_search_text(
        "rust",
        [{"kind": "note", "title": "Rust Shell", "url": "https://example.org", "snippet": "fast", "score": 1.5}],
    )
    assert "[NOTE] [1.50] Rust Shell" in search_txt

    assert "No profiles found." in dlg.format_profiles_summary_text([])
    prof_txt = dlg.format_profiles_summary_text(
        ["default", {"slug": "work", "name": "Work", "size_bytes": 2048, "path": "C:/p/work"}],
        active_profile="work",
        root_dir="C:/p",
    )
    assert "ACTIVE" in prof_txt
    assert "DEFAULT" in prof_txt
    assert "2.0 KiB" in prof_txt

    assert "No matching open tabs." in dlg.format_domain_switcher_text([], query="none")
    dom_flat = dlg.format_domain_switcher_text(
        [
            {"origin": "https://a.example", "index": 0, "title": "Alpha", "url": "https://a.example/1", "active": True},
            {"origin": "https://a.example", "index": 2, "title": "Alpha 2", "url": "https://a.example/2"},
            {"origin": "https://b.example", "index": 1, "title": "Beta", "url": "https://b.example/"},
        ],
        query="example",
    )
    assert "3 tab(s), 2 domain(s)" in dom_flat
    assert "* #0 Alpha" in dom_flat

    dom_grouped = dlg.format_domain_switcher_text(
        {"a.example": [{"title": "One", "url": "https://a.example/one"}]}
    )
    assert "[a.example] (1)" in dom_grouped


# ---------------------------------------------------------------------------
# 4. tools/check_ci_budgets.py unit & CLI tests
# ---------------------------------------------------------------------------


def _sample_bench(
    *,
    p2_fps: float = 55.2,
    opaque_mpx: float = 340.5,
    dirty_fps: float = 142.0,
    sink: str = "123456789",
) -> str:
    return "\n".join(
        [
            "BENCH|xl_dom|12.500|1024.0 MB/s",
            f"BENCH|xl_paint_opaque|15.000|{opaque_mpx:.1f} Mpx/s",
            f"BENCH|xl_layout_p2|362.000|{p2_fps:.1f} fps",
            f"BENCH|xl_layout_paint_dirty|422.500|{dirty_fps:.1f} fps",
            f"ALL_KERNELS_OK|sink={sink}",
        ]
    ) + "\n"


def test_parse_bench_output_and_parity_pass() -> None:
    gcc_out = _sample_bench(p2_fps=55.2, opaque_mpx=340.5, dirty_fps=142.0, sink="987654")
    ftlc_out = _sample_bench(p2_fps=48.0, opaque_mpx=260.0, dirty_fps=115.0, sink="987654")
    parsed = budgets.parse_bench_output(gcc_out)
    assert parsed["sink"] == "987654"
    assert parsed["malformed_lines"] == []
    assert parsed["benchmarks"]["xl_layout_p2"]["metric_value"] == pytest.approx(55.2)
    assert parsed["benchmarks"]["xl_layout_p2"]["metric_unit"] == "fps"

    res = budgets.check_benchmark_parity_and_floors(gcc_out, ftlc_out)
    assert res["ok"] is True, res["errors"]
    assert res["sink_parity"] is True
    assert len(res["rows"]) == 4


def test_bench_sink_mismatch_and_missing_sink_fail() -> None:
    mismatch = budgets.check_benchmark_parity_and_floors(
        _sample_bench(sink="111"),
        _sample_bench(sink="222"),
    )
    assert mismatch["ok"] is False
    assert mismatch["sink_parity"] is False
    assert any("sink mismatch" in e for e in mismatch["errors"])

    missing_sink = budgets.check_benchmark_parity_and_floors(
        "BENCH|xl_paint_opaque|10.0|300.0 Mpx/s\nBENCH|xl_layout_p2|10.0|50.0 fps\nBENCH|xl_layout_paint_dirty|10.0|120.0 fps\n",
        _sample_bench(sink="111"),
    )
    assert missing_sink["ok"] is False
    assert any("missing ALL_KERNELS_OK" in e for e in missing_sink["errors"])


def test_bench_floor_regressions_and_missing_kernel_fail() -> None:
    reg_p2 = budgets.check_benchmark_parity_and_floors(_sample_bench(p2_fps=39.9), _sample_bench())
    assert reg_p2["ok"] is False
    assert any("xl_layout_p2" in e and "regressed" in e for e in reg_p2["errors"])

    reg_op = budgets.check_benchmark_parity_and_floors(_sample_bench(), _sample_bench(opaque_mpx=199.9))
    assert reg_op["ok"] is False
    assert any("xl_paint_opaque" in e for e in reg_op["errors"])

    reg_dirty = budgets.check_benchmark_parity_and_floors(_sample_bench(dirty_fps=99.0), _sample_bench())
    assert reg_dirty["ok"] is False
    assert any("xl_layout_paint_dirty" in e for e in reg_dirty["errors"])

    missing_bench = budgets.check_benchmark_parity_and_floors("ALL_KERNELS_OK|sink=1\n")
    assert missing_bench["ok"] is False
    assert any("missing benchmark" in e for e in missing_bench["errors"])


def test_artifact_budgets_and_markdown_diff_table(tmp_path: Path) -> None:
    assert budgets.DEFAULT_SHELL_MAX_BYTES == 1_150_000
    assert budgets.DEFAULT_KERNEL_MAX_BYTES == 350_000

    shell_ok = tmp_path / "xeno-shell.exe"
    shell_ok.write_bytes(b"\x00" * 900_000)
    kdir = tmp_path / "kernels"
    kdir.mkdir()
    (kdir / "xl_dom.dll").write_bytes(b"\x01" * 120_000)
    (kdir / "libxl_paint.so").write_bytes(b"\x02" * 100_000)

    baseline = {"artifacts": {"xeno-shell.exe": 800_000, "xl_dom.dll": 150_000}}
    res = budgets.check_artifact_budgets(
        shell_exe=shell_ok,
        kernels_dir=kdir,
        baseline_sizes=baseline["artifacts"],
    )
    assert res["ok"] is True, res["errors"]
    by_name = {a["name"]: a for a in res["artifacts"]}
    assert by_name["xeno-shell.exe"]["delta_bytes"] == 100_000
    assert by_name["xeno-shell.exe"]["delta_pct"] == pytest.approx(12.5)
    assert by_name["xl_dom.dll"]["delta_bytes"] == -30_000
    assert by_name["xl_dom.dll"]["delta_pct"] == pytest.approx(-20.0)
    assert by_name["libxl_paint.so"]["baseline_bytes"] is None

    md = budgets.render_markdown_report({"ok": True, "artifacts": res, "errors": []})
    assert "| `xeno-shell.exe` | 900000 | 1150000 | +250000 | 800000 | +100000 | +12.50% | PASS |" in md
    assert "| `xl_dom.dll` | 120000 | 350000 | +230000 | 150000 | -30000 | -20.00% | PASS |" in md
    assert "| `libxl_paint.so` | 100000 | 350000 | +250000 | N/A | N/A | N/A | PASS |" in md

    # Exact v12 budget ceiling passes
    shell_edge = tmp_path / "xeno-shell-edge.exe"
    shell_edge.write_bytes(b"\x00" * 1_150_000)
    kdir_edge = tmp_path / "kernels_edge"
    kdir_edge.mkdir()
    (kdir_edge / "xl_edge.dll").write_bytes(b"\x01" * 350_000)
    assert budgets.check_artifact_budgets(shell_exe=shell_edge, kernels_dir=kdir_edge)["ok"] is True

    # Over-budget shell & kernel fail
    shell_big = tmp_path / "xeno-shell-big.exe"
    shell_big.write_bytes(b"\x00" * 1_150_001)
    (kdir / "xl_layout.dll").write_bytes(b"\x03" * 350_001)
    fail_res = budgets.check_artifact_budgets(shell_exe=shell_big, kernels_dir=kdir)
    assert fail_res["ok"] is False
    assert any("xeno-shell-big.exe" in e for e in fail_res["errors"])
    assert any("xl_layout.dll" in e for e in fail_res["errors"])

    # Empty kernels dir fails
    empty_k = tmp_path / "empty_kernels"
    empty_k.mkdir()
    assert budgets.check_artifact_budgets(kernels_dir=empty_k)["ok"] is False


def test_parse_callgrind_summary_formats() -> None:
    raw = "\n".join(
        [
            "version: 1",
            "creator: callgrind-3.22.0",
            "events: Ir Dr Dw",
            "summary: 12345678 4567890 1234567",
        ]
    )
    parsed = budgets.parse_callgrind_summary(raw)
    assert parsed["found"] is True
    assert parsed["source"] == "summary"
    assert parsed["Ir"] == 12_345_678
    assert parsed["Dr"] == 4_567_890
    assert parsed["Dw"] == 1_234_567
    assert parsed["events"] == {"Ir": 12_345_678, "Dr": 4_567_890, "Dw": 1_234_567}

    ir_only = budgets.parse_callgrind_summary("events: Ir\nsummary: 999001\n")
    assert ir_only["found"] is True
    assert ir_only["Ir"] == 999_001
    assert ir_only["Dr"] is None
    assert ir_only["Dw"] is None

    annotated = "\n".join(
        [
            "--------------------------------------------------------------------------------",
            "Ir             Dr            Dw",
            "--------------------------------------------------------------------------------",
            "2,345,678 (100.0%)  789,012 (100.0%)  345,678 (100.0%)  PROGRAM TOTALS",
        ]
    )
    ann_parsed = budgets.parse_callgrind_summary(annotated)
    assert ann_parsed["found"] is True
    assert ann_parsed["source"] == "program_totals"
    assert ann_parsed["Ir"] == 2_345_678
    assert ann_parsed["Dr"] == 789_012
    assert ann_parsed["Dw"] == 345_678

    totals_only = budgets.parse_callgrind_summary("events: Ir Dr\ntotals: 500 250\n")
    assert totals_only["found"] is True
    assert totals_only["source"] == "totals"
    assert totals_only["Ir"] == 500
    assert totals_only["Dr"] == 250
    assert totals_only["Dw"] is None

    empty = budgets.parse_callgrind_summary("no callgrind data here\n")
    assert empty["found"] is False
    assert empty["events"] == {}
    assert empty["Ir"] is None
    assert empty["Dr"] is None
    assert empty["Dw"] is None


def test_check_cycle_budgets_enforcement() -> None:
    bench_res = budgets.check_benchmark_parity_and_floors(_sample_bench(), _sample_bench())
    assert bench_res["ok"] is True

    unenforced = budgets.check_cycle_budgets(bench_res["rows"], bench_res["rows"])
    assert unenforced["ok"] is True
    assert unenforced["enforced"] is False
    assert unenforced["violations"] == []

    passing = budgets.check_cycle_budgets(bench_res["rows"], bench_res["rows"], max_kernel_ms=500.0)
    assert passing["ok"] is True
    assert passing["enforced"] is True
    assert len(passing["checks"]) == 8

    failing = budgets.check_cycle_budgets(
        [{"kernel": "xl_dom", "ms": 12.5}],
        [{"kernel": "xl_layout_paint_dirty", "ms": 422.5}],
        max_kernel_ms=400.0,
    )
    assert failing["ok"] is False
    assert len(failing["violations"]) == 1
    assert failing["violations"][0]["compiler"] == "FTLC"
    assert failing["violations"][0]["kernel"] == "xl_layout_paint_dirty"
    assert any("xl_layout_paint_dirty" in e for e in failing["errors"])

    bad_limit = budgets.check_cycle_budgets(bench_res["rows"], None, max_kernel_ms=0.0)
    assert bad_limit["ok"] is False
    assert any("invalid cycle budget ceiling" in e for e in bad_limit["errors"])


def test_check_ci_budgets_cli_exit_codes(tmp_path: Path) -> None:
    script = str(ROOT / "tools" / "check_ci_budgets.py")
    gcc_p = tmp_path / "gcc.txt"
    ftlc_p = tmp_path / "ftlc.txt"
    base_p = tmp_path / "baseline.json"
    md_p = tmp_path / "summary.md"
    shell_p = tmp_path / "xeno-shell.exe"
    kdir = tmp_path / "kernels"
    kdir.mkdir()
    (kdir / "libxl_dom.so").write_bytes(b"a" * 50_000)
    shell_p.write_bytes(b"b" * 500_000)
    gcc_p.write_text(_sample_bench(sink="42"), encoding="utf-8")
    ftlc_p.write_text(_sample_bench(sink="42"), encoding="utf-8")
    base_p.write_text(json.dumps({"xeno-shell.exe": 400_000}), encoding="utf-8")

    ok_proc = subprocess.run(
        [
            sys.executable,
            script,
            "--gcc-out",
            str(gcc_p),
            "--ftlc-out",
            str(ftlc_p),
            "--shell-exe",
            str(shell_p),
            "--kernels-dir",
            str(kdir),
            "--baseline-json",
            str(base_p),
            "--markdown",
            str(md_p),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_proc.returncode == 0, ok_proc.stderr + ok_proc.stdout
    payload = json.loads(ok_proc.stdout)
    assert payload["ok"] is True
    assert payload["benchmarks"]["sink_parity"] is True
    md_text = md_p.read_text(encoding="utf-8")
    assert "Sink parity: **PASS**" in md_text
    assert "+25.00%" in md_text

    # Sink mismatch -> exit 1
    ftlc_p.write_text(_sample_bench(sink="99"), encoding="utf-8")
    bad_proc = subprocess.run(
        [sys.executable, script, "--gcc-out", str(gcc_p), "--ftlc-out", str(ftlc_p)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_proc.returncode == 1
    assert "sink mismatch" in bad_proc.stdout

    # Cycle budget & callgrind flags
    ftlc_p.write_text(_sample_bench(sink="42"), encoding="utf-8")
    cg_p = tmp_path / "callgrind.out"
    cg_p.write_text("events: Ir Dr Dw\nsummary: 1000000 250000 125000\n", encoding="utf-8")
    cg_md_p = tmp_path / "cg_summary.md"
    cg_ok = subprocess.run(
        [
            sys.executable,
            script,
            "--gcc-out",
            str(gcc_p),
            "--ftlc-out",
            str(ftlc_p),
            "--cycle-budget-ms",
            "500",
            "--callgrind-out",
            str(cg_p),
            "--markdown",
            str(cg_md_p),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cg_ok.returncode == 0, cg_ok.stderr + cg_ok.stdout
    cg_payload = json.loads(cg_ok.stdout)
    assert cg_payload["cycle_budgets"]["ok"] is True
    assert cg_payload["callgrind"]["Ir"] == 1_000_000
    assert cg_payload["callgrind"]["Dr"] == 250_000
    assert cg_payload["callgrind"]["Dw"] == 125_000
    cg_md = cg_md_p.read_text(encoding="utf-8")
    assert "### Cycle / Latency Budgets" in cg_md
    assert "### Valgrind Callgrind Summary" in cg_md
    assert "1,000,000" in cg_md

    # Callgrind alone succeeds
    cg_only = subprocess.run(
        [sys.executable, script, "--callgrind-out", str(cg_p), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cg_only.returncode == 0, cg_only.stderr + cg_only.stdout
    assert json.loads(cg_only.stdout)["callgrind"]["found"] is True

    # Missing callgrind file -> exit 1
    cg_missing = subprocess.run(
        [sys.executable, script, "--callgrind-out", str(tmp_path / "missing.cg")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cg_missing.returncode == 1
    assert "Callgrind output missing" in cg_missing.stdout

    # Cycle budget violation -> exit 1
    cyc_fail = subprocess.run(
        [
            sys.executable,
            script,
            "--gcc-out",
            str(gcc_p),
            "--cycle-budget-ms",
            "100",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cyc_fail.returncode == 1
    assert "exceeded cycle/latency budget" in cyc_fail.stdout

    # No args -> exit 1
    empty_proc = subprocess.run([sys.executable, script], capture_output=True, text=True, check=False)
    assert empty_proc.returncode == 1


# ---------------------------------------------------------------------------
# 5. .github/workflows/ci.yml PyYAML contract tests
# ---------------------------------------------------------------------------


def _load_ci_workflow() -> Dict[str, Any]:
    wf_path = ROOT / ".github" / "workflows" / "ci.yml"
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _job_text(job: Dict[str, Any]) -> str:
    parts: List[str] = []
    for step in job.get("steps") or []:
        parts.append(str(step.get("name") or ""))
        parts.append(str(step.get("uses") or ""))
        parts.append(str(step.get("run") or ""))
    return "\n".join(parts)


def test_ci_workflow_wires_budget_gate_and_preserves_contracts() -> None:
    wf = _load_ci_workflow()
    jobs = wf["jobs"]

    bench = jobs["bench-ftlc-linux"]
    bench_text = _job_text(bench)
    assert "actions/setup-python@v7" in bench_text
    assert "python tools/check_ci_budgets.py" in bench_text
    assert "--gcc-out /tmp/out_gcc.txt" in bench_text
    assert "--ftlc-out /tmp/out_ftlc.txt" in bench_text
    assert "GITHUB_STEP_SUMMARY" in bench_text
    assert "sha256sum -c -" in bench_text

    rust = jobs["test-rust-shell"]
    rust_text = _job_text(rust)
    assert "clippy --all-targets -- -D warnings" in rust_text
    assert "python tools/check_ci_budgets.py" in rust_text
    assert "native_host_rs/target/release/xeno-shell.exe" in rust_text
    assert "--shell-max-bytes 1150000" in rust_text
    assert "960000" not in rust_text
    assert "GITHUB_STEP_SUMMARY" in rust_text

    linux_text = _job_text(jobs["test-linux"])
    for tool_path in (
        "tools/check_ci_budgets.py",
        "tools/analyze_session_logs.py",
        "tools/build_linux_pkg.py",
        "tools/verify_gui_v9.py",
        "tools/xeno_cli.py",
        "tools/xeno_mod_sdk.py",
        "tools/sign_windows_release.py",
        "tools/build_c99_lto.py",
        "tools/build_rust_pgo.py",
    ):
        assert tool_path in linux_text, f"test-linux mypy missing {tool_path}"

    for job_name in ("test-linux", "test-macos", "test-windows"):
        assert "pyyaml" in _job_text(jobs[job_name]), f"{job_name} missing pyyaml"

    macos_if = str(jobs["test-macos"].get("if") or "")
    assert "workflow_dispatch" in macos_if
    assert "schedule" in macos_if
    assert "push" not in macos_if
    assert "pull_request" not in macos_if
