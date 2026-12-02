#ifndef B05E_DSP_PAGE_PORT_H
#define B05E_DSP_PAGE_PORT_H

#include "../mailbox.h"
#include "bridge.h"

/* Zero once at DSP boot. All methods run on the serialized UI task. */
struct b05e_page_port {
    struct art_view view;
    struct page_state page;
    struct art_receiver art;
    struct art_scope closing;
    uint8_t close_record[PAGE_CTRL_BYTES];
    uint8_t image[ART_PACKED_SIZE];
    bool announced, close_pending, resync, status_pending, artwork;
};

/* Board must supply the authenticated grant and retire it on every boundary.
 * The board drains both mailboxes before reset/re-arm, including pending IRQs.
 * Capture an immutable copy with page_mailbox_dispatch before RX channel release. */
bool b05e_page_activate(struct b05e_page_port *, const struct transport_grant *);
void b05e_page_retire(struct b05e_page_port *, const struct climate_session *);
bool b05e_page_open(struct b05e_page_port *, uint32_t revision, uint8_t page,
                   const uint8_t schema[PAGE_FIELDS], uint32_t now);
void b05e_page_back(struct b05e_page_port *);
bool b05e_page_request_art(struct b05e_page_port *, unsigned cap, unsigned window);
/* True requests one fresh redraw after a complete state commit or invalidation. */
bool b05e_page_receive(struct b05e_page_port *, const struct art_packet *, uint32_t now);
bool b05e_page_gap(struct b05e_page_port *, const struct art_scope *);
/* Tick drives bounded retries. True requests a redraw if current state expired. */
bool b05e_page_tick(struct b05e_page_port *, uint32_t now);

/* Redraw borrows data synchronously. Queued work stores scope by value and
 * calls back here at the commit boundary. The driver owns bus/reset fencing. */
typedef bool (*b05e_draw)(void *, const struct b05e_page_port *, uint32_t now);
bool b05e_page_redraw(const struct b05e_page_port *, const struct art_scope *,
                     uint32_t now, b05e_draw, void *);
bool b05e_page_art_row(const struct b05e_page_port *, unsigned row, uint8_t out[256]);

#endif
