# Almost Universal 0.1.19 send-only for Home Assistant

## Install

Use Home Assistant 2026.11.2 or newer. Add `chstech1/almost-universal` to HACS as an **Integration** custom repository and select **v0.1.19**. For a manual installation, download and extract `almost-universal-ha-0.1.19.zip` from the GitHub release. Copy its `custom_components/ununiversal_remote` directory into your Home Assistant configuration's `custom_components` directory. Restart Home Assistant and add **Almost Universal** in **Settings → Devices & services**. A clean entry can open **Remote Menus → Menu Builder** immediately.

For an existing entry, keep its domain `ununiversal_remote` and entry in place. The update reads the previous fixed bindings and draft store. A legacy replacement-ARM, marker or v1 Bluetooth selection stays disconnected. Open **Configure** to select the supported stock profile. The MQTT simulator remains available separately for existing simulator setups. Tagged authored action authorization is session-only and must be enabled again after reload.

[HACS integration requirements](https://www.hacs.xyz/docs/publish/integration/) · [Home Assistant brand assets](https://contributors.home-assistant.io/core/integrations/brands/)

## Connect and test the fixed 0.1.19 DSP

1. Verify that your V06 has the exact fixed 0.1.19 DSP and stock v4.8 ARM described in the [firmware instructions](send-only-firmware.md). In the Almost Universal entry's **Configure** dialog, choose **Stock ARM v4.8 · Almost Universal handheld**. Enter the normal Bluetooth address reported by Home Assistant and the first six manufacturer-data bytes under company ID 2409 (`0x0969`). The same device must supply both. This profile uses a connectable Home Assistant Bluetooth adapter or active proxy and leaves MQTT off.
2. In **Remote Menus → Fixed bindings**, bind **Lights → A** to a disposable test switch and save. In **Developer Tools → Events**, listen for `ununiversal_remote_input`.
3. On the handset open **Room controls → Lights** and press A once. Expect one event for transport `stock_v48_handheld`, screen `lights`, and button `toggle`, and one switch transition. A repeated copy of that report on the same connection gets ignored. After reconnect, verify a fresh press produces one new event and one transition.
4. Assign the remaining fixed report slots as needed. The firmware handles screen navigation and captions. Climate and Scenes are placeholders on this DSP. The published profile needs no authored deployment manifest or service action.

## Design and test in Home Assistant

**Menu Builder** supports draft editing, Home Assistant entity readouts, simulated gestures, **Input select** actions, and opt-in **Live Test**. Simulation reads Home Assistant and shows what a gesture would do. Live Test executes the selected Home Assistant action after you arm it. **Export JSON** preserves the editable draft and entity bindings. **Export device package** downloads the portable layout for offline use without entity targets. The release provides no menu, image, settings or live readout uploads. Authored On entry can be designed and tested in Home Assistant. A stock link has no authored-menus activation acknowledgement.

If a separately verified command-only authored DSP build supplies an `authored_actions_v1` manifest, an administrator can explicitly enable it through `ununiversal_remote.handheld_actions` in **Developer Tools → Actions**. It requires a matching saved draft revision, layout, binding fingerprint, Bluetooth identity and tag. `status` checks readiness and `disable` ends the authorization. A saved edit or reload revokes the prior authorization. After reconnect, readiness waits for the first matching command. The fixed 0.1.19 DSP uses the fixed bindings above. The release ships no private manifest or template with preassigned Home Assistant entities.
