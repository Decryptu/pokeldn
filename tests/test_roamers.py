"""Offline verification of the roaming Pokemon (asm/rom/roamers.c, asm/resident/roamers-hook.s): the payload and its
header, Mom's script, the hook, and the transfer session. The play tests are in docs/frlg_gift.md."""

import importlib.util
import pathlib
import shutil
import struct

import pytest

from pokeldn.frlg.gift import builder, kanto3d_transfer, mg_script, roamers_transfer as rt, rom_transfer
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.rom import buffer_script as bs, builds, native_script as ns
from test_save_transfer import drive, session

ROOT = pathlib.Path(__file__).resolve().parents[1]
CODES = [f"BP{version}{language}" for version in "RG" for language in "FESDIJ"]
STATE = 0x0203FD00                      # struct State of asm/rom/roamers.c
emulated = pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")


def _tool():
    spec = importlib.util.spec_from_file_location("roamers_tool", ROOT / "tools" / "frlg" / "roamers.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_payload_sits_past_kanto3d_and_stays_out_of_the_app():
    blocks = rt.payload_blocks(rt.bundled_payload())
    end = kanto3d_transfer.FIRST_BLOCK + len(kanto3d_transfer.payload_blocks(kanto3d_transfer.bundled_payload("default")))
    assert end <= rt.FIRST_BLOCK and rt.FIRST_BLOCK + len(blocks) <= 0x1000
    assert next(p for p in builder.UNRELEASED if p.key == "roamers").args == ("--roamers",)
    assert "roamers" not in builder.PRESET and "--roamers" in builder.UNRELEASED_FLAGS
    with pytest.raises(ValueError):
        rt.payload_blocks(b"PK3D" + bytes(0x400))


@pytest.mark.parametrize("code", CODES)
def test_header_and_hook_are_the_cartridges(code):
    build, raw = builds.resolve(code), rt.bundled_payload()
    patched = rt.patch_for_build(raw, build)
    assert patched[:4] == b"PKRM" and len(patched) == len(raw) and patched[rt.CODE_OFFSET:] == raw[rt.CODE_OFFSET:]
    words = struct.unpack_from("<50I", patched, 4)
    assert words[0] == struct.unpack_from("<I", raw, 4)[0] and rt.CODE_ADDR < words[0] < rt.BASE + len(raw)
    assert words[2] == build.gmain and words[20] == build.cb2_overworld | 1
    assert all(w >> 24 in (2, 3, 8) for w in words) and not any(patched[4 + 4 * len(words):rt.HOOK_OFFSET])
    assert all(w & 1 for w in words[25:])                       # functions, called in THUMB
    size, entry, original = struct.unpack_from("<3I", patched, rt.HOOK_OFFSET)
    blob = patched[rt.HOOK_OFFSET + 12:rt.HOOK_OFFSET + 12 + size]
    assert (blob, entry, original) == tuple(bs.resident_blob(rt.HOOK, build=build))
    assert ns.RESIDENT_BASE + size <= ns.RESIDENT_END


def test_addresses_are_what_the_cartridges_hold():
    tool = _tool()
    if not all(tool.cartridge(builds.resolve(code)).is_file() for code in CODES):
        pytest.skip("needs the 12 cartridges")
    french = tool.cartridge(builds.resolve("BPRF")).read_bytes()
    for code in CODES:
        assert tool.read_addresses(builds.resolve(code), french) == dict(rt.ADDRESSES[code])


def test_mom_asks_and_hands_her_answer_to_the_payload():
    script = wce.build_roamers_script()
    assert ns.callnative_at(rt.CODE_ADDR) in script
    assert struct.pack("<BIB", 0x1F, rt.BASE, ord("P")) in script       # compare_ptr_to_value: is it still there


def _machine(build):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x08000000, 0x200000), (rt.BASE, 0x4000)):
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
@pytest.mark.parametrize("loaded, check, expected", [(True, 0, ["game", 1]), (True, 1, ["game", 0]), (False, 0, ["game"])])
def test_hook_runs_the_games_handler_then_the_payload(code, loaded, check, expected):
    from unicorn import UC_HOOK_CODE, arm_const as a

    build = builds.resolve(code)
    uc, (blob, entry, _) = _machine(build), bs.resident_blob(rt.HOOK, build=build)
    uc.mem_write(ns.RESIDENT_BASE, blob)
    uc.mem_write(build.vblank_intr & ~1, bytes.fromhex("7047"))
    uc.mem_write(rt.BASE, struct.pack("<4sI", b"PKRM", rt.CODE_ADDR | 1) if loaded else b"\xff" * 8)
    uc.mem_write(rt.CODE_ADDR, bytes.fromhex("7047"))
    uc.mem_write(build.gmain + 0x1C, struct.pack("<H", check))
    ran = []
    game = build.vblank_intr & ~1
    uc.hook_add(UC_HOOK_CODE, lambda *_: ran.append("game"), None, game, game)
    uc.hook_add(UC_HOOK_CODE, lambda uc, *_: ran.append(uc.reg_read(a.UC_ARM_REG_R0)), None, rt.CODE_ADDR, rt.CODE_ADDR)
    _call(uc, ns.RESIDENT_BASE + entry)
    assert ran == expected


@emulated
@pytest.mark.parametrize("code", CODES)
def test_mom_turns_it_off_and_hooks_again_after_a_soft_reset(code):
    build = builds.resolve(code)
    uc = _machine(build)
    uc.mem_write(rt.BASE, rt.patch_for_build(rt.bundled_payload(), build))
    words = struct.unpack_from("<50I", rt.patch_for_build(rt.bundled_payload(), build), 4)
    blob, entry, original = bs.resident_blob(rt.HOOK, build=build)
    hooked = ns.RESIDENT_BASE + entry | 1
    word = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]
    answer = lambda yes: (uc.mem_write(words[1] & ~1, struct.pack("<HH", 0x2000 | yes, 0x4770)),
                          uc.ctl_remove_cache(words[1] & ~1, (words[1] & ~1) + 4))

    uc.mem_write(build.intr_vblank, struct.pack("<I", build.vblank_intr | 1))       # a reset took the hook out
    uc.mem_write(STATE, struct.pack("<IHB", 0x4D524B50, 0x1303, 1))
    uc.mem_write(words[12], b"\x01")                            # sWildEncountersDisabled, left by it
    answer(0)
    _call(uc, rt.CODE_ADDR)
    assert word(build.intr_vblank) == build.vblank_intr | 1     # NO: stays out
    answer(1)
    _call(uc, rt.CODE_ADDR)
    assert word(build.intr_vblank) == hooked
    want = bytearray(blob)
    want[original:original + 4] = struct.pack("<I", build.vblank_intr | 1)
    assert uc.mem_read(ns.RESIDENT_BASE, len(blob)) == want
    assert word(STATE) == 0 and uc.mem_read(words[12], 1) == b"\x00"

    uc.mem_write(STATE, struct.pack("<I", 0x4D524B50))
    for yes in (0, 1):
        answer(yes)
        _call(uc, rt.CODE_ADDR)
        assert uc.mem_read(STATE + 7, 1)[0] == 1 - yes          # paused


@emulated
def test_transfer_writes_installs_binds_and_resumes():
    payload = rt.bundled_payload()
    rom = b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK)
    for written in (len(rt.payload_blocks(payload)), 0):        # the second session finds it all there
        server = rt.RoamersTransferServer(payload)
        host, client = session(server, b"\xff" * 0x20000)
        client.rom_stubs = {bs.ROM_BASE: rom}
        drive(host, client, ticks=500_000)
        assert server.outcome == "ready" and server.written == written
        assert client.result == mg_script.CLI_MSG_BUFFER_SUCCESS and len(client.activation_scripts) == 1
        rom = bytes(client.machine.uc.mem_read(bs.ROM_BASE, len(rom)))
        assert rom[rt.BASE - bs.ROM_BASE:][:len(payload)] == rt.patch_for_build(payload, server.build)
        assert set(rom[kanto3d_transfer.FIRST_BLOCK * rt.BLOCK:rt.BASE - bs.ROM_BASE]) == {0xFF}


@pytest.mark.skipif(not (shutil.which("clang") and shutil.which("arm-none-eabi-ld")), reason="needs clang and binutils")
def test_bundled_payload_is_the_source_built():
    assert _tool().build_payload() == rt.bundled_payload()


OWN = 0xE0                              # LOCAL_ID of asm/rom/roamers.c


def _field(code):
    """-> (uc, words, put): 24x24 tiles of grass with nobody on them, hosted, the overworld running, and every game
    routine returning 0 but for the repel's yes."""
    build = builds.resolve(code)
    uc = _machine(build)
    uc.mem_map(0x06000000, 0x18000)
    uc.mem_map(0x07000000, 0x1000)
    uc.mem_map(0x08200000, 0xD80000)
    patched = rt.patch_for_build(rt.bundled_payload(), build)
    uc.mem_write(rt.BASE, patched)
    words = struct.unpack_from("<50I", patched, 4)
    put = lambda at, fmt, *values: uc.mem_write(at, struct.pack("<" + fmt, *values))
    for word in words[25:]:
        uc.mem_write(word & ~1, bytes.fromhex("00207047"))          # movs r0, #0; bx lr
    uc.mem_write(words[30] & ~1, bytes.fromhex("01207047"))         # repel_allows
    put(words[2] + 4, "I", words[20])                               # gMain.callback2
    tiles, layout, tileset, events, save = (0x02000000 + 0x1000 * i for i in range(5))
    put(words[3], "iiI", 24, 24, tiles)
    put(tiles, "576H", *[1] * 576)
    put(words[4], "II", layout, events)
    put(layout, "iiIIII", 24, 24, 0, 0, tileset, tileset)
    put(tileset + 20, "I", tileset + 0x100)
    put(tileset + 0x104, "I", 1 << 24)                              # TILE_ENCOUNTER_LAND
    put(words[8], "I", save)
    put(save + 4, "H", 0x1303)
    put(words[16] + 0x13, "B", 2)                                   # somebody in the party
    put(STATE, "IHBBBBBB", 0x4D524B50, 0x1303, 1, 0, 0xFF, 0, 0xFF, 0)
    return uc, words, put


def _stand(put, words, index, local_id, x, y):
    put(words[5] + index * 0x24, "BBBBBBBBBBBBhhhhhhB", 1, 0, 0, 0, index, 0, 0, 0, local_id, 0, 0, 0, x, y, x, y, x, y, 1)


@emulated
@pytest.mark.parametrize("code", ["BPRF", "BPRE", "BPRJ"])
def test_a_reflection_keeps_the_colours_of_its_pokemon(code):
    """The game's gReflectionEffectPaletteMap sends palettes 10 and 11 both to 11: a shiny Pokemon on 10 was mirrored
    in the colours of another."""
    uc, words, put = _field(code)
    for slot, (palette, tile) in enumerate(((11, 0x40), (10, 0x60))):
        mon, sprite = STATE + 20 + slot * 40, words[7] + (slot + 1) * 0x44
        put(mon, "BB", 2, slot + 1)
        _stand(put, words, slot + 1, OWN + slot, 10 + slot, 10)
        put(sprite + 4, "H", palette << 12 | tile)
        put(sprite + 12, "I", mon + 24)                             # its images are the slot's own frames
        put(0x07000000 + slot * 16 + 4, "H", palette << 12 | tile)
        put(0x07000000 + slot * 16 + 12, "H", 11 << 12 | tile)      # the reflection, as the game copies it
    put(0x07000024, "H", 11 << 12 | 0x80)                           # somebody else's
    _call(uc, words[0] & ~1, 0)
    shown = [struct.unpack("<H", uc.mem_read(0x07000000 + n * 8 + 4, 2))[0] for n in range(5)]
    assert [(v >> 12, v & 0x3FF) for v in shown] == [(11, 0x40), (11, 0x40), (10, 0x60), (10, 0x60), (11, 0x80)]


@emulated
@pytest.mark.parametrize("code", ["BPRF", "BPRE", "BPRJ"])
def test_two_never_set_off_for_the_same_tile(code):
    """The game moves an object event a frame after it is told to, so the tile still looked free to the second."""
    from unicorn import UC_HOOK_CODE, arm_const as a

    uc, words, put = _field(code)
    _stand(put, words, 0, 0xFF, 13, 13)                             # the player, whom both chase
    step = {0x10: (0, 1), 0x11: (0, -1), 0x12: (-1, 0), 0x13: (1, 0)}      # ACT_WALK
    start = {1: (9, 10), 2: (10, 9)}                                # one goes right to (10, 10), one down to it
    for slot, (index, (x, y)) in enumerate(start.items()):
        put(STATE + 20 + slot * 40, "BBBBHBBIhhBB", 1, index, 5, 0, 16, 0, 0, 0, x, y, 1, 0)       # HARDY, has seen them
        _stand(put, words, index, OWN + slot, x, y)
    to = []

    def move(uc, *_):
        index = (uc.reg_read(a.UC_ARM_REG_R0) - words[5]) // 0x24
        dx, dy = step[uc.reg_read(a.UC_ARM_REG_R1)]
        to.append((start[index][0] + dx, start[index][1] + dy))
    uc.hook_add(UC_HOOK_CODE, move, None, words[43] & ~1, words[43] & ~1)
    _call(uc, words[0] & ~1, 1)
    assert to[0] == (10, 10) and len(to) == len(set(to)) == 2
