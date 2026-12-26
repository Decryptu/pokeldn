"""Survivors, on the 12 cartridges [examples/mods/survivors]."""

import pathlib
import re
import struct
import subprocess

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


def places(*names):
    """Where the fields of the mod's structs are: "Foe.x", or "Foe" for its size."""
    folder = pathlib.Path(kit.__file__).parents[3] / "examples/mods/survivors"
    ask = "".join(f'__asm__("@AT {name} %0"::"i"(' + ("__builtin_offsetof(struct {}, {})".format(*name.split(".")) if "." in name
                                                      else f"sizeof(struct {name})") + "));" for name in names)
    source = "enum { OPTION_button, OPTION_rewards };\n" + kit.with_text((folder / "mod.c").read_text()) + f"\nvoid offsets(void) {{{ask}}}"
    compiler, flags = kit.compiler()
    header = pathlib.Path(kit.__file__).parents[1] / "data/mods"
    out = subprocess.run([compiler, *flags, *kit.FLAGS, "-w", f"-I{header}", "-x", "c", "-S", "-", "-o", "-"], input=source,
                         capture_output=True, text=True, check=True).stdout
    return {name: int(value) for name, value in re.findall(r"@AT (\S+) #?(\d+)", out)}


def cut(oam):
    """The sprites a line has no cycles left for, by the rule of the Switch's emulator [frlg_rom.md] -> {index: lines}."""
    sizes = ((8, 16, 32, 64), (16, 32, 32, 64), (8, 8, 16, 32)), ((8, 16, 32, 64), (8, 8, 16, 32), (16, 32, 32, 64))
    sprites, lost = [], {}
    for y, x, _, _ in struct.iter_unpack("<4H", oam):
        turned, twice = y >> 8 & 1, y >> 9 & 1
        if twice and not turned:
            sprites.append((0, 0, 0))
            continue
        wide, tall = (size[y >> 14][x >> 14] << (turned and twice) for size in sizes)
        top, left = (y & 255) - (256 if y & 255 >= 160 else 0), (x & 511) - (512 if x & 511 >= 240 else 0)
        wide += min(left, 0)
        sprites.append((top, top + tall, 10 + 2 * wide if turned else wide))
    for line in range(160):
        room = 1210
        for index, (top, bottom, cost) in enumerate(sprites):
            if not top <= line < bottom:
                room -= 2
                continue
            if room <= 0:
                lost[index] = lost.get(index, 0) + 1
            room -= cost
    return lost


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


def test_no_foe_is_cut_by_what_else_is_on_its_lines():
    game, seen = begin("BPRF"), []
    at = places("World.oam", "World.foes", "World.shots", "World.x", "World.foe_count", "World.safe", "Foe", "Foe.x", "Foe.hp",
                "Foe.live", "Foe.radius", "Shot", "Shot.x", "Shot.life", "Shot.kind", "Shot.frames")
    write = lambda where, form, *values: game.uc.mem_write(WORLD + where, struct.pack("<" + form, *values))

    def keys():
        for held, count in ((0, 4), (A, 3), (0, 60)):
            yield from [held] * count
        x, y = struct.unpack("<2i", game.uc.mem_read(WORLD + at["World.x"], 8))
        for n in range(48):                                     # 48 foes left and right of the hero, 12 on a line
            foe = at["World.foes"] + n * at["Foe"]
            write(foe, f"{at['Foe']}x")
            write(foe + at["Foe.x"], "2i", x + (n % 12 * 18 - 108 + (n % 12 > 5) * 30) * 256, y + (n // 12 * 14 - 21) * 256)
            write(foe + at["Foe.hp"], "2i", 30000, 30000)
            write(foe + at["Foe.live"], "4B", 1, 0, 255, 0)
            write(foe + at["Foe.radius"], "B", 9)
        write(at["World.foe_count"], "B", 48)
        for n in range(40):                                     # explosions, clouds and rocks over them
            shot = at["World.shots"] + n * at["Shot"]
            write(shot, f"{at['Shot']}x")
            write(shot + at["Shot.x"], "2i", x + (n % 10 * 20 - 90) * 256, y + (n // 10 * 12 - 18) * 256)
            write(shot + at["Shot.life"], "h", 90)
            write(shot + at["Shot.kind"], "2B", (7, 5)[n & 1], 5)                           # SHOW, CLOUD; SMOG
            write(shot + at["Shot.frames"], "5B", 1, 3, 1, 9, 0)
        write(at["World.safe"], "B", 0x81)
        for _ in range(12):
            yield 0
            seen.append(bytes(game.uc.mem_read(WORLD + at["World.oam"], 1024)))
        for held, count in ((START, 3), (0, 8), (RIGHT, 3), (0, 8), (A, 3), (0, 60), (A, 3), (0, 30), (B, 3), (0, 4)):
            yield from [held] * count

    game.keys = keys()
    game.call(game.word(game.build.gmain))
    assert len(seen) == 12
    for oam in seen[2:]:
        tiles = [tile & 1023 for _, _, tile, _ in struct.iter_unpack("<4H", oam)]
        shown = [index for index, tile in enumerate(tiles) if 32 <= tile < 352 and oam[index * 8 + 1] & 3 != 2]
        assert len(shown) >= 48 and not set(shown) & set(cut(oam))
