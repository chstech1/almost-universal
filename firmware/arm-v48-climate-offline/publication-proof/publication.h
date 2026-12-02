#ifndef CLIMATE_PUBLICATION_H
#define CLIMATE_PUBLICATION_H

#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>

/* One simulated publishing domain. Initialize once to zero, with all readers
 * and producers drained. Tickets are local to this lifetime, never wire IDs.
 * The caller owns the immutable prepared label pair and its reader lifetime. */
struct publication {
    _Atomic uint32_t word;
};

uint32_t publication_begin(struct publication *);
bool publication_commit(struct publication *, uint32_t ticket);
bool publication_revoke(struct publication *, uint32_t ticket);
uint32_t publication_visible(const struct publication *);

#endif
