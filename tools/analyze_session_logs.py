#!/usr/bin/env python3
"""
XENO-Browser Session Log Analyzer & Annotated Diagnostics Board Generator.

Reads JSONL session recordings from logs/sessions/, computes live metrics
and anomaly counts, and renders two high-resolution Obsidian & Warm Brass PNGs:
  1. session_diagnostics_board.png (session timeline, latency bars, bloat cut, optional screenshot)
  2. bug_cards_annotated.png (historical v2.1 Session 20261216_163354 bug triage archive)
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from typing import Any, Dict, List

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("ERROR: Pillow is required for analyze_session_logs.py (pip install pillow).", file=sys.stderr)
    raise SystemExit(1)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _detect_version() -> str:
    try:
        sys.path.insert(0, ROOT)
        import xeno_updater
        return str(getattr(xeno_updater, "CURRENT_VERSION", "dev"))
    except Exception:
        return "dev"


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        # Windows
        r"C:\Windows\Fonts\consolab.ttf" if bold else r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        # Linux
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        # macOS
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for p in candidates:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _num(event: Dict[str, Any], key: str, default: float = 0.0) -> float:
    val = event.get(key)
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _opt_finite_num(event: Dict[str, Any], key: str) -> float | None:
    val = event.get(key)
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _int_val(event: Dict[str, Any], key: str, default: int = 0) -> int:
    val = event.get(key)
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


def load_session(log_path: str | None = None) -> tuple[str, List[Dict[str, Any]]]:
    if log_path:
        target = log_path
        if not os.path.isfile(target):
            raise FileNotFoundError(f"Session log not found: {target}")
    else:
        files = sorted(glob.glob(os.path.join(ROOT, "logs", "sessions", "session_*.jsonl")))
        if not files:
            raise FileNotFoundError("No session JSONL files found in logs/sessions/")
        target = files[-1]
    events: List[Dict[str, Any]] = []
    with open(target, "r", encoding="utf-8") as fh:
        for ln_no, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    events.append(obj)
                else:
                    print(f"WARN: skipping non-object JSON at {target}:{ln_no}", file=sys.stderr)
            except json.JSONDecodeError as exc:
                print(f"WARN: skipping corrupt JSONL at {target}:{ln_no}: {exc}", file=sys.stderr)
    return target, events


def draw_rounded(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    r: int,
    fill: Any,
    outline: Any = None,
    width: int = 1,
) -> None:
    draw.rounded_rectangle(xy, radius=r, fill=fill, outline=outline, width=width)


def _compute_summary(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(events)
    formats = sorted({str(e.get("format") or "unknown") for e in events})
    bloat_vals = [v for e in events if (v := _opt_finite_num(e, "bloat_stripped_pct")) is not None]
    lat_vals = [v for e in events if (v := _opt_finite_num(e, "fetch_ms")) is not None]
    total_blocked = sum(_int_val(e, "blocked_count") for e in events)
    total_anoms = sum(len(a) for e in events if isinstance((a := e.get("anomalies")), list))
    live_flagged = sum(1 for e in events if bool(e.get("requires_live_webview")))
    return {
        "total": total,
        "formats": formats,
        "avg_bloat": (sum(bloat_vals) / len(bloat_vals)) if bloat_vals else 0.0,
        "max_bloat": max(bloat_vals) if bloat_vals else 0.0,
        "avg_ms": (sum(lat_vals) / len(lat_vals)) if lat_vals else 0.0,
        "total_blocked": total_blocked,
        "total_anoms": total_anoms,
        "live_flagged": live_flagged,
    }


def render_session_board(
    log_path: str,
    events: List[Dict[str, Any]],
    screenshot_path: str | None,
    out_path: str,
    version: str,
) -> None:
    W, H = 1600, 1020
    bg = (6, 7, 10)
    panel = (13, 16, 23)
    brass = (224, 176, 92)
    brass_hi = (242, 201, 125)
    cyan = (56, 189, 248)
    emerald = (52, 211, 153)
    rose = (251, 113, 133)
    text_c = (243, 239, 230)
    muted = (139, 147, 167)
    border = (62, 52, 34)

    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)

    for x in range(0, W, 40):
        d.line([(x, 0), (x, H)], fill=(14, 16, 22), width=1)
    for y in range(0, H, 40):
        d.line([(0, y), (W, y)], fill=(14, 16, 22), width=1)

    f_title = load_font(30, bold=True)
    f_h2 = load_font(19, bold=True)
    f_body = load_font(15, bold=False)
    f_bold = load_font(15, bold=True)
    f_small = load_font(13, bold=False)

    summary = _compute_summary(events)

    draw_rounded(d, (28, 24, W - 28, 116), 12, panel, outline=brass, width=2)
    d.text((52, 40), f"XENO-BROWSER {version.upper()} // LIVE SESSION RECORDING", fill=brass_hi, font=f_title)
    d.text(
        (52, 82),
        (
            f"Log: {os.path.basename(log_path)}   |   Events: {summary['total']}   |   "
            f"Formats: {len(summary['formats'])}   |   Anomalies: {summary['total_anoms']}"
        ),
        fill=cyan,
        font=f_body,
    )

    draw_rounded(d, (28, 136, 980, H - 28), 12, panel, outline=border, width=2)
    d.text(
        (50, 154),
        f"RECORDED SESSION TIMELINE ({len(summary['formats'])} FORMAT(S))",
        fill=brass_hi,
        font=f_h2,
    )

    y = 198
    if not events:
        d.text((62, y + 20), "No valid session events found in log file.", fill=muted, font=f_body)
    else:
        max_ms = max([_num(e, "fetch_ms", 1.0) for e in events] + [100.0])
        for i, e in enumerate(events[:8], 1):
            raw_anoms = e.get("anomalies")
            anoms = (
                [str(a.get("code", "")) for a in raw_anoms if isinstance(a, dict)]
                if isinstance(raw_anoms, list)
                else []
            )
            row_outline = rose if anoms else (32, 74, 58)
            draw_rounded(d, (46, y, 962, y + 88), 8, (9, 11, 16), outline=row_outline, width=1)

            dom = str(e.get("domain") or e.get("url") or "unknown")
            fmt = str(e.get("format") or "unknown")
            ms = _num(e, "fetch_ms")
            bloat = _num(e, "bloat_stripped_pct")
            blk = _int_val(e, "blocked_count")
            raw_kb = round(_int_val(e, "raw_html_bytes") / 1024, 1)

            d.text((62, y + 8), f"{i}. {dom[:42]}", fill=text_c, font=f_bold)
            pill_c = cyan if fmt in ("html_ssr", "json_api") else (emerald if "media" in fmt else rose)
            draw_rounded(d, (470, y + 7, 635, y + 31), 5, (18, 22, 32), outline=pill_c, width=1)
            d.text((480, y + 12), fmt[:18], fill=pill_c, font=f_small)

            d.text((650, y + 10), f"{ms:.1f} ms  |  {raw_kb} KB  |  -{bloat:.1f}% bloat ({blk} blk)", fill=muted, font=f_small)

            bar_w = int(340 * min(1.0, max(0.0, ms / max_ms)))
            draw_rounded(d, (62, y + 38, 402, y + 52), 4, (20, 24, 34))
            draw_rounded(d, (62, y + 38, 62 + max(8, bar_w), y + 52), 4, brass if ms > 1000 else cyan)

            if anoms:
                d.text((420, y + 38), "ANOMALIES: " + ", ".join(anoms)[:54], fill=rose, font=f_small)
            else:
                d.text((420, y + 38), "STATUS: CLEAN PASS (0 anomalies)", fill=emerald, font=f_small)

            d.text((62, y + 60), f"URL: {str(e.get('url') or '')[:86]}", fill=(100, 110, 130), font=f_small)
            y += 98

    draw_rounded(d, (1000, 136, W - 28, H - 28), 12, panel, outline=border, width=2)
    d.text((1022, 154), "LIVE CAPTURE (#modeLogs TELEMETRY)", fill=brass_hi, font=f_h2)

    if screenshot_path and os.path.isfile(screenshot_path):
        with Image.open(screenshot_path) as raw_shot:
            shot = raw_shot.convert("RGB")
        target_w = W - 1052
        target_h = int(shot.height * (target_w / max(1, shot.width)))
        if target_h > 440:
            target_h = 440
            target_w = int(shot.width * (target_h / max(1, shot.height)))
        shot_resized = shot.resize((max(1, target_w), max(1, target_h)), Image.Resampling.LANCZOS)
        sx = 1022 + ((W - 1052) - shot_resized.width) // 2
        im.paste(shot_resized, (sx, 194))
        d.rectangle((sx - 1, 193, sx + shot_resized.width + 1, 194 + shot_resized.height + 1), outline=brass, width=2)
        sy = 194 + shot_resized.height + 24
    else:
        sy = 210

    draw_rounded(d, (1022, sy, W - 50, H - 50), 10, (9, 11, 16), outline=cyan, width=1)
    d.text((1040, sy + 16), "COMPUTED SESSION SUMMARY", fill=cyan, font=f_bold)
    bullets = [
        f"• Events analyzed: {summary['total']} ({len(summary['formats'])} format(s))",
        f"• Formats: {', '.join(summary['formats'])[:42] or 'none'}",
        f"• Avg / Max bloat stripped: {summary['avg_bloat']:.1f}% / {summary['max_bloat']:.1f}%",
        f"• Average fetch latency: {summary['avg_ms']:.1f} ms",
        f"• Total blocked items: {summary['total_blocked']}",
        f"• Pages flagging Live WebView2: {summary['live_flagged']}",
        f"• Total anomalies recorded: {summary['total_anoms']}",
        f"• Version: {version}",
    ]
    by = sy + 48
    for line in bullets:
        d.text((1040, by), line, fill=text_c, font=f_small)
        by += 26

    im.save(out_path, "PNG")


def render_bug_board(out_path: str) -> None:
    """Render the historical v2.1 session 20261216_163354 bug triage board."""
    W, H = 1600, 960
    bg = (6, 7, 10)
    panel = (13, 16, 23)
    brass_hi = (242, 201, 125)
    cyan = (56, 189, 248)
    emerald = (52, 211, 153)
    rose = (251, 113, 133)
    amber = (251, 191, 36)
    text_c = (243, 239, 230)

    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    for x in range(0, W, 40):
        d.line([(x, 0), (x, H)], fill=(14, 16, 22), width=1)
    for y in range(0, H, 40):
        d.line([(0, y), (W, y)], fill=(14, 16, 22), width=1)

    f_title = load_font(30, bold=True)
    f_h2 = load_font(18, bold=True)
    f_body = load_font(15, bold=False)
    f_bold = load_font(15, bold=True)
    f_small = load_font(13, bold=False)

    draw_rounded(d, (28, 24, W - 28, 114), 12, panel, outline=rose, width=2)
    d.text((52, 38), "HISTORICAL ARCHIVE // v2.1 BUG & COMPATIBILITY TRIAGE", fill=brass_hi, font=f_title)
    d.text(
        (52, 80),
        "Session 20261216_163354: 6 issues triaged   |   5 resolved in v2.1   |   1 handled via Native WebView2",
        fill=cyan,
        font=f_body,
    )

    bugs = [
        (
            "BUG-01", "HIGH", "FIXED v2.1",
            "Empty Reader Extraction on HTML Forms (httpbin.org/forms/post)",
            "Cause: <form> in SKIP_TAGS stripped 100% of interactive inputs (EMPTY_EXTRACTION) without triggering the Live Mode prompt.",
            "Fix: session_recorder.py now flags blocks_total==0 as requires_live_webview=True -> 1-click Live WebView2 / iframe fallback.",
        ),
        (
            "BUG-02", "MEDIUM", "FIXED v2.1",
            "False-Positive Auth Banner on Public GitHub & JSON API",
            "Cause: Any X-Frame-Options header set requires_live_webview=True even when Reader mode rendered public HTML/JSON cleanly.",
            "Fix: Decoupled iframe_blocked from requires_live_webview so banner only triggers on real OAuth/SPA/empty pages.",
        ),
        (
            "BUG-03", "MEDIUM", "FIXED v2.1",
            "Minified Single-Line JSON Blob on APIs (api.github.com)",
            "Cause: Raw JSON responses rendered directly in <pre> without indentation (5,558-char unbroken wall of text).",
            "Fix: fetch_and_parse() now pretty-prints JSON with json.dumps(..., indent=2) before rendering in <pre class='page-pre'>.",
        ),
        (
            "BUG-04", "MEDIUM", "FIXED v2.1",
            "Table Cell Concatenation (GitHub File Tree & Wikipedia BF16)",
            "Cause: Adjacent <td>/<th> elements inside <tr> flushed with zero separator ('NameNameLast commit', '15141090').",
            "Fix: XenoHTMLParser now injects clean '  |  ' column delimiters between <td>/<th> cells inside <tr> rows.",
        ),
        (
            "BUG-05", "LOW", "FIXED v2.1",
            "Long OAuth URL Overflow in Auth Notice Card (accounts.google.com)",
            "Cause: <code> inside .page-quote lacked overflow-wrap, pushing Google's long signin URL past the right border.",
            "Fix: Added overflow-wrap: anywhere + word-break: break-all to .page-quote and .page-quote code.",
        ),
        (
            "BUG-06", "ARCH", "NATIVE WEBVIEW2",
            "Google Accounts / Gmail / Passkeys Blocked in Reader & <iframe>",
            "Cause: accounts.google.com enforces X-Frame-Options: DENY, CSP, JS challenges, and secure cookies/passkeys.",
            "Solution: Persistent WebView2 profile (%LOCALAPPDATA%\\XENO-Browser\\WebView2Profile) + 1-click Native Live Window.",
        ),
    ]

    cols = 2
    card_w = (W - 28 * 2 - 24) // cols
    card_h = 248
    for idx, (bid, sev, status, title, cause, fix) in enumerate(bugs):
        c = idx % cols
        r = idx // cols
        x0 = 28 + c * (card_w + 24)
        y0 = 136 + r * (card_h + 20)
        x1 = x0 + card_w
        y1 = y0 + card_h

        sev_c = rose if sev == "HIGH" else (amber if sev == "MEDIUM" else cyan)
        st_c = emerald if "FIXED" in status else brass_hi
        draw_rounded(d, (x0, y0, x1, y1), 12, panel, outline=sev_c, width=2)

        draw_rounded(d, (x0 + 18, y0 + 16, x0 + 110, y0 + 42), 5, (28, 16, 20), outline=sev_c, width=1)
        d.text((x0 + 30, y0 + 21), bid, fill=sev_c, font=f_bold)

        draw_rounded(d, (x0 + 122, y0 + 16, x0 + 214, y0 + 42), 5, (20, 22, 30), outline=sev_c, width=1)
        d.text((x0 + 134, y0 + 21), sev, fill=sev_c, font=f_small)

        draw_rounded(d, (x1 - 175, y0 + 16, x1 - 18, y0 + 42), 5, (14, 34, 28), outline=st_c, width=1)
        d.text((x1 - 160, y0 + 21), status, fill=st_c, font=f_small)

        d.text((x0 + 18, y0 + 58), title[:66], fill=brass_hi, font=f_h2)

        def draw_wrapped(label: str, body: str, yy: int, lbl_color: Any) -> int:
            d.text((x0 + 18, yy), label, fill=lbl_color, font=f_bold)
            words = body.split()
            line = ""
            cy = yy + 22
            for w in words:
                if len(line) + len(w) + 1 > 82:
                    d.text((x0 + 18, cy), line, fill=text_c, font=f_small)
                    cy += 20
                    line = w
                else:
                    line = (line + " " + w).strip()
            if line:
                d.text((x0 + 18, cy), line, fill=text_c, font=f_small)
                cy += 20
            return cy

        ny = draw_wrapped("ROOT CAUSE:", cause, y0 + 94, rose)
        draw_wrapped("RESOLUTION:", fix, ny + 8, emerald)

    im.save(out_path, "PNG")


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze XENO-Browser session JSONL logs and render diagnostics PNGs.")
    parser.add_argument("--log", default=None, help="Explicit path to a session_*.jsonl file (default: latest)")
    parser.add_argument("--screenshot", default=None, help="Optional live screenshot PNG to embed")
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "benchmarks"), help="Output directory for generated PNGs")
    parser.add_argument("--version", default=_detect_version(), help="Version label shown on the board")
    args = parser.parse_args(argv)

    log_path, events = load_session(args.log)
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)

    p1 = os.path.join(out_dir, "session_diagnostics_board.png")
    p2 = os.path.join(out_dir, "bug_cards_annotated.png")
    render_session_board(log_path, events, args.screenshot, p1, version=args.version)
    render_bug_board(p2)

    print("GENERATED:", p1)
    print("GENERATED:", p2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
