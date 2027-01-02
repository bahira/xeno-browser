"""Tests for xeno_password_vault.py v2 — RFC 6238 TOTP, offline audit & Chrome/Bitwarden CSV."""

from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_password_vault import (
    audit_vault_entries,
    classify_password_strength,
    estimate_password_entropy,
    export_csv,
    generate_totp,
    import_csv,
    parse_otpauth_uri,
    totp_seconds_remaining,
)


# Official RFC 6238 Appendix B test vectors (base32 encoded ASCII seeds)
_RFC_SHA1_B32 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # 20 bytes: "12345678901234567890"
_RFC_SHA256_B32 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZA"  # 32 bytes
_RFC_SHA512_B32 = (
    "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNA="  # 64 bytes
)


@pytest.mark.parametrize(
    ("ts", "algo", "secret", "expected"),
    [
        (59, "SHA1", _RFC_SHA1_B32, "94287082"),
        (1111111109, "SHA1", _RFC_SHA1_B32, "07081804"),
        (1111111111, "SHA1", _RFC_SHA1_B32, "14050471"),
        (1234567890, "SHA1", _RFC_SHA1_B32, "89005924"),
        (2000000000, "SHA1", _RFC_SHA1_B32, "69279037"),
        (20000000000, "SHA1", _RFC_SHA1_B32, "65353130"),
        (59, "SHA256", _RFC_SHA256_B32, "46119246"),
        (1111111109, "SHA256", _RFC_SHA256_B32, "68084774"),
        (59, "SHA512", _RFC_SHA512_B32, "90693936"),
        (1111111109, "SHA512", _RFC_SHA512_B32, "25091201"),
    ],
)
def test_rfc6238_official_vectors(ts, algo, secret, expected):
    assert generate_totp(secret, timestamp=ts, period=30, digits=8, algorithm=algo) == expected


def test_totp_tolerates_case_spaces_padding_and_seconds_remaining():
    spaced = "gezd gnbv gy3t qojq gezd gnbv gy3t qojq==="
    assert generate_totp(spaced, timestamp=59, digits=8) == "94287082"
    assert generate_totp(spaced, timestamp=59, digits=6) == "287082"
    assert totp_seconds_remaining(timestamp=0, period=30) == 30
    assert totp_seconds_remaining(timestamp=1, period=30) == 29
    assert totp_seconds_remaining(timestamp=29, period=30) == 1
    assert totp_seconds_remaining(timestamp=30, period=30) == 30

    with pytest.raises(ValueError):
        generate_totp("NOT!VALID!BASE32")
    with pytest.raises(ValueError):
        generate_totp(_RFC_SHA1_B32, digits=5)
    with pytest.raises(ValueError):
        generate_totp(_RFC_SHA1_B32, algorithm="MD5")
    with pytest.raises(ValueError):
        generate_totp(_RFC_SHA1_B32, period=0)


def test_parse_otpauth_uri():
    uri = (
        "otpauth://totp/GitHub:bahira%40example.com"
        f"?secret={_RFC_SHA1_B32.lower()}&issuer=GitHub&algorithm=SHA256&digits=8&period=60"
    )
    info = parse_otpauth_uri(uri)
    assert info["type"] == "totp"
    assert info["issuer"] == "GitHub"
    assert info["account"] == "bahira@example.com"
    assert info["secret"] == _RFC_SHA1_B32
    assert info["algorithm"] == "SHA256"
    assert info["digits"] == 8
    assert info["period"] == 60

    for bad in (
        "https://example.com/?secret=AAAA",
        "otpauth://hotp/Test?secret=GEZDGNBVGY3TQOJQ",
        "otpauth://totp/NoSecret",
        "otpauth://totp/Bad?secret=GEZDGNBV&digits=9",
        "otpauth://totp/Bad?secret=GEZDGNBV&algorithm=MD5",
        "otpauth://totp/Bad?secret=GEZDGNBV&period=0",
    ):
        with pytest.raises(ValueError):
            parse_otpauth_uri(bad)


def test_audit_vault_entries_flags_and_no_plaintext_leak():
    reused_pw = "Reused!Pass#2026"
    entries = [
        {"id": "1", "origin": "https://a.example", "username": "alice", "password": "password"},
        {"id": "2", "origin": "https://b.example", "username": "bob", "password": "Ab1!"},
        {"id": "3", "origin": "https://c.example", "username": "carol", "password": reused_pw},
        {"id": "4", "origin": "https://d.example", "username": "dave", "password": reused_pw},
        {"id": "5", "origin": "https://e.example", "username": "eve", "password": "X9!kL2#mP7$qR4%vN8&z"},
    ]
    report = audit_vault_entries(entries)
    assert report["total"] == 5
    assert report["common_count"] == 1
    assert report["short_count"] == 2
    assert report["reused_count"] == 2
    assert len(report["reused_groups"]) == 1
    assert report["reused_groups"][0]["count"] == 2
    assert 0 <= report["score"] <= 100

    # Plaintext passwords must NEVER appear anywhere in serialized audit report
    serialized = repr(report)
    for e in entries:
        assert e["password"] not in serialized

    by_id = {r["id"]: r for r in report["entries"]}
    assert "common" in by_id["1"]["flags"]
    assert by_id["1"]["strength"] == "weak"
    assert "short" in by_id["2"]["flags"]
    assert "reused" in by_id["3"]["flags"]
    assert "reused" in by_id["4"]["flags"]
    assert by_id["5"]["strength"] == "excellent"

    assert estimate_password_entropy("password") < estimate_password_entropy("X9!kL2#mP7$qR4%vN8&z")
    assert classify_password_strength("X9!kL2#mP7$qR4%vN8&z") == "excellent"


def test_import_and_export_chrome_and_bitwarden_csv():
    chrome_csv = (
        "\ufeffname,url,username,password,note\n"
        'GitHub,https://github.com/login,bahira,"S3cr3t,Pass!","hello ""world"""\n'
        "Empty,,,\n"
    )
    imported_c = import_csv(chrome_csv)
    assert len(imported_c) == 1
    assert imported_c[0]["source_format"] == "chrome"
    assert imported_c[0]["password"] == "S3cr3t,Pass!"
    assert imported_c[0]["notes"] == 'hello "world"'

    bw_csv = (
        "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp\n"
        "Work,0,login,GitLab,my note,,0,https://gitlab.com,alice,Pass!99,JBSWY3DPEHPK3PXP\n"
        "Notes,0,note,Secure Note,ignore me,,,,,,\n"
    )
    imported_b = import_csv(bw_csv)
    assert len(imported_b) == 1
    assert imported_b[0]["source_format"] == "bitwarden"
    assert imported_b[0]["totp"] == "JBSWY3DPEHPK3PXP"

    # Export with formula-injection neutralization enabled (default)
    risky = [
        {
            "name": "=CMD|' /C calc'!A0",
            "url": "https://example.com",
            "username": "+admin",
            "password": "-pass,with\"quote",
            "notes": "@mention",
            "totp": "JBSWY3DPEHPK3PXP",
        }
    ]
    safe_out = export_csv(risky, format="chrome", neutralize_formulas=True)
    parsed_safe = import_csv(safe_out)
    assert parsed_safe[0]["name"].startswith("'")
    assert parsed_safe[0]["username"].startswith("'")
    assert parsed_safe[0]["password"].startswith("'")
    assert parsed_safe[0]["notes"].startswith("'")

    # Export raw (neutralize_formulas=False) preserves exact values across round-trip
    raw_out = export_csv(risky, format="bitwarden", neutralize_formulas=False)
    parsed_raw = import_csv(raw_out)
    assert parsed_raw[0]["name"] == "=CMD|' /C calc'!A0"
    assert parsed_raw[0]["password"] == '-pass,with"quote'
    assert parsed_raw[0]["totp"] == "JBSWY3DPEHPK3PXP"

    with pytest.raises(ValueError):
        import_csv("foo,bar\n1,2\n")
    with pytest.raises(ValueError):
        export_csv([], format="keepass")
