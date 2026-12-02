#include "climate.h"

static bool equal(const uint8_t *a, const uint8_t *b, unsigned n)
{
    for (unsigned i = 0; i < n; ++i)
        if (a[i] != b[i])
            return false;
    return true;
}

static void copy(uint8_t *out, const uint8_t *in, unsigned n)
{
    for (unsigned i = 0; i < n; ++i)
        out[i] = in[i];
}

static bool writer_eq(const struct climate_writer *a, const struct climate_writer *b)
{
    return a->principal == b->principal && a->connection == b->connection &&
           a->generation == b->generation;
}

static bool session_eq(const struct climate_session *a, const struct climate_session *b)
{
    return writer_eq(&a->writer, &b->writer) && a->dsp_boot == b->dsp_boot &&
           equal(a->nonce, b->nonce, CL_NONCE);
}

static bool enabled(const struct climate_context *c)
{
    return c->opt_in && c->verified_peer && c->compatible_awake_dsp && c->coherent_fence;
}

static void clear_slot(struct climate_relay *r, enum climate_phase next)
{
    for (unsigned i = 0; i < sizeof r->body; ++i)
        r->body[i] = 0;
    r->used = r->total = 0;
    r->phase = next;
}

bool climate_enable(struct climate_relay *r, const struct climate_context *c)
{
    static const uint8_t zero[CL_NONCE];
    if (r->phase != CL_OFF || !enabled(c) || !c->session.writer.principal ||
        !c->session.writer.generation || !c->session.dsp_boot ||
        equal(c->session.nonce, zero, CL_NONCE) || equal(r->session.nonce, c->session.nonce, CL_NONCE))
        return false;
    r->session = c->session;
    r->visit = r->ui_instance = 0;
    clear_slot(r, CL_IDLE);
    return true;
}

void climate_retire(struct climate_relay *r, const struct climate_session *source)
{
    if (r->phase != CL_OFF && session_eq(&r->session, source))
        clear_slot(r, CL_OFF);
}

bool climate_close(struct climate_relay *r, const struct climate_session *source, uint32_t visit)
{
    if (r->phase < CL_BIND_VIEW || visit != r->visit || !session_eq(&r->session, source))
        return false;
    clear_slot(r, CL_IDLE);
    return true;
}

void climate_tick(struct climate_relay *r, const struct climate_context *c)
{
    if (r->phase == CL_OFF)
        return;
    if (!enabled(c) || !session_eq(&r->session, &c->session)) {
        clear_slot(r, CL_OFF);
    } else if (r->phase >= CL_BIND_VIEW &&
               (r->ui_instance != c->ui_instance ||
                (r->phase != CL_BIND_VIEW && r->visit != c->granted_visit) ||
                (r->phase != CL_DONE && c->now_ms - r->opened_at >= CL_TIMEOUT_MS))) {
        clear_slot(r, CL_IDLE);
    }
}

uint32_t climate_open(struct climate_relay *r, const struct climate_context *c,
                      const struct climate_session *source, uint32_t instance)
{
    climate_tick(r, c);
    if (r->phase != CL_IDLE || !session_eq(source, &r->session) || !instance ||
        instance != c->ui_instance || instance <= r->ui_instance || c->granted_visit ||
        r->visit == UINT32_MAX)
        return 0;
    r->ui_instance = instance;
    r->opened_at = c->now_ms;
    r->phase = CL_BIND_VIEW;
    return ++r->visit;
}

bool climate_ready(struct climate_relay *r, const struct climate_context *c,
                   const struct climate_session *source, uint32_t visit, uint8_t open[CL_OPEN_SIZE])
{
    static const uint8_t prefix[] = {0x7e, 0, 0, 0, 'U', 'R', 1, 0x20, 4, 0};
    climate_tick(r, c);
    if (r->phase != CL_BIND_VIEW || !session_eq(source, &r->session) || visit != r->visit ||
        c->granted_visit != visit)
        return false;
    copy(open, prefix, sizeof prefix);
    for (unsigned i = 0; i < 4; ++i)
        open[10 + i] = (uint8_t)(visit >> (8 * i));
    r->phase = CL_READING;
    return true;
}

static bool bounds(unsigned offset, unsigned total, unsigned length)
{
    return (total == CL_NONCE + 15 || total == CL_NONCE + 18) && length && offset < total &&
           length <= total - offset;
}

bool climate_capture(struct climate_relay *r, const struct climate_context *c,
                     const struct climate_writer *writer, bool verified,
                     const uint8_t target_nonce[CL_NONCE], uint32_t target_visit, unsigned offset,
                     unsigned total, const uint8_t *data, unsigned length, struct climate_fragment *out)
{
    climate_tick(r, c);
    if (r->phase != CL_READING || !verified || !writer_eq(writer, &r->session.writer) ||
        !bounds(offset, total, length) || target_visit != r->visit ||
        !equal(target_nonce, r->session.nonce, CL_NONCE))
        return false;
    out->session = r->session;
    out->visit = r->visit;
    out->offset = (uint8_t)offset;
    out->length = (uint8_t)length;
    out->total = (uint8_t)total;
    copy(out->bytes, data, length);
    return true;
}

static bool valid_snapshot(const struct climate_relay *r)
{
    static const uint8_t head[] = {'U', 'R', 1, 0x21, 4, 1};
    const uint8_t *p = r->body + CL_NONCE;
    if (!equal(r->body, r->session.nonce, CL_NONCE) || !equal(p, head, sizeof head) || p[10] || p[11] ||
        p[12] != 1)
        return false;
    for (unsigned i = 0; i < 4; ++i)
        if (p[6 + i] != (uint8_t)(r->visit >> (8 * i)))
            return false;
    if (r->total == CL_NONCE + 15)
        return !p[13] && !p[14];
    int n = p[16] | ((int)p[17] << 8);
    if (n >= 32768)
        n -= 65536;
    return p[13] == 4 && p[14] == 3 && (p[15] == 1 || p[15] == 2) && n >= -9999 && n <= 9999;
}

enum climate_admission climate_consume(struct climate_relay *r, const struct climate_context *c,
                                       const struct climate_fragment *f)
{
    climate_tick(r, c);
    if (r->phase != CL_READING || !session_eq(&f->session, &r->session) || f->visit != r->visit)
        return CL_REJECT;
    if (!bounds(f->offset, f->total, f->length) || f->offset != r->used ||
        (r->used && r->total != f->total)) {
        clear_slot(r, CL_IDLE);
        return CL_REJECT;
    }
    r->total = f->total;
    copy(r->body + r->used, f->bytes, f->length);
    r->used += f->length;
    if (r->used < r->total)
        return CL_PARTIAL;
    if (!valid_snapshot(r)) {
        clear_slot(r, CL_IDLE);
        return CL_REJECT;
    }
    r->phase = CL_ADMITTED;
    return CL_COMPLETE;
}

bool climate_deliver(struct climate_relay *r, const struct climate_context *c, climate_send_fn send,
                     void *arg)
{
    climate_tick(r, c);
    if (r->phase != CL_ADMITTED)
        return false;
    if (!send(arg, &r->session, r->visit, r->body + CL_NONCE, r->total - CL_NONCE)) {
        clear_slot(r, CL_IDLE);
        return false;
    }
    r->phase = CL_SENT;
    return true;
}

bool climate_applied(struct climate_relay *r, const struct climate_context *c,
                     const struct climate_session *source, const uint8_t *receipt, unsigned length,
                     uint8_t forward[CL_RECEIPT])
{
    climate_tick(r, c);
    if (r->phase != CL_SENT || !session_eq(source, &r->session) || length != CL_RECEIPT)
        return false;
    const uint8_t *p = r->body + CL_NONCE;
    bool value = r->total == CL_NONCE + 18;
    /* nonce, LE visit and sequence, availability, unit and LE signed tenths */
    if (!equal(receipt, r->session.nonce, CL_NONCE) || !equal(receipt + 16, p + 6, 6) ||
        receipt[22] != (uint8_t)value || receipt[23] != (value ? p[15] : 0) ||
        receipt[24] != (value ? p[16] : 0) || receipt[25] != (value ? p[17] : 0))
        return false;
    copy(forward, receipt, length);
    clear_slot(r, CL_DONE);
    return true;
}
