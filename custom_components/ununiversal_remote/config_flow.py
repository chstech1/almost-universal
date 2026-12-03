"""Set up a logical remote and its optional Bluetooth address."""

import re

from homeassistant.config_entries import ConfigFlow, OptionsFlowWithReload
from homeassistant.helpers import selector
import voluptuous as vol

from .menu import DOMAIN, IDENTIFIER
from .stock import MANUFACTURER, STOCK_HANDHELD_MODE, URM1_MODE

BLE_ADDRESS = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}|[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}")
MANUFACTURER_ID = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}|[0-9A-F]{12}")


class RemoteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure the remote from Devices & services."""

    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry):
        return RemoteOptions()

    async def async_step_user(self, user_input=None):
        """Add the integration and use its configured remote ID."""
        errors = {}
        if user_input is not None:
            remote_id = user_input["remote_id"].strip()
            if IDENTIFIER.fullmatch(remote_id):
                self._async_abort_entries_match({"remote_id": remote_id})
                data = {"remote_id": remote_id, "ble_mode": STOCK_HANDHELD_MODE}
                if target := user_input.get("switch_entity"):
                    data["switch_entity"] = target
                return self.async_create_entry(
                    title=remote_id.replace("_", " ").title(), data=data,
                )
            errors["remote_id"] = "invalid_remote_id"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required("remote_id", default="living_room"): str,
                vol.Optional("switch_entity"): selector.EntitySelector({"domain": "switch"}),
            }),
            errors=errors,
        )


class RemoteOptions(OptionsFlowWithReload):
    """Enable Bluetooth on an existing remote while keeping its stored menus."""

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            address = user_input.get("ble_address", "").strip().upper()
            mode = user_input.get("ble_mode", STOCK_HANDHELD_MODE)
            manufacturer = user_input.get("stock_manufacturer_id", "").strip().upper()
            if mode not in (STOCK_HANDHELD_MODE, URM1_MODE):
                errors["ble_mode"] = "unsupported_profile"
            elif mode == STOCK_HANDHELD_MODE:
                if (address or manufacturer) and not BLE_ADDRESS.fullmatch(address):
                    errors["ble_address"] = "invalid_address"
                if (address or manufacturer) and not MANUFACTURER_ID.fullmatch(manufacturer):
                    errors["stock_manufacturer_id"] = "invalid_manufacturer_id"
            if address and any(
                entry.entry_id != self.config_entry.entry_id and
                (entry.options.get("ble_address", entry.data.get("ble_address")) or "").upper() == address
                for entry in self.hass.config_entries.async_entries(DOMAIN)
            ):
                errors["ble_address"] = "address_in_use"
            if not errors:
                return self.async_create_entry(data={
                    **self.config_entry.options,
                    "ble_mode": mode,
                    "ble_address": address if mode == STOCK_HANDHELD_MODE else "",
                    "stock_manufacturer_id": manufacturer.replace(":", "") if mode == STOCK_HANDHELD_MODE else "",
                    "mqtt_enabled": mode == URM1_MODE and user_input.get("mqtt_enabled", True),
                })
        options = {**self.config_entry.options, **(user_input or {})}
        data = self.config_entry.data
        mode = options.get("ble_mode", data.get("ble_mode", URM1_MODE))
        if mode not in (STOCK_HANDHELD_MODE, URM1_MODE):
            mode = STOCK_HANDHELD_MODE
            errors.setdefault("ble_mode", "unsupported_profile")
        selected = options.get("ble_address", data.get("ble_address", ""))
        addresses = {"": "No Bluetooth device"}
        if "bluetooth" in self.hass.config.components:
            from homeassistant.components import bluetooth

            for device in bluetooth.async_discovered_service_info(self.hass, connectable=True):
                if len(device.manufacturer_data.get(MANUFACTURER, b"")) >= 6:
                    addresses[device.address] = f"{device.name or 'SwitchBot'} · {device.address}"
        if selected:
            addresses.setdefault(selected, selected)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Optional("ble_mode", default=mode): selector.SelectSelector({
                    "options": [
                        {"value": STOCK_HANDHELD_MODE, "label": "Stock ARM v4.8 · Almost Universal handheld"},
                        {"value": URM1_MODE, "label": "MQTT simulator · no Bluetooth"},
                    ],
                    "mode": "dropdown",
                }),
                vol.Optional("ble_address", default=selected): selector.SelectSelector({
                    "options": [{"label": label, "value": address} for address, label in addresses.items()],
                    "custom_value": True,
                    "mode": "dropdown",
                }),
                vol.Optional("stock_manufacturer_id", default=options.get("stock_manufacturer_id", "")): str,
                vol.Optional("mqtt_enabled", default=mode == URM1_MODE and options.get("mqtt_enabled", True)): bool,
            }),
            errors=errors,
        )
