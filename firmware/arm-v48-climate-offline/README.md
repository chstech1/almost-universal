# OFFLINE · v4.8 ARM Climate relay

The freestanding Cortex-M3 relay completed one read-only Climate exchange per visit in QEMU. The paired ARM and Xtensa simulators stayed running throughout each exchange. The new object links into a synthetic MPS2 test program. The v4.8 retail ARM remains byte-exact. [Source](climate.c) · [Platform API](climate.h)

The November 22 platform test checked writer capture against the SDK callback type and measured the display publication operation on both cores. The report includes the remaining reset and placement gates and the first live test recipe. [Platform evidence](publication-proof/README.md)

## Executed on November 21, 2026

Six test methods passed. The test driver supplies the UI opening and authenticated platform context. ARM allocates a visit. The emulated DSP accepts its binding and display grant before ARM emits the 14-byte OPEN. The staged HA provider decodes that OPEN, reads the synthetic registry once for `climate.home`, and encodes its current temperature and unit or unavailable. The retail parser reference control returns its existing unsupported status for those logical bytes in every case. [Interop test](test_offline.py)

| HA input | Visible simulated value | Visible feedback | Matching receipts forwarded |
| --- | --- | --- | --- |
| 68 °F | 68.0°F | Empty | 1 |
| 21.5 °C | 21.5°C | Empty | 1 |
| −0.5 °C | −0.5°C | Empty | 1 |
| Missing current temperature | -- | No reading yet | 1 |

Each synthetic inbound record carries the activation nonce and the existing 18-byte or 15-byte logical snapshot. Ingress copies the verified writer, generation, DSP boot/session and visit with the bytes. Each fragment also names its source transaction. A fragment arriving after Back may have a valid current writer but still name the previous visit. The target transaction must come from the fragment or a uniquely bound stream. The two test chunks use at most 20 **body** bytes each. Metadata and on-air fragmentation remain an adapter responsibility.

Assembly accepts one ordered, bounded snapshot. Admission produces zero apply receipts. A separate conditional call hands the immutable logical bytes to an already-awake receiver. The DSP fixture runs the archived compact-header renderer against private labels and publishes the pair together. ARM forwards the exact 26-byte logical receipt once after matching its DSP source, activation, visit, sequence, availability, unit and signed value. The notification envelope and physical IPC operation remain unassigned.

Tests cover wrong writer, authentication, connection, generation, nonce and visit, a queued old tail that fits the next fragment's offset, malformed lengths and fields, overlaps, gaps, duplicate delivery, a busy receiver, Back, reconnect, session retirement, DSP restart with a surviving link, and expiry at 5,000 ms across clock rollover. A simulated revoke between private label writes or before publication produced zero visible writes. In the negative control ARM retired first and the DSP received no revocation edge. The DSP published **68.0°F** and ARM rejected its receipt. Physical reset ordering remains a gate.

## Build evidence

Apple Clang 21 targeted Cortex-M3 Thumb with `-Os -ffreestanding -fno-builtin`. QEMU 11.1.1 ran both processors. The module has no undefined symbols, allocator, storage interface, or device register references. Its sole outbound callback is the adapter's conditional, synchronous queue copy. The link map contains the new module and the synthetic semihost adapter.

| ARM measurement | Bytes |
| --- | ---: |
| Module text plus read-only data | 1,666 (1,650 + 16) |
| Relay instance, including one 34-byte body and session state | 84 |
| Current platform context | 48 |
| One queue-owned fragment, including copied bytes and provenance | 76 |
| Largest individual module stack frame | 32 |
| Largest internal call chain from disassembly and static stack reports | 48 |

The last figure covers capture, lifecycle check and session comparison. Platform callers, the IPC callback, interrupts and BLE stack are extra. The test adapter owns two fragment records. Production queue depth, allocated RAM and call-stack headroom require measurements.

The allowed change to the retail member is **zero bytes**. Its full 209,212-byte SHA-256 was `71a2b1e4a022df90f8ea4202150d8f41b20bb75d8cc879b0ce74c50f7becb7fe` before and after. The separate stock-only parser fixture checks its selected instruction spans against that member. The Xtensa fixture verifies its archived DSP digest before loading the renderer. Both reference simulators live in temporary OFFLINE scratch. The local fixture patch selects the stock control and adds simulator stdin for DSP test steps. The retained ARM object and ELF contain project code only. [Fixture changes](offline-fixtures.patch)

## Retail integration gates

| Boundary | Evidence still required |
| --- | --- |
| Normal GATT write callback → fragment/event queue → parser | Resolve the stack writer to the enrolled HA principal at ingress, attach its current generation through both copies, negotiate fragment transaction identity, and verify close/reconnect invalidation. The existing callback loses the writer index. A caller-supplied peer flag in this test is a platform contract. |
| Capability discovery, normal dispatch and awake DSP IPC | Establish a collision-free feature and receipt namespace, positive readiness on the pinned DSP, and a bounded non-waking conditional enqueue. Measure the stock service's cache/handle behavior and exercise legacy commands and key forwarding on the integrated pair. |
| Display commit and processor restart | Demonstrate a revoke source ordered with physical display publication even for abrupt ARM reset. Verify grant freshness after DSP restart and both label changes through panel flush. The test supplies that authority and uses synthetic boot generations. |
| Code placement, RAM and independent recovery | Establish ownership of executable space and RAM on the exact running pair. Verify a return to stock on matching hardware after failure before ARM startup or interrupted bank selection. Existing app-assisted restore covers a functioning ARM. |

Retail startup, KATA, the updater, bank selection, normal dispatch and key forwarding are outside the ELF. The input hash verifies binary preservation. Hardware behavior after a future integrated change remains unqualified.  · [Recovery criteria](../../docs/arm-v48-climate-decision.md)

## Reproduce locally

From this directory, with ARM-target Clang, LLD, both QEMU targets and the Xtensa ELF tools available, run the commands below. Set `XTENSA_PREFIX` to the installed Xtensa compiler prefix when it is outside PATH. The test reconstructs the two dependency-free HA provider modules from pinned local patches. Registry values and transport events are synthetic.

```sh
python3 -B build_offline.py
python3 -B test_offline.py -v
```

Compiled object SHA-256 is `aeee0fccbd857ab8a866b5ccc02eaac126bd93ba8f0c68488bf12d633b7d12a1`. Synthetic ELF SHA-256 is `8106614320bb28c86ef87542c65f64190ad85d010ba832258ccdecaf159c4166`.
