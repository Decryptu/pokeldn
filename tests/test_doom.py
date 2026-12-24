"""DOOM for Mom: the bundled ROM kept off the game's save chip, the transfer into unused ROM, Mom's
question, and the launcher; and the standalone homebrew ROM transfer."""

from importlib import resources
import random
import struct

import pytest

from pokeldn.frlg.gift import builder, doom_transfer, mg_script, rom_transfer
from pokeldn.frlg.mods import library
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.rom import buffer_script as bs, native_script as ns
from test_save_transfer import drive, session

needs_unicorn = pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
FIRST = doom_transfer.FIRST_BLOCK
ROM_SIZE = rom_transfer.BLOCKS * rom_transfer.BLOCK


def small_doom(blocks=5):
    rng = random.Random(7)
    return b"".join(rng.randbytes(900) + bytes(rng.randrange(256) for _ in range(8)) * 400
                    for _ in range(blocks))[:blocks * 4096 - 100]


def game_rom():
    """A game that uses its first 0x700 blocks and leaves the rest 0xFF."""
    return (random.Random(1).randbytes(4096) * 0x700).ljust(ROM_SIZE, b"\xff")


def run(image, rom, stop=lambda server: False, **kwargs):
    server = doom_transfer.DoomTransferServer(image, encoder_process=False, **kwargs)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: rom}
    drive(host, client, ticks=2_000_000, stop=lambda: stop(server))
    return server, client


def rom_of(client):
    return bytes(client.machine.uc.mem_read(bs.ROM_BASE, ROM_SIZE))


def test_the_app_offers_doom():
    assert library.bundled()["doom"].manifest.program == "doom"
    assert "--doom" not in builder.UNRELEASED_FLAGS


def test_the_mobile_builds_accept_the_bundled_file():
    """They stop on a file named like a private dump (examples/ios/build.py, examples/android/stage.py)."""
    data = resources.files("pokeldn.frlg").joinpath("data")
    assert not [f.name for f in data.iterdir() if f.name.endswith((".keys", ".pk3", ".ek3", ".sav", ".gba"))]


def test_no_code_of_the_sent_doom_can_make_an_address_on_the_save_chip():
    """Every Thumb literal load and shifted constant, read in the bundled ROM and in the one sent."""
    def addresses(rom):
        half = struct.unpack(f"<{len(rom) // 2}H", rom)
        found = set()
        for i in range(0x29000 // 2):
            if half[i] >> 11 == 9:                                      # ldr rd, [pc, #n]
                at = ((i * 2 + 4) & ~3) + (half[i] & 0xFF) * 4
                value = struct.unpack_from("<I", rom, at)[0]
                if (value & 0xFF000000 == 0x0E000000 and value & 0xFFFFFF < 0x10000
                        or 0xF1FF0000 <= value <= 0xF1FFFFFF):          # an address, or minus one
                    found.add(at)
            elif half[i] >> 11 == 4:                                    # movs rd, #n; lsls rd, rd, #s
                rd = half[i] >> 8 & 7
                for later in half[i + 1:i + 6]:
                    if later >> 11 == 0 and later & 7 == rd == later >> 3 & 7:
                        if (half[i] & 0xFF) << (later >> 6 & 31) & 0xFFFFFFFF == 0x0E000000:
                            found.add(i * 2)
                        break
        return found
    doom = doom_transfer.bundled_doom()
    assert addresses(doom) == set(doom_transfer.SAVE_LITERALS) | set(doom_transfer.SAVE_IMMEDIATES)
    sent = doom_transfer.without_save_access(doom)
    assert not addresses(sent) and len(sent) == len(doom)
    with pytest.raises(ValueError):
        doom_transfer.without_save_access(sent)


def test_the_stored_image_fits_the_unused_rom_and_opens_on_the_blank_kib():
    image = doom_transfer.stored_image(doom_transfer.bundled_doom())
    assert image[:0x400] == b"\xff" * 0x400 and image[0x404:0x408] == b"DOOM"
    assert struct.unpack_from("<II", image, 0x408) == (FIRST + 1, 549)
    assert FIRST + len(rom_transfer.blocks_of(image)) <= doom_transfer.END_BLOCK
    with pytest.raises(ValueError):
        doom_transfer.stored_image(bytes([1]) * 0x500000)


@needs_unicorn
def test_the_transfer_leaves_the_game_running_and_binds_mom_then_resumes():
    image, before = doom_transfer.stored_image(small_doom()), game_rom()
    server, client = run(image, before)
    assert server.outcome == "ready" and server.written == 6 and not client.rebooted
    assert client.result == mg_script.CLI_MSG_BUFFER_SUCCESS and len(client.activation_scripts) == 1
    after = rom_of(client)
    assert after[FIRST * 4096:FIRST * 4096 + len(image)] == image
    written = {n for n, _ in client.machine.rom_writes}
    assert set(range(FIRST, FIRST + 6)) <= written <= set(range(FIRST, FIRST + 6)) | rom_transfer.RESERVED

    again, client = run(image, after)
    assert again.outcome == "ready" and not client.machine.rom_writes

    hole = bytearray(after)
    hole[(FIRST + 2) * 4096:(FIRST + 3) * 4096] = b"\xff" * 4096
    third, client = run(image, bytes(hole))
    assert third.outcome == "ready" and rom_of(client)[FIRST * 4096:FIRST * 4096 + len(image)] == image


@needs_unicorn
def test_a_console_with_something_else_there_is_refused_and_nothing_is_written():
    rom = bytearray(game_rom())
    rom[(FIRST + 3) * 4096] = 1
    server, client = run(doom_transfer.stored_image(small_doom()), bytes(rom))
    assert server.outcome == "refused" and not client.machine.rom_writes and not client.activation_scripts


@needs_unicorn
@pytest.mark.parametrize("loaded", [True, False])
def test_mom_launches_doom_only_while_it_is_loaded(loaded):
    import unicorn
    from unicorn import arm_const as a
    doom, rom = small_doom(), bytearray(game_rom())
    image = doom_transfer.stored_image(doom)
    if loaded:
        rom[FIRST * 4096:FIRST * 4096 + len(image)] = image
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x04000000, 0x1000), (0x08000000, ROM_SIZE)):
        uc.mem_map(base, size)
    uc.mem_write(0x08000000, bytes(rom))
    uc.mem_write(0x04000208, b"\x01\x00")
    uc.mem_write(ns.SCRATCH, wce.DOOM_GUARD_STUB)
    calls = []

    def on_swi(uc, intno, _):
        number = uc.mem_read(uc.reg_read(a.UC_ARM_REG_PC) - 2, 1)[0]
        calls.append(number)
        if number == 0x48:
            sector, source = uc.reg_read(a.UC_ARM_REG_R0), uc.reg_read(a.UC_ARM_REG_R1)
            assert 0xFA000 <= sector < 0xFA000 + FIRST                  # the ROM copy, never the save chip
            uc.mem_write(0x08000000 + (sector - 0xFA000) * 4096, bytes(uc.mem_read(source, 4096)))
        elif number == 0:
            uc.emu_stop()
    uc.hook_add(unicorn.UC_HOOK_INTR, on_swi)
    stop = 0x02030000
    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, stop | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | 0x20)
    uc.emu_start(ns.SCRATCH | 1, stop, count=100_000)
    if not loaded:
        assert not calls and uc.reg_read(a.UC_ARM_REG_PC) == stop
        assert uc.mem_read(0x08000000, 0x1000) == rom[:0x1000]
        return
    assert calls == [0x48] * 5 + [0x01, 0x00]
    assert uc.mem_read(0x08000000, len(doom)) == doom
    assert uc.mem_read(0x04000208, 2) == b"\x00\x00" and uc.mem_read(0x03007FFA, 1) == b"\x00"


@needs_unicorn
def test_homebrew_rom_transfer_boots_without_librfu_check():
    homebrew = b"DOOM" * 4096  # 16 KiB standalone ROM with no librfu
    empty_rom = b"\xff" * ROM_SIZE
    server = rom_transfer.RomTransferServer(
        homebrew, live={0, 1}, base=b"", patch_librfu=False, encoder_process=False)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: empty_rom}
    drive(host, client, ticks=2_000_000, stop=lambda: client.rebooted)

    assert server.outcome == "booted"
    assert client.rebooted
    got = bytes(client.machine.uc.mem_read(bs.ROM_BASE, len(homebrew)))
    assert got == homebrew
