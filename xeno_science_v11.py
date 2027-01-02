#!/usr/bin/env python3
"""XENO-Browser v11.0.0 Offline Scientific & Engineering Toolkit (pure stdlib).

Implements 17 offline viewers, parsers, calculators, and SVG/HTML generators:
  - #322 plot_csv_to_svg
  - #323 parse_bibtex, parse_ris, export_csl_json, format_citation
  - #324 inspect_sqlite_readonly
  - #325 convert_si_unit, dimensional_analysis
  - #326 render_ipynb_to_html
  - #327 render_rfc_to_html
  - #328 parse_mol_v2000, render_mol_to_svg, validate_basic_smiles
  - #329 inspect_pdb_structure, render_pdb_projection_svg
  - #330 diff_texts, diff_json_objects, diff_python_ast
  - #331 compute_descriptive_stats, propagate_uncertainty
  - #332 parse_gpx, render_geojson_to_svg
  - #333 parse_diagram_graph, render_diagram_svg
  - #334 inspect_archive_safe
  - #335 convert_text_encoding_and_eol
  - #336 ResearchSessionLog
  - #337 analyze_readability
  - #339 analyze_flamegraph_json, render_flamebar_svg

Security invariants:
  - Every HTML builder emits literal STRICT_CSP_META and escapes untrusted text
    via html.escape(..., quote=True).
  - Every SVG builder escapes all text/tooltips and emits zero <script> tags or
    inline event handlers.
  - All XML parsers reject DTD/ENTITY/NOTATION declarations and external refs.
  - SQLite inspection opens strictly with URI mode=ro + query_only + authorizer.
  - Archive inspection detects ZipSlip, path traversal, symlinks, and zip bombs
    without extracting any bytes to disk.
"""

from __future__ import annotations

import ast
import base64
import codecs
import collections
import csv
import datetime
import difflib
import hashlib
import html
import io
import json
import math
import os
import posixpath
import re
import sqlite3
import tarfile
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

STRICT_INTERNAL_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:;"
STRICT_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:;">'
)

__all__ = [
    "STRICT_INTERNAL_CSP",
    "STRICT_CSP_META",
    "plot_csv_to_svg",
    "parse_bibtex",
    "parse_ris",
    "export_csl_json",
    "format_citation",
    "inspect_sqlite_readonly",
    "convert_si_unit",
    "dimensional_analysis",
    "render_ipynb_to_html",
    "render_rfc_to_html",
    "parse_mol_v2000",
    "render_mol_to_svg",
    "validate_basic_smiles",
    "inspect_pdb_structure",
    "render_pdb_projection_svg",
    "diff_texts",
    "diff_json_objects",
    "diff_python_ast",
    "compute_descriptive_stats",
    "propagate_uncertainty",
    "parse_gpx",
    "render_geojson_to_svg",
    "parse_diagram_graph",
    "render_diagram_svg",
    "inspect_archive_safe",
    "convert_text_encoding_and_eol",
    "ResearchSessionLog",
    "analyze_readability",
    "analyze_flamegraph_json",
    "render_flamebar_svg",
]

_SERIES_PALETTE: Tuple[str, ...] = (
    "#38bdf8",
    "#f97316",
    "#34d399",
    "#a78bfa",
    "#f43f5e",
    "#facc15",
    "#2dd4bf",
    "#fb7185",
)

_FLAME_PALETTE: Tuple[str, ...] = (
    "#f59e0b",
    "#f97316",
    "#ef4444",
    "#fb923c",
    "#fbbf24",
    "#ea580c",
    "#d97706",
    "#dc2626",
)

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_XML_DANGEROUS_DECL_RE = re.compile(
    r"<!\s*(?:DOCTYPE|ENTITY|NOTATION|ELEMENT|ATTLIST)\b",
    re.IGNORECASE,
)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SAFE_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=\s]+$")


# ---------------------------------------------------------------------------
# Shared Helpers
# ---------------------------------------------------------------------------


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _fmt_num(value: float, digits: int = 2) -> str:
    if not math.isfinite(value):
        return "0"
    if value == 0:
        return "0"
    return f"{value:.{digits}f}".rstrip("0").rstrip(".")


def _clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _sanitize_href(url: str) -> Optional[str]:
    cleaned = _CTRL_RE.sub("", url.strip())
    if not cleaned:
        return None
    if cleaned.startswith("#"):
        return cleaned if re.fullmatch(r"#[A-Za-z0-9_.:-]+", cleaned) else None
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme.lower() in ("http", "https", "mailto"):
        return cleaned
    return None


def _wrap_html_doc(title: str, body_html: str, css: str = "") -> str:
    base_css = (
        "body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;"
        "background:#0f172a;color:#e2e8f0;margin:0;padding:24px;line-height:1.55;}"
        "a{color:#38bdf8;text-decoration:none;}a:hover{text-decoration:underline;}"
        "pre,code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;}"
        "pre{background:#1e293b;border:1px solid #334155;border-radius:6px;padding:12px;overflow-x:auto;}"
        "h1,h2,h3,h4{color:#f8fafc;}"
    )
    full_css = base_css + css
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n'
        '<meta charset="utf-8">\n'
        f"{STRICT_CSP_META}\n"
        f"<title>{_esc(title)}</title>\n"
        f"<style>{full_css}</style>\n"
        "</head>\n<body>\n"
        f"{body_html}\n"
        "</body>\n</html>\n"
    )


def _svg_open(width: int, height: int, bg: str = "#0f172a") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="{bg}" rx="8"/>'
    )


def _parse_xml_safe(xml_input: Union[str, bytes], *, max_bytes: int = 10_000_000, max_depth: int = 64) -> ET.Element:
    """Parse XML strictly rejecting DTD/ENTITY/external references and deep nesting."""
    if isinstance(xml_input, bytes):
        if len(xml_input) > max_bytes:
            raise ValueError(f"XML payload exceeds max size ({max_bytes} bytes)")
        if xml_input.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = xml_input.decode("utf-16")
        elif xml_input.startswith(b"\xef\xbb\xbf"):
            text = xml_input[3:].decode("utf-8")
        else:
            text = xml_input.decode("utf-8")
    elif isinstance(xml_input, str):
        text = xml_input.lstrip("\ufeff")
        if len(text.encode("utf-8")) > max_bytes:
            raise ValueError(f"XML payload exceeds max size ({max_bytes} bytes)")
    else:
        raise ValueError("XML input must be str or bytes")

    if not text.strip():
        raise ValueError("XML input is empty")
    if _XML_DANGEROUS_DECL_RE.search(text):
        raise ValueError("DTD/ENTITY/NOTATION declarations are forbidden (XXE protection)")

    depth = 0
    elem_count = 0

    def _reject_decl(*_args: Any, **_kwargs: Any) -> int:
        raise ValueError("XML DTD/entity declarations are forbidden (XXE protection)")

    def _on_start(_name: str, _attrs: Dict[str, str]) -> None:
        nonlocal depth, elem_count
        depth += 1
        elem_count += 1
        if depth > max_depth:
            raise ValueError(f"XML nesting exceeds max depth ({max_depth})")
        if elem_count > 200_000:
            raise ValueError("XML element count exceeds limit")

    def _on_end(_name: str) -> None:
        nonlocal depth
        depth -= 1

    parser = expat.ParserCreate("UTF-8")
    parser.StartDoctypeDeclHandler = _reject_decl
    parser.EntityDeclHandler = _reject_decl
    parser.UnparsedEntityDeclHandler = _reject_decl
    parser.NotationDeclHandler = _reject_decl
    parser.ElementDeclHandler = _reject_decl
    parser.AttlistDeclHandler = _reject_decl
    parser.ExternalEntityRefHandler = _reject_decl
    parser.StartElementHandler = _on_start
    parser.EndElementHandler = _on_end
    parser.Parse(text.encode("utf-8"), True)

    return ET.fromstring(text)


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _try_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(str(val).strip())
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _require_finite_real(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite real number")
    num = float(val)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite")
    return num


# ---------------------------------------------------------------------------
# 1. #322 CSV -> SVG Plotter
# ---------------------------------------------------------------------------


def _nice_ticks(vmin: float, vmax: float, count: int = 5) -> List[float]:
    if vmin == vmax:
        pad = 1.0 if vmin == 0 else abs(vmin) * 0.1
        return [vmin - pad, vmin, vmin + pad]
    raw_step = (vmax - vmin) / max(1, count - 1)
    mag = 10.0 ** math.floor(math.log10(abs(raw_step)))
    norm = raw_step / mag
    if norm <= 1.5:
        step = 1.0 * mag
    elif norm <= 3.0:
        step = 2.0 * mag
    elif norm <= 7.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    start = math.floor(vmin / step) * step
    ticks: List[float] = []
    cur = start
    limit = 0
    while cur <= vmax + step * 0.01 and limit < 20:
        ticks.append(round(cur, 12))
        cur += step
        limit += 1
    return ticks if len(ticks) >= 2 else [vmin, vmax]


def plot_csv_to_svg(
    csv_text: str,
    *,
    x_col: Optional[str] = None,
    y_cols: Optional[Sequence[str]] = None,
    title: str = "",
    width: int = 640,
    height: int = 320,
) -> str:
    """Parse CSV text and render a multi-series line chart as a safe SVG string."""
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise ValueError("csv_text must be a non-empty string")
    w = _clamp_int(width, 200, 4096)
    h = _clamp_int(height, 120, 4096)

    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    fieldnames = [f for f in (reader.fieldnames or []) if f is not None]
    if not fieldnames:
        raise ValueError("CSV header row is missing")
    rows = list(reader)
    if not rows:
        raise ValueError("CSV contains no data rows")

    resolved_x: Optional[str]
    if x_col is not None:
        if x_col not in fieldnames:
            raise ValueError(f"Unknown x_col: {x_col}")
        resolved_x = x_col
    elif len(fieldnames) >= 2:
        resolved_x = fieldnames[0]
    else:
        resolved_x = None

    if y_cols is not None:
        resolved_y = list(y_cols)
        if not resolved_y:
            raise ValueError("y_cols must not be empty")
        for yc in resolved_y:
            if yc not in fieldnames:
                raise ValueError(f"Unknown y_col: {yc}")
    else:
        resolved_y = []
        for col in fieldnames:
            if col == resolved_x:
                continue
            if any(_try_float(r.get(col)) is not None for r in rows):
                resolved_y.append(col)
    if not resolved_y:
        raise ValueError("No numeric Y columns found to plot")

    x_labels = [str(r.get(resolved_x, i)) if resolved_x is not None else str(i) for i, r in enumerate(rows)]
    x_nums = [_try_float(lbl) for lbl in x_labels]
    numeric_x = all(v is not None for v in x_nums)
    x_vals: List[float] = (
        [float(v) for v in x_nums if v is not None]
        if numeric_x
        else [float(i) for i in range(len(rows))]
    )

    series_data: List[Tuple[str, List[Optional[float]]]] = []
    all_y: List[float] = []
    for yc in resolved_y:
        vals = [_try_float(r.get(yc)) for r in rows]
        for v in vals:
            if v is not None:
                all_y.append(v)
        if any(v is not None for v in vals):
            series_data.append((yc, vals))
    if not series_data or not all_y:
        raise ValueError("No finite numeric data points found")

    xmin, xmax = min(x_vals), max(x_vals)
    if xmin == xmax:
        xmin -= 0.5
        xmax += 0.5
    ymin_raw, ymax_raw = min(all_y), max(all_y)
    y_ticks = _nice_ticks(ymin_raw, ymax_raw, 5)
    ymin, ymax = min(ymin_raw, y_ticks[0]), max(ymax_raw, y_ticks[-1])
    if ymin == ymax:
        ymin -= 1.0
        ymax += 1.0

    pad_left = 62
    pad_right = 24
    pad_top = 44 if title else 24
    pad_bottom = 52 if len(series_data) == 1 else 66
    pw = max(40, w - pad_left - pad_right)
    ph = max(40, h - pad_top - pad_bottom)

    def sx(xv: float) -> float:
        return pad_left + ((xv - xmin) / (xmax - xmin)) * pw

    def sy(yv: float) -> float:
        return pad_top + ph - ((yv - ymin) / (ymax - ymin)) * ph

    parts = [_svg_open(w, h)]
    if title:
        parts.append(
            f'<text x="{w / 2:.1f}" y="26" text-anchor="middle" fill="#f8fafc" '
            f'font-size="15" font-weight="600" font-family="system-ui,sans-serif">{_esc(title)}</text>'
        )

    for yt in y_ticks:
        yp = sy(yt)
        parts.append(f'<line x1="{pad_left}" y1="{yp:.2f}" x2="{pad_left + pw}" y2="{yp:.2f}" stroke="#1e293b" stroke-width="1"/>')
        parts.append(
            f'<text x="{pad_left - 8}" y="{yp + 4:.2f}" text-anchor="end" fill="#94a3b8" '
            f'font-size="11" font-family="ui-monospace,monospace">{_esc(_fmt_num(yt, 3))}</text>'
        )

    n_xticks = min(len(rows), 6)
    tick_indices = sorted({round(i * (len(rows) - 1) / max(1, n_xticks - 1)) for i in range(n_xticks)}) if len(rows) > 1 else [0]
    for idx in tick_indices:
        xp = sx(x_vals[idx])
        parts.append(f'<line x1="{xp:.2f}" y1="{pad_top + ph}" x2="{xp:.2f}" y2="{pad_top + ph + 5}" stroke="#64748b" stroke-width="1"/>')
        lbl = x_labels[idx]
        if len(lbl) > 12:
            lbl = lbl[:11] + "…"
        parts.append(
            f'<text x="{xp:.2f}" y="{pad_top + ph + 18}" text-anchor="middle" fill="#94a3b8" '
            f'font-size="11" font-family="ui-monospace,monospace">{_esc(lbl)}</text>'
        )

    parts.append(f'<line x1="{pad_left}" y1="{pad_top}" x2="{pad_left}" y2="{pad_top + ph}" stroke="#64748b" stroke-width="1.2"/>')
    parts.append(f'<line x1="{pad_left}" y1="{pad_top + ph}" x2="{pad_left + pw}" y2="{pad_top + ph}" stroke="#64748b" stroke-width="1.2"/>')

    if resolved_x is not None:
        parts.append(
            f'<text x="{pad_left + pw / 2:.1f}" y="{h - 24 if len(series_data) > 1 else h - 10}" '
            f'text-anchor="middle" fill="#cbd5e1" font-size="11" font-family="system-ui,sans-serif">{_esc(resolved_x)}</text>'
        )

    for s_idx, (name, vals) in enumerate(series_data):
        color = _SERIES_PALETTE[s_idx % len(_SERIES_PALETTE)]
        segments: List[List[str]] = []
        cur_seg: List[str] = []
        for xv, yv in zip(x_vals, vals):
            if yv is None:
                if cur_seg:
                    segments.append(cur_seg)
                    cur_seg = []
                continue
            cur_seg.append(f"{sx(xv):.2f},{sy(yv):.2f}")
        if cur_seg:
            segments.append(cur_seg)
        for seg in segments:
            if len(seg) >= 2:
                parts.append(
                    f'<polyline fill="none" stroke="{color}" stroke-width="2" '
                    f'stroke-linejoin="round" stroke-linecap="round" points="{" ".join(seg)}"/>'
                )
        if len(rows) <= 60:
            for xv, yv, xl in zip(x_vals, vals, x_labels):
                if yv is None:
                    continue
                parts.append(
                    f'<circle cx="{sx(xv):.2f}" cy="{sy(yv):.2f}" r="3" fill="{color}">'
                    f"<title>{_esc(name)} ({_esc(xl)}): {_esc(_fmt_num(yv, 4))}</title></circle>"
                )

    if len(series_data) >= 1:
        lx = pad_left
        ly = h - 10
        for s_idx, (name, _vals) in enumerate(series_data):
            color = _SERIES_PALETTE[s_idx % len(_SERIES_PALETTE)]
            parts.append(f'<rect x="{lx}" y="{ly - 9}" width="10" height="10" rx="2" fill="{color}"/>')
            parts.append(
                f'<text x="{lx + 14}" y="{ly}" fill="#cbd5e1" font-size="11" '
                f'font-family="system-ui,sans-serif">{_esc(name)}</text>'
            )
            lx += 28 + min(140, len(name) * 7)
            if lx > w - 80:
                break

    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 2. #323 BibTeX / RIS / CSL-JSON / Citation Formatter
# ---------------------------------------------------------------------------

_BIB_TYPE_TO_CSL = {
    "article": "article-journal",
    "book": "book",
    "inproceedings": "paper-conference",
    "conference": "paper-conference",
    "incollection": "chapter",
    "inbook": "chapter",
    "phdthesis": "thesis",
    "mastersthesis": "thesis",
    "techreport": "report",
    "misc": "document",
    "online": "webpage",
}

_RIS_TYPE_TO_BIB = {
    "JOUR": "article",
    "BOOK": "book",
    "CHAP": "incollection",
    "CONF": "inproceedings",
    "CPAPER": "inproceedings",
    "THES": "phdthesis",
    "RPRT": "techreport",
    "ELEC": "online",
    "GEN": "misc",
}


def _clean_bib_value(val: str) -> str:
    s = re.sub(r"\s+", " ", val.strip())
    s = s.replace(r"\&", "&").replace(r"\%", "%").replace(r"\_", "_")
    if s.startswith("{") and s.endswith("}"):
        s = s[1:-1]
    s = re.sub(r"[{}]", "", s)
    return s.strip()


def _split_bibtex_authors(raw: str) -> List[str]:
    authors: List[str] = []
    depth = 0
    buf: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
        elif depth == 0 and raw[i : i + 5].lower() == " and ":
            part = _clean_bib_value("".join(buf))
            if part:
                authors.append(part)
            buf = []
            i += 5
        else:
            buf.append(ch)
            i += 1
    tail = _clean_bib_value("".join(buf))
    if tail:
        authors.append(tail)
    return authors


def parse_bibtex(text: str) -> List[Dict[str, Any]]:
    """Parse BibTeX entries into normalized bibliography dicts."""
    entries: List[Dict[str, Any]] = []
    macros: Dict[str, str] = {}
    i = 0
    n = len(text)

    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        m = re.match(r"@([A-Za-z]+)\s*([{(])", text[at:])
        if not m:
            i = at + 1
            continue
        entry_type = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        pos = at + m.end()
        depth = 1
        in_quotes = False
        body_start = pos
        while pos < n and depth > 0:
            ch = text[pos]
            if ch == "\\" and pos + 1 < n:
                pos += 2
                continue
            if ch == '"':
                in_quotes = not in_quotes
            elif not in_quotes:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
            pos += 1
        body = text[body_start : pos - 1]
        i = pos

        if entry_type in ("comment", "preamble"):
            continue
        if entry_type == "string":
            sm = re.match(r"\s*([A-Za-z0-9_:-]+)\s*=\s*(.+)\s*", body, re.DOTALL)
            if sm:
                macros[sm.group(1).lower()] = _clean_bib_value(sm.group(2).strip().strip('"'))
            continue

        comma = body.find(",")
        if comma == -1:
            key = body.strip()
            fields_raw = ""
        else:
            key = body[:comma].strip()
            fields_raw = body[comma + 1 :]

        fields: Dict[str, str] = {}
        fp = 0
        fn = len(fields_raw)
        while fp < fn:
            while fp < fn and fields_raw[fp] in " \t\r\n,":
                fp += 1
            if fp >= fn:
                break
            eq = fields_raw.find("=", fp)
            if eq == -1:
                break
            fname = fields_raw[fp:eq].strip().lower()
            fp = eq + 1
            while fp < fn and fields_raw[fp] in " \t\r\n":
                fp += 1
            if fp >= fn:
                break
            if fields_raw[fp] == "{":
                d = 1
                vs = fp + 1
                fp += 1
                while fp < fn and d > 0:
                    if fields_raw[fp] == "\\" and fp + 1 < fn:
                        fp += 2
                        continue
                    if fields_raw[fp] == "{":
                        d += 1
                    elif fields_raw[fp] == "}":
                        d -= 1
                    fp += 1
                raw_val = fields_raw[vs : fp - 1]
            elif fields_raw[fp] == '"':
                vs = fp + 1
                fp += 1
                while fp < fn:
                    if fields_raw[fp] == "\\" and fp + 1 < fn:
                        fp += 2
                        continue
                    if fields_raw[fp] == '"':
                        break
                    fp += 1
                raw_val = fields_raw[vs:fp]
                fp += 1
            else:
                vs = fp
                while fp < fn and fields_raw[fp] not in ",\r\n":
                    fp += 1
                token = fields_raw[vs:fp].strip()
                raw_val = macros.get(token.lower(), token)
            if fname:
                fields[fname] = _clean_bib_value(raw_val)

        authors = _split_bibtex_authors(fields.get("author", "")) if "author" in fields else []
        year_m = re.search(r"(\d{4})", fields.get("year", ""))
        entries.append(
            {
                "type": entry_type,
                "id": key,
                "title": fields.get("title", ""),
                "authors": authors,
                "year": year_m.group(1) if year_m else fields.get("year", ""),
                "journal": fields.get("journal", ""),
                "booktitle": fields.get("booktitle", ""),
                "volume": fields.get("volume", ""),
                "issue": fields.get("number", fields.get("issue", "")),
                "pages": fields.get("pages", "").replace("--", "-"),
                "doi": fields.get("doi", ""),
                "url": fields.get("url", ""),
                "publisher": fields.get("publisher", ""),
                "fields": fields,
            }
        )
    return entries


def parse_ris(text: str) -> List[Dict[str, Any]]:
    """Parse RIS bibliography records into normalized dicts."""
    entries: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None

    def _finalize(rec: Dict[str, Any]) -> Dict[str, Any]:
        sp = str(rec.pop("_sp", "")).strip()
        ep = str(rec.pop("_ep", "")).strip()
        if sp and ep:
            rec["pages"] = f"{sp}-{ep}"
        elif sp:
            rec["pages"] = sp
        if not rec.get("id"):
            rec["id"] = f"ris-{len(entries) + 1}"
        return rec

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = re.match(r"^([A-Z0-9]{2})\s{0,2}-\s?(.*)$", raw_line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            if cur is not None:
                entries.append(_finalize(cur))
            cur = {
                "type": _RIS_TYPE_TO_BIB.get(val.upper(), "misc"),
                "id": "",
                "title": "",
                "authors": [],
                "year": "",
                "journal": "",
                "booktitle": "",
                "volume": "",
                "issue": "",
                "pages": "",
                "doi": "",
                "url": "",
                "publisher": "",
                "keywords": [],
                "abstract": "",
                "fields": {"ty": val},
            }
            continue
        if cur is None:
            continue
        if tag == "ER":
            entries.append(_finalize(cur))
            cur = None
            continue
        if tag in ("AU", "A1"):
            cur["authors"].append(val)
        elif tag in ("TI", "T1"):
            cur["title"] = val
        elif tag in ("JO", "JF", "T2", "JA"):
            if not cur["journal"]:
                cur["journal"] = val
        elif tag in ("PY", "Y1"):
            ym = re.search(r"(\d{4})", val)
            cur["year"] = ym.group(1) if ym else val
        elif tag == "VL":
            cur["volume"] = val
        elif tag == "IS":
            cur["issue"] = val
        elif tag == "SP":
            cur["_sp"] = val
        elif tag == "EP":
            cur["_ep"] = val
        elif tag == "DO":
            cur["doi"] = val
        elif tag in ("UR", "L1"):
            if not cur["url"]:
                cur["url"] = val
        elif tag == "PB":
            cur["publisher"] = val
        elif tag == "AB":
            cur["abstract"] = val
        elif tag == "KW":
            cur["keywords"].append(val)
        elif tag == "ID":
            cur["id"] = val
        cur["fields"][tag.lower()] = val

    if cur is not None:
        entries.append(_finalize(cur))
    return entries


def _author_to_csl(author: str) -> Dict[str, str]:
    s = author.strip()
    if "," in s:
        family, given = [p.strip() for p in s.split(",", 1)]
        return {"family": family, "given": given}
    parts = s.split()
    if len(parts) >= 2:
        return {"family": parts[-1], "given": " ".join(parts[:-1])}
    return {"literal": s}


def _author_family_given(author: str) -> Tuple[str, str]:
    parsed = _author_to_csl(author)
    if "family" in parsed:
        return parsed["family"], parsed.get("given", "")
    return parsed["literal"], ""


def export_csl_json(entries: Sequence[Mapping[str, Any]]) -> str:
    """Export normalized bibliography entries as a CSL-JSON array string."""
    items: List[Dict[str, Any]] = []
    for idx, entry in enumerate(entries, start=1):
        etype = str(entry.get("type", "misc")).lower()
        csl: Dict[str, Any] = {
            "id": str(entry.get("id") or f"ref-{idx}"),
            "type": _BIB_TYPE_TO_CSL.get(etype, "document"),
        }
        if entry.get("title"):
            csl["title"] = str(entry["title"])
        authors = entry.get("authors") or []
        if isinstance(authors, list) and authors:
            csl["author"] = [_author_to_csl(str(a)) for a in authors]
        year_s = str(entry.get("year") or "")
        ym = re.search(r"(\d{4})", year_s)
        if ym:
            csl["issued"] = {"date-parts": [[int(ym.group(1))]]}
        container = entry.get("journal") or entry.get("booktitle")
        if container:
            csl["container-title"] = str(container)
        for src_k, dst_k in (
            ("volume", "volume"),
            ("issue", "issue"),
            ("pages", "page"),
            ("doi", "DOI"),
            ("url", "URL"),
            ("publisher", "publisher"),
        ):
            if entry.get(src_k):
                csl[dst_k] = str(entry[src_k])
        items.append(csl)
    return json.dumps(items, indent=2, ensure_ascii=False)


def format_citation(entry: Mapping[str, Any], style: str = "apa") -> str:
    """Format a normalized bibliography entry as APA, MLA, IEEE, Chicago, or BibTeX."""
    st = style.strip().lower()
    authors = [str(a) for a in (entry.get("authors") or [])]
    title = str(entry.get("title") or "Untitled").strip()
    year = str(entry.get("year") or "n.d.").strip()
    container = str(entry.get("journal") or entry.get("booktitle") or "").strip()
    volume = str(entry.get("volume") or "").strip()
    issue = str(entry.get("issue") or "").strip()
    pages = str(entry.get("pages") or "").strip()
    doi = str(entry.get("doi") or "").strip()
    publisher = str(entry.get("publisher") or "").strip()

    def _initials(given: str) -> str:
        return " ".join(f"{p[0].upper()}." for p in given.split() if p)

    if st == "apa":
        fmt_authors: List[str] = []
        for a in authors:
            fam, giv = _author_family_given(a)
            fmt_authors.append(f"{fam}, {_initials(giv)}" if giv else fam)
        if len(fmt_authors) > 1:
            auth_str = ", ".join(fmt_authors[:-1]) + ", & " + fmt_authors[-1]
        elif fmt_authors:
            auth_str = fmt_authors[0]
        else:
            auth_str = "Anonymous"
        pieces = [f"{auth_str} ({year}). {title}."]
        if container:
            venue = container
            if volume:
                venue += f", {volume}" + (f"({issue})" if issue else "")
            if pages:
                venue += f", {pages}"
            pieces.append(f"{venue}.")
        elif publisher:
            pieces.append(f"{publisher}.")
        if doi:
            pieces.append(f"https://doi.org/{doi}")
        return " ".join(pieces)

    if st == "mla":
        if not authors:
            auth_str = "Anonymous"
        elif len(authors) == 1:
            fam, giv = _author_family_given(authors[0])
            auth_str = f"{fam}, {giv}" if giv else fam
        elif len(authors) == 2:
            f1, g1 = _author_family_given(authors[0])
            f2, g2 = _author_family_given(authors[1])
            auth_str = f"{f1}, {g1}, and {g2} {f2}".replace(" ,", ",").strip()
        else:
            f1, g1 = _author_family_given(authors[0])
            auth_str = f"{f1}, {g1}, et al." if g1 else f"{f1}, et al."
        parts = [f'{auth_str}. "{title}."']
        if container:
            v = container
            if volume:
                v += f", vol. {volume}"
            if issue:
                v += f", no. {issue}"
            if year and year != "n.d.":
                v += f", {year}"
            if pages:
                v += f", pp. {pages}"
            parts.append(f"{v}.")
        elif publisher:
            parts.append(f"{publisher}, {year}.")
        if doi:
            parts.append(f"doi:{doi}.")
        return " ".join(parts)

    if st == "ieee":
        fmt_ieee: List[str] = []
        for a in authors:
            fam, giv = _author_family_given(a)
            fmt_ieee.append(f"{_initials(giv)} {fam}".strip())
        auth_str = ", ".join(fmt_ieee) if fmt_ieee else "Anonymous"
        parts = [f'{auth_str}, "{title},"']
        if container:
            parts.append(f"{container},")
        if volume:
            parts.append(f"vol. {volume},")
        if issue:
            parts.append(f"no. {issue},")
        if pages:
            parts.append(f"pp. {pages},")
        parts.append(f"{year}.")
        if doi:
            parts.append(f"doi: {doi}.")
        return " ".join(parts)

    if st == "chicago":
        if not authors:
            auth_str = "Anonymous"
        else:
            f1, g1 = _author_family_given(authors[0])
            rest = []
            for a in authors[1:]:
                fr, gr = _author_family_given(a)
                rest.append(f"{gr} {fr}".strip())
            lead = f"{f1}, {g1}" if g1 else f1
            auth_str = ", ".join([lead, *rest[:-1]]) + f", and {rest[-1]}" if rest else lead
        parts = [f'{auth_str}. {year}. "{title}."']
        if container:
            v = container
            if volume:
                v += f" {volume}" + (f", no. {issue}" if issue else "")
            if pages:
                v += f": {pages}"
            parts.append(f"{v}.")
        elif publisher:
            parts.append(f"{publisher}.")
        if doi:
            parts.append(f"https://doi.org/{doi}.")
        return " ".join(parts)

    if st == "bibtex":
        etype = str(entry.get("type") or "misc").lower()
        eid = str(entry.get("id") or "ref")
        lines = [f"@{etype}{{{eid},"]
        if authors:
            lines.append(f"  author = {{{' and '.join(authors)}}},")
        lines.append(f"  title = {{{title}}},")
        if container:
            field = "booktitle" if etype in ("inproceedings", "conference") else "journal"
            lines.append(f"  {field} = {{{container}}},")
        if year and year != "n.d.":
            lines.append(f"  year = {{{year}}},")
        if volume:
            lines.append(f"  volume = {{{volume}}},")
        if issue:
            lines.append(f"  number = {{{issue}}},")
        if pages:
            lines.append(f"  pages = {{{pages}}},")
        if doi:
            lines.append(f"  doi = {{{doi}}},")
        if publisher:
            lines.append(f"  publisher = {{{publisher}}},")
        lines.append("}")
        return "\n".join(lines)

    raise ValueError(f"Unsupported citation style: {style}")


# ---------------------------------------------------------------------------
# 3. #324 Read-only SQLite Inspector
# ---------------------------------------------------------------------------

_SAFE_READ_PRAGMAS = frozenset(
    {"table_info", "table_xinfo", "journal_mode", "page_size", "page_count", "user_version", "index_list", "foreign_key_list"}
)


def _quote_sqlite_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _json_safe_cell(val: Any) -> Any:
    if isinstance(val, (bytes, bytearray)):
        raw = bytes(val)
        return {"__blob__": True, "length": len(raw), "preview_hex": raw[:16].hex()}
    return val


def _readonly_authorizer(action: int, arg1: Optional[str], _arg2: Optional[str], _db: Optional[str], _trigger: Optional[str]) -> int:
    if action in (sqlite3.SQLITE_READ, sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and (arg1 or "").lower() in _SAFE_READ_PRAGMAS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def inspect_sqlite_readonly(db_path: Union[str, os.PathLike[str]], max_rows: int = 50) -> Dict[str, Any]:
    """Inspect a SQLite database strictly in read-only URI mode (mode=ro)."""
    if max_rows < 0:
        raise ValueError("max_rows must be >= 0")
    limit = _clamp_int(max_rows, 0, 1000)
    resolved = Path(db_path).resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"SQLite file not found: {resolved}")
    if not resolved.is_file():
        raise ValueError(f"Not a regular file: {resolved}")

    uri = f"{resolved.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=True)
    try:
        conn.execute("PRAGMA query_only = ON;")
        journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0])
        page_size = int(conn.execute("PRAGMA page_size;").fetchone()[0])
        page_count = int(conn.execute("PRAGMA page_count;").fetchone()[0])
        conn.set_authorizer(_readonly_authorizer)

        objects = conn.execute(
            "SELECT name, type, sql FROM sqlite_master "
            "WHERE type IN ('table', 'view') ORDER BY type, name;"
        ).fetchall()

        tables: List[Dict[str, Any]] = []
        for obj_name, obj_type, obj_sql in objects:
            qname = _quote_sqlite_ident(str(obj_name))
            cols_raw = conn.execute(f"PRAGMA table_info({qname});").fetchall()
            columns = [
                {
                    "cid": int(c[0]),
                    "name": str(c[1]),
                    "type": str(c[2]),
                    "notnull": bool(c[3]),
                    "default": c[4],
                    "pk": int(c[5]),
                }
                for c in cols_raw
            ]
            row_count: Optional[int]
            sample_rows: List[List[Any]] = []
            try:
                row_count = int(conn.execute(f"SELECT COUNT(*) FROM {qname};").fetchone()[0])
                if limit > 0:
                    raw_rows = conn.execute(f"SELECT * FROM {qname} LIMIT {limit};").fetchall()
                    sample_rows = [[_json_safe_cell(cell) for cell in r] for r in raw_rows]
            except sqlite3.Error:
                row_count = None
                sample_rows = []

            tables.append(
                {
                    "name": str(obj_name),
                    "type": str(obj_type),
                    "sql": str(obj_sql or ""),
                    "columns": columns,
                    "row_count": row_count,
                    "sample_rows": sample_rows,
                }
            )
        return {
            "path": str(resolved),
            "uri": uri,
            "readonly": True,
            "file_size_bytes": resolved.stat().st_size,
            "journal_mode": journal_mode,
            "page_size": page_size,
            "page_count": page_count,
            "table_count": len(tables),
            "tables": tables,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. #325 SI Unit Converter & Dimensional Analysis
# ---------------------------------------------------------------------------

DimVec = Tuple[int, int, int, int, int, int, int]
_DIM_NAMES: Tuple[str, ...] = ("M", "L", "T", "I", "Theta", "N", "J")
_BASE_SYMBOLS: Tuple[str, ...] = ("kg", "m", "s", "A", "K", "mol", "cd")
_ZERO_DIM: DimVec = (0, 0, 0, 0, 0, 0, 0)

_UNIT_TABLE: Dict[str, Tuple[float, DimVec]] = {
    "1": (1.0, _ZERO_DIM),
    "dimensionless": (1.0, _ZERO_DIM),
    "rad": (1.0, _ZERO_DIM),
    "deg": (math.pi / 180.0, _ZERO_DIM),
    "%": (0.01, _ZERO_DIM),
    "pct": (0.01, _ZERO_DIM),
    # Mass (M)
    "kg": (1.0, (1, 0, 0, 0, 0, 0, 0)),
    "g": (1e-3, (1, 0, 0, 0, 0, 0, 0)),
    "t": (1e3, (1, 0, 0, 0, 0, 0, 0)),
    "tonne": (1e3, (1, 0, 0, 0, 0, 0, 0)),
    "lb": (0.45359237, (1, 0, 0, 0, 0, 0, 0)),
    "oz": (0.028349523125, (1, 0, 0, 0, 0, 0, 0)),
    "slug": (14.593902937, (1, 0, 0, 0, 0, 0, 0)),
    # Length (L)
    "m": (1.0, (0, 1, 0, 0, 0, 0, 0)),
    "in": (0.0254, (0, 1, 0, 0, 0, 0, 0)),
    "ft": (0.3048, (0, 1, 0, 0, 0, 0, 0)),
    "yd": (0.9144, (0, 1, 0, 0, 0, 0, 0)),
    "mi": (1609.344, (0, 1, 0, 0, 0, 0, 0)),
    "nmi": (1852.0, (0, 1, 0, 0, 0, 0, 0)),
    "angstrom": (1e-10, (0, 1, 0, 0, 0, 0, 0)),
    "Å": (1e-10, (0, 1, 0, 0, 0, 0, 0)),
    "au": (1.495978707e11, (0, 1, 0, 0, 0, 0, 0)),
    # Time (T)
    "s": (1.0, (0, 0, 1, 0, 0, 0, 0)),
    "min": (60.0, (0, 0, 1, 0, 0, 0, 0)),
    "h": (3600.0, (0, 0, 1, 0, 0, 0, 0)),
    "hr": (3600.0, (0, 0, 1, 0, 0, 0, 0)),
    "d": (86400.0, (0, 0, 1, 0, 0, 0, 0)),
    "day": (86400.0, (0, 0, 1, 0, 0, 0, 0)),
    "wk": (604800.0, (0, 0, 1, 0, 0, 0, 0)),
    "yr": (31557600.0, (0, 0, 1, 0, 0, 0, 0)),
    # Electric current (I)
    "A": (1.0, (0, 0, 0, 1, 0, 0, 0)),
    # Temperature (Theta)
    "K": (1.0, (0, 0, 0, 0, 1, 0, 0)),
    # Amount (N)
    "mol": (1.0, (0, 0, 0, 0, 0, 1, 0)),
    # Luminous intensity (J)
    "cd": (1.0, (0, 0, 0, 0, 0, 0, 1)),
    # Volume
    "L": (1e-3, (0, 3, 0, 0, 0, 0, 0)),
    "l": (1e-3, (0, 3, 0, 0, 0, 0, 0)),
    "gal": (3.785411784e-3, (0, 3, 0, 0, 0, 0, 0)),
    # Speed aliases
    "mph": (1609.344 / 3600.0, (0, 1, -1, 0, 0, 0, 0)),
    "kph": (1000.0 / 3600.0, (0, 1, -1, 0, 0, 0, 0)),
    "kt": (1852.0 / 3600.0, (0, 1, -1, 0, 0, 0, 0)),
    "knot": (1852.0 / 3600.0, (0, 1, -1, 0, 0, 0, 0)),
    # Derived SI
    "Hz": (1.0, (0, 0, -1, 0, 0, 0, 0)),
    "Bq": (1.0, (0, 0, -1, 0, 0, 0, 0)),
    "N": (1.0, (1, 1, -2, 0, 0, 0, 0)),
    "lbf": (4.4482216152605, (1, 1, -2, 0, 0, 0, 0)),
    "Pa": (1.0, (1, -1, -2, 0, 0, 0, 0)),
    "bar": (1e5, (1, -1, -2, 0, 0, 0, 0)),
    "atm": (101325.0, (1, -1, -2, 0, 0, 0, 0)),
    "psi": (6894.757293168, (1, -1, -2, 0, 0, 0, 0)),
    "torr": (101325.0 / 760.0, (1, -1, -2, 0, 0, 0, 0)),
    "mmHg": (133.322387415, (1, -1, -2, 0, 0, 0, 0)),
    "J": (1.0, (1, 2, -2, 0, 0, 0, 0)),
    "cal": (4.184, (1, 2, -2, 0, 0, 0, 0)),
    "kcal": (4184.0, (1, 2, -2, 0, 0, 0, 0)),
    "Wh": (3600.0, (1, 2, -2, 0, 0, 0, 0)),
    "kWh": (3.6e6, (1, 2, -2, 0, 0, 0, 0)),
    "eV": (1.602176634e-19, (1, 2, -2, 0, 0, 0, 0)),
    "W": (1.0, (1, 2, -3, 0, 0, 0, 0)),
    "hp": (745.6998715822702, (1, 2, -3, 0, 0, 0, 0)),
    "C": (1.0, (0, 0, 1, 1, 0, 0, 0)),
    "V": (1.0, (1, 2, -3, -1, 0, 0, 0)),
    "F": (1.0, (-1, -2, 4, 2, 0, 0, 0)),
    "ohm": (1.0, (1, 2, -3, -2, 0, 0, 0)),
    "Ohm": (1.0, (1, 2, -3, -2, 0, 0, 0)),
    "Ω": (1.0, (1, 2, -3, -2, 0, 0, 0)),
    "S": (1.0, (-1, -2, 3, 2, 0, 0, 0)),
    "Wb": (1.0, (1, 2, -2, -1, 0, 0, 0)),
    "T": (1.0, (1, 0, -2, -1, 0, 0, 0)),
    "H": (1.0, (1, 2, -2, -2, 0, 0, 0)),
}

_PREFIXABLE_UNITS = frozenset(
    {"g", "m", "s", "A", "K", "mol", "cd", "L", "l", "Hz", "Bq", "N", "Pa", "bar", "J", "W", "Wh", "eV", "C", "V", "F", "ohm", "Ohm", "Ω", "S", "Wb", "T", "H"}
)

_SI_PREFIXES: Tuple[Tuple[str, float], ...] = (
    ("da", 1e1),
    ("Y", 1e24),
    ("Z", 1e21),
    ("E", 1e18),
    ("P", 1e15),
    ("T", 1e12),
    ("G", 1e9),
    ("M", 1e6),
    ("k", 1e3),
    ("h", 1e2),
    ("d", 1e-1),
    ("c", 1e-2),
    ("m", 1e-3),
    ("u", 1e-6),
    ("µ", 1e-6),
    ("μ", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
    ("a", 1e-18),
    ("z", 1e-21),
    ("y", 1e-24),
)

_DIM_QUANTITY_NAMES: Dict[DimVec, str] = {
    _ZERO_DIM: "dimensionless",
    (1, 0, 0, 0, 0, 0, 0): "mass",
    (0, 1, 0, 0, 0, 0, 0): "length",
    (0, 2, 0, 0, 0, 0, 0): "area",
    (0, 3, 0, 0, 0, 0, 0): "volume",
    (0, 0, 1, 0, 0, 0, 0): "time",
    (0, 0, -1, 0, 0, 0, 0): "frequency",
    (0, 1, -1, 0, 0, 0, 0): "velocity",
    (0, 1, -2, 0, 0, 0, 0): "acceleration",
    (1, -3, 0, 0, 0, 0, 0): "density",
    (1, 1, -1, 0, 0, 0, 0): "momentum",
    (1, 1, -2, 0, 0, 0, 0): "force",
    (1, -1, -2, 0, 0, 0, 0): "pressure",
    (1, 2, -2, 0, 0, 0, 0): "energy",
    (1, 2, -3, 0, 0, 0, 0): "power",
    (1, -1, -1, 0, 0, 0, 0): "dynamic_viscosity",
    (0, 0, 0, 1, 0, 0, 0): "electric_current",
    (0, 0, 1, 1, 0, 0, 0): "electric_charge",
    (1, 2, -3, -1, 0, 0, 0): "voltage",
    (1, 2, -3, -2, 0, 0, 0): "resistance",
    (-1, -2, 4, 2, 0, 0, 0): "capacitance",
    (1, 2, -2, -2, 0, 0, 0): "inductance",
    (1, 2, -2, -1, 0, 0, 0): "magnetic_flux",
    (1, 0, -2, -1, 0, 0, 0): "magnetic_flux_density",
    (0, 0, 0, 0, 1, 0, 0): "temperature",
    (0, 0, 0, 0, 0, 1, 0): "amount_of_substance",
    (0, 0, 0, 0, 0, 0, 1): "luminous_intensity",
    (1, 1, -3, 0, -1, 0, 0): "thermal_conductivity",
    (0, 2, -2, 0, -1, 0, 0): "specific_heat_capacity",
}

_TEMP_ALIASES: Dict[str, str] = {
    "K": "K",
    "C": "C",
    "degC": "C",
    "°C": "C",
    "F": "F",
    "degF": "F",
    "°F": "F",
}


def _dim_add(a: DimVec, b: DimVec) -> DimVec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3], a[4] + b[4], a[5] + b[5], a[6] + b[6])


def _dim_sub(a: DimVec, b: DimVec) -> DimVec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2], a[3] - b[3], a[4] - b[4], a[5] - b[5], a[6] - b[6])


def _dim_mul_scalar(a: DimVec, k: int) -> DimVec:
    return (a[0] * k, a[1] * k, a[2] * k, a[3] * k, a[4] * k, a[5] * k, a[6] * k)


def _format_si_base(dim: DimVec) -> str:
    pos = []
    for sym, exp in zip(_BASE_SYMBOLS, dim):
        if exp == 1:
            pos.append(sym)
        elif exp != 0:
            pos.append(f"{sym}^{exp}")
    return "*".join(pos) if pos else "1"


def _resolve_single_unit(symbol: str) -> Tuple[float, DimVec]:
    if symbol in _UNIT_TABLE:
        return _UNIT_TABLE[symbol]
    for prefix, mult in _SI_PREFIXES:
        if symbol.startswith(prefix) and len(symbol) > len(prefix):
            base = symbol[len(prefix) :]
            if base in _PREFIXABLE_UNITS and base in _UNIT_TABLE:
                base_scale, base_dim = _UNIT_TABLE[base]
                return (base_scale * mult, base_dim)
    raise ValueError(f"Unknown unit: {symbol}")


def _parse_unit_expr(expr: str) -> Tuple[float, DimVec]:
    s = expr.strip().replace("^-", "^NEG").replace("**-", "^NEG")
    if not s:
        raise ValueError("Unit expression is empty")
    raw_tokens: List[Tuple[str, str]] = []
    pos = 0
    while pos < len(s):
        m = re.match(r"\s*(\*\*|\^|\*|·|/|\(|\)|NEG[0-9]+|[0-9]+(?:\.[0-9]+)?|[A-Za-zµμΩÅ°%]+)\s*", s[pos:])
        if not m:
            raise ValueError(f"Invalid syntax in unit expression near {s[pos:]!r}")
        tok = m.group(1)
        pos += m.end()
        if tok in ("*", "·"):
            raw_tokens.append(("OP", "*"))
        elif tok == "/":
            raw_tokens.append(("OP", "/"))
        elif tok in ("^", "**"):
            raw_tokens.append(("POW", "^"))
        elif tok in ("(", ")"):
            raw_tokens.append((tok, tok))
        elif tok.startswith("NEG"):
            raw_tokens.append(("INT", "-" + tok[3:]))
        elif re.fullmatch(r"[0-9]+", tok):
            raw_tokens.append(("INT", tok))
        elif re.fullmatch(r"[0-9]+\.[0-9]+", tok):
            raw_tokens.append(("FLOAT", tok))
        else:
            raw_tokens.append(("UNIT", tok))

    idx = 0

    def _peek() -> Optional[Tuple[str, str]]:
        return raw_tokens[idx] if idx < len(raw_tokens) else None

    def _consume() -> Tuple[str, str]:
        nonlocal idx
        t = raw_tokens[idx]
        idx += 1
        return t

    def _parse_product() -> Tuple[float, DimVec]:
        scale, dim = _parse_power()
        while True:
            nxt = _peek()
            if nxt is None:
                break
            if nxt[0] == "OP":
                op = _consume()[1]
                rscale, rdim = _parse_power()
                if op == "*":
                    scale *= rscale
                    dim = _dim_add(dim, rdim)
                else:
                    if rscale == 0:
                        raise ValueError("Division by zero in unit expression")
                    scale /= rscale
                    dim = _dim_sub(dim, rdim)
            elif nxt[0] in ("UNIT", "(", "INT", "FLOAT"):
                rscale, rdim = _parse_power()
                scale *= rscale
                dim = _dim_add(dim, rdim)
            else:
                break
        return scale, dim

    def _parse_power() -> Tuple[float, DimVec]:
        scale, dim = _parse_atom()
        nxt = _peek()
        if nxt is not None and nxt[0] == "POW":
            _consume()
            etok = _peek()
            if etok is None or etok[0] != "INT":
                raise ValueError("Unit exponent must be an integer")
            exp = int(_consume()[1])
            if abs(exp) > 12:
                raise ValueError("Unit exponent out of supported range")
            scale = scale ** exp
            dim = _dim_mul_scalar(dim, exp)
        return scale, dim

    def _parse_atom() -> Tuple[float, DimVec]:
        tok = _peek()
        if tok is None:
            raise ValueError("Unexpected end of unit expression")
        kind, val = _consume()
        if kind == "(":
            res = _parse_product()
            end = _peek()
            if end is None or end[0] != ")":
                raise ValueError("Unbalanced parentheses in unit expression")
            _consume()
            return res
        if kind == "UNIT":
            return _resolve_single_unit(val)
        if kind in ("INT", "FLOAT"):
            return (float(val), _ZERO_DIM)
        raise ValueError(f"Unexpected token in unit expression: {val!r}")

    result = _parse_product()
    if idx != len(raw_tokens):
        raise ValueError(f"Unexpected trailing token: {raw_tokens[idx][1]!r}")
    return result


def convert_si_unit(value: float, src_unit: str, dst_unit: str) -> float:
    """Convert a scalar value between compatible SI/derived/engineering units."""
    val = _require_finite_real(value, "value")
    src = src_unit.strip()
    dst = dst_unit.strip()
    if not src or not dst:
        raise ValueError("src_unit and dst_unit must be non-empty")

    if src in _TEMP_ALIASES and dst in _TEMP_ALIASES:
        ts, td = _TEMP_ALIASES[src], _TEMP_ALIASES[dst]
        if ts == "K":
            kelvin = val
        elif ts == "C":
            kelvin = val + 273.15
        else:
            kelvin = (val - 32.0) * (5.0 / 9.0) + 273.15
        if td == "K":
            return kelvin
        if td == "C":
            return kelvin - 273.15
        return (kelvin - 273.15) * (9.0 / 5.0) + 32.0

    src_scale, src_dim = _parse_unit_expr(src)
    dst_scale, dst_dim = _parse_unit_expr(dst)
    if src_dim != dst_dim:
        raise ValueError(
            f"Incompatible unit dimensions: {src!r} [{_format_si_base(src_dim)}] "
            f"vs {dst!r} [{_format_si_base(dst_dim)}]"
        )
    return val * src_scale / dst_scale


def dimensional_analysis(expr: str) -> Dict[str, Any]:
    """Compute SI base dimensions, scale factor, and physical quantity for a unit expression or equation."""
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError("expr must be a non-empty string")
    if "=" in expr:
        sides = expr.split("=")
        if len(sides) != 2:
            raise ValueError("Dimensional equation must contain exactly one '='")
        ls, ld = _parse_unit_expr(sides[0])
        rs, rd = _parse_unit_expr(sides[1])
        dim = ld
        scale = ls
        is_eq = True
        consistent: Optional[bool] = ld == rd
        rhs_info: Optional[Dict[str, Any]] = {
            "scale": rs,
            "dimensions": dict(zip(_DIM_NAMES, rd)),
            "si_base_unit": _format_si_base(rd),
            "quantity": _DIM_QUANTITY_NAMES.get(rd, "derived"),
        }
    else:
        scale, dim = _parse_unit_expr(expr)
        is_eq = False
        consistent = None
        rhs_info = None

    return {
        "expression": expr.strip(),
        "scale": scale,
        "dimensions": dict(zip(_DIM_NAMES, dim)),
        "vector": list(dim),
        "si_base_unit": _format_si_base(dim),
        "quantity": _DIM_QUANTITY_NAMES.get(dim, "derived"),
        "is_dimensionless": dim == _ZERO_DIM,
        "equation": is_eq,
        "consistent": consistent,
        "rhs": rhs_info,
    }


# ---------------------------------------------------------------------------
# 5. #326 Jupyter Notebook (.ipynb) -> Safe HTML Renderer
# ---------------------------------------------------------------------------


def _inline_md_safe(raw: str) -> str:
    """Escape raw text first, then apply safe inline markdown formatting."""
    placeholders: List[str] = []

    def _stash(fragment: str) -> str:
        idx = len(placeholders)
        placeholders.append(fragment)
        return f"\x00PH{idx}\x00"

    def _repl_code(m: re.Match[str]) -> str:
        return _stash(f"<code>{_esc(m.group(1))}</code>")

    tmp = re.sub(r"`([^`\n]+)`", _repl_code, raw)
    esc = _esc(tmp)

    def _repl_link(m: re.Match[str]) -> str:
        label = m.group(1)
        href_raw = html.unescape(m.group(2))
        safe = _sanitize_href(href_raw)
        if safe is None:
            return label
        return f'<a href="{_esc(safe)}" rel="noopener noreferrer">{label}</a>'

    esc = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _repl_link, esc)
    esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", esc)

    for idx, frag in enumerate(placeholders):
        esc = esc.replace(f"\x00PH{idx}\x00", frag)
    return esc


def _markdown_to_safe_html(md_text: str) -> str:
    lines = md_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: List[str] = []
    in_fence = False
    fence_buf: List[str] = []
    in_ul = False
    in_ol = False

    def _close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    for line in lines:
        if line.strip().startswith("```"):
            _close_lists()
            if not in_fence:
                in_fence = True
                fence_buf = []
            else:
                out.append(f"<pre><code>{_esc(chr(10).join(fence_buf))}</code></pre>")
                in_fence = False
            continue
        if in_fence:
            fence_buf.append(line)
            continue

        stripped = line.strip()
        if not stripped:
            _close_lists()
            continue

        hm = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if hm:
            _close_lists()
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{_inline_md_safe(hm.group(2))}</h{lvl}>")
            continue

        if stripped.startswith(">"):
            _close_lists()
            out.append(f"<blockquote>{_inline_md_safe(stripped.lstrip('>').strip())}</blockquote>")
            continue

        ulm = re.match(r"^[-*+]\s+(.*)$", stripped)
        if ulm:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline_md_safe(ulm.group(1))}</li>")
            continue

        olm = re.match(r"^\d+\.\s+(.*)$", stripped)
        if olm:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{_inline_md_safe(olm.group(1))}</li>")
            continue

        _close_lists()
        out.append(f"<p>{_inline_md_safe(line)}</p>")

    if in_fence:
        out.append(f"<pre><code>{_esc(chr(10).join(fence_buf))}</code></pre>")
    _close_lists()
    return "\n".join(out)


def _join_ipynb_source(src: Any) -> str:
    if isinstance(src, list):
        return "".join(str(x) for x in src)
    return str(src or "")


def render_ipynb_to_html(ipynb_json: Union[str, bytes, Mapping[str, Any]]) -> str:
    """Render a Jupyter .ipynb notebook into strict-CSP, XSS-safe static HTML."""
    nb: Any
    if isinstance(ipynb_json, (str, bytes)):
        try:
            nb = json.loads(ipynb_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid notebook JSON: {exc}") from exc
    elif isinstance(ipynb_json, Mapping):
        nb = dict(ipynb_json)
    else:
        raise ValueError("ipynb_json must be a JSON string, bytes, or dict")

    if not isinstance(nb, dict) or not isinstance(nb.get("cells"), list):
        raise ValueError("Notebook JSON must contain a 'cells' list")

    raw_meta = nb.get("metadata")
    meta: Mapping[str, Any] = raw_meta if isinstance(raw_meta, Mapping) else {}
    raw_ks = meta.get("kernelspec")
    ks: Mapping[str, Any] = raw_ks if isinstance(raw_ks, Mapping) else {}
    kernel_name = str(ks.get("display_name") or ks.get("name") or "unknown")
    title = str(meta.get("title") or "Jupyter Notebook")

    parts = [
        f'<header class="nb-header"><h1>{_esc(title)}</h1>'
        f'<div class="nb-meta">Kernel: {_esc(kernel_name)} · Cells: {len(nb["cells"])}</div></header>'
    ]

    for idx, cell in enumerate(nb["cells"], start=1):
        if not isinstance(cell, Mapping):
            continue
        ctype = str(cell.get("cell_type") or "raw")
        src = _join_ipynb_source(cell.get("source"))
        if ctype == "markdown":
            parts.append(f'<section class="cell cell-md" data-cell="{idx}">{_markdown_to_safe_html(src)}</section>')
        elif ctype == "code":
            ec = cell.get("execution_count")
            badge = f"[{_esc(ec)}]" if ec is not None else "[ ]"
            cell_html = [
                f'<section class="cell cell-code" data-cell="{idx}">',
                f'<div class="cell-prompt">{badge}</div>',
                f'<pre class="code-src"><code>{_esc(src)}</code></pre>',
            ]
            raw_outputs = cell.get("outputs")
            outputs: List[Any] = raw_outputs if isinstance(raw_outputs, list) else []
            for out in outputs:
                if not isinstance(out, Mapping):
                    continue
                otype = str(out.get("output_type") or "")
                if otype == "stream":
                    sname = _esc(out.get("name") or "stdout")
                    stext = _join_ipynb_source(out.get("text"))
                    cell_html.append(f'<pre class="out out-stream out-{sname}">{_esc(stext)}</pre>')
                elif otype in ("execute_result", "display_data"):
                    raw_data = out.get("data")
                    data: Mapping[str, Any] = raw_data if isinstance(raw_data, Mapping) else {}
                    rendered_any = False
                    for img_mime in ("image/png", "image/jpeg", "image/webp"):
                        if img_mime in data:
                            raw_b64 = _join_ipynb_source(data[img_mime]).strip()
                            if _SAFE_BASE64_RE.fullmatch(raw_b64) and len(raw_b64) <= 2_000_000:
                                compact_b64 = re.sub(r"\s+", "", raw_b64)
                                try:
                                    base64.b64decode(compact_b64, validate=True)
                                    cell_html.append(
                                        f'<div class="out out-img"><img alt="notebook output" '
                                        f'src="data:{img_mime};base64,{compact_b64}"></div>'
                                    )
                                    rendered_any = True
                                except ValueError:
                                    pass
                                break
                    if not rendered_any and "text/plain" in data:
                        cell_html.append(f'<pre class="out out-text">{_esc(_join_ipynb_source(data["text/plain"]))}</pre>')
                        rendered_any = True
                    if "text/html" in data and not rendered_any:
                        # Escape raw HTML outputs completely to prevent script execution.
                        cell_html.append(
                            f'<pre class="out out-html-escaped">{_esc(_join_ipynb_source(data["text/html"]))}</pre>'
                        )
                        rendered_any = True
                    if "image/svg+xml" in data and not rendered_any:
                        cell_html.append(
                            f'<pre class="out out-svg-escaped">{_esc(_join_ipynb_source(data["image/svg+xml"]))}</pre>'
                        )
                elif otype == "error":
                    ename = _esc(out.get("ename") or "Error")
                    evalue = _esc(out.get("evalue") or "")
                    raw_tb = out.get("traceback")
                    tb: List[Any] = raw_tb if isinstance(raw_tb, list) else []
                    tb_clean = _ANSI_RE.sub("", "\n".join(str(line) for line in tb))
                    cell_html.append(
                        f'<pre class="out out-error"><strong>{ename}: {evalue}</strong>\n{_esc(tb_clean)}</pre>'
                    )
            cell_html.append("</section>")
            parts.append("".join(cell_html))
        else:
            parts.append(f'<section class="cell cell-raw" data-cell="{idx}"><pre>{_esc(src)}</pre></section>')

    css = (
        ".nb-header{border-bottom:1px solid #334155;padding-bottom:12px;margin-bottom:20px;}"
        ".nb-meta{color:#94a3b8;font-size:13px;}"
        ".cell{margin:14px 0;padding:12px 16px;border-radius:8px;background:#111827;border:1px solid #1f2937;}"
        ".cell-prompt{color:#38bdf8;font-family:ui-monospace,monospace;font-size:12px;margin-bottom:6px;}"
        ".out-error{border-color:#ef4444;color:#fca5a5;}"
        ".out-img img{max-width:100%;height:auto;border-radius:4px;background:#fff;}"
        "blockquote{border-left:3px solid #38bdf8;margin:8px 0;padding-left:12px;color:#cbd5e1;}"
    )
    return _wrap_html_doc(title, "\n".join(parts), css)


# ---------------------------------------------------------------------------
# 6. #327 RFC Text -> HTML Renderer (auto TOC, anchors, cross-ref links)
# ---------------------------------------------------------------------------

_RFC_SEC_RE = re.compile(r"^(\d+(?:\.\d+)*)\.\s+([A-Za-z0-9][^\n]{1,120})$")
_RFC_SPECIAL_SEC_RE = re.compile(
    r"^(Abstract|Status of This Memo|Copyright Notice|Appendix\s+[A-Z]\..{1,100}|References|Normative References|Informative References)$"
)


def _slug_section(num_or_title: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", num_or_title.strip().lower()).strip("-")
    return f"sec-{slug or 'item'}"


def render_rfc_to_html(rfc_text: str) -> str:
    """Render plain-text RFC document to strict-CSP HTML with auto TOC and cross-ref links."""
    if not isinstance(rfc_text, str):
        raise ValueError("rfc_text must be a string")
    lines = rfc_text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n").split("\n")

    rfc_num_m = re.search(r"\b(?:Request for Comments|RFC)\s*:?\s*(\d{1,5})\b", rfc_text, re.IGNORECASE)
    doc_title = f"RFC {rfc_num_m.group(1)}" if rfc_num_m else "RFC Document"

    toc: List[Tuple[str, str, int]] = []
    heading_anchors: Dict[str, str] = {}
    section_map: Dict[str, str] = {}

    for idx, line in enumerate(lines):
        stripped = line.strip()
        m_num = _RFC_SEC_RE.match(stripped)
        if m_num and not line.startswith("   "):
            sec_no, sec_title = m_num.group(1), m_num.group(2).strip()
            anchor = _slug_section(sec_no)
            level = min(4, 2 + sec_no.count("."))
            toc.append((anchor, f"{sec_no}. {sec_title}", level))
            heading_anchors[str(idx)] = anchor
            section_map[sec_no] = anchor
            continue
        if _RFC_SPECIAL_SEC_RE.match(stripped) and not line.startswith("   "):
            anchor = _slug_section(stripped)
            toc.append((anchor, stripped, 2))
            heading_anchors[str(idx)] = anchor

    def _linkify_rfc_line(raw_line: str) -> str:
        esc = _esc(raw_line)
        esc = re.sub(
            r"\bRFC\s*(\d{1,5})\b",
            lambda m: (
                f'<a href="https://www.rfc-editor.org/rfc/rfc{m.group(1)}" '
                f'rel="noopener noreferrer">RFC {m.group(1)}</a>'
            ),
            esc,
        )

        def _repl_sec(m: re.Match[str]) -> str:
            sec_no = m.group(1)
            anc = section_map.get(sec_no)
            if anc:
                return f'<a href="#{anc}">Section {sec_no}</a>'
            return m.group(0)

        esc = re.sub(r"\bSection\s+(\d+(?:\.\d+)*)\b", _repl_sec, esc)
        return esc

    body_parts: List[str] = [f"<h1>{_esc(doc_title)}</h1>"]
    if toc:
        toc_items = [
            f'<li class="toc-l{lvl}"><a href="#{_esc(anc)}">{_esc(label)}</a></li>'
            for anc, label, lvl in toc
        ]
        body_parts.append(f'<nav class="toc" aria-label="Table of Contents"><h2>Table of Contents</h2><ul>{"".join(toc_items)}</ul></nav>')

    body_parts.append('<article class="rfc-body">')
    pre_buf: List[str] = []

    def _flush_pre() -> None:
        if pre_buf:
            joined = "\n".join(_linkify_rfc_line(x) for x in pre_buf)
            body_parts.append(f"<pre>{joined}</pre>")
            pre_buf.clear()

    for idx, line in enumerate(lines):
        anc = heading_anchors.get(str(idx))
        if anc is not None:
            _flush_pre()
            lvl = 2 + line.strip().split(" ", 1)[0].count(".") if _RFC_SEC_RE.match(line.strip()) else 2
            lvl = min(4, lvl)
            body_parts.append(f'<h{lvl} id="{_esc(anc)}">{_linkify_rfc_line(line.strip())}</h{lvl}>')
        else:
            pre_buf.append(line)
    _flush_pre()
    body_parts.append("</article>")

    css = (
        ".toc{background:#1e293b;border:1px solid #334155;border-radius:8px;padding:14px 20px;margin-bottom:20px;}"
        ".toc ul{list-style:none;padding-left:0;margin:0;}"
        ".toc li{margin:4px 0;}.toc-l3{padding-left:18px;}.toc-l4{padding-left:36px;}"
        ".rfc-body pre{white-space:pre-wrap;word-break:break-word;margin:8px 0;font-size:13px;}"
    )
    return _wrap_html_doc(doc_title, "\n".join(body_parts), css)


# ---------------------------------------------------------------------------
# 7. #328 Chemistry: MOL V2000 Parser, SVG Renderer, Basic SMILES Validator
# ---------------------------------------------------------------------------

_V2000_CHG_MAP = {0: 0, 1: 3, 2: 2, 3: 1, 4: 0, 5: -1, 6: -2, 7: -3}
_CPK_COLORS: Dict[str, str] = {
    "C": "#cbd5e1",
    "H": "#94a3b8",
    "O": "#ef4444",
    "N": "#3b82f6",
    "S": "#eab308",
    "P": "#f97316",
    "F": "#22c55e",
    "Cl": "#16a34a",
    "Br": "#b91c1c",
    "I": "#9333ea",
}


def _hill_formula(elements: Sequence[str]) -> str:
    counts = collections.Counter(elements)
    if not counts:
        return ""
    parts: List[str] = []
    if "C" in counts:
        n = counts.pop("C")
        parts.append(f"C{n if n > 1 else ''}")
        if "H" in counts:
            nh = counts.pop("H")
            parts.append(f"H{nh if nh > 1 else ''}")
    for el in sorted(counts):
        n = counts[el]
        parts.append(f"{el}{n if n > 1 else ''}")
    return "".join(parts)


def parse_mol_v2000(mol_text: str) -> Dict[str, Any]:
    """Parse an MDL Molfile V2000 block into atoms, bonds, and Hill formula."""
    if not isinstance(mol_text, str):
        raise ValueError("mol_text must be a string")
    lines = mol_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) < 4:
        raise ValueError("MOL V2000 input requires at least 4 header/counts lines")

    title = lines[0].strip()
    program = lines[1].strip()
    comment = lines[2].strip()
    counts_line = lines[3]
    if "V3000" in counts_line:
        raise ValueError("Only V2000 MOL format is supported")
    if "V2000" not in counts_line:
        raise ValueError("Missing V2000 version tag in counts line")
    try:
        n_atoms = int(counts_line[0:3].strip())
        n_bonds = int(counts_line[3:6].strip())
    except ValueError as exc:
        raise ValueError("Invalid atom/bond counts in MOL V2000 header") from exc

    if n_atoms < 0 or n_bonds < 0 or n_atoms > 10_000 or n_bonds > 20_000:
        raise ValueError("MOL V2000 atom/bond counts out of range")
    if len(lines) < 4 + n_atoms + n_bonds:
        raise ValueError("MOL V2000 input is truncated before declared atoms/bonds")

    atoms: List[Dict[str, Any]] = []
    for i in range(n_atoms):
        line = lines[4 + i]
        if len(line) < 34:
            raise ValueError(f"Malformed atom line {i + 1}")
        try:
            x = float(line[0:10].strip())
            y = float(line[10:20].strip())
            z = float(line[20:30].strip())
        except ValueError as exc:
            raise ValueError(f"Invalid atom coordinates on line {i + 1}") from exc
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            raise ValueError(f"Non-finite coordinates on atom {i + 1}")
        symbol = line[31:34].strip()
        if not symbol:
            raise ValueError(f"Missing element symbol on atom {i + 1}")
        chg_code = int(line[36:39].strip()) if len(line) >= 39 and line[36:39].strip() else 0
        atoms.append({"index": i, "element": symbol, "x": x, "y": y, "z": z, "charge": _V2000_CHG_MAP.get(chg_code, 0)})

    bonds: List[Dict[str, Any]] = []
    for j in range(n_bonds):
        line = lines[4 + n_atoms + j]
        if len(line) < 9:
            raise ValueError(f"Malformed bond line {j + 1}")
        try:
            a1 = int(line[0:3].strip()) - 1
            a2 = int(line[3:6].strip()) - 1
            order = int(line[6:9].strip())
        except ValueError as exc:
            raise ValueError(f"Invalid bond fields on line {j + 1}") from exc
        if not (0 <= a1 < n_atoms and 0 <= a2 < n_atoms):
            raise ValueError(f"Bond {j + 1} references out-of-range atom index")
        stereo = int(line[9:12].strip()) if len(line) >= 12 and line[9:12].strip() else 0
        bonds.append({"a1": a1, "a2": a2, "order": order, "stereo": stereo})

    for line in lines[4 + n_atoms + n_bonds :]:
        if line.startswith("M  CHG"):
            parts = line[6:].split()
            if parts:
                try:
                    cnt = int(parts[0])
                    for k in range(cnt):
                        ai = int(parts[1 + 2 * k]) - 1
                        cv = int(parts[2 + 2 * k])
                        if 0 <= ai < n_atoms:
                            atoms[ai]["charge"] = cv
                except (ValueError, IndexError):
                    pass

    return {
        "title": title,
        "program": program,
        "comment": comment,
        "version": "V2000",
        "atoms": atoms,
        "bonds": bonds,
        "atom_count": n_atoms,
        "bond_count": n_bonds,
        "formula": _hill_formula([a["element"] for a in atoms]),
    }


def render_mol_to_svg(mol_data: Mapping[str, Any], *, width: int = 480, height: int = 360) -> str:
    """Render a parsed MOL V2000 dict as a 2D skeletal SVG."""
    w = _clamp_int(width, 160, 4096)
    h = _clamp_int(height, 120, 4096)
    atoms = list(mol_data.get("atoms") or [])
    bonds = list(mol_data.get("bonds") or [])
    if not atoms:
        raise ValueError("mol_data contains no atoms")

    xs = [float(a["x"]) for a in atoms]
    ys = [float(a["y"]) for a in atoms]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    dx = max_x - min_x or 1.0
    dy = max_y - min_y or 1.0
    pad = 48
    scale = min((w - 2 * pad) / dx, (h - 2 * pad - 20) / dy)
    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0

    def proj(ax: float, ay: float) -> Tuple[float, float]:
        return (w / 2.0 + (ax - cx) * scale, (h - 14) / 2.0 - (ay - cy) * scale)

    pts = [proj(float(a["x"]), float(a["y"])) for a in atoms]
    parts = [_svg_open(w, h)]

    for b in bonds:
        x1, y1 = pts[int(b["a1"])]
        x2, y2 = pts[int(b["a2"])]
        vx, vy = x2 - x1, y2 - y1
        blen = math.hypot(vx, vy) or 1.0
        nx, ny = -vy / blen, vx / blen
        order = int(b.get("order", 1))
        if order == 2:
            for off in (-2.5, 2.5):
                parts.append(
                    f'<line x1="{x1 + nx * off:.2f}" y1="{y1 + ny * off:.2f}" '
                    f'x2="{x2 + nx * off:.2f}" y2="{y2 + ny * off:.2f}" stroke="#cbd5e1" stroke-width="1.8"/>'
                )
        elif order == 3:
            for off in (-3.6, 0.0, 3.6):
                parts.append(
                    f'<line x1="{x1 + nx * off:.2f}" y1="{y1 + ny * off:.2f}" '
                    f'x2="{x2 + nx * off:.2f}" y2="{y2 + ny * off:.2f}" stroke="#cbd5e1" stroke-width="1.6"/>'
                )
        elif order == 4:
            parts.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#94a3b8" stroke-width="1.8"/>')
            parts.append(
                f'<line x1="{x1 + nx * 3:.2f}" y1="{y1 + ny * 3:.2f}" '
                f'x2="{x2 + nx * 3:.2f}" y2="{y2 + ny * 3:.2f}" stroke="#94a3b8" stroke-width="1.4" stroke-dasharray="4 3"/>'
            )
        else:
            parts.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#cbd5e1" stroke-width="2"/>')

    for atom, (px, py) in zip(atoms, pts):
        el = str(atom.get("element", "?"))
        chg = int(atom.get("charge", 0))
        color = _CPK_COLORS.get(el, "#f8fafc")
        if el != "C" or chg != 0 or len(atoms) == 1:
            lbl = el
            if chg > 0:
                lbl += f"+{chg if chg > 1 else ''}"
            elif chg < 0:
                lbl += f"{chg if chg < -1 else '-'}"
            parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="11" fill="#0f172a"/>')
            parts.append(
                f'<text x="{px:.2f}" y="{py + 4:.2f}" text-anchor="middle" fill="{color}" '
                f'font-size="13" font-weight="600" font-family="ui-monospace,monospace">{_esc(lbl)}</text>'
            )

    footer = " — ".join(x for x in (str(mol_data.get("title") or ""), str(mol_data.get("formula") or "")) if x)
    if footer:
        parts.append(
            f'<text x="{w / 2:.1f}" y="{h - 10}" text-anchor="middle" fill="#94a3b8" '
            f'font-size="12" font-family="system-ui,sans-serif">{_esc(footer)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


_SMILES_ORGANIC = frozenset({"B", "C", "N", "O", "P", "S", "F", "I"})
_SMILES_TWO = frozenset({"Cl", "Br"})
_SMILES_AROM = frozenset({"b", "c", "n", "o", "p", "s"})
_SMILES_BONDS = frozenset({"-", "=", "#", ":", "/", "\\"})
_SMILES_BRACKET_RE = re.compile(
    r"^\d{0,3}(?:[A-Z][a-z]?|[bcnops\*])(?:@@?)?(?:H\d*)?(?:[+-]+\d*)?(?::\d+)?$"
)


def validate_basic_smiles(smiles: str) -> Dict[str, Any]:
    """Validate basic SMILES syntax (atoms, bonds, branches, brackets, ring closures)."""
    errors: List[str] = []
    if not isinstance(smiles, str) or not smiles:
        return {
            "valid": False,
            "smiles": str(smiles) if smiles is not None else "",
            "errors": ["SMILES string must be non-empty"],
            "atom_count": 0,
            "ring_count": 0,
            "formula_estimate": {},
            "has_aromatic": False,
        }
    if any(ch.isspace() or ord(ch) < 32 for ch in smiles):
        errors.append("SMILES must not contain whitespace or control characters")

    i = 0
    n = len(smiles)
    depth = 0
    open_rings: Dict[str, int] = {}
    ring_count = 0
    atom_count = 0
    formula: collections.Counter[str] = collections.Counter()
    has_aromatic = False
    prev_kind = "START"  # START, ATOM, BOND, OPEN, CLOSE, DOT

    while i < n:
        ch = smiles[i]
        if ch == "[":
            end = smiles.find("]", i + 1)
            if end == -1:
                errors.append(f"Unclosed bracket atom at index {i}")
                break
            inner = smiles[i + 1 : end]
            if not _SMILES_BRACKET_RE.match(inner):
                errors.append(f"Invalid bracket atom '[{inner}]' at index {i}")
            else:
                em = re.search(r"([A-Z][a-z]?|[bcnops])", inner)
                if em:
                    sym = em.group(1)
                    if sym.islower():
                        has_aromatic = True
                    formula[sym.capitalize()] += 1
                atom_count += 1
            prev_kind = "ATOM"
            i = end + 1
        elif smiles[i : i + 2] in _SMILES_TWO:
            sym = smiles[i : i + 2]
            formula[sym] += 1
            atom_count += 1
            prev_kind = "ATOM"
            i += 2
        elif ch in _SMILES_ORGANIC:
            formula[ch] += 1
            atom_count += 1
            prev_kind = "ATOM"
            i += 1
        elif ch in _SMILES_AROM:
            has_aromatic = True
            formula[ch.upper()] += 1
            atom_count += 1
            prev_kind = "ATOM"
            i += 1
        elif ch == "*":
            atom_count += 1
            prev_kind = "ATOM"
            i += 1
        elif ch in _SMILES_BONDS:
            if prev_kind not in ("ATOM", "CLOSE"):
                errors.append(f"Bond '{ch}' at index {i} is missing a preceding atom")
            prev_kind = "BOND"
            i += 1
        elif ch == "(":
            if prev_kind not in ("ATOM", "CLOSE"):
                errors.append(f"Branch '(' at index {i} must follow an atom")
            depth += 1
            prev_kind = "OPEN"
            i += 1
        elif ch == ")":
            if depth == 0:
                errors.append(f"Unmatched ')' at index {i}")
            elif prev_kind in ("START", "OPEN", "BOND", "DOT"):
                errors.append(f"Empty or trailing-bond branch before ')' at index {i}")
            depth = max(0, depth - 1)
            prev_kind = "CLOSE"
            i += 1
        elif ch == ".":
            if prev_kind in ("START", "DOT", "BOND", "OPEN"):
                errors.append(f"Invalid disconnected component '.' at index {i}")
            prev_kind = "DOT"
            i += 1
        elif ch.isdigit() or ch == "%":
            if prev_kind not in ("ATOM", "CLOSE"):
                errors.append(f"Ring closure at index {i} must follow an atom")
            if ch == "%":
                if i + 2 >= n or not smiles[i + 1 : i + 3].isdigit():
                    errors.append(f"Invalid two-digit ring closure at index {i}")
                    i += 1
                    continue
                rid = smiles[i + 1 : i + 3]
                i += 3
            else:
                rid = ch
                i += 1
            if rid in open_rings:
                del open_rings[rid]
                ring_count += 1
            else:
                open_rings[rid] = i
        else:
            errors.append(f"Unexpected character '{ch}' at index {i}")
            i += 1

    if depth != 0:
        errors.append("Unbalanced parentheses")
    if prev_kind in ("BOND", "DOT"):
        errors.append("SMILES cannot end with a bond or '.'")
    if open_rings:
        errors.append(f"Unclosed ring closure(s): {', '.join(sorted(open_rings))}")
    if atom_count == 0:
        errors.append("SMILES contains no atoms")

    return {
        "valid": len(errors) == 0,
        "smiles": smiles,
        "errors": errors,
        "atom_count": atom_count,
        "ring_count": ring_count,
        "formula_estimate": dict(sorted(formula.items())),
        "has_aromatic": has_aromatic,
    }


# ---------------------------------------------------------------------------
# 8. #329 PDB Structure Inspector & 2D Projection SVG
# ---------------------------------------------------------------------------


def inspect_pdb_structure(pdb_text: str) -> Dict[str, Any]:
    """Parse ATOM/HETATM/HEADER/HELIX/SHEET records from PDB format text."""
    if not isinstance(pdb_text, str) or not pdb_text.strip():
        raise ValueError("pdb_text must be a non-empty string")

    header = ""
    title_parts: List[str] = []
    atoms: List[Dict[str, Any]] = []
    chains: Dict[str, set[Tuple[int, str]]] = collections.defaultdict(set)
    ca_trace: Dict[str, List[Tuple[float, float, float]]] = collections.defaultdict(list)
    elements: collections.Counter[str] = collections.Counter()
    helix_count = 0
    sheet_count = 0
    model_count = 0

    for line in pdb_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        rec = line[0:6].strip()
        if rec == "HEADER":
            header = line[10:].strip()
        elif rec == "TITLE":
            title_parts.append(line[10:].strip())
        elif rec == "HELIX":
            helix_count += 1
        elif rec == "SHEET":
            sheet_count += 1
        elif rec == "MODEL":
            model_count += 1
        elif rec in ("ATOM", "HETATM"):
            if len(line) < 54:
                continue
            try:
                serial = int(line[6:11].strip())
                x = float(line[30:38].strip())
                y = float(line[38:46].strip())
                z = float(line[46:54].strip())
            except ValueError:
                continue
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                continue
            atom_name = line[12:16].strip()
            res_name = line[17:20].strip()
            chain = line[21:22].strip() or "_"
            try:
                res_seq = int(line[22:26].strip()) if line[22:26].strip() else 0
            except ValueError:
                res_seq = 0
            occ = _try_float(line[54:60]) if len(line) >= 60 else None
            bfac = _try_float(line[60:66]) if len(line) >= 66 else None
            el = line[76:78].strip() if len(line) >= 78 else ""
            if not el:
                m = re.search(r"[A-Za-z]", atom_name)
                el = m.group(0).upper() if m else "X"
            atoms.append(
                {
                    "record": rec,
                    "serial": serial,
                    "name": atom_name,
                    "res_name": res_name,
                    "chain": chain,
                    "res_seq": res_seq,
                    "x": x,
                    "y": y,
                    "z": z,
                    "occupancy": occ,
                    "temp_factor": bfac,
                    "element": el,
                }
            )
            elements[el] += 1
            if rec == "ATOM":
                chains[chain].add((res_seq, res_name))
                if atom_name == "CA":
                    ca_trace[chain].append((x, y, z))

    if not atoms:
        raise ValueError("No valid ATOM/HETATM records found in PDB input")

    xs = [a["x"] for a in atoms]
    ys = [a["y"] for a in atoms]
    zs = [a["z"] for a in atoms]
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)
    cz = sum(zs) / len(zs)
    rg = math.sqrt(sum((a["x"] - cx) ** 2 + (a["y"] - cy) ** 2 + (a["z"] - cz) ** 2 for a in atoms) / len(atoms))

    return {
        "header": header,
        "title": " ".join(title_parts).strip(),
        "atom_count": sum(1 for a in atoms if a["record"] == "ATOM"),
        "hetatm_count": sum(1 for a in atoms if a["record"] == "HETATM"),
        "model_count": model_count or 1,
        "helix_count": helix_count,
        "sheet_count": sheet_count,
        "chains": sorted(chains.keys()),
        "residue_counts": {ch: len(rs) for ch, rs in sorted(chains.items())},
        "elements": dict(sorted(elements.items())),
        "bounds": {
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
            "center": [cx, cy, cz],
        },
        "radius_of_gyration": rg,
        "ca_trace": {ch: pts for ch, pts in sorted(ca_trace.items())},
        "atoms": atoms,
    }


def render_pdb_projection_svg(
    pdb_data: Mapping[str, Any],
    *,
    plane: str = "xy",
    width: int = 520,
    height: int = 400,
) -> str:
    """Render an orthographic 2D projection (xy/xz/yz) of a parsed PDB structure as SVG."""
    pl = plane.lower()
    axis_map = {"xy": ("x", "y", "z"), "xz": ("x", "z", "y"), "yz": ("y", "z", "x")}
    if pl not in axis_map:
        raise ValueError("plane must be one of 'xy', 'xz', 'yz'")
    ax_u, ax_v, ax_d = axis_map[pl]
    idx_map = {"x": 0, "y": 1, "z": 2}

    atoms = list(pdb_data.get("atoms") or [])
    if not atoms:
        raise ValueError("pdb_data contains no atoms")

    w = _clamp_int(width, 200, 4096)
    h = _clamp_int(height, 160, 4096)
    us = [float(a[ax_u]) for a in atoms]
    vs = [float(a[ax_v]) for a in atoms]
    min_u, max_u = min(us), max(us)
    min_v, max_v = min(vs), max(vs)
    du = max_u - min_u or 1.0
    dv = max_v - min_v or 1.0
    pad = 42
    scale = min((w - 2 * pad) / du, (h - 2 * pad - 20) / dv)
    cu = (min_u + max_u) / 2.0
    cv = (min_v + max_v) / 2.0

    def proj(u: float, v: float) -> Tuple[float, float]:
        return (w / 2.0 + (u - cu) * scale, (h + 12) / 2.0 - (v - cv) * scale)

    chains = sorted({str(a.get("chain", "_")) for a in atoms})
    chain_color = {ch: _SERIES_PALETTE[i % len(_SERIES_PALETTE)] for i, ch in enumerate(chains)}

    parts = [_svg_open(w, h)]
    title = str(pdb_data.get("title") or pdb_data.get("header") or "PDB Projection")
    parts.append(
        f'<text x="{w / 2:.1f}" y="22" text-anchor="middle" fill="#f8fafc" '
        f'font-size="13" font-weight="600" font-family="system-ui,sans-serif">{_esc(title)} ({pl.upper()})</text>'
    )

    ca_trace = pdb_data.get("ca_trace") or {}
    if isinstance(ca_trace, Mapping):
        iu, iv = idx_map[ax_u], idx_map[ax_v]
        for ch, pts_3d in ca_trace.items():
            if isinstance(pts_3d, list) and len(pts_3d) >= 2:
                poly = " ".join(f"{proj(float(p[iu]), float(p[iv]))[0]:.2f},{proj(float(p[iu]), float(p[iv]))[1]:.2f}" for p in pts_3d)
                parts.append(
                    f'<polyline fill="none" stroke="{chain_color.get(str(ch), "#38bdf8")}" '
                    f'stroke-width="2" stroke-opacity="0.7" points="{poly}"/>'
                )

    for a in sorted(atoms, key=lambda item: float(item[ax_d])):
        px, py = proj(float(a[ax_u]), float(a[ax_v]))
        is_het = a.get("record") == "HETATM"
        col = "#f43f5e" if is_het else chain_color.get(str(a.get("chain", "_")), "#38bdf8")
        rad = 4.2 if is_het else 2.8
        parts.append(
            f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{rad}" fill="{col}" fill-opacity="0.88">'
            f'<title>{_esc(a.get("record"))} {_esc(a.get("res_name"))}{_esc(a.get("res_seq"))} '
            f'{_esc(a.get("name"))} (chain {_esc(a.get("chain"))})</title></circle>'
        )

    parts.append(
        f'<text x="14" y="{h - 10}" fill="#94a3b8" font-size="11" '
        f'font-family="ui-monospace,monospace">atoms={len(atoms)} chains={_esc(",".join(chains))}</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 9. #330 Text / JSON / Python AST Diff
# ---------------------------------------------------------------------------


def diff_texts(
    left: str,
    right: str,
    *,
    context: int = 3,
    fromfile: str = "left",
    tofile: str = "right",
) -> Dict[str, Any]:
    """Produce a unified text diff and line-level statistics."""
    left_lines = left.replace("\r\n", "\n").splitlines()
    right_lines = right.replace("\r\n", "\n").splitlines()
    udiff = list(difflib.unified_diff(left_lines, right_lines, fromfile=fromfile, tofile=tofile, lineterm="", n=context))
    added = sum(1 for ln in udiff if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in udiff if ln.startswith("-") and not ln.startswith("---"))
    ratio = difflib.SequenceMatcher(None, left_lines, right_lines).ratio()
    unchanged = sum(b.size for b in difflib.SequenceMatcher(None, left_lines, right_lines).get_matching_blocks())
    return {
        "unified_diff": "\n".join(udiff),
        "added": added,
        "removed": removed,
        "unchanged": unchanged,
        "similarity": ratio,
        "equal": left_lines == right_lines,
    }


def _json_ptr_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _diff_json_rec(left: Any, right: Any, path: str, out: List[Dict[str, Any]]) -> None:
    if type(left) is not type(right):
        out.append({"op": "replace", "path": path, "old": left, "new": right})
        return
    if isinstance(left, dict):
        keys = sorted(set(left.keys()) | set(right.keys()), key=str)
        for k in keys:
            child = f"{path}/{_json_ptr_escape(str(k))}"
            if k not in left:
                out.append({"op": "add", "path": child, "old": None, "new": right[k]})
            elif k not in right:
                out.append({"op": "remove", "path": child, "old": left[k], "new": None})
            else:
                _diff_json_rec(left[k], right[k], child, out)
        return
    if isinstance(left, list):
        common = min(len(left), len(right))
        for i in range(common):
            _diff_json_rec(left[i], right[i], f"{path}/{i}", out)
        for i in range(common, len(right)):
            out.append({"op": "add", "path": f"{path}/{i}", "old": None, "new": right[i]})
        for i in range(common, len(left)):
            out.append({"op": "remove", "path": f"{path}/{i}", "old": left[i], "new": None})
        return
    if left != right:
        out.append({"op": "replace", "path": path, "old": left, "new": right})


def diff_json_objects(left: Any, right: Any) -> Dict[str, Any]:
    """Structurally diff two JSON-compatible Python objects using RFC 6902-style paths."""
    changes: List[Dict[str, Any]] = []
    _diff_json_rec(left, right, "", changes)
    added = sum(1 for c in changes if c["op"] == "add")
    removed = sum(1 for c in changes if c["op"] == "remove")
    replaced = sum(1 for c in changes if c["op"] == "replace")
    return {
        "equal": len(changes) == 0,
        "changes": changes,
        "added": added,
        "removed": removed,
        "replaced": replaced,
    }


def _collect_ast_symbols(tree: ast.AST) -> Tuple[Dict[str, str], Dict[str, str], set[str]]:
    funcs: Dict[str, str] = {}
    classes: Dict[str, str] = {}
    imports: set[str] = set()

    def _walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qname = f"{prefix}.{child.name}" if prefix else child.name
                funcs[qname] = ast.dump(child, include_attributes=False)
                _walk(child, qname)
            elif isinstance(child, ast.ClassDef):
                qname = f"{prefix}.{child.name}" if prefix else child.name
                classes[qname] = ast.dump(child, include_attributes=False)
                _walk(child, qname)
            elif isinstance(child, ast.Import):
                for alias in child.names:
                    imports.add(f"import {alias.name}" + (f" as {alias.asname}" if alias.asname else ""))
            elif isinstance(child, ast.ImportFrom):
                mod = "." * child.level + (child.module or "")
                for alias in child.names:
                    imports.add(f"from {mod} import {alias.name}" + (f" as {alias.asname}" if alias.asname else ""))
            else:
                _walk(child, prefix)

    _walk(tree, "")
    return funcs, classes, imports


def diff_python_ast(left_src: str, right_src: str) -> Dict[str, Any]:
    """Compare two Python source strings structurally by AST (ignoring formatting/comments)."""
    left_tree = ast.parse(left_src)
    right_tree = ast.parse(right_src)
    ldump = ast.dump(left_tree, include_attributes=False)
    rdump = ast.dump(right_tree, include_attributes=False)
    lf, lc, li = _collect_ast_symbols(left_tree)
    rf, rc, ri = _collect_ast_symbols(right_tree)

    pretty_left = ast.dump(left_tree, indent=2).splitlines()
    pretty_right = ast.dump(right_tree, indent=2).splitlines()
    sdiff = "\n".join(difflib.unified_diff(pretty_left, pretty_right, fromfile="left.ast", tofile="right.ast", lineterm=""))

    return {
        "ast_equal": ldump == rdump,
        "added_functions": sorted(set(rf) - set(lf)),
        "removed_functions": sorted(set(lf) - set(rf)),
        "modified_functions": sorted(k for k in (set(lf) & set(rf)) if lf[k] != rf[k]),
        "added_classes": sorted(set(rc) - set(lc)),
        "removed_classes": sorted(set(lc) - set(rc)),
        "modified_classes": sorted(k for k in (set(lc) & set(rc)) if lc[k] != rc[k]),
        "added_imports": sorted(ri - li),
        "removed_imports": sorted(li - ri),
        "structural_diff": sdiff,
    }


# ---------------------------------------------------------------------------
# 10. #331 Descriptive Statistics & Uncertainty Propagation
# ---------------------------------------------------------------------------


def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def compute_descriptive_stats(values: Sequence[float]) -> Dict[str, Any]:
    """Compute descriptive statistics on a non-empty sequence of finite real values."""
    if not values:
        raise ValueError("values must be non-empty")
    nums = [_require_finite_real(v, f"values[{i}]") for i, v in enumerate(values)]
    n = len(nums)
    s = sorted(nums)
    total = math.fsum(nums)
    mean = total / n
    q1 = _quantile(s, 0.25)
    median = _quantile(s, 0.5)
    q3 = _quantile(s, 0.75)
    p90 = _quantile(s, 0.90)
    p95 = _quantile(s, 0.95)
    var_pop = math.fsum((x - mean) ** 2 for x in nums) / n
    std_pop = math.sqrt(var_pop)
    var_samp: Optional[float] = math.fsum((x - mean) ** 2 for x in nums) / (n - 1) if n >= 2 else None
    std_samp: Optional[float] = math.sqrt(var_samp) if var_samp is not None else None
    sem: Optional[float] = (std_samp / math.sqrt(n)) if std_samp is not None else None
    mad = _quantile(sorted(abs(x - median) for x in nums), 0.5)
    skewness: Optional[float] = None
    if n >= 3 and std_samp is not None and std_samp > 0:
        m3 = math.fsum(((x - mean) / std_samp) ** 3 for x in nums)
        skewness = (n / ((n - 1) * (n - 2))) * m3
    kurt_excess: Optional[float] = None
    if n >= 4 and std_samp is not None and std_samp > 0:
        m4 = math.fsum(((x - mean) / std_samp) ** 4 for x in nums)
        term1 = (n * (n + 1)) / ((n - 1) * (n - 2) * (n - 3)) * m4
        term2 = (3 * (n - 1) ** 2) / ((n - 2) * (n - 3))
        kurt_excess = term1 - term2
    cv: Optional[float] = (std_samp / abs(mean)) if (std_samp is not None and mean != 0) else None
    return {
        "count": n,
        "min": s[0],
        "max": s[-1],
        "range": s[-1] - s[0],
        "sum": total,
        "mean": mean,
        "median": median,
        "q1": q1,
        "q3": q3,
        "iqr": q3 - q1,
        "p90": p90,
        "p95": p95,
        "mad": mad,
        "variance_population": var_pop,
        "std_population": std_pop,
        "variance_sample": var_samp,
        "std_sample": std_samp,
        "sem": sem,
        "skewness": skewness,
        "kurtosis_excess": kurt_excess,
        "cv": cv,
    }


def propagate_uncertainty(op: str, a: float, da: float, b: float, db: float) -> Dict[str, Any]:
    """Propagate independent Gaussian uncertainties (in quadrature) for +, -, *, /, **."""
    av = _require_finite_real(a, "a")
    dav = _require_finite_real(da, "da")
    bv = _require_finite_real(b, "b")
    dbv = _require_finite_real(db, "db")
    if dav < 0 or dbv < 0:
        raise ValueError("Uncertainties da and db must be >= 0")

    op_map = {"add": "+", "+": "+", "sub": "-", "-": "-", "mul": "*", "*": "*", "div": "/", "/": "/", "pow": "**", "**": "**", "^": "**"}
    norm_op = op_map.get(op.strip().lower())
    if norm_op is None:
        raise ValueError(f"Unsupported operation: {op}")

    if norm_op == "+":
        val = av + bv
        unc = math.hypot(dav, dbv)
        formula = "sqrt(da^2 + db^2)"
    elif norm_op == "-":
        val = av - bv
        unc = math.hypot(dav, dbv)
        formula = "sqrt(da^2 + db^2)"
    elif norm_op == "*":
        val = av * bv
        unc = math.hypot(bv * dav, av * dbv)
        formula = "sqrt((b*da)^2 + (a*db)^2)"
    elif norm_op == "/":
        if bv == 0:
            raise ValueError("Division by zero in propagate_uncertainty")
        val = av / bv
        unc = math.hypot(dav / bv, (av * dbv) / (bv * bv))
        formula = "sqrt((da/b)^2 + (a*db/b^2)^2)"
    else:
        if av < 0 and (not float(bv).is_integer() or dbv > 0):
            raise ValueError("Power uncertainty requires positive base when exponent is non-integer or uncertain")
        if av == 0 and bv <= 0:
            raise ValueError("0 raised to non-positive power is undefined")
        val = av ** bv
        pa = (bv * (av ** (bv - 1.0))) * dav if dav > 0 else 0.0
        if dbv > 0:
            if av <= 0:
                raise ValueError("Power uncertainty with db > 0 requires a > 0")
            pb = (val * math.log(av)) * dbv
        else:
            pb = 0.0
        unc = math.hypot(pa, pb)
        formula = "sqrt((b*a^(b-1)*da)^2 + (a^b*ln(a)*db)^2)"

    if not (math.isfinite(val) and math.isfinite(unc)):
        raise ValueError("Uncertainty propagation resulted in non-finite value")
    return {
        "op": norm_op,
        "value": val,
        "uncertainty": unc,
        "relative_uncertainty": (unc / abs(val)) if val != 0 else None,
        "formula": formula,
    }


# ---------------------------------------------------------------------------
# 11. #332 XXE-safe GPX Parser & GeoJSON -> SVG Renderer
# ---------------------------------------------------------------------------


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _parse_gpx_point(el: ET.Element) -> Dict[str, Any]:
    lat_s = el.attrib.get("lat")
    lon_s = el.attrib.get("lon")
    if lat_s is None or lon_s is None:
        raise ValueError("GPX point missing lat/lon attributes")
    lat = float(lat_s)
    lon = float(lon_s)
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"GPX point coordinates out of range: ({lat}, {lon})")
    pt: Dict[str, Any] = {"lat": lat, "lon": lon}
    for ch in el:
        tag = _strip_ns(ch.tag)
        if tag == "ele" and ch.text:
            ev = _try_float(ch.text)
            if ev is not None:
                pt["ele"] = ev
        elif tag in ("time", "name", "desc") and ch.text:
            pt[tag] = ch.text.strip()
    return pt


def parse_gpx(gpx_xml: Union[str, bytes]) -> Dict[str, Any]:
    """Parse GPX XML safely (rejects DTD/ENTITY/XXE) with distance and elevation metrics."""
    root = _parse_xml_safe(gpx_xml)
    if _strip_ns(root.tag) != "gpx":
        raise ValueError(f"Expected <gpx> root element, got <{_strip_ns(root.tag)}>")

    metadata: Dict[str, str] = {}
    waypoints: List[Dict[str, Any]] = []
    routes: List[Dict[str, Any]] = []
    tracks: List[Dict[str, Any]] = []
    all_pts: List[Dict[str, Any]] = []
    total_dist = 0.0
    elev_gain = 0.0
    elev_loss = 0.0
    eles: List[float] = []

    def _accumulate_seq(seq: Sequence[Dict[str, Any]]) -> None:
        nonlocal total_dist, elev_gain, elev_loss
        prev: Optional[Dict[str, Any]] = None
        for p in seq:
            all_pts.append(p)
            if "ele" in p:
                eles.append(float(p["ele"]))
            if prev is not None:
                total_dist += _haversine_m(prev["lat"], prev["lon"], p["lat"], p["lon"])
                if "ele" in prev and "ele" in p:
                    delta = float(p["ele"]) - float(prev["ele"])
                    if delta > 0:
                        elev_gain += delta
                    elif delta < 0:
                        elev_loss += -delta
            prev = p

    for child in root:
        tag = _strip_ns(child.tag)
        if tag == "metadata":
            for mc in child:
                mt = _strip_ns(mc.tag)
                if mt in ("name", "desc", "time") and mc.text:
                    metadata[mt] = mc.text.strip()
        elif tag == "wpt":
            wp = _parse_gpx_point(child)
            waypoints.append(wp)
            all_pts.append(wp)
            if "ele" in wp:
                eles.append(float(wp["ele"]))
        elif tag == "rte":
            rname = ""
            rpts: List[Dict[str, Any]] = []
            for rc in child:
                rt = _strip_ns(rc.tag)
                if rt == "name" and rc.text:
                    rname = rc.text.strip()
                elif rt == "rtept":
                    rpts.append(_parse_gpx_point(rc))
            routes.append({"name": rname, "points": rpts})
            _accumulate_seq(rpts)
        elif tag == "trk":
            tname = ""
            segs: List[List[Dict[str, Any]]] = []
            for tc in child:
                tt = _strip_ns(tc.tag)
                if tt == "name" and tc.text:
                    tname = tc.text.strip()
                elif tt == "trkseg":
                    spts = [_parse_gpx_point(sc) for sc in tc if _strip_ns(sc.tag) == "trkpt"]
                    segs.append(spts)
                    _accumulate_seq(spts)
            tracks.append({"name": tname, "segments": segs})

    bounds: Optional[Dict[str, float]] = None
    if all_pts:
        lats = [p["lat"] for p in all_pts]
        lons = [p["lon"] for p in all_pts]
        bounds = {"min_lat": min(lats), "max_lat": max(lats), "min_lon": min(lons), "max_lon": max(lons)}

    return {
        "creator": root.attrib.get("creator", ""),
        "version": root.attrib.get("version", ""),
        "metadata": metadata,
        "waypoints": waypoints,
        "routes": routes,
        "tracks": tracks,
        "point_count": len(all_pts),
        "total_distance_m": total_dist,
        "elevation_gain_m": elev_gain,
        "elevation_loss_m": elev_loss,
        "min_ele_m": min(eles) if eles else None,
        "max_ele_m": max(eles) if eles else None,
        "bounds": bounds,
    }


def _collect_geojson_geoms(obj: Mapping[str, Any]) -> List[Tuple[Mapping[str, Any], Mapping[str, Any]]]:
    gtype = str(obj.get("type") or "")
    if gtype == "FeatureCollection":
        out: List[Tuple[Mapping[str, Any], Mapping[str, Any]]] = []
        for feat in obj.get("features") or []:
            if isinstance(feat, Mapping):
                out.extend(_collect_geojson_geoms(feat))
        return out
    if gtype == "Feature":
        geom = obj.get("geometry")
        raw_props = obj.get("properties")
        props: Mapping[str, Any] = raw_props if isinstance(raw_props, Mapping) else {}
        if isinstance(geom, Mapping):
            return _collect_geojson_geoms_with_props(geom, props)
        return []
    return _collect_geojson_geoms_with_props(obj, {})


def _collect_geojson_geoms_with_props(geom: Mapping[str, Any], props: Mapping[str, Any]) -> List[Tuple[Mapping[str, Any], Mapping[str, Any]]]:
    if str(geom.get("type") or "") == "GeometryCollection":
        out: List[Tuple[Mapping[str, Any], Mapping[str, Any]]] = []
        for sub in geom.get("geometries") or []:
            if isinstance(sub, Mapping):
                out.extend(_collect_geojson_geoms_with_props(sub, props))
        return out
    return [(geom, props)]


def _iter_coords_xy(coords: Any) -> List[Tuple[float, float]]:
    if not isinstance(coords, (list, tuple)) or not coords:
        return []
    if isinstance(coords[0], (int, float)) and not isinstance(coords[0], bool) and len(coords) >= 2:
        lon, lat = float(coords[0]), float(coords[1])
        if math.isfinite(lon) and math.isfinite(lat):
            return [(lon, lat)]
        return []
    res: List[Tuple[float, float]] = []
    for item in coords:
        res.extend(_iter_coords_xy(item))
    return res


def render_geojson_to_svg(
    geojson_obj: Union[str, bytes, Mapping[str, Any]],
    *,
    width: int = 640,
    height: int = 400,
    title: str = "",
) -> str:
    """Render a GeoJSON object (FeatureCollection, Feature, or Geometry) as SVG."""
    data: Any
    if isinstance(geojson_obj, (str, bytes)):
        try:
            data = json.loads(geojson_obj)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid GeoJSON: {exc}") from exc
    elif isinstance(geojson_obj, Mapping):
        data = geojson_obj
    else:
        raise ValueError("geojson_obj must be a mapping or JSON string/bytes")

    w = _clamp_int(width, 200, 4096)
    h = _clamp_int(height, 140, 4096)
    geoms = _collect_geojson_geoms(data)
    all_pts: List[Tuple[float, float]] = []
    for geom, _props in geoms:
        all_pts.extend(_iter_coords_xy(geom.get("coordinates")))
    if not all_pts:
        raise ValueError("GeoJSON contains no valid coordinates")

    lons = [p[0] for p in all_pts]
    lats = [p[1] for p in all_pts]
    min_lon, max_lon = min(lons), max(lons)
    min_lat, max_lat = min(lats), max(lats)
    mid_lat = (min_lat + max_lat) / 2.0
    cos_lat = max(0.2, math.cos(math.radians(mid_lat)))
    dlon = (max_lon - min_lon) * cos_lat or 1.0
    dlat = (max_lat - min_lat) or 1.0
    pad_top = 40 if title else 24
    pad = 28
    scale = min((w - 2 * pad) / dlon, (h - pad_top - pad) / dlat)
    cx = (min_lon + max_lon) / 2.0
    cy = (min_lat + max_lat) / 2.0

    def proj(lon: float, lat: float) -> Tuple[float, float]:
        return (w / 2.0 + (lon - cx) * cos_lat * scale, (h + pad_top - pad) / 2.0 - (lat - cy) * scale)

    def _ring_path(ring: Sequence[Any]) -> str:
        pts = _iter_coords_xy(ring)
        if not pts:
            return ""
        coords = [f"{proj(x, y)[0]:.2f},{proj(x, y)[1]:.2f}" for x, y in pts]
        return "M" + " L".join(coords) + " Z"

    parts = [_svg_open(w, h)]
    if title:
        parts.append(
            f'<text x="{w / 2:.1f}" y="24" text-anchor="middle" fill="#f8fafc" '
            f'font-size="14" font-weight="600" font-family="system-ui,sans-serif">{_esc(title)}</text>'
        )

    for idx, (geom, props) in enumerate(geoms):
        gtype = str(geom.get("type") or "")
        coords = geom.get("coordinates")
        label = str(props.get("name") or props.get("title") or "")
        color = _SERIES_PALETTE[idx % len(_SERIES_PALETTE)]
        tt = f"<title>{_esc(label)}</title>" if label else ""

        if gtype == "Point":
            pts = _iter_coords_xy(coords)
            if pts:
                px, py = proj(*pts[0])
                parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="5" fill="{color}" stroke="#0f172a" stroke-width="1.2">{tt}</circle>')
        elif gtype == "MultiPoint":
            for pt in _iter_coords_xy(coords):
                px, py = proj(*pt)
                parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="4.5" fill="{color}" stroke="#0f172a" stroke-width="1">{tt}</circle>')
        elif gtype == "LineString":
            pts = _iter_coords_xy(coords)
            if len(pts) >= 2:
                pl = " ".join(f"{proj(x, y)[0]:.2f},{proj(x, y)[1]:.2f}" for x, y in pts)
                parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.2" points="{pl}">{tt}</polyline>')
        elif gtype == "MultiLineString" and isinstance(coords, list):
            for line in coords:
                pts = _iter_coords_xy(line)
                if len(pts) >= 2:
                    pl = " ".join(f"{proj(x, y)[0]:.2f},{proj(x, y)[1]:.2f}" for x, y in pts)
                    parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{pl}">{tt}</polyline>')
        elif gtype == "Polygon" and isinstance(coords, list):
            d = " ".join(filter(None, (_ring_path(ring) for ring in coords)))
            if d:
                parts.append(f'<path d="{d}" fill="{color}" fill-opacity="0.28" fill-rule="evenodd" stroke="{color}" stroke-width="1.8">{tt}</path>')
        elif gtype == "MultiPolygon" and isinstance(coords, list):
            for poly in coords:
                if isinstance(poly, list):
                    d = " ".join(filter(None, (_ring_path(ring) for ring in poly)))
                    if d:
                        parts.append(f'<path d="{d}" fill="{color}" fill-opacity="0.28" fill-rule="evenodd" stroke="{color}" stroke-width="1.8">{tt}</path>')

    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 12. #333 Mermaid / DOT Diagram Parser & SVG Renderer
# ---------------------------------------------------------------------------

_MERMAID_NODE_RE = re.compile(
    r"^([A-Za-z0-9_.-]+)(?:\(\(([^)]+)\)\)|\(\[([^\]]+)\]\)|\[([^\]]+)\]|\(([^)]+)\)|\{([^}]+)\})?$"
)
_MERMAID_EDGE_RE = re.compile(r"\s*((?:-->|-\.->|==>|---)\|[^|]*\||--[^->]+-->|-->|---|-\.->|==>)\s*")


def _parse_mermaid_node(token: str) -> Tuple[str, Optional[str], str]:
    tok = token.strip()
    m = _MERMAID_NODE_RE.match(tok)
    if not m:
        nid = re.sub(r"[^A-Za-z0-9_.-]", "_", tok) or "node"
        return nid, tok, "rect"
    nid = m.group(1)
    if m.group(2) is not None:
        return nid, m.group(2).strip(), "circle"
    if m.group(3) is not None:
        return nid, m.group(3).strip(), "stadium"
    if m.group(4) is not None:
        return nid, m.group(4).strip(), "rect"
    if m.group(5) is not None:
        return nid, m.group(5).strip(), "rounded"
    if m.group(6) is not None:
        return nid, m.group(6).strip(), "diamond"
    return nid, None, "rect"


def parse_diagram_graph(text: str, kind: str = "mermaid") -> Dict[str, Any]:
    """Parse a Mermaid flowchart or Graphviz DOT graph into nodes and edges."""
    k = kind.strip().lower()
    if k not in ("mermaid", "dot"):
        raise ValueError(f"Unsupported diagram kind: {kind}")

    nodes: Dict[str, Dict[str, str]] = {}
    edges: List[Dict[str, str]] = []
    direction = "TD"

    def _ensure_node(nid: str, label: Optional[str] = None, shape: str = "rect") -> None:
        if nid not in nodes:
            nodes[nid] = {"id": nid, "label": label if label is not None else nid, "shape": shape}
        elif label is not None:
            nodes[nid]["label"] = label
            nodes[nid]["shape"] = shape

    if k == "mermaid":
        for raw_line in text.replace("\r\n", "\n").split("\n"):
            line = raw_line.split("%%", 1)[0].strip()
            if not line or line in ("end",) or line.startswith(("subgraph ", "classDef ", "style ", "click ")):
                continue
            hm = re.match(r"^(?:flowchart|graph)\s+(TD|TB|BT|LR|RL)\b", line, re.IGNORECASE)
            if hm:
                direction = hm.group(1).upper()
                if direction == "TB":
                    direction = "TD"
                continue
            parts = _MERMAID_EDGE_RE.split(line)
            if len(parts) >= 3:
                for i in range(0, len(parts) - 2, 2):
                    src_tok, arrow, dst_tok = parts[i], parts[i + 1].strip(), parts[i + 2]
                    s_id, s_lbl, s_shp = _parse_mermaid_node(src_tok)
                    d_id, d_lbl, d_shp = _parse_mermaid_node(dst_tok)
                    _ensure_node(s_id, s_lbl, s_shp)
                    _ensure_node(d_id, d_lbl, d_shp)
                    elbl = ""
                    if "|" in arrow:
                        lm = re.search(r"\|([^|]*)\|", arrow)
                        elbl = lm.group(1).strip() if lm else ""
                    elif arrow.startswith("--") and arrow.endswith("-->") and len(arrow) > 5:
                        elbl = arrow[2:-3].strip()
                    style = "dashed" if "-.->" in arrow else ("thick" if "==>" in arrow else ("undirected" if arrow == "---" else "solid"))
                    edges.append({"src": s_id, "dst": d_id, "label": elbl, "style": style})
            else:
                nid, lbl, shp = _parse_mermaid_node(line.rstrip(";"))
                if nid:
                    _ensure_node(nid, lbl, shp)
    else:
        cleaned = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        cleaned = "\n".join(ln.split("//", 1)[0] for ln in cleaned.replace("\r\n", "\n").split("\n"))
        brace_open = cleaned.find("{")
        brace_close = cleaned.rfind("}")
        dot_body = cleaned[brace_open + 1 : brace_close] if (brace_open != -1 and brace_close > brace_open) else cleaned
        stmts: List[str] = []
        buf: List[str] = []
        in_q = False
        esc_ch = False
        for ch in dot_body:
            if esc_ch:
                buf.append(ch)
                esc_ch = False
            elif ch == "\\" and in_q:
                buf.append(ch)
                esc_ch = True
            elif ch == '"':
                in_q = not in_q
                buf.append(ch)
            elif not in_q and ch in (";", "\n"):
                s_item = "".join(buf).strip()
                if s_item:
                    stmts.append(s_item)
                buf = []
            else:
                buf.append(ch)
        tail = "".join(buf).strip()
        if tail:
            stmts.append(tail)

        for line in stmts:
            if not line or line in ("{", "}"):
                continue
            if re.match(r"^(?:strict\s+)?(?:di)?graph\b", line, re.IGNORECASE):
                continue
            rm = re.match(r'rankdir\s*=\s*"?(LR|RL|TB|TD|BT)"?', line, re.IGNORECASE)
            if rm:
                direction = rm.group(1).upper()
                if direction == "TB":
                    direction = "TD"
                continue
            em = re.match(r'^"?([A-Za-z0-9_.-]+)"?\s*(->|--)\s*"?([A-Za-z0-9_.-]+)"?(?:\s*\[(.*)\])?$', line)
            if em:
                sid, op, did, attrs = em.group(1), em.group(2), em.group(3), em.group(4) or ""
                _ensure_node(sid)
                _ensure_node(did)
                lm = re.search(r'label\s*=\s*"([^"]*)"', attrs)
                edges.append(
                    {
                        "src": sid,
                        "dst": did,
                        "label": lm.group(1) if lm else "",
                        "style": "solid" if op == "->" else "undirected",
                    }
                )
                continue
            nm = re.match(r'^"?([A-Za-z0-9_.-]+)"?\s*\[(.*)\]$', line)
            if nm:
                nid, attrs = nm.group(1), nm.group(2)
                lm = re.search(r'label\s*=\s*"([^"]*)"', attrs)
                sm = re.search(r'shape\s*=\s*"?([A-Za-z]+)"?', attrs)
                shp_map = {"box": "rect", "ellipse": "circle", "circle": "circle", "diamond": "diamond"}
                shp = shp_map.get(sm.group(1).lower(), "rect") if sm else "rect"
                _ensure_node(nid, lm.group(1) if lm else nid, shp)

    return {
        "kind": k,
        "direction": direction,
        "nodes": list(nodes.values()),
        "edges": edges,
    }


def render_diagram_svg(graph: Mapping[str, Any], *, width: int = 720, height: int = 420) -> str:
    """Render a parsed Mermaid/DOT graph as a deterministic layered SVG diagram."""
    nodes = list(graph.get("nodes") or [])
    edges = list(graph.get("edges") or [])
    direction = str(graph.get("direction") or "TD").upper()
    if not nodes:
        raise ValueError("Graph contains no nodes")

    w = _clamp_int(width, 240, 4096)
    h = _clamp_int(height, 160, 4096)
    node_ids = [str(n["id"]) for n in nodes]
    adj: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    indeg: Dict[str, int] = {nid: 0 for nid in node_ids}
    for e in edges:
        s, d = str(e["src"]), str(e["dst"])
        if s in adj and d in indeg and s != d:
            adj[s].append(d)
            indeg[d] += 1

    # Kahn-inspired cycle-safe layering.
    layer: Dict[str, int] = {nid: 0 for nid in node_ids}
    queue = collections.deque(nid for nid in node_ids if indeg[nid] == 0)
    visited: set[str] = set()
    if not queue:
        queue.append(node_ids[0])
    while queue:
        u = queue.popleft()
        visited.add(u)
        for v in adj.get(u, []):
            if layer[v] < layer[u] + 1 and layer[u] + 1 < len(node_ids):
                layer[v] = layer[u] + 1
            indeg[v] -= 1
            if indeg[v] <= 0 and v not in visited:
                queue.append(v)

    layers: Dict[int, List[Mapping[str, Any]]] = collections.defaultdict(list)
    for n in nodes:
        layers[layer[str(n["id"])]].append(n)
    max_layer = max(layers.keys())
    if direction in ("BT", "RL"):
        ordered_layers = [layers[k] for k in range(max_layer, -1, -1)]
    else:
        ordered_layers = [layers[k] for k in range(0, max_layer + 1)]

    horiz = direction in ("LR", "RL")
    n_layers = max(1, len(ordered_layers))
    pos: Dict[str, Tuple[float, float]] = {}
    node_map: Dict[str, Mapping[str, Any]] = {}
    for li, group in enumerate(ordered_layers):
        for gi, node in enumerate(group):
            nid = str(node["id"])
            node_map[nid] = node
            if horiz:
                x = 90 + (li * (w - 180) / max(1, n_layers - 1)) if n_layers > 1 else w / 2.0
                y = 60 + ((gi + 0.5) * (h - 120) / len(group))
            else:
                x = 70 + ((gi + 0.5) * (w - 140) / len(group))
                y = 60 + (li * (h - 120) / max(1, n_layers - 1)) if n_layers > 1 else h / 2.0
            pos[nid] = (x, y)

    parts = [
        _svg_open(w, h),
        '<defs><marker id="xeno-arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,1 L10,5 L0,9 z" fill="#38bdf8"/></marker></defs>',
    ]

    nw, nh = 112.0, 40.0
    for e in edges:
        s, d = str(e["src"]), str(e["dst"])
        if s not in pos or d not in pos:
            continue
        x1, y1 = pos[s]
        x2, y2 = pos[d]
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy) or 1.0
        shrink = 28.0
        sx, sy = x1 + (dx / dist) * shrink, y1 + (dy / dist) * (shrink * 0.72)
        ex, ey = x2 - (dx / dist) * shrink, y2 - (dy / dist) * (shrink * 0.72)
        style = str(e.get("style") or "solid")
        dash = ' stroke-dasharray="5 4"' if style == "dashed" else ""
        sw = "3" if style == "thick" else "1.8"
        marker = "" if style == "undirected" else ' marker-end="url(#xeno-arrow)"'
        parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="#38bdf8" stroke-width="{sw}"{dash}{marker}/>')
        elbl = str(e.get("label") or "")
        if elbl:
            mx, my = (sx + ex) / 2.0, (sy + ey) / 2.0
            parts.append(f'<rect x="{mx - 24:.1f}" y="{my - 10:.1f}" width="48" height="16" rx="4" fill="#0f172a"/>')
            parts.append(
                f'<text x="{mx:.1f}" y="{my + 2:.1f}" text-anchor="middle" fill="#cbd5e1" '
                f'font-size="10" font-family="system-ui,sans-serif">{_esc(elbl)}</text>'
            )

    for nid, (cx, cy) in pos.items():
        node = node_map[nid]
        label = str(node.get("label") or nid)
        if len(label) > 18:
            label = label[:17] + "…"
        shp = str(node.get("shape") or "rect")
        if shp == "diamond":
            pts = f"{cx:.1f},{cy - 26:.1f} {cx + 58:.1f},{cy:.1f} {cx:.1f},{cy + 26:.1f} {cx - 58:.1f},{cy:.1f}"
            parts.append(f'<polygon points="{pts}" fill="#1e293b" stroke="#a78bfa" stroke-width="1.8"/>')
        elif shp == "circle":
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="26" fill="#1e293b" stroke="#34d399" stroke-width="1.8"/>')
        else:
            rx = "20" if shp == "stadium" else ("10" if shp == "rounded" else "4")
            parts.append(
                f'<rect x="{cx - nw / 2:.1f}" y="{cy - nh / 2:.1f}" width="{nw}" height="{nh}" '
                f'rx="{rx}" fill="#1e293b" stroke="#60a5fa" stroke-width="1.8"/>'
            )
        parts.append(
            f'<text x="{cx:.1f}" y="{cy + 4:.1f}" text-anchor="middle" fill="#f8fafc" '
            f'font-size="12" font-family="system-ui,sans-serif">{_esc(label)}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 13. #334 Safe Archive Inspector (ZIP / WHL / TAR — Zero Extraction)
# ---------------------------------------------------------------------------

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


def _check_archive_path_issues(name: str) -> List[str]:
    issues: List[str] = []
    if "\x00" in name:
        issues.append("null_byte_in_name")
    if _WIN_DRIVE_RE.match(name) or name.startswith("\\\\"):
        issues.append("absolute_windows_path")
    if name.startswith("/"):
        issues.append("absolute_posix_path")
    if "\\" in name:
        issues.append("backslash_separator")
    norm = name.replace("\\", "/")
    parts = PurePosixPath(norm).parts
    if ".." in parts:
        issues.append("path_traversal_dotdot")
    if ":" in norm and not _WIN_DRIVE_RE.match(name):
        issues.append("colon_in_path")
    return issues


def inspect_archive_safe(path: Union[str, os.PathLike[str]]) -> Dict[str, Any]:
    """Inspect ZIP/WHL/TAR archive metadata and detect ZipSlip/symlinks without extracting."""
    target = Path(path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Archive not found: {target}")
    if not target.is_file():
        raise ValueError(f"Not a regular file: {target}")

    warnings: List[Dict[str, str]] = []
    entries: List[Dict[str, Any]] = []
    seen_names: set[str] = set()
    total_comp = 0
    total_uncomp = 0
    suffix = target.suffix.lower()

    if zipfile.is_zipfile(target):
        fmt = "whl" if suffix == ".whl" else "zip"
        with zipfile.ZipFile(target, "r") as zf:
            for info in zf.infolist():
                name = info.filename
                mode = (info.external_attr >> 16) & 0o170000
                is_symlink = mode == 0o120000
                is_dir = info.is_dir()
                issues = _check_archive_path_issues(name)
                if is_symlink:
                    issues.append("symlink_entry")
                norm_key = posixpath.normpath(name.replace("\\", "/"))
                if norm_key in seen_names:
                    issues.append("duplicate_entry")
                seen_names.add(norm_key)
                if info.file_size > 1_000_000 and info.compress_size > 0 and (info.file_size / info.compress_size) > 100:
                    issues.append("high_compression_ratio")
                elif info.file_size > 1_000_000 and info.compress_size == 0:
                    issues.append("high_compression_ratio")
                for iss in issues:
                    warnings.append({"entry": name, "issue": iss})
                total_comp += max(0, info.compress_size)
                total_uncomp += max(0, info.file_size)
                entries.append(
                    {
                        "name": name,
                        "size": info.file_size,
                        "compressed_size": info.compress_size,
                        "is_dir": is_dir,
                        "is_symlink": is_symlink,
                        "issues": issues,
                    }
                )
    elif tarfile.is_tarfile(target):
        fmt = "tar"
        total_comp = target.stat().st_size
        with tarfile.open(target, "r:*") as tf:
            for member in tf.getmembers():
                name = member.name
                is_symlink = member.issym() or member.islnk()
                is_dir = member.isdir()
                issues = _check_archive_path_issues(name)
                if member.issym():
                    issues.append("symlink_entry")
                    if member.linkname:
                        issues.extend(f"link_target_{x}" for x in _check_archive_path_issues(member.linkname))
                if member.islnk():
                    issues.append("hardlink_entry")
                    if member.linkname:
                        issues.extend(f"link_target_{x}" for x in _check_archive_path_issues(member.linkname))
                if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    issues.append("special_device_entry")
                norm_key = posixpath.normpath(name.replace("\\", "/"))
                if norm_key in seen_names:
                    issues.append("duplicate_entry")
                seen_names.add(norm_key)
                for iss in issues:
                    warnings.append({"entry": name, "issue": iss})
                total_uncomp += max(0, member.size)
                entries.append(
                    {
                        "name": name,
                        "size": member.size,
                        "compressed_size": None,
                        "is_dir": is_dir,
                        "is_symlink": is_symlink,
                        "linkname": member.linkname if is_symlink else None,
                        "issues": issues,
                    }
                )
    else:
        raise ValueError(f"Unsupported or corrupt archive format: {target.name}")

    if len(entries) > 10_000:
        warnings.append({"entry": "*", "issue": "excessive_entry_count"})
    if total_uncomp > 100 * 1024 * 1024:
        warnings.append({"entry": "*", "issue": "excessive_uncompressed_size"})
    ratio = (total_uncomp / total_comp) if total_comp > 0 else float(total_uncomp > 0)
    if ratio > 100.0 and total_uncomp > 1_000_000:
        warnings.append({"entry": "*", "issue": "archive_zip_bomb_risk"})

    return {
        "path": str(target),
        "format": fmt,
        "entry_count": len(entries),
        "total_compressed_bytes": total_comp,
        "total_uncompressed_bytes": total_uncomp,
        "compression_ratio": ratio,
        "safe": len(warnings) == 0,
        "warnings": warnings,
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# 14. #335 Text Encoding & EOL Converter
# ---------------------------------------------------------------------------


def _detect_eol(text: str) -> str:
    crlf = text.count("\r\n")
    rem = text.replace("\r\n", "")
    lf = rem.count("\n")
    cr = rem.count("\r")
    present = sum(1 for c in (crlf, lf, cr) if c > 0)
    if present == 0:
        return "none"
    if present > 1:
        return "mixed"
    if crlf:
        return "crlf"
    if lf:
        return "lf"
    return "cr"


def convert_text_encoding_and_eol(
    data: Union[bytes, bytearray, str],
    src_enc: str = "utf-8",
    dst_enc: str = "utf-8",
    eol: str = "lf",
) -> Dict[str, Any]:
    """Convert text encoding and line endings (lf/crlf/cr/keep) strictly."""
    eol_norm = eol.strip().lower()
    if eol_norm not in ("lf", "crlf", "cr", "keep"):
        raise ValueError(f"Unsupported EOL mode: {eol}")
    try:
        src_codec = codecs.lookup(src_enc)
    except LookupError as exc:
        raise ValueError(f"Unknown source encoding: {src_enc}") from exc
    try:
        dst_codec = codecs.lookup(dst_enc)
    except LookupError as exc:
        raise ValueError(f"Unknown destination encoding: {dst_enc}") from exc

    bom_stripped = False
    if isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
        if src_codec.name == "utf-8-sig" and raw.startswith(codecs.BOM_UTF8):
            bom_stripped = True
        text = raw.decode(src_codec.name, errors="strict")
    elif isinstance(data, str):
        text = data
    else:
        raise ValueError("data must be bytes, bytearray, or str")

    detected = _detect_eol(text)
    if eol_norm == "keep":
        out_text = text
    else:
        lf_text = text.replace("\r\n", "\n").replace("\r", "\n")
        if eol_norm == "lf":
            out_text = lf_text
        elif eol_norm == "crlf":
            out_text = lf_text.replace("\n", "\r\n")
        else:
            out_text = lf_text.replace("\n", "\r")

    encoded = out_text.encode(dst_codec.name, errors="strict")
    return {
        "bytes": encoded,
        "text": out_text,
        "src_enc": src_codec.name,
        "dst_enc": dst_codec.name,
        "detected_eol": detected,
        "eol": eol_norm,
        "bom_stripped": bom_stripped,
        "byte_length": len(encoded),
        "char_length": len(out_text),
    }


# ---------------------------------------------------------------------------
# 15. #336 Research Session Log (Stopwatch Laps, JSONL + Markdown Export)
# ---------------------------------------------------------------------------


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".xeno_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class ResearchSessionLog:
    """Persistent research session logger with monotonic stopwatch laps and JSONL/Markdown export."""

    def __init__(
        self,
        path: Union[str, os.PathLike[str]],
        *,
        session_id: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id or f"session-{int(time.time())}"
        self.metadata: Dict[str, Any] = dict(metadata or {})
        self._events: List[Dict[str, Any]] = []
        self._start_mono: Optional[float] = None
        self._last_lap_mono: Optional[float] = None
        self._stopped_mono: Optional[float] = None

        if self.path.exists():
            self._load_existing()
        if metadata:
            self._append({"event": "metadata", "timestamp": _utc_now_iso(), "metadata": dict(metadata)})

    def _load_existing(self) -> None:
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                ev = json.loads(s)
                if isinstance(ev, dict):
                    self._events.append(ev)
                    if isinstance(ev.get("metadata"), dict):
                        self.metadata.update(ev["metadata"])
                    if ev.get("session_id"):
                        self.session_id = str(ev["session_id"])

    def _append(self, record: Dict[str, Any]) -> Dict[str, Any]:
        rec = {"session_id": self.session_id, **record}
        self._events.append(rec)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return dict(rec)

    def set_metadata(self, **kwargs: Any) -> Dict[str, Any]:
        self.metadata.update(kwargs)
        return self._append({"event": "metadata", "timestamp": _utc_now_iso(), "metadata": dict(kwargs)})

    def start(self, label: str = "session") -> Dict[str, Any]:
        now_m = time.monotonic()
        self._start_mono = now_m
        self._last_lap_mono = now_m
        self._stopped_mono = None
        return self._append({"event": "start", "label": label, "timestamp": _utc_now_iso(), "elapsed_s": 0.0})

    def lap(self, label: str, *, note: str = "", tags: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        if self._start_mono is None:
            self.start()
        assert self._start_mono is not None and self._last_lap_mono is not None
        now_m = time.monotonic()
        elapsed = now_m - self._start_mono
        split = now_m - self._last_lap_mono
        self._last_lap_mono = now_m
        return self._append(
            {
                "event": "lap",
                "label": label,
                "note": note,
                "tags": list(tags or []),
                "timestamp": _utc_now_iso(),
                "elapsed_s": round(elapsed, 6),
                "split_s": round(split, 6),
            }
        )

    def add_note(self, text: str, *, tags: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        elapsed = (time.monotonic() - self._start_mono) if self._start_mono is not None else 0.0
        return self._append(
            {
                "event": "note",
                "text": text,
                "tags": list(tags or []),
                "timestamp": _utc_now_iso(),
                "elapsed_s": round(elapsed, 6),
            }
        )

    def stop(self, note: str = "") -> Dict[str, Any]:
        now_m = time.monotonic()
        elapsed = (now_m - self._start_mono) if self._start_mono is not None else 0.0
        self._stopped_mono = now_m
        return self._append({"event": "stop", "note": note, "timestamp": _utc_now_iso(), "elapsed_s": round(elapsed, 6)})

    def events(self) -> List[Dict[str, Any]]:
        return [dict(e) for e in self._events]

    def laps(self) -> List[Dict[str, Any]]:
        return [dict(e) for e in self._events if e.get("event") == "lap"]

    def export_jsonl(self, out_path: Optional[Union[str, os.PathLike[str]]] = None) -> str:
        content = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self._events)
        if out_path is not None:
            _atomic_write_text(Path(out_path), content)
        return content

    def export_markdown(self, out_path: Optional[Union[str, os.PathLike[str]]] = None) -> str:
        lines = [f"# Research Session: {self.session_id}", ""]
        if self.metadata:
            lines.append("## Metadata")
            lines.append("| Key | Value |")
            lines.append("| --- | --- |")
            for k, v in sorted(self.metadata.items()):
                lines.append(f"| {k} | {v} |")
            lines.append("")

        laps = self.laps()
        if laps:
            lines.append("## Stopwatch Laps")
            lines.append("| # | Label | Split (s) | Elapsed (s) | Note | Timestamp |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for i, lp in enumerate(laps, start=1):
                note_safe = str(lp.get("note") or "").replace("|", "\\|")
                lbl_safe = str(lp.get("label") or "").replace("|", "\\|")
                lines.append(
                    f"| {i} | {lbl_safe} | {lp.get('split_s', 0.0):.3f} | "
                    f"{lp.get('elapsed_s', 0.0):.3f} | {note_safe} | {lp.get('timestamp', '')} |"
                )
            lines.append("")

        notes = [e for e in self._events if e.get("event") == "note"]
        if notes:
            lines.append("## Notes")
            for nt in notes:
                tags = f" `[{', '.join(nt['tags'])}]`" if nt.get("tags") else ""
                lines.append(f"- ({nt.get('elapsed_s', 0.0):.3f}s) {nt.get('text', '')}{tags}")
            lines.append("")

        total_elapsed = max((float(e.get("elapsed_s", 0.0)) for e in self._events), default=0.0)
        lines.append(f"**Total Elapsed:** {total_elapsed:.3f}s")
        content = "\n".join(lines) + "\n"
        if out_path is not None:
            _atomic_write_text(Path(out_path), content)
        return content


# ---------------------------------------------------------------------------
# 16. #337 Readability Analyzer (EN / FR)
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)
_ABBREV_RE = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|vs|etc|e\.g|i\.e|cf|M|Mme|Mlle)\.", re.IGNORECASE)


def _count_syllables_word(word: str, lang: str) -> int:
    w = word.lower()
    if lang == "fr":
        vowels = r"[aeiouyàâäéèêëîïôöùûüÿœæ]+"
        groups = re.findall(vowels, w)
        count = len(groups)
        if count > 1 and re.search(r"(?:e|es|ent)$", w) and not re.search(r"(?:ée|ées|ie|ies|ue|ues)$", w):
            count -= 1
        return max(1, count)
    vowels = r"[aeiouy]+"
    groups = re.findall(vowels, w)
    count = len(groups)
    if count > 1 and w.endswith("e") and not w.endswith(("le", "ue", "ee")):
        count -= 1
    elif count > 1 and w.endswith(("es", "ed")) and not w.endswith(("tes", "des", "ted", "ded")):
        count -= 1
    return max(1, count)


def analyze_readability(text: str, lang: str = "en") -> Dict[str, Any]:
    """Compute Flesch-Kincaid, Flesch Reading Ease, Gunning Fog, lexical richness, and reading time."""
    lg = lang.strip().lower()
    if lg not in ("en", "fr"):
        raise ValueError(f"Unsupported language: {lang} (expected 'en' or 'fr')")
    if not isinstance(text, str):
        raise ValueError("text must be a string")

    cleaned = text.strip()
    words = _WORD_RE.findall(cleaned)
    if not words:
        return {
            "lang": lg,
            "char_count": len(cleaned),
            "word_count": 0,
            "unique_word_count": 0,
            "sentence_count": 0,
            "syllable_count": 0,
            "complex_word_count": 0,
            "avg_words_per_sentence": 0.0,
            "avg_syllables_per_word": 0.0,
            "flesch_reading_ease": 0.0,
            "flesch_kincaid_grade": 0.0,
            "gunning_fog": 0.0,
            "lexical_richness": 0.0,
            "reading_time_seconds": 0.0,
            "reading_time_minutes": 0.0,
        }

    masked = _ABBREV_RE.sub(lambda m: m.group(0).replace(".", ""), cleaned)
    sentences = [s.strip() for s in re.split(r"[.!?]+", masked) if _WORD_RE.search(s)]
    sent_count = max(1, len(sentences))
    word_count = len(words)
    unique_count = len({w.lower() for w in words})
    syllables = [_count_syllables_word(w, lg) for w in words]
    syll_total = sum(syllables)
    complex_count = sum(1 for sc in syllables if sc >= 3)

    asl = word_count / sent_count
    asw = syll_total / word_count
    if lg == "fr":
        fre = 207.0 - 1.015 * asl - 73.6 * asw
    else:
        fre = 206.835 - 1.015 * asl - 84.6 * asw
    fk_grade = 0.39 * asl + 11.8 * asw - 15.59
    fog = 0.4 * (asl + 100.0 * (complex_count / word_count))
    ttr = unique_count / word_count
    wpm = 210.0 if lg == "fr" else 225.0
    read_min = word_count / wpm

    return {
        "lang": lg,
        "char_count": len(cleaned),
        "word_count": word_count,
        "unique_word_count": unique_count,
        "sentence_count": sent_count,
        "syllable_count": syll_total,
        "complex_word_count": complex_count,
        "avg_words_per_sentence": round(asl, 4),
        "avg_syllables_per_word": round(asw, 4),
        "flesch_reading_ease": round(fre, 3),
        "flesch_kincaid_grade": round(fk_grade, 3),
        "gunning_fog": round(fog, 3),
        "lexical_richness": round(ttr, 4),
        "reading_time_seconds": round(read_min * 60.0, 2),
        "reading_time_minutes": round(read_min, 3),
    }


# ---------------------------------------------------------------------------
# 17. #339 Flamegraph JSON Analyzer & SVG Flamebar Renderer
# ---------------------------------------------------------------------------


def _build_flame_tree_from_samples(samples: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    root: Dict[str, Any] = {"name": "root", "value": 0.0, "_children": {}}
    for sample in samples:
        if not isinstance(sample, Mapping):
            raise ValueError("Each flamegraph sample must be a mapping")
        stack = sample.get("stack")
        val = _require_finite_real(sample.get("value", 1), "sample.value")
        if val < 0:
            raise ValueError("sample.value must be >= 0")
        if not isinstance(stack, list) or not stack:
            raise ValueError("Each flamegraph sample must have a non-empty 'stack' list")
        cur = root
        for frame in stack:
            fname = str(frame)
            nxt = cur["_children"].get(fname)
            if nxt is None:
                nxt = {"name": fname, "value": 0.0, "_children": {}}
                cur["_children"][fname] = nxt
            cur = nxt
        cur["value"] += val

    def _finalize(node: Dict[str, Any]) -> Dict[str, Any]:
        children = [_finalize(ch) for ch in node["_children"].values()]
        return {"name": node["name"], "value": node["value"], "children": children}

    return _finalize(root)


def analyze_flamegraph_json(profile_data: Union[str, bytes, Mapping[str, Any], Sequence[Any]]) -> Dict[str, Any]:
    """Analyze hierarchical or folded-sample flamegraph JSON into hotspots and layout spans."""
    raw: Any
    if isinstance(profile_data, (str, bytes)):
        try:
            raw = json.loads(profile_data)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid flamegraph JSON: {exc}") from exc
    else:
        raw = profile_data

    tree_in: Dict[str, Any]
    if isinstance(raw, list):
        tree_in = _build_flame_tree_from_samples(raw)
    elif isinstance(raw, Mapping):
        if "samples" in raw and isinstance(raw["samples"], list) and "children" not in raw:
            tree_in = _build_flame_tree_from_samples(raw["samples"])
        elif "name" in raw:
            tree_in = dict(raw)
        else:
            raise ValueError("Flamegraph JSON must have 'name' (tree) or 'samples' (flat list)")
    else:
        raise ValueError("profile_data must be JSON string/bytes, tree mapping, or samples list")

    self_totals: Dict[str, float] = collections.defaultdict(float)
    incl_totals: Dict[str, float] = collections.defaultdict(float)
    rows: List[Dict[str, Any]] = []
    node_count = 0
    max_depth = 0

    def _normalize(node: Mapping[str, Any], depth: int) -> Tuple[Dict[str, Any], float]:
        nonlocal node_count, max_depth
        if depth > 128:
            raise ValueError("Flamegraph nesting exceeds max depth (128)")
        node_count += 1
        max_depth = max(max_depth, depth)
        name = str(node.get("name") or "unknown")
        raw_children = node.get("children") or []
        if not isinstance(raw_children, list):
            raise ValueError("Flamegraph 'children' must be a list")
        norm_children: List[Dict[str, Any]] = []
        child_sum = 0.0
        for ch in raw_children:
            if not isinstance(ch, Mapping):
                raise ValueError("Flamegraph child node must be a mapping")
            nc, cv = _normalize(ch, depth + 1)
            norm_children.append(nc)
            child_sum += cv
        own_val = _require_finite_real(node.get("value", 0.0), "node.value")
        if own_val < 0:
            raise ValueError("Flamegraph node value must be >= 0")
        total = max(own_val, child_sum)
        self_val = max(0.0, total - child_sum)
        return {"name": name, "value": total, "self_value": self_val, "depth": depth, "children": norm_children}, total

    norm_tree, total_val = _normalize(tree_in, 0)
    if total_val <= 0:
        raise ValueError("Flamegraph total value must be > 0")

    def _assign_spans(node: Dict[str, Any], x_start: float, active_stack: set[str]) -> None:
        val = float(node["value"])
        sval = float(node["self_value"])
        name = str(node["name"])
        span = val / total_val
        node["pct"] = round(span * 100.0, 3)
        self_totals[name] += sval
        if name not in active_stack:
            incl_totals[name] += val
        rows.append(
            {
                "name": name,
                "depth": int(node["depth"]),
                "x_start": x_start,
                "x_end": x_start + span,
                "value": val,
                "self_value": sval,
                "pct": node["pct"],
            }
        )
        next_stack = active_stack | {name}
        cursor = x_start
        for ch in node["children"]:
            _assign_spans(ch, cursor, next_stack)
            cursor += float(ch["value"]) / total_val

    _assign_spans(norm_tree, 0.0, set())

    hotspots = [
        {
            "name": name,
            "self_value": sval,
            "self_pct": round((sval / total_val) * 100.0, 3),
            "total_value": incl_totals[name],
            "total_pct": round((incl_totals[name] / total_val) * 100.0, 3),
        }
        for name, sval in sorted(self_totals.items(), key=lambda kv: kv[1], reverse=True)[:20]
    ]
    top_total = [
        {"name": name, "total_value": tval, "total_pct": round((tval / total_val) * 100.0, 3)}
        for name, tval in sorted(incl_totals.items(), key=lambda kv: kv[1], reverse=True)[:20]
    ]
    return {
        "total_value": total_val,
        "max_depth": max_depth,
        "node_count": node_count,
        "hotspots": hotspots,
        "top_total": top_total,
        "rows": rows,
        "tree": norm_tree,
    }


def _flame_color(name: str) -> str:
    digest = hashlib.blake2b(name.encode("utf-8"), digest_size=2).digest()
    return _FLAME_PALETTE[digest[0] % len(_FLAME_PALETTE)]


def render_flamebar_svg(
    analysis: Mapping[str, Any],
    *,
    width: int = 800,
    row_height: int = 22,
    title: str = "Flamegraph",
) -> str:
    """Render an analyzed flamegraph dictionary as a stacked bottom-up SVG flamebar chart."""
    rows = list(analysis.get("rows") or [])
    if not rows:
        raise ValueError("analysis contains no flamegraph rows")
    w = _clamp_int(width, 240, 4096)
    rh = _clamp_int(row_height, 14, 48)
    max_depth = max(int(r["depth"]) for r in rows)
    pad_x = 12
    pad_top = 34 if title else 12
    pad_bot = 14
    plot_w = w - 2 * pad_x
    h = pad_top + (max_depth + 1) * rh + pad_bot

    parts = [_svg_open(w, h)]
    if title:
        parts.append(
            f'<text x="{w / 2:.1f}" y="22" text-anchor="middle" fill="#f8fafc" '
            f'font-size="14" font-weight="600" font-family="system-ui,sans-serif">{_esc(title)}</text>'
        )

    for r in rows:
        x0 = pad_x + float(r["x_start"]) * plot_w
        x1 = pad_x + float(r["x_end"]) * plot_w
        bw = max(1.0, x1 - x0 - 0.8)
        depth = int(r["depth"])
        y = pad_top + (max_depth - depth) * rh
        name = str(r["name"])
        col = _flame_color(name)
        pct = float(r.get("pct", 0.0))
        val = float(r.get("value", 0.0))
        sval = float(r.get("self_value", 0.0))
        parts.append(
            f'<g><title>{_esc(name)} — total {_esc(_fmt_num(val, 2))} ({_esc(_fmt_num(pct, 2))}%), '
            f'self {_esc(_fmt_num(sval, 2))}</title>'
            f'<rect x="{x0:.2f}" y="{y:.1f}" width="{bw:.2f}" height="{rh - 1}" rx="2" fill="{col}" stroke="#0f172a" stroke-width="0.6"/>'
        )
        if bw >= 34:
            max_chars = max(3, int((bw - 8) / 6.5))
            label = name if len(name) <= max_chars else name[: max_chars - 1] + "…"
            parts.append(
                f'<text x="{x0 + 4:.2f}" y="{y + rh - 6:.1f}" fill="#0f172a" '
                f'font-size="11" font-weight="500" font-family="ui-monospace,monospace">{_esc(label)}</text>'
            )
        parts.append("</g>")

    parts.append("</svg>")
    return "".join(parts)
