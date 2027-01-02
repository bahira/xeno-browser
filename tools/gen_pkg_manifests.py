#!/usr/bin/env python3
"""XENO-Browser v8.2 — Package Manager Manifest Generator (#94, pure stdlib).

Generates valid WinGet 1.6.0 YAML manifests (version, installer, defaultLocale)
and Scoop JSON manifest from a SHA256SUMS file.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Dict, Optional, Sequence

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SUM_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

PACKAGE_IDENTIFIER = "Bahira.XenoBrowser"


def _validate_version(version: str) -> str:
    clean = str(version or "").strip()
    if clean.startswith(("v", "V")):
        clean = clean[1:]
    if not _VERSION_RE.match(clean):
        raise ValueError(f"Invalid semantic version: {version!r}")
    return clean


def _validate_sha256(digest: str) -> str:
    clean = str(digest or "").strip()
    if not _SHA256_RE.match(clean):
        raise ValueError(f"Invalid SHA-256 digest (expected 64 hex chars): {digest!r}")
    return clean.lower()


def _validate_repo(repo: str) -> str:
    clean = str(repo or "").strip().strip("/")
    if not _REPO_RE.match(clean):
        raise ValueError(f"Invalid GitHub repo slug (expected owner/repo): {repo!r}")
    return clean


def parse_sha256sums(text: str) -> Dict[str, str]:
    """Parse sha256sum-style lines into a ``{filename: sha256_lower}`` mapping."""
    out: Dict[str, str] = {}
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        m = _SUM_LINE_RE.match(line)
        if not m:
            continue
        digest = m.group(1).lower()
        name = m.group(2).strip()
        if name.startswith("./"):
            name = name[2:]
        name = name.replace("\\", "/")
        if name:
            out[name] = digest
    return out


def generate_winget_manifest(
    version: str,
    installer_sha256: str,
    repo: str = "bahira/xeno-browser",
) -> Dict[str, str]:
    """Generate WinGet 1.6.0 version, installer, and locale YAML manifests."""
    ver = _validate_version(version)
    sha_upper = _validate_sha256(installer_sha256).upper()
    slug = _validate_repo(repo)
    installer_url = f"https://github.com/{slug}/releases/download/v{ver}/XENO-Browser-{ver}-Setup.exe"
    release_url = f"https://github.com/{slug}/releases/tag/v{ver}"

    version_yaml = (
        f"PackageIdentifier: {PACKAGE_IDENTIFIER}\n"
        f"PackageVersion: {ver}\n"
        "DefaultLocale: en-US\n"
        "ManifestType: version\n"
        "ManifestVersion: 1.6.0\n"
    )
    installer_yaml = (
        f"PackageIdentifier: {PACKAGE_IDENTIFIER}\n"
        f"PackageVersion: {ver}\n"
        "InstallerType: inno\n"
        "Scope: user\n"
        "InstallModes:\n"
        "  - interactive\n"
        "  - silent\n"
        "Installers:\n"
        "  - Architecture: x64\n"
        f"    InstallerUrl: {installer_url}\n"
        f"    InstallerSha256: {sha_upper}\n"
        "ManifestType: installer\n"
        "ManifestVersion: 1.6.0\n"
    )
    locale_yaml = (
        f"PackageIdentifier: {PACKAGE_IDENTIFIER}\n"
        f"PackageVersion: {ver}\n"
        "PackageLocale: en-US\n"
        "Publisher: Bahira\n"
        f"PublisherUrl: https://github.com/{slug}\n"
        "PackageName: XENO-Browser\n"
        f"PackageUrl: https://github.com/{slug}\n"
        "License: MIT\n"
        "ShortDescription: Lightweight privacy-first desktop browser with C99 XL shield and WebView2.\n"
        f"ReleaseNotesUrl: {release_url}\n"
        "ManifestType: defaultLocale\n"
        "ManifestVersion: 1.6.0\n"
    )
    return {
        "version": version_yaml,
        "installer": installer_yaml,
        "locale": locale_yaml,
    }


def generate_scoop_manifest(
    version: str,
    exe_sha256: str,
    repo: str = "bahira/xeno-browser",
) -> str:
    """Generate a valid Scoop JSON manifest string."""
    ver = _validate_version(version)
    sha_lower = _validate_sha256(exe_sha256)
    slug = _validate_repo(repo)
    exe_name = f"XENO-Browser-{ver}.exe"
    manifest = {
        "version": ver,
        "description": "Lightweight privacy-first desktop browser with C99 XL shield and WebView2.",
        "homepage": f"https://github.com/{slug}",
        "license": "MIT",
        "architecture": {
            "64bit": {
                "url": f"https://github.com/{slug}/releases/download/v{ver}/{exe_name}",
                "hash": sha_lower,
            }
        },
        "bin": [[exe_name, "xeno-browser"]],
        "checkver": {
            "github": f"https://github.com/{slug}",
        },
        "autoupdate": {
            "architecture": {
                "64bit": {
                    "url": f"https://github.com/{slug}/releases/download/v$version/XENO-Browser-$version.exe",
                }
            }
        },
    }
    return json.dumps(manifest, indent=2) + "\n"


def _select_hashes(sums: Dict[str, str]) -> tuple[str, str]:
    installer_hash = ""
    portable_hash = ""
    for name, digest in sums.items():
        low = name.lower()
        if ("setup" in low or "installer" in low) and not installer_hash:
            installer_hash = digest
        elif low.endswith(".exe") and not portable_hash:
            portable_hash = digest
    if not installer_hash and portable_hash:
        installer_hash = portable_hash
    if not portable_hash and installer_hash:
        portable_hash = installer_hash
    if not installer_hash:
        first = next(iter(sums.values()), "")
        installer_hash = first
        portable_hash = first
    if not installer_hash:
        raise ValueError("No valid SHA-256 entries found in sums file")
    return installer_hash, portable_hash


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate WinGet and Scoop manifests for XENO-Browser.")
    parser.add_argument("--version", required=True, help="Release semantic version (e.g. 8.2.0)")
    parser.add_argument("--sums-file", required=True, help="Path to SHA256SUMS file")
    parser.add_argument("--out-dir", required=True, help="Output directory for generated manifests")
    parser.add_argument("--repo", default="bahira/xeno-browser", help="GitHub owner/repo slug")
    args = parser.parse_args(argv)

    sums_path = Path(args.sums_file)
    sums = parse_sha256sums(sums_path.read_text(encoding="utf-8"))
    installer_sha, exe_sha = _select_hashes(sums)

    winget = generate_winget_manifest(args.version, installer_sha, repo=args.repo)
    scoop_json = generate_scoop_manifest(args.version, exe_sha, repo=args.repo)

    out_dir = Path(os.path.abspath(args.out_dir))
    winget_dir = out_dir / "winget"
    scoop_dir = out_dir / "scoop"
    winget_dir.mkdir(parents=True, exist_ok=True)
    scoop_dir.mkdir(parents=True, exist_ok=True)

    (winget_dir / f"{PACKAGE_IDENTIFIER}.yaml").write_text(winget["version"], encoding="utf-8")
    (winget_dir / f"{PACKAGE_IDENTIFIER}.installer.yaml").write_text(winget["installer"], encoding="utf-8")
    (winget_dir / f"{PACKAGE_IDENTIFIER}.locale.en-US.yaml").write_text(winget["locale"], encoding="utf-8")
    (scoop_dir / "xeno-browser.json").write_text(scoop_json, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
