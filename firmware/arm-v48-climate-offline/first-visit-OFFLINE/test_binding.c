#include "binding.h"
#include "../../dsp-v48-climate-offline/receiver.h"
#include "golden.h"

#define CHECK(test) do { if (!(test)) return __LINE__; } while (0)
_Static_assert(sizeof(struct first_climate) == 88, "Recheck Cortex-M3 retention budget");

static struct first_climate app;
static struct climate_context current = {
    .session = {.writer = {.principal = 17, .generation = 12, .connection = 2},
                .dsp_boot = 3, .nonce = {NONCE}},
    .ui_instance = 7, .opt_in = true, .verified_peer = true,
    .compatible_awake_dsp = true, .coherent_fence = true
};
static struct climate_profile ha = {
    .layout_version = 4, .revision = 11, .digest = {DIGEST}, .deployment = {DEPLOYMENT}, .generation = 23
};
static uint8_t bound[CL_BOUND_SIZE] = {BOUND};
static uint8_t open[CL_OPEN_SIZE];
static struct dsp_climate_view view;
static struct dsp_climate_grant grant;
static uint8_t pending[CL_MAX_LOGICAL];
static unsigned pending_length;

static bool enqueue(void *unused, const struct climate_session *source, uint32_t visit,
                    const uint8_t *bytes, unsigned length)
{
    (void)unused;
    if (source->dsp_boot != grant.link.session.dsp_boot || visit != view.scope.visit ||
        pending_length || length > sizeof pending)
        return false;
    for (unsigned i = 0; i < length; ++i)
        pending[i] = bytes[i];
    pending_length = length;
    return true;
}

static bool paint(void *unused, const struct dsp_climate_view *v, const char *text)
{
    (void)unused;
    static const char wanted[] = "66.0\xc2\xb0" "F";
    if (!dsp_climate_current(v, &grant))
        return false;
    for (unsigned i = 0; i < sizeof wanted; ++i)
        if (text[i] != wanted[i])
            return false;
    return true;
}

static bool acknowledge(const struct climate_session *source, unsigned length)
{
    return first_climate_bound(&app, &current, source, ha.generation, bound, length, open);
}

int smoke_main(void)
{
    struct climate_profile dsp = ha;
    struct climate_session old = current.session;
    CHECK(!first_climate_enable(&app, &current, &ha, 0));
    dsp.deployment[0] ^= 1;
    CHECK(!first_climate_enable(&app, &current, &ha, &dsp));
    dsp = ha;
    dsp.digest[31] ^= 1;
    CHECK(!first_climate_enable(&app, &current, &ha, &dsp));
    dsp = ha;
    ++dsp.generation;
    CHECK(!first_climate_enable(&app, &current, &ha, &dsp));
    dsp = ha;
    current.verified_peer = false;
    CHECK(!first_climate_enable(&app, &current, &ha, &dsp));
    current.verified_peer = true;
    CHECK(first_climate_enable(&app, &current, &ha, &dsp));
    CHECK(climate_open(&app.relay, &current, &current.session, 7) == 1);
    CHECK(!acknowledge(&current.session, sizeof bound));
    current.granted_visit = 1;
    struct climate_session wrong = current.session;
    ++wrong.writer.generation;
    CHECK(!acknowledge(&wrong, sizeof bound));
    CHECK(!acknowledge(&current.session, sizeof bound - 1));
    CHECK(!acknowledge(&current.session, sizeof bound + 1));
    for (unsigned i = 0; i < sizeof bound; ++i) {
        bound[i] ^= 0x80;
        CHECK(!acknowledge(&current.session, sizeof bound));
        bound[i] ^= 0x80;
    }
    CHECK(app.relay.phase == CL_BIND_VIEW);
    grant.link = current;
    grant.config_generation = ha.generation;
    uint8_t dsp_bound[DSP_CLIMATE_BOUND];
    _Static_assert(sizeof dsp_bound == CL_BOUND_SIZE, "BOUND length mismatch");
    CHECK(dsp_climate_open(&view, &grant, 5, dsp_bound));
    for (unsigned i = 0; i < sizeof bound; ++i)
        CHECK(dsp_bound[i] == bound[i]);
    CHECK(first_climate_bound(&app, &current, &current.session, ha.generation,
                              dsp_bound, sizeof dsp_bound, open));
    static const uint8_t expected[] = {OPEN};
    for (unsigned i = 0; i < sizeof open; ++i)
        CHECK(open[i] == expected[i]);
    CHECK(!acknowledge(&current.session, sizeof bound));

    /* One 66 F simulated reading, supplied after OPEN. Preserve the sender's
     * immutable source and visit on each fragment before the queue copies. */
    const uint8_t body[] = {NONCE, SNAPSHOT};
    struct climate_fragment fragment;
    for (unsigned offset = 0; offset < sizeof body; offset += 20) {
        unsigned length = sizeof body - offset;
        if (length > 20)
            length = 20;
        CHECK(climate_capture(&app.relay, &current, &current.session.writer, true,
                              current.session.nonce, 1, offset, sizeof body, body + offset,
                              length, &fragment));
        CHECK(climate_consume(&app.relay, &current, &fragment) == (offset ? CL_COMPLETE : CL_PARTIAL));
    }
    CHECK(climate_deliver(&app.relay, &current, enqueue, 0));
    uint8_t receipt[CL_RECEIPT], forwarded[CL_RECEIPT];
    CHECK(dsp_climate_apply(&view, &grant, &view.scope, pending, pending_length, paint, 0, receipt));
    CHECK(climate_applied(&app.relay, &current, &current.session, receipt, sizeof receipt, forwarded));
    static const uint8_t expected_receipt[] = {APPLIED};
    for (unsigned i = 0; i < sizeof forwarded; ++i)
        CHECK(forwarded[i] == expected_receipt[i]);
    CHECK(!climate_applied(&app.relay, &current, &current.session, receipt, sizeof receipt, forwarded));
    dsp_climate_close(&view);

    CHECK(climate_close(&app.relay, &current.session, 1));
    ++current.ui_instance;
    current.granted_visit = 0;
    CHECK(climate_open(&app.relay, &current, &current.session, 8) == 2);
    current.granted_visit = 2;
    CHECK(!acknowledge(&current.session, sizeof bound));
    bound[28] = 8;
    bound[32] = 2;
    CHECK(acknowledge(&current.session, sizeof bound));

    /* Bindings-only change retires the in-flight reading even with identical layout. */
    ++ha.generation;
    dsp.generation = ha.generation;
    first_climate_sync(&app, &current, ha.generation);
    CHECK(!app.generation && app.relay.phase == CL_OFF);
    CHECK(!first_climate_enable(&app, &current, &ha, &dsp));
    ++current.session.nonce[15];
    ++current.session.writer.generation;
    ++current.session.dsp_boot;
    current.granted_visit = 0;
    CHECK(first_climate_enable(&app, &current, &ha, &dsp));
    CHECK(climate_open(&app.relay, &current, &current.session, 8) == 1);
    current.granted_visit = 1;
    CHECK(!acknowledge(&current.session, sizeof bound));
    bound[19] = current.session.nonce[15];
    bound[20] = (uint8_t)current.session.dsp_boot;
    bound[24] = (uint8_t)ha.generation;
    bound[32] = 1;
    CHECK(!acknowledge(&old, sizeof bound));
    CHECK(acknowledge(&current.session, sizeof bound));
    current.compatible_awake_dsp = false;
    first_climate_sync(&app, &current, ha.generation);
    CHECK(!app.generation && app.relay.phase == CL_OFF);
    return 0;
}
