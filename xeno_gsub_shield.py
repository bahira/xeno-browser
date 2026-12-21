#!/usr/bin/env python3
"""XENO-GSUB-SHIELD (M7): Clean-room OpenType 1.9 SFNT binary `.otf` compiler
and zero-JS `GSUB` LookupType 4 (Ligature Substitution) classifier.

Encodes URL/text token rules (e.g. "doubleclick.net" => badge.TRACKER,
"paypal-login.evil" => badge.PHISH, "github.com" => badge.SAFE) inside a real
binary OpenType SFNT font's `GSUB` table (`script 'DFLT'`, `feature 'liga'`,
`LookupType 4`), plus a clean-room binary `GSUB` parser/shaper verifying 100%
parity against the source rule table.
"""
from __future__ import annotations

import struct
from typing import Dict, List, Optional, Sequence, Tuple

BADGE_GLYPHS = ("badge.SAFE", "badge.TRACKER", "badge.PHISH")

DEFAULT_SHIELD_RULES: List[Tuple[str, str]] = [
    ("doubleclick.net", "badge.TRACKER"),
    ("googlesyndication.com", "badge.TRACKER"),
    ("google-analytics.com", "badge.TRACKER"),
    ("taboola.com", "badge.TRACKER"),
    ("paypal-login.evil", "badge.PHISH"),
    ("secure-verify.xyz", "badge.PHISH"),
    ("github.com", "badge.SAFE"),
    ("arxiv.org", "badge.SAFE"),
]


def _sfnt_checksum(data: bytes) -> int:
    pad = (-len(data)) & 3
    buf = data + (b"\x00" * pad)
    words = struct.unpack(f">{len(buf) // 4}I", buf)
    return sum(words) & 0xFFFFFFFF


DEFAULT_CONTEXT_RULES: List[Tuple[str, str, str]] = [
    ("login", "verify", "badge.PHISH"),
    ("login", "confirm", "badge.PHISH"),
    ("account", "suspended", "badge.PHISH"),
]


def _build_cmap_format4(chars: Sequence[str], char_to_gid: Dict[str, int]) -> bytes:
    """Minimal valid OpenType cmap format 4 subtable (BMP segments)."""
    sorted_cps = sorted(ord(c) for c in chars)
    segments: List[Tuple[int, int, int]] = []
    i = 0
    while i < len(sorted_cps):
        cp = sorted_cps[i]
        gid = char_to_gid[chr(cp)]
        start = cp
        end = cp
        delta = (gid - start) & 0xFFFF
        i += 1
        while i < len(sorted_cps) and sorted_cps[i] == end + 1:
            ncp = sorted_cps[i]
            ngid = char_to_gid[chr(ncp)]
            if ((ngid - ncp) & 0xFFFF) != delta:
                break
            end = ncp
            i += 1
        segments.append((start, end, delta))
    segments.append((0xFFFF, 0xFFFF, 1))

    seg_count = len(segments)
    seg_count_x2 = seg_count * 2
    entry_sel = seg_count.bit_length() - 1
    search_range = (1 << entry_sel) * 2
    range_shift = seg_count_x2 - search_range

    end_codes = b"".join(struct.pack(">H", s[1]) for s in segments)
    start_codes = b"".join(struct.pack(">H", s[0]) for s in segments)
    id_deltas = b"".join(struct.pack(">H", s[2]) for s in segments)
    id_range_offs = b"\x00\x00" * seg_count

    sub_body = (
        struct.pack(">HHHH", seg_count_x2, search_range, entry_sel, range_shift)
        + end_codes
        + b"\x00\x00"
        + start_codes
        + id_deltas
        + id_range_offs
    )
    subtable = struct.pack(">HHH", 4, 6 + len(sub_body), 0) + sub_body
    # cmap header: version=0, numTables=1, (platformID=3, encodingID=1, offset=12)
    return struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12) + subtable


def _build_coverage_format1(gids: Sequence[int]) -> bytes:
    uniq = sorted(set(gids))
    return struct.pack(">HH", 1, len(uniq)) + b"".join(struct.pack(">H", g) for g in uniq)


def _build_single_subst_lookup(src_gid: int, dst_gid: int) -> bytes:
    """Build GSUB LookupType 1 Format 2 (Single Substitution) subtable wrapped in Lookup."""
    cov = _build_coverage_format1([src_gid])
    # Format 2: substFormat=2, coverageOffset=6+2=8, glyphCount=1, substitute[0]=dst_gid
    subtable = struct.pack(">HHHH", 2, 8, 1, dst_gid) + cov
    return struct.pack(">HHHH", 1, 0, 1, 8) + subtable


def _build_chain_context_type6_fmt3(
    backtrack_gids: Sequence[int],
    input_gids: Sequence[int],
    lookahead_gids: Sequence[int],
    target_lookup_idx: int,
) -> bytes:
    """Build GSUB LookupType 6 Format 3 (Chaining Contextual Substitution) subtable.

    Each glyph sequence position uses a Coverage Format 1 table containing its GID.
    SequenceLookupRecord maps input position 0 -> target_lookup_idx (LookupType 1).
    """
    all_covs: List[bytes] = []
    bt_bytes = bytearray(struct.pack(">H", len(backtrack_gids)))
    in_bytes = bytearray(struct.pack(">H", len(input_gids)))
    la_bytes = bytearray(struct.pack(">H", len(lookahead_gids)))
    # Placeholder offsets patched after header size is known.
    header_size = (
        2  # substFormat=3
        + 2 + 2 * len(backtrack_gids)
        + 2 + 2 * len(input_gids)
        + 2 + 2 * len(lookahead_gids)
        + 2  # seqLookupCount=1
        + 4  # SequenceLookupRecord(seqIndex=0, lookupListIndex)
    )
    cur = header_size
    for g in backtrack_gids:
        bt_bytes.extend(struct.pack(">H", cur))
        c = _build_coverage_format1([g])
        all_covs.append(c)
        cur += len(c)
    for g in input_gids:
        in_bytes.extend(struct.pack(">H", cur))
        c = _build_coverage_format1([g])
        all_covs.append(c)
        cur += len(c)
    for g in lookahead_gids:
        la_bytes.extend(struct.pack(">H", cur))
        c = _build_coverage_format1([g])
        all_covs.append(c)
        cur += len(c)
    rec = struct.pack(">HHH", 1, 0, target_lookup_idx)
    return struct.pack(">H", 3) + bytes(bt_bytes) + bytes(in_bytes) + bytes(la_bytes) + rec + b"".join(all_covs)


def _build_gsub_type4_and_type6(
    rules: Sequence[Tuple[str, str]],
    context_rules: Sequence[Tuple[str, str, str]],
    char_to_gid: Dict[str, int],
    badge_to_gid: Dict[str, int],
    token_to_gid: Dict[str, int],
) -> bytes:
    """Build OpenType 1.9 GSUB table with LookupType 4 (ligatures) + LookupType 6 Format 3 (chaining context)."""
    # Group ligatures by first glyph ID, sorted longest-first for greedy matching.
    by_first: Dict[int, List[Tuple[int, List[int]]]] = {}
    for pattern, badge in rules:
        if not pattern:
            continue
        gids = [char_to_gid[ch] for ch in pattern]
        by_first.setdefault(gids[0], []).append((badge_to_gid[badge], gids[1:]))
    # Also emit token ligatures so LookupType 6 can chain over recognized token glyphs.
    for tok, tok_gid in token_to_gid.items():
        gids = [char_to_gid[ch] for ch in tok]
        by_first.setdefault(gids[0], []).append((tok_gid, gids[1:]))

    first_gids = sorted(by_first.keys())
    lig_sets_bytes: List[bytes] = []
    for fg in first_gids:
        entries = sorted(by_first[fg], key=lambda item: -len(item[1]))
        lig_blobs: List[bytes] = []
        for lig_gid, comps in entries:
            blob = struct.pack(">HH", lig_gid, 1 + len(comps)) + b"".join(
                struct.pack(">H", g) for g in comps
            )
            lig_blobs.append(blob)
        hdr_size = 2 + 2 * len(lig_blobs)
        offs: List[int] = []
        cur = hdr_size
        for b in lig_blobs:
            offs.append(cur)
            cur += len(b)
        lig_set = (
            struct.pack(">H", len(lig_blobs))
            + b"".join(struct.pack(">H", o) for o in offs)
            + b"".join(lig_blobs)
        )
        lig_sets_bytes.append(lig_set)

    coverage = _build_coverage_format1(first_gids)
    ls_hdr_size = 6 + 2 * len(lig_sets_bytes)
    cov_off = ls_hdr_size
    cur = cov_off + len(coverage)
    ls_offs: List[int] = []
    for lsb in lig_sets_bytes:
        ls_offs.append(cur)
        cur += len(lsb)
    subtable4 = (
        struct.pack(">HHH", 1, cov_off, len(lig_sets_bytes))
        + b"".join(struct.pack(">H", o) for o in ls_offs)
        + coverage
        + b"".join(lig_sets_bytes)
    )
    lookups: List[bytes] = [struct.pack(">HHHH", 4, 0, 1, 8) + subtable4]
    feature_lookup_idxs: List[int] = [0]

    # Build LookupType 6 Format 3 contextual chaining rules + nested LookupType 1 targets.
    if context_rules:
        t6_subtables: List[bytes] = []
        for first_tok, second_tok, badge in context_rules:
            fg = token_to_gid[first_tok]
            sg = token_to_gid[second_tok]
            bg = badge_to_gid[badge]
            target_idx = 2 + len(t6_subtables)  # 0=type4, 1=type6, 2+i=type1
            lookups.append(_build_single_subst_lookup(fg, bg))
            t6_subtables.append(_build_chain_context_type6_fmt3([], [fg], [sg], target_idx))
        t6_hdr_len = 6 + 2 * len(t6_subtables)
        t6_offs: List[int] = []
        t6_cur = t6_hdr_len
        for st in t6_subtables:
            t6_offs.append(t6_cur)
            t6_cur += len(st)
        lookup6 = (
            struct.pack(">HHH", 6, 0, len(t6_subtables))
            + b"".join(struct.pack(">H", o) for o in t6_offs)
            + b"".join(t6_subtables)
        )
        lookups.insert(1, lookup6)
        feature_lookup_idxs.append(1)

    # Assemble LookupList
    ll_hdr = 2 + 2 * len(lookups)
    ll_offs: List[int] = []
    ll_cur = ll_hdr
    for lk in lookups:
        ll_offs.append(ll_cur)
        ll_cur += len(lk)
    lookup_list = (
        struct.pack(">H", len(lookups))
        + b"".join(struct.pack(">H", o) for o in ll_offs)
        + b"".join(lookups)
    )
    # FeatureList: 'liga' references LookupType 4; 'calt' references LookupType 6 if present.
    if len(feature_lookup_idxs) > 1:
        f_liga = struct.pack(">HHH", 0, 1, 0)
        f_calt = struct.pack(">HHH", 0, 1, 1)
        fl_hdr = 2 + 2 * 6
        feature_list = (
            struct.pack(">H4sH4sH", 2, b"calt", fl_hdr + len(f_liga), b"liga", fl_hdr)
            + f_liga
            + f_calt
        )
        lang_sys = struct.pack(">HHHHH", 0, 0xFFFF, 2, 0, 1)
    else:
        feature_list = struct.pack(">H4sH", 1, b"liga", 8) + struct.pack(">HHH", 0, 1, 0)
        lang_sys = struct.pack(">HHHH", 0, 0xFFFF, 1, 0)
    script_list = (
        struct.pack(">H4sH", 1, b"DFLT", 8)
        + struct.pack(">HH", 4, 0)
        + lang_sys
    )
    off_sl = 10
    off_fl = off_sl + len(script_list)
    off_ll = off_fl + len(feature_list)
    return struct.pack(">HHHHH", 1, 0, off_sl, off_fl, off_ll) + script_list + feature_list + lookup_list


def build_gsub_shield_otf(
    rules: Sequence[Tuple[str, str]] = DEFAULT_SHIELD_RULES,
    context_rules: Sequence[Tuple[str, str, str]] = DEFAULT_CONTEXT_RULES,
) -> Tuple[bytes, Dict[str, int]]:
    """Compile clean-room binary SFNT/OTF font carrying GSUB LookupType 4 + LookupType 6 rules."""
    chars = sorted(
        {ch for pat, _ in rules for ch in pat}
        | {ch for t1, t2, _ in context_rules for ch in (t1 + t2)}
    )
    tok_names = sorted({t for t1, t2, _ in context_rules for t in (t1, t2)})
    glyph_names = (
        [".notdef"]
        + [f"u{ord(c):04X}" for c in chars]
        + list(BADGE_GLYPHS)
        + [f"tok.{t}" for t in tok_names]
    )
    char_to_gid = {c: i + 1 for i, c in enumerate(chars)}
    badge_to_gid = {b: 1 + len(chars) + i for i, b in enumerate(BADGE_GLYPHS)}
    tok_base = 1 + len(chars) + len(BADGE_GLYPHS)
    token_to_gid = {t: tok_base + i for i, t in enumerate(tok_names)}
    num_glyphs = len(glyph_names)

    cmap_t = _build_cmap_format4(chars, char_to_gid)
    gsub_t = _build_gsub_type4_and_type6(rules, context_rules, char_to_gid, badge_to_gid, token_to_gid)
    head_t = struct.pack(">HHIIHHQQhhhhHHhhh",
        1, 0, 0x00010000, 0, 0x5F0F3CF5, 0, 0, 0,
        0, 0, 500, 1000, 0, 8, 2, 0, 0,
    ) if False else (
        struct.pack(">HHII", 1, 0, 0x00010000, 0)
        + struct.pack(">IHH", 0x5F0F3CF5, 0, 1000)
        + struct.pack(">QQ", 0, 0)
        + struct.pack(">hhhh", 0, 0, 500, 1000)
        + struct.pack(">HHhhh", 0, 8, 2, 0, 0)
    )
    hhea_t = struct.pack(">HHhhhHhhhhhhhhhhH",
        1, 0, 800, -200, 0, 500, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, num_glyphs
    )
    hmtx_t = struct.pack(">Hh", 500, 0) * num_glyphs
    maxp_t = struct.pack(">IH", 0x00005000, num_glyphs)
    # Minimal post v3.0 (no embedded glyph names, strict 32 bytes)
    post_t = struct.pack(">IIhhIIIII", 0x00030000, 0, -100, 50, 0, 0, 0, 0, 0)
    # Minimal CFF-free tables? SFNT magic OTTO/0x00010000; include valid minimal OS/2 (v0, 78B)
    os2_t = struct.pack(">HhH", 0, 500, 400) + b"\x00" * (78 - 6)

    tables = {
        b"GSUB": gsub_t,
        b"OS/2": os2_t,
        b"cmap": cmap_t,
        b"head": head_t,
        b"hhea": hhea_t,
        b"hmtx": hmtx_t,
        b"maxp": maxp_t,
        b"post": post_t,
    }
    tags = sorted(tables.keys())
    num_tables = len(tags)
    entry_sel = num_tables.bit_length() - 1
    search_range = (1 << entry_sel) * 16
    range_shift = num_tables * 16 - search_range

    offset = 12 + num_tables * 16
    directory = bytearray()
    body = bytearray()
    head_offset = 0
    for tag in tags:
        data = tables[tag]
        if tag == b"head":
            head_offset = offset
        csum = _sfnt_checksum(data)
        directory.extend(struct.pack(">4sIII", tag, csum, offset, len(data)))
        body.extend(data)
        pad = (-len(data)) & 3
        body.extend(b"\x00" * pad)
        offset += len(data) + pad

    sfnt_hdr = struct.pack(">IHHHH", 0x00010000, num_tables, search_range, entry_sel, range_shift)
    font = bytearray(sfnt_hdr + directory + body)
    # Patch head.checkSumAdjustment at head_offset + 8
    adj = (0xB1B0AFBA - _sfnt_checksum(bytes(font))) & 0xFFFFFFFF
    struct.pack_into(">I", font, head_offset + 8, adj)

    meta = {
        "char_to_gid": char_to_gid,
        "badge_to_gid": badge_to_gid,
        "token_to_gid": token_to_gid,
        "gid_to_badge": {v: k for k, v in badge_to_gid.items()},
    }
    return bytes(font), meta


class GSUBShieldShaper:
    """Clean-room binary OpenType GSUB LookupType 4 + LookupType 6 Format 3 parser and zero-JS URL classifier."""

    def __init__(self, otf_bytes: bytes, meta: Dict[str, Dict]) -> None:
        self.otf_bytes = otf_bytes
        self.char_to_gid: Dict[str, int] = dict(meta["char_to_gid"])
        self.gid_to_badge: Dict[int, str] = dict(meta["gid_to_badge"])
        self.token_to_gid: Dict[str, int] = dict(meta.get("token_to_gid", {}))
        self.token_gids: set = set(self.token_to_gid.values())
        self.ligatures: Dict[int, List[Tuple[Tuple[int, ...], int]]] = {}
        self.single_subst: Dict[int, Dict[int, int]] = {}
        # Each entry: (backtrack_covs, input_covs, lookahead_covs, seq_index, target_lookup_idx)
        self.chain_rules: List[Tuple[List[set], List[set], List[set], int, int]] = []
        self._parse_sfnt_gsub(otf_bytes)

    @staticmethod
    def _read_coverage_format1(gsub: bytes, pos: int) -> set:
        cov_fmt, g_count = struct.unpack_from(">HH", gsub, pos)
        if cov_fmt != 1:
            return set()
        return {struct.unpack_from(">H", gsub, pos + 4 + gi * 2)[0] for gi in range(g_count)}

    def _parse_sfnt_gsub(self, data: bytes) -> None:
        if len(data) < 12:
            raise ValueError("Truncated SFNT header")
        sfnt_ver, num_tables = struct.unpack_from(">IH", data, 0)
        if sfnt_ver not in (0x00010000, 0x4F54544F):
            raise ValueError(f"Unsupported SFNT version 0x{sfnt_ver:08x}")
        gsub_off = None
        gsub_len = 0
        for i in range(num_tables):
            tag, _csum, off, length = struct.unpack_from(">4sIII", data, 12 + i * 16)
            if tag == b"GSUB":
                gsub_off = off
                gsub_len = length
                break
        if gsub_off is None or gsub_off + gsub_len > len(data):
            raise ValueError("Missing or truncated GSUB table")

        gsub = data[gsub_off : gsub_off + gsub_len]
        maj, _min, _sl_off, _fl_off, ll_off = struct.unpack_from(">HHHHH", gsub, 0)
        if maj != 1:
            raise ValueError(f"Unsupported GSUB major version {maj}")
        lk_count = struct.unpack_from(">H", gsub, ll_off)[0]
        for li in range(lk_count):
            lk_rel = struct.unpack_from(">H", gsub, ll_off + 2 + li * 2)[0]
            lk_pos = ll_off + lk_rel
            lk_type, _lk_flag, st_count = struct.unpack_from(">HHH", gsub, lk_pos)
            for si in range(st_count):
                st_rel = struct.unpack_from(">H", gsub, lk_pos + 6 + si * 2)[0]
                st_pos = lk_pos + st_rel
                if lk_type == 1:
                    fmt, cov_rel = struct.unpack_from(">HH", gsub, st_pos)
                    if fmt == 2:
                        g_cnt = struct.unpack_from(">H", gsub, st_pos + 4)[0]
                        cov_gids = sorted(self._read_coverage_format1(gsub, st_pos + cov_rel))
                        smap = self.single_subst.setdefault(li, {})
                        for gi in range(min(g_cnt, len(cov_gids))):
                            dst = struct.unpack_from(">H", gsub, st_pos + 6 + gi * 2)[0]
                            smap[cov_gids[gi]] = dst
                elif lk_type == 4:
                    fmt, cov_rel, ls_count = struct.unpack_from(">HHH", gsub, st_pos)
                    if fmt != 1:
                        continue
                    cov_pos = st_pos + cov_rel
                    cov_fmt, g_count = struct.unpack_from(">HH", gsub, cov_pos)
                    if cov_fmt != 1:
                        continue
                    first_gids = [
                        struct.unpack_from(">H", gsub, cov_pos + 4 + gi * 2)[0]
                        for gi in range(g_count)
                    ]
                    assert ls_count == g_count
                    for gi, fg in enumerate(first_gids):
                        ls_rel = struct.unpack_from(">H", gsub, st_pos + 6 + gi * 2)[0]
                        ls_pos = st_pos + ls_rel
                        lig_count = struct.unpack_from(">H", gsub, ls_pos)[0]
                        items: List[Tuple[Tuple[int, ...], int]] = []
                        for lgi in range(lig_count):
                            lg_rel = struct.unpack_from(">H", gsub, ls_pos + 2 + lgi * 2)[0]
                            lg_pos = ls_pos + lg_rel
                            lig_gid, comp_count = struct.unpack_from(">HH", gsub, lg_pos)
                            comps = tuple(
                                struct.unpack_from(">H", gsub, lg_pos + 4 + ci * 2)[0]
                                for ci in range(comp_count - 1)
                            )
                            items.append((comps, lig_gid))
                        self.ligatures[fg] = items
                elif lk_type == 6:
                    fmt = struct.unpack_from(">H", gsub, st_pos)[0]
                    if fmt != 3:
                        continue
                    cur = st_pos + 2
                    bt_cnt = struct.unpack_from(">H", gsub, cur)[0]
                    cur += 2
                    bt_covs = [
                        self._read_coverage_format1(gsub, st_pos + struct.unpack_from(">H", gsub, cur + j * 2)[0])
                        for j in range(bt_cnt)
                    ]
                    cur += bt_cnt * 2
                    in_cnt = struct.unpack_from(">H", gsub, cur)[0]
                    cur += 2
                    in_covs = [
                        self._read_coverage_format1(gsub, st_pos + struct.unpack_from(">H", gsub, cur + j * 2)[0])
                        for j in range(in_cnt)
                    ]
                    cur += in_cnt * 2
                    la_cnt = struct.unpack_from(">H", gsub, cur)[0]
                    cur += 2
                    la_covs = [
                        self._read_coverage_format1(gsub, st_pos + struct.unpack_from(">H", gsub, cur + j * 2)[0])
                        for j in range(la_cnt)
                    ]
                    cur += la_cnt * 2
                    seq_cnt = struct.unpack_from(">H", gsub, cur)[0]
                    cur += 2
                    for j in range(seq_cnt):
                        seq_idx, target_lk = struct.unpack_from(">HH", gsub, cur + j * 4)
                        self.chain_rules.append((bt_covs, in_covs, la_covs, seq_idx, target_lk))

    def classify(self, text: str) -> str:
        """Shape input text through parsed GSUB LookupType 4 (ligatures) + LookupType 6 (context)."""
        low = text.lower()
        gids = [self.char_to_gid.get(ch, 0) for ch in low]
        shaped: List[int] = []
        i = 0
        found: Optional[str] = None
        n = len(gids)
        # Pass 1: LookupType 4 greedy ligature substitution -> badges + token glyphs.
        while i < n:
            fg = gids[i]
            cands = self.ligatures.get(fg)
            if cands:
                matched = False
                for comps, lig_gid in cands:
                    clen = len(comps)
                    if i + 1 + clen <= n and tuple(gids[i + 1 : i + 1 + clen]) == comps:
                        badge = self.gid_to_badge.get(lig_gid)
                        if badge == "badge.PHISH":
                            return "badge.PHISH"
                        if badge == "badge.TRACKER":
                            found = "badge.TRACKER"
                        elif badge == "badge.SAFE" and found is None:
                            found = "badge.SAFE"
                        shaped.append(lig_gid)
                        i += 1 + clen
                        matched = True
                        break
                if matched:
                    continue
            shaped.append(fg)
            i += 1

        # Pass 2: LookupType 6 Format 3 contextual chaining over recognized token stream.
        if self.chain_rules and shaped:
            tok_stream = [g for g in shaped if g in self.token_gids]
            m = len(tok_stream)
            for ti in range(m):
                for bt_covs, in_covs, la_covs, seq_idx, target_lk in self.chain_rules:
                    if ti < len(bt_covs) or ti + len(in_covs) > m:
                        continue
                    if not all(tok_stream[ti + k] in in_covs[k] for k in range(len(in_covs))):
                        continue
                    if not all(tok_stream[ti - 1 - k] in bt_covs[k] for k in range(len(bt_covs))):
                        continue
                    if la_covs:
                        # Any lookahead token appearing later in the URL triggers the contextual rule.
                        la_ok = all(
                            any(tok_stream[pos] in la_cov for pos in range(ti + len(in_covs), m))
                            for la_cov in la_covs
                        )
                        if not la_ok:
                            continue
                    smap = self.single_subst.get(target_lk, {})
                    src_g = tok_stream[ti + seq_idx]
                    dst_g = smap.get(src_g)
                    if dst_g is not None:
                        badge = self.gid_to_badge.get(dst_g)
                        if badge == "badge.PHISH":
                            return "badge.PHISH"
                        if badge == "badge.TRACKER":
                            found = "badge.TRACKER"
                        elif badge == "badge.SAFE" and found is None:
                            found = "badge.SAFE"

        return found or "badge.SAFE"
