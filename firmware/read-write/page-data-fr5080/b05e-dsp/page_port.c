#include "page_port.h"

static bool visible(const struct b05e_page_port *p, const struct art_scope *s)
{
    return p->view.ready && p->page.active && s && s->visit == p->view.scope.visit &&
           art_same_owner(&s->owner, &p->view.scope.owner);
}

bool b05e_page_activate(struct b05e_page_port *p, const struct transport_grant *grant)
{
    static const uint8_t zero[CL_NONCE];
    if (!grant || p->view.ready || !grant->authenticated || !grant->opted_in ||
        !grant->compatible || !grant->awake || !grant->reset_fenced || !grant->page_data ||
        !grant->owner.writer.principal || !grant->owner.writer.generation || !grant->owner.dsp_boot ||
        art_equal(grant->owner.nonce, zero, CL_NONCE) ||
        art_equal(grant->owner.nonce, p->view.scope.owner.nonce, CL_NONCE))
        return false;
    art_copy(&p->view.scope.owner, &grant->owner, sizeof grant->owner);
    p->view.scope.visit = 0;
    p->artwork = grant->artwork;
    p->view.ready = true;
    return true;
}

void b05e_page_back(struct b05e_page_port *p)
{
    if (p->announced && page_control(&p->page, &p->view, PAGE_CLOSE, p->close_record)) {
        art_copy(&p->closing, &p->view.scope, sizeof p->closing);
        p->close_pending = true;
    }
    page_leave(&p->page);
    art_close(&p->art, &p->view.scope);
    p->announced = p->resync = p->status_pending = false;
}

void b05e_page_retire(struct b05e_page_port *p, const struct climate_session *owner)
{
    if (!p->view.ready || !owner || !art_same_owner(owner, &p->view.scope.owner))
        return;
    p->view.ready = false;
    b05e_page_back(p);
    p->close_pending = false;
}

bool b05e_page_open(struct b05e_page_port *p, uint32_t revision, uint8_t page,
                   const uint8_t schema[PAGE_FIELDS], uint32_t now)
{
    if (!p->view.ready || !revision || !page || !schema || p->view.scope.visit == UINT32_MAX)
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
    b05e_page_back(p);
    ++p->view.scope.visit;
    uint8_t control[PAGE_CTRL_BYTES];
    return page_open(&p->page, &p->view, revision, page, schema, now, control);
}

bool b05e_page_request_art(struct b05e_page_port *p, unsigned cap, unsigned window)
{
    if (!p->artwork || !visible(p, &p->view.scope) || !window ||
        !art_open(&p->art, &p->view, p->view.scope.visit, ART_PACKED6, ART_PACKED_SIZE,
                  p->image, sizeof p->image, cap, window))
        return false;
    p->status_pending = true;
    return true;
}

static bool retain_art(void *side, const struct art_view *v, unsigned format,
                       const uint8_t *pixels, uint32_t size)
{
    const struct b05e_page_port *p = side;
    return visible(p, &v->scope) && format == ART_PACKED6 && pixels == p->image && size == sizeof p->image;
}

bool b05e_page_receive(struct b05e_page_port *p, const struct art_packet *packet, uint32_t now)
{
    if (!p->announced || !packet || !visible(p, &packet->source))
        return false;
    if (packet->kind == PAGE_FRAME) {
        enum page_result changed = page_receive(&p->page, &p->view, &packet->source,
                                                 packet->bytes, packet->length, now);
        if (changed == NEED_SNAPSHOT)
            p->resync = true;
        if (changed == COMMITTED)
            p->resync = false;
        return changed == COMMITTED || changed == NEED_SNAPSHOT;
    }
    bool was_done = p->art.phase == ART_DONE;
    if (art_receive(&p->art, &p->view, &packet->source, packet->kind, packet->bytes,
                    packet->length, retain_art, p))
        p->status_pending = true;
    return !was_done && p->art.phase == ART_DONE;
}

bool b05e_page_gap(struct b05e_page_port *p, const struct art_scope *scope)
{
    if (!p->announced || !visible(p, scope))
        return false;
    uint8_t control[PAGE_CTRL_BYTES];
    p->resync = page_control(&p->page, &p->view, PAGE_RESYNC, control);
    if (p->art.phase != ART_CLOSED)
        p->status_pending = true;
    return p->resync;
}

bool b05e_page_tick(struct b05e_page_port *p, uint32_t now)
{
    if (!p->view.ready)
        return false;
    if (p->close_pending) {
        p->close_pending = !page_mailbox_send(0, &p->closing, PAGE_CONTROL, p->close_record, PAGE_CTRL_BYTES);
        return false;
    }
    if (!p->page.active)
        return false;
    uint8_t control[PAGE_CTRL_BYTES];
    if (!p->announced) {
        p->announced = page_control(&p->page, &p->view, PAGE_OPEN, control) &&
            page_mailbox_send(0, &p->view.scope, PAGE_CONTROL, control, sizeof control);
        if (p->announced)
            p->page.last_progress = now;
        return false;
    }
    bool had_value = p->page.current;
    if (page_tick(&p->page, &p->view, now, control))
        p->resync = true;
    if (p->resync) {
        if (page_control(&p->page, &p->view, PAGE_RESYNC, control) &&
            page_mailbox_send(0, &p->view.scope, PAGE_CONTROL, control, sizeof control)) {
            p->resync = false;
            p->page.last_progress = now;
        }
    } else if (p->status_pending) {
        uint8_t status[ART_STATUS_BYTES];
        if (!art_status(&p->art, &p->view, status) ||
            page_mailbox_send(0, &p->view.scope, ART_STATUS, status, sizeof status))
            p->status_pending = false;
    }
    return had_value && !p->page.current;
}

bool b05e_page_redraw(const struct b05e_page_port *p, const struct art_scope *scope,
                     uint32_t now, b05e_draw draw, void *context)
{
    return visible(p, scope) && draw && draw(context, p, now);
}

bool b05e_page_art_row(const struct b05e_page_port *p, unsigned row, uint8_t out[256])
{
    return out && p->art.phase == ART_DONE && visible(p, &p->art.source) &&
           art_row(ART_PACKED6, p->image, sizeof p->image, row, out);
}
