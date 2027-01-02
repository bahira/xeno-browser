/* =========================================================================
 * XL-Engine P3 — Fast rectangle, border, rounded-rect & bitmap text painter
 * into an RGBA8 framebuffer (pure ISO C99, zero external deps).
 *
 * Fast path:
 *   - Zero-division exact /255 rounding: t = v + 128; ((t + (t >> 8)) >> 8)
 *     matches (v + 127) / 255 bit-for-bit across all v in [0, 65025].
 *   - 4-pixel unrolled opaque word-fill (strict-aliasing-safe via memcpy).
 *   - 4-pixel unrolled translucent alpha-blend loop.
 *   - Zero-sqrt binary-searched corner chord spans for rounded rectangles.
 *   - 8x8 bitmap glyph rasterizer with horizontal run coalescing & clipping.
 * ========================================================================= */

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "xeno_kernels.h"
#include "xl_font.h"

#define XP_MAX_EDGE 16384u

static uint8_t xp_div255(uint32_t v) {
    uint32_t t = v + 128u;
    return (uint8_t)((t + (t >> 8)) >> 8);
}

static int xp_valid_fb(const uint8_t *fb, uint32_t fb_w, uint32_t fb_h) {
    if (!fb) return 0;
    if (fb_w == 0u || fb_h == 0u || fb_w > XP_MAX_EDGE || fb_h > XP_MAX_EDGE) return 0;
    if ((size_t)fb_w > SIZE_MAX / 4u / (size_t)fb_h) return 0;
    return 1;
}

static int xp_is_finite_f(float v) {
    return isfinite(v) ? 1 : 0;
}

static int xp_is_finite_d(double v) {
    uint64_t bits = 0u;
    memcpy(&bits, &v, sizeof(bits));
    return ((bits & 0x7FF0000000000000ULL) != 0x7FF0000000000000ULL) ? 1 : 0;
}

static double xp_fabs_d(double v) {
    return (v < 0.0) ? -v : v;
}

static double xp_floor_d(double v) {
    if (!(v >= -2147483648.0 && v <= 2147483647.0)) return v;
    int64_t i = (int64_t)v;
    double di = (double)i;
    return (v < di) ? (di - 1.0) : di;
}

static double xp_ceil_d(double v) {
    if (!(v >= -2147483648.0 && v <= 2147483647.0)) return v;
    int64_t i = (int64_t)v;
    double di = (double)i;
    return (v > di) ? (di + 1.0) : di;
}

static double xp_sqrt_d(double x) {
    if (!(x > 0.0)) return 0.0;
    uint64_t bits = 0u;
    memcpy(&bits, &x, sizeof(bits));
    bits = (bits >> 1) + 0x1FF8000000000000ULL;
    double g = 0.0;
    memcpy(&g, &bits, sizeof(g));
    for (int i = 0; i < 6; i++) {
        g = 0.5 * (g + x / g);
    }
    return g;
}

static int xp_clamp_box_d(
    double dx0, double dy0, double dw, double dh,
    uint32_t fb_w, uint32_t fb_h,
    int32_t *x0, int32_t *y0, int32_t *x1, int32_t *y1
) {
    if (!isfinite(dx0) || !isfinite(dy0) || !isfinite(dw) || !isfinite(dh)) return 0;
    if (!(dw > 0.0) || !(dh > 0.0)) return 0;
    double dx1 = dx0 + dw;
    double dy1 = dy0 + dh;
    if (!isfinite(dx1) || !isfinite(dy1)) return 0;
    if (dx0 < 0.0) dx0 = 0.0;
    if (dy0 < 0.0) dy0 = 0.0;
    if (dx1 > (double)fb_w) dx1 = (double)fb_w;
    if (dy1 > (double)fb_h) dy1 = (double)fb_h;
    if (!(dx1 > dx0) || !(dy1 > dy0)) return 0;
    *x0 = (int32_t)(dx0 + 0.5);
    *y0 = (int32_t)(dy0 + 0.5);
    *x1 = (int32_t)(dx1 + 0.5);
    *y1 = (int32_t)(dy1 + 0.5);
    if (*x0 < 0) *x0 = 0;
    if (*y0 < 0) *y0 = 0;
    if (*x1 > (int32_t)fb_w) *x1 = (int32_t)fb_w;
    if (*y1 > (int32_t)fb_h) *y1 = (int32_t)fb_h;
    if (*x0 >= *x1 || *y0 >= *y1) return 0;
    return 1;
}

static int xp_clamp_box(
    float x, float y, float w, float h,
    uint32_t fb_w, uint32_t fb_h,
    int32_t *x0, int32_t *y0, int32_t *x1, int32_t *y1
) {
    if (!xp_is_finite_f(x) || !xp_is_finite_f(y) || !xp_is_finite_f(w) || !xp_is_finite_f(h)) return 0;
    return xp_clamp_box_d((double)x, (double)y, (double)w, (double)h, fb_w, fb_h, x0, y0, x1, y1);
}

static void xp_fill_span(
    uint8_t *row, int32_t span,
    uint32_t packed, uint32_t a, uint32_t ia,
    uint32_t sra, uint32_t sga, uint32_t sba
) {
    if (span <= 0) return;
    int32_t px = 0;
    if (a == 255u) {
        for (; px + 4 <= span; px += 4) {
            memcpy(row + 0, &packed, 4u);
            memcpy(row + 4, &packed, 4u);
            memcpy(row + 8, &packed, 4u);
            memcpy(row + 12, &packed, 4u);
            row += 16;
        }
        for (; px < span; px++) {
            memcpy(row, &packed, 4u);
            row += 4;
        }
    } else {
        /* Porter-Duff source-over onto premultiplied RGBA8 destination */
        for (; px + 4 <= span; px += 4) {
            row[0]  = xp_div255(sra + (uint32_t)row[0]  * ia);
            row[1]  = xp_div255(sga + (uint32_t)row[1]  * ia);
            row[2]  = xp_div255(sba + (uint32_t)row[2]  * ia);
            row[3]  = (uint8_t)(a + xp_div255((uint32_t)row[3]  * ia));
            row[4]  = xp_div255(sra + (uint32_t)row[4]  * ia);
            row[5]  = xp_div255(sga + (uint32_t)row[5]  * ia);
            row[6]  = xp_div255(sba + (uint32_t)row[6]  * ia);
            row[7]  = (uint8_t)(a + xp_div255((uint32_t)row[7]  * ia));
            row[8]  = xp_div255(sra + (uint32_t)row[8]  * ia);
            row[9]  = xp_div255(sga + (uint32_t)row[9]  * ia);
            row[10] = xp_div255(sba + (uint32_t)row[10] * ia);
            row[11] = (uint8_t)(a + xp_div255((uint32_t)row[11] * ia));
            row[12] = xp_div255(sra + (uint32_t)row[12] * ia);
            row[13] = xp_div255(sga + (uint32_t)row[13] * ia);
            row[14] = xp_div255(sba + (uint32_t)row[14] * ia);
            row[15] = (uint8_t)(a + xp_div255((uint32_t)row[15] * ia));
            row += 16;
        }
        for (; px < span; px++) {
            row[0] = xp_div255(sra + (uint32_t)row[0] * ia);
            row[1] = xp_div255(sga + (uint32_t)row[1] * ia);
            row[2] = xp_div255(sba + (uint32_t)row[2] * ia);
            row[3] = (uint8_t)(a + xp_div255((uint32_t)row[3] * ia));
            row += 4;
        }
    }
}

static void xp_prep_color(
    uint32_t c, /* 0xAARRGGBB */
    uint32_t *packed, uint32_t *a, uint32_t *ia,
    uint32_t *sra, uint32_t *sga, uint32_t *sba
) {
    uint32_t ca = (c >> 24) & 0xFFu;
    uint32_t sr = (c >> 16) & 0xFFu;
    uint32_t sg = (c >> 8) & 0xFFu;
    uint32_t sb = c & 0xFFu;
    uint8_t px4[4];
    px4[0] = (uint8_t)sr;
    px4[1] = (uint8_t)sg;
    px4[2] = (uint8_t)sb;
    px4[3] = 255u;
    *packed = 0u;
    memcpy(packed, px4, 4u);
    *a = ca;
    *ia = 255u - ca;
    *sra = sr * ca;
    *sga = sg * ca;
    *sba = sb * ca;
}

static int xp_paint_rect_d(
    uint8_t *fb, uint32_t fb_w, uint32_t fb_h,
    double dx, double dy, double dw, double dh,
    uint32_t packed, uint32_t a, uint32_t ia,
    uint32_t sra, uint32_t sga, uint32_t sba
) {
    int32_t x0, y0, x1, y1;
    if (!xp_clamp_box_d(dx, dy, dw, dh, fb_w, fb_h, &x0, &y0, &x1, &y1)) return 0;
    int32_t span = x1 - x0;
    for (int32_t py = y0; py < y1; py++) {
        uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)x0) * 4u;
        xp_fill_span(row, span, packed, a, ia, sra, sga, sba);
    }
    return 1;
}

static int xp_clamp_clip_rect(
    float clip_x, float clip_y, float clip_w, float clip_h,
    uint32_t fb_w, uint32_t fb_h,
    int32_t *cx0, int32_t *cy0, int32_t *cx1, int32_t *cy1
) {
    if (!xp_is_finite_f(clip_x) || !xp_is_finite_f(clip_y) ||
        !xp_is_finite_f(clip_w) || !xp_is_finite_f(clip_h)) return 0;
    if (clip_w <= 0.0f || clip_h <= 0.0f) return 0;
    return xp_clamp_box(clip_x, clip_y, clip_w, clip_h, fb_w, fb_h, cx0, cy0, cx1, cy1);
}

static int xp_paint_boxes_impl(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    const float *x,
    const float *y,
    const float *w,
    const float *h,
    const uint32_t *argb,
    size_t n_boxes,
    int32_t cx0, int32_t cy0, int32_t cx1, int32_t cy1
) {
    if (!xp_valid_fb(fb, fb_w, fb_h) || !x || !y || !w || !h || !argb) return 0;
    if (cx0 >= cx1 || cy0 >= cy1) return 0;

    int painted = 0;
    for (size_t b = 0u; b < n_boxes; b++) {
        int32_t x0, y0, x1, y1;
        if (!xp_clamp_box(x[b], y[b], w[b], h[b], fb_w, fb_h, &x0, &y0, &x1, &y1)) continue;
        if (x0 < cx0) x0 = cx0;
        if (y0 < cy0) y0 = cy0;
        if (x1 > cx1) x1 = cx1;
        if (y1 > cy1) y1 = cy1;
        if (x0 >= x1 || y0 >= y1) continue;
        uint32_t packed, a, ia, sra, sga, sba;
        xp_prep_color(argb[b], &packed, &a, &ia, &sra, &sga, &sba);
        if (a == 0u) continue;
        int32_t span = x1 - x0;
        for (int32_t py = y0; py < y1; py++) {
            uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)x0) * 4u;
            xp_fill_span(row, span, packed, a, ia, sra, sga, sba);
        }
        painted++;
    }
    return painted;
}

XENO_KERNEL_API int xl_paint_boxes(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    const float *x,
    const float *y,
    const float *w,
    const float *h,
    const uint32_t *argb,
    size_t n_boxes
) {
    return xp_paint_boxes_impl(
        fb, fb_w, fb_h, x, y, w, h, argb, n_boxes,
        0, 0, (int32_t)fb_w, (int32_t)fb_h
    );
}

XENO_KERNEL_API int xl_paint_boxes_clipped(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    const float *x,
    const float *y,
    const float *w,
    const float *h,
    const uint32_t *rgba,
    size_t n_boxes,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
) {
    int32_t cx0, cy0, cx1, cy1;
    if (!xp_valid_fb(fb, fb_w, fb_h)) return 0;
    if (!xp_clamp_clip_rect(clip_x, clip_y, clip_w, clip_h, fb_w, fb_h, &cx0, &cy0, &cx1, &cy1)) {
        return 0;
    }
    return xp_paint_boxes_impl(fb, fb_w, fb_h, x, y, w, h, rgba, n_boxes, cx0, cy0, cx1, cy1);
}

static size_t xp_paint_text_impl(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    const uint8_t *text,
    size_t len,
    uint32_t argb,
    uint32_t scale,
    int32_t cx0, int32_t cy0, int32_t cx1, int32_t cy1
) {
    if (!xp_valid_fb(fb, fb_w, fb_h) || !text || len == 0u) return 0u;
    if (!xp_is_finite_f(x) || !xp_is_finite_f(y)) return 0u;
    if (cx0 >= cx1 || cy0 >= cy1) return 0u;

    uint32_t packed, a, ia, sra, sga, sba;
    xp_prep_color(argb, &packed, &a, &ia, &sra, &sga, &sba);
    if (a == 0u) return 0u;

    if (scale == 0u) scale = 1u;
    if (scale > 8u) scale = 8u;

    int32_t isc = (int32_t)scale;
    int32_t adv = 8 * isc;
    int32_t line_adv = 10 * isc;
    double start_x = (double)x;
    double cx = start_x;
    double cy = (double)y;
    double dcx0 = (double)cx0;
    double dcy0 = (double)cy0;
    double dcx1 = (double)cx1;
    double dcy1 = (double)cy1;

    size_t glyphs_drawn = 0u;

    for (size_t i = 0u; i < len; i++) {
        uint8_t ch = text[i];
        if (ch == '\r') continue;
        if (ch == '\n') {
            cx = start_x;
            cy += (double)line_adv;
            if (cy >= dcy1) break;
            continue;
        }
        if (ch == '\t') {
            cx += (double)(adv * 2);
            continue;
        }
        if (ch < 32u || ch > 126u) {
            cx += (double)adv;
            continue;
        }
        if (ch == 32u) {
            cx += (double)adv;
            continue;
        }

        double gx = cx;
        double gy = cy;
        cx += (double)adv;

        /* Quick reject outside clip bounds */
        if (gx + (double)adv <= dcx0 || gx >= dcx1 || gy + (double)adv <= dcy0 || gy >= dcy1) {
            continue;
        }

        int32_t base_x = (int32_t)(gx >= 0.0 ? gx : gx - 0.999999);
        int32_t base_y = (int32_t)(gy >= 0.0 ? gy : gy - 0.999999);
        const uint8_t *glyph = xl_font8x8[ch - 32u];
        int drew_any = 0;

        for (int32_t gr = 0; gr < 8; gr++) {
            uint8_t bits = glyph[gr];
            if (bits == 0u) continue;
            int32_t py0 = base_y + gr * isc;
            int32_t py1 = py0 + isc;
            if (py1 <= cy0 || py0 >= cy1) continue;
            if (py0 < cy0) py0 = cy0;
            if (py1 > cy1) py1 = cy1;

            /* Coalesce consecutive set bits in this glyph row into horizontal spans */
            int32_t gc = 0;
            while (gc < 8) {
                while (gc < 8 && !((bits >> (7 - gc)) & 1u)) gc++;
                if (gc >= 8) break;
                int32_t run_start = gc;
                while (gc < 8 && ((bits >> (7 - gc)) & 1u)) gc++;
                int32_t px0 = base_x + run_start * isc;
                int32_t px1 = base_x + gc * isc;
                if (px1 <= cx0 || px0 >= cx1) continue;
                if (px0 < cx0) px0 = cx0;
                if (px1 > cx1) px1 = cx1;
                int32_t span = px1 - px0;
                if (span <= 0) continue;
                for (int32_t py = py0; py < py1; py++) {
                    uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)px0) * 4u;
                    xp_fill_span(row, span, packed, a, ia, sra, sga, sba);
                }
                drew_any = 1;
            }
        }
        if (drew_any) glyphs_drawn++;
    }
    return glyphs_drawn;
}

XENO_KERNEL_API size_t xl_paint_text(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    const uint8_t *text,
    size_t len,
    uint32_t rgba,
    uint32_t scale
) {
    return xp_paint_text_impl(
        fb, fb_w, fb_h, x, y, text, len, rgba, scale,
        0, 0, (int32_t)fb_w, (int32_t)fb_h
    );
}

XENO_KERNEL_API size_t xl_paint_text_clipped(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    const uint8_t *text,
    size_t len,
    uint32_t rgba,
    uint32_t scale,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
) {
    int32_t cx0, cy0, cx1, cy1;
    if (!xp_valid_fb(fb, fb_w, fb_h)) return 0u;
    if (!xp_clamp_clip_rect(clip_x, clip_y, clip_w, clip_h, fb_w, fb_h, &cx0, &cy0, &cx1, &cy1)) {
        return 0u;
    }
    return xp_paint_text_impl(fb, fb_w, fb_h, x, y, text, len, rgba, scale, cx0, cy0, cx1, cy1);
}

XENO_KERNEL_API int xl_paint_border(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    float w,
    float h,
    float border_w,
    uint32_t argb
) {
    if (!xp_valid_fb(fb, fb_w, fb_h)) return 0;
    if (!xp_is_finite_f(x) || !xp_is_finite_f(y) || !xp_is_finite_f(w) ||
        !xp_is_finite_f(h) || !xp_is_finite_f(border_w)) return 0;
    if (w <= 0.0f || h <= 0.0f || border_w <= 0.0f) return 0;

    uint32_t packed, a, ia, sra, sga, sba;
    xp_prep_color(argb, &packed, &a, &ia, &sra, &sga, &sba);
    if (a == 0u) return 0;

    double dx = (double)x;
    double dy = (double)y;
    double dw = (double)w;
    double dh = (double)h;
    double bw = (double)border_w;

    /* Non-overlapping 4-edge decomposition so translucent borders never double-blend */
    double top_h = (bw < dh) ? bw : dh;
    double rem_h = dh - top_h;
    double bot_h = (bw < rem_h) ? bw : rem_h;
    double mid_h = rem_h - bot_h;
    double left_w = (bw < dw) ? bw : dw;
    double right_w = (bw < (dw - left_w)) ? bw : (dw - left_w);

    int drawn = 0;
    drawn |= xp_paint_rect_d(fb, fb_w, fb_h, dx, dy, dw, top_h, packed, a, ia, sra, sga, sba);
    if (bot_h > 0.0) {
        drawn |= xp_paint_rect_d(fb, fb_w, fb_h, dx, dy + dh - bot_h, dw, bot_h, packed, a, ia, sra, sga, sba);
    }
    if (mid_h > 0.0) {
        drawn |= xp_paint_rect_d(fb, fb_w, fb_h, dx, dy + top_h, left_w, mid_h, packed, a, ia, sra, sga, sba);
        if (right_w > 0.0) {
            drawn |= xp_paint_rect_d(fb, fb_w, fb_h, dx + dw - right_w, dy + top_h, right_w, mid_h, packed, a, ia, sra, sga, sba);
        }
    }
    return drawn ? 1 : 0;
}

XENO_KERNEL_API int xl_paint_rounded_rect(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    float w,
    float h,
    float radius,
    uint32_t argb
) {
    if (!xp_valid_fb(fb, fb_w, fb_h)) return 0;
    if (!xp_is_finite_f(x) || !xp_is_finite_f(y) || !xp_is_finite_f(w) || !xp_is_finite_f(h)) return 0;
    if (w <= 0.0f || h <= 0.0f) return 0;

    uint32_t packed, a, ia, sra, sga, sba;
    xp_prep_color(argb, &packed, &a, &ia, &sra, &sga, &sba);
    if (a == 0u) return 0;

    double dx0 = (double)x;
    double dy0 = (double)y;
    double dw = (double)w;
    double dh = (double)h;
    double dx1 = dx0 + dw;
    double dy1 = dy0 + dh;

    double r = (xp_is_finite_f(radius) && radius > 0.0f) ? (double)radius : 0.0;
    if (r > dw * 0.5) r = dw * 0.5;
    if (r > dh * 0.5) r = dh * 0.5;

    if (r < 0.5) {
        return xp_paint_rect_d(fb, fb_w, fb_h, dx0, dy0, dw, dh, packed, a, ia, sra, sga, sba);
    }

    int32_t x0, y0, x1, y1;
    if (!xp_clamp_box_d(dx0, dy0, dw, dh, fb_w, fb_h, &x0, &y0, &x1, &y1)) return 0;

    double r2 = r * r;
    double left_cx = dx0 + r;
    double right_cx = dx1 - r;
    double top_cy = dy0 + r;
    double bot_cy = dy1 - r;
    int drawn = 0;

    for (int32_t py = y0; py < y1; py++) {
        double cy = (double)py + 0.5;
        double dy_c = 0.0;
        if (cy < top_cy) {
            dy_c = top_cy - cy;
        } else if (cy > bot_cy) {
            dy_c = cy - bot_cy;
        }

        int32_t sx0 = x0;
        int32_t sx1 = x1;

        if (dy_c > 0.0) {
            double dy2 = dy_c * dy_c;
            if (dy2 > r2) continue;

            /* Left edge: binary search first pixel center inside circle (zero sqrt) */
            if (((double)sx0 + 0.5) < left_cx) {
                double dx_l = left_cx - ((double)sx0 + 0.5);
                if (dx_l * dx_l + dy2 > r2) {
                    int32_t lo = sx0;
                    int32_t hi = (int32_t)left_cx + 1;
                    if (hi > sx1) hi = sx1;
                    while (lo < hi) {
                        int32_t mid = lo + (hi - lo) / 2;
                        double d = left_cx - ((double)mid + 0.5);
                        if (d <= 0.0 || d * d + dy2 <= r2) {
                            hi = mid;
                        } else {
                            lo = mid + 1;
                        }
                    }
                    sx0 = lo;
                }
            }

            /* Right edge: binary search last pixel center inside circle (zero sqrt) */
            if (((double)(sx1 - 1) + 0.5) > right_cx && sx1 > sx0) {
                double dx_r = ((double)(sx1 - 1) + 0.5) - right_cx;
                if (dx_r * dx_r + dy2 > r2) {
                    int32_t lo = (int32_t)right_cx;
                    int32_t hi = sx1;
                    if (lo < sx0) lo = sx0;
                    while (lo < hi) {
                        int32_t mid = lo + (hi - lo) / 2;
                        double d = ((double)mid + 0.5) - right_cx;
                        if (d <= 0.0 || d * d + dy2 <= r2) {
                            lo = mid + 1;
                        } else {
                            hi = mid;
                        }
                    }
                    sx1 = lo;
                }
            }
        }

        if (sx1 > sx0) {
            uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)sx0) * 4u;
            xp_fill_span(row, sx1 - sx0, packed, a, ia, sra, sga, sba);
            drawn = 1;
        }
    }

    return drawn;
}

/* Scroll-blit framebuffer vertically by dy rows (positive shifts pixels down,
 * negative shifts pixels up; exposed rows cleared to 0). Clamped to [-fb_h, fb_h].
 * Returns number of rows shifted (0 on invalid fb or dy == 0). */
XENO_KERNEL_API int xl_paint_scroll_blit(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    int32_t dy
) {
    if (!xp_valid_fb(fb, fb_w, fb_h) || dy == 0) return 0;

    int64_t shift = (int64_t)dy;
    int64_t ih = (int64_t)fb_h;
    size_t stride = (size_t)fb_w * 4u;
    size_t total = stride * (size_t)fb_h;

    if (shift >= ih || shift <= -ih) {
        memset(fb, 0, total);
        return (int)fb_h;
    }

    if (shift > 0) {
        size_t rows = (size_t)shift;
        size_t keep = (size_t)fb_h - rows;
        memmove(fb + rows * stride, fb, keep * stride);
        memset(fb, 0, rows * stride);
        return (int)rows;
    } else {
        size_t rows = (size_t)(-shift);
        size_t keep = (size_t)fb_h - rows;
        memmove(fb, fb + rows * stride, keep * stride);
        memset(fb + keep * stride, 0, rows * stride);
        return (int)rows;
    }
}

/* Vertical linear gradient fill with exact xp_div255 alpha blending, clipped. */
XENO_KERNEL_API int xl_paint_gradient_v(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    float w,
    float h,
    uint32_t top_rgba,
    uint32_t bot_rgba
) {
    if (!xp_valid_fb(fb, fb_w, fb_h)) return 0;
    int32_t x0, y0, x1, y1;
    if (!xp_clamp_box(x, y, w, h, fb_w, fb_h, &x0, &y0, &x1, &y1)) return 0;

    uint32_t a0 = (top_rgba >> 24) & 0xFFu;
    uint32_t r0 = (top_rgba >> 16) & 0xFFu;
    uint32_t g0 = (top_rgba >> 8) & 0xFFu;
    uint32_t b0 = top_rgba & 0xFFu;

    uint32_t a1 = (bot_rgba >> 24) & 0xFFu;
    uint32_t r1 = (bot_rgba >> 16) & 0xFFu;
    uint32_t g1 = (bot_rgba >> 8) & 0xFFu;
    uint32_t b1 = bot_rgba & 0xFFu;

    if (a0 == 0u && a1 == 0u) return 0;

    double dy0 = (double)y;
    double denom = (double)h - 1.0;
    int32_t span = x1 - x0;
    int drawn = 0;

    for (int32_t py = y0; py < y1; py++) {
        double t = (denom > 0.0) ? (((double)py - dy0) / denom) : 0.0;
        if (t < 0.0) t = 0.0;
        if (t > 1.0) t = 1.0;
        uint32_t u = (uint32_t)(t * 255.0 + 0.5);
        if (u > 255u) u = 255u;
        uint32_t iu = 255u - u;

        uint32_t ca = xp_div255(a0 * iu + a1 * u);
        if (ca == 0u) continue;
        uint32_t sr = xp_div255(r0 * iu + r1 * u);
        uint32_t sg = xp_div255(g0 * iu + g1 * u);
        uint32_t sb = xp_div255(b0 * iu + b1 * u);
        uint32_t rgba = (ca << 24) | (sr << 16) | (sg << 8) | sb;

        uint32_t packed, a, ia, sra, sga, sba;
        xp_prep_color(rgba, &packed, &a, &ia, &sra, &sga, &sba);
        uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)x0) * 4u;
        xp_fill_span(row, span, packed, a, ia, sra, sga, sba);
        drawn = 1;
    }
    return drawn;
}

static uint32_t xp_glyph_bit(const uint8_t glyph[8], int32_t gx, int32_t gy) {
    if (gx < 0 || gx >= 8 || gy < 0 || gy >= 8) return 0u;
    return (uint32_t)((glyph[gy] >> (7 - gx)) & 1u);
}

static double xp_glyph_bilinear(const uint8_t glyph[8], double u, double v) {
    double fx_pos = u - 0.5;
    double fy_pos = v - 0.5;
    /* Branchless exact floor for bounded glyph coords in (-1.0, 8.0) without libm call */
    int32_t ix = (int32_t)(fx_pos + 16.0) - 16;
    int32_t iy = (int32_t)(fy_pos + 16.0) - 16;
    double fx = fx_pos - (double)ix;
    double fy = fy_pos - (double)iy;
    double s00 = (double)xp_glyph_bit(glyph, ix, iy);
    double s10 = (double)xp_glyph_bit(glyph, ix + 1, iy);
    double s01 = (double)xp_glyph_bit(glyph, ix, iy + 1);
    double s11 = (double)xp_glyph_bit(glyph, ix + 1, iy + 1);
    double top = s00 + (s10 - s00) * fx;
    double bot = s01 + (s11 - s01) * fx;
    return top + (bot - top) * fy;
}

/* Anti-aliased 8x8 glyph text renderer with 2x2 supersampled bilinear coverage,
 * Porter-Duff source-over alpha blending, and strict scissor clipping (#102). */
XENO_KERNEL_API size_t xl_paint_text_aa(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    const uint8_t *text,
    size_t len,
    uint32_t argb,
    uint32_t scale,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
) {
    if (!xp_valid_fb(fb, fb_w, fb_h) || !text || len == 0u) return 0u;
    if (!xp_is_finite_f(x) || !xp_is_finite_f(y)) return 0u;

    int32_t cx0, cy0, cx1, cy1;
    if (!xp_clamp_clip_rect(clip_x, clip_y, clip_w, clip_h, fb_w, fb_h, &cx0, &cy0, &cx1, &cy1)) {
        return 0u;
    }

    uint32_t base_a = (argb >> 24) & 0xFFu;
    if (base_a == 0u) return 0;
    uint32_t sr = (argb >> 16) & 0xFFu;
    uint32_t sg = (argb >> 8) & 0xFFu;
    uint32_t sb = argb & 0xFFu;

    if (scale == 0u) scale = 1u;
    if (scale > 8u) scale = 8u;

    double dsc = (double)scale;
    double inv_sc = 1.0 / dsc;
    double adv = 8.0 * dsc;
    double line_adv = 10.0 * dsc;
    double start_x = (double)x;
    double cx = start_x;
    double cy = (double)y;
    double dcx0 = (double)cx0;
    double dcy0 = (double)cy0;
    double dcx1 = (double)cx1;
    double dcy1 = (double)cy1;

    static const double k_sub[4][2] = {
        { 0.25, 0.25 }, { 0.75, 0.25 }, { 0.25, 0.75 }, { 0.75, 0.75 }
    };

    size_t glyphs_drawn = 0u;
    for (size_t i = 0u; i < len; i++) {
        uint8_t ch = text[i];
        if (ch == '\r') continue;
        if (ch == '\n') {
            cx = start_x;
            cy += line_adv;
            if (cy >= dcy1 + 1.0) break;
            continue;
        }
        if (ch == '\t') {
            cx += adv * 2.0;
            continue;
        }
        if (ch <= 32u || ch > 126u) {
            cx += adv;
            continue;
        }

        double gx = cx;
        double gy = cy;
        cx += adv;

        /* Include 1px AA bleed halo in quick-reject bounds */
        if (gx + adv + 1.0 <= dcx0 || gx - 1.0 >= dcx1 || gy + adv + 1.0 <= dcy0 || gy - 1.0 >= dcy1) {
            continue;
        }

        int32_t px0 = (int32_t)xp_floor_d(gx - 0.5);
        int32_t py0 = (int32_t)xp_floor_d(gy - 0.5);
        int32_t px1 = (int32_t)xp_ceil_d(gx + adv + 0.5);
        int32_t py1 = (int32_t)xp_ceil_d(gy + adv + 0.5);
        if (px0 < cx0) px0 = cx0;
        if (py0 < cy0) py0 = cy0;
        if (px1 > cx1) px1 = cx1;
        if (py1 > cy1) py1 = cy1;
        if (px0 >= px1 || py0 >= py1) continue;

        const uint8_t *glyph = xl_font8x8[ch - 32u];
        int drew_any = 0;

        for (int32_t py = py0; py < py1; py++) {
            uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)px0) * 4u;
            double pdy = (double)py;
            for (int32_t px = px0; px < px1; px++) {
                double pdx = (double)px;
                double sum = 0.0;
                for (int s = 0; s < 4; s++) {
                    double u = (pdx + k_sub[s][0] - gx) * inv_sc;
                    double v = (pdy + k_sub[s][1] - gy) * inv_sc;
                    if (u > -0.5 && u < 8.5 && v > -0.5 && v < 8.5) {
                        sum += xp_glyph_bilinear(glyph, u, v);
                    }
                }
                double bcov = sum * 0.25;
                /* Slight stem-preserving blend with center texel keeps thin strokes legible */
                double cu = (pdx + 0.5 - gx) * inv_sc;
                double cv = (pdy + 0.5 - gy) * inv_sc;
                double center = 0.0;
                if (cu >= 0.0 && cu < 8.0 && cv >= 0.0 && cv < 8.0) {
                    center = (double)xp_glyph_bit(glyph, (int32_t)cu, (int32_t)cv);
                }
                double cov_f = bcov * 0.75 + center * 0.25;
                uint32_t cov = (uint32_t)(cov_f * 255.0 + 0.5);
                if (cov > 255u) cov = 255u;
                uint32_t ea = xp_div255(base_a * cov);
                if (ea > 0u) {
                    uint32_t ia = 255u - ea;
                    row[0] = xp_div255(sr * ea + (uint32_t)row[0] * ia);
                    row[1] = xp_div255(sg * ea + (uint32_t)row[1] * ia);
                    row[2] = xp_div255(sb * ea + (uint32_t)row[2] * ia);
                    row[3] = (uint8_t)(ea + xp_div255((uint32_t)row[3] * ia));
                    drew_any = 1;
                }
                row += 4;
            }
        }
        if (drew_any) glyphs_drawn++;
    }
    return glyphs_drawn;
}

/* Soft rounded-rectangle box shadow with offset, spread, smoothstep blur falloff,
 * solid-interior fast path, and strict scissor clipping (#111). */
XENO_KERNEL_API int xl_paint_box_shadow(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    float w,
    float h,
    float radius,
    float offset_x,
    float offset_y,
    float blur,
    float spread,
    uint32_t argb,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
) {
    if (!xp_valid_fb(fb, fb_w, fb_h)) return 0;
    if (!xp_is_finite_f(x) || !xp_is_finite_f(y) || !xp_is_finite_f(w) || !xp_is_finite_f(h) ||
        !xp_is_finite_f(offset_x) || !xp_is_finite_f(offset_y) ||
        !xp_is_finite_f(blur) || !xp_is_finite_f(spread)) {
        return 0;
    }
    if (w <= 0.0f || h <= 0.0f) return 0;

    int32_t cx0, cy0, cx1, cy1;
    if (!xp_clamp_clip_rect(clip_x, clip_y, clip_w, clip_h, fb_w, fb_h, &cx0, &cy0, &cx1, &cy1)) {
        return 0;
    }

    uint32_t base_a = (argb >> 24) & 0xFFu;
    if (base_a == 0u) return 0;
    uint32_t sr = (argb >> 16) & 0xFFu;
    uint32_t sg = (argb >> 8) & 0xFFu;
    uint32_t sb = argb & 0xFFu;

    double bl = (double)blur;
    if (bl < 0.0) bl = 0.0;
    if (bl > 128.0) bl = 128.0;

    double sp = (double)spread;
    if (sp < -512.0) sp = -512.0;
    if (sp > 512.0) sp = 512.0;

    double sx = (double)x + (double)offset_x - sp;
    double sy = (double)y + (double)offset_y - sp;
    double sw = (double)w + 2.0 * sp;
    double sh = (double)h + 2.0 * sp;
    if (!(sw > 0.0) || !(sh > 0.0)) return 0;

    double r = (xp_is_finite_f(radius) && radius > 0.0f) ? (double)radius : 0.0;
    if (r > 0.0 && sp > 0.0) r += sp;
    double half_w = sw * 0.5;
    double half_h = sh * 0.5;
    if (r > half_w) r = half_w;
    if (r > half_h) r = half_h;

    int32_t bx0, by0, bx1, by1;
    double ox0 = xp_floor_d(sx - bl);
    double oy0 = xp_floor_d(sy - bl);
    double ox1 = xp_ceil_d(sx + sw + bl);
    double oy1 = xp_ceil_d(sy + sh + bl);
    if (!xp_is_finite_d(ox0) || !xp_is_finite_d(oy0) || !xp_is_finite_d(ox1) || !xp_is_finite_d(oy1)) return 0;
    if (ox0 < (double)cx0) ox0 = (double)cx0;
    if (oy0 < (double)cy0) oy0 = (double)cy0;
    if (ox1 > (double)cx1) ox1 = (double)cx1;
    if (oy1 > (double)cy1) oy1 = (double)cy1;
    bx0 = (int32_t)ox0;
    by0 = (int32_t)oy0;
    bx1 = (int32_t)ox1;
    by1 = (int32_t)oy1;
    if (bx0 >= bx1 || by0 >= by1) return 0;

    double mid_x = sx + half_w;
    double mid_y = sy + half_h;
    double inner_hw = half_w - r;
    double inner_hh = half_h - r;
    int soft = (bl >= 0.5) ? 1 : 0;
    double inv_2bl = soft ? (1.0 / (2.0 * bl)) : 0.0;

    uint32_t packed, pa, pia, sra, sga, sba;
    xp_prep_color(argb, &packed, &pa, &pia, &sra, &sga, &sba);
    int drawn = 0;

    /* Fast-span horizontal bounds guarantee sd <= -blur whenever ay <= inner_hh && ay <= half_h - blur */
    double core_hw = half_w - bl;
    double core_hh = half_h - bl;
    double core_ay_max = (inner_hh < core_hh) ? inner_hh : core_hh;

    for (int32_t py = by0; py < by1; py++) {
        double pcy = (double)py + 0.5;
        double ay = xp_fabs_d(pcy - mid_y);
        double qy = ay - inner_hh;
        double oy = (qy > 0.0) ? qy : 0.0;
        double oy2 = oy * oy;
        uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)bx0) * 4u;
        int32_t fx0 = bx1;
        int32_t fx1 = bx0;
        if (ay <= core_ay_max && core_hw > 0.0) {
            fx0 = (int32_t)xp_ceil_d((mid_x - core_hw) - 0.5);
            fx1 = (int32_t)xp_floor_d((mid_x + core_hw) - 0.5) + 1;
            if (fx0 < bx0) fx0 = bx0;
            if (fx1 > bx1) fx1 = bx1;
        }

        int32_t px = bx0;
        while (px < bx1) {
            if (px == fx0 && fx1 > fx0) {
                xp_fill_span(row, fx1 - fx0, packed, pa, pia, sra, sga, sba);
                row += (size_t)(fx1 - fx0) * 4u;
                px = fx1;
                drawn = 1;
                continue;
            }

            double pcx = (double)px + 0.5;
            double qx = xp_fabs_d(pcx - mid_x) - inner_hw;
            double ox = (qx > 0.0) ? qx : 0.0;
            double inside = (qx > qy) ? qx : qy;
            if (inside > 0.0) inside = 0.0;
            double sd = xp_sqrt_d(ox * ox + oy2) + inside - r;

            uint32_t cov;
            if (!soft) {
                cov = (sd <= 0.0) ? 255u : 0u;
            } else if (sd <= -bl) {
                cov = 255u;
            } else if (sd >= bl) {
                cov = 0u;
            } else {
                double t = (sd + bl) * inv_2bl;
                double fall = 1.0 - t * t * (3.0 - 2.0 * t);
                cov = (uint32_t)(fall * 255.0 + 0.5);
                if (cov > 255u) cov = 255u;
            }

            uint32_t ea = xp_div255(base_a * cov);
            if (ea > 0u) {
                if (ea == 255u) {
                    memcpy(row, &packed, 4u);
                } else {
                    uint32_t ia = 255u - ea;
                    row[0] = xp_div255(sr * ea + (uint32_t)row[0] * ia);
                    row[1] = xp_div255(sg * ea + (uint32_t)row[1] * ia);
                    row[2] = xp_div255(sb * ea + (uint32_t)row[2] * ia);
                    row[3] = (uint8_t)(ea + xp_div255((uint32_t)row[3] * ia));
                }
                drawn = 1;
            }
            row += 4;
            px++;
        }
    }
    return drawn;
}
