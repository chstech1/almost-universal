"""Local Bluetooth firmware bench tools for the W4600000 REV V06."""

import argparse
import asyncio
import hashlib
import math
import sys
import zipfile
from pathlib import Path
from runpy import run_path
from uuid import UUID


_protocol = run_path(str(Path(__file__).resolve().parent / "custom_components/ununiversal_remote/ota_protocol.py"))
globals().update({name: _protocol[name] for name in (
    "RECOVERY_NAME", "SWITCHBOT_SERVICE_DATA", "NORMAL_SERVICES", "NORMAL_WRITE", "NORMAL_NOTIFY",
    "MANUFACTURER", "SERVICE", "SEND", "RECEIVE", "STOCK_V48_SHA256", "VERIFIED_V48_RECOVERY_PACKAGES",
    "EXPERIMENTAL_A_DSP_SHA256", "EXPERIMENTAL_LABEL_DSP_SHA256", "EXPERIMENTAL_DSP_LABELS",
    "COMPONENTS", "PAGE_SIZE", "COMMAND_TIMEOUT", "OtaError", "OtaLink", "CheckedOtaLink",
    "firmware_crc", "load_package", "setup_component", "transfer_component", "check_reply", "is_normal_remote",
    "matches_normal_identity",
)})


def recovery_address(digest, images):
    if digest not in VERIFIED_V48_RECOVERY_PACKAGES:
        raise OtaError(
            "This package has no verified local v4.8 transfer profile"
        )
    address = VERIFIED_V48_RECOVERY_PACKAGES[digest]
    if "ARM.bin" not in images or ("RES.bin" in images) != (address is not None):
        raise OtaError("Package components do not match the verified recovery profile")
    return address


def deployment_package(stock_path, dsp_path=None):
    digest, stock = load_package(stock_path)
    if digest != STOCK_V48_SHA256 or set(stock) != COMPONENTS.keys():
        raise OtaError("Expected the original v4.8 ZIP with stock RES, DSP and ARM")
    res_address = recovery_address(digest, stock)
    if dsp_path is None:
        return digest, stock, res_address
    digest, candidate = load_package(dsp_path)
    if digest not in EXPERIMENTAL_DSP_LABELS or set(candidate) != {"DSP.bin"}:
        raise OtaError("Expected a pinned A-button or charging-label archive with only DSP.bin")
    stock_sectors = (len(stock["DSP.bin"]) + PAGE_SIZE - 1) // PAGE_SIZE
    if len(candidate["DSP.bin"]) > stock_sectors * PAGE_SIZE:
        raise OtaError("The candidate exceeds the stock DSP erase range")
    return digest, candidate, None


async def scan_devices(scan_seconds, normal=False, *, watch_normal=None):
    from bleak import BleakScanner

    found = {}

    def detect(device, adv):
        matches = is_normal_remote(adv) if normal else adv.local_name == RECOVERY_NAME
        if matches or (watch_normal and matches_normal_identity(device, adv, *watch_normal)):
            found[device.address.lower()] = (device, adv)

    try:
        async with asyncio.timeout(scan_seconds + COMMAND_TIMEOUT):
            async with BleakScanner(detection_callback=detect):
                await asyncio.sleep(scan_seconds)
    except TimeoutError as error:
        raise OtaError("Bluetooth scan did not start or stop in time") from error
    return found


def select_device(candidates, address, manufacturer_id):
    if address not in candidates:
        raise OtaError(f"{address} did not advertise as {RECOVERY_NAME}")
    device, adv = candidates[address]
    if adv.local_name != RECOVERY_NAME:
        raise OtaError("The selected device is not in recovery mode")
    observed = adv.manufacturer_data.get(MANUFACTURER, b"")[:6]
    update_mac = manufacturer_id[:5] + bytes(((manufacturer_id[5] + 1) % 256,))
    if observed and observed not in (manufacturer_id, update_mac):
        raise OtaError("Recovery advertisement conflicts with the selected spare")
    return device


async def recovery_session(address, normal_address, manufacturer_id, images, res_address, report):
    if tuple(images) != tuple(COMPONENTS) or res_address != 0:
        raise OtaError("Recovery requires the complete stock RES, DSP and ARM restore")

    from bleak import BleakClient

    candidates = await scan_devices(8, watch_normal=(normal_address, manufacturer_id))
    if normal_address in candidates:
        raise OtaError("The selected spare is still advertising in normal mode")
    device = select_device(candidates, address, manufacturer_id)

    def disconnected(_client):
        if link is not None:
            link.on_disconnect()

    link = None
    async with BleakClient(device, timeout=10, disconnected_callback=disconnected) as client:
        link = CheckedOtaLink(client, report)
        try:
            await asyncio.wait_for(client.start_notify(link.receive, link.on_notify), COMMAND_TIMEOUT)
        except TimeoutError as error:
            raise OtaError("Timed out subscribing to FreqChip recovery replies") from error
        await asyncio.sleep(1)
        # Recovery firmware may erase on the first OTA command. These checks
        # precede the explicit erase packets and are part of the stock restore.
        for name in reversed(images):
            data = images[name]
            await setup_component(link, name, len(data), firmware_crc(data))
        for name, data in images.items():
            await transfer_component(link, name, data, res_address, report)


async def verify_v48(address, manufacturer_id, report):
    from bleak import BleakClient, BleakScanner

    device = await BleakScanner.find_device_by_filter(
        lambda dev, adv: matches_normal_identity(dev, adv, address, manufacturer_id), timeout=25,
    )
    if device is None:
        raise OtaError("The spare's normal-mode UUID and manufacturer ID did not both match")
    async with BleakClient(device, timeout=10) as client:
        service = next((s for uuid in NORMAL_SERVICES if (s := client.services.get_service(uuid))), None)
        writer = service.get_characteristic(NORMAL_WRITE) if service else None
        notifier = service.get_characteristic(NORMAL_NOTIFY) if service else None
        if (writer is None or notifier is None or "notify" not in notifier.properties
                or not {"write", "write-without-response"}.intersection(writer.properties)):
            raise OtaError("Normal-mode command service missing or incompatible")
        replies = asyncio.Queue()
        try:
            await asyncio.wait_for(
                client.start_notify(notifier, lambda _, data: replies.put_nowait(bytes(data))),
                COMMAND_TIMEOUT,
            )
            async with asyncio.timeout(COMMAND_TIMEOUT):
                await client.write_gatt_char(writer, bytes.fromhex("57 00 00 00 02"),
                                             response="write" in writer.properties)
                while True:
                    reply = await replies.get()
                    if len(reply) == 20 and reply[:4] == b"\x01\x00\x00\x00":
                        break
        except TimeoutError as error:
            raise OtaError("Timed out waiting for normal-mode firmware readback") from error
    version = reply[5]
    report(f"Normal-mode ARM reports v{version // 10}.{version % 10} with {reply[4]}% battery")
    if version != 48:
        raise OtaError("Expected normal-mode ARM firmware v4.8")
    return reply


def run_bluetooth(operation, *args, **kwargs):
    try:
        from bleak.exc import BleakError
    except ImportError as error:
        raise OtaError("Install the Bluetooth dependency with python -m pip install -r requirements.txt") from error
    try:
        return asyncio.run(operation(*args, **kwargs))
    except BleakError as error:
        raise OtaError(f"Bluetooth failed: {error}") from error


def manufacturer_id(value):
    try:
        address = bytes.fromhex(value.replace(":", ""))
    except ValueError as error:
        raise argparse.ArgumentTypeError("Expected a six-byte manufacturer identifier") from error
    if len(address) != 6:
        raise argparse.ArgumentTypeError("Expected a six-byte manufacturer identifier")
    return address


def report(message):
    print(message, flush=True)


def report_images(digest, images):
    report(f"Archive SHA-256 {digest}")
    for name, data in images.items():
        report(f"{name:<7} {len(data):>10,} bytes  FreqChip CRC {firmware_crc(data):08x}  "
               f"SHA-256 {hashlib.sha256(data).hexdigest()}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="validate an OTA ZIP offline")
    inspect.add_argument("package", type=Path)
    preflight = commands.add_parser("preflight", help="check pinned deployment images offline")
    preflight.add_argument("package", type=Path, help="original stock v4.8 ZIP")
    preflight.add_argument("--dsp-package", type=Path, help="pinned A-button or charging-label DSP ZIP")
    scan = commands.add_parser("scan", help="list Universal Remote BLE advertisements")
    scan.add_argument("--seconds", type=float, default=8)
    scan.add_argument("--normal", action="store_true", help="list remotes in normal mode")
    status = commands.add_parser("status", help="verify normal-mode identity and read v4.8")
    probe = commands.add_parser("probe-recovery", help="disabled until non-erasing recovery entry is verified")
    stock = commands.add_parser("flash", help="restore all three stock v4.8 images")
    dsp = commands.add_parser("flash-dsp", help="disabled until non-erasing recovery entry is verified")
    for command in (status, probe, stock, dsp):
        command.add_argument("--normal-device", required=True, type=UUID, help="spare's normal-mode UUID")
        command.add_argument("--manufacturer-id", required=True, type=manufacturer_id,
                             help="spare's six-byte manufacturer identifier")
    for command in (probe, stock, dsp):
        command.add_argument("package", type=Path, help="original stock v4.8 ZIP")
        command.add_argument("--device", required=True, type=UUID, help="spare's recovery-mode UUID")
    probe.add_argument("--dsp-package", type=Path, help="pinned A-button or charging-label DSP ZIP")
    dsp.add_argument("--dsp-package", required=True, type=Path, help="pinned A-button or charging-label DSP ZIP")
    args = parser.parse_args(argv)

    try:
        if args.command in ("probe-recovery", "flash-dsp"):
            raise OtaError(
                f"{args.command} is disabled until a non-erasing recovery entry is verified. "
                "Stock recovery can erase external flash on the first OTA command. "
                "Use preflight for offline package checks."
            )
        if args.command == "scan":
            if not math.isfinite(args.seconds) or args.seconds <= 0:
                raise OtaError("Scan duration must be a positive number of seconds")
            found = run_bluetooth(scan_devices, args.seconds, args.normal)
            name = "Universal Remote (normal mode)" if args.normal else RECOVERY_NAME
            for address, (_, adv) in sorted(found.items()):
                print(f"{address}  {name}  {adv.rssi} dBm")
            if not found:
                print(f"No devices found for {name}.")
            return 0
        if args.command == "inspect":
            digest, images = load_package(args.package)
            report_images(digest, images)
            status = "verified" if digest in VERIFIED_V48_RECOVERY_PACKAGES else "unverified"
            report(f"SwitchBot v4.8 recovery package: {status}")
            return 0
        if args.command == "status":
            reply = run_bluetooth(verify_v48, str(args.normal_device), args.manufacturer_id, report)
            lift = {0: "off", 1: "on"}.get(reply[8], "unknown")
            report(f"Raise to Wake {lift} (raw byte 8 = 0x{reply[8]:02x})")
            report(f"Base info {reply.hex(' ')}")
            return 0
        dsp_path = getattr(args, "dsp_package", None)
        digest, images, res_address = deployment_package(args.package, dsp_path)
        if dsp_path is not None:
            report(f"Verified local stock rollback ZIP SHA-256 {STOCK_V48_SHA256}")
            report(f"DSP candidate: {EXPERIMENTAL_DSP_LABELS[digest]}")
            report("Offline validation only. Live DSP-only transfer is disabled.")
        report_images(digest, images)
        if dsp_path is None:
            report("Transfer order: " + ", ".join(images))
        if args.command == "preflight":
            return 0
        if args.device == args.normal_device:
            raise OtaError("The normal and recovery UUIDs must identify distinct advertisements")
        report("Stock restore may erase external flash during recovery setup.")
        run_bluetooth(recovery_session, str(args.device), str(args.normal_device), args.manufacturer_id,
                      images, res_address, report)
        report("Stock transfers acknowledged. Verifying normal-mode reboot.")
        run_bluetooth(verify_v48, str(args.normal_device), args.manufacturer_id, report)
        report("Stock v4.8 Bluetooth reboot verified. Check the display to complete the rehearsal.")
        return 0
    except (OtaError, OSError, EOFError, RuntimeError, zipfile.BadZipFile) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. Update status is unverified.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
