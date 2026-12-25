import ctypes
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest

_WIN_SAFE_DLL_MODE = 0x00001100


def _load():
    kdir = os.path.join(ROOT, "kernels")
    for name in ("xl_paint.dll", "libxl_paint.so", "libxl_paint.dylib"):
        p = os.path.join(kdir, name)
        if not os.path.isfile(p):
            continue
        lib = ctypes.CDLL(p, winmode=_WIN_SAFE_DLL_MODE) if sys.platform == "win32" else ctypes.CDLL(p)
        lib.xl_paint_boxes.argtypes = [
            ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_size_t,
        ]
        lib.xl_paint_boxes.restype = ctypes.c_int
        return lib
    return None


LIB = _load()

pytestmark = pytest.mark.skipif(LIB is None, reason="Native xl_paint library not built")


def paint(w, h, boxes):
    fb = bytearray(w * h * 4)
    xs = (ctypes.c_float * max(1, len(boxes)))(*[b[0] for b in boxes])
    ys = (ctypes.c_float * max(1, len(boxes)))(*[b[1] for b in boxes])
    ws = (ctypes.c_float * max(1, len(boxes)))(*[b[2] for b in boxes])
    hs = (ctypes.c_float * max(1, len(boxes)))(*[b[3] for b in boxes])
    cs = (ctypes.c_uint32 * max(1, len(boxes)))(*[b[4] for b in boxes])
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)
    n = int(LIB.xl_paint_boxes(fbuf, w, h, xs, ys, ws, hs, cs, len(boxes)))
    return fb, n


def _px(fb, w, x, y):
    i = (y * w + x) * 4
    return tuple(fb[i:i + 4])


def test_opaque_fill_and_alpha_blend():
    fb, n = paint(2, 2, [(0, 0, 2, 2, 0xFF112233)])
    assert n == 1
    assert _px(fb, 2, 0, 0) == (0x11, 0x22, 0x33, 255)
    assert _px(fb, 2, 1, 1) == (0x11, 0x22, 0x33, 255)

    fb, _ = paint(1, 1, [(0, 0, 1, 1, 0x80FFFFFF)])
    assert _px(fb, 1, 0, 0)[:3] == (128, 128, 128)


def test_clipping_negative_and_oversized():
    fb, n = paint(4, 4, [(-5, -5, 10, 10, 0xFF0000FF)])
    assert n == 1
    assert _px(fb, 4, 0, 0) == (0, 0, 255, 255)
    assert _px(fb, 4, 3, 3) == (0, 0, 255, 255)

    fb, n = paint(4, 4, [(10, 10, 5, 5, 0xFFFFFFFF)])
    assert n == 0  # fully outside -> skipped


def test_invalid_geometry_rejected():
    for bad in [(math.nan, 0, 10, 10), (0, math.inf, 10, 10), (0, 0, -3, 10), (0, 0, 10, 0)]:
        fb, n = paint(8, 8, [(*bad, 0xFFFFFFFF)])
        assert n == 0, bad


def test_zero_alpha_and_zero_framebuffer():
    fb, n = paint(4, 4, [(0, 0, 4, 4, 0x00FFFFFF)])
    assert n == 0 and fb == bytearray(len(fb))
    fb, n = paint(0, 4, [(0, 0, 4, 4, 0xFFFFFFFF)])
    assert n == 0


def test_oversized_framebuffer_rejected():
    fb = bytearray(16)
    xs = (ctypes.c_float * 1)(0)
    ys = (ctypes.c_float * 1)(0)
    ws = (ctypes.c_float * 1)(1)
    hs = (ctypes.c_float * 1)(1)
    cs = (ctypes.c_uint32 * 1)(0xFFFFFFFF)
    fbuf = (ctypes.c_char * len(fb)).from_buffer(fb)
    assert LIB.xl_paint_boxes(fbuf, 16385, 1, xs, ys, ws, hs, cs, 1) == 0
