"""Tests for xeno_network_profile.py — NetworkProfile, Tor helpers, kill switch & invariants."""

from __future__ import annotations

import os
import socket
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_daily_driver as dd
import xeno_network_profile as np_mod


def test_honest_tor_warning_present():
    assert "not full anonymity" in np_mod.HONEST_TOR_WARNING.lower()
    assert "not tor browser" in np_mod.HONEST_TOR_WARNING.lower()


def test_network_profile_invariants_and_persistence(tmp_path):
    store = dd.DailyDriverStore(str(tmp_path / "profile"))

    # Default direct profile when unset
    d0 = np_mod.load_network_profile(store, "perso")
    assert d0.kind == "direct"
    assert np_mod.should_persist_data(d0) is True

    # Valid Tor profile persisted and reloaded
    tor = np_mod.NetworkProfile.from_dict({
        "id": "tor-ws",
        "kind": "tor",
        "proxy_url": "socks5h://127.0.0.1:9050",
    })
    assert tor.kill_switch is True
    assert tor.disable_quic is True
    assert tor.ephemeral_data is True
    assert tor.webrtc_policy == "disable_non_proxied_udp"
    assert np_mod.should_persist_data(tor) is False

    np_mod.save_network_profile(store, "tor", tor)
    reloaded_store = dd.DailyDriverStore(str(tmp_path / "profile"))
    loaded = np_mod.load_network_profile(reloaded_store, "tor")
    assert loaded.to_dict() == tor.to_dict()

    # Invariant failures
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="t", kind="tor", proxy_url="", webrtc_policy="disable_non_proxied_udp", kill_switch=True, disable_quic=True).validate()
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="t", kind="tor", proxy_url="socks5://127.0.0.1:9050", webrtc_policy="default", kill_switch=True, disable_quic=True).validate()
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="t", kind="tor", proxy_url="socks5://127.0.0.1:9050", webrtc_policy="disable_non_proxied_udp", kill_switch=False, disable_quic=True).validate()
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="t", kind="socks5", proxy_url="socks5://127.0.0.1:1080", webrtc_policy="default").validate()
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="t", kind="tor", proxy_url="http://127.0.0.1:9050", webrtc_policy="disable_non_proxied_udp", kill_switch=True, disable_quic=True).validate()
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="t", kind="tor", proxy_url="socks5://127.0.0.1:9050", bypass_list=("localhost",), webrtc_policy="disable_non_proxied_udp", kill_switch=True, disable_quic=True).validate()
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="t", kind="tor", proxy_url="socks5://127.0.0.1:9050", dns_mode="system", webrtc_policy="disable_non_proxied_udp", kill_switch=True, disable_quic=True).validate()


def test_build_browser_args_and_injection_rejection():
    tor = np_mod.NetworkProfile.from_dict({
        "id": "tor1",
        "kind": "tor",
        "proxy_url": "socks5h://127.0.0.1:9050",
    })
    args = np_mod.build_browser_args(tor, "--enable-gpu-rasterization")
    assert "--enable-gpu-rasterization" in args
    assert "--proxy-server=socks5://127.0.0.1:9050" in args
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in args
    assert "--disable-quic" in args
    assert '--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"' in args

    tor_remote = np_mod.NetworkProfile.from_dict({
        "id": "tor2",
        "kind": "tor",
        "proxy_url": "socks5h://192.0.2.10:9050",
    })
    assert '--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 192.0.2.10"' in np_mod.build_browser_args(tor_remote)

    direct_doh = np_mod.NetworkProfile(
        id="doh",
        kind="direct",
        dns_mode="doh",
        doh_template="https://cloudflare-dns.com/dns-query",
    )
    doh_args = np_mod.build_browser_args(direct_doh)
    assert "--dns-over-https-templates=https://cloudflare-dns.com/dns-query" in doh_args
    assert "--proxy-server=" not in doh_args

    # Reject CLI / whitespace / quote injection
    for bad_proxy in (
        "socks5://127.0.0.1:9050 --no-sandbox",
        "socks5://127.0.0.1:9050\n--evil",
        'socks5://127.0.0.1:9050"foo',
        "socks5://127.0.0.1:9050;calc",
    ):
        with pytest.raises(ValueError):
            np_mod.build_browser_args(
                np_mod.NetworkProfile(id="bad", kind="socks5", proxy_url=bad_proxy, webrtc_policy="disable_non_proxied_udp")
            )

    # DoH disallowed in Tor mode and must be https:// in direct mode
    with pytest.raises(ValueError):
        np_mod.NetworkProfile.from_dict({
            "id": "t",
            "kind": "tor",
            "proxy_url": "socks5://127.0.0.1:9050",
            "doh_template": "https://cloudflare-dns.com/dns-query",
        })
    with pytest.raises(ValueError):
        np_mod.NetworkProfile(id="d", kind="direct", dns_mode="doh", doh_template="http://insecure.example/dns").validate()


def test_probe_proxy_health_socks5_and_fail_closed():
    # Direct passes without network
    assert np_mod.probe_proxy_health(np_mod.NetworkProfile())["ok"] is True

    # Mock SOCKS5 server accepting username/password (0x02) or no-auth (0x00)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(2)
    port = srv.getsockname()[1]

    def _serve_socks5():
        try:
            conn, _ = srv.accept()
            with conn:
                greeting = conn.recv(16)
                if greeting.startswith(b"\x05"):
                    conn.sendall(b"\x05\x00")
        finally:
            srv.close()

    t = threading.Thread(target=_serve_socks5, daemon=True)
    t.start()

    prof = np_mod.NetworkProfile.from_dict({
        "id": "tor-mock",
        "kind": "tor",
        "proxy_url": f"socks5://127.0.0.1:{port}",
    })
    health = np_mod.probe_proxy_health(prof, timeout=2.0)
    assert health["ok"] is True
    assert health["reason"] == "socks5_ready"
    t.join(timeout=2.0)

    # Dead port -> fail-closed ok=False
    dead = np_mod.NetworkProfile.from_dict({
        "id": "tor-dead",
        "kind": "tor",
        "proxy_url": f"socks5://127.0.0.1:{port}",
    })
    dead_health = np_mod.probe_proxy_health(dead, timeout=0.5)
    assert dead_health["ok"] is False

    # HTTP proxy probe must verify HTTP/ response (reject non-HTTP open TCP port)
    def _run_one_shot(reply: bytes) -> tuple[int, threading.Thread]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        p = s.getsockname()[1]

        def _serve():
            try:
                conn, _ = s.accept()
                with conn:
                    conn.recv(256)
                    conn.sendall(reply)
            finally:
                s.close()

        th = threading.Thread(target=_serve, daemon=True)
        th.start()
        return p, th

    hp, ht = _run_one_shot(b"HTTP/1.0 405 Method Not Allowed\r\n\r\n")
    http_prof = np_mod.NetworkProfile.from_dict({"id": "h1", "kind": "http", "proxy_url": f"http://127.0.0.1:{hp}"})
    assert np_mod.probe_proxy_health(http_prof, timeout=2.0)["ok"] is True
    ht.join(timeout=2.0)

    bp, bt = _run_one_shot(b"SSH-2.0-FakeBanner\r\n")
    bad_http_prof = np_mod.NetworkProfile.from_dict({"id": "h2", "kind": "http", "proxy_url": f"http://127.0.0.1:{bp}"})
    bad_res = np_mod.probe_proxy_health(bad_http_prof, timeout=2.0)
    assert bad_res["ok"] is False and bad_res["reason"] == "http_proxy_probe_failed"
    bt.join(timeout=2.0)


def test_onion_gating_onion_location_and_referer_trim():
    v3_onion = "http://duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion/search"
    v3_onion_https = "https://duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion/"
    assert np_mod.is_onion_url(v3_onion) is True
    assert np_mod.is_onion_url("https://sub.duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion/") is True
    assert np_mod.is_onion_url("https://onion/") is True
    assert np_mod.is_onion_url("http://a.onion/") is True
    assert np_mod.is_onion_url("https://example.com/test.onion") is False

    direct = np_mod.NetworkProfile()
    tor = np_mod.NetworkProfile.from_dict({"id": "tor", "kind": "tor", "proxy_url": "socks5://127.0.0.1:9050"})
    ok_d, msg_d = np_mod.check_onion_navigation(v3_onion, direct)
    assert ok_d is False and ".onion" in msg_d
    ok_short, msg_short = np_mod.check_onion_navigation("http://a.onion/", direct)
    assert ok_short is False and ".onion" in msg_short
    assert np_mod.check_onion_navigation(v3_onion, tor) == (True, "ok")

    # Onion-Location accepted only on HTTPS clearnet responses with strict v3 56-char base32 label
    assert np_mod.parse_onion_location_header(v3_onion_https, "https://duckduckgo.com/") == v3_onion_https
    assert np_mod.parse_onion_location_header("http://a.onion/", "https://duckduckgo.com/") is None
    assert np_mod.parse_onion_location_header("https://facebookcorewwwi.onion/", "https://duckduckgo.com/") is None
    assert np_mod.parse_onion_location_header(v3_onion_https, "http://duckduckgo.com/") is None
    assert np_mod.parse_onion_location_header(v3_onion_https, v3_onion) is None
    assert np_mod.parse_onion_location_header("https://evil.com/", "https://duckduckgo.com/") is None
    assert np_mod.parse_onion_location_header(f"{v3_onion_https}\r\nX-Evil: 1", "https://duckduckgo.com/") is None

    # Referer trimming
    assert np_mod.trim_referer("https://site.example/private?tok=1", "https://other.example/p", tor) == ""
    assert np_mod.trim_referer("https://site.example/private?tok=1", "https://site.example/next", tor) == "https://site.example/"
    assert np_mod.trim_referer("https://site.example/a", "http://site.example/b", direct) == ""
    assert np_mod.trim_referer("https://site.example/a?x=1", "https://other.example/b", direct) == "https://site.example/"
    assert np_mod.trim_referer("https://site.example/a", v3_onion, tor) == ""


def test_torrc_controlport_parsers_creds_and_warp_detection():
    rc = np_mod.generate_torrc(
        r"C:\tmp\tor",
        9050,
        9051,
        extra_socks_ports=(9052,),
        bridges=("obfs4 192.0.2.1:443 FINGERPRINT cert=abc iat-mode=0",),
        transport_plugins=("obfs4 exec lyrebird.exe",),
    )
    assert 'DataDirectory "C:\\\\tmp\\\\tor"' in rc
    rc_space = np_mod.generate_torrc(r'C:\Users\My User\tor #1 "quoted"', 9050, 9051)
    assert 'DataDirectory "C:\\\\Users\\\\My User\\\\tor #1 \\"quoted\\""' in rc_space
    rc_posix = np_mod.generate_torrc("/var/lib/tor", 9050, 9051)
    assert "DataDirectory /var/lib/tor" in rc_posix
    assert "SocksPort 127.0.0.1:9050 IsolateSOCKSAuth" in rc
    assert "SocksPort 127.0.0.1:9052 IsolateSOCKSAuth" in rc
    assert "ControlPort 127.0.0.1:9051" in rc
    assert "CookieAuthentication 1" in rc
    assert "UseBridges 1" in rc
    assert "Bridge obfs4 192.0.2.1:443" in rc

    # Injection rejected
    with pytest.raises(ValueError):
        np_mod.generate_torrc("/tmp/tor\nControlPort 0.0.0.0:9051", 9050, 9051)
    with pytest.raises(ValueError):
        np_mod.generate_torrc("/tmp/tor", 9050, 9051, bridges=("obfs4 x\r\nHashedControlPassword bad",))

    # ControlPort auth cookie formatting
    cookie = bytes(range(32))
    assert np_mod.format_control_auth_command(cookie) == f"AUTHENTICATE {cookie.hex()}\r\n"
    with pytest.raises(ValueError):
        np_mod.format_control_auth_command(b"short")

    # Bootstrap phase parser
    bp = np_mod.parse_bootstrap_phase('250-status/bootstrap-phase=NOTICE BOOTSTRAP PROGRESS=100 TAG=done SUMMARY="Done"')
    assert bp == {"progress": 100, "tag": "done", "summary": "Done", "done": True}
    bp2 = np_mod.parse_bootstrap_phase('NOTICE BOOTSTRAP PROGRESS=45 TAG=loading_descriptors SUMMARY="Loading relay descriptors"')
    assert bp2["progress"] == 45 and bp2["done"] is False

    # Circuit status parser
    circs = np_mod.parse_circuit_status([
        "250+circuit-status=",
        "12 BUILT $AAA~g1,$BBB~g2,$CCC~g3 PURPOSE=GENERAL",
        "13 LAUNCHED $DDD~g4 PURPOSE=HS_CLIENT_INTRO",
        ".",
        "250 OK",
    ])
    assert len(circs) == 2
    assert circs[0] == {"id": "12", "status": "BUILT", "hops": ["$AAA~g1", "$BBB~g2", "$CCC~g3"], "purpose": "GENERAL"}

    # Ephemeral SOCKS credentials isolated per workspace
    u1, p1 = np_mod.make_workspace_socks_cred("Work / 1")
    u2, p2 = np_mod.make_workspace_socks_cred("Work / 1")
    assert u1 == "xeno_work1" and u2 == "xeno_work1"
    assert len(p1) == 32 and p1 != p2

    # WARP detection against local dummy TCP listener
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    wport = s.getsockname()[1]
    try:
        res = np_mod.detect_warp(probe_ports=(wport,))
        assert res["installed"] is True
        assert res["proxy_running"] is True
        assert res["port"] == wport
        assert res["proxy_url"] == f"socks5://127.0.0.1:{wport}"
    finally:
        s.close()
