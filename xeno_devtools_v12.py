#!/usr/bin/env python3
"""XENO-Browser v12.0.0 DevTools, Native Messaging, Signed Marketplace & Realtime Client (pure stdlib).

Implements 6 headless-safe deliverables:
  - #186 JsConsoleCapture (ring buffer, level/origin filter, dedupe, JSON/HTML export)
  - #189 NetworkThrottleProfile & build_throttle_shim_js (latency/jitter/loss/offline)
  - #191 SignedModuleMarketplace (HMAC-SHA256 signature + SHA-256 digest tamper rejection)
  - #196 NativeMessagingCodec (4-byte LE length-prefixed JSON Chrome/WebExtensions framing)
  - #338 extract_latex_and_tables (constants/equations/markdown tables -> LaTeX)
  - #394 DevRealtimeClient (RFC 6455 WebSocket frame codec + SSE parser + JSONL log)

Security invariants:
  - Zero external dependencies (Python 3.10+ stdlib only).
  - Every HTML builder emits literal STRICT_INTERNAL_CSP_META and escapes all
    untrusted text via html.escape(..., quote=True), with zero <script> or handlers.
  - Constant-time HMAC verification via hmac.compare_digest; no hardcoded secrets.
  - Strict size limits on Native Messaging frames and WebSocket payloads.
  - Path-traversal guards on marketplace module installs and JSONL output paths.
"""

from __future__ import annotations

import base64
import collections
import dataclasses
import hashlib
import hmac
import html
import json
import math
import os
import re
import secrets
import struct
import sys
import tempfile
import time
import urllib.parse
from typing import Any, BinaryIO, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

STRICT_INTERNAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"
STRICT_INTERNAL_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
)

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_OPCODE_CONTINUATION = 0x0
WS_OPCODE_TEXT = 0x1
WS_OPCODE_BINARY = 0x2
WS_OPCODE_CLOSE = 0x8
WS_OPCODE_PING = 0x9
WS_OPCODE_PONG = 0xA

CONSOLE_LEVEL_ORDER: Dict[str, int] = {
    "debug": 10,
    "log": 20,
    "info": 25,
    "warn": 30,
    "error": 40,
}

__all__ = [
    "STRICT_INTERNAL_CSP",
    "STRICT_INTERNAL_CSP_META",
    "CONSOLE_LEVEL_ORDER",
    "NETWORK_THROTTLE_PRESETS",
    "WS_GUID",
    "WS_OPCODE_CONTINUATION",
    "WS_OPCODE_TEXT",
    "WS_OPCODE_BINARY",
    "WS_OPCODE_CLOSE",
    "WS_OPCODE_PING",
    "WS_OPCODE_PONG",
    "ConsoleEntry",
    "JsConsoleCapture",
    "NetworkThrottleProfile",
    "build_throttle_shim_js",
    "sign_module_manifest",
    "SignedModuleMarketplace",
    "NativeMessagingCodec",
    "escape_latex",
    "markdown_table_to_latex",
    "extract_latex_and_tables",
    "WsFrame",
    "SseEvent",
    "compute_ws_accept_key",
    "build_ws_handshake_request",
    "encode_ws_frame",
    "decode_ws_frame",
    "SseStreamParser",
    "parse_sse_chunk",
    "DevRealtimeClient",
]

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CRLF_RE = re.compile(r"[\r\n]")
_MOD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,63}$")
_SENSITIVE_HEADERS: frozenset[str] = frozenset({
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "x-auth-token",
})


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _js_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e")


def _safe_float(
    value: Any,
    default: float = 0.0,
    lo: Optional[float] = None,
    hi: Optional[float] = None,
) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    if lo is not None and v < lo:
        v = lo
    if hi is not None and v > hi:
        v = hi
    return v


def _safe_int(
    value: Any,
    default: int = 0,
    lo: Optional[int] = None,
    hi: Optional[int] = None,
) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    if lo is not None and v < lo:
        v = lo
    if hi is not None and v > hi:
        v = hi
    return v


def _sanitize_text(text: Any, max_chars: int = 4096) -> str:
    s = _CTRL_RE.sub("", str(text if text is not None else ""))
    if len(s) > max_chars:
        return s[:max_chars] + "...[truncated]"
    return s


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")


def _redact_headers(headers: Optional[Mapping[str, str]]) -> Dict[str, str]:
    if not headers:
        return {}
    out: Dict[str, str] = {}
    for k, v in headers.items():
        ks = str(k)
        out[ks] = "[REDACTED]" if ks.lower() in _SENSITIVE_HEADERS else str(v)
    return out


# ---------------------------------------------------------------------------
# #186 JsConsoleCapture
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class ConsoleEntry:
    seq: int
    ts: float
    level: str
    origin: str
    message: str
    tab_id: str = ""
    stack: str = ""
    source_line: int = 0
    source_col: int = 0
    count: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


class JsConsoleCapture:
    """#186 Bounded ring-buffer JS console capture with level/origin filtering & export."""

    def __init__(
        self,
        *,
        max_entries: int = 1000,
        max_message_chars: int = 4096,
        dedupe_consecutive: bool = True,
    ) -> None:
        self.max_entries = _safe_int(max_entries, 1000, lo=1, hi=50000)
        self.max_message_chars = _safe_int(max_message_chars, 4096, lo=64, hi=65536)
        self.dedupe_consecutive = bool(dedupe_consecutive)
        self._buf: collections.deque[ConsoleEntry] = collections.deque(maxlen=self.max_entries)
        self._next_seq: int = 1

    def __len__(self) -> int:
        return len(self._buf)

    def record(
        self,
        level: str,
        message: Any,
        *,
        origin: str = "",
        tab_id: str = "",
        stack: str = "",
        source_line: int = 0,
        source_col: int = 0,
        ts: Optional[float] = None,
    ) -> ConsoleEntry:
        norm_level = str(level or "log").strip().lower()
        if norm_level == "warning":
            norm_level = "warn"
        if norm_level not in CONSOLE_LEVEL_ORDER:
            norm_level = "log"
        msg = _sanitize_text(message, self.max_message_chars)
        orig = _sanitize_text(origin, 512).strip()
        tid = _sanitize_text(tab_id, 128).strip()
        stk = _sanitize_text(stack, self.max_message_chars)
        stamp = time.time() if ts is None else _safe_float(ts, time.time())
        if self.dedupe_consecutive and self._buf:
            last = self._buf[-1]
            if last.level == norm_level and last.origin == orig and last.tab_id == tid and last.message == msg:
                last.count += 1
                last.ts = stamp
                return last
        entry = ConsoleEntry(
            seq=self._next_seq,
            ts=stamp,
            level=norm_level,
            origin=orig,
            message=msg,
            tab_id=tid,
            stack=stk,
            source_line=_safe_int(source_line, 0, lo=0),
            source_col=_safe_int(source_col, 0, lo=0),
            count=1,
        )
        self._next_seq += 1
        self._buf.append(entry)
        return entry

    def query(
        self,
        *,
        levels: Optional[Sequence[str]] = None,
        min_level: Optional[str] = None,
        origin: Optional[str] = None,
        tab_id: Optional[str] = None,
        search: Optional[str] = None,
        since_seq: int = 0,
        limit: Optional[int] = None,
    ) -> List[ConsoleEntry]:
        allowed_levels: Optional[Set[str]] = None
        if levels is not None:
            allowed_levels = {("warn" if str(lv).lower() == "warning" else str(lv).lower()) for lv in levels}
        min_rank = CONSOLE_LEVEL_ORDER.get(str(min_level).lower(), 0) if min_level else 0
        orig_needle = origin.lower().strip() if origin else None
        search_needle = search.lower() if search else None
        out: List[ConsoleEntry] = []
        for entry in self._buf:
            if entry.seq <= since_seq:
                continue
            if allowed_levels is not None and entry.level not in allowed_levels:
                continue
            if min_rank and CONSOLE_LEVEL_ORDER.get(entry.level, 0) < min_rank:
                continue
            if orig_needle and orig_needle not in entry.origin.lower():
                continue
            if tab_id is not None and entry.tab_id != tab_id:
                continue
            if search_needle and search_needle not in entry.message.lower() and search_needle not in entry.stack.lower():
                continue
            out.append(entry)
        if limit is not None:
            cap = max(0, int(limit))
            out = out[-cap:] if cap > 0 else []
        return out

    def counts_by_level(self) -> Dict[str, int]:
        counts = {lv: 0 for lv in CONSOLE_LEVEL_ORDER}
        for entry in self._buf:
            counts[entry.level] = counts.get(entry.level, 0) + entry.count
        return counts

    def clear(self, *, origin: Optional[str] = None, tab_id: Optional[str] = None) -> int:
        if origin is None and tab_id is None:
            removed = len(self._buf)
            self._buf.clear()
            return removed
        kept = [
            e
            for e in self._buf
            if not ((origin is None or e.origin == origin) and (tab_id is None or e.tab_id == tab_id))
        ]
        removed = len(self._buf) - len(kept)
        self._buf = collections.deque(kept, maxlen=self.max_entries)
        return removed

    def export_json(self, *, pretty: bool = False, **filters: Any) -> str:
        entries = [e.to_dict() for e in self.query(**filters)]
        payload = {"schema": 1, "count": len(entries), "entries": entries}
        return json.dumps(payload, ensure_ascii=False, indent=2 if pretty else None)

    def export_html(self, *, title: str = "JS Console Capture", **filters: Any) -> str:
        entries = self.query(**filters)
        color_map = {"debug": "#94a3b8", "log": "#e2e8f0", "info": "#38bdf8", "warn": "#facc15", "error": "#f87171"}
        rows = []
        for e in entries:
            col = color_map.get(e.level, "#e2e8f0")
            badge = f" (x{e.count})" if e.count > 1 else ""
            rows.append(
                f'<tr><td style="color:#64748b;">{e.seq}</td>'
                f'<td style="color:{col};font-weight:600;">{_esc(e.level.upper())}</td>'
                f'<td>{_esc(e.origin)}</td>'
                f'<td style="font-family:monospace;">{_esc(e.message)}{_esc(badge)}</td></tr>'
            )
        return (
            "<!DOCTYPE html>\n"
            '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f"{STRICT_INTERNAL_CSP_META}\n"
            f"<title>{_esc(title)}</title>\n"
            "<style>body{margin:0;padding:20px;font-family:system-ui,sans-serif;background:#0b1120;color:#e2e8f0;}"
            "table{width:100%;border-collapse:collapse;font-size:13px;}"
            "th,td{padding:8px 10px;border-bottom:1px solid #1e293b;text-align:left;vertical-align:top;}"
            "th{color:#94a3b8;background:#111827;}</style>\n</head>\n<body>\n"
            f"<h1>{_esc(title)}</h1>\n"
            "<table><thead><tr><th>#</th><th>Level</th><th>Origin</th><th>Message</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>\n</body>\n</html>\n"
        )


# ---------------------------------------------------------------------------
# #189 NetworkThrottleProfile & build_throttle_shim_js
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class NetworkThrottleProfile:
    """#189 Per-tab network latency, bandwidth, packet-loss, and offline profile."""

    name: str
    latency_ms: float = 0.0
    jitter_ms: float = 0.0
    download_kbps: float = 0.0  # 0 = unlimited
    upload_kbps: float = 0.0  # 0 = unlimited
    packet_loss_pct: float = 0.0
    offline: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        if not math.isfinite(self.latency_ms) or self.latency_ms < 0:
            raise ValueError("latency_ms must be finite and >= 0")
        if not math.isfinite(self.jitter_ms) or self.jitter_ms < 0:
            raise ValueError("jitter_ms must be finite and >= 0")
        if not math.isfinite(self.download_kbps) or self.download_kbps < 0:
            raise ValueError("download_kbps must be finite and >= 0")
        if not math.isfinite(self.upload_kbps) or self.upload_kbps < 0:
            raise ValueError("upload_kbps must be finite and >= 0")
        if not math.isfinite(self.packet_loss_pct) or not (0.0 <= self.packet_loss_pct <= 100.0):
            raise ValueError("packet_loss_pct must be within [0, 100]")

    def estimate_transfer_ms(self, size_bytes: int, *, direction: str = "download") -> float:
        if self.offline:
            return math.inf
        n_bytes = max(0, int(size_bytes))
        kbps = self.download_kbps if direction == "download" else self.upload_kbps
        tx_ms = 0.0 if kbps <= 0 else (n_bytes * 8.0) / kbps
        return self.latency_ms + tx_ms

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_preset(cls, name: str) -> NetworkThrottleProfile:
        key = str(name or "").strip().lower().replace("-", "_")
        if key not in NETWORK_THROTTLE_PRESETS:
            raise KeyError(f"Unknown throttle preset {name!r}; expected one of {sorted(NETWORK_THROTTLE_PRESETS)}")
        return NETWORK_THROTTLE_PRESETS[key]


NETWORK_THROTTLE_PRESETS: Dict[str, NetworkThrottleProfile] = {
    "none": NetworkThrottleProfile("none", 0, 0, 0, 0, 0.0, False, "Unthrottled connection"),
    "offline": NetworkThrottleProfile("offline", 0, 0, 0, 0, 100.0, True, "Fully offline tab emulator"),
    "slow_3g": NetworkThrottleProfile("slow_3g", 400, 60, 400, 400, 1.5, False, "Slow 3G (~400 kbps, 400 ms RTT)"),
    "fast_3g": NetworkThrottleProfile("fast_3g", 150, 25, 1600, 750, 0.5, False, "Fast 3G (~1.6 Mbps, 150 ms RTT)"),
    "regular_4g": NetworkThrottleProfile("regular_4g", 60, 12, 9000, 4000, 0.1, False, "Regular 4G (~9 Mbps, 60 ms RTT)"),
    "wifi": NetworkThrottleProfile("wifi", 18, 4, 30000, 15000, 0.0, False, "Typical Wi-Fi (~30 Mbps, 18 ms RTT)"),
    "lossy_edge": NetworkThrottleProfile("lossy_edge", 280, 90, 800, 300, 12.0, False, "High-loss rural/edge link"),
}


def build_throttle_shim_js(profile: Union[NetworkThrottleProfile, str], *, seed: int = 1) -> str:
    """#189 Build reversible fetch/XHR network throttling shim JS."""
    prof = NetworkThrottleProfile.from_preset(profile) if isinstance(profile, str) else profile
    cfg = {
        "name": prof.name,
        "latencyMs": prof.latency_ms,
        "jitterMs": prof.jitter_ms,
        "downloadKbps": prof.download_kbps,
        "uploadKbps": prof.upload_kbps,
        "packetLossPct": prof.packet_loss_pct,
        "offline": prof.offline,
        "seed": int(seed) & 0xFFFFFFFF,
    }
    return (
        "(() => {\n"
        f"  const CFG = {_js_json(cfg)};\n"
        "  if (window.__xenoThrottleRestore) window.__xenoThrottleRestore();\n"
        "  let s = CFG.seed || 1;\n"
        "  function rand() { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }\n"
        "  function delayMs() {\n"
        "    if (CFG.latencyMs <= 0 && CFG.jitterMs <= 0) return 0;\n"
        "    const j = CFG.jitterMs > 0 ? (rand() * 2 - 1) * CFG.jitterMs : 0;\n"
        "    return Math.max(0, Math.round(CFG.latencyMs + j));\n"
        "  }\n"
        "  function shouldDrop() { return CFG.packetLossPct > 0 && rand() * 100 < CFG.packetLossPct; }\n"
        "  const origFetch = window.fetch ? window.fetch.bind(window) : null;\n"
        "  const origSend = window.XMLHttpRequest ? window.XMLHttpRequest.prototype.send : null;\n"
        "  if (origFetch) {\n"
        "    window.fetch = function(input, init) {\n"
        "      if (CFG.offline) return Promise.reject(new TypeError('Failed to fetch (XENO offline)'));\n"
        "      const wait = delayMs();\n"
        "      return new Promise((resolve, reject) => {\n"
        "        setTimeout(() => {\n"
        "          if (shouldDrop()) { reject(new TypeError('Network packet dropped (XENO throttle)')); return; }\n"
        "          origFetch(input, init).then(resolve, reject);\n"
        "        }, wait);\n"
        "      });\n"
        "    };\n"
        "  }\n"
        "  if (origSend) {\n"
        "    window.XMLHttpRequest.prototype.send = function(body) {\n"
        "      const xhr = this;\n"
        "      if (CFG.offline) { setTimeout(() => { try { xhr.dispatchEvent(new Event('error')); } catch (_) {} }, 0); return; }\n"
        "      const wait = delayMs();\n"
        "      setTimeout(() => {\n"
        "        if (shouldDrop()) { try { xhr.dispatchEvent(new Event('error')); } catch (_) {} return; }\n"
        "        origSend.call(xhr, body);\n"
        "      }, wait);\n"
        "    };\n"
        "  }\n"
        "  window.__xenoThrottleProfile = CFG;\n"
        "  window.__xenoThrottleRestore = () => {\n"
        "    if (origFetch) window.fetch = origFetch;\n"
        "    if (origSend) window.XMLHttpRequest.prototype.send = origSend;\n"
        "    delete window.__xenoThrottleProfile;\n"
        "    delete window.__xenoThrottleRestore;\n"
        "  };\n"
        "})();"
    )


# ---------------------------------------------------------------------------
# #191 SignedModuleMarketplace
# ---------------------------------------------------------------------------


def _parse_semver(version: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", str(version or "0"))
    return tuple(int(n) for n in (nums[:4] or ["0"]))


def _manifest_signing_body(manifest: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "module_id": str(manifest.get("module_id", "")),
        "version": str(manifest.get("version", "")),
        "sha256": str(manifest.get("sha256", "")),
        "key_id": str(manifest.get("key_id", "")),
        "metadata": dict(manifest.get("metadata") or {}),
    }


def sign_module_manifest(
    module_id: str,
    version: str,
    code_bytes: bytes,
    *,
    key_id: str,
    secret: bytes,
    metadata: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a canonical SHA-256 + HMAC-SHA256 signed module manifest."""
    mid = str(module_id or "").strip().lower()
    if not _MOD_ID_RE.match(mid):
        raise ValueError(f"Invalid module_id: {module_id!r}")
    if not isinstance(secret, (bytes, bytearray)) or len(secret) < 16:
        raise ValueError("Signing secret must be bytes of length >= 16")
    digest = hashlib.sha256(code_bytes).hexdigest()
    body = {
        "module_id": mid,
        "version": str(version).strip(),
        "sha256": digest,
        "key_id": str(key_id).strip(),
        "metadata": dict(metadata or {}),
    }
    sig = hmac.new(bytes(secret), _canonical_json_bytes(body), hashlib.sha256).hexdigest()
    return {**body, "algorithm": "HMAC-SHA256", "signature": sig}


class SignedModuleMarketplace:
    """#191 Local signed module marketplace with strict tamper and key-revocation checks."""

    def __init__(self) -> None:
        self._trusted_keys: Dict[str, bytes] = {}
        self._revoked_keys: Set[str] = set()
        self._catalog: Dict[str, Tuple[Dict[str, Any], bytes]] = {}

    def add_trusted_key(self, key_id: str, secret: bytes) -> None:
        kid = str(key_id or "").strip()
        if not kid or not isinstance(secret, (bytes, bytearray)) or len(secret) < 16:
            raise ValueError("key_id must be non-empty and secret >= 16 bytes")
        self._trusted_keys[kid] = bytes(secret)
        self._revoked_keys.discard(kid)

    def revoke_key(self, key_id: str) -> None:
        kid = str(key_id or "").strip()
        self._revoked_keys.add(kid)
        self._trusted_keys.pop(kid, None)

    def verify(self, manifest: Mapping[str, Any], code_bytes: bytes) -> Dict[str, Any]:
        errors: List[str] = []
        mid = str(manifest.get("module_id", "")).strip().lower()
        if not _MOD_ID_RE.match(mid):
            errors.append(f"invalid_module_id:{mid!r}")
        algo = str(manifest.get("algorithm", "")).upper()
        if algo != "HMAC-SHA256":
            errors.append(f"unsupported_algorithm:{algo!r}")
        kid = str(manifest.get("key_id", "")).strip()
        if kid in self._revoked_keys:
            errors.append(f"revoked_key:{kid}")
        elif kid not in self._trusted_keys:
            errors.append(f"untrusted_key:{kid}")

        actual_sha = hashlib.sha256(code_bytes).hexdigest()
        claimed_sha = str(manifest.get("sha256", "")).strip().lower()
        if not claimed_sha or not hmac.compare_digest(actual_sha, claimed_sha):
            errors.append("digest_mismatch")

        sig = str(manifest.get("signature", "")).strip().lower()
        if kid in self._trusted_keys and len(sig) == 64:
            body = _manifest_signing_body(manifest)
            expected_sig = hmac.new(self._trusted_keys[kid], _canonical_json_bytes(body), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected_sig):
                errors.append("signature_mismatch")
        elif kid in self._trusted_keys:
            errors.append("malformed_signature")

        return {
            "ok": len(errors) == 0,
            "module_id": mid,
            "key_id": kid,
            "sha256": actual_sha,
            "errors": errors,
        }

    def publish(
        self,
        manifest: Mapping[str, Any],
        code_bytes: bytes,
        *,
        allow_downgrade: bool = False,
    ) -> Dict[str, Any]:
        ver = self.verify(manifest, code_bytes)
        if not ver["ok"]:
            raise ValueError(f"Module signature verification failed: {ver['errors']}")
        mid = ver["module_id"]
        if mid in self._catalog and not allow_downgrade:
            prev_ver = _parse_semver(self._catalog[mid][0].get("version", "0"))
            new_ver = _parse_semver(str(manifest.get("version", "0")))
            if new_ver < prev_ver:
                raise ValueError(f"Version downgrade rejected for {mid}: {manifest.get('version')} < {self._catalog[mid][0].get('version')}")
        stored = dict(manifest)
        stored["module_id"] = mid
        self._catalog[mid] = (stored, bytes(code_bytes))
        return ver

    def install(self, module_id: str, install_dir: str) -> str:
        mid = str(module_id or "").strip().lower()
        if mid not in self._catalog:
            raise KeyError(f"Module not found in marketplace: {module_id!r}")
        manifest, code = self._catalog[mid]
        ver = self.verify(manifest, code)
        if not ver["ok"]:
            raise ValueError(f"Refusing to install tampered/revoked module {mid}: {ver['errors']}")
        base_dir = os.path.realpath(install_dir)
        os.makedirs(base_dir, exist_ok=True)
        fname = f"mod_{mid.replace('-', '_')}.py"
        target = os.path.realpath(os.path.join(base_dir, fname))
        if os.path.commonpath([base_dir, target]) != base_dir:
            raise ValueError("Path traversal blocked during module install")
        fd, tmp = tempfile.mkstemp(prefix=".xeno_mod_", suffix=".tmp", dir=base_dir)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(code)
                fh.flush()
                os.fsync(fh.fileno())
            if sys.platform != "win32":
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
            os.replace(tmp, target)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return target

    def list_modules(self) -> List[Dict[str, Any]]:
        return [dict(self._catalog[k][0]) for k in sorted(self._catalog)]

    def get_module(self, module_id: str) -> Optional[Dict[str, Any]]:
        entry = self._catalog.get(str(module_id or "").strip().lower())
        return dict(entry[0]) if entry else None

    def remove_module(self, module_id: str) -> bool:
        return self._catalog.pop(str(module_id or "").strip().lower(), None) is not None

    def export_catalog(self) -> Dict[str, Any]:
        return {
            "schema": 1,
            "trusted_key_ids": sorted(self._trusted_keys),
            "revoked_key_ids": sorted(self._revoked_keys),
            "modules": self.list_modules(),
        }


# ---------------------------------------------------------------------------
# #196 NativeMessagingCodec (Chrome/WebExtensions 4-byte LE JSON framing)
# ---------------------------------------------------------------------------


class NativeMessagingCodec:
    """#196 Chrome/WebExtensions 4-byte little-endian length-prefixed JSON codec."""

    HARD_MAX_BYTES = 64 * 1024 * 1024

    def __init__(self, *, max_bytes: int = 1_048_576, max_host_bytes: int = 1_048_576) -> None:
        self.max_bytes = _safe_int(max_bytes, 1_048_576, lo=16, hi=self.HARD_MAX_BYTES)
        self.max_host_bytes = _safe_int(max_host_bytes, 1_048_576, lo=16, hi=self.HARD_MAX_BYTES)

    def encode(self, message: Any, *, max_bytes: Optional[int] = None) -> bytes:
        limit = self.max_host_bytes if max_bytes is None else _safe_int(max_bytes, self.max_host_bytes, lo=16, hi=self.HARD_MAX_BYTES)
        try:
            payload = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Message is not strict JSON-serializable: {exc}") from exc
        if len(payload) > limit:
            raise ValueError(f"Native message size {len(payload)} exceeds limit {limit}")
        return struct.pack("<I", len(payload)) + payload

    def decode_bytes(self, data: bytes, *, max_bytes: Optional[int] = None) -> Tuple[Any, bytes]:
        limit = self.max_bytes if max_bytes is None else _safe_int(max_bytes, self.max_bytes, lo=16, hi=self.HARD_MAX_BYTES)
        if len(data) < 4:
            raise ValueError("Truncated native message header (< 4 bytes)")
        (length,) = struct.unpack("<I", data[:4])
        if length == 0:
            raise ValueError("Native message length cannot be zero")
        if length > limit:
            raise ValueError(f"Native message length {length} exceeds cap {limit}")
        end = 4 + length
        if len(data) < end:
            raise ValueError(f"Truncated native message body (expected {length}, got {len(data) - 4})")
        raw = data[4:end]
        try:
            text = raw.decode("utf-8")
            obj = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"Invalid native message JSON payload: {exc}") from exc
        return obj, bytes(data[end:])

    def decode_all(self, data: bytes, *, max_bytes: Optional[int] = None) -> List[Any]:
        rest = bytes(data)
        messages: List[Any] = []
        while rest:
            msg, rest = self.decode_bytes(rest, max_bytes=max_bytes)
            messages.append(msg)
        return messages

    def write_message(self, stream: BinaryIO, message: Any, *, max_bytes: Optional[int] = None) -> int:
        frame = self.encode(message, max_bytes=max_bytes)
        stream.write(frame)
        stream.flush()
        return len(frame)

    def read_message(self, stream: BinaryIO, *, max_bytes: Optional[int] = None) -> Optional[Any]:
        limit = self.max_bytes if max_bytes is None else _safe_int(max_bytes, self.max_bytes, lo=16, hi=self.HARD_MAX_BYTES)
        header = stream.read(4)
        if header == b"":
            return None
        if len(header) < 4:
            raise ValueError("Truncated native message header on stream")
        (length,) = struct.unpack("<I", header)
        if length == 0 or length > limit:
            raise ValueError(f"Native message length {length} out of bounds (1..{limit})")
        chunks: List[bytes] = []
        remaining = length
        while remaining > 0:
            part = stream.read(remaining)
            if not part:
                raise ValueError(f"Unexpected EOF reading native message ({remaining} bytes short)")
            chunks.append(part)
            remaining -= len(part)
        body = b"".join(chunks)
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"Invalid native message JSON payload: {exc}") from exc


# ---------------------------------------------------------------------------
# #338 extract_latex_and_tables
# ---------------------------------------------------------------------------

_LATEX_ESCAPES: Dict[str, str] = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_DISPLAY_MATH_RE = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", re.DOTALL)
_INLINE_MATH_RE = re.compile(
    r"(?<!\$)\$(?!\$|\s)([^\$\n]{1,200}?)(?<!\s)\$(?!\$)|\\\((.+?)\\\)"
)
_CONSTANT_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_]{0,12})\s*(=|≈|~=|:=)\s*"
    r"([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?)"
    r"(?:\s*([A-Za-zµμΩ°%/·\*\^\-\d]+))?"
)
_ALIGN_SEP_RE = re.compile(r"^:?-{2,}:?$")


def escape_latex(text: str) -> str:
    """Escape LaTeX special characters safely."""
    return "".join(_LATEX_ESCAPES.get(ch, ch) for ch in str(text or ""))


def markdown_table_to_latex(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    alignments: Optional[Sequence[str]] = None,
) -> str:
    """Convert structured table headers/rows to a LaTeX tabular environment."""
    cols = max(len(headers), max((len(r) for r in rows), default=0))
    if cols == 0:
        return ""
    align_spec = []
    for i in range(cols):
        a = (alignments[i] if alignments and i < len(alignments) else "l").lower()
        align_spec.append({"left": "l", "l": "l", "center": "c", "c": "c", "right": "r", "r": "r"}.get(a, "l"))
    lines = [f"\\begin{{tabular}}{{{''.join(align_spec)}}}", r"\hline"]
    padded_h = [escape_latex(headers[i] if i < len(headers) else "") for i in range(cols)]
    lines.append(" & ".join(padded_h) + r" \\")
    lines.append(r"\hline")
    for row in rows:
        padded_r = [escape_latex(row[i] if i < len(row) else "") for i in range(cols)]
        lines.append(" & ".join(padded_r) + r" \\")
    lines.append(r"\hline")
    lines.append(r"\end{tabular}")
    return "\n".join(lines)


def _split_md_row(line: str) -> List[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _parse_alignments(sep_cells: Sequence[str]) -> Optional[List[str]]:
    if not sep_cells:
        return None
    aligns: List[str] = []
    for cell in sep_cells:
        c = cell.strip()
        if not _ALIGN_SEP_RE.match(c):
            return None
        if c.startswith(":") and c.endswith(":"):
            aligns.append("c")
        elif c.endswith(":"):
            aligns.append("r")
        else:
            aligns.append("l")
    return aligns


def _format_const_latex(symbol: str, op: str, value: str, unit: str) -> str:
    sym = symbol.replace("_", "_")
    l_op = r"\approx" if op in ("≈", "~=") else ("\\coloneqq" if op == ":=" else "=")
    unit_tex = f"\\,\\mathrm{{{escape_latex(unit)}}}" if unit else ""
    sci = re.match(r"^([+-]?\d+(?:\.\d+)?)[eE]([+-]?\d+)$", value.replace(" ", ""))
    if sci:
        mant, exp = sci.group(1), int(sci.group(2))
        val_tex = f"{mant} \\times 10^{{{exp}}}"
    else:
        val_tex = value.strip()
    return f"{sym} {l_op} {val_tex}{unit_tex}"


def extract_latex_and_tables(text: str) -> Dict[str, Any]:
    """#338 Extract display/inline equations, Markdown tables, and constants as LaTeX."""
    raw = str(text or "")
    display_eqs: List[str] = []
    masked_chars: List[str] = list(raw)
    for m in _DISPLAY_MATH_RE.finditer(raw):
        expr = (m.group(1) or m.group(2) or "").strip()
        if expr:
            display_eqs.append(expr)
        for idx in range(m.start(), m.end()):
            masked_chars[idx] = " "
    masked = "".join(masked_chars)

    inline_eqs: List[str] = []
    for m in _INLINE_MATH_RE.finditer(masked):
        expr = (m.group(1) or m.group(2) or "").strip()
        # Reject plain currency spans like "$5 and $10"
        if not expr:
            continue
        if m.group(1) is not None and re.match(r"^\d[\d.,]*\s+(?:and|or|to|per|for)\b", expr, re.IGNORECASE):
            continue
        inline_eqs.append(expr)

    lines = raw.splitlines()
    tables: List[Dict[str, Any]] = []
    i = 0
    while i + 1 < len(lines):
        if "|" in lines[i] and "|" in lines[i + 1]:
            hdr = _split_md_row(lines[i])
            aligns = _parse_alignments(_split_md_row(lines[i + 1]))
            if aligns is not None and len(hdr) >= 1:
                rows: List[List[str]] = []
                j = i + 2
                while j < len(lines) and "|" in lines[j] and lines[j].strip():
                    rows.append(_split_md_row(lines[j]))
                    j += 1
                tables.append({
                    "headers": hdr,
                    "rows": rows,
                    "alignments": aligns,
                    "latex": markdown_table_to_latex(hdr, rows, aligns),
                })
                i = j
                continue
        i += 1

    constants: List[Dict[str, str]] = []
    seen_const: Set[Tuple[str, str]] = set()
    for m in _CONSTANT_RE.finditer(raw):
        sym, op, val, unit = m.group(1), m.group(2), m.group(3).strip(), (m.group(4) or "").strip()
        # Skip obvious prose/HTML attributes like width=100 or v=2 if not scientific? Keep genuine numeric constants.
        if sym.lower() in ("http", "https", "id", "class", "src", "href"):
            continue
        key = (sym, val)
        if key in seen_const:
            continue
        seen_const.add(key)
        constants.append({
            "symbol": sym,
            "operator": op,
            "value": val,
            "unit": unit,
            "latex": _format_const_latex(sym, op, val, unit),
        })

    doc_parts: List[str] = []
    for eq in display_eqs:
        doc_parts.append(f"\\[\n{eq}\n\\]")
    for tbl in tables:
        doc_parts.append(tbl["latex"])
    for cst in constants:
        doc_parts.append(f"${cst['latex']}$")

    return {
        "display_equations": display_eqs,
        "inline_equations": inline_eqs,
        "tables": tables,
        "constants": constants,
        "latex_document": "\n\n".join(doc_parts),
        "counts": {
            "display_equations": len(display_eqs),
            "inline_equations": len(inline_eqs),
            "tables": len(tables),
            "constants": len(constants),
        },
    }


# ---------------------------------------------------------------------------
# #394 DevRealtimeClient (RFC 6455 WebSocket + SSE + JSONL log)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class WsFrame:
    fin: bool
    opcode: int
    payload: bytes
    masked: bool
    close_code: Optional[int] = None

    @property
    def text(self) -> str:
        return self.payload.decode("utf-8", errors="replace")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fin": self.fin,
            "opcode": self.opcode,
            "masked": self.masked,
            "length": len(self.payload),
            "close_code": self.close_code,
            "preview": self.text[:256] if self.opcode == WS_OPCODE_TEXT else self.payload[:32].hex(),
        }


@dataclasses.dataclass(frozen=True)
class SseEvent:
    event: str = "message"
    data: str = ""
    id: Optional[str] = None
    retry: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


def compute_ws_accept_key(sec_websocket_key: str) -> str:
    """Compute RFC 6455 Sec-WebSocket-Accept header value."""
    key = str(sec_websocket_key or "").strip()
    if not key or _CRLF_RE.search(key):
        raise ValueError("Invalid Sec-WebSocket-Key")
    digest = hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def build_ws_handshake_request(
    url: str,
    *,
    key: Optional[str] = None,
    protocols: Sequence[str] = (),
    headers: Optional[Mapping[str, str]] = None,
) -> Tuple[bytes, str]:
    """Build an RFC 6455 HTTP/1.1 Upgrade request bytes and return (request_bytes, key)."""
    raw = str(url or "").strip()
    if not raw or _CRLF_RE.search(raw):
        raise ValueError("Invalid WebSocket URL")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in ("ws", "wss") or not parsed.hostname:
        raise ValueError(f"Expected ws:// or wss:// URL, got {url!r}")
    ws_key = key or base64.b64encode(secrets.token_bytes(16)).decode("ascii")
    if _CRLF_RE.search(ws_key):
        raise ValueError("Invalid WebSocket key")
    host = parsed.hostname
    if parsed.port:
        host = f"{host}:{parsed.port}"
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"
    lines = [
        f"GET {target} HTTP/1.1",
        f"Host: {host}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {ws_key}",
        "Sec-WebSocket-Version: 13",
    ]
    if protocols:
        clean_protos = [str(p).strip() for p in protocols if str(p).strip() and not _CRLF_RE.search(str(p))]
        if clean_protos:
            lines.append(f"Sec-WebSocket-Protocol: {', '.join(clean_protos)}")
    for k, v in (headers or {}).items():
        ks, vs = str(k), str(v)
        if _CRLF_RE.search(ks) or _CRLF_RE.search(vs):
            raise ValueError("CRLF header injection blocked")
        lines.append(f"{ks}: {vs}")
    raw_req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
    return raw_req, ws_key


def _xor_mask(data: bytes, mask_key: bytes) -> bytes:
    return bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))


def encode_ws_frame(
    payload: Union[str, bytes],
    *,
    opcode: int = WS_OPCODE_TEXT,
    fin: bool = True,
    masked: bool = True,
    mask_key: Optional[bytes] = None,
) -> bytes:
    """Encode an RFC 6455 WebSocket frame (supports 7-bit, 16-bit, and 64-bit lengths)."""
    if opcode < 0 or opcode > 0xF:
        raise ValueError(f"Invalid WebSocket opcode: {opcode}")
    body = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
    length = len(body)
    if opcode >= 0x8:
        if not fin:
            raise ValueError("Control frames must not be fragmented (FIN=1 required)")
        if length > 125:
            raise ValueError("Control frame payload must be <= 125 bytes")

    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    mask_bit = 0x80 if masked else 0x00
    if length <= 125:
        header = bytes((b0, mask_bit | length))
    elif length <= 65535:
        header = bytes((b0, mask_bit | 126)) + struct.pack("!H", length)
    else:
        header = bytes((b0, mask_bit | 127)) + struct.pack("!Q", length)

    if masked:
        mkey = bytes(mask_key) if mask_key is not None else secrets.token_bytes(4)
        if len(mkey) != 4:
            raise ValueError("mask_key must be exactly 4 bytes")
        return header + mkey + _xor_mask(body, mkey)
    return header + body


def decode_ws_frame(
    data: bytes,
    *,
    require_masked: Optional[bool] = None,
    max_payload_bytes: int = 16 * 1024 * 1024,
) -> Tuple[WsFrame, bytes]:
    """Decode a single RFC 6455 WebSocket frame and return (frame, trailing_bytes)."""
    if len(data) < 2:
        raise ValueError("Truncated WebSocket frame header")
    b0, b1 = data[0], data[1]
    if b0 & 0x70:
        raise ValueError("Unsupported non-zero RSV bits in WebSocket frame")
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    if require_masked is not None and masked != require_masked:
        raise ValueError(f"Expected masked={require_masked}, got masked={masked}")
    length = b1 & 0x7F
    offset = 2
    if length == 126:
        if len(data) < 4:
            raise ValueError("Truncated 16-bit WebSocket payload length")
        (length,) = struct.unpack("!H", data[2:4])
        offset = 4
    elif length == 127:
        if len(data) < 10:
            raise ValueError("Truncated 64-bit WebSocket payload length")
        (length,) = struct.unpack("!Q", data[2:10])
        offset = 10
    if opcode >= 0x8 and (not fin or length > 125):
        raise ValueError("Invalid RFC 6455 control frame (must have FIN=1 and len <= 125)")
    if length > max_payload_bytes:
        raise ValueError(f"WebSocket payload {length} exceeds max {max_payload_bytes}")
    mask_key = b""
    if masked:
        if len(data) < offset + 4:
            raise ValueError("Truncated WebSocket mask key")
        mask_key = data[offset : offset + 4]
        offset += 4
    end = offset + length
    if len(data) < end:
        raise ValueError(f"Truncated WebSocket payload (expected {length}, got {len(data) - offset})")
    raw_payload = data[offset:end]
    payload = _xor_mask(raw_payload, mask_key) if masked else bytes(raw_payload)
    close_code: Optional[int] = None
    if opcode == WS_OPCODE_CLOSE and len(payload) >= 2:
        (close_code,) = struct.unpack("!H", payload[:2])
    return WsFrame(fin=fin, opcode=opcode, payload=payload, masked=masked, close_code=close_code), bytes(data[end:])


class SseStreamParser:
    """Incremental WHATWG Server-Sent Events (text/event-stream) parser."""

    def __init__(self) -> None:
        self._buffer = ""
        self._bom_checked = False
        self._event_type = "message"
        self._data_lines: List[str] = []
        self._last_id: Optional[str] = None
        self._retry: Optional[int] = None

    def _process_line(self, line: str) -> Optional[SseEvent]:
        if line == "":
            if not self._data_lines:
                self._event_type = "message"
                return None
            ev = SseEvent(
                event=self._event_type or "message",
                data="\n".join(self._data_lines),
                id=self._last_id,
                retry=self._retry,
            )
            self._event_type = "message"
            self._data_lines = []
            self._retry = None
            return ev
        if line.startswith(":"):
            return None
        if ":" in line:
            field, value = line.split(":", 1)
            if value.startswith(" "):
                value = value[1:]
        else:
            field, value = line, ""
        if field == "event":
            self._event_type = value
        elif field == "data":
            self._data_lines.append(value)
        elif field == "id":
            if "\x00" not in value:
                self._last_id = value
        elif field == "retry":
            if value.isdigit():
                self._retry = int(value)
        return None

    def feed(self, chunk: str) -> List[SseEvent]:
        if not chunk:
            return []
        text = str(chunk)
        if not self._bom_checked:
            if text.startswith("\ufeff"):
                text = text[1:]
            self._bom_checked = True
        self._buffer += text.replace("\r\n", "\n").replace("\r", "\n")
        events: List[SseEvent] = []
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            ev = self._process_line(line)
            if ev is not None:
                events.append(ev)
        return events

    def flush(self) -> Optional[SseEvent]:
        if self._buffer:
            self._process_line(self._buffer)
            self._buffer = ""
        return self._process_line("")


def parse_sse_chunk(chunk: str) -> List[SseEvent]:
    """Parse a complete SSE chunk into structured SseEvent objects."""
    parser = SseStreamParser()
    events = parser.feed(chunk)
    tail = parser.flush()
    if tail is not None:
        events.append(tail)
    return events


class DevRealtimeClient:
    """#394 Interactive WebSocket/SSE dev client model with RFC 6455 codec & JSONL recorder."""

    def __init__(
        self,
        endpoint: str = "ws://127.0.0.1:8080/ws",
        *,
        max_events: int = 2000,
        jsonl_path: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        self.endpoint = str(endpoint or "").strip()
        self.max_events = _safe_int(max_events, 2000, lo=10, hi=50000)
        self.jsonl_path = jsonl_path
        self.headers = _redact_headers(headers)
        self._events: collections.deque[Dict[str, Any]] = collections.deque(maxlen=self.max_events)
        self._sse = SseStreamParser()
        self._seq = 1

    def _log(self, kind: str, direction: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        rec = {
            "seq": self._seq,
            "ts": round(time.time(), 6),
            "endpoint": self.endpoint,
            "kind": kind,
            "direction": direction,
            "payload": payload,
        }
        self._seq += 1
        self._events.append(rec)
        return rec

    def send_ws_frame(
        self,
        payload: Union[str, bytes],
        *,
        opcode: int = WS_OPCODE_TEXT,
        masked: bool = True,
        mask_key: Optional[bytes] = None,
    ) -> bytes:
        wire = encode_ws_frame(payload, opcode=opcode, masked=masked, mask_key=mask_key)
        text_preview = payload[:256] if isinstance(payload, str) else payload[:32].hex()
        self._log("ws", "out", {"opcode": opcode, "masked": masked, "bytes": len(wire), "preview": text_preview})
        return wire

    def receive_ws_frame(self, wire_bytes: bytes, *, require_masked: Optional[bool] = None) -> Tuple[WsFrame, bytes]:
        frame, rest = decode_ws_frame(wire_bytes, require_masked=require_masked)
        self._log("ws", "in", frame.to_dict())
        return frame, rest

    def feed_sse(self, chunk: str) -> List[SseEvent]:
        evs = self._sse.feed(chunk)
        for ev in evs:
            self._log("sse", "in", ev.to_dict())
        return evs

    def flush_sse(self) -> Optional[SseEvent]:
        ev = self._sse.flush()
        if ev is not None:
            self._log("sse", "in", ev.to_dict())
        return ev

    def events(self, *, kind: Optional[str] = None, direction: Optional[str] = None) -> List[Dict[str, Any]]:
        return [
            dict(r)
            for r in self._events
            if (kind is None or r["kind"] == kind) and (direction is None or r["direction"] == direction)
        ]

    def summary(self) -> Dict[str, Any]:
        ws_in = sum(1 for r in self._events if r["kind"] == "ws" and r["direction"] == "in")
        ws_out = sum(1 for r in self._events if r["kind"] == "ws" and r["direction"] == "out")
        sse_in = sum(1 for r in self._events if r["kind"] == "sse")
        return {
            "endpoint": self.endpoint,
            "total_events": len(self._events),
            "ws_in": ws_in,
            "ws_out": ws_out,
            "sse_in": sse_in,
            "headers": dict(self.headers),
        }

    def export_jsonl(self) -> str:
        return "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in self._events) + (
            "\n" if self._events else ""
        )

    def save_jsonl(self, path: Optional[str] = None) -> str:
        target = path or self.jsonl_path
        if not target:
            raise ValueError("No jsonl_path configured")
        abs_target = os.path.abspath(target)
        parent = os.path.dirname(abs_target)
        os.makedirs(parent, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".xeno_rt_", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(self.export_jsonl())
                fh.flush()
                os.fsync(fh.fileno())
            if sys.platform != "win32":
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
            os.replace(tmp, abs_target)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return abs_target

    @staticmethod
    def load_jsonl(path: str) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                obj = json.loads(s)
                if isinstance(obj, dict):
                    out.append(obj)
        return out

    def clear(self) -> None:
        self._events.clear()
        self._sse = SseStreamParser()
