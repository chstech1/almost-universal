# Menu Builder template design

Use these layouts in the Home Assistant Menu Builder's **Page Designer** and **Preview & Test**. The four presets share the approved charcoal and lime styling and a fixed 240 × 320 LCD. The examples show sample data in offline browser-rendered screens. [Draft format and editor behavior](handheld-menu-draft-v1.md#home-assistant-editor)

![Climate, Fan, TV / Video, and Music at native size with typical and fallback states](../images/handheld-template-reference.png)

## Shared display

Coordinates are `x, y, width, height` in logical pixels at native size. Render these same bounds in both previews. When width is constrained, scale the whole screen uniformly down to fit and keep the browser's physical-key controls accessible outside it.

| Region | Geometry and treatment |
| --- | --- |
| Title | `14,14,174,32`. In the editor, use the existing UI sans at 26 px, weight 650, with a 32 px line. Use 16 px if the full title needs it. Ellipsize authored titles only after the smaller size still fails to fit. |
| Battery | `198,22,28,18`. Center a 20 × 18 glyph when a verified reading or an explicitly simulated battery value exists. Amber at 20% or below. Leave the slot blank when absent. Keep the title inset fixed. |
| Mode | `14,50,212,18` in 13 px secondary. The four presets start in **Device mode**. Reflect the current D-pad role after the user edits it. |
| Body | `14,78,212,166`. 13 px labels with 16 px line height. Set primary numeric values with tabular digits. Use the specified large value size when it fits, and step down to 20 or 16 px for long valid numbers. |
| Feedback | `14,250,212,20`. One short 12 px line when needed. Keep links, entity names, test details, and extended errors in the editor beside the preview. |
| A–D strip | Four 58 × 46 slots at `x = 60 × i + 1, y = 274`. Center the key letter and action on two lines at y 280 and y 296. Use 11 px letters and 12 px captions with a 5 px horizontal inset. Use 11 px for captions that need it, including **Power on**. Keep each caption on one line, and ellipsize only after it fails to fit at 11 px. Hide empty slots and keep assigned slots in their original columns. D shows **Back** where the draft assigns local Back. At the root, retain its position and render disabled. |

Use panel `#121716`, tile `#1A211E`, divider `#353E39`, primary text `#F2F3EB`, secondary text `#ACB5AD`, focus `#D6EF95` with ink `#1A2415`, and status amber `#FFD098`. Use a visible 2 px focus outline and lime fill for a focused LCD control. Keep idle button labels light and use outline plus secondary ink for disabled buttons. Section labels and action labels carry the meaning independently of color. [Approved compact header and palette](handheld-combined-cut.md#compact-activities-header)

Treat the LCD and the browser's device controls as one preview. Use native buttons and full accessible action names. Icons beside text are decorative. Preserve browser focus by stable control ID across readout refresh. LCD buttons use a 44 px hit height. In Device mode the physical D-pad retains its assigned actions while on-screen buttons can receive browser keyboard focus. In cursor mode, the existing item focus handles D-pad and OK. Authored screen items or a changed D-pad role take precedence over preset-only affordances. Blank and older drafts still use their generic rendering.

Use a stable preset ID in the editor's authoring metadata when supported. Renaming a page does not change its preset. For existing unmarked pages, match the known preset's field and control kinds before applying a preset layout. Ambiguous pages stay generic. The title can change freely and is never a routing key.

### State and press behavior

| Condition | Display and behavior |
| --- | --- |
| Initial request pending | Keep the geometry. Show `—` for pending values and **Loading…** once in feedback. Inhibit actions that depend on data still loading. |
| Confirmed value | Display the value without a status line. Preserve the latest confirmed value during a same-target refresh. |
| Stale after link or fetch failure | A retained reading for the same page and target carries **Last known**. Disable actions that require that stale value. If nothing can be retained, use **Readings unavailable**. |
| Unavailable entity | Clear that entity's reading and show **Unavailable**. Keep independent roles usable. Short role-specific feedback such as **Player unavailable** can disambiguate. |
| Empty or unsupported field | Use `—` for a configured field that has no reading. Omit unsupported optional rows. Music uses **No track info** for a healthy playback entity with no usable title. A null field value alone cannot identify the cause. |
| Action disabled | Expose a disabled button when the feature exists but a bound action cannot run. Omit actions that were never bound. Show the reason in the editor. Disabled controls cannot dispatch. |
| Press pending | Keep state at its last confirmed reading and show **Sending…** or **Waiting for device** as appropriate. Suppress duplicate presses during a pending test. Simulation displays its result outside the LCD. A device readback confirms any change. |

Resolve these states with the preview request lifecycle, selected HA entity availability, and the existing action planner. Key cached results by page, field kind and target. Reset readout or action state when any of those changes. A bound key, its LCD shortcut, and its preview caption all go through the same existing gesture dispatch and Live Test gates. Merely selecting a page, moving focus, loading a readout, or assigning an icon cannot run an action.

## Climate

Place **Room temperature** at `14,78,212,16` and the measured `room_temperature` at `14,96,212,34` in 30 px type. Use a 1 px rule at y 133. In each target row, put the label at x 14 and y + 2, and the confirmed value at x 14 and y + 19, with 94 px width. Use 19 px target digits.

| Target row | Left value | Minus button at x 114 | Plus button at x 172 |
| --- | --- | --- | --- |
| Heat, y 142 | **Heat target** from `heat_target` | `down` → `heat_down` | `up` → `heat_up` |
| Cool, y 196 when both are present | **Cool target** from `cool_target` | `left` → `cool_down` | `right` → `cool_up` |

Each button is 54 × 44 px with a 5 px radius and centered 20 px `minus` or `plus` icon. Use accessible names **Lower heat**, **Raise heat**, **Lower cool**, and **Raise cool**. Display the row only when the mode supports it. A single active Cool row starts at y 142. If a supported target is missing or known stale, show its disabled pair at the same coordinates. A known inactive target has no row. In Off or an unsupported mode, show the room reading and only any relevant feedback. A missing room reading alone leaves a valid target adjustable.

Build the on-screen action from the current physical binding. Only show the pre-labelled shortcut if the bound kind still matches that button. If the user mapped **Up** to a different command, suppress the stale **Raise heat** shortcut and leave the author's physical binding effective. Render according to confirmed °C/°F, step, bounds, and heat/cool range. At a limit disable only the blocked direction. D stays **Back**.

## Fan

Place **Power** at `14,78,212,16` and `fan_power` as **On** or **Off** at `14,96,212,34` in 30 px type. Use a 1 px rule at y 133 when a speed readout is configured. Place **Speed** at `14,147,212,16`, the confirmed percentage at `14,166,212,30` in 25 px type, and a 4 px read-only level bar at `14,205,212,4`. Show the bar only with a valid percentage that represents current speed. If the fan is off and reports a retained nonzero speed, clear the current reading. A real 0% remains valid.

| Key | Default action |
| --- | --- |
| A | **Power** for a toggle, **On** or **Off** for a one-direction capability. |
| B / C | **Speed −** and **Speed +** for a speed-capable fan. Keep captions in their own columns. The action planner controls availability, including endpoint and off-state checks where available. |
| D | **Back**. |

Use the current confirmed reading after power or speed changes. Treat power and speed separately so a missing speed reading does not hide confirmed **On** or **Off**.

## TV / Video

Use the header title **TV / Video** for the default preset. Place a compact **Now playing**, **App**, or **Input** label at `14,78,212,16`. Put the first usable reading in `14,97,212,48` with up to two lines of 20 px primary text. Prefer a configured playback title, then the display app, then the input. A TV with no usable text shows the 28 px `tv` icon centered in the title area. Explicit **Off** or **Standby** suppresses media text if it belongs to that display session. Use the status row to show the confirmed power. This preset uses text metadata and the local icon.

Below the rule at y 145, put rows at y 151, 181, and 211. Set a 16 px icon at x 14 and y + 6, the role label at x 38 and y + 6, and a right-aligned value at x 108 through 225. Keep a single line per row. Ellipsize any long value and expose the full value to the accessible text.

| Row | Readout or route summary |
| --- | --- |
| **Display** | Confirmed `tv_power` from the selected display. Input/app also belong to this entity by default. |
| **Player** | Show **D-pad** for assigned `remote` navigation or **Playback** for assigned `media_player` actions. These describe a route. They never imply current playback. An unassigned role leaves the row clear. |
| **Volume** | Confirmed `tv_volume` and **Muted** when supplied. Use the receiver/volume target. Use the display only when the user accepts the preset's fallback route. |

A uses **Power on** for the chosen setup script or automation, otherwise **On** for a supported display command. B is supported display **Off**. C is the configured player **Play** or **Pause**. D is local **Back**. Physical navigation uses the player binding if configured, physical Volume +/− and Mute use their effective bindings, and hardware ON/OFF keep the stock action. In the editor show the **Display**, **Player**, and **Volume** destinations separately and state which target the selected key will use. Keep those entity names out of the LCD. Respect the four-field draft limit. This default requires display power, input, volume, and mute when all are bound. A user can choose a `now_playing` or `tv_app` field in place of one of them. Playback title reads an independent `media_player`; the navigation entity can be a `remote`.

## Music

Place the 18 px `music-2` icon at `14,78,18,18` and **Now playing** beside it at `39,79,187,16`. Show the `now_playing` title at `14,101,212,54` in at most two 22 px lines. If the player responds and provides no track title, show **No track info** in 20 px primary text. Use **Player unavailable** only when unavailable is known.

At y 164 place a 1 px rule when a volume or mute field is configured. At y 178 put **Volume** left and the confirmed level or **Muted** right. When both are reported, show the level followed by **Muted**. A 4 px read-only level bar at `14,207,212,4` shows only a confirmed percentage. Volume and mute follow the assigned receiver or the accepted player fallback. A **Play**, B **Pause**, C blank, and D **Back** are the default footer. Omit Play or Pause if the capability was never bound. Playback actions can remain available on a healthy player without track metadata.

## Icon picker

The canonical asset is [`docs/design/menu-icons.json`](design/menu-icons.json). The catalog contains 52 kebab-case IDs, human labels, categories and native `d` path strings. The [asset guide](design/menu-icons/README.md) defines its record shape, rendering defaults, validation, and release notice. Place the chosen icon at 16 px beside a row label, 20 px in a control, or 28 px in a media fallback. Tint with `currentColor` and pair interactive glyphs with text or an accessible name. A picker should expose the labels as searchable names, mark the selected icon, and offer **No icon**.

![The 52 selectable icons rendered at 16 and 24 pixels](../images/handheld-menu-icon-reference.png)

## QA

- Compare the four templates in both previews at 240 × 320. Check all title and value fallbacks, two-line media text, 240 px fit in the narrow editor, and readouts with no overflow beneath the footer.
- In Climate, inspect Heat, Cool, and Heat/Cool with two different target values. Activate all four signed controls in simulation. Check direction, °C/°F, per-direction limits, disabled targets, focus after refresh, and no action from re-bound preset labels.
- In Fan, check On, Off, 0%, 100%, power-only entities, missing speed, and B/C endpoints. In TV, use different display, player, and volume targets and check the exact key destinations. Verify that unsetting optional roles leaves a quiet body. In Music, check no track info, two-line track names, muted volume, and player-only configurations.
- Cycle loading → confirmed → stale → unavailable on the same page and after changing a target. Confirm only the relevant controls are disabled. Test keyboard activation, touch target sizes, local Back, and one deliberate press versus a refresh.
- Validate all icon IDs against the bundled catalog. Test all glyphs at 16 and 24 px, including active and disabled colors, and include the full pinned license when distributing the catalog. These designs cover the editor release. DSP implementation and additional themes have their own workstreams.
