"""XENO-Browser v11.0.0 Cryptography, Integrity, Sync & Hardening Primitives (pure stdlib).

Implements:
  - #306 MerkleAuditLog (domain-separated SHA-256 append-only log + inclusion proofs)
  - #307 Shamir Secret Sharing over GF(256) (AES polynomial 0x11B, bit-exact)
  - #309 Deterministic disposable email alias generator (HMAC-SHA256)
  - #310 Reproducible-build hash ring verifier
  - #311 CRDT OR-Set + LWW register document sync (CrdtDocument)
  - #312 Per-domain crypto-shredding authenticated vault (DomainKeyVault)
  - #313 Duress decoy vault router (constant-time dual verification)
  - #317 SSH public key validator & SHA-256 fingerprint store (SshKeyStore)
  - #318 Auto-expiring TTL credential vault with zeroization (ExpiringCredentialVault)
  - #319 Multilingual FR/EN offline Diceware generator (secrets.choice, exact entropy bits)
  - #320 Sensitive buffer zeroization & anti-dump diagnostics
"""

from __future__ import annotations

import base64
import copy
import ctypes
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import struct
import sys
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_ALIAS_LABEL_RE = re.compile(r"[^a-z0-9._-]+")


def _canonical_bytes(entry: Any) -> bytes:
    if isinstance(entry, bytes):
        return entry
    if isinstance(entry, bytearray):
        return bytes(entry)
    if isinstance(entry, str):
        return entry.encode("utf-8")
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------------------
# #306 MerkleAuditLog (RFC 6962 domain separation, odd-node promotion)
# ---------------------------------------------------------------------------


def _merkle_leaf(data: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + data).digest()


def _merkle_node(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


class MerkleAuditLog:
    """Append-only SHA-256 Merkle audit log with domain-separated inclusion proofs."""

    def __init__(self) -> None:
        self._entries: List[bytes] = []
        self._leaves: List[bytes] = []

    def __len__(self) -> int:
        return len(self._leaves)

    def append(self, entry: Any) -> int:
        """Append an entry and return its 0-based index."""
        raw = _canonical_bytes(entry)
        self._entries.append(raw)
        self._leaves.append(_merkle_leaf(raw))
        return len(self._leaves) - 1

    def _build_levels(self) -> List[List[bytes]]:
        if not self._leaves:
            return []
        levels: List[List[bytes]] = [list(self._leaves)]
        while len(levels[-1]) > 1:
            cur = levels[-1]
            nxt: List[bytes] = []
            for i in range(0, len(cur), 2):
                if i + 1 < len(cur):
                    nxt.append(_merkle_node(cur[i], cur[i + 1]))
                else:
                    nxt.append(cur[i])
            levels.append(nxt)
        return levels

    def root_hash(self) -> str:
        """Return the current Merkle root hex digest (SHA-256('') when empty)."""
        levels = self._build_levels()
        if not levels:
            return hashlib.sha256(b"").hexdigest()
        return levels[-1][0].hex()

    def inclusion_proof(self, index: int) -> List[Dict[str, str]]:
        """Generate an inclusion proof path for entry at index."""
        if isinstance(index, bool) or not (0 <= index < len(self._leaves)):
            raise IndexError(f"Merkle log index out of range: {index}")
        levels = self._build_levels()
        proof: List[Dict[str, str]] = []
        idx = index
        for level in levels[:-1]:
            if idx % 2 == 0:
                if idx + 1 < len(level):
                    proof.append({"side": "right", "hash": level[idx + 1].hex()})
            else:
                proof.append({"side": "left", "hash": level[idx - 1].hex()})
            idx //= 2
        return proof

    @staticmethod
    def verify_proof(entry: Any, proof: Sequence[Mapping[str, str]], expected_root: str) -> bool:
        """Verify an inclusion proof against expected_root using constant-time comparison."""
        if not isinstance(expected_root, str) or not _SHA256_HEX_RE.fullmatch(expected_root.lower()):
            return False
        cur = _merkle_leaf(_canonical_bytes(entry))
        for step in proof:
            if not isinstance(step, Mapping):
                return False
            side = step.get("side")
            h_hex = step.get("hash")
            if side not in ("left", "right") or not isinstance(h_hex, str) or not _SHA256_HEX_RE.fullmatch(h_hex.lower()):
                return False
            sibling = bytes.fromhex(h_hex)
            cur = _merkle_node(sibling, cur) if side == "left" else _merkle_node(cur, sibling)
        return hmac.compare_digest(cur.hex(), expected_root.lower())

    def verify_integrity(self) -> bool:
        """Recompute all leaf hashes from raw entries to detect in-memory tampering."""
        if len(self._entries) != len(self._leaves):
            return False
        return all(
            hmac.compare_digest(_merkle_leaf(raw), leaf)
            for raw, leaf in zip(self._entries, self._leaves)
        )


# ---------------------------------------------------------------------------
# #307 Shamir Secret Sharing over GF(256) (polynomial 0x11B, generator 0x03)
# ---------------------------------------------------------------------------


def _build_gf256_tables() -> Tuple[List[int], List[int]]:
    exp = [0] * 512
    log = [0] * 256
    val = 1
    for i in range(255):
        exp[i] = val
        exp[i + 255] = val
        log[val] = i
        # Multiply val by generator 0x03 = (val << 1) ^ val modulo 0x11B
        shifted = val << 1
        if shifted & 0x100:
            shifted ^= 0x11B
        val = shifted ^ val
    return exp, log


_GF_EXP, _GF_LOG = _build_gf256_tables()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _gf_div(a: int, b: int) -> int:
    if b == 0:
        raise ZeroDivisionError("Division by zero in GF(256)")
    if a == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] - _GF_LOG[b] + 255]


def _gf_poly_eval(coeffs: Sequence[int], x: int) -> int:
    acc = 0
    for c in reversed(coeffs):
        acc = _gf_mul(acc, x) ^ c
    return acc


def shamir_split(secret: bytes, k: int, n: int) -> List[Tuple[int, bytes]]:
    """Split secret bytes into n shares with threshold k over GF(256) (2 <= k <= n <= 255)."""
    if not isinstance(secret, (bytes, bytearray)) or len(secret) == 0:
        raise ValueError("secret must be non-empty bytes")
    if isinstance(k, bool) or isinstance(n, bool) or not isinstance(k, int) or not isinstance(n, int):
        raise ValueError("k and n must be integers")
    if not (2 <= k <= n <= 255):
        raise ValueError("Threshold parameters must satisfy 2 <= k <= n <= 255")

    share_bufs = [bytearray(len(secret)) for _ in range(n)]
    for byte_idx, sec_byte in enumerate(secret):
        coeffs = [sec_byte] + [secrets.randbelow(256) for _ in range(k - 1)]
        for s_idx in range(n):
            share_bufs[s_idx][byte_idx] = _gf_poly_eval(coeffs, s_idx + 1)
    return [(s_idx + 1, bytes(buf)) for s_idx, buf in enumerate(share_bufs)]


def shamir_recover(shares: Sequence[Tuple[int, bytes]]) -> bytes:
    """Recover secret bytes from >= k valid Shamir GF(256) shares via Lagrange interpolation at x=0."""
    if len(shares) < 2:
        raise ValueError("At least 2 shares are required for Shamir recovery")
    xs: List[int] = []
    ys: List[bytes] = []
    seen_x: Set[int] = set()
    length: Optional[int] = None
    for x, y in shares:
        if isinstance(x, bool) or not isinstance(x, int) or not (1 <= x <= 255):
            raise ValueError(f"Invalid share index x={x!r}; must be in 1..255")
        if x in seen_x:
            raise ValueError(f"Duplicate share index x={x}")
        if not isinstance(y, (bytes, bytearray)) or len(y) == 0:
            raise ValueError("Share payload must be non-empty bytes")
        if length is None:
            length = len(y)
        elif len(y) != length:
            raise ValueError("All shares must have equal byte length")
        seen_x.add(x)
        xs.append(x)
        ys.append(bytes(y))

    assert length is not None
    # Precompute Lagrange basis weights at x=0.
    weights: List[int] = []
    for i, xi in enumerate(xs):
        num = 1
        den = 1
        for j, xj in enumerate(xs):
            if i == j:
                continue
            num = _gf_mul(num, xj)
            den = _gf_mul(den, xi ^ xj)
        weights.append(_gf_div(num, den))

    out = bytearray(length)
    for byte_idx in range(length):
        val = 0
        for w, y in zip(weights, ys):
            val ^= _gf_mul(y[byte_idx], w)
        out[byte_idx] = val
    return bytes(out)


# ---------------------------------------------------------------------------
# #309 Deterministic disposable email aliases
# ---------------------------------------------------------------------------


def generate_disposable_alias(
    master_key: Union[str, bytes],
    domain: str,
    counter: int = 0,
    *,
    alias_domain: str = "alias.xeno.local",
    prefix: str = "xeno",
) -> str:
    """Generate a deterministic, unlinkable HMAC-SHA256 disposable email alias for a domain."""
    key = master_key.encode("utf-8") if isinstance(master_key, str) else bytes(master_key)
    if not key:
        raise ValueError("master_key must be non-empty")
    if isinstance(counter, bool) or not isinstance(counter, int) or counter < 0:
        raise ValueError("counter must be a non-negative integer")
    raw_dom = str(domain or "").strip().lower()
    if "://" in raw_dom:
        raw_dom = raw_dom.split("://", 1)[1]
    raw_dom = raw_dom.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0].rstrip(".")
    if not raw_dom or _CTRL_RE.search(raw_dom) or " " in raw_dom or "@" in raw_dom:
        raise ValueError(f"Invalid target domain: {domain!r}")
    norm_alias_dom = str(alias_domain or "").strip().lower().rstrip(".")
    if not norm_alias_dom or _CTRL_RE.search(norm_alias_dom) or "@" in norm_alias_dom or " " in norm_alias_dom:
        raise ValueError(f"Invalid alias_domain: {alias_domain!r}")
    clean_prefix = _ALIAS_LABEL_RE.sub("", prefix.strip().lower()).strip("._-") or "xeno"
    mac = hmac.new(key, f"XENO_ALIAS_V1:{raw_dom}:{counter}".encode("utf-8"), hashlib.sha256).digest()
    tag = base64.b32encode(mac[:10]).decode("ascii").rstrip("=").lower()
    return f"{clean_prefix}.{tag}@{norm_alias_dom}"


# ---------------------------------------------------------------------------
# #310 Reproducible-build hash ring verifier
# ---------------------------------------------------------------------------


def verify_reproducible_hash_ring(
    manifests: Sequence[Mapping[str, Any]], *, min_builders: int = 2
) -> Dict[str, Any]:
    """Cross-verify build artifact SHA-256 digests across independent builders."""
    if isinstance(min_builders, bool) or not isinstance(min_builders, int) or min_builders < 2:
        raise ValueError("min_builders must be an integer >= 2")
    builder_maps: Dict[str, Dict[str, str]] = {}
    all_artifacts: Set[str] = set()

    for idx, manifest in enumerate(manifests):
        if not isinstance(manifest, Mapping):
            raise ValueError(f"Manifest at index {idx} must be a mapping")
        bid = str(manifest.get("builder_id") or "").strip()
        if not bid:
            raise ValueError(f"Manifest at index {idx} missing 'builder_id'")
        if bid in builder_maps:
            raise ValueError(f"Duplicate builder_id in hash ring: {bid!r}")
        raw_arts = manifest.get("artifacts")
        if raw_arts is None:
            raw_arts = manifest.get("files")
        if not isinstance(raw_arts, Mapping) or not raw_arts:
            raise ValueError(f"Manifest for builder {bid!r} must contain non-empty 'artifacts' mapping")
        clean_arts: Dict[str, str] = {}
        for path, digest in raw_arts.items():
            p = str(path)
            d = str(digest).strip().lower()
            if not _SHA256_HEX_RE.fullmatch(d):
                raise ValueError(f"Invalid SHA-256 digest for {p!r} from builder {bid!r}")
            clean_arts[p] = d
            all_artifacts.add(p)
        builder_maps[bid] = clean_arts

    builders = sorted(builder_maps.keys())
    quorum_met = len(builders) >= min_builders
    matches: List[str] = []
    mismatches: Dict[str, Dict[str, str]] = {}
    missing: Dict[str, List[str]] = {}
    canonical_pairs: List[str] = []

    for art in sorted(all_artifacts):
        absent = [b for b in builders if art not in builder_maps[b]]
        if absent:
            missing[art] = absent
        present = {b: builder_maps[b][art] for b in builders if art in builder_maps[b]}
        unique = set(present.values())
        if len(unique) == 1 and not absent:
            matches.append(art)
            canonical_pairs.append(f"{art}:{next(iter(unique))}")
        elif len(unique) > 1:
            mismatches[art] = present

    reproducible = quorum_met and not mismatches and not missing and len(all_artifacts) > 0
    ring_hash = hashlib.sha256("\n".join(canonical_pairs).encode("utf-8")).hexdigest() if reproducible else None
    return {
        "reproducible": reproducible,
        "builder_count": len(builders),
        "min_builders": min_builders,
        "quorum_met": quorum_met,
        "artifact_count": len(all_artifacts),
        "ring_hash": ring_hash,
        "matches": matches,
        "mismatches": mismatches,
        "missing": missing,
    }


# ---------------------------------------------------------------------------
# #311 CRDT OR-Set + LWW register document sync
# ---------------------------------------------------------------------------


class CrdtDocument:
    """CvRDT combining an Observed-Remove Set (add-wins) with LWW registers per key."""

    def __init__(self, node_id: str) -> None:
        nid = str(node_id or "").strip()
        if not nid:
            raise ValueError("node_id must be non-empty")
        self.node_id = nid
        self._clock = 0
        self._seq = 0
        # key -> {dot: (lamport_ts, node_id, value)}
        self._adds: Dict[str, Dict[str, Tuple[int, str, Any]]] = {}
        self._removes: Set[str] = set()

    def _next_dot(self) -> Tuple[int, str]:
        self._clock += 1
        self._seq += 1
        return self._clock, f"{self.node_id}:{self._seq}"

    def put(self, key: str, value: Any) -> Dict[str, Any]:
        """Insert or update a key using LWW metadata and an OR-Set dot tag."""
        k = str(key)
        if not k:
            raise ValueError("CRDT key must be non-empty")
        # Retire locally observed prior dots while keeping unseen remote dots alive (add-wins).
        prior = self._adds.get(k)
        if prior:
            self._removes.update(prior.keys())
        ts, dot = self._next_dot()
        entry = (ts, self.node_id, copy.deepcopy(value))
        self._adds.setdefault(k, {})[dot] = entry
        return {"key": k, "dot": dot, "ts": ts, "node_id": self.node_id}

    def delete(self, key: str) -> int:
        """Tombstone all currently observed dots for key (concurrent remote puts still win)."""
        prior = self._adds.get(str(key))
        if not prior:
            return 0
        before = len(self._removes)
        self._removes.update(prior.keys())
        return len(self._removes) - before

    def get(self, key: str, default: Any = None) -> Any:
        """Return the winning live value for key, or default if absent/deleted."""
        entries = self._adds.get(str(key))
        if not entries:
            return default
        live = [(dot, rec) for dot, rec in entries.items() if dot not in self._removes]
        if not live:
            return default
        # Deterministic total order: (lamport_ts, node_id, dot)
        _, (_, _, val) = max(live, key=lambda pair: (pair[1][0], pair[1][1], pair[0]))
        return copy.deepcopy(val)

    def keys(self) -> List[str]:
        out: List[str] = []
        for k, entries in self._adds.items():
            if any(dot not in self._removes for dot in entries):
                out.append(k)
        return sorted(out)

    def items(self) -> Dict[str, Any]:
        return {k: self.get(k) for k in self.keys()}

    def merge(self, other: CrdtDocument) -> CrdtDocument:
        """Merge another CrdtDocument in-place (commutative, associative, idempotent)."""
        self._clock = max(self._clock, other._clock)
        self._removes.update(other._removes)
        for k, other_entries in other._adds.items():
            target = self._adds.setdefault(k, {})
            for dot, rec in other_entries.items():
                if dot not in target:
                    target[dot] = copy.deepcopy(rec)
        return self

    def to_state(self) -> Dict[str, Any]:
        """Serialize CRDT internal state for replication."""
        return {
            "node_id": self.node_id,
            "clock": self._clock,
            "seq": self._seq,
            "removes": sorted(self._removes),
            "adds": {
                k: {dot: [ts, nid, copy.deepcopy(val)] for dot, (ts, nid, val) in dots.items()}
                for k, dots in self._adds.items()
            },
        }

    @classmethod
    def from_state(cls, state: Mapping[str, Any]) -> CrdtDocument:
        doc = cls(str(state["node_id"]))
        doc._clock = int(state.get("clock", 0))
        doc._seq = int(state.get("seq", 0))
        doc._removes = {str(d) for d in state.get("removes", [])}
        raw_adds = state.get("adds", {})
        if isinstance(raw_adds, Mapping):
            for k, dots in raw_adds.items():
                if isinstance(dots, Mapping):
                    doc._adds[str(k)] = {
                        str(dot): (int(rec[0]), str(rec[1]), copy.deepcopy(rec[2]))
                        for dot, rec in dots.items()
                    }
        return doc


# ---------------------------------------------------------------------------
# #312 Per-domain crypto-shredding vault (HMAC-SHA256-CTR + Encrypt-then-MAC)
# ---------------------------------------------------------------------------


def _xor_keystream(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hmac.new(enc_key, nonce + struct.pack(">Q", counter), hashlib.sha256).digest()
        chunk_len = min(len(block), len(data) - pos)
        for i in range(chunk_len):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += chunk_len
        counter += 1
    return bytes(out)


def _derive_subkeys(master_dek: bytearray, domain: str) -> Tuple[bytes, bytes]:
    dom_b = domain.encode("utf-8")
    enc_k = hmac.new(master_dek, b"XENO_SHRED_ENC_V1:" + dom_b, hashlib.sha256).digest()
    mac_k = hmac.new(master_dek, b"XENO_SHRED_MAC_V1:" + dom_b, hashlib.sha256).digest()
    return enc_k, mac_k


def _normalize_domain(domain: str) -> str:
    raw = str(domain or "").strip().lower()
    if "://" in raw:
        raw = raw.split("://", 1)[1]
    raw = raw.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0].rstrip(".")
    if not raw or _CTRL_RE.search(raw) or " " in raw:
        raise ValueError(f"Invalid domain: {domain!r}")
    return raw


class DomainKeyVault:
    """Per-domain authenticated encryption vault supporting irreversible crypto-shredding."""

    def __init__(self) -> None:
        self._keys: Dict[str, bytearray] = {}
        self._shredded: Set[str] = set()

    def _get_or_create_key(self, domain: str) -> bytearray:
        if domain in self._shredded:
            raise KeyError(f"Domain {domain!r} has been crypto-shredded")
        dek = self._keys.get(domain)
        if dek is None:
            dek = bytearray(secrets.token_bytes(32))
            self._keys[domain] = dek
        return dek

    def encrypt(self, domain: str, plaintext: Union[bytes, str]) -> Dict[str, Any]:
        dom = _normalize_domain(domain)
        dek = self._get_or_create_key(dom)
        raw = plaintext.encode("utf-8") if isinstance(plaintext, str) else bytes(plaintext)
        enc_k, mac_k = _derive_subkeys(dek, dom)
        nonce = secrets.token_bytes(16)
        ct = _xor_keystream(enc_k, nonce, raw)
        tag = hmac.new(mac_k, dom.encode("utf-8") + b"\x00" + nonce + ct, hashlib.sha256).digest()
        return {
            "version": 1,
            "domain": dom,
            "nonce": nonce.hex(),
            "ciphertext": ct.hex(),
            "tag": tag.hex(),
        }

    def decrypt(self, envelope: Mapping[str, Any]) -> bytes:
        dom = _normalize_domain(str(envelope.get("domain") or ""))
        if dom in self._shredded or dom not in self._keys:
            raise KeyError(f"Key unavailable or crypto-shredded for domain {dom!r}")
        nonce = bytes.fromhex(str(envelope["nonce"]))
        ct = bytes.fromhex(str(envelope["ciphertext"]))
        claimed_tag = str(envelope["tag"]).lower()
        enc_k, mac_k = _derive_subkeys(self._keys[dom], dom)
        expected_tag = hmac.new(mac_k, dom.encode("utf-8") + b"\x00" + nonce + ct, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_tag, claimed_tag):
            raise ValueError("Ciphertext authentication tag mismatch")
        return _xor_keystream(enc_k, nonce, ct)

    def shred_domain(self, domain: str) -> bool:
        """Zeroize and destroy the domain encryption key permanently."""
        dom = _normalize_domain(domain)
        self._shredded.add(dom)
        dek = self._keys.pop(dom, None)
        if dek is None:
            return False
        zeroize_bytearray(dek)
        return True

    def is_shredded(self, domain: str) -> bool:
        return _normalize_domain(domain) in self._shredded

    def active_domains(self) -> List[str]:
        return sorted(self._keys.keys())


# ---------------------------------------------------------------------------
# #313 Duress decoy vault router (constant-time dual verification)
# ---------------------------------------------------------------------------


class DuressVaultRouter:
    """Route authentication to a primary or decoy vault with indistinguishable response shape."""

    def __init__(
        self,
        primary_passphrase: str,
        duress_passphrase: str,
        primary_vault: Mapping[str, Any],
        decoy_vault: Mapping[str, Any],
        *,
        iterations: int = 120_000,
    ) -> None:
        if not primary_passphrase or not duress_passphrase:
            raise ValueError("Primary and duress passphrases must be non-empty")
        if hmac.compare_digest(primary_passphrase.encode("utf-8"), duress_passphrase.encode("utf-8")):
            raise ValueError("Primary and duress passphrases must differ")
        if iterations < 10_000:
            raise ValueError("PBKDF2 iterations must be >= 10000")
        self._iterations = iterations
        self._primary_salt = secrets.token_bytes(16)
        self._duress_salt = secrets.token_bytes(16)
        self._primary_hash = hashlib.pbkdf2_hmac("sha256", primary_passphrase.encode("utf-8"), self._primary_salt, iterations)
        self._duress_hash = hashlib.pbkdf2_hmac("sha256", duress_passphrase.encode("utf-8"), self._duress_salt, iterations)
        self._primary_vault = copy.deepcopy(dict(primary_vault))
        self._decoy_vault = copy.deepcopy(dict(decoy_vault))

    def unlock(self, passphrase: str) -> Dict[str, Any]:
        """Evaluate both primary and duress hashes unconditionally and return uniform shape."""
        if not isinstance(passphrase, str):
            return {"ok": False, "vault": None}
        pw_bytes = passphrase.encode("utf-8")
        cand_primary = hashlib.pbkdf2_hmac("sha256", pw_bytes, self._primary_salt, self._iterations)
        cand_duress = hashlib.pbkdf2_hmac("sha256", pw_bytes, self._duress_salt, self._iterations)
        ok_primary = hmac.compare_digest(cand_primary, self._primary_hash)
        ok_duress = hmac.compare_digest(cand_duress, self._duress_hash)
        if ok_primary:
            return {"ok": True, "vault": copy.deepcopy(self._primary_vault)}
        if ok_duress:
            return {"ok": True, "vault": copy.deepcopy(self._decoy_vault)}
        return {"ok": False, "vault": None}


# ---------------------------------------------------------------------------
# #317 SSH public key validator & SHA-256 fingerprint store
# ---------------------------------------------------------------------------

_SUPPORTED_SSH_KEY_TYPES = frozenset(
    {
        "ssh-ed25519",
        "ssh-rsa",
        "ecdsa-sha2-nistp256",
        "ecdsa-sha2-nistp384",
        "ecdsa-sha2-nistp521",
        "sk-ssh-ed25519@openssh.com",
        "sk-ecdsa-sha2-nistp256@openssh.com",
    }
)


def _read_ssh_string(blob: bytes, offset: int) -> Tuple[bytes, int]:
    if offset + 4 > len(blob):
        raise ValueError("Truncated SSH wire string length")
    length = struct.unpack(">I", blob[offset : offset + 4])[0]
    offset += 4
    if offset + length > len(blob):
        raise ValueError("Truncated SSH wire string data")
    return blob[offset : offset + length], offset + length


class SshKeyStore:
    """Validate OpenSSH public keys and store them indexed by OpenSSH SHA-256 fingerprints."""

    def __init__(self) -> None:
        self._keys: Dict[str, Dict[str, str]] = {}

    @staticmethod
    def parse_and_validate(public_key_line: str) -> Dict[str, str]:
        raw = str(public_key_line or "").strip()
        if not raw or _CTRL_RE.search(raw):
            raise ValueError("SSH public key line is empty or contains control characters")
        parts = raw.split(None, 2)
        if len(parts) < 2:
            raise ValueError("SSH public key must contain '<type> <base64> [comment]'")
        key_type, b64_blob = parts[0], parts[1]
        comment = parts[2].strip() if len(parts) > 2 else ""
        if key_type not in _SUPPORTED_SSH_KEY_TYPES:
            raise ValueError(f"Unsupported SSH key type: {key_type!r}")
        try:
            blob = base64.b64decode(b64_blob.encode("ascii"), validate=True)
        except Exception as exc:
            raise ValueError(f"Invalid base64 SSH key blob: {exc}") from exc
        inner_type_bytes, pos = _read_ssh_string(blob, 0)
        inner_type = inner_type_bytes.decode("ascii", errors="strict")
        if inner_type != key_type:
            raise ValueError(f"SSH key type mismatch: header={key_type!r}, blob={inner_type!r}")

        if key_type == "ssh-ed25519":
            pub_bytes, pos = _read_ssh_string(blob, pos)
            if len(pub_bytes) != 32:
                raise ValueError(f"Invalid ssh-ed25519 public key length: {len(pub_bytes)}")
        elif key_type == "ssh-rsa":
            exp_bytes, pos = _read_ssh_string(blob, pos)
            mod_bytes, pos = _read_ssh_string(blob, pos)
            if not exp_bytes or len(mod_bytes.lstrip(b"\x00")) < 256:
                raise ValueError("SSH RSA key must be at least 2048 bits")
        elif key_type.startswith("ecdsa-sha2-"):
            _curve, pos = _read_ssh_string(blob, pos)
            point, pos = _read_ssh_string(blob, pos)
            if not point:
                raise ValueError("Invalid ECDSA SSH key point")
        elif key_type == "sk-ssh-ed25519@openssh.com":
            pub_bytes, pos = _read_ssh_string(blob, pos)
            _app, pos = _read_ssh_string(blob, pos)
            if len(pub_bytes) != 32:
                raise ValueError("Invalid sk-ssh-ed25519 public key length")
        else:
            _curve, pos = _read_ssh_string(blob, pos)
            _point, pos = _read_ssh_string(blob, pos)
            _app, pos = _read_ssh_string(blob, pos)

        if pos != len(blob):
            raise ValueError("SSH public key blob contains unexpected trailing bytes")
        fp_b64 = base64.b64encode(hashlib.sha256(blob).digest()).rstrip(b"=").decode("ascii")
        return {
            "key_type": key_type,
            "blob_b64": b64_blob,
            "comment": comment,
            "fingerprint": f"SHA256:{fp_b64}",
        }

    def add(self, public_key_line: str, *, label: str = "") -> Dict[str, str]:
        parsed = self.parse_and_validate(public_key_line)
        parsed["label"] = label.strip() or parsed["comment"]
        self._keys[parsed["fingerprint"]] = parsed
        return dict(parsed)

    def get(self, fingerprint: str) -> Optional[Dict[str, str]]:
        rec = self._keys.get(fingerprint)
        return dict(rec) if rec is not None else None

    def remove(self, fingerprint: str) -> bool:
        return self._keys.pop(fingerprint, None) is not None

    def list_keys(self) -> List[Dict[str, str]]:
        return [dict(self._keys[fp]) for fp in sorted(self._keys)]

    def verify(self, public_key_line: str) -> bool:
        try:
            parsed = self.parse_and_validate(public_key_line)
        except ValueError:
            return False
        target = parsed["fingerprint"]
        matched = False
        for fp in self._keys:
            if hmac.compare_digest(fp, target):
                matched = True
        return matched


# ---------------------------------------------------------------------------
# #318 Auto-expiring TTL credential vault
# ---------------------------------------------------------------------------


class ExpiringCredentialVault:
    """In-memory credential store with strict monotonic TTL expiration and buffer zeroization."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._entries: Dict[str, Tuple[bytearray, float]] = {}

    def set(self, key: str, secret: Union[str, bytes], ttl_seconds: float) -> float:
        k = str(key)
        if not k:
            raise ValueError("Credential key must be non-empty")
        if isinstance(ttl_seconds, bool) or not math.isfinite(float(ttl_seconds)) or float(ttl_seconds) <= 0.0:
            raise ValueError("ttl_seconds must be a finite positive number")
        prior = self._entries.pop(k, None)
        if prior is not None:
            zeroize_bytearray(prior[0])
        buf = bytearray(secret.encode("utf-8") if isinstance(secret, str) else bytes(secret))
        expires_at = self._clock() + float(ttl_seconds)
        self._entries[k] = (buf, expires_at)
        return expires_at

    def purge_expired(self) -> int:
        now = self._clock()
        expired = [k for k, (_, exp) in self._entries.items() if now >= exp]
        for k in expired:
            buf, _ = self._entries.pop(k)
            zeroize_bytearray(buf)
        return len(expired)

    def get_bytes(self, key: str) -> Optional[bytes]:
        self.purge_expired()
        rec = self._entries.get(str(key))
        if rec is None:
            return None
        return bytes(rec[0])

    def get(self, key: str) -> Optional[str]:
        raw = self.get_bytes(key)
        return raw.decode("utf-8", errors="replace") if raw is not None else None

    def ttl_remaining(self, key: str) -> Optional[float]:
        self.purge_expired()
        rec = self._entries.get(str(key))
        if rec is None:
            return None
        return max(0.0, rec[1] - self._clock())

    def delete(self, key: str) -> bool:
        rec = self._entries.pop(str(key), None)
        if rec is None:
            return False
        zeroize_bytearray(rec[0])
        return True

    def clear(self) -> int:
        count = len(self._entries)
        for buf, _ in self._entries.values():
            zeroize_bytearray(buf)
        self._entries.clear()
        return count

    def active_count(self) -> int:
        self.purge_expired()
        return len(self._entries)


# ---------------------------------------------------------------------------
# #319 Multilingual FR/EN offline Diceware generator (256 words each = 8 bits/word)
# ---------------------------------------------------------------------------

_DICEWARE_EN: Tuple[str, ...] = (
    "acorn", "adobe", "agate", "alder", "algae", "alias", "amber", "amigo",
    "anchor", "angel", "ankle", "anvil", "apple", "apron", "arbor", "arena",
    "arrow", "aspen", "asset", "atlas", "attic", "audio", "augur", "avert",
    "azure", "badge", "bagel", "balsa", "banjo", "barge", "basil", "basin",
    "batch", "baton", "bayou", "beach", "beard", "beast", "beech", "belly",
    "bench", "berry", "bison", "blade", "bland", "blast", "blaze", "bleak",
    "blend", "blimp", "blink", "bliss", "block", "bloom", "bluff", "board",
    "boast", "bonus", "booth", "bough", "boxer", "brace", "braid", "brand",
    "brass", "brave", "bread", "brick", "bride", "brief", "brine", "brink",
    "brisk", "broad", "brook", "broom", "brush", "buddy", "bugle", "build",
    "bulge", "bunch", "buoy", "burrow", "cabin", "cable", "cache", "cadet",
    "cairn", "camel", "canal", "candy", "canoe", "canyon", "caper", "cargo",
    "carol", "carve", "cedar", "cello", "chaff", "chain", "chair", "chalk",
    "champ", "chant", "charm", "chart", "chase", "cheek", "chess", "chest",
    "chief", "chill", "chime", "chirp", "choir", "chord", "cider", "cigar",
    "cinch", "civic", "claim", "clamp", "clang", "clasp", "clear", "cleft",
    "clerk", "cliff", "climb", "cling", "cloak", "clock", "cloth", "cloud",
    "clove", "clown", "coach", "coast", "cobra", "cocoa", "comet", "comic",
    "coral", "corny", "couch", "cough", "court", "cove", "crane", "crate",
    "crave", "crawl", "creak", "cream", "crest", "crimp", "crisp", "crock",
    "croft", "cross", "crowd", "crown", "crumb", "crush", "crust", "crypt",
    "cubic", "cumin", "curio", "curve", "cycle", "daisy", "dance", "dandy",
    "datum", "debut", "decoy", "delta", "dense", "depot", "derby", "diode",
    "disco", "ditch", "diver", "dodge", "donor", "donut", "doubt", "dough",
    "draft", "drain", "drake", "drama", "drape", "drawn", "dream", "dress",
    "drift", "drill", "drink", "drive", "drone", "drool", "drown", "druid",
    "dryer", "dunes", "dusky", "dwarf", "eager", "eagle", "earth", "easel",
    "ebony", "edict", "egret", "elbow", "elder", "ember", "empty", "enact",
    "epoch", "equal", "equip", "erupt", "essay", "ether", "evade", "exact",
    "exile", "fable", "facet", "faith", "fancy", "farce", "feast", "femur",
    "fence", "ferry", "fetch", "fiber", "field", "fiend", "finch", "fjord",
    "flank", "flare", "flask", "flesh", "flick", "flint", "float", "flock",
)

_DICEWARE_FR: Tuple[str, ...] = (
    "abricot", "acier", "agate", "aigle", "alpage", "ambre", "ancre", "angle",
    "anneau", "antre", "arbre", "arche", "ardoise", "arene", "argent", "argile",
    "arome", "astuce", "atlas", "atome", "aube", "auvent", "aviron", "azote",
    "bague", "balai", "balcon", "bambou", "barque", "bassin", "bateau", "baume",
    "beurre", "bijou", "billet", "blason", "bocal", "boise", "bolero", "bonnet",
    "bosquet", "boucle", "bougie", "boussole", "branche", "brise", "brique", "broche",
    "brume", "buisson", "bureau", "cabane", "cactus", "cadran", "cahier", "caillou",
    "calme", "camion", "canard", "caprice", "carafe", "cargo", "carnet", "carte",
    "casque", "caveau", "cedre", "cerise", "chaise", "chalet", "champ", "chant",
    "charme", "chene", "cheval", "chiffre", "cible", "cigale", "cime", "cirque",
    "citron", "clair", "cloche", "clouer", "cobalt", "coffre", "colline", "comete",
    "confit", "copain", "corail", "corde", "corniche", "coton", "coude", "courbe",
    "coussin", "crabe", "craie", "crayon", "creme", "crete", "cristal", "crochet",
    "croquis", "cuivre", "cyclone", "dague", "danse", "datte", "dauphin", "decor",
    "delice", "delta", "dentelle", "desert", "dessin", "detail", "diable", "digue",
    "disque", "divan", "dolmen", "domaine", "douane", "dragon", "drapeau", "dune",
    "ebene", "ecorce", "ecran", "ecume", "eglantier", "elan", "embleme", "encre",
    "enigme", "epice", "epoque", "equipe", "erable", "ermite", "escale", "espace",
    "essieu", "etain", "etoile", "etude", "euphorbe", "eventail", "exode", "fable",
    "facade", "fagot", "falaise", "fanion", "farine", "faucon", "fenetre", "feuille",
    "ficelle", "figue", "filon", "flacon", "flamme", "fleche", "fleur", "fleuve",
    "flocon", "flore", "flute", "foret", "forge", "fossile", "foudre", "fraise",
    "frange", "frene", "frise", "fruit", "fume", "fuseau", "galet", "gant",
    "garage", "garcon", "gazon", "genet", "gerbe", "gibier", "givre", "glace",
    "glaive", "globe", "gondole", "gorge", "gouffre", "graine", "granit", "grappe",
    "gravier", "grelot", "griffe", "grillon", "grotte", "guerre", "guide", "guitare",
    "hamac", "harpe", "hasard", "havre", "helice", "herbe", "heron", "hibou",
    "hiver", "horizon", "horloge", "houle", "huche", "humour", "hymne", "icone",
    "igloo", "image", "impact", "indice", "infini", "insecte", "instant", "ivoire",
    "jardin", "jasmin", "javelot", "jeton", "jonque", "jouet", "joute", "juge",
    "jumelle", "jungle", "lacet", "lagune", "laine", "lampe", "lance", "lande",
    "lanterne", "lapin", "larme", "laurier", "lavande", "lecon", "legende", "liane",
)


def generate_diceware_passphrase(
    num_words: int = 6,
    *,
    language: str = "en",
    separator: str = "-",
) -> Dict[str, Any]:
    """Generate a CSPRNG offline EN/FR/mixed Diceware passphrase with exact entropy calculation."""
    if isinstance(num_words, bool) or not isinstance(num_words, int) or not (4 <= num_words <= 24):
        raise ValueError("num_words must be an integer between 4 and 24")
    lang = language.strip().lower()
    if lang == "en":
        pool = _DICEWARE_EN
    elif lang == "fr":
        pool = _DICEWARE_FR
    elif lang == "mixed":
        pool = tuple(dict.fromkeys(_DICEWARE_EN + _DICEWARE_FR))
    else:
        raise ValueError(f"Unsupported Diceware language: {language!r} (expected 'en', 'fr', or 'mixed')")
    if _CTRL_RE.search(separator):
        raise ValueError("separator must not contain control characters")

    words = [secrets.choice(pool) for _ in range(num_words)]
    entropy_bits = round(num_words * math.log2(len(pool)), 4)
    return {
        "passphrase": separator.join(words),
        "words": words,
        "language": lang,
        "word_count": num_words,
        "pool_size": len(pool),
        "entropy_bits": entropy_bits,
    }


# ---------------------------------------------------------------------------
# #320 Sensitive buffer zeroization & anti-dump diagnostics
# ---------------------------------------------------------------------------


def zeroize_bytearray(buf: bytearray) -> int:
    """Overwrite a mutable bytearray in-place with NUL bytes using ctypes.memset."""
    if not isinstance(buf, bytearray):
        raise TypeError("zeroize_bytearray requires a mutable bytearray")
    n = len(buf)
    if n == 0:
        return 0
    c_buf = (ctypes.c_char * n).from_buffer(buf)
    ctypes.memset(ctypes.addressof(c_buf), 0, n)
    return n


def check_memory_hardening() -> Dict[str, Any]:
    """Report OS/process memory dump hardening diagnostics (read-only, cross-platform)."""
    recommendations: List[str] = []
    core_dump_disabled: Optional[bool] = None
    debugger_present: Optional[bool] = None
    prctl_dumpable: Optional[int] = None

    if sys.platform == "win32":
        windll = getattr(ctypes, "windll", None)
        kernel32 = getattr(windll, "kernel32", None) if windll is not None else None
        is_dbg = getattr(kernel32, "IsDebuggerPresent", None) if kernel32 is not None else None
        if callable(is_dbg):
            try:
                debugger_present = bool(is_dbg())
            except Exception:
                debugger_present = None
        if debugger_present:
            recommendations.append("A debugger is currently attached to the process")
        recommendations.append("Disable Windows Error Reporting full memory dumps for sensitive profiles")
        status = "partial" if debugger_present else "diagnostic_only"
    else:
        try:
            import resource

            getrlimit = getattr(resource, "getrlimit", None)
            rlimit_core = getattr(resource, "RLIMIT_CORE", None)
            if callable(getrlimit) and rlimit_core is not None:
                soft, hard = getrlimit(rlimit_core)
                core_dump_disabled = soft == 0 and hard == 0
                if not core_dump_disabled:
                    recommendations.append("Set RLIMIT_CORE to (0, 0) to disable core dumps")
        except Exception:
            core_dump_disabled = None

        if os.path.isfile("/proc/self/status"):
            try:
                with open("/proc/self/status", "r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if line.startswith("TracerPid:"):
                            tracer = int(line.split(":", 1)[1].strip())
                            debugger_present = tracer != 0
                        elif line.startswith("Dumpable:"):
                            prctl_dumpable = int(line.split(":", 1)[1].strip())
            except (OSError, ValueError):
                pass
        if prctl_dumpable not in (None, 0):
            recommendations.append("Set PR_SET_DUMPABLE=0 to prevent ptrace and core dumps")
        if debugger_present:
            recommendations.append("A tracer/debugger is currently attached to the process")
        status = "hardened" if (core_dump_disabled is True and not debugger_present) else "partial"

    return {
        "platform": sys.platform,
        "python_version": sys.version.split()[0],
        "core_dump_disabled": core_dump_disabled,
        "debugger_present": debugger_present,
        "prctl_dumpable": prctl_dumpable,
        "status": status,
        "recommendations": recommendations,
    }


__all__ = [
    "CrdtDocument",
    "DomainKeyVault",
    "DuressVaultRouter",
    "ExpiringCredentialVault",
    "MerkleAuditLog",
    "SshKeyStore",
    "check_memory_hardening",
    "generate_diceware_passphrase",
    "generate_disposable_alias",
    "shamir_recover",
    "shamir_split",
    "verify_reproducible_hash_ring",
    "zeroize_bytearray",
]
