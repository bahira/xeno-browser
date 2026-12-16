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
    int skip_depth = 0;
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
                if (skip_depth > 0) skip_depth--;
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
            if (!self_close) {
                if (oid == 1 || oid == 2) {
                    if (skip_depth == 0) raw_tag_id = oid;
                    else skip_depth++;
                } else {
                    skip_depth++;
                }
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
