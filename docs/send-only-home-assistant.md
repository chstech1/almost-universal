# Almost Universal 0.1.21 send-only for Home Assistant

**0.1.21 is the more mature send-only version.** The V06 runs a local menu and sends button presses to Home Assistant. Live entity readings on the handset are part of the separate 0.2.x read/write version, which is still in development. [Read/write development](https://github.com/chstech1/almost-universal/tree/read-write)

## Install

Use Home Assistant Core **2026.11.2 or newer**. Add `chstech1/almost-universal` to HACS as an **Integration** custom repository and choose **v0.1.21**. For a manual install, extract `almost-universal-ha-0.1.21.zip` from the release and copy `custom_components/ununiversal_remote` into the Home Assistant configuration's `custom_components` folder. Restart Home Assistant and add **Almost Universal** in **Settings → Devices & services**. [Release downloads](https://github.com/chstech1/almost-universal/releases/tag/v0.1.21) · [HACS custom repositories](https://www.hacs.xyz/docs/faq/custom_repositories/)

If you are upgrading, keep your existing integration entry. The domain `ununiversal_remote` still loads saved draft menus and fixed bindings. Select **Stock ARM v4.8 · Almost Universal handheld** on the entry to pair the V06. Use **Add integration** with a distinct remote ID for each additional handset. Legacy DSP users can use the fixed bindings with their matching firmware. [0.1.20 fixed-profile guide](https://github.com/chstech1/almost-universal/blob/v0.1.20/docs/send-only-home-assistant.md)

## Build and test a menu

- **Build a starter menu** places three or four device templates on Home. The seven templates are Watch TV, Music, Climate, Fan, Room Lights, Shades & Blinds, and Scenes. They suggest physical key actions based on what your selected device supports. **Template devices** refreshes suggestions and preserves manual overrides.
- In **Commands**, check one page or all pages, and repair unavailable entity targets. **Preview & Test** can simulate a press. Arming **Live Test** sends a real Home Assistant command.
- Turn on **Show Favorites on Home** to add a Favorites row. Use **Add to Favorites** on a configured command. **Button color** on a screen item or soft key can override its theme.
- **Export JSON** backs up the editable draft and entity bindings. **Export device package** saves the layout projection for offline use. The firmware workspace compiles the revision saved in Home Assistant.

## Flash the handset

The **Firmware** workspace in **Remote Menus → Menu builder** builds and flashes the saved draft over Bluetooth. The managed DSP opens Home on startup. Opening the last page after wake and displaying a logo only on cold starts are still under test. [First and subsequent firmware flashes](send-only-firmware-builder.md) · [V06 wake retention notes](../firmware/dsp-v48-display-check/RETENTION.md)
