#include <stdint.h>

struct observed_write {
    uint8_t index;
    unsigned length;
    const uint8_t *bytes;
};
void sdk_write_observation(uint8_t index, uint8_t *bytes, uint16_t length, struct observed_write *out);
