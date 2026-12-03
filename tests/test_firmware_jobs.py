"""Exercise the Home Assistant firmware queue and recovery gates without a radio."""

import asyncio
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from zipfile import ZipFile

from homeassistant.core import Context, HomeAssistant

from custom_components.ununiversal_remote import firmware_jobs, firmware_transfer
from custom_components.ununiversal_remote.ota_protocol import (
    MANUFACTURER, NORMAL_NOTIFY, NORMAL_SERVICES, NORMAL_WRITE, RECEIVE, SEND, SERVICE,
    SWITCHBOT_SERVICE_DATA, OtaError, firmware_crc,
)
from custom_components.ununiversal_remote.remote import Remote
from custom_components.ununiversal_remote.stock import STOCK_HANDHELD_MODE, VERSION_QUERY, StockRemote
from test_stock_ble import ADDRESS, MANUFACTURER_ID, authored_draft

RECOVERY = "AA:BB:CC:DD:EE:00"


class TestFirmwareJobs(unittest.IsolatedAsyncioTestCase):
    async def test_build_only_exposes_wire_slots_and_stale_draft_cannot_deploy(self):
        with TemporaryDirectory() as directory:
            hass = HomeAssistant(directory)
            entry = SimpleNamespace(entry_id="test", data={"remote_id": "test"},
                                    options={"ble_mode": STOCK_HANDHELD_MODE, "ble_address": ADDRESS})
            tasks = []

            def start_task(_, coro, name):
                tasks.append(asyncio.create_task(coro, name=name))

            entry.async_create_background_task = start_task
            remote = Remote(hass, entry)
            ble = remote.ble = StockRemote(hass, entry, ADDRESS, None, MANUFACTURER_ID)
            ble.stop = AsyncMock()
            ble.start = Mock()
            ble.bluetooth = object()
            await remote.drafts.save(authored_draft(), 0)
            share = Path(directory) / "share"
            share.mkdir()
            (share / "worker-v2").touch()
            stock = share / "stock.zip"
            with ZipFile(stock, "w") as package:
                package.writestr("DSP.bin", b"stock fixture")
            context = Context(user_id="fixture")
            patch_stock = patch.object(firmware_jobs, "STOCK_V48_SHA256", sha256(stock.read_bytes()).hexdigest())
            upload = AsyncMock(return_value=True)
            with (patch.object(firmware_jobs, "SHARE", share), patch_stock,
                  patch.object(firmware_jobs, "deploy_dsp", upload),
                  patch.object(firmware_jobs, "firmware_proxies", return_value={"proxy": "Basement"}),
                  patch.object(firmware_jobs, "proxy_name", return_value="Basement"),
                  patch.object(firmware_jobs, "check_proxy", AsyncMock(return_value="Normal status verified")) as check):
                jobs = remote.firmware
                self.assertEqual((await jobs.handle("build", {"revision": 1}, context))["status"], "queued")
                folder = next((share / "jobs").iterdir())
                self.assertNotIn(b"switch.fixture", (folder / "layout.json").read_bytes())
                self.assertEqual(set(json.loads((folder / "pin.json").read_bytes())), {"tag", "layout_sha256", "slots"})
                dsp = bytes(458_540)
                result_file = folder / "firmware.zip"
                with ZipFile(result_file, "w") as package:
                    package.writestr("DSP.bin", dsp)
                (folder / "result.json").write_text(json.dumps({
                    "status": "ready", "sha256": sha256(result_file.read_bytes()).hexdigest(),
                    "dsp_sha256": sha256(dsp).hexdigest(),
                    **{field: json.loads((folder / "pin.json").read_bytes())[field]
                       for field in ("layout_sha256", "tag")},
                }))
                header = {"revision": 1, "recovery_address": RECOVERY}
                with self.assertRaisesRegex(ValueError, "Confirm"):
                    await jobs.handle("deploy", header, context)
                header["proxy_source"] = "proxy"
                self.assertEqual((await jobs.handle("check_proxy", header, context))["proxy_check"],
                                 "Normal status verified")
                self.assertNotIn("deployment", jobs.job)
                check.assert_awaited_once_with(hass, ADDRESS, RECOVERY, MANUFACTURER_ID, "proxy")
                self.assertEqual((await jobs.handle("deploy", {**header, "confirmed": True}, context))["status"], "deploying")
                with self.assertRaisesRegex(ValueError, "current Bluetooth deployment"):
                    await jobs.handle("deploy", {**header, "confirmed": True}, context)
                await tasks[0]
                upload.assert_awaited_once()
                self.assertEqual(upload.await_args.args[-1], "proxy")
                self.assertEqual(ble.stop.await_count, 2)
                self.assertEqual(ble.start.call_count, 2)
                self.assertEqual((await jobs.handle("status", {}, context))["deployment"], "returned")
                self.assertIn("Basement", (await jobs.handle("status", {}, context))["deployment_detail"])
                await remote.drafts.save(authored_draft(), 1)
                self.assertEqual((await jobs.handle("status", {}, context))["status"], "stale")
                with self.assertRaisesRegex(ValueError, "current saved draft"):
                    await jobs.handle("deploy", {**header, "confirmed": True}, context)
                remote.handheld_actions = AsyncMock()
                ble.is_active = Mock(return_value=True)
                started = await jobs.handle("update", {"revision": 2, "proxy_source": "proxy"}, context)
                self.assertEqual(started["status"], "deploying")
                with self.assertRaisesRegex(ValueError, "current Bluetooth deployment"):
                    await jobs.handle("update", {"revision": 2}, context)
                folder = share / "jobs" / jobs.job["id"]
                result_file = folder / "firmware.zip"
                with ZipFile(result_file, "w") as package:
                    package.writestr("DSP.bin", dsp)
                (folder / "result.json").write_text(json.dumps({
                    "status": "ready", "sha256": sha256(result_file.read_bytes()).hexdigest(),
                    "dsp_sha256": sha256(dsp).hexdigest(),
                    **{field: json.loads((folder / "pin.json").read_bytes())[field]
                       for field in ("layout_sha256", "tag")},
                }))
                await tasks[1]
                self.assertEqual(upload.await_args.args[2], firmware_transfer.recovery_address(ADDRESS))
                self.assertEqual(jobs.job["deployment"], "returned")
                remote.handheld_actions.assert_awaited_once_with(
                    "enable", context, jobs.job["pin"], firmware_update=True, installed=await remote.drafts.load())
                status = await jobs.handle("status", {}, context)
                self.assertEqual((status["installed_revision"], status["rollback_revision"]), (2, 1))
                await remote.drafts.save(authored_draft(), 2)
                await jobs.handle("set_proxy", {"proxy_source": "proxy"}, context)
                self.assertEqual((await jobs.handle("rollback", {}, context))["status"], "deploying")
                await tasks[2]
                status = await jobs.handle("status", {}, context)
                self.assertEqual((status["installed_revision"], status["rollback_revision"], status["revision"]),
                                 (1, 2, 3))
                self.assertEqual(status["history"][0]["operation"], "rollback")
                self.assertEqual(upload.await_args.args[-1], "proxy")
                self.assertEqual(remote.handheld_actions.await_args.kwargs["installed"]["revision"], 1)


class TestFirmwareTransition(unittest.IsolatedAsyncioTestCase):
    def test_stock_recovery_address_increments_only_the_last_octet(self):
        self.assertEqual(firmware_transfer.recovery_address("02:11:22:33:44:7B"), "02:11:22:33:44:7C")
        self.assertEqual(firmware_transfer.recovery_address("aa:bb:cc:dd:ee:ff"), "AA:BB:CC:DD:EE:00")

    def advertisement(self, address, source, recovery=False, manufacturer=MANUFACTURER_ID):
        return SimpleNamespace(
            address=address, source=source, rssi=-42, connectable=True, name="WoRws_D" if recovery else "remote",
            service_data={} if recovery else {SWITCHBOT_SERVICE_DATA[0]: b"\x07\x00\x00"},
            manufacturer_data={} if manufacturer is None else {MANUFACTURER: manufacturer},
        )

    def test_preexisting_recovery_stops_handoff(self):
        watch = firmware_transfer.Transition(ADDRESS, RECOVERY, MANUFACTURER_ID)
        watch.observe(self.advertisement(RECOVERY, "hci0", True))
        with self.assertRaisesRegex(OtaError, "before the app handoff"):
            watch.check()

    def test_recovery_requires_clean_close_and_matching_scanner(self):
        watch = firmware_transfer.Transition(ADDRESS, RECOVERY, MANUFACTURER_ID)
        watch.observe(self.advertisement(ADDRESS, "hci0"))
        watch.source = watch.normal_seen.source
        recovery = self.advertisement(RECOVERY, "hci0", True, None)
        watch.acknowledged = True
        watch.observe(recovery)
        self.assertIsNone(watch.recovery_seen)
        watch.closed = True
        watch.observe(self.advertisement(RECOVERY, "hci1", True, None))
        self.assertIsNone(watch.recovery_seen)
        watch.observe(recovery)
        self.assertIs(watch.recovery_seen, recovery)
        watch.observe(self.advertisement(ADDRESS, "hci0"))
        with self.assertRaisesRegex(OtaError, "left recovery"):
            watch.check()

    async def test_proxy_connector_uses_its_bound_backend_or_fails_without_fallback(self):
        class EspBackend:
            __module__ = "bleak_esphome.backend.client"

        connector = SimpleNamespace(client=partial(EspBackend, client_data="proxy session"), can_connect=Mock(return_value=True))
        scanner = SimpleNamespace(source="proxy", name="Basement", connector=connector, connectable=True)
        info = SimpleNamespace(source="proxy", device=SimpleNamespace(details={"source": "proxy"}))
        client = SimpleNamespace(connect=AsyncMock())
        disconnected = Mock()
        with (patch.object(firmware_transfer.bluetooth, "async_scanner_by_source", return_value=scanner),
              patch.object(firmware_transfer, "ORIGINAL_BLEAK_CLIENT", return_value=client) as create,
              patch.object(firmware_transfer, "establish_connection", AsyncMock()) as automatic):
            self.assertIs(await firmware_transfer._connect(None, info, disconnected, "proxy"), client)
            create.assert_called_once_with(info.device, disconnected_callback=disconnected, backend=EspBackend,
                                           timeout=15, client_data="proxy session")
            client.connect.assert_awaited_once()
            connector.can_connect.return_value = False
            with self.assertRaisesRegex(OtaError, "connection slot"):
                await firmware_transfer._connect(None, info, disconnected, "proxy")
            info.device.details["source"] = "hci0"
            with self.assertRaisesRegex(OtaError, "not seen"):
                await firmware_transfer._connect(None, info, disconnected, "proxy")
            create.assert_called_once()
            automatic.assert_not_awaited()

    async def test_normal_handoff_programs_only_dsp_then_observes_return(self):
        listeners, transfers = {}, []
        normal_writes = []
        dsp = bytes(range(256)) * (458_540 // 256) + bytes(458_540 % 256)
        events = asyncio.get_running_loop()

        def register(_, callback, address):
            listeners[address] = callback
            if address == ADDRESS:
                events.call_soon(callback, self.advertisement(address, "hci0"))
                events.call_soon(callback, self.advertisement(address, "proxy"))
            return lambda: listeners.pop(address)

        async def connect(_hass, info, disconnected, source):
            self.assertEqual(source, "proxy")
            self.assertEqual(info.source, source)
            normal = info.address == ADDRESS
            writer = SimpleNamespace(properties=["write" if normal else "write-without-response"],
                                     max_write_without_response_size=244)
            notifier = SimpleNamespace(properties=["notify"])
            ids = (NORMAL_WRITE, NORMAL_NOTIFY) if normal else (SEND, RECEIVE)
            service = SimpleNamespace(get_characteristic=dict(zip(ids, (writer, notifier), strict=True)).get)
            client = SimpleNamespace(is_connected=True, services=SimpleNamespace(
                get_service={(NORMAL_SERVICES[0] if normal else SERVICE): service}.get))
            notify = None
            handing_off = False
            stock_status = bytes.fromhex("01 00 00 00 28 30 01 01 00 32 32 0f 00 01 00 00 00 2f 2b 3c")

            async def start(_notifier, callback):
                nonlocal notify
                self.assertIs(_notifier, notifier)
                notify = callback
                if normal:
                    notify(notifier, stock_status)

            async def write(char, payload, *, response):
                nonlocal handing_off
                self.assertIs(char, writer)
                self.assertEqual(response, normal)
                if normal:
                    normal_writes.append(payload)
                    self.assertIn(payload, (VERSION_QUERY, firmware_transfer.HANDOFF))
                    if payload == VERSION_QUERY:
                        for _ in range(4):
                            notify(notifier, stock_status)
                    else:
                        handing_off = True
                        notify(notifier, stock_status)
                        notify(notifier, firmware_transfer.HANDOFF_ACK)
                        notify(notifier, firmware_transfer.HANDOFF_ACK)
                    return
                else:
                    transfers.append(payload)
                    opcode = payload[0]
                    reply = bytes((0, opcode, 4, 0))
                    if opcode in (12, 14, 16):
                        reply += bytes(4) if opcode == 12 else payload[3:7]
                notify(notifier, reply)

            async def disconnect():
                client.is_connected = False
                disconnected(client)
                if normal and not handing_off:
                    return
                address = RECOVERY if normal else ADDRESS
                events.call_soon(listeners[address], self.advertisement(address, "hci0", normal))
                events.call_soon(listeners[address], self.advertisement(address, "proxy", normal))

            client.start_notify = start
            client.write_gatt_char = write
            client.disconnect = disconnect
            return client

        with (patch.object(firmware_transfer.bluetooth, "async_register_advertisement_callback", register),
              patch.object(firmware_transfer.bluetooth, "async_register_callback", return_value=lambda: None),
              patch.object(firmware_transfer.bluetooth, "async_request_active_scan", AsyncMock()) as sweep,
              patch.object(firmware_transfer, "proxy_name", return_value="Basement"),
              patch.object(firmware_transfer, "_connect", connect)):
            checked = await firmware_transfer.check_proxy(None, ADDRESS, RECOVERY, MANUFACTURER_ID, "proxy")
            self.assertIn("stock v4.8 at -42 dBm", checked)
            self.assertEqual(normal_writes, [VERSION_QUERY])
            self.assertFalse(transfers)
            returned = await firmware_transfer.deploy_dsp(None, ADDRESS, RECOVERY, MANUFACTURER_ID, dsp, Mock(), "proxy")
        self.assertTrue(returned)
        self.assertGreaterEqual(sweep.await_count, 3)
        self.assertEqual(normal_writes, [VERSION_QUERY, VERSION_QUERY, firmware_transfer.HANDOFF, VERSION_QUERY])
        self.assertEqual({packet[0] for packet in transfers}, {11, 12, 14, 16, 20})
        self.assertEqual([unpack_from("<I", packet, 3)[0] for packet in transfers if packet[0] == 14],
                         list(range(0, 112 * 4096, 4096)))
        self.assertEqual(b"".join(packet[9:] for packet in transfers if packet[0] == 16), dsp)
        self.assertEqual(transfers[-1], pack("<BHII", 20, 10, len(dsp), firmware_crc(dsp)))
        self.assertFalse(listeners)
