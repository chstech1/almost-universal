"""Home Assistant entity roles and editable preset pages."""

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.media_player import MediaPlayerEntityFeature

from .menu_draft import ACTION_FEATURES, ENTRY_ACTIONS, _supported, validate_entry_action

VOLUME = int(ACTION_FEATURES["volume_up"] | ACTION_FEATURES["mute_toggle"])
PLAY_PAUSE = int(ACTION_FEATURES["media_play"] | ACTION_FEATURES["media_pause"])
PLAYBACK = PLAY_PAUSE | int(ACTION_FEATURES["media_previous"] | ACTION_FEATURES["media_next"])
DISPLAY = int(MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
              | MediaPlayerEntityFeature.SELECT_SOURCE)
TEMPLATES = {
    "blank": {"label": "Blank", "roles": {}},
    "climate": {"label": "Climate", "roles": {
        "climate": {"label": "Which thermostat?", "domains": ["climate"], "required": True},
    }},
    "fan": {"label": "Fan", "roles": {
        "fan": {"label": "Which fan?", "domains": ["fan"], "required": True},
    }},
    "tv": {"label": "TV / Video", "roles": {
        "display": {"label": "Which TV or display?", "domains": ["media_player"], "required": True,
                    "device_class": "tv", "fallback_feature": DISPLAY, "fallback_attribute": "source"},
        "remote": {"label": "Which entity controls the set-top box or player?", "domains": ["remote", "media_player"],
                   "domain_features": {"media_player": PLAY_PAUSE}},
        "volume": {"label": "Which TV or receiver handles volume?", "domains": ["media_player"], "feature": VOLUME},
    }},
    "music": {"label": "Music", "roles": {
        "player": {"label": "Which player controls music?", "domains": ["media_player"], "required": True,
                   "feature": PLAYBACK},
        "volume": {"label": "Which speaker or receiver handles volume?", "domains": ["media_player"], "feature": VOLUME},
    }},
}
SETUP_ROLE = {"label": "What should run on entry?", "domains": list(ENTRY_ACTIONS)}
POWER_ROLE = {"label": "Which script or automation powers the setup on?", "domains": list(ENTRY_ACTIONS)}
for name in ("climate", "fan", "tv", "music"):
    TEMPLATES[name]["roles"]["setup"] = SETUP_ROLE
TEMPLATES["tv"]["roles"]["power"] = POWER_ROLE


def template_page(template, choices, get_state, *, interactive=False):
    """Build a page from validated same-domain entities and advertised capabilities."""
    roles = TEMPLATES[template]["roles"]
    if choices.keys() - roles.keys():
        raise ValueError("This template has no such entity role.")
    entities = {}
    for role, spec in roles.items():
        entity_id = choices.get(role, "")
        if not entity_id and not spec.get("required"):
            continue
        state = get_state(entity_id) if isinstance(entity_id, str) and len(entity_id) <= 128 else None
        domain = entity_id.partition(".")[0] if isinstance(entity_id, str) else None
        feature = spec.get("domain_features", {}).get(domain, spec.get("feature"))
        if state is None or domain not in spec["domains"] or (feature and not _supported(state, feature)):
            raise ValueError(f"{spec['label']} Select an entity that supports this role.")
        if device_class := spec.get("device_class"):
            reported = state.attributes.get("device_class")
            if reported != device_class and (reported or not (
                spec["fallback_attribute"] in state.attributes or _supported(state, spec["fallback_feature"])
            )):
                raise ValueError(f"{spec['label']} Select a media player with display controls.")
        entities[role] = state

    page = {"title": "New page" if template == "blank" else TEMPLATES[template]["label"],
            "mode": "menu" if template == "blank" else "device", "controls": {}, "fields": {}}
    if template == "blank":
        return page
    page["controls"]["soft_4"] = {"label": "Back", "back": True}
    if setup := entities.get("setup"):
        page["on_entry"] = validate_entry_action(
            {"kind": setup.domain, "target": setup.entity_id}, "On entry")

    def readout(kind, label, state):
        page["fields"][str(len(page["fields"]) + 1)] = {"kind": kind, "label": label, "target": state.entity_id}

    def action(key, kind, label, state):
        required = ACTION_FEATURES.get(kind)
        if not required or _supported(state, required):
            page["controls"][key] = {"label": label, "action": {"kind": kind, "target": state.entity_id}}

    if template == "climate":
        state = entities["climate"]
        readout("room_temperature", "Room", state)
        modes = state.attributes.get("hvac_modes", (state.state,))
        if not isinstance(modes, (list, tuple)):
            modes = (state.state,)
        single = _supported(state, ClimateEntityFeature.TARGET_TEMPERATURE)
        ranged = "heat_cool" in modes and _supported(state, ClimateEntityFeature.TARGET_TEMPERATURE_RANGE)
        for mode, keys in (("heat", ("up", "down")), ("cool", ("right", "left"))):
            if ranged or (single and mode in modes):
                readout(f"{mode}_target", mode.title(), state)
                action(keys[0], f"{mode}_up", f"{mode.title()} +", state)
                action(keys[1], f"{mode}_down", f"{mode.title()} −", state)
    elif template == "fan":
        state = entities["fan"]
        readout("fan_power", "Power", state)
        can_on = _supported(state, FanEntityFeature.TURN_ON)
        can_off = _supported(state, FanEntityFeature.TURN_OFF)
        if can_on or can_off:
            kind, label = ("fan", "Power") if can_on and can_off else ("fan_on", "On") if can_on else ("fan_off", "Off")
            action("soft_1", kind, label, state)
        if _supported(state, FanEntityFeature.SET_SPEED):
            readout("fan_speed", "Speed", state)
            action("soft_2", "fan_speed_down", "Speed −", state)
            action("soft_3", "fan_speed_up", "Speed +", state)
    elif template == "tv":
        state = entities["display"]
        readout("tv_power", "Display", state)
        if "source" in state.attributes or _supported(state, MediaPlayerEntityFeature.SELECT_SOURCE):
            readout("tv_input", "Input", state)
        if power := entities.get("power"):
            action("soft_1", power.domain, "Power on", power)
        else:
            action("soft_1", "media_on", "On", state)
        action("soft_2", "media_off", "Off", state)
        if remote := entities.get("remote"):
            if remote.domain == "remote":
                for key, command in (("up", "up"), ("down", "down"), ("left", "left"), ("right", "right"),
                                     ("ok", "select"), ("back", "menu"), ("home", "home")):
                    action(key, f"remote_{command}", command.title(), remote)
                action("soft_3", "remote_play", "Play", remote)
            else:
                action("ok", "media_play", "Play", remote)
                action("soft_3", "media_pause", "Pause", remote)
    else:
        state = entities["player"]
        readout("now_playing", "Now playing", state)
        action("soft_1", "media_play", "Play", state)
        action("soft_2", "media_pause", "Pause", state)
        if interactive:
            readout("playback_state", "Playback", state)

    if template in ("tv", "music"):
        volume = entities.get("volume", state)
        if _supported(volume, ACTION_FEATURES["volume_up"]):
            readout("tv_volume", "Volume", volume)
            action("volume_up", "volume_up", "Volume +", volume)
            action("volume_down", "volume_down", "Volume −", volume)
        if _supported(volume, ACTION_FEATURES["mute_toggle"]):
            readout("tv_mute", "Mute", volume)
            action("mute", "mute_toggle", "Mute", volume)
    if not interactive:
        return page
    interactive_page(template, page)
    if template == "music":
        action("soft_1", "media_previous", "Prev", state)
        action("soft_3", "media_next", "Next", state)
    for control in page["controls"].values():
        kind = control.get("action", {}).get("kind")
        if kind in ACTION_ICONS:
            control["icon"] = ACTION_ICONS[kind]
    return page


PAGE_ICONS = {"climate": "thermometer", "fan": "fan", "tv": "tv", "music": "music-2"}
READOUT_ICONS = {"room_temperature": "thermometer", "heat_target": "flame", "cool_target": "snowflake",
                 "fan_power": "power", "fan_speed": "gauge", "tv_power": "tv", "tv_input": "cable",
                 "tv_volume": "volume-2", "tv_mute": "volume-x", "now_playing": "music-2",
                 "playback_state": "play"}
CLIMATE_LABELS = {"room_temperature": "Room temperature", "heat_target": "Heat target", "cool_target": "Cool target"}
CLIMATE_ACTION_LABELS = {"heat_up": "Raise heat", "heat_down": "Lower heat",
                         "cool_up": "Raise cool", "cool_down": "Lower cool"}
ACTION_ICONS = {
    "heat_up": "plus", "heat_down": "minus", "cool_up": "plus", "cool_down": "minus",
    "fan": "power", "fan_on": "power", "fan_off": "power", "fan_speed_down": "minus", "fan_speed_up": "plus",
    "media_previous": "skip-back", "media_next": "skip-forward",
    "media_play": "play", "media_pause": "pause", "remote_play": "play",
    "media_on": "power", "media_off": "power", "script": "power", "automation": "power",
    "volume_up": "plus", "volume_down": "minus", "mute_toggle": "volume-x",
}


def interactive_page(template, page):
    """Add native screen controls while keeping the same HA capability checks."""
    page.pop("mode")
    controls = page["controls"]
    page.update(dpad="device" if template == "tv" else "cursor", layout="tiles",
                presentation=template, icon=PAGE_ICONS[template], items=[])
    controls["soft_4"]["icon"] = "undo-2"
    for field in page["fields"].values():
        field["icon"] = READOUT_ICONS[field["kind"]]
        if template == "climate":
            field["label"] = CLIMATE_LABELS[field["kind"]]

    def item(control):
        page["items"].append({"id": len(page["items"]) + 1, "icon": ACTION_ICONS[control["action"]["kind"]], **control})

    if template in ("climate", "fan"):
        keys = ("down", "up", "left", "right") if template == "climate" else ("soft_1", "soft_2", "soft_3")
        for key in keys:
            if key in controls:
                control = controls.pop(key)
                if template == "climate":
                    control["label"] = CLIMATE_ACTION_LABELS[control["action"]["kind"]]
                item(control)
    elif template == "music":
        for key in ("soft_1", "soft_2", "volume_down", "volume_up"):
            if key not in controls:
                continue
            item(controls.pop(key) if key.startswith("soft_") else controls[key])
    page["next_item_id"] = len(page["items"]) + 1
    if template != "tv" and not page["items"]:
        page["dpad"] = "none"
