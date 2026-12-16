"""Built-in XENO-Browser Module: Reading Time & Word Count Badge."""

from __future__ import annotations

from typing import Any, Dict

XENO_MODULE = {
    "id": "reading-time",
    "name": "Reading Time & Stats",
    "version": "1.0",
    "description": "Computes clean word count and estimated reading time (~220 wpm) for Reader Mode.",
    "enabled": True,
}


def on_document(doc: Dict[str, Any]) -> Dict[str, Any]:
    blocks = doc.get("blocks") or []
    words = sum(len(str(b.get("text", "")).split()) for b in blocks if b.get("tag") not in ("media", "img"))
    if words >= 40:
        mins = max(1, round(words / 220))
        doc["reading_stats"] = f"{words} words · ~{mins} min read"
    return doc
