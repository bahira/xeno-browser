/* xl_browser_runtime.c — C99 compiled runtime matching kernels/layout_cull.xl
 * and kernels/xvm_evict.xl.
 *
 * Precision note:
 *   Uses IEEE 754 float (float32) to match the .xl kernel ABI and keep cache
 *   footprint compact; callers requiring sub-pixel accuracy beyond ~16M px or
 *   high-precision tick timestamps should use float64 in the host layer.
 *
 * Build:
 *   Linux:   cc  -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_browser_runtime.c -o kernels/libxl_browser.so
 *   macOS:   cc  -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_browser_runtime.c -o kernels/libxl_browser.dylib
 *   Windows: gcc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared kernels/xl_browser_runtime.c -o kernels/xl_browser.dll
 */
#include <math.h>
#include <stddef.h>
#include <stdint.h>

#include "xeno_kernels.h"

XENO_KERNEL_API size_t xl_layout_and_cull(
    const float *heights,
    const float *margins,
    float *y_top,
    float *y_bot,
    uint8_t *visible,
    size_t n_blocks,
    float scroll_y,
    float view_h
) {
    if (n_blocks == 0u || !heights || !margins || !y_top || !y_bot || !visible) {
        return 0u;
    }
    const int viewport_valid = (view_h >= 0.0f) && (scroll_y == scroll_y);
    const float v_top = scroll_y;
    const float v_bot = scroll_y + view_h;
    float cursor = 0.0f;
    size_t n_vis = 0u;
    for (size_t i = 0u; i < n_blocks; i++) {
        float top = cursor;
        float bot = top + heights[i];
        y_top[i] = top;
        y_bot[i] = bot;
        cursor = bot + margins[i];
        if (viewport_valid && bot >= v_top && top <= v_bot) {
            visible[i] = 1u;
            n_vis++;
        } else {
            visible[i] = 0u;
        }
    }
    return n_vis;
}

XENO_KERNEL_API size_t xl_xvm_pick_victim(
    const float *last_tick,
    const float *hits,
    const float *raw_kb,
    size_t n_slots,
    float now_tick
) {
    if (n_slots == 0u || !last_tick || !hits || !raw_kb || !(now_tick == now_tick)) {
        return 0u;
    }
    size_t best_idx = 0u;
    float best_score = -INFINITY;
    for (size_t i = 0u; i < n_slots; i++) {
        float age = (now_tick - last_tick[i]) + 1.0f;
        float h = (hits[i] >= 0.0f) ? hits[i] : 0.0f;
        float kb = raw_kb[i];
        if (!(age == age) || !(kb == kb)) {
            continue;
        }
        float score = (age * kb) / (h + 1.0f);
        if (score > best_score) {
            best_score = score;
            best_idx = i;
        }
    }
    return best_idx;
}
