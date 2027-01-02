"""Chaos & fault-injection tests for v8.1 security, persistence & UX modules."""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_security_audit as sec
import xeno_smart_ux as ux


def test_versioned_store_both_primary_and_bak_corrupt(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{{{not json", encoding="utf-8")
    (tmp_path / "broken.json.bak").write_text("also broken!!!", encoding="utf-8")
    store = ux.VersionedJsonStore(str(path), schema_version=3, default_factory=lambda: {"clean": True})
    data = store.load()
    assert store.recovered_from_backup is False
    assert data == {"clean": True, "schema_version": 3}


def test_malformed_html_and_oversized_payloads():
    huge_html = "<title>Big</title>" + ("<div><span>unclosed" * 10000) + '<script type="application/ld+json">{broken</script>'
    out = ux.extract_structured_page(huge_html, base_url="https://example.com")
    assert out["title"] == "Big"
    assert out["json_ld"] == []

    huge_clip = ("a" * (sec.MAX_CLIPBOARD_LEN + 500)) + "\u202e"
    clip = sec.sanitize_clipboard_text(huge_clip)
    assert clip["truncated"] is True
    assert len(clip["sanitized"]) <= sec.MAX_CLIPBOARD_LEN


def test_hostile_event_bus_subscribers_isolated():
    bus = ux.EventBus()
    results: list[int] = []
    for i in range(10):
        if i % 2 == 0:
            def _boom(_p: object, idx: int = i) -> None:
                raise ValueError(f"hostile-{idx}")
            bus.subscribe("stress", _boom)
        else:
            def _ok(_p: object, idx: int = i) -> None:
                results.append(idx)
            bus.subscribe("stress", _ok)
    assert bus.emit("stress", None) == 5
    assert results == [1, 3, 5, 7, 9]
    assert len(bus.last_errors) == 5


def test_redaction_stress_no_redos():
    blob = ("ghp_" + "A" * 40 + " ") * 2000 + ("Bearer " + "x" * 100 + "\n") * 500
    redacted, count = sec.redact_secrets(blob)
    assert count == 2500
    assert "ghp_" not in redacted


def test_firewall_obfuscated_bypass_attempts():
    bypasses = (
        "jav\tascript:alert(1)",
        "java\nscript:alert(1)",
        "java\x00script:alert(1)",
        "  JaVaScRiPt:alert(1)",
        "vb\tscript:msgbox(1)",
        "data:\ttext/html,<script>alert(1)</script>",
        "https://paypal.com@evil.example/signin",
        "https://a:b@127.0.0.1/",
        "x" * (sec.MAX_URL_LEN + 10),
        "",
    )
    for bad in bypasses:
        ok, reason = sec.check_navigation_firewall(bad)
        assert ok is False, f"Bypass not blocked: {bad!r} -> {(ok, reason)}"


def test_calc_fuzz_adversarial_inputs():
    for bad in (
        "(" * 100 + "1" + ")" * 100,
        "9 ^ 999999",
        "1e308 * 1e308",
        "10 % 0",
        "1 / (2 - 2)",
        "0x" + "f" * 200 + " to dec",
        "1 + 2" * 200,
    ):
        assert ux.eval_omnibox_instant(bad) is None, bad


def test_perf_telemetry_ignores_non_finite():
    tel = ux.PerfTelemetry(capacity=4)
    tel.record("m", float("nan"))
    tel.record("m", float("inf"))
    tel.record("m", float("-inf"))
    assert tel.stats("m")["count"] == 0
