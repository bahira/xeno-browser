/* xl_browser_runtime.c — C99 compiled runtime matching kernels/layout_cull.xl
 * and kernels/xvm_evict.xl bit-for-bit.
 *
 * Build:
 *   Linux/macOS: cc -O3 -shared -fPIC kernels/xl_browser_runtime.c -o kernels/libxl_browser.so
 *   Windows:     gcc -O3 -shared kernels/xl_browser_runtime.c -o kernels/xl_browser.dll
 */
#include <stddef.h>
#include <stdint.h>

#ifdef _WIN32
#define XL_API __declspec(dllexport)
#else
#define XL_API __attribute__((visibility("default")))
#endif

XL_API size_t xl_layout_and_cull(
    const float *heights,
    const float *margins,
    float *y_top,
    float *y_bot,
    uint8_t *visible,
    size_t n_blocks,
    float scroll_y,
    float view_h
) {
    float cursor = 0.0f;
    const float v_top = scroll_y;
    const float v_bot = scroll_y + view_h;
    size_t n_vis = 0;
    for (size_t i = 0; i < n_blocks; i++) {
        float top = cursor;
        float bot = top + heights[i];
        y_top[i] = top;
        y_bot[i] = bot;
        cursor = bot + margins[i];
        if (bot >= v_top && top <= v_bot) {
            visible[i] = 1u;
            n_vis++;
        } else {
            visible[i] = 0u;
        }
    }
    return n_vis;
}

XL_API size_t xl_xvm_pick_victim(
    const float *last_tick,
    const float *hits,
    const float *raw_kb,
    size_t n_slots,
    float now_tick
) {
    size_t best_idx = 0;
    float best_score = -1.0f;
    for (size_t i = 0; i < n_slots; i++) {
        float age = (now_tick - last_tick[i]) + 1.0f;
        float score = (age * raw_kb[i]) / (hits[i] + 1.0f);
        if (score > best_score) {
            best_score = score;
            best_idx = i;
        }
    }
    return best_idx;
}
