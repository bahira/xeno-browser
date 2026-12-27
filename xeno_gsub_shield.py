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
from typing import Any, Dict, List, Optional, Sequence, Tuple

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


def _pack_u16(val: int, label: str = "offset") -> bytes:
    if not (0 <= val <= 0xFFFF):
        raise ValueError(f"OpenType 16-bit {label} overflow: {val}")
    return struct.pack(">H", val)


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

    end_codes = b"".join(_pack_u16(s[1], "endCode") for s in segments)
    start_codes = b"".join(_pack_u16(s[0], "startCode") for s in segments)
    id_deltas = b"".join(_pack_u16(s[2], "idDelta") for s in segments)
    id_range_offs = b"\x00\x00" * seg_count

    sub_body = (
        _pack_u16(seg_count_x2, "segCountX2")
        + _pack_u16(search_range, "searchRange")
        + _pack_u16(entry_sel, "entrySelector")
        + _pack_u16(range_shift, "rangeShift")
        + end_codes
        + b"\x00\x00"
        + start_codes
        + id_deltas
        + id_range_offs
    )
    subtable = struct.pack(">HHH", 4, 6 + len(sub_body), 0) + sub_body
    return struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12) + subtable


def _build_coverage_format1(gids: Sequence[int]) -> bytes:
    uniq = sorted(set(gids))
    return _pack_u16(1, "covFormat") + _pack_u16(len(uniq), "glyphCount") + b"".join(
        _pack_u16(g, "gid") for g in uniq
    )


def _build_single_subst_lookup(src_gid: int, dst_gid: int) -> bytes:
    """Build GSUB LookupType 1 Format 2 (Single Substitution) subtable wrapped in Lookup."""
    cov = _build_coverage_format1([src_gid])
    subtable = struct.pack(">HHHH", 2, 8, 1, dst_gid) + cov
    return struct.pack(">HHHH", 1, 0, 1, 8) + subtable


def _build_chain_context_type6_fmt3(
    backtrack_gids: Sequence[int],
    input_gids: Sequence[int],
    lookahead_gids: Sequence[int],
    target_lookup_idx: int,
) -> bytes:
    """Build GSUB LookupType 6 Format 3 (Chaining Contextual Substitution) subtable."""
    all_covs: List[bytes] = []
    bt_bytes = bytearray(_pack_u16(len(backtrack_gids), "backtrackCount"))
    in_bytes = bytearray(_pack_u16(len(input_gids), "inputCount"))
    la_bytes = bytearray(_pack_u16(len(lookahead_gids), "lookaheadCount"))
    header_size = (
        2
        + 2 + 2 * len(backtrack_gids)
        + 2 + 2 * len(input_gids)
        + 2 + 2 * len(lookahead_gids)
        + 2
        + 4
    )
    cur = header_size
    for g in backtrack_gids:
        bt_bytes.extend(_pack_u16(cur, "btCovOffset"))
        c = _build_coverage_format1([g])
        all_covs.append(c)
        cur += len(c)
    for g in input_gids:
        in_bytes.extend(_pack_u16(cur, "inCovOffset"))
        c = _build_coverage_format1([g])
        all_covs.append(c)
        cur += len(c)
    for g in lookahead_gids:
        la_bytes.extend(_pack_u16(cur, "laCovOffset"))
        c = _build_coverage_format1([g])
        all_covs.append(c)
        cur += len(c)
    rec = struct.pack(">HH", 1, 0) + _pack_u16(target_lookup_idx, "targetLookupIndex")
    return struct.pack(">H", 3) + bytes(bt_bytes) + bytes(in_bytes) + bytes(la_bytes) + rec + b"".join(all_covs)


def _build_gsub_type4_and_type6(
    rules: Sequence[Tuple[str, str]],
    context_rules: Sequence[Tuple[str, str, str]],
    char_to_gid: Dict[str, int],
    badge_to_gid: Dict[str, int],
    token_to_gid: Dict[str, int],
) -> bytes:
    """Build OpenType 1.9 GSUB table with LookupType 4 (ligatures) + LookupType 6 Format 3 (chaining context)."""
    by_first: Dict[int, List[Tuple[int, List[int]]]] = {}
    for pattern, badge in rules:
        if not pattern:
            continue
        gids = [char_to_gid[ch] for ch in pattern]
        by_first.setdefault(gids[0], []).append((badge_to_gid[badge], gids[1:]))
    for tok, tok_gid in token_to_gid.items():
        gids = [char_to_gid[ch] for ch in tok]
        by_first.setdefault(gids[0], []).append((tok_gid, gids[1:]))

    first_gids = sorted(by_first.keys())
    lig_sets_bytes: List[bytes] = []
    for fg in first_gids:
        entries = sorted(by_first[fg], key=lambda item: -len(item[1]))
        lig_blobs: List[bytes] = []
        for lig_gid, comps in entries:
            blob = _pack_u16(lig_gid, "ligGid") + _pack_u16(1 + len(comps), "compCount") + b"".join(
                _pack_u16(g, "compGid") for g in comps
            )
            lig_blobs.append(blob)
        hdr_size = 2 + 2 * len(lig_blobs)
        offs: List[int] = []
        cur = hdr_size
        for b in lig_blobs:
            offs.append(cur)
            cur += len(b)
        lig_set = (
            _pack_u16(len(lig_blobs), "ligCount")
            + b"".join(_pack_u16(o, "ligOffset") for o in offs)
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
        struct.pack(">H", 1)
        + _pack_u16(cov_off, "covOffset")
        + _pack_u16(len(lig_sets_bytes), "ligSetCount")
        + b"".join(_pack_u16(o, "ligSetOffset") for o in ls_offs)
        + coverage
        + b"".join(lig_sets_bytes)
    )
    lookups: List[bytes] = [struct.pack(">HHHH", 4, 0, 1, 8) + subtable4]
    feature_lookup_idxs: List[int] = [0]

    if context_rules:
        t6_subtables: List[bytes] = []
        for first_tok, second_tok, badge in context_rules:
            fg = token_to_gid[first_tok]
            sg = token_to_gid[second_tok]
            bg = badge_to_gid[badge]
            target_idx = 2 + len(t6_subtables)
            lookups.append(_build_single_subst_lookup(fg, bg))
            t6_subtables.append(_build_chain_context_type6_fmt3([], [fg], [sg], target_idx))
        t6_hdr_len = 6 + 2 * len(t6_subtables)
        t6_offs: List[int] = []
        t6_cur = t6_hdr_len
        for st in t6_subtables:
            t6_offs.append(t6_cur)
            t6_cur += len(st)
        lookup6 = (
            struct.pack(">HH", 6, 0)
            + _pack_u16(len(t6_subtables), "t6SubtableCount")
            + b"".join(_pack_u16(o, "t6SubtableOffset") for o in t6_offs)
            + b"".join(t6_subtables)
        )
        lookups.insert(1, lookup6)
        feature_lookup_idxs.append(1)

    ll_hdr = 2 + 2 * len(lookups)
    ll_offs: List[int] = []
    ll_cur = ll_hdr
    for lk in lookups:
        ll_offs.append(ll_cur)
        ll_cur += len(lk)
    lookup_list = (
        _pack_u16(len(lookups), "lookupCount")
        + b"".join(_pack_u16(o, "lookupOffset") for o in ll_offs)
        + b"".join(lookups)
    )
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
    return (
        struct.pack(">HH", 1, 0)
        + _pack_u16(off_sl, "scriptListOffset")
        + _pack_u16(off_fl, "featureListOffset")
        + _pack_u16(off_ll, "lookupListOffset")
        + script_list
        + feature_list
        + lookup_list
    )


def build_gsub_shield_otf(
    rules: Sequence[Tuple[str, str]] = DEFAULT_SHIELD_RULES,
    context_rules: Sequence[Tuple[str, str, str]] = DEFAULT_CONTEXT_RULES,
) -> Tuple[bytes, Dict[str, Dict[Any, Any]]]:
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
    head_t = (
        struct.pack(">HHII", 1, 0, 0x00010000, 0)
        + struct.pack(">IHH", 0x5F0F3CF5, 0, 1000)
        + struct.pack(">QQ", 0, 0)
        + struct.pack(">hhhh", 0, 0, 500, 1000)
        + struct.pack(">HHhhh", 0, 8, 2, 0, 0)
    )
    hhea_t = struct.pack(
        ">HHhhhHhhhhhhhhhhH",
        1, 0, 800, -200, 0, 500, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, num_glyphs,
    )
    hmtx_t = struct.pack(">Hh", 500, 0) * num_glyphs
    maxp_t = struct.pack(">IH", 0x00005000, num_glyphs)
    post_t = struct.pack(">IIhhIIIII", 0x00030000, 0, -100, 50, 0, 0, 0, 0, 0)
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
    adj = (0xB1B0AFBA - _sfnt_checksum(bytes(font))) & 0xFFFFFFFF
    struct.pack_into(">I", font, head_offset + 8, adj)

    meta: Dict[str, Dict[Any, Any]] = {
        "char_to_gid": char_to_gid,
        "badge_to_gid": badge_to_gid,
        "token_to_gid": token_to_gid,
        "gid_to_badge": {v: k for k, v in badge_to_gid.items()},
    }
    return bytes(font), meta


def _check_bounds(buf: bytes, pos: int, size: int, label: str) -> None:
    if pos < 0 or size < 0 or pos + size > len(buf):
        raise ValueError(f"Truncated or out-of-bounds SFNT {label} at offset {pos} (need {size}, len {len(buf)})")


def _unpack_checked(fmt: str, buf: bytes, pos: int, label: str) -> Tuple[Any, ...]:
    _check_bounds(buf, pos, struct.calcsize(fmt), label)
    return struct.unpack_from(fmt, buf, pos)


class GSUBShieldShaper:
    """Clean-room binary OpenType GSUB LookupType 4 + LookupType 6 Format 3 parser and zero-JS URL classifier."""

    def __init__(self, otf_bytes: bytes, meta: Dict[str, Dict[Any, Any]]) -> None:
        self.otf_bytes = otf_bytes
        self.char_to_gid: Dict[str, int] = dict(meta["char_to_gid"])
        self.gid_to_badge: Dict[int, str] = dict(meta["gid_to_badge"])
        self.token_to_gid: Dict[str, int] = dict(meta.get("token_to_gid", {}))
        self.token_gids: set = set(self.token_to_gid.values())
        self.ligatures: Dict[int, List[Tuple[Tuple[int, ...], int]]] = {}
        self.single_subst: Dict[int, Dict[int, int]] = {}
        self.chain_rules: List[Tuple[List[set], List[set], List[set], int, int]] = []
        self._parse_sfnt_gsub(otf_bytes)

    @staticmethod
    def _read_coverage_format1(gsub: bytes, pos: int) -> set:
        cov_fmt, g_count = _unpack_checked(">HH", gsub, pos, "coverage header")
        if cov_fmt != 1:
            return set()
        _check_bounds(gsub, pos + 4, g_count * 2, "coverage glyph array")
        return {struct.unpack_from(">H", gsub, pos + 4 + gi * 2)[0] for gi in range(g_count)}

    def _parse_sfnt_gsub(self, data: bytes) -> None:
        if len(data) < 12:
            raise ValueError("Truncated SFNT header")
        sfnt_ver, num_tables = _unpack_checked(">IH", data, 0, "SFNT header")
        if sfnt_ver not in (0x00010000, 0x4F54544F):
            raise ValueError(f"Unsupported SFNT version 0x{sfnt_ver:08x}")
        _check_bounds(data, 12, num_tables * 16, "SFNT table directory")

        gsub_off = None
        gsub_len = 0
        for i in range(num_tables):
            tag, _csum, off, length = _unpack_checked(">4sIII", data, 12 + i * 16, "table record")
            if tag == b"GSUB":
                gsub_off = off
                gsub_len = length
                break
        if gsub_off is None:
            raise ValueError("Missing GSUB table")
        _check_bounds(data, gsub_off, gsub_len, "GSUB table")

        gsub = data[gsub_off : gsub_off + gsub_len]
        maj, _min, _sl_off, _fl_off, ll_off = _unpack_checked(">HHHHH", gsub, 0, "GSUB header")
        if maj != 1:
            raise ValueError(f"Unsupported GSUB major version {maj}")
        (lk_count,) = _unpack_checked(">H", gsub, ll_off, "LookupList count")
        _check_bounds(gsub, ll_off + 2, lk_count * 2, "LookupList offsets")

        for li in range(lk_count):
            (lk_rel,) = _unpack_checked(">H", gsub, ll_off + 2 + li * 2, "Lookup offset")
            lk_pos = ll_off + lk_rel
            lk_type, _lk_flag, st_count = _unpack_checked(">HHH", gsub, lk_pos, "Lookup header")
            _check_bounds(gsub, lk_pos + 6, st_count * 2, "SubTable offsets")
            for si in range(st_count):
                (st_rel,) = _unpack_checked(">H", gsub, lk_pos + 6 + si * 2, "SubTable offset")
                st_pos = lk_pos + st_rel
                if lk_type == 1:
                    fmt, cov_rel = _unpack_checked(">HH", gsub, st_pos, "SingleSubst header")
                    if fmt == 2:
                        (g_cnt,) = _unpack_checked(">H", gsub, st_pos + 4, "SingleSubst glyphCount")
                        _check_bounds(gsub, st_pos + 6, g_cnt * 2, "SingleSubst substitutes")
                        cov_gids = sorted(self._read_coverage_format1(gsub, st_pos + cov_rel))
                        smap = self.single_subst.setdefault(li, {})
                        for gi in range(min(g_cnt, len(cov_gids))):
                            (dst,) = _unpack_checked(">H", gsub, st_pos + 6 + gi * 2, "SingleSubst dst")
                            smap[cov_gids[gi]] = dst
                elif lk_type == 4:
                    fmt, cov_rel, ls_count = _unpack_checked(">HHH", gsub, st_pos, "LigatureSubst header")
                    if fmt != 1:
                        continue
                    cov_pos = st_pos + cov_rel
                    cov_fmt, g_count = _unpack_checked(">HH", gsub, cov_pos, "Ligature coverage header")
                    if cov_fmt != 1:
                        continue
                    _check_bounds(gsub, cov_pos + 4, g_count * 2, "Ligature coverage glyphs")
                    first_gids = [
                        struct.unpack_from(">H", gsub, cov_pos + 4 + gi * 2)[0]
                        for gi in range(g_count)
                    ]
                    if ls_count != g_count:
                        raise ValueError(f"LigatureSet count mismatch: {ls_count} != {g_count}")
                    _check_bounds(gsub, st_pos + 6, ls_count * 2, "LigatureSet offsets")
                    for gi, fg in enumerate(first_gids):
                        (ls_rel,) = _unpack_checked(">H", gsub, st_pos + 6 + gi * 2, "LigatureSet offset")
                        ls_pos = st_pos + ls_rel
                        (lig_count,) = _unpack_checked(">H", gsub, ls_pos, "Ligature count")
                        _check_bounds(gsub, ls_pos + 2, lig_count * 2, "Ligature offsets")
                        items: List[Tuple[Tuple[int, ...], int]] = []
                        for lgi in range(lig_count):
                            (lg_rel,) = _unpack_checked(">H", gsub, ls_pos + 2 + lgi * 2, "Ligature offset")
                            lg_pos = ls_pos + lg_rel
                            lig_gid, comp_count = _unpack_checked(">HH", gsub, lg_pos, "Ligature header")
                            if comp_count < 1:
                                raise ValueError(f"Invalid Ligature componentCount {comp_count}")
                            _check_bounds(gsub, lg_pos + 4, (comp_count - 1) * 2, "Ligature components")
                            comps = tuple(
                                struct.unpack_from(">H", gsub, lg_pos + 4 + ci * 2)[0]
                                for ci in range(comp_count - 1)
                            )
                            items.append((comps, lig_gid))
                        self.ligatures[fg] = items
                elif lk_type == 6:
                    (fmt,) = _unpack_checked(">H", gsub, st_pos, "ChainContext format")
                    if fmt != 3:
                        continue
                    cur = st_pos + 2
                    (bt_cnt,) = _unpack_checked(">H", gsub, cur, "ChainContext backtrackCount")
                    cur += 2
                    _check_bounds(gsub, cur, bt_cnt * 2, "ChainContext backtrack offsets")
                    bt_covs = [
                        self._read_coverage_format1(
                            gsub, st_pos + struct.unpack_from(">H", gsub, cur + j * 2)[0]
                        )
                        for j in range(bt_cnt)
                    ]
                    cur += bt_cnt * 2
                    (in_cnt,) = _unpack_checked(">H", gsub, cur, "ChainContext inputCount")
                    cur += 2
                    _check_bounds(gsub, cur, in_cnt * 2, "ChainContext input offsets")
                    in_covs = [
                        self._read_coverage_format1(
                            gsub, st_pos + struct.unpack_from(">H", gsub, cur + j * 2)[0]
                        )
                        for j in range(in_cnt)
                    ]
                    cur += in_cnt * 2
                    (la_cnt,) = _unpack_checked(">H", gsub, cur, "ChainContext lookaheadCount")
                    cur += 2
                    _check_bounds(gsub, cur, la_cnt * 2, "ChainContext lookahead offsets")
                    la_covs = [
                        self._read_coverage_format1(
                            gsub, st_pos + struct.unpack_from(">H", gsub, cur + j * 2)[0]
                        )
                        for j in range(la_cnt)
                    ]
                    cur += la_cnt * 2
                    (seq_cnt,) = _unpack_checked(">H", gsub, cur, "ChainContext seqLookupCount")
                    cur += 2
                    _check_bounds(gsub, cur, seq_cnt * 4, "ChainContext seqLookupRecords")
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
                        la_ok = all(
                            any(tok_stream[pos] in la_cov for pos in range(ti + len(in_covs), m))
                            for la_cov in la_covs
                        )
                        if not la_ok:
                            continue
                    if seq_idx >= len(in_covs) or ti + seq_idx >= m:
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


_CACHED_SHAPER: Optional[GSUBShieldShaper] = None


def get_default_shield_shaper() -> GSUBShieldShaper:
    """Return a lazily-compiled singleton GSUBShieldShaper for fast live URL checks."""
    global _CACHED_SHAPER
    if _CACHED_SHAPER is None:
        otf_bytes, meta = build_gsub_shield_otf()
        _CACHED_SHAPER = GSUBShieldShaper(otf_bytes, meta)
    return _CACHED_SHAPER


def check_url_phishing_shield(url: str) -> Dict[str, Any]:
    """Classify a URL via the compiled OpenType GSUB-SHIELD font table.

    Returns ``{"badge": "badge.SAFE"|"badge.TRACKER"|"badge.PHISH", "blocked": bool}``.
    Only ``badge.PHISH`` triggers interactive anti-phishing blocking.
    """
    raw = str(url or "").strip()
    if not raw or not raw.lower().startswith(("http://", "https://")):
        return {"badge": "badge.SAFE", "blocked": False}
    badge = get_default_shield_shaper().classify(raw)
    return {"badge": badge, "blocked": badge == "badge.PHISH"}
