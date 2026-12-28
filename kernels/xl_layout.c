/* =========================================================================
 * XL-Engine P2 — Block/Inline CSS Box Layout Engine (pure ISO C99)
 *
 * Bridges:
 *   P0 HTML stream -> iterative bounded element tree
 *   P1 xl_css_match_style -> display, width, height, margin, padding, color
 *   P2 Block stacking with CSS vertical margin collapsing + inline line flow
 *   P3 xl_paint_boxes -> RGBA8 framebuffer painting with viewport culling
 *
 * Strict invariants:
 *   - Zero external dependencies, zero recursion, zero unbounded allocations.
 *   - Rejects NULL/NaN/infinite inputs cleanly; caps boxes & depth.
 *   - Compiles cleanly under -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes
 *     and FTLC 0.4.28 (-O3 and -fsanitize=undefined).
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "xeno_kernels.h"

#define XLL_MAX_DEPTH  128u
#define XLL_MAX_BOXES  16384u
#define XLL_MAX_TAG    32u
#define XLL_MAX_ID     64u
#define XLL_MAX_CLASS  128u
#define XLL_STYLE_BUF  2048u

#define XLL_DISP_NONE   0u
#define XLL_DISP_BLOCK  1u
#define XLL_DISP_INLINE 2u

typedef struct {
    char tag[XLL_MAX_TAG];
    size_t tag_n;
    char id[XLL_MAX_ID];
    size_t id_n;
    char cls[XLL_MAX_CLASS];
    size_t cls_n;
    uint8_t display;
    uint8_t is_void;
    uint8_t hidden;
    float width_px;      /* <0 means auto */
    float width_pct;     /* >=0 means % of parent content width */
    float height_px;     /* <0 means auto */
    float mt, mr, mb, ml;
    float pt, pr, pb, pl;
    float font_size;
    uint32_t bg_rgba;
    uint8_t has_bg;
    float text_w;        /* accumulated inline text width estimate */
    /* Layout cursor state within this container */
    float content_x;
    float content_w;
    float cur_y;
    float prev_mb;
    int has_prev_mb;
    float line_x;
    float line_h;
    float start_y;
    float x, y, w, h;
    size_t out_idx;      /* SIZE_MAX if hidden / not emitted */
} xll_frame;

static int xll_is_space(uint8_t c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f';
}

static uint8_t xll_lower(uint8_t c) {
    return (c >= 'A' && c <= 'Z') ? (uint8_t)(c + 32u) : c;
}

static int xll_eq_ci_n(const char *a, size_t an, const char *b, size_t bn) {
    if (an != bn) return 0;
    for (size_t i = 0u; i < an; i++) {
        if (xll_lower((uint8_t)a[i]) != xll_lower((uint8_t)b[i])) return 0;
    }
    return 1;
}

static int xll_eq_ci(const char *a, size_t an, const char *b) {
    return xll_eq_ci_n(a, an, b, strlen(b));
}

static int xll_is_void_tag(const char *tag, size_t n) {
    static const char *const k_void[] = {
        "area", "base", "br", "col", "embed", "hr", "img",
        "input", "link", "meta", "param", "source", "track", "wbr",
    };
    for (size_t i = 0u; i < sizeof(k_void) / sizeof(k_void[0]); i++) {
        if (xll_eq_ci(tag, n, k_void[i])) return 1;
    }
    return 0;
}

static int xll_is_non_rendered_tag(const char *tag, size_t n) {
    static const char *const k_skip[] = {
        "script", "style", "head", "meta", "title", "link", "base", "noscript",
    };
    for (size_t i = 0u; i < sizeof(k_skip) / sizeof(k_skip[0]); i++) {
        if (xll_eq_ci(tag, n, k_skip[i])) return 1;
    }
    return 0;
}

static int xll_is_inline_tag(const char *tag, size_t n) {
    static const char *const k_inl[] = {
        "a", "abbr", "b", "cite", "code", "em", "i", "kbd",
        "label", "mark", "q", "s", "small", "span", "strong",
        "sub", "sup", "time", "u", "var",
    };
    for (size_t i = 0u; i < sizeof(k_inl) / sizeof(k_inl[0]); i++) {
        if (xll_eq_ci(tag, n, k_inl[i])) return 1;
    }
    return 0;
}

static float xll_collapse_pair(float a, float b) {
    /* CSS 2.1 §8.3.1 margin collapsing for two adjacent vertical margins. */
    if (a >= 0.0f && b >= 0.0f) return (a > b) ? a : b;
    if (a < 0.0f && b < 0.0f) return (a < b) ? a : b;
    return a + b;
}

static int xll_hex_val(uint8_t c) {
    if (c >= '0' && c <= '9') return (int)(c - '0');
    if (c >= 'a' && c <= 'f') return (int)(c - 'a' + 10);
    if (c >= 'A' && c <= 'F') return (int)(c - 'A' + 10);
    return -1;
}

static int xll_parse_color(const char *s, size_t n, uint32_t *out) {
    while (n > 0u && xll_is_space((uint8_t)*s)) { s++; n--; }
    while (n > 0u && xll_is_space((uint8_t)s[n - 1u])) n--;
    if (n == 0u) return 0;

    if (s[0] == '#') {
        const char *h = s + 1;
        size_t hn = n - 1u;
        if (hn == 3u) {
            int r = xll_hex_val((uint8_t)h[0]);
            int g = xll_hex_val((uint8_t)h[1]);
            int b = xll_hex_val((uint8_t)h[2]);
            if (r < 0 || g < 0 || b < 0) return 0;
            *out = 0xFF000000u | ((uint32_t)(r * 17) << 16) | ((uint32_t)(g * 17) << 8) | (uint32_t)(b * 17);
            return 1;
        }
        if (hn == 6u) {
            int v[6];
            for (size_t i = 0u; i < 6u; i++) {
                v[i] = xll_hex_val((uint8_t)h[i]);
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
                v[i] = xll_hex_val((uint8_t)h[i]);
                if (v[i] < 0) return 0;
            }
            /* CSS #RRGGBBAA -> internal 0xAARRGGBB */
            uint32_t r = (uint32_t)(v[0] * 16 + v[1]);
            uint32_t g = (uint32_t)(v[2] * 16 + v[3]);
            uint32_t b = (uint32_t)(v[4] * 16 + v[5]);
            uint32_t a = (uint32_t)(v[6] * 16 + v[7]);
            *out = (a << 24) | (r << 16) | (g << 8) | b;
            return 1;
        }
        return 0;
    }

    if (n > 4u && xll_lower((uint8_t)s[0]) == 'r' && xll_lower((uint8_t)s[1]) == 'g'
        && xll_lower((uint8_t)s[2]) == 'b' && s[3] == '(') {
        int vals[3] = {0, 0, 0};
        size_t pos = 4u;
        for (int c = 0; c < 3; c++) {
            while (pos < n && (xll_is_space((uint8_t)s[pos]) || s[pos] == ',')) pos++;
            int v = 0;
            int got = 0;
            while (pos < n && s[pos] >= '0' && s[pos] <= '9') {
                v = v * 10 + (s[pos] - '0');
                pos++;
                got = 1;
                if (v > 255) v = 255;
            }
            if (!got) return 0;
            vals[c] = v;
        }
        *out = 0xFF000000u | ((uint32_t)vals[0] << 16) | ((uint32_t)vals[1] << 8) | (uint32_t)vals[2];
        return 1;
    }

    if (xll_eq_ci(s, n, "black"))   { *out = 0xFF000000u; return 1; }
    if (xll_eq_ci(s, n, "white"))   { *out = 0xFFFFFFFFu; return 1; }
    if (xll_eq_ci(s, n, "red"))     { *out = 0xFFEF4444u; return 1; }
    if (xll_eq_ci(s, n, "green"))   { *out = 0xFF22C55Eu; return 1; }
    if (xll_eq_ci(s, n, "blue"))    { *out = 0xFF3B82F6u; return 1; }
    if (xll_eq_ci(s, n, "gold"))    { *out = 0xFFF2C97Du; return 1; }
    if (xll_eq_ci(s, n, "brass"))   { *out = 0xFFF2C97Du; return 1; }
    if (xll_eq_ci(s, n, "cyan"))    { *out = 0xFF38BDF8u; return 1; }
    if (xll_eq_ci(s, n, "emerald")) { *out = 0xFF34D399u; return 1; }
    if (xll_eq_ci(s, n, "gray") || xll_eq_ci(s, n, "grey")) { *out = 0xFF6B7280u; return 1; }
    if (xll_eq_ci(s, n, "transparent")) { *out = 0x00000000u; return 1; }
    return 0;
}

static int xll_parse_length(const char *s, size_t n, float *val_out, int *is_pct_out) {
    while (n > 0u && xll_is_space((uint8_t)*s)) { s++; n--; }
    while (n > 0u && xll_is_space((uint8_t)s[n - 1u])) n--;
    if (n == 0u) return 0;
    if (xll_eq_ci(s, n, "auto")) return 0;

    size_t pos = 0u;
    int neg = 0;
    if (s[pos] == '-') { neg = 1; pos++; }
    else if (s[pos] == '+') { pos++; }

    float v = 0.0f;
    int digits = 0;
    while (pos < n && s[pos] >= '0' && s[pos] <= '9') {
        v = v * 10.0f + (float)(s[pos] - '0');
        pos++;
        digits = 1;
        if (v > 100000.0f) v = 100000.0f;
    }
    if (pos < n && s[pos] == '.') {
        pos++;
        float scale = 0.1f;
        while (pos < n && s[pos] >= '0' && s[pos] <= '9') {
            v += (float)(s[pos] - '0') * scale;
            scale *= 0.1f;
            pos++;
            digits = 1;
        }
    }
    if (!digits) return 0;
    if (neg) v = -v;

    int is_pct = 0;
    if (pos < n && s[pos] == '%') {
        is_pct = 1;
    } else if (pos + 2u <= n && xll_eq_ci(s + pos, 2u, "em")) {
        v *= 16.0f;
    }
    *val_out = v;
    if (is_pct_out) *is_pct_out = is_pct;
    return 1;
}

static void xll_apply_box_shorthand(
    const char *val, size_t vn,
    float *top, float *right, float *bottom, float *left
) {
    float parts[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    size_t count = 0u;
    size_t i = 0u;
    while (i < vn && count < 4u) {
        while (i < vn && xll_is_space((uint8_t)val[i])) i++;
        size_t s = i;
        while (i < vn && !xll_is_space((uint8_t)val[i])) i++;
        if (i > s) {
            float lv = 0.0f;
            int pct = 0;
            if (xll_parse_length(val + s, i - s, &lv, &pct) && !pct) {
                parts[count++] = lv;
            }
        }
    }
    if (count == 1u) {
        *top = *right = *bottom = *left = parts[0];
    } else if (count == 2u) {
        *top = *bottom = parts[0];
        *right = *left = parts[1];
    } else if (count == 3u) {
        *top = parts[0];
        *right = *left = parts[1];
        *bottom = parts[2];
    } else if (count == 4u) {
        *top = parts[0];
        *right = parts[1];
        *bottom = parts[2];
        *left = parts[3];
    }
}

static void xll_apply_defaults(xll_frame *f) {
    f->display = xll_is_inline_tag(f->tag, f->tag_n) ? XLL_DISP_INLINE : XLL_DISP_BLOCK;
    f->width_px = -1.0f;
    f->width_pct = -1.0f;
    f->height_px = -1.0f;
    f->mt = f->mr = f->mb = f->ml = 0.0f;
    f->pt = f->pr = f->pb = f->pl = 0.0f;
    f->font_size = 15.0f;
    f->bg_rgba = 0xFF141822u;
    f->has_bg = 0u;

    if (xll_eq_ci(f->tag, f->tag_n, "h1")) {
        f->font_size = 32.0f; f->mt = 14.0f; f->mb = 14.0f; f->bg_rgba = 0xFF241E12u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "h2")) {
        f->font_size = 24.0f; f->mt = 12.0f; f->mb = 10.0f; f->bg_rgba = 0xFF1C1F2Au;
    } else if (xll_eq_ci(f->tag, f->tag_n, "h3")) {
        f->font_size = 19.0f; f->mt = 10.0f; f->mb = 8.0f; f->bg_rgba = 0xFF181C26u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "p")) {
        f->mt = 8.0f; f->mb = 8.0f; f->bg_rgba = 0xFF161A24u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "li")) {
        f->mt = 3.0f; f->mb = 3.0f; f->pl = 16.0f; f->bg_rgba = 0xFF141822u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "pre") || xll_eq_ci(f->tag, f->tag_n, "blockquote")) {
        f->mt = 8.0f; f->mb = 8.0f; f->pt = 8.0f; f->pb = 8.0f; f->pl = 12.0f; f->pr = 12.0f;
        f->bg_rgba = 0xFF0E131Cu;
    } else if (xll_eq_ci(f->tag, f->tag_n, "hr")) {
        f->mt = 8.0f; f->mb = 8.0f; f->height_px = 2.0f; f->bg_rgba = 0xFF2B3142u; f->has_bg = 1u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "img")) {
        f->height_px = 64.0f; f->bg_rgba = 0xFF1D2A38u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "body")) {
        f->pt = 16.0f; f->pr = 24.0f; f->pb = 16.0f; f->pl = 24.0f; f->bg_rgba = 0xFF06070Au;
    } else if (xll_eq_ci(f->tag, f->tag_n, "article") || xll_eq_ci(f->tag, f->tag_n, "section")) {
        f->mt = 10.0f; f->mb = 10.0f; f->pt = 10.0f; f->pr = 12.0f; f->pb = 10.0f; f->pl = 12.0f;
        f->bg_rgba = 0xFF121620u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "a")) {
        f->bg_rgba = 0xFF1A2838u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "b") || xll_eq_ci(f->tag, f->tag_n, "strong")) {
        f->bg_rgba = 0xFF262015u;
    }
}

static void xll_apply_css_decls(xll_frame *f, const char *decls, size_t n) {
    size_t i = 0u;
    while (i < n) {
        size_t line_start = i;
        while (i < n && decls[i] != '\n' && decls[i] != ';') i++;
        size_t line_end = i;
        if (i < n) i++;

        const char *line = decls + line_start;
        size_t ln = line_end - line_start;
        const char *colon = (const char *)memchr(line, ':', ln);
        if (!colon) continue;

        const char *prop = line;
        size_t pn = (size_t)(colon - line);
        while (pn > 0u && xll_is_space((uint8_t)*prop)) { prop++; pn--; }
        while (pn > 0u && xll_is_space((uint8_t)prop[pn - 1u])) pn--;

        const char *val = colon + 1;
        size_t vn = ln - (size_t)((colon + 1) - line);
        while (vn > 0u && xll_is_space((uint8_t)*val)) { val++; vn--; }
        while (vn > 0u && xll_is_space((uint8_t)val[vn - 1u])) vn--;
        if (pn == 0u || vn == 0u) continue;

        float lv = 0.0f;
        int pct = 0;
        uint32_t col = 0u;

        if (xll_eq_ci(prop, pn, "display")) {
            if (xll_eq_ci(val, vn, "none")) f->display = XLL_DISP_NONE;
            else if (xll_eq_ci(val, vn, "block")) f->display = XLL_DISP_BLOCK;
            else if (xll_eq_ci(val, vn, "inline") || xll_eq_ci(val, vn, "inline-block")) f->display = XLL_DISP_INLINE;
        } else if (xll_eq_ci(prop, pn, "width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && lv >= 0.0f) {
                if (pct) { f->width_pct = lv; f->width_px = -1.0f; }
                else { f->width_px = lv; f->width_pct = -1.0f; }
            }
        } else if (xll_eq_ci(prop, pn, "height")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) {
                f->height_px = lv;
            }
        } else if (xll_eq_ci(prop, pn, "margin")) {
            xll_apply_box_shorthand(val, vn, &f->mt, &f->mr, &f->mb, &f->ml);
        } else if (xll_eq_ci(prop, pn, "margin-top")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) f->mt = lv;
        } else if (xll_eq_ci(prop, pn, "margin-right")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) f->mr = lv;
        } else if (xll_eq_ci(prop, pn, "margin-bottom")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) f->mb = lv;
        } else if (xll_eq_ci(prop, pn, "margin-left")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) f->ml = lv;
        } else if (xll_eq_ci(prop, pn, "padding")) {
            xll_apply_box_shorthand(val, vn, &f->pt, &f->pr, &f->pb, &f->pl);
            if (f->pt < 0.0f) f->pt = 0.0f;
            if (f->pr < 0.0f) f->pr = 0.0f;
            if (f->pb < 0.0f) f->pb = 0.0f;
            if (f->pl < 0.0f) f->pl = 0.0f;
        } else if (xll_eq_ci(prop, pn, "padding-top")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->pt = lv;
        } else if (xll_eq_ci(prop, pn, "padding-right")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->pr = lv;
        } else if (xll_eq_ci(prop, pn, "padding-bottom")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->pb = lv;
        } else if (xll_eq_ci(prop, pn, "padding-left")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->pl = lv;
        } else if (xll_eq_ci(prop, pn, "font-size")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 6.0f && lv <= 160.0f) {
                f->font_size = lv;
            }
        } else if (xll_eq_ci(prop, pn, "background-color") || xll_eq_ci(prop, pn, "background")) {
            if (xll_parse_color(val, vn, &col)) {
                f->bg_rgba = col;
                f->has_bg = 1u;
            }
        }
    }
}

static void xll_extract_attr(
    const char *attrs, size_t attrs_n,
    const char *name, char *dst, size_t dst_cap, size_t *dst_len
) {
    *dst_len = 0u;
    dst[0] = '\0';
    size_t i = 0u;
    while (i < attrs_n) {
        while (i < attrs_n && xll_is_space((uint8_t)attrs[i])) i++;
        size_t ns = i;
        while (i < attrs_n && attrs[i] != '=' && attrs[i] != '>' && !xll_is_space((uint8_t)attrs[i])) i++;
        size_t nn = i - ns;
        while (i < attrs_n && xll_is_space((uint8_t)attrs[i])) i++;
        size_t vs = 0u, vn = 0u;
        if (i < attrs_n && attrs[i] == '=') {
            i++;
            while (i < attrs_n && xll_is_space((uint8_t)attrs[i])) i++;
            if (i < attrs_n && (attrs[i] == '"' || attrs[i] == '\'')) {
                char q = attrs[i++];
                vs = i;
                while (i < attrs_n && attrs[i] != q) i++;
                vn = i - vs;
                if (i < attrs_n) i++;
            } else {
                vs = i;
                while (i < attrs_n && !xll_is_space((uint8_t)attrs[i])) i++;
                vn = i - vs;
            }
        }
        if (nn > 0u && xll_eq_ci(attrs + ns, nn, name)) {
            size_t copy = (vn < dst_cap - 1u) ? vn : (dst_cap - 1u);
            if (copy > 0u) memcpy(dst, attrs + vs, copy);
            dst[copy] = '\0';
            *dst_len = copy;
            return;
        }
    }
}

XENO_KERNEL_API size_t xl_layout_collapse_margins(
    const float *mt,
    const float *mb,
    const float *heights,
    float *y_top,
    float *y_bot,
    size_t n
) {
    if (!mt || !mb || !heights || !y_top || !y_bot || n == 0u) return 0u;
    float cur_y = 0.0f;
    for (size_t i = 0u; i < n; i++) {
        float gap = (i == 0u) ? mt[i] : xll_collapse_pair(mb[i - 1u], mt[i]);
        cur_y += gap;
        float h = (heights[i] > 0.0f) ? heights[i] : 0.0f;
        y_top[i] = cur_y;
        y_bot[i] = cur_y + h;
        cur_y += h;
    }
    return n;
}

typedef struct {
    float *x_out, *y_out, *w_out, *h_out;
    uint32_t *rgba_out;
    uint8_t *vis_out;
    size_t cap;
    size_t count;
    float scroll_y;
    float view_h;
} xll_emit_ctx;

static size_t xll_emit_box(xll_emit_ctx *ec, float x, float y, float w, float h, uint32_t rgba) {
    size_t idx = ec->count++;
    if (idx < ec->cap) {
        if (ec->x_out) ec->x_out[idx] = x;
        if (ec->y_out) ec->y_out[idx] = y;
        if (ec->w_out) ec->w_out[idx] = w;
        if (ec->h_out) ec->h_out[idx] = h;
        if (ec->rgba_out) ec->rgba_out[idx] = rgba;
        if (ec->vis_out) {
            int vis = (h > 0.0f && w > 0.0f && (y + h) >= ec->scroll_y && y <= (ec->scroll_y + ec->view_h));
            ec->vis_out[idx] = vis ? 1u : 0u;
        }
    }
    return idx;
}

static void xll_finalize_box(xll_frame *f, xll_frame *parent, xll_emit_ctx *ec) {
    if (f->hidden || f->display == XLL_DISP_NONE) return;

    /* Flush any trailing inline line inside this block box */
    if (f->display == XLL_DISP_BLOCK && f->line_h > 0.0f) {
        f->cur_y += f->line_h;
        f->line_x = 0.0f;
        f->line_h = 0.0f;
    }

    if (f->display == XLL_DISP_BLOCK) {
        float used_h = f->cur_y - f->start_y;
        float text_lines_h = 0.0f;
        if (f->text_w > 0.0f && f->content_w > 1.0f) {
            int lines = (int)((f->text_w + f->content_w - 0.001f) / f->content_w);
            if (lines < 1) lines = 1;
            text_lines_h = (float)lines * (f->font_size * 1.35f);
        }
        float inner_h = (used_h > text_lines_h) ? used_h : text_lines_h;
        if (f->height_px >= 0.0f) {
            f->h = f->height_px + f->pt + f->pb;
        } else {
            f->h = inner_h + f->pt + f->pb;
            if (f->h < f->font_size * 1.2f && f->has_bg) {
                f->h = f->font_size * 1.2f + f->pt + f->pb;
            }
        }
        if (f->out_idx < ec->cap) {
            if (ec->x_out) ec->x_out[f->out_idx] = f->x;
            if (ec->y_out) ec->y_out[f->out_idx] = f->y;
            if (ec->w_out) ec->w_out[f->out_idx] = f->w;
            if (ec->h_out) ec->h_out[f->out_idx] = f->h;
            if (ec->rgba_out) ec->rgba_out[f->out_idx] = f->bg_rgba;
            if (ec->vis_out) {
                int vis = (f->h > 0.0f && f->w > 0.0f
                           && (f->y + f->h) >= ec->scroll_y
                           && f->y <= (ec->scroll_y + ec->view_h));
                ec->vis_out[f->out_idx] = vis ? 1u : 0u;
            }
        }
        if (parent) {
            parent->cur_y = f->y + f->h;
            parent->prev_mb = f->mb;
            parent->has_prev_mb = 1;
        }
    } else if (f->display == XLL_DISP_INLINE && parent) {
        float box_w = f->text_w + f->pl + f->pr;
        if (f->width_px >= 0.0f) box_w = f->width_px + f->pl + f->pr;
        if (box_w < 8.0f) box_w = 8.0f;
        float line_h = f->font_size * 1.35f + f->pt + f->pb;
        if (f->height_px >= 0.0f) line_h = f->height_px + f->pt + f->pb;

        /* Wrap to next line if inline box overflows parent content width */
        if (parent->line_x > 0.0f && parent->line_x + box_w > parent->content_w) {
            parent->cur_y += parent->line_h;
            parent->line_x = 0.0f;
            parent->line_h = 0.0f;
        }
        f->x = parent->content_x + parent->line_x + f->ml;
        f->y = parent->cur_y;
        f->w = (box_w > parent->content_w) ? parent->content_w : box_w;
        f->h = line_h;
        parent->line_x += f->w + f->ml + f->mr;
        if (f->h > parent->line_h) parent->line_h = f->h;

        if (f->out_idx < ec->cap) {
            if (ec->x_out) ec->x_out[f->out_idx] = f->x;
            if (ec->y_out) ec->y_out[f->out_idx] = f->y;
            if (ec->w_out) ec->w_out[f->out_idx] = f->w;
            if (ec->h_out) ec->h_out[f->out_idx] = f->h;
            if (ec->rgba_out) ec->rgba_out[f->out_idx] = f->bg_rgba;
            if (ec->vis_out) {
                int vis = (f->h > 0.0f && f->w > 0.0f
                           && (f->y + f->h) >= ec->scroll_y
                           && f->y <= (ec->scroll_y + ec->view_h));
                ec->vis_out[f->out_idx] = vis ? 1u : 0u;
            }
        }
    }
}

XENO_KERNEL_API size_t xl_layout_doc_boxes(
    const uint8_t *html,
    size_t html_n,
    const uint8_t *css,
    size_t css_n,
    float viewport_w,
    float scroll_y,
    float view_h,
    float *x_out,
    float *y_out,
    float *w_out,
    float *h_out,
    uint32_t *rgba_out,
    uint8_t *visible_out,
    size_t cap
) {
    if (!html || html_n == 0u) return 0u;
    if (!(viewport_w == viewport_w) || viewport_w <= 0.0f) viewport_w = 1200.0f;
    if (!(scroll_y == scroll_y)) scroll_y = 0.0f;
    if (!(view_h == view_h) || view_h < 0.0f) view_h = 0.0f;

    xll_frame *stack = (xll_frame *)calloc(XLL_MAX_DEPTH, sizeof(xll_frame));
    char *style_buf = (char *)malloc(XLL_STYLE_BUF);
    if (!stack || !style_buf) {
        free(stack);
        free(style_buf);
        return 0u;
    }

    xll_emit_ctx ec;
    ec.x_out = x_out;
    ec.y_out = y_out;
    ec.w_out = w_out;
    ec.h_out = h_out;
    ec.rgba_out = rgba_out;
    ec.vis_out = visible_out;
    ec.cap = cap;
    ec.count = 0u;
    ec.scroll_y = scroll_y;
    ec.view_h = view_h;

    /* Root viewport containing block */
    size_t sp = 1u;
    stack[0].display = XLL_DISP_BLOCK;
    stack[0].content_x = 0.0f;
    stack[0].content_w = viewport_w;
    stack[0].cur_y = 0.0f;
    stack[0].start_y = 0.0f;
    stack[0].out_idx = SIZE_MAX;

    size_t i = 0u;
    while (i < html_n && ec.count < XLL_MAX_BOXES) {
        if (html[i] == '<') {
            /* Comment <!-- ... --> */
            if (i + 3u < html_n && html[i + 1u] == '!' && html[i + 2u] == '-' && html[i + 3u] == '-') {
                i += 4u;
                while (i + 2u < html_n && !(html[i] == '-' && html[i + 1u] == '-' && html[i + 2u] == '>')) i++;
                i = (i + 3u <= html_n) ? (i + 3u) : html_n;
                continue;
            }
            /* Declaration <!DOCTYPE ...> or <?...?> */
            if (i + 1u < html_n && (html[i + 1u] == '!' || html[i + 1u] == '?')) {
                while (i < html_n && html[i] != '>') i++;
                if (i < html_n) i++;
                continue;
            }
            /* Closing tag </tag> */
            if (i + 1u < html_n && html[i + 1u] == '/') {
                size_t j = i + 2u;
                while (j < html_n && xll_is_space(html[j])) j++;
                size_t ts = j;
                while (j < html_n && !xll_is_space(html[j]) && html[j] != '>') j++;
                size_t tn = j - ts;
                while (j < html_n && html[j] != '>') j++;
                i = (j < html_n) ? (j + 1u) : html_n;

                /* Find matching open element on stack (bounded) */
                if (tn > 0u && sp > 1u) {
                    size_t match = 0u;
                    for (size_t k = sp - 1u; k >= 1u; k--) {
                        if (xll_eq_ci_n(stack[k].tag, stack[k].tag_n, (const char *)(html + ts), tn)) {
                            match = k;
                            break;
                        }
                        if (k == 1u) break;
                    }
                    if (match >= 1u) {
                        while (sp > match) {
                            xll_frame *top = &stack[sp - 1u];
                            xll_frame *par = &stack[sp - 2u];
                            xll_finalize_box(top, par, &ec);
                            sp--;
                        }
                    }
                }
                continue;
            }
            /* Opening tag <tag ...> */
            size_t j = i + 1u;
            while (j < html_n && xll_is_space(html[j])) j++;
            size_t ts = j;
            while (j < html_n && !xll_is_space(html[j]) && html[j] != '>' && html[j] != '/') j++;
            size_t tn = j - ts;
            size_t attrs_s = j;
            int in_q = 0;
            char qch = 0;
            while (j < html_n) {
                char ch = (char)html[j];
                if (in_q) {
                    if (ch == qch) in_q = 0;
                } else {
                    if (ch == '"' || ch == '\'') { in_q = 1; qch = ch; }
                    else if (ch == '>') break;
                }
                j++;
            }
            size_t attrs_e = j;
            int self_close = (attrs_e > attrs_s && html[attrs_e - 1u] == '/');
            i = (j < html_n) ? (j + 1u) : html_n;

            if (tn == 0u || sp >= XLL_MAX_DEPTH) continue;

            xll_frame *par = &stack[sp - 1u];
            xll_frame *f = &stack[sp];
            memset(f, 0, sizeof(*f));
            f->out_idx = SIZE_MAX;

            size_t tcopy = (tn < XLL_MAX_TAG - 1u) ? tn : (XLL_MAX_TAG - 1u);
            for (size_t k = 0u; k < tcopy; k++) f->tag[k] = (char)xll_lower(html[ts + k]);
            f->tag[tcopy] = '\0';
            f->tag_n = tcopy;
            f->is_void = (uint8_t)(self_close || xll_is_void_tag(f->tag, f->tag_n));
            f->hidden = (uint8_t)(par->hidden || xll_is_non_rendered_tag(f->tag, f->tag_n));

            if (!f->hidden) {
                xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "id", f->id, XLL_MAX_ID, &f->id_n);
                xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "class", f->cls, XLL_MAX_CLASS, &f->cls_n);
                xll_apply_defaults(f);

                if (css && css_n > 0u) {
                    size_t mn = xl_css_match_style(
                        css, css_n,
                        (const uint8_t *)f->tag, f->tag_n,
                        (const uint8_t *)f->id, f->id_n,
                        (const uint8_t *)f->cls, f->cls_n,
                        (uint8_t *)style_buf, XLL_STYLE_BUF
                    );
                    if (mn > 0u) xll_apply_css_decls(f, style_buf, mn);
                }

                /* Inline style="..." overrides stylesheet */
                char inline_style[512];
                size_t isn = 0u;
                xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "style", inline_style, sizeof(inline_style), &isn);
                if (isn > 0u) xll_apply_css_decls(f, inline_style, isn);

                if (f->display == XLL_DISP_NONE) {
                    f->hidden = 1u;
                }
            }

            if (!f->hidden) {
                if (f->display == XLL_DISP_BLOCK) {
                    /* Flush any open inline run in parent */
                    if (par->line_h > 0.0f) {
                        par->cur_y += par->line_h;
                        par->line_x = 0.0f;
                        par->line_h = 0.0f;
                    }
                    float gap = par->has_prev_mb ? xll_collapse_pair(par->prev_mb, f->mt) : f->mt;
                    f->x = par->content_x + f->ml;
                    f->y = par->cur_y + gap;
                    float avail_w = par->content_w - f->ml - f->mr;
                    if (avail_w < 0.0f) avail_w = 0.0f;
                    if (f->width_px >= 0.0f) f->w = f->width_px + f->pl + f->pr;
                    else if (f->width_pct >= 0.0f) f->w = avail_w * (f->width_pct / 100.0f);
                    else f->w = avail_w;

                    f->content_x = f->x + f->pl;
                    f->content_w = f->w - f->pl - f->pr;
                    if (f->content_w < 0.0f) f->content_w = 0.0f;
                    f->start_y = f->y + f->pt;
                    f->cur_y = f->start_y;
                    f->out_idx = xll_emit_box(&ec, f->x, f->y, f->w, 0.0f, f->bg_rgba);
                } else {
                    f->out_idx = xll_emit_box(&ec, par->content_x, par->cur_y, 0.0f, 0.0f, f->bg_rgba);
                }
            }

            if (f->is_void) {
                xll_finalize_box(f, par, &ec);
            } else {
                sp++;
            }
            continue;
        }

        /* Text run */
        size_t s = i;
        while (i < html_n && html[i] != '<') i++;
        xll_frame *top = &stack[sp - 1u];
        if (!top->hidden && i > s) {
            size_t non_ws = 0u;
            int prev_sp = 1;
            for (size_t k = s; k < i; k++) {
                if (xll_is_space(html[k])) {
                    if (!prev_sp) { non_ws++; prev_sp = 1; }
                } else {
                    non_ws++;
                    prev_sp = 0;
                }
            }
            if (non_ws > 0u) {
                float approx_char_w = (top->font_size > 0.0f ? top->font_size : 15.0f) * 0.56f;
                top->text_w += (float)non_ws * approx_char_w;
            }
        }
    }

    /* Close remaining open elements cleanly */
    while (sp > 1u) {
        xll_finalize_box(&stack[sp - 1u], &stack[sp - 2u], &ec);
        sp--;
    }

    free(stack);
    free(style_buf);
    return ec.count;
}

XENO_KERNEL_API int xl_layout_paint_doc(
    const uint8_t *html,
    size_t html_n,
    const uint8_t *css,
    size_t css_n,
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float scroll_y,
    size_t *visible_out
) {
    if (!html || !fb || fb_w == 0u || fb_h == 0u) {
        if (visible_out) *visible_out = 0u;
        return 0;
    }
    size_t cap = XLL_MAX_BOXES;
    float *xs = (float *)malloc(cap * sizeof(float));
    float *ys = (float *)malloc(cap * sizeof(float));
    float *ws = (float *)malloc(cap * sizeof(float));
    float *hs = (float *)malloc(cap * sizeof(float));
    uint32_t *cs = (uint32_t *)malloc(cap * sizeof(uint32_t));
    uint8_t *vis = (uint8_t *)malloc(cap);
    if (!xs || !ys || !ws || !hs || !cs || !vis) {
        free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
        if (visible_out) *visible_out = 0u;
        return 0;
    }

    size_t total = xl_layout_doc_boxes(
        html, html_n, css, css_n,
        (float)fb_w, scroll_y, (float)fb_h,
        xs, ys, ws, hs, cs, vis, cap
    );
    if (total > cap) total = cap;

    /* Compact only visible boxes & shift by -scroll_y for xl_paint_boxes */
    size_t nv = 0u;
    for (size_t i = 0u; i < total; i++) {
        if (vis[i]) {
            xs[nv] = xs[i];
            ys[nv] = ys[i] - scroll_y;
            ws[nv] = ws[i];
            hs[nv] = hs[i];
            cs[nv] = cs[i];
            nv++;
        }
    }
    if (visible_out) *visible_out = nv;
    int painted = 0;
    if (nv > 0u) {
        painted = xl_paint_boxes(fb, fb_w, fb_h, xs, ys, ws, hs, cs, nv);
    }

    free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
    return painted;
}
