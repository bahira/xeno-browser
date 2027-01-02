"""XENO-Browser v12.0.0 Post-Quantum Cryptography, PKI & Encrypted Sync (pure stdlib).

Implements:
  - #301 RFC 7748 X25519 + FIPS 203 ML-KEM-768 hybrid XSYNC3 key exchange & bundle AEAD
  - #302 Post-quantum WOTS+/Merkle (SHA3-256) + Ed25519 hybrid update manifest signatures
  - #308 age v1 encryption/decryption (Bech32 keys, X25519, HKDF-SHA256, ChaCha20-Poly1305 STREAM, ASCII armor)
  - #314 RFC 8032 Ed25519 signing/verification + XVM snapshot seal/verify
  - #315 DANE / TLSA DNS wire-format query builder, RR parser & DER cert/SPKI matcher
  - #316 Certificate Transparency (RFC 6962) SCT list binary parser & policy auditor
  - #193 Encrypted LAN P2P XSYNC2/3 direct sync server/client (ephemeral X25519 + ChaCha20-Poly1305 framing)
  - #197 E2E encrypted ephemeral tab-to-phone share (key strictly in URL #fragment)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import struct
import threading
import time
import urllib.parse
import zlib
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

# ---------------------------------------------------------------------------
# Common helpers, HKDF-SHA256 & RFC 8439 ChaCha20-Poly1305
# ---------------------------------------------------------------------------

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

XSYNC3_MAGIC = b"XSYNC3"
XSYNC3_VERSION = b"\x01"
XSYNC3_MAX_BUNDLE_B64 = 32 * 1024 * 1024
XSYNC3_MAX_PLAINTEXT_BYTES = 16 * 1024 * 1024
_LAN_P2P_MAGIC = b"XLP2"
_LAN_P2P_DEFAULT_MAX_FRAME = 4 * 1024 * 1024

_AGE_VERSION_LINE = b"age-encryption.org/v1"
_AGE_ARMOR_BEGIN = b"-----BEGIN AGE ENCRYPTED FILE-----"
_AGE_ARMOR_END = b"-----END AGE ENCRYPTED FILE-----"
_AGE_CHUNK_SIZE = 65536


def _canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text:
        raise ValueError("Expected non-empty base64url string")
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


def _b64std_nopad_encode(data: bytes) -> bytes:
    return base64.b64encode(data).rstrip(b"=")


def _b64std_nopad_decode(data: bytes) -> bytes:
    if not data:
        return b""
    pad = b"=" * (-len(data) % 4)
    decoded = base64.b64decode(data + pad, validate=True)
    if _b64std_nopad_encode(decoded) != data:
        raise ValueError("Non-canonical unpadded base64")
    return decoded


def hkdf_sha256(ikm: bytes, *, salt: bytes = b"", info: bytes = b"", length: int = 32) -> bytes:
    """RFC 5869 HKDF using HMAC-SHA256."""
    if length < 0 or length > 255 * 32:
        raise ValueError("HKDF output length out of bounds")
    actual_salt = salt if salt else (b"\x00" * 32)
    prk = hmac.new(actual_salt, ikm, hashlib.sha256).digest()
    okm = bytearray()
    prev = b""
    counter = 1
    while len(okm) < length:
        prev = hmac.new(prk, prev + info + bytes([counter]), hashlib.sha256).digest()
        okm.extend(prev)
        counter += 1
    return bytes(okm[:length])


def _rotl32(v: int, c: int) -> int:
    return ((v << c) | (v >> (32 - c))) & 0xFFFFFFFF


def _quarter_round(state: List[int], a: int, b: int, c: int, d: int) -> None:
    state[a] = (state[a] + state[b]) & 0xFFFFFFFF
    state[d] = _rotl32(state[d] ^ state[a], 16)
    state[c] = (state[c] + state[d]) & 0xFFFFFFFF
    state[b] = _rotl32(state[b] ^ state[c], 12)
    state[a] = (state[a] + state[b]) & 0xFFFFFFFF
    state[d] = _rotl32(state[d] ^ state[a], 8)
    state[c] = (state[c] + state[d]) & 0xFFFFFFFF
    state[b] = _rotl32(state[b] ^ state[c], 7)


def _chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    constants = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)
    key_words = struct.unpack("<8I", key)
    nonce_words = struct.unpack("<3I", nonce)
    initial = list(constants) + list(key_words) + [counter & 0xFFFFFFFF] + list(nonce_words)
    working = list(initial)
    for _ in range(10):
        _quarter_round(working, 0, 4, 8, 12)
        _quarter_round(working, 1, 5, 9, 13)
        _quarter_round(working, 2, 6, 10, 14)
        _quarter_round(working, 3, 7, 11, 15)
        _quarter_round(working, 0, 5, 10, 15)
        _quarter_round(working, 1, 6, 11, 12)
        _quarter_round(working, 2, 7, 8, 13)
        _quarter_round(working, 3, 4, 9, 14)
    out = [(w + i) & 0xFFFFFFFF for w, i in zip(working, initial)]
    return struct.pack("<16I", *out)


def _chacha20_xor(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20 requires 32-byte key and 12-byte nonce")
    out = bytearray(len(data))
    blk_idx = counter
    pos = 0
    total = len(data)
    while pos < total:
        stream = _chacha20_block(key, blk_idx, nonce)
        chunk = data[pos : pos + 64]
        for i, b in enumerate(chunk):
            out[pos + i] = b ^ stream[i]
        pos += len(chunk)
        blk_idx = (blk_idx + 1) & 0xFFFFFFFF
    return bytes(out)


_POLY1305_P = (1 << 130) - 5


def _poly1305_mac(one_time_key: bytes, msg: bytes) -> bytes:
    if len(one_time_key) != 32:
        raise ValueError("Poly1305 requires a 32-byte one-time key")
    r = int.from_bytes(one_time_key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(one_time_key[16:32], "little")
    acc = 0
    for off in range(0, len(msg), 16):
        block = msg[off : off + 16]
        n = int.from_bytes(block + b"\x01", "little")
        acc = ((acc + n) * r) % _POLY1305_P
    tag_int = (acc + s) & ((1 << 128) - 1)
    return tag_int.to_bytes(16, "little")


def _pad16(data_len: int) -> bytes:
    rem = data_len % 16
    return b"" if rem == 0 else b"\x00" * (16 - rem)


def _chacha20_poly1305_encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    """RFC 8439 ChaCha20-Poly1305 AEAD encrypt; returns ciphertext || 16-byte tag."""
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20-Poly1305 requires 32-byte key and 12-byte nonce")
    otk = _chacha20_block(key, 0, nonce)[:32]
    ct = _chacha20_xor(key, 1, nonce, plaintext)
    mac_data = aad + _pad16(len(aad)) + ct + _pad16(len(ct)) + struct.pack("<QQ", len(aad), len(ct))
    tag = _poly1305_mac(otk, mac_data)
    return ct + tag


def _chacha20_poly1305_decrypt(key: bytes, nonce: bytes, ct_and_tag: bytes, aad: bytes = b"") -> bytes:
    """RFC 8439 ChaCha20-Poly1305 AEAD decrypt with constant-time tag verification."""
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20-Poly1305 requires 32-byte key and 12-byte nonce")
    if len(ct_and_tag) < 16:
        raise ValueError("AEAD ciphertext too short")
    ct = ct_and_tag[:-16]
    tag = ct_and_tag[-16:]
    otk = _chacha20_block(key, 0, nonce)[:32]
    mac_data = aad + _pad16(len(aad)) + ct + _pad16(len(ct)) + struct.pack("<QQ", len(aad), len(ct))
    expected = _poly1305_mac(otk, mac_data)
    if not hmac.compare_digest(tag, expected):
        raise ValueError("AEAD authentication failed")
    return _chacha20_xor(key, 1, nonce, ct)


# ---------------------------------------------------------------------------
# #301 RFC 7748 X25519
# ---------------------------------------------------------------------------

_X25519_P = (1 << 255) - 19
_X25519_A24 = 121665
_X25519_BASEPOINT = bytes([9]) + bytes(31)


def _clamp_x25519_scalar(scalar: bytes) -> bytes:
    b = bytearray(scalar)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return bytes(b)


def _cswap(swap: int, x_2: int, x_3: int) -> Tuple[int, int]:
    mask = -swap
    dummy = mask & (x_2 ^ x_3)
    return x_2 ^ dummy, x_3 ^ dummy


def _x25519_scalarmult(scalar: bytes, u_coord: bytes) -> bytes:
    if len(scalar) != 32 or len(u_coord) != 32:
        raise ValueError("X25519 scalar and coordinate must be 32 bytes")
    k = int.from_bytes(_clamp_x25519_scalar(scalar), "little")
    u_arr = bytearray(u_coord)
    u_arr[31] &= 127
    u = int.from_bytes(u_arr, "little") % _X25519_P

    x_1 = u
    x_2 = 1
    z_2 = 0
    x_3 = u
    z_3 = 1
    swap = 0
    p = _X25519_P

    for t in range(254, -1, -1):
        k_t = (k >> t) & 1
        swap ^= k_t
        x_2, x_3 = _cswap(swap, x_2, x_3)
        z_2, z_3 = _cswap(swap, z_2, z_3)
        swap = k_t

        a = (x_2 + z_2) % p
        aa = (a * a) % p
        b = (x_2 - z_2) % p
        bb = (b * b) % p
        e = (aa - bb) % p
        c = (x_3 + z_3) % p
        d = (x_3 - z_3) % p
        da = (d * a) % p
        cb = (c * b) % p
        x_3 = pow((da + cb) % p, 2, p)
        z_3 = (x_1 * pow((da - cb) % p, 2, p)) % p
        x_2 = (aa * bb) % p
        z_2 = (e * (aa + _X25519_A24 * e)) % p

    x_2, x_3 = _cswap(swap, x_2, x_3)
    z_2, z_3 = _cswap(swap, z_2, z_3)
    res = (x_2 * pow(z_2, p - 2, p)) % p
    return res.to_bytes(32, "little")


def x25519_keygen(seed: Optional[bytes] = None) -> Tuple[bytes, bytes]:
    """Generate an X25519 keypair ``(private_key, public_key)`` (32 bytes each)."""
    raw = secrets.token_bytes(32) if seed is None else seed
    if len(raw) != 32:
        raise ValueError("X25519 seed must be 32 bytes")
    priv = _clamp_x25519_scalar(raw)
    pub = _x25519_scalarmult(priv, _X25519_BASEPOINT)
    return priv, pub


def x25519_shared(private_key: bytes, peer_public_key: bytes) -> bytes:
    """Compute an RFC 7748 X25519 shared secret, rejecting low-order all-zero outputs."""
    shared = _x25519_scalarmult(private_key, peer_public_key)
    if hmac.compare_digest(shared, b"\x00" * 32):
        raise ValueError("Rejected low-order X25519 peer public key (all-zero shared secret)")
    return shared


# ---------------------------------------------------------------------------
# #301 FIPS 203 ML-KEM-768 (q=3329, n=256, k=3, eta1=2, eta2=2, du=10, dv=4)
# ---------------------------------------------------------------------------

_MLKEM_Q = 3329
_MLKEM_N = 256
_MLKEM_K = 3
_MLKEM_ETA1 = 2
_MLKEM_ETA2 = 2
_MLKEM_DU = 10
_MLKEM_DV = 4
_MLKEM_INV128 = 3303  # 128^-1 mod 3329
_MLKEM_EK_LEN = 384 * _MLKEM_K + 32  # 1184
_MLKEM_DK_PKE_LEN = 384 * _MLKEM_K  # 1152
_MLKEM_DK_LEN = _MLKEM_DK_PKE_LEN + _MLKEM_EK_LEN + 64  # 2400
_MLKEM_CT_LEN = 32 * (_MLKEM_DU * _MLKEM_K + _MLKEM_DV)  # 1088
_XSYNC3_CT_LEN = 32 + _MLKEM_CT_LEN  # 1120
_XSYNC3_PK_LEN = 32 + _MLKEM_EK_LEN  # 1216
_XSYNC3_SK_LEN = 32 + _MLKEM_DK_LEN  # 2432


def _bitrev7(x: int) -> int:
    r = 0
    for i in range(7):
        r = (r << 1) | ((x >> i) & 1)
    return r


_MLKEM_ZETAS: Tuple[int, ...] = tuple(pow(17, _bitrev7(i), _MLKEM_Q) for i in range(128))
_MLKEM_GAMMAS: Tuple[int, ...] = tuple(pow(17, 2 * _bitrev7(i) + 1, _MLKEM_Q) for i in range(128))


def _mlkem_h(data: bytes) -> bytes:
    return hashlib.sha3_256(data).digest()


def _mlkem_j(data: bytes) -> bytes:
    return hashlib.shake_256(data).digest(32)


def _mlkem_g(data: bytes) -> Tuple[bytes, bytes]:
    digest = hashlib.sha3_512(data).digest()
    return digest[:32], digest[32:]


def _mlkem_prf(eta: int, seed: bytes, nonce: int) -> bytes:
    return hashlib.shake_256(seed + bytes([nonce & 0xFF])).digest(64 * eta)


def _sample_ntt(rho_ij: bytes) -> List[int]:
    """FIPS 203 Algorithm 7 SampleNTT over SHAKE128 stream."""
    out: List[int] = []
    stream_len = 840
    while True:
        buf = hashlib.shake_128(rho_ij).digest(stream_len)
        i = 0
        while len(out) < _MLKEM_N and i + 2 < stream_len:
            d1 = buf[i] + ((buf[i + 1] & 0x0F) << 8)
            d2 = (buf[i + 1] >> 4) + (buf[i + 2] << 4)
            if d1 < _MLKEM_Q:
                out.append(d1)
            if d2 < _MLKEM_Q and len(out) < _MLKEM_N:
                out.append(d2)
            i += 3
        if len(out) == _MLKEM_N:
            return out
        out.clear()
        stream_len *= 2


def _sample_poly_cbd(eta: int, buf: bytes) -> List[int]:
    """FIPS 203 Algorithm 8 SamplePolyCBD_eta."""
    bits = [((buf[i >> 3] >> (i & 7)) & 1) for i in range(len(buf) * 8)]
    f = [0] * _MLKEM_N
    stride = 2 * eta
    for i in range(_MLKEM_N):
        base = i * stride
        x = sum(bits[base : base + eta])
        y = sum(bits[base + eta : base + stride])
        f[i] = (x - y) % _MLKEM_Q
    return f


def _mlkem_ntt(poly: Sequence[int]) -> List[int]:
    """FIPS 203 Algorithm 9 NTT over Z_3329[X]/(X^256 + 1)."""
    f = [x % _MLKEM_Q for x in poly]
    k = 1
    length = 128
    q = _MLKEM_Q
    while length >= 2:
        for start in range(0, _MLKEM_N, 2 * length):
            zeta = _MLKEM_ZETAS[k]
            k += 1
            for j in range(start, start + length):
                t = (zeta * f[j + length]) % q
                f[j + length] = (f[j] - t) % q
                f[j] = (f[j] + t) % q
        length >>= 1
    return f


def _mlkem_intt(f_hat: Sequence[int]) -> List[int]:
    """FIPS 203 Algorithm 10 Inverse NTT over Z_3329[X]/(X^256 + 1)."""
    f = [x % _MLKEM_Q for x in f_hat]
    k = 127
    length = 2
    q = _MLKEM_Q
    while length <= 128:
        for start in range(0, _MLKEM_N, 2 * length):
            zeta = _MLKEM_ZETAS[k]
            k -= 1
            for j in range(start, start + length):
                t = f[j]
                f[j] = (t + f[j + length]) % q
                f[j + length] = (zeta * (f[j + length] - t)) % q
        length <<= 1
    inv = _MLKEM_INV128
    return [(x * inv) % q for x in f]


def _multiply_ntts(f_hat: Sequence[int], g_hat: Sequence[int]) -> List[int]:
    """FIPS 203 Algorithm 11 MultiplyNTTs."""
    h = [0] * _MLKEM_N
    q = _MLKEM_Q
    for i in range(128):
        idx = 2 * i
        a0, a1 = f_hat[idx], f_hat[idx + 1]
        b0, b1 = g_hat[idx], g_hat[idx + 1]
        gamma = _MLKEM_GAMMAS[i]
        h[idx] = (a0 * b0 + a1 * b1 * gamma) % q
        h[idx + 1] = (a0 * b1 + a1 * b0) % q
    return h


def _poly_add(a: Sequence[int], b: Sequence[int]) -> List[int]:
    q = _MLKEM_Q
    return [(x + y) % q for x, y in zip(a, b)]


def _poly_sub(a: Sequence[int], b: Sequence[int]) -> List[int]:
    q = _MLKEM_Q
    return [(x - y) % q for x, y in zip(a, b)]


def _compress_d(x: int, d: int) -> int:
    return (((x % _MLKEM_Q) << d) + (_MLKEM_Q // 2)) // _MLKEM_Q & ((1 << d) - 1)


def _decompress_d(y: int, d: int) -> int:
    return ((y * _MLKEM_Q) + (1 << (d - 1))) >> d


def _byte_encode(poly: Sequence[int], d: int) -> bytes:
    """FIPS 203 Algorithm 5 ByteEncode_d."""
    bits = 0
    nbits = 0
    out = bytearray()
    mask = (1 << d) - 1
    for coeff in poly:
        bits |= (coeff & mask) << nbits
        nbits += d
        while nbits >= 8:
            out.append(bits & 0xFF)
            bits >>= 8
            nbits -= 8
    if nbits:
        out.append(bits & 0xFF)
    return bytes(out)


def _byte_decode(data: bytes, d: int) -> List[int]:
    """FIPS 203 Algorithm 6 ByteDecode_d."""
    expected = 32 * d
    if len(data) != expected:
        raise ValueError(f"ByteDecode_{d} expected {expected} bytes, got {len(data)}")
    m = _MLKEM_Q if d == 12 else (1 << d)
    mask = (1 << d) - 1
    out: List[int] = []
    bits = 0
    nbits = 0
    for byte in data:
        bits |= byte << nbits
        nbits += 8
        while nbits >= d and len(out) < _MLKEM_N:
            out.append((bits & mask) % m)
            bits >>= d
            nbits -= d
    return out


def _kpke_keygen(d: bytes) -> Tuple[bytes, bytes]:
    rho, sigma = _mlkem_g(d + bytes([_MLKEM_K]))
    n_idx = 0
    a_hat = [
        [_sample_ntt(rho + bytes([j, i])) for j in range(_MLKEM_K)]
        for i in range(_MLKEM_K)
    ]
    s_vec = []
    for _ in range(_MLKEM_K):
        s_vec.append(_sample_poly_cbd(_MLKEM_ETA1, _mlkem_prf(_MLKEM_ETA1, sigma, n_idx)))
        n_idx += 1
    e_vec = []
    for _ in range(_MLKEM_K):
        e_vec.append(_sample_poly_cbd(_MLKEM_ETA1, _mlkem_prf(_MLKEM_ETA1, sigma, n_idx)))
        n_idx += 1
    s_hat = [_mlkem_ntt(p) for p in s_vec]
    e_hat = [_mlkem_ntt(p) for p in e_vec]
    t_hat = []
    for i in range(_MLKEM_K):
        acc = e_hat[i]
        for j in range(_MLKEM_K):
            acc = _poly_add(acc, _multiply_ntts(a_hat[i][j], s_hat[j]))
        t_hat.append(acc)
    ek_pke = b"".join(_byte_encode(p, 12) for p in t_hat) + rho
    dk_pke = b"".join(_byte_encode(p, 12) for p in s_hat)
    return ek_pke, dk_pke


def _kpke_encrypt(ek_pke: bytes, m: bytes, r: bytes) -> bytes:
    t_hat = [_byte_decode(ek_pke[384 * i : 384 * (i + 1)], 12) for i in range(_MLKEM_K)]
    rho = ek_pke[384 * _MLKEM_K :]
    n_idx = 0
    a_hat_t = [
        [_sample_ntt(rho + bytes([i, j])) for j in range(_MLKEM_K)]
        for i in range(_MLKEM_K)
    ]
    y_vec = []
    for _ in range(_MLKEM_K):
        y_vec.append(_sample_poly_cbd(_MLKEM_ETA1, _mlkem_prf(_MLKEM_ETA1, r, n_idx)))
        n_idx += 1
    e1_vec = []
    for _ in range(_MLKEM_K):
        e1_vec.append(_sample_poly_cbd(_MLKEM_ETA2, _mlkem_prf(_MLKEM_ETA2, r, n_idx)))
        n_idx += 1
    e2 = _sample_poly_cbd(_MLKEM_ETA2, _mlkem_prf(_MLKEM_ETA2, r, n_idx))
    y_hat = [_mlkem_ntt(p) for p in y_vec]
    u_vec = []
    for i in range(_MLKEM_K):
        acc = [0] * _MLKEM_N
        for j in range(_MLKEM_K):
            acc = _poly_add(acc, _multiply_ntts(a_hat_t[i][j], y_hat[j]))
        u_vec.append(_poly_add(_mlkem_intt(acc), e1_vec[i]))
    mu = [_decompress_d(bit, 1) for bit in _byte_decode(m, 1)]
    v_acc = [0] * _MLKEM_N
    for j in range(_MLKEM_K):
        v_acc = _poly_add(v_acc, _multiply_ntts(t_hat[j], y_hat[j]))
    v = _poly_add(_poly_add(_mlkem_intt(v_acc), e2), mu)
    c1 = b"".join(
        _byte_encode([_compress_d(x, _MLKEM_DU) for x in u_vec[i]], _MLKEM_DU)
        for i in range(_MLKEM_K)
    )
    c2 = _byte_encode([_compress_d(x, _MLKEM_DV) for x in v], _MLKEM_DV)
    return c1 + c2


def _kpke_decrypt(dk_pke: bytes, c: bytes) -> bytes:
    c1_len = 32 * _MLKEM_DU * _MLKEM_K
    c1, c2 = c[:c1_len], c[c1_len:]
    stride = 32 * _MLKEM_DU
    u_vec = [
        [_decompress_d(x, _MLKEM_DU) for x in _byte_decode(c1[stride * i : stride * (i + 1)], _MLKEM_DU)]
        for i in range(_MLKEM_K)
    ]
    v = [_decompress_d(x, _MLKEM_DV) for x in _byte_decode(c2, _MLKEM_DV)]
    s_hat = [_byte_decode(dk_pke[384 * i : 384 * (i + 1)], 12) for i in range(_MLKEM_K)]
    acc = [0] * _MLKEM_N
    for j in range(_MLKEM_K):
        acc = _poly_add(acc, _multiply_ntts(s_hat[j], _mlkem_ntt(u_vec[j])))
    w = _poly_sub(v, _mlkem_intt(acc))
    return _byte_encode([_compress_d(x, 1) for x in w], 1)


def _ct_select(cond_first: bool, a: bytes, b: bytes) -> bytes:
    diff = 0 if cond_first else 1
    mask = (-diff) & 0xFF
    inv_mask = mask ^ 0xFF
    return bytes((x & inv_mask) | (y & mask) for x, y in zip(a, b))


def _validate_mlkem_ek(ek: bytes) -> None:
    if len(ek) != _MLKEM_EK_LEN:
        raise ValueError(f"ML-KEM-768 encapsulation key must be {_MLKEM_EK_LEN} bytes")
    encoded_t = ek[:_MLKEM_DK_PKE_LEN]
    reencoded = b"".join(
        _byte_encode(_byte_decode(encoded_t[384 * i : 384 * (i + 1)], 12), 12)
        for i in range(_MLKEM_K)
    )
    if reencoded != encoded_t:
        raise ValueError("ML-KEM-768 encapsulation key failed modulus check")


def mlkem768_keygen(d: Optional[bytes] = None, z: Optional[bytes] = None) -> Tuple[bytes, bytes]:
    """Generate a FIPS 203 ML-KEM-768 keypair ``(decapsulation_key, encapsulation_key)``."""
    seed_d = secrets.token_bytes(32) if d is None else d
    seed_z = secrets.token_bytes(32) if z is None else z
    if len(seed_d) != 32 or len(seed_z) != 32:
        raise ValueError("ML-KEM-768 seeds d and z must be 32 bytes each")
    ek_pke, dk_pke = _kpke_keygen(seed_d)
    dk = dk_pke + ek_pke + _mlkem_h(ek_pke) + seed_z
    return dk, ek_pke


def mlkem768_encapsulate(ek: bytes, m: Optional[bytes] = None) -> Tuple[bytes, bytes]:
    """FIPS 203 ML-KEM-768 encapsulate returning ``(ciphertext_1088, shared_secret_32)``."""
    _validate_mlkem_ek(ek)
    msg = secrets.token_bytes(32) if m is None else m
    if len(msg) != 32:
        raise ValueError("ML-KEM-768 randomness m must be 32 bytes")
    k_shared, r = _mlkem_g(msg + _mlkem_h(ek))
    ct = _kpke_encrypt(ek, msg, r)
    return ct, k_shared


def mlkem768_decapsulate(ct: bytes, dk: bytes) -> bytes:
    """FIPS 203 ML-KEM-768 decapsulate with implicit rejection on invalid ciphertext."""
    if len(ct) != _MLKEM_CT_LEN:
        raise ValueError(f"ML-KEM-768 ciphertext must be {_MLKEM_CT_LEN} bytes")
    if len(dk) != _MLKEM_DK_LEN:
        raise ValueError(f"ML-KEM-768 decapsulation key must be {_MLKEM_DK_LEN} bytes")
    dk_pke = dk[:_MLKEM_DK_PKE_LEN]
    ek_pke = dk[_MLKEM_DK_PKE_LEN : _MLKEM_DK_PKE_LEN + _MLKEM_EK_LEN]
    h = dk[_MLKEM_DK_PKE_LEN + _MLKEM_EK_LEN : _MLKEM_DK_PKE_LEN + _MLKEM_EK_LEN + 32]
    z = dk[_MLKEM_DK_PKE_LEN + _MLKEM_EK_LEN + 32 :]
    if not hmac.compare_digest(_mlkem_h(ek_pke), h):
        raise ValueError("ML-KEM-768 decapsulation key hash check failed")
    m_prime = _kpke_decrypt(dk_pke, ct)
    k_prime, r_prime = _mlkem_g(m_prime + h)
    k_bar = _mlkem_j(z + ct)
    c_prime = _kpke_encrypt(ek_pke, m_prime, r_prime)
    ok = hmac.compare_digest(ct, c_prime)
    return _ct_select(ok, k_prime, k_bar)


def _xsync3_combine(
    ss_mlkem: bytes,
    ss_x25519: bytes,
    eph_x25519_pk: bytes,
    recipient_x25519_pk: bytes,
) -> bytes:
    return hashlib.sha3_256(
        b"XENO-XSYNC3-HYBRID-v1"
        + ss_mlkem
        + ss_x25519
        + eph_x25519_pk
        + recipient_x25519_pk
    ).digest()


def xsync3_hybrid_keygen() -> Tuple[bytes, bytes]:
    """Generate a hybrid X25519 + ML-KEM-768 keypair ``(secret_key_2432, public_key_1216)``."""
    x_sk, x_pk = x25519_keygen()
    m_dk, m_ek = mlkem768_keygen()
    return x_sk + m_dk, x_pk + m_ek


def xsync3_hybrid_encapsulate(recipient_pk: bytes) -> Tuple[bytes, bytes]:
    """Hybrid encapsulate returning ``(ciphertext_1120, shared_secret_32)``."""
    if len(recipient_pk) != _XSYNC3_PK_LEN:
        raise ValueError(f"XSYNC3 public key must be {_XSYNC3_PK_LEN} bytes")
    recip_x_pk = recipient_pk[:32]
    recip_m_ek = recipient_pk[32:]
    eph_x_sk, eph_x_pk = x25519_keygen()
    ss_x25519 = x25519_shared(eph_x_sk, recip_x_pk)
    ct_mlkem, ss_mlkem = mlkem768_encapsulate(recip_m_ek)
    ss = _xsync3_combine(ss_mlkem, ss_x25519, eph_x_pk, recip_x_pk)
    return eph_x_pk + ct_mlkem, ss


def xsync3_hybrid_decapsulate(ciphertext: bytes, recipient_sk: bytes) -> bytes:
    """Hybrid decapsulate returning the 32-byte combined shared secret."""
    if len(ciphertext) != _XSYNC3_CT_LEN:
        raise ValueError(f"XSYNC3 ciphertext must be {_XSYNC3_CT_LEN} bytes")
    if len(recipient_sk) != _XSYNC3_SK_LEN:
        raise ValueError(f"XSYNC3 secret key must be {_XSYNC3_SK_LEN} bytes")
    x_sk = recipient_sk[:32]
    m_dk = recipient_sk[32:]
    eph_x_pk = ciphertext[:32]
    ct_mlkem = ciphertext[32:]
    recip_x_pk = _x25519_scalarmult(x_sk, _X25519_BASEPOINT)
    ss_x25519 = x25519_shared(x_sk, eph_x_pk)
    ss_mlkem = mlkem768_decapsulate(ct_mlkem, m_dk)
    return _xsync3_combine(ss_mlkem, ss_x25519, eph_x_pk, recip_x_pk)


def xsync3_encrypt_bundle(
    payload: Mapping[str, Any],
    recipient_pk: bytes,
    *,
    aad: bytes = b"",
) -> str:
    """Encrypt a JSON mapping sync bundle using hybrid X25519 + ML-KEM-768 + ChaCha20-Poly1305."""
    if not isinstance(payload, Mapping):
        raise TypeError("XSYNC3 payload must be a mapping")
    raw_json = _canonical_json(dict(payload))
    if len(raw_json) > XSYNC3_MAX_PLAINTEXT_BYTES:
        raise ValueError("XSYNC3 plaintext exceeds maximum allowed size")
    compressed = zlib.compress(raw_json, level=6)
    kem_ct, ss = xsync3_hybrid_encapsulate(recipient_pk)
    aead_key = hkdf_sha256(ss, salt=kem_ct[:32], info=b"XENO-XSYNC3-AEAD-v1", length=32)
    nonce = secrets.token_bytes(12)
    header = XSYNC3_MAGIC + XSYNC3_VERSION + kem_ct + nonce
    ct_and_tag = _chacha20_poly1305_encrypt(aead_key, nonce, compressed, aad=header + aad)
    return base64.b64encode(header + ct_and_tag).decode("ascii")


def xsync3_decrypt_bundle(
    b64_blob: str,
    recipient_sk: bytes,
    *,
    aad: bytes = b"",
) -> Dict[str, Any]:
    """Decrypt and authenticate an ``XSYNC3`` base64 bundle."""
    if not isinstance(b64_blob, str):
        raise ValueError("XSYNC3 bundle must be a base64 string")
    stripped = b64_blob.strip()
    if len(stripped) > XSYNC3_MAX_BUNDLE_B64:
        raise ValueError("XSYNC3 bundle exceeds maximum allowed size")
    try:
        blob = base64.b64decode(stripped, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 XSYNC3 bundle") from exc
    hdr_len = len(XSYNC3_MAGIC) + 1 + _XSYNC3_CT_LEN + 12
    if len(blob) < hdr_len + 16:
        raise ValueError("XSYNC3 bundle too short")
    if blob[:6] != XSYNC3_MAGIC or blob[6:7] != XSYNC3_VERSION:
        raise ValueError("Invalid XSYNC3 header or version")
    kem_ct = blob[7 : 7 + _XSYNC3_CT_LEN]
    nonce = blob[7 + _XSYNC3_CT_LEN : hdr_len]
    ct_and_tag = blob[hdr_len:]
    header = blob[:hdr_len]
    ss = xsync3_hybrid_decapsulate(kem_ct, recipient_sk)
    aead_key = hkdf_sha256(ss, salt=kem_ct[:32], info=b"XENO-XSYNC3-AEAD-v1", length=32)
    compressed = _chacha20_poly1305_decrypt(aead_key, nonce, ct_and_tag, aad=header + aad)
    try:
        decomp = zlib.decompressobj()
        raw = decomp.decompress(compressed, XSYNC3_MAX_PLAINTEXT_BYTES + 1)
        if len(raw) > XSYNC3_MAX_PLAINTEXT_BYTES or decomp.unconsumed_tail:
            raise ValueError("Decompressed XSYNC3 payload exceeds size limit")
        tail = decomp.flush()
        if len(raw) + len(tail) > XSYNC3_MAX_PLAINTEXT_BYTES or not decomp.eof:
            raise ValueError("Decompressed XSYNC3 payload invalid or too large")
        obj = json.loads((raw + tail).decode("utf-8"))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Corrupt XSYNC3 payload") from exc
    if not isinstance(obj, dict):
        raise ValueError("Decrypted XSYNC3 payload must be a JSON object")
    return obj


# ---------------------------------------------------------------------------
# #314 Pure-Python RFC 8032 Ed25519 & XVM Snapshot Signing
# ---------------------------------------------------------------------------

_ED_P = (1 << 255) - 19
_ED_L = (1 << 252) + 27742317777372353535851937790883648493
_ED_D = (-121665 * pow(121666, _ED_P - 2, _ED_P)) % _ED_P
_ED_I = pow(2, (_ED_P - 1) // 4, _ED_P)

_EdPoint = Tuple[int, int, int, int]  # extended coords (X, Y, Z, T)


def _ed_recover_x(y: int, sign: int) -> Optional[int]:
    if y >= _ED_P:
        return None
    p = _ED_P
    x2 = ((y * y - 1) * pow(_ED_D * y * y + 1, p - 2, p)) % p
    if x2 == 0:
        return 0 if sign == 0 else None
    x = pow(x2, (p + 3) // 8, p)
    if (x * x - x2) % p != 0:
        x = (x * _ED_I) % p
    if (x * x - x2) % p != 0:
        return None
    if (x & 1) != sign:
        x = p - x
    return x


_ED_BY = (4 * pow(5, _ED_P - 2, _ED_P)) % _ED_P
_ED_BX = _ed_recover_x(_ED_BY, 0)
assert _ED_BX is not None
_ED_BASE: _EdPoint = (_ED_BX, _ED_BY, 1, (_ED_BX * _ED_BY) % _ED_P)
_ED_NEUTRAL: _EdPoint = (0, 1, 1, 0)


def _ed_point_add(p1: _EdPoint, p2: _EdPoint) -> _EdPoint:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    p = _ED_P
    a = ((y1 - x1) * (y2 - x2)) % p
    b = ((y1 + x1) * (y2 + x2)) % p
    c = (2 * t1 * t2 * _ED_D) % p
    d = (2 * z1 * z2) % p
    e = (b - a) % p
    f = (d - c) % p
    g = (d + c) % p
    h = (b + a) % p
    return ((e * f) % p, (g * h) % p, (f * g) % p, (e * h) % p)


def _ed_point_mul(scalar: int, point: _EdPoint) -> _EdPoint:
    res = _ED_NEUTRAL
    cur = point
    k = scalar
    while k > 0:
        if k & 1:
            res = _ed_point_add(res, cur)
        cur = _ed_point_add(cur, cur)
        k >>= 1
    return res


def _ed_point_equal(p1: _EdPoint, p2: _EdPoint) -> bool:
    x1, y1, z1, _ = p1
    x2, y2, z2, _ = p2
    p = _ED_P
    return ((x1 * z2 - x2 * z1) % p == 0) and ((y1 * z2 - y2 * z1) % p == 0)


def _ed_point_compress(point: _EdPoint) -> bytes:
    x, y, z, _ = point
    zi = pow(z, _ED_P - 2, _ED_P)
    ax = (x * zi) % _ED_P
    ay = (y * zi) % _ED_P
    return (ay | ((ax & 1) << 255)).to_bytes(32, "little")


def _ed_point_decompress(data: bytes) -> Optional[_EdPoint]:
    if len(data) != 32:
        return None
    y_int = int.from_bytes(data, "little")
    sign = y_int >> 255
    y = y_int & ((1 << 255) - 1)
    x = _ed_recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, (x * y) % _ED_P)


def _ed_secret_expand(seed: bytes) -> Tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("Ed25519 secret seed must be 32 bytes")
    h = bytearray(hashlib.sha512(seed).digest())
    h[0] &= 248
    h[31] &= 127
    h[31] |= 64
    a = int.from_bytes(h[:32], "little")
    prefix = bytes(h[32:])
    return a, prefix


def ed25519_keygen(seed: Optional[bytes] = None) -> Tuple[bytes, bytes]:
    """Generate an RFC 8032 Ed25519 keypair ``(secret_seed_32, public_key_32)``."""
    raw = secrets.token_bytes(32) if seed is None else seed
    a, _ = _ed_secret_expand(raw)
    pub = _ed_point_compress(_ed_point_mul(a, _ED_BASE))
    return raw, pub


def ed25519_sign(secret_key: bytes, message: bytes) -> bytes:
    """Sign ``message`` under RFC 8032 Ed25519; accepts 32-byte seed or 64-byte seed||pub."""
    if not isinstance(message, (bytes, bytearray)):
        raise TypeError("Ed25519 message must be bytes")
    if len(secret_key) == 32:
        seed = secret_key
        a, prefix = _ed_secret_expand(seed)
        pub = _ed_point_compress(_ed_point_mul(a, _ED_BASE))
    elif len(secret_key) == 64:
        seed = secret_key[:32]
        a, prefix = _ed_secret_expand(seed)
        pub = secret_key[32:]
    else:
        raise ValueError("Ed25519 secret key must be 32 bytes (seed) or 64 bytes (seed||pub)")
    msg = bytes(message)
    r = int.from_bytes(hashlib.sha512(prefix + msg).digest(), "little") % _ED_L
    r_enc = _ed_point_compress(_ed_point_mul(r, _ED_BASE))
    k = int.from_bytes(hashlib.sha512(r_enc + pub + msg).digest(), "little") % _ED_L
    s = (r + k * a) % _ED_L
    return r_enc + s.to_bytes(32, "little")


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify an RFC 8032 Ed25519 signature strictly (rejects non-canonical S >= L and invalid points)."""
    if not isinstance(public_key, (bytes, bytearray)) or not isinstance(signature, (bytes, bytearray)):
        return False
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_pt = _ed_point_decompress(bytes(public_key))
    r_pt = _ed_point_decompress(bytes(signature[:32]))
    if a_pt is None or r_pt is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _ED_L:
        return False
    msg = bytes(message)
    k = int.from_bytes(hashlib.sha512(bytes(signature[:32]) + bytes(public_key) + msg).digest(), "little") % _ED_L
    lhs = _ed_point_mul(s, _ED_BASE)
    rhs = _ed_point_add(r_pt, _ed_point_mul(k, a_pt))
    return _ed_point_equal(lhs, rhs)


def seal_xvm_snapshot(
    snapshot_bytes: bytes,
    secret_key: bytes,
    *,
    metadata: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a tamper-evident Ed25519-signed envelope for an XVM snapshot blob."""
    if not isinstance(snapshot_bytes, (bytes, bytearray)):
        raise TypeError("snapshot_bytes must be bytes")
    data = bytes(snapshot_bytes)
    _, pub = ed25519_keygen(secret_key[:32] if len(secret_key) == 64 else secret_key)
    header: Dict[str, Any] = {
        "format": "xvm-snap-v1",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "sha3_256": hashlib.sha3_256(data).hexdigest(),
        "metadata": dict(metadata) if metadata is not None else {},
    }
    signing_input = b"XENO-XVM-SNAP-v1\n" + _canonical_json(header)
    sig = ed25519_sign(secret_key, signing_input)
    return {
        **header,
        "public_key": pub.hex(),
        "signature": sig.hex(),
    }


def verify_xvm_snapshot(
    snapshot_bytes: bytes,
    envelope: Mapping[str, Any],
    *,
    expected_public_key: Optional[bytes] = None,
) -> bool:
    """Verify an Ed25519-signed XVM snapshot envelope and optionally pin its public key."""
    if not isinstance(snapshot_bytes, (bytes, bytearray)) or not isinstance(envelope, Mapping):
        return False
    if envelope.get("format") != "xvm-snap-v1":
        return False
    data = bytes(snapshot_bytes)
    try:
        pub_hex = str(envelope["public_key"]).lower()
        sig_hex = str(envelope["signature"]).lower()
        pub = bytes.fromhex(pub_hex)
        sig = bytes.fromhex(sig_hex)
        size = int(envelope["size"])
        exp_sha256 = str(envelope["sha256"]).lower()
        exp_sha3 = str(envelope["sha3_256"]).lower()
        meta = envelope.get("metadata", {})
        if not isinstance(meta, Mapping):
            return False
    except Exception:
        return False
    if expected_public_key is not None and not hmac.compare_digest(pub, expected_public_key):
        return False
    if size != len(data):
        return False
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), exp_sha256):
        return False
    if not hmac.compare_digest(hashlib.sha3_256(data).hexdigest(), exp_sha3):
        return False
    header = {
        "format": "xvm-snap-v1",
        "size": size,
        "sha256": exp_sha256,
        "sha3_256": exp_sha3,
        "metadata": dict(meta),
    }
    signing_input = b"XENO-XVM-SNAP-v1\n" + _canonical_json(header)
    return ed25519_verify(pub, signing_input, sig)


# ---------------------------------------------------------------------------
# #302 Post-Quantum WOTS+/Merkle (SHA3-256) + Ed25519 Hybrid Manifest Signing
# ---------------------------------------------------------------------------

_WOTS_W = 16
_WOTS_LEN1 = 64
_WOTS_LEN2 = 3
_WOTS_LEN = _WOTS_LEN1 + _WOTS_LEN2  # 67


def _wots_base_digits(digest32: bytes) -> List[int]:
    if len(digest32) != 32:
        raise ValueError("WOTS+ expects a 32-byte digest")
    digits: List[int] = []
    for b in digest32:
        digits.append((b >> 4) & 0x0F)
        digits.append(b & 0x0F)
    csum = sum((_WOTS_W - 1) - d for d in digits)
    digits.append((csum >> 8) & 0x0F)
    digits.append((csum >> 4) & 0x0F)
    digits.append(csum & 0x0F)
    return digits


def _wots_chain(val: bytes, start: int, steps: int, pub_seed: bytes, leaf_idx: int, chain_idx: int) -> bytes:
    cur = val
    for step in range(start, start + steps):
        cur = hashlib.sha3_256(
            b"XENO-WOTS-v1"
            + pub_seed
            + struct.pack(">III", leaf_idx, chain_idx, step)
            + cur
        ).digest()
    return cur


def _wots_sk_element(sk_seed: bytes, leaf_idx: int, chain_idx: int) -> bytes:
    return hashlib.sha3_256(
        b"XENO-WOTS-SK-v1" + sk_seed + struct.pack(">II", leaf_idx, chain_idx)
    ).digest()


def _wots_leaf_pk(sk_seed: bytes, pub_seed: bytes, leaf_idx: int) -> bytes:
    endpoints = [
        _wots_chain(_wots_sk_element(sk_seed, leaf_idx, c), 0, _WOTS_W - 1, pub_seed, leaf_idx, c)
        for c in range(_WOTS_LEN)
    ]
    return hashlib.sha3_256(
        b"XENO-WOTS-PK-v1" + pub_seed + struct.pack(">I", leaf_idx) + b"".join(endpoints)
    ).digest()


def _mss_node_hash(pub_seed: bytes, level: int, index: int, left: bytes, right: bytes) -> bytes:
    return hashlib.sha3_256(
        b"XENO-MSS-NODE-v1" + pub_seed + struct.pack(">II", level, index) + left + right
    ).digest()


def _mss_build_levels(sk_seed: bytes, pub_seed: bytes, tree_height: int) -> List[List[bytes]]:
    leaf_count = 1 << tree_height
    levels: List[List[bytes]] = [[_wots_leaf_pk(sk_seed, pub_seed, i) for i in range(leaf_count)]]
    for level in range(tree_height):
        prev = levels[-1]
        nxt = [
            _mss_node_hash(pub_seed, level + 1, i // 2, prev[i], prev[i + 1])
            for i in range(0, len(prev), 2)
        ]
        levels.append(nxt)
    return levels


def pq_keygen(tree_height: int = 4) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Generate a hybrid Ed25519 + WOTS+/Merkle (SHA3-256) keypair ``(secret_key, public_key)``."""
    if isinstance(tree_height, bool) or not (1 <= tree_height <= 8):
        raise ValueError("tree_height must be an integer between 1 and 8")
    ed_sk, ed_pk = ed25519_keygen()
    sk_seed = secrets.token_bytes(32)
    pub_seed = secrets.token_bytes(32)
    levels = _mss_build_levels(sk_seed, pub_seed, tree_height)
    root = levels[-1][0]
    secret_key: Dict[str, Any] = {
        "scheme": "ed25519+wots-merkle-sha3-256",
        "ed25519_sk": ed_sk.hex(),
        "sk_seed": sk_seed.hex(),
        "pub_seed": pub_seed.hex(),
        "tree_height": tree_height,
        "next_index": 0,
        "used_indices": [],
    }
    public_key: Dict[str, Any] = {
        "scheme": "ed25519+wots-merkle-sha3-256",
        "ed25519_pk": ed_pk.hex(),
        "pub_seed": pub_seed.hex(),
        "tree_height": tree_height,
        "merkle_root": root.hex(),
    }
    return secret_key, public_key


def _manifest_digest(manifest: Mapping[str, Any]) -> bytes:
    return hashlib.sha3_256(b"XENO-PQ-MANIFEST-v1\n" + _canonical_json(dict(manifest))).digest()


def pq_sign_manifest(
    manifest: Mapping[str, Any],
    secret_key: Dict[str, Any],
    *,
    leaf_index: Optional[int] = None,
) -> Dict[str, Any]:
    """Sign an update manifest with both Ed25519 and WOTS+/Merkle (SHA3-256)."""
    if not isinstance(manifest, Mapping):
        raise TypeError("manifest must be a mapping")
    tree_height = int(secret_key["tree_height"])
    max_leaves = 1 << tree_height
    used: List[int] = list(secret_key.get("used_indices", []))
    idx = int(secret_key.get("next_index", 0)) if leaf_index is None else int(leaf_index)
    if not (0 <= idx < max_leaves):
        raise ValueError(f"WOTS+ Merkle leaf index {idx} exhausted/out of bounds (0..{max_leaves - 1})")
    if idx in used:
        raise ValueError(f"WOTS+ one-time leaf index {idx} was already used")

    ed_sk = bytes.fromhex(str(secret_key["ed25519_sk"]))
    sk_seed = bytes.fromhex(str(secret_key["sk_seed"]))
    pub_seed = bytes.fromhex(str(secret_key["pub_seed"]))

    digest = _manifest_digest(manifest)
    ed_sig = ed25519_sign(ed_sk, digest)

    digits = _wots_base_digits(digest)
    wots_sig = [
        _wots_chain(_wots_sk_element(sk_seed, idx, c), 0, digits[c], pub_seed, idx, c).hex()
        for c in range(_WOTS_LEN)
    ]
    levels = _mss_build_levels(sk_seed, pub_seed, tree_height)
    auth_path: List[str] = []
    cur_idx = idx
    for level in range(tree_height):
        sibling_idx = cur_idx ^ 1
        auth_path.append(levels[level][sibling_idx].hex())
        cur_idx >>= 1
    root = levels[-1][0]

    used.append(idx)
    secret_key["used_indices"] = used
    secret_key["next_index"] = max(int(secret_key.get("next_index", 0)), idx + 1)

    return {
        "format": "xeno-pq-manifest-v1",
        "manifest": json.loads(_canonical_json(dict(manifest)).decode("utf-8")),
        "digest_sha3_256": digest.hex(),
        "ed25519_sig": ed_sig.hex(),
        "pq_sig": {
            "leaf_index": idx,
            "wots_sig": wots_sig,
            "auth_path": auth_path,
            "merkle_root": root.hex(),
        },
    }


def pq_verify_manifest(signed_manifest: Mapping[str, Any], public_key: Mapping[str, Any]) -> bool:
    """Verify both Ed25519 and WOTS+/Merkle (SHA3-256) signatures on a signed manifest."""
    if not isinstance(signed_manifest, Mapping) or not isinstance(public_key, Mapping):
        return False
    if signed_manifest.get("format") != "xeno-pq-manifest-v1":
        return False
    try:
        manifest = signed_manifest["manifest"]
        if not isinstance(manifest, Mapping):
            return False
        claimed_digest_hex = str(signed_manifest["digest_sha3_256"]).lower()
        ed_sig = bytes.fromhex(str(signed_manifest["ed25519_sig"]))
        pq_sig = signed_manifest["pq_sig"]
        if not isinstance(pq_sig, Mapping):
            return False
        leaf_idx = int(pq_sig["leaf_index"])
        wots_sig_hex = pq_sig["wots_sig"]
        auth_path_hex = pq_sig["auth_path"]
        claimed_root = str(pq_sig["merkle_root"]).lower()

        ed_pk = bytes.fromhex(str(public_key["ed25519_pk"]))
        pub_seed = bytes.fromhex(str(public_key["pub_seed"]))
        tree_height = int(public_key["tree_height"])
        pinned_root = str(public_key["merkle_root"]).lower()
    except Exception:
        return False

    if not (1 <= tree_height <= 8) or not (0 <= leaf_idx < (1 << tree_height)):
        return False
    if len(pub_seed) != 32 or not _SHA256_HEX_RE.fullmatch(pinned_root):
        return False
    if not hmac.compare_digest(claimed_root, pinned_root):
        return False
    if not isinstance(wots_sig_hex, list) or len(wots_sig_hex) != _WOTS_LEN:
        return False
    if not isinstance(auth_path_hex, list) or len(auth_path_hex) != tree_height:
        return False

    digest = _manifest_digest(manifest)
    if not hmac.compare_digest(digest.hex(), claimed_digest_hex):
        return False
    if not ed25519_verify(ed_pk, digest, ed_sig):
        return False

    digits = _wots_base_digits(digest)
    try:
        endpoints = []
        for c in range(_WOTS_LEN):
            sig_el = bytes.fromhex(str(wots_sig_hex[c]))
            if len(sig_el) != 32:
                return False
            endpoints.append(
                _wots_chain(sig_el, digits[c], (_WOTS_W - 1) - digits[c], pub_seed, leaf_idx, c)
            )
        node = hashlib.sha3_256(
            b"XENO-WOTS-PK-v1" + pub_seed + struct.pack(">I", leaf_idx) + b"".join(endpoints)
        ).digest()
        cur_idx = leaf_idx
        for level, sib_hex in enumerate(auth_path_hex):
            sib = bytes.fromhex(str(sib_hex))
            if len(sib) != 32:
                return False
            if cur_idx & 1:
                node = _mss_node_hash(pub_seed, level + 1, cur_idx >> 1, sib, node)
            else:
                node = _mss_node_hash(pub_seed, level + 1, cur_idx >> 1, node, sib)
            cur_idx >>= 1
    except Exception:
        return False
    return hmac.compare_digest(node.hex(), pinned_root)


# ---------------------------------------------------------------------------
# #308 Pure-Python age v1 (Bech32 + X25519 + HKDF-SHA256 + ChaCha20-Poly1305 STREAM)
# ---------------------------------------------------------------------------

_BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32_GEN = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)


def _bech32_polymod(values: Sequence[int]) -> int:
    chk = 1
    for val in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ val
        for i, gen in enumerate(_BECH32_GEN):
            if (top >> i) & 1:
                chk ^= gen
    return chk


def _bech32_hrp_expand(hrp: str) -> List[int]:
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data: Sequence[int], frombits: int, tobits: int, pad: bool = True) -> List[int]:
    acc = 0
    bits = 0
    ret: List[int] = []
    maxv = (1 << tobits) - 1
    for value in data:
        if value < 0 or (value >> frombits):
            raise ValueError("Invalid value in convertbits")
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            ret.append((acc >> bits) & maxv)
    if pad:
        if bits:
            ret.append((acc << (tobits - bits)) & maxv)
    elif bits >= frombits or ((acc << (tobits - bits)) & maxv):
        raise ValueError("Invalid padding in Bech32 data")
    return ret


def _bech32_encode(hrp: str, payload: bytes) -> str:
    data5 = _convertbits(payload, 8, 5, pad=True)
    values = _bech32_hrp_expand(hrp) + data5
    polymod = _bech32_polymod(values + [0] * 6) ^ 1
    checksum = [(polymod >> (5 * (5 - i))) & 31 for i in range(6)]
    return f"{hrp}1" + "".join(_BECH32_CHARSET[d] for d in (data5 + checksum))


def _bech32_decode(encoded: str) -> Tuple[str, bytes]:
    if not isinstance(encoded, str) or any(ord(c) < 33 or ord(c) > 126 for c in encoded):
        raise ValueError("Invalid Bech32 string")
    if encoded.lower() != encoded and encoded.upper() != encoded:
        raise ValueError("Mixed-case Bech32 string is invalid")
    lower = encoded.lower()
    pos = lower.rfind("1")
    if pos < 1 or pos + 7 > len(lower):
        raise ValueError("Invalid Bech32 separator or length")
    hrp = lower[:pos]
    data = []
    for ch in lower[pos + 1 :]:
        idx = _BECH32_CHARSET.find(ch)
        if idx == -1:
            raise ValueError("Invalid Bech32 character")
        data.append(idx)
    if _bech32_polymod(_bech32_hrp_expand(hrp) + data) != 1:
        raise ValueError("Invalid Bech32 checksum")
    raw = bytes(_convertbits(data[:-6], 5, 8, pad=False))
    return hrp, raw


def _age_encode_armor(raw: bytes) -> bytes:
    b64 = base64.b64encode(raw)
    lines = [b64[i : i + 64] for i in range(0, len(b64), 64)]
    return _AGE_ARMOR_BEGIN + b"\n" + b"\n".join(lines) + b"\n" + _AGE_ARMOR_END + b"\n"


def _age_decode_armor(data: bytes) -> bytes:
    stripped = data.strip()
    if not stripped.startswith(_AGE_ARMOR_BEGIN):
        return data
    lines = stripped.splitlines()
    if len(lines) < 2 or lines[0] != _AGE_ARMOR_BEGIN or lines[-1] != _AGE_ARMOR_END:
        raise ValueError("Malformed age ASCII armor boundaries")
    body = b"".join(line.strip() for line in lines[1:-1])
    try:
        return base64.b64decode(body, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 in age ASCII armor") from exc


def age_generate_keypair() -> Tuple[str, str]:
    """Generate an ``age`` v1 X25519 keypair ``(secret_identity, public_recipient)``."""
    priv, pub = x25519_keygen()
    recipient = _bech32_encode("age", pub)
    identity = _bech32_encode("age-secret-key-", priv).upper()
    return identity, recipient


def _age_parse_recipient(recipient: str) -> bytes:
    hrp, raw = _bech32_decode(recipient.strip())
    if hrp != "age" or len(raw) != 32:
        raise ValueError("Invalid age v1 X25519 recipient")
    return raw


def _age_parse_identity(identity: str) -> Tuple[bytes, bytes]:
    hrp, raw = _bech32_decode(identity.strip())
    if hrp != "age-secret-key-" or len(raw) != 32:
        raise ValueError("Invalid age v1 X25519 identity")
    priv = _clamp_x25519_scalar(raw)
    pub = _x25519_scalarmult(priv, _X25519_BASEPOINT)
    return priv, pub


def _age_stream_nonce(counter: int, is_final: bool) -> bytes:
    return counter.to_bytes(11, "big") + (b"\x01" if is_final else b"\x00")


def age_encrypt(
    plaintext: bytes,
    recipients: Union[str, Sequence[str]],
    *,
    armor: bool = False,
) -> bytes:
    """Encrypt ``plaintext`` to one or more ``age`` v1 X25519 recipients."""
    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("age plaintext must be bytes")
    recip_list = [recipients] if isinstance(recipients, str) else list(recipients)
    if not recip_list:
        raise ValueError("At least one age recipient is required")
    recip_pks = [_age_parse_recipient(r) for r in recip_list]

    file_key = secrets.token_bytes(16)
    header_parts = [_AGE_VERSION_LINE + b"\n"]
    for recip_pk in recip_pks:
        eph_sk, eph_pk = x25519_keygen()
        shared = x25519_shared(eph_sk, recip_pk)
        wrap_key = hkdf_sha256(
            shared,
            salt=eph_pk + recip_pk,
            info=b"age-encryption.org/v1/X25519",
            length=32,
        )
        wrapped_key = _chacha20_poly1305_encrypt(wrap_key, b"\x00" * 12, file_key, b"")
        header_parts.append(b"-> X25519 " + _b64std_nopad_encode(eph_pk) + b"\n")
        header_parts.append(_b64std_nopad_encode(wrapped_key) + b"\n")
    partial_header = b"".join(header_parts) + b"---"
    mac_key = hkdf_sha256(file_key, salt=b"", info=b"header", length=32)
    header_mac = hmac.new(mac_key, partial_header, hashlib.sha256).digest()
    full_header = partial_header + b" " + _b64std_nopad_encode(header_mac) + b"\n"

    nonce_prefix = secrets.token_bytes(16)
    payload_key = hkdf_sha256(file_key, salt=nonce_prefix, info=b"payload", length=32)
    data = bytes(plaintext)
    out = bytearray(full_header)
    out.extend(nonce_prefix)
    if not data:
        out.extend(_chacha20_poly1305_encrypt(payload_key, _age_stream_nonce(0, True), b"", b""))
    else:
        counter = 0
        offset = 0
        total = len(data)
        while offset < total:
            chunk = data[offset : offset + _AGE_CHUNK_SIZE]
            offset += len(chunk)
            is_final = offset >= total
            nonce = _age_stream_nonce(counter, is_final)
            out.extend(_chacha20_poly1305_encrypt(payload_key, nonce, chunk, b""))
            counter += 1
    result = bytes(out)
    return _age_encode_armor(result) if armor else result


def age_decrypt(
    ciphertext: bytes,
    identities: Union[str, Sequence[str]],
) -> bytes:
    """Decrypt an ``age`` v1 binary or ASCII-armored ciphertext using matching identity."""
    if not isinstance(ciphertext, (bytes, bytearray)):
        raise TypeError("age ciphertext must be bytes")
    id_list = [identities] if isinstance(identities, str) else list(identities)
    if not id_list:
        raise ValueError("At least one age identity is required")
    parsed_ids = [_age_parse_identity(i) for i in id_list]
    raw = _age_decode_armor(bytes(ciphertext))

    # Parse header lines until "--- <mac>\n"
    pos = 0
    nl = raw.find(b"\n", pos)
    if nl == -1 or raw[pos:nl] != _AGE_VERSION_LINE:
        raise ValueError("Invalid age v1 version header")
    pos = nl + 1

    stanzas: List[Tuple[bytes, bytes]] = []
    partial_header_end = -1
    header_mac: Optional[bytes] = None
    while True:
        nl = raw.find(b"\n", pos)
        if nl == -1:
            raise ValueError("Unterminated age header")
        line = raw[pos:nl]
        pos = nl + 1
        if line.startswith(b"--- "):
            partial_header_end = pos - len(line) - 1 + 3
            header_mac = _b64std_nopad_decode(line[4:])
            break
        if not line.startswith(b"-> "):
            raise ValueError("Unexpected age header line")
        parts = line[3:].split(b" ")
        if len(parts) < 1:
            raise ValueError("Malformed age stanza header")
        body_nl = raw.find(b"\n", pos)
        if body_nl == -1:
            raise ValueError("Unterminated age stanza body")
        body_line = raw[pos:body_nl]
        pos = body_nl + 1
        if parts[0] == b"X25519" and len(parts) == 2:
            eph_pk = _b64std_nopad_decode(parts[1])
            wrapped = _b64std_nopad_decode(body_line)
            if len(eph_pk) == 32 and len(wrapped) == 32:
                stanzas.append((eph_pk, wrapped))

    if header_mac is None or len(header_mac) != 32 or not stanzas:
        raise ValueError("Missing age X25519 stanza or header MAC")
    partial_header = raw[:partial_header_end]

    file_key: Optional[bytes] = None
    for eph_pk, wrapped in stanzas:
        for priv, pub in parsed_ids:
            try:
                shared = x25519_shared(priv, eph_pk)
                wrap_key = hkdf_sha256(
                    shared,
                    salt=eph_pk + pub,
                    info=b"age-encryption.org/v1/X25519",
                    length=32,
                )
                fk = _chacha20_poly1305_decrypt(wrap_key, b"\x00" * 12, wrapped, b"")
                if len(fk) == 16:
                    file_key = fk
                    break
            except ValueError:
                continue
        if file_key is not None:
            break
    if file_key is None:
        raise ValueError("No matching age identity could unwrap the file key")

    mac_key = hkdf_sha256(file_key, salt=b"", info=b"header", length=32)
    expected_mac = hmac.new(mac_key, partial_header, hashlib.sha256).digest()
    if not hmac.compare_digest(header_mac, expected_mac):
        raise ValueError("Invalid age header MAC")

    if len(raw) - pos < 16 + 16:
        raise ValueError("Truncated age payload stream")
    nonce_prefix = raw[pos : pos + 16]
    pos += 16
    payload_key = hkdf_sha256(file_key, salt=nonce_prefix, info=b"payload", length=32)
    stream = raw[pos:]
    enc_chunk_size = _AGE_CHUNK_SIZE + 16
    plaintext_out = bytearray()
    counter = 0
    off = 0
    total = len(stream)
    while off < total:
        remaining = total - off
        is_final = remaining <= enc_chunk_size
        chunk = stream[off : off + enc_chunk_size]
        off += len(chunk)
        nonce = _age_stream_nonce(counter, is_final)
        pt_chunk = _chacha20_poly1305_decrypt(payload_key, nonce, chunk, b"")
        if counter > 0 and is_final and len(pt_chunk) == 0:
            raise ValueError("Unexpected empty trailing age STREAM chunk")
        plaintext_out.extend(pt_chunk)
        counter += 1
    return bytes(plaintext_out)


# ---------------------------------------------------------------------------
# #315 DANE / TLSA DNS Wire-Format Query, RR Parser & DER Cert Matcher
# ---------------------------------------------------------------------------

_TLSA_QTYPE = 52
_DNS_CLASS_IN = 1


def _encode_dns_name(name: str) -> bytes:
    cleaned = name.strip().rstrip(".").lower()
    if not cleaned or _CTRL_RE.search(cleaned) or len(cleaned) > 253:
        raise ValueError("Invalid DNS name")
    labels = cleaned.split(".")
    out = bytearray()
    for label in labels:
        if not label or len(label) > 63:
            raise ValueError(f"Invalid DNS label: {label!r}")
        if label.startswith("_"):
            if not re.fullmatch(r"_[a-z0-9-]+", label):
                raise ValueError(f"Invalid underscore DNS label: {label!r}")
        elif not _HOSTNAME_LABEL_RE.fullmatch(label):
            raise ValueError(f"Invalid DNS label characters: {label!r}")
        enc = label.encode("ascii")
        out.append(len(enc))
        out.extend(enc)
    out.append(0)
    return bytes(out)


def _decode_dns_name(packet: bytes, offset: int) -> Tuple[str, int]:
    labels: List[str] = []
    cur = offset
    end_offset = -1
    visited = set()
    while True:
        if cur >= len(packet):
            raise ValueError("Truncated DNS name")
        if cur in visited:
            raise ValueError("DNS name compression pointer loop detected")
        visited.add(cur)
        length = packet[cur]
        if length == 0:
            if end_offset == -1:
                end_offset = cur + 1
            break
        if (length & 0xC0) == 0xC0:
            if cur + 1 >= len(packet):
                raise ValueError("Truncated DNS compression pointer")
            ptr = ((length & 0x3F) << 8) | packet[cur + 1]
            if end_offset == -1:
                end_offset = cur + 2
            cur = ptr
            continue
        if length > 63 or cur + 1 + length > len(packet):
            raise ValueError("Invalid DNS label length")
        labels.append(packet[cur + 1 : cur + 1 + length].decode("ascii", errors="strict"))
        cur += 1 + length
    return ".".join(labels), end_offset


def build_tlsa_dns_query(
    hostname: str,
    port: int = 443,
    proto: str = "tcp",
    *,
    tx_id: Optional[int] = None,
    recursion_desired: bool = True,
) -> bytes:
    """Build an RFC 6698 DNS wire-format TLSA query for ``_{port}._{proto}.{hostname}``."""
    if isinstance(port, bool) or not (1 <= int(port) <= 65535):
        raise ValueError("TLSA port must be in 1..65535")
    norm_proto = str(proto).strip().lower()
    if norm_proto not in ("tcp", "udp", "sctp"):
        raise ValueError("TLSA proto must be tcp, udp, or sctp")
    qname_str = f"_{int(port)}._{norm_proto}.{hostname.strip().rstrip('.')}"
    qname = _encode_dns_name(qname_str)
    tid = secrets.randbelow(65536) if tx_id is None else (int(tx_id) & 0xFFFF)
    flags = 0x0100 if recursion_desired else 0x0000
    header = struct.pack(">HHHHHH", tid, flags, 1, 0, 0, 0)
    question = qname + struct.pack(">HH", _TLSA_QTYPE, _DNS_CLASS_IN)
    return header + question


def parse_tlsa_rr(rdata: bytes) -> Dict[str, Any]:
    """Parse RFC 6698 TLSA RDATA bytes into structured usage/selector/matching_type/data."""
    if not isinstance(rdata, (bytes, bytearray)) or len(rdata) < 4:
        raise ValueError("TLSA RDATA must be at least 4 bytes")
    usage, selector, matching_type = rdata[0], rdata[1], rdata[2]
    assoc = bytes(rdata[3:])
    if usage not in (0, 1, 2, 3):
        raise ValueError(f"Invalid TLSA certificate usage: {usage}")
    if selector not in (0, 1):
        raise ValueError(f"Invalid TLSA selector: {selector}")
    if matching_type not in (0, 1, 2):
        raise ValueError(f"Invalid TLSA matching type: {matching_type}")
    if matching_type == 1 and len(assoc) != 32:
        raise ValueError("TLSA SHA-256 association data must be 32 bytes")
    if matching_type == 2 and len(assoc) != 64:
        raise ValueError("TLSA SHA-512 association data must be 64 bytes")
    return {
        "usage": usage,
        "selector": selector,
        "matching_type": matching_type,
        "cert_assoc_data": assoc.hex(),
    }


def parse_tlsa_dns_response(packet: bytes) -> List[Dict[str, Any]]:
    """Parse TLSA resource records from a DNS wire-format response packet."""
    if len(packet) < 12:
        raise ValueError("DNS response too short")
    _, _, qdcount, ancount, _, _ = struct.unpack(">HHHHHH", packet[:12])
    offset = 12
    for _ in range(qdcount):
        _, offset = _decode_dns_name(packet, offset)
        if offset + 4 > len(packet):
            raise ValueError("Truncated DNS question section")
        offset += 4
    records: List[Dict[str, Any]] = []
    for _ in range(ancount):
        name, offset = _decode_dns_name(packet, offset)
        if offset + 10 > len(packet):
            raise ValueError("Truncated DNS answer header")
        rtype, rclass, ttl, rdlen = struct.unpack(">HHIH", packet[offset : offset + 10])
        offset += 10
        if offset + rdlen > len(packet):
            raise ValueError("Truncated DNS answer RDATA")
        rdata = packet[offset : offset + rdlen]
        offset += rdlen
        if rtype == _TLSA_QTYPE and rclass == _DNS_CLASS_IN:
            rec = parse_tlsa_rr(rdata)
            rec["name"] = name
            rec["ttl"] = ttl
            records.append(rec)
    return records


def _der_read_tlv(data: bytes, offset: int) -> Tuple[int, int, int, int]:
    if offset + 2 > len(data):
        raise ValueError("Truncated DER TLV")
    tag = data[offset]
    length = data[offset + 1]
    hdr_end = offset + 2
    if length & 0x80:
        nbytes = length & 0x7F
        if nbytes == 0 or hdr_end + nbytes > len(data):
            raise ValueError("Invalid DER length encoding")
        length = int.from_bytes(data[hdr_end : hdr_end + nbytes], "big")
        hdr_end += nbytes
    val_end = hdr_end + length
    if val_end > len(data):
        raise ValueError("Truncated DER value")
    return tag, hdr_end, val_end, val_end


def _extract_spki_from_x509_der(cert_der: bytes) -> bytes:
    """Extract raw SubjectPublicKeyInfo DER bytes from an X.509 certificate."""
    tag, cert_start, cert_end, _ = _der_read_tlv(cert_der, 0)
    if tag != 0x30:
        raise ValueError("X.509 certificate must be a DER SEQUENCE")
    tbs_tag, tbs_start, tbs_end, _ = _der_read_tlv(cert_der, cert_start)
    if tbs_tag != 0x30 or tbs_end > cert_end:
        raise ValueError("Invalid TBSCertificate SEQUENCE")
    cur = tbs_start
    field_tag, _, _, next_cur = _der_read_tlv(cert_der, cur)
    if field_tag == 0xA0:  # optional [0] EXPLICIT version
        cur = next_cur
    # Skip serialNumber, signature, issuer, validity, subject (5 fields)
    for _ in range(5):
        _, _, _, cur = _der_read_tlv(cert_der, cur)
    spki_tag, _, _, spki_end = _der_read_tlv(cert_der, cur)
    if spki_tag != 0x30 or spki_end > tbs_end:
        raise ValueError("Invalid SubjectPublicKeyInfo SEQUENCE")
    return cert_der[cur:spki_end]


def verify_cert_against_tlsa(
    cert_der: bytes,
    tlsa_record: Mapping[str, Any],
    *,
    spki_der: Optional[bytes] = None,
) -> bool:
    """Match a DER certificate (or SPKI) against a parsed TLSA record in constant time."""
    if not isinstance(cert_der, (bytes, bytearray)) or not isinstance(tlsa_record, Mapping):
        return False
    try:
        usage = int(tlsa_record["usage"])
        selector = int(tlsa_record["selector"])
        matching_type = int(tlsa_record["matching_type"])
        raw_assoc = tlsa_record["cert_assoc_data"]
        expected = bytes(raw_assoc) if isinstance(raw_assoc, (bytes, bytearray)) else bytes.fromhex(str(raw_assoc))
    except Exception:
        return False
    if usage not in (0, 1, 2, 3) or selector not in (0, 1) or matching_type not in (0, 1, 2):
        return False
    try:
        selected = bytes(cert_der) if selector == 0 else (bytes(spki_der) if spki_der is not None else _extract_spki_from_x509_der(bytes(cert_der)))
    except ValueError:
        return False
    if matching_type == 0:
        actual = selected
    elif matching_type == 1:
        actual = hashlib.sha256(selected).digest()
    else:
        actual = hashlib.sha512(selected).digest()
    return hmac.compare_digest(actual, expected)


# ---------------------------------------------------------------------------
# #316 Certificate Transparency (RFC 6962 SCT list parser & policy auditor)
# ---------------------------------------------------------------------------

_CT_HASH_ALGOS = {
    0: "none",
    1: "md5",
    2: "sha1",
    3: "sha224",
    4: "sha256",
    5: "sha384",
    6: "sha512",
}
_CT_SIG_ALGOS = {
    0: "anonymous",
    1: "rsa",
    2: "dsa",
    3: "ecdsa",
}


def parse_sct_list(raw: bytes) -> List[Dict[str, Any]]:
    """Parse an RFC 6962 binary ``SignedCertificateTimestampList``."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 2:
        raise ValueError("SCT list too short")
    buf = bytes(raw)
    total_len = struct.unpack(">H", buf[:2])[0]
    if total_len != len(buf) - 2:
        raise ValueError("SCT list length prefix mismatch")
    pos = 2
    end = 2 + total_len
    scts: List[Dict[str, Any]] = []
    while pos < end:
        if pos + 2 > end:
            raise ValueError("Truncated SCT entry length")
        sct_len = struct.unpack(">H", buf[pos : pos + 2])[0]
        pos += 2
        if sct_len < 47 or pos + sct_len > end:
            raise ValueError("Invalid or truncated SCT entry")
        entry = buf[pos : pos + sct_len]
        pos += sct_len
        version = entry[0]
        if version != 0:
            raise ValueError(f"Unsupported SCT version: {version}")
        log_id = entry[1:33].hex()
        timestamp_ms = struct.unpack(">Q", entry[33:41])[0]
        ext_len = struct.unpack(">H", entry[41:43])[0]
        cur = 43 + ext_len
        if cur + 4 > len(entry):
            raise ValueError("Truncated SCT extensions/signature header")
        extensions = entry[43:cur].hex()
        hash_id = entry[cur]
        sig_id = entry[cur + 1]
        sig_len = struct.unpack(">H", entry[cur + 2 : cur + 4])[0]
        cur += 4
        if cur + sig_len != len(entry):
            raise ValueError("SCT signature length mismatch")
        sig_hex = entry[cur : cur + sig_len].hex()
        scts.append(
            {
                "version": version,
                "log_id": log_id,
                "timestamp_ms": timestamp_ms,
                "extensions": extensions,
                "hash_algorithm": _CT_HASH_ALGOS.get(hash_id, f"unknown({hash_id})"),
                "signature_algorithm": _CT_SIG_ALGOS.get(sig_id, f"unknown({sig_id})"),
                "signature": sig_hex,
            }
        )
    return scts


def audit_certificate_transparency(
    scts: Sequence[Mapping[str, Any]],
    *,
    min_scts: int = 2,
    min_distinct_logs: int = 2,
    trusted_logs: Optional[Sequence[str]] = None,
    now_ms: Optional[int] = None,
    max_future_skew_ms: int = 300_000,
) -> Dict[str, Any]:
    """Audit parsed SCT records against quorum, distinct-log, trusted-log and clock policies."""
    issues: List[str] = []
    log_ids: List[str] = []
    trusted_set = {x.strip().lower() for x in trusted_logs} if trusted_logs is not None else None
    trusted_matched = set()
    ref_now = int(time.time() * 1000) if now_ms is None else int(now_ms)
    valid_count = 0

    for idx, sct in enumerate(scts):
        if not isinstance(sct, Mapping):
            issues.append(f"sct[{idx}]: not a mapping")
            continue
        ver = sct.get("version")
        log_id = str(sct.get("log_id", "")).lower()
        ts = sct.get("timestamp_ms")
        hash_alg = str(sct.get("hash_algorithm", ""))
        sig_alg = str(sct.get("signature_algorithm", ""))
        sig = str(sct.get("signature", ""))
        if ver != 0:
            issues.append(f"sct[{idx}]: unsupported version {ver!r}")
            continue
        if not _SHA256_HEX_RE.fullmatch(log_id):
            issues.append(f"sct[{idx}]: invalid log_id")
            continue
        if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0:
            issues.append(f"sct[{idx}]: invalid timestamp_ms")
            continue
        if ts > ref_now + max_future_skew_ms:
            issues.append(f"sct[{idx}]: timestamp is in the future")
            continue
        if hash_alg not in ("sha256", "sha384", "sha512") or sig_alg not in ("ecdsa", "rsa"):
            issues.append(f"sct[{idx}]: weak or unsupported algorithm ({hash_alg}/{sig_alg})")
            continue
        if not sig:
            issues.append(f"sct[{idx}]: empty signature")
            continue
        valid_count += 1
        log_ids.append(log_id)
        if trusted_set is not None and log_id in trusted_set:
            trusted_matched.add(log_id)

    distinct_logs = len(set(log_ids))
    if valid_count < min_scts:
        issues.append(f"insufficient valid SCTs: {valid_count} < {min_scts}")
    if distinct_logs < min_distinct_logs:
        issues.append(f"insufficient distinct CT logs: {distinct_logs} < {min_distinct_logs}")
    if trusted_set is not None and len(trusted_matched) < min_distinct_logs:
        issues.append(f"insufficient trusted CT logs: {len(trusted_matched)} < {min_distinct_logs}")

    return {
        "compliant": len(issues) == 0,
        "sct_count": valid_count,
        "distinct_logs": distinct_logs,
        "trusted_logs_matched": len(trusted_matched) if trusted_set is not None else distinct_logs,
        "log_ids": sorted(set(log_ids)),
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# #193 Encrypted LAN P2P XSYNC2/3 Direct Sync (ephemeral X25519 + ChaCha20-Poly1305)
# ---------------------------------------------------------------------------


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Unexpected EOF on LAN P2P socket")
        buf.extend(chunk)
    return bytes(buf)


def _send_framed(sock: socket.socket, data: bytes, max_frame_bytes: int) -> None:
    if len(data) > max_frame_bytes:
        raise ValueError("LAN P2P frame exceeds maximum allowed size")
    sock.sendall(struct.pack(">I", len(data)) + data)


def _recv_framed(sock: socket.socket, max_frame_bytes: int) -> bytes:
    length = struct.unpack(">I", _recv_exact(sock, 4))[0]
    if length > max_frame_bytes:
        raise ValueError("Incoming LAN P2P frame exceeds maximum allowed size")
    return _recv_exact(sock, length)


def _derive_p2p_keys(shared: bytes, c_pk: bytes, s_pk: bytes, psk: Optional[bytes]) -> Tuple[bytes, bytes, bytes]:
    salt = c_pk + s_pk + (psk if psk else b"")
    okm = hkdf_sha256(shared, salt=salt, info=b"XENO-LAN-P2P-XSYNC3-v1", length=96)
    return okm[:32], okm[32:64], okm[64:96]


def _p2p_nonce(seq: int) -> bytes:
    return b"XENO" + struct.pack(">Q", seq)


def _validate_bind_host(host: str) -> str:
    cleaned = host.strip()
    if cleaned in ("", "localhost"):
        return "127.0.0.1"
    # Validate IP literal if provided
    try:
        ipaddress.ip_address(cleaned)
    except ValueError:
        if _CTRL_RE.search(cleaned) or " " in cleaned:
            raise ValueError(f"Invalid LAN P2P host: {host!r}")
    return cleaned


class LanP2pSyncServer:
    """Loopback/LAN encrypted P2P XSYNC direct sync server (ephemeral X25519 + ChaCha20-Poly1305)."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        pre_shared_key: Optional[bytes] = None,
        handler: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        max_payload_bytes: int = _LAN_P2P_DEFAULT_MAX_FRAME,
        timeout: float = 10.0,
    ) -> None:
        self._host = _validate_bind_host(host)
        self._port = int(port)
        self._psk = bytes(pre_shared_key) if pre_shared_key is not None else None
        self._handler = handler
        self._max_payload_bytes = int(max_payload_bytes)
        self._timeout = float(timeout)
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.received_payloads: List[Dict[str, Any]] = []
        self._lock = threading.Lock()

    @property
    def address(self) -> Tuple[str, int]:
        if self._sock is None:
            return (self._host, self._port)
        addr = self._sock.getsockname()
        return (str(addr[0]), int(addr[1]))

    def start(self) -> Tuple[str, int]:
        if self._sock is not None:
            return self.address
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self._host, self._port))
        srv.listen(8)
        srv.settimeout(0.2)
        self._sock = srv
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()
        return self.address

    def stop(self) -> None:
        self._stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> "LanP2pSyncServer":
        self.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop()

    def _serve_loop(self) -> None:
        while not self._stop_event.is_set():
            sock = self._sock
            if sock is None:
                break
            try:
                conn, _ = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_conn, args=(conn,), daemon=True)
            t.start()

    def _handle_conn(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(self._timeout)
            hello = _recv_exact(conn, 36)
            if hello[:4] != _LAN_P2P_MAGIC:
                return
            c_pk = hello[4:36]
            s_sk, s_pk = x25519_keygen()
            shared = x25519_shared(s_sk, c_pk)
            c2s_key, s2c_key, auth_key = _derive_p2p_keys(shared, c_pk, s_pk, self._psk)
            server_mac = hmac.new(auth_key, b"server" + c_pk + s_pk, hashlib.sha256).digest()
            conn.sendall(_LAN_P2P_MAGIC + s_pk + server_mac)

            client_mac = _recv_exact(conn, 32)
            expected_client_mac = hmac.new(auth_key, b"client" + c_pk + s_pk, hashlib.sha256).digest()
            if not hmac.compare_digest(client_mac, expected_client_mac):
                return

            ct_req = _recv_framed(conn, self._max_payload_bytes + 16)
            raw_req = _chacha20_poly1305_decrypt(c2s_key, _p2p_nonce(0), ct_req, aad=b"c2s:0")
            payload = json.loads(raw_req.decode("utf-8"))
            if not isinstance(payload, dict):
                return
            with self._lock:
                self.received_payloads.append(payload)
            if self._handler is not None:
                resp_obj = self._handler(payload)
            else:
                resp_obj = {"ok": True, "received_keys": sorted(payload.keys()), "proto": "XSYNC3-LAN"}
            resp_bytes = _canonical_json(resp_obj)
            ct_resp = _chacha20_poly1305_encrypt(s2c_key, _p2p_nonce(0), resp_bytes, aad=b"s2c:0")
            _send_framed(conn, ct_resp, self._max_payload_bytes + 16)
        except Exception:
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass


class LanP2pSyncClient:
    """Client for encrypted LAN P2P XSYNC direct sync over ephemeral X25519 + ChaCha20-Poly1305."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        pre_shared_key: Optional[bytes] = None,
        max_payload_bytes: int = _LAN_P2P_DEFAULT_MAX_FRAME,
        timeout: float = 10.0,
    ) -> None:
        self._host = _validate_bind_host(host)
        self._port = int(port)
        self._psk = bytes(pre_shared_key) if pre_shared_key is not None else None
        self._max_payload_bytes = int(max_payload_bytes)
        self._timeout = float(timeout)

    def send_sync_bundle(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Perform ephemeral X25519 handshake and send one authenticated encrypted sync bundle."""
        if not isinstance(payload, Mapping):
            raise TypeError("Sync payload must be a mapping")
        req_bytes = _canonical_json(dict(payload))
        if len(req_bytes) > self._max_payload_bytes:
            raise ValueError("Sync payload exceeds max_payload_bytes")
        with socket.create_connection((self._host, self._port), timeout=self._timeout) as sock:
            sock.settimeout(self._timeout)
            c_sk, c_pk = x25519_keygen()
            sock.sendall(_LAN_P2P_MAGIC + c_pk)

            srv_hello = _recv_exact(sock, 68)
            if srv_hello[:4] != _LAN_P2P_MAGIC:
                raise ValueError("Invalid LAN P2P server magic")
            s_pk = srv_hello[4:36]
            srv_mac = srv_hello[36:68]
            shared = x25519_shared(c_sk, s_pk)
            c2s_key, s2c_key, auth_key = _derive_p2p_keys(shared, c_pk, s_pk, self._psk)
            expected_srv_mac = hmac.new(auth_key, b"server" + c_pk + s_pk, hashlib.sha256).digest()
            if not hmac.compare_digest(srv_mac, expected_srv_mac):
                raise ValueError("LAN P2P handshake authentication failed (PSK mismatch or MITM)")
            client_mac = hmac.new(auth_key, b"client" + c_pk + s_pk, hashlib.sha256).digest()
            sock.sendall(client_mac)

            ct_req = _chacha20_poly1305_encrypt(c2s_key, _p2p_nonce(0), req_bytes, aad=b"c2s:0")
            _send_framed(sock, ct_req, self._max_payload_bytes + 16)

            ct_resp = _recv_framed(sock, self._max_payload_bytes + 16)
            raw_resp = _chacha20_poly1305_decrypt(s2c_key, _p2p_nonce(0), ct_resp, aad=b"s2c:0")
            obj = json.loads(raw_resp.decode("utf-8"))
            if not isinstance(obj, dict):
                raise ValueError("LAN P2P server response must be a JSON object")
            return obj


# ---------------------------------------------------------------------------
# #197 E2E Encrypted Ephemeral Tab-to-Phone Share (key strictly in #fragment)
# ---------------------------------------------------------------------------


def _validate_share_url(url: str) -> str:
    cleaned = str(url).strip()
    if not cleaned or _CTRL_RE.search(cleaned):
        raise ValueError("Invalid share URL")
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Share URL must use http or https with a host")
    return cleaned


def create_ephemeral_tab_share(
    url: str,
    *,
    title: str = "",
    content: str = "",
    base_url: str = "https://share.xeno.local/t",
    ttl_seconds: int = 900,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Encrypt a tab snapshot for ephemeral phone transfer with decryption key strictly in ``#fragment``."""
    safe_url = _validate_share_url(url)
    safe_base = _validate_share_url(base_url).rstrip("/")
    if isinstance(ttl_seconds, bool) or not (1 <= int(ttl_seconds) <= 86400):
        raise ValueError("ttl_seconds must be between 1 and 86400")
    ts = float(time.time() if now is None else now)
    expires_at = ts + float(ttl_seconds)
    share_id = secrets.token_hex(16)
    share_key = secrets.token_bytes(32)
    nonce = secrets.token_bytes(12)
    payload = {
        "url": safe_url,
        "title": str(title),
        "content": str(content),
        "created_at": ts,
        "expires_at": expires_at,
    }
    aad = share_id.encode("ascii")
    ct_and_tag = _chacha20_poly1305_encrypt(share_key, nonce, _canonical_json(payload), aad=aad)
    key_b64 = _b64url_encode(share_key)
    share_url = f"{safe_base}/{share_id}#k={key_b64}"
    server_payload: Dict[str, Any] = {
        "v": 1,
        "share_id": share_id,
        "nonce": _b64url_encode(nonce),
        "ciphertext": _b64url_encode(ct_and_tag),
        "expires_at": expires_at,
    }
    return {
        "share_id": share_id,
        "share_url": share_url,
        "server_payload": server_payload,
        "expires_at": expires_at,
        "key_in_fragment_only": True,
    }


def decrypt_ephemeral_tab_share(
    share_url: str,
    server_payload: Mapping[str, Any],
    *,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Decrypt an ephemeral tab share using only the key stored in ``share_url``'s ``#fragment``."""
    parsed = urllib.parse.urlsplit(str(share_url).strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Share link must use http or https")
    query_params = urllib.parse.parse_qs(parsed.query)
    if "k" in query_params:
        raise ValueError("Refusing share key transmitted in URL query string")
    frag_params = urllib.parse.parse_qs(parsed.fragment)
    keys = frag_params.get("k")
    if not keys or len(keys) != 1:
        raise ValueError("Missing decryption key in URL #fragment")
    share_key = _b64url_decode(keys[0])
    if len(share_key) != 32:
        raise ValueError("Invalid share key length")

    if not isinstance(server_payload, Mapping) or server_payload.get("v") != 1:
        raise ValueError("Unsupported ephemeral tab share payload")
    share_id = str(server_payload.get("share_id", ""))
    if not share_id or not parsed.path.rstrip("/").endswith(f"/{share_id}"):
        raise ValueError("Share ID mismatch between URL and server payload")
    ts = float(time.time() if now is None else now)
    expires_at = float(server_payload.get("expires_at", 0.0))
    if ts > expires_at:
        raise ValueError("Ephemeral tab share has expired")
    nonce = _b64url_decode(str(server_payload["nonce"]))
    ct_and_tag = _b64url_decode(str(server_payload["ciphertext"]))
    raw = _chacha20_poly1305_decrypt(share_key, nonce, ct_and_tag, aad=share_id.encode("ascii"))
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("Decrypted tab share must be a JSON object")
    if ts > float(obj.get("expires_at", expires_at)):
        raise ValueError("Ephemeral tab share payload has expired")
    return obj


__all__ = [
    "LanP2pSyncClient",
    "LanP2pSyncServer",
    "XSYNC3_MAGIC",
    "XSYNC3_VERSION",
    "age_decrypt",
    "age_encrypt",
    "age_generate_keypair",
    "audit_certificate_transparency",
    "build_tlsa_dns_query",
    "create_ephemeral_tab_share",
    "decrypt_ephemeral_tab_share",
    "ed25519_keygen",
    "ed25519_sign",
    "ed25519_verify",
    "hkdf_sha256",
    "mlkem768_decapsulate",
    "mlkem768_encapsulate",
    "mlkem768_keygen",
    "parse_sct_list",
    "parse_tlsa_dns_response",
    "parse_tlsa_rr",
    "pq_keygen",
    "pq_sign_manifest",
    "pq_verify_manifest",
    "seal_xvm_snapshot",
    "verify_cert_against_tlsa",
    "verify_xvm_snapshot",
    "x25519_keygen",
    "x25519_shared",
    "xsync3_decrypt_bundle",
    "xsync3_encrypt_bundle",
    "xsync3_hybrid_decapsulate",
    "xsync3_hybrid_encapsulate",
    "xsync3_hybrid_keygen",
]
