"""Deterministic adversarial fuzzing for the XL-Engine C99 kernels.

Seeded PRNG + structured garbage: no crash, output invariants held. A crash here
fails pytest loudly, which is the point (the C code runs in-process via ctypes).
"""

import ctypes
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest

_WIN_SAFE_DLL_MODE = 0x00001100
_ALPHABET = b'<>&/"\'= abcdivp!#;-x0\\\x00\xff\t\n'


def _load(name):
    kdir = os.path.join(ROOT, "kernels")
    for cand in (f"{name}.dll", f"lib{name}.so", f"lib{name}.dylib"):
        p = os.path.join(kdir, cand)
        if os.path.isfile(p):
            return ctypes.CDLL(p, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(p)
    return None


DOM = _load("xl_dom")
PAINT = _load("xl_paint")
if DOM is not None:
    DOM.xl_dom_dump.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    DOM.xl_dom_dump.restype = ctypes.c_size_t
    DOM.xl_dom_node_count.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    DOM.xl_dom_node_count.restype = ctypes.c_size_t
if PAINT is not None:
    PAINT.xl_paint_boxes.argtypes = [
        ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
    ]
    PAINT.xl_paint_boxes.restype = ctypes.c_int


def _random_inputs():
    rng = random.Random(0x5EED_2026)
    cases = []
    base = (b"<html><head><title>t</title></head><body><div class=\"a b\" id='x'>"
            b"<p>Hello &amp; <b>world</b>&copy;</p><table><tr><td>c</td></tr></table>"
            b"<script>if (a<b) {}</script><img src=x.png><!-- c --></body></html>")
    for cut in range(0, len(base) + 1, 3):
        cases.append(base[:cut])
    for _ in range(40):
        n = rng.randrange(0, 4096)
        cases.append(bytes(rng.choice(_ALPHABET) for _ in range(n)))
    cases += [
        b"<" * 10000,
        b"&" * 10000,
        b"<a " * 1000,
        b"<div>" * 1000,
        b"<a b='",
        b"<!--",
        b"</",
        b"\x00\x00\x00",
        b"<p>\xff\xfe\x00 text</p>",
        b"<table><tr><td>" + b"x" * 5000,
        b"<p " + b"a=1 " * 2000 + b">t</p>",
        b"&" + b"a" * 40 + b";",
        b"&#" + b"9" * 20 + b";",
        b"<script>" + b"<" * 500,
    ]
    return cases


@pytest.mark.skipif(DOM is None, reason="Native xl_dom library not built")
def test_dom_never_crashes_and_dump_is_self_consistent():
    for raw in _random_inputs():
        cap = len(raw) * 4 + 65536
        out = ctypes.create_string_buffer(cap)
        n = int(DOM.xl_dom_dump(raw, len(raw), out, cap))
        nodes = int(DOM.xl_dom_node_count(raw, len(raw)))
        if n == 0 and nodes > 0:
            # all-or-nothing: a bigger buffer must succeed (indentation is O(depth) per line)
            cap = len(raw) * 512 + 65536
            out = ctypes.create_string_buffer(cap)
            n = int(DOM.xl_dom_dump(raw, len(raw), out, cap))
            assert n > 0, raw[:80]
        # The dump is byte-transparent: invalid UTF-8 in => invalid UTF-8 out (documented).
        text = out.raw[:n].decode("utf-8", errors="replace")
        lines = text.split("\n")[:-1]  # dump ends with '\n' when non-empty
        opens = sum(1 for ln in lines if ln.lstrip().startswith("<") and not ln.lstrip().startswith("</"))
        assert opens == nodes, (raw[:80], opens, nodes)
        prev_depth = -1
        for ln in lines:
            indent = len(ln) - len(ln.lstrip(" "))
            assert indent % 2 == 0
            depth = indent // 2
            assert depth <= prev_depth + 1  # no level jumps
            prev_depth = depth


@pytest.mark.skipif(DOM is None, reason="Native xl_dom library not built")
def test_dom_valid_utf8_in_means_valid_utf8_out():
    rng = random.Random(7)
    for _ in range(40):
        raw = bytes(rng.choice(b'<>&/"\'= abcdivp!#;-x0\t\n') for _ in range(rng.randrange(0, 2048)))
        cap = len(raw) * 4 + 65536
        out = ctypes.create_string_buffer(cap)
        n = int(DOM.xl_dom_dump(raw, len(raw), out, cap))
        out.raw[:n].decode("utf-8", errors="strict")


@pytest.mark.skipif(DOM is None, reason="Native xl_dom library not built")
def test_dom_small_output_buffer_is_rejected_not_truncated():
    raw = b"<div><p>hello</p></div>"
    full = ctypes.create_string_buffer(4096)
    n = int(DOM.xl_dom_dump(raw, len(raw), full, 4096))
    assert n > 0
    for cap in range(0, n):
        small = ctypes.create_string_buffer(max(1, cap))
        assert int(DOM.xl_dom_dump(raw, len(raw), small, cap)) == 0


@pytest.mark.skipif(PAINT is None, reason="Native xl_paint library not built")
def test_paint_never_crashes_on_hostile_geometry():
    rng = random.Random(0xC0FFEE)
    hostile = [0.0, -0.0, 1.0, -1.0, 1e30, -1e30, float("inf"), float("-inf"), float("nan"), 16384.0, -16384.0]
    for _ in range(80):
        w = rng.randrange(0, 40)
        h = rng.randrange(0, 40)
        fb = bytearray(max(1, w * h * 4))
        fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)
        k = rng.randrange(0, 8)
        xs = (ctypes.c_float * max(1, k))(*[rng.choice(hostile) for _ in range(k)])
        ys = (ctypes.c_float * max(1, k))(*[rng.choice(hostile) for _ in range(k)])
        ws = (ctypes.c_float * max(1, k))(*[rng.choice(hostile) for _ in range(k)])
        hs = (ctypes.c_float * max(1, k))(*[rng.choice(hostile) for _ in range(k)])
        cs = (ctypes.c_uint32 * max(1, k))(*[rng.getrandbits(32) for _ in range(k)])
        painted = int(PAINT.xl_paint_boxes(fbuf, w, h, xs, ys, ws, hs, cs, k))
        assert 0 <= painted <= k
        assert len(fb) == max(1, w * h * 4)
