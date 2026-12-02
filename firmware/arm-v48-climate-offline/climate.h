#ifndef OFFLINE_CLIMATE_H
#define OFFLINE_CLIMATE_H

#include <stdbool.h>
#include <stdint.h>

enum {
    CL_NONCE = 16,
    CL_OPEN_SIZE = 14,
    CL_MAX_LOGICAL = 18,
    CL_MAX_BODY = CL_NONCE + CL_MAX_LOGICAL,
    CL_RECEIPT = 26,
    CL_TIMEOUT_MS = 5000
};

/* All structs are local API types. Only the explicitly sized byte arrays are records. */
struct climate_writer {
    uint32_t principal, generation;
    uint16_t connection;
};
struct climate_session {
    struct climate_writer writer;
    uint32_t dsp_boot;
    uint8_t nonce[CL_NONCE];
};
/* Trusted current state sampled by the adapter while serializing relay calls.
 * Principal is the enrolled HA identity. All booleans default to disabled.
 * A fresh session is required after loss of any negotiated capability. */
struct climate_context {
    struct climate_session session;
    uint32_t now_ms, ui_instance, granted_visit;
    bool opt_in, verified_peer, compatible_awake_dsp, coherent_fence;
};
enum climate_phase { CL_OFF, CL_IDLE, CL_BIND_VIEW, CL_READING, CL_ADMITTED, CL_SENT, CL_DONE };
struct climate_relay {
    struct climate_session session;
    uint32_t visit, ui_instance, opened_at;
    enum climate_phase phase;
    uint8_t used, total, body[CL_MAX_BODY];
};
/* Queue-owned copy filled at verified BLE ingress, never decoded from the wire. */
struct climate_fragment {
    struct climate_session session;
    uint32_t visit;
    uint8_t offset, total, length, bytes[CL_MAX_BODY];
};
enum climate_admission { CL_REJECT, CL_PARTIAL, CL_COMPLETE };

/* Initialize the relay to zero. The platform owns the serialized lifetime and expiry
 * timer, stack-authenticated writer lookup, ordered DSP grant/revoke, and fresh nonce.
 * Never construct any of these identities from a command's contents. */
bool climate_enable(struct climate_relay *, const struct climate_context *);
void climate_tick(struct climate_relay *, const struct climate_context *);
void climate_retire(struct climate_relay *, const struct climate_session *);
bool climate_close(struct climate_relay *, const struct climate_session *, uint32_t visit);
uint32_t climate_open(struct climate_relay *, const struct climate_context *,
                      const struct climate_session *, uint32_t dsp_ui_instance);
bool climate_ready(struct climate_relay *, const struct climate_context *,
                   const struct climate_session *, uint32_t visit, uint8_t open[CL_OPEN_SIZE]);
/* The adapter must recover the named transaction from EACH fragment or its uniquely
 * bound stream. Never stamp late bytes with the screen that happens to be current. */
bool climate_capture(struct climate_relay *, const struct climate_context *,
                     const struct climate_writer *stack_writer, bool verified_at_ingress,
                     const uint8_t target_nonce[CL_NONCE], uint32_t target_visit, unsigned offset,
                     unsigned total, const uint8_t *data, unsigned length,
                     struct climate_fragment *out);
enum climate_admission climate_consume(struct climate_relay *, const struct climate_context *,
                                       const struct climate_fragment *);
/* The adapter must conditionally copy into the awake DSP queue under the same grant.
 * It must not retain the pointer, wake the DSP, or call back into the relay. A DSP
 * presentation must recheck that grant where the complete label pair becomes visible. */
typedef bool (*climate_send_fn)(void *, const struct climate_session *, uint32_t visit,
                                const uint8_t *logical, unsigned length);
bool climate_deliver(struct climate_relay *, const struct climate_context *, climate_send_fn, void *);
/* Output belongs to the caller and is valid only on success on the same verified link. */
bool climate_applied(struct climate_relay *, const struct climate_context *,
                     const struct climate_session *dsp_source, const uint8_t *receipt, unsigned length,
                     uint8_t forward[CL_RECEIPT]);
#endif
