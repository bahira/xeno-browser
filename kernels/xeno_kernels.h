#ifndef XENO_KERNELS_H
#define XENO_KERNELS_H

#include <stddef.h>
#include <stdint.h>

#ifdef _WIN32
#define XENO_KERNEL_API __declspec(dllexport)
#else
#define XENO_KERNEL_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* kernels/xl_browser_runtime.c */
XENO_KERNEL_API size_t xl_layout_and_cull(
    const float *heights,
    const float *margins,
    float *y_top,
    float *y_bot,
    uint8_t *visible,
    size_t n_blocks,
    float scroll_y,
    float view_h
);

XENO_KERNEL_API size_t xl_xvm_pick_victim(
    const float *last_tick,
    const float *hits,
    const float *raw_kb,
    size_t n_slots,
    float now_tick
);

/* v12.0 #341 Monotonic bump-arena allocator */
typedef struct {
    uint8_t *base;
    size_t cap;
    size_t off;
    size_t peak;
    size_t allocs;
} xl_arena_t;

XENO_KERNEL_API int xl_arena_init(xl_arena_t *a, uint8_t *buf, size_t cap);
XENO_KERNEL_API void *xl_arena_alloc(xl_arena_t *a, size_t size, size_t align);
XENO_KERNEL_API void xl_arena_reset(xl_arena_t *a);

/* v12.0 #349 Portable huge-page hint helper (safe fallback) */
XENO_KERNEL_API int xl_arena_hint_hugepages(void *ptr, size_t len);

/* v12.0 #101 Minimal JS-subset interpreter (fuel cap 100k ops) */
XENO_KERNEL_API int xl_js_eval(
    const uint8_t *src,
    size_t src_len,
    uint8_t *dom_buf,
    size_t dom_cap,
    uint8_t *out_buf,
    size_t out_cap
);

/* v12.0 #119 Minimal WebAssembly MVP (\0asm v1) binary interpreter */
XENO_KERNEL_API int xl_wasm_run(
    const uint8_t *wasm_bytes,
    size_t wasm_len,
    const char *func_name,
    int32_t arg0,
    int32_t arg1,
    int32_t *out_result
);

/* kernels/xl_html_shield.c */
XENO_KERNEL_API size_t xl_html_shield_strip_bounded(
    const uint8_t *html,
    size_t n,
    uint8_t *out,
    size_t out_cap,
    int32_t *blocked_out
);

XENO_KERNEL_API size_t xl_html_shield_strip(
    const uint8_t *html,
    size_t n,
    uint8_t *out,
    int32_t *blocked_out
);

XENO_KERNEL_API int xl_url_is_blocked(const uint8_t *url, size_t n);

XENO_KERNEL_API int xl_url_rules_match(
    const uint8_t *url,
    size_t url_n,
    const uint8_t *rules,
    size_t rules_n
);

/* kernels/xl_dom.c */
XENO_KERNEL_API size_t xl_dom_dump(const uint8_t *html, size_t n, uint8_t *out, size_t out_cap);

XENO_KERNEL_API size_t xl_dom_node_count(const uint8_t *html, size_t n);

XENO_KERNEL_API size_t xl_dom_extract_meta(
    const uint8_t *html,
    size_t n,
    uint8_t *out,
    size_t out_cap
);

XENO_KERNEL_API size_t xl_dom_query_selector_all(
    const uint8_t *html,
    size_t n,
    const uint8_t *sel,
    size_t sel_n,
    uint32_t *offsets_out,
    size_t cap
);

/* v12.0 #103 UTF-8 bidi reorder (Arabic/Hebrew RTL run reversal) */
XENO_KERNEL_API size_t xl_bidi_reorder_utf8(
    const uint8_t *in_utf8,
    size_t in_len,
    uint8_t *out_utf8,
    size_t out_cap
);

/* v12.0 #115 Structured JSON DOM inspector tree dump */
XENO_KERNEL_API size_t xl_dom_inspect_tree(
    const uint8_t *html,
    size_t html_len,
    uint8_t *out_json,
    size_t out_cap
);

/* kernels/xl_css.c */
typedef struct xl_css_sheet xl_css_sheet;

XENO_KERNEL_API size_t xl_css_filter_media(
    const uint8_t *css,
    size_t n,
    float viewport_w,
    int prefers_dark,
    uint8_t *out,
    size_t out_cap
);

XENO_KERNEL_API int xl_css_match_pseudo(
    const uint8_t *pseudo,
    size_t pseudo_n,
    size_t child_idx,
    size_t sibling_count
);

XENO_KERNEL_API size_t xl_css_rule_count(const uint8_t *css, size_t n);

XENO_KERNEL_API size_t xl_css_parse_rules(const uint8_t *css, size_t n, uint8_t *out, size_t out_cap);

XENO_KERNEL_API xl_css_sheet *xl_css_parse_sheet(const uint8_t *css, size_t n);

XENO_KERNEL_API void xl_css_free_sheet(xl_css_sheet *sheet);

XENO_KERNEL_API int xl_css_sheet_truncated(const xl_css_sheet *sheet);

XENO_KERNEL_API size_t xl_css_sheet_extract_vars(
    const xl_css_sheet *sheet,
    uint8_t *out,
    size_t out_cap
);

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
);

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
);

XENO_KERNEL_API size_t xl_css_extract_vars(
    const uint8_t *css,
    size_t n,
    uint8_t *out,
    size_t out_cap
);

XENO_KERNEL_API size_t xl_css_merge_inline(
    const uint8_t *base_style,
    size_t base_n,
    const uint8_t *inline_style,
    size_t inline_n,
    uint8_t *out,
    size_t out_cap
);

XENO_KERNEL_API int xl_css_parse_color(
    const uint8_t *s,
    size_t n,
    uint32_t *out /* 0xAARRGGBB */
);

XENO_KERNEL_API float xl_css_eval_calc(
    const uint8_t *expr,
    size_t n,
    float parent_px,
    float rem_px
);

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
);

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
);

/* v11.0 #106 grid-template-columns parser (px, em, rem, fr, repeat(N, ...)) */
XENO_KERNEL_API size_t xl_css_parse_grid_cols(
    const uint8_t *val,
    size_t n,
    float *track_vals,
    uint8_t *is_fr,
    size_t cap
);

/* v11.0 #112 CSS 2D transform parser (translate, scale, translateX/Y, scaleX/Y, none) */
XENO_KERNEL_API int xl_css_parse_transform(
    const uint8_t *val,
    size_t n,
    float *tx_out,
    float *ty_out,
    float *sx_out,
    float *sy_out
);

/* v12.0 #114 CSS transition timing & ARGB color interpolation */
#define XL_TIMING_LINEAR      0
#define XL_TIMING_EASE        1
#define XL_TIMING_EASE_IN     2
#define XL_TIMING_EASE_OUT    3
#define XL_TIMING_EASE_IN_OUT 4

XENO_KERNEL_API float xl_css_eval_transition(
    float from_val,
    float to_val,
    float progress,
    int timing_fn
);

XENO_KERNEL_API uint32_t xl_css_lerp_argb(
    uint32_t from_argb,
    uint32_t to_argb,
    float progress,
    int timing_fn
);

/* kernels/xl_paint.c — colors are packed 0xAARRGGBB, framebuffer is premultiplied RGBA8 bytes */
XENO_KERNEL_API int xl_paint_boxes(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    const float *x,
    const float *y,
    const float *w,
    const float *h,
    const uint32_t *argb, /* 0xAARRGGBB per box */
    size_t n_boxes
);

XENO_KERNEL_API size_t xl_paint_text(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    const uint8_t *text,
    size_t len,
    uint32_t argb, /* 0xAARRGGBB */
    uint32_t scale
);

XENO_KERNEL_API int xl_paint_border(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    float w,
    float h,
    float border_w,
    uint32_t argb /* 0xAARRGGBB */
);

XENO_KERNEL_API int xl_paint_rounded_rect(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    float w,
    float h,
    float radius,
    uint32_t argb /* 0xAARRGGBB */
);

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
);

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
);

XENO_KERNEL_API int xl_paint_scroll_blit(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    int32_t dy
);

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
);

XENO_KERNEL_API size_t xl_paint_text_aa(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    const uint8_t *text,
    size_t len,
    uint32_t argb, /* 0xAARRGGBB */
    uint32_t scale,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
);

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
    uint32_t argb, /* 0xAARRGGBB */
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
);

/* v11.0 #109 Minimal SVG path decoder & AA stroke/fill rasterizer (zero libm) */
XENO_KERNEL_API int xl_paint_svg_path(
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    const uint8_t *path_d,
    size_t path_len,
    uint32_t fill_argb,   /* 0xAARRGGBB; alpha==0 skips fill */
    uint32_t stroke_argb, /* 0xAARRGGBB; alpha==0 or stroke_w<=0 skips stroke */
    float stroke_w,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
);

/* v11.0 #343 Rasterized glyph LRU cache (avoids redundant 2x2 AA supersampling) */
#define XL_GLYPH_CACHE_SLOTS     64u
#define XL_GLYPH_CACHE_MAX_SCALE 4u
#define XL_GLYPH_CACHE_MAX_DIM   (8u * XL_GLYPH_CACHE_MAX_SCALE + 2u)
#define XL_GLYPH_CACHE_MAX_PIX   (XL_GLYPH_CACHE_MAX_DIM * XL_GLYPH_CACHE_MAX_DIM)

typedef struct {
    uint32_t last_used;
    uint8_t valid;
    uint8_t ch;
    uint8_t scale;
    uint8_t qx;
    uint8_t qy;
    uint8_t w;
    uint8_t h;
    uint8_t pad;
    uint8_t cov[XL_GLYPH_CACHE_MAX_PIX];
} xl_glyph_cache_entry_t;

typedef struct {
    uint32_t clock;
    uint32_t hits;
    uint32_t misses;
    xl_glyph_cache_entry_t slots[XL_GLYPH_CACHE_SLOTS];
} xl_glyph_cache_t;

XENO_KERNEL_API void xl_glyph_cache_init(xl_glyph_cache_t *cache);

XENO_KERNEL_API size_t xl_glyph_cache_draw_text(
    xl_glyph_cache_t *cache,
    uint8_t *fb,
    uint32_t fb_w,
    uint32_t fb_h,
    float x,
    float y,
    const uint8_t *text,
    size_t len,
    uint32_t argb, /* 0xAARRGGBB */
    uint32_t scale,
    float clip_x,
    float clip_y,
    float clip_w,
    float clip_h
);

/* v11.0 #353 Bayer 4x4 ordered dithering on vertical gradients */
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
);

/* v11.0 #354 Zero-libm bilinear & Lanczos-2 RGBA8 image resamplers */
XENO_KERNEL_API int xl_paint_resample_bilinear(
    const uint8_t *src,
    uint32_t src_w,
    uint32_t src_h,
    uint8_t *dst,
    uint32_t dst_w,
    uint32_t dst_h
);

XENO_KERNEL_API int xl_paint_resample_lanczos2(
    const uint8_t *src,
    uint32_t src_w,
    uint32_t src_h,
    uint8_t *dst,
    uint32_t dst_w,
    uint32_t dst_h
);

/* kernels/xl_layout.c (XL-Engine P2 — DOM + CSS -> block/inline box layout) */
XENO_KERNEL_API size_t xl_layout_collapse_margins(
    const float *mt,
    const float *mb,
    const float *heights,
    float *y_top,
    float *y_bot,
    size_t n
);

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
    uint32_t *argb_out, /* 0xAARRGGBB per box */
    uint8_t *visible_out,
    size_t cap
);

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
);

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
);

XENO_KERNEL_API int32_t xl_layout_hit_test(
    const float *x,
    const float *y,
    const float *w,
    const float *h,
    const uint8_t *visible,
    size_t n,
    float px,
    float py
);

/* v12.0 #113 Canvas text selection hit-test */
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
);

/* v12.0 #117 Multi-column e-book pagination */
typedef struct {
    float x;
    float y;
    float w;
    float h;
    uint32_t page_idx;
    uint32_t col_idx;
    uint32_t box_start;
    uint32_t box_count;
} xl_page_col_t;

XENO_KERNEL_API size_t xl_layout_paginate_columns(
    const uint8_t *html,
    size_t html_len,
    float vw,
    float vh,
    uint32_t col_count,
    float col_gap,
    xl_page_col_t *out_pages,
    size_t max_pages
);

/* v12.0 #321 Pure C99 LaTeX math typesetter (\frac, ^, _, \sqrt, Greek) */
typedef struct {
    float x;
    float y;
    float w;
    float h;
    float font_scale;
    uint8_t kind;      /* 0=text, 1=frac_bar, 2=sqrt_rad, 3=sqrt_bar */
    uint8_t text_len;
    uint8_t text[16];
} xl_math_box_t;

XENO_KERNEL_API size_t xl_math_layout_expr(
    const uint8_t *tex,
    size_t tex_len,
    xl_math_box_t *out_boxes,
    size_t max_boxes
);

/* kernels/xeno_media_codec.c */
XENO_KERNEL_API size_t xeno_media_image_bound(uint32_t w, uint32_t h, uint32_t bpp);

XENO_KERNEL_API size_t xeno_media_pack_image(
    const uint8_t *pixels,
    uint32_t w,
    uint32_t h,
    uint32_t bpp,
    uint8_t *dst,
    size_t dst_cap
);

XENO_KERNEL_API int xeno_media_unpack_image(
    const uint8_t *src,
    size_t src_len,
    uint8_t *out,
    size_t out_cap,
    uint32_t *w_out,
    uint32_t *h_out,
    uint32_t *bpp_out
);

XENO_KERNEL_API size_t xeno_media_tiled_bound(uint32_t w, uint32_t h, uint32_t bpp);

XENO_KERNEL_API size_t xeno_media_pack_tiled_image(
    const uint8_t *pixels,
    uint32_t w,
    uint32_t h,
    uint32_t bpp,
    uint8_t *dst,
    size_t dst_cap
);

XENO_KERNEL_API int xeno_media_unpack_tile(
    const uint8_t *src,
    size_t src_len,
    uint32_t tile_x,
    uint32_t tile_y,
    uint8_t *out,
    size_t out_cap,
    uint32_t *tile_w_out,
    uint32_t *tile_h_out,
    uint32_t *bpp_out
);

/* v11.0 #344 Inter-frame 64x64 tile delta codec (XMD1) */
XENO_KERNEL_API size_t xeno_media_tile_delta_bound(uint32_t w, uint32_t h, uint32_t bpp);

XENO_KERNEL_API size_t xeno_media_pack_tile_delta(
    const uint8_t *prev_pixels,
    const uint8_t *curr_pixels,
    uint32_t w,
    uint32_t h,
    uint32_t bpp,
    uint8_t *dst,
    size_t dst_cap
);

XENO_KERNEL_API int xeno_media_unpack_tile_delta(
    const uint8_t *prev_pixels,
    const uint8_t *src,
    size_t src_len,
    uint8_t *out_pixels,
    size_t out_cap,
    uint32_t *w_out,
    uint32_t *h_out,
    uint32_t *bpp_out
);

XENO_KERNEL_API size_t xeno_media_audio_bound(size_t n_samples);

XENO_KERNEL_API size_t xeno_media_pack_audio_pcm16(
    const void *pcm,
    size_t n_samples,
    uint32_t sample_rate,
    uint32_t channels,
    uint8_t *dst,
    size_t dst_cap
);

XENO_KERNEL_API int xeno_media_unpack_audio_pcm16(
    const uint8_t *src,
    size_t src_len,
    void *out,
    size_t out_samples_cap,
    uint32_t *sr_out,
    uint32_t *ch_out
);

XENO_KERNEL_API size_t xeno_media_bytes_bound(size_t n);

XENO_KERNEL_API size_t xeno_media_pack_bytes(const uint8_t *in, size_t n, uint8_t *dst, size_t dst_cap);

XENO_KERNEL_API int xeno_media_unpack_bytes(const uint8_t *src, size_t src_len, uint8_t *out, size_t out_cap);

XENO_KERNEL_API size_t xeno_media_mv_bound(uint32_t w_blk, uint32_t h_blk);

XENO_KERNEL_API size_t xeno_media_pack_mv_frame(
    const int8_t *mv_dx,
    const int8_t *mv_dy,
    const uint8_t *ref_idx,
    uint32_t w_blk,
    uint32_t h_blk,
    uint8_t *dst,
    size_t dst_cap
);

XENO_KERNEL_API int xeno_media_unpack_mv_frame(
    const uint8_t *src,
    size_t src_len,
    int8_t *mv_dx_out,
    int8_t *mv_dy_out,
    uint8_t *ref_idx_out,
    size_t blk_cap,
    uint32_t *w_blk_out,
    uint32_t *h_blk_out
);

XENO_KERNEL_API int xeno_media_h264_bipred_conv3x3(
    const uint8_t *in_plane,
    int32_t width,
    int32_t height,
    int32_t w0,
    int32_t w1,
    int32_t shift_r,
    int32_t offset,
    uint8_t *out_plane
);

/* v12.0 #110 Pure C99 QOI & stored-DEFLATE PNG decoders */
XENO_KERNEL_API int xeno_img_decode_qoi(
    const uint8_t *src,
    size_t src_len,
    uint8_t *out_rgba,
    size_t out_cap,
    uint32_t *w_out,
    uint32_t *h_out
);

XENO_KERNEL_API int xeno_img_decode_png_stored(
    const uint8_t *src,
    size_t src_len,
    uint8_t *out_rgba,
    size_t out_cap,
    uint32_t *w_out,
    uint32_t *h_out
);

/* v12.0 #345 Zero-libm windowed-sinc polyphase PCM16 resampler */
XENO_KERNEL_API size_t xeno_audio_resample_polyphase(
    const int16_t *in_pcm,
    size_t in_n,
    uint32_t in_rate,
    uint32_t out_rate,
    int16_t *out_pcm,
    size_t out_cap
);

/* v12.0 #346 Zero-libm radix-2 FFT + Hann window (power-of-2 up to 1024; writes n_fft/2 dB bins) */
XENO_KERNEL_API int xeno_audio_fft_magnitude(
    const int16_t *in_pcm,
    size_t n_fft,
    float *out_db
);

/* v12.0 #357 80 Hz biquad HPF + NLMS adaptive echo canceller */
XENO_KERNEL_API int xeno_audio_hpf_aec(
    const int16_t *mic_pcm,
    const int16_t *ref_pcm,
    size_t n,
    int16_t *out_pcm,
    uint32_t sample_rate
);

/* v12.0 #358 Bounded work-stealing tile job deque + XMT1 batch decoder */
typedef struct {
    uint32_t tile_x;
    uint32_t tile_y;
    uint32_t out_w;
    uint32_t out_h;
    uint32_t bpp;
    int32_t status;
} xeno_tile_job_t;

#define XENO_TILE_DEQUE_CAP 256u

typedef struct {
    xeno_tile_job_t items[XENO_TILE_DEQUE_CAP];
    uint32_t head;
    uint32_t tail;
    uint32_t count;
} xeno_tile_deque_t;

XENO_KERNEL_API int xeno_media_decode_tiles_deque(
    const uint8_t *xmt_src,
    size_t xmt_len,
    xeno_tile_job_t *jobs,
    size_t n_jobs,
    uint8_t *out_pixels,
    uint32_t out_w,
    uint32_t out_h,
    uint32_t bpp
);

#ifdef __cplusplus
}
#endif

#endif /* XENO_KERNELS_H */
