# Handheld menu drafts

Home Assistant saves editable menus independently of the fixed Office and Watch TV bindings. The 0.2.17 development integration supports portable drafts v1–v4. Bench handsets use a fixed or compiled authored layout. Draft export is available and automatic handset delivery remains in development.

## Portable draft v1

The JSON root contains `format: "almost-universal-menu"`, integer `version: 1`, integer `entry`, integer `next_page_id`, and `pages`, an object keyed by decimal page ID. Page IDs are positive bytes from 1 to 255 and remain stable across rename, edit, and export. `next_page_id` is a high-water mark from 2 to 256 and prevents automatic recycling on deletion. There are at most 16 pages in one draft. A page contains `title`, `mode`, `controls`, and `fields`. It can have an optional `on_entry` binding. The entry must exist. Links may form cycles. After deleting a destination, Flow Design shows incoming links as broken and lets the editor repair them. Choose a different Home before deleting the current Home.

| Member | Meaning |
| --- | --- |
| `title` | 1–24 UTF-8 bytes. |
| `mode` | `menu` enables the four soft keys. `device` also enables eligible physical controls. |
| `controls` | Object keyed by existing physical control names. Soft keys `soft_1` through `soft_4` align with A–D. Device keys use the existing TV press IDs. Power, KATA and wheel remain outside this draft. |
| `fields` | Object keyed by decimal display slot `1` through `4`. A field has `label`, `kind` and Home Assistant `target`. |

A control has a `label` (1–16 UTF-8 bytes for soft keys, optional for hard keys), and at most one of `link` (destination page ID or `null` while unassigned), `back: true` (local return to the previous page), or `action` (Home Assistant-only `{ "kind": ..., "target": ... }`). A label without a behavior is valid. Physical Back returns locally when it has no explicit binding. A press on a valid route navigates immediately in the preview. Subsequent presses use the new page. Back uses actual visit history, and a self-link leaves that history alone.

Action kinds include light and switch toggles, fan power and speed, cover Open/Close/Stop, scripts, scenes, media power and playback, and Climate Heat/Cool Raise/Lower. A Climate action targets a specific `climate` entity. Simulation calculates one step from the reported target and limits. Live Test waits for the reported setpoint and preserves the other setpoint in a range. Readouts always use Home Assistant's measured or reported values. An unavailable or unsupported entity can stay bound in a saved draft.

Each control can choose its own entity. For a Watch TV device page, set direction keys to `remote_up`, `remote_down`, `remote_left` and `remote_right` on the Apple TV remote entity, and set OK to `remote_select`. `remote_play`, `remote_pause`, `remote_menu` and `remote_home` are also available. Volume ± and Mute can use `volume_up`, `volume_down` and `mute_toggle` on a separate AVR media player. A soft key labeled **Power** can run one Home Assistant script to sequence all three devices. A control can also use `automation`, which plans one `automation.trigger` with `skip_condition: false`. Hardware On and Off remain stock controls. The preview reports one action per button, and the chosen script or automation owns any multi-device sequence. [Apple TV remote commands](https://www.home-assistant.io/integrations/apple_tv/#remote) · [Automation trigger behavior](https://www.home-assistant.io/actions/automation.trigger/)

Readout kinds are `light_power`, `fan_power`, `fan_speed`, `cover_position`, `cover_state`, `tv_power`, `tv_volume`, `tv_mute`, `tv_input`, `tv_app`, `now_playing`, `room_temperature`, `heat_target`, and `cool_target`. TV input reads `source`, TV app reads `app_name`, and Now playing reads `media_title` from its independently selected media player. Text readouts are capped at 48 characters. Artwork is a future bounded payload. Raw image URLs and Home Assistant authorization data are outside this format. The target stays in Home Assistant. Values are resolved on demand for the preview, unavailable for invalid values or capabilities. Temperature preserves the reported °C/°F unit and only Heat/Cool targets of the active mode are visible.

Draft JSON is limited to 32 KiB. Labels trim surrounding whitespace, reject control and Unicode formatting characters, and must fit the byte limits. Unknown keys or versions are rejected. Import validates completely before replacing the editable draft. Home Assistant saves an independent, private, revisioned draft per entry. A stale save fails without modifying the current draft, fixed bindings, or live firmware.

## Portable draft v2

Version 2 keeps the v1 root, page IDs, controls, readouts, and optional On entry binding. It replaces each page's `mode` with these members.

| Member | Meaning |
| --- | --- |
| `layout` | `tiles` uses two columns. `list` uses one. |
| `dpad` | `cursor` moves and selects an item. `device` enables each separately assigned direction and OK binding. `none` leaves those five keys unassigned. |
| `items` | Ordered array of up to eight items. Each item has a page-local integer `id` from 1 to 255, a 1–16 UTF-8 byte `label`, and optionally one `link`, `back`, or `action`, just like a key. |
| `next_item_id` | The page-local high-water mark from 1 to 256. Rename and reorder preserve IDs. Removed IDs are never automatically reused. |

The editor opens v1 without changing its format. The first edit that requires v2 upgrades the working draft. A v1 menu page starts with an unassigned D-pad. Adding a screen item to that page selects the cursor role. A v1 device page keeps its assigned device commands. Migration preserves implicit physical Back as an explicit Back binding. Edit that key or assign soft D separately in **Physical keys**. Saving commits the new draft version. Keep a v1 export or backup if you need to reopen a converted draft in 0.1.9.

Only the active D-pad role handles a press. In cursor mode the first item starts selected. Tiles move left or right within a row and up or down within a column. Lists move up or down. Movement stops at an edge. OK activates the selected item once, even if OK has a saved device command. Back restores the preceding page and its selected item. Screen items are visible in all roles and selectable in cursor mode. Changing roles preserves inactive bindings in the authoring draft.

## Portable draft v3

Version 3 extends v2 with optional `presentation` and `icon` fields on a page. A presentation selects the Climate, Fan, TV / Video, or Music layout. Screen items, captions and readouts can also have an `icon` with a stable kebab-case catalog ID. Selecting an icon or creating or applying an interactive template upgrades the working draft to v3. Opening or saving a v1 or v2 draft with its existing controls retains its version. The preview displays the authored label when a newer icon ID has no local glyph. [Catalog and license](design/menu-icons/README.md)

The v3 projection carries presentation and icon IDs. Icon paths, Home Assistant targets, and live values stay outside the package. The v1 and v2 projection bytes are unchanged for the same drafts. Keep an earlier export if rollback to 0.1.10 must include a draft subsequently saved as v3.

## Portable draft v4

Use **Page theme** in Page Designer to choose a palette for the selected page. **Use default** inherits the menu default. Open **Theme library** to set that default, browse ten presets, or copy a preset and edit its eight colors. Page Designer and Preview & Test resolve the palette the same way. The color change keeps the current preview visit and its readings.

Theme edits upgrade the saved draft to v4. Full draft JSON retains every custom palette. The device export carries the colors used by reachable pages and the menu default. With no active theme references, a v4 draft exports as layout v3. The Home Assistant store keeps theme metadata beside the v3 base flow so the 0.1.12 editor can open the flow after a rollback. Export the full v4 draft before saving from the rollback editor, which drops the theme metadata on save. [Theme roles and package contract](handheld-theme-plan.md#layout-v4-contract)

## Device composition

An editable draft can include optional `flow_positions` keyed by existing page ID. Each position contains `x` and `y` integer canvas coordinates from 0 through 4096. Pages without a position use the automatic grid. The editor stores these separately from the menu in Home Assistant, so rolling back to 0.1.11 can still open the saved menu. Editable JSON exports with positions need 0.1.12 or newer. Coordinates stay out of the device package and its digest.

Home Assistant walks forward links from the entry, visiting each page ID once. The package contains the entry and all pages reachable through valid links. Back uses navigation history and supplies no forward edge. Reachable unassigned or broken routes block package export. Unreachable pages, even cycles or unfinished routes, stay available in draft JSON and are omitted from the device package and its acknowledged action scope.

Composition produces compact canonical JSON using UTF-8, no insignificant whitespace, and lexicographic object key order. It retains `format`, `version`, `entry` and the reachable `pages` with their original IDs. Each compiled page retains its title, active controls and their labels and local routes, and field IDs, kinds and labels. Version 1 retains `mode` and its original bytes. Version 2 includes `layout`, `dpad`, and the ordered screen items with their IDs. The compiler ignores inactive navigation bindings and excludes them from the package. Inactive screen items export as labels and IDs. An action slot becomes `action: true`. `next_page_id`, `next_item_id`, entity IDs, action kinds, arguments, and current values stay in Home Assistant. The device projection is capped at 8 KiB. SHA-256 of those exact bytes identifies the layout. Reordering JSON members or changing only an entity binding leaves the layout digest unchanged.

## Menu-only update plan

The current export is a local file. The handset requires a DSP build with the layout compiled in. For a future wireless update, the active layout digest and binding generation must both be acknowledged before Home Assistant dispatches input. Interrupted staging must preserve the last valid layout and a built-in fallback. The C activation core has offline tests. A physical transport, durable device storage, and a successful activation readback still need verification. [Activation module](../firmware/dsp-menu-activation/README.md) · [Current bench priorities](project-status.md#remaining-work)

## Home Assistant editor

In **Remote Menus → Menu builder**, all three workspaces edit and test the same draft. On a new draft, Home A–C open TV, Lights, and Temp and D is empty. **Save draft** persists the complete menu, including unfinished and unreachable pages, in a separate Home Assistant storage file. **Reload saved** restores the last revision. **Import JSON** validates the complete file before replacing the editor contents and waits for **Save draft** to persist it. **Export JSON** downloads the complete editable draft. A connection interrupted after a committed save can reload that revision.

- **Page Designer** shows an interactive 240×320 preview beside the edit controls. Use **Go to page preview** on a narrow screen. **Home display title** changes the name shown on the screen while keeping Home's page ID and links. Titles, soft captions, screen items, physical key roles, and entity readouts update during editing. Preview presses are simulation only. Use a blank page or an existing Climate, Fan, TV / Video, or Music template. **Screen items** controls the layout, order and activation of on-screen tiles or rows. **Physical keys** sets the D-pad role and independently assigns soft A–D and eligible physical keys. A TV template can use separate display, Apple TV, and AVR entities. A script or automation can power several devices in one step.
- **Flow Design** shows every draft page as a card and draws its navigation links. Create a page from the canvas or click a card to edit it. To assign or replace a link, click its source and then the destination card. Select the source again to remove the link, or edit the same destination in **Route controls**. Drag the handle or focus it and use the arrow keys. Links follow the card. Use **Save draft** to keep the arrangement or **Reset arrangement** to return to the grid. Home Assistant computes reachability from Home, reports broken or unassigned routes, and exports exactly the reachable pages. Broken and unassigned routes on unreachable cards stay in the editable draft.
- **Preview & Test** starts at Home. **Inspect page** jumps directly to a page and **Start at Home** resets the visit history. Both previews share cursor, key, and Back behavior. Simulation shows the command that would run. An admin can explicitly arm **Live Test** for deliberate virtual action presses or **Run On entry action**. Following a link only simulates the destination's On entry action, even while armed. Arming, Back navigation, readout refresh, reconnect, and opening a page do not send a command. Leaving this workspace disarms Live Test. Readbacks distinguish service completion, confirmation from the entity, and a pending change.

## Interactive templates

In **Page Designer**, choose **Templates** and select the entity roles. **Create page** selects the new page for editing and resets the creation form to Blank. If creation fails, the selected template and entities stay in the form for a retry. Use **Add template to edited page** to fill missing readouts and controls in an existing page. Adding to a page retains its title, page ID, links, existing bindings, and prior On entry action. A standard legacy Climate page whose D-pad only uses that thermostat's template shortcuts can switch to Screen cursor as part of this explicit upgrade. Its original D-pad assignments remain stored and are available in Assigned device commands mode. For custom device-key pages, use **Physical keys → D-pad and OK** to choose when to use the added screen items. Choose the existing thermostat for a Climate page or create a separate page for a different thermostat.

- **Climate** separates measured room temperature from heat and cool targets. The signed LCD buttons use the selected thermostat's existing adjustment actions, step and range. The opposite target stays in place. An inactive target drops out of the cursor order. A target at its limit blocks only the direction that would cross the limit.
- **Fan** shows current power and speed and exposes only the supported power and speed actions. An off fan's retained nonzero percentage does not appear as current speed.
- **TV / Video** routes display power, player navigation and receiver volume independently. Supported actions appear in the soft captions and virtual physical keys. Power, input and volume reflect the reported entity state.
- **Music** exposes supported Play, Pause and volume adjustments on-screen. Supported previous and next commands use soft keys. The preview shows **No track info** when a healthy player provides no usable title, and **Player unavailable** when its state is unavailable.

The preview keeps confirmed values during refresh. **Last known** marks retained values when a readout fetch fails and the screen adjustments wait for a fresh reading. In Preview & Test, a deliberate armed adjustment shows the confirmed device value when Home Assistant reports it. Page Designer only simulates.

Use the **Page icon**, **Item icon**, **Caption icon**, or **Readout icon** picker to search by label or category or remove an icon. The 52 glyphs are bundled locally. These layouts and icons can be authored and previewed now. The bench firmware can compile supported layout assets into a DSP build. Wireless layout delivery remains unverified. [Native-size design reference](handheld-template-visual-contract.md)

## Offline verification

Run the integration tests from the repository root in the [Home Assistant test environment](remote-design.md#verify-the-implementation). The editor fixture serves the current panel and admin handlers on loopback, with temporary Home Assistant storage and disposable service handlers. The fixture's `/fixture/calls` reports every service call it received.

```sh
python -m unittest discover -s tests -v
PYTHONPATH=. python tests/fixtures/draft_editor_server.py
```

The Home Assistant suite exercises the admin WebSocket handlers, template capabilities, legacy draft import and storage, reachable and orphan cycles, export bounds, admitted test presses, service outcomes, and the fixed input and entry paths. The model for future activation still requires both the acknowledged digest and generation, and rejects an entry report for an omitted page. The browser fixture covers the same draft across all three workspaces at desktop and narrow widths.
