#include "receiver.h"

static const char unavailable[] = "Unavailable";

static void copy(void *destination, const void *source, unsigned length)
{
    uint8_t *out = destination;
    const uint8_t *in = source;
    while (length--)
        *out++ = *in++;
}

static bool same_bytes(const uint8_t *left, const uint8_t *right, unsigned length)
{
    for (unsigned i = 0; i < length; ++i)
        if (left[i] != right[i])
            return false;
    return true;
}

static bool same_session(const struct climate_session *left, const struct climate_session *right)
{
    return left->dsp_boot == right->dsp_boot && left->writer.principal == right->writer.principal &&
           left->writer.connection == right->writer.connection &&
           left->writer.generation == right->writer.generation &&
           same_bytes(left->nonce, right->nonce, CL_NONCE);
}

static bool trusted(const struct dsp_climate_grant *grant)
{
    const struct climate_context *current = &grant->link;
    return current->opt_in && current->verified_peer && current->compatible_awake_dsp &&
           current->coherent_fence && current->granted_visit && current->ui_instance &&
           current->session.dsp_boot && grant->config_generation;
}

static void put32(uint8_t *p, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i) {
        *p++ = (uint8_t)value;
        value >>= 8;
    }
}

bool dsp_climate_open(struct dsp_climate_view *view, const struct dsp_climate_grant *grant,
                      unsigned placement, uint8_t bound[DSP_CLIMATE_BOUND])
{
    const struct climate_context *current = &grant->link;
    static const uint8_t zero_nonce[CL_NONCE];
    if (placement != DSP_CLIMATE_PLACEMENT || !trusted(grant) || view->open ||
        !current->session.writer.principal || !current->session.writer.generation ||
        same_bytes(current->session.nonce, zero_nonce, CL_NONCE))
        return false;
    if (same_session(&view->scope.session, &current->session) ?
        current->granted_visit <= view->scope.visit ||
        grant->config_generation != view->scope.config_generation :
        same_bytes(view->scope.session.nonce, current->session.nonce, CL_NONCE))
        return false;
    copy(&view->scope.session, &current->session, sizeof current->session);
    view->scope.visit = current->granted_visit;
    view->scope.ui_instance = current->ui_instance;
    view->scope.config_generation = grant->config_generation;
    view->opened_at = current->now_ms;
    view->open = true;
    view->applied = false;
    view->text[0] = 0;
    bound[0] = 1;
    bound[1] = DSP_CLIMATE_PLACEMENT;
    bound[2] = DSP_CLIMATE_FIELD;
    bound[3] = DSP_CLIMATE_SCREEN;
    copy(bound + 4, current->session.nonce, CL_NONCE);
    put32(bound + 20, current->session.dsp_boot);
    put32(bound + 24, grant->config_generation);
    put32(bound + 28, current->ui_instance);
    put32(bound + 32, current->granted_visit);
    return true;
}

void dsp_climate_close(struct dsp_climate_view *view)
{
    view->open = false;
}

bool dsp_climate_current(const struct dsp_climate_view *view, const struct dsp_climate_grant *grant)
{
    const struct climate_context *current = &grant->link;
    return view->open && trusted(grant) && view->scope.visit == current->granted_visit &&
           view->scope.ui_instance == current->ui_instance &&
           view->scope.config_generation == grant->config_generation &&
           same_session(&view->scope.session, &current->session) &&
           (view->applied || current->now_ms - view->opened_at < CL_TIMEOUT_MS);
}

const char *dsp_climate_text(const struct dsp_climate_view *view, const struct dsp_climate_grant *grant)
{
    return view->applied && view->text[0] && dsp_climate_current(view, grant) ?
           view->text : unavailable;
}

static void format_temperature(char *out, int tenths, unsigned unit)
{
    static const unsigned places[] = {1000, 100, 10, 1};
    unsigned magnitude = tenths < 0 ? (unsigned)-tenths : (unsigned)tenths;
    if (tenths < 0)
        *out++ = '-';
    bool started = false;
    for (unsigned i = 0; i < 4; ++i) {
        char digit = '0';
        while (magnitude >= places[i]) {
            magnitude -= places[i];
            ++digit;
        }
        started = started || digit != '0' || i >= 2;
        if (i == 3)
            *out++ = '.';
        if (started)
            *out++ = digit;
    }
    *out++ = (char)0xc2;
    *out++ = (char)0xb0;
    *out++ = unit == 1 ? 'C' : 'F';
    *out = 0;
}

bool dsp_climate_apply(struct dsp_climate_view *view, const struct dsp_climate_grant *grant,
                       const struct dsp_climate_scope *source, const uint8_t *p, unsigned length,
                       dsp_climate_paint_fn paint, void *adapter, uint8_t applied[CL_RECEIPT])
{
    static const uint8_t prefix[] = {'U', 'R', 1, 0x21, DSP_CLIMATE_SCREEN, 1};
    if (!dsp_climate_current(view, grant) || view->applied ||
        source->visit != view->scope.visit || source->ui_instance != view->scope.ui_instance ||
        source->config_generation != view->scope.config_generation ||
        !same_session(&source->session, &view->scope.session) ||
        (length != 15 && length != 18) || !same_bytes(p, prefix, sizeof prefix) ||
        p[10] || p[11] || p[12] != DSP_CLIMATE_FIELD)
        return false;
    for (unsigned i = 0; i < 4; ++i)
        if (p[6 + i] != (uint8_t)(source->visit >> (8 * i)))
            return false;

    char text[DSP_CLIMATE_TEXT];
    text[0] = 0;
    unsigned unit = 0;
    if (length == 18) {
        int tenths = p[16] | p[17] << 8;
        if (tenths >= 32768)
            tenths -= 65536;
        unit = p[15];
        if (p[13] != 4 || p[14] != 3 || (unit != 1 && unit != 2) || tenths < -9999 || tenths > 9999)
            return false;
        format_temperature(text, tenths, unit);
    } else if (p[13] || p[14]) {
        return false;
    }

    if (!paint(adapter, view, unit ? text : unavailable) || !dsp_climate_current(view, grant))
        return false;
    view->applied = true;
    for (unsigned i = 0; i < sizeof text; ++i) {
        view->text[i] = text[i];
        if (!text[i])
            break;
    }
    copy(applied, source->session.nonce, CL_NONCE);
    copy(applied + 16, p + 6, 6);
    applied[22] = unit != 0;
    applied[23] = unit;
    applied[24] = unit ? p[16] : 0;
    applied[25] = unit ? p[17] : 0;
    return true;
}
