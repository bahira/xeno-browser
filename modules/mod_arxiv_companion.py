"""Built-in XENO-Browser Module: ArXiv Research Companion."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict

XENO_MODULE = {
    "id": "research-companion",
    "name": "ArXiv Research Companion",
    "version": "1.1",
    "description": "Adds 1-click HTML5 and PDF quick-access shortcuts on ArXiv paper pages.",
    "enabled": True,
}

_ARXIV_PATH_RE = re.compile(r"^/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)(?:\.pdf)?(?:/|$)")


def on_document(doc: Dict[str, Any]) -> Dict[str, Any]:
    url = str(doc.get("url", ""))
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return doc
    host = (parsed.hostname or "").rstrip(".").lower()
    if host != "arxiv.org" and not host.endswith(".arxiv.org"):
        return doc
    m_ax = _ARXIV_PATH_RE.match(parsed.path or "")
    if not m_ax:
        return doc
    aid = m_ax.group(1)
    marker = f"ArXiv Companion ({aid})"
    blocks = list(doc.get("blocks") or [])
    if any(marker in str(b.get("text", "")) for b in blocks if isinstance(b, dict)):
        return doc
    blocks.insert(0, {
        "tag": "blockquote",
        "text": f"{marker} — Quick Research Links:",
        "links": [
            {"text": "Open HTML5 Version", "href": f"https://arxiv.org/html/{aid}"},
            {"text": "Download PDF", "href": f"https://arxiv.org/pdf/{aid}.pdf"},
        ],
        "height": 48.0,
        "margin": 10.0,
    })
    doc["blocks"] = blocks
    return doc
