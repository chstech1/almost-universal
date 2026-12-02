# Stock v4.8 Home Assistant bench setup

This workflow is for a W4600000 REV V06 already running a compatible custom DSP with stock v4.8 ARM and resources. Check the [current bench and release pins](project-status.md#release-and-bench-status) before changing either component. The stock handset needs a separate firmware installation to use these profiles.

## Associate the spare

1. Confirm the spare's stock normal-mode Bluetooth address and six-byte manufacturer ID. Use the [OTA CLI's status command](firmware.md#bluetooth-recovery-uploader) if you need a local version check.
2. In Home Assistant, add **Almost Universal** or open **Configure** on the existing entry. Select **Stock ARM v4.8 · Almost Universal handheld** for the handheld and Office builds. The older **A-marker bench** and **DSP key reports v1** profiles are for their matching DSP experiments only.
3. Enter the address and manufacturer ID. Use a connectable Home Assistant adapter or an active ESPHome Bluetooth proxy in range. The handheld profile disables MQTT. Wait for the Bluetooth handshake before testing.

## Verify one action

1. In **Remote Menus → Fixed bindings**, bind **Watch TV → A** to a spare switch or a disposable script and save. The fixed Office profile also supports its light, fan, blind, and curtain controls. Bindings are kept separately by profile.
2. Listen to `ununiversal_remote_input` in **Developer Tools → Events**. Open Watch TV on the physical remote and tap A once. Check for one `tv / soft_1 / press` event on `stock_v48_handheld` and one expected action. Press D and confirm local return without another action.
3. Use **Menu Builder** to edit and preview drafts. For compiled authored builds, follow the matching bench record for revision, layout, and binding verification. Drafts and fixed bindings are independent. [Editor workflow](handheld-menu-draft-v1.md#home-assistant-editor) · [DSP wire contract](../firmware/dsp-v48/PROTOCOL.md)

## Preserve rollback

Save the matching DSP and Home Assistant packages and back up the integration's config entry and storage. Disable the integration entry and verify Home Assistant releases Bluetooth before an authorized firmware session. On return, verify normal Bluetooth, visible navigation, and the intended recovery check before enabling the entry. To roll back, restore the paired DSP and integration build, select its matching profile, then retest one disposable action. If the integration cannot load, restore its config and code together from the Home Assistant backup. [Stock firmware recovery procedure](firmware.md#rehearse-the-stock-rollback)
