"""Process Home Assistant's send-only firmware build queue on a shared volume."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
from subprocess import STDOUT, TimeoutExpired, run
import sys
from time import sleep, time
from zipfile import BadZipFile

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = run_path(str(ROOT / "custom_components/ununiversal_remote/ota_protocol.py"))


def write_result(job, result):
    pending = job / "result.tmp"
    pending.write_text(json.dumps(result), encoding="utf-8")
    pending.replace(job / "result.json")


def build(share, job, prefix):
    output = job / "firmware.zip"
    try:
        request = json.loads((job / "request.json").read_bytes())
        if request["expires"] < time():
            raise ValueError("This queued request expired. Start a new build in Home Assistant.")
        stock = share / "stock.zip"
        stock_hash, _ = PROTOCOL["load_package"](stock)
        if stock_hash != PROTOCOL["STOCK_V48_SHA256"]:
            raise ValueError("Supply the verified, unmodified v4.8 stock ZIP as stock.zip.")
        write_result(job, {"status": "building", "detail": "Compiling and checking the DSP in QEMU"})
        pin = json.loads((job / "pin.json").read_bytes())
        output.unlink(missing_ok=True)
        log = job / "build.log"
        with log.open("wb") as stream:
            result = run(
                [sys.executable, "-B", ROOT / "tools/build_send_only.py", stock, job / "layout.json",
                 job / "pin.json", output, "--tool-prefix", prefix],
                cwd=ROOT, stdout=stream, stderr=STDOUT, timeout=240, check=False,
            )
        if result.returncode:
            # Show the error from the compiler before its Python subprocess wrapper.
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 8192))
                tail = stream.read().decode("utf-8", errors="replace")
            diagnostic, wrapper, _ = tail.rpartition("\nTraceback (most recent call last):")
            lines = [line for line in (diagnostic if wrapper else tail).strip().splitlines()
                     if not line.startswith("patching file ")]
            raise ValueError("Firmware build failed. " + "\n".join(lines[-6:])[-1000:])
        digest, images = PROTOCOL["load_package"](output)
        if set(images) != {"DSP.bin"} or len(images["DSP.bin"]) != 458_540:
            raise ValueError("The compiled package did not pass the DSP-only size check.")
        package = {"status": "ready", "detail": "DSP build and QEMU checks passed",
                   "layout_sha256": pin["layout_sha256"], "tag": pin["tag"], "sha256": digest,
                   "dsp_sha256": sha256(images["DSP.bin"]).hexdigest()}
        write_result(job, package)
    except TimeoutExpired:
        write_result(job, {"status": "failed", "detail": "The firmware compiler exceeded four minutes."})
    except (OSError, ValueError, KeyError, TypeError, BadZipFile, PROTOCOL["OtaError"]) as error:
        write_result(job, {"status": "failed", "detail": str(error)})


def serve(share, prefix, once=False):
    jobs = share / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    while True:
        (share / "worker-v2").touch()
        for request in sorted(jobs.glob("*/request.json")):
            job = request.parent
            result = job / "result.json"
            if not result.exists() or json.loads(result.read_bytes()).get("status") == "building":
                build(share, job, prefix)
                (share / "worker-v2").touch()
        if once:
            return
        sleep(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--share", type=Path, default=Path("/share/almost-universal"))
    parser.add_argument("--tool-prefix", default="xtensa-esp32-elf")
    parser.add_argument("--once", action="store_true", help="Process queued builds and exit")
    args = parser.parse_args()
    serve(args.share.resolve(), args.tool_prefix, args.once)
