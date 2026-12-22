"""Stream DOOM (GBADoom with the Squashware E1M1) into ROM the game does not use, over Mystery Gift, and
bind Mom's RAM script to it, in a single session. The game runs on; talking to Mom copies DOOM over the
start of the ROM copy and restarts into it (asm/doom-launch.s) [docs/frlg_gift.md, DOOM]."""

import hashlib
import struct

from pokeldn.frlg.gift import rom_transfer, wonder_card_events
from pokeldn.frlg.gift.mg_server import SVR_MSG_GIFT_SENT_1, SVR_MSG_NOTHING_SENT, _encode_message
from pokeldn.frlg.gift.mystery_gift import (
    MG_LINK_BUFFER_SIZE, MG_LINKID_CLIENT_SCRIPT, MG_LINKID_RAM_SCRIPT, MG_LINKID_RESPONSE,
)
from pokeldn.frlg.gift import save_transfer
from pokeldn.frlg.rom.buffer_payloads import PAYLOADS

C = save_transfer.C
BLOCK = rom_transfer.BLOCK
FIRST_BLOCK = 0x800                    # 0x08800000: past the game's data, below its next at 0x08D00000
END_BLOCK = 0xD00
DOOM_SHA256 = "590c14eed9a9b008b5785c1ecd21c94a7300061ef1521125a103e3336ba999aa"

# DOOM keeps eight save slots (0x300 bytes) and its settings (0x18) at 0x0E000000 as a cartridge with
# SRAM does: there, the window onto the game's own save chip. Every literal and shifted constant that
# makes such an address, moved to the blank first KiB at 0x08800000, where a store does nothing.
SAVE_WINDOW = 0x0E000000
BLANK = 0x08000000 + FIRST_BLOCK * BLOCK
BLANK_SIZE = 0x400
SAVE_LITERALS = {                      # offset: value; 0xF1...: minus such an address
    0x0C6C: 0xF1FFFCFF, 0x0C70: 0x0E000300, 0x0C74: 0x0E000318, 0x0CF4: 0xF1FFFCFF,
    0x0CF8: 0x0E000300, 0x0CFC: 0x0E000318, 0x0D80: 0xF1FFFCFF, 0x0D84: 0x0E000318,
    0x0D88: 0x0E000300, 0x28B0: 0xF1FFFCFF, 0x28B4: 0x0E000300, 0x28B8: 0x0E000318,
    0x35B8: 0xF1FFFFFF, 0x35BC: 0x0E000300, 0x36A0: 0xF1FFFFFF, 0x36A4: 0x0E000300,
    0x46A4: 0xF1FFFCFF, 0x46A8: 0x0E000300, 0x46AC: 0x0E000318, 0x47B8: 0xF1FFFCFF,
    0x47BC: 0x0E000318, 0x47C0: 0x0E000300, 0x6264: 0xF1FFFD0F, 0x6268: 0x0E000300,
    0x626C: 0x0E000318, 0x6710: 0xF1FFFFFF, 0x6714: 0x0E000300,
}
SAVE_IMMEDIATES = (0x350A, 0x35EC, 0x3670, 0x64E8)     # movs r3, #0xE0, then lsls r3, r3, #20

READY_MSG = _encode_message("DOOM is ready!\nTalk to MOM in PALLET TOWN.", None)
OCCUPIED_MSG = _encode_message("No room for DOOM.\nClose the game and try again.", None)


def bundled_doom():
    """The bundled GBADoom E1M1 (Squashware) ROM, as built."""
    from importlib import resources
    source = resources.files("pokeldn.frlg").joinpath("data/doom_e1m1.doom")
    if not source.is_file():
        raise FileNotFoundError("bundled DOOM ROM pokeldn/frlg/data/doom_e1m1.doom is missing")
    return source.read_bytes()


def without_save_access(doom):
    """-> the bundled DOOM with its save memory moved off the game's save chip. Another build is
    refused: these offsets would patch other code."""
    if hashlib.sha256(doom).hexdigest() != DOOM_SHA256:
        raise ValueError("not the bundled DOOM: where it writes its saves is not known")
    out, moved = bytearray(doom), BLANK - SAVE_WINDOW
    for at, value in SAVE_LITERALS.items():
        if struct.unpack_from("<I", out, at)[0] != value:
            raise ValueError(f"DOOM has no save address at 0x{at:X}")
        value += moved if value >> 24 == 0x0E else -moved
        struct.pack_into("<I", out, at, value & 0xFFFFFFFF)
    for at in SAVE_IMMEDIATES:
        if struct.unpack_from("<H", out, at)[0] != 0x23E0:
            raise ValueError(f"DOOM has no save address at 0x{at:X}")
        struct.pack_into("<H", out, at, 0x2300 | BLANK >> 20)
    return bytes(out)


def stored_image(doom):
    """-> what goes to 0x08800000: a block with the blank KiB and the launcher, then DOOM."""
    count = len(rom_transfer.blocks_of(doom))
    launcher = bytearray(PAYLOADS["doom-launch"][0])
    struct.pack_into("<II", launcher, 8, FIRST_BLOCK + 1, count)
    if FIRST_BLOCK + 1 + count > END_BLOCK:
        raise ValueError(f"{count} blocks do not fit in the ROM the game leaves unused")
    return (b"\xff" * BLANK_SIZE + bytes(launcher)).ljust(BLOCK, b"\xff") + bytes(doom)


class DoomTransferServer(rom_transfer.RomTransferServer):
    """Write `image` (stored_image) from FIRST_BLOCK on, check it, then bind Mom's RAM script. The
    game's own blocks are never written, and a console holding anything else there is refused."""

    def __init__(self, image, **kwargs):
        super().__init__(image, base=b"", patch_librfu=False, **kwargs)
        self.mevent_status = None

    def _missing(self, hashes):
        return [n for n, (have, want) in enumerate(zip(hashes, self.hashes)) if have != want]

    def _script(self):
        build = yield from self._game_data()
        if build is None:
            yield from self._finished()
        yield self.send(MG_LINKID_CLIENT_SCRIPT, C.client_script(*save_transfer._reporting(MG_LINKID_RAM_SCRIPT)))
        yield self.send(MG_LINKID_RAM_SCRIPT, rom_transfer.code(None))      # the game's sound plays on
        yield ("recv", MG_LINKID_RESPONSE)

        total = len(self.blocks)
        hashes = yield from self._survey(FIRST_BLOCK, total)
        missing = self._missing(hashes)
        free = {rom_transfer.block_hash(bytes([value]) * BLOCK) for value in (0x00, 0xFF)}
        taken = [n for n in missing if hashes[n] not in free]
        if taken:
            self.outcome = "refused"
            self.info(f"Nothing was written: block 0x{FIRST_BLOCK + taken[0]:03X} of {build.game_code} is in "
                      f"use ({len(taken)} are). Relaunch the game if another transfer wrote there.")
            yield from self._end(OCCUPIED_MSG, False, SVR_MSG_NOTHING_SENT)
            yield from self._finished()
        self.info(f"DOOM: {len(missing)} of {total} blocks to write at 0x{BLANK:08X}.")
        self.progress(total - len(missing), total)
        if missing:
            sources = [None] * rom_transfer.BLOCKS
            for n, have in enumerate(hashes):
                if n not in missing:
                    sources[FIRST_BLOCK + n] = ("target", n)
            items = yield from self._lz_stream(None, sources, FIRST_BLOCK, FIRST_BLOCK + missing[-1],
                                               {}, FIRST_BLOCK, build)
            self.written = total - (missing[-1] + 1)        # the stream rewrites every block below its top
            if items is None or not (yield from self._write(items, total)):
                yield from self._finished()
            missing = self._missing((yield from self._survey(FIRST_BLOCK, total)))
            if missing:
                self.failed, self.outcome = FIRST_BLOCK + missing[0], "not-written"
                self.info(f"The check after writing found {len(missing)} blocks wrong (the first: "
                          f"0x{self.failed:03X}); Mom was not changed.")
                yield from self._end(rom_transfer.NOT_WRITTEN, False, SVR_MSG_NOTHING_SENT)
                yield from self._finished()

        yield self.send(MG_LINKID_CLIENT_SCRIPT, C.CLIENT_SCRIPT_RUN_MEVENT)
        yield self.send(MG_LINKID_RAM_SCRIPT, wonder_card_events.build_doom_script(), MG_LINK_BUFFER_SIZE)
        answer = yield ("recv", MG_LINKID_RESPONSE)
        self.mevent_status = int.from_bytes(answer[:4], "little")
        self.info(f"DOOM: all {total} blocks verified; Mom's script bound (mevent status {self.mevent_status}).")
        self.outcome = "ready"
        yield from self._end(READY_MSG, True, SVR_MSG_GIFT_SENT_1)
        yield from self._finished()
