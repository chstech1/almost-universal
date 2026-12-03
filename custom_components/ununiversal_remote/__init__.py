"""Home Assistant setup and the Remote Menus sidebar API."""

from base64 import b64encode
from pathlib import Path
from secrets import token_urlsafe

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry, device_registry, entity_registry
from homeassistant.helpers.service import async_register_admin_service
import voluptuous as vol

from .ota_protocol import OtaError
from .menu import BUTTON_IDS, DOMAIN, EVENT_KINDS, resolve_press, screen_payload
from .menu_draft import (
    DEVICE_KEYS, _page_bindings, action_readback, compile_summary, draft_gesture, draft_page, draft_schema,
    plan_action, preview_draft, validate_and_identify, validate_draft,
)
from .page_templates import TEMPLATES, template_page
from .protocol import compile_menu
from .remote import ConfirmationPending, Remote
from .stock import STOCK_HANDHELD_MODE, STOCK_MODES

PANEL = "remote-menus"
MODULE_URL = "/ununiversal_remote/panel.js"
EDITOR_VERSION = "0.1.21"
ENTRY_ID = vol.Optional("entry_id")
DRAFT_TEST = (DOMAIN, "draft_test")


async def async_setup(hass, config):
    """Register the editor's static module and API once per HA process."""
    directory = Path(__file__).parent
    await hass.http.async_register_static_paths([
        StaticPathConfig(MODULE_URL, str(directory / "panel.js"), False),
        StaticPathConfig("/ununiversal_remote/handheld-draft.js", str(directory / "handheld-draft.js"), False),
        StaticPathConfig("/ununiversal_remote/menu-builder.js", str(directory / "menu-builder.js"), False),
    ])
    for command in (remotes, get_menu, save_menu, preview, export_menu, draft_get, draft_save, draft_validate, draft_preview,
                    draft_compile, draft_template, draft_bindings, draft_test_mode, draft_test_press, firmware):
        websocket_api.async_register_command(hass, command)

    async def handheld_actions(call):
        if not call.context.user_id or call.context.parent_id is not None:
            raise HomeAssistantError("Run this action directly as an administrator.")
        if (remote := _find_remote(hass, call.data.get("entry_id"))) is None:
            raise HomeAssistantError("The Almost Universal entry is unavailable.")
        mode = call.data["mode"]
        manifest = call.data.get("manifest")
        if (mode == "enable") != (manifest is not None):
            raise HomeAssistantError("Supply a deployment manifest only when enabling authored actions.")
        try:
            return await remote.handheld_actions(mode, call.context, manifest)
        except ValueError as error:
            raise HomeAssistantError(str(error)) from error

    async_register_admin_service(
        hass, DOMAIN, "handheld_actions", handheld_actions,
        schema=vol.Schema({
            vol.Required("mode"): vol.In(("enable", "status", "disable")),
            vol.Optional("manifest"): dict,
            ENTRY_ID: str,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass, entry):
    """Load the saved menu and add the sidebar item."""
    remote = Remote(hass, entry)
    await remote.start()
    loaded = hass.data.setdefault(DOMAIN, {})
    if not loaded:
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL,
            webcomponent_name="almost-universal-panel",
            sidebar_title="Remote Menus",
            sidebar_icon="mdi:remote-tv",
            module_url=f"{MODULE_URL}?v={EDITOR_VERSION}",
            require_admin=True,
        )
    entry.runtime_data = remote
    loaded[entry.entry_id] = remote
    return True


async def async_unload_entry(hass, entry):
    """Detach the entry and remove the sidebar only after the last remote."""
    if entry.runtime_data.firmware.deploying:
        return False
    await entry.runtime_data.stop()
    loaded = hass.data[DOMAIN]
    loaded.pop(entry.entry_id, None)
    if not loaded:
        hass.data.pop(DOMAIN, None)
        frontend.async_remove_panel(hass, PANEL)
    return True


def _find_remote(hass, entry_id):
    loaded = hass.data.get(DOMAIN)
    if not isinstance(loaded, dict):
        return loaded
    if entry_id is not None:
        return loaded.get(entry_id)
    return next(iter(loaded.values()), None) if len(loaded) <= 1 else None


@callback
def _remote(hass, connection, message):
    remote = _find_remote(hass, message.get("entry_id"))
    if remote is None:
        connection.send_error(message["id"], "not_loaded", "Select a configured Almost Universal remote.")
    return remote


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/remotes"})
@callback
def remotes(hass, connection, message):
    loaded = hass.data.get(DOMAIN, {})
    result = [{"id": entry_id, "label": remote.remote_id.replace("_", " ")}
              for entry_id, remote in loaded.items()] if isinstance(loaded, dict) else []
    connection.send_result(message["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get", ENTRY_ID: str})
@callback
def get_menu(hass, connection, message):
    """Return the current saved configuration to the editor."""
    if remote := _remote(hass, connection, message):
        connection.send_result(message["id"], remote.configuration())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/export", ENTRY_ID: str})
@callback
def export_menu(hass, connection, message):
    """Export the exact saved menu binary and revision used for BLE sync."""
    if (remote := _remote(hass, connection, message)) is None:
        return
    if remote.ble_mode in STOCK_MODES:
        connection.send_error(message["id"], "unsupported", "Stock ARM does not use URM1 exports.")
        return
    try:
        package = compile_menu(remote.menu)
    except ValueError as error:
        connection.send_error(message["id"], "invalid_menu", str(error))
        return
    connection.send_result(message["id"], {
        "revision": package.revision.hex(),
        "package": b64encode(package.data).decode("ascii"),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/save",
    ENTRY_ID: str,
    vol.Required("menu"): dict,
    vol.Required("revision"): int,
    vol.Optional("tv_entry_action"): vol.Any(None, dict),
})
@websocket_api.async_response
async def save_menu(hass, connection, message):
    """Apply a validated menu if the editor's revision is still current."""
    if (remote := _remote(hass, connection, message)) is None:
        return
    try:
        options = {"tv_entry_action": message["tv_entry_action"]} if "tv_entry_action" in message else {}
        await remote.save(message["menu"], message["revision"], **options)
    except ValueError as error:
        connection.send_error(message["id"], "invalid_menu", str(error))
        return
    connection.send_result(message["id"], remote.configuration())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/preview",
    ENTRY_ID: str,
    vol.Required("menu"): dict,
    vol.Required("screen_id"): str,
    vol.Optional("button_id"): vol.In(BUTTON_IDS),
    vol.Optional("event", default="press"): vol.In(EVENT_KINDS),
})
@callback
def preview(hass, connection, message):
    """Render a draft screen or simulate a press with effects returned as data."""
    if (remote := _remote(hass, connection, message)) is None:
        return
    try:
        menu = remote.validate_editor_menu(message["menu"])
        screen_id = message["screen_id"]
        if screen_id not in menu["screens"]:
            raise ValueError("Choose a screen to preview.")
        effect = None
        if button := message.get("button_id"):
            screen_id, effect = resolve_press(menu, screen_id, button, message["event"])
        screen = screen_payload(menu, screen_id)
    except ValueError as error:
        connection.send_error(message["id"], "invalid_menu", str(error))
        return
    connection.send_result(message["id"], {"screen": screen, "effect": effect})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/draft_get", ENTRY_ID: str})
@websocket_api.async_response
async def draft_get(hass, connection, message):
    if (remote := _remote(hass, connection, message)) is None:
        return
    try:
        saved = await remote.drafts.load()
    except (KeyError, ValueError) as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return
    devices = {}
    areas = area_registry.async_get(hass)
    try:
        registry = device_registry.async_get(hass)
    except RuntimeError:
        registry = None
    for record in getattr(entity_registry.async_get(hass), "entities", {}).values():
        device = registry.async_get(record.device_id) if registry and record.device_id else None
        area = record.area_id or (device.area_id if device else None)
        if record.device_id or area:
            result_area = areas.async_get_area(area) if area else None
            devices[record.entity_id] = {"device": record.device_id, "area": area,
                                         "room": result_area.name if result_area else None}
    result = {**saved, "schema": {**draft_schema(), "templates": TEMPLATES},
              "device_locations": devices, "sync": "unavailable"}
    if remote.ble_mode == STOCK_HANDHELD_MODE:
        result["handheld"] = remote.authored_status(saved["revision"])
    connection.send_result(message["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_save",
    ENTRY_ID: str,
    vol.Required("draft"): dict,
    vol.Required("revision"): int,
})
@websocket_api.async_response
async def draft_save(hass, connection, message):
    if (remote := _remote(hass, connection, message)) is None:
        return
    try:
        saved = await remote.drafts.save(message["draft"], message["revision"])
    except ValueError as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return
    connection.send_result(message["id"], saved)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_validate",
    ENTRY_ID: str,
    vol.Required("draft"): dict,
})
@callback
def draft_validate(hass, connection, message):
    if _remote(hass, connection, message) is None:
        return
    try:
        result = validate_and_identify(message["draft"])
    except ValueError as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return
    connection.send_result(message["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_preview",
    ENTRY_ID: str,
    vol.Required("draft"): dict,
    vol.Required("page_id"): int,
    vol.Exclusive("button_id", "gesture"): vol.In(DEVICE_KEYS),
    vol.Exclusive("item_id", "gesture"): int,
    vol.Exclusive("entry", "gesture"): True,
})
@callback
def draft_preview(hass, connection, message):
    if _remote(hass, connection, message) is None:
        return
    try:
        draft = validate_draft(message["draft"])
        result = preview_draft(draft, message["page_id"], message.get("button_id"),
                               test_entry=message.get("entry") is True, item_id=message.get("item_id"))
    except ValueError as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return
    connection.send_result(message["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_compile",
    ENTRY_ID: str,
    vol.Required("draft"): dict,
    vol.Optional("export"): bool,
})
@callback
def draft_compile(hass, connection, message):
    if _remote(hass, connection, message) is None:
        return
    try:
        draft = validate_draft(message["draft"])
        result, layout = compile_summary(draft)
    except ValueError as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return
    if message.get("export") and layout is not None:
        result["package"] = b64encode(layout).decode("ascii")
    connection.send_result(message["id"], {**result, "sync": "unavailable"})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_template",
    ENTRY_ID: str,
    vol.Required("template"): vol.In(TEMPLATES),
    vol.Required("entities"): dict,
    vol.Optional("interactive", default=False): bool,
    vol.Optional("physical", default=False): bool,
})
@callback
def draft_template(hass, connection, message):
    if _remote(hass, connection, message) is None:
        return
    try:
        entities = dict(message["entities"])
        if message.get("physical") and message["template"] == "tv" and "remote" not in entities:
            registry = entity_registry.async_get(hass)
            primary = entities.get("primary")
            original = registry.async_get(primary) if isinstance(primary, str) and hasattr(registry, "entities") else None
            if original and original.device_id:
                matches = [entry.entity_id for entry in entity_registry.async_entries_for_device(registry, original.device_id)
                           if entry.domain == "remote" and hass.states.get(entry.entity_id) is not None]
                if len(matches) == 1:
                    entities["remote"] = matches[0]
        page = template_page(message["template"], entities, hass.states.get,
                             interactive=message.get("interactive", False), physical=message.get("physical", False))
    except ValueError as error:
        connection.send_error(message["id"], "invalid_template", str(error))
        return
    connection.send_result(message["id"], page)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_bindings",
    ENTRY_ID: str,
    vol.Required("draft"): dict,
    vol.Optional("page_id"): int,
})
@callback
def draft_bindings(hass, connection, message):
    if _remote(hass, connection, message) is None:
        return
    try:
        draft = validate_draft(message["draft"])
        pages = draft["pages"]
        if "page_id" in message:
            page_id = message["page_id"]
            pages = {str(page_id): draft_page(draft, page_id)}
        items = []
        for page_id, page in pages.items():
            for gesture, binding, active in _page_bindings(page):
                action = binding.get("action")
                if active and action:
                    plan = plan_action(action, hass.states.get(action["target"]), hass.config.units.temperature_unit)
                    items.append({**gesture, "page_id": int(page_id), "title": page["title"],
                                  "button_label": binding.get("label") or plan["label"], **plan})
    except ValueError as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
    else:
        connection.send_result(message["id"], items)


class DraftTest:
    """One explicitly armed test session on an authenticated HA connection."""

    def __init__(self, remote):
        self.remote = remote
        self.token = token_urlsafe(20)
        self.last_press = 0
        self.busy = False

    def __call__(self):
        self.token = None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_test_mode",
    ENTRY_ID: str,
    vol.Required("armed"): bool,
})
@callback
def draft_test_mode(hass, connection, message):
    if (remote := _remote(hass, connection, message)) is None:
        return
    if old := connection.subscriptions.pop(DRAFT_TEST, None):
        old()
    arm = DraftTest(remote) if message["armed"] else None
    if arm:
        connection.subscriptions[DRAFT_TEST] = arm
    connection.send_result(message["id"], {"token": arm.token if arm else None})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_test_press",
    ENTRY_ID: str,
    vol.Required("draft"): dict,
    vol.Required("page_id"): int,
    vol.Required("token"): str,
    vol.Required("press_id"): int,
    vol.Exclusive("button_id", "gesture"): vol.In(DEVICE_KEYS),
    vol.Exclusive("item_id", "gesture"): int,
    vol.Exclusive("entry", "gesture"): True,
})
@websocket_api.async_response
async def draft_test_press(hass, connection, message):
    if (remote := _remote(hass, connection, message)) is None:
        return
    arm = connection.subscriptions.get(DRAFT_TEST)
    token, press_id = message["token"], message["press_id"]
    if not arm or arm.remote is not remote or arm.token is None or token != arm.token:
        connection.send_result(message["id"], {"status": "disarmed", "message": "Arm Live Test again to run a command."})
        return
    if arm.busy or type(press_id) is not int or press_id <= arm.last_press:
        connection.send_result(message["id"], {"status": "busy", "message": "That test press was already handled or a test is running."})
        return
    arm.last_press = press_id
    try:
        page = draft_page(validate_draft(message["draft"]), message["page_id"])
        button, item, entry = message.get("button_id"), message.get("item_id"), message.get("entry") is True
        if sum((button is not None, item is not None, entry)) != 1:
            raise ValueError("Choose one physical key, screen item, or explicit On entry test.")
        action = page.get("on_entry") if entry else draft_gesture(page, button, item).get("action")
        if action is None:
            raise ValueError("Choose a control with a Home Assistant action.")
    except ValueError as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return

    arm.busy = True
    try:
        async with remote.effect_lock:
            if arm.token != token or _find_remote(hass, message.get("entry_id")) is not remote:
                result = {"status": "disarmed", "message": "Live Test ended before the command ran."}
            else:
                result = await _test_action(hass, remote, action, connection.context(message))
    finally:
        arm.busy = False
    connection.send_result(message["id"], result)


async def _test_action(hass, remote, action, context):
    target, kind = action["target"], action["kind"]
    unit = hass.config.units.temperature_unit
    before = hass.states.get(target)
    plan = plan_action(action, before, unit)
    if plan["status"] != "preview":
        return plan
    waiting = False
    try:
        await remote._run_effect(action, plan=plan, context=context)
    except ConfirmationPending:
        waiting = True
    except (HomeAssistantError, ValueError, TimeoutError) as error:
        return {**plan, "status": "failed", "message": str(error) or "Home Assistant did not complete the command."}
    confirmed, readback = action_readback(kind, before, hass.states.get(target), unit, waiting,
                                         expected_option=plan.get("data", {}).get("option"))
    if confirmed is False:
        message = "Command sent. Waiting for the entity to report a change."
    elif confirmed:
        message = "Confirmed by the entity."
    elif kind == "automation":
        message = "Home Assistant evaluated the automation with its conditions enabled."
    else:
        message = "Home Assistant completed the command."
    return {**plan, "status": "pending" if confirmed is False else "success", "message": message,
            "readback": readback}

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/firmware",
    ENTRY_ID: str,
    vol.Required("operation"): vol.In(("status", "update", "build", "deploy", "enable", "check_proxy", "rollback", "preflight", "set_proxy")),
    vol.Optional("revision"): vol.All(int, vol.Range(min=1)),
    vol.Optional("recovery_address"): vol.All(str, vol.Length(max=20)),
    vol.Optional("proxy_source"): vol.Any(None, vol.All(str, vol.Length(min=1, max=64))),
    vol.Optional("confirmed"): bool,
})
@websocket_api.async_response
async def firmware(hass, connection, message):
    """Control the send-only compiler and supervised firmware deployment."""
    if (remote := _remote(hass, connection, message)) is None:
        return
    try:
        result = await remote.firmware.handle(message["operation"], message, connection.context(message))
    except (ValueError, OSError, OtaError) as error:
        connection.send_error(message["id"], "firmware_error", str(error))
    else:
        connection.send_result(message["id"], result)
