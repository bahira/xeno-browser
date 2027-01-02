/* =========================================================================
 * tools/xeno_xl_cli.c — Zero-dependency standalone C99 XL-Engine CLI
 *
 * Designed to compile with GCC -O3, Clang -O3, AND FTLC 0.4.28 -O3 (static
 * standalone binary exploiting FTLC's 1.36x-2.36x parser/layout speedup).
 *
 * Usage:
 *   xeno-xl-cli dom    <file.html>
 *   xeno-xl-cli css    <file.css>
 *   xeno-xl-cli shield <file.html>
 *   xeno-xl-cli render <file.html> <out.xmg|out.ppm> [--css f.css] [--size WxH] [--scroll Y] [--text label]
 * ========================================================================= */

#define _POSIX_C_SOURCE 200809L

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "xeno_kernels.h"

#define XL_CLI_MAX_FILE (16u * 1024u * 1024u)

static uint8_t *read_entire_file(const char *path, size_t *len_out) {
    *len_out = 0u;
    FILE *fp = fopen(path, "rb");
    if (!fp) return NULL;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return NULL; }
    long sz = ftell(fp);
    if (sz < 0 || (size_t)sz > XL_CLI_MAX_FILE) { fclose(fp); return NULL; }
    if (fseek(fp, 0, SEEK_SET) != 0) { fclose(fp); return NULL; }
    size_t n = (size_t)sz;
    uint8_t *buf = (uint8_t *)malloc(n > 0u ? n : 1u);
    if (!buf) { fclose(fp); return NULL; }
    if (n > 0u && fread(buf, 1u, n, fp) != n) {
        free(buf);
        fclose(fp);
        return NULL;
    }
    fclose(fp);
    *len_out = n;
    return buf;
}

static int write_entire_file(const char *path, const uint8_t *data, size_t n) {
    FILE *fp = fopen(path, "wb");
    if (!fp) return 0;
    int ok = (n == 0u || fwrite(data, 1u, n, fp) == n);
    if (fclose(fp) != 0) ok = 0;
    return ok;
}

static int ends_with_ci(const char *s, const char *suffix) {
    size_t sn = strlen(s), fn = strlen(suffix);
    if (sn < fn) return 0;
    const char *p = s + (sn - fn);
    for (size_t i = 0u; i < fn; i++) {
        char a = p[i], b = suffix[i];
        if (a >= 'A' && a <= 'Z') a = (char)(a + 32);
        if (b >= 'A' && b <= 'Z') b = (char)(b + 32);
        if (a != b) return 0;
    }
    return 1;
}

static int parse_size_arg(const char *s, uint32_t *w_out, uint32_t *h_out) {
    unsigned long w = 0ul, h = 0ul;
    const char *x = strchr(s, 'x');
    if (!x) x = strchr(s, 'X');
    if (!x) return 0;
    w = strtoul(s, NULL, 10);
    h = strtoul(x + 1, NULL, 10);
    if (w < 16ul || w > 8192ul || h < 16ul || h > 8192ul) return 0;
    *w_out = (uint32_t)w;
    *h_out = (uint32_t)h;
    return 1;
}

static int write_ppm_rgba(const char *path, const uint8_t *fb, uint32_t w, uint32_t h) {
    FILE *fp = fopen(path, "wb");
    if (!fp) return 0;
    if (fprintf(fp, "P6\n%u %u\n255\n", (unsigned)w, (unsigned)h) < 0) {
        fclose(fp);
        return 0;
    }
    size_t row_rgb = (size_t)w * 3u;
    uint8_t *row = (uint8_t *)malloc(row_rgb);
    if (!row) { fclose(fp); return 0; }
    int ok = 1;
    for (uint32_t y = 0u; y < h && ok; y++) {
        const uint8_t *src = fb + (size_t)y * (size_t)w * 4u;
        for (uint32_t x = 0u; x < w; x++) {
            row[(size_t)x * 3u + 0u] = src[(size_t)x * 4u + 0u];
            row[(size_t)x * 3u + 1u] = src[(size_t)x * 4u + 1u];
            row[(size_t)x * 3u + 2u] = src[(size_t)x * 4u + 2u];
        }
        if (fwrite(row, 1u, row_rgb, fp) != row_rgb) ok = 0;
    }
    free(row);
    if (fclose(fp) != 0) ok = 0;
    return ok;
}

static void print_usage(void) {
    fprintf(
        stderr,
        "Usage:\n"
        "  xeno-xl-cli dom    <file.html>\n"
        "  xeno-xl-cli css    <file.css>\n"
        "  xeno-xl-cli shield <file.html>\n"
        "  xeno-xl-cli render <file.html> <out.xmg|out.ppm> [--css f.css] [--size WxH] [--scroll Y] [--text label]\n"
    );
}

int main(int argc, char **argv) {
    if (argc < 3) {
        print_usage();
        return 2;
    }
    const char *cmd = argv[1];

    if (strcmp(cmd, "dom") == 0) {
        size_t n = 0u;
        uint8_t *html = read_entire_file(argv[2], &n);
        if (!html) { fprintf(stderr, "Cannot read %s\n", argv[2]); return 1; }
        size_t nodes = xl_dom_node_count(html, n);
        size_t cap = n * 4u + 65536u;
        uint8_t *out = (uint8_t *)malloc(cap);
        if (!out) { free(html); return 1; }
        size_t written = xl_dom_dump(html, n, out, cap);
        printf("XL_CLI_DOM|bytes=%zu|nodes=%zu|dump_bytes=%zu\n", n, nodes, written);
        free(out);
        free(html);
        return 0;
    }

    if (strcmp(cmd, "css") == 0) {
        size_t n = 0u;
        uint8_t *css = read_entire_file(argv[2], &n);
        if (!css) { fprintf(stderr, "Cannot read %s\n", argv[2]); return 1; }
        size_t rules = xl_css_rule_count(css, n);
        size_t cap = n * 4u + 65536u;
        uint8_t *out = (uint8_t *)malloc(cap);
        if (!out) { free(css); return 1; }
        size_t written = xl_css_parse_rules(css, n, out, cap);
        printf("XL_CLI_CSS|bytes=%zu|rules=%zu|dump_bytes=%zu\n", n, rules, written);
        free(out);
        free(css);
        return 0;
    }

    if (strcmp(cmd, "shield") == 0) {
        size_t n = 0u;
        uint8_t *html = read_entire_file(argv[2], &n);
        if (!html) { fprintf(stderr, "Cannot read %s\n", argv[2]); return 1; }
        uint8_t *out = (uint8_t *)malloc(n > 0u ? n : 1u);
        if (!out) { free(html); return 1; }
        int32_t blocked = 0;
        size_t clean = xl_html_shield_strip_bounded(html, n, out, n, &blocked);
        printf("XL_CLI_SHIELD|in=%zu|out=%zu|blocked=%d\n", n, clean, (int)blocked);
        free(out);
        free(html);
        return 0;
    }

    if (strcmp(cmd, "render") == 0) {
        if (argc < 4) { print_usage(); return 2; }
        const char *html_path = argv[2];
        const char *out_path = argv[3];
        const char *css_path = NULL;
        const char *overlay_text = NULL;
        uint32_t w = 1200u, h = 800u;
        float scroll_y = 0.0f;

        for (int i = 4; i < argc; i++) {
            if (strcmp(argv[i], "--css") == 0 && i + 1 < argc) {
                css_path = argv[++i];
            } else if (strcmp(argv[i], "--size") == 0 && i + 1 < argc) {
                if (!parse_size_arg(argv[++i], &w, &h)) {
                    fprintf(stderr, "Invalid --size (expected WxH)\n");
                    return 2;
                }
            } else if (strcmp(argv[i], "--scroll") == 0 && i + 1 < argc) {
                scroll_y = (float)atof(argv[++i]);
            } else if (strcmp(argv[i], "--text") == 0) {
                if (i + 1 < argc && argv[i + 1][0] != '-') {
                    overlay_text = argv[++i];
                }
            }
        }

        size_t hn = 0u, cn = 0u;
        uint8_t *html = read_entire_file(html_path, &hn);
        if (!html) { fprintf(stderr, "Cannot read %s\n", html_path); return 1; }
        uint8_t *css = css_path ? read_entire_file(css_path, &cn) : NULL;

        size_t fb_sz = (size_t)w * (size_t)h * 4u;
        uint8_t *fb = (uint8_t *)calloc(fb_sz, 1u);
        if (!fb) { free(html); free(css); return 1; }

        size_t vis = 0u;
        int painted = xl_layout_paint_doc(html, hn, css, cn, fb, w, h, scroll_y, &vis);
        size_t glyphs = 0u;
        if (overlay_text && overlay_text[0] != '\0') {
            glyphs = xl_paint_text(
                fb, w, h, 16.0f, 16.0f,
                (const uint8_t *)overlay_text, strlen(overlay_text),
                0xFFF2C97Du, 2u
            );
        }

        int ok = 0;
        size_t out_bytes = 0u;
        if (ends_with_ci(out_path, ".ppm")) {
            ok = write_ppm_rgba(out_path, fb, w, h);
            out_bytes = (size_t)w * (size_t)h * 3u;
        } else {
            size_t bound = xeno_media_image_bound(w, h, 4u);
            uint8_t *xmg = (uint8_t *)malloc(bound);
            if (xmg) {
                out_bytes = xeno_media_pack_image(fb, w, h, 4u, xmg, bound);
                if (out_bytes > 0u) ok = write_entire_file(out_path, xmg, out_bytes);
                free(xmg);
            }
        }
        printf(
            "XL_CLI_RENDER|viewport=%ux%u|visible=%zu|painted=%d|glyphs=%zu|out_bytes=%zu|ok=%d\n",
            (unsigned)w, (unsigned)h, vis, painted, glyphs, out_bytes, ok
        );
        free(fb);
        free(css);
        free(html);
        return ok ? 0 : 1;
    }

    print_usage();
    return 2;
}
