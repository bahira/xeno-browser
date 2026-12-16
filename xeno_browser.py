#!/usr/bin/env python3
"""
XENO-Browser — Fast Minimal Web Browser Powered by XL (xeno-lang) & XVM Arena.

Features:
- Real HTTP/HTTPS fetcher + clean semantic HTML5 parser (strips scripts/styles/trackers)
- XL AABB Viewport Layout & Culling (`kernels/layout_cull.xl` / C99 runtime)
- XVM 2 MiB Sliding-Window Compressed Page Arena (`xvm_arena.py`, SHA-256 bit-exact)
- Sleek Obsidian & Warm Brass multi-tab browser shell at http://127.0.0.1:8780
  with clickable links, Back/Forward, Bookmarks, Reader Mode, XL Layout Inspector,
  and XVM Arena Inspector.

Usage:
    python xeno_browser.py --port 8780 --open
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import signal
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from html.parser import HTMLParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from xvm_arena import XVMPageArena, xl_layout_and_cull

DEFAULT_PORT = 8780
DEFAULT_HOST = "127.0.0.1"
USER_AGENT = "XENO-Browser/1.0 (+https://github.com/bahira/xeno-browser; XL+XVM)"


# ---------------------------------------------------------------------------
# Semantic HTML5 Parser -> XL-ready DOM Blocks
# ---------------------------------------------------------------------------
class XenoHTMLParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe"}
    BLOCK_TAGS = {"h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote", "tr", "dt", "dd"}

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title = ""
        self._in_title = False
        self._skip_depth = 0
        self._cur_tag: Optional[str] = None
        self._cur_text: List[str] = []
        self._cur_links: List[Dict[str, str]] = []
        self._active_href: Optional[str] = None
        self._active_link_text: List[str] = []
        self.blocks: List[Dict[str, Any]] = []
        self.all_links: List[Dict[str, str]] = []

    def _flush(self) -> None:
        if not self._cur_tag:
            return
        raw_txt = "".join(self._cur_text)
        txt = raw_txt if self._cur_tag == "pre" else re.sub(r"\s+", " ", raw_txt).strip()
        if txt:
            est_lines = max(1, (len(txt) // 78) + (txt.count("\n") if self._cur_tag == "pre" else 0) + 1)
            line_h = {"h1": 40.0, "h2": 32.0, "h3": 26.0, "h4": 22.0, "pre": 19.0}.get(self._cur_tag, 22.0)
            height = min(640.0, est_lines * line_h + 12.0)
            margin = 18.0 if self._cur_tag in ("h1", "h2", "pre") else 10.0
            self.blocks.append({
                "tag": self._cur_tag,
                "text": txt[:4000],
                "links": self._cur_links[:24],
                "height": round(height, 1),
                "margin": margin,
            })
        self._cur_tag = None
        self._cur_text = []
        self._cur_links = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = True
            return
        attr_map = dict(attrs)
        if t == "a":
            href = (attr_map.get("href") or "").strip()
            if href and not href.startswith(("javascript:", "mailto:", "#")):
                self._active_href = urllib.parse.urljoin(self.base_url, href)
                self._active_link_text = []
        elif t == "img":
            src = (attr_map.get("src") or "").strip()
            alt = (attr_map.get("alt") or "").strip()
            if src:
                full = urllib.parse.urljoin(self.base_url, src)
                self._flush()
                self.blocks.append({
                    "tag": "img",
                    "text": alt or full,
                    "src": full,
                    "links": [],
                    "height": 180.0,
                    "margin": 14.0,
                })
        elif t == "hr":
            self._flush()
            self.blocks.append({"tag": "hr", "text": "", "links": [], "height": 8.0, "margin": 14.0})
        elif t in self.BLOCK_TAGS:
            self._flush()
            self._cur_tag = t
            self._cur_text = []
            self._cur_links = []
        elif t == "br" and self._cur_tag:
            self._cur_text.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = False
            return
        if t == "a" and self._active_href:
            label = re.sub(r"\s+", " ", "".join(self._active_link_text)).strip()
            if label:
                entry = {"text": label[:120], "href": self._active_href}
                self.all_links.append(entry)
                if self._cur_tag:
                    self._cur_links.append(entry)
                else:
                    self.blocks.append({
                        "tag": "link",
                        "text": label[:160],
                        "links": [entry],
                        "height": 28.0,
                        "margin": 6.0,
                    })
            self._active_href = None
            self._active_link_text = []
        elif t in self.BLOCK_TAGS and self._cur_tag == t:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title += data
            return
        if self._active_href is not None:
            self._active_link_text.append(data)
        if self._cur_tag:
            self._cur_text.append(data)


def parse_html_document(raw_html: str, url: str) -> Dict[str, Any]:
    parser = XenoHTMLParser(url)
    parser.feed(raw_html)
    parser._flush()
    blocks = parser.blocks[:2048]
    title = re.sub(r"\s+", " ", parser.title).strip() or url
    return {
        "url": url,
        "title": title[:160],
        "blocks": blocks,
        "link_count": len(parser.all_links),
        "raw_html_bytes": len(raw_html.encode("utf-8", errors="ignore")),
    }


def normalize_input_url(raw: str) -> str:
    s = raw.strip()
    if not s:
        return "https://github.com/bahira/xeno"
    if re.match(r"^https?://", s, re.IGNORECASE):
        return s
    if " " not in s and ("." in s or s.startswith("localhost") or s.startswith("127.0.0.1")):
        scheme = "http://" if (s.startswith("localhost") or s.startswith("127.0.0.1")) else "https://"
        return scheme + s
    # Search query -> DuckDuckGo HTML (clean, no-JS)
    return "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(s)


def fetch_and_parse(url: str, timeout: float = 12.0) -> Dict[str, Any]:
    t0 = time.perf_counter()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.8",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        final_url = resp.geturl()
        ctype = resp.headers.get("Content-Type", "text/html")
        raw_bytes = resp.read(3 * 1024 * 1024)  # 3 MiB safety cap
        charset = resp.headers.get_content_charset() or "utf-8"
        text = raw_bytes.decode(charset, errors="replace")

    fetch_ms = round((time.perf_counter() - t0) * 1e3, 1)
    if "json" in ctype.lower() or "text/plain" in ctype.lower():
        doc = {
            "url": final_url,
            "title": final_url,
            "blocks": [{"tag": "pre", "text": text[:24000], "links": [], "height": 420.0, "margin": 12.0}],
            "link_count": 0,
            "raw_html_bytes": len(raw_bytes),
        }
    else:
        doc = parse_html_document(text, final_url)
    doc["fetch_ms"] = fetch_ms
    doc["content_type"] = ctype
    return doc


# ---------------------------------------------------------------------------
# Browser Engine State (XVM Arena + XL Layout Culling)
# ---------------------------------------------------------------------------
class XenoBrowserEngine:
    def __init__(self, xvm_budget_bytes: int = 2 * 1024 * 1024) -> None:
        self.arena = XVMPageArena(budget_bytes=xvm_budget_bytes)

    def navigate(
        self,
        raw_url: str,
        scroll_y: float = 0.0,
        view_h: float = 820.0,
        bypass_cache: bool = False,
    ) -> Dict[str, Any]:
        url = normalize_input_url(raw_url)
        from_xvm = False
        doc = None if bypass_cache else self.arena.get(url)
        if doc is not None:
            from_xvm = True
            pack_meta = None
        else:
            doc = fetch_and_parse(url)
            pack_meta = self.arena.put(doc["url"], doc)
            if doc["url"] != url:
                self.arena.put(url, doc)

        blocks = doc.get("blocks", [])
        heights = [float(b.get("height", 24.0)) for b in blocks]
        margins = [float(b.get("margin", 10.0)) for b in blocks]
        t_xl0 = time.perf_counter()
        y_top, y_bot, vis, n_vis, xl_backend = xl_layout_and_cull(heights, margins, scroll_y, view_h)
        xl_us = round((time.perf_counter() - t_xl0) * 1e6, 1)

        enriched = []
        for i, b in enumerate(blocks):
            enriched.append({
                **b,
                "idx": i,
                "y_top": round(y_top[i], 1),
                "y_bot": round(y_bot[i], 1),
                "visible": bool(vis[i]),
            })
        n_total = len(blocks)
        culled_pct = round(100.0 * (1.0 - (n_vis / max(1, n_total))), 1) if n_total else 0.0

        return {
            "url": doc["url"],
            "title": doc["title"],
            "from_xvm": from_xvm,
            "fetch_ms": 0.0 if from_xvm else doc.get("fetch_ms", 0.0),
            "raw_html_bytes": doc.get("raw_html_bytes", 0),
            "link_count": doc.get("link_count", 0),
            "pack_meta": pack_meta,
            "xl": {
                "backend": xl_backend,
                "us": xl_us,
                "total_blocks": n_total,
                "visible_blocks": n_vis,
                "culled_pct": culled_pct,
                "scroll_y": scroll_y,
                "view_h": view_h,
            },
            "blocks": enriched,
            "xvm": self.arena.stats(),
        }


# ---------------------------------------------------------------------------
# Obsidian & Brass Browser Shell UI
# ---------------------------------------------------------------------------
BROWSER_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>XENO-Browser // XL + XVM Minimal Browser</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700&family=Syne:wght@700;800&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #06070a;
    --panel: #0c0e13;
    --panel2: #12151e;
    --text: #f3efe6;
    --muted: #8b93a7;
    --brass: #e0b05c;
    --brass-hi: #f2c97d;
    --cyan: #38bdf8;
    --emerald: #10b981;
    --rose: #f43f5e;
    --border: rgba(224, 176, 92, 0.22);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background-color: var(--bg);
    background-image:
      linear-gradient(rgba(224,176,92,0.03) 1px, transparent 1px),
      linear-gradient(90deg, rgba(224,176,92,0.03) 1px, transparent 1px);
    background-size: 32px 32px;
    color: var(--text);
    font-family: "JetBrains Mono", monospace;
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .chrome {
    background: linear-gradient(180deg, #11141c, #0a0c10);
    border-bottom: 1px solid var(--border);
    padding: 8px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .tabs-row {
    display: flex;
    align-items: center;
    gap: 6px;
    overflow-x: auto;
  }
  .brand-chip {
    font-family: "Syne", sans-serif;
    font-weight: 800;
    font-size: 13px;
    color: var(--brass-hi);
    letter-spacing: 0.06em;
    padding: 4px 10px;
    border: 1px solid rgba(224,176,92,0.55);
    border-radius: 6px;
    background: #17140d;
    margin-right: 6px;
    white-space: nowrap;
  }
  .tab {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 5px 10px;
    border-radius: 6px;
    background: #0d1016;
    border: 1px solid rgba(255,255,255,0.08);
    color: var(--muted);
    font-size: 11px;
    cursor: pointer;
    max-width: 210px;
    white-space: nowrap;
  }
  .tab.active {
    background: #161a24;
    border-color: var(--brass);
    color: var(--text);
  }
  .tab-title { overflow: hidden; text-overflow: ellipsis; }
  .tab-x { color: var(--muted); font-weight: 700; padding: 0 3px; }
  .tab-x:hover { color: var(--rose); }
  .nav-row {
    display: flex;
    align-items: center;
    gap: 7px;
  }
  .nbtn {
    border: 1px solid rgba(255,255,255,0.12);
    border-bottom: 2px solid #000;
    background: linear-gradient(180deg, #1a1e28, #11141c);
    color: var(--text);
    font-family: inherit;
    font-size: 11px;
    font-weight: 600;
    padding: 6px 10px;
    border-radius: 6px;
    cursor: pointer;
    white-space: nowrap;
  }
  .nbtn:hover { border-color: var(--brass); color: var(--brass-hi); }
  .nbtn.active { border-color: var(--cyan); color: var(--cyan); }
  .url-input {
    flex: 1;
    background: #06070a;
    border: 1px solid rgba(224,176,92,0.32);
    border-radius: 6px;
    padding: 7px 12px;
    color: var(--text);
    font-family: inherit;
    font-size: 12px;
    outline: none;
  }
  .url-input:focus { border-color: var(--cyan); box-shadow: 0 0 0 2px rgba(56,189,248,0.18); }
  .bookmarks-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 11px;
  }
  .bm-list { display: flex; gap: 6px; flex-wrap: wrap; }
  .bm {
    padding: 3px 8px;
    border-radius: 4px;
    background: rgba(224,176,92,0.08);
    border: 1px solid rgba(224,176,92,0.22);
    color: var(--brass-hi);
    cursor: pointer;
    font-size: 10px;
  }
  .bm:hover { background: rgba(224,176,92,0.18); }
  .tel-strip {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 10px;
    color: var(--muted);
  }
  .tel-pill {
    padding: 2px 7px;
    border-radius: 4px;
    background: #090b10;
    border: 1px solid rgba(56,189,248,0.25);
    color: var(--cyan);
  }
  .tel-pill.brass { border-color: rgba(224,176,92,0.35); color: var(--brass-hi); }
  .tel-pill.green { border-color: rgba(16,185,129,0.38); color: #34d399; }

  .viewport {
    flex: 1;
    overflow-y: auto;
    padding: 24px 18px 64px;
  }
  .page-sheet {
    max-width: 920px;
    margin: 0 auto;
    background: linear-gradient(180deg, #0e1118, #0a0c10);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 26px 32px;
    box-shadow: 0 18px 50px rgba(0,0,0,0.55);
  }
  .page-h1 { font-family: "Syne", sans-serif; font-size: 26px; color: var(--brass-hi); margin: 0 0 14px; }
  .page-h2 { font-family: "Syne", sans-serif; font-size: 19px; color: var(--text); margin: 22px 0 10px; border-bottom: 1px solid rgba(224,176,92,0.18); padding-bottom: 5px; }
  .page-h3, .page-h4 { font-family: "Syne", sans-serif; font-size: 15px; color: var(--cyan); margin: 16px 0 6px; }
  .page-p { font-size: 13px; line-height: 1.72; color: #ddd7cb; margin: 0 0 12px; }
  .page-li { font-size: 13px; line-height: 1.65; color: #ddd7cb; margin: 0 0 6px 18px; list-style: square; }
  .page-pre {
    background: #050609;
    border: 1px solid rgba(56,189,248,0.25);
    border-radius: 6px;
    padding: 12px 14px;
    overflow-x: auto;
    font-size: 12px;
    color: #93c5fd;
    margin: 12px 0;
    white-space: pre-wrap;
  }
  .page-quote {
    border-left: 3px solid var(--brass);
    padding: 6px 14px;
    margin: 12px 0;
    color: #cbd5e1;
    background: rgba(224,176,92,0.06);
  }
  .page-links-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin: 4px 0 10px;
  }
  .xlink {
    color: var(--cyan);
    text-decoration: none;
    border-bottom: 1px dashed rgba(56,189,248,0.45);
    cursor: pointer;
    font-size: 12px;
  }
  .xlink:hover { color: var(--brass-hi); border-bottom-color: var(--brass-hi); }
  .page-img { max-width: 100%; max-height: 360px; border-radius: 6px; border: 1px solid var(--border); margin: 10px 0; }
  .inspector-table { width: 100%; border-collapse: collapse; font-size: 11px; }
  .inspector-table th, .inspector-table td {
    text-align: left;
    padding: 6px 8px;
    border-bottom: 1px solid rgba(255,255,255,0.07);
  }
  .inspector-table th { color: var(--brass-hi); }
  .vis-on { color: #34d399; font-weight: 700; }
  .vis-off { color: #64748b; }
</style>
</head>
<body>
  <header class="chrome">
    <div class="tabs-row" id="tabsRow">
      <span class="brand-chip">XENO-BROWSER // XL+XVM</span>
      <button class="nbtn" id="newTabBtn" title="New Tab">+ Tab</button>
    </div>
    <div class="nav-row">
      <button class="nbtn" id="backBtn">◀</button>
      <button class="nbtn" id="fwdBtn">▶</button>
      <button class="nbtn" id="reloadBtn">↻</button>
      <input class="url-input" id="urlInput" placeholder="Enter URL or search query (e.g. https://github.com/bahira/xeno)" />
      <button class="nbtn" id="goBtn">GO</button>
      <button class="nbtn active" id="modeReader">Reader</button>
      <button class="nbtn" id="modeXl">XL Layout</button>
      <button class="nbtn" id="modeXvm">XVM Arena</button>
    </div>
    <div class="bookmarks-row">
      <div class="bm-list">
        <span class="bm" data-url="https://github.com/bahira/xeno">XENO Core</span>
        <span class="bm" data-url="https://github.com/bahira/xeno-browser">xeno-browser</span>
        <span class="bm" data-url="https://news.ycombinator.com">Hacker News</span>
        <span class="bm" data-url="https://en.wikipedia.org/wiki/Bfloat16_floating-point_format">Wikipedia BF16</span>
        <span class="bm" data-url="http://127.0.0.1:8765/api/health">Observatory :8765</span>
      </div>
      <div class="tel-strip">
        <span class="tel-pill brass" id="telXl">XL: idle</span>
        <span class="tel-pill" id="telXvm">XVM: 0 / 2048 KB</span>
        <span class="tel-pill green" id="telCache">SHA-256 EXACT</span>
      </div>
    </div>
  </header>

  <main class="viewport" id="viewport">
    <div class="page-sheet" id="pageSheet">
      <h1 class="page-h1">XENO-Browser Ready</h1>
      <p class="page-p">Powered by <b>XL (xeno-lang)</b> AABB viewport culling and an <b>XVM 2 MiB</b> compressed sliding-window page arena. Click any bookmark above or enter a URL / search query.</p>
    </div>
  </main>

<script>
(() => {
  let tabs = [{ id: 1, title: "XENO Core", url: "https://github.com/bahira/xeno", history: [], hIdx: -1, data: null }];
  let activeId = 1;
  let nextId = 2;
  let viewMode = "reader";

  const tabsRow = document.getElementById("tabsRow");
  const newTabBtn = document.getElementById("newTabBtn");
  const urlInput = document.getElementById("urlInput");
  const pageSheet = document.getElementById("pageSheet");
  const viewport = document.getElementById("viewport");
  const telXl = document.getElementById("telXl");
  const telXvm = document.getElementById("telXvm");
  const telCache = document.getElementById("telCache");

  function curTab() { return tabs.find((t) => t.id === activeId) || tabs[0]; }

  function renderTabs() {
    tabsRow.querySelectorAll(".tab").forEach((el) => el.remove());
    for (const t of tabs) {
      const el = document.createElement("div");
      el.className = "tab" + (t.id === activeId ? " active" : "");
      el.innerHTML = `<span class="tab-title">${esc(t.title || t.url)}</span>${tabs.length > 1 ? '<span class="tab-x">×</span>' : ''}`;
      el.addEventListener("click", (e) => {
        if (e.target.classList.contains("tab-x")) {
          tabs = tabs.filter((x) => x.id !== t.id);
          if (activeId === t.id) activeId = tabs[0].id;
          renderTabs(); renderPage();
          return;
        }
        activeId = t.id;
        urlInput.value = t.url || "";
        renderTabs(); renderPage();
      });
      tabsRow.insertBefore(el, newTabBtn);
    }
  }

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function navigate(rawUrl, pushHist = true, bypass = false) {
    const t = curTab();
    urlInput.value = rawUrl;
    pageSheet.innerHTML = `<h1 class="page-h1">Loading via XVM...</h1><p class="page-p">${esc(rawUrl)}</p>`;
    try {
      const r = await fetch("/api/navigate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: rawUrl,
          scroll_y: viewport.scrollTop || 0,
          view_h: viewport.clientHeight || 820,
          bypass_cache: bypass,
        }),
      });
      const d = await r.json();
      if (!r.ok || d.error) {
        pageSheet.innerHTML = `<h1 class="page-h1">Navigation Error</h1><pre class="page-pre">${esc(d.error || r.statusText)}</pre>`;
        return;
      }
      t.url = d.url;
      t.title = d.title || d.url;
      t.data = d;
      if (pushHist) {
        t.history = t.history.slice(0, t.hIdx + 1);
        t.history.push(d.url);
        t.hIdx = t.history.length - 1;
      }
      urlInput.value = d.url;
      updateTelemetry(d);
      renderTabs();
      renderPage();
      viewport.scrollTop = 0;
    } catch (err) {
      pageSheet.innerHTML = `<h1 class="page-h1">Fetch Failed</h1><pre class="page-pre">${esc(err)}</pre>`;
    }
  }

  function updateTelemetry(d) {
    if (!d) return;
    const xl = d.xl || {};
    const xvm = d.xvm || {};
    telXl.textContent = `XL(${xl.backend}): ${xl.visible_blocks}/${xl.total_blocks} vis (${xl.culled_pct}% culled) · ${xl.us}µs`;
    telXvm.textContent = `XVM: ${Math.round((xvm.resident_bytes||0)/1024)} / ${Math.round((xvm.budget_bytes||0)/1024)} KB (${xvm.compression_pct||0}% comp · ${xvm.evictions||0} evict)`;
    telCache.textContent = d.from_xvm ? "XVM HIT · 0ms · SHA-256" : `NET ${d.fetch_ms}ms · STORED XVM`;
  }

  function renderPage() {
    const t = curTab();
    const d = t && t.data;
    if (!d) return;
    updateTelemetry(d);

    if (viewMode === "xl") {
      const rows = (d.blocks || []).slice(0, 180).map((b) =>
        `<tr><td>#${b.idx}</td><td>${esc(b.tag)}</td><td>${b.y_top}..${b.y_bot}</td><td class="${b.visible ? 'vis-on' : 'vis-off'}">${b.visible ? 'VISIBLE' : 'CULLED'}</td><td>${esc((b.text||'').slice(0, 72))}</td></tr>`
      ).join("");
      pageSheet.innerHTML = `<h1 class="page-h1">XL AABB Viewport Layout Inspector</h1>
        <p class="page-p">Kernel: <b>${esc(d.xl.backend)}</b> · ${d.xl.visible_blocks}/${d.xl.total_blocks} blocks visible (${d.xl.culled_pct}% culled) in ${d.xl.us} µs.</p>
        <table class="inspector-table"><thead><tr><th>Idx</th><th>Tag</th><th>AABB Y</th><th>Status</th><th>Preview</th></tr></thead><tbody>${rows}</tbody></table>`;
      return;
    }

    if (viewMode === "xvm") {
      const xvm = d.xvm || {};
      const rows = (xvm.pages || []).map((p) =>
        `<tr><td>${esc(p.url.slice(0, 62))}</td><td>${Math.round(p.raw_bytes/1024)} KB</td><td>${Math.round(p.compressed_bytes/1024)} KB (${p.ratio_pct}%)</td><td class="${p.resident ? 'vis-on' : 'vis-off'}">${p.resident ? 'RESIDENT' : 'COMPRESSED'}</td><td>${p.hits}</td><td>${esc(p.sha256)}</td></tr>`
      ).join("");
      pageSheet.innerHTML = `<h1 class="page-h1">XVM 2 MiB Sliding-Window Page Arena</h1>
        <p class="page-p">Resident: <b>${Math.round((xvm.resident_bytes||0)/1024)} KB</b> / ${Math.round((xvm.budget_bytes||0)/1024)} KB · Backing pages: <b>${xvm.backing_pages}</b> · Hits: ${xvm.hits} · Evictions: ${xvm.evictions} · SHA-256 verifies: ${xvm.sha256_verifications}.</p>
        <table class="inspector-table"><thead><tr><th>URL</th><th>Raw</th><th>Compressed</th><th>State</th><th>Hits</th><th>SHA-256</th></tr></thead><tbody>${rows}</tbody></table>`;
      return;
    }

    // Reader mode
    let htmlOut = `<div style="font-size:11px;color:var(--muted);margin-bottom:8px;">${esc(d.url)}</div>`;
    htmlOut += `<h1 class="page-h1">${esc(d.title)}</h1>`;
    for (const b of (d.blocks || [])) {
      const tag = b.tag;
      if (tag === "h1") htmlOut += `<h1 class="page-h1">${esc(b.text)}</h1>`;
      else if (tag === "h2") htmlOut += `<h2 class="page-h2">${esc(b.text)}</h2>`;
      else if (tag === "h3" || tag === "h4") htmlOut += `<h3 class="page-h3">${esc(b.text)}</h3>`;
      else if (tag === "pre") htmlOut += `<pre class="page-pre">${esc(b.text)}</pre>`;
      else if (tag === "blockquote") htmlOut += `<blockquote class="page-quote">${esc(b.text)}</blockquote>`;
      else if (tag === "hr") htmlOut += `<hr style="border:none;border-top:1px solid var(--border);margin:16px 0;">`;
      else if (tag === "img") htmlOut += `<div><img class="page-img" src="${esc(b.src)}" alt="${esc(b.text)}" loading="lazy"></div>`;
      else if (tag === "link" && b.links && b.links[0]) {
        htmlOut += `<div style="margin:4px 0;"><a class="xlink" data-href="${esc(b.links[0].href)}">↗ ${esc(b.text)}</a></div>`;
      } else if (tag === "li") {
        htmlOut += `<li class="page-li">${esc(b.text)}</li>`;
      } else {
        htmlOut += `<p class="page-p">${esc(b.text)}</p>`;
      }
      if (tag !== "link" && b.links && b.links.length > 0) {
        htmlOut += `<div class="page-links-bar">` + b.links.slice(0, 8).map((l) =>
          `<a class="xlink" data-href="${esc(l.href)}">↗ ${esc(l.text)}</a>`
        ).join("") + `</div>`;
      }
    }
    pageSheet.innerHTML = htmlOut;
    pageSheet.querySelectorAll("a.xlink").forEach((a) => {
      a.addEventListener("click", (e) => {
        e.preventDefault();
        navigate(a.getAttribute("data-href"), true, false);
      });
    });
  }

  function setMode(m) {
    viewMode = m;
    ["Reader", "Xl", "Xvm"].forEach((k) => {
      document.getElementById("mode" + k).classList.toggle("active", k.toLowerCase() === m);
    });
    renderPage();
  }

  document.getElementById("modeReader").onclick = () => setMode("reader");
  document.getElementById("modeXl").onclick = () => setMode("xl");
  document.getElementById("modeXvm").onclick = () => setMode("xvm");
  document.getElementById("goBtn").onclick = () => navigate(urlInput.value, true, false);
  document.getElementById("reloadBtn").onclick = () => navigate(curTab().url, false, true);
  document.getElementById("backBtn").onclick = () => {
    const t = curTab();
    if (t.hIdx > 0) { t.hIdx--; navigate(t.history[t.hIdx], false, false); }
  };
  document.getElementById("fwdBtn").onclick = () => {
    const t = curTab();
    if (t.hIdx + 1 < t.history.length) { t.hIdx++; navigate(t.history[t.hIdx], false, false); }
  };
  urlInput.addEventListener("keydown", (e) => { if (e.key === "Enter") navigate(urlInput.value, true, false); });
  newTabBtn.onclick = () => {
    const nt = { id: nextId++, title: "New Tab", url: "https://github.com/bahira/xeno", history: [], hIdx: -1, data: null };
    tabs.push(nt); activeId = nt.id; renderTabs(); navigate(nt.url, true, false);
  };
  document.querySelectorAll(".bm").forEach((b) => {
    b.addEventListener("click", () => navigate(b.getAttribute("data-url"), true, false));
  });

  renderTabs();
  navigate("https://github.com/bahira/xeno", true, false);
})();
</script>
</body>
</html>
"""


class BrowserHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _send(self, status: int, ctype: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        engine: XenoBrowserEngine = self.server.engine  # type: ignore[attr-defined]
        if path in ("/", "/index.html"):
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", BROWSER_HTML.encode("utf-8"))
        elif path == "/api/xvm":
            self._send(HTTPStatus.OK, "application/json", json.dumps(engine.arena.stats()).encode("utf-8"))
        elif path == "/api/health":
            self._send(HTTPStatus.OK, "application/json", json.dumps({"status": "ok"}).encode("utf-8"))
        else:
            self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not found"}')

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        engine: XenoBrowserEngine = self.server.engine  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(min(length, 65536)) if length > 0 else b"{}"
        if path == "/api/navigate":
            try:
                payload = json.loads(raw.decode("utf-8"))
                res = engine.navigate(
                    raw_url=str(payload.get("url", "")),
                    scroll_y=float(payload.get("scroll_y", 0.0)),
                    view_h=float(payload.get("view_h", 820.0)),
                    bypass_cache=bool(payload.get("bypass_cache", False)),
                )
                self._send(HTTPStatus.OK, "application/json", json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as exc:
                err = {"error": f"{type(exc).__name__}: {exc}"}
                self._send(HTTPStatus.BAD_GATEWAY, "application/json", json.dumps(err).encode("utf-8"))
        else:
            self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not found"}')


class BrowserServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, addr: Tuple[str, int], engine: XenoBrowserEngine) -> None:
        self.engine = engine
        super().__init__(addr, BrowserHandler)


def main() -> int:
    ap = argparse.ArgumentParser(description="XENO-Browser (XL + XVM Minimal Browser)")
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--xvm-budget-kb", type=int, default=2048, help="XVM live RAM window in KiB (default: 2048)")
    ap.add_argument("--open", dest="open_browser", action="store_true")
    args = ap.parse_args()

    engine = XenoBrowserEngine(xvm_budget_bytes=args.xvm_budget_kb * 1024)
    srv = BrowserServer((args.host, args.port), engine)
    url = f"http://{args.host}:{srv.server_address[1]}/"
    print(f"[xeno-browser] Serving on {url} | XVM window = {args.xvm_budget_kb} KiB", flush=True)
    if args.open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()

    def _stop(_sig: int, _frm: Any) -> None:
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop)
    try:
        srv.serve_forever(poll_interval=0.25)
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
