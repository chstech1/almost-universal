#ifndef B05E_BOARD_PAGE_H
#define B05E_BOARD_PAGE_H
#ifndef BRIDGE_OWNS_OUTBOX
#define BRIDGE_OWNS_OUTBOX 1
#endif
#include "radio.h"
/* Call only on the board task after enrollment, the matching display session
 * and its reset fence have all been established for this connection. */
bool board_page_activate(const struct transport_grant *grant);
void board_page_retire(void);
#endif
