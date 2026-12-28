"""Encrypted local password vault, strong password generator, and autofill helper.

Uses Windows DPAPI (``crypt32.CryptProtectData`` / ``CryptUnprotectData``) on Windows
so credentials are bound to the current Windows user account without storing a master
key on disk. On Linux/macOS, falls back to an authenticated PBKDF2-HMAC-SHA256 +
SHA-256 CTR + HMAC-SHA256 scheme using a per-profile ``0600`` key file.

Zero third-party dependencies (Python stdlib + Win32 ctypes only).
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import os
import re
import secrets
import string
import sys
import tempfile
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional

VAULT_FILENAME = "passwords.vault.json"
KEY_FILENAME = "vault.key"
_DPAPI_ENTROPY = b"XENO-Browser-Vault-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalize_vault_origin(url: str) -> str:
    """Return canonical ``scheme://host[:port]`` for an http(s) URL, else raise ValueError."""
    raw = str(url or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError("Invalid origin URL")
    parsed = urllib.parse.urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError("Only http:// and https:// origins are supported in the vault")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("Origin URL must include a hostname")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid port in origin URL") from exc
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def generate_strong_password(length: int = 20, *, symbols: bool = True) -> str:
    """Generate a cryptographically random password guaranteeing character-class coverage."""
    n = max(8, min(128, int(length)))
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    syms = "!@#$%^&*()-_=+[]{}:;,.?"
    pools = [upper, lower, digits] + ([syms] if symbols else [])
    alphabet = "".join(pools)
    chars = [secrets.choice(pool) for pool in pools]
    while len(chars) < n:
        chars.append(secrets.choice(alphabet))
    # Fisher-Yates shuffle using CSPRNG
    for i in range(len(chars) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        chars[i], chars[j] = chars[j], chars[i]
    return "".join(chars)


def build_autofill_login_js(username: str, password: str) -> str:
    """Build safe JS that fills visible login fields using the native value setter."""
    u_json = json.dumps(str(username or "")).replace("<", "\\u003c")
    p_json = json.dumps(str(password or "")).replace("<", "\\u003c")
    return (
        "(() => {"
        f"const u = {u_json}; const p = {p_json};"
        "const isVis = (el) => { if (!el) return false; const r = el.getBoundingClientRect();"
        " return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'; };"
        "const setVal = (el, val) => {"
        " const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');"
        " if (desc && desc.set) desc.set.call(el, val); else el.value = val;"
        " el.dispatchEvent(new Event('input', {bubbles: true}));"
        " el.dispatchEvent(new Event('change', {bubbles: true}));"
        "};"
        "const pwInputs = Array.from(document.querySelectorAll('input[type=\"password\"]')).filter(isVis);"
        "let filledPass = false; let filledUser = false;"
        "if (pwInputs.length > 0) {"
        " const pw = pwInputs[0]; setVal(pw, p); filledPass = true;"
        " const scope = pw.form || document;"
        " const cands = Array.from(scope.querySelectorAll('input[type=\"email\"],input[type=\"text\"],input:not([type])')).filter(isVis);"
        " const before = cands.filter(el => (el.compareDocumentPosition(pw) & Node.DOCUMENT_POSITION_FOLLOWING));"
        " const userEl = before.length > 0 ? before[before.length - 1] : (cands.length > 0 ? cands[0] : null);"
        " if (userEl) { setVal(userEl, u); filledUser = true; }"
        "}"
        "return JSON.stringify({filled_user: filledUser, filled_pass: filledPass});"
        "})()"
    )


def _atomic_write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_vault_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _dpapi_protect(plaintext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("DPAPI is only available on Windows")
    import ctypes.wintypes as wt

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    in_blob = DATA_BLOB(len(plaintext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = DATA_BLOB(len(_DPAPI_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "XENO-Browser Vault",
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptProtectData failed (winerr={ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("DPAPI is only available on Windows")
    import ctypes.wintypes as wt

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    in_blob = DATA_BLOB(len(ciphertext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = DATA_BLOB(len(_DPAPI_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptUnprotectData failed (winerr={ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _ctr_keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest())
        counter += 1
    return bytes(out[:length])


def _derive_posix_keys(master: bytes, salt: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", master, salt, 100_000, dklen=64)
    return dk[:32], dk[32:]


def _hmac_ctr_encrypt(master: bytes, plaintext: bytes) -> bytes:
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    enc_key, mac_key = _derive_posix_keys(master, salt)
    ks = _ctr_keystream(enc_key, nonce, len(plaintext))
    ct = bytes(a ^ b for a, b in zip(plaintext, ks))
    tag = hmac.new(mac_key, salt + nonce + ct, hashlib.sha256).digest()
    return salt + nonce + tag + ct


def _hmac_ctr_decrypt(master: bytes, blob: bytes) -> bytes:
    if len(blob) < 64:
        raise ValueError("Corrupted vault ciphertext")
    salt, nonce, tag, ct = blob[:16], blob[16:32], blob[32:64], blob[64:]
    enc_key, mac_key = _derive_posix_keys(master, salt)
    expected = hmac.new(mac_key, salt + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Vault authentication tag mismatch")
    ks = _ctr_keystream(enc_key, nonce, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks))


class PasswordVault:
    """Profile-scoped encrypted credential store (DPAPI on Windows, HMAC-CTR on POSIX)."""

    def __init__(self, profile_dir: str) -> None:
        self.profile_dir = os.path.abspath(profile_dir)
        self.vault_path = os.path.join(self.profile_dir, VAULT_FILENAME)
        self.key_path = os.path.join(self.profile_dir, KEY_FILENAME)
        self._use_dpapi = sys.platform == "win32"

    @property
    def backend_name(self) -> str:
        return "dpapi" if self._use_dpapi else "hmac-ctr"

    def _get_or_create_posix_key(self) -> bytes:
        os.makedirs(self.profile_dir, exist_ok=True)
        if os.path.isfile(self.key_path):
            with open(self.key_path, "rb") as fh:
                data = fh.read()
            if len(data) == 32:
                return data
        key = secrets.token_bytes(32)
        fd, tmp_path = tempfile.mkstemp(prefix=".xeno_vkey_", dir=self.profile_dir)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(key)
            if sys.platform != "win32":
                try:
                    os.chmod(tmp_path, 0o600)
                except OSError:
                    pass
            os.replace(tmp_path, self.key_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return key

    def _encrypt(self, plaintext: str) -> Dict[str, str]:
        raw = plaintext.encode("utf-8")
        if self._use_dpapi:
            ct = _dpapi_protect(raw)
            return {"scheme": "dpapi", "blob": base64.b64encode(ct).decode("ascii")}
        master = self._get_or_create_posix_key()
        ct = _hmac_ctr_encrypt(master, raw)
        return {"scheme": "hmac-ctr", "blob": base64.b64encode(ct).decode("ascii")}

    def _decrypt(self, scheme: str, blob_b64: str) -> str:
        blob = base64.b64decode(blob_b64.encode("ascii"))
        if scheme == "dpapi":
            return _dpapi_unprotect(blob).decode("utf-8")
        if scheme == "hmac-ctr":
            master = self._get_or_create_posix_key()
            return _hmac_ctr_decrypt(master, blob).decode("utf-8")
        raise ValueError(f"Unsupported vault encryption scheme: {scheme!r}")

    def _load_raw(self) -> List[Dict[str, Any]]:
        if not os.path.isfile(self.vault_path):
            return []
        try:
            with open(self.vault_path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            entries = doc.get("entries", []) if isinstance(doc, dict) else []
            return [e for e in entries if isinstance(e, dict)]
        except Exception:
            return []

    def _save_raw(self, entries: List[Dict[str, Any]]) -> None:
        _atomic_write_json(self.vault_path, {"version": 1, "entries": entries})

    def save_credential(self, origin: str, username: str, password: str) -> Dict[str, Any]:
        norm_origin = normalize_vault_origin(origin)
        user_clean = str(username or "").strip()
        if not user_clean or _CTRL_RE.search(user_clean):
            raise ValueError("Username must be non-empty and free of control characters")
        if not password:
            raise ValueError("Password must be non-empty")

        enc = self._encrypt(password)
        now_ts = time.time()
        entries = self._load_raw()
        found: Optional[Dict[str, Any]] = None
        for e in entries:
            if e.get("origin") == norm_origin and e.get("username") == user_clean:
                found = e
                break
        if found is not None:
            found["scheme"] = enc["scheme"]
            found["blob"] = enc["blob"]
            found["updated_ts"] = now_ts
            rec = found
        else:
            rec = {
                "id": uuid.uuid4().hex,
                "origin": norm_origin,
                "username": user_clean,
                "scheme": enc["scheme"],
                "blob": enc["blob"],
                "updated_ts": now_ts,
            }
            entries.append(rec)
        self._save_raw(entries)
        return {
            "id": str(rec["id"]),
            "origin": str(rec["origin"]),
            "username": str(rec["username"]),
            "updated_ts": float(rec["updated_ts"]),
        }

    def list_credentials(self, query: str = "") -> List[Dict[str, Any]]:
        q = str(query or "").strip().lower()
        out: List[Dict[str, Any]] = []
        for e in self._load_raw():
            origin = str(e.get("origin") or "")
            user = str(e.get("username") or "")
            if q and q not in origin.lower() and q not in user.lower():
                continue
            out.append(
                {
                    "id": str(e.get("id") or ""),
                    "origin": origin,
                    "username": user,
                    "updated_ts": float(e.get("updated_ts") or 0.0),
                }
            )
        out.sort(key=lambda r: r["updated_ts"], reverse=True)
        return out

    def find_for_origin(self, url: str) -> List[Dict[str, Any]]:
        try:
            target = normalize_vault_origin(url)
        except ValueError:
            return []
        return [r for r in self.list_credentials() if r["origin"] == target]

    def get_password(self, entry_id: str) -> Optional[str]:
        target_id = str(entry_id or "").strip()
        if not target_id:
            return None
        for e in self._load_raw():
            if str(e.get("id") or "") == target_id:
                return self._decrypt(str(e.get("scheme") or ""), str(e.get("blob") or ""))
        return None

    def delete_credential(self, entry_id: str) -> bool:
        target_id = str(entry_id or "").strip()
        if not target_id:
            return False
        entries = self._load_raw()
        kept = [e for e in entries if str(e.get("id") or "") != target_id]
        if len(kept) == len(entries):
            return False
        self._save_raw(kept)
        return True

    def clear(self) -> None:
        self._save_raw([])
