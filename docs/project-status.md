# Almost Universal project status

Updated December 2, 2026. Both tracks target the **SwitchBot W4600000 REV V06**.

## Release and bench status

### Send-only release

The `send-only` branch pairs **0.1.19** fixed-menu DSP firmware with **0.1.19** Home Assistant software. The DSP uses 112 sectors and runs alongside stock **v4.8 ARM and resources**. The handset navigates its menus locally and sends button presses. Home Assistant runs the bound actions. The handset cannot read Home Assistant state. [Release and installation guides](https://github.com/chstech1/almost-universal/tree/send-only)

Earlier Office builds controlled lights, a fan, blinds, curtains, and Vizio volume and mute. On December 2 the spare accepted the exact 0.1.19 DSP, restarted automatically, displayed Activities, and reconnected to the server running Home Assistant integration **0.1.17**. [Earlier hardware milestone](first-hardware-milestone.md)

**Remaining release checks.** Test the 0.1.19 Home Assistant integration and fixed DSP together, including the first press after wake or reconnect. Confirm actions in Home Assistant, observe passive KATA recovery on the exact build, and verify installation from a clean stock handset and HACS.

### Read/write firmware development

The `read-write` branch versions the development integration and experimental ARM and DSP firmware together as **0.2.17**. The remote will send actions to control devices and receive live state for the active page. The November 30 offline builds exercised state and artwork with a modeled link. A compatible physical loader, independent recovery, and a full board connection from Home Assistant through both cores to the display remain unverified. [State design](handheld-state-plan.md) · [Firmware source and test status](../firmware/read-write/README.md)

The development editor supports v1–v4 drafts, visual page links, templates, themes, 52 local icons, and explicit Home Assistant Live Test. Compare saved previews with the physical 240 × 320 screens. The saved revision 11 Music target omits mute state, so its Mute action is skipped. [Editor and export](handheld-menu-draft-v1.md)

### Remaining work

1. **Prove live state and recovery.** Qualify loader access and independent ARM recovery. Verify the board and resident match, then show one fresh Climate reading from Home Assistant through both cores to the physical display. Test stale replies, reset and cancellation before extending readouts to lights, fan, covers and media. [ARM decision and recovery evidence](arm-v48-climate-decision.md) · [Event protocol](handheld-event-protocol-plan.md)
2. **Finish the authored Office bench checks.** Confirm the saved revision, layout digest and binding fingerprint. Check Cover and Fan routes and finish TV and Music checks. Test pickup wake, a held key, rapid presses, the first press after sleep or reconnect, proxy disconnect and Core restart. Retain the known-good integration package and DSP rollback. Investigate early sleep and splash replay separately. [Bench setup and rollback](stock-arm-ble.md)
3. **Qualify deliberate page entry.** Use a disposable Home Assistant handler to verify one dispatch per deliberate page opening. Wake, Back, refresh, reconnect and redraw should produce zero entry actions. [Page-entry contract](handheld-page-entry-action.md)
4. **Qualify menu and artwork updates.** The editor compiles reachable pages, icons and themes into a local package. A live installer still needs compatibility checks, device readback, and interruption recovery. Measure usable LittleFS space and transfer headroom before testing images. [Package contract](handheld-menu-draft-v1.md#device-composition) · [Asset budget](handheld-asset-budget.md)
