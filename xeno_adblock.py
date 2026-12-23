"""XENO-Browser Ad/Tracker Blocker & Smart Media Extractor.

Zero-dependency fast filter blocking ad networks, analytics beacons, tracking
pixels, and extracting clean media streams (YouTube, Vimeo, HTML5 MP4/WebM,
audio podcasts, and high-res images) for Theater Mode playback.
"""

from __future__ import annotations

import re
import threading
import urllib.parse
from typing import Dict, Optional

BLOCKED_HOST_TOKENS = (
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "googletagmanager.com",
    "google-analytics.com",
    "analytics.google.com",
    "facebook.net",
    "connect.facebook.net",
    "ads.twitter.com",
    "taboola.com",
    "outbrain.com",
    "criteo.com",
    "adnxs.com",
    "scorecardresearch.com",
    "quantserve.com",
    "hotjar.com",
    "mixpanel.com",
    "segment.io",
    "amplitude.com",
    "newrelic.com",
    "sentry.io",
    "amazon-adsystem.com",
    "pubmatic.com",
    "rubiconproject.com",
    "openx.net",
    "casalemedia.com",
    "adsrvr.org",
    "moatads.com",
)

BLOCKED_PATH_RE = re.compile(
    r"(/ads?/|/adserver|/pixel\.|/beacon|/track(ing|er)?/|/telemetry|/sponsored|banner_ad|1x1\.gif)",
    re.IGNORECASE,
)

UI_CHROME_IMAGE_RE = re.compile(
    r"(github\.githubassets\.com|avatars\.githubusercontent\.com|img\.shields\.io|/badge\.svg|favicon\.ico|sprite)",
    re.IGNORECASE,
)

_BLOCKED_DATA_PREFIXES = (
    "data:image/gif;base64,r0lgodlh",
    "data:text/html",
    "data:image/svg+xml",
    "data:application/xhtml+xml",
    "data:application/javascript",
    "data:text/xml",
)

_BLOCKED_PREFIXES = _BLOCKED_DATA_PREFIXES + (
    "javascript:",
    "vbscript:",
    "file:",
    "about:blank",
)

_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")

_YOUTUBE_HOSTS = frozenset({
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
    "youtu.be",
})
_VIMEO_HOSTS = frozenset({"vimeo.com", "www.vimeo.com", "player.vimeo.com"})


def is_ui_chrome_image(url: str) -> bool:
    return bool(UI_CHROME_IMAGE_RE.search(url or ""))


YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_PATH_RE = re.compile(r"^/(?:embed|shorts|live)/([A-Za-z0-9_-]{11})(?:/|$)")
VIMEO_PATH_RE = re.compile(r"^/(?:video/)?(\d{6,12})(?:/|$)")
VIDEO_EXT_RE = re.compile(r"\.(mp4|webm|ogg|mov|m4v)(\?.*)?$", re.IGNORECASE)
AUDIO_EXT_RE = re.compile(r"\.(mp3|wav|ogg|m4a|flac|aac|opus)(\?.*)?$", re.IGNORECASE)


def _clean_url_text(url: str) -> str:
    return _CTRL_CHARS_RE.sub("", (url or "")).strip()


def is_blocked_url(url: str) -> bool:
    if not isinstance(url, str) or not url:
        return True
    cleaned = _clean_url_text(url)
    if not cleaned:
        return True
    low = cleaned.lower()
    if low.startswith(_BLOCKED_PREFIXES):
        return True
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError:
        return True
    scheme = (parsed.scheme or "").lower()
    if scheme in ("javascript", "vbscript", "file"):
        return True
    if scheme == "data" and low.startswith(_BLOCKED_DATA_PREFIXES):
        return True
    host = (parsed.hostname or "").rstrip(".").lower()
    for tok in BLOCKED_HOST_TOKENS:
        if host == tok or host.endswith("." + tok):
            return True
    if BLOCKED_PATH_RE.search(parsed.path or ""):
        return True
    return False


def extract_youtube_id(url: str) -> Optional[str]:
    cleaned = _clean_url_text(url)
    if not cleaned:
        return None
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    host = (parsed.hostname or "").rstrip(".").lower()
    if host not in _YOUTUBE_HOSTS:
        return None
    path = parsed.path or ""
    if host == "youtu.be":
        cand = path.lstrip("/").split("/", 1)[0]
        return cand if YOUTUBE_ID_RE.match(cand) else None
    if path == "/watch":
        qs = urllib.parse.parse_qs(parsed.query)
        vals = qs.get("v") or []
        if vals and YOUTUBE_ID_RE.match(vals[0]):
            return vals[0]
        return None
    m = YOUTUBE_PATH_RE.match(path)
    return m.group(1) if m else None


def extract_vimeo_id(url: str) -> Optional[str]:
    cleaned = _clean_url_text(url)
    if not cleaned:
        return None
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    host = (parsed.hostname or "").rstrip(".").lower()
    if host not in _VIMEO_HOSTS:
        return None
    m = VIMEO_PATH_RE.match(parsed.path or "")
    return m.group(1) if m else None


def classify_media_url(url: str, title: str = "") -> Optional[Dict[str, str]]:
    if not url or is_blocked_url(url):
        return None
    cleaned = _clean_url_text(url)
    try:
        parsed = urllib.parse.urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    yt = extract_youtube_id(cleaned)
    if yt:
        return {
            "kind": "youtube",
            "id": yt,
            "url": cleaned,
            "embed": f"https://www.youtube-nocookie.com/embed/{yt}?rel=0&modestbranding=1",
            "thumb": f"https://i.ytimg.com/vi/{yt}/hqdefault.jpg",
            "title": title or f"YouTube Video ({yt})",
        }
    vm = extract_vimeo_id(cleaned)
    if vm:
        return {
            "kind": "vimeo",
            "id": vm,
            "url": cleaned,
            "embed": f"https://player.vimeo.com/video/{vm}?dnt=1",
            "thumb": "",
            "title": title or f"Vimeo Video ({vm})",
        }
    if VIDEO_EXT_RE.search(parsed.path or ""):
        return {"kind": "video", "url": cleaned, "title": title or cleaned.rsplit("/", 1)[-1]}
    if AUDIO_EXT_RE.search(parsed.path or ""):
        return {"kind": "audio", "url": cleaned, "title": title or cleaned.rsplit("/", 1)[-1]}
    return None


_GSUB_LOCK = threading.Lock()
_GSUB_SHIELD_INSTANCE = None


def classify_url_gsub(url: str) -> str:
    """Opt-in zero-JS OpenType GSUB (LookupType 4 + 6) URL badge classifier."""
    global _GSUB_SHIELD_INSTANCE
    if _GSUB_SHIELD_INSTANCE is None:
        with _GSUB_LOCK:
            if _GSUB_SHIELD_INSTANCE is None:
                import xeno_gsub_shield
                otf, meta = xeno_gsub_shield.build_gsub_shield_otf()
                _GSUB_SHIELD_INSTANCE = xeno_gsub_shield.GSUBShieldShaper(otf, meta)
    return _GSUB_SHIELD_INSTANCE.classify(url or "")
