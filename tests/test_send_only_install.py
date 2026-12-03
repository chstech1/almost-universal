"""Check the send-only manual install shape and config flows against Home Assistant."""

from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from awesomeversion import AwesomeVersion
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant import loader

import custom_components.ununiversal_remote as integration
from custom_components.ununiversal_remote.config_flow import RemoteConfigFlow, RemoteOptions
from custom_components.ununiversal_remote.menu import DOMAIN
from custom_components.ununiversal_remote.menu_draft import DEFAULT_DRAFT
from custom_components.ununiversal_remote.remote import Remote
from custom_components.ununiversal_remote.stock import STOCK_HANDHELD_MODE, STOCK_V1_MODE


class TestSendOnlyInstall(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.hass = HomeAssistant(temp.name)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        await self.hass.config_entries.async_initialize()
        loader.async_setup(self.hass)

    async def test_manual_install_manifest_and_clean_user_setup(self):
        config = Path(self.hass.config.config_dir)
        source = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
        shutil.copytree(source, config / "custom_components" / DOMAIN,
                        ignore=shutil.ignore_patterns("__pycache__"))
        found = await loader.async_get_integration(self.hass, DOMAIN)
        version = found.version
        self.assertEqual(str(version), "0.1.21")
        self.assertGreater(version, AwesomeVersion("0.1.20"))
        component = await found.async_get_component()
        self.assertTrue(callable(component.async_setup_entry))

        flow = RemoteConfigFlow()
        flow.hass, flow.context = self.hass, {"source": "user"}
        self.assertEqual((await flow.async_step_user())["type"], FlowResultType.FORM)
        result = await flow.async_step_user({"remote_id": "fixture"})
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"]["ble_mode"], STOCK_HANDHELD_MODE)

    async def test_two_remotes_keep_independent_drafts_and_share_the_sidebar(self):
        entries = [
            SimpleNamespace(entry_id=name, data={"remote_id": name}, options={"ble_mode": STOCK_HANDHELD_MODE},
                            async_create_background_task=lambda hass, coro, task_name:
                            hass.async_create_background_task(coro, task_name))
            for name in ("living_room", "bedroom")
        ]
        with (patch.object(integration.panel_custom, "async_register_panel", AsyncMock()) as register,
              patch.object(integration.frontend, "async_remove_panel") as remove):
            for entry in entries:
                self.assertTrue(await integration.async_setup_entry(self.hass, entry))
            register.assert_awaited_once()
            first, second = entries
            await first.runtime_data.drafts.save(DEFAULT_DRAFT, 0)
            self.assertEqual((await second.runtime_data.drafts.load())["revision"], 0)
            self.assertIsNone(integration._find_remote(self.hass, None))
            self.assertIs(integration._find_remote(self.hass, "bedroom"), second.runtime_data)
            self.assertTrue(await integration.async_unload_entry(self.hass, first))
            remove.assert_not_called()
            self.assertIs(integration._find_remote(self.hass, None), second.runtime_data)
            self.assertTrue(await integration.async_unload_entry(self.hass, second))
            remove.assert_called_once()

    async def test_configure_stock_identity_and_restore_legacy_options(self):
        flow = RemoteOptions()
        flow.hass, flow.context = self.hass, {}
        entry = SimpleNamespace(options={"ble_mode": STOCK_V1_MODE, "mqtt_enabled": False},
                                data={"remote_id": "fixture", "ble_address": "AA:BB:CC:DD:EE:FF"})
        with patch.object(RemoteOptions, "config_entry", entry):
            form = await flow.async_step_init()
            self.assertEqual(form["errors"], {"ble_mode": "unsupported_profile"})
            data = {"ble_mode": STOCK_HANDHELD_MODE, "ble_address": "aa:bb:cc:dd:ee:ff"}
            error = await flow.async_step_init(data)
            self.assertEqual(error["errors"], {"stock_manufacturer_id": "invalid_manufacturer_id"})
            result = await flow.async_step_init({**data, "stock_manufacturer_id": "00:11:22:33:44:55",
                                                 "mqtt_enabled": True})
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"], {"ble_mode": STOCK_HANDHELD_MODE, "ble_address": "AA:BB:CC:DD:EE:FF",
                                          "stock_manufacturer_id": "001122334455", "mqtt_enabled": False})

    async def test_clean_builder_start_without_transport_services(self):
        entry = SimpleNamespace(entry_id="send_only_fixture", data={"remote_id": "fixture", "ble_mode": STOCK_HANDHELD_MODE},
                                options={})
        entry.async_create_background_task = lambda hass, coro, name: hass.async_create_background_task(coro, name)
        remote = Remote(self.hass, entry)
        with patch.object(remote, "_start_bluetooth", AsyncMock()) as start:
            await remote.start()
            self.addAsyncCleanup(remote.stop)
            start.assert_not_awaited()
        self.assertFalse(remote.mqtt_enabled)
        self.assertEqual((await remote.drafts.load())["revision"], 0)
        self.assertEqual(remote.configuration()["ble_mode"], STOCK_HANDHELD_MODE)
