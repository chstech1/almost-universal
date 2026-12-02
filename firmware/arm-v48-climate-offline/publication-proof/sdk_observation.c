/* SDK ABI observation only. This translation unit is built with short enums.
 * The other translation units retain the existing relay ABI. */
#include "gatt_api.h"
#include "observation.h"
#include <stddef.h>

_Static_assert(offsetof(gatt_msg_t, conn_idx) == 1 && sizeof(gatt_msg_t) == 16,
               "Recheck the archived SDK type against the v4.8 callback record");

static __attribute__((noinline)) void observe(const volatile gatt_msg_t *event,
                                              struct observed_write *out)
{
    out->index = event->conn_idx;
    out->length = event->param.msg.msg_len;
    out->bytes = event->param.msg.p_msg_data;
}

void sdk_write_observation(uint8_t index, uint8_t *bytes, uint16_t length, struct observed_write *out)
{
    const gatt_msg_t event = {.msg_evt = GATTC_MSG_WRITE_REQ,
                              .conn_idx = index,
                              .param.msg = {.msg_len = length, .p_msg_data = bytes}};
    observe(&event, out);
}
