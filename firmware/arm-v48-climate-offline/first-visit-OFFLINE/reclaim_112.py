"""Use the project-owned receiver and visit adapter from the pinned 112-sector simulator proof."""

import hashlib
import json
import subprocess

from verify import ARM, DSP, HERE, PLATFORM

ART = PLATFORM["ART"]
RECEIVER = ART / "first-climate-r11-dsp-OFFLINE/receiver.OFFLINE.o"
PROOF = ART / "r11-climate-lifecycle-OFFLINE/placement.QEMU-OFFLINE.elf"
LEDGER = PROOF.parent / "placement-pins.json"
LIFECYCLE = PROOF.parent / "lifecycle.o"
SECTIONS = (".proof_text", ".proof_ro")


def input_pins():
    visit = PLATFORM["LAB"] / "v46-custom-fw/office-light-test/r11-dsp-reclaim"
    files = [
        RECEIVER, LIFECYCLE, PROOF, LEDGER, PLATFORM["STOCK"], PLATFORM["REV11"], PLATFORM["LAYOUT"],
        ART / "WoRWS_freq_app_V48.zip", ART / "handheld-state-0.1.3.OFFLINE.patch",
        ART / "handheld-state-provider-0.1.3.OFFLINE.patch",
        PLATFORM["LAYOUT"].parent / "ha-0.1.16-r11-dsp-pin.json",
        visit / "first_visit_dsp.c", visit / "first_visit_dsp.h", DSP / "receiver.c", DSP / "receiver.h",
        DSP.parent / "dsp-v48-native-menu/smoke.S", ARM / "climate.c", ARM / "climate.h",
        ARM / "qemu.ld", ARM / "publication-proof/arm_start.c", ARM / "publication-proof/verify.py",
        ARM / "test_offline.py",
    ]
    files.extend(HERE / name for name in ("verify.py", "paired.py", "reclaim_112.py", "binding.c", "binding.h",
                                          "round_trip.c", "test_cold.c", "test_binding.c"))
    root = PLATFORM["LAB"].parents[1]
    return "\n".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root)}"
                     for p in sorted(files)) + "\n"


def prepare(work):
    for path, pin in [
        (RECEIVER, "2e34b8e75302edc5d27656f28cd52c2b74479a20144928ddefea765518006166"),
        (LIFECYCLE, "3c23b1a97a9b54ae2550ab1fe412d6cff60895a628406912c8b01d61a35e549f"),
        (PROOF, "17626928d54c8d6d54cfd2bb69c1cb7545931363c54ed3ed30ea74ea43fe4110"),
        (LEDGER, "c63df9f8ca7e13672fc3c307aafda3c8be3c3554ec8144da41927d464dc1d7ec"),
    ]:
        if hashlib.sha256(path.read_bytes()).hexdigest() != pin:
            raise ValueError(f"Unexpected 112-sector input: {path.name}")
    ledger = json.loads(LEDGER.read_bytes())
    image = ledger["virtual_placement_image"]
    if (image["bytes"], image["sectors"]) != (458540, 112):
        raise ValueError("Expected the in-image 112-sector placement witness")
    (work / "placed_receiver.o").write_bytes(RECEIVER.read_bytes())
    (work / "placed_ui.o").write_bytes(LIFECYCLE.read_bytes())
    rules = []
    for section, selector in zip(SECTIONS, (".literal* .text*", ".rodata*")):
        slot = ledger["placement"][section[1:]]
        offset = int(slot["offset"], 16)
        if offset + slot["bytes"] > image["bytes"]:
            raise ValueError("Receiver section exceeds the approved member")
        sim_address = 0x60000000 + offset
        rules.append(f"{section} {sim_address:#x} : {{ placed_receiver.o({selector}) placed_ui.o({selector}) }}")
    return "\n".join(rules)


def section_bytes(path, prefix):
    listing = subprocess.check_output([prefix + "-objdump", "-h", path], text=True)
    elf = path.read_bytes()
    result = {}
    for row in listing.splitlines():
        fields = row.split()
        if len(fields) < 7 or fields[1] not in SECTIONS:
            continue
        size, vma, _, offset = (int(s, 16) for s in fields[2:6])
        result[fields[1]] = (vma, elf[offset:offset + size])
    if set(result) != set(SECTIONS):
        raise ValueError(f"Missing receiver sections in {path.name}")
    return result


def check(elf, prefix):
    rebuilt = section_bytes(elf, prefix)
    if rebuilt != section_bytes(PROOF, prefix):
        raise ValueError("Receiver addresses or bytes differ from the 112-sector simulator")
    for name, (_, data) in rebuilt.items():
        print(f"PASS 112-sector simulator {name}, {len(data)} identical bytes, "
              f"SHA-256 {hashlib.sha256(data).hexdigest()}")
