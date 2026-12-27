"""Offline verification of Minecraft (asm/rom/minecraft.c, asm/resident/minecraft-hook.s): the payload and its header,
Mom's script, the hook and its copy in the ROM, and the transfer session. The play tests are in docs/frlg_gift.md."""

import importlib.util
import pathlib
import shutil
import struct
import sys

import pytest

from pokeldn.frlg.gift import builder, mg_script, minecraft_transfer as mt, roamers_transfer, rom_transfer
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.mods import library
from pokeldn.frlg.rom import buffer_script as bs, builds, native_script as ns
from test_save_transfer import drive, session

ROOT = pathlib.Path(__file__).resolve().parents[1]
CODES = [f"BP{version}{language}" for version in "RG" for language in "FESDIJ"]
WORLD, LIVE = 0x0203F780, 0x0203FC80    # struct World and struct Live of asm/rom/minecraft.c
MAGIC = 0x434D4B50
WORDS = 24                              # of struct Header, past the magic
emulated = pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")


def _tool():
    sys.path.insert(0, str(ROOT / "tools" / "frlg"))
    try:
        spec = importlib.util.spec_from_file_location("minecraft_tool", ROOT / "tools" / "frlg" / "minecraft.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


def _hook(build):
    """(the hook as the payload has it, its entry point in the ROM)"""
    blob, entry, original = bs.resident_blob(mt.HOOK, build=build)
    blob = bytearray(blob)
    blob[original:original + 4] = struct.pack("<I", build.vblank_intr | 1)
    return bytes(blob), mt.BASE + mt.HOOK_OFFSET + 12 + entry


def test_payload_sits_between_the_roamers_and_its_pages_and_the_app_offers_it():
    blocks = mt.payload_blocks(mt.bundled_payload())
    end = roamers_transfer.FIRST_BLOCK + len(roamers_transfer.payload_blocks(roamers_transfer.bundled_payload()))
    assert end <= mt.FIRST_BLOCK and mt.FIRST_BLOCK + len(blocks) <= mt.FIRST_PAGE < 0x1000
    assert library.bundled()["minecraft"].manifest.program == "minecraft"
    assert "--minecraft" not in builder.UNRELEASED_FLAGS
    with pytest.raises(ValueError):
        mt.payload_blocks(b"PK3D" + bytes(0x400))


@pytest.mark.parametrize("code", CODES)
def test_header_and_hook_are_the_cartridges(code):
    build, raw = builds.resolve(code), mt.bundled_payload()
    patched = mt.patch_for_build(raw, build)
    assert patched[:4] == b"PKMC" and len(patched) == len(raw) and patched[mt.CODE_OFFSET:] == raw[mt.CODE_OFFSET:]
    words = struct.unpack_from(f"<{WORDS}I", patched, 4)
    assert words[0] == struct.unpack_from("<I", raw, 4)[0] and mt.CODE_ADDR < words[0] < mt.BASE + len(raw)
    assert words[2] == build.gmain and words[19] == build.cb2_overworld | 1
    assert all(w >> 24 in (2, 3, 8) for w in words[:-1]) and words[-1] == 0 and not any(patched[4 + 4 * WORDS:mt.HOOK_OFFSET])
    assert all(words[i] & 1 for i in (0, 1, 18, 19, 20, 21))    # functions, called in THUMB
    size, entry, _ = struct.unpack_from("<3I", patched, mt.HOOK_OFFSET)
    blob, rom_entry = _hook(build)
    assert patched[mt.HOOK_OFFSET + 12:mt.HOOK_OFFSET + 12 + size] == blob
    assert rom_entry == mt.BASE + mt.HOOK_OFFSET + 12 + entry
    assert ns.RESIDENT_BASE + size <= ns.RESIDENT_END


def test_addresses_are_what_the_cartridges_hold():
    tool = _tool()
    if not all(tool.roamers.cartridge(builds.resolve(code)).is_file() for code in CODES):
        pytest.skip("needs the 12 cartridges")
    french = tool.roamers.cartridge(builds.resolve("BPRF")).read_bytes()
    for code in CODES:
        assert tuple(tool.read_addresses(builds.resolve(code), french)) == mt.ADDRESSES[code]


def test_mom_asks_and_hands_her_answer_to_the_payload():
    script = wce.build_minecraft_script()
    assert ns.callnative_at(mt.CODE_ADDR) in script
    assert struct.pack("<BIB", 0x1F, mt.BASE, ord("P")) in script       # compare_ptr_to_value: is it still there


def _machine(build):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x08000000, 0x200000), (mt.BASE, 0x70000)):
        uc.mem_map(base, size)
    return uc


def _call(uc, address, r0=0):
    from unicorn import arm_const as a

    uc.reg_write(a.UC_ARM_REG_SP, 0x03007E00)
    uc.reg_write(a.UC_ARM_REG_R0, r0)
    uc.reg_write(a.UC_ARM_REG_LR, 0x02030001)
    uc.emu_start(address | 1, 0x02030000, count=2_000_000)


@emulated
@pytest.mark.parametrize("code", CODES)
def test_vector_moves_to_the_rom_and_outlives_the_ewram(code):
    """ReloadSave clears EWRAM and leaves gIntrTable: a V-blank after it must still find the game's handler."""
    from unicorn import UC_HOOK_CODE

    build = builds.resolve(code)
    uc, (blob, entry, original) = _machine(build), bs.resident_blob(mt.HOOK, build=build)
    uc.mem_write(mt.BASE, mt.patch_for_build(mt.bundled_payload(), build))
    resident = bytearray(blob)
    resident[original:original + 4] = struct.pack("<I", build.vblank_intr | 1)
    uc.mem_write(ns.RESIDENT_BASE, bytes(resident))             # as the transfer leaves it
    uc.mem_write(build.intr_vblank, struct.pack("<I", ns.RESIDENT_BASE + entry | 1))
    game, ran = build.vblank_intr & ~1, []
    uc.mem_write(game, bytes.fromhex("7047"))
    uc.hook_add(UC_HOOK_CODE, lambda *_: ran.append(1), None, game, game)
    word = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]

    _call(uc, word(build.intr_vblank))
    assert word(build.intr_vblank) == _hook(build)[1] | 1 and len(ran) == 1
    assert word(LIVE) == word(WORLD) == MAGIC
    uc.mem_write(0x02000000, bytes(0x40000))
    _call(uc, word(build.intr_vblank))
    assert len(ran) == 2 and word(LIVE) == word(WORLD) == MAGIC


@emulated
def test_blocks_carried_come_back_from_the_newest_page():
    build = builds.resolve("BPRF")
    uc = _machine(build)
    uc.mem_write(mt.BASE, mt.patch_for_build(mt.bundled_payload(), build).ljust(0x70000, b"\xff"))
    uc.mem_write(build.vblank_intr & ~1, bytes.fromhex("7047"))
    for page, age, carried in ((0, 7, 3), (1, 9, 42), (2, 8, 5)):
        uc.mem_write(0x08FA0780 + page * 0x1000, struct.pack("<IHHIBB10B", MAGIC, page, 0, age, 4, 0, 0, *[carried] * 9))
    _call(uc, _hook(build)[1])
    magic, at, count, age, slot, _, *have = struct.unpack("<IHHIBB10B", uc.mem_read(WORLD, 24))
    assert (magic, at, count, age, slot) == (MAGIC, 0xFFFF, 0, 9, 4) and have == [0] + [42] * 9


@emulated
@pytest.mark.parametrize("code", CODES)
def test_mom_turns_it_off_and_hooks_again_after_a_soft_reset(code):
    build = builds.resolve(code)
    uc, patched = _machine(build), mt.patch_for_build(mt.bundled_payload(), build)
    uc.mem_write(mt.BASE, patched)
    words, hooked = struct.unpack_from(f"<{WORDS}I", patched, 4), _hook(build)[1] | 1
    word = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]
    answer = lambda yes: (uc.mem_write(words[1] & ~1, struct.pack("<HH", 0x2000 | yes, 0x4770)),
                          uc.ctl_remove_cache(words[1] & ~1, (words[1] & ~1) + 4))

    uc.mem_write(build.intr_vblank, struct.pack("<I", build.vblank_intr | 1))       # a reset took the hook out
    answer(0)
    _call(uc, mt.CODE_ADDR)
    assert word(build.intr_vblank) == build.vblank_intr | 1     # NO: stays out
    answer(1)
    _call(uc, mt.CODE_ADDR)
    assert word(build.intr_vblank) == hooked

    for at in (LIVE, WORLD):
        uc.mem_write(at, struct.pack("<I", MAGIC))
    for yes in (0, 1):
        answer(yes)
        _call(uc, mt.CODE_ADDR)
        assert uc.mem_read(LIVE + 5, 1)[0] == 1 - yes           # paused
        assert uc.mem_read(words[22], 1)[0] == 0


@emulated
@pytest.mark.parametrize("code", CODES)
def test_no_wild_pokemon_while_the_blocks_are_out(code):
    build = builds.resolve(code)
    uc, patched = _machine(build), mt.patch_for_build(mt.bundled_payload(), build, 1)
    uc.mem_write(mt.BASE, patched)
    words = struct.unpack_from(f"<{WORDS}I", patched, 4)
    uc.mem_write(build.vblank_intr & ~1, bytes.fromhex("7047"))
    vblank = lambda: _call(uc, _hook(build)[1])
    disabled = lambda: uc.mem_read(words[22], 1)[0]
    vblank()
    assert disabled() == 1
    for yes in (0, 1):
        uc.mem_write(words[1] & ~1, struct.pack("<HH", 0x2000 | yes, 0x4770))
        uc.ctl_remove_cache(words[1] & ~1, (words[1] & ~1) + 4)
        uc.mem_write(build.intr_vblank, struct.pack("<I", _hook(build)[1] | 1))
        _call(uc, mt.CODE_ADDR)
        vblank()
        assert disabled() == yes


@emulated
def test_transfer_writes_installs_binds_and_resumes():
    payload = mt.bundled_payload()
    rom = b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK)
    for written in (len(mt.payload_blocks(payload)), 0):        # the second session finds it all there
        server = mt.MinecraftTransferServer(payload)
        host, client = session(server, b"\xff" * 0x20000)
        client.rom_stubs = {bs.ROM_BASE: rom}
        drive(host, client, ticks=500_000)
        assert server.outcome == "ready" and server.written == written
        assert client.result == mg_script.CLI_MSG_BUFFER_SUCCESS and len(client.activation_scripts) == 1
        rom = bytes(client.machine.uc.mem_read(bs.ROM_BASE, len(rom)))
        assert rom[mt.BASE - bs.ROM_BASE:][:len(payload)] == mt.patch_for_build(payload, server.build)


@pytest.mark.skipif(not (shutil.which("clang") and shutil.which("arm-none-eabi-ld")), reason="needs clang and binutils")
def test_bundled_payload_is_the_source_built():
    assert _tool().build_payload() == mt.bundled_payload()


@emulated
@pytest.mark.skipif(not (shutil.which("clang") and shutil.which("arm-none-eabi-ld")), reason="needs clang and binutils")
def test_what_stood_on_grass_leaves_grass_and_every_fence_gives_planks():
    """Pallet Town of French FireRed, whose trees stand along the edge of a path and whose fences are its own."""
    from unicorn import arm_const as a

    tool, build = _tool(), builds.resolve("BPRF")
    if not tool.roamers.cartridge(build).is_file():
        pytest.skip("needs the French FireRed cartridge")
    rom = tool.roamers.cartridge(build).read_bytes()
    layout, uc, symbols = 0x082D5B38, _machine(build), tool.compile_code()[1]
    uc.mem_map(0x06000000, 0x18000)
    uc.mem_map(0x08200000, 0x800000)
    uc.mem_write(0x08000000, rom[:0xA00000])
    uc.mem_write(mt.BASE, mt.patch_for_build(mt.bundled_payload(), build))
    header = struct.unpack("<I", uc.mem_read(mt.BASE + 5 * 4, 4))[0]
    uc.mem_write(header, struct.pack("<I", layout))
    uc.mem_write(LIVE + 11, b"\1")                               # general
    uc.mem_write(LIVE + 264, struct.pack("<IIhh", 0, layout, 0, 0))      # area[0]
    width, height, _, cells = struct.unpack_from("<4I", rom, layout & 0xFFFFFF)
    own = struct.unpack_from(f"<{width * height}H", rom, cells & 0xFFFFFF)

    def call(name, *args):
        for register, value in zip((a.UC_ARM_REG_R0, a.UC_ARM_REG_R1), args):
            uc.reg_write(register, value)
        _call(uc, symbols[name] & ~1, args[0])
        return uc.reg_read(a.UC_ARM_REG_R0)

    trees, fences = {*range(0x14, 0x18), *range(0x1C, 0x20), *range(0x24, 0x28)}, {0x284, 0x287}
    seen = 0
    for i, entry in enumerate(own):
        meta = entry & 0x3FF
        if meta in trees | fences:
            assert call("ground_at", i % width + 7, i // width + 7) in (0x3010, 0x3011), (i % width, i // width)
            seen += 1
    assert seen > 100
    assert {call("material_of", meta, 1) for meta in fences | {0xDE, 0xE7, 0xF4}} == {5}        # PLANKS
