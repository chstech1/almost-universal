"""Connect a configured handheld through Home Assistant's Bluetooth adapters."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass
import logging

from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.core import callback

from .protocol import MenuPackage

LOGGER = logging.getLogger(__name__)


@dataclass(eq=False, frozen=True)
class ActiveMenu:
    """One verified activation on one connection."""

    package: MenuPackage


async def _disconnect(client):
    with suppress(BleakError, TimeoutError, OSError):
        async with asyncio.timeout(5):
            await client.disconnect()


class BleRemote:
    """Own the GATT connection and drop input from unverified activations."""

    def __init__(self, hass, entry, address, on_event):
        self.hass = hass
        self.entry = entry
        self.address = address
        self.on_event = on_event
        self.package = None
        self.client = None
        self.active = None
        self.wake = asyncio.Event()
        self.events = asyncio.Queue(maxsize=128)

    def start(self, bluetooth):
        """Observe advertisements on Home Assistant's connectable adapters."""
        self.bluetooth = bluetooth
        self.unsubscribe = bluetooth.async_register_callback(
            self.hass, self._advertised,
            self._matcher(),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        self.tasks = [
            self.entry.async_create_background_task(self.hass, self._run(), "remote BLE connection"),
            self.entry.async_create_background_task(self.hass, self._dispatch_events(), "remote BLE events"),
        ]

    def _matcher(self):
        return {"address": self.address, "connectable": True}

    def _find_device(self):
        return self.bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )

    async def stop(self):
        """Disarm and disconnect on integration unload."""
        self.active = None
        self.unsubscribe()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    @callback
    def _advertised(self, service_info, change):
        if self.client is None:
            self.wake.set()

    def set_package(self, package):
        """Disarm synchronously before making a new menu available to BLE."""
        self.active = None
        self.package = package
        self.wake.set()

    def is_active(self, activation):
        return (activation is not None and activation is self.active
                and self.client is not None and self.client.is_connected)

    def _disconnected(self, client):
        if self.client is client:
            self.active = None
            self.client = None
            self.wake.set()

    def _notification(self, client, payload, *, received_at=None):
        if self.client is client and (activation := self.active) is not None and not self.events.full():
            self.events.put_nowait((activation, bytes(payload), received_at))

    async def _dispatch_events(self):
        while True:
            activation, payload, received_at = await self.events.get()
            try:
                if self.is_active(activation):
                    if received_at is None:
                        await self.on_event(activation, payload)
                    else:
                        await self.on_event(activation, payload, received_at=received_at)
            finally:
                self.events.task_done()

    async def _run(self):
        while True:
            self.wake.clear()
            device = self._find_device() if self.package is not None else None
            if device is None:
                await self.wake.wait()
                continue
            client = None
            try:
                client = await establish_connection(
                    BleakClientWithServiceCache, device, self.address,
                    disconnected_callback=self._disconnected, max_attempts=2,
                    services=self.services,
                )
                self.client = client
                await self._session(client)
            except (BleakError, TimeoutError, OSError, ValueError) as error:
                LOGGER.debug("Handheld %s connection failed: %s", self.address, error)
            finally:
                self.active = None
                self.client = None
                if client is not None and client.is_connected:
                    disconnect = asyncio.create_task(_disconnect(client))
                    try:
                        await asyncio.shield(disconnect)
                    except asyncio.CancelledError:
                        # A reload must not abandon an already-started teardown.
                        await disconnect
                        raise
            await asyncio.sleep(2)
