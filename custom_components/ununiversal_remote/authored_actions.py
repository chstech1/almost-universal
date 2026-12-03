"""Validate a deployment manifest and map stock notifications to saved actions."""

from dataclasses import dataclass, field
from hmac import compare_digest, digest
import re
from time import monotonic

from homeassistant.core import Context

from .menu import CONTROLS, DOMAIN
from .menu_draft import ACTION_DOMAINS, _canonical, _page_bindings, compile_summary, expanded_favorites
from .stock import AUTHORED_BUTTON_KIND, AUTHORED_BUTTONS, AUTHORED_TILE_KIND

AUTHORED_TILE_EVENT = f"{DOMAIN}_authored_tile"
AUTHORED_BUTTON_EVENT = f"{DOMAIN}_authored_button"
AUTHORED_ACTIONS_PROFILE = "authored_actions_v1"


def authored_actions(draft, reachable):
    """Project supported reachable gestures onto their wire slots."""
    draft = expanded_favorites(draft)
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
class AuthoredActionsPin:
    address: str
    manufacturer_id: str
    revision: int
    layout_sha256: str
    key: str = field(repr=False)
    fingerprint: str = field(repr=False)
    profile: str = AUTHORED_ACTIONS_PROFILE

    @classmethod
    def parse(cls, manifest):
        if not isinstance(manifest, dict) or set(manifest) != set(cls.__dataclass_fields__):
            raise ValueError("Provide the matching authored_actions_v1 deployment manifest.")
        pin = cls(**manifest)
        values = (
            (pin.address, r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"),
            (pin.manufacturer_id, r"[0-9a-f]{12}"),
            (pin.layout_sha256, r"[0-9a-f]{64}"),
            (pin.key, r"[0-9a-f]{64}"),
            (pin.fingerprint, r"[0-9a-f]{64}"),
        )
        if (pin.profile != AUTHORED_ACTIONS_PROFILE or type(pin.revision) is not int or pin.revision < 1
                or any(not isinstance(value, str) or not re.fullmatch(pattern, value)
                       for value, pattern in values)):
            raise ValueError("The authored action deployment manifest is invalid.")
        return pin

    @property
    def tag(self):
        return bytes.fromhex(self.fingerprint[:12])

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



@dataclass(eq=False)
class AuthoredDispatch:
    pin: AuthoredActionsPin
    context: Context
    actions: dict
    activation: object
    installed: bool = False
    since: float = field(default_factory=monotonic)
    pending: set = field(default_factory=set)


@dataclass(frozen=True)
class AuthoredPress:
    dispatch: AuthoredDispatch
    key: tuple[int, int, int]
    timestamp: int

    @property
    def details(self):
        kind, page, slot = self.key
        return {"page_id": page, "item_id" if kind == AUTHORED_TILE_KIND else "control_id": slot,
                "timestamp": self.timestamp}
