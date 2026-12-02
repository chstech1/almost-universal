# Almost Universal

**Making the SwitchBot Universal Remote live up to its name.**

We're turning a SwitchBot Universal Remote (W4600000) into a Home Assistant activity remote. The handset runs its own menus and sends button presses to Home Assistant over Bluetooth.

## Send-only 0.1.20

The 0.1.20 firmware and Home Assistant integration target the **W4600000 REV V06** with stock **v4.8 ARM and resources** and the matching command-only display firmware. The handset sends button events over Bluetooth and Home Assistant runs the assigned actions. The ARM retains stock KATA recovery and the stock updater.

Home Assistant can edit and preview draft menus and run explicitly enabled test actions. Draft exports are files. Live device status, artwork and menu delivery to the handset are part of separate read/write development.

Start with the [matching firmware and compatibility guide](docs/send-only-firmware.md) and the [Home Assistant setup guide](docs/send-only-home-assistant.md). Pairing a stock handset alone does not install the command-only display firmware. [Version history](CHANGELOG.md)

The **0.2.x** track develops firmware and a Home Assistant integration for two-way data. Its first physical milestone is a live Climate reading. [Read/write development](https://github.com/chstech1/almost-universal/tree/read-write)

![Component side of the opened SwitchBot Universal Remote, showing the battery and V06 main board](images/component-side.jpg)

## Current hardware milestone

The V06 spare ran a custom DSP menu alongside stock v4.8 ARM Bluetooth and recovery firmware. Physical buttons controlled an office light, a fan, a blind, paired curtains, and Vizio volume and mute through Home Assistant Bluetooth with MQTT off. These results are from earlier bench builds. [Bench evidence](docs/first-hardware-milestone.md#current-evidence)

| Activities | Room controls | Blinds | Watch TV |
| --- | --- | --- | --- |
| ![Activities on the physical remote](images/bench-activities.jpg) | ![Room controls on the physical remote](images/bench-room-controls.jpg) | ![Blinds with Open, Close, and Stop](images/bench-blinds.jpg) | ![Watch TV and its four soft-key captions](images/bench-watch-tv.jpg) |

These bench photos show screen development during the session. The later Office build added separate Blinds and Curtains pages under Covers and a Fan page.

## Try the offline tools

Use Python 3.11 or newer for the OTA CLI. ZIP inspection and the uploader's unit tests use the standard library. The dependencies below enable BLE scanning and serial capture. The [DSP source builds](firmware/dsp-v48-native-menu/patches/README.md) list their own tooling and rebuild the tested menu from a local stock v4.8 package.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v test_worws_ota
python worws_ota.py inspect /path/to/WoRWS_freq_app_V48.zip
```

On macOS, run `python worws_ota.py scan --normal` to find a running remote or `python worws_ota.py scan` to find one already in recovery mode. SwitchBot's app recovery clears previously synced devices. [SwitchBot firmware recovery](https://support.switch-bot.com/hc/en-us/articles/25438735905943-How-to-Recover-the-Firmware-of-SwitchBot-Universal-Remote)

## Build menus in Home Assistant

Copy `custom_components/ununiversal_remote` into your Home Assistant config directory under `custom_components` and restart Home Assistant. Add **Almost Universal** under **Settings → Devices & services → Add integration**, then open **Remote Menus** in the sidebar. Use **Fixed bindings** for the matching fixed firmware profile. **Menu builder** saves, imports, exports, and previews draft layouts in Home Assistant.

Home Assistant can use an existing Bluetooth adapter or active proxy. Select the profile that matches the installed DSP. This release uses direct Bluetooth with MQTT off. [Stock handheld setup](docs/stock-handheld-ha.md)

Choose **v0.1.20** when installing this integration through HACS. The installation guide also covers a manual setup. [HACS custom repositories](https://www.hacs.xyz/docs/faq/custom_repositories/)

## Explore the project

- [Almost Universal handheld design guide](docs/handheld-menu-spec.md)
- [First Home Assistant hardware milestone and recovery checklist](docs/first-hardware-milestone.md)
- [Teardown photos, UART findings, and the complete U6 flash map](docs/hardware-and-dumping.md)
- [Stock image analysis, Bluetooth uploader, and custom firmware experiment](docs/firmware.md)
- [Home Assistant integration, menu preview, and transport](docs/remote-design.md)
- [SHA-256 manifest for the reference downloads](docs/SHA256SUMS)

The repository contains project-authored tools, notes, and bench photos. Vendor ZIPs, modified binaries, device dumps, and raw logs stay local.
