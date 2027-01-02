/* =========================================================================
 * XENO-MEDIA v1 — Ultra-Fast Lossless Media Codec (C99, 0 external deps)
 *
 * Powered by the XENO-2765 5-Lane GPR-Only Zero-Aware 11-Bit tANS Engine:
 *   - TLOG = 11, L = 2048 states (8 KiB L1-resident decode table)
 *   - Single 64-bit load decodes 5 lanes per iteration (bpos + 5*11 <= 62 < 64)
 *   - 100% lossless bit-exact (memcmp == 0) + IEEE CRC32 integrity check
 *
 * Containers:
 *   1. "XIMG" / "XMG2" — Lossless RGBA/RGB Image/Sprite/Framebuffer codec
 *                        Reversible Sub-Left spatial predictor + 5-lane tANS-11
 *   2. "XAUD"          — Lossless 16-bit PCM Audio codec
 *                        Reversible Order-1 Delta + ZigZag byte-plane split + 5-lane tANS-11
 *   3. "XMVP"          — Lossless Zero-Residual 8x8 Motion-Vector Delta Frame codec
 *   4. "XBIN"          — Generic lossless byte-stream codec (any format) + 5-lane tANS-11
 *
 * Build:
 *   Linux:   cc  -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xeno_media_codec.c -o kernels/libxeno_media.so
 *   macOS:   cc  -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared -fPIC kernels/xeno_media_codec.c -o kernels/libxeno_media.dylib
 *   Windows: gcc -O3 -std=c99 -Wall -Wextra -Werror -Wmissing-prototypes -shared kernels/xeno_media_codec.c -o kernels/xeno_media.dll
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#if defined(_MSC_VER)
#include <intrin.h>
#endif

#if defined(__AVX2__) && !defined(__FTLC__)
#include <immintrin.h>
#elif (defined(__ARM_NEON) || defined(__ARM_NEON__)) && !defined(__FTLC__)
#include <arm_neon.h>
#endif

#include "xeno_kernels.h"

#define XM_TLOG             11u
#define XM_L                2048u
#define XM_MASK             2047u
#define XM_SPREAD           1283u

#define XM_MAX_IMAGE_BYTES  (128u * 1024u * 1024u)
#define XM_MAX_AUDIO_SAMPLES 64000000u
#define XM_MAX_MV_BLOCKS    16000000u
#define XM_MAX_BIN_BYTES    (128u * 1024u * 1024u)

static inline int xm_bitlen32(uint32_t v) {
    if (v == 0u) return 0;
#if defined(_MSC_VER)
    unsigned long idx = 0;
    _BitScanReverse(&idx, v);
    return (int)idx + 1;
#else
    return 32 - __builtin_clz(v);
#endif
}

static inline int8_t xm_u8_to_i8(uint8_t v) {
    return (v < 128u) ? (int8_t)v : (int8_t)((int)v - 256);
}

static inline uint16_t xm_get_u16_le(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8));
}

static inline void xm_put_u16_le(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
}

static inline uint64_t xm_load_be64(const uint8_t *p) {
    return ((uint64_t)p[0] << 56) | ((uint64_t)p[1] << 48) |
           ((uint64_t)p[2] << 40) | ((uint64_t)p[3] << 32) |
           ((uint64_t)p[4] << 24) | ((uint64_t)p[5] << 16) |
           ((uint64_t)p[6] << 8)  | ((uint64_t)p[7]);
}

static inline void xm_put_u32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static inline uint32_t xm_get_u32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Standard IEEE 802.3 CRC32 with compile-time constant LUT (zero data race). */
static uint32_t xm_crc32_update(uint32_t crc, const uint8_t *data, size_t n) {
    static const uint32_t lut[256] = {
        0x00000000u, 0x77073096u, 0xEE0E612Cu, 0x990951BAu, 0x076DC419u, 0x706AF48Fu, 0xE963A535u, 0x9E6495A3u,
        0x0EDB8832u, 0x79DCB8A4u, 0xE0D5E91Eu, 0x97D2D988u, 0x09B64C2Bu, 0x7EB17CBDu, 0xE7B82D07u, 0x90BF1D91u,
        0x1DB71064u, 0x6AB020F2u, 0xF3B97148u, 0x84BE41DEu, 0x1ADAD47Du, 0x6DDDE4EBu, 0xF4D4B551u, 0x83D385C7u,
        0x136C9856u, 0x646BA8C0u, 0xFD62F97Au, 0x8A65C9ECu, 0x14015C4Fu, 0x63066CD9u, 0xFA0F3D63u, 0x8D080DF5u,
        0x3B6E20C8u, 0x4C69105Eu, 0xD56041E4u, 0xA2677172u, 0x3C03E4D1u, 0x4B04D447u, 0xD20D85FDu, 0xA50AB56Bu,
        0x35B5A8FAu, 0x42B2986Cu, 0xDBBBC9D6u, 0xACBCF940u, 0x32D86CE3u, 0x45DF5C75u, 0xDCD60DCFu, 0xABD13D59u,
        0x26D930ACu, 0x51DE003Au, 0xC8D75180u, 0xBFD06116u, 0x21B4F4B5u, 0x56B3C423u, 0xCFBA9599u, 0xB8BDA50Fu,
        0x2802B89Eu, 0x5F058808u, 0xC60CD9B2u, 0xB10BE924u, 0x2F6F7C87u, 0x58684C11u, 0xC1611DABu, 0xB6662D3Du,
        0x76DC4190u, 0x01DB7106u, 0x98D220BCu, 0xEFD5102Au, 0x71B18589u, 0x06B6B51Fu, 0x9FBFE4A5u, 0xE8B8D433u,
        0x7807C9A2u, 0x0F00F934u, 0x9609A88Eu, 0xE10E9818u, 0x7F6A0DBBu, 0x086D3D2Du, 0x91646C97u, 0xE6635C01u,
        0x6B6B51F4u, 0x1C6C6162u, 0x856530D8u, 0xF262004Eu, 0x6C0695EDu, 0x1B01A57Bu, 0x8208F4C1u, 0xF50FC457u,
        0x65B0D9C6u, 0x12B7E950u, 0x8BBEB8EAu, 0xFCB9887Cu, 0x62DD1DDFu, 0x15DA2D49u, 0x8CD37CF3u, 0xFBD44C65u,
        0x4DB26158u, 0x3AB551CEu, 0xA3BC0074u, 0xD4BB30E2u, 0x4ADFA541u, 0x3DD895D7u, 0xA4D1C46Du, 0xD3D6F4FBu,
        0x4369E96Au, 0x346ED9FCu, 0xAD678846u, 0xDA60B8D0u, 0x44042D73u, 0x33031DE5u, 0xAA0A4C5Fu, 0xDD0D7CC9u,
        0x5005713Cu, 0x270241AAu, 0xBE0B1010u, 0xC90C2086u, 0x5768B525u, 0x206F85B3u, 0xB966D409u, 0xCE61E49Fu,
        0x5EDEF90Eu, 0x29D9C998u, 0xB0D09822u, 0xC7D7A8B4u, 0x59B33D17u, 0x2EB40D81u, 0xB7BD5C3Bu, 0xC0BA6CADu,
        0xEDB88320u, 0x9ABFB3B6u, 0x03B6E20Cu, 0x74B1D29Au, 0xEAD54739u, 0x9DD277AFu, 0x04DB2615u, 0x73DC1683u,
        0xE3630B12u, 0x94643B84u, 0x0D6D6A3Eu, 0x7A6A5AA8u, 0xE40ECF0Bu, 0x9309FF9Du, 0x0A00AE27u, 0x7D079EB1u,
        0xF00F9344u, 0x8708A3D2u, 0x1E01F268u, 0x6906C2FEu, 0xF762575Du, 0x806567CBu, 0x196C3671u, 0x6E6B06E7u,
        0xFED41B76u, 0x89D32BE0u, 0x10DA7A5Au, 0x67DD4ACCu, 0xF9B9DF6Fu, 0x8EBEEFF9u, 0x17B7BE43u, 0x60B08ED5u,
        0xD6D6A3E8u, 0xA1D1937Eu, 0x38D8C2C4u, 0x4FDFF252u, 0xD1BB67F1u, 0xA6BC5767u, 0x3FB506DDu, 0x48B2364Bu,
        0xD80D2BDAu, 0xAF0A1B4Cu, 0x36034AF6u, 0x41047A60u, 0xDF60EFC3u, 0xA867DF55u, 0x316E8EEFu, 0x4669BE79u,
        0xCB61B38Cu, 0xBC66831Au, 0x256FD2A0u, 0x5268E236u, 0xCC0C7795u, 0xBB0B4703u, 0x220216B9u, 0x5505262Fu,
        0xC5BA3BBEu, 0xB2BD0B28u, 0x2BB45A92u, 0x5CB36A04u, 0xC2D7FFA7u, 0xB5D0CF31u, 0x2CD99E8Bu, 0x5BDEAE1Du,
        0x9B64C2B0u, 0xEC63F226u, 0x756AA39Cu, 0x026D930Au, 0x9C0906A9u, 0xEB0E363Fu, 0x72076785u, 0x05005713u,
        0x95BF4A82u, 0xE2B87A14u, 0x7BB12BAEu, 0x0CB61B38u, 0x92D28E9Bu, 0xE5D5BE0Du, 0x7CDCEFB7u, 0x0BDBDF21u,
        0x86D3D2D4u, 0xF1D4E242u, 0x68DDB3F8u, 0x1FDA836Eu, 0x81BE16CDu, 0xF6B9265Bu, 0x6FB077E1u, 0x18B74777u,
        0x88085AE6u, 0xFF0F6A70u, 0x66063BCAu, 0x11010B5Cu, 0x8F659EFFu, 0xF862AE69u, 0x616BFFD3u, 0x166CCF45u,
        0xA00AE278u, 0xD70DD2EEu, 0x4E048354u, 0x3903B3C2u, 0xA7672661u, 0xD06016F7u, 0x4969474Du, 0x3E6E77DBu,
        0xAED16A4Au, 0xD9D65ADCu, 0x40DF0B66u, 0x37D83BF0u, 0xA9BCAE53u, 0xDEBB9EC5u, 0x47B2CF7Fu, 0x30B5FFE9u,
        0xBDBDF21Cu, 0xCABAC28Au, 0x53B39330u, 0x24B4A3A6u, 0xBAD03605u, 0xCDD70693u, 0x54DE5729u, 0x23D967BFu,
        0xB3667A2Eu, 0xC4614AB8u, 0x5D681B02u, 0x2A6F2B94u, 0xB40BBE37u, 0xC30C8EA1u, 0x5A05DF1Bu, 0x2D02EF8Du
    };
    uint32_t c = crc ^ 0xFFFFFFFFu;
    for (size_t i = 0u; i < n; i++) {
        c = lut[(c ^ data[i]) & 0xFFu] ^ (c >> 8);
    }
    return c ^ 0xFFFFFFFFu;
}

static uint32_t xm_crc32(const uint8_t *data, size_t n) {
    return xm_crc32_update(0u, data, n);
}

static int xm_image_bytes(uint32_t w, uint32_t h, uint32_t bpp, size_t *stride_out, size_t *total_out) {
    if (w == 0u || h == 0u || (bpp != 1u && bpp != 3u && bpp != 4u)) {
        return 0;
    }
    size_t sw = (size_t)w;
    size_t sh = (size_t)h;
    size_t sb = (size_t)bpp;
    if (sw > SIZE_MAX / sb) return 0;
    size_t stride = sw * sb;
    if (stride > SIZE_MAX / sh) return 0;
    size_t total = stride * sh;
    if (total > XM_MAX_IMAGE_BYTES) return 0;
    if (stride_out) *stride_out = stride;
    if (total_out) *total_out = total;
    return 1;
}

static int xm_mv_count(uint32_t w_blk, uint32_t h_blk, size_t *n_out) {
    if (w_blk == 0u || h_blk == 0u) return 0;
    size_t sw = (size_t)w_blk;
    size_t sh = (size_t)h_blk;
    if (sw > SIZE_MAX / sh) return 0;
    size_t n = sw * sh;
    if (n > XM_MAX_MV_BLOCKS || n > (SIZE_MAX - 17u) / 3u) return 0;
    if (n_out) *n_out = n;
    return 1;
}

static void xm_norm_freqs(const uint64_t counts[256], uint16_t norm[256]) {
    uint64_t tot = 0u;
    for (int s = 0; s < 256; s++) tot += counts[s];
    memset(norm, 0, 256u * sizeof(uint16_t));
    if (tot == 0u) {
        norm[0] = (uint16_t)XM_L;
        return;
    }
    int rem = (int)XM_L;
    for (int s = 0; s < 256; s++) {
        if (counts[s] == 0u) continue;
        uint32_t f = (uint32_t)((counts[s] * (uint64_t)XM_L) / tot);
        if (f == 0u) f = 1u;
        norm[s] = (uint16_t)f;
        rem -= (int)f;
    }
    while (rem > 0) {
        int best = -1;
        for (int s = 0; s < 256; s++) {
            if (counts[s] > 0u) {
                if (best < 0 || counts[s] * (uint64_t)norm[best] > counts[best] * (uint64_t)norm[s]) {
                    best = s;
                }
            }
        }
        norm[best]++;
        rem--;
    }
    while (rem < 0) {
        int best = -1;
        for (int s = 0; s < 256; s++) {
            if (norm[s] > 1u && (best < 0 || norm[s] > norm[best])) {
                best = s;
            }
        }
        norm[best]--;
        rem++;
    }
}

/* =========================================================================
 * Generic 5-Lane GPR-Only Zero-Aware 11-Bit tANS Byte-Plane Codec
 * Plane wire format:
 *   mode 0x00: [0x00][raw n bytes]
 *   mode 0xFF: [0xFF][sole_sym]
 *   mode 0x01: [0x01][n_syms-1][sym,f_lo,f_hi]*n_syms[st[5]*2][bpos][slen:4][stream][8B zero guard]
 * ========================================================================= */
static size_t xm_tans11_pack_plane(const uint8_t *in, size_t n, uint8_t *dst, size_t dst_cap) {
    if (n == 0u) {
        if (dst_cap < 1u) return 0u;
        dst[0] = 0x00u;
        return 1u;
    }
    if (dst_cap < 2u) return 0u;

    uint64_t counts[256];
    memset(counts, 0, sizeof(counts));
    for (size_t i = 0u; i < n; i++) counts[in[i]]++;

    int n_syms = 0;
    uint8_t sole = 0u;
    for (int s = 0; s < 256; s++) {
        if (counts[s] > 0u) {
            sole = (uint8_t)s;
            n_syms++;
        }
    }
    if (n_syms == 1) {
        dst[0] = 0xFFu;
        dst[1] = sole;
        return 2u;
    }

    size_t total_raw = (n <= SIZE_MAX - 1u) ? (1u + n) : SIZE_MAX;
    size_t hdr = 2u + (size_t)n_syms * 3u + 10u + 1u + 4u;
    size_t max_out = (total_raw < dst_cap) ? total_raw : dst_cap;
    if (hdr + 8u >= max_out) {
        if (n > dst_cap - 1u) return 0u;
        dst[0] = 0x00u;
        memcpy(dst + 1u, in, n);
        return 1u + n;
    }
    size_t rev_limit = max_out - hdr - 8u;

    uint16_t norm[256];
    xm_norm_freqs(counts, norm);

    uint8_t ts[XM_L];
    memset(ts, 0, sizeof(ts));
    uint32_t pos = 0u;
    for (int s = 0; s < 256; s++) {
        for (uint16_t k = 0u; k < norm[s]; k++) {
            ts[pos] = (uint8_t)s;
            pos = (pos + XM_SPREAD) & XM_MASK;
        }
    }

    uint32_t ss[256], nsub[256], tot = 0u;
    for (int s = 0; s < 256; s++) {
        ss[s] = tot;
        tot += norm[s];
        nsub[s] = norm[s];
    }

    uint16_t et[XM_L];
    for (uint32_t i = 0u; i < XM_L; i++) {
        uint8_t s = ts[i];
        et[ss[s] + (nsub[s]++ - norm[s])] = (uint16_t)(XM_L + i);
    }

    int32_t dNb[256], dFS[256];
    memset(dNb, 0, sizeof(dNb));
    memset(dFS, 0, sizeof(dFS));
    for (int s = 0; s < 256; s++) {
        uint32_t f = norm[s];
        if (f == 0u) continue;
        int m = (int)XM_TLOG - (xm_bitlen32(f) - 1);
        dNb[s] = (m << 16) - (int32_t)(f << m);
        dFS[s] = (int32_t)ss[s] - (int32_t)f;
    }

    if (n > SIZE_MAX - 4u) return 0u;
    size_t n_pad = ((n + 4u) / 5u) * 5u;
    size_t steps = n_pad / 5u;
    uint8_t *rev = (uint8_t *)malloc(rev_limit + 16u);
    if (!rev) {
        if (n > dst_cap - 1u) return 0u;
        dst[0] = 0x00u;
        memcpy(dst + 1u, in, n);
        return 1u + n;
    }

    uint32_t st[5] = { XM_L, XM_L, XM_L, XM_L, XM_L };
    uint64_t bb = 0u;
    int bc = 0;
    size_t rp = 0u;
    int overflowed = 0;

    for (size_t s_rev = steps; s_rev > 0u && !overflowed; s_rev--) {
        size_t base = (s_rev - 1u) * 5u;
        for (int l = 4; l >= 0; l--) {
            size_t idx = base + (size_t)l;
            uint8_t sym = (idx < n) ? in[idx] : in[n - 1u];
            uint32_t cur = st[l];
            uint32_t nb  = (uint32_t)((int32_t)cur + dNb[sym]) >> 16;
            uint32_t low = cur & ((1u << nb) - 1u);
            bb |= ((uint64_t)low << (unsigned)bc);
            bc += (int)nb;
            while (bc >= 8) {
                if (rp >= rev_limit) { overflowed = 1; break; }
                rev[rp++] = (uint8_t)(bb & 0xFFu);
                bb >>= 8;
                bc -= 8;
            }
            if (overflowed) break;
            st[l] = et[(size_t)(dFS[sym] + (int32_t)(cur >> nb))];
        }
    }

    size_t slen = rp + (bc > 0 ? 1u : 0u);
    if (overflowed || slen > (size_t)UINT32_MAX || slen >= rev_limit || hdr + slen + 8u >= total_raw || hdr + slen + 8u > dst_cap) {
        free(rev);
        if (n > dst_cap - 1u) return 0u;
        dst[0] = 0x00u;
        memcpy(dst + 1u, in, n);
        return 1u + n;
    }

    size_t p = 0u;
    dst[p++] = 0x01u;
    dst[p++] = (uint8_t)(n_syms - 1);
    for (int s = 0; s < 256; s++) {
        if (norm[s] > 0u) {
            dst[p++] = (uint8_t)s;
            dst[p++] = (uint8_t)(norm[s] & 0xFFu);
            dst[p++] = (uint8_t)(norm[s] >> 8);
        }
    }
    for (int l = 0; l < 5; l++) {
        uint16_t s0 = (uint16_t)(st[l] - XM_L);
        dst[p++] = (uint8_t)(s0 & 0xFFu);
        dst[p++] = (uint8_t)(s0 >> 8);
    }
    dst[p++] = (bc > 0) ? (uint8_t)(8 - bc) : 0u;
    xm_put_u32(dst + p, (uint32_t)slen);
    p += 4u;

    if (bc > 0) dst[p++] = (uint8_t)(bb & 0xFFu);
    for (size_t k = rp; k > 0u; k--) dst[p++] = rev[k - 1u];
    memset(dst + p, 0, 8u);
    p += 8u;

    free(rev);
    return p;
}

static int xm_tans11_validate_plane(const uint8_t *src, size_t src_len, size_t n, size_t *consumed, uint8_t *sole_out) {
    if (src_len < 1u) return -1;
    uint8_t mode = src[0];
    if (sole_out) *sole_out = 0u;
    if (n == 0u) {
        if (mode != 0x00u) return -3;
        if (consumed) *consumed = 1u;
        return 0;
    }
    if (mode == 0x00u) {
        if (n > src_len - 1u) return -2;
        if (consumed) *consumed = 1u + n;
        return 0;
    }
    if (mode == 0xFFu) {
        if (src_len < 2u) return -2;
        if (sole_out) *sole_out = src[1];
        if (consumed) *consumed = 2u;
        return 0;
    }
    if (mode != 0x01u) return -3;

    size_t p = 1u;
    if (p >= src_len) return -2;
    int n_syms = (int)src[p++] + 1;
    if (n_syms < 2) return -4;
    if (src_len - p < 15u || (size_t)n_syms * 3u > src_len - p - 15u) return -2;

    uint16_t norm[256];
    memset(norm, 0, sizeof(norm));
    uint32_t sum_f = 0u;
    for (int k = 0; k < n_syms; k++) {
        uint8_t s = src[p++];
        uint16_t f = xm_get_u16_le(src + p);
        p += 2u;
        if (f == 0u || norm[s] != 0u) return -4;
        norm[s] = f;
        sum_f += f;
    }
    if (sum_f != XM_L) return -4;

    for (int l = 0; l < 5; l++) {
        uint32_t st_l = (uint32_t)xm_get_u16_le(src + p);
        p += 2u;
        if (st_l >= XM_L) return -4;
    }
    uint32_t bit_off = src[p++];
    if (bit_off > 7u) return -4;
    uint32_t slen = xm_get_u32(src + p);
    p += 4u;
    if (src_len - p < 8u || (size_t)slen > src_len - p - 8u) return -2;
    if (consumed) *consumed = p + (size_t)slen + 8u;
    return 0;
}

static int xm_tans11_unpack_plane(const uint8_t *src, size_t src_len, uint8_t *out, size_t n, size_t *consumed) {
    if (src_len < 1u) return -1;
    uint8_t mode = src[0];
    if (n == 0u) {
        if (consumed) *consumed = 1u;
        return 0;
    }
    if (mode == 0x00u) {
        if (n > src_len - 1u) return -2;
        memcpy(out, src + 1u, n);
        if (consumed) *consumed = 1u + n;
        return 0;
    }
    if (mode == 0xFFu) {
        if (src_len < 2u) return -2;
        memset(out, src[1], n);
        if (consumed) *consumed = 2u;
        return 0;
    }
    if (mode != 0x01u) return -3;

    size_t p = 1u;
    if (p >= src_len) return -2;
    int n_syms = (int)src[p++] + 1;
    if (n_syms < 2) return -4;
    if (src_len - p < 15u || (size_t)n_syms * 3u > src_len - p - 15u) return -2;

    uint16_t norm[256];
    memset(norm, 0, sizeof(norm));
    uint32_t sum_f = 0u;
    for (int k = 0; k < n_syms; k++) {
        uint8_t s = src[p++];
        uint16_t f = xm_get_u16_le(src + p);
        p += 2u;
        if (f == 0u || norm[s] != 0u) return -4;
        norm[s] = f;
        sum_f += f;
    }
    if (sum_f != XM_L) return -4;

    uint32_t st[5];
    for (int l = 0; l < 5; l++) {
        st[l] = (uint32_t)xm_get_u16_le(src + p);
        p += 2u;
        if (st[l] >= XM_L) return -4;
    }
    uint32_t bit_off = src[p++];
    if (bit_off > 7u) return -4;
    uint32_t slen = xm_get_u32(src + p);
    p += 4u;
    if (src_len - p < 8u || (size_t)slen > src_len - p - 8u) return -2;

    const uint8_t *stream = src + p;
    if (consumed) *consumed = p + (size_t)slen + 8u;

    uint8_t ts[XM_L];
    memset(ts, 0, sizeof(ts));
    uint32_t pos = 0u;
    for (int s = 0; s < 256; s++) {
        for (uint16_t k = 0u; k < norm[s]; k++) {
            ts[pos] = (uint8_t)s;
            pos = (pos + XM_SPREAD) & XM_MASK;
        }
    }
    uint32_t nsub[256];
    for (int s = 0; s < 256; s++) nsub[s] = norm[s];

    uint32_t dt[XM_L];
    for (uint32_t i = 0u; i < XM_L; i++) {
        uint8_t s = ts[i];
        uint32_t sub = nsub[s]++;
        if (sub == 0u) return -4;
        uint32_t nb  = XM_TLOG - (uint32_t)(xm_bitlen32(sub) - 1);
        uint32_t base = (sub << nb) - XM_L;
        dt[i] = (base << 16) | (nb << 8) | (uint32_t)s;
    }

    size_t byte_pos = 0u;
    size_t full_steps = n / 5u;
    uint32_t s0 = st[0], s1 = st[1], s2 = st[2], s3 = st[3], s4 = st[4];

    for (size_t step = 0u; step < full_steps; step++) {
        size_t adv = (size_t)(bit_off >> 3);
        bit_off &= 7u;
        if (adv > (size_t)slen - byte_pos) return -5;
        byte_pos += adv;
        if (byte_pos > (size_t)slen) return -5;
        uint64_t win = xm_load_be64(stream + byte_pos);
        size_t base = step * 5u;

        #define XM_DEC_LANE(ST, IDX) do { \
            uint32_t _e  = dt[(ST)]; \
            uint32_t _nb = (_e >> 8) & 0xFFu; \
            uint32_t _b  = _nb ? (uint32_t)((win << bit_off) >> (64u - _nb)) : 0u; \
            bit_off += _nb; \
            (ST) = (_e >> 16) + _b; \
            out[(IDX)] = (uint8_t)(_e & 0xFFu); \
        } while (0)

        XM_DEC_LANE(s0, base + 0u);
        XM_DEC_LANE(s1, base + 1u);
        XM_DEC_LANE(s2, base + 2u);
        XM_DEC_LANE(s3, base + 3u);
        XM_DEC_LANE(s4, base + 4u);
        #undef XM_DEC_LANE
    }

    size_t rem = n - full_steps * 5u;
    if (rem > 0u) {
        size_t adv = (size_t)(bit_off >> 3);
        bit_off &= 7u;
        if (adv > (size_t)slen - byte_pos) return -5;
        byte_pos += adv;
        if (byte_pos > (size_t)slen) return -5;
        uint64_t win = xm_load_be64(stream + byte_pos);
        uint32_t st_rem[5] = { s0, s1, s2, s3, s4 };
        size_t base = full_steps * 5u;
        for (size_t l = 0u; l < rem; l++) {
            uint32_t e  = dt[st_rem[l]];
            uint32_t nb = (e >> 8) & 0xFFu;
            uint32_t b  = nb ? (uint32_t)((win << bit_off) >> (64u - nb)) : 0u;
            bit_off += nb;
            st_rem[l] = (e >> 16) + b;
            out[base + l] = (uint8_t)(e & 0xFFu);
        }
    }
    return 0;
}

/* =========================================================================
 * 1. XIMG / XMG2 — Lossless Image/Sprite/Framebuffer Codec (Sub-Left + 5-Lane tANS-11)
 * Header (20 bytes):
 *   [0..3]   "XIMG" or "XMG2"
 *   [4..7]   width (u32 LE)
 *   [8..11]  height (u32 LE)
 *   [12..15] bpp (u32 LE: 1, 3, or 4)
 *   [16..19] crc32 of raw pixels (u32 LE)
 * ========================================================================= */
XENO_KERNEL_API size_t xeno_media_image_bound(uint32_t w, uint32_t h, uint32_t bpp) {
    size_t n = 0u;
    if (!xm_image_bytes(w, h, bpp, NULL, &n)) return 0u;
    if (n > (SIZE_MAX - 2048u - 128u) / 2u) return 0u;
    return 2048u + n * 2u + 128u;
}

XENO_KERNEL_API size_t xeno_media_pack_image(
    const uint8_t *pixels, uint32_t w, uint32_t h, uint32_t bpp,
    uint8_t *dst, size_t dst_cap
) {
    size_t stride = 0u;
    size_t n = 0u;
    if (!pixels || !dst || dst_cap < 32u || !xm_image_bytes(w, h, bpp, &stride, &n)) {
        return 0u;
    }
    uint32_t crc = xm_crc32(pixels, n);

    uint8_t *res = (uint8_t *)malloc(n);
    if (!res) return 0u;

    /* Reversible Sub-Left spatial filter per scanline */
    size_t zero_count = 0u;
    for (uint32_t y = 0u; y < h; y++) {
        const uint8_t *row = pixels + (size_t)y * stride;
        uint8_t *orow = res + (size_t)y * stride;
        for (size_t i = 0u; i < (size_t)bpp && i < stride; i++) {
            orow[i] = row[i];
            if (orow[i] == 0u) zero_count++;
        }
        for (size_t i = (size_t)bpp; i < stride; i++) {
            uint8_t d = (uint8_t)(row[i] - row[i - bpp]);
            orow[i] = d;
            if (d == 0u) zero_count++;
        }
    }

    /* Fast path v2 ("XMG2"): 2-stream Zero-Run RLE + 5-lane tANS-11 when zeros >= 25% */
    if (n >= 64u && zero_count >= (n + 3u) / 4u) {
        uint8_t *syms = (uint8_t *)malloc(n);
        uint8_t *runs = (uint8_t *)malloc(n);
        if (syms && runs) {
            size_t n_sym = 0u;
            size_t n_run = 0u;
            size_t i = 0u;
            while (i < n) {
                uint8_t v = res[i];
                if (v != 0u) {
                    syms[n_sym++] = v;
                    i++;
                } else {
                    size_t run = 1u;
                    while (run < n - i && res[i + run] == 0u && run < 256u) {
                        run++;
                    }
                    syms[n_sym++] = 0u;
                    runs[n_run++] = (uint8_t)(run - 1u);
                    i += run;
                }
            }
            /* Header for XMG2 (28 bytes): [0..19 base][20..23 n_sym][24..27 n_run][tans(syms)][tans(runs)] */
            size_t raw_ximg_len = 20u + 1u + n;
            size_t max_xmg2_cap = (dst_cap < raw_ximg_len) ? dst_cap : raw_ximg_len;
            if (max_xmg2_cap > 28u) {
                size_t p = 28u;
                size_t l_sym = xm_tans11_pack_plane(syms, n_sym, dst + p, max_xmg2_cap - p);
                if (l_sym > 0u && l_sym < max_xmg2_cap - p) {
                    p += l_sym;
                    size_t l_run = xm_tans11_pack_plane(runs, n_run, dst + p, max_xmg2_cap - p);
                    if (l_run > 0u && l_run < max_xmg2_cap - p) {
                        p += l_run;
                        dst[0] = 'X'; dst[1] = 'M'; dst[2] = 'G'; dst[3] = '2';
                        xm_put_u32(dst + 4, w);
                        xm_put_u32(dst + 8, h);
                        xm_put_u32(dst + 12, bpp);
                        xm_put_u32(dst + 16, crc);
                        xm_put_u32(dst + 20, (uint32_t)n_sym);
                        xm_put_u32(dst + 24, (uint32_t)n_run);
                        free(syms); free(runs); free(res);
                        return p;
                    }
                }
            }
        }
        free(syms); free(runs);
    }

    /* Fallback v1 ("XIMG"): direct 5-lane tANS-11 on Sub-Left residuals */
    size_t plen = xm_tans11_pack_plane(res, n, dst + 20u, dst_cap - 20u);
    free(res);
    if (!plen) return 0u;
    dst[0] = 'X'; dst[1] = 'I'; dst[2] = 'M'; dst[3] = 'G';
    xm_put_u32(dst + 4, w);
    xm_put_u32(dst + 8, h);
    xm_put_u32(dst + 12, bpp);
    xm_put_u32(dst + 16, crc);
    return 20u + plen;
}

XENO_KERNEL_API int xeno_media_unpack_image(
    const uint8_t *src, size_t src_len, uint8_t *out, size_t out_cap,
    uint32_t *w_out, uint32_t *h_out, uint32_t *bpp_out
) {
    if (!src || !out || src_len < 21u) return -1;
    int is_v1 = (src[0] == 'X' && src[1] == 'I' && src[2] == 'M' && src[3] == 'G');
    int is_v2 = (src[0] == 'X' && src[1] == 'M' && src[2] == 'G' && src[3] == '2');
    if (!is_v1 && !is_v2) return -2;

    uint32_t w = xm_get_u32(src + 4);
    uint32_t h = xm_get_u32(src + 8);
    uint32_t bpp = xm_get_u32(src + 12);
    uint32_t stored_crc = xm_get_u32(src + 16);
    size_t stride = 0u;
    size_t n = 0u;
    if (!xm_image_bytes(w, h, bpp, &stride, &n)) return -3;
    if (n > out_cap) return -4;

    if (is_v2) {
        if (src_len < 30u) return -4;
        size_t n_sym = (size_t)xm_get_u32(src + 20);
        size_t n_run = (size_t)xm_get_u32(src + 24);
        if (n_sym > n || n_run > n_sym) return -4;

        /* Zero-alloc pre-validation of both plane headers and exact container length */
        size_t v_c1 = 0u, v_c2 = 0u;
        uint8_t sym_sole = 0u;
        int vr1 = xm_tans11_validate_plane(src + 28u, src_len - 28u, n_sym, &v_c1, &sym_sole);
        if (vr1 != 0) return -10 + vr1;
        if (v_c1 > src_len - 28u) return -19;
        if (src[28u] == 0xFFu) {
            if (sym_sole == 0u && n_run != n_sym) return -6;
            if (sym_sole != 0u && (n_sym != n || n_run != 0u)) return -6;
        }
        int vr2 = xm_tans11_validate_plane(src + 28u + v_c1, src_len - 28u - v_c1, n_run, &v_c2, NULL);
        if (vr2 != 0) return -20 + vr2;
        if (v_c2 != src_len - 28u - v_c1) return -6; /* reject trailing bytes */

        uint8_t *syms = (uint8_t *)malloc(n_sym ? n_sym : 1u);
        uint8_t *runs = (uint8_t *)malloc(n_run ? n_run : 1u);
        if (!syms || !runs) { free(syms); free(runs); return -5; }

        size_t c1 = 0u, c2 = 0u;
        int rc1 = xm_tans11_unpack_plane(src + 28u, src_len - 28u, syms, n_sym, &c1);
        if (rc1 != 0) { free(syms); free(runs); return -10 + rc1; }
        if (c1 > src_len - 28u) { free(syms); free(runs); return -19; }
        int rc2 = xm_tans11_unpack_plane(src + 28u + c1, src_len - 28u - c1, runs, n_run, &c2);
        if (rc2 != 0) { free(syms); free(runs); return -20 + rc2; }
        if (c2 != src_len - 28u - c1) { free(syms); free(runs); return -6; }

        /* Expand 2-stream Zero-Run RLE directly into out[] using fast memset */
        size_t pos = 0u, r_idx = 0u;
        for (size_t i = 0u; i < n_sym; i++) {
            uint8_t v = syms[i];
            if (v != 0u) {
                if (pos >= n) { free(syms); free(runs); return -6; }
                out[pos++] = v;
            } else {
                if (r_idx >= n_run) { free(syms); free(runs); return -6; }
                size_t run = (size_t)runs[r_idx++] + 1u;
                if (run > n - pos) { free(syms); free(runs); return -6; }
                memset(out + pos, 0, run);
                pos += run;
            }
        }
        free(syms); free(runs);
        if (pos != n || r_idx != n_run) return -6;
    } else {
        size_t consumed = 0u;
        int rc = xm_tans11_unpack_plane(src + 20u, src_len - 20u, out, n, &consumed);
        if (rc != 0) return -10 + rc;
        if (consumed != src_len - 20u) return -6; /* reject trailing bytes */
    }

    /* In-place inverse Sub-Left prefix sum */
    for (uint32_t y = 0u; y < h; y++) {
        uint8_t *row = out + (size_t)y * stride;
        for (size_t i = (size_t)bpp; i < stride; i++) {
            row[i] = (uint8_t)(row[i] + row[i - bpp]);
        }
    }

    uint32_t actual_crc = xm_crc32(out, n);
    if (actual_crc != stored_crc) return -7;
    if (w_out) *w_out = w;
    if (h_out) *h_out = h;
    if (bpp_out) *bpp_out = bpp;
    return 0;
}

/* =========================================================================
 * 1b. XMT1 — 64x64 Tiled Random-Access Lossless Image Codec (#254)
 * Header (32 bytes):
 *   [0..3]   "XMT1"
 *   [4..7]   width (u32 LE)
 *   [8..11]  height (u32 LE)
 *   [12..15] bpp (u32 LE: 1, 3, or 4)
 *   [16..19] tile_size (u32 LE: 64)
 *   [20..23] tiles_x (u32 LE)
 *   [24..27] tiles_y (u32 LE)
 *   [28..31] meta_crc32: IEEE CRC32 of [0..27] followed by directory [32..32+n_tiles*8]
 * Directory (n_tiles * 8 bytes):
 *   For row-major ty in [0, tiles_y), tx in [0, tiles_x):
 *     [u32 offset_le][u32 length_le] pointing to a contiguous XIMG/XMG2 tile blob
 * ========================================================================= */
#define XM_TILE_SIZE    64u
#define XM_TILE_HDR_SZ  32u
#define XM_MAX_TILES    65536u

static int xm_tiled_dims(
    uint32_t w, uint32_t h, uint32_t bpp,
    size_t *stride_out, uint32_t *tx_out, uint32_t *ty_out, size_t *n_tiles_out
) {
    if (!xm_image_bytes(w, h, bpp, stride_out, NULL)) return 0;
    uint32_t tx = ((w - 1u) / XM_TILE_SIZE) + 1u;
    uint32_t ty = ((h - 1u) / XM_TILE_SIZE) + 1u;
    size_t stx = (size_t)tx;
    size_t sty = (size_t)ty;
    if (stx > SIZE_MAX / sty) return 0;
    size_t n_tiles = stx * sty;
    if (n_tiles == 0u || n_tiles > XM_MAX_TILES) return 0;
    if (n_tiles > (SIZE_MAX - XM_TILE_HDR_SZ) / 8u) return 0;
    if (tx_out) *tx_out = tx;
    if (ty_out) *ty_out = ty;
    if (n_tiles_out) *n_tiles_out = n_tiles;
    return 1;
}

XENO_KERNEL_API size_t xeno_media_tiled_bound(uint32_t w, uint32_t h, uint32_t bpp) {
    uint32_t tiles_x = 0u, tiles_y = 0u;
    size_t n_tiles = 0u;
    if (!xm_tiled_dims(w, h, bpp, NULL, &tiles_x, &tiles_y, &n_tiles)) return 0u;

    size_t bound = XM_TILE_HDR_SZ + n_tiles * 8u;
    for (uint32_t ty = 0u; ty < tiles_y; ty++) {
        uint32_t y0 = ty * XM_TILE_SIZE;
        uint32_t th = (h - y0 < XM_TILE_SIZE) ? (h - y0) : XM_TILE_SIZE;
        for (uint32_t tx = 0u; tx < tiles_x; tx++) {
            uint32_t x0 = tx * XM_TILE_SIZE;
            uint32_t tw = (w - x0 < XM_TILE_SIZE) ? (w - x0) : XM_TILE_SIZE;
            size_t tb = xeno_media_image_bound(tw, th, bpp);
            if (tb == 0u || tb > SIZE_MAX - bound) return 0u;
            bound += tb;
        }
    }
    return bound;
}

XENO_KERNEL_API size_t xeno_media_pack_tiled_image(
    const uint8_t *pixels, uint32_t w, uint32_t h, uint32_t bpp,
    uint8_t *dst, size_t dst_cap
) {
    size_t stride = 0u, n_tiles = 0u;
    uint32_t tiles_x = 0u, tiles_y = 0u;
    if (!pixels || !dst || !xm_tiled_dims(w, h, bpp, &stride, &tiles_x, &tiles_y, &n_tiles)) {
        return 0u;
    }

    size_t dir_bytes = n_tiles * 8u;
    size_t data_start = XM_TILE_HDR_SZ + dir_bytes;
    if (dst_cap <= data_start) return 0u;

    size_t max_tile_bytes = (size_t)XM_TILE_SIZE * (size_t)XM_TILE_SIZE * (size_t)bpp;
    uint8_t *tile_buf = (uint8_t *)malloc(max_tile_bytes);
    if (!tile_buf) return 0u;

    size_t cursor = data_start;
    size_t tidx = 0u;
    for (uint32_t ty = 0u; ty < tiles_y; ty++) {
        uint32_t y0 = ty * XM_TILE_SIZE;
        uint32_t th = (h - y0 < XM_TILE_SIZE) ? (h - y0) : XM_TILE_SIZE;
        for (uint32_t tx = 0u; tx < tiles_x; tx++) {
            uint32_t x0 = tx * XM_TILE_SIZE;
            uint32_t tw = (w - x0 < XM_TILE_SIZE) ? (w - x0) : XM_TILE_SIZE;
            size_t t_stride = (size_t)tw * (size_t)bpp;
            for (uint32_t ry = 0u; ry < th; ry++) {
                const uint8_t *src_row = pixels + ((size_t)(y0 + ry) * stride) + ((size_t)x0 * (size_t)bpp);
                memcpy(tile_buf + (size_t)ry * t_stride, src_row, t_stride);
            }

            if (cursor >= dst_cap || cursor > (size_t)UINT32_MAX) {
                free(tile_buf);
                return 0u;
            }
            size_t tlen = xeno_media_pack_image(tile_buf, tw, th, bpp, dst + cursor, dst_cap - cursor);
            if (tlen == 0u || tlen > dst_cap - cursor || tlen > (size_t)UINT32_MAX) {
                free(tile_buf);
                return 0u;
            }
            uint8_t *entry = dst + XM_TILE_HDR_SZ + tidx * 8u;
            xm_put_u32(entry, (uint32_t)cursor);
            xm_put_u32(entry + 4, (uint32_t)tlen);
            cursor += tlen;
            tidx++;
        }
    }
    free(tile_buf);

    dst[0] = 'X'; dst[1] = 'M'; dst[2] = 'T'; dst[3] = '1';
    xm_put_u32(dst + 4, w);
    xm_put_u32(dst + 8, h);
    xm_put_u32(dst + 12, bpp);
    xm_put_u32(dst + 16, XM_TILE_SIZE);
    xm_put_u32(dst + 20, tiles_x);
    xm_put_u32(dst + 24, tiles_y);
    uint32_t meta_crc = xm_crc32_update(xm_crc32(dst, 28u), dst + XM_TILE_HDR_SZ, dir_bytes);
    xm_put_u32(dst + 28, meta_crc);
    return cursor;
}

XENO_KERNEL_API int xeno_media_unpack_tile(
    const uint8_t *src, size_t src_len,
    uint32_t tile_x, uint32_t tile_y,
    uint8_t *out, size_t out_cap,
    uint32_t *tile_w_out, uint32_t *tile_h_out, uint32_t *bpp_out
) {
    if (!src || !out || src_len < XM_TILE_HDR_SZ + 8u) return -1;
    if (src[0] != 'X' || src[1] != 'M' || src[2] != 'T' || src[3] != '1') return -2;

    uint32_t w = xm_get_u32(src + 4);
    uint32_t h = xm_get_u32(src + 8);
    uint32_t bpp = xm_get_u32(src + 12);
    uint32_t tile_sz = xm_get_u32(src + 16);
    uint32_t tiles_x = xm_get_u32(src + 20);
    uint32_t tiles_y = xm_get_u32(src + 24);
    uint32_t stored_meta_crc = xm_get_u32(src + 28);

    if (tile_sz != XM_TILE_SIZE) return -3;
    uint32_t exp_tx = 0u, exp_ty = 0u;
    size_t n_tiles = 0u;
    if (!xm_tiled_dims(w, h, bpp, NULL, &exp_tx, &exp_ty, &n_tiles)) return -3;
    if (tiles_x != exp_tx || tiles_y != exp_ty) return -3;

    size_t dir_bytes = n_tiles * 8u;
    if (src_len <= XM_TILE_HDR_SZ || dir_bytes >= src_len - XM_TILE_HDR_SZ) return -4;
    size_t data_start = XM_TILE_HDR_SZ + dir_bytes;

    uint32_t calc_meta_crc = xm_crc32_update(xm_crc32(src, 28u), src + XM_TILE_HDR_SZ, dir_bytes);
    if (calc_meta_crc != stored_meta_crc) return -7;

    if (tile_x >= tiles_x || tile_y >= tiles_y) return -5;

    /* Validate contiguous non-overlapping directory covering exact container length */
    size_t expected_off = data_start;
    size_t target_idx = (size_t)tile_y * (size_t)tiles_x + (size_t)tile_x;
    size_t target_off = 0u;
    size_t target_len = 0u;
    for (size_t i = 0u; i < n_tiles; i++) {
        const uint8_t *entry = src + XM_TILE_HDR_SZ + i * 8u;
        size_t off = (size_t)xm_get_u32(entry);
        size_t len = (size_t)xm_get_u32(entry + 4);
        if (off != expected_off || len < 21u || len > src_len - off) return -6;
        if (i == target_idx) {
            target_off = off;
            target_len = len;
        }
        expected_off += len;
    }
    if (expected_off != src_len) return -6;

    uint32_t x0 = tile_x * XM_TILE_SIZE;
    uint32_t y0 = tile_y * XM_TILE_SIZE;
    uint32_t exp_tw = (w - x0 < XM_TILE_SIZE) ? (w - x0) : XM_TILE_SIZE;
    uint32_t exp_th = (h - y0 < XM_TILE_SIZE) ? (h - y0) : XM_TILE_SIZE;
    size_t need = (size_t)exp_tw * (size_t)exp_th * (size_t)bpp;
    if (need > out_cap) return -4;

    uint32_t uw = 0u, uh = 0u, ub = 0u;
    int rc = xeno_media_unpack_image(src + target_off, target_len, out, out_cap, &uw, &uh, &ub);
    if (rc != 0) return -10 + rc;
    if (uw != exp_tw || uh != exp_th || ub != bpp) return -8;

    if (tile_w_out) *tile_w_out = uw;
    if (tile_h_out) *tile_h_out = uh;
    if (bpp_out) *bpp_out = ub;
    return 0;
}

/* =========================================================================
 * 2. XAUD — Lossless 16-Bit PCM Audio Codec (Delta + ZigZag Split + tANS-11)
 * Header (20 bytes):
 *   [0..3]   "XAUD"
 *   [4..7]   n_samples (u32 LE, total int16 samples)
 *   [8..11]  sample_rate (u32 LE)
 *   [12..15] channels (u32 LE)
 *   [16..19] crc32 of raw int16 PCM bytes (u32 LE)
 *   [20..]   tANS-11 plane(hi) followed by tANS-11 plane(lo)
 * ========================================================================= */
XENO_KERNEL_API size_t xeno_media_audio_bound(size_t n_samples) {
    if (n_samples > XM_MAX_AUDIO_SAMPLES || n_samples > (SIZE_MAX - 2048u - 128u) / 2u) {
        return 0u;
    }
    return 2048u + n_samples * 2u + 128u;
}

XENO_KERNEL_API size_t xeno_media_pack_audio_pcm16(
    const void *pcm, size_t n_samples, uint32_t sample_rate, uint32_t channels,
    uint8_t *dst, size_t dst_cap
) {
    if (!pcm || !dst || sample_rate == 0u || channels == 0u || channels > 8u || dst_cap < 24u) return 0u;
    if (n_samples > XM_MAX_AUDIO_SAMPLES || n_samples > SIZE_MAX / 2u || n_samples > (size_t)UINT32_MAX) {
        return 0u;
    }
    if ((n_samples % (size_t)channels) != 0u) return 0u;

    const uint8_t *pcm_bytes = (const uint8_t *)pcm;
    uint32_t crc = xm_crc32(pcm_bytes, n_samples * 2u);

    uint8_t *hi = (uint8_t *)malloc(n_samples ? n_samples : 1u);
    uint8_t *lo = (uint8_t *)malloc(n_samples ? n_samples : 1u);
    if (!hi || !lo) { free(hi); free(lo); return 0u; }

    /* Byte-level unaligned-safe Order-1 Delta per channel + unsigned ZigZag */
    for (size_t i = 0u; i < n_samples; i++) {
        uint16_t cur = xm_get_u16_le(pcm_bytes + i * 2u);
        uint16_t prev = (i >= (size_t)channels) ? xm_get_u16_le(pcm_bytes + (i - (size_t)channels) * 2u) : 0u;
        uint16_t udiff = (uint16_t)(cur - prev);
        uint16_t sign_mask = (uint16_t)(0u - (uint16_t)(udiff >> 15));
        uint16_t zz = (uint16_t)((uint16_t)(udiff << 1) ^ sign_mask);
        hi[i] = (uint8_t)(zz >> 8);
        lo[i] = (uint8_t)(zz & 0xFFu);
    }

    size_t p = 20u;
    size_t l_hi = xm_tans11_pack_plane(hi, n_samples, dst + p, dst_cap - p);
    if (!l_hi || l_hi > dst_cap - p) { free(hi); free(lo); return 0u; }
    p += l_hi;

    size_t l_lo = xm_tans11_pack_plane(lo, n_samples, dst + p, dst_cap - p);
    free(hi); free(lo);
    if (!l_lo) return 0u;
    dst[0] = 'X'; dst[1] = 'A'; dst[2] = 'U'; dst[3] = 'D';
    xm_put_u32(dst + 4, (uint32_t)n_samples);
    xm_put_u32(dst + 8, sample_rate);
    xm_put_u32(dst + 12, channels);
    xm_put_u32(dst + 16, crc);
    return p + l_lo;
}

XENO_KERNEL_API int xeno_media_unpack_audio_pcm16(
    const uint8_t *src, size_t src_len, void *out, size_t out_samples_cap,
    uint32_t *sr_out, uint32_t *ch_out
) {
    if (!src || !out || src_len < 22u) return -1;
    if (src[0] != 'X' || src[1] != 'A' || src[2] != 'U' || src[3] != 'D') return -2;

    size_t n_samples = (size_t)xm_get_u32(src + 4);
    uint32_t sr = xm_get_u32(src + 8);
    uint32_t ch = xm_get_u32(src + 12);
    uint32_t stored_crc = xm_get_u32(src + 16);
    if (sr == 0u || ch == 0u || ch > 8u) return -3;
    if ((n_samples % (size_t)ch) != 0u) return -3;
    if (n_samples > XM_MAX_AUDIO_SAMPLES || n_samples > SIZE_MAX / 2u || n_samples > out_samples_cap) {
        return -4;
    }

    /* Zero-alloc pre-validation of both plane headers and exact container length */
    size_t v_c1 = 0u, v_c2 = 0u;
    int vr1 = xm_tans11_validate_plane(src + 20u, src_len - 20u, n_samples, &v_c1, NULL);
    if (vr1 != 0) return -10 + vr1;
    if (v_c1 > src_len - 20u) return -19;
    int vr2 = xm_tans11_validate_plane(src + 20u + v_c1, src_len - 20u - v_c1, n_samples, &v_c2, NULL);
    if (vr2 != 0) return -20 + vr2;
    if (v_c2 != src_len - 20u - v_c1) return -6; /* reject trailing bytes */

    uint8_t *hi = (uint8_t *)malloc(n_samples ? n_samples : 1u);
    uint8_t *lo = (uint8_t *)malloc(n_samples ? n_samples : 1u);
    if (!hi || !lo) { free(hi); free(lo); return -5; }

    size_t c1 = 0u, c2 = 0u;
    int rc1 = xm_tans11_unpack_plane(src + 20u, src_len - 20u, hi, n_samples, &c1);
    if (rc1 != 0) { free(hi); free(lo); return -10 + rc1; }
    if (c1 > src_len - 20u) { free(hi); free(lo); return -19; }
    int rc2 = xm_tans11_unpack_plane(src + 20u + c1, src_len - 20u - c1, lo, n_samples, &c2);
    if (rc2 != 0) { free(hi); free(lo); return -20 + rc2; }
    if (c2 != src_len - 20u - c1) { free(hi); free(lo); return -6; }

    uint8_t *out_bytes = (uint8_t *)out;
    for (size_t i = 0u; i < n_samples; i++) {
        uint16_t zz = (uint16_t)(((uint16_t)hi[i] << 8) | (uint16_t)lo[i]);
        uint16_t udiff = (uint16_t)((zz >> 1) ^ (uint16_t)(0u - (uint16_t)(zz & 1u)));
        uint16_t prev = (i >= (size_t)ch) ? xm_get_u16_le(out_bytes + (i - (size_t)ch) * 2u) : 0u;
        xm_put_u16_le(out_bytes + i * 2u, (uint16_t)(prev + udiff));
    }
    free(hi); free(lo);

    uint32_t actual_crc = xm_crc32(out_bytes, n_samples * 2u);
    if (actual_crc != stored_crc) return -7;
    if (sr_out) *sr_out = sr;
    if (ch_out) *ch_out = ch;
    return 0;
}

/* =========================================================================
 * 3. XBIN — Generic Lossless Byte-Stream Codec (any format: HTML, CSS, JS,
 *    JSON, UTF-8 text, arbitrary binary) via the same 5-lane tANS-11 engine.
 * Header (12 bytes):
 *   [0..3]   "XBIN"
 *   [4..7]   raw length n (u32 LE)
 *   [8..11]  crc32 of raw bytes (u32 LE)
 *   [12..]   tANS-11 plane (raw fallback included, so always bit-exact)
 * ========================================================================= */
#define XM_BIN_HDR 12u

XENO_KERNEL_API size_t xeno_media_bytes_bound(size_t n) {
    if (n > XM_MAX_BIN_BYTES || n > SIZE_MAX - 64u) return 0u;
    return n + 64u;
}

XENO_KERNEL_API size_t xeno_media_pack_bytes(const uint8_t *in, size_t n, uint8_t *dst, size_t dst_cap) {
    if (!dst || (!in && n != 0u) || n > XM_MAX_BIN_BYTES || n > (size_t)UINT32_MAX) return 0u;
    if (dst_cap < XM_BIN_HDR + 1u) return 0u;
    uint32_t crc = (n != 0u) ? xm_crc32(in, n) : 0u;
    size_t plen = xm_tans11_pack_plane(in, n, dst + XM_BIN_HDR, dst_cap - XM_BIN_HDR);
    if (plen == 0u) return 0u;
    dst[0] = 'X'; dst[1] = 'B'; dst[2] = 'I'; dst[3] = 'N';
    xm_put_u32(dst + 4, (uint32_t)n);
    xm_put_u32(dst + 8, crc);
    return XM_BIN_HDR + plen;
}

XENO_KERNEL_API int xeno_media_unpack_bytes(const uint8_t *src, size_t src_len, uint8_t *out, size_t out_cap) {
    if (!src || src_len < XM_BIN_HDR + 1u) return -1;
    if (src[0] != 'X' || src[1] != 'B' || src[2] != 'I' || src[3] != 'N') return -2;
    size_t n = (size_t)xm_get_u32(src + 4);
    uint32_t stored_crc = xm_get_u32(src + 8);
    if (n > XM_MAX_BIN_BYTES) return -3;
    if (n > out_cap || (!out && n != 0u)) return -4;
    size_t consumed = 0u;
    int rc = xm_tans11_unpack_plane(src + XM_BIN_HDR, src_len - XM_BIN_HDR, out, n, &consumed);
    if (rc != 0) return -10 + rc;
    if (consumed != src_len - XM_BIN_HDR) return -6; /* reject trailing bytes */
    if (n != 0u && xm_crc32(out, n) != stored_crc) return -7;
    return 0;
}

/* =========================================================================
 * M8: XMVP — Zero-Residual (CBP = 0) 8x8 Motion-Vector Delta Frame Codec
 *     Container: "XMVP" | u32 w_blk | u32 h_blk | u32 crc32 | u8 mode
 *     mode 0: uniform (dx0, dy0, ref0) in 3 bytes total (20 B frame!)
 *     mode 1: RLE (count-1, dx, dy, ref) tuples (lossless, bit-exact)
 *     mode 2: raw (dx, dy, ref) triples (guaranteed bound)
 * ========================================================================= */
XENO_KERNEL_API size_t xeno_media_mv_bound(uint32_t w_blk, uint32_t h_blk) {
    size_t n = 0u;
    if (!xm_mv_count(w_blk, h_blk, &n)) return 0u;
    return 17u + n * 3u;
}

XENO_KERNEL_API size_t xeno_media_pack_mv_frame(
    const int8_t *mv_dx,
    const int8_t *mv_dy,
    const uint8_t *ref_idx,
    uint32_t w_blk,
    uint32_t h_blk,
    uint8_t *dst,
    size_t dst_cap
) {
    size_t n = 0u;
    if (!mv_dx || !mv_dy || !ref_idx || !dst || dst_cap < 20u || !xm_mv_count(w_blk, h_blk, &n)) {
        return 0u;
    }

    size_t raw_bytes = n * 3u;
    uint32_t crc = 0u;
    int uniform = 1;
    uint8_t u0 = (uint8_t)mv_dx[0];
    uint8_t u1 = (uint8_t)mv_dy[0];
    uint8_t u2 = ref_idx[0];
    uint8_t chunk[384]; /* 128 triples on stack — zero heap alloc */
    size_t ci = 0u;
    for (size_t i = 0u; i < n; i++) {
        uint8_t d0 = (uint8_t)mv_dx[i];
        uint8_t d1 = (uint8_t)mv_dy[i];
        uint8_t d2 = ref_idx[i];
        if (d0 != u0 || d1 != u1 || d2 != u2) uniform = 0;
        chunk[ci++] = d0;
        chunk[ci++] = d1;
        chunk[ci++] = d2;
        if (ci == sizeof(chunk)) {
            crc = xm_crc32_update(crc, chunk, ci);
            ci = 0u;
        }
    }
    if (ci > 0u) {
        crc = xm_crc32_update(crc, chunk, ci);
    }

    dst[0] = 'X'; dst[1] = 'M'; dst[2] = 'V'; dst[3] = 'P';
    xm_put_u32(dst + 4, w_blk);
    xm_put_u32(dst + 8, h_blk);
    xm_put_u32(dst + 12, crc);

    /* Mode 0: all blocks share identical (dx, dy, ref) -> 20 bytes total */
    if (uniform) {
        dst[16] = 0u;
        dst[17] = u0;
        dst[18] = u1;
        dst[19] = u2;
        return 20u;
    }

    /* Mode 1: RLE runs of (count-1, dx, dy, ref) when smaller than raw */
    size_t p = 17u;
    int rle_ok = 1;
    size_t i = 0u;
    while (i < n) {
        uint8_t d0 = (uint8_t)mv_dx[i], d1 = (uint8_t)mv_dy[i], d2 = ref_idx[i];
        size_t run = 1u;
        while (run < n - i && run < 256u &&
               (uint8_t)mv_dx[i + run] == d0 &&
               (uint8_t)mv_dy[i + run] == d1 &&
               ref_idx[i + run] == d2) {
            run++;
        }
        if (dst_cap - p < 4u || raw_bytes - (p - 17u) <= 4u) {
            rle_ok = 0;
            break;
        }
        dst[p++] = (uint8_t)(run - 1u);
        dst[p++] = d0;
        dst[p++] = d1;
        dst[p++] = d2;
        i += run;
    }
    if (rle_ok) {
        dst[16] = 1u;
        return p;
    }

    /* Mode 2: raw fallback */
    if (dst_cap - 17u < raw_bytes) {
        return 0u;
    }
    dst[16] = 2u;
    uint8_t *raw_dst = dst + 17u;
    for (size_t k = 0u; k < n; k++) {
        raw_dst[k * 3u]      = (uint8_t)mv_dx[k];
        raw_dst[k * 3u + 1u] = (uint8_t)mv_dy[k];
        raw_dst[k * 3u + 2u] = ref_idx[k];
    }
    return 17u + raw_bytes;
}

XENO_KERNEL_API int xeno_media_unpack_mv_frame(
    const uint8_t *src,
    size_t src_len,
    int8_t *mv_dx_out,
    int8_t *mv_dy_out,
    uint8_t *ref_idx_out,
    size_t blk_cap,
    uint32_t *w_blk_out,
    uint32_t *h_blk_out
) {
    if (!src || !mv_dx_out || !mv_dy_out || !ref_idx_out || src_len < 17u) return -1;
    if (src[0] != 'X' || src[1] != 'M' || src[2] != 'V' || src[3] != 'P') return -2;

    uint32_t w_blk = xm_get_u32(src + 4);
    uint32_t h_blk = xm_get_u32(src + 8);
    uint32_t stored_crc = xm_get_u32(src + 12);
    uint8_t mode = src[16];
    size_t n = 0u;
    if (!xm_mv_count(w_blk, h_blk, &n)) return -3;
    if (n > blk_cap) return -4;

    if (mode == 0u) {
        if (src_len != 20u) return -5;
        int8_t dx = xm_u8_to_i8(src[17]);
        int8_t dy = xm_u8_to_i8(src[18]);
        uint8_t rf = src[19];
        for (size_t i = 0u; i < n; i++) {
            mv_dx_out[i] = dx;
            mv_dy_out[i] = dy;
            ref_idx_out[i] = rf;
        }
    } else if (mode == 1u) {
        size_t p = 17u, o = 0u;
        while (o < n) {
            if (src_len - p < 4u) return -6;
            size_t run = (size_t)src[p++] + 1u;
            int8_t dx = xm_u8_to_i8(src[p++]);
            int8_t dy = xm_u8_to_i8(src[p++]);
            uint8_t rf = src[p++];
            if (run > n - o) return -7;
            for (size_t k = 0u; k < run; k++) {
                mv_dx_out[o + k] = dx;
                mv_dy_out[o + k] = dy;
                ref_idx_out[o + k] = rf;
            }
            o += run;
        }
        if (p != src_len) return -6; /* reject trailing bytes */
    } else if (mode == 2u) {
        size_t raw_bytes = n * 3u;
        if (src_len - 17u != raw_bytes) return -8;
        const uint8_t *raw = src + 17u;
        for (size_t i = 0u; i < n; i++) {
            mv_dx_out[i] = xm_u8_to_i8(raw[i * 3u]);
            mv_dy_out[i] = xm_u8_to_i8(raw[i * 3u + 1u]);
            ref_idx_out[i] = raw[i * 3u + 2u];
        }
    } else {
        return -9;
    }

    /* Streaming CRC32 over decoded triples — zero heap alloc */
    uint32_t actual_crc = 0u;
    uint8_t chunk[384];
    size_t ci = 0u;
    for (size_t i = 0u; i < n; i++) {
        chunk[ci++] = (uint8_t)mv_dx_out[i];
        chunk[ci++] = (uint8_t)mv_dy_out[i];
        chunk[ci++] = ref_idx_out[i];
        if (ci == sizeof(chunk)) {
            actual_crc = xm_crc32_update(actual_crc, chunk, ci);
            ci = 0u;
        }
    }
    if (ci > 0u) {
        actual_crc = xm_crc32_update(actual_crc, chunk, ci);
    }
    if (actual_crc != stored_crc) return -11;
    if (w_blk_out) *w_blk_out = w_blk;
    if (h_blk_out) *h_blk_out = h_blk;
    return 0;
}

/* =========================================================================
 * M8: H264-BIPRED-CNN — Exact ITU-T H.264 §8.4.2.3.2 weighted bi-prediction:
 *   Clip1_Y(((w0 * p0 + w1 * p1 + (1 << (r - 1))) >> r) + offset)
 * Pure integer arithmetic (0 floats), 0-diff vs Python reference.
 * ========================================================================= */
XENO_KERNEL_API int xeno_media_h264_bipred_conv3x3(
    const uint8_t *in_plane,
    int32_t width,
    int32_t height,
    int32_t w0,
    int32_t w1,
    int32_t shift_r,
    int32_t offset,
    uint8_t *out_plane
) {
    if (!in_plane || !out_plane || out_plane == in_plane ||
        width <= 0 || height <= 0 || shift_r < 0 || shift_r > 15) {
        return -1;
    }
    size_t w = (size_t)width;
    size_t h = (size_t)height;
    if (h > SIZE_MAX / w) {
        return -1;
    }
#ifdef UINTPTR_MAX
    size_t total = w * h;
    uintptr_t a = (uintptr_t)in_plane;
    uintptr_t b = (uintptr_t)out_plane;
    if ((a < b && b - a < total) || (b < a && a - b < total)) {
        return -1;
    }
#endif
    const int64_t rnd = (shift_r > 0) ? ((int64_t)1 << (shift_r - 1)) : 0;
    const int64_t lw0 = (int64_t)w0;
    const int64_t lw1 = (int64_t)w1;
    const int64_t loff = (int64_t)offset;

    for (size_t y = 0u; y < h; y++) {
        size_t ym = (y > 0u) ? (y - 1u) : 0u;
        size_t yp = (y + 1u < h) ? (y + 1u) : (h - 1u);
        size_t row_m = ym * w;
        size_t row_c = y * w;
        size_t row_p = yp * w;
        size_t x = 0u;
#if defined(__AVX2__) && !defined(__FTLC__)
        if (w >= 10u && w0 >= -1000 && w0 <= 1000 && w1 >= -1000 && w1 <= 1000 &&
            offset >= -10000 && offset <= 10000) {
            /* Edge x == 0 via scalar */
            {
                int64_t p0 = (int64_t)in_plane[row_c];
                int32_t sum8 =
                    (int32_t)in_plane[row_m] + (int32_t)in_plane[row_m] + (int32_t)in_plane[row_m + 1u] +
                    (int32_t)in_plane[row_c] + (int32_t)in_plane[row_c + 1u] +
                    (int32_t)in_plane[row_p] + (int32_t)in_plane[row_p] + (int32_t)in_plane[row_p + 1u];
                int64_t p1 = (int64_t)((sum8 + 4) >> 3);
                int64_t acc = lw0 * p0 + lw1 * p1 + rnd;
                int64_t val = (shift_r == 0) ? acc :
                    (acc >= 0 ? (int64_t)((uint64_t)acc >> (unsigned)shift_r)
                              : -((int64_t)(((uint64_t)(-(acc + 1))) >> (unsigned)shift_r)) - 1);
                int64_t ov = val + loff;
                out_plane[row_c] = (uint8_t)(ov < 0 ? 0 : (ov > 255 ? 255 : ov));
            }
            const __m256i vw0 = _mm256_set1_epi32(w0);
            const __m256i vw1 = _mm256_set1_epi32(w1);
            const __m256i vrnd = _mm256_set1_epi32((int32_t)rnd);
            const __m256i voff = _mm256_set1_epi32(offset);
            const __m256i v4 = _mm256_set1_epi32(4);
            const __m256i v0 = _mm256_setzero_si256();
            const __m256i v255 = _mm256_set1_epi32(255);
            const __m128i vsh = _mm_cvtsi32_si128(shift_r);
            x = 1u;
            for (; x + 8u < w; x += 8u) {
                __m256i m_l = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_m + x - 1u)));
                __m256i m_c = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_m + x)));
                __m256i m_r = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_m + x + 1u)));
                __m256i c_l = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_c + x - 1u)));
                __m256i c_c = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_c + x)));
                __m256i c_r = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_c + x + 1u)));
                __m256i p_l = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_p + x - 1u)));
                __m256i p_c = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_p + x)));
                __m256i p_r = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(const void *)(in_plane + row_p + x + 1u)));
                __m256i s8 = _mm256_add_epi32(
                    _mm256_add_epi32(_mm256_add_epi32(m_l, m_c), _mm256_add_epi32(m_r, c_l)),
                    _mm256_add_epi32(_mm256_add_epi32(c_r, p_l), _mm256_add_epi32(p_c, p_r))
                );
                __m256i p1 = _mm256_srli_epi32(_mm256_add_epi32(s8, v4), 3);
                __m256i acc = _mm256_add_epi32(
                    _mm256_add_epi32(_mm256_mullo_epi32(vw0, c_c), _mm256_mullo_epi32(vw1, p1)),
                    vrnd
                );
                __m256i val = (shift_r == 0) ? acc : _mm256_sra_epi32(acc, vsh);
                __m256i ov = _mm256_add_epi32(val, voff);
                ov = _mm256_min_epi32(_mm256_max_epi32(ov, v0), v255);
                __m128i p16 = _mm_packus_epi32(_mm256_castsi256_si128(ov), _mm256_extracti128_si256(ov, 1));
                __m128i p8 = _mm_packus_epi16(p16, p16);
                _mm_storel_epi64((__m128i *)(void *)(out_plane + row_c + x), p8);
            }
        }
#elif (defined(__ARM_NEON) || defined(__ARM_NEON__)) && !defined(__FTLC__)
        if (w >= 6u && w0 >= -1000 && w0 <= 1000 && w1 >= -1000 && w1 <= 1000 &&
            offset >= -10000 && offset <= 10000) {
            /* Edge x == 0 via scalar loop fallback at end if needed; handle here */
            x = 0u;
        }
#endif
        for (; x < w; x++) {
            size_t xm = (x > 0u) ? (x - 1u) : 0u;
            size_t xp = (x + 1u < w) ? (x + 1u) : (w - 1u);
            /* Center pixel as p0; 4-neighbor + diagonal mean as p1 (exact integer 3x3) */
            int64_t p0 = (int64_t)in_plane[row_c + x];
            int32_t sum8 =
                (int32_t)in_plane[row_m + xm] +
                (int32_t)in_plane[row_m + x] +
                (int32_t)in_plane[row_m + xp] +
                (int32_t)in_plane[row_c + xm] +
                (int32_t)in_plane[row_c + xp] +
                (int32_t)in_plane[row_p + xm] +
                (int32_t)in_plane[row_p + x] +
                (int32_t)in_plane[row_p + xp];
            int64_t p1 = (int64_t)((sum8 + 4) >> 3);
            int64_t acc = lw0 * p0 + lw1 * p1 + rnd;
            /* Exact floor division by 2^shift_r (matches H.264 §8.4.2.3.2 arithmetic shift) */
            int64_t val;
            if (shift_r == 0) {
                val = acc;
            } else if (acc >= 0) {
                val = (int64_t)((uint64_t)acc >> (unsigned)shift_r);
            } else {
                uint64_t mag = (uint64_t)(-(acc + 1));
                val = -((int64_t)(mag >> (unsigned)shift_r)) - 1;
            }
            int64_t out_v = val + loff;
            if (out_v < 0) out_v = 0;
            else if (out_v > 255) out_v = 255;
            out_plane[row_c + x] = (uint8_t)out_v;
        }
    }
    return 0;
}

/* =========================================================================
 * v11.0 #344: XMD1 — Inter-frame 64x64 Tile Delta Codec
 * Header (36 bytes):
 *   [0..3]   "XMD1"
 *   [4..7]   width (u32 LE)
 *   [8..11]  height (u32 LE)
 *   [12..15] bpp (u32 LE: 1, 3, or 4)
 *   [16..19] tile_size (u32 LE: 64)
 *   [20..23] tiles_x (u32 LE)
 *   [24..27] tiles_y (u32 LE)
 *   [28..31] full_crc32: IEEE CRC32 of reconstructed curr_pixels
 *   [32..35] stream_crc32: IEEE CRC32 of [0..31] followed by [36..src_len)
 * Tile records (row-major):
 *   0x00: unchanged tile (copy from prev_pixels)
 *   0x01: [0x01][u32 len][XIMG/XMG2 of (curr_tile - prev_tile) mod 256]
 *   0x02: [0x02][u32 len][XIMG/XMG2 of curr_tile]
 * ========================================================================= */
#define XM_DELTA_HDR_SZ 36u

XENO_KERNEL_API size_t xeno_media_tile_delta_bound(uint32_t w, uint32_t h, uint32_t bpp) {
    uint32_t tiles_x = 0u, tiles_y = 0u;
    size_t n_tiles = 0u;
    if (!xm_tiled_dims(w, h, bpp, NULL, &tiles_x, &tiles_y, &n_tiles)) return 0u;
    size_t bound = XM_DELTA_HDR_SZ;
    for (uint32_t ty = 0u; ty < tiles_y; ty++) {
        uint32_t y0 = ty * XM_TILE_SIZE;
        uint32_t th = (h - y0 < XM_TILE_SIZE) ? (h - y0) : XM_TILE_SIZE;
        for (uint32_t tx = 0u; tx < tiles_x; tx++) {
            uint32_t x0 = tx * XM_TILE_SIZE;
            uint32_t tw = (w - x0 < XM_TILE_SIZE) ? (w - x0) : XM_TILE_SIZE;
            size_t tb = xeno_media_image_bound(tw, th, bpp);
            if (tb == 0u || tb > SIZE_MAX - 5u || (tb + 5u) > SIZE_MAX - bound) return 0u;
            bound += 5u + tb;
        }
    }
    return bound;
}

XENO_KERNEL_API size_t xeno_media_pack_tile_delta(
    const uint8_t *prev_pixels,
    const uint8_t *curr_pixels,
    uint32_t w,
    uint32_t h,
    uint32_t bpp,
    uint8_t *dst,
    size_t dst_cap
) {
    size_t stride = 0u, total_bytes = 0u, n_tiles = 0u;
    uint32_t tiles_x = 0u, tiles_y = 0u;
    if (!prev_pixels || !curr_pixels || !dst ||
        !xm_image_bytes(w, h, bpp, &stride, &total_bytes) ||
        !xm_tiled_dims(w, h, bpp, NULL, &tiles_x, &tiles_y, &n_tiles)) {
        return 0u;
    }
    if (n_tiles > SIZE_MAX - XM_DELTA_HDR_SZ || dst_cap < XM_DELTA_HDR_SZ + n_tiles) return 0u;

    size_t max_tile = (size_t)XM_TILE_SIZE * (size_t)XM_TILE_SIZE * (size_t)bpp;
    size_t max_enc = xeno_media_image_bound(XM_TILE_SIZE, XM_TILE_SIZE, bpp);
    if (max_enc == 0u) return 0u;

    uint8_t *t_cur = (uint8_t *)malloc(max_tile);
    uint8_t *t_dif = (uint8_t *)malloc(max_tile);
    uint8_t *enc_d = (uint8_t *)malloc(max_enc);
    uint8_t *enc_i = (uint8_t *)malloc(max_enc);
    if (!t_cur || !t_dif || !enc_d || !enc_i) {
        free(t_cur); free(t_dif); free(enc_d); free(enc_i);
        return 0u;
    }

    size_t cursor = XM_DELTA_HDR_SZ;
    for (uint32_t ty = 0u; ty < tiles_y; ty++) {
        uint32_t y0 = ty * XM_TILE_SIZE;
        uint32_t th = (h - y0 < XM_TILE_SIZE) ? (h - y0) : XM_TILE_SIZE;
        for (uint32_t tx = 0u; tx < tiles_x; tx++) {
            uint32_t x0 = tx * XM_TILE_SIZE;
            uint32_t tw = (w - x0 < XM_TILE_SIZE) ? (w - x0) : XM_TILE_SIZE;
            size_t t_stride = (size_t)tw * (size_t)bpp;
            int same = 1;
            for (uint32_t ry = 0u; ry < th; ry++) {
                size_t row_off = ((size_t)(y0 + ry) * stride) + ((size_t)x0 * (size_t)bpp);
                const uint8_t *pr = prev_pixels + row_off;
                const uint8_t *cr = curr_pixels + row_off;
                uint8_t *tc = t_cur + (size_t)ry * t_stride;
                uint8_t *td = t_dif + (size_t)ry * t_stride;
                for (size_t k = 0u; k < t_stride; k++) {
                    uint8_t cv = cr[k];
                    uint8_t dv = (uint8_t)(cv - pr[k]);
                    tc[k] = cv;
                    td[k] = dv;
                    if (dv != 0u) same = 0;
                }
            }
            if (same) {
                if (cursor >= dst_cap) {
                    free(t_cur); free(t_dif); free(enc_d); free(enc_i);
                    return 0u;
                }
                dst[cursor++] = 0x00u;
                continue;
            }
            size_t ld = xeno_media_pack_image(t_dif, tw, th, bpp, enc_d, max_enc);
            size_t li = xeno_media_pack_image(t_cur, tw, th, bpp, enc_i, max_enc);
            if (ld == 0u && li == 0u) {
                free(t_cur); free(t_dif); free(enc_d); free(enc_i);
                return 0u;
            }
            uint8_t tag = 0x01u;
            const uint8_t *best = enc_d;
            size_t best_len = ld;
            if (ld == 0u || (li > 0u && li < ld)) {
                tag = 0x02u;
                best = enc_i;
                best_len = li;
            }
            if (best_len > (size_t)UINT32_MAX || dst_cap - cursor < 5u || best_len > dst_cap - cursor - 5u) {
                free(t_cur); free(t_dif); free(enc_d); free(enc_i);
                return 0u;
            }
            dst[cursor++] = tag;
            xm_put_u32(dst + cursor, (uint32_t)best_len);
            cursor += 4u;
            memcpy(dst + cursor, best, best_len);
            cursor += best_len;
        }
    }
    free(t_cur); free(t_dif); free(enc_d); free(enc_i);

    uint32_t full_crc = xm_crc32(curr_pixels, total_bytes);
    dst[0] = 'X'; dst[1] = 'M'; dst[2] = 'D'; dst[3] = '1';
    xm_put_u32(dst + 4, w);
    xm_put_u32(dst + 8, h);
    xm_put_u32(dst + 12, bpp);
    xm_put_u32(dst + 16, XM_TILE_SIZE);
    xm_put_u32(dst + 20, tiles_x);
    xm_put_u32(dst + 24, tiles_y);
    xm_put_u32(dst + 28, full_crc);
    uint32_t stream_crc = xm_crc32_update(xm_crc32(dst, 32u), dst + XM_DELTA_HDR_SZ, cursor - XM_DELTA_HDR_SZ);
    xm_put_u32(dst + 32, stream_crc);
    return cursor;
}

XENO_KERNEL_API int xeno_media_unpack_tile_delta(
    const uint8_t *prev_pixels,
    const uint8_t *src,
    size_t src_len,
    uint8_t *out_pixels,
    size_t out_cap,
    uint32_t *w_out,
    uint32_t *h_out,
    uint32_t *bpp_out
) {
    if (!prev_pixels || !src || !out_pixels || src_len < XM_DELTA_HDR_SZ + 1u) return -1;
    if (src[0] != 'X' || src[1] != 'M' || src[2] != 'D' || src[3] != '1') return -2;

    uint32_t w = xm_get_u32(src + 4);
    uint32_t h = xm_get_u32(src + 8);
    uint32_t bpp = xm_get_u32(src + 12);
    uint32_t tile_sz = xm_get_u32(src + 16);
    uint32_t tiles_x = xm_get_u32(src + 20);
    uint32_t tiles_y = xm_get_u32(src + 24);
    uint32_t stored_full_crc = xm_get_u32(src + 28);
    uint32_t stored_stream_crc = xm_get_u32(src + 32);

    if (tile_sz != XM_TILE_SIZE) return -3;
    size_t stride = 0u, total_bytes = 0u, n_tiles = 0u;
    uint32_t exp_tx = 0u, exp_ty = 0u;
    if (!xm_image_bytes(w, h, bpp, &stride, &total_bytes) ||
        !xm_tiled_dims(w, h, bpp, NULL, &exp_tx, &exp_ty, &n_tiles)) {
        return -3;
    }
    if (tiles_x != exp_tx || tiles_y != exp_ty) return -3;
    if (total_bytes > out_cap) return -4;
    if (n_tiles > src_len - XM_DELTA_HDR_SZ) return -4;

    uint32_t calc_stream_crc = xm_crc32_update(xm_crc32(src, 32u), src + XM_DELTA_HDR_SZ, src_len - XM_DELTA_HDR_SZ);
    if (calc_stream_crc != stored_stream_crc) return -7;

    /* Pre-validate framing strictly before touching out_pixels */
    size_t vcur = XM_DELTA_HDR_SZ;
    for (size_t i = 0u; i < n_tiles; i++) {
        if (vcur >= src_len) return -6;
        uint8_t tag = src[vcur++];
        if (tag == 0x00u) continue;
        if (tag != 0x01u && tag != 0x02u) return -5;
        if (src_len - vcur < 4u) return -6;
        size_t tlen = (size_t)xm_get_u32(src + vcur);
        vcur += 4u;
        if (tlen < 21u || tlen > src_len - vcur) return -6;
        vcur += tlen;
    }
    if (vcur != src_len) return -6;

    size_t max_tile = (size_t)XM_TILE_SIZE * (size_t)XM_TILE_SIZE * (size_t)bpp;
    uint8_t *tile_buf = (uint8_t *)malloc(max_tile);
    if (!tile_buf) return -9;

    size_t cursor = XM_DELTA_HDR_SZ;
    for (uint32_t ty = 0u; ty < tiles_y; ty++) {
        uint32_t y0 = ty * XM_TILE_SIZE;
        uint32_t th = (h - y0 < XM_TILE_SIZE) ? (h - y0) : XM_TILE_SIZE;
        for (uint32_t tx = 0u; tx < tiles_x; tx++) {
            uint32_t x0 = tx * XM_TILE_SIZE;
            uint32_t tw = (w - x0 < XM_TILE_SIZE) ? (w - x0) : XM_TILE_SIZE;
            size_t t_stride = (size_t)tw * (size_t)bpp;
            size_t t_bytes = t_stride * (size_t)th;
            uint8_t tag = src[cursor++];

            if (tag == 0x00u) {
                if (prev_pixels != out_pixels) {
                    for (uint32_t ry = 0u; ry < th; ry++) {
                        size_t row_off = ((size_t)(y0 + ry) * stride) + ((size_t)x0 * (size_t)bpp);
                        memcpy(out_pixels + row_off, prev_pixels + row_off, t_stride);
                    }
                }
                continue;
            }
            size_t tlen = (size_t)xm_get_u32(src + cursor);
            cursor += 4u;
            uint32_t uw = 0u, uh = 0u, ub = 0u;
            int rc = xeno_media_unpack_image(src + cursor, tlen, tile_buf, t_bytes, &uw, &uh, &ub);
            cursor += tlen;
            if (rc != 0 || uw != tw || uh != th || ub != bpp) {
                free(tile_buf);
                return (rc != 0) ? (-10 + rc) : -8;
            }
            for (uint32_t ry = 0u; ry < th; ry++) {
                size_t row_off = ((size_t)(y0 + ry) * stride) + ((size_t)x0 * (size_t)bpp);
                const uint8_t *tr = tile_buf + (size_t)ry * t_stride;
                uint8_t *dst_r = out_pixels + row_off;
                if (tag == 0x01u) {
                    const uint8_t *pr = prev_pixels + row_off;
                    for (size_t k = 0u; k < t_stride; k++) {
                        dst_r[k] = (uint8_t)(pr[k] + tr[k]);
                    }
                } else {
                    memcpy(dst_r, tr, t_stride);
                }
            }
        }
    }
    free(tile_buf);

    if (xm_crc32(out_pixels, total_bytes) != stored_full_crc) return -8;
    if (w_out) *w_out = w;
    if (h_out) *h_out = h;
    if (bpp_out) *bpp_out = bpp;
    return 0;
}

/* =========================================================================
 * v12.0 Zero-libm double math helpers (used by resampler, FFT, HPF+AEC)
 * ========================================================================= */
static double xm_fabs_d(double x) { return (x < 0.0) ? -x : x; }

static double xm_sqrt_d(double x) {
    if (!(x > 0.0)) return 0.0;
    uint64_t bits = 0u;
    memcpy(&bits, &x, sizeof(bits));
    bits = (bits >> 1) + 0x1FF8000000000000ULL;
    double g = 0.0;
    memcpy(&g, &bits, sizeof(g));
    for (int i = 0; i < 6; i++) g = 0.5 * (g + x / g);
    return g;
}

/* Pure-C99 sin(pi * t) for any finite t (zero libm). */
static double xm_sin_pi_d(double t) {
    double sign = 1.0;
    if (t < 0.0) { t = -t; sign = -1.0; }
    /* Reduce t modulo 2.0 */
    int64_t k = (int64_t)(t * 0.5);
    t -= (double)k * 2.0;
    if (t >= 2.0) t -= 2.0;
    if (t < 0.0) t += 2.0;
    if (t > 1.0) { t -= 1.0; sign = -sign; }
    if (t > 0.5) t = 1.0 - t;
    double x = t * 3.14159265358979323846;
    double x2 = x * x;
    double s = x;
    double term = x;
    for (int n = 1; n <= 7; n++) {
        term *= -x2 / (double)((2 * n) * (2 * n + 1));
        s += term;
    }
    return sign * s;
}

static double xm_cos_pi_d(double t) {
    return xm_sin_pi_d(t + 0.5);
}

/* Pure-C99 log10(x) for x > 0 via IEEE-754 exponent split + atanh series. */
static double xm_log10_d(double x) {
    if (!(x > 0.0)) return -120.0;
    uint64_t bits = 0u;
    memcpy(&bits, &x, sizeof(bits));
    int exp2 = (int)((bits >> 52) & 0x7FFu) - 1023;
    bits = (bits & 0x000FFFFFFFFFFFFFULL) | 0x3FF0000000000000ULL;
    double m = 0.0;
    memcpy(&m, &bits, sizeof(m));
    if (m > 1.4142135623730950488) { m *= 0.5; exp2++; }
    double y = (m - 1.0) / (m + 1.0);
    double y2 = y * y;
    double ln_m = 0.0;
    double p = y;
    for (int k = 0; k < 10; k++) {
        ln_m += p / (double)(2 * k + 1);
        p *= y2;
    }
    ln_m *= 2.0;
    double ln_x = ln_m + (double)exp2 * 0.69314718055994530942;
    return ln_x * 0.43429448190325182765;
}

static uint32_t xm_get_u32_be(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8)  | (uint32_t)p[3];
}

static uint32_t xm_adler32(const uint8_t *data, size_t n) {
    uint32_t a = 1u, b = 0u;
    size_t i = 0u;
    while (i < n) {
        size_t chunk = (n - i > 5552u) ? 5552u : (n - i);
        for (size_t k = 0u; k < chunk; k++) {
            a += data[i + k];
            b += a;
        }
        a %= 65521u;
        b %= 65521u;
        i += chunk;
    }
    return (b << 16) | a;
}

/* =========================================================================
 * v12.0 #110 — Pure C99 QOI & stored-DEFLATE PNG decoders
 * ========================================================================= */
XENO_KERNEL_API int xeno_img_decode_qoi(
    const uint8_t *src,
    size_t src_len,
    uint8_t *out_rgba,
    size_t out_cap,
    uint32_t *w_out,
    uint32_t *h_out
) {
    if (!src || !out_rgba || src_len < 22u) return -1;
    if (src[0] != 'q' || src[1] != 'o' || src[2] != 'i' || src[3] != 'f') return -2;
    uint32_t w = xm_get_u32_be(src + 4);
    uint32_t h = xm_get_u32_be(src + 8);
    uint8_t ch = src[12];
    uint8_t cs = src[13];
    if (w == 0u || h == 0u || (ch != 3u && ch != 4u) || cs > 1u) return -3;
    size_t out_bytes = 0u;
    if (!xm_image_bytes(w, h, 4u, NULL, &out_bytes)) return -3;
    if (out_bytes > out_cap) return -4;

    static const uint8_t end_mark[8] = {0u, 0u, 0u, 0u, 0u, 0u, 0u, 1u};
    if (memcmp(src + src_len - 8u, end_mark, 8u) != 0) return -5;
    size_t limit = src_len - 8u;
    size_t p = 14u;

    uint8_t idx_lut[64][4];
    memset(idx_lut, 0, sizeof(idx_lut));
    uint8_t r = 0u, g = 0u, b = 0u, a = 255u;
    size_t px = 0u, total_px = (size_t)w * (size_t)h;
    int run = 0;

    while (px < total_px) {
        if (run > 0) {
            run--;
        } else {
            if (p >= limit) return -5;
            uint8_t tag = src[p++];
            if (tag == 0xFEu) {
                if (limit - p < 3u) return -5;
                r = src[p++]; g = src[p++]; b = src[p++];
            } else if (tag == 0xFFu) {
                if (limit - p < 4u) return -5;
                r = src[p++]; g = src[p++]; b = src[p++]; a = src[p++];
            } else {
                uint8_t op = tag & 0xC0u;
                if (op == 0x00u) {
                    uint8_t hi = tag & 0x3Fu;
                    r = idx_lut[hi][0]; g = idx_lut[hi][1]; b = idx_lut[hi][2]; a = idx_lut[hi][3];
                } else if (op == 0x40u) {
                    r = (uint8_t)(r + ((tag >> 4) & 3u) - 2u);
                    g = (uint8_t)(g + ((tag >> 2) & 3u) - 2u);
                    b = (uint8_t)(b + (tag & 3u) - 2u);
                } else if (op == 0x80u) {
                    if (p >= limit) return -5;
                    uint8_t b2 = src[p++];
                    int vg = (int)(tag & 0x3Fu) - 32;
                    r = (uint8_t)(r + vg - 8 + (int)((b2 >> 4) & 0x0Fu));
                    g = (uint8_t)(g + vg);
                    b = (uint8_t)(b + vg - 8 + (int)(b2 & 0x0Fu));
                } else {
                    run = (int)(tag & 0x3Fu);
                }
            }
            uint32_t hi = ((uint32_t)r * 3u + (uint32_t)g * 5u + (uint32_t)b * 7u + (uint32_t)a * 11u) & 63u;
            idx_lut[hi][0] = r; idx_lut[hi][1] = g; idx_lut[hi][2] = b; idx_lut[hi][3] = a;
        }
        size_t o = px * 4u;
        out_rgba[o + 0u] = r;
        out_rgba[o + 1u] = g;
        out_rgba[o + 2u] = b;
        out_rgba[o + 3u] = a;
        px++;
    }
    if (run != 0 || p != limit) return -5;
    if (w_out) *w_out = w;
    if (h_out) *h_out = h;
    return 0;
}

static uint8_t xm_paeth(uint8_t a, uint8_t b, uint8_t c) {
    int p = (int)a + (int)b - (int)c;
    int pa = p - (int)a; if (pa < 0) pa = -pa;
    int pb = p - (int)b; if (pb < 0) pb = -pb;
    int pc = p - (int)c; if (pc < 0) pc = -pc;
    if (pa <= pb && pa <= pc) return a;
    if (pb <= pc) return b;
    return c;
}

XENO_KERNEL_API int xeno_img_decode_png_stored(
    const uint8_t *src,
    size_t src_len,
    uint8_t *out_rgba,
    size_t out_cap,
    uint32_t *w_out,
    uint32_t *h_out
) {
    static const uint8_t png_sig[8] = {137u, 80u, 78u, 71u, 13u, 10u, 26u, 10u};
    if (!src || !out_rgba || src_len < 33u) return -1;
    if (memcmp(src, png_sig, 8u) != 0) return -1;

    uint32_t w = 0u, h = 0u, bpp = 0u;
    int saw_ihdr = 0, saw_iend = 0;
    size_t out_bytes = 0u;
    uint8_t *idat = NULL;
    size_t idat_len = 0u, idat_cap = 0u;
    size_t pos = 8u;
    int rc = 0;

    while (pos < src_len) {
        if (src_len - pos < 12u) { rc = -2; goto done; }
        uint32_t clen = xm_get_u32_be(src + pos);
        const uint8_t *ctype = src + pos + 4u;
        const uint8_t *cdata = src + pos + 8u;
        if ((size_t)clen > src_len - pos - 12u) { rc = -2; goto done; }
        uint32_t stored_crc = xm_get_u32_be(cdata + clen);
        uint32_t calc_crc = xm_crc32(ctype, 4u + (size_t)clen);
        if (calc_crc != stored_crc) { rc = -2; goto done; }
        pos += 12u + (size_t)clen;

        if (!saw_ihdr) {
            if (memcmp(ctype, "IHDR", 4u) != 0 || clen != 13u) { rc = -3; goto done; }
            w = xm_get_u32_be(cdata + 0u);
            h = xm_get_u32_be(cdata + 4u);
            uint8_t bd = cdata[8];
            uint8_t ct = cdata[9];
            if (w == 0u || h == 0u || bd != 8u || (ct != 2u && ct != 6u) ||
                cdata[10] != 0u || cdata[11] != 0u || cdata[12] != 0u) {
                rc = -3;
                goto done;
            }
            bpp = (ct == 6u) ? 4u : 3u;
            if (!xm_image_bytes(w, h, 4u, NULL, &out_bytes)) { rc = -3; goto done; }
            if (out_bytes > out_cap) { rc = -4; goto done; }
            saw_ihdr = 1;
        } else if (memcmp(ctype, "IDAT", 4u) == 0) {
            if (clen > XM_MAX_IMAGE_BYTES || idat_len > XM_MAX_IMAGE_BYTES - (size_t)clen) {
                rc = -3;
                goto done;
            }
            if (idat_len + (size_t)clen > idat_cap) {
                size_t ncap = idat_cap ? idat_cap : 1024u;
                while (ncap < idat_len + (size_t)clen) {
                    if (ncap > XM_MAX_IMAGE_BYTES / 2u) { ncap = idat_len + (size_t)clen; break; }
                    ncap *= 2u;
                }
                uint8_t *np = (uint8_t *)realloc(idat, ncap);
                if (!np) { rc = -4; goto done; }
                idat = np;
                idat_cap = ncap;
            }
            if (clen > 0u) memcpy(idat + idat_len, cdata, clen);
            idat_len += (size_t)clen;
        } else if (memcmp(ctype, "IEND", 4u) == 0) {
            if (clen != 0u) { rc = -2; goto done; }
            saw_iend = 1;
            break;
        }
    }
    if (!saw_ihdr || !saw_iend || !idat || idat_len < 11u) { rc = -7; goto done; }

    /* Zlib header check (DEFLATE CM=8, FCHECK % 31 == 0, no preset dict) */
    uint8_t cmf = idat[0], flg = idat[1];
    if ((cmf & 0x0Fu) != 8u || ((((uint32_t)cmf << 8) | flg) % 31u) != 0u || (flg & 0x20u) != 0u) {
        rc = -5;
        goto done;
    }

    size_t row_bytes = (size_t)w * (size_t)bpp;
    size_t raw_need = (size_t)h * (1u + row_bytes);
    uint8_t *raw = (uint8_t *)malloc(raw_need);
    if (!raw) { rc = -4; goto done; }

    size_t zp = 2u, zend = idat_len - 4u, ro = 0u;
    int bfinal = 0;
    while (!bfinal) {
        if (zp >= zend) { free(raw); rc = -5; goto done; }
        uint8_t hdr = idat[zp++];
        bfinal = (hdr & 1u) != 0u;
        if ((hdr & 0x06u) != 0u) { free(raw); rc = -5; goto done; } /* stored BTYPE=00 only */
        if (zend - zp < 4u) { free(raw); rc = -5; goto done; }
        uint16_t blen = xm_get_u16_le(idat + zp);
        uint16_t bnlen = xm_get_u16_le(idat + zp + 2u);
        zp += 4u;
        if ((uint16_t)(blen ^ 0xFFFFu) != bnlen || (size_t)blen > zend - zp || (size_t)blen > raw_need - ro) {
            free(raw);
            rc = -5;
            goto done;
        }
        if (blen > 0u) memcpy(raw + ro, idat + zp, blen);
        zp += (size_t)blen;
        ro += (size_t)blen;
    }
    if (zp != zend || ro != raw_need) { free(raw); rc = -5; goto done; }
    uint32_t stored_adler = xm_get_u32_be(idat + zend);
    if (xm_adler32(raw, raw_need) != stored_adler) { free(raw); rc = -6; goto done; }

    /* Unfilter all 5 PNG scanline filters in-place into raw row area */
    for (uint32_t y = 0u; y < h; y++) {
        uint8_t *row = raw + (size_t)y * (1u + row_bytes);
        uint8_t ftype = row[0];
        uint8_t *cur = row + 1u;
        const uint8_t *prev = (y > 0u) ? (raw + (size_t)(y - 1u) * (1u + row_bytes) + 1u) : NULL;
        if (ftype == 0u) {
            /* None */
        } else if (ftype == 1u) {
            for (size_t x = bpp; x < row_bytes; x++) cur[x] = (uint8_t)(cur[x] + cur[x - bpp]);
        } else if (ftype == 2u) {
            if (prev) {
                for (size_t x = 0u; x < row_bytes; x++) cur[x] = (uint8_t)(cur[x] + prev[x]);
            }
        } else if (ftype == 3u) {
            for (size_t x = 0u; x < row_bytes; x++) {
                uint32_t a = (x >= bpp) ? cur[x - bpp] : 0u;
                uint32_t b = prev ? prev[x] : 0u;
                cur[x] = (uint8_t)(cur[x] + ((a + b) >> 1));
            }
        } else if (ftype == 4u) {
            for (size_t x = 0u; x < row_bytes; x++) {
                uint8_t a = (x >= bpp) ? cur[x - bpp] : 0u;
                uint8_t b = prev ? prev[x] : 0u;
                uint8_t c = (prev && x >= bpp) ? prev[x - bpp] : 0u;
                cur[x] = (uint8_t)(cur[x] + xm_paeth(a, b, c));
            }
        } else {
            free(raw);
            rc = -7;
            goto done;
        }
        uint8_t *dst = out_rgba + (size_t)y * (size_t)w * 4u;
        if (bpp == 4u) {
            memcpy(dst, cur, row_bytes);
        } else {
            for (uint32_t x = 0u; x < w; x++) {
                dst[x * 4u + 0u] = cur[x * 3u + 0u];
                dst[x * 4u + 1u] = cur[x * 3u + 1u];
                dst[x * 4u + 2u] = cur[x * 3u + 2u];
                dst[x * 4u + 3u] = 255u;
            }
        }
    }
    free(raw);
    if (w_out) *w_out = w;
    if (h_out) *h_out = h;

done:
    free(idat);
    return rc;
}

/* =========================================================================
 * v12.0 #345 — Zero-libm windowed-sinc polyphase PCM16 resampler (32x16 Q15)
 * ========================================================================= */
#define XM_RS_PHASES 32u
#define XM_RS_TAPS   16u

XENO_KERNEL_API size_t xeno_audio_resample_polyphase(
    const int16_t *in_pcm,
    size_t in_n,
    uint32_t in_rate,
    uint32_t out_rate,
    int16_t *out_pcm,
    size_t out_cap
) {
    if (!in_pcm || !out_pcm || in_n == 0u || out_cap == 0u ||
        in_rate == 0u || out_rate == 0u || in_rate > 384000u || out_rate > 384000u) {
        return 0u;
    }
    uint64_t out_n64 = ((uint64_t)in_n * (uint64_t)out_rate) / (uint64_t)in_rate;
    if (out_n64 == 0u || out_n64 > (uint64_t)out_cap) return 0u;
    size_t out_n = (size_t)out_n64;
    if (in_rate == out_rate) {
        memcpy(out_pcm, in_pcm, out_n * sizeof(int16_t));
        return out_n;
    }

    int32_t coeffs[XM_RS_PHASES][XM_RS_TAPS];
    double cutoff = (out_rate < in_rate) ? ((double)out_rate / (double)in_rate) : 1.0;
    const int half = (int)(XM_RS_TAPS / 2u) - 1; /* 7 */

    for (uint32_t p = 0u; p < XM_RS_PHASES; p++) {
        double frac = (double)p / (double)XM_RS_PHASES;
        double wtmp[XM_RS_TAPS];
        double wsum = 0.0;
        for (uint32_t t = 0u; t < XM_RS_TAPS; t++) {
            double d = ((double)t - (double)half) - frac;
            double sinc = (xm_fabs_d(d) < 1e-9) ? cutoff : (xm_sin_pi_d(cutoff * d) / (3.14159265358979323846 * d));
            double wn = ((double)t + 0.5 - frac) / (double)XM_RS_TAPS;
            double win = 0.5 * (1.0 - xm_cos_pi_d(2.0 * wn));
            if (win < 0.0) win = 0.0;
            wtmp[t] = sinc * win;
            wsum += wtmp[t];
        }
        int32_t qsum = 0;
        for (uint32_t t = 0u; t < XM_RS_TAPS; t++) {
            double v = (wsum > 1e-12) ? (wtmp[t] / wsum * 32768.0) : 0.0;
            int32_t q = (int32_t)(v >= 0.0 ? (v + 0.5) : (v - 0.5));
            coeffs[p][t] = q;
            qsum += q;
        }
        coeffs[p][half] += (32768 - qsum);
    }

    for (size_t o = 0u; o < out_n; o++) {
        uint64_t pos_q = ((uint64_t)o * (uint64_t)in_rate * (uint64_t)XM_RS_PHASES) / (uint64_t)out_rate;
        int64_t base = (int64_t)(pos_q >> 5);
        uint32_t phase = (uint32_t)(pos_q & (XM_RS_PHASES - 1u));
        int64_t acc = 0;
        for (uint32_t t = 0u; t < XM_RS_TAPS; t++) {
            int64_t idx = base + (int64_t)t - (int64_t)half;
            if (idx < 0) idx = 0;
            else if (idx >= (int64_t)in_n) idx = (int64_t)in_n - 1;
            acc += (int64_t)in_pcm[idx] * (int64_t)coeffs[phase][t];
        }
        int64_t s = (acc + 16384) >> 15;
        if (s < -32768) s = -32768;
        else if (s > 32767) s = 32767;
        out_pcm[o] = (int16_t)s;
    }
    return out_n;
}

/* =========================================================================
 * v12.0 #346 — Zero-libm radix-2 iterative Cooley-Tukey FFT + Hann window
 * ========================================================================= */
XENO_KERNEL_API int xeno_audio_fft_magnitude(
    const int16_t *in_pcm,
    size_t n_fft,
    float *out_db
) {
    if (!in_pcm || !out_db || n_fft < 2u || n_fft > 1024u || (n_fft & (n_fft - 1u)) != 0u) {
        return -1;
    }
    double re[1024];
    double im[1024];
    for (size_t i = 0u; i < n_fft; i++) {
        double w = 0.5 * (1.0 - xm_cos_pi_d(2.0 * (double)i / (double)n_fft));
        re[i] = ((double)in_pcm[i] / 32768.0) * w;
        im[i] = 0.0;
    }
    /* Bit-reversal permutation */
    size_t j = 0u;
    for (size_t i = 1u; i < n_fft; i++) {
        size_t bit = n_fft >> 1;
        while (j & bit) { j ^= bit; bit >>= 1; }
        j ^= bit;
        if (i < j) {
            double tr = re[i]; re[i] = re[j]; re[j] = tr;
            double ti = im[i]; im[i] = im[j]; im[j] = ti;
        }
    }
    /* Iterative Cooley-Tukey butterflies */
    for (size_t len = 2u; len <= n_fft; len <<= 1) {
        size_t half = len >> 1;
        double ang = -2.0 / (double)len; /* in units of pi */
        double wr_step = xm_cos_pi_d(ang);
        double wi_step = xm_sin_pi_d(ang);
        for (size_t i = 0u; i < n_fft; i += len) {
            double wr = 1.0, wi = 0.0;
            for (size_t k = 0u; k < half; k++) {
                size_t u = i + k, v = i + k + half;
                double tr = wr * re[v] - wi * im[v];
                double ti = wr * im[v] + wi * re[v];
                re[v] = re[u] - tr;
                im[v] = im[u] - ti;
                re[u] += tr;
                im[u] += ti;
                double nwr = wr * wr_step - wi * wi_step;
                wi = wr * wi_step + wi * wr_step;
                wr = nwr;
            }
        }
    }
    size_t bins = n_fft >> 1;
    double norm = (double)n_fft * 0.25;
    for (size_t k = 0u; k < bins; k++) {
        double mag = xm_sqrt_d(re[k] * re[k] + im[k] * im[k]) / norm;
        if (mag < 1e-6) mag = 1e-6;
        out_db[k] = (float)(20.0 * xm_log10_d(mag));
    }
    return 0;
}

/* =========================================================================
 * v12.0 #357 — 80 Hz biquad HPF + 32-tap NLMS adaptive echo canceller
 * ========================================================================= */
#define XM_AEC_TAPS 32u

XENO_KERNEL_API int xeno_audio_hpf_aec(
    const int16_t *mic_pcm,
    const int16_t *ref_pcm,
    size_t n,
    int16_t *out_pcm,
    uint32_t sample_rate
) {
    if (!mic_pcm || !out_pcm || n == 0u || sample_rate < 8000u || sample_rate > 192000u) {
        return -1;
    }
    /* RBJ 80 Hz 2nd-order Butterworth high-pass filter (Q = 1/sqrt(2)) */
    double f0 = 80.0 / (double)sample_rate; /* normalized freq */
    double c = xm_cos_pi_d(2.0 * f0);
    double s = xm_sin_pi_d(2.0 * f0);
    double alpha = s / (2.0 * 0.7071067811865475244);
    double a0 = 1.0 + alpha;
    double b0 = ((1.0 + c) * 0.5) / a0;
    double b1 = -(1.0 + c) / a0;
    double b2 = b0;
    double a1 = (-2.0 * c) / a0;
    double a2 = (1.0 - alpha) / a0;
    double z1 = 0.0, z2 = 0.0;

    double w[XM_AEC_TAPS];
    double x[XM_AEC_TAPS];
    memset(w, 0, sizeof(w));
    memset(x, 0, sizeof(x));
    const double mu = 0.35;
    const double eps = 1e-3;

    for (size_t i = 0u; i < n; i++) {
        double in_s = (double)mic_pcm[i] / 32768.0;
        /* Direct Form II transposed biquad HPF */
        double y = b0 * in_s + z1;
        z1 = b1 * in_s - a1 * y + z2;
        z2 = b2 * in_s - a2 * y;

        double err = y;
        if (ref_pcm) {
            for (size_t k = XM_AEC_TAPS - 1u; k > 0u; k--) x[k] = x[k - 1u];
            x[0] = (double)ref_pcm[i] / 32768.0;
            double est = 0.0, energy = eps;
            for (size_t k = 0u; k < XM_AEC_TAPS; k++) {
                est += w[k] * x[k];
                energy += x[k] * x[k];
            }
            err = y - est;
            double step = (mu * err) / energy;
            for (size_t k = 0u; k < XM_AEC_TAPS; k++) {
                w[k] += step * x[k];
                if (w[k] > 4.0) w[k] = 4.0;
                else if (w[k] < -4.0) w[k] = -4.0;
            }
        }
        double scaled = err * 32768.0;
        if (scaled > 32767.0) scaled = 32767.0;
        else if (scaled < -32768.0) scaled = -32768.0;
        out_pcm[i] = (int16_t)(scaled >= 0.0 ? (scaled + 0.5) : (scaled - 0.5));
    }
    return 0;
}

/* =========================================================================
 * v12.0 #358 — Bounded work-stealing tile job deque + XMT1 batch decoder
 * ========================================================================= */
static int xm_deque_push(xeno_tile_deque_t *dq, xeno_tile_job_t job) {
    if (dq->count >= XENO_TILE_DEQUE_CAP) return 0;
    dq->items[dq->tail] = job;
    dq->tail = (dq->tail + 1u) & (XENO_TILE_DEQUE_CAP - 1u);
    dq->count++;
    return 1;
}

static int xm_deque_pop_bottom(xeno_tile_deque_t *dq, xeno_tile_job_t *out) {
    if (dq->count == 0u) return 0;
    dq->tail = (dq->tail - 1u) & (XENO_TILE_DEQUE_CAP - 1u);
    *out = dq->items[dq->tail];
    dq->count--;
    return 1;
}

static int xm_deque_steal_top(xeno_tile_deque_t *dq, xeno_tile_job_t *out) {
    if (dq->count == 0u) return 0;
    *out = dq->items[dq->head];
    dq->head = (dq->head + 1u) & (XENO_TILE_DEQUE_CAP - 1u);
    dq->count--;
    return 1;
}

XENO_KERNEL_API int xeno_media_decode_tiles_deque(
    const uint8_t *xmt_src,
    size_t xmt_len,
    xeno_tile_job_t *jobs,
    size_t n_jobs,
    uint8_t *out_pixels,
    uint32_t out_w,
    uint32_t out_h,
    uint32_t bpp
) {
    size_t out_stride = 0u, out_total = 0u;
    if (!xmt_src || !jobs || !out_pixels || xmt_len < XM_TILE_HDR_SZ || n_jobs == 0u ||
        !xm_image_bytes(out_w, out_h, bpp, &out_stride, &out_total)) {
        return -1;
    }
    if (memcmp(xmt_src, "XMT1", 4u) != 0) return -1;

    size_t tile_cap = (size_t)XM_TILE_SIZE * (size_t)XM_TILE_SIZE * (size_t)bpp;
    uint8_t *scratch = (uint8_t *)malloc(tile_cap);
    if (!scratch) return -1;

    xeno_tile_deque_t dq;
    int ok_count = 0;
    size_t base = 0u;

    while (base < n_jobs) {
        size_t chunk = n_jobs - base;
        if (chunk > XENO_TILE_DEQUE_CAP) chunk = XENO_TILE_DEQUE_CAP;
        dq.head = 0u;
        dq.tail = 0u;
        dq.count = 0u;
        for (size_t i = 0u; i < chunk; i++) {
            xeno_tile_job_t j = jobs[base + i];
            j.out_w = (uint32_t)(base + i); /* stash index in out_w during queue */
            (void)xm_deque_push(&dq, j);
        }
        uint32_t turn = 0u;
        xeno_tile_job_t cur;
        while ((turn & 1u) ? xm_deque_steal_top(&dq, &cur) : xm_deque_pop_bottom(&dq, &cur)) {
            turn++;
            size_t jidx = (size_t)cur.out_w;
            uint32_t tw = 0u, th = 0u, tb = 0u;
            int rc = xeno_media_unpack_tile(xmt_src, xmt_len, cur.tile_x, cur.tile_y,
                                            scratch, tile_cap, &tw, &th, &tb);
            jobs[jidx].out_w = tw;
            jobs[jidx].out_h = th;
            jobs[jidx].bpp = tb;
            if (rc == 0 && tb == bpp) {
                uint64_t dst_x0 = (uint64_t)cur.tile_x * (uint64_t)XM_TILE_SIZE;
                uint64_t dst_y0 = (uint64_t)cur.tile_y * (uint64_t)XM_TILE_SIZE;
                if (dst_x0 < (uint64_t)out_w && dst_y0 < (uint64_t)out_h) {
                    uint32_t cw = (tw < out_w - (uint32_t)dst_x0) ? tw : (out_w - (uint32_t)dst_x0);
                    uint32_t ch = (th < out_h - (uint32_t)dst_y0) ? th : (out_h - (uint32_t)dst_y0);
                    size_t copy_bytes = (size_t)cw * (size_t)bpp;
                    size_t src_stride = (size_t)tw * (size_t)bpp;
                    for (uint32_t ry = 0u; ry < ch; ry++) {
                        memcpy(
                            out_pixels + ((size_t)dst_y0 + (size_t)ry) * out_stride + (size_t)dst_x0 * (size_t)bpp,
                            scratch + (size_t)ry * src_stride,
                            copy_bytes
                        );
                    }
                    jobs[jidx].status = 0;
                    ok_count++;
                } else {
                    jobs[jidx].status = -4;
                }
            } else {
                jobs[jidx].status = (rc != 0) ? rc : -3;
            }
        }
        base += chunk;
    }
    free(scratch);
    return ok_count;
}
