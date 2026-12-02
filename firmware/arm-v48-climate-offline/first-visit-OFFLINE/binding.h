#ifndef FIRST_CLIMATE_BINDING_H
#define FIRST_CLIMATE_BINDING_H

#include "../climate.h"

enum { CL_BOUND_SIZE = 36 };

/* Local adapter input from independently verified HA and DSP profile observations. */
struct climate_profile {
    uint8_t layout_version, revision, digest[32], deployment[6];
    uint32_t generation;
};

struct first_climate {
    struct climate_relay relay;
    uint32_t generation;
};

bool first_climate_enable(struct first_climate *, const struct climate_context *,
                          const struct climate_profile *ha, const struct climate_profile *dsp);
/* Serialize configuration changes with relay events. Zero means unknown or revoked.
 * Every replacement must advance generation, including a bindings-only change. */
void first_climate_sync(struct first_climate *, const struct climate_context *,
                        uint32_t current_generation);
/* Source and current context are adapter observations, independent of the body. */
bool first_climate_bound(struct first_climate *, const struct climate_context *,
                         const struct climate_session *source, uint32_t current_generation,
                         const uint8_t *body, unsigned length, uint8_t open[CL_OPEN_SIZE]);

#endif
