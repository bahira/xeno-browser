#!/usr/bin/env python3
"""Honest P0 benchmark: native xl_dom (parse + canonical dump) vs Python stdlib html.parser.

The Python baseline only tokenizes and counts tags (no tree, no dump), so it does
LESS work than the native path: read its speed as an upper bound for Python, not
as an apples-to-apples engine comparison. Numbers are reported, never asserted.

Run: python benchmarks/bench_xl_dom.py
"""

import ctypes
import os
import statistics
import sys
import time
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_WIN_SAFE_DLL_MODE = 0x00001100
REPEAT = 9


def _load():
    kdir = os.path.join(ROOT, "kernels")
    for name in ("xl_dom.dll", "libxl_dom.so", "libxl_dom.dylib"):
        p = os.path.join(kdir, name)
        if not os.path.isfile(p):
            continue
        lib = ctypes.CDLL(p, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(p)
        lib.xl_dom_dump.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
        lib.xl_dom_dump.restype = ctypes.c_size_t
        lib.xl_dom_node_count.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        lib.xl_dom_node_count.restype = ctypes.c_size_t
        return lib
    return None


def median_ms(fn, *args):
    ts = []
    for _ in range(REPEAT):
        t0 = time.perf_counter()
        fn(*args)
        ts.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(ts)


class _CountParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = 0
        self.text = 0

    def handle_starttag(self, tag, attrs):
        self.tags += 1

    def handle_data(self, data):
        self.text += len(data)


def py_baseline(raw: bytes) -> None:
    p = _CountParser()
    p.feed(raw.decode("utf-8", errors="replace"))
    p.close()


def main() -> int:
    lib = _load()
    if lib is None:
        print("xl_dom native library not built; aborting")
        return 1
    big = (b"<div class=\"blk\"><p>Hello <b>world</b> &amp; friends</p><br></div>" * 16000)
    samples = [("index.html", open(os.path.join(ROOT, "index.html"), "rb").read()),
               ("README.md", open(os.path.join(ROOT, "README.md"), "rb").read()),
               ("synthetic 1.1 MiB HTML", big)]
    print(f"{'sample':24} {'KiB':>8} {'nodes':>7} {'dom MB/s':>9} {'py-tok MB/s':>12} {'speedup':>8}")
    for name, raw in samples:
        cap = len(raw) * 4 + 65536
        out = ctypes.create_string_buffer(cap)
        nodes = int(lib.xl_dom_node_count(raw, len(raw)))
        if nodes == 0 and raw:
            print(f"{name:24} {len(raw) / 1024:8.1f} {nodes:7d}  PARSE FAILED (node cap or error) - no speed reported")
            continue
        dump_ms = median_ms(lambda b: lib.xl_dom_dump(b, len(b), out, cap), raw)
        py_ms = median_ms(py_baseline, raw)
        mib = len(raw) / (1024.0 * 1024.0)
        print(f"{name:24} {len(raw) / 1024:8.1f} {nodes:7d} {mib / (dump_ms / 1000):9.1f} "
              f"{mib / (py_ms / 1000):12.1f} {py_ms / dump_ms:8.1f}x")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
