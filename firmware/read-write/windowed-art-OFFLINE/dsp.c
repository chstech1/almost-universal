#include "art.h"

static void retire(struct art_receiver *r)
{
    r->phase = ART_CLOSED;
    r->stage = 0;
}

void art_close(struct art_receiver *r, const struct art_scope *s)
{
    if (s && s->visit == r->source.visit && art_same_owner(&r->source.owner, &s->owner))
        retire(r);
}

static bool live(struct art_receiver *r, const struct art_view *v)
{
    if (r->phase == ART_CLOSED) return false;
    if (!v || !v->ready || v->scope.visit != r->source.visit ||
        !art_same_owner(&r->source.owner, &v->scope.owner)) {
        retire(r);
        return false;
    }
    return true;
}

bool art_open(struct art_receiver *r, const struct art_view *v, uint32_t id, unsigned fmt,
              uint32_t size, uint8_t *stage, uint32_t capacity, unsigned cap, unsigned window)
{
    static const uint8_t zero[CL_NONCE];
    if (!v || !v->ready || !v->scope.visit || !id || !stage || !size || size > capacity ||
        size > ART_MAX_OBJECT || cap < 20 || cap > ART_CAP || window > ART_WINDOW ||
        !((fmt == ART_PACKED6 && size == ART_PACKED_SIZE) ||
          (fmt == ART_RGB565 && size == ART_RGB_SIZE) || fmt == ART_BYTES)) return false;
    const struct climate_session *s = &v->scope.owner;
    if (!s->writer.principal || !s->writer.generation || !s->dsp_boot ||
        art_equal(s->nonce, zero, CL_NONCE) || r->phase != ART_CLOSED) return false;
    if (art_equal(r->source.owner.nonce, s->nonce, CL_NONCE) &&
        (!art_same_owner(&r->source.owner, s) || id <= r->transfer)) return false;
    art_copy(&r->source, &v->scope, sizeof r->source);
    r->transfer = id;
    r->cap = cap;
    r->window = window;
    r->format = fmt;
    r->size = size;
    r->stage = stage;
    r->next = r->limit = 0;
    r->crc = UINT32_MAX;
    r->phase = ART_REQUEST;
    return true;
}

static void issue_credit(struct art_receiver *r)
{
    uint32_t limit = r->next;
    for (unsigned i = 0; i < r->window; ++i) limit += r->cap - ART_HEADER;
    r->limit = limit < r->size ? limit : r->size;
}

bool art_set_window(struct art_receiver *r, const struct art_view *v, unsigned window)
{
    if (window > ART_WINDOW || !live(r, v) || r->phase > ART_PROGRESS) return false;
    r->window = window;
    /* Previously issued credit stays valid. Resume a paused transfer immediately. */
    if (r->phase == ART_PROGRESS && r->next == r->limit) issue_credit(r);
    return true;
}

bool art_status(struct art_receiver *r, const struct art_view *v, uint8_t out[ART_STATUS_BYTES])
{
    if (!out || !live(r, v)) return false;
    art_put32(out, r->transfer);
    art_put32(out + 4, r->next);
    art_put32(out + 8, r->limit);
    art_put32(out + 12, r->size);
    out[16] = (uint8_t)r->cap;
    out[17] = r->cap >> 8;
    out[18] = r->phase;
    out[19] = (r->format << 4) | r->window;
    return true;
}

static uint32_t crc_bytes(uint32_t crc, const uint8_t *bytes, unsigned n)
{
    while (n--) {
        crc ^= *bytes++;
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320u : 0);
    }
    return crc;
}

static bool fail(struct art_receiver *r)
{
    r->phase = ART_FAILED;
    r->limit = r->next;
    return true;
}

bool art_receive(struct art_receiver *r, const struct art_view *v, const struct art_scope *source,
                 unsigned kind, const uint8_t *p, unsigned n, art_publish publish, void *arg)
{
    if (!live(r, v) || !source || source->visit != r->source.visit ||
        !art_same_owner(&source->owner, &r->source.owner) || !p || n < ART_HEADER ||
        n > r->cap || art_u32(p) != r->transfer) return false;
    uint32_t offset = art_u32(p + 4);
    if (kind == ART_BEGIN && n == 12) {
        if (offset != r->size) return false;
        uint32_t checksum = art_u32(p + 8);
        if (r->phase == ART_REQUEST) {
            r->expected_crc = checksum;
            r->phase = ART_PROGRESS;
            issue_credit(r);
        }
        /* A repeated matching BEGIN recovers even a lost final ACK. */
        return checksum == r->expected_crc;
    }
    if (kind != ART_DATA || n <= ART_HEADER || r->phase == ART_REQUEST) return false;
    if (r->phase != ART_PROGRESS) return true;
    unsigned count = n - ART_HEADER;
    if (offset > r->next || offset >= r->size) return true;
    uint32_t remaining = r->size - offset;
    unsigned payload = r->cap - ART_HEADER;
    if (count != (remaining < payload ? remaining : payload)) return true;
    if (offset < r->next) {
        if (count <= r->next - offset && !art_equal(r->stage + offset, p + ART_HEADER, count))
            return fail(r);
        return true;
    }
    if (count > r->limit - r->next) return true;
    art_copy(r->stage + offset, p + ART_HEADER, count);
    r->crc = crc_bytes(r->crc, r->stage + offset, count);
    r->next += count;
    if (r->next == r->size) {
        if (~r->crc != r->expected_crc || !publish ||
            !publish(arg, v, r->format, r->stage, r->size)) return fail(r);
        if (!live(r, v)) return false;
        r->phase = ART_DONE;
        return true;
    }
    if (r->next != r->limit) return false;
    issue_credit(r);
    return true;
}

bool art_row(unsigned fmt, const uint8_t *image, uint32_t size, unsigned row, uint8_t out[256])
{
    if (!image || !out || row >= 128) return false;
    if (fmt == ART_RGB565 && size == ART_RGB_SIZE) {
        art_copy(out, image + (row << 8), 256);
        return true;
    }
    if (fmt != ART_PACKED6 || size != ART_PACKED_SIZE) return false;
    const uint8_t *in = image + 128 + (row << 6) + (row << 5);
    for (unsigned group = 0; group < 32; ++group) {
        uint32_t indices = (uint32_t)in[0]<<16 | (uint32_t)in[1]<<8 | in[2];
        in += 3;
        for (int shift = 18; shift >= 0; shift -= 6) {
            const uint8_t *color = image + (((indices >> shift) & 63) << 1);
            *out++ = color[0];
            *out++ = color[1];
        }
    }
    return true;
}
