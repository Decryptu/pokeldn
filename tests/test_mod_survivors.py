"""Survivors, on the 12 cartridges [examples/mods/survivors]."""

import struct

import pytest

pytest.importorskip("unicorn")
from mod_game import SAVE1, Game, every_cartridge  # noqa: E402
from unicorn import arm_const as a  # noqa: E402

from pokeldn.frlg.mods import kit, resident  # noqa: E402

pytestmark = pytest.mark.skipif(bool(kit.ready()), reason="no Arm toolchain")
A, B, SELECT, START, RIGHT, LEFT, UP, DOWN, R, L = (1 << i for i in range(10))
WORLD, TICKS, READY, OAM = 0x0201C000, 8, 12, 0x07000000
RECORD, RETURN = SAVE1 + 0x3AAC, 0x354
STAGES, WEAPONS = 5, 8


def lz77(data):
    size, out, at = int.from_bytes(data[1:4], "little"), bytearray(), 4
    while len(out) < size:
        flags = data[at]
        at += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if flags << bit & 0x80:
                pair = data[at] << 8 | data[at + 1]
                for _ in range((pair >> 12) + 3):
                    out.append(out[-(pair & 0xFFF) - 1])
                at += 2
            else:
                out.append(data[at])
                at += 1
    return bytes(out[:size])


class Play(Game):
    """`keys` gives what is held at each frame; the V-blanks come when the mod waits for them."""

    def __init__(self, code, chosen=None):
        super().__init__(code, "survivors", chosen)
        for base, size in ((0x05000000, 0x1000), (0x06000000, 0x18000), (0x07000000, 0x1000)):
            self.uc.mem_map(base, size)
        self.limit, self.frames, self.line, self.keys, self.back = 80_000_000, 0, 0, iter(()), 0
        self.uc.mem_write(self.build.gmain, struct.pack("<2I", self.table["cb1_overworld"], self.build.cb2_overworld | 1))
        self.uc.mem_write(SAVE1, bytes(0x4000))
        self.uc.mem_write(SAVE1 + 4, b"\1")
        self.add(0, 25, 30)
        self.uc.mem_write(self.table["party_count"], b"\1")
        self.uc.hook_add(1024, self._wait, begin=WORLD + TICKS, end=WORLD + READY)      # UC_HOOK_MEM_READ
        self.uc.hook_add(1024, self._beam, begin=0x04000006, end=0x04000007)
        at = (self.table["cb2_overworld"] & ~1) + RETURN
        self.uc.mem_write(at, b"\x70\x47")
        self.uc.hook_add(4, lambda *_: setattr(self, "back", self.back + 1), begin=at, end=at)

    def _swi(self, uc, *_):
        if uc.mem_read(uc.reg_read(a.UC_ARM_REG_PC) - 2, 1)[0] not in (0x11, 0x12):
            return super()._swi(uc)
        source, to = uc.reg_read(a.UC_ARM_REG_R0), uc.reg_read(a.UC_ARM_REG_R1)
        size = self.word(source) >> 8
        uc.mem_write(to, lz77(bytes(uc.mem_read(source, size + size // 8 + 16))))

    def _beam(self, uc, *_):
        self.line = (self.line + 80) % 228
        uc.mem_write(0x04000006, struct.pack("<H", self.line))

    def _wait(self, uc, _, at, *__):
        if at == WORLD + READY:
            if not uc.mem_read(at, 1)[0]:
                return
            uc.mem_write(at, b"\0")
            self.hold(next(self.keys, B if self.frames % 8 < 4 else 0))
            self.frames += 1
        elif at != WORLD + TICKS:
            return
        uc.mem_write(WORLD + TICKS, struct.pack("<I", self.word(WORLD + TICKS) + 1))

    def hold(self, keys):
        self.uc.mem_write(0x04000130, struct.pack("<H", 0x3FF ^ keys))

    def frame(self):
        self.call(self.word(resident.slot_base(self.slot) + 4))

    def taken(self):
        return self.word(self.build.gmain) != self.table["cb1_overworld"]

    def play(self, *keys):
        """Each of `keys` is (what is held, frames)."""
        self.keys = iter([key for key, count in keys for _ in range(count)])
        self.call(self.word(self.build.gmain))

    def record(self):
        return struct.unpack("<H2B2I5H8B2B", self.uc.mem_read(RECORD, 32))


def begin(code, chosen=None):
    game = Play(code, chosen)
    game.frame()
    assert not game.taken()
    game.hold(L | R)
    game.frame()
    return game


@every_cartridge
def test_a_run_from_the_map_and_back(code):
    game = begin(code)
    assert game.taken()
    game.hold(0)
    held = game.word(game.build.gmain + 12)
    game.play((0, 4), (A, 3), (0, 20), (RIGHT, 120), (0, 4), (START, 3), (0, 8), (RIGHT, 3), (0, 8), (A, 3), (0, 60),
              (A, 3), (0, 30), (B, 3), (0, 4))
    assert game.back == 1 and not game.taken()
    assert game.word(game.build.gmain + 12) == held             # the field's V-blank handler is there again
    magic, cleared, rewarded, *_ = game.record()
    best = game.record()[5:5 + STAGES]
    assert (magic, cleared, rewarded) == (0x5653, 0, 0) and best[0] >= 2 and not any(best[1:])


@every_cartridge
def test_an_upgrade_is_paid_with_coins_and_given_back(code):
    game = begin(code)
    game.uc.mem_write(RECORD, struct.pack("<H2BI", 0x5653, 0, 0, 900).ljust(40, b"\0"))
    buy = [(0, 4), (UP, 3), (0, 6), (A, 3), (0, 20), (A, 3), (0, 6)]
    game.play(*buy, (B, 3), (0, 20), (B, 3), (0, 4))
    record = game.record()
    assert game.back == 1 and record[3] < 900 and record[10] == 1 and not any(record[11:18])
    game.frame()
    game.hold(L | R)
    game.frame()
    game.hold(0)
    game.play((0, 4), (UP, 3), (0, 6), (A, 3), (0, 20), (SELECT, 3), (0, 6), (B, 3), (0, 20), (B, 3), (0, 4))
    assert game.record()[3] == 900 and not any(game.record()[10:18])


def test_the_buttons_are_an_option_and_the_question_starts_it_too():
    game = begin("BPRE", {"button": "Off"})
    assert not game.taken()
    game.hold(0)
    game.call(game.word(resident.slot_base(0) + 8), 0)
    game.frame()
    assert not game.taken()
    game.call(game.word(resident.slot_base(0) + 8), 1)
    game.frame()
    assert game.taken()
    assert begin("BPRE", {"button": "L+SELECT"}).taken() is False


def test_it_waits_for_the_step_to_end():
    game = Play("BPRE")
    game.write("avatar", b"\1", 3)                              # between two tiles
    game.hold(L | R)
    game.frame()
    assert not game.taken()
    game.write("avatar", b"\0", 3)
    game.frame()
    assert game.taken()


@every_cartridge
def test_the_sheets_of_the_moves_are_where_the_table_says(code):
    game = Play(code)
    for sheet in range(289):
        data, size, tag = struct.unpack("<I2H", game.read("effect_pics", 8, sheet * 8))
        assert tag == 10000 + sheet and game.word(data) & 0xFF == 0x10 and size
        palette, tag = struct.unpack("<IH", game.read("effect_palettes", 6, sheet * 8))
        assert tag == 10000 + sheet - (sheet == 47) and game.word(palette) & 0xFF == 0x10       # the game tags 47 as 46
