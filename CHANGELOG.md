# Changelog

## 0.1.20

- The send-only Home Assistant preview shows menu navigation and command assignments. It no longer displays live temperatures, playback metadata, power, position, volume, or other entity values.
- Page templates add commands. The editor keeps legacy readout definitions in saved drafts for compatibility.
- The handset uses the same fixed DSP image as 0.1.19. Existing 0.1.19 handsets can use the new integration directly.

## 0.1.19

### Send-only Home Assistant integration and DSP firmware

- Supported board and firmware are the SwitchBot Universal Remote W4600000 REV V06, stock v4.8 ARM and resources, and the fixed-profile command-only DSP. Assign Home Assistant actions to handset buttons using Fixed bindings.
- Menu Builder includes Page Designer, Flow Design, and Preview & Test. Create and arrange pages, assign actions, set themes and icons, and use an explicit Live Test in Home Assistant. The Input select action supports an optional alternate option.
- Device-package export downloads a file. Live entity values, artwork, wireless menu updates, and custom ARM are separate development work.
- KATA and the stock updater remain on stock ARM. The project's firmware guide covers an exact source rebuild, offline checks, the required firmware profile, and stock recovery. [Firmware guide](docs/send-only-firmware.md)

### Compatibility

The shipped component keeps the `ununiversal_remote` domain for existing Home Assistant entries and saved data. Confirm your installed DSP profile before enabling physical command dispatch. Back up the component and your Home Assistant configuration before upgrading.

### Validation

The fixed DSP rebuilt byte for byte from stock v4.8 inputs. On December 2 the V06 spare accepted that DSP, restarted automatically, and showed its Activities menu. A clean stock handset still requires supervised DSP installation. The physical bench used Home Assistant integration 0.1.17. Physical command delivery with the exact 0.1.19 pair and HACS installation remain to be verified.

Validation passed 64 Home Assistant tests on Core 2026.11.2 and 17 OTA tests. The fixed DSP and stock rollback passed the offline hash, size, and CRC checks.
