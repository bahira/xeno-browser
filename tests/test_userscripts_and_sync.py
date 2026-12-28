import ast
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_tabs_state import (
    TAB_GROUP_COLORS,
    assign_tab_group,
    clear_tab_group,
    detach_tab_command,
    format_grouped_title,
)
from xeno_userscripts import UserScriptStore, match_url_pattern, wrap_userscript_js
from xeno_v5_utils import decrypt_sync_bundle, encrypt_sync_bundle


def test_tab_groups_and_detach_command():
    tab = {"title": "Repo", "url": "https://github.com/bahira/xeno-browser"}
    assign_tab_group(tab, "  Research   Docs  ", "emerald")
    assert tab["group"] == "Research Docs"
    assert tab["group_color"] == "emerald"
    assert "emerald" in TAB_GROUP_COLORS
    assert format_grouped_title("Repo", tab["group"]) == "[Research Docs] Repo"

    assign_tab_group(tab, "Work", "unknown_color")
    assert tab["group_color"] == "cyan"

    clear_tab_group(tab)
    assert "group" not in tab and "group_color" not in tab
    assert format_grouped_title("Repo", "") == "Repo"

    cmd = detach_tab_command("python.exe", "xeno_browser.py", "https://github.com/bahira/xeno")
    assert cmd == ["python.exe", "xeno_browser.py", "--new-instance", "https://github.com/bahira/xeno"]
    assert detach_tab_command("xeno.exe", None, "https://example.com/") == [
        "xeno.exe", "--new-instance", "https://example.com/"
    ]
    assert detach_tab_command("xeno.exe", None, "javascript:alert(1)") == []
    assert detach_tab_command("xeno.exe", None, "https://a.com/\r\nbad") == []


def test_userscript_matching_and_store_roundtrip(tmp_path):
    assert match_url_pattern("*", "https://github.com/bahira/xeno") is True
    assert match_url_pattern("*://*.github.com/*", "https://api.github.com/repos") is True
    assert match_url_pattern("https://github.com/*", "https://github.com/bahira/xeno") is True
    assert match_url_pattern("github.com", "https://github.com/bahira/xeno") is True
    assert match_url_pattern("github.com", "https://gitlab.com/bahira") is False
    assert match_url_pattern("*", "javascript:alert(1)") is False
    assert match_url_pattern("*", "data:text/html,hi") is False

    wrapped = wrap_userscript_js("My<Script>", "console.log(1);")
    assert "try {" in wrapped and "catch (err)" in wrapped and "\\u003c" in wrapped

    store = UserScriptStore(str(tmp_path))
    rec = store.save_script("Accent Bar", "*://*.github.com/*", "document.body.dataset.xeno = '1';")
    assert len(store.matching_scripts_for_url("https://github.com/bahira/xeno-browser")) == 1
    assert store.matching_scripts_for_url("https://example.com/") == []

    # Disabled scripts do not inject.
    assert store.toggle_script(rec["id"]) is False
    assert store.matching_scripts_for_url("https://github.com/bahira/xeno-browser") == []
    assert store.toggle_script(rec["id"]) is True

    # Reload from disk simulates restart.
    store2 = UserScriptStore(str(tmp_path))
    assert len(store2.list_scripts()) == 1
    assert store2.delete_script(rec["id"]) is True
    assert store2.list_scripts() == []

    with pytest.raises(ValueError):
        store2.save_script("", "*", "x")


def test_xsync2_bundle_roundtrip_and_wrong_passphrase():
    payload = {
        "version": 2,
        "bookmarks": {"dev": [{"title": "XENO", "url": "https://github.com/bahira/xeno-browser"}]},
        "permissions": [{"origin": "https://github.com", "kind": "notifications", "decision": "block"}],
        "userscripts": [{"name": "Test", "match": "*", "code": "console.log(1);", "enabled": True}],
    }
    blob = encrypt_sync_bundle(payload, "StrongPass#2026")
    dec = decrypt_sync_bundle(blob, "StrongPass#2026")
    assert dec == payload
    with pytest.raises(ValueError):
        decrypt_sync_bundle(blob, "WrongPass#2026")


def test_native_host_wiring_groups_userscripts_sync():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    src = open(host_path, "r", encoding="utf-8").read()
    tree = ast.parse(src, filename=host_path)
    fns = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "open_userscripts_dialog" in fns
    assert "open_sync_dialog" in fns
    assert "detach_tab_command" in src
    assert "assign_tab_group" in src
    from xeno_native_host import match_shortcut

    assert match_shortcut(True, True, False, "J") == "userscripts"
    assert match_shortcut(True, True, False, "Y") == "sync"
