"""Built-in XENO-Browser Module: ArXiv & GitHub Research Companion."""

from __future__ import annotations

import re
from typing import Any, Dict

XENO_MODULE = {
    "id": "research-companion",
    "name": "ArXiv & GitHub Companion",
    "version": "1.0",
    "description": "Adds 1-click PDF/HTML5 shortcuts on ArXiv papers and raw README/Releases links on GitHub repos.",
    "enabled": True,
}


def on_document(doc: Dict[str, Any]) -> Dict[str, Any]:
    url = str(doc.get("url", ""))
    blocks = list(doc.get("blocks") or [])
    m_ax = re.search(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5})", url)
    if m_ax:
        aid = m_ax.group(1)
        blocks.insert(0, {
            "tag": "blockquote",
            "text": f"ArXiv Companion ({aid}) — Quick Research Links:",
            "links": [
                {"text": "Open HTML5 Version", "href": f"https://arxiv.org/html/{aid}"},
                {"text": "Download PDF", "href": f"https://arxiv.org/pdf/{aid}.pdf"},
            ],
            "height": 48.0,
            "margin": 10.0,
        })
        doc["blocks"] = blocks
    return doc
