"""Hand off a supervised v4.8 handheld to its stock DSP updater."""

import asyncio
from contextlib import contextmanager
from functools import partial

from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from habluetooth.usage import ORIGINAL_BLEAK_CLIENT
from homeassistant.components import bluetooth
from homeassistant.core import callback

from .ota_protocol import (
    COMMAND_TIMEOUT, MANUFACTURER, NORMAL_NOTIFY, NORMAL_SERVICES, NORMAL_WRITE, RECOVERY_NAME,
    CheckedOtaLink, OtaError, is_normal_remote, transfer_component,
)
from .stock import VERSION_QUERY

HANDOFF = b"\x57\x00\x00\x00\x04"
HANDOFF_ACK = b"\x01\x00\x00\x00\x05"
RETURN_TIMEOUT = 180


def recovery_address(normal):
    """Derive the v4.8 updater address: increment the last octet without carry."""
    prefix, octet = normal.rsplit(":", 1)
    return f"{prefix.upper()}:{(int(octet, 16) + 1) & 0xFF:02X}"


def _proxy_connector(scanner):
    connector = scanner.connector if scanner and scanner.connectable else None
    # ESPHome registers a partial with its API session and scanner already bound.
    if connector and isinstance(connector.client, partial) and (
            connector.client.func.__module__ == "bleak_esphome.backend.client"):
        return connector
    return None


def firmware_proxies(hass):
    """List ESPHome scanners that support active connections."""
    return {scanner.source: scanner.name for scanner in bluetooth.async_current_scanners(hass)
            if _proxy_connector(scanner)}


def proxy_name(hass, source):
    scanner = bluetooth.async_scanner_by_source(hass, source)
    if not _proxy_connector(scanner):
        raise OtaError("The selected ESPHome Bluetooth proxy is offline or cannot connect. Select an active proxy.")
    return scanner.name


class Transition:
    """Accept only fresh advertisements from the selected transport identities."""

    def __init__(self, normal, recovery, manufacturer, proxy_source=None):
        if normal.casefold() == recovery.casefold():
            raise OtaError("The normal and recovery addresses must be different.")
        self.normal = normal.casefold()
        self.recovery = recovery.casefold()
        self.manufacturer = manufacturer
        self.recovery_manufacturers = {manufacturer, manufacturer[:5] + bytes(((manufacturer[5] + 1) % 256,))}
        self.normal_seen = None
        self.recovery_seen = None
        self.source = proxy_source
        self.acknowledged = False
        self.closed = False
        self.returning = False
        self.error = None
        self.changed = asyncio.Event()

    @callback
    def observe(self, info):
        if not info.connectable or self.error:
            return
        address = info.address.casefold()
        payload = info.manufacturer_data.get(MANUFACTURER)
        observed = (payload or b"")[:6]
        is_recovery = info.name == RECOVERY_NAME
        if self.source is not None and info.source != self.source:
            return
        if address == self.normal:
            if is_recovery or (observed and not self.manufacturer.startswith(observed)):
                self.error = "The normal address advertised a conflicting handset identity."
            elif observed == self.manufacturer and is_normal_remote(info):
                if self.recovery_seen and not self.returning:
                    self.error = "The handset left recovery before or during the transfer."
                elif (self.normal_seen is None or info.source == self.normal_seen.source
                      or info.rssi > self.normal_seen.rssi):
                    self.normal_seen = info
        elif address == self.recovery:
            if self.returning:
                if is_recovery and (payload is None or observed in self.recovery_manufacturers):
                    self.normal_seen = None
            elif not self.acknowledged:
                self.error = "Recovery was visible before the app handoff. Return to the normal menu first."
            elif not is_recovery or is_normal_remote(info) or (
                    payload is not None and observed not in self.recovery_manufacturers):
                self.error = "The recovery address advertised a conflicting handset identity."
            elif self.closed:
                self.recovery_seen = info
        self.changed.set()

    def check(self):
        if self.error:
            raise OtaError(self.error)

    async def wait_for(self, attribute, timeout, message):
        try:
            async with asyncio.timeout(timeout):
                while getattr(self, attribute) is None and not self.error:
                    self.changed.clear()
                    await self.changed.wait()
        except TimeoutError as error:
            raise OtaError(message) from error
        self.check()
        return getattr(self, attribute)


async def _connect(hass, info, disconnected, proxy_source):
    if not proxy_source:
        return await establish_connection(BleakClientWithServiceCache, info.device, info.address,
                                          disconnected_callback=disconnected, max_attempts=1)
    scanner = bluetooth.async_scanner_by_source(hass, proxy_source)
    connector = _proxy_connector(scanner)
    details = info.device.details
    if (not connector or info.source != proxy_source
            or not isinstance(details, dict) or details.get("source") != proxy_source):
        raise OtaError("The device was not seen by the selected ESPHome proxy.")
    if not connector.can_connect():
        raise OtaError(f"{scanner.name} has no available Bluetooth connection slot.")
    backend = connector.client
    # Home Assistant's patched BleakClient reselects the adapter on connect.
    # Pass the exact proxy backend and its session to Bleak's original client.
    client = ORIGINAL_BLEAK_CLIENT(info.device, disconnected_callback=disconnected,
                                  backend=backend.func, timeout=15, **backend.keywords)
    async with asyncio.timeout(20):
        await client.connect()
    return client


def _is_stock_status(reply):
    return (reply is not None and len(reply) == 20
            and reply[:4] == b"\x01\x00\x00\x00" and reply[5] == 48)


async def _normal_status(hass, info, watch, report, proxy_source, *, handoff, min_battery=20,
                         before_handoff=None):
    replies = asyncio.Queue()
    client = await _connect(hass, info, lambda _: replies.put_nowait(None), proxy_source)
    try:
        service = next((service for uuid in NORMAL_SERVICES
                        if (service := client.services.get_service(uuid))), None)
        writer = service.get_characteristic(NORMAL_WRITE) if service else None
        notifier = service.get_characteristic(NORMAL_NOTIFY) if service else None
        if not writer or not notifier or "notify" not in notifier.properties or not (
                {"write", "write-without-response"} & set(writer.properties)):
            raise OtaError("The stock normal-mode Bluetooth service is unavailable.")
        response = "write" in writer.properties
        async with asyncio.timeout(COMMAND_TIMEOUT):
            await client.start_notify(notifier, lambda _, data: replies.put_nowait(bytes(data)))
            watch.check()
            # BlueZ can replay stock status on subscription. Require a reply to our own query.
            if any(not _is_stock_status(replies.get_nowait()) for _ in range(replies.qsize())):
                raise OtaError("An unexpected notification arrived before the stock status query.")
            await client.write_gatt_char(writer, VERSION_QUERY, response=response)
            status = await replies.get()
        if not _is_stock_status(status):
            raise OtaError("The app handoff requires a stock ARM v4.8 status reply.")
        battery = status[4]
        if not min_battery < battery <= 100:
            raise OtaError(f"The remote reported {battery}% battery. Charge it above {min_battery}% and try again.")
        watch.check()
        if not client.is_connected or any(replies.get_nowait() != status for _ in range(replies.qsize())):
            raise OtaError("The normal Bluetooth connection changed during its status check.")
        if not handoff:
            return battery
        if before_handoff is not None:
            before_handoff()
        report("Handing off to the stock updater")
        async with asyncio.timeout(COMMAND_TIMEOUT):
            await client.write_gatt_char(writer, HANDOFF, response=response)
            ack = await replies.get()
            while ack == status:
                ack = await replies.get()
            if ack != HANDOFF_ACK:
                raise OtaError("The stock app handoff was not acknowledged.")
            watch.acknowledged = True
    finally:
        async with asyncio.timeout(COMMAND_TIMEOUT):
            await client.disconnect()
    watch.check()
    if client.is_connected or any(replies.get_nowait() not in (None, status, HANDOFF_ACK)
                                  for _ in range(replies.qsize())):
        raise OtaError("The normal connection did not close cleanly after the app handoff.")
    watch.closed = True


@contextmanager
def _observe(hass, normal, recovery, manufacturer, proxy_source):
    watch = Transition(normal, recovery, manufacturer, proxy_source)
    subscriptions = []
    try:
        for address in (normal, recovery):
            subscriptions.append(bluetooth.async_register_advertisement_callback(hass, watch.observe, address.upper()))
        subscriptions.append(bluetooth.async_register_callback(
            hass, lambda *_: None, {"address": normal.upper(), "connectable": True},
            bluetooth.BluetoothScanningMode.ACTIVE,
        ))
        yield watch
    finally:
        for unsubscribe in subscriptions:
            unsubscribe()


async def _find(hass, watch, attribute, timeout, message):
    async def sweep():
        while True:
            await bluetooth.async_request_active_scan(hass, min(timeout, 20))
            await asyncio.sleep(3)

    scan = asyncio.create_task(sweep())
    try:
        return await watch.wait_for(attribute, timeout, message)
    finally:
        scan.cancel()
        await asyncio.gather(scan, return_exceptions=True)


async def check_proxy(hass, normal, recovery, manufacturer, source):
    """Query the stock ARM over the exact proxy without starting the updater."""
    name = proxy_name(hass, source)
    with _observe(hass, normal, recovery, manufacturer, source) as watch:
        info = await _find(hass, watch, "normal_seen", 40,
                           f"{name} did not see the remote. Wake it near the proxy.")
        try:
            battery = await _normal_status(hass, info, watch, None, source, handoff=False)
        except (BleakError, TimeoutError) as error:
            raise OtaError(f"{name} could not read the remote's stock status: {error or 'timed out'}") from error
        watch.check()
    return f"{name} read stock v4.8 at {info.rssi} dBm. Battery {battery}%."


async def deploy_dsp(hass, normal, recovery, manufacturer, dsp, report, proxy_source=None, *,
                     before_handoff=None):
    """Program just the DSP, then distinguish CRC from a verified Bluetooth return."""
    if len(dsp) != 458_540:
        raise OtaError("The managed DSP must fit the original 112-sector profile.")
    name = proxy_name(hass, proxy_source) if proxy_source else None
    with _observe(hass, normal, recovery, manufacturer, proxy_source) as watch:
        report("Checking the normal Bluetooth identity")
        location = f" near {name}" if name else ""
        await _find(hass, watch, "normal_seen", 40,
                    f"Wake the selected remote on its normal menu{location} and try again.")
        await asyncio.sleep(2)
        watch.check()
        info = watch.normal_seen
        watch.source = info.source
        if proxy_source is None:
            scanner = bluetooth.async_scanner_by_source(hass, info.source)
            if _proxy_connector(scanner):
                proxy_source = info.source
                report(f"Using {scanner.name} for this update")
        await _normal_status(hass, info, watch, report, proxy_source, handoff=True, before_handoff=before_handoff)
        transition_deadline = asyncio.get_running_loop().time() + 25
        info = await _find(hass, watch, "recovery_seen", 25,
                           "No fresh matching recovery advertisement followed the handoff.")
        link = None

        def disconnected(_):
            if link is not None:
                link.on_disconnect()

        async with asyncio.timeout_at(transition_deadline):
            client = await _connect(hass, info, disconnected, proxy_source)
        try:
            link = CheckedOtaLink(client, report)
            if link.chunk_size < 128:
                raise OtaError("Recovery Bluetooth could not negotiate a large enough write size.")
            async with asyncio.timeout_at(transition_deadline):
                await client.start_notify(link.receive, link.on_notify)
            watch.check()
            if asyncio.get_running_loop().time() >= transition_deadline:
                raise OtaError("The recovery transition expired before programming.")
            # The first recovery command writes metadata. All preflight gates precede it.
            await transfer_component(link, "DSP.bin", dsp, None, report)
            report("DSP checksum accepted. Waiting for the remote to restart automatically")
            watch.normal_seen = None
            watch.returning = True
        finally:
            async with asyncio.timeout(COMMAND_TIMEOUT):
                await client.disconnect()
        if client.is_connected:
            raise OtaError("The recovery connection did not close after the transfer.")
        try:
            info = await _find(hass, watch, "normal_seen", RETURN_TIMEOUT,
                               "DSP checksum accepted. Normal Bluetooth has not returned.")
            await _normal_status(hass, info, watch, None, proxy_source, handoff=False, min_battery=-1)
        except (OtaError, OSError, BleakError, TimeoutError):
            return False
        return True
