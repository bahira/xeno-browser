#!/usr/bin/env python3
"""Turnkey Windows Authenticode signing & verification CLI for XENO-Browser v12 (#70).

Pure stdlib wrapper around Windows PowerShell ``Get-AuthenticodeSignature`` /
``Set-AuthenticodeSignature`` / ``New-SelfSignedCertificate`` and optional
``signtool.exe``. Uses environment variables to pass paths and passwords so no
secret ever appears on a command line or is interpolated into shell text.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

DEFAULT_TIMESTAMP_URL = "https://timestamp.digicert.com"
DEFAULT_PFX_PASSWORD_ENV = "XENO_PFX_PASSWORD"


def _validate_timestamp_url(url: str) -> str:
    cleaned = str(url).strip()
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"Timestamp URL must use https:// (got {url!r})")
    return cleaned


def _find_powershell() -> Optional[str]:
    for cand in ("pwsh.exe", "powershell.exe", "pwsh", "powershell"):
        found = shutil.which(cand)
        if found:
            return found
    return None


def _clean_ps_env(extra: Dict[str, str]) -> Dict[str, str]:
    """Build a clean PowerShell subprocess env without cross-version PSModulePath pollution."""
    env = {k: v for k, v in os.environ.items() if k.lower() != "psmodulepath"}
    env.update(extra)
    return env


def _is_windows() -> bool:
    return sys.platform == "win32"


def build_sign_plan(
    target: Path,
    *,
    verify: bool = False,
    pfx: Optional[Path] = None,
    pfx_password_env: str = DEFAULT_PFX_PASSWORD_ENV,
    self_signed_dev: bool = False,
    timestamp_url: str = DEFAULT_TIMESTAMP_URL,
) -> Dict[str, Any]:
    """Return a structured execution plan without running external tools."""
    ts = _validate_timestamp_url(timestamp_url)
    mode = "verify" if verify else ("self-signed-dev" if self_signed_dev else ("pfx" if pfx else "verify"))
    return {
        "mode": mode,
        "platform": sys.platform,
        "is_windows": _is_windows(),
        "target": str(target),
        "target_exists": target.is_file(),
        "pfx": str(pfx) if pfx is not None else None,
        "pfx_password_env": pfx_password_env,
        "timestamp_url": ts,
        "signtool": shutil.which("signtool.exe") or shutil.which("signtool"),
        "powershell": _find_powershell(),
    }


def verify_authenticode_signature(
    target: Path,
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Verify Authenticode signature via ``Get-AuthenticodeSignature`` (graceful off-Windows fallback)."""
    target_path = Path(target)
    if not target_path.is_file():
        return {
            "ok": False,
            "mode": "verify",
            "target": str(target_path),
            "status": "FileNotFound",
            "error": f"Target file does not exist: {target_path}",
        }
    if dry_run:
        return {
            "ok": True,
            "mode": "verify",
            "dry_run": True,
            "target": str(target_path),
            "status": "DryRun",
            "command": "Get-AuthenticodeSignature -FilePath $env:XENO_SIGN_TARGET",
        }
    if not _is_windows():
        return {
            "ok": False,
            "mode": "verify",
            "target": str(target_path),
            "status": "UnsupportedPlatform",
            "error": "Get-AuthenticodeSignature is only available on Windows",
        }
    ps = _find_powershell()
    if ps is None:
        return {
            "ok": False,
            "mode": "verify",
            "target": str(target_path),
            "status": "PowerShellMissing",
            "error": "PowerShell executable not found on PATH",
        }
    script = (
        "$sigErr = $null; "
        "$sig = Get-AuthenticodeSignature -LiteralPath $env:XENO_SIGN_TARGET -ErrorVariable sigErr -ErrorAction SilentlyContinue; "
        "$st = if ($null -ne $sig -and $null -ne $sig.Status -and [string]$sig.Status -ne '') { [string]$sig.Status } else { 'UnknownError' }; "
        "$msg = if ($null -ne $sig -and $sig.StatusMessage) { [string]$sig.StatusMessage } "
        "elseif ($sigErr) { [string]$sigErr[0] } else { 'No signature object returned' }; "
        "[PSCustomObject]@{ "
        "Status = $st; "
        "StatusMessage = $msg; "
        "Subject = if ($null -ne $sig -and $sig.SignerCertificate) { [string]$sig.SignerCertificate.Subject } else { '' }; "
        "Thumbprint = if ($null -ne $sig -and $sig.SignerCertificate) { [string]$sig.SignerCertificate.Thumbprint } else { '' }; "
        "Timestamper = if ($null -ne $sig -and $sig.TimeStamperCertificate) { [string]$sig.TimeStamperCertificate.Subject } else { '' } "
        "} | ConvertTo-Json -Compress"
    )
    env = _clean_ps_env({"XENO_SIGN_TARGET": str(target_path.resolve())})
    proc = subprocess.run(
        [ps, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        shell=False,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "mode": "verify",
            "target": str(target_path),
            "status": "PowerShellError",
            "error": (proc.stderr or proc.stdout).strip(),
        }
    try:
        info = json.loads(proc.stdout.strip())
    except json.JSONDecodeError as exc:
        return {
            "ok": False,
            "mode": "verify",
            "target": str(target_path),
            "status": "ParseError",
            "error": str(exc),
        }
    status = str(info.get("Status") or "").strip() or "UnknownError"
    return {
        "ok": status == "Valid",
        "mode": "verify",
        "target": str(target_path),
        "status": status,
        "status_message": str(info.get("StatusMessage", "")),
        "subject": str(info.get("Subject", "")),
        "thumbprint": str(info.get("Thumbprint", "")),
        "timestamper": str(info.get("Timestamper", "")),
    }


def sign_with_pfx(
    target: Path,
    pfx: Path,
    *,
    password_env: str = DEFAULT_PFX_PASSWORD_ENV,
    timestamp_url: str = DEFAULT_TIMESTAMP_URL,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Sign ``target`` using a PFX certificate (password read from ``password_env``)."""
    ts = _validate_timestamp_url(timestamp_url)
    target_path = Path(target)
    pfx_path = Path(pfx)
    plan = build_sign_plan(
        target_path,
        pfx=pfx_path,
        pfx_password_env=password_env,
        timestamp_url=ts,
    )
    if dry_run:
        return {"ok": True, "dry_run": True, "plan": plan}
    if not target_path.is_file():
        return {"ok": False, "mode": "pfx", "error": f"Target file does not exist: {target_path}"}
    if not pfx_path.is_file():
        return {"ok": False, "mode": "pfx", "error": f"PFX file does not exist: {pfx_path}"}
    if not _is_windows():
        return {"ok": False, "mode": "pfx", "status": "UnsupportedPlatform", "plan": plan}
    pfx_password = os.environ.get(password_env, "")
    if not pfx_password:
        return {
            "ok": False,
            "mode": "pfx",
            "error": f"Environment variable {password_env!r} is empty or unset",
        }
    ps = _find_powershell()
    if ps is None:
        return {"ok": False, "mode": "pfx", "error": "PowerShell executable not found on PATH"}
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$sec = ConvertTo-SecureString -String $env:XENO_SIGN_PASS -AsPlainText -Force; "
        "$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2("
        "$env:XENO_SIGN_PFX, $sec); "
        "$res = Set-AuthenticodeSignature -FilePath $env:XENO_SIGN_TARGET "
        "-Certificate $cert -HashAlgorithm SHA256 -TimestampServer $env:XENO_SIGN_TS; "
        "[PSCustomObject]@{ Status = [string]$res.Status; StatusMessage = [string]$res.StatusMessage } "
        "| ConvertTo-Json -Compress"
    )
    env = _clean_ps_env(
        {
            "XENO_SIGN_TARGET": str(target_path.resolve()),
            "XENO_SIGN_PFX": str(pfx_path.resolve()),
            "XENO_SIGN_TS": ts,
            "XENO_SIGN_PASS": pfx_password,
        }
    )
    proc = subprocess.run(
        [ps, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        shell=False,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "mode": "pfx",
            "error": (proc.stderr or proc.stdout).strip(),
        }
    info = json.loads(proc.stdout.strip())
    return {
        "ok": str(info.get("Status")) == "Valid",
        "mode": "pfx",
        "target": str(target_path),
        "status": str(info.get("Status", "Unknown")),
        "status_message": str(info.get("StatusMessage", "")),
        "timestamp_url": ts,
    }


def sign_with_self_signed_dev(
    target: Path,
    *,
    timestamp_url: str = DEFAULT_TIMESTAMP_URL,
    subject: str = "CN=XENO-Browser Local Dev",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Create a local dev code-signing cert in ``Cert:\\CurrentUser\\My`` and sign ``target``."""
    ts = _validate_timestamp_url(timestamp_url)
    target_path = Path(target)
    plan = build_sign_plan(target_path, self_signed_dev=True, timestamp_url=ts)
    if dry_run:
        return {"ok": True, "dry_run": True, "subject": subject, "plan": plan}
    if not target_path.is_file():
        return {"ok": False, "mode": "self-signed-dev", "error": f"Target file does not exist: {target_path}"}
    if not _is_windows():
        return {"ok": False, "mode": "self-signed-dev", "status": "UnsupportedPlatform", "plan": plan}
    ps = _find_powershell()
    if ps is None:
        return {"ok": False, "mode": "self-signed-dev", "error": "PowerShell executable not found on PATH"}
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $env:XENO_SIGN_SUBJECT "
        "-CertStoreLocation 'Cert:\\CurrentUser\\My'; "
        "$res = Set-AuthenticodeSignature -FilePath $env:XENO_SIGN_TARGET "
        "-Certificate $cert -HashAlgorithm SHA256; "
        "[PSCustomObject]@{ "
        "Status = [string]$res.Status; "
        "StatusMessage = [string]$res.StatusMessage; "
        "Thumbprint = [string]$cert.Thumbprint "
        "} | ConvertTo-Json -Compress"
    )
    env = _clean_ps_env(
        {
            "XENO_SIGN_TARGET": str(target_path.resolve()),
            "XENO_SIGN_SUBJECT": str(subject),
            "XENO_SIGN_TS": ts,
        }
    )
    proc = subprocess.run(
        [ps, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        shell=False,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "mode": "self-signed-dev",
            "error": (proc.stderr or proc.stdout).strip(),
        }
    info = json.loads(proc.stdout.strip())
    return {
        "ok": True,
        "mode": "self-signed-dev",
        "target": str(target_path),
        "status": str(info.get("Status", "Unknown")),
        "status_message": str(info.get("StatusMessage", "")),
        "thumbprint": str(info.get("Thumbprint", "")),
        "timestamp_url": ts,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sign_windows_release.py",
        description="Sign or verify XENO-Browser Windows release binaries via Authenticode.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="",
        help="Path to target PE binary (.exe/.dll/.msi).",
    )
    parser.add_argument(
        "--file",
        dest="file_flag",
        default="",
        help="Alternative flag to specify target binary path.",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--verify",
        action="store_true",
        help="Verify Authenticode signature via Get-AuthenticodeSignature.",
    )
    action.add_argument(
        "--pfx",
        default="",
        help="Path to code-signing PFX certificate file.",
    )
    action.add_argument(
        "--self-signed-dev",
        action="store_true",
        help="Generate a local dev self-signed CodeSigningCert and sign the target.",
    )
    parser.add_argument(
        "--pfx-password-env",
        default=DEFAULT_PFX_PASSWORD_ENV,
        help=f"Environment variable holding the PFX password (default: {DEFAULT_PFX_PASSWORD_ENV}).",
    )
    parser.add_argument(
        "--timestamp",
        default=DEFAULT_TIMESTAMP_URL,
        help=f"HTTPS RFC 3161 timestamp server URL (default: {DEFAULT_TIMESTAMP_URL}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Emit the signing/verification plan without invoking PowerShell.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Format output as JSON.",
    )
    return parser


def _emit(result: Dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        status = result.get("status", "ok" if result.get("ok") else "error")
        target = result.get("target", "")
        err = result.get("error", "")
        msg = f"[{result.get('mode', 'sign')}] {status}"
        if target:
            msg += f" target={target}"
        if err:
            msg += f" error={err}"
        print(msg)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    raw_target = args.file_flag or args.target
    if not raw_target:
        parser.error("target binary path is required (positional or --file)")
    target = Path(raw_target)
    try:
        _validate_timestamp_url(args.timestamp)
    except ValueError as exc:
        result = {"ok": False, "mode": "validate", "error": str(exc)}
        _emit(result, args.json)
        return 2

    if args.pfx:
        result = sign_with_pfx(
            target,
            Path(args.pfx),
            password_env=args.pfx_password_env,
            timestamp_url=args.timestamp,
            dry_run=args.dry_run,
        )
    elif args.self_signed_dev:
        result = sign_with_self_signed_dev(
            target,
            timestamp_url=args.timestamp,
            dry_run=args.dry_run,
        )
    else:
        result = verify_authenticode_signature(target, dry_run=args.dry_run)

    _emit(result, args.json)
    if result.get("ok"):
        return 0
    if result.get("status") == "FileNotFound":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
