#ifndef PAGE_DATA_H
#define PAGE_DATA_H
#include "art.h"
enum {
    PAGE_CONTROL = 4,
    PAGE_FRAME,
    PAGE_CTRL_BYTES = 12,
    PAGE_HEADER = 18,
    PAGE_FIELDS = 8,
    PAGE_VALUE = 48,
    PAGE_BODY = PAGE_FIELDS * (3 + PAGE_VALUE)
};
enum { PAGE_OPEN = 1, PAGE_CLOSE, PAGE_RESYNC };
enum { PAGE_SNAPSHOT = 0x21, PAGE_DELTA = 0x22 };
enum field_type { MISSING, BOOLEAN, NUMBER, ENUMERATION, TEMP, TEXT, POSITION };
enum page_result { IGNORED, PARTIAL, COMMITTED, NEED_SNAPSHOT };
struct field_value {
    uint8_t type, n, bytes[PAGE_VALUE];
};
struct page_state {
    struct art_scope scope;
    uint32_t revision, anchors[PAGE_FIELDS];
    uint32_t sequence, pending_sequence, floor, last_progress;
    uint16_t used, total;
    uint8_t page, mask, schema[PAGE_FIELDS], pending_kind;
    bool active, current, seen, retry_due;
    uint8_t staging[PAGE_BODY];
    struct field_value values[PAGE_FIELDS];
};
bool page_open(struct page_state *, const struct art_view *, uint32_t revision, uint8_t page,
               const uint8_t schema[PAGE_FIELDS], uint32_t now, uint8_t control[PAGE_CTRL_BYTES]);
bool page_control(struct page_state *, const struct art_view *, unsigned op,
                  uint8_t control[PAGE_CTRL_BYTES]);
bool page_tick(struct page_state *, const struct art_view *, uint32_t now,
               uint8_t control[PAGE_CTRL_BYTES]);
void page_leave(struct page_state *);
enum page_result page_receive(struct page_state *, const struct art_view *, const struct art_scope *,
                              const uint8_t *, unsigned, uint32_t monotonic_seconds);
bool page_position(const struct page_state *, unsigned slot, uint32_t monotonic_seconds,
                   uint32_t *seconds);
#endif
