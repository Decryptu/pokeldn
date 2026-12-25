"""Quality of Life, on the 12 cartridges [examples/mods/qol]."""

import struct

import pytest

pytest.importorskip("unicorn")
from mod_game import (FRIENDSHIP, HP, SAVE1, SPECIES, STATUS, WORK, Game, every_cartridge)  # noqa: E402
from pokeldn.frlg.mods import kit  # noqa: E402

pytestmark = pytest.mark.skipif(bool(kit.ready()), reason="no Arm toolchain")
OFF = {"run": "off", "hms": "off", "poison": "off", "tms": "off", "evolve": "off", "text": "off"}


def _check_move(console, move):
    """A script's checkpartymove -> (who, their species)."""
    console.uc.mem_write(WORK + 0x40, struct.pack("<H", move))
    console.uc.mem_write(WORK + 0x20, struct.pack("<3I", 0, 0, WORK + 0x40))
    console.call(console.addresses["check_party_move"], WORK + 0x20)
    return struct.unpack("<H", console.read("script_result", 2))[0], struct.unpack("<H", console.read("script_var_4", 2))[0]


@every_cartridge
def test_an_hm_in_the_bag_does_its_work_untaught(code):
    console, plain = Game(code, "qol"), Game(code, "qol", OFF)
    for c in (console, plain):
        c.add(0, 25, 20)                                        # PIKACHU, then BLASTOISE and CHARIZARD
        c.add(1, 9, 40)
        c.add(2, 6, 40)
    assert _check_move(console, 57)[0] == 6 and not console.game("party_has_surf")      # no HM03 yet
    console.has = {341: 1, 340: 1, 343: 1}
    plain.has = dict(console.has)
    assert _check_move(console, 57) == (1, 9) and console.game("party_has_surf") & 0xFF == 1
    assert _check_move(plain, 57)[0] == 6 and not plain.game("party_has_surf") & 0xFF
    console.add(2, 131, 40, moves=(57,))                        # LAPRAS knows it: it goes first
    assert _check_move(console, 57) == (2, 131)
    console.add(2, 6, 40)

    menu = 0x02034000                                           # the party menu of CHARIZARD, on a route
    console.write("party_menu_inside", struct.pack("<I", menu))
    console.write("map", b"\x03", 0x17)

    def actions(place):
        console.uc.mem_write(menu, bytes(0x40))
        console.game("party_actions", console.table["party"], place)
        return list(console.uc.mem_read(menu + 0x0F, console.uc.mem_read(menu + 0x17, 1)[0]))
    before = actions(2)
    console.game("flag_set", 0x822)
    assert actions(2) == [before[0], 0x14, *before[1:]] and actions(1) == before
    console.uc.mem_write(SAVE1 + 0x30, b"\1")                   # a dark cave, and the first badge
    console.game("flag_set", 0x820)
    console.write("map", b"\x04", 0x17)
    assert actions(0) == [before[0], 0x12, *before[1:]] and actions(2) == before


@every_cartridge
def test_poison_never_faints_anyone_and_running_is_allowed_indoors(code):
    console, plain = Game(code, "qol"), Game(code, "qol", OFF)
    for c in (console, plain):
        c.instead("sound", lambda *_: 0)
        c.add(0, 25, 20, status=8, hp=1)
        c.add(1, 9, 20, status=8, hp=9)
        c.write("map", b"\0", 0x19)
    assert plain.game("poison_step") == 2 and plain.get(plain.mon(), HP) == 0
    assert console.game("poison_step") == 1
    assert [console.get(console.mon(i), f) for i in (0, 1) for f in (HP, STATUS)] == [1, 0, 8, 8]
    assert plain.game("running_disallowed", 0) == 1
    assert console.game("running_disallowed", 0) == 0 and console.game("running_disallowed", 0x0A) == 1


@every_cartridge
def test_trade_evolutions_come_with_a_level(code):
    console, plain = Game(code, "qol"), Game(code, "qol", OFF)

    def target(species, level, c=console, kind=0, **fields):
        return c.game("evolution_target", c.add(0, species, level, **fields), kind, 0) & 0xFFFF
    assert target(64, 36) == 65 and target(64, 35) == 0 and target(64, 36, plain) == 0      # KADABRA
    assert target(64, 36, item=195) == 0 and target(64, 36, kind=3) == 0
    assert target(16, 18) == 17                                 # PIDGEY as ever
    assert target(95, 50, item=199) == 0                        # STEELIX waits for the National Pokedex
    console.instead("national_dex", lambda *_: 1)
    assert target(95, 50, item=199) == 208 and target(95, 50) == 0
    assert target(133, 20, friendship=220, item=93) == 196 and target(133, 20, friendship=219, item=93) == 0
    assert target(133, 20, friendship=220, item=94) == 197 and target(133, 20, friendship=220) == 0


def test_the_fields_the_mod_reads_are_the_ones_it_names():
    console = Game("BPRE", "qol")
    at = console.add(0, 133, 20, friendship=77)
    assert (console.get(at, SPECIES), console.get(at, FRIENDSHIP)) == (133, 77)


@every_cartridge
def test_a_tm_stays_in_the_bag_when_it_teaches_and_only_then(code):
    from pokeldn.frlg.mods import hooks
    for options, taught in ({}, 0), (OFF, 1):
        console = Game(code, "qol", options)
        entry = lambda name: hooks.PAGE + hooks.ENTRIES + hooks.NAMES.index(name) * hooks.ENTRY
        console.replace("remove_bag_item", b"\x70\x47")
        gone, at = [], console.addresses["remove_bag_item"] + len(console.hooked["remove_bag_item"][0])
        console.uc.hook_add(4, lambda uc, *_: gone.append(1), begin=at, end=at)
        teach = bytes.fromhex("01210148014b1847")        # RemoveBagItem(item, 1)

        def learn(item):
            pad = b"" if (console.addresses["learned_move"] + len(console.hooked["learned_move"][0])) % 4 == 0 else b"\xc0\x46"
            console.replace("learned_move", pad + teach + struct.pack("<2I", item, entry("remove_bag_item") | 1))
            console.uc.ctl_flush_tb()
            console.call(entry("learned_move"), 0)
            return len(gone)
        assert learn(289) == taught and learn(13) == taught + 1
        console.call(entry("remove_bag_item"), 289, 1)          # sold, or tossed
        assert len(gone) == taught + 2


@every_cartridge
def test_exp_is_scaled_and_shared_before_it_is_given(code):
    def worked_out(**chosen):
        console = Game(code, "qol", chosen)
        battle, script = 0x02034000, 0x02034800
        for place, species in enumerate((25, 9, 6)):
            console.add(place, species, 20)
        console.set(console.mon(2), HP, 0)
        console.uc.mem_write(script, b"\x23\0")
        console.write("battle_struct", struct.pack("<I", battle))
        console.write("battle_script", struct.pack("<I", script))
        console.write("battle_kind", bytes(4))
        console.write("sent_out", b"\1")
        console.write("battler_party", bytes(8))
        console.write("battle_mons", struct.pack("<H", 16), 0)
        console.write("battle_mons", b"\x15", 0x2A)
        console.write("battle_scripting", b"\1", 0x1C)
        console.write("battle_busy", bytes(4))
        console.game("battle_exp")
        assert console.read("battle_scripting", 1, 0x1C) == b"\2" and console.read("battle_busy", 4) == bytes(4)
        return struct.unpack("<H", console.uc.mem_read(battle + 0x50, 2))[0], console.uc.mem_read(battle + 0x53, 1)[0]
    plain = 55 * 21 // 7
    assert worked_out(rate="x2") == (plain * 2, 1) and worked_out(rate="x0.5") == (plain // 2, 1)
    assert worked_out(party="Half") == (plain, 3)               # the third has fainted


@every_cartridge
def test_a_catch_gives_exp_then_goes_on(code):
    console = Game(code, "qol")
    battle, script = 0x02034000, 0x02034800
    console.write("battle_struct", struct.pack("<I", battle))
    console.write("battle_script", struct.pack("<I", script))
    console.game("battle_caught")
    ours, = struct.unpack("<I", console.read("battle_script", 4))
    assert bytes(console.uc.mem_read(ours, 7)) == b"\x23\0\x28" + struct.pack("<I", script)
    console.write("battle_script", struct.pack("<I", script))
    console.add(0, 16, 5, at=console.table["enemy_party"])
    console.game("battle_caught")                               # back from it: the game's own command runs
    assert struct.unpack("<I", console.read("battle_script", 4))[0] == script + 5


@every_cartridge
def test_a_moves_type_says_how_effective_it_is(code):
    console, shown = Game(code, "qol"), []
    console.instead("battle_text", lambda text, window, *_: shown.append(bytes(console.uc.mem_read(text, 32)).split(b"\xff")[0]))

    def mark(move, *types, ability=0):
        shown.clear()
        console.write("battle_kind", bytes(4))
        console.write("battler", b"\0")
        console.write("move_cursor", b"\0")
        console.write("battle_buffer", struct.pack("<H", move), 4)
        console.write("battle_mons", bytes((ability, types[0], types[-1])), 0x58 + 0x20)
        console.game("show_move_type")
        return shown[-1].split(b"\xfc")[0]
    digits = {n: 0xA1 + n for n in range(10)}
    assert mark(89, 13) == bytes((0xB9, digits[2], 0xBA))       # EARTHQUAKE on ELECTRIC
    assert mark(89, 13, 8) == bytes((0xB9, digits[4], 0xBA)) and mark(89, 2) == bytes((0xB9, digits[0], 0xBA))
    assert mark(89, 7, 3, ability=26) == bytes((0xB9, digits[0], 0xBA))     # GASTLY floats
    assert mark(33, 5) == bytes((0xB9, digits[0], 0xAD, digits[5], 0xBA))
    for move, foe in ((33, 0), (45, 5)):                        # TACKLE on NORMAL, and GROWL: as the game has it
        mark(move, foe)
        assert len(shown) == 1
