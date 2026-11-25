# Stock ARM and DSP bench protocol

This milestone uses the W4600000 REV V06 stock v4.8 ARM and its normal-mode SwitchBot BLE service. Home Assistant owns action bindings. The versioned DSP candidate starts with a local fallback menu and keeps menu state in RAM. The separate DSP A-marker candidate has passed the physical transport check.

## BLE transport and first bench marker

- Normal service `cba20d00-224d-11e6-9fb8-0002a5d5c51b`. The Mac verifier also accepts `0000fd3d-0000-1000-8000-00805f9b34fb` when it exposes the same characteristics.
- Host writes use `cba20002-224d-11e6-9fb8-0002a5d5c51b`. Subscribe to `cba20003-224d-11e6-9fb8-0002a5d5c51b` first. The established stock baseline query is `57 00 00 00 02`. A normal response is 20 bytes, starts with `01 00 00 00`, and stores decimal 48 in byte 5 for v4.8. Use the observed characteristic write properties when choosing write-with-response.
- The first DSP bench image uses the exact ten-byte notification `7e 00 00 00 55 52 2d 41 2d 31` for A's initial press. The app-origin retry on the spare delivered two exact notifications for two fresh presses, with zero extra notifications on hold and release. [Bench outcome](README.md#bench-handoff)
- The stock DSP uses IPC tag 19 and a `0x302`-byte buffer. Its initial little-endian 16-bit length specifies the bytes to forward. The stock ARM's tag-19 handler copies the full buffer and passes the indicated length to its normal BLE sender. The unencrypted sender retains the first forwarded byte, inserts three zero bytes after it, and appends the remaining forwarded bytes. This is the envelope used below. Decode only exact matching frames from the configured remote's current connection. Discard other stock notifications.

## Version 1 key press notification

| Byte offset on air | Size | Value |
|---|---:|---|
| 0 | 4 | `7e 00 00 00` |
| 4 | 2 | ASCII `UR` |
| 6 | 1 | `01` protocol version |
| 7 | 1 | `01` key press |
| 8 | 1 | Source screen before any navigation. `01` Home, `02` Controls. |
| 9 | 1 | Control ID in the table below |
| 10 | 4 | Little-endian stock input-report timestamp. Its unit is unspecified. |

Home Assistant can deduplicate an exact `(screen, control, timestamp)` observed on the same connection. Reset that deduplication state on disconnect. The DSP only emits a press from a live stock companion initial-press report and holds no event for later retransmission. The two-screen action binding is **Controls, A, key press**. Keep Home A and Controls D free of action bindings because they navigate locally. Soft B and C remain labeled on the screen and have no local destination. Hard navigation keys generate messages and never navigate this fallback menu. The wheel is out of scope for this milestone.

| Control ID | Key | Control ID | Key |
|---:|---|---:|---|
| 1 | A | 11 | OK |
| 2 | B | 12 | Back |
| 3 | C | 13 | Home |
| 4 | D | 14 | KATA, reserved for stock behavior |
| 5 | On, reserved for stock power | 15 | Mute |
| 6 | Off, reserved for stock power | 16 | Volume up |
| 7 | Left | 17 | Volume down |
| 8 | Right | 18 | Channel up |
| 9 | Up | 19 | Channel down |
| 10 | Down | | |

Example Controls A press with stock timestamp `0x12345678` is `7e 00 00 00 55 52 01 01 02 01 78 56 34 12`.

### Almost Universal handheld staging contract

The separately staged handheld DSP uses the same 14-byte v1 envelope and stock tag-19 relay. It proposes source screen byte `03` for `tv` in a separate Home Assistant profile. It emits controls `01`–`03`, `07`–`0d`, and `0f`–`13` (hex). Hard Back and Home are TV IDs `0c` and `0d`. D is local and never produces a notification. On, Off and KATA retain stock handling. Wheel input and menu navigation have no custom reports in this stage.

For example, TV Back with timestamp `0x12345678` is `7e 00 00 00 55 52 01 01 03 0c 78 56 34 12`. The deployed Home/Controls profile accepts only screens 1 and 2. Menu action IDs, settings, editable captions and inbound state are outside this staged contract. [Approved menu behavior](../../docs/handheld-menu-spec.md)

### Fixed room controls

The command-only fixed profile uses the same 14-byte press envelope for Lights (screen `05`), Blinds (`06`), Curtains (`07`) and Fan (`08`). Lights and Fan emit A as control `01` for Toggle. Blinds and Curtains emit A, B and C as controls `01`, `02` and `03` for Open, Close and Stop. D and hard Back return locally on these pages. Room controls, Covers, Climate and Scenes generate no action reports. Watch TV uses the controls above.

Home Assistant stores fixed bindings by screen and control. It subscribes to notifications and sends the stock version query. The beta's fixed DSP keeps navigation and captions local. See the [command-only beta setup and firmware pins](../../docs/write-only-beta-firmware.md).

## Configuration capability

Menu Builder previews and exports are local artifacts. This stock-ARM profile accepts no menu, setting, image or entity updates from Home Assistant.
