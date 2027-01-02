import ast
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_password_vault import (
    PasswordVault,
    build_autofill_login_js,
    generate_strong_password,
    normalize_vault_origin,
)


def test_normalize_vault_origin():
    assert normalize_vault_origin("https://GitHub.com/login?next=/foo#bar") == "https://github.com"
    assert normalize_vault_origin("https://example.com:443/path") == "https://example.com"
    assert normalize_vault_origin("http://localhost:8080/auth") == "http://localhost:8080"
    for bad in ("", "javascript:alert(1)", "ftp://example.com/", "file:///C:/a", "https://a.com/\r\nbad"):
        with pytest.raises(ValueError):
            normalize_vault_origin(bad)


def test_vault_roundtrip_restart_persistence_and_no_plaintext(tmp_path):
    secret = "S3cur3!Xeno$Vault#2026"
    v1 = PasswordVault(str(tmp_path))
    meta = v1.save_credential("https://github.com/login", "bahira", secret)
    assert "password" not in meta and "blob" not in meta
    assert meta["origin"] == "https://github.com"
    assert meta["username"] == "bahira"

    # Raw file on disk must never contain the plaintext password.
    raw_disk = open(v1.vault_path, "r", encoding="utf-8").read()
    assert secret not in raw_disk
    assert v1.backend_name in ("dpapi", "hmac-ctr")

    # Fresh instance simulates browser restart.
    v2 = PasswordVault(str(tmp_path))
    entries = v2.list_credentials()
    assert len(entries) == 1
    assert entries[0]["id"] == meta["id"]
    assert v2.get_password(meta["id"]) == secret
    assert v2.find_for_origin("https://github.com/settings/profile")[0]["username"] == "bahira"
    assert v2.find_for_origin("https://evil.example/github.com") == []

    # Upsert updates password without duplicating row.
    v2.save_credential("https://github.com", "bahira", "NewPass!9999")
    assert len(v2.list_credentials()) == 1
    assert v2.get_password(meta["id"]) == "NewPass!9999"

    # Search filter, delete, and clear.
    v2.save_credential("https://news.ycombinator.com", "alice", "HackerPass!42")
    assert len(v2.list_credentials("github")) == 1
    assert len(v2.list_credentials("alice")) == 1
    assert v2.delete_credential(meta["id"]) is True
    assert v2.delete_credential(meta["id"]) is False
    assert len(v2.list_credentials()) == 1
    v2.clear()
    assert v2.list_credentials() == []


def test_generate_strong_password():
    p1 = generate_strong_password(24, symbols=True)
    p2 = generate_strong_password(24, symbols=True)
    assert len(p1) == 24 and p1 != p2
    assert any(c.isupper() for c in p1)
    assert any(c.islower() for c in p1)
    assert any(c.isdigit() for c in p1)
    assert any(not c.isalnum() for c in p1)
    assert len(generate_strong_password(2, symbols=False)) == 8
    assert all(c.isalnum() for c in generate_strong_password(16, symbols=False))


def test_build_autofill_login_js_escapes_safely():
    js = build_autofill_login_js('u"\\</script>', "p'\"\\</script>", "https://example.com/login")
    assert "</script>" not in js
    assert "\\u003c/script>" in js
    assert "HTMLInputElement.prototype" in js
    assert "window.location.origin !== expected" in js
    assert '"https://example.com"' in js
    with pytest.raises(ValueError):
        build_autofill_login_js("u", "p", "")


def test_native_host_password_vault_wiring():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    src = open(host_path, "r", encoding="utf-8").read()
    tree = ast.parse(src, filename=host_path)
    fns = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "open_passwords_dialog" in fns
    assert '"open_passwords"' in src
    from xeno_native_host import match_shortcut

    assert match_shortcut(True, True, False, "M") == "passwords"
