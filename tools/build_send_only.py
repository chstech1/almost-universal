"""Build a saved send-only draft using the verified v4.8 toolchain recipe."""

from argparse import ArgumentParser
from pathlib import Path
from shutil import copytree
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware"
NATIVE = FIRMWARE / "dsp-v48-native-menu"
PATCHES = NATIVE / "patches"
SPLASH = ROOT / "images/handheld-splash-240-four-color.png"


def build(stock, layout, pin, output, prefix):
    def tool(script, *args):
        run([executable, "-uB", script, *args], check=True)

    def apply(work, *series):
        for name in series:
            run(["patch", "--batch", "-F", "0", "-p1", "-d", work, "-i", PATCHES / f"handheld-{name}.patch"],
                check=True)

    with TemporaryDirectory(prefix="almost-universal-build-") as directory:
        work = Path(directory)
        display = work / "display.zip"
        color = work / "color.zip"
        stockops = work / "stockops.OFFLINE.zip"
        fixed = work / "fixed.OFFLINE.zip"
        builder = "firmware/dsp-v48-native-menu/build.py"
        tool(FIRMWARE / "dsp-v48-display-check/build.py", stock, display, "--smoke", "--tool-prefix", prefix)
        tool(NATIVE / "build.py", display, color, "--handheld-color", "--smoke", "--tool-prefix", prefix)
        base, control = work / "base", work / "control"
        copytree(NATIVE, base / "firmware" / NATIVE.name)
        apply(base, "factory-slot.QEMU-ONLY", "full-splash-cut.OFFLINE")
        copytree(base, control)
        apply(control, "splash-bypass-control.OFFLINE", "stock-ops-control.OFFLINE")
        tool(control / builder, color, stock, SPLASH, "--stock-ops-control", "--tool-prefix", prefix,
             "--output", stockops)
        apply(base, "office-controls.OFFLINE")
        tool(base / builder, color, stock, stockops, SPLASH, "--tool-prefix", prefix, "--output", fixed)
        tool(ROOT / "preflight_send_only.py", stock, stockops, fixed)
        apply(base, "activities-header.OFFLINE", "authored-menu.OFFLINE", "authored-r4-visual.OFFLINE",
              "authored-r5.OFFLINE", "authored-r10-office.OFFLINE", "authored-r11-all-actions.OFFLINE", "managed-build",
              "controls-021")
        tool(base / builder, color, stock, stockops, fixed, SPLASH, "--tool-prefix", prefix,
             "--device-package", layout, "--action-pin", pin, "--icon-catalog", FIRMWARE / "managed/icons.json",
             "--output", output)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for arg in ("stock", "layout", "pin", "output"):
        parser.add_argument(arg, type=lambda value: Path(value).resolve())
    parser.add_argument("--tool-prefix", default="xtensa-esp32-elf")
    args = parser.parse_args()
    build(args.stock, args.layout, args.pin, args.output, args.tool_prefix)
