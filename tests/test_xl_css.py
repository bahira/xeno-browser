import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_css_lib():
    ext = ".dll" if sys.platform == "win32" else (".dylib" if sys.platform == "darwin" else ".so")
    prefix = "" if sys.platform == "win32" else "lib"
    path = os.path.join(ROOT, "kernels", f"{prefix}xl_css{ext}")
    lib = ctypes.CDLL(path)
    lib.xl_css_rule_count.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.xl_css_rule_count.restype = ctypes.c_size_t
    lib.xl_css_parse_rules.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    lib.xl_css_parse_rules.restype = ctypes.c_size_t
    lib.xl_css_match_style.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_size_t,
    ]
    lib.xl_css_match_style.restype = ctypes.c_size_t
    return lib


def test_xl_css_parse_comments_atrules_and_specificity():
    lib = _load_css_lib()
    css = b"""
    /* header comment */
    @import url("https://example.com/a.css");
    @media (min-width: 600px) { .ignored { color: red; } }
    h1, #hero.card { color: #f2c97d; font-family: "Segoe UI", sans-serif; }
    .btn { background: rgb(10, 20, 30); padding: 4px !important; }
    """
    assert lib.xl_css_rule_count(css, len(css)) == 3
    out = ctypes.create_string_buffer(4096)
    n = lib.xl_css_parse_rules(css, len(css), out, len(out))
    assert n > 0
    txt = out.raw[:n].decode("utf-8")
    assert "h1 [spec=0,0,1]" in txt
    assert "#hero.card [spec=1,1,0]" in txt
    assert "padding: 4px !important;" in txt
    assert ".ignored" not in txt


def test_xl_css_cascade_specificity_and_important():
    lib = _load_css_lib()
    css = b"""
    p { color: gray; margin: 4px !important; font-size: 14px; }
    .lead { color: cyan; margin: 12px; }
    #intro { color: gold; }
    p.lead { color: emerald; font-size: 18px; }
    """
    out = ctypes.create_string_buffer(4096)
    n = lib.xl_css_match_style(
        css, len(css),
        b"p", 1,
        b"intro", 5,
        b"lead extra", 10,
        out, len(out),
    )
    assert n > 0
    lines = dict(line.split(": ", 1) for line in out.raw[:n].decode("utf-8").strip().splitlines())
    assert lines["color"] == "gold"      # #intro (1,0,0) beats p.lead (0,1,1)
    assert lines["margin"] == "4px"      # !important on p beats .lead
    assert lines["font-size"] == "18px"  # p.lead beats p


def test_xl_css_bounds_and_malformed_inputs():
    lib = _load_css_lib()
    out = ctypes.create_string_buffer(16)
    assert lib.xl_css_rule_count(None, 0) == 0
    assert lib.xl_css_parse_rules(b"a{color:red}", 12, None, 16) == 0
    assert lib.xl_css_parse_rules(b"a{color:red}", 12, out, 4) == 0  # overflow -> 0

    for bad in [b"/* unterminated comment", b"}}}{{{", b"div { color:", b"@media { {{{", b".a { x: \"a;b\"; }"]:
        assert lib.xl_css_rule_count(bad, len(bad)) >= 0
        big = ctypes.create_string_buffer(1024)
        lib.xl_css_parse_rules(bad, len(bad), big, len(big))
