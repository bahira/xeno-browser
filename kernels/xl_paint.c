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
#include <stdlib.h>
#include <string.h>

#if defined(__AVX2__) && !defined(__FTLC__)
#include <immintrin.h>
#elif (defined(__ARM_NEON) || defined(__ARM_NEON__)) && !defined(__FTLC__)
#include <arm_neon.h>
#endif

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
#if defined(__AVX2__) && !defined(__FTLC__)
        __m256i vpack = _mm256_set1_epi32((int)packed);
        for (; px + 8 <= span; px += 8) {
            _mm256_storeu_si256((__m256i *)(void *)row, vpack);
            row += 32;
        }
#elif (defined(__ARM_NEON) || defined(__ARM_NEON__)) && !defined(__FTLC__)
        uint32x4_t vpack = vdupq_n_u32(packed);
        for (; px + 4 <= span; px += 4) {
            vst1q_u32((uint32_t *)(void *)row, vpack);
            row += 16;
        }
#endif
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
#if defined(__AVX2__) && !defined(__FTLC__)
        const __m256i vsrc = _mm256_setr_epi16(
            (short)sra, (short)sga, (short)sba, (short)(a * 255u),
            (short)sra, (short)sga, (short)sba, (short)(a * 255u),
            (short)sra, (short)sga, (short)sba, (short)(a * 255u),
            (short)sra, (short)sga, (short)sba, (short)(a * 255u)
        );
        const __m256i via = _mm256_set1_epi16((short)ia);
        const __m256i v128 = _mm256_set1_epi16(128);
        for (; px + 4 <= span; px += 4) {
            __m128i dst8 = _mm_loadu_si128((const __m128i *)(const void *)row);
            __m256i dst16 = _mm256_cvtepu8_epi16(dst8);
            __m256i acc = _mm256_add_epi16(vsrc, _mm256_mullo_epi16(dst16, via));
            __m256i t = _mm256_add_epi16(acc, v128);
            __m256i res16 = _mm256_srli_epi16(_mm256_add_epi16(t, _mm256_srli_epi16(t, 8)), 8);
            /* Match exact alpha: a + div255(dst_a * ia) == div255(a*255 + dst_a*ia) */
            __m128i lo = _mm256_castsi256_si128(res16);
            __m128i hi = _mm256_extracti128_si256(res16, 1);
            __m128i out8 = _mm_packus_epi16(lo, hi);
            _mm_storeu_si128((__m128i *)(void *)row, out8);
            row += 16;
        }
#endif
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

static double xp_glyph_cov(
    const uint8_t glyph[8],
    double pdx, double pdy,
    double gx, double gy,
    double inv_sc
) {
    static const double k_sub[4][2] = {
        { 0.25, 0.25 }, { 0.75, 0.25 }, { 0.25, 0.75 }, { 0.75, 0.75 }
    };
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
    return bcov * 0.75 + center * 0.25;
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
                double cov_f = xp_glyph_cov(glyph, (double)px, pdy, gx, gy, inv_sc);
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

/* =========================================================================
 * v11.0 #343 — Rasterized glyph LRU cache (zero redundant AA supersampling)
 * ========================================================================= */
XENO_KERNEL_API void xl_glyph_cache_init(xl_glyph_cache_t *cache) {
    if (!cache) return;
    memset(cache, 0, sizeof(*cache));
}

static xl_glyph_cache_entry_t *xp_glyph_cache_get(
    xl_glyph_cache_t *cache, uint8_t ch, uint8_t scale, uint8_t qx, uint8_t qy
) {
    size_t victim = 0u;
    uint32_t oldest = UINT32_MAX;
    for (size_t i = 0u; i < XL_GLYPH_CACHE_SLOTS; i++) {
        xl_glyph_cache_entry_t *e = &cache->slots[i];
        if (e->valid && e->ch == ch && e->scale == scale && e->qx == qx && e->qy == qy) {
            cache->hits++;
            if (cache->clock >= 0xFFFF0000u) {
                for (size_t k = 0u; k < XL_GLYPH_CACHE_SLOTS; k++) cache->slots[k].last_used >>= 1;
                cache->clock >>= 1;
            }
            e->last_used = ++cache->clock;
            return e;
        }
        if (!e->valid) {
            victim = i;
            oldest = 0u;
        } else if (oldest != 0u && e->last_used < oldest) {
            oldest = e->last_used;
            victim = i;
        }
    }

    cache->misses++;
    if (cache->clock >= 0xFFFF0000u) {
        for (size_t k = 0u; k < XL_GLYPH_CACHE_SLOTS; k++) cache->slots[k].last_used >>= 1;
        cache->clock >>= 1;
    }
    xl_glyph_cache_entry_t *dst = &cache->slots[victim];
    uint32_t dim = 8u * (uint32_t)scale + 2u;
    dst->valid = 1u;
    dst->ch = ch;
    dst->scale = scale;
    dst->qx = qx;
    dst->qy = qy;
    dst->w = (uint8_t)dim;
    dst->h = (uint8_t)dim;
    dst->last_used = ++cache->clock;

    const uint8_t *glyph = xl_font8x8[ch - 32u];
    double inv_sc = 1.0 / (double)scale;
    double gx = 1.0 + (double)qx * 0.25;
    double gy = 1.0 + (double)qy * 0.25;
    for (uint32_t ly = 0u; ly < dim; ly++) {
        double pdy = (double)ly;
        uint8_t *crow = dst->cov + (size_t)ly * (size_t)dim;
        for (uint32_t lx = 0u; lx < dim; lx++) {
            double cf = xp_glyph_cov(glyph, (double)lx, pdy, gx, gy, inv_sc);
            uint32_t cv = (uint32_t)(cf * 255.0 + 0.5);
            crow[lx] = (cv > 255u) ? 255u : (uint8_t)cv;
        }
    }
    return dst;
}

XENO_KERNEL_API size_t xl_glyph_cache_draw_text(
    xl_glyph_cache_t *cache,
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
    if (scale == 0u) scale = 1u;
    if (!cache || scale > XL_GLYPH_CACHE_MAX_SCALE) {
        return xl_paint_text_aa(fb, fb_w, fb_h, x, y, text, len, argb, scale, clip_x, clip_y, clip_w, clip_h);
    }
    if (!xp_valid_fb(fb, fb_w, fb_h) || !text || len == 0u) return 0u;
    if (!xp_is_finite_f(x) || !xp_is_finite_f(y)) return 0u;

    int32_t cx0, cy0, cx1, cy1;
    if (!xp_clamp_clip_rect(clip_x, clip_y, clip_w, clip_h, fb_w, fb_h, &cx0, &cy0, &cx1, &cy1)) {
        return 0u;
    }

    uint32_t base_a = (argb >> 24) & 0xFFu;
    if (base_a == 0u) return 0u;
    uint32_t sr = (argb >> 16) & 0xFFu;
    uint32_t sg = (argb >> 8) & 0xFFu;
    uint32_t sb = argb & 0xFFu;

    double adv = 8.0 * (double)scale;
    double line_adv = 10.0 * (double)scale;
    double start_x = (double)x;
    double cx = start_x;
    double cy = (double)y;
    size_t glyphs_drawn = 0u;

    for (size_t i = 0u; i < len; i++) {
        uint8_t ch = text[i];
        if (ch == '\r') continue;
        if (ch == '\n') { cx = start_x; cy += line_adv; if (cy >= (double)cy1 + 1.0) break; continue; }
        if (ch == '\t') { cx += adv * 2.0; continue; }
        if (ch <= 32u || ch > 126u) { cx += adv; continue; }

        double gx = cx;
        double gy = cy;
        cx += adv;

        if (gx + adv + 1.0 <= (double)cx0 || gx - 1.0 >= (double)cx1 ||
            gy + adv + 1.0 <= (double)cy0 || gy - 1.0 >= (double)cy1) {
            continue;
        }
        int32_t bx = (int32_t)xp_floor_d(gx);
        int32_t by = (int32_t)xp_floor_d(gy);
        int32_t qx = (int32_t)((gx - (double)bx) * 4.0 + 0.5);
        int32_t qy = (int32_t)((gy - (double)by) * 4.0 + 0.5);
        if (qx >= 4) { qx = 0; bx++; }
        if (qy >= 4) { qy = 0; by++; }

        xl_glyph_cache_entry_t *ent = xp_glyph_cache_get(cache, ch, (uint8_t)scale, (uint8_t)qx, (uint8_t)qy);
        int32_t ox = bx - 1;
        int32_t oy = by - 1;
        int32_t dim = (int32_t)ent->w;
        int32_t lx0 = (ox < cx0) ? (cx0 - ox) : 0;
        int32_t ly0 = (oy < cy0) ? (cy0 - oy) : 0;
        int32_t lx1 = (ox + dim > cx1) ? (cx1 - ox) : dim;
        int32_t ly1 = (oy + dim > cy1) ? (cy1 - oy) : dim;
        if (lx0 >= lx1 || ly0 >= ly1) continue;

        int drew_any = 0;
        for (int32_t ly = ly0; ly < ly1; ly++) {
            const uint8_t *crow = ent->cov + (size_t)ly * (size_t)dim;
            uint8_t *row = fb + ((size_t)(oy + ly) * (size_t)fb_w + (size_t)(ox + lx0)) * 4u;
            for (int32_t lx = lx0; lx < lx1; lx++) {
                uint32_t cov = crow[lx];
                if (cov > 0u) {
                    uint32_t ea = xp_div255(base_a * cov);
                    if (ea > 0u) {
                        uint32_t ia = 255u - ea;
                        row[0] = xp_div255(sr * ea + (uint32_t)row[0] * ia);
                        row[1] = xp_div255(sg * ea + (uint32_t)row[1] * ia);
                        row[2] = xp_div255(sb * ea + (uint32_t)row[2] * ia);
                        row[3] = (uint8_t)(ea + xp_div255((uint32_t)row[3] * ia));
                        drew_any = 1;
                    }
                }
                row += 4;
            }
        }
        if (drew_any) glyphs_drawn++;
    }
    return glyphs_drawn;
}

/* =========================================================================
 * v11.0 #353 — Bayer 4x4 ordered dithering on vertical gradients
 * ========================================================================= */
XENO_KERNEL_API int xl_paint_gradient_v_dithered(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    float w,
    float h,
    uint32_t top_argb,
    uint32_t bot_argb
) {
    static const uint8_t k_bayer4x4[4][4] = {
        {  0u,  8u,  2u, 10u },
        { 12u,  4u, 14u,  6u },
        {  3u, 11u,  1u,  9u },
        { 15u,  7u, 13u,  5u }
    };
    if (!xp_valid_fb(fb, fb_w, fb_h)) return 0;
    int32_t x0, y0, x1, y1;
    if (!xp_clamp_box(x, y, w, h, fb_w, fb_h, &x0, &y0, &x1, &y1)) return 0;

    double a0 = (double)((top_argb >> 24) & 0xFFu);
    double r0 = (double)((top_argb >> 16) & 0xFFu);
    double g0 = (double)((top_argb >> 8) & 0xFFu);
    double b0 = (double)(top_argb & 0xFFu);
    double a1 = (double)((bot_argb >> 24) & 0xFFu);
    double r1 = (double)((bot_argb >> 16) & 0xFFu);
    double g1 = (double)((bot_argb >> 8) & 0xFFu);
    double b1 = (double)(bot_argb & 0xFFu);
    if (a0 == 0.0 && a1 == 0.0) return 0;

    double dy0 = (double)y;
    double denom = (double)h - 1.0;
    int drawn = 0;

    for (int32_t py = y0; py < y1; py++) {
        double t = (denom > 0.0) ? (((double)py - dy0) / denom) : 0.0;
        if (t < 0.0) t = 0.0;
        if (t > 1.0) t = 1.0;
        double it = 1.0 - t;
        uint32_t aq = (uint32_t)((a0 * it + a1 * t) * 16.0 + 0.5);
        uint32_t rq = (uint32_t)((r0 * it + r1 * t) * 16.0 + 0.5);
        uint32_t gq = (uint32_t)((g0 * it + g1 * t) * 16.0 + 0.5);
        uint32_t bq = (uint32_t)((b0 * it + b1 * t) * 16.0 + 0.5);
        const uint8_t *brow = k_bayer4x4[py & 3];
        uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)x0) * 4u;

        for (int32_t px = x0; px < x1; px++) {
            uint32_t th = brow[px & 3];
            uint32_t ca = (aq + th) >> 4; if (ca > 255u) ca = 255u;
            if (ca > 0u) {
                uint32_t sr = (rq + th) >> 4; if (sr > 255u) sr = 255u;
                uint32_t sg = (gq + th) >> 4; if (sg > 255u) sg = 255u;
                uint32_t sb = (bq + th) >> 4; if (sb > 255u) sb = 255u;
                if (ca == 255u) {
                    row[0] = (uint8_t)sr;
                    row[1] = (uint8_t)sg;
                    row[2] = (uint8_t)sb;
                    row[3] = 255u;
                } else {
                    uint32_t ia = 255u - ca;
                    row[0] = xp_div255(sr * ca + (uint32_t)row[0] * ia);
                    row[1] = xp_div255(sg * ca + (uint32_t)row[1] * ia);
                    row[2] = xp_div255(sb * ca + (uint32_t)row[2] * ia);
                    row[3] = (uint8_t)(ca + xp_div255((uint32_t)row[3] * ia));
                }
                drawn = 1;
            }
            row += 4;
        }
    }
    return drawn;
}

/* =========================================================================
 * v11.0 #354 — Zero-libm bilinear & Lanczos-2 RGBA8 image resamplers
 * ========================================================================= */
static int xp_buffers_overlap(const uint8_t *a, size_t na, const uint8_t *b, size_t nb) {
#ifdef UINTPTR_MAX
    uintptr_t pa = (uintptr_t)a;
    uintptr_t pb = (uintptr_t)b;
    if (pa == pb) return 1;
    if (pa < pb && pb - pa < na) return 1;
    if (pb < pa && pa - pb < nb) return 1;
#else
    if (a == b) return 1;
    (void)na;
    (void)nb;
#endif
    return 0;
}

static int xp_clamp_idx(int32_t v, int32_t hi) {
    if (v < 0) return 0;
    if (v > hi) return hi;
    return v;
}

XENO_KERNEL_API int xl_paint_resample_bilinear(
    const uint8_t *src, uint32_t src_w, uint32_t src_h,
    uint8_t *dst, uint32_t dst_w, uint32_t dst_h
) {
    if (!xp_valid_fb(src, src_w, src_h) || !xp_valid_fb(dst, dst_w, dst_h)) return 0;
    size_t ssz = (size_t)src_w * (size_t)src_h * 4u;
    size_t dsz = (size_t)dst_w * (size_t)dst_h * 4u;
    if (xp_buffers_overlap(src, ssz, dst, dsz)) return 0;

    double sx_step = (double)src_w / (double)dst_w;
    double sy_step = (double)src_h / (double)dst_h;
    int32_t max_x = (int32_t)src_w - 1;
    int32_t max_y = (int32_t)src_h - 1;

    for (uint32_t dy = 0u; dy < dst_h; dy++) {
        double sy = ((double)dy + 0.5) * sy_step - 0.5;
        int32_t iy0 = (int32_t)xp_floor_d(sy);
        double fy = sy - (double)iy0;
        double ify = 1.0 - fy;
        int32_t y0 = xp_clamp_idx(iy0, max_y);
        int32_t y1 = xp_clamp_idx(iy0 + 1, max_y);
        const uint8_t *r0 = src + (size_t)y0 * (size_t)src_w * 4u;
        const uint8_t *r1 = src + (size_t)y1 * (size_t)src_w * 4u;
        uint8_t *dr = dst + (size_t)dy * (size_t)dst_w * 4u;

        for (uint32_t dx = 0u; dx < dst_w; dx++) {
            double sx = ((double)dx + 0.5) * sx_step - 0.5;
            int32_t ix0 = (int32_t)xp_floor_d(sx);
            double fx = sx - (double)ix0;
            double ifx = 1.0 - fx;
            int32_t x0 = xp_clamp_idx(ix0, max_x);
            int32_t x1 = xp_clamp_idx(ix0 + 1, max_x);
            double w00 = ifx * ify, w10 = fx * ify, w01 = ifx * fy, w11 = fx * fy;
            const uint8_t *p00 = r0 + (size_t)x0 * 4u;
            const uint8_t *p10 = r0 + (size_t)x1 * 4u;
            const uint8_t *p01 = r1 + (size_t)x0 * 4u;
            const uint8_t *p11 = r1 + (size_t)x1 * 4u;
            for (int c = 0; c < 4; c++) {
                double v = w00 * p00[c] + w10 * p10[c] + w01 * p01[c] + w11 * p11[c];
                int32_t iv = (int32_t)(v + 0.5);
                if (iv < 0) iv = 0;
                else if (iv > 255) iv = 255;
                dr[dx * 4u + (uint32_t)c] = (uint8_t)iv;
            }
        }
    }
    return 1;
}

/* Pure-C99 sin(pi*t) for t in [0, 2] via symmetry + degree-13 Taylor on [0, pi/2] (zero libm) */
static double xp_sin_pi_d(double t) {
    double sign = 1.0;
    if (t > 1.0) { sign = -1.0; t -= 1.0; }
    if (t > 0.5) { t = 1.0 - t; }
    double u = 3.14159265358979323846 * t;
    double u2 = u * u;
    double p = 1.0 / 5040.0 - u2 * (1.0 / 362880.0 - u2 * (1.0 / 39916800.0 - u2 / 6227020800.0));
    double s = u * (1.0 - u2 * (1.0 / 6.0 - u2 * (1.0 / 120.0 - u2 * p)));
    return sign * s;
}

static double xp_lanczos2_d(double x) {
    double ax = xp_fabs_d(x);
    if (ax >= 2.0) return 0.0;
    if (ax < 1e-7) return 1.0;
    const double pi = 3.14159265358979323846;
    double s1 = xp_sin_pi_d(ax) / (pi * ax);
    double ax2 = ax * 0.5;
    double s2 = xp_sin_pi_d(ax2) / (pi * ax2);
    return s1 * s2;
}

XENO_KERNEL_API int xl_paint_resample_lanczos2(
    const uint8_t *src, uint32_t src_w, uint32_t src_h,
    uint8_t *dst, uint32_t dst_w, uint32_t dst_h
) {
    if (!xp_valid_fb(src, src_w, src_h) || !xp_valid_fb(dst, dst_w, dst_h)) return 0;
    size_t ssz = (size_t)src_w * (size_t)src_h * 4u;
    size_t dsz = (size_t)dst_w * (size_t)dst_h * 4u;
    if (xp_buffers_overlap(src, ssz, dst, dsz)) return 0;

    int32_t *x_idx = (int32_t *)malloc((size_t)dst_w * 4u * sizeof(int32_t));
    double *x_wt = (double *)malloc((size_t)dst_w * 4u * sizeof(double));
    if (!x_idx || !x_wt) {
        free(x_idx);
        free(x_wt);
        return 0;
    }

    double sx_step = (double)src_w / (double)dst_w;
    double sy_step = (double)src_h / (double)dst_h;
    int32_t max_x = (int32_t)src_w - 1;
    int32_t max_y = (int32_t)src_h - 1;

    for (uint32_t dx = 0u; dx < dst_w; dx++) {
        double sx = ((double)dx + 0.5) * sx_step - 0.5;
        int32_t cx = (int32_t)xp_floor_d(sx);
        double wsum = 0.0;
        for (int k = 0; k < 4; k++) {
            int32_t ix = cx + k - 1;
            double wt = xp_lanczos2_d(sx - (double)ix);
            x_idx[(size_t)dx * 4u + (size_t)k] = xp_clamp_idx(ix, max_x);
            x_wt[(size_t)dx * 4u + (size_t)k] = wt;
            wsum += wt;
        }
        if (xp_fabs_d(wsum) > 1e-12) {
            double inv = 1.0 / wsum;
            for (int k = 0; k < 4; k++) x_wt[(size_t)dx * 4u + (size_t)k] *= inv;
        }
    }

    for (uint32_t dy = 0u; dy < dst_h; dy++) {
        double sy = ((double)dy + 0.5) * sy_step - 0.5;
        int32_t cy = (int32_t)xp_floor_d(sy);
        const uint8_t *srows[4];
        double yw[4];
        double ysum = 0.0;
        for (int j = 0; j < 4; j++) {
            int32_t iy = cy + j - 1;
            yw[j] = xp_lanczos2_d(sy - (double)iy);
            srows[j] = src + (size_t)xp_clamp_idx(iy, max_y) * (size_t)src_w * 4u;
            ysum += yw[j];
        }
        if (xp_fabs_d(ysum) > 1e-12) {
            double inv = 1.0 / ysum;
            for (int j = 0; j < 4; j++) yw[j] *= inv;
        }

        uint8_t *dr = dst + (size_t)dy * (size_t)dst_w * 4u;
        for (uint32_t dx = 0u; dx < dst_w; dx++) {
            const int32_t *xi = x_idx + (size_t)dx * 4u;
            const double *xw = x_wt + (size_t)dx * 4u;
            double acc[4] = {0.0, 0.0, 0.0, 0.0};
            for (int j = 0; j < 4; j++) {
                double wy = yw[j];
                if (wy == 0.0) continue;
                const uint8_t *sr = srows[j];
                double r_acc[4] = {0.0, 0.0, 0.0, 0.0};
                for (int k = 0; k < 4; k++) {
                    double wx = xw[k];
                    if (wx == 0.0) continue;
                    const uint8_t *p = sr + (size_t)xi[k] * 4u;
                    r_acc[0] += wx * (double)p[0];
                    r_acc[1] += wx * (double)p[1];
                    r_acc[2] += wx * (double)p[2];
                    r_acc[3] += wx * (double)p[3];
                }
                acc[0] += wy * r_acc[0];
                acc[1] += wy * r_acc[1];
                acc[2] += wy * r_acc[2];
                acc[3] += wy * r_acc[3];
            }
            for (int c = 0; c < 4; c++) {
                int32_t iv = (int32_t)(acc[c] >= 0.0 ? acc[c] + 0.5 : acc[c] - 0.5);
                if (iv < 0) iv = 0;
                else if (iv > 255) iv = 255;
                dr[dx * 4u + (uint32_t)c] = (uint8_t)iv;
            }
        }
    }

    free(x_idx);
    free(x_wt);
    return 1;
}

/* =========================================================================
 * v11.0 #109 — Minimal SVG path decoder & AA stroke/fill rasterizer
 * Supports M/m, L/l, H/h, V/v, Q/q, C/c, Z/z (zero libm, strict bounds).
 * ========================================================================= */
#define XP_SVG_MAX_PATH     65536u
#define XP_SVG_MAX_CMDS     2048u
#define XP_SVG_MAX_SEGS     4096u
#define XP_SVG_MAX_SUBPATHS 256u
#define XP_SVG_MAX_CROSS    256u

typedef struct {
    float x0, y0, x1, y1;
    uint8_t fill_only;
} xp_svg_seg;

typedef struct {
    double x;
    int dir;
} xp_svg_cross;

static int xp_svg_skip_ws_comma(const uint8_t *s, size_t n, size_t *pos) {
    while (*pos < n) {
        uint8_t c = s[*pos];
        if (c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == ',') (*pos)++;
        else break;
    }
    return (*pos < n) ? 1 : 0;
}

static int xp_svg_is_cmd(uint8_t c) {
    return c == 'M' || c == 'm' || c == 'L' || c == 'l' ||
           c == 'H' || c == 'h' || c == 'V' || c == 'v' ||
           c == 'Q' || c == 'q' || c == 'C' || c == 'c' ||
           c == 'Z' || c == 'z';
}

static int xp_svg_read_num(const uint8_t *s, size_t n, size_t *pos, double *out) {
    if (!xp_svg_skip_ws_comma(s, n, pos)) return 0;
    size_t i = *pos;
    int neg = 0;
    if (s[i] == '-') { neg = 1; i++; }
    else if (s[i] == '+') { i++; }
    double v = 0.0;
    int got = 0;
    while (i < n && s[i] >= '0' && s[i] <= '9') {
        if (v < 1e9) v = v * 10.0 + (double)(s[i] - '0');
        i++;
        got = 1;
    }
    if (i < n && s[i] == '.') {
        i++;
        double frac = 0.1;
        while (i < n && s[i] >= '0' && s[i] <= '9') {
            if (frac >= 1e-9) { v += (double)(s[i] - '0') * frac; frac *= 0.1; }
            i++;
            got = 1;
        }
    }
    if (!got) return 0;
    if (i < n && (s[i] == 'e' || s[i] == 'E')) {
        i++;
        int eneg = 0;
        if (i < n && s[i] == '-') { eneg = 1; i++; }
        else if (i < n && s[i] == '+') { i++; }
        int expv = 0, egot = 0;
        while (i < n && s[i] >= '0' && s[i] <= '9') {
            if (expv < 30) expv = expv * 10 + (int)(s[i] - '0');
            i++;
            egot = 1;
        }
        if (!egot) return 0;
        if (expv > 12) return 0;
        double mult = 1.0;
        for (int k = 0; k < expv; k++) mult *= 10.0;
        v = eneg ? (v / mult) : (v * mult);
    }
    if (neg) v = -v;
    if (!xp_is_finite_d(v) || xp_fabs_d(v) > 1e6) return 0;
    *pos = i;
    *out = v;
    return 1;
}

static int xp_svg_push_seg(
    xp_svg_seg *segs, size_t *n_segs,
    double x0, double y0, double x1, double y1, uint8_t fill_only
) {
    if (*n_segs >= XP_SVG_MAX_SEGS) return 0;
    if (x0 == x1 && y0 == y1) return 1;
    segs[*n_segs].x0 = (float)x0;
    segs[*n_segs].y0 = (float)y0;
    segs[*n_segs].x1 = (float)x1;
    segs[*n_segs].y1 = (float)y1;
    segs[*n_segs].fill_only = fill_only;
    (*n_segs)++;
    return 1;
}

static int xp_svg_flatten_quad(
    xp_svg_seg *segs, size_t *n_segs,
    double x0, double y0, double x1, double y1, double x2, double y2
) {
    double poly = xp_fabs_d(x1 - x0) + xp_fabs_d(y1 - y0) + xp_fabs_d(x2 - x1) + xp_fabs_d(y2 - y1);
    int steps = (int)(poly * 0.25) + 4;
    if (steps < 4) steps = 4;
    if (steps > 16) steps = 16;
    double px = x0, py = y0;
    for (int s = 1; s <= steps; s++) {
        double t = (double)s / (double)steps;
        double mt = 1.0 - t;
        double nx = mt * mt * x0 + 2.0 * mt * t * x1 + t * t * x2;
        double ny = mt * mt * y0 + 2.0 * mt * t * y1 + t * t * y2;
        if (!xp_svg_push_seg(segs, n_segs, px, py, nx, ny, 0u)) return 0;
        px = nx; py = ny;
    }
    return 1;
}

static int xp_svg_flatten_cubic(
    xp_svg_seg *segs, size_t *n_segs,
    double x0, double y0, double x1, double y1,
    double x2, double y2, double x3, double y3
) {
    double poly = xp_fabs_d(x1 - x0) + xp_fabs_d(y1 - y0) +
                  xp_fabs_d(x2 - x1) + xp_fabs_d(y2 - y1) +
                  xp_fabs_d(x3 - x2) + xp_fabs_d(y3 - y2);
    int steps = (int)(poly * 0.25) + 4;
    if (steps < 4) steps = 4;
    if (steps > 24) steps = 24;
    double px = x0, py = y0;
    for (int s = 1; s <= steps; s++) {
        double t = (double)s / (double)steps;
        double mt = 1.0 - t;
        double mt2 = mt * mt, t2 = t * t;
        double nx = mt2 * mt * x0 + 3.0 * mt2 * t * x1 + 3.0 * mt * t2 * x2 + t2 * t * x3;
        double ny = mt2 * mt * y0 + 3.0 * mt2 * t * y1 + 3.0 * mt * t2 * y2 + t2 * t * y3;
        if (!xp_svg_push_seg(segs, n_segs, px, py, nx, ny, 0u)) return 0;
        px = nx; py = ny;
    }
    return 1;
}

static void xp_blend_cov_pixel(uint8_t *row, uint32_t base_a, uint32_t sr, uint32_t sg, uint32_t sb, uint32_t cov) {
    if (cov == 0u) return;
    if (cov > 255u) cov = 255u;
    uint32_t ea = xp_div255(base_a * cov);
    if (ea == 0u) return;
    if (ea == 255u) {
        row[0] = (uint8_t)sr; row[1] = (uint8_t)sg; row[2] = (uint8_t)sb; row[3] = 255u;
    } else {
        uint32_t ia = 255u - ea;
        row[0] = xp_div255(sr * ea + (uint32_t)row[0] * ia);
        row[1] = xp_div255(sg * ea + (uint32_t)row[1] * ia);
        row[2] = xp_div255(sb * ea + (uint32_t)row[2] * ia);
        row[3] = (uint8_t)(ea + xp_div255((uint32_t)row[3] * ia));
    }
}

XENO_KERNEL_API int xl_paint_svg_path(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    const uint8_t *path_d,
    size_t path_len,
    uint32_t fill_argb,
    uint32_t stroke_argb,
    float stroke_w,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
) {
    if (!xp_valid_fb(fb, fb_w, fb_h) || !path_d || path_len == 0u || path_len > XP_SVG_MAX_PATH) return 0;
    int32_t cx0, cy0, cx1, cy1;
    if (!xp_clamp_clip_rect(clip_x, clip_y, clip_w, clip_h, fb_w, fb_h, &cx0, &cy0, &cx1, &cy1)) return 0;

    uint32_t fa = (fill_argb >> 24) & 0xFFu;
    uint32_t sa = (stroke_argb >> 24) & 0xFFu;
    if (sa > 0u && (!xp_is_finite_f(stroke_w) || stroke_w <= 0.0f)) sa = 0u;
    if (fa == 0u && sa == 0u) return 0;
    double sw = (sa > 0u) ? (double)stroke_w : 0.0;
    if (sw > 256.0) sw = 256.0;
    double hw = sw * 0.5;

    xp_svg_seg *segs = (xp_svg_seg *)malloc(XP_SVG_MAX_SEGS * sizeof(xp_svg_seg));
    if (!segs) return 0;

    size_t n_segs = 0u, cmds = 0u, subpaths = 0u, pos = 0u;
    uint8_t cmd = 0u;
    double cur_x = 0.0, cur_y = 0.0, sub_x = 0.0, sub_y = 0.0;
    int have_sub = 0, sub_closed = 1;

    while (xp_svg_skip_ws_comma(path_d, path_len, &pos)) {
        if (++cmds > XP_SVG_MAX_CMDS) break;
        if (xp_svg_is_cmd(path_d[pos])) {
            cmd = path_d[pos++];
        } else if (cmd == 0u) {
            break;
        } else if (cmd == 'M') {
            cmd = 'L';
        } else if (cmd == 'm') {
            cmd = 'l';
        }

        if (cmd == 'Z' || cmd == 'z') {
            if (have_sub) {
                (void)xp_svg_push_seg(segs, &n_segs, cur_x, cur_y, sub_x, sub_y, 0u);
                cur_x = sub_x; cur_y = sub_y;
                sub_closed = 1;
            }
            cmd = 0u;
        } else if (cmd == 'M' || cmd == 'm') {
            double x = 0.0, y = 0.0;
            if (!xp_svg_read_num(path_d, path_len, &pos, &x) ||
                !xp_svg_read_num(path_d, path_len, &pos, &y)) break;
            if (have_sub && !sub_closed) {
                (void)xp_svg_push_seg(segs, &n_segs, cur_x, cur_y, sub_x, sub_y, 1u);
            }
            if (++subpaths > XP_SVG_MAX_SUBPATHS) break;
            if (cmd == 'm') { x += cur_x; y += cur_y; }
            cur_x = sub_x = x;
            cur_y = sub_y = y;
            have_sub = 1;
            sub_closed = 0;
        } else if (cmd == 'L' || cmd == 'l') {
            double x = 0.0, y = 0.0;
            if (!have_sub ||
                !xp_svg_read_num(path_d, path_len, &pos, &x) ||
                !xp_svg_read_num(path_d, path_len, &pos, &y)) break;
            if (cmd == 'l') { x += cur_x; y += cur_y; }
            if (!xp_svg_push_seg(segs, &n_segs, cur_x, cur_y, x, y, 0u)) break;
            cur_x = x; cur_y = y; sub_closed = 0;
        } else if (cmd == 'H' || cmd == 'h') {
            double x = 0.0;
            if (!have_sub || !xp_svg_read_num(path_d, path_len, &pos, &x)) break;
            if (cmd == 'h') x += cur_x;
            if (!xp_svg_push_seg(segs, &n_segs, cur_x, cur_y, x, cur_y, 0u)) break;
            cur_x = x; sub_closed = 0;
        } else if (cmd == 'V' || cmd == 'v') {
            double y = 0.0;
            if (!have_sub || !xp_svg_read_num(path_d, path_len, &pos, &y)) break;
            if (cmd == 'v') y += cur_y;
            if (!xp_svg_push_seg(segs, &n_segs, cur_x, cur_y, cur_x, y, 0u)) break;
            cur_y = y; sub_closed = 0;
        } else if (cmd == 'Q' || cmd == 'q') {
            double x1 = 0.0, y1 = 0.0, x2 = 0.0, y2 = 0.0;
            if (!have_sub ||
                !xp_svg_read_num(path_d, path_len, &pos, &x1) ||
                !xp_svg_read_num(path_d, path_len, &pos, &y1) ||
                !xp_svg_read_num(path_d, path_len, &pos, &x2) ||
                !xp_svg_read_num(path_d, path_len, &pos, &y2)) break;
            if (cmd == 'q') { x1 += cur_x; y1 += cur_y; x2 += cur_x; y2 += cur_y; }
            if (!xp_svg_flatten_quad(segs, &n_segs, cur_x, cur_y, x1, y1, x2, y2)) break;
            cur_x = x2; cur_y = y2; sub_closed = 0;
        } else if (cmd == 'C' || cmd == 'c') {
            double x1 = 0.0, y1 = 0.0, x2 = 0.0, y2 = 0.0, x3 = 0.0, y3 = 0.0;
            if (!have_sub ||
                !xp_svg_read_num(path_d, path_len, &pos, &x1) ||
                !xp_svg_read_num(path_d, path_len, &pos, &y1) ||
                !xp_svg_read_num(path_d, path_len, &pos, &x2) ||
                !xp_svg_read_num(path_d, path_len, &pos, &y2) ||
                !xp_svg_read_num(path_d, path_len, &pos, &x3) ||
                !xp_svg_read_num(path_d, path_len, &pos, &y3)) break;
            if (cmd == 'c') {
                x1 += cur_x; y1 += cur_y;
                x2 += cur_x; y2 += cur_y;
                x3 += cur_x; y3 += cur_y;
            }
            if (!xp_svg_flatten_cubic(segs, &n_segs, cur_x, cur_y, x1, y1, x2, y2, x3, y3)) break;
            cur_x = x3; cur_y = y3; sub_closed = 0;
        } else {
            break;
        }
    }
    if (have_sub && !sub_closed) {
        (void)xp_svg_push_seg(segs, &n_segs, cur_x, cur_y, sub_x, sub_y, 1u);
    }
    if (n_segs == 0u) {
        free(segs);
        return 0;
    }

    double min_x = (double)segs[0].x0, max_x = min_x;
    double min_y = (double)segs[0].y0, max_y = min_y;
    for (size_t i = 0u; i < n_segs; i++) {
        double sx0 = (double)segs[i].x0, sy0 = (double)segs[i].y0;
        double sx1 = (double)segs[i].x1, sy1 = (double)segs[i].y1;
        if (sx0 < min_x) min_x = sx0;
        if (sx1 < min_x) min_x = sx1;
        if (sx0 > max_x) max_x = sx0;
        if (sx1 > max_x) max_x = sx1;
        if (sy0 < min_y) min_y = sy0;
        if (sy1 < min_y) min_y = sy1;
        if (sy0 > max_y) max_y = sy0;
        if (sy1 > max_y) max_y = sy1;
    }

    double pad = hw + 1.0;
    double fbx0 = xp_floor_d(min_x - pad), fby0 = xp_floor_d(min_y - pad);
    double fbx1 = xp_ceil_d(max_x + pad),  fby1 = xp_ceil_d(max_y + pad);
    if (fbx0 < (double)cx0) fbx0 = (double)cx0;
    if (fby0 < (double)cy0) fby0 = (double)cy0;
    if (fbx1 > (double)cx1) fbx1 = (double)cx1;
    if (fby1 > (double)cy1) fby1 = (double)cy1;
    int32_t bx0 = (int32_t)fbx0, by0 = (int32_t)fby0;
    int32_t bx1 = (int32_t)fbx1, by1 = (int32_t)fby1;
    if (bx0 >= bx1 || by0 >= by1) {
        free(segs);
        return 0;
    }

    size_t bw = (size_t)(bx1 - bx0);
    uint32_t *acc = (uint32_t *)malloc(bw * sizeof(uint32_t));
    if (!acc) {
        free(segs);
        return 0;
    }
    int drawn = 0;

    /* 1. Fill pass: 4x vertical scanline supersampling, non-zero winding rule */
    if (fa > 0u) {
        uint32_t fr = (fill_argb >> 16) & 0xFFu;
        uint32_t fg = (fill_argb >> 8) & 0xFFu;
        uint32_t fb_c = fill_argb & 0xFFu;
        xp_svg_cross cr[XP_SVG_MAX_CROSS];

        for (int32_t py = by0; py < by1; py++) {
            memset(acc, 0, bw * sizeof(uint32_t));
            int hit_row = 0;
            for (int s = 0; s < 4; s++) {
                double sy = (double)py + ((double)s + 0.5) * 0.25;
                size_t nc = 0u;
                for (size_t i = 0u; i < n_segs && nc < XP_SVG_MAX_CROSS; i++) {
                    double y0 = (double)segs[i].y0, y1 = (double)segs[i].y1;
                    if (y0 == y1) continue;
                    int dir = 0;
                    if (y1 > y0 && sy >= y0 && sy < y1) dir = 1;
                    else if (y1 < y0 && sy >= y1 && sy < y0) dir = -1;
                    if (dir == 0) continue;
                    double x0 = (double)segs[i].x0, x1 = (double)segs[i].x1;
                    cr[nc].x = x0 + (sy - y0) * (x1 - x0) / (y1 - y0);
                    cr[nc].dir = dir;
                    nc++;
                }
                if (nc < 2u) continue;
                for (size_t a = 1u; a < nc; a++) {
                    xp_svg_cross key = cr[a];
                    size_t b = a;
                    while (b > 0u && cr[b - 1u].x > key.x) { cr[b] = cr[b - 1u]; b--; }
                    cr[b] = key;
                }
                int winding = 0;
                for (size_t k = 0u; k + 1u < nc; k++) {
                    winding += cr[k].dir;
                    if (winding == 0) continue;
                    double xl = cr[k].x, xr = cr[k + 1u].x;
                    if (xr <= (double)bx0 || xl >= (double)bx1 || xr <= xl) continue;
                    if (xl < (double)bx0) xl = (double)bx0;
                    if (xr > (double)bx1) xr = (double)bx1;
                    int32_t ix0 = (int32_t)xp_floor_d(xl);
                    int32_t ix1 = (int32_t)xp_ceil_d(xr);
                    if (ix0 < bx0) ix0 = bx0;
                    if (ix1 > bx1) ix1 = bx1;
                    for (int32_t px = ix0; px < ix1; px++) {
                        double ol = (xl > (double)px) ? xl : (double)px;
                        double or_ = (xr < (double)(px + 1)) ? xr : (double)(px + 1);
                        if (or_ > ol) {
                            uint32_t add = (uint32_t)((or_ - ol) * 256.0 + 0.5);
                            acc[(size_t)(px - bx0)] += add;
                            hit_row = 1;
                        }
                    }
                }
            }
            if (!hit_row) continue;
            uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)bx0) * 4u;
            for (size_t k = 0u; k < bw; k++) {
                uint32_t cov = (acc[k] + 2u) >> 2;
                if (cov > 0u) {
                    xp_blend_cov_pixel(row, fa, fr, fg, fb_c, cov);
                    drawn = 1;
                }
                row += 4;
            }
        }
    }

    /* 2. Stroke pass: exact point-to-segment distance max-coverage per row */
    if (sa > 0u) {
        uint32_t sr = (stroke_argb >> 16) & 0xFFu;
        uint32_t sg = (stroke_argb >> 8) & 0xFFu;
        uint32_t sb = stroke_argb & 0xFFu;
        double reach = hw + 0.5;
        double reach2 = reach * reach;

        for (int32_t py = by0; py < by1; py++) {
            double pcy = (double)py + 0.5;
            memset(acc, 0, bw * sizeof(uint32_t));
            int hit_row = 0;

            for (size_t i = 0u; i < n_segs; i++) {
                if (segs[i].fill_only) continue;
                double x0 = (double)segs[i].x0, y0 = (double)segs[i].y0;
                double x1 = (double)segs[i].x1, y1 = (double)segs[i].y1;
                double sy0 = (y0 < y1 ? y0 : y1) - reach;
                double sy1 = (y0 > y1 ? y0 : y1) + reach;
                if (pcy < sy0 || pcy > sy1) continue;

                double sx0 = (x0 < x1 ? x0 : x1) - reach;
                double sx1 = (x0 > x1 ? x0 : x1) + reach;
                int32_t ix0 = (int32_t)xp_floor_d(sx0);
                int32_t ix1 = (int32_t)xp_ceil_d(sx1);
                if (ix0 < bx0) ix0 = bx0;
                if (ix1 > bx1) ix1 = bx1;
                double dx = x1 - x0, dy = y1 - y0;
                double len2 = dx * dx + dy * dy;

                for (int32_t px = ix0; px < ix1; px++) {
                    double pcx = (double)px + 0.5;
                    double t = (len2 > 1e-12) ? (((pcx - x0) * dx + (pcy - y0) * dy) / len2) : 0.0;
                    if (t < 0.0) t = 0.0;
                    else if (t > 1.0) t = 1.0;
                    double rx = pcx - (x0 + t * dx);
                    double ry = pcy - (y0 + t * dy);
                    double d2 = rx * rx + ry * ry;
                    if (d2 >= reach2) continue;
                    double cov_f = reach - xp_sqrt_d(d2);
                    if (cov_f > 1.0) cov_f = 1.0;
                    uint32_t cov = (uint32_t)(cov_f * 255.0 + 0.5);
                    if (cov > acc[(size_t)(px - bx0)]) {
                        acc[(size_t)(px - bx0)] = cov;
                        hit_row = 1;
                    }
                }
            }
            if (!hit_row) continue;
            uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)bx0) * 4u;
            for (size_t k = 0u; k < bw; k++) {
                if (acc[k] > 0u) {
                    xp_blend_cov_pixel(row, sa, sr, sg, sb, acc[k]);
                    drawn = 1;
                }
                row += 4;
            }
        }
    }

    free(acc);
    free(segs);
    return drawn;
}
