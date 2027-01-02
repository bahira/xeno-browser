#ifndef XENO_WV2_BRIDGE_H
#define XENO_WV2_BRIDGE_H

#include <stdint.h>
#include <wchar.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*xw2_env_cb)(void *ctx, void *env, int32_t hr);
typedef void (*xw2_tab_cb)(void *ctx, uint64_t tab_id, void *ctrl, void *wv, int32_t hr);
typedef void (*xw2_str_cb)(void *ctx, uint64_t tab_id, const uint8_t *utf8, size_t len);
typedef void (*xw2_block_cb)(void *ctx, uint64_t tab_id);
typedef void (*xw2_loading_cb)(void *ctx, uint64_t tab_id, int is_loading);
typedef void (*xw2_process_failed_cb)(void *ctx, uint64_t tab_id, int kind);
typedef void (*xw2_download_cb)(
    void *ctx,
    uint64_t tab_id,
    const uint8_t *uri_utf8,
    size_t uri_len,
    const uint8_t *path_utf8,
    size_t path_len
);
typedef void (*xw2_audio_cb)(void *ctx, uint64_t tab_id, int is_playing);
typedef int (*xw2_perm_cb)(
    void *ctx,
    uint64_t tab_id,
    const uint8_t *origin_utf8,
    size_t origin_len,
    int kind,
    int is_user_initiated
);

int xw2_init(void);
int xw2_create_env(const wchar_t *user_data_dir, xw2_env_cb cb, void *ctx);
int xw2_create_env_with_args(
    const wchar_t *user_data_dir,
    const wchar_t *browser_args,
    xw2_env_cb cb,
    void *ctx
);
int xw2_create_tab(
    void *env_ptr,
    void *hwnd_ptr,
    uint64_t tab_id,
    const wchar_t *initial_url,
    int x,
    int y,
    int w,
    int h,
    int visible,
    xw2_tab_cb on_ready,
    xw2_str_cb on_title,
    xw2_str_cb on_source,
    xw2_str_cb on_new_win,
    xw2_block_cb on_blocked,
    xw2_loading_cb on_loading,
    void *ctx
);
int xw2_create_tab_ex(
    void *env_ptr,
    void *hwnd_ptr,
    uint64_t tab_id,
    const wchar_t *initial_url,
    int x,
    int y,
    int w,
    int h,
    int visible,
    int in_private,
    xw2_tab_cb on_ready,
    xw2_str_cb on_title,
    xw2_str_cb on_source,
    xw2_str_cb on_new_win,
    xw2_block_cb on_blocked,
    xw2_loading_cb on_loading,
    xw2_process_failed_cb on_process_failed,
    xw2_download_cb on_download,
    xw2_audio_cb on_audio,
    xw2_str_cb on_status,
    xw2_perm_cb on_permission,
    xw2_str_cb on_favicon,
    void *ctx
);
void xw2_tab_set_bounds(void *ctrl_ptr, int x, int y, int w, int h);
void xw2_tab_set_visible(void *ctrl_ptr, int visible);
void xw2_tab_focus(void *ctrl_ptr);
void xw2_tab_set_zoom(void *ctrl_ptr, double zoom);
void xw2_tab_navigate(void *wv_ptr, const wchar_t *url);
void xw2_tab_navigate_html(void *wv_ptr, const wchar_t *html);
void xw2_tab_go_back(void *wv_ptr);
void xw2_tab_go_forward(void *wv_ptr);
void xw2_tab_nav_state(void *wv_ptr, int *can_back, int *can_fwd);
void xw2_tab_reload(void *wv_ptr);
void xw2_tab_stop(void *wv_ptr);
void xw2_tab_print(void *wv_ptr);
int xw2_tab_capture_png(void *wv_ptr, const wchar_t *path);
void xw2_tab_set_muted(void *wv_ptr, int muted);
void xw2_tab_is_playing_audio(void *wv_ptr, int *is_playing);
void xw2_tab_exec_script(void *wv_ptr, const wchar_t *js);
void xw2_tab_add_doc_script(void *wv_ptr, const wchar_t *js);
void xw2_tab_open_devtools(void *wv_ptr);
void xw2_tab_close(void *ctrl_ptr, void *wv_ptr);
void xw2_env_release(void *env_ptr);
void xw2_set_shield_paused(int paused);

#ifdef __cplusplus
}
#endif

#endif
