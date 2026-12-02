/* A cold ARM relay starts with zeroed volatile storage. The DSP and BLE link survive in this model. */
#include "binding.h"
#include "golden.h"

#define CHECK(test) do { if (!(test)) return __LINE__; } while (0)

static struct first_climate before, after;
static struct climate_context c = {
    .session = {.writer = {.principal = 17, .generation = 12, .connection = 2},
                .dsp_boot = 3, .nonce = {NONCE}},
    .ui_instance = 7
};
static const struct climate_profile p = {
    .layout_version = 4, .revision = 11, .digest = {DIGEST}, .deployment = {DEPLOYMENT}, .generation = 23
};
static uint8_t bound[CL_BOUND_SIZE] = {BOUND}, body[] = {NONCE, SNAPSHOT};
static uint8_t receipt[CL_RECEIPT] = {APPLIED}, output[CL_RECEIPT] = {0xa5};
static unsigned sends;

static bool send(void *unused, const struct climate_session *s, uint32_t visit, const uint8_t *data, unsigned n)
{
    (void)unused;
    ++sends;
    return s->dsp_boot == c.session.dsp_boot && visit == c.granted_visit && data && n == 18;
}

static bool open_visit(struct first_climate *f)
{
    c.granted_visit = 0;
    if (climate_open(&f->relay, &c, &c.session, c.ui_instance) != 1)
        return false;
    c.granted_visit = 1;
    return first_climate_bound(f, &c, &c.session, p.generation, bound, sizeof bound, output);
}

static bool capture(struct first_climate *f, struct climate_fragment *fragment)
{
    return climate_capture(&f->relay, &c, &c.session.writer, true, c.session.nonce, c.granted_visit,
                           0, sizeof body, body, sizeof body, fragment);
}

int smoke_main(void)
{
    struct climate_fragment old_copy, new_copy;
    for (unsigned flags = 0; flags < 15; ++flags) {
        c.opt_in = (flags & 1) != 0;
        c.verified_peer = (flags & 2) != 0;
        c.compatible_awake_dsp = (flags & 4) != 0;
        c.coherent_fence = (flags & 8) != 0;
        CHECK(!first_climate_enable(&before, &c, &p, &p));
        CHECK(!climate_open(&before.relay, &c, &c.session, c.ui_instance));
        CHECK(!climate_deliver(&before.relay, &c, send, 0));
        CHECK(before.relay.phase == CL_OFF && !before.generation && !sends);
    }
    c.opt_in = c.verified_peer = c.compatible_awake_dsp = c.coherent_fence = true;
    CHECK(first_climate_enable(&before, &c, &p, &p));
    CHECK(open_visit(&before) && capture(&before, &old_copy));
    CHECK(climate_consume(&before.relay, &c, &old_copy) == CL_COMPLETE);
    CHECK(climate_deliver(&before.relay, &c, send, 0) && sends == 1);

    /* Fresh BSS, unchanged link/boot/visit numbers, queued old fragment and APPLIED. */
    CHECK(!first_climate_bound(&after, &c, &c.session, p.generation, bound, sizeof bound, output));
    CHECK(climate_consume(&after.relay, &c, &old_copy) == CL_REJECT);
    CHECK(!climate_applied(&after.relay, &c, &old_copy.session, receipt, sizeof receipt, output));
    CHECK(!climate_deliver(&after.relay, &c, send, 0) && sends == 1);
    ++c.session.nonce[15];  /* Supplied by the trusted activation source in this test. */
    CHECK(first_climate_enable(&after, &c, &p, &p));
    CHECK(!capture(&after, &new_copy));  /* Nothing is open on the replacement. */
    c.granted_visit = 0;
    CHECK(climate_open(&after.relay, &c, &c.session, c.ui_instance) == 1);
    c.granted_visit = 1;
    CHECK(!first_climate_bound(&after, &c, &c.session, p.generation, bound, sizeof bound, output));
    bound[19] = c.session.nonce[15];
    CHECK(first_climate_bound(&after, &c, &c.session, p.generation, bound, sizeof bound, output));
    CHECK(climate_consume(&after.relay, &c, &old_copy) == CL_REJECT);
    body[15] = c.session.nonce[15];
    CHECK(capture(&after, &new_copy));
    CHECK(climate_consume(&after.relay, &c, &new_copy) == CL_COMPLETE);
    CHECK(climate_deliver(&after.relay, &c, send, 0) && sends == 2);
    CHECK(!climate_applied(&after.relay, &c, &old_copy.session, receipt, sizeof receipt, output));
    CHECK(!climate_applied(&after.relay, &c, &c.session, receipt, sizeof receipt, output));
    receipt[15] = c.session.nonce[15];
    CHECK(climate_applied(&after.relay, &c, &c.session, receipt, sizeof receipt, output));
    CHECK(!climate_applied(&after.relay, &c, &c.session, receipt, sizeof receipt, output));
    return 0;
}
