"""Pin authored actions to saved bindings and a verified stock connection."""

from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hmac import compare_digest, digest
import re
from time import monotonic

from homeassistant.core import Context

from .menu import CONTROLS, DOMAIN
from .menu_draft import ACTION_DOMAINS, _canonical, _page_bindings, compile_summary
from .stock import AUTHORED_BUTTON_KIND, AUTHORED_BUTTONS, AUTHORED_TILE_KIND, OFFICE_LIGHTS_PAGE, OFFICE_LIGHTS_TILES

AUTHORED_TILE_EVENT = f"{DOMAIN}_authored_tile"
AUTHORED_BUTTON_EVENT = f"{DOMAIN}_authored_button"
AUTHORED_ACTIONS_PROFILE = "authored_actions_v1"
OBSERVE_SECONDS = 300
ARM_SECONDS = 90
MAX_OBSERVATIONS = 12
MAX_TRACE = 96


@dataclass(frozen=True)
class OfficeLightsPin:
    address: str
    manufacturer_id: str
    revision: int
    layout_sha256: str
    key: str = field(repr=False)
    fingerprint: str = field(repr=False)

    @classmethod
    def parse(cls, manifest):
        """Check the complete operator-supplied deployment manifest."""
        if not isinstance(manifest, dict) or set(manifest) != set(cls.__dataclass_fields__):
            raise ValueError("Provide the Office Lights deployment manifest.")
        pin = cls(**manifest)
        values = (
            (pin.address, r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}"),
            (pin.manufacturer_id, r"[0-9a-f]{12}"),
            (pin.layout_sha256, r"[0-9a-f]{64}"),
            (pin.key, r"[0-9a-f]{64}"),
            (pin.fingerprint, r"[0-9a-f]{64}"),
        )
        if (type(pin.revision) is not int or pin.revision < 1
                or any(not isinstance(value, str) or not re.fullmatch(pattern, value)
                       for value, pattern in values)):
            raise ValueError("The Office Lights deployment manifest is invalid.")
        return pin

    def slot(self, kind, page, slot):
        if kind == AUTHORED_TILE_KIND and page == OFFICE_LIGHTS_PAGE and slot in OFFICE_LIGHTS_TILES:
            return slot
        return None

    @property
    def tag(self):
        return bytes.fromhex(self.fingerprint[:12])

    def actions(self, saved):
        """Return the three saved actions only when layout and fingerprint both match."""
        if saved["revision"] != self.revision:
            raise ValueError("The saved draft revision differs from the bench build.")
        draft = saved["draft"]
        flow, _ = compile_summary(draft)
        if flow["layout_sha256"] != self.layout_sha256 or OFFICE_LIGHTS_PAGE not in flow["reachable"]:
            raise ValueError("The saved Office Lights layout differs from the bench build.")
        page = draft["pages"][str(OFFICE_LIGHTS_PAGE)]
        if page["title"] != "Office Lights" or page.get("dpad") != "cursor":
            raise ValueError("The bench requires the Office Lights cursor page.")
        actions = {tile["id"]: tile.get("action") for tile in page["items"]}
        if (actions.keys() != OFFICE_LIGHTS_TILES.keys()
                or any(not action or action["kind"] != OFFICE_LIGHTS_TILES[id_]
                       or not action["target"].startswith(action["kind"] + ".")
                       for id_, action in actions.items())
                or len({action["target"] for action in actions.values()}) != len(actions)):
            raise ValueError("The bench requires the three distinct saved Office Lights toggle bindings.")
        signed = {
            "address": self.address, "manufacturer_id": self.manufacturer_id,
            "revision": self.revision, "layout_sha256": self.layout_sha256, "page_id": OFFICE_LIGHTS_PAGE,
            "items": [{"id": id_, "action": actions[id_]} for id_ in sorted(actions)],
        }
        actual = digest(bytes.fromhex(self.key), _canonical(signed), "sha256").hex()
        if not compare_digest(actual, self.fingerprint):
            raise ValueError("The saved Office Lights bindings differ from the bench build.")
        return actions


def authored_actions(draft, reachable):
    """Project supported reachable gestures onto their wire slots."""
    actions = {}
    for page_id in reachable:
        for gesture, control, active in _page_bindings(draft["pages"][str(page_id)]):
            if not active or (action := control.get("action")) is None:
                continue
            if "item" in gesture:
                kind, slot = AUTHORED_TILE_KIND, gesture["item"]
            else:
                kind, slot = AUTHORED_BUTTON_KIND, CONTROLS.index(gesture["button"]) + 1
                if slot not in AUTHORED_BUTTONS:
                    continue
            if action["kind"] in ACTION_DOMAINS:
                actions[kind, page_id, slot] = action
    return actions


@dataclass(frozen=True)
class AuthoredActionsPin(OfficeLightsPin):
    profile: str = AUTHORED_ACTIONS_PROFILE

    def slot(self, kind, page, slot):
        return kind, page, slot

    def sign(self, actions):
        signed = {
            "profile": self.profile, "address": self.address, "manufacturer_id": self.manufacturer_id,
            "revision": self.revision, "layout_sha256": self.layout_sha256,
            "actions": [{"page_id": page, "report_kind": kind, "slot_id": slot, "action": action}
                        for (kind, page, slot), action in sorted(actions.items(),
                            key=lambda pair: (pair[0][1], pair[0][0], pair[0][2]))],
        }
        return digest(bytes.fromhex(self.key), _canonical(signed), "sha256").hex()

    def actions(self, saved):
        if saved["revision"] != self.revision:
            raise ValueError("The saved draft revision differs from the authored action build.")
        draft = saved["draft"]
        flow, _ = compile_summary(draft)
        if flow["layout_sha256"] != self.layout_sha256:
            raise ValueError("The saved layout differs from the authored action build.")
        actions = authored_actions(draft, flow["reachable"])
        if not actions or not compare_digest(self.sign(actions), self.fingerprint):
            raise ValueError("The saved action bindings differ from the authored action build.")
        return actions


def deployment_pin(manifest):
    if isinstance(manifest, dict) and manifest.get("profile") == AUTHORED_ACTIONS_PROFILE:
        return AuthoredActionsPin.parse(manifest)
    return OfficeLightsPin.parse(manifest)


@dataclass(eq=False)
class OfficeLightsBench:
    pin: OfficeLightsPin
    activation: object | None
    slots: tuple
    ordinary: bool = False
    since: float = field(default_factory=monotonic)
    context: Context | None = None
    observations: dict = field(init=False)
    activation_observations: dict = field(init=False)
    reserved: set = field(default_factory=set)
    outcomes: dict = field(default_factory=dict)
    trace: deque = field(init=False)
    trace_dropped: int = 0
    last_activation_loss: str | None = None

    def __post_init__(self):
        self.observations = dict.fromkeys(self.slots, 0)
        self.activation_observations = self.observations.copy()
        self.trace = deque(maxlen=max(MAX_TRACE, len(self.slots) * 16))

    @property
    def deadline(self):
        seconds = ARM_SECONDS if self.context else OBSERVE_SECONDS
        return self.since + seconds

    @property
    def expired(self):
        return not self.ordinary and monotonic() >= self.deadline

    def arm(self, context):
        if self.context or any(count != 1 for count in self.activation_observations.values()):
            raise ValueError("Arm only after observing exactly one gesture per pinned slot on the current connection.")
        self.context = context
        self.since = monotonic()

    def lose_activation(self):
        self.activation = None
        self.activation_observations = dict.fromkeys(self.slots, 0)
        self.reserved.clear()

    def record(self, event, details):
        self.trace_dropped += len(self.trace) == self.trace.maxlen
        self.trace.append({"at": datetime.now(UTC).isoformat(timespec="milliseconds"),
                           "event": event, **details})

    def accepts(self, received_at, tag):
        # Keep gestures already queued in observe mode from crossing the arm boundary.
        return received_at is not None and received_at > self.since and compare_digest(tag, self.pin.tag)

    def status(self, end_reason=None):
        mode = "observe"
        if self.ordinary:
            mode = "enabled"
        elif self.context is not None:
            mode = "complete" if len(self.outcomes) == len(self.slots) else "armed"
        return {
            "mode": "inactive" if end_reason else mode,
            "revision": self.pin.revision,
            "observations": {_slot_label(id_): count for id_, count in self.observations.items()},
            "activation_observations": {_slot_label(id_): count for id_, count in self.activation_observations.items()},
            "activation_validated": self.activation is not None and end_reason is None,
            "outcomes": {_slot_label(id_): outcome for id_, outcome in self.outcomes.items()},
            "end_reason": end_reason,
            "last_activation_loss": self.last_activation_loss,
            "trace": list(self.trace),
            "trace_dropped": self.trace_dropped,
        }


def _slot_label(key):
    return ":".join(f"{value:02x}" for value in key) if isinstance(key, tuple) else str(key)


@dataclass(frozen=True)
class OfficeLightsPress:
    bench: OfficeLightsBench
    key: int | tuple[int, int, int]
    kind: int
    page: int
    slot: int
    timestamp: int

    @property
    def details(self):
        return {"page_id": self.page, "item_id" if self.kind == AUTHORED_TILE_KIND else "control_id": self.slot,
                "timestamp": self.timestamp}
