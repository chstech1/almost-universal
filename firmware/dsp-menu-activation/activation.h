#ifndef DSP_MENU_ACTIVATION_H
#define DSP_MENU_ACTIVATION_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { DSP_MENU_MAX_LAYOUT = 8192, DSP_MENU_SHA256_SIZE = 32 };

/* A complete staged readback or an immutable committed/built-in record.
   Size is the observed byte count. Identity fields come from checked metadata. */
struct dsp_menu_record {
    const uint8_t *layout;
    size_t size;
    uint32_t declared_size;
    uint32_t generation;
    uint8_t layout_sha256[DSP_MENU_SHA256_SIZE];
};

/* Open a verified manifest before calling restore. Exclude all staging records.
   A verified empty store has generation 0 and no records. */
struct dsp_menu_committed {
    const struct dsp_menu_record *current;
    const struct dsp_menu_record *previous;
    uint32_t generation;
};

struct dsp_menu_ops {
    void *context;
    /* Compare SHA-256 over the exact layout bytes and check all decoder and
       renderer constraints. Called only on bounded, complete records. */
    bool (*verify)(void *context, const struct dsp_menu_record *record);
    /* Atomically publish candidate and its generation, preserving last_good
       as previous if stored. False means the committed state stayed intact. */
    bool (*publish)(void *context, const struct dsp_menu_record *candidate,
                    const struct dsp_menu_record *last_good);
};

struct dsp_menu_activation {
    const struct dsp_menu_record *active;
    uint32_t generation_floor;
    bool writable;
};

/* Use one serialized UI owner, with no callback reentry. All referenced
   records and layout bytes are caller-owned. Keep active immutable and
   address-stable through use, including during publish. Drop old UI references
   before reclaiming any record. A NULL committed snapshot allows built-in
   display only, since the persistent generation floor is unknown. */
bool dsp_menu_restore(struct dsp_menu_activation *menu, const struct dsp_menu_record *builtin,
                      const struct dsp_menu_committed *committed, const struct dsp_menu_ops *ops);

/* Call after restore and full staged readback. The candidate is immutable
   through this call and stays pinned on success. On rejection or abandonment,
   the staged record remains the caller's to discard. Generation never wraps. */
bool dsp_menu_activate(struct dsp_menu_activation *menu, const struct dsp_menu_record *candidate,
                       const struct dsp_menu_ops *ops);

#endif
