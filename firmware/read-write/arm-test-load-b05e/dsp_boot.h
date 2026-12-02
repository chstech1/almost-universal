#ifndef B05E_DSP_BOOT_H
#define B05E_DSP_BOOT_H
#include <stdbool.h>
#include <stdint.h>
/* One startup from reset. Only the embedded, build-pinned two-segment SDK
 * runtime can be selected. Packet handlers cannot call the startup API. */
bool dsp_boot_start(void);
bool dsp_boot_entry_sent(void);
bool dsp_boot_app_ready(void);
void dsp_boot_note_app_ready(void);
void dsp_boot_continue(void);
#endif
