#include "page.h"
static unsigned u16(const uint8_t *p) { return p[0] | (unsigned)p[1] << 8; }

void page_leave(struct page_state *s)
{
    s->active = s->current = false;
    s->used = 0;
}

static bool valid_view(struct page_state *s, const struct art_view *v)
{
    if (!s->active)
        return false;
    if (!v->ready || v->scope.visit != s->scope.visit ||
        !art_same_owner(&v->scope.owner, &s->scope.owner)) {
        page_leave(s);
        return false;
    }
    return true;
}

bool page_control(struct page_state *s, const struct art_view *v, unsigned op,
                  uint8_t out[PAGE_CTRL_BYTES])
{
    if (!valid_view(s, v) || (op != PAGE_OPEN && op != PAGE_CLOSE && op != PAGE_RESYNC))
        return false;
    out[0] = 2;
    out[1] = op;
    out[2] = s->page;
    out[3] = s->mask;
    art_put32(out + 4, s->revision);
    art_put32(out + 8, s->scope.visit);
    if (op == PAGE_RESYNC) {
        if (s->used && s->floor <= s->pending_sequence)
            s->floor = s->pending_sequence + (s->pending_sequence != UINT32_MAX);
        s->current = false;
        s->used = 0;
    }
    if (op == PAGE_CLOSE)
        page_leave(s);
    return true;
}

/* Call from the serialized UI timer. A busy control send retains the returned record. */
bool page_tick(struct page_state *s, const struct art_view *v, uint32_t now,
               uint8_t out[PAGE_CTRL_BYTES])
{
    if (!valid_view(s, v) || (s->current && !s->used && !s->retry_due) || now - s->last_progress < 2)
        return false;
    s->last_progress = now;
    return page_control(s, v, PAGE_RESYNC, out);
}

bool page_open(struct page_state *s, const struct art_view *v, uint32_t revision, uint8_t page,
               const uint8_t schema[PAGE_FIELDS], uint32_t now, uint8_t out[PAGE_CTRL_BYTES])
{
    if (!v->ready || !v->scope.visit || !revision || !page)
        return false;
    if (art_same_owner(&s->scope.owner, &v->scope.owner) && s->scope.visit >= v->scope.visit)
        return false;
    unsigned mask = 0;
    for (unsigned i = 0; i < PAGE_FIELDS; ++i) {
        if (schema[i] > POSITION)
            return false;
        if (schema[i])
            mask |= 1u << i;
    }
    if (!mask)
        return false;
    art_copy(&s->scope, &v->scope, sizeof s->scope);
    art_copy(s->schema, schema, PAGE_FIELDS);
    s->mask = mask;
    s->page = page;
    s->revision = revision;
    s->last_progress = now;
    s->floor = 0;
    s->seen = s->current = s->retry_due = false;
    s->active = true;
    s->used = 0;
    for (unsigned i = 0; i < PAGE_FIELDS; ++i)
        s->values[i].type = s->values[i].n = 0;
    return page_control(s, v, PAGE_OPEN, out);
}

/* Strict UTF-8. Reject control characters, surrogate encodings and overlong forms. */
static bool display_text(const uint8_t *p, unsigned n)
{
    while (n) {
        unsigned a = *p++;
        --n;
        if (a < 128) {
            if (a < 32 || a == 127)
                return false;
            continue;
        }
        if (a < 194 || a > 244)
            return false;
        unsigned tails = a < 224 ? 1 : a < 240 ? 2 : 3;
        if (n < tails || (a == 194 && *p < 160) || (a == 224 && *p < 160) || (a == 237 && *p >= 160) ||
            (a == 240 && *p < 144) || (a == 244 && *p >= 144))
            return false;
        n -= tails;
        while (tails--)
            if ((*p++ & 192) != 128)
                return false;
    }
    return true;
}

static bool legal(unsigned t, const uint8_t *p, unsigned n)
{
    switch (t) {
    case MISSING:
        return n == 0;
    case BOOLEAN:
        return n == 1 && p[0] <= 1;
    case NUMBER:
        return n == 2;
    case ENUMERATION:
        return n == 1;
    case TEMP:
        return n == 3 && (p[0] == 1 || p[0] == 2) && (int16_t)u16(p + 1) >= -9999 &&
               (int16_t)u16(p + 1) <= 9999;
    case TEXT:
        return n > 0 && n <= PAGE_VALUE && display_text(p, n);
    case POSITION:
        return n == 9 && p[8] <= 1 && art_u32(p) <= art_u32(p + 4);
    default:
        return false;
    }
}

static bool validate(const struct page_state *s)
{
    unsigned mask = 0;
    for (unsigned pos = 0; pos < s->total;) {
        if (s->total - pos < 3)
            return false;
        const uint8_t *p = s->staging + pos;
        unsigned slot = p[0], type = p[1], len = p[2];
        if (!slot || slot > PAGE_FIELDS || len > s->total - pos - 3)
            return false;
        unsigned bit = 1u << (slot - 1);
        if (!(s->mask & bit) || (mask & bit) || (type && type != s->schema[slot - 1]) ||
            !legal(type, p + 3, len))
            return false;
        mask |= bit;
        pos += 3 + len;
    }
    return mask && (s->pending_kind == PAGE_DELTA || mask == s->mask);
}

enum page_result page_receive(struct page_state *s, const struct art_view *v,
                              const struct art_scope *from, const uint8_t *p, unsigned n, uint32_t now)
{
    if (!valid_view(s, v) || from->visit != s->scope.visit ||
        !art_same_owner(&from->owner, &s->scope.owner) || n <= PAGE_HEADER || n > ART_CAP ||
        p[1] != s->page || art_u32(p + 6) != s->revision || art_u32(p + 10) != s->scope.visit ||
        (p[0] != PAGE_SNAPSHOT && p[0] != PAGE_DELTA))
        return IGNORED;
    unsigned kind = p[0], seq = art_u32(p + 2), off = u16(p + 14), total = u16(p + 16),
             count = n - PAGE_HEADER;
    if (!seq || total > PAGE_BODY || off >= total || count > total - off || seq < s->floor ||
        (s->seen && seq <= s->sequence))
        return IGNORED;
    if (s->used && seq < s->pending_sequence)
        return IGNORED;
    if (kind == PAGE_DELTA && (!s->current || seq != (unsigned)s->sequence + 1)) {
        s->floor = seq;
        s->current = false;
        s->used = 0;
        return NEED_SNAPSHOT;
    }
    if (!off) {
        s->used = 0;
        s->total = total;
        s->pending_kind = kind;
        s->pending_sequence = seq;
    }
    if (off != s->used || total != s->total || kind != s->pending_kind || seq != s->pending_sequence) {
        if (!s->retry_due)
            s->last_progress = now;
        s->retry_due = true;
        return IGNORED;
    }
    s->last_progress = now;
    art_copy(s->staging + off, p + PAGE_HEADER, count);
    s->used += count;
    if (s->used < total)
        return PARTIAL;
    s->used = 0;
    if (!validate(s)) {
        s->retry_due = true;
        return IGNORED;
    }
    /* The UI owner calls this serially and schedules a single redraw only on COMMITTED. */
    for (unsigned pos = 0; pos < total;) {
        const uint8_t *field = s->staging + pos;
        unsigned i = field[0] - 1;
        struct field_value *val = &s->values[i];
        val->type = field[1];
        val->n = field[2];
        art_copy(val->bytes, field + 3, val->n);
        if (val->type == POSITION)
            s->anchors[i] = now;
        pos += 3 + val->n;
    }
    s->retry_due = false;
    s->seen = s->current = true;
    s->sequence = seq;
    return COMMITTED;
}

bool page_position(const struct page_state *s, unsigned slot, uint32_t now, uint32_t *seconds)
{
    if (!s->active || !s->current || !slot || slot > PAGE_FIELDS)
        return false;
    const struct field_value *v = &s->values[slot - 1];
    if (v->type != POSITION)
        return false;
    uint32_t base = art_u32(v->bytes), duration = art_u32(v->bytes + 4);
    uint32_t elapsed = v->bytes[8] ? now - s->anchors[slot - 1] : 0;
    *seconds = elapsed > duration - base ? duration : base + elapsed;
    return true;
}
