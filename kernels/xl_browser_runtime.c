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
#if defined(__linux__) && !defined(__FTLC__)
#if !defined(_DEFAULT_SOURCE)
#define _DEFAULT_SOURCE 1
#endif
#include <sys/mman.h>
#endif

#include <limits.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

/* =========================================================================
 * v12.0 #341 — Monotonic bump-arena allocator
 * ========================================================================= */
XENO_KERNEL_API int xl_arena_init(xl_arena_t *a, uint8_t *buf, size_t cap) {
    if (!a || (!buf && cap != 0u)) return 0;
    a->base = buf;
    a->cap = cap;
    a->off = 0u;
    a->peak = 0u;
    a->allocs = 0u;
    return 1;
}

XENO_KERNEL_API void *xl_arena_alloc(xl_arena_t *a, size_t size, size_t align) {
    if (!a || !a->base || size == 0u) return NULL;
    if (align == 0u) align = 8u;
    if ((align & (align - 1u)) != 0u) return NULL;
    size_t mask = align - 1u;
    size_t rem = a->off & mask;
    size_t pad = rem ? (align - rem) : 0u;
    if (a->off > a->cap || pad > a->cap - a->off) return NULL;
    size_t aligned = a->off + pad;
    if (size > a->cap - aligned) return NULL;
    a->off = aligned + size;
    if (a->off > a->peak) a->peak = a->off;
    a->allocs++;
    return a->base + aligned;
}

XENO_KERNEL_API void xl_arena_reset(xl_arena_t *a) {
    if (!a) return;
    a->off = 0u;
}

/* =========================================================================
 * v12.0 #349 — Portable huge-page hint helper (safe fallback)
 * Returns 1 if hint succeeded, 0 if unsupported/skipped, -1 on invalid arg.
 * ========================================================================= */
XENO_KERNEL_API int xl_arena_hint_hugepages(void *ptr, size_t len) {
    if (!ptr || len == 0u) return -1;
#if defined(__linux__) && !defined(__FTLC__) && defined(MADV_HUGEPAGE)
    if (len >= (2u * 1024u * 1024u)) {
        return (madvise(ptr, len, MADV_HUGEPAGE) == 0) ? 1 : 0;
    }
#endif
    return 0;
}

/* =========================================================================
 * v12.0 #101 — Minimal JS-subset interpreter (zero libm, fuel cap 100k ops)
 * Supports: numbers, strings, booleans, null/undefined, let/var/const,
 *           if/else, while/break/continue, return, arithmetic/logic/cmp,
 *           document.title get/set, console.log, fuel cap 100,000 ops.
 * ========================================================================= */
#define XJ_FUEL_CAP     100000u
#define XJ_MAX_VARS     48u
#define XJ_NAME_CAP     32u
#define XJ_STR_POOL_CAP 8192u
#define XJ_MAX_DEPTH    32u
#define XJ_MAX_SRC      65536u
#define XJ_OUT_TMP_CAP  4096u

enum {
    XJ_UNDEF = 0,
    XJ_NULL  = 1,
    XJ_BOOL  = 2,
    XJ_NUM   = 3,
    XJ_STR   = 4
};

typedef struct {
    uint8_t kind;
    double num;
    uint32_t str_off;
    uint32_t str_len;
} xj_val;

typedef struct {
    char name[XJ_NAME_CAP];
    uint8_t name_len;
    uint8_t used;
    xj_val val;
} xj_var;

typedef struct {
    const uint8_t *src;
    size_t len;
    size_t pos;
    uint8_t *dom_buf;
    size_t dom_cap;
    uint8_t *out_buf;
    size_t out_cap;
    size_t out_len;
    int saw_log;
    uint32_t fuel;
    int err;       /* 0=ok, -2=syntax/runtime, -3=fuel, -4=out_cap */
    int depth;
    int skip_exec; /* >0 when skipping untaken branch */
    int brk;
    int cont;
    int ret;
    xj_val last;
    xj_val ret_val;
    xj_var vars[XJ_MAX_VARS];
    char pool[XJ_STR_POOL_CAP];
    size_t pool_len;
} xj_vm;

static int xj_is_space(uint8_t c) {
    return c == ' ' || c == '\t' || c == '\r' || c == '\n';
}

static int xj_is_alpha(uint8_t c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c == '$';
}

static int xj_is_alnum(uint8_t c) {
    return xj_is_alpha(c) || (c >= '0' && c <= '9');
}

static uint8_t xj_lower(uint8_t c) {
    return (c >= 'A' && c <= 'Z') ? (uint8_t)(c + 32u) : c;
}

static int xj_tick(xj_vm *vm) {
    if (vm->err != 0) return 0;
    if (vm->fuel == 0u) {
        vm->err = -3;
        return 0;
    }
    vm->fuel--;
    return 1;
}

static xj_val xj_undef(void) {
    xj_val v;
    v.kind = XJ_UNDEF;
    v.num = 0.0;
    v.str_off = 0u;
    v.str_len = 0u;
    return v;
}

static xj_val xj_num(double d) {
    xj_val v = xj_undef();
    v.kind = XJ_NUM;
    v.num = d;
    return v;
}

static xj_val xj_bool(int b) {
    xj_val v = xj_undef();
    v.kind = XJ_BOOL;
    v.num = b ? 1.0 : 0.0;
    return v;
}

static xj_val xj_str_copy(xj_vm *vm, const char *s, size_t n) {
    xj_val v = xj_undef();
    if (n > XJ_STR_POOL_CAP || vm->pool_len > XJ_STR_POOL_CAP - n) {
        /* Recycle compactly only if needed? No, reject cleanly. */
        vm->err = -2;
        return v;
    }
    uint32_t off = (uint32_t)vm->pool_len;
    if (n > 0u) memcpy(vm->pool + off, s, n);
    vm->pool_len += n;
    v.kind = XJ_STR;
    v.str_off = off;
    v.str_len = (uint32_t)n;
    return v;
}

static int xj_is_finite_d(double d) {
    uint64_t b = 0u;
    memcpy(&b, &d, sizeof(b));
    return ((b & 0x7FF0000000000000ULL) != 0x7FF0000000000000ULL) ? 1 : 0;
}

static size_t xj_fmt_num(double d, char *buf, size_t cap) {
    if (cap == 0u) return 0u;
    if (d != d) {
        const char *s = "NaN";
        size_t n = 3u;
        if (n > cap) n = cap;
        memcpy(buf, s, n);
        return n;
    }
    if (!xj_is_finite_d(d)) {
        const char *s = (d < 0.0) ? "-Infinity" : "Infinity";
        size_t n = strlen(s);
        if (n > cap) n = cap;
        memcpy(buf, s, n);
        return n;
    }
    if (d == 0.0) {
        buf[0] = '0';
        return 1u;
    }
    double ad = (d < 0.0) ? -d : d;
    if (ad < 9007199254740992.0) {
        int64_t iv = (int64_t)d;
        if ((double)iv == d) {
            int w = snprintf(buf, cap, "%lld", (long long)iv);
            return (w > 0 && (size_t)w < cap) ? (size_t)w : 0u;
        }
    }
    int w = snprintf(buf, cap, "%.6g", d);
    return (w > 0 && (size_t)w < cap) ? (size_t)w : 0u;
}

static size_t xj_val_to_cstr(const xj_vm *vm, xj_val v, char *buf, size_t cap) {
    if (cap == 0u) return 0u;
    if (v.kind == XJ_STR) {
        size_t n = (v.str_len <= cap) ? v.str_len : cap;
        if (n > 0u) memcpy(buf, vm->pool + v.str_off, n);
        return n;
    }
    if (v.kind == XJ_NUM) return xj_fmt_num(v.num, buf, cap);
    if (v.kind == XJ_BOOL) {
        const char *s = (v.num != 0.0) ? "true" : "false";
        size_t n = strlen(s);
        if (n > cap) n = cap;
        memcpy(buf, s, n);
        return n;
    }
    if (v.kind == XJ_NULL) {
        size_t n = (cap >= 4u) ? 4u : cap;
        memcpy(buf, "null", n);
        return n;
    }
    size_t n = (cap >= 9u) ? 9u : cap;
    memcpy(buf, "undefined", n);
    return n;
}

static double xj_to_num(const xj_vm *vm, xj_val v) {
    if (v.kind == XJ_NUM || v.kind == XJ_BOOL) return v.num;
    if (v.kind == XJ_NULL) return 0.0;
    if (v.kind == XJ_STR) {
        char tmp[64];
        size_t n = (v.str_len < sizeof(tmp) - 1u) ? v.str_len : (sizeof(tmp) - 1u);
        if (n == 0u) return 0.0;
        memcpy(tmp, vm->pool + v.str_off, n);
        tmp[n] = '\0';
        char *end = NULL;
        double d = strtod(tmp, &end);
        return (end && end != tmp) ? d : (0.0 / 0.0);
    }
    return 0.0 / 0.0;
}

static int xj_truthy(const xj_vm *vm, xj_val v) {
    if (v.kind == XJ_UNDEF || v.kind == XJ_NULL) return 0;
    if (v.kind == XJ_BOOL || v.kind == XJ_NUM) return (v.num != 0.0 && v.num == v.num) ? 1 : 0;
    if (v.kind == XJ_STR) return (v.str_len > 0u) ? 1 : 0;
    (void)vm;
    return 0;
}

static int xj_val_eq(const xj_vm *vm, xj_val a, xj_val b, int strict) {
    if (strict && a.kind != b.kind) return 0;
    if (a.kind == b.kind) {
        if (a.kind == XJ_UNDEF || a.kind == XJ_NULL) return 1;
        if (a.kind == XJ_BOOL || a.kind == XJ_NUM) return (a.num == b.num) ? 1 : 0;
        if (a.kind == XJ_STR) {
            if (a.str_len != b.str_len) return 0;
            return (a.str_len == 0u || memcmp(vm->pool + a.str_off, vm->pool + b.str_off, a.str_len) == 0) ? 1 : 0;
        }
    }
    if ((a.kind == XJ_NULL && b.kind == XJ_UNDEF) || (a.kind == XJ_UNDEF && b.kind == XJ_NULL)) return 1;
    return (xj_to_num(vm, a) == xj_to_num(vm, b)) ? 1 : 0;
}

static void xj_skip_ws(xj_vm *vm) {
    while (vm->pos < vm->len) {
        uint8_t c = vm->src[vm->pos];
        if (xj_is_space(c)) {
            vm->pos++;
            continue;
        }
        if (c == '/' && vm->pos + 1u < vm->len) {
            if (vm->src[vm->pos + 1u] == '/') {
                vm->pos += 2u;
                while (vm->pos < vm->len && vm->src[vm->pos] != '\n') vm->pos++;
                continue;
            }
            if (vm->src[vm->pos + 1u] == '*') {
                vm->pos += 2u;
                while (vm->pos + 1u < vm->len &&
                       !(vm->src[vm->pos] == '*' && vm->src[vm->pos + 1u] == '/')) {
                    vm->pos++;
                }
                vm->pos = (vm->pos + 1u < vm->len) ? (vm->pos + 2u) : vm->len;
                continue;
            }
        }
        break;
    }
}

static int xj_match_ch(xj_vm *vm, uint8_t ch) {
    xj_skip_ws(vm);
    if (vm->pos < vm->len && vm->src[vm->pos] == ch) {
        vm->pos++;
        return 1;
    }
    return 0;
}

static int xj_match_s(xj_vm *vm, const char *s) {
    xj_skip_ws(vm);
    size_t n = strlen(s);
    if (vm->pos + n <= vm->len && memcmp(vm->src + vm->pos, s, n) == 0) {
        vm->pos += n;
        return 1;
    }
    return 0;
}

static int xj_peek_kw(xj_vm *vm, const char *kw) {
    xj_skip_ws(vm);
    size_t n = strlen(kw);
    if (vm->pos + n <= vm->len && memcmp(vm->src + vm->pos, kw, n) == 0) {
        if (vm->pos + n == vm->len || !xj_is_alnum(vm->src[vm->pos + n])) {
            return 1;
        }
    }
    return 0;
}

static int xj_read_ident(xj_vm *vm, char *buf, size_t cap, size_t *out_n) {
    xj_skip_ws(vm);
    if (vm->pos >= vm->len || !xj_is_alpha(vm->src[vm->pos])) return 0;
    size_t s = vm->pos;
    while (vm->pos < vm->len && xj_is_alnum(vm->src[vm->pos])) vm->pos++;
    size_t n = vm->pos - s;
    if (n == 0u || n >= cap) {
        vm->err = -2;
        return 0;
    }
    memcpy(buf, vm->src + s, n);
    buf[n] = '\0';
    *out_n = n;
    return 1;
}

static xj_var *xj_find_var(xj_vm *vm, const char *name, size_t n, int create) {
    for (size_t i = 0u; i < XJ_MAX_VARS; i++) {
        if (vm->vars[i].used && vm->vars[i].name_len == n &&
            memcmp(vm->vars[i].name, name, n) == 0) {
            return &vm->vars[i];
        }
    }
    if (!create || n == 0u || n >= XJ_NAME_CAP) return NULL;
    for (size_t i = 0u; i < XJ_MAX_VARS; i++) {
        if (!vm->vars[i].used) {
            vm->vars[i].used = 1u;
            vm->vars[i].name_len = (uint8_t)n;
            memcpy(vm->vars[i].name, name, n);
            vm->vars[i].name[n] = '\0';
            vm->vars[i].val = xj_undef();
            return &vm->vars[i];
        }
    }
    vm->err = -2;
    return NULL;
}

static int xj_find_title_span(const uint8_t *dom, size_t len, size_t *s_out, size_t *e_out) {
    for (size_t i = 0u; i + 7u <= len; i++) {
        if (dom[i] == '<' && xj_lower(dom[i + 1u]) == 't' && xj_lower(dom[i + 2u]) == 'i' &&
            xj_lower(dom[i + 3u]) == 't' && xj_lower(dom[i + 4u]) == 'l' &&
            xj_lower(dom[i + 5u]) == 'e' && (dom[i + 6u] == '>' || xj_is_space(dom[i + 6u]))) {
            size_t g = i + 6u;
            while (g < len && dom[g] != '>') g++;
            if (g >= len) return 0;
            size_t ts = g + 1u;
            for (size_t j = ts; j + 8u <= len; j++) {
                if (dom[j] == '<' && dom[j + 1u] == '/' && xj_lower(dom[j + 2u]) == 't' &&
                    xj_lower(dom[j + 3u]) == 'i' && xj_lower(dom[j + 4u]) == 't' &&
                    xj_lower(dom[j + 5u]) == 'l' && xj_lower(dom[j + 6u]) == 'e' &&
                    dom[j + 7u] == '>') {
                    *s_out = ts;
                    *e_out = j;
                    return 1;
                }
            }
            return 0;
        }
    }
    return 0;
}

static xj_val xj_get_dom_title(xj_vm *vm) {
    if (!vm->dom_buf || vm->dom_cap == 0u) return xj_str_copy(vm, "", 0u);
    size_t len = 0u;
    while (len < vm->dom_cap && vm->dom_buf[len] != '\0') len++;
    size_t ts = 0u, te = 0u;
    if (xj_find_title_span(vm->dom_buf, len, &ts, &te)) {
        return xj_str_copy(vm, (const char *)vm->dom_buf + ts, te - ts);
    }
    return xj_str_copy(vm, (const char *)vm->dom_buf, len);
}

static void xj_set_dom_title(xj_vm *vm, xj_val v) {
    if (!vm->dom_buf || vm->dom_cap == 0u || vm->skip_exec) return;
    char tmp[512];
    size_t tn = xj_val_to_cstr(vm, v, tmp, sizeof(tmp));
    size_t len = 0u;
    while (len < vm->dom_cap && vm->dom_buf[len] != '\0') len++;
    size_t ts = 0u, te = 0u;
    if (xj_find_title_span(vm->dom_buf, len, &ts, &te)) {
        size_t tail = len - te;
        if (ts + tn + tail < vm->dom_cap) {
            memmove(vm->dom_buf + ts + tn, vm->dom_buf + te, tail);
            if (tn > 0u) memcpy(vm->dom_buf + ts, tmp, tn);
            vm->dom_buf[ts + tn + tail] = '\0';
            return;
        }
        vm->err = -4;
        return;
    }
    size_t copy = (tn < vm->dom_cap) ? tn : (vm->dom_cap - 1u);
    if (copy > 0u) memcpy(vm->dom_buf, tmp, copy);
    vm->dom_buf[copy] = '\0';
}

static xj_val xj_parse_expr(xj_vm *vm);
static void xj_exec_stmt(xj_vm *vm);

static xj_val xj_parse_primary(xj_vm *vm) {
    if (!xj_tick(vm)) return xj_undef();
    xj_skip_ws(vm);
    if (vm->pos >= vm->len) {
        vm->err = -2;
        return xj_undef();
    }
    uint8_t c = vm->src[vm->pos];
    if (c == '(') {
        vm->pos++;
        if (++vm->depth > (int)XJ_MAX_DEPTH) { vm->err = -2; return xj_undef(); }
        xj_val v = xj_parse_expr(vm);
        vm->depth--;
        if (!xj_match_ch(vm, ')')) vm->err = -2;
        return v;
    }
    if (c == '"' || c == '\'') {
        uint8_t q = vm->src[vm->pos++];
        char buf[512];
        size_t bn = 0u;
        while (vm->pos < vm->len && vm->src[vm->pos] != q) {
            uint8_t ch = vm->src[vm->pos++];
            if (ch == '\\' && vm->pos < vm->len) {
                uint8_t e = vm->src[vm->pos++];
                if (e == 'n') ch = '\n';
                else if (e == 't') ch = '\t';
                else if (e == 'r') ch = '\r';
                else ch = e;
            }
            if (bn < sizeof(buf)) buf[bn++] = (char)ch;
        }
        if (vm->pos >= vm->len) { vm->err = -2; return xj_undef(); }
        vm->pos++;
        return vm->skip_exec ? xj_undef() : xj_str_copy(vm, buf, bn);
    }
    if ((c >= '0' && c <= '9') || (c == '.' && vm->pos + 1u < vm->len &&
        vm->src[vm->pos + 1u] >= '0' && vm->src[vm->pos + 1u] <= '9')) {
        char buf[64];
        size_t bn = 0u;
        while (vm->pos < vm->len && ((vm->src[vm->pos] >= '0' && vm->src[vm->pos] <= '9') ||
               vm->src[vm->pos] == '.')) {
            if (bn < sizeof(buf) - 1u) buf[bn++] = (char)vm->src[vm->pos];
            vm->pos++;
        }
        buf[bn] = '\0';
        return xj_num(strtod(buf, NULL));
    }
    if (xj_is_alpha(c)) {
        char id[XJ_NAME_CAP];
        size_t idn = 0u;
        if (!xj_read_ident(vm, id, sizeof(id), &idn)) return xj_undef();
        if (idn == 4u && memcmp(id, "true", 4u) == 0) return xj_bool(1);
        if (idn == 5u && memcmp(id, "false", 5u) == 0) return xj_bool(0);
        if (idn == 4u && memcmp(id, "null", 4u) == 0) {
            xj_val nv = xj_undef();
            nv.kind = XJ_NULL;
            return nv;
        }
        if (idn == 9u && memcmp(id, "undefined", 9u) == 0) return xj_undef();
        if (idn == 8u && memcmp(id, "document", 8u) == 0 && xj_match_ch(vm, '.')) {
            char prop[XJ_NAME_CAP];
            size_t pn = 0u;
            if (!xj_read_ident(vm, prop, sizeof(prop), &pn)) { vm->err = -2; return xj_undef(); }
            if (pn == 5u && memcmp(prop, "title", 5u) == 0) {
                int got_eq = xj_match_ch(vm, '=');
                if (got_eq && vm->pos < vm->len && vm->src[vm->pos] != '=') {
                    xj_val rv = xj_parse_expr(vm);
                    if (!vm->skip_exec && vm->err == 0) xj_set_dom_title(vm, rv);
                    return rv;
                }
                if (got_eq) vm->pos--;
                return vm->skip_exec ? xj_undef() : xj_get_dom_title(vm);
            }
            vm->err = -2;
            return xj_undef();
        }
        if (idn == 7u && memcmp(id, "console", 7u) == 0 && xj_match_ch(vm, '.')) {
            char prop[XJ_NAME_CAP];
            size_t pn = 0u;
            if (!xj_read_ident(vm, prop, sizeof(prop), &pn) || pn != 3u || memcmp(prop, "log", 3u) != 0) {
                vm->err = -2;
                return xj_undef();
            }
            if (!xj_match_ch(vm, '(')) { vm->err = -2; return xj_undef(); }
            if (!xj_match_ch(vm, ')')) {
                for (;;) {
                    xj_val av = xj_parse_expr(vm);
                    if (!vm->skip_exec && vm->err == 0 && vm->out_buf && vm->out_cap > 0u) {
                        char tmp[512];
                        size_t tn = xj_val_to_cstr(vm, av, tmp, sizeof(tmp));
                        if (vm->saw_log && vm->out_len < vm->out_cap) vm->out_buf[vm->out_len++] = ' ';
                        if (tn <= vm->out_cap - vm->out_len) {
                            memcpy(vm->out_buf + vm->out_len, tmp, tn);
                            vm->out_len += tn;
                        }
                        vm->saw_log = 1;
                    }
                    if (!xj_match_ch(vm, ',')) break;
                }
                if (!xj_match_ch(vm, ')')) vm->err = -2;
            }
            return xj_undef();
        }
        /* Postfix ++ / -- */
        if (xj_match_s(vm, "++")) {
            xj_var *v = xj_find_var(vm, id, idn, 0);
            if (!v) { if (!vm->skip_exec) vm->err = -2; return xj_undef(); }
            if (vm->skip_exec) return xj_undef();
            double old = xj_to_num(vm, v->val);
            v->val = xj_num(old + 1.0);
            return xj_num(old);
        }
        if (xj_match_s(vm, "--")) {
            xj_var *v = xj_find_var(vm, id, idn, 0);
            if (!v) { if (!vm->skip_exec) vm->err = -2; return xj_undef(); }
            if (vm->skip_exec) return xj_undef();
            double old = xj_to_num(vm, v->val);
            v->val = xj_num(old - 1.0);
            return xj_num(old);
        }
        /* Assignment = / += / -= (not ==) */
        xj_skip_ws(vm);
        if (vm->pos + 1u < vm->len && vm->src[vm->pos] == '+' && vm->src[vm->pos + 1u] == '=') {
            vm->pos += 2u;
            xj_val rv = xj_parse_expr(vm);
            if (vm->skip_exec || vm->err != 0) return xj_undef();
            xj_var *v = xj_find_var(vm, id, idn, 1);
            if (!v) return xj_undef();
            if (v->val.kind == XJ_STR || rv.kind == XJ_STR) {
                char b1[512], b2[512];
                size_t n1 = xj_val_to_cstr(vm, v->val, b1, sizeof(b1));
                size_t n2 = xj_val_to_cstr(vm, rv, b2, sizeof(b2));
                if (n1 + n2 > sizeof(b1)) { vm->err = -2; return xj_undef(); }
                memcpy(b1 + n1, b2, n2);
                v->val = xj_str_copy(vm, b1, n1 + n2);
            } else {
                v->val = xj_num(xj_to_num(vm, v->val) + xj_to_num(vm, rv));
            }
            return v->val;
        }
        if (vm->pos + 1u < vm->len && vm->src[vm->pos] == '-' && vm->src[vm->pos + 1u] == '=') {
            vm->pos += 2u;
            xj_val rv = xj_parse_expr(vm);
            if (vm->skip_exec || vm->err != 0) return xj_undef();
            xj_var *v = xj_find_var(vm, id, idn, 1);
            if (!v) return xj_undef();
            v->val = xj_num(xj_to_num(vm, v->val) - xj_to_num(vm, rv));
            return v->val;
        }
        if (vm->pos < vm->len && vm->src[vm->pos] == '=' &&
            !(vm->pos + 1u < vm->len && vm->src[vm->pos + 1u] == '=')) {
            vm->pos++;
            xj_val rv = xj_parse_expr(vm);
            if (vm->skip_exec || vm->err != 0) return xj_undef();
            xj_var *v = xj_find_var(vm, id, idn, 1);
            if (!v) return xj_undef();
            v->val = rv;
            return rv;
        }
        if (vm->skip_exec) return xj_undef();
        xj_var *v = xj_find_var(vm, id, idn, 0);
        return v ? v->val : xj_undef();
    }
    vm->err = -2;
    return xj_undef();
}

static xj_val xj_parse_unary(xj_vm *vm) {
    if (!xj_tick(vm)) return xj_undef();
    if (++vm->depth > (int)XJ_MAX_DEPTH) { vm->err = -2; return xj_undef(); }
    xj_val r;
    if (xj_match_ch(vm, '!')) {
        r = xj_bool(!xj_truthy(vm, xj_parse_unary(vm)));
    } else if (xj_match_ch(vm, '-')) {
        r = xj_num(-xj_to_num(vm, xj_parse_unary(vm)));
    } else if (xj_match_ch(vm, '+')) {
        r = xj_num(xj_to_num(vm, xj_parse_unary(vm)));
    } else {
        r = xj_parse_primary(vm);
    }
    vm->depth--;
    return r;
}

static xj_val xj_parse_mul(xj_vm *vm) {
    xj_val l = xj_parse_unary(vm);
    while (vm->err == 0) {
        if (!xj_tick(vm)) break;
        xj_skip_ws(vm);
        if (vm->pos >= vm->len) break;
        uint8_t c = vm->src[vm->pos];
        if (c != '*' && c != '/' && c != '%') break;
        if (vm->pos + 1u < vm->len && (vm->src[vm->pos + 1u] == '/' || vm->src[vm->pos + 1u] == '*')) break;
        vm->pos++;
        xj_val r = xj_parse_unary(vm);
        if (vm->skip_exec) continue;
        double a = xj_to_num(vm, l), b = xj_to_num(vm, r);
        if (c == '*') l = xj_num(a * b);
        else if (c == '/') l = xj_num(a / b);
        else {
            if (b == 0.0 || !xj_is_finite_d(a) || !xj_is_finite_d(b)) {
                l = xj_num(0.0 / 0.0);
            } else {
                double qd = a / b;
                double aqd = (qd < 0.0) ? -qd : qd;
                if (!xj_is_finite_d(qd) || aqd >= 9007199254740992.0) {
                    l = xj_num(0.0 / 0.0);
                } else {
                    int64_t q = (int64_t)qd;
                    l = xj_num(a - (double)q * b);
                }
            }
        }
    }
    return l;
}

static xj_val xj_parse_add(xj_vm *vm) {
    xj_val l = xj_parse_mul(vm);
    while (vm->err == 0) {
        if (!xj_tick(vm)) break;
        xj_skip_ws(vm);
        if (vm->pos >= vm->len) break;
        uint8_t c = vm->src[vm->pos];
        if ((c != '+' && c != '-') || (vm->pos + 1u < vm->len && (vm->src[vm->pos + 1u] == '=' || vm->src[vm->pos + 1u] == c))) break;
        vm->pos++;
        xj_val r = xj_parse_mul(vm);
        if (vm->skip_exec) continue;
        if (c == '+' && (l.kind == XJ_STR || r.kind == XJ_STR)) {
            char b1[1024], b2[512];
            size_t n1 = xj_val_to_cstr(vm, l, b1, sizeof(b1));
            size_t n2 = xj_val_to_cstr(vm, r, b2, sizeof(b2));
            if (n1 + n2 > sizeof(b1)) { vm->err = -2; break; }
            memcpy(b1 + n1, b2, n2);
            l = xj_str_copy(vm, b1, n1 + n2);
        } else {
            double a = xj_to_num(vm, l), b = xj_to_num(vm, r);
            l = xj_num((c == '+') ? (a + b) : (a - b));
        }
    }
    return l;
}

static xj_val xj_parse_rel(xj_vm *vm) {
    xj_val l = xj_parse_add(vm);
    while (vm->err == 0) {
        if (!xj_tick(vm)) break;
        int op = 0;
        if (xj_match_s(vm, "<=")) op = 1;
        else if (xj_match_s(vm, ">=")) op = 2;
        else if (xj_match_ch(vm, '<')) op = 3;
        else if (xj_match_ch(vm, '>')) op = 4;
        else break;
        xj_val r = xj_parse_add(vm);
        if (vm->skip_exec) continue;
        double a = xj_to_num(vm, l), b = xj_to_num(vm, r);
        l = xj_bool(op == 1 ? a <= b : op == 2 ? a >= b : op == 3 ? a < b : a > b);
    }
    return l;
}

static xj_val xj_parse_eq(xj_vm *vm) {
    xj_val l = xj_parse_rel(vm);
    while (vm->err == 0) {
        if (!xj_tick(vm)) break;
        int op = 0;
        if (xj_match_s(vm, "===")) op = 1;
        else if (xj_match_s(vm, "!==")) op = 2;
        else if (xj_match_s(vm, "==")) op = 3;
        else if (xj_match_s(vm, "!=")) op = 4;
        else break;
        xj_val r = xj_parse_rel(vm);
        if (vm->skip_exec) continue;
        int eq = xj_val_eq(vm, l, r, (op == 1 || op == 2));
        l = xj_bool((op == 1 || op == 3) ? eq : !eq);
    }
    return l;
}

static xj_val xj_parse_and(xj_vm *vm) {
    xj_val l = xj_parse_eq(vm);
    while (vm->err == 0 && xj_match_s(vm, "&&")) {
        if (!xj_tick(vm)) break;
        int skip_prev = vm->skip_exec;
        if (!xj_truthy(vm, l)) vm->skip_exec = 1;
        xj_val r = xj_parse_eq(vm);
        vm->skip_exec = skip_prev;
        if (!skip_prev && xj_truthy(vm, l)) l = r;
    }
    return l;
}

static xj_val xj_parse_expr(xj_vm *vm) {
    xj_val l = xj_parse_and(vm);
    while (vm->err == 0 && xj_match_s(vm, "||")) {
        if (!xj_tick(vm)) break;
        int skip_prev = vm->skip_exec;
        if (xj_truthy(vm, l)) vm->skip_exec = 1;
        xj_val r = xj_parse_and(vm);
        vm->skip_exec = skip_prev;
        if (!skip_prev && !xj_truthy(vm, l)) l = r;
    }
    return l;
}

static void xj_exec_block(xj_vm *vm) {
    if (!xj_match_ch(vm, '{')) { vm->err = -2; return; }
    while (vm->err == 0) {
        xj_skip_ws(vm);
        if (vm->pos >= vm->len) { vm->err = -2; return; }
        if (vm->src[vm->pos] == '}') { vm->pos++; return; }
        xj_exec_stmt(vm);
    }
}

static void xj_exec_stmt(xj_vm *vm) {
    if (!xj_tick(vm)) return;
    if (++vm->depth > (int)XJ_MAX_DEPTH) { vm->err = -2; return; }
    xj_skip_ws(vm);
    if (vm->pos >= vm->len) { vm->depth--; return; }
    if (vm->src[vm->pos] == ';') { vm->pos++; vm->depth--; return; }
    if (vm->src[vm->pos] == '{') { xj_exec_block(vm); vm->depth--; return; }

    if (xj_peek_kw(vm, "let") || xj_peek_kw(vm, "var") || xj_peek_kw(vm, "const")) {
        char kw[8], id[XJ_NAME_CAP];
        size_t kwn = 0u, idn = 0u;
        (void)xj_read_ident(vm, kw, sizeof(kw), &kwn);
        if (!xj_read_ident(vm, id, sizeof(id), &idn)) { vm->err = -2; vm->depth--; return; }
        xj_val v = xj_undef();
        if (xj_match_ch(vm, '=')) v = xj_parse_expr(vm);
        (void)xj_match_ch(vm, ';');
        if (!vm->skip_exec && !vm->brk && !vm->cont && !vm->ret && vm->err == 0) {
            xj_var *var = xj_find_var(vm, id, idn, 1);
            if (var) var->val = v;
            vm->last = v;
        }
        vm->depth--;
        return;
    }
    if (xj_peek_kw(vm, "if")) {
        vm->pos += 2u;
        if (!xj_match_ch(vm, '(')) { vm->err = -2; vm->depth--; return; }
        xj_val cond = xj_parse_expr(vm);
        if (!xj_match_ch(vm, ')')) { vm->err = -2; vm->depth--; return; }
        int skip_prev = vm->skip_exec;
        int inactive = skip_prev || vm->brk || vm->cont || vm->ret;
        int take = (!inactive && xj_truthy(vm, cond)) ? 1 : 0;
        vm->skip_exec = inactive || !take;
        xj_exec_stmt(vm);
        vm->skip_exec = skip_prev;
        if (xj_peek_kw(vm, "else")) {
            vm->pos += 4u;
            vm->skip_exec = inactive || take;
            xj_exec_stmt(vm);
            vm->skip_exec = skip_prev;
        }
        vm->depth--;
        return;
    }
    if (xj_peek_kw(vm, "while")) {
        vm->pos += 5u;
        if (!xj_match_ch(vm, '(')) { vm->err = -2; vm->depth--; return; }
        size_t cond_pos = vm->pos;
        int skip_prev = vm->skip_exec;
        int inactive = skip_prev || vm->brk || vm->cont || vm->ret;
        if (inactive) {
            vm->skip_exec = 1;
            (void)xj_parse_expr(vm);
            if (!xj_match_ch(vm, ')')) { vm->err = -2; vm->depth--; return; }
            xj_exec_stmt(vm);
            vm->skip_exec = skip_prev;
            vm->depth--;
            return;
        }
        size_t body_end = 0u;
        for (;;) {
            if (!xj_tick(vm)) break;
            vm->pos = cond_pos;
            xj_val cond = xj_parse_expr(vm);
            if (!xj_match_ch(vm, ')')) { vm->err = -2; break; }
            if (xj_truthy(vm, cond)) {
                vm->brk = 0;
                vm->cont = 0;
                xj_exec_stmt(vm);
                body_end = vm->pos;
                if (vm->err != 0 || vm->ret) break;
                if (vm->brk) { vm->brk = 0; break; }
                vm->cont = 0;
            } else {
                if (body_end != 0u) {
                    vm->pos = body_end;
                } else {
                    vm->skip_exec = 1;
                    xj_exec_stmt(vm);
                    vm->skip_exec = skip_prev;
                }
                break;
            }
        }
        vm->depth--;
        return;
    }
    if (xj_peek_kw(vm, "break")) {
        vm->pos += 5u;
        (void)xj_match_ch(vm, ';');
        if (!vm->skip_exec) vm->brk = 1;
        vm->depth--;
        return;
    }
    if (xj_peek_kw(vm, "continue")) {
        vm->pos += 8u;
        (void)xj_match_ch(vm, ';');
        if (!vm->skip_exec) vm->cont = 1;
        vm->depth--;
        return;
    }
    if (xj_peek_kw(vm, "return")) {
        vm->pos += 6u;
        xj_skip_ws(vm);
        xj_val rv = xj_undef();
        if (vm->pos < vm->len && vm->src[vm->pos] != ';' && vm->src[vm->pos] != '}') {
            rv = xj_parse_expr(vm);
        }
        (void)xj_match_ch(vm, ';');
        if (!vm->skip_exec && !vm->brk && !vm->cont && !vm->ret) {
            vm->ret_val = rv;
            vm->last = rv;
            vm->ret = 1;
        }
        vm->depth--;
        return;
    }
    int skip_prev = vm->skip_exec;
    if (vm->brk || vm->cont || vm->ret) vm->skip_exec = 1;
    xj_val v = xj_parse_expr(vm);
    vm->skip_exec = skip_prev;
    (void)xj_match_ch(vm, ';');
    if (!skip_prev && !vm->brk && !vm->cont && !vm->ret && vm->err == 0) {
        vm->last = v;
    }
    vm->depth--;
}

XENO_KERNEL_API int xl_js_eval(
    const uint8_t *src,
    size_t src_len,
    uint8_t *dom_buf,
    size_t dom_cap,
    uint8_t *out_buf,
    size_t out_cap
) {
    if (!src || src_len > XJ_MAX_SRC || (dom_cap > 0u && !dom_buf) || (out_cap > 0u && !out_buf)) {
        return -1;
    }
    xj_vm *vm = (xj_vm *)calloc(1u, sizeof(xj_vm));
    if (!vm) return -1;
    vm->src = src;
    vm->len = src_len;
    vm->dom_buf = dom_buf;
    vm->dom_cap = dom_cap;
    vm->out_buf = out_buf;
    vm->out_cap = out_cap;
    vm->fuel = XJ_FUEL_CAP;
    vm->last = xj_undef();

    while (vm->err == 0 && !vm->ret) {
        xj_skip_ws(vm);
        if (vm->pos >= vm->len) break;
        xj_exec_stmt(vm);
    }

    int rc = 0;
    if (vm->err != 0) {
        rc = vm->err;
    } else if (vm->saw_log) {
        if (out_buf && out_cap > 0u && vm->out_len < out_cap) out_buf[vm->out_len] = '\0';
        rc = (int)vm->out_len;
    } else if (out_buf && out_cap > 0u) {
        char tmp[512];
        size_t tn = xj_val_to_cstr(vm, vm->ret ? vm->ret_val : vm->last, tmp, sizeof(tmp));
        if (tn > out_cap) {
            rc = -4;
        } else {
            if (tn > 0u) memcpy(out_buf, tmp, tn);
            if (tn < out_cap) out_buf[tn] = '\0';
            rc = (int)tn;
        }
    }
    free(vm);
    return rc;
}

/* =========================================================================
 * v12.0 #119 — Minimal WebAssembly MVP (\0asm v1) binary interpreter
 * Sections: Type(1), Function(3), Memory(5), Export(7), Code(10)
 * Sandboxed linear memory (<= 64 KiB) + fuel cap (100,000 ops).
 * ========================================================================= */
#define XW_FUEL_CAP   100000u
#define XW_MAX_TYPES  32u
#define XW_MAX_FUNCS  32u
#define XW_MAX_PARAMS 8u
#define XW_MAX_LOCALS 64u
#define XW_MAX_STACK  256u
#define XW_MAX_CTRL   64u
#define XW_MAX_CALLS  16u
#define XW_MEM_CAP    65536u

typedef struct {
    uint8_t n_params;
    uint8_t n_results;
} xw_type;

typedef struct {
    uint32_t type_idx;
    const uint8_t *code;
    size_t code_len;
    uint32_t extra_locals;
} xw_func;

typedef struct {
    uint8_t kind; /* 0=func, 2=block, 3=loop, 4=if */
    size_t start_pc;
    size_t end_pc;
    size_t sp;
} xw_ctrl;

typedef struct {
    xw_type types[XW_MAX_TYPES];
    uint32_t n_types;
    xw_func funcs[XW_MAX_FUNCS];
    uint32_t n_funcs;
    uint8_t mem[XW_MEM_CAP];
    size_t mem_len;
    uint32_t fuel;
} xw_mod;

static int xw_read_u32_leb(const uint8_t *b, size_t len, size_t *pos, uint32_t *out) {
    uint32_t res = 0u;
    unsigned shift = 0u;
    for (int i = 0; i < 5; i++) {
        if (*pos >= len) return 0;
        uint8_t byte = b[(*pos)++];
        if (i == 4 && (byte & 0xF0u) != 0u) return 0;
        res |= (uint32_t)(byte & 0x7Fu) << shift;
        if ((byte & 0x80u) == 0u) {
            *out = res;
            return 1;
        }
        shift += 7u;
    }
    return 0;
}

static int xw_read_i32_leb(const uint8_t *b, size_t len, size_t *pos, int32_t *out) {
    uint32_t res = 0u;
    unsigned shift = 0u;
    uint8_t byte = 0u;
    for (int i = 0; i < 5; i++) {
        if (*pos >= len) return 0;
        byte = b[(*pos)++];
        res |= (uint32_t)(byte & 0x7Fu) << shift;
        shift += 7u;
        if ((byte & 0x80u) == 0u) {
            if (shift < 32u && (byte & 0x40u) != 0u) {
                res |= (~0u) << shift;
            }
            int32_t sv = 0;
            memcpy(&sv, &res, sizeof(sv));
            *out = sv;
            return 1;
        }
    }
    return 0;
}

static int xw_skip_imm(const uint8_t *code, size_t len, size_t *pc, uint8_t op) {
    uint32_t tmp = 0u;
    int32_t stmp = 0;
    if (op == 0x02u || op == 0x03u || op == 0x04u) {
        if (*pc >= len) return 0;
        (*pc)++; /* blocktype */
        return 1;
    }
    if (op == 0x0Cu || op == 0x0Du || op == 0x10u || op == 0x20u || op == 0x21u || op == 0x22u) {
        return xw_read_u32_leb(code, len, pc, &tmp);
    }
    if (op == 0x28u || op == 0x36u) {
        return xw_read_u32_leb(code, len, pc, &tmp) && xw_read_u32_leb(code, len, pc, &tmp);
    }
    if (op == 0x41u) return xw_read_i32_leb(code, len, pc, &stmp);
    return 1;
}

static int xw_find_block_bounds(
    const uint8_t *code, size_t len, size_t start_after_bt,
    size_t *else_pc_out, size_t *end_pc_out
) {
    size_t pc = start_after_bt;
    int depth = 1;
    if (else_pc_out) *else_pc_out = 0u;
    while (pc < len) {
        uint8_t op = code[pc++];
        if (op == 0x02u || op == 0x03u || op == 0x04u) {
            if (!xw_skip_imm(code, len, &pc, op)) return 0;
            depth++;
        } else if (op == 0x05u) {
            if (depth == 1 && else_pc_out && *else_pc_out == 0u) *else_pc_out = pc;
        } else if (op == 0x0Bu) {
            depth--;
            if (depth == 0) {
                *end_pc_out = pc; /* points right after 'end' */
                return 1;
            }
        } else {
            if (!xw_skip_imm(code, len, &pc, op)) return 0;
        }
    }
    return 0;
}

static int xw_exec_func(xw_mod *m, uint32_t fi, int32_t a0, int32_t a1, int depth, int32_t *out_res) {
    if (depth > (int)XW_MAX_CALLS || fi >= m->n_funcs) return -5;
    const xw_func *fn = &m->funcs[fi];
    if (fn->type_idx >= m->n_types) return -5;
    const xw_type *ty = &m->types[fn->type_idx];
    if ((uint32_t)ty->n_params + fn->extra_locals > XW_MAX_LOCALS) return -5;

    int32_t locals[XW_MAX_LOCALS];
    int32_t stack[XW_MAX_STACK];
    xw_ctrl ctrl[XW_MAX_CTRL];
    memset(locals, 0, sizeof(locals));
    if (ty->n_params >= 1u) locals[0] = a0;
    if (ty->n_params >= 2u) locals[1] = a1;

    size_t sp = 0u, csp = 1u, pc = 0u;
    const uint8_t *code = fn->code;
    size_t clen = fn->code_len;
    ctrl[0].kind = 0u;
    ctrl[0].start_pc = 0u;
    ctrl[0].end_pc = clen;
    ctrl[0].sp = 0u;

    while (pc < clen) {
        if (m->fuel == 0u) return -4;
        m->fuel--;
        uint8_t op = code[pc++];

        switch (op) {
        case 0x00u: return -5; /* unreachable */
        case 0x01u: break;     /* nop */
        case 0x02u: /* block */
        case 0x03u: /* loop */ {
            if (pc >= clen || csp >= XW_MAX_CTRL) return -5;
            uint8_t bt = code[pc++];
            (void)bt;
            size_t end_pc = 0u;
            if (!xw_find_block_bounds(code, clen, pc, NULL, &end_pc)) return -2;
            ctrl[csp].kind = op;
            ctrl[csp].start_pc = pc;
            ctrl[csp].end_pc = end_pc;
            ctrl[csp].sp = sp;
            csp++;
            break;
        }
        case 0x04u: /* if */ {
            if (pc >= clen || csp >= XW_MAX_CTRL || sp == 0u) return -5;
            uint8_t bt = code[pc++];
            (void)bt;
            int32_t cond = stack[--sp];
            size_t else_pc = 0u, end_pc = 0u;
            if (!xw_find_block_bounds(code, clen, pc, &else_pc, &end_pc)) return -2;
            if (cond != 0) {
                ctrl[csp].kind = 0x04u;
                ctrl[csp].start_pc = pc;
                ctrl[csp].end_pc = end_pc;
                ctrl[csp].sp = sp;
                csp++;
            } else if (else_pc != 0u) {
                ctrl[csp].kind = 0x04u;
                ctrl[csp].start_pc = else_pc;
                ctrl[csp].end_pc = end_pc;
                ctrl[csp].sp = sp;
                csp++;
                pc = else_pc;
            } else {
                pc = end_pc;
            }
            break;
        }
        case 0x05u: /* else reached from end of then-branch */
            if (csp <= 1u) return -2;
            pc = ctrl[--csp].end_pc;
            break;
        case 0x0Bu: /* end */
            if (csp == 0u) return -2;
            csp--;
            if (csp == 0u) goto done_func;
            break;
        case 0x0Cu: /* br */
        case 0x0Du: /* br_if */ {
            uint32_t label = 0u;
            if (!xw_read_u32_leb(code, clen, &pc, &label)) return -2;
            int take = 1;
            if (op == 0x0Du) {
                if (sp == 0u) return -5;
                take = (stack[--sp] != 0);
            }
            if (!take) break;
            if (label >= csp) return -5;
            size_t tgt_idx = csp - 1u - (size_t)label;
            xw_ctrl tgt = ctrl[tgt_idx];
            if (tgt.kind == 0u) goto done_func;
            if (tgt.kind == 0x03u) {
                csp = tgt_idx + 1u;
                sp = tgt.sp;
                pc = tgt.start_pc;
            } else {
                int32_t carry = 0;
                int has_val = (sp > tgt.sp);
                if (has_val) carry = stack[sp - 1u];
                sp = tgt.sp;
                if (has_val) stack[sp++] = carry;
                csp = tgt_idx;
                pc = tgt.end_pc;
            }
            break;
        }
        case 0x0Fu: goto done_func; /* return */
        case 0x10u: /* call */ {
            uint32_t cfi = 0u;
            if (!xw_read_u32_leb(code, clen, &pc, &cfi) || cfi >= m->n_funcs) return -5;
            const xw_type *cty = &m->types[m->funcs[cfi].type_idx];
            if (cty->n_params > 2u || sp < cty->n_params) return -5;
            int32_t ca0 = 0, ca1 = 0, cres = 0;
            if (cty->n_params == 2u) { ca1 = stack[--sp]; ca0 = stack[--sp]; }
            else if (cty->n_params == 1u) { ca0 = stack[--sp]; }
            int crc = xw_exec_func(m, cfi, ca0, ca1, depth + 1, &cres);
            if (crc != 0) return crc;
            if (cty->n_results == 1u) {
                if (sp >= XW_MAX_STACK) return -5;
                stack[sp++] = cres;
            }
            break;
        }
        case 0x1Au: if (sp == 0u) return -5; sp--; break; /* drop */
        case 0x1Bu: { /* select */
            if (sp < 3u) return -5;
            int32_t c = stack[--sp], v2 = stack[--sp], v1 = stack[--sp];
            stack[sp++] = (c != 0) ? v1 : v2;
            break;
        }
        case 0x20u: { /* local.get */
            uint32_t idx = 0u;
            if (!xw_read_u32_leb(code, clen, &pc, &idx) || idx >= XW_MAX_LOCALS || sp >= XW_MAX_STACK) return -5;
            stack[sp++] = locals[idx];
            break;
        }
        case 0x21u: { /* local.set */
            uint32_t idx = 0u;
            if (!xw_read_u32_leb(code, clen, &pc, &idx) || idx >= XW_MAX_LOCALS || sp == 0u) return -5;
            locals[idx] = stack[--sp];
            break;
        }
        case 0x22u: { /* local.tee */
            uint32_t idx = 0u;
            if (!xw_read_u32_leb(code, clen, &pc, &idx) || idx >= XW_MAX_LOCALS || sp == 0u) return -5;
            locals[idx] = stack[sp - 1u];
            break;
        }
        case 0x28u: { /* i32.load */
            uint32_t align = 0u, off = 0u;
            if (!xw_read_u32_leb(code, clen, &pc, &align) || !xw_read_u32_leb(code, clen, &pc, &off)) return -2;
            if (sp == 0u) return -5;
            uint32_t base = (uint32_t)stack[--sp];
            uint64_t addr = (uint64_t)base + (uint64_t)off;
            if (addr + 4u > (uint64_t)m->mem_len) return -5;
            uint32_t u = (uint32_t)m->mem[addr] | ((uint32_t)m->mem[addr + 1u] << 8) |
                         ((uint32_t)m->mem[addr + 2u] << 16) | ((uint32_t)m->mem[addr + 3u] << 24);
            int32_t sv = 0;
            memcpy(&sv, &u, sizeof(sv));
            stack[sp++] = sv;
            break;
        }
        case 0x36u: { /* i32.store */
            uint32_t align = 0u, off = 0u;
            if (!xw_read_u32_leb(code, clen, &pc, &align) || !xw_read_u32_leb(code, clen, &pc, &off)) return -2;
            if (sp < 2u) return -5;
            uint32_t val = (uint32_t)stack[--sp];
            uint32_t base = (uint32_t)stack[--sp];
            uint64_t addr = (uint64_t)base + (uint64_t)off;
            if (addr + 4u > (uint64_t)m->mem_len) return -5;
            m->mem[addr + 0u] = (uint8_t)(val & 0xFFu);
            m->mem[addr + 1u] = (uint8_t)((val >> 8) & 0xFFu);
            m->mem[addr + 2u] = (uint8_t)((val >> 16) & 0xFFu);
            m->mem[addr + 3u] = (uint8_t)((val >> 24) & 0xFFu);
            break;
        }
        case 0x41u: { /* i32.const */
            int32_t imm = 0;
            if (!xw_read_i32_leb(code, clen, &pc, &imm) || sp >= XW_MAX_STACK) return -5;
            stack[sp++] = imm;
            break;
        }
        case 0x45u: /* i32.eqz */
            if (sp == 0u) return -5;
            stack[sp - 1u] = (stack[sp - 1u] == 0) ? 1 : 0;
            break;
        default: {
            if (sp < 2u) return -5;
            int32_t b = stack[--sp], a = stack[--sp];
            uint32_t ua = (uint32_t)a, ub = (uint32_t)b, ur = 0u;
            int32_t r = 0;
            if (op >= 0x46u && op <= 0x4Fu) {
                switch (op) {
                case 0x46u: r = (a == b); break;
                case 0x47u: r = (a != b); break;
                case 0x48u: r = (a < b); break;
                case 0x49u: r = (ua < ub); break;
                case 0x4Au: r = (a > b); break;
                case 0x4Bu: r = (ua > ub); break;
                case 0x4Cu: r = (a <= b); break;
                case 0x4Du: r = (ua <= ub); break;
                case 0x4Eu: r = (a >= b); break;
                case 0x4Fu: r = (ua >= ub); break;
                default: return -5;
                }
            } else {
                switch (op) {
                case 0x6Au: ur = ua + ub; memcpy(&r, &ur, sizeof(r)); break;
                case 0x6Bu: ur = ua - ub; memcpy(&r, &ur, sizeof(r)); break;
                case 0x6Cu: ur = ua * ub; memcpy(&r, &ur, sizeof(r)); break;
                case 0x6Du:
                    if (b == 0 || (a == INT32_MIN && b == -1)) return -5;
                    r = a / b;
                    break;
                case 0x6Eu:
                    if (ub == 0u) return -5;
                    ur = ua / ub;
                    memcpy(&r, &ur, sizeof(r));
                    break;
                case 0x6Fu:
                    if (b == 0) return -5;
                    r = (a == INT32_MIN && b == -1) ? 0 : (a % b);
                    break;
                case 0x70u:
                    if (ub == 0u) return -5;
                    ur = ua % ub;
                    memcpy(&r, &ur, sizeof(r));
                    break;
                case 0x71u: ur = ua & ub; memcpy(&r, &ur, sizeof(r)); break;
                case 0x72u: ur = ua | ub; memcpy(&r, &ur, sizeof(r)); break;
                case 0x73u: ur = ua ^ ub; memcpy(&r, &ur, sizeof(r)); break;
                case 0x74u: ur = ua << (ub & 31u); memcpy(&r, &ur, sizeof(r)); break;
                case 0x75u: {
                    unsigned s = ub & 31u;
                    ur = (s == 0u) ? ua : ((ua >> s) | ((ua & 0x80000000u) ? (~0u << (32u - s)) : 0u));
                    memcpy(&r, &ur, sizeof(r));
                    break;
                }
                case 0x76u: ur = ua >> (ub & 31u); memcpy(&r, &ur, sizeof(r)); break;
                case 0x77u: {
                    unsigned s = ub & 31u;
                    ur = s ? ((ua << s) | (ua >> (32u - s))) : ua;
                    memcpy(&r, &ur, sizeof(r));
                    break;
                }
                case 0x78u: {
                    unsigned s = ub & 31u;
                    ur = s ? ((ua >> s) | (ua << (32u - s))) : ua;
                    memcpy(&r, &ur, sizeof(r));
                    break;
                }
                default: return -5;
                }
            }
            stack[sp++] = r;
            break;
        }
        }
    }

done_func:
    if (out_res) {
        *out_res = (ty->n_results == 1u && sp > 0u) ? stack[sp - 1u] : 0;
    }
    return 0;
}

XENO_KERNEL_API int xl_wasm_run(
    const uint8_t *wasm_bytes,
    size_t wasm_len,
    const char *func_name,
    int32_t arg0,
    int32_t arg1,
    int32_t *out_result
) {
    if (!wasm_bytes || !func_name || wasm_len < 8u) return -1;
    if (wasm_bytes[0] != 0x00u || wasm_bytes[1] != 0x61u ||
        wasm_bytes[2] != 0x73u || wasm_bytes[3] != 0x6Du ||
        wasm_bytes[4] != 0x01u || wasm_bytes[5] != 0x00u ||
        wasm_bytes[6] != 0x00u || wasm_bytes[7] != 0x00u) {
        return -1;
    }

    xw_mod *m = (xw_mod *)calloc(1u, sizeof(xw_mod));
    if (!m) return -1;
    m->fuel = XW_FUEL_CAP;

    size_t fn_len = strlen(func_name);
    int export_fi = -1;
    size_t pos = 8u;
    int rc = 0;

    while (pos < wasm_len) {
        uint8_t sec_id = wasm_bytes[pos++];
        uint32_t sec_sz = 0u;
        if (!xw_read_u32_leb(wasm_bytes, wasm_len, &pos, &sec_sz) || sec_sz > wasm_len - pos) {
            rc = -2;
            goto cleanup;
        }
        size_t sec_end = pos + (size_t)sec_sz;
        size_t p = pos;

        if (sec_id == 1u) { /* Type */
            uint32_t cnt = 0u;
            if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &cnt) || cnt > XW_MAX_TYPES) { rc = -2; goto cleanup; }
            for (uint32_t i = 0u; i < cnt; i++) {
                if (p >= sec_end || wasm_bytes[p++] != 0x60u) { rc = -2; goto cleanup; }
                uint32_t np = 0u, nr = 0u;
                if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &np) || np > XW_MAX_PARAMS || np > sec_end - p) { rc = -2; goto cleanup; }
                for (uint32_t k = 0u; k < np; k++) {
                    if (wasm_bytes[p++] != 0x7Fu) { rc = -2; goto cleanup; }
                }
                if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &nr) || nr > 1u || nr > sec_end - p) { rc = -2; goto cleanup; }
                for (uint32_t k = 0u; k < nr; k++) {
                    if (wasm_bytes[p++] != 0x7Fu) { rc = -2; goto cleanup; }
                }
                m->types[i].n_params = (uint8_t)np;
                m->types[i].n_results = (uint8_t)nr;
            }
            m->n_types = cnt;
        } else if (sec_id == 3u) { /* Function */
            uint32_t cnt = 0u;
            if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &cnt) || cnt > XW_MAX_FUNCS) { rc = -2; goto cleanup; }
            for (uint32_t i = 0u; i < cnt; i++) {
                uint32_t ti = 0u;
                if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &ti) || ti >= m->n_types) { rc = -2; goto cleanup; }
                m->funcs[i].type_idx = ti;
            }
            m->n_funcs = cnt;
        } else if (sec_id == 5u) { /* Memory */
            uint32_t cnt = 0u;
            if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &cnt) || cnt > 1u) { rc = -2; goto cleanup; }
            if (cnt == 1u) {
                if (p >= sec_end) { rc = -2; goto cleanup; }
                uint8_t flags = wasm_bytes[p++];
                uint32_t min_p = 0u, max_p = 0u;
                if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &min_p)) { rc = -2; goto cleanup; }
                if (flags & 1u) {
                    if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &max_p)) { rc = -2; goto cleanup; }
                }
                if (min_p > 1u) { rc = -5; goto cleanup; }
                m->mem_len = (size_t)min_p * XW_MEM_CAP;
            }
        } else if (sec_id == 7u) { /* Export */
            uint32_t cnt = 0u;
            if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &cnt)) { rc = -2; goto cleanup; }
            for (uint32_t i = 0u; i < cnt; i++) {
                uint32_t nl = 0u, idx = 0u;
                if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &nl) || nl > sec_end - p) { rc = -2; goto cleanup; }
                const uint8_t *name = wasm_bytes + p;
                p += (size_t)nl;
                if (p >= sec_end) { rc = -2; goto cleanup; }
                uint8_t kind = wasm_bytes[p++];
                if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &idx)) { rc = -2; goto cleanup; }
                if (kind == 0u && nl == fn_len && memcmp(name, func_name, fn_len) == 0) {
                    export_fi = (int)idx;
                }
            }
        } else if (sec_id == 10u) { /* Code */
            uint32_t cnt = 0u;
            if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &cnt) || cnt != m->n_funcs) { rc = -2; goto cleanup; }
            for (uint32_t i = 0u; i < cnt; i++) {
                uint32_t bsz = 0u;
                if (!xw_read_u32_leb(wasm_bytes, sec_end, &p, &bsz) || bsz > sec_end - p) { rc = -2; goto cleanup; }
                size_t bend = p + (size_t)bsz;
                uint32_t ng = 0u, extra = 0u;
                if (!xw_read_u32_leb(wasm_bytes, bend, &p, &ng)) { rc = -2; goto cleanup; }
                for (uint32_t g = 0u; g < ng; g++) {
                    uint32_t lcnt = 0u;
                    if (!xw_read_u32_leb(wasm_bytes, bend, &p, &lcnt) || p >= bend || wasm_bytes[p++] != 0x7Fu) {
                        rc = -2;
                        goto cleanup;
                    }
                    if (lcnt > XW_MAX_LOCALS - extra) { rc = -2; goto cleanup; }
                    extra += lcnt;
                }
                m->funcs[i].extra_locals = extra;
                m->funcs[i].code = wasm_bytes + p;
                m->funcs[i].code_len = bend - p;
                p = bend;
            }
        }
        pos = sec_end;
    }

    if (export_fi < 0 || (uint32_t)export_fi >= m->n_funcs) {
        rc = -3;
        goto cleanup;
    }
    rc = xw_exec_func(m, (uint32_t)export_fi, arg0, arg1, 0, out_result);

cleanup:
    free(m);
    return rc;
}
