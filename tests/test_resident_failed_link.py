"""ReloadSave clears EWRAM after a failed link and leaves gIntrTable [docs/frlg_rom.md, Where a payload
can live]: a V-blank after it must still find the hook, and the hook the game's handler."""

import struct

import pytest

from pokeldn.frlg.gift import team_cards
from pokeldn.frlg.rom import buffer_script as bs
from pokeldn.frlg.rom import builds
from pokeldn.frlg.rom import native_script as ns

emulated = pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
STOP = 0x03007E00
INTR_MAIN_SIZE, INTR_MAIN_BUFFER_SIZE = 0x15C, 0x800            # IntrMain with its literals; the buffer
HOOK_CARDS = ("speed-2", "speed-3", "speed-4", "speed-0-75", "speed-0-5", "fast-text", "travel-anywhere",
              "pc-anywhere", "hm-moves", "reusable-tms", "physical-special-split", "exp-share", "shiny-hunting",
              "roamer")


def test_the_resident_area_is_the_interrupt_buffers_unused_end():
    for code in builds.GAME_CODES:
        buffer = builds.resolve(code).intr_vblank + 0x30        # IntrMain_Buffer follows gIntrTable
        assert buffer + INTR_MAIN_SIZE <= ns.RESIDENT_BASE
        assert ns.RESIDENT_END <= buffer + INTR_MAIN_BUFFER_SIZE


def _installed(name, build):
    """The console after the shipped installer, `name` in the save when one payload cannot carry it."""
    memory = {build.intr_vblank: struct.pack("<I", build.vblank_intr | 1),
              build.vblank_intr: bytes.fromhex("7047"), build.run_text_printers: bytes.fromhex("7047"), 0x04000208: b"\x01\x00"}
    try:
        code, kept = bs.build_install_resident(name, build=build), {}
    except bs.BufferScriptError:
        code = bs.build_install_kept(build)
        kept = {"sav2": bytes(0xB20) + bs.build_resident_save_blob(name, build=build)}
    machine = bs._Machine(code, build=build, memory=memory, **kept)
    assert machine.call().param == build.vblank_intr | 1
    return machine.uc


@emulated
@pytest.mark.parametrize("name", [*sorted(bs.RESIDENT_HOOKS), "turbo-lite+noclip+noencounter"])
@pytest.mark.parametrize("code", builds.GAME_CODES)
def test_every_hook_outlives_the_ewram(code, name):
    from unicorn import UC_HOOK_CODE, arm_const as a

    build = builds.resolve(code)
    uc, ran = _installed(name, build), []
    vector = struct.unpack("<I", uc.mem_read(build.intr_vblank, 4))[0]
    assert ns.RESIDENT_BASE <= vector < ns.RESIDENT_END
    uc.hook_add(UC_HOOK_CODE, lambda *_: ran.append(1), None, build.vblank_intr, build.vblank_intr)
    for frame in range(2):
        uc.mem_write(0x02000000, bytes(0x40000))
        uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
        uc.reg_write(a.UC_ARM_REG_LR, STOP)
        uc.emu_start(vector, STOP, count=200_000)
        assert uc.reg_read(a.UC_ARM_REG_PC) == STOP and len(ran) == frame + 1


@pytest.mark.parametrize("slug", HOOK_CARDS)
def test_a_hook_card_runs_from_iwram_and_keeps_no_handler_in_ewram(slug):
    for code in builds.GAME_CODES:
        build, script = builds.resolve(code), bytes(team_cards.cards()[slug].scripts[code])
        assert struct.pack("<I", ns.RESIDENT_BASE) in script
        assert not any(struct.pack("<I", at) in script for at in range(0x0203FBFC, 0x0203FF60))
        assert struct.pack("<I", build.vblank_intr | 1) in script
