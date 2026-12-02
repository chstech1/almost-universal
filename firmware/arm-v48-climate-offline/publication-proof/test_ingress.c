/* Cortex-M3 fixture using the public SDK type. There is no registered service. */
#include "../climate.h"
#include <stddef.h>

#include "observation.h"

_Static_assert(sizeof(struct climate_relay) == 84 && sizeof(struct climate_fragment) == 76,
               "Use the original Cortex-M3 relay ABI");

static bool capture(struct climate_relay *r, const struct climate_context *c,
                    const struct observed_write *event, const struct climate_writer *verified_producer,
                    const uint8_t nonce[CL_NONCE], struct climate_fragment *posted)
{
    if (!verified_producer || event->index != verified_producer->connection)
        return false;
    return climate_capture(r, c, verified_producer, true, nonce, 1, 0, 31, event->bytes, event->length,
                           posted);
}

static bool open_one(struct climate_relay *r, struct climate_context *c)
{
    uint8_t open[CL_OPEN_SIZE];
    c->granted_visit = 0;
    if (!climate_enable(r, c) || climate_open(r, c, &c->session, c->ui_instance) != 1)
        return false;
    c->granted_visit = 1;
    return climate_ready(r, c, &c->session, 1, open);
}

/* All trust and view inputs here belong to the synthetic platform. */
#define CHECK(expr)                                                                                    \
    do {                                                                                               \
        if (!(expr))                                                                                   \
            return __LINE__;                                                                           \
    } while (0)
int smoke_main(void)
{
    static struct climate_relay r = {0};
    static struct climate_context c = {.session = {.writer = {17, 11, 2}, .dsp_boot = 1, .nonce = {1}},
                                       .opt_in = true,
                                       .verified_peer = true,
                                       .compatible_awake_dsp = true,
                                       .coherent_fence = true,
                                       .ui_instance = 1};
    static struct climate_fragment posted, delivered;
    uint8_t data[31] = {1}; /* nonce + one existing unavailable snapshot */
    uint8_t logical[15] = {'U', 'R', 1, 0x21, 4, 1, 1, 0, 0, 0, 0, 0, 1, 0, 0};
    for (unsigned i = 0; i < 15; ++i)
        data[16 + i] = logical[i];
    struct observed_write event;
    sdk_write_observation(2, data, sizeof data, &event);
    CHECK(open_one(&r, &c));
    struct climate_writer first = c.session.writer;
    CHECK(!capture(&r, &c, &event, NULL, c.session.nonce, &posted));
    struct climate_writer other = first;
    other.principal++;
    CHECK(!capture(&r, &c, &event, &other, c.session.nonce, &posted));
    sdk_write_observation(3, data, sizeof data, &event);
    CHECK(!capture(&r, &c, &event, &first, c.session.nonce, &posted));
    sdk_write_observation(2, data, sizeof data, &event);
    CHECK(capture(&r, &c, &event, &first, c.session.nonce, &posted));
    /* Simulate the second queue's owned byte copy, independent of compiler runtime. */
    for (unsigned i = 0; i < sizeof delivered; ++i)
        ((volatile unsigned char *)&delivered)[i] = ((const unsigned char *)&posted)[i];
    posted.bytes[0] = 0;
    data[0] = 99;
    CHECK(delivered.bytes[0] == 1 && delivered.session.writer.generation == 11);
    CHECK(climate_consume(&r, &c, &delivered) == CL_COMPLETE);
    climate_retire(&r, &c.session);
    c.session.writer.generation++;
    c.session.nonce[0] = 2;
    data[0] = 2;
    CHECK(open_one(&r, &c)); /* same callback index, same numeric visit */
    CHECK(!capture(&r, &c, &event, &first, c.session.nonce, &posted));
    CHECK(climate_consume(&r, &c, &delivered) == CL_REJECT);
    CHECK(capture(&r, &c, &event, &c.session.writer, c.session.nonce, &posted));
    CHECK(climate_consume(&r, &c, &posted) == CL_COMPLETE);
    return 0;
}
