"""XENO-Browser Ad/Tracker Blocker & Smart Media Extractor.

Zero-dependency fast filter blocking ad networks, analytics beacons, tracking
pixels, and extracting clean media streams (YouTube, Vimeo, HTML5 MP4/WebM,
audio podcasts, and high-res images) for Theater Mode playback.
"""

from __future__ import annotations

import re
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
    r"(/ads?/|/adserver|/pixel\.|/beacon|/track(ing|er)?/|/telemetry|/sponsored|banner_ad|1x1\.gif|/githubassets\.com/assets/|github\.githubassets\.com/images/modules/site/)",
    re.IGNORECASE,
)

UI_CHROME_IMAGE_RE = re.compile(
    r"(github\.githubassets\.com|avatars\.githubusercontent\.com|img\.shields\.io|/badge\.svg|favicon\.ico|sprite)",
    re.IGNORECASE,
)


def is_ui_chrome_image(url: str) -> bool:
    return bool(UI_CHROME_IMAGE_RE.search(url or ""))

YOUTUBE_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)
VIMEO_RE = re.compile(r"vimeo\.com/(?:video/)?(\d{6,12})")
VIDEO_EXT_RE = re.compile(r"\.(mp4|webm|ogg|mov|m4v)(\?.*)?$", re.IGNORECASE)
AUDIO_EXT_RE = re.compile(r"\.(mp3|wav|ogg|m4a|flac|aac|opus)(\?.*)?$", re.IGNORECASE)


def is_blocked_url(url: str) -> bool:
    if not url:
        return True
    u = url.lower()
    if u.startswith(("data:image/gif;base64,r0lgodlh", "javascript:", "about:blank")):
        return True
    parsed = urllib.parse.urlparse(u)
    host = parsed.netloc
    for tok in BLOCKED_HOST_TOKENS:
        if host == tok or host.endswith("." + tok):
            return True
    if BLOCKED_PATH_RE.search(parsed.path or ""):
        return True
    return False


def extract_youtube_id(url: str) -> Optional[str]:
    m = YOUTUBE_RE.search(url or "")
    return m.group(1) if m else None


def extract_vimeo_id(url: str) -> Optional[str]:
    m = VIMEO_RE.search(url or "")
    return m.group(1) if m else None


def classify_media_url(url: str, title: str = "") -> Optional[Dict[str, str]]:
    if not url or is_blocked_url(url):
        return None
    yt = extract_youtube_id(url)
    if yt:
        return {
            "kind": "youtube",
            "id": yt,
            "url": url,
            "embed": f"https://www.youtube-nocookie.com/embed/{yt}?rel=0&modestbranding=1",
            "thumb": f"https://i.ytimg.com/vi/{yt}/hqdefault.jpg",
            "title": title or f"YouTube Video ({yt})",
        }
    vm = extract_vimeo_id(url)
    if vm:
        return {
            "kind": "vimeo",
            "id": vm,
            "url": url,
            "embed": f"https://player.vimeo.com/video/{vm}?dnt=1",
            "thumb": "",
            "title": title or f"Vimeo Video ({vm})",
        }
    if VIDEO_EXT_RE.search(url):
        return {"kind": "video", "url": url, "title": title or url.rsplit("/", 1)[-1]}
    if AUDIO_EXT_RE.search(url):
        return {"kind": "audio", "url": url, "title": title or url.rsplit("/", 1)[-1]}
    return None


_GSUB_SHIELD_INSTANCE = None


def classify_url_gsub(url: str) -> str:
    """Opt-in zero-JS OpenType GSUB (LookupType 4 + 6) URL badge classifier."""
    global _GSUB_SHIELD_INSTANCE
    if _GSUB_SHIELD_INSTANCE is None:
        import xeno_gsub_shield
        otf, meta = xeno_gsub_shield.build_gsub_shield_otf()
        _GSUB_SHIELD_INSTANCE = xeno_gsub_shield.GSUBShieldShaper(otf, meta)
    return _GSUB_SHIELD_INSTANCE.classify(url or "")
