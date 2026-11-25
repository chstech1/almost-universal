# Home Assistant activity remote

The write-only beta pairs a fixed-profile DSP with stock v4.8 ARM. Use Home Assistant to bind its physical controls, or use Menu Builder to design, preview and export drafts. [Beta setup](write-only-beta-home-assistant.md) · [Firmware compatibility](write-only-beta-firmware.md)

## Set up the menu editor

1. Copy the repo’s `custom_components/ununiversal_remote` folder into your Home Assistant config directory under `custom_components`, then restart Home Assistant.
2. In **Settings → Devices & services**, add **Almost Universal**. Give your remote an ID such as `living_room`.
3. Open **Remote Menus** in the sidebar. Use **Fixed bindings** for the command-only handset. Open **Menu Builder** for the Page Designer, Flow Design and Preview & Test workspaces.
4. Try the draft in the preview, then save it. The preview follows navigation and shows the action that would run. Saved menus are kept in Home Assistant and restored on restart.

Any binding can open a screen, run an action, or do both. The action choices include toggling a light or switch, running a Home Assistant script, activating a scene, or adjusting a thermostat. Bluetooth actions run in Home Assistant. Use a Home Assistant script for IR through an HA-managed blaster, or use the named IR command for the legacy MQTT simulator. A script can coordinate several devices.

<details>
<summary>See the Remote Menus editor and four-key preview</summary>

![Remote Menus editor with TV, Lights, and Temp assigned to the first three soft keys](../images/remote-menus-preview.jpg)

</details>

In the **Climate** template, choose a thermostat for the Home Assistant preview and draft actions. The fixed-profile beta handset shows a Climate placeholder.

## Preview the approved handheld menu

Open the [offline handheld draft](../tools/handheld-menu-preview.html) from the checked-out repository, or use **Handheld draft** in a development copy of Remote Menus with the standard profile. The editor starts with the [approved Activities and TV layout](handheld-menu-spec.md). Edit titles, tile destinations, and Home Assistant targets. TV keys can use a Home Assistant script per command. Leave a TV shortcut label empty to hide its caption. **Download draft** saves these settings as a `handheld-draft-v1` JSON file.

In Menu mode, the physical Back key restores the last screen and its focus. In TV mode, physical Back and Home preview TV commands, and D returns locally with or without the simulated link. The preview uses sample states. Draft JSON is for design review and firmware handoff. Saved remote menus, URM1 export, and the stock bench entry use their existing profiles.

## Connect a Bluetooth handheld

Use a connectable Home Assistant Bluetooth adapter or an active ESPHome Bluetooth proxy. In **Configure**, select **Stock ARM v4.8 · Almost Universal handheld** and match the address and manufacturer identifier to the same handset. Start with one reversible action under **Fixed bindings**. [First press and reconnect check](write-only-beta-home-assistant.md#connect-and-test-the-fixed-beta-dsp)

### Bluetooth wire contract

This is the historical replacement-ARM URM1 prototype. The command-only beta uses the [stock v4.8 event contract](../firmware/dsp-v48/PROTOCOL.md#almost-universal-handheld-staging-contract).

The service UUID is `13f70001-7e61-4c69-9a28-9d39a8d01001`. Replace `0001` with `0002` for the control characteristic (write with response), `0003` for input notifications, and `0004` for status reads. Integers are little-endian. Home Assistant uses control writes up to 20 bytes for the minimum ATT MTU.

- **Menu** starts with `URM1`, screen count (u16), and home index (u16). Screens are sorted by ID and use one-based indices. Each screen contains title, static body, and four captions (one byte of UTF-8 length before each string), followed by twenty u16 destinations in control ID order. A zero destination stays on the screen. Maximums are 8,192 bytes, 64 screens, and 64/255/32 UTF-8 bytes for title/body/caption.
- **Revision** is the first eight bytes of SHA-256 over the normalized menu serialized as compact UTF-8 JSON with sorted keys. The hash includes Home Assistant action bindings and trigger choices.
- **Input** is `<IHBb`: source screen before navigation, control ID (1–19 are the firmware key profile indices plus one, 20 is the wheel), kind (1 press, 2 release, 3 hold, 4 repeat, 5 turn, 6 item activation), and signed wheel steps. The HA event `ununiversal_remote_input` exposes these as `screen_id`, `control_id`, `button_id`, `kind`, and `wheel_steps` along with `remote_id`. Disconnected input stays local.
- **Status** is `<BB8sI`: version 1, active flag, revision, and current screen index. The central verifies status before accepting input after a connection or saved-menu change.
- **Control** begins with opcode `01` + revision and u16 total size, followed by `02` + u16 byte offset and data chunks, then `03` to commit. `04` + revision activates the session on every connection or menu change. `05` + u32 current screen index + u8 byte offset sends live thermostat text in UTF-8 segments. Offset zero replaces the current live text.

## MQTT and the simulator

The existing MQTT simulator remains available for development. The write-only handset beta uses direct Bluetooth.

Configure the built-in MQTT integration first for live presses. If you add MQTT after setting up the remote, reload **Almost Universal** from Devices & services. The editor preview also works during a broker disconnect.

```sh
python -m pip install paho-mqtt
python tools/simulate_remote.py mqtt.example.local living_room --username your-user
```

At the prompt enter `soft_1`, `soft_2`, or `soft_3` from Home to open TV, Lights, or Temp. Enter `soft_4` from an activity to return Home, or `ready` to request the current screen. Navigation replies include the measured MQTT round trip in the terminal. With a TLS-enabled broker use `--tls` and optionally `--port`.

All topics use the prefix `ununiversal_remote/<remote_id>/`. Use non-retained messages at QoS 0 and credentials scoped to the remote’s topics where the broker supports it.

| Topic suffix | Publisher | JSON example |
| --- | --- | --- |
| `ready` | Remote | `{}` |
| `press` | Remote | `{"screen_id":"home","screen_token":"ec5pizcYLrI","button_id":"soft_3"}` |
| `screen` | Home Assistant | `{"screen_id":"temp","screen_token":"sNqcF6A8cdw","title":"Temp","text":"Room 72°F\nHeat 68°F\nCool 74°F","buttons":{"soft_4":"Back"}}` |
| `ir` | Home Assistant | `{"command_id":"tv_power_off"}` |

Subscribe to `screen` and `ir` before sending `ready` on wake or reconnect. Each press carries the screen ID and token that were displayed at the time. Use `soft_1` through `soft_4`, `channel_up`, `channel_down`, `volume_up`, or `volume_down`. Blank shortcut slots stay empty. Keep the token with the screen. Navigation and saving generate a new token, and text updates reuse it. Home Assistant responds to a stale press with the current screen. The handheld can map IR command IDs to its locally stored codes when its IR path is ready.

## Verify the implementation

On a test Home Assistant server, assign a spare soft key on TV to a test script and confirm it runs from a live MQTT press. Check that the preview reports the script without running it. On Temp, assign the thermostat and heat actions, then verify that a rapid burst of Channel presses moves the heat target without changing the cool target. Test a reconnect and confirm that menus survive a Home Assistant restart.

Run the regression tests from the repository root. The Home Assistant tests used Core 2026.11.2, Python 3.14.3, and a host C compiler on the path. The Bluetooth tests compile the handheld's key sampler and menu runtime, then feed their notifications through the production Home Assistant dispatcher with a simulated switch.

```sh
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install 'homeassistant==2026.11.2'
python -m unittest discover -s tests -v
python -m unittest -v test_worws_ota
```

The stock-ARM Office bindings passed an initial hardware test. Repeat the key checks after a firmware update or reconnect. Measure button-to-display latency on the handheld, aiming for under 150 ms at the 95th percentile while connected. Measure the first press after sleep separately. [November 20 hardware results](progress-2026-11-20.md#verified-on-the-v06-spare)
