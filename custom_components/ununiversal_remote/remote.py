"""Persist menus, route remote input, and execute configured HA actions."""

import asyncio
from hmac import compare_digest
import json
import logging
from math import isclose
from secrets import token_urlsafe

from homeassistant.components import mqtt
from homeassistant.components.mqtt.util import async_wait_for_mqtt_client
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component

from .authored_actions import (
    AUTHORED_BUTTON_EVENT, AUTHORED_TILE_EVENT, AuthoredActionsPin, AuthoredDispatch, AuthoredPress,
)
from .firmware_jobs import FirmwareJobs
from .menu import (
    BUTTON_IDS,
    CONTROLS,
    DOMAIN,
    ENTITY_ACTIONS,
    SAMPLE_MENU,
    TEMPERATURE_ACTIONS,
    resolve_press,
    screen_payload,
    temperature_change,
    temperature_status,
    validate_menu,
)
from .menu_draft import DraftStore, plan_action, validate_entry_action
from .page_entry import PageEntrySession
from .protocol import compile_menu
from .stock import (
    AUTHORED_TILE_KIND, STOCK_HANDHELD_MODE, STOCK_MODES, STOCK_SAMPLES, URM1_MODE,
    StockRemote, decode_authored_action, decode_stock_event, decode_stock_page_entry,
    stock_action_kinds, stock_bindable, stock_button_name, stock_menu,
)

LOGGER = logging.getLogger(__name__)
INPUT_EVENT = f"{DOMAIN}_input"
PAGE_ENTRY_EVENT = f"{DOMAIN}_page_entry"
_UNCHANGED = object()


class ConfirmationPending(TimeoutError):
    """Home Assistant accepted the command but the device has yet to report it."""


class Remote:
    """The saved menu and live state of one paired logical remote."""

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.remote_id = entry.data["remote_id"]
        self.prefix = f"{DOMAIN}/{self.remote_id}"
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._authored_dispatch = None
        self.drafts = DraftStore(hass, entry.entry_id, on_commit=self._draft_saved)
        self.firmware = FirmwareJobs(self)
        self._page_entries = None
        self.tv_entry_action = None
        self.lock = asyncio.Lock()
        self.effect_lock = asyncio.Lock()
        self.effects = asyncio.Queue(maxsize=128)
        self.revision = 0
        self.unsubscribers = []
        self.untrack_climate = None
        self.mqtt_connected = False
        self.last_screen = None
        self.ble = None
        self.ble_address = entry.options.get("ble_address", entry.data.get("ble_address", ""))
        self.ble_mode = entry.options.get("ble_mode", entry.data.get("ble_mode", URM1_MODE))
        self.mqtt_enabled = self.ble_mode != STOCK_HANDHELD_MODE and entry.options.get("mqtt_enabled", True)

    async def start(self):
        """Restore screens and subscribe when HA has MQTT configured."""
        saved = await self.store.async_load()
        menu = SAMPLE_MENU
        if target := self.entry.data.get("switch_entity"):
            menu = {"home": "home", "screens": {"home": {"title": "Home", "buttons": {
                "soft_1": {"label": "Toggle", "effect": {"kind": "switch", "target": target}},
            }}}}
        self.menu = validate_menu(saved["menu"] if saved else menu)
        stock_menus = saved.get("stock_menus", {}) if saved else {}
        self.stock_menus = {
            mode: stock_menu(stock_menus.get(mode, sample), mode, restore=True)
            for mode, sample in STOCK_SAMPLES.items()
        }
        if saved:
            self.revision = saved["revision"]
            if (action := saved.get("tv_entry_action")) is not None:
                self.tv_entry_action = validate_entry_action(action, "Watch TV · On entry")
        self._show(self.menu["home"])
        self._watch_climate()
        if self.mqtt_enabled and await async_wait_for_mqtt_client(self.hass):
            self.mqtt_connected = mqtt.is_connected(self.hass)
            self.unsubscribers.append(
                mqtt.async_subscribe_connection_status(self.hass, self._connection_changed)
            )
            self.unsubscribers.append(
                await mqtt.async_subscribe(self.hass, f"{self.prefix}/+", self._message)
            )
        self.worker = self.entry.async_create_background_task(
            self.hass, self._run_effects(), f"{DOMAIN} button actions"
        )
        if self.ble_mode == STOCK_HANDHELD_MODE and self.ble_address:
            await self._start_bluetooth(self.ble_address)

    async def _start_bluetooth(self, address):
        manufacturer = self.entry.options.get("stock_manufacturer_id", "")
        try:
            identity = bytes.fromhex(manufacturer)
        except (TypeError, ValueError):
            identity = b""
        if len(identity) != 6:
            LOGGER.warning("Configure the stock Bluetooth manufacturer ID before connecting the handheld")
            return
        if not await async_setup_component(self.hass, "bluetooth", {}):
            LOGGER.error("Home Assistant Bluetooth could not start for remote %s", address)
            return
        from homeassistant.components import bluetooth

        self.ble = StockRemote(self.hass, self.entry, address, self._ble_event, identity)
        try:
            self.ble.set_package(compile_menu(self.editor_menu))
        except ValueError as error:
            LOGGER.warning("Edit and save the menu before using Bluetooth: %s", error)
        self.ble.start(bluetooth)

    async def stop(self):
        """Unsubscribe and stop accepting actions before unloading."""
        self.firmware.closed = True
        self._authored_dispatch = None
        if self._page_entries is not None:
            self._page_entries.close()
        self.mqtt_connected = False
        for unsubscribe in self.unsubscribers:
            unsubscribe()
        if self.untrack_climate:
            self.untrack_climate()
        if self.ble:
            await self.ble.stop()
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        await self.drafts.close()

    @callback
    def _connection_changed(self, connected):
        self.mqtt_connected = connected
        if connected:
            self.entry.async_create_task(self.hass, self._refresh_screen(force=True))

    def configuration(self):
        """Return the menu, concurrency revision, and transport status."""
        stock_keys = {
            name: stock_bindable(self.ble_mode, name) for name in self.editor_menu["screens"]
        } if self.ble_mode in STOCK_MODES else None
        config = {
            "menu": self.editor_menu,
            "revision": self.revision,
            "remote_id": self.remote_id,
            "mqtt_enabled": self.mqtt_enabled,
            "mqtt_connected": self.mqtt_connected,
            "ble_address": self.ble_address,
            "ble_mode": self.ble_mode,
            "ble_active": self.ble is not None and self.ble.is_active(self.ble.active),
            "ble_supported": self.ble_mode == STOCK_HANDHELD_MODE,
            "stock_keys": stock_keys,
            "stock_actions": {
                screen: {key: stock_action_kinds(self.ble_mode, screen, key) for key in keys}
                for screen, keys in stock_keys.items()
            } if self.ble_mode == STOCK_HANDHELD_MODE else None,
        }
        if self.ble_mode == STOCK_HANDHELD_MODE:
            config["tv_entry_action"] = self.tv_entry_action
        return config

    @property
    def editor_menu(self):
        return self.stock_menus[self.ble_mode] if self.ble_mode in STOCK_MODES else self.menu

    def _draft_saved(self):
        if self._page_entries is not None:
            self._page_entries.close()
        if not (self._authored_dispatch and self._authored_dispatch.installed):
            self._clear_authored_dispatch()

    def _clear_authored_dispatch(self):
        self._authored_dispatch = None

    def _prepare_handoff(self):
        if self._page_entries is not None:
            self._page_entries.close()
        self._clear_authored_dispatch()

    async def make_page_entry_session(self, activation, revision, generation, layout_sha256):
        """Bind a transport-supplied acknowledgement to the exact current saved draft."""
        ble = self.ble
        if self.ble_mode != STOCK_HANDHELD_MODE or ble is None or not ble.is_active(activation):
            return None
        async with self.drafts.locked_snapshot() as saved:
            if self.ble is not ble or not ble.is_active(activation):
                return None
            if type(revision) is not int or revision < 1 or revision != saved["revision"]:
                raise ValueError("Page entry requires the current saved draft revision.")
            session = PageEntrySession(
                activation, saved, generation, layout_sha256,
                lambda candidate: self.ble is ble and ble.is_active(candidate),
                self._run_effect, locked_snapshot=self.drafts.locked_snapshot,
            )
            if self._page_entries is not None:
                if self._page_entries.activation is activation and generation <= self._page_entries.generation:
                    raise ValueError("Page entry requires a newer acknowledged generation.")
                self._page_entries.close()
            self._page_entries = session
            return session

    def authored_status(self, saved_revision):
        """Describe established runtime facts without initiating BLE work."""
        activation = self.ble.active if self.ble is not None else None
        connected = activation is not None and self.ble.is_active(activation)
        page_entry = self._page_entries
        acknowledged = (connected and page_entry is not None and page_entry.activation is activation
                        and page_entry.active and page_entry.revision == saved_revision)
        dispatch = self._authored_dispatch
        enabled = dispatch is not None and (dispatch.installed or dispatch.pin.revision == saved_revision)
        pinned = enabled and connected and dispatch.activation is activation
        return {
            "paired_address": self.ble_address or None,
            "connected": connected,
            "acknowledged_revision": page_entry.revision if acknowledged else None,
            "pinned_revision": dispatch.pin.revision if pinned else None,
            "dispatch_enabled": enabled,
            "dispatch_ready": pinned and enabled,
        }

    def validate_editor_menu(self, draft):
        if self.ble_mode in STOCK_MODES:
            return stock_menu(draft, self.ble_mode)
        return validate_menu(draft)

    async def save(self, draft, revision, *, tv_entry_action=_UNCHANGED):
        """Write a complete new menu before making it active."""
        stock = self.ble_mode in STOCK_MODES
        menu = self.validate_editor_menu(draft)
        if tv_entry_action is not _UNCHANGED:
            if self.ble_mode != STOCK_HANDHELD_MODE:
                raise ValueError("Watch TV entry actions require the fixed handheld profile.")
            if tv_entry_action is not None:
                tv_entry_action = validate_entry_action(tv_entry_action, "Watch TV · On entry")
        package = compile_menu(menu) if self.ble else None
        async with self.lock:
            if revision != self.revision:
                raise ValueError("The menu was saved in another tab. Reopen the editor to load it.")
            action = self.tv_entry_action if tv_entry_action is _UNCHANGED else tv_entry_action
            if self.ble:
                previous = self.ble.package
                self.ble.set_package(None)
            stock_menus = {**self.stock_menus, self.ble_mode: menu} if stock else self.stock_menus
            try:
                saved = {
                    "menu": self.menu if stock else menu,
                    "stock_menus": stock_menus,
                    "revision": revision + 1,
                }
                if action is not None:
                    saved["tv_entry_action"] = action
                await self.store.async_save(saved)
            except BaseException:
                if self.ble:
                    self.ble.set_package(previous)
                raise
            if stock:
                self.stock_menus = stock_menus
            else:
                self.menu = menu
            self.tv_entry_action = action
            self.revision += 1
            if not stock:
                self._show(self.screen_id if self.screen_id in menu["screens"] else menu["home"])
                self._watch_climate()
            if self.ble:
                self.ble.set_package(package)
            if not stock:
                await self._publish_screen()

    def _show(self, screen_id):
        self.screen_id = screen_id
        self.screen_token = token_urlsafe(8)

    def _watch_climate(self):
        if self.untrack_climate:
            self.untrack_climate()
        entities = {screen["climate"] for screen in self.menu["screens"].values()} - {""}
        self.untrack_climate = (
            async_track_state_change_event(self.hass, entities, self._climate_changed)
            if entities else None
        )

    @callback
    def _climate_changed(self, event):
        if self.menu["screens"][self.screen_id]["climate"] == event.data["entity_id"]:
            self.entry.async_create_task(self.hass, self._refresh_screen())

    async def _refresh_screen(self, *, force=False):
        async with self.lock:
            await self._publish_screen(force=force)

    def render(self, menu, screen_id):
        """Build screen data using confirmed thermostat state."""
        climate = menu["screens"][screen_id]["climate"]
        return screen_payload(menu, screen_id, self._temperature_status(climate) if climate else "")

    def _temperature_status(self, climate):
        state = self.hass.states.get(climate)
        return temperature_status(
            state.state if state else None,
            state.attributes if state else {},
            self.hass.config.units.temperature_unit,
        )

    async def _publish(self, topic, payload):
        if not self.mqtt_connected:
            return False
        try:
            await mqtt.async_publish(
                self.hass, f"{self.prefix}/{topic}",
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                qos=0, retain=False,
            )
        except HomeAssistantError as error:
            LOGGER.warning("Could not publish the remote's %s message: %s", topic, error)
            return False
        return True

    async def _publish_screen(self, *, force=False):
        payload = self.render(self.menu, self.screen_id)
        payload["screen_token"] = self.screen_token
        if (force or payload != self.last_screen) and await self._publish("screen", payload):
            self.last_screen = payload

    async def _message(self, message):
        if message.retain or message.topic not in (f"{self.prefix}/ready", f"{self.prefix}/press"):
            return
        async with self.lock:
            if message.topic.endswith("/ready"):
                await self._publish_screen(force=True)
                return
            if not message.payload or len(message.payload) > 512:
                return
            try:
                press = json.loads(message.payload)
            except (ValueError, UnicodeError, RecursionError):
                return
            if not isinstance(press, dict) or (button := press.get("button_id")) not in BUTTON_IDS:
                return
            if press.get("screen_id") != self.screen_id or press.get("screen_token") != self.screen_token:
                await self._publish_screen(force=True)
                return
            screen_id, effect = resolve_press(self.menu, self.screen_id, button)
            if effect and self.effects.full():
                LOGGER.warning("Remote action queue full. Ignoring press %s on %s", button, self.screen_id)
                return
            if screen_id != self.screen_id:
                self._show(screen_id)
                await self._publish_screen()
            if effect:
                self.effects.put_nowait((effect, None))

    async def handheld_actions(self, mode, context, manifest=None, *, firmware_update=False, installed=None):
        """Enable one pinned set of authored actions until reload, save, or disable."""
        async with self.lock:
            if mode == "enable":
                if self.firmware.deploying and not firmware_update:
                    raise ValueError("Wait for the Bluetooth deployment to finish.")
                pin = AuthoredActionsPin.parse(manifest)
                if (self.ble_mode != STOCK_HANDHELD_MODE or not isinstance(self.ble, StockRemote)
                        or self.ble.address.casefold() != pin.address
                        or self.ble.manufacturer_id.hex() != pin.manufacturer_id):
                    raise ValueError("The deployment manifest must match the configured stock handheld.")
                async with self.drafts.locked_snapshot() as saved:
                    actions = pin.actions(installed if installed is not None else saved)
                    activation = self.ble.active
                    if not self.ble.is_active(activation):
                        raise ValueError("Connect the configured handheld before enabling authored actions.")
                    self._authored_dispatch = AuthoredDispatch(pin, context, actions, activation, installed=installed is not None)
            elif mode == "disable":
                self._authored_dispatch = None
            saved = await self.drafts.load()
            return self.authored_status(saved["revision"])

    def _accept_authored_press(self, report, activation, received_at):
        kind, page, slot, timestamp, tag = report
        dispatch = self._authored_dispatch
        if dispatch is None or received_at <= dispatch.since or not compare_digest(tag, dispatch.pin.tag):
            return
        key = kind, page, slot
        if key not in dispatch.actions or self.effects.full():
            return
        if dispatch.activation is not activation:
            dispatch.activation = activation
            dispatch.pending.clear()
        if key not in dispatch.pending:
            dispatch.pending.add(key)
            self.effects.put_nowait((AuthoredPress(dispatch, key, timestamp), activation))

    async def _run_authored_press(self, press, activation):
        dispatch = press.dispatch
        async with self.drafts.locked_snapshot() as saved:
            if (self._authored_dispatch is not dispatch or dispatch.activation is not activation
                    or not self.ble.is_active(activation)
                    or (not dispatch.installed and saved["revision"] != dispatch.pin.revision)):
                return
            action = dispatch.actions[press.key]
            state = self.hass.states.get(action["target"])
            plan = plan_action(action, state, self.hass.config.units.temperature_unit)
            outcome = plan["status"]
            if outcome == "preview":
                context = Context(user_id=dispatch.context.user_id, parent_id=dispatch.context.id)
                try:
                    await self._run_effect(action, plan=plan, context=context)
                except ConfirmationPending:
                    outcome = "confirmation_pending"
                except (HomeAssistantError, OSError, ValueError, TimeoutError):
                    outcome = "failed"
                else:
                    outcome = "dispatched"
            event = AUTHORED_TILE_EVENT if press.key[0] == AUTHORED_TILE_KIND else AUTHORED_BUTTON_EVENT
            self.hass.bus.async_fire(event, {**press.details, "status": outcome})

    async def _ble_event(self, activation, payload, *, received_at=None):
        async with self.lock:
            if not self.ble.is_active(activation):
                return
            if received_at is not None:
                if report := decode_authored_action(payload, self.ble_mode):
                    self._accept_authored_press(report, activation, received_at)
                return
            timestamp = decode_stock_page_entry(payload, self.ble_mode)
            if timestamp is not None:
                self.hass.bus.async_fire(PAGE_ENTRY_EVENT, {
                    "remote_id": self.remote_id,
                    "transport": self.ble_mode,
                    "screen_id": "tv",
                    "kind": "page_entry",
                    "timestamp": timestamp,
                })
                if self.tv_entry_action is not None:
                    if self.effects.full():
                        LOGGER.warning("Remote action queue full. Ignoring Watch TV entry")
                    else:
                        self.effects.put_nowait((self.tv_entry_action, activation))
                return
            event = decode_stock_event(payload, self.ble_mode)
            if event is None:
                return
            screen_id, button, kind, steps = event
            self.hass.bus.async_fire(INPUT_EVENT, {
                "remote_id": self.remote_id,
                "transport": self.ble_mode,
                "screen_id": screen_id,
                "button_id": stock_button_name(self.ble_mode, screen_id, button),
                "control_id": CONTROLS.index(button) + 1,
                "kind": kind,
                "wheel_steps": steps,
            })
            _, effect = resolve_press(self.editor_menu, screen_id, button, kind)
            if effect is None:
                return
            if effect["kind"] == "ir":
                LOGGER.warning("Use a Home Assistant script for IR actions from the Bluetooth handheld")
            elif self.effects.full():
                LOGGER.warning("Remote action queue full. Ignoring press %s on %s", button, screen_id)
            else:
                self.effects.put_nowait((effect, activation))

    async def _run_effects(self):
        while True:
            effect, activation = await self.effects.get()
            try:
                async with self.effect_lock:
                    if activation is None or self.ble.is_active(activation):
                        if isinstance(effect, AuthoredPress):
                            await self._run_authored_press(effect, activation)
                        else:
                            await self._run_effect(effect)
            except (HomeAssistantError, OSError, ValueError, TimeoutError) as error:
                LOGGER.warning("Remote action failed: %s", str(error) or "timed out")
            finally:
                if isinstance(effect, AuthoredPress) and effect.dispatch.activation is activation:
                    effect.dispatch.pending.discard(effect.key)
                self.effects.task_done()

    async def _run_effect(self, effect, *, plan=None, context=None):
        kind, target = effect["kind"], effect["target"]
        if kind == "ir":
            if not await self._publish("ir", {"command_id": target}):
                raise ValueError("MQTT is disconnected.")
            return
        if not target:
            raise ValueError("Select a thermostat in the screen editor.")
        state = self.hass.states.get(target)
        if state is None or state.state in ("unavailable", "unknown"):
            raise ValueError(f"{target} is unavailable.")
        options = {"blocking": True}
        if context is not None:
            options["context"] = context
        if kind == "automation":
            await self.hass.services.async_call("automation", "trigger", {"skip_condition": False},
                                                target={"entity_id": target}, **options)
            return
        if kind in ENTITY_ACTIONS:
            domain, service = ENTITY_ACTIONS[kind]
            if kind == "script":
                await self.hass.services.async_call(domain, target.split(".", 1)[1], **options)
            else:
                await self.hass.services.async_call(
                    domain, service, target={"entity_id": target}, **options
                )
            return
        if plan is not None:
            if kind in TEMPERATURE_ACTIONS:
                await self._set_temperature(target, plan["data"], **options)
            else:
                domain, service = plan["service"].split(".", 1)
                await self.hass.services.async_call(domain, service, plan["data"],
                                                    target={"entity_id": target}, **options)
            return
        if data := temperature_change(state.state, state.attributes, kind):
            await self._set_temperature(target, data, **options)

    async def _set_temperature(self, entity, data, **options):
        """Wait for confirmation before the next queued adjustment reads state."""
        confirmed = self.hass.loop.create_future()

        def matches(state):
            return state is not None and all(
                isinstance(current := state.attributes.get(key), (float, int))
                and isclose(current, requested, abs_tol=0.01)
                for key, requested in data.items()
            )

        @callback
        def updated(event):
            if not confirmed.done() and matches(event.data["new_state"]):
                confirmed.set_result(None)

        unsubscribe = async_track_state_change_event(self.hass, [entity], updated)
        try:
            async with asyncio.timeout(5) as timeout:
                await self.hass.services.async_call("climate", "set_temperature", dict(data),
                                                    target={"entity_id": entity}, **options)
                if not matches(self.hass.states.get(entity)):
                    try:
                        await confirmed
                    except asyncio.CancelledError:
                        if timeout.expired():
                            raise ConfirmationPending("Waiting for the thermostat to report the requested target.") from None
                        raise
        finally:
            unsubscribe()
