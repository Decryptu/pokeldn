"""Randomizer, on the 12 cartridges [examples/mods/randomizer]."""

import struct

import pytest

pytest.importorskip("unicorn")
from mod_game import ITEM, LEVEL, SAVE1, SPECIES, WORK, Game, every_cartridge  # noqa: E402
from pokeldn.frlg.mods import hooks, kit, resident  # noqa: E402

pytestmark = pytest.mark.skipif(bool(kit.ready()), reason="no Arm toolchain")
SPECIES_COUNT, MOVES = 412, 355
VALID = [*range(1, 252), *range(277, 412)]
LEGENDS = {144, 145, 146, 150, 151, 243, 244, 245, 249, 250, 251, *range(401, 411)}
EVERYTHING = {"stats": "on", "types": "on", "moves": "on"}


class Cartridge(Game):
    def __init__(self, code, chosen=None):
        super().__init__(code, "randomizer", {"seed": 512, **(chosen or {})})
        self.limit = 60_000_000
        t = self.table
        first = self.word(t["learnsets"] + 4)
        self.tables = {"species": (t["species_info"], SPECIES_COUNT * 28), "moves": (t["battle_moves"], MOVES * 12),
                       "evolutions": (t["evolutions"], SPECIES_COUNT * 40), "learnsets": (first, t["evolutions"] - first)}
        self.replace("field_input", b"\x00\x20\x70\x47")
        self.write("map", b"\x65", 0x14)

    def hook(self, name, *args):
        return self.call(hooks.PAGE + hooks.ENTRIES + hooks.NAMES.index(name) * hooks.ENTRY, *args)

    def all(self):
        return {name: bytes(self.uc.mem_read(*where)) for name, where in self.tables.items()}

    def choose(self, build, chosen):
        """Sent again with other options."""
        from pokeldn.frlg.mods import manifest
        options = manifest.choose(self.mod.manifest.options, chosen)
        self.uc.mem_write(resident.slot_base(self.slot) + resident.OPTIONS_OFFSET, struct.pack(f"<{len(options)}H", *options))
        self.uc.ctl_flush_tb()


def _total(species, s):
    return sum(species[s * 28:s * 28 + 6])


def _lists(raw):
    out, now = [], []
    for value, in struct.iter_unpack("<H", raw):
        if value == 0xFFFF:
            out.append(now)
            now = []
        else:
            now.append((value & 511, value >> 9))
    return out


@every_cartridge
def test_the_tables_change_within_their_rules_and_come_back(code):
    game = Cartridge(code, EVERYTHING)
    before = game.all()
    game.hook("field_input")
    after = game.all()
    assert all(after[name] != before[name] for name in before)
    old, new = before["species"], after["species"]
    evolutions = [[struct.unpack_from("<3H", before["evolutions"], s * 40 + i * 8) for i in range(5)] for s in range(SPECIES_COUNT)]
    for s in VALID:
        assert sorted(old[s * 28:s * 28 + 6]) == sorted(new[s * 28:s * 28 + 6]) and old[s * 28 + 8:s * 28 + 28] == new[s * 28 + 8:s * 28 + 28]
        assert all(t < 18 and t != 9 for t in new[s * 28 + 6:s * 28 + 8])
        for method, _, to in evolutions[s]:
            if method:                                          # the family keeps one type
                assert new[s * 28 + 6:s * 28 + 8] == new[to * 28 + 6:to * 28 + 8]
        for i in range(5):
            method, param, to = struct.unpack_from("<3H", after["evolutions"], s * 40 + i * 8)
            assert bool(method) == bool(evolutions[s][i][0]) and method not in (2, 3, 5, 6, 15)
            if to != evolutions[s][i][2]:
                assert 1 <= to <= 150 and to not in LEGENDS and _total(new, to) > _total(new, s)
    for m in range(MOVES):
        a, b = before["moves"][m * 12:m * 12 + 12], after["moves"][m * 12:m * 12 + 12]
        assert a[0] == b[0] and a[4:] == b[4:] and (a[1] > 1 or a == b) and (b[1] > 1) == (a[1] > 1)
    was, now = _lists(before["learnsets"]), _lists(after["learnsets"])
    assert [[level for _, level in x] for x in was] == [[level for _, level in x] for x in now]
    for moves in now:
        names = [m for m, _ in moves]
        assert len(set(names)) == len(names) and 165 not in names and all(1 <= m < MOVES for m in names)
        assert 1 < after["moves"][names[0] * 12 + 1] <= 60

    game.hook("field_input")                                    # once is enough
    assert game.all() == after
    game.uc.mem_write(resident.STATE, bytes(0x400))             # a soft reset
    game.hook("field_input")
    assert game.all() == after
    game.choose(None, {"seed": 9, **EVERYTHING})
    game.hook("field_input")
    other = game.all()
    assert all(other[name] != after[name] for name in after)
    game.choose(None, {"seed": 512, **EVERYTHING})
    game.hook("field_input")
    assert game.all() == after                                  # the seed is all there is to it
    talk = game.word(resident.slot_base(0) + 8)
    game.call(talk, 0)
    assert game.all() == before                                 # turned off


@every_cartridge
def test_wild_ones_and_teams_are_replaced_by_their_equals(code):
    game = Cartridge(code)
    info = game.all()["species"]
    seen = []
    at = game.addresses["generate_wild"] + len(game.hooked["generate_wild"][0])
    game.replace("generate_wild", b"\x70\x47")
    game.uc.hook_add(4, lambda uc, *_: seen.append(uc.reg_read(66) & 0xFFFF), begin=at, end=at)     # r0

    def wild(species, section=0x65):
        game.write("map", bytes((section,)), 0x14)
        game.hook("generate_wild", species, 5, 0)
        return seen[-1]
    got = {s: wild(s) for s in (16, 19, 10, 144, 150, 201, 129)}
    assert got[201] == 201 and got[144] in LEGENDS and got[150] in LEGENDS and got[16] == wild(16)
    for s in (16, 19, 10, 129):
        assert got[s] in VALID and got[s] not in LEGENDS and got[s] != s and abs(_total(info, got[s]) - _total(info, s)) < 100
    assert len({wild(16, section) for section in range(0x65, 0x75)}) > 8

    kanto = Cartridge(code, {"pool": "Kanto 151"})
    game.write("battle_kind", struct.pack("<I", 8))
    kanto.write("battle_kind", struct.pack("<I", 8))
    record = 32 if code.endswith("J") else 40
    rival = next(n for n in range(1, 700) if game.read("trainers", 1, n * record + 1) == b"\x51"
                 and struct.unpack("<I", game.read("trainers", 4, n * record + record - 8))[0] == 1)
    for console in (game, kanto):
        party = console.table["enemy_party"]
        console.uc.mem_write(party, bytes(600))
        console.game("trainer_party", party, rival)
        assert console.get(party, LEVEL) == 5
        ball = console.get(party, SPECIES)
        assert ball in (starters := _starters(console)) and len(set(starters)) == 3
        assert console is game or max(starters) <= 151


def _starters(console):
    out = []
    for species in (1, 4, 7):
        console.uc.mem_write(console.table["party"], bytes(600))
        at = console.addresses["script_give_mon"]
        out.append(_given(console, species))
        assert at
    return out


def _given(console, species):
    """The species ScriptGiveMon() is really called with."""
    from unicorn import arm_const as a
    seen = []
    keep = console.uc.hook_add(4, lambda uc, *_: seen.append(uc.reg_read(a.UC_ARM_REG_R0) & 0xFFFF),
                               begin=console.table["create_mon"] & ~1, end=console.table["create_mon"] & ~1)
    entry = hooks.PAGE + hooks.ENTRIES + hooks.NAMES.index("script_give_mon") * hooks.ENTRY
    size = len(console.hooked["script_give_mon"][0])
    first = console.addresses["script_give_mon"] + size
    keep2 = console.uc.hook_add(4, lambda uc, *_: seen.append(uc.reg_read(a.UC_ARM_REG_R0) & 0xFFFF), begin=first, end=first)
    before = bytes(console.uc.mem_read(first, 2))
    console.replace("script_give_mon", b"\x70\x47")
    console.uc.ctl_flush_tb()
    console.call(entry, species, 5, 0)
    console.uc.hook_del(keep)
    console.uc.hook_del(keep2)
    console.uc.mem_write(first, before)
    return seen[-1]


@every_cartridge
def test_a_script_names_shows_and_gives_the_same_one(code):
    game = Cartridge(code)
    context, script, said = WORK + 0x40, WORK + 0x80, []
    given = _given(game, 131)
    assert given != 131 and _given(game, 25) == 25              # LAPRAS is a gift; PIKACHU is not one of them
    for name, raw, at in (("script_species_name", bytes((0,)) + struct.pack("<H", 131), 1),
                          ("script_cry", struct.pack("<2H", 131, 0), 0), ("script_mon_pic", struct.pack("<H2B", 131, 1, 1), 0)):
        body = game.addresses[name] + len(game.hooked[name][0])
        game.replace(name, b"\x70\x47")
        said.clear()

        def reached(uc, *_):
            now = game.word(context + 8)
            said.append(struct.unpack("<H", uc.mem_read(now + at, 2))[0])
            uc.mem_write(context + 8, struct.pack("<I", now + len(raw)))
        game.uc.hook_add(4, reached, begin=body, end=body)
        for species, expected in ((131, given), (25, 25)):
            game.uc.mem_write(script, raw.replace(b"\x83\0", struct.pack("<H", species)))
            game.uc.mem_write(context, struct.pack("<3I", 0, 0, script))
            game.hook(name, context)
            assert said[-1] == expected and game.word(context + 8) == script + len(raw)


@every_cartridge
def test_items_change_but_never_what_the_game_needs(code):
    game = Cartridge(code)
    script, context = WORK + 0x80, WORK + 0x40
    game.replace("script_call_std", b"\x70\x47")

    def found(item, who=1, std=1):
        game.uc.mem_write(script, bytes((std,)))
        game.uc.mem_write(context, struct.pack("<3I", 0, 0, script))
        game.game("var_set", 0x8000, item)
        game.game("var_set", 0x800F, who)
        game.hook("script_call_std", context)
        return game.game("var_get", 0x8000) & 0xFFFF
    for item in (1, 0, 339, 345, 259, 350, 361):                # MASTER BALL, HMs, key items
        assert found(item) == item
    assert found(13, std=5) == 13
    drawn = {found(13, who) for who in range(1, 40)}
    assert len(drawn) > 20 and all(1 < i < 339 and game.game("item_pocket", i) & 0xFF != 2 for i in drawn) and found(13, 3) == found(13, 3)

    shop, shelf = WORK + 0x100, []
    game.replace("mart", b"\x70\x47")
    body = game.addresses["mart"] + len(game.hooked["mart"][0])
    game.uc.hook_add(4, lambda uc, *_: shelf.append(struct.unpack("<9H", uc.mem_read(uc.reg_read(66), 18))), begin=body, end=body)
    game.uc.mem_write(shop, struct.pack("<9H", 4, 13, 14, 18, 85, 86, 75, 30, 0))
    game.hook("mart", shop)
    sold = shelf[-1]
    assert sold[:2] == (4, 13) and sold[8] == 0 and len(set(sold)) == 9 and all(game.game("item_price", i) & 0xFFFF for i in sold[2:8])
    assert max(sold) < 289
    game.uc.mem_write(shop, struct.pack("<9H", 293, 303, 316, 319, 331, 333, 0, 0, 0))
    game.hook("mart", shop)
    assert len(set(shelf[-1][:6])) == 6 and all(289 <= i <= 338 for i in shelf[-1][:6]) and not shelf[-1][6]


@every_cartridge
def test_a_trade_asks_for_someone_who_lives_on_a_route(code):
    game = Cartridge(code)
    names = {}
    game.instead("species_text", lambda to, species, *_: names.update({to: species & 0xFFFF}))
    for trade in range(9):
        game.write("script_var_4", struct.pack("<H", trade))
        asked = game.game("trade_info") & 0xFFFF
        offered = struct.unpack("<H", game.read("trades", 2, trade * 60 + 12))[0]
        given = names[game.table["text_2"]]
        assert names[game.table["text_1"]] == asked and asked in VALID and given in VALID and given != offered
    game.add(0, 25, 23)
    game.game("trade_mon", 0, 8)
    mon = game.table["enemy_party"]
    assert game.get(mon, SPECIES) == given and game.get(mon, LEVEL) == 23 and game.get(mon, 13)
    assert SAVE1 and ITEM
