#!/usr/bin/env python3
"""The ROM blocks a cartridge needs to come back to Mystery Gift after a cut stream, measured in mGBA.

    ./.venv/bin/python tools/rse/return_blocks.py --save GAME.sav --corrupted EMERALD_BESIDE.sav --all --write
    ./.venv/bin/python tools/rse/return_blocks.py --save GAME.sav --corrupted EMERALD_BESIDE.sav --cart BPRF --png f.png

Every block of 0x08000000 read by the CPU, a DMA or the BIOS counts, over: the link error screen, a boot,
the whole intro and title screen, the main menu, the "save file is corrupted" message (`--corrupted`: a
save whose newer slot is Emerald's) and Mystery Gift down to Friend, with no Wonder Card and with each
card design. Look at the pictures: every one has to show its
screen. docs/rse_switch_build.md, The way back after a cut stream.
"""
import argparse
import concurrent.futures
import ctypes
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from pokeldn.frlg.rom import builds  # noqa: E402
from pokeldn.frlg.save import save_inject  # noqa: E402
from tools.frlg import mgba_run  # noqa: E402
from tools.rse.live_blocks import rom_path  # noqa: E402

JSON = "pokeldn/frlg/data/rom_return_blocks.json"
NOTE = ("4 KB blocks of the cartridge that the link error screen, the boot, the intro, the main menu and "
        "Mystery Gift read; tools/rse/return_blocks.py, docs/rse_switch_build.md, The way back after a cut stream")
LINK_ERROR_WINDOWS = struct.pack("<BBBBBBH", 0, 0, 0, 30, 5, 15, 2)     # sLinkErrorWindowTemplates [src/link.c:213]

RFU_ID = struct.pack("<I", 0x8001)         # mGBA has no wireless adapter: its answer, 0, has to be the id asked for
CARD_SIZE, CARD_STYLES = 332, 8            # sCardGraphics [src/mystery_gift_show_card.c:150]

mgba_run.SHIM += r"""
static unsigned char seen[0x1000];
static struct ARMMemory real;
static void mark(unsigned a) { if ((a >> 24) >= 8 && (a >> 24) < 0xE) seen[(a >> 12) & 0xFFF] = 1; }
static uint32_t load32(struct ARMCore *c, uint32_t a, int *n) { mark(a); return real.load32(c, a, n); }
static uint32_t load16(struct ARMCore *c, uint32_t a, int *n) { mark(a); return real.load16(c, a, n); }
static uint32_t load8(struct ARMCore *c, uint32_t a, int *n) { mark(a); return real.load8(c, a, n); }
static uint32_t loads(struct ARMCore *c, uint32_t a, int regs, enum LSMDirection d, int *n) {
    mark(a);
    mark(a + 4 * __builtin_popcount(regs) - 4);
    return real.loadMultiple(c, a, regs, d, n);
}
void gba_watch(struct mCore *core) {
    struct ARMCore *c = core->cpu;
    real = c->memory;
    c->memory.load32 = load32, c->memory.load16 = load16, c->memory.load8 = load8, c->memory.loadMultiple = loads;
    memset(seen, 0, sizeof seen);
}
void gba_watched(struct mCore *core, int frames, unsigned keys) {
    struct ARMCore *c = core->cpu;
    core->setKeys(core, keys);
    while (frames--) {
        unsigned frame = core->frameCounter(core);
        while (core->frameCounter(core) == frame) { core->step(core); mark(c->gprs[15]); mark(c->gprs[15] - 4); }
    }
}
void *gba_seen(void) { return seen; }
"""


class Watched(mgba_run.Gba):
    def __init__(self, rom, save):
        super().__init__(rom, save)
        lib = self._lib
        lib.gba_watch.argtypes = [ctypes.c_void_p]
        lib.gba_watched.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint]
        lib.gba_seen.restype = ctypes.c_void_p
        lib.gba_watch(self.core)

    def run(self, frames=1, keys=0):
        self._lib.gba_watched(self.core, frames, keys)

    def tap(self, key, after=60):
        self.run(6, key)
        self.run(after)

    def blocks(self):
        return {n for n, hit in enumerate(ctypes.string_at(self._lib.gba_seen(), 0x1000)) if hit}


def link_error(rom):
    """-> (CB2_LinkError, gWirelessCommType): the function whose pool names the error screen's windows,
    and the first byte it tests."""
    pool = rom.index(struct.pack("<I", 0x08000000 + rom.index(LINK_ERROR_WINDOWS)))
    start = next(at for at in range(pool & ~1, 0, -2) if rom[at + 1] == 0xB5)
    for at in range(start, pool, 2):
        op = rom[at] | rom[at + 1] << 8
        following = rom[at + 2] | rom[at + 3] << 8
        if op & 0xF800 == 0x4800 and following & 0xFFC0 == 0x7800:          # ldr rX, =byte; ldrb rY, [rX]
            where = (at + 4 & ~3) + (op & 0xFF) * 4
            return 0x08000000 + start, struct.unpack_from("<I", rom, where)[0]
    raise ValueError("no byte test in CB2_LinkError")


def measure(code, save, corrupted):
    """-> (blocks, pictures) of one cartridge."""
    m, path, blocks, pictures = mgba_run, rom_path(code), set(), []
    with open(path, "rb") as handle:
        rom = handle.read()

    def shot(gba):
        blocks.update(gba.blocks())
        pictures.append(gba.rgb())

    def main_menu(gba):
        gba.run(200)
        for _ in range(6):
            gba.tap(m.START)

    def mystery_gift(gba):
        gba.tap(m.DOWN)
        gba.tap(m.DOWN)
        gba.tap(m.A, 200)

    gba = Watched(path, corrupted)
    main_menu(gba)
    gba.run(400)
    shot(gba)
    gba.tap(m.A, 200)
    if code[3] in "EI":
        gba.tap(m.A, 200)                                                       # a second page in English and Italian
    shot(gba)

    for style in [None, *range(CARD_STYLES)]:
        gba = Watched(path, save)
        for at in range(0, 0x20000, 4):
            if rom[at:at + 4] == RFU_ID:
                gba.write(0x08000000 + at, bytes(4))
        main_menu(gba)
        block1 = gba.u32(builds.for_game_code(code).sb1ptr)
        card = bytearray(CARD_SIZE)
        if style is not None:
            card[:8] = struct.pack("<HHI", 1000, 1, 1)
            card[8] = style << 2
        crc = 0 if style is None else save_inject.crc16(bytes(card))
        gba.write(block1 + save_inject.MYSTERYGIFT_CARDCRC_OFF, struct.pack("<I", crc) + card)
        mystery_gift(gba)
        for _ in range(2 if style is None else 3):
            gba.tap(m.A, 200)
            if style in (0, None):
                pictures.append(gba.rgb())
        gba.tap(m.DOWN)
        shot(gba)

    gba = Watched(path, save)
    main_menu(gba)
    callback, wireless = link_error(rom)
    gba.write(wireless, b"\x02")
    gmain = builds.for_game_code(code).gmain
    gba.write(gmain + 4, struct.pack("<I", callback | 1))                   # gMain.callback2
    gba.write(gmain + 0x438, b"\0")                                         # gMain.state
    gba.run(400)
    shot(gba)
    gba.tap(m.A, 100)
    shot(gba)

    gba = Watched(path, save)                                               # nothing pressed: the intro, twice
    for frames in (3000, 2400):
        gba.run(frames)
        shot(gba)
    return blocks, pictures


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save", required=True)
    ap.add_argument("--corrupted", required=True)
    ap.add_argument("--cart", action="append", default=[])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--png")
    ap.add_argument("--write", action="store_true", help=f"put the sets in {JSON}")
    args = ap.parse_args()
    codes = [c for c in builds.SIO32ID if not c.endswith("J")] if args.all else args.cart
    pictures, found = [], {}
    with concurrent.futures.ProcessPoolExecutor(5) as pool:
        for code, (blocks, shots) in zip(codes, pool.map(measure, codes, [args.save] * len(codes),
                                                         [args.corrupted] * len(codes))):
            found[code] = sorted(blocks)
            pictures += shots
            print(f"{code}: {len(blocks)} blocks", flush=True)
    if args.png:
        mgba_run.write_png(args.png, pictures, len(pictures) // len(codes))
    if args.write:
        data = {"_": NOTE}
        if os.path.exists(JSON):
            with open(JSON, encoding="utf-8") as handle:
                data.update(json.load(handle))
        data.update(found)
        with open(JSON, "w", encoding="utf-8") as handle:
            json.dump(data, handle, separators=(", ", ": "))
            handle.write("\n")


if __name__ == "__main__":
    main()
