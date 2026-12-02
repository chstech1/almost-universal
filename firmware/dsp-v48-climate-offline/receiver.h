#ifndef DSP_V48_CLIMATE_RECEIVER_H
#define DSP_V48_CLIMATE_RECEIVER_H

#include "../arm-v48-climate-offline/climate.h"

enum {
    DSP_CLIMATE_PLACEMENT = 5,
    DSP_CLIMATE_SCREEN = 4,
    DSP_CLIMATE_FIELD = 1,
    DSP_CLIMATE_BOUND = 36,
    DSP_CLIMATE_TEXT = 10
};

/* Local trusted handoff metadata, never a wire layout. Every queued payload
 * keeps the source from enqueue time, including the original UI instance. */
struct dsp_climate_scope {
    struct climate_session session;
    uint32_t visit, ui_instance, config_generation;
};

struct dsp_climate_grant {
    struct climate_context link;
    uint32_t config_generation;
};

/* Owned and zero-initialized by the DSP UI task. No transport or storage here. */
struct dsp_climate_view {
    struct dsp_climate_scope scope;
    uint32_t opened_at;
    bool open, applied;
    char text[DSP_CLIMATE_TEXT];
};

/* Supply an independently trusted current grant from the adapter.
 * UI instance changes on each opening. Retiring a view preserves its visit
 * high-water for the existing session. */
bool dsp_climate_open(struct dsp_climate_view *, const struct dsp_climate_grant *,
                      unsigned placement, uint8_t bound[DSP_CLIMATE_BOUND]);
void dsp_climate_close(struct dsp_climate_view *);
bool dsp_climate_current(const struct dsp_climate_view *, const struct dsp_climate_grant *);
const char *dsp_climate_text(const struct dsp_climate_view *, const struct dsp_climate_grant *);

/* Copy text synchronously. Return true only when the same still-current
 * grant authorizes completed UI publication. The adapter owns the ordering
 * across revocation and panel publication. A false return leaves no visible
 * publication. No callback reentry into apply or open. */
typedef bool (*dsp_climate_paint_fn)(void *, const struct dsp_climate_view *, const char *);
bool dsp_climate_apply(struct dsp_climate_view *, const struct dsp_climate_grant *,
                       const struct dsp_climate_scope *source, const uint8_t *snapshot, unsigned length,
                       dsp_climate_paint_fn, void *, uint8_t applied[CL_RECEIPT]);

#endif
