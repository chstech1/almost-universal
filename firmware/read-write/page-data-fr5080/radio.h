#ifndef FR5080_PAGE_RADIO_H
#define FR5080_PAGE_RADIO_H

#include "../page-data-OFFLINE/bridge.h"

/* The earlier artwork-only port also exports a bridge.h. A mismatched caller
 * would reserve too little RAM for the v2 relay linked into the application. */
_Static_assert(sizeof(struct bridge)==3040, "page v2 requires the tested bridge layout with its outbox");

/* One service, serialized with GAP retirement and the board's IPC task. A
 * grant comes from the enrolled link and the awake DSP, never from ATT. */
bool page_radio_register(struct bridge *router);
bool page_radio_activate(const struct transport_grant *grant);
void page_radio_retire(const struct climate_session *ending);

#endif
