/* =========================================================================
 * XL-Engine P3 (spike) — Rectangle painter into an RGBA8 framebuffer (C99)
 *
 * Fills axis-aligned boxes with alpha blending, clipping every box to the
 * framebuffer and rejecting NaN/infinite/negative geometry. This is the
 * first paint brick of the XL-Engine plan (docs/XL_ENGINE_PLAN.md): text
 * shaping and real rasterization come later; the loop is scalar on purpose.
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "xeno_kernels.h"

#define XP_MAX_EDGE 16384u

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
        for (int32_t py = y0; py < y1; py++) {
            uint8_t *row = fb + ((size_t)py * (size_t)fb_w + (size_t)x0) * 4u;
            if (a == 255u) {
                for (int32_t px = x0; px < x1; px++) {
                    row[0] = (uint8_t)sr;
                    row[1] = (uint8_t)sg;
                    row[2] = (uint8_t)sb;
                    row[3] = 255u;
                    row += 4;
                }
            } else {
                uint32_t ia = 255u - a;
                for (int32_t px = x0; px < x1; px++) {
                    row[0] = (uint8_t)((sr * a + row[0] * ia + 127u) / 255u);
                    row[1] = (uint8_t)((sg * a + row[1] * ia + 127u) / 255u);
                    row[2] = (uint8_t)((sb * a + row[2] * ia + 127u) / 255u);
                    row[3] = 255u;
                    row += 4;
                }
            }
        }
        painted++;
    }
    return painted;
}
