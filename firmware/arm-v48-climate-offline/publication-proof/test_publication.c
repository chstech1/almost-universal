#include "publication.h"

/* The return code identifies the first failed assertion on both emulators. */
#define CHECK(expr)                                                                                    \
    do {                                                                                               \
        if (!(expr))                                                                                   \
            return __LINE__;                                                                           \
    } while (0)

int smoke_main(void)
{
    struct publication p = {0};
    uint32_t first = publication_begin(&p);
    CHECK(first == 1 && publication_begin(&p) == 0);
    CHECK(publication_visible(&p) == 0);
    CHECK(!publication_revoke(&p, 0));
    CHECK(!publication_commit(&p, first + (1u << 30)));

    /* Negative control: a separate front word can still be updated from a stale
     * validity check, even when the invalidation itself is already observable. */
    bool writer_checked = (atomic_load(&p.word) >> 2) == first;
    CHECK(publication_revoke(&p, first));
    volatile uint32_t split_front = 0;
    if (writer_checked)
        split_front = first;
    CHECK(split_front == first && publication_visible(&p) == 0);

    /* Same sequence of events; the actual commit's precondition and visible
     * ticket occupy one word. There is no second front-pointer write. */
    CHECK(!publication_commit(&p, first));
    uint32_t second = publication_begin(&p);
    CHECK(second == first + 1);
    CHECK(!publication_revoke(&p, first) && !publication_commit(&p, first));
    CHECK(publication_commit(&p, second));
    CHECK(publication_visible(&p) == second);
    CHECK(!publication_commit(&p, second) && publication_begin(&p) == 0);

    /* Negative control: a draw consumer may already have copied the old ticket. */
    volatile uint32_t draw_in_flight = publication_visible(&p);
    CHECK(publication_revoke(&p, second));
    CHECK(publication_visible(&p) == 0 && draw_in_flight == second);

    /* A physical reset hidden from the word leaves the old grant usable. */
    uint32_t third = publication_begin(&p);
    CHECK(third == second + 1 && publication_commit(&p, third));
    CHECK(publication_visible(&p) == third && publication_revoke(&p, third));

    /* Reinitialization is allowed only once queued writers AND readers are drained. */
    struct publication after_boot = {0};
    CHECK(publication_begin(&after_boot) == first);
    CHECK(publication_commit(&after_boot, first)); /* old ticket aliases after zero-init */
    atomic_store(&p.word, UINT32_MAX - 7u);        /* penultimate closed ticket */
    uint32_t last = UINT32_MAX >> 2;
    CHECK(publication_begin(&p) == last && publication_commit(&p, last));
    CHECK(publication_revoke(&p, last) && publication_begin(&p) == 0);
    return 0;
}
