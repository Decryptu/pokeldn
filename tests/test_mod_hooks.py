"""What lets a mod change the game's functions: the page, the jumps, the dispatcher [pokeldn/frlg/mods/hooks.py]."""

import pathlib
import struct

import pytest

from pokeldn.frlg.mods import hooks, kit, resident
from pokeldn.frlg.mods.manifest import ModError
from pokeldn.frlg.rom import builds
from pokeldn.frlg.rom.field_stubs import STUBS

pytest.importorskip("unicorn")
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc, arm_const as a  # noqa: E402

ROMS = pathlib.Path(__file__).resolve().parents[1] / "scratchpad" / "frlg_languages"
STOP, SCRATCH, SEEN = 0x02030000, 0x02038000, 0x02039000
CODES = sorted(builds.BUILDS)
needs_kit = pytest.mark.skipif(bool(kit.ready()), reason="no Arm toolchain")


def _cartridge(build):
    name = "FireRed" if build.version == "firered" else "LeafGreen"
    path = ROMS / f"{name}_{'d' if build.language == 'german' else build.language[0]}.gba"
    if not path.is_file():
        pytest.skip("no cartridge here")
    return path.read_bytes()


class Console:
    """The page in a ROM where every hooked function is what the table says, or a real cartridge."""

    def __init__(self, build, rom=None):
        self.build, self.uc = build, Uc(UC_ARCH_ARM, UC_MODE_ARM)
        for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x04000000, 0x1000), (0x08000000, 0x1000000)):
            self.uc.mem_map(base, size)
        self.uc.mem_write(0x08000000, rom or b"\xff" * 0x1000000)
        self.addresses, self.hooked = hooks.ADDRESSES[build.game_code], hooks.HOOKED[build.game_code]
        if rom is None:
            for name, (code, _) in self.hooked.items():
                self.uc.mem_write(self.addresses[name], code)
        self.uc.mem_write(hooks.PAGE, hooks.page(build))
        self.uc.hook_add(UC_HOOK_INTR, self._swi)
        self.writes, self.limit = 0, 2_000_000

    def _swi(self, uc, *_):
        """swi 0x48: r1's 4 KiB to the block of ROM r0 - 0xFA000."""
        number = uc.mem_read(uc.reg_read(a.UC_ARM_REG_PC) - 2, 1)[0]
        assert number == 0x48
        uc.mem_write(0x08000000 + (uc.reg_read(a.UC_ARM_REG_R0) - 0xFA000) * 0x1000,
                     bytes(uc.mem_read(uc.reg_read(a.UC_ARM_REG_R1), 0x1000)))
        uc.ctl_flush_tb()
        self.writes += 1

    def word(self, at):
        return struct.unpack("<I", self.uc.mem_read(at, 4))[0]

    def call(self, at, *args, saved=(0x44, 0x55, 0x66, 0x77)):
        for register, value in zip((a.UC_ARM_REG_R0, a.UC_ARM_REG_R1, a.UC_ARM_REG_R2, a.UC_ARM_REG_R3), args):
            self.uc.reg_write(register, value)
        kept = (a.UC_ARM_REG_R4, a.UC_ARM_REG_R5, a.UC_ARM_REG_R6, a.UC_ARM_REG_R7)
        for register, value in zip(kept, saved):
            self.uc.reg_write(register, value)
        self.uc.reg_write(a.UC_ARM_REG_SP, 0x03007E00)
        self.uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
        self.uc.emu_start(at | 1, STOP, count=self.limit)
        assert self.uc.reg_read(a.UC_ARM_REG_PC) == STOP and self.uc.reg_read(a.UC_ARM_REG_SP) == 0x03007E00
        assert tuple(self.uc.reg_read(r) for r in kept) == saved
        return self.uc.reg_read(a.UC_ARM_REG_R0)

    def put(self, slot, mod_id, program):
        self.uc.mem_write(resident.slot_base(slot), program.image(slot, mod_id, self.build))

    def replace(self, name, code):
        """What the hooked function does past its first instructions, which are left to do nothing."""
        size = len(self.hooked[name][0])
        self.uc.mem_write(self.addresses[name], b"\xc0\x46" * (size // 2) + code)
        self.uc.mem_write(hooks.PAGE + hooks.ENTRIES + hooks.NAMES.index(name) * hooks.ENTRY + 12,
                          hooks.moved(b"\xc0\x46" * (size // 2), {}, hooks.PAGE + hooks.ENTRIES
                                      + hooks.NAMES.index(name) * hooks.ENTRY + 12, self.addresses[name] + size))


def test_a_hooks_number_is_the_same_in_the_header_the_table_and_every_cartridge():
    import re
    text = kit.data("pokeldn.h")
    body = re.sub(r"/\*.*?\*/", "", text[text.index("enum {\n    HOOK_"):], flags=re.S)
    assert tuple(re.findall(r"HOOK_(\w+)", body[:body.index("}")])) == hooks.NAMES
    assert all(tuple(hooks.HOOKED[code]) == hooks.NAMES for code in CODES)
    for build in builds.BUILDS.values():
        page = hooks.page(build)
        assert len(page) == 2 * hooks.BLOCK
        for n in range(len(hooks.NAMES)):                       # a console keeps its jumps when the page changes
            assert page[hooks.ENTRIES + n * hooks.ENTRY:][:4] == struct.pack("<2H", 0xB50F, 0x2000 | n)
    assert resident.slot_base(resident.SLOTS) == hooks.PAGE


@pytest.mark.parametrize("code", CODES)
def test_the_jumps_go_in_once_and_only_over_what_is_expected(code):
    build = builds.BUILDS[code]
    rom = bytearray(_cartridge(build))
    assert rom[hooks.PAGE_BLOCK * 0x1000:0x800000].strip(b"\xff") == b""
    console = Console(build, bytes(rom))
    assert console.call(hooks.apply_address()) == 0 and console.writes == len(hooks.NAMES)
    expected = bytearray(rom)
    for n, name in enumerate(hooks.NAMES):
        at = console.addresses[name]
        size = len(console.hooked[name][0])                     # 2 more than the jump where a call would be cut in two
        jump = hooks.jump(at, hooks.PAGE + hooks.ENTRIES + n * hooks.ENTRY).ljust(size, b"\0")
        expected[at - 0x08000000:at - 0x08000000 + len(jump)] = jump
    page = hooks.page(build)
    expected[hooks.PAGE - 0x08000000:hooks.PAGE - 0x08000000 + len(page)] = page
    assert bytes(console.uc.mem_read(0x08000000, len(rom))) == bytes(expected)
    assert console.call(hooks.apply_address()) == 0 and console.writes == len(hooks.NAMES)      # nothing left to write
    console.uc.mem_write(console.addresses["mart"], b"\x70\x47")                                # someone else's change
    assert console.call(hooks.apply_address()) == 1 and console.writes == len(hooks.NAMES)
    assert bytes(console.uc.mem_read(console.addresses["mart"], 2)) == b"\x70\x47"


def test_rom_write_crosses_a_block_and_leaves_the_rest():
    console = Console(builds.BPRF)
    console.uc.mem_write(0x08400000, bytes(range(256)) * 32)
    console.uc.mem_write(SCRATCH, b"pokemon" * 700)
    console.call(hooks.rom_write_address(), 0x08400FFD, SCRATCH, 4900)
    after = bytes(console.uc.mem_read(0x08400000, 0x3000))
    before = bytes(range(256)) * 32 + b"\xff" * 0x1000
    assert after == before[:0xFFD] + b"pokemon" * 700 + before[0xFFD + 4900:]
    assert console.writes == 3


SOURCE = """#include "pokeldn.h"
#define SEEN ((volatile u32 *)0x%X)
HOOK(repel_step) {
    SEEN[0]++;
    if (!call->after) {
        SEEN[1] = call->r[0]; SEEN[2] = call->r[1]; SEEN[3] = call->r[2]; SEEN[4] = call->number;
        call->r[0] += 1;
        if (SEEN[8]) { call->done = 1; call->result = 99; }
    } else {
        SEEN[5] = call->result;
        SEEN[6] = ((u32 (*)(u32))call->original)(10);
        call->result += 1000;
    }
}
void mod_frame(void) {}
""" % SEEN


@needs_kit
@pytest.mark.parametrize("code", CODES)
def test_a_handler_sees_and_changes_the_call(code):
    console = Console(builds.BUILDS[code])
    console.replace("repel_step", bytes.fromhex("80007047"))        # r0 * 4
    console.uc.mem_write(console.addresses["repel_step"] + 8, bytes.fromhex("80007047"))
    entry = hooks.PAGE + hooks.ENTRIES + hooks.NAMES.index("repel_step") * hooks.ENTRY
    seen = lambda: struct.unpack("<8I", console.uc.mem_read(SEEN, 32))
    program = kit.compile_mod(SOURCE)
    assert console.call(entry, 5, 6, 7) == 20 and seen()[0] == 0    # no mod: as if there were no hook
    console.put(2, "one", program)
    assert console.call(entry, 5, 6, 7) == 24 + 1000
    assert seen() == (2, 5, 6, 7, hooks.NAMES.index("repel_step"), 24, 40, 0)
    console.put(5, "two", program)                                  # both, in the order of their slots
    assert console.call(entry, 5, 6, 7) == 28 + 2000
    console.uc.mem_write(resident.slot_base(2) + resident.OFF_OFFSET, b"\1\0\0\0")
    console.uc.mem_write(resident.STATE, bytes(0x400))              # off, and still off after a boot
    assert console.call(entry, 5, 6, 7) == 24 + 1000
    console.uc.mem_write(SEEN + 32, b"\1")
    assert console.call(entry, 5, 6, 7) == 99 + 1000                # the function itself did not run


def test_a_list_of_hooks_that_is_not_one_is_refused():
    code = bytes.fromhex("70470000") + struct.pack("<3I", 3, resident.CODE_OFFSET | 1, 0xFFFFFFFF)
    good = resident.Program(code, 1, 0, (8,), 4)
    assert resident.Program.loads(good.dumps()) == good
    for bad in ((code, 1, 0, (), 4), (code, 1, 0, (8,), 2), (code[:-4], 1, 0, (8,), 4),
                (code.replace(b"\3\0\0\0", b"\x7f\0\0\0"), 1, 0, (8,), 4)):
        with pytest.raises(ModError, match="hooks"):
            resident.Program(*bad)
