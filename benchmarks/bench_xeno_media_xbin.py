#!/usr/bin/env python3
"""Honest XBIN (generic byte-stream lane) benchmark vs zlib on real repo payloads.

Measures, for each sample: compression ratio (XBIN vs zlib level 6) and median
pack/unpack latency. Numbers are reported, never asserted: run it on your own
machine before quoting them.
"""

import os
import statistics
import sys
import time
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xeno_media  # noqa: E402

SAMPLES = [
    "index.html",
    "README.md",
    "xeno_browser.py",
    os.path.join("kernels", "xeno_media.dll"),
    os.path.join("assets", "xeno_jingle.wav"),
]
REPEAT = 7


def median_ms(fn, arg):
    times = []
    for _ in range(REPEAT):
        t0 = time.perf_counter()
        fn(arg)
        times.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(times)


def main():
    if not xeno_media.is_native_available():
        print("xeno_media native library not built; aborting")
        return 1
    print(f"{'sample':32} {'raw KiB':>9} {'XBIN KiB':>9} {'zlib KiB':>9} {'XBIN/zlib':>10} "
          f"{'pack ms':>8} {'unpack ms':>10} {'zdef ms':>8} {'zinf ms':>8}")
    for rel in SAMPLES:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as fh:
            raw = fh.read()
        blob = xeno_media.pack_bytes(raw)
        assert xeno_media.unpack_bytes(blob) == raw  # bit-exact or the row is meaningless
        z = zlib.compress(raw, 6)
        pack_ms = median_ms(xeno_media.pack_bytes, raw)
        unpack_ms = median_ms(xeno_media.unpack_bytes, blob)
        zdef_ms = median_ms(lambda b: zlib.compress(b, 6), raw)
        zinf_ms = median_ms(zlib.decompress, z)
        print(f"{rel:32} {len(raw) / 1024:9.1f} {len(blob) / 1024:9.1f} {len(z) / 1024:9.1f} "
              f"{len(blob) / len(z):10.2f} {pack_ms:8.2f} {unpack_ms:10.2f} {zdef_ms:8.2f} {zinf_ms:8.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
