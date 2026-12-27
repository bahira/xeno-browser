import os
import sys
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_gsub_shield import check_url_phishing_shield
from xeno_single_instance import (
    MAX_IPC_PAYLOAD_BYTES,
    SingleInstanceServer,
    get_pipe_name,
    parse_ipc_message,
    try_forward_to_existing_instance,
    validate_ipc_url,
)


def test_ipc_validation_and_pipe_name():
    name = get_pipe_name("work profile/../../evil")
    assert name.startswith(r"\\.\pipe\XenoBrowser_")
    assert ".." not in name
    assert validate_ipc_url("") == ""
    assert validate_ipc_url("https://github.com/bahira/xeno") == "https://github.com/bahira/xeno"
    assert validate_ipc_url("file:///C:/tmp/a.html") == "file:///C:/tmp/a.html"
    assert validate_ipc_url("javascript:alert(1)") is None
    assert validate_ipc_url("https://a.com/\r\nbad") is None
    assert validate_ipc_url("https://a.com/" + "x" * MAX_IPC_PAYLOAD_BYTES) is None

    assert parse_ipc_message(b'{"action":"open_url","url":"https://example.com/"}') == "https://example.com/"
    assert parse_ipc_message(b'{"action":"open_url","url":""}') == ""
    assert parse_ipc_message(b'{"action":"exec","url":"https://example.com/"}') is None
    assert parse_ipc_message(b"not-json") is None
    assert parse_ipc_message(b"x" * (MAX_IPC_PAYLOAD_BYTES + 10)) is None


def test_single_instance_named_pipe_roundtrip():
    if sys.platform != "win32":
        return
    prof = f"test_ipc_{uuid.uuid4().hex[:10]}"
    received = []
    srv = SingleInstanceServer(prof, lambda u: received.append(u))
    assert srv.start() is True
    try:
        # Give daemon thread a brief moment to create the pipe.
        deadline = time.time() + 1.0
        ok = False
        while time.time() < deadline:
            if try_forward_to_existing_instance(prof, "https://github.com/bahira/xeno-browser", timeout_ms=100):
                ok = True
                break
            time.sleep(0.02)
        assert ok is True
        assert received == ["https://github.com/bahira/xeno-browser"]

        assert try_forward_to_existing_instance(prof, "", timeout_ms=200) is True
        assert received == ["https://github.com/bahira/xeno-browser", ""]

        assert try_forward_to_existing_instance(prof, "javascript:alert(1)", timeout_ms=100) is False
        assert len(received) == 2
    finally:
        srv.stop()

    assert try_forward_to_existing_instance(prof, "https://example.com/", timeout_ms=50) is False


def test_live_gsub_phishing_shield():
    assert check_url_phishing_shield("https://github.com/bahira/xeno") == {"badge": "badge.SAFE", "blocked": False}
    assert check_url_phishing_shield("https://paypal-login.evil/account") == {"badge": "badge.PHISH", "blocked": True}
    assert check_url_phishing_shield("https://secure-verify.xyz/reset") == {"badge": "badge.PHISH", "blocked": True}
    assert check_url_phishing_shield("https://doubleclick.net/pixel")["blocked"] is False
    assert check_url_phishing_shield("about:blank") == {"badge": "badge.SAFE", "blocked": False}
