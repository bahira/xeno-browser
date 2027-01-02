/* =========================================================================
 * XL-Engine P1/P3 — CSS parser, custom properties, color & cascade matcher
 * (pure ISO C99, zero external dependencies)
 *
 *   - Strips CSS block comments safely (including unterminated comments)
 *   - Skips @import ...; and nested @media/@keyframes/{...} blocks gracefully
 *   - Parses comma-separated selectors with tag, #id, .class, *, :root
 *   - Computes CSS specificity (ids, classes, tags)
 *   - Supports !important and source-order tie-breaking
 *   - Custom properties (--var: val;) & bounded var(--name, fallback)
 *     resolution with cycle detection (max depth 8, max 64 expansions)
 *   - Color parsing: #rgb, #rrggbb, #rrggbbaa, rgb(), rgba(), named colors
 *   - margin / padding 1-to-4-value shorthand expansion + em/rem -> px (16px)
 *   - xl_css_extract_vars() & xl_css_merge_inline()
 *   - Strictly bounded: no recursion, no unchecked allocs, 0 on overflow/NULL
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "xeno_kernels.h"

#define XC_MAX_INPUT      (8u * 1024u * 1024u)
#define XC_MAX_RULES      16384u
#define XC_MAX_DECLS      65536u
#define XC_MAX_DEPTH      64u
#define XC_MAX_VARS       256u
#define XC_MAX_VAR_DEPTH  8u
#define XC_MAX_VAR_STEPS  64u
#define XC_MAX_VAL_OUT    4096u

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

typedef struct {
    const uint8_t *name;
    size_t name_len;
    const uint8_t *val;
    size_t val_len;
    uint32_t spec;
    size_t order;
    uint8_t important;
    uint8_t from_root;
} xc_var;

typedef struct {
    xc_var items[XC_MAX_VARS];
    size_t count;
} xc_varmap;

typedef struct {
    uint8_t *prop;
    size_t prop_len;
    uint8_t *val;
    size_t val_len;
    uint32_t spec;
    size_t order;
    uint8_t important;
} xc_owned_decl;

typedef struct {
    xc_owned_decl *items;
    size_t n;
    size_t cap;
} xc_decl_list;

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

static int xc_eq_ci(const uint8_t *a, size_t alen, const uint8_t *b, size_t blen) {
    if (alen != blen) return 0;
    for (size_t i = 0u; i < alen; i++) {
        if (xc_lower(a[i]) != xc_lower(b[i])) return 0;
    }
    return 1;
}

static int xc_eq_ci_s(const uint8_t *a, size_t alen, const char *b) {
    return xc_eq_ci(a, alen, (const uint8_t *)b, strlen(b));
}

static int xc_is_custom_prop(const uint8_t *p, size_t n) {
    return n >= 3u && p[0] == '-' && p[1] == '-';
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

static int xc_is_root_selector(const uint8_t *sel, size_t sel_len) {
    size_t off = 0u;
    size_t len = sel_len;
    xc_trim(sel, &off, &len);
    return xc_eq_ci_s(sel + off, len, ":root");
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

    if (xc_eq_ci_s(sel + off, len, ":root")) {
        return (tag && xc_eq_ci_s(tag, tag_n, "html")) ? 1 : 0;
    }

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
            if (xc_eq_ci_s(tail, 9u, "important")) {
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

/* ---------- Color parser (exported via XENO_KERNEL_API) ---------- */

static int xc_hex_val(uint8_t c) {
    if (c >= '0' && c <= '9') return (int)(c - '0');
    if (c >= 'a' && c <= 'f') return (int)(c - 'a' + 10);
    if (c >= 'A' && c <= 'F') return (int)(c - 'A' + 10);
    return -1;
}

static int xc_parse_number(const uint8_t *s, size_t n, size_t *pos_io, double *val_out) {
    size_t pos = *pos_io;
    while (pos < n && xc_is_space(s[pos])) pos++;
    if (pos >= n) return 0;

    int neg = 0;
    if (s[pos] == '-') { neg = 1; pos++; }
    else if (s[pos] == '+') { pos++; }

    double v = 0.0;
    int got = 0;
    while (pos < n && s[pos] >= '0' && s[pos] <= '9') {
        if (v < 1e9) v = v * 10.0 + (double)(s[pos] - '0');
        pos++;
        got = 1;
    }
    if (pos < n && s[pos] == '.') {
        pos++;
        double frac = 0.1;
        while (pos < n && s[pos] >= '0' && s[pos] <= '9') {
            if (frac >= 1e-9) {
                v += (double)(s[pos] - '0') * frac;
                frac *= 0.1;
            }
            pos++;
            got = 1;
        }
    }
    if (!got) return 0;
    *val_out = neg ? -v : v;
    *pos_io = pos;
    return 1;
}

XENO_KERNEL_API int xl_css_parse_color(const uint8_t *s, size_t n, uint32_t *out) {
    if (!s || !out || n == 0u) return 0;
    size_t off = 0u, len = n;
    xc_trim(s, &off, &len);
    s += off;
    n = len;
    if (n == 0u) return 0;

    if (s[0] == '#') {
        const uint8_t *h = s + 1u;
        size_t hn = n - 1u;
        if (hn == 3u) {
            int r = xc_hex_val(h[0]), g = xc_hex_val(h[1]), b = xc_hex_val(h[2]);
            if (r < 0 || g < 0 || b < 0) return 0;
            *out = 0xFF000000u | ((uint32_t)(r * 17) << 16) | ((uint32_t)(g * 17) << 8) | (uint32_t)(b * 17);
            return 1;
        }
        if (hn == 4u) {
            int r = xc_hex_val(h[0]), g = xc_hex_val(h[1]), b = xc_hex_val(h[2]), a = xc_hex_val(h[3]);
            if (r < 0 || g < 0 || b < 0 || a < 0) return 0;
            *out = ((uint32_t)(a * 17) << 24) | ((uint32_t)(r * 17) << 16) | ((uint32_t)(g * 17) << 8) | (uint32_t)(b * 17);
            return 1;
        }
        if (hn == 6u) {
            int v[6];
            for (size_t i = 0u; i < 6u; i++) {
                v[i] = xc_hex_val(h[i]);
                if (v[i] < 0) return 0;
            }
            uint32_t r = (uint32_t)(v[0] * 16 + v[1]);
            uint32_t g = (uint32_t)(v[2] * 16 + v[3]);
            uint32_t b = (uint32_t)(v[4] * 16 + v[5]);
            *out = 0xFF000000u | (r << 16) | (g << 8) | b;
            return 1;
        }
        if (hn == 8u) {
            int v[8];
            for (size_t i = 0u; i < 8u; i++) {
                v[i] = xc_hex_val(h[i]);
                if (v[i] < 0) return 0;
            }
            uint32_t r = (uint32_t)(v[0] * 16 + v[1]);
            uint32_t g = (uint32_t)(v[2] * 16 + v[3]);
            uint32_t b = (uint32_t)(v[4] * 16 + v[5]);
            uint32_t a = (uint32_t)(v[6] * 16 + v[7]);
            *out = (a << 24) | (r << 16) | (g << 8) | b;
            return 1;
        }
        return 0;
    }

    int is_rgba = (n > 5u && xc_eq_ci_s(s, 5u, "rgba("));
    int is_rgb = (!is_rgba && n > 4u && xc_eq_ci_s(s, 4u, "rgb("));
    if (is_rgb || is_rgba) {
        size_t pos = is_rgba ? 5u : 4u;
        uint32_t rgb[3] = {0u, 0u, 0u};
        for (int c = 0; c < 3; c++) {
            double dv = 0.0;
            if (!xc_parse_number(s, n, &pos, &dv)) return 0;
            if (pos < n && s[pos] == '%') {
                dv = dv * 2.55;
                pos++;
            }
            if (dv < 0.0) dv = 0.0;
            if (dv > 255.0) dv = 255.0;
            rgb[c] = (uint32_t)(dv + 0.5);
            if (rgb[c] > 255u) rgb[c] = 255u;
            while (pos < n && xc_is_space(s[pos])) pos++;
            if (c < 2) {
                if (pos < n && s[pos] == ',') pos++;
                else return 0;
            }
        }
        uint32_t a = 255u;
        if (is_rgba || (pos < n && (s[pos] == ',' || s[pos] == '/'))) {
            if (pos < n && (s[pos] == ',' || s[pos] == '/')) {
                pos++;
                double da = 1.0;
                if (!xc_parse_number(s, n, &pos, &da)) return 0;
                if (pos < n && s[pos] == '%') {
                    da = da / 100.0;
                    pos++;
                }
                if (da < 0.0) da = 0.0;
                if (da > 1.0) da = 1.0;
                a = (uint32_t)(da * 255.0 + 0.5);
                if (a > 255u) a = 255u;
            } else if (is_rgba) {
                return 0;
            }
        }
        while (pos < n && xc_is_space(s[pos])) pos++;
        if (pos >= n || s[pos] != ')') return 0;
        pos++;
        while (pos < n && xc_is_space(s[pos])) pos++;
        if (pos != n) return 0;
        *out = (a << 24) | (rgb[0] << 16) | (rgb[1] << 8) | rgb[2];
        return 1;
    }

    if (xc_eq_ci_s(s, n, "black"))       { *out = 0xFF000000u; return 1; }
    if (xc_eq_ci_s(s, n, "white"))       { *out = 0xFFFFFFFFu; return 1; }
    if (xc_eq_ci_s(s, n, "red"))         { *out = 0xFFEF4444u; return 1; }
    if (xc_eq_ci_s(s, n, "green"))       { *out = 0xFF22C55Eu; return 1; }
    if (xc_eq_ci_s(s, n, "blue"))        { *out = 0xFF3B82F6u; return 1; }
    if (xc_eq_ci_s(s, n, "gold"))        { *out = 0xFFF2C97Du; return 1; }
    if (xc_eq_ci_s(s, n, "brass"))       { *out = 0xFFF2C97Du; return 1; }
    if (xc_eq_ci_s(s, n, "cyan"))        { *out = 0xFF38BDF8u; return 1; }
    if (xc_eq_ci_s(s, n, "emerald"))     { *out = 0xFF34D399u; return 1; }
    if (xc_eq_ci_s(s, n, "rose"))        { *out = 0xFFF43F5Eu; return 1; }
    if (xc_eq_ci_s(s, n, "violet"))      { *out = 0xFFA78BFAu; return 1; }
    if (xc_eq_ci_s(s, n, "gray") || xc_eq_ci_s(s, n, "grey")) { *out = 0xFF6B7280u; return 1; }
    if (xc_eq_ci_s(s, n, "transparent")) { *out = 0x00000000u; return 1; }
    return 0;
}

/* ---------- Custom property map & bounded var() resolution ---------- */

static void xc_varmap_set(
    xc_varmap *vm,
    const uint8_t *name, size_t name_len,
    const uint8_t *val, size_t val_len,
    uint32_t spec, size_t order, uint8_t important, uint8_t from_root
) {
    for (size_t i = 0u; i < vm->count; i++) {
        if (vm->items[i].name_len == name_len && memcmp(vm->items[i].name, name, name_len) == 0) {
            xc_var *cur = &vm->items[i];
            int beats = 0;
            if (important != cur->important) beats = important > cur->important;
            else if (from_root != cur->from_root) beats = (from_root == 0u);
            else if (spec != cur->spec) beats = spec > cur->spec;
            else beats = order >= cur->order;
            if (beats) {
                cur->val = val;
                cur->val_len = val_len;
                cur->spec = spec;
                cur->order = order;
                cur->important = important;
                cur->from_root = from_root;
            }
            return;
        }
    }
    if (vm->count < XC_MAX_VARS) {
        xc_var *v = &vm->items[vm->count++];
        v->name = name;
        v->name_len = name_len;
        v->val = val;
        v->val_len = val_len;
        v->spec = spec;
        v->order = order;
        v->important = important;
        v->from_root = from_root;
    }
}

static size_t xc_varmap_find(const xc_varmap *vm, const uint8_t *name, size_t name_len) {
    for (size_t i = 0u; i < vm->count; i++) {
        if (vm->items[i].name_len == name_len && memcmp(vm->items[i].name, name, name_len) == 0) {
            return i;
        }
    }
    return SIZE_MAX;
}

typedef struct {
    const uint8_t *src;
    size_t len;
    size_t pos;
    size_t active_var;  /* SIZE_MAX if none */
    const uint8_t *fb_src;
    size_t fb_len;
    size_t out_mark;
    uint8_t has_fb;
} xc_var_frame;

/* Iterative bounded var(--name, fallback) resolver (zero recursion, cycle-safe) */
static int xc_resolve_vars(
    const xc_varmap *vm,
    const uint8_t *in, size_t in_len,
    xc_buf *out
) {
    out->n = 0u;
    if (in_len == 0u) return 1;

    xc_var_frame stack[XC_MAX_VAR_DEPTH + 1u];
    size_t sp = 1u;
    stack[0].src = in;
    stack[0].len = in_len;
    stack[0].pos = 0u;
    stack[0].active_var = SIZE_MAX;
    stack[0].fb_src = NULL;
    stack[0].fb_len = 0u;
    stack[0].out_mark = 0u;
    stack[0].has_fb = 0u;

    size_t steps = 0u;

    while (sp > 0u) {
        xc_var_frame *fr = &stack[sp - 1u];
        if (fr->pos >= fr->len) {
            sp--;
            continue;
        }

        const uint8_t *s = fr->src;
        size_t n = fr->len;
        size_t i = fr->pos;

        if (i + 4u <= n && xc_eq_ci_s(s + i, 4u, "var(") &&
            (i == 0u || !xc_is_ident(s[i - 1u]))) {
            /* Find matching closing paren */
            size_t j = i + 4u;
            int pd = 1;
            size_t comma = SIZE_MAX;
            while (j < n && pd > 0) {
                uint8_t ch = s[j];
                if (ch == '(') pd++;
                else if (ch == ')') {
                    pd--;
                    if (pd == 0) break;
                } else if (ch == ',' && pd == 1 && comma == SIZE_MAX) {
                    comma = j;
                }
                j++;
            }
            if (pd == 0) {
                size_t close_pos = j;
                size_t name_off = i + 4u;
                size_t name_len = ((comma != SIZE_MAX) ? comma : close_pos) - name_off;
                xc_trim(s, &name_off, &name_len);

                int has_fb = (comma != SIZE_MAX);
                size_t fb_off = has_fb ? (comma + 1u) : 0u;
                size_t fb_len = has_fb ? (close_pos - (comma + 1u)) : 0u;
                if (has_fb) xc_trim(s, &fb_off, &fb_len);

                fr->pos = close_pos + 1u;

                if (steps < XC_MAX_VAR_STEPS && sp <= XC_MAX_VAR_DEPTH &&
                    xc_is_custom_prop(s + name_off, name_len)) {
                    steps++;
                    size_t idx = xc_varmap_find(vm, s + name_off, name_len);
                    int in_cycle = 0;
                    if (idx != SIZE_MAX) {
                        for (size_t k = 0u; k < sp; k++) {
                            if (stack[k].active_var == idx) {
                                in_cycle = 1;
                                break;
                            }
                        }
                    }
                    if (idx != SIZE_MAX && !in_cycle) {
                        stack[sp].src = vm->items[idx].val;
                        stack[sp].len = vm->items[idx].val_len;
                        stack[sp].pos = 0u;
                        stack[sp].active_var = idx;
                        stack[sp].fb_src = (has_fb && fb_len > 0u) ? (s + fb_off) : NULL;
                        stack[sp].fb_len = (has_fb && fb_len > 0u) ? fb_len : 0u;
                        stack[sp].out_mark = out->n;
                        stack[sp].has_fb = (has_fb && fb_len > 0u) ? 1u : 0u;
                        sp++;
                        continue;
                    }
                    if (in_cycle) {
                        if (has_fb && fb_len > 0u) {
                            stack[sp].src = s + fb_off;
                            stack[sp].len = fb_len;
                            stack[sp].pos = 0u;
                            stack[sp].active_var = SIZE_MAX;
                            stack[sp].fb_src = NULL;
                            stack[sp].fb_len = 0u;
                            stack[sp].out_mark = out->n;
                            stack[sp].has_fb = 0u;
                            sp++;
                        } else {
                            /* Unwind to nearest enclosing frame with a fallback */
                            while (sp > 1u) {
                                xc_var_frame *top = &stack[sp - 1u];
                                if (top->has_fb && top->fb_len > 0u) {
                                    out->n = top->out_mark;
                                    top->src = top->fb_src;
                                    top->len = top->fb_len;
                                    top->pos = 0u;
                                    top->active_var = SIZE_MAX;
                                    top->fb_src = NULL;
                                    top->fb_len = 0u;
                                    top->has_fb = 0u;
                                    break;
                                }
                                sp--;
                            }
                        }
                        continue;
                    }
                    if (has_fb && fb_len > 0u) {
                        stack[sp].src = s + fb_off;
                        stack[sp].len = fb_len;
                        stack[sp].pos = 0u;
                        stack[sp].active_var = SIZE_MAX;
                        stack[sp].fb_src = NULL;
                        stack[sp].fb_len = 0u;
                        stack[sp].out_mark = out->n;
                        stack[sp].has_fb = 0u;
                        sp++;
                        continue;
                    }
                } else if (has_fb && fb_len > 0u && out->n + fb_len <= XC_MAX_VAL_OUT) {
                    if (!xc_buf_put(out, s + fb_off, fb_len)) return 0;
                }
                continue;
            }
        }

        if (out->n >= XC_MAX_VAL_OUT) return 1;
        if (!xc_buf_putc(out, s[i])) return 0;
        fr->pos = i + 1u;
    }
    return 1;
}

/* ---------- Length normalization (em/rem -> px at 16px root) ---------- */

static int xc_format_px(double px, uint8_t *dst, size_t dst_cap, size_t *len_out) {
    if (px != px || px > 1e6 || px < -1e6) return 0;
    char tmp[32];
    size_t pos = 0u;
    if (px < 0.0) {
        tmp[pos++] = '-';
        px = -px;
    }
    /* Round to nearest 0.01 */
    uint64_t scaled = (uint64_t)(px * 100.0 + 0.5);
    uint64_t ipart = scaled / 100u;
    uint64_t fpart = scaled % 100u;

    char num[24];
    size_t nlen = 0u;
    if (ipart == 0u) {
        num[nlen++] = '0';
    } else {
        while (ipart > 0u && nlen < sizeof(num)) {
            num[nlen++] = (char)('0' + (ipart % 10u));
            ipart /= 10u;
        }
        for (size_t i = 0u; i < nlen / 2u; i++) {
            char t = num[i]; num[i] = num[nlen - 1u - i]; num[nlen - 1u - i] = t;
        }
    }
    for (size_t i = 0u; i < nlen && pos < sizeof(tmp) - 6u; i++) tmp[pos++] = num[i];
    if (fpart > 0u) {
        tmp[pos++] = '.';
        tmp[pos++] = (char)('0' + (fpart / 10u));
        if (fpart % 10u != 0u) tmp[pos++] = (char)('0' + (fpart % 10u));
    }
    tmp[pos++] = 'p';
    tmp[pos++] = 'x';
    if (pos > dst_cap) return 0;
    memcpy(dst, tmp, pos);
    *len_out = pos;
    return 1;
}

/* Converts single token like 1.5rem or 2em -> 24px / 32px; returns 1 if converted */
static int xc_convert_em_token(const uint8_t *tok, size_t len, uint8_t *dst, size_t dst_cap, size_t *out_len) {
    size_t pos = 0u;
    double v = 0.0;
    if (!xc_parse_number(tok, len, &pos, &v)) return 0;
    size_t unit_len = len - pos;
    if (xc_eq_ci_s(tok + pos, unit_len, "em") || xc_eq_ci_s(tok + pos, unit_len, "rem")) {
        return xc_format_px(v * 16.0, dst, dst_cap, out_len);
    }
    return 0;
}

static int xc_normalize_units(const uint8_t *in, size_t in_len, xc_buf *out) {
    out->n = 0u;
    size_t i = 0u;
    while (i < in_len) {
        if (xc_is_space(in[i])) {
            while (i < in_len && xc_is_space(in[i])) i++;
            if (out->n > 0u && i < in_len) {
                if (!xc_buf_putc(out, ' ')) return 0;
            }
            continue;
        }
        size_t s = i;
        while (i < in_len && !xc_is_space(in[i])) i++;
        size_t tl = i - s;
        uint8_t conv[32];
        size_t cl = 0u;
        if (xc_convert_em_token(in + s, tl, conv, sizeof(conv), &cl)) {
            if (!xc_buf_put(out, conv, cl)) return 0;
        } else {
            if (!xc_buf_put(out, in + s, tl)) return 0;
        }
    }
    return 1;
}

/* ---------- Owned declaration list with shorthand expansion ---------- */

static void xc_decl_list_free(xc_decl_list *dl) {
    if (dl->items) {
        for (size_t i = 0u; i < dl->n; i++) {
            free(dl->items[i].prop);
            free(dl->items[i].val);
        }
        free(dl->items);
    }
    memset(dl, 0, sizeof(*dl));
}

static int xc_owned_beats(
    uint32_t spec, size_t order, uint8_t imp,
    const xc_owned_decl *cur, int inline_override
) {
    if (imp != cur->important) return imp > cur->important;
    if (inline_override) return 1;
    if (spec != cur->spec) return spec > cur->spec;
    return order >= cur->order;
}

static int xc_decl_list_upsert(
    xc_decl_list *dl,
    const uint8_t *prop, size_t prop_len,
    const uint8_t *val, size_t val_len,
    uint32_t spec, size_t order, uint8_t imp,
    int inline_override
) {
    for (size_t i = 0u; i < dl->n; i++) {
        if (xc_eq_ci(dl->items[i].prop, dl->items[i].prop_len, prop, prop_len)) {
            if (xc_owned_beats(spec, order, imp, &dl->items[i], inline_override)) {
                uint8_t *nv = (uint8_t *)malloc(val_len > 0u ? val_len : 1u);
                if (!nv) return 0;
                if (val_len > 0u) memcpy(nv, val, val_len);
                free(dl->items[i].val);
                dl->items[i].val = nv;
                dl->items[i].val_len = val_len;
                dl->items[i].spec = spec;
                dl->items[i].order = order;
                dl->items[i].important = imp;
            }
            return 1;
        }
    }

    if (dl->n == dl->cap) {
        size_t ncap = dl->cap ? dl->cap * 2u : 16u;
        xc_owned_decl *ni = (xc_owned_decl *)realloc(dl->items, ncap * sizeof(xc_owned_decl));
        if (!ni) return 0;
        dl->items = ni;
        dl->cap = ncap;
    }

    uint8_t *np = (uint8_t *)malloc(prop_len > 0u ? prop_len : 1u);
    uint8_t *nv = (uint8_t *)malloc(val_len > 0u ? val_len : 1u);
    if (!np || !nv) {
        free(np);
        free(nv);
        return 0;
    }
    if (prop_len > 0u) memcpy(np, prop, prop_len);
    if (val_len > 0u) memcpy(nv, val, val_len);

    xc_owned_decl *d = &dl->items[dl->n++];
    d->prop = np;
    d->prop_len = prop_len;
    d->val = nv;
    d->val_len = val_len;
    d->spec = spec;
    d->order = order;
    d->important = imp;
    return 1;
}

/* Splits whitespace-separated tokens into 1..4 slots and expands box shorthands */
static int xc_upsert_with_shorthand(
    xc_decl_list *dl,
    const uint8_t *prop, size_t prop_len,
    const uint8_t *val, size_t val_len,
    uint32_t spec, size_t order, uint8_t imp,
    int inline_override
) {
    int is_margin = xc_eq_ci_s(prop, prop_len, "margin");
    int is_padding = xc_eq_ci_s(prop, prop_len, "padding");

    if (!xc_decl_list_upsert(dl, prop, prop_len, val, val_len, spec, order, imp, inline_override)) {
        return 0;
    }
    if (!is_margin && !is_padding) return 1;

    const uint8_t *tok_p[4];
    size_t tok_l[4];
    size_t count = 0u;
    size_t i = 0u;
    while (i < val_len) {
        while (i < val_len && xc_is_space(val[i])) i++;
        if (i >= val_len) break;
        size_t s = i;
        while (i < val_len && !xc_is_space(val[i])) i++;
        if (count >= 4u) return 1;
        tok_p[count] = val + s;
        tok_l[count] = i - s;
        count++;
    }
    if (count == 0u) return 1;

    size_t it, ir, ib, il;
    if (count == 1u) { it = ir = ib = il = 0u; }
    else if (count == 2u) { it = ib = 0u; ir = il = 1u; }
    else if (count == 3u) { it = 0u; ir = il = 1u; ib = 2u; }
    else { it = 0u; ir = 1u; ib = 2u; il = 3u; }

    static const char *const k_mp[4] = {"margin-top", "margin-right", "margin-bottom", "margin-left"};
    static const char *const k_pp[4] = {"padding-top", "padding-right", "padding-bottom", "padding-left"};
    const char *const *names = is_margin ? k_mp : k_pp;
    size_t idxs[4] = {it, ir, ib, il};

    for (int k = 0; k < 4; k++) {
        size_t ti = idxs[k];
        if (!xc_decl_list_upsert(
                dl,
                (const uint8_t *)names[k], strlen(names[k]),
                tok_p[ti], tok_l[ti],
                spec, order, imp, inline_override)) {
            return 0;
        }
    }
    return 1;
}

static int xc_emit_decl_list(const xc_decl_list *dl, xc_buf *dump) {
    /* Emit shorthands (margin/padding) before longhands so consumers preserve override order */
    for (int pass = 0; pass < 2; pass++) {
        for (size_t k = 0u; k < dl->n; k++) {
            const xc_owned_decl *d = &dl->items[k];
            int is_short = xc_eq_ci_s(d->prop, d->prop_len, "margin") ||
                           xc_eq_ci_s(d->prop, d->prop_len, "padding");
            if ((pass == 0 && !is_short) || (pass == 1 && is_short)) continue;
            if (!xc_buf_put(dump, d->prop, d->prop_len)) return 0;
            if (!xc_buf_put(dump, ": ", 2u)) return 0;
            if (!xc_buf_put(dump, d->val, d->val_len)) return 0;
            if (!xc_buf_putc(dump, '\n')) return 0;
        }
    }
    return 1;
}

/* ---------- Public API ---------- */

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

XENO_KERNEL_API size_t xl_css_extract_vars(const uint8_t *css, size_t n, uint8_t *out, size_t out_cap) {
    if (!css || !out || n == 0u || out_cap == 0u || n > XC_MAX_INPUT) return 0u;
    xc_buf clean;
    if (!xc_strip_comments(css, n, &clean)) { free(clean.p); return 0u; }
    xc_sheet sh;
    if (!xc_parse_sheet(clean.p, clean.n, &sh)) {
        xc_sheet_free(&sh);
        free(clean.p);
        return 0u;
    }

    xc_varmap vm;
    vm.count = 0u;
    for (size_t i = 0u; i < sh.n_rules; i++) {
        const xc_rule *r = &sh.rules[i];
        int is_root = xc_is_root_selector(clean.p + r->sel_off, r->sel_len);
        int is_univ = (r->sel_len == 1u && clean.p[r->sel_off] == '*');
        int is_html = xc_eq_ci_s(clean.p + r->sel_off, r->sel_len, "html") ||
                      xc_eq_ci_s(clean.p + r->sel_off, r->sel_len, "body");
        if (!is_root && !is_univ && !is_html) continue;
        for (size_t j = 0u; j < r->decl_count; j++) {
            const xc_decl *d = &sh.decls[r->decl_start + j];
            if (xc_is_custom_prop(clean.p + d->prop_off, d->prop_len)) {
                xc_varmap_set(
                    &vm,
                    clean.p + d->prop_off, d->prop_len,
                    clean.p + d->val_off, d->val_len,
                    d->spec, d->order, d->important,
                    is_root ? 1u : 0u
                );
            }
        }
    }

    xc_buf dump = {NULL, 0u, 0u};
    int ok = 1;
    for (size_t i = 0u; i < vm.count && ok; i++) {
        ok = ok && xc_buf_put(&dump, vm.items[i].name, vm.items[i].name_len);
        ok = ok && xc_buf_put(&dump, ": ", 2u);
        ok = ok && xc_buf_put(&dump, vm.items[i].val, vm.items[i].val_len);
        ok = ok && xc_buf_putc(&dump, '\n');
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

static void xc_parse_inline_decls(const uint8_t *s, size_t n, xc_varmap *vm, xc_decl_list *dl, int inline_override, size_t *order_io) {
    size_t i = 0u;
    while (i < n) {
        size_t item_s = i;
        uint8_t quote = 0u;
        int paren = 0;
        while (i < n) {
            uint8_t c = s[i];
            if (quote != 0u) {
                if (c == '\\' && i + 1u < n) { i += 2u; continue; }
                if (c == quote) quote = 0u;
            } else if (c == '"' || c == '\'') {
                quote = c;
            } else if (c == '(') {
                paren++;
            } else if (c == ')' && paren > 0) {
                paren--;
            } else if ((c == ';' || c == '\n') && paren == 0) {
                break;
            }
            i++;
        }
        size_t item_e = i;
        if (i < n && (s[i] == ';' || s[i] == '\n')) i++;

        size_t colon = item_s;
        while (colon < item_e && s[colon] != ':') colon++;
        if (colon >= item_e) continue;

        size_t p_off = item_s, p_len = colon - item_s;
        xc_trim(s, &p_off, &p_len);
        size_t v_off = colon + 1u, v_len = item_e - (colon + 1u);
        xc_trim(s, &v_off, &v_len);
        if (p_len == 0u || v_len == 0u) continue;

        uint8_t imp = 0u;
        if (v_len >= 10u) {
            const uint8_t *tail = s + v_off + v_len - 9u;
            if (xc_eq_ci_s(tail, 9u, "important")) {
                size_t bang = v_off + v_len - 9u;
                while (bang > v_off && xc_is_space(s[bang - 1u])) bang--;
                if (bang > v_off && s[bang - 1u] == '!') {
                    imp = 1u;
                    v_len = (bang - 1u) - v_off;
                    xc_trim(s, &v_off, &v_len);
                }
            }
        }
        if (v_len == 0u) continue;

        size_t ord = (*order_io)++;
        if (xc_is_custom_prop(s + p_off, p_len)) {
            xc_varmap_set(vm, s + p_off, p_len, s + v_off, v_len, inline_override ? 0x01000000u : 0u, ord, imp, 0u);
        } else {
            (void)xc_decl_list_upsert(dl, s + p_off, p_len, s + v_off, v_len, inline_override ? 0x01000000u : 0u, ord, imp, inline_override);
        }
    }
}

XENO_KERNEL_API size_t xl_css_merge_inline(
    const uint8_t *base_style,
    size_t base_n,
    const uint8_t *inline_style,
    size_t inline_n,
    uint8_t *out,
    size_t out_cap
) {
    if (!out || out_cap == 0u) return 0u;
    if (base_n > XC_MAX_INPUT || inline_n > XC_MAX_INPUT) return 0u;

    xc_varmap vm;
    vm.count = 0u;
    xc_decl_list raw_dl = {NULL, 0u, 0u};
    xc_decl_list final_dl = {NULL, 0u, 0u};
    size_t ord = 0u;

    if (base_style && base_n > 0u) {
        xc_parse_inline_decls(base_style, base_n, &vm, &raw_dl, 0, &ord);
    }
    if (inline_style && inline_n > 0u) {
        xc_parse_inline_decls(inline_style, inline_n, &vm, &raw_dl, 1, &ord);
    }

    xc_buf resolved = {NULL, 0u, 0u};
    xc_buf norm = {NULL, 0u, 0u};
    xc_buf dump = {NULL, 0u, 0u};
    int ok = 1;

    for (size_t k = 0u; k < raw_dl.n && ok; k++) {
        const xc_owned_decl *d = &raw_dl.items[k];
        ok = ok && xc_resolve_vars(&vm, d->val, d->val_len, &resolved);
        size_t roff = 0u, rlen = resolved.n;
        if (resolved.p) xc_trim(resolved.p, &roff, &rlen);
        ok = ok && xc_normalize_units(resolved.p ? (resolved.p + roff) : (const uint8_t *)"", rlen, &norm);
        if (norm.n == 0u) continue;
        ok = ok && xc_upsert_with_shorthand(
            &final_dl, d->prop, d->prop_len,
            norm.p, norm.n, d->spec, d->order, d->important, 0
        );
    }

    ok = ok && xc_emit_decl_list(&final_dl, &dump);

    size_t written = 0u;
    if (ok && dump.n <= out_cap) {
        if (dump.n > 0u) memcpy(out, dump.p, dump.n);
        written = dump.n;
    }

    free(resolved.p);
    free(norm.p);
    free(dump.p);
    xc_decl_list_free(&raw_dl);
    xc_decl_list_free(&final_dl);
    return written;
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

    /* 1. Collect :root / * custom properties first, then matching element overrides */
    xc_varmap vm;
    vm.count = 0u;
    xc_decl_list raw_dl = {NULL, 0u, 0u};
    xc_decl_list final_dl = {NULL, 0u, 0u};
    int ok = 1;

    for (size_t i = 0u; i < sh.n_rules && ok; i++) {
        const xc_rule *r = &sh.rules[i];
        int is_root = xc_is_root_selector(clean.p + r->sel_off, r->sel_len);
        int matches = xc_selector_matches(clean.p + r->sel_off, r->sel_len, tag, tag_n, elem_id, id_n, classes, cls_n);
        if (!is_root && !matches) continue;

        for (size_t j = 0u; j < r->decl_count && ok; j++) {
            const xc_decl *d = &sh.decls[r->decl_start + j];
            if (xc_is_custom_prop(clean.p + d->prop_off, d->prop_len)) {
                xc_varmap_set(
                    &vm,
                    clean.p + d->prop_off, d->prop_len,
                    clean.p + d->val_off, d->val_len,
                    d->spec, d->order, d->important,
                    (is_root && !matches) ? 1u : 0u
                );
            } else if (matches) {
                ok = ok && xc_decl_list_upsert(
                    &raw_dl,
                    clean.p + d->prop_off, d->prop_len,
                    clean.p + d->val_off, d->val_len,
                    d->spec, d->order, d->important, 0
                );
            }
        }
    }

    /* 2. Resolve var(), normalize em/rem -> px, expand margin/padding shorthands */
    xc_buf resolved = {NULL, 0u, 0u};
    xc_buf norm = {NULL, 0u, 0u};
    xc_buf dump = {NULL, 0u, 0u};

    for (size_t k = 0u; k < raw_dl.n && ok; k++) {
        const xc_owned_decl *d = &raw_dl.items[k];
        ok = ok && xc_resolve_vars(&vm, d->val, d->val_len, &resolved);
        size_t roff = 0u, rlen = resolved.n;
        if (resolved.p) xc_trim(resolved.p, &roff, &rlen);
        ok = ok && xc_normalize_units(resolved.p ? (resolved.p + roff) : (const uint8_t *)"", rlen, &norm);
        if (norm.n == 0u) continue;
        ok = ok && xc_upsert_with_shorthand(
            &final_dl, d->prop, d->prop_len,
            norm.p, norm.n, d->spec, d->order, d->important, 0
        );
    }

    ok = ok && xc_emit_decl_list(&final_dl, &dump);

    size_t written = 0u;
    if (ok && dump.n <= out_cap) {
        if (dump.n > 0u) memcpy(out, dump.p, dump.n);
        written = dump.n;
    }

    free(resolved.p);
    free(norm.p);
    free(dump.p);
    xc_decl_list_free(&raw_dl);
    xc_decl_list_free(&final_dl);
    xc_sheet_free(&sh);
    free(clean.p);
    return written;
}
