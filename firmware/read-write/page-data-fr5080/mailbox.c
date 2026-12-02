#include "mailbox.h"

#ifdef PAGE_DSP
#include "ipc.h"
#define TX_DIRECTION IPC_DIR_DSP2MCU
#define RX_DIRECTION IPC_DIR_MCU2DSP
#define TX_FROM_DSP true
#else
#include "driver_ipc.h"
#define TX_DIRECTION IPC_DIR_MCU2DSP
#define RX_DIRECTION IPC_DIR_DSP2MCU
#define TX_FROM_DSP false
#endif

/* The SDK allocates channel 1 before 0 and its IRQ services 0 before 1.
 * Only the ordered application task submits. The completion ISR releases
 * this direction after the peer has acknowledged the previous record. */
static volatile bool in_flight;
static void completed(uint8_t channel)
{
    (void)channel;
    in_flight = false;
}

void page_mailbox_after_reset(void)
{
    in_flight = false;
}

/* The paired components bind each queued record to its original activation.
 * Integers are LE. C struct padding and pointers never enter exchange RAM. */
enum {
    VERSION = 0, KIND = 1, PRINCIPAL = 2, GENERATION = 6, CONNECTION = 10,
    BOOT = 12, NONCE = 16, VISIT = NONCE + CL_NONCE, HEADER = VISIT + 4,
    PAYLOAD_CHANNELS = 2
};
_Static_assert(HEADER + ART_CAP <= 1023, "record must fit an SDK payload channel");

static bool permitted(bool from_dsp, unsigned kind, unsigned length)
{
    if (from_dsp)
        return (kind == PAGE_CONTROL && length == PAGE_CTRL_BYTES) ||
               (kind == ART_STATUS && length == ART_STATUS_BYTES);
    return (kind == PAGE_FRAME && length > PAGE_HEADER && length <= ART_CAP) ||
           (kind == ART_BEGIN && length == 12) ||
           (kind == ART_DATA && length > ART_HEADER && length <= ART_CAP);
}

unsigned page_mailbox_stage(unsigned channel, const struct art_scope *source,
                            unsigned kind, const uint8_t *payload, unsigned length)
{
    if (channel >= PAYLOAD_CHANNELS || !source || !source->visit || !payload ||
        !permitted(TX_FROM_DSP, kind, length))
        return 0;
    uint8_t *wire = ipc_get_buffer_offset(TX_DIRECTION, channel);
    if (!wire) return 0;
    const struct climate_session *owner = &source->owner;
    wire[VERSION] = 2;
    wire[KIND] = kind;
    art_put32(wire + PRINCIPAL, owner->writer.principal);
    art_put32(wire + GENERATION, owner->writer.generation);
    wire[CONNECTION] = owner->writer.connection;
    wire[CONNECTION+1] = owner->writer.connection >> 8;
    art_put32(wire + BOOT, owner->dsp_boot);
    art_copy(wire + NONCE, owner->nonce, CL_NONCE);
    art_put32(wire + VISIT, source->visit);
    art_copy(wire + HEADER, payload, length);
    return HEADER + length;
}

bool page_mailbox_capture(unsigned channel, unsigned length, const struct climate_session *active,
                          struct art_packet *copy)
{
    if (channel >= PAYLOAD_CHANNELS || length <= HEADER || length > HEADER + ART_CAP ||
        !active || !active->writer.principal || !active->writer.generation || !active->dsp_boot || !copy)
        return false;
    const uint8_t *wire = ipc_get_buffer_offset(RX_DIRECTION, channel);
    unsigned payload = length - HEADER;
    if (!wire || wire[VERSION] != 2 || !permitted(!TX_FROM_DSP, wire[KIND], payload) ||
        art_u32(wire + PRINCIPAL) != active->writer.principal ||
        art_u32(wire + GENERATION) != active->writer.generation ||
        (wire[CONNECTION] | (unsigned)wire[CONNECTION+1] << 8) != active->writer.connection ||
        art_u32(wire + BOOT) != active->dsp_boot || !art_equal(wire + NONCE, active->nonce, CL_NONCE))
        return false;
    uint32_t visit = art_u32(wire + VISIT);
    if (!visit) return false;
    art_copy(&copy->source.owner, active, sizeof *active);
    copy->source.visit = visit;
    copy->kind = wire[KIND];
    copy->length = payload;
    art_copy(copy->bytes, wire + HEADER, payload);
    return true;
}

bool page_mailbox_send(void *unused, const struct art_scope *source, unsigned kind,
                       const uint8_t *payload, unsigned length)
{
    (void)unused;
    if (in_flight || !source || !source->visit || !payload || !permitted(TX_FROM_DSP,kind,length))
        return false;
    uint8_t channel = ipc_alloc_channel(HEADER+length);
    if (channel == 0xff) return false;
    unsigned bytes = page_mailbox_stage(channel,source,kind,payload,length);
    if (!bytes) {
        ipc_free_channel(channel);
        return false;
    }
    in_flight = true;
    ipc_insert_msg(channel,PAGE_SDK_APP_FORMAT,bytes,completed);
    return true;
}

bool page_mailbox_dispatch(unsigned format, unsigned channel, unsigned length,
                           const struct climate_session *active, struct art_packet *copy)
{
    return format == PAGE_SDK_APP_FORMAT && page_mailbox_capture(channel,length,active,copy);
}
