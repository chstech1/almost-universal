#include "activation.h"

#include <assert.h>
#include <openssl/sha.h>
#include <stdio.h>
#include <string.h>

struct fake_storage {
    struct dsp_menu_committed committed;
    const struct dsp_menu_record *builtin;
    const struct dsp_menu_record *staged;
    bool interrupt_publish;
    unsigned publish_calls;
};

/* Fixture payload: one route destination byte and a NUL-terminated title.
   The fake renderer has route destinations 5 and 6. */
static bool verify_layout(void *context, const struct dsp_menu_record *record)
{
    (void)context;
    uint8_t digest[DSP_MENU_SHA256_SIZE];
    return SHA256(record->layout, record->size, digest) &&
           !memcmp(digest, record->layout_sha256, sizeof digest) &&
           record->size >= 3 && record->size <= 26 &&
           (record->layout[0] == 5 || record->layout[0] == 6) &&
           memchr(record->layout + 1, 0, record->size - 1) == record->layout + record->size - 1;
}

static struct dsp_menu_record record(uint32_t generation, const uint8_t *layout, size_t size)
{
    struct dsp_menu_record result = {
        .layout = layout,
        .size = size,
        .declared_size = (uint32_t)size,
        .generation = generation,
    };
    assert(SHA256(layout, size, result.layout_sha256));
    return result;
}

static bool publish(void *context, const struct dsp_menu_record *candidate,
                    const struct dsp_menu_record *last_good)
{
    struct fake_storage *storage = context;
    assert(candidate == storage->staged);
    assert(last_good == storage->builtin || last_good == storage->committed.current ||
           last_good == storage->committed.previous);
    storage->publish_calls++;
    if (storage->interrupt_publish)
        return false;

    storage->committed = (struct dsp_menu_committed){
        .current = candidate,
        .previous = last_good != storage->builtin ? last_good : NULL,
        .generation = candidate->generation,
    };
    storage->staged = NULL;
    return true;
}

static void expect_view(const struct dsp_menu_activation *menu, uint32_t generation,
                        const char *title, uint8_t destination)
{
    assert(menu->active && menu->active->generation == generation);
    assert(!strcmp((const char *)menu->active->layout + 1, title));
    assert(menu->active->layout[0] == destination);
}

int main(void)
{
    static const uint8_t home[] = "\005Home";
    static const uint8_t hub[] = "\006Hub";
    static const uint8_t damaged[] = "\006Rub";
    static const uint8_t bad_route[] = "\055Hub";
    static const uint8_t oversized[DSP_MENU_MAX_LAYOUT + 1];
    const struct dsp_menu_record builtin = record(11, home, sizeof home);
    const struct dsp_menu_record update = record(12, hub, sizeof hub);
    /* A binding-only activation keeps the exact layout and digest. */
    const struct dsp_menu_record binding_change = record(13, hub, sizeof hub);
    const struct dsp_menu_record repair = record(14, home, sizeof home);
    struct dsp_menu_record corrupt = binding_change;
    assert(sizeof damaged == sizeof hub);
    corrupt.layout = damaged;

    struct fake_storage storage = {.builtin = &builtin};
    const struct dsp_menu_ops ops = {&storage, verify_layout, publish};
    struct dsp_menu_activation running, restarted;
    assert(dsp_menu_restore(&running, &builtin, &storage.committed, &ops));
    expect_view(&running, 11, "Home", 5);

    struct dsp_menu_record truncated = update;
    truncated.size--;
    const struct dsp_menu_record invalid[] = {
        truncated, corrupt, record(12, bad_route, sizeof bad_route),
        record(12, oversized, sizeof oversized), builtin,
    };
    for (size_t i = 0; i < sizeof invalid / sizeof invalid[0]; ++i) {
        storage.staged = &invalid[i];
        assert(!dsp_menu_activate(&running, storage.staged, &ops));
        assert(running.generation_floor == 11 && storage.publish_calls == 0);
        expect_view(&running, 11, "Home", 5);
    }

    storage.staged = &update;
    assert(dsp_menu_restore(&restarted, &builtin, &storage.committed, &ops));
    expect_view(&restarted, 11, "Home", 5);  /* Abandoned complete stage at boot. */
    storage.interrupt_publish = true;
    assert(!dsp_menu_activate(&running, storage.staged, &ops));
    expect_view(&running, 11, "Home", 5);
    assert(dsp_menu_restore(&restarted, &builtin, &storage.committed, &ops));
    expect_view(&restarted, 11, "Home", 5);
    assert(storage.staged == &update && storage.committed.generation == 0);

    storage.interrupt_publish = false;
    assert(dsp_menu_activate(&running, storage.staged, &ops));
    expect_view(&running, 12, "Hub", 6);
    assert(dsp_menu_restore(&restarted, &builtin, &storage.committed, &ops));
    expect_view(&restarted, 12, "Hub", 6);
    assert(!memcmp(restarted.active->layout_sha256, update.layout_sha256, DSP_MENU_SHA256_SIZE));

    storage.staged = &binding_change;
    storage.interrupt_publish = true;
    assert(!dsp_menu_activate(&restarted, storage.staged, &ops));
    assert(dsp_menu_restore(&restarted, &builtin, &storage.committed, &ops));
    expect_view(&restarted, 12, "Hub", 6);

    storage.interrupt_publish = false;
    assert(dsp_menu_activate(&restarted, storage.staged, &ops));
    expect_view(&restarted, 13, "Hub", 6);
    assert(!memcmp(restarted.active->layout_sha256, update.layout_sha256, DSP_MENU_SHA256_SIZE));
    assert(storage.committed.previous == &update);

    storage.committed.current = &corrupt;
    assert(dsp_menu_restore(&restarted, &builtin, &storage.committed, &ops));
    expect_view(&restarted, 12, "Hub", 6);
    assert(restarted.generation_floor == 13);
    storage.staged = &binding_change;
    assert(!dsp_menu_activate(&restarted, storage.staged, &ops));
    expect_view(&restarted, 12, "Hub", 6);

    storage.staged = &repair;
    assert(dsp_menu_activate(&restarted, storage.staged, &ops));
    assert(storage.committed.previous == &update);  /* Retain the verified fallback. */
    expect_view(&restarted, 14, "Home", 5);
    assert(storage.publish_calls == 5);

    struct dsp_menu_record bad_previous = update;
    bad_previous.size--;
    storage.committed.current = NULL;
    storage.committed.previous = &bad_previous;
    assert(dsp_menu_restore(&restarted, &builtin, &storage.committed, &ops));
    expect_view(&restarted, 11, "Home", 5);
    assert(restarted.generation_floor == 14);

    assert(dsp_menu_restore(&restarted, &builtin, NULL, &ops));
    expect_view(&restarted, 11, "Home", 5);
    storage.staged = &repair;
    assert(!dsp_menu_activate(&restarted, storage.staged, &ops));
    assert(storage.publish_calls == 5);

    puts("DSP menu activation tests passed");
    return 0;
}
