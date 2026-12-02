#ifndef CLIMATE_OFFLINE_BRIDGE_H
#define CLIMATE_OFFLINE_BRIDGE_H

#include "page.h"

enum climate_record { VIEW_OPEN = 1, READING, APPLIED };
enum endpoint { FROM_HA, FROM_DSP };

/* These are local typed messages. Framing and transport identifiers belong to the platform. */
struct piece {
    uint32_t visit;
    uint8_t kind, total, offset, length, bytes[CL_MAX_BODY];
};
struct queued_piece {
    struct climate_session owner;
    struct piece message;
};
struct bridge {
    struct climate_session owner;
    struct queued_piece first, second;
#ifdef BRIDGE_OWNS_OUTBOX
    struct queued_piece outbox;
#endif
    struct art_packet art_queue[ART_WINDOW];
    struct art_scope status_owner;
    uint8_t status_bytes[ART_STATUS_BYTES], head, count;
    struct art_packet page_in;
    struct art_scope control_owner;
    uint8_t control[PAGE_CTRL_BYTES];
    bool on, artwork, status_pending, page_data, control_pending;
};
struct transport_grant {
    struct climate_session owner;
    bool opted_in, authenticated, compatible, awake, reset_fenced, artwork, page_data;
};

/* The platform supplies the original authenticated producer and a fresh activation after
 * any retirement. Operations and the nonblocking, conditional send callback are serialized.
 * Every fragment identifies its original target nonce/visit, including continuation bytes. */
bool bridge_enable(struct bridge *, const struct transport_grant *);
void bridge_retire(struct bridge *, const struct climate_session *ending);
bool bridge_post(struct bridge *, const struct transport_grant *, enum endpoint,
                 const struct climate_session *producer, const uint8_t target_nonce[CL_NONCE],
                 const struct piece *);
bool bridge_forward(struct bridge *, const struct transport_grant *);
#ifdef BRIDGE_OWNS_OUTBOX
bool bridge_stage(struct bridge *, const struct transport_grant *);
#endif
typedef bool (*deliver_piece)(void *, const struct queued_piece *);
bool bridge_send(struct bridge *, const struct transport_grant *, deliver_piece, void *);

bool bridge_data_post(struct bridge *, const struct transport_grant *, enum endpoint,
                     const struct climate_session *producer, const struct art_scope *original,
                     unsigned kind, const uint8_t *, unsigned length);
bool bridge_data_send(struct bridge *, const struct transport_grant *, enum endpoint from,
                     art_sink, void *);

#endif
