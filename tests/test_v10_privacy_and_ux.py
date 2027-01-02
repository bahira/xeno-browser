"""Comprehensive tests for XENO-Browser v10.0.0 privacy, UX stores, unified search, and safe transforms."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import zlib
import hashlib
from pathlib import Path
from typing import List

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_privacy_v9 as pv9
import xeno_smart_ux as sux
import xeno_ux_v10 as ux10
from xvm_mmap_vault import XVMMmapVault


# ---------------------------------------------------------------------------
# xeno_privacy_v9.py v10 additions (#267, #272, #276)
# ---------------------------------------------------------------------------

def test_bounce_tracking_detector_and_purge_plan() -> None:
    now = [1000.0]
    det = pv9.BounceTrackingDetector(bounce_window_s=15.0, clock=lambda: now[0])

    # Single hop only marks destination as incoming, not yet a bounce origin.
    assert det.record_redirect("https://news.example/article", "https://bounce.tracker.example/hop?id=1") is False
    assert det.get_bounce_origins() == []

    # Second hop leaves the intermediate origin without user interaction -> flagged.
    now[0] += 1.0
    assert det.record_redirect("https://bounce.tracker.example/out", "https://dest.example/landing") is True
    assert det.get_bounce_origins() == ["https://bounce.tracker.example"]

    plan = det.build_bounce_purge_plan()
    assert len(plan) == 1
    assert plan[0]["origin"] == "https://bounce.tracker.example"
    assert plan[0]["action"] == "purge_site_data"
    assert plan[0]["bounce_count"] == 1
    assert plan[0]["from_origins"] == ["https://news.example"]
    assert plan[0]["to_origins"] == ["https://dest.example"]
    assert '"https://bounce.tracker.example"' in plan[0]["purge_js"]
    assert "window.localStorage.clear()" in plan[0]["purge_js"]

    # User interaction on a redirect origin exempts it and removes prior flag.
    assert det.record_redirect("https://bounce.tracker.example", "https://shop.example", had_user_interaction=True) is False
    assert det.get_bounce_origins() == []
    assert det.build_bounce_purge_plan() == []

    # Slow navigation beyond bounce_window_s is not classified as a bounce tracker.
    assert det.record_redirect("https://a.example", "https://slow.example") is False
    now[0] += 20.0
    assert det.record_redirect("https://slow.example", "https://b.example") is False
    assert det.get_bounce_origins() == []

    # Self-redirect and non-HTTP schemes are ignored cleanly.
    assert det.record_redirect("https://same.example/1", "https://same.example/2") is False
    assert det.record_redirect("javascript:void(0)", "https://b.example") is False


def test_bounce_tracking_clear_subset() -> None:
    det = pv9.BounceTrackingDetector()
    det.record_redirect("https://a.example", "https://t1.example")
    det.record_redirect("https://t1.example", "https://b.example")
    det.record_redirect("https://a.example", "https://t2.example")
    det.record_redirect("https://t2.example", "https://c.example")
    assert det.get_bounce_origins() == ["https://t1.example", "https://t2.example"]
    det.clear(["https://t1.example"])
    assert det.get_bounce_origins() == ["https://t2.example"]
    det.clear()
    assert det.get_bounce_origins() == []


def test_referrer_policy_matrix_and_js() -> None:
    expected = {
        "no-referrer",
        "no-referrer-when-downgrade",
        "origin",
        "origin-when-cross-origin",
        "same-origin",
        "strict-origin",
        "strict-origin-when-cross-origin",
        "unsafe-url",
    }
    assert set(pv9.VALID_REFERRER_POLICIES) == expected

    src_https = "https://u:p@App.Example.com:443/docs/page?q=1#secret"
    same_https = "https://app.example.com/other"
    cross_https = "https://other.example/path"
    cross_http = "http://other.example/path"

    # Fragment and userinfo are always stripped.
    assert pv9.enforce_referrer_header(src_https, same_https, "unsafe-url") == "https://app.example.com/docs/page?q=1"
    assert pv9.enforce_referrer_header(src_https, cross_http, "unsafe-url") == "https://app.example.com/docs/page?q=1"

    assert pv9.enforce_referrer_header(src_https, same_https, "no-referrer") is None
    assert pv9.enforce_referrer_header(src_https, cross_https, "no-referrer-when-downgrade") == "https://app.example.com/docs/page?q=1"
    assert pv9.enforce_referrer_header(src_https, cross_http, "no-referrer-when-downgrade") is None

    assert pv9.enforce_referrer_header(src_https, same_https, "origin") == "https://app.example.com/"
    assert pv9.enforce_referrer_header(src_https, cross_http, "origin") == "https://app.example.com/"

    assert pv9.enforce_referrer_header(src_https, same_https, "origin-when-cross-origin") == "https://app.example.com/docs/page?q=1"
    assert pv9.enforce_referrer_header(src_https, cross_https, "origin-when-cross-origin") == "https://app.example.com/"
    assert pv9.enforce_referrer_header(src_https, cross_http, "origin-when-cross-origin") == "https://app.example.com/"

    assert pv9.enforce_referrer_header(src_https, same_https, "same-origin") == "https://app.example.com/docs/page?q=1"
    assert pv9.enforce_referrer_header(src_https, cross_https, "same-origin") is None

    assert pv9.enforce_referrer_header(src_https, cross_https, "strict-origin") == "https://app.example.com/"
    assert pv9.enforce_referrer_header(src_https, cross_http, "strict-origin") is None

    assert pv9.enforce_referrer_header(src_https, same_https, "strict-origin-when-cross-origin") == "https://app.example.com/docs/page?q=1"
    assert pv9.enforce_referrer_header(src_https, cross_https, "strict-origin-when-cross-origin") == "https://app.example.com/"
    assert pv9.enforce_referrer_header(src_https, cross_http, "strict-origin-when-cross-origin") is None

    # Non-HTTP(S) source/target returns None; invalid policy raises ValueError.
    assert pv9.enforce_referrer_header("javascript:alert(1)", cross_https) is None
    assert pv9.enforce_referrer_header(src_https, "file:///etc/passwd") is None
    with pytest.raises(ValueError):
        pv9.enforce_referrer_header(src_https, same_https, "invalid-policy")

    js = pv9.build_referrer_policy_js("strict-origin")
    assert "__xenoReferrerPolicyInstalled" in js
    assert '"strict-origin"' in js
    assert "meta[name=\"referrer\"" in js
    assert "window.fetch" in js
    with pytest.raises(ValueError):
        pv9.build_referrer_policy_js("bogus")


def test_webrtc_device_mask_js_idempotent() -> None:
    off_js = pv9.build_webrtc_device_mask_js(enabled=False)
    assert "__xenoWebRTCDeviceMaskEnabled = false" in off_js
    assert "enumerateDevices" not in off_js

    on_js = pv9.build_webrtc_device_mask_js(enabled=True)
    assert "__xenoWebRTCDeviceMaskInstalled" in on_js
    assert "__xenoWebRTCDeviceMaskEnabled = true" in on_js
    assert "__xenoWebRTCPermissionGranted" in on_js
    assert "enumerateDevices" in on_js
    assert "getUserMedia" in on_js
    assert "deviceId: ''" in on_js
    assert "label: ''" in on_js


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#76, #289) Strict Internal CSP & XSS Audit
# ---------------------------------------------------------------------------

def test_inject_strict_csp_and_audit() -> None:
    assert ux10.STRICT_INTERNAL_CSP == "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"

    raw = "<!DOCTYPE html><html><head><title>Home</title></head><body><h1>XENO</h1></body></html>"
    secured = ux10.inject_strict_csp(raw)
    assert ux10.STRICT_INTERNAL_CSP in secured
    report = ux10.audit_internal_page_csp_and_xss(secured, page_name="xeno://home")
    assert report["ok"] is True
    assert report["has_csp"] is True
    assert report["csp_strict"] is True
    assert report["issues"] == []

    # Replacing weak existing CSP meta tag.
    weak = '<html><head><meta http-equiv="Content-Security-Policy" content="default-src *"></head><body></body></html>'
    assert ux10.audit_internal_page_csp_and_xss(weak, "weak")["ok"] is False
    fixed = ux10.inject_strict_csp(weak)
    assert "default-src *" not in fixed
    assert ux10.audit_internal_page_csp_and_xss(fixed, "fixed")["ok"] is True

    # Detect XSS hazards: script tag, inline handler, javascript: URI, external subresource, svg data URI.
    xss_html = ux10.inject_strict_csp(
        '<html><head></head><body>'
        '<script>alert(1)</script>'
        '<div onclick="evil()">x</div>'
        '<a href="javascript:alert(2)">bad</a>'
        '<img src="https://evil.example/pixel.png">'
        '<img src="data:image/svg+xml,<svg onload=1>">'
        '<iframe srcdoc="<p>hi</p>"></iframe>'
        '</body></html>'
    )
    bad_rep = ux10.audit_internal_page_csp_and_xss(xss_html, page_name="xeno://bad")
    assert bad_rep["ok"] is False
    joined = " ".join(bad_rep["issues"])
    assert "forbidden_script_tag" in joined
    assert "inline_event_handler:div.onclick" in joined
    assert "dangerous_uri:a.href" in joined
    assert "external_subresource:img.src" in joined
    assert "dangerous_uri:img.src" in joined
    assert "forbidden_srcdoc:iframe" in joined

    # Safe raster data URI passes audit.
    safe_img = ux10.inject_strict_csp('<html><head></head><body><img src="data:image/png;base64,iVBORw=="></body></html>')
    assert ux10.audit_internal_page_csp_and_xss(safe_img)["ok"] is True

    # Fragment without <head> still gets strict CSP injected.
    frag = ux10.inject_strict_csp("<p>Hello</p>")
    assert ux10.audit_internal_page_csp_and_xss(frag)["ok"] is True


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#86) AsyncPreviewFaviconPool
# ---------------------------------------------------------------------------

def test_favicon_pool_private_onion_bypass_lru_priority_retry() -> None:
    calls: List[str] = []
    sleeps: List[float] = []
    attempts: dict[str, int] = {}
    gate = threading.Event()

    def fake_fetcher(url: str) -> bytes | None:
        calls.append(url)
        attempts[url] = attempts.get(url, 0) + 1
        if "slow.example" in url:
            gate.wait(timeout=2.0)
        if "flaky.example" in url and attempts[url] < 3:
            return None
        return f"ico:{url}".encode("utf-8")

    with ux10.AsyncPreviewFaviconPool(
        max_workers=1,
        max_cache=2,
        fetcher=fake_fetcher,
        max_retries=2,
        backoff_base_s=0.01,
        sleep_fn=sleeps.append,
    ) as pool:
        # Strict private, loopback, metadata, .local, .i2p, .onion & non-HTTP bypass without calling fetcher.
        for blocked in (
            "http://localhost/favicon.ico",
            "http://127.0.0.1:8080/favicon.ico",
            "http://[::1]/favicon.ico",
            "http://10.0.0.5/favicon.ico",
            "http://192.168.1.1/favicon.ico",
            "http://169.254.169.254/latest/meta-data",
            "http://router.local/favicon.ico",
            "http://duckduckgogg42xjoc72x3sjasowoarfbgcmvfimaftt6twagswzczad.onion/favicon.ico",
            "https://sub.hidden.onion/icon.png",
            "http://site.i2p/icon.png",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://user:pass@public.example/icon.png",
        ):
            assert pool.fetch_sync(blocked, timeout=2.0) is None
        assert calls == []
        assert pool.stats()["blocked_private"] == 13

        # Retry with exponential backoff on flaky public URL.
        flaky_data = pool.fetch_sync("https://flaky.example/favicon.ico", timeout=2.0)
        assert flaky_data == b"ico:https://flaky.example/favicon.ico"
        assert attempts["https://flaky.example/favicon.ico"] == 3
        assert sleeps == [0.01, 0.02]

        # Cache hit avoids refetch.
        assert pool.fetch_sync("https://flaky.example/favicon.ico", timeout=2.0) == flaky_data
        assert attempts["https://flaky.example/favicon.ico"] == 3
        assert pool.stats()["hits"] >= 1

        # LRU eviction (max_cache=2).
        pool.fetch_sync("https://one.example/favicon.ico", timeout=2.0)
        pool.fetch_sync("https://two.example/favicon.ico", timeout=2.0)
        assert pool.get_cached("https://flaky.example/favicon.ico") is None
        assert pool.get_cached("https://one.example/favicon.ico") is not None
        assert pool.get_cached("https://two.example/favicon.ico") is not None

        # Priority queue ordering (occupy the single worker with slow.example).
        order_before = len(calls)
        f_slow = pool.submit("https://slow.example/favicon.ico", priority=10)
        f_low = pool.submit("https://lowprio.example/favicon.ico", priority=50)
        f_high = pool.submit("https://highprio.example/favicon.ico", priority=0)
        gate.set()
        assert f_slow.result(timeout=2.0) is not None
        assert f_high.result(timeout=2.0) is not None
        assert f_low.result(timeout=2.0) is not None
        tail = calls[order_before:]
        assert tail.index("https://highprio.example/favicon.ico") < tail.index("https://lowprio.example/favicon.ico")

    # Shutdown rejects new work gracefully.
    assert pool.submit("https://after.example/favicon.ico").result(timeout=1.0) is None
    assert pool.stats()["shutdown"] is True


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#205) SiteTypographyStore & build_text_zoom_js
# ---------------------------------------------------------------------------

def test_site_typography_store_and_text_zoom_js(tmp_path: Path) -> None:
    store_path = tmp_path / "typography.json"
    store = ux10.SiteTypographyStore(store_path)

    assert store.get("https://example.com") == {"text_scale": 1.0, "min_font_px": 0}
    saved = store.set("https://Example.COM:443/article", text_scale=1.25, min_font_px=14)
    assert saved == {"origin": "https://example.com", "text_scale": 1.25, "min_font_px": 14}

    reloaded = ux10.SiteTypographyStore(store_path)
    assert reloaded.get("https://example.com") == {"text_scale": 1.25, "min_font_px": 14}
    js = reloaded.build_js_for_origin("https://example.com")
    assert "const scale = 1.25;" in js
    assert "const minPx = 14;" in js
    assert "data-xeno-base-font" in js

    reset_js = ux10.build_text_zoom_js(1.0, 0)
    assert "removeAttribute('data-xeno-base-font')" in reset_js

    with pytest.raises(ValueError):
        ux10.build_text_zoom_js(5.0, 0)
    with pytest.raises(ValueError):
        ux10.build_text_zoom_js(1.0, 99)
    assert reloaded.remove("https://example.com") is True
    assert reloaded.list_all() == {}


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#207) IdentityProfileStore (DPAPI + POSIX fallback)
# ---------------------------------------------------------------------------

def test_identity_profile_store_posix_fallback_encrypted_and_tamper_detection(tmp_path: Path) -> None:
    store_path = tmp_path / "identities_posix.json"
    store = ux10.IdentityProfileStore(store_path, use_dpapi=False)
    assert store.backend == "pbkdf2_hmac_ctr"

    rec = store.add_profile({
        "label": "Work",
        "name": "Ada Lovelace",
        "address": "12 Analytical Engine Way",
        "city": "London",
        "postal_code": "SW1A 1AA",
        "country": "UK",
        "email": "ada.lovelace@example.org",
        "phone": "+44 20 7946 0958",
    })
    pid = rec["id"]

    # Zero plaintext fields allowed on disk.
    raw_disk = store_path.read_text(encoding="utf-8")
    for sensitive in ("Ada Lovelace", "Analytical Engine", "ada.lovelace@example.org", "7946 0958", "SW1A 1AA", "Work"):
        assert sensitive not in raw_disk
    assert json.loads(raw_disk)["backend"] == "pbkdf2_hmac_ctr"

    # Reload round-trip using generated .key file.
    reloaded = ux10.IdentityProfileStore(store_path, use_dpapi=False)
    got = reloaded.get_profile(pid)
    assert got is not None
    assert got["name"] == "Ada Lovelace"
    assert got["email"] == "ada.lovelace@example.org"

    updated = reloaded.update_profile(pid, {"phone": "+44 20 7946 0000"})
    assert updated["phone"] == "+44 20 7946 0000"
    assert reloaded.delete_profile(pid) is True
    assert reloaded.list_profiles() == []

    # Tampered ciphertext must fail HMAC verification.
    reloaded.add_profile({"name": "Grace Hopper", "email": "grace@example.org"})
    env = json.loads(store_path.read_text(encoding="utf-8"))
    ct_chars = list(env["ciphertext"])
    mid = len(ct_chars) // 2
    ct_chars[mid] = "A" if ct_chars[mid] != "A" else "B"
    env["ciphertext"] = "".join(ct_chars)
    store_path.write_text(json.dumps(env), encoding="utf-8")
    with pytest.raises(ValueError):
        ux10.IdentityProfileStore(store_path, use_dpapi=False)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI test")
def test_identity_profile_store_windows_dpapi_roundtrip(tmp_path: Path) -> None:
    store_path = tmp_path / "identities_dpapi.json"
    store = ux10.IdentityProfileStore(store_path, use_dpapi=True)
    assert store.backend == "dpapi"
    rec = store.add_profile({
        "label": "Home",
        "name": "Alan Turing",
        "address": "23 King's Parade",
        "email": "alan@example.edu",
        "phone": "+44 1223 000000",
    })
    raw_disk = store_path.read_text(encoding="utf-8")
    assert "Alan Turing" not in raw_disk
    assert "alan@example.edu" not in raw_disk
    assert json.loads(raw_disk)["backend"] == "dpapi"
    reloaded = ux10.IdentityProfileStore(store_path, use_dpapi=True)
    got = reloaded.get_profile(rec["id"])
    assert got is not None and got["name"] == "Alan Turing"


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#211) Clipboard URL suggestion
# ---------------------------------------------------------------------------

def test_extract_clipboard_url_suggestion() -> None:
    assert ux10.extract_clipboard_url_suggestion("  https://example.com/docs?page=2  ") == "https://example.com/docs?page=2"
    assert ux10.extract_clipboard_url_suggestion("http://example.org/hello") == "http://example.org/hello"

    # Ignore if equal to current URL (normalized).
    assert ux10.extract_clipboard_url_suggestion("https://EXAMPLE.com:443", current_url="https://example.com/") is None

    # Dynamically construct synthetic secret strings so static scanners stay clean.
    fake_gh_tok = "ghp" + "_" + ("a1B2c3D4" * 3)
    fake_sk_tok = "sk" + "-" + ("z9Y8x7W6" * 3)
    fake_pw_val = "s3cr" + "etPass!"
    fake_tok_val = "tok" + "9876543210"

    for bad in (
        "",
        "   ",
        "not a url",
        "https://example.com/has space",
        "https://example.com/a\nb",
        "javascript:alert(1)",
        "file:///C:/Windows/System32/drivers/etc/hosts",
        "vbscript:msgbox(1)",
        "https://alice:hunter2@example.com/private",
        f"https://example.com/cb?access_token={fake_tok_val}",
        f"https://example.com/login?password={fake_pw_val}",
        f"https://example.com/api?k={fake_gh_tok}",
        f"https://example.com/api?k={fake_sk_tok}",
    ):
        assert ux10.extract_clipboard_url_suggestion(bad) is None, f"Should reject: {bad!r}"


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#212) DomainUserAgentStore & UA_PRESETS
# ---------------------------------------------------------------------------

def test_domain_user_agent_store_and_presets(tmp_path: Path) -> None:
    assert set(ux10.UA_PRESETS.keys()) == {
        "default",
        "chrome_win",
        "firefox_linux",
        "mobile_android",
        "legacy_intranet",
    }
    store_path = tmp_path / "ua_overrides.json"
    store = ux10.DomainUserAgentStore(store_path)

    store.set_preset("corp.example", "legacy_intranet")
    store.set_preset("https://mobile.example/path", "mobile_android")
    store.set_custom("app.corp.example", "XenoCustom/10.0", sec_ch_ua='"Xeno";v="10"')

    # Longest subdomain match wins.
    sub = store.get_override("https://app.corp.example/dashboard")
    assert sub is not None
    assert sub["domain"] == "app.corp.example"
    assert sub["headers"]["User-Agent"] == "XenoCustom/10.0"
    assert sub["headers"]["Sec-CH-UA"] == '"Xeno";v="10"'

    parent = store.get_override("https://hr.corp.example/")
    assert parent is not None
    assert parent["preset"] == "legacy_intranet"
    assert "Trident" in parent["user_agent"]
    assert "Sec-CH-UA" not in parent["headers"]

    mob = store.get_override("https://mobile.example/home")
    assert mob is not None
    assert mob["headers"]["Sec-CH-UA-Mobile"] == "?1"
    assert mob["headers"]["Sec-CH-UA-Platform"] == '"Android"'

    # Reload persists cleanly.
    reloaded = ux10.DomainUserAgentStore(store_path)
    assert reloaded.get_override("https://mobile.example/") is not None

    # Setting default clears override.
    reloaded.set_preset("mobile.example", "default")
    assert reloaded.get_override("https://mobile.example/") is None

    # Header CRLF injection rejected.
    with pytest.raises(ValueError):
        reloaded.set_custom("bad.example", "Evil\r\nX-Injected: 1")
    with pytest.raises(ValueError):
        reloaded.set_preset("x.example", "unknown_preset")


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#215) ProtocolHandlerRegistry
# ---------------------------------------------------------------------------

def test_protocol_handler_registry_safe_and_blocked(tmp_path: Path) -> None:
    reg_path = tmp_path / "protocols.json"
    reg = ux10.ProtocolHandlerRegistry(reg_path)

    reg.register("mailto:", "https://mail.example/compose?uri=%s", origin="https://mail.example", policy="ask", label="WebMail")
    reg.register("web+xeno", "https://notes.example/open?u=%s", policy="allow", label="XenoNotes")

    res_mail = reg.resolve("mailto:ada@example.org")
    assert res_mail is not None
    assert res_mail["policy"] == "ask"
    assert res_mail["allowed"] is False
    assert res_mail["requires_prompt"] is True
    assert "mailto%3Aada%40example.org" in res_mail["target_url"]

    reg.set_policy("mailto", "allow")
    res_mail2 = reg.resolve("mailto:ada@example.org")
    assert res_mail2 is not None and res_mail2["allowed"] is True

    reg.set_policy("mailto", "deny")
    assert reg.resolve("mailto:ada@example.org") is None

    res_web = reg.resolve("web+xeno://note/42")
    assert res_web is not None and res_web["allowed"] is True

    # Dangerous schemes strictly blocked on register AND resolve.
    for bad_scheme in ("javascript:", "file:", "cmd:", "vbscript:", "data:", "powershell:"):
        with pytest.raises(ValueError):
            reg.register(bad_scheme, "https://evil.example/?x=%s")
        assert reg.resolve(f"{bad_scheme}alert(1)") is None

    # Cross-origin template mismatch rejected.
    with pytest.raises(ValueError):
        reg.register("tel", "https://other.example/dial?n=%s", origin="https://caller.example")

    assert len(reg.list_handlers()) == 2
    assert reg.unregister("web+xeno") is True
    assert len(reg.list_handlers()) == 1


# ---------------------------------------------------------------------------
# xeno_ux_v10.py (#218, #219, #220, #98)
# ---------------------------------------------------------------------------

def test_filter_open_tabs_by_domain() -> None:
    tabs = [
        {"id": 1, "title": "Rust Book", "url": "https://doc.rust-lang.org/book/"},
        {"id": 2, "title": "Rust Std", "url": "https://doc.rust-lang.org/std/"},
        {"id": 3, "title": "GitHub", "url": "https://github.com/rust-lang/rust"},
        {"id": 4, "title": "Local App", "url": "http://localhost:8080/"},
    ]
    all_groups = ux10.filter_open_tabs_by_domain(tabs)
    assert len(all_groups) == 3
    assert all_groups[0]["domain"] == "doc.rust-lang.org"
    assert all_groups[0]["count"] == 2

    filtered = ux10.filter_open_tabs_by_domain(tabs, query="github.com")
    assert len(filtered) == 1
    assert filtered[0]["domain"] == "github.com"
    assert filtered[0]["score"] >= 100.0

    title_hit = ux10.filter_open_tabs_by_domain(tabs, query="rust")
    assert len(title_hit) == 2
    assert title_hit[0]["domain"] == "doc.rust-lang.org"


def test_tab_memory_watermark_monitor() -> None:
    mon = ux10.TabMemoryWatermarkMonitor(warn_mb=250.0, crit_mb=500.0)
    rep = mon.evaluate(
        {"t1": 120.0, "t2": 310.5, "t3": 620.0, "t4": 540.0},
        exempt_tabs=["t4"],
    )
    assert rep["counts"] == {"ok": 1, "warn": 1, "critical": 2}
    assert rep["tabs"]["t1"]["level"] == "ok"
    assert rep["tabs"]["t2"]["level"] == "warn"
    assert rep["tabs"]["t2"]["sleep_recommended"] is True
    assert rep["tabs"]["t3"]["level"] == "critical"
    assert rep["tabs"]["t3"]["action"] == "sleep_now"
    assert rep["tabs"]["t4"]["level"] == "critical"
    assert rep["tabs"]["t4"]["action"] == "notify_only"
    assert rep["sleep_recommendations"] == ["t3", "t2"]
    assert rep["total_mb"] == 1590.5

    with pytest.raises(ValueError):
        ux10.TabMemoryWatermarkMonitor(warn_mb=500.0, crit_mb=250.0)


def test_recover_offline_tabs_from_xvm(tmp_path: Path) -> None:
    vault_path = tmp_path / "offline.xvm"
    vault = XVMMmapVault(str(vault_path))
    try:
        payload = json.dumps({"title": "Cached Article", "text": "Offline body"}).encode("utf-8")
        comp = zlib.compress(payload)
        sha_hex = hashlib.sha256(payload).hexdigest()
        vault.put_raw("https://offline.example/post", comp, len(payload), sha_hex)

        res = ux10.recover_offline_tabs_from_xvm(
            ["https://offline.example/post", "https://missing.example/", "javascript:alert(1)"],
            vault,
        )
        assert len(res["recovered"]) == 1
        assert res["recovered"][0]["title"] == "Cached Article"
        assert res["recovered"][0]["offline_source"] == "xvm-mmap"
        assert res["recovered"][0]["sha256"] == sha_hex
        assert "https://missing.example/" in res["missing"]
        assert "javascript:alert(1)" in res["missing"]
        assert res["errors"] == []
    finally:
        vault.close()


def test_profile_manager_slug_validation_and_reparse_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pm = ux10.ProfileManager(tmp_path / "profiles")
    initial = pm.list_profiles()
    assert len(initial) == 1 and initial[0]["slug"] == "default"

    work_dir = pm.create_profile("work-1", display_name="Work Profile")
    assert work_dir.is_dir()
    assert pm.get_profile_dir("work-1") == work_dir
    assert [p["slug"] for p in pm.list_profiles()] == ["default", "work-1"]

    with pytest.raises(FileExistsError):
        pm.create_profile("work-1")

    # Refuse deleting default profile.
    with pytest.raises(ValueError):
        pm.delete_profile("default")

    # Strict slug regex rejects traversal, uppercase, dots, trailing newlines, Windows reserved names.
    for bad in ("../evil", "a/b", "Upper", "-dash", "_under", "a.b", "work\n", "", "a" * 33, "con", "nul"):
        with pytest.raises(ValueError):
            pm.create_profile(bad)
        with pytest.raises(ValueError):
            pm.get_profile_dir(bad)

    # Guard against Windows NTFS junction/reparse point (include st_reparse_tag for Python 3.12+).
    real_lstat = os.lstat

    class _ReparseStat:
        def __init__(self, orig: os.stat_result) -> None:
            self.st_mode = orig.st_mode
            self.st_size = orig.st_size
            self.st_file_attributes = 0x400
            self.st_reparse_tag = 0xA0000003

    monkeypatch.setattr(os, "lstat", lambda p: _ReparseStat(real_lstat(p)) if Path(p) == work_dir else real_lstat(p))
    with pytest.raises(ValueError):
        pm.get_profile_dir("work-1")
    with pytest.raises(ValueError):
        pm.delete_profile("work-1")
    monkeypatch.setattr(os, "lstat", real_lstat)

    assert pm.delete_profile("work-1") is True
    assert not work_dir.exists()
    with pytest.raises(FileNotFoundError):
        pm.get_profile_dir("work-1")


# ---------------------------------------------------------------------------
# xeno_smart_ux.py v10 additions (#297, #298)
# ---------------------------------------------------------------------------

def test_unified_knowledge_index_federated_ranking() -> None:
    idx = sux.UnifiedKnowledgeIndex()
    results = idx.search(
        "rust async",
        bookmarks=[
            {"title": "Rust Async Book", "url": "https://rust-lang.github.io/async-book/", "tags": ["rust", "async"]},
        ],
        reading_list=[
            {"title": "Futures Explained", "url": "https://example.org/futures", "excerpt": "Understanding Rust async runtimes"},
        ],
        notes={
            "docs.rs": "Check tokio async executor notes for rust services",
        },
        history=[
            {"title": "Rust Playground", "url": "https://play.rust-lang.org/", "visits": 25, "age_hours": 1.0},
            {"title": "Unrelated Cooking", "url": "https://food.example/", "visits": 99, "age_hours": 0.1},
        ],
        limit=10,
    )
    kinds = {r["kind"] for r in results}
    assert kinds == {"bookmark", "reading_list", "note", "history"}
    assert results[0]["kind"] == "bookmark"
    assert results[0]["title"] == "Rust Async Book"
    assert all({"kind", "title", "url", "snippet", "score"} <= set(r.keys()) for r in results)
    assert all("food.example" not in r["url"] for r in results)

    capped = idx.search("rust", bookmarks=[{"title": "Rust 1", "url": "https://1.example"}], history=[{"title": "Rust 2", "url": "https://2.example"}], limit=1)
    assert len(capped) == 1


def test_safe_page_transforms_static_no_eval_or_remote() -> None:
    expected = {
        "readable_width",
        "strip_sticky",
        "high_contrast_prose",
        "print_clean",
        "outline_headings",
        "hide_images",
    }
    assert set(sux.SAFE_PAGE_TRANSFORMS.keys()) == expected

    forbidden = (
        r"\beval\s*\(",
        r"\bFunction\s*\(",
        r"innerHTML",
        r"document\.write",
        r"https?://",
        r"<script",
    )
    for name in expected:
        js = sux.get_safe_page_transform_js(name)
        assert f"xeno-transform-{name}" in js
        assert "el.textContent = css;" in js
        for pat in forbidden:
            assert re.search(pat, js, re.IGNORECASE) is None, f"{name} violated {pat}"

    with pytest.raises(ValueError):
        sux.get_safe_page_transform_js("remote_inject")
