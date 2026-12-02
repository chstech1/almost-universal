#ifndef WINDOWED_ART_H
#define WINDOWED_ART_H
#include "climate.h"

enum { ART_CAP = 256, ART_HEADER = 8, ART_WINDOW = 8, ART_STATUS_BYTES = 20,
       ART_PACKED_SIZE = 12416, ART_RGB_SIZE = 32768, ART_MAX_OBJECT = 102400 };
enum art_kind { ART_BEGIN = 1, ART_DATA, ART_STATUS };
enum art_format { ART_PACKED6 = 1, ART_RGB565, ART_BYTES };
enum art_phase { ART_CLOSED, ART_REQUEST, ART_PROGRESS, ART_DONE, ART_FAILED };

/* Immutable, trusted metadata supplied by the two transport endpoints. Each record
 * must arrive on its original activated stream. None of this is a wire struct. */
struct art_scope { struct climate_session owner; uint32_t visit; };
struct art_packet {
    struct art_scope source;
    uint16_t length;
    uint8_t kind, bytes[ART_CAP];
};
typedef bool (*art_sink)(void *, const struct art_scope *, unsigned kind,
                         const uint8_t *, unsigned length);

static inline void art_copy(void *out, const void *in, unsigned n)
{
    uint8_t *dst = out;
    const uint8_t *src = in;
    while (n--) *dst++ = *src++;
}
static inline bool art_equal(const uint8_t *a, const uint8_t *b, unsigned n)
{
    while (n--) if (*a++ != *b++) return false;
    return true;
}
static inline bool art_same_owner(const struct climate_session *a, const struct climate_session *b)
{
    return a->writer.principal == b->writer.principal && a->writer.generation == b->writer.generation &&
           a->writer.connection == b->writer.connection && a->dsp_boot == b->dsp_boot &&
           art_equal(a->nonce, b->nonce, CL_NONCE);
}
static inline uint32_t art_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1]<<8 | (uint32_t)p[2]<<16 | (uint32_t)p[3]<<24;
}
static inline void art_put32(uint8_t *p, uint32_t v)
{
    for (unsigned i = 0; i < 4; ++i) { *p++ = (uint8_t)v; v >>= 8; }
}

struct art_view { struct art_scope scope; bool ready; };
struct art_receiver {
    struct art_scope source;
    uint8_t *stage;
    uint32_t transfer, size, next, limit, expected_crc, crc;
    uint16_t cap;
    uint8_t window, phase, format;
};
/* On a serialized DSP UI task. stage must remain exclusive through completion.
 * ready certifies enrolled session, negotiated capability, awake display & ordered
 * cancellation. publish must conditionally commit the verified asset on this view. */
typedef bool (*art_publish)(void *, const struct art_view *, unsigned format,
                            const uint8_t *, uint32_t);
bool art_open(struct art_receiver *, const struct art_view *, uint32_t transfer, unsigned format,
              uint32_t size, uint8_t *stage, uint32_t capacity, unsigned cap, unsigned window);
void art_close(struct art_receiver *, const struct art_scope *ending);
bool art_set_window(struct art_receiver *, const struct art_view *, unsigned window);
bool art_status(struct art_receiver *, const struct art_view *, uint8_t out[ART_STATUS_BYTES]);
/* true requests a cumulative status; unchanged status can safely be resent. */
bool art_receive(struct art_receiver *, const struct art_view *, const struct art_scope *,
                 unsigned kind, const uint8_t *, unsigned length, art_publish, void *);
bool art_row(unsigned format, const uint8_t *image, uint32_t size, unsigned row, uint8_t rgb565[256]);
#endif
