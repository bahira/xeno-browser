#!/usr/bin/env python3
"""XENO-PDF-SHIELD (M6): Zero-JS ISO 32000-1 PDF auditor & sandboxed
/FunctionType 4 shader renderer backed by XVMPageArena.

- Blocks dangerous PDF actions/names (decoding PDF #XX hex-escaped names!):
  /JS, /JavaScript, /OpenAction, /AA, /Launch, /RichMedia, /EmbeddedFiles,
  /XFA, /SubmitForm, /ImportData, /GoToR, /GoToE, /Sound, /Movie, /Rendition,
  and flags opaque /ObjStm streams as unverified/unsafe.
- Counts /Subtype /Image occurrences.
- Extracts /FunctionType 4 PostScript Calculator streams with bounded linear
  scanning, enforces strict operator whitelist, operand stack <= 100, finite
  arithmetic, and instruction budget.
- Renders /ShadingType 1 previews to RGB/PPM bytes and caches in XVMPageArena.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Tuple

from xvm_arena import XVMPageArena

FORBIDDEN_PDF_NAMES = (
    "/JS",
    "/JavaScript",
    "/OpenAction",
    "/AA",
    "/Launch",
    "/RichMedia",
    "/EmbeddedFiles",
    "/XFA",
    "/SubmitForm",
    "/ImportData",
    "/GoToR",
    "/GoToE",
    "/Sound",
    "/Movie",
    "/Rendition",
    "/ObjStm",
)

FORBIDDEN_URI_SCHEMES = ("javascript:", "data:", "vbscript:", "file:")

ALLOWED_TYPE4_OPS = frozenset({
    "add", "sub", "mul", "neg", "exch", "dup", "index", "pop", "min", "max", "roll",
    "abs", "cvi",
})

MAX_PDF_SCAN_OBJECTS = 2048
MAX_PDF_OBJ_BYTES = 512 * 1024
MAX_PDF_DICT_DEPTH = 64
MAX_RENDER_DIM = 1024
MAX_TYPE4_TOTAL_OPS = 2_000_000
DEFAULT_TYPE4_TIMEOUT_S = 0.5

_NAME_TOKEN_RE = re.compile(rb"/[A-Za-z0-9#_.+\-]+")
_HEX_ESC_RE = re.compile(rb"#([0-9A-Fa-f]{2})")
_OBJ_START_RE = re.compile(rb"\b\d+\s+\d+\s+obj\b")
_WS_BYTES = b" \t\r\n\x0c\x00"


def _decode_pdf_name(raw_name: bytes) -> str:
    decoded = _HEX_ESC_RE.sub(lambda m: bytes([int(m.group(1), 16)]), raw_name)
    return decoded.decode("latin-1")


def _skip_ws_and_comments(data: bytes, pos: int, end: int | None = None) -> int:
    limit = len(data) if end is None else end
    while pos < limit:
        b = data[pos]
        if b in _WS_BYTES:
            pos += 1
        elif b == 0x25:  # '%' comment to EOL
            nl = data.find(b"\n", pos + 1, limit)
            cr = data.find(b"\r", pos + 1, limit)
            if nl == -1 and cr == -1:
                return limit
            if nl == -1:
                pos = cr + 1
            elif cr == -1:
                pos = nl + 1
            else:
                pos = min(nl, cr) + 1
        else:
            break
    return pos


def _parse_pdf_literal_string(data: bytes, pos: int, end: int | None = None) -> Tuple[bytes, int] | None:
    limit = len(data) if end is None else end
    if pos >= limit or data[pos] != 0x28:  # '('
        return None
    pos += 1
    out = bytearray()
    depth = 1
    while pos < limit and depth > 0:
        b = data[pos]
        pos += 1
        if b == 0x5C:  # '\\'
            if pos >= limit:
                return None
            esc = data[pos]
            pos += 1
            if esc == ord("n"):
                out.append(0x0A)
            elif esc == ord("r"):
                out.append(0x0D)
            elif esc == ord("t"):
                out.append(0x09)
            elif esc == ord("b"):
                out.append(0x08)
            elif esc == ord("f"):
                out.append(0x0C)
            elif esc in (0x28, 0x29, 0x5C):
                out.append(esc)
            elif esc == 0x0D:
                if pos < limit and data[pos] == 0x0A:
                    pos += 1
            elif esc == 0x0A:
                pass
            elif 0x30 <= esc <= 0x37:
                oct_digits = bytes([esc])
                for _ in range(2):
                    if pos < limit and 0x30 <= data[pos] <= 0x37:
                        oct_digits += bytes([data[pos]])
                        pos += 1
                    else:
                        break
                out.append(int(oct_digits, 8) & 0xFF)
            else:
                out.append(esc)
        elif b == 0x28:
            depth += 1
            out.append(b)
        elif b == 0x29:
            depth -= 1
            if depth > 0:
                out.append(b)
        else:
            out.append(b)
    if depth != 0:
        return None
    return bytes(out), pos


def _parse_pdf_hex_string(data: bytes, pos: int, end: int | None = None) -> Tuple[bytes, int] | None:
    limit = len(data) if end is None else end
    if pos >= limit or data[pos] != 0x3C:  # '<'
        return None
    if pos + 1 < limit and data[pos + 1] == 0x3C:
        return None
    gt = data.find(b">", pos + 1, limit)
    if gt == -1:
        return None
    raw_hex = re.sub(rb"\s+", b"", data[pos + 1 : gt])
    if len(raw_hex) % 2 == 1:
        raw_hex += b"0"
    try:
        return bytes.fromhex(raw_hex.decode("ascii")), gt + 1
    except ValueError:
        return None


def _has_forbidden_uri(pdf_bytes: bytes) -> bool:
    total = len(pdf_bytes)
    for m in _NAME_TOKEN_RE.finditer(pdf_bytes):
        if _decode_pdf_name(m.group(0)) != "/URI":
            continue
        p = _skip_ws_and_comments(pdf_bytes, m.end(), total)
        if p >= total:
            continue
        parsed: Tuple[bytes, int] | None = None
        if pdf_bytes[p] == 0x28:
            parsed = _parse_pdf_literal_string(pdf_bytes, p, total)
        elif pdf_bytes[p] == 0x3C and not (p + 1 < total and pdf_bytes[p + 1] == 0x3C):
            parsed = _parse_pdf_hex_string(pdf_bytes, p, total)
        if parsed is None:
            continue
        uri_bytes = parsed[0]
        cleaned = re.sub(r"[\x00-\x20\x7f]+", "", uri_bytes.decode("latin-1")).lower()
        if cleaned.startswith(FORBIDDEN_URI_SCHEMES):
            return True
    return False


def _find_matching_dict_end(body: bytes, dict_start: int, max_depth: int = MAX_PDF_DICT_DEPTH) -> int:
    """Find matching '>>' for '<<' at dict_start, skipping strings, hex strings, and comments."""
    total = len(body)
    pos = dict_start + 2
    depth = 1
    while pos < total and depth > 0:
        b = body[pos]
        if b == 0x25:  # '%' comment
            pos = _skip_ws_and_comments(body, pos, total)
        elif b == 0x28:  # '(' literal string
            res = _parse_pdf_literal_string(body, pos, total)
            if res is None:
                return -1
            pos = res[1]
        elif b == 0x3C:
            if pos + 1 < total and body[pos + 1] == 0x3C:
                depth += 1
                if depth > max_depth:
                    return -1
                pos += 2
            else:
                res = _parse_pdf_hex_string(body, pos, total)
                if res is None:
                    return -1
                pos = res[1]
        elif b == 0x3E and pos + 1 < total and body[pos + 1] == 0x3E:
            depth -= 1
            if depth == 0:
                return pos
            pos += 2
        else:
            pos += 1
    return -1


def _iter_pdf_objects(pdf_bytes: bytes, max_objects: int = MAX_PDF_SCAN_OBJECTS) -> Iterator[bytes]:
    pos = 0
    seen = 0
    total = len(pdf_bytes)
    while seen < max_objects and pos < total:
        m = _OBJ_START_RE.search(pdf_bytes, pos)
        if not m:
            break
        body_start = m.end()
        end_idx = pdf_bytes.find(b"endobj", body_start, min(total, body_start + MAX_PDF_OBJ_BYTES))
        if end_idx == -1:
            pos = body_start
            continue
        yield pdf_bytes[body_start:end_idx]
        seen += 1
        pos = end_idx + 6


def _extract_stream_from_obj(body: bytes) -> Tuple[bytes, bytes] | None:
    dict_start = body.find(b"<<")
    if dict_start == -1:
        return None
    dict_end = _find_matching_dict_end(body, dict_start)
    if dict_end == -1:
        return None
    after_dict = _skip_ws_and_comments(body, dict_end + 2, len(body))
    if body[after_dict : after_dict + 6] != b"stream":
        return None
    p = after_dict + 6
    if p < len(body) and body[p : p + 2] == b"\r\n":
        p += 2
    elif p < len(body) and body[p : p + 1] in (b"\n", b"\r"):
        p += 1
    else:
        return None
    end_stream = body.find(b"endstream", p)
    if end_stream == -1:
        return None
    payload = body[p:end_stream]
    if payload.endswith(b"\r\n"):
        payload = payload[:-2]
    elif payload.endswith((b"\n", b"\r")):
        payload = payload[:-1]
    return body[dict_start + 2 : dict_end], payload


@dataclass
class PDFAuditResult:
    safe: bool
    blocked_names: List[str]
    image_count: int
    type4_streams: List[str]
    domains: List[Tuple[float, float, float, float]]
    sha256: str


def audit_pdf_bytes(pdf_bytes: bytes) -> PDFAuditResult:
    """Audit raw PDF bytes for forbidden active content/URIs and extract Type 4 streams."""
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF header (missing %PDF-)")

    names = [_decode_pdf_name(m.group(0)) for m in _NAME_TOKEN_RE.finditer(pdf_bytes)]
    blocked: List[str] = []
    forbidden_set = set(FORBIDDEN_PDF_NAMES)
    for nm in names:
        if nm in forbidden_set and nm not in blocked:
            blocked.append(nm)
    if _has_forbidden_uri(pdf_bytes) and "/URI" not in blocked:
        blocked.append("/URI")

    # Count /Subtype /Image pairs (normalized for hex escaping)
    image_count = 0
    for i in range(len(names) - 1):
        if names[i] == "/Subtype" and names[i + 1] == "/Image":
            image_count += 1

    type4_streams: List[str] = []
    domains: List[Tuple[float, float, float, float]] = []
    for body in _iter_pdf_objects(pdf_bytes):
        parsed = _extract_stream_from_obj(body)
        if parsed is None:
            continue
        hdr_raw, payload = parsed
        if not re.search(rb"/FunctionType\s+4\b", hdr_raw):
            continue
        dom_m = re.search(rb"/Domain\s*\[\s*([^\]]+)\]", hdr_raw)
        dom = (0.0, 1.0, 0.0, 1.0)
        if dom_m:
            try:
                vals = [float(x) for x in dom_m.group(1).split()]
            except ValueError as exc:
                raise ValueError(f"Invalid /Domain numeric array: {exc}") from exc
            if len(vals) != 4 or not all(math.isfinite(v) for v in vals):
                raise ValueError("Invalid /Domain numeric array (expected 4 finite numbers)")
            if not (vals[0] < vals[1] and vals[2] < vals[3]):
                raise ValueError("Invalid /Domain bounds (require x0 < x1 and y0 < y1)")
            dom = (vals[0], vals[1], vals[2], vals[3])
        try:
            ps_txt = payload.decode("ascii", errors="strict").strip()
        except UnicodeDecodeError as exc:
            raise ValueError(f"Non-ASCII /FunctionType 4 stream rejected: {exc}") from exc
        type4_streams.append(ps_txt)
        domains.append(dom)

    return PDFAuditResult(
        safe=(len(blocked) == 0),
        blocked_names=blocked,
        image_count=image_count,
        type4_streams=type4_streams,
        domains=domains,
        sha256=hashlib.sha256(pdf_bytes).hexdigest(),
    )


def _tokenize_type4(ps_code: str, max_ops: int = 4096) -> List[str]:
    s = ps_code.strip()
    if not (s.startswith("{") and s.endswith("}")):
        raise ValueError("Type 4 function must be enclosed in '{ ... }'")
    tokens = s[1:-1].split()
    if len(tokens) > max_ops:
        raise ValueError(f"Type 4 instruction budget exceeded: {len(tokens)} > {max_ops}")
    return tokens


def _eval_type4_tokens(
    tokens: List[str],
    x: float,
    y: float,
    *,
    max_stack: int = 100,
    op_budget: List[int] | None = None,
) -> Tuple[float, float, float]:
    fx, fy = float(x), float(y)
    if not (math.isfinite(fx) and math.isfinite(fy)):
        raise ValueError("Non-finite input coordinate")
    stack: List[float] = [fx, fy]
    for tok in tokens:
        if op_budget is not None:
            op_budget[0] -= 1
            if op_budget[0] < 0:
                raise ValueError("Type 4 total CPU op budget exceeded")
        if tok in ("add", "sub", "mul", "min", "max"):
            if len(stack) < 2:
                raise ValueError(f"Stack underflow on {tok}")
            b = stack.pop()
            a = stack.pop()
            if tok == "add":
                res = a + b
            elif tok == "sub":
                res = a - b
            elif tok == "mul":
                res = a * b
            elif tok == "min":
                res = a if a < b else b
            else:
                res = a if a > b else b
            if not math.isfinite(res):
                raise ValueError(f"Non-finite result on {tok}")
            stack.append(res)
        elif tok == "neg":
            if not stack:
                raise ValueError("Stack underflow on neg")
            res = -stack[-1]
            if not math.isfinite(res):
                raise ValueError("Non-finite result on neg")
            stack[-1] = res
        elif tok == "abs":
            if not stack:
                raise ValueError("Stack underflow on abs")
            res = abs(stack[-1])
            if not math.isfinite(res):
                raise ValueError("Non-finite result on abs")
            stack[-1] = res
        elif tok == "cvi":
            if not stack:
                raise ValueError("Stack underflow on cvi")
            if not math.isfinite(stack[-1]):
                raise ValueError("Non-finite operand on cvi")
            stack[-1] = float(int(stack[-1]))
        elif tok == "exch":
            if len(stack) < 2:
                raise ValueError("Stack underflow on exch")
            stack[-1], stack[-2] = stack[-2], stack[-1]
        elif tok == "dup":
            if not stack:
                raise ValueError("Stack underflow on dup")
            stack.append(stack[-1])
        elif tok == "pop":
            if not stack:
                raise ValueError("Stack underflow on pop")
            stack.pop()
        elif tok == "index":
            if not stack:
                raise ValueError("Stack underflow on index")
            top = stack.pop()
            if not math.isfinite(top):
                raise ValueError("Non-finite operand on index")
            n = int(top)
            if n < 0 or n >= len(stack):
                raise ValueError(f"index {n} out of range")
            stack.append(stack[-1 - n])
        elif tok == "roll":
            if len(stack) < 2:
                raise ValueError("Stack underflow on roll")
            tj = stack.pop()
            tn = stack.pop()
            if not (math.isfinite(tj) and math.isfinite(tn)):
                raise ValueError("Non-finite operand on roll")
            j = int(tj)
            n = int(tn)
            if n < 0 or n > len(stack):
                raise ValueError(f"roll n={n} out of range")
            if op_budget is not None:
                op_budget[0] -= n
                if op_budget[0] < 0:
                    raise ValueError("Type 4 total CPU op budget exceeded")
            if n > 0:
                j %= n
                if j:
                    seg = stack[-n:]
                    stack[-n:] = seg[-j:] + seg[:-j]
        else:
            if tok in ALLOWED_TYPE4_OPS:
                raise ValueError(f"Unhandled op {tok!r}")
            try:
                v = float(tok)
            except ValueError as exc:
                raise ValueError(f"Blocked/unknown Type 4 operator: {tok!r}") from exc
            if not math.isfinite(v):
                raise ValueError(f"Non-finite literal {tok!r}")
            stack.append(v)
        if len(stack) > max_stack:
            raise ValueError(f"Operand stack exceeded {max_stack}")

    if len(stack) != 3:
        raise ValueError(f"Expected 3 RGB outputs, got {len(stack)}")
    if not all(math.isfinite(c) for c in stack):
        raise ValueError("Non-finite RGB output")
    return (
        max(0.0, min(1.0, stack[0])),
        max(0.0, min(1.0, stack[1])),
        max(0.0, min(1.0, stack[2])),
    )


def eval_type4_sandboxed(
    ps_code: str,
    x: float,
    y: float,
    *,
    max_stack: int = 100,
    max_ops: int = 4096,
) -> Tuple[float, float, float]:
    """Execute a sandboxed ISO 32000-1 /FunctionType 4 stream returning clamped RGB."""
    tokens = _tokenize_type4(ps_code, max_ops=max_ops)
    return _eval_type4_tokens(tokens, x, y, max_stack=max_stack)


def render_type4_ppm_and_cache(
    pdf_bytes: bytes,
    arena: XVMPageArena,
    cache_key: str,
    width: int = 32,
    height: int = 32,
    max_ops: int = 4096,
    max_total_ops: int = MAX_TYPE4_TOTAL_OPS,
    timeout_s: float = DEFAULT_TYPE4_TIMEOUT_S,
) -> Dict[str, object]:
    """Audit PDF, render its first /FunctionType 4 shader to P6 PPM, and cache in XVMPageArena."""
    if not (1 <= width <= MAX_RENDER_DIM and 1 <= height <= MAX_RENDER_DIM):
        raise ValueError(f"Render dimensions must be between 1 and {MAX_RENDER_DIM}")
    if max_total_ops <= 0 or timeout_s <= 0.0:
        raise ValueError("CPU budget and timeout must be positive")
    audit = audit_pdf_bytes(pdf_bytes)
    if not audit.safe:
        raise PermissionError(f"XENO-PDF-SHIELD blocked active PDF content: {audit.blocked_names}")
    if not audit.type4_streams:
        raise ValueError("PDF contains no /FunctionType 4 shading stream")

    tokens = _tokenize_type4(audit.type4_streams[0], max_ops=max_ops)
    estimated_ops = width * height * max(1, len(tokens))
    if estimated_ops > max_total_ops:
        raise ValueError(f"Type 4 total CPU op budget exceeded: {estimated_ops} > {max_total_ops}")

    x0, x1, y0, y1 = audit.domains[0]
    rgb = bytearray(width * height * 3)
    idx = 0
    budget = [max_total_ops]
    deadline = time.monotonic() + float(timeout_s)
    for iy in range(height):
        if time.monotonic() > deadline:
            raise TimeoutError("Type 4 shader render exceeded time budget")
        yv = y0 + (y1 - y0) * (iy / max(1, height - 1))
        for ix in range(width):
            xv = x0 + (x1 - x0) * (ix / max(1, width - 1))
            r, g, b = _eval_type4_tokens(tokens, xv, yv, max_stack=100, op_budget=budget)
            rgb[idx] = int(round(r * 255.0))
            rgb[idx + 1] = int(round(g * 255.0))
            rgb[idx + 2] = int(round(b * 255.0))
            idx += 3

    ppm = f"P6\n{width} {height}\n255\n".encode("ascii") + bytes(rgb)
    page_obj = {
        "url": cache_key,
        "title": "XENO-PDF-SHIELD",
        "width": width,
        "height": height,
        "image_count": audit.image_count,
        "pdf_sha256": audit.sha256,
        "ppm_hex": ppm.hex(),
        "ppm_sha256": hashlib.sha256(ppm).hexdigest(),
    }
    meta = arena.put(cache_key, page_obj)
    return {
        "audit": audit,
        "ppm_bytes": ppm,
        "rgb_bytes": bytes(rgb),
        "arena_meta": meta,
    }


def _strip_dangerous_dict_entries(obj: Any, removed: List[str], prefix: str) -> None:
    if not hasattr(obj, "get") or not hasattr(obj, "__delitem__"):
        return
    for key in ("/OpenAction", "/AA", "/JS", "/JavaScript", "/Launch", "/XFA"):
        try:
            if key in obj:
                del obj[key]
                removed.append(f"{prefix}{key}")
        except Exception:
            pass
    try:
        names = obj.get("/Names")
        names_obj = names.get_object() if hasattr(names, "get_object") else names
        if names_obj is not None and hasattr(names_obj, "__delitem__"):
            for sub in ("/JavaScript", "/EmbeddedFiles"):
                if sub in names_obj:
                    del names_obj[sub]
                    removed.append(f"{prefix}/Names{sub}")
    except Exception:
        pass
    try:
        acro = obj.get("/AcroForm")
        acro_obj = acro.get_object() if hasattr(acro, "get_object") else acro
        if acro_obj is not None and hasattr(acro_obj, "__delitem__"):
            for sub in ("/XFA", "/AA", "/JS", "/JavaScript"):
                if sub in acro_obj:
                    del acro_obj[sub]
                    removed.append(f"{prefix}/AcroForm{sub}")
    except Exception:
        pass


_DANGEROUS_ACTION_TYPES = frozenset({
    "/JavaScript",
    "/JS",
    "/Launch",
    "/SubmitForm",
    "/ImportData",
    "/GoToR",
    "/GoToE",
    "/RichMedia",
    "/Sound",
    "/Movie",
    "/Rendition",
})


def sanitize_pdf_bytes(raw_bytes: bytes) -> Dict[str, Any]:
    """Audit PDF bytes and clone pages into a clean PdfWriter stripping active actions.

    When ``pypdf`` is available and can parse the PDF, strips catalog/root
    ``/OpenAction``, ``/AA``, ``/Names -> /JavaScript``, ``/Names -> /EmbeddedFiles``,
    ``/AcroForm`` ``/XFA``/JS actions, and dangerous page-level annotations/actions.
    """
    audit_before = audit_pdf_bytes(raw_bytes)
    removed_actions: List[str] = []

    try:
        import pypdf
    except ImportError:
        return {
            "ok": audit_before.safe,
            "sanitized_bytes": bytes(raw_bytes) if audit_before.safe else b"",
            "removed_actions": removed_actions,
            "audit_before": audit_before,
            "audit_after": audit_before if audit_before.safe else None,
        }

    try:
        reader = pypdf.PdfReader(io.BytesIO(raw_bytes), strict=False)
        writer = pypdf.PdfWriter()

        # Record dangerous entries present on the source catalog before cloning.
        src_root: Any = getattr(reader, "root_object", None)
        if src_root is not None:
            for key in ("/OpenAction", "/AA", "/JS", "/JavaScript", "/Launch"):
                if key in src_root:
                    removed_actions.append(f"/Catalog{key}")
            names = src_root.get("/Names")
            names_obj = names.get_object() if hasattr(names, "get_object") else names
            if names_obj is not None and hasattr(names_obj, "__contains__"):
                for sub in ("/JavaScript", "/EmbeddedFiles"):
                    if sub in names_obj:
                        removed_actions.append(f"/Catalog/Names{sub}")
            acro = src_root.get("/AcroForm")
            acro_obj = acro.get_object() if hasattr(acro, "get_object") else acro
            if acro_obj is not None and hasattr(acro_obj, "__contains__"):
                for sub in ("/XFA", "/AA", "/JS", "/JavaScript"):
                    if sub in acro_obj:
                        removed_actions.append(f"/Catalog/AcroForm{sub}")

        for idx, page in enumerate(reader.pages):
            writer.add_page(page)
            clean_page: Any = writer.pages[idx]
            _strip_dangerous_dict_entries(clean_page, removed_actions, f"/Page[{idx}]")
            annots = clean_page.get("/Annots")
            annots_obj = annots.get_object() if hasattr(annots, "get_object") else annots
            if isinstance(annots_obj, list):
                kept_annots: List[Any] = []
                for annot in annots_obj:
                    annot_obj = annot.get_object() if hasattr(annot, "get_object") else annot
                    drop = False
                    if hasattr(annot_obj, "get"):
                        if annot_obj.get("/AA") is not None:
                            removed_actions.append(f"/Page[{idx}]/Annot/AA")
                            try:
                                del annot_obj["/AA"]
                            except Exception:
                                pass
                        action = annot_obj.get("/A")
                        action_obj = action.get_object() if hasattr(action, "get_object") else action
                        if hasattr(action_obj, "get"):
                            stype = str(action_obj.get("/S", ""))
                            if stype in _DANGEROUS_ACTION_TYPES or "/JS" in action_obj or "/JavaScript" in action_obj:
                                removed_actions.append(f"/Page[{idx}]/Annot{stype or '/A'}")
                                drop = True
                    if not drop:
                        kept_annots.append(annot)
                if len(kept_annots) != len(annots_obj):
                    if kept_annots:
                        from pypdf.generic import ArrayObject

                        clean_page[pypdf.generic.NameObject("/Annots")] = ArrayObject(kept_annots)
                    else:
                        del clean_page["/Annots"]

        # Ensure writer root is scrubbed even if anything was copied over.
        dst_root: Any = getattr(writer, "_root_object", None)
        if dst_root is not None:
            _strip_dangerous_dict_entries(dst_root, removed_actions, "/WriterRoot")

        out_buf = io.BytesIO()
        writer.write(out_buf)
        sanitized_bytes = out_buf.getvalue()
        audit_after = audit_pdf_bytes(sanitized_bytes)
        # Deduplicate while preserving order.
        dedup_removed = list(dict.fromkeys(removed_actions))
        return {
            "ok": audit_after.safe,
            "sanitized_bytes": sanitized_bytes,
            "removed_actions": dedup_removed,
            "audit_before": audit_before,
            "audit_after": audit_after,
        }
    except Exception:
        return {
            "ok": audit_before.safe,
            "sanitized_bytes": bytes(raw_bytes) if audit_before.safe else b"",
            "removed_actions": removed_actions,
            "audit_before": audit_before,
            "audit_after": audit_before if audit_before.safe else None,
        }
