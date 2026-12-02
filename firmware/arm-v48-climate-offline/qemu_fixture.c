/* Cortex-M3 semihosted lab adapter. All control opcodes below are simulator inputs. */
#include "climate.h"

static int semihost(int op, const void *arg)
{
    register int r0 __asm__("r0") = op;
    register const void *r1 __asm__("r1") = arg;
    __asm__ volatile("bkpt 0xab" : "+r"(r0) : "r"(r1) : "memory");
    return r0;
}

static struct climate_relay relay;
static struct climate_context current;
static struct climate_fragment fragments[2];
static bool occupied[2];
static struct climate_session old;
static uint8_t reply[40];
static bool writable = true;

static uint32_t le32(const uint8_t *b)
{
    return b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
}

static bool ipc_send(void *unused, const struct climate_session *owner, uint32_t visit,
                     const uint8_t *logical, unsigned n)
{
    (void)unused;
    if (!writable || !current.compatible_awake_dsp || !current.coherent_fence ||
        visit != current.granted_visit || owner->dsp_boot != current.session.dsp_boot)
        return false;
    for (unsigned i = 0; i < n; ++i)
        reply[4 + i] = logical[i];
    reply[2] = (uint8_t)n;
    return true;
}

/* Fixed 96-byte input and 40-byte result, independent of target struct packing. */
static unsigned dispatch(const uint8_t *in)
{
    unsigned slot = in[1] & 1;
    const struct climate_session *source = in[2] ? &old : &current.session;
    struct climate_writer writer = current.session.writer;
    switch (in[0]) {
    case 'E':
        return climate_enable(&relay, &current);
    case 'S': /* Trusted adapter's active generation, DSP boot, nonce and capability flags. */
        current.session.writer.principal = in[1];
        current.session.writer.connection = in[2];
        current.session.writer.generation = le32(in + 4);
        current.session.dsp_boot = le32(in + 8);
        for (unsigned i = 0; i < CL_NONCE; ++i)
            current.session.nonce[i] = in[12 + i];
        current.opt_in = in[3] & 1;
        current.verified_peer = in[3] & 2;
        current.compatible_awake_dsp = in[3] & 4;
        current.coherent_fence = in[3] & 8;
        climate_tick(&relay, &current);
        return 1;
    case 'V':
        current.ui_instance = le32(in + 4);
        current.granted_visit = le32(in + 8);
        climate_tick(&relay, &current);
        return 1;
    case 'T':
        current.now_ms = le32(in + 4);
        climate_tick(&relay, &current);
        return 1;
    case 'Y':
        old = current.session;
        return 1;
    case 'R':
        climate_retire(&relay, source);
        return 1;
    case 'X':
        return climate_close(&relay, source, le32(in + 4));
    case 'O': {
        uint32_t visit = climate_open(&relay, &current, source, le32(in + 4));
        for (unsigned i = 0; i < 4; ++i)
            reply[4 + i] = (uint8_t)(visit >> (8 * i));
        reply[2] = 4;
        return visit != 0;
    }
    case 'H':
        if (!climate_ready(&relay, &current, source, le32(in + 4), reply + 4))
            return 0;
        reply[2] = CL_OPEN_SIZE;
        return 1;
    case 'F': /* Source facts below stand in for the stack-owned ingress record. */
        if (occupied[slot])
            return 0;
        writer.principal = in[8];
        writer.connection = in[9];
        writer.generation = le32(in + 10);
        occupied[slot] = climate_capture(&relay, &current, &writer, in[3], in + 52, le32(in + 68),
                                         in[4], in[5], in + 16, in[6], &fragments[slot]);
        return occupied[slot];
    case 'C':
        if (!occupied[slot])
            return CL_REJECT;
        occupied[slot] = false;
        return climate_consume(&relay, &current, &fragments[slot]);
    case 'D':
        writable = in[1];
        return climate_deliver(&relay, &current, ipc_send, 0);
    case 'A':
        if (!climate_applied(&relay, &current, source, in + 4, in[1], reply + 4))
            return 0;
        reply[2] = CL_RECEIPT;
        return 1;
    default:
        return 0;
    }
}

void start(void);
__attribute__((used, section(".vectors"))) const uintptr_t vectors[2] = {0x20010000u, (uintptr_t)start};

void start(void)
{
    const uintptr_t tty[] = {(uintptr_t)":tt", 4, 3};
    int fd = semihost(1, tty); /* output */
    for (;;) {
        uint8_t in[96];
        for (unsigned i = 0; i < sizeof in; ++i)
            in[i] = (uint8_t)semihost(7, 0);
        if (in[0] == 'Q')
            break;
        for (unsigned i = 0; i < sizeof reply; ++i)
            reply[i] = 0;
        reply[0] = (uint8_t)dispatch(in);
        reply[1] = (uint8_t)relay.phase;
        const uintptr_t block[] = {(uintptr_t)fd, (uintptr_t)reply, sizeof reply};
        if (semihost(5, block))
            break;
    }
    const uintptr_t exit_info[] = {0x20026, 0};
    semihost(0x20, exit_info);
    for (;;) {
    }
}
