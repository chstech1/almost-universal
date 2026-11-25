# Changelog

## 0.1.19-beta.1

### Write-only Home Assistant and DSP beta

- Supported board and firmware are the SwitchBot Universal Remote W4600000 REV V06, stock v4.8 ARM and resources, and the fixed-profile command-only DSP. Assign Home Assistant actions to handset buttons using Fixed bindings.
- Menu Builder includes Page Designer, Flow Design, and Preview & Test. Create and arrange pages, assign actions, set themes and icons, and use an explicit Live Test in Home Assistant. The Input select action supports an optional alternate option.
- Device-package export downloads a file. Live entity values, artwork, wireless menu updates, and custom ARM are separate development work.
- KATA and the stock updater remain on stock ARM. The project's firmware guide covers an exact source rebuild, offline checks, the required firmware profile, and stock recovery. [Firmware guide](docs/write-only-beta-firmware.md)

### Compatibility

The shipped component keeps the `ununiversal_remote` domain for existing Home Assistant entries and saved data. Confirm your installed DSP profile before enabling physical command dispatch. Back up the component and your Home Assistant configuration before upgrading.

### Validation

The manual integration package passed 64 tests on Home Assistant Core 2026.11.2. The fixed DSP rebuilt byte for byte from stock v4.8 inputs. The offline package checks and 17 stock updater tests passed. Earlier V06 bench tests covered the fixed firmware's key commands. A clean stock handset still needs supervised DSP installation. HACS download from the published prerelease and physical acceptance on the exact updated pair are pending.
