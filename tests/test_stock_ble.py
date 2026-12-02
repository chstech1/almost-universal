"""Exercise the stock GATT central and HA action path with no radio or broker."""

import asyncio
from copy import deepcopy
from dataclasses import asdict, replace
from hashlib import sha256
from hmac import digest
import json
from struct import pack
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.media_player import MediaPlayerEntityFeature

import custom_components.ununiversal_remote as integration
from custom_components.ununiversal_remote.authored_bench import (
    AUTHORED_BUTTON_EVENT, AUTHORED_TILE_EVENT, MAX_TRACE, AuthoredActionsPin, OfficeLightsPin, authored_actions,
)
from custom_components.ununiversal_remote.menu import DOMAIN, SAMPLE_MENU, validate_menu
from custom_components.ununiversal_remote.menu_draft import _canonical, compile_summary, compose_layout
from custom_components.ununiversal_remote.page_entry import ENTRY, PREFIX
from custom_components.ununiversal_remote.remote import Remote
from custom_components.ununiversal_remote.stock import (
    A_PRESSED, AUTHORED_PREFIX, AUTHORED_TILE_PREFIX, HANDHELD_SAMPLE, MANUFACTURER, STOCK_HANDHELD_MODE, STOCK_MODE, STOCK_NOTIFY,
    STOCK_SAMPLE, STOCK_SERVICES, STOCK_V1_MODE, STOCK_WRITE, V1_PREFIX, V1_SAMPLE, VERSION_QUERY, StockRemote,
    decode_authored_tile, decode_stock_event, stock_menu,
)

ADDRESS = "AA:BB:CC:DD:EE:FF"
MANUFACTURER_ID = bytes.fromhex("001122334455")
SWITCH = "switch.bench_test"
BENCH_LIGHTS = ("light.test_closet", "light.test_work_bench")


def office_draft():
    return {
        "format": "almost-universal-menu", "version": 4, "entry": 1, "next_page_id": 9,
        "pages": {
            "1": {"title": "Home", "layout": "tiles", "dpad": "cursor", "next_item_id": 3,
                  "items": [{"id": 1, "label": "Lights", "link": 7}, {"id": 2, "label": "Music", "link": 8}]},
            "7": {"title": "Office Lights", "layout": "tiles", "dpad": "cursor", "next_item_id": 4, "theme": "forest",
                  "items": [{"id": id_, "label": label, "action": {"kind": target.split(".")[0], "target": target}}
                            for id_, (label, target) in enumerate(zip(("Lights", "Closet", "Work Bench"),
                                                                     (SWITCH, *BENCH_LIGHTS), strict=True), 1)]},
            "8": {"title": "Music", "layout": "tiles", "dpad": "none", "next_item_id": 1, "items": []},
        },
    }


def office_pin(saved):
    key = bytes(range(32))
    manifest = {"address": ADDRESS.lower(), "manufacturer_id": MANUFACTURER_ID.hex(),
                "revision": saved["revision"], "layout_sha256": sha256(compose_layout(saved["draft"])).hexdigest()}
    signed = {**manifest, "page_id": 7, "items": [{"id": tile["id"], "action": tile["action"]}
                                                 for tile in saved["draft"]["pages"]["7"]["items"]]}
    return {**manifest, "key": key.hex(), "fingerprint": digest(key, _canonical(signed), "sha256").hex()}


def office_report(tag, item, timestamp, page=7):
    return AUTHORED_TILE_PREFIX + pack("<BBI6s", page, item, timestamp, tag)


def authored_pin(saved):
    flow, _ = compile_summary(saved["draft"])
    pin = AuthoredActionsPin(ADDRESS.lower(), MANUFACTURER_ID.hex(), saved["revision"], flow["layout_sha256"],
                             bytes(range(32)).hex(), "")
    return replace(pin, fingerprint=pin.sign(authored_actions(saved["draft"], flow["reachable"])))


def authored_report(tag, kind, page, slot, timestamp):
    return AUTHORED_PREFIX + pack("<BBBI6s", kind, page, slot, timestamp, tag)


class StockGatt:
    def __init__(self, *, version=48, with_response=True):
        self.is_connected = True
        self.version = version
        self.writes = []
        self.write_times = []
        self.notifications = None
        self.on_disconnect = None
        self.writer = SimpleNamespace(uuid=STOCK_WRITE, properties=["write" if with_response else "write-without-response"])
        self.receiver = SimpleNamespace(uuid=STOCK_NOTIFY)
        service = SimpleNamespace(get_characteristic={
            STOCK_WRITE: self.writer, STOCK_NOTIFY: self.receiver,
        }.get)
        self.services = SimpleNamespace(get_service={STOCK_SERVICES[0]: service}.get)

    async def start_notify(self, characteristic, callback):
        assert characteristic is self.receiver
        self.notifications = callback
        # A queued notification at subscription time must not run any action.
        self.send(A_PRESSED)

    async def write_gatt_char(self, characteristic, value, *, response):
        assert characteristic is self.writer
        self.writes.append((value, response))
        self.write_times.append(monotonic())
        self.send(A_PRESSED)
        self.send(bytes([1, 0, 0, 0, 0, self.version]) + bytes(14))

    def send(self, value):
        self.notifications(self.receiver, value)

    async def disconnect(self):
        self.is_connected = False
        if self.on_disconnect:
            self.on_disconnect(self)


class TestStockRemote(unittest.IsolatedAsyncioTestCase):
    async def make_remote(self, mode, clients, *, saved=None, mqtt_enabled=False):
        test_dir = TemporaryDirectory()
        self.addCleanup(test_dir.cleanup)
        hass = HomeAssistant(test_dir.name)
        entry = SimpleNamespace(entry_id="test", data={"remote_id": "test"}, options={
            "ble_mode": mode, "ble_address": ADDRESS, "stock_manufacturer_id": MANUFACTURER_ID.hex(),
            "mqtt_enabled": mqtt_enabled,
        })
        entry.async_create_background_task = lambda _, coro, name: asyncio.create_task(coro, name=name)
        state_changes = []

        @callback
        def toggle(call):
            self.assertEqual(call.data["entity_id"], SWITCH)
            state = "off" if hass.states.get(SWITCH).state == "on" else "on"
            hass.states.async_set(SWITCH, state)
            state_changes.append(state)

        hass.states.async_set(SWITCH, "off")
        hass.services.async_register("switch", "toggle", toggle)
        remote = Remote(hass, entry)
        remote.store = SimpleNamespace(
            async_load=AsyncMock(return_value=saved or {"menu": SAMPLE_MENU, "revision": 4}),
            async_save=AsyncMock(),
        )
        advertisement = SimpleNamespace(address=ADDRESS, manufacturer_data={MANUFACTURER: MANUFACTURER_ID})
        radio = Mock(
            async_last_service_info=Mock(return_value=advertisement),
            async_ble_device_from_address=Mock(return_value=object()),
        )
        remaining = iter(clients)

        async def connect(_, device, address, **kwargs):
            self.assertIs(device, radio.async_ble_device_from_address.return_value)
            self.assertEqual(address, ADDRESS)
            client = next(remaining, None)
            if client is None:
                await asyncio.Event().wait()
            else:
                client.on_disconnect = kwargs["disconnected_callback"]
                return client

        async def bluetooth_start(address):
            from custom_components.ununiversal_remote.protocol import compile_menu

            remote.ble = StockRemote(
                hass, entry, address, remote._ble_event, remote._live_text, MANUFACTURER_ID, mode
            )
            remote.ble.set_package(compile_menu(remote.editor_menu))
            remote.ble.start(radio)

        connect_patch = patch("custom_components.ununiversal_remote.ble.establish_connection", side_effect=connect)
        connect_mock = connect_patch.start()
        self.addCleanup(connect_patch.stop)
        with patch.object(remote, "_start_bluetooth", side_effect=bluetooth_start), patch(
            "custom_components.ununiversal_remote.remote.async_wait_for_mqtt_client",
        ) as mqtt_start:
            await remote.start()
            mqtt_start.assert_not_awaited()
        self.addAsyncCleanup(remote.stop)
        return remote, radio, connect_mock, state_changes

    async def wait_active(self, remote, client):
        async with asyncio.timeout(4):
            while remote.ble.active is None or remote.ble.client is not client:
                await asyncio.sleep(0.01)

    async def drain(self, remote):
        async with asyncio.timeout(2):
            await remote.ble.events.join()
            await remote.effects.join()

    async def wait_writes(self, client, count):
        async with asyncio.timeout(2):
            while len(client.writes) < count:
                await asyncio.sleep(0.005)

    async def test_office_lights_bench_requires_observations_and_dispatches_each_saved_target_once(self):
        client = StockGatt()
        remote, _, _, switch_changes = await self.make_remote(STOCK_HANDHELD_MODE, [client])
        await self.wait_active(remote, client)
        saved = await remote.drafts.save(office_draft(), 0)
        pin = office_pin(saved)
        tag = OfficeLightsPin.parse(pin).tag
        context = Context(user_id="test-admin")
        observed, lights = [], []
        self.addCleanup(remote.hass.bus.async_listen(AUTHORED_TILE_EVENT, lambda event: observed.append(event.data)))

        @callback
        def toggle(call):
            target = call.data["entity_id"]
            self.assertIn(target, BENCH_LIGHTS)
            self.assertEqual(call.context.user_id, context.user_id)
            remote.hass.states.async_set(target, "on")
            lights.append(target)

        for target in BENCH_LIGHTS:
            remote.hass.states.async_set(target, "off")
        remote.hass.services.async_register("light", "toggle", toggle)
        client.send(office_report(tag, 1, 9))
        await self.drain(remote)
        self.assertEqual(observed, [])
        await remote.office_lights_bench("observe", context, pin)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            await remote.office_lights_bench("arm", context)

        first = office_report(tag, 1, 0x12345678)
        self.assertEqual(first.hex(" "), "7e 00 00 00 55 52 01 11 07 01 78 56 34 12 " + tag.hex(" "))
        for report in (first[:-1], first + b"\0", office_report(tag, 1, 8, page=8),
                       office_report(tag, 4, 8), office_report(b"badtag", 1, 8), first, first,
                       office_report(tag, 2, 0x12345678), office_report(tag, 2, 12), office_report(tag, 3, 13)):
            client.send(report)
        await self.drain(remote)
        self.assertEqual(switch_changes + lights, [])
        self.assertEqual([(event["item_id"], event["status"]) for event in observed],
                         [(1, "observed"), (2, "observed"), (3, "observed")])
        self.assertTrue(all(set(event) == {"page_id", "item_id", "timestamp", "status"} for event in observed))

        # A report already received during observation must not cross the arm boundary.
        async with remote.lock:
            arm = asyncio.create_task(remote.office_lights_bench("arm", context))
            await asyncio.sleep(0)
            client.send(office_report(tag, 1, 14))
        self.assertEqual((await arm)["mode"], "armed")
        await self.drain(remote)
        self.assertEqual(switch_changes + lights, [])

        for item in (1, 2, 3):
            client.send(office_report(tag, item, 20 + item))
            client.send(office_report(tag, item, 20 + item))
            client.send(office_report(tag, item, 30 + item))
        await self.drain(remote)
        self.assertEqual(switch_changes, ["on"])
        self.assertEqual(lights, list(BENCH_LIGHTS))
        self.assertEqual((await remote.office_lights_bench("status", context))["outcomes"],
                         {"1": "dispatched", "2": "dispatched", "3": "dispatched"})
        self.assertEqual(await Remote(remote.hass, remote.entry).office_lights_bench("status", context),
                         {"mode": "inactive"})

    async def test_handheld_status_reports_pending_reconnect_without_revalidating_or_writing(self):
        first, second = StockGatt(), StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [first, second])
        remote.hass.data[DOMAIN] = remote
        await self.wait_active(remote, first)
        saved = await remote.drafts.save(office_draft(), 0)
        revision = saved["revision"]
        pin = office_pin(saved)
        tag = OfficeLightsPin.parse(pin).tag
        admin = Context(user_id="test-admin")

        async def status():
            result = asyncio.get_running_loop().create_future()
            command = {"id": 1, "type": f"{DOMAIN}/draft_get"}
            conn = SimpleNamespace(user=SimpleNamespace(is_admin=True),
                                   send_result=lambda _, data: result.set_result(data))
            integration.draft_get(remote.hass, conn, command)
            response = await asyncio.wait_for(result, 2)
            self.assertEqual(response["revision"], revision)
            return response["handheld"]

        expected = {"paired_address": ADDRESS, "connected": True, "acknowledged_revision": None,
                    "pinned_revision": None, "dispatch_enabled": False, "dispatch_ready": False}
        self.assertEqual(await status(), expected)
        await remote.office_lights_bench("enable", admin, pin)
        self.assertEqual(await status(), {**expected, "pinned_revision": revision,
                                          "dispatch_enabled": True, "dispatch_ready": True})
        await first.disconnect()
        self.assertEqual(await status(), {**expected, "connected": False, "dispatch_enabled": True})
        await self.wait_active(remote, second)
        self.assertEqual(await status(), {**expected, "dispatch_enabled": True})
        self.assertIsNone(remote._office_lights.activation)
        self.assertEqual(changes, [])
        self.assertEqual(first.writes, [(VERSION_QUERY, True)])
        self.assertEqual(second.writes, [(VERSION_QUERY, True)])
        second.send(office_report(tag, 1, 20))
        await self.drain(remote)
        self.assertEqual(changes, ["on"])
        self.assertEqual(await status(), {**expected, "pinned_revision": revision,
                                          "dispatch_enabled": True, "dispatch_ready": True})

    async def test_authored_entry_reports_are_inactive_on_the_stock_link(self):
        client = StockGatt()
        remote, _, _, _ = await self.make_remote(STOCK_HANDHELD_MODE, [client])
        await self.wait_active(remote, client)
        draft = office_draft()
        draft["pages"]["7"]["on_entry"] = {"kind": "script", "target": "script.fixture_entry"}
        saved = await remote.drafts.save(draft, 0)
        remote.hass.states.async_set("script.fixture_entry", "off")
        run_entry = AsyncMock()
        remote.hass.services.async_register("script", "fixture_entry", run_entry)
        await remote.office_lights_bench("enable", Context(user_id="test-admin"), office_pin(saved))

        client.send(PREFIX + ENTRY.pack(7, 1, saved["revision"], 1))
        await self.drain(remote)
        run_entry.assert_not_awaited()
        self.assertIsNone(remote.authored_status(saved["revision"])["acknowledged_revision"])

    async def test_office_lights_bench_revokes_a_queued_toggle_after_a_binding_only_save(self):
        client = StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [client])
        await self.wait_active(remote, client)
        first = await remote.drafts.save(office_draft(), 0)
        pin = office_pin(first)
        context = Context(user_id="test-admin")
        tag = OfficeLightsPin.parse(pin).tag
        await remote.office_lights_bench("observe", context, pin)
        for item in (1, 2, 3):
            client.send(office_report(tag, item, item))
        await self.drain(remote)
        await remote.office_lights_bench("arm", context)
        changed = deepcopy(first["draft"])
        changed["pages"]["7"]["items"][0]["action"]["target"] = "switch.reassigned"
        async with remote.effect_lock:
            client.send(office_report(tag, 1, 10))
            await remote.ble.events.join()
            new_saved = await remote.drafts.save(changed, first["revision"])
        await self.drain(remote)
        self.assertEqual(changes, [])
        self.assertEqual(compose_layout(first["draft"]), compose_layout(new_saved["draft"]))
        status = await remote.office_lights_bench("status", context)
        self.assertEqual((status["mode"], status["end_reason"]), ("inactive", "draft_saved"))
        with self.assertRaisesRegex(ValueError, "revision differs"):
            await remote.office_lights_bench("observe", context, pin)
        with self.assertRaisesRegex(ValueError, "bindings differ"):
            OfficeLightsPin.parse(pin).actions({"draft": new_saved["draft"], "revision": first["revision"]})
        unsupported = deepcopy(first)
        unsupported["draft"]["pages"]["7"]["items"][0]["action"] = {"kind": "script", "target": "script.fixture"}
        with self.assertRaisesRegex(ValueError, "toggle bindings"):
            OfficeLightsPin.parse(office_pin(unsupported)).actions(unsupported)
        orphaned = deepcopy(first)
        orphaned["draft"]["pages"]["1"]["items"].pop(0)
        with self.assertRaisesRegex(ValueError, "layout differs"):
            OfficeLightsPin.parse(office_pin(orphaned)).actions(orphaned)

    async def test_office_lights_bench_rejects_the_wrong_pair_and_drops_the_arm_on_reconnect(self):
        first, again = StockGatt(), StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [first, again])
        await self.wait_active(remote, first)
        saved = await remote.drafts.save(office_draft(), 0)
        pin = office_pin(saved)
        context = Context(user_id="test-admin")
        tag = OfficeLightsPin.parse(pin).tag
        with self.assertRaisesRegex(ValueError, "paired stock handheld"):
            await remote.office_lights_bench("observe", context, {**pin, "manufacturer_id": "ffeeddccbbaa"})
        await remote.office_lights_bench("observe", context, pin)
        for item in (1, 2, 3):
            first.send(office_report(tag, item, item))
        await self.drain(remote)
        await remote.office_lights_bench("arm", context)
        async with remote.effect_lock:
            first.send(office_report(tag, 1, 10))
            await remote.ble.events.join()
            await first.disconnect()
            await self.wait_active(remote, again)
        first.send(office_report(tag, 1, 11))
        again.send(office_report(tag, 1, 10))
        await self.drain(remote)
        self.assertEqual(changes, [])
        status = await remote.office_lights_bench("status", context)
        self.assertEqual((status["mode"], status["end_reason"]), ("inactive", "gatt_disconnected"))
        self.assertEqual(status["observations"], {"1": 1, "2": 1, "3": 1})
        self.assertTrue(any(row["event"] == "activation_invalidated" for row in status["trace"]))
        for mode in (STOCK_MODE, STOCK_V1_MODE):
            self.assertIsNone(decode_authored_tile(office_report(tag, 1, 10), mode))

    async def test_office_observation_survives_relink_but_arm_needs_fresh_current_counts(self):
        first, second = StockGatt(), StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [first, second])
        await self.wait_active(remote, first)
        saved = await remote.drafts.save(office_draft(), 0)
        pin = office_pin(saved)
        tag = OfficeLightsPin.parse(pin).tag
        context = Context(user_id="test-admin")
        events = []
        self.addCleanup(remote.hass.bus.async_listen(AUTHORED_TILE_EVENT, lambda event: events.append(event.data)))
        await remote.office_lights_bench("observe", context, pin)
        first.send(office_report(tag, 1, 21))
        await self.drain(remote)
        await first.disconnect()
        await self.wait_active(remote, second)
        status = await remote.office_lights_bench("status", context)
        self.assertEqual(status["mode"], "observe")
        self.assertTrue(status["activation_validated"])
        self.assertEqual(status["activation_observations"], {"1": 0, "2": 0, "3": 0})

        first.send(office_report(tag, 1, 99))  # A delayed callback from the original client.
        second.send(office_report(tag, 3, 22)[:10])
        second.send(office_report(b"badtag", 3, 23))
        for item, stamp in ((2, 24), (3, 25)):
            second.send(office_report(tag, item, stamp))
        await self.drain(remote)
        status = await remote.office_lights_bench("status", context)
        self.assertEqual(status["observations"], {"1": 1, "2": 1, "3": 1})
        self.assertEqual(status["activation_observations"], {"1": 0, "2": 1, "3": 1})
        with self.assertRaisesRegex(ValueError, "current connection"):
            await remote.office_lights_bench("arm", context)
        self.assertEqual([(event["item_id"], event["status"]) for event in events],
                         [(1, "observed"), (2, "observed"), (3, "observed")])
        self.assertEqual(changes, [])
        rows = status["trace"]
        seen = {row["event"] for row in rows}
        self.assertTrue({"gatt_disconnected", "activation_invalidated", "gatt_connected", "stock_version",
                         "stock_activation", "activation_validated", "report_validated"} <= seen)
        self.assertTrue(any(row["event"] == "notification" and row.get("length") == 10
                            and row.get("report_type") == 0x11 and row.get("item_id") == 3 for row in rows))
        self.assertTrue(any(row["event"] == "notification" and row.get("item_id") == 2
                            and row.get("timestamp") == 24 for row in rows))
        self.assertIn("tag_mismatch", {row.get("reason") for row in rows})
        self.assertIn("malformed_report", {row.get("reason") for row in rows})
        self.assertFalse(any(row.get("timestamp") == 99 for row in rows))
        for secret in (SWITCH, *BENCH_LIGHTS, pin["key"], pin["fingerprint"], ADDRESS.lower()):
            self.assertNotIn(secret, json.dumps(status))

        for _ in range(MAX_TRACE + 3):
            second.send(b"\x00")
        finished = await remote.office_lights_bench("stop", context)
        self.assertEqual((finished["mode"], finished["end_reason"]), ("inactive", "operator_stop"))
        self.assertEqual(finished["observations"], {"1": 1, "2": 1, "3": 1})
        self.assertEqual(len(finished["trace"]), MAX_TRACE)
        self.assertGreater(finished["trace_dropped"], 0)
        self.assertEqual(finished["last_activation_loss"], "gatt_disconnected")
        self.assertEqual(await remote.office_lights_bench("status", context), finished)
        self.assertEqual(changes, [])

    async def test_stock_bench_status_keepalive_runs_at_cadence_only_in_observe_and_arm(self):
        interval = 0.025
        client = StockGatt(with_response=False)
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [client])
        await self.wait_active(remote, client)
        saved = await remote.drafts.save(office_draft(), 0)
        pin = office_pin(saved)
        context = Context(user_id="test-admin")
        tag = OfficeLightsPin.parse(pin).tag
        await asyncio.sleep(interval * 3)
        self.assertEqual(client.writes, [(VERSION_QUERY, False)])
        await remote.office_lights_bench("observe", context, pin)
        await self.wait_writes(client, 2)  # Immediate even with the real 20-second interval.
        await remote.office_lights_bench("stop", context)
        with patch("custom_components.ununiversal_remote.stock.BENCH_STATUS_INTERVAL", interval):
            await remote.office_lights_bench("observe", context, pin)
            # Unrelated wakes must not postpone the scheduled poll.
            for _ in range(9):
                await asyncio.sleep(interval / 3)
                remote.ble.wake.set()
            await self.wait_writes(client, 4)
            self.assertGreaterEqual(client.write_times[3] - client.write_times[2], interval * .9)
            for item in (1, 2, 3):
                client.send(office_report(tag, item, 30 + item))
            await self.drain(remote)
            await remote.office_lights_bench("arm", context)
            armed_writes = len(client.writes)
            await self.wait_writes(client, armed_writes + 1)
            stopped = await remote.office_lights_bench("stop", context)
            stop_writes = len(client.writes)
            await asyncio.sleep(interval * 3)
            self.assertEqual(client.writes, [(VERSION_QUERY, False)] * stop_writes)
            self.assertIn("stock_status_reply", {row["event"] for row in stopped["trace"]})
            self.assertEqual(changes, [])

    async def test_stock_bench_status_keepalive_stops_on_expiry_disconnect_and_unload(self):
        interval = 0.04
        first, second = StockGatt(), StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [first, second])
        await self.wait_active(remote, first)
        saved = await remote.drafts.save(office_draft(), 0)
        pin = office_pin(saved)
        context = Context(user_id="test-admin")
        with patch("custom_components.ununiversal_remote.stock.BENCH_STATUS_INTERVAL", interval):
            with patch("custom_components.ununiversal_remote.authored_bench.OBSERVE_SECONDS", 0.24):
                await remote.office_lights_bench("observe", context, pin)
                await self.wait_writes(first, 2)
                await asyncio.sleep(.26)
                expired_writes = len(first.writes)
                await asyncio.sleep(interval * 2)
                self.assertEqual(len(first.writes), expired_writes)
                result = await remote.office_lights_bench("status", context)
                self.assertEqual((result["mode"], result["end_reason"]), ("inactive", "expired"))
            await remote.office_lights_bench("observe", context, pin)
            await self.wait_writes(first, expired_writes + 1)
            await first.disconnect()
            await self.wait_active(remote, second)
            await asyncio.sleep(interval * 3)
            self.assertEqual(len(first.writes), expired_writes + 1)
            self.assertEqual(second.writes, [(VERSION_QUERY, True)])
            with patch("custom_components.ununiversal_remote.stock.BENCH_STATUS_INTERVAL", 20):
                self.assertTrue((await remote.office_lights_bench("status", context))["activation_validated"])
                await self.wait_writes(second, 2)  # Immediate on the revalidated link.
            await remote.stop()
            unloaded_writes = len(second.writes)
            await asyncio.sleep(interval * 2)
            self.assertEqual(second.writes, [(VERSION_QUERY, True)] * unloaded_writes)
            self.assertEqual(changes, [])

    async def test_office_lights_bench_service_requires_a_direct_admin_call(self):
        client = StockGatt()
        remote, _, _, _ = await self.make_remote(STOCK_HANDHELD_MODE, [client])
        await self.wait_active(remote, client)
        pin = office_pin(await remote.drafts.save(office_draft(), 0))
        hass = remote.hass
        hass.data[DOMAIN] = remote
        hass.auth = SimpleNamespace(async_get_user=AsyncMock(return_value=SimpleNamespace(is_admin=False)))
        hass.http = SimpleNamespace(async_register_static_paths=AsyncMock())
        with patch.object(integration.websocket_api, "async_register_command"):
            await integration.async_setup(hass, {})

        async def call(context, mode="status", **data):
            return await hass.services.async_call(DOMAIN, "office_lights_bench", {"mode": mode, **data},
                                                  blocking=True, context=context, return_response=True)

        with self.assertRaises(Unauthorized):
            await call(Context(user_id="not-admin"), "enable", manifest=pin)
        with self.assertRaisesRegex(HomeAssistantError, "directly"):
            await call(Context())
        hass.auth.async_get_user.return_value.is_admin = True
        with self.assertRaisesRegex(HomeAssistantError, "directly"):
            await call(Context(user_id="admin", parent_id="automation"), "enable", manifest=pin)
        admin = Context(user_id="admin")
        self.assertEqual(await call(admin), {"mode": "inactive"})
        self.assertEqual((await call(admin, "enable", manifest=pin))["mode"], "enabled")
        with self.assertRaisesRegex(HomeAssistantError, "observe or enable"):
            await call(admin, "disable", manifest=pin)
        self.assertEqual((await call(admin, "disable"))["end_reason"], "operator_disable")

    async def test_enabled_office_repeats_and_revalidates_first_press_after_reconnect(self):
        first, second = StockGatt(), StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [first, second])
        await self.wait_active(remote, first)
        saved = await remote.drafts.save(office_draft(), 0)
        manifest = office_pin(saved)
        tag = OfficeLightsPin.parse(manifest).tag
        admin = Context(user_id="test-admin")
        with self.assertRaisesRegex(ValueError, "paired stock handheld"):
            await remote.office_lights_bench("enable", admin, {**manifest, "address": "ff:ee:dd:cc:bb:aa"})

        first.send(office_report(tag, 1, 10))
        await self.drain(remote)
        self.assertEqual(changes, [])
        await remote.office_lights_bench("enable", admin, manifest)
        async with remote.effect_lock:
            for stamp in (10, 11, 11, 12):
                first.send(office_report(tag, 1, stamp))
            await remote.ble.events.join()
        await self.drain(remote)
        self.assertEqual(changes, ["on"])
        first.send(office_report(tag, 1, 13))
        await self.drain(remote)
        self.assertEqual(changes, ["on", "off"])

        async with remote.effect_lock:
            first.send(office_report(tag, 1, 14))
            await remote.ble.events.join()
            disconnected_at = monotonic()
            await first.disconnect()
            status = await remote.office_lights_bench("status", admin)
            self.assertEqual((status["mode"], status["activation_validated"]), ("enabled", False))
            await self.wait_active(remote, second)
            first.send(office_report(tag, 1, 15))
            second.send(office_report(tag, 1, 16))
            await remote.ble.events.join()  # The first press must validate the new activation itself.
        await self.drain(remote)
        self.assertGreaterEqual(monotonic() - disconnected_at, 2)
        self.assertEqual(changes, ["on", "off", "on"])
        status = await remote.office_lights_bench("status", admin)
        self.assertTrue(status["activation_validated"])
        self.assertEqual(first.writes, [(VERSION_QUERY, True)])
        self.assertEqual(second.writes, [(VERSION_QUERY, True)])

        async with remote.effect_lock:
            second.send(office_report(tag, 1, 17))
            await remote.ble.events.join()
            edited = deepcopy(saved["draft"])
            edited["pages"]["7"]["items"][0]["action"]["target"] = "switch.reassigned"
            latest = await remote.drafts.save(edited, saved["revision"])
        await self.drain(remote)
        self.assertEqual(compose_layout(latest["draft"]), compose_layout(saved["draft"]))
        self.assertEqual(changes, ["on", "off", "on"])
        self.assertEqual((await remote.office_lights_bench("status", admin))["end_reason"], "draft_saved")
        with self.assertRaisesRegex(ValueError, "revision differs"):
            await remote.office_lights_bench("enable", admin, manifest)

    async def test_full_authored_map_observes_and_dispatches_all_23_slots(self):
        client = StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_HANDHELD_MODE, [client])
        await self.wait_active(remote, client)
        draft = office_draft()
        pages = draft["pages"]
        pages["1"]["items"] += [{"id": 3, "label": "Climate", "link": 5}, {"id": 4, "label": "TV", "link": 6}]
        pages["1"]["next_item_id"] = 5
        climate, media = "climate.fixture", "media_player.fixture"

        def items(kinds, target):
            return [{"id": id_, "label": kind.replace("_", " "), "action": {"kind": kind, "target": target}}
                    for id_, kind in enumerate(kinds, 1)]

        def controls(kinds):
            return {key: {"label": key, "action": {"kind": kind, "target": media}} for key, kind in kinds.items()}

        pages["5"] = {"title": "Climate", "layout": "tiles", "dpad": "cursor", "next_item_id": 5,
                      "items": items(("heat_down", "heat_up", "cool_down", "cool_up"), climate)}
        pages["6"] = {"title": "TV", "layout": "tiles", "dpad": "device", "next_item_id": 1, "items": [],
                      "controls": controls({"soft_1": "media_on", "soft_2": "media_off", "soft_3": "media_pause",
                                            "ok": "media_play", "mute": "mute_toggle", "volume_up": "volume_up",
                                            "volume_down": "volume_down"})}
        pages["8"] = {"title": "Music", "layout": "tiles", "dpad": "cursor", "next_item_id": 5,
                      "items": items(("media_play", "media_pause", "volume_down", "volume_up"), media),
                      "controls": controls({"soft_1": "media_previous", "soft_3": "media_next", "mute": "mute_toggle",
                                            "volume_up": "volume_up", "volume_down": "volume_down", "ok": "media_play"})}
        saved = await remote.drafts.save(draft, 0)
        pin = authored_pin(saved)
        slots = [(0x11, 5, slot) for slot in (1, 2, 3, 4)] + [(0x12, 6, slot) for slot in (1, 2, 3, 11, 15, 16, 17)]
        slots += [(0x11, 7, slot) for slot in (1, 2, 3)] + [(0x11, 8, slot) for slot in (1, 2, 3, 4)]
        slots += [(0x12, 8, slot) for slot in (1, 3, 15, 16, 17)]
        self.assertEqual(set(pin.actions(saved)), set(slots))
        changed = deepcopy(saved)
        changed["draft"]["pages"]["8"]["controls"]["volume_up"]["action"]["target"] = "media_player.reassigned"
        self.assertEqual(compose_layout(changed["draft"]), compose_layout(saved["draft"]))
        with self.assertRaisesRegex(ValueError, "bindings differ"):
            pin.actions(changed)

        admin = Context(user_id="test-admin")
        hass = remote.hass
        calls, events = [], []
        for event_type in (AUTHORED_BUTTON_EVENT, AUTHORED_TILE_EVENT):
            self.addCleanup(hass.bus.async_listen(event_type, lambda event: events.append(event.data)))

        @callback
        def action(call):
            self.assertEqual(call.context.user_id, admin.user_id)
            self.assertEqual(call.context.parent_id, admin.id)
            calls.append(call.service)
            if call.domain == "climate":
                current = hass.states.get(climate)
                hass.states.async_set(climate, current.state, {**current.attributes, **call.data})

        hass.states.async_set(climate, "heat_cool", {"supported_features": ClimateEntityFeature.TARGET_TEMPERATURE_RANGE,
                               "target_temp_low": 65, "target_temp_high": 76, "min_temp": 50, "max_temp": 90,
                               "target_temp_step": 1, "temperature_unit": "°F"})
        hass.states.async_set(media, "playing", {"supported_features": sum(MediaPlayerEntityFeature),
                                                 "volume_level": .35, "is_volume_muted": False})
        for light in BENCH_LIGHTS:
            hass.states.async_set(light, "on")
        hass.services.async_register("light", "toggle", action)
        hass.services.async_register("climate", "set_temperature", action)
        for service in ("turn_on", "turn_off", "media_pause", "media_play", "volume_mute", "volume_up", "volume_down",
                        "media_previous_track", "media_next_track"):
            hass.services.async_register("media_player", service, action)

        await remote.office_lights_bench("observe", admin, asdict(pin))
        for stamp, slot in enumerate(slots, 0x12345600):
            report = authored_report(pin.tag, *slot, stamp)
            client.send(report)
            client.send(report)
        for invalid in ((0x12, 8, 11), (0x11, 1, 1), (0x12, 6, 4), (0x13, 8, 1)):
            client.send(authored_report(pin.tag, *invalid, 99))
        await self.drain(remote)
        self.assertEqual(calls + changes, [])
        self.assertEqual(len(events), 23)
        self.assertEqual(sum("control_id" in event for event in events), 12)
        self.assertEqual((await remote.office_lights_bench("arm", admin))["mode"], "armed")
        for stamp, slot in enumerate(slots, 0x12345700):
            client.send(authored_report(pin.tag, *slot, stamp))
        await self.drain(remote)
        result = await remote.office_lights_bench("status", admin)
        self.assertEqual(result["mode"], "complete")
        self.assertEqual(list(result["outcomes"].values()), ["dispatched"] * 23)
        self.assertEqual(calls[:4], ["set_temperature"] * 4)
        self.assertIn("media_previous_track", calls)
        self.assertIn("media_next_track", calls)
        self.assertEqual(changes, ["on"])

        await remote.office_lights_bench("enable", admin, asdict(pin))
        hass.states.async_set(media, "playing", {"supported_features": 0})
        client.send(authored_report(pin.tag, 0x12, 8, 1, 300))
        client.send(authored_report(b"badtag", 0x11, 7, 1, 301))
        await self.drain(remote)
        self.assertEqual((await remote.office_lights_bench("status", admin))["outcomes"], {"12:08:01": "unsupported"})
        self.assertEqual(len(calls), 22)
        self.assertEqual(changes, ["on"])

    async def test_authored_input_select_uses_the_same_planner_on_each_press(self):
        client = StockGatt()
        remote, _, _, _ = await self.make_remote(STOCK_HANDHELD_MODE, [client])
        await self.wait_active(remote, client)
        target = "input_select.activity"
        draft = office_draft()
        draft["pages"]["7"]["items"][0]["action"] = {
            "kind": "input_select", "target": target, "primary": "Music", "alternate": "Movie",
        }
        saved = await remote.drafts.save(draft, 0)
        pin = authored_pin(saved)
        hass = remote.hass
        options = {"options": ["Music", "Movie", "Idle"]}
        hass.states.async_set(target, "Idle", options)
        calls = []

        @callback
        def select(call):
            self.assertEqual(call.data["entity_id"], target)
            calls.append(call.data["option"])
            hass.states.async_set(target, calls[-1], options)

        hass.services.async_register("input_select", "select_option", select)
        admin = Context(user_id="test-admin")
        await remote.office_lights_bench("enable", admin, asdict(pin))
        for stamp in (10, 10, 11):
            client.send(office_report(pin.tag, 1, stamp))
            await self.drain(remote)
        self.assertEqual(calls, ["Music", "Movie"])
        hass.states.async_set(target, "Movie", {"options": ["Movie", "Idle"]})
        client.send(office_report(pin.tag, 1, 12))
        await self.drain(remote)
        self.assertEqual(calls, ["Music", "Movie"])
        status = await remote.office_lights_bench("status", admin)
        self.assertEqual(status["outcomes"], {"11:07:01": "unsupported"})

    async def test_marker_calls_native_switch_once_and_reconnect_does_not_replay(self):
        first = StockGatt(with_response=False)
        second = StockGatt()
        remote, _, _, states = await self.make_remote(STOCK_MODE, [first, second])
        await self.wait_active(remote, first)
        saved = remote.configuration()
        saved["menu"] = deepcopy(saved["menu"])
        saved["menu"]["screens"]["home"]["buttons"]["soft_1"]["effect"] = {
            "kind": "switch", "target": SWITCH,
        }
        await remote.save(saved["menu"], saved["revision"])
        self.assertEqual(remote.store.async_save.call_args.args[0]["menu"], validate_menu(SAMPLE_MENU))
        await self.wait_active(remote, first)
        version_frame = bytes.fromhex("01 00 00 00 61 30") + bytes(14)
        for unrelated in [version_frame, A_PRESSED[:-1], A_PRESSED + b"\x00",
                          A_PRESSED[:-1] + b"2", V1_PREFIX + pack("<BBI", 1, 1, 44)]:
            first.send(unrelated)
        await self.drain(remote)
        self.assertEqual(states, [])
        first.send(A_PRESSED)
        await self.drain(remote)
        self.assertEqual(states, ["on"])
        first.send(A_PRESSED)  # Arrives before disconnect but has yet to be dispatched.
        await first.disconnect()
        await self.wait_active(remote, second)
        first.send(A_PRESSED)  # Delayed callback on the old physical connection.
        await self.drain(remote)
        self.assertEqual(states, ["on"])
        second.send(A_PRESSED)
        await self.drain(remote)
        self.assertEqual(states, ["on", "off"])
        self.assertEqual(first.writes, [(VERSION_QUERY, False)])
        self.assertEqual(second.writes, [(VERSION_QUERY, True)])

    async def test_versioned_press_routes_per_screen_and_discards_duplicates(self):
        client = StockGatt()
        remote, _, _, changes = await self.make_remote(STOCK_V1_MODE, [client])
        await self.wait_active(remote, client)
        draft = deepcopy(remote.editor_menu)
        for screen, key in (("controls", "soft_1"), ("home", "up")):
            draft["screens"][screen]["buttons"].setdefault(key, {})["effect"] = {
                "kind": "switch", "target": SWITCH,
            }
        await remote.save(draft, 4)
        await self.wait_active(remote, client)
        for screen, control in ((1, 1), (2, 4), (1, 5), (2, 14), (3, 1), (2, 20)):
            client.send(V1_PREFIX + pack("<BBI", screen, control, 8))
        client.send(A_PRESSED)
        await self.drain(remote)
        self.assertEqual(changes, [])
        controls_a = V1_PREFIX + pack("<BBI", 2, 1, 0x12345678)
        self.assertEqual(controls_a.hex(" "), "7e 00 00 00 55 52 01 01 02 01 78 56 34 12")
        client.send(controls_a)
        client.send(V1_PREFIX + pack("<BBI", 1, 9, 12))
        client.send(controls_a)
        await self.drain(remote)
        self.assertEqual(changes, ["on", "off"])
        self.assertEqual(client.writes, [(VERSION_QUERY, True)])

    async def test_wrong_stock_version_never_activates(self):
        client = StockGatt(version=47)
        remote, _, _, states = await self.make_remote(STOCK_MODE, [client])
        async with asyncio.timeout(2):
            while client.is_connected:
                await asyncio.sleep(0.01)
        client.send(A_PRESSED)
        self.assertIsNone(remote.ble.active)
        self.assertEqual(states, [])

    def test_handheld_wire_id_matrix_and_fixed_bindings(self):
        reported = {
            1: "soft_1", 2: "soft_2", 3: "soft_3", 7: "left", 8: "right", 9: "up", 10: "down",
            11: "ok", 12: "back", 13: "home", 15: "mute", 16: "volume_up", 17: "volume_down",
            18: "channel_up", 19: "channel_down",
        }
        for screen in (0, 1, 2, 3, 4, 255):
            for control in range(22):
                frame = V1_PREFIX + pack("<BBI", screen, control, 1)
                expected = ("tv", reported[control], "press", 0) if screen == 3 and control in reported else None
                self.assertEqual(decode_stock_event(frame, STOCK_HANDHELD_MODE), expected, (screen, control))
                if screen == 3:
                    self.assertIsNone(decode_stock_event(frame, STOCK_V1_MODE))
                    self.assertIsNone(decode_stock_event(frame, STOCK_MODE))
        frame = bytes.fromhex("7e 00 00 00 55 52 01 01 03 0c 78 56 34 12")
        self.assertEqual(decode_stock_event(frame, STOCK_HANDHELD_MODE), ("tv", "back", "press", 0))
        for malformed in (frame[:-1], frame + b"\0", frame[:7] + b"\2" + frame[8:], A_PRESSED):
            self.assertIsNone(decode_stock_event(malformed, STOCK_HANDHELD_MODE))
        for screen, key in (("activities", "ok"), ("tv", "soft_4"), ("tv", "on"), ("tv", "wheel")):
            draft = validate_menu(HANDHELD_SAMPLE)
            draft["screens"][screen]["buttons"].setdefault(key, {})["effect"] = {"kind": "switch", "target": SWITCH}
            with self.assertRaises(ValueError):
                stock_menu(draft, STOCK_HANDHELD_MODE)

    async def test_handheld_binds_tv_only_and_keeps_existing_controls_a(self):
        old = validate_menu(V1_SAMPLE)
        old["screens"]["controls"]["buttons"]["soft_1"]["effect"] = {"kind": "switch", "target": SWITCH}
        saved = {"menu": SAMPLE_MENU, "revision": 4, "stock_menus": {STOCK_V1_MODE: old}}
        first, second = StockGatt(), StockGatt()
        remote, _, _, states = await self.make_remote(
            STOCK_HANDHELD_MODE, [first, second], saved=saved, mqtt_enabled=True,
        )
        self.assertFalse(remote.configuration()["mqtt_enabled"])
        events, scripts = [], []

        @callback
        def observe(event):
            events.append(event.data)

        @callback
        def tv_back(call):
            scripts.append(call.service)

        remote.hass.bus.async_listen("ununiversal_remote_input", observe)
        remote.hass.services.async_register("script", "bench_tv_back", tv_back)
        remote.hass.states.async_set("script.bench_tv_back", "off")
        await self.wait_active(remote, first)
        draft = deepcopy(remote.editor_menu)
        keys = draft["screens"]["tv"]["buttons"]
        keys["soft_1"]["effect"] = {"kind": "switch", "target": SWITCH}
        keys["back"] = {"effect": {"kind": "script", "target": "script.bench_tv_back"}}
        await remote.save(draft, 4)
        await self.wait_active(remote, first)
        persisted = remote.store.async_save.call_args.args[0]
        self.assertEqual(persisted["stock_menus"][STOCK_V1_MODE], old)
        self.assertEqual(persisted["stock_menus"][STOCK_HANDHELD_MODE], draft)
        self.assertEqual(persisted["menu"], validate_menu(SAMPLE_MENU))

        tv_a = bytes.fromhex("7e 00 00 00 55 52 01 01 03 01 01 00 00 00")
        for screen, control in ((2, 1), (3, 4), (3, 5), (3, 6), (3, 14), (3, 20), (4, 1)):
            first.send(V1_PREFIX + pack("<BBI", screen, control, 55))
        first.send(tv_a)
        first.send(tv_a)
        first.send(bytes.fromhex("7e 00 00 00 55 52 01 01 03 0c 78 56 34 12"))
        await self.drain(remote)
        await remote.hass.async_block_till_done()
        self.assertEqual(states, ["on"])
        self.assertEqual(scripts, ["bench_tv_back"])
        self.assertEqual([(event["screen_id"], event["button_id"], event["transport"]) for event in events], [
            ("tv", "soft_1", STOCK_HANDHELD_MODE), ("tv", "back", STOCK_HANDHELD_MODE),
        ])
        await first.disconnect()
        await self.wait_active(remote, second)
        first.send(tv_a)
        await self.drain(remote)
        self.assertEqual(states, ["on"])
        second.send(V1_PREFIX + pack("<BBI", 3, 1, 2))
        await self.drain(remote)
        self.assertEqual(states, ["on", "off"])
        self.assertEqual(first.writes, second.writes)
        self.assertEqual(first.writes, [(VERSION_QUERY, True)])

    async def test_watch_tv_entry_uses_only_explicit_deduplicated_reports(self):
        first, second = StockGatt(), StockGatt()
        remote, _, _, _ = await self.make_remote(STOCK_HANDHELD_MODE, [first, second])
        entries, inputs, effects = [], [], []
        remote.hass.bus.async_listen("ununiversal_remote_page_entry", callback(lambda event: entries.append(event.data)))
        remote.hass.bus.async_listen("ununiversal_remote_input", callback(lambda event: inputs.append(event.data)))
        remote.hass.services.async_register("script", "entry_fixture", callback(lambda call: effects.append(call.service)))
        remote.hass.services.async_register("automation", "trigger", callback(lambda call: effects.append(dict(call.data))))
        remote.hass.states.async_set("script.entry_fixture", "off")
        remote.hass.states.async_set("automation.entry_fixture", "on")
        header = bytes.fromhex("7e 00 00 00 55 52 01 02 03 00")

        def report(timestamp):
            return header + pack("<I", timestamp)

        await self.wait_active(remote, first)
        self.assertIsNone(remote.configuration()["tv_entry_action"])
        first.send(report(0))
        first.send(report(0))
        await self.drain(remote)
        await remote.hass.async_block_till_done()
        self.assertEqual([event["timestamp"] for event in entries], [0])
        self.assertEqual(effects, [])

        menu = deepcopy(remote.editor_menu)
        script = {"kind": "script", "target": "script.entry_fixture"}
        with self.assertRaisesRegex(ValueError, "script entity"):
            await remote.save(menu, 4, tv_entry_action={**script, "target": "automation.entry_fixture"})
        remote.store.async_save.assert_not_awaited()
        await remote.save(menu, 4, tv_entry_action=script)
        self.assertEqual(remote.store.async_save.call_args.args[0]["tv_entry_action"], script)
        self.assertEqual(remote.editor_menu, menu)
        await remote.save(menu, 5)
        self.assertEqual(remote.configuration()["tv_entry_action"], script)
        await self.wait_active(remote, first)
        self.assertEqual(effects, [])
        for packet in (report(0), report(1)[:-1], report(1) + bytes(1),
                       header[:8] + bytes([4, 0]) + pack("<I", 1),
                       header[:9] + bytes([1]) + pack("<I", 1),
                       header[:7] + bytes([0x20]) + report(1)[8:],
                       header[:7] + bytes([0x10]) + report(1)[8:]):
            first.send(packet)
        first.send(V1_PREFIX + pack("<BBI", 3, 1, 1))
        first.send(report(1))
        first.send(report(1))
        first.send(report(2))
        await self.drain(remote)
        await remote.hass.async_block_till_done()
        self.assertEqual(effects, ["entry_fixture", "entry_fixture"])
        self.assertEqual([event["timestamp"] for event in entries], [0, 1, 2])
        self.assertEqual([event["button_id"] for event in inputs], ["soft_1"])

        await first.disconnect()
        await self.wait_active(remote, second)
        first.send(report(3))
        await self.drain(remote)
        self.assertEqual(effects, ["entry_fixture", "entry_fixture"])
        automation = {"kind": "automation", "target": "automation.entry_fixture"}
        await remote.save(menu, 6, tv_entry_action=automation)
        await self.wait_active(remote, second)
        second.send(report(3))
        await self.drain(remote)
        self.assertEqual(effects[-1], {"skip_condition": False, "entity_id": "automation.entry_fixture"})
        await remote.save(menu, 7, tv_entry_action=None)
        await self.wait_active(remote, second)
        second.send(report(4))
        await self.drain(remote)
        self.assertEqual(len(effects), 3)
        self.assertEqual(first.writes, second.writes)
        self.assertEqual(first.writes, [(VERSION_QUERY, True)])

    async def test_watch_tv_entry_restores_saved_opt_in(self):
        action = {"kind": "script", "target": "script.entry_fixture"}
        remote, _, _, _ = await self.make_remote(STOCK_HANDHELD_MODE, [], saved={
            "menu": SAMPLE_MENU, "revision": 4, "tv_entry_action": action,
        })
        self.assertEqual(remote.configuration()["tv_entry_action"], action)

    async def test_office_packets_run_only_the_bound_actions_and_keep_the_tv_profile(self):
        old = validate_menu(V1_SAMPLE)
        old["screens"]["controls"]["buttons"]["soft_1"]["effect"] = {"kind": "switch", "target": SWITCH}
        # The previous handheld menu had preview-only room screens and three real TV bindings.
        handheld = {"home": "activities", "screens": {
            "activities": {"title": "Activities"},
            "tv": {"title": "Watch TV", "buttons": {
                "soft_1": {"label": "Input", "effect": {"kind": "switch", "target": SWITCH}},
                **{key: {"effect": {"kind": "script", "target": f"script.test_tv_{key}"}}
                   for key in ("volume_up", "volume_down", "mute")},
            }},
            "room": {"title": "Room controls"},
            "lights": {"title": "Lights"},
            "blinds": {"title": "Blinds"},
        }}
        saved = {"menu": SAMPLE_MENU, "revision": 4, "stock_menus": {
            STOCK_HANDHELD_MODE: handheld, STOCK_V1_MODE: old,
        }}
        client = StockGatt()
        remote, _, _, switch_states = await self.make_remote(
            STOCK_HANDHELD_MODE, [client], saved=saved, mqtt_enabled=True,
        )
        draft = deepcopy(remote.editor_menu)
        config = remote.configuration()
        self.assertFalse(config["mqtt_enabled"])
        self.assertEqual(config["stock_actions"]["blinds"]["soft_3"], ("stop_cover", "script"))
        for key, binding in handheld["screens"]["tv"]["buttons"].items():
            self.assertEqual(draft["screens"]["tv"]["buttons"][key], binding)

        cases = (
            (5, "lights", 1, "toggle", "switch", SWITCH, "toggle"),
            (6, "blinds", 1, "open", "open_cover", "cover.test_blind", "open_cover"),
            (6, "blinds", 2, "close", "close_cover", "cover.test_blind", "close_cover"),
            (6, "blinds", 3, "stop", "stop_cover", "cover.test_blind", "stop_cover"),
            (7, "curtains", 1, "open", "open_cover", "cover.test_curtains", "open_cover"),
            (7, "curtains", 2, "close", "close_cover", "cover.test_curtains", "close_cover"),
            (8, "fan", 1, "toggle", "fan", "fan.test_office", "toggle"),
        )
        calls, events = [], []

        @callback
        def record(call):
            calls.append((call.domain, call.service, call.data["entity_id"]))

        @callback
        def observe(event):
            events.append((event.data["screen_id"], event.data["button_id"], event.data["control_id"]))

        remote.hass.bus.async_listen("ununiversal_remote_input", observe)
        for screen, name, control, _, kind, entity, service in cases:
            domain = entity.split(".")[0]
            draft["screens"][name]["buttons"][f"soft_{control}"]["effect"] = {"kind": kind, "target": entity}
            self.assertIsNone(decode_stock_event(V1_PREFIX + pack("<BBI", screen, control, 1), STOCK_V1_MODE))
            if domain != "switch":
                remote.hass.states.async_set(entity, "on")
                remote.hass.services.async_register(domain, service, record)

        await self.wait_active(remote, client)
        await remote.save(draft, 4)
        await self.wait_active(remote, client)
        persisted = remote.store.async_save.call_args.args[0]
        self.assertEqual(persisted["stock_menus"][STOCK_V1_MODE], old)
        self.assertEqual(persisted["stock_menus"][STOCK_HANDHELD_MODE], draft)
        for screen, _, control, *_ in cases:
            press = V1_PREFIX + pack("<BBI", screen, control, 0x12345678)
            client.send(press)
            client.send(press)
        client.send(V1_PREFIX + pack("<BBI", 7, 3, 0x12345679))  # Unbound optional Stop.
        for screen, control in ((4, 1), (5, 2), (5, 3), (5, 4), (6, 4), (6, 11), (6, 12),
                                (7, 4), (8, 2), (8, 3), (8, 4), (9, 1)):
            client.send(V1_PREFIX + pack("<BBI", screen, control, 0x12345678))
        await self.drain(remote)
        await remote.hass.async_block_till_done()
        self.assertEqual(switch_states, ["on"])
        self.assertEqual(calls, [(entity.split(".")[0], service, entity)
                                 for *_, entity, service in cases if entity != SWITCH])
        self.assertEqual(events, [(name, semantic, control) for _, name, control, semantic, *_ in cases]
                         + [("curtains", "stop", 3)])
        self.assertEqual(client.writes, [(VERSION_QUERY, True)])

    def test_office_bindings_reject_wrong_action_domains_and_local_keys(self):
        for screen, key, kind, target in (
            ("lights", "soft_1", "fan", "fan.test"),
            ("blinds", "soft_1", "close_cover", "cover.test"),
            ("blinds", "soft_3", "stop_cover", "switch.test"),
            ("curtains", "soft_4", "open_cover", "cover.test"),
            ("tv", "volume_up", "open_cover", "cover.test"),
        ):
            with self.subTest(screen=screen, key=key, action=kind):
                draft = validate_menu(HANDHELD_SAMPLE)
                draft["screens"][screen]["buttons"].setdefault(key, {})["effect"] = {"kind": kind, "target": target}
                with self.assertRaises(ValueError):
                    stock_menu(draft, STOCK_HANDHELD_MODE)

    async def test_association_requires_both_address_and_manufacturer_prefix(self):
        remote, radio, _, _ = await self.make_remote(STOCK_MODE, [])
        for address, identifier in [
            (ADDRESS, bytes(6)), ("11:22:33:44:55:66", MANUFACTURER_ID),
        ]:
            radio.async_last_service_info.return_value = SimpleNamespace(
                address=address, manufacturer_data={MANUFACTURER: identifier},
            )
            radio.async_ble_device_from_address.reset_mock()
            self.assertIsNone(remote.ble._find_device())
            radio.async_ble_device_from_address.assert_not_called()

    def test_stock_menu_enforces_milestone_capabilities(self):
        marker = deepcopy(STOCK_SAMPLE)
        marker["screens"]["home"]["buttons"]["soft_1"]["label"] = "Rename"
        with self.assertRaisesRegex(ValueError, "fixed"):
            stock_menu(marker, STOCK_MODE)
        draft = deepcopy(V1_SAMPLE)
        draft["screens"]["home"]["buttons"]["soft_1"]["effect"] = {"kind": "switch", "target": SWITCH}
        with self.assertRaisesRegex(ValueError, "supported"):
            stock_menu(draft, STOCK_V1_MODE)
        draft["screens"]["controls"]["buttons"]["soft_1"] = {
            "label": "Earlier caption", "effect": {"kind": "switch", "target": SWITCH},
        }
        restored = stock_menu(draft, STOCK_V1_MODE, restore=True)
        self.assertNotIn("effect", restored["screens"]["home"]["buttons"]["soft_1"])
        self.assertEqual(restored["screens"]["controls"]["buttons"]["soft_1"], {
            "label": "Action", "effect": {"kind": "switch", "target": SWITCH},
        })
        self.assertIsNone(decode_stock_event(A_PRESSED, STOCK_V1_MODE))
        self.assertIsNone(decode_stock_event(V1_PREFIX + pack("<BBI", 2, 1, 0), STOCK_MODE))

    def test_restore_matches_dsp_captions_and_keeps_saved_bindings(self):
        previous = {
            "home": "home",
            "screens": {
                "home": {"title": "Home", "buttons": {
                    "soft_1": {"label": "Controls", "next": "controls"},
                    "up": {"effect": {"kind": "switch", "target": SWITCH}},
                }},
                "controls": {"title": "Controls", "buttons": {
                    "soft_1": {"label": "Lights", "effect": {"kind": "switch", "target": SWITCH}},
                    "soft_2": {"label": "B"},
                    "soft_3": {"label": "C"},
                    "soft_4": {"label": "Home", "next": "home"},
                }},
            },
        }
        restored = stock_menu(previous, STOCK_V1_MODE, restore=True)
        home = restored["screens"]["home"]["buttons"]
        controls = restored["screens"]["controls"]["buttons"]
        self.assertEqual([home[f"soft_{i}"]["label"] for i in range(1, 5)], ["Controls", "–", "–", "–"])
        self.assertEqual([controls[f"soft_{i}"]["label"] for i in range(1, 5)], ["Action", "–", "–", "Back"])
        self.assertEqual(home["soft_1"]["next"], "controls")
        self.assertEqual(controls["soft_4"]["next"], "home")
        self.assertEqual(controls["soft_1"]["effect"], previous["screens"]["controls"]["buttons"]["soft_1"]["effect"])
        self.assertEqual(home["up"], previous["screens"]["home"]["buttons"]["up"])
        self.assertEqual(stock_menu(restored, STOCK_V1_MODE), restored)
