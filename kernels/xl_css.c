/* =========================================================================
 * XL-Engine P1 — CSS parser & specificity cascade matcher (C99, 0 deps)
 *
 * Clean, bounded subset per docs/XL_ENGINE_PLAN.md:
 *   - Strips CSS block comments safely (including unterminated comments)
 *   - Skips @import ...; and nested @media/@keyframes/{...} blocks gracefully
 *   - Parses comma-separated selectors with tag, #id, .class, * compounds
 *   - Computes CSS specificity (ids, classes, tags)
 *   - Handles quoted strings and balanced parentheses inside values (e.g. rgb())
 *   - Supports !important and source-order tie-breaking in xl_css_match_style()
 *   - Strictly bounded: no recursion, no unchecked allocs, 0 on overflow/NULL
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "xeno_kernels.h"

#define XC_MAX_INPUT  (8u * 1024u * 1024u)
#define XC_MAX_RULES  16384u
#define XC_MAX_DECLS  65536u
#define XC_MAX_DEPTH  64u

typedef struct {
    uint8_t *p;
    size_t n;
    size_t cap;
} xc_buf;

typedef struct {
    size_t prop_off;
    size_t prop_len;
    size_t val_off;
    size_t val_len;
    uint32_t spec;
    size_t order;
    uint8_t important;
} xc_decl;

typedef struct {
    size_t sel_off;
    size_t sel_len;
    uint32_t spec;
    size_t order;
    size_t decl_start;
    size_t decl_count;
} xc_rule;

static uint8_t xc_lower(uint8_t c) {
    return (c >= 'A' && c <= 'Z') ? (uint8_t)(c - 'A' + 'a') : c;
}

static int xc_is_space(uint8_t c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f';
}

static int xc_is_ident(uint8_t c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') || c == '-' || c == '_';
}

static void xc_trim(const uint8_t *s, size_t *off, size_t *len) {
    size_t a = *off;
    size_t b = a + *len;
    while (a < b && xc_is_space(s[a])) a++;
    while (b > a && xc_is_space(s[b - 1u])) b--;
    *off = a;
    *len = b - a;
}

static int xc_buf_reserve(xc_buf *b, size_t extra) {
    if (extra > SIZE_MAX - b->n) return 0;
    size_t need = b->n + extra;
    if (need <= b->cap) return 1;
    size_t cap = b->cap ? b->cap : 256u;
    while (cap < need) {
        if (cap > SIZE_MAX / 2u) { cap = need; break; }
        cap *= 2u;
    }
    uint8_t *np = (uint8_t *)realloc(b->p, cap);
    if (!np) return 0;
    b->p = np;
    b->cap = cap;
    return 1;
}

static int xc_buf_put(xc_buf *b, const void *src, size_t n) {
    if (n == 0u) return 1;
    if (!xc_buf_reserve(b, n)) return 0;
    memcpy(b->p + b->n, src, n);
    b->n += n;
    return 1;
}

static int xc_buf_putc(xc_buf *b, uint8_t c) {
    return xc_buf_put(b, &c, 1u);
}

static int xc_put_uint(xc_buf *b, uint32_t v) {
    char tmp[16];
    size_t len = 0u;
    if (v == 0u) {
        tmp[len++] = '0';
    } else {
        while (v > 0u && len < sizeof(tmp)) {
            tmp[len++] = (char)('0' + (v % 10u));
            v /= 10u;
        }
        for (size_t i = 0u; i < len / 2u; i++) {
            char t = tmp[i];
            tmp[i] = tmp[len - 1u - i];
            tmp[len - 1u - i] = t;
        }
    }
    return xc_buf_put(b, tmp, len);
}

static int xc_strip_comments(const uint8_t *src, size_t n, xc_buf *dst) {
    dst->p = NULL;
    dst->n = 0u;
    dst->cap = 0u;
    if (n == 0u) return 1;
    if (!xc_buf_reserve(dst, n)) return 0;
    size_t i = 0u;
    uint8_t quote = 0u;
    while (i < n) {
        uint8_t c = src[i];
        if (quote != 0u) {
            if (!xc_buf_putc(dst, c)) return 0;
            if (c == '\\' && i + 1u < n) {
                i++;
                if (!xc_buf_putc(dst, src[i])) return 0;
            } else if (c == quote) {
                quote = 0u;
            }
            i++;
            continue;
        }
        if (c == '"' || c == '\'') {
            quote = c;
            if (!xc_buf_putc(dst, c)) return 0;
            i++;
            continue;
        }
        if (c == '/' && i + 1u < n && src[i + 1u] == '*') {
            i += 2u;
            while (i + 1u < n && !(src[i] == '*' && src[i + 1u] == '/')) i++;
            i = (i + 1u < n) ? (i + 2u) : n;
            if (!xc_buf_putc(dst, ' ')) return 0;
            continue;
        }
        if (!xc_buf_putc(dst, c)) return 0;
        i++;
    }
    return 1;
}

static void xc_compute_spec(const uint8_t *s, size_t off, size_t len, uint32_t *ids_out, uint32_t *cls_out, uint32_t *tag_out) {
    uint32_t ids = 0u, cls = 0u, tags = 0u;
    size_t i = off;
    size_t end = off + len;
    while (i < end) {
        uint8_t c = s[i];
        if (c == '#') {
            i++;
            if (i < end && xc_is_ident(s[i])) {
                ids++;
                while (i < end && xc_is_ident(s[i])) i++;
            }
        } else if (c == '.') {
            i++;
            if (i < end && xc_is_ident(s[i])) {
                cls++;
                while (i < end && xc_is_ident(s[i])) i++;
            }
        } else if (c == '[') {
            cls++;
            i++;
            while (i < end && s[i] != ']') i++;
            if (i < end) i++;
        } else if (c == ':') {
            int is_pseudo_el = 0;
            i++;
            if (i < end && s[i] == ':') { is_pseudo_el = 1; i++; }
            if (i < end && xc_is_ident(s[i])) {
                if (is_pseudo_el) tags++; else cls++;
                while (i < end && xc_is_ident(s[i])) i++;
            }
        } else if (c == '*') {
            i++;
        } else if (xc_is_ident(c)) {
            tags++;
            while (i < end && xc_is_ident(s[i])) i++;
        } else {
            i++;
        }
    }
    if (ids > 255u) ids = 255u;
    if (cls > 255u) cls = 255u;
    if (tags > 255u) tags = 255u;
    *ids_out = ids;
    *cls_out = cls;
    *tag_out = tags;
}

static uint32_t xc_pack_spec(uint32_t ids, uint32_t cls, uint32_t tags) {
    return (ids << 16) | (cls << 8) | tags;
}

static int xc_eq_ci(const uint8_t *a, size_t alen, const uint8_t *b, size_t blen) {
    if (alen != blen) return 0;
    for (size_t i = 0u; i < alen; i++) {
        if (xc_lower(a[i]) != xc_lower(b[i])) return 0;
    }
    return 1;
}

static int xc_has_class(const uint8_t *classes, size_t cls_n, const uint8_t *want, size_t want_n) {
    if (!classes || cls_n == 0u || want_n == 0u) return 0;
    size_t i = 0u;
    while (i < cls_n) {
        while (i < cls_n && xc_is_space(classes[i])) i++;
        size_t start = i;
        while (i < cls_n && !xc_is_space(classes[i])) i++;
        if (i > start && (i - start) == want_n && memcmp(classes + start, want, want_n) == 0) {
            return 1;
        }
    }
    return 0;
}

/* Matches rightmost simple/compound selector against (tag, id, classes). */
static int xc_selector_matches(
    const uint8_t *sel, size_t sel_len,
    const uint8_t *tag, size_t tag_n,
    const uint8_t *elem_id, size_t id_n,
    const uint8_t *classes, size_t cls_n
) {
    size_t off = 0u;
    size_t len = sel_len;
    xc_trim(sel, &off, &len);
    if (len == 0u) return 0;

    /* Find start of rightmost compound selector (after whitespace, >, +, ~). */
    size_t end = off + len;
    size_t start = end;
    int bracket = 0;
    while (start > off) {
        uint8_t c = sel[start - 1u];
        if (c == ']') bracket++;
        else if (c == '[' && bracket > 0) bracket--;
        if (bracket == 0 && (xc_is_space(c) || c == '>' || c == '+' || c == '~')) {
            break;
        }
        start--;
    }
    if (start >= end) return 0;

    int matched_any = 0;
    size_t i = start;
    while (i < end) {
        uint8_t c = sel[i];
        if (c == '*') {
            matched_any = 1;
            i++;
        } else if (c == '#') {
            i++;
            size_t tok_s = i;
            while (i < end && xc_is_ident(sel[i])) i++;
            size_t tok_l = i - tok_s;
            if (tok_l == 0u || !elem_id || id_n != tok_l || memcmp(elem_id, sel + tok_s, tok_l) != 0) {
                return 0;
            }
            matched_any = 1;
        } else if (c == '.') {
            i++;
            size_t tok_s = i;
            while (i < end && xc_is_ident(sel[i])) i++;
            size_t tok_l = i - tok_s;
            if (tok_l == 0u || !xc_has_class(classes, cls_n, sel + tok_s, tok_l)) {
                return 0;
            }
            matched_any = 1;
        } else if (c == ':') {
            /* Pseudo-classes/elements are ignored for simple element matching. */
            i++;
            if (i < end && sel[i] == ':') i++;
            while (i < end && xc_is_ident(sel[i])) i++;
            if (i < end && sel[i] == '(') {
                int pd = 1;
                i++;
                while (i < end && pd > 0) {
                    if (sel[i] == '(') pd++;
                    else if (sel[i] == ')') pd--;
                    i++;
                }
            }
        } else if (c == '[') {
            i++;
            while (i < end && sel[i] != ']') i++;
            if (i < end) i++;
            matched_any = 1;
        } else if (xc_is_ident(c)) {
            size_t tok_s = i;
            while (i < end && xc_is_ident(sel[i])) i++;
            size_t tok_l = i - tok_s;
            if (!tag || !xc_eq_ci(tag, tag_n, sel + tok_s, tok_l)) {
                return 0;
            }
            matched_any = 1;
        } else {
            return 0;
        }
    }
    return matched_any;
}

static size_t xc_find_matching_brace(const uint8_t *s, size_t n, size_t open_pos) {
    size_t i = open_pos + 1u;
    size_t depth = 1u;
    uint8_t quote = 0u;
    while (i < n && depth > 0u) {
        uint8_t c = s[i];
        if (quote != 0u) {
            if (c == '\\' && i + 1u < n) { i += 2u; continue; }
            if (c == quote) quote = 0u;
        } else if (c == '"' || c == '\'') {
            quote = c;
        } else if (c == '{') {
            depth++;
            if (depth > XC_MAX_DEPTH) return n;
        } else if (c == '}') {
            depth--;
            if (depth == 0u) return i;
        }
        i++;
    }
    return n;
}

typedef struct {
    xc_rule *rules;
    size_t n_rules;
    size_t cap_rules;
    xc_decl *decls;
    size_t n_decls;
    size_t cap_decls;
    size_t next_order;
} xc_sheet;

static int xc_add_decl(xc_sheet *sh, size_t prop_off, size_t prop_len, size_t val_off, size_t val_len, uint32_t spec, uint8_t important) {
    if (sh->n_decls >= XC_MAX_DECLS) return 0;
    if (sh->n_decls == sh->cap_decls) {
        size_t cap = sh->cap_decls ? sh->cap_decls * 2u : 64u;
        if (cap > XC_MAX_DECLS) cap = XC_MAX_DECLS;
        xc_decl *nd = (xc_decl *)realloc(sh->decls, cap * sizeof(xc_decl));
        if (!nd) return 0;
        sh->decls = nd;
        sh->cap_decls = cap;
    }
    xc_decl *d = &sh->decls[sh->n_decls++];
    d->prop_off = prop_off;
    d->prop_len = prop_len;
    d->val_off = val_off;
    d->val_len = val_len;
    d->spec = spec;
    d->order = sh->next_order++;
    d->important = important;
    return 1;
}

static int xc_add_rule(xc_sheet *sh, size_t sel_off, size_t sel_len, uint32_t spec, size_t decl_start, size_t decl_count) {
    if (sh->n_rules >= XC_MAX_RULES) return 0;
    if (sh->n_rules == sh->cap_rules) {
        size_t cap = sh->cap_rules ? sh->cap_rules * 2u : 32u;
        if (cap > XC_MAX_RULES) cap = XC_MAX_RULES;
        xc_rule *nr = (xc_rule *)realloc(sh->rules, cap * sizeof(xc_rule));
        if (!nr) return 0;
        sh->rules = nr;
        sh->cap_rules = cap;
    }
    xc_rule *r = &sh->rules[sh->n_rules++];
    r->sel_off = sel_off;
    r->sel_len = sel_len;
    r->spec = spec;
    r->order = sh->n_rules - 1u;
    r->decl_start = decl_start;
    r->decl_count = decl_count;
    return 1;
}

static void xc_parse_declarations(const uint8_t *s, size_t start, size_t end, uint32_t spec, xc_sheet *sh) {
    size_t i = start;
    while (i < end) {
        size_t item_s = i;
        uint8_t quote = 0u;
        int paren = 0;
        while (i < end) {
            uint8_t c = s[i];
            if (quote != 0u) {
                if (c == '\\' && i + 1u < end) { i += 2u; continue; }
                if (c == quote) quote = 0u;
            } else if (c == '"' || c == '\'') {
                quote = c;
            } else if (c == '(') {
                paren++;
            } else if (c == ')' && paren > 0) {
                paren--;
            } else if (c == ';' && paren == 0) {
                break;
            }
            i++;
        }
        size_t item_e = i;
        if (i < end && s[i] == ';') i++;

        size_t colon = item_s;
        while (colon < item_e && s[colon] != ':') colon++;
        if (colon >= item_e) continue;

        size_t p_off = item_s;
        size_t p_len = colon - item_s;
        xc_trim(s, &p_off, &p_len);

        size_t v_off = colon + 1u;
        size_t v_len = item_e - (colon + 1u);
        xc_trim(s, &v_off, &v_len);

        if (p_len == 0u || v_len == 0u) continue;

        uint8_t important = 0u;
        if (v_len >= 10u) {
            const uint8_t *tail = s + v_off + v_len - 9u;
            if (xc_eq_ci(tail, 9u, (const uint8_t *)"important", 9u)) {
                size_t bang = v_off + v_len - 9u;
                while (bang > v_off && xc_is_space(s[bang - 1u])) bang--;
                if (bang > v_off && s[bang - 1u] == '!') {
                    important = 1u;
                    v_len = (bang - 1u) - v_off;
                    xc_trim(s, &v_off, &v_len);
                }
            }
        }
        if (v_len == 0u) continue;
        if (!xc_add_decl(sh, p_off, p_len, v_off, v_len, spec, important)) return;
    }
}

static int xc_parse_sheet(const uint8_t *s, size_t n, xc_sheet *sh) {
    memset(sh, 0, sizeof(*sh));
    size_t i = 0u;
    while (i < n) {
        while (i < n && xc_is_space(s[i])) i++;
        if (i >= n) break;

        if (s[i] == '@') {
            /* Skip at-rule statement (@import ...;) or block (@media {...}). */
            uint8_t quote = 0u;
            while (i < n) {
                uint8_t c = s[i];
                if (quote != 0u) {
                    if (c == '\\' && i + 1u < n) { i += 2u; continue; }
                    if (c == quote) quote = 0u;
                    i++;
                    continue;
                }
                if (c == '"' || c == '\'') { quote = c; i++; continue; }
                if (c == ';') { i++; break; }
                if (c == '{') {
                    size_t close = xc_find_matching_brace(s, n, i);
                    i = (close < n) ? (close + 1u) : n;
                    break;
                }
                i++;
            }
            continue;
        }

        size_t sel_start = i;
        while (i < n && s[i] != '{' && s[i] != '}') i++;
        if (i >= n) break;
        if (s[i] == '}') { i++; continue; }

        size_t sel_end = i;
        size_t body_open = i;
        size_t body_close = xc_find_matching_brace(s, n, body_open);
        if (body_close >= n) break;

        /* Split comma-separated selector list. */
        size_t p = sel_start;
        while (p < sel_end) {
            size_t part_s = p;
            int paren = 0;
            int brk = 0;
            while (p < sel_end) {
                uint8_t c = s[p];
                if (c == '(') paren++;
                else if (c == ')' && paren > 0) paren--;
                else if (c == '[') brk++;
                else if (c == ']' && brk > 0) brk--;
                else if (c == ',' && paren == 0 && brk == 0) break;
                p++;
            }
            size_t part_e = p;
            if (p < sel_end && s[p] == ',') p++;

            size_t so = part_s;
            size_t sl = part_e - part_s;
            xc_trim(s, &so, &sl);
            if (sl == 0u) continue;

            uint32_t ids = 0u, cls = 0u, tags = 0u;
            xc_compute_spec(s, so, sl, &ids, &cls, &tags);
            uint32_t spec = xc_pack_spec(ids, cls, tags);

            size_t d_start = sh->n_decls;
            xc_parse_declarations(s, body_open + 1u, body_close, spec, sh);
            size_t d_count = sh->n_decls - d_start;
            if (!xc_add_rule(sh, so, sl, spec, d_start, d_count)) {
                return 0;
            }
        }
        i = body_close + 1u;
    }
    return 1;
}

static void xc_sheet_free(xc_sheet *sh) {
    free(sh->rules);
    free(sh->decls);
    memset(sh, 0, sizeof(*sh));
}

XENO_KERNEL_API size_t xl_css_rule_count(const uint8_t *css, size_t n) {
    if (!css || n == 0u || n > XC_MAX_INPUT) return 0u;
    xc_buf clean;
    if (!xc_strip_comments(css, n, &clean)) { free(clean.p); return 0u; }
    xc_sheet sh;
    xc_parse_sheet(clean.p, clean.n, &sh);
    size_t count = sh.n_rules;
    xc_sheet_free(&sh);
    free(clean.p);
    return count;
}

XENO_KERNEL_API size_t xl_css_parse_rules(const uint8_t *css, size_t n, uint8_t *out, size_t out_cap) {
    if (!css || !out || n == 0u || out_cap == 0u || n > XC_MAX_INPUT) return 0u;
    xc_buf clean;
    if (!xc_strip_comments(css, n, &clean)) { free(clean.p); return 0u; }
    xc_sheet sh;
    if (!xc_parse_sheet(clean.p, clean.n, &sh)) {
        xc_sheet_free(&sh);
        free(clean.p);
        return 0u;
    }

    xc_buf dump = {NULL, 0u, 0u};
    int ok = 1;
    for (size_t i = 0u; i < sh.n_rules && ok; i++) {
        const xc_rule *r = &sh.rules[i];
        uint32_t ids = (r->spec >> 16) & 0xFFu;
        uint32_t cls = (r->spec >> 8) & 0xFFu;
        uint32_t tags = r->spec & 0xFFu;
        ok = ok && xc_buf_put(&dump, clean.p + r->sel_off, r->sel_len);
        ok = ok && xc_buf_put(&dump, " [spec=", 7u);
        ok = ok && xc_put_uint(&dump, ids);
        ok = ok && xc_buf_putc(&dump, ',');
        ok = ok && xc_put_uint(&dump, cls);
        ok = ok && xc_buf_putc(&dump, ',');
        ok = ok && xc_put_uint(&dump, tags);
        ok = ok && xc_buf_put(&dump, "] {", 3u);
        for (size_t j = 0u; j < r->decl_count && ok; j++) {
            const xc_decl *d = &sh.decls[r->decl_start + j];
            ok = ok && xc_buf_putc(&dump, ' ');
            ok = ok && xc_buf_put(&dump, clean.p + d->prop_off, d->prop_len);
            ok = ok && xc_buf_put(&dump, ": ", 2u);
            ok = ok && xc_buf_put(&dump, clean.p + d->val_off, d->val_len);
            if (d->important) ok = ok && xc_buf_put(&dump, " !important", 11u);
            ok = ok && xc_buf_putc(&dump, ';');
        }
        ok = ok && xc_buf_put(&dump, " }\n", 3u);
    }

    size_t written = 0u;
    if (ok && dump.n <= out_cap) {
        if (dump.n > 0u) memcpy(out, dump.p, dump.n);
        written = dump.n;
    }
    free(dump.p);
    xc_sheet_free(&sh);
    free(clean.p);
    return written;
}

static int xc_decl_beats(const xc_decl *cand, const xc_decl *cur) {
    if (cand->important != cur->important) return cand->important > cur->important;
    if (cand->spec != cur->spec) return cand->spec > cur->spec;
    return cand->order >= cur->order;
}

XENO_KERNEL_API size_t xl_css_match_style(
    const uint8_t *css,
    size_t css_n,
    const uint8_t *tag,
    size_t tag_n,
    const uint8_t *elem_id,
    size_t id_n,
    const uint8_t *classes,
    size_t cls_n,
    uint8_t *out,
    size_t out_cap
) {
    if (!css || !out || css_n == 0u || out_cap == 0u || css_n > XC_MAX_INPUT) return 0u;
    xc_buf clean;
    if (!xc_strip_comments(css, css_n, &clean)) { free(clean.p); return 0u; }
    xc_sheet sh;
    if (!xc_parse_sheet(clean.p, clean.n, &sh)) {
        xc_sheet_free(&sh);
        free(clean.p);
        return 0u;
    }

    xc_decl *winners = NULL;
    size_t n_win = 0u;
    size_t cap_win = 0u;

    for (size_t i = 0u; i < sh.n_rules; i++) {
        const xc_rule *r = &sh.rules[i];
        if (!xc_selector_matches(clean.p + r->sel_off, r->sel_len, tag, tag_n, elem_id, id_n, classes, cls_n)) {
            continue;
        }
        for (size_t j = 0u; j < r->decl_count; j++) {
            const xc_decl *d = &sh.decls[r->decl_start + j];
            size_t found = SIZE_MAX;
            for (size_t k = 0u; k < n_win; k++) {
                if (xc_eq_ci(clean.p + winners[k].prop_off, winners[k].prop_len,
                             clean.p + d->prop_off, d->prop_len)) {
                    found = k;
                    break;
                }
            }
            if (found != SIZE_MAX) {
                if (xc_decl_beats(d, &winners[found])) {
                    winners[found] = *d;
                }
            } else {
                if (n_win == cap_win) {
                    size_t ncap = cap_win ? cap_win * 2u : 16u;
                    xc_decl *nw = (xc_decl *)realloc(winners, ncap * sizeof(xc_decl));
                    if (!nw) {
                        free(winners);
                        xc_sheet_free(&sh);
                        free(clean.p);
                        return 0u;
                    }
                    winners = nw;
                    cap_win = ncap;
                }
                winners[n_win++] = *d;
            }
        }
    }

    xc_buf dump = {NULL, 0u, 0u};
    int ok = 1;
    for (size_t k = 0u; k < n_win && ok; k++) {
        ok = ok && xc_buf_put(&dump, clean.p + winners[k].prop_off, winners[k].prop_len);
        ok = ok && xc_buf_put(&dump, ": ", 2u);
        ok = ok && xc_buf_put(&dump, clean.p + winners[k].val_off, winners[k].val_len);
        ok = ok && xc_buf_putc(&dump, '\n');
    }

    size_t written = 0u;
    if (ok && dump.n <= out_cap) {
        if (dump.n > 0u) memcpy(out, dump.p, dump.n);
        written = dump.n;
    }
    free(dump.p);
    free(winners);
    xc_sheet_free(&sh);
    free(clean.p);
    return written;
}
