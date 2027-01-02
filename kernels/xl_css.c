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
    uint32_t sel_hash;
    size_t order;
    size_t decl_start;
    size_t decl_count;
    uint8_t sel_kind; /* 0=general, 1=tag, 2=.class, 3=#id */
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

/* Matches a single simple/compound selector with NO combinators, NO [attr],
 * and only :root (standalone) or simple :not(<compound>) pseudo-classes. */
static int xc_match_compound(
    const uint8_t *sel, size_t off, size_t len,
    const uint8_t *tag, size_t tag_n,
    const uint8_t *elem_id, size_t id_n,
    const uint8_t *classes, size_t cls_n,
    int depth
) {
    if (depth > 4) return 0;
    xc_trim(sel, &off, &len);
    if (len == 0u) return 0;

    if (xc_eq_ci_s(sel + off, len, ":root")) {
        return (depth == 0 && tag && xc_eq_ci_s(tag, tag_n, "html")) ? 1 : 0;
    }

    size_t end = off + len;
    int matched_any = 0;
    size_t i = off;
    while (i < end) {
        uint8_t c = sel[i];
        if (xc_is_space(c) || c == '>' || c == '+' || c == '~') {
            /* Combinators require ancestor/sibling context not present here: fail closed */
            return 0;
        } else if (c == '*') {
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
            i++;
            if (i >= end) return 0;
            if (sel[i] == ':') {
                /* Pseudo-elements (::before, ::after, etc.): fail closed */
                return 0;
            }
            size_t p_s = i;
            while (i < end && xc_is_ident(sel[i])) i++;
            size_t p_l = i - p_s;
            if (p_l == 0u) return 0;
            if (xc_eq_ci_s(sel + p_s, p_l, "not") && i < end && sel[i] == '(') {
                size_t arg_s = i + 1u;
                int pd = 1;
                uint8_t q = 0u;
                i++;
                while (i < end && pd > 0) {
                    uint8_t ch = sel[i];
                    if (q != 0u) {
                        if (ch == '\\' && i + 1u < end) { i += 2u; continue; }
                        if (ch == q) q = 0u;
                    } else if (ch == '"' || ch == '\'') {
                        q = ch;
                    } else if (ch == '(') {
                        pd++;
                    } else if (ch == ')') {
                        pd--;
                        if (pd == 0) break;
                    }
                    i++;
                }
                if (pd != 0 || i >= end || sel[i] != ')') return 0;
                size_t arg_l = i - arg_s;
                i++; /* skip ')' */
                size_t ao = arg_s, al = arg_l;
                xc_trim(sel, &ao, &al);
                if (al == 0u) return 0;
                /* Reject unsupported constructs inside :not(...) fail-closed */
                if (depth >= 1) return 0;
                for (size_t k = ao; k < ao + al; k++) {
                    uint8_t ch = sel[k];
                    if (xc_is_space(ch) || ch == '>' || ch == '+' || ch == '~' ||
                        ch == '[' || ch == ']' || ch == ':' || ch == ',') {
                        return 0;
                    }
                }
                if (xc_match_compound(sel, ao, al, tag, tag_n, elem_id, id_n, classes, cls_n, depth + 1)) {
                    return 0;
                }
                matched_any = 1;
            } else {
                /* Unknown/dynamic pseudo-classes (:hover, :focus, :nth-child, ...): fail closed */
                return 0;
            }
        } else if (c == '[') {
            /* Attribute selectors require element attrs not passed here: fail closed */
            return 0;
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

static int xc_selector_matches(
    const uint8_t *sel, size_t sel_len,
    const uint8_t *tag, size_t tag_n,
    const uint8_t *elem_id, size_t id_n,
    const uint8_t *classes, size_t cls_n
) {
    return xc_match_compound(sel, 0u, sel_len, tag, tag_n, elem_id, id_n, classes, cls_n, 0);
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
    uint8_t truncated;
} xc_sheet;

static int xc_add_decl(xc_sheet *sh, size_t prop_off, size_t prop_len, size_t val_off, size_t val_len, uint32_t spec, uint8_t important) {
    if (sh->n_decls >= XC_MAX_DECLS) {
        sh->truncated = 1u;
        return 0;
    }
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

static uint32_t xc_fnv1a(const uint8_t *s, size_t n) {
    uint32_t h = 2166136261u;
    for (size_t i = 0u; i < n; i++) {
        h ^= (uint32_t)s[i];
        h *= 16777619u;
    }
    return h;
}

static uint32_t xc_fnv1a_ci(const uint8_t *s, size_t n) {
    uint32_t h = 2166136261u;
    for (size_t i = 0u; i < n; i++) {
        h ^= (uint32_t)xc_lower(s[i]);
        h *= 16777619u;
    }
    return h;
}

static void xc_classify_sel(const uint8_t *s, size_t len, uint8_t *kind_out, uint32_t *hash_out) {
    *kind_out = 0u;
    *hash_out = 0u;
    if (len == 0u) return;
    if (s[0] == '.' && len > 1u) {
        for (size_t i = 1u; i < len; i++) if (!xc_is_ident(s[i])) return;
        *kind_out = 2u;
        *hash_out = xc_fnv1a(s + 1u, len - 1u);
    } else if (s[0] == '#' && len > 1u) {
        for (size_t i = 1u; i < len; i++) if (!xc_is_ident(s[i])) return;
        *kind_out = 3u;
        *hash_out = xc_fnv1a(s + 1u, len - 1u);
    } else if (xc_is_ident(s[0])) {
        for (size_t i = 1u; i < len; i++) if (!xc_is_ident(s[i])) return;
        *kind_out = 1u;
        *hash_out = xc_fnv1a_ci(s, len);
    }
}

static int xc_add_rule(xc_sheet *sh, const uint8_t *buf, size_t sel_off, size_t sel_len, uint32_t spec, size_t decl_start, size_t decl_count) {
    if (sh->n_rules >= XC_MAX_RULES) {
        sh->truncated = 1u;
        return 0;
    }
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
    xc_classify_sel(buf + sel_off, sel_len, &r->sel_kind, &r->sel_hash);
    return 1;
}

static int xc_parse_declarations(const uint8_t *s, size_t start, size_t end, uint32_t spec, xc_sheet *sh) {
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
        if (!xc_add_decl(sh, p_off, p_len, v_off, v_len, spec, important)) return 0;
    }
    return 1;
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
        uint8_t sel_q = 0u;
        int sel_brk = 0;
        int sel_par = 0;
        while (i < n) {
            uint8_t c = s[i];
            if (sel_q != 0u) {
                if (c == '\\' && i + 1u < n) { i += 2u; continue; }
                if (c == sel_q) sel_q = 0u;
            } else if (c == '"' || c == '\'') {
                sel_q = c;
            } else if (c == '[') {
                sel_brk++;
            } else if (c == ']' && sel_brk > 0) {
                sel_brk--;
            } else if (c == '(') {
                sel_par++;
            } else if (c == ')' && sel_par > 0) {
                sel_par--;
            } else if (sel_brk == 0 && sel_par == 0 && (c == '{' || c == '}')) {
                break;
            }
            i++;
        }
        if (i >= n) break;
        if (s[i] == '}') { i++; continue; }

        size_t sel_end = i;
        size_t body_open = i;
        size_t body_close = xc_find_matching_brace(s, n, body_open);
        if (body_close >= n) break;

        size_t p = sel_start;
        while (p < sel_end) {
            size_t part_s = p;
            uint8_t quote = 0u;
            int paren = 0;
            int brk = 0;
            while (p < sel_end) {
                uint8_t c = s[p];
                if (quote != 0u) {
                    if (c == '\\' && p + 1u < sel_end) { p += 2u; continue; }
                    if (c == quote) quote = 0u;
                } else if (c == '"' || c == '\'') {
                    quote = c;
                } else if (c == '(') {
                    paren++;
                } else if (c == ')' && paren > 0) {
                    paren--;
                } else if (c == '[') {
                    brk++;
                } else if (c == ']' && brk > 0) {
                    brk--;
                } else if (c == ',' && paren == 0 && brk == 0) {
                    break;
                }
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
            if (!xc_parse_declarations(s, body_open + 1u, body_close, spec, sh)) {
                sh->n_decls = d_start;
                return 0;
            }
            size_t d_count = sh->n_decls - d_start;
            if (!xc_add_rule(sh, s, so, sl, spec, d_start, d_count)) {
                sh->n_decls = d_start;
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

    /* hsl(h, s%, l%) / hsla(h, s%, l%, a) */
    int is_hsla = (n > 5u && xc_eq_ci_s(s, 5u, "hsla("));
    int is_hsl = (!is_hsla && n > 4u && xc_eq_ci_s(s, 4u, "hsl("));
    if (is_hsl || is_hsla) {
        size_t pos = is_hsla ? 5u : 4u;
        double h = 0.0, sat = 0.0, lig = 0.0;
        if (!xc_parse_number(s, n, &pos, &h)) return 0;
        if (pos + 3u <= n && xc_eq_ci_s(s + pos, 3u, "deg")) pos += 3u;
        while (pos < n && xc_is_space(s[pos])) pos++;
        if (pos >= n || s[pos] != ',') return 0;
        pos++;

        if (!xc_parse_number(s, n, &pos, &sat)) return 0;
        if (pos >= n || s[pos] != '%') return 0;
        pos++;
        while (pos < n && xc_is_space(s[pos])) pos++;
        if (pos >= n || s[pos] != ',') return 0;
        pos++;

        if (!xc_parse_number(s, n, &pos, &lig)) return 0;
        if (pos >= n || s[pos] != '%') return 0;
        pos++;
        while (pos < n && xc_is_space(s[pos])) pos++;

        uint32_t a = 255u;
        if (is_hsla || (pos < n && (s[pos] == ',' || s[pos] == '/'))) {
            if (pos < n && (s[pos] == ',' || s[pos] == '/')) {
                pos++;
                double da = 1.0;
                if (!xc_parse_number(s, n, &pos, &da)) return 0;
                if (pos < n && s[pos] == '%') {
                    da /= 100.0;
                    pos++;
                }
                if (da < 0.0) da = 0.0;
                if (da > 1.0) da = 1.0;
                a = (uint32_t)(da * 255.0 + 0.5);
                if (a > 255u) a = 255u;
            } else if (is_hsla) {
                return 0;
            }
        }
        while (pos < n && xc_is_space(s[pos])) pos++;
        if (pos >= n || s[pos] != ')') return 0;
        pos++;
        while (pos < n && xc_is_space(s[pos])) pos++;
        if (pos != n) return 0;

        /* Wrap hue into [0, 360) without <math.h> */
        if (h != h || h > 1e12 || h < -1e12) return 0;
        double hturns = (double)((int64_t)(h / 360.0));
        h -= hturns * 360.0;
        if (h < 0.0) h += 360.0;
        if (h >= 360.0) h -= 360.0;

        sat /= 100.0;
        lig /= 100.0;
        if (sat < 0.0) sat = 0.0;
        if (sat > 1.0) sat = 1.0;
        if (lig < 0.0) lig = 0.0;
        if (lig > 1.0) lig = 1.0;

        double t2l = 2.0 * lig - 1.0;
        if (t2l < 0.0) t2l = -t2l;
        double c = (1.0 - t2l) * sat;
        double hp = h / 60.0;
        int sector = (int)hp;
        if (sector < 0) sector = 0;
        if (sector > 5) sector = 5;
        double m2 = hp - 2.0 * (double)(sector / 2);
        double dm = m2 - 1.0;
        if (dm < 0.0) dm = -dm;
        double x = c * (1.0 - dm);
        double m = lig - c * 0.5;

        double r1 = 0.0, g1 = 0.0, b1 = 0.0;
        switch (sector) {
            case 0: r1 = c; g1 = x; b1 = 0.0; break;
            case 1: r1 = x; g1 = c; b1 = 0.0; break;
            case 2: r1 = 0.0; g1 = c; b1 = x; break;
            case 3: r1 = 0.0; g1 = x; b1 = c; break;
            case 4: r1 = x; g1 = 0.0; b1 = c; break;
            default: r1 = c; g1 = 0.0; b1 = x; break;
        }
        double rf = (r1 + m) * 255.0 + 0.5;
        double gf = (g1 + m) * 255.0 + 0.5;
        double bf = (b1 + m) * 255.0 + 0.5;
        if (rf < 0.0) rf = 0.0;
        if (rf > 255.0) rf = 255.0;
        if (gf < 0.0) gf = 0.0;
        if (gf > 255.0) gf = 255.0;
        if (bf < 0.0) bf = 0.0;
        if (bf > 255.0) bf = 255.0;
        uint32_t r = (uint32_t)rf;
        uint32_t g = (uint32_t)gf;
        uint32_t b = (uint32_t)bf;
        *out = (a << 24) | (r << 16) | (g << 8) | b;
        return 1;
    }

    static const struct { const char *name; uint32_t rgba; } k_extra_colors[] = {
        { "yellow",        0xFFFFFF00u },
        { "magenta",       0xFFFF00FFu },
        { "orange",        0xFFFFA500u },
        { "purple",        0xFF800080u },
        { "pink",          0xFFFFC0CBu },
        { "navy",          0xFF000080u },
        { "teal",          0xFF008080u },
        { "coral",         0xFFFF7F50u },
        { "crimson",       0xFFDC143Cu },
        { "indigo",        0xFF4B0082u },
        { "silver",        0xFFC0C0C0u },
        { "maroon",        0xFF800000u },
        { "olive",         0xFF808000u },
        { "lime",          0xFF00FF00u },
        { "aqua",          0xFF00FFFFu },
        { "fuchsia",       0xFFFF00FFu },
        { "rebeccapurple", 0xFF663399u },
        { "slategray",     0xFF708090u },
        { "tomato",        0xFFFF6347u },
        { "steelblue",     0xFF4682B4u },
        { "amber",         0xFFF59E0Bu },
    };
    for (size_t i = 0u; i < sizeof(k_extra_colors) / sizeof(k_extra_colors[0]); i++) {
        if (xc_eq_ci_s(s, n, k_extra_colors[i].name)) {
            *out = k_extra_colors[i].rgba;
            return 1;
        }
    }
    return 0;
}

/* ---------- Bounded iterative calc(...) evaluator (zero recursion) ---------- */

static int xc_is_finite_f(float v) {
    return (v == v) && (v <= 1e30f) && (v >= -1e30f);
}

static int xc_is_finite_d(double v) {
    return (v == v) && (v <= 1e9) && (v >= -1e9);
}

static int xc_calc_prec(uint8_t op) {
    if (op == 'u' || op == 'p') return 3;
    if (op == '*' || op == '/') return 2;
    if (op == '+' || op == '-') return 1;
    return 0;
}

static int xc_calc_apply_op(uint8_t op, double *vals, size_t *vsp) {
    if (op == 'u' || op == 'p') {
        if (*vsp < 1u) return 0;
        if (op == 'u') vals[*vsp - 1u] = -vals[*vsp - 1u];
        return xc_is_finite_d(vals[*vsp - 1u]);
    }
    if (*vsp < 2u) return 0;
    double b = vals[--(*vsp)];
    double a = vals[*vsp - 1u];
    double res = 0.0;
    if (op == '+') res = a + b;
    else if (op == '-') res = a - b;
    else if (op == '*') res = a * b;
    else if (op == '/') {
        if (b == 0.0) return 0;
        res = a / b;
    } else {
        return 0;
    }
    if (!xc_is_finite_d(res)) return 0;
    vals[*vsp - 1u] = res;
    return 1;
}

XENO_KERNEL_API float xl_css_eval_calc(const uint8_t *expr, size_t n, float parent_px, float rem_px) {
    if (!expr || n == 0u || n > 1024u) return 0.0f;
    if (!xc_is_finite_f(parent_px) || !xc_is_finite_f(rem_px)) return 0.0f;

    size_t off = 0u, len = n;
    xc_trim(expr, &off, &len);
    const uint8_t *s = expr + off;
    size_t sn = len;
    if (sn == 0u) return 0.0f;

    /* Strip optional outer calc(...) wrapper */
    if (sn >= 6u && xc_eq_ci_s(s, 5u, "calc(")) {
        int pd = 1;
        size_t j = 5u;
        while (j < sn && pd > 0) {
            if (s[j] == '(') pd++;
            else if (s[j] == ')') {
                pd--;
                if (pd == 0) break;
            }
            j++;
        }
        if (pd != 0 || j + 1u != sn) return 0.0f;
        s += 5u;
        sn = j - 5u;
        off = 0u;
        len = sn;
        xc_trim(s, &off, &len);
        s += off;
        sn = len;
        if (sn == 0u) return 0.0f;
    }

    double vals[64];
    uint8_t ops[64];
    size_t vsp = 0u;
    size_t osp = 0u;
    size_t pos = 0u;
    int expect_val = 1;
    size_t steps = 0u;

    while (pos < sn) {
        while (pos < sn && xc_is_space(s[pos])) pos++;
        if (pos >= sn) break;
        if (++steps > 256u) return 0.0f;

        uint8_t c = s[pos];
        if (expect_val) {
            if (c == '(') {
                if (osp >= 64u) return 0.0f;
                ops[osp++] = '(';
                pos++;
                continue;
            }
            if (c == '+' || c == '-') {
                /* Peek past whitespace: unary before '(' or another sign/number */
                size_t p2 = pos + 1u;
                while (p2 < sn && xc_is_space(s[p2])) p2++;
                if (p2 >= sn) return 0.0f;
                if (s[p2] == '(' || s[p2] == '+' || s[p2] == '-') {
                    if (osp >= 64u) return 0.0f;
                    ops[osp++] = (c == '-') ? 'u' : 'p';
                    pos++;
                    continue;
                }
            }
            double val = 0.0;
            size_t before = pos;
            if (!xc_parse_number(s, sn, &pos, &val)) return 0.0f;
            if (pos == before) return 0.0f;
            /* Check for overflow digit sequences or exponent */
            if (pos < sn && (s[pos] == 'e' || s[pos] == 'E')) {
                if (pos + 2u <= sn && xc_eq_ci_s(s + pos, 2u, "em")) {
                    /* 'em' unit handled below */
                } else {
                    return 0.0f;
                }
            }
            /* Parse optional unit */
            if (pos < sn && s[pos] == '%') {
                val *= (double)parent_px / 100.0;
                pos++;
            } else if ((s[pos] >= 'a' && s[pos] <= 'z') || (s[pos] >= 'A' && s[pos] <= 'Z')) {
                size_t us = pos;
                while (pos < sn && ((s[pos] >= 'a' && s[pos] <= 'z') || (s[pos] >= 'A' && s[pos] <= 'Z'))) pos++;
                size_t ul = pos - us;
                if (xc_eq_ci_s(s + us, ul, "px")) {
                    /* already in px */
                } else if (xc_eq_ci_s(s + us, ul, "rem") || xc_eq_ci_s(s + us, ul, "em")) {
                    val *= (double)rem_px;
                } else {
                    return 0.0f;
                }
            }
            if (!xc_is_finite_d(val) || vsp >= 64u) return 0.0f;
            vals[vsp++] = val;
            expect_val = 0;
        } else {
            if (c == ')') {
                pos++;
                int found_open = 0;
                while (osp > 0u) {
                    uint8_t top = ops[--osp];
                    if (top == '(') {
                        found_open = 1;
                        break;
                    }
                    if (!xc_calc_apply_op(top, vals, &vsp)) return 0.0f;
                }
                if (!found_open) return 0.0f;
                /* Apply any unary op directly wrapping the parenthesized expr */
                while (osp > 0u && (ops[osp - 1u] == 'u' || ops[osp - 1u] == 'p')) {
                    if (!xc_calc_apply_op(ops[--osp], vals, &vsp)) return 0.0f;
                }
                continue;
            }
            if (c == '+' || c == '-' || c == '*' || c == '/') {
                int cp = xc_calc_prec(c);
                while (osp > 0u && ops[osp - 1u] != '(' && xc_calc_prec(ops[osp - 1u]) >= cp) {
                    if (!xc_calc_apply_op(ops[--osp], vals, &vsp)) return 0.0f;
                }
                if (osp >= 64u) return 0.0f;
                ops[osp++] = c;
                pos++;
                expect_val = 1;
                continue;
            }
            return 0.0f;
        }
    }

    if (expect_val) return 0.0f;
    while (osp > 0u) {
        uint8_t top = ops[--osp];
        if (top == '(') return 0.0f;
        if (!xc_calc_apply_op(top, vals, &vsp)) return 0.0f;
    }
    if (vsp != 1u || !xc_is_finite_d(vals[0])) return 0.0f;
    return (float)vals[0];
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

struct xl_css_sheet {
    xc_buf clean;
    xc_sheet sh;
    xc_varmap root_vm;
};

XENO_KERNEL_API xl_css_sheet *xl_css_parse_sheet(const uint8_t *css, size_t n) {
    if (!css || n == 0u || n > XC_MAX_INPUT) return NULL;
    xl_css_sheet *sheet = (xl_css_sheet *)calloc(1u, sizeof(xl_css_sheet));
    if (!sheet) return NULL;
    if (!xc_strip_comments(css, n, &sheet->clean)) {
        free(sheet->clean.p);
        free(sheet);
        return NULL;
    }
    if (!xc_parse_sheet(sheet->clean.p, sheet->clean.n, &sheet->sh)) {
        xc_sheet_free(&sheet->sh);
        free(sheet->clean.p);
        free(sheet);
        return NULL;
    }
    sheet->root_vm.count = 0u;
    for (size_t i = 0u; i < sheet->sh.n_rules; i++) {
        const xc_rule *r = &sheet->sh.rules[i];
        if (!xc_is_root_selector(sheet->clean.p + r->sel_off, r->sel_len)) continue;
        for (size_t j = 0u; j < r->decl_count; j++) {
            const xc_decl *d = &sheet->sh.decls[r->decl_start + j];
            if (xc_is_custom_prop(sheet->clean.p + d->prop_off, d->prop_len)) {
                xc_varmap_set(
                    &sheet->root_vm,
                    sheet->clean.p + d->prop_off, d->prop_len,
                    sheet->clean.p + d->val_off, d->val_len,
                    d->spec, d->order, d->important,
                    1u
                );
            }
        }
    }
    return sheet;
}

XENO_KERNEL_API void xl_css_free_sheet(xl_css_sheet *sheet) {
    if (!sheet) return;
    xc_sheet_free(&sheet->sh);
    free(sheet->clean.p);
    free(sheet);
}

XENO_KERNEL_API int xl_css_sheet_truncated(const xl_css_sheet *sheet) {
    if (!sheet) return 0;
    return sheet->sh.truncated ? 1 : 0;
}

XENO_KERNEL_API size_t xl_css_sheet_extract_vars(
    const xl_css_sheet *sheet,
    uint8_t *out,
    size_t out_cap
) {
    if (!sheet || !out || out_cap == 0u) return 0u;

    xc_varmap vm;
    vm.count = 0u;
    const xc_sheet *sh = &sheet->sh;
    const uint8_t *cp = sheet->clean.p;
    for (size_t i = 0u; i < sh->n_rules; i++) {
        const xc_rule *r = &sh->rules[i];
        int is_root = xc_is_root_selector(cp + r->sel_off, r->sel_len);
        int is_univ = (r->sel_len == 1u && cp[r->sel_off] == '*');
        int is_html = xc_eq_ci_s(cp + r->sel_off, r->sel_len, "html") ||
                      xc_eq_ci_s(cp + r->sel_off, r->sel_len, "body");
        if (!is_root && !is_univ && !is_html) continue;
        for (size_t j = 0u; j < r->decl_count; j++) {
            const xc_decl *d = &sh->decls[r->decl_start + j];
            if (xc_is_custom_prop(cp + d->prop_off, d->prop_len)) {
                xc_varmap_set(
                    &vm,
                    cp + d->prop_off, d->prop_len,
                    cp + d->val_off, d->val_len,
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
    return written;
}

XENO_KERNEL_API size_t xl_css_extract_vars(const uint8_t *css, size_t n, uint8_t *out, size_t out_cap) {
    if (!css || !out || n == 0u || out_cap == 0u || n > XC_MAX_INPUT) return 0u;
    xl_css_sheet *sheet = xl_css_parse_sheet(css, n);
    if (!sheet) return 0u;
    size_t written = xl_css_sheet_extract_vars(sheet, out, out_cap);
    xl_css_free_sheet(sheet);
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

/* ---------- Attribute, descendant & child selector matching (#241/#242) ---------- */

static int xc_contains_ci_bytes(const uint8_t *hay, size_t hlen, const uint8_t *needle, size_t nlen) {
    if (nlen == 0u) return 1;
    if (hlen < nlen) return 0;
    size_t limit = hlen - nlen;
    for (size_t i = 0u; i <= limit; i++) {
        size_t k = 0u;
        while (k < nlen && xc_lower(hay[i + k]) == xc_lower(needle[k])) k++;
        if (k == nlen) return 1;
    }
    return 0;
}

static int xc_match_attr_selector(
    const uint8_t *expr, size_t elen,
    const uint8_t *attrs, size_t attrs_n
) {
    if (!attrs || attrs_n == 0u) return 0;
    size_t off = 0u, len = elen;
    xc_trim(expr, &off, &len);
    if (len == 0u) return 0;
    const uint8_t *e = expr + off;

    /* Parse attribute name */
    size_t p = 0u;
    while (p < len && xc_is_ident(e[p])) p++;
    if (p == 0u) return 0;
    const uint8_t *want_name = e;
    size_t want_nlen = p;

    while (p < len && xc_is_space(e[p])) p++;
    uint8_t op = 0u; /* 0=presence, '=', '^', '$', '*' */
    const uint8_t *want_val = NULL;
    size_t want_vlen = 0u;

    if (p < len) {
        if (e[p] == '=') {
            op = '=';
            p++;
        } else if (p + 1u < len && (e[p] == '^' || e[p] == '$' || e[p] == '*') && e[p + 1u] == '=') {
            op = e[p];
            p += 2u;
        } else {
            return 0;
        }
        while (p < len && xc_is_space(e[p])) p++;
        if (p < len && (e[p] == '"' || e[p] == '\'')) {
            uint8_t q = e[p++];
            size_t vs = p;
            while (p < len && e[p] != q) p++;
            want_val = e + vs;
            want_vlen = p - vs;
            if (p < len) p++;
        } else {
            size_t vs = p;
            while (p < len && !xc_is_space(e[p])) p++;
            want_val = e + vs;
            want_vlen = p - vs;
        }
    }

    /* Scan raw HTML attrs string for matching attribute */
    size_t i = 0u;
    while (i < attrs_n) {
        while (i < attrs_n && xc_is_space(attrs[i])) i++;
        if (i >= attrs_n) break;
        if (attrs[i] == '>') { i++; continue; }
        size_t ns = i;
        while (i < attrs_n && attrs[i] != '=' && attrs[i] != '>' && !xc_is_space(attrs[i])) i++;
        size_t nn = i - ns;
        while (i < attrs_n && xc_is_space(attrs[i])) i++;
        const uint8_t *av = NULL;
        size_t avn = 0u;
        if (i < attrs_n && attrs[i] == '=') {
            i++;
            while (i < attrs_n && xc_is_space(attrs[i])) i++;
            if (i < attrs_n && (attrs[i] == '"' || attrs[i] == '\'')) {
                uint8_t q = attrs[i++];
                size_t vs = i;
                while (i < attrs_n && attrs[i] != q) i++;
                av = attrs + vs;
                avn = i - vs;
                if (i < attrs_n) i++;
            } else {
                size_t vs = i;
                while (i < attrs_n && !xc_is_space(attrs[i]) && attrs[i] != '>') i++;
                av = attrs + vs;
                avn = i - vs;
            }
        } else if (nn == 0u) {
            i++;
            continue;
        }
        if (nn > 0u && xc_eq_ci(attrs + ns, nn, want_name, want_nlen)) {
            if (op == 0u) return 1;
            if (!av && want_vlen > 0u) return 0;
            if (op == '=') {
                return (avn == want_vlen && (want_vlen == 0u || memcmp(av, want_val, want_vlen) == 0)) ? 1 : 0;
            }
            if (op == '^') {
                return (want_vlen > 0u && avn >= want_vlen && memcmp(av, want_val, want_vlen) == 0) ? 1 : 0;
            }
            if (op == '$') {
                return (want_vlen > 0u && avn >= want_vlen && memcmp(av + (avn - want_vlen), want_val, want_vlen) == 0) ? 1 : 0;
            }
            if (op == '*') {
                return (want_vlen > 0u && xc_contains_ci_bytes(av, avn, want_val, want_vlen)) ? 1 : 0;
            }
            return 0;
        }
    }
    return 0;
}

static int xc_compound_matches_full(
    const uint8_t *sel, size_t sel_len,
    const uint8_t *tag, size_t tag_n,
    const uint8_t *elem_id, size_t id_n,
    const uint8_t *classes, size_t cls_n,
    const uint8_t *attrs, size_t attrs_n,
    int check_attrs
) {
    if (sel_len == 0u) return 0;
    if (xc_eq_ci_s(sel, sel_len, ":root")) {
        return (tag && xc_eq_ci_s(tag, tag_n, "html")) ? 1 : 0;
    }

    int matched_any = 0;
    size_t i = 0u;
    while (i < sel_len) {
        uint8_t c = sel[i];
        if (c == '*') {
            matched_any = 1;
            i++;
        } else if (c == '#') {
            i++;
            size_t ts = i;
            while (i < sel_len && xc_is_ident(sel[i])) i++;
            size_t tl = i - ts;
            if (tl == 0u || !elem_id || id_n != tl || memcmp(elem_id, sel + ts, tl) != 0) return 0;
            matched_any = 1;
        } else if (c == '.') {
            i++;
            size_t ts = i;
            while (i < sel_len && xc_is_ident(sel[i])) i++;
            size_t tl = i - ts;
            if (tl == 0u || !xc_has_class(classes, cls_n, sel + ts, tl)) return 0;
            matched_any = 1;
        } else if (c == ':') {
            i++;
            if (i >= sel_len) return 0;
            if (sel[i] == ':') return 0;
            size_t ps = i;
            while (i < sel_len && xc_is_ident(sel[i])) i++;
            size_t pl = i - ps;
            if (pl == 0u) return 0;
            if (xc_eq_ci_s(sel + ps, pl, "not") && i < sel_len && sel[i] == '(') {
                size_t arg_s = i + 1u;
                int pd = 1;
                uint8_t q = 0u;
                i++;
                while (i < sel_len && pd > 0) {
                    uint8_t ch = sel[i];
                    if (q != 0u) {
                        if (ch == '\\' && i + 1u < sel_len) { i += 2u; continue; }
                        if (ch == q) q = 0u;
                    } else if (ch == '"' || ch == '\'') {
                        q = ch;
                    } else if (ch == '(') {
                        pd++;
                    } else if (ch == ')') {
                        pd--;
                        if (pd == 0) break;
                    }
                    i++;
                }
                if (pd != 0 || i >= sel_len || sel[i] != ')') return 0;
                size_t arg_l = i - arg_s;
                i++;
                size_t ao = arg_s, al = arg_l;
                xc_trim(sel, &ao, &al);
                if (al == 0u) return 0;
                for (size_t k = ao; k < ao + al; k++) {
                    uint8_t ch = sel[k];
                    if (xc_is_space(ch) || ch == '>' || ch == '+' || ch == '~' ||
                        ch == '[' || ch == ']' || ch == ':' || ch == ',') {
                        return 0;
                    }
                }
                if (xc_match_compound(sel, ao, al, tag, tag_n, elem_id, id_n, classes, cls_n, 1)) {
                    return 0;
                }
                matched_any = 1;
            } else {
                return 0;
            }
        } else if (c == '[') {
            i++;
            size_t as = i;
            uint8_t q = 0u;
            while (i < sel_len) {
                if (q != 0u) {
                    if (sel[i] == q) q = 0u;
                } else {
                    if (sel[i] == '"' || sel[i] == '\'') q = sel[i];
                    else if (sel[i] == ']') break;
                }
                i++;
            }
            size_t al = i - as;
            if (i >= sel_len || sel[i] != ']') return 0;
            i++;
            if (check_attrs) {
                if (!xc_match_attr_selector(sel + as, al, attrs, attrs_n)) return 0;
            }
            matched_any = 1;
        } else if (xc_is_ident(c)) {
            size_t ts = i;
            while (i < sel_len && xc_is_ident(sel[i])) i++;
            size_t tl = i - ts;
            if (!tag || !xc_eq_ci(tag, tag_n, sel + ts, tl)) return 0;
            matched_any = 1;
        } else {
            return 0;
        }
    }
    return matched_any;
}

/* Match a compound selector against an ancestor segment like "div#main.card.active" */
static int xc_match_anc_segment(const uint8_t *sel, size_t sel_len, const uint8_t *seg, size_t seg_len) {
    size_t off = 0u, len = seg_len;
    xc_trim(seg, &off, &len);
    const uint8_t *s = seg + off;
    if (len == 0u) return 0;

    const uint8_t *tag = NULL;
    size_t tag_n = 0u;
    const uint8_t *id = NULL;
    size_t id_n = 0u;
    uint8_t cls_buf[256];
    size_t cls_n = 0u;

    size_t i = 0u;
    if (xc_is_ident(s[i])) {
        size_t ts = i;
        while (i < len && xc_is_ident(s[i])) i++;
        tag = s + ts;
        tag_n = i - ts;
    }
    while (i < len) {
        if (s[i] == '#') {
            i++;
            size_t is = i;
            while (i < len && xc_is_ident(s[i])) i++;
            id = s + is;
            id_n = i - is;
        } else if (s[i] == '.') {
            i++;
            size_t cs = i;
            while (i < len && xc_is_ident(s[i])) i++;
            size_t cl = i - cs;
            if (cl > 0u && cls_n + cl + 1u < sizeof(cls_buf)) {
                if (cls_n > 0u) cls_buf[cls_n++] = ' ';
                memcpy(cls_buf + cls_n, s + cs, cl);
                cls_n += cl;
            }
        } else {
            i++;
        }
    }
    /* For ancestor path segments we check tag/id/class; reject [attr] on ancestors since attrs aren't in path */
    for (size_t k = 0u; k < sel_len; k++) {
        if (sel[k] == '[') return 0;
    }
    return xc_compound_matches_full(sel, sel_len, tag, tag_n, id, id_n, cls_buf, cls_n, NULL, 0u, 0);
}

#define XC_MAX_SEL_PARTS 16u
#define XC_MAX_ANC_SEGS  64u

static int xc_selector_matches_ex(
    const uint8_t *sel, size_t sel_len,
    const uint8_t *tag, size_t tag_n,
    const uint8_t *elem_id, size_t id_n,
    const uint8_t *classes, size_t cls_n,
    const uint8_t *ancestor_path, size_t anc_n,
    const uint8_t *attrs, size_t attrs_n
) {
    size_t off = 0u, len = sel_len;
    xc_trim(sel, &off, &len);
    if (len == 0u) return 0;
    const uint8_t *s = sel + off;

    if (xc_eq_ci_s(s, len, ":root")) {
        return (tag && xc_eq_ci_s(tag, tag_n, "html")) ? 1 : 0;
    }

    /* Split selector into compound parts + combinators (' ' or '>') */
    const uint8_t *part_p[XC_MAX_SEL_PARTS];
    size_t part_l[XC_MAX_SEL_PARTS];
    uint8_t comb[XC_MAX_SEL_PARTS]; /* combinator preceding part[k] (for k >= 1) */
    size_t n_parts = 0u;

    size_t i = 0u;
    uint8_t pending_comb = 0u;
    while (i < len) {
        int saw_ws = 0;
        while (i < len && xc_is_space(s[i])) { saw_ws = 1; i++; }
        if (i >= len) break;
        if (s[i] == '>') {
            pending_comb = '>';
            i++;
            while (i < len && xc_is_space(s[i])) i++;
            if (i >= len) return 0;
        } else if (s[i] == '+' || s[i] == '~') {
            return 0;
        } else if (saw_ws && n_parts > 0u) {
            pending_comb = ' ';
        }

        size_t ps = i;
        int brk = 0;
        int par = 0;
        uint8_t q = 0u;
        while (i < len) {
            uint8_t c = s[i];
            if (q != 0u) {
                if (c == q) q = 0u;
            } else if (c == '"' || c == '\'') {
                q = c;
            } else if (c == '[') {
                brk++;
            } else if (c == ']' && brk > 0) {
                brk--;
            } else if (c == '(') {
                par++;
            } else if (c == ')' && par > 0) {
                par--;
            } else if (brk == 0 && par == 0 && (xc_is_space(c) || c == '>' || c == '+' || c == '~')) {
                break;
            }
            i++;
        }
        size_t pl = i - ps;
        if (pl == 0u || n_parts >= XC_MAX_SEL_PARTS) return 0;
        part_p[n_parts] = s + ps;
        part_l[n_parts] = pl;
        comb[n_parts] = pending_comb;
        n_parts++;
        pending_comb = 0u;
    }

    if (n_parts == 0u) return 0;

    /* 1. Target element must match rightmost compound selector (including [attr]) */
    if (!xc_compound_matches_full(
            part_p[n_parts - 1u], part_l[n_parts - 1u],
            tag, tag_n, elem_id, id_n, classes, cls_n,
            attrs, attrs_n, 1)) {
        return 0;
    }
    if (n_parts == 1u) return 1;

    /* 2. Split ancestor_path on '>' into bounded segments */
    if (!ancestor_path || anc_n == 0u) return 0;
    const uint8_t *anc_p[XC_MAX_ANC_SEGS];
    size_t anc_l[XC_MAX_ANC_SEGS];
    size_t n_anc = 0u;
    size_t a = 0u;
    while (a < anc_n) {
        size_t seg_s = a;
        while (a < anc_n && ancestor_path[a] != '>') a++;
        size_t seg_o = seg_s, seg_ln = a - seg_s;
        xc_trim(ancestor_path, &seg_o, &seg_ln);
        if (seg_ln > 0u) {
            if (n_anc >= XC_MAX_ANC_SEGS) {
                memmove(anc_p, anc_p + 1, (XC_MAX_ANC_SEGS - 1u) * sizeof(anc_p[0]));
                memmove(anc_l, anc_l + 1, (XC_MAX_ANC_SEGS - 1u) * sizeof(anc_l[0]));
                n_anc = XC_MAX_ANC_SEGS - 1u;
            }
            anc_p[n_anc] = ancestor_path + seg_o;
            anc_l[n_anc] = seg_ln;
            n_anc++;
        }
        if (a < anc_n && ancestor_path[a] == '>') a++;
    }
    if (n_anc == 0u) return 0;

    /* 3. Iterative DP: dp_prev[ai] = whether part[0..p] matches ending at anc[ai] */
    uint8_t dp_prev[XC_MAX_ANC_SEGS];
    uint8_t dp_cur[XC_MAX_ANC_SEGS];
    size_t n_prefix = n_parts - 1u;

    for (size_t ai = 0u; ai < n_anc; ai++) {
        dp_prev[ai] = (uint8_t)xc_match_anc_segment(part_p[0], part_l[0], anc_p[ai], anc_l[ai]);
    }
    for (size_t p = 1u; p < n_prefix; p++) {
        uint8_t seen_any = 0u;
        for (size_t ai = 0u; ai < n_anc; ai++) {
            int ok_prev = 0;
            if (comb[p] == '>') {
                ok_prev = (ai > 0u && dp_prev[ai - 1u]) ? 1 : 0;
            } else {
                ok_prev = seen_any ? 1 : 0;
            }
            dp_cur[ai] = (ok_prev && xc_match_anc_segment(part_p[p], part_l[p], anc_p[ai], anc_l[ai])) ? 1u : 0u;
            if (dp_prev[ai]) seen_any = 1u;
        }
        memcpy(dp_prev, dp_cur, n_anc);
    }

    if (comb[n_parts - 1u] == '>') {
        return dp_prev[n_anc - 1u] ? 1 : 0;
    }
    for (size_t ai = 0u; ai < n_anc; ai++) {
        if (dp_prev[ai]) return 1;
    }
    return 0;
}

static size_t xc_match_sheet_internal(
    const xl_css_sheet *sheet,
    const uint8_t *tag,
    size_t tag_n,
    const uint8_t *elem_id,
    size_t id_n,
    const uint8_t *classes,
    size_t cls_n,
    const uint8_t *ancestor_path,
    size_t anc_n,
    const uint8_t *attrs,
    size_t attrs_n,
    int use_ex,
    uint8_t *out,
    size_t out_cap
) {
    if (!sheet || !out || out_cap == 0u) return 0u;

    /* 1. Start from pre-extracted :root custom properties, then apply matching rules */
    xc_varmap vm = sheet->root_vm;
    xc_decl_list raw_dl = {NULL, 0u, 0u};
    xc_decl_list final_dl = {NULL, 0u, 0u};
    int ok = 1;
    const xc_sheet *sh = &sheet->sh;
    const uint8_t *cp = sheet->clean.p;

    uint32_t tag_hash = (tag && tag_n > 0u) ? xc_fnv1a_ci(tag, tag_n) : 0u;
    uint32_t id_hash = (elem_id && id_n > 0u) ? xc_fnv1a(elem_id, id_n) : 0u;
    uint64_t cls_bloom = 0u;
    if (classes && cls_n > 0u) {
        size_t ci = 0u;
        while (ci < cls_n) {
            while (ci < cls_n && xc_is_space(classes[ci])) ci++;
            size_t cs = ci;
            while (ci < cls_n && !xc_is_space(classes[ci])) ci++;
            if (ci > cs) {
                uint32_t ch = xc_fnv1a(classes + cs, ci - cs);
                cls_bloom |= (1ULL << (ch & 63u));
            }
        }
    }

    for (size_t i = 0u; i < sh->n_rules && ok; i++) {
        const xc_rule *r = &sh->rules[i];
        if (r->sel_kind == 1u && (!tag || tag_n == 0u || r->sel_hash != tag_hash)) continue;
        if (r->sel_kind == 2u && (cls_bloom & (1ULL << (r->sel_hash & 63u))) == 0u) continue;
        if (r->sel_kind == 3u && (!elem_id || id_n == 0u || r->sel_hash != id_hash)) continue;
        int matches = use_ex
            ? xc_selector_matches_ex(
                cp + r->sel_off, r->sel_len,
                tag, tag_n, elem_id, id_n, classes, cls_n,
                ancestor_path, anc_n, attrs, attrs_n
              )
            : xc_selector_matches(
                cp + r->sel_off, r->sel_len,
                tag, tag_n, elem_id, id_n, classes, cls_n
              );
        if (!matches) continue;

        for (size_t j = 0u; j < r->decl_count && ok; j++) {
            const xc_decl *d = &sh->decls[r->decl_start + j];
            if (xc_is_custom_prop(cp + d->prop_off, d->prop_len)) {
                xc_varmap_set(
                    &vm,
                    cp + d->prop_off, d->prop_len,
                    cp + d->val_off, d->val_len,
                    d->spec, d->order, d->important,
                    0u
                );
            } else {
                ok = ok && xc_decl_list_upsert(
                    &raw_dl,
                    cp + d->prop_off, d->prop_len,
                    cp + d->val_off, d->val_len,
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
    return written;
}

XENO_KERNEL_API size_t xl_css_match_sheet(
    const xl_css_sheet *sheet,
    const uint8_t *tag,
    size_t tag_n,
    const uint8_t *elem_id,
    size_t id_n,
    const uint8_t *classes,
    size_t cls_n,
    uint8_t *out,
    size_t out_cap
) {
    return xc_match_sheet_internal(
        sheet, tag, tag_n, elem_id, id_n, classes, cls_n,
        NULL, 0u, NULL, 0u, 0, out, out_cap
    );
}

XENO_KERNEL_API size_t xl_css_match_sheet_ex(
    const xl_css_sheet *sheet,
    const uint8_t *tag,
    size_t tag_n,
    const uint8_t *elem_id,
    size_t id_n,
    const uint8_t *classes,
    size_t cls_n,
    const uint8_t *ancestor_path,
    size_t anc_n,
    const uint8_t *attrs,
    size_t attrs_n,
    uint8_t *out,
    size_t out_cap
) {
    return xc_match_sheet_internal(
        sheet, tag, tag_n, elem_id, id_n, classes, cls_n,
        ancestor_path, anc_n, attrs, attrs_n, 1, out, out_cap
    );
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
    xl_css_sheet *sheet = xl_css_parse_sheet(css, css_n);
    if (!sheet) return 0u;
    size_t written = xl_css_match_sheet(sheet, tag, tag_n, elem_id, id_n, classes, cls_n, out, out_cap);
    xl_css_free_sheet(sheet);
    return written;
}

XENO_KERNEL_API size_t xl_css_match_style_ex(
    const uint8_t *css,
    size_t css_n,
    const uint8_t *tag,
    size_t tag_n,
    const uint8_t *elem_id,
    size_t id_n,
    const uint8_t *classes,
    size_t cls_n,
    const uint8_t *ancestor_path,
    size_t anc_n,
    const uint8_t *attrs,
    size_t attrs_n,
    uint8_t *out,
    size_t out_cap
) {
    if (!css || !out || css_n == 0u || out_cap == 0u || css_n > XC_MAX_INPUT) return 0u;
    xl_css_sheet *sheet = xl_css_parse_sheet(css, css_n);
    if (!sheet) return 0u;
    size_t written = xl_css_match_sheet_ex(
        sheet, tag, tag_n, elem_id, id_n, classes, cls_n,
        ancestor_path, anc_n, attrs, attrs_n, out, out_cap
    );
    xl_css_free_sheet(sheet);
    return written;
}

/* =========================================================================
 * v8.2 #108 — Iterative @media query filter (zero recursion, zero malloc)
 * Evaluates max-width, min-width, prefers-color-scheme, screen/all/print.
 * ========================================================================= */

static int xc_parse_media_px(const uint8_t *s, size_t n, float *px_out) {
    size_t off = 0u, len = n;
    xc_trim(s, &off, &len);
    if (len == 0u) return 0;
    s += off;
    n = len;
    size_t pos = 0u;
    double dv = 0.0;
    if (!xc_parse_number(s, n, &pos, &dv)) return 0;
    if (dv < 0.0 || dv > 1e9) return 0;
    size_t uoff = pos, ulen = n - pos;
    xc_trim(s, &uoff, &ulen);
    if (ulen == 0u || xc_eq_ci_s(s + uoff, ulen, "px")) {
        *px_out = (float)dv;
        return 1;
    }
    if (xc_eq_ci_s(s + uoff, ulen, "rem") || xc_eq_ci_s(s + uoff, ulen, "em")) {
        *px_out = (float)(dv * 16.0);
        return 1;
    }
    return 0;
}

static int xc_eval_media_feature(const uint8_t *feat, size_t fn, float viewport_w, int prefers_dark) {
    size_t off = 0u, len = fn;
    xc_trim(feat, &off, &len);
    if (len == 0u) return 0;
    const uint8_t *s = feat + off;
    const uint8_t *colon = (const uint8_t *)memchr(s, ':', len);
    if (!colon) return 0;
    size_t ko = 0u, kl = (size_t)(colon - s);
    xc_trim(s, &ko, &kl);
    size_t vo = (size_t)(colon - s) + 1u, vl = len - vo;
    xc_trim(s, &vo, &vl);
    if (kl == 0u || vl == 0u) return 0;

    if (xc_eq_ci_s(s + ko, kl, "max-width")) {
        float px = 0.0f;
        if (!xc_parse_media_px(s + vo, vl, &px)) return 0;
        return (xc_is_finite_f(viewport_w) && viewport_w >= 0.0f && viewport_w <= px) ? 1 : 0;
    }
    if (xc_eq_ci_s(s + ko, kl, "min-width")) {
        float px = 0.0f;
        if (!xc_parse_media_px(s + vo, vl, &px)) return 0;
        return (xc_is_finite_f(viewport_w) && viewport_w >= 0.0f && viewport_w >= px) ? 1 : 0;
    }
    if (xc_eq_ci_s(s + ko, kl, "prefers-color-scheme")) {
        if (xc_eq_ci_s(s + vo, vl, "dark")) return prefers_dark ? 1 : 0;
        if (xc_eq_ci_s(s + vo, vl, "light")) return prefers_dark ? 0 : 1;
        return 0;
    }
    return 0;
}

static int xc_eval_media_branch(const uint8_t *q, size_t qn, float viewport_w, int prefers_dark) {
    size_t off = 0u, len = qn;
    xc_trim(q, &off, &len);
    if (len == 0u) return 1;
    const uint8_t *s = q + off;
    size_t i = 0u;
    int negate = 0;

    /* Check leading "only" or "not" */
    if (len >= 5u && xc_eq_ci_s(s, 4u, "only") && xc_is_space(s[4])) {
        i = 4u;
        while (i < len && xc_is_space(s[i])) i++;
    } else if (len >= 4u && xc_eq_ci_s(s, 3u, "not") && xc_is_space(s[3])) {
        negate = 1;
        i = 3u;
        while (i < len && xc_is_space(s[i])) i++;
    }

    int all_ok = 1;
    int saw_term = 0;
    while (i < len) {
        while (i < len && xc_is_space(s[i])) i++;
        if (i >= len) break;
        if (s[i] == '(') {
            size_t fs = i + 1u;
            int pd = 1;
            i++;
            while (i < len && pd > 0) {
                if (s[i] == '(') pd++;
                else if (s[i] == ')') pd--;
                i++;
            }
            if (pd != 0) { all_ok = 0; break; }
            size_t fl = (i - 1u) - fs;
            if (!xc_eval_media_feature(s + fs, fl, viewport_w, prefers_dark)) all_ok = 0;
            saw_term = 1;
        } else {
            size_t ws = i;
            while (i < len && !xc_is_space(s[i]) && s[i] != '(') i++;
            size_t wl = i - ws;
            if (wl == 0u) { i++; continue; }
            if (xc_eq_ci_s(s + ws, wl, "and")) {
                continue;
            }
            saw_term = 1;
            if (xc_eq_ci_s(s + ws, wl, "all") || xc_eq_ci_s(s + ws, wl, "screen")) {
                /* matches */
            } else {
                all_ok = 0;
            }
        }
    }
    if (!saw_term) all_ok = 0;
    return negate ? !all_ok : all_ok;
}

static int xc_eval_media_query(const uint8_t *q, size_t qn, float viewport_w, int prefers_dark) {
    size_t off = 0u, len = qn;
    xc_trim(q, &off, &len);
    if (len == 0u) return 1;
    const uint8_t *s = q + off;
    size_t i = 0u;
    int pd = 0;
    size_t bs = 0u;
    while (i <= len) {
        if (i == len || (s[i] == ',' && pd == 0)) {
            if (xc_eval_media_branch(s + bs, i - bs, viewport_w, prefers_dark)) return 1;
            bs = i + 1u;
        } else if (s[i] == '(') {
            pd++;
        } else if (s[i] == ')' && pd > 0) {
            pd--;
        }
        i++;
    }
    return 0;
}

static int xc_is_media_at_rule(const uint8_t *s, size_t n, const uint8_t **cond_out, size_t *cond_len_out) {
    size_t i = 0u;
    while (i < n) {
        while (i < n && xc_is_space(s[i])) i++;
        if (i + 1u < n && s[i] == '/' && s[i + 1u] == '*') {
            i += 2u;
            while (i + 1u < n && !(s[i] == '*' && s[i + 1u] == '/')) i++;
            i = (i + 1u < n) ? (i + 2u) : n;
            continue;
        }
        break;
    }
    size_t len = n - i;
    while (len > 0u && xc_is_space(s[i + len - 1u])) len--;
    if (len < 6u) return 0;
    const uint8_t *p = s + i;
    if (p[0] != '@' || !xc_eq_ci_s(p + 1u, 5u, "media")) return 0;
    if (len > 6u && !xc_is_space(p[6]) && p[6] != '(') return 0;
    *cond_out = p + 6u;
    *cond_len_out = len - 6u;
    return 1;
}

static int xc_out_append(uint8_t *out, size_t out_cap, size_t *out_n, const uint8_t *src, size_t len) {
    if (len == 0u) return 1;
    if (len > out_cap || *out_n > out_cap - len) return 0;
    memcpy(out + *out_n, src, len);
    *out_n += len;
    return 1;
}

XENO_KERNEL_API size_t xl_css_filter_media(
    const uint8_t *css,
    size_t n,
    float viewport_w,
    int prefers_dark,
    uint8_t *out,
    size_t out_cap
) {
    if (!css || !out || n == 0u || out_cap == 0u || n > XC_MAX_INPUT) return 0u;

    uint8_t active_stk[XC_MAX_DEPTH];
    uint8_t is_media_stk[XC_MAX_DEPTH];
    size_t sp = 0u;
    int cur_active = 1;
    size_t out_n = 0u;
    size_t i = 0u;

    while (i < n) {
        size_t start = i;
        uint8_t quote = 0u;
        uint8_t delim = 0u;

        while (i < n) {
            uint8_t c = css[i];
            if (quote != 0u) {
                if (c == '\\' && i + 1u < n) { i += 2u; continue; }
                if (c == quote) quote = 0u;
                i++;
                continue;
            }
            if (c == '/' && i + 1u < n && css[i + 1u] == '*') {
                i += 2u;
                while (i + 1u < n && !(css[i] == '*' && css[i + 1u] == '/')) i++;
                i = (i + 1u < n) ? (i + 2u) : n;
                continue;
            }
            if (c == '"' || c == '\'') { quote = c; i++; continue; }
            if (c == '{' || c == '}' || c == ';') { delim = c; break; }
            i++;
        }

        size_t seg_len = i - start;
        if (delim == '{') {
            const uint8_t *cond = NULL;
            size_t cond_n = 0u;
            if (xc_is_media_at_rule(css + start, seg_len, &cond, &cond_n)) {
                int cond_ok = cur_active ? xc_eval_media_query(cond, cond_n, viewport_w, prefers_dark) : 0;
                if (sp >= XC_MAX_DEPTH) return 0u;
                is_media_stk[sp] = 1u;
                active_stk[sp] = (uint8_t)cond_ok;
                sp++;
                cur_active = cond_ok;
            } else {
                if (cur_active) {
                    if (!xc_out_append(out, out_cap, &out_n, css + start, seg_len + 1u)) return 0u;
                }
                if (sp >= XC_MAX_DEPTH) return 0u;
                is_media_stk[sp] = 0u;
                active_stk[sp] = (uint8_t)cur_active;
                sp++;
            }
            i++;
        } else if (delim == '}') {
            if (cur_active && seg_len > 0u) {
                if (!xc_out_append(out, out_cap, &out_n, css + start, seg_len)) return 0u;
            }
            if (sp > 0u) {
                sp--;
                int was_media = (int)is_media_stk[sp];
                cur_active = (sp > 0u) ? (int)active_stk[sp - 1u] : 1;
                if (!was_media && cur_active) {
                    uint8_t cb = '}';
                    if (!xc_out_append(out, out_cap, &out_n, &cb, 1u)) return 0u;
                }
            }
            i++;
        } else if (delim == ';') {
            if (cur_active) {
                if (!xc_out_append(out, out_cap, &out_n, css + start, seg_len + 1u)) return 0u;
            }
            i++;
        } else {
            if (cur_active && seg_len > 0u) {
                if (!xc_out_append(out, out_cap, &out_n, css + start, seg_len)) return 0u;
            }
            break;
        }
    }
    return out_n;
}

/* =========================================================================
 * v8.2 #107 — Structural pseudo-class matcher (1-based CSS semantics)
 * Matches: first-child, last-child, only-child, nth-child(odd|even|N)
 * ========================================================================= */

XENO_KERNEL_API int xl_css_match_pseudo(
    const uint8_t *pseudo,
    size_t pseudo_n,
    size_t child_idx,
    size_t sibling_count
) {
    if (!pseudo || pseudo_n == 0u || sibling_count == 0u || child_idx >= sibling_count) {
        return 0;
    }
    size_t off = 0u, len = pseudo_n;
    xc_trim(pseudo, &off, &len);
    if (len == 0u) return 0;
    const uint8_t *p = pseudo + off;
    if (p[0] == ':') {
        p++;
        len--;
        if (len == 0u) return 0;
    }

    size_t pos_1 = child_idx + 1u;
    if (xc_eq_ci_s(p, len, "first-child")) return (child_idx == 0u) ? 1 : 0;
    if (xc_eq_ci_s(p, len, "last-child")) return (pos_1 == sibling_count) ? 1 : 0;
    if (xc_eq_ci_s(p, len, "only-child")) return (sibling_count == 1u && child_idx == 0u) ? 1 : 0;

    if (len > 11u && xc_eq_ci_s(p, 10u, "nth-child(") && p[len - 1u] == ')') {
        size_t ao = 10u, al = len - 11u;
        xc_trim(p, &ao, &al);
        if (al == 0u) return 0;
        const uint8_t *arg = p + ao;
        if (xc_eq_ci_s(arg, al, "odd")) return ((pos_1 % 2u) == 1u) ? 1 : 0;
        if (xc_eq_ci_s(arg, al, "even")) return ((pos_1 % 2u) == 0u) ? 1 : 0;
        size_t val = 0u;
        for (size_t i = 0u; i < al; i++) {
            uint8_t c = arg[i];
            if (c < '0' || c > '9') return 0;
            size_t d = (size_t)(c - '0');
            if (val > (SIZE_MAX - d) / 10u) return 0;
            val = val * 10u + d;
        }
        return (val > 0u && pos_1 == val) ? 1 : 0;
    }
    return 0;
}

/* =========================================================================
 * v11.0 #106 — CSS grid-template-columns parser (px, em, rem, fr, repeat())
 * ========================================================================= */

static int xc_parse_grid_track(const uint8_t *s, size_t n, float *val_out, uint8_t *fr_out) {
    size_t off = 0u, len = n;
    xc_trim(s, &off, &len);
    if (len == 0u) return 0;
    s += off;
    n = len;

    size_t pos = 0u;
    double dv = 0.0;
    if (!xc_parse_number(s, n, &pos, &dv)) return 0;
    if (dv < 0.0 || dv > 100000.0) return 0;
    size_t uoff = pos, ulen = n - pos;
    xc_trim(s, &uoff, &ulen);
    if (xc_eq_ci_s(s + uoff, ulen, "fr")) {
        if (dv <= 0.0) return 0;
        *val_out = (float)dv;
        *fr_out = 1u;
        return 1;
    }
    if (xc_eq_ci_s(s + uoff, ulen, "px") || (ulen == 0u && dv == 0.0)) {
        *val_out = (float)dv;
        *fr_out = 0u;
        return 1;
    }
    if (xc_eq_ci_s(s + uoff, ulen, "rem") || xc_eq_ci_s(s + uoff, ulen, "em")) {
        *val_out = (float)(dv * 16.0);
        *fr_out = 0u;
        return 1;
    }
    return 0;
}

static size_t xc_parse_grid_list(
    const uint8_t *val, size_t n,
    float *track_vals, uint8_t *is_fr,
    size_t cap, size_t count, int allow_repeat
) {
    size_t i = 0u;
    while (i < n && count < cap) {
        while (i < n && xc_is_space(val[i])) i++;
        if (i >= n) break;
        size_t s = i;
        int pd = 0;
        while (i < n) {
            uint8_t c = val[i];
            if (c == '(') pd++;
            else if (c == ')' && pd > 0) pd--;
            else if (xc_is_space(c) && pd == 0) break;
            i++;
        }
        size_t tl = i - s;
        if (tl == 0u) continue;
        if (allow_repeat && tl > 8u && xc_eq_ci_s(val + s, 7u, "repeat(") && val[s + tl - 1u] == ')') {
            const uint8_t *inner = val + s + 7u;
            size_t in_len = tl - 8u;
            const uint8_t *comma = (const uint8_t *)memchr(inner, ',', in_len);
            if (!comma) continue;
            size_t no = 0u, nl = (size_t)(comma - inner);
            xc_trim(inner, &no, &nl);
            size_t reps = 0u;
            int num_ok = (nl > 0u);
            for (size_t k = 0u; k < nl; k++) {
                uint8_t d = inner[no + k];
                if (d < '0' || d > '9') { num_ok = 0; break; }
                reps = reps * 10u + (size_t)(d - '0');
                if (reps > 64u) { num_ok = 0; break; }
            }
            if (!num_ok || reps == 0u) continue;
            size_t po = (size_t)(comma - inner) + 1u;
            size_t pl = in_len - po;
            xc_trim(inner, &po, &pl);
            float pat_v[16];
            uint8_t pat_f[16];
            size_t pat_n = xc_parse_grid_list(inner + po, pl, pat_v, pat_f, 16u, 0u, 0);
            for (size_t r = 0u; r < reps && count < cap; r++) {
                for (size_t p = 0u; p < pat_n && count < cap; p++) {
                    track_vals[count] = pat_v[p];
                    is_fr[count] = pat_f[p];
                    count++;
                }
            }
        } else {
            float tv = 0.0f;
            uint8_t tf = 0u;
            if (xc_parse_grid_track(val + s, tl, &tv, &tf)) {
                track_vals[count] = tv;
                is_fr[count] = tf;
                count++;
            }
        }
    }
    return count;
}

XENO_KERNEL_API size_t xl_css_parse_grid_cols(
    const uint8_t *val,
    size_t n,
    float *track_vals,
    uint8_t *is_fr,
    size_t cap
) {
    if (!val || !track_vals || !is_fr || n == 0u || cap == 0u || n > 1024u) return 0u;
    return xc_parse_grid_list(val, n, track_vals, is_fr, cap, 0u, 1);
}

/* =========================================================================
 * v11.0 #112 — CSS 2D transform parser: translate/translateX/Y, scale/X/Y
 * ========================================================================= */

static int xc_parse_tf_len(const uint8_t *s, size_t n, float *out_px) {
    size_t off = 0u, len = n;
    xc_trim(s, &off, &len);
    if (len == 0u) return 0;
    s += off;
    n = len;
    size_t pos = 0u;
    double dv = 0.0;
    if (!xc_parse_number(s, n, &pos, &dv)) return 0;
    if (dv < -100000.0 || dv > 100000.0) return 0;
    size_t uoff = pos, ulen = n - pos;
    xc_trim(s, &uoff, &ulen);
    if (ulen == 0u || xc_eq_ci_s(s + uoff, ulen, "px")) {
        *out_px = (float)dv;
        return 1;
    }
    if (xc_eq_ci_s(s + uoff, ulen, "rem") || xc_eq_ci_s(s + uoff, ulen, "em")) {
        *out_px = (float)(dv * 16.0);
        return 1;
    }
    return 0;
}

static int xc_parse_tf_num(const uint8_t *s, size_t n, float *out_v) {
    size_t off = 0u, len = n;
    xc_trim(s, &off, &len);
    if (len == 0u) return 0;
    s += off;
    n = len;
    size_t pos = 0u;
    double dv = 0.0;
    if (!xc_parse_number(s, n, &pos, &dv)) return 0;
    while (pos < n && xc_is_space(s[pos])) pos++;
    if (pos != n || dv < -100.0 || dv > 100.0) return 0;
    *out_v = (float)dv;
    return 1;
}

XENO_KERNEL_API int xl_css_parse_transform(
    const uint8_t *val,
    size_t n,
    float *tx_out,
    float *ty_out,
    float *sx_out,
    float *sy_out
) {
    if (!val || n == 0u || n > 1024u) return 0;
    size_t off = 0u, len = n;
    xc_trim(val, &off, &len);
    if (len == 0u) return 0;
    const uint8_t *s = val + off;
    if (xc_eq_ci_s(s, len, "none")) {
        if (tx_out) *tx_out = 0.0f;
        if (ty_out) *ty_out = 0.0f;
        if (sx_out) *sx_out = 1.0f;
        if (sy_out) *sy_out = 1.0f;
        return 1;
    }

    float tx = 0.0f, ty = 0.0f, sx = 1.0f, sy = 1.0f;
    int got_any = 0;
    size_t i = 0u;
    while (i < len) {
        while (i < len && xc_is_space(s[i])) i++;
        if (i >= len) break;
        size_t fn_s = i;
        while (i < len && xc_is_ident(s[i])) i++;
        size_t fn_l = i - fn_s;
        if (fn_l == 0u || i >= len || s[i] != '(') return 0;
        size_t arg_s = i + 1u;
        i++;
        while (i < len && s[i] != ')') i++;
        if (i >= len || s[i] != ')') return 0;
        size_t arg_l = i - arg_s;
        i++; /* skip ')' */

        const uint8_t *fn = s + fn_s;
        const uint8_t *args = s + arg_s;
        const uint8_t *comma = (const uint8_t *)memchr(args, ',', arg_l);

        if (xc_eq_ci_s(fn, fn_l, "translate")) {
            float dx = 0.0f, dy = 0.0f;
            if (comma) {
                size_t a1 = (size_t)(comma - args);
                if (!xc_parse_tf_len(args, a1, &dx) ||
                    !xc_parse_tf_len(comma + 1u, arg_l - a1 - 1u, &dy)) return 0;
            } else {
                if (!xc_parse_tf_len(args, arg_l, &dx)) return 0;
            }
            tx += sx * dx;
            ty += sy * dy;
            got_any = 1;
        } else if (xc_eq_ci_s(fn, fn_l, "translatex")) {
            float dx = 0.0f;
            if (comma || !xc_parse_tf_len(args, arg_l, &dx)) return 0;
            tx += sx * dx;
            got_any = 1;
        } else if (xc_eq_ci_s(fn, fn_l, "translatey")) {
            float dy = 0.0f;
            if (comma || !xc_parse_tf_len(args, arg_l, &dy)) return 0;
            ty += sy * dy;
            got_any = 1;
        } else if (xc_eq_ci_s(fn, fn_l, "scale")) {
            float a = 1.0f, b = 1.0f;
            if (comma) {
                size_t a1 = (size_t)(comma - args);
                if (!xc_parse_tf_num(args, a1, &a) ||
                    !xc_parse_tf_num(comma + 1u, arg_l - a1 - 1u, &b)) return 0;
            } else {
                if (!xc_parse_tf_num(args, arg_l, &a)) return 0;
                b = a;
            }
            sx *= a;
            sy *= b;
            got_any = 1;
        } else if (xc_eq_ci_s(fn, fn_l, "scalex")) {
            float a = 1.0f;
            if (comma || !xc_parse_tf_num(args, arg_l, &a)) return 0;
            sx *= a;
            got_any = 1;
        } else if (xc_eq_ci_s(fn, fn_l, "scaley")) {
            float b = 1.0f;
            if (comma || !xc_parse_tf_num(args, arg_l, &b)) return 0;
            sy *= b;
            got_any = 1;
        } else {
            return 0;
        }
        if (tx > 100000.0f) tx = 100000.0f;
        if (tx < -100000.0f) tx = -100000.0f;
        if (ty > 100000.0f) ty = 100000.0f;
        if (ty < -100000.0f) ty = -100000.0f;
        if (sx > 100.0f) sx = 100.0f;
        if (sx < -100.0f) sx = -100.0f;
        if (sy > 100.0f) sy = 100.0f;
        if (sy < -100.0f) sy = -100.0f;
    }

    if (!got_any) return 0;
    if (tx_out) *tx_out = tx;
    if (ty_out) *ty_out = ty;
    if (sx_out) *sx_out = sx;
    if (sy_out) *sy_out = sy;
    return 1;
}

/* =========================================================================
 * v12.0 #114 — CSS transition timing curve (zero-libm cubic-bezier) & ARGB lerp
 * ========================================================================= */
static double xc_bezier_coord(double u, double p1, double p2) {
    double inv = 1.0 - u;
    return 3.0 * inv * inv * u * p1 + 3.0 * inv * u * u * p2 + u * u * u;
}

static double xc_bezier_deriv(double u, double p1, double p2) {
    double inv = 1.0 - u;
    return 3.0 * inv * inv * p1 + 6.0 * inv * u * (p2 - p1) + 3.0 * u * u * (1.0 - p2);
}

static double xc_eval_cubic_bezier(double t, double x1, double y1, double x2, double y2) {
    double lo = 0.0, hi = 1.0, u = t;
    for (int i = 0; i < 12; i++) {
        double x = xc_bezier_coord(u, x1, x2);
        double err = x - t;
        if (err > -1e-7 && err < 1e-7) break;
        if (err < 0.0) lo = u;
        else hi = u;
        double dx = xc_bezier_deriv(u, x1, x2);
        if (dx > 1e-6) {
            double cand = u - err / dx;
            u = (cand > lo && cand < hi) ? cand : (0.5 * (lo + hi));
        } else {
            u = 0.5 * (lo + hi);
        }
    }
    return xc_bezier_coord(u, y1, y2);
}

static double xc_ease_progress(float progress, int timing_fn) {
    if (progress != progress || progress <= 0.0f) return 0.0;
    if (progress >= 1.0f) return 1.0;
    double t = (double)progress;
    switch (timing_fn) {
    case XL_TIMING_EASE:        return xc_eval_cubic_bezier(t, 0.25, 0.1, 0.25, 1.0);
    case XL_TIMING_EASE_IN:     return xc_eval_cubic_bezier(t, 0.42, 0.0, 1.0, 1.0);
    case XL_TIMING_EASE_OUT:    return xc_eval_cubic_bezier(t, 0.0, 0.0, 0.58, 1.0);
    case XL_TIMING_EASE_IN_OUT: return xc_eval_cubic_bezier(t, 0.42, 0.0, 0.58, 1.0);
    default:                    return t;
    }
}

XENO_KERNEL_API float xl_css_eval_transition(
    float from_val,
    float to_val,
    float progress,
    int timing_fn
) {
    if (!xc_is_finite_f(from_val) || !xc_is_finite_f(to_val)) return from_val;
    if (progress != progress) return from_val;
    double e = xc_ease_progress(progress, timing_fn);
    return (float)((double)from_val + ((double)to_val - (double)from_val) * e);
}

XENO_KERNEL_API uint32_t xl_css_lerp_argb(
    uint32_t from_argb,
    uint32_t to_argb,
    float progress,
    int timing_fn
) {
    if (progress != progress) return from_argb;
    double e = xc_ease_progress(progress, timing_fn);
    uint32_t out = 0u;
    for (int sh = 0; sh <= 24; sh += 8) {
        double c0 = (double)((from_argb >> sh) & 0xFFu);
        double c1 = (double)((to_argb >> sh) & 0xFFu);
        double v = c0 + (c1 - c0) * e;
        if (v < 0.0) v = 0.0;
        else if (v > 255.0) v = 255.0;
        out |= ((uint32_t)(v + 0.5) & 0xFFu) << sh;
    }
    return out;
}
