"""XENO-Browser v11.0.0 Protocols, Formats, Diagnostics & Web Tooling (pure stdlib).

Implements:
  - #381 Gemini / Gemtext parser, strict-CSP HTML renderer, TLS TOFU fetcher
  - #382 Gopher menu parser, strict-CSP HTML renderer, bounded fetcher
  - #383 Opt-in local IPFS gateway resolver (strictly 127.0.0.1:8080, SSRF-safe)
  - #384 ActivityPub JSON feed parser & strict-CSP HTML renderer
  - #386 XXE-safe OPDS 1.2 Atom & OPDS 2.0 JSON catalog parser
  - #387 XXE-safe OPML 2.0 import & export
  - #389 WebMCP declarative page action extractor & validator
  - #390 XXE-safe OpenSearch XML parser & bang generator
  - #392 Local dev CA / mkcert TLS authority badge classifier
  - #393 /.well-known/ parsers (RFC 9116 security.txt & generic payloads)
  - #395 Zensical / MkDocs static documentation site exporter
  - #396 Self-hosted Read-It-Later request builder (Wallabag, Linkding, Shaarli)
  - #397 HTTP cache header validator
  - #398 Element Picker cosmetic Adblock rule JS generator
  - #399 Signed declarative recipe bundle export & verify (HMAC/SHA-256)
  - #400 Synthetic web regression test corpus
  - #182 Bounded REST / GraphQL request builder & response formatter
  - #183 HTTP security header + TLS deep inspector
  - #184 HAR 1.2 exporter with automatic cookie/auth/query redaction
  - #185 Responsive mobile viewport presets
  - #187 OpenAPI / sitemap.xml / robots.txt / llms.txt detector & parser
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import hmac
import html
import json
import os
import re
import socket
import ssl
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

STRICT_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:;\">"
)

_MAX_XML_BYTES = 4 * 1024 * 1024
_MAX_JSON_BYTES = 4 * 1024 * 1024
_MAX_OPML_DEPTH = 32
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_CRLF_RE = re.compile(r"[\r\n\x00]")
_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_XXE_FORBIDDEN_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY|ATTLIST|NOTATION|ELEMENT)\b", re.IGNORECASE)
_WEBMCP_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}$")
_CID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$")
_OPENSEARCH_SLUG_RE = re.compile(r"[^a-z0-9]+")
_SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "x-xeno-token",
        "x-auth-token",
        "x-csrf-token",
        "x-xsrf-token",
    }
)
_SENSITIVE_QUERY_KEYS = frozenset(
    {
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "key",
        "secret",
        "password",
        "passwd",
        "auth",
        "signature",
        "sig",
        "session",
        "jwt",
    }
)
_SAFE_HTML_SCHEMES = frozenset({"http", "https", "gemini", "gopher", "xeno"})
_SAFE_HTTP_SCHEMES = frozenset({"http", "https"})
_FORBIDDEN_JS_PROPS = frozenset({"__proto__", "constructor", "prototype"})

_PAGE_CSS = (
    "body{background:#0b0d12;color:#e8e6e1;font:15px/1.6 system-ui,-apple-system,sans-serif;"
    "max-width:860px;margin:0 auto;padding:28px}"
    "a{color:#e0b05c;text-decoration:none}a:hover{text-decoration:underline}"
    "h1,h2,h3{color:#f0cf8b;line-height:1.25}pre{background:#151923;padding:12px;border-radius:6px;overflow:auto}"
    "blockquote{border-left:3px solid #e0b05c;margin:12px 0;padding:4px 14px;color:#c9c4ba}"
    ".meta{color:#9a958b;font-size:.86em}.err{color:#f28b82}.card{border:1px solid #2b303c;"
    "border-radius:8px;padding:14px;margin:12px 0;background:#121620}"
)


def _escape(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _wrap_html_doc(title: str, body_html: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"{STRICT_CSP_META}<title>{_escape(title)}</title><style>{_PAGE_CSS}</style>"
        f"</head><body>{body_html}</body></html>"
    )


def _safe_link_href(url: str, *, allowed_schemes: frozenset[str] = _SAFE_HTML_SCHEMES) -> Optional[str]:
    raw = str(url or "").strip()
    if not raw or _CTRL_RE.search(raw):
        return None
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if not scheme or scheme not in allowed_schemes:
        return None
    if scheme in ("http", "https", "gemini", "gopher") and not parsed.hostname:
        return None
    return raw


def _validate_http_url(url: str, *, label: str = "URL") -> str:
    raw = str(url or "").strip()
    if not raw or _CTRL_RE.search(raw):
        raise ValueError(f"Invalid {label}: empty or contains control characters")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() not in _SAFE_HTTP_SCHEMES or not parsed.hostname:
        raise ValueError(f"Invalid {label}: only http/https URLs with a hostname are allowed")
    return raw


def _decode_xml_text(raw: Union[str, bytes], *, max_bytes: int = _MAX_XML_BYTES) -> str:
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise ValueError(f"XML payload exceeds {max_bytes} bytes")
        if raw.startswith((b"\xfe\xff", b"\xff\xfe", b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")):
            raise ValueError("Unsupported multi-byte XML encoding (UTF-16/UTF-32 rejected)")
        text = raw.decode("utf-8-sig")
    elif isinstance(raw, str):
        encoded = raw.encode("utf-8")
        if len(encoded) > max_bytes:
            raise ValueError(f"XML payload exceeds {max_bytes} bytes")
        text = raw.lstrip("\ufeff")
    else:
        raise ValueError("XML payload must be str or bytes")
    if "\x00" in text:
        raise ValueError("XML payload contains NUL byte")
    return text


def _safe_xml_fromstring(raw: Union[str, bytes], *, max_bytes: int = _MAX_XML_BYTES) -> ET.Element:
    text = _decode_xml_text(raw, max_bytes=max_bytes)
    if _XXE_FORBIDDEN_RE.search(text):
        raise ValueError("XML DTD/ENTITY declarations are forbidden (XXE protection)")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed XML: {exc}") from exc


def _local_tag(tag: str) -> str:
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def _load_json_bounded(raw: Union[str, bytes, Mapping[str, Any]], *, max_bytes: int = _MAX_JSON_BYTES) -> Any:
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise ValueError(f"JSON payload exceeds {max_bytes} bytes")
        text = raw.decode("utf-8-sig")
    elif isinstance(raw, str):
        if len(raw.encode("utf-8")) > max_bytes:
            raise ValueError(f"JSON payload exceeds {max_bytes} bytes")
        text = raw
    else:
        raise ValueError("JSON payload must be str, bytes, or mapping")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON: {exc}") from exc


class _HtmlTextExtractor(HTMLParser):
    """Strip HTML tags safely into plain text (drops script/style contents)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        low = tag.lower()
        if low in ("script", "style"):
            self._skip_depth += 1
        elif low in ("br", "p", "div", "li"):
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def get_text(self) -> str:
        return " ".join("".join(self._parts).split())


def _html_to_plain_text(value: str) -> str:
    if not value:
        return ""
    if "<" not in value and "&" not in value:
        return value.strip()
    parser = _HtmlTextExtractor()
    parser.feed(value)
    parser.close()
    return parser.get_text()


def _redact_query_params_in_url(url: str) -> Tuple[str, List[Dict[str, str]]]:
    parsed = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    redacted_pairs: List[Tuple[str, str]] = []
    har_qs: List[Dict[str, str]] = []
    for k, v in pairs:
        if k.lower() in _SENSITIVE_QUERY_KEYS:
            redacted_pairs.append((k, "[REDACTED]"))
            har_qs.append({"name": k, "value": "[REDACTED]"})
        else:
            redacted_pairs.append((k, v))
            har_qs.append({"name": k, "value": v})
    new_query = urllib.parse.urlencode(redacted_pairs)
    rebuilt = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment))
    return rebuilt, har_qs


def _redact_header_map(headers: Mapping[str, str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in headers.items():
        ks = str(k)
        out[ks] = "[REDACTED]" if ks.lower() in _SENSITIVE_HEADERS else str(v)
    return out


# ---------------------------------------------------------------------------
# #381 Gemini / Gemtext
# ---------------------------------------------------------------------------


def parse_gemtext(text: str) -> List[Dict[str, Any]]:
    """Parse Gemtext markup into structured block dictionaries."""
    nodes: List[Dict[str, Any]] = []
    in_pre = False
    pre_alt = ""
    pre_lines: List[str] = []

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if raw_line.startswith("```"):
            if in_pre:
                nodes.append({"type": "preformatted", "alt": pre_alt, "text": "\n".join(pre_lines)})
                in_pre = False
                pre_alt = ""
                pre_lines = []
            else:
                in_pre = True
                pre_alt = raw_line[3:].strip()
            continue
        if in_pre:
            pre_lines.append(raw_line)
            continue
        if raw_line.startswith("###"):
            nodes.append({"type": "heading", "level": 3, "text": raw_line[3:].strip()})
        elif raw_line.startswith("##"):
            nodes.append({"type": "heading", "level": 2, "text": raw_line[2:].strip()})
        elif raw_line.startswith("#"):
            nodes.append({"type": "heading", "level": 1, "text": raw_line[1:].strip()})
        elif raw_line.startswith("=>"):
            rest = raw_line[2:].strip()
            if rest:
                parts = rest.split(None, 1)
                url = parts[0]
                label = parts[1].strip() if len(parts) > 1 else url
                nodes.append({"type": "link", "url": url, "label": label})
            else:
                nodes.append({"type": "text", "text": raw_line})
        elif raw_line.startswith("* "):
            nodes.append({"type": "list_item", "text": raw_line[2:].strip()})
        elif raw_line.startswith(">"):
            nodes.append({"type": "quote", "text": raw_line[1:].lstrip()})
        elif raw_line == "":
            nodes.append({"type": "blank", "text": ""})
        else:
            nodes.append({"type": "text", "text": raw_line})

    if in_pre:
        nodes.append({"type": "preformatted", "alt": pre_alt, "text": "\n".join(pre_lines)})
    return nodes


def render_gemtext_html(text: str, *, title: str = "Gemini Page", base_url: str = "") -> str:
    """Render Gemtext into a standalone, strict-CSP, HTML-escaped document."""
    nodes = parse_gemtext(text)
    chunks: List[str] = []
    in_list = False

    def _close_list() -> None:
        nonlocal in_list
        if in_list:
            chunks.append("</ul>")
            in_list = False

    for node in nodes:
        ntype = node["type"]
        if ntype == "list_item":
            if not in_list:
                chunks.append("<ul>")
                in_list = True
            chunks.append(f"<li>{_escape(node['text'])}</li>")
            continue
        _close_list()
        if ntype == "heading":
            lvl = int(node["level"])
            lvl = 1 if lvl < 1 else (3 if lvl > 3 else lvl)
            chunks.append(f"<h{lvl}>{_escape(node['text'])}</h{lvl}>")
        elif ntype == "link":
            raw_url = str(node["url"])
            resolved = urllib.parse.urljoin(base_url, raw_url) if base_url else raw_url
            safe = _safe_link_href(resolved)
            label = _escape(node["label"])
            if safe is not None:
                chunks.append(f'<p><a href="{_escape(safe)}" rel="noopener noreferrer">{label}</a></p>')
            else:
                chunks.append(f'<p><span class="meta">[blocked link] {label}</span></p>')
        elif ntype == "quote":
            chunks.append(f"<blockquote>{_escape(node['text'])}</blockquote>")
        elif ntype == "preformatted":
            alt = node.get("alt", "")
            alt_attr = f' data-alt="{_escape(alt)}"' if alt else ""
            chunks.append(f"<pre{alt_attr}>{_escape(node['text'])}</pre>")
        elif ntype == "text":
            chunks.append(f"<p>{_escape(node['text'])}</p>")
    _close_list()
    return _wrap_html_doc(title, "\n".join(chunks))


def _check_tofu_fingerprint(
    host: str, port: int, cert_der: bytes, tofu_store: Dict[str, str]
) -> Tuple[str, str]:
    key = f"{host.lower()}:{port}"
    fp = hashlib.sha256(cert_der).hexdigest()
    known = tofu_store.get(key)
    if known is None:
        tofu_store[key] = fp
        return fp, "trusted_new"
    if not hmac.compare_digest(known.lower(), fp):
        raise ValueError(
            f"Gemini TLS TOFU certificate mismatch for {key}: expected {known[:12]}..., got {fp[:12]}..."
        )
    return fp, "trusted_match"


def _default_gemini_connect(
    url: str,
    host: str,
    port: int,
    timeout: float,
    max_bytes: int,
    tofu_store: Dict[str, str],
) -> Tuple[bytes, str, str]:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as raw_sock:
        with ctx.wrap_socket(raw_sock, server_hostname=host) as tls_sock:
            cert_der = tls_sock.getpeercert(binary_form=True)
            if not cert_der:
                raise ValueError("Gemini peer did not present a TLS certificate")
            fp, tofu_status = _check_tofu_fingerprint(host, port, cert_der, tofu_store)
            tls_sock.sendall((url + "\r\n").encode("utf-8"))
            buf = bytearray()
            while len(buf) < max_bytes + 1028:
                chunk = tls_sock.recv(16384)
                if not chunk:
                    break
                buf.extend(chunk)
            return bytes(buf[: max_bytes + 1028]), fp, tofu_status


def fetch_gemini(
    url: str,
    *,
    tofu_store: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
    max_bytes: int = 1024 * 1024,
    max_redirects: int = 5,
    _connector: Optional[Callable[[str, str, int, float], Tuple[bytes, bytes]]] = None,
) -> Dict[str, Any]:
    """Fetch a gemini:// URL with strict Trust-On-First-Use (TOFU) TLS pinning."""
    store = tofu_store if tofu_store is not None else {}
    current_url = url.strip()
    redirects: List[str] = []

    for _ in range(max_redirects + 1):
        if _CRLF_RE.search(current_url) or len(current_url.encode("utf-8")) > 1024:
            raise ValueError("Invalid Gemini URL: control chars or length > 1024 bytes")
        parsed = urllib.parse.urlsplit(current_url)
        if parsed.scheme.lower() != "gemini" or not parsed.hostname:
            raise ValueError("Invalid Gemini URL: expected gemini:// scheme with hostname")
        host = parsed.hostname
        port = parsed.port or 1965

        if _connector is not None:
            raw_resp, cert_der = _connector(current_url, host, port, timeout)
            if not cert_der:
                raise ValueError("Gemini peer did not present a TLS certificate")
            fp, tofu_status = _check_tofu_fingerprint(host, port, cert_der, store)
        else:
            raw_resp, fp, tofu_status = _default_gemini_connect(current_url, host, port, timeout, max_bytes, store)

        sep = raw_resp.find(b"\r\n")
        if sep < 0:
            raise ValueError("Malformed Gemini response: missing CRLF header terminator")
        header = raw_resp[:sep].decode("utf-8", errors="replace")
        if len(header) < 2 or not header[:2].isdigit():
            raise ValueError(f"Malformed Gemini status header: {header!r}")
        status = int(header[:2])
        meta = header[2:].lstrip(" \t")[:1024]
        body_bytes = raw_resp[sep + 2 :]
        truncated = len(body_bytes) > max_bytes
        if truncated:
            body_bytes = body_bytes[:max_bytes]

        if 30 <= status < 40 and meta:
            if len(redirects) >= max_redirects:
                raise ValueError("Gemini redirect limit exceeded")
            next_url = urllib.parse.urljoin(current_url, meta)
            if urllib.parse.urlsplit(next_url).scheme.lower() != "gemini":
                return {
                    "url": current_url,
                    "status": status,
                    "meta": meta,
                    "mime": "",
                    "body": "",
                    "cert_sha256": fp,
                    "tofu_status": tofu_status,
                    "redirects": redirects,
                    "truncated": False,
                }
            redirects.append(current_url)
            current_url = next_url
            continue

        mime = meta.split(";", 1)[0].strip().lower() if 20 <= status < 30 else ""
        body_text = body_bytes.decode("utf-8", errors="replace") if 20 <= status < 30 else ""
        return {
            "url": current_url,
            "status": status,
            "meta": meta,
            "mime": mime,
            "body": body_text,
            "cert_sha256": fp,
            "tofu_status": tofu_status,
            "redirects": redirects,
            "truncated": truncated,
        }
    raise ValueError("Gemini redirect limit exceeded")


# ---------------------------------------------------------------------------
# #382 Gopher
# ---------------------------------------------------------------------------

_GOPHER_KINDS: Dict[str, str] = {
    "0": "text",
    "1": "directory",
    "2": "cso",
    "3": "error",
    "4": "binhex",
    "5": "dos",
    "6": "uuencoded",
    "7": "search",
    "8": "telnet",
    "9": "binary",
    "+": "mirror",
    "g": "gif",
    "I": "image",
    "h": "html",
    "i": "info",
    "s": "sound",
}


def parse_gophermap(text: str) -> List[Dict[str, Any]]:
    """Parse an RFC 1436 Gophermap into structured menu entries."""
    entries: List[Dict[str, Any]] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if raw_line == ".":
            break
        if not raw_line:
            continue
        item_type = raw_line[0]
        parts = raw_line[1:].split("\t")
        display = parts[0] if len(parts) > 0 else ""
        selector = parts[1] if len(parts) > 1 else ""
        host = parts[2] if len(parts) > 2 else ""
        port_raw = parts[3] if len(parts) > 3 else "70"
        try:
            port = int(port_raw) if port_raw.strip() else 70
        except ValueError:
            port = 70
        if not (1 <= port <= 65535):
            port = 70

        url = ""
        if item_type == "h" and selector.startswith("URL:"):
            url = selector[4:].strip()
        elif item_type not in ("i", "3") and host and not _CTRL_RE.search(host):
            port_part = f":{port}" if port != 70 else ""
            url = f"gopher://{host}{port_part}/{item_type}{selector}"

        entries.append(
            {
                "item_type": item_type,
                "kind": _GOPHER_KINDS.get(item_type, "unknown"),
                "display": display,
                "selector": selector,
                "host": host,
                "port": port,
                "url": url,
            }
        )
    return entries


def render_gophermap_html(text: str, *, title: str = "Gopher Menu") -> str:
    """Render a Gophermap into a strict-CSP, HTML-escaped document."""
    items = parse_gophermap(text)
    rows: List[str] = [f"<h1>{_escape(title)}</h1>"]
    for item in items:
        itype = item["item_type"]
        display = _escape(item["display"])
        if itype == "i":
            rows.append(f"<p>{display}</p>")
        elif itype == "3":
            rows.append(f'<p class="err">[ERROR] {display}</p>')
        else:
            allowed = _SAFE_HTTP_SCHEMES if itype == "h" and item["selector"].startswith("URL:") else frozenset({"gopher"})
            safe = _safe_link_href(item["url"], allowed_schemes=allowed)
            badge = _escape(item["kind"].upper())
            if safe is not None:
                rows.append(f'<p><span class="meta">[{badge}]</span> <a href="{_escape(safe)}" rel="noopener noreferrer">{display}</a></p>')
            else:
                rows.append(f'<p><span class="meta">[{badge} blocked]</span> {display}</p>')
    return _wrap_html_doc(title, "\n".join(rows))


def fetch_gopher(
    url: str,
    *,
    timeout: float = 10.0,
    max_bytes: int = 1024 * 1024,
    _socket_factory: Optional[Callable[[Tuple[str, int], float], Any]] = None,
) -> Dict[str, Any]:
    """Fetch a gopher:// resource with CRLF-injection defense and bounded reads."""
    raw = url.strip()
    if _CRLF_RE.search(raw):
        raise ValueError("Invalid Gopher URL: contains CR/LF or NUL")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "gopher" or not parsed.hostname:
        raise ValueError("Invalid Gopher URL: expected gopher:// scheme with hostname")
    host = parsed.hostname
    port = parsed.port or 70
    path = parsed.path or ""
    if path.startswith("/"):
        path = path[1:]
    if path:
        item_type = path[0]
        selector = urllib.parse.unquote(path[1:])
    else:
        item_type = "1"
        selector = ""
    if parsed.query:
        selector = f"{selector}\t{urllib.parse.unquote(parsed.query)}"
    if _CRLF_RE.search(selector):
        raise ValueError("Invalid Gopher selector: CRLF injection rejected")

    sock_cm = (
        _socket_factory((host, port), timeout)
        if _socket_factory is not None
        else socket.create_connection((host, port), timeout=timeout)
    )
    buf = bytearray()
    truncated = False
    with sock_cm as sock:
        sock.sendall((selector + "\r\n").encode("utf-8"))
        while True:
            chunk = sock.recv(16384)
            if not chunk:
                break
            remaining = max_bytes - len(buf)
            if len(chunk) > remaining:
                buf.extend(chunk[:remaining])
                truncated = True
                break
            buf.extend(chunk)
    body = buf.decode("utf-8", errors="replace")
    items = parse_gophermap(body) if item_type in ("1", "7") else []
    return {
        "url": raw,
        "host": host,
        "port": port,
        "item_type": item_type,
        "selector": selector,
        "body": body,
        "raw_bytes_len": len(buf),
        "items": items,
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# #383 Opt-in local IPFS resolver
# ---------------------------------------------------------------------------


def resolve_local_ipfs_url(
    url: str,
    *,
    enabled: bool = False,
    gateway: str = "http://127.0.0.1:8080",
) -> str:
    """Resolve ipfs:// or ipns:// strictly to http://127.0.0.1:8080 (opt-in, SSRF-safe)."""
    if not enabled:
        raise ValueError("Local IPFS resolution is disabled (opt-in required)")
    gw_raw = str(gateway or "").strip()
    if _CTRL_RE.search(gw_raw):
        raise ValueError("Invalid IPFS gateway URL")
    gw = urllib.parse.urlsplit(gw_raw)
    if (
        gw.scheme.lower() != "http"
        or gw.hostname != "127.0.0.1"
        or gw.port != 8080
        or gw.username is not None
        or gw.password is not None
        or gw.path not in ("", "/")
        or gw.query
        or gw.fragment
        or gw.netloc != "127.0.0.1:8080"
    ):
        raise ValueError("IPFS gateway must be strictly http://127.0.0.1:8080")

    raw = str(url or "").strip()
    if not raw or _CTRL_RE.search(raw) or "\\" in raw:
        raise ValueError("Invalid IPFS URL")
    parsed = urllib.parse.urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("ipfs", "ipns"):
        raise ValueError("Only ipfs:// and ipns:// URLs are supported")
    cid = parsed.netloc.strip()
    if not cid or not _CID_RE.fullmatch(cid) or ".." in cid:
        raise ValueError("Invalid IPFS CID/IPNS name")

    decoded_path = urllib.parse.unquote(parsed.path)
    if "\\" in decoded_path or _CTRL_RE.search(decoded_path):
        raise ValueError("Invalid characters in IPFS path")
    segments = [seg for seg in decoded_path.split("/") if seg]
    if any(seg in (".", "..") for seg in segments):
        raise ValueError("Path traversal is forbidden in IPFS URLs")
    safe_path = "/" + "/".join(urllib.parse.quote(seg, safe="") for seg in segments) if segments else ""
    safe_query = f"?{parsed.query}" if parsed.query else ""
    safe_frag = f"#{parsed.fragment}" if parsed.fragment else ""
    return f"http://127.0.0.1:8080/{scheme}/{cid}{safe_path}{safe_query}{safe_frag}"


# ---------------------------------------------------------------------------
# #384 ActivityPub JSON reader
# ---------------------------------------------------------------------------


def _extract_ap_link(value: Any) -> str:
    if isinstance(value, str):
        return _safe_link_href(value, allowed_schemes=_SAFE_HTTP_SCHEMES) or ""
    if isinstance(value, Mapping):
        for k in ("href", "id", "url"):
            v = value.get(k)
            if isinstance(v, str):
                safe = _safe_link_href(v, allowed_schemes=_SAFE_HTTP_SCHEMES)
                if safe:
                    return safe
    return ""


def parse_activitypub_feed(
    payload: Union[str, bytes, Mapping[str, Any]], *, max_items: int = 100
) -> Dict[str, Any]:
    """Parse an ActivityPub Collection, OrderedCollection, Activity, or Object JSON payload."""
    data = _load_json_bounded(payload)
    if not isinstance(data, Mapping):
        raise ValueError("ActivityPub payload must be a JSON object")

    raw_items: List[Any]
    if isinstance(data.get("orderedItems"), list):
        raw_items = list(data["orderedItems"])
    elif isinstance(data.get("items"), list):
        raw_items = list(data["items"])
    else:
        raw_items = [data]

    items: List[Dict[str, Any]] = []
    for raw_entry in raw_items[: max(0, max_items)]:
        if not isinstance(raw_entry, Mapping):
            continue
        actor = ""
        raw_actor = raw_entry.get("actor") or raw_entry.get("attributedTo")
        if isinstance(raw_actor, str):
            actor = raw_actor
        elif isinstance(raw_actor, Mapping):
            actor = str(raw_actor.get("name") or raw_actor.get("preferredUsername") or raw_actor.get("id") or "")

        raw_obj = raw_entry.get("object")
        obj: Mapping[str, Any] = raw_obj if (raw_entry.get("type") == "Create" and isinstance(raw_obj, Mapping)) else raw_entry
        if not actor:
            obj_attr = obj.get("attributedTo")
            if isinstance(obj_attr, str):
                actor = obj_attr
            elif isinstance(obj_attr, Mapping):
                actor = str(obj_attr.get("name") or obj_attr.get("preferredUsername") or obj_attr.get("id") or "")

        raw_content = str(obj.get("content") or "")
        raw_summary = str(obj.get("summary") or "")
        url_val = _extract_ap_link(obj.get("url") or obj.get("id") or raw_entry.get("id"))
        attachments: List[Dict[str, str]] = []
        raw_att = obj.get("attachment")
        if isinstance(raw_att, list):
            for att in raw_att[:16]:
                if isinstance(att, Mapping):
                    att_url = _extract_ap_link(att.get("url") or att.get("href"))
                    if att_url:
                        attachments.append(
                            {
                                "type": str(att.get("type") or ""),
                                "media_type": str(att.get("mediaType") or ""),
                                "url": att_url,
                                "name": str(att.get("name") or ""),
                            }
                        )
        items.append(
            {
                "id": _extract_ap_link(obj.get("id") or raw_entry.get("id")),
                "type": str(obj.get("type") or raw_entry.get("type") or "Object"),
                "actor": actor,
                "title": str(obj.get("name") or ""),
                "summary": _html_to_plain_text(raw_summary),
                "content_text": _html_to_plain_text(raw_content),
                "published": str(obj.get("published") or raw_entry.get("published") or ""),
                "url": url_val,
                "attachments": attachments,
            }
        )

    title = str(data.get("name") or data.get("summary") or data.get("id") or "ActivityPub Feed")
    total_raw = data.get("totalItems")
    total_items = int(total_raw) if isinstance(total_raw, int) and not isinstance(total_raw, bool) else len(items)
    return {
        "type": str(data.get("type") or "Object"),
        "id": _extract_ap_link(data.get("id")),
        "title": title,
        "total_items": total_items,
        "items": items,
    }


def render_activitypub_html(feed: Union[str, bytes, Mapping[str, Any]]) -> str:
    """Render an ActivityPub feed into a strict-CSP, HTML-escaped HTML document."""
    parsed = (
        dict(feed)
        if isinstance(feed, Mapping) and isinstance(feed.get("items"), list) and all(isinstance(i, Mapping) and "content_text" in i for i in feed["items"])
        else parse_activitypub_feed(feed)
    )
    parts: List[str] = [f"<h1>{_escape(parsed.get('title') or 'ActivityPub Feed')}</h1>"]
    for item in parsed.get("items", []):
        if not isinstance(item, Mapping):
            continue
        title = item.get("title") or item.get("type") or "Entry"
        actor = item.get("actor") or ""
        published = item.get("published") or ""
        content = item.get("content_text") or item.get("summary") or ""
        link = _safe_link_href(str(item.get("url") or ""), allowed_schemes=_SAFE_HTTP_SCHEMES)
        heading = (
            f'<a href="{_escape(link)}" rel="noopener noreferrer">{_escape(title)}</a>'
            if link
            else _escape(title)
        )
        meta_txt = " | ".join(x for x in (str(actor), str(published)) if x)
        parts.append(
            f'<article class="card"><h2>{heading}</h2>'
            f'<p class="meta">{_escape(meta_txt)}</p>'
            f"<p>{_escape(content)}</p></article>"
        )
    return _wrap_html_doc(str(parsed.get("title") or "ActivityPub Feed"), "\n".join(parts))


# ---------------------------------------------------------------------------
# #386 OPDS 1.2 Atom & OPDS 2.0 JSON catalog parser (XXE-safe)
# ---------------------------------------------------------------------------


def _parse_opds_2_json(data: Mapping[str, Any], max_entries: int) -> Dict[str, Any]:
    raw_meta = data.get("metadata")
    metadata: Mapping[str, Any] = raw_meta if isinstance(raw_meta, Mapping) else {}
    links: List[Dict[str, str]] = []
    for raw_link in data.get("links") or []:
        if isinstance(raw_link, Mapping) and raw_link.get("href"):
            safe = _safe_link_href(str(raw_link["href"]), allowed_schemes=_SAFE_HTTP_SCHEMES) or ""
            links.append(
                {
                    "href": safe,
                    "rel": str(raw_link.get("rel") or ""),
                    "type": str(raw_link.get("type") or ""),
                    "title": str(raw_link.get("title") or ""),
                }
            )
    entries: List[Dict[str, Any]] = []
    raw_pubs_val = data.get("publications")
    raw_pubs: List[Any] = raw_pubs_val if isinstance(raw_pubs_val, list) else []
    for pub in raw_pubs[: max(0, max_entries)]:
        if not isinstance(pub, Mapping):
            continue
        raw_pmeta = pub.get("metadata")
        pmeta: Mapping[str, Any] = raw_pmeta if isinstance(raw_pmeta, Mapping) else {}
        raw_authors = pmeta.get("author") or []
        if isinstance(raw_authors, (str, Mapping)):
            raw_authors = [raw_authors]
        authors: List[str] = []
        for a in raw_authors:
            if isinstance(a, str):
                authors.append(a)
            elif isinstance(a, Mapping) and a.get("name"):
                authors.append(str(a["name"]))
        plinks: List[Dict[str, str]] = []
        acq: List[Dict[str, str]] = []
        for raw_link in pub.get("links") or []:
            if not isinstance(raw_link, Mapping) or not raw_link.get("href"):
                continue
            rel = str(raw_link.get("rel") or "")
            rec = {
                "href": _safe_link_href(str(raw_link["href"]), allowed_schemes=_SAFE_HTTP_SCHEMES) or "",
                "rel": rel,
                "type": str(raw_link.get("type") or ""),
                "title": str(raw_link.get("title") or ""),
            }
            plinks.append(rec)
            if "acquisition" in rel.lower():
                acq.append(rec)
        entries.append(
            {
                "id": str(pmeta.get("identifier") or ""),
                "title": str(pmeta.get("title") or ""),
                "authors": authors,
                "summary": str(pmeta.get("description") or ""),
                "updated": str(pmeta.get("modified") or pmeta.get("published") or ""),
                "links": plinks,
                "acquisition_links": acq,
            }
        )
    return {
        "format": "opds-2.0",
        "id": str(metadata.get("identifier") or ""),
        "title": str(metadata.get("title") or ""),
        "updated": str(metadata.get("modified") or ""),
        "links": links,
        "entries": entries,
    }


def _parse_opds_1_atom(raw: Union[str, bytes], max_entries: int) -> Dict[str, Any]:
    root = _safe_xml_fromstring(raw)
    if _local_tag(root.tag) != "feed":
        raise ValueError("OPDS 1.2 Atom root element must be <feed>")

    def _child_text(parent: ET.Element, name: str) -> str:
        for child in parent:
            if _local_tag(child.tag) == name:
                return (child.text or "").strip()
        return ""

    links: List[Dict[str, str]] = []
    entries: List[Dict[str, Any]] = []
    for child in root:
        ltag = _local_tag(child.tag)
        if ltag == "link":
            href = child.attrib.get("href", "")
            links.append(
                {
                    "href": _safe_link_href(href, allowed_schemes=_SAFE_HTTP_SCHEMES) or "",
                    "rel": child.attrib.get("rel", ""),
                    "type": child.attrib.get("type", ""),
                    "title": child.attrib.get("title", ""),
                }
            )
        elif ltag == "entry" and len(entries) < max(0, max_entries):
            authors = [
                _child_text(sub, "name")
                for sub in child
                if _local_tag(sub.tag) == "author" and _child_text(sub, "name")
            ]
            elinks: List[Dict[str, str]] = []
            acq: List[Dict[str, str]] = []
            for sub in child:
                if _local_tag(sub.tag) == "link":
                    rel = sub.attrib.get("rel", "")
                    rec = {
                        "href": _safe_link_href(sub.attrib.get("href", ""), allowed_schemes=_SAFE_HTTP_SCHEMES) or "",
                        "rel": rel,
                        "type": sub.attrib.get("type", ""),
                        "title": sub.attrib.get("title", ""),
                    }
                    elinks.append(rec)
                    if "opds-spec.org/acquisition" in rel.lower() or "acquisition" in rel.lower():
                        acq.append(rec)
            entries.append(
                {
                    "id": _child_text(child, "id"),
                    "title": _child_text(child, "title"),
                    "authors": authors,
                    "summary": _html_to_plain_text(_child_text(child, "summary") or _child_text(child, "content")),
                    "updated": _child_text(child, "updated"),
                    "links": elinks,
                    "acquisition_links": acq,
                }
            )
    return {
        "format": "opds-1.2",
        "id": _child_text(root, "id"),
        "title": _child_text(root, "title"),
        "updated": _child_text(root, "updated"),
        "links": links,
        "entries": entries,
    }


def parse_opds_catalog(
    payload: Union[str, bytes, Mapping[str, Any]], *, max_entries: int = 200
) -> Dict[str, Any]:
    """Parse an OPDS 1.2 Atom XML catalog (XXE-safe) or an OPDS 2.0 JSON catalog."""
    if isinstance(payload, Mapping):
        return _parse_opds_2_json(payload, max_entries)
    if isinstance(payload, bytes):
        stripped = payload.lstrip(b"\xef\xbb\xbf \t\r\n")
        if stripped.startswith(b"{"):
            obj = _load_json_bounded(payload)
            if not isinstance(obj, Mapping):
                raise ValueError("OPDS 2.0 JSON catalog must be an object")
            return _parse_opds_2_json(obj, max_entries)
        return _parse_opds_1_atom(payload, max_entries)
    if isinstance(payload, str):
        stripped_s = payload.lstrip("\ufeff \t\r\n")
        if stripped_s.startswith("{"):
            obj = _load_json_bounded(payload)
            if not isinstance(obj, Mapping):
                raise ValueError("OPDS 2.0 JSON catalog must be an object")
            return _parse_opds_2_json(obj, max_entries)
        return _parse_opds_1_atom(payload, max_entries)
    raise ValueError("OPDS catalog payload must be str, bytes, or mapping")


# ---------------------------------------------------------------------------
# #387 XXE-safe OPML import / export
# ---------------------------------------------------------------------------


def _strip_xml_ctrl(value: Any) -> str:
    return _XML_CTRL_RE.sub("", str(value or ""))


def import_opml(xml_text: Union[str, bytes], *, max_outlines: int = 1000) -> Dict[str, Any]:
    """Parse OPML 2.0 XML safely (XXE-safe, depth-bounded)."""
    root = _safe_xml_fromstring(xml_text)
    if _local_tag(root.tag).lower() != "opml":
        raise ValueError("OPML root element must be <opml>")

    head: Dict[str, str] = {}
    body_el: Optional[ET.Element] = None
    for child in root:
        lt = _local_tag(child.tag).lower()
        if lt == "head":
            for hc in child:
                head[_local_tag(hc.tag)] = (hc.text or "").strip()
        elif lt == "body":
            body_el = child

    seen = 0
    flat_feeds: List[Dict[str, str]] = []

    def _walk(elem: ET.Element, depth: int, category: str) -> List[Dict[str, Any]]:
        nonlocal seen
        if depth > _MAX_OPML_DEPTH:
            raise ValueError(f"OPML outline nesting exceeds max depth {_MAX_OPML_DEPTH}")
        nodes: List[Dict[str, Any]] = []
        for child in elem:
            if _local_tag(child.tag).lower() != "outline":
                continue
            seen += 1
            if seen > max_outlines:
                break
            text = child.attrib.get("text") or child.attrib.get("title") or ""
            title = child.attrib.get("title") or text
            xml_url_raw = child.attrib.get("xmlUrl") or child.attrib.get("xmlurl") or ""
            html_url_raw = child.attrib.get("htmlUrl") or child.attrib.get("htmlurl") or ""
            xml_url = _safe_link_href(xml_url_raw, allowed_schemes=_SAFE_HTTP_SCHEMES) or ""
            html_url = _safe_link_href(html_url_raw, allowed_schemes=_SAFE_HTTP_SCHEMES) or ""
            otype = child.attrib.get("type") or ("rss" if xml_url else "")
            next_cat = f"{category}/{title}" if (category and not xml_url and title) else (title if not xml_url else category)
            children = _walk(child, depth + 1, next_cat)
            node: Dict[str, Any] = {
                "text": text,
                "title": title,
                "type": otype,
                "xml_url": xml_url,
                "html_url": html_url,
                "children": children,
            }
            if xml_url:
                flat_feeds.append(
                    {
                        "title": title,
                        "xml_url": xml_url,
                        "html_url": html_url,
                        "type": otype or "rss",
                        "category": category,
                    }
                )
            nodes.append(node)
        return nodes

    outlines = _walk(body_el, 0, "") if body_el is not None else []
    return {
        "version": root.attrib.get("version", "2.0"),
        "title": head.get("title", ""),
        "head": head,
        "outlines": outlines,
        "flat_feeds": flat_feeds,
    }


def export_opml(
    feeds_or_outlines: Sequence[Mapping[str, Any]],
    *,
    title: str = "XENO Subscriptions",
    owner_name: str = "",
) -> str:
    """Serialize feeds or nested outline trees to clean, properly escaped OPML 2.0 XML."""
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = _strip_xml_ctrl(title)
    if owner_name:
        ET.SubElement(head, "ownerName").text = _strip_xml_ctrl(owner_name)
    body = ET.SubElement(opml, "body")

    def _add_node(parent: ET.Element, item: Mapping[str, Any], depth: int) -> None:
        if depth > _MAX_OPML_DEPTH:
            raise ValueError(f"OPML outline nesting exceeds max depth {_MAX_OPML_DEPTH}")
        text = _strip_xml_ctrl(item.get("text") or item.get("title") or "")
        attrs: Dict[str, str] = {"text": text}
        if item.get("title"):
            attrs["title"] = _strip_xml_ctrl(item["title"])
        otype = item.get("type")
        xml_url = _strip_xml_ctrl(item.get("xml_url") or item.get("xmlUrl") or "")
        html_url = _strip_xml_ctrl(item.get("html_url") or item.get("htmlUrl") or "")
        if xml_url:
            if _safe_link_href(xml_url, allowed_schemes=_SAFE_HTTP_SCHEMES) is None:
                raise ValueError(f"Invalid OPML xmlUrl scheme: {xml_url!r}")
            attrs["xmlUrl"] = xml_url
            attrs["type"] = _strip_xml_ctrl(otype or "rss")
        elif otype:
            attrs["type"] = _strip_xml_ctrl(otype)
        if html_url:
            if _safe_link_href(html_url, allowed_schemes=_SAFE_HTTP_SCHEMES) is None:
                raise ValueError(f"Invalid OPML htmlUrl scheme: {html_url!r}")
            attrs["htmlUrl"] = html_url
        el = ET.SubElement(parent, "outline", attrs)
        children = item.get("children")
        if isinstance(children, Sequence) and not isinstance(children, (str, bytes)):
            for child in children:
                if isinstance(child, Mapping):
                    _add_node(el, child, depth + 1)

    for entry in feeds_or_outlines:
        if isinstance(entry, Mapping):
            _add_node(body, entry, 0)

    xml_body = ET.tostring(opml, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{xml_body}'


# ---------------------------------------------------------------------------
# #389 WebMCP declarative page action parser / validator
# ---------------------------------------------------------------------------

_ALLOWED_SCHEMA_TYPES = frozenset({"string", "number", "integer", "boolean", "array", "object"})


def validate_webmcp_action(action: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate a declarative WebMCP page action definition."""
    errors: List[str] = []
    name = action.get("name")
    if not isinstance(name, str) or not _WEBMCP_NAME_RE.fullmatch(name):
        errors.append("Invalid action 'name' (must match ^[a-zA-Z][a-zA-Z0-9_-]{0,63}$)")
    description = action.get("description")
    if not isinstance(description, str) or not description.strip() or _CTRL_RE.search(description) or len(description) > 512:
        errors.append("Invalid action 'description' (non-empty string <= 512 chars without control chars)")
    method = str(action.get("method") or "GET").upper()
    if method not in ("GET", "POST"):
        errors.append(f"Unsupported HTTP method: {method!r}")

    endpoint = str(action.get("endpoint") or action.get("action") or "")
    if endpoint:
        if _CTRL_RE.search(endpoint):
            errors.append("Endpoint contains control characters")
        elif endpoint.startswith("/"):
            if endpoint.startswith("//"):
                errors.append("Protocol-relative endpoint URLs are forbidden")
        elif _safe_link_href(endpoint, allowed_schemes=_SAFE_HTTP_SCHEMES) is None:
            errors.append(f"Unsafe endpoint URL: {endpoint!r}")

    schema_raw = action.get("inputSchema") or action.get("parameters") or {"type": "object", "properties": {}}
    norm_props: Dict[str, Dict[str, Any]] = {}
    required: List[str] = []
    if not isinstance(schema_raw, Mapping) or schema_raw.get("type", "object") != "object":
        errors.append("inputSchema must be an object schema")
    else:
        props = schema_raw.get("properties") or {}
        if not isinstance(props, Mapping):
            errors.append("inputSchema.properties must be a mapping")
        elif len(props) > 32:
            errors.append("inputSchema.properties exceeds maximum of 32 parameters")
        else:
            for pk, pv in props.items():
                if not isinstance(pk, str) or not pk or pk in _FORBIDDEN_JS_PROPS or not isinstance(pv, Mapping):
                    errors.append(f"Invalid parameter definition: {pk!r}")
                    continue
                ptype = str(pv.get("type") or "string")
                if ptype not in _ALLOWED_SCHEMA_TYPES:
                    errors.append(f"Unsupported parameter type {ptype!r} for {pk!r}")
                    continue
                norm_props[pk] = {
                    "type": ptype,
                    "description": str(pv.get("description") or "")[:256],
                }
        req_raw = schema_raw.get("required") or []
        if isinstance(req_raw, list):
            for rname in req_raw:
                if isinstance(rname, str) and rname in norm_props:
                    required.append(rname)

    if errors:
        return {"valid": False, "errors": errors, "action": None}
    return {
        "valid": True,
        "errors": [],
        "action": {
            "name": name,
            "description": str(description).strip(),
            "method": method,
            "endpoint": endpoint,
            "inputSchema": {
                "type": "object",
                "properties": norm_props,
                "required": required,
            },
        },
    }


class _WebMcpHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.candidates: List[Dict[str, Any]] = []
        self._current_form: Optional[Dict[str, Any]] = None
        self._in_json_script = False
        self._script_buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        low = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs}
        if low == "form" and amap.get("toolname"):
            self._current_form = {
                "name": amap["toolname"],
                "description": amap.get("tooldescription", ""),
                "method": amap.get("method", "GET").upper(),
                "endpoint": amap.get("action", ""),
                "inputSchema": {"type": "object", "properties": {}, "required": []},
            }
        elif low in ("input", "select", "textarea") and self._current_form is not None:
            pname = amap.get("name", "")
            if pname:
                itype = amap.get("type", "text").lower()
                jtype = "number" if itype == "number" else ("boolean" if itype == "checkbox" else "string")
                self._current_form["inputSchema"]["properties"][pname] = {
                    "type": jtype,
                    "description": amap.get("toolparamdescription", amap.get("placeholder", "")),
                }
                if "required" in amap:
                    self._current_form["inputSchema"]["required"].append(pname)
        elif low == "script" and amap.get("type", "").split(";", 1)[0].strip().lower() == "application/webmcp+json":
            self._in_json_script = True
            self._script_buf = []

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low == "form" and self._current_form is not None:
            self.candidates.append(self._current_form)
            self._current_form = None
        elif low == "script" and self._in_json_script:
            raw = "".join(self._script_buf).strip()
            self._in_json_script = False
            self._script_buf = []
            if raw and len(raw.encode("utf-8")) <= 65536:
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    return
                if isinstance(parsed, Mapping):
                    acts = parsed.get("actions")
                    if isinstance(acts, list):
                        self.candidates.extend(dict(a) for a in acts if isinstance(a, Mapping))
                    else:
                        self.candidates.append(dict(parsed))
                elif isinstance(parsed, list):
                    self.candidates.extend(dict(a) for a in parsed if isinstance(a, Mapping))

    def handle_data(self, data: str) -> None:
        if self._in_json_script:
            self._script_buf.append(data)


def extract_webmcp_actions(html_text: str, *, max_actions: int = 64) -> List[Dict[str, Any]]:
    """Extract and validate declarative WebMCP actions from HTML forms and JSON script blocks."""
    parser = _WebMcpHtmlParser()
    parser.feed(html_text)
    parser.close()
    valid_actions: List[Dict[str, Any]] = []
    for cand in parser.candidates:
        if len(valid_actions) >= max(0, max_actions):
            break
        res = validate_webmcp_action(cand)
        if res["valid"] and res["action"] is not None:
            valid_actions.append(res["action"])
    return valid_actions


# ---------------------------------------------------------------------------
# #390 OpenSearch parser & bang generator
# ---------------------------------------------------------------------------


def parse_opensearch_xml(xml_text: Union[str, bytes]) -> Dict[str, Any]:
    """Parse an OpenSearch 1.1 XML descriptor (XXE-safe) and generate a search bang."""
    root = _safe_xml_fromstring(xml_text)
    if _local_tag(root.tag) != "OpenSearchDescription":
        raise ValueError("Root element must be <OpenSearchDescription>")

    short_name = ""
    description = ""
    input_encoding = "UTF-8"
    urls: List[Dict[str, str]] = []
    for child in root:
        lt = _local_tag(child.tag)
        txt = (child.text or "").strip()
        if lt == "ShortName":
            short_name = txt
        elif lt == "Description":
            description = txt
        elif lt == "InputEncoding" and txt:
            input_encoding = txt
        elif lt == "Url":
            tmpl = child.attrib.get("template", "").strip()
            if _safe_link_href(tmpl, allowed_schemes=_SAFE_HTTP_SCHEMES) is None:
                continue
            urls.append(
                {
                    "template": tmpl,
                    "type": child.attrib.get("type", ""),
                    "rel": child.attrib.get("rel", "results"),
                    "method": child.attrib.get("method", "GET").upper(),
                }
            )

    if not short_name:
        raise ValueError("OpenSearchDescription missing <ShortName>")
    search_url = ""
    for rec in urls:
        if rec["type"] == "text/html" and rec["rel"] in ("", "results"):
            search_url = rec["template"]
            break
    if not search_url and urls:
        search_url = urls[0]["template"]
    slug = _OPENSEARCH_SLUG_RE.sub("", short_name.lower())[:12] or "search"
    return {
        "short_name": short_name,
        "description": description,
        "input_encoding": input_encoding,
        "urls": urls,
        "search_url": search_url,
        "bang": f"!{slug}",
        "bang_template": search_url,
    }


# ---------------------------------------------------------------------------
# #392 Local dev CA / mkcert cert badge detector
# ---------------------------------------------------------------------------

_LOCAL_DEV_MARKERS = (
    "caddy local authority",
    "asp.net core https development certificate",
    "development ca",
    "dev ca",
    "traefik default cert",
    "laravel valet",
    "ddev",
    "lando",
    "local root ca",
    "localhost ca",
)


def _flatten_dn(dn: Any) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if isinstance(dn, str):
        out["raw"] = dn
        return out
    if isinstance(dn, Mapping):
        for k, v in dn.items():
            out[str(k)] = str(v)
        return out
    if isinstance(dn, (tuple, list)):
        for rdn in dn:
            if isinstance(rdn, (tuple, list)):
                for pair in rdn:
                    if isinstance(pair, (tuple, list)) and len(pair) == 2:
                        out[str(pair[0])] = str(pair[1])
    return out


def _is_local_domain(host: str) -> bool:
    h = host.strip().lower().rstrip(".")
    if h in ("localhost", "127.0.0.1", "::1", "[::1]"):
        return True
    return h.endswith((".localhost", ".local", ".test", ".internal"))


def classify_tls_authority(cert_info: Mapping[str, Any]) -> Dict[str, Any]:
    """Classify a certificate as mkcert, local dev CA, self-signed, or public CA."""
    issuer = _flatten_dn(cert_info.get("issuer"))
    subject = _flatten_dn(cert_info.get("subject"))
    issuer_summary = " / ".join(f"{k}={v}" for k, v in issuer.items() if v) or "unknown"
    issuer_low = issuer_summary.lower()
    subject_summary = " / ".join(f"{k}={v}" for k, v in subject.items() if v)

    san_list: List[str] = []
    raw_san = cert_info.get("subjectAltName") or cert_info.get("san") or []
    if isinstance(raw_san, (tuple, list)):
        for entry in raw_san:
            if isinstance(entry, str):
                san_list.append(entry)
            elif isinstance(entry, (tuple, list)) and len(entry) == 2:
                san_list.append(str(entry[1]))
    cn = subject.get("commonName") or subject.get("CN") or ""
    if cn and cn not in san_list:
        san_list.append(cn)

    local_domains = [d for d in san_list if _is_local_domain(d)]
    non_local_domains = [d for d in san_list if d and not _is_local_domain(d)]
    explicit_self_signed = bool(cert_info.get("is_self_signed"))
    same_dn = bool(issuer_summary != "unknown" and subject_summary and issuer_low == subject_summary.lower())
    is_mkcert = "mkcert" in issuer_low
    is_dev_ca = any(marker in issuer_low for marker in _LOCAL_DEV_MARKERS)

    warning = ""
    if is_mkcert:
        category = "mkcert"
        badge = "DEV:mkcert"
        label = "Local mkcert Development Certificate"
        if non_local_domains:
            warning = f"mkcert certificate covers non-local host(s): {', '.join(non_local_domains[:4])}"
    elif is_dev_ca:
        category = "local_dev_ca"
        badge = "DEV:local-ca"
        label = "Local Development CA Certificate"
        if non_local_domains:
            warning = f"Local dev CA certificate covers non-local host(s): {', '.join(non_local_domains[:4])}"
    elif explicit_self_signed or same_dn:
        category = "self_signed"
        badge = "WARN:self-signed"
        label = "Self-Signed Certificate"
        warning = "Self-signed certificate is not chained to a trusted public CA"
    elif issuer_summary == "unknown":
        category = "unknown"
        badge = "UNKNOWN"
        label = "Unknown Certificate Authority"
    else:
        category = "public_ca"
        badge = "TLS:public-ca"
        label = "Public Certificate Authority"

    return {
        "category": category,
        "badge": badge,
        "label": label,
        "is_local_dev": category in ("mkcert", "local_dev_ca"),
        "is_mkcert": is_mkcert,
        "is_self_signed": category == "self_signed",
        "issuer_summary": issuer_summary,
        "local_domains": local_domains,
        "warning": warning,
    }


# ---------------------------------------------------------------------------
# #393 /.well-known/ parsers
# ---------------------------------------------------------------------------


def parse_security_txt(text: str, *, now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    """Parse an RFC 9116 /.well-known/security.txt document."""
    fields: Dict[str, List[str]] = {}
    errors: List[str] = []
    warnings: List[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            warnings.append(f"Ignoring malformed line: {line[:80]!r}")
            continue
        key, val = line.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if not k or not v:
            warnings.append(f"Ignoring empty field: {line[:80]!r}")
            continue
        fields.setdefault(k, []).append(v)

    for contact in fields.get("contact", []):
        low = contact.lower()
        if not low.startswith(("mailto:", "https://", "tel:")):
            errors.append(f"Invalid Contact scheme: {contact!r}")

    is_expired = False
    expires_vals = fields.get("expires", [])
    if not fields.get("contact"):
        errors.append("Missing required 'Contact' field")
    if not expires_vals:
        errors.append("Missing required 'Expires' field")
    else:
        exp_raw = expires_vals[0]
        iso = exp_raw[:-1] + "+00:00" if exp_raw.endswith("Z") else exp_raw
        try:
            exp_dt = datetime.datetime.fromisoformat(iso)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=datetime.timezone.utc)
            ref_now = now if now is not None else datetime.datetime.now(datetime.timezone.utc)
            is_expired = exp_dt <= ref_now
            if is_expired:
                warnings.append("security.txt has expired")
        except ValueError:
            errors.append(f"Invalid ISO-8601 Expires timestamp: {exp_raw!r}")

    return {
        "valid": len(errors) == 0,
        "is_expired": is_expired,
        "fields": fields,
        "errors": errors,
        "warnings": warnings,
    }


def parse_well_known_payload(kind: str, payload: Union[str, bytes]) -> Dict[str, Any]:
    """Parse common /.well-known/ resources safely (security.txt, JSON specs, host-meta XML)."""
    norm = kind.strip().lower().lstrip("/")
    if norm.startswith(".well-known/"):
        norm = norm[len(".well-known/") :]
    text = payload.decode("utf-8-sig") if isinstance(payload, bytes) else str(payload)

    if norm == "security.txt":
        return {"kind": norm, "format": "rfc9116", "data": parse_security_txt(text)}
    if norm == "change-password":
        safe = _safe_link_href(text.strip(), allowed_schemes=_SAFE_HTTP_SCHEMES)
        return {"kind": norm, "format": "url", "data": {"redirect_url": safe or ""}}
    if norm == "host-meta":
        root = _safe_xml_fromstring(payload)
        links = [
            {
                "rel": el.attrib.get("rel", ""),
                "type": el.attrib.get("type", ""),
                "href": _safe_link_href(el.attrib.get("href", ""), allowed_schemes=_SAFE_HTTP_SCHEMES) or "",
                "template": el.attrib.get("template", ""),
            }
            for el in root
            if _local_tag(el.tag) == "Link"
        ]
        return {"kind": norm, "format": "xrd-xml", "data": {"links": links}}
    if norm in (
        "webfinger",
        "assetlinks.json",
        "apple-app-site-association",
        "openid-configuration",
        "oauth-authorization-server",
        "matrix/client",
    ):
        obj = _load_json_bounded(payload)
        return {"kind": norm, "format": "json", "data": obj}
    raise ValueError(f"Unsupported .well-known resource kind: {kind!r}")


# ---------------------------------------------------------------------------
# #395 Zensical / MkDocs site exporter
# ---------------------------------------------------------------------------


def _yaml_quote(value: str) -> str:
    return json.dumps(_CTRL_RE.sub(" ", str(value)), ensure_ascii=False)


def _toml_quote(value: str) -> str:
    return json.dumps(_CTRL_RE.sub(" ", str(value)), ensure_ascii=False)


def _sanitize_doc_relpath(raw_path: str) -> str:
    cleaned = str(raw_path or "").strip().replace("\\", "/")
    if not cleaned or _CTRL_RE.search(cleaned) or cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise ValueError(f"Invalid documentation page path: {raw_path!r}")
    parts = [p for p in cleaned.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise ValueError(f"Path traversal forbidden in documentation path: {raw_path!r}")
    if not parts[-1].lower().endswith(".md"):
        parts[-1] = parts[-1] + ".md"
    return "/".join(parts)


def export_zensical_mkdocs_site(
    pages: Sequence[Mapping[str, Any]],
    output_dir: Union[str, os.PathLike[str]],
    *,
    site_name: str = "XENO Docs",
    site_url: str = "",
    engine: str = "zensical",
) -> Dict[str, Any]:
    """Export Markdown pages into a safe Zensical or MkDocs project directory."""
    eng = engine.strip().lower()
    if eng not in ("zensical", "mkdocs"):
        raise ValueError(f"Unsupported site engine {engine!r}; expected 'zensical' or 'mkdocs'")
    if site_url:
        _validate_http_url(site_url, label="site_url")

    root_dir = os.path.abspath(os.fspath(output_dir))
    docs_dir = os.path.join(root_dir, "docs")
    os.makedirs(docs_dir, exist_ok=True)
    docs_real = os.path.realpath(docs_dir)

    nav_entries: List[Tuple[str, str]] = []
    pages_written: List[str] = []
    for idx, page in enumerate(pages):
        rel_default = "index.md" if idx == 0 else f"page-{idx + 1}.md"
        rel = _sanitize_doc_relpath(str(page.get("path") or rel_default))
        title = str(page.get("title") or os.path.splitext(os.path.basename(rel))[0]).strip()
        content = str(page.get("content") or page.get("markdown") or "")
        if not content.lstrip().startswith("#"):
            content = f"# {title}\n\n{content}\n"

        dest = os.path.realpath(os.path.join(docs_real, *rel.split("/")))
        if os.path.commonpath([docs_real, dest]) != docs_real:
            raise ValueError(f"Documentation path escapes docs directory: {rel!r}")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        nav_entries.append((title, rel))
        pages_written.append(rel)

    if eng == "zensical":
        config_path = os.path.join(root_dir, "zensical.toml")
        lines = [
            "[project]",
            f"site_name = {_toml_quote(site_name)}",
        ]
        if site_url:
            lines.append(f"site_url = {_toml_quote(site_url)}")
        lines.append("nav = [")
        for title, rel in nav_entries:
            lines.append(f"  {{ {_toml_quote(title)} = {_toml_quote(rel)} }},")
        lines.append("]")
        config_text = "\n".join(lines) + "\n"
    else:
        config_path = os.path.join(root_dir, "mkdocs.yml")
        lines = [f"site_name: {_yaml_quote(site_name)}"]
        if site_url:
            lines.append(f"site_url: {_yaml_quote(site_url)}")
        lines.append("nav:")
        for title, rel in nav_entries:
            lines.append(f"  - {_yaml_quote(title)}: {_yaml_quote(rel)}")
        config_text = "\n".join(lines) + "\n"

    with open(config_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(config_text)

    return {
        "engine": eng,
        "config_path": config_path,
        "docs_dir": docs_dir,
        "pages_written": pages_written,
        "nav_entries": [{"title": t, "path": p} for t, p in nav_entries],
        "site_name": site_name,
    }


# ---------------------------------------------------------------------------
# #396 Wallabag / Linkding / Shaarli Read-It-Later request builder
# ---------------------------------------------------------------------------


def build_read_it_later_request(
    service: str,
    instance_url: str,
    target_url: str,
    *,
    title: str = "",
    tags: Sequence[str] = (),
    token: str = "",
    note: str = "",
    unread: bool = True,
) -> Dict[str, Any]:
    """Build an authenticated HTTP POST request for Wallabag, Linkding, or Shaarli."""
    svc = service.strip().lower()
    if svc not in ("wallabag", "linkding", "shaarli"):
        raise ValueError(f"Unsupported read-it-later service: {service!r}")
    base = _validate_http_url(instance_url, label="instance_url").rstrip("/")
    target = _validate_http_url(target_url, label="target_url")
    if _CRLF_RE.search(token):
        raise ValueError("Token must not contain CR/LF or NUL")
    clean_tags = [str(t).strip() for t in tags if str(t).strip()]

    headers: Dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
    if svc == "wallabag":
        endpoint = f"{base}/api/entries.json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        payload: Dict[str, Any] = {
            "url": target,
            "title": title,
            "tags": ",".join(clean_tags),
            "archive": 0 if unread else 1,
        }
    elif svc == "linkding":
        endpoint = f"{base}/api/bookmarks/"
        if token:
            headers["Authorization"] = f"Token {token}"
        payload = {
            "url": target,
            "title": title,
            "description": note,
            "tag_names": clean_tags,
            "unread": bool(unread),
        }
    else:
        endpoint = f"{base}/api/v1/links"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        payload = {
            "url": target,
            "title": title,
            "description": note,
            "tags": clean_tags,
            "private": True,
        }

    return {
        "service": svc,
        "method": "POST",
        "url": endpoint,
        "headers": headers,
        "redacted_headers": _redact_header_map(headers),
        "body": payload,
    }


# ---------------------------------------------------------------------------
# #397 HTTP cache header validator
# ---------------------------------------------------------------------------


def _parse_cache_control(raw: str) -> Dict[str, Union[bool, str]]:
    directives: Dict[str, Union[bool, str]] = {}
    for token in raw.split(","):
        part = token.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            directives[k.strip().lower()] = v.strip().strip('"')
        else:
            directives[part.lower()] = True
    return directives


def analyze_http_cache_headers(
    headers: Mapping[str, str], *, is_sensitive: bool = False
) -> Dict[str, Any]:
    """Validate HTTP caching directives, validators, and privacy safety."""
    norm = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    cc = _parse_cache_control(norm.get("cache-control", ""))
    issues: List[str] = []
    recommendations: List[str] = []
    score = 100

    no_store = bool(cc.get("no-store"))
    no_cache = bool(cc.get("no-cache"))
    is_public = bool(cc.get("public"))
    is_private = bool(cc.get("private"))
    is_immutable = bool(cc.get("immutable"))
    etag = norm.get("etag", "")
    last_mod = norm.get("last-modified", "")
    vary = norm.get("vary", "")
    has_validator = bool(etag or last_mod)

    max_age: Optional[int] = None
    if "max-age" in cc and isinstance(cc["max-age"], str):
        try:
            max_age = int(cc["max-age"])
            if max_age < 0:
                issues.append("Negative max-age directive")
                score -= 20
        except ValueError:
            issues.append(f"Invalid max-age value: {cc['max-age']!r}")
            score -= 20

    s_maxage: Optional[int] = None
    if "s-maxage" in cc and isinstance(cc["s-maxage"], str):
        try:
            s_maxage = int(cc["s-maxage"])
        except ValueError:
            issues.append(f"Invalid s-maxage value: {cc['s-maxage']!r}")
            score -= 10

    if not norm.get("cache-control"):
        issues.append("Missing Cache-Control header")
        recommendations.append("Add an explicit Cache-Control header")
        score -= 25

    if no_store and is_public:
        issues.append("Conflicting Cache-Control directives: no-store and public")
        score -= 25
    if is_public and is_private:
        issues.append("Conflicting Cache-Control directives: public and private")
        score -= 20

    if is_sensitive and (is_public or not (no_store or is_private)):
        issues.append("Sensitive response must set Cache-Control: no-store/private without public")
        recommendations.append("Set Cache-Control: no-store for sensitive responses")
        score -= 40

    if vary.strip() == "*":
        issues.append("Vary: * effectively disables shared caching")
        score -= 15

    cacheable = not no_store and (is_public or (max_age is not None and max_age > 0) or bool(s_maxage))
    if cacheable and not no_store and not has_validator:
        recommendations.append("Add ETag or Last-Modified for conditional revalidation")
        score -= 10
    if "pragma" in norm:
        recommendations.append("Legacy Pragma header can be replaced by Cache-Control")

    score = max(0, min(100, score))
    grade = "A" if score >= 90 else ("B" if score >= 75 else ("C" if score >= 60 else ("D" if score >= 40 else "F")))
    return {
        "cacheable": cacheable,
        "no_cache": no_cache,
        "is_immutable": is_immutable,
        "has_validator": has_validator,
        "weak_etag": etag.startswith("W/"),
        "max_age": max_age,
        "s_maxage": s_maxage,
        "directives": cc,
        "score": score,
        "grade": grade,
        "issues": issues,
        "recommendations": recommendations,
    }


# ---------------------------------------------------------------------------
# #398 Element Picker cosmetic Adblock rule JS generator
# ---------------------------------------------------------------------------


def build_element_picker_js(*, max_selector_depth: int = 5) -> str:
    """Generate a self-contained JS snippet for picking DOM elements and emitting ##selector rules."""
    depth = max(1, min(10, int(max_selector_depth)))
    return f"""(function() {{
  'use strict';
  if (window.__xenoElementPickerActive) return;
  window.__xenoElementPickerActive = true;
  const MAX_DEPTH = {depth};
  const overlay = document.createElement('div');
  overlay.setAttribute('data-xeno-picker', 'overlay');
  overlay.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;border:2px solid #e0b05c;background:rgba(224,176,92,0.18);display:none;';
  document.documentElement.appendChild(overlay);
  function cssEsc(v) {{
    if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape(v);
    return String(v).replace(/[^a-zA-Z0-9_-]/g, '\\\\$&');
  }}
  function buildSelector(el) {{
    const parts = [];
    let cur = el;
    let d = 0;
    while (cur && cur.nodeType === 1 && cur !== document.documentElement && d < MAX_DEPTH) {{
      if (cur.id) {{ parts.unshift('#' + cssEsc(cur.id)); break; }}
      let seg = cur.tagName.toLowerCase();
      if (typeof cur.className === 'string') {{
        const cls = cur.className.trim().split(/\\s+/).filter(Boolean).slice(0, 2);
        if (cls.length) seg += '.' + cls.map(cssEsc).join('.');
      }}
      parts.unshift(seg);
      cur = cur.parentElement;
      d += 1;
    }}
    return parts.join(' > ') || 'div';
  }}
  function cleanup() {{
    window.__xenoElementPickerActive = false;
    document.removeEventListener('pointermove', onMove, true);
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('keydown', onKey, true);
    if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
  }}
  function onMove(e) {{
    const t = e.target;
    if (!t || t === overlay || t.nodeType !== 1) return;
    const r = t.getBoundingClientRect();
    overlay.style.display = 'block';
    overlay.style.left = r.left + 'px';
    overlay.style.top = r.top + 'px';
    overlay.style.width = r.width + 'px';
    overlay.style.height = r.height + 'px';
  }}
  function onClick(e) {{
    e.preventDefault();
    e.stopPropagation();
    const sel = buildSelector(e.target);
    const rule = (location.hostname || '') + '##' + sel;
    window.postMessage({{ type: 'xeno_cosmetic_rule', selector: sel, rule: rule }}, '*');
    cleanup();
  }}
  function onKey(e) {{
    if (e.key === 'Escape') cleanup();
  }}
  document.addEventListener('pointermove', onMove, true);
  document.addEventListener('click', onClick, true);
  document.addEventListener('keydown', onKey, true);
}})();"""


# ---------------------------------------------------------------------------
# #399 Signed declarative recipe export / verify
# ---------------------------------------------------------------------------


def _normalize_secret(secret_key: Union[str, bytes]) -> bytes:
    if isinstance(secret_key, str):
        key = secret_key.encode("utf-8")
    elif isinstance(secret_key, bytes):
        key = secret_key
    else:
        raise ValueError("secret_key must be str or bytes")
    if not key:
        raise ValueError("secret_key must be non-empty")
    return key


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_recipe_bundle(
    recipe: Mapping[str, Any],
    secret_key: Union[str, bytes],
    *,
    key_id: str = "default",
) -> Dict[str, Any]:
    """Export a declarative recipe wrapped with SHA-256 integrity hash and HMAC-SHA256 signature."""
    key = _normalize_secret(secret_key)
    payload = copy.deepcopy(dict(recipe))
    digest = hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()
    sig_input = f"XENO_RECIPE_V1:{key_id}:{digest}".encode("utf-8")
    signature = hmac.new(key, sig_input, hashlib.sha256).hexdigest()
    return {
        "schema": "XENO_RECIPE_BUNDLE_V1",
        "algorithm": "HMAC-SHA256",
        "key_id": str(key_id),
        "payload": payload,
        "payload_sha256": digest,
        "signature": signature,
    }


def verify_recipe_bundle(
    bundle: Mapping[str, Any],
    secret_key: Union[str, bytes],
) -> Dict[str, Any]:
    """Verify a signed recipe bundle using constant-time HMAC/digest comparisons."""
    key = _normalize_secret(secret_key)
    if bundle.get("schema") != "XENO_RECIPE_BUNDLE_V1" or bundle.get("algorithm") != "HMAC-SHA256":
        return {"valid": False, "reason": "invalid_schema", "key_id": str(bundle.get("key_id") or ""), "payload": None}
    payload = bundle.get("payload")
    claimed_hash = bundle.get("payload_sha256")
    claimed_sig = bundle.get("signature")
    key_id = str(bundle.get("key_id") or "")
    if not isinstance(payload, Mapping) or not isinstance(claimed_hash, str) or not isinstance(claimed_sig, str):
        return {"valid": False, "reason": "missing_fields", "key_id": key_id, "payload": None}
    actual_hash = hashlib.sha256(_canonical_json_bytes(dict(payload))).hexdigest()
    if not hmac.compare_digest(actual_hash, claimed_hash.lower()):
        return {"valid": False, "reason": "payload_hash_mismatch", "key_id": key_id, "payload": None}
    sig_input = f"XENO_RECIPE_V1:{key_id}:{actual_hash}".encode("utf-8")
    expected_sig = hmac.new(key, sig_input, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, claimed_sig.lower()):
        return {"valid": False, "reason": "signature_mismatch", "key_id": key_id, "payload": None}
    return {"valid": True, "reason": "ok", "key_id": key_id, "payload": copy.deepcopy(dict(payload))}


# ---------------------------------------------------------------------------
# #400 Synthetic web regression test catalog
# ---------------------------------------------------------------------------

WEB_REGRESSION_CORPUS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "html5_article",
        "category": "html",
        "description": "Semantic HTML5 article with heading and paragraph",
        "input": "<!doctype html><html><head><title>Article</title></head><body><article><h1>Hello</h1><p>Body text.</p></article></body></html>",
        "expected_checks": ["title_extracted", "no_script_exec"],
    },
    {
        "id": "xss_script_and_onerror",
        "category": "xss",
        "description": "Inline script and image onerror injection payload",
        "input": '<p><img src=x onerror="alert(1)"><script>window.x=1</script>Safe</p>',
        "expected_checks": ["escaped_output", "strict_csp"],
    },
    {
        "id": "xxe_doctype_entity",
        "category": "xxe",
        "description": "XML DOCTYPE with external entity declaration",
        "input": '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><opml><body>&xxe;</body></opml>',
        "expected_checks": ["rejected_xxe"],
    },
    {
        "id": "redirect_tracker_url",
        "category": "url",
        "description": "Nested redirect with UTM tracking parameters",
        "input": "https://example.test/out?url=https%3A%2F%2Fdest.example%2F%3Futm_source%3Dmail%26q%3D1",
        "expected_checks": ["clean_query"],
    },
    {
        "id": "unicode_bidi_text",
        "category": "i18n",
        "description": "Multilingual FR/EN/JP text with RTL override char",
        "input": "Cafe\u0301 \u202eabc \u65e5\u672c\u8a9e",
        "expected_checks": ["utf8_preserved"],
    },
    {
        "id": "malformed_unclosed_tags",
        "category": "html",
        "description": "Unclosed nested HTML elements",
        "input": "<div><p>One<b>Two</div>",
        "expected_checks": ["no_crash"],
    },
    {
        "id": "gemtext_document",
        "category": "gemini",
        "description": "Gemtext with headings, links, list, quote, and preformatted block",
        "input": "# Title\n=> gemini://example.test/next Next\n* Item\n> Quote\n```py\nprint(1)\n```",
        "expected_checks": ["strict_csp", "gemtext_blocks"],
    },
    {
        "id": "gophermap_menu",
        "category": "gopher",
        "description": "Gophermap with info, directory, error, and external URL entries",
        "input": "iWelcome\t\terror.host\t1\n1Docs\t/docs\tgopher.example\t70\nhBad\tURL:javascript:alert(1)\terror.host\t1\n.",
        "expected_checks": ["strict_csp", "blocked_js_scheme"],
    },
    {
        "id": "opensearch_descriptor",
        "category": "opensearch",
        "description": "OpenSearch 1.1 XML descriptor",
        "input": '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/"><ShortName>Example</ShortName><Url type="text/html" template="https://example.test/search?q={searchTerms}"/></OpenSearchDescription>',
        "expected_checks": ["bang_generated"],
    },
    {
        "id": "opds_12_feed",
        "category": "opds",
        "description": "Minimal OPDS 1.2 Atom acquisition feed",
        "input": '<feed xmlns="http://www.w3.org/2005/Atom"><title>Books</title><entry><id>1</id><title>Tome</title><link rel="http://opds-spec.org/acquisition" href="https://example.test/book.epub" type="application/epub+zip"/></entry></feed>',
        "expected_checks": ["acquisition_link_parsed"],
    },
    {
        "id": "webmcp_form_action",
        "category": "webmcp",
        "description": "Declarative WebMCP HTML form with typed parameter",
        "input": '<form toolname="find_book" tooldescription="Find a book" action="/api/books" method="GET"><input name="q" type="text" required></form>',
        "expected_checks": ["action_validated"],
    },
    {
        "id": "robots_and_llms",
        "category": "discovery",
        "description": "robots.txt paired with sitemap directive",
        "input": "User-agent: *\nDisallow: /private\nSitemap: https://example.test/sitemap.xml\n",
        "expected_checks": ["sitemap_extracted"],
    },
)


# ---------------------------------------------------------------------------
# #182 Bounded REST / GraphQL request helper
# ---------------------------------------------------------------------------

_ALLOWED_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})


def build_api_request(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[Mapping[str, str]] = None,
    body: Any = None,
    graphql_query: Optional[str] = None,
    graphql_variables: Optional[Mapping[str, Any]] = None,
    max_body_bytes: int = 1024 * 1024,
    timeout_s: float = 15.0,
) -> Dict[str, Any]:
    """Build a bounded, header-validated REST or GraphQL request descriptor."""
    target = _validate_http_url(url, label="API URL")
    norm_method = method.strip().upper()
    if norm_method not in _ALLOWED_HTTP_METHODS:
        raise ValueError(f"Unsupported HTTP method: {method!r}")
    if not (0.1 <= float(timeout_s) <= 120.0):
        raise ValueError("timeout_s must be between 0.1 and 120.0 seconds")

    clean_headers: Dict[str, str] = {}
    for k, v in (headers or {}).items():
        ks, vs = str(k).strip(), str(v)
        if not ks or _CRLF_RE.search(ks) or _CRLF_RE.search(vs) or ":" in ks:
            raise ValueError(f"Invalid HTTP header: {ks!r}")
        clean_headers[ks] = vs

    body_bytes: Optional[bytes] = None
    if graphql_query is not None:
        gq = str(graphql_query).strip()
        if not gq:
            raise ValueError("graphql_query must be non-empty")
        norm_method = "POST"
        gql_payload: Dict[str, Any] = {"query": gq}
        if graphql_variables is not None:
            gql_payload["variables"] = dict(graphql_variables)
        body_bytes = json.dumps(gql_payload, ensure_ascii=False).encode("utf-8")
        if not any(hk.lower() == "content-type" for hk in clean_headers):
            clean_headers["Content-Type"] = "application/json"
    elif body is not None:
        if isinstance(body, bytes):
            body_bytes = body
        elif isinstance(body, str):
            body_bytes = body.encode("utf-8")
        else:
            body_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
            if not any(hk.lower() == "content-type" for hk in clean_headers):
                clean_headers["Content-Type"] = "application/json"

    if body_bytes is not None and len(body_bytes) > max_body_bytes:
        raise ValueError(f"Request body exceeds max_body_bytes ({max_body_bytes})")

    return {
        "method": norm_method,
        "url": target,
        "headers": clean_headers,
        "redacted_headers": _redact_header_map(clean_headers),
        "body_bytes": body_bytes,
        "body_size": len(body_bytes) if body_bytes is not None else 0,
        "timeout_s": float(timeout_s),
    }


def format_api_response(
    status: int,
    headers: Mapping[str, str],
    body: Union[str, bytes],
    *,
    max_bytes: int = 256 * 1024,
) -> Dict[str, Any]:
    """Format an API response safely with bounded body size and redacted sensitive headers."""
    raw = body.encode("utf-8") if isinstance(body, str) else bytes(body)
    truncated = len(raw) > max_bytes
    sliced = raw[:max_bytes]
    text = sliced.decode("utf-8", errors="replace")
    parsed_json: Any = None
    is_json = False
    pretty = text
    if not truncated:
        try:
            parsed_json = json.loads(text)
            is_json = True
            pretty = json.dumps(parsed_json, ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            pass
    return {
        "status": int(status),
        "ok": 200 <= int(status) < 300,
        "safe_headers": _redact_header_map(headers),
        "content_length": len(raw),
        "truncated": truncated,
        "is_json": is_json,
        "json": parsed_json,
        "formatted_body": pretty,
    }


# ---------------------------------------------------------------------------
# #183 HTTP security header + TLS deep inspector
# ---------------------------------------------------------------------------

_WEAK_CIPHER_TOKENS = ("RC4", "DES", "3DES", "NULL", "EXPORT", "MD5", "ANON")


def inspect_http_and_tls_security(
    url: str,
    headers: Mapping[str, str],
    *,
    tls_info: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Deeply inspect HTTP security headers, cookie attributes, and optional TLS metadata."""
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    norm = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    findings: List[str] = []
    header_score = 100

    # HSTS
    hsts = norm.get("strict-transport-security", "")
    if scheme == "https":
        if not hsts:
            findings.append("Missing Strict-Transport-Security on HTTPS response")
            header_score -= 20
        elif "max-age=0" in hsts.replace(" ", "").lower():
            findings.append("HSTS max-age is 0 (disabled)")
            header_score -= 20
    # CSP
    csp = norm.get("content-security-policy", "")
    if not csp:
        findings.append("Missing Content-Security-Policy header")
        header_score -= 25
    else:
        csp_low = csp.lower()
        if "'unsafe-eval'" in csp_low:
            findings.append("CSP permits 'unsafe-eval'")
            header_score -= 15
        if "'unsafe-inline'" in csp_low and "script-src" in csp_low:
            findings.append("CSP script-src may permit 'unsafe-inline'")
            header_score -= 10
    # X-Content-Type-Options
    xcto = norm.get("x-content-type-options", "").lower()
    if xcto != "nosniff":
        findings.append("Missing or invalid X-Content-Type-Options: nosniff")
        header_score -= 10
    # Framing protection
    xfo = norm.get("x-frame-options", "")
    if not xfo and "frame-ancestors" not in csp.lower():
        findings.append("Missing framing protection (X-Frame-Options or CSP frame-ancestors)")
        header_score -= 10
    # Referrer-Policy
    if not norm.get("referrer-policy"):
        findings.append("Missing Referrer-Policy")
        header_score -= 5
    # Permissions-Policy
    if not norm.get("permissions-policy"):
        findings.append("Missing Permissions-Policy")
        header_score -= 5

    # Cookie audit
    cookies_audit: List[Dict[str, Any]] = []
    set_cookie = norm.get("set-cookie", "")
    if set_cookie:
        sc_low = set_cookie.lower()
        has_secure = "secure" in sc_low
        has_httponly = "httponly" in sc_low
        has_samesite = "samesite=" in sc_low
        cookies_audit.append({"secure": has_secure, "httponly": has_httponly, "samesite": has_samesite})
        if scheme == "https" and not has_secure:
            findings.append("Set-Cookie missing Secure flag on HTTPS")
            header_score -= 10
        if not has_httponly:
            findings.append("Set-Cookie missing HttpOnly flag")
            header_score -= 5
        if not has_samesite:
            findings.append("Set-Cookie missing SameSite attribute")
            header_score -= 5

    header_score = max(0, min(100, header_score))

    # TLS audit
    tls_score: Optional[int] = None
    tls_audit: Dict[str, Any] = {}
    if tls_info is not None:
        tls_score = 100
        proto = str(tls_info.get("protocol") or tls_info.get("version") or "").upper()
        cipher = str(tls_info.get("cipher") or "").upper()
        days_left = tls_info.get("cert_days_remaining")
        if proto and proto not in ("TLSV1.3", "TLSV1.2", "TLS1.3", "TLS1.2"):
            findings.append(f"Deprecated TLS protocol version: {proto}")
            tls_score -= 45
        if cipher and any(tok in cipher for tok in _WEAK_CIPHER_TOKENS):
            findings.append(f"Weak TLS cipher suite: {cipher}")
            tls_score -= 40
        if isinstance(days_left, (int, float)):
            if days_left < 0:
                findings.append("TLS certificate is expired")
                tls_score -= 50
            elif days_left < 14:
                findings.append(f"TLS certificate expires soon ({int(days_left)} days)")
                tls_score -= 15
        cert_meta = tls_info.get("cert")
        authority = classify_tls_authority(cert_meta) if isinstance(cert_meta, Mapping) else None
        if authority and authority.get("warning"):
            findings.append(str(authority["warning"]))
        tls_score = max(0, min(100, tls_score))
        tls_audit = {
            "protocol": proto,
            "cipher": cipher,
            "cert_days_remaining": days_left,
            "authority": authority,
        }

    overall = header_score if tls_score is None else int(round((header_score + tls_score) / 2))
    grade = "A" if overall >= 90 else ("B" if overall >= 75 else ("C" if overall >= 60 else ("D" if overall >= 40 else "F")))
    return {
        "url": url,
        "scheme": scheme,
        "header_score": header_score,
        "tls_score": tls_score,
        "overall_score": overall,
        "grade": grade,
        "headers_audit": {
            "hsts": bool(hsts),
            "csp": bool(csp),
            "x_content_type_options": xcto,
            "x_frame_options": xfo,
            "referrer_policy": norm.get("referrer-policy", ""),
            "permissions_policy": norm.get("permissions-policy", ""),
            "coop": norm.get("cross-origin-opener-policy", ""),
            "coep": norm.get("cross-origin-embedder-policy", ""),
            "corp": norm.get("cross-origin-resource-policy", ""),
        },
        "tls_audit": tls_audit,
        "cookies_audit": cookies_audit,
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# #184 HAR 1.2 exporter with automatic cookie/auth redaction
# ---------------------------------------------------------------------------


def _har_headers(raw_headers: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    if isinstance(raw_headers, Mapping):
        for k, v in raw_headers.items():
            ks = str(k)
            val = "[REDACTED]" if ks.lower() in _SENSITIVE_HEADERS else str(v)
            out.append({"name": ks, "value": val})
    elif isinstance(raw_headers, list):
        for item in raw_headers:
            if isinstance(item, Mapping):
                ks = str(item.get("name") or "")
                val = "[REDACTED]" if ks.lower() in _SENSITIVE_HEADERS else str(item.get("value") or "")
                out.append({"name": ks, "value": val})
    return out


def _har_cookies(raw_cookies: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    if isinstance(raw_cookies, Mapping):
        for k in raw_cookies:
            out.append({"name": str(k), "value": "[REDACTED]"})
    elif isinstance(raw_cookies, list):
        for item in raw_cookies:
            if isinstance(item, Mapping) and item.get("name"):
                out.append({"name": str(item["name"]), "value": "[REDACTED]"})
    return out


def build_har_archive(
    entries: Sequence[Mapping[str, Any]],
    *,
    creator_name: str = "XENO-Browser",
    creator_version: str = "11.0.0",
) -> Dict[str, Any]:
    """Export HTTP transactions as HAR 1.2 with automatic auth/cookie/token redaction."""
    har_entries: List[Dict[str, Any]] = []
    for entry in entries:
        raw_req = entry.get("request")
        req: Mapping[str, Any] = raw_req if isinstance(raw_req, Mapping) else {}
        raw_resp = entry.get("response")
        resp: Mapping[str, Any] = raw_resp if isinstance(raw_resp, Mapping) else {}
        raw_url = str(req.get("url") or entry.get("url") or "")
        safe_url, har_qs = _redact_query_params_in_url(raw_url)
        body_text = str(resp.get("body") or resp.get("text") or "")
        mime_type = str(resp.get("mime_type") or resp.get("mimeType") or "application/octet-stream")
        started = str(entry.get("startedDateTime") or datetime.datetime.now(datetime.timezone.utc).isoformat())
        elapsed_ms = float(entry.get("time_ms") or entry.get("time") or 0.0)
        har_entries.append(
            {
                "startedDateTime": started,
                "time": elapsed_ms,
                "request": {
                    "method": str(req.get("method") or entry.get("method") or "GET").upper(),
                    "url": safe_url,
                    "httpVersion": str(req.get("httpVersion") or "HTTP/1.1"),
                    "cookies": _har_cookies(req.get("cookies")),
                    "headers": _har_headers(req.get("headers") or entry.get("request_headers")),
                    "queryString": har_qs,
                    "headersSize": -1,
                    "bodySize": int(req.get("bodySize") or 0),
                },
                "response": {
                    "status": int(resp.get("status") or entry.get("status") or 0),
                    "statusText": str(resp.get("statusText") or ""),
                    "httpVersion": str(resp.get("httpVersion") or "HTTP/1.1"),
                    "cookies": _har_cookies(resp.get("cookies")),
                    "headers": _har_headers(resp.get("headers") or entry.get("response_headers")),
                    "content": {
                        "size": len(body_text.encode("utf-8")),
                        "mimeType": mime_type,
                        "text": body_text,
                    },
                    "redirectURL": "",
                    "headersSize": -1,
                    "bodySize": len(body_text.encode("utf-8")),
                },
                "cache": {},
                "timings": {"send": 0, "wait": elapsed_ms, "receive": 0},
            }
        )
    return {
        "log": {
            "version": "1.2",
            "creator": {"name": creator_name, "version": creator_version},
            "entries": har_entries,
        }
    }


# ---------------------------------------------------------------------------
# #185 Responsive mobile viewport presets
# ---------------------------------------------------------------------------

VIEWPORT_PRESETS: Dict[str, Dict[str, Any]] = {
    "iphone_se": {
        "name": "iPhone SE",
        "width": 375,
        "height": 667,
        "device_scale_factor": 2.0,
        "mobile": True,
        "has_touch": True,
        "category": "phone",
    },
    "iphone_15": {
        "name": "iPhone 15",
        "width": 393,
        "height": 852,
        "device_scale_factor": 3.0,
        "mobile": True,
        "has_touch": True,
        "category": "phone",
    },
    "pixel_8": {
        "name": "Pixel 8",
        "width": 412,
        "height": 915,
        "device_scale_factor": 2.625,
        "mobile": True,
        "has_touch": True,
        "category": "phone",
    },
    "galaxy_s24": {
        "name": "Galaxy S24",
        "width": 360,
        "height": 780,
        "device_scale_factor": 3.0,
        "mobile": True,
        "has_touch": True,
        "category": "phone",
    },
    "ipad_mini": {
        "name": "iPad Mini",
        "width": 768,
        "height": 1024,
        "device_scale_factor": 2.0,
        "mobile": True,
        "has_touch": True,
        "category": "tablet",
    },
    "ipad_pro": {
        "name": "iPad Pro 12.9",
        "width": 1024,
        "height": 1366,
        "device_scale_factor": 2.0,
        "mobile": True,
        "has_touch": True,
        "category": "tablet",
    },
    "laptop_1280": {
        "name": "Laptop 1280x720",
        "width": 1280,
        "height": 720,
        "device_scale_factor": 1.0,
        "mobile": False,
        "has_touch": False,
        "category": "desktop",
    },
    "desktop_1920": {
        "name": "Desktop 1080p",
        "width": 1920,
        "height": 1080,
        "device_scale_factor": 1.0,
        "mobile": False,
        "has_touch": False,
        "category": "desktop",
    },
    "ultrawide_2560": {
        "name": "Ultrawide 2560x1080",
        "width": 2560,
        "height": 1080,
        "device_scale_factor": 1.0,
        "mobile": False,
        "has_touch": False,
        "category": "desktop",
    },
}


# ---------------------------------------------------------------------------
# #187 OpenAPI / sitemap.xml / robots.txt / llms.txt detector & parser
# ---------------------------------------------------------------------------


def parse_robots_txt(text: str) -> Dict[str, Any]:
    """Parse robots.txt user-agent groups, allow/disallow rules, crawl delays, and sitemaps."""
    groups: List[Dict[str, Any]] = []
    sitemaps: List[str] = []
    current: Optional[Dict[str, Any]] = None
    in_rules = False

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if k == "sitemap":
            safe = _safe_link_href(v, allowed_schemes=_SAFE_HTTP_SCHEMES)
            if safe:
                sitemaps.append(safe)
            continue
        if k == "user-agent":
            if current is None or in_rules:
                current = {"user_agents": [v], "allow": [], "disallow": [], "crawl_delay": None}
                groups.append(current)
                in_rules = False
            else:
                current["user_agents"].append(v)
        elif current is not None:
            in_rules = True
            if k == "allow":
                current["allow"].append(v)
            elif k == "disallow":
                current["disallow"].append(v)
            elif k == "crawl-delay":
                try:
                    current["crawl_delay"] = float(v)
                except ValueError:
                    pass
    return {"groups": groups, "sitemaps": sitemaps}


def parse_sitemap_xml(xml_text: Union[str, bytes], *, max_urls: int = 5000) -> Dict[str, Any]:
    """Parse a sitemap.xml <urlset> or <sitemapindex> safely (XXE-safe)."""
    root = _safe_xml_fromstring(xml_text)
    rtag = _local_tag(root.tag).lower()
    if rtag not in ("urlset", "sitemapindex"):
        raise ValueError(f"Unsupported sitemap root element: {rtag!r}")

    def _extract_child(el: ET.Element, name: str) -> str:
        for ch in el:
            if _local_tag(ch.tag).lower() == name:
                return (ch.text or "").strip()
        return ""

    urls: List[Dict[str, str]] = []
    sitemaps: List[Dict[str, str]] = []
    truncated = False
    if rtag == "urlset":
        for ch in root:
            if _local_tag(ch.tag).lower() != "url":
                continue
            if len(urls) >= max(0, max_urls):
                truncated = True
                break
            loc = _safe_link_href(_extract_child(ch, "loc"), allowed_schemes=_SAFE_HTTP_SCHEMES)
            if not loc:
                continue
            urls.append(
                {
                    "loc": loc,
                    "lastmod": _extract_child(ch, "lastmod"),
                    "changefreq": _extract_child(ch, "changefreq"),
                    "priority": _extract_child(ch, "priority"),
                }
            )
    else:
        for ch in root:
            if _local_tag(ch.tag).lower() != "sitemap":
                continue
            if len(sitemaps) >= max(0, max_urls):
                truncated = True
                break
            loc = _safe_link_href(_extract_child(ch, "loc"), allowed_schemes=_SAFE_HTTP_SCHEMES)
            if not loc:
                continue
            sitemaps.append({"loc": loc, "lastmod": _extract_child(ch, "lastmod")})
    return {
        "kind": rtag,
        "urls": urls,
        "sitemaps": sitemaps,
        "count": len(urls) if rtag == "urlset" else len(sitemaps),
        "truncated": truncated,
    }


_LLMS_LINK_RE = re.compile(r"^[-*]\s+\[([^\]]+)\]\(([^)\s]+)\)(?:\s*:\s*(.*))?$")


def parse_llms_txt(text: str) -> Dict[str, Any]:
    """Parse an llmstxt.org Markdown index file."""
    title = ""
    summary_lines: List[str] = []
    sections: List[Dict[str, Any]] = []
    current_section: Optional[Dict[str, Any]] = None

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.strip()
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif line.startswith("> ") and not sections:
            summary_lines.append(line[2:].strip())
        elif line.startswith("## "):
            current_section = {"heading": line[3:].strip(), "links": []}
            sections.append(current_section)
        elif current_section is not None:
            m = _LLMS_LINK_RE.match(line)
            if m:
                safe = _safe_link_href(m.group(2), allowed_schemes=_SAFE_HTTP_SCHEMES)
                if safe:
                    current_section["links"].append(
                        {"title": m.group(1).strip(), "url": safe, "description": (m.group(3) or "").strip()}
                    )
    return {
        "title": title,
        "summary": " ".join(summary_lines),
        "sections": sections,
    }


def detect_openapi_spec(payload: Union[str, bytes, Mapping[str, Any]]) -> Dict[str, Any]:
    """Detect OpenAPI 3.x or Swagger 2.0 specs from dicts, JSON, or simple YAML text."""
    obj: Optional[Mapping[str, Any]] = None
    if isinstance(payload, Mapping):
        obj = payload
    else:
        text = payload.decode("utf-8-sig", errors="replace") if isinstance(payload, bytes) else str(payload)
        stripped = text.lstrip("\ufeff \t\r\n")
        if stripped.startswith("{"):
            try:
                loaded = _load_json_bounded(text)
                if isinstance(loaded, Mapping):
                    obj = loaded
            except ValueError:
                return {"detected": False, "format": "", "spec_version": "", "title": "", "version": "", "paths_count": 0, "paths": [], "servers": []}
        else:
            # Lightweight YAML top-level detection (pure stdlib, no PyYAML dependency).
            m_oa = re.search(r"(?m)^openapi\s*:\s*['\"]?([3]\.\d+(?:\.\d+)?)['\"]?\s*$", text)
            m_sw = re.search(r"(?m)^swagger\s*:\s*['\"]?(2\.0)['\"]?\s*$", text)
            if not m_oa and not m_sw:
                return {"detected": False, "format": "", "spec_version": "", "title": "", "version": "", "paths_count": 0, "paths": [], "servers": []}
            m_title = re.search(r"(?m)^\s+title\s*:\s*['\"]?([^\r\n'\"]+)['\"]?\s*$", text)
            m_ver = re.search(r"(?m)^\s+version\s*:\s*['\"]?([^\r\n'\"]+)['\"]?\s*$", text)
            yaml_paths = re.findall(r"(?m)^  (/[^:\s]+)\s*:", text)
            return {
                "detected": True,
                "format": "openapi-3" if m_oa else "swagger-2",
                "spec_version": m_oa.group(1) if m_oa else (m_sw.group(1) if m_sw else ""),
                "title": m_title.group(1).strip() if m_title else "",
                "version": m_ver.group(1).strip() if m_ver else "",
                "paths_count": len(yaml_paths),
                "paths": yaml_paths,
                "servers": [],
            }

    if obj is None:
        return {"detected": False, "format": "", "spec_version": "", "title": "", "version": "", "paths_count": 0, "paths": [], "servers": []}
    oa_ver = obj.get("openapi")
    sw_ver = obj.get("swagger")
    if isinstance(oa_ver, str) and oa_ver.startswith("3."):
        fmt = "openapi-3"
        spec_ver = oa_ver
    elif str(sw_ver) == "2.0":
        fmt = "swagger-2"
        spec_ver = "2.0"
    else:
        return {"detected": False, "format": "", "spec_version": "", "title": "", "version": "", "paths_count": 0, "paths": [], "servers": []}

    raw_info = obj.get("info")
    info: Mapping[str, Any] = raw_info if isinstance(raw_info, Mapping) else {}
    raw_paths = obj.get("paths")
    paths_map: Mapping[str, Any] = raw_paths if isinstance(raw_paths, Mapping) else {}
    servers: List[str] = []
    raw_servers = obj.get("servers")
    if isinstance(raw_servers, list):
        for s in raw_servers:
            if isinstance(s, Mapping) and isinstance(s.get("url"), str):
                servers.append(s["url"])
    return {
        "detected": True,
        "format": fmt,
        "spec_version": spec_ver,
        "title": str(info.get("title") or ""),
        "version": str(info.get("version") or ""),
        "paths_count": len(paths_map),
        "paths": sorted(str(p) for p in paths_map.keys()),
        "servers": servers,
    }


__all__ = [
    "STRICT_CSP_META",
    "VIEWPORT_PRESETS",
    "WEB_REGRESSION_CORPUS",
    "analyze_http_cache_headers",
    "build_api_request",
    "build_element_picker_js",
    "build_har_archive",
    "build_read_it_later_request",
    "classify_tls_authority",
    "detect_openapi_spec",
    "export_opml",
    "export_zensical_mkdocs_site",
    "extract_webmcp_actions",
    "fetch_gemini",
    "fetch_gopher",
    "format_api_response",
    "import_opml",
    "inspect_http_and_tls_security",
    "parse_activitypub_feed",
    "parse_gemtext",
    "parse_gophermap",
    "parse_llms_txt",
    "parse_opds_catalog",
    "parse_opensearch_xml",
    "parse_robots_txt",
    "parse_security_txt",
    "parse_sitemap_xml",
    "parse_well_known_payload",
    "render_activitypub_html",
    "render_gemtext_html",
    "render_gophermap_html",
    "resolve_local_ipfs_url",
    "sign_recipe_bundle",
    "validate_webmcp_action",
    "verify_recipe_bundle",
]
