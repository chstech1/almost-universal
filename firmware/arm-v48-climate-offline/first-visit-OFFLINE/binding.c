#include "binding.h"

static bool bytes_equal(const uint8_t *a, const uint8_t *b, unsigned length)
{
    for (unsigned i = 0; i < length; ++i)
        if (a[i] != b[i])
            return false;
    return true;
}

static uint32_t read_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static bool profile_matches(const struct climate_profile *p)
{
    static const uint8_t digest[] = {
        0x36, 0x46, 0x9c, 0x94, 0xc7, 0xfc, 0x8e, 0x0e, 0xa8, 0x5f, 0xa8, 0x71, 0x98, 0x61, 0xe0, 0x53,
        0x79, 0xe0, 0x90, 0x5c, 0xee, 0x9a, 0x9e, 0xcc, 0xa4, 0xae, 0x9b, 0xc3, 0x60, 0x2b, 0x31, 0x94
    };
    static const uint8_t deployment[] = {0x37, 0x1d, 0x30, 0xf9, 0x19, 0xf5};
    return p && p->layout_version == 4 && p->revision == 11 && p->generation &&
           bytes_equal(p->digest, digest, sizeof digest) &&
           bytes_equal(p->deployment, deployment, sizeof deployment);
}

bool first_climate_enable(struct first_climate *f, const struct climate_context *c,
                          const struct climate_profile *ha, const struct climate_profile *dsp)
{
    if (!profile_matches(ha) || !profile_matches(dsp) || ha->generation != dsp->generation ||
        !climate_enable(&f->relay, c))
        return false;
    f->generation = ha->generation;
    return true;
}

void first_climate_sync(struct first_climate *f, const struct climate_context *c,
                        uint32_t current_generation)
{
    if (!current_generation || current_generation != f->generation)
        climate_retire(&f->relay, &f->relay.session);
    climate_tick(&f->relay, c);
    if (f->relay.phase == CL_OFF)
        f->generation = 0;
}

bool first_climate_bound(struct first_climate *f, const struct climate_context *c,
                         const struct climate_session *source, uint32_t current_generation,
                         const uint8_t *body, unsigned length, uint8_t open[CL_OPEN_SIZE])
{
    static const uint8_t header[] = {1, 5, 1, 4};
    first_climate_sync(f, c, current_generation);
    if (f->relay.phase != CL_BIND_VIEW || length != CL_BOUND_SIZE || !body ||
        !bytes_equal(body, header, sizeof header) || !bytes_equal(body + 4, c->session.nonce, CL_NONCE) ||
        read_le32(body + 20) != c->session.dsp_boot || read_le32(body + 24) != f->generation ||
        read_le32(body + 28) != c->ui_instance)
        return false;
    return climate_ready(&f->relay, c, source, read_le32(body + 32), open);
}
