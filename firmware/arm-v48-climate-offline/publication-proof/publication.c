#include "publication.h"

enum { CLOSED, PREPARING, VISIBLE };
static const uint32_t last_ticket = UINT32_MAX >> 2;

_Static_assert(sizeof(struct publication) == 4 && _Alignof(struct publication) >= 4,
               "requires one aligned 32-bit publication word");

uint32_t publication_begin(struct publication *p)
{
    uint32_t expected = atomic_load_explicit(&p->word, memory_order_acquire);
    uint32_t previous = expected >> 2;
    if ((expected & 3) != CLOSED || previous == last_ticket)
        return 0;
    uint32_t ticket = previous + 1;
    uint32_t preparing = (ticket << 2) | PREPARING;
    return atomic_compare_exchange_strong_explicit(&p->word, &expected, preparing, memory_order_acq_rel,
                                                   memory_order_relaxed)
               ? ticket
               : 0;
}

bool publication_commit(struct publication *p, uint32_t ticket)
{
    if (!ticket || ticket > last_ticket)
        return false;
    uint32_t expected = (ticket << 2) | PREPARING;
    uint32_t visible = (ticket << 2) | VISIBLE;
    return atomic_compare_exchange_strong_explicit(&p->word, &expected, visible, memory_order_acq_rel,
                                                   memory_order_relaxed);
}

bool publication_revoke(struct publication *p, uint32_t ticket)
{
    if (!ticket || ticket > last_ticket)
        return false;
    uint32_t closed = ticket << 2;
    uint32_t expected = closed | PREPARING;
    if (atomic_compare_exchange_strong_explicit(&p->word, &expected, closed, memory_order_acq_rel,
                                                memory_order_relaxed))
        return true;
    if (expected != (closed | VISIBLE))
        return false;
    /* Publication won first. Retire exactly that ticket without closing its successor. */
    return atomic_compare_exchange_strong_explicit(&p->word, &expected, closed, memory_order_acq_rel,
                                                   memory_order_relaxed);
}

uint32_t publication_visible(const struct publication *p)
{
    uint32_t word = atomic_load_explicit(&p->word, memory_order_acquire);
    return (word & 3) == VISIBLE ? word >> 2 : 0;
}
