"""Built-in XENO-Browser Module: Privacy URL Tracker Stripper (utm_*, fbclid, gclid, si)."""

from __future__ import annotations

import urllib.parse

XENO_MODULE = {
    "id": "url-cleaner",
    "name": "Privacy URL Cleaner",
    "version": "1.0",
    "description": "Strips tracking query parameters (utm_*, fbclid, gclid, mc_cid, si, ref_src) before fetch.",
    "enabled": True,
}

TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid",
    "ref_src", "ref_url", "igshid", "si", "yclid", "_hsenc", "_hsmi",
}


def on_url(url: str) -> str:
    p = urllib.parse.urlparse(url)
    if not p.query:
        return url
    pairs = urllib.parse.parse_qsl(p.query, keep_blank_values=True)
    cleaned = [
        (k, v) for k, v in pairs
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    ]
    if len(cleaned) == len(pairs):
        return url
    new_q = urllib.parse.urlencode(cleaned)
    return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, p.params, new_q, p.fragment))
