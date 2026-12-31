"""The PC, the game console and the TV of the player's house as what starts a gift [places.py]."""

import struct

import pytest

from pokeldn.frlg.gift import (
    doom_transfer, gift_registry, linux_transfer, mg_script, mg_server, places, rom_transfer,
)
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.rom import buffer_script as bs, builds
from test_doom import game_rom, rom_of, small_doom
from test_linux import small_linux
from test_save_transfer import drive, session

CODES = sorted(places.EVENTS)
needs_unicorn = pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
BPRF = builds.for_game_code(b"BPRF")


def house(events=places.EVENTS["BPRF"]):
    rom = bytearray(game_rom())
    for at, script in events.values():
        struct.pack_into("<I", rom, at - 0x08000000, script)
    return bytes(rom)


def play(server, rom):
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: rom}
    drive(host, client, ticks=2_000_000, stop=lambda: False)
    return client


def pointed(rom, name):
    return struct.unpack_from("<I", rom, places.EVENTS["BPRF"][name][0] - 0x08000000)[0]


def block_at(rom, name):
    at = places.PLACES[name].block * 4096
    return rom[at:at + 4096]


def test_every_cartridge_has_its_three_places_and_nothing_else_is_kept_in_their_blocks():
    assert len(CODES) == 12
    for code in CODES:
        assert builds.for_game_code(code.encode()).game_code == code
        assert set(places.EVENTS[code]) == set(places.PLACES)
        assert all(at % 4 == 0 for at, _ in places.EVENTS[code].values())
    blocks = {p.block for p in places.PLACES.values()}
    assert len(blocks) == 3 and max(blocks) < 0xF40 and min(blocks) * 4096 + 0x08000000 > doom_transfer.BLANK + 0x400
    assert not blocks & rom_transfer.RESERVED
    linux = range(linux_transfer.FIRST_BLOCK, linux_transfer.FIRST_BLOCK + len(rom_transfer.blocks_of(linux_transfer.bundled_linux())))
    doom = range(doom_transfer.FIRST_BLOCK, doom_transfer.END_BLOCK)
    assert not set(linux) & set(doom)


@needs_unicorn
def test_linux_on_the_pc_and_doom_on_the_console_leave_each_other_and_mom_alone():
    linux = linux_transfer.LinuxTransferServer(small_linux(), encoder_process=False)
    linux.place = "pc"
    client = play(linux, house())
    assert linux.outcome == "ready" and client.result == mg_script.CLI_MSG_BUFFER_SUCCESS
    assert not client.activation_scripts                                    # the save's script is another gift's
    rom = rom_of(client)
    doom = doom_transfer.DoomTransferServer(doom_transfer.stored_image(small_doom()), encoder_process=False)
    doom.place = "console"
    client = play(doom, rom)
    assert doom.outcome == "ready" and not client.activation_scripts
    after = rom_of(client)
    events = places.EVENTS["BPRF"]
    assert pointed(after, "pc") == 0x08F10000 and pointed(after, "console") == 0x08F11000
    assert pointed(after, "tv") == events["tv"][1]
    assert block_at(after, "pc").startswith(wce.linux_field_script(otherwise=events["pc"][1]))
    assert block_at(after, "console").startswith(wce.doom_field_script(otherwise=events["console"][1]))
    at = linux_transfer.FIRST_BLOCK * 4096
    assert after[at:at + len(small_linux())] == small_linux()

    site = events["pc"][0] - 0x08000000                                     # four bytes of the game's own block
    block, before = site & ~0xFFF, house()
    changed = [n for n in range(block, block + 4096) if after[n] != before[n]]
    allowed = {events[n][0] - 0x08000000 + k for n in ("pc", "console") for k in range(4)}
    assert changed and set(changed) <= allowed

    again = linux_transfer.LinuxTransferServer(small_linux(), encoder_process=False)
    again.place = "pc"
    assert play(again, after) and again.outcome == "ready"


@needs_unicorn
def test_a_rom_whose_event_is_not_the_games_is_left_as_it_is():
    events = dict(places.EVENTS["BPRF"], pc=(places.EVENTS["BPRF"]["pc"][0], 0x08123456))
    server = linux_transfer.LinuxTransferServer(small_linux(), encoder_process=False)
    server.place = "pc"
    client = play(server, house(events))
    assert server.outcome == "not-written" and pointed(rom_of(client), "pc") == 0x08123456


@needs_unicorn
def test_an_ordinary_gift_is_still_the_delivery_mans_and_the_pc_starts_it_too():
    gift = gift_registry.compile_definition(gift_registry.GIFT_REGISTRY.entry("master-ball").definition)
    card, script = gift.card, gift.ram_script
    inner = mg_server.MysteryGiftServer(card, script)
    server = places.PlacedGiftServer("pc", inner)
    client = play(server, house())
    assert server.result == inner.result == mg_server.SVR_MSG_CARD_SENT
    assert client.saved_card == card and client.saved_ram_script[:len(script)] == script
    after = rom_of(client)
    assert pointed(after, "pc") == 0x08F10000
    assert block_at(after, "pc") == places.script_block("pc", BPRF)


@needs_unicorn
@pytest.mark.parametrize("magic", [51, 0])
def test_the_pc_goes_on_with_the_script_the_save_holds_if_there_is_one(magic):
    import unicorn
    from unicorn import arm_const as a
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x08000000, 0x1000000)):
        uc.mem_map(base, size)
    saved = 0x02025524
    uc.mem_write(0x08F10000, places.script_block("pc", BPRF))
    uc.mem_write(BPRF.sb1ptr, saved.to_bytes(4, "little"))
    uc.mem_write(saved + 0x3620, bytes([magic, 0xFF, 0xFF, 0xFF]))
    uc.mem_write(BPRF.setup_script, b"\x70\x47")
    started = []
    uc.hook_add(unicorn.UC_HOOK_CODE, lambda uc, *_: started.append(uc.reg_read(a.UC_ARM_REG_R0)),
                begin=BPRF.setup_script, end=BPRF.setup_script)
    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, 0x02030001)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | 0x20)
    uc.emu_start((0x08F10000 + places.STUB_AT) | 1, 0x02030000, count=100)
    assert started == ([saved + 0x3624] if magic == 51 else [])
    assert uc.mem_read(BPRF.selected_object, 1) == b"\x0f"


@pytest.mark.parametrize("code", CODES)
def test_what_mom_starts_fits_a_place_with_nobody_to_face(code):
    from pokeldn.frlg.gift import bad_apple_transfer, kanto3d_transfer, minecraft_transfer, roamers_transfer

    class BadApple:
        NAME = bad_apple_transfer.BadAppleTransferServer.NAME
        mom_script = staticmethod(wce.build_bad_apple_script)
    build = builds.for_game_code(code.encode())
    for kind in (BadApple, kanto3d_transfer.Kanto3DTransferServer, minecraft_transfer.MinecraftTransferServer,
                 roamers_transfer.RoamersTransferServer, linux_transfer.LinuxTransferServer, doom_transfer.DoomTransferServer):
        for name in places.PLACES:
            raw = places.script_block(name, build, kind)
            assert len(raw) == 4096 and places.EVENTS[code][name][1].to_bytes(4, "little") in raw
            assert b"\x6a\x5a" not in raw                                   # lock, faceplayer
            server = type("Ready", (), {"NAME": kind.NAME, "place": name})
            places.ready(server)                                            # the lines fit the console's window
