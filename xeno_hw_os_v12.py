#!/usr/bin/env python3
"""XENO-Browser v12.0.0 Hardware, Win32 OS Probes, Passkeys, Color & Accessibility Overlay.

Pure stdlib, headless-safe, zero external dependencies:
  - #162 get_windows_accent_and_theme / compute_solar_theme
  - #180 MonitorTopologyStore
  - #195 probe_webauthn_and_passkeys / PasskeyMetadataStore
  - #303 probe_tpm2_cng
  - #304 prompt_windows_hello_unlock
  - #305 build_fido2_hmac_secret_request / parse_fido2_hmac_secret_response
  - #349 allocate_hugepage_buffer_info
  - #352 detect_monitor_refresh_rates
  - #355 parse_icc_profile_header / convert_color_space_rgb
  - #356 measure_process_energy_estimate
  - #360 LazyDllLoader
  - #361 InkStrokeCanvas
  - #371 XInputGamepadController
  - #374 SubtitleOverlayController
"""

from __future__ import annotations

import base64
import ctypes
import datetime
import hashlib
import html
import json
import math
import os
import re
import struct
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

winreg: Any = None
if sys.platform == "win32":
    import winreg as _winreg
    winreg = _winreg

__all__ = [
    "get_windows_accent_and_theme",
    "compute_solar_theme",
    "parse_dwm_color",
    "MonitorTopologyStore",
    "compute_topology_signature",
    "probe_webauthn_and_passkeys",
    "PasskeyMetadataStore",
    "probe_tpm2_cng",
    "prompt_windows_hello_unlock",
    "build_fido2_hmac_secret_request",
    "parse_fido2_hmac_secret_response",
    "allocate_hugepage_buffer_info",
    "detect_monitor_refresh_rates",
    "parse_icc_profile_header",
    "convert_color_space_rgb",
    "measure_process_energy_estimate",
    "LazyDllLoader",
    "InkStrokeCanvas",
    "XInputGamepadController",
    "SubtitleOverlayController",
]

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_SAFE_NAMED_COLORS = {
    "black", "white", "red", "green", "blue", "yellow", "cyan", "magenta", "orange", "purple", "gray", "grey", "none",
}
_FORBIDDEN_PASSKEY_FIELDS = {
    "private_key", "privatekey", "secret", "seed", "hmac_secret", "hmacsecret", "password", "raw_key", "master_key",
}
_DLL_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+\.dll$", re.IGNORECASE)
_SRT_TIME_RE = re.compile(
    r"^\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})"
)


def _atomic_write_json(path: str | Path, data: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".xeno_hw_", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    s = str(text or "").strip()
    if not s:
        raise ValueError("Empty base64url string")
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


# ===========================================================================
# #360 LazyDllLoader (defined early so probes can reuse it)
# ===========================================================================

class LazyDllLoader:
    """Deferred ``ctypes`` DLL loader with strict bare-name allowlist and ``winmode``."""

    def __init__(self, allowed_dlls: Iterable[str], *, winmode: int = 0x00000800) -> None:
        self.winmode = int(winmode)
        allowed: Dict[str, str] = {}
        for item in allowed_dlls:
            name = str(item or "").strip()
            if not name or "/" in name or "\\" in name or ".." in name or not _DLL_NAME_RE.match(name):
                raise ValueError(f"DLL allowlist entry must be a safe bare DLL name: {item!r}")
            allowed[name.lower()] = name
        self._allowed = allowed
        self._cache: Dict[str, Any] = {}
        self._failed: set[str] = set()
        self._lock = threading.RLock()

    def is_allowed(self, name: str) -> bool:
        return str(name or "").strip().lower() in self._allowed

    def is_loaded(self, name: str) -> bool:
        return str(name or "").strip().lower() in self._cache

    def loaded_names(self) -> List[str]:
        with self._lock:
            return sorted(self._cache.keys())

    def load(self, name: str) -> Optional[Any]:
        key = str(name or "").strip().lower()
        if key not in self._allowed:
            raise PermissionError(f"DLL {name!r} is not in LazyDllLoader allowlist")
        if sys.platform != "win32":
            return None
        with self._lock:
            if key in self._cache:
                return self._cache[key]
            if key in self._failed:
                return None
            canonical = self._allowed[key]
            try:
                dll = ctypes.WinDLL(canonical, winmode=self.winmode, use_last_error=True)
            except OSError:
                self._failed.add(key)
                return None
            self._cache[key] = dll
            return dll

    def get_symbol(self, name: str, symbol: str) -> Optional[Any]:
        dll = self.load(name)
        if dll is None:
            return None
        return getattr(dll, symbol, None)


_SYSTEM_DLL_LOADER = LazyDllLoader(["webauthn.dll", "tbs.dll", "ncrypt.dll", "kernel32.dll", "user32.dll"])


# ===========================================================================
# #162 get_windows_accent_and_theme / compute_solar_theme
# ===========================================================================

def parse_dwm_color(dword: int, *, is_abgr: bool = False) -> str:
    """Convert a Windows DWM ARGB or AccentColor ABGR DWORD to ``#RRGGBB`` hex."""
    val = int(dword) & 0xFFFFFFFF
    if is_abgr:
        r = val & 0xFF
        g = (val >> 8) & 0xFF
        b = (val >> 16) & 0xFF
    else:
        r = (val >> 16) & 0xFF
        g = (val >> 8) & 0xFF
        b = val & 0xFF
    return f"#{r:02X}{g:02X}{b:02X}"


def get_windows_accent_and_theme() -> Dict[str, Any]:
    """Read Windows DWM accent color and light/dark theme settings safely."""
    result: Dict[str, Any] = {
        "accent_hex": "#0078D4",
        "theme": "dark",
        "apps_use_light_theme": False,
        "system_uses_light_theme": False,
        "source": "fallback",
        "platform": sys.platform,
    }
    if sys.platform != "win32" or winreg is None:
        return result
    found = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
            try:
                val, _ = winreg.QueryValueEx(k, "AccentColor")
                result["accent_hex"] = parse_dwm_color(int(val), is_abgr=True)
                found = True
            except OSError:
                try:
                    val, _ = winreg.QueryValueEx(k, "ColorizationColor")
                    result["accent_hex"] = parse_dwm_color(int(val), is_abgr=False)
                    found = True
                except OSError:
                    pass
    except OSError:
        pass
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as k:
            try:
                apps_light, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
                result["apps_use_light_theme"] = bool(int(apps_light))
                result["theme"] = "light" if result["apps_use_light_theme"] else "dark"
                found = True
            except OSError:
                pass
            try:
                sys_light, _ = winreg.QueryValueEx(k, "SystemUsesLightTheme")
                result["system_uses_light_theme"] = bool(int(sys_light))
                found = True
            except OSError:
                pass
    except OSError:
        pass
    if found:
        result["source"] = "winreg"
    return result


def compute_solar_theme(
    lat: float,
    lon: float,
    dt: Optional[datetime.datetime] = None,
) -> Dict[str, Any]:
    """Compute solar elevation angle and recommended light/dark/kelvin theme for ``(lat, lon, dt)``."""
    lat_f = float(lat)
    lon_f = float(lon)
    if not (math.isfinite(lat_f) and -90.0 <= lat_f <= 90.0):
        raise ValueError("lat must be in [-90, 90]")
    if not (math.isfinite(lon_f) and -180.0 <= lon_f <= 180.0):
        raise ValueError("lon must be in [-180, 180]")
    if dt is None:
        utc_dt = datetime.datetime.now(datetime.timezone.utc)
    elif dt.tzinfo is None:
        utc_dt = dt.replace(tzinfo=datetime.timezone.utc)
    else:
        utc_dt = dt.astimezone(datetime.timezone.utc)

    doy = utc_dt.timetuple().tm_yday
    hour_utc = utc_dt.hour + utc_dt.minute / 60.0 + utc_dt.second / 3600.0
    # NOAA fractional year gamma (radians)
    gamma = (2.0 * math.pi / 365.0) * (doy - 1 + (hour_utc - 12.0) / 24.0)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.00148 * math.sin(3.0 * gamma)
    )
    true_solar_time = (hour_utc * 60.0 + eqtime + 4.0 * lon_f) % 1440.0
    hour_angle_deg = true_solar_time / 4.0 - 180.0
    ha = math.radians(hour_angle_deg)
    lat_r = math.radians(lat_f)
    cos_zenith = max(-1.0, min(1.0, math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(ha)))
    elevation_deg = 90.0 - math.degrees(math.acos(cos_zenith))

    zenith_sr = math.radians(90.833)
    denom = math.cos(lat_r) * math.cos(decl)
    is_polar_day = False
    is_polar_night = False
    sunrise_utc: Optional[float] = None
    sunset_utc: Optional[float] = None
    if abs(denom) < 1e-9:
        is_polar_day = elevation_deg > 0.0
        is_polar_night = not is_polar_day
    else:
        cos_ha_sr = (math.cos(zenith_sr) / denom) - math.tan(lat_r) * math.tan(decl)
        if cos_ha_sr < -1.0:
            is_polar_day = True
        elif cos_ha_sr > 1.0:
            is_polar_night = True
        else:
            ha_sr_deg = math.degrees(math.acos(cos_ha_sr))
            sunrise_utc = ((720.0 - 4.0 * (lon_f + ha_sr_deg) - eqtime) / 60.0) % 24.0
            sunset_utc = ((720.0 - 4.0 * (lon_f - ha_sr_deg) - eqtime) / 60.0) % 24.0

    if elevation_deg > 6.0:
        phase, theme, kelvin = "day", "light", 6500
    elif elevation_deg > -6.0:
        phase, theme, kelvin = "twilight", "dark", 4200
    else:
        phase, theme, kelvin = "night", "dark", 3200
    return {
        "theme": theme,
        "phase": phase,
        "elevation_deg": round(elevation_deg, 2),
        "sunrise_hour_utc": round(sunrise_utc, 3) if sunrise_utc is not None else None,
        "sunset_hour_utc": round(sunset_utc, 3) if sunset_utc is not None else None,
        "is_polar_day": is_polar_day,
        "is_polar_night": is_polar_night,
        "kelvin_hint": kelvin,
    }


# ===========================================================================
# #180 MonitorTopologyStore
# ===========================================================================

def compute_topology_signature(monitors: Sequence[Mapping[str, Any]]) -> str:
    """Compute a deterministic SHA-256 signature for a monitor topology layout."""
    norm: List[Dict[str, Any]] = []
    for m in monitors or ():
        norm.append({
            "id": str(m.get("id", m.get("device", ""))),
            "x": int(m.get("x", 0)),
            "y": int(m.get("y", 0)),
            "width": int(m.get("width", 0)),
            "height": int(m.get("height", 0)),
            "scale": round(float(m.get("scale", 1.0)), 2),
            "primary": bool(m.get("primary", False)),
        })
    norm.sort(key=lambda d: (d["x"], d["y"], d["width"], d["height"], d["id"]))
    raw = json.dumps(norm, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


class MonitorTopologyStore:
    """Persist and restore window geometry per monitor topology signature."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._geometries: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        with self._lock:
            if not self.path.is_file():
                self._geometries = {}
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._geometries = {k: dict(v) for k, v in dict(data.get("topologies", {})).items()}

    def save(self) -> None:
        with self._lock:
            _atomic_write_json(self.path, {"version": 1, "topologies": self._geometries})

    def save_geometry(self, monitors: Sequence[Mapping[str, Any]], geometry: Mapping[str, Any]) -> str:
        sig = compute_topology_signature(monitors)
        rec = {
            "x": int(geometry.get("x", 0)),
            "y": int(geometry.get("y", 0)),
            "width": max(100, int(geometry.get("width", 1280))),
            "height": max(100, int(geometry.get("height", 800))),
            "maximized": bool(geometry.get("maximized", False)),
            "dpi_scale": round(max(0.5, float(geometry.get("dpi_scale", 1.0))), 2),
            "updated_ts": time.time(),
        }
        with self._lock:
            self._geometries[sig] = rec
            self.save()
        return sig

    def restore_geometry(
        self,
        monitors: Sequence[Mapping[str, Any]],
        *,
        clamp_to_visible: bool = True,
    ) -> Optional[Dict[str, Any]]:
        sig = compute_topology_signature(monitors)
        with self._lock:
            rec = self._geometries.get(sig)
            if rec is None:
                return None
            out = dict(rec)
        if clamp_to_visible and monitors:
            x, y, w, h = out["x"], out["y"], out["width"], out["height"]
            visible = False
            for m in monitors:
                mx, my = int(m.get("x", 0)), int(m.get("y", 0))
                mw, mh = int(m.get("width", 0)), int(m.get("height", 0))
                if x + w > mx and x < mx + mw and y + h > my and y < my + mh:
                    visible = True
                    break
            if not visible:
                pri = next((m for m in monitors if m.get("primary")), monitors[0])
                mx, my = int(pri.get("x", 0)), int(pri.get("y", 0))
                mw, mh = max(100, int(pri.get("width", 1280))), max(100, int(pri.get("height", 800)))
                out["x"] = mx
                out["y"] = my
                out["width"] = min(w, mw)
                out["height"] = min(h, mh)
        out["signature"] = sig
        return out

    def list_signatures(self) -> List[str]:
        with self._lock:
            return sorted(self._geometries.keys())

    def delete_signature(self, signature: str) -> bool:
        with self._lock:
            if signature not in self._geometries:
                return False
            del self._geometries[signature]
            self.save()
            return True


# ===========================================================================
# #195 probe_webauthn_and_passkeys / PasskeyMetadataStore
# ===========================================================================

def probe_webauthn_and_passkeys() -> Dict[str, Any]:
    """Probe platform WebAuthn API availability and platform authenticator presence."""
    out: Dict[str, Any] = {
        "available": False,
        "api_version": 0,
        "platform_authenticator": False,
        "platform": sys.platform,
        "source": "fallback",
    }
    if sys.platform != "win32":
        return out
    get_ver = _SYSTEM_DLL_LOADER.get_symbol("webauthn.dll", "WebAuthNGetApiVersionNumber")
    if get_ver is None:
        return out
    try:
        get_ver.restype = ctypes.c_uint32
        get_ver.argtypes = []
        ver = int(get_ver())
        out["available"] = ver > 0
        out["api_version"] = ver
        out["source"] = "webauthn.dll"
    except Exception:
        return out
    is_uvpa = _SYSTEM_DLL_LOADER.get_symbol(
        "webauthn.dll", "WebAuthNIsUserVerifyingPlatformAuthenticatorAvailable"
    )
    if is_uvpa is not None:
        try:
            avail = ctypes.c_int(0)
            is_uvpa.restype = ctypes.c_long
            is_uvpa.argtypes = [ctypes.POINTER(ctypes.c_int)]
            hr = int(is_uvpa(ctypes.byref(avail)))
            if hr == 0:
                out["platform_authenticator"] = bool(avail.value)
        except Exception:
            pass
    return out


class PasskeyMetadataStore:
    """Store strictly NON-SECRET WebAuthn RP and credential metadata only."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._records: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        with self._lock:
            if not self.path.is_file():
                self._records = {}
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._records = {k: dict(v) for k, v in dict(data.get("credentials", {})).items()}

    def save(self) -> None:
        with self._lock:
            _atomic_write_json(self.path, {"version": 1, "credentials": self._records})

    @staticmethod
    def _reject_secret_keys(mapping: Optional[Mapping[str, Any]]) -> None:
        if not mapping:
            return
        for k in mapping.keys():
            if str(k).strip().lower() in _FORBIDDEN_PASSKEY_FIELDS:
                raise ValueError(f"Refusing to persist secret field {k!r} in PasskeyMetadataStore")

    def register(
        self,
        rp_id: str,
        credential_id_b64: str,
        *,
        user_handle: Optional[bytes] = None,
        display_name: str = "",
        transports: Optional[Sequence[str]] = None,
        algorithm: int = -7,
        sign_count: int = 0,
        extra_metadata: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        rp = str(rp_id or "").strip().lower()
        cred = str(credential_id_b64 or "").strip()
        if not rp or _CTRL_RE.search(rp):
            raise ValueError("Invalid rp_id")
        if not cred or _CTRL_RE.search(cred):
            raise ValueError("Invalid credential_id_b64")
        self._reject_secret_keys(extra_metadata)
        now = time.time()
        rec: Dict[str, Any] = {
            "rp_id": rp,
            "credential_id_b64": cred,
            "user_handle_sha256": hashlib.sha256(user_handle).hexdigest() if user_handle else None,
            "display_name": str(display_name or ""),
            "transports": [str(t) for t in (transports or ())],
            "algorithm": int(algorithm),
            "sign_count": max(0, int(sign_count)),
            "created_ts": now,
            "last_used_ts": now,
            "metadata": dict(extra_metadata or {}),
        }
        with self._lock:
            self._records[cred] = rec
            self.save()
        return dict(rec)

    def get(self, credential_id_b64: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rec = self._records.get(credential_id_b64)
            return dict(rec) if rec is not None else None

    def list_for_rp(self, rp_id: Optional[str] = None) -> List[Dict[str, Any]]:
        rp_filter = rp_id.strip().lower() if rp_id else None
        with self._lock:
            return [
                dict(r)
                for r in self._records.values()
                if rp_filter is None or r.get("rp_id") == rp_filter
            ]

    def record_assertion(self, credential_id_b64: str, new_sign_count: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            rec = self._records.get(credential_id_b64)
            if rec is None:
                raise KeyError(f"Unknown passkey credential: {credential_id_b64!r}")
            if new_sign_count is not None:
                nsc = int(new_sign_count)
                if nsc < int(rec.get("sign_count", 0)):
                    raise ValueError("Passkey sign_count rollback detected")
                rec["sign_count"] = nsc
            rec["last_used_ts"] = time.time()
            self.save()
            return dict(rec)

    def remove(self, credential_id_b64: str) -> bool:
        with self._lock:
            if credential_id_b64 not in self._records:
                return False
            del self._records[credential_id_b64]
            self.save()
            return True


# ===========================================================================
# #303 probe_tpm2_cng
# ===========================================================================

def probe_tpm2_cng() -> Dict[str, Any]:
    """Probe TPM 2.0 device and Windows CNG Platform Crypto Provider safely."""
    out: Dict[str, Any] = {
        "available": False,
        "tbs_present": False,
        "cng_platform_provider": False,
        "tpm_version": None,
        "device_path": None,
        "platform": sys.platform,
        "method": "fallback",
    }
    if sys.platform == "win32":
        class _TbsDeviceInfo(ctypes.Structure):
            _fields_ = [
                ("structVersion", ctypes.c_uint32),
                ("tpmVersion", ctypes.c_uint32),
                ("tpmInterfaceType", ctypes.c_uint32),
                ("tpmImpRevision", ctypes.c_uint32),
            ]

        get_info = _SYSTEM_DLL_LOADER.get_symbol("tbs.dll", "Tbsi_GetDeviceInfo")
        if get_info is not None:
            out["tbs_present"] = True
            try:
                info = _TbsDeviceInfo()
                get_info.restype = ctypes.c_uint32
                get_info.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
                rc = int(get_info(ctypes.sizeof(info), ctypes.byref(info)))
                if rc == 0:
                    out["tpm_version"] = "2.0" if info.tpmVersion == 2 else ("1.2" if info.tpmVersion == 1 else str(info.tpmVersion))
                    out["available"] = True
                    out["method"] = "win32_tbs"
            except Exception:
                pass
        open_prov = _SYSTEM_DLL_LOADER.get_symbol("ncrypt.dll", "NCryptOpenStorageProvider")
        free_obj = _SYSTEM_DLL_LOADER.get_symbol("ncrypt.dll", "NCryptFreeObject")
        if open_prov is not None:
            try:
                ph = ctypes.c_void_p(0)
                open_prov.restype = ctypes.c_long
                open_prov.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_wchar_p, ctypes.c_uint32]
                hr = int(open_prov(ctypes.byref(ph), "Microsoft Platform Crypto Provider", 0))
                if hr == 0 and ph.value:
                    out["cng_platform_provider"] = True
                    out["available"] = True
                    if out["method"] == "fallback":
                        out["method"] = "win32_cng"
                    if free_obj is not None:
                        free_obj.restype = ctypes.c_long
                        free_obj.argtypes = [ctypes.c_void_p]
                        free_obj(ph)
            except Exception:
                pass
        return out

    for dev in ("/dev/tpmrm0", "/dev/tpm0"):
        if os.path.exists(dev):
            out["available"] = True
            out["device_path"] = dev
            out["tpm_version"] = "2.0" if dev.endswith("tpmrm0") else "unknown"
            out["method"] = "linux_dev_tpm"
            break
    return out


# ===========================================================================
# #304 prompt_windows_hello_unlock
# ===========================================================================

def prompt_windows_hello_unlock(reason: str = "", *, allow_ui: bool = False) -> Dict[str, Any]:
    """Prompt Windows Hello unlock when interactive UI is explicitly allowed, else safe fallback."""
    clean_reason = _CTRL_RE.sub(" ", str(reason or "Unlock XENO-Browser")).strip()[:160]
    probe = probe_webauthn_and_passkeys()
    headless_env = os.environ.get("XENO_HEADLESS", "") == "1"
    if not allow_ui or headless_env or sys.platform != "win32" or not probe["platform_authenticator"]:
        return {
            "unlocked": False,
            "status": "headless_fallback",
            "available": bool(probe["platform_authenticator"]),
            "reason": clean_reason,
            "platform": sys.platform,
        }
    # When allow_ui=True and platform authenticator is present, report interactive invocation needed
    # without risking a blocking modal dialog in pure-stdlib headless hosts.
    return {
        "unlocked": False,
        "status": "ui_prompt_required",
        "available": True,
        "reason": clean_reason,
        "platform": sys.platform,
    }


# ===========================================================================
# #305 build_fido2_hmac_secret_request / parse_fido2_hmac_secret_response
# ===========================================================================

def build_fido2_hmac_secret_request(
    rp_id: str,
    credential_id: bytes,
    salt1: bytes,
    salt2: Optional[bytes] = None,
    *,
    client_data_hash: Optional[bytes] = None,
    pin_uv_auth_param: Optional[bytes] = None,
    timeout_ms: int = 60000,
) -> Dict[str, Any]:
    """Build a CTAP2 / WebAuthn ``hmac-secret`` assertion request dict."""
    rp = str(rp_id or "").strip().lower()
    if not rp or _CTRL_RE.search(rp):
        raise ValueError("Invalid rp_id")
    cred_b = bytes(credential_id)
    if not cred_b:
        raise ValueError("credential_id must be non-empty")
    s1 = bytes(salt1)
    if len(s1) != 32:
        raise ValueError(f"salt1 must be exactly 32 bytes, got {len(s1)}")
    s2 = bytes(salt2) if salt2 is not None else None
    if s2 is not None and len(s2) != 32:
        raise ValueError(f"salt2 must be exactly 32 bytes, got {len(s2)}")
    if client_data_hash is not None and len(bytes(client_data_hash)) != 32:
        raise ValueError("client_data_hash must be 32 bytes")

    hmac_eval: Dict[str, str] = {"first": _b64u_encode(s1)}
    salts_sha256: Dict[str, str] = {"salt1_sha256": hashlib.sha256(s1).hexdigest()}
    if s2 is not None:
        hmac_eval["second"] = _b64u_encode(s2)
        salts_sha256["salt2_sha256"] = hashlib.sha256(s2).hexdigest()

    req: Dict[str, Any] = {
        "rpId": rp,
        "allowCredentials": [{"type": "public-key", "id": _b64u_encode(cred_b)}],
        "userVerification": "required",
        "timeout": max(5000, min(300000, int(timeout_ms))),
        "extensions": {
            "hmac-secret": True,
            "hmacGetSecret": {"salt1": _b64u_encode(s1), **({"salt2": _b64u_encode(s2)} if s2 is not None else {})},
            "prf": {"eval": hmac_eval},
        },
        "salt_digests": salts_sha256,
    }
    if client_data_hash is not None:
        req["clientDataHash"] = _b64u_encode(bytes(client_data_hash))
    if pin_uv_auth_param is not None:
        req["pinUvAuthParam"] = _b64u_encode(bytes(pin_uv_auth_param))
    return req


def parse_fido2_hmac_secret_response(response: Mapping[str, Any]) -> Dict[str, Any]:
    """Parse WebAuthn JSON or raw CTAP2 ``hmac-secret`` assertion extension output."""
    if not isinstance(response, Mapping):
        raise ValueError("response must be a mapping")
    ext_results = response.get("clientExtensionResults")
    out1: Optional[bytes] = None
    out2: Optional[bytes] = None

    if isinstance(ext_results, Mapping):
        hgs = ext_results.get("hmacGetSecret")
        if isinstance(hgs, Mapping) and "output1" in hgs:
            out1 = _b64u_decode(str(hgs["output1"]))
            if hgs.get("output2") is not None:
                out2 = _b64u_decode(str(hgs["output2"]))
        elif isinstance(ext_results.get("prf"), Mapping):
            res = ext_results["prf"].get("results")
            if isinstance(res, Mapping) and "first" in res:
                out1 = _b64u_decode(str(res["first"]))
                if res.get("second") is not None:
                    out2 = _b64u_decode(str(res["second"]))

    if out1 is None:
        raw_exts = response.get("extensions")
        if isinstance(raw_exts, Mapping) and "hmac-secret" in raw_exts:
            val = raw_exts["hmac-secret"]
            if isinstance(val, (bytes, bytearray)):
                raw_b = bytes(val)
            elif isinstance(val, str):
                raw_b = _b64u_decode(val)
            else:
                raise ValueError("Unsupported hmac-secret response encoding")
            if len(raw_b) == 32:
                out1 = raw_b
            elif len(raw_b) == 64:
                out1, out2 = raw_b[:32], raw_b[32:]
            else:
                raise ValueError(f"Invalid hmac-secret length: {len(raw_b)} (expected 32 or 64)")

    if out1 is None or len(out1) != 32:
        raise ValueError("Missing or invalid 32-byte hmac-secret output1")
    if out2 is not None and len(out2) != 32:
        raise ValueError(f"Invalid hmac-secret output2 length: {len(out2)} (expected 32)")
    return {
        "ok": True,
        "output1": out1,
        "output2": out2,
        "output1_hex": out1.hex(),
        "output2_hex": out2.hex() if out2 is not None else None,
    }


# ===========================================================================
# #349 allocate_hugepage_buffer_info
# ===========================================================================

def allocate_hugepage_buffer_info(size_bytes: int) -> Dict[str, Any]:
    """Inspect OS large-page / hugepage availability and alignment metadata safely."""
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0:
        raise ValueError("size_bytes must be a positive integer")
    page_size = 4096
    large_page_size = 0
    free_hugepages: Optional[int] = None
    strategy = "standard_4k_fallback"
    supported = False

    if sys.platform == "win32":
        get_min = _SYSTEM_DLL_LOADER.get_symbol("kernel32.dll", "GetLargePageMinimum")
        if get_min is not None:
            try:
                get_min.restype = ctypes.c_size_t
                get_min.argtypes = []
                large_page_size = int(get_min())
                if large_page_size > 0:
                    supported = True
                    strategy = "large_page"
            except Exception:
                pass
    elif os.path.isfile("/proc/meminfo"):
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
            m_sz = re.search(r"^Hugepagesize:\s*(\d+)\s*kB", meminfo, re.MULTILINE)
            m_fr = re.search(r"^HugePages_Free:\s*(\d+)", meminfo, re.MULTILINE)
            if m_sz:
                large_page_size = int(m_sz.group(1)) * 1024
            if m_fr:
                free_hugepages = int(m_fr.group(1))
            if large_page_size > 0 and (free_hugepages or 0) > 0:
                supported = True
                strategy = "hugepage"
        except OSError:
            pass

    eff_page = large_page_size if supported and large_page_size > 0 else page_size
    page_count = (size_bytes + eff_page - 1) // eff_page
    aligned_bytes = page_count * eff_page
    return {
        "requested_bytes": size_bytes,
        "aligned_size_bytes": aligned_bytes,
        "page_size_bytes": eff_page,
        "large_page_size_bytes": large_page_size,
        "free_hugepages": free_hugepages,
        "page_count": page_count,
        "strategy": strategy,
        "supported": supported,
        "allocated": False,
        "platform": sys.platform,
    }


# ===========================================================================
# #352 detect_monitor_refresh_rates
# ===========================================================================

def detect_monitor_refresh_rates() -> List[Dict[str, Any]]:
    """Detect attached monitor resolutions and refresh rates (Hz) with safe fallback."""
    monitors: List[Dict[str, Any]] = []
    if sys.platform == "win32":
        class _DisplayDeviceW(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_uint32),
                ("DeviceName", ctypes.c_wchar * 32),
                ("DeviceString", ctypes.c_wchar * 128),
                ("StateFlags", ctypes.c_uint32),
                ("DeviceID", ctypes.c_wchar * 128),
                ("DeviceKey", ctypes.c_wchar * 128),
            ]

        class _DevModeW(ctypes.Structure):
            _fields_ = [
                ("dmDeviceName", ctypes.c_wchar * 32),
                ("dmSpecVersion", ctypes.c_uint16),
                ("dmDriverVersion", ctypes.c_uint16),
                ("dmSize", ctypes.c_uint16),
                ("dmDriverExtra", ctypes.c_uint16),
                ("dmFields", ctypes.c_uint32),
                ("dmPositionX", ctypes.c_int32),
                ("dmPositionY", ctypes.c_int32),
                ("dmDisplayOrientation", ctypes.c_uint32),
                ("dmDisplayFixedOutput", ctypes.c_uint32),
                ("dmColor", ctypes.c_int16),
                ("dmDuplex", ctypes.c_int16),
                ("dmYResolution", ctypes.c_int16),
                ("dmTTOption", ctypes.c_int16),
                ("dmCollate", ctypes.c_int16),
                ("dmFormName", ctypes.c_wchar * 32),
                ("dmLogPixels", ctypes.c_uint16),
                ("dmBitsPerPel", ctypes.c_uint32),
                ("dmPelsWidth", ctypes.c_uint32),
                ("dmPelsHeight", ctypes.c_uint32),
                ("dmDisplayFlags", ctypes.c_uint32),
                ("dmDisplayFrequency", ctypes.c_uint32),
                ("dmICMMethod", ctypes.c_uint32),
                ("dmICMIntent", ctypes.c_uint32),
                ("dmMediaType", ctypes.c_uint32),
                ("dmDitherType", ctypes.c_uint32),
                ("dmReserved1", ctypes.c_uint32),
                ("dmReserved2", ctypes.c_uint32),
                ("dmPanningWidth", ctypes.c_uint32),
                ("dmPanningHeight", ctypes.c_uint32),
            ]

        enum_dev = _SYSTEM_DLL_LOADER.get_symbol("user32.dll", "EnumDisplayDevicesW")
        enum_set = _SYSTEM_DLL_LOADER.get_symbol("user32.dll", "EnumDisplaySettingsW")
        if enum_dev is not None and enum_set is not None:
            enum_dev.restype = ctypes.c_int
            enum_dev.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(_DisplayDeviceW), ctypes.c_uint32]
            enum_set.restype = ctypes.c_int
            enum_set.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(_DevModeW)]
            idx = 0
            while idx < 16:
                dd = _DisplayDeviceW()
                dd.cb = ctypes.sizeof(dd)
                if not enum_dev(None, idx, ctypes.byref(dd), 0):
                    break
                idx += 1
                if not (dd.StateFlags & 0x1):  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
                    continue
                dm = _DevModeW()
                dm.dmSize = ctypes.sizeof(dm)
                if enum_set(dd.DeviceName, 0xFFFFFFFF, ctypes.byref(dm)):
                    monitors.append({
                        "device": dd.DeviceName,
                        "width": int(dm.dmPelsWidth),
                        "height": int(dm.dmPelsHeight),
                        "refresh_hz": int(dm.dmDisplayFrequency) or 60,
                        "bpp": int(dm.dmBitsPerPel),
                        "primary": bool(dd.StateFlags & 0x4),
                        "source": "win32_enum_display_settings",
                    })
    if not monitors:
        monitors.append({
            "device": "FALLBACK",
            "width": 0,
            "height": 0,
            "refresh_hz": 60,
            "bpp": 32,
            "primary": True,
            "source": "fallback",
        })
    return monitors


# ===========================================================================
# #355 parse_icc_profile_header / convert_color_space_rgb
# ===========================================================================

_RENDERING_INTENTS = {
    0: "perceptual",
    1: "relative_colorimetric",
    2: "saturation",
    3: "absolute_colorimetric",
}


def parse_icc_profile_header(icc_bytes: bytes) -> Dict[str, Any]:
    """Parse a 128-byte ICC.1 binary profile header."""
    raw = bytes(icc_bytes)
    if len(raw) < 128:
        raise ValueError(f"ICC profile header must be at least 128 bytes, got {len(raw)}")
    if raw[36:40] != b"acsp":
        raise ValueError(f"Invalid ICC signature: {raw[36:40]!r} (expected b'acsp')")
    profile_size = struct.unpack_from(">I", raw, 0)[0]
    cmm_type = raw[4:8].decode("latin-1").strip()
    ver_major = raw[8]
    ver_minor = (raw[9] >> 4) & 0x0F
    ver_bugfix = raw[9] & 0x0F
    device_class = raw[12:16].decode("latin-1").strip()
    color_space = raw[16:20].decode("latin-1").strip()
    pcs = raw[20:24].decode("latin-1").strip()
    year, month, day, hour, minute, second = struct.unpack_from(">6H", raw, 24)
    platform = raw[40:44].decode("latin-1").strip()
    intent_num = struct.unpack_from(">I", raw, 64)[0]
    ix, iy, iz = struct.unpack_from(">3i", raw, 68)
    creator = raw[80:84].decode("latin-1").strip()
    return {
        "profile_size": profile_size,
        "cmm_type": cmm_type,
        "version": f"{ver_major}.{ver_minor}.{ver_bugfix}",
        "device_class": device_class,
        "color_space": color_space,
        "pcs": pcs,
        "created_iso": f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z",
        "platform": platform,
        "rendering_intent_code": intent_num,
        "rendering_intent": _RENDERING_INTENTS.get(intent_num, "unknown"),
        "pcs_illuminant_xyz": (round(ix / 65536.0, 5), round(iy / 65536.0, 5), round(iz / 65536.0, 5)),
        "creator": creator,
    }


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def _mat3_mul(m: Sequence[Sequence[float]], v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


_RGB_TO_XYZ: Dict[str, Tuple[Tuple[float, float, float], ...]] = {
    "srgb": (
        (0.4124564, 0.3575761, 0.1804375),
        (0.2126729, 0.7151522, 0.0721750),
        (0.0193339, 0.1191920, 0.9503041),
    ),
    "linear_srgb": (
        (0.4124564, 0.3575761, 0.1804375),
        (0.2126729, 0.7151522, 0.0721750),
        (0.0193339, 0.1191920, 0.9503041),
    ),
    "display_p3": (
        (0.4865709, 0.2656677, 0.1982173),
        (0.2289746, 0.6917385, 0.0792869),
        (0.0000000, 0.0451134, 1.0439444),
    ),
    "adobe_rgb": (
        (0.5767309, 0.1855540, 0.1881852),
        (0.2973769, 0.6273491, 0.0752741),
        (0.0270343, 0.0706872, 0.9911085),
    ),
    "bt2020": (
        (0.6369580, 0.1446169, 0.1688810),
        (0.2627002, 0.6779981, 0.0593017),
        (0.0000000, 0.0280727, 1.0609851),
    ),
}

_XYZ_TO_RGB: Dict[str, Tuple[Tuple[float, float, float], ...]] = {
    "srgb": (
        (3.2404542, -1.5371385, -0.4985314),
        (-0.9692660, 1.8760108, 0.0415560),
        (0.0556434, -0.2040259, 1.0572252),
    ),
    "linear_srgb": (
        (3.2404542, -1.5371385, -0.4985314),
        (-0.9692660, 1.8760108, 0.0415560),
        (0.0556434, -0.2040259, 1.0572252),
    ),
    "display_p3": (
        (2.4934969, -0.9313836, -0.4027108),
        (-0.8294890, 1.7626641, 0.0236247),
        (0.0358458, -0.0761724, 0.9568845),
    ),
    "adobe_rgb": (
        (2.0413690, -0.5649464, -0.3446944),
        (-0.9692660, 1.8760108, 0.0415560),
        (0.0134474, -0.1183897, 1.0154096),
    ),
    "bt2020": (
        (1.7166512, -0.3556708, -0.2533663),
        (-0.6666844, 1.6164812, 0.0157685),
        (0.0176399, -0.0427706, 0.9421031),
    ),
}


def convert_color_space_rgb(
    rgb: Tuple[int, int, int],
    profile: str = "srgb",
    *,
    source_profile: str = "srgb",
) -> Tuple[int, int, int]:
    """Convert an 8-bit RGB triple between ``srgb``, ``linear_srgb``, ``display_p3``, ``adobe_rgb``, and ``bt2020``."""
    dst = str(profile or "srgb").strip().lower().replace("-", "_")
    src = str(source_profile or "srgb").strip().lower().replace("-", "_")
    if dst not in _XYZ_TO_RGB:
        raise ValueError(f"Unsupported target color profile: {profile!r}")
    if src not in _RGB_TO_XYZ:
        raise ValueError(f"Unsupported source color profile: {source_profile!r}")
    if len(rgb) != 3:
        raise ValueError("rgb must be a 3-tuple")
    norm = [float(c) / 255.0 for c in rgb]
    if any(not (0.0 <= c <= 1.0) for c in norm):
        raise ValueError("RGB channel values must be in 0..255")
    if src == dst:
        return (int(rgb[0]), int(rgb[1]), int(rgb[2]))

    def _to_lin(vals: List[float], prof: str) -> Tuple[float, float, float]:
        if prof == "linear_srgb":
            return (vals[0], vals[1], vals[2])
        if prof == "adobe_rgb":
            return (vals[0] ** 2.19921875, vals[1] ** 2.19921875, vals[2] ** 2.19921875)
        return (_srgb_to_linear(vals[0]), _srgb_to_linear(vals[1]), _srgb_to_linear(vals[2]))

    def _from_lin(vals: Tuple[float, float, float], prof: str) -> Tuple[int, int, int]:
        clamped = (max(0.0, min(1.0, vals[0])), max(0.0, min(1.0, vals[1])), max(0.0, min(1.0, vals[2])))
        if prof == "linear_srgb":
            enc = clamped
        elif prof == "adobe_rgb":
            inv = 1.0 / 2.19921875
            enc = (clamped[0] ** inv, clamped[1] ** inv, clamped[2] ** inv)
        else:
            enc = (_linear_to_srgb(clamped[0]), _linear_to_srgb(clamped[1]), _linear_to_srgb(clamped[2]))
        return (int(round(enc[0] * 255.0)), int(round(enc[1] * 255.0)), int(round(enc[2] * 255.0)))

    lin_src = _to_lin(norm, src)
    xyz = _mat3_mul(_RGB_TO_XYZ[src], lin_src)
    lin_dst = _mat3_mul(_XYZ_TO_RGB[dst], xyz)
    return _from_lin(lin_dst, dst)


# ===========================================================================
# #356 measure_process_energy_estimate
# ===========================================================================

def measure_process_energy_estimate(
    cpu_ms: float,
    wall_ms: float,
    wakeups: int = 0,
    *,
    tdp_watts: float = 15.0,
) -> Dict[str, Any]:
    """Estimate process CPU + wakeup energy consumption (mJ / Wh / avg W)."""
    for label, val in (("cpu_ms", cpu_ms), ("wall_ms", wall_ms), ("tdp_watts", tdp_watts)):
        if isinstance(val, bool) or not math.isfinite(float(val)) or float(val) < 0.0:
            raise ValueError(f"{label} must be a non-negative finite number")
    if isinstance(wakeups, bool) or not isinstance(wakeups, int) or wakeups < 0:
        raise ValueError("wakeups must be a non-negative integer")

    cpu_s = float(cpu_ms) / 1000.0
    wall_s = max(float(wall_ms) / 1000.0, 1e-6)
    util = float(cpu_ms) / max(float(wall_ms), 1e-3)
    # Typical mobile/laptop CPU dynamic energy model scaled by TDP.
    active_power_w = float(tdp_watts) * 0.65
    cpu_energy_mj = cpu_s * active_power_w * 1000.0
    wakeup_energy_mj = wakeups * 0.5
    total_energy_mj = cpu_energy_mj + wakeup_energy_mj
    avg_power_w = (total_energy_mj / 1000.0) / wall_s
    if avg_power_w < 0.2:
        eff = "ultra_low"
    elif avg_power_w < 1.5:
        eff = "low"
    elif avg_power_w < 5.0:
        eff = "moderate"
    else:
        eff = "high"
    return {
        "cpu_ms": float(cpu_ms),
        "wall_ms": float(wall_ms),
        "wakeups": wakeups,
        "cpu_utilization": round(util, 4),
        "cpu_energy_mj": round(cpu_energy_mj, 3),
        "wakeup_energy_mj": round(wakeup_energy_mj, 3),
        "energy_mj": round(total_energy_mj, 3),
        "energy_wh": round(total_energy_mj / 3_600_000.0, 9),
        "avg_power_watts": round(avg_power_w, 4),
        "efficiency_class": eff,
    }


# ===========================================================================
# #361 InkStrokeCanvas (XSS-escaped SVG export)
# ===========================================================================

def _sanitize_svg_color(color: str) -> str:
    c = str(color or "#111827").strip()
    if _HEX_COLOR_RE.match(c) or c.lower() in _SAFE_NAMED_COLORS:
        return c
    raise ValueError(f"Unsafe SVG color rejected: {color!r}")


class InkStrokeCanvas:
    """Stylus pressure/tilt stroke recorder with XSS-escaped SVG export."""

    def __init__(self) -> None:
        self._strokes: List[Dict[str, Any]] = []
        self._active: Optional[Dict[str, Any]] = None

    @property
    def strokes(self) -> List[Dict[str, Any]]:
        return [dict(s, points=[dict(p) for p in s["points"]]) for s in self._strokes]

    def begin_stroke(self, color: str = "#111827", width: float = 2.0, tool: str = "pen") -> None:
        safe_color = _sanitize_svg_color(color)
        safe_tool = re.sub(r"[^a-zA-Z0-9_-]", "", str(tool or "pen"))[:24] or "pen"
        self._active = {
            "color": safe_color,
            "width": max(0.5, min(64.0, float(width))),
            "tool": safe_tool,
            "points": [],
        }

    def add_point(
        self,
        x: float,
        y: float,
        pressure: float = 0.5,
        tilt_x: float = 0.0,
        tilt_y: float = 0.0,
        timestamp_ms: float = 0.0,
    ) -> None:
        if self._active is None:
            self.begin_stroke()
        assert self._active is not None
        xf, yf = float(x), float(y)
        if not (math.isfinite(xf) and math.isfinite(yf)):
            raise ValueError("Stroke coordinates must be finite numbers")
        self._active["points"].append({
            "x": round(xf, 2),
            "y": round(yf, 2),
            "pressure": round(max(0.0, min(1.0, float(pressure))), 3),
            "tilt_x": round(max(-90.0, min(90.0, float(tilt_x))), 1),
            "tilt_y": round(max(-90.0, min(90.0, float(tilt_y))), 1),
            "t": round(max(0.0, float(timestamp_ms)), 1),
        })

    def end_stroke(self) -> Optional[Dict[str, Any]]:
        if self._active is None:
            return None
        stroke = self._active
        self._active = None
        if stroke["points"]:
            self._strokes.append(stroke)
            return dict(stroke, points=[dict(p) for p in stroke["points"]])
        return None

    def undo(self) -> Optional[Dict[str, Any]]:
        return self._strokes.pop() if self._strokes else None

    def clear(self) -> None:
        self._active = None
        self._strokes.clear()

    def to_svg(
        self,
        width: int = 800,
        height: int = 600,
        *,
        title: str = "XENO Ink Canvas",
        background: Optional[str] = None,
    ) -> str:
        w = max(1, int(width))
        h = max(1, int(height))
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
            f"<title>{html.escape(str(title), quote=True)}</title>",
        ]
        if background is not None:
            bg_safe = html.escape(_sanitize_svg_color(background), quote=True)
            parts.append(f'<rect x="0" y="0" width="{w}" height="{h}" fill="{bg_safe}"/>')
        for stroke in self._strokes:
            pts = stroke["points"]
            if not pts:
                continue
            color_esc = html.escape(_sanitize_svg_color(stroke["color"]), quote=True)
            tool_esc = html.escape(str(stroke["tool"]), quote=True)
            base_w = float(stroke["width"])
            if len(pts) == 1:
                p = pts[0]
                r = max(0.5, base_w * (0.4 + p["pressure"]))
                parts.append(
                    f'<circle data-tool="{tool_esc}" cx="{p["x"]}" cy="{p["y"]}" r="{r:.2f}" fill="{color_esc}"/>'
                )
            else:
                parts.append(f'<g data-tool="{tool_esc}" fill="none" stroke="{color_esc}" stroke-linecap="round" stroke-linejoin="round">')
                for a, b in zip(pts, pts[1:]):
                    avg_p = (a["pressure"] + b["pressure"]) / 2.0
                    sw = max(0.5, base_w * (0.35 + avg_p * 1.3))
                    parts.append(
                        f'<line x1="{a["x"]}" y1="{a["y"]}" x2="{b["x"]}" y2="{b["y"]}" stroke-width="{sw:.2f}"/>'
                    )
                parts.append("</g>")
        parts.append("</svg>")
        return "".join(parts)


# ===========================================================================
# #371 XInputGamepadController
# ===========================================================================

class _XInputGamepad(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_uint16),
        ("bLeftTrigger", ctypes.c_uint8),
        ("bRightTrigger", ctypes.c_uint8),
        ("sThumbLX", ctypes.c_int16),
        ("sThumbLY", ctypes.c_int16),
        ("sThumbRX", ctypes.c_int16),
        ("sThumbRY", ctypes.c_int16),
    ]


class _XInputState(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", ctypes.c_uint32),
        ("Gamepad", _XInputGamepad),
    ]


class XInputGamepadController:
    """XInput probe and gamepad-state-to-browser-action mapper (safe fallback if absent)."""

    DPAD_UP = 0x0001
    DPAD_DOWN = 0x0002
    DPAD_LEFT = 0x0004
    DPAD_RIGHT = 0x0008
    START = 0x0010
    BACK = 0x0020
    LEFT_SHOULDER = 0x0100
    RIGHT_SHOULDER = 0x0200
    A = 0x1000
    B = 0x2000
    X = 0x4000
    Y = 0x8000

    _BUTTON_ACTION_MAP: Tuple[Tuple[int, str], ...] = (
        (DPAD_UP, "scroll_up"),
        (DPAD_DOWN, "scroll_down"),
        (DPAD_LEFT, "focus_prev"),
        (DPAD_RIGHT, "focus_next"),
        (START, "toggle_menu"),
        (BACK, "tabs_overview"),
        (LEFT_SHOULDER, "prev_tab"),
        (RIGHT_SHOULDER, "next_tab"),
        (A, "activate"),
        (B, "navigate_back"),
        (X, "reload"),
        (Y, "focus_omnibox"),
    )

    def __init__(self) -> None:
        self._loader = LazyDllLoader(["xinput1_4.dll", "xinput9_1_0.dll", "xinput1_3.dll"])
        self._dll_name: Optional[str] = None
        self._get_state_fn: Optional[Any] = None

    def _ensure_fn(self) -> Optional[Any]:
        if self._get_state_fn is not None:
            return self._get_state_fn
        for name in ("xinput1_4.dll", "xinput9_1_0.dll", "xinput1_3.dll"):
            fn = self._loader.get_symbol(name, "XInputGetState")
            if fn is not None:
                fn.restype = ctypes.c_uint32
                fn.argtypes = [ctypes.c_uint32, ctypes.POINTER(_XInputState)]
                self._dll_name = name
                self._get_state_fn = fn
                return fn
        return None

    def probe(self) -> Dict[str, Any]:
        fn = self._ensure_fn()
        if fn is None:
            return {"available": False, "dll_name": None, "connected_slots": [], "platform": sys.platform}
        connected: List[int] = []
        for slot in range(4):
            st = _XInputState()
            if int(fn(slot, ctypes.byref(st))) == 0:
                connected.append(slot)
        return {
            "available": True,
            "dll_name": self._dll_name,
            "connected_slots": connected,
            "platform": sys.platform,
        }

    def map_state_to_actions(
        self,
        buttons: int,
        left_trigger: int = 0,
        right_trigger: int = 0,
        thumb_lx: int = 0,
        thumb_ly: int = 0,
        thumb_rx: int = 0,
        thumb_ry: int = 0,
        *,
        deadzone: int = 7849,
        trigger_threshold: int = 40,
    ) -> List[Dict[str, Any]]:
        actions: List[Dict[str, Any]] = []
        bmask = int(buttons) & 0xFFFF
        for mask, act in self._BUTTON_ACTION_MAP:
            if bmask & mask:
                actions.append({"action": act, "source": "button", "value": 1.0})
        if int(left_trigger) >= trigger_threshold:
            actions.append({"action": "zoom_out", "source": "left_trigger", "value": round(min(255, int(left_trigger)) / 255.0, 3)})
        if int(right_trigger) >= trigger_threshold:
            actions.append({"action": "zoom_in", "source": "right_trigger", "value": round(min(255, int(right_trigger)) / 255.0, 3)})
        if abs(int(thumb_ly)) > deadzone:
            norm_y = round(max(-1.0, min(1.0, int(thumb_ly) / 32767.0)), 3)
            actions.append({"action": "smooth_scroll", "source": "left_stick_y", "value": norm_y})
        if abs(int(thumb_lx)) > deadzone:
            norm_x = round(max(-1.0, min(1.0, int(thumb_lx) / 32767.0)), 3)
            actions.append({"action": "pan_horizontal", "source": "left_stick_x", "value": norm_x})
        if abs(int(thumb_rx)) > deadzone or abs(int(thumb_ry)) > deadzone:
            actions.append({
                "action": "cursor_move",
                "source": "right_stick",
                "dx": round(max(-1.0, min(1.0, int(thumb_rx) / 32767.0)), 3) if abs(int(thumb_rx)) > deadzone else 0.0,
                "dy": round(max(-1.0, min(1.0, int(thumb_ry) / 32767.0)), 3) if abs(int(thumb_ry)) > deadzone else 0.0,
            })
        return actions

    def poll(self, slot: int = 0) -> Dict[str, Any]:
        if not (0 <= slot <= 3):
            raise ValueError("XInput slot must be in 0..3")
        fn = self._ensure_fn()
        if fn is None:
            return {"connected": False, "slot": slot, "packet": 0, "actions": []}
        st = _XInputState()
        if int(fn(slot, ctypes.byref(st))) != 0:
            return {"connected": False, "slot": slot, "packet": 0, "actions": []}
        gp = st.Gamepad
        return {
            "connected": True,
            "slot": slot,
            "packet": int(st.dwPacketNumber),
            "actions": self.map_state_to_actions(
                gp.wButtons,
                gp.bLeftTrigger,
                gp.bRightTrigger,
                gp.sThumbLX,
                gp.sThumbLY,
                gp.sThumbRX,
                gp.sThumbRY,
            ),
        }


# ===========================================================================
# #374 SubtitleOverlayController
# ===========================================================================

def _sub_ts_ms(h: Optional[str], m: str, s: str, ms: str) -> int:
    return (((int(h) if h else 0) * 3600) + int(m) * 60 + int(s)) * 1000 + int(ms)


class SubtitleOverlayController:
    """SRT/VTT cue lookup and XSS-safe large-text overlay formatter."""

    def __init__(self) -> None:
        self._cues: List[Dict[str, Any]] = []
        self._style: Dict[str, Any] = {
            "font_size_px": 32,
            "high_contrast": True,
            "background_opacity": 0.82,
            "max_chars_per_line": 42,
            "position": "bottom",
        }

    def set_style(
        self,
        *,
        font_size_px: Optional[int] = None,
        high_contrast: Optional[bool] = None,
        background_opacity: Optional[float] = None,
        max_chars_per_line: Optional[int] = None,
        position: Optional[str] = None,
    ) -> Dict[str, Any]:
        if font_size_px is not None:
            self._style["font_size_px"] = max(14, min(96, int(font_size_px)))
        if high_contrast is not None:
            self._style["high_contrast"] = bool(high_contrast)
        if background_opacity is not None:
            self._style["background_opacity"] = round(max(0.0, min(1.0, float(background_opacity))), 2)
        if max_chars_per_line is not None:
            self._style["max_chars_per_line"] = max(16, min(120, int(max_chars_per_line)))
        if position is not None:
            pos = str(position).strip().lower()
            if pos not in ("top", "center", "bottom"):
                raise ValueError("position must be 'top', 'center', or 'bottom'")
            self._style["position"] = pos
        return dict(self._style)

    def load_text(self, subtitle_text: str, *, fmt: str = "auto") -> int:
        raw = str(subtitle_text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        mode = str(fmt or "auto").strip().lower()
        if mode == "auto":
            mode = "vtt" if raw.lstrip().startswith("WEBVTT") else "srt"
        blocks = re.split(r"\n{2,}", raw.strip())
        cues: List[Dict[str, Any]] = []
        for block in blocks:
            lines = [ln for ln in block.split("\n") if ln.strip() != ""]
            if not lines:
                continue
            head = lines[0].strip()
            if mode == "vtt" and head.startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
                continue
            t_idx = 0
            if "-->" not in lines[0] and len(lines) >= 2 and "-->" in lines[1]:
                t_idx = 1
            m = _SRT_TIME_RE.match(lines[t_idx])
            if not m:
                continue
            start_ms = _sub_ts_ms(m.group(1), m.group(2), m.group(3), m.group(4))
            end_ms = _sub_ts_ms(m.group(5), m.group(6), m.group(7), m.group(8))
            text = " ".join(ln.strip() for ln in lines[t_idx + 1 :]).strip()
            if end_ms >= start_ms and text:
                cues.append({"start_ms": start_ms, "end_ms": end_ms, "text": text})
        cues.sort(key=lambda c: (c["start_ms"], c["end_ms"]))
        self._cues = cues
        return len(cues)

    def cue_at(self, position_ms: int) -> Optional[Dict[str, Any]]:
        pos = int(position_ms)
        for cue in self._cues:
            if cue["start_ms"] <= pos < cue["end_ms"]:
                return dict(cue)
        return None

    def cues_in_range(self, start_ms: int, end_ms: int) -> List[Dict[str, Any]]:
        s, e = int(start_ms), int(end_ms)
        return [dict(c) for c in self._cues if c["end_ms"] > s and c["start_ms"] < e]

    def format_overlay(self, position_ms: int) -> Dict[str, Any]:
        cue = self.cue_at(position_ms)
        style = dict(self._style)
        if cue is None:
            return {
                "active": False,
                "text": "",
                "lines": [],
                "start_ms": None,
                "end_ms": None,
                "html": "",
                "style": style,
            }
        wrapped = textwrap.wrap(cue["text"], width=int(style["max_chars_per_line"])) or [cue["text"]]
        fg = "#FFFFFF" if style["high_contrast"] else "#F1F5F9"
        bg = f"rgba(0,0,0,{style['background_opacity']})"
        escaped_lines = "<br/>".join(html.escape(ln, quote=True) for ln in wrapped)
        pos_css = "top:6%;" if style["position"] == "top" else ("top:45%;" if style["position"] == "center" else "bottom:8%;")
        overlay_html = (
            f'<div class="xeno-subtitle-overlay" role="status" aria-live="polite" '
            f'style="position:fixed;left:50%;transform:translateX(-50%);{pos_css}'
            f'font-size:{style["font_size_px"]}px;line-height:1.35;color:{fg};background:{bg};'
            f'padding:8px 16px;border-radius:8px;max-width:90vw;text-align:center;">'
            f"{escaped_lines}</div>"
        )
        return {
            "active": True,
            "text": cue["text"],
            "lines": wrapped,
            "start_ms": cue["start_ms"],
            "end_ms": cue["end_ms"],
            "html": overlay_html,
            "style": style,
        }
