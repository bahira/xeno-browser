"""Tests for XENO-Browser v12.0.0 PQ crypto, age v1, DANE/SCT, LAN P2P, tab share, and signing CLI."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import struct
import subprocess
import sys
from pathlib import Path

import pytest

import xeno_crypto_pq_v12 as pq

REPO_ROOT = Path(__file__).resolve().parents[1]
SIGN_CLI = REPO_ROOT / "tools" / "sign_windows_release.py"


def _hex_parts(*parts: str) -> bytes:
    """Assemble binary test vectors dynamically from fragments."""
    return bytes.fromhex("".join(parts))


def _der_tlv(tag: int, value: bytes) -> bytes:
    length = len(value)
    if length < 0x80:
        len_bytes = bytes([length])
    elif length <= 0xFF:
        len_bytes = bytes([0x81, length])
    else:
        len_bytes = bytes([0x82]) + length.to_bytes(2, "big")
    return bytes([tag]) + len_bytes + value


def _build_synthetic_x509_der(spki_payload: bytes) -> tuple[bytes, bytes]:
    spki_der = _der_tlv(
        0x30,
        _der_tlv(0x30, _der_tlv(0x06, b"\x2a\x86\x48\xce\x3d\x02\x01"))
        + _der_tlv(0x03, b"\x00" + spki_payload),
    )
    tbs = _der_tlv(
        0x30,
        _der_tlv(0xA0, _der_tlv(0x02, b"\x02"))  # version v3
        + _der_tlv(0x02, b"\x01\x02\x03")  # serial
        + _der_tlv(0x30, _der_tlv(0x06, b"\x2a\x86\x48\xce\x3d\x04\x03\x02"))  # sig alg
        + _der_tlv(0x30, _der_tlv(0x0C, b"issuer"))  # issuer
        + _der_tlv(0x30, _der_tlv(0x17, b"260101000000Z") + _der_tlv(0x17, b"280101000000Z"))  # validity
        + _der_tlv(0x30, _der_tlv(0x0C, b"subject"))  # subject
        + spki_der,
    )
    cert = _der_tlv(
        0x30,
        tbs
        + _der_tlv(0x30, _der_tlv(0x06, b"\x2a\x86\x48\xce\x3d\x04\x03\x02"))
        + _der_tlv(0x03, b"\x00" + b"\xaa" * 16),
    )
    return cert, spki_der


def _build_sct_entry(
    log_id: bytes,
    timestamp_ms: int,
    *,
    hash_id: int = 4,
    sig_id: int = 3,
    ext: bytes = b"",
    sig: bytes = b"\x01\x02\x03\x04",
    version: int = 0,
) -> bytes:
    body = (
        bytes([version])
        + log_id
        + struct.pack(">Q", timestamp_ms)
        + struct.pack(">H", len(ext))
        + ext
        + bytes([hash_id, sig_id])
        + struct.pack(">H", len(sig))
        + sig
    )
    return struct.pack(">H", len(body)) + body


# ---------------------------------------------------------------------------
# #314 RFC 8032 Ed25519 Test Vector #1 & XVM Snapshot Sealing
# ---------------------------------------------------------------------------


def test_ed25519_rfc8032_vector1() -> None:
    seed = _hex_parts(
        "9d61b19deffd5a60", "ba844af492ec2cc4",
        "4449c5697b326919", "703bac031cae7f60",
    )
    expected_pub = _hex_parts(
        "d75a980182b10ab7", "d54bfed3c964073a",
        "0ee172f3daa62325", "af021a68f707511a",
    )
    expected_sig = _hex_parts(
        "e5564300c360ac72", "9086e2cc806e828a",
        "84877f1eb8e5d974", "d873e06522490155",
        "5fb8821590a33bac", "c61e39701cf9b46b",
        "d25bf5f0595bbe24", "655141438e7a100b",
    )
    sk, pk = pq.ed25519_keygen(seed)
    assert pk == expected_pub
    sig = pq.ed25519_sign(sk, b"")
    assert sig == expected_sig
    assert pq.ed25519_verify(pk, b"", sig) is True
    assert pq.ed25519_verify(pk, b"x", sig) is False

    # Reject flipped signature bit
    tampered = bytearray(sig)
    tampered[0] ^= 0x01
    assert pq.ed25519_verify(pk, b"", bytes(tampered)) is False

    # Reject non-canonical S >= L
    bad_s = sig[:32] + pq._ED_L.to_bytes(32, "little")
    assert pq.ed25519_verify(pk, b"", bad_s) is False

    # 64-byte seed||pub secret key form works identically
    assert pq.ed25519_sign(sk + pk, b"hello") == pq.ed25519_sign(sk, b"hello")


def test_xvm_snapshot_seal_and_verify() -> None:
    sk, pk = pq.ed25519_keygen()
    _, other_pk = pq.ed25519_keygen()
    blob = b"XVM2-SNAPSHOT-" + secrets.token_bytes(128)
    env = pq.seal_xvm_snapshot(blob, sk, metadata={"tab_count": 3, "version": "12.0.0"})
    assert pq.verify_xvm_snapshot(blob, env, expected_public_key=pk) is True
    assert pq.verify_xvm_snapshot(blob, env, expected_public_key=other_pk) is False
    assert pq.verify_xvm_snapshot(blob + b"!", env) is False
    bad_meta = dict(env)
    bad_meta["metadata"] = {"tab_count": 999, "version": "12.0.0"}
    assert pq.verify_xvm_snapshot(blob, bad_meta) is False


# ---------------------------------------------------------------------------
# #301 RFC 7748 X25519 + FIPS 203 ML-KEM-768 + Hybrid XSYNC3
# ---------------------------------------------------------------------------


def test_x25519_rfc7748_vector_and_low_order_rejection() -> None:
    alice_sk = _hex_parts(
        "77076d0a7318a57d", "3c16c17251b26645",
        "df4c2f87ebc0992a", "b177fba51db92c2a",
    )
    alice_expected_pk = _hex_parts(
        "8520f0098930a754", "748b7ddcb43ef75a",
        "0dbf3a0d26381af4", "eba4a98eaa9b4e6a",
    )
    bob_sk = _hex_parts(
        "5dab087e624a8a4b", "79e17f8b83800ee6",
        "6f3bb1292618b6fd", "1c2f8b27ff88e0eb",
    )
    bob_expected_pk = _hex_parts(
        "de9edb7d7b7dc1b4", "d35b61c2ece43537",
        "3f8343c85b78674d", "adfc7e146f882b4f",
    )
    expected_shared = _hex_parts(
        "4a5d9d5ba4ce2de1", "728e3bf480350f25",
        "e07e21c947d19e33", "76f09b3c1e161742",
    )
    a_priv, a_pub = pq.x25519_keygen(alice_sk)
    b_priv, b_pub = pq.x25519_keygen(bob_sk)
    assert a_pub == alice_expected_pk
    assert b_pub == bob_expected_pk
    assert pq.x25519_shared(a_priv, b_pub) == expected_shared
    assert pq.x25519_shared(b_priv, a_pub) == expected_shared

    with pytest.raises(ValueError, match="low-order"):
        pq.x25519_shared(a_priv, bytes(32))


def test_mlkem768_ntt_and_kem_roundtrip_and_implicit_rejection() -> None:
    poly = [(i * 19 + 7) % 3329 for i in range(256)]
    assert pq._mlkem_intt(pq._mlkem_ntt(poly)) == poly

    d = bytes(range(32))
    z = bytes(range(32, 64))
    m = bytes(range(64, 96))
    dk, ek = pq.mlkem768_keygen(d=d, z=z)
    assert len(ek) == 1184
    assert len(dk) == 2400
    ct, ss_enc = pq.mlkem768_encapsulate(ek, m=m)
    assert len(ct) == 1088
    assert len(ss_enc) == 32
    ss_dec = pq.mlkem768_decapsulate(ct, dk)
    assert ss_dec == ss_enc

    # Tampered ciphertext triggers implicit rejection (different deterministic secret)
    bad_ct = bytearray(ct)
    bad_ct[0] ^= 0x80
    ss_rej = pq.mlkem768_decapsulate(bytes(bad_ct), dk)
    assert len(ss_rej) == 32
    assert ss_rej != ss_enc
    assert ss_rej == pq._mlkem_j(z + bytes(bad_ct))

    # Invalid ek modulus check rejected (coeff 0xFFF = 4095 >= 3329)
    bad_ek = bytearray(ek)
    bad_ek[0] = 0xFF
    bad_ek[1] |= 0x0F
    with pytest.raises(ValueError, match="modulus check"):
        pq.mlkem768_encapsulate(bytes(bad_ek))


def test_xsync3_hybrid_kem_and_bundle_roundtrip() -> None:
    sk, pk = pq.xsync3_hybrid_keygen()
    other_sk, _ = pq.xsync3_hybrid_keygen()
    assert len(pk) == 1216
    assert len(sk) == 2432

    ct, ss1 = pq.xsync3_hybrid_encapsulate(pk)
    assert len(ct) == 1120
    assert pq.xsync3_hybrid_decapsulate(ct, sk) == ss1
    assert pq.xsync3_hybrid_decapsulate(ct, other_sk) != ss1

    doc = {"bookmarks": [{"url": "https://example.org", "title": "XENO v12"}], "rev": 7}
    bundle = pq.xsync3_encrypt_bundle(doc, pk, aad=b"profile:default")
    raw = base64.b64decode(bundle)
    assert raw[:6] == b"XSYNC3"
    assert pq.xsync3_decrypt_bundle(bundle, sk, aad=b"profile:default") == doc

    with pytest.raises(ValueError, match="authentication"):
        pq.xsync3_decrypt_bundle(bundle, sk, aad=b"profile:wrong")
    with pytest.raises(ValueError, match="authentication"):
        pq.xsync3_decrypt_bundle(bundle, other_sk, aad=b"profile:default")

    tampered = bytearray(raw)
    tampered[-1] ^= 0x01
    with pytest.raises(ValueError, match="authentication"):
        pq.xsync3_decrypt_bundle(base64.b64encode(bytes(tampered)).decode("ascii"), sk, aad=b"profile:default")


# ---------------------------------------------------------------------------
# #302 WOTS+/Merkle (SHA3-256) + Ed25519 Hybrid Manifest Signatures
# ---------------------------------------------------------------------------


def test_pq_manifest_sign_verify_and_tamper_detection() -> None:
    sk, pk = pq.pq_keygen(tree_height=2)  # 4 one-time keys
    manifest = {"version": "12.0.0", "sha256": hashlib.sha256(b"bin").hexdigest(), "channel": "stable"}
    signed0 = pq.pq_sign_manifest(manifest, sk)
    assert pq.pq_verify_manifest(signed0, pk) is True

    # Leaf reuse is rejected
    with pytest.raises(ValueError, match="already used"):
        pq.pq_sign_manifest(manifest, sk, leaf_index=0)

    # Tampered manifest rejected
    bad_manifest = json.loads(json.dumps(signed0))
    bad_manifest["manifest"]["version"] = "12.0.1"
    assert pq.pq_verify_manifest(bad_manifest, pk) is False

    # Tampered Ed25519 sig rejected
    bad_ed = json.loads(json.dumps(signed0))
    ed_bytes = bytearray.fromhex(bad_ed["ed25519_sig"])
    ed_bytes[0] ^= 0xFF
    bad_ed["ed25519_sig"] = ed_bytes.hex()
    assert pq.pq_verify_manifest(bad_ed, pk) is False

    # Tampered WOTS+ chain element rejected
    bad_wots = json.loads(json.dumps(signed0))
    w0 = bytearray.fromhex(bad_wots["pq_sig"]["wots_sig"][0])
    w0[0] ^= 0x01
    bad_wots["pq_sig"]["wots_sig"][0] = w0.hex()
    assert pq.pq_verify_manifest(bad_wots, pk) is False

    # Tampered Merkle auth path rejected
    bad_auth = json.loads(json.dumps(signed0))
    a0 = bytearray.fromhex(bad_auth["pq_sig"]["auth_path"][0])
    a0[0] ^= 0x01
    bad_auth["pq_sig"]["auth_path"][0] = a0.hex()
    assert pq.pq_verify_manifest(bad_auth, pk) is False

    # Remaining leaves succeed until exhaustion
    for _ in range(3):
        s = pq.pq_sign_manifest({"seq": _}, sk)
        assert pq.pq_verify_manifest(s, pk) is True
    with pytest.raises(ValueError, match="exhausted"):
        pq.pq_sign_manifest({"seq": 99}, sk)


# ---------------------------------------------------------------------------
# #308 Pure-Python age v1
# ---------------------------------------------------------------------------


def test_age_v1_roundtrip_armor_multichunk_and_wrong_key() -> None:
    id1, rec1 = pq.age_generate_keypair()
    id2, rec2 = pq.age_generate_keypair()
    id3, _ = pq.age_generate_keypair()
    assert id1.startswith("AGE-SECRET-KEY-1")
    assert rec1.startswith("age1")

    # Empty plaintext
    assert pq.age_decrypt(pq.age_encrypt(b"", rec1), id1) == b""

    # Multi-chunk (>64 KiB) + multi-recipient
    large = secrets.token_bytes(70_000)
    ct = pq.age_encrypt(large, [rec1, rec2])
    assert pq.age_decrypt(ct, id1) == large
    assert pq.age_decrypt(ct, id2) == large

    # Wrong key fails
    with pytest.raises(ValueError, match="No matching age identity"):
        pq.age_decrypt(ct, id3)

    # ASCII armor roundtrip
    msg = b"XENO v12 age v1 armored backup payload"
    armored = pq.age_encrypt(msg, rec1, armor=True)
    assert armored.startswith(b"-----BEGIN AGE ENCRYPTED FILE-----\n")
    assert armored.strip().endswith(b"-----END AGE ENCRYPTED FILE-----")
    assert pq.age_decrypt(armored, id1) == msg

    # Tampered header MAC fails
    raw_ct = bytearray(pq.age_encrypt(msg, rec1))
    hdr_sep = raw_ct.find(b"--- ")
    assert hdr_sep != -1
    raw_ct[hdr_sep + 5] = ord("A") if raw_ct[hdr_sep + 5] != ord("A") else ord("B")
    with pytest.raises(ValueError):
        pq.age_decrypt(bytes(raw_ct), id1)


# ---------------------------------------------------------------------------
# #315 DANE / TLSA & #316 Certificate Transparency (SCT)
# ---------------------------------------------------------------------------


def test_dane_tlsa_query_rr_response_and_cert_matching() -> None:
    pkt = pq.build_tlsa_dns_query("Example.COM", port=443, proto="tcp", tx_id=0x1234)
    tid, flags, qd, an, ns, ar = struct.unpack(">HHHHHH", pkt[:12])
    assert (tid, flags, qd, an, ns, ar) == (0x1234, 0x0100, 1, 0, 0, 0)
    expected_qname = b"\x04_443\x04_tcp\x07example\x03com\x00"
    assert pkt[12 : 12 + len(expected_qname)] == expected_qname
    qtype, qclass = struct.unpack(">HH", pkt[12 + len(expected_qname) :])
    assert (qtype, qclass) == (52, 1)

    cert_der, spki_der = _build_synthetic_x509_der(b"\x04" + bytes(range(32)))
    spki_hash = hashlib.sha256(spki_der).digest()
    rdata_spki = bytes([3, 1, 1]) + spki_hash
    parsed = pq.parse_tlsa_rr(rdata_spki)
    assert parsed["usage"] == 3
    assert parsed["selector"] == 1
    assert parsed["matching_type"] == 1
    assert pq.verify_cert_against_tlsa(cert_der, parsed) is True

    # Full-cert SHA-512 match & mismatch
    cert_hash512 = hashlib.sha512(cert_der).digest()
    full_rec = pq.parse_tlsa_rr(bytes([3, 0, 2]) + cert_hash512)
    assert pq.verify_cert_against_tlsa(cert_der, full_rec) is True
    assert pq.verify_cert_against_tlsa(cert_der + b"\x00", full_rec) is False

    # Build DNS response with compression pointer 0xC00C
    resp = (
        struct.pack(">HHHHHH", 0x1234, 0x8180, 1, 1, 0, 0)
        + pkt[12:]
        + b"\xc0\x0c"
        + struct.pack(">HHIH", 52, 1, 300, len(rdata_spki))
        + rdata_spki
    )
    rrs = pq.parse_tlsa_dns_response(resp)
    assert len(rrs) == 1
    assert rrs[0]["name"] == "_443._tcp.example.com"
    assert rrs[0]["cert_assoc_data"] == spki_hash.hex()

    # Compression pointer loop rejected
    loop_pkt = struct.pack(">HHHHHH", 1, 0x8180, 1, 0, 0, 0) + b"\xc0\x0c" + struct.pack(">HH", 52, 1)
    with pytest.raises(ValueError, match="loop"):
        pq.parse_tlsa_dns_response(loop_pkt)


def test_ct_sct_parse_and_policy_audit() -> None:
    log_a = hashlib.sha256(b"log-alpha").digest()
    log_b = hashlib.sha256(b"log-beta").digest()
    now_ms = 1_800_000_000_000
    entries = (
        _build_sct_entry(log_a, now_ms - 5_000, sig=b"\x11" * 64)
        + _build_sct_entry(log_b, now_ms - 4_000, sig=b"\x22" * 64)
    )
    raw_list = struct.pack(">H", len(entries)) + entries
    scts = pq.parse_sct_list(raw_list)
    assert len(scts) == 2
    assert scts[0]["hash_algorithm"] == "sha256"
    assert scts[0]["signature_algorithm"] == "ecdsa"

    ok = pq.audit_certificate_transparency(
        scts,
        trusted_logs=[log_a.hex(), log_b.hex()],
        now_ms=now_ms,
    )
    assert ok["compliant"] is True
    assert ok["distinct_logs"] == 2

    # Duplicate log fails distinct_logs quorum
    dup_audit = pq.audit_certificate_transparency([scts[0], scts[0]], now_ms=now_ms)
    assert dup_audit["compliant"] is False
    assert any("distinct" in iss for iss in dup_audit["issues"])

    # Future timestamp rejected
    future_sct = dict(scts[0])
    future_sct["timestamp_ms"] = now_ms + 3_600_000
    fut = pq.audit_certificate_transparency([future_sct, scts[1]], now_ms=now_ms)
    assert fut["compliant"] is False
    assert any("future" in iss for iss in fut["issues"])

    # Unsupported SCT version rejected
    bad_ver = _build_sct_entry(log_a, now_ms, version=1)
    with pytest.raises(ValueError, match="Unsupported SCT version"):
        pq.parse_sct_list(struct.pack(">H", len(bad_ver)) + bad_ver)


# ---------------------------------------------------------------------------
# #193 Encrypted LAN P2P Sync & #197 Ephemeral Tab-to-Phone Share
# ---------------------------------------------------------------------------


def test_lan_p2p_sync_live_loopback_and_psk_rejection() -> None:
    psk = secrets.token_bytes(32)
    wrong_psk = secrets.token_bytes(32)
    with pq.LanP2pSyncServer("127.0.0.1", 0, pre_shared_key=psk) as srv:
        host, port = srv.address
        client = pq.LanP2pSyncClient(host, port, pre_shared_key=psk, timeout=5.0)
        resp = client.send_sync_bundle({"records": [{"key": "k1", "val": "hello"}], "v": 3})
        assert resp["ok"] is True
        assert resp["proto"] == "XSYNC3-LAN"
        assert srv.received_payloads[0]["records"][0]["val"] == "hello"

        bad_client = pq.LanP2pSyncClient(host, port, pre_shared_key=wrong_psk, timeout=5.0)
        with pytest.raises(ValueError, match="authentication failed"):
            bad_client.send_sync_bundle({"records": []})


def test_ephemeral_tab_share_fragment_isolation_and_expiry() -> None:
    share = pq.create_ephemeral_tab_share(
        "https://docs.example.org/spec",
        title="Spec",
        content="Offline snippet",
        ttl_seconds=300,
        now=1000.0,
    )
    assert share["key_in_fragment_only"] is True
    assert "#k=" in share["share_url"]
    url_before_frag, frag = share["share_url"].split("#", 1)
    key_val = frag.split("=", 1)[1]
    assert key_val not in url_before_frag
    assert key_val not in json.dumps(share["server_payload"])

    opened = pq.decrypt_ephemeral_tab_share(share["share_url"], share["server_payload"], now=1100.0)
    assert opened["url"] == "https://docs.example.org/spec"
    assert opened["title"] == "Spec"
    assert opened["content"] == "Offline snippet"

    # Rejects key leaked into query string
    bad_query_url = f"{url_before_frag}?k={key_val}#{frag}"
    with pytest.raises(ValueError, match="query string"):
        pq.decrypt_ephemeral_tab_share(bad_query_url, share["server_payload"], now=1100.0)

    # Rejects missing fragment
    with pytest.raises(ValueError, match="Missing decryption key"):
        pq.decrypt_ephemeral_tab_share(url_before_frag, share["server_payload"], now=1100.0)

    # Rejects expired share
    with pytest.raises(ValueError, match="expired"):
        pq.decrypt_ephemeral_tab_share(share["share_url"], share["server_payload"], now=1400.0)


# ---------------------------------------------------------------------------
# #70 Windows Release Signing CLI
# ---------------------------------------------------------------------------


def test_sign_windows_release_cli_help_dry_run_and_verify(tmp_path: Path) -> None:
    help_proc = subprocess.run(
        [sys.executable, str(SIGN_CLI), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0
    assert "--verify" in help_proc.stdout
    assert "--pfx" in help_proc.stdout
    assert "--self-signed-dev" in help_proc.stdout
    assert "https://timestamp.digicert.com" in help_proc.stdout

    dummy_exe = tmp_path / "xeno-dummy.exe"
    dummy_exe.write_bytes(b"MZ" + b"\x00" * 64)

    dry_verify = subprocess.run(
        [sys.executable, str(SIGN_CLI), str(dummy_exe), "--verify", "--dry-run", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_verify.returncode == 0
    data = json.loads(dry_verify.stdout)
    assert data["ok"] is True
    assert data["dry_run"] is True

    dry_dev = subprocess.run(
        [sys.executable, str(SIGN_CLI), str(dummy_exe), "--self-signed-dev", "--dry-run", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_dev.returncode == 0
    dev_data = json.loads(dry_dev.stdout)
    assert dev_data["plan"]["mode"] == "self-signed-dev"
    assert dev_data["plan"]["timestamp_url"] == "https://timestamp.digicert.com"

    bad_ts = subprocess.run(
        [sys.executable, str(SIGN_CLI), str(dummy_exe), "--verify", "--timestamp", "http://insecure.local", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_ts.returncode == 2

    missing = subprocess.run(
        [sys.executable, str(SIGN_CLI), str(tmp_path / "missing.exe"), "--verify", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing.returncode == 2

    live_verify = subprocess.run(
        [sys.executable, str(SIGN_CLI), str(dummy_exe), "--verify", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    live_data = json.loads(live_verify.stdout)
    if os.name == "nt":
        assert live_data["status"] in ("NotSigned", "UnknownError", "Valid", "NotSupportedFileFormat"), live_data
        real_dll = SIGN_CLI.parent.parent / "kernels" / "xl_browser.dll"
        if real_dll.is_file():
            real_verify = subprocess.run(
                [sys.executable, str(SIGN_CLI), str(real_dll), "--verify", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            real_data = json.loads(real_verify.stdout)
            assert real_data["status"] in ("NotSigned", "Valid"), real_data
    else:
        assert live_data["status"] == "UnsupportedPlatform", live_data
