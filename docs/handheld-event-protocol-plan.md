# Handheld event and state protocol plan

The DSP, ARM, and Home Assistant will use one logical event format for wireless page lifecycle, input, and entity state. Start with one read-only Climate snapshot on the existing normal Bluetooth link. Design the same fields so a future MQTT adapter can carry them. This plan leaves current firmware, Menu Builder 0.1.7, and MQTT settings in their existing configuration. Event code allocation and device framing require a compatibility review of the exact firmware pair.

## IDs in a saved flow

Use a persistent menu ID as the namespace for the placement IDs. Each active package has an acknowledged configuration revision covering both the device layout and Home Assistant action and entity bindings. A binding-only change advances the configuration revision even if the layout bytes and digest match. Receivers use that revision to select the correct mapping.

| ID | Assignment and lifetime |
| --- | --- |
| Page placement ID | Allocate a nonzero 32-bit ID when placing a page. Two placements of the Climate template, such as Office and Upstairs, get different IDs even if they use the same thermostat. Rename, reorder, re-link and moving a placement preserve its ID. Copying or placing a new instance allocates a new ID. A link points to a placement. |
| Control placement ID | Allocate a nonzero 32-bit ID for each physical key assignment or cursor-selectable screen item. Its physical key, where applicable, is a separate identifier such as `soft_1`. Editing a caption, binding or position preserves the control ID. A new copied or replacement control gets a new ID. Its owning page and active revision determine the applicable binding. |
| Field ID | Assign a stable ID to each configurable readout within its placed page. Home Assistant owns its entity, attribute and unit mapping. The display receives typed values addressed to field IDs. A field can show measured room temperature, a setpoint, fan speed or another supported value without carrying a Home Assistant entity ID to the DSP. |

Persist the allocation high-water marks with the menu lineage, including across reload, rollback and imports. Exclude orphaned pages from the device package without renumbering any surviving object. Preserve placement IDs on a same-lineage export or import and detect conflicts. An independent imported menu retains its own namespace or receives a new one when copied into another flow. Keep existing v1 drafts readable and design an explicit versioned migration that preserves their current stable page IDs. Do not depend on an 8-bit ordinal, a page label, or an index in the exported package as a permanent ID.

## Session, ordering and visits

The logical context is the remote identity, menu ID, acknowledged configuration revision and negotiated session ID. Establish a fresh, non-reused session on reconnect or processor restart. A DSP-only restart disarms the relay, retires the prior activation on ARM and Home Assistant, and requires a fresh nonce even if the ARM's Bluetooth link stays connected. Fence the DSP's pending IPC and UI work before accepting a new session. A local view check must reject stale work at the paint boundary, since a late rejection by ARM alone cannot undo a displayed value. The ARM design proposes a Home Assistant-generated 128-bit activation nonce and a local readiness check for the first Climate trial. A compact transport can omit the nonce on individual packets only after proving that no queued item can cross the activation boundary. [ARM session and recovery design](arm-v48-climate-decision.md#one-normal-session-operation)

- The DSP authors logical events in UI order. Use the ARM as the sole allocator of the strictly increasing, nonzero 32-bit sequence for events published by the handheld. For events creating a visit or gesture, bind the assigned sequence back to the same local DSP lifetime before publication. The pair of session and sequence provides identity and order for that remote. Re-establish a fresh session before wrap. Use the same ID for an exact retry or a future bridge forwarding the same event.
- Use the sequence of `page_loading` as that visit's ID. Every new visit has a new ID, including Back into a page and a re-open of the same placement. A retained screen that resumes after a lost session starts a new state visit once the link is ready.
- Save the actual parent placement and focused control ID in the Back stack. A page can have several incoming routes. Back restores the path and focus used for that visit and opens the parent with a fresh visit and cause `back`.
- Use the `button_down` sequence as the gesture ID when emitting related hold, repeat or `button_up` events. Include the originating page, visit and control ID. Preserve their identity across navigation for traceability. Once the origin visit closes, the remaining events from that gesture cannot run an action. Prove the physical edges before negotiating these capabilities. Stock v4.8 filtering and the LVGL pending slot can make repeats or releases ambiguous. The one-shot Climate test needs no new gesture edges.
- Deduplicate before dispatching actions. If an event gap or ordering problem leaves the current context uncertain, reconcile the active page and request fresh state. Never reconstruct or replay missing button actions. The DSP can continue local navigation while disconnected.

## Events and the Climate exchange

The event kind is a fixed enumeration with one meaning per value. Independent attributes such as availability or the presence of an optional field can use flags. Establish numeric values only after the firmware leads check collisions with the existing notification kinds and IPC tags.

| Event | Owner and meaning |
| --- | --- |
| `page_loading` | DSP announces the placed page, new visit, and cause after beginning navigation. The authenticated ARM relay forwards it. Home Assistant can prepare only the data configured for that placement. |
| `page_loaded` | DSP reports that the screen and local inputs are usable. It can show a waiting or unavailable placeholder at this boundary. Home Assistant can begin the entity read at `page_loading` and waits for `page_loaded` before sending the first snapshot. |
| `page_closed` | DSP invalidates the visit locally on leaving it. Home Assistant releases that visit's state work when it receives the close, or on expiry or disconnect. |
| `button_down`, `button_up`, `button_hold`, `button_repeat` | DSP emits the normalized input and the control/gesture identity. Home Assistant uses the configured trigger phase. One physical gesture must not invoke both a raw-event mapping and an equivalent action-intent mapping. |
| `item_activated` | DSP reports the selected on-screen item's control ID and its originating gesture if the negotiated profile exposes virtual items. A local cursor key that selects an item resolves to that item's behavior. An accompanying physical key report can be diagnostic and cannot also run a device binding for the same gesture. |
| Deliberate page-entry action | Use the explicit selection cause with the active binding or a distinct negotiated kind if implementation needs it. `page_loading` can request data on Back, wake or reconnect without firing an activity script or automation. Preserve fixed Watch TV kind `0x02` on the legacy profile, and ensure a negotiated opening resolves through exactly one action path. |
| `state_snapshot` | Home Assistant returns typed field values with the exact session, configuration revision, page and visit. The first Climate snapshot carries the measured temperature and its unit, or unavailable. A snapshot starts its own state sequence at zero. A subsequent delta feature can increment it and request a new snapshot on gaps. |
| `state_applied` | DSP confirms the specific snapshot and result after assigning the value and status labels to the active view. The receipt has its own event sequence and echoes the visit and state sequence. An explicit unavailable result can be applied. A missing receipt leaves the outcome unknown. The ARM or Bluetooth write acknowledgement confirms its own boundary only. |

```mermaid
sequenceDiagram
    participant DSP
    participant ARM
    participant HA as Home Assistant
    DSP->>ARM: page_loading (page 9, sequence and visit 241)
    ARM->>HA: Forward event in the active session
    DSP->>ARM: page_loaded (visit 241, waiting)
    ARM->>HA: Forward ready state
    HA->>ARM: state_snapshot (page 9, visit 241, state sequence 0)
    ARM->>DSP: Deliver to the active visit
    DSP->>ARM: state_applied (visit 241, state sequence 0)
    ARM->>HA: Forward applied receipt
```

Read the Home Assistant entity after accepting the current `page_loading` event. This establishes that the value is a fresh read from Home Assistant. The sensor's observation time is a separate field if available. Validate session, acknowledged revision, page, visit, field and type before rendering. Invalidate outstanding work on Back, page close, sleep, disconnect, firmware mode change, reset or timeout. If the user opens page 9 again with visit 244, the DSP must discard any delayed reply for 241. An explicit unavailable snapshot can be consumed and acknowledged. A timeout has no snapshot to acknowledge. A retry must use a fresh state visit or a separate request ID before a new sequence-zero snapshot can match. Keep one snapshot in flight in the initial implementation.

## Wire framing and future MQTT

Plan for a versioned binary record on Bluetooth. Four one-byte header fields plus 32-bit page, sequence and visit fields illustrate a 16-byte base. The four-byte stock notification envelope would bring that to 20 bytes, the whole minimum ATT value budget, before any additional signature or optional fields. A button record with 32-bit control and gesture IDs would reach 28 bytes. In the other direction, the current fixed Climate proposal needs 39 bytes for a value or 36 for unavailable including the five-byte envelope and 16-byte nonce, before fragment headers. These are sizing estimates. Negotiate the actual framing and use bounded, explicit fragmentation where needed. Verify minimum and observed write and notification sizes and stock IPC capacity separately. The existing small Climate proposal can bind the first fixed page and its subscription to these logical roles while the general layout schema is staged. [Stock transport limits](../firmware/dsp-v48/PROTOCOL.md#stock-v48-return-path-for-live-entity-state) · [Existing stock event kinds](../firmware/dsp-v48/PROTOCOL.md)

The ARM must capture authenticated writer identity, link generation and activation before a fragment enters the queue and preserve them through assembly. The retail write callback currently drops writer context. A connection index reused after reconnect is insufficient. Conflicting writer or activation metadata cannot contribute to one message. Prove with interleaved writers and disconnect/reconnect between fragments before enabling the adapter. Prove reset isolation by reusing a visit number and sample value in a fresh session and injecting the old bind reply, close, UI callback and receipt. Only the new session may render or acknowledge data. [Writer and reset evidence](arm-v48-climate-decision.md#one-normal-session-operation)

The future MQTT adapter can carry the same fields in JSON. This illustrative payload represents the loading event above. Identifiers and topic names will be frozen with the MQTT adapter specification.

```json
{
  "v": 1,
  "remote_id": "office_remote",
  "menu_id": "office_menu",
  "config_revision": 12,
  "session_id": "74dcb12f442b4250b9d13dee7bbc5992",
  "seq": 241,
  "page_id": 9,
  "visit_id": 241,
  "kind": "page_loading",
  "cause": "select"
}
```

An optional bridge must preserve IDs and the event order semantics across transport. Design inbound authorization around the paired remote and its active menu, and keep ephemeral input and actions non-retained. Apply deduplication and current-session checks to redelivered messages. Reconnecting reconciles page and reported state without replaying actions. The existing legacy MQTT simulator keeps its own format. MQTT remains outside the first delivery.

## Work order and evidence

| Owner | First deliverable and checks |
| --- | --- |
| DSP firmware | Define the lifecycle and input producers in the actual UI paths, implement one read-only Climate receiver later, and specify exactly when the renderer reports loaded and applied. Verify duplicate and stale drops, closure before paint, Back and wake behavior, usable placeholder, and a DSP reboot while ARM remains connected. Preserve stock fallback, battery and existing key reports. |
| ARM firmware | Define the negotiated adapter and exact message boundaries, byte/queue budget, authorized-peer provenance and cancellation on both cores. Preserve stock normal commands, KATA and app-origin OTA, existing telemetry, boot and recovery paths. Reproduce malformed, mixed-owner, stale, busy and interrupted traffic in simulation before any deployment proposal. Independent ARM recovery remains a separate gate for flashing. |
| Home Assistant integration | After the firmware teams agree on the logical contract, implement schema migration and stable placement IDs, decode/dispatch and state projection in isolated tests. Exercise a repeated Climate template in two places, binding-only revisions, orphan omission, duplicate gestures, stale visits and permission checks. Add the compatible live Bluetooth adapter only after both endpoints can positively negotiate it. Keep current fixed-profile events usable throughout. |
| Project verification | Use shared golden event and snapshot fixtures across all three components. On the first qualified spare trial observe page loading, the matching HA read, a usable page, applied receipt, Back and a late old reply rejected on reopen. Verify existing controls, ordinary boot and the separately qualified recovery path. Check later sustained transfer and file activation separately from one-shot state. |

The initial design milestone is an agreed field list, lifecycle and compatibility test vectors. Implementation, live integration deployment for this protocol, and MQTT enablement follow separate reviews. [Menu Builder draft contract](handheld-menu-draft-v1.md) · [Workspace and screen item design](handheld-menu-draft-v1.md#home-assistant-editor) · [Read-only state design and bulk transfer plan](handheld-state-plan.md)
