"""Run the new ARM binding and the new DSP receiver in two concurrent QEMU processes."""

from contextlib import ExitStack
import hashlib
import os
import select
import struct
import subprocess
import sys
import time

from verify import ARM, DSP, HERE, PLATFORM


def build(work, arm_flags, linker, reclaim=False):
    arm_obj = work / "round-arm.o"
    visit_flags = ["-DRECLAIM_112_VISIT"] if reclaim else []
    subprocess.run([*arm_flags, *visit_flags, "-I", work, "-c", HERE / "round_trip.c", "-o", arm_obj], check=True)
    arm_elf = work / "paired-arm.OFFLINE.elf"
    subprocess.run([linker, "-T", ARM / "qemu.ld", "arm_start.OFFLINE.o", "climate.OFFLINE.o",
                    "binding.OFFLINE.o", arm_obj, "-o", arm_elf], cwd=work, check=True)
    prefix = os.environ.get("XTENSA_PREFIX", "xtensa-esp32-elf")
    startup, separator, _ = (DSP.parent / "dsp-v48-native-menu/smoke.S").read_text().partition(
        ".section .registration_literal,")
    if not separator or ".incbin" in startup:
        raise ValueError("Expected only synthetic Xtensa startup")
    for name, fd, op in [("read", 0, 3), ("write", 1, 4)]:
        startup += f"""
    .section .text,"ax",@progbits
    .p2align 2
    .global fixture_{name}
fixture_{name}:
    entry a1, 32
    mov.n a5, a3
    mov.n a4, a2
    movi.n a3, {fd}
    movi.n a2, {op}
    simcall
    retw.n
"""
    (work / "pair.S").write_text(startup)
    placement = ""
    dsp_sources = [DSP / "receiver.c"]
    if reclaim:
        import reclaim_112
        placement = reclaim_112.prepare(work)
        visit = PLATFORM["LAB"] / "v46-custom-fw/office-light-test/r11-dsp-reclaim"
        dsp_sources = ["-I", visit, "-I", DSP, "placed_receiver.o", "placed_ui.o"]
    (work / "pair.ld").write_text("""ENTRY(_start)
SECTIONS { .vectors 0x60000000 : { *(.vectors) } .start 0x60000400 : { *(.start) }
""" + placement + """
 .text 0x60010000 : { *(.literal*) *(.text*) *(.rodata*) }
 .data 0x60020000 : { *(.data* .sdata*) } .bss : { *(.bss* .sbss* COMMON) } }
""")
    subprocess.run([prefix + "-as", "--no-transform", "pair.S", "-o", "pair.o"], cwd=work, check=True)
    dsp_elf = work / ("paired-dsp-112.OFFLINE.elf" if reclaim else "paired-dsp.OFFLINE.elf")
    subprocess.run([prefix + "-gcc", "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror", "-mabi=windowed",
                    "-mtext-section-literals", "-nostdlib", "-Wl,--no-relax,-T,pair.ld", "-I", work, "pair.o",
                    *visit_flags, HERE / "round_trip.c", *dsp_sources, "-lc", "-lgcc", "-o", dsp_elf],
                   cwd=work, check=True)
    if reclaim:
        reclaim_112.check(dsp_elf, prefix)
    return arm_elf, dsp_elf


def read_exact(process, size):
    data = bytearray()
    end = time.monotonic() + 5
    while len(data) < size:
        if not select.select([process.stdout], [], [], max(0, end - time.monotonic()))[0]:
            raise TimeoutError(f"No simulator response for {size}-byte record")
        piece = os.read(process.stdout.fileno(), size - len(data))
        if not piece:
            raise RuntimeError(f"Short simulator record ({len(data)}/{size})")
        data.extend(piece)
    return bytes(data)


def send(process, data):
    process.stdin.write(data)
    process.stdin.flush()


def run(work, arm_flags, linker, reclaim=False):
    arm_elf, dsp_elf = build(work, arm_flags, linker, reclaim)
    files = ["--include=custom_components/ununiversal_remote/" + f for f in ("view_state.py", "state_protocol.py")]
    for name, pin in [("state", "2d609c58414073679bd9b5fa028bf0075939af36db61f37478c818d32a0cf336"),
                      ("state-provider", "7061cc554a6e0d59960f327915d0ecd1205c954711a180daf8578a0347ebd8ee")]:
        patch = PLATFORM["ART"] / f"handheld-{name}-0.1.3.OFFLINE.patch"
        if hashlib.sha256(patch.read_bytes()).hexdigest() != pin:
            raise ValueError("Unexpected provider fixture")
        subprocess.run(["git", "apply", "--whitespace=nowarn", *files, patch], cwd=work, check=True)
    sys.path[:0] = [str(ARM), str(work / "custom_components")]
    from ununiversal_remote import state_protocol, view_state
    from test_offline import RelayTest
    provider = RelayTest()
    provider.provider, provider.wire = view_state, state_protocol
    args = ["-display", "none", "-serial", "none", "-monitor", "none"]
    for value, unit, label, available, unit_code, tenths in [
        (66, "°F", "66.0°F", 1, 2, 660), (-0.5, "°C", "-0.5°C", 1, 1, -5),
        (None, "°F", "Unavailable", 0, 0, 0)
    ]:
        with ExitStack() as stack:
            def start(command):
                p = stack.enter_context(subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE))
                stack.callback(p.kill)
                return p
            arm = start(["qemu-system-arm", "-M", "mps2-an385", "-cpu", "cortex-m3", *args,
                         "-chardev", "stdio,id=io,signal=off", "-semihosting-config",
                         "enable=on,target=native,chardev=io", "-kernel", arm_elf])
            dsp = start(["qemu-system-xtensa", "-M", "sim", "-cpu", "de212", "-m", "16M", *args,
                         "-semihosting", "-device", f"loader,file={dsp_elf},cpu-num=0"])
            if reclaim:
                send(arm, read_exact(dsp, 4))  # DSP's deliberate opening
                send(dsp, read_exact(arm, 4))  # ARM's assigned visit
            send(arm, read_exact(dsp, 36))
            logical = provider.project(read_exact(arm, 14), value, unit)
            send(arm, bytes([len(logical)]) + logical)
            length = read_exact(arm, 1)
            outgoing = read_exact(arm, length[0])
            if outgoing != logical:
                raise ValueError("Changed snapshot at ARM handoff")
            send(dsp, length + outgoing)
            expected = label.encode() + b"\0"
            if read_exact(dsp, len(expected)) != expected:
                raise ValueError("Wrong DSP paint callback text")
            send(arm, read_exact(dsp, 26))
            receipt = struct.pack("<16sIHBBh", bytes(range(1, 17)), 1, 0, available, unit_code, tenths)
            if read_exact(arm, 26) != receipt or arm.wait(timeout=3) or dsp.wait(timeout=3):
                raise ValueError("Incomplete apply or duplicate receipt")
        print(f"PASS separate ARM and Xtensa processes, one post-OPEN provider read, {label}, one APPLIED")
    return arm_elf, dsp_elf
