#!/usr/bin/env python3
"""
XENO-Browser — Per-Workspace Network Privacy Profile, Tor Helpers & Kill-Switch Core.

Implements the pure-Python foundation specified in docs/TOP10_NETWORK_PRIVACY_2026-12-23.md:
  - NetworkProfile dataclass + strict invariant validation + DailyDriverStore persistence
  - Safe Chromium/WebView2 CLI argument builder (no empty proxy, no injection, no direct fallback)
  - Fail-closed TCP / SOCKS5 proxy health probe
  - .onion classification, navigation gating & Onion-Location header parsing
  - Ephemeral data policy & Referer trimming
  - Tor config (`torrc`) generator, cookie auth formatting, bootstrap/circuit parsers
  - Cloudflare WARP local proxy detector (honest non-anonymity semantics)
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import tempfile
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple, Union

HONEST_TOR_WARNING = (
    "Tor provides onion routing and anti-leak protection (not full anonymity). "
    "WebView2/Edge is NOT Tor Browser: browser fingerprinting, logins, and JavaScript "
    "can still deanonymize you. UDP/QUIC and non-proxied WebRTC are disabled in Tor mode; "
    "there is no embedded L3 VPN without a kernel TUN driver and administrator privileges."
)

VALID_KINDS = frozenset({"direct", "socks5", "http", "tor", "warp", "system"})
PROXIED_KINDS = frozenset({"socks5", "http", "tor", "warp"})
VALID_DNS_MODES = frozenset({"system", "remote", "doh"})
VALID_WEBRTC_POLICIES = frozenset({"default", "disable_non_proxied_udp"})

_CTRL_OR_WS_RE = re.compile(r"[\x00-\x20\x7f]")
_CTRL_LINE_RE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")
_INJECT_ARG_CHARS = frozenset({'"', "'", "`", ";", "|", "&", "\r", "\n", "\x00"})
_ONION_V3_LABEL_RE = re.compile(r"^[a-z2-7]{56}$")
_PROFILE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")
_SAFE_BYPASS_RE = re.compile(r"^[a-zA-Z0-9.*:\[\]-]+$")
_SAFE_RESOLVER_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_BOOTSTRAP_KV_RE = re.compile(r'([A-Z]+)=("([^"]*)"|[^\s]+)')


def _reject_ctrl_line(value: str, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    if "\r" in value or "\n" in value or "\x00" in value or _CTRL_LINE_RE.search(value):
        raise ValueError(f"Control characters or newlines rejected in {label}")
    return value


def _parse_proxy_url(proxy_url: str, kind: str) -> Tuple[str, str, int]:
    if not isinstance(proxy_url, str) or not proxy_url.strip():
        raise ValueError(f"Proxy URL must be non-empty for network profile kind={kind!r}")
    u = proxy_url.strip()
    if _CTRL_OR_WS_RE.search(u) or any(ch in _INJECT_ARG_CHARS for ch in u):
        raise ValueError("Unsafe characters rejected in proxy_url")
    parsed = urllib.parse.urlparse(u)
    scheme = (parsed.scheme or "").lower()
    allowed: Tuple[str, ...]
    if kind in ("tor", "socks5"):
        allowed = ("socks5", "socks5h")
    elif kind == "http":
        allowed = ("http", "https")
    elif kind == "warp":
        allowed = ("socks5", "socks5h", "http", "https")
    else:
        allowed = ()
    if scheme not in allowed:
        raise ValueError(f"Scheme {scheme!r} is not allowed for kind={kind!r} (expected {allowed})")
    host = (parsed.hostname or "").strip()
    if not host:
        raise ValueError("proxy_url must include a valid hostname")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid port in proxy_url") from exc
    if port is None or not (1 <= port <= 65535):
        raise ValueError("proxy_url must specify a valid TCP port (1..65535)")
    return scheme, host, port


def _validate_port(port: int, label: str, allow_zero: bool = True) -> int:
    if isinstance(port, bool) or not isinstance(port, int):
        raise ValueError(f"{label} must be an integer")
    lo = 0 if allow_zero else 1
    if not (lo <= port <= 65535):
        raise ValueError(f"{label} out of range ({lo}..65535): {port}")
    return port


@dataclass
class NetworkProfile:
    id: str = "default"
    kind: str = "direct"
    proxy_url: str = ""
    bypass_list: Tuple[str, ...] = ()
    dns_mode: str = "system"
    doh_template: str = ""
    webrtc_policy: str = "default"
    kill_switch: bool = False
    disable_quic: bool = False
    ephemeral_data: bool = False
    isolate_socks_auth: bool = True

    def validate(self) -> "NetworkProfile":
        if not isinstance(self.id, str) or not _PROFILE_ID_RE.match(self.id):
            raise ValueError(f"Invalid network profile id: {self.id!r}")
        if self.kind not in VALID_KINDS:
            raise ValueError(f"Unsupported network profile kind: {self.kind!r}")
        if self.dns_mode not in VALID_DNS_MODES:
            raise ValueError(f"Unsupported dns_mode: {self.dns_mode!r}")
        if self.webrtc_policy not in VALID_WEBRTC_POLICIES:
            raise ValueError(f"Unsupported webrtc_policy: {self.webrtc_policy!r}")

        if not isinstance(self.bypass_list, (tuple, list)):
            raise ValueError("bypass_list must be a tuple or list of strings")
        for entry in self.bypass_list:
            if not isinstance(entry, str) or not _SAFE_BYPASS_RE.match(entry):
                raise ValueError(f"Invalid bypass_list entry: {entry!r}")

        if self.doh_template:
            if self.kind != "direct":
                raise ValueError("doh_template is only permitted in direct mode")
            if _CTRL_OR_WS_RE.search(self.doh_template) or any(ch in _INJECT_ARG_CHARS for ch in self.doh_template):
                raise ValueError("Unsafe characters rejected in doh_template")
            dp = urllib.parse.urlparse(self.doh_template)
            if dp.scheme.lower() != "https" or not dp.hostname:
                raise ValueError("doh_template must be an https:// URL")

        if self.kind != "direct" and self.webrtc_policy != "disable_non_proxied_udp":
            raise ValueError(
                f"Security invariant violated: kind={self.kind!r} requires webrtc_policy='disable_non_proxied_udp'"
            )

        if self.kind in PROXIED_KINDS:
            _parse_proxy_url(self.proxy_url, self.kind)

        if self.kind == "tor":
            if self.dns_mode != "remote":
                raise ValueError("Security invariant violated: tor mode requires dns_mode='remote'")
            if not self.kill_switch:
                raise ValueError("Security invariant violated: tor mode requires kill_switch=True")
            if not self.disable_quic:
                raise ValueError("Security invariant violated: tor mode requires disable_quic=True")
            if self.bypass_list:
                raise ValueError("Security invariant violated: bypass_list must be empty in tor mode")

        return self

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "proxy_url": self.proxy_url,
            "bypass_list": list(self.bypass_list),
            "dns_mode": self.dns_mode,
            "doh_template": self.doh_template,
            "webrtc_policy": self.webrtc_policy,
            "kill_switch": bool(self.kill_switch),
            "disable_quic": bool(self.disable_quic),
            "ephemeral_data": bool(self.ephemeral_data),
            "isolate_socks_auth": bool(self.isolate_socks_auth),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NetworkProfile":
        if not isinstance(data, dict):
            raise ValueError("NetworkProfile data must be a dict")
        kind = str(data.get("kind", "direct"))
        default_webrtc = "disable_non_proxied_udp" if kind != "direct" else "default"
        default_dns = "remote" if kind in PROXIED_KINDS else "system"
        default_ks = kind == "tor"
        default_quic = kind == "tor"
        default_eph = kind == "tor"
        raw_bypass = data.get("bypass_list", ())
        bypass = tuple(str(x) for x in raw_bypass) if isinstance(raw_bypass, (list, tuple)) else ()
        profile = cls(
            id=str(data.get("id", "default")),
            kind=kind,
            proxy_url=str(data.get("proxy_url", "")),
            bypass_list=bypass,
            dns_mode=str(data.get("dns_mode", default_dns)),
            doh_template=str(data.get("doh_template", "")),
            webrtc_policy=str(data.get("webrtc_policy", default_webrtc)),
            kill_switch=bool(data.get("kill_switch", default_ks)),
            disable_quic=bool(data.get("disable_quic", default_quic)),
            ephemeral_data=bool(data.get("ephemeral_data", default_eph)),
            isolate_socks_auth=bool(data.get("isolate_socks_auth", True)),
        )
        return profile.validate()


def load_network_profile(store: Any, ws_id: str) -> NetworkProfile:
    mapping = store.get_setting("network_profiles", {})
    if isinstance(mapping, dict) and ws_id in mapping and isinstance(mapping[ws_id], dict):
        return NetworkProfile.from_dict(mapping[ws_id])
    return NetworkProfile(id=ws_id if _PROFILE_ID_RE.match(ws_id or "") else "default")


def save_network_profile(store: Any, ws_id: str, profile: NetworkProfile) -> None:
    if not isinstance(ws_id, str) or not _PROFILE_ID_RE.match(ws_id):
        raise ValueError(f"Invalid workspace id: {ws_id!r}")
    profile.validate()
    existing = store.get_setting("network_profiles", {})
    mapping = dict(existing) if isinstance(existing, dict) else {}
    mapping[ws_id] = profile.to_dict()
    store.set_setting("network_profiles", mapping)


def build_browser_args(profile: NetworkProfile, base_args: str = "") -> str:
    """Build Chromium/WebView2 additional browser arguments enforcing profile invariants."""
    profile.validate()
    parts: List[str] = []
    if base_args and base_args.strip():
        _reject_ctrl_line(base_args, "base_args")
        parts.append(base_args.strip())

    if profile.kind in PROXIED_KINDS:
        scheme, host, port = _parse_proxy_url(profile.proxy_url, profile.kind)
        arg_scheme = "socks5" if scheme in ("socks5", "socks5h") else scheme
        fmt_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
        parts.append(f"--proxy-server={arg_scheme}://{fmt_host}:{port}")
        if profile.bypass_list and profile.kind != "tor":
            parts.append(f"--proxy-bypass-list={';'.join(profile.bypass_list)}")
        if profile.kind == "tor" or scheme == "socks5h":
            raw_host = host.strip().strip("[]").lower()
            is_loopback = raw_host in ("127.0.0.1", "localhost", "::1")
            if not is_loopback:
                is_valid_exclude = False
                try:
                    ipaddress.ip_address(raw_host)
                    is_valid_exclude = True
                except ValueError:
                    if _SAFE_RESOLVER_HOST_RE.match(raw_host):
                        is_valid_exclude = True
                if not is_valid_exclude:
                    raise ValueError(f"Unsafe proxy host rejected for host-resolver-rules: {host!r}")
                exclude_host = raw_host
            else:
                exclude_host = "127.0.0.1"
            parts.append(f'--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE {exclude_host}"')

    if profile.kind != "direct":
        parts.append("--force-webrtc-ip-handling-policy=disable_non_proxied_udp")

    if profile.disable_quic or profile.kind == "tor":
        parts.append("--disable-quic")

    if profile.kind == "direct" and profile.dns_mode == "doh" and profile.doh_template:
        parts.append("--dns-over-https-mode=secure")
        parts.append(f"--dns-over-https-templates={profile.doh_template}")

    return " ".join(parts)


def probe_proxy_health(profile: NetworkProfile, timeout: float = 2.0) -> Dict[str, Any]:
    """Fail-closed reachability / SOCKS5 handshake check for the active NetworkProfile."""
    try:
        profile.validate()
    except ValueError as exc:
        return {"ok": False, "reason": str(exc)}

    if profile.kind in ("direct", "system"):
        return {"ok": True, "reason": profile.kind}

    scheme, host, port = _parse_proxy_url(profile.proxy_url, profile.kind)
    sock: Optional[socket.socket] = None
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.settimeout(timeout)
        if scheme in ("socks5", "socks5h"):
            # Offer no-auth (0x00) and username/password (0x02) for IsolateSOCKSAuth compatibility
            sock.sendall(b"\x05\x02\x00\x02")
            resp = b""
            while len(resp) < 2:
                chunk = sock.recv(2 - len(resp))
                if not chunk:
                    break
                resp += chunk
            if len(resp) != 2 or resp[0] != 0x05 or resp[1] not in (0x00, 0x02):
                return {"ok": False, "reason": "socks5_handshake_failed"}
            return {"ok": True, "reason": "socks5_ready"}
        if scheme == "https":
            ctx = ssl.create_default_context()
            sock = ctx.wrap_socket(sock, server_hostname=host)
            sock.settimeout(timeout)
        sock.sendall(b"OPTIONS * HTTP/1.0\r\nHost: proxy-health.invalid\r\n\r\n")
        prefix = b""
        while len(prefix) < 5:
            chunk = sock.recv(5 - len(prefix))
            if not chunk:
                break
            prefix += chunk
        if not prefix.startswith(b"HTTP/"):
            return {"ok": False, "reason": "http_proxy_probe_failed"}
        return {"ok": True, "reason": "http_proxy_reachable"}
    except OSError as exc:
        return {"ok": False, "reason": f"proxy_unreachable: {exc.__class__.__name__}"}
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def is_onion_url(url: str) -> bool:
    """Return True for ANY .onion host (or bare 'onion') to prevent malformed DNS leaks outside Tor."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https", "ws", "wss"):
        return False
    host = (parsed.hostname or "").rstrip(".").lower()
    return host == "onion" or host.endswith(".onion")


def _is_valid_v3_onion_url(url: str) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host.endswith(".onion"):
        return False
    label = host[:-6].rsplit(".", 1)[-1]
    return bool(_ONION_V3_LABEL_RE.match(label))


def check_onion_navigation(url: str, profile: NetworkProfile) -> Tuple[bool, str]:
    if is_onion_url(url):
        if profile.kind != "tor":
            return False, "Navigation to .onion addresses is blocked outside Tor mode."
        return True, "ok"
    return True, "ok"


def parse_onion_location_header(value: str, source_url: str) -> Optional[str]:
    if not isinstance(value, str) or not isinstance(source_url, str):
        return None
    val = value.strip()
    src = source_url.strip()
    if not val or not src or _CTRL_OR_WS_RE.search(val) or _CTRL_OR_WS_RE.search(src):
        return None
    try:
        sp = urllib.parse.urlparse(src)
        vp = urllib.parse.urlparse(val)
    except ValueError:
        return None
    # RFC / Tor spec: Onion-Location is only honored on HTTPS non-onion clearnet responses.
    if sp.scheme.lower() != "https" or not sp.hostname or is_onion_url(src):
        return None
    if vp.scheme.lower() not in ("http", "https") or vp.username is not None or vp.password is not None:
        return None
    if not _is_valid_v3_onion_url(val):
        return None
    return val


def should_persist_data(profile: NetworkProfile) -> bool:
    return profile.kind != "tor" and not bool(profile.ephemeral_data)


def _origin_of(parsed: urllib.parse.ParseResult) -> str:
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port_part = f":{parsed.port}" if parsed.port is not None else ""
    return f"{scheme}://{host}{port_part}/"


def trim_referer(referer: str, target_url: str, profile: NetworkProfile) -> str:
    if not referer or not isinstance(referer, str) or not isinstance(target_url, str):
        return ""
    try:
        rp = urllib.parse.urlparse(referer.strip())
        tp = urllib.parse.urlparse(target_url.strip())
    except ValueError:
        return ""
    if rp.scheme.lower() not in ("http", "https") or not rp.hostname:
        return ""
    if tp.scheme.lower() not in ("http", "https") or not tp.hostname:
        return ""
    # Never leak HTTPS referer to HTTP
    if rp.scheme.lower() == "https" and tp.scheme.lower() == "http":
        return ""
    # Never leak clearnet referer into .onion or vice versa
    if is_onion_url(referer) != is_onion_url(target_url):
        return ""
    same_origin = (
        rp.scheme.lower() == tp.scheme.lower()
        and (rp.hostname or "").lower() == (tp.hostname or "").lower()
        and rp.port == tp.port
    )
    if same_origin:
        return referer.strip() if should_persist_data(profile) else _origin_of(rp)
    if profile.kind == "tor" or profile.ephemeral_data:
        return ""
    return _origin_of(rp)


def generate_torrc(
    data_dir: str,
    socks_port: int,
    control_port: int,
    *,
    extra_socks_ports: Sequence[int] = (),
    cookie_auth: bool = True,
    isolate_socks_auth: bool = True,
    bridges: Optional[Sequence[str]] = None,
    transport_plugins: Optional[Sequence[str]] = None,
) -> str:
    """Generate a hardened loopback-only torrc string rejecting directive/control-char injection.

    Tor treats `#` as a comment and unquoted whitespace as a delimiter, and interprets
    `\\\\` and `\\"` escapes inside double-quoted values. Paths containing spaces, quotes,
    `#`, or backslashes (including Windows paths) are wrapped in double quotes and escaped.
    """
    clean_dir = _reject_ctrl_line(data_dir, "data_dir").strip()
    if not clean_dir:
        raise ValueError("data_dir must be non-empty")
    if "\t" in clean_dir:
        raise ValueError("Tab characters rejected in data_dir")
    torrc_dir = _quote_torrc_path(clean_dir)
    sp = _validate_port(socks_port, "socks_port", allow_zero=True)
    cp = _validate_port(control_port, "control_port", allow_zero=True)

    iso_flag = " IsolateSOCKSAuth" if isolate_socks_auth else ""
    lines = [
        f"DataDirectory {torrc_dir}",
        f"SocksPort 127.0.0.1:{sp}{iso_flag}",
    ]
    for extra in extra_socks_ports:
        ep = _validate_port(extra, "extra_socks_ports entry", allow_zero=False)
        lines.append(f"SocksPort 127.0.0.1:{ep}{iso_flag}")
    lines.append(f"ControlPort 127.0.0.1:{cp}")
    if cookie_auth:
        lines.append("CookieAuthentication 1")
    lines.append("AvoidDiskWrites 1")
    lines.append("ClientOnly 1")

    clean_plugins = []
    for plug in (transport_plugins or ()):
        p = _reject_ctrl_line(plug, "transport_plugin").strip()
        if not p:
            raise ValueError("Empty ClientTransportPlugin entry")
        clean_plugins.append(p)
    for p in clean_plugins:
        lines.append(f"ClientTransportPlugin {p}")

    clean_bridges = []
    for br in (bridges or ()):
        b = _reject_ctrl_line(br, "bridge").strip()
        if not b:
            raise ValueError("Empty Bridge entry")
        clean_bridges.append(b)
    if clean_bridges:
        lines.append("UseBridges 1")
        for b in clean_bridges:
            lines.append(f"Bridge {b}")

    return "\n".join(lines) + "\n"


def _quote_torrc_path(raw: str) -> str:
    if any(ch in raw for ch in (" ", '"', "#", "\\")):
        escaped = raw.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return raw


def format_control_auth_command(cookie_bytes: bytes) -> str:
    if not isinstance(cookie_bytes, (bytes, bytearray)) or len(cookie_bytes) != 32:
        raise ValueError("Tor control auth cookie must be exactly 32 bytes")
    return f"AUTHENTICATE {bytes(cookie_bytes).hex()}\r\n"


def parse_bootstrap_phase(line: str) -> Dict[str, Any]:
    text = (line or "").strip()
    kv: Dict[str, str] = {}
    for m in _BOOTSTRAP_KV_RE.finditer(text):
        key = m.group(1)
        val = m.group(3) if m.group(3) is not None else m.group(2)
        kv[key] = val
    try:
        progress = int(kv.get("PROGRESS", "0"))
    except ValueError:
        progress = 0
    progress = max(0, min(100, progress))
    tag = kv.get("TAG", "")
    summary = kv.get("SUMMARY", "")
    return {
        "progress": progress,
        "tag": tag,
        "summary": summary,
        "done": progress == 100 and (tag == "done" or not tag),
    }


def parse_circuit_status(lines: Sequence[str]) -> List[Dict[str, Any]]:
    circuits: List[Dict[str, Any]] = []
    for raw in lines:
        line = (raw or "").strip()
        if not line or line in ("250 OK", ".") or line.startswith("250-circuit-status=") or line.startswith("250+circuit-status="):
            continue
        parts = line.split()
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        cid, status = parts[0], parts[1]
        hops: List[str] = []
        idx = 2
        if idx < len(parts) and "=" not in parts[idx]:
            hops = [h for h in parts[idx].split(",") if h]
            idx += 1
        purpose = ""
        for tok in parts[idx:]:
            if tok.startswith("PURPOSE="):
                purpose = tok.split("=", 1)[1]
        circuits.append({
            "id": cid,
            "status": status,
            "hops": hops,
            "purpose": purpose,
        })
    return circuits


def make_workspace_socks_cred(ws_id: str) -> Tuple[str, str]:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "", (ws_id or "default")).lower()[:24] or "default"
    return (f"xeno_{clean}", secrets.token_hex(16))


def detect_warp(probe_ports: Sequence[int] = (40000,)) -> Dict[str, Any]:
    """Detect local Cloudflare WARP CLI/proxy without claiming anonymity."""
    cli_path = shutil.which("warp-cli")
    if cli_path is None and os.name == "nt":
        win_default = r"C:\Program Files\Cloudflare\Cloudflare WARP\warp-cli.exe"
        if os.path.isfile(win_default):
            cli_path = win_default

    running_port: Optional[int] = None
    for port in probe_ports:
        if not isinstance(port, int) or not (1 <= port <= 65535):
            continue
        sock: Optional[socket.socket] = None
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=0.35)
            running_port = port
            break
        except OSError:
            continue
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    return {
        "installed": cli_path is not None or running_port is not None,
        "proxy_running": running_port is not None,
        "port": running_port,
        "proxy_url": f"socks5://127.0.0.1:{running_port}" if running_port is not None else None,
        "cli_path": cli_path,
        "warning": "Cloudflare WARP is a VPN proxy (not Tor anonymity); cloudflared is NOT a VPN.",
    }


# ---------------------------------------------------------------------------
# Tor Live ControlPort Client, Tracking Parameter Stripper & GPC Headers
# ---------------------------------------------------------------------------

GLOBAL_PRIVACY_CONTROL_HEADER: Tuple[str, str] = ("Sec-GPC", "1")

TRACKING_PARAM_PREFIXES: Tuple[str, ...] = ("utm_",)
TRACKING_PARAM_EXACT: FrozenSet[str] = frozenset({
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_eid",
    "yclid",
    "igshid",
    "si",
    "ref_src",
    "_hsenc",
    "_hsmi",
    "spm",
})

_MAX_CONTROL_REPLY_LINES = 5000
_MAX_CONTROL_REPLY_BYTES = 1024 * 1024


def build_privacy_headers(enable_gpc: bool = True, *, enable_dnt: bool = False) -> Dict[str, str]:
    """Return privacy opt-out HTTP request headers (Global Privacy Control / DNT)."""
    headers: Dict[str, str] = {}
    if enable_gpc:
        key, val = GLOBAL_PRIVACY_CONTROL_HEADER
        headers[key] = val
    if enable_dnt:
        headers["DNT"] = "1"
    return headers


def is_valid_onion_host(host: str) -> bool:
    """Return True if ``host`` is a valid strict v3 ``.onion`` hostname."""
    if not isinstance(host, str):
        return False
    raw = host.strip().lower().rstrip(".")
    if not raw or _CTRL_OR_WS_RE.search(raw) or "/" in raw or ":" in raw:
        return False
    if not raw.endswith(".onion"):
        return False
    label = raw[:-6].rsplit(".", 1)[-1]
    return bool(_ONION_V3_LABEL_RE.match(label))


def strip_tracking_params(url: str) -> Tuple[str, List[str]]:
    """Strip known marketing/tracking query parameters from an HTTP(S) URL.

    Returns ``(cleaned_url, stripped_param_names)``. Safe on malformed or non-HTTP URLs.
    """
    if not isinstance(url, str):
        return "", []
    if not url or _CTRL_LINE_RE.search(url):
        return url, []
    try:
        split = urllib.parse.urlsplit(url)
    except ValueError:
        return url, []
    if split.scheme.lower() not in ("http", "https") or not split.query:
        return url, []

    pairs = urllib.parse.parse_qsl(split.query, keep_blank_values=True)
    kept: List[Tuple[str, str]] = []
    removed: List[str] = []
    for key, val in pairs:
        low_key = key.lower()
        if low_key in TRACKING_PARAM_EXACT or low_key.startswith(TRACKING_PARAM_PREFIXES):
            removed.append(key)
        else:
            kept.append((key, val))

    if not removed:
        return url, []

    new_query = urllib.parse.urlencode(kept, doseq=False)
    cleaned = urllib.parse.urlunsplit((split.scheme, split.netloc, split.path, new_query, split.fragment))
    return cleaned, removed


class TorControlError(RuntimeError):
    """Raised on Tor ControlPort connection, protocol, or authentication errors."""


class TorControlClient:
    """Pure-Python TCP client for Tor's ControlPort (e.g., ``127.0.0.1:9051``)."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9051,
        *,
        timeout: float = 5.0,
        password: Optional[str] = None,
        cookie_path: Optional[str] = None,
    ) -> None:
        clean_host = _reject_ctrl_line(host, "host").strip()
        if not clean_host:
            raise ValueError("Tor ControlPort host must be non-empty")
        self.host = clean_host
        self.port = _validate_port(port, "port", allow_zero=False)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be a positive number")
        self.timeout = float(timeout)
        if password is not None:
            _reject_ctrl_line(password, "password")
        self._password = password
        self._cookie_path = cookie_path
        self._sock: Optional[socket.socket] = None
        self._buf = bytearray()

    @property
    def is_connected(self) -> bool:
        return self._sock is not None

    def connect(self) -> None:
        if self._sock is not None:
            return
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            sock.settimeout(self.timeout)
            self._sock = sock
            self._buf.clear()
        except OSError as exc:
            raise TorControlError(f"Failed to connect to Tor ControlPort {self.host}:{self.port}: {exc}") from exc

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        self._buf.clear()
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def __enter__(self) -> "TorControlClient":
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _readline(self) -> str:
        assert self._sock is not None
        while True:
            nl = self._buf.find(b"\n")
            if nl != -1:
                raw_line = bytes(self._buf[: nl + 1])
                del self._buf[: nl + 1]
                return raw_line.rstrip(b"\r\n").decode("utf-8", errors="replace")
            if len(self._buf) > _MAX_CONTROL_REPLY_BYTES:
                raise TorControlError("Tor ControlPort response exceeded maximum size")
            try:
                chunk = self._sock.recv(4096)
            except OSError as exc:
                raise TorControlError(f"Tor ControlPort read failed: {exc}") from exc
            if not chunk:
                raise TorControlError("Tor ControlPort closed connection unexpectedly")
            self._buf.extend(chunk)

    def _send_command(self, command: str) -> List[str]:
        clean_cmd = _reject_ctrl_line(command, "command").strip()
        if not clean_cmd:
            raise ValueError("ControlPort command must be non-empty")
        if self._sock is None:
            self.connect()
        assert self._sock is not None
        try:
            self._sock.sendall((clean_cmd + "\r\n").encode("utf-8"))
        except OSError as exc:
            raise TorControlError(f"Tor ControlPort write failed: {exc}") from exc

        lines: List[str] = []
        in_data_block = False
        total_bytes = 0
        while True:
            line = self._readline()
            total_bytes += len(line)
            if len(lines) >= _MAX_CONTROL_REPLY_LINES or total_bytes > _MAX_CONTROL_REPLY_BYTES:
                raise TorControlError("Tor ControlPort reply exceeded safety limit")
            lines.append(line)
            if in_data_block:
                if line == ".":
                    in_data_block = False
                continue
            if len(line) >= 4 and line[:3].isdigit():
                sep = line[3]
                if sep == " ":
                    break
                if sep == "+":
                    in_data_block = True
                    continue
                if sep == "-":
                    continue
            # Single malformed line fallback
            break
        return lines

    @staticmethod
    def _ensure_ok(lines: Sequence[str], action: str) -> None:
        if not lines or not lines[-1].startswith("250 "):
            detail = lines[-1] if lines else "<empty reply>"
            raise TorControlError(f"Tor ControlPort {action} failed: {detail}")

    def authenticate(
        self,
        password: Optional[str] = None,
        cookie_path: Optional[str] = None,
    ) -> bool:
        cpath = cookie_path if cookie_path is not None else self._cookie_path
        pwd = password if password is not None else self._password

        if cpath:
            try:
                with open(cpath, "rb") as fh:
                    cookie_bytes = fh.read(33)
            except OSError as exc:
                raise TorControlError(f"Failed to read Tor control cookie: {exc}") from exc
            cmd = format_control_auth_command(cookie_bytes).rstrip("\r\n")
        elif pwd is not None:
            _reject_ctrl_line(pwd, "password")
            escaped = pwd.replace("\\", "\\\\").replace('"', '\\"')
            cmd = f'AUTHENTICATE "{escaped}"'
        else:
            cmd = "AUTHENTICATE"

        lines = self._send_command(cmd)
        self._ensure_ok(lines, "AUTHENTICATE")
        return True

    def signal_newnym(self) -> bool:
        lines = self._send_command("SIGNAL NEWNYM")
        self._ensure_ok(lines, "SIGNAL NEWNYM")
        return True

    def get_bootstrap_status(self) -> Dict[str, Any]:
        lines = self._send_command("GETINFO status/bootstrap-phase")
        self._ensure_ok(lines, "GETINFO status/bootstrap-phase")
        for line in lines:
            if "BOOTSTRAP" in line or "status/bootstrap-phase=" in line:
                return parse_bootstrap_phase(line)
        return parse_bootstrap_phase("")

    def get_circuit_status(self) -> List[Dict[str, Any]]:
        lines = self._send_command("GETINFO circuit-status")
        self._ensure_ok(lines, "GETINFO circuit-status")
        return parse_circuit_status(lines)


# ---------------------------------------------------------------------------
# v10 (#72 & #73) Pluggable Transport Presets & Tor Lifecycle Manager
# ---------------------------------------------------------------------------

_STRICT_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_KNOWN_PT_TRANSPORTS = frozenset({"obfs4", "snowflake", "meek_lite", "webtunnel"})
_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

OBFS4_PRESET: Dict[str, Any] = {
    "id": "obfs4",
    "transport": "obfs4",
    "binary_names": ("obfs4proxy", "lyrebird"),
    "default_args": (),
    "description": "obfs4 pluggable transport (requires user-supplied bridge lines from bridges.torproject.org).",
}

SNOWFLAKE_PRESET: Dict[str, Any] = {
    "id": "snowflake",
    "transport": "snowflake",
    "binary_names": ("snowflake-client",),
    "default_args": (
        "-url",
        "https://snowflake-broker.torproject.net/",
        "-front",
        "cdn.sstatic.net",
        "-ice",
        "stun:stun.l.google.com:19302",
    ),
    "description": "Snowflake WebRTC pluggable transport preset for censored networks.",
}

BRIDGE_PRESETS: Dict[str, Dict[str, Any]] = {
    "obfs4": OBFS4_PRESET,
    "snowflake": SNOWFLAKE_PRESET,
}


def parse_bootstrap_line(line: str) -> Dict[str, Any]:
    """Alias/wrapper parsing a Tor ``Bootstrapped ...`` log or ControlPort status line."""
    return parse_bootstrap_phase(line)


def _reject_strict_ctrl(value: str, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    if _STRICT_CTRL_RE.search(value):
        raise ValueError(f"Control characters or newlines rejected in {label}")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} must be non-empty")
    return cleaned


def _is_link_or_reparse_path(path: Path) -> bool:
    try:
        if path.is_symlink() or os.path.islink(path):
            return True
    except OSError:
        return True
    is_junction_fn = getattr(os.path, "isjunction", None)
    if callable(is_junction_fn):
        try:
            if is_junction_fn(path):
                return True
        except OSError:
            return True
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    if getattr(st, "st_file_attributes", 0) & _REPARSE_ATTR:
        return True
    if getattr(st, "st_reparse_tag", 0):
        return True
    return False


def format_bridge_torrc_lines(
    bridges: Sequence[str],
    transport_bin_map: Optional[Mapping[str, str]] = None,
) -> List[str]:
    """Format hardened ``ClientTransportPlugin``, ``UseBridges 1``, and ``Bridge`` torrc lines.

    Strictly rejects newlines and all ASCII control characters in bridge lines and binary paths.
    """
    if not bridges:
        return []

    clean_bridges: List[str] = []
    used_transports: List[str] = []
    seen_transports: set[str] = set()
    for raw_br in bridges:
        br = _reject_strict_ctrl(raw_br, "bridge")
        clean_bridges.append(br)
        first = br.split()[0].lower()
        if first in _KNOWN_PT_TRANSPORTS and first not in seen_transports:
            seen_transports.add(first)
            used_transports.append(first)

    plugin_lines: List[str] = []
    if transport_bin_map is not None:
        norm_map: Dict[str, str] = {}
        for k, v in transport_bin_map.items():
            tk = _reject_strict_ctrl(str(k), "transport name").lower()
            tb = _reject_strict_ctrl(str(v), f"transport binary for {tk}")
            norm_map[tk] = tb
        for transport in used_transports:
            if transport not in norm_map:
                raise ValueError(f"Missing transport plugin binary for {transport!r}")
            quoted_bin = _quote_torrc_path(norm_map[transport])
            preset = BRIDGE_PRESETS.get(transport)
            extra_args = " ".join(preset["default_args"]) if preset and preset.get("default_args") else ""
            suffix = f" {extra_args}" if extra_args else ""
            plugin_lines.append(f"ClientTransportPlugin {transport} exec {quoted_bin}{suffix}")

    lines: List[str] = []
    lines.extend(plugin_lines)
    lines.append("UseBridges 1")
    for br in clean_bridges:
        lines.append(f"Bridge {br}")
    return lines


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        windll_factory = getattr(ctypes, "WinDLL", None)
        if windll_factory is None:
            return False
        kernel32 = windll_factory("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_uint32(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return int(exit_code.value) == 259  # STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _terminate_pid(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return False


class TorLifecycleManager:
    """Manages a verified local Tor daemon under ``<profile>/tor/`` with clean lifecycle control."""

    def __init__(
        self,
        profile_dir: Union[str, os.PathLike[str]],
        tor_binary: Optional[Union[str, os.PathLike[str]]] = None,
        *,
        expected_sha256: Optional[str] = None,
        socks_port: int = 9050,
        control_port: int = 9051,
        popen_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        raw_profile = os.fspath(profile_dir)
        if not isinstance(raw_profile, str) or not raw_profile.strip() or "\x00" in raw_profile:
            raise ValueError("profile_dir must be a non-empty path")
        self.profile_dir = Path(os.path.abspath(raw_profile))
        if _is_link_or_reparse_path(self.profile_dir):
            raise ValueError(f"Refusing symlink or reparse point profile_dir: {self.profile_dir}")
        self.tor_dir = self.profile_dir / "tor"
        self.data_dir = self.tor_dir / "data"
        self.torrc_path = self.tor_dir / "torrc"
        self.pid_path = self.tor_dir / "tor.pid"
        self.log_path = self.tor_dir / "tor.log"
        self.tor_binary = Path(os.path.abspath(os.fspath(tor_binary))) if tor_binary is not None else None
        self.expected_sha256 = expected_sha256
        self.socks_port = _validate_port(socks_port, "socks_port", allow_zero=False)
        self.control_port = _validate_port(control_port, "control_port", allow_zero=False)
        self._popen_factory = popen_factory or subprocess.Popen
        self._proc: Any = None
        self._last_bootstrap: Dict[str, Any] = {"progress": 0, "tag": "", "summary": "", "done": False}

    parse_bootstrap_line = staticmethod(parse_bootstrap_line)

    def _ensure_layout(self) -> None:
        for p in (self.profile_dir, self.tor_dir, self.data_dir):
            if _is_link_or_reparse_path(p):
                raise ValueError(f"Refusing symlink or reparse point in Tor directory: {p}")
            p.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(str(p), 0o700)
            except OSError:
                pass

    def verify_binary(
        self,
        binary_path: Optional[Union[str, os.PathLike[str]]] = None,
        expected_sha256: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Verify Tor binary SHA-256 using constant-time ``hmac.compare_digest``."""
        target_raw = binary_path if binary_path is not None else self.tor_binary
        if target_raw is None:
            raise ValueError("tor_binary path is required for verification")
        target = Path(os.path.abspath(os.fspath(target_raw)))
        if _is_link_or_reparse_path(target):
            raise ValueError(f"Refusing symlink or reparse point tor binary: {target}")
        if not target.is_file():
            raise FileNotFoundError(f"Tor binary not found: {target}")

        exp_raw = str(expected_sha256 if expected_sha256 is not None else (self.expected_sha256 or "")).strip().lower()
        if exp_raw.startswith("sha256:"):
            exp_raw = exp_raw[7:].strip()
        if not _HEX64_RE.match(exp_raw):
            raise ValueError("expected_sha256 must be a 64-char hexadecimal SHA-256 digest")

        digest = hashlib.sha256()
        with target.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                digest.update(chunk)
        actual = digest.hexdigest()
        valid = hmac.compare_digest(actual.encode("ascii"), exp_raw.encode("ascii"))
        return {
            "valid": valid,
            "path": str(target),
            "sha256": actual,
            "expected_sha256": exp_raw,
        }

    def generate_torrc(
        self,
        *,
        bridges: Optional[Sequence[str]] = None,
        transport_bin_map: Optional[Mapping[str, str]] = None,
        transport_plugins: Optional[Sequence[str]] = None,
    ) -> str:
        plugins: List[str] = list(transport_plugins or ())
        if bridges and transport_bin_map is not None:
            bridge_lines = format_bridge_torrc_lines(bridges, transport_bin_map)
            for line in bridge_lines:
                if line.startswith("ClientTransportPlugin "):
                    plugins.append(line[len("ClientTransportPlugin ") :])
        return generate_torrc(
            str(self.data_dir),
            self.socks_port,
            self.control_port,
            bridges=bridges,
            transport_plugins=plugins,
        )

    def _atomic_write_text(self, target: Path, text: str) -> None:
        if _is_link_or_reparse_path(target):
            raise ValueError(f"Refusing symlink or reparse point: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
        try:
            try:
                os.chmod(tmp_name, 0o600)
            except OSError:
                pass
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
                fh.flush()
            if _is_link_or_reparse_path(target):
                raise ValueError(f"Refusing symlink target on replace: {target}")
            os.replace(tmp_name, str(target))
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def cleanup_orphan_pid(self) -> Dict[str, Any]:
        """Clean up a stale ``tor.pid`` file and terminate its orphan process if still alive."""
        if _is_link_or_reparse_path(self.pid_path):
            raise ValueError(f"Refusing symlink or reparse point pid file: {self.pid_path}")
        if not self.pid_path.is_file():
            return {"found": False, "pid": None, "terminated": False}
        pid: Optional[int] = None
        terminated = False
        try:
            raw = self.pid_path.read_text(encoding="utf-8", errors="replace").strip()
            if raw.isdigit():
                pid = int(raw)
                if pid > 0 and pid != os.getpid() and _pid_is_alive(pid):
                    terminated = _terminate_pid(pid)
        finally:
            try:
                os.unlink(str(self.pid_path))
            except OSError:
                pass
        return {"found": True, "pid": pid, "terminated": terminated}

    def start(
        self,
        *,
        bridges: Optional[Sequence[str]] = None,
        transport_bin_map: Optional[Mapping[str, str]] = None,
        transport_plugins: Optional[Sequence[str]] = None,
        require_sha256: bool = True,
    ) -> Dict[str, Any]:
        self._ensure_layout()
        if self._proc is not None and self._proc.poll() is None:
            return self.status()

        if require_sha256 or self.expected_sha256 is not None:
            check = self.verify_binary()
            if not check["valid"]:
                raise ValueError("Tor binary SHA-256 verification failed")
        elif self.tor_binary is None or not self.tor_binary.is_file():
            raise FileNotFoundError(f"Tor binary not found: {self.tor_binary}")

        self.cleanup_orphan_pid()
        torrc_text = self.generate_torrc(
            bridges=bridges,
            transport_bin_map=transport_bin_map,
            transport_plugins=transport_plugins,
        )
        self._atomic_write_text(self.torrc_path, torrc_text)

        cmd = [str(self.tor_binary), "-f", str(self.torrc_path)]
        proc = self._popen_factory(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self._proc = proc
        pid = getattr(proc, "pid", None)
        if isinstance(pid, int) and pid > 0:
            self._atomic_write_text(self.pid_path, f"{pid}\n")

        self._last_bootstrap = {"progress": 0, "tag": "starting", "summary": "Starting Tor", "done": False}
        return self.status()

    def stop(self, timeout: float = 5.0) -> bool:
        proc = self._proc
        self._proc = None
        stopped = False
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=max(0.1, float(timeout)))
                    except Exception:
                        proc.kill()
                        try:
                            proc.wait(timeout=2.0)
                        except Exception:
                            pass
                stopped = True
            except Exception:
                stopped = False
        if self.pid_path.exists() and not _is_link_or_reparse_path(self.pid_path):
            try:
                os.unlink(str(self.pid_path))
                stopped = True
            except OSError:
                pass
        return stopped

    def status(self) -> Dict[str, Any]:
        running = self._proc is not None and self._proc.poll() is None
        pid = getattr(self._proc, "pid", None) if running else None
        return {
            "running": running,
            "pid": pid,
            "tor_dir": str(self.tor_dir),
            "data_dir": str(self.data_dir),
            "torrc_path": str(self.torrc_path),
            "pid_path": str(self.pid_path),
            "socks_port": self.socks_port,
            "control_port": self.control_port,
            "bootstrap": dict(self._last_bootstrap),
        }
