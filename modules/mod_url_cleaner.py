"""Built-in XENO-Browser Module: Privacy URL Tracker Stripper (utm_*, fbclid, gclid, yt si)."""

from __future__ import annotations

import urllib.parse

XENO_MODULE = {
    "id": "url-cleaner",
    "name": "Privacy URL Cleaner",
    "version": "1.1",
    "description": "Strips tracking query parameters (utm_*, fbclid, gclid, mc_cid, ref_src, and YouTube si) before fetch.",
    "enabled": True,
}

TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid",
    "ref_src", "ref_url", "igshid", "yclid", "_hsenc", "_hsmi",
}
_YOUTUBE_HOSTS = frozenset({"youtube.com", "youtu.be"})


def _is_youtube_host(host: str) -> bool:
    h = (host or "").rstrip(".").lower()
    return h in _YOUTUBE_HOSTS or h.endswith(".youtube.com")


def on_url(url: str) -> str:
    try:
        p = urllib.parse.urlparse(url)
    except ValueError:
        return url
    if not p.query:
        return url
    is_yt = _is_youtube_host(p.hostname or "")
    raw_items = p.query.split("&")
    kept: list[str] = []
    removed = False
    for item in raw_items:
        if not item:
            kept.append(item)
            continue
        raw_key = item.split("=", 1)[0]
        k = urllib.parse.unquote_plus(raw_key).lower()
        if k.startswith("utm_") or k in TRACKING_PARAMS or (is_yt and k == "si"):
            removed = True
        else:
            kept.append(item)
    if not removed:
        return url
    new_q = "&".join(kept)
    return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, p.params, new_q, p.fragment))
