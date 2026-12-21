#!/usr/bin/env python3
"""XENO-PDF-SHIELD (M6): Zero-JS ISO 32000-1 PDF auditor & sandboxed
/FunctionType 4 shader renderer backed by XVMPageArena.

- Blocks dangerous PDF actions/names (decoding PDF #XX hex-escaped names!):
  /JS, /JavaScript, /OpenAction, /AA, /Launch, /RichMedia, /EmbeddedFiles.
- Counts /Subtype /Image occurrences.
- Extracts /FunctionType 4 PostScript Calculator streams, enforces strict
  operator whitelist, operand stack <= 100, and instruction budget.
- Renders /ShadingType 1 previews to RGB/PPM bytes and caches in XVMPageArena.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from xvm_arena import XVMPageArena

FORBIDDEN_PDF_NAMES = (
    "/JS",
    "/JavaScript",
    "/OpenAction",
    "/AA",
    "/Launch",
    "/RichMedia",
    "/EmbeddedFiles",
)

ALLOWED_TYPE4_OPS = frozenset({
    "add", "sub", "mul", "neg", "exch", "dup", "index", "pop", "min", "max", "roll",
    "abs", "cvi",
})

_NAME_TOKEN_RE = re.compile(rb"/[A-Za-z0-9#_.+\-]+")
_HEX_ESC_RE = re.compile(rb"#([0-9A-Fa-f]{2})")
_OBJ_RE = re.compile(rb"(\d+)\s+\d+\s+obj\b(.*?)endobj", re.S)
_STREAM_RE = re.compile(rb"<<(.*?)>>\s*stream\r?\n(.*?)\r?\nendstream", re.S)


def _decode_pdf_name(raw_name: bytes) -> str:
    decoded = _HEX_ESC_RE.sub(lambda m: bytes([int(m.group(1), 16)]), raw_name)
    return decoded.decode("latin-1")


@dataclass
class PDFAuditResult:
    safe: bool
    blocked_names: List[str]
    image_count: int
    type4_streams: List[str]
    domains: List[Tuple[float, float, float, float]]
    sha256: str


def audit_pdf_bytes(pdf_bytes: bytes) -> PDFAuditResult:
    """Audit raw PDF bytes for forbidden active content and extract Type 4 streams."""
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF header (missing %PDF-)")

    names = [_decode_pdf_name(m.group(0)) for m in _NAME_TOKEN_RE.finditer(pdf_bytes)]
    blocked: List[str] = []
    forbidden_set = set(FORBIDDEN_PDF_NAMES)
    for nm in names:
        if nm in forbidden_set and nm not in blocked:
            blocked.append(nm)

    # Count /Subtype /Image pairs (normalized for hex escaping)
    image_count = 0
    for i in range(len(names) - 1):
        if names[i] == "/Subtype" and names[i + 1] == "/Image":
            image_count += 1

    type4_streams: List[str] = []
    domains: List[Tuple[float, float, float, float]] = []
    for _obj_m in _OBJ_RE.finditer(pdf_bytes):
        body = _obj_m.group(2)
        sm = _STREAM_RE.search(body)
        if not sm:
            continue
        hdr_raw, payload = sm.group(1), sm.group(2)
        hdr_names = [_decode_pdf_name(m.group(0)) for m in _NAME_TOKEN_RE.finditer(hdr_raw)]
        if re.search(rb"/FunctionType\s+4\b", hdr_raw) or ("/FunctionType" in hdr_names and b"4" in hdr_raw):
            if re.search(rb"/FunctionType\s+4\b", hdr_raw):
                dom_m = re.search(
                    rb"/Domain\s*\[\s*([^\]]+)\]", hdr_raw
                )
                dom = (0.0, 1.0, 0.0, 1.0)
                if dom_m:
                    vals = [float(x) for x in dom_m.group(1).split()]
                    if len(vals) == 4:
                        dom = (vals[0], vals[1], vals[2], vals[3])
                type4_streams.append(payload.decode("ascii", errors="strict").strip())
                domains.append(dom)

    return PDFAuditResult(
        safe=(len(blocked) == 0),
        blocked_names=blocked,
        image_count=image_count,
        type4_streams=type4_streams,
        domains=domains,
        sha256=hashlib.sha256(pdf_bytes).hexdigest(),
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
    s = ps_code.strip()
    if not (s.startswith("{") and s.endswith("}")):
        raise ValueError("Type 4 function must be enclosed in '{ ... }'")
    tokens = s[1:-1].split()
    if len(tokens) > max_ops:
        raise ValueError(f"Type 4 instruction budget exceeded: {len(tokens)} > {max_ops}")

    stack: List[float] = [float(x), float(y)]
    for tok in tokens:
        if tok in ("add", "sub", "mul", "min", "max"):
            if len(stack) < 2:
                raise ValueError(f"Stack underflow on {tok}")
            b = stack.pop()
            a = stack.pop()
            if tok == "add":
                stack.append(a + b)
            elif tok == "sub":
                stack.append(a - b)
            elif tok == "mul":
                stack.append(a * b)
            elif tok == "min":
                stack.append(a if a < b else b)
            else:
                stack.append(a if a > b else b)
        elif tok == "neg":
            if not stack:
                raise ValueError("Stack underflow on neg")
            stack[-1] = -stack[-1]
        elif tok == "abs":
            if not stack:
                raise ValueError("Stack underflow on abs")
            stack[-1] = abs(stack[-1])
        elif tok == "cvi":
            if not stack:
                raise ValueError("Stack underflow on cvi")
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
            n = int(stack.pop())
            if n < 0 or n >= len(stack):
                raise ValueError(f"index {n} out of range")
            stack.append(stack[-1 - n])
        elif tok == "roll":
            if len(stack) < 2:
                raise ValueError("Stack underflow on roll")
            j = int(stack.pop())
            n = int(stack.pop())
            if n < 0 or n > len(stack):
                raise ValueError(f"roll n={n} out of range")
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
    return (
        max(0.0, min(1.0, stack[0])),
        max(0.0, min(1.0, stack[1])),
        max(0.0, min(1.0, stack[2])),
    )


def render_type4_ppm_and_cache(
    pdf_bytes: bytes,
    arena: XVMPageArena,
    cache_key: str,
    width: int = 32,
    height: int = 32,
    max_ops: int = 4096,
) -> Dict[str, object]:
    """Audit PDF, render its first /FunctionType 4 shader to P6 PPM, and cache in XVMPageArena."""
    audit = audit_pdf_bytes(pdf_bytes)
    if not audit.safe:
        raise PermissionError(f"XENO-PDF-SHIELD blocked active PDF content: {audit.blocked_names}")
    if not audit.type4_streams:
        raise ValueError("PDF contains no /FunctionType 4 shading stream")

    ps_code = audit.type4_streams[0]
    x0, x1, y0, y1 = audit.domains[0]
    rgb = bytearray(width * height * 3)
    idx = 0
    for iy in range(height):
        yv = y0 + (y1 - y0) * (iy / max(1, height - 1))
        for ix in range(width):
            xv = x0 + (x1 - x0) * (ix / max(1, width - 1))
            r, g, b = eval_type4_sandboxed(ps_code, xv, yv, max_stack=100, max_ops=max_ops)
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
