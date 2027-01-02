#!/usr/bin/env python3
"""C99/FTLC benchmark regression gate & artifact size budget checker (#99, #288).

Pure stdlib CLI and library safe for headless Linux/macOS/Windows CI runners.

Checks supported:
  - Parses C99/FTLC benchmark stdout lines:
      BENCH|<name>|<ms>|<value unit>
      ALL_KERNELS_OK|sink=<digits>
  - Enforces regression floors (defaults: xl_layout_p2 >= 40 fps,
    xl_paint_opaque >= 200 Mpx/s, xl_layout_paint_dirty >= 100 fps).
  - Enforces bit-exact identical GCC vs FTLC sink when both outputs are given.
  - Enforces artifact size budgets (xeno-shell.exe <= 960000 B, C99 kernel
    DLLs/SOs/dylibs <= 300000 B each).
  - Computes PR-vs-baseline byte/% diff tables in Markdown and JSON.

Exit codes:
  0  all requested checks passed
  1  any regression, sink mismatch, budget violation, or invalid/missing input
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "DEFAULT_PERF_FLOORS",
    "DEFAULT_SHELL_MAX_BYTES",
    "DEFAULT_KERNEL_MAX_BYTES",
    "KERNEL_BINARY_SUFFIXES",
    "parse_bench_output",
    "check_benchmark_parity_and_floors",
    "load_baseline_sizes",
    "check_artifact_budgets",
    "render_markdown_report",
    "run_checks",
    "main",
]

DEFAULT_PERF_FLOORS: Dict[str, Tuple[float, str]] = {
    "xl_layout_p2": (40.0, "fps"),
    "xl_paint_opaque": (200.0, "Mpx/s"),
    "xl_layout_paint_dirty": (100.0, "fps"),
}
DEFAULT_SHELL_MAX_BYTES = 960_000
DEFAULT_KERNEL_MAX_BYTES = 300_000
KERNEL_BINARY_SUFFIXES: Tuple[str, ...] = (".dll", ".so", ".dylib")

_METRIC_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")
_SINK_RE = re.compile(r"^ALL_KERNELS_OK\|sink=(\d+)\s*$")


def _parse_metric(raw: str) -> Tuple[Optional[float], str]:
    match = _METRIC_RE.match(raw)
    if not match:
        return None, raw.strip()
    try:
        value = float(match.group(1))
    except ValueError:
        return None, raw.strip()
    return value, match.group(2).strip()


def parse_bench_output(text: str) -> Dict[str, Any]:
    """Parse ``BENCH|name|ms|metric`` and ``ALL_KERNELS_OK|sink=...`` stdout."""
    benchmarks: Dict[str, Dict[str, Any]] = {}
    sink: Optional[str] = None
    malformed_lines: List[str] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("BENCH|"):
            parts = line.split("|")
            if len(parts) != 4 or not parts[1].strip():
                malformed_lines.append(line)
                continue
            name = parts[1].strip()
            try:
                elapsed_ms = float(parts[2].strip())
            except ValueError:
                malformed_lines.append(line)
                continue
            metric_raw = parts[3].strip()
            metric_value, metric_unit = _parse_metric(metric_raw)
            benchmarks[name] = {
                "ms": elapsed_ms,
                "metric_raw": metric_raw,
                "metric_value": metric_value,
                "metric_unit": metric_unit,
            }
        elif line.startswith("ALL_KERNELS_OK|"):
            sm = _SINK_RE.match(line)
            if not sm:
                malformed_lines.append(line)
                continue
            sink = sm.group(1)

    return {
        "benchmarks": benchmarks,
        "sink": sink,
        "malformed_lines": malformed_lines,
    }


def _check_single_floors(
    label: str,
    parsed: Mapping[str, Any],
    floors: Mapping[str, Tuple[float, str]],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    checks: List[Dict[str, Any]] = []
    errors: List[str] = []

    if parsed.get("malformed_lines"):
        errors.append(
            f"{label}: {len(parsed['malformed_lines'])} malformed benchmark line(s)"
        )
    if parsed.get("sink") is None:
        errors.append(f"{label}: missing ALL_KERNELS_OK|sink=<digits> line")

    benches = parsed.get("benchmarks") or {}
    for name, (floor_val, floor_unit) in floors.items():
        entry = benches.get(name)
        if not isinstance(entry, Mapping):
            errors.append(f"{label}: missing benchmark '{name}' (floor >= {floor_val:g} {floor_unit})")
            checks.append(
                {
                    "compiler": label,
                    "kernel": name,
                    "value": None,
                    "unit": floor_unit,
                    "floor": floor_val,
                    "floor_unit": floor_unit,
                    "ok": False,
                    "reason": "missing",
                }
            )
            continue
        val = entry.get("metric_value")
        unit = str(entry.get("metric_unit") or "")
        if val is None:
            errors.append(
                f"{label}: unparseable metric '{entry.get('metric_raw')}' for '{name}'"
            )
            checks.append(
                {
                    "compiler": label,
                    "kernel": name,
                    "value": None,
                    "unit": unit,
                    "floor": floor_val,
                    "floor_unit": floor_unit,
                    "ok": False,
                    "reason": "unparseable_metric",
                }
            )
            continue
        unit_ok = unit.lower() == floor_unit.lower()
        ok = unit_ok and float(val) >= float(floor_val)
        reason = ""
        if not unit_ok:
            reason = f"unit mismatch ({unit!r} != {floor_unit!r})"
            errors.append(f"{label}: {name} {reason}")
        elif float(val) < float(floor_val):
            reason = f"{float(val):.1f} {unit} < floor {floor_val:g} {floor_unit}"
            errors.append(f"{label}: {name} regressed ({reason})")
        checks.append(
            {
                "compiler": label,
                "kernel": name,
                "value": float(val),
                "unit": unit,
                "floor": float(floor_val),
                "floor_unit": floor_unit,
                "ok": ok,
                "reason": reason,
            }
        )
    return checks, errors


def check_benchmark_parity_and_floors(
    gcc_text: Optional[str] = None,
    ftlc_text: Optional[str] = None,
    *,
    floors: Optional[Mapping[str, Tuple[float, str]]] = None,
) -> Dict[str, Any]:
    """Validate GCC/FTLC sink parity and regression floors."""
    active_floors = dict(DEFAULT_PERF_FLOORS if floors is None else floors)
    gcc_parsed = parse_bench_output(gcc_text) if gcc_text is not None else None
    ftlc_parsed = parse_bench_output(ftlc_text) if ftlc_text is not None else None

    floor_checks: List[Dict[str, Any]] = []
    errors: List[str] = []

    if gcc_parsed is not None:
        c, e = _check_single_floors("GCC", gcc_parsed, active_floors)
        floor_checks.extend(c)
        errors.extend(e)
    if ftlc_parsed is not None:
        c, e = _check_single_floors("FTLC", ftlc_parsed, active_floors)
        floor_checks.extend(c)
        errors.extend(e)

    sink_parity: Optional[bool] = None
    if gcc_parsed is not None and ftlc_parsed is not None:
        gs = gcc_parsed.get("sink")
        fs = ftlc_parsed.get("sink")
        if gs is not None and fs is not None:
            sink_parity = gs == fs
            if not sink_parity:
                errors.append(f"sink mismatch: GCC sink={gs} != FTLC sink={fs}")
        else:
            sink_parity = False

    rows: List[Dict[str, Any]] = []
    gcc_benches = (gcc_parsed or {}).get("benchmarks") or {}
    ftlc_benches = (ftlc_parsed or {}).get("benchmarks") or {}
    ordered_names: List[str] = list(gcc_benches.keys())
    for k in ftlc_benches.keys():
        if k not in gcc_benches:
            ordered_names.append(k)

    for name in ordered_names:
        g = gcc_benches.get(name)
        f = ftlc_benches.get(name)
        gm = g["ms"] if isinstance(g, Mapping) else None
        fm = f["ms"] if isinstance(f, Mapping) else None
        ratio = (gm / fm) if (gm is not None and fm is not None and fm > 0) else None
        floor_spec = active_floors.get(name)
        per_kernel_checks = [fc for fc in floor_checks if fc["kernel"] == name]
        kernel_ok = all(fc["ok"] for fc in per_kernel_checks) if per_kernel_checks else True
        rows.append(
            {
                "kernel": name,
                "gcc_ms": gm,
                "gcc_metric": g["metric_raw"] if isinstance(g, Mapping) else None,
                "ftlc_ms": fm,
                "ftlc_metric": f["metric_raw"] if isinstance(f, Mapping) else None,
                "ratio_gcc_over_ftlc": ratio,
                "floor": f">= {floor_spec[0]:g} {floor_spec[1]}" if floor_spec else None,
                "ok": kernel_ok,
            }
        )

    return {
        "ok": len(errors) == 0,
        "gcc_sink": (gcc_parsed or {}).get("sink"),
        "ftlc_sink": (ftlc_parsed or {}).get("sink"),
        "sink_parity": sink_parity,
        "rows": rows,
        "floor_checks": floor_checks,
        "errors": errors,
    }


def load_baseline_sizes(path: Path) -> Dict[str, int]:
    """Load baseline artifact byte sizes from JSON.

    Supports either ``{"artifact_name": 12345}`` or
    ``{"artifacts": {"artifact_name": 12345}}``.
    """
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise ValueError("baseline JSON must be an object")
    source: Mapping[str, Any] = raw
    if "artifacts" in raw:
        if not isinstance(raw["artifacts"], Mapping):
            raise ValueError("baseline JSON 'artifacts' field must be an object")
        source = raw["artifacts"]
    sizes: Dict[str, int] = {}
    for key, val in source.items():
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise ValueError(f"baseline size for {key!r} must be a non-negative integer")
        ival = int(val)
        if ival < 0 or float(val) != float(ival):
            raise ValueError(f"baseline size for {key!r} must be a non-negative integer")
        sizes[str(key)] = ival
    return sizes


def _build_artifact_entry(
    name: str,
    path: Path,
    budget_bytes: int,
    baseline_sizes: Mapping[str, int],
) -> Tuple[Dict[str, Any], Optional[str]]:
    if not path.exists() or not path.is_file():
        return (
            {
                "name": name,
                "path": str(path),
                "bytes": None,
                "budget_bytes": budget_bytes,
                "headroom_bytes": None,
                "baseline_bytes": baseline_sizes.get(name),
                "delta_bytes": None,
                "delta_pct": None,
                "ok": False,
                "error": "missing",
            },
            f"artifact missing: {path}",
        )
    size = path.stat().st_size
    headroom = budget_bytes - size
    baseline = baseline_sizes.get(name)
    delta_bytes: Optional[int] = None
    delta_pct: Optional[float] = None
    if baseline is not None:
        delta_bytes = size - baseline
        if baseline > 0:
            delta_pct = (delta_bytes / float(baseline)) * 100.0
        elif delta_bytes == 0:
            delta_pct = 0.0
    ok = size <= budget_bytes
    err: Optional[str] = None
    if not ok:
        err = f"artifact over budget: {name} is {size} B (limit {budget_bytes} B, +{size - budget_bytes} B)"
    return (
        {
            "name": name,
            "path": str(path),
            "bytes": size,
            "budget_bytes": budget_bytes,
            "headroom_bytes": headroom,
            "baseline_bytes": baseline,
            "delta_bytes": delta_bytes,
            "delta_pct": delta_pct,
            "ok": ok,
            "error": err,
        },
        err,
    )


def check_artifact_budgets(
    *,
    shell_exe: Optional[Path] = None,
    kernels_dir: Optional[Path] = None,
    shell_max_bytes: int = DEFAULT_SHELL_MAX_BYTES,
    kernel_max_bytes: int = DEFAULT_KERNEL_MAX_BYTES,
    baseline_sizes: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """Check binary size budgets and compute PR-vs-baseline diffs."""
    baseline = dict(baseline_sizes or {})
    artifacts: List[Dict[str, Any]] = []
    errors: List[str] = []

    if shell_exe is not None:
        entry, err = _build_artifact_entry(shell_exe.name, shell_exe, shell_max_bytes, baseline)
        artifacts.append(entry)
        if err:
            errors.append(err)

    if kernels_dir is not None:
        if not kernels_dir.exists() or not kernels_dir.is_dir():
            errors.append(f"kernels directory missing: {kernels_dir}")
        else:
            candidates = sorted(
                p
                for p in kernels_dir.iterdir()
                if p.is_file() and p.suffix.lower() in KERNEL_BINARY_SUFFIXES
            )
            if not candidates:
                errors.append(f"no kernel binaries ({', '.join(KERNEL_BINARY_SUFFIXES)}) found in {kernels_dir}")
            for kp in candidates:
                entry, err = _build_artifact_entry(kp.name, kp, kernel_max_bytes, baseline)
                artifacts.append(entry)
                if err:
                    errors.append(err)

    return {
        "ok": len(errors) == 0,
        "artifacts": artifacts,
        "errors": errors,
    }


def _fmt_signed_int(val: Optional[int]) -> str:
    if val is None:
        return "N/A"
    return f"{val:+d}"


def _fmt_pct(val: Optional[float]) -> str:
    if val is None:
        return "N/A"
    return f"{val:+.2f}%"


def render_markdown_report(result: Mapping[str, Any]) -> str:
    """Render benchmark parity/floor and artifact budget results as Markdown."""
    sections: List[str] = []

    bench = result.get("benchmarks")
    if isinstance(bench, Mapping):
        lines = [
            "### C99 Kernel Benchmark & Regression Gate",
            "",
            "| Kernel | GCC `-O3` | FTLC `-O3` | Ratio (GCC/FTLC) | Floor | Status |",
            "|---|---:|---:|---:|---:|:---:|",
        ]
        for row in bench.get("rows") or []:
            gcc_cell = (
                f"{row['gcc_ms']:.2f} ms ({row['gcc_metric']})"
                if row.get("gcc_ms") is not None
                else "—"
            )
            ftlc_cell = (
                f"{row['ftlc_ms']:.2f} ms ({row['ftlc_metric']})"
                if row.get("ftlc_ms") is not None
                else "—"
            )
            ratio_cell = (
                f"**{row['ratio_gcc_over_ftlc']:.2f}×**"
                if row.get("ratio_gcc_over_ftlc") is not None
                else "—"
            )
            floor_cell = row.get("floor") or "—"
            status_cell = "PASS" if row.get("ok") else "FAIL"
            lines.append(
                f"| `{row['kernel']}` | {gcc_cell} | {ftlc_cell} | {ratio_cell} | {floor_cell} | {status_cell} |"
            )
        lines.append("")
        sp = bench.get("sink_parity")
        if sp is True:
            lines.append(f"- Sink parity: **PASS** (`sink={bench.get('gcc_sink')}`)")
        elif sp is False:
            lines.append(
                f"- Sink parity: **FAIL** (GCC=`{bench.get('gcc_sink')}`, FTLC=`{bench.get('ftlc_sink')}`)"
            )
        elif bench.get("gcc_sink") is not None:
            lines.append(f"- GCC sink: `{bench.get('gcc_sink')}`")
        elif bench.get("ftlc_sink") is not None:
            lines.append(f"- FTLC sink: `{bench.get('ftlc_sink')}`")
        sections.append("\n".join(lines))

    arts = result.get("artifacts")
    if isinstance(arts, Mapping):
        lines = [
            "### Artifact Size Budgets",
            "",
            "| Artifact | Size (B) | Budget (B) | Headroom (B) | Baseline (B) | Delta (B) | Delta (%) | Status |",
            "|---|---:|---:|---:|---:|---:|---:|:---:|",
        ]
        for item in arts.get("artifacts") or []:
            size_s = str(item["bytes"]) if item.get("bytes") is not None else "MISSING"
            head_s = _fmt_signed_int(item.get("headroom_bytes"))
            base_s = str(item["baseline_bytes"]) if item.get("baseline_bytes") is not None else "N/A"
            delta_s = _fmt_signed_int(item.get("delta_bytes"))
            pct_s = _fmt_pct(item.get("delta_pct"))
            status_s = "PASS" if item.get("ok") else "FAIL"
            lines.append(
                f"| `{item['name']}` | {size_s} | {item['budget_bytes']} | {head_s} | {base_s} | {delta_s} | {pct_s} | {status_s} |"
            )
        sections.append("\n".join(lines))

    errors = list(result.get("errors") or [])
    if errors:
        lines = ["### Failures", ""]
        lines.extend(f"- {err}" for err in errors)
        sections.append("\n".join(lines))

    if not sections:
        return "No CI budget checks were executed.\n"
    return "\n\n".join(sections) + "\n"


def run_checks(
    *,
    gcc_out: Optional[Path] = None,
    ftlc_out: Optional[Path] = None,
    shell_exe: Optional[Path] = None,
    kernels_dir: Optional[Path] = None,
    baseline_json: Optional[Path] = None,
    shell_max_bytes: int = DEFAULT_SHELL_MAX_BYTES,
    kernel_max_bytes: int = DEFAULT_KERNEL_MAX_BYTES,
    floors: Optional[Mapping[str, Tuple[float, str]]] = None,
) -> Dict[str, Any]:
    """Execute requested benchmark and artifact size budget checks."""
    errors: List[str] = []
    result: Dict[str, Any] = {"ok": True, "errors": errors}

    if gcc_out is None and ftlc_out is None and shell_exe is None and kernels_dir is None:
        errors.append("no inputs provided (pass --gcc-out/--ftlc-out, --shell-exe, or --kernels-dir)")
        result["ok"] = False
        return result

    if gcc_out is not None or ftlc_out is not None:
        gcc_text: Optional[str] = None
        ftlc_text: Optional[str] = None
        if gcc_out is not None:
            if not gcc_out.is_file():
                errors.append(f"GCC benchmark output missing: {gcc_out}")
            else:
                gcc_text = gcc_out.read_text(encoding="utf-8", errors="replace")
        if ftlc_out is not None:
            if not ftlc_out.is_file():
                errors.append(f"FTLC benchmark output missing: {ftlc_out}")
            else:
                ftlc_text = ftlc_out.read_text(encoding="utf-8", errors="replace")
        if gcc_text is not None or ftlc_text is not None:
            bench_res = check_benchmark_parity_and_floors(gcc_text, ftlc_text, floors=floors)
            result["benchmarks"] = bench_res
            errors.extend(bench_res["errors"])

    baseline_sizes: Dict[str, int] = {}
    if baseline_json is not None:
        if not baseline_json.is_file():
            errors.append(f"baseline JSON missing: {baseline_json}")
        else:
            try:
                baseline_sizes = load_baseline_sizes(baseline_json)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"invalid baseline JSON ({baseline_json}): {exc}")

    if shell_exe is not None or kernels_dir is not None:
        art_res = check_artifact_budgets(
            shell_exe=shell_exe,
            kernels_dir=kernels_dir,
            shell_max_bytes=shell_max_bytes,
            kernel_max_bytes=kernel_max_bytes,
            baseline_sizes=baseline_sizes,
        )
        result["artifacts"] = art_res
        errors.extend(art_res["errors"])

    result["ok"] = len(errors) == 0
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify C99/FTLC benchmark parity/floors and artifact size budgets."
    )
    parser.add_argument("--gcc-out", type=Path, help="Path to GCC benchmark stdout.")
    parser.add_argument("--ftlc-out", type=Path, help="Path to FTLC benchmark stdout.")
    parser.add_argument("--shell-exe", type=Path, help="Path to xeno-shell.exe binary.")
    parser.add_argument("--kernels-dir", type=Path, help="Directory containing C99 kernel DLLs/SOs.")
    parser.add_argument("--baseline-json", type=Path, help="JSON mapping artifact names to baseline byte sizes.")
    parser.add_argument(
        "--shell-max-bytes",
        type=int,
        default=DEFAULT_SHELL_MAX_BYTES,
        help=f"Maximum allowed shell binary size in bytes (default: {DEFAULT_SHELL_MAX_BYTES}).",
    )
    parser.add_argument(
        "--kernel-max-bytes",
        type=int,
        default=DEFAULT_KERNEL_MAX_BYTES,
        help=f"Maximum allowed per-kernel shared library size in bytes (default: {DEFAULT_KERNEL_MAX_BYTES}).",
    )
    parser.add_argument(
        "--markdown",
        type=Path,
        help="Write Markdown summary report to this path (use '-' for stdout).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON report to stdout.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    result = run_checks(
        gcc_out=args.gcc_out,
        ftlc_out=args.ftlc_out,
        shell_exe=args.shell_exe,
        kernels_dir=args.kernels_dir,
        baseline_json=args.baseline_json,
        shell_max_bytes=args.shell_max_bytes,
        kernel_max_bytes=args.kernel_max_bytes,
    )
    md = render_markdown_report(result)

    if args.markdown is not None:
        if str(args.markdown) == "-":
            if not args.json:
                sys.stdout.write(md)
        else:
            args.markdown.parent.mkdir(parents=True, exist_ok=True)
            args.markdown.write_text(md, encoding="utf-8")

    if args.json:
        sys.stdout.write(json.dumps(result, indent=2) + "\n")
    elif args.markdown is None:
        sys.stdout.write(md)

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
