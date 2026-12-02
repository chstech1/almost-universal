"""Read pinned inputs and run synthetic executables in temporary storage only."""

import json
import os
import re
import runpy
import shutil
import struct
import subprocess
import tarfile
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
LAB = ROOT / "analysis/universal-remote"
ART = ROOT / "artifacts/universal-remote"
STOCK = LAB / "v48/ARM.bin"
REV11 = ART / "WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-AUTHORED-R11-ALL-ACTIONS.OFFLINE.zip"
SDK = LAB / "v46-custom-fw/sdk/fr5080-6b8777c.tar.gz"
LAYOUT = LAB / "v46-custom-fw/office-light-test/ha-0.1.17-live-r11-layout.private.json"
PINS = {
    LAYOUT: "36469c94c7fc8e0ea85fa8719861e05379e0905cee9a9ecca4ae9bc3602b3194",
    STOCK: "71a2b1e4a022df90f8ea4202150d8f41b20bb75d8cc879b0ce74c50f7becb7fe",
    REV11: "1e7d509a03c54477b0774e3b520d82261d4b49d7d51d3a3b0e092694efae237b",
    SDK: "84e8063b7516163554afca611167fc311dbdb9fcf1f951e965cadb1a1a72ccac",
}


def reference_check():
    for path, expected in PINS.items():
        if sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected input {path.name}")
    page = json.loads(LAYOUT.read_bytes())["pages"]["5"]
    if page["title"] != "Climate" or page["fields"]["1"]["kind"] != "room_temperature":
        raise ValueError("Recheck the installed placement and field")
    with ZipFile(REV11) as src:
        dsp = src.read("DSP.bin")
        if (
            sha256(dsp).hexdigest()
            != "5c50437fcf7d69641195ca7fccc629013caac214208b5056b17b94cf00162900"
        ):
            raise ValueError("Unexpected revision 11 DSP")


def writer_boundary():
    with tarfile.open(SDK) as src:
        headers = {
            name: src.extractfile("fr5080/components/btdm/include/" + name).read().decode("latin-1")
            for name in ("gap_api.h", "gatt_api.h")
        }
    for header, declaration in [
        ("gatt_api.h", r"uint8_t\s+conn_idx\s*;"),
        ("gap_api.h", r"bool\s+gap_get_encryption_status\(uint8_t conidx\)"),
        ("gap_api.h", r"gap_bond_manager_get_info\(uint8_t device_idx,"),
        ("gap_api.h", r"Get bond status of peer device in last connection"),
    ]:
        if not re.search(declaration, headers[header]):
            raise ValueError(f"Recheck the SDK contract in {header}")

    # Compare only what the documented callback and subsequent queue consumers observe.
    def view(producer, receiver):
        _, index, _, data = producer
        current_peer, current_index, current_generation = receiver
        return ((index, data, current_peer, current_index, current_generation), (data, len(data)))

    data = b"same reading"
    current = ("enrolled", 2, 12)
    live = (*current, data)
    old = ("other", 2, 11, data)
    if live[:3] == old[:3] or view(live, current) != view(old, current):
        raise AssertionError("Index reuse counterexample changed")
    print(
        "Writer comparison: two hypothetical producers, identical callback plus current-table lookup and parser inputs."
    )
    print(
        "SDK contracts: write index, per-index encryption, stored-device slot, last-link bond status."
    )


def run(args, cwd, **kwargs):
    return subprocess.run([str(x) for x in args], cwd=cwd, check=True, timeout=15, **kwargs)


def output(args, cwd):
    return run(args, cwd, capture_output=True, text=True).stdout


def obj_evidence(obj, size, nm, dump, arch, work):
    sizes = {
        k: int(v)
        for k, v in re.findall(r"^(\.[\w.]+)\s+(\d+)\s+", output([size, "-A", obj], work), re.MULTILINE)
    }
    code = sum(v for k, v in sizes.items() if k.startswith((".text", ".rodata", ".literal")))
    static = sum(v for k, v in sizes.items() if k.startswith((".bss", ".data", ".sdata", ".sbss")))
    undef = output([nm, "-u", obj], work).strip()
    dis = output([dump, "-d", obj], work).lower()
    want = ("ldrex", "strex") if arch == "arm" else ("s32c1i",)
    ins = [m for m in want if re.search(r"\b" + m + r"\b", dis)]
    print(
        f"{arch} module: {code} B code/constants, {static} B static writable, 4 B per word; "
        f"atomic instructions={','.join(ins) or 'none'}; undefined={undef or 'none'}",
        flush=True,
    )
    if len(ins) != len(want) or undef:
        raise ValueError("Per-target local lock-free operation not established")
    frames = [int(row.split("\t")[1]) for row in (work / (arch + ".su")).read_text().splitlines()]
    print(f"{arch} largest compiler-reported module frame: {max(frames)} B")


def main():
    reference_check()
    writer_boundary()
    linker = runpy.run_path(str(LAB / "v46-custom-fw/prototype/arm-board/build.py"))["find_linker"]()
    prefix = os.environ.get("XTENSA_PREFIX", "xtensa-esp32-elf")
    llvm = (
        Path(output(["xcrun", "--find", "llvm-objdump"], HERE).strip()).parent
        if shutil.which("xcrun")
        else Path(shutil.which("llvm-objdump")).parent
    )
    flags = [
        "-std=c11",
        "-Os",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-ffreestanding",
        "-fno-builtin",
        "-fstack-usage",
    ]
    with TemporaryDirectory(prefix="climate-publication-OFFLINE-") as directory:
        work = Path(directory)
        arm = ["clang", "--target=arm-none-eabi", "-mcpu=cortex-m3", "-mthumb"]
        for src, obj in [
            ("publication", "arm"),
            ("arm_start", "entry"),
            ("test_publication", "arm_test"),
        ]:
            run([*arm, *flags, "-c", HERE / (src + ".c"), "-o", obj + ".o"], work)
        obj_evidence("arm.o", llvm / "llvm-size", llvm / "llvm-nm", llvm / "llvm-objdump", "arm", work)
        run(
            [
                linker,
                "-T",
                HERE.parent / "qemu.ld",
                "entry.o",
                "arm_test.o",
                "arm.o",
                "-o",
                "arm.OFFLINE.elf",
            ],
            work,
        )
        run(
            [
                "qemu-system-arm",
                "-M",
                "mps2-an385",
                "-cpu",
                "cortex-m3",
                "-display",
                "none",
                "-serial",
                "none",
                "-monitor",
                "none",
                "-semihosting",
                "-kernel",
                "arm.OFFLINE.elf",
            ],
            work,
        )
        print(
            "Cortex-M3 publication, split-check race, draw snapshot, hidden reset and boot alias controls: PASS",
            flush=True,
        )
        with tarfile.open(SDK) as archive:
            public = archive.extractfile("fr5080/components/btdm/include/gatt_api.h").read()
            (work / "gatt_api.h").write_bytes(public)
        for source, obj in [
            (HERE / "test_ingress.c", "ingress.o"),
            (HERE.parent / "climate.c", "relay.o"),
        ]:
            run([*arm, *flags, "-c", source, "-o", obj], work)
        run(
            [
                *arm,
                *flags,
                "-fshort-enums",
                "-I",
                work,
                "-c",
                HERE / "sdk_observation.c",
                "-o",
                "sdk.o",
            ],
            work,
        )
        run(
            [
                linker,
                "-T",
                HERE.parent / "qemu.ld",
                "entry.o",
                "ingress.o",
                "relay.o",
                "sdk.o",
                "-o",
                "ingress.OFFLINE.elf",
            ],
            work,
        )
        run(
            [
                "qemu-system-arm",
                "-M",
                "mps2-an385",
                "-cpu",
                "cortex-m3",
                "-display",
                "none",
                "-serial",
                "none",
                "-monitor",
                "none",
                "-semihosting",
                "-kernel",
                "ingress.OFFLINE.elf",
            ],
            work,
        )
        print("SDK-typed Cortex-M3 ingress, two queue copies, index reuse: PASS")
        xt = [prefix + "-gcc", "-mabi=windowed", "-mtext-section-literals"]
        for src, obj in [("publication", "xtensa"), ("test_publication", "xtensa_test")]:
            run([*xt, *flags, "-c", HERE / (src + ".c"), "-o", obj + ".o"], work)
        obj_evidence("xtensa.o", prefix + "-size", prefix + "-nm", prefix + "-objdump", "xtensa", work)
        smoke = (HERE.parents[1] / "dsp-v48-native-menu/smoke.S").read_text()
        start, mark, _ = smoke.partition(".section .registration_literal,")
        if not mark or ".incbin" in start:
            raise ValueError("Expected synthetic Xtensa startup only")
        (work / "sim.ld").write_text("""ENTRY(_start)
SECTIONS { .vectors 0x60000000 : { *(.vectors) }
 .start 0x60000400 : { *(.start) }
 .text 0x60010000 : { *(.literal*) *(.text*) *(.rodata*) }
 .data 0x60020000 : { *(.data* .sdata*) } .bss : { *(.bss* .sbss* COMMON) } }
""")
        for local_atomics in (False, True):
            # The second boot changes only the simulated memory policy. Neither
            # boot reads or programs a device. Keep the default fault as a control.
            boot = start
            if local_atomics:
                if start.count("    rsync\n") != 1:
                    raise ValueError("Recheck synthetic startup")
                boot = start.replace(
                    "    rsync\n", "    movi a2, 0x15\n    wsr a2, atomctl\n    rsync\n"
                )
            (work / "start.S").write_text(boot + (HERE / "xtensa_exception.S").read_text())
            run([prefix + "-as", "--no-transform", "start.S", "-o", "start.o"], work)
            run(
                [
                    *xt,
                    "-nostdlib",
                    "-Wl,--no-relax,-T,sim.ld",
                    "start.o",
                    "xtensa_test.o",
                    "xtensa.o",
                    "-o",
                    "dsp.OFFLINE.elf",
                ],
                work,
            )
            args = [
                "qemu-system-xtensa",
                "-M",
                "sim",
                "-cpu",
                "de212",
                "-m",
                "16M",
                "-display",
                "none",
                "-serial",
                "none",
                "-monitor",
                "none",
                "-semihosting",
                "-device",
                "loader,file=dsp.OFFLINE.elf,cpu-num=0",
            ]
            result = subprocess.run(args, cwd=work, capture_output=True, check=False, timeout=5)
            if local_atomics:
                if result.returncode or result.stdout:
                    raise ValueError("Synthetic local-atomics boot failed")
                print("Xtensa de212 with explicitly permitted simulator-local atomics: PASS")
            else:
                if result.returncode != 125 or len(result.stdout) != 12:
                    raise ValueError("Expected the default simulator memory policy control to fault")
                cause, pc, _ = struct.unpack("<III", result.stdout)
                asm = output([prefix + "-objdump", "-d", "dsp.OFFLINE.elf"], work)
                if cause != 3 or not re.search(rf"^\s*{pc:x}:.*\bs32c1i\b", asm, re.MULTILINE):
                    raise ValueError(f"Unexpected exception {cause} at {pc:x}")
                print("Xtensa de212 default boot: observed EXCCAUSE 3 at first local compare-and-swap.")
    reference_check()
    print("Retail ARM, revision 11 DSP and saved layout pins: PASS; placement 5, field 1.")


if __name__ == "__main__":
    main()
