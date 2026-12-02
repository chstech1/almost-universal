# OFFLINE · first v4.8 Climate reading on revision 11

**Retail flash readiness is blocked.** The matched ARM and DSP exchange passes in QEMU. The display-side relay also passed on the exact revision 11 navigation and renderer fixture. The verified revision 11 DSP and stock v4.8 ARM remain the device baseline. [Read/write firmware overview](../read-write/README.md)

## What passed

- The Xtensa fixture runs the stock input entry and exact revision 11 Home tile 3 route. Climate placement **5**, field **1** binds to a fresh visit using logical screen **4**. The test checks all 36 BOUND bytes, including the fixture-supplied configuration generation, UI instance, boot identity, and visit. The receiver accepts one 15- or 18-byte sequence-zero snapshot per current visit. [Receiver](receiver.c) · [Revision 11 QEMU fixture](r11_fixture.inc)
- The DSP uses the existing Room temperature heading and value labels at children 5 and 6. Their stock setter calls reach QEMU label-copy shims. The value label displays **68.0°F**, **−0.5°C**, or **Unavailable**. The 26-byte APPLIED is generated after both setters succeed at the modeled publication boundary. The stock font's Latin-1 map contains the degree glyph and the widest checked numeric value fits in 83 of the label's 212 pixels. [Executable and glyph audit](audit_r11.py)
- Back and reopen dropped a queued reply for the old visit. Observed disconnect or reset, reused visit numbers across an activation change, stale DSP boot and configuration, a reused nonce, missing label publication, duplicate delivery, and a revoke before publication were exercised. The five-second pending deadline passed at 4,999 ms across clock rollover and rejected delivery at 5,000 ms. The caller must close timed-out visits and serialize revocation with publication.
- The separate Arm Cortex-M3 and Xtensa QEMU processes exchanged BOUND and OPEN. The existing Home Assistant provider read the fixture registry after each OPEN. **66.0°F**, **−0.5°C**, and **Unavailable** each produced one matching receipt returned through ARM. The pair uses simulator I/O for transport and a modeled publication callback.
- The revision 11 smoke still produced all 24 exact action frames. The rebuilt in-memory DSP matched all 458,540 authored bytes. The unchanged archive passed the existing offline updater preflight with CRC `e822a372`. Its SHA-256, stock archive, saved layout, and action pin were checked before and after.

## Placement and platform blockers

| Boundary | Exact evidence and remaining work |
| --- | --- |
| Executable space | Xtensa GCC reports 1,040 bytes of text and 50 bytes of read-only data, with no undefined symbols. The exact r11 factory, Audio, Fan, and shell intervals have 10, 1, 14, and 11 bytes left. Even counting the separate 212-byte tail below the existing 112-sector limit, the receiver alone does not fit. A reviewed new location or measured reduction must also accommodate the route, IPC, and display adapters. The range beyond `0x70000` lacks a qualified execution and rollback path. |
| Runtime state | The object adds no static writable section. A caller allocates a **60-byte view**, **44-byte scope** for each retained handoff, and **52-byte current grant**. The largest individual receiver frame is **64 bytes** before callees and platform callbacks. The existing word at `0x18342c` is occupied by revision 11 menu state. The adjacent stock zero-fill region and embedded LVGL heap have no verified allocation for Climate. The audit checked the unchanged entry pointer, initialized-data and IRAM copy records, IRAM copy bytes, authored zero-fill start, and heap bounds. |
| Authorization and transport | Retail ARM still needs authenticated per-incarnation writer provenance, verified profile and generation negotiation, and registered bounded awake IPC. BOUND and APPLIED are larger than one legacy 20-byte notification value. The logical fixture supplies framing and truthful scope. It does not qualify an on-air opcode or physical IPC ABI. |
| UI and reset | The exact r11 draw repaints the fallback value on redraw. The fixture demonstrates reusing the cached current-visit text without another receipt. Linking that into the display UI task requires a verified grant and a publication fence through physical flush. An abrupt ARM reset invisible to the DSP can still allow stale paint, even if ARM later rejects the receipt. DSP-only restart requires a new boot/session and drained work. [Physical publication limits](../arm-v48-climate-offline/publication-proof/README.md#reset-and-visible-publication) |
| Recovery | Existing KATA recovery was exercised with a working ARM. Independent recovery after pre-start ARM failure or interrupted selector writes remains unverified. [Independent recovery criteria](../../docs/arm-v48-climate-decision.md#evidence-that-would-establish-independent-recovery) |

Payload staging, menu updates, icons, and photos belong to a separate bulk transaction. The receiver operates only on this one bounded read-only field.

## Reproduce and verify

From the SwitchBot workspace, with the revision 11 compiler, Pillow, Xtensa QEMU, and Cortex-M3 QEMU installed:

```sh
sh ununiversal-remote/firmware/dsp-v48-climate-offline/replay.sh
XTENSA_PREFIX="$HOME/Library/Arduino15/packages/esp32/tools/esp-x32/2507/bin/xtensa-esp32-elf" \
  python3 -B ununiversal-remote/firmware/arm-v48-climate-offline/first-visit-OFFLINE/verify.py --both-targets
```

The first command reconstructs the revision 11 patch chain in scratch, compiles the receiver, and augments the existing QEMU smoke runner. The bench-workspace scripts require locally retained revision 11 artifacts. For a fixture that builds from tracked source and separately obtained SDK headers, use the [0.2.17 read/write test](../read-write/README.md#verify-the-dsp-protocol-fixture).
