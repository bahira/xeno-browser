"""Tests for xeno_network_profile.py live Tor ControlPort client, tracking stripper & GPC."""

from __future__ import annotations

import os
import socket
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_network_profile as np_mod


class _MockTorControlServer:
    """Minimal loopback TCP Tor ControlPort mock server."""

    def __init__(self, *, expected_auth: str = "AUTHENTICATE") -> None:
        self.expected_auth = expected_auth
        self.received: list[str] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(2)
        self.port = self._sock.getsockname()[1]
        self._stop = False
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop = True
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)

    def _serve(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            with conn:
                conn.settimeout(2.0)
                buf = b""
                authed = False
                while not self._stop:
                    try:
                        chunk = conn.recv(4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        cmd = raw.rstrip(b"\r").decode("utf-8")
                        self.received.append(cmd)
                        if cmd.startswith("AUTHENTICATE"):
                            if cmd == self.expected_auth:
                                authed = True
                                conn.sendall(b"250 OK\r\n")
                            else:
                                conn.sendall(b"515 Authentication failed: Bad auth\r\n")
                        elif not authed:
                            conn.sendall(b"514 Authentication required.\r\n")
                        elif cmd == "SIGNAL NEWNYM":
                            conn.sendall(b"250 OK\r\n")
                        elif cmd == "GETINFO status/bootstrap-phase":
                            conn.sendall(
                                b'250-status/bootstrap-phase=NOTICE BOOTSTRAP PROGRESS=100 TAG=done SUMMARY="Done"\r\n'
                                b"250 OK\r\n"
                            )
                        elif cmd == "GETINFO circuit-status":
                            conn.sendall(
                                b"250+circuit-status=\r\n"
                                b"1 BUILT $AAA~g1,$BBB~g2,$CCC~g3 PURPOSE=GENERAL\r\n"
                                b"2 EXTENDED $DDD~g4 PURPOSE=HS_CLIENT_REND\r\n"
                                b".\r\n"
                                b"250 OK\r\n"
                            )
                        else:
                            conn.sendall(b"510 Unrecognized command\r\n")


def test_tor_control_client_null_auth_and_commands():
    srv = _MockTorControlServer(expected_auth="AUTHENTICATE")
    srv.start()
    try:
        with np_mod.TorControlClient("127.0.0.1", srv.port, timeout=2.0) as client:
            assert client.is_connected is True
            assert client.authenticate() is True
            assert client.signal_newnym() is True
            bp = client.get_bootstrap_status()
            assert bp["progress"] == 100 and bp["done"] is True and bp["tag"] == "done"
            circs = client.get_circuit_status()
            assert len(circs) == 2
            assert circs[0]["id"] == "1" and circs[0]["status"] == "BUILT"
            assert circs[1]["purpose"] == "HS_CLIENT_REND"
        assert client.is_connected is False
    finally:
        srv.stop()


def test_tor_control_client_password_auth():
    srv = _MockTorControlServer(expected_auth='AUTHENTICATE "my\\"secret"')
    srv.start()
    try:
        with np_mod.TorControlClient("127.0.0.1", srv.port, timeout=2.0, password='my"secret') as client:
            assert client.authenticate() is True
            assert client.signal_newnym() is True
        with np_mod.TorControlClient("127.0.0.1", srv.port, timeout=2.0, password="wrong") as client:
            with pytest.raises(np_mod.TorControlError):
                client.authenticate()
    finally:
        srv.stop()


def test_tor_control_client_cookie_auth(tmp_path):
    cookie = bytes(range(32))
    cookie_file = tmp_path / "control_auth_cookie"
    cookie_file.write_bytes(cookie)
    srv = _MockTorControlServer(expected_auth=f"AUTHENTICATE {cookie.hex()}")
    srv.start()
    try:
        with np_mod.TorControlClient("127.0.0.1", srv.port, timeout=2.0, cookie_path=str(cookie_file)) as client:
            assert client.authenticate() is True
            bp = client.get_bootstrap_status()
            assert bp["progress"] == 100
    finally:
        srv.stop()


def test_tor_control_client_rejects_injection_and_dead_port():
    with pytest.raises(ValueError):
        np_mod.TorControlClient("127.0.0.1", 0)
    with pytest.raises(ValueError):
        np_mod.TorControlClient("127.0.0.1\r\nBAD", 9051)
    with pytest.raises(ValueError):
        np_mod.TorControlClient("127.0.0.1", 9051, timeout=0)

    # Dead port raises TorControlError
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    dead_port = s.getsockname()[1]
    s.close()
    client = np_mod.TorControlClient("127.0.0.1", dead_port, timeout=0.5)
    with pytest.raises(np_mod.TorControlError):
        client.connect()


def test_strip_tracking_params():
    url = (
        "https://example.com/article?id=42&utm_source=x&UTM_MEDIUM=social"
        "&fbclid=abc&gclid=def&dclid=ghi&msclkid=jkl&mc_eid=mno&yclid=pqr"
        "&igshid=stu&si=vwx&ref_src=yz&_hsenc=1&_hsmi=2&spm=3&page=2#sec"
    )
    cleaned, removed = np_mod.strip_tracking_params(url)
    assert cleaned == "https://example.com/article?id=42&page=2#sec"
    assert len(removed) == 14

    # Untouched clean URL returns exact original string
    clean_url = "https://example.com/search?q=xeno&lang=en#top"
    assert np_mod.strip_tracking_params(clean_url) == (clean_url, [])

    # Non-HTTP / malformed URLs are returned safely without crashing
    assert np_mod.strip_tracking_params("mailto:a@b.com?utm_source=x") == ("mailto:a@b.com?utm_source=x", [])
    assert np_mod.strip_tracking_params("javascript:alert(1)?fbclid=1") == ("javascript:alert(1)?fbclid=1", [])
    assert np_mod.strip_tracking_params("http://[invalid") == ("http://[invalid", [])
    assert np_mod.strip_tracking_params("") == ("", [])


def test_onion_host_validation_and_gpc_headers():
    v3_host = "duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion"
    assert np_mod.is_valid_onion_host(v3_host) is True
    assert np_mod.is_valid_onion_host(f"sub.{v3_host}.") is True
    assert np_mod.is_valid_onion_host("short.onion") is False
    assert np_mod.is_valid_onion_host(f"https://{v3_host}/") is False
    assert np_mod.is_valid_onion_host("example.com") is False

    assert np_mod.GLOBAL_PRIVACY_CONTROL_HEADER == ("Sec-GPC", "1")
    assert np_mod.build_privacy_headers(enable_gpc=True) == {"Sec-GPC": "1"}
    assert np_mod.build_privacy_headers(enable_gpc=False) == {}
    assert np_mod.build_privacy_headers(enable_gpc=True, enable_dnt=True) == {"Sec-GPC": "1", "DNT": "1"}
