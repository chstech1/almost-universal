"""Build and execute the ARM binding and both portable endpoints in one MPS2 test process."""

import argparse
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ARM = HERE.parent
DSP = ARM.parent / "dsp-v48-climate-offline"
PLATFORM = runpy.run_path(str(ARM / "publication-proof/verify.py"))
BENCH = PLATFORM["LAYOUT"].parent


def golden_vectors():
    pin = json.loads((BENCH / "ha-0.1.16-r11-dsp-pin.json").read_text())
    assert pin["revision"] == 11 and pin["layout_version"] == 4
    assert pin["layout_sha256"] == hashlib.sha256(PLATFORM["LAYOUT"].read_bytes()).hexdigest()
    nonce = bytes(range(1, 17))
    return {
        "NONCE": nonce,
        "DIGEST": bytes.fromhex(pin["layout_sha256"]),
        "DEPLOYMENT": bytes.fromhex(pin["deployment_tag"]),
        "BOUND": struct.pack("<4B16s4I", 1, 5, 1, 4, nonce, 3, 23, 7, 1),
        "OPEN": bytes.fromhex("7e000000 5552 01 20 04 00 01000000"),
        "SNAPSHOT": bytes.fromhex("5552 01 21 04 01 01000000 0000 01 04 03 02 9402"),
        "APPLIED": struct.pack("<16sIHBBh", nonce, 1, 0, 1, 2, 660),
    }


def verify(keep, both_targets, reclaim=False):
    if reclaim:
        from reclaim_112 import input_pins
        inputs = input_pins()
    PLATFORM["reference_check"]()
    archive = PLATFORM["ART"] / "WoRWS_freq_app_V48.zip"
    vendor_pin = "dac9677e93d4190dccc25498971ad146fee4d8217b6f866138266c088e4ca44e"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != vendor_pin:
        raise ValueError("Unexpected stock recovery archive")
    with ZipFile(archive) as src:
        original = src.read("ARM.bin")
    if original != PLATFORM["STOCK"].read_bytes():
        raise ValueError("Reference differs from the vendor member")
    linker = runpy.run_path(str(PLATFORM["LAB"] / "v46-custom-fw/prototype/arm-board/build.py"))["find_linker"]()
    flags = ["clang", "--target=arm-none-eabi", "-mcpu=cortex-m3", "-mthumb", "-std=c11",
             "-Os", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-fno-builtin", "-fstack-usage"]
    with tempfile.TemporaryDirectory(prefix="first-visit-OFFLINE-") as tmp:
        work = Path(tmp)
        (work / "golden.h").write_text("".join(
            f"#define {name} " + ", ".join(hex(b) for b in content) + "\n"
            for name, content in golden_vectors().items()
        ))
        sources = [ARM / "publication-proof/arm_start.c", ARM / "climate.c", HERE / "binding.c",
                   DSP / "receiver.c", HERE / "test_binding.c"]
        objects = []
        for source in sources:
            obj = work / (source.stem + ".OFFLINE.o")
            subprocess.run([*flags, "-I", work, "-c", source, "-o", obj], check=True)
            objects.append(obj)
        elf = work / "first-visit.OFFLINE.elf"
        subprocess.run([linker, "--no-undefined", "-T", ARM / "qemu.ld", *objects, "-o", elf], check=True)
        qemu = ["qemu-system-arm", "-M", "mps2-an385", "-cpu", "cortex-m3", "-display", "none",
                "-serial", "none", "-monitor", "none", "-semihosting", "-kernel"]
        subprocess.run([*qemu, elf], check=True, timeout=10)
        artifacts = [work / "binding.OFFLINE.o", elf]
        if reclaim:
            cold = work / "cold-relay.OFFLINE.elf"
            subprocess.run([*flags, "-I", work, "-c", HERE / "test_cold.c", "-o", work / "cold.o"], check=True)
            subprocess.run([linker, "--no-undefined", "-T", ARM / "qemu.ld", work / "arm_start.OFFLINE.o",
                            work / "climate.OFFLINE.o", work / "binding.OFFLINE.o", work / "cold.o",
                            "-o", cold], check=True)
            subprocess.run([*qemu, cold], check=True, timeout=10)
            print("PASS cold relay, 15 partial capability combinations, surviving BLE/DSP and reused "
                  "visit, old BOUND/queued snapshot/APPLIED rejected, one fresh receipt")
            artifacts.append(cold)
        if both_targets or reclaim:
            import paired
            artifacts.extend(paired.run(work, flags, linker, reclaim))
        PLATFORM["reference_check"]()
        if original != PLATFORM["STOCK"].read_bytes() or hashlib.sha256(archive.read_bytes()).hexdigest() != vendor_pin:
            raise ValueError("Stock ARM or recovery archive changed")
        if reclaim and inputs != input_pins():
            raise ValueError("112-sector preflight inputs changed during this run")
        print("PASS Cortex-M3 profile, all 36 BOUND bytes, scoped OPEN, matched receiver, 66.0 F,"
              " one APPLIED, stale Back/reconnect/configuration, sleep")
        pins = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}" for path in artifacts]
        print("\n".join(pins))
        if keep:
            dest = PLATFORM["ART"] / "first-climate-arm-112-OFFLINE" if reclaim else HERE
            if reclaim:
                dest.mkdir(mode=0o700, exist_ok=True)
            for path in artifacts:
                shutil.copyfile(path, dest / path.name)
                if reclaim:
                    (dest / path.name).chmod(0o600)
            if reclaim:
                (dest / "SHA256SUMS").write_text("\n".join(pins) + "\n")
                (dest / "SHA256SUMS").chmod(0o600)
                (dest / "INPUT-SHA256SUMS").write_text(inputs)
                (dest / "INPUT-SHA256SUMS").chmod(0o600)
        print((work / "binding.OFFLINE.su").read_text().rstrip())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--keep", action="store_true", help="retain the verified OFFLINE object and simulator ELFs")
    cli.add_argument("--both-targets", action="store_true", help="also run the two-processor HA round trip")
    cli.add_argument("--reclaim-112", action="store_true", help="test cold ARM state and the pinned 112-sector DSP simulator placement")
    options = cli.parse_args()
    verify(options.keep, options.both_targets, options.reclaim_112)
