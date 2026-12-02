#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/../../.."
proof=$PWD/ununiversal-remote/firmware/dsp-v48-climate-offline
arm=$PWD/ununiversal-remote/firmware/arm-v48-climate-offline
fw=$PWD/artifacts/universal-remote
notes=$PWD/analysis/universal-remote/v46-custom-fw/office-light-test
stock=$fw/WoRWS_freq_app_V48.zip
r11=$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-AUTHORED-R11-ALL-ACTIONS.OFFLINE.zip
layout=$notes/ha-0.1.16-r11-layout.private.json
pin=$notes/ha-0.1.16-r11-dsp-pin.json
prefix=${XTENSA_PREFIX:-"$HOME/Library/Arduino15/packages/esp32/tools/esp-x32/2507/bin/xtensa-esp32-elf"}
work=$(mktemp -d "${TMPDIR:-/tmp}/dsp-climate-r11.XXXXXXXX")
source=$work/firmware/dsp-v48-native-menu
printf 'OFFLINE scratch: %s\n' "$work"
shasum -a 256 "$stock" "$r11" "$layout" "$pin" > "$work/before.sha256"
mkdir -p "$work/firmware/arm-v48-climate-offline"
cp -R ununiversal-remote/firmware/dsp-v48-native-menu "$source"
cp "$arm/climate.h" "$work/firmware/arm-v48-climate-offline/"
for name in handheld-factory-slot.QEMU-ONLY handheld-full-splash-cut.OFFLINE \
    handheld-office-controls.OFFLINE handheld-activities-header.OFFLINE \
    handheld-authored-menu.OFFLINE handheld-authored-r4-visual.OFFLINE \
    handheld-authored-r5.OFFLINE handheld-authored-r10-office.OFFLINE \
    handheld-authored-r11-all-actions.OFFLINE; do
    patch -s -F 0 -p1 -d "$work" -i "$fw/$name.patch"
done
cp "$proof/receiver.c" "$proof/receiver.h" "$proof/r11_fixture.inc" "$source/"
python3 -B - "$source" <<'PY'
from pathlib import Path
import sys

source = Path(sys.argv[1])
smoke = source / "smoke.c"
text = smoke.read_text()
before = "static int check_authored_navigation(void)"
after = "    checked = check_authored_navigation();\n    if (checked)\n        return checked;\n"
assert text.count(before) == text.count(after) == 1
text = text.replace(before, '#include "r11_fixture.inc"\n\n' + before)
text = text.replace(after, after + '    checked = check_climate_handoff();\n    if (checked)\n        return checked;\n')
smoke.write_text(text)
build = source / "build.py"
text = build.read_text()
needle = '    records = status.stdout\n'
assert text.count(needle) == 1
destination = str(source.parents[1] / "dsp-climate-r11.QEMU-OFFLINE.elf")
text = text.replace(needle, f'    Path({destination!r}).write_bytes((work / "menu.elf").read_bytes())\n' + needle)
build.write_text(text)
PY
"$prefix-gcc" -c -Os -std=c11 -Wall -Wextra -Werror -ffreestanding -fno-stack-protector \
    -mabi=windowed -mtext-section-literals -mno-longcalls -fstack-usage \
    -o "$work/receiver.OFFLINE.o" "$source/receiver.c"
"$prefix-size" -A "$work/receiver.OFFLINE.o"
test -z "$("$prefix-nm" -u "$work/receiver.OFFLINE.o")"
"$prefix-objdump" -d "$work/receiver.OFFLINE.o" > "$work/receiver.asm"
if awk '/[[:space:]](mul16u|mul16s|mull|quou|quos|remu|rems)[[:space:]]/ { found=1 } END { exit !found }' "$work/receiver.asm"; then
    exit 1
fi

python3 -B "$source/build.py" \
    "$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-COLOR.CANDIDATE.zip" "$stock" \
    "$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-STOCK-OPS-CONTROL.OFFLINE.zip" \
    "$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-OFFICE-CONTROLS.OFFLINE.zip" \
    "$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-ACTIVITIES-HEADER.OFFLINE.zip" \
    ununiversal-remote/images/handheld-splash-240-four-color.png --tool-prefix "$prefix" \
    --deployed-r4 "$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-AUTHORED-R4.OFFLINE.zip" \
    --deployed-visual "$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-AUTHORED-R4-VISUAL.OFFLINE.zip" \
    --deployed-r5 "$fw/WoRWS-v4.8-DSP-ALMOST-UNIVERSAL-AUTHORED-R5.OFFLINE.zip" \
    --icon-catalog ununiversal-remote/docs/design/menu-icons.json --device-package "$layout" \
    --package-sha256 36469c94c7fc8e0ea85fa8719861e05379e0905cee9a9ecca4ae9bc3602b3194 \
    --action-pin "$pin" --event-fixture "$work/r11-frames.json" > "$work/qemu.log" 2>&1 || {
        tail -30 "$work/qemu.log"
        exit 1
    }
tail -2 "$work/qemu.log"
grep -q 5c50437fcf7d69641195ca7fccc629013caac214208b5056b17b94cf00162900 "$work/qemu.log"
cmp "$work/r11-frames.json" "$notes/authored-r11-all-actions-events.json"
python3 -B "$proof/audit_r11.py" "$stock" "$r11"
python3 -B analysis/universal-remote/v46-custom-fw/app_label_control.py "$stock" "$r11" \
    --profile authored-r11-all-actions > "$work/r11-preflight.log"
shasum -a 256 -c "$work/before.sha256"
shasum -a 256 "$work/receiver.OFFLINE.o" "$work/dsp-climate-r11.QEMU-OFFLINE.elf"
