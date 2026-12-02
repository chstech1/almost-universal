/* Model the register transport only. Both payload encoders use the SDK ABI. */
#include "page_port.h"
#include "ipc.h"

unsigned arm_stage(unsigned, const struct art_scope *, unsigned, const uint8_t *, unsigned);
bool arm_capture(unsigned, unsigned, const struct climate_session *, struct art_packet *);

static struct b05e_page_port port;
static struct transport_grant grant;
static struct art_packet packet;
static uint8_t wire[2][2][1024];
static unsigned n_sent, sent_length, sent_format;
static bool busy;
static ipc_tx_callback completion;

uint8_t *ipc_get_buffer_offset(uint8_t direction, uint8_t channel)
{
    return direction < 2 && channel < 2 ? wire[direction][channel] : 0;
}

uint8_t ipc_alloc_channel(uint16_t length)
{
    return busy || !length || length > 1023 ? 0xff : 1;
}

void ipc_free_channel(uint8_t channel) { (void)channel; }

void ipc_insert_msg(uint8_t channel, uint8_t format, uint16_t length, ipc_tx_callback callback)
{
    if (channel != 1 || completion)
        return;
    completion = callback;
    sent_length = length;
    sent_format = format;
    ++n_sent;
}

static bool read_send(unsigned kind, unsigned signal, uint32_t visit)
{
    if (!completion || sent_format != PAGE_SDK_APP_FORMAT ||
        !arm_capture(1, sent_length, &grant.owner, &packet) ||
        kind != packet.kind || packet.source.visit != visit ||
        (kind == PAGE_CONTROL ? packet.bytes[1] : packet.bytes[18]) != signal)
        return false;
    ipc_tx_callback done = completion;
    completion = 0;
    done(1);
    return true;
}

static bool deliver(const struct art_scope *scope, unsigned kind, const uint8_t *payload,
                    unsigned length, uint32_t now)
{
    unsigned n = arm_stage(0, scope, kind, payload, length);
    if (!n || !page_mailbox_dispatch(PAGE_SDK_APP_FORMAT, 0, n, &grant.owner, &packet))
        return false;
    /* Release the borrowed channel before the UI consumes the owned bytes. */
    uint8_t *buffer = wire[IPC_DIR_MCU2DSP][0];
    for (unsigned i = 0; i < n; ++i)
        buffer[i] = 0;
    return b05e_page_receive(&port, &packet, now);
}

static unsigned snapshot(uint8_t *out, unsigned page, uint32_t visit, unsigned sequence,
                         const uint8_t *fields, unsigned length)
{
    out[0] = PAGE_SNAPSHOT; out[1] = page;
    art_put32(out + 2, sequence);
    art_put32(out + 6, 17);
    art_put32(out + 10, visit);
    art_put32(out + 14, length << 16);
    art_copy(out + PAGE_HEADER, fields, length);
    return PAGE_HEADER + length;
}

static bool draw_media(void *context, const struct b05e_page_port *current, uint32_t now)
{
    uint32_t seconds;
    const uint8_t *title = context;
    const struct field_value *f = &current->page.values[1];
    return current->page.current && f->type == TEXT && f->n == 4 &&
           art_equal(f->bytes, title, 4) && page_position(&current->page, 4, now, &seconds) && seconds == 17;
}

#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)

int smoke_main(void)
{
    grant.owner.writer.principal = 28;
    grant.owner.writer.connection = 1;
    grant.owner.writer.generation = 2;
    grant.owner.dsp_boot = 3;
    grant.owner.nonce[0] = 4;
    grant.authenticated = grant.opted_in = grant.compatible = grant.awake = grant.page_data = grant.artwork = true;
    CHECK(!b05e_page_activate(&port, &grant));
    grant.reset_fenced = true;
    CHECK(b05e_page_activate(&port, &grant));
    const uint8_t room[] = {BOOLEAN, BOOLEAN, BOOLEAN, BOOLEAN, 0, 0, 0, 0};
    const uint8_t media[] = {ENUMERATION, TEXT, TEXT, POSITION, 0, 0, 0, 0};
    uint8_t buffer[ART_CAP] = {0};
    CHECK(b05e_page_open(&port, 17, 1, room, 0));
    busy = true;
    CHECK(!b05e_page_tick(&port, 10) && !n_sent);
    busy = false;
    CHECK(!b05e_page_tick(&port, 10) && read_send(PAGE_CONTROL, PAGE_OPEN, 1));
    CHECK(!b05e_page_tick(&port, 11) && n_sent == 1);
    const struct art_scope old = port.view.scope;
    const uint8_t power[] = {1, BOOLEAN, 1, 1, 2, BOOLEAN, 1, 0, 3, BOOLEAN, 1, 1, 4, BOOLEAN, 1, 0};
    unsigned length = snapshot(buffer, 1, 1, 1, power, sizeof power);
    CHECK(length == 34 && deliver(&old, PAGE_FRAME, buffer, length, 11));
    CHECK(port.page.values[0].bytes[0] && !port.page.values[1].bytes[0]);
    CHECK(port.page.values[2].bytes[0] && !port.page.values[3].bytes[0]);
    CHECK(!deliver(&old, PAGE_FRAME, buffer, length, 11));
    CHECK(b05e_page_gap(&port, &old) && !port.page.current);
    CHECK(!b05e_page_tick(&port, 12) && completion);
    b05e_page_back(&port);
    CHECK(b05e_page_open(&port, 17, 2, media, 12));
    CHECK(!b05e_page_tick(&port, 12) && n_sent == 2);
    CHECK(read_send(PAGE_CONTROL, PAGE_RESYNC, 1));
    CHECK(!b05e_page_tick(&port, 12) && read_send(PAGE_CONTROL, PAGE_CLOSE, 1));
    CHECK(!b05e_page_tick(&port, 12) && read_send(PAGE_CONTROL, PAGE_OPEN, 2));
    CHECK(!deliver(&old, PAGE_FRAME, buffer, length, 12));
    struct art_scope active = port.view.scope;
    const uint8_t media_fields[] = {1, ENUMERATION, 1, 1, 2, TEXT, 4, 'S','o','n','g',
        3, TEXT, 6, 'A','r','t','i','s','t', 4, POSITION, 9, 14,0,0,0, 60,0,0,0, 1};
    uint8_t title[] = {'S','o','n','g'};
    length = snapshot(buffer, 2, 2, 1, media_fields, sizeof media_fields);
    CHECK(deliver(&active, PAGE_FRAME, buffer, length, 12));
    CHECK(b05e_page_redraw(&port, &active, 15, draw_media, title));
    CHECK(!b05e_page_redraw(&port, &old, 15, draw_media, title));

    CHECK(b05e_page_request_art(&port, 244, 8));
    CHECK(!b05e_page_tick(&port, 15) && read_send(ART_STATUS, ART_REQUEST, 2));
    CHECK(!b05e_page_art_row(&port, 0, buffer));
    art_put32(buffer, 2);
    art_put32(buffer + 4, ART_PACKED_SIZE);
    art_put32(buffer + 8, 0xff446563); /* CRC of LE color 0x1234 and zero indices. */
    CHECK(!deliver(&active, ART_BEGIN, buffer, 12, 15));
    CHECK(!b05e_page_tick(&port, 15) && read_send(ART_STATUS, ART_PROGRESS, 2));
    unsigned records = 0;
    for (unsigned offset = 0; offset < ART_PACKED_SIZE;) {
        unsigned count = ART_PACKED_SIZE - offset;
        if (count > 236) count = 236;
        art_put32(buffer + 4, offset);
        for (unsigned i = 0; i < count; ++i)
            buffer[8+i] = !offset && i < 2 ? (i ? 0x12 : 0x34) : 0;
        CHECK(deliver(&active, ART_DATA, buffer, 8 + count, 15) == (offset+count == ART_PACKED_SIZE));
        offset += count;
        ++records;
        CHECK(!b05e_page_tick(&port, 15));
        if (offset % (236 * 8) == 0 || offset == ART_PACKED_SIZE)
            CHECK(read_send(ART_STATUS, offset == ART_PACKED_SIZE ? ART_DONE : ART_PROGRESS, 2));
    }
    CHECK(records == 53);
    for (unsigned row = 0; row < 128; ++row) {
        CHECK(b05e_page_art_row(&port, row, buffer));
        for (unsigned i = 0; i < 256; i += 2)
            CHECK(buffer[i] == 0x34 && buffer[i+1] == 0x12);
    }
    b05e_page_retire(&port, &grant.owner);
    CHECK(!b05e_page_art_row(&port, 0, buffer));
    CHECK(!b05e_page_redraw(&port, &active, 15, draw_media, title));
    CHECK(!b05e_page_activate(&port, &grant));
    page_mailbox_after_reset();  /* Fixture has drained both directions and all callbacks. */
    ++grant.owner.writer.generation;
    ++grant.owner.dsp_boot;
    ++grant.owner.nonce[0];
    CHECK(b05e_page_activate(&port, &grant));
    CHECK(b05e_page_open(&port, 17, 2, media, 20));
    CHECK(!b05e_page_tick(&port, 20) && read_send(PAGE_CONTROL, PAGE_OPEN, 1));
    CHECK(!b05e_page_gap(&port, &old) && !b05e_page_gap(&port, &active));
    length = snapshot(buffer, 2, 1, 1, media_fields, sizeof media_fields);
    CHECK(!deliver(&old, PAGE_FRAME, buffer, length, 20));
    b05e_page_retire(&port, &old.owner);
    CHECK(deliver(&port.view.scope, PAGE_FRAME, buffer, length, 20));
    CHECK(b05e_page_redraw(&port, &port.view.scope, 23, draw_media, title));
    return 0;
}

#ifdef NATIVE_TEST
int main(void) { return smoke_main(); }
#endif
