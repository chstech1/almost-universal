#include "bridge.h"

static void copy(void *destination, const void *source, unsigned n)
{
    for (unsigned i = 0; i < n; ++i)
        ((uint8_t *)destination)[i] = ((const uint8_t *)source)[i];
}

static bool same_nonce(const uint8_t *a, const uint8_t *b)
{
    for (unsigned i = 0; i < CL_NONCE; ++i)
        if (a[i] != b[i])
            return false;
    return true;
}

static bool same(const struct climate_session *a, const struct climate_session *b)
{
    return art_same_owner(a, b);
}

static bool allowed(const struct transport_grant *g)
{
    return g->opted_in && g->authenticated && g->compatible && g->awake && g->reset_fenced;
}

static void stop(struct bridge *b)
{
    b->on = b->control_pending = false;
    b->page_in.length = 0;
    b->count = b->head = 0;
    b->status_pending = false;
    b->first.message.length = b->second.message.length = 0;
#ifdef BRIDGE_OWNS_OUTBOX
    b->outbox.message.length = 0;
#endif
}

bool bridge_enable(struct bridge *b, const struct transport_grant *g)
{
    static const uint8_t zero[CL_NONCE];
    if (b->on || !allowed(g) || !g->owner.writer.principal || !g->owner.writer.generation ||
        !g->owner.dsp_boot || same_nonce(g->owner.nonce, zero) || same_nonce(g->owner.nonce, b->owner.nonce))
        return false;
    copy(&b->owner, &g->owner, sizeof b->owner);
    b->artwork = g->artwork;
    b->page_data = g->page_data;
    b->on = true;
    return true;
}

void bridge_retire(struct bridge *b, const struct climate_session *ending)
{
    if (b->on && same(&b->owner, ending))
        stop(b);
}

static bool current(struct bridge *b, const struct transport_grant *g)
{
    if (b->on && (!allowed(g) || b->artwork != g->artwork || b->page_data != g->page_data || !same(&b->owner, &g->owner)))
        stop(b);
    return b->on;
}

bool bridge_post(struct bridge *b, const struct transport_grant *g, enum endpoint side,
                 const struct climate_session *producer, const uint8_t target_nonce[CL_NONCE],
                 const struct piece *p)
{
    if (!current(b, g) || b->first.message.length || !producer || !same(producer, &b->owner) ||
        !target_nonce || !same_nonce(target_nonce, b->owner.nonce) ||
        !p || !p->visit || !p->length || p->offset >= p->total || p->length > p->total - p->offset)
        return false;
    bool supported = (side == FROM_HA && p->kind == READING &&
                      (p->total == CL_NONCE + 15 || p->total == CL_MAX_BODY)) ||
                     (side == FROM_DSP && ((p->kind == VIEW_OPEN && p->total == CL_OPEN_SIZE) ||
                                           (p->kind == APPLIED && p->total == CL_RECEIPT)));
    if (!supported)
        return false;
    copy(&b->first.owner, producer, sizeof b->first.owner);
    copy(&b->first.message, p, sizeof *p);
    return true;
}

static bool move(struct bridge *b, const struct transport_grant *g, struct queued_piece *from,
                 struct queued_piece *to)
{
    if (!current(b, g) || !from->message.length || to->message.length)
        return false;
    if (!same(&from->owner, &b->owner)) {
        from->message.length = 0;
        return false;
    }
    copy(to, from, sizeof *to);
    from->message.length = 0;
    return true;
}

bool bridge_forward(struct bridge *b, const struct transport_grant *g)
{
    return move(b, g, &b->first, &b->second);
}

#ifdef BRIDGE_OWNS_OUTBOX
bool bridge_stage(struct bridge *b, const struct transport_grant *g)
{
    return move(b, g, &b->second, &b->outbox);
}
#endif

bool bridge_send(struct bridge *b, const struct transport_grant *g, deliver_piece deliver, void *arg)
{
#ifdef BRIDGE_OWNS_OUTBOX
    struct queued_piece *next = &b->outbox;
#else
    struct queued_piece *next = &b->second;
#endif
    if (!current(b, g) || !next->message.length)
        return false;
    if (!same(&next->owner, &g->owner)) {
        next->message.length = 0;
        return false;
    }
    if (!deliver(arg, next))
        return false;
    next->message.length = 0;
    return true;
}

bool bridge_data_post(struct bridge *b, const struct transport_grant *g, enum endpoint side,
                     const struct climate_session *producer, const struct art_scope *source,
                     unsigned kind, const uint8_t *bytes, unsigned length)
{
    if (!current(b, g) || !producer || !source || !source->visit || !bytes ||
        !same(producer, &b->owner) || !same(&source->owner, &b->owner))
        return false;
    if (kind == PAGE_CONTROL) {
        if (!b->page_data || side != FROM_DSP || length != PAGE_CTRL_BYTES || b->control_pending)
            return false;
        copy(&b->control_owner, source, sizeof *source);
        copy(b->control, bytes, length);
        b->control_pending = true;
        return true;
    }
    if (kind == PAGE_FRAME) {
        struct art_packet *p = &b->page_in;
        if (!b->page_data || side != FROM_HA || length <= PAGE_HEADER || length > ART_CAP || p->length)
            return false;
        copy(&p->source, source, sizeof *source);
        copy(p->bytes, bytes, length);
        p->length = length;
        return true;
    }
    if (!b->artwork) return false;
    if (side == FROM_DSP) {
        if (kind != ART_STATUS || length != ART_STATUS_BYTES || b->status_pending) return false;
        copy(&b->status_owner, source, sizeof *source);
        copy(b->status_bytes, bytes, length);
        b->status_pending = true;
        return true;
    }
    if (side != FROM_HA || b->count == ART_WINDOW ||
        !((kind == ART_BEGIN && length == 12) ||
          (kind == ART_DATA && length > ART_HEADER && length <= ART_CAP))) return false;
    struct art_packet *p = &b->art_queue[(b->head + b->count) % ART_WINDOW];
    copy(&p->source, source, sizeof *source);
    p->kind = kind;
    p->length = length;
    copy(p->bytes, bytes, length);
    ++b->count;
    return true;
}

bool bridge_data_send(struct bridge *b, const struct transport_grant *g, enum endpoint from,
                     art_sink send, void *arg)
{
    if (!current(b, g) || !send) return false;
    if (from == FROM_DSP && b->control_pending) {
        if (!send(arg, &b->control_owner, PAGE_CONTROL, b->control, sizeof b->control)) return false;
        b->control_pending = false;
        return true;
    }
    struct art_packet *page = &b->page_in;
    if (from == FROM_HA && page->length) {
        if (!send(arg, &page->source, PAGE_FRAME, page->bytes, page->length)) return false;
        page->length = 0;
        return true;
    }
    if (!b->artwork) return false;
    if (from == FROM_DSP) {
        if (!b->status_pending) return false;
        bool valid = same(&b->status_owner.owner, &b->owner);
        if (valid && !send(arg, &b->status_owner, ART_STATUS, b->status_bytes, ART_STATUS_BYTES))
            return false;
        b->status_pending = false;
        return valid;
    }
    if (from != FROM_HA || !b->count) return false;
    const struct art_packet *p = &b->art_queue[b->head];
    bool valid = same(&p->source.owner, &b->owner);
    if (valid && !send(arg, &p->source, p->kind, p->bytes, p->length)) return false;
    b->head = (b->head + 1) % ART_WINDOW;
    --b->count;
    return valid;
}
