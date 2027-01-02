#!/usr/bin/env python3
"""XENO-Browser v12.0.0 Rust Shell PGO Build Orchestrator (#347, pure stdlib).

Orchestrates a 4-stage Profile-Guided Optimization pipeline for `native_host_rs`:
  1. `instrument`: build with `-Cprofile-generate=<prof_dir>`
  2. `profile`:    run `--self-check` (and `--smoke-gui` unless `--skip-smoke`)
  3. `merge`:      merge `.profraw` profiles with `llvm-profdata`
  4. `optimize`:   rebuild with `-Cprofile-use=<merged.profdata>`

Supports `--dry-run` and `--json` for CI inspection without mutating build outputs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

DEFAULT_CRATE_DIR = "native_host_rs"
DEFAULT_TOOLCHAIN = "stable-x86_64-pc-windows-gnu"
DEFAULT_PROFILE = "release"
DEFAULT_EXE_NAME = "xeno-shell.exe" if os.name == "nt" else "xeno-shell"

_TOOLCHAIN_RE = re.compile(r"^[A-Za-z0-9._+-]{1,64}$")
_PROFILE_RE = re.compile(r"^[a-z0-9_-]{1,32}$")

__all__ = [
    "DEFAULT_CRATE_DIR",
    "DEFAULT_EXE_NAME",
    "DEFAULT_PROFILE",
    "DEFAULT_TOOLCHAIN",
    "build_pgo_plan",
    "discover_llvm_profdata",
    "main",
    "run_pgo_pipeline",
]


def _validate_toolchain(toolchain: str) -> str:
    clean = str(toolchain or "").strip()
    if not _TOOLCHAIN_RE.match(clean):
        raise ValueError(f"Invalid Rust toolchain name: {toolchain!r}")
    return clean


def _validate_profile(profile: str) -> str:
    clean = str(profile or "").strip()
    if not _PROFILE_RE.match(clean):
        raise ValueError(f"Invalid Cargo profile name: {profile!r}")
    return clean


def _exe_name_for_platform() -> str:
    return "xeno-shell.exe" if os.name == "nt" else "xeno-shell"


def discover_llvm_profdata(toolchain: str = DEFAULT_TOOLCHAIN) -> Optional[str]:
    """Locate `llvm-profdata` on PATH or inside the active Rust toolchain sysroot."""
    tc = _validate_toolchain(toolchain)
    found = shutil.which("llvm-profdata")
    if found:
        return found
    try:
        res = subprocess.run(
            ["rustc", f"+{tc}", "--print", "sysroot"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    sysroot = Path(res.stdout.strip())
    rustlib = sysroot / "lib" / "rustlib"
    if not rustlib.is_dir():
        return None
    exe_name = "llvm-profdata.exe" if os.name == "nt" else "llvm-profdata"
    for candidate in rustlib.rglob(exe_name):
        if candidate.is_file():
            return str(candidate)
    return None


def _cargo_build_cmd(toolchain: str, profile: str) -> List[str]:
    cmd = ["cargo", f"+{toolchain}", "build"]
    if profile == "release":
        cmd.append("--release")
    elif profile != "dev":
        cmd.extend(["--profile", profile])
    return cmd


def build_pgo_plan(
    crate_dir: Path,
    out_dir: Path,
    *,
    toolchain: str = DEFAULT_TOOLCHAIN,
    profile: str = DEFAULT_PROFILE,
    skip_smoke: bool = False,
    llvm_profdata: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the deterministic 4-stage PGO execution plan."""
    tc = _validate_toolchain(toolchain)
    prof = _validate_profile(profile)
    crate_resolved = crate_dir.resolve()
    out_resolved = out_dir.resolve()
    prof_dir = out_resolved / "profiles"
    merged_profdata = out_resolved / "merged.profdata"
    target_subdir = "debug" if prof == "dev" else prof
    exe_path = crate_resolved / "target" / target_subdir / _exe_name_for_platform()
    profdata_bin = llvm_profdata or discover_llvm_profdata(tc) or "llvm-profdata"

    cargo_cmd = _cargo_build_cmd(tc, prof)
    profile_cmds: List[List[str]] = [[str(exe_path), "--self-check"]]
    if not skip_smoke:
        profile_cmds.append([str(exe_path), "--smoke-gui"])

    stages: List[Dict[str, Any]] = [
        {
            "name": "instrument",
            "cmd": cargo_cmd,
            "cwd": str(crate_resolved),
            "env": {"RUSTFLAGS": f"-Cprofile-generate={prof_dir}"},
        },
        {
            "name": "profile",
            "cmds": profile_cmds,
            "cwd": str(crate_resolved),
            "env": {"LLVM_PROFILE_FILE": str(prof_dir / "xeno-%p-%m.profraw")},
        },
        {
            "name": "merge",
            "cmd": [profdata_bin, "merge", "-o", str(merged_profdata)],
            "input_dir": str(prof_dir),
            "output_file": str(merged_profdata),
        },
        {
            "name": "optimize",
            "cmd": cargo_cmd,
            "cwd": str(crate_resolved),
            "env": {
                "RUSTFLAGS": (
                    f"-Cprofile-use={merged_profdata} "
                    "-Cllvm-args=-pgo-warn-missing-function"
                )
            },
        },
    ]

    return {
        "schema_version": 1,
        "crate_dir": str(crate_resolved),
        "out_dir": str(out_resolved),
        "profile_dir": str(prof_dir),
        "merged_profdata": str(merged_profdata),
        "exe_path": str(exe_path),
        "toolchain": tc,
        "profile": prof,
        "skip_smoke": bool(skip_smoke),
        "llvm_profdata": llvm_profdata or discover_llvm_profdata(tc),
        "stages": stages,
    }


def _run_cmd(
    cmd: Sequence[str],
    *,
    cwd: Path,
    extra_env: Optional[Dict[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        list(cmd),
        cwd=str(cwd),
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def run_pgo_pipeline(plan: Dict[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Execute or simulate the PGO build plan."""
    results: List[Dict[str, Any]] = []
    if dry_run:
        for stage in plan["stages"]:
            results.append({"name": stage["name"], "status": "dry-run"})
        return {
            "ok": True,
            "dry_run": True,
            "exe_path": plan["exe_path"],
            "exe_bytes": None,
            "stages": results,
            "plan": plan,
        }

    prof_dir = Path(plan["profile_dir"])
    prof_dir.mkdir(parents=True, exist_ok=True)
    for old_raw in prof_dir.glob("*.profraw"):
        old_raw.unlink(missing_ok=True)

    crate_dir = Path(plan["crate_dir"])
    merged_profdata = Path(plan["merged_profdata"])
    exe_path = Path(plan["exe_path"])

    # Stage 1: instrument
    st1 = plan["stages"][0]
    res1 = _run_cmd(st1["cmd"], cwd=crate_dir, extra_env=st1["env"])
    results.append({"name": "instrument", "returncode": res1.returncode})
    if res1.returncode != 0:
        return {
            "ok": False,
            "dry_run": False,
            "error": res1.stderr.strip() or res1.stdout.strip() or "instrument build failed",
            "stages": results,
        }

    # Stage 2: profile collection
    st2 = plan["stages"][1]
    for cmd in st2["cmds"]:
        res2 = _run_cmd(cmd, cwd=crate_dir, extra_env=st2["env"])
        results.append({"name": "profile", "cmd": list(cmd), "returncode": res2.returncode})
        if res2.returncode != 0:
            return {
                "ok": False,
                "dry_run": False,
                "error": res2.stderr.strip() or res2.stdout.strip() or "profile run failed",
                "stages": results,
            }

    # Stage 3: merge profraw files
    profdata_bin = plan.get("llvm_profdata")
    if not profdata_bin:
        return {
            "ok": False,
            "dry_run": False,
            "error": "llvm-profdata not found (install rustup component llvm-tools-preview)",
            "stages": results,
        }
    raw_files = sorted(str(p) for p in prof_dir.glob("*.profraw"))
    if not raw_files:
        return {
            "ok": False,
            "dry_run": False,
            "error": f"no .profraw files generated under {prof_dir}",
            "stages": results,
        }
    merge_cmd = [str(profdata_bin), "merge", "-o", str(merged_profdata), *raw_files]
    res3 = _run_cmd(merge_cmd, cwd=crate_dir)
    results.append({"name": "merge", "returncode": res3.returncode, "profraw_count": len(raw_files)})
    if res3.returncode != 0:
        return {
            "ok": False,
            "dry_run": False,
            "error": res3.stderr.strip() or res3.stdout.strip() or "llvm-profdata merge failed",
            "stages": results,
        }

    # Stage 4: optimized rebuild
    st4 = plan["stages"][3]
    res4 = _run_cmd(st4["cmd"], cwd=crate_dir, extra_env=st4["env"])
    results.append({"name": "optimize", "returncode": res4.returncode})
    if res4.returncode != 0:
        return {
            "ok": False,
            "dry_run": False,
            "error": res4.stderr.strip() or res4.stdout.strip() or "optimized build failed",
            "stages": results,
        }

    exe_bytes = exe_path.stat().st_size if exe_path.is_file() else None
    return {
        "ok": True,
        "dry_run": False,
        "exe_path": str(exe_path),
        "exe_bytes": exe_bytes,
        "merged_profdata": str(merged_profdata),
        "stages": results,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build native_host_rs xeno-shell with 4-stage LLVM PGO."
    )
    parser.add_argument(
        "--crate-dir",
        type=Path,
        default=Path(DEFAULT_CRATE_DIR),
        help="Path to native_host_rs crate directory.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for raw/merged PGO profiles (defaults to <crate-dir>/target/pgo).",
    )
    parser.add_argument(
        "--toolchain",
        default=DEFAULT_TOOLCHAIN,
        help="Rustup toolchain name (default: stable-x86_64-pc-windows-gnu).",
    )
    parser.add_argument(
        "--profile",
        default=DEFAULT_PROFILE,
        help="Cargo build profile (default: release).",
    )
    parser.add_argument(
        "--skip-smoke",
        action="store_true",
        help="Skip --smoke-gui during profile collection (run --self-check only).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the 4-stage PGO plan without running commands.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="emit_json",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args(argv)

    out_dir = args.out_dir if args.out_dir is not None else args.crate_dir / "target" / "pgo"
    try:
        plan = build_pgo_plan(
            args.crate_dir,
            out_dir,
            toolchain=args.toolchain,
            profile=args.profile,
            skip_smoke=args.skip_smoke,
        )
    except ValueError as exc:
        if args.emit_json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"PGO_ERROR={exc}")
        return 2

    outcome = run_pgo_pipeline(plan, dry_run=args.dry_run)
    if args.emit_json:
        print(json.dumps(outcome, indent=2))
    elif outcome["ok"]:
        mode = "DRY_RUN" if outcome["dry_run"] else "PASS"
        size_txt = f" exe_bytes={outcome['exe_bytes']}" if outcome.get("exe_bytes") is not None else ""
        print(f"RUST_PGO={mode} toolchain={plan['toolchain']} stages={len(outcome['stages'])}{size_txt}")
        if outcome["dry_run"]:
            for stage in plan["stages"]:
                print(f"  - {stage['name']}: {stage.get('cmd') or stage.get('cmds')}")
    else:
        print(f"RUST_PGO=FAIL error={outcome.get('error', 'unknown')}")
    return 0 if outcome["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
