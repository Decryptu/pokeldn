"""A whole GBA homebrew ROM as a mod: kept in ROM the game does not use and started in the game's place, as DOOM is
[pokeldn/frlg/gift/doom_transfer.py]."""

import struct

from pokeldn.frlg.gift import rom_transfer
from pokeldn.frlg.mods.manifest import ModError
from pokeldn.frlg.rom.buffer_payloads import PAYLOADS

BLOCK = rom_transfer.BLOCK
FIRST_FREE, END_BLOCK = 0x718, 0xC00    # empty on all 12 cartridges
MOST_BLOCKS = END_BLOCK - FIRST_FREE - 1
LAUNCHER_AT = 0x400
SAVE = range(0x0E000000, 0x0E010000)    # the window onto the game's own save chip
SAVE_LIBRARIES = (b"SRAM_V", b"SRAM_F_V", b"FLASH_V", b"FLASH512_V", b"FLASH1M_V")


def save_access(rom):
    """-> where `rom` seems to use save memory, or None. On the Switch that window is the save of FireRed or LeafGreen:
    a program that writes there destroys it."""
    for name in SAVE_LIBRARIES:
        if (at := rom.find(name)) >= 0:
            return at
    halves = memoryview(rom[:len(rom) & ~3]).cast("H")
    words = halves.cast("B").cast("I")
    for at, word in enumerate(words):
        if word & 0x0FEF0F00 == 0x03A00400 and word >> 28 == 0xE and word & 0xFF in (0x0E, 0x1E):
            return at * 4                                   # mov rX, #0x0E000000
        if word & 0x0F7F0000 == 0x051F0000:                 # ldr rX, [pc, #n]
            offset = word & 0xFFF
            target = at * 4 + 8 + (offset if word & 1 << 23 else -offset)
            if target % 4 == 0 and 0 <= target // 4 < len(words) and words[target // 4] in SAVE:
                return at * 4
    for at, half in enumerate(halves):
        if half >> 11 == 9:                                 # ldr rX, [pc, #n]
            target = (at * 2 + 4 & ~3) // 4 + (half & 255)
            if target < len(words) and words[target] in SAVE:
                return at * 2
        elif half >> 11 == 4 and half & 255 in (0xE0, 0x0E, 0x07, 0x70):    # movs rX, #n; lsls rY, rX, #s
            for after in halves[at + 1:at + 5]:
                if after >> 11 == 0 and after >> 3 & 7 == half >> 8 & 7 and (half & 255) << (after >> 6 & 31) == SAVE.start:
                    return at * 2
    return None


def check(rom):
    """Refuse what is not a GBA program that can run this way."""
    if len(rom) < 0xC0 or rom[0xB2] != 0x96 or rom[3] != 0xEA:
        raise ModError("The program is not a GBA ROM.")
    count = len(rom_transfer.blocks_of(rom))
    if count > MOST_BLOCKS:
        raise ModError(f"The ROM is {count * 4 / 1024:.1f} MB; at most {MOST_BLOCKS * 4 / 1024:.1f} MB fit.")
    at = save_access(rom)
    if at is not None:
        raise ModError(f"This ROM seems to use save memory (at 0x{at:X}). On the Switch that is where the FireRed or "
                       "LeafGreen save is, so it would be destroyed. Build the ROM without saves.")


def stored_image(rom, word):
    """-> (the first block, what goes there): a block with asm/doom-launch.s, then the ROM. `word` is what the launcher
    is known by [resident.mod_word]."""
    count = len(rom_transfer.blocks_of(rom))
    first = END_BLOCK - count - 1
    launcher = bytearray(PAYLOADS["doom-launch"][0])
    struct.pack_into("<3I", launcher, 4, word, first + 1, count)
    return first, (b"\xff" * LAUNCHER_AT + bytes(launcher)).ljust(BLOCK, b"\xff") + bytes(rom)
