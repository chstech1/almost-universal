"""Home Assistant entity roles and editable preset pages."""

from unicodedata import normalize

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.light import ColorMode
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


def role(label, *domains, required=False):
    return {"label": label, "domains": list(domains), **({"required": True} if required else {})}


TEMPLATES.update({
    "lights": {"label": "Room Lights", "roles": {
        "light": role("Main light", "light", required=True), "accent": role("Accent light", "light"),
        "off": role("All off routine", "script", "scene"),
    }},
    "shades": {"label": "Shades & Blinds", "roles": {"cover": role("Shade or group", "cover", required=True)}},
    "scenes": {"label": "Scenes", "roles": {
        f"scene_{index}": role(f"Scene {index}", "scene", "script", required=index == 1)
        for index in range(1, 5)
    }},
})
TEMPLATES["tv"]["physical_roles"] = {
    "primary": role("TV or streaming player", "media_player", "remote", required=True),
    "display": role("Separate TV or display", "media_player"),
    "remote": TEMPLATES["tv"]["roles"]["remote"],
    "tuner": role("Separate tuner remote", "remote"),
    "volume": TEMPLATES["tv"]["roles"]["volume"],
    "power": POWER_ROLE, "setup": role("TV input or setup routine", "script", "scene", "automation"),
}
TEMPLATES["music"]["physical_roles"] = {
    **{key: value for key, value in TEMPLATES["music"]["roles"].items() if key != "setup"}, "favorite": role("Station or playlist routine", "script", "scene"),
}
TEMPLATES["climate"]["physical_roles"] = {"climate": TEMPLATES["climate"]["roles"]["climate"]}
TEMPLATES["fan"]["physical_roles"] = {"fan": TEMPLATES["fan"]["roles"]["fan"]}
PHYSICAL_ONLY = {"lights", "shades", "scenes"}


def template_page(template, choices, get_state, *, interactive=False, physical=False):
    """Build a page from validated same-domain entities and advertised capabilities."""
    physical = physical or template in PHYSICAL_ONLY
    roles = (TEMPLATES[template].get("physical_roles") if physical else None) or TEMPLATES[template]["roles"]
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

    if physical and template != "blank":
        return physical_page(template, entities)

    page = {"title": "New page" if template == "blank" else TEMPLATES[template]["label"],
            "mode": "menu" if template == "blank" else "device", "controls": {}, "fields": {}}
    if template == "blank":
        return page
    page["controls"]["soft_4"] = {"label": "Back", "back": True}
    if setup := entities.get("setup"):
        page["on_entry"] = validate_entry_action(
            {"kind": setup.domain, "target": setup.entity_id}, "On entry")

    def action(key, kind, label, state):
        required = ACTION_FEATURES.get(kind)
        if not required or _supported(state, required):
            page["controls"][key] = {"label": label, "action": {"kind": kind, "target": state.entity_id}}

    if template == "climate":
        state = entities["climate"]
        modes = state.attributes.get("hvac_modes", (state.state,))
        if not isinstance(modes, (list, tuple)):
            modes = (state.state,)
        single = _supported(state, ClimateEntityFeature.TARGET_TEMPERATURE)
        ranged = "heat_cool" in modes and _supported(state, ClimateEntityFeature.TARGET_TEMPERATURE_RANGE)
        for mode, keys in (("heat", ("up", "down")), ("cool", ("right", "left"))):
            if ranged or (single and mode in modes):
                action(keys[0], f"{mode}_up", f"{mode.title()} +", state)
                action(keys[1], f"{mode}_down", f"{mode.title()} −", state)
    elif template == "fan":
        state = entities["fan"]
        can_on = _supported(state, FanEntityFeature.TURN_ON)
        can_off = _supported(state, FanEntityFeature.TURN_OFF)
        if can_on or can_off:
            kind, label = ("fan", "Power") if can_on and can_off else ("fan_on", "On") if can_on else ("fan_off", "Off")
            action("soft_1", kind, label, state)
        if _supported(state, FanEntityFeature.SET_SPEED):
            action("soft_2", "fan_speed_down", "Speed −", state)
            action("soft_3", "fan_speed_up", "Speed +", state)
    elif template == "tv":
        state = entities["display"]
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
        action("soft_1", "media_play", "Play", state)
        action("soft_2", "media_pause", "Pause", state)

    if template in ("tv", "music"):
        volume = entities.get("volume", state)
        if _supported(volume, ACTION_FEATURES["volume_up"]):
            action("volume_up", "volume_up", "Volume +", volume)
            action("volume_down", "volume_down", "Volume −", volume)
        if _supported(volume, ACTION_FEATURES["mute_toggle"]):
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


def physical_page(template, entities):
    """Suggest device actions on the V06 keys before adding any on-screen shortcuts."""
    page = {"title": "Watch TV" if template == "tv" else TEMPLATES[template]["label"], "layout": "list" if template == "scenes" else "tiles",
            "dpad": "cursor" if template == "scenes" else "device", "presentation": template,
            "icon": {**PAGE_ICONS, "lights": "lightbulb", "shades": "blinds", "scenes": "grid-2x2"}[template],
            "controls": {"soft_4": {"label": "Back", "back": True, "icon": "undo-2"}},
            "items": [], "next_item_id": 1, "fields": {}}
    controls = page["controls"]

    def bind(key, kind, label, state, **parameters):
        feature = ACTION_FEATURES.get(kind)
        if state is not None and (not feature or _supported(state, feature)):
            controls[key] = {"label": label, "action": {"kind": kind, "target": state.entity_id, **parameters}}

    if template in ("tv", "music"):
        player = entities.get("primary") or entities.get("player")
        audio = entities.get("volume") or (player if player.domain == "media_player" else None)
        bind("volume_up", "volume_up", "Volume +", audio)
        bind("volume_down", "volume_down", "Volume -", audio)
        bind("mute", "mute_toggle", "Mute", audio)
        nav = entities.get("remote") or player
        if template == "tv":
            display = entities.get("display") or (player if player.domain == "media_player" else None)
            if power := entities.get("power"):
                bind("soft_1", power.domain, "Start", power)
            else:
                bind("soft_1", "media_on", "TV On", display)
            bind("soft_2", "media_off", "TV Off", display)
            if nav.domain == "remote":
                for key, command in (("up", "up"), ("down", "down"), ("left", "left"), ("right", "right"),
                                     ("ok", "select"), ("soft_3", "menu")):
                    bind(key, f"remote_{command}", "Menu" if command == "menu" else command.title(), nav)
            else:
                if _supported(nav, MediaPlayerEntityFeature.PLAY) and _supported(nav, MediaPlayerEntityFeature.PAUSE):
                    bind("ok", "media_play_pause", "Play/Pause", nav)
                elif _supported(nav, MediaPlayerEntityFeature.PLAY):
                    bind("ok", "media_play", "Play", nav)
                elif _supported(nav, MediaPlayerEntityFeature.PAUSE):
                    bind("ok", "media_pause", "Pause", nav)
            if setup := entities.get("setup"):
                bind("soft_3", setup.domain, "Input", setup)
            tuner = entities.get("tuner")
            bind("channel_up", "remote_channel_up", "Channel +", tuner)
            bind("channel_down", "remote_channel_down", "Channel -", tuner)
        else:
            bind("left", "media_previous", "Previous", player)
            bind("right", "media_next", "Next", player)
            if _supported(player, MediaPlayerEntityFeature.PLAY) and _supported(player, MediaPlayerEntityFeature.PAUSE):
                bind("ok", "media_play_pause", "Play/Pause", player)
            elif _supported(player, MediaPlayerEntityFeature.PLAY):
                bind("ok", "media_play", "Play", player)
            else:
                bind("ok", "media_pause", "Pause", player)
            if favorite := entities.get("favorite"):
                bind("soft_1", favorite.domain, "Favorite", favorite)
    elif template == "climate":
        state = entities["climate"]
        modes = state.attributes.get("hvac_modes", ())
        if not isinstance(modes, (list, tuple)):
            modes = ()
        single = _supported(state, ClimateEntityFeature.TARGET_TEMPERATURE)
        both = _supported(state, ClimateEntityFeature.TARGET_TEMPERATURE_RANGE) or (single and {"heat", "cool"} <= set(modes))
        if both or single and "heat" in modes:
            bind("up", "heat_up", "Heat +", state)
            bind("down", "heat_down", "Heat -", state)
        if both or single and "cool" in modes:
            bind("right" if both else "up", "cool_up", "Cool +", state)
            bind("left" if both else "down", "cool_down", "Cool -", state)
        presets = state.attributes.get("preset_modes", ())
        if isinstance(presets, (list, tuple)):
            for key, name in (("soft_1", "comfort"), ("soft_2", "eco")):
                if preset := next((value for value in presets if isinstance(value, str) and value.casefold() == name), None):
                    bind(key, "climate_preset", name.title(), state, preset_mode=preset)
    elif template == "fan":
        state = entities["fan"]
        bind("soft_1", "fan_on", "On", state)
        bind("soft_2", "fan_off", "Off", state)
        bind("up", "fan_speed_up", "Speed +", state)
        bind("down", "fan_speed_down", "Speed -", state)
        bind("soft_3", "fan_percentage", "Quiet", state, percentage=25)
    elif template == "lights":
        main = entities["light"]
        bind("soft_1", "light", "Main", main)
        bind("soft_2", "light", "Accent", entities.get("accent"))
        modes = main.attributes.get("supported_color_modes") or ()
        if any(mode not in (ColorMode.ONOFF, ColorMode.UNKNOWN) for mode in modes):
            bind("up", "light_up", "Brighter", main)
            bind("down", "light_down", "Dimmer", main)
        if off := entities.get("off"):
            bind("soft_3", off.domain, "All off", off)
        elif "accent" not in entities:
            bind("soft_3", "light_off", "All off", main)
    elif template == "shades":
        state = entities["cover"]
        bind("up", "open_cover", "Open", state)
        bind("down", "close_cover", "Close", state)
        bind("ok", "stop_cover", "Stop", state)
        bind("soft_1", "cover_position", "Halfway", state, position=50)
    else:
        for role_id, scene in entities.items():
            title = normalize("NFKD", scene.name).encode("ascii", "ignore").decode()
            title = " ".join(title.split())[:26].strip()
            page["items"].append({"id": int(role_id[-1]), "label": title or f"Scene {role_id[-1]}",
                                  "action": {"kind": scene.domain, "target": scene.entity_id}})
        page["next_item_id"] = max(item["id"] for item in page["items"]) + 1
    return page


def interactive_page(template, page):
    """Add native screen controls while keeping the same HA capability checks."""
    page.pop("mode")
    controls = page["controls"]
    page.update(dpad="device" if template == "tv" else "cursor", layout="tiles",
                presentation=template, icon=PAGE_ICONS[template], items=[])
    controls["soft_4"]["icon"] = "undo-2"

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
