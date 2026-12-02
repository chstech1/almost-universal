"""Home Assistant setup and the Remote Menus sidebar API."""

from base64 import b64encode
from pathlib import Path
from secrets import token_urlsafe

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service
import voluptuous as vol

from .menu import BUTTON_IDS, DOMAIN, EVENT_KINDS, resolve_press
from .menu_draft import (
    DEVICE_KEYS, action_readback, compile_summary, draft_gesture, draft_page, draft_schema, preview_readouts,
    plan_action, preview_draft, preview_item_actions, validate_and_identify, validate_draft,
)
from .page_templates import TEMPLATES, template_page
from .protocol import compile_menu
from .remote import ConfirmationPending, Remote
from .stock import STOCK_HANDHELD_MODE, STOCK_MODES

PANEL = "remote-menus"
MODULE_URL = "/ununiversal_remote/panel.js"
EDITOR_VERSION = "0.2.17"
DRAFT_TEST = (DOMAIN, "draft_test")


async def async_setup(hass, config):
    """Register the editor's static module and API once per HA process."""
    directory = Path(__file__).parent
    await hass.http.async_register_static_paths([
        StaticPathConfig(MODULE_URL, str(directory / "panel.js"), False),
        StaticPathConfig("/ununiversal_remote/handheld-draft.js", str(directory / "handheld-draft.js"), False),
        StaticPathConfig("/ununiversal_remote/menu-builder.js", str(directory / "menu-builder.js"), False),
    ])
    for command in (get_menu, save_menu, preview, export_menu, draft_get, draft_save, draft_validate, draft_preview,
                    draft_compile, draft_template, draft_test_mode, draft_test_press):
        websocket_api.async_register_command(hass, command)

    async def office_lights_bench(call):
        if not call.context.user_id or call.context.parent_id is not None:
            raise HomeAssistantError("Run this bench action directly as an administrator.")
        if (remote := hass.data.get(DOMAIN)) is None:
            raise HomeAssistantError("The Almost Universal entry is unavailable.")
        mode = call.data["mode"]
        manifest = call.data.get("manifest")
        if mode not in ("observe", "enable") and manifest is not None:
            raise HomeAssistantError("Supply a deployment manifest only in observe or enable mode.")
        try:
            return await remote.office_lights_bench(mode, call.context, manifest)
        except ValueError as error:
            raise HomeAssistantError(str(error)) from error

    async_register_admin_service(
        hass, DOMAIN, "office_lights_bench", office_lights_bench,
        schema=vol.Schema({
            vol.Required("mode"): vol.In(("observe", "status", "arm", "stop", "enable", "disable")),
            vol.Optional("manifest"): dict,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass, entry):
    """Load the saved menu and add the sidebar item."""
    remote = Remote(hass, entry)
    await remote.start()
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
    hass.data[DOMAIN] = remote
    return True


async def async_unload_entry(hass, entry):
    """Remove the editor and detach the runtime from its transports."""
    hass.data.pop(DOMAIN, None)
    await entry.runtime_data.stop()
    frontend.async_remove_panel(hass, PANEL)
    return True


@callback
def _remote(hass, connection, message):
    remote = hass.data.get(DOMAIN)
    if remote is None:
        connection.send_error(message["id"], "not_loaded", "Set up Almost Universal first.")
    return remote


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get"})
@callback
def get_menu(hass, connection, message):
    """Return the current saved configuration to the editor."""
    if remote := _remote(hass, connection, message):
        connection.send_result(message["id"], remote.configuration())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/export"})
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
        screen = remote.render(menu, screen_id)
    except ValueError as error:
        connection.send_error(message["id"], "invalid_menu", str(error))
        return
    connection.send_result(message["id"], {"screen": screen, "effect": effect})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/draft_get"})
@websocket_api.async_response
async def draft_get(hass, connection, message):
    if (remote := _remote(hass, connection, message)) is None:
        return
    try:
        saved = await remote.drafts.load()
    except (KeyError, ValueError) as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return
    result = {**saved, "schema": {**draft_schema(), "templates": TEMPLATES}, "sync": "unavailable"}
    if remote.ble_mode == STOCK_HANDHELD_MODE:
        result["handheld"] = remote.authored_status(saved["revision"])
    connection.send_result(message["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_save",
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
    vol.Exclusive("draft", "preview_source"): dict,
    vol.Exclusive("readouts", "preview_source"): dict,
    vol.Optional("item_actions"): dict,
    vol.Optional("page_id"): int,
    vol.Exclusive("button_id", "gesture"): vol.In(DEVICE_KEYS),
    vol.Exclusive("item_id", "gesture"): int,
    vol.Exclusive("entry", "gesture"): True,
})
@callback
def draft_preview(hass, connection, message):
    if _remote(hass, connection, message) is None:
        return
    try:
        if "readouts" in message:
            if message.keys() & {"page_id", "button_id", "item_id", "entry"}:
                raise ValueError("A readout request cannot include a gesture.")
            values = preview_readouts(message["readouts"], hass.states.get, hass.config.units.temperature_unit)
            result = {"fields": values}
            if "item_actions" in message:
                result["items"] = preview_item_actions(message["item_actions"], hass.states.get,
                                                       hass.config.units.temperature_unit)
            connection.send_result(message["id"], result)
            return
        if "draft" not in message or "page_id" not in message or "item_actions" in message:
            raise ValueError("Choose a draft page to preview.")
        draft = validate_draft(message["draft"])
        result = preview_draft(draft, message["page_id"], message.get("button_id"),
                               hass.states.get, hass.config.units.temperature_unit,
                               test_entry=message.get("entry") is True, item_id=message.get("item_id"))
    except ValueError as error:
        connection.send_error(message["id"], "invalid_draft", str(error))
        return
    connection.send_result(message["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/draft_compile",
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
    vol.Required("template"): vol.In(TEMPLATES),
    vol.Required("entities"): dict,
    vol.Optional("interactive", default=False): bool,
})
@callback
def draft_template(hass, connection, message):
    if _remote(hass, connection, message) is None:
        return
    try:
        page = template_page(message["template"], message["entities"], hass.states.get,
                             interactive=message.get("interactive", False))
    except ValueError as error:
        connection.send_error(message["id"], "invalid_template", str(error))
        return
    connection.send_result(message["id"], page)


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
            if arm.token != token or hass.data.get(DOMAIN) is not remote:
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
