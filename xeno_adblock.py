"""XENO-Browser Ad/Tracker Blocker & Smart Media Extractor.

Zero-dependency fast filter blocking ad networks, analytics beacons, tracking
pixels, and extracting clean media streams (YouTube, Vimeo, HTML5 MP4/WebM,
audio podcasts, and high-res images) for Theater Mode playback.
"""

from __future__ import annotations

import collections
import dataclasses
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.parse
from typing import Any, Deque, Dict, Iterable, List, Optional, Sequence, Tuple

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


# ---------------------------------------------------------------------------
# Adblock Engine v2 — EasyList subset compiler, allowlist, custom rules,
# live ring-buffer blocked event log & cosmetic CSS injector.
# ---------------------------------------------------------------------------

_UNSAFE_CSS_SELECTOR_RE = re.compile(r"[{};<>\\/\x00-\x1f\x7f@]|/\*|\*/")
_DOMAIN_RULE_CHARS_RE = re.compile(r"^[a-z0-9.-]+$")
_DEFAULT_BLOCK_LOG_CAP = 200

DEFAULT_EASYLIST_RULES: Tuple[str, ...] = (
    "! XENO-Browser v8 default EasyList subset",
    "||doubleclick.net^",
    "||googlesyndication.com^",
    "||googleadservices.com^",
    "||googletagmanager.com^",
    "||google-analytics.com^",
    "||taboola.com^",
    "||outbrain.com^",
    "||criteo.com^",
    "||adnxs.com^",
    "||scorecardresearch.com^",
    "||quantserve.com^",
    "||hotjar.com^",
    "||mixpanel.com^",
    "||amazon-adsystem.com^",
    "||pubmatic.com^",
    "||rubiconproject.com^",
    "||openx.net^",
    "||adsrvr.org^",
    "||moatads.com^",
    "##.ad-banner",
    "##.ad-container",
    "##.advertisement",
    "##.sponsored-content",
)


def _atomic_write_json_adblock(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".xeno_adblock_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _normalize_host(host_or_url: str) -> str:
    raw = _clean_url_text(host_or_url)
    if not raw:
        return ""
    if "://" in raw:
        try:
            parsed = urllib.parse.urlparse(raw)
        except ValueError:
            return ""
        return (parsed.hostname or "").rstrip(".").lower()
    # Bare host or host:port or host/path
    candidate = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    try:
        parsed = urllib.parse.urlparse(f"http://{candidate}")
    except ValueError:
        return ""
    return (parsed.hostname or "").rstrip(".").lower()


def _host_matches(host: str, domain: str) -> bool:
    if not host or not domain:
        return False
    return host == domain or host.endswith("." + domain)


def _is_safe_css_selector(selector: str) -> bool:
    sel = (selector or "").strip()
    if not sel or len(sel) > 256:
        return False
    if _UNSAFE_CSS_SELECTOR_RE.search(sel):
        return False
    return True


def _easylist_pattern_to_regex(pattern: str, domain_anchor: bool) -> re.Pattern[str]:
    out: List[str] = []
    if domain_anchor:
        out.append(r"^[a-z][a-z0-9+.-]*://(?:[^/@]*@)?(?:[^/]*\.)?")
    elif pattern.startswith("|"):
        out.append("^")
        pattern = pattern[1:]
    end_anchor = False
    if pattern.endswith("|"):
        end_anchor = True
        pattern = pattern[:-1]

    for ch in pattern:
        if ch == "*":
            out.append(".*")
        elif ch == "^":
            out.append(r"(?:[^A-Za-z0-9_.%-]|$)")
        else:
            out.append(re.escape(ch))
    if end_anchor:
        out.append("$")
    return re.compile("".join(out), re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class CompiledRule:
    raw: str
    is_exception: bool
    domain_anchor: bool
    domain: str
    pattern: str
    third_party_only: bool
    first_party_only: bool
    include_domains: Tuple[str, ...]
    exclude_domains: Tuple[str, ...]
    regex: re.Pattern[str]

    def matches(self, request_url: str, request_host: str, document_host: str) -> bool:
        if self.third_party_only or self.first_party_only:
            if not document_host or not request_host:
                return False
            same_site = _host_matches(request_host, document_host) or _host_matches(document_host, request_host)
            if self.third_party_only and same_site:
                return False
            if self.first_party_only and not same_site:
                return False

        if self.include_domains:
            if not any(_host_matches(document_host, d) for d in self.include_domains):
                return False
        if self.exclude_domains:
            if any(_host_matches(document_host, d) for d in self.exclude_domains):
                return False

        if self.domain and not _host_matches(request_host, self.domain):
            return False

        return bool(self.regex.search(request_url))


@dataclasses.dataclass(frozen=True)
class CosmeticRule:
    raw: str
    domains: Tuple[str, ...]
    exclude_domains: Tuple[str, ...]
    selector: str

    def matches_host(self, host: str) -> bool:
        if self.domains:
            if not any(_host_matches(host, d) for d in self.domains):
                return False
        if self.exclude_domains:
            if any(_host_matches(host, d) for d in self.exclude_domains):
                return False
        return True


def _parse_single_rule(raw_line: str) -> Tuple[Optional[CompiledRule], Optional[CosmeticRule]]:
    line = (raw_line or "").strip()
    if not line:
        return None, None
    if line.startswith("!"):
        return None, None
    # Element hiding exception rules (#@#) are skipped cleanly as non-blocking
    if "#@#" in line or "#?#" in line:
        return None, None
    # Cosmetic element-hiding rule: [domains]##selector
    if "##" in line:
        domain_part, selector_part = line.split("##", 1)
        selector = selector_part.strip()
        if not _is_safe_css_selector(selector):
            return None, None
        inc_domains: List[str] = []
        exc_domains: List[str] = []
        if domain_part.strip():
            for tok in domain_part.split(","):
                d = tok.strip().lower().rstrip(".")
                if not d:
                    continue
                if d.startswith("~"):
                    clean_d = d[1:]
                    if _DOMAIN_RULE_CHARS_RE.match(clean_d):
                        exc_domains.append(clean_d)
                elif _DOMAIN_RULE_CHARS_RE.match(d):
                    inc_domains.append(d)
            if not inc_domains and not exc_domains:
                return None, None
        return None, CosmeticRule(
            raw=line,
            domains=tuple(inc_domains),
            exclude_domains=tuple(exc_domains),
            selector=selector,
        )
    # Plain `#` comment (after cosmetic `##` check)
    if line.startswith("#"):
        return None, None

    is_exception = False
    body = line
    if body.startswith("@@"):
        is_exception = True
        body = body[2:].strip()
        if not body:
            return None, None

    third_party_only = False
    first_party_only = False
    include_domains: List[str] = []
    exclude_domains: List[str] = []
    if "$" in body:
        pat_part, opts_part = body.rsplit("$", 1)
        body = pat_part.strip()
        for opt in opts_part.split(","):
            o = opt.strip().lower()
            if o in ("third-party", "3p"):
                third_party_only = True
            elif o in ("~third-party", "first-party", "1p"):
                first_party_only = True
            elif o.startswith("domain="):
                for dt in o[7:].split("|"):
                    d = dt.strip().lower().rstrip(".")
                    if not d:
                        continue
                    if d.startswith("~"):
                        cd = d[1:]
                        if _DOMAIN_RULE_CHARS_RE.match(cd):
                            exclude_domains.append(cd)
                    elif _DOMAIN_RULE_CHARS_RE.match(d):
                        include_domains.append(d)

    if not body:
        return None, None

    domain_anchor = False
    domain = ""
    pattern = body
    if body.startswith("||"):
        domain_anchor = True
        pattern = body[2:]
        # Extract leading domain when the rule anchors a hostname
        dom_match = re.match(r"^([A-Za-z0-9.-]+)(?:[/?^|$]|$)", pattern)
        if dom_match:
            cand = dom_match.group(1).lower().rstrip(".")
            if _DOMAIN_RULE_CHARS_RE.match(cand) and "." in cand:
                domain = cand

    try:
        regex = _easylist_pattern_to_regex(pattern, domain_anchor)
    except re.error:
        return None, None

    return (
        CompiledRule(
            raw=line,
            is_exception=is_exception,
            domain_anchor=domain_anchor,
            domain=domain,
            pattern=pattern,
            third_party_only=third_party_only,
            first_party_only=first_party_only,
            include_domains=tuple(include_domains),
            exclude_domains=tuple(exclude_domains),
            regex=regex,
        ),
        None,
    )


def compile_easylist_rules(lines: Iterable[str]) -> Tuple[List[CompiledRule], List[CosmeticRule]]:
    """Compile EasyList-compatible network and cosmetic rules."""
    net_rules: List[CompiledRule] = []
    cosmetic_rules: List[CosmeticRule] = []
    for raw in lines:
        net, cos = _parse_single_rule(raw)
        if net is not None:
            net_rules.append(net)
        elif cos is not None:
            cosmetic_rules.append(cos)
    return net_rules, cosmetic_rules


class AdblockEngine:
    """Thread-safe Adblock v2 engine with EasyList compiler, allowlist, custom rules & event log."""

    def __init__(
        self,
        rules: Optional[Sequence[str]] = None,
        *,
        state_path: Optional[str] = None,
        max_log: int = _DEFAULT_BLOCK_LOG_CAP,
        use_builtin_filter: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._base_rules: List[str] = list(rules) if rules is not None else list(DEFAULT_EASYLIST_RULES)
        self._custom_rules: List[str] = []
        self._paused_sites: set[str] = set()
        self._state_path = os.path.abspath(state_path) if state_path else None
        self._max_log = max(1, int(max_log))
        self._blocked_log: Deque[Dict[str, Any]] = collections.deque(maxlen=self._max_log)
        self._total_blocked = 0
        self._use_builtin_filter = bool(use_builtin_filter)
        self._block_rules: List[CompiledRule] = []
        self._exception_rules: List[CompiledRule] = []
        self._cosmetic_rules: List[CosmeticRule] = []
        if self._state_path and os.path.isfile(self._state_path):
            self.load_state(self._state_path)
        else:
            self._recompile()

    def _recompile(self) -> None:
        net, cos = compile_easylist_rules([*self._base_rules, *self._custom_rules])
        self._exception_rules = [r for r in net if r.is_exception]
        self._block_rules = [r for r in net if not r.is_exception]
        self._cosmetic_rules = cos

    def save_state(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._state_path
        if not target:
            raise ValueError("No state_path configured for AdblockEngine.save_state()")
        with self._lock:
            payload = {
                "version": 2,
                "paused_sites": sorted(self._paused_sites),
                "custom_rules": list(self._custom_rules),
            }
        _atomic_write_json_adblock(target, payload)

    def load_state(self, path: Optional[str] = None) -> None:
        target = os.path.abspath(path) if path else self._state_path
        if not target or not os.path.isfile(target):
            return
        try:
            with open(target, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except Exception:
            return
        if not isinstance(doc, dict):
            return
        with self._lock:
            paused = doc.get("paused_sites", [])
            if isinstance(paused, list):
                self._paused_sites = {h for h in (_normalize_host(str(x)) for x in paused) if h}
            custom = doc.get("custom_rules", [])
            if isinstance(custom, list):
                self._custom_rules = [str(r).strip() for r in custom if str(r).strip()]
            self._recompile()

    def pause_site(self, host_or_url: str) -> str:
        host = _normalize_host(host_or_url)
        if not host:
            raise ValueError(f"Invalid host for allowlist: {host_or_url!r}")
        with self._lock:
            self._paused_sites.add(host)
            if self._state_path:
                self.save_state()
        return host

    def resume_site(self, host_or_url: str) -> bool:
        host = _normalize_host(host_or_url)
        with self._lock:
            if host not in self._paused_sites:
                return False
            self._paused_sites.discard(host)
            if self._state_path:
                self.save_state()
            return True

    def is_site_paused(self, host_or_url: str) -> bool:
        host = _normalize_host(host_or_url)
        if not host:
            return False
        with self._lock:
            return any(_host_matches(host, paused) for paused in self._paused_sites)

    def list_paused_sites(self) -> List[str]:
        with self._lock:
            return sorted(self._paused_sites)

    def add_custom_rule(self, rule: str) -> bool:
        clean = (rule or "").strip()
        if not clean:
            return False
        net, cos = _parse_single_rule(clean)
        if net is None and cos is None:
            return False
        with self._lock:
            if clean in self._custom_rules:
                return False
            self._custom_rules.append(clean)
            self._recompile()
            if self._state_path:
                self.save_state()
            return True

    def remove_custom_rule(self, rule: str) -> bool:
        clean = (rule or "").strip()
        with self._lock:
            if clean not in self._custom_rules:
                return False
            self._custom_rules.remove(clean)
            self._recompile()
            if self._state_path:
                self.save_state()
            return True

    def list_custom_rules(self) -> List[str]:
        with self._lock:
            return list(self._custom_rules)

    def record_blocked(
        self,
        url: str,
        *,
        document_url: str = "",
        reason: str = "rule",
        rule: str = "",
    ) -> Dict[str, Any]:
        event: Dict[str, Any] = {
            "timestamp": time.time(),
            "url": _clean_url_text(str(url or "")),
            "host": _normalize_host(str(url or "")),
            "document_url": _clean_url_text(str(document_url or "")),
            "reason": str(reason or "rule"),
            "rule": str(rule or ""),
        }
        with self._lock:
            self._blocked_log.append(event)
            self._total_blocked += 1
        return dict(event)

    def get_blocked_log(self, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(reversed(self._blocked_log))
        if limit is not None:
            items = items[: max(0, int(limit))]
        return [dict(item) for item in items]

    def clear_blocked_log(self) -> None:
        with self._lock:
            self._blocked_log.clear()

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "total_blocked": self._total_blocked,
                "log_size": len(self._blocked_log),
                "log_capacity": self._max_log,
                "block_rules": len(self._block_rules),
                "exception_rules": len(self._exception_rules),
                "cosmetic_rules": len(self._cosmetic_rules),
                "custom_rules": len(self._custom_rules),
                "paused_sites": len(self._paused_sites),
            }

    def evaluate_url(self, request_url: str, document_url: str = "") -> Tuple[bool, str, str]:
        cleaned = _clean_url_text(request_url) if isinstance(request_url, str) else ""
        if not cleaned:
            return True, "invalid_url", ""
        low = cleaned.lower()
        # Never bypass dangerous scheme blocking even when a site shield is paused.
        if low.startswith(_BLOCKED_PREFIXES):
            return True, "dangerous_scheme", low.split(":", 1)[0]

        doc_host = _normalize_host(document_url)
        req_host = _normalize_host(cleaned)

        with self._lock:
            if doc_host and any(_host_matches(doc_host, p) for p in self._paused_sites):
                return False, "site_paused", doc_host
            for exc_rule in self._exception_rules:
                if exc_rule.matches(cleaned, req_host, doc_host):
                    return False, "exception", exc_rule.raw
            for blk_rule in self._block_rules:
                if blk_rule.matches(cleaned, req_host, doc_host):
                    return True, "rule", blk_rule.raw

        if self._use_builtin_filter and is_blocked_url(cleaned):
            return True, "builtin", "builtin_filter"
        return False, "allowed", ""

    def should_block_url(
        self,
        request_url: str,
        document_url: str = "",
        *,
        record: bool = False,
    ) -> bool:
        blocked, reason, matched_rule = self.evaluate_url(request_url, document_url)
        if blocked and record:
            self.record_blocked(request_url, document_url=document_url, reason=reason, rule=matched_rule)
        return blocked

    def build_cosmetic_css(self, host: str) -> str:
        norm_host = _normalize_host(host)
        with self._lock:
            if norm_host and any(_host_matches(norm_host, p) for p in self._paused_sites):
                return ""
            selectors: List[str] = []
            seen: set[str] = set()
            for rule in self._cosmetic_rules:
                if not rule.matches_host(norm_host):
                    continue
                if rule.selector in seen or not _is_safe_css_selector(rule.selector):
                    continue
                seen.add(rule.selector)
                selectors.append(rule.selector)
        if not selectors:
            return ""
        return f"{', '.join(selectors)} {{ display: none !important; }}\n"


_DEFAULT_ENGINE = AdblockEngine()


def should_block_url(
    request_url: str,
    document_url: str = "",
    engine: Optional[AdblockEngine] = None,
) -> bool:
    """Evaluate a request URL against EasyList rules, allowlist, and built-in filters."""
    target = engine if engine is not None else _DEFAULT_ENGINE
    return target.should_block_url(request_url, document_url)


def build_cosmetic_css(host: str, engine: Optional[AdblockEngine] = None) -> str:
    """Build safe cosmetic element-hiding CSS for the given host."""
    target = engine if engine is not None else _DEFAULT_ENGINE
    return target.build_cosmetic_css(host)
