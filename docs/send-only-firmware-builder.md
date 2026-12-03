# Flash Almost Universal 0.1.21 from Home Assistant

**0.1.21 is the more mature send-only track.** The remote runs its own menu and sends button presses to Home Assistant. Home Assistant runs the assigned commands. Live entity states, such as room temperature or media playback, are part of the separate 0.2.x read/write track that is still in development. [Read/write development](https://github.com/chstech1/almost-universal/tree/read-write)

## Before the first flash

- Use a SwitchBot Universal Remote **W4600000 REV V06** on stock **v4.8**. For a first setup, use the stock handset's normal **No Devices** or setup screen. Use a charged handset with more than 20% battery and a connectable Home Assistant Bluetooth adapter or ESPHome Bluetooth proxy.
- Install the **0.1.21 send-only integration** on Home Assistant Core **2026.11.2 or newer**. Home Assistant OS on **amd64** can run the **Almost Universal Firmware Compiler 0.1.2** app packaged with this release. [Integration installation](send-only-home-assistant.md#install) · [Release downloads](https://github.com/chstech1/almost-universal/releases/tag/v0.1.21)
- Obtain the original SwitchBot `WoRWS_freq_app_V48.zip` and copy it unchanged to `/share/almost-universal/stock.zip` on the Home Assistant host. The expected SHA-256 is `dac9677e93d4190dccc25498971ad146fee4d8217b6f866138266c088e4ca44e`. Keep a copy for a full stock restore if needed. [Stock firmware reference](firmware.md#stock-reference-images)

### Install or upgrade the compiler app

1. Extract `almost-universal-firmware-compiler-0.1.2.zip` from the release into the local Home Assistant OS apps folder. The resulting app directory is `/addons/almost_universal_compiler`, with `config.yaml`, `Dockerfile` and `project` directly inside it.
2. Open **Settings → Apps → App store** and refresh the store. Install and start **Almost Universal Firmware Compiler** from **Local apps**. If you already use a compiler app, update that installation to **0.1.2** and check that one compiler is running against the shared jobs folder. [Home Assistant local app instructions](https://contributors.home-assistant.io/apps/first-app/)
3. If you prefer to package the app from the source tag, run `python3 tools/package_firmware_app.py /tmp/almost_universal_compiler` from the repository root with a fresh output directory. Copy the resulting directory into the local apps folder and follow step 2.

## First firmware flash

1. In **Settings → Devices & services → Almost Universal → Configure**, select **Stock ARM v4.8 · Almost Universal handheld**. Use your handset's normal Bluetooth address and the first six manufacturer-data bytes under company ID **2409** (`0x0969`) in the Home Assistant Bluetooth Advertisement monitor. These are the bytes after the company ID. Close the SwitchBot phone app if it is connected to the remote.
2. Open **Remote Menus → Menu builder**. Use the starter menu or create your own pages. Link device pages from Home, assign at least one Home Assistant button action on a reachable page, and select **Save draft**.
3. Open **Firmware** and choose **Automatic** or select a nearby connectable proxy under **Bluetooth adapter**. **Check readiness** checks the compiler, exact stock ZIP, saved layout and adapter selection. With a proxy selected, **Check proxy connection** verifies the normal Bluetooth connection and reports battery and signal.
4. With the remote awake on its normal stock screen, select **Update remote** once. Leave the remote near the adapter with **KATA and Reset untouched**. Home Assistant builds the DSP for this draft, runs its firmware checks and enters the stock updater over Bluetooth. The transfer writes the DSP and retains stock v4.8 ARM and display resources.
5. Allow up to three minutes for the remote to reconnect after its checksum passes. Once **Installed revision** matches the draft and the remote shows your menu, test one assigned physical button with a lamp or other test entity.

## Subsequent firmware flashes

1. Update the integration and compiler app if the release calls for it. Keep the existing Almost Universal entry and select the correct remote in **Remote Menus** when more than one is configured.
2. Edit and save the draft. With the remote awake on its normal Almost Universal menu near the chosen adapter, use **Firmware → Update remote**. **Save & update** from the page editor does both in one step. The stock updater opens and restarts the handset automatically.
3. Check the **Installed revision** and **Update history**. Test one assigned button after the menu returns. The installed commands are tied to their verified image. Further draft edits become active on the next successful update.

## Troubleshooting and rollback

- If the Bluetooth check fails before transfer, wake the handset, move it closer to the chosen adapter and run the check again. Keep KATA and Reset released during a normal update.
- If the checksum passed and the handset stays on the updater or the screen is blank after the return timeout, confirm what the remote shows before retrying. Use the stock recovery procedure if needed. A full stock recovery can clear previously synced SwitchBot devices. [SwitchBot recovery procedure](https://support.switch-bot.com/hc/en-us/articles/25438735905943-How-to-Recover-the-Firmware-of-SwitchBot-Universal-Remote) · [Tested full v4.8 restore](firmware.md#rehearse-the-stock-rollback)
- If **Restore firmware revision** is available, it reinstalls the previous verified image with its matching commands. The editable draft stays at its current revision. Keep matching job directories in `/share/almost-universal/jobs`.
- If commands are inactive after restarting Home Assistant or reloading the integration, run **Update remote** with the intended saved draft. Command authorization is held for the Home Assistant session.

The compiler writes the layout, wire-slot IDs, DSP-only ZIP and build log to `/share/almost-universal/jobs`. Home Assistant stores the entity bindings and signing key separately. Keep the job directory writable by Home Assistant and the compiler app only. The release includes the compiler sources and integration. The compiler builds a handset-specific DSP image from your local stock ZIP and saved layout.
