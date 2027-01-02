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
