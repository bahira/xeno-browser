"""Encrypted local password vault, strong password generator, and autofill helper.

Uses Windows DPAPI (``crypt32.CryptProtectData`` / ``CryptUnprotectData``) on Windows
so credentials are bound to the current Windows user account without storing a master
key on disk. On Linux/macOS, falls back to an authenticated PBKDF2-HMAC-SHA256 +
SHA-256 CTR + HMAC-SHA256 scheme using a per-profile ``0600`` key file.

Zero third-party dependencies (Python stdlib + Win32 ctypes only).
"""

from __future__ import annotations

import base64
import contextlib
import csv
import ctypes
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import shutil
import stat
import string
import sys
import tempfile
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

VAULT_FILENAME = "passwords.vault.json"
SECURE_NOTES_FILENAME = "secure_notes.vault.json"
RECOVERY_CODES_FILENAME = "recovery_codes.vault.json"
KEY_FILENAME = "vault.key"
LOCK_FILENAME = ".passwords.vault.lock"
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


def build_autofill_login_js(username: str, password: str, expected_origin: str) -> str:
    """Build safe JS that verifies origin, blocks hidden honeypots/ambiguous forms, and fills login fields."""
    norm_origin = normalize_vault_origin(expected_origin)
    u_json = json.dumps(str(username or "")).replace("<", "\\u003c")
    p_json = json.dumps(str(password or "")).replace("<", "\\u003c")
    o_json = json.dumps(norm_origin).replace("<", "\\u003c")
    return (
        "(() => {"
        f"const expected = {o_json};"
        "if (window.location.origin !== expected) {"
        " return JSON.stringify({filled_user: false, filled_pass: false, reason: 'origin_mismatch'});"
        "}"
        f"const u = {u_json}; const p = {p_json};"
        "const isVis = (el) => {"
        " if (!el || el.isConnected === false) return false;"
        " let cur = el;"
        " while (cur && cur.nodeType === 1) {"
        "  const acs = getComputedStyle(cur);"
        "  if (acs.display === 'none' || acs.visibility === 'hidden' || acs.visibility === 'collapse') return false;"
        "  const op = parseFloat(acs.opacity);"
        "  if (!Number.isFinite(op) || op <= 0) return false;"
        "  cur = cur.parentElement;"
        " }"
        " const cs = getComputedStyle(el);"
        " if (cs.pointerEvents === 'none') return false;"
        " if (cs.clip && cs.clip !== 'auto' && /^rect\\(\\s*0(px)?[ ,]+0(px)?[ ,]+0(px)?[ ,]+0(px)?\\s*\\)$/i.test(cs.clip)) return false;"
        " if (cs.clipPath && cs.clipPath !== 'none' && /^(inset\\(\\s*(50%|100%)|circle\\(\\s*0|polygon\\(\\s*0)/i.test(cs.clipPath)) return false;"
        " const r = el.getBoundingClientRect();"
        " if (!(r.width > 0 && r.height > 0)) return false;"
        " const vw = window.innerWidth || (document.documentElement && document.documentElement.clientWidth) || 0;"
        " const vh = window.innerHeight || (document.documentElement && document.documentElement.clientHeight) || 0;"
        " if (vw > 0 && vh > 0 && (r.right <= 0 || r.bottom <= 0 || r.left >= vw || r.top >= vh)) return false;"
        " return true;"
        "};"
        "const setVal = (el, val) => {"
        " const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');"
        " if (desc && desc.set) desc.set.call(el, val); else el.value = val;"
        " el.dispatchEvent(new Event('input', {bubbles: true}));"
        " el.dispatchEvent(new Event('change', {bubbles: true}));"
        "};"
        "const pwInputs = Array.from(document.querySelectorAll('input[type=\"password\"]')).filter(isVis);"
        "if (pwInputs.length === 0) {"
        " return JSON.stringify({filled_user: false, filled_pass: false, reason: 'no_password_field'});"
        "}"
        "const forms = new Set(pwInputs.map(el => el.form || null));"
        "if (forms.size > 1) {"
        " return JSON.stringify({filled_user: false, filled_pass: false, reason: 'ambiguous_forms'});"
        "}"
        "const pw = pwInputs[0];"
        "if (!pw.form) {"
        " const distinctPwCount = pwInputs.length;"
        " if (distinctPwCount > 1) return JSON.stringify({filled_user: false, filled_pass: false, reason: 'ambiguous_forms'});"
        "}"
        "let filledPass = false; let filledUser = false;"
        "setVal(pw, p); filledPass = true;"
        "if (pw.form) {"
        " const cands = Array.from(pw.form.querySelectorAll('input[type=\"email\"],input[type=\"text\"],input:not([type])')).filter(isVis);"
        " const before = cands.filter(el => (el.compareDocumentPosition(pw) & Node.DOCUMENT_POSITION_FOLLOWING));"
        " const userEl = before.length > 0 ? before[before.length - 1] : (cands.length > 0 ? cands[0] : null);"
        " if (userEl) { setVal(userEl, u); filledUser = true; }"
        "}"
        "return JSON.stringify({filled_user: filledUser, filled_pass: filledPass});"
        "})()"
    )


def _chmod_600(path: str) -> None:
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _backup_corrupt_file(path: str) -> str:
    base = f"{path}.corrupt.{int(time.time())}.bak"
    bak_path = base
    seq = 1
    while os.path.exists(bak_path):
        bak_path = f"{path}.corrupt.{int(time.time())}.{seq}.bak"
        seq += 1
    shutil.copyfile(path, bak_path)
    _chmod_600(bak_path)
    return bak_path


@contextlib.contextmanager
def _vault_file_lock(lock_path: str) -> Iterator[None]:
    parent = os.path.dirname(os.path.abspath(lock_path))
    os.makedirs(parent, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR
    fd = os.open(lock_path, flags, 0o600)
    try:
        if sys.platform == "win32":
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _atomic_write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_vault_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        _chmod_600(tmp_path)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _canonical_aad(version: int, scheme: str, origin: str, username: str) -> bytes:
    parts = (
        str(version).encode("ascii"),
        str(scheme).encode("utf-8"),
        str(origin).encode("utf-8"),
        str(username).encode("utf-8"),
    )
    out = bytearray(b"XENO-VAULT-AAD")
    for part in parts:
        out.extend(len(part).to_bytes(4, "big"))
        out.extend(part)
    return bytes(out)


def _dpapi_protect(plaintext: bytes, entropy: Optional[bytes] = None) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("DPAPI is only available on Windows")
    import ctypes.wintypes as wt

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    ent = _DPAPI_ENTROPY if entropy is None else entropy
    in_buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    ent_buf = ctypes.create_string_buffer(ent, len(ent))
    in_blob = DATA_BLOB(len(plaintext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = DATA_BLOB(len(ent), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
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


def _dpapi_unprotect(ciphertext: bytes, entropy: Optional[bytes] = None) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("DPAPI is only available on Windows")
    import ctypes.wintypes as wt

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    ent = _DPAPI_ENTROPY if entropy is None else entropy
    in_buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    ent_buf = ctypes.create_string_buffer(ent, len(ent))
    in_blob = DATA_BLOB(len(ciphertext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = DATA_BLOB(len(ent), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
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


def _hmac_ctr_encrypt(master: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    enc_key, mac_key = _derive_posix_keys(master, salt)
    ks = _ctr_keystream(enc_key, nonce, len(plaintext))
    ct = bytes(a ^ b for a, b in zip(plaintext, ks))
    tag = hmac.new(mac_key, aad + salt + nonce + ct, hashlib.sha256).digest()
    return salt + nonce + tag + ct


def _hmac_ctr_decrypt(master: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    if len(blob) < 64:
        raise ValueError("Corrupted vault ciphertext")
    salt, nonce, tag, ct = blob[:16], blob[16:32], blob[32:64], blob[64:]
    enc_key, mac_key = _derive_posix_keys(master, salt)
    expected = hmac.new(mac_key, aad + salt + nonce + ct, hashlib.sha256).digest()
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
        self.lock_path = os.path.join(self.profile_dir, LOCK_FILENAME)
        self._use_dpapi = sys.platform == "win32"

    @property
    def backend_name(self) -> str:
        return "dpapi" if self._use_dpapi else "hmac-ctr"

    def _get_or_create_posix_key_locked(self) -> bytes:
        os.makedirs(self.profile_dir, exist_ok=True)
        if os.path.lexists(self.key_path):
            st = os.lstat(self.key_path)
            if not stat.S_ISREG(st.st_mode):
                raise ValueError("Vault key path is not a regular file")
            if sys.platform != "win32" and (stat.S_IMODE(st.st_mode) & 0o077) != 0:
                raise PermissionError(
                    f"Vault key permissions too open ({oct(stat.S_IMODE(st.st_mode))}); expected 0o600"
                )
            with open(self.key_path, "rb") as fh:
                data = fh.read()
            if len(data) != 32:
                bak = _backup_corrupt_file(self.key_path)
                raise ValueError(
                    f"Corrupted vault key (expected 32 bytes, got {len(data)}); backed up to {bak}"
                )
            return data
        key = secrets.token_bytes(32)
        fd, tmp_path = tempfile.mkstemp(prefix=".xeno_vkey_", dir=self.profile_dir)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(key)
                fh.flush()
                os.fsync(fh.fileno())
            _chmod_600(tmp_path)
            os.replace(tmp_path, self.key_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return key

    def _get_or_create_posix_key(self) -> bytes:
        with _vault_file_lock(self.lock_path):
            return self._get_or_create_posix_key_locked()

    def _encrypt_locked(self, plaintext: str, origin: str, username: str) -> Dict[str, Any]:
        raw = plaintext.encode("utf-8")
        scheme = "dpapi" if self._use_dpapi else "hmac-ctr"
        aad = _canonical_aad(2, scheme, origin, username)
        if self._use_dpapi:
            ent = hashlib.sha256(_DPAPI_ENTROPY + aad).digest()
            ct = _dpapi_protect(raw, entropy=ent)
            return {"scheme": scheme, "aad_v": 2, "blob": base64.b64encode(ct).decode("ascii")}
        master = self._get_or_create_posix_key_locked()
        ct = _hmac_ctr_encrypt(master, raw, aad=aad)
        return {"scheme": scheme, "aad_v": 2, "blob": base64.b64encode(ct).decode("ascii")}

    def _decrypt_locked(
        self,
        scheme: str,
        blob_b64: str,
        origin: str,
        username: str,
        aad_v: Any,
    ) -> str:
        if not blob_b64:
            raise ValueError("Missing vault ciphertext")
        try:
            blob = base64.b64decode(blob_b64.encode("ascii"), validate=True)
        except Exception as exc:
            raise ValueError("Malformed vault ciphertext encoding") from exc
        if aad_v == 2:
            aad = _canonical_aad(2, scheme, origin, username)
            if scheme == "dpapi":
                ent = hashlib.sha256(_DPAPI_ENTROPY + aad).digest()
                try:
                    return _dpapi_unprotect(blob, entropy=ent).decode("utf-8")
                except OSError as exc:
                    raise ValueError("Vault authentication failed (DPAPI AAD mismatch or corrupt blob)") from exc
            if scheme == "hmac-ctr":
                master = self._get_or_create_posix_key_locked()
                return _hmac_ctr_decrypt(master, blob, aad=aad).decode("utf-8")
            raise ValueError(f"Unsupported vault encryption scheme: {scheme!r}")
        if aad_v in (None, 1):
            if scheme == "dpapi":
                try:
                    return _dpapi_unprotect(blob, entropy=_DPAPI_ENTROPY).decode("utf-8")
                except OSError as exc:
                    raise ValueError("Vault authentication failed (DPAPI decrypt error or downgrade attempt)") from exc
            if scheme == "hmac-ctr":
                master = self._get_or_create_posix_key_locked()
                return _hmac_ctr_decrypt(master, blob, aad=b"").decode("utf-8")
            raise ValueError(f"Unsupported vault encryption scheme: {scheme!r}")
        raise ValueError(f"Unsupported vault AAD version: {aad_v!r}")

    def _load_raw_locked(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.vault_path):
            return []
        try:
            with open(self.vault_path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except Exception as exc:
            bak = _backup_corrupt_file(self.vault_path)
            raise ValueError(f"Corrupted password vault JSON (backed up to {bak}): {exc}") from exc
        if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
            bak = _backup_corrupt_file(self.vault_path)
            raise ValueError(f"Invalid password vault schema (backed up to {bak})")
        entries = doc["entries"]
        if any(not isinstance(e, dict) for e in entries):
            bak = _backup_corrupt_file(self.vault_path)
            raise ValueError(f"Invalid password vault entry type (backed up to {bak})")
        return [dict(e) for e in entries]

    def _load_raw(self) -> List[Dict[str, Any]]:
        with _vault_file_lock(self.lock_path):
            return self._load_raw_locked()

    def _save_raw_locked(self, entries: List[Dict[str, Any]]) -> None:
        _atomic_write_json(self.vault_path, {"version": 2, "entries": entries})

    def _save_raw(self, entries: List[Dict[str, Any]]) -> None:
        with _vault_file_lock(self.lock_path):
            self._save_raw_locked(entries)

    def save_credential(self, origin: str, username: str, password: str) -> Dict[str, Any]:
        norm_origin = normalize_vault_origin(origin)
        user_clean = str(username or "").strip()
        if not user_clean or _CTRL_RE.search(user_clean):
            raise ValueError("Username must be non-empty and free of control characters")
        if not password:
            raise ValueError("Password must be non-empty")

        with _vault_file_lock(self.lock_path):
            entries = self._load_raw_locked()
            enc = self._encrypt_locked(password, norm_origin, user_clean)
            now_ts = time.time()
            found: Optional[Dict[str, Any]] = None
            for e in entries:
                if e.get("origin") == norm_origin and e.get("username") == user_clean:
                    found = e
                    break
            if found is not None:
                found["scheme"] = enc["scheme"]
                found["aad_v"] = enc["aad_v"]
                found["blob"] = enc["blob"]
                found["updated_ts"] = now_ts
                rec = found
            else:
                rec = {
                    "id": uuid.uuid4().hex,
                    "origin": norm_origin,
                    "username": user_clean,
                    "scheme": enc["scheme"],
                    "aad_v": enc["aad_v"],
                    "blob": enc["blob"],
                    "updated_ts": now_ts,
                }
                entries.append(rec)
            self._save_raw_locked(entries)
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
        with _vault_file_lock(self.lock_path):
            for e in self._load_raw_locked():
                if str(e.get("id") or "") == target_id:
                    norm_origin = normalize_vault_origin(str(e.get("origin") or ""))
                    user_clean = str(e.get("username") or "")
                    if not user_clean or _CTRL_RE.search(user_clean):
                        raise ValueError("Invalid username stored in vault entry")
                    return self._decrypt_locked(
                        str(e.get("scheme") or ""),
                        str(e.get("blob") or ""),
                        norm_origin,
                        user_clean,
                        e.get("aad_v"),
                    )
        return None

    def delete_credential(self, entry_id: str) -> bool:
        target_id = str(entry_id or "").strip()
        if not target_id:
            return False
        with _vault_file_lock(self.lock_path):
            entries = self._load_raw_locked()
            kept = [e for e in entries if str(e.get("id") or "") != target_id]
            if len(kept) == len(entries):
                return False
            self._save_raw_locked(kept)
            return True

    def clear(self) -> None:
        self._save_raw([])

    # -- Vault v3: Encrypted Secure Notes & Recovery Code Sets (#270) --

    def _notes_path(self) -> str:
        return os.path.join(self.profile_dir, SECURE_NOTES_FILENAME)

    def _recovery_path(self) -> str:
        return os.path.join(self.profile_dir, RECOVERY_CODES_FILENAME)

    def _load_encrypted_collection(self, path: str) -> List[Dict[str, Any]]:
        if not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            items = doc.get("items", []) if isinstance(doc, dict) else []
            return [x for x in items if isinstance(x, dict)]
        except Exception:
            return []

    def _save_encrypted_collection(self, path: str, items: List[Dict[str, Any]]) -> None:
        _atomic_write_json(path, {"version": 1, "items": items})

    def save_secure_note(
        self,
        title: str,
        body: str,
        tags: Sequence[str] = (),
        *,
        note_id: Optional[str] = None,
    ) -> "SecureNote":
        clean_title = str(title or "").strip()[:200]
        if not clean_title:
            raise ValueError("Secure note title must be non-empty")
        clean_body = str(body or "")
        if len(clean_body.encode("utf-8")) > 256 * 1024:
            raise ValueError("Secure note body exceeds 256 KiB limit")
        clean_tags = tuple(sorted({str(t).strip().lower()[:40] for t in tags if str(t).strip()}))
        now_ts = time.time()
        nid = str(note_id or "").strip() or uuid.uuid4().hex
        note = SecureNote(id=nid, title=clean_title, body=clean_body, tags=clean_tags, updated_at=now_ts)
        with _vault_file_lock(self.lock_path):
            enc = self._encrypt_locked(json.dumps(note.to_dict(), ensure_ascii=False), "xeno://secure-notes", nid)
            rec = {
                "id": nid,
                "scheme": enc["scheme"],
                "aad_v": enc.get("aad_v", 2),
                "blob": enc["blob"],
                "updated_at": now_ts,
            }
            items = self._load_encrypted_collection(self._notes_path())
            updated = False
            for i, existing in enumerate(items):
                if str(existing.get("id") or "") == nid:
                    items[i] = rec
                    updated = True
                    break
            if not updated:
                items.append(rec)
            self._save_encrypted_collection(self._notes_path(), items)
        return note

    def get_secure_note(self, note_id: str) -> Optional["SecureNote"]:
        tid = str(note_id or "").strip()
        if not tid:
            return None
        with _vault_file_lock(self.lock_path):
            for rec in self._load_encrypted_collection(self._notes_path()):
                if str(rec.get("id") or "") == tid:
                    raw = self._decrypt_locked(
                        str(rec.get("scheme") or ""),
                        str(rec.get("blob") or ""),
                        "xeno://secure-notes",
                        tid,
                        rec.get("aad_v"),
                    )
                    return SecureNote.from_dict(json.loads(raw))
        return None

    def list_secure_notes(self, query: str = "") -> List["SecureNote"]:
        q = str(query or "").strip().lower()
        notes: List[SecureNote] = []
        with _vault_file_lock(self.lock_path):
            for rec in self._load_encrypted_collection(self._notes_path()):
                rid = str(rec.get("id") or "")
                raw = self._decrypt_locked(
                    str(rec.get("scheme") or ""),
                    str(rec.get("blob") or ""),
                    "xeno://secure-notes",
                    rid,
                    rec.get("aad_v"),
                )
                note = SecureNote.from_dict(json.loads(raw))
                if q:
                    hay = f"{note.title} {note.body} {' '.join(note.tags)}".lower()
                    if q not in hay:
                        continue
                notes.append(note)
        notes.sort(key=lambda n: n.updated_at, reverse=True)
        return notes

    def delete_secure_note(self, note_id: str) -> bool:
        tid = str(note_id or "").strip()
        if not tid:
            return False
        items = self._load_encrypted_collection(self._notes_path())
        kept = [x for x in items if str(x.get("id") or "") != tid]
        if len(kept) == len(items):
            return False
        self._save_encrypted_collection(self._notes_path(), kept)
        return True

    def save_recovery_codes(
        self,
        service: str,
        codes_remaining: Sequence[str],
        *,
        codes_used: Sequence[str] = (),
        set_id: Optional[str] = None,
    ) -> "RecoveryCodeSet":
        clean_service = str(service or "").strip()[:128]
        if not clean_service or _CTRL_RE.search(clean_service):
            raise ValueError("Recovery code service must be non-empty and free of control chars")
        rem = tuple(str(c).strip() for c in codes_remaining if str(c).strip())
        used = tuple(str(c).strip() for c in codes_used if str(c).strip())
        now_ts = time.time()
        sid = str(set_id or "").strip() or uuid.uuid4().hex
        code_set = RecoveryCodeSet(
            id=sid,
            service=clean_service,
            codes_used=used,
            codes_remaining=rem,
            updated_at=now_ts,
        )
        with _vault_file_lock(self.lock_path):
            enc = self._encrypt_locked(json.dumps(code_set.to_dict(), ensure_ascii=False), "xeno://recovery-codes", sid)
            rec = {
                "id": sid,
                "scheme": enc["scheme"],
                "aad_v": enc.get("aad_v", 2),
                "blob": enc["blob"],
                "updated_at": now_ts,
            }
            items = self._load_encrypted_collection(self._recovery_path())
            updated = False
            for i, existing in enumerate(items):
                if str(existing.get("id") or "") == sid:
                    items[i] = rec
                    updated = True
                    break
            if not updated:
                items.append(rec)
            self._save_encrypted_collection(self._recovery_path(), items)
        return code_set

    def get_recovery_codes(self, set_id: str) -> Optional["RecoveryCodeSet"]:
        tid = str(set_id or "").strip()
        if not tid:
            return None
        with _vault_file_lock(self.lock_path):
            for rec in self._load_encrypted_collection(self._recovery_path()):
                if str(rec.get("id") or "") == tid:
                    raw = self._decrypt_locked(
                        str(rec.get("scheme") or ""),
                        str(rec.get("blob") or ""),
                        "xeno://recovery-codes",
                        tid,
                        rec.get("aad_v"),
                    )
                    return RecoveryCodeSet.from_dict(json.loads(raw))
        return None

    def list_recovery_codes(self, service: str = "") -> List["RecoveryCodeSet"]:
        q = str(service or "").strip().lower()
        out: List[RecoveryCodeSet] = []
        with _vault_file_lock(self.lock_path):
            for rec in self._load_encrypted_collection(self._recovery_path()):
                rid = str(rec.get("id") or "")
                raw = self._decrypt_locked(
                    str(rec.get("scheme") or ""),
                    str(rec.get("blob") or ""),
                    "xeno://recovery-codes",
                    rid,
                    rec.get("aad_v"),
                )
                cs = RecoveryCodeSet.from_dict(json.loads(raw))
                if q and q not in cs.service.lower():
                    continue
                out.append(cs)
        out.sort(key=lambda c: c.updated_at, reverse=True)
        return out

    def mark_recovery_code_used(self, set_id: str, code: str) -> Optional["RecoveryCodeSet"]:
        current = self.get_recovery_codes(set_id)
        if current is None:
            return None
        target = str(code or "").strip()
        remaining: List[str] = []
        matched = False
        for cand in current.codes_remaining:
            if not matched and hmac.compare_digest(cand.encode("utf-8"), target.encode("utf-8")):
                matched = True
                continue
            remaining.append(cand)
        if not matched:
            return current
        used = list(current.codes_used) + [target]
        return self.save_recovery_codes(
            current.service,
            remaining,
            codes_used=used,
            set_id=current.id,
        )

    def delete_recovery_codes(self, set_id: str) -> bool:
        tid = str(set_id or "").strip()
        if not tid:
            return False
        items = self._load_encrypted_collection(self._recovery_path())
        kept = [x for x in items if str(x.get("id") or "") != tid]
        if len(kept) == len(items):
            return False
        self._save_encrypted_collection(self._recovery_path(), kept)
        return True


# ---------------------------------------------------------------------------
# Vault v2 — RFC 6238 TOTP 2FA, Offline Password Audit & Chrome/Bitwarden CSV
# ---------------------------------------------------------------------------

_TOTP_ALGORITHMS = {
    "SHA1": hashlib.sha1,
    "SHA256": hashlib.sha256,
    "SHA512": hashlib.sha512,
}

_COMMON_PASSWORDS: frozenset[str] = frozenset({
    "123456",
    "12345678",
    "123456789",
    "1234567890",
    "123123",
    "password",
    "password1",
    "password123",
    "qwerty",
    "qwerty123",
    "abc123",
    "admin",
    "admin123",
    "letmein",
    "welcome",
    "monkey",
    "dragon",
    "iloveyou",
    "master",
    "sunshine",
    "princess",
    "football",
    "baseball",
    "shadow",
    "superman",
    "trustno1",
    "passw0rd",
    "p@ssword",
    "p@ssw0rd",
    "changeme",
    "default",
    "000000",
    "111111",
    "aaaaaa",
    "zaq12wsx",
})

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_SEQUENTIAL_PATTERNS = (
    "0123456789",
    "abcdefghijklmnopqrstuvwxyz",
    "qwertyuiop",
    "asdfghjkl",
    "zxcvbnm",
)


def _decode_base32_secret(secret: str) -> bytes:
    cleaned = re.sub(r"[\s-]+", "", str(secret or "")).upper()
    if not cleaned:
        raise ValueError("TOTP secret must be non-empty")
    # Remove any trailing '=' before re-padding to a valid multiple of 8
    stripped = cleaned.rstrip("=")
    if not stripped:
        raise ValueError("TOTP secret must be non-empty")
    pad_len = (-len(stripped)) % 8
    padded = stripped + ("=" * pad_len)
    try:
        key = base64.b32decode(padded, casefold=True)
    except Exception as exc:
        raise ValueError("Invalid base32 TOTP secret") from exc
    if not key:
        raise ValueError("Decoded TOTP secret is empty")
    return key


def generate_totp(
    secret: str,
    timestamp: Optional[float] = None,
    period: int = 30,
    digits: int = 6,
    algorithm: str = "SHA1",
) -> str:
    """Generate an RFC 6238 TOTP code using pure Python stdlib."""
    if isinstance(period, bool) or not isinstance(period, int) or period <= 0:
        raise ValueError("TOTP period must be a positive integer")
    if isinstance(digits, bool) or not isinstance(digits, int) or not (6 <= digits <= 8):
        raise ValueError("TOTP digits must be between 6 and 8")
    algo_name = str(algorithm or "SHA1").strip().upper()
    digestmod = _TOTP_ALGORITHMS.get(algo_name)
    if digestmod is None:
        raise ValueError(f"Unsupported TOTP algorithm: {algorithm!r} (expected SHA1, SHA256, or SHA512)")

    key = _decode_base32_secret(secret)
    ts = time.time() if timestamp is None else float(timestamp)
    if ts < 0:
        raise ValueError("TOTP timestamp must be non-negative")
    counter = int(ts) // period
    msg = counter.to_bytes(8, "big")
    digest = hmac.new(key, msg, digestmod).digest()
    offset = digest[-1] & 0x0F
    code_int = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return str(code_int % (10**digits)).zfill(digits)


def totp_seconds_remaining(timestamp: Optional[float] = None, period: int = 30) -> int:
    """Return remaining seconds (1..period) in the current TOTP time step."""
    if isinstance(period, bool) or not isinstance(period, int) or period <= 0:
        raise ValueError("TOTP period must be a positive integer")
    ts = time.time() if timestamp is None else float(timestamp)
    elapsed = int(ts) % period
    return period - elapsed


def parse_otpauth_uri(uri: str) -> Dict[str, Any]:
    """Parse an ``otpauth://totp/...`` URI into validated TOTP parameters."""
    raw = str(uri or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError("Invalid otpauth URI")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() != "otpauth":
        raise ValueError("URI scheme must be otpauth://")
    otp_type = (parsed.netloc or "").lower()
    if otp_type != "totp":
        raise ValueError(f"Unsupported otpauth type: {otp_type!r} (only 'totp' is supported)")

    label = urllib.parse.unquote((parsed.path or "").lstrip("/")).strip()
    params = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

    secret_vals = params.get("secret")
    if not secret_vals or not secret_vals[0].strip():
        raise ValueError("otpauth URI is missing required 'secret' parameter")
    secret_clean = re.sub(r"[\s-]+", "", secret_vals[0]).upper()
    _decode_base32_secret(secret_clean)

    algorithm = str((params.get("algorithm") or ["SHA1"])[0]).strip().upper()
    if algorithm not in _TOTP_ALGORITHMS:
        raise ValueError(f"Unsupported otpauth algorithm: {algorithm!r}")

    try:
        digits = int((params.get("digits") or ["6"])[0])
    except ValueError as exc:
        raise ValueError("Invalid 'digits' parameter in otpauth URI") from exc
    if not (6 <= digits <= 8):
        raise ValueError("otpauth 'digits' must be between 6 and 8")

    try:
        period = int((params.get("period") or ["30"])[0])
    except ValueError as exc:
        raise ValueError("Invalid 'period' parameter in otpauth URI") from exc
    if period <= 0:
        raise ValueError("otpauth 'period' must be a positive integer")

    issuer_param = (params.get("issuer") or [""])[0].strip()
    if ":" in label:
        label_issuer, account = label.split(":", 1)
        issuer = issuer_param or label_issuer.strip()
        account = account.strip()
    else:
        issuer = issuer_param
        account = label

    return {
        "type": "totp",
        "label": label,
        "issuer": issuer,
        "account": account,
        "secret": secret_clean,
        "algorithm": algorithm,
        "digits": digits,
        "period": period,
    }


def _has_sequence_run(password: str) -> bool:
    low = password.lower()
    if len(low) < 4:
        return False
    for seq in _SEQUENTIAL_PATTERNS:
        rev = seq[::-1]
        for i in range(len(low) - 3):
            chunk = low[i : i + 4]
            if chunk in seq or chunk in rev:
                return True
    return False


def estimate_password_entropy(password: str) -> float:
    """Estimate offline Shannon/pool-based password entropy in bits."""
    pw = str(password or "")
    if not pw:
        return 0.0
    pool = 0
    if any(c.islower() for c in pw):
        pool += 26
    if any(c.isupper() for c in pw):
        pool += 26
    if any(c.isdigit() for c in pw):
        pool += 10
    if any(not c.isalnum() and ord(c) < 128 for c in pw):
        pool += 32
    if any(ord(c) >= 128 for c in pw):
        pool += 128
    bits = len(pw) * math.log2(max(pool, 1))
    # Penalize low unique-character diversity and obvious sequences
    unique_ratio = len(set(pw)) / len(pw)
    if unique_ratio < 0.5:
        bits *= max(0.35, unique_ratio + 0.25)
    if _has_sequence_run(pw):
        bits *= 0.8
    if pw.lower() in _COMMON_PASSWORDS:
        bits = min(bits, 20.0)
    return round(bits, 1)


def classify_password_strength(password: str, entropy_bits: Optional[float] = None) -> str:
    """Classify password strength as 'weak', 'fair', 'strong', or 'excellent'."""
    pw = str(password or "")
    if not pw or len(pw) < 8 or pw.lower() in _COMMON_PASSWORDS:
        return "weak"
    bits = estimate_password_entropy(pw) if entropy_bits is None else float(entropy_bits)
    if bits < 36.0:
        return "weak"
    if bits < 55.0:
        return "fair"
    if bits < 80.0:
        return "strong"
    if len(pw) >= 12:
        return "excellent"
    return "strong"


def audit_vault_entries(entries: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Audit vault entries offline without ever leaking plaintext passwords in output."""
    audit_salt = secrets.token_bytes(16)
    pw_groups: Dict[str, List[Dict[str, str]]] = {}
    per_entry: List[Dict[str, Any]] = []
    counts = {"weak": 0, "fair": 0, "strong": 0, "excellent": 0}
    short_count = 0
    common_count = 0

    for idx, entry in enumerate(entries):
        eid = str(entry.get("id") or f"entry-{idx + 1}")
        origin = str(entry.get("origin") or entry.get("url") or entry.get("name") or "")
        username = str(entry.get("username") or "")
        password = str(entry.get("password") or "")
        length = len(password)
        is_missing = length == 0
        is_short = 0 < length < 10
        is_common = password.lower() in _COMMON_PASSWORDS if password else False
        entropy = estimate_password_entropy(password)
        strength = classify_password_strength(password, entropy)
        counts[strength] += 1
        if is_short:
            short_count += 1
        if is_common:
            common_count += 1

        digest_hex = ""
        if password:
            digest_hex = hmac.new(audit_salt, password.encode("utf-8"), hashlib.sha256).hexdigest()
            pw_groups.setdefault(digest_hex, []).append(
                {"id": eid, "origin": origin, "username": username}
            )

        flags: List[str] = []
        if is_missing:
            flags.append("missing")
        if is_short:
            flags.append("short")
        if is_common:
            flags.append("common")

        per_entry.append(
            {
                "id": eid,
                "origin": origin,
                "username": username,
                "length": length,
                "entropy_bits": entropy,
                "strength": strength,
                "is_short": is_short,
                "is_common": is_common,
                "is_reused": False,
                "flags": flags,
                "_digest": digest_hex,
            }
        )

    reused_groups: List[Dict[str, Any]] = []
    reused_digests: set[str] = set()
    for group_idx, (digest_hex, members) in enumerate(
        (g for g in pw_groups.items() if len(g[1]) > 1),
        start=1,
    ):
        reused_digests.add(digest_hex)
        reused_groups.append(
            {
                "group_id": f"reuse-{group_idx}",
                "count": len(members),
                "entries": members,
            }
        )

    reused_count = 0
    for item in per_entry:
        digest_hex = item.pop("_digest")
        if digest_hex in reused_digests:
            item["is_reused"] = True
            item["flags"].append("reused")
            reused_count += 1

    total = len(per_entry)
    if total == 0:
        score = 100
    else:
        tier_weights = {"weak": 20, "fair": 55, "strong": 85, "excellent": 100}
        raw_score = sum(tier_weights[item["strength"]] for item in per_entry) / total
        reuse_penalty = min(30.0, (reused_count / total) * 30.0)
        score = max(0, min(100, round(raw_score - reuse_penalty)))

    return {
        "total": total,
        "weak": counts["weak"],
        "fair": counts["fair"],
        "strong": counts["strong"],
        "excellent": counts["excellent"],
        "short_count": short_count,
        "common_count": common_count,
        "reused_count": reused_count,
        "reused_groups": reused_groups,
        "score": score,
        "entries": per_entry,
    }


def _sanitize_csv_cell(value: str) -> str:
    text = str(value or "")
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return "'" + text
    return text


def import_csv(csv_text: str) -> List[Dict[str, str]]:
    """Import Chrome or Bitwarden CSV text into normalized credential records."""
    text = str(csv_text or "").lstrip("\ufeff")
    if not text.strip():
        return []
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV input is missing a header row")
    header_map = {str(h).strip().lower(): h for h in reader.fieldnames if h is not None}
    headers = set(header_map.keys())

    is_bitwarden = bool(headers & {"login_uri", "login_username", "login_password"})
    is_chrome = {"url", "username", "password"}.issubset(headers)
    if not is_bitwarden and not is_chrome:
        raise ValueError("Unsupported CSV format: expected Chrome or Bitwarden headers")

    source_format = "bitwarden" if is_bitwarden else "chrome"
    results: List[Dict[str, str]] = []

    def _get(row: Mapping[Any, Any], col: str) -> str:
        orig = header_map.get(col)
        if orig is None:
            return ""
        val = row.get(orig)
        return "" if val is None else str(val)

    for row in reader:
        if is_bitwarden:
            item_type = _get(row, "type").strip().lower()
            if item_type and item_type != "login":
                continue
            url = _get(row, "login_uri").strip()
            username = _get(row, "login_username").strip()
            password = _get(row, "login_password")
            totp = _get(row, "login_totp").strip()
            name = _get(row, "name").strip()
            notes = _get(row, "notes")
        else:
            url = _get(row, "url").strip()
            username = _get(row, "username").strip()
            password = _get(row, "password")
            totp = ""
            name = _get(row, "name").strip()
            notes = _get(row, "note")

        if not url and not username and not password:
            continue
        results.append(
            {
                "name": name,
                "url": url,
                "username": username,
                "password": password,
                "totp": totp,
                "notes": notes,
                "source_format": source_format,
            }
        )
    return results


def export_csv(
    entries: Sequence[Mapping[str, Any]],
    *,
    format: str = "chrome",
    neutralize_formulas: bool = True,
) -> str:
    """Export credentials as Chrome or Bitwarden CSV with optional formula-injection safety."""
    fmt = str(format or "chrome").strip().lower()
    if fmt not in ("chrome", "bitwarden"):
        raise ValueError(f"Unsupported CSV export format: {format!r}")

    def _cell(val: Any) -> str:
        s = "" if val is None else str(val)
        return _sanitize_csv_cell(s) if neutralize_formulas else s

    buf = io.StringIO()
    writer = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
    if fmt == "bitwarden":
        writer.writerow([
            "folder",
            "favorite",
            "type",
            "name",
            "notes",
            "fields",
            "reprompt",
            "login_uri",
            "login_username",
            "login_password",
            "login_totp",
        ])
        for entry in entries:
            url = entry.get("url") or entry.get("origin") or ""
            name = entry.get("name") or url
            writer.writerow([
                _cell(entry.get("folder", "")),
                "0",
                "login",
                _cell(name),
                _cell(entry.get("notes", "")),
                "",
                "0",
                _cell(url),
                _cell(entry.get("username", "")),
                _cell(entry.get("password", "")),
                _cell(entry.get("totp", "")),
            ])
    else:
        writer.writerow(["name", "url", "username", "password", "note"])
        for entry in entries:
            url = entry.get("url") or entry.get("origin") or ""
            name = entry.get("name") or url
            note = entry.get("note") if "note" in entry else entry.get("notes", "")
            writer.writerow([
                _cell(name),
                _cell(url),
                _cell(entry.get("username", "")),
                _cell(entry.get("password", "")),
                _cell(note),
            ])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Vault v3 — Idle Session Lock (#269), Secure Notes & Recovery Codes (#270)
# ---------------------------------------------------------------------------


class VaultSessionLock:
    """In-memory idle timeout lock guard for PasswordVault sessions."""

    def __init__(self, idle_seconds: float = 300.0) -> None:
        self.idle_seconds = max(0.0, float(idle_seconds))
        self._unlocked = False
        self._last_activity: Optional[float] = None

    def _now(self, now: Optional[float]) -> float:
        return time.monotonic() if now is None else float(now)

    def unlock(self, now: Optional[float] = None) -> None:
        self._unlocked = True
        self._last_activity = self._now(now)

    def lock(self) -> None:
        self._unlocked = False
        self._last_activity = None

    def is_locked(self, now: Optional[float] = None) -> bool:
        if not self._unlocked or self._last_activity is None:
            return True
        cur = self._now(now)
        if cur - self._last_activity >= self.idle_seconds:
            self._unlocked = False
            self._last_activity = None
            return True
        return False

    def touch(self, now: Optional[float] = None) -> bool:
        cur = self._now(now)
        if self.is_locked(now=cur):
            return False
        self._last_activity = cur
        return True

    def seconds_remaining(self, now: Optional[float] = None) -> float:
        cur = self._now(now)
        if self.is_locked(now=cur) or self._last_activity is None:
            return 0.0
        return max(0.0, self.idle_seconds - (cur - self._last_activity))


@dataclass(frozen=True)
class SecureNote:
    """Encrypted secure note stored inside the local vault."""

    id: str
    title: str
    body: str
    tags: tuple[str, ...] = ()
    updated_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "tags": list(self.tags),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SecureNote":
        raw_tags = data.get("tags", ())
        tags = tuple(str(t) for t in raw_tags) if isinstance(raw_tags, (list, tuple)) else ()
        return cls(
            id=str(data.get("id") or ""),
            title=str(data.get("title") or ""),
            body=str(data.get("body") or ""),
            tags=tags,
            updated_at=float(data.get("updated_at", 0.0)),
        )


@dataclass(frozen=True)
class RecoveryCodeSet:
    """Encrypted 2FA recovery code set stored inside the local vault."""

    id: str
    service: str
    codes_used: tuple[str, ...] = ()
    codes_remaining: tuple[str, ...] = ()
    updated_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "service": self.service,
            "codes_used": list(self.codes_used),
            "codes_remaining": list(self.codes_remaining),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RecoveryCodeSet":
        raw_used = data.get("codes_used", ())
        raw_rem = data.get("codes_remaining", ())
        used = tuple(str(c) for c in raw_used) if isinstance(raw_used, (list, tuple)) else ()
        rem = tuple(str(c) for c in raw_rem) if isinstance(raw_rem, (list, tuple)) else ()
        return cls(
            id=str(data.get("id") or ""),
            service=str(data.get("service") or ""),
            codes_used=used,
            codes_remaining=rem,
            updated_at=float(data.get("updated_at", 0.0)),
        )

