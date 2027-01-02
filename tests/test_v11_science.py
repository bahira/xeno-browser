#!/usr/bin/env python3
"""Pytest suite for XENO-Browser v11.0.0 offline scientific & engineering tools."""

from __future__ import annotations

import base64
import io
import json
import math
import re
import sqlite3
import tarfile
import zipfile
from pathlib import Path

import pytest

import xeno_science_v11 as sci

CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
)


def _assert_safe_svg(svg: str) -> None:
    assert svg.startswith("<svg ")
    assert svg.endswith("</svg>")
    low = svg.lower()
    assert "<script" not in low
    assert "onerror=" not in low
    assert "onload=" not in low
    assert "onclick=" not in low
    assert "javascript:" not in low


def _assert_safe_html(doc: str) -> None:
    assert CSP_META in doc
    low = doc.lower()
    assert "<script" not in low
    # Ensure no unescaped inline event handlers or javascript: hrefs appear inside HTML tags.
    assert re.search(r"<[^>]+?\bon[a-z]+\s*=", doc, re.IGNORECASE) is None
    assert re.search(r'\bhref\s*=\s*["\']?\s*javascript:', doc, re.IGNORECASE) is None


# 1. #322 CSV -> SVG Plotter
def test_plot_csv_to_svg_numeric_and_xss() -> None:
    csv_text = "x,temp,pressure\n0,20,101\n1,25,102\n2,22,100\n"
    svg = sci.plot_csv_to_svg(
        csv_text,
        x_col="x",
        y_cols=["temp", "pressure"],
        title='<script>alert("x")</script>',
        width=600,
        height=300,
    )
    _assert_safe_svg(svg)
    assert "&lt;script&gt;" in svg
    assert "<polyline" in svg
    assert "temp" in svg
    assert "pressure" in svg


def test_plot_csv_to_svg_categorical_and_errors() -> None:
    svg = sci.plot_csv_to_svg("month,sales\nJan,10\nFeb,10\nMar,15\n")
    _assert_safe_svg(svg)
    assert "Jan" in svg
    with pytest.raises(ValueError):
        sci.plot_csv_to_svg("")
    with pytest.raises(ValueError):
        sci.plot_csv_to_svg("a,b\nfoo,bar\n")
    with pytest.raises(ValueError):
        sci.plot_csv_to_svg("a,b\n1,2\n", x_col="missing")


# 2. #323 BibTeX / RIS / CSL-JSON / Citation Formatter
def test_bibtex_ris_csl_and_citations() -> None:
    bib = r"""
    @string{nat = "Nature"}
    @article{doe2025,
      author = {Doe, Jane and Smith, John},
      title = {Fast {C99} Rendering \& Caching},
      journal = nat,
      year = {2025},
      volume = {12},
      number = {3},
      pages = {100--115},
      doi = {10.1000/xyz123}
    }
    """
    entries = sci.parse_bibtex(bib)
    assert len(entries) == 1
    e = entries[0]
    assert e["id"] == "doe2025"
    assert e["type"] == "article"
    assert e["journal"] == "Nature"
    assert len(e["authors"]) == 2
    assert e["pages"] == "100-115"
    assert "C99" in e["title"]
    assert "&" in e["title"]

    csl = json.loads(sci.export_csl_json(entries))
    assert csl[0]["type"] == "article-journal"
    assert csl[0]["issued"] == {"date-parts": [[2025]]}
    assert csl[0]["DOI"] == "10.1000/xyz123"

    apa = sci.format_citation(e, style="apa")
    mla = sci.format_citation(e, style="mla")
    ieee = sci.format_citation(e, style="ieee")
    chicago = sci.format_citation(e, style="chicago")
    bib_out = sci.format_citation(e, style="bibtex")
    assert "Doe, J." in apa and "2025" in apa
    assert "vol. 12" in mla
    assert "pp. 100-115" in ieee
    assert "100-115" in chicago
    assert "@article{doe2025," in bib_out

    with pytest.raises(ValueError):
        sci.format_citation(e, style="unknown")

    ris = (
        "TY  - JOUR\n"
        "AU  - Hopper, Grace\n"
        "TI  - Compilers Overview\n"
        "JO  - Computing Surveys\n"
        "PY  - 1952/05/01\n"
        "VL  - 1\n"
        "SP  - 10\n"
        "EP  - 20\n"
        "ER  -\n"
    )
    ris_entries = sci.parse_ris(ris)
    assert len(ris_entries) == 1
    assert ris_entries[0]["year"] == "1952"
    assert ris_entries[0]["pages"] == "10-20"
    assert ris_entries[0]["authors"] == ["Hopper, Grace"]


# 3. #324 Read-only SQLite Inspector
def test_inspect_sqlite_readonly_and_enforcement(tmp_path: Path) -> None:
    db = tmp_path / "sample space #1.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, raw BLOB)")
    conn.execute("INSERT INTO items (name, raw) VALUES (?, ?)", ("alpha", b"\x01\x02\xff"))
    conn.execute("INSERT INTO items (name, raw) VALUES (?, ?)", ("beta", b"xyz"))
    conn.execute("CREATE VIEW v_items AS SELECT id, name FROM items")
    conn.commit()
    conn.close()

    info = sci.inspect_sqlite_readonly(db, max_rows=1)
    assert info["readonly"] is True
    assert "mode=ro" in info["uri"]
    assert info["table_count"] == 2
    items_tbl = next(t for t in info["tables"] if t["name"] == "items")
    assert items_tbl["row_count"] == 2
    assert len(items_tbl["sample_rows"]) == 1
    assert items_tbl["sample_rows"][0][2]["__blob__"] is True

    # Verify raw mode=ro URI refuses writes independently
    ro_conn = sqlite3.connect(info["uri"], uri=True)
    try:
        with pytest.raises(sqlite3.OperationalError):
            ro_conn.execute("INSERT INTO items (name) VALUES ('hack')")
    finally:
        ro_conn.close()

    with pytest.raises(FileNotFoundError):
        sci.inspect_sqlite_readonly(tmp_path / "nope.db")
    with pytest.raises(ValueError):
        sci.inspect_sqlite_readonly(db, max_rows=-1)


# 4. #325 SI Units & Dimensional Analysis
def test_si_units_and_dimensional_analysis() -> None:
    assert sci.convert_si_unit(1.0, "km", "m") == pytest.approx(1000.0)
    assert sci.convert_si_unit(36.0, "km/h", "m/s") == pytest.approx(10.0)
    assert sci.convert_si_unit(100.0, "C", "F") == pytest.approx(212.0)
    assert sci.convert_si_unit(0.0, "degC", "K") == pytest.approx(273.15)
    assert sci.convert_si_unit(1.0, "C", "mA*s") == pytest.approx(1000.0)
    assert sci.convert_si_unit(1.0, "kWh", "MJ") == pytest.approx(3.6)

    force = sci.dimensional_analysis("kg*m/s^2")
    assert force["quantity"] == "force"
    assert force["si_base_unit"] == "kg*m*s^-2"
    eq_ok = sci.dimensional_analysis("N = kg*m/s^2")
    assert eq_ok["equation"] is True
    assert eq_ok["consistent"] is True
    eq_bad = sci.dimensional_analysis("J = W")
    assert eq_bad["consistent"] is False

    with pytest.raises(ValueError):
        sci.convert_si_unit(1.0, "m", "kg")
    with pytest.raises(ValueError):
        sci.convert_si_unit(1.0, "foo_unit", "m")
    with pytest.raises(ValueError):
        sci.convert_si_unit(float("nan"), "m", "km")


# 5. #326 Jupyter Notebook -> HTML
def test_render_ipynb_to_html_csp_and_xss() -> None:
    tiny_png = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
    nb = {
        "metadata": {"title": "Lab <script>evil()</script>", "kernelspec": {"display_name": "Python 3"}},
        "cells": [
            {
                "cell_type": "markdown",
                "source": [
                    "# Intro\n",
                    "Click [bad](javascript:alert(1)) or [ok](https://example.com) **bold**\n",
                    "<img src=x onerror=alert(1)>\n",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": 1,
                "source": "print('<script>boom()</script>')",
                "outputs": [
                    {"output_type": "stream", "name": "stdout", "text": "<script>xss</script>\n"},
                    {"output_type": "display_data", "data": {"image/png": tiny_png}},
                    {"output_type": "execute_result", "data": {"text/html": "<script>bad()</script>"}},
                    {"output_type": "error", "ename": "ValueError", "evalue": "<b>oops</b>", "traceback": ["\x1b[31mline 1\x1b[0m"]},
                ],
            },
            {"cell_type": "raw", "source": "<script>raw()</script>"},
        ],
    }
    html_out = sci.render_ipynb_to_html(json.dumps(nb))
    _assert_safe_html(html_out)
    assert "data:image/png;base64," in html_out
    assert "https://example.com" in html_out
    assert "&lt;script&gt;xss&lt;/script&gt;" in html_out
    assert "&lt;script&gt;bad()&lt;/script&gt;" in html_out
    assert "&lt;img src=x onerror=alert(1)&gt;" in html_out

    with pytest.raises(ValueError):
        sci.render_ipynb_to_html("{not json")
    with pytest.raises(ValueError):
        sci.render_ipynb_to_html({"no_cells": True})


# 6. #327 RFC -> HTML
def test_render_rfc_to_html_toc_and_links() -> None:
    rfc = (
        "Request for Comments: 9110\n\n"
        "Abstract\n"
        "  HTTP semantics updated from RFC 7231. See Section 2.1.\n\n"
        "1. Introduction\n"
        "  Evil payload <script>alert(1)</script> here.\n\n"
        "2.1. Syntax\n"
        "  Details referencing RFC 9112.\n"
    )
    out = sci.render_rfc_to_html(rfc)
    _assert_safe_html(out)
    assert '<nav class="toc"' in out
    assert 'href="#sec-2-1"' in out
    assert 'id="sec-2-1"' in out
    assert "https://www.rfc-editor.org/rfc/rfc7231" in out
    assert "https://www.rfc-editor.org/rfc/rfc9112" in out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out


# 7. #328 Chemistry: MOL V2000 & SMILES
def test_mol_v2000_and_smiles() -> None:
    ethanol_mol = (
        "Ethanol <script>\n"
        "  XENO-CHEM\n"
        "  comment\n"
        "  3  2  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "    1.2990    0.7500    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "    2.5981    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "  1  2  1  0  0  0  0\n"
        "  2  3  1  0  0  0  0\n"
        "M  CHG  1   3  -1\n"
        "M  END\n"
    )
    mol = sci.parse_mol_v2000(ethanol_mol)
    assert mol["atom_count"] == 3
    assert mol["bond_count"] == 2
    assert mol["formula"] == "C2O"
    assert mol["atoms"][2]["charge"] == -1
    svg = sci.render_mol_to_svg(mol)
    _assert_safe_svg(svg)
    assert "&lt;script&gt;" in svg
    assert "O-" in svg

    with pytest.raises(ValueError):
        sci.parse_mol_v2000("a\nb\nc\n  0  0  0  0  0  0  0  0  0  0999 V3000\n")

    assert sci.validate_basic_smiles("CCO")["valid"] is True
    assert sci.validate_basic_smiles("c1ccccc1")["has_aromatic"] is True
    assert sci.validate_basic_smiles("CC(=O)O")["ring_count"] == 0
    assert sci.validate_basic_smiles("[NH4+]")["valid"] is True
    assert sci.validate_basic_smiles("c1cccc")["valid"] is False
    assert sci.validate_basic_smiles("C(C")["valid"] is False
    assert sci.validate_basic_smiles("C==C")["valid"] is False
    assert sci.validate_basic_smiles("C $ C")["valid"] is False
    assert sci.validate_basic_smiles("")["valid"] is False


# 8. #329 PDB Inspector & Projection SVG
def test_pdb_inspector_and_projection() -> None:
    pdb = (
        "HEADER    TEST PROTEIN\n"
        "TITLE     MINI <script>HELIX</script>\n"
        "HELIX    1   1 ALA A    1  GLY A    3  1\n"
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      2  CA  GLY A   2       3.800   0.000   0.000  1.00 12.00           C\n"
        "ATOM      3  CA  SER A   3       5.500   3.200   1.000  1.00 14.00           C\n"
        "HETATM    4  O   HOH B  10       2.000   4.000   2.000  1.00 20.00           O\n"
    )
    info = sci.inspect_pdb_structure(pdb)
    assert info["atom_count"] == 3
    assert info["hetatm_count"] == 1
    assert info["chains"] == ["A"]
    assert info["helix_count"] == 1
    assert info["radius_of_gyration"] > 0

    svg = sci.render_pdb_projection_svg(info, plane="xz")
    _assert_safe_svg(svg)
    assert "&lt;script&gt;" in svg
    assert "<polyline" in svg
    with pytest.raises(ValueError):
        sci.render_pdb_projection_svg(info, plane="ab")


# 9. #330 Diff: Text / JSON / Python AST
def test_diffs_text_json_ast() -> None:
    td = sci.diff_texts("a\nb\nc\n", "a\nB\nc\nd\n")
    assert td["equal"] is False
    assert td["added"] == 2
    assert td["removed"] == 1
    assert "@@" in td["unified_diff"]

    jd = sci.diff_json_objects({"a": 1, "b": [1, 2], "flag": True}, {"a": 2, "b": [1, 2, 3], "flag": 1, "c": 9})
    assert jd["equal"] is False
    assert jd["added"] == 2
    assert jd["replaced"] == 2  # a: 1->2, flag: True->1 (type change!)

    ast_same = sci.diff_python_ast("def f(x): # comment\n    return x+1\n", "def f( x ):\n    return x + 1\n")
    assert ast_same["ast_equal"] is True

    ast_diff = sci.diff_python_ast(
        "import os\ndef foo():\n    return 1\ndef gone():\n    pass\n",
        "import sys\ndef foo():\n    return 2\ndef added():\n    pass\n",
    )
    assert ast_diff["ast_equal"] is False
    assert ast_diff["added_functions"] == ["added"]
    assert ast_diff["removed_functions"] == ["gone"]
    assert ast_diff["modified_functions"] == ["foo"]
    assert "import sys" in ast_diff["added_imports"]
    assert "import os" in ast_diff["removed_imports"]


# 10. #331 Descriptive Stats & Uncertainty Propagation
def test_stats_and_uncertainty() -> None:
    st = sci.compute_descriptive_stats([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0])
    assert st["count"] == 8
    assert st["mean"] == pytest.approx(5.0)
    assert st["median"] == pytest.approx(4.5)
    assert st["std_population"] == pytest.approx(2.0)
    assert st["iqr"] == pytest.approx(1.5)
    assert st["skewness"] is not None
    assert st["kurtosis_excess"] is not None

    with pytest.raises(ValueError):
        sci.compute_descriptive_stats([])
    with pytest.raises(ValueError):
        sci.compute_descriptive_stats([1.0, float("inf")])

    add = sci.propagate_uncertainty("+", 10.0, 0.3, 20.0, 0.4)
    assert add["value"] == pytest.approx(30.0)
    assert add["uncertainty"] == pytest.approx(0.5)

    mul = sci.propagate_uncertainty("*", 2.0, 0.2, 5.0, 0.5)
    assert mul["value"] == pytest.approx(10.0)
    assert mul["uncertainty"] == pytest.approx(math.hypot(1.0, 1.0))

    div = sci.propagate_uncertainty("/", 10.0, 0.1, 2.0, 0.0)
    assert div["value"] == pytest.approx(5.0)
    assert div["uncertainty"] == pytest.approx(0.05)

    pwr = sci.propagate_uncertainty("pow", 3.0, 0.1, 2.0, 0.0)
    assert pwr["value"] == pytest.approx(9.0)
    assert pwr["uncertainty"] == pytest.approx(0.6)

    with pytest.raises(ValueError):
        sci.propagate_uncertainty("/", 1.0, 0.1, 0.0, 0.1)
    with pytest.raises(ValueError):
        sci.propagate_uncertainty("add", 1.0, -0.1, 2.0, 0.1)


# 11. #332 XXE-safe GPX Parser & GeoJSON -> SVG
def test_gpx_xxe_and_geojson_svg() -> None:
    gpx = """<?xml version="1.0" encoding="UTF-8"?>
    <gpx version="1.1" creator="xeno" xmlns="http://www.topografix.com/GPX/1/1">
      <metadata><name>Ridge Run</name></metadata>
      <wpt lat="45.0" lon="6.0"><ele>1000</ele><name>Start</name></wpt>
      <trk><name>Track 1</name><trkseg>
        <trkpt lat="45.0" lon="6.0"><ele>1000</ele></trkpt>
        <trkpt lat="45.01" lon="6.0"><ele>1050</ele></trkpt>
        <trkpt lat="45.02" lon="6.0"><ele>1020</ele></trkpt>
      </trkseg></trk>
    </gpx>
    """
    parsed = sci.parse_gpx(gpx)
    assert parsed["metadata"]["name"] == "Ridge Run"
    assert parsed["point_count"] == 4
    assert parsed["total_distance_m"] > 2000.0
    assert parsed["elevation_gain_m"] == pytest.approx(50.0)
    assert parsed["elevation_loss_m"] == pytest.approx(30.0)

    xxe = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE gpx [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        "<gpx><metadata><name>&xxe;</name></metadata></gpx>"
    )
    with pytest.raises(ValueError, match="XXE|DTD|ENTITY"):
        sci.parse_gpx(xxe)

    billion_laughs = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
        "<gpx>&lol2;</gpx>"
    )
    with pytest.raises(ValueError):
        sci.parse_gpx(billion_laughs)

    geojson = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"name": "<script>p</script>"}, "geometry": {"type": "Point", "coordinates": [2.35, 48.85]}},
            {"type": "Feature", "properties": {"name": "Route"}, "geometry": {"type": "LineString", "coordinates": [[2.3, 48.8], [2.4, 48.9]]}},
            {"type": "Feature", "properties": {"name": "Zone"}, "geometry": {"type": "Polygon", "coordinates": [[[2.31, 48.81], [2.39, 48.81], [2.39, 48.89], [2.31, 48.89], [2.31, 48.81]]]}},
        ],
    }
    svg = sci.render_geojson_to_svg(geojson, title="Paris <script>")
    _assert_safe_svg(svg)
    assert "&lt;script&gt;" in svg
    assert "<path" in svg


# 12. #333 Mermaid / DOT Diagrams
def test_diagram_mermaid_and_dot() -> None:
    mermaid = """
    flowchart LR
      A[Start] -->|ok| B{Valid <script>?}
      B -.->|retry| A
      B ==> C((Done))
    """
    g = sci.parse_diagram_graph(mermaid, kind="mermaid")
    assert g["direction"] == "LR"
    assert len(g["nodes"]) == 3
    assert len(g["edges"]) == 3
    svg = sci.render_diagram_svg(g)
    _assert_safe_svg(svg)
    assert "&lt;script&gt;" in svg
    assert "<polygon" in svg
    assert "<circle" in svg

    dot = 'digraph G { rankdir=LR; A [label="Alpha"]; A -> B [label="go"]; }'
    gd = sci.parse_diagram_graph(dot, kind="dot")
    assert len(gd["nodes"]) == 2
    assert len(gd["edges"]) == 1
    _assert_safe_svg(sci.render_diagram_svg(gd))


# 13. #334 Safe Archive Inspector (ZipSlip / symlink detection)
def test_inspect_archive_safe_zip_and_tar(tmp_path: Path) -> None:
    clean_zip = tmp_path / "clean.whl"
    with zipfile.ZipFile(clean_zip, "w") as zf:
        zf.writestr("pkg/__init__.py", "x = 1\n")
    res_clean = sci.inspect_archive_safe(clean_zip)
    assert res_clean["format"] == "whl"
    assert res_clean["safe"] is True
    assert res_clean["warnings"] == []

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../../etc/cron.d/pwn", "* * * * * id\n")
        sym_info = zipfile.ZipInfo("link")
        sym_info.create_system = 3
        sym_info.external_attr = 0o120777 << 16
        zf.writestr(sym_info, "/etc/shadow")
    res_evil = sci.inspect_archive_safe(evil_zip)
    assert res_evil["safe"] is False
    issue_set = {w["issue"] for w in res_evil["warnings"]}
    assert "path_traversal_dotdot" in issue_set
    assert "symlink_entry" in issue_set
    # Confirm nothing was extracted
    assert not (tmp_path / "link").exists()

    evil_tar = tmp_path / "evil.tar.gz"
    with tarfile.open(evil_tar, "w:gz") as tf:
        ti = tarfile.TarInfo(name="../escape.txt")
        data = b"nope"
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
        si = tarfile.TarInfo(name="sym")
        si.type = tarfile.SYMTYPE
        si.linkname = "/etc/passwd"
        tf.addfile(si)
    res_tar = sci.inspect_archive_safe(evil_tar)
    assert res_tar["format"] == "tar"
    assert res_tar["safe"] is False
    tar_issues = {w["issue"] for w in res_tar["warnings"]}
    assert "path_traversal_dotdot" in tar_issues
    assert "symlink_entry" in tar_issues


# 14. #335 Encoding & EOL Converter
def test_convert_text_encoding_and_eol() -> None:
    raw = "café\r\nligne 2\rligne 3\n".encode("latin-1")
    res = sci.convert_text_encoding_and_eol(raw, src_enc="latin-1", dst_enc="utf-8", eol="lf")
    assert res["detected_eol"] == "mixed"
    assert res["text"] == "café\nligne 2\nligne 3\n"
    assert res["bytes"] == "café\nligne 2\nligne 3\n".encode("utf-8")

    crlf = sci.convert_text_encoding_and_eol(b"\xef\xbb\xbfa\nb", src_enc="utf-8-sig", dst_enc="utf-8", eol="crlf")
    assert crlf["bom_stripped"] is True
    assert crlf["bytes"] == b"a\r\nb"

    with pytest.raises(ValueError):
        sci.convert_text_encoding_and_eol(b"abc", src_enc="no-such-enc")
    with pytest.raises(ValueError):
        sci.convert_text_encoding_and_eol(b"\xff\xfe", src_enc="utf-8", dst_enc="utf-8")
    with pytest.raises(ValueError):
        sci.convert_text_encoding_and_eol("a\nb", eol="invalid")


# 15. #336 ResearchSessionLog
def test_research_session_log(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "session.jsonl"
    log = sci.ResearchSessionLog(log_path, session_id="exp-42", metadata={"topic": "optics"})
    log.start("warmup")
    lap1 = log.lap("calibrate", note="laser aligned", tags=["hw"])
    lap2 = log.lap("measure", note="10 samples")
    log.add_note("Low drift observed", tags=["obs"])
    log.stop("complete")

    assert lap1["split_s"] >= 0.0
    assert lap2["elapsed_s"] >= lap1["elapsed_s"]
    assert len(log.laps()) == 2

    jsonl_out = tmp_path / "export.jsonl"
    md_out = tmp_path / "export.md"
    jtxt = log.export_jsonl(jsonl_out)
    mtxt = log.export_markdown(md_out)
    assert len([ln for ln in jtxt.splitlines() if ln.strip()]) == len(log.events())
    assert "# Research Session: exp-42" in mtxt
    assert "calibrate" in mtxt
    assert "optics" in mtxt
    assert jsonl_out.exists() and md_out.exists()

    reloaded = sci.ResearchSessionLog(log_path)
    assert reloaded.session_id == "exp-42"
    assert reloaded.metadata["topic"] == "optics"
    assert len(reloaded.laps()) == 2


# 16. #337 Readability Analyzer
def test_analyze_readability_en_and_fr() -> None:
    en = sci.analyze_readability(
        "The cat sat on the mat. It was a sunny day! Dr. Smith watched carefully.",
        lang="en",
    )
    assert en["word_count"] == 15
    assert en["sentence_count"] == 3
    assert en["reading_time_seconds"] > 0
    assert 0.0 < en["lexical_richness"] <= 1.0

    fr = sci.analyze_readability(
        "L'analyse scientifique nécessite une méthodologie rigoureuse. Les résultats sont vérifiables.",
        lang="fr",
    )
    assert fr["lang"] == "fr"
    assert fr["sentence_count"] == 2
    assert fr["complex_word_count"] >= 2

    empty = sci.analyze_readability("   ", lang="en")
    assert empty["word_count"] == 0
    assert empty["flesch_reading_ease"] == 0.0

    with pytest.raises(ValueError):
        sci.analyze_readability("hello", lang="de")


# 17. #339 Flamegraph JSON Analyzer & SVG Renderer
def test_flamegraph_tree_and_samples() -> None:
    tree = {
        "name": "main",
        "value": 100,
        "children": [
            {"name": "parse<script>", "value": 60, "children": [{"name": "tokenize", "value": 45}]},
            {"name": "render", "value": 40},
        ],
    }
    analysis = sci.analyze_flamegraph_json(tree)
    assert analysis["total_value"] == 100.0
    assert analysis["max_depth"] == 2
    assert analysis["hotspots"][0]["name"] == "tokenize"
    assert analysis["hotspots"][0]["self_value"] == 45.0

    svg = sci.render_flamebar_svg(analysis, title="CPU <script>")
    _assert_safe_svg(svg)
    assert "&lt;script&gt;" in svg
    assert "tokenize" in svg

    samples = [
        {"stack": ["root", "a", "b"], "value": 30},
        {"stack": ["root", "a", "c"], "value": 10},
        {"stack": ["root", "d"], "value": 20},
    ]
    a2 = sci.analyze_flamegraph_json(json.dumps(samples))
    assert a2["total_value"] == 60.0
    _assert_safe_svg(sci.render_flamebar_svg(a2))

    with pytest.raises(ValueError):
        sci.analyze_flamegraph_json({"name": "zero", "value": 0})
