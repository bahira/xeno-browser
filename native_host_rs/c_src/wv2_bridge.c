/* =========================================================================
 * native_host_rs/c_src/wv2_bridge.c — Pure C99 COM bridge for Edge WebView2
 *
 * Dynamically loads WebView2Loader.dll, initializes COM STA, hosts multiple
 * tabs inside a shared CoreWebView2Environment, and wires targeted ad/tracker
 * filtering directly to statically linked C99 `xl_url_is_blocked` (0 IPC/GIL).
 * ========================================================================= */

#define CINTERFACE
#define COBJMACROS
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <objbase.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include "WebView2.h"
#include "xeno_kernels.h"
#include "wv2_bridge.h"

typedef HRESULT (STDAPICALLTYPE *create_env_fn)(
    PCWSTR browser_executable_folder,
    PCWSTR user_data_folder,
    ICoreWebView2EnvironmentOptions *env_options,
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *env_handler
);

typedef HRESULT (STDAPICALLTYPE *sh_create_stream_fn)(
    LPCWSTR psz_file,
    DWORD grf_mode,
    DWORD dw_attributes,
    BOOL f_create,
    IStream *pstm_template,
    IStream **ppstm
);

static HMODULE g_loader = NULL;
static create_env_fn g_create_env = NULL;
static HMODULE g_shlwapi = NULL;
static sh_create_stream_fn g_create_stream = NULL;
static volatile LONG g_shield_paused = 0;

static wchar_t *xw2_wcsdup(const wchar_t *src) {
    if (!src) return NULL;
    size_t len = wcslen(src);
    wchar_t *out = (wchar_t *)malloc((len + 1u) * sizeof(wchar_t));
    if (!out) return NULL;
    memcpy(out, src, (len + 1u) * sizeof(wchar_t));
    return out;
}

static wchar_t *xw2_cotask_dup(const wchar_t *src) {
    if (!src) return NULL;
    size_t len = wcslen(src);
    wchar_t *out = (wchar_t *)CoTaskMemAlloc((len + 1u) * sizeof(wchar_t));
    if (!out) return NULL;
    memcpy(out, src, (len + 1u) * sizeof(wchar_t));
    return out;
}

void xw2_set_shield_paused(int paused) {
    InterlockedExchange(&g_shield_paused, paused ? 1 : 0);
}

static const wchar_t *const XW2_AD_PATTERNS[] = {
    L"*://*.doubleclick.net/*",
    L"*://*.googlesyndication.com/*",
    L"*://*.googleadservices.com/*",
    L"*://*.googletagmanager.com/*",
    L"*://*.google-analytics.com/*",
    L"*://*.ads.twitter.com/*",
    L"*://*.ads-twitter.com/*",
    L"*://*.taboola.com/*",
    L"*://*.outbrain.com/*",
    L"*://*.criteo.com/*",
    L"*://*.amazon-adsystem.com/*",
    L"*://*/pagead/*",
    L"*://*/api/stats/ads*",
};

static int xw2_utf16_to_utf8(const wchar_t *w, char **out_buf, size_t *out_len) {
    *out_buf = NULL;
    *out_len = 0u;
    if (!w || w[0] == L'\0') return 1;
    int need = WideCharToMultiByte(CP_UTF8, 0, w, -1, NULL, 0, NULL, NULL);
    if (need <= 1) return 1;
    char *buf = (char *)malloc((size_t)need);
    if (!buf) return 0;
    int written = WideCharToMultiByte(CP_UTF8, 0, w, -1, buf, need, NULL, NULL);
    if (written <= 1) {
        free(buf);
        return 0;
    }
    *out_buf = buf;
    *out_len = (size_t)(written - 1);
    return 1;
}

static HMODULE xw2_try_load_loader(void) {
    wchar_t exe_dir[MAX_PATH];
    DWORD n = GetModuleFileNameW(NULL, exe_dir, MAX_PATH);
    if (n > 0u && n < MAX_PATH) {
        wchar_t *slash = NULL;
        for (wchar_t *p = exe_dir; *p != L'\0'; p++) {
            if (*p == L'\\' || *p == L'/') slash = p;
        }
        if (slash) {
            *slash = L'\0';
            const wchar_t *const rels[] = {
                L"%ls\\WebView2Loader.dll",
                L"%ls\\..\\..\\sdk\\WebView2Loader.dll",
                L"%ls\\..\\..\\..\\native_host_rs\\sdk\\WebView2Loader.dll",
            };
            wchar_t cand[MAX_PATH * 2];
            for (size_t i = 0u; i < sizeof(rels) / sizeof(rels[0]); i++) {
                if (_snwprintf(cand, sizeof(cand) / sizeof(cand[0]), rels[i], exe_dir) > 0) {
                    HMODULE m = LoadLibraryW(cand);
                    if (m) return m;
                }
            }
        }
    }
    HMODULE m = LoadLibraryW(L"native_host_rs\\sdk\\WebView2Loader.dll");
    if (m) return m;
    return LoadLibraryW(L"WebView2Loader.dll");
}

/* ---------------- Environment completed handler ---------------- */

typedef struct {
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler iface;
    LONG ref;
    xw2_env_cb cb;
    void *ctx;
} xw2_env_handler;

static HRESULT STDMETHODCALLTYPE env_qi(
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE env_addref(
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *self
) {
    xw2_env_handler *h = (xw2_env_handler *)self;
    return (ULONG)InterlockedIncrement(&h->ref);
}

static ULONG STDMETHODCALLTYPE env_release(
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *self
) {
    xw2_env_handler *h = (xw2_env_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE env_invoke(
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *self,
    HRESULT err,
    ICoreWebView2Environment *env
) {
    xw2_env_handler *h = (xw2_env_handler *)self;
    if (SUCCEEDED(err) && env) {
        ICoreWebView2Environment_AddRef(env);
    }
    if (h->cb) {
        h->cb(h->ctx, (SUCCEEDED(err) ? (void *)env : NULL), (int32_t)err);
    }
    return S_OK;
}

static ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandlerVtbl g_env_vtbl = {
    env_qi,
    env_addref,
    env_release,
    env_invoke,
};

/* ---------------- ICoreWebView2EnvironmentOptions minimal COM ---------------- */

typedef struct {
    ICoreWebView2EnvironmentOptions iface;
    LONG ref;
    wchar_t *additional_args;
    wchar_t *language;
    wchar_t *target_version;
    BOOL allow_sso;
} xw2_env_opts;

static HRESULT STDMETHODCALLTYPE eopts_qi(
    ICoreWebView2EnvironmentOptions *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown) || IsEqualIID(riid, &IID_ICoreWebView2EnvironmentOptions)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE eopts_addref(ICoreWebView2EnvironmentOptions *self) {
    return (ULONG)InterlockedIncrement(&((xw2_env_opts *)self)->ref);
}

static ULONG STDMETHODCALLTYPE eopts_release(ICoreWebView2EnvironmentOptions *self) {
    xw2_env_opts *o = (xw2_env_opts *)self;
    LONG r = InterlockedDecrement(&o->ref);
    if (r == 0) {
        free(o->additional_args);
        free(o->language);
        free(o->target_version);
        free(o);
    }
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE eopts_get_args(
    ICoreWebView2EnvironmentOptions *self,
    LPWSTR *value
) {
    if (!value) return E_POINTER;
    xw2_env_opts *o = (xw2_env_opts *)self;
    *value = o->additional_args ? xw2_cotask_dup(o->additional_args) : NULL;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE eopts_put_args(
    ICoreWebView2EnvironmentOptions *self,
    LPCWSTR value
) {
    xw2_env_opts *o = (xw2_env_opts *)self;
    free(o->additional_args);
    o->additional_args = (value && value[0] != L'\0') ? xw2_wcsdup(value) : NULL;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE eopts_get_lang(
    ICoreWebView2EnvironmentOptions *self,
    LPWSTR *value
) {
    if (!value) return E_POINTER;
    xw2_env_opts *o = (xw2_env_opts *)self;
    *value = o->language ? xw2_cotask_dup(o->language) : NULL;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE eopts_put_lang(
    ICoreWebView2EnvironmentOptions *self,
    LPCWSTR value
) {
    xw2_env_opts *o = (xw2_env_opts *)self;
    free(o->language);
    o->language = (value && value[0] != L'\0') ? xw2_wcsdup(value) : NULL;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE eopts_get_ver(
    ICoreWebView2EnvironmentOptions *self,
    LPWSTR *value
) {
    if (!value) return E_POINTER;
    xw2_env_opts *o = (xw2_env_opts *)self;
    *value = o->target_version ? xw2_cotask_dup(o->target_version) : NULL;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE eopts_put_ver(
    ICoreWebView2EnvironmentOptions *self,
    LPCWSTR value
) {
    xw2_env_opts *o = (xw2_env_opts *)self;
    free(o->target_version);
    o->target_version = (value && value[0] != L'\0') ? xw2_wcsdup(value) : NULL;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE eopts_get_sso(
    ICoreWebView2EnvironmentOptions *self,
    BOOL *allow
) {
    if (!allow) return E_POINTER;
    *allow = ((xw2_env_opts *)self)->allow_sso;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE eopts_put_sso(
    ICoreWebView2EnvironmentOptions *self,
    BOOL allow
) {
    ((xw2_env_opts *)self)->allow_sso = allow ? TRUE : FALSE;
    return S_OK;
}

static ICoreWebView2EnvironmentOptionsVtbl g_env_opts_vtbl = {
    eopts_qi,
    eopts_addref,
    eopts_release,
    eopts_get_args,
    eopts_put_args,
    eopts_get_lang,
    eopts_put_lang,
    eopts_get_ver,
    eopts_put_ver,
    eopts_get_sso,
    eopts_put_sso,
};

/* ---------------- CapturePreview completed handler ---------------- */

typedef struct {
    ICoreWebView2CapturePreviewCompletedHandler iface;
    LONG ref;
    IStream *stream;
} xw2_cap_handler;

static HRESULT STDMETHODCALLTYPE cap_qi(
    ICoreWebView2CapturePreviewCompletedHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE cap_addref(ICoreWebView2CapturePreviewCompletedHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_cap_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE cap_release(ICoreWebView2CapturePreviewCompletedHandler *self) {
    xw2_cap_handler *h = (xw2_cap_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) {
        if (h->stream) h->stream->lpVtbl->Release(h->stream);
        free(h);
    }
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE cap_invoke(
    ICoreWebView2CapturePreviewCompletedHandler *self,
    HRESULT error_code
) {
    (void)error_code;
    xw2_cap_handler *h = (xw2_cap_handler *)self;
    if (h->stream) {
        h->stream->lpVtbl->Commit(h->stream, STGC_DEFAULT);
        h->stream->lpVtbl->Release(h->stream);
        h->stream = NULL;
    }
    return S_OK;
}

static ICoreWebView2CapturePreviewCompletedHandlerVtbl g_cap_vtbl = {
    cap_qi, cap_addref, cap_release, cap_invoke,
};

/* ---------------- Shared tab event handlers ---------------- */

typedef struct {
    void *ctx;
    uint64_t tab_id;
    ICoreWebView2Environment *env;
    xw2_str_cb on_title;
    xw2_str_cb on_source;
    xw2_str_cb on_new_win;
    xw2_block_cb on_blocked;
    xw2_loading_cb on_loading;
    xw2_process_failed_cb on_process_failed;
    xw2_download_cb on_download;
    xw2_audio_cb on_audio;
    xw2_str_cb on_status;
    xw2_perm_cb on_permission;
    xw2_str_cb on_favicon;
} xw2_tab_sink;

typedef struct {
    ICoreWebView2DocumentTitleChangedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_title_handler;

static HRESULT STDMETHODCALLTYPE title_qi(
    ICoreWebView2DocumentTitleChangedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE title_addref(ICoreWebView2DocumentTitleChangedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_title_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE title_release(ICoreWebView2DocumentTitleChangedEventHandler *self) {
    xw2_title_handler *h = (xw2_title_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE title_invoke(
    ICoreWebView2DocumentTitleChangedEventHandler *self,
    ICoreWebView2 *sender,
    IUnknown *args
) {
    (void)args;
    xw2_title_handler *h = (xw2_title_handler *)self;
    if (!sender || !h->sink.on_title) return S_OK;
    LPWSTR wtitle = NULL;
    if (SUCCEEDED(ICoreWebView2_get_DocumentTitle(sender, &wtitle)) && wtitle) {
        char *u8 = NULL;
        size_t len = 0u;
        if (xw2_utf16_to_utf8(wtitle, &u8, &len) && u8) {
            h->sink.on_title(h->sink.ctx, h->sink.tab_id, (const uint8_t *)u8, len);
            free(u8);
        }
        CoTaskMemFree(wtitle);
    }
    return S_OK;
}

static ICoreWebView2DocumentTitleChangedEventHandlerVtbl g_title_vtbl = {
    title_qi, title_addref, title_release, title_invoke,
};

typedef struct {
    ICoreWebView2SourceChangedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_source_handler;

static HRESULT STDMETHODCALLTYPE src_qi(
    ICoreWebView2SourceChangedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE src_addref(ICoreWebView2SourceChangedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_source_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE src_release(ICoreWebView2SourceChangedEventHandler *self) {
    xw2_source_handler *h = (xw2_source_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE src_invoke(
    ICoreWebView2SourceChangedEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2SourceChangedEventArgs *args
) {
    (void)args;
    xw2_source_handler *h = (xw2_source_handler *)self;
    if (!sender || !h->sink.on_source) return S_OK;
    LPWSTR wuri = NULL;
    if (SUCCEEDED(ICoreWebView2_get_Source(sender, &wuri)) && wuri) {
        char *u8 = NULL;
        size_t len = 0u;
        if (xw2_utf16_to_utf8(wuri, &u8, &len) && u8) {
            h->sink.on_source(h->sink.ctx, h->sink.tab_id, (const uint8_t *)u8, len);
            free(u8);
        }
        CoTaskMemFree(wuri);
    }
    return S_OK;
}

static ICoreWebView2SourceChangedEventHandlerVtbl g_source_vtbl = {
    src_qi, src_addref, src_release, src_invoke,
};

typedef struct {
    ICoreWebView2NewWindowRequestedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_newwin_handler;

static HRESULT STDMETHODCALLTYPE nw_qi(
    ICoreWebView2NewWindowRequestedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE nw_addref(ICoreWebView2NewWindowRequestedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_newwin_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE nw_release(ICoreWebView2NewWindowRequestedEventHandler *self) {
    xw2_newwin_handler *h = (xw2_newwin_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE nw_invoke(
    ICoreWebView2NewWindowRequestedEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2NewWindowRequestedEventArgs *args
) {
    (void)sender;
    xw2_newwin_handler *h = (xw2_newwin_handler *)self;
    if (!args) return S_OK;
    LPWSTR wuri = NULL;
    if (SUCCEEDED(ICoreWebView2NewWindowRequestedEventArgs_get_Uri(args, &wuri)) && wuri) {
        ICoreWebView2NewWindowRequestedEventArgs_put_Handled(args, TRUE);
        char *u8 = NULL;
        size_t len = 0u;
        if (h->sink.on_new_win && xw2_utf16_to_utf8(wuri, &u8, &len) && u8) {
            h->sink.on_new_win(h->sink.ctx, h->sink.tab_id, (const uint8_t *)u8, len);
            free(u8);
        }
        CoTaskMemFree(wuri);
    }
    return S_OK;
}

static ICoreWebView2NewWindowRequestedEventHandlerVtbl g_newwin_vtbl = {
    nw_qi, nw_addref, nw_release, nw_invoke,
};

typedef struct {
    ICoreWebView2WebResourceRequestedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_shield_handler;

static HRESULT STDMETHODCALLTYPE sh_qi(
    ICoreWebView2WebResourceRequestedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE sh_addref(ICoreWebView2WebResourceRequestedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_shield_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE sh_release(ICoreWebView2WebResourceRequestedEventHandler *self) {
    xw2_shield_handler *h = (xw2_shield_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) {
        if (h->sink.env) ICoreWebView2Environment_Release(h->sink.env);
        free(h);
    }
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE sh_invoke(
    ICoreWebView2WebResourceRequestedEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2WebResourceRequestedEventArgs *args
) {
    (void)sender;
    xw2_shield_handler *h = (xw2_shield_handler *)self;
    if (!args || !h->sink.env) return S_OK;
    if (InterlockedCompareExchange(&g_shield_paused, 0, 0) != 0) return S_OK;
    ICoreWebView2WebResourceRequest *req = NULL;
    if (FAILED(ICoreWebView2WebResourceRequestedEventArgs_get_Request(args, &req)) || !req) {
        return S_OK;
    }
    LPWSTR wuri = NULL;
    if (SUCCEEDED(ICoreWebView2WebResourceRequest_get_Uri(req, &wuri)) && wuri) {
        char *u8 = NULL;
        size_t len = 0u;
        if (xw2_utf16_to_utf8(wuri, &u8, &len) && u8) {
            if (xl_url_is_blocked((const uint8_t *)u8, len) == 1) {
                ICoreWebView2WebResourceResponse *resp = NULL;
                if (SUCCEEDED(ICoreWebView2Environment_CreateWebResourceResponse(
                        h->sink.env, NULL, 403, L"Blocked by XENO C99 Shield", L"", &resp)) &&
                    resp) {
                    ICoreWebView2WebResourceRequestedEventArgs_put_Response(args, resp);
                    ICoreWebView2WebResourceResponse_Release(resp);
                    if (h->sink.on_blocked) {
                        h->sink.on_blocked(h->sink.ctx, h->sink.tab_id);
                    }
                }
            }
            free(u8);
        }
        CoTaskMemFree(wuri);
    }
    ICoreWebView2WebResourceRequest_Release(req);
    return S_OK;
}

static ICoreWebView2WebResourceRequestedEventHandlerVtbl g_shield_vtbl = {
    sh_qi, sh_addref, sh_release, sh_invoke,
};

/* ---------------- NavigationStarting / NavigationCompleted handlers ---------------- */

typedef struct {
    ICoreWebView2NavigationStartingEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_nav_start_handler;

static HRESULT STDMETHODCALLTYPE ns_qi(
    ICoreWebView2NavigationStartingEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE ns_addref(ICoreWebView2NavigationStartingEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_nav_start_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE ns_release(ICoreWebView2NavigationStartingEventHandler *self) {
    xw2_nav_start_handler *h = (xw2_nav_start_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE ns_invoke(
    ICoreWebView2NavigationStartingEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2NavigationStartingEventArgs *args
) {
    (void)sender;
    (void)args;
    xw2_nav_start_handler *h = (xw2_nav_start_handler *)self;
    if (h->sink.on_loading) {
        h->sink.on_loading(h->sink.ctx, h->sink.tab_id, 1);
    }
    return S_OK;
}

static ICoreWebView2NavigationStartingEventHandlerVtbl g_nav_start_vtbl = {
    ns_qi, ns_addref, ns_release, ns_invoke,
};

typedef struct {
    ICoreWebView2NavigationCompletedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_nav_done_handler;

static HRESULT STDMETHODCALLTYPE nd_qi(
    ICoreWebView2NavigationCompletedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE nd_addref(ICoreWebView2NavigationCompletedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_nav_done_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE nd_release(ICoreWebView2NavigationCompletedEventHandler *self) {
    xw2_nav_done_handler *h = (xw2_nav_done_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE nd_invoke(
    ICoreWebView2NavigationCompletedEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2NavigationCompletedEventArgs *args
) {
    (void)sender;
    (void)args;
    xw2_nav_done_handler *h = (xw2_nav_done_handler *)self;
    if (h->sink.on_loading) {
        h->sink.on_loading(h->sink.ctx, h->sink.tab_id, 0);
    }
    return S_OK;
}

static ICoreWebView2NavigationCompletedEventHandlerVtbl g_nav_done_vtbl = {
    nd_qi, nd_addref, nd_release, nd_invoke,
};

/* ---------------- ProcessFailed handler ---------------- */

typedef struct {
    ICoreWebView2ProcessFailedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_pf_handler;

static HRESULT STDMETHODCALLTYPE pf_qi(
    ICoreWebView2ProcessFailedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE pf_addref(ICoreWebView2ProcessFailedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_pf_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE pf_release(ICoreWebView2ProcessFailedEventHandler *self) {
    xw2_pf_handler *h = (xw2_pf_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE pf_invoke(
    ICoreWebView2ProcessFailedEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2ProcessFailedEventArgs *args
) {
    (void)sender;
    xw2_pf_handler *h = (xw2_pf_handler *)self;
    if (!h->sink.on_process_failed) return S_OK;
    COREWEBVIEW2_PROCESS_FAILED_KIND kind = COREWEBVIEW2_PROCESS_FAILED_KIND_UNKNOWN_PROCESS_EXITED;
    if (args) {
        ICoreWebView2ProcessFailedEventArgs_get_ProcessFailedKind(args, &kind);
    }
    h->sink.on_process_failed(h->sink.ctx, h->sink.tab_id, (int)kind);
    return S_OK;
}

static ICoreWebView2ProcessFailedEventHandlerVtbl g_pf_vtbl = {
    pf_qi, pf_addref, pf_release, pf_invoke,
};

/* ---------------- DownloadStarting handler ---------------- */

typedef struct {
    ICoreWebView2DownloadStartingEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_dl_handler;

static HRESULT STDMETHODCALLTYPE dl_qi(
    ICoreWebView2DownloadStartingEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE dl_addref(ICoreWebView2DownloadStartingEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_dl_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE dl_release(ICoreWebView2DownloadStartingEventHandler *self) {
    xw2_dl_handler *h = (xw2_dl_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE dl_invoke(
    ICoreWebView2DownloadStartingEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2DownloadStartingEventArgs *args
) {
    (void)sender;
    xw2_dl_handler *h = (xw2_dl_handler *)self;
    if (!args || !h->sink.on_download) return S_OK;

    char *uri_u8 = NULL;
    size_t uri_len = 0u;
    char *path_u8 = NULL;
    size_t path_len = 0u;

    ICoreWebView2DownloadOperation *op = NULL;
    if (SUCCEEDED(ICoreWebView2DownloadStartingEventArgs_get_DownloadOperation(args, &op)) && op) {
        LPWSTR wuri = NULL;
        if (SUCCEEDED(ICoreWebView2DownloadOperation_get_Uri(op, &wuri)) && wuri) {
            (void)xw2_utf16_to_utf8(wuri, &uri_u8, &uri_len);
            CoTaskMemFree(wuri);
        }
        ICoreWebView2DownloadOperation_Release(op);
    }

    LPWSTR wpath = NULL;
    if (SUCCEEDED(ICoreWebView2DownloadStartingEventArgs_get_ResultFilePath(args, &wpath)) && wpath) {
        (void)xw2_utf16_to_utf8(wpath, &path_u8, &path_len);
        CoTaskMemFree(wpath);
    }

    h->sink.on_download(
        h->sink.ctx,
        h->sink.tab_id,
        (const uint8_t *)(uri_u8 ? uri_u8 : ""),
        uri_u8 ? uri_len : 0u,
        (const uint8_t *)(path_u8 ? path_u8 : ""),
        path_u8 ? path_len : 0u
    );
    free(uri_u8);
    free(path_u8);
    return S_OK;
}

static ICoreWebView2DownloadStartingEventHandlerVtbl g_dl_vtbl = {
    dl_qi, dl_addref, dl_release, dl_invoke,
};

/* ---------------- IsDocumentPlayingAudioChanged handler ---------------- */

typedef struct {
    ICoreWebView2IsDocumentPlayingAudioChangedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_audio_handler;

static HRESULT STDMETHODCALLTYPE aud_qi(
    ICoreWebView2IsDocumentPlayingAudioChangedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE aud_addref(ICoreWebView2IsDocumentPlayingAudioChangedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_audio_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE aud_release(ICoreWebView2IsDocumentPlayingAudioChangedEventHandler *self) {
    xw2_audio_handler *h = (xw2_audio_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE aud_invoke(
    ICoreWebView2IsDocumentPlayingAudioChangedEventHandler *self,
    ICoreWebView2 *sender,
    IUnknown *args
) {
    (void)args;
    xw2_audio_handler *h = (xw2_audio_handler *)self;
    if (!sender || !h->sink.on_audio) return S_OK;
    ICoreWebView2_8 *wv8 = NULL;
    if (SUCCEEDED(ICoreWebView2_QueryInterface(sender, &IID_ICoreWebView2_8, (void **)&wv8)) && wv8) {
        BOOL playing = FALSE;
        if (SUCCEEDED(ICoreWebView2_8_get_IsDocumentPlayingAudio(wv8, &playing))) {
            h->sink.on_audio(h->sink.ctx, h->sink.tab_id, playing ? 1 : 0);
        }
        ICoreWebView2_8_Release(wv8);
    }
    return S_OK;
}

static ICoreWebView2IsDocumentPlayingAudioChangedEventHandlerVtbl g_audio_vtbl = {
    aud_qi, aud_addref, aud_release, aud_invoke,
};

/* ---------------- StatusBarTextChanged handler ---------------- */

typedef struct {
    ICoreWebView2StatusBarTextChangedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_status_handler;

static HRESULT STDMETHODCALLTYPE st_qi(
    ICoreWebView2StatusBarTextChangedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE st_addref(ICoreWebView2StatusBarTextChangedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_status_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE st_release(ICoreWebView2StatusBarTextChangedEventHandler *self) {
    xw2_status_handler *h = (xw2_status_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE st_invoke(
    ICoreWebView2StatusBarTextChangedEventHandler *self,
    ICoreWebView2 *sender,
    IUnknown *args
) {
    (void)args;
    xw2_status_handler *h = (xw2_status_handler *)self;
    if (!sender || !h->sink.on_status) return S_OK;
    ICoreWebView2_12 *wv12 = NULL;
    if (SUCCEEDED(ICoreWebView2_QueryInterface(sender, &IID_ICoreWebView2_12, (void **)&wv12)) && wv12) {
        LPWSTR wtxt = NULL;
        if (SUCCEEDED(ICoreWebView2_12_get_StatusBarText(wv12, &wtxt))) {
            char *u8 = NULL;
            size_t len = 0u;
            if (wtxt && wtxt[0] != L'\0' && xw2_utf16_to_utf8(wtxt, &u8, &len) && u8) {
                h->sink.on_status(h->sink.ctx, h->sink.tab_id, (const uint8_t *)u8, len);
                free(u8);
            } else {
                h->sink.on_status(h->sink.ctx, h->sink.tab_id, (const uint8_t *)"", 0u);
            }
            if (wtxt) CoTaskMemFree(wtxt);
        }
        ICoreWebView2_12_Release(wv12);
    }
    return S_OK;
}

static ICoreWebView2StatusBarTextChangedEventHandlerVtbl g_status_vtbl = {
    st_qi, st_addref, st_release, st_invoke,
};

/* ---------------- PermissionRequested handler ---------------- */

typedef struct {
    ICoreWebView2PermissionRequestedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_perm_handler;

static HRESULT STDMETHODCALLTYPE perm_qi(
    ICoreWebView2PermissionRequestedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE perm_addref(ICoreWebView2PermissionRequestedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_perm_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE perm_release(ICoreWebView2PermissionRequestedEventHandler *self) {
    xw2_perm_handler *h = (xw2_perm_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE perm_invoke(
    ICoreWebView2PermissionRequestedEventHandler *self,
    ICoreWebView2 *sender,
    ICoreWebView2PermissionRequestedEventArgs *args
) {
    (void)sender;
    xw2_perm_handler *h = (xw2_perm_handler *)self;
    if (!args || !h->sink.on_permission) {
        if (args) {
            ICoreWebView2PermissionRequestedEventArgs_put_State(
                args, COREWEBVIEW2_PERMISSION_STATE_DENY);
        }
        return S_OK;
    }

    COREWEBVIEW2_PERMISSION_KIND kind = COREWEBVIEW2_PERMISSION_KIND_UNKNOWN_PERMISSION;
    BOOL user_init = FALSE;
    LPWSTR wuri = NULL;
    (void)ICoreWebView2PermissionRequestedEventArgs_get_PermissionKind(args, &kind);
    (void)ICoreWebView2PermissionRequestedEventArgs_get_IsUserInitiated(args, &user_init);

    int decision = 2; /* Safe default: deny on error/unknown */
    if (SUCCEEDED(ICoreWebView2PermissionRequestedEventArgs_get_Uri(args, &wuri)) && wuri) {
        char *u8 = NULL;
        size_t len = 0u;
        if (xw2_utf16_to_utf8(wuri, &u8, &len) && u8) {
            decision = h->sink.on_permission(
                h->sink.ctx,
                h->sink.tab_id,
                (const uint8_t *)u8,
                len,
                (int)kind,
                user_init ? 1 : 0
            );
            free(u8);
        }
        CoTaskMemFree(wuri);
    }

    COREWEBVIEW2_PERMISSION_STATE state = COREWEBVIEW2_PERMISSION_STATE_DENY;
    if (decision == 1) {
        state = COREWEBVIEW2_PERMISSION_STATE_ALLOW;
    } else if (decision == 0) {
        state = COREWEBVIEW2_PERMISSION_STATE_DEFAULT;
    }
    (void)ICoreWebView2PermissionRequestedEventArgs_put_State(args, state);
    return S_OK;
}

static ICoreWebView2PermissionRequestedEventHandlerVtbl g_perm_vtbl = {
    perm_qi, perm_addref, perm_release, perm_invoke,
};

/* ---------------- FaviconChanged handler (ICoreWebView2_15) ---------------- */

typedef struct {
    ICoreWebView2FaviconChangedEventHandler iface;
    LONG ref;
    xw2_tab_sink sink;
} xw2_favicon_handler;

static HRESULT STDMETHODCALLTYPE fav_qi(
    ICoreWebView2FaviconChangedEventHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE fav_addref(ICoreWebView2FaviconChangedEventHandler *self) {
    return (ULONG)InterlockedIncrement(&((xw2_favicon_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE fav_release(ICoreWebView2FaviconChangedEventHandler *self) {
    xw2_favicon_handler *h = (xw2_favicon_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) free(h);
    return (ULONG)r;
}

static void xw2_emit_favicon_uri(ICoreWebView2_15 *wv15, const xw2_tab_sink *sink) {
    if (!wv15 || !sink || !sink->on_favicon) return;
    LPWSTR wuri = NULL;
    if (SUCCEEDED(ICoreWebView2_15_get_FaviconUri(wv15, &wuri))) {
        char *u8 = NULL;
        size_t len = 0u;
        if (wuri && wuri[0] != L'\0' && xw2_utf16_to_utf8(wuri, &u8, &len) && u8) {
            sink->on_favicon(sink->ctx, sink->tab_id, (const uint8_t *)u8, len);
            free(u8);
        } else {
            sink->on_favicon(sink->ctx, sink->tab_id, (const uint8_t *)"", 0u);
        }
        if (wuri) CoTaskMemFree(wuri);
    }
}

static HRESULT STDMETHODCALLTYPE fav_invoke(
    ICoreWebView2FaviconChangedEventHandler *self,
    ICoreWebView2 *sender,
    IUnknown *args
) {
    (void)args;
    xw2_favicon_handler *h = (xw2_favicon_handler *)self;
    if (!sender || !h->sink.on_favicon) return S_OK;
    ICoreWebView2_15 *wv15 = NULL;
    if (SUCCEEDED(ICoreWebView2_QueryInterface(sender, &IID_ICoreWebView2_15, (void **)&wv15)) && wv15) {
        xw2_emit_favicon_uri(wv15, &h->sink);
        ICoreWebView2_15_Release(wv15);
    }
    return S_OK;
}

static ICoreWebView2FaviconChangedEventHandlerVtbl g_favicon_vtbl = {
    fav_qi, fav_addref, fav_release, fav_invoke,
};

/* ---------------- Controller completed handler ---------------- */

typedef struct {
    ICoreWebView2CreateCoreWebView2ControllerCompletedHandler iface;
    LONG ref;
    xw2_tab_sink sink;
    RECT bounds;
    int visible;
    wchar_t *initial_url;
    xw2_tab_cb on_ready;
} xw2_ctrl_handler;

static HRESULT STDMETHODCALLTYPE ctrl_qi(
    ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *self,
    REFIID riid,
    void **ppv
) {
    if (!ppv) return E_POINTER;
    *ppv = NULL;
    if (IsEqualIID(riid, &IID_IUnknown)) {
        *ppv = self;
        self->lpVtbl->AddRef(self);
        return S_OK;
    }
    return E_NOINTERFACE;
}

static ULONG STDMETHODCALLTYPE ctrl_addref(
    ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *self
) {
    return (ULONG)InterlockedIncrement(&((xw2_ctrl_handler *)self)->ref);
}

static ULONG STDMETHODCALLTYPE ctrl_release(
    ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *self
) {
    xw2_ctrl_handler *h = (xw2_ctrl_handler *)self;
    LONG r = InterlockedDecrement(&h->ref);
    if (r == 0) {
        if (h->sink.env) ICoreWebView2Environment_Release(h->sink.env);
        free(h->initial_url);
        free(h);
    }
    return (ULONG)r;
}

static HRESULT STDMETHODCALLTYPE ctrl_invoke(
    ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *self,
    HRESULT err,
    ICoreWebView2Controller *ctrl
) {
    xw2_ctrl_handler *h = (xw2_ctrl_handler *)self;
    if (FAILED(err) || !ctrl) {
        if (h->on_ready) h->on_ready(h->sink.ctx, h->sink.tab_id, NULL, NULL, (int32_t)err);
        return S_OK;
    }
    ICoreWebView2Controller_AddRef(ctrl);
    ICoreWebView2Controller_put_Bounds(ctrl, h->bounds);
    ICoreWebView2Controller_put_IsVisible(ctrl, h->visible ? TRUE : FALSE);

    ICoreWebView2 *wv = NULL;
    if (SUCCEEDED(ICoreWebView2Controller_get_CoreWebView2(ctrl, &wv)) && wv) {
        EventRegistrationToken tok;

        xw2_title_handler *th = (xw2_title_handler *)calloc(1, sizeof(*th));
        if (th) {
            th->iface.lpVtbl = &g_title_vtbl;
            th->ref = 1;
            th->sink = h->sink;
            ICoreWebView2_add_DocumentTitleChanged(wv, &th->iface, &tok);
            th->iface.lpVtbl->Release(&th->iface);
        }

        xw2_source_handler *sh = (xw2_source_handler *)calloc(1, sizeof(*sh));
        if (sh) {
            sh->iface.lpVtbl = &g_source_vtbl;
            sh->ref = 1;
            sh->sink = h->sink;
            ICoreWebView2_add_SourceChanged(wv, &sh->iface, &tok);
            sh->iface.lpVtbl->Release(&sh->iface);
        }

        xw2_nav_start_handler *nsh = (xw2_nav_start_handler *)calloc(1, sizeof(*nsh));
        if (nsh) {
            nsh->iface.lpVtbl = &g_nav_start_vtbl;
            nsh->ref = 1;
            nsh->sink = h->sink;
            ICoreWebView2_add_NavigationStarting(wv, &nsh->iface, &tok);
            nsh->iface.lpVtbl->Release(&nsh->iface);
        }

        xw2_nav_done_handler *ndh = (xw2_nav_done_handler *)calloc(1, sizeof(*ndh));
        if (ndh) {
            ndh->iface.lpVtbl = &g_nav_done_vtbl;
            ndh->ref = 1;
            ndh->sink = h->sink;
            ICoreWebView2_add_NavigationCompleted(wv, &ndh->iface, &tok);
            ndh->iface.lpVtbl->Release(&ndh->iface);
        }

        xw2_newwin_handler *nwh = (xw2_newwin_handler *)calloc(1, sizeof(*nwh));
        if (nwh) {
            nwh->iface.lpVtbl = &g_newwin_vtbl;
            nwh->ref = 1;
            nwh->sink = h->sink;
            ICoreWebView2_add_NewWindowRequested(wv, &nwh->iface, &tok);
            nwh->iface.lpVtbl->Release(&nwh->iface);
        }

        if (h->sink.on_process_failed) {
            xw2_pf_handler *pfh = (xw2_pf_handler *)calloc(1, sizeof(*pfh));
            if (pfh) {
                pfh->iface.lpVtbl = &g_pf_vtbl;
                pfh->ref = 1;
                pfh->sink = h->sink;
                ICoreWebView2_add_ProcessFailed(wv, &pfh->iface, &tok);
                pfh->iface.lpVtbl->Release(&pfh->iface);
            }
        }

        if (h->sink.on_download) {
            ICoreWebView2_4 *wv4 = NULL;
            if (SUCCEEDED(ICoreWebView2_QueryInterface(wv, &IID_ICoreWebView2_4, (void **)&wv4)) && wv4) {
                xw2_dl_handler *dlh = (xw2_dl_handler *)calloc(1, sizeof(*dlh));
                if (dlh) {
                    dlh->iface.lpVtbl = &g_dl_vtbl;
                    dlh->ref = 1;
                    dlh->sink = h->sink;
                    ICoreWebView2_4_add_DownloadStarting(wv4, &dlh->iface, &tok);
                    dlh->iface.lpVtbl->Release(&dlh->iface);
                }
                ICoreWebView2_4_Release(wv4);
            }
        }

        if (h->sink.on_audio) {
            ICoreWebView2_8 *wv8 = NULL;
            if (SUCCEEDED(ICoreWebView2_QueryInterface(wv, &IID_ICoreWebView2_8, (void **)&wv8)) && wv8) {
                xw2_audio_handler *ah = (xw2_audio_handler *)calloc(1, sizeof(*ah));
                if (ah) {
                    ah->iface.lpVtbl = &g_audio_vtbl;
                    ah->ref = 1;
                    ah->sink = h->sink;
                    ICoreWebView2_8_add_IsDocumentPlayingAudioChanged(wv8, &ah->iface, &tok);
                    ah->iface.lpVtbl->Release(&ah->iface);
                }
                ICoreWebView2_8_Release(wv8);
            }
        }

        if (h->sink.on_status) {
            ICoreWebView2_12 *wv12 = NULL;
            if (SUCCEEDED(ICoreWebView2_QueryInterface(wv, &IID_ICoreWebView2_12, (void **)&wv12)) && wv12) {
                xw2_status_handler *sth = (xw2_status_handler *)calloc(1, sizeof(*sth));
                if (sth) {
                    sth->iface.lpVtbl = &g_status_vtbl;
                    sth->ref = 1;
                    sth->sink = h->sink;
                    ICoreWebView2_12_add_StatusBarTextChanged(wv12, &sth->iface, &tok);
                    sth->iface.lpVtbl->Release(&sth->iface);
                }
                ICoreWebView2_12_Release(wv12);
            }
        }

        if (h->sink.on_permission) {
            xw2_perm_handler *pmh = (xw2_perm_handler *)calloc(1, sizeof(*pmh));
            if (pmh) {
                pmh->iface.lpVtbl = &g_perm_vtbl;
                pmh->ref = 1;
                pmh->sink = h->sink;
                ICoreWebView2_add_PermissionRequested(wv, &pmh->iface, &tok);
                pmh->iface.lpVtbl->Release(&pmh->iface);
            }
        }

        if (h->sink.on_favicon) {
            ICoreWebView2_15 *wv15 = NULL;
            if (SUCCEEDED(ICoreWebView2_QueryInterface(wv, &IID_ICoreWebView2_15, (void **)&wv15)) && wv15) {
                xw2_favicon_handler *fh = (xw2_favicon_handler *)calloc(1, sizeof(*fh));
                if (fh) {
                    fh->iface.lpVtbl = &g_favicon_vtbl;
                    fh->ref = 1;
                    fh->sink = h->sink;
                    ICoreWebView2_15_add_FaviconChanged(wv15, &fh->iface, &tok);
                    fh->iface.lpVtbl->Release(&fh->iface);
                }
                xw2_emit_favicon_uri(wv15, &h->sink);
                ICoreWebView2_15_Release(wv15);
            }
        }

        for (size_t i = 0u; i < sizeof(XW2_AD_PATTERNS) / sizeof(XW2_AD_PATTERNS[0]); i++) {
            ICoreWebView2_AddWebResourceRequestedFilter(
                wv, XW2_AD_PATTERNS[i], COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL);
        }
        xw2_shield_handler *adh = (xw2_shield_handler *)calloc(1, sizeof(*adh));
        if (adh) {
            adh->iface.lpVtbl = &g_shield_vtbl;
            adh->ref = 1;
            adh->sink = h->sink;
            if (adh->sink.env) ICoreWebView2Environment_AddRef(adh->sink.env);
            ICoreWebView2_add_WebResourceRequested(wv, &adh->iface, &tok);
            adh->iface.lpVtbl->Release(&adh->iface);
        }

        if (h->initial_url && h->initial_url[0] != L'\0') {
            ICoreWebView2_Navigate(wv, h->initial_url);
        }
    }

    if (h->on_ready) {
        h->on_ready(h->sink.ctx, h->sink.tab_id, (void *)ctrl, (void *)wv, (int32_t)err);
    }
    return S_OK;
}

static ICoreWebView2CreateCoreWebView2ControllerCompletedHandlerVtbl g_ctrl_vtbl = {
    ctrl_qi, ctrl_addref, ctrl_release, ctrl_invoke,
};

/* ---------------- Public C API ---------------- */

int xw2_init(void) {
    OleInitialize(NULL);
    if (!g_loader) {
        g_loader = xw2_try_load_loader();
        if (!g_loader) return -1;
    }
    if (!g_create_env) {
        FARPROC p = GetProcAddress(g_loader, "CreateCoreWebView2EnvironmentWithOptions");
        if (!p) return -2;
        memcpy(&g_create_env, &p, sizeof(g_create_env));
    }
    return 0;
}

int xw2_create_env_with_args(
    const wchar_t *user_data_dir,
    const wchar_t *browser_args,
    xw2_env_cb cb,
    void *ctx
) {
    if (!g_create_env) {
        int rc = xw2_init();
        if (rc != 0) return rc;
    }
    xw2_env_handler *h = (xw2_env_handler *)calloc(1, sizeof(*h));
    if (!h) return -3;
    h->iface.lpVtbl = &g_env_vtbl;
    h->ref = 1;
    h->cb = cb;
    h->ctx = ctx;

    xw2_env_opts *opts = NULL;
    if (browser_args && browser_args[0] != L'\0') {
        opts = (xw2_env_opts *)calloc(1, sizeof(*opts));
        if (!opts) {
            h->iface.lpVtbl->Release(&h->iface);
            return -4;
        }
        opts->iface.lpVtbl = &g_env_opts_vtbl;
        opts->ref = 1;
        opts->additional_args = xw2_wcsdup(browser_args);
        opts->language = NULL;
        opts->target_version = NULL;
        opts->allow_sso = FALSE;
    }

    HRESULT hr = g_create_env(
        NULL,
        user_data_dir,
        opts ? &opts->iface : NULL,
        &h->iface
    );
    if (opts) {
        opts->iface.lpVtbl->Release(&opts->iface);
    }
    h->iface.lpVtbl->Release(&h->iface);
    return SUCCEEDED(hr) ? 0 : (int)hr;
}

int xw2_create_env(const wchar_t *user_data_dir, xw2_env_cb cb, void *ctx) {
    return xw2_create_env_with_args(user_data_dir, NULL, cb, ctx);
}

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
) {
    if (!env_ptr || !hwnd_ptr) return -1;
    ICoreWebView2Environment *env = (ICoreWebView2Environment *)env_ptr;
    xw2_ctrl_handler *ch = (xw2_ctrl_handler *)calloc(1, sizeof(*ch));
    if (!ch) return -2;
    ch->iface.lpVtbl = &g_ctrl_vtbl;
    ch->ref = 1;
    ch->sink.ctx = ctx;
    ch->sink.tab_id = tab_id;
    ch->sink.env = env;
    ICoreWebView2Environment_AddRef(env);
    ch->sink.on_title = on_title;
    ch->sink.on_source = on_source;
    ch->sink.on_new_win = on_new_win;
    ch->sink.on_blocked = on_blocked;
    ch->sink.on_loading = on_loading;
    ch->sink.on_process_failed = on_process_failed;
    ch->sink.on_download = on_download;
    ch->sink.on_audio = on_audio;
    ch->sink.on_status = on_status;
    ch->sink.on_permission = on_permission;
    ch->sink.on_favicon = on_favicon;
    ch->bounds.left = x;
    ch->bounds.top = y;
    ch->bounds.right = x + (w > 1 ? w : 1);
    ch->bounds.bottom = y + (h > 1 ? h : 1);
    ch->visible = visible;
    ch->on_ready = on_ready;
    if (initial_url && initial_url[0] != L'\0') {
        size_t len = wcslen(initial_url);
        ch->initial_url = (wchar_t *)malloc((len + 1u) * sizeof(wchar_t));
        if (ch->initial_url) {
            memcpy(ch->initial_url, initial_url, (len + 1u) * sizeof(wchar_t));
        }
    }

    HRESULT hr = E_FAIL;
    int created_with_opts = 0;
    if (in_private) {
        ICoreWebView2Environment10 *env10 = NULL;
        if (SUCCEEDED(ICoreWebView2Environment_QueryInterface(
                env, &IID_ICoreWebView2Environment10, (void **)&env10)) && env10) {
            ICoreWebView2ControllerOptions *opts = NULL;
            if (SUCCEEDED(ICoreWebView2Environment10_CreateCoreWebView2ControllerOptions(env10, &opts)) && opts) {
                (void)ICoreWebView2ControllerOptions_put_IsInPrivateModeEnabled(opts, TRUE);
                hr = ICoreWebView2Environment10_CreateCoreWebView2ControllerWithOptions(
                    env10, (HWND)hwnd_ptr, opts, &ch->iface);
                ICoreWebView2ControllerOptions_Release(opts);
                created_with_opts = 1;
            }
            ICoreWebView2Environment10_Release(env10);
        }
    }
    if (!created_with_opts) {
        hr = ICoreWebView2Environment_CreateCoreWebView2Controller(env, (HWND)hwnd_ptr, &ch->iface);
    }
    ch->iface.lpVtbl->Release(&ch->iface);
    return SUCCEEDED(hr) ? 0 : (int)hr;
}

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
) {
    return xw2_create_tab_ex(
        env_ptr, hwnd_ptr, tab_id, initial_url, x, y, w, h, visible, 0,
        on_ready, on_title, on_source, on_new_win, on_blocked, on_loading,
        NULL, NULL, NULL, NULL, NULL, NULL, ctx
    );
}

void xw2_tab_set_bounds(void *ctrl_ptr, int x, int y, int w, int h) {
    if (!ctrl_ptr) return;
    RECT rc;
    rc.left = x;
    rc.top = y;
    rc.right = x + (w > 1 ? w : 1);
    rc.bottom = y + (h > 1 ? h : 1);
    ICoreWebView2Controller_put_Bounds((ICoreWebView2Controller *)ctrl_ptr, rc);
}

void xw2_tab_set_visible(void *ctrl_ptr, int visible) {
    if (!ctrl_ptr) return;
    ICoreWebView2Controller_put_IsVisible((ICoreWebView2Controller *)ctrl_ptr, visible ? TRUE : FALSE);
}

void xw2_tab_focus(void *ctrl_ptr) {
    if (!ctrl_ptr) return;
    (void)ICoreWebView2Controller_MoveFocus(
        (ICoreWebView2Controller *)ctrl_ptr,
        COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC
    );
}

void xw2_tab_set_zoom(void *ctrl_ptr, double zoom) {
    if (!ctrl_ptr) return;
    if (zoom < 0.25) zoom = 0.25;
    if (zoom > 5.0) zoom = 5.0;
    ICoreWebView2Controller_put_ZoomFactor((ICoreWebView2Controller *)ctrl_ptr, zoom);
}

void xw2_tab_navigate(void *wv_ptr, const wchar_t *url) {
    if (!wv_ptr || !url || url[0] == L'\0') return;
    ICoreWebView2_Navigate((ICoreWebView2 *)wv_ptr, url);
}

void xw2_tab_navigate_html(void *wv_ptr, const wchar_t *html) {
    if (!wv_ptr || !html) return;
    ICoreWebView2_NavigateToString((ICoreWebView2 *)wv_ptr, html);
}

void xw2_tab_go_back(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_GoBack((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_go_forward(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_GoForward((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_nav_state(void *wv_ptr, int *can_back, int *can_fwd) {
    if (can_back) *can_back = 0;
    if (can_fwd) *can_fwd = 0;
    if (!wv_ptr) return;
    BOOL b = FALSE;
    BOOL f = FALSE;
    if (can_back && SUCCEEDED(ICoreWebView2_get_CanGoBack((ICoreWebView2 *)wv_ptr, &b))) {
        *can_back = b ? 1 : 0;
    }
    if (can_fwd && SUCCEEDED(ICoreWebView2_get_CanGoForward((ICoreWebView2 *)wv_ptr, &f))) {
        *can_fwd = f ? 1 : 0;
    }
}

void xw2_tab_reload(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_Reload((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_stop(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_Stop((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_print(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_16 *wv16 = NULL;
    if (SUCCEEDED(ICoreWebView2_QueryInterface(
            (ICoreWebView2 *)wv_ptr, &IID_ICoreWebView2_16, (void **)&wv16)) && wv16) {
        HRESULT hr = ICoreWebView2_16_ShowPrintUI(wv16, COREWEBVIEW2_PRINT_DIALOG_KIND_BROWSER);
        ICoreWebView2_16_Release(wv16);
        if (SUCCEEDED(hr)) return;
    }
    ICoreWebView2_ExecuteScript((ICoreWebView2 *)wv_ptr, L"window.print()", NULL);
}

int xw2_tab_capture_png(void *wv_ptr, const wchar_t *path) {
    if (!wv_ptr || !path || path[0] == L'\0') return -1;
    if (!g_shlwapi) {
        g_shlwapi = LoadLibraryW(L"shlwapi.dll");
        if (!g_shlwapi) return -2;
    }
    if (!g_create_stream) {
        FARPROC p = GetProcAddress(g_shlwapi, "SHCreateStreamOnFileEx");
        if (!p) return -3;
        memcpy(&g_create_stream, &p, sizeof(g_create_stream));
    }
    IStream *stream = NULL;
    HRESULT hr = g_create_stream(
        path,
        STGM_CREATE | STGM_WRITE | STGM_SHARE_DENY_NONE,
        FILE_ATTRIBUTE_NORMAL,
        TRUE,
        NULL,
        &stream
    );
    if (FAILED(hr) || !stream) return (int)hr;

    xw2_cap_handler *ch = (xw2_cap_handler *)calloc(1, sizeof(*ch));
    if (!ch) {
        stream->lpVtbl->Release(stream);
        return -4;
    }
    ch->iface.lpVtbl = &g_cap_vtbl;
    ch->ref = 1;
    ch->stream = stream;

    hr = ICoreWebView2_CapturePreview(
        (ICoreWebView2 *)wv_ptr,
        COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG,
        stream,
        &ch->iface
    );
    ch->iface.lpVtbl->Release(&ch->iface);
    return SUCCEEDED(hr) ? 0 : (int)hr;
}

void xw2_tab_set_muted(void *wv_ptr, int muted) {
    if (!wv_ptr) return;
    ICoreWebView2_8 *wv8 = NULL;
    if (SUCCEEDED(ICoreWebView2_QueryInterface(
            (ICoreWebView2 *)wv_ptr, &IID_ICoreWebView2_8, (void **)&wv8)) && wv8) {
        ICoreWebView2_8_put_IsMuted(wv8, muted ? TRUE : FALSE);
        ICoreWebView2_8_Release(wv8);
    }
}

void xw2_tab_is_playing_audio(void *wv_ptr, int *is_playing) {
    if (is_playing) *is_playing = 0;
    if (!wv_ptr || !is_playing) return;
    ICoreWebView2_8 *wv8 = NULL;
    if (SUCCEEDED(ICoreWebView2_QueryInterface(
            (ICoreWebView2 *)wv_ptr, &IID_ICoreWebView2_8, (void **)&wv8)) && wv8) {
        BOOL playing = FALSE;
        if (SUCCEEDED(ICoreWebView2_8_get_IsDocumentPlayingAudio(wv8, &playing))) {
            *is_playing = playing ? 1 : 0;
        }
        ICoreWebView2_8_Release(wv8);
    }
}

void xw2_tab_exec_script(void *wv_ptr, const wchar_t *js) {
    if (!wv_ptr || !js || js[0] == L'\0') return;
    ICoreWebView2_ExecuteScript((ICoreWebView2 *)wv_ptr, js, NULL);
}

void xw2_tab_add_doc_script(void *wv_ptr, const wchar_t *js) {
    if (!wv_ptr || !js || js[0] == L'\0') return;
    ICoreWebView2_AddScriptToExecuteOnDocumentCreated((ICoreWebView2 *)wv_ptr, js, NULL);
}

void xw2_tab_open_devtools(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_OpenDevToolsWindow((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_close(void *ctrl_ptr, void *wv_ptr) {
    if (ctrl_ptr) {
        ICoreWebView2Controller_Close((ICoreWebView2Controller *)ctrl_ptr);
        ICoreWebView2Controller_Release((ICoreWebView2Controller *)ctrl_ptr);
    }
    if (wv_ptr) {
        ICoreWebView2_Release((ICoreWebView2 *)wv_ptr);
    }
}

void xw2_env_release(void *env_ptr) {
    if (env_ptr) {
        ICoreWebView2Environment_Release((ICoreWebView2Environment *)env_ptr);
    }
}
