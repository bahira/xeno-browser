/* =========================================================================
 * XL-Engine P2/P3 — CSS Box, Flex & Text Layout Engine (pure ISO C99)
 *
 * Bridges:
 *   P0 HTML stream -> iterative bounded element tree + <style> extraction
 *   P1 xl_css_match_style / xl_css_merge_inline / xl_css_extract_vars
 *   P2 Block stacking with CSS vertical margin collapsing, inline line flow,
 *      display: flex (row|column, gap, justify-content), box-sizing, min/max
 *   P3 xl_paint_boxes / xl_paint_rounded_rect / xl_paint_border / xl_paint_text
 *
 * Strict invariants:
 *   - Zero external dependencies, zero recursion, zero unbounded allocations.
 *   - Rejects NULL/NaN/infinite inputs cleanly; caps boxes, depth & text pool.
 *   - Compiles cleanly under -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes
 *     and FTLC 0.4.28 (-O3).
 * ========================================================================= */

#include <limits.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "xeno_kernels.h"

#define XLL_MAX_DEPTH       128u
#define XLL_MAX_BOXES       16384u
#define XLL_MAX_TAG         32u
#define XLL_MAX_ID          64u
#define XLL_MAX_CLASS       128u
#define XLL_STYLE_BUF       4096u
#define XLL_VARS_BUF        4096u
#define XLL_MAX_STYLE_BYTES (256u * 1024u)
#define XLL_TEXT_POOL_CAP   (256u * 1024u)
#define XLL_MAX_BOX_TEXT    256u

#define XLL_DISP_NONE   0u
#define XLL_DISP_BLOCK  1u
#define XLL_DISP_INLINE 2u
#define XLL_DISP_FLEX   3u
#define XLL_DISP_GRID   4u

#define XLL_MAX_GRID_COLS 32u

#define XLL_FLEX_ROW    0u
#define XLL_FLEX_COL    1u

#define XLL_JC_START    0u
#define XLL_JC_CENTER   1u
#define XLL_JC_BETWEEN  2u

#define XLL_AI_START    0u
#define XLL_AI_CENTER   1u
#define XLL_AI_END      2u
#define XLL_AI_STRETCH  3u

#define XLL_ALIGN_LEFT   0u
#define XLL_ALIGN_CENTER 1u
#define XLL_ALIGN_RIGHT  2u

#define XLL_TD_UNDERLINE 1u

#define XLL_LIST_NONE   0u
#define XLL_LIST_UL     1u
#define XLL_LIST_OL     2u

#define XLL_POS_STATIC   0u
#define XLL_POS_RELATIVE 1u
#define XLL_POS_ABSOLUTE 2u

#define XLL_POS_SET_TOP    1u
#define XLL_POS_SET_RIGHT  2u
#define XLL_POS_SET_BOTTOM 4u
#define XLL_POS_SET_LEFT   8u

typedef struct {
    float x, y, w, h;
    float pl, pr, pt, pb;
    float border_w;
    float bt, br, bb, bl;
    float border_radius;
    float min_w, max_w;
    float mt, mb, ml, mr;
    float pos_top, pos_right, pos_bottom, pos_left;
    float flex_grow;
    float font_size;
    int32_t z_index;
    uint32_t bg_rgba;
    uint32_t border_rgba;
    uint32_t fg_rgba;
    uint32_t text_off;
    uint16_t text_len;
    uint16_t marker_num;
    uint8_t has_fg;
    uint8_t has_border;
    uint8_t has_explicit_w;
    uint8_t vis;
    uint8_t vis_hidden;
    uint8_t display;
    uint8_t text_align;
    uint8_t text_deco;
    uint8_t marker_kind;
    uint8_t position;
    uint8_t pos_set;
    uint8_t overflow_hidden;
    uint8_t is_table_row;
    uint8_t is_img;
    uint8_t has_transform;
    float tx, ty, sx, sy;
    size_t parent_idx;
    size_t first_child;
    size_t last_child;
    size_t next_sibling;
} xll_box_meta;

typedef struct {
    char tag[XLL_MAX_TAG];
    size_t tag_n;
    char id[XLL_MAX_ID];
    size_t id_n;
    char cls[XLL_MAX_CLASS];
    size_t cls_n;
    uint8_t display;
    uint8_t flex_dir;
    uint8_t flex_wrap;
    uint8_t justify;
    uint8_t align_items;
    uint8_t border_box;
    uint8_t is_void;
    uint8_t hidden;
    uint8_t vis_hidden;
    uint8_t text_align;
    uint8_t text_deco;
    uint8_t list_kind;
    uint8_t marker_kind;
    uint8_t position;
    uint8_t pos_set;
    uint8_t overflow_hidden;
    uint8_t is_table_row;
    uint8_t is_img;
    uint8_t has_z_index;
    uint16_t list_counter;
    uint16_t marker_num;
    int32_t z_index;
    float pos_top, pos_right, pos_bottom, pos_left;
    float width_px;      /* <0 means auto */
    float width_pct;     /* >=0 means % of parent content width */
    float min_w_px;      /* <0 means unset */
    float min_w_pct;     /* <0 means unset */
    float max_w_px;      /* <0 means unset */
    float max_w_pct;     /* <0 means unset */
    float height_px;     /* <0 means auto */
    float flex_grow;
    float gap;
    float col_gap;
    float row_gap;
    float grid_vals[XLL_MAX_GRID_COLS];
    uint8_t grid_is_fr[XLL_MAX_GRID_COLS];
    uint8_t grid_ncols;
    uint8_t has_transform;
    float tx, ty, sx, sy;
    float mt, mr, mb, ml;
    float pt, pr, pb, pl;
    float border_w;
    float bt, br, bb, bl;
    float border_radius;
    float opacity;
    float eff_opacity;
    uint32_t border_rgba;
    uint8_t has_border;
    float font_size;
    uint32_t bg_rgba;
    uint8_t has_bg;
    uint32_t fg_rgba;
    uint8_t has_fg;
    float text_w;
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

static int xll_is_finite_f(float v) {
    return isfinite(v) ? 1 : 0;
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

static int xll_contains_var_ci(const char *s, size_t n) {
    if (!s || n < 4u) return 0;
    for (size_t i = 0u; i + 4u <= n; i++) {
        if (xll_lower((uint8_t)s[i]) == 'v' &&
            xll_lower((uint8_t)s[i + 1u]) == 'a' &&
            xll_lower((uint8_t)s[i + 2u]) == 'r' &&
            s[i + 3u] == '(') {
            return 1;
        }
    }
    return 0;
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

static int xll_is_raw_text_tag(const char *tag, size_t n) {
    return xll_eq_ci(tag, n, "script") || xll_eq_ci(tag, n, "style") ||
           xll_eq_ci(tag, n, "textarea") || xll_eq_ci(tag, n, "title");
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
    if (a >= 0.0f && b >= 0.0f) return (a > b) ? a : b;
    if (a < 0.0f && b < 0.0f) return (a < b) ? a : b;
    return a + b;
}

static int xll_parse_length(const char *s, size_t n, float *val_out, int *is_pct_out) {
    while (n > 0u && xll_is_space((uint8_t)*s)) { s++; n--; }
    while (n > 0u && xll_is_space((uint8_t)s[n - 1u])) n--;
    if (n == 0u) return 0;
    if (xll_eq_ci(s, n, "auto") || xll_eq_ci(s, n, "none")) return 0;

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
    } else if ((pos + 3u <= n && xll_eq_ci(s + pos, 3u, "rem")) ||
               (pos + 2u <= n && xll_eq_ci(s + pos, 2u, "em"))) {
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

static uint32_t xll_apply_opacity(uint32_t rgba, float op) {
    if (op >= 1.0f) return rgba;
    if (op <= 0.0f) return rgba & 0x00FFFFFFu;
    uint32_t a = (rgba >> 24) & 0xFFu;
    uint32_t na = (uint32_t)((float)a * op + 0.5f);
    if (na > 255u) na = 255u;
    return (na << 24) | (rgba & 0x00FFFFFFu);
}

static void xll_parse_border_side_shorthand(xll_frame *f, float *side_w, const char *val, size_t vn) {
    size_t i = 0u;
    while (i < vn) {
        while (i < vn && xll_is_space((uint8_t)val[i])) i++;
        if (i >= vn) break;
        size_t s = i;
        int paren = 0;
        while (i < vn) {
            char c = val[i];
            if (c == '(') paren++;
            else if (c == ')' && paren > 0) paren--;
            else if (xll_is_space((uint8_t)c) && paren == 0) break;
            i++;
        }
        size_t tl = i - s;
        if (tl == 0u) continue;
        if (xll_eq_ci(val + s, tl, "none")) {
            *side_w = 0.0f;
            return;
        }
        if (xll_eq_ci(val + s, tl, "solid") || xll_eq_ci(val + s, tl, "dashed") ||
            xll_eq_ci(val + s, tl, "dotted") || xll_eq_ci(val + s, tl, "double")) {
            continue;
        }
        float lv = 0.0f;
        int pct = 0;
        uint32_t col = 0u;
        if (xll_parse_length(val + s, tl, &lv, &pct) && !pct && lv >= 0.0f) {
            *side_w = lv;
        } else if (xl_css_parse_color((const uint8_t *)(val + s), tl, &col)) {
            f->border_rgba = col;
            f->has_border = 1u;
        }
    }
}

static void xll_parse_border_shorthand(xll_frame *f, const char *val, size_t vn) {
    size_t i = 0u;
    while (i < vn) {
        while (i < vn && xll_is_space((uint8_t)val[i])) i++;
        if (i >= vn) break;
        size_t s = i;
        int paren = 0;
        while (i < vn) {
            char c = val[i];
            if (c == '(') paren++;
            else if (c == ')' && paren > 0) paren--;
            else if (xll_is_space((uint8_t)c) && paren == 0) break;
            i++;
        }
        size_t tl = i - s;
        if (tl == 0u) continue;
        if (xll_eq_ci(val + s, tl, "none")) {
            f->border_w = 0.0f;
            f->bt = f->br = f->bb = f->bl = 0.0f;
            f->has_border = 0u;
            return;
        }
        if (xll_eq_ci(val + s, tl, "solid") || xll_eq_ci(val + s, tl, "dashed") ||
            xll_eq_ci(val + s, tl, "dotted") || xll_eq_ci(val + s, tl, "double")) {
            continue;
        }
        float lv = 0.0f;
        int pct = 0;
        uint32_t col = 0u;
        if (xll_parse_length(val + s, tl, &lv, &pct) && !pct && lv >= 0.0f) {
            f->border_w = lv;
            f->bt = f->br = f->bb = f->bl = lv;
        } else if (xl_css_parse_color((const uint8_t *)(val + s), tl, &col)) {
            f->border_rgba = col;
            f->has_border = 1u;
        }
    }
}

static void xll_apply_defaults(xll_frame *f) {
    f->display = xll_is_inline_tag(f->tag, f->tag_n) ? XLL_DISP_INLINE : XLL_DISP_BLOCK;
    f->flex_dir = XLL_FLEX_ROW;
    f->flex_wrap = 0u;
    f->justify = XLL_JC_START;
    f->align_items = XLL_AI_START;
    f->border_box = 0u;
    f->width_px = -1.0f;
    f->width_pct = -1.0f;
    f->min_w_px = -1.0f;
    f->min_w_pct = -1.0f;
    f->max_w_px = -1.0f;
    f->max_w_pct = -1.0f;
    f->height_px = -1.0f;
    f->flex_grow = 0.0f;
    f->gap = 0.0f;
    f->col_gap = 0.0f;
    f->row_gap = 0.0f;
    f->grid_ncols = 0u;
    f->has_transform = 0u;
    f->tx = 0.0f; f->ty = 0.0f; f->sx = 1.0f; f->sy = 1.0f;
    f->mt = f->mr = f->mb = f->ml = 0.0f;
    f->pt = f->pr = f->pb = f->pl = 0.0f;
    f->border_w = 0.0f;
    f->bt = f->br = f->bb = f->bl = 0.0f;
    f->border_radius = 0.0f;
    f->opacity = 1.0f;
    f->eff_opacity = 1.0f;
    f->border_rgba = 0u;
    f->has_border = 0u;
    f->font_size = 15.0f;
    f->bg_rgba = 0xFF141822u;
    f->has_bg = 0u;
    f->fg_rgba = 0xFFE8ECF4u;
    f->has_fg = 0u;
    f->list_kind = XLL_LIST_NONE;
    f->list_counter = 0u;
    f->marker_kind = XLL_LIST_NONE;
    f->marker_num = 0u;
    f->position = XLL_POS_STATIC;
    f->pos_set = 0u;
    f->pos_top = f->pos_right = f->pos_bottom = f->pos_left = 0.0f;
    f->z_index = 0;
    f->has_z_index = 0u;
    f->overflow_hidden = 0u;
    f->is_table_row = 0u;
    f->is_img = 0u;

    if (xll_eq_ci(f->tag, f->tag_n, "h1")) {
        f->font_size = 32.0f; f->mt = 14.0f; f->mb = 14.0f; f->bg_rgba = 0xFF241E12u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "h2")) {
        f->font_size = 24.0f; f->mt = 12.0f; f->mb = 10.0f; f->bg_rgba = 0xFF1C1F2Au;
    } else if (xll_eq_ci(f->tag, f->tag_n, "h3")) {
        f->font_size = 19.0f; f->mt = 10.0f; f->mb = 8.0f; f->bg_rgba = 0xFF181C26u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "p")) {
        f->mt = 8.0f; f->mb = 8.0f; f->bg_rgba = 0xFF161A24u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "ul")) {
        f->mt = 6.0f; f->mb = 6.0f; f->pl = 8.0f; f->list_kind = XLL_LIST_UL;
    } else if (xll_eq_ci(f->tag, f->tag_n, "ol")) {
        f->mt = 6.0f; f->mb = 6.0f; f->pl = 8.0f; f->list_kind = XLL_LIST_OL;
    } else if (xll_eq_ci(f->tag, f->tag_n, "li")) {
        f->mt = 3.0f; f->mb = 3.0f; f->pl = 16.0f; f->bg_rgba = 0xFF141822u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "pre")) {
        f->mt = 8.0f; f->mb = 8.0f; f->pt = 8.0f; f->pb = 8.0f; f->pl = 12.0f; f->pr = 12.0f;
        f->bg_rgba = 0xFF0E131Cu;
    } else if (xll_eq_ci(f->tag, f->tag_n, "blockquote")) {
        f->mt = 8.0f; f->mb = 8.0f; f->pt = 8.0f; f->pb = 8.0f; f->pl = 12.0f; f->pr = 12.0f;
        f->bg_rgba = 0xFF0E131Cu; f->bl = 3.0f; f->border_rgba = 0xFF38BDF8u; f->has_border = 1u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "hr")) {
        f->mt = 8.0f; f->mb = 8.0f; f->height_px = 2.0f; f->bg_rgba = 0xFF2B3142u; f->has_bg = 1u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "img")) {
        f->width_px = 120.0f;
        f->height_px = 60.0f;
        f->pt = 4.0f; f->pr = 4.0f; f->pb = 4.0f; f->pl = 4.0f;
        f->border_box = 1u;
        f->bg_rgba = 0xFF1D2A38u;
        f->border_w = 1.0f; f->bt = f->br = f->bb = f->bl = 1.0f;
        f->border_rgba = 0xFF334155u;
        f->has_border = 1u;
        f->is_img = 1u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "table")) {
        f->mt = 8.0f; f->mb = 8.0f; f->bg_rgba = 0xFF0E131Cu;
    } else if (xll_eq_ci(f->tag, f->tag_n, "thead") || xll_eq_ci(f->tag, f->tag_n, "tbody") ||
               xll_eq_ci(f->tag, f->tag_n, "tfoot")) {
        f->display = XLL_DISP_BLOCK;
    } else if (xll_eq_ci(f->tag, f->tag_n, "tr")) {
        f->display = XLL_DISP_FLEX;
        f->flex_dir = XLL_FLEX_ROW;
        f->align_items = XLL_AI_STRETCH;
        f->is_table_row = 1u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "td")) {
        f->pt = 6.0f; f->pr = 8.0f; f->pb = 6.0f; f->pl = 8.0f;
        f->border_box = 1u;
        f->bg_rgba = 0xFF141822u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "th")) {
        f->pt = 6.0f; f->pr = 8.0f; f->pb = 6.0f; f->pl = 8.0f;
        f->border_box = 1u;
        f->bg_rgba = 0xFF1F2937u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "body")) {
        f->pt = 16.0f; f->pr = 24.0f; f->pb = 16.0f; f->pl = 24.0f; f->bg_rgba = 0xFF06070Au;
    } else if (xll_eq_ci(f->tag, f->tag_n, "article") || xll_eq_ci(f->tag, f->tag_n, "section")) {
        f->mt = 10.0f; f->mb = 10.0f; f->pt = 10.0f; f->pr = 12.0f; f->pb = 10.0f; f->pl = 12.0f;
        f->bg_rgba = 0xFF121620u;
    } else if (xll_eq_ci(f->tag, f->tag_n, "a")) {
        f->bg_rgba = 0xFF1A2838u; f->fg_rgba = 0xFF38BDF8u; f->text_deco = XLL_TD_UNDERLINE;
    } else if (xll_eq_ci(f->tag, f->tag_n, "u")) {
        f->text_deco = XLL_TD_UNDERLINE;
    } else if (xll_eq_ci(f->tag, f->tag_n, "b") || xll_eq_ci(f->tag, f->tag_n, "strong")) {
        f->bg_rgba = 0xFF262015u; f->fg_rgba = 0xFFF2C97Du;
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
        if (pn >= 2u && prop[0] == '-' && prop[1] == '-') continue;

        float lv = 0.0f;
        int pct = 0;
        uint32_t col = 0u;

        if (xll_eq_ci(prop, pn, "display")) {
            if (xll_eq_ci(val, vn, "none")) f->display = XLL_DISP_NONE;
            else if (xll_eq_ci(val, vn, "block") || xll_eq_ci(val, vn, "table") ||
                     xll_eq_ci(val, vn, "table-cell")) f->display = XLL_DISP_BLOCK;
            else if (xll_eq_ci(val, vn, "table-row")) {
                f->display = XLL_DISP_FLEX;
                f->flex_dir = XLL_FLEX_ROW;
                f->align_items = XLL_AI_STRETCH;
                f->is_table_row = 1u;
            } else if (xll_eq_ci(val, vn, "flex")) f->display = XLL_DISP_FLEX;
            else if (xll_eq_ci(val, vn, "grid")) f->display = XLL_DISP_GRID;
            else if (xll_eq_ci(val, vn, "inline") || xll_eq_ci(val, vn, "inline-block")) f->display = XLL_DISP_INLINE;
        } else if (xll_eq_ci(prop, pn, "grid-template-columns")) {
            size_t nc = xl_css_parse_grid_cols(
                (const uint8_t *)val, vn, f->grid_vals, f->grid_is_fr, XLL_MAX_GRID_COLS
            );
            f->grid_ncols = (uint8_t)nc;
        } else if (xll_eq_ci(prop, pn, "transform")) {
            float tx = 0.0f, ty = 0.0f, sx = 1.0f, sy = 1.0f;
            if (xl_css_parse_transform((const uint8_t *)val, vn, &tx, &ty, &sx, &sy)) {
                f->tx = tx; f->ty = ty; f->sx = sx; f->sy = sy;
                f->has_transform = 1u;
            }
        } else if (xll_eq_ci(prop, pn, "overflow") || xll_eq_ci(prop, pn, "overflow-x") ||
                   xll_eq_ci(prop, pn, "overflow-y")) {
            if (xll_eq_ci(val, vn, "hidden") || xll_eq_ci(val, vn, "clip")) f->overflow_hidden = 1u;
            else if (xll_eq_ci(val, vn, "visible")) f->overflow_hidden = 0u;
        } else if (xll_eq_ci(prop, pn, "position")) {
            if (xll_eq_ci(val, vn, "relative")) f->position = XLL_POS_RELATIVE;
            else if (xll_eq_ci(val, vn, "absolute")) f->position = XLL_POS_ABSOLUTE;
            else if (xll_eq_ci(val, vn, "static")) f->position = XLL_POS_STATIC;
        } else if (xll_eq_ci(prop, pn, "top")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) { f->pos_top = lv; f->pos_set |= XLL_POS_SET_TOP; }
        } else if (xll_eq_ci(prop, pn, "right")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) { f->pos_right = lv; f->pos_set |= XLL_POS_SET_RIGHT; }
        } else if (xll_eq_ci(prop, pn, "bottom")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) { f->pos_bottom = lv; f->pos_set |= XLL_POS_SET_BOTTOM; }
        } else if (xll_eq_ci(prop, pn, "left")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) { f->pos_left = lv; f->pos_set |= XLL_POS_SET_LEFT; }
        } else if (xll_eq_ci(prop, pn, "z-index")) {
            if (xll_eq_ci(val, vn, "auto")) {
                f->z_index = 0;
                f->has_z_index = 0u;
            } else {
                size_t zp = 0u;
                int zneg = 0;
                if (zp < vn && val[zp] == '-') { zneg = 1; zp++; }
                else if (zp < vn && val[zp] == '+') { zp++; }
                int64_t zv = 0;
                int zgot = 0;
                while (zp < vn && val[zp] >= '0' && val[zp] <= '9') {
                    if (zv < 1000000) zv = zv * 10 + (int64_t)(val[zp] - '0');
                    zp++;
                    zgot = 1;
                }
                if (zgot) {
                    if (zneg) zv = -zv;
                    if (zv > 1000000) zv = 1000000;
                    if (zv < -1000000) zv = -1000000;
                    f->z_index = (int32_t)zv;
                    f->has_z_index = 1u;
                }
            }
        } else if (xll_eq_ci(prop, pn, "flex-direction")) {
            if (xll_eq_ci(val, vn, "column") || xll_eq_ci(val, vn, "column-reverse")) f->flex_dir = XLL_FLEX_COL;
            else if (xll_eq_ci(val, vn, "row") || xll_eq_ci(val, vn, "row-reverse")) f->flex_dir = XLL_FLEX_ROW;
        } else if (xll_eq_ci(prop, pn, "gap")) {
            float g0 = 0.0f, g1 = 0.0f;
            size_t gi = 0u, gcnt = 0u;
            while (gi < vn && gcnt < 2u) {
                while (gi < vn && xll_is_space((uint8_t)val[gi])) gi++;
                size_t gs = gi;
                while (gi < vn && !xll_is_space((uint8_t)val[gi])) gi++;
                if (gi > gs && xll_parse_length(val + gs, gi - gs, &lv, &pct) && !pct && lv >= 0.0f) {
                    if (gcnt == 0u) g0 = lv; else g1 = lv;
                    gcnt++;
                }
            }
            if (gcnt == 1u) { f->gap = f->row_gap = f->col_gap = g0; }
            else if (gcnt == 2u) { f->gap = f->row_gap = g0; f->col_gap = g1; }
        } else if (xll_eq_ci(prop, pn, "column-gap") || xll_eq_ci(prop, pn, "grid-column-gap")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) { f->gap = f->col_gap = lv; }
        } else if (xll_eq_ci(prop, pn, "row-gap") || xll_eq_ci(prop, pn, "grid-row-gap")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) { f->gap = f->row_gap = lv; }
        } else if (xll_eq_ci(prop, pn, "justify-content")) {
            if (xll_eq_ci(val, vn, "center")) f->justify = XLL_JC_CENTER;
            else if (xll_eq_ci(val, vn, "space-between")) f->justify = XLL_JC_BETWEEN;
            else if (xll_eq_ci(val, vn, "flex-start") || xll_eq_ci(val, vn, "start")) f->justify = XLL_JC_START;
        } else if (xll_eq_ci(prop, pn, "align-items")) {
            if (xll_eq_ci(val, vn, "center")) f->align_items = XLL_AI_CENTER;
            else if (xll_eq_ci(val, vn, "flex-end") || xll_eq_ci(val, vn, "end")) f->align_items = XLL_AI_END;
            else if (xll_eq_ci(val, vn, "stretch")) f->align_items = XLL_AI_STRETCH;
            else if (xll_eq_ci(val, vn, "flex-start") || xll_eq_ci(val, vn, "start")) f->align_items = XLL_AI_START;
        } else if (xll_eq_ci(prop, pn, "flex-wrap")) {
            if (xll_eq_ci(val, vn, "wrap")) f->flex_wrap = 1u;
            else if (xll_eq_ci(val, vn, "nowrap")) f->flex_wrap = 0u;
        } else if (xll_eq_ci(prop, pn, "flex-grow")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) {
                f->flex_grow = (lv > 1000.0f) ? 1000.0f : lv;
            }
        } else if (xll_eq_ci(prop, pn, "opacity")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct) {
                if (lv < 0.0f) lv = 0.0f;
                if (lv > 1.0f) lv = 1.0f;
                f->opacity = lv;
            }
        } else if (xll_eq_ci(prop, pn, "visibility")) {
            if (xll_eq_ci(val, vn, "hidden") || xll_eq_ci(val, vn, "collapse")) f->vis_hidden = 1u;
            else if (xll_eq_ci(val, vn, "visible")) f->vis_hidden = 0u;
        } else if (xll_eq_ci(prop, pn, "text-align")) {
            if (xll_eq_ci(val, vn, "center")) f->text_align = XLL_ALIGN_CENTER;
            else if (xll_eq_ci(val, vn, "right") || xll_eq_ci(val, vn, "end")) f->text_align = XLL_ALIGN_RIGHT;
            else if (xll_eq_ci(val, vn, "left") || xll_eq_ci(val, vn, "start")) f->text_align = XLL_ALIGN_LEFT;
        } else if (xll_eq_ci(prop, pn, "text-decoration") || xll_eq_ci(prop, pn, "text-decoration-line")) {
            if (xll_eq_ci(val, vn, "underline")) f->text_deco |= XLL_TD_UNDERLINE;
            else if (xll_eq_ci(val, vn, "none")) f->text_deco = 0u;
        } else if (xll_eq_ci(prop, pn, "box-sizing")) {
            if (xll_eq_ci(val, vn, "border-box")) f->border_box = 1u;
            else if (xll_eq_ci(val, vn, "content-box")) f->border_box = 0u;
        } else if (xll_eq_ci(prop, pn, "width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && lv >= 0.0f) {
                if (pct) { f->width_pct = lv; f->width_px = -1.0f; }
                else { f->width_px = lv; f->width_pct = -1.0f; }
            }
        } else if (xll_eq_ci(prop, pn, "min-width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && lv >= 0.0f) {
                if (pct) { f->min_w_pct = lv; f->min_w_px = -1.0f; }
                else { f->min_w_px = lv; f->min_w_pct = -1.0f; }
            }
        } else if (xll_eq_ci(prop, pn, "max-width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && lv >= 0.0f) {
                if (pct) { f->max_w_pct = lv; f->max_w_px = -1.0f; }
                else { f->max_w_px = lv; f->max_w_pct = -1.0f; }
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
        } else if (xll_eq_ci(prop, pn, "border-radius")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->border_radius = lv;
        } else if (xll_eq_ci(prop, pn, "border-width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) {
                f->border_w = lv;
                f->bt = f->br = f->bb = f->bl = lv;
            }
        } else if (xll_eq_ci(prop, pn, "border-top-width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->bt = lv;
        } else if (xll_eq_ci(prop, pn, "border-right-width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->br = lv;
        } else if (xll_eq_ci(prop, pn, "border-bottom-width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->bb = lv;
        } else if (xll_eq_ci(prop, pn, "border-left-width")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 0.0f) f->bl = lv;
        } else if (xll_eq_ci(prop, pn, "border-top")) {
            xll_parse_border_side_shorthand(f, &f->bt, val, vn);
        } else if (xll_eq_ci(prop, pn, "border-right")) {
            xll_parse_border_side_shorthand(f, &f->br, val, vn);
        } else if (xll_eq_ci(prop, pn, "border-bottom")) {
            xll_parse_border_side_shorthand(f, &f->bb, val, vn);
        } else if (xll_eq_ci(prop, pn, "border-left")) {
            xll_parse_border_side_shorthand(f, &f->bl, val, vn);
        } else if (xll_eq_ci(prop, pn, "border-color")) {
            if (xl_css_parse_color((const uint8_t *)val, vn, &col)) {
                f->border_rgba = col;
                f->has_border = 1u;
            }
        } else if (xll_eq_ci(prop, pn, "border")) {
            xll_parse_border_shorthand(f, val, vn);
        } else if (xll_eq_ci(prop, pn, "font-size")) {
            if (xll_parse_length(val, vn, &lv, &pct) && !pct && lv >= 6.0f && lv <= 160.0f) {
                f->font_size = lv;
            }
        } else if (xll_eq_ci(prop, pn, "color")) {
            if (xl_css_parse_color((const uint8_t *)val, vn, &col)) {
                f->fg_rgba = col;
                f->has_fg = 1u;
            }
        } else if (xll_eq_ci(prop, pn, "background-color") || xll_eq_ci(prop, pn, "background")) {
            if (xl_css_parse_color((const uint8_t *)val, vn, &col)) {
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
        if (i >= attrs_n) break;
        if (attrs[i] == '>') { i++; continue; }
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
        } else if (nn == 0u) {
            i++;
            continue;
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

/* Extracts all <style>...</style> blocks from html (skipping comments and <script>) */
static size_t xll_extract_html_styles(const uint8_t *html, size_t html_n, uint8_t *dst, size_t dst_cap) {
    size_t out_n = 0u;
    size_t i = 0u;
    while (i < html_n && out_n < dst_cap) {
        if (html[i] != '<') { i++; continue; }
        /* HTML comment */
        if (i + 3u < html_n && html[i + 1u] == '!' && html[i + 2u] == '-' && html[i + 3u] == '-') {
            i += 4u;
            while (i + 2u < html_n && !(html[i] == '-' && html[i + 1u] == '-' && html[i + 2u] == '>')) i++;
            i = (i + 3u <= html_n) ? (i + 3u) : html_n;
            continue;
        }
        if (i + 1u >= html_n) break;
        size_t j = i + 1u;
        while (j < html_n && xll_is_space(html[j])) j++;
        size_t ts = j;
        while (j < html_n && !xll_is_space(html[j]) && html[j] != '>' && html[j] != '/') j++;
        size_t tn = j - ts;

        int is_style = xll_eq_ci((const char *)(html + ts), tn, "style");
        int is_script = xll_eq_ci((const char *)(html + ts), tn, "script");
        while (j < html_n && html[j] != '>') j++;
        i = (j < html_n) ? (j + 1u) : html_n;

        if (!is_style && !is_script) continue;

        size_t body_s = i;
        const char *want_close = is_style ? "style" : "script";
        size_t want_len = is_style ? 5u : 6u;
        size_t body_e = html_n;
        while (i < html_n) {
            if (html[i] == '<' && i + 2u + want_len <= html_n && html[i + 1u] == '/') {
                size_t k = i + 2u;
                while (k < html_n && xll_is_space(html[k])) k++;
                if (k + want_len <= html_n &&
                    xll_eq_ci_n((const char *)(html + k), want_len, want_close, want_len)) {
                    size_t after = k + want_len;
                    if (after < html_n && (html[after] == '>' || html[after] == '/' || xll_is_space(html[after]))) {
                        body_e = i;
                        while (after < html_n && html[after] != '>') after++;
                        i = (after < html_n) ? (after + 1u) : html_n;
                        break;
                    }
                }
            }
            i++;
        }
        if (is_style && body_e > body_s) {
            size_t len = body_e - body_s;
            if (out_n > 0u && out_n < dst_cap) dst[out_n++] = '\n';
            if (len > dst_cap - out_n) len = dst_cap - out_n;
            if (len > 0u) {
                memcpy(dst + out_n, html + body_s, len);
                out_n += len;
            }
        }
    }
    return out_n;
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
        float mti = xll_is_finite_f(mt[i]) ? mt[i] : 0.0f;
        float mbi_prev = (i == 0u) ? 0.0f : (xll_is_finite_f(mb[i - 1u]) ? mb[i - 1u] : 0.0f);
        float gap = (i == 0u) ? mti : xll_collapse_pair(mbi_prev, mti);
        cur_y += gap;
        float hi = xll_is_finite_f(heights[i]) ? heights[i] : 0.0f;
        float h = (hi > 0.0f) ? hi : 0.0f;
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
    xll_box_meta *meta;
    size_t meta_cap;
    uint8_t *text_pool;
    size_t text_used;
    size_t text_cap;
} xll_emit_ctx;

static int xll_is_visible(float y, float w, float h, float scroll_y, float view_h) {
    if (!xll_is_finite_f(y) || !xll_is_finite_f(w) || !xll_is_finite_f(h) ||
        !xll_is_finite_f(scroll_y) || !xll_is_finite_f(view_h)) return 0;
    return (h > 0.0f && w > 0.0f && (y + h) >= scroll_y && y <= (scroll_y + view_h)) ? 1 : 0;
}

static size_t xll_emit_box(xll_emit_ctx *ec, const xll_frame *f, size_t parent_idx, float x, float y, float w, float h) {
    uint32_t eff_bg = xll_apply_opacity(f->bg_rgba, f->eff_opacity);
    uint32_t eff_border = xll_apply_opacity(f->border_rgba, f->eff_opacity);
    uint32_t eff_fg = xll_apply_opacity(f->fg_rgba, f->eff_opacity);
    size_t idx = ec->count++;
    if (idx < ec->cap) {
        if (ec->x_out) ec->x_out[idx] = x;
        if (ec->y_out) ec->y_out[idx] = y;
        if (ec->w_out) ec->w_out[idx] = w;
        if (ec->h_out) ec->h_out[idx] = h;
        if (ec->rgba_out) ec->rgba_out[idx] = eff_bg;
        if (ec->vis_out) ec->vis_out[idx] = (uint8_t)xll_is_visible(y, w, h, ec->scroll_y, ec->view_h);
    }
    if (ec->meta && idx < ec->meta_cap) {
        xll_box_meta *m = &ec->meta[idx];
        m->x = x;
        m->y = y;
        m->w = w;
        m->h = h;
        m->pl = f->pl;
        m->pr = f->pr;
        m->pt = f->pt;
        m->pb = f->pb;
        m->border_w = f->border_w;
        m->bt = f->bt;
        m->br = f->br;
        m->bb = f->bb;
        m->bl = f->bl;
        m->border_radius = f->border_radius;
        m->min_w = f->min_w_px;
        m->max_w = f->max_w_px;
        m->mt = f->mt;
        m->mb = f->mb;
        m->ml = f->ml;
        m->mr = f->mr;
        m->pos_top = f->pos_top;
        m->pos_right = f->pos_right;
        m->pos_bottom = f->pos_bottom;
        m->pos_left = f->pos_left;
        m->flex_grow = f->flex_grow;
        m->font_size = f->font_size;
        m->z_index = f->z_index;
        m->bg_rgba = eff_bg;
        m->border_rgba = eff_border;
        m->fg_rgba = eff_fg;
        m->has_fg = f->has_fg;
        m->has_border = f->has_border;
        m->has_explicit_w = (f->width_px >= 0.0f || f->width_pct >= 0.0f) ? 1u : 0u;
        m->text_off = 0u;
        m->text_len = 0u;
        m->vis = (uint8_t)xll_is_visible(y, w, h, ec->scroll_y, ec->view_h);
        m->vis_hidden = f->vis_hidden;
        m->display = f->display;
        m->text_align = f->text_align;
        m->text_deco = f->text_deco;
        m->marker_kind = f->marker_kind;
        m->marker_num = f->marker_num;
        m->position = f->position;
        m->pos_set = f->pos_set;
        m->overflow_hidden = f->overflow_hidden;
        m->is_table_row = f->is_table_row;
        m->is_img = f->is_img;
        m->has_transform = f->has_transform;
        m->tx = f->tx; m->ty = f->ty; m->sx = f->sx; m->sy = f->sy;
        m->parent_idx = parent_idx;
        m->first_child = SIZE_MAX;
        m->last_child = SIZE_MAX;
        m->next_sibling = SIZE_MAX;
        if (parent_idx != SIZE_MAX && parent_idx < ec->meta_cap) {
            xll_box_meta *pm = &ec->meta[parent_idx];
            if (pm->first_child == SIZE_MAX) {
                pm->first_child = idx;
                pm->last_child = idx;
            } else {
                ec->meta[pm->last_child].next_sibling = idx;
                pm->last_child = idx;
            }
        }
    }
    return idx;
}

static void xll_write_box_geom(xll_emit_ctx *ec, size_t idx, float x, float y, float w, float h) {
    uint8_t vis = (uint8_t)xll_is_visible(y, w, h, ec->scroll_y, ec->view_h);
    if (idx < ec->cap) {
        if (ec->x_out) ec->x_out[idx] = x;
        if (ec->y_out) ec->y_out[idx] = y;
        if (ec->w_out) ec->w_out[idx] = w;
        if (ec->h_out) ec->h_out[idx] = h;
        if (ec->vis_out) ec->vis_out[idx] = vis;
    }
    if (ec->meta && idx < ec->meta_cap) {
        ec->meta[idx].x = x;
        ec->meta[idx].y = y;
        ec->meta[idx].w = w;
        ec->meta[idx].h = h;
        ec->meta[idx].vis = vis;
    }
}

/* Iterative subtree translation (zero recursion) */
static void xll_shift_subtree(xll_emit_ctx *ec, size_t root_idx, float dx, float dy) {
    if (!ec->meta || root_idx >= ec->meta_cap) return;
    if (dx == 0.0f && dy == 0.0f) return;

    size_t stk[XLL_MAX_DEPTH];
    size_t sp = 1u;
    stk[0] = root_idx;
    size_t visited = 0u;

    while (sp > 0u && visited < XLL_MAX_BOXES) {
        size_t idx = stk[--sp];
        visited++;
        if (idx >= ec->meta_cap) continue;
        xll_box_meta *m = &ec->meta[idx];
        float nx = m->x + dx;
        float ny = m->y + dy;
        xll_write_box_geom(ec, idx, nx, ny, m->w, m->h);
        size_t ch = m->first_child;
        while (ch != SIZE_MAX && ch < ec->meta_cap && sp < XLL_MAX_DEPTH) {
            stk[sp++] = ch;
            ch = ec->meta[ch].next_sibling;
        }
    }
}

static void xll_layout_flex_container(xll_frame *f, xll_emit_ctx *ec, float *inner_h_out) {
    if (!ec->meta || f->out_idx >= ec->meta_cap) return;
    xll_box_meta *pm = &ec->meta[f->out_idx];

    /* Gather direct non-none, non-absolute flex/table-row items into a bounded temporary array */
    size_t n_children = 0u;
    size_t ch = pm->first_child;
    while (ch != SIZE_MAX && ch < ec->meta_cap && n_children < XLL_MAX_BOXES) {
        if (ec->meta[ch].display != XLL_DISP_NONE && ec->meta[ch].position != XLL_POS_ABSOLUTE) n_children++;
        ch = ec->meta[ch].next_sibling;
    }
    if (n_children == 0u) return;

    size_t *items = (size_t *)malloc(n_children * sizeof(size_t));
    if (!items) return;
    size_t ni = 0u;
    ch = pm->first_child;
    while (ch != SIZE_MAX && ch < ec->meta_cap && ni < n_children) {
        if (ec->meta[ch].display != XLL_DISP_NONE && ec->meta[ch].position != XLL_POS_ABSOLUTE) items[ni++] = ch;
        ch = ec->meta[ch].next_sibling;
    }
    n_children = ni;

    float gap = (f->gap > 0.0f) ? f->gap : 0.0f;

    if (f->flex_dir == XLL_FLEX_ROW) {
        float avail = f->content_w;
        if (avail < 0.0f) avail = 0.0f;

        float line_y = f->start_y;
        size_t line_start = 0u;
        size_t n_lines = 0u;

        while (line_start < n_children) {
            size_t line_end = line_start;
            float used_main = 0.0f;

            while (line_end < n_children) {
                xll_box_meta *cm = &ec->meta[items[line_end]];
                float base_w = 0.0f;
                if (cm->has_explicit_w) base_w = cm->w;
                else if (cm->flex_grow > 0.0f) base_w = (cm->min_w >= 0.0f) ? cm->min_w : 0.0f;
                else base_w = 0.0f;
                float item_span = base_w + cm->ml + cm->mr;
                float add_gap = (line_end > line_start) ? gap : 0.0f;

                if (f->flex_wrap && line_end > line_start &&
                    avail > 0.0f && (used_main + add_gap + item_span) > avail + 0.01f) {
                    break;
                }
                used_main += add_gap + item_span;
                line_end++;
                if (!f->flex_wrap) {
                    /* nowrap keeps all children on one line */
                    continue;
                }
            }

            size_t lcnt = line_end - line_start;
            float line_gap_total = (lcnt > 1u) ? gap * (float)(lcnt - 1u) : 0.0f;
            float fixed_main = 0.0f;
            float total_grow = 0.0f;
            size_t n_auto = 0u;

            for (size_t k = line_start; k < line_end; k++) {
                xll_box_meta *cm = &ec->meta[items[k]];
                if (cm->flex_grow > 0.0f) {
                    total_grow += cm->flex_grow;
                    float base_w = cm->has_explicit_w ? cm->w : 0.0f;
                    fixed_main += base_w + cm->ml + cm->mr;
                } else if (cm->has_explicit_w) {
                    fixed_main += cm->w + cm->ml + cm->mr;
                } else {
                    n_auto++;
                }
            }

            float total_main = line_gap_total;
            float max_cross = 0.0f;

            if (total_grow > 0.0f) {
                float rem = avail - fixed_main - line_gap_total;
                if (rem < 0.0f) rem = 0.0f;
                for (size_t k = line_start; k < line_end; k++) {
                    xll_box_meta *cm = &ec->meta[items[k]];
                    if (cm->flex_grow > 0.0f) {
                        float base_w = cm->has_explicit_w ? cm->w : 0.0f;
                        float nw = base_w + rem * (cm->flex_grow / total_grow);
                        if (cm->min_w >= 0.0f && nw < cm->min_w) nw = cm->min_w;
                        if (cm->max_w >= 0.0f && nw > cm->max_w) nw = cm->max_w;
                        if (nw < 0.0f) nw = 0.0f;
                        xll_write_box_geom(ec, items[k], cm->x, cm->y, nw, cm->h);
                    } else if (!cm->has_explicit_w) {
                        float nw = (cm->min_w >= 0.0f) ? cm->min_w : 16.0f;
                        if (cm->max_w >= 0.0f && nw > cm->max_w) nw = cm->max_w;
                        xll_write_box_geom(ec, items[k], cm->x, cm->y, nw, cm->h);
                    }
                    total_main += cm->w + cm->ml + cm->mr;
                    float ch_h = cm->h + cm->mt + cm->mb;
                    if (ch_h > max_cross) max_cross = ch_h;
                }
            } else {
                float auto_w = 0.0f;
                if (n_auto > 0u) {
                    float rem = avail - fixed_main - line_gap_total;
                    auto_w = rem / (float)n_auto;
                    float min_auto = f->is_table_row ? 0.0f : 16.0f;
                    if (auto_w < min_auto) auto_w = min_auto;
                }
                for (size_t k = line_start; k < line_end; k++) {
                    xll_box_meta *cm = &ec->meta[items[k]];
                    if (!cm->has_explicit_w) {
                        float nw = auto_w - cm->ml - cm->mr;
                        if (cm->min_w >= 0.0f && nw < cm->min_w) nw = cm->min_w;
                        if (cm->max_w >= 0.0f && nw > cm->max_w) nw = cm->max_w;
                        if (nw < 0.0f) nw = 0.0f;
                        xll_write_box_geom(ec, items[k], cm->x, cm->y, nw, cm->h);
                    }
                    total_main += cm->w + cm->ml + cm->mr;
                    float ch_h = cm->h + cm->mt + cm->mb;
                    if (ch_h > max_cross) max_cross = ch_h;
                }
            }

            /* If single-line container has explicit height taller than max_cross, use it for align-items */
            float line_cross = max_cross;
            if (!f->flex_wrap && f->height_px >= 0.0f) {
                float chrome_y = f->pt + f->pb + f->bt + f->bb;
                float avail_h = f->border_box ? (f->height_px - chrome_y) : f->height_px;
                if (avail_h > line_cross) line_cross = avail_h;
            }

            float start_off = 0.0f;
            float step_gap = gap;
            if (f->justify == XLL_JC_CENTER && avail > total_main) {
                start_off = (avail - total_main) * 0.5f;
            } else if (f->justify == XLL_JC_BETWEEN && lcnt > 1u && avail > total_main) {
                step_gap = gap + (avail - total_main) / (float)(lcnt - 1u);
            }

            float cursor_x = f->content_x + start_off;
            for (size_t k = line_start; k < line_end; k++) {
                size_t cid = items[k];
                xll_box_meta *cm = &ec->meta[cid];
                float target_x = cursor_x + cm->ml;
                float target_y = line_y + cm->mt;

                if (f->align_items == XLL_AI_CENTER) {
                    float span_h = cm->h + cm->mt + cm->mb;
                    if (line_cross > span_h) {
                        target_y = line_y + (line_cross - span_h) * 0.5f + cm->mt;
                    }
                } else if (f->align_items == XLL_AI_END) {
                    float ny = line_y + line_cross - cm->mb - cm->h;
                    if (ny >= line_y + cm->mt) target_y = ny;
                } else if (f->align_items == XLL_AI_STRETCH) {
                    float stretch_h = line_cross - cm->mt - cm->mb;
                    if (stretch_h > cm->h) {
                        xll_write_box_geom(ec, cid, cm->x, cm->y, cm->w, stretch_h);
                    }
                }

                xll_shift_subtree(ec, cid, target_x - cm->x, target_y - cm->y);
                cursor_x += cm->ml + cm->w + cm->mr + step_gap;
            }

            line_y += line_cross + gap;
            n_lines++;
            line_start = line_end;
        }

        float total_h = (n_lines > 0u) ? (line_y - f->start_y - gap) : 0.0f;
        if (total_h > *inner_h_out) *inner_h_out = total_h;
    } else {
        /* flex-direction: column */
        float gap_total = (n_children > 1u) ? gap * (float)(n_children - 1u) : 0.0f;
        float fixed_main = 0.0f;
        float total_grow = 0.0f;
        for (size_t k = 0u; k < n_children; k++) {
            xll_box_meta *cm = &ec->meta[items[k]];
            fixed_main += cm->h + cm->mt + cm->mb;
            if (cm->flex_grow > 0.0f) total_grow += cm->flex_grow;
        }

        float total_main = fixed_main + gap_total;
        float chrome_y = f->pt + f->pb + f->bt + f->bb;
        float avail_h = total_main;
        if (f->height_px >= 0.0f) {
            avail_h = f->border_box ? (f->height_px - chrome_y) : f->height_px;
            if (avail_h < 0.0f) avail_h = 0.0f;
        }

        if (total_grow > 0.0f && avail_h > total_main) {
            float rem = avail_h - total_main;
            total_main = gap_total;
            for (size_t k = 0u; k < n_children; k++) {
                xll_box_meta *cm = &ec->meta[items[k]];
                if (cm->flex_grow > 0.0f) {
                    float nh = cm->h + rem * (cm->flex_grow / total_grow);
                    xll_write_box_geom(ec, items[k], cm->x, cm->y, cm->w, nh);
                }
                total_main += cm->h + cm->mt + cm->mb;
            }
        }

        float start_off = 0.0f;
        float step_gap = gap;
        if (f->justify == XLL_JC_CENTER && avail_h > total_main) {
            start_off = (avail_h - total_main) * 0.5f;
        } else if (f->justify == XLL_JC_BETWEEN && n_children > 1u && avail_h > total_main) {
            step_gap = gap + (avail_h - total_main) / (float)(n_children - 1u);
        }

        float avail_w = f->content_w;
        float cursor_y = f->start_y + start_off;
        for (size_t k = 0u; k < n_children; k++) {
            size_t cid = items[k];
            xll_box_meta *cm = &ec->meta[cid];
            float target_x = f->content_x + cm->ml;
            if (f->align_items == XLL_AI_CENTER && avail_w > cm->w + cm->ml + cm->mr) {
                target_x = f->content_x + (avail_w - (cm->w + cm->ml + cm->mr)) * 0.5f + cm->ml;
            } else if (f->align_items == XLL_AI_END && avail_w > cm->w + cm->ml + cm->mr) {
                target_x = f->content_x + avail_w - cm->mr - cm->w;
            } else if (f->align_items == XLL_AI_STRETCH && !cm->has_explicit_w) {
                float sw = avail_w - cm->ml - cm->mr;
                if (sw > cm->w) {
                    xll_write_box_geom(ec, cid, cm->x, cm->y, sw, cm->h);
                }
            }
            float target_y = cursor_y + cm->mt;
            xll_shift_subtree(ec, cid, target_x - cm->x, target_y - cm->y);
            cursor_y += cm->mt + cm->h + cm->mb + step_gap;
        }
        if (total_main > *inner_h_out) *inner_h_out = total_main;
    }

    free(items);
}

/* v11.0 #106 Basic CSS display: grid row-major layout (px, fr, repeat, gap) */
static void xll_layout_grid_container(xll_frame *f, xll_emit_ctx *ec, float *inner_h_out) {
    if (!ec->meta || f->out_idx >= ec->meta_cap) return;
    xll_box_meta *pm = &ec->meta[f->out_idx];

    size_t n_children = 0u;
    size_t ch = pm->first_child;
    while (ch != SIZE_MAX && ch < ec->meta_cap && n_children < XLL_MAX_BOXES) {
        if (ec->meta[ch].display != XLL_DISP_NONE && ec->meta[ch].position != XLL_POS_ABSOLUTE) n_children++;
        ch = ec->meta[ch].next_sibling;
    }
    if (n_children == 0u) return;

    size_t *items = (size_t *)malloc(n_children * sizeof(size_t));
    if (!items) return;
    size_t ni = 0u;
    ch = pm->first_child;
    while (ch != SIZE_MAX && ch < ec->meta_cap && ni < n_children) {
        if (ec->meta[ch].display != XLL_DISP_NONE && ec->meta[ch].position != XLL_POS_ABSOLUTE) items[ni++] = ch;
        ch = ec->meta[ch].next_sibling;
    }
    n_children = ni;

    size_t ncols = (f->grid_ncols > 0u) ? (size_t)f->grid_ncols : 1u;
    if (ncols > XLL_MAX_GRID_COLS) ncols = XLL_MAX_GRID_COLS;
    float col_gap = (f->col_gap > 0.0f) ? f->col_gap : 0.0f;
    float row_gap = (f->row_gap > 0.0f) ? f->row_gap : 0.0f;
    float avail = (f->content_w > 0.0f) ? f->content_w : 0.0f;

    float col_w[XLL_MAX_GRID_COLS];
    float col_x[XLL_MAX_GRID_COLS];
    if (f->grid_ncols == 0u) {
        col_w[0] = avail;
    } else {
        float fixed_sum = 0.0f, fr_sum = 0.0f;
        for (size_t c = 0u; c < ncols; c++) {
            if (f->grid_is_fr[c]) fr_sum += f->grid_vals[c];
            else fixed_sum += f->grid_vals[c];
        }
        float total_cg = (ncols > 1u) ? col_gap * (float)(ncols - 1u) : 0.0f;
        float rem = avail - fixed_sum - total_cg;
        if (rem < 0.0f) rem = 0.0f;
        for (size_t c = 0u; c < ncols; c++) {
            col_w[c] = f->grid_is_fr[c]
                ? ((fr_sum > 0.0f) ? (rem * (f->grid_vals[c] / fr_sum)) : 0.0f)
                : f->grid_vals[c];
        }
    }
    float cx = f->content_x;
    for (size_t c = 0u; c < ncols; c++) {
        col_x[c] = cx;
        cx += col_w[c] + col_gap;
    }

    float row_y = f->start_y;
    size_t n_rows = (n_children + ncols - 1u) / ncols;
    for (size_t r = 0u; r < n_rows; r++) {
        size_t rs = r * ncols;
        size_t re = rs + ncols;
        if (re > n_children) re = n_children;
        float row_h = 0.0f;
        for (size_t k = rs; k < re; k++) {
            size_t cid = items[k];
            size_t c = k - rs;
            xll_box_meta *cm = &ec->meta[cid];
            if (!cm->has_explicit_w) {
                float nw = col_w[c] - cm->ml - cm->mr;
                if (cm->min_w >= 0.0f && nw < cm->min_w) nw = cm->min_w;
                if (cm->max_w >= 0.0f && nw > cm->max_w) nw = cm->max_w;
                if (nw < 0.0f) nw = 0.0f;
                xll_write_box_geom(ec, cid, cm->x, cm->y, nw, cm->h);
            }
            float ih = cm->h + cm->mt + cm->mb;
            if (ih > row_h) row_h = ih;
        }
        for (size_t k = rs; k < re; k++) {
            size_t cid = items[k];
            size_t c = k - rs;
            xll_box_meta *cm = &ec->meta[cid];
            xll_shift_subtree(ec, cid, col_x[c] + cm->ml - cm->x, row_y + cm->mt - cm->y);
        }
        row_y += row_h + row_gap;
    }
    float total_h = (n_rows > 0u) ? (row_y - f->start_y - row_gap) : 0.0f;
    *inner_h_out = total_h;
    free(items);
}

/* v11.0 #112 Iterative CSS 2D transform application (translate + scale, top-left origin) */
static void xll_apply_transform_subtree(
    xll_emit_ctx *ec, size_t root_idx, float tx, float ty, float sx, float sy
) {
    if (!ec->meta || root_idx >= ec->meta_cap) return;
    float abs_sx = (sx < 0.0f) ? -sx : sx;
    float abs_sy = (sy < 0.0f) ? -sy : sy;
    float ox = ec->meta[root_idx].x;
    float oy = ec->meta[root_idx].y;

    size_t stk[XLL_MAX_DEPTH];
    size_t sp = 1u;
    stk[0] = root_idx;
    size_t visited = 0u;
    while (sp > 0u && visited < XLL_MAX_BOXES) {
        size_t idx = stk[--sp];
        visited++;
        if (idx >= ec->meta_cap) continue;
        xll_box_meta *m = &ec->meta[idx];
        float nx = ox + tx + (m->x - ox) * abs_sx;
        float ny = oy + ty + (m->y - oy) * abs_sy;
        float nw = m->w * abs_sx;
        float nh = m->h * abs_sy;
        xll_write_box_geom(ec, idx, nx, ny, nw, nh);
        size_t ch = m->first_child;
        while (ch != SIZE_MAX && ch < ec->meta_cap && sp < XLL_MAX_DEPTH) {
            stk[sp++] = ch;
            ch = ec->meta[ch].next_sibling;
        }
    }
}

static void xll_finalize_box(xll_frame *f, xll_frame *parent, xll_emit_ctx *ec) {
    if (f->hidden || f->display == XLL_DISP_NONE) return;

    int is_block_like = (f->display == XLL_DISP_BLOCK || f->display == XLL_DISP_FLEX || f->display == XLL_DISP_GRID);

    if (is_block_like && f->line_h > 0.0f) {
        f->cur_y += f->line_h;
        f->line_x = 0.0f;
        f->line_h = 0.0f;
    }

    float chrome_y = f->pt + f->pb + f->bt + f->bb;

    if (is_block_like) {
        float used_h = f->cur_y - f->start_y;
        float text_lines_h = 0.0f;
        if (f->text_w > 0.0f && f->content_w > 1.0f) {
            int lines = (int)((f->text_w + f->content_w - 0.001f) / f->content_w);
            if (lines < 1) lines = 1;
            text_lines_h = (float)lines * (f->font_size * 1.35f);
        }
        float inner_h = (used_h > text_lines_h) ? used_h : text_lines_h;

        if (f->display == XLL_DISP_FLEX) {
            xll_layout_flex_container(f, ec, &inner_h);
        } else if (f->display == XLL_DISP_GRID) {
            xll_layout_grid_container(f, ec, &inner_h);
        }

        if (f->height_px >= 0.0f) {
            if (f->border_box) {
                f->h = (f->height_px > chrome_y) ? f->height_px : chrome_y;
            } else {
                f->h = f->height_px + chrome_y;
            }
        } else {
            f->h = inner_h + chrome_y;
            if (f->h < f->font_size * 1.2f && f->has_bg) {
                f->h = f->font_size * 1.2f + chrome_y;
            }
        }
        if (f->out_idx != SIZE_MAX) {
            xll_write_box_geom(ec, f->out_idx, f->x, f->y, f->w, f->h);
        }
        if (parent && f->position != XLL_POS_ABSOLUTE) {
            parent->cur_y = f->y + f->h;
            parent->prev_mb = f->mb;
            parent->has_prev_mb = 1;
        }
    } else if (f->display == XLL_DISP_INLINE && parent) {
        float chrome_x = f->pl + f->pr + f->bl + f->br;
        float box_w = f->text_w + chrome_x;
        if (f->width_px >= 0.0f) {
            box_w = f->border_box ? ((f->width_px > chrome_x) ? f->width_px : chrome_x) : (f->width_px + chrome_x);
        }
        if (f->min_w_px >= 0.0f && box_w < f->min_w_px) box_w = f->min_w_px;
        if (f->max_w_px >= 0.0f && box_w > f->max_w_px) box_w = f->max_w_px;
        if (box_w < 8.0f) box_w = 8.0f;
        float line_h = f->font_size * 1.35f + chrome_y;
        if (f->height_px >= 0.0f) {
            line_h = f->border_box ? ((f->height_px > chrome_y) ? f->height_px : chrome_y) : (f->height_px + chrome_y);
        }

        if (f->position != XLL_POS_ABSOLUTE) {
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
        } else {
            f->x = parent->content_x + f->ml;
            f->y = parent->cur_y;
            f->w = box_w;
            f->h = line_h;
        }

        if (f->out_idx != SIZE_MAX) {
            xll_write_box_geom(ec, f->out_idx, f->x, f->y, f->w, f->h);
        }
    }
}

static void xll_capture_text(xll_emit_ctx *ec, size_t box_idx, const uint8_t *raw, size_t n) {
    if (!ec->meta || !ec->text_pool || box_idx >= ec->meta_cap || n == 0u) return;
    xll_box_meta *m = &ec->meta[box_idx];
    if (m->text_len >= XLL_MAX_BOX_TEXT) return;

    if (m->text_len == 0u) {
        if (ec->text_used >= ec->text_cap) return;
        m->text_off = (uint32_t)ec->text_used;
    } else if (m->text_off + m->text_len != ec->text_used) {
        /* Only append contiguously (child text may have intervened); keep simple & bounded */
        return;
    }

    size_t i = 0u;
    int prev_sp = (m->text_len == 0u) ? 1 : (ec->text_pool[ec->text_used - 1u] == ' ');
    while (i < n && m->text_len < XLL_MAX_BOX_TEXT && ec->text_used < ec->text_cap) {
        uint8_t ch = raw[i];
        if (xll_is_space(ch)) {
            if (!prev_sp) {
                ec->text_pool[ec->text_used++] = ' ';
                m->text_len++;
                prev_sp = 1;
            }
            i++;
            continue;
        }
        /* Minimal HTML entity decode */
        if (ch == '&') {
            if (i + 5u <= n && memcmp(raw + i, "&amp;", 5u) == 0) { ch = '&'; i += 5u; }
            else if (i + 4u <= n && memcmp(raw + i, "&lt;", 4u) == 0) { ch = '<'; i += 4u; }
            else if (i + 4u <= n && memcmp(raw + i, "&gt;", 4u) == 0) { ch = '>'; i += 4u; }
            else if (i + 6u <= n && memcmp(raw + i, "&quot;", 6u) == 0) { ch = '"'; i += 6u; }
            else if (i + 5u <= n && memcmp(raw + i, "&#39;", 5u) == 0) { ch = '\''; i += 5u; }
            else if (i + 6u <= n && memcmp(raw + i, "&apos;", 6u) == 0) { ch = '\''; i += 6u; }
            else if (i + 6u <= n && memcmp(raw + i, "&nbsp;", 6u) == 0) {
                i += 6u;
                if (!prev_sp) {
                    ec->text_pool[ec->text_used++] = ' ';
                    m->text_len++;
                    prev_sp = 1;
                }
                continue;
            } else {
                i++;
            }
        } else {
            i++;
        }
        if (ch >= 32u && ch <= 126u) {
            ec->text_pool[ec->text_used++] = ch;
            m->text_len++;
            prev_sp = 0;
        }
    }
    /* Trim trailing single space */
    while (m->text_len > 0u && ec->text_pool[m->text_off + m->text_len - 1u] == ' ') {
        m->text_len--;
        ec->text_used--;
    }
}

static size_t xll_layout_internal(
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
    size_t cap,
    xll_box_meta *meta_opt,
    size_t meta_cap,
    uint8_t *text_pool_opt,
    size_t text_pool_cap
) {
    if (!html || html_n == 0u) return 0u;
    if (!xll_is_finite_f(viewport_w) || viewport_w <= 0.0f) viewport_w = 1200.0f;
    if (!xll_is_finite_f(scroll_y)) scroll_y = 0.0f;
    if (!xll_is_finite_f(view_h) || view_h < 0.0f) view_h = 0.0f;

    xll_frame *stack = (xll_frame *)calloc(XLL_MAX_DEPTH, sizeof(xll_frame));
    char *style_buf = (char *)malloc(XLL_STYLE_BUF);
    char *merged_buf = (char *)malloc(XLL_STYLE_BUF);
    char *vars_buf = (char *)malloc(XLL_VARS_BUF);
    char *base_with_vars = (char *)malloc(XLL_STYLE_BUF + XLL_VARS_BUF);
    uint8_t *extracted_css = (uint8_t *)malloc(XLL_MAX_STYLE_BYTES);
    uint8_t *combined_css = NULL;

    size_t local_meta_cap = 0u;
    xll_box_meta *local_meta = NULL;
    if (!meta_opt) {
        local_meta_cap = (cap > 0u && cap < XLL_MAX_BOXES) ? cap : XLL_MAX_BOXES;
        local_meta = (xll_box_meta *)calloc(local_meta_cap, sizeof(xll_box_meta));
    }

    if (!stack || !style_buf || !merged_buf || !vars_buf || !base_with_vars || !extracted_css || (!meta_opt && !local_meta)) {
        free(stack); free(style_buf); free(merged_buf); free(vars_buf);
        free(base_with_vars); free(extracted_css); free(local_meta);
        return 0u;
    }

    /* Extract <style>...</style> blocks and combine with passed css */
    size_t ext_n = xll_extract_html_styles(html, html_n, extracted_css, XLL_MAX_STYLE_BYTES);
    const uint8_t *eff_css = css;
    size_t eff_css_n = (css && css_n > 0u) ? css_n : 0u;

    if (ext_n > 0u && eff_css_n > 0u) {
        size_t comb_cap = eff_css_n + ext_n + 2u;
        if (comb_cap > XLL_MAX_STYLE_BYTES * 2u) comb_cap = XLL_MAX_STYLE_BYTES * 2u;
        combined_css = (uint8_t *)malloc(comb_cap);
        if (combined_css) {
            size_t c1 = (eff_css_n < comb_cap) ? eff_css_n : comb_cap;
            memcpy(combined_css, css, c1);
            size_t pos = c1;
            if (pos < comb_cap) combined_css[pos++] = '\n';
            size_t c2 = (ext_n < comb_cap - pos) ? ext_n : (comb_cap - pos);
            if (c2 > 0u) memcpy(combined_css + pos, extracted_css, c2);
            eff_css = combined_css;
            eff_css_n = pos + c2;
        }
    } else if (ext_n > 0u) {
        eff_css = extracted_css;
        eff_css_n = ext_n;
    }

    /* Parse stylesheet once for O(N_el) matching instead of O(N_el * |CSS|) */
    xl_css_sheet *sheet = NULL;
    size_t vars_n = 0u;
    if (eff_css && eff_css_n > 0u) {
        sheet = xl_css_parse_sheet(eff_css, eff_css_n);
        if (sheet) {
            vars_n = xl_css_sheet_extract_vars(sheet, (uint8_t *)vars_buf, XLL_VARS_BUF);
        }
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
    ec.meta = meta_opt ? meta_opt : local_meta;
    ec.meta_cap = meta_opt ? meta_cap : local_meta_cap;
    ec.text_pool = text_pool_opt;
    ec.text_used = 0u;
    ec.text_cap = text_pool_opt ? text_pool_cap : 0u;

    /* Root viewport containing block */
    size_t sp = 1u;
    stack[0].display = XLL_DISP_BLOCK;
    stack[0].content_x = 0.0f;
    stack[0].content_w = viewport_w;
    stack[0].cur_y = 0.0f;
    stack[0].start_y = 0.0f;
    stack[0].opacity = 1.0f;
    stack[0].eff_opacity = 1.0f;
    stack[0].out_idx = SIZE_MAX;

    size_t i = 0u;
    while (i < html_n && ec.count < XLL_MAX_BOXES) {
        if (html[i] == '<') {
            if (i + 3u < html_n && html[i + 1u] == '!' && html[i + 2u] == '-' && html[i + 3u] == '-') {
                i += 4u;
                while (i + 2u < html_n && !(html[i] == '-' && html[i + 1u] == '-' && html[i + 2u] == '>')) i++;
                i = (i + 3u <= html_n) ? (i + 3u) : html_n;
                continue;
            }
            if (i + 1u < html_n && (html[i + 1u] == '!' || html[i + 1u] == '?')) {
                while (i < html_n && html[i] != '>') i++;
                if (i < html_n) i++;
                continue;
            }
            if (i + 1u < html_n && html[i + 1u] == '/') {
                size_t j = i + 2u;
                while (j < html_n && xll_is_space(html[j])) j++;
                size_t ts = j;
                while (j < html_n && !xll_is_space(html[j]) && html[j] != '>') j++;
                size_t tn = j - ts;
                while (j < html_n && html[j] != '>') j++;
                i = (j < html_n) ? (j + 1u) : html_n;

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

            char img_alt[XLL_MAX_BOX_TEXT + 1];
            size_t img_alt_n = 0u;
            img_alt[0] = '\0';

            if (!f->hidden) {
                xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "id", f->id, XLL_MAX_ID, &f->id_n);
                xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "class", f->cls, XLL_MAX_CLASS, &f->cls_n);
                xll_apply_defaults(f);
                f->text_align = par->text_align;
                f->vis_hidden = par->vis_hidden;

                /* Honor HTML width/height/alt attributes on <img> before CSS overrides */
                if (f->is_img) {
                    char attr_v[64];
                    size_t attr_vn = 0u;
                    float lv = 0.0f;
                    int pct = 0;
                    xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "width", attr_v, sizeof(attr_v), &attr_vn);
                    if (attr_vn > 0u && xll_parse_length(attr_v, attr_vn, &lv, &pct) && !pct && lv >= 0.0f) {
                        f->width_px = lv;
                    }
                    xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "height", attr_v, sizeof(attr_v), &attr_vn);
                    if (attr_vn > 0u && xll_parse_length(attr_v, attr_vn, &lv, &pct) && !pct && lv >= 0.0f) {
                        f->height_px = lv;
                    }
                    xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "alt", img_alt, sizeof(img_alt), &img_alt_n);
                }

                /* Build ancestor path string (e.g. "html>body>div.card>section") */
                char anc_buf[512];
                size_t anc_n = 0u;
                for (size_t ak = 1u; ak < sp && anc_n + 4u < sizeof(anc_buf); ak++) {
                    const xll_frame *af = &stack[ak];
                    if (af->tag_n == 0u) continue;
                    if (anc_n > 0u && anc_n + 1u < sizeof(anc_buf)) anc_buf[anc_n++] = '>';
                    size_t ctag = (af->tag_n < sizeof(anc_buf) - anc_n - 1u) ? af->tag_n : (sizeof(anc_buf) - anc_n - 1u);
                    memcpy(anc_buf + anc_n, af->tag, ctag);
                    anc_n += ctag;
                    if (af->id_n > 0u && anc_n + 1u + af->id_n < sizeof(anc_buf)) {
                        anc_buf[anc_n++] = '#';
                        memcpy(anc_buf + anc_n, af->id, af->id_n);
                        anc_n += af->id_n;
                    }
                    if (af->cls_n > 0u) {
                        size_t ci = 0u;
                        while (ci < af->cls_n && anc_n + 2u < sizeof(anc_buf)) {
                            while (ci < af->cls_n && xll_is_space((uint8_t)af->cls[ci])) ci++;
                            size_t cs = ci;
                            while (ci < af->cls_n && !xll_is_space((uint8_t)af->cls[ci])) ci++;
                            size_t cl = ci - cs;
                            if (cl > 0u && anc_n + 1u + cl < sizeof(anc_buf)) {
                                anc_buf[anc_n++] = '.';
                                memcpy(anc_buf + anc_n, af->cls + cs, cl);
                                anc_n += cl;
                            }
                        }
                    }
                }

                size_t mn = 0u;
                if (sheet) {
                    mn = xl_css_match_sheet_ex(
                        sheet,
                        (const uint8_t *)f->tag, f->tag_n,
                        (const uint8_t *)f->id, f->id_n,
                        (const uint8_t *)f->cls, f->cls_n,
                        (const uint8_t *)anc_buf, anc_n,
                        html + attrs_s, attrs_e - attrs_s,
                        (uint8_t *)style_buf, XLL_STYLE_BUF
                    );
                }

                char inline_style[1024];
                size_t isn = 0u;
                xll_extract_attr((const char *)(html + attrs_s), attrs_e - attrs_s, "style", inline_style, sizeof(inline_style), &isn);

                if (isn > 0u) {
                    const uint8_t *base_ptr = (const uint8_t *)style_buf;
                    size_t base_len = mn;
                    if (vars_n > 0u && xll_contains_var_ci(inline_style, isn)) {
                        size_t pos = 0u;
                        memcpy(base_with_vars, vars_buf, vars_n);
                        pos += vars_n;
                        if (pos < XLL_STYLE_BUF + XLL_VARS_BUF) base_with_vars[pos++] = '\n';
                        size_t c = (mn < (XLL_STYLE_BUF + XLL_VARS_BUF) - pos) ? mn : ((XLL_STYLE_BUF + XLL_VARS_BUF) - pos);
                        if (c > 0u) memcpy(base_with_vars + pos, style_buf, c);
                        pos += c;
                        base_ptr = (const uint8_t *)base_with_vars;
                        base_len = pos;
                    }
                    size_t merged_n = xl_css_merge_inline(
                        base_ptr, base_len,
                        (const uint8_t *)inline_style, isn,
                        (uint8_t *)merged_buf, XLL_STYLE_BUF
                    );
                    if (merged_n > 0u) {
                        xll_apply_css_decls(f, merged_buf, merged_n);
                    } else {
                        if (mn > 0u) xll_apply_css_decls(f, style_buf, mn);
                        xll_apply_css_decls(f, inline_style, isn);
                    }
                } else if (mn > 0u) {
                    xll_apply_css_decls(f, style_buf, mn);
                }

                f->eff_opacity = par->eff_opacity * f->opacity;
                if (!f->has_z_index && par->z_index != 0) {
                    f->z_index = par->z_index;
                }

                /* Attach ul/ol list markers to direct <li> items */
                if (xll_eq_ci(f->tag, f->tag_n, "li") && par->list_kind != XLL_LIST_NONE) {
                    if (par->list_kind == XLL_LIST_UL) {
                        f->marker_kind = XLL_LIST_UL;
                    } else if (par->list_kind == XLL_LIST_OL) {
                        par->list_counter++;
                        f->marker_kind = XLL_LIST_OL;
                        f->marker_num = par->list_counter;
                        if (f->pl < 24.0f) f->pl = 24.0f;
                    }
                }

                if (f->display == XLL_DISP_NONE) {
                    f->hidden = 1u;
                }
            }

            if (!f->hidden) {
                /* Direct child of a flex/grid container becomes block-level item */
                if ((par->display == XLL_DISP_FLEX || par->display == XLL_DISP_GRID) && f->display == XLL_DISP_INLINE) {
                    f->display = XLL_DISP_BLOCK;
                }

                if (f->display == XLL_DISP_BLOCK || f->display == XLL_DISP_FLEX || f->display == XLL_DISP_GRID) {
                    if (f->position != XLL_POS_ABSOLUTE && par->line_h > 0.0f) {
                        par->cur_y += par->line_h;
                        par->line_x = 0.0f;
                        par->line_h = 0.0f;
                    }
                    float gap = (par->display == XLL_DISP_FLEX || par->display == XLL_DISP_GRID || f->position == XLL_POS_ABSOLUTE)
                        ? f->mt
                        : (par->has_prev_mb ? xll_collapse_pair(par->prev_mb, f->mt) : f->mt);
                    f->x = par->content_x + f->ml;
                    f->y = par->cur_y + gap;
                    float avail_w = par->content_w - f->ml - f->mr;
                    if (avail_w < 0.0f) avail_w = 0.0f;

                    float chrome_x = f->pl + f->pr + f->bl + f->br;
                    if (f->width_px >= 0.0f) {
                        f->w = f->border_box
                            ? ((f->width_px > chrome_x) ? f->width_px : chrome_x)
                            : (f->width_px + chrome_x);
                    } else if (f->width_pct >= 0.0f) {
                        f->w = avail_w * (f->width_pct / 100.0f);
                    } else {
                        f->w = avail_w;
                    }

                    /* Apply min-width / max-width constraints */
                    float min_w = -1.0f, max_w = -1.0f;
                    if (f->min_w_px >= 0.0f) min_w = f->min_w_px;
                    else if (f->min_w_pct >= 0.0f) min_w = avail_w * (f->min_w_pct / 100.0f);
                    if (f->max_w_px >= 0.0f) max_w = f->max_w_px;
                    else if (f->max_w_pct >= 0.0f) max_w = avail_w * (f->max_w_pct / 100.0f);
                    if (max_w >= 0.0f && f->w > max_w) f->w = max_w;
                    if (min_w >= 0.0f && f->w < min_w) f->w = min_w;

                    f->content_x = f->x + f->pl + f->bl;
                    f->content_w = f->w - chrome_x;
                    if (f->content_w < 0.0f) f->content_w = 0.0f;
                    f->start_y = f->y + f->pt + f->bt;
                    f->cur_y = f->start_y;
                    f->out_idx = xll_emit_box(&ec, f, par->out_idx, f->x, f->y, f->w, 0.0f);
                } else {
                    f->out_idx = xll_emit_box(&ec, f, par->out_idx, par->content_x, par->cur_y, 0.0f, 0.0f);
                }
                if (f->is_img && img_alt_n > 0u && f->out_idx != SIZE_MAX) {
                    xll_capture_text(&ec, f->out_idx, (const uint8_t *)img_alt, img_alt_n);
                }
            }

            if (f->is_void) {
                xll_finalize_box(f, par, &ec);
            } else if (xll_is_raw_text_tag(f->tag, f->tag_n)) {
                /* Skip raw-text element content verbatim up to matching </tag> */
                size_t raw_s = i;
                size_t raw_e = html_n;
                while (i < html_n) {
                    if (html[i] == '<' && i + 2u + f->tag_n <= html_n && html[i + 1u] == '/') {
                        size_t k = i + 2u;
                        while (k < html_n && xll_is_space(html[k])) k++;
                        if (k + f->tag_n <= html_n &&
                            xll_eq_ci_n((const char *)(html + k), f->tag_n, f->tag, f->tag_n)) {
                            size_t after = k + f->tag_n;
                            if (after >= html_n || html[after] == '>' || html[after] == '/' || xll_is_space(html[after])) {
                                raw_e = i;
                                while (after < html_n && html[after] != '>') after++;
                                i = (after < html_n) ? (after + 1u) : html_n;
                                break;
                            }
                        }
                    }
                    i++;
                }
                if (!f->hidden && raw_e > raw_s && f->out_idx != SIZE_MAX) {
                    xll_capture_text(&ec, f->out_idx, html + raw_s, raw_e - raw_s);
                }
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
                if (top->out_idx != SIZE_MAX) {
                    xll_capture_text(&ec, top->out_idx, html + s, i - s);
                }
            }
        }
    }

    while (sp > 1u) {
        xll_finalize_box(&stack[sp - 1u], &stack[sp - 2u], &ec);
        sp--;
    }

    /* Post-layout pass: apply position: relative and position: absolute offsets (v8.2 #53) */
    size_t n_meta = (ec.count < ec.meta_cap) ? ec.count : ec.meta_cap;
    for (size_t bi = 0u; bi < n_meta; bi++) {
        xll_box_meta *m = &ec.meta[bi];
        if (m->position == XLL_POS_RELATIVE) {
            float dx = (m->pos_set & XLL_POS_SET_LEFT) ? m->pos_left
                     : ((m->pos_set & XLL_POS_SET_RIGHT) ? -m->pos_right : 0.0f);
            float dy = (m->pos_set & XLL_POS_SET_TOP) ? m->pos_top
                     : ((m->pos_set & XLL_POS_SET_BOTTOM) ? -m->pos_bottom : 0.0f);
            if (dx != 0.0f || dy != 0.0f) {
                xll_shift_subtree(&ec, bi, dx, dy);
            }
        } else if (m->position == XLL_POS_ABSOLUTE) {
            float cb_x = 0.0f, cb_y = 0.0f, cb_w = viewport_w, cb_h = view_h;
            size_t anc = m->parent_idx;
            size_t depth = 0u;
            while (anc != SIZE_MAX && anc < n_meta && depth < XLL_MAX_DEPTH) {
                const xll_box_meta *am = &ec.meta[anc];
                if (am->position == XLL_POS_RELATIVE || am->position == XLL_POS_ABSOLUTE) {
                    cb_x = am->x;
                    cb_y = am->y;
                    cb_w = am->w;
                    cb_h = am->h;
                    break;
                }
                anc = am->parent_idx;
                depth++;
            }
            if (!m->has_explicit_w &&
                (m->pos_set & XLL_POS_SET_LEFT) && (m->pos_set & XLL_POS_SET_RIGHT)) {
                float nw = cb_w - m->pos_left - m->pos_right;
                if (nw < 0.0f) nw = 0.0f;
                xll_write_box_geom(&ec, bi, m->x, m->y, nw, m->h);
            }
            float nx = m->x;
            float ny = m->y;
            if (m->pos_set & XLL_POS_SET_LEFT) nx = cb_x + m->pos_left;
            else if (m->pos_set & XLL_POS_SET_RIGHT) nx = cb_x + cb_w - m->w - m->pos_right;
            if (m->pos_set & XLL_POS_SET_TOP) ny = cb_y + m->pos_top;
            else if (m->pos_set & XLL_POS_SET_BOTTOM) ny = cb_y + cb_h - m->h - m->pos_bottom;
            xll_shift_subtree(&ec, bi, nx - m->x, ny - m->y);
        }
        if (m->has_transform) {
            xll_apply_transform_subtree(&ec, bi, m->tx, m->ty, m->sx, m->sy);
        }
    }

    xl_css_free_sheet(sheet);
    free(stack);
    free(style_buf);
    free(merged_buf);
    free(vars_buf);
    free(base_with_vars);
    free(extracted_css);
    free(combined_css);
    free(local_meta);
    return ec.count;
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
    uint32_t *argb_out,
    uint8_t *visible_out,
    size_t cap
) {
    return xll_layout_internal(
        html, html_n, css, css_n,
        viewport_w, scroll_y, view_h,
        x_out, y_out, w_out, h_out, argb_out, visible_out, cap,
        NULL, 0u, NULL, 0u
    );
}

static uint32_t xll_auto_text_color(uint32_t bg_rgba) {
    uint32_t a = (bg_rgba >> 24) & 0xFFu;
    if (a < 128u) return 0xFFE8ECF4u;
    uint32_t r = (bg_rgba >> 16) & 0xFFu;
    uint32_t g = (bg_rgba >> 8) & 0xFFu;
    uint32_t b = bg_rgba & 0xFFu;
    uint32_t luma = (77u * r + 150u * g + 29u * b) >> 8;
    return (luma > 165u) ? 0xFF111827u : 0xFFE8ECF4u;
}

/* Iterative stable bottom-up merge sort by z_index ascending (v8.2 #54) */
static void xll_stable_sort_zindex(const xll_box_meta *meta, size_t *order, size_t *tmp, size_t n) {
    for (size_t width = 1u; width < n; width *= 2u) {
        for (size_t left = 0u; left < n; left += 2u * width) {
            size_t mid = left + width;
            if (mid > n) mid = n;
            size_t right = left + 2u * width;
            if (right > n) right = n;
            size_t i = left, j = mid, k = left;
            while (i < mid && j < right) {
                /* <= preserves document order for equal z_index (stable) */
                if (meta[order[i]].z_index <= meta[order[j]].z_index) {
                    tmp[k++] = order[i++];
                } else {
                    tmp[k++] = order[j++];
                }
            }
            while (i < mid) tmp[k++] = order[i++];
            while (j < right) tmp[k++] = order[j++];
        }
        memcpy(order, tmp, n * sizeof(size_t));
    }
}

static int xll_paint_rect_c(
    uint8_t *fb, uint32_t fb_w, uint32_t fb_h,
    float x, float y, float w, float h, uint32_t rgba,
    int is_clipped, float cx0, float cy0, float cx1, float cy1
) {
    if (is_clipped) {
        return xl_paint_boxes_clipped(
            fb, fb_w, fb_h, &x, &y, &w, &h, &rgba, 1u,
            cx0, cy0, cx1 - cx0, cy1 - cy0
        );
    }
    return xl_paint_boxes(fb, fb_w, fb_h, &x, &y, &w, &h, &rgba, 1u);
}

static size_t xll_paint_text_c(
    uint8_t *fb, uint32_t fb_w, uint32_t fb_h,
    float x, float y, const uint8_t *text, size_t len,
    uint32_t rgba, uint32_t scale,
    int is_clipped, float cx0, float cy0, float cx1, float cy1
) {
    if (is_clipped) {
        return xl_paint_text_clipped(
            fb, fb_w, fb_h, x, y, text, len, rgba, scale,
            cx0, cy0, cx1 - cx0, cy1 - cy0
        );
    }
    return xl_paint_text(fb, fb_w, fb_h, x, y, text, len, rgba, scale);
}

static int xll_clamp_dirty_rect(
    float dx, float dy, float dw, float dh,
    uint32_t fb_w, uint32_t fb_h,
    int32_t *dx0, int32_t *dy0, int32_t *dx1, int32_t *dy1
) {
    if (!xll_is_finite_f(dx) || !xll_is_finite_f(dy) ||
        !xll_is_finite_f(dw) || !xll_is_finite_f(dh)) {
        return 0;
    }
    if (!(dw > 0.0f) || !(dh > 0.0f)) return 0;
    double x0 = (double)dx;
    double y0 = (double)dy;
    double x1 = x0 + (double)dw;
    double y1 = y0 + (double)dh;
    if (!isfinite(x1) || !isfinite(y1)) return 0;
    if (x0 < 0.0) x0 = 0.0;
    if (y0 < 0.0) y0 = 0.0;
    if (x1 > (double)fb_w) x1 = (double)fb_w;
    if (y1 > (double)fb_h) y1 = (double)fb_h;
    if (!(x1 > x0) || !(y1 > y0)) return 0;
    *dx0 = (int32_t)(x0 + 0.5);
    *dy0 = (int32_t)(y0 + 0.5);
    *dx1 = (int32_t)(x1 + 0.5);
    *dy1 = (int32_t)(y1 + 0.5);
    if (*dx0 < 0) *dx0 = 0;
    if (*dy0 < 0) *dy0 = 0;
    if (*dx1 > (int32_t)fb_w) *dx1 = (int32_t)fb_w;
    if (*dy1 > (int32_t)fb_h) *dy1 = (int32_t)fb_h;
    return (*dx0 < *dx1 && *dy0 < *dy1) ? 1 : 0;
}

static int xll_layout_paint_impl(
    const uint8_t *html,
    size_t html_n,
    const uint8_t *css,
    size_t css_n,
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float scroll_y,
    int use_dirty,
    float dirty_x,
    float dirty_y,
    float dirty_w,
    float dirty_h,
    size_t *visible_out
) {
    if (!html || !fb || fb_w == 0u || fb_h == 0u) {
        if (visible_out) *visible_out = 0u;
        return 0;
    }
    if (fb_w > 16384u || fb_h > 16384u || (size_t)fb_w > SIZE_MAX / 4u / (size_t)fb_h) {
        if (visible_out) *visible_out = 0u;
        return 0;
    }
    if (!xll_is_finite_f(scroll_y)) scroll_y = 0.0f;

    int32_t dx0 = 0, dy0 = 0, dx1 = (int32_t)fb_w, dy1 = (int32_t)fb_h;
    int sub_active = 0;
    if (use_dirty) {
        if (!xll_clamp_dirty_rect(dirty_x, dirty_y, dirty_w, dirty_h, fb_w, fb_h, &dx0, &dy0, &dx1, &dy1)) {
            if (visible_out) *visible_out = 0u;
            return 0;
        }
        if (dx0 != 0 || dy0 != 0 || dx1 != (int32_t)fb_w || dy1 != (int32_t)fb_h) {
            sub_active = 1;
        }
    }

    uint8_t *dst_fb = fb;
    uint32_t dst_w = fb_w;
    uint32_t dst_h = fb_h;
    float off_x = 0.0f;
    float off_y = 0.0f;
    uint8_t *dirty_fb = NULL;
    if (sub_active) {
        dst_w = (uint32_t)(dx1 - dx0);
        dst_h = (uint32_t)(dy1 - dy0);
        off_x = (float)dx0;
        off_y = (float)dy0;
        size_t sub_bytes = (size_t)dst_w * (size_t)dst_h * 4u;
        dirty_fb = (uint8_t *)malloc(sub_bytes);
        if (!dirty_fb) {
            if (visible_out) *visible_out = 0u;
            return 0;
        }
        size_t src_stride = (size_t)fb_w * 4u;
        size_t sub_stride = (size_t)dst_w * 4u;
        for (uint32_t ry = 0u; ry < dst_h; ry++) {
            memcpy(
                dirty_fb + (size_t)ry * sub_stride,
                fb + ((size_t)(dy0 + (int32_t)ry) * src_stride) + (size_t)dx0 * 4u,
                sub_stride
            );
        }
        dst_fb = dirty_fb;
    }

    size_t cap = XLL_MAX_BOXES;
    float *xs = (float *)malloc(cap * sizeof(float));
    float *ys = (float *)malloc(cap * sizeof(float));
    float *ws = (float *)malloc(cap * sizeof(float));
    float *hs = (float *)malloc(cap * sizeof(float));
    uint32_t *cs = (uint32_t *)malloc(cap * sizeof(uint32_t));
    uint8_t *vis = (uint8_t *)malloc(cap);
    xll_box_meta *meta = (xll_box_meta *)calloc(cap, sizeof(xll_box_meta));
    uint8_t *text_pool = (uint8_t *)malloc(XLL_TEXT_POOL_CAP);

    if (!xs || !ys || !ws || !hs || !cs || !vis || !meta || !text_pool) {
        free(dirty_fb);
        free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
        free(meta); free(text_pool);
        if (visible_out) *visible_out = 0u;
        return 0;
    }

    size_t total = xll_layout_internal(
        html, html_n, css, css_n,
        (float)fb_w, scroll_y, (float)fb_h,
        xs, ys, ws, hs, cs, vis, cap,
        meta, cap, text_pool, XLL_TEXT_POOL_CAP
    );
    if (total > cap) total = cap;

    /* Build stable painter's order (sorted by z-index ascending if any box has z_index != 0) */
    size_t *order = NULL;
    int need_zsort = 0;
    for (size_t i = 0u; i < total; i++) {
        if (vis[i] && meta[i].z_index != 0) {
            need_zsort = 1;
            break;
        }
    }
    if (need_zsort && total > 1u) {
        order = (size_t *)malloc(total * sizeof(size_t));
        size_t *tmp = (size_t *)malloc(total * sizeof(size_t));
        if (order && tmp) {
            for (size_t i = 0u; i < total; i++) order[i] = i;
            xll_stable_sort_zindex(meta, order, tmp, total);
        } else {
            free(order);
            order = NULL;
        }
        free(tmp);
    }

    size_t nv = 0u;
    int painted = 0;
    float fdx0 = (float)dx0, fdy0 = (float)dy0, fdx1 = (float)dx1, fdy1 = (float)dy1;

    for (size_t oi = 0u; oi < total; oi++) {
        size_t i = order ? order[oi] : oi;
        if (!vis[i]) continue;

        const xll_box_meta *m = &meta[i];
        float raw_bx = xs[i];
        float raw_by = ys[i] - scroll_y;
        float bw = ws[i];
        float bh = hs[i];

        /* Skip boxes completely outside the dirty rect (with conservative edge margin
         * for text underlines, borders, and list markers) (#60). */
        if (sub_active) {
            float reach_x0 = raw_bx - 1.0f;
            float reach_y0 = raw_by - 1.0f;
            float reach_x1 = raw_bx + bw + 8.0f;
            float reach_y1 = raw_by + bh + 8.0f;
            if (reach_x1 <= fdx0 || reach_x0 >= fdx1 || reach_y1 <= fdy0 || reach_y0 >= fdy1) {
                continue;
            }
        }

        nv++;
        /* visibility: hidden reserves layout space (counted above) but skips painting */
        if (m->vis_hidden) continue;

        /* Compute hierarchical overflow: hidden clip rect from strict ancestors (v8.2 #52) */
        float cx0 = 0.0f, cy0 = 0.0f, cx1 = (float)fb_w, cy1 = (float)fb_h;
        int is_clipped = 0;
        size_t anc = m->parent_idx;
        size_t depth = 0u;
        while (anc != SIZE_MAX && anc < total && depth < XLL_MAX_DEPTH) {
            const xll_box_meta *am = &meta[anc];
            if (am->overflow_hidden) {
                float ax0 = am->x;
                float ay0 = am->y - scroll_y;
                float ax1 = ax0 + am->w;
                float ay1 = ay0 + am->h;
                if (ax0 > cx0) cx0 = ax0;
                if (ay0 > cy0) cy0 = ay0;
                if (ax1 < cx1) cx1 = ax1;
                if (ay1 < cy1) cy1 = ay1;
                is_clipped = 1;
            }
            anc = am->parent_idx;
            depth++;
        }
        if (cx0 >= cx1 || cy0 >= cy1) continue;

        float bx = raw_bx - off_x;
        float by = raw_by - off_y;
        float scx0 = cx0 - off_x;
        float scy0 = cy0 - off_y;
        float scx1 = cx1 - off_x;
        float scy1 = cy1 - off_y;
        uint32_t bg = cs[i];
        int drew_box = 0;

        /* 1. Background fill (rounded rect or sharp rect, clipped to ancestor overflow: hidden) */
        if (((bg >> 24) & 0xFFu) > 0u) {
            if (m->border_radius > 0.0f &&
                (!is_clipped || (raw_bx >= cx0 && raw_by >= cy0 && raw_bx + bw <= cx1 && raw_by + bh <= cy1))) {
                drew_box |= xl_paint_rounded_rect(dst_fb, dst_w, dst_h, bx, by, bw, bh, m->border_radius, bg);
            } else {
                drew_box |= xll_paint_rect_c(dst_fb, dst_w, dst_h, bx, by, bw, bh, bg, is_clipped, scx0, scy0, scx1, scy1);
            }
        }

        /* 2. Borders (uniform fast path when unclipped, or per-side clipped decomposition) */
        if (m->has_border && ((m->border_rgba >> 24) & 0xFFu) > 0u) {
            if (!is_clipped && m->bt > 0.0f && m->bt == m->br && m->br == m->bb && m->bb == m->bl) {
                drew_box |= xl_paint_border(dst_fb, dst_w, dst_h, bx, by, bw, bh, m->bt, m->border_rgba);
            } else {
                uint32_t bcol = m->border_rgba;
                if (m->bt > 0.0f) {
                    float ry = by, rh = (m->bt < bh) ? m->bt : bh;
                    drew_box |= xll_paint_rect_c(dst_fb, dst_w, dst_h, bx, ry, bw, rh, bcol, is_clipped, scx0, scy0, scx1, scy1);
                }
                if (m->bb > 0.0f && bh > m->bt) {
                    float rh = (m->bb < bh - m->bt) ? m->bb : (bh - m->bt);
                    float ry = by + bh - rh;
                    drew_box |= xll_paint_rect_c(dst_fb, dst_w, dst_h, bx, ry, bw, rh, bcol, is_clipped, scx0, scy0, scx1, scy1);
                }
                float mid_h = bh - m->bt - m->bb;
                if (mid_h > 0.0f) {
                    float mid_y = by + m->bt;
                    if (m->bl > 0.0f) {
                        float rw = (m->bl < bw) ? m->bl : bw;
                        drew_box |= xll_paint_rect_c(dst_fb, dst_w, dst_h, bx, mid_y, rw, mid_h, bcol, is_clipped, scx0, scy0, scx1, scy1);
                    }
                    if (m->br > 0.0f && bw > m->bl) {
                        float rw = (m->br < bw - m->bl) ? m->br : (bw - m->bl);
                        float rx = bx + bw - rw;
                        drew_box |= xll_paint_rect_c(dst_fb, dst_w, dst_h, rx, mid_y, rw, mid_h, bcol, is_clipped, scx0, scy0, scx1, scy1);
                    }
                }
            }
        }

        /* Self clip for box's own text/markers if this box itself has overflow: hidden */
        float tx0 = scx0, ty0 = scy0, tx1 = scx1, ty1 = scy1;
        int self_clipped = is_clipped;
        if (m->overflow_hidden) {
            if (bx > tx0) tx0 = bx;
            if (by > ty0) ty0 = by;
            if (bx + bw < tx1) tx1 = bx + bw;
            if (by + bh < ty1) ty1 = by + bh;
            self_clipped = 1;
        }

        /* 2b. <ul>/<ol> list item bullet or number marker */
        if (tx0 < tx1 && ty0 < ty1) {
            if (m->marker_kind == XLL_LIST_UL && bw > 8.0f && bh > 4.0f) {
                uint32_t mcol = m->has_fg ? m->fg_rgba : xll_auto_text_color(bg);
                float mx = bx + m->bl + 6.0f;
                float my = by + m->pt + m->bt + 2.0f;
                float mw = 4.0f, mh = 4.0f;
                drew_box |= xll_paint_rect_c(dst_fb, dst_w, dst_h, mx, my, mw, mh, mcol, self_clipped, tx0, ty0, tx1, ty1);
            } else if (m->marker_kind == XLL_LIST_OL && bw > 16.0f && bh > 6.0f) {
                uint32_t mcol = m->has_fg ? m->fg_rgba : xll_auto_text_color(bg);
                char mbuf[8];
                size_t mlen = 0u;
                uint32_t num = m->marker_num ? m->marker_num : 1u;
                char rev[8];
                size_t rlen = 0u;
                while (num > 0u && rlen < 6u) {
                    rev[rlen++] = (char)('0' + (num % 10u));
                    num /= 10u;
                }
                for (size_t rk = 0u; rk < rlen; rk++) mbuf[mlen++] = rev[rlen - 1u - rk];
                mbuf[mlen++] = '.';
                float mx = bx + m->bl + 2.0f;
                float my = by + m->pt + m->bt;
                (void)xll_paint_text_c(dst_fb, dst_w, dst_h, mx, my, (const uint8_t *)mbuf, mlen, mcol, 1u, self_clipped, tx0, ty0, tx1, ty1);
            }
        }

        /* 3. Text glyphs (with word wrap, text-align, underline, clipping) */
        if (tx0 < tx1 && ty0 < ty1 &&
            m->text_len > 0u && bw > 2.0f && bh > 2.0f &&
            (size_t)m->text_off + (size_t)m->text_len <= XLL_TEXT_POOL_CAP) {
            uint32_t scale = 1u;
            if (m->font_size >= 40.0f) scale = 3u;
            else if (m->font_size >= 28.0f) scale = 2u;

            uint32_t fg = m->has_fg ? m->fg_rgba : xll_auto_text_color(bg);
            float tx = bx + m->pl + m->bl;
            float ty = by + m->pt + m->bt;
            float avail_w = bw - m->pl - m->pr - m->bl - m->br;
            if (avail_w < (float)(8u * scale)) {
                tx = bx + m->bl;
                avail_w = bw - m->bl - m->br;
            }
            float cell_w = (float)(8u * scale);
            float line_h = (float)(10u * scale);
            size_t max_chars = (avail_w >= cell_w) ? (size_t)(avail_w / cell_w) : 0u;

            if (max_chars > 0u) {
                const uint8_t *tptr = text_pool + m->text_off;
                size_t tlen = (size_t)m->text_len;
                size_t pos = 0u;
                while (pos < tlen && ty + (float)(8u * scale) <= by + bh + 0.5f) {
                    size_t take = tlen - pos;
                    if (take > max_chars) {
                        /* Prefer breaking at last space within max_chars */
                        size_t brk = max_chars;
                        while (brk > 0u && tptr[pos + brk] != ' ') brk--;
                        take = (brk > 0u) ? brk : max_chars;
                    }
                    float line_w = (float)take * cell_w;
                    float lx = tx;
                    if (m->text_align == XLL_ALIGN_CENTER && avail_w > line_w) {
                        lx = tx + (avail_w - line_w) * 0.5f;
                    } else if (m->text_align == XLL_ALIGN_RIGHT && avail_w > line_w) {
                        lx = tx + (avail_w - line_w);
                    }
                    (void)xll_paint_text_c(dst_fb, dst_w, dst_h, lx, ty, tptr + pos, take, fg, scale, self_clipped, tx0, ty0, tx1, ty1);
                    if ((m->text_deco & XLL_TD_UNDERLINE) != 0u && line_w > 0.0f) {
                        float uy = ty + (float)(8u * scale);
                        float uh = (float)scale;
                        (void)xll_paint_rect_c(dst_fb, dst_w, dst_h, lx, uy, line_w, uh, fg, self_clipped, tx0, ty0, tx1, ty1);
                    }
                    pos += take;
                    while (pos < tlen && tptr[pos] == ' ') pos++;
                    ty += line_h;
                }
            }
        }

        if (drew_box) painted++;
    }

    if (sub_active) {
        size_t dst_stride = (size_t)fb_w * 4u;
        size_t sub_stride = (size_t)dst_w * 4u;
        for (uint32_t ry = 0u; ry < dst_h; ry++) {
            memcpy(
                fb + ((size_t)(dy0 + (int32_t)ry) * dst_stride) + (size_t)dx0 * 4u,
                dirty_fb + (size_t)ry * sub_stride,
                sub_stride
            );
        }
    }

    if (visible_out) *visible_out = nv;

    free(dirty_fb);
    free(order);
    free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
    free(meta); free(text_pool);
    return painted;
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
    return xll_layout_paint_impl(
        html, html_n, css, css_n,
        fb, fb_w, fb_h, scroll_y,
        0, 0.0f, 0.0f, 0.0f, 0.0f,
        visible_out
    );
}

XENO_KERNEL_API int xl_layout_paint_dirty(
    const uint8_t *html,
    size_t html_n,
    const uint8_t *css,
    size_t css_n,
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float scroll_y,
    float dirty_x,
    float dirty_y,
    float dirty_w,
    float dirty_h,
    size_t *visible_out
) {
    return xll_layout_paint_impl(
        html, html_n, css, css_n,
        fb, fb_w, fb_h, scroll_y,
        1, dirty_x, dirty_y, dirty_w, dirty_h,
        visible_out
    );
}

/* Hit-test (px, py) against laid-out boxes in reverse painter's order.
 * Returns index of topmost visible box containing (px, py), or -1. */
XENO_KERNEL_API int32_t xl_layout_hit_test(
    const float *x,
    const float *y,
    const float *w,
    const float *h,
    const uint8_t *visible,
    size_t n,
    float px,
    float py
) {
    if (!x || !y || !w || !h || n == 0u) return -1;
    if (!xll_is_finite_f(px) || !xll_is_finite_f(py)) return -1;
    if (n > (size_t)INT32_MAX) n = (size_t)INT32_MAX;

    for (size_t idx = n; idx > 0u; idx--) {
        size_t i = idx - 1u;
        if (visible && !visible[i]) continue;
        float bx = x[i], by = y[i], bw = w[i], bh = h[i];
        if (!xll_is_finite_f(bx) || !xll_is_finite_f(by) ||
            !xll_is_finite_f(bw) || !xll_is_finite_f(bh)) continue;
        if (bw <= 0.0f || bh <= 0.0f) continue;
        if (px >= bx && px < bx + bw && py >= by && py < by + bh) {
            return (int32_t)i;
        }
    }
    return -1;
}

/* =========================================================================
 * v12.0 #113 — Canvas text selection hit-test
 * ========================================================================= */
XENO_KERNEL_API size_t xl_layout_select_text_range(
    const uint8_t *html,
    size_t html_len,
    float x0,
    float y0,
    float x1,
    float y1,
    float vw,
    float vh,
    uint8_t *out_buf,
    size_t out_cap
) {
    if (!html || !out_buf || html_len == 0u || out_cap == 0u) return 0u;
    if (!xll_is_finite_f(x0) || !xll_is_finite_f(y0) ||
        !xll_is_finite_f(x1) || !xll_is_finite_f(y1) ||
        !xll_is_finite_f(vw) || !xll_is_finite_f(vh) ||
        vw <= 0.0f || vh <= 0.0f) {
        return 0u;
    }
    float sx0 = (x0 < x1) ? x0 : x1;
    float sx1 = (x0 < x1) ? x1 : x0;
    float sy0 = (y0 < y1) ? y0 : y1;
    float sy1 = (y0 < y1) ? y1 : y0;
    if (sx1 <= sx0 || sy1 <= sy0) {
        out_buf[0] = '\0';
        return 0u;
    }

    size_t cap = XLL_MAX_BOXES;
    float *xs = (float *)malloc(cap * sizeof(float));
    float *ys = (float *)malloc(cap * sizeof(float));
    float *ws = (float *)malloc(cap * sizeof(float));
    float *hs = (float *)malloc(cap * sizeof(float));
    uint32_t *cs = (uint32_t *)malloc(cap * sizeof(uint32_t));
    uint8_t *vis = (uint8_t *)malloc(cap);
    xll_box_meta *meta = (xll_box_meta *)calloc(cap, sizeof(xll_box_meta));
    uint8_t *text_pool = (uint8_t *)malloc(XLL_TEXT_POOL_CAP);
    if (!xs || !ys || !ws || !hs || !cs || !vis || !meta || !text_pool) {
        free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
        free(meta); free(text_pool);
        return 0u;
    }

    size_t total = xll_layout_internal(
        html, html_len, NULL, 0u,
        vw, 0.0f, vh,
        xs, ys, ws, hs, cs, vis, cap,
        meta, cap, text_pool, XLL_TEXT_POOL_CAP
    );
    if (total > cap) total = cap;

    size_t out_n = 0u;
    for (size_t i = 0u; i < total; i++) {
        const xll_box_meta *m = &meta[i];
        if (!vis[i] || m->text_len == 0u || ws[i] <= 2.0f || hs[i] <= 2.0f) continue;
        if ((size_t)m->text_off + (size_t)m->text_len > XLL_TEXT_POOL_CAP) continue;
        uint32_t scale = 1u;
        if (m->font_size >= 40.0f) scale = 3u;
        else if (m->font_size >= 28.0f) scale = 2u;
        float tx = xs[i] + m->pl + m->bl;
        float ty = ys[i] + m->pt + m->bt;
        float avail_w = ws[i] - m->pl - m->pr - m->bl - m->br;
        float cell_w = (float)(8u * scale);
        float line_h = (float)(10u * scale);
        if (avail_w < cell_w) {
            tx = xs[i] + m->bl;
            avail_w = ws[i] - m->bl - m->br;
        }
        size_t max_chars = (avail_w >= cell_w) ? (size_t)(avail_w / cell_w) : 0u;
        if (max_chars == 0u) continue;

        const uint8_t *tptr = text_pool + m->text_off;
        size_t tlen = (size_t)m->text_len;
        size_t pos = 0u;
        int box_emitted = 0;

        while (pos < tlen && ty + (float)(8u * scale) <= ys[i] + hs[i] + 0.5f) {
            size_t take = tlen - pos;
            if (take > max_chars) {
                size_t brk = max_chars;
                while (brk > 0u && tptr[pos + brk] != ' ') brk--;
                take = (brk > 0u) ? brk : max_chars;
            }
            float line_w = (float)take * cell_w;
            float lx = tx;
            if (m->text_align == XLL_ALIGN_CENTER && avail_w > line_w) {
                lx = tx + (avail_w - line_w) * 0.5f;
            } else if (m->text_align == XLL_ALIGN_RIGHT && avail_w > line_w) {
                lx = tx + (avail_w - line_w);
            }
            if (ty + line_h > sy0 && ty < sy1) {
                size_t got_line = 0u;
                for (size_t c = 0u; c < take; c++) {
                    float cx0 = lx + (float)c * cell_w;
                    float cx1 = cx0 + cell_w;
                    if (cx1 > sx0 && cx0 < sx1) {
                        if (!got_line && out_n > 0u && out_n < out_cap) {
                            out_buf[out_n++] = box_emitted ? ' ' : '\n';
                        }
                        if (out_n >= out_cap) break;
                        out_buf[out_n++] = tptr[pos + c];
                        got_line = 1u;
                        box_emitted = 1;
                    }
                }
            }
            pos += take;
            while (pos < tlen && tptr[pos] == ' ') pos++;
            ty += line_h;
        }
    }

    if (out_n < out_cap) out_buf[out_n] = '\0';
    free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
    free(meta); free(text_pool);
    return out_n;
}

/* =========================================================================
 * v12.0 #117 — Multi-column e-book pagination
 * ========================================================================= */
XENO_KERNEL_API size_t xl_layout_paginate_columns(
    const uint8_t *html,
    size_t html_len,
    float vw,
    float vh,
    uint32_t col_count,
    float col_gap,
    xl_page_col_t *out_pages,
    size_t max_pages
) {
    if (!html || !out_pages || html_len == 0u || max_pages == 0u ||
        col_count == 0u || col_count > 16u) {
        return 0u;
    }
    if (!xll_is_finite_f(vw) || !xll_is_finite_f(vh) || !xll_is_finite_f(col_gap) ||
        vw <= 0.0f || vh <= 0.0f || col_gap < 0.0f) {
        return 0u;
    }
    float total_gap = col_gap * (float)(col_count - 1u);
    float col_w = (vw - total_gap) / (float)col_count;
    if (col_w <= 1.0f) return 0u;

    size_t cap = XLL_MAX_BOXES;
    float *xs = (float *)malloc(cap * sizeof(float));
    float *ys = (float *)malloc(cap * sizeof(float));
    float *ws = (float *)malloc(cap * sizeof(float));
    float *hs = (float *)malloc(cap * sizeof(float));
    uint32_t *cs = (uint32_t *)malloc(cap * sizeof(uint32_t));
    uint8_t *vis = (uint8_t *)malloc(cap);
    if (!xs || !ys || !ws || !hs || !cs || !vis) {
        free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
        return 0u;
    }

    size_t total = xll_layout_internal(
        html, html_len, NULL, 0u,
        col_w, 0.0f, 1000000.0f,
        xs, ys, ws, hs, cs, vis, cap,
        NULL, 0u, NULL, 0u
    );
    if (total > cap) total = cap;

    size_t n_out = 0u;
    uint32_t page_idx = 0u, col_idx = 0u;
    float col_y0 = 0.0f;
    uint32_t box_start = 0u, box_count = 0u;

    for (size_t i = 0u; i < total; i++) {
        float by = ys[i];
        float bb = ys[i] + (hs[i] > 0.0f ? hs[i] : 0.0f);
        if (box_count > 0u && bb - col_y0 > vh) {
            if (n_out < max_pages) {
                out_pages[n_out].x = (float)col_idx * (col_w + col_gap);
                out_pages[n_out].y = 0.0f;
                out_pages[n_out].w = col_w;
                out_pages[n_out].h = vh;
                out_pages[n_out].page_idx = page_idx;
                out_pages[n_out].col_idx = col_idx;
                out_pages[n_out].box_start = box_start;
                out_pages[n_out].box_count = box_count;
                n_out++;
            } else {
                box_count = 0u;
                break;
            }
            col_idx++;
            if (col_idx >= col_count) {
                col_idx = 0u;
                page_idx++;
            }
            col_y0 = by;
            box_start = (uint32_t)i;
            box_count = 0u;
        }
        if (box_count == 0u) {
            col_y0 = by;
            box_start = (uint32_t)i;
        }
        box_count++;
    }
    if (box_count > 0u && n_out < max_pages) {
        out_pages[n_out].x = (float)col_idx * (col_w + col_gap);
        out_pages[n_out].y = 0.0f;
        out_pages[n_out].w = col_w;
        out_pages[n_out].h = vh;
        out_pages[n_out].page_idx = page_idx;
        out_pages[n_out].col_idx = col_idx;
        out_pages[n_out].box_start = box_start;
        out_pages[n_out].box_count = box_count;
        n_out++;
    }

    free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
    return n_out;
}

/* =========================================================================
 * v12.0 #321 — Pure C99 LaTeX math typesetter (\frac, ^, _, \sqrt, Greek)
 * ========================================================================= */
typedef struct {
    const uint8_t *tex;
    size_t len;
    size_t pos;
    xl_math_box_t *boxes;
    size_t count;
    size_t max_boxes;
    int depth;
} xlm_ctx;

typedef struct {
    float w;
    float ascent;
    float descent;
} xlm_metrics;

static const struct {
    const char *name;
    const char *utf8;
} k_xlm_syms[] = {
    {"alpha",   "\xCE\xB1"}, {"beta",    "\xCE\xB2"}, {"gamma",   "\xCE\xB3"},
    {"delta",   "\xCE\xB4"}, {"epsilon", "\xCE\xB5"}, {"theta",   "\xCE\xB8"},
    {"lambda",  "\xCE\xBB"}, {"mu",      "\xCE\xBC"}, {"pi",      "\xCF\x80"},
    {"sigma",   "\xCF\x83"}, {"phi",     "\xCF\x86"}, {"omega",   "\xCF\x89"},
    {"Delta",   "\xCE\x94"}, {"Sigma",   "\xCE\xA3"}, {"Omega",   "\xCE\xA9"},
    {"infty",   "\xE2\x88\x9E"}, {"pm",  "\xC2\xB1"}, {"cdot",    "\xC2\xB7"},
    {"times",   "\xC3\x97"}, {"leq",     "\xE2\x89\xA4"}, {"geq", "\xE2\x89\xA5"},
    {"neq",     "\xE2\x89\xA0"}
};

static void xlm_emit(xlm_ctx *c, float x, float y, float w, float h, float scale, uint8_t kind, const char *txt, size_t tlen) {
    if (c->count >= c->max_boxes) return;
    xl_math_box_t *b = &c->boxes[c->count++];
    memset(b, 0, sizeof(*b));
    b->x = x; b->y = y; b->w = w; b->h = h;
    b->font_scale = scale;
    b->kind = kind;
    if (tlen > sizeof(b->text)) tlen = sizeof(b->text);
    b->text_len = (uint8_t)tlen;
    if (tlen > 0u && txt) memcpy(b->text, txt, tlen);
}

static void xlm_skip_ws(xlm_ctx *c) {
    while (c->pos < c->len && xll_is_space(c->tex[c->pos])) c->pos++;
}

static xlm_metrics xlm_parse_seq(xlm_ctx *c, float x, float baseline, float scale, int in_brace);

static xlm_metrics xlm_parse_atom(xlm_ctx *c, float x, float baseline, float scale) {
    xlm_metrics m = {0.0f, 0.0f, 0.0f};
    if (c->depth > 16 || c->count >= c->max_boxes) return m;
    xlm_skip_ws(c);
    if (c->pos >= c->len) return m;

    uint8_t ch = c->tex[c->pos];
    if (ch == '{') {
        c->pos++;
        c->depth++;
        m = xlm_parse_seq(c, x, baseline, scale, 1);
        c->depth--;
        return m;
    }
    if (ch == '\\') {
        c->pos++;
        size_t ns = c->pos;
        while (c->pos < c->len &&
               ((c->tex[c->pos] >= 'a' && c->tex[c->pos] <= 'z') ||
                (c->tex[c->pos] >= 'A' && c->tex[c->pos] <= 'Z'))) {
            c->pos++;
        }
        size_t nl = c->pos - ns;
        const uint8_t *cmd = c->tex + ns;
        if (nl == 4u && memcmp(cmd, "frac", 4u) == 0) {
            float sub_s = scale * 0.8f;
            size_t n_start = c->count;
            c->depth++;
            xlm_metrics nm = xlm_parse_atom(c, x, baseline, sub_s);
            size_t d_start = c->count;
            xlm_metrics dm = xlm_parse_atom(c, x, baseline, sub_s);
            c->depth--;
            float bar_w = ((nm.w > dm.w) ? nm.w : dm.w) + 6.0f * scale;
            float bar_y = baseline - 4.0f * scale;
            float n_dx = (bar_w - nm.w) * 0.5f;
            float d_dx = (bar_w - dm.w) * 0.5f;
            float n_dy = - (nm.descent + 3.0f * scale + 4.0f * scale);
            float d_dy = (dm.ascent + 3.0f * scale - 4.0f * scale);
            for (size_t i = n_start; i < d_start; i++) {
                c->boxes[i].x += n_dx;
                c->boxes[i].y += n_dy;
            }
            for (size_t i = d_start; i < c->count; i++) {
                c->boxes[i].x += d_dx;
                c->boxes[i].y += d_dy;
            }
            xlm_emit(c, x, bar_y, bar_w, 1.5f * scale, scale, 1u, "-", 1u);
            m.w = bar_w;
            m.ascent = nm.ascent + nm.descent + 7.0f * scale;
            m.descent = dm.ascent + dm.descent + 1.0f * scale;
            return m;
        }
        if (nl == 4u && memcmp(cmd, "sqrt", 4u) == 0) {
            float rad_w = 8.0f * scale;
            size_t b_start = c->count;
            c->depth++;
            xlm_metrics bm = xlm_parse_atom(c, x + rad_w, baseline, scale);
            c->depth--;
            float h = bm.ascent + bm.descent + 2.0f * scale;
            float top_y = baseline - bm.ascent - 2.0f * scale;
            xlm_emit(c, x, top_y, rad_w, h, scale, 2u, "\xE2\x88\x9A", 3u);
            xlm_emit(c, x + rad_w, top_y, bm.w + 2.0f * scale, 1.5f * scale, scale, 3u, "_", 1u);
            (void)b_start;
            m.w = rad_w + bm.w + 2.0f * scale;
            m.ascent = bm.ascent + 3.0f * scale;
            m.descent = bm.descent;
            return m;
        }
        for (size_t si = 0u; si < sizeof(k_xlm_syms) / sizeof(k_xlm_syms[0]); si++) {
            size_t sl = strlen(k_xlm_syms[si].name);
            if (nl == sl && memcmp(cmd, k_xlm_syms[si].name, nl) == 0) {
                const char *u = k_xlm_syms[si].utf8;
                float cw = 9.0f * scale, chh = 10.0f * scale;
                xlm_emit(c, x, baseline - chh * 0.8f, cw, chh, scale, 0u, u, strlen(u));
                m.w = cw; m.ascent = chh * 0.8f; m.descent = chh * 0.2f;
                return m;
            }
        }
        /* Unknown command fallback: emit literal name */
        if (nl > 0u) {
            float cw = (float)nl * 7.5f * scale, chh = 10.0f * scale;
            xlm_emit(c, x, baseline - chh * 0.8f, cw, chh, scale, 0u, (const char *)cmd, nl);
            m.w = cw; m.ascent = chh * 0.8f; m.descent = chh * 0.2f;
        }
        return m;
    }
    /* Single char token */
    c->pos++;
    float cw = 8.0f * scale;
    float chh = 10.0f * scale;
    char single = (char)ch;
    xlm_emit(c, x, baseline - chh * 0.8f, cw, chh, scale, 0u, &single, 1u);
    m.w = cw; m.ascent = chh * 0.8f; m.descent = chh * 0.2f;
    return m;
}

static xlm_metrics xlm_parse_seq(xlm_ctx *c, float x, float baseline, float scale, int in_brace) {
    xlm_metrics total = {0.0f, 8.0f * scale, 2.0f * scale};
    float cur_x = x;
    while (c->pos < c->len && c->count < c->max_boxes) {
        xlm_skip_ws(c);
        if (c->pos >= c->len) break;
        if (in_brace && c->tex[c->pos] == '}') {
            c->pos++;
            break;
        }
        if (c->tex[c->pos] == '}' && !in_brace) {
            c->pos++;
            continue;
        }
        if (c->tex[c->pos] == '^' || c->tex[c->pos] == '_') {
            /* Standalone script without base */
            c->pos++;
            continue;
        }
        xlm_metrics am = xlm_parse_atom(c, cur_x, baseline, scale);
        cur_x += am.w;
        if (am.ascent > total.ascent) total.ascent = am.ascent;
        if (am.descent > total.descent) total.descent = am.descent;

        float script_max_w = 0.0f;
        for (int pass = 0; pass < 2; pass++) {
            xlm_skip_ws(c);
            if (c->pos >= c->len) break;
            uint8_t op = c->tex[c->pos];
            if (op != '^' && op != '_') break;
            c->pos++;
            float ss = scale * 0.65f;
            float sbase = (op == '^') ? (baseline - am.ascent * 0.6f) : (baseline + am.descent + 3.0f * scale);
            size_t s_start = c->count;
            c->depth++;
            xlm_metrics sm = xlm_parse_atom(c, cur_x, sbase, ss);
            c->depth--;
            if (op == '^') {
                float top = am.ascent * 0.6f + sm.ascent;
                if (top > total.ascent) total.ascent = top;
            } else {
                float bot = am.descent + 3.0f * scale + sm.descent;
                if (bot > total.descent) total.descent = bot;
            }
            if (sm.w > script_max_w) script_max_w = sm.w;
            (void)s_start;
        }
        cur_x += script_max_w;
    }
    total.w = cur_x - x;
    return total;
}

XENO_KERNEL_API size_t xl_math_layout_expr(
    const uint8_t *tex,
    size_t tex_len,
    xl_math_box_t *out_boxes,
    size_t max_boxes
) {
    if (!tex || !out_boxes || tex_len == 0u || max_boxes == 0u || tex_len > 4096u) return 0u;
    xlm_ctx c;
    c.tex = tex;
    c.len = tex_len;
    c.pos = 0u;
    c.boxes = out_boxes;
    c.count = 0u;
    c.max_boxes = max_boxes;
    c.depth = 0;
    xlm_metrics m = xlm_parse_seq(&c, 0.0f, 16.0f, 1.0f, 0);
    /* Shift vertically so minimum y starts >= 0 */
    float min_y = 0.0f;
    for (size_t i = 0u; i < c.count; i++) {
        if (out_boxes[i].y < min_y) min_y = out_boxes[i].y;
    }
    if (min_y < 0.0f) {
        for (size_t i = 0u; i < c.count; i++) out_boxes[i].y -= min_y;
    }
    (void)m;
    return c.count;
}
