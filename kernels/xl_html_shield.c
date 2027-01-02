/* =========================================================================
 * kernels/xl_html_shield.c — Native C99 Lowering of kernels/html_shield.xl
 *
 * Single-pass O(N) zero-allocation HTML bloat & chrome stripper.
 * Strips <script>, <style>, <noscript>, <svg>, <template>, <nav>, <header>,
 * <footer>, <aside>, <form>, and <!-- ... --> comments at >300 MB/s before
 * semantic parsing.
 *
 * Build:
 *   Linux:   cc  -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_html_shield.c -o kernels/libxl_html_shield.so
 *   macOS:   cc  -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xl_html_shield.c -o kernels/libxl_html_shield.dylib
 *   Windows: gcc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared kernels/xl_html_shield.c -o kernels/xl_html_shield.dll
 * ========================================================================= */

#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "xeno_kernels.h"

#define XL_SKIP_STACK_CAP 64
#define XL_NUM_SKIP_TAGS  10

static inline uint8_t xl_lower(uint8_t c) {
    return (c >= 'A' && c <= 'Z') ? (uint8_t)(c + 32u) : c;
}

static inline int xl_is_tag_delim(uint8_t c) {
    return (c == '>' || c == '/' || c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f');
}

static inline int xl_is_ascii_ws(uint8_t c) {
    return (c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v');
}

/* Match tag name case-insensitively at s[0..rem-1]; returns tag ID (1..10) or 0.
 * ID 1 = script, 2 = style (raw-text tags: only closed by matching </script> or </style>),
 * ID 3..10 = nestable skip tags. */
static int xl_match_skip_tag(const uint8_t *s, size_t rem, size_t *tag_len_out) {
    static const char *const TAGS[XL_NUM_SKIP_TAGS] = {
        "script", "style", "noscript", "svg", "template",
        "nav", "header", "footer", "aside", "form"
    };
    static const size_t LENS[XL_NUM_SKIP_TAGS] = { 6u, 5u, 8u, 3u, 8u, 3u, 6u, 6u, 5u, 4u };

    for (int id = 0; id < XL_NUM_SKIP_TAGS; id++) {
        size_t tl = LENS[id];
        if (rem > tl && xl_is_tag_delim(s[tl])) {
            int ok = 1;
            for (size_t k = 0u; k < tl; k++) {
                if (xl_lower(s[k]) != (uint8_t)TAGS[id][k]) {
                    ok = 0;
                    break;
                }
            }
            if (ok) {
                if (tag_len_out) *tag_len_out = tl;
                return id + 1;
            }
        }
    }
    return 0;
}

/* Advance past '>' of a tag, respecting quotes when not inside raw-text mode. */
static size_t xl_find_tag_end(const uint8_t *html, size_t n, size_t pos, int *self_closing) {
    uint8_t quote = 0u;
    size_t i = pos;
    while (i < n) {
        uint8_t c = html[i];
        if (quote != 0u) {
            if (c == quote) quote = 0u;
        } else {
            if (c == '"' || c == '\'') {
                quote = c;
            } else if (c == '>') {
                if (self_closing) {
                    *self_closing = (i > pos && html[i - 1u] == '/');
                }
                return i + 1u;
            }
        }
        i++;
    }
    if (self_closing) *self_closing = 0;
    return n;
}

/* Advance past '>' of a raw-text closing tag without quote tracking. */
static size_t xl_find_tag_end_raw(const uint8_t *html, size_t n, size_t pos) {
    if (pos >= n) return n;
    const uint8_t *gt = (const uint8_t *)memchr(html + pos, '>', n - pos);
    return gt ? (size_t)(gt - html) + 1u : n;
}

/* Copy up to chunk bytes into out (memmove-safe for in-place out == html). */
static size_t xl_emit_bytes(uint8_t *out, size_t o, size_t out_cap, const uint8_t *src, size_t chunk) {
    if (o >= out_cap) return 0u;
    size_t avail = out_cap - o;
    size_t copy_n = (chunk <= avail) ? chunk : avail;
    if (copy_n > 0u) {
        memmove(out + o, src, copy_n);
    }
    return copy_n;
}

XENO_KERNEL_API size_t xl_html_shield_strip_bounded(
    const uint8_t *html,
    size_t n,
    uint8_t *out,
    size_t out_cap,
    int32_t *blocked_out
) {
    if (!html || !out || n == 0u || out_cap == 0u) {
        if (blocked_out) *blocked_out = 0;
        return 0u;
    }

    size_t i = 0u;
    size_t o = 0u;
    int32_t blocked = 0;
    int skip_stack[XL_SKIP_STACK_CAP];
    int skip_depth = 0;
    int overflow_depth = 0;
    int overflow_id_counts[XL_NUM_SKIP_TAGS + 1];
    memset(overflow_id_counts, 0, sizeof(overflow_id_counts));
    int raw_tag_id = 0; /* 1 = inside <script>, 2 = inside <style> */

    while (i < n && o < out_cap) {
        size_t rem = n - i;
        if (html[i] != '<') {
            const uint8_t *next = (const uint8_t *)memchr(html + i, '<', rem);
            size_t chunk = next ? (size_t)(next - (html + i)) : rem;
            if (skip_depth == 0 && raw_tag_id == 0) {
                o += xl_emit_bytes(out, o, out_cap, html + i, chunk);
            }
            i += chunk;
            continue;
        }

        /* Inside <script> or <style>: only exit on matching </script> or </style> */
        if (raw_tag_id != 0) {
            if (rem > 2u && html[i + 1u] == '/') {
                size_t tl = 0u;
                int cid = xl_match_skip_tag(html + i + 2u, rem - 2u, &tl);
                if (cid == raw_tag_id) {
                    i = xl_find_tag_end_raw(html, n, i + 2u + tl);
                    raw_tag_id = 0;
                    continue;
                }
            }
            i++;
            continue;
        }

        /* HTML comment <!-- ... --> */
        if (rem > 3u && html[i + 1u] == '!' && html[i + 2u] == '-' && html[i + 3u] == '-') {
            size_t j = i + 4u;
            int closed = 0;
            while (n - j > 2u) {
                if (html[j] == '-' && html[j + 1u] == '-' && html[j + 2u] == '>') {
                    j += 3u;
                    closed = 1;
                    break;
                }
                j++;
            }
            if (!closed) {
                j = n;
            }
            if (blocked < INT32_MAX) blocked++;
            i = j;
            continue;
        }

        /* Closing tag </...> */
        if (rem > 1u && html[i + 1u] == '/') {
            size_t tl = 0u;
            int cid = (rem > 2u) ? xl_match_skip_tag(html + i + 2u, rem - 2u, &tl) : 0;
            if (cid != 0) {
                if (overflow_depth > 0) {
                    /* Only decrement overflow for a tag ID actually pushed past stack cap.
                       Never pop skip_stack or clear overflow_depth while overflow tags remain. */
                    if (cid >= 1 && cid <= XL_NUM_SKIP_TAGS && overflow_id_counts[cid] > 0) {
                        overflow_id_counts[cid]--;
                        overflow_depth--;
                    }
                } else {
                    for (int k = skip_depth - 1; k >= 0; k--) {
                        if (skip_stack[k] == cid) {
                            skip_depth = k;
                            break;
                        }
                    }
                }
                i = xl_find_tag_end(html, n, i + 2u + tl, NULL);
                continue;
            }
            size_t end = xl_find_tag_end(html, n, i + 1u, NULL);
            if (skip_depth == 0) {
                o += xl_emit_bytes(out, o, out_cap, html + i, end - i);
            }
            i = end;
            continue;
        }

        /* Opening tag <...> */
        size_t tl = 0u;
        int oid = (rem > 1u) ? xl_match_skip_tag(html + i + 1u, rem - 1u, &tl) : 0;
        if (oid != 0) {
            int self_close = 0;
            size_t end = xl_find_tag_end(html, n, i + 1u + tl, &self_close);
            if (blocked < INT32_MAX) blocked++;
            /* HTML5 raw-text elements (<script>, <style>) are never self-closing and
               must always enter raw_tag_id even when nested inside <noscript> etc. */
            if (oid == 1 || oid == 2) {
                raw_tag_id = oid;
            } else if (!self_close) {
                if (skip_depth < XL_SKIP_STACK_CAP) {
                    skip_stack[skip_depth++] = oid;
                } else if (overflow_depth < INT_MAX && oid >= 1 && oid <= XL_NUM_SKIP_TAGS) {
                    overflow_depth++;
                    overflow_id_counts[oid]++;
                }
            }
            i = end;
            continue;
        }

        size_t end = xl_find_tag_end(html, n, i + 1u, NULL);
        if (skip_depth == 0) {
            o += xl_emit_bytes(out, o, out_cap, html + i, end - i);
        }
        i = end;
    }

    if (blocked_out) *blocked_out = blocked;
    return o;
}

XENO_KERNEL_API size_t xl_html_shield_strip(
    const uint8_t *html,
    size_t n,
    uint8_t *out,
    int32_t *blocked_out
) {
    return xl_html_shield_strip_bounded(html, n, out, n, blocked_out);
}

/* =========================================================================
 * Native C99 Zero-Allocation Live URL Ad/Tracker Shield (<200 ns/call)
 * Used by WebView2 WebResourceRequested filter for zero-lag Live browsing.
 * ========================================================================= */
static int xl_host_ends_with(const uint8_t *host, size_t hlen, const char *dom, size_t dlen) {
    if (hlen < dlen) return 0;
    if (hlen > dlen && host[hlen - dlen - 1u] != '.') return 0;
    const uint8_t *tail = host + (hlen - dlen);
    for (size_t k = 0u; k < dlen; k++) {
        if (xl_lower(tail[k]) != (uint8_t)dom[k]) return 0;
    }
    return 1;
}

static int xl_contains_ci(const uint8_t *hay, size_t hlen, const char *needle, size_t nlen) {
    if (nlen == 0u || hlen < nlen) return 0;
    size_t limit = hlen - nlen;
    for (size_t i = 0u; i <= limit; i++) {
        size_t k = 0u;
        while (k < nlen && xl_lower(hay[i + k]) == (uint8_t)needle[k]) k++;
        if (k == nlen) return 1;
    }
    return 0;
}

static int xl_extract_url_host_and_path(
    const uint8_t *url,
    size_t n,
    const uint8_t **host_out,
    size_t *hlen_out,
    const uint8_t **path_out,
    size_t *plen_out
) {
    if (!url) return 0;
    while (n > 0u && xl_is_ascii_ws(url[0])) {
        url++;
        n--;
    }
    while (n > 0u && xl_is_ascii_ws(url[n - 1u])) {
        n--;
    }
    if (n < 4u) return 0;
    size_t pos = 0u;
    /* Support http://, https://, and protocol-relative //host URLs */
    if (n >= 8u && xl_lower(url[0]) == 'h' && xl_lower(url[1]) == 't' &&
        xl_lower(url[2]) == 't' && xl_lower(url[3]) == 'p') {
        if (xl_lower(url[4]) == 's' && url[5] == ':' && url[6] == '/' && url[7] == '/') {
            pos = 8u;
        } else if (url[4] == ':' && url[5] == '/' && url[6] == '/') {
            pos = 7u;
        } else {
            return 0;
        }
    } else if (url[0] == '/' && url[1] == '/') {
        pos = 2u;
    } else {
        return 0;
    }

    size_t auth_end = pos;
    while (auth_end < n && url[auth_end] != '/' && url[auth_end] != '\\' &&
           url[auth_end] != '?' && url[auth_end] != '#') {
        auth_end++;
    }
    /* RFC 3986 userinfo: ignore everything up to the last '@' in authority */
    size_t hstart = pos;
    for (size_t k = pos; k < auth_end; k++) {
        if (url[k] == '@') hstart = k + 1u;
    }
    /* Handle bracketed IPv6 literal hosts (e.g. [::1]:8080) */
    size_t hend = hstart;
    if (hstart < auth_end && url[hstart] == '[') {
        size_t close_b = hstart + 1u;
        while (close_b < auth_end && url[close_b] != ']') {
            close_b++;
        }
        if (close_b >= auth_end) {
            return 0;
        }
        hend = close_b + 1u;
    } else {
        while (hend < auth_end && url[hend] != ':') {
            hend++;
        }
    }
    size_t hlen = hend - hstart;
    const uint8_t *host = url + hstart;
    /* Strip trailing FQDN dot(s) so doubleclick.net. matches doubleclick.net */
    while (hlen > 0u && host[hlen - 1u] == '.') {
        hlen--;
    }
    if (hlen == 0u) return 0;

    *host_out = host;
    *hlen_out = hlen;

    size_t pstart = auth_end;
    if (pstart < n && (url[pstart] == '/' || url[pstart] == '\\')) {
        size_t pend = pstart;
        while (pend < n && url[pend] != '?' && url[pend] != '#') pend++;
        *path_out = url + pstart;
        *plen_out = pend - pstart;
    } else {
        *path_out = NULL;
        *plen_out = 0u;
    }
    return 1;
}

XENO_KERNEL_API int xl_url_is_blocked(const uint8_t *url, size_t n) {
    const uint8_t *host = NULL;
    size_t hlen = 0u;
    const uint8_t *path = NULL;
    size_t plen = 0u;
    if (!xl_extract_url_host_and_path(url, n, &host, &hlen, &path, &plen)) {
        return 0;
    }

    /* Fast allowlist: localhost, 127.0.0.1, and [::1] skip all checks;
       githubassets.com skips AD_DOMAINS only so /pagead/ path checks still run. */
    if ((hlen == 9u && xl_host_ends_with(host, hlen, "localhost", 9u)) ||
        (hlen == 9u && xl_host_ends_with(host, hlen, "127.0.0.1", 9u)) ||
        (hlen == 5u && xl_host_ends_with(host, hlen, "[::1]", 5u))) {
        return 0;
    }
    int skip_ad_domains = xl_host_ends_with(host, hlen, "githubassets.com", 16u);

    if (!skip_ad_domains) {
        static const char *const AD_DOMAINS[] = {
            "doubleclick.net", "googlesyndication.com", "googleadservices.com",
            "googletagmanager.com", "google-analytics.com", "analytics.google.com",
            "facebook.net", "ads.twitter.com", "ads-twitter.com",
            "taboola.com", "outbrain.com", "criteo.com", "adnxs.com",
            "scorecardresearch.com", "quantserve.com", "hotjar.com",
            "mixpanel.com", "segment.io", "amplitude.com", "newrelic.com",
            "sentry.io", "amazon-adsystem.com", "pubmatic.com",
            "rubiconproject.com", "openx.net", "casalemedia.com",
            "adsrvr.org", "moatads.com", "ads.tiktok.com", "ads.linkedin.com",
            "adservice.google.com"
        };
        const size_t n_doms = sizeof(AD_DOMAINS) / sizeof(AD_DOMAINS[0]);
        for (size_t d = 0u; d < n_doms; d++) {
            if (xl_host_ends_with(host, hlen, AD_DOMAINS[d], strlen(AD_DOMAINS[d]))) {
                return 1;
            }
        }
    }

    /* Check path portion for YouTube/Web ad endpoints */
    if (path && plen > 0u) {
        static const char *const AD_PATHS[] = {
            "/pagead/", "/api/stats/ads", "/ptracking", "/adserver", "/doubleclick", "/ads/js/"
        };
        const size_t n_paths = sizeof(AD_PATHS) / sizeof(AD_PATHS[0]);
        for (size_t p = 0u; p < n_paths; p++) {
            if (xl_contains_ci(path, plen, AD_PATHS[p], strlen(AD_PATHS[p]))) {
                return 1;
            }
        }
    }
    return 0;
}

/* Matches newline-delimited ABP-style domain/exception rules (||domain^, @@||allow^).
 * Exception rules (@@||...) always override matching block rules.
 * Returns 1 if blocked, 0 if allowed or invalid input. */
XENO_KERNEL_API int xl_url_rules_match(
    const uint8_t *url,
    size_t url_n,
    const uint8_t *rules,
    size_t rules_n
) {
    if (!url || !rules || url_n == 0u || rules_n == 0u) return 0;

    const uint8_t *host = NULL;
    size_t hlen = 0u;
    const uint8_t *path = NULL;
    size_t plen = 0u;
    if (!xl_extract_url_host_and_path(url, url_n, &host, &hlen, &path, &plen)) {
        return 0;
    }

    int blocked = 0;
    size_t i = 0u;
    while (i < rules_n) {
        size_t line_s = i;
        while (i < rules_n && rules[i] != '\n' && rules[i] != '\r') i++;
        size_t line_e = i;
        while (i < rules_n && (rules[i] == '\n' || rules[i] == '\r')) i++;

        while (line_s < line_e && xl_is_ascii_ws(rules[line_s])) line_s++;
        while (line_e > line_s && xl_is_ascii_ws(rules[line_e - 1u])) line_e--;
        size_t ln = line_e - line_s;
        if (ln == 0u) continue;

        const uint8_t *ln_p = rules + line_s;
        if (ln_p[0] == '!' || ln_p[0] == '#' || ln_p[0] == '[') continue;

        int is_exc = 0;
        if (ln >= 2u && ln_p[0] == '@' && ln_p[1] == '@') {
            is_exc = 1;
            ln_p += 2u;
            ln -= 2u;
        }
        if (ln < 3u || ln_p[0] != '|' || ln_p[1] != '|') continue;
        ln_p += 2u;
        ln -= 2u;

        size_t dom_end = 0u;
        while (dom_end < ln && ln_p[dom_end] != '^' && ln_p[dom_end] != '/' &&
               ln_p[dom_end] != '$' && !xl_is_ascii_ws(ln_p[dom_end])) {
            dom_end++;
        }
        size_t dlen = dom_end;
        while (dlen > 0u && ln_p[dlen - 1u] == '.') dlen--;
        if (dlen == 0u) continue;

        if (!xl_host_ends_with(host, hlen, (const char *)ln_p, dlen)) continue;

        /* Optional path fragment after domain (e.g. ||example.com/ads^) */
        int matched = 1;
        if (dom_end < ln && ln_p[dom_end] == '/') {
            size_t ps = dom_end;
            size_t pe = ps;
            while (pe < ln && ln_p[pe] != '^' && ln_p[pe] != '$') pe++;
            size_t pat_plen = pe - ps;
            if (pat_plen > 0u) {
                if (!path || plen < pat_plen ||
                    !xl_contains_ci(path, plen, (const char *)(ln_p + ps), pat_plen)) {
                    matched = 0;
                }
            }
        }

        if (matched) {
            if (is_exc) return 0;
            blocked = 1;
        }
    }
    return blocked;
}
