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
        "  xeno-xl-cli dom       <file.html>\n"
        "  xeno-xl-cli css       <file.css>\n"
        "  xeno-xl-cli shield    <file.html>\n"
        "  xeno-xl-cli inspect   <file.html> [--css f.css] [--size WxH] [--scroll Y]\n"
        "  xeno-xl-cli svg-boxes <file.html> [-o out.svg | out.svg] [--css f.css] [--size WxH] [--scroll Y]\n"
        "  xeno-xl-cli render    <file.html> [-o out.xmg|out.ppm | out.xmg|out.ppm] [--css f.css] [--size WxH] [--scroll Y] [--text label]\n"
    );
}

static int parse_layout_args(
    int argc, char **argv, int start_idx,
    const char **out_path,
    const char **css_path,
    const char **overlay_text,
    uint32_t *w_out,
    uint32_t *h_out,
    float *scroll_y_out
) {
    for (int i = start_idx; i < argc; i++) {
        const char *a = argv[i];
        if ((strcmp(a, "-o") == 0 || strcmp(a, "--out") == 0) && i + 1 < argc) {
            if (out_path) *out_path = argv[++i];
            else i++;
        } else if (strcmp(a, "--css") == 0 && i + 1 < argc) {
            if (css_path) *css_path = argv[++i];
            else i++;
        } else if (strcmp(a, "--size") == 0 && i + 1 < argc) {
            if (!parse_size_arg(argv[++i], w_out, h_out)) {
                fprintf(stderr, "Invalid --size (expected WxH)\n");
                return 0;
            }
        } else if (strcmp(a, "--scroll") == 0 && i + 1 < argc) {
            if (scroll_y_out) *scroll_y_out = (float)atof(argv[++i]);
            else i++;
        } else if (strcmp(a, "--text") == 0) {
            if (i + 1 < argc && argv[i + 1][0] != '-') {
                if (overlay_text) *overlay_text = argv[++i];
                else i++;
            }
        } else if (a[0] == '-') {
            fprintf(stderr, "Unknown option: %s\n", a);
            return 0;
        } else if (out_path && !(*out_path)) {
            *out_path = a;
        } else {
            fprintf(stderr, "Unexpected positional argument: %s\n", a);
            return 0;
        }
    }
    return 1;
}

static int write_svg_boxes(
    FILE *fp,
    uint32_t w, uint32_t h,
    float scroll_y,
    const float *xs, const float *ys, const float *ws, const float *hs,
    const uint32_t *cs, const uint8_t *vis,
    size_t n
) {
    if (fprintf(
            fp,
            "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"%u\" height=\"%u\" viewBox=\"0 0 %u %u\">\n"
            "<rect x=\"0\" y=\"0\" width=\"%u\" height=\"%u\" fill=\"#06070a\"/>\n",
            (unsigned)w, (unsigned)h, (unsigned)w, (unsigned)h,
            (unsigned)w, (unsigned)h) < 0) {
        return 0;
    }
    for (size_t i = 0u; i < n; i++) {
        if (!vis[i]) continue;
        uint32_t rgb = cs[i] & 0x00FFFFFFu;
        uint32_t a = (cs[i] >> 24) & 0xFFu;
        float op = (float)a / 255.0f;
        float by = ys[i] - scroll_y;
        if (fprintf(
                fp,
                "<rect data-box=\"%zu\" x=\"%.1f\" y=\"%.1f\" width=\"%.1f\" height=\"%.1f\" "
                "fill=\"#%06x\" fill-opacity=\"%.2f\" stroke=\"#f2c97d\" stroke-width=\"1\"/>\n",
                i, (double)xs[i], (double)by, (double)ws[i], (double)hs[i],
                (unsigned)rgb, (double)op) < 0) {
            return 0;
        }
    }
    return (fprintf(fp, "</svg>\n") >= 0) ? 1 : 0;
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

    if (strcmp(cmd, "inspect") == 0 || strcmp(cmd, "svg-boxes") == 0) {
        int is_svg = (strcmp(cmd, "svg-boxes") == 0);
        const char *html_path = argv[2];
        const char *out_path = NULL;
        const char *css_path = NULL;
        uint32_t w = 1200u, h = 800u;
        float scroll_y = 0.0f;

        if (!parse_layout_args(argc, argv, 3, is_svg ? &out_path : NULL, &css_path, NULL, &w, &h, &scroll_y)) {
            print_usage();
            return 2;
        }

        size_t hn = 0u, cn = 0u;
        uint8_t *html = read_entire_file(html_path, &hn);
        if (!html) { fprintf(stderr, "Cannot read %s\n", html_path); return 1; }
        uint8_t *css = css_path ? read_entire_file(css_path, &cn) : NULL;

        size_t cap = 4096u;
        float *xs = (float *)malloc(cap * sizeof(float));
        float *ys = (float *)malloc(cap * sizeof(float));
        float *ws = (float *)malloc(cap * sizeof(float));
        float *hs = (float *)malloc(cap * sizeof(float));
        uint32_t *cs = (uint32_t *)malloc(cap * sizeof(uint32_t));
        uint8_t *vis = (uint8_t *)malloc(cap);
        if (!xs || !ys || !ws || !hs || !cs || !vis) {
            free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
            free(css); free(html);
            return 1;
        }

        size_t total = xl_layout_doc_boxes(
            html, hn, css, cn, (float)w, scroll_y, (float)h,
            xs, ys, ws, hs, cs, vis, cap
        );
        size_t count = (total < cap) ? total : cap;
        size_t n_vis = 0u;
        for (size_t i = 0u; i < count; i++) {
            if (vis[i]) n_vis++;
        }

        int ok = 1;
        if (is_svg) {
            if (out_path) {
                FILE *fp = fopen(out_path, "wb");
                if (!fp) {
                    ok = 0;
                } else {
                    ok = write_svg_boxes(fp, w, h, scroll_y, xs, ys, ws, hs, cs, vis, count);
                    if (fclose(fp) != 0) ok = 0;
                }
                printf("XL_CLI_SVG|viewport=%ux%u|boxes=%zu|visible=%zu|ok=%d\n",
                       (unsigned)w, (unsigned)h, total, n_vis, ok);
            } else {
                ok = write_svg_boxes(stdout, w, h, scroll_y, xs, ys, ws, hs, cs, vis, count);
            }
        } else {
            printf("XL_CLI_INSPECT|viewport=%ux%u|boxes=%zu|visible=%zu\n",
                   (unsigned)w, (unsigned)h, total, n_vis);
            size_t show = (count < 256u) ? count : 256u;
            for (size_t i = 0u; i < show; i++) {
                printf("BOX|i=%zu|x=%.1f|y=%.1f|w=%.1f|h=%.1f|rgba=0x%08X|vis=%u\n",
                       i, (double)xs[i], (double)ys[i], (double)ws[i], (double)hs[i],
                       (unsigned)cs[i], (unsigned)vis[i]);
            }
        }

        free(xs); free(ys); free(ws); free(hs); free(cs); free(vis);
        free(css); free(html);
        return ok ? 0 : 1;
    }

    if (strcmp(cmd, "render") == 0) {
        const char *html_path = argv[2];
        const char *out_path = NULL;
        const char *css_path = NULL;
        const char *overlay_text = NULL;
        uint32_t w = 1200u, h = 800u;
        float scroll_y = 0.0f;

        if (!parse_layout_args(argc, argv, 3, &out_path, &css_path, &overlay_text, &w, &h, &scroll_y) ||
            !out_path || out_path[0] == '\0') {
            print_usage();
            return 2;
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
