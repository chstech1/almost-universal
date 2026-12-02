"""Build the isolated Cortex-M3 object and MPS2 fixture. No retail code enters the link."""
from hashlib import sha256
from pathlib import Path
from subprocess import run
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROOF = ROOT / "analysis/universal-remote/v48/climate-proof"
STOCK = PROOF.parent / "ARM.bin"
PIN = "71a2b1e4a022df90f8ea4202150d8f41b20bb75d8cc879b0ce74c50f7becb7fe"
OUTPUT = HERE / "OFFLINE"

def build():
    if sha256(STOCK.read_bytes()).hexdigest() != PIN:
        raise ValueError("Unexpected reference ARM member")
    if OUTPUT.is_symlink():
        raise ValueError("Expected local output directory")
    OUTPUT.mkdir(exist_ok=True)
    linker = runpy.run_path(str(PROOF.parents[1] / "v46-custom-fw/prototype/arm-board/build.py"))["find_linker"]()
    flags = ["clang", "--target=arm-none-eabi", "-mcpu=cortex-m3", "-mthumb", "-std=c11", "-Os",
             "-ffreestanding", "-fno-builtin", "-fstack-usage", "-fno-unwind-tables",
             "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=256"]
    for name in ("climate", "qemu_fixture"):
        run([*flags, "-c", HERE / (name + ".c"), "-o", name + ".o"], cwd=OUTPUT, check=True)
    run([linker, "-T", HERE/"qemu.ld", "-Map=climate-mps2.map", "--no-undefined",
         "climate.o", "qemu_fixture.o", "-o", "climate-mps2.OFFLINE.elf"], cwd=OUTPUT, check=True)
    if sha256(STOCK.read_bytes()).hexdigest() != PIN:
        raise ValueError("Reference ARM member changed")
    return OUTPUT / "climate-mps2.OFFLINE.elf"

if __name__ == "__main__":
    print(build())
