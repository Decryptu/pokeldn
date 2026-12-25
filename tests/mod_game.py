"""The 12 cartridges with one mod in place and its hooks on, run by calling the game's own functions."""

import functools
import pathlib
import struct

import pytest
from test_mod_hooks import CODES, Console, _cartridge
from unicorn import arm_const as a

from pokeldn.frlg.mods import hooks, kit, manifest, resident
from pokeldn.frlg.rom import builds

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples" / "mods"
SAVE1, SAVE2, WORK, MON = 0x02010000, 0x02018000, 0x02030100, 100
SPECIES, ITEM, MOVE1, EXP, FRIENDSHIP, STATUS, LEVEL, HP, MAX_HP = 11, 12, 13, 25, 32, 55, 56, 57, 58
every_cartridge = pytest.mark.parametrize("code", CODES)


@functools.lru_cache(None)
def built(folder):
    return kit.build(EXAMPLES / folder)


class Game(Console):
    """`chosen`: the mod's options. `has`: {item: count}, in place of the bag."""

    def __init__(self, code, folder, chosen=None, slot=0):
        build = builds.BUILDS[code]
        super().__init__(build, _cartridge(build))
        self.mod, self.slot, self.has = built(folder), slot, {}
        self.table = dict(resident.game_table(build))
        self.uc.mem_write(resident.slot_base(slot), resident.Program.loads(self.mod.program).image(
            slot, self.mod.id, build, manifest.choose(self.mod.manifest.options, chosen or {})))
        for n, name in enumerate(hooks.NAMES):
            self.uc.mem_write(self.addresses[name], hooks.jump(self.addresses[name], hooks.PAGE + hooks.ENTRIES + n * hooks.ENTRY))
        self.uc.mem_write(build.sb1ptr, struct.pack("<I", SAVE1))
        self.uc.mem_write(build.sb2ptr, struct.pack("<I", SAVE2))
        self.uc.mem_write(0x04000130, b"\xff\x03")               # no key is held
        for name, answer in (("has_item", self._has), ("remove_item", self._remove), ("sound", lambda *_: 0)):
            self.instead(name, answer)

    def instead(self, name, answer):
        """`answer(r0, r1, r2, r3)` in place of one of the game's functions."""
        def reached(uc, *_):
            value = answer(*(uc.reg_read(r) for r in (a.UC_ARM_REG_R0, a.UC_ARM_REG_R1, a.UC_ARM_REG_R2, a.UC_ARM_REG_R3)))
            uc.reg_write(a.UC_ARM_REG_R0, int(value or 0) & 0xFFFFFFFF)
        at = self.table[name] & ~1
        self.uc.mem_write(at, b"\x70\x47")                      # bx lr
        self.uc.hook_add(4, reached, begin=at, end=at)          # UC_HOOK_CODE
        self.uc.ctl_flush_tb()

    def _has(self, item, count, *_):
        return self.has.get(item & 0xFFFF, 0) >= count

    def _remove(self, item, count, *_):
        self.has[item & 0xFFFF] = self.has.get(item & 0xFFFF, 0) - count
        return 1

    def _swi(self, uc, *_):
        number = uc.mem_read(uc.reg_read(a.UC_ARM_REG_PC) - 2, 1)[0]
        r = [uc.reg_read(x) for x in (a.UC_ARM_REG_R0, a.UC_ARM_REG_R1, a.UC_ARM_REG_R2)]
        if number in (6, 7):
            n, d = (struct.unpack("<i", struct.pack("<I", x))[0] for x in r[:2])
            q = int(abs(n) // abs(d)) * (1 if (n < 0) == (d < 0) else -1)
            for register, value in ((a.UC_ARM_REG_R0, q), (a.UC_ARM_REG_R1, n - q * d), (a.UC_ARM_REG_R3, abs(q))):
                uc.reg_write(register, value & 0xFFFFFFFF)
        elif number in (0x0B, 0x0C):
            size = (r[2] & 0x1FFFFF) * (4 if number == 0x0C or r[2] >> 26 & 1 else 2)
            unit = 4 if number == 0x0C or r[2] >> 26 & 1 else 2
            data = bytes(uc.mem_read(r[0], unit)) * (size // unit) if r[2] >> 24 & 1 else bytes(uc.mem_read(r[0], size))
            uc.mem_write(r[1], data)
        else:
            super()._swi(uc)

    def game(self, name, *args):
        """Call one of `struct Game`'s functions, or a hooked one, as the game does."""
        return self.call(self.table.get(name) or self.addresses[name], *args)

    def read(self, name, size, offset=0):
        return bytes(self.uc.mem_read(self.table[name] + offset, size))

    def write(self, name, data, offset=0):
        self.uc.mem_write(self.table[name] + offset, data)

    def mon(self, place=0):
        return self.table["party"] + place * MON

    def add(self, place, species, level, moves=(33,), at=None, **fields):
        at = at or self.mon(place)
        self.call(self.addresses["zero_mon"], at)
        self.uc.mem_write(0x03007E00, bytes(16))                # past r3, on the stack: any personality, the player's own
        self.call(self.addresses["create_mon"], at, species, level, 20)
        for i in range(4):
            self.set(at, MOVE1 + i, moves[i] if i < len(moves) else 0)
        for name, value in fields.items():
            self.set(at, globals()[name.upper()], value)
        return at

    def set(self, at, field, value):
        self.uc.mem_write(WORK, struct.pack("<I", value))
        self.game("set_mon_data", at, field, WORK)

    def get(self, at, field):
        return self.game("get_mon_data", at, field, 0)
