"""Nuzlocke, on the 12 cartridges [examples/mods/nuzlocke]."""

import struct

import pytest

pytest.importorskip("unicorn")
from mod_game import HP, ITEM, LEVEL, SAVE1, SPECIES, Game, every_cartridge  # noqa: E402
from pokeldn.frlg.mods import kit  # noqa: E402
from pokeldn.frlg.mods.kit import encode_text  # noqa: E402

pytestmark = pytest.mark.skipif(bool(kit.ready()), reason="no Arm toolchain")
RUN, PROMPT, STORAGE = SAVE1 + 0x3A94, 0x02033000, 0x02020000


class Run(Game):
    """On Route 1 with a ball, its scripts read as text: `said` holds what the player was told."""

    def __init__(self, code, chosen=None, begin=True):
        super().__init__(code, "nuzlocke", chosen)
        build, self.said, self.bag = self.build, [], []
        self.instead("run_script", self._script)
        self.instead("bag_message", lambda task, font, text, then: self.said.append(self.text(text)))
        self.instead("string_copy", lambda to, text, *_: self.uc.mem_write(to, self.raw(text) + b"\xff") or to + len(self.raw(text)))
        self.instead("add_item", lambda item, count, *_: self.bag.append(item) or 1)
        for name in ("start_wild_battle", "use_ball", "field_input", "white_out", "play_starts", "battle_caught"):
            self.replace(name, b"\x00\x20\x70\x47")             # only what the mod does
        self.uc.mem_write(build.gmain + 4, struct.pack("<I", build.cb2_overworld | 1))
        self.uc.mem_write(SAVE1 + 4, b"\1")
        self.uc.mem_write(SAVE1 + 0x430, struct.pack("<H", 4))
        self.write("storage", struct.pack("<I", STORAGE))
        self.write("map", bytes((0x65,)), 0x14)
        self.specials = 0
        self.uc.hook_add(4, lambda *_: setattr(self, "specials", self.specials + 1),
                         begin=self.word(self.table["specials"]) & ~1, end=self.word(self.table["specials"]) & ~1)
        self.hook("play_starts")
        if begin:
            self.add(0, 1, 10)
            self.count(1)
            self.hook("field_input")
            self.answer(1)
            self.said.clear()

    def raw(self, at):
        out = bytes(self.uc.mem_read(at, 200))
        return out[:out.index(0xFF)]

    def text(self, at):
        return self.raw(at)

    def _script(self, script, *_):
        words = struct.unpack("<5I", self.uc.mem_read(script, 20))
        if words[0] == 0x000F0069 and words[2] == 0x23000509:
            self.said.append(self.text(words[1]))
            self.then = words[3]
        else:
            self.said.append(self.text(struct.unpack("<I", self.uc.mem_read(script + 3, 4))[0]))
            self.then = 0

    def hook(self, name, *args):
        from pokeldn.frlg.mods import hooks
        return self.call(hooks.PAGE + hooks.ENTRIES + hooks.NAMES.index(name) * hooks.ENTRY, *args)

    def answer(self, yes):
        self.write("script_result", struct.pack("<H", yes))
        self.call(self.then)

    def count(self, n):
        self.uc.mem_write(self.table["party_count"], bytes((n,)))

    def frame(self):
        """The mod's mod_frame(), as V-blank runs it."""
        self.call(self.word(self.slot_at + 4))

    @property
    def slot_at(self):
        from pokeldn.frlg.mods import resident
        return resident.slot_base(self.slot)

    def meet(self, species, throw=True):
        """A wild one -> what the bag answers to a ball, None when it is thrown."""
        self.said.clear()
        self.hook("field_input")
        self.add(0, species, 5, at=self.table["enemy_party"])
        self.hook("start_wild_battle")
        self.hook("use_ball", 0)
        return self.said[-1] if self.said else None

    def catch(self):
        self.hook("battle_caught")
        self.hook("battle_caught")


def _starts(text, words):
    return text.startswith(encode_text(words)[:-1])


@every_cartridge
def test_nothing_happens_before_the_player_says_yes(code):
    game = Run(code, begin=False)
    game.hook("field_input")
    assert not game.said                                        # nobody in the party yet
    game.add(0, 1, 10)
    game.count(1)
    game.hook("field_input")
    assert _starts(game.said[0], "Start a NUZLOCKE?")
    game.answer(0)
    game.hook("field_input")
    game.set(game.mon(), HP, 0)
    game.frame()
    game.hook("field_input")
    assert len(game.said) == 1 and game.get(game.mon(), SPECIES) == 1 and game.meet(16) is None and game.meet(19) is None


@every_cartridge
def test_an_area_gives_one_pokemon(code):
    game = Run(code)
    assert game.meet(1) and b"\xfd" not in game.said[0][:2]     # BULBASAUR is of the party: its family is known
    assert game.meet(2) and game.meet(3)
    assert game.meet(16) is None                                # the first, PIDGEY
    assert _starts(game.meet(19), "{STR_VAR_1} has already")
    assert game.said[-1].endswith(b"\xfc\x09")                 # the bag comes back once A is pressed
    game.write("map", bytes((0x66,)), 0x14)
    assert game.meet(16) is None                                # another area; PIDGEY was not caught
    game.catch()
    game.write("map", bytes((0x67,)), 0x14)
    assert _starts(game.meet(18), "You had one") and game.meet(19) is None
    game.instead("is_shiny", lambda *_: 1)
    assert game.meet(18) is None and game.meet(41) is None
    game.instead("is_shiny", lambda *_: 0)
    assert game.meet(41)


@every_cartridge
def test_whoever_faints_goes_to_the_last_box_for_good(code):
    game = Run(code)
    game.add(1, 25, 12, item=139)
    game.add(2, 16, 9)
    game.count(3)
    game.set(game.mon(1), HP, 0)
    game.frame()
    game.set(game.mon(1), HP, 20)                               # a REVIVE, or a POKEMON CENTER, comes too late
    game.hook("field_input")
    assert _starts(game.said[-1], "{STR_VAR_1} is gone") and game.bag == [139]
    assert [game.get(game.mon(i), SPECIES) for i in range(3)] == [1, 16, 0]
    grave = game.game("boxed_mon", 13, 0)
    assert game.get(grave, SPECIES) == 25 and game.get(grave, ITEM) == 0
    assert struct.unpack_from("<H", game.uc.mem_read(RUN, 28), 20)[0] == 1
    game.uc.mem_write(game.mon(2), bytes(game.uc.mem_read(grave, 80)) + struct.pack("<I4B8H", 0, 12, 255, 9, 0, *(9,) * 8)[:20])
    game.count(3)
    game.hook("field_input")                                    # taken out of the box: it goes back, and counts once
    assert game.get(game.mon(2), SPECIES) == 0 and struct.unpack_from("<H", game.uc.mem_read(RUN, 28), 20)[0] == 1


@every_cartridge
def test_losing_everyone_ends_the_run(code):
    game = Run(code)
    game.set(game.mon(), HP, 0)
    game.frame()
    game.hook("white_out")
    game.set(game.mon(), HP, 20)
    game.hook("field_input")
    assert _starts(game.said[-1], "{PLAYER} is out of usable") and game.get(game.mon(), SPECIES) == 1
    game.hook("field_input")
    assert len(game.said) == 1 and game.meet(16) is None and game.meet(16) is None


@every_cartridge
def test_the_level_limit_follows_the_badges(code):
    game = Run(code, {"cap": "on"})
    battle = 0x02034000
    game.write("battle_struct", struct.pack("<I", battle))
    game.replace("battle_exp", b"\x00\x20\x70\x47")

    def passed_over(level):
        game.add(0, 1, level)
        game.uc.mem_write(battle, bytes(0x80))
        game.uc.mem_write(battle + 0x53, b"\1")
        game.write("battle_busy", bytes(4))
        game.write("battle_scripting", b"\2", 0x1C)
        game.hook("battle_exp")
        return game.read("battle_scripting", 1, 0x1C) == b"\5"
    assert not passed_over(13) and passed_over(14) and game.get(game.mon(), LEVEL) == 14
    game.game("flag_set", 0x820)
    assert not passed_over(20) and passed_over(21)
