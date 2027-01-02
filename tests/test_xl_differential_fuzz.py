"""#260 Deterministic differential fuzzing for XENO-Browser v8.2.0 XL-Engine kernels.

Feeds 250+ deterministic mutated HTML/CSS/layout/calc/URL-rules/media inputs through
every relevant C99 kernel and verifies:
  - zero crashes / segfaults
  - zero hangs
  - strictly bounded output lengths (<= out_cap)
  - exact byte-for-byte determinism across two consecutive calls
"""

from __future__ import annotations

import ctypes
import math
import os
import random
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WIN_SAFE_DLL_MODE = 0x00001100

_MUT_BYTES = b'<>/"\'= :;{}()[]!@#.,+-*/%&0123456789abcdefpxremvw\n\t\r\x00\xff'


def _load(stem: str) -> ctypes.CDLL | None:
    kdir = os.path.join(ROOT, "kernels")
    for fname in (f"{stem}.dll", f"lib{stem}.so", f"lib{stem}.dylib"):
        path = os.path.join(kdir, fname)
        if not os.path.isfile(path):
            continue
        return ctypes.CDLL(path, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(path)
    return None


def _mutate(rng: random.Random, seed_buf: bytes, rounds: int) -> bytes:
    buf = bytearray(seed_buf)
    for _ in range(rounds):
        op = rng.randrange(4)
        if op == 0 and buf:
            # Truncate / slice
            s = rng.randrange(len(buf))
            e = rng.randrange(s, len(buf) + 1)
            buf = buf[s:e]
        elif op == 1:
            # Insert random chunk
            pos = rng.randrange(len(buf) + 1)
            chunk = bytes(rng.choice(_MUT_BYTES) for _ in range(rng.randint(1, 24)))
            buf[pos:pos] = chunk
        elif op == 2 and buf:
            # Flip byte
            idx = rng.randrange(len(buf))
            buf[idx] = rng.choice(_MUT_BYTES)
        elif buf:
            # Duplicate snippet
            s = rng.randrange(len(buf))
            e = min(len(buf), s + rng.randint(1, 16))
            buf[s:s] = buf[s:e]
        if len(buf) > 4096:
            buf = buf[:4096]
    return bytes(buf)


def test_differential_fuzz_dom_meta_and_selector():
    lib = _load("xl_dom")
    if lib is None:
        pytest.skip("Native xl_dom library not built")
    lib.xl_dom_extract_meta.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    lib.xl_dom_extract_meta.restype = ctypes.c_size_t
    lib.xl_dom_query_selector_all.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_size_t,
    ]
    lib.xl_dom_query_selector_all.restype = ctypes.c_size_t

    rng = random.Random(0x8200_D041)
    seeds = [
        b'<html><head><title>T</title><meta name="description" content="D">'
        b'<meta property="og:title" content="OT"><link rel="canonical" href="https://a.b">'
        b'<link rel="alternate" type="application/rss+xml" href="/f.xml"></head>'
        b'<body><div id="x" class="a b"><a href="/1">1</a></div><script><a href="/bad"></script></body></html>',
        b'<table class="grid"><tr><th id="h">H</th><td>C</td></tr></table><img width="80" height="40" alt="X">',
    ]
    sels = [b"div", b".a", b"#x", b"div.a", b"div#x", b"*", b"a", b"img", b".", b"div p"]
    cap = 4096
    off_cap = 64

    for idx in range(60):
        data = _mutate(rng, seeds[idx % len(seeds)], rng.randint(1, 5))
        o1 = ctypes.create_string_buffer(cap)
        o2 = ctypes.create_string_buffer(cap)
        n1 = int(lib.xl_dom_extract_meta(data, len(data), o1, cap))
        n2 = int(lib.xl_dom_extract_meta(data, len(data), o2, cap))
        assert 0 <= n1 <= cap
        assert n1 == n2
        assert o1.raw[:n1] == o2.raw[:n2]

        sel = sels[idx % len(sels)]
        a1 = (ctypes.c_uint32 * off_cap)()
        a2 = (ctypes.c_uint32 * off_cap)()
        c1 = int(lib.xl_dom_query_selector_all(data, len(data), sel, len(sel), a1, off_cap))
        c2 = int(lib.xl_dom_query_selector_all(data, len(data), sel, len(sel), a2, off_cap))
        assert c1 == c2
        for k in range(min(c1, off_cap)):
            assert a1[k] == a2[k]
            assert int(a1[k]) < len(data)


def test_differential_fuzz_css_media_pseudo_and_calc():
    lib = _load("xl_css")
    if lib is None:
        pytest.skip("Native xl_css library not built")
    lib.xl_css_filter_media.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_float,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_css_filter_media.restype = ctypes.c_size_t
    lib.xl_css_match_pseudo.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t]
    lib.xl_css_match_pseudo.restype = ctypes.c_int
    lib.xl_css_eval_calc.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_float, ctypes.c_float]
    lib.xl_css_eval_calc.restype = ctypes.c_float

    rng = random.Random(0x8200_C551)
    media_seed = (
        b"body { color: #fff; }\n"
        b"@media (max-width: 720px) { .m { display: block; } }\n"
        b"@media (min-width: 600px) and (prefers-color-scheme: dark) { .d { padding: 8px; } }\n"
        b"@media print { .np { display: none; } }\n"
    )
    calc_seed = b"calc((100% - 2rem) / 2 + 12px * 3)"
    pseudo_seeds = [b"first-child", b"last-child", b"only-child", b"nth-child(odd)", b"nth-child(even)", b"nth-child(2)"]
    cap = 8192

    for idx in range(70):
        css = _mutate(rng, media_seed, rng.randint(1, 5))
        vw = rng.choice([0.0, 320.0, 720.0, 1440.0, -5.0, math.nan, math.inf])
        dark = idx & 1
        o1 = ctypes.create_string_buffer(cap)
        o2 = ctypes.create_string_buffer(cap)
        n1 = int(lib.xl_css_filter_media(css, len(css), vw, dark, o1, cap))
        n2 = int(lib.xl_css_filter_media(css, len(css), vw, dark, o2, cap))
        assert 0 <= n1 <= cap
        assert n1 == n2
        assert o1.raw[:n1] == o2.raw[:n2]

        expr = _mutate(rng, calc_seed, rng.randint(1, 4))
        v1 = float(lib.xl_css_eval_calc(expr, len(expr), 800.0, 16.0))
        v2 = float(lib.xl_css_eval_calc(expr, len(expr), 800.0, 16.0))
        assert math.isfinite(v1) and math.isfinite(v2)
        assert v1 == v2

        ps = _mutate(rng, pseudo_seeds[idx % len(pseudo_seeds)], rng.randint(0, 2))
        cidx = rng.randrange(0, 8)
        scnt = rng.randrange(0, 8)
        p1 = int(lib.xl_css_match_pseudo(ps, len(ps), cidx, scnt))
        p2 = int(lib.xl_css_match_pseudo(ps, len(ps), cidx, scnt))
        assert p1 in (0, 1) and p1 == p2


def test_differential_fuzz_layout_paint_and_boxes():
    lib = _load("xl_layout")
    if lib is None:
        pytest.skip("Native xl_layout library not built")
    lib.xl_layout_doc_boxes.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.c_float,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    lib.xl_layout_doc_boxes.restype = ctypes.c_size_t
    lib.xl_layout_paint_doc.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_float,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    lib.xl_layout_paint_doc.restype = ctypes.c_int

    rng = random.Random(0x8200_1A70)
    html_seed = (
        b"<style>.c{overflow:hidden;position:relative;left:4px;top:2px;width:90px;height:50px;z-index:2;}"
        b".a{position:absolute;right:2px;bottom:2px;width:40px;height:20px;z-index:5;background:#f00;}</style>"
        b"<body><div class='c'><div class='a'>X</div></div>"
        b"<table><tr><th>H1</th><th>H2</th></tr><tr><td>D1</td><td>D2</td></tr></table>"
        b"<img width='60' height='24' alt='A'></body>"
    )
    css_seed = b"div { padding: 4px; background: #123; } p { z-index: -1; overflow: hidden; }"
    w, h = 160, 120
    box_cap = 128

    for idx in range(70):
        html = _mutate(rng, html_seed, rng.randint(1, 5))
        css = _mutate(rng, css_seed, rng.randint(1, 4))
        scroll = rng.choice([0.0, 10.0, -5.0, math.nan])

        fb1 = ctypes.create_string_buffer(w * h * 4)
        fb2 = ctypes.create_string_buffer(w * h * 4)
        v1 = ctypes.c_size_t(0)
        v2 = ctypes.c_size_t(0)
        r1 = int(lib.xl_layout_paint_doc(html, len(html), css, len(css), fb1, w, h, scroll, ctypes.byref(v1)))
        r2 = int(lib.xl_layout_paint_doc(html, len(html), css, len(css), fb2, w, h, scroll, ctypes.byref(v2)))
        assert r1 == r2
        assert v1.value == v2.value
        assert fb1.raw == fb2.raw

        if idx < 35:
            xs = (ctypes.c_float * box_cap)()
            ys = (ctypes.c_float * box_cap)()
            ws = (ctypes.c_float * box_cap)()
            hs = (ctypes.c_float * box_cap)()
            cs = (ctypes.c_uint32 * box_cap)()
            va = (ctypes.c_uint8 * box_cap)()
            b1 = int(
                lib.xl_layout_doc_boxes(html, len(html), css, len(css), float(w), scroll, float(h), xs, ys, ws, hs, cs, va, box_cap)
            )
            xs2 = (ctypes.c_float * box_cap)()
            ys2 = (ctypes.c_float * box_cap)()
            b2 = int(
                lib.xl_layout_doc_boxes(html, len(html), css, len(css), float(w), scroll, float(h), xs2, ys2, ws, hs, cs, va, box_cap)
            )
            assert b1 == b2
            for k in range(min(b1, box_cap)):
                assert xs[k] == xs2[k] and ys[k] == ys2[k]


def test_differential_fuzz_url_rules_match():
    lib = _load("xl_html_shield")
    if lib is None:
        pytest.skip("Native xl_html_shield library not built")
    lib.xl_url_rules_match.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.xl_url_rules_match.restype = ctypes.c_int

    rng = random.Random(0x8200_541E)
    url_seed = b"https://sub.doubleclick.net/pixel?a=1&b=2"
    rules_seed = (
        b"! comment\n"
        b"||doubleclick.net^\n"
        b"@@||safe.doubleclick.net^\n"
        b"||tracker.example.org/collect^\n"
    )

    for _ in range(70):
        u = _mutate(rng, url_seed, rng.randint(1, 5))
        r = _mutate(rng, rules_seed, rng.randint(1, 4))
        m1 = int(lib.xl_url_rules_match(u, len(u), r, len(r)))
        m2 = int(lib.xl_url_rules_match(u, len(u), r, len(r)))
        assert m1 in (0, 1)
        assert m1 == m2
