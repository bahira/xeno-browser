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

static HMODULE g_loader = NULL;
static create_env_fn g_create_env = NULL;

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

int xw2_create_env(const wchar_t *user_data_dir, xw2_env_cb cb, void *ctx) {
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
    HRESULT hr = g_create_env(NULL, user_data_dir, NULL, &h->iface);
    h->iface.lpVtbl->Release(&h->iface);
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
    HRESULT hr = ICoreWebView2Environment_CreateCoreWebView2Controller(env, (HWND)hwnd_ptr, &ch->iface);
    ch->iface.lpVtbl->Release(&ch->iface);
    return SUCCEEDED(hr) ? 0 : (int)hr;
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

void xw2_tab_go_back(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_GoBack((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_go_forward(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_GoForward((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_reload(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_Reload((ICoreWebView2 *)wv_ptr);
}

void xw2_tab_stop(void *wv_ptr) {
    if (!wv_ptr) return;
    ICoreWebView2_Stop((ICoreWebView2 *)wv_ptr);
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

void xw2_tab_exec_script(void *wv_ptr, const wchar_t *js) {
    if (!wv_ptr || !js || js[0] == L'\0') return;
    ICoreWebView2_ExecuteScript((ICoreWebView2 *)wv_ptr, js, NULL);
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
