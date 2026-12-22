#!/usr/bin/env python3
"""Read places.EVENTS off FireRed and LeafGreen cartridge ROMs: the events of the bedroom's console and PC and of the TV
downstairs [data/maps/PalletTown_PlayersHouse_*/map.json].

    ./.venv/bin/python tools/frlg/places.py ROM.gba...
"""

import pathlib
import re
import struct
import sys

# x, y, elevation, facing, padding, script [global.fieldmap.h struct BgEvent]
ROOM = re.compile(rb"\x06\0\x05\0\x03\0\0\0(...\x08)\x01\0\x01\0\0\0\0\0(...\x08)\x0b\0\x01\0\0\0\0\0...\x08", re.S)
TV = re.compile(rb"\x06\0\x01\0\0\0\0\0(...\x08)", re.S)
TV_SCRIPT = bytes.fromhex("69210c800200")       # lockall, compare VAR_FACING with DIR_NORTH


def events(rom):
    rooms = list(ROOM.finditer(rom))
    tvs = [m for m in TV.finditer(rom)
           if rom.startswith(TV_SCRIPT, struct.unpack("<I", m[1])[0] - 0x08000000)]
    if len(rooms) != 1 or len(tvs) != 1:
        raise SystemExit(f"{len(rooms)} bedrooms and {len(tvs)} televisions: not a FireRed or LeafGreen ROM")
    found = {"pc": (rooms[0], 2), "console": (rooms[0], 1), "tv": (tvs[0], 1)}
    return {name: (0x08000000 + m.start(k), struct.unpack("<I", m[k])[0]) for name, (m, k) in found.items()}


for path in sys.argv[1:]:
    rom = pathlib.Path(path).read_bytes()
    line = ", ".join(f'"{name}": (0x{at:08X}, 0x{script:08X})' for name, (at, script) in events(rom).items())
    print(f'    "{rom[0xAC:0xB0].decode()}": {{{line}}},')
