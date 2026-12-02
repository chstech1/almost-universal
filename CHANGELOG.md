# Changelog

## 0.2.17

- Establishes the 0.2.x read/write development track for the Home Assistant integration and matched ARM and DSP firmware.
- Includes the menu editor, the offline page-data provider, the authenticated radio and mailbox relay, and the DSP state and artwork adapter.
- The first hardware milestone is a fresh Climate reading on the V06 display. Board transport, display startup, physical loading, and independent recovery need validation. [Firmware source and test status](firmware/read-write/README.md)

The 0.1.x branch provides the send-only firmware and integration. [Send-only 0.1.19](https://github.com/chstech1/almost-universal/releases/tag/v0.1.19)

Validation passed 72 Home Assistant tests, 17 OTA tests, and the native DSP protocol fixture with address and undefined-behavior sanitizers.
