"""Stock-ARM v4.8 transport for fixed DSP profiles."""

import asyncio
from collections import deque
from struct import unpack_from
from time import monotonic

from .ble import ActiveMenu, BleRemote
from .menu import CONTROLS, validate_menu

URM1_MODE = "urm1"
STOCK_MODE = "stock_v48"
STOCK_V1_MODE = "stock_v48_v1"
STOCK_HANDHELD_MODE = "stock_v48_handheld"
STOCK_MODES = (STOCK_MODE, STOCK_V1_MODE, STOCK_HANDHELD_MODE)
STOCK_SERVICES = ("cba20d00-224d-11e6-9fb8-0002a5d5c51b", "0000fd3d-0000-1000-8000-00805f9b34fb")
STOCK_WRITE = "cba20002-224d-11e6-9fb8-0002a5d5c51b"
STOCK_NOTIFY = "cba20003-224d-11e6-9fb8-0002a5d5c51b"
VERSION_QUERY = bytes.fromhex("57 00 00 00 02")
BENCH_STATUS_INTERVAL = 20
A_PRESSED = bytes.fromhex("7e 00 00 00 55 52 2d 41 2d 31")
MANUFACTURER = 2409
V1_PREFIX = b"\x7e\x00\x00\x00UR\x01\x01"
TV_ENTRY_PREFIX = b"\x7e\x00\x00\x00UR\x01\x02\x03\x00"
AUTHORED_PREFIX = b"\x7e\x00\x00\x00UR\x01"
AUTHORED_TILE_KIND, AUTHORED_BUTTON_KIND = 0x11, 0x12
AUTHORED_TILE_PREFIX = AUTHORED_PREFIX + bytes((AUTHORED_TILE_KIND,))
OFFICE_LIGHTS_PAGE = 7
OFFICE_LIGHTS_TILES = {1: "switch", 2: "light", 3: "light"}
RESERVED_CONTROLS = (5, 6, 14)
STOCK_HARD_KEYS = tuple(
    key for index, key in enumerate(CONTROLS, 1)
    if 7 <= index <= 19 and index not in RESERVED_CONTROLS
)
# Watch TV reports remain unchanged. D, power, KATA, and wheel are local or stock.
HANDHELD_CONTROLS = (1, 2, 3, *range(7, 14), *range(15, 20))
HANDHELD_KEYS = tuple(CONTROLS[index - 1] for index in HANDHELD_CONTROLS)
AUTHORED_BUTTONS = (1, 2, 3, *range(7, 12), *range(15, 20))
COVER_KEYS = {
    "soft_1": ("open", ("open_cover", "script")),
    "soft_2": ("close", ("close_cover", "script")),
    "soft_3": ("stop", ("stop_cover", "script")),
}
OFFICE_SCREENS = {
    0x05: ("lights", "Lights", {"soft_1": ("toggle", ("light", "switch", "script"))}),
    0x06: ("blinds", "Blinds", COVER_KEYS),
    0x07: ("curtains", "Curtains", COVER_KEYS),
    0x08: ("fan", "Fan", {"soft_1": ("toggle", ("fan", "script"))}),
}
OFFICE_KEYS = {screen: keys for screen, _, keys in OFFICE_SCREENS.values()}
STOCK_SAMPLE = {
    "home": "home",
    "screens": {
        "home": {"title": "Home", "buttons": {"soft_1": {"label": "Controls", "next": "controls"}}},
        "controls": {"title": "Controls", "buttons": {"soft_4": {"label": "Home", "next": "home"}}},
    },
}
V1_SAMPLE = {
    "home": "home",
    "screens": {
        "home": {"title": "Home", "buttons": {
            "soft_1": {"label": "Controls", "next": "controls"},
            "soft_2": {"label": "–"},
            "soft_3": {"label": "–"},
            "soft_4": {"label": "–"},
        }},
        "controls": {"title": "Controls", "buttons": {
            "soft_1": {"label": "Action"},
            "soft_2": {"label": "–"},
            "soft_3": {"label": "–"},
            "soft_4": {"label": "Back", "next": "home"},
        }},
    },
}
HANDHELD_SAMPLE = {
    "home": "activities",
    "screens": {
        "activities": {"title": "Activities"},
        "tv": {"title": "Watch TV", "buttons": {
            key: {"label": caption} for key, caption in zip(CONTROLS, ("Input", "Guide", "Menu", "Back"))
        }},
        "room": {"title": "Room controls"},
        "scenes": {"title": "Scenes"},
        "climate": {"title": "Climate"},
        "covers": {"title": "Covers"},
        **{
            screen: {"title": title, "buttons": {
                **{key: {"label": action.title()} for key, (action, _) in keys.items()},
                "soft_4": {"label": "Back"},
            }}
            for screen, title, keys in OFFICE_SCREENS.values()
        },
    },
}
STOCK_SAMPLES = {STOCK_MODE: STOCK_SAMPLE, STOCK_V1_MODE: V1_SAMPLE, STOCK_HANDHELD_MODE: HANDHELD_SAMPLE}


def stock_bindable(mode, screen):
    """Controls whose press effects can be edited for the selected DSP candidate."""
    if mode == STOCK_MODE:
        return ("soft_1",) if screen == "home" else ()
    if mode == STOCK_HANDHELD_MODE:
        return HANDHELD_KEYS if screen == "tv" else tuple(OFFICE_KEYS.get(screen, ()))
    return (("soft_1",) if screen == "controls" else ()) + STOCK_HARD_KEYS


def stock_button_name(mode, screen, key):
    """Expose Office action names while retaining the menu's physical key slots."""
    if mode == STOCK_HANDHELD_MODE and screen in OFFICE_KEYS:
        return OFFICE_KEYS[screen][key][0]
    return key


def stock_action_kinds(mode, screen, key):
    if mode != STOCK_HANDHELD_MODE:
        return ("switch",)
    if screen == "tv":
        return "switch", "script"
    return OFFICE_KEYS.get(screen, {}).get(key, (None, ()))[1]


def stock_menu(draft, mode, *, restore=False):
    """Validate HA bindings against this candidate's fixed firmware layout."""
    menu = validate_menu(draft)
    sample = validate_menu(STOCK_SAMPLES[mode])
    for screen_id, screen in menu["screens"].items():
        available = stock_bindable(mode, screen_id) if screen_id in sample["screens"] else ()
        fix = sample["screens"].get(screen_id, {}).get("buttons", {})
        for key, binding in screen["buttons"].items():
            if effect := binding.get("effect"):
                kinds = stock_action_kinds(mode, screen_id, key)
                if key not in available or effect["kind"] not in kinds or binding.get("effect_on", "press") != "press":
                    if restore:
                        continue
                    raise ValueError("Choose a supported action on a key reported by this firmware.")
                fix.setdefault(key, {})["effect"] = effect
                binding.pop("effect_on", None)
    if restore:
        return sample
    if menu != sample:
        raise ValueError("The Stock ARM DSP has a fixed layout for this profile.")
    return menu


def decode_stock_event(data, mode):
    """Decode a stock transport notification without accepting other stock traffic."""
    if mode == STOCK_MODE:
        return ("home", "soft_1", "press", 0) if data == A_PRESSED else None
    if len(data) != 14 or not data.startswith(V1_PREFIX):
        return None
    screen, control, _ = unpack_from("<BBI", data, 8)
    if mode == STOCK_HANDHELD_MODE:
        if screen == 3 and control in HANDHELD_CONTROLS:
            return "tv", CONTROLS[control - 1], "press", 0
        if screen in OFFICE_SCREENS and 1 <= control <= 3:
            source, _, keys = OFFICE_SCREENS[screen]
            key = CONTROLS[control - 1]
            if key in keys:
                return source, key, "press", 0
        return None
    if mode != STOCK_V1_MODE:
        return None
    if screen not in (1, 2) or not 1 <= control <= 19 or control in RESERVED_CONTROLS:
        return None
    return ("home" if screen == 1 else "controls", CONTROLS[control - 1], "press", 0)


def decode_stock_page_entry(data, mode):
    """Return the stock OK timestamp from the fixed Watch TV entry report."""
    if mode == STOCK_HANDHELD_MODE and len(data) == 14 and data.startswith(TV_ENTRY_PREFIX):
        return unpack_from("<I", data, 10)[0]
    return None


def decode_authored_tile(data, mode):
    """Accept only the Office Lights bench report from the handheld profile."""
    if mode != STOCK_HANDHELD_MODE or len(data) != 20 or not data.startswith(AUTHORED_TILE_PREFIX):
        return None
    page, item, timestamp, tag = unpack_from("<BBI6s", data, 8)
    if page == OFFICE_LIGHTS_PAGE and item in OFFICE_LIGHTS_TILES:
        return item, timestamp, tag
    return None


def decode_authored_action(data, mode):
    """Decode the stock notification envelope shared by authored gestures."""
    if mode != STOCK_HANDHELD_MODE or len(data) != 20 or not data.startswith(AUTHORED_PREFIX):
        return None
    kind, page, slot, timestamp, tag = unpack_from("<BBBI6s", data, 7)
    if page and slot and (kind == AUTHORED_TILE_KIND or kind == AUTHORED_BUTTON_KIND and slot in AUTHORED_BUTTONS):
        return kind, page, slot, timestamp, tag
    return None


class StockRemote(BleRemote):
    """Connect to the selected stock device and accept its configured DSP reports."""

    services = STOCK_SERVICES

    def __init__(self, hass, entry, address, on_event, live_text, manufacturer_id, mode):
        super().__init__(hass, entry, address, on_event, live_text)
        self.manufacturer_id = manufacturer_id
        self.mode = mode
        self.bench_trace = None
        self._bench_keepalive = (None, 0)
        self._next_bench_status = 0

    def _matcher(self):
        return {"address": self.address, "connectable": True}

    def _find_device(self):
        info = self.bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        if (info is None or info.address.casefold() != self.address.casefold()
                or info.manufacturer_data.get(MANUFACTURER, b"")[:6] != self.manufacturer_id):
            return None
        return super()._find_device()

    def _bench_event(self, event, **details):
        if self.bench_trace is not None:
            self.bench_trace(event, details)

    def set_bench_keepalive(self, activation=None, deadline=0):
        """Schedule stock status queries for one verified activation and trial."""
        if activation is not self._bench_keepalive[0]:
            self._next_bench_status = monotonic()
        self._bench_keepalive = (activation, deadline)
        self.wake.set()

    def _bench_deadline(self):
        activation, deadline = self._bench_keepalive
        if self.is_active(activation) and monotonic() < deadline:
            return deadline
        return None

    def _disconnected(self, client):
        if self.client is client:
            self._bench_event("gatt_disconnected")
        super()._disconnected(client)

    def set_package(self, package):
        if self.active is not None:
            self._bench_event("package_replaced")
        super().set_package(package)

    def _bench_notification(self, data):
        details = {"length": len(data)}
        if data.startswith(AUTHORED_PREFIX) and len(data) >= 8:
            details["report_type"] = data[7]
            if data[7] in (AUTHORED_TILE_KIND, AUTHORED_BUTTON_KIND):
                if len(data) >= 9:
                    details["page_id"] = data[8]
                if len(data) >= 10:
                    details["item_id" if data[7] == AUTHORED_TILE_KIND else "control_id"] = data[9]
                if len(data) >= 14:
                    details["timestamp"] = unpack_from("<I", data, 10)[0]
        self._bench_event("notification", **details)

    async def _session(self, client):
        self._bench_event("gatt_connected")
        try:
            await self._stock_session(client)
        finally:
            if self.client is client:
                self._bench_event("gatt_session_ended")

    async def _stock_session(self, client):
        service = next((found for uuid in STOCK_SERVICES
                        if (found := client.services.get_service(uuid)) is not None), None)
        writer = service.get_characteristic(STOCK_WRITE) if service else None
        receiver = service.get_characteristic(STOCK_NOTIFY) if service else None
        if writer is None or receiver is None:
            raise ValueError("Stock SwitchBot GATT characteristics are missing")
        version = None
        recent = deque(maxlen=128)
        recent_entries = deque(maxlen=128)
        recent_authored = deque(maxlen=128)
        query_sent = False

        def notification(characteristic, value):
            nonlocal version
            if self.client is not client or not client.is_connected:
                return
            data = bytes(value)
            if self.bench_trace is not None:
                self._bench_notification(data)
            if query_sent and len(data) == 20 and data[:4] == b"\x01\x00\x00\x00":
                if version is None:
                    version = data[5]
                    self.wake.set()
                else:
                    self._bench_event("stock_status_reply", version=data[5])
            elif self.active is not None:
                if report := decode_authored_action(data, self.mode):
                    # One timestamp is one gesture even if the focus changes during a hold.
                    kind, page, slot, timestamp, tag = report
                    gesture = timestamp, tag
                    if gesture not in recent_authored:
                        recent_authored.append(gesture)
                        self._notification(client, data, received_at=monotonic())
                    else:
                        details = {"item_id" if kind == AUTHORED_TILE_KIND else "control_id": slot}
                        self._bench_event("report_rejected", reason="duplicate_timestamp", page_id=page, **details)
                    return
                if data.startswith(AUTHORED_PREFIX) and len(data) >= 8 and data[7] >= AUTHORED_TILE_KIND:
                    self._bench_event("report_rejected", reason="malformed_report")
                    return
                if decode_stock_page_entry(data, self.mode) is not None:
                    cache = recent_entries
                elif decode_stock_event(data, self.mode) is not None:
                    cache = recent if self.mode != STOCK_MODE else None
                else:
                    return
                if cache is not None:
                    if data in cache:
                        return
                    cache.append(data)
                self._notification(client, data)

        async with asyncio.timeout(10):
            await client.start_notify(receiver, notification)
            if self.client is not client or not client.is_connected:
                return
            query_sent = True
            await client.write_gatt_char(writer, VERSION_QUERY, response="write" in writer.properties)
            while version is None and self.client is client and client.is_connected:
                self.wake.clear()
                await self.wake.wait()
        if self.client is not client or not client.is_connected:
            return
        self._bench_event("stock_version", version=version)
        if version != 48:
            raise ValueError("Stock ARM version check did not report v4.8")

        while self.client is client and client.is_connected:
            self.wake.clear()
            if self.active is None and self.package is not None:
                self.active = ActiveMenu(self.package)
                self._bench_event("stock_activation")
            deadline = self._bench_deadline()
            if deadline is None:
                await self.wake.wait()
                continue
            now = monotonic()
            if (wait := min(self._next_bench_status, deadline) - now) > 0:
                try:
                    async with asyncio.timeout(wait):
                        await self.wake.wait()
                except TimeoutError:
                    pass
                continue
            self._bench_event("status_keepalive")
            if self._bench_deadline() is not None:
                self._next_bench_status = monotonic() + BENCH_STATUS_INTERVAL
                async with asyncio.timeout(5):
                    await client.write_gatt_char(writer, VERSION_QUERY, response="write" in writer.properties)
