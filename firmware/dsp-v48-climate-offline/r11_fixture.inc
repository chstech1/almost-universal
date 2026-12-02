/* Included only in the revision 11 QEMU smoke runner, after check_frame. */
#include "receiver.c"

/* Compiler-generated copies of fixture structs have no libc in this ELF. */
void *memcpy(void *destination, const void *source, size_t length)
{
    volatile uint8_t *out = destination;
    const uint8_t *in = source;
    while (length--)
        *out++ = *in++;
    return destination;
}

struct climate_painter {
    struct dsp_climate_grant *grant;
    unsigned count;
    bool omit_value, revoke;
};

static bool fixture_climate_paint(void *context, const struct dsp_climate_view *view, const char *value)
{
    struct climate_painter *painter = context;
    struct stock_label *heading = stock_get_child(stock_nodev.container, 5);
    struct stock_label *reading = stock_get_child(stock_nodev.container, 6);
    if (painter->revoke)
        painter->grant->link.coherent_fence = false;
    if (handheld_state.view != 1 || !heading || !reading || painter->omit_value ||
        !dsp_climate_current(view, painter->grant))
        return false;

    /* Simulated serialized publication. The two stock calls reach QEMU's
     * label-copy shims. Real panel flush ordering is outside this fixture. */
    stock_set_text(heading, visual_pages[1].widgets[2].text);
    stock_set_text(reading, value);
    ++painter->count;
    return true;
}

static void fixture_snapshot(uint8_t out[18], uint32_t visit, unsigned unit, int16_t tenths)
{
    out[0] = 'U'; out[1] = 'R'; out[2] = 1; out[3] = 0x21;
    out[4] = DSP_CLIMATE_SCREEN; out[5] = 1;
    put32(out + 6, visit);
    out[10] = 0; out[11] = 0; out[12] = DSP_CLIMATE_FIELD;
    out[13] = unit ? 4 : 0; out[14] = unit ? 3 : 0; out[15] = unit;
    out[16] = (uint8_t)tenths; out[17] = (uint16_t)tenths >> 8;
}

static int check_climate_handoff(void)
{
    CHECK(screens[1].placement == DSP_CLIMATE_PLACEMENT && handheld_state.view == 0);
    /* Exact stock report -> authored r11 Home tile 3 -> Climate draw. */
    press(0x100, 0x2601);
    press(0x20, 0x2602);
    press(0x2000, 0x2603);
    press(0x200, 0x2604);
    CHECK(check_frame(1, 0) == 0 && sent == expected_sends);
    CHECK(equal(layout_labels[4].text, "Unavailable") && layout_labels[4].font == stock_menu_font);
    CHECK(geometry(&layout_labels[4], 14, 92, 212, 42));
    struct dsp_climate_grant grant = {
        .link = {.session = {.writer = {.principal = 2, .generation = 3, .connection = 4},
                             .dsp_boot = 7, .nonce = {0xa5, [15] = 0x5a}},
                 .now_ms = 1000, .ui_instance = 100, .granted_visit = 4,
                 .opt_in = true, .verified_peer = true,
                 .compatible_awake_dsp = true, .coherent_fence = true},
        .config_generation = 11,
    };
    struct dsp_climate_view state = {0};
    struct climate_painter painter = {.grant = &grant};
    uint8_t bound[DSP_CLIMATE_BOUND], applied[CL_RECEIPT], snapshot[18];
    static const uint8_t expected_bound[DSP_CLIMATE_BOUND] = {
        1, 5, 1, 4, 0xa5, [19] = 0x5a, [20] = 7, [24] = 11, [28] = 100, [32] = 4
    };
    static const uint8_t f_receipt[CL_RECEIPT] = {
        0xa5, [15] = 0x5a, [16] = 4, [22] = 1, [23] = 2, [24] = 0xa8, [25] = 2
    };
    CHECK(!dsp_climate_open(&state, &grant, 6, bound));
    CHECK(dsp_climate_open(&state, &grant, screens[handheld_state.view].placement, bound));
    CHECK(same_bytes(bound, expected_bound, sizeof bound));
    struct dsp_climate_scope old = state.scope;
    fixture_snapshot(snapshot, old.visit, 2, 680);
    CHECK(!dsp_climate_apply(&state, &grant, &old, snapshot, 17, fixture_climate_paint, &painter, applied));
    painter.omit_value = true;
    CHECK(!dsp_climate_apply(&state, &grant, &old, snapshot, 18, fixture_climate_paint, &painter, applied));
    CHECK(painter.count == 0 && equal(layout_labels[4].text, "Unavailable"));
    painter.omit_value = false;
    CHECK(dsp_climate_apply(&state, &grant, &old, snapshot, 18, fixture_climate_paint, &painter, applied));
    CHECK(same_bytes(applied, f_receipt, sizeof applied) && painter.count == 1);
    CHECK(equal(layout_labels[4].text, "68.0\xc2\xb0" "F"));
    CHECK(equal(layout_labels[3].text, visual_pages[1].widgets[2].text));
    CHECK(!dsp_climate_apply(&state, &grant, &old, snapshot, 18, fixture_climate_paint, &painter, applied));
    /* The existing redraw still runs. A UI adapter can reapply the current text
     * for the same visit without generating a second receipt. */
    press(0x80, 0x2605);
    CHECK(equal(dsp_climate_text(&state, &grant), "68.0\xc2\xb0" "F"));
    CHECK(fixture_climate_paint(&painter, &state, dsp_climate_text(&state, &grant)));

    press(8, 0x2606);
    dsp_climate_close(&state);
    CHECK(check_frame(0, 2) == 0 && painter.count == 2);
    CHECK(!dsp_climate_apply(&state, &grant, &old, snapshot, 18, fixture_climate_paint, &painter, applied));
    press(0x200, 0x2607);
    CHECK(!dsp_climate_open(&state, &grant, 5, bound));  /* Same visit is retired. */
    ++grant.link.granted_visit;
    ++grant.link.ui_instance;
    CHECK(check_frame(1, 0) == 0 && dsp_climate_open(&state, &grant, 5, bound));
    CHECK(!dsp_climate_apply(&state, &grant, &old, snapshot, 18, fixture_climate_paint, &painter, applied));

    struct dsp_climate_scope pending = state.scope;
    fixture_snapshot(snapshot, pending.visit, 1, -5);
    --pending.config_generation;
    CHECK(!dsp_climate_apply(&state, &grant, &pending, snapshot, 18, fixture_climate_paint, &painter, applied));
    pending = state.scope;
    painter.revoke = true;  /* A revoke arrives before UI publication. */
    CHECK(!dsp_climate_apply(&state, &grant, &pending, snapshot, 18, fixture_climate_paint, &painter, applied));
    CHECK(painter.count == 2 && equal(layout_labels[4].text, "Unavailable"));
    painter.revoke = false;
    grant.link.verified_peer = false;
    CHECK(!dsp_climate_apply(&state, &grant, &pending, snapshot, 18, fixture_climate_paint, &painter, applied));
    CHECK(equal(dsp_climate_text(&state, &grant), "Unavailable"));

    /* Observed ARM reset/reconnect, including reuse of the visit number. */
    dsp_climate_close(&state);
    grant.link.session.writer.generation++;
    grant.link.verified_peer = grant.link.coherent_fence = true;
    CHECK(!dsp_climate_open(&state, &grant, 5, bound));  /* Retired nonce cannot be reused. */
    grant.link.session.nonce[15]++;
    CHECK(dsp_climate_open(&state, &grant, 5, bound));
    CHECK(!dsp_climate_apply(&state, &grant, &pending, snapshot, 18, fixture_climate_paint, &painter, applied));
    pending = state.scope;
    CHECK(dsp_climate_apply(&state, &grant, &pending, snapshot, 18, fixture_climate_paint, &painter, applied));
    CHECK(equal(layout_labels[4].text, "-0.5\xc2\xb0" "C") && painter.count == 3);
    CHECK(applied[15] == 0x5b && applied[16] == 5 && applied[23] == 1 &&
          applied[24] == 0xfb && applied[25] == 0xff);

    /* A DSP restart clears local state. A fresh grant also changes boot and nonce. */
    struct dsp_climate_view restarted = {0};
    ++grant.link.session.dsp_boot;
    ++grant.link.session.nonce[15];
    ++grant.link.ui_instance;
    grant.link.now_ms = UINT32_MAX - 100;
    CHECK(!dsp_climate_apply(&restarted, &grant, &pending, snapshot, 18, fixture_climate_paint, &painter, applied));
    CHECK(dsp_climate_open(&restarted, &grant, 5, bound));
    CHECK(!dsp_climate_apply(&restarted, &grant, &pending, snapshot, 18, fixture_climate_paint, &painter, applied));
    pending = restarted.scope;
    fixture_snapshot(snapshot, pending.visit, 0, 0);
    grant.link.now_ms += CL_TIMEOUT_MS - 1;  /* Pending deadline across clock rollover. */
    CHECK(dsp_climate_apply(&restarted, &grant, &pending, snapshot, 15, fixture_climate_paint, &painter, applied));
    CHECK(equal(layout_labels[4].text, "Unavailable") && painter.count == 4 && sent == expected_sends);
    CHECK(!applied[22] && !applied[23] && !applied[24] && !applied[25]);
    dsp_climate_close(&restarted);
    ++grant.link.ui_instance;
    ++grant.link.granted_visit;
    CHECK(dsp_climate_open(&restarted, &grant, 5, bound));
    pending = restarted.scope;
    fixture_snapshot(snapshot, pending.visit, 0, 0);
    grant.link.now_ms += CL_TIMEOUT_MS;
    CHECK(!dsp_climate_apply(&restarted, &grant, &pending, snapshot, 15, fixture_climate_paint, &painter, applied));
    CHECK(painter.count == 4);
    return 0;
}
