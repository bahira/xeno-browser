#!/usr/bin/env python3
"""Fetch official Microsoft.Web.WebView2 native SDK (WebView2.h + WebView2Loader.dll).

Downloads the latest stable NuGet package into ``native_host_rs/sdk/`` (gitignored)
so ``native_host_rs/`` can compile pure C99 COM WebView2 hosting with MinGW GCC.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK_DIR = os.path.join(ROOT, "native_host_rs", "sdk")
INDEX_URL = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/index.json"
UA = "XENO-Browser-Build/1.0"


def _fetch_bytes(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return bytes(resp.read())


def _pick_latest_stable(versions: list[str]) -> str:
    stable = [v for v in versions if isinstance(v, str) and v and "-" not in v]
    if not stable:
        raise RuntimeError("No stable Microsoft.Web.WebView2 version found in NuGet index")
    return stable[-1]


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch Microsoft.Web.WebView2 native SDK files")
    ap.add_argument("--force", action="store_true", help="Re-download even if files already exist")
    args = ap.parse_args()

    header_dst = os.path.join(SDK_DIR, "WebView2.h")
    loader_dst = os.path.join(SDK_DIR, "WebView2Loader.dll")
    if not args.force and os.path.isfile(header_dst) and os.path.isfile(loader_dst):
        print(f"WEBVIEW2_SDK=CACHED ({SDK_DIR})")
        return 0

    os.makedirs(SDK_DIR, exist_ok=True)
    index = json.loads(_fetch_bytes(INDEX_URL).decode("utf-8"))
    ver = _pick_latest_stable(index.get("versions") or [])
    nupkg_url = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{ver}/microsoft.web.webview2.{ver}.nupkg"
    print(f"Downloading Microsoft.Web.WebView2 {ver} ...", flush=True)
    blob = _fetch_bytes(nupkg_url, timeout=60.0)

    targets = {
        "build/native/include/WebView2.h": header_dst,
        "build/native/x64/WebView2Loader.dll": loader_dst,
    }
    found = set()
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for info in zf.infolist():
            norm = info.filename.replace("\\", "/")
            if norm in targets:
                with zf.open(info) as src, open(targets[norm], "wb") as dst:
                    dst.write(src.read())
                found.add(norm)

    missing = set(targets.keys()) - found
    if missing:
        print(f"WEBVIEW2_SDK=FAIL missing={sorted(missing)}", file=sys.stderr)
        return 1

    print(
        f"WEBVIEW2_SDK=OK version={ver} "
        f"header={os.path.getsize(header_dst)}B loader={os.path.getsize(loader_dst)}B"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
