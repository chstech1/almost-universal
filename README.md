# Almost Universal

Almost Universal turns a SwitchBot Universal Remote (W4600000 REV V06) into a Home Assistant activity remote. The handheld renders its own menus and sends button events over Bluetooth. Home Assistant owns the action bindings and stores editable drafts.

![SwitchBot Universal Remote V06 main board and battery](images/component-side.jpg)

## Read/write development 0.2.17

The `read-write` branch tracks **0.2.17** for both the development Home Assistant integration and the experimental ARM and DSP firmware. The goal is to control devices from the remote and display live Home Assistant state. The first physical milestone is a fresh Climate reading on the V06 display. The firmware here is for offline development. [Firmware source and test status](firmware/read-write/README.md) · [Project status](docs/project-status.md#readwrite-firmware-development)

The `send-only` branch tracks **0.1.19** for the firmware and Home Assistant integration. Its fixed menus run locally and send button events for Home Assistant to act on. The handset cannot read Home Assistant state. [Send-only release](https://github.com/chstech1/almost-universal/releases/tag/v0.1.19)

## Set up Home Assistant for development

1. On a development Home Assistant instance, install `custom_components/ununiversal_remote` under `custom_components` and restart Core. Open **Settings → Devices & services → Add integration → Almost Universal**. This package keeps the existing `ununiversal_remote` integration domain, so installing it into the same instance replaces the existing copy.
2. For a stock-ARM bench handset with a matching DSP, configure its Bluetooth address, manufacturer ID, and profile. Home Assistant can use a connectable Bluetooth adapter or an active Bluetooth proxy. [Stock handheld setup and rollback](docs/stock-arm-ble.md)
3. Open **Remote Menus**. Use **Fixed bindings** for the active bench profile. Use **Menu Builder** to create pages in **Page Designer**, connect them in **Flow Design**, and simulate the draft in **Preview & Test**. [Editor workflow and draft format](docs/handheld-menu-draft-v1.md#home-assistant-editor)

## Offline checks

From this repository, use Python 3.11 or newer to inspect a local package and run OTA tests. BLE scanning and serial capture require [the runtime dependencies](requirements.txt).

```sh
python3 -B -m unittest test_worws_ota
python3 -B worws_ota.py inspect /path/to/WoRWS_freq_app_V48.zip
```

- [Home Assistant regression tests, URM1, and MQTT simulator](docs/remote-design.md)
- [Firmware tools, compatibility, and stock recovery](docs/firmware.md) · [Stock download checksums](docs/SHA256SUMS)
- [Hardware photos, UART, and U6 capture](docs/hardware-and-dumping.md) · [November 20 hardware evidence](docs/first-hardware-milestone.md#current-evidence)
- [Handheld behavior and display design](docs/handheld-menu-spec.md) · [Template designs](docs/handheld-template-visual-contract.md)
