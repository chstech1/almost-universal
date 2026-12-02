#ifndef FR5080_PAGE_MAILBOX_H
#define FR5080_PAGE_MAILBOX_H

#include "../page-data-OFFLINE/page.h"

/* Called by the application's mailbox dispatcher, with exclusive ownership of a
 * payload channel until submit (TX) or until capture returns (RX). The dispatcher
 * owns format selection, flow control and interrupt serialization. */
unsigned page_mailbox_stage(unsigned channel, const struct art_scope *source,
                            unsigned kind, const uint8_t *payload, unsigned length);
bool page_mailbox_capture(unsigned channel, unsigned length, const struct climate_session *active,
                          struct art_packet *copy);

/* On the source-built SDK pair, both application dispatchers reserve this data
 * format. No format byte comes from Bluetooth. Only call with a current, awake
 * activation from the board task that also owns retirement. */
enum { PAGE_SDK_APP_FORMAT = 12 };
bool page_mailbox_send(void *unused, const struct art_scope *source, unsigned kind,
                       const uint8_t *payload, unsigned length);
/* Use only after both directions of the peripheral and pending completion IRQs
 * have been reset/drained and the old session retired. */
void page_mailbox_after_reset(void);
bool page_mailbox_dispatch(unsigned format, unsigned channel, unsigned length,
                           const struct climate_session *active, struct art_packet *copy);

#endif
