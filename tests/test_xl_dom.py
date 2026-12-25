import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest

_WIN_SAFE_DLL_MODE = 0x00001100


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


LIB = _load()

pytestmark = pytest.mark.skipif(LIB is None, reason="Native xl_dom library not built")


def dump(html: str) -> str:
    raw = html.encode("utf-8")
    cap = len(raw) * 4 + 65536
    out = ctypes.create_string_buffer(cap)
    n = int(LIB.xl_dom_dump(raw, len(raw), out, cap))
    assert n > 0 or not html
    return out.raw[:n].decode("utf-8")


def count(html: str) -> int:
    raw = html.encode("utf-8")
    return int(LIB.xl_dom_node_count(raw, len(raw)))


def test_nested_elements():
    assert dump("<div><p>hi</p></div>") == "<div>\n  <p>hi</p>\n</div>\n"
    assert count("<div><p>hi</p></div>") == 2


def test_void_elements_and_siblings():
    assert dump('<p>a<br>b<img src="x.png"></p>') == '<p>\n  a\n  <br>\n  b\n  <img src="x.png">\n</p>\n'


def test_attributes_lowercased_and_entities():
    assert dump('<A HREF="/x?a=1&amp;b=2" CLASS=c>t</A>') == '<a href="/x?a=1&amp;b=2" class="c">t</a>\n'


def test_auto_close_paragraph_and_list_items():
    assert dump("<p>one<p>two") == "<p>one</p>\n<p>two</p>\n"
    assert dump("<ul><li>a<li>b</ul>") == "<ul>\n  <li>a</li>\n  <li>b</li>\n</ul>\n"


def test_raw_text_elements_not_parsed():
    out = dump("<script>if (a < b) {}</script>")
    assert out == "<script>if (a &lt; b) {}</script>\n"


def test_comments_and_doctype_skipped():
    assert dump("<!doctype html><!-- c --><p>x</p>") == "<p>x</p>\n"


def test_unclosed_tags_closed_at_eof_and_stray_end_ignored():
    assert dump("<div><span>x") == "<div>\n  <span>x</span>\n</div>\n"
    assert dump("</div><p>x</p>") == "<p>x</p>\n"


def test_numeric_entities_utf8():
    assert dump("<p>&#65;&#x42;&#xE9;</p>") == "<p>ABé</p>\n"


def test_all_html4_named_entities_match_python():
    import html.entities

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    for name, cp in html.entities.name2codepoint.items():
        assert dump(f"<p>&{name};</p>") == f"<p>{esc(chr(cp))}</p>\n", name


def test_semicolon_less_legacy_entities():
    assert dump("<p>&amp &copy</p>") == "<p>&amp; ©</p>\n"
    # documented shortcut: no legacy decode right before alnum/'='
    assert dump("<p>&ampx</p>") == "<p>&amp;ampx</p>\n"


def test_duplicate_attributes_keep_first():
    assert dump('<p class="a" class="b" ID=x id=y>t</p>') == '<p class="a" id="x">t</p>\n'


def test_table_foster_parenting():
    assert dump("<table>text<b>x</b><tr><td>y</td></tr></table>") == (
        "text\n<b>x</b>\n<table>\n  <tr>\n    <td>y</td>\n  </tr>\n</table>\n"
    )
    assert dump("<table><div>z</div><tr><td>y</td></tr></table>") == (
        "<div>z</div>\n<table>\n  <tr>\n    <td>y</td>\n  </tr>\n</table>\n"
    )
    # whitespace-only text stays inside the table; cells stay normal containers
    assert dump("<table> <tr><td>y</td></tr> </table>").startswith("<table>\n")
    cell = dump("<table><tr><td><b>k</b></td></tr></table>")
    assert cell.index("<td>") < cell.index("<b>k</b>") < cell.index("</td>")


def test_whitespace_collapsed():
    assert dump("<p>  a\n\t b  </p>") == "<p>a b</p>\n"


def test_plain_text_and_malformed_lt():
    assert dump("a < b") == "a &lt; b\n"
    assert dump("just text") == "just text\n"


def test_empty_input():
    assert dump("") == ""
    assert count("") == 0


def test_deep_nesting_is_bounded_not_crashing():
    n = count("<div>" * 1000)
    assert n > 0
