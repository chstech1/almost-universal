#include "activation.h"

static bool verified(const struct dsp_menu_record *record, const struct dsp_menu_ops *ops)
{
    return record && record->layout && record->generation && record->size &&
           record->size <= DSP_MENU_MAX_LAYOUT && record->size == record->declared_size &&
           ops && ops->verify && ops->verify(ops->context, record);
}

bool dsp_menu_restore(struct dsp_menu_activation *menu, const struct dsp_menu_record *builtin,
                      const struct dsp_menu_committed *committed, const struct dsp_menu_ops *ops)
{
    if (!verified(builtin, ops)) {
        menu->active = NULL;
        menu->generation_floor = 0;
        menu->writable = false;
        return false;
    }

    menu->active = builtin;
    menu->generation_floor = builtin->generation;
    menu->writable = committed != NULL;
    if (!committed || committed->generation <= builtin->generation)
        return true;

    menu->generation_floor = committed->generation;
    const struct dsp_menu_record *current = committed->current;
    const struct dsp_menu_record *previous = committed->previous;
    if (current && current->generation == menu->generation_floor && verified(current, ops))
        menu->active = current;
    else if (previous && previous->generation > builtin->generation &&
             previous->generation < menu->generation_floor && verified(previous, ops))
        menu->active = previous;
    return true;
}

bool dsp_menu_activate(struct dsp_menu_activation *menu, const struct dsp_menu_record *candidate,
                       const struct dsp_menu_ops *ops)
{
    if (!menu->writable || !candidate || candidate->generation <= menu->generation_floor ||
        !ops || !ops->publish || !verified(candidate, ops) ||
        !ops->publish(ops->context, candidate, menu->active))
        return false;

    menu->active = candidate;
    menu->generation_floor = candidate->generation;
    return true;
}
