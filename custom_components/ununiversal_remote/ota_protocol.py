"""Shared package checks and acknowledged v4.8 firmware transfers."""

import asyncio
import hashlib
import io
import struct
import zipfile
from zlib import crc32

RECOVERY_NAME = "WoRws_D"
SWITCHBOT_SERVICE_DATA = ("00000d00-0000-1000-8000-00805f9b34fb",
                         "0000fd3d-0000-1000-8000-00805f9b34fb")
SERVICE = "02f00000-0000-0000-0000-00000000fe00"
SEND = "02f00000-0000-0000-0000-00000000ff01"
RECEIVE = "02f00000-0000-0000-0000-00000000ff02"
NORMAL_SERVICES = ("cba20d00-224d-11e6-9fb8-0002a5d5c51b", SWITCHBOT_SERVICE_DATA[1])
NORMAL_WRITE = "cba20002-224d-11e6-9fb8-0002a5d5c51b"
NORMAL_NOTIFY = "cba20003-224d-11e6-9fb8-0002a5d5c51b"
MANUFACTURER = 0x0969

# The SDK uses a resource-relative write address of zero for the full image.
STOCK_V48_SHA256 = "dac9677e93d4190dccc25498971ad146fee4d8217b6f866138266c088e4ca44e"
VERIFIED_V48_RECOVERY_PACKAGES = {STOCK_V48_SHA256: 0}
EXPERIMENTAL_A_DSP_SHA256 = "fae96b9b43e8917b81f0a56ffcc4a2fa305e0b2d07ecdc2c2422990c6e975fff"
EXPERIMENTAL_LABEL_DSP_SHA256 = "44fad7c5bae85a3370c81794b520246da348d3ce20236c5a3c8b111a977bbca7"
EXPERIMENTAL_DSP_LABELS = {
    EXPERIMENTAL_A_DSP_SHA256: "A-button BLE marker",
    EXPERIMENTAL_LABEL_DSP_SHA256: "Charging → OTA TEST (eight-byte label control)",
}
SETUP_BASES = {1: (0x3000, 0x54000), 12: (0,), 22: (0x100000,)}
COMPONENTS = {
    # Chip query, image setup, erase, data, finalize.
    "RES.bin": (11, 22, 27, 28, 20),
    "DSP.bin": (11, 12, 14, 16, 20),
    "ARM.bin": (0, 1, 3, 5, 9),
}
PAGE_SIZE = 4096
MAX_PACKAGE_SIZE = 16 * 1024 * 1024
MAX_GATT_PAYLOAD = 512 - 3  # The Android SDK requests a 512-byte ATT MTU.
COMMAND_TIMEOUT = 8
FINALIZE_TIMEOUT = 60


class OtaError(Exception):
    pass


def firmware_crc(data):
    # The SDK starts its reflected CRC register at zero.
    return crc32(data, 0xFFFFFFFF)


def load_package(path):
    with path.open("rb") as source:
        archive = source.read(MAX_PACKAGE_SIZE + 1)
    if len(archive) > MAX_PACKAGE_SIZE:
        raise OtaError("Archive exceeds the Universal Remote package size limit")
    digest = hashlib.sha256(archive).hexdigest()
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        members = package.infolist()
        names = {member.filename for member in members}
        if not names or not names <= COMPONENTS.keys() or len(names) != len(members):
            raise OtaError("Expected unique ARM.bin, DSP.bin, or RES.bin entries at the ZIP root")
        if any(member.file_size == 0 for member in members):
            raise OtaError("Firmware entries must contain data")
        if sum(member.file_size for member in members) > MAX_PACKAGE_SIZE:
            raise OtaError("Firmware entries exceed the Universal Remote package size limit")
        images = {name: package.read(name) for name in COMPONENTS if name in names}
    return digest, images


class OtaLink:
    def __init__(self, client):
        self.client = client
        self.replies = asyncio.Queue()
        service = client.services.get_service(SERVICE)
        self.send = service.get_characteristic(SEND) if service else None
        self.receive = service.get_characteristic(RECEIVE) if service else None
        if (
            self.send is None or self.receive is None
            or "write-without-response" not in self.send.properties
            or "notify" not in self.receive.properties
        ):
            raise OtaError("The FreqChip recovery service is missing or incompatible")
        self.chunk_size = min(self.send.max_write_without_response_size, MAX_GATT_PAYLOAD) - 9
        if self.chunk_size <= 0:
            raise OtaError("The negotiated BLE write size is too small")

    def on_notify(self, _characteristic, data):
        self.replies.put_nowait(bytes(data))

    def on_disconnect(self):
        self.replies.put_nowait(None)

    async def exchange(self, packet, operation, *, timeout=COMMAND_TIMEOUT, reboot=False):
        if not self.client.is_connected:
            raise OtaError(f"{operation}: remote disconnected before the write")
        if not self.replies.empty():
            raise OtaError(f"{operation}: received an unsolicited notification")
        try:
            async with asyncio.timeout(timeout):
                await self.client.write_gatt_char(self.send, packet, response=False)
                reply = await self.replies.get()
                if reboot and reply is not None:
                    check_reply(reply, operation)
                    if await self.replies.get() is not None:
                        raise OtaError(f"{operation}: expected the remote to reboot")
        except TimeoutError as error:
            raise OtaError(f"{operation}: timed out") from error
        if reply is None and not reboot:
            raise OtaError(f"{operation}: remote disconnected before acknowledging")
        return reply


class CheckedOtaLink(OtaLink):
    """Validate acknowledgments and the destinations observed on the V06 spare."""

    def __init__(self, client, report):
        super().__init__(client)
        self.report = report

    async def exchange(self, packet, operation, **kwargs):
        reply = await super().exchange(packet, operation, **kwargs)
        opcode = packet[0]
        if reply is None:
            raise OtaError(f"{operation}: disconnected before final acknowledgment")
        if len(reply) < 4 or reply[1] != opcode:
            raise OtaError(f"{operation}: unexpected reply ({reply.hex(' ')})")
        if opcode in SETUP_BASES:
            check_reply(reply, operation, minimum=8)
            base = struct.unpack_from("<I", reply, 4)[0]
            if base not in SETUP_BASES[opcode]:
                raise OtaError(f"{operation}: unexpected destination 0x{base:08x}")
            self.report(f"{operation}: destination 0x{base:08x}")
        if opcode in (3, 5, 14, 16) and reply[0] == 0 and len(reply) >= 8:
            if struct.unpack_from("<I", packet, 3)[0] != struct.unpack_from("<I", reply, 4)[0]:
                raise OtaError(f"{operation}: acknowledgment address mismatch")
        if opcode in (9, 20):
            if reply != bytes((0, opcode, 4, 0)):
                raise OtaError(f"{operation}: unexpected final acknowledgment ({reply.hex(' ')})")
            self.report(f"{operation}: acknowledged ({reply.hex(' ')})")
        return reply


def check_reply(reply, operation, minimum=1):
    if reply and reply[0] != 0:
        raise OtaError(f"{operation}: remote rejected command ({reply.hex()})")
    if len(reply) < minimum:
        raise OtaError(f"{operation}: short reply ({reply.hex()})")
    return reply


async def setup_component(link, name, size, checksum):
    query, setup, _, _, _ = COMPONENTS[name]
    operation = f"{name} chip query"
    check_reply(await link.exchange(struct.pack("<BHIH", query, 3, 0, 0), operation), operation)
    return await link.exchange(struct.pack("<BHII", setup, 3, size, checksum), f"{name} setup")


async def transfer_component(link, name, data, res_address, report):
    _, _, erase, write, finalize = COMPONENTS[name]
    size = len(data)
    checksum = firmware_crc(data)
    is_res = name == "RES.bin"
    is_arm = name == "ARM.bin"
    operation = f"{name} setup"
    setup_reply = await setup_component(link, name, size, checksum)
    check_reply(setup_reply, operation, minimum=1 if is_res else 8)
    start = res_address if is_res else struct.unpack_from("<I", setup_reply, 4)[0]
    # The ARM and DSP address domains are supplied by the bootloader.
    erase_size = size if is_res else (size + PAGE_SIZE - 1) // PAGE_SIZE * PAGE_SIZE
    if start is None or start < 0 or start + erase_size > 1 << 32:
        raise OtaError(f"{operation}: invalid destination range")

    report(f"{name}: erasing from 0x{start:08x}")
    pages = 1 if is_res else erase_size // PAGE_SIZE
    for page in range(pages):
        address = start + page * PAGE_SIZE
        packet = struct.pack("<BHI", erase, 7, address)
        if not is_arm:
            packet += b"\x00\x00"
        operation = f"{name} erase at 0x{address:08x}"
        check_reply(await link.exchange(packet, operation, timeout=180 if is_res else COMMAND_TIMEOUT),
                    operation)

    report(f"{name}: writing {size:,} bytes")
    next_percent = 10
    for offset in range(0, size, link.chunk_size):
        chunk = data[offset:offset + link.chunk_size]
        address = start + offset
        operation = f"{name} write at 0x{address:08x}"
        packet = struct.pack("<BHIH", write, 9, address, len(chunk)) + chunk
        reply = await link.exchange(packet, operation)
        end = offset + len(chunk)
        final_address_expected = end == size and not is_res
        check_reply(reply, operation, minimum=8 if final_address_expected else 1)
        if final_address_expected and struct.unpack_from("<I", reply, 4)[0] != address:
            raise OtaError(f"{operation}: remote acknowledged a different final address")
        percent = end * 100 // size
        if percent >= next_percent:
            report(f"{name}: {percent}%")
            next_percent = (percent // 10 + 1) * 10

    operation = f"{name} finalize"
    report(f"{name}: finalizing")
    reply = await link.exchange(
        struct.pack("<BHII", finalize, 10, size, checksum),
        operation,
        timeout=FINALIZE_TIMEOUT,
        reboot=is_arm,
    )
    if not is_arm:
        check_reply(reply, operation)


def is_normal_remote(adv):
    for service in SWITCHBOT_SERVICE_DATA:
        data = adv.service_data.get(service, b"")
        # WoRwsParser uses 7 and 39 for pairing and normal advertisements.
        if len(data) >= 3 and (data[0] & 0x7F) in (7, 39):
            return True
    return False


def matches_normal_identity(device, adv, address, manufacturer_id):
    return (device.address.lower() == address
            and adv.manufacturer_data.get(MANUFACTURER, b"")[:6] == manufacturer_id)
