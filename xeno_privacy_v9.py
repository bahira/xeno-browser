#!/usr/bin/env python3
"""XENO-Browser v9.0.0 Privacy, Security & Runtime Helpers (pure stdlib).

Provides:
  - #69  validate_storage_origin, build_storage_inspect_js, build_storage_purge_js
  - #71  inspect_tls_certificate
  - #265 build_fingerprint_guard_js
  - #273 build_cookie_auto_reject_js
  - #277 BurnOnCloseRegistry
  - #278 sha256_file_stream, generate_integrity_manifest, verify_integrity_manifest
  - #285 get_process_gui_resources
"""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import socket
import ssl
import stat
import sys
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Set, Tuple, Union

ALLOWED_STORAGE_SCHEMES = frozenset({"http", "https"})
ALLOWED_TLS_SCHEMES = frozenset({"https", "wss", "tls"})
MAX_ORIGIN_LEN = 2048
MAX_HOST_LEN = 512
MAX_TLS_TIMEOUT = 30.0
MIN_TLS_TIMEOUT = 0.1
MAX_BURN_WIPE_BYTES = 16 * 1024 * 1024
MAX_MANIFEST_FILES = 10000
MAX_STORAGE_LIST_ITEMS = 200

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SAFE_PREFIX_RE = re.compile(r"^[A-Za-z0-9._-]{0,64}$")

_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_GR_GDIOBJECTS = 0
_GR_USEROBJECTS = 1
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# Strictly negative/reject keywords only (EN/FR/DE/ES). Never include positive verbs.
COOKIE_REJECT_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "en": (
        "reject all",
        "reject",
        "decline all",
        "decline",
        "refuse all",
        "refuse",
        "deny all",
        "deny",
        "only necessary",
        "necessary only",
        "essential only",
        "only essential",
        "use necessary cookies only",
        "continue without",
    ),
    "fr": (
        "tout refuser",
        "refuser tout",
        "refuser",
        "rejeter tout",
        "rejeter",
        "continuer sans",
        "uniquement les essentiels",
        "seulement les essentiels",
        "necessaires uniquement",
        "nécessaires uniquement",
    ),
    "de": (
        "alle ablehnen",
        "ablehnen",
        "nur notwendige",
        "nur erforderliche",
        "nur essentielle",
        "ohne einwilligung",
    ),
    "es": (
        "rechazar todo",
        "rechazar todas",
        "rechazar",
        "solo necesarias",
        "sólo necesarias",
        "solo esenciales",
        "continuar sin",
    ),
}

__all__ = [
    "ALLOWED_STORAGE_SCHEMES",
    "COOKIE_REJECT_KEYWORDS",
    "VALID_REFERRER_POLICIES",
    "BounceTrackingDetector",
    "BurnOnCloseRegistry",
    "build_cookie_auto_reject_js",
    "build_fingerprint_guard_js",
    "build_referrer_policy_js",
    "build_storage_inspect_js",
    "build_storage_purge_js",
    "build_webrtc_device_mask_js",
    "enforce_referrer_header",
    "generate_integrity_manifest",
    "get_process_gui_resources",
    "inspect_tls_certificate",
    "sha256_file_stream",
    "validate_storage_origin",
    "verify_integrity_manifest",
]


def _format_host_for_url(host: str) -> str:
    try:
        ip = ipaddress.ip_address(host)
        if isinstance(ip, ipaddress.IPv6Address):
            return f"[{host}]"
    except ValueError:
        pass
    return host


def validate_storage_origin(origin: str) -> str:
    """Validate and canonicalize an HTTP/HTTPS origin (``scheme://host[:port]``).

    Rejects control chars, whitespace, userinfo, non-HTTP(S) schemes, wildcards,
    paths containing queries/fragments, and invalid ports.
    """
    if not isinstance(origin, str):
        raise ValueError("Origin must be a string")
    if _CTRL_RE.search(origin):
        raise ValueError("Origin contains invalid control characters")
    raw = origin.strip()
    if not raw or len(raw) > MAX_ORIGIN_LEN:
        raise ValueError("Origin is empty or exceeds maximum length")
    if any(ch.isspace() for ch in raw):
        raise ValueError("Origin contains invalid whitespace characters")
    if "*" in raw:
        raise ValueError("Wildcard origin is not allowed")

    parsed = urllib.parse.urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_STORAGE_SCHEMES:
        raise ValueError(f"Unsupported origin scheme: {scheme!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Origin must not contain userinfo")
    if parsed.query or parsed.fragment or parsed.params:
        raise ValueError("Origin must not contain params, query, or fragment")
    if parsed.path not in ("", "/"):
        raise ValueError("Origin must not contain a path component")

    host = (parsed.hostname or "").rstrip(".").lower()
    if not host or len(host) > MAX_HOST_LEN:
        raise ValueError("Origin is missing a valid hostname")
    if any(ch in host for ch in ("/", "\\", "@", ";", ",", "?", "#")):
        raise ValueError("Origin hostname contains forbidden characters")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid port in origin") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f"Port out of range: {port}")

    host_fmt = _format_host_for_url(host)
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        return f"{scheme}://{host_fmt}"
    return f"{scheme}://{host_fmt}:{port}"


def build_storage_inspect_js(origin: Optional[str] = None) -> str:
    """Build a safe JS snippet that inspects site storage metadata without leaking cookie values."""
    expected_json = json.dumps(validate_storage_origin(origin)) if origin is not None else "null"
    max_items = int(MAX_STORAGE_LIST_ITEMS)
    return (
        "(async () => {\n"
        f"  const expected = {expected_json};\n"
        "  const curOrigin = String((window.location && window.location.origin) || '');\n"
        "  if (expected !== null && curOrigin !== expected) {\n"
        "    return { ok: false, reason: 'origin_mismatch', origin: curOrigin, expected };\n"
        "  }\n"
        f"  const cap = {max_items};\n"
        "  const measureStorage = (store) => {\n"
        "    const keys = [];\n"
        "    let bytes = 0;\n"
        "    let count = 0;\n"
        "    try {\n"
        "      count = store.length || 0;\n"
        "      for (let i = 0; i < count; i += 1) {\n"
        "        const k = String(store.key(i) || '');\n"
        "        const v = String(store.getItem(k) || '');\n"
        "        bytes += (k.length + v.length) * 2;\n"
        "        if (keys.length < cap) keys.push(k);\n"
        "      }\n"
        "    } catch (_err) { return { count: 0, bytes: 0, keys: [], blocked: true }; }\n"
        "    return { count, bytes, keys, blocked: false };\n"
        "  };\n"
        "  const local = measureStorage(window.localStorage);\n"
        "  const session = measureStorage(window.sessionStorage);\n"
        "  const cookieNames = [];\n"
        "  let cookieCount = 0;\n"
        "  try {\n"
        "    const raw = String(document.cookie || '').trim();\n"
        "    if (raw) {\n"
        "      const parts = raw.split(';');\n"
        "      for (const part of parts) {\n"
        "        const name = part.split('=', 1)[0].trim();\n"
        "        if (name) {\n"
        "          cookieCount += 1;\n"
        "          if (cookieNames.length < cap) cookieNames.push(name);\n"
        "        }\n"
        "      }\n"
        "    }\n"
        "  } catch (_err) {}\n"
        "  let indexeddbSupported = false;\n"
        "  const indexeddbDatabases = [];\n"
        "  try {\n"
        "    if (window.indexedDB && typeof window.indexedDB.databases === 'function') {\n"
        "      indexeddbSupported = true;\n"
        "      const dbs = await window.indexedDB.databases();\n"
        "      for (const db of (dbs || [])) {\n"
        "        if (db && db.name && indexeddbDatabases.length < cap) indexeddbDatabases.push(String(db.name));\n"
        "      }\n"
        "    }\n"
        "  } catch (_err) {}\n"
        "  let cachesSupported = false;\n"
        "  const cacheNames = [];\n"
        "  try {\n"
        "    if (window.caches && typeof window.caches.keys === 'function') {\n"
        "      cachesSupported = true;\n"
        "      const names = await window.caches.keys();\n"
        "      for (const n of (names || [])) {\n"
        "        if (cacheNames.length < cap) cacheNames.push(String(n));\n"
        "      }\n"
        "    }\n"
        "  } catch (_err) {}\n"
        "  return {\n"
        "    ok: true,\n"
        "    origin: curOrigin,\n"
        "    local_storage_count: local.count,\n"
        "    local_storage_bytes: local.bytes,\n"
        "    local_storage_keys: local.keys,\n"
        "    session_storage_count: session.count,\n"
        "    session_storage_bytes: session.bytes,\n"
        "    session_storage_keys: session.keys,\n"
        "    cookie_count: cookieCount,\n"
        "    cookie_names: cookieNames,\n"
        "    indexeddb_supported: indexeddbSupported,\n"
        "    indexeddb_databases: indexeddbDatabases,\n"
        "    caches_supported: cachesSupported,\n"
        "    cache_names: cacheNames\n"
        "  };\n"
        "})()"
    )


def build_storage_purge_js(
    origin: str,
    include_indexeddb: bool = True,
    include_caches: bool = True,
) -> str:
    """Build a safe JS snippet that purges site storage strictly for the matching ``origin``."""
    canon = validate_storage_origin(origin)
    expected_json = json.dumps(canon)
    inc_idb = "true" if include_indexeddb else "false"
    inc_caches = "true" if include_caches else "false"
    return (
        "(async () => {\n"
        f"  const expected = {expected_json};\n"
        "  const curOrigin = String((window.location && window.location.origin) || '');\n"
        "  if (curOrigin !== expected) {\n"
        "    return { ok: false, reason: 'origin_mismatch', origin: curOrigin, expected };\n"
        "  }\n"
        "  const cleared = { localStorage: false, sessionStorage: false, cookies: 0, indexedDB: 0, caches: 0 };\n"
        "  const errors = [];\n"
        "  try { window.localStorage.clear(); cleared.localStorage = true; } catch (e) { errors.push('localStorage'); }\n"
        "  try { window.sessionStorage.clear(); cleared.sessionStorage = true; } catch (e) { errors.push('sessionStorage'); }\n"
        "  try {\n"
        "    const raw = String(document.cookie || '').trim();\n"
        "    if (raw) {\n"
        "      const parts = raw.split(';');\n"
        "      const host = String((window.location && window.location.hostname) || '');\n"
        "      for (const part of parts) {\n"
        "        const name = part.split('=', 1)[0].trim();\n"
        "        if (!name) continue;\n"
        "        document.cookie = `${name}=; Max-Age=0; path=/`;\n"
        "        if (host) document.cookie = `${name}=; Max-Age=0; path=/; domain=${host}`;\n"
        "        cleared.cookies += 1;\n"
        "      }\n"
        "    }\n"
        "  } catch (_e) { errors.push('cookies'); }\n"
        f"  if ({inc_idb} && window.indexedDB && typeof window.indexedDB.databases === 'function') {{\n"
        "    try {\n"
        "      const dbs = await window.indexedDB.databases();\n"
        "      for (const db of (dbs || [])) {\n"
        "        if (!db || !db.name) continue;\n"
        "        await new Promise((resolve) => {\n"
        "          try {\n"
        "            const req = window.indexedDB.deleteDatabase(db.name);\n"
        "            req.onsuccess = () => { cleared.indexedDB += 1; resolve(true); };\n"
        "            req.onerror = () => { errors.push('indexedDB'); resolve(false); };\n"
        "            req.onblocked = () => { errors.push('indexedDB_blocked'); resolve(false); };\n"
        "          } catch (_err) { errors.push('indexedDB'); resolve(false); }\n"
        "        });\n"
        "      }\n"
        "    } catch (_e) { errors.push('indexedDB'); }\n"
        "  }\n"
        f"  if ({inc_caches} && window.caches && typeof window.caches.keys === 'function') {{\n"
        "    try {\n"
        "      const names = await window.caches.keys();\n"
        "      for (const n of (names || [])) {\n"
        "        const removed = await window.caches.delete(n);\n"
        "        if (removed) cleared.caches += 1;\n"
        "      }\n"
        "    } catch (_e) { errors.push('caches'); }\n"
        "  }\n"
        "  return { ok: errors.length === 0, origin: curOrigin, cleared, errors };\n"
        "})()"
    )


def _rdn_to_dict(rdn: Any) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not rdn:
        return out
    for group in rdn:
        if not isinstance(group, tuple):
            continue
        for pair in group:
            if isinstance(pair, tuple) and len(pair) == 2:
                k, v = str(pair[0]), str(pair[1])
                if k in out:
                    out[k] = f"{out[k]}, {v}"
                else:
                    out[k] = v
    return out


def _empty_tls_result(host: str, port: int, error: str) -> Dict[str, Any]:
    return {
        "host": host,
        "port": port,
        "subject": {},
        "issuer": {},
        "san": [],
        "not_before": None,
        "not_after": None,
        "days_remaining": None,
        "protocol": None,
        "cipher": None,
        "expired": None,
        "self_signed_hint": None,
        "error": error,
    }


def _parse_tls_target(url_or_host: str, default_port: int) -> Tuple[str, int]:
    if not isinstance(url_or_host, str):
        raise ValueError("Target must be a string")
    if _CTRL_RE.search(url_or_host):
        raise ValueError("TLS target contains invalid control characters")
    raw = url_or_host.strip()
    if not raw or len(raw) > MAX_ORIGIN_LEN:
        raise ValueError("Empty or oversized TLS target")
    if any(ch.isspace() for ch in raw):
        raise ValueError("TLS target contains invalid whitespace characters")
    if not isinstance(default_port, int) or isinstance(default_port, bool) or not (1 <= default_port <= 65535):
        raise ValueError(f"Invalid port: {default_port!r}")

    if "://" in raw:
        parsed = urllib.parse.urlparse(raw)
        scheme = (parsed.scheme or "").lower()
        if scheme not in ALLOWED_TLS_SCHEMES:
            raise ValueError(f"Non-TLS scheme rejected: {scheme!r}")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("Userinfo rejected in TLS target")
        host = (parsed.hostname or "").rstrip(".")
        try:
            port = parsed.port if parsed.port is not None else default_port
        except ValueError as exc:
            raise ValueError("Invalid port in TLS URL") from exc
    else:
        parsed = urllib.parse.urlparse(f"https://{raw}")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("Userinfo rejected in TLS target")
        host = (parsed.hostname or "").rstrip(".")
        try:
            port = parsed.port if parsed.port is not None else default_port
        except ValueError as exc:
            raise ValueError("Invalid port in TLS host") from exc

    if not host or len(host) > MAX_HOST_LEN:
        raise ValueError("Invalid or missing hostname")
    if any(ch in host for ch in (";", "&", "|", "`", "$", "/", "\\", "@", "?", "#")):
        raise ValueError("Hostname contains forbidden characters")
    if not (1 <= port <= 65535):
        raise ValueError(f"Port out of range: {port}")
    return host, port


def inspect_tls_certificate(
    url_or_host: str,
    port: int = 443,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Inspect a remote server's TLS certificate using Python stdlib ``ssl`` + ``socket``.

    Never executes external commands. Returns a structured dict with ``error`` set
    on invalid input, network failure, or TLS verification failure.
    """
    try:
        host, target_port = _parse_tls_target(url_or_host, port)
    except ValueError as exc:
        return _empty_tls_result("", port if isinstance(port, int) else 0, str(exc))

    try:
        timeout_val = float(timeout)
    except (TypeError, ValueError):
        return _empty_tls_result(host, target_port, "Invalid timeout value")
    if not math.isfinite(timeout_val) or timeout_val < MIN_TLS_TIMEOUT or timeout_val > MAX_TLS_TIMEOUT:
        return _empty_tls_result(
            host,
            target_port,
            f"Timeout must be between {MIN_TLS_TIMEOUT}s and {MAX_TLS_TIMEOUT}s",
        )

    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        with socket.create_connection((host, target_port), timeout=timeout_val) as raw_sock:
            with ctx.wrap_socket(raw_sock, server_hostname=host) as tls_sock:
                cert = tls_sock.getpeercert() or {}
                protocol = tls_sock.version()
                cipher_tuple = tls_sock.cipher()
                cipher_name = str(cipher_tuple[0]) if cipher_tuple else None
    except (OSError, ssl.SSLError, TimeoutError, ValueError) as exc:
        return _empty_tls_result(host, target_port, f"{type(exc).__name__}: {exc}")

    subject = _rdn_to_dict(cert.get("subject"))
    issuer = _rdn_to_dict(cert.get("issuer"))

    san_seen: Set[str] = set()
    san_list: List[str] = []
    for entry in cert.get("subjectAltName", ()) or ():
        if isinstance(entry, tuple) and len(entry) == 2:
            kind, value = str(entry[0]), str(entry[1])
            if kind in ("DNS", "IP Address", "URI") and value not in san_seen:
                san_seen.add(value)
                san_list.append(value)

    now = datetime.now(timezone.utc)
    not_before_iso: Optional[str] = None
    not_after_iso: Optional[str] = None
    days_remaining: Optional[int] = None
    expired: Optional[bool] = None

    raw_nb = cert.get("notBefore")
    if isinstance(raw_nb, str) and raw_nb:
        try:
            nb_ts = ssl.cert_time_to_seconds(raw_nb)
            not_before_iso = datetime.fromtimestamp(nb_ts, tz=timezone.utc).isoformat()
        except ValueError:
            not_before_iso = raw_nb

    raw_na = cert.get("notAfter")
    if isinstance(raw_na, str) and raw_na:
        try:
            na_ts = ssl.cert_time_to_seconds(raw_na)
            na_dt = datetime.fromtimestamp(na_ts, tz=timezone.utc)
            not_after_iso = na_dt.isoformat()
            delta_s = (na_dt - now).total_seconds()
            days_remaining = int(math.floor(delta_s / 86400.0))
            expired = na_dt <= now
        except ValueError:
            not_after_iso = raw_na

    self_signed_hint = bool(subject) and subject == issuer

    return {
        "host": host,
        "port": target_port,
        "subject": subject,
        "issuer": issuer,
        "san": san_list,
        "not_before": not_before_iso,
        "not_after": not_after_iso,
        "days_remaining": days_remaining,
        "protocol": protocol,
        "cipher": cipher_name,
        "expired": expired,
        "self_signed_hint": self_signed_hint,
        "error": None,
    }


def build_fingerprint_guard_js(enabled: bool = False) -> str:
    """Build opt-in, idempotent JS fingerprint guard (canvas/WebGL/AudioContext/hardwareConcurrency)."""
    if not enabled:
        return (
            "(() => {\n"
            "  try { window.__xenoFingerprintGuardEnabled = false; } catch (_err) {}\n"
            "})()"
        )

    return (
        "(() => {\n"
        "  try {\n"
        "    window.__xenoFingerprintGuardEnabled = true;\n"
        "    if (window.__xenoFingerprintGuardInstalled) return;\n"
        "    window.__xenoFingerprintGuardInstalled = true;\n"
        "    const originStr = String((window.location && window.location.origin) || 'xeno');\n"
        "    const hashOrigin = (s) => {\n"
        "      let h = 2166136261 >>> 0;\n"
        "      for (let i = 0; i < s.length; i += 1) {\n"
        "        h ^= s.charCodeAt(i);\n"
        "        h = Math.imul(h, 16777619) >>> 0;\n"
        "      }\n"
        "      return h >>> 0;\n"
        "    };\n"
        "    const seed = hashOrigin(originStr);\n"
        "    const nudgeByte = (val, idx) => {\n"
        "      const delta = ((seed ^ (idx * 2654435761)) & 1) ? 1 : -1;\n"
        "      return Math.max(0, Math.min(255, val + delta));\n"
        "    };\n"
        "    const isActive = () => Boolean(window.__xenoFingerprintGuardEnabled);\n"
        "    if (typeof CanvasRenderingContext2D !== 'undefined' && CanvasRenderingContext2D.prototype.getImageData) {\n"
        "      const origGetImageData = CanvasRenderingContext2D.prototype.getImageData;\n"
        "      CanvasRenderingContext2D.prototype.getImageData = function () {\n"
        "        const img = origGetImageData.apply(this, arguments);\n"
        "        if (!isActive() || !img || !img.data) return img;\n"
        "        const step = Math.max(16, (img.data.length / 64) | 0);\n"
        "        for (let i = 0; i < img.data.length; i += step) {\n"
        "          const ch = i - (i % 4);\n"
        "          img.data[ch] = nudgeByte(img.data[ch], ch);\n"
        "        }\n"
        "        return img;\n"
        "      };\n"
        "    }\n"
        "    if (typeof HTMLCanvasElement !== 'undefined' && HTMLCanvasElement.prototype.toDataURL) {\n"
        "      const origToDataURL = HTMLCanvasElement.prototype.toDataURL;\n"
        "      HTMLCanvasElement.prototype.toDataURL = function () {\n"
        "        if (!isActive()) return origToDataURL.apply(this, arguments);\n"
        "        try {\n"
        "          const clone = document.createElement('canvas');\n"
        "          clone.width = this.width;\n"
        "          clone.height = this.height;\n"
        "          const ctx = clone.getContext('2d');\n"
        "          if (ctx && clone.width > 0 && clone.height > 0) {\n"
        "            ctx.drawImage(this, 0, 0);\n"
        "            const px = ctx.getImageData(0, 0, 1, 1);\n"
        "            px.data[0] = nudgeByte(px.data[0], clone.width ^ clone.height);\n"
        "            ctx.putImageData(px, 0, 0);\n"
        "            return origToDataURL.apply(clone, arguments);\n"
        "          }\n"
        "        } catch (_err) {}\n"
        "        return origToDataURL.apply(this, arguments);\n"
        "      };\n"
        "    }\n"
        "    const patchWebGL = (proto) => {\n"
        "      if (!proto || !proto.getParameter) return;\n"
        "      const origGetParam = proto.getParameter;\n"
        "      proto.getParameter = function (param) {\n"
        "        if (isActive()) {\n"
        "          if (param === 0x9245) return 'XENO Generic GPU';\n"
        "          if (param === 0x9246) return 'XENO WebGL Renderer';\n"
        "        }\n"
        "        return origGetParam.apply(this, arguments);\n"
        "      };\n"
        "    };\n"
        "    if (typeof WebGLRenderingContext !== 'undefined') patchWebGL(WebGLRenderingContext.prototype);\n"
        "    if (typeof WebGL2RenderingContext !== 'undefined') patchWebGL(WebGL2RenderingContext.prototype);\n"
        "    if (typeof AudioBuffer !== 'undefined' && AudioBuffer.prototype.getChannelData) {\n"
        "      const origGetChannelData = AudioBuffer.prototype.getChannelData;\n"
        "      const touched = new WeakSet();\n"
        "      AudioBuffer.prototype.getChannelData = function (channel) {\n"
        "        const buf = origGetChannelData.apply(this, arguments);\n"
        "        if (isActive() && buf && buf.length > 0 && !touched.has(buf)) {\n"
        "          touched.add(buf);\n"
        "          const stride = Math.max(1, (buf.length / 32) | 0);\n"
        "          const eps = ((seed & 1) ? 1 : -1) * 1e-7;\n"
        "          for (let i = 0; i < buf.length; i += stride) {\n"
        "            buf[i] = buf[i] + eps;\n"
        "          }\n"
        "        }\n"
        "        return buf;\n"
        "      };\n"
        "    }\n"
        "    if (typeof Navigator !== 'undefined') {\n"
        "      const desc = Object.getOwnPropertyDescriptor(Navigator.prototype, 'hardwareConcurrency');\n"
        "      if (desc && desc.configurable && typeof desc.get === 'function') {\n"
        "        const origGetter = desc.get;\n"
        "        Object.defineProperty(Navigator.prototype, 'hardwareConcurrency', {\n"
        "          configurable: true,\n"
        "          enumerable: desc.enumerable,\n"
        "          get() {\n"
        "            return isActive() ? 4 : origGetter.call(this);\n"
        "          }\n"
        "        });\n"
        "      }\n"
        "    }\n"
        "  } catch (_err) {}\n"
        "})()"
    )


def build_cookie_auto_reject_js(enabled: bool = True) -> str:
    """Build idempotent JS that strictly clicks cookie reject/refuse/decline/only-necessary controls."""
    if not enabled:
        return (
            "(() => {\n"
            "  try {\n"
            "    window.__xenoCookieAutoRejectEnabled = false;\n"
            "    if (window.__xenoCookieAutoRejectObserver) {\n"
            "      window.__xenoCookieAutoRejectObserver.disconnect();\n"
            "      window.__xenoCookieAutoRejectObserver = null;\n"
            "    }\n"
            "  } catch (_err) {}\n"
            "})()"
        )

    flat_keywords: List[str] = []
    seen_kw: Set[str] = set()
    for lang_words in COOKIE_REJECT_KEYWORDS.values():
        for word in lang_words:
            low = word.strip().lower()
            if low and low not in seen_kw:
                seen_kw.add(low)
                flat_keywords.append(low)

    keywords_json = json.dumps(flat_keywords, ensure_ascii=False)
    selectors = [
        "#onetrust-reject-all-handler",
        "#CybotCookiebotDialogBodyButtonDecline",
        "[data-testid*='reject' i]",
        "[data-testid*='decline' i]",
        "[data-testid*='refuse' i]",
        "button[id*='reject' i]",
        "button[id*='decline' i]",
        "button[id*='refuse' i]",
        "button[class*='reject' i]",
        "button[class*='decline' i]",
        "button[class*='refuse' i]",
        "[aria-label*='reject' i]",
        "[aria-label*='decline' i]",
        "[aria-label*='refuser' i]",
        "[aria-label*='ablehnen' i]",
        "[aria-label*='rechazar' i]",
    ]
    selectors_json = json.dumps(selectors)

    return (
        "(() => {\n"
        "  try {\n"
        "    window.__xenoCookieAutoRejectEnabled = true;\n"
        "    if (window.__xenoCookieAutoRejectInstalled) return;\n"
        "    window.__xenoCookieAutoRejectInstalled = true;\n"
        f"    const REJECT_WORDS = {keywords_json};\n"
        f"    const REJECT_SELECTORS = {selectors_json};\n"
        "    const clicked = new WeakSet();\n"
        "    const MAX_SCANS = 40;\n"
        "    let scans = 0;\n"
        "    let timer = null;\n"
        "    const norm = (s) => String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase();\n"
        "    const isVisible = (el) => {\n"
        "      if (!el || typeof el.getClientRects !== 'function') return false;\n"
        "      return el.getClientRects().length > 0 && el.offsetParent !== null;\n"
        "    };\n"
        "    const isBannerScoped = (el) => {\n"
        "      const node = el.closest('[role=\"dialog\"], [aria-modal=\"true\"], [id*=\"cookie\" i], [class*=\"cookie\" i], [id*=\"cmp\" i], [class*=\"banner\" i], [id*=\"privacy\" i], [class*=\"privacy\" i]');\n"
        "      return Boolean(node);\n"
        "    };\n"
        "    const labelOf = (el) => norm(el.getAttribute('aria-label') || el.value || el.innerText || el.textContent);\n"
        "    const matchesReject = (text) => {\n"
        "      if (!text || text.length > 64) return false;\n"
        "      for (const kw of REJECT_WORDS) {\n"
        "        if (text === kw || text.includes(kw)) return true;\n"
        "      }\n"
        "      return false;\n"
        "    };\n"
        "    const tryClick = (el) => {\n"
        "      if (!el || clicked.has(el) || !isVisible(el) || el.disabled) return false;\n"
        "      clicked.add(el);\n"
        "      try { el.click(); return true; } catch (_err) { return false; }\n"
        "    };\n"
        "    const scanOnce = () => {\n"
        "      if (!window.__xenoCookieAutoRejectEnabled) return;\n"
        "      scans += 1;\n"
        "      for (const sel of REJECT_SELECTORS) {\n"
        "        const direct = document.querySelectorAll(sel);\n"
        "        for (const el of direct) {\n"
        "          if (tryClick(el)) return;\n"
        "        }\n"
        "      }\n"
        "      const controls = document.querySelectorAll('button, [role=\"button\"], input[type=\"button\"], input[type=\"submit\"], a');\n"
        "      for (const el of controls) {\n"
        "        if (!isBannerScoped(el)) continue;\n"
        "        if (matchesReject(labelOf(el))) {\n"
        "          if (tryClick(el)) return;\n"
        "        }\n"
        "      }\n"
        "      if (scans >= MAX_SCANS && window.__xenoCookieAutoRejectObserver) {\n"
        "        window.__xenoCookieAutoRejectObserver.disconnect();\n"
        "        window.__xenoCookieAutoRejectObserver = null;\n"
        "      }\n"
        "    };\n"
        "    const scheduleScan = () => {\n"
        "      if (!window.__xenoCookieAutoRejectEnabled || scans >= MAX_SCANS || timer !== null) return;\n"
        "      timer = window.setTimeout(() => {\n"
        "        timer = null;\n"
        "        scanOnce();\n"
        "      }, 250);\n"
        "    };\n"
        "    scanOnce();\n"
        "    if (typeof MutationObserver !== 'undefined' && document.documentElement) {\n"
        "      const obs = new MutationObserver(scheduleScan);\n"
        "      obs.observe(document.documentElement, { childList: true, subtree: true });\n"
        "      window.__xenoCookieAutoRejectObserver = obs;\n"
        "    }\n"
        "  } catch (_err) {}\n"
        "})()"
    )


def _is_root_path(path: Path) -> bool:
    s = str(path)
    if not s:
        return True
    if path == path.parent:
        return True
    if path.anchor and path.anchor == s:
        return True
    return len(path.parts) <= 1


def _is_symlink_or_reparse(path: Path) -> bool:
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
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs and (attrs & _REPARSE_ATTR):
        return True
    return False


def _zero_and_unlink_file(path: Path) -> None:
    try:
        st = os.lstat(path)
        size = st.st_size
        if stat.S_ISREG(st.st_mode) and 0 < size <= MAX_BURN_WIPE_BYTES:
            try:
                with open(path, "r+b", buffering=0) as fh:
                    remaining = size
                    zero_chunk = b"\x00" * min(65536, remaining)
                    while remaining > 0:
                        to_write = min(len(zero_chunk), remaining)
                        fh.write(zero_chunk[:to_write])
                        remaining -= to_write
                    fh.flush()
            except OSError:
                pass
    except OSError:
        pass
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    os.unlink(path)


class BurnOnCloseRegistry:
    """Tracks ephemeral files/directories under an allowed temp base for safe deletion on close.

    Strictly refuses symlinks, Windows NTFS junctions/reparse points, drive/filesystem roots,
    paths containing ``..`` traversal components, the allowed base directory itself, and any
    path resolving outside ``allowed_base``.
    """

    def __init__(self, allowed_base: Optional[Union[str, os.PathLike[str]]] = None) -> None:
        base_raw = Path(allowed_base if allowed_base is not None else tempfile.gettempdir())
        if _is_root_path(base_raw):
            raise ValueError(f"Refusing filesystem root as BurnOnCloseRegistry base: {base_raw}")
        resolved_base = base_raw.resolve(strict=False)
        if _is_root_path(resolved_base):
            raise ValueError(f"Refusing resolved filesystem root as base: {resolved_base}")
        self._allowed_base: Path = resolved_base
        self._entries: List[Path] = []

    @property
    def allowed_base(self) -> Path:
        return self._allowed_base

    @property
    def registered(self) -> Tuple[Path, ...]:
        return tuple(self._entries)

    def _validate_target(self, target: Union[str, os.PathLike[str]]) -> Path:
        if isinstance(target, (bytes, bytearray)):
            raise ValueError("Path must be text, not bytes")
        raw_str = os.fspath(target)
        if not isinstance(raw_str, str) or not raw_str.strip():
            raise ValueError("Target path must be a non-empty string")
        if "\x00" in raw_str or _CTRL_RE.search(raw_str):
            raise ValueError("Target path contains forbidden control characters")

        raw_path = Path(raw_str)
        if ".." in raw_path.parts:
            raise ValueError(f"Path traversal component rejected: {raw_str!r}")
        if _is_root_path(raw_path):
            raise ValueError(f"Refusing drive or filesystem root: {raw_str!r}")
        if _is_symlink_or_reparse(raw_path):
            raise ValueError(f"Refusing symlink or reparse point: {raw_str!r}")

        resolved = raw_path.resolve(strict=False)
        if _is_root_path(resolved):
            raise ValueError(f"Refusing resolved root path: {resolved}")
        if resolved == self._allowed_base:
            raise ValueError("Refusing to register the allowed base directory itself")
        try:
            rel = resolved.relative_to(self._allowed_base)
        except ValueError as exc:
            raise ValueError(f"Path escapes allowed temp base {self._allowed_base}: {raw_str!r}") from exc

        # Verify no existing intermediate component strictly beneath allowed_base is a symlink/junction.
        cur = self._allowed_base
        for part in rel.parts:
            cur = cur / part
            if _is_symlink_or_reparse(cur):
                raise ValueError(f"Refusing path containing symlink or junction component: {cur}")

        return resolved

    def _validate_affix(self, value: str, label: str) -> str:
        if not isinstance(value, str) or not _SAFE_PREFIX_RE.match(value) or ".." in value:
            raise ValueError(f"Invalid temp {label}: {value!r}")
        return value

    def register(self, path: Union[str, os.PathLike[str]]) -> Path:
        """Validate and register an ephemeral file or directory for burn-on-close removal."""
        validated = self._validate_target(path)
        if validated not in self._entries:
            self._entries.append(validated)
        return validated

    def register_temp_dir(self, prefix: str = "xeno_burn_") -> Path:
        """Create and register an ephemeral directory inside ``allowed_base``."""
        safe_prefix = self._validate_affix(prefix, "prefix")
        self._allowed_base.mkdir(parents=True, exist_ok=True)
        created = Path(tempfile.mkdtemp(prefix=safe_prefix, dir=str(self._allowed_base)))
        return self.register(created)

    def register_temp_file(self, prefix: str = "xeno_burn_", suffix: str = "") -> Path:
        """Create and register an ephemeral file inside ``allowed_base``."""
        safe_prefix = self._validate_affix(prefix, "prefix")
        safe_suffix = self._validate_affix(suffix, "suffix")
        self._allowed_base.mkdir(parents=True, exist_ok=True)
        fd, created_str = tempfile.mkstemp(prefix=safe_prefix, suffix=safe_suffix, dir=str(self._allowed_base))
        os.close(fd)
        return self.register(created_str)

    def _burn_directory(self, directory: Path, errors: List[str], skipped: List[str]) -> bool:
        ok = True
        for root, dirs, files in os.walk(str(directory), topdown=False, followlinks=False):
            root_path = Path(root)
            for fname in files:
                fpath = root_path / fname
                if _is_symlink_or_reparse(fpath):
                    skipped.append(str(fpath))
                    ok = False
                    continue
                try:
                    _zero_and_unlink_file(fpath)
                except OSError as exc:
                    errors.append(f"{fpath}: {exc}")
                    ok = False
            for dname in dirs:
                dpath = root_path / dname
                if _is_symlink_or_reparse(dpath):
                    skipped.append(str(dpath))
                    ok = False
                    continue
                try:
                    os.rmdir(dpath)
                except OSError as exc:
                    errors.append(f"{dpath}: {exc}")
                    ok = False
        try:
            os.rmdir(directory)
        except OSError as exc:
            errors.append(f"{directory}: {exc}")
            ok = False
        return ok

    def burn(self) -> Dict[str, Any]:
        """Re-validate and securely remove all registered ephemeral paths (LIFO)."""
        deleted: List[str] = []
        skipped: List[str] = []
        errors: List[str] = []
        remaining: List[Path] = []

        for entry in reversed(self._entries):
            try:
                validated = self._validate_target(entry)
            except ValueError as exc:
                skipped.append(str(entry))
                errors.append(f"{entry}: {exc}")
                continue

            if not os.path.lexists(validated):
                deleted.append(str(validated))
                continue

            if _is_symlink_or_reparse(validated):
                skipped.append(str(validated))
                errors.append(f"{validated}: refused symlink or reparse point at burn time")
                continue

            try:
                st = os.lstat(validated)
                if stat.S_ISDIR(st.st_mode):
                    if self._burn_directory(validated, errors, skipped):
                        deleted.append(str(validated))
                    else:
                        remaining.append(validated)
                else:
                    _zero_and_unlink_file(validated)
                    deleted.append(str(validated))
            except OSError as exc:
                errors.append(f"{validated}: {exc}")
                remaining.append(validated)

        self._entries = list(reversed(remaining))
        return {"deleted": deleted, "skipped": skipped, "errors": errors}

    def close(self) -> Dict[str, Any]:
        """Alias for :meth:`burn`."""
        return self.burn()

    def __enter__(self) -> BurnOnCloseRegistry:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.burn()


def sha256_file_stream(path: Union[str, os.PathLike[str]], chunk_size: int = 65536) -> str:
    """Compute lowercase hexadecimal SHA-256 of a file using streaming reads."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest().lower()


def _resolve_manifest_base(base_dir: Optional[Union[str, os.PathLike[str]]]) -> Optional[Path]:
    if base_dir is None:
        return None
    return Path(base_dir).resolve(strict=True)


def generate_integrity_manifest(
    paths: Iterable[Union[str, os.PathLike[str]]],
    base_dir: Optional[Union[str, os.PathLike[str]]] = None,
) -> Dict[str, Any]:
    """Generate a SHA-256 integrity manifest for DLLs, binaries, or modules."""
    base = _resolve_manifest_base(base_dir)
    files_map: Dict[str, Dict[str, Any]] = {}
    count = 0

    for item in paths:
        count += 1
        if count > MAX_MANIFEST_FILES:
            raise ValueError(f"Manifest exceeds maximum file count ({MAX_MANIFEST_FILES})")
        raw_path = Path(item)
        if not raw_path.is_absolute() and base is not None:
            candidate = base / raw_path
        else:
            candidate = raw_path
        resolved = candidate.resolve(strict=True)
        if base is not None:
            try:
                rel = resolved.relative_to(base)
            except ValueError as exc:
                raise ValueError(f"File escapes manifest base_dir: {item!r}") from exc
            key = rel.as_posix()
        else:
            key = resolved.as_posix()

        st = os.stat(resolved)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Manifest entry is not a regular file: {item!r}")

        files_map[key] = {
            "sha256": sha256_file_stream(resolved),
            "size": int(st.st_size),
        }

    return {
        "version": 1,
        "algorithm": "sha256",
        "files": dict(sorted(files_map.items())),
    }


def verify_integrity_manifest(
    manifest: Mapping[str, Any],
    base_dir: Optional[Union[str, os.PathLike[str]]] = None,
) -> Dict[str, Any]:
    """Verify files against a manifest using streaming SHA-256 and ``hmac.compare_digest``."""
    verified: List[str] = []
    missing: List[str] = []
    tampered: List[str] = []
    errors: List[str] = []

    if not isinstance(manifest, Mapping):
        return {"ok": False, "verified": verified, "missing": missing, "tampered": tampered, "errors": ["invalid_manifest"]}
    if str(manifest.get("algorithm", "")).lower() != "sha256":
        return {"ok": False, "verified": verified, "missing": missing, "tampered": tampered, "errors": ["unsupported_algorithm"]}
    files_obj = manifest.get("files")
    if not isinstance(files_obj, Mapping):
        return {"ok": False, "verified": verified, "missing": missing, "tampered": tampered, "errors": ["invalid_files_map"]}

    try:
        base = _resolve_manifest_base(base_dir)
    except (OSError, ValueError) as exc:
        return {"ok": False, "verified": verified, "missing": missing, "tampered": tampered, "errors": [f"base_dir: {exc}"]}

    for rel_key, meta in files_obj.items():
        if not isinstance(rel_key, str) or not rel_key or "\x00" in rel_key:
            errors.append(f"invalid_key:{rel_key!r}")
            continue

        expected_hex = ""
        expected_size: Optional[int] = None
        if isinstance(meta, Mapping):
            expected_hex = str(meta.get("sha256", "")).strip().lower()
            size_val = meta.get("size")
            if isinstance(size_val, int) and not isinstance(size_val, bool):
                expected_size = size_val
        elif isinstance(meta, str):
            expected_hex = meta.strip().lower()
        else:
            errors.append(f"{rel_key}: invalid_entry")
            continue

        if not _HEX64_RE.match(expected_hex):
            errors.append(f"{rel_key}: invalid_sha256")
            continue

        rel_path = Path(rel_key)
        if base is not None:
            if rel_path.is_absolute() or ".." in rel_path.parts:
                errors.append(f"{rel_key}: path_traversal")
                continue
            target = base / rel_path
            resolved = target.resolve(strict=False)
            try:
                resolved.relative_to(base)
            except ValueError:
                errors.append(f"{rel_key}: escapes_base_dir")
                continue
        else:
            resolved = rel_path.resolve(strict=False)

        if not os.path.exists(resolved):
            missing.append(rel_key)
            continue

        try:
            st = os.stat(resolved)
            if not stat.S_ISREG(st.st_mode):
                errors.append(f"{rel_key}: not_regular_file")
                continue
            if expected_size is not None and int(st.st_size) != expected_size:
                tampered.append(rel_key)
                continue
            actual_hex = sha256_file_stream(resolved)
        except OSError as exc:
            errors.append(f"{rel_key}: {exc}")
            continue

        if hmac.compare_digest(actual_hex, expected_hex):
            verified.append(rel_key)
        else:
            tampered.append(rel_key)

    ok = not missing and not tampered and not errors
    return {
        "ok": ok,
        "verified": verified,
        "missing": missing,
        "tampered": tampered,
        "errors": errors,
    }


def get_process_gui_resources(pid: Optional[int] = None) -> Dict[str, Any]:
    """Query Windows GDI and USER handle counts via ``user32.GetGuiResources``.

    Cleanly returns ``{"gdi_objects": 0, "user_objects": 0, "supported": False}`` on
    non-Windows platforms or when querying fails.
    """
    unsupported: Dict[str, Any] = {"gdi_objects": 0, "user_objects": 0, "supported": False}
    if sys.platform != "win32":
        return unsupported

    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return unsupported

    handle: Optional[int] = None
    must_close = False
    try:
        user32 = windll.user32
        kernel32 = windll.kernel32
        get_gui = user32.GetGuiResources
        get_gui.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        get_gui.restype = ctypes.c_uint

        if pid is None or pid == os.getpid():
            get_cur = kernel32.GetCurrentProcess
            get_cur.argtypes = []
            get_cur.restype = ctypes.c_void_p
            handle = int(get_cur() or 0)
            if not handle:
                return unsupported
        else:
            if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
                return unsupported
            open_proc = kernel32.OpenProcess
            open_proc.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
            open_proc.restype = ctypes.c_void_p
            handle = int(open_proc(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) or 0)
            if not handle:
                return unsupported
            must_close = True

        gdi_count = int(get_gui(ctypes.c_void_p(handle), _GR_GDIOBJECTS))
        user_count = int(get_gui(ctypes.c_void_p(handle), _GR_USEROBJECTS))
        return {
            "gdi_objects": gdi_count,
            "user_objects": user_count,
            "supported": True,
        }
    except Exception:
        return unsupported
    finally:
        if must_close and handle:
            try:
                close_handle = windll.kernel32.CloseHandle
                close_handle.argtypes = [ctypes.c_void_p]
                close_handle.restype = ctypes.c_int
                close_handle(ctypes.c_void_p(handle))
            except Exception:
                pass


# ---------------------------------------------------------------------------
# v10.0.0 (#267, #272, #276) Bounce Tracking, Referrer-Policy & WebRTC Mask
# ---------------------------------------------------------------------------

VALID_REFERRER_POLICIES: frozenset[str] = frozenset({
    "no-referrer",
    "no-referrer-when-downgrade",
    "origin",
    "origin-when-cross-origin",
    "same-origin",
    "strict-origin",
    "strict-origin-when-cross-origin",
    "unsafe-url",
})


def _extract_http_origin(url_or_origin: str) -> Optional[str]:
    if not isinstance(url_or_origin, str):
        return None
    raw = url_or_origin.strip()
    if not raw or len(raw) > MAX_ORIGIN_LEN or _CTRL_RE.search(raw):
        return None
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_STORAGE_SCHEMES:
        return None
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host or len(host) > MAX_HOST_LEN:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    host_fmt = _format_host_for_url(host)
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        candidate = f"{scheme}://{host_fmt}"
    else:
        candidate = f"{scheme}://{host_fmt}:{port}"
    try:
        return validate_storage_origin(candidate)
    except ValueError:
        return None


def _parse_http_url_parts(url: str) -> Optional[Tuple[str, str, int, str, str]]:
    if not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw or len(raw) > 8192 or _CTRL_RE.search(raw):
        return None
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_STORAGE_SCHEMES:
        return None
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host or len(host) > MAX_HOST_LEN:
        return None
    try:
        raw_port = parsed.port
    except ValueError:
        return None
    if raw_port is not None and not (1 <= raw_port <= 65535):
        return None
    eff_port = raw_port if raw_port is not None else (443 if scheme == "https" else 80)
    host_fmt = _format_host_for_url(host)
    if raw_port is None or (scheme == "http" and raw_port == 80) or (scheme == "https" and raw_port == 443):
        origin_base = f"{scheme}://{host_fmt}"
    else:
        origin_base = f"{scheme}://{host_fmt}:{raw_port}"
    path = parsed.path or "/"
    full_stripped = f"{origin_base}{path}" + (f"?{parsed.query}" if parsed.query else "")
    origin_only = f"{origin_base}/"
    return scheme, host, eff_port, origin_only, full_stripped


class BounceTrackingDetector:
    """Detects intermediate redirect-only bounce tracking origins and builds purge plans (#267)."""

    def __init__(
        self,
        *,
        bounce_window_s: float = 30.0,
        interaction_ttl_s: float = 3600.0,
        min_bounce_count: int = 1,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._bounce_window_s = max(0.1, float(bounce_window_s))
        self._interaction_ttl_s = max(1.0, float(interaction_ttl_s))
        self._min_bounce_count = max(1, int(min_bounce_count))
        self._clock: Callable[[], float] = clock or time.time
        self._interacted: Dict[str, float] = {}
        self._last_incoming: Dict[str, Tuple[str, float]] = {}
        self._bounces: Dict[str, Dict[str, Any]] = {}

    def _prune_locked(self, now: float) -> None:
        expired_int = [o for o, ts in self._interacted.items() if now - ts > self._interaction_ttl_s]
        for o in expired_int:
            self._interacted.pop(o, None)
        expired_in = [o for o, (_src, ts) in self._last_incoming.items() if now - ts > self._bounce_window_s]
        for o in expired_in:
            self._last_incoming.pop(o, None)

    def record_interaction(self, origin: str) -> bool:
        """Mark an origin as having received direct user interaction (exempt from bounce purge)."""
        canon = _extract_http_origin(origin)
        if canon is None:
            return False
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            self._interacted[canon] = now
            self._bounces.pop(canon, None)
        return True

    def record_redirect(
        self,
        from_origin: str,
        to_origin: str,
        had_user_interaction: bool = False,
    ) -> bool:
        """Record a cross-origin redirect hop; returns True if ``from_origin`` is flagged as a bouncer."""
        src = _extract_http_origin(from_origin)
        dst = _extract_http_origin(to_origin)
        if src is None or dst is None or src == dst:
            return False
        now = self._clock()
        flagged = False
        with self._lock:
            self._prune_locked(now)
            if had_user_interaction:
                self._interacted[src] = now
                self._bounces.pop(src, None)
                self._last_incoming[dst] = (src, now)
                return False

            incoming = self._last_incoming.get(src)
            if incoming is not None and src not in self._interacted:
                prev_from, in_ts = incoming
                if now - in_ts <= self._bounce_window_s and prev_from != src:
                    entry = self._bounces.get(src)
                    if entry is None:
                        entry = {
                            "count": 0,
                            "first_seen": now,
                            "last_seen": now,
                            "from_origins": set(),
                            "to_origins": set(),
                        }
                        self._bounces[src] = entry
                    entry["count"] = int(entry["count"]) + 1
                    entry["last_seen"] = now
                    entry["from_origins"].add(prev_from)
                    entry["to_origins"].add(dst)
                    flagged = True

            self._last_incoming[dst] = (src, now)
        return flagged

    def get_bounce_origins(self) -> List[str]:
        """Return sorted list of redirect-only tracking origins awaiting purge."""
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            return sorted(
                origin
                for origin, info in self._bounces.items()
                if origin not in self._interacted and int(info["count"]) >= self._min_bounce_count
            )

    def build_bounce_purge_plan(self) -> List[Dict[str, Any]]:
        """Emit targeted site-data purge actions for every detected bounce tracking origin."""
        now = self._clock()
        plan: List[Dict[str, Any]] = []
        with self._lock:
            self._prune_locked(now)
            for origin in sorted(self._bounces.keys()):
                if origin in self._interacted:
                    continue
                info = self._bounces[origin]
                if int(info["count"]) < self._min_bounce_count:
                    continue
                plan.append({
                    "origin": origin,
                    "action": "purge_site_data",
                    "bounce_count": int(info["count"]),
                    "targets": ["cookies", "localStorage", "sessionStorage", "indexedDB", "caches"],
                    "from_origins": sorted(info["from_origins"]),
                    "to_origins": sorted(info["to_origins"]),
                    "purge_js": build_storage_purge_js(origin, include_indexeddb=True, include_caches=True),
                })
        return plan

    def clear(self, origins: Optional[Iterable[str]] = None) -> None:
        """Clear recorded bounce state (all origins, or only the provided subset)."""
        with self._lock:
            if origins is None:
                self._bounces.clear()
                self._last_incoming.clear()
                return
            for raw in origins:
                canon = _extract_http_origin(raw)
                if canon is not None:
                    self._bounces.pop(canon, None)
                    self._last_incoming.pop(canon, None)


def _normalize_referrer_policy(policy: str) -> str:
    if not isinstance(policy, str):
        raise ValueError("Referrer policy must be a string")
    pol = policy.strip().lower()
    if pol not in VALID_REFERRER_POLICIES:
        raise ValueError(f"Invalid referrer policy: {policy!r}")
    return pol


def enforce_referrer_header(
    source_url: str,
    target_url: str,
    policy: str = "strict-origin-when-cross-origin",
) -> Optional[str]:
    """Compute the outgoing ``Referer`` header value per W3C Referrer Policy (#272)."""
    pol = _normalize_referrer_policy(policy)
    if pol == "no-referrer":
        return None
    src = _parse_http_url_parts(source_url)
    dst = _parse_http_url_parts(target_url)
    if src is None or dst is None:
        return None

    src_scheme, src_host, src_port, origin_only, full_stripped = src
    dst_scheme, dst_host, dst_port, _dst_origin, _dst_full = dst
    same_origin = (src_scheme == dst_scheme and src_host == dst_host and src_port == dst_port)
    is_downgrade = (src_scheme == "https" and dst_scheme == "http")

    if pol == "unsafe-url":
        return full_stripped
    if pol == "origin":
        return origin_only
    if pol == "same-origin":
        return full_stripped if same_origin else None
    if pol == "origin-when-cross-origin":
        return full_stripped if same_origin else origin_only
    if pol == "no-referrer-when-downgrade":
        return None if is_downgrade else full_stripped
    if pol == "strict-origin":
        return None if is_downgrade else origin_only
    # strict-origin-when-cross-origin
    if same_origin:
        return full_stripped
    return None if is_downgrade else origin_only


def build_referrer_policy_js(policy: str = "strict-origin-when-cross-origin") -> str:
    """Build idempotent JS enforcing a document-level Referrer-Policy meta tag & fetch default (#272)."""
    pol = _normalize_referrer_policy(policy)
    pol_json = json.dumps(pol)
    return (
        "(() => {\n"
        "  try {\n"
        f"    const policy = {pol_json};\n"
        "    window.__xenoReferrerPolicy = policy;\n"
        "    if (document && typeof document.querySelector === 'function') {\n"
        "      let meta = document.querySelector('meta[name=\"referrer\" i]');\n"
        "      if (!meta && typeof document.createElement === 'function') {\n"
        "        meta = document.createElement('meta');\n"
        "        meta.setAttribute('name', 'referrer');\n"
        "        const parent = document.head || document.documentElement;\n"
        "        if (parent && typeof parent.appendChild === 'function') parent.appendChild(meta);\n"
        "      }\n"
        "      if (meta && typeof meta.setAttribute === 'function') meta.setAttribute('content', policy);\n"
        "    }\n"
        "    if (window.__xenoReferrerPolicyInstalled) return;\n"
        "    window.__xenoReferrerPolicyInstalled = true;\n"
        "    if (typeof window.fetch === 'function') {\n"
        "      const origFetch = window.fetch.bind(window);\n"
        "      window.fetch = function (input, init) {\n"
        "        const opts = init ? Object.assign({}, init) : {};\n"
        "        if (!opts.referrerPolicy) opts.referrerPolicy = window.__xenoReferrerPolicy || policy;\n"
        "        return origFetch(input, opts);\n"
        "      };\n"
        "    }\n"
        "    const applyAttr = (root) => {\n"
        "      if (!root || typeof root.querySelectorAll !== 'function') return;\n"
        "      const nodes = root.querySelectorAll('a[href], area[href], img[src], iframe[src], script[src], link[href]');\n"
        "      for (const el of nodes) {\n"
        "        if (!el.getAttribute('referrerpolicy')) {\n"
        "          el.setAttribute('referrerpolicy', window.__xenoReferrerPolicy || policy);\n"
        "        }\n"
        "      }\n"
        "    };\n"
        "    applyAttr(document);\n"
        "  } catch (_err) {}\n"
        "})()"
    )


def build_webrtc_device_mask_js(enabled: bool = True) -> str:
    """Build idempotent JS masking ``mediaDevices.enumerateDevices()`` until permission is granted (#276)."""
    if not enabled:
        return (
            "(() => {\n"
            "  try { window.__xenoWebRTCDeviceMaskEnabled = false; } catch (_err) {}\n"
            "})()"
        )

    return (
        "(() => {\n"
        "  try {\n"
        "    window.__xenoWebRTCDeviceMaskEnabled = true;\n"
        "    if (window.__xenoWebRTCDeviceMaskInstalled) return;\n"
        "    window.__xenoWebRTCDeviceMaskInstalled = true;\n"
        "    window.__xenoWebRTCPermissionGranted = Boolean(window.__xenoWebRTCPermissionGranted);\n"
        "    const md = (typeof navigator !== 'undefined' && navigator.mediaDevices) ? navigator.mediaDevices : null;\n"
        "    if (!md) return;\n"
        "    if (typeof md.getUserMedia === 'function') {\n"
        "      const origGetUserMedia = md.getUserMedia.bind(md);\n"
        "      md.getUserMedia = function () {\n"
        "        return origGetUserMedia.apply(md, arguments).then((stream) => {\n"
        "          window.__xenoWebRTCPermissionGranted = true;\n"
        "          return stream;\n"
        "        });\n"
        "      };\n"
        "    }\n"
        "    if (typeof md.enumerateDevices === 'function') {\n"
        "      const origEnumerate = md.enumerateDevices.bind(md);\n"
        "      md.enumerateDevices = function () {\n"
        "        return origEnumerate().then((devices) => {\n"
        "          if (!window.__xenoWebRTCDeviceMaskEnabled || window.__xenoWebRTCPermissionGranted) {\n"
        "            return devices;\n"
        "          }\n"
        "          const seenKinds = new Set();\n"
        "          const masked = [];\n"
        "          for (const d of (devices || [])) {\n"
        "            const kind = String((d && d.kind) || '');\n"
        "            if (!kind || seenKinds.has(kind)) continue;\n"
        "            seenKinds.add(kind);\n"
        "            masked.push({\n"
        "              deviceId: '',\n"
        "              kind: kind,\n"
        "              label: '',\n"
        "              groupId: '',\n"
        "              toJSON() { return { deviceId: '', kind: this.kind, label: '', groupId: '' }; }\n"
        "            });\n"
        "          }\n"
        "          return masked;\n"
        "        });\n"
        "      };\n"
        "    }\n"
        "  } catch (_err) {}\n"
        "})()"
    )
