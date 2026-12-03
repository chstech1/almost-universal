"""Stage a Home Assistant local app directory with its exact compiler sources."""

from argparse import ArgumentParser
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new almost_universal_compiler local app directory")
    destination = parser.parse_args().directory.resolve()
    destination.mkdir(parents=True)
    for name in ("Dockerfile", "config.yaml"):
        copy2(ROOT / "firmware/managed" / name, destination / name)
    project = destination / "project"
    for path in ("firmware/dsp-v48-display-check", "firmware/dsp-v48-native-menu"):
        copytree(ROOT / path, project / path, ignore=ignore_patterns("__pycache__", ".DS_Store", "*.zip", "*.elf", "*.bin"))
    for path in ("preflight_send_only.py", "worws_ota.py", "tools/build_send_only.py", "tools/firmware_worker.py",
                 "custom_components/ununiversal_remote/ota_protocol.py", "firmware/managed/icons.json",
                 "images/handheld-splash-240-four-color.png"):
        target = project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        copy2(ROOT / path, target)
