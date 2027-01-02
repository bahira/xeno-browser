#!/usr/bin/env python3
"""XENO-Browser v9.0.0 Cross-Platform Linux Packaging Builder (#95, pure stdlib).

Builds deterministic `.deb` staging layouts (plus optional pure-Python `ar`/`.tar.gz`
`.deb` archive) and `AppDir` layouts (plus optional `appimagetool` hook when present).
Works identically on Windows, Linux, and macOS without requiring Linux-only CLI tools.
"""

from __future__ import annotations

import argparse
import gzip
import io
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

DEFAULT_APP_NAME = "XENO-Browser"
DEFAULT_PACKAGE_NAME = "xeno-browser"
DEFAULT_VERSION = "9.0.0"
DEFAULT_ARCH = "amd64"
DEFAULT_MAINTAINER = "XENO-Browser Maintainers <maintainers@xeno-browser.local>"
DEFAULT_DESCRIPTION = "Lightweight privacy-first desktop browser with C99 XL shield."
DEFAULT_DEPENDS = "libc6, libgtk-3-0"

_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
_PKG_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,63}$")
_ARCH_RE = re.compile(r"^[a-z0-9-]{1,32}$")
_EXEC_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

__all__ = [
    "DEFAULT_APP_NAME",
    "DEFAULT_ARCH",
    "DEFAULT_PACKAGE_NAME",
    "DEFAULT_VERSION",
    "build_appdir_staging",
    "build_deb_staging",
    "main",
    "package_deb_archive",
    "render_apprun_script",
    "render_deb_control",
    "render_desktop_entry",
]


def _validate_version(version: str) -> str:
    clean = str(version or "").strip()
    if clean.startswith(("v", "V")):
        clean = clean[1:]
    if not _VERSION_RE.match(clean):
        raise ValueError(f"Invalid semantic version: {version!r}")
    return clean


def _validate_pkg_name(name: str) -> str:
    clean = str(name or "").strip()
    if not _PKG_NAME_RE.match(clean) or ".." in clean:
        raise ValueError(f"Invalid Debian package name: {name!r}")
    return clean


def _validate_arch(arch: str) -> str:
    clean = str(arch or "").strip()
    if not _ARCH_RE.match(clean):
        raise ValueError(f"Invalid Debian architecture: {arch!r}")
    return clean


def _validate_exec_name(name: str) -> str:
    clean = str(name or "").strip()
    if not _EXEC_NAME_RE.match(clean) or ".." in clean:
        raise ValueError(f"Invalid executable name: {name!r}")
    return clean


def _validate_single_line(value: str, field: str) -> str:
    raw = str(value or "")
    if any(ch in raw for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Invalid single-line value for {field}: {value!r}")
    text = raw.strip()
    if not text:
        raise ValueError(f"Invalid single-line value for {field}: {value!r}")
    return text


def render_deb_control(
    version: str,
    package_name: str = DEFAULT_PACKAGE_NAME,
    arch: str = DEFAULT_ARCH,
    maintainer: str = DEFAULT_MAINTAINER,
    description: str = DEFAULT_DESCRIPTION,
    installed_size_kb: int = 0,
    depends: str = DEFAULT_DEPENDS,
) -> str:
    """Render a valid Debian ``DEBIAN/control`` stanza."""
    ver = _validate_version(version)
    pkg = _validate_pkg_name(package_name)
    ar = _validate_arch(arch)
    maint = _validate_single_line(maintainer, "maintainer")
    desc = _validate_single_line(description, "description")
    deps = _validate_single_line(depends, "depends")
    size_kb = max(0, int(installed_size_kb))
    return (
        f"Package: {pkg}\n"
        f"Version: {ver}\n"
        "Section: web\n"
        "Priority: optional\n"
        f"Architecture: {ar}\n"
        f"Installed-Size: {size_kb}\n"
        f"Depends: {deps}\n"
        f"Maintainer: {maint}\n"
        f"Description: {desc}\n"
    )


def render_desktop_entry(
    version: str,
    app_name: str = DEFAULT_APP_NAME,
    exec_name: str = DEFAULT_PACKAGE_NAME,
    icon_name: str = DEFAULT_PACKAGE_NAME,
    comment: str = DEFAULT_DESCRIPTION,
) -> str:
    """Render a freedesktop.org ``.desktop`` launcher file."""
    ver = _validate_version(version)
    name = _validate_single_line(app_name, "app_name")
    exe = _validate_exec_name(exec_name)
    icon = _validate_exec_name(icon_name)
    comm = _validate_single_line(comment, "comment")
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        f"Name={name}\n"
        f"Comment={comm}\n"
        f"Exec={exe} %U\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Network;WebBrowser;\n"
        "MimeType=text/html;x-scheme-handler/http;x-scheme-handler/https;\n"
        f"StartupWMClass={name}\n"
        f"X-AppImage-Version={ver}\n"
    )


def render_apprun_script(binary_name: str = DEFAULT_PACKAGE_NAME) -> str:
    """Render a POSIX ``AppRun`` entrypoint script (always LF line endings)."""
    exe = _validate_exec_name(binary_name)
    return (
        "#!/bin/sh\n"
        "set -eu\n"
        'HERE="$(dirname "$(readlink -f "$0")")"\n'
        f'exec "$HERE/usr/bin/{exe}" "$@"\n'
    )


def _safe_chmod(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _copy_if_present(src: Optional[Union[str, os.PathLike[str]]], dst: Path, mode: int, dry_run: bool) -> Optional[str]:
    if src is None:
        return None
    src_path = Path(src)
    if not src_path.is_file():
        raise FileNotFoundError(f"Asset file not found: {src_path}")
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dst)
        _safe_chmod(dst, mode)
    return str(dst)


def _write_lf_text(path: Path, text: str, mode: int, dry_run: bool) -> str:
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        _safe_chmod(path, mode)
    return str(path)


def build_deb_staging(
    out_dir: Union[str, os.PathLike[str]],
    version: str = DEFAULT_VERSION,
    binary_path: Optional[Union[str, os.PathLike[str]]] = None,
    icon_path: Optional[Union[str, os.PathLike[str]]] = None,
    package_name: str = DEFAULT_PACKAGE_NAME,
    arch: str = DEFAULT_ARCH,
    app_name: str = DEFAULT_APP_NAME,
    maintainer: str = DEFAULT_MAINTAINER,
    description: str = DEFAULT_DESCRIPTION,
    depends: str = DEFAULT_DEPENDS,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Create a Debian ``.deb`` staging tree under ``out_dir``."""
    ver = _validate_version(version)
    pkg = _validate_pkg_name(package_name)
    ar = _validate_arch(arch)

    installed_bytes = 0
    if binary_path is not None:
        bpath = Path(binary_path)
        if not bpath.is_file():
            raise FileNotFoundError(f"Binary not found: {bpath}")
        installed_bytes += bpath.stat().st_size
    if icon_path is not None:
        ipath = Path(icon_path)
        if not ipath.is_file():
            raise FileNotFoundError(f"Icon not found: {ipath}")
        installed_bytes += ipath.stat().st_size
    installed_kb = max(1, (installed_bytes + 1023) // 1024) if installed_bytes else 1

    control_txt = render_deb_control(
        version=ver,
        package_name=pkg,
        arch=ar,
        maintainer=maintainer,
        description=description,
        installed_size_kb=installed_kb,
        depends=depends,
    )
    desktop_txt = render_desktop_entry(
        version=ver,
        app_name=app_name,
        exec_name=pkg,
        icon_name=pkg,
        comment=description,
    )

    root = Path(os.path.abspath(os.fspath(out_dir))) / f"{pkg}_{ver}_{ar}"
    control_path = root / "DEBIAN" / "control"
    desktop_path = root / "usr" / "share" / "applications" / f"{pkg}.desktop"
    bin_dst = root / "usr" / "bin" / pkg
    icon_dst = root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps" / f"{pkg}.png"

    files: List[str] = []
    files.append(_write_lf_text(control_path, control_txt, 0o644, dry_run))
    files.append(_write_lf_text(desktop_path, desktop_txt, 0o644, dry_run))
    copied_bin = _copy_if_present(binary_path, bin_dst, 0o755, dry_run)
    if copied_bin:
        files.append(copied_bin)
    copied_icon = _copy_if_present(icon_path, icon_dst, 0o644, dry_run)
    if copied_icon:
        files.append(copied_icon)

    return {
        "staging_dir": str(root),
        "control_path": str(control_path),
        "desktop_path": str(desktop_path),
        "binary_path": copied_bin,
        "icon_path": copied_icon,
        "files": files,
        "dry_run": bool(dry_run),
    }


def _build_deterministic_targz(base_dir: Path, exclude_top: Optional[str] = None) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tf:
            entries: List[Tuple[str, Path, bool]] = []
            for root, dirs, files in os.walk(base_dir):
                rel_root = Path(root).relative_to(base_dir)
                if exclude_top and rel_root.parts and rel_root.parts[0] == exclude_top:
                    dirs[:] = []
                    continue
                if exclude_top and not rel_root.parts:
                    dirs[:] = [d for d in dirs if d != exclude_top]
                dirs.sort()
                files.sort()
                for dname in dirs:
                    dpath = Path(root) / dname
                    arc = "./" + (rel_root / dname).as_posix()
                    entries.append((arc, dpath, True))
                for fname in files:
                    fpath = Path(root) / fname
                    arc = "./" + (rel_root / fname).as_posix()
                    entries.append((arc, fpath, False))

            entries.sort(key=lambda item: item[0])
            for arc, path, is_dir in entries:
                info = tarfile.TarInfo(name=arc)
                info.uid = 0
                info.gid = 0
                info.uname = "root"
                info.gname = "root"
                info.mtime = 0
                if is_dir:
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    info.size = 0
                    tf.addfile(info)
                else:
                    data = path.read_bytes()
                    info.type = tarfile.REGTYPE
                    info.mode = 0o755 if arc.startswith("./usr/bin/") else 0o644
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _format_ar_member(name: str, data: bytes) -> bytes:
    header = f"{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8o}{len(data):<10}`\n".encode("ascii")
    if len(header) != 60:
        raise ValueError(f"Invalid ar header length for {name!r}")
    pad = b"\n" if (len(data) % 2 == 1) else b""
    return header + data + pad


def package_deb_archive(
    staging_dir: Union[str, os.PathLike[str]],
    output_deb_path: Union[str, os.PathLike[str]],
) -> Path:
    """Pack a Debian staging tree into a deterministic pure-Python ``.deb`` ``ar`` archive."""
    stage = Path(os.path.abspath(os.fspath(staging_dir)))
    control_dir = stage / "DEBIAN"
    if not (control_dir / "control").is_file():
        raise FileNotFoundError(f"Missing DEBIAN/control under staging dir: {stage}")

    control_tgz = _build_deterministic_targz(control_dir)
    data_tgz = _build_deterministic_targz(stage, exclude_top="DEBIAN")

    archive = bytearray(b"!<arch>\n")
    archive.extend(_format_ar_member("debian-binary", b"2.0\n"))
    archive.extend(_format_ar_member("control.tar.gz", control_tgz))
    archive.extend(_format_ar_member("data.tar.gz", data_tgz))

    out_path = Path(os.path.abspath(os.fspath(output_deb_path)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(archive))
    return out_path


def build_appdir_staging(
    out_dir: Union[str, os.PathLike[str]],
    version: str = DEFAULT_VERSION,
    binary_path: Optional[Union[str, os.PathLike[str]]] = None,
    icon_path: Optional[Union[str, os.PathLike[str]]] = None,
    app_name: str = DEFAULT_APP_NAME,
    package_name: str = DEFAULT_PACKAGE_NAME,
    description: str = DEFAULT_DESCRIPTION,
    run_appimagetool: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Create an ``AppDir`` staging layout with optional ``appimagetool`` hook."""
    ver = _validate_version(version)
    pkg = _validate_pkg_name(package_name)
    safe_app = _validate_exec_name(app_name)

    desktop_txt = render_desktop_entry(
        version=ver,
        app_name=safe_app,
        exec_name=pkg,
        icon_name=pkg,
        comment=description,
    )
    apprun_txt = render_apprun_script(binary_name=pkg)

    root = Path(os.path.abspath(os.fspath(out_dir))) / f"{safe_app}.AppDir"
    apprun_path = root / "AppRun"
    top_desktop = root / f"{pkg}.desktop"
    usr_desktop = root / "usr" / "share" / "applications" / f"{pkg}.desktop"
    bin_dst = root / "usr" / "bin" / pkg
    top_icon = root / f"{pkg}.png"
    usr_icon = root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps" / f"{pkg}.png"

    files: List[str] = []
    files.append(_write_lf_text(apprun_path, apprun_txt, 0o755, dry_run))
    files.append(_write_lf_text(top_desktop, desktop_txt, 0o644, dry_run))
    files.append(_write_lf_text(usr_desktop, desktop_txt, 0o644, dry_run))
    copied_bin = _copy_if_present(binary_path, bin_dst, 0o755, dry_run)
    if copied_bin:
        files.append(copied_bin)
    copied_top_icon = _copy_if_present(icon_path, top_icon, 0o644, dry_run)
    if copied_top_icon:
        files.append(copied_top_icon)
    copied_usr_icon = _copy_if_present(icon_path, usr_icon, 0o644, dry_run)
    if copied_usr_icon:
        files.append(copied_usr_icon)

    tool_path = shutil.which("appimagetool")
    appimage_path: Optional[str] = None
    appimagetool_ran = False
    note: Optional[str] = None

    if run_appimagetool and not dry_run:
        if tool_path is None:
            note = "appimagetool not found on PATH"
        else:
            out_image = Path(os.path.abspath(os.fspath(out_dir))) / f"{safe_app}-{ver}-x86_64.AppImage"
            subprocess.run([tool_path, str(root), str(out_image)], check=True, timeout=180)
            appimagetool_ran = True
            appimage_path = str(out_image)

    return {
        "appdir": str(root),
        "apprun_path": str(apprun_path),
        "desktop_path": str(top_desktop),
        "binary_path": copied_bin,
        "icon_path": copied_top_icon,
        "files": files,
        "dry_run": bool(dry_run),
        "appimagetool_available": tool_path is not None,
        "appimagetool_ran": appimagetool_ran,
        "appimage_path": appimage_path,
        "note": note,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build Linux .deb and AppDir staging packages for XENO-Browser.")
    parser.add_argument("--version", default=DEFAULT_VERSION, help="Semantic release version (e.g. 9.0.0)")
    parser.add_argument("--out-dir", required=True, help="Output directory")
    parser.add_argument("--target", choices=("deb", "appdir", "all"), default="all", help="Package target")
    parser.add_argument("--binary", default=None, help="Optional path to compiled Linux binary")
    parser.add_argument("--icon", default=None, help="Optional path to 256x256 PNG icon")
    parser.add_argument("--package-name", default=DEFAULT_PACKAGE_NAME, help="Debian/desktop package name")
    parser.add_argument("--app-name", default=DEFAULT_APP_NAME, help="Application display name")
    parser.add_argument("--arch", default=DEFAULT_ARCH, help="Debian architecture (default: amd64)")
    parser.add_argument("--build-deb", action="store_true", help="Also write deterministic .deb ar archive")
    parser.add_argument("--run-appimagetool", action="store_true", help="Invoke appimagetool if available on PATH")
    parser.add_argument("--dry-run", action="store_true", help="Validate and compute layout without writing files")
    args = parser.parse_args(argv)

    if args.target in ("deb", "all"):
        deb_info = build_deb_staging(
            out_dir=args.out_dir,
            version=args.version,
            binary_path=args.binary,
            icon_path=args.icon,
            package_name=args.package_name,
            arch=args.arch,
            app_name=args.app_name,
            dry_run=args.dry_run,
        )
        if args.build_deb and not args.dry_run:
            ver = _validate_version(args.version)
            pkg = _validate_pkg_name(args.package_name)
            ar = _validate_arch(args.arch)
            deb_file = Path(os.path.abspath(args.out_dir)) / f"{pkg}_{ver}_{ar}.deb"
            package_deb_archive(deb_info["staging_dir"], deb_file)

    if args.target in ("appdir", "all"):
        build_appdir_staging(
            out_dir=args.out_dir,
            version=args.version,
            binary_path=args.binary,
            icon_path=args.icon,
            app_name=args.app_name,
            package_name=args.package_name,
            run_appimagetool=args.run_appimagetool,
            dry_run=args.dry_run,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
