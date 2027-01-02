"""Build all 7 XENO-Browser ISO C99 kernel shared libraries with optional ThinLTO & BOLT (#348).

Usage:
    python tools/build_c99_lto.py --out-dir kernels
    python tools/build_c99_lto.py --dry-run --bolt
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MAX_BYTES = 350_000

TARGETS: list[tuple[str, list[str]]] = [
    ("xl_browser", ["kernels/xl_browser_runtime.c"]),
    ("xl_html_shield", ["kernels/xl_html_shield.c"]),
    ("xeno_media", ["kernels/xeno_media_codec.c"]),
    ("xl_dom", ["kernels/xl_dom.c"]),
    ("xl_paint", ["kernels/xl_paint.c"]),
    ("xl_css", ["kernels/xl_css.c"]),
    ("xl_layout", ["kernels/xl_layout.c", "kernels/xl_css.c", "kernels/xl_paint.c"]),
]


def _lib_name(stem: str) -> str:
    if sys.platform == "win32":
        return f"{stem}.dll"
    if sys.platform == "darwin":
        return f"lib{stem}.dylib"
    return f"lib{stem}.so"


def _detect_cc(explicit: str) -> str:
    if explicit:
        found = shutil.which(explicit)
        if found:
            return found
        if os.path.isfile(explicit):
            return explicit
        raise RuntimeError(f"Compiler not found: {explicit}")
    candidates = ("gcc", "clang", "cc") if sys.platform == "win32" else ("clang", "gcc", "cc")
    for cand in candidates:
        found = shutil.which(cand)
        if found:
            return found
    raise RuntimeError("No C compiler found on PATH (tried clang, gcc, cc)")


def _cc_is_clang(cc_path: str) -> bool:
    name = os.path.basename(cc_path).lower()
    return "clang" in name


def _build_cmd(
    cc: str,
    sources: list[str],
    out_path: str,
    use_lto: bool,
    emit_relocs: bool,
) -> list[str]:
    cmd = [
        cc,
        "-O3",
        "-std=c99",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Wmissing-prototypes",
        "-Ikernels",
        "-shared",
    ]
    if sys.platform != "win32":
        cmd.append("-fPIC")
    if use_lto:
        if _cc_is_clang(cc):
            cmd.append("-flto=thin")
            if sys.platform == "win32":
                cmd.append("-fuse-ld=lld")
        else:
            cmd.append("-flto")
    if emit_relocs and sys.platform != "win32":
        cmd.append("-Wl,--emit-relocs")
    cmd.extend(os.path.join(ROOT, s) for s in sources)
    cmd.extend(["-o", out_path])
    return cmd


def _run_bolt(bolt_bin: str, lib_path: str, profile_path: str) -> dict[str, object]:
    if not profile_path or not os.path.isfile(profile_path):
        return {"status": "skipped", "reason": "no_perf_profile"}
    opt_path = f"{lib_path}.bolt"
    cmd = [
        bolt_bin,
        lib_path,
        "-o",
        opt_path,
        f"-data={profile_path}",
        "-reorder-blocks=ext-tsp",
        "-reorder-functions=hfsort",
        "-split-functions",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        if os.path.isfile(opt_path):
            os.remove(opt_path)
        return {"status": "failed", "returncode": proc.returncode, "stderr": proc.stderr.strip()[:400]}
    os.replace(opt_path, lib_path)
    return {"status": "ok"}


def build_all(
    cc_arg: str,
    out_dir: str,
    use_lto: bool,
    use_bolt: bool,
    bolt_data: str,
    max_bytes: int,
    dry_run: bool,
) -> int:
    cc = _detect_cc(cc_arg)
    bolt_bin = shutil.which("llvm-bolt") if use_bolt else None
    abs_out = os.path.abspath(out_dir)
    if not dry_run:
        os.makedirs(abs_out, exist_ok=True)

    results: list[dict[str, object]] = []
    failed = False
    for stem, sources in TARGETS:
        out_path = os.path.join(abs_out, _lib_name(stem))
        cmd = _build_cmd(cc, sources, out_path, use_lto=use_lto, emit_relocs=bool(bolt_bin))
        entry: dict[str, object] = {"target": stem, "output": out_path, "cmd": cmd}
        if dry_run:
            entry["status"] = "dry_run"
            if use_bolt:
                entry["bolt"] = "available" if bolt_bin else "unavailable"
            results.append(entry)
            continue

        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=ROOT)
        if proc.returncode != 0:
            entry["status"] = "compile_error"
            entry["returncode"] = proc.returncode
            entry["stderr"] = proc.stderr.strip()
            results.append(entry)
            failed = True
            continue

        if use_bolt:
            if bolt_bin:
                entry["bolt"] = _run_bolt(bolt_bin, out_path, bolt_data)
            else:
                entry["bolt"] = {"status": "unavailable"}

        size = os.path.getsize(out_path)
        entry["bytes"] = size
        entry["within_budget"] = size <= max_bytes
        if size > max_bytes:
            entry["status"] = "over_budget"
            failed = True
        else:
            entry["status"] = "ok"
        results.append(entry)

    report = {
        "cc": cc,
        "lto": use_lto,
        "bolt_requested": use_bolt,
        "bolt_bin": bolt_bin or "",
        "max_bytes": max_bytes,
        "out_dir": abs_out,
        "targets": results,
    }
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build all 7 XENO C99 kernel libraries with ThinLTO/LTO & optional BOLT")
    parser.add_argument("--cc", default="", help="Compiler executable (defaults to clang > gcc > cc)")
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "kernels"), help="Output directory for shared libs")
    parser.add_argument("--no-lto", action="store_true", help="Disable -flto optimization")
    parser.add_argument("--bolt", action="store_true", help="Run llvm-bolt when available on PATH")
    parser.add_argument("--bolt-data", default="", help="Optional perf/BOLT profile data file")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="Maximum allowed shared library size")
    parser.add_argument("--dry-run", action="store_true", help="Print build plan JSON without compiling")
    args = parser.parse_args()
    if args.max_bytes <= 0:
        print("max-bytes must be positive", file=sys.stderr)
        return 2
    return build_all(
        cc_arg=args.cc,
        out_dir=args.out_dir,
        use_lto=not args.no_lto,
        use_bolt=args.bolt,
        bolt_data=args.bolt_data,
        max_bytes=args.max_bytes,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
