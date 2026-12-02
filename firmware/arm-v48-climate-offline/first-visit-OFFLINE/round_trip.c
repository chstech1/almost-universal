/* Independent target processes. Simulator stdin/stdout stands in for an awake IPC copy. */
#include "binding.h"
#include "../../dsp-v48-climate-offline/receiver.h"
#include "golden.h"

static struct climate_context current = {
    .session = {.writer = {.principal = 17, .generation = 12, .connection = 2},
                .dsp_boot = 3, .nonce = {NONCE}},
    .ui_instance = 7, .opt_in = true, .verified_peer = true,
    .compatible_awake_dsp = true, .coherent_fence = true
};

#ifdef __XTENSA__
#ifdef RECLAIM_112_VISIT
#include "first_visit_dsp.h"
#endif
extern int fixture_read(void *, unsigned);
extern int fixture_write(const void *, unsigned);

static bool paint(void *unused, const struct dsp_climate_view *view, const char *text)
{
    (void)unused;
    (void)view;
    unsigned n = 0;
    while (text[n])
        ++n;
    return fixture_write(text, n + 1) == (int)n + 1;
}

#ifdef RECLAIM_112_VISIT
int smoke_main(void)
{
    static struct r11_climate_ui ui;
    static const uint8_t digest[] = {DIGEST}, deployment[] = {DEPLOYMENT};
    if (!r11_climate_enable(&ui, &current.session, digest, deployment, 23) ||
        r11_climate_navigate(&ui, 6))
        return 1;
    current.ui_instance = r11_climate_navigate(&ui, 5);
    /* These two LE words pass local API arguments between simulator processes. */
    if (!current.ui_instance || fixture_write(&current.ui_instance, 4) != 4 ||
        fixture_read(&current.granted_visit, 4) != 4 || !current.granted_visit)
        return 2;
    struct dsp_climate_grant grant = {.link = current, .config_generation = 23};
    uint8_t bound[DSP_CLIMATE_BOUND], logical[CL_MAX_LOGICAL], length, receipt[CL_RECEIPT];
    if (!r11_climate_bind(&ui, &grant, bound) || fixture_write(bound, sizeof bound) != sizeof bound)
        return 3;
    if (fixture_read(&length, 1) != 1 || length > sizeof logical || fixture_read(logical, length) != length)
        return 4;
    struct dsp_climate_scope original = ui.reading.scope;
    if (!r11_climate_apply(&ui, &grant, &original, logical, length, paint, 0, receipt))
        return 5;
    if (fixture_write(receipt, sizeof receipt) != sizeof receipt || r11_climate_navigate(&ui, 6))
        return 6;
    return r11_climate_apply(&ui, &grant, &original, logical, length, paint, 0, receipt);
}
#else
int smoke_main(void)
{
    struct dsp_climate_view view = {0};
    current.granted_visit = 1;
    struct dsp_climate_grant grant = {.link = current, .config_generation = 23};
    uint8_t bound[DSP_CLIMATE_BOUND], logical[CL_MAX_LOGICAL], length, receipt[CL_RECEIPT];
    if (!dsp_climate_open(&view, &grant, 5, bound) || fixture_write(bound, sizeof bound) != sizeof bound)
        return 1;
    if (fixture_read(&length, 1) != 1 || length > sizeof logical || fixture_read(logical, length) != length)
        return 2;
    if (!dsp_climate_apply(&view, &grant, &view.scope, logical, length, paint, 0, receipt))
        return 3;
    return fixture_write(receipt, sizeof receipt) != sizeof receipt;
}
#endif
#else
static int display_fd;

static int semihost(unsigned operation, const void *arg)
{
    register unsigned r0 __asm__("r0") = operation;
    register const void *r1 __asm__("r1") = arg;
    __asm__ volatile("bkpt 0xab" : "+r"(r0) : "r"(r1) : "memory");
    return (int)r0;
}

static void receive(uint8_t *out, unsigned size)
{
    for (unsigned i = 0; i < size; ++i)
        out[i] = (uint8_t)semihost(7, 0);
}

static bool emit(const uint8_t *data, unsigned n)
{
    uintptr_t args[] = {(uintptr_t)display_fd, (uintptr_t)data, n};
    return semihost(5, args) == 0;
}

static bool deliver(void *unused, const struct climate_session *owner, uint32_t visit,
                    const uint8_t *data, unsigned n)
{
    (void)unused;
    uint8_t length = (uint8_t)n;
    return current.compatible_awake_dsp && owner->dsp_boot == current.session.dsp_boot &&
           visit == current.granted_visit && emit(&length, 1) && emit(data, n);
}

int smoke_main(void)
{
    const uintptr_t tty[] = {(uintptr_t)":tt", 4, 3};
    display_fd = semihost(1, tty);
    const struct climate_profile p = {.layout_version = 4, .revision = 11, .digest = {DIGEST},
                                      .deployment = {DEPLOYMENT}, .generation = 23};
    static struct first_climate f;
    if (!first_climate_enable(&f, &current, &p, &p))
        return 1;
#ifdef RECLAIM_112_VISIT
    receive((uint8_t *)&current.ui_instance, sizeof current.ui_instance);
#endif
    current.granted_visit = climate_open(&f.relay, &current, &current.session, current.ui_instance);
#ifdef RECLAIM_112_VISIT
    if (!current.granted_visit || !emit((const uint8_t *)&current.granted_visit, sizeof current.granted_visit))
        return 7;
#endif
    uint8_t bound[CL_BOUND_SIZE], open[CL_OPEN_SIZE];
    receive(bound, sizeof bound);
    if (!first_climate_bound(&f, &current, &current.session, p.generation, bound, sizeof bound, open) ||
        !emit(open, sizeof open))
        return 2;
    uint8_t length, body[CL_MAX_BODY] = {NONCE};
    receive(&length, 1);
    if (length != 15 && length != 18)
        return 3;
    receive(body + CL_NONCE, length);
    unsigned total = CL_NONCE + length;
    for (unsigned offset = 0; offset < total; offset += 20) {
        struct climate_fragment copy;
        unsigned n = offset ? total - offset : 20;
        if (!climate_capture(&f.relay, &current, &current.session.writer, true, current.session.nonce,
                             current.granted_visit, offset, total, body + offset, n, &copy) ||
            climate_consume(&f.relay, &current, &copy) != (offset ? CL_COMPLETE : CL_PARTIAL))
            return 4;
    }
    if (!climate_deliver(&f.relay, &current, deliver, 0))
        return 5;
    uint8_t receipt[CL_RECEIPT], forwarded[CL_RECEIPT];
    receive(receipt, sizeof receipt);
    if (!climate_applied(&f.relay, &current, &current.session, receipt, sizeof receipt, forwarded) ||
        !emit(forwarded, sizeof forwarded))
        return 6;
    return climate_applied(&f.relay, &current, &current.session, receipt, sizeof receipt, forwarded);
}
#endif
