#!/usr/bin/env python3
"""XENO-Browser v8.1 Security Audit & Hardening Primitives (stdlib only).

Provides:
  - #261 grade_security_headers: HTTP security header grader (A+..F, 0..100)
  - #262 detect_homograph_spoof: punycode / mixed-script confusable detector
  - #263 check_navigation_firewall: dangerous scheme / userinfo / ctrl guard
  - #264 is_private_network_target: Private Network Access (PNA) guard
  - #266 sanitize_clipboard_text: bidi/zero-width stripper + paste-jack detector
  - #268 plan_https_upgrade: safe HTTP -> HTTPS upgrader
  - #274 inspect_download_filename: double-ext / RTL / MIME mismatch inspector
  - #275 PhishingBloomFilter: compact binary Bloom filter (k=5 double hashing)
  - #280 redact_secrets: API token / PEM / Bearer / password param redactor
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import shutil
import stat
import struct
import tempfile
import threading
import time
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple, Union

MAX_URL_LEN = 8192
MAX_HOST_LEN = 512
MAX_CLIPBOARD_LEN = 256 * 1024
MAX_FILENAME_LEN = 512
MAX_REDACT_LEN = 1024 * 1024
MAX_BLOOM_BITS = 64 * 1024 * 1024
MAX_BLOOM_K = 16

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_SCHEME_WS_RE = re.compile(r"[\s\x00-\x1f\x7f]+")

_DANGEROUS_DATA_PREFIXES = (
    "data:text/html",
    "data:application/xhtml+xml",
    "data:image/svg+xml",
    "data:application/javascript",
    "data:text/javascript",
    "data:text/xml",
)

_BIDI_OVERRIDE_CHARS = frozenset({
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069",
})
_STRIP_CLIPBOARD_CHARS = _BIDI_OVERRIDE_CHARS | frozenset({
    "\u200b", "\u200c", "\u200d", "\u200e", "\u200f",
    "\u061c", "\u2060", "\ufeff",
})

_PASTE_JACK_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("curl_pipe_shell", re.compile(r"\bcurl\b[^\n|]*\|\s*(?:sudo\s+)?(?:sh|bash|zsh|dash|python3?|perl)\b", re.IGNORECASE)),
    ("wget_pipe_shell", re.compile(r"\bwget\b[^\n|]*\|\s*(?:sudo\s+)?(?:sh|bash|zsh|dash|python3?|perl)\b", re.IGNORECASE)),
    ("powershell_encoded", re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b[^\n]*-(?:enc|encodedcommand)\b", re.IGNORECASE)),
    ("powershell_hidden", re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b[^\n]*-w(?:indowstyle)?\s+hidden\b", re.IGNORECASE)),
    ("invoke_expression", re.compile(r"\b(?:invoke-expression|iex\s*\(|downloadstring\s*\(|frombase64string\s*\()", re.IGNORECASE)),
    ("cmd_exec_chain", re.compile(r"\bcmd(?:\.exe)?\s+/c\b[^\n]*(?:powershell|curl|wget|bitsadmin|certutil)", re.IGNORECASE)),
    ("certutil_download", re.compile(r"\bcertutil(?:\.exe)?\b[^\n]*-urlcache\b", re.IGNORECASE)),
    ("multiline_shell_smuggle", re.compile(r"\n[^\n]*(?:sudo\s+rm\s+-rf|curl\s+-|wget\s+-|powershell|invoke-expression|chmod\s+\+x)", re.IGNORECASE)),
)

_DANGEROUS_EXTS = frozenset({
    ".hta", ".scr", ".vbs", ".vbe", ".bat", ".ps1", ".cmd", ".msi", ".exe",
    ".lnk", ".js", ".jse", ".wsf", ".pif", ".com", ".reg", ".dll",
})
_DECOY_EXTS = frozenset({
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".rtf",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".mp3", ".mp4",
    ".zip", ".rar", ".csv", ".odt",
})
_MIME_EXPECTED_EXTS: Dict[str, frozenset[str]] = {
    "application/pdf": frozenset({".pdf"}),
    "image/jpeg": frozenset({".jpg", ".jpeg"}),
    "image/png": frozenset({".png"}),
    "image/gif": frozenset({".gif"}),
    "image/webp": frozenset({".webp"}),
    "text/plain": frozenset({".txt", ".log", ".md", ".csv", ".json", ".py", ".rs", ".c", ".h"}),
    "text/html": frozenset({".html", ".htm"}),
    "application/json": frozenset({".json"}),
    "application/zip": frozenset({".zip"}),
    "audio/mpeg": frozenset({".mp3"}),
    "video/mp4": frozenset({".mp4"}),
}

_CLOUD_METADATA_HOSTS = frozenset({
    "169.254.169.254",
    "metadata.google.internal",
    "metadata.goog",
    "100.100.100.200",
})

_SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern[str], str], ...] = (
    (
        "pem_private_key",
        re.compile(r"-----BEGIN [A-Z0-9 ]{0,32}PRIVATE KEY-----[\s\S]{0,16384}?-----END [A-Z0-9 ]{0,32}PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,255}\b"), "[REDACTED_GITHUB_PAT]"),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,255}\b"), "[REDACTED_GITHUB_TOKEN]"),
    ("api_sk_key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,255}\b"), "[REDACTED_API_KEY]"),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,2048}"), "Bearer [REDACTED]"),
    ("password_param", re.compile(r"(?i)([?&;\s]|^)(password|passwd|pwd)=([^&#\s\"']{1,512})"), r"\1\2=[REDACTED]"),
)

_BLOOM_HEADER = struct.Struct("<4sIII")
_BLOOM_MAGIC = b"XBF1"


def _extract_host(url_or_host: str) -> str:
    raw = str(url_or_host or "").strip()
    if not raw or len(raw) > MAX_URL_LEN:
        return ""
    if "://" in raw:
        try:
            parsed = urllib.parse.urlparse(raw)
        except ValueError:
            return ""
        return (parsed.hostname or "").rstrip(".").lower()
    candidate = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    try:
        parsed = urllib.parse.urlparse(f"http://{candidate}")
    except ValueError:
        return ""
    return (parsed.hostname or "").rstrip(".").lower()


def _parse_ip(host: str) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    h = host.strip("[]")
    if "%" in h:
        h = h.split("%", 1)[0]
    try:
        return ipaddress.ip_address(h)
    except ValueError:
        return None


def _is_loopback_host(host: str) -> bool:
    h = host.rstrip(".").lower().strip("[]")
    if h == "localhost" or h.endswith(".localhost"):
        return True
    ip = _parse_ip(h)
    if ip is None:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_unspecified


def _is_onion_host(host: str) -> bool:
    h = host.rstrip(".").lower()
    return h == "onion" or h.endswith(".onion")


# ---------------------------------------------------------------------------
# #261 Security Header Grader
# ---------------------------------------------------------------------------


def grade_security_headers(headers: Mapping[str, str], url: str = "") -> Dict[str, Any]:
    """Grade HTTP response security headers on a 0..100 scale (A+..F)."""
    norm: Dict[str, str] = {}
    for k, v in headers.items():
        if isinstance(k, str):
            key = k.strip().lower()
            val = str(v if v is not None else "").strip()
            norm[key] = f"{norm[key]}, {val}" if key in norm and val else val

    score = 0
    present: List[str] = []
    missing: List[str] = []
    findings: List[str] = []

    if url:
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme.lower() == "http" and host and not _is_loopback_host(host) and not _is_onion_host(host):
                findings.append("Plaintext HTTP URL (upgrade to HTTPS recommended).")
        except ValueError:
            pass

    # HSTS (20 pts)
    hsts = norm.get("strict-transport-security", "")
    if hsts:
        present.append("strict-transport-security")
        m = re.search(r"max-age\s*=\s*(\d+)", hsts, re.IGNORECASE)
        max_age = int(m.group(1)) if m else 0
        if max_age >= 31536000:
            score += 20
        elif max_age >= 86400:
            score += 12
            findings.append(f"HSTS max-age is short ({max_age}s; recommend >= 31536000).")
        else:
            score += 5
            findings.append("HSTS header missing valid max-age directive.")
    else:
        missing.append("strict-transport-security")
        findings.append("Missing Strict-Transport-Security (HSTS).")

    # CSP (25 pts)
    csp = norm.get("content-security-policy", "")
    if csp:
        present.append("content-security-policy")
        csp_low = csp.lower()
        pts = 25
        if "'unsafe-eval'" in csp_low:
            pts -= 8
            findings.append("CSP allows 'unsafe-eval'.")
        if "'unsafe-inline'" in csp_low:
            pts -= 6
            findings.append("CSP allows 'unsafe-inline'.")
        if re.search(r"default-src\s+\*(?:\s|;|$)", csp_low):
            pts -= 10
            findings.append("CSP default-src uses wildcard '*'.")
        score += max(5, pts)
    else:
        missing.append("content-security-policy")
        findings.append("Missing Content-Security-Policy (CSP).")

    # X-Frame-Options (15 pts)
    xfo = norm.get("x-frame-options", "")
    if xfo:
        present.append("x-frame-options")
        xfo_up = xfo.upper()
        if "DENY" in xfo_up or "SAMEORIGIN" in xfo_up:
            score += 15
        else:
            score += 5
            findings.append(f"Weak X-Frame-Options value: {xfo!r}.")
    else:
        missing.append("x-frame-options")
        findings.append("Missing X-Frame-Options (clickjacking protection).")

    # X-Content-Type-Options (10 pts)
    xcto = norm.get("x-content-type-options", "")
    if xcto:
        present.append("x-content-type-options")
        if "nosniff" in xcto.lower():
            score += 10
        else:
            score += 3
            findings.append(f"Unexpected X-Content-Type-Options value: {xcto!r}.")
    else:
        missing.append("x-content-type-options")
        findings.append("Missing X-Content-Type-Options: nosniff.")

    # Referrer-Policy (10 pts)
    rp = norm.get("referrer-policy", "")
    if rp:
        present.append("referrer-policy")
        rp_low = rp.lower()
        if any(tok in rp_low for tok in ("no-referrer", "strict-origin-when-cross-origin", "same-origin", "strict-origin")):
            score += 10
        elif "unsafe-url" in rp_low:
            score += 2
            findings.append("Referrer-Policy is 'unsafe-url'.")
        else:
            score += 6
    else:
        missing.append("referrer-policy")
        findings.append("Missing Referrer-Policy.")

    # Permissions-Policy (10 pts)
    pp = norm.get("permissions-policy", "")
    if pp:
        present.append("permissions-policy")
        score += 10
    else:
        missing.append("permissions-policy")
        findings.append("Missing Permissions-Policy.")

    # COOP (5 pts)
    coop = norm.get("cross-origin-opener-policy", "")
    if coop:
        present.append("cross-origin-opener-policy")
        if any(tok in coop.lower() for tok in ("same-origin", "same-origin-allow-popups")):
            score += 5
        else:
            score += 2
            findings.append(f"Weak Cross-Origin-Opener-Policy value: {coop!r}.")
    else:
        missing.append("cross-origin-opener-policy")
        findings.append("Missing Cross-Origin-Opener-Policy (COOP).")

    # COEP (5 pts)
    coep = norm.get("cross-origin-embedder-policy", "")
    if coep:
        present.append("cross-origin-embedder-policy")
        if any(tok in coep.lower() for tok in ("require-corp", "credentialless")):
            score += 5
        else:
            score += 2
            findings.append(f"Weak Cross-Origin-Embedder-Policy value: {coep!r}.")
    else:
        missing.append("cross-origin-embedder-policy")
        findings.append("Missing Cross-Origin-Embedder-Policy (COEP).")

    score = max(0, min(100, score))
    if score >= 95:
        grade = "A+"
    elif score >= 85:
        grade = "A"
    elif score >= 75:
        grade = "B"
    elif score >= 60:
        grade = "C"
    elif score >= 40:
        grade = "D"
    else:
        grade = "F"

    return {
        "grade": grade,
        "score": score,
        "findings": findings,
        "present": present,
        "missing": missing,
    }


# ---------------------------------------------------------------------------
# #262 IDN Homograph / Confusable Detector
# ---------------------------------------------------------------------------


def _char_script(ch: str) -> str:
    cp = ord(ch)
    if (0x0041 <= cp <= 0x005A) or (0x0061 <= cp <= 0x007A) or (0x00C0 <= cp <= 0x024F):
        return "LATIN"
    if 0x0400 <= cp <= 0x052F:
        return "CYRILLIC"
    if (0x0370 <= cp <= 0x03FF) or (0x1F00 <= cp <= 0x1FFF):
        return "GREEK"
    name = unicodedata.name(ch, "")
    if "CYRILLIC" in name:
        return "CYRILLIC"
    if "GREEK" in name:
        return "GREEK"
    if "LATIN" in name:
        return "LATIN"
    return "OTHER"


def detect_homograph_spoof(host: str) -> Dict[str, Any]:
    """Detect punycode (`xn--`) and mixed-script IDN homograph spoofing."""
    raw = str(host or "").strip()
    if len(raw) > MAX_HOST_LEN:
        raw = raw[:MAX_HOST_LEN]
    clean = _extract_host(raw) or raw.rstrip(".").lower()
    if not clean:
        return {
            "suspicious": False,
            "punycode": False,
            "mixed_scripts": False,
            "display_host": "",
            "scripts": [],
            "warning": "",
        }

    labels = clean.split(".")
    has_punycode = any(lbl.startswith("xn--") for lbl in labels)
    decoded_labels: List[str] = []
    decode_error = False
    for lbl in labels:
        if lbl.startswith("xn--"):
            try:
                decoded_labels.append(lbl.encode("ascii").decode("idna"))
            except (UnicodeError, ValueError):
                decoded_labels.append(lbl)
                decode_error = True
        else:
            decoded_labels.append(lbl)

    display_host = ".".join(decoded_labels)
    scripts: Set[str] = set()
    mixed_label = False
    for lbl in decoded_labels:
        lbl_scripts: Set[str] = set()
        for ch in lbl:
            if not ch.isalpha():
                continue
            sc = _char_script(ch)
            if sc != "OTHER":
                scripts.add(sc)
                lbl_scripts.add(sc)
        if "LATIN" in lbl_scripts and ("CYRILLIC" in lbl_scripts or "GREEK" in lbl_scripts):
            mixed_label = True

    mixed_scripts = mixed_label or ("LATIN" in scripts and ("CYRILLIC" in scripts or "GREEK" in scripts))
    has_confusable_script = "CYRILLIC" in scripts or "GREEK" in scripts
    suspicious = bool(mixed_scripts or decode_error or (has_punycode and has_confusable_script))

    warnings: List[str] = []
    if decode_error:
        warnings.append("Invalid punycode label detected.")
    if mixed_scripts:
        warnings.append(f"Mixed scripts detected ({', '.join(sorted(scripts))}); possible homograph spoof.")
    elif has_punycode and has_confusable_script:
        warnings.append(f"Punycode domain uses confusable script ({', '.join(sorted(scripts))}).")
    elif has_punycode:
        warnings.append("Internationalized punycode domain (xn--).")

    return {
        "suspicious": suspicious,
        "punycode": has_punycode,
        "mixed_scripts": mixed_scripts,
        "display_host": display_host,
        "scripts": sorted(scripts),
        "warning": " ".join(warnings),
    }


# ---------------------------------------------------------------------------
# #263 Navigation Firewall
# ---------------------------------------------------------------------------


def check_navigation_firewall(url: str) -> Tuple[bool, str]:
    """Block dangerous URL schemes, embedded userinfo phishing URLs, and control chars."""
    if not isinstance(url, str) or not url.strip():
        return False, "empty_url"
    if len(url) > MAX_URL_LEN:
        return False, "url_too_long"
    if _CTRL_RE.search(url):
        return False, "control_char"

    stripped = url.strip()
    collapsed_low = _SCHEME_WS_RE.sub("", stripped).lower()
    if collapsed_low.startswith("javascript:"):
        return False, "blocked_scheme_javascript"
    if collapsed_low.startswith("vbscript:"):
        return False, "blocked_scheme_vbscript"
    if collapsed_low.startswith(_DANGEROUS_DATA_PREFIXES):
        return False, "blocked_dangerous_data_url"
    if collapsed_low.startswith("file:"):
        return False, "blocked_scheme_file"

    try:
        parsed = urllib.parse.urlparse(stripped)
    except ValueError:
        return False, "malformed_url"

    scheme = (parsed.scheme or "").lower()
    if scheme in ("http", "https"):
        if parsed.username is not None or parsed.password is not None:
            return False, "embedded_credentials"
        if not parsed.hostname:
            return False, "missing_host"
        return True, "ok"
    if scheme in ("xeno", "about"):
        return True, "ok"
    if scheme == "data":
        if collapsed_low.startswith(_DANGEROUS_DATA_PREFIXES):
            return False, "blocked_dangerous_data_url"
        return True, "ok"
    if not scheme:
        return False, "missing_scheme"
    return False, f"disallowed_scheme:{scheme}"


# ---------------------------------------------------------------------------
# #264 Private Network Access (PNA) Guard
# ---------------------------------------------------------------------------


def _is_private_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_private_ip(ip.ipv4_mapped)
        if ip in ipaddress.IPv6Network("64:ff9b::/96"):
            return True
        if ip in ipaddress.IPv6Network("2002::/16"):
            return True
        if ip in ipaddress.IPv6Network("2001::/32"):
            return True
        return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_reserved)
    # IPv4
    if ip in ipaddress.IPv4Network("100.64.0.0/10"):
        return True
    return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_reserved)


def _is_private_host(host: str) -> bool:
    h = host.rstrip(".").lower().strip("[]")
    if not h:
        return False
    if h in _CLOUD_METADATA_HOSTS:
        return True
    if h == "localhost" or h.endswith(".localhost") or h.endswith(".local"):
        return True
    ip = _parse_ip(h)
    if ip is not None:
        return _is_private_ip(ip)
    return False


def is_private_network_target(url_or_host: str, initiator_origin: str = "") -> bool:
    """Return True if a navigation/fetch targets a private/metadata host from a public/unspecified origin."""
    target_host = _extract_host(url_or_host)
    if not target_host:
        return False
    if not _is_private_host(target_host):
        return False

    # Always block cloud metadata from non-identical origins.
    if target_host in _CLOUD_METADATA_HOSTS:
        return True

    if initiator_origin:
        raw_init = initiator_origin.strip().lower()
        if raw_init.startswith("xeno://"):
            return False
        init_host = _extract_host(raw_init)
        if init_host and _is_private_host(init_host):
            return False
    return True


# ---------------------------------------------------------------------------
# #266 Clipboard Sanitizer & Paste-Jacking Detector
# ---------------------------------------------------------------------------


def sanitize_clipboard_text(text: str) -> Dict[str, Any]:
    """Strip bidi overrides and zero-width chars; flag multi-line shell paste-jacking."""
    raw = str(text or "")
    truncated = len(raw) > MAX_CLIPBOARD_LEN
    if truncated:
        raw = raw[:MAX_CLIPBOARD_LEN]

    out_chars: List[str] = []
    stripped = 0
    for ch in raw:
        if ch in _STRIP_CLIPBOARD_CHARS:
            stripped += 1
        else:
            out_chars.append(ch)
    sanitized = "".join(out_chars)

    warnings: List[str] = []
    if stripped:
        warnings.append(f"Stripped {stripped} hidden bidi/zero-width character(s).")

    paste_jacking = False
    for label, pat in _PASTE_JACK_PATTERNS:
        if pat.search(sanitized):
            paste_jacking = True
            warnings.append(f"Potential paste-jacking pattern detected: {label}.")

    return {
        "sanitized": sanitized,
        "stripped_chars": stripped,
        "paste_jacking": paste_jacking,
        "warnings": warnings,
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# #268 HTTPS-Only Upgrade Planner
# ---------------------------------------------------------------------------


def plan_https_upgrade(url: str, exceptions: Optional[Set[str]] = None) -> Tuple[str, bool]:
    """Upgrade http:// URLs to https:// for non-loopback, non-onion, non-exception hosts."""
    raw = str(url or "").strip()
    if not raw or len(raw) > MAX_URL_LEN or _CTRL_RE.search(raw):
        return raw, False
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw, False
    if parsed.scheme.lower() != "http":
        return raw, False
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host or _is_loopback_host(host) or _is_onion_host(host):
        return raw, False

    if exceptions:
        norm_exc = {e.strip().rstrip(".").lower() for e in exceptions if e and e.strip()}
        if any(host == exc or host.endswith("." + exc) for exc in norm_exc):
            return raw, False

    fmt_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    userinfo = ""
    if parsed.username is not None:
        userinfo = parsed.username
        if parsed.password is not None:
            userinfo += f":{parsed.password}"
        userinfo += "@"
    port = parsed.port
    netloc = f"{userinfo}{fmt_host}:{port}" if (port is not None and port != 80) else f"{userinfo}{fmt_host}"
    upgraded = urllib.parse.urlunsplit(("https", netloc, parsed.path, parsed.query, parsed.fragment))
    return upgraded, True


# ---------------------------------------------------------------------------
# #274 Download Filename Inspector
# ---------------------------------------------------------------------------


def inspect_download_filename(filename: str, mime_type: str = "") -> Dict[str, Any]:
    """Inspect download filename for RTL overrides, double extensions, dangerous exts, and MIME mismatch."""
    raw = str(filename or "")
    if len(raw) > MAX_FILENAME_LEN:
        raw = raw[:MAX_FILENAME_LEN]
    # Use basename splitting on both POSIX and Windows separators.
    base = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    reasons: List[str] = []

    rtl_override = any(ch in _BIDI_OVERRIDE_CHARS for ch in base)
    if rtl_override:
        reasons.append("Contains bidirectional/RTL override control character.")

    clean_for_ext = "".join(ch for ch in base if ch not in _BIDI_OVERRIDE_CHARS).rstrip(". ")
    lower_name = clean_for_ext.lower()
    parts = lower_name.split(".")
    final_ext = f".{parts[-1]}" if len(parts) >= 2 and parts[-1] else ""
    prev_ext = f".{parts[-2]}" if len(parts) >= 3 and parts[-2] else ""

    dangerous_extension = final_ext in _DANGEROUS_EXTS
    if dangerous_extension:
        reasons.append(f"Dangerous executable/script extension: {final_ext}.")

    double_extension = bool(dangerous_extension and prev_ext in _DECOY_EXTS)
    if double_extension:
        reasons.append(f"Suspicious double extension ({prev_ext}{final_ext}).")

    mime_mismatch = False
    norm_mime = str(mime_type or "").split(";", 1)[0].strip().lower()
    expected = _MIME_EXPECTED_EXTS.get(norm_mime)
    if expected and final_ext and final_ext not in expected:
        mime_mismatch = True
        reasons.append(f"MIME type {norm_mime!r} does not match extension {final_ext!r}.")

    if rtl_override or double_extension:
        risk = "high"
    elif dangerous_extension or mime_mismatch:
        risk = "medium" if (mime_mismatch and not dangerous_extension) else "high"
    else:
        risk = "low"

    safe = not (rtl_override or double_extension or dangerous_extension or mime_mismatch)
    return {
        "safe": safe,
        "risk": risk,
        "filename": base,
        "reasons": reasons,
        "double_extension": double_extension,
        "rtl_override": rtl_override,
        "dangerous_extension": dangerous_extension,
        "mime_mismatch": mime_mismatch,
    }


# ---------------------------------------------------------------------------
# #275 Compact Phishing Bloom Filter
# ---------------------------------------------------------------------------


def _fnv1a_64(data: bytes) -> int:
    h = 0xCBF29CE484222325
    for b in data:
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def _bloom_norm_domain(entry: str) -> str:
    line = str(entry or "").strip()
    if not line or line.startswith(("#", "!")):
        return ""
    # Support hosts-file entries like "0.0.0.0 evil.example"
    parts = line.split()
    cand = parts[1] if len(parts) >= 2 and _parse_ip(parts[0]) is not None else parts[0]
    host = _extract_host(cand)
    return host.rstrip(".").lower()


class PhishingBloomFilter:
    """Pure-Python compact Bloom filter using bytearray and k=5 double hashing (FNV-1a + SHA-256)."""

    def __init__(self, num_bits: int = 8192, k: int = 5) -> None:
        bits = max(64, min(MAX_BLOOM_BITS, int(num_bits)))
        hashes = max(1, min(MAX_BLOOM_K, int(k)))
        self.num_bits = bits
        self.k = hashes
        self._bytes = bytearray((bits + 7) // 8)
        self.count = 0

    def _positions(self, domain: str) -> List[int]:
        raw = domain.encode("utf-8", errors="ignore")
        import hashlib

        h1 = _fnv1a_64(raw)
        digest = hashlib.sha256(raw).digest()
        h2 = int.from_bytes(digest[:8], "little") | 1  # odd step for full cycle coverage
        m = self.num_bits
        return [((h1 + i * h2) % m) for i in range(self.k)]

    def add_domain(self, domain: str) -> None:
        norm = _bloom_norm_domain(domain)
        if not norm:
            return
        for pos in self._positions(norm):
            self._bytes[pos >> 3] |= 1 << (pos & 7)
        self.count += 1

    def might_contain(self, domain: str) -> bool:
        norm = _bloom_norm_domain(domain)
        if not norm:
            return False
        for pos in self._positions(norm):
            if not (self._bytes[pos >> 3] & (1 << (pos & 7))):
                return False
        return True

    def load_feed_lines(self, lines: Iterable[str]) -> int:
        added = 0
        for line in lines:
            norm = _bloom_norm_domain(line)
            if not norm:
                continue
            self.add_domain(norm)
            added += 1
        return added

    def to_bytes(self) -> bytes:
        return _BLOOM_HEADER.pack(_BLOOM_MAGIC, self.num_bits, self.k, self.count) + bytes(self._bytes)

    @classmethod
    def from_bytes(cls, data: bytes) -> "PhishingBloomFilter":
        if len(data) < _BLOOM_HEADER.size:
            raise ValueError("Truncated PhishingBloomFilter header")
        magic, num_bits, k, count = _BLOOM_HEADER.unpack_from(data, 0)
        if magic != _BLOOM_MAGIC:
            raise ValueError(f"Invalid PhishingBloomFilter magic: {magic!r}")
        if not (64 <= num_bits <= MAX_BLOOM_BITS) or not (1 <= k <= MAX_BLOOM_K):
            raise ValueError("Invalid PhishingBloomFilter parameters")
        expected_len = (num_bits + 7) // 8
        payload = data[_BLOOM_HEADER.size :]
        if len(payload) != expected_len:
            raise ValueError(f"Bloom bitmap length mismatch: {len(payload)} != {expected_len}")
        bf = cls(num_bits=num_bits, k=k)
        bf._bytes[:] = payload
        bf.count = count
        return bf

    def save(self, path: str) -> None:
        target = os.path.abspath(path)
        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)
        blob = self.to_bytes()
        fd, tmp_path = tempfile.mkstemp(prefix=".xeno_bf_", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(blob)
            os.replace(tmp_path, target)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    @classmethod
    def load(cls, path: str) -> "PhishingBloomFilter":
        with open(os.path.abspath(path), "rb") as fh:
            data = fh.read(_BLOOM_HEADER.size + (MAX_BLOOM_BITS // 8) + 1)
        return cls.from_bytes(data)


# ---------------------------------------------------------------------------
# #280 Secret Redactor
# ---------------------------------------------------------------------------


def redact_secrets(text: str) -> Tuple[str, int]:
    """Redact common API tokens, PEM private keys, Bearer headers, and password params."""
    out = str(text or "")
    if len(out) > MAX_REDACT_LEN:
        out = out[:MAX_REDACT_LEN]
    total = 0
    for _name, pattern, repl in _SECRET_PATTERNS:
        out, n = pattern.subn(repl, out)
        total += n
    return out, total


# ---------------------------------------------------------------------------
# v8.2 (#75 & #271) Streaming File Hashes & Constant-Time Checksum Verifier
# ---------------------------------------------------------------------------

_HASH_CHUNK_SIZE = 65536
_HEX_RE = re.compile(r"^[0-9a-f]+$")


def compute_file_hashes(path: Union[str, Path]) -> Dict[str, str]:
    """Compute streaming SHA-256, SHA-512, and size_bytes for a file (64 KiB chunks)."""
    target = Path(os.path.abspath(str(path)))
    sha256_h = hashlib.sha256()
    sha512_h = hashlib.sha512()
    total = 0
    with target.open("rb") as fh:
        while True:
            chunk = fh.read(_HASH_CHUNK_SIZE)
            if not chunk:
                break
            sha256_h.update(chunk)
            sha512_h.update(chunk)
            total += len(chunk)
    return {
        "sha256": sha256_h.hexdigest(),
        "sha512": sha512_h.hexdigest(),
        "size_bytes": str(total),
    }


def verify_file_checksum(path: Union[str, Path], expected: str) -> Dict[str, Any]:
    """Verify a file checksum (auto-detects SHA-256/SHA-512) using constant-time comparison."""
    raw = str(expected or "").strip().lower()
    for prefix in ("sha256:", "sha512:"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):].strip()
            break
    if not _HEX_RE.match(raw):
        raise ValueError("Expected checksum must be hexadecimal SHA-256 (64) or SHA-512 (128) chars")
    if len(raw) == 64:
        algo = "sha256"
    elif len(raw) == 128:
        algo = "sha512"
    else:
        raise ValueError(f"Unsupported checksum length {len(raw)} (expected 64 for SHA-256 or 128 for SHA-512)")

    hashes = compute_file_hashes(path)
    actual = hashes[algo]
    valid = hmac.compare_digest(actual.encode("ascii"), raw.encode("ascii"))
    return {
        "valid": valid,
        "algorithm": algo,
        "expected": raw,
        "actual": actual,
        "size_bytes": int(hashes["size_bytes"]),
    }


# ---------------------------------------------------------------------------
# v10 (#79 & #287) Phishing Allowlist Store & Bounded HTTP Stream Reader
# ---------------------------------------------------------------------------

_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_link_or_reparse(path: Path) -> bool:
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


class PhishingAllowlistStore:
    """Persisted domain false-positive allowlist with local telemetry and atomic ``.bak`` writes."""

    def __init__(self, path: Union[str, os.PathLike[str]]) -> None:
        raw = os.fspath(path)
        if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
            raise ValueError("Allowlist store path must be non-empty")
        self.path = os.path.abspath(raw)
        self.bak_path = f"{self.path}.bak"
        self._lock = threading.Lock()
        self._domains: Dict[str, Dict[str, Any]] = {}
        self._fp_reports_total = 0
        self._fp_by_domain: Dict[str, int] = {}
        if os.path.exists(self.path):
            self.load()

    @staticmethod
    def _norm_domain(url_or_domain: str) -> str:
        raw = str(url_or_domain or "").strip()
        if not raw or len(raw) > MAX_URL_LEN or _CTRL_RE.search(raw):
            raise ValueError(f"Invalid domain or URL: {url_or_domain!r}")
        host = _extract_host(raw)
        if not host or len(host) > MAX_HOST_LEN or _CTRL_RE.search(host) or " " in host:
            raise ValueError(f"Invalid domain or URL: {url_or_domain!r}")
        return host

    def _backup_existing_locked(self) -> None:
        src = Path(self.path)
        bak = Path(self.bak_path)
        if _is_link_or_reparse(src) or _is_link_or_reparse(bak):
            raise ValueError("Refusing symlink or reparse point in PhishingAllowlistStore")
        if src.is_file():
            shutil.copy2(str(src), str(bak))

    def load(self) -> None:
        with self._lock:
            target = Path(self.path)
            if _is_link_or_reparse(target):
                raise ValueError(f"Refusing symlink or reparse point: {target}")
            if not target.is_file():
                return
            try:
                data = json.loads(target.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("Allowlist JSON root must be an object")
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                try:
                    self._backup_existing_locked()
                except Exception:
                    pass
                raise ValueError(f"Corrupt phishing allowlist file backed up to .bak: {exc}") from exc

            raw_domains = data.get("domains", {})
            raw_fp = data.get("fp_by_domain", {})
            total = data.get("fp_reports_total", 0)
            if not isinstance(raw_domains, dict) or not isinstance(raw_fp, dict):
                try:
                    self._backup_existing_locked()
                except Exception:
                    pass
                raise ValueError("Corrupt phishing allowlist schema; backed up to .bak")

            self._domains = {
                str(k).lower(): dict(v) for k, v in raw_domains.items() if isinstance(v, dict)
            }
            self._fp_by_domain = {
                str(k).lower(): max(0, int(v))
                for k, v in raw_fp.items()
                if not isinstance(v, bool) and isinstance(v, int)
            }
            self._fp_reports_total = max(
                int(total) if not isinstance(total, bool) and isinstance(total, int) else 0,
                sum(self._fp_by_domain.values()),
            )

    def save(self) -> None:
        with self._lock:
            target = Path(self.path)
            if _is_link_or_reparse(target):
                raise ValueError(f"Refusing symlink or reparse point: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file():
                self._backup_existing_locked()
            payload = {
                "version": 1,
                "domains": self._domains,
                "fp_reports_total": self._fp_reports_total,
                "fp_by_domain": self._fp_by_domain,
            }
            blob = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
            fd, tmp_path = tempfile.mkstemp(prefix=".xeno_allow_", suffix=".tmp", dir=str(target.parent))
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(blob)
                    fh.flush()
                    try:
                        os.fsync(fh.fileno())
                    except OSError:
                        pass
                if _is_link_or_reparse(target):
                    raise ValueError(f"Refusing symlink target on replace: {target}")
                os.replace(tmp_path, str(target))
            except Exception:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise

    def add(
        self,
        url_or_domain: str,
        reason: str = "false_positive",
        *,
        include_subdomains: bool = False,
        record_fp: bool = True,
    ) -> Dict[str, Any]:
        domain = self._norm_domain(url_or_domain)
        now = time.time()
        clean_reason = str(reason or "false_positive").strip()[:256]
        with self._lock:
            rec = self._domains.get(domain)
            if rec is None:
                rec = {
                    "domain": domain,
                    "reason": clean_reason,
                    "include_subdomains": bool(include_subdomains),
                    "added_ts": now,
                    "last_reported_ts": now,
                    "fp_count": 0,
                }
                self._domains[domain] = rec
            else:
                rec["reason"] = clean_reason
                rec["include_subdomains"] = bool(include_subdomains)
                rec["last_reported_ts"] = now
            if record_fp:
                rec["fp_count"] = int(rec.get("fp_count", 0)) + 1
                self._fp_by_domain[domain] = self._fp_by_domain.get(domain, 0) + 1
                self._fp_reports_total += 1
            snapshot = dict(rec)
        self.save()
        return snapshot

    def remove(self, url_or_domain: str) -> bool:
        try:
            domain = self._norm_domain(url_or_domain)
        except ValueError:
            return False
        with self._lock:
            if domain not in self._domains:
                return False
            del self._domains[domain]
        self.save()
        return True

    def record_false_positive(self, url_or_domain: str) -> Dict[str, Any]:
        domain = self._norm_domain(url_or_domain)
        now = time.time()
        with self._lock:
            self._fp_by_domain[domain] = self._fp_by_domain.get(domain, 0) + 1
            self._fp_reports_total += 1
            if domain in self._domains:
                self._domains[domain]["fp_count"] = int(self._domains[domain].get("fp_count", 0)) + 1
                self._domains[domain]["last_reported_ts"] = now
            result = {
                "domain": domain,
                "domain_fp_count": self._fp_by_domain[domain],
                "fp_reports_total": self._fp_reports_total,
            }
        self.save()
        return result

    def is_allowed(self, url_or_domain: str) -> bool:
        try:
            domain = self._norm_domain(url_or_domain)
        except ValueError:
            return False
        with self._lock:
            if domain in self._domains:
                return True
            for allowed, rec in self._domains.items():
                if rec.get("include_subdomains") and domain.endswith("." + allowed):
                    return True
        return False

    def list_domains(self) -> List[Dict[str, Any]]:
        with self._lock:
            out = [dict(v) for v in self._domains.values()]
        out.sort(key=lambda r: str(r.get("domain", "")))
        return out

    def telemetry(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "fp_reports_total": self._fp_reports_total,
                "allowlisted_count": len(self._domains),
                "by_domain": dict(sorted(self._fp_by_domain.items())),
            }


def _try_set_response_timeout(response: Any, timeout_s: float) -> None:
    """Best-effort per-chunk socket timeout without failing on generic file-like objects."""
    for chain in (
        ("fp", "raw", "_sock"),
        ("raw", "_sock"),
        ("_fp",),
    ):
        obj: Any = response
        for attr in chain:
            obj = getattr(obj, attr, None)
            if obj is None:
                break
        if obj is not None and callable(getattr(obj, "settimeout", None)):
            try:
                obj.settimeout(timeout_s)
                return
            except OSError:
                return


def read_http_stream_bounded(
    response: Any,
    max_bytes: int = 5 * 1024 * 1024,
    chunk_size: int = 16384,
    chunk_timeout_s: float = 10.0,
) -> bytes:
    """Read an HTTP response stream in bounded chunks, raising immediately on cap or timeout."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0:
        raise ValueError(f"max_bytes must be a non-negative integer, got {max_bytes!r}")
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError(f"chunk_size must be a positive integer, got {chunk_size!r}")
    if isinstance(chunk_timeout_s, bool) or not isinstance(chunk_timeout_s, (int, float)):
        raise ValueError("chunk_timeout_s must be a positive finite number")
    timeout_s = float(chunk_timeout_s)
    if not math.isfinite(timeout_s) or timeout_s <= 0.0:
        raise ValueError("chunk_timeout_s must be a positive finite number")

    # Early fail-closed check on declared Content-Length header.
    raw_cl: Optional[str] = None
    headers = getattr(response, "headers", None)
    if headers is not None and callable(getattr(headers, "get", None)):
        val = headers.get("Content-Length") or headers.get("content-length")
        if val is not None:
            raw_cl = str(val).strip()
    elif callable(getattr(response, "getheader", None)):
        val = response.getheader("Content-Length")
        if val is not None:
            raw_cl = str(val).strip()
    if raw_cl is not None and raw_cl.isdigit() and int(raw_cl) > max_bytes:
        raise ValueError(f"Content-Length {raw_cl} exceeds max_bytes {max_bytes}")

    _try_set_response_timeout(response, timeout_s)
    buf = bytearray()
    total = 0
    while True:
        remaining = max_bytes - total
        to_read = min(chunk_size, remaining + 1)
        t0 = time.monotonic()
        try:
            chunk = response.read(to_read)
        except TimeoutError:
            raise
        except OSError as exc:
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                raise TimeoutError(f"HTTP stream chunk read timed out after {timeout_s}s") from exc
            raise
        elapsed = time.monotonic() - t0
        if elapsed > timeout_s:
            raise TimeoutError(f"HTTP stream chunk read exceeded {timeout_s}s ({elapsed:.3f}s)")
        if not chunk:
            break
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise ValueError(f"Expected bytes chunk from response.read(), got {type(chunk).__name__}")
        chunk_len = len(chunk)
        total += chunk_len
        if total > max_bytes:
            raise ValueError(f"HTTP response body exceeded max_bytes ({max_bytes})")
        buf.extend(chunk)
    return bytes(buf)
