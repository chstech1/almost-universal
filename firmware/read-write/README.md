# Almost Universal 0.2.17 read/write firmware

This development snapshot pairs the experimental FR5080-family ARM and DSP code with the Almost Universal 0.2.17 Home Assistant integration. The target is the SwitchBot Universal Remote W4600000 REV V06. The first on-device milestone is to open Climate and see a fresh Home Assistant temperature on the handset.

| Component | Scope |
| --- | --- |
| ARM | The board prototype starts the paired DSP runtime and provides the authenticated Bluetooth page-data service. [Board startup](arm-test-load-b05e/) · [Radio and IPC](page-data-fr5080/) |
| DSP | The page adapter receives active-page state, retires it on Back or session loss, and renders data through a board display callback. The fixture also exercises artwork and stale-reply handling. [DSP adapter and fixture](page-data-fr5080/b05e-dsp/) |
| Home Assistant | The 0.2.17 custom component runs the menu editor and existing bench controls. The companion page-data provider resolves a screen's fields to Home Assistant entities in the offline harness. Production wiring of that provider into the handset connection is pending. [Custom component](../../custom_components/ununiversal_remote/) · [Prototype provider](page-data-OFFLINE/page_provider.py) |

## Verify the DSP protocol fixture

Use Clang and the header files from the pinned [MCU SDK](https://gitee.com/magicedward/fr5080/tree/6b8777ce2aae695cac7374e73e5a0583f8618487) and [DSP SDK](https://gitee.com/magicedward/fr5080-dsp/tree/775118d34977d4e4c4bc8516bfd0477b69f2d67d). From this directory, set `ARM_SDK` and `DSP_SDK` to the respective extracted roots and run:

```sh
set -eu
work=$(mktemp -d)
set -- -std=c11 -O1 -g -Wall -Wextra -Werror \
  -fsanitize=address,undefined -fno-sanitize-recover=all -DBRIDGE_OWNS_OUTBOX \
  -Ipage-data-OFFLINE -Iwindowed-art-OFFLINE -I../arm-v48-climate-offline \
  -I"$ARM_SDK/components/driver/include" \
  -I"$DSP_SDK/fr5080_user_code_xip/src/components/driver/include"
clang "$@" -Dpage_mailbox_stage=arm_stage -Dpage_mailbox_capture=arm_capture \
  -Dpage_mailbox_dispatch=arm_dispatch -Dpage_mailbox_send=arm_send \
  -Dpage_mailbox_after_reset=arm_after_reset \
  -c page-data-fr5080/mailbox.c -o "$work/arm-mailbox.o"
clang "$@" -DPAGE_DSP -DNATIVE_TEST page-data-fr5080/mailbox.c \
  page-data-fr5080/b05e-dsp/page_port.c page-data-fr5080/b05e-dsp/fixture.c \
  page-data-OFFLINE/page.c windowed-art-OFFLINE/dsp.c "$work/arm-mailbox.o" \
  -o "$work/page-data-test"
"$work/page-data-test"
```

The November 30 offline runs also exercised the source-built ARM startup and the matched DSP code in QEMU. The ARM links against the pinned SDK runtime. The DSP layout ELF uses an inert entry. The physical loader, independent recovery, peer enrollment, key input and display binding all need board validation before assembling a handset image. This snapshot ships project source for development. [State plan](../../docs/handheld-state-plan.md) · [Loader and recovery decisions](../../docs/arm-v48-climate-decision.md)
