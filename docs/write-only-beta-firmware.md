# Almost Universal command-only beta firmware

**W4600000 REV V06 with stock v4.8 ARM.** Use the fixed-profile DSP and select **Almost Universal · Stock ARM v4.8** (`stock_v48_handheld`) in Home Assistant. The DSP handles navigation locally and sends button events to Home Assistant, where bindings run actions. The integration subscribes to stock Bluetooth notifications and uses the stock firmware-version query. The handset has fixed captions and a Climate placeholder. Home Assistant sends no live values, images, settings or menus to the handset in this profile.

## Tested firmware and profile

The fixed profile is the exact image tested as **Office Controls**. Its screens and captions use generic device names, and its source has no user-specific bindings. On the V06 spare, the app-origin transfer wrote only `DSP.bin` at offset zero, returned `00 14 04 00` for the DSP CRC, and rendered the fixed menus after a plain Reset. Physical tests exercised Lights and Fan toggles, Blinds and Curtains Open, Close and Stop, and Watch TV volume and mute. The stock ARM and RES images stayed in place. The earlier full stock restore and passive KATA entry/return on other stock-ARM builds establish the recovery path. The exact fixed-profile build still lacks a separate passive KATA regression and an automatic-return observation. [Hardware evidence](first-hardware-milestone.md#current-evidence)

A later authored DSP passed a supervised transfer, passive KATA check and a subset of physical action tests with a privately paired layout and action map. The public beta uses the reproducible fixed profile. Menu Builder drafts, previews and exports remain in Home Assistant or in downloaded files. An export cannot be substituted for the fixed DSP ZIP or sent to the handset by this beta.

| On the handset | Command | Example binding in Home Assistant |
| --- | --- | --- |
| Room controls → Lights | A · Toggle | A disposable switch, a light or a script |
| Room controls → Fan | A · Toggle | A fan or a script |
| Room controls → Covers → Blinds or Curtains | A · Open, B · Close, C · Stop | A cover that supports those operations, or one script per key |
| Watch TV | Soft A–C and supported hard keys | Scripts or switches, for example a volume script on Volume + |

D returns locally from device pages. Hard Back also returns locally in room-device pages. In Watch TV, hard Back and Home are assignable TV commands and stay on that screen. Climate and Scenes are placeholders. Pressing OK to enter a page runs no bound action. The beta sends initial press events. Hold, release, wheel and page entry have no beta bindings, and the TV entry guard can suppress an immediate second OK. On, Off and KATA use their stock handlers. [Wire contract](../firmware/dsp-v48/PROTOCOL.md#almost-universal-handheld-staging-contract)

## Rebuild and verify offline

Use a clean checkout, Python 3.11 or newer, Pillow 12.1.1, `patch`, Espressif's little-endian Xtensa tools from esp-x32 2507, and QEMU system Xtensa. The verified rebuild used GCC 14.2.0 and QEMU 11.1.1. Obtain your own exact `WoRWS_freq_app_V48.zip` using the [stock reference and SHA-256](firmware.md#stock-reference-images). Run this from the repository root. All derived binaries stay in the temporary build directory.

```sh
set -e
stock=/absolute/path/to/WoRWS_freq_app_V48.zip
tools=${XTENSA_TOOL_PREFIX:-xtensa-esp32-elf}
native="$PWD/firmware/dsp-v48-native-menu"
patches="$native/patches"
splash="$PWD/images/handheld-splash-240-four-color.png"
build=$(mktemp -d)

python3 -B firmware/dsp-v48-display-check/build.py "$stock" "$build/display.zip" \
  --smoke --tool-prefix "$tools"
python3 -B "$native/build.py" "$build/display.zip" "$build/color.zip" \
  --handheld-color --smoke --tool-prefix "$tools"

mkdir -p "$build/base/firmware"
cp -R "$native" "$build/base/firmware/"
patch -p1 -d "$build/base" -i "$patches/handheld-factory-slot.QEMU-ONLY.patch"
patch -p1 -d "$build/base" -i "$patches/handheld-full-splash-cut.OFFLINE.patch"

cp -R "$build/base" "$build/stockops"
patch -p1 -d "$build/stockops" -i "$patches/handheld-splash-bypass-control.OFFLINE.patch"
patch -p1 -d "$build/stockops" -i "$patches/handheld-stock-ops-control.OFFLINE.patch"
python3 -B "$build/stockops/firmware/dsp-v48-native-menu/build.py" \
  "$build/color.zip" "$stock" "$splash" --stock-ops-control \
  --tool-prefix "$tools" --output "$build/stockops.OFFLINE.zip"

patch -p1 -d "$build/base" -i "$patches/handheld-office-controls.OFFLINE.patch"
python3 -B "$build/base/firmware/dsp-v48-native-menu/build.py" \
  "$build/color.zip" "$stock" "$build/stockops.OFFLINE.zip" "$splash" \
  --tool-prefix "$tools" --output "$build/fixed-controls.OFFLINE.zip"
python3 -B preflight_write_only_beta.py "$stock" "$build/stockops.OFFLINE.zip" \
  "$build/fixed-controls.OFFLINE.zip"
```

| Exact candidate property | Expected result |
| --- | --- |
| ZIP SHA-256 | `b887ffddbef82a7ff78b23ee867b2424d2ce530754de32ffa82d76d3d9d3263c` |
| Only member and size | `DSP.bin`, 458,540 bytes |
| DSP SHA-256 | `a114b96b245cd891562b7a6fb0956d62cedeb2231722ad3a7bfc270636517293` |
| FreqChip CRC | `d863c472` |
| DSP erase range | `[0x000000, 0x070000)`, 112 sectors of 4,096 bytes |

The preflight verifies the full stock rollback ZIP, both pinned DSP archives and members, the erase range and the exact allowed differences from the stock-operations control. It takes local file paths and exits without using Bluetooth. A clean rebuild reproduced the bench archive byte for byte. QEMU exercised the stock-renderer path, splash, input dispatch, room actions, TV packets, Back and stock delegation. Its temperature text test calls a drawing helper from the fixture. The handset has no inbound route to that helper. [Underlying source recipe](../firmware/dsp-v48-native-menu/patches/README.md)

## Cold setup and supervised installation

1. Check the board revision and have a stock v4.8 restore that you can carry out on this handset. Use the stock app workflow or the project's pinned full-stock restore when needed. After a restore, confirm normal v4.8 Bluetooth and a working display. An empty stock handset can show **No Devices / Set up in the app**. This is the stock page the fixed DSP wraps. The full restore may clear synced devices. [Stock recovery instructions](firmware.md#rehearse-the-stock-rollback)
2. Build and verify the fixed-profile package above. **A stock-only handset still requires a supervised DSP installation.** `worws_ota.py flash` restores the complete stock archive only. `flash-dsp` and `probe-recovery` stop before a radio session. The public installer does not accept this DSP. KATA + Reset can initiate an external-flash erase on the first recovery command, including a chip query. Use passive advertisement scans for identity checks. [Public uploader limits](firmware.md#bluetooth-recovery-uploader)
3. Once the pinned DSP is installed and shows **Activities**, release any phone or installer connection. Copy `custom_components/ununiversal_remote` to the Home Assistant configuration's `custom_components` directory and restart Home Assistant. In **Settings → Devices & services → Add integration**, select **Almost Universal** and enter a local remote ID. Open **Configure**, select **Almost Universal · Stock ARM v4.8**, and enter the normal Bluetooth address and the first six manufacturer-data bytes under company ID `2409` (`0x0969`) from Home Assistant's Advertisement monitor. Those bytes begin after the company ID. Use a connectable HA Bluetooth adapter or active proxy. Stock handheld mode keeps MQTT off.
4. Open **Remote Menus → Fixed bindings**, bind **Lights → A** to a disposable switch and save. Listen for `ununiversal_remote_input` in Developer Tools. Select **Room controls → Lights** on the handset, then press A once. Expect one `stock_v48_handheld` press event and one switch transition. Use D to return locally, then reconnect and check that the first fresh press works without replaying the previous one. A normal Bluetooth version reply alone establishes the ARM session only.

The supervised DSP-only run used a live stock v4.8 session above 20% battery. It matched a previously associated normal UUID, manufacturer data and distinct recovery UUID on the same Mac. It received the exact stock app-handoff ACK, closed normal GATT, observed a fresh matching recovery advertisement with KATA released, checked the DSP destination and final CRC, and checked the visible result. Those checks used a known, physically supervised V06 spare and a previously rehearsed full stock restore. To qualify a self-install path, repeat the workflow from an empty supported V06 using only released source. Verify that a new operator can establish the normal/recovery identity pair before writing, that timeout or ambiguous recovery never starts an erase, and that a failed first DSP boot can return to full working stock. The public branch retains the existing firmware write gates. [Related physical transfer and complete restore evidence](first-hardware-milestone.md#current-evidence)

No device transfer or Home Assistant change was performed for this release preparation.
