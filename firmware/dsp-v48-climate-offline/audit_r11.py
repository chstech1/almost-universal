"""Check the exact r11 executable boundaries and Climate glyphs from pinned archives."""

from hashlib import sha256
from pathlib import Path
from struct import unpack_from
import sys
from zipfile import ZipFile


stock_zip, r11_zip = map(Path, sys.argv[1:])
assert sha256(stock_zip.read_bytes()).hexdigest() == "dac9677e93d4190dccc25498971ad146fee4d8217b6f866138266c088e4ca44e"
assert sha256(r11_zip.read_bytes()).hexdigest() == "1e7d509a03c54477b0774e3b520d82261d4b49d7d51d3a3b0e092694efae237b"
with ZipFile(stock_zip) as files:
    stock = files.read("DSP.bin")
    resources = files.read("RES.bin")
with ZipFile(r11_zip) as files:
    assert files.namelist() == ["DSP.bin"]
    dsp = files.read("DSP.bin")
assert (len(dsp), sha256(dsp).hexdigest()) == (
    458540, "5c50437fcf7d69641195ca7fccc629013caac214208b5056b17b94cf00162900")

# Only the existing word at the end of the initialized RAM area is available
# to the authored menu. The patched zero start includes that word.
assert unpack_from("<I", dsp)[0] == unpack_from("<I", stock)[0] == 0x2001FC48
assert unpack_from("<8I", dsp, 0x1E6E4) == (
    0x18342C, 0x183000, 0x200644B8, 0xA5F30, 0x9B000, 0x200648E4, 0x1D0F80, 0x18342C)
assert stock[0x1E6E4:0x1E700] == dsp[0x1E6E4:0x1E700]
assert unpack_from("<I", stock, 0x1E700)[0] == 0x183430
assert stock[0x648E4:0x6F814] == dsp[0x648E4:0x6F814]
assert unpack_from("<II", dsp, 0x65278) == (0x183570, 0x2A800)

for name, end, free in (
    ("factory", 0x2C3DA, 10),
    ("Audio", 0x27405, 1),
    ("Fan", 0x2CC85, 14),
    ("shell", 0x20F4B, 11),
):
    assert dsp[end - free:end] == bytes([255]) * free
    print(f"{name} interval remaining: {free} B")
print(f"Tail in existing 112-sector extent: {0x70000 - len(dsp)} B")

# Check both contiguous stock maps used by the linked VALUE_RULE font,
# including the Latin-1 degree sign outside the baseline renderer's ASCII test.
base = 0x20100000
assert unpack_from("<I", dsp, 0x6463C)[0] == base
descriptor = unpack_from("<I", resources, 4)[0] - base
assert descriptor == 0x16CC6C
bitmap, metrics, cmaps = unpack_from("<III", resources, descriptor)
maps = []
for i in (1, 2):
    start, count, first, _, _, _, kind, _ = unpack_from("<IHHIIHBB", resources, cmaps - base + 20*i)
    assert kind == 2
    maps.append((start, count, first))
assert maps == [(32, 95, 27), (160, 96, 122)]
for text in ("68.0°F", "-0.5°C", "-999.9°C", "Unavailable"):
    advance = 0
    for letter in text:
        code = ord(letter)
        start, _, first = next(row for row in maps if row[0] <= code < row[0] + row[1])
        offset, width, w, h, x, y = unpack_from(
            "<IIHHhh", resources, metrics - base + 16*(first + code - start))
        assert width and w and h and 0 <= 27 - h - y and 27 - y <= 42
        end = bitmap - base + offset + (w*h + 1)//2
        assert end <= len(resources) and any(resources[bitmap - base + offset:end])
        assert 0 <= x and advance + x + w <= 212
        advance += (width + 8)//16
    print(f"Climate value {text}: {advance} px in 212 px")
