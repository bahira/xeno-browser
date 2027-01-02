#define _POSIX_C_SOURCE 200809L

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static double now_ms(void) {
    static LARGE_INTEGER freq = {0};
    LARGE_INTEGER cnt;
    if (freq.QuadPart == 0) {
        QueryPerformanceFrequency(&freq);
    }
    QueryPerformanceCounter(&cnt);
    return (double)cnt.QuadPart * 1000.0 / (double)freq.QuadPart;
}
#else
#include <time.h>
static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}
#endif

#include "xeno_kernels.h"

static volatile size_t g_sink = 0;

int main(void) {
    /* 1. xl_dom (~64 KB structured HTML) */
    const size_t dom_cap = 96u * 1024u;
    uint8_t *html = (uint8_t *)malloc(dom_cap);
    uint8_t *dom_out = (uint8_t *)malloc(256u * 1024u);
    assert(html != NULL && dom_out != NULL);
    size_t hlen = 0u;
    const char *chunk =
        "<article class=\"card\"><h2>XENO &amp; XL</h2>"
        "<p>Fast C99 DOM tree builder with <b>zero</b> heap leaks.<br>Line 2.</p></article>";
    const size_t clen = strlen(chunk);
    while (hlen + clen < 64u * 1024u) {
        memcpy(html + hlen, chunk, clen);
        hlen += clen;
    }
    size_t nodes_chk = xl_dom_node_count(html, hlen);
    assert(nodes_chk > 1000u);
    double t0 = now_ms();
    size_t dom_sum = 0u;
    for (int i = 0; i < 200; i++) {
        dom_sum += xl_dom_dump(html, hlen, dom_out, 256u * 1024u);
    }
    double t_dom = now_ms() - t0;
    assert(dom_sum > 0u);
    g_sink += dom_sum;
    printf("BENCH|xl_dom|%.3f|%.1f MB/s\n", t_dom, ((double)hlen * 200.0 / (1024.0 * 1024.0)) / (t_dom / 1000.0));

    /* 2. xl_css (400 rules + cascade match) */
    uint8_t *css = (uint8_t *)malloc(64u * 1024u);
    uint8_t *css_out = (uint8_t *)malloc(128u * 1024u);
    assert(css != NULL && css_out != NULL);
    size_t slen = 0u;
    for (int i = 0; i < 400; i++) {
        int w = snprintf(
            (char *)css + slen,
            64u * 1024u - slen,
            ".c%d, p.lead { color: #f2c97d; margin: %dpx; padding: 4px !important; }\n",
            i,
            i % 16
        );
        assert(w > 0);
        slen += (size_t)w;
    }
    assert(xl_css_rule_count(css, slen) == 800u);
    t0 = now_ms();
    size_t css_sum = 0u;
    for (int i = 0; i < 200; i++) {
        css_sum += xl_css_parse_rules(css, slen, css_out, 128u * 1024u);
        css_sum += xl_css_match_style(
            css, slen,
            (const uint8_t *)"p", 1u,
            NULL, 0u,
            (const uint8_t *)"lead c10", 8u,
            css_out, 4096u
        );
    }
    double t_css = now_ms() - t0;
    assert(css_sum > 0u);
    g_sink += css_sum;
    printf("BENCH|xl_css|%.3f|%.1f MB/s\n", t_css, ((double)slen * 200.0 / (1024.0 * 1024.0)) / (t_css / 1000.0));

    /* 3. xl_paint (1200x800 RGBA8, 120 rects: opaque + alpha-blend) */
    const uint32_t fb_w = 1200u, fb_h = 800u;
    uint8_t *fb = (uint8_t *)calloc((size_t)fb_w * (size_t)fb_h * 4u, 1u);
    assert(fb != NULL);
    float bx[120], by[120], bw[120], bh[120];
    uint32_t bc_op[120], bc_al[120];
    for (int i = 0; i < 120; i++) {
        bx[i] = (float)((i * 19) % 800);
        by[i] = (float)((i * 13) % 500);
        bw[i] = 320.0f;
        bh[i] = 220.0f;
        bc_op[i] = 0xFF000000u | (uint32_t)(i * 2) << 16 | 0x008844u;
        bc_al[i] = 0x80000000u | (uint32_t)(i * 2) << 16 | 0x0044AAu;
    }
    t0 = now_ms();
    int p_sum = 0;
    for (int i = 0; i < 20; i++) {
        p_sum += xl_paint_boxes(fb, fb_w, fb_h, bx, by, bw, bh, bc_op, 120u);
    }
    double t_pop = now_ms() - t0;
    assert(p_sum == 2400);
    printf("BENCH|xl_paint_opaque|%.3f|%.1f Mpx/s\n", t_pop, (120.0 * 20.0 * 320.0 * 220.0 / 1e6) / (t_pop / 1000.0));

    t0 = now_ms();
    p_sum = 0;
    for (int i = 0; i < 20; i++) {
        p_sum += xl_paint_boxes(fb, fb_w, fb_h, bx, by, bw, bh, bc_al, 120u);
    }
    double t_pal = now_ms() - t0;
    assert(p_sum == 2400);
    g_sink += (size_t)fb[0];
    printf("BENCH|xl_paint_alpha|%.3f|%.1f Mpx/s\n", t_pal, (120.0 * 20.0 * 320.0 * 220.0 / 1e6) / (t_pal / 1000.0));

    /* 4. xl_html_shield + url shield */
    uint8_t *sh_out = (uint8_t *)malloc(dom_cap);
    assert(sh_out != NULL);
    const char *sh_in =
        "<div><script>alert(1)</script><p>clean text</p>"
        "<iframe src=\"https://doubleclick.net/ad\"></iframe><span>ok</span></div>";
    size_t sh_n = strlen(sh_in);
    const char *u_bad = "https://ads.doubleclick.net/pixel";
    const char *u_ok = "https://github.com/bahira/xeno-browser";
    t0 = now_ms();
    size_t sh_sum = 0u;
    int32_t blk = 0;
    for (int i = 0; i < 5000; i++) {
        sh_sum += xl_html_shield_strip_bounded((const uint8_t *)sh_in, sh_n, sh_out, dom_cap, &blk);
        sh_sum += (size_t)xl_url_is_blocked((const uint8_t *)u_bad, strlen(u_bad));
        sh_sum += (size_t)xl_url_is_blocked((const uint8_t *)u_ok, strlen(u_ok));
    }
    double t_sh = now_ms() - t0;
    assert(sh_sum > 0u);
    g_sink += sh_sum;
    printf("BENCH|xl_html_shield|%.3f|%.0f ops/ms\n", t_sh, 5000.0 / t_sh);

    /* 5. xeno_media XMG2 5-lane tANS-11 (256x256x4 RGBA round-trip) */
    const uint32_t mw = 256u, mh = 256u, mbpp = 4u;
    const size_t msz = (size_t)mw * (size_t)mh * (size_t)mbpp;
    uint8_t *m_in = (uint8_t *)malloc(msz);
    uint8_t *m_out = (uint8_t *)malloc(msz);
    size_t m_cap = xeno_media_image_bound(mw, mh, mbpp);
    uint8_t *m_dst = (uint8_t *)malloc(m_cap);
    assert(m_in != NULL && m_out != NULL && m_dst != NULL && m_cap > 0u);
    for (uint32_t y = 0u; y < mh; y++) {
        for (uint32_t x = 0u; x < mw; x++) {
            size_t idx = (size_t)(y * mw + x) * 4u;
            m_in[idx + 0u] = (uint8_t)((x / 8u) * 6u);
            m_in[idx + 1u] = (uint8_t)((y / 8u) * 4u);
            m_in[idx + 2u] = (uint8_t)((x + y) & 0xE0u);
            m_in[idx + 3u] = 255u;
        }
    }
    t0 = now_ms();
    size_t m_sum = 0u;
    for (int i = 0; i < 15; i++) {
        size_t enc_n = xeno_media_pack_image(m_in, mw, mh, mbpp, m_dst, m_cap);
        assert(enc_n > 0u);
        uint32_t ow = 0u, oh = 0u, ob = 0u;
        assert(xeno_media_unpack_image(m_dst, enc_n, m_out, msz, &ow, &oh, &ob) == 0);
        assert(ow == mw && oh == mh && ob == mbpp && memcmp(m_in, m_out, msz) == 0);
        m_sum += enc_n;
    }
    double t_med = now_ms() - t0;
    g_sink += m_sum;
    printf("BENCH|xeno_media_xmg2|%.3f|%.1f MB/s\n", t_med, ((double)msz * 15.0 / (1024.0 * 1024.0)) / (t_med / 1000.0));

    /* 6. xl_layout_and_cull (10,000 blocks) */
    const size_t nb = 10000u;
    float *lh = (float *)malloc(nb * sizeof(float));
    float *lm = (float *)malloc(nb * sizeof(float));
    float *lyt = (float *)malloc(nb * sizeof(float));
    float *lyb = (float *)malloc(nb * sizeof(float));
    uint8_t *lvis = (uint8_t *)malloc(nb);
    assert(lh && lm && lyt && lyb && lvis);
    for (size_t i = 0u; i < nb; i++) {
        lh[i] = 24.0f + (float)(i % 50u);
        lm[i] = 8.0f;
    }
    t0 = now_ms();
    size_t l_sum = 0u;
    for (int i = 0; i < 500; i++) {
        l_sum += xl_layout_and_cull(lh, lm, lyt, lyb, lvis, nb, 1200.0f, 900.0f);
    }
    double t_lay = now_ms() - t0;
    assert(l_sum > 0u);
    g_sink += l_sum;
    printf("BENCH|xl_layout_cull|%.3f|%.1f Mblk/s\n", t_lay, ((double)nb * 500.0 / 1e6) / (t_lay / 1000.0));

    /* 7. xl_layout P2 (HTML + CSS -> block/inline layout + paint) */
    const char *p2_css = ".card { padding: 10px; margin-bottom: 12px; background: #141a26; } p { height: 22px; }";
    size_t p2_vis = 0u;
    t0 = now_ms();
    int p2_sum = 0;
    for (int i = 0; i < 20; i++) {
        p2_sum += xl_layout_paint_doc(
            html, hlen,
            (const uint8_t *)p2_css, strlen(p2_css),
            fb, fb_w, fb_h, 0.0f, &p2_vis
        );
    }
    double t_p2 = now_ms() - t0;
    assert(p2_sum > 0 && p2_vis > 0u);
    g_sink += (size_t)p2_sum;
    printf("BENCH|xl_layout_p2|%.3f|%.1f fps\n", t_p2, 20.0 / (t_p2 / 1000.0));

    /* 8. xl_paint_text (8x8 bitmap glyphs at scale 2x) */
    const char *sample_txt = "XENO-Browser v8.0 XL-Engine C99 Bitmap Text 0123456789!";
    size_t sample_len = strlen(sample_txt);
    t0 = now_ms();
    size_t txt_sum = 0u;
    for (int i = 0; i < 500; i++) {
        txt_sum += xl_paint_text(
            fb, fb_w, fb_h,
            (float)((i * 11) % 300), (float)((i * 17) % 700),
            (const uint8_t *)sample_txt, sample_len,
            0xFFF2C97Du, 2u
        );
    }
    double t_txt = now_ms() - t0;
    assert(txt_sum > 0u);
    g_sink += txt_sum;
    printf("BENCH|xl_paint_text|%.3f|%.1f kglyph/s\n", t_txt, ((double)txt_sum / 1000.0) / (t_txt / 1000.0));

    /* 9. xl_paint_rounded_rect (rounded cards with corner-distance span fill) */
    t0 = now_ms();
    int rr_sum = 0;
    for (int i = 0; i < 400; i++) {
        rr_sum += xl_paint_rounded_rect(
            fb, fb_w, fb_h,
            (float)((i * 19) % 800), (float)((i * 13) % 500),
            260.0f, 160.0f, 14.0f,
            0xFF1A2232u
        );
    }
    double t_rr = now_ms() - t0;
    assert(rr_sum == 400);
    g_sink += (size_t)rr_sum;
    printf("BENCH|xl_paint_rounded_rect|%.3f|%.1f Mpx/s\n", t_rr, (400.0 * 260.0 * 160.0 / 1e6) / (t_rr / 1000.0));

    /* 10. xl_layout_flex_text (<style> + CSS vars + flex row + rounded borders + text) */
    const char *flex_html =
        "<style>:root { --bg: #0b0e14; --card: #151b28; --accent: #f2c97d; }"
        "body { background: var(--bg); padding: 20px; }"
        ".row { display: flex; flex-direction: row; gap: 16px; justify-content: space-between; margin-bottom: 16px; }"
        ".c { background: var(--card); border: 1px solid rgba(242,201,125,0.4); border-radius: 10px; padding: 12px; width: 320px; }"
        "h3 { color: var(--accent); margin: 0 0 6px 0; } p { color: #dce3ef; margin: 0; }</style>"
        "<body>"
        "<div class='row'><div class='c'><h3>Kernel</h3><p>Zero-dep ISO C99 engine</p></div>"
        "<div class='c'><h3>CSS</h3><p>Vars rgba flex shorthands</p></div>"
        "<div class='c'><h3>Paint</h3><p>Bitmap glyphs &amp; rounded rects</p></div></div>"
        "<div class='row'><div class='c'><h3>Media</h3><p>XMG2 5-lane tANS-11</p></div>"
        "<div class='c'><h3>Shield</h3><p>Ad &amp; tracker stripping</p></div>"
        "<div class='c'><h3>Shell</h3><p>Native WebView2 host</p></div></div>"
        "</body>";
    size_t flex_vis = 0u;
    t0 = now_ms();
    int flex_sum = 0;
    for (int i = 0; i < 60; i++) {
        flex_sum += xl_layout_paint_doc(
            (const uint8_t *)flex_html, strlen(flex_html),
            NULL, 0u,
            fb, fb_w, fb_h, 0.0f, &flex_vis
        );
    }
    double t_flex = now_ms() - t0;
    assert(flex_sum > 0 && flex_vis > 0u);
    g_sink += (size_t)flex_sum + flex_vis;
    printf("BENCH|xl_layout_flex_text|%.3f|%.1f fps\n", t_flex, 60.0 / (t_flex / 1000.0));

    /* 11. xl_css_eval_calc (v8.1) */
    const char *calc_expr = "calc((100% - 2rem) / 2 + 12px * 3)";
    size_t calc_len = strlen(calc_expr);
    t0 = now_ms();
    size_t calc_sum = 0u;
    for (int i = 0; i < 100000; i++) {
        float v = xl_css_eval_calc((const uint8_t *)calc_expr, calc_len, 800.0f, 16.0f);
        calc_sum += (size_t)(int)(v * 100.0f + 0.5f);
    }
    double t_calc = now_ms() - t0;
    assert(calc_sum > 0u);
    g_sink += calc_sum;
    printf("BENCH|xl_css_eval_calc|%.3f|%.0f ops/ms\n", t_calc, 100000.0 / (t_calc > 0.0 ? t_calc : 0.001));

    /* 12. xl_paint_gradient_v (v8.1) */
    t0 = now_ms();
    int grad_sum = 0;
    for (int i = 0; i < 100; i++) {
        grad_sum += xl_paint_gradient_v(
            fb, fb_w, fb_h,
            (float)((i * 7) % 400), (float)((i * 5) % 200),
            640.0f, 400.0f,
            0xE01A2232u, 0xC0F2C97Du
        );
    }
    double t_grad = now_ms() - t0;
    assert(grad_sum == 100);
    g_sink += (size_t)grad_sum + (size_t)fb[(100u * fb_w + 100u) * 4u];
    printf("BENCH|xl_paint_gradient_v|%.3f|%.1f Mpx/s\n", t_grad, (100.0 * 640.0 * 400.0 / 1e6) / ((t_grad > 0.0 ? t_grad : 0.001) / 1000.0));

    /* 13. xl_paint_scroll_blit (v8.1) */
    t0 = now_ms();
    int sb_sum = 0;
    for (int i = 0; i < 200; i++) {
        sb_sum += xl_paint_scroll_blit(fb, fb_w, fb_h, (i & 1) ? -24 : 24);
    }
    double t_sb = now_ms() - t0;
    assert(sb_sum == 200 * 24);
    g_sink += (size_t)sb_sum;
    printf("BENCH|xl_paint_scroll_blit|%.3f|%.1f Mpx/s\n", t_sb, (200.0 * (double)fb_w * (double)(fb_h - 24u) / 1e6) / ((t_sb > 0.0 ? t_sb : 0.001) / 1000.0));

    /* 14. xl_layout_hit_test (v8.1) */
    float htx[256], hty[256], htw[256], hth[256];
    uint8_t htv[256];
    for (size_t i = 0u; i < 256u; i++) {
        htx[i] = (float)((i * 17u) % 800u);
        hty[i] = (float)((i * 13u) % 600u);
        htw[i] = 120.0f;
        hth[i] = 60.0f;
        htv[i] = (uint8_t)((i % 5u) != 0u);
    }
    t0 = now_ms();
    size_t ht_sum = 0u;
    for (int i = 0; i < 50000; i++) {
        int32_t hit = xl_layout_hit_test(
            htx, hty, htw, hth, htv, 256u,
            (float)((i * 29) % 900), (float)((i * 31) % 650)
        );
        ht_sum += (size_t)(hit + 1);
    }
    double t_ht = now_ms() - t0;
    assert(ht_sum > 0u);
    g_sink += ht_sum;
    printf("BENCH|xl_layout_hit_test|%.3f|%.0f ops/ms\n", t_ht, 50000.0 / (t_ht > 0.0 ? t_ht : 0.001));

    /* 15. xl_url_rules_match (v8.1) */
    const char *abp_rules =
        "! Sample ABP rules\n"
        "||doubleclick.net^\n"
        "||googlesyndication.com^\n"
        "||tracker.example.org^\n"
        "||ads.test.net/banner^\n"
        "@@||safe.tracker.example.org^\n";
    size_t abp_n = strlen(abp_rules);
    const char *volatile u_r1 = "https://sub.doubleclick.net/pixel";
    const char *volatile u_r2 = "https://safe.tracker.example.org/ok";
    const char *volatile u_r3 = "https://github.com/bahira/xeno-browser";
    const size_t u_l1 = strlen(u_r1);
    const size_t u_l2 = strlen(u_r2);
    const size_t u_l3 = strlen(u_r3);
    t0 = now_ms();
    size_t rm_sum = 0u;
    for (int i = 0; i < 50000; i++) {
        rm_sum += (size_t)xl_url_rules_match((const uint8_t *)u_r1, u_l1, (const uint8_t *)abp_rules, abp_n);
        rm_sum += (size_t)xl_url_rules_match((const uint8_t *)u_r2, u_l2, (const uint8_t *)abp_rules, abp_n);
        rm_sum += (size_t)xl_url_rules_match((const uint8_t *)u_r3, u_l3, (const uint8_t *)abp_rules, abp_n);
    }
    double t_rm = now_ms() - t0;
    assert(rm_sum == 50000u);
    g_sink += rm_sum;
    printf("BENCH|xl_url_rules_match|%.3f|%.0f ops/ms\n", t_rm, 150000.0 / (t_rm > 0.0 ? t_rm : 0.001));

    /* 16. xl_dom_extract_meta (v8.2 #257) */
    const char *meta_html =
        "<html><head><title>XENO Browser &amp; XL Engine</title>"
        "<meta name=\"description\" content=\"Ultra-fast ISO C99 browser kernel\">"
        "<meta property=\"og:title\" content=\"XENO v8.2\">"
        "<meta property=\"og:description\" content=\"OpenGraph metadata test\">"
        "<link rel=\"canonical\" href=\"https://xeno.example/v82\">"
        "<link rel=\"alternate\" type=\"application/rss+xml\" href=\"https://xeno.example/feed.xml\">"
        "</head><body>"
        "<a href=\"https://xeno.example/1\">One</a><a href=\"https://xeno.example/2\">Two</a>"
        "<a href=\"https://xeno.example/3\">Three</a><a href=\"https://xeno.example/4\">Four</a>"
        "<script>var x = '<a href=\"bad\">x</a>';</script>"
        "</body></html>";
    const size_t meta_n = strlen(meta_html);
    uint8_t meta_out[4096];
    t0 = now_ms();
    size_t meta_sum = 0u;
    for (int i = 0; i < 20000; i++) {
        meta_sum += xl_dom_extract_meta((const uint8_t *)meta_html, meta_n, meta_out, sizeof(meta_out));
    }
    double t_meta = now_ms() - t0;
    assert(meta_sum > 0u);
    g_sink += meta_sum;
    printf("BENCH|xl_dom_extract_meta|%.3f|%.0f ops/ms\n", t_meta, 20000.0 / (t_meta > 0.0 ? t_meta : 0.001));

    /* 17. xl_dom_query_selector_all (v8.2 #255) */
    const char *q_sel = "article.card";
    const size_t q_sel_n = strlen(q_sel);
    uint32_t q_offs[256];
    t0 = now_ms();
    size_t q_sum = 0u;
    for (int i = 0; i < 2000; i++) {
        q_sum += xl_dom_query_selector_all(html, hlen, (const uint8_t *)q_sel, q_sel_n, q_offs, 256u);
    }
    double t_q = now_ms() - t0;
    assert(q_sum > 0u);
    g_sink += q_sum;
    printf("BENCH|xl_dom_query_selector_all|%.3f|%.1f MB/s\n", t_q, ((double)hlen * 2000.0 / (1024.0 * 1024.0)) / ((t_q > 0.0 ? t_q : 0.001) / 1000.0));

    /* 18. xl_css_filter_media (v8.2 #108) */
    const char *media_css =
        "body { color: #e8ecf4; background: #0b0e14; }\n"
        "@media (max-width: 600px) { .grid { display: block; } }\n"
        "@media (min-width: 768px) { .grid { display: flex; } }\n"
        "@media (prefers-color-scheme: dark) { body { background: #05070c; } }\n"
        "@media (prefers-color-scheme: light) { body { background: #ffffff; } }\n"
        "@media print { .nav { display: none; } }\n";
    const size_t media_css_n = strlen(media_css);
    uint8_t media_out[2048];
    t0 = now_ms();
    size_t med_sum = 0u;
    for (int i = 0; i < 50000; i++) {
        med_sum += xl_css_filter_media(
            (const uint8_t *)media_css, media_css_n,
            (i & 1) ? 1024.0f : 480.0f,
            (i & 2) ? 1 : 0,
            media_out, sizeof(media_out)
        );
    }
    double t_medf = now_ms() - t0;
    assert(med_sum > 0u);
    g_sink += med_sum;
    printf("BENCH|xl_css_filter_media|%.3f|%.0f ops/ms\n", t_medf, 50000.0 / (t_medf > 0.0 ? t_medf : 0.001));

    /* 19. xl_layout_table_pos_z (v8.2 #52/#53/#54/#55/#56) */
    const char *tpz_html =
        "<style>body { background: #080b12; padding: 12px; }"
        ".clip { width: 220px; height: 60px; overflow: hidden; background: #111827; }"
        ".over { width: 320px; height: 100px; background: #1f2937; }"
        ".stage { position: relative; width: 300px; height: 90px; background: #0f172a; }"
        ".p1 { position: absolute; left: 10px; top: 10px; width: 120px; height: 50px; background: #ef4444; z-index: 2; }"
        ".p2 { position: absolute; left: 40px; top: 20px; width: 120px; height: 50px; background: #3b82f6; z-index: 1; }"
        "</style><body>"
        "<div class='clip'><div class='over'>Clipped</div></div>"
        "<div class='stage'><div class='p1'>Top</div><div class='p2'>Low</div></div>"
        "<table><tr><th>A</th><th>B</th><th>C</th></tr><tr><td>1</td><td>2</td><td>3</td></tr></table>"
        "<img width='160' height='48' alt='Logo'>"
        "</body>";
    size_t tpz_vis = 0u;
    t0 = now_ms();
    int tpz_sum = 0;
    for (int i = 0; i < 60; i++) {
        tpz_sum += xl_layout_paint_doc(
            (const uint8_t *)tpz_html, strlen(tpz_html),
            NULL, 0u,
            fb, fb_w, fb_h, 0.0f, &tpz_vis
        );
    }
    double t_tpz = now_ms() - t0;
    assert(tpz_sum > 0 && tpz_vis > 0u);
    g_sink += (size_t)tpz_sum + tpz_vis;
    printf("BENCH|xl_layout_table_pos_z|%.3f|%.1f fps\n", t_tpz, 60.0 / ((t_tpz > 0.0 ? t_tpz : 0.001) / 1000.0));

    /* 21. xeno_media_xmt1 (v9.0 #254 64x64 tiled pack + all-tile unpack) */
    size_t t_cap = xeno_media_tiled_bound(mw, mh, mbpp);
    uint8_t *t_dst = (uint8_t *)malloc(t_cap);
    uint8_t *t_tile = (uint8_t *)malloc(64u * 64u * mbpp);
    assert(t_dst != NULL && t_tile != NULL && t_cap > 0u);
    t0 = now_ms();
    size_t xmt_sum = 0u;
    for (int i = 0; i < 15; i++) {
        size_t enc_t = xeno_media_pack_tiled_image(m_in, mw, mh, mbpp, t_dst, t_cap);
        assert(enc_t > 0u && memcmp(t_dst, "XMT1", 4u) == 0);
        for (uint32_t ty = 0u; ty < 4u; ty++) {
            for (uint32_t tx = 0u; tx < 4u; tx++) {
                uint32_t tw = 0u, th = 0u, tb = 0u;
                assert(xeno_media_unpack_tile(t_dst, enc_t, tx, ty, t_tile, 64u * 64u * mbpp, &tw, &th, &tb) == 0);
                assert(tw == 64u && th == 64u && tb == mbpp);
                xmt_sum += (size_t)t_tile[0] + (size_t)tw;
            }
        }
        xmt_sum += enc_t;
    }
    double t_xmt = now_ms() - t0;
    assert(xmt_sum > 0u);
    g_sink += xmt_sum;
    printf("BENCH|xeno_media_xmt1|%.3f|%.1f MB/s\n", t_xmt, ((double)msz * 15.0 / (1024.0 * 1024.0)) / ((t_xmt > 0.0 ? t_xmt : 0.001) / 1000.0));

    /* 22. xl_paint_text_aa (v9.0 #102 supersampled anti-aliased glyphs) */
    const char *aa_txt = "XENO-Browser v9.0 AA Text 0123456789!";
    size_t aa_len = strlen(aa_txt);
    t0 = now_ms();
    size_t aa_sum = 0u;
    for (int i = 0; i < 200; i++) {
        aa_sum += xl_paint_text_aa(
            fb, fb_w, fb_h,
            (float)((i * 7) % 300) + 0.25f, (float)((i * 13) % 700) + 0.5f,
            (const uint8_t *)aa_txt, aa_len,
            0xFFF2C97Du, 2u,
            0.0f, 0.0f, (float)fb_w, (float)fb_h
        );
    }
    double t_aa = now_ms() - t0;
    assert(aa_sum > 0u);
    g_sink += aa_sum + (size_t)fb[(10u * fb_w + 10u) * 4u];
    printf("BENCH|xl_paint_text_aa|%.3f|%.1f kglyph/s\n", t_aa, ((double)aa_sum / 1000.0) / ((t_aa > 0.0 ? t_aa : 0.001) / 1000.0));

    /* 23. xl_paint_box_shadow (v9.0 #111 soft rounded box shadow) */
    t0 = now_ms();
    int shd_sum = 0;
    for (int i = 0; i < 100; i++) {
        shd_sum += xl_paint_box_shadow(
            fb, fb_w, fb_h,
            (float)((i * 13) % 600) + 40.0f, (float)((i * 11) % 400) + 40.0f,
            240.0f, 140.0f, 12.0f,
            4.0f, 6.0f, 12.0f, 2.0f,
            0x80000000u,
            0.0f, 0.0f, (float)fb_w, (float)fb_h
        );
    }
    double t_shd = now_ms() - t0;
    assert(shd_sum == 100);
    g_sink += (size_t)shd_sum + (size_t)fb[(100u * fb_w + 100u) * 4u + 3u];
    printf("BENCH|xl_paint_box_shadow|%.3f|%.1f Mpx/s\n", t_shd, (100.0 * 268.0 * 168.0 / 1e6) / ((t_shd > 0.0 ? t_shd : 0.001) / 1000.0));

    /* 24. xl_layout_paint_dirty (v9.0 #60 dirty-rect incremental paint) */
    uint8_t *fb_ref = (uint8_t *)calloc((size_t)fb_w * (size_t)fb_h * 4u, 1u);
    uint8_t *fb_dirty = (uint8_t *)calloc((size_t)fb_w * (size_t)fb_h * 4u, 1u);
    assert(fb_ref != NULL && fb_dirty != NULL);
    size_t ref_vis = 0u, drt_vis = 0u;
    assert(xl_layout_paint_doc((const uint8_t *)flex_html, strlen(flex_html), NULL, 0u, fb_ref, fb_w, fb_h, 0.0f, &ref_vis) > 0);
    assert(xl_layout_paint_dirty((const uint8_t *)flex_html, strlen(flex_html), NULL, 0u, fb_dirty, fb_w, fb_h, 0.0f, 20.0f, 20.0f, 360.0f, 200.0f, &drt_vis) > 0);
    for (uint32_t ry = 20u; ry < 220u; ry++) {
        assert(memcmp(fb_ref + ((size_t)ry * fb_w + 20u) * 4u, fb_dirty + ((size_t)ry * fb_w + 20u) * 4u, 360u * 4u) == 0);
    }
    t0 = now_ms();
    int drt_sum = 0;
    for (int i = 0; i < 60; i++) {
        drt_sum += xl_layout_paint_dirty(
            (const uint8_t *)flex_html, strlen(flex_html),
            NULL, 0u,
            fb_dirty, fb_w, fb_h, 0.0f,
            20.0f, 20.0f, 360.0f, 200.0f, &drt_vis
        );
    }
    double t_drt = now_ms() - t0;
    assert(drt_sum > 0 && drt_vis > 0u);
    g_sink += (size_t)drt_sum + drt_vis + (size_t)fb_dirty[(40u * fb_w + 40u) * 4u];
    printf("BENCH|xl_layout_paint_dirty|%.3f|%.1f fps\n", t_drt, 60.0 / ((t_drt > 0.0 ? t_drt : 0.001) / 1000.0));

    /* 25. xl_layout_grid (v11.0 #106 CSS display: grid repeat/px/fr/gap) */
    const char *grid_html =
        "<style>body{margin:0;padding:0;width:620px;}"
        ".g{display:grid;grid-template-columns:100px repeat(2, 1fr);gap:10px;width:620px;}"
        ".it{height:40px;background:#1f2937;}</style>"
        "<body><div class='g'>"
        "<div class='it'>A</div><div class='it'>B</div><div class='it'>C</div>"
        "<div class='it'>D</div><div class='it'>E</div><div class='it'>F</div>"
        "</div></body>";
    float gx[16], gy[16], gw[16], gh[16];
    uint32_t gc[16];
    uint8_t gv[16];
    t0 = now_ms();
    size_t grid_sum = 0u;
    for (int i = 0; i < 200; i++) {
        size_t nb_g = xl_layout_doc_boxes(
            (const uint8_t *)grid_html, strlen(grid_html), NULL, 0u,
            620.0f, 0.0f, 400.0f, gx, gy, gw, gh, gc, gv, 16u
        );
        assert(nb_g >= 8u);
        grid_sum += (size_t)(int)(gw[2] + 0.5f) + (size_t)(int)(gx[3] + 0.5f) + (size_t)(int)(gy[5] + 0.5f);
    }
    double t_grid = now_ms() - t0;
    assert(grid_sum > 0u);
    g_sink += grid_sum;
    printf("BENCH|xl_layout_grid|%.3f|%.0f ops/ms\n", t_grid, 200.0 / (t_grid > 0.0 ? t_grid : 0.001));

    /* 26. xl_paint_svg_path (v11.0 #109 M/m/L/l/H/V/Q/C/Z AA fill + stroke) */
    const char *svg_d = "M 20 20 L 180 20 V 60 Q 190 120 120 140 C 60 155 20 110 20 60 Z";
    size_t svg_len = strlen(svg_d);
    t0 = now_ms();
    int svg_sum = 0;
    for (int i = 0; i < 20; i++) {
        svg_sum += xl_paint_svg_path(
            fb, fb_w, fb_h, (const uint8_t *)svg_d, svg_len,
            0xCC38BDF8u, 0xFFF2C97Du, 3.0f,
            0.0f, 0.0f, (float)fb_w, (float)fb_h
        );
    }
    double t_svg = now_ms() - t0;
    assert(svg_sum == 20);
    g_sink += (size_t)svg_sum + (size_t)fb[(80u * fb_w + 100u) * 4u];
    printf("BENCH|xl_paint_svg_path|%.3f|%.0f ops/ms\n", t_svg, 20.0 / (t_svg > 0.0 ? t_svg : 0.001));

    /* 27. xl_layout_transform (v11.0 #112 CSS 2D translate + scale) */
    const char *tf_html =
        "<style>body{margin:0;padding:0;}"
        ".t{width:100px;height:50px;transform:translate(25px, 15px) scale(2, 1.5);}</style>"
        "<body><div class='t'>T</div></body>";
    t0 = now_ms();
    size_t tf_sum = 0u;
    for (int i = 0; i < 200; i++) {
        size_t nb_t = xl_layout_doc_boxes(
            (const uint8_t *)tf_html, strlen(tf_html), NULL, 0u,
            400.0f, 0.0f, 300.0f, gx, gy, gw, gh, gc, gv, 16u
        );
        assert(nb_t >= 2u);
        tf_sum += (size_t)(int)(gx[1] + 0.5f) + (size_t)(int)(gy[1] + 0.5f) +
                  (size_t)(int)(gw[1] + 0.5f) + (size_t)(int)(gh[1] + 0.5f);
    }
    double t_tf = now_ms() - t0;
    assert(tf_sum > 0u);
    g_sink += tf_sum;
    printf("BENCH|xl_layout_transform|%.3f|%.0f ops/ms\n", t_tf, 200.0 / (t_tf > 0.0 ? t_tf : 0.001));

    /* 28. xl_glyph_cache_draw_text (v11.0 #343 LRU AA glyph cache) */
    xl_glyph_cache_t *gcache = (xl_glyph_cache_t *)malloc(sizeof(xl_glyph_cache_t));
    assert(gcache != NULL);
    xl_glyph_cache_init(gcache);
    const char *gc_txt = "XENO-Browser v11 Glyph Cache AA 0123456789!";
    size_t gc_len = strlen(gc_txt);
    t0 = now_ms();
    size_t gc_sum = 0u;
    for (int i = 0; i < 200; i++) {
        gc_sum += xl_glyph_cache_draw_text(
            gcache, fb, fb_w, fb_h,
            (float)((i * 7) % 300) + 0.25f, (float)((i * 13) % 700) + 0.5f,
            (const uint8_t *)gc_txt, gc_len,
            0xFFE8ECF4u, 2u,
            0.0f, 0.0f, (float)fb_w, (float)fb_h
        );
    }
    double t_gc = now_ms() - t0;
    assert(gc_sum > 0u && gcache->hits > 0u && gcache->misses > 0u);
    g_sink += gc_sum + (size_t)gcache->hits + (size_t)gcache->misses;
    printf("BENCH|xl_glyph_cache_draw_text|%.3f|%.1f kglyph/s\n", t_gc, ((double)gc_sum / 1000.0) / ((t_gc > 0.0 ? t_gc : 0.001) / 1000.0));
    free(gcache);

    /* 29. xeno_media_xmd1 (v11.0 #344 inter-frame 64x64 tile delta codec) */
    uint8_t *m_cur = (uint8_t *)malloc(msz);
    size_t d_cap = xeno_media_tile_delta_bound(mw, mh, mbpp);
    uint8_t *d_dst = (uint8_t *)malloc(d_cap);
    assert(m_cur != NULL && d_dst != NULL && d_cap > 0u);
    memcpy(m_cur, m_in, msz);
    for (uint32_t y = 64u; y < 128u; y++) {
        for (uint32_t x = 64u; x < 128u; x++) {
            size_t idx = (size_t)(y * mw + x) * 4u;
            m_cur[idx + 0u] = (uint8_t)(m_cur[idx + 0u] + 17u);
        }
    }
    t0 = now_ms();
    size_t xmd_sum = 0u;
    for (int i = 0; i < 15; i++) {
        size_t enc_d = xeno_media_pack_tile_delta(m_in, m_cur, mw, mh, mbpp, d_dst, d_cap);
        assert(enc_d > 36u && memcmp(d_dst, "XMD1", 4u) == 0);
        uint32_t ow = 0u, oh = 0u, ob = 0u;
        assert(xeno_media_unpack_tile_delta(m_in, d_dst, enc_d, m_out, msz, &ow, &oh, &ob) == 0);
        assert(ow == mw && oh == mh && ob == mbpp && memcmp(m_cur, m_out, msz) == 0);
        xmd_sum += enc_d;
    }
    double t_xmd = now_ms() - t0;
    g_sink += xmd_sum;
    printf("BENCH|xeno_media_xmd1|%.3f|%.1f MB/s\n", t_xmd, ((double)msz * 15.0 / (1024.0 * 1024.0)) / ((t_xmd > 0.0 ? t_xmd : 0.001) / 1000.0));
    free(m_cur); free(d_dst);

    /* 30. xl_paint_gradient_v_dithered (v11.0 #353 Bayer 4x4 ordered dithering) */
    t0 = now_ms();
    int gd_sum = 0;
    for (int i = 0; i < 100; i++) {
        gd_sum += xl_paint_gradient_v_dithered(
            fb, fb_w, fb_h,
            (float)((i * 7) % 400), (float)((i * 5) % 200),
            640.0f, 400.0f,
            0xFF101828u, 0xFF283448u
        );
    }
    double t_gd = now_ms() - t0;
    assert(gd_sum == 100);
    g_sink += (size_t)gd_sum + (size_t)fb[(150u * fb_w + 150u) * 4u];
    printf("BENCH|xl_paint_gradient_v_dithered|%.3f|%.1f Mpx/s\n", t_gd, (100.0 * 640.0 * 400.0 / 1e6) / ((t_gd > 0.0 ? t_gd : 0.001) / 1000.0));

    /* 31. xl_paint_resample_lanczos2 (v11.0 #354 zero-libm bilinear + Lanczos-2) */
    const uint32_t rs_sw = 128u, rs_sh = 128u, rs_dw = 192u, rs_dh = 192u;
    uint8_t *rs_bil = (uint8_t *)malloc((size_t)rs_dw * rs_dh * 4u);
    uint8_t *rs_l2 = (uint8_t *)malloc((size_t)rs_dw * rs_dh * 4u);
    assert(rs_bil != NULL && rs_l2 != NULL);
    assert(xl_paint_resample_bilinear(m_in, rs_sw, rs_sh, rs_bil, rs_dw, rs_dh) == 1);
    t0 = now_ms();
    int rs_sum = 0;
    for (int i = 0; i < 15; i++) {
        rs_sum += xl_paint_resample_lanczos2(m_in, rs_sw, rs_sh, rs_l2, rs_dw, rs_dh);
    }
    double t_rs = now_ms() - t0;
    assert(rs_sum == 15);
    size_t rs_mid = ((size_t)(rs_dh / 2u) * rs_dw + (size_t)(rs_dw / 2u)) * 4u;
    g_sink += (size_t)rs_sum + (size_t)rs_bil[rs_mid] + (size_t)rs_l2[rs_mid];
    printf("BENCH|xl_paint_resample_lanczos2|%.3f|%.1f Mpx/s\n", t_rs, (15.0 * (double)rs_dw * (double)rs_dh / 1e6) / ((t_rs > 0.0 ? t_rs : 0.001) / 1000.0));
    free(rs_bil); free(rs_l2);

    free(t_dst); free(t_tile); free(fb_ref); free(fb_dirty);
    free(html); free(dom_out); free(css); free(css_out); free(fb);
    free(sh_out); free(m_in); free(m_out); free(m_dst);
    free(lh); free(lm); free(lyt); free(lyb); free(lvis);
    printf("ALL_KERNELS_OK|sink=%zu\n", g_sink);
    return 0;
}
