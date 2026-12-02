# Handheld themes

Home Assistant supports ten presets, custom palettes, and per-page theme assignments in Menu Builder. The export carries the selected palettes into compatible authored DSP builds. A local selector and wireless delivery await device integration.

![Ten built-in palettes shown on the same sample Climate page with a focused setting and low-battery status](../images/handheld-theme-palette-preview.png)

## Select and edit themes

| Where | Behavior |
| --- | --- |
| Home Assistant · Theme library | Preview the ten included palettes. Start a custom theme by copying one, name it, and edit the eight color roles. Show a preview with focused and unfocused controls, footer, and status indicators. Validate the theme when saving and when compiling a package. |
| Home Assistant · Page Designer | Choose **Use default** or a theme for this page. Preview & Test renders the same palette the package selects. Page assignments belong to placements, so two instances of the Climate template can use different themes. Change the menu's default from the library. |
| Remote · Appearance | Show the included theme names, preview the focused choice locally, and use OK to confirm. The local default affects pages marked **Use default**. **Use menu default** clears the local selection. An explicitly themed page displays its own assignment. |

Theme resolution starts with the page's explicit valid assignment, then the confirmed local default, then the menu default. If all are absent or unusable, apply built-in **Almost Universal**. The remote can select its built-ins and custom themes carried by the currently active package. The Home Assistant draft can retain additional custom themes for future use. Home Assistant preview uses the drafted defaults and can show a verified local override when the integration has device readback for it.

## Ten built-in palettes

Colors are specified in sRGB hex. **Panel** is the screen background. **Surface** is the raised tile or data card. **Text** is primary text and icons. **Muted** is secondary text and icons. **Focus** fills the selected item and **On focus** colors its content. **Line** is for decorative separators. **Alert** supplies text and icons for meaningful statuses such as low battery or link loss. Pair status with a recognizable icon or label and retain the selected tile marker. The approved charcoal and lime roles are preserved in the first palette. [Approved display palette](handheld-menu-spec.md#240--320-display)

| Theme | Panel | Surface | Text | Muted | Focus | On focus | Line | Alert |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Almost Universal | `#121716` | `#212821` | `#F2F3EB` | `#ACB5AD` | `#D6EF95` | `#1A2415` | `#353E39` | `#FFD098` |
| Midnight Blue | `#101828` | `#1B2840` | `#F1F6FE` | `#AFC0D9` | `#91B4FF` | `#101E39` | `#344862` | `#FFC18A` |
| Deep Ocean | `#0B2329` | `#12353D` | `#EAFBF8` | `#A1CDC9` | `#72E1D1` | `#0A2A2A` | `#2E5259` | `#FFD097` |
| Glacier | `#EAF4FA` | `#D9EAF4` | `#122C3E` | `#385367` | `#176489` | `#F5FAFF` | `#B1CCD9` | `#8D321C` |
| Forest | `#121E15` | `#1E3223` | `#F0F5E9` | `#B3C7AE` | `#A0D689` | `#152B19` | `#374F3A` | `#FFCB9E` |
| Amber Dusk | `#241C12` | `#392C1B` | `#FCF4E4` | `#DEC8A7` | `#F4BF68` | `#352513` | `#55432D` | `#FFB391` |
| Mulberry | `#26192A` | `#38243C` | `#F9EFF8` | `#DABBD7` | `#E9A9D7` | `#381C36` | `#59415D` | `#FFC5A3` |
| Ember | `#271A18` | `#3A2623` | `#FCF0E8` | `#E0BFB3` | `#F89E84` | `#3D2019` | `#593D37` | `#FFD3A0` |
| Paper | `#F7F3E8` | `#ECE4D3` | `#252117` | `#555041` | `#385F44` | `#F8FAF3` | `#CFC6B4` | `#863420` |
| High Contrast | `#000000` | `#141414` | `#FFFFFF` | `#DBDCDD` | `#FFE55B` | `#000000` | `#6A6A6A` | `#FFA5A5` |

Use 4.5:1 as the minimum for Text, Muted and Alert on Panel and Surface and for On focus on Focus. Use 3:1 for Focus against its adjacent backgrounds. Apply these checks to both authoring colors and the DSP's quantized palette. A decorative Line can have lower contrast. Validate any essential line or icon with its own pairing. These are design targets for the browser and handheld. Test the physical panel at both normal and dim backlight. [WCAG 2.2 text contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) · [WCAG 2.2 non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)

All ten presets passed a host-side check against those pairings in sRGB and after truncating to RGB565 and expanding by bit replication. The lowest text pairing was **6.19:1**. The lowest focus fill against an adjacent background was **5.29:1**. Verify the DSP's actual color conversion and panel output before relying on those figures on hardware.

## Theme data and display behavior

- Give each built-in a stable, versioned identity and each custom theme a stable ID in its menu namespace. Rename and edit a custom theme in place. Copy creates a new ID. The authoring format carries a name and eight opaque color values. Reserve the built-in palettes as presets that can be copied into editable custom themes.
- Store a theme reference on each placed page, or omit it to inherit. Compile themes used by reachable pages and the menu default. Deduplicate palettes and exclude custom themes used only by omitted pages. Keep all authored palettes in the saved draft and full draft export. On a new package, a missing local custom default falls back through the normal resolution order. Resolve theme references before activating the new package and preserve the last valid package if validation fails.
- Define a versioned conversion from sRGB to the DSP's actual RGB565 representation. Ten eight-color presets require 160 bytes of raw RGB565 palette data. Names, references, validation, object styles and settings code have separate costs. Reuse existing objects and update styles on page entry. For indexed icons, select idle, focused and alert colors from the same theme and verify that the icon background matches its tile. Keep the emergency recovery visuals outside page theming.
- Keep palette and page references in the same staged layout generation. A theme edit changes the layout digest and goes through the existing draft/package review. Selected local defaults can be persisted only after the DSP settings ownership and interrupted-write behavior are verified. Stage the color-only feature without relying on theme images or live Home Assistant state transfer.

## Layout v4 contract

A themed device layout uses `version: 4` and retains the v3 page IDs, fields, control markers and routes. An explicit page assignment is a `theme` string on that page. A chosen menu default is a root `default_theme` string. The root `themes` object maps their referenced IDs to eight role values. All eight values are canonical lowercase `#rrggbb` strings. The keys are `panel`, `surface`, `text`, `muted`, `focus`, `on_focus`, `line`, and `alert`. Project the colors for built-ins as well as custom palettes. The package omits theme names and palettes used only by unreachable pages. The existing 8 KiB cap still applies.

The stable built-in IDs in the table's order are `almost-universal`, `midnight-blue`, `deep-ocean`, `glacier`, `forest`, `amber-dusk`, `mulberry`, `ember`, `paper`, and `high-contrast`. Custom IDs use `custom-1` through `custom-255`. Home Assistant allows up to 16 custom palettes per draft. The authoring v4 document keeps a root `themes` object for custom entries only. Each entry holds a `name` and a `colors` object. An omitted theme reference inherits. The preview resolves explicit page theme, then menu default, then Almost Universal. The DSP can insert a confirmed local default between the explicit page theme and menu default when that feature is available.

A v4 draft with no active theme references compiles to layout v3. Untouched v1–v3 drafts preserve their exact canonical bytes. RGB565 validation truncates RGB to 5, 6, and 5 bits, then expands each channel by bit replication for contrast checks. The device renderer owns its actual pixel conversion.

## Handset checks

Compare adjacent light and dark themes and verify focus, status, and text at normal and dim backlight. Check default and fallback across restart. Test interrupted package updates once live delivery and persistence are qualified.

[Handheld layout](handheld-menu-spec.md) · [Menu package and reachability](handheld-menu-draft-v1.md#device-composition) · [Event and state protocol plan](handheld-event-protocol-plan.md)
