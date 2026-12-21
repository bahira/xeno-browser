/* =========================================================================
 * kernels/xl_html_shield.c — Native C99 Lowering of kernels/html_shield.xl
 *
 * Single-pass O(N) zero-allocation HTML bloat & chrome stripper.
 * Strips <script>, <style>, <noscript>, <svg>, <template>, <nav>, <header>,
 * <footer>, <aside>, <form>, and <!-- ... --> comments at >300 MB/s before
 * semantic parsing.
 *
 * Build:
 *   Windows: gcc -O3 -Wall -Wextra -Werror -shared kernels/xl_html_shield.c -o kernels/xl_html_shield.dll
 *   Linux:   cc  -O3 -Wall -Wextra -Werror -shared -fPIC kernels/xl_html_shield.c -o kernels/libxl_html_shield.so
 *   macOS:   cc  -O3 -Wall -Wextra -Werror -shared -fPIC kernels/xl_html_shield.c -o kernels/libxl_html_shield.dylib
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef _WIN32
#define XL_SHIELD_API __declspec(dllexport)
#else
#define XL_SHIELD_API __attribute__((visibility("default")))
#endif

static inline uint8_t xl_lower(uint8_t c) {
    return (c >= 'A' && c <= 'Z') ? (uint8_t)(c + 32u) : c;
}

static inline int xl_is_tag_delim(uint8_t c) {
    return (c == '>' || c == '/' || c == ' ' || c == '\t' || c == '\n' || c == '\r');
}

/* Match tag name case-insensitively at s[0..len-1]; returns tag ID (1..10) or 0.
 * ID 1 = script, 2 = style (raw-text tags: only closed by matching </script> or </style>),
 * ID 3..10 = nestable skip tags. */
static int xl_match_skip_tag(const uint8_t *s, size_t rem, size_t *tag_len_out) {
    static const char *const TAGS[10] = {
        "script", "style", "noscript", "svg", "template",
        "nav", "header", "footer", "aside", "form"
    };
    static const size_t LENS[10] = { 6, 5, 8, 3, 8, 3, 6, 6, 5, 4 };

    for (int id = 0; id < 10; id++) {
        size_t tl = LENS[id];
        if (rem > tl && xl_is_tag_delim(s[tl])) {
            int ok = 1;
            for (size_t k = 0; k < tl; k++) {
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
    uint8_t quote = 0;
    size_t i = pos;
    while (i < n) {
        uint8_t c = html[i];
        if (quote) {
            if (c == quote) quote = 0;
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

XL_SHIELD_API size_t xl_html_shield_strip(
    const uint8_t *html,
    size_t n,
    uint8_t *out,
    int32_t *blocked_out
) {
    if (!html || !out || n == 0) {
        if (blocked_out) *blocked_out = 0;
        return 0;
    }

    size_t i = 0;
    size_t o = 0;
    int32_t blocked = 0;
    int skip_stack[64];
    int skip_depth = 0;
    int overflow_depth = 0;
    int raw_tag_id = 0; /* 1 = inside <script>, 2 = inside <style> */

    while (i < n) {
        if (html[i] != '<') {
            if (skip_depth == 0 && raw_tag_id == 0) {
                /* Fast copy until next '<' */
                const uint8_t *next = (const uint8_t *)memchr(html + i, '<', n - i);
                size_t chunk = next ? (size_t)(next - (html + i)) : (n - i);
                memcpy(out + o, html + i, chunk);
                o += chunk;
                i += chunk;
            } else {
                const uint8_t *next = (const uint8_t *)memchr(html + i, '<', n - i);
                i = next ? (size_t)(next - html) : n;
            }
            continue;
        }

        /* Inside <script> or <style>: only exit on matching </script> or </style> */
        if (raw_tag_id != 0) {
            if (i + 2u < n && html[i + 1u] == '/') {
                size_t tl = 0;
                int cid = xl_match_skip_tag(html + i + 2u, n - (i + 2u), &tl);
                if (cid == raw_tag_id) {
                    i = xl_find_tag_end(html, n, i + 2u + tl, NULL);
                    raw_tag_id = 0;
                    continue;
                }
            }
            i++;
            continue;
        }

        /* HTML comment <!-- ... --> */
        if (i + 3u < n && html[i + 1u] == '!' && html[i + 2u] == '-' && html[i + 3u] == '-') {
            size_t j = i + 4u;
            while (j + 2u < n) {
                if (html[j] == '-' && html[j + 1u] == '-' && html[j + 2u] == '>') {
                    j += 3u;
                    break;
                }
                j++;
            }
            if (j + 2u >= n && !(j >= 3u && html[j - 1u] == '>')) j = n;
            blocked++;
            i = j;
            continue;
        }

        /* Closing tag </...> */
        if (i + 1u < n && html[i + 1u] == '/') {
            size_t tl = 0;
            int cid = xl_match_skip_tag(html + i + 2u, n - (i + 2u), &tl);
            if (cid != 0) {
                /* Match closing tag against open skip_stack so e.g. </script> cannot close <nav> */
                int matched = 0;
                for (int k = skip_depth - 1; k >= 0; k--) {
                    if (skip_stack[k] == cid) {
                        skip_depth = k;
                        overflow_depth = 0;
                        matched = 1;
                        break;
                    }
                }
                if (!matched && overflow_depth > 0) overflow_depth--;
                i = xl_find_tag_end(html, n, i + 2u + tl, NULL);
                continue;
            }
            if (skip_depth == 0) {
                size_t end = xl_find_tag_end(html, n, i + 1u, NULL);
                memcpy(out + o, html + i, end - i);
                o += (end - i);
                i = end;
            } else {
                i = xl_find_tag_end(html, n, i + 1u, NULL);
            }
            continue;
        }

        /* Opening tag <...> */
        size_t tl = 0;
        int oid = xl_match_skip_tag(html + i + 1u, n - (i + 1u), &tl);
        if (oid != 0) {
            int self_close = 0;
            size_t end = xl_find_tag_end(html, n, i + 1u + tl, &self_close);
            blocked++;
            /* HTML5 raw-text elements (<script>, <style>) are never self-closing and
               must always enter raw_tag_id even when nested inside <noscript> etc. */
            if (oid == 1 || oid == 2) {
                raw_tag_id = oid;
            } else if (!self_close) {
                if (skip_depth < 64) skip_stack[skip_depth++] = oid;
                else overflow_depth++;
            }
            i = end;
            continue;
        }

        if (skip_depth == 0) {
            size_t end = xl_find_tag_end(html, n, i + 1u, NULL);
            memcpy(out + o, html + i, end - i);
            o += (end - i);
            i = end;
        } else {
            i = xl_find_tag_end(html, n, i + 1u, NULL);
        }
    }

    if (blocked_out) *blocked_out = blocked;
    return o;
}

/* =========================================================================
 * Native C99 Zero-Allocation Live URL Ad/Tracker Shield (<200 ns/call)
 * Used by WebView2 WebResourceRequested filter for zero-lag Live browsing.
 * ========================================================================= */
static int xl_host_ends_with(const uint8_t *host, size_t hlen, const char *dom, size_t dlen) {
    if (hlen < dlen) return 0;
    if (hlen > dlen && host[hlen - dlen - 1u] != '.') return 0;
    const uint8_t *tail = host + (hlen - dlen);
    for (size_t k = 0; k < dlen; k++) {
        if (xl_lower(tail[k]) != (uint8_t)dom[k]) return 0;
    }
    return 1;
}

static int xl_contains_ci(const uint8_t *hay, size_t hlen, const char *needle, size_t nlen) {
    if (nlen == 0 || hlen < nlen) return 0;
    for (size_t i = 0; i + nlen <= hlen; i++) {
        size_t k = 0;
        while (k < nlen && xl_lower(hay[i + k]) == (uint8_t)needle[k]) k++;
        if (k == nlen) return 1;
    }
    return 0;
}

XL_SHIELD_API int xl_url_is_blocked(const uint8_t *url, size_t n) {
    if (!url || n < 4) return 0;
    size_t pos = 0;
    /* Support http://, https://, and protocol-relative //host URLs */
    if (n >= 8 && xl_lower(url[0]) == 'h' && xl_lower(url[1]) == 't' &&
        xl_lower(url[2]) == 't' && xl_lower(url[3]) == 'p') {
        if (xl_lower(url[4]) == 's' && url[5] == ':' && url[6] == '/' && url[7] == '/') {
            pos = 8;
        } else if (url[4] == ':' && url[5] == '/' && url[6] == '/') {
            pos = 7;
        } else {
            return 0;
        }
    } else if (url[0] == '/' && url[1] == '/') {
        pos = 2;
    } else {
        return 0;
    }

    size_t auth_end = pos;
    while (auth_end < n && url[auth_end] != '/' && url[auth_end] != '?' && url[auth_end] != '#') {
        auth_end++;
    }
    /* RFC 3986 userinfo: ignore everything up to the last '@' in authority */
    size_t hstart = pos;
    for (size_t k = pos; k < auth_end; k++) {
        if (url[k] == '@') hstart = k + 1u;
    }
    size_t hend = hstart;
    while (hend < auth_end && url[hend] != ':') {
        hend++;
    }
    size_t hlen = hend - hstart;
    if (hlen == 0) return 0;
    const uint8_t *host = url + hstart;

    /* Fast allowlist: localhost and 127.0.0.1 skip all checks;
       githubassets.com skips AD_DOMAINS only so /pagead/ path checks still run. */
    if ((hlen == 9 && xl_host_ends_with(host, hlen, "localhost", 9)) ||
        (hlen == 9 && xl_host_ends_with(host, hlen, "127.0.0.1", 9))) {
        return 0;
    }
    int skip_ad_domains = xl_host_ends_with(host, hlen, "githubassets.com", 16);

    if (!skip_ad_domains) {

    static const char *const AD_DOMAINS[] = {
        "doubleclick.net", "googlesyndication.com", "googleadservices.com",
        "googletagmanager.com", "google-analytics.com", "analytics.google.com",
        "facebook.net", "ads.twitter.com", "static.ads-twitter.com",
        "taboola.com", "outbrain.com", "criteo.com", "adnxs.com",
        "scorecardresearch.com", "quantserve.com", "hotjar.com",
        "mixpanel.com", "segment.io", "amplitude.com", "newrelic.com",
        "sentry.io", "amazon-adsystem.com", "pubmatic.com",
        "rubiconproject.com", "openx.net", "casalemedia.com",
        "adsrvr.org", "moatads.com", "ads.tiktok.com", "ads.linkedin.com",
        "adservice.google.com"
    };
    const size_t n_doms = sizeof(AD_DOMAINS) / sizeof(AD_DOMAINS[0]);
    for (size_t d = 0; d < n_doms; d++) {
        if (xl_host_ends_with(host, hlen, AD_DOMAINS[d], strlen(AD_DOMAINS[d]))) {
            return 1;
        }
    }
    }

    /* Check path portion for YouTube/Web ad endpoints */
    size_t pstart = hend;
    while (pstart < n && url[pstart] != '/') pstart++;
    if (pstart < n) {
        size_t pend = pstart;
        while (pend < n && url[pend] != '?' && url[pend] != '#') pend++;
        const uint8_t *path = url + pstart;
        size_t plen = pend - pstart;
        static const char *const AD_PATHS[] = {
            "/pagead/", "/api/stats/ads", "/ptracking", "/adserver", "/doubleclick", "/ads/js/"
        };
        const size_t n_paths = sizeof(AD_PATHS) / sizeof(AD_PATHS[0]);
        for (size_t p = 0; p < n_paths; p++) {
            if (xl_contains_ci(path, plen, AD_PATHS[p], strlen(AD_PATHS[p]))) {
                return 1;
            }
        }
    }
    return 0;
}
