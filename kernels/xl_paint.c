/* =========================================================================
 * XL-Engine P3 — Fast rectangle painter into an RGBA8 framebuffer (C99)
 *
 * Fills axis-aligned boxes with bit-exact alpha blending, clipping every box
 * to the framebuffer and rejecting NaN/infinite/negative geometry.
 *
 * Fast path:
 *   - Zero-division exact /255 rounding: t = v + 128; ((t + (t >> 8)) >> 8)
 *     matches (v + 127) / 255 bit-for-bit across all v in [0, 65025].
 *   - 4-pixel unrolled opaque word-fill (strict-aliasing-safe via memcpy).
 *   - 4-pixel unrolled translucent alpha-blend loop.
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "xeno_kernels.h"

#define XP_MAX_EDGE 16384u

static uint8_t xp_div255(uint32_t v) {
    uint32_t t = v + 128u;
    return (uint8_t)((t + (t >> 8)) >> 8);
}

static int xp_clamp_box(
    float x, float y, float w, float h,
    uint32_t fb_w, uint32_t fb_h,
    int32_t *x0, int32_t *y0, int32_t *x1, int32_t *y1
) {
    if (!(x == x) || !(y == y) || !(w == w) || !(h == h)) return 0;  /* NaN */
    if (w <= 0.0f || h <= 0.0f) return 0;
    double dx0 = (double)x;
    double dy0 = (double)y;
    double dx1 = dx0 + (double)w;
    double dy1 = dy0 + (double)h;
    if (dx0 < 0.0) dx0 = 0.0;
    if (dy0 < 0.0) dy0 = 0.0;
    if (dx1 > (double)fb_w) dx1 = (double)fb_w;
    if (dy1 > (double)fb_h) dy1 = (double)fb_h;
    if (!(dx1 > dx0) || !(dy1 > dy0)) return 0;
    *x0 = (int32_t)dx0;
    *y0 = (int32_t)dy0;
    *x1 = (int32_t)(dx1 + 0.5);
    *y1 = (int32_t)(dy1 + 0.5);
    if (*x1 > (int32_t)fb_w) *x1 = (int32_t)fb_w;
    if (*y1 > (int32_t)fb_h) *y1 = (int32_t)fb_h;
    if (*x0 >= *x1 || *y0 >= *y1) return 0;
    return 1;
}

XENO_KERNEL_API int xl_paint_boxes(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    const float *x,
    const float *y,
    const float *w,
    const float *h,
    const uint32_t *rgba,
    size_t n_boxes
) {
    if (!fb || !x || !y || !w || !h || !rgba) return 0;
    if (fb_w == 0u || fb_h == 0u || fb_w > XP_MAX_EDGE || fb_h > XP_MAX_EDGE) return 0;
    if ((size_t)fb_w > SIZE_MAX / 4u / (size_t)fb_h) return 0;

    int painted = 0;
    for (size_t b = 0u; b < n_boxes; b++) {
        int32_t x0, y0, x1, y1;
        if (!xp_clamp_box(x[b], y[b], w[b], h[b], fb_w, fb_h, &x0, &y0, &x1, &y1)) continue;
        uint32_t c = rgba[b];
        uint32_t a = (c >> 24) & 0xFFu;
        uint32_t sr = (c >> 16) & 0xFFu, sg = (c >> 8) & 0xFFu, sb = c & 0xFFu;
        if (a == 0u) continue;
        int32_t span = x1 - x0;
        if (a == 255u) {
            uint8_t px4[4];
            px4[0] = (uint8_t)sr;
            px4[1] = (uint8_t)sg;
            px4[2] = (uint8_t)sb;
            px4[3] = 255u;
            uint32_t packed = 0u;
            memcpy(&packed, px4, 4u);
            for (int32_t py = y0; py < y1; py++) {
                uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)x0) * 4u;
                int32_t px = 0;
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
            }
        } else {
            uint32_t ia = 255u - a;
            uint32_t sra = sr * a;
            uint32_t sga = sg * a;
            uint32_t sba = sb * a;
            for (int32_t py = y0; py < y1; py++) {
                uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)x0) * 4u;
                int32_t px = 0;
                for (; px + 4 <= span; px += 4) {
                    row[0]  = xp_div255(sra + (uint32_t)row[0]  * ia);
                    row[1]  = xp_div255(sga + (uint32_t)row[1]  * ia);
                    row[2]  = xp_div255(sba + (uint32_t)row[2]  * ia);
                    row[3]  = 255u;
                    row[4]  = xp_div255(sra + (uint32_t)row[4]  * ia);
                    row[5]  = xp_div255(sga + (uint32_t)row[5]  * ia);
                    row[6]  = xp_div255(sba + (uint32_t)row[6]  * ia);
                    row[7]  = 255u;
                    row[8]  = xp_div255(sra + (uint32_t)row[8]  * ia);
                    row[9]  = xp_div255(sga + (uint32_t)row[9]  * ia);
                    row[10] = xp_div255(sba + (uint32_t)row[10] * ia);
                    row[11] = 255u;
                    row[12] = xp_div255(sra + (uint32_t)row[12] * ia);
                    row[13] = xp_div255(sga + (uint32_t)row[13] * ia);
                    row[14] = xp_div255(sba + (uint32_t)row[14] * ia);
                    row[15] = 255u;
                    row += 16;
                }
                for (; px < span; px++) {
                    row[0] = xp_div255(sra + (uint32_t)row[0] * ia);
                    row[1] = xp_div255(sga + (uint32_t)row[1] * ia);
                    row[2] = xp_div255(sba + (uint32_t)row[2] * ia);
                    row[3] = 255u;
                    row += 4;
                }
            }
        }
        painted++;
    }
    return painted;
}
