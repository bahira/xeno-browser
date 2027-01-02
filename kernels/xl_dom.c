/* =========================================================================
 * XL-Engine P0 — Minimal HTML -> DOM tree builder (C99, 0 external deps)
 *
 * Subset, documented on purpose (docs/XL_ENGINE_PLAN.md):
 *   - elements, attributes (quoted/unquoted), comments/doctype/PI skipped
 *   - void elements, simple auto-close (p, li, td/th/tr, option)
 *   - raw-text elements (script/style/textarea/title): content kept verbatim
 *   - entity decoding: full HTML4 named set (252, generated) + numeric (UTF-8)
 *   - duplicate attributes keep the first occurrence
 *   - unclosed tags are closed at EOF; stray end tags are ignored
 *   - table foster parenting (content not allowed in table/tr is moved before <table>)
 *   - bounded: XD_MAX_DEPTH nesting, XD_MAX_NODES nodes, overflow => error 0
 *
 * API: xl_dom_dump() serializes a canonical indented tree (deterministic),
 *      xl_dom_node_count() returns the node count. Both parse internally so
 *      nothing is retained across the FFI boundary.
 * ========================================================================= */

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "xeno_kernels.h"
#include "html_entities.inc"

#define XD_MAX_DEPTH     256u
#define XD_MAX_NODES     500000u
#define XD_MAX_INPUT     (8u * 1024u * 1024u)
#define XD_MAX_BUF_BYTES (32u * 1024u * 1024u)

typedef struct {
    uint8_t *p;
    size_t n;
    size_t cap;
    size_t *total_bytes;
} xd_buf;

typedef struct {
    size_t parent;
    size_t first_child;
    size_t last_child;
    size_t prev_sibling;
    size_t next_sibling;
    size_t tag_off;
    size_t tag_len;
    size_t attr_off;
    size_t attr_len;
    size_t text_off;
    size_t text_len;
} xd_node;

#define XD_NONE ((size_t)-1)

typedef struct {
    const uint8_t *src;
    size_t n;
    size_t pos;
    xd_node *nodes;
    size_t n_nodes;
    size_t cap_nodes;
    size_t stack[XD_MAX_DEPTH];
    size_t depth;
    size_t total_buf_bytes;
    xd_buf tags;
    xd_buf attrs;
    xd_buf text;
} xd_parser;

static int xd_reserve(xd_buf *b, size_t extra) {
    if (extra > SIZE_MAX - b->n) return 0;
    if (b->total_bytes) {
        if (extra > XD_MAX_BUF_BYTES || *b->total_bytes > XD_MAX_BUF_BYTES - extra) return 0;
    }
    size_t need = b->n + extra;
    if (need <= b->cap) return 1;
    size_t cap = b->cap ? b->cap : 256u;
    while (cap < need) {
        if (cap > SIZE_MAX / 2u) { cap = need; break; }
        cap *= 2u;
    }
    uint8_t *np = (uint8_t *)realloc(b->p, cap);
    if (!np) return 0;
    b->p = np;
    b->cap = cap;
    return 1;
}

static int xd_put(xd_buf *b, const void *src, size_t n) {
    if (n == 0u) return 1;
    if (!xd_reserve(b, n)) return 0;
    memcpy(b->p + b->n, src, n);
    b->n += n;
    if (b->total_bytes) *b->total_bytes += n;
    return 1;
}

static int xd_putc(xd_buf *b, uint8_t c) { return xd_put(b, &c, 1u); }

/* Serialized-form escaping for attribute values (stored canonical once).
   Whitespace controls are escaped so one node stays on one dump line. */
static int xd_put_escaped(xd_buf *b, const uint8_t *s, size_t n) {
    for (size_t i = 0u; i < n; i++) {
        uint8_t c = s[i];
        if (c == '&') { if (!xd_put(b, "&amp;", 5u)) return 0; }
        else if (c == '<') { if (!xd_put(b, "&lt;", 4u)) return 0; }
        else if (c == '>') { if (!xd_put(b, "&gt;", 4u)) return 0; }
        else if (c == '"') { if (!xd_put(b, "&quot;", 6u)) return 0; }
        else if (c == '\n') { if (!xd_put(b, "&#10;", 5u)) return 0; }
        else if (c == '\r') { if (!xd_put(b, "&#13;", 5u)) return 0; }
        else if (c == '\t') { if (!xd_put(b, "&#9;", 4u)) return 0; }
        else if (!xd_putc(b, c)) return 0;
    }
    return 1;
}

static int xd_is_space(uint8_t c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f'; }
static int xd_is_name(uint8_t c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '_';
}
static uint8_t xd_lower(uint8_t c) { return (c >= 'A' && c <= 'Z') ? (uint8_t)(c - 'A' + 'a') : c; }

static int xd_name_eq(const xd_parser *ps, size_t off, size_t len, const char *name) {
    size_t l = strlen(name);
    if (len != l) return 0;
    for (size_t i = 0u; i < l; i++) {
        if (ps->tags.p[off + i] != (uint8_t)name[i]) return 0;
    }
    return 1;
}

static int xd_top_is(const xd_parser *ps, const char *name) {
    if (ps->depth == 0u) return 0;
    const xd_node *n = &ps->nodes[ps->stack[ps->depth - 1u]];
    return xd_name_eq(ps, n->tag_off, n->tag_len, name);
}

static size_t xd_new_node(xd_parser *ps, size_t parent) {
    if (ps->n_nodes >= XD_MAX_NODES) return XD_NONE;
    if (ps->n_nodes == ps->cap_nodes) {
        size_t cap = ps->cap_nodes ? ps->cap_nodes * 2u : 64u;
        if (cap > XD_MAX_NODES) cap = XD_MAX_NODES;
        xd_node *np = (xd_node *)realloc(ps->nodes, cap * sizeof(xd_node));
        if (!np) return XD_NONE;
        ps->nodes = np;
        ps->cap_nodes = cap;
    }
    size_t idx = ps->n_nodes++;
    xd_node *node = &ps->nodes[idx];
    memset(node, 0, sizeof(*node));
    node->parent = parent;
    node->first_child = XD_NONE;
    node->last_child = XD_NONE;
    node->prev_sibling = XD_NONE;
    node->next_sibling = XD_NONE;
    if (parent != XD_NONE) {
        xd_node *p = &ps->nodes[parent];
        if (p->last_child != XD_NONE) {
            node->prev_sibling = p->last_child;
            ps->nodes[p->last_child].next_sibling = idx;
        } else {
            p->first_child = idx;
        }
        p->last_child = idx;
    }
    return idx;
}

/* Named character reference lookup against the generated HTML4 table. */
static const char *xd_entity_val(const uint8_t *name, size_t len) {
    for (size_t e = 0u; e < XD_N_ENTITIES; e++) {
        if (strlen(XD_ENTITIES[e].name) == len && memcmp(XD_ENTITIES[e].name, name, len) == 0) {
            return XD_ENTITIES[e].val;
        }
    }
    return NULL;
}

/* Decode one entity starting at src[i] == '&'. Returns consumed bytes (0 = not an entity). */
static size_t xd_entity(const uint8_t *src, size_t n, size_t i, xd_buf *out) {
    size_t start = i + 1u;
    if (start >= n) return 0u;

    if (src[start] == '#') {
        size_t semi = start + 1u;
        while (semi < n && semi - start < 12u && src[semi] != ';') semi++;
        if (semi >= n || src[semi] != ';') return 0u;
        uint32_t cp = 0u;
        size_t k = start + 1u;
        int hex = 0;
        if (k < semi && (src[k] == 'x' || src[k] == 'X')) { hex = 1; k++; }
        if (k >= semi) return 0u;
        for (; k < semi; k++) {
            uint8_t c = src[k];
            uint32_t d;
            if (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
            else if (hex && c >= 'a' && c <= 'f') d = (uint32_t)(c - 'a' + 10);
            else if (hex && c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A' + 10);
            else return 0u;
            cp = cp * (hex ? 16u : 10u) + d;
            if (cp > 0x10FFFFu) return 0u;
        }
        if (cp == 0u || cp > 0x10FFFFu || (cp >= 0xD800u && cp <= 0xDFFFu)) return 0u;
        uint8_t utf8[4];
        size_t u = 0u;
        if (cp < 0x80u) { utf8[u++] = (uint8_t)cp; }
        else if (cp < 0x800u) { utf8[u++] = (uint8_t)(0xC0u | (cp >> 6)); utf8[u++] = (uint8_t)(0x80u | (cp & 0x3Fu)); }
        else if (cp < 0x10000u) {
            utf8[u++] = (uint8_t)(0xE0u | (cp >> 12));
            utf8[u++] = (uint8_t)(0x80u | ((cp >> 6) & 0x3Fu));
            utf8[u++] = (uint8_t)(0x80u | (cp & 0x3Fu));
        } else {
            utf8[u++] = (uint8_t)(0xF0u | (cp >> 18));
            utf8[u++] = (uint8_t)(0x80u | ((cp >> 12) & 0x3Fu));
            utf8[u++] = (uint8_t)(0x80u | ((cp >> 6) & 0x3Fu));
            utf8[u++] = (uint8_t)(0x80u | (cp & 0x3Fu));
        }
        return xd_put(out, utf8, u) ? semi - i + 1u : 0u;
    }

    /* Named references: full HTML4 table, plus the semicolon-less legacy rule. */
    size_t run = start;
    while (run < n && run - start < 32u) {
        uint8_t c = src[run];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))) break;
        run++;
    }
    if (run == start) return 0u;
    if (run < n && src[run] == ';') {
        const char *val = xd_entity_val(src + start, run - start);
        if (!val) return 0u;
        return xd_put(out, val, strlen(val)) ? run - i + 1u : 0u;
    }
    /* shortcut: longest table prefix without ';', refused before alnum or '='
       (the spec restricts this to a historical list - see the P0 subset notes) */
    for (size_t len = run - start; len >= 2u; len--) {
        const char *val = xd_entity_val(src + start, len);
        if (!val) continue;
        uint8_t after = (start + len < n) ? src[start + len] : 0u;
        if (after != 0u && (((after >= 'a' && after <= 'z') || (after >= 'A' && after <= 'Z') ||
                             (after >= '0' && after <= '9')) || after == '=')) {
            return 0u;
        }
        return xd_put(out, val, strlen(val)) ? len + 1u : 0u;
    }
    return 0u;
}

/* Forward declarations: foster parenting helpers are defined before xd_parse. */
static int xd_table_container(const xd_parser *ps, size_t idx);
static size_t xd_insert_node(xd_parser *ps, size_t parent);

static int xd_text_run(xd_parser *ps, size_t begin, size_t end, int decode) {
    if (begin >= end) return 1;
    size_t off = ps->text.n;
    for (size_t i = begin; i < end;) {
        if (decode && ps->src[i] == '&') {
            size_t used = xd_entity(ps->src, end, i, &ps->text);
            if (used > 0u) { i += used; continue; }
        }
        if (!xd_putc(&ps->text, ps->src[i])) return 0;
        i++;
    }
    size_t len = ps->text.n - off;
    if (len == 0u) return 1;
    size_t parent = ps->depth ? ps->stack[ps->depth - 1u] : 0u;
    int foster = 0;
    if (parent != 0u && xd_table_container(ps, parent)) {
        for (size_t k = off; k < ps->text.n; k++) {
            if (!xd_is_space(ps->text.p[k])) { foster = 1; break; }
        }
    }
    if (!foster) {
        /* coalesce with the previous text sibling (HTML text nodes are contiguous) */
        size_t last = ps->nodes[parent].last_child;
        if (last != XD_NONE && ps->nodes[last].tag_len == 0u &&
            ps->nodes[last].text_off + ps->nodes[last].text_len == off) {
            ps->nodes[last].text_len += len;
            return 1;
        }
    }
    size_t idx = foster ? xd_insert_node(ps, parent) : xd_new_node(ps, parent);
    if (idx == XD_NONE) return 0;
    ps->nodes[idx].text_off = off;
    ps->nodes[idx].text_len = len;
    return 1;
}

static int xd_void(const xd_parser *ps, size_t off, size_t len) {
    static const char *voids[] = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                                 "link", "meta", "param", "source", "track", "wbr"};
    for (size_t i = 0u; i < sizeof(voids) / sizeof(voids[0]); i++) {
        if (xd_name_eq(ps, off, len, voids[i])) return 1;
    }
    return 0;
}

static int xd_blockish(const xd_parser *ps, size_t off, size_t len) {
    static const char *blocks[] = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol",
                                   "li", "table", "section", "article", "header", "footer",
                                   "blockquote", "pre", "form", "hr"};
    for (size_t i = 0u; i < sizeof(blocks) / sizeof(blocks[0]); i++) {
        if (xd_name_eq(ps, off, len, blocks[i])) return 1;
    }
    return 0;
}

static int xd_raw_text(const xd_parser *ps, size_t off, size_t len) {
    return xd_name_eq(ps, off, len, "script") || xd_name_eq(ps, off, len, "style") ||
           xd_name_eq(ps, off, len, "textarea") || xd_name_eq(ps, off, len, "title");
}

static void xd_pop(xd_parser *ps) {
    if (ps->depth) ps->depth--;
}

static void xd_autoclose(xd_parser *ps, size_t off, size_t len) {
    if (ps->depth == 0u) return;
    if (xd_blockish(ps, off, len)) {
        while (xd_top_is(ps, "p")) xd_pop(ps);
    }
    if (xd_name_eq(ps, off, len, "li")) {
        while (xd_top_is(ps, "li")) xd_pop(ps);
    } else if (xd_name_eq(ps, off, len, "option")) {
        while (xd_top_is(ps, "option")) xd_pop(ps);
    } else if (xd_name_eq(ps, off, len, "tr")) {
        while (xd_top_is(ps, "td") || xd_top_is(ps, "th") || xd_top_is(ps, "tr")) xd_pop(ps);
    } else if (xd_name_eq(ps, off, len, "td") || xd_name_eq(ps, off, len, "th")) {
        while (xd_top_is(ps, "td") || xd_top_is(ps, "th")) xd_pop(ps);
    }
}

static int xd_end_tag(xd_parser *ps, const uint8_t *raw_name, size_t len) {
    for (size_t d = ps->depth; d > 0u; d--) {
        const xd_node *n = &ps->nodes[ps->stack[d - 1u]];
        if (xd_name_eq(ps, n->tag_off, n->tag_len, "html") != 0 || n->tag_len != len) {
            continue;
        }
        size_t k = 0u;
        while (k < len && ps->tags.p[n->tag_off + k] == xd_lower(raw_name[k])) k++;
        if (k == len) {
            ps->depth = d - 1u;
            return 1;
        }
    }
    return 0;
}

/* Find </name (case-insensitive) starting at pos; returns index of '<' or XD_NONE. */
static size_t xd_find_close(const xd_parser *ps, size_t pos, const uint8_t *name, size_t len) {
    for (size_t i = pos; i + 2u + len <= ps->n; i++) {
        if (ps->src[i] != '<' || ps->src[i + 1u] != '/') continue;
        size_t k = 0u;
        while (k < len && xd_lower(ps->src[i + 2u + k]) == name[k]) k++;
        if (k != len) continue;
        size_t after = i + 2u + len;
        if (after >= ps->n) return i;
        uint8_t c = ps->src[after];
        if (xd_is_space(c) || c == '>' || c == '/') return i;
    }
    return XD_NONE;
}

/* Duplicate attribute names are dropped (first occurrence wins, like browsers).
   Rendered attrs are `name="value"` with the value escaped, so the scan is exact. */
static int xd_attr_seen(const xd_buf *attrs, size_t off, const uint8_t *name, size_t len) {
    size_t p = off;
    while (p < attrs->n) {
        size_t nm = p;
        while (p < attrs->n && attrs->p[p] != '=') p++;
        if (p - nm == len) {
            size_t k = 0u;
            while (k < len && xd_lower(name[k]) == attrs->p[nm + k]) k++;
            if (k == len) return 1;
        }
        while (p < attrs->n && attrs->p[p] != '"') p++;
        if (p < attrs->n) p++;
        while (p < attrs->n && attrs->p[p] != '"') p++;
        if (p < attrs->n) p++;
        if (p < attrs->n && attrs->p[p] == ' ') p++;
    }
    return 0;
}

/* --- Table foster parenting (simplified HTML "in table" rules) -----------
   Content that is not allowed directly inside table/thead/tbody/tfoot/tr is
   inserted *before* the nearest <table>, like browsers do. Cells (td/th) are
   ordinary containers. Whitespace-only text stays inside the table. */

static int xd_table_container(const xd_parser *ps, size_t idx) {
    const xd_node *n = &ps->nodes[idx];
    return xd_name_eq(ps, n->tag_off, n->tag_len, "table") ||
           xd_name_eq(ps, n->tag_off, n->tag_len, "thead") ||
           xd_name_eq(ps, n->tag_off, n->tag_len, "tbody") ||
           xd_name_eq(ps, n->tag_off, n->tag_len, "tfoot") ||
           xd_name_eq(ps, n->tag_off, n->tag_len, "tr");
}

static int xd_allowed_in_table(const xd_parser *ps, size_t parent, size_t tag_off, size_t tag_len) {
    if (xd_name_eq(ps, tag_off, tag_len, "script") || xd_name_eq(ps, tag_off, tag_len, "style")) {
        return 1;
    }
    const xd_node *p = &ps->nodes[parent];
    if (xd_name_eq(ps, p->tag_off, p->tag_len, "table")) {
        static const char *allowed[] = {"caption", "colgroup", "col", "thead", "tbody", "tfoot", "tr", "td", "th"};
        for (size_t i = 0u; i < sizeof(allowed) / sizeof(allowed[0]); i++) {
            if (xd_name_eq(ps, tag_off, tag_len, allowed[i])) return 1;
        }
        return 0;
    }
    if (xd_name_eq(ps, p->tag_off, p->tag_len, "tr")) {
        return xd_name_eq(ps, tag_off, tag_len, "td") || xd_name_eq(ps, tag_off, tag_len, "th");
    }
    return xd_name_eq(ps, tag_off, tag_len, "tr");  /* thead/tbody/tfoot */
}

/* Nearest table on the stack, or XD_NONE. */
static size_t xd_nearest_table(const xd_parser *ps) {
    for (size_t d = ps->depth; d > 0u; d--) {
        const xd_node *n = &ps->nodes[ps->stack[d - 1u]];
        if (xd_name_eq(ps, n->tag_off, n->tag_len, "table")) return ps->stack[d - 1u];
    }
    return XD_NONE;
}

/* Link an already-created node as the previous sibling of table_idx in O(1). */
static void xd_foster_insert(xd_parser *ps, size_t table_idx, size_t idx) {
    size_t parent = ps->nodes[table_idx].parent;
    if (parent == XD_NONE) return;
    size_t prev = ps->nodes[table_idx].prev_sibling;
    xd_node *n = &ps->nodes[idx];
    n->parent = parent;
    n->prev_sibling = prev;
    n->next_sibling = table_idx;
    ps->nodes[table_idx].prev_sibling = idx;
    if (prev == XD_NONE) {
        ps->nodes[parent].first_child = idx;
    } else {
        ps->nodes[prev].next_sibling = idx;
    }
}

/* Create node `idx`-style: normally appended to parent, or fostered before the table. */
static size_t xd_insert_node(xd_parser *ps, size_t parent) {
    if (parent != XD_NONE && xd_table_container(ps, parent)) {
        size_t table = xd_nearest_table(ps);
        if (table != XD_NONE) {
            size_t idx = xd_new_node(ps, XD_NONE);
            if (idx == XD_NONE) return XD_NONE;
            xd_foster_insert(ps, table, idx);
            return idx;
        }
    }
    return xd_new_node(ps, parent);
}

static int xd_parse(xd_parser *ps) {
    /* synthetic root */
    if (xd_new_node(ps, XD_NONE) == XD_NONE) return 0;
    while (ps->pos < ps->n) {
        size_t lt = ps->pos;
        if (ps->src[lt] != '<') {
            size_t i = lt;
            while (i < ps->n && ps->src[i] != '<') i++;
            if (!xd_text_run(ps, lt, i, 1)) return 0;
            ps->pos = i;
            continue;
        }
        if (lt + 1u >= ps->n) {  /* lone '<' at EOF */
            if (!xd_text_run(ps, lt, ps->n, 1)) return 0;
            ps->pos = ps->n;
            continue;
        }
        uint8_t c1 = ps->src[lt + 1u];
        if (c1 == '!') {
            if (lt + 3u < ps->n && ps->src[lt + 2u] == '-' && ps->src[lt + 3u] == '-') {
                size_t i = lt + 4u;
                while (i + 2u < ps->n && !(ps->src[i] == '-' && ps->src[i + 1u] == '-' && ps->src[i + 2u] == '>')) i++;
                ps->pos = (i + 2u < ps->n) ? i + 3u : ps->n;
            } else {
                size_t i = lt + 2u;
                while (i < ps->n && ps->src[i] != '>') i++;
                ps->pos = (i < ps->n) ? i + 1u : ps->n;
            }
            continue;
        }
        if (c1 == '?') {
            size_t i = lt + 2u;
            while (i < ps->n && ps->src[i] != '>') i++;
            ps->pos = (i < ps->n) ? i + 1u : ps->n;
            continue;
        }
        if (c1 == '/') {
            size_t i = lt + 2u;
            size_t name_off = i;
            while (i < ps->n && xd_is_name(ps->src[i])) i++;
            size_t name_len = i - name_off;
            while (i < ps->n && ps->src[i] != '>') i++;
            if (i >= ps->n) { ps->pos = ps->n; continue; }
            ps->pos = i + 1u;
            if (name_len > 0u) {
                (void)xd_end_tag(ps, ps->src + name_off, name_len);
            }
            continue;
        }
        if (!xd_is_name(c1)) {  /* "< " is text */
            if (!xd_text_run(ps, lt, lt + 1u, 1)) return 0;
            ps->pos = lt + 1u;
            continue;
        }
        /* start tag */
        size_t i = lt + 1u;
        size_t tag_off = ps->tags.n;
        while (i < ps->n && xd_is_name(ps->src[i])) {
            if (!xd_putc(&ps->tags, xd_lower(ps->src[i]))) return 0;
            i++;
        }
        size_t tag_len = ps->tags.n - tag_off;
        size_t attr_off = ps->attrs.n;
        int self_closing = 0;
        for (;;) {
            while (i < ps->n && xd_is_space(ps->src[i])) i++;
            if (i >= ps->n) { tag_len = 0u; break; }
            if (ps->src[i] == '>') { i++; break; }
            if (ps->src[i] == '/' && i + 1u < ps->n && ps->src[i + 1u] == '>') { self_closing = 1; i += 2u; break; }
            /* attribute name */
            size_t an_off = i;
            while (i < ps->n && !xd_is_space(ps->src[i]) && ps->src[i] != '=' && ps->src[i] != '>' &&
                   !(ps->src[i] == '/' && i + 1u < ps->n && ps->src[i + 1u] == '>')) i++;
            size_t an_len = i - an_off;
            if (an_len == 0u) { i++; continue; }  /* stray char */
            while (i < ps->n && xd_is_space(ps->src[i])) i++;
            size_t v_begin = 0u, v_end = 0u;
            int has_value = 0;
            if (i < ps->n && ps->src[i] == '=') {
                i++;
                while (i < ps->n && xd_is_space(ps->src[i])) i++;
                has_value = 1;
                if (i < ps->n && (ps->src[i] == '"' || ps->src[i] == '\'')) {
                    uint8_t q = ps->src[i++];
                    v_begin = i;
                    while (i < ps->n && ps->src[i] != q) i++;
                    v_end = i;
                    if (i < ps->n) i++;
                } else {
                    v_begin = i;
                    while (i < ps->n && !xd_is_space(ps->src[i]) && ps->src[i] != '>') i++;
                    v_end = i;
                }
            }
            if (xd_attr_seen(&ps->attrs, attr_off, ps->src + an_off, an_len)) continue;
            if (ps->attrs.n > attr_off) { if (!xd_putc(&ps->attrs, ' ')) return 0; }
            for (size_t k = 0u; k < an_len; k++) {
                if (!xd_putc(&ps->attrs, xd_lower(ps->src[an_off + k]))) return 0;
            }
            if (!xd_put(&ps->attrs, "=\"", 2u)) return 0;
            if (has_value) {
                xd_buf sb;
                memset(&sb, 0, sizeof(sb));
                for (size_t k = v_begin; k < v_end;) {
                    if (ps->src[k] == '&') {
                        sb.n = 0u;
                        size_t used = xd_entity(ps->src, v_end, k, &sb);
                        if (used > 0u) {
                            if (!xd_put_escaped(&ps->attrs, sb.p, sb.n)) {
                                free(sb.p);
                                return 0;
                            }
                            k += used;
                            continue;
                        }
                    }
                    if (!xd_put_escaped(&ps->attrs, ps->src + k, 1u)) {
                        free(sb.p);
                        return 0;
                    }
                    k++;
                }
                free(sb.p);
            }
            if (!xd_putc(&ps->attrs, '"')) return 0;
        }
        if (tag_len == 0u) { ps->pos = ps->n; break; }
        ps->pos = i;

        xd_autoclose(ps, tag_off, tag_len);
        size_t parent = ps->depth ? ps->stack[ps->depth - 1u] : 0u;
        size_t idx;
        if (parent != 0u && xd_table_container(ps, parent) && !xd_allowed_in_table(ps, parent, tag_off, tag_len)) {
            idx = xd_insert_node(ps, parent);
        } else {
            idx = xd_new_node(ps, parent);
        }
        if (idx == XD_NONE) return 0;
        ps->nodes[idx].tag_off = tag_off;
        ps->nodes[idx].tag_len = tag_len;
        ps->nodes[idx].attr_off = attr_off;
        ps->nodes[idx].attr_len = ps->attrs.n - attr_off;

        if (xd_void(ps, tag_off, tag_len) || self_closing) continue;
        int pushed = 0;
        if (ps->depth < XD_MAX_DEPTH) {
            ps->stack[ps->depth++] = idx;
            pushed = 1;
        }

        if (xd_raw_text(ps, tag_off, tag_len)) {
            size_t close = xd_find_close(ps, ps->pos, ps->tags.p + tag_off, tag_len);
            size_t end = (close == XD_NONE) ? ps->n : close;
            if (!xd_text_run(ps, ps->pos, end, 0)) return 0;
            if (close == XD_NONE) {
                ps->pos = ps->n;
            } else {
                size_t j = close + 2u + tag_len;
                while (j < ps->n && ps->src[j] != '>') j++;
                ps->pos = (j < ps->n) ? j + 1u : ps->n;
            }
            if (pushed) xd_pop(ps);
        }
    }
    return 1;
}

static void xd_free(xd_parser *ps) {
    free(ps->nodes);
    free(ps->tags.p);
    free(ps->attrs.p);
    free(ps->text.p);
}

static int xd_init(xd_parser *ps, const uint8_t *html, size_t n) {
    memset(ps, 0, sizeof(*ps));
    ps->src = html;
    ps->n = n;
    ps->tags.total_bytes = &ps->total_buf_bytes;
    ps->attrs.total_bytes = &ps->total_buf_bytes;
    ps->text.total_bytes = &ps->total_buf_bytes;
    return 1;
}

/* ---------------- canonical dump ---------------- */

static int xd_emit(xd_buf *out, const char *s, size_t n) { return xd_put(out, s, n); }

static int xd_emit_text(xd_buf *out, const uint8_t *s, size_t n) {
    /* collapse whitespace runs (documented shortcut: <pre> fidelity is P1+) */
    int pending_space = 0;
    int wrote = 0;
    for (size_t i = 0u; i < n; i++) {
        uint8_t c = s[i];
        if (xd_is_space(c)) { pending_space = wrote; continue; }
        if (pending_space) { if (!xd_emit(out, " ", 1u)) return 0; pending_space = 0; }
        if (c == '&') { if (!xd_emit(out, "&amp;", 5u)) return 0; }
        else if (c == '<') { if (!xd_emit(out, "&lt;", 4u)) return 0; }
        else if (c == '>') { if (!xd_emit(out, "&gt;", 4u)) return 0; }
        else if (!xd_putc(out, c)) return 0;
        wrote = 1;
    }
    return 1;
}

static int xd_emit_indent(xd_buf *out, size_t depth) {
    for (size_t i = 0u; i < depth; i++) {
        if (!xd_emit(out, "  ", 2u)) return 0;
    }
    return 1;
}

static int xd_emit_open_tag(xd_buf *out, const xd_parser *ps, const xd_node *n) {
    if (!xd_putc(out, '<')) return 0;
    if (!xd_emit(out, (const char *)ps->tags.p + n->tag_off, n->tag_len)) return 0;
    if (n->attr_len) {
        if (!xd_putc(out, ' ')) return 0;
        if (!xd_emit(out, (const char *)ps->attrs.p + n->attr_off, n->attr_len)) return 0;
    }
    return xd_putc(out, '>');
}

static int xd_emit_close_tag(xd_buf *out, const xd_parser *ps, const xd_node *n) {
    if (!xd_emit(out, "</", 2u)) return 0;
    if (!xd_emit(out, (const char *)ps->tags.p + n->tag_off, n->tag_len)) return 0;
    return xd_putc(out, '>');
}

static int xd_dump_node(xd_buf *out, const xd_parser *ps, size_t idx, size_t depth) {
    const xd_node *n = &ps->nodes[idx];
    if (n->tag_len == 0u) {  /* text node */
        if (!xd_emit_indent(out, depth)) return 0;
        if (!xd_emit_text(out, ps->text.p + n->text_off, n->text_len)) return 0;
        return xd_putc(out, '\n');
    }
    /* single text child => one line */
    size_t child = n->first_child;
    if (child != XD_NONE && ps->nodes[child].tag_len == 0u && ps->nodes[child].next_sibling == XD_NONE) {
        if (!xd_emit_indent(out, depth)) return 0;
        if (!xd_emit_open_tag(out, ps, n)) return 0;
        if (!xd_emit_text(out, ps->text.p + ps->nodes[child].text_off, ps->nodes[child].text_len)) return 0;
        if (!xd_emit_close_tag(out, ps, n)) return 0;
        return xd_putc(out, '\n');
    }
    if (!xd_emit_indent(out, depth)) return 0;
    if (!xd_emit_open_tag(out, ps, n)) return 0;
    if (xd_void(ps, n->tag_off, n->tag_len)) return xd_putc(out, '\n');
    if (!xd_putc(out, '\n')) return 0;
    for (size_t c = n->first_child; c != XD_NONE; c = ps->nodes[c].next_sibling) {
        if (!xd_dump_node(out, ps, c, depth + 1u)) return 0;
    }
    if (!xd_emit_indent(out, depth)) return 0;
    if (!xd_emit_close_tag(out, ps, n)) return 0;
    return xd_putc(out, '\n');
}

XENO_KERNEL_API size_t xl_dom_node_count(const uint8_t *html, size_t n) {
    if ((!html && n != 0u) || n > XD_MAX_INPUT) return 0u;
    xd_parser ps;
    xd_init(&ps, html, n);
    size_t count = 0u;
    if (xd_parse(&ps)) {
        for (size_t i = 0u; i < ps.n_nodes; i++) {
            if (ps.nodes[i].tag_len != 0u) count++;
        }
    }
    xd_free(&ps);
    return count;
}

XENO_KERNEL_API size_t xl_dom_dump(const uint8_t *html, size_t n, uint8_t *out, size_t out_cap) {
    if (!out || (!html && n != 0u) || n > XD_MAX_INPUT) return 0u;
    xd_parser ps;
    xd_init(&ps, html, n);
    if (!xd_parse(&ps)) { xd_free(&ps); return 0u; }
    xd_buf dump;
    memset(&dump, 0, sizeof(dump));
    int ok = 1;
    for (size_t c = ps.nodes[0].first_child; c != XD_NONE && ok; c = ps.nodes[c].next_sibling) {
        ok = xd_dump_node(&dump, &ps, c, 0u);
    }
    size_t written = 0u;
    if (ok && dump.n <= out_cap) {
        memcpy(out, dump.p, dump.n);
        written = dump.n;
    }
    free(dump.p);
    xd_free(&ps);
    return written;
}

/* =========================================================================
 * v8.2 #257 — Zero-malloc single-pass metadata & link extractor
 * Emits KEY=VALUE\n lines: TITLE, DESC, OG_TITLE, OG_DESC, CANONICAL,
 * FEED, LINK_COUNT, and up to 8 LINK=... entries.
 * ========================================================================= */

#define XD_META_VAL_CAP  512u
#define XD_META_MAX_LINKS 8u

static int xd_eq_ci_bytes(const uint8_t *a, size_t alen, const char *b) {
    size_t blen = strlen(b);
    if (alen != blen) return 0;
    for (size_t i = 0u; i < alen; i++) {
        if (xd_lower(a[i]) != xd_lower((uint8_t)b[i])) return 0;
    }
    return 1;
}

static int xd_contains_ci_bytes(const uint8_t *hay, size_t hlen, const char *needle) {
    size_t nlen = strlen(needle);
    if (nlen == 0u) return 1;
    if (hlen < nlen) return 0;
    size_t limit = hlen - nlen;
    for (size_t i = 0u; i <= limit; i++) {
        size_t k = 0u;
        while (k < nlen && xd_lower(hay[i + k]) == xd_lower((uint8_t)needle[k])) k++;
        if (k == nlen) return 1;
    }
    return 0;
}

static int xd_has_token_ci(const uint8_t *s, size_t n, const char *tok) {
    size_t i = 0u;
    while (i < n) {
        while (i < n && xd_is_space(s[i])) i++;
        size_t start = i;
        while (i < n && !xd_is_space(s[i])) i++;
        if (i > start && xd_eq_ci_bytes(s + start, i - start, tok)) return 1;
    }
    return 0;
}

static size_t xd_decode_entity_stack(const uint8_t *src, size_t n, size_t i, uint8_t *out, size_t out_cap, size_t *out_len) {
    *out_len = 0u;
    size_t start = i + 1u;
    if (start >= n || out_cap == 0u) return 0u;

    if (src[start] == '#') {
        size_t semi = start + 1u;
        while (semi < n && semi - start < 12u && src[semi] != ';') semi++;
        if (semi >= n || src[semi] != ';') return 0u;
        uint32_t cp = 0u;
        size_t k = start + 1u;
        int hex = 0;
        if (k < semi && (src[k] == 'x' || src[k] == 'X')) { hex = 1; k++; }
        if (k >= semi) return 0u;
        for (; k < semi; k++) {
            uint8_t c = src[k];
            uint32_t d;
            if (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
            else if (hex && c >= 'a' && c <= 'f') d = (uint32_t)(c - 'a' + 10);
            else if (hex && c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A' + 10);
            else return 0u;
            cp = cp * (hex ? 16u : 10u) + d;
            if (cp > 0x10FFFFu) return 0u;
        }
        if (cp == 0u || (cp >= 0xD800u && cp <= 0xDFFFu)) return 0u;
        if (cp < 0x80u) {
            if (out_cap < 1u) return 0u;
            out[0] = (uint8_t)cp;
            *out_len = 1u;
        } else if (cp < 0x800u) {
            if (out_cap < 2u) return 0u;
            out[0] = (uint8_t)(0xC0u | (cp >> 6));
            out[1] = (uint8_t)(0x80u | (cp & 0x3Fu));
            *out_len = 2u;
        } else if (cp < 0x10000u) {
            if (out_cap < 3u) return 0u;
            out[0] = (uint8_t)(0xE0u | (cp >> 12));
            out[1] = (uint8_t)(0x80u | ((cp >> 6) & 0x3Fu));
            out[2] = (uint8_t)(0x80u | (cp & 0x3Fu));
            *out_len = 3u;
        } else {
            if (out_cap < 4u) return 0u;
            out[0] = (uint8_t)(0xF0u | (cp >> 18));
            out[1] = (uint8_t)(0x80u | ((cp >> 12) & 0x3Fu));
            out[2] = (uint8_t)(0x80u | ((cp >> 6) & 0x3Fu));
            out[3] = (uint8_t)(0x80u | (cp & 0x3Fu));
            *out_len = 4u;
        }
        return semi - i + 1u;
    }

    size_t semi = start;
    while (semi < n && semi - start < 10u && src[semi] != ';') semi++;
    if (semi >= n || src[semi] != ';') return 0u;
    size_t elen = semi - start;
    const uint8_t *ep = src + start;
    uint8_t ch = 0u;
    if (elen == 3u && memcmp(ep, "amp", 3u) == 0) ch = '&';
    else if (elen == 2u && memcmp(ep, "lt", 2u) == 0) ch = '<';
    else if (elen == 2u && memcmp(ep, "gt", 2u) == 0) ch = '>';
    else if (elen == 4u && memcmp(ep, "quot", 4u) == 0) ch = '"';
    else if (elen == 4u && memcmp(ep, "apos", 4u) == 0) ch = '\'';
    else if (elen == 4u && memcmp(ep, "nbsp", 4u) == 0) ch = ' ';
    else return 0u;
    out[0] = ch;
    *out_len = 1u;
    return semi - i + 1u;
}

static size_t xd_clean_meta_value(const uint8_t *src, size_t n, uint8_t *dst, size_t dst_cap) {
    if (!src || !dst || dst_cap == 0u) return 0u;
    size_t out_n = 0u;
    int pending_space = 0;
    size_t i = 0u;
    while (i < n && out_n < dst_cap) {
        uint8_t tmp[4];
        size_t tlen = 0u;
        if (src[i] == '&') {
            size_t used = xd_decode_entity_stack(src, n, i, tmp, sizeof(tmp), &tlen);
            if (used > 0u) {
                i += used;
            } else {
                tmp[0] = src[i++];
                tlen = 1u;
            }
        } else {
            tmp[0] = src[i++];
            tlen = 1u;
        }
        if (tlen == 1u && (xd_is_space(tmp[0]) || tmp[0] < 32u)) {
            if (out_n > 0u && xd_is_space(tmp[0])) pending_space = 1;
            continue;
        }
        if (pending_space) {
            if (out_n + 1u > dst_cap) break;
            dst[out_n++] = ' ';
            pending_space = 0;
        }
        if (out_n + tlen > dst_cap) break;
        memcpy(dst + out_n, tmp, tlen);
        out_n += tlen;
    }
    while (out_n > 0u && dst[out_n - 1u] == ' ') out_n--;
    return out_n;
}

static size_t xd_skip_raw_close(const uint8_t *html, size_t n, size_t pos, const char *tag) {
    size_t tlen = strlen(tag);
    for (size_t i = pos; i + 2u + tlen <= n; i++) {
        if (html[i] != '<' || html[i + 1u] != '/') continue;
        size_t k = 0u;
        while (k < tlen && xd_lower(html[i + 2u + k]) == (uint8_t)tag[k]) k++;
        if (k != tlen) continue;
        size_t after = i + 2u + tlen;
        if (after >= n) return i;
        uint8_t c = html[after];
        if (xd_is_space(c) || c == '>' || c == '/') return i;
    }
    return n;
}

static size_t xd_scan_tag_end(const uint8_t *html, size_t n, size_t start) {
    size_t i = start;
    uint8_t q = 0u;
    while (i < n) {
        uint8_t c = html[i];
        if (q != 0u) {
            if (c == q) q = 0u;
        } else {
            if (c == '"' || c == '\'') q = c;
            else if (c == '>') return i;
        }
        i++;
    }
    return n;
}

static int xd_find_raw_attr(
    const uint8_t *attrs, size_t attrs_n,
    const char *want,
    const uint8_t **val_out, size_t *val_len_out
) {
    *val_out = NULL;
    *val_len_out = 0u;
    size_t i = 0u;
    while (i < attrs_n) {
        while (i < attrs_n && xd_is_space(attrs[i])) i++;
        if (i >= attrs_n) break;
        if (attrs[i] == '/' && i + 1u >= attrs_n) break;
        size_t ns = i;
        while (i < attrs_n && !xd_is_space(attrs[i]) && attrs[i] != '=' &&
               attrs[i] != '>' && !(attrs[i] == '/' && i + 1u >= attrs_n)) i++;
        size_t nn = i - ns;
        if (nn == 0u) { i++; continue; }
        while (i < attrs_n && xd_is_space(attrs[i])) i++;
        const uint8_t *vs = NULL;
        size_t vn = 0u;
        if (i < attrs_n && attrs[i] == '=') {
            i++;
            while (i < attrs_n && xd_is_space(attrs[i])) i++;
            if (i < attrs_n && (attrs[i] == '"' || attrs[i] == '\'')) {
                uint8_t q = attrs[i++];
                vs = attrs + i;
                while (i < attrs_n && attrs[i] != q) i++;
                vn = (size_t)((attrs + i) - vs);
                if (i < attrs_n) i++;
            } else {
                vs = attrs + i;
                while (i < attrs_n && !xd_is_space(attrs[i]) && attrs[i] != '>') i++;
                vn = (size_t)((attrs + i) - vs);
            }
        }
        if (xd_eq_ci_bytes(attrs + ns, nn, want)) {
            *val_out = vs;
            *val_len_out = vn;
            return 1;
        }
    }
    return 0;
}

static void xd_emit_kv(
    uint8_t *out, size_t out_cap, size_t *pos,
    const char *key, const uint8_t *val, size_t val_len
) {
    size_t klen = strlen(key);
    if (klen > out_cap || *pos > out_cap - klen) return;
    size_t rem = out_cap - *pos - klen;
    if (rem < 2u || val_len > rem - 2u) return;
    memcpy(out + *pos, key, klen);
    *pos += klen;
    out[(*pos)++] = '=';
    if (val_len > 0u) {
        memcpy(out + *pos, val, val_len);
        *pos += val_len;
    }
    out[(*pos)++] = '\n';
}

XENO_KERNEL_API size_t xl_dom_extract_meta(
    const uint8_t *html,
    size_t n,
    uint8_t *out,
    size_t out_cap
) {
    if (!html || !out || n == 0u || out_cap == 0u) return 0u;

    uint8_t title[XD_META_VAL_CAP];
    uint8_t desc[XD_META_VAL_CAP];
    uint8_t og_title[XD_META_VAL_CAP];
    uint8_t og_desc[XD_META_VAL_CAP];
    uint8_t canonical[XD_META_VAL_CAP];
    uint8_t feed[XD_META_VAL_CAP];
    uint8_t links[XD_META_MAX_LINKS][XD_META_VAL_CAP];
    size_t title_n = 0u, desc_n = 0u, og_title_n = 0u, og_desc_n = 0u;
    size_t canonical_n = 0u, feed_n = 0u;
    size_t link_n[XD_META_MAX_LINKS];
    size_t saved_links = 0u;
    size_t link_count = 0u;

    memset(link_n, 0, sizeof(link_n));

    size_t i = 0u;
    while (i < n) {
        if (html[i] != '<') { i++; continue; }
        if (i + 1u >= n) break;
        uint8_t c1 = html[i + 1u];
        if (c1 == '!') {
            if (i + 3u < n && html[i + 2u] == '-' && html[i + 3u] == '-') {
                i += 4u;
                while (i + 2u < n && !(html[i] == '-' && html[i + 1u] == '-' && html[i + 2u] == '>')) i++;
                i = (i + 2u < n) ? (i + 3u) : n;
            } else {
                i += 2u;
                while (i < n && html[i] != '>') i++;
                if (i < n) i++;
            }
            continue;
        }
        if (c1 == '?') {
            i += 2u;
            while (i < n && html[i] != '>') i++;
            if (i < n) i++;
            continue;
        }
        if (c1 == '/') {
            i += 2u;
            while (i < n && html[i] != '>') i++;
            if (i < n) i++;
            continue;
        }
        if (!xd_is_name(c1)) { i++; continue; }

        size_t ts = i + 1u;
        size_t j = ts;
        while (j < n && xd_is_name(html[j])) j++;
        size_t tn = j - ts;
        size_t gt = xd_scan_tag_end(html, n, j);
        size_t attrs_n = (gt > j) ? (gt - j) : 0u;
        const uint8_t *attrs = html + j;
        size_t after_tag = (gt < n) ? (gt + 1u) : n;

        if (xd_eq_ci_bytes(html + ts, tn, "script")) {
            size_t close = xd_skip_raw_close(html, n, after_tag, "script");
            if (close >= n) break;
            size_t cgt = xd_scan_tag_end(html, n, close + 8u);
            i = (cgt < n) ? (cgt + 1u) : n;
            continue;
        }
        if (xd_eq_ci_bytes(html + ts, tn, "style")) {
            size_t close = xd_skip_raw_close(html, n, after_tag, "style");
            if (close >= n) break;
            size_t cgt = xd_scan_tag_end(html, n, close + 7u);
            i = (cgt < n) ? (cgt + 1u) : n;
            continue;
        }
        if (xd_eq_ci_bytes(html + ts, tn, "title")) {
            size_t close = xd_skip_raw_close(html, n, after_tag, "title");
            if (title_n == 0u && gt < n && close > after_tag) {
                title_n = xd_clean_meta_value(html + after_tag, close - after_tag, title, XD_META_VAL_CAP);
            }
            if (close >= n) break;
            size_t cgt = xd_scan_tag_end(html, n, close + 7u);
            i = (cgt < n) ? (cgt + 1u) : n;
            continue;
        }
        if (gt < n && xd_eq_ci_bytes(html + ts, tn, "meta")) {
            const uint8_t *nm = NULL, *prop = NULL, *ct = NULL;
            size_t nm_n = 0u, prop_n = 0u, ct_n = 0u;
            int has_ct = xd_find_raw_attr(attrs, attrs_n, "content", &ct, &ct_n);
            if (has_ct && ct && ct_n > 0u) {
                int has_nm = xd_find_raw_attr(attrs, attrs_n, "name", &nm, &nm_n);
                int has_prop = xd_find_raw_attr(attrs, attrs_n, "property", &prop, &prop_n);
                if (desc_n == 0u && has_nm && nm && xd_eq_ci_bytes(nm, nm_n, "description")) {
                    desc_n = xd_clean_meta_value(ct, ct_n, desc, XD_META_VAL_CAP);
                } else if (og_title_n == 0u &&
                           ((has_prop && prop && xd_eq_ci_bytes(prop, prop_n, "og:title")) ||
                            (has_nm && nm && xd_eq_ci_bytes(nm, nm_n, "og:title")))) {
                    og_title_n = xd_clean_meta_value(ct, ct_n, og_title, XD_META_VAL_CAP);
                } else if (og_desc_n == 0u &&
                           ((has_prop && prop && xd_eq_ci_bytes(prop, prop_n, "og:description")) ||
                            (has_nm && nm && xd_eq_ci_bytes(nm, nm_n, "og:description")))) {
                    og_desc_n = xd_clean_meta_value(ct, ct_n, og_desc, XD_META_VAL_CAP);
                }
            }
        } else if (gt < n && xd_eq_ci_bytes(html + ts, tn, "link")) {
            const uint8_t *rel = NULL, *tp = NULL, *href = NULL;
            size_t rel_n = 0u, tp_n = 0u, href_n = 0u;
            if (xd_find_raw_attr(attrs, attrs_n, "rel", &rel, &rel_n) && rel &&
                xd_find_raw_attr(attrs, attrs_n, "href", &href, &href_n) && href && href_n > 0u) {
                if (canonical_n == 0u && xd_has_token_ci(rel, rel_n, "canonical")) {
                    canonical_n = xd_clean_meta_value(href, href_n, canonical, XD_META_VAL_CAP);
                } else if (feed_n == 0u && xd_has_token_ci(rel, rel_n, "alternate") &&
                           xd_find_raw_attr(attrs, attrs_n, "type", &tp, &tp_n) && tp &&
                           (xd_contains_ci_bytes(tp, tp_n, "rss") ||
                            xd_contains_ci_bytes(tp, tp_n, "atom") ||
                            xd_contains_ci_bytes(tp, tp_n, "feed+json"))) {
                    feed_n = xd_clean_meta_value(href, href_n, feed, XD_META_VAL_CAP);
                }
            }
        } else if (gt < n && xd_eq_ci_bytes(html + ts, tn, "a")) {
            const uint8_t *href = NULL;
            size_t href_n = 0u;
            if (xd_find_raw_attr(attrs, attrs_n, "href", &href, &href_n) && href && href_n > 0u) {
                uint8_t tmp[XD_META_VAL_CAP];
                size_t tn_clean = xd_clean_meta_value(href, href_n, tmp, XD_META_VAL_CAP);
                if (tn_clean > 0u) {
                    link_count++;
                    if (saved_links < XD_META_MAX_LINKS) {
                        memcpy(links[saved_links], tmp, tn_clean);
                        link_n[saved_links] = tn_clean;
                        saved_links++;
                    }
                }
            }
        }

        i = after_tag;
    }

    size_t pos = 0u;
    if (title_n > 0u) xd_emit_kv(out, out_cap, &pos, "TITLE", title, title_n);
    if (desc_n > 0u) xd_emit_kv(out, out_cap, &pos, "DESC", desc, desc_n);
    if (og_title_n > 0u) xd_emit_kv(out, out_cap, &pos, "OG_TITLE", og_title, og_title_n);
    if (og_desc_n > 0u) xd_emit_kv(out, out_cap, &pos, "OG_DESC", og_desc, og_desc_n);
    if (canonical_n > 0u) xd_emit_kv(out, out_cap, &pos, "CANONICAL", canonical, canonical_n);
    if (feed_n > 0u) xd_emit_kv(out, out_cap, &pos, "FEED", feed, feed_n);

    char cnt_buf[32];
    size_t cnt_len = 0u;
    size_t v = link_count;
    if (v == 0u) {
        cnt_buf[cnt_len++] = '0';
    } else {
        char rev[32];
        size_t rlen = 0u;
        while (v > 0u && rlen < sizeof(rev)) {
            rev[rlen++] = (char)('0' + (v % 10u));
            v /= 10u;
        }
        for (size_t rk = 0u; rk < rlen; rk++) cnt_buf[cnt_len++] = rev[rlen - 1u - rk];
    }
    xd_emit_kv(out, out_cap, &pos, "LINK_COUNT", (const uint8_t *)cnt_buf, cnt_len);

    for (size_t k = 0u; k < saved_links; k++) {
        xd_emit_kv(out, out_cap, &pos, "LINK", links[k], link_n[k]);
    }
    return pos;
}

/* =========================================================================
 * v8.2 #255 — Zero-malloc simple/compound selector query
 * Supports: tag, .class, #id, tag.class, tag#id, * (and compound combos)
 * ========================================================================= */

#define XD_SEL_MAX_CLASSES 4u

typedef struct {
    const uint8_t *tag;
    size_t tag_n;
    const uint8_t *id;
    size_t id_n;
    const uint8_t *cls[XD_SEL_MAX_CLASSES];
    size_t cls_n[XD_SEL_MAX_CLASSES];
    size_t n_cls;
    int wildcard;
} xd_sel;

static int xd_parse_sel(const uint8_t *sel, size_t sel_n, xd_sel *out) {
    memset(out, 0, sizeof(*out));
    size_t a = 0u, b = sel_n;
    while (a < b && xd_is_space(sel[a])) a++;
    while (b > a && xd_is_space(sel[b - 1u])) b--;
    if (a >= b) return 0;

    size_t i = a;
    int any = 0;
    if (sel[i] == '*') {
        out->wildcard = 1;
        any = 1;
        i++;
    } else if (xd_is_name(sel[i])) {
        size_t s = i;
        while (i < b && xd_is_name(sel[i])) i++;
        out->tag = sel + s;
        out->tag_n = i - s;
        any = 1;
    }

    while (i < b) {
        if (sel[i] == '#') {
            i++;
            size_t s = i;
            while (i < b && xd_is_name(sel[i])) i++;
            if (i == s || out->id != NULL) return 0;
            out->id = sel + s;
            out->id_n = i - s;
            any = 1;
        } else if (sel[i] == '.') {
            i++;
            size_t s = i;
            while (i < b && xd_is_name(sel[i])) i++;
            if (i == s || out->n_cls >= XD_SEL_MAX_CLASSES) return 0;
            out->cls[out->n_cls] = sel + s;
            out->cls_n[out->n_cls] = i - s;
            out->n_cls++;
            any = 1;
        } else {
            return 0;
        }
    }
    return any;
}

static int xd_has_exact_class(const uint8_t *val, size_t vn, const uint8_t *want, size_t wn) {
    size_t i = 0u;
    while (i < vn) {
        while (i < vn && xd_is_space(val[i])) i++;
        size_t s = i;
        while (i < vn && !xd_is_space(val[i])) i++;
        if (i - s == wn && memcmp(val + s, want, wn) == 0) return 1;
    }
    return 0;
}

XENO_KERNEL_API size_t xl_dom_query_selector_all(
    const uint8_t *html,
    size_t n,
    const uint8_t *sel,
    size_t sel_n,
    uint32_t *offsets_out,
    size_t cap
) {
    if (!html || !sel || n == 0u || sel_n == 0u) return 0u;
    xd_sel q;
    if (!xd_parse_sel(sel, sel_n, &q)) return 0u;

    size_t count = 0u;
    size_t i = 0u;
    while (i < n) {
        if (html[i] != '<') { i++; continue; }
        size_t lt = i;
        if (lt + 1u >= n) break;
        uint8_t c1 = html[lt + 1u];
        if (c1 == '!') {
            if (lt + 3u < n && html[lt + 2u] == '-' && html[lt + 3u] == '-') {
                i = lt + 4u;
                while (i + 2u < n && !(html[i] == '-' && html[i + 1u] == '-' && html[i + 2u] == '>')) i++;
                i = (i + 2u < n) ? (i + 3u) : n;
            } else {
                i = lt + 2u;
                while (i < n && html[i] != '>') i++;
                if (i < n) i++;
            }
            continue;
        }
        if (c1 == '?') {
            i = lt + 2u;
            while (i < n && html[i] != '>') i++;
            if (i < n) i++;
            continue;
        }
        if (c1 == '/') {
            i = lt + 2u;
            while (i < n && html[i] != '>') i++;
            if (i < n) i++;
            continue;
        }
        if (!xd_is_name(c1)) { i = lt + 1u; continue; }

        size_t ts = lt + 1u;
        size_t j = ts;
        while (j < n && xd_is_name(html[j])) j++;
        size_t tn = j - ts;
        size_t gt = xd_scan_tag_end(html, n, j);
        if (gt >= n) break; /* truncated tag */
        size_t attrs_n = (gt > j) ? (gt - j) : 0u;
        const uint8_t *attrs = html + j;
        size_t after_tag = gt + 1u;

        int match = 1;
        if (q.tag_n > 0u) {
            if (tn != q.tag_n) {
                match = 0;
            } else {
                for (size_t k = 0u; k < tn; k++) {
                    if (xd_lower(html[ts + k]) != xd_lower(q.tag[k])) { match = 0; break; }
                }
            }
        }
        if (match && q.id_n > 0u) {
            const uint8_t *idv = NULL;
            size_t idn = 0u;
            if (!xd_find_raw_attr(attrs, attrs_n, "id", &idv, &idn) || !idv ||
                idn != q.id_n || memcmp(idv, q.id, idn) != 0) {
                match = 0;
            }
        }
        if (match && q.n_cls > 0u) {
            const uint8_t *clsv = NULL;
            size_t clsn = 0u;
            if (!xd_find_raw_attr(attrs, attrs_n, "class", &clsv, &clsn) || !clsv) {
                match = 0;
            } else {
                for (size_t ci = 0u; ci < q.n_cls; ci++) {
                    if (!xd_has_exact_class(clsv, clsn, q.cls[ci], q.cls_n[ci])) {
                        match = 0;
                        break;
                    }
                }
            }
        }

        if (match) {
            if (offsets_out && count < cap && lt <= (size_t)UINT32_MAX) {
                offsets_out[count] = (uint32_t)lt;
            }
            count++;
        }

        if (xd_eq_ci_bytes(html + ts, tn, "script")) {
            size_t close = xd_skip_raw_close(html, n, after_tag, "script");
            if (close >= n) break;
            size_t cgt = xd_scan_tag_end(html, n, close + 8u);
            i = (cgt < n) ? (cgt + 1u) : n;
            continue;
        }
        if (xd_eq_ci_bytes(html + ts, tn, "style")) {
            size_t close = xd_skip_raw_close(html, n, after_tag, "style");
            if (close >= n) break;
            size_t cgt = xd_scan_tag_end(html, n, close + 7u);
            i = (cgt < n) ? (cgt + 1u) : n;
            continue;
        }

        i = after_tag;
    }
    return count;
}

/* =========================================================================
 * v12.0 #103 — UTF-8 bidi reorder (Arabic / Hebrew RTL run reversal)
 * ========================================================================= */
typedef struct {
    uint32_t cp;
    uint32_t off;
    uint8_t len;
    uint8_t cls; /* 0=L, 1=R, 2=N (space/punct), 3=EN (digits) */
} xd_bidi_cp;

static int xd_is_rtl_cp(uint32_t cp) {
    return (cp >= 0x0590u && cp <= 0x05FFu) || /* Hebrew */
           (cp >= 0x0600u && cp <= 0x06FFu) || /* Arabic */
           (cp >= 0x0700u && cp <= 0x074Fu) || /* Syriac */
           (cp >= 0x0750u && cp <= 0x077Fu) || /* Arabic Supp */
           (cp >= 0x0780u && cp <= 0x07BFu) || /* Thaana */
           (cp >= 0x08A0u && cp <= 0x08FFu) || /* Arabic Ext */
           (cp >= 0xFB1Du && cp <= 0xFDFFu) || /* Pres Forms A */
           (cp >= 0xFE70u && cp <= 0xFEFFu);   /* Pres Forms B */
}

static uint8_t xd_bidi_class(uint32_t cp) {
    if (xd_is_rtl_cp(cp)) return 1u;
    if (cp >= '0' && cp <= '9') return 3u;
    if (cp == ' ' || cp == '\t' || cp == '-' || cp == ',' || cp == '.' || cp == ':' ||
        cp == ';' || cp == '!' || cp == '?' || cp == '(' || cp == ')' || cp == '[' ||
        cp == ']' || cp == '{' || cp == '}' || cp == '"' || cp == '\'') return 2u;
    return 0u;
}

static uint32_t xd_decode_utf8_one(const uint8_t *s, size_t n, size_t i, uint8_t *len_out) {
    uint8_t b0 = s[i];
    if (b0 < 0x80u) { *len_out = 1u; return (uint32_t)b0; }
    if ((b0 & 0xE0u) == 0xC0u && i + 1u < n && (s[i + 1u] & 0xC0u) == 0x80u) {
        uint32_t cp = (((uint32_t)(b0 & 0x1Fu)) << 6) | (uint32_t)(s[i + 1u] & 0x3Fu);
        if (cp >= 0x80u) { *len_out = 2u; return cp; }
    } else if ((b0 & 0xF0u) == 0xE0u && i + 2u < n &&
               (s[i + 1u] & 0xC0u) == 0x80u && (s[i + 2u] & 0xC0u) == 0x80u) {
        uint32_t cp = (((uint32_t)(b0 & 0x0Fu)) << 12) |
                      (((uint32_t)(s[i + 1u] & 0x3Fu)) << 6) |
                      (uint32_t)(s[i + 2u] & 0x3Fu);
        if (cp >= 0x800u && !(cp >= 0xD800u && cp <= 0xDFFFu)) { *len_out = 3u; return cp; }
    } else if ((b0 & 0xF8u) == 0xF0u && i + 3u < n &&
               (s[i + 1u] & 0xC0u) == 0x80u && (s[i + 2u] & 0xC0u) == 0x80u &&
               (s[i + 3u] & 0xC0u) == 0x80u) {
        uint32_t cp = (((uint32_t)(b0 & 0x07u)) << 18) |
                      (((uint32_t)(s[i + 1u] & 0x3Fu)) << 12) |
                      (((uint32_t)(s[i + 2u] & 0x3Fu)) << 6) |
                      (uint32_t)(s[i + 3u] & 0x3Fu);
        if (cp >= 0x10000u && cp <= 0x10FFFFu) { *len_out = 4u; return cp; }
    }
    *len_out = 1u;
    return (uint32_t)b0;
}

static void xd_rev_cps(xd_bidi_cp *arr, size_t lo, size_t hi) {
    while (lo + 1u < hi) {
        hi--;
        xd_bidi_cp tmp = arr[lo];
        arr[lo] = arr[hi];
        arr[hi] = tmp;
        lo++;
    }
}

static uint8_t xd_mirror_ascii(uint8_t c) {
    if (c == '(') return ')';
    if (c == ')') return '(';
    if (c == '[') return ']';
    if (c == ']') return '[';
    if (c == '{') return '}';
    if (c == '}') return '{';
    if (c == '<') return '>';
    if (c == '>') return '<';
    return c;
}

XENO_KERNEL_API size_t xl_bidi_reorder_utf8(
    const uint8_t *in_utf8,
    size_t in_len,
    uint8_t *out_utf8,
    size_t out_cap
) {
    if (!in_utf8 || !out_utf8 || in_len == 0u || out_cap < in_len || in_len > XD_MAX_INPUT) return 0u;
    xd_bidi_cp *cps = (xd_bidi_cp *)malloc(in_len * sizeof(xd_bidi_cp));
    if (!cps) return 0u;

    size_t n_cp = 0u, i = 0u;
    while (i < in_len) {
        uint8_t ulen = 1u;
        uint32_t cp = xd_decode_utf8_one(in_utf8, in_len, i, &ulen);
        cps[n_cp].cp = cp;
        cps[n_cp].off = (uint32_t)i;
        cps[n_cp].len = ulen;
        cps[n_cp].cls = xd_bidi_class(cp);
        n_cp++;
        i += (size_t)ulen;
    }

    /* Reverse contiguous RTL runs (bridging internal neutrals/digits between RTL chars) */
    size_t p = 0u;
    while (p < n_cp) {
        if (cps[p].cls != 1u) { p++; continue; }
        size_t rs = p, re = p + 1u;
        size_t scan = re;
        while (scan < n_cp && cps[scan].cls != 0u) {
            if (cps[scan].cls == 1u) re = scan + 1u;
            scan++;
        }
        xd_rev_cps(cps, rs, re);
        /* Re-reverse contiguous ASCII digit runs inside the RTL span so numbers stay LTR */
        size_t k = rs;
        while (k < re) {
            if (cps[k].cls == 3u) {
                size_t ds = k;
                while (k < re && cps[k].cls == 3u) k++;
                xd_rev_cps(cps, ds, k);
            } else {
                k++;
            }
        }
        /* Mark single-byte brackets inside RTL span as mirrored via high bit of cls */
        for (size_t m = rs; m < re; m++) {
            if (cps[m].len == 1u && cps[m].cls == 2u) cps[m].cls |= 0x80u;
        }
        p = re;
    }

    size_t w = 0u;
    for (size_t k = 0u; k < n_cp; k++) {
        if ((cps[k].cls & 0x80u) != 0u && cps[k].len == 1u) {
            out_utf8[w++] = xd_mirror_ascii(in_utf8[cps[k].off]);
        } else {
            memcpy(out_utf8 + w, in_utf8 + cps[k].off, cps[k].len);
            w += cps[k].len;
        }
    }
    free(cps);
    return w;
}

/* =========================================================================
 * v12.0 #115 — Structured JSON DOM inspector tree dump (iterative)
 * ========================================================================= */
static int xd_json_str(xd_buf *out, const uint8_t *s, size_t n) {
    static const char hex[] = "0123456789abcdef";
    if (!xd_putc(out, '"')) return 0;
    for (size_t i = 0u; i < n; i++) {
        uint8_t c = s[i];
        if (c == '"') { if (!xd_put(out, "\\\"", 2u)) return 0; }
        else if (c == '\\') { if (!xd_put(out, "\\\\", 2u)) return 0; }
        else if (c == '\b') { if (!xd_put(out, "\\b", 2u)) return 0; }
        else if (c == '\f') { if (!xd_put(out, "\\f", 2u)) return 0; }
        else if (c == '\n') { if (!xd_put(out, "\\n", 2u)) return 0; }
        else if (c == '\r') { if (!xd_put(out, "\\r", 2u)) return 0; }
        else if (c == '\t') { if (!xd_put(out, "\\t", 2u)) return 0; }
        else if (c < 0x20u) {
            uint8_t u[6] = {'\\', 'u', '0', '0', (uint8_t)hex[c >> 4], (uint8_t)hex[c & 0x0Fu]};
            if (!xd_put(out, u, 6u)) return 0;
        } else if (!xd_putc(out, c)) return 0;
    }
    return xd_putc(out, '"');
}

static int xd_json_attrs(xd_buf *out, const uint8_t *attrs, size_t len) {
    if (!xd_putc(out, '{')) return 0;
    size_t p = 0u;
    int first = 1;
    while (p < len) {
        while (p < len && attrs[p] == ' ') p++;
        if (p >= len) break;
        size_t ks = p;
        while (p < len && attrs[p] != '=') p++;
        size_t kn = p - ks;
        if (p >= len || attrs[p] != '=') break;
        p++;
        if (p >= len || attrs[p] != '"') break;
        p++;
        size_t vs = p;
        while (p < len && attrs[p] != '"') p++;
        size_t vn = p - vs;
        if (p < len) p++;
        if (!first && !xd_putc(out, ',')) return 0;
        first = 0;
        if (!xd_json_str(out, attrs + ks, kn) || !xd_putc(out, ':') || !xd_json_str(out, attrs + vs, vn)) {
            return 0;
        }
    }
    return xd_putc(out, '}');
}

static int xd_json_uint(xd_buf *out, size_t v) {
    char buf[32];
    size_t n = 0u;
    if (v == 0u) return xd_putc(out, '0');
    while (v > 0u && n < sizeof(buf)) {
        buf[n++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (n > 0u) {
        if (!xd_putc(out, (uint8_t)buf[--n])) return 0;
    }
    return 1;
}

XENO_KERNEL_API size_t xl_dom_inspect_tree(
    const uint8_t *html,
    size_t html_len,
    uint8_t *out_json,
    size_t out_cap
) {
    if (!out_json || out_cap == 0u || (!html && html_len != 0u) || html_len > XD_MAX_INPUT) return 0u;
    xd_parser ps;
    xd_init(&ps, html, html_len);
    if (!xd_parse(&ps)) { xd_free(&ps); return 0u; }

    xd_buf j;
    memset(&j, 0, sizeof(j));
    size_t el_count = 0u;
    for (size_t i = 1u; i < ps.n_nodes; i++) {
        if (ps.nodes[i].tag_len > 0u) el_count++;
    }

    int ok = xd_put(&j, "{\"type\":\"root\",\"nodes\":", 23u) &&
             xd_json_uint(&j, el_count) &&
             xd_put(&j, ",\"children\":[", 13u);

    /* Iterative traversal stack */
    size_t stk_idx[XD_MAX_DEPTH + 4u];
    uint8_t stk_phase[XD_MAX_DEPTH + 4u]; /* 0=enter, 1=close el */
    int sp = 0;
    size_t cur = ps.nodes[0].first_child;
    int need_comma = 0;

    while (ok) {
        if (cur != XD_NONE) {
            const xd_node *nd = &ps.nodes[cur];
            if (need_comma) ok = xd_putc(&j, ',');
            if (!ok) break;
            if (nd->tag_len == 0u) {
                ok = xd_put(&j, "{\"type\":\"text\",\"text\":", 22u) &&
                     xd_json_str(&j, ps.text.p + nd->text_off, nd->text_len) &&
                     xd_putc(&j, '}');
                need_comma = 1;
                cur = nd->next_sibling;
            } else {
                ok = xd_put(&j, "{\"type\":\"el\",\"tag\":", 19u) &&
                     xd_json_str(&j, ps.tags.p + nd->tag_off, nd->tag_len) &&
                     xd_put(&j, ",\"attrs\":", 9u) &&
                     xd_json_attrs(&j, ps.attrs.p + nd->attr_off, nd->attr_len) &&
                     xd_put(&j, ",\"children\":[", 13u);
                if (!ok) break;
                if (sp >= (int)(XD_MAX_DEPTH + 2u)) { ok = 0; break; }
                stk_idx[sp] = cur;
                stk_phase[sp] = 1u;
                sp++;
                need_comma = 0;
                cur = nd->first_child;
            }
        } else if (sp > 0) {
            sp--;
            size_t finished = stk_idx[sp];
            (void)stk_phase[sp];
            ok = xd_put(&j, "]}", 2u);
            need_comma = 1;
            cur = ps.nodes[finished].next_sibling;
        } else {
            break;
        }
    }
    if (ok) ok = xd_put(&j, "]}", 2u);

    size_t written = 0u;
    if (ok && j.n <= out_cap) {
        memcpy(out_json, j.p, j.n);
        written = j.n;
    }
    free(j.p);
    xd_free(&ps);
    return written;
}
