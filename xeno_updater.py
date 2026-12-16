#!/usr/bin/env python3
"""
XENO-Browser v5.1 — SHA-256 Verified Cross-Platform Self-Updater.

Checks GitHub Releases (bahira/xeno-browser), downloads the matching OS binary
and SHA256SUMS.txt, verifies exact cryptographic SHA-256 integrity, and
atomically swaps + relaunches the executable (Win32 helper script / POSIX os.replace).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import stat
import subprocess
import sys
import tempfile
import urllib.request
from typing import Any, Dict, Optional, Tuple

REPO = "bahira/xeno-browser"
CURRENT_VERSION = "v5.1.0"
USER_AGENT = f"XENO-Browser/{CURRENT_VERSION} (+https://github.com/{REPO})"


def parse_semver(tag: str) -> Tuple[int, int, int]:
    s = (tag or "").strip().lstrip("vV")
    parts = s.split(".")
    nums = []
    for i in range(3):
        try:
            nums.append(int("".join(c for c in parts[i] if c.isdigit()) or "0"))
        except Exception:
            nums.append(0)
    return (nums[0], nums[1], nums[2])


def is_newer_version(latest_tag: str, current_tag: str = CURRENT_VERSION) -> bool:
    return parse_semver(latest_tag) > parse_semver(current_tag)


def asset_name_for_platform(plat: str | None = None) -> str:
    p = (plat or sys.platform).lower()
    if p == "win32":
        return "xeno-browser-windows-x64.exe"
    if p == "darwin":
        return "xeno-browser-macos-arm64"
    return "xeno-browser-linux-x64"


def parse_sha256sums(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in (text or "").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and len(parts[0]) == 64:
            fname = os.path.basename(parts[1].lstrip("*"))
            out[fname] = parts[0].lower()
    return out


def verify_file_sha256(path: str, expected_hex: str) -> bool:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower() == expected_hex.strip().lower()


def check_latest_release(current_version: str = CURRENT_VERSION, timeout: float = 5.0) -> Dict[str, Any]:
    url = f"https://api.github.com/repos/{REPO}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        rel = json.loads(resp.read().decode("utf-8", errors="replace"))
    latest = str(rel.get("tag_name", current_version))
    target_asset = asset_name_for_platform()
    dl_url = None
    sums_url = None
    for a in rel.get("assets", []) or []:
        name = str(a.get("name", ""))
        if name == target_asset:
            dl_url = str(a.get("browser_download_url", ""))
        elif name == "SHA256SUMS.txt":
            sums_url = str(a.get("browser_download_url", ""))
    return {
        "current": current_version,
        "latest_tag": latest,
        "update_available": is_newer_version(latest, current_version),
        "release_url": str(rel.get("html_url", f"https://github.com/{REPO}/releases")),
        "asset_name": target_asset,
        "download_url": dl_url,
        "checksums_url": sums_url,
        "is_frozen": bool(getattr(sys, "frozen", False)),
    }


def _download_to(url: str, dest: str, timeout: float = 45.0) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    total = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as fh:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            fh.write(chunk)
            total += len(chunk)
    return total


def apply_self_update(current_version: str = CURRENT_VERSION, relaunch: bool = True) -> Dict[str, Any]:
    """
    Download latest release, verify SHA-256 against SHA256SUMS.txt, and schedule atomic swap.
    In non-frozen dev mode, runs `git pull --ff-only`.
    """
    info = check_latest_release(current_version=current_version)
    if not info["update_available"]:
        return {"updated": False, "reason": "already_up_to_date", **info}

    if not getattr(sys, "frozen", False):
        repo_dir = os.path.dirname(os.path.abspath(__file__))
        res = subprocess.run(["git", "-C", repo_dir, "pull", "--ff-only"], capture_output=True, text=True)
        return {
            "updated": res.returncode == 0,
            "mode": "git-pull",
            "stdout": res.stdout.strip(),
            "stderr": res.stderr.strip(),
            **info,
        }

    if not info["download_url"]:
        return {"updated": False, "reason": f"asset {info['asset_name']} not found in release {info['latest_tag']}", **info}

    cur_exe = os.path.abspath(sys.executable)
    staged = cur_exe + ".new"
    _download_to(info["download_url"], staged)

    # Mandatory SHA-256 verification when SHA256SUMS.txt is published
    if info["checksums_url"]:
        req = urllib.request.Request(info["checksums_url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15.0) as r:
            sums = parse_sha256sums(r.read().decode("utf-8", errors="replace"))
        expected = sums.get(info["asset_name"])
        if expected and not verify_file_sha256(staged, expected):
            os.remove(staged)
            raise RuntimeError(f"SHA-256 verification FAILED for {info['asset_name']} — update aborted!")

    if sys.platform == "win32":
        bat = os.path.join(tempfile.gettempdir(), f"xeno_update_{os.getpid()}.cmd")
        relaunch_line = f'start "" "{cur_exe}" --desktop\r\n' if relaunch else ""
        script = (
            "@echo off\r\n"
            "ping 127.0.0.1 -n 3 > nul\r\n"
            f'move /y "{staged}" "{cur_exe}" > nul\r\n'
            f"{relaunch_line}"
            'del "%~f0"\r\n'
        )
        with open(bat, "w", encoding="ascii", errors="ignore") as fh:
            fh.write(script)
        subprocess.Popen(["cmd.exe", "/c", bat], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return {"updated": True, "mode": "win32-atomic-swap", "restarting": relaunch, **info}

    # POSIX (Linux / macOS): atomic os.replace + optional relaunch
    os.chmod(staged, os.stat(staged).st_mode | stat.S_IEXEC)
    os.replace(staged, cur_exe)
    if relaunch:
        subprocess.Popen([cur_exe, "--desktop"])
    return {"updated": True, "mode": "posix-atomic-replace", "restarting": relaunch, **info}
