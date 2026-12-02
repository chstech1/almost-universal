# Home Assistant activity remote

The [Home Assistant setup](../README.md#set-up-home-assistant-for-development) covers the stock-ARM handheld bench profile and Menu Builder. This page documents the separate replacement-ARM URM1 prototype and its MQTT simulator.

## Legacy editor and preview

With an URM1 or MQTT-only profile, the default Home screen has TV, Lights, and Temp shortcuts. Open **Remote Menus**, assign an action, and use **Remote preview** to simulate it. The preview reports the action and navigation outcome. Saved menus persist in Home Assistant across restarts.

A binding can open a screen, run an action, or do both. Use a script or scene to coordinate multiple devices. On Temp, choose a thermostat before assigning temperature actions. In heat/cool mode, paired setpoints are sent together and queued steps use confirmed thermostat readings.

## Preview the approved handheld menu

The [standalone handheld preview](../tools/handheld-menu-preview.html) demonstrates the original Activities and TV design. For the current editor, use **Remote Menus → Menu Builder**. [Editor workflow](handheld-menu-draft-v1.md#home-assistant-editor)

## Connect a Bluetooth handheld

This section covers the replacement-ARM URM1 service. For a spare with stock ARM v4.8 and a DSP prototype, use the [Stock ARM BLE setup and deployment guide](stock-arm-ble.md).

1. Let Home Assistant discover the powered handheld using its Bluetooth integration. Use an existing connectable adapter or an active ESPHome Bluetooth proxy in range. [Home Assistant Bluetooth](https://www.home-assistant.io/integrations/bluetooth/) · [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy/)
2. Open the discovered **Almost Universal** integration. Optionally select a switch in **First switch** to start with a one-button Home menu. On an existing integration, choose the handheld from **Configure**. Keep **Bluetooth off** to continue with the MQTT simulator alone.
3. In **Remote Menus**, edit the shortcuts or open **More physical keys** to bind hardware controls on a screen. Soft key D and the hard Back key are editable. **Export saved menu** downloads the exact handheld menu as `menu-<revision>.urm`. When connected, the integration synchronizes the saved menu automatically.

For the first switch check on an existing installation, add a test screen or use an empty slot on an existing screen. Choose **Shortcut 1**, enter **Lights** as the label, set **Action** to **Toggle switch**, and pick a test switch. Choose **Press** under **Run action on**. Link the new screen from a free Home slot if needed, then save. Tap A once to toggle the light and a second time to restore it. Holding A and releasing it should produce one toggle in total. The preview simulates the result.

### Bluetooth wire contract

The service UUID is `13f70001-7e61-4c69-9a28-9d39a8d01001`. Replace `0001` with `0002` for the control characteristic (write with response), `0003` for input notifications, and `0004` for status reads. Integers are little-endian. Home Assistant uses control writes up to 20 bytes for the minimum ATT MTU.

- **Menu** starts with `URM1`, screen count (u16), and home index (u16). Screens are sorted by ID and use one-based indices. Each screen contains title, static body, and four captions (one byte of UTF-8 length before each string), followed by twenty u16 destinations in control ID order. A zero destination stays on the screen. Maximums are 8,192 bytes, 64 screens, and 64/255/32 UTF-8 bytes for title/body/caption.
- **Revision** is the first eight bytes of SHA-256 over the normalized menu serialized as compact UTF-8 JSON with sorted keys. The hash includes Home Assistant action bindings and trigger choices.
- **Input** is `<IHBb`: source screen before navigation, control ID (1–19 are the firmware key profile indices plus one, 20 is the wheel), kind (1 press, 2 release, 3 hold, 4 repeat, 5 turn, 6 item activation), and signed wheel steps. The HA event `ununiversal_remote_input` exposes these as `screen_id`, `control_id`, `button_id`, `kind`, and `wheel_steps` along with `remote_id`. Disconnected input stays local.
- **Status** is `<BB8sI`: version 1, active flag, revision, and current screen index. The central verifies status before accepting input after a connection or saved-menu change.
- **Control** begins with opcode `01` + revision and u16 total size, followed by `02` + u16 byte offset and data chunks, then `03` to commit. `04` + revision activates the session on every connection or menu change. `05` + u32 current screen index + u8 byte offset sends live thermostat text in UTF-8 segments. Offset zero replaces the current live text.

## Proposed shared handheld event format

The future event format preserves IDs for placed pages and controls and uses a session and sequence to identify each event. Home Assistant ties a state reply to a particular visit of a page. The same logical fields are planned for Bluetooth and a future MQTT adapter. [Handheld event and state protocol plan](handheld-event-protocol-plan.md)

## MQTT and the simulator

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
python -m pip install 'homeassistant==2026.11.2' 'paho-mqtt==2.1.0' 'aiousbwatcher==1.1.2' 'serialx==1.15.1' 'dbus-fast==5.0.22' 'aiohasupervisor==0.8.1'
python -m unittest discover -s tests -v
python -m unittest -v test_worws_ota
```

The stock-ARM Office bindings passed an initial hardware test. Repeat the key checks after a firmware update or reconnect. Measure button-to-display latency on the handheld, aiming for under 150 ms at the 95th percentile while connected. Measure the first press after sleep separately. [November 20 hardware results](first-hardware-milestone.md#current-evidence)
