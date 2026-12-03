"""Validate and project Home Assistant-owned handheld menu drafts."""

import asyncio
from contextlib import asynccontextmanager
from functools import cached_property
from hashlib import sha256
import json
from pathlib import Path
import re
from unicodedata import category

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.light import ColorMode
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.const import MAX_LENGTH_STATE_STATE
from homeassistant.core import CoreState
from homeassistant.helpers.storage import Store

from .menu import DOMAIN, ENTITY, ENTITY_ACTIONS, SOFT_KEYS, TEMPERATURE_ACTIONS, _numeric, temperature_change
from .stock import HANDHELD_KEYS

FORMAT = "almost-universal-menu"
MAX_PAGES = 16
MAX_ITEMS = 8
MAX_FAVORITES = 32
MAX_DRAFT = 32768
MAX_LAYOUT = 8192
MAX_FLOW_COORDINATE = 4096
FIELD_IDS = ("1", "2", "3", "4")
DEVICE_KEYS = SOFT_KEYS + tuple(key for key in HANDHELD_KEYS if key not in SOFT_KEYS)
DPAD_KEYS = ("up", "down", "left", "right", "ok")
PRESENTATIONS = ("climate", "fan", "tv", "music", "lights", "shades", "scenes")
ICON_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
MENU_ICONS = json.loads(Path(__file__).with_name("menu-icons.json").read_text(encoding="utf-8"))
THEME_ROLES = ("panel", "surface", "text", "muted", "focus", "on_focus", "line", "alert")
MAX_CUSTOM_THEMES = 16
CUSTOM_THEME_ID = re.compile(r"custom-[1-9][0-9]{0,2}")
BUILTIN_THEMES = {
    id_: {"name": name, "colors": dict(zip(THEME_ROLES, ("#" + value for value in colors.split()), strict=True))}
    for id_, name, colors in (
        ("almost-universal", "Almost Universal", "121716 212821 f2f3eb acb5ad d6ef95 1a2415 353e39 ffd098"),
        ("midnight-blue", "Midnight Blue", "101828 1b2840 f1f6fe afc0d9 91b4ff 101e39 344862 ffc18a"),
        ("deep-ocean", "Deep Ocean", "0b2329 12353d eafbf8 a1cdc9 72e1d1 0a2a2a 2e5259 ffd097"),
        ("glacier", "Glacier", "eaf4fa d9eaf4 122c3e 385367 176489 f5faff b1ccd9 8d321c"),
        ("forest", "Forest", "121e15 1e3223 f0f5e9 b3c7ae a0d689 152b19 374f3a ffcb9e"),
        ("amber-dusk", "Amber Dusk", "241c12 392c1b fcf4e4 dec8a7 f4bf68 352513 55432d ffb391"),
        ("mulberry", "Mulberry", "26192a 38243c f9eff8 dabbd7 e9a9d7 381c36 59415d ffc5a3"),
        ("ember", "Ember", "271a18 3a2623 fcf0e8 e0bfb3 f89e84 3d2019 593d37 ffd3a0"),
        ("paper", "Paper", "f7f3e8 ece4d3 252117 555041 385f44 f8faf3 cfc6b4 863420"),
        ("high-contrast", "High Contrast", "000000 141414 ffffff dbdcdd ffe55b 000000 6a6a6a ffa5a5"),
    )
}
ACTION_FEATURES = {
    "open_cover": CoverEntityFeature.OPEN,
    "close_cover": CoverEntityFeature.CLOSE,
    "stop_cover": CoverEntityFeature.STOP,
    "volume_up": MediaPlayerEntityFeature.VOLUME_STEP | MediaPlayerEntityFeature.VOLUME_SET,
    "volume_down": MediaPlayerEntityFeature.VOLUME_STEP | MediaPlayerEntityFeature.VOLUME_SET,
    "mute_toggle": MediaPlayerEntityFeature.VOLUME_MUTE,
    "media_on": MediaPlayerEntityFeature.TURN_ON,
    "media_off": MediaPlayerEntityFeature.TURN_OFF,
    "media_play": MediaPlayerEntityFeature.PLAY,
    "media_pause": MediaPlayerEntityFeature.PAUSE,
    "media_next": MediaPlayerEntityFeature.NEXT_TRACK,
    "media_previous": MediaPlayerEntityFeature.PREVIOUS_TRACK,
    "media_source": MediaPlayerEntityFeature.SELECT_SOURCE,
    "climate_preset": ClimateEntityFeature.PRESET_MODE,
    "cover_position": CoverEntityFeature.SET_POSITION,
    "fan_percentage": FanEntityFeature.SET_SPEED,
    "fan_on": FanEntityFeature.TURN_ON,
    "fan_off": FanEntityFeature.TURN_OFF,
    "fan_speed_up": FanEntityFeature.SET_SPEED,
    "fan_speed_down": FanEntityFeature.SET_SPEED,
}
REMOTE_COMMANDS = ("up", "down", "left", "right", "select", "menu", "home", "play", "pause",
                   "channel_up", "channel_down")
ACTION_PARAMETERS = {
    "media_source": ("source", "source_list"),
    "climate_preset": ("preset_mode", "preset_modes"),
    "fan_percentage": ("percentage", None),
    "cover_position": ("position", None),
}
ACTION_SERVICES = {
    **ENTITY_ACTIONS,
    **{f"remote_{key}": ("remote", "send_command") for key in REMOTE_COMMANDS},
    "volume_up": ("media_player", "volume_up"), "volume_down": ("media_player", "volume_down"),
    "mute_toggle": ("media_player", "volume_mute"), "automation": ("automation", "trigger"),
    "media_on": ("media_player", "turn_on"), "media_off": ("media_player", "turn_off"),
    "media_play": ("media_player", "media_play"), "media_pause": ("media_player", "media_pause"),
    "media_next": ("media_player", "media_next_track"), "media_previous": ("media_player", "media_previous_track"),
    "media_play_pause": ("media_player", "media_play_pause"), "media_source": ("media_player", "select_source"),
    "climate_preset": ("climate", "set_preset_mode"), "fan_percentage": ("fan", "set_percentage"),
    "cover_position": ("cover", "set_cover_position"),
    "light_on": ("light", "turn_on"), "light_off": ("light", "turn_off"),
    "light_up": ("light", "turn_on"), "light_down": ("light", "turn_on"),
    "fan_on": ("fan", "turn_on"), "fan_off": ("fan", "turn_off"),
    "fan_speed_up": ("fan", "increase_speed"), "fan_speed_down": ("fan", "decrease_speed"),
    "input_select": ("input_select", "select_option"),
}
FIELD_TYPES = {
    "light_power": ("light", "Light power"),
    "fan_power": ("fan", "Fan power"),
    "fan_speed": ("fan", "Fan speed"),
    "cover_position": ("cover", "Cover position"),
    "cover_state": ("cover", "Cover state"),
    "tv_power": ("media_player", "TV power"),
    "tv_volume": ("media_player", "TV volume"),
    "tv_mute": ("media_player", "TV mute"),
    "tv_input": ("media_player", "TV input"),
    "tv_app": ("media_player", "TV app"),
    "now_playing": ("media_player", "Now playing title"),
    "playback_state": ("media_player", "Playback state"),
    "room_temperature": ("climate", "Measured room temperature"),
    "heat_target": ("climate", "Heat target"),
    "cool_target": ("climate", "Cool target"),
}
ACTION_LABELS = {
    "light": "Toggle light", "switch": "Toggle switch", "fan": "Toggle fan",
    "script": "Run script", "scene": "Activate scene",
    "open_cover": "Open cover", "close_cover": "Close cover", "stop_cover": "Stop cover",
    "heat_up": "Raise heat target", "heat_down": "Lower heat target",
    "cool_up": "Raise cool target", "cool_down": "Lower cool target",
    **{f"remote_{key}": f"Remote · {key.capitalize()}" for key in REMOTE_COMMANDS},
    "volume_up": "Raise volume", "volume_down": "Lower volume", "mute_toggle": "Toggle mute",
    "automation": "Trigger automation · check conditions",
    "media_on": "Turn media device on", "media_off": "Turn media device off",
    "media_play": "Play media", "media_pause": "Pause media",
    "media_next": "Next track", "media_previous": "Previous track",
    "media_play_pause": "Play or pause", "media_source": "Select input",
    "climate_preset": "Set climate preset", "fan_percentage": "Set fan speed",
    "cover_position": "Set shade position", "light_on": "Turn lights on", "light_off": "Turn lights off",
    "light_up": "Raise brightness", "light_down": "Lower brightness",
    "fan_on": "Turn fan on", "fan_off": "Turn fan off", "fan_speed_up": "Raise fan speed",
    "fan_speed_down": "Lower fan speed",
    "input_select": "Input select",
}
ACTION_DOMAINS = {kind: domain for kind, (domain, _) in ACTION_SERVICES.items()} | dict.fromkeys(TEMPERATURE_ACTIONS, "climate")
ENTRY_ACTIONS = {"script": "script", "automation": "automation"}

DEFAULT_DRAFT = {
    "format": FORMAT, "version": 1, "entry": 1, "next_page_id": 5,
    "pages": {
        "1": {"title": "Home", "mode": "menu", "controls": {
            "soft_1": {"label": "TV", "link": 2},
            "soft_2": {"label": "Lights", "link": 3},
            "soft_3": {"label": "Temp", "link": 4},
        }},
        "2": {"title": "TV", "mode": "device", "controls": {"soft_4": {"label": "Back", "back": True}}},
        "3": {"title": "Lights", "mode": "device", "controls": {"soft_4": {"label": "Back", "back": True}}},
        "4": {"title": "Temp", "mode": "device", "controls": {"soft_4": {"label": "Back", "back": True}}},
    },
}


def _record(value, allowed, label):
    if not isinstance(value, dict) or value.keys() - set(allowed):
        raise ValueError(f"{label} has invalid fields.")
    return value


def _label(value, limit, label, *, required=True):
    if not isinstance(value, str) or len(value) > limit or any(category(char).startswith("C") for char in value):
        raise ValueError(f"{label} must be plain text up to {limit} UTF-8 bytes.")
    value = value.strip()
    if len(value.encode()) > limit or (required and not value):
        raise ValueError(f"{label} must be 1–{limit} UTF-8 bytes.")
    return value


def _icon(value, label):
    if not isinstance(value, str) or len(value) > 32 or not ICON_ID.fullmatch(value):
        raise ValueError(f"{label} has an invalid icon ID.")
    return value


def _theme_reference(value, themes, label):
    if not isinstance(value, str) or value not in themes and value not in BUILTIN_THEMES:
        raise ValueError(f"{label} references an unknown theme.")
    return value


def _luminance(color, rgb565):
    channels = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    if rgb565:
        r, g, b = channels
        channels = [(r & 0xf8) | (r >> 5), (g & 0xfc) | (g >> 6), (b & 0xf8) | (b >> 5)]
    srgb = [value / 255 for value in channels]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in srgb]
    return sum(weight * channel for weight, channel in zip((0.2126, 0.7152, 0.0722), linear, strict=True))


def _theme_colors(value, name):
    colors = _record(value, THEME_ROLES, f"Theme {name} colors")
    for role in THEME_ROLES:
        color = colors.get(role)
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError(f"Theme {name} needs an opaque hex color for {role.replace('_', ' ')}.")
    pairs = [("on_focus", "focus", 4.5)]
    for background in ("panel", "surface"):
        pairs.extend((role, background, 4.5) for role in ("text", "muted", "alert"))
        pairs.append(("focus", background, 3))
    for rgb565 in (False, True):
        levels = {role: _luminance(color, rgb565) for role, color in colors.items()}
        for foreground, background, minimum in pairs:
            dark, light = sorted((levels[foreground], levels[background]))
            if (light + .05) / (dark + .05) < minimum:
                first, second = (role.replace("_", " ") for role in (foreground, background))
                space = "RGB565" if rgb565 else "sRGB"
                raise ValueError(f"Theme {name} needs {minimum}:1 contrast between {first} and {second} in {space}.")
    return {role: colors[role].lower() for role in THEME_ROLES}


def _custom_themes(value):
    if not isinstance(value, dict) or len(value) > MAX_CUSTOM_THEMES:
        raise ValueError(f"Keep at most {MAX_CUSTOM_THEMES} custom themes per draft.")
    themes = {}
    for id_, theme in value.items():
        if not isinstance(id_, str) or not CUSTOM_THEME_ID.fullmatch(id_) or int(id_[7:]) > 255:
            raise ValueError("Custom theme IDs must be custom-1 through custom-255.")
        _record(theme, ("name", "colors"), f"Theme {id_}")
        name = _label(theme.get("name"), 40, f"Theme {id_} name")
        themes[id_] = {"name": name, "colors": _theme_colors(theme.get("colors"), name)}
    return themes


def _binding(value, kinds, label, *, field=False, visual=False):
    allowed = ("kind", "label", "target") if field else ("kind", "target")
    kind = value.get("kind") if isinstance(value, dict) else None
    parameter = ACTION_PARAMETERS.get(kind) if isinstance(kind, str) and not field else None
    if parameter:
        allowed += (parameter[0],)
    is_input_select = isinstance(value, dict) and value.get("kind") == "input_select" and "input_select" in kinds
    if is_input_select:
        allowed += ("primary", "alternate")
    if field and visual:
        allowed += ("icon",)
    _record(value, allowed, label)
    kind, target = value.get("kind"), value.get("target")
    if not isinstance(kind, str) or kind not in kinds:
        raise ValueError(f"{label} has an unknown kind.")
    if (not isinstance(target, str) or len(target) > 128 or not ENTITY.fullmatch(target)
            or not target.startswith(f"{kinds[kind]}.")):
        raise ValueError(f"{label} must select a {kinds[kind]} entity.")
    result = {**({"label": _label(value.get("label"), 16, label)} if field else {}),
              "kind": kind, "target": target}
    if "icon" in value:
        result["icon"] = _icon(value["icon"], label)
    if parameter:
        name, choices = parameter
        option = value.get(name)
        if choices:
            if not isinstance(option, str) or not option or len(option) > MAX_LENGTH_STATE_STATE:
                raise ValueError(f"{label} must select a valid {name.replace('_', ' ')}.")
        elif type(option) is not int or not 0 <= option <= 100:
            raise ValueError(f"{label} must set {name} from 0 to 100.")
        result[name] = option
    if is_input_select:
        for name in ("primary", "alternate"):
            if name == "alternate" and name not in value:
                continue
            option = value.get(name)
            if not isinstance(option, str) or len(option) > MAX_LENGTH_STATE_STATE:
                raise ValueError(f"{label} must select a valid {name} option.")
            result[name] = option
    return result


def validate_entry_action(value, label):
    return _binding(value, ENTRY_ACTIONS, label)


def _control(value, key, label, *, item=False, visual=False, enhanced=False, full_width=False):
    allowed = ("label", "link", "back", "action")
    _record(value, allowed + (("icon",) if visual else ()) + (("color",) if enhanced else ()), label)
    text = _label(value.get("label", ""), 32 if enhanced and full_width else 16, label,
                  required=item or key in SOFT_KEYS)
    if len(value.keys() & {"link", "back", "action"}) > 1:
        raise ValueError(f"{label} can have one behavior.")
    result = {"label": text} if text else {}
    if "link" in value:
        link = value["link"]
        if link is not None and (type(link) is not int or not 1 <= link <= 255):
            raise ValueError(f"{label} has an invalid navigation destination.")
        result["link"] = link
    if "back" in value:
        if value["back"] is not True:
            raise ValueError(f"{label} has an invalid Back binding.")
        result["back"] = True
    if "action" in value:
        result["action"] = _binding(value["action"], ACTION_DOMAINS, label)
    if "icon" in value:
        result["icon"] = _icon(value["icon"], label)
    if "color" in value:
        color = value["color"]
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError(f"{label} must use a six-digit button color.")
        result["color"] = color.lower()
    if not result:
        raise ValueError(f"{label} has no label or behavior.")
    return result


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _screen_items(page, title, visual, enhanced=False):
    items, next_id = page.get("items"), page.get("next_item_id")
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError(f"{title} supports up to {MAX_ITEMS} screen items.")
    ids, result = set(), []
    for item in items:
        allowed = ("id", "label", "link", "back", "action")
        _record(item, allowed + (("icon",) if visual else ()) + (("color",) if enhanced else ()),
                f"{title} screen item")
        id_ = item.get("id")
        if type(id_) is not int or not 1 <= id_ <= 255 or id_ in ids:
            raise ValueError(f"{title} has an invalid or duplicate screen item ID.")
        ids.add(id_)
        result.append({"id": id_, **_control({k: v for k, v in item.items() if k != "id"},
                                            None, f"{title} screen item {id_}", item=True, visual=visual,
                                            enhanced=enhanced, full_width=page["layout"] == "list")})
    if type(next_id) is not int or not max(ids, default=0) < next_id <= 256:
        raise ValueError(f"{title} has an invalid screen item counter.")
    return result


def _page_bindings(page):
    for key, control in page["controls"].items():
        yield {"button": key}, control, key not in DPAD_KEYS or page.get("dpad", "device") == "device"
    for item in page.get("items", ()):
        yield {"item": item["id"]}, item, page["dpad"] == "cursor"


def _favorite_actions(draft):
    result = {}
    for page_id, page in draft["pages"].items():
        for gesture, control, active in _page_bindings(page):
            if active and "action" in control:
                ref = gesture["button"] if "button" in gesture else f"item-{gesture['item']}"
                result[f"{page_id}:{ref}"] = control
    return result


def expanded_favorites(draft):
    """Materialize the generated Home shortcut and its signed command aliases."""
    if not draft.get("favorites_enabled"):
        return draft
    pages = draft["pages"]
    if len(pages) >= MAX_PAGES:
        raise ValueError("Free one page slot to add Favorites to Home.")
    home_id = str(draft["entry"])
    home = pages[home_id]
    if home.get("dpad") != "cursor" or home.get("layout") != "tiles":
        raise ValueError("Use the Tiles layout and Screen cursor on Home to show Favorites.")
    favorite_id = next(number for number in range(255, 0, -1) if str(number) not in pages)
    occupied = {item["id"] for item in home["items"]}
    shortcut = next(number for number in range(255, 0, -1) if number not in occupied)
    sources = _favorite_actions(draft)
    items = []
    for reference in draft.get("favorites", ()):
        if source := sources.get(reference):
            items.append({"id": len(items) + 1, "label": source.get("label") or ACTION_LABELS[source["action"]["kind"]][:16],
                          **{key: source[key] for key in ("action", "icon", "color") if key in source}})
    page = {"title": "Favorites", "layout": "list", "dpad": "cursor" if items else "none",
            "controls": {"soft_4": {"label": "Back", "back": True}}, "fields": {}, "items": items}
    return {**draft, "pages": {**pages, home_id: {**home, "favorites_row": True,
            "items": [*home["items"], {"id": shortcut, "label": "Favorites", "link": favorite_id}]},
            str(favorite_id): page}}


def describe_flow(draft):
    """Walk forward routes from Home and report every route, including unfinished ones."""
    pages = draft["pages"]
    reachable, pending = set(), [str(draft["entry"])]
    while pending:
        source = pending.pop()
        if source in reachable:
            continue
        reachable.add(source)
        pending.extend(str(control["link"]) for _, control, active in _page_bindings(pages[source])
                       if active and "link" in control and str(control["link"]) in pages)
    routes = []
    for source, page in sorted(pages.items(), key=lambda pair: int(pair[0])):
        for gesture, control, active in _page_bindings(page):
            if "link" in control:
                destination = control["link"]
                routes.append({
                    "source": int(source), **gesture, "destination": destination,
                    "status": "unassigned" if destination is None else "linked" if str(destination) in pages else "broken",
                    "reachable": source in reachable,
                    **({"active": active} if draft["version"] > 1 else {}),
                })
    return {
        "reachable": sorted(map(int, reachable)), "omitted": sorted(map(int, pages.keys() - reachable)),
        "routes": routes,
    }


def compose_layout(draft, flow=None):
    """Compile only reachable pages from an already validated draft."""
    if flow is None:
        draft = expanded_favorites(draft)
        flow = describe_flow(draft)
    if any(route["reachable"] and route.get("active", True) and route["status"] != "linked"
           for route in flow["routes"]):
        raise ValueError("Assign every unresolved navigation control on a reachable page to compile.")
    reachable = set(map(str, flow["reachable"]))
    layout = {"format": FORMAT, "version": _layout_version(draft, reachable), "entry": draft["entry"], "pages": {}}
    theme_ids = set()
    if "default_theme" in draft:
        layout["default_theme"] = draft["default_theme"]
        theme_ids.add(draft["default_theme"])
    for id_, page in draft["pages"].items():
        if id_ not in reachable:
            continue
        projection = {
            "title": page["title"],
            "controls": {},
            "fields": {slot: {key: field[key] for key in ("label", "kind", "icon") if key in field}
                       for slot, field in page["fields"].items()},
        }
        if draft["version"] == 1:
            projection["mode"] = page["mode"]
        else:
            projection.update(layout=page["layout"], dpad=page["dpad"], items=[])
            projection.update({key: page[key] for key in ("presentation", "icon") if key in page})
            if page.get("favorites_row"):
                projection["favorites_row"] = True
        if "theme" in page:
            projection["theme"] = page["theme"]
            theme_ids.add(page["theme"])
        for gesture, control, active in _page_bindings(page):
            projected = {**control, "action": True} if "action" in control else control
            if "item" in gesture:
                projection["items"].append(projected if active else
                                           {key: control[key] for key in ("id", "label", "icon") if key in control})
            elif active:
                projection["controls"][gesture["button"]] = projected
        layout["pages"][id_] = projection
    if theme_ids:
        palettes = BUILTIN_THEMES | draft.get("themes", {})
        layout["themes"] = {id_: palettes[id_]["colors"] for id_ in theme_ids}
    data = _canonical(layout)
    if len(data) > MAX_LAYOUT:
        raise ValueError("The handheld layout exceeds 8 KiB.")
    return data


def _layout_version(draft, reachable):
    if draft["version"] >= 5:
        return 5
    if draft["version"] < 4:
        return draft["version"]
    return 4 if "default_theme" in draft or any("theme" in draft["pages"][id_] for id_ in reachable) else 3


def validate_draft(draft):
    """Return a detached canonical draft after checking bounds and links."""
    version = draft.get("version") if isinstance(draft, dict) else None
    allowed = ("format", "version", "entry", "next_page_id", "pages", "flow_positions")
    enhanced = version == 5
    themed = version in (4, 5)
    metadata = ("favorites", "favorites_enabled", "receivers") if enhanced else ()
    _record(draft, allowed + (("themes", "default_theme") if themed else ()) + metadata, "Draft")
    if draft.get("format") != FORMAT or type(version) is not int or version not in (1, 2, 3, 4, 5):
        raise ValueError("Choose an Almost Universal menu draft v1 through v5.")
    visual = version >= 3
    themes = _custom_themes(draft.get("themes", {}))
    pages = draft.get("pages")
    if not isinstance(pages, dict) or not 1 <= len(pages) <= MAX_PAGES:
        raise ValueError(f"Add between 1 and {MAX_PAGES} pages.")
    if any(not isinstance(id_, str) or not re.fullmatch(r"[1-9][0-9]{0,2}", id_) or int(id_) > 255 for id_ in pages):
        raise ValueError("Page IDs must be decimal strings from 1 to 255.")
    entry, next_page = draft.get("entry"), draft.get("next_page_id")
    if type(entry) is not int or str(entry) not in pages:
        raise ValueError("Choose an existing entry page.")
    if type(next_page) is not int or not max(map(int, pages)) < next_page <= 256:
        raise ValueError("Draft page counter is invalid.")
    normalized = {}
    fields = {kind: domain for kind, (domain, _) in FIELD_TYPES.items()}
    for id_, page in pages.items():
        name = f"Page {id_}"
        common = ("title", "controls", "fields", "on_entry")
        options = ("mode",) if version == 1 else ("layout", "dpad", "items", "next_item_id")
        _record(page, common + options + (("presentation", "icon") if visual else ())
                + (("theme",) if themed else ()) + (("template_settings",) if enhanced else ()), name)
        title = _label(page.get("title"), 24, f"{name} title")
        if version == 1:
            mode = page.get("mode")
            if mode not in ("menu", "device"):
                raise ValueError(f"{title} must be a menu or device page.")
            config = {"mode": mode}
            keys = DEVICE_KEYS if mode == "device" else SOFT_KEYS
        else:
            layout, dpad = page.get("layout"), page.get("dpad")
            if layout not in ("tiles", "list") or dpad not in ("cursor", "device", "none"):
                raise ValueError(f"{title} has an invalid screen layout or D-pad role.")
            config = {"layout": layout, "dpad": dpad, "items": _screen_items(page, title, visual, enhanced),
                      "next_item_id": page["next_item_id"]}
            keys = DEVICE_KEYS
        if "presentation" in page:
            if page["presentation"] not in PRESENTATIONS:
                raise ValueError(f"{title} has an unknown template layout.")
            config["presentation"] = page["presentation"]
        if "icon" in page:
            config["icon"] = _icon(page["icon"], title)
        if "theme" in page:
            config["theme"] = _theme_reference(page["theme"], themes, title)
        if "template_settings" in page:
            settings = _record(page["template_settings"], ("entities", "suggested", "overrides"), f"{title} template")
            entities = settings.get("entities")
            if not isinstance(entities, dict) or len(entities) > 12 or any(
                    not isinstance(role, str) or not re.fullmatch(r"[a-z][a-z_0-9]*", role)
                    or not isinstance(target, str) or not ENTITY.fullmatch(target)
                    for role, target in entities.items()):
                raise ValueError(f"{title} has invalid template devices.")
            config["template_settings"] = {"entities": entities}
            for key in ("suggested", "overrides"):
                values = settings.get(key, [])
                if not isinstance(values, list) or any(
                    not isinstance(value, str) or value not in DEVICE_KEYS and not re.fullmatch(r"item-[1-9][0-9]{0,2}", value)
                    for value in values
                ):
                    raise ValueError(f"{title} has invalid template keys.")
                config["template_settings"][key] = list(dict.fromkeys(values))
        controls = _record(page.get("controls", {}), keys, f"{title} controls")
        readouts = _record(page.get("fields", {}), FIELD_IDS, f"{title} readouts")
        normalized[id_] = {
            "title": title, **config,
            "controls": {key: _control(controls[key], key, f"{title} · {key}", visual=visual, enhanced=enhanced)
                         for key in keys if key in controls},
            "fields": {slot: _binding(readouts[slot], fields, f"{title} readout {slot}", field=True, visual=visual)
                       for slot in FIELD_IDS if slot in readouts},
        }
        if "on_entry" in page:
            normalized[id_]["on_entry"] = validate_entry_action(page["on_entry"], f"{title} · On entry")
    result = {"format": FORMAT, "version": version, "entry": entry, "next_page_id": next_page, "pages": normalized}
    if themes:
        result["themes"] = themes
    if "default_theme" in draft:
        result["default_theme"] = _theme_reference(draft["default_theme"], themes, "Menu default")
    if "favorites_enabled" in draft:
        if type(draft["favorites_enabled"]) is not bool:
            raise ValueError("Choose whether to show Favorites on Home.")
        result["favorites_enabled"] = draft["favorites_enabled"]
    if "favorites" in draft:
        references = draft["favorites"]
        if not isinstance(references, list) or len(references) > MAX_FAVORITES or any(
                not isinstance(reference, str) or len(reference) > 24 for reference in references):
            raise ValueError(f"Favorites supports up to {MAX_FAVORITES} commands.")
        sources = _favorite_actions(result)
        result["favorites"] = [ref for ref in dict.fromkeys(references) if ref in sources]
    if "receivers" in draft:
        receivers = draft["receivers"]
        if not isinstance(receivers, dict) or len(receivers) > MAX_PAGES or any(
                not isinstance(area, str) or not re.fullmatch(r"[a-z0-9_]+", area) or not isinstance(target, str)
                or not ENTITY.fullmatch(target) or not target.startswith("media_player.")
                for area, target in receivers.items()):
            raise ValueError("Choose valid room receiver assignments.")
        result["receivers"] = receivers
    positions = _record(draft.get("flow_positions", {}), pages, "Flow positions")
    if positions:
        result["flow_positions"] = {}
        for id_, position in positions.items():
            spot = _record(position, ("x", "y"), f"Page {id_} position")
            if any(type(spot.get(axis)) is not int or not 0 <= spot[axis] <= MAX_FLOW_COORDINATE for axis in ("x", "y")):
                raise ValueError(f"Page {id_} coordinates must be integers from 0 to {MAX_FLOW_COORDINATE}.")
            result["flow_positions"][id_] = {axis: spot[axis] for axis in ("x", "y")}
    if len(_canonical(result)) > MAX_DRAFT:
        raise ValueError("The saveable draft exceeds 32 KiB.")
    return result


def draft_schema():
    return {
        "max_pages": MAX_PAGES, "max_draft": MAX_DRAFT, "max_layout": MAX_LAYOUT, "field_ids": FIELD_IDS,
        "max_flow_coordinate": MAX_FLOW_COORDINATE,
        "device_keys": DEVICE_KEYS, "soft_keys": SOFT_KEYS,
        "max_items": MAX_ITEMS, "max_favorites": MAX_FAVORITES, "dpad_keys": DPAD_KEYS,
        "icons": MENU_ICONS["icons"],
        "builtin_themes": BUILTIN_THEMES, "theme_roles": THEME_ROLES, "max_custom_themes": MAX_CUSTOM_THEMES,
        "actions": {kind: {"domain": ACTION_DOMAINS[kind], "label": label,
                           "feature": int(ACTION_FEATURES.get(kind, 0)),
                           **({"parameter": ACTION_PARAMETERS[kind]} if kind in ACTION_PARAMETERS else {})}
                    for kind, label in ACTION_LABELS.items()},
        "entry_actions": tuple(ENTRY_ACTIONS),
        "fields": {kind: {"domain": domain, "label": label} for kind, (domain, label) in FIELD_TYPES.items()},
    }


def _unit(attrs, fallback):
    unit = attrs.get("temperature_unit", fallback)
    return unit if unit in ("°C", "°F") else None


def _supported(state, feature):
    flags = state.attributes.get("supported_features")
    # Home Assistant entities can report native IntFlag values in the state machine.
    return isinstance(flags, int) and not isinstance(flags, bool) and flags >= 0 and bool(flags & feature)


def _available(state):
    return state is not None and state.state not in ("unknown", "unavailable")


def _display_text(value):
    if not isinstance(value, str):
        return None
    # Imported metadata is rendered as text and never interpreted as a URL.
    return " ".join("".join(char for char in value if not category(char).startswith("C")).split())[:48] or None


def field_value(kind, state, fallback_unit):
    """Project only values explicitly requested by the draft."""
    if not _available(state):
        return None
    status, attrs = state.state, state.attributes
    if kind in ("light_power", "fan_power"):
        return {"on": "On", "off": "Off"}.get(status)
    if kind == "tv_power":
        if status in ("on", "playing", "paused", "idle", "buffering"):
            return "On"
        return {"off": "Off", "standby": "Standby"}.get(status)
    if kind == "playback_state":
        return {"playing": "Playing", "paused": "Paused", "idle": "Idle", "buffering": "Buffering",
                "on": "On", "off": "Off", "standby": "Standby"}.get(status)
    if kind == "cover_state":
        return status.capitalize() if status in ("open", "closed", "opening", "closing") else None
    if kind == "tv_mute":
        value = attrs.get("is_volume_muted")
        return ("Muted" if value else "Unmuted") if type(value) is bool else None
    if kind in ("tv_input", "tv_app", "now_playing"):
        if status in ("off", "standby") or (kind == "now_playing" and status not in ("playing", "paused")):
            return None
        attribute = {"tv_input": "source", "tv_app": "app_name", "now_playing": "media_title"}[kind]
        return _display_text(attrs.get(attribute))
    if kind in ("fan_speed", "cover_position", "tv_volume"):
        attr, upper = {"fan_speed": ("percentage", 100), "cover_position": ("current_position", 100),
                       "tv_volume": ("volume_level", 1)}[kind]
        value = attrs.get(attr)
        return f"{value * (100 / upper):g}%" if _numeric(value) and 0 <= value <= upper else None
    attr = "current_temperature"
    if kind in ("heat_target", "cool_target"):
        mode = kind.split("_")[0]
        if status not in (mode, "heat_cool"):
            return None
        attr = "temperature" if status == mode else ("target_temp_low" if mode == "heat" else "target_temp_high")
    unit, value = _unit(attrs, fallback_unit), attrs.get(attr)
    return f"{value:g}{unit}" if unit and _numeric(value) else None


def plan_action(action, state, fallback_unit):
    """Simulate an action against current state, with no service execution."""
    kind, target = action["kind"], action["target"]
    result = {"label": ACTION_LABELS[kind], "target": target}
    if not _available(state):
        return {**result, "status": "unavailable", "message": "Entity unavailable."}
    if kind in ("fan", "light", "switch") and state.state not in ("on", "off"):
        return {**result, "status": "unavailable", "message": "Current power state is unavailable."}
    feature = ACTION_FEATURES.get(kind)
    if kind == "fan":
        feature = FanEntityFeature.TURN_OFF if state.state == "on" else FanEntityFeature.TURN_ON
    if feature is not None and not _supported(state, feature):
        return {**result, "status": "unsupported", "message": "Entity does not support this action."}
    if kind == "media_play_pause" and not all(_supported(state, flag) for flag in
                                               (MediaPlayerEntityFeature.PLAY, MediaPlayerEntityFeature.PAUSE)):
        return {**result, "status": "unsupported", "message": "Player must support Play and Pause."}
    if kind not in TEMPERATURE_ACTIONS:
        if kind in ("volume_up", "volume_down", "fan_speed_up", "fan_speed_down"):
            attribute, maximum = ("volume_level", 1) if kind.startswith("volume") else ("percentage", 100)
            level = state.attributes.get(attribute)
            limit = maximum if kind.endswith("_up") else 0
            if _numeric(level) and level == limit:
                return {**result, "status": "limit", "message": "Level is at its limit."}
        domain, service = ACTION_SERVICES[kind]
        data = {}
        if kind.startswith("remote_"):
            data = {"command": [kind.removeprefix("remote_")]}
        elif kind == "automation":
            data = {"skip_condition": False}
        elif kind == "mute_toggle":
            muted = state.attributes.get("is_volume_muted")
            if type(muted) is not bool:
                return {**result, "status": "unavailable", "message": "Current mute state is unavailable."}
            data = {"is_volume_muted": not muted}
        elif kind == "input_select":
            options = state.attributes.get("options")
            primary, alternate = action["primary"], action.get("alternate")
            if (not isinstance(options, (list, tuple)) or primary not in options
                    or alternate is not None and alternate not in options):
                return {**result, "status": "unsupported", "message": "A saved option is unavailable. Select a current option."}
            data = {"option": alternate if state.state == primary and alternate is not None else primary}
        elif kind in ACTION_PARAMETERS:
            name, choices = ACTION_PARAMETERS[kind]
            if choices:
                supported = state.attributes.get(choices)
                if not isinstance(supported, (list, tuple)) or action[name] not in supported:
                    return {**result, "status": "unsupported", "message": "The saved option is unavailable."}
            data = {name: action[name]}
        elif kind in ("light_up", "light_down"):
            modes = state.attributes.get("supported_color_modes") or ()
            if not any(mode not in (ColorMode.ONOFF, ColorMode.UNKNOWN) for mode in modes):
                return {**result, "status": "unsupported", "message": "Light does not support brightness."}
            data = {"brightness_step_pct": 10 if kind == "light_up" else -10}
        return {**result, "status": "preview", "service": f"{domain}.{service}", "data": data,
                "message": "Simulated press. No action was sent."}
    attrs = state.attributes
    mode, _ = TEMPERATURE_ACTIONS[kind]
    ranged = state.state == "heat_cool"
    feature = ClimateEntityFeature.TARGET_TEMPERATURE_RANGE if ranged else ClimateEntityFeature.TARGET_TEMPERATURE
    unit = _unit(attrs, fallback_unit)
    if not _supported(state, feature) or not unit or state.state not in (mode, "heat_cool"):
        return {**result, "status": "unsupported", "message": "Thermostat does not support this target in its current mode."}
    key = "temperature" if not ranged else ("target_temp_low" if mode == "heat" else "target_temp_high")
    current, minimum, maximum = attrs.get(key), attrs.get("min_temp"), attrs.get("max_temp")
    try:
        if not all(map(_numeric, (current, minimum, maximum))) or not minimum <= current <= maximum:
            raise ValueError("Thermostat target or limits are unavailable.")
        proposed = temperature_change(state.state, attrs, kind)
    except ValueError as error:
        return {**result, "status": "unavailable", "message": str(error)}
    if not proposed:
        return {**result, "status": "limit", "message": "Target is at its limit."}
    return {**result, "status": "preview", "service": "climate.set_temperature",
            "current": current, "proposed": proposed[key], "unit": unit,
            "data": proposed, "message": f"Would set {mode} from {current:g}{unit} to {proposed[key]:g}{unit}."}


def draft_page(draft, page_id):
    draft = expanded_favorites(draft)
    if type(page_id) is not int or str(page_id) not in draft["pages"]:
        raise ValueError("Choose an existing draft page.")
    return draft["pages"][str(page_id)]


def action_readback(kind, before, after, unit, waiting=False, *, expected_option=None):
    """Describe reported state; service completion alone is not a device confirmation."""
    field, attr, expected = None, None, None
    if kind == "input_select":
        selected = after.state if _available(after) else None
        return selected == expected_option, selected
    if kind in TEMPERATURE_ACTIONS:
        field = f"{TEMPERATURE_ACTIONS[kind][0]}_target"
        expected = not waiting
    elif kind in ("light", "switch", "fan", "fan_on", "fan_off", "media_on", "media_off", "media_play", "media_pause"):
        field = {"light": "light_power", "fan": "fan_power",
                 "fan_on": "fan_power", "fan_off": "fan_power"}.get(kind, "tv_power")
        expected_state = {"fan_on": "on", "media_on": "on", "fan_off": "off",
                          "media_off": "off", "media_play": "playing", "media_pause": "paused"}.get(kind)
        if expected_state is None:
            expected_state = "off" if before.state == "on" else "on"
        result_state = after.state if _available(after) else None
        expected = (field_value(field, after, unit) == "On" if kind == "media_on"
                    else result_state == expected_state)
        if kind in ("switch", "media_play", "media_pause"):
            return expected, result_state
    elif kind == "mute_toggle":
        field, attr = "tv_mute", "is_volume_muted"
    elif kind in ("volume_up", "volume_down", "fan_speed_up", "fan_speed_down"):
        field, attr = ("tv_volume", "volume_level") if kind.startswith("volume") else ("fan_speed", "percentage")
    if attr:
        old = before.attributes.get(attr)
        new = after.attributes.get(attr) if _available(after) else None
        if kind == "mute_toggle":
            expected = type(new) is bool and new != old
        else:
            expected = (_numeric(old) and _numeric(new)
                        and (new > old if kind.endswith("_up") else new < old))
    return expected, field_value(field, after, unit) if field else None


def draft_gesture(page, button=None, item_id=None):
    """Resolve the active binding for one physical button or selected item."""
    if item_id is not None:
        if button is not None or type(item_id) is not int or page.get("dpad") != "cursor":
            raise ValueError("Choose a screen item on a page with the screen cursor enabled.")
        for item in page["items"]:
            if item["id"] == item_id:
                return item
        raise ValueError("Choose an existing screen item.")
    if button in DPAD_KEYS and page.get("dpad", "device") != "device":
        return {}
    return page["controls"].get(button, {"back": True} if button == "back" and "mode" in page else {})


def preview_draft(draft, page_id, button, *, test_entry=False, item_id=None):
    """Resolve a draft gesture without accessing Home Assistant state."""
    page = draft_page(draft, page_id)
    control = draft_gesture(page, button, item_id)
    action = control.get("action")
    link = control.get("link")
    destination = draft["pages"].get(str(link)) if link != page_id else None
    on_entry = page.get("on_entry") if test_entry else (destination or {}).get("on_entry")

    def describe(binding):
        if binding is None:
            return None
        return {"label": ACTION_LABELS[binding["kind"]], "target": binding["target"],
                "status": "preview", "message": "Simulated press."}

    return {
        "page": page_id,
        "link": link,
        "navigation": "link" in control,
        "back": control.get("back", False),
        "action": describe(action),
        "entry_action": describe(on_entry),
    }


class DraftStore:
    """Keep the draft revision independent of the active menu and BLE."""

    def __init__(self, hass, entry_id, *, on_commit=None):
        self._hass = hass
        self._entry_id = entry_id
        self._lock = asyncio.Lock()
        self._closed = False
        self._on_commit = on_commit

    @cached_property
    def _store(self):
        return Store(self._hass, 1, f"{DOMAIN}.{self._entry_id}.draft", private=True, atomic_writes=True)

    async def _load(self):
        saved = await self._store.async_load()
        if saved is None:
            return {"draft": validate_draft(DEFAULT_DRAFT), "revision": 0}
        revision = saved.get("revision") if isinstance(saved, dict) else None
        if type(revision) is not int or revision < 1:
            raise ValueError("The saved draft revision is invalid.")
        draft = saved.get("draft")
        if isinstance(draft, dict) and "flow_positions" in saved:
            draft = {**draft, "flow_positions": saved["flow_positions"]}
        if isinstance(draft, dict) and "theme_settings" in saved:
            settings = _record(saved["theme_settings"], ("themes", "default_theme", "pages"), "Saved themes")
            pages = draft.get("pages")
            if draft.get("version") != 3 or not isinstance(pages, dict):
                raise ValueError("The saved theme settings require a v3 base draft.")
            assignments = _record(settings.get("pages", {}), pages, "Saved page themes")
            draft = {
                **draft, "version": 4,
                **{key: settings[key] for key in ("themes", "default_theme") if key in settings},
                "pages": {id_: {**page, "theme": assignments[id_]} if id_ in assignments else page
                          for id_, page in pages.items()},
            }
        return {"draft": validate_draft(draft), "revision": revision}

    async def load(self):
        async with self.locked_snapshot() as saved:
            return saved

    @asynccontextmanager
    async def locked_snapshot(self):
        """Keep the validated revision current while a pinned action is submitted."""
        async with self._lock:
            yield await self._load()

    async def save(self, candidate, revision):
        draft = validate_draft(candidate)
        if type(revision) is not int or revision < 0:
            raise ValueError("Draft revision is invalid.")
        async with self._lock:
            if self._closed or self._hass.state is CoreState.stopping:
                raise ValueError("Home Assistant is closing the editor. Reload to resume.")
            previous = await self._load()
            if previous["revision"] != revision:
                raise ValueError("The draft was saved in another tab. Reload the saved draft before editing.")
            updated = {"draft": draft, "revision": revision + 1}
            # Keep our lock until the atomic writer completes even if the client leaves.
            write = asyncio.create_task(self._write(updated))
            try:
                return await asyncio.shield(write)
            except asyncio.CancelledError:
                await write
                raise

    async def _write(self, updated):
        if self._closed or self._hass.state is CoreState.stopping:
            raise ValueError("Home Assistant is closing the editor. Reload to resume.")
        # Keep editor positions beside the portable draft so 0.1.11 can still
        # load the saved menu after a rollback.
        draft = dict(updated["draft"])
        stored = {**updated, "draft": draft}
        if positions := draft.pop("flow_positions", None):
            stored["flow_positions"] = positions
        if draft["version"] == 4:
            # The rollback editor can open the v3 flow while the v4 metadata stays beside it.
            themes = {key: draft.pop(key) for key in ("themes", "default_theme") if key in draft}
            assignments = {id_: page["theme"] for id_, page in draft["pages"].items() if "theme" in page}
            draft["pages"] = {id_: {key: value for key, value in page.items() if key != "theme"}
                              for id_, page in draft["pages"].items()}
            draft["version"] = 3
            stored["theme_settings"] = {**themes, "pages": assignments}
        await self._store.async_save(stored)
        # HA Store logs and swallows low-level write errors.
        if await self._load() != updated:
            raise ValueError("Home Assistant could not save this draft. The prior revision is still saved.")
        if self._on_commit is not None:
            self._on_commit()
        return updated

    async def close(self):
        self._closed = True
        async with self._lock:
            pass


def validate_and_identify(candidate):
    draft = validate_draft(candidate)
    flow, layout = compile_summary(draft)
    return {"draft": draft, "layout_sha256": flow["layout_sha256"]}


def compile_summary(draft):
    """Return the flow and authoritative package metadata even when blocked."""
    flow = describe_flow(draft)
    version = _layout_version(draft, map(str, flow["reachable"]))
    try:
        draft = expanded_favorites(draft)
        flow = describe_flow(draft)
        layout = compose_layout(draft, flow)
    except ValueError as error:
        return {**flow, "layout_version": version, "bytes": None,
                "layout_sha256": None, "blocked_reason": str(error)}, None
    return {**flow, "layout_version": version, "bytes": len(layout),
            "layout_sha256": sha256(layout).hexdigest(), "blocked_reason": None}, layout
