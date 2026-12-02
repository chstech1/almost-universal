"""Verify the single fixed-profile send-only DSP and its stock rollback offline."""

import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile

import worws_ota as ota


SIZE = 458_540
SECTORS = 112
BASELINE = (
    "9e2c5dfd15a6376a1d2b16754db5942615dd838d366fdcf23e472b91846407a4",
    "a2ab84a42622850d866f86ab26825e5eea0fd94a6514d1ce1bafffde05d2645e",
    0x90CC4239,
)
FIXED_DSP = (
    "b887ffddbef82a7ff78b23ee867b2424d2ce530754de32ffa82d76d3d9d3263c",
    "a114b96b245cd891562b7a6fb0956d62cedeb2231722ad3a7bfc270636517293",
    0xD863C472,
)
# Exact member-relative intervals from the original fixed-profile verification.
EDIT_RANGES = (
    (0x050F4, 0x050F7),  # Input report hook
    (0x0FF35, 0x0FF38),  # First-press hook
    (0x271A4, 0x27405),  # Retired Audio handler
    (0x2A884, 0x2C3DA),  # Retired factory display constructor
    (0x2CA24, 0x2CC85),  # Retired Fan handler
    (0x3164F, 0x31652),  # Setup-label hook
    (0x64864, 0x64868),  # Fan page pointer
    (0x6486C, 0x64870),  # Audio page pointer
)


def pinned_dsp(path, pins, label):
    digest, images = ota.load_package(path)
    if digest != pins[0] or set(images) != {"DSP.bin"}:
        raise ota.OtaError(f"Expected the exact {label} ZIP containing only DSP.bin")
    dsp = images["DSP.bin"]
    if (len(dsp), sha256(dsp).hexdigest(), ota.firmware_crc(dsp)) != (SIZE, pins[1], pins[2]):
        raise ota.OtaError(f"The {label} DSP failed its length, hash or CRC check")
    return dsp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path, help="original stock v4.8 rollback ZIP")
    parser.add_argument("baseline", type=Path, help="locally rebuilt stockops.OFFLINE.zip")
    parser.add_argument("firmware", type=Path, help="locally rebuilt fixed-profile DSP ZIP")
    args = parser.parse_args()
    try:
        stock_digest, stock, res_address = ota.deployment_package(args.stock)
        baseline = pinned_dsp(args.baseline, BASELINE, "stock-operations control")
        dsp = pinned_dsp(args.firmware, FIXED_DSP, "send-only release")
        page_size = ota.PAGE_SIZE
        if res_address != 0 or any((size + page_size - 1) // page_size != SECTORS
                                   for size in (len(stock["DSP.bin"]), len(dsp))):
            raise ota.OtaError("Expected the full stock rollback and the original 112-sector DSP range")
        end = 0
        for start, stop in (*EDIT_RANGES, (SIZE, SIZE)):
            if baseline[end:start] != dsp[end:start]:
                raise ota.OtaError(f"Unexpected DSP changes in [{end:#x}, {start:#x})")
            end = stop
    except (ota.OtaError, OSError, EOFError, RuntimeError, BadZipFile) as error:
        parser.exit(1, f"Error: {error}\n")
    print(f"Stock rollback verified {stock_digest}")
    print(f"Fixed DSP verified {SIZE:,} bytes, {SECTORS} sectors, CRC {FIXED_DSP[2]:08x}")
    print(f"Fixed DSP ZIP SHA-256 {FIXED_DSP[0]}")
    print("Offline verification complete. Installation status is unverified.")


if __name__ == "__main__":
    main()
