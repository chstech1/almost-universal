# Almost Universal

**Making the SwitchBot Universal Remote live up to its name.**

We're turning a SwitchBot Universal Remote (W4600000) into a Home Assistant activity remote. The handset runs its own menus and sends button presses to Home Assistant over Bluetooth.

## Send-only 0.1.21

**The more mature track for everyday remote control.** The firmware targets the **W4600000 REV V06** with stock **v4.8 ARM and resources**. The remote renders its own menu and sends button presses over Bluetooth. Home Assistant runs the assigned actions. Design a menu with seven device templates, Favorites, and button colors, then build and flash it in Home Assistant over a Bluetooth adapter or ESPHome proxy. [Download 0.1.21](https://github.com/chstech1/almost-universal/releases/tag/v0.1.21) · [Home Assistant setup](docs/send-only-home-assistant.md) · [First and subsequent firmware flashes](docs/send-only-firmware-builder.md)

## Read/write development

The separate **0.2.x** track is still in development. It is where we are working on sending live Home Assistant state back to the remote, starting with a Climate reading. [Read/write branch](https://github.com/chstech1/almost-universal/tree/read-write) · [0.2.17 development snapshot](https://github.com/chstech1/almost-universal/tree/v0.2.17)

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

Install **v0.1.21** through HACS or use the integration ZIP from the release. Install **Firmware Compiler 0.1.2** on amd64 Home Assistant OS to build and flash a menu. Add **Almost Universal** under **Settings → Devices & services → Add integration**, then open **Remote Menus** in the sidebar. [Integration setup](docs/send-only-home-assistant.md) · [Compiler setup](docs/send-only-firmware-builder.md#install-or-upgrade-the-compiler-app)

## Explore the project

- [Almost Universal handheld design guide](docs/handheld-menu-spec.md)
- [First Home Assistant hardware milestone and recovery checklist](docs/first-hardware-milestone.md)
- [Teardown photos, UART findings, and the complete U6 flash map](docs/hardware-and-dumping.md)
- [Stock image analysis, Bluetooth uploader, and custom firmware experiment](docs/firmware.md)
- [Home Assistant integration, menu preview, and transport](docs/remote-design.md)
- [SHA-256 manifest for the reference downloads](docs/SHA256SUMS)

The repository contains project-authored tools, notes, and bench photos. Vendor ZIPs, modified binaries, device dumps, and raw logs stay local.
