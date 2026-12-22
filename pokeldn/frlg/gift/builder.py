"""The app's FireRed/LeafGreen gift builder: a preset, or a gift built from a plain form state (JSON),
compiled to a .pokegift for every cartridge [docs/gifts.md]."""

import hashlib
import re
from dataclasses import dataclass, field
from typing import Callable

from pokeldn import gifts
from pokeldn.frlg.gift import file as gift_file, wonder_news
from pokeldn.frlg.gift import gift_composer as gc, wonder_card_events as events
from pokeldn.frlg.gift.gift_registry import GIFT_REGISTRY
from pokeldn.frlg.gift.stamp_rally import MysteryGiftDistribution
from pokeldn.frlg.rom import buffer_script, builds, custom_code
from pokeldn.frlg.save.species_names import SPECIES

CARTRIDGES = {code: (f"{'FireRed' if build.version == 'firered' else 'LeafGreen'} "
                     f"({build.language.capitalize()})") for code, build in builds.BUILDS.items()}
KINDS = (("card", "Wonder Card", "gift"), ("news", "Wonder News", "book-open"), ("code", "Console code", "cpu"))
# (key, who, where, map group, map number, object id); a bound script replaces that person's own.
GIVERS = (
    ("deliveryman", "The delivery man", "any Pokemon Center, after the card is saved", None, None, None),
    ("mom", "Mom", "the player's house", events.MAP_GROUP_PLAYERS_HOUSE, events.MAP_NUM_PLAYERS_HOUSE,
     events.PLAYERS_HOUSE_OBJECT_MOM),
    ("pallet-man", "The man in Pallet Town", "south of Pallet Town", events.MAP_GROUP_PALLET_TOWN,
     events.MAP_NUM_PALLET_TOWN, events.PALLET_TOWN_OBJECT_FAT_MAN),
)
STEPS = (("pokemon", "Pokemon"), ("item", "Item"), ("egg", "Egg"), ("battle", "Wild battle"),
         ("message", "Message"))
FULL = "Oh, there is no room!\nPlease make room and come back."

# Internal ids 277..411, matched by species name to pret/pokefirered's
# include/constants/pokedex.h. Ids 252..276 are the old Unown slots, not Hoenn Pokemon.
NATIONAL_SPECIES = (
    252, 253, 254, 255, 256, 257, 258, 259, 260, 261, 262, 263, 264, 265, 266,
    267, 268, 269, 270, 271, 272, 273, 274, 275, 290, 291, 292, 276, 277, 285,
    286, 327, 278, 279, 283, 284, 320, 321, 300, 301, 352, 343, 344, 299, 324,
    302, 339, 340, 370, 341, 342, 349, 350, 318, 319, 328, 329, 330, 296, 297,
    309, 310, 322, 323, 363, 364, 365, 331, 332, 361, 362, 337, 338, 298, 325,
    326, 311, 312, 303, 307, 308, 333, 334, 360, 355, 356, 315, 287, 288, 289,
    316, 317, 357, 293, 294, 295, 366, 367, 368, 359, 353, 354, 336, 335, 369,
    304, 305, 306, 351, 313, 314, 345, 346, 347, 348, 280, 281, 282, 371, 372,
    373, 374, 375, 376, 377, 378, 379, 382, 383, 384, 380, 381, 385, 386, 358,
)


def national_species(species):
    """A builder's GBA species id -> National Dex number for its app preview."""
    if 0 <= species <= 251:
        return species
    return NATIONAL_SPECIES[species - 277] if 277 <= species <= 411 else 0


def species_names():
    """[(internal id, name)] the GBA cartridge knows, by name."""
    return sorted(((n, name.replace("_", " ").title()) for n, name in SPECIES.items()
                   if 0 < n <= gc.MAX_POKEMON_SPECIES and not name.startswith("OLD_UNOWN")),
                  key=lambda pair: pair[1])


def species_name(n):
    return SPECIES.get(int(n or 0), f"#{n}").replace("_", " ").title()


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    group: str
    summary: str
    args: tuple
    when: str = ""                  # where the player uses it, shown before sending
    species_id: int = 0             # National Pokedex number for the app sprite, not a GBA internal id
    shiny: bool = False

    @property
    def state(self):
        """The preset as an editable form, or None when the form cannot express it."""
        if self.args[0] != "--gift" or "--event-pokemon" in self.args:
            return None
        return state_of(GIFT_REGISTRY.entry(self.args[1]).definition)


WONDER_CARDS = "Wonder Cards"
EVENTS = "Event Pokemon"
GAMECUBE = "GameCube & Bonus Disc"
ANNIVERSARY = "10th Anniversary Pokemon"
EVENT_WHEN = "Delivered straight to your party when the card is saved. Make sure you have a free slot."


def _card(slug, label, summary, species_id=0, group=WONDER_CARDS):
    return Preset(slug, label, group, summary, ("--gift", slug), species_id=species_id)


def _event(name, species_id, summary, group=EVENTS, shiny=False):
    """A fresh copy PKHeX makes at launch [docs/frlg_gift.md, Event Pokemon]."""
    key = "event-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return Preset(key, name, group, summary, ("--gift", events.GIFT_EVENT_POKEMON, "--event-pokemon", name),
                  when=EVENT_WHEN, species_id=species_id, shiny=shiny)


# The presets every GBA title offers, in its own numbers (wonder_card_events.gba_cards); the Emerald
# builder lists these same entries.
GBA_CARDS = (
    _card("master-ball", "Master Ball", "One Master Ball."),
    _card("rare-candy", "Rare Candy x5", "Five Rare Candies."),
    _card("wish-egg", "Wish Egg", "One of six eggs that knows Wish, picked by the console."),
    _card("pokepark-egg", "PokePark egg", "One of fifteen eggs with special moves, picked by the console."),
    _card("pc-japan-egg", "Pokemon Center Japan egg", "One of four eggs with special moves."),
    _card("starter-egg", "Starter egg", "An egg of one of the nine first partners."),
    _card("rare-berries", "Rare berries", "An Enigma, a Lansat and a Starf Berry."),
    _card("national-dex", "National Pokedex", "Upgrades the Pokedex to the National Pokedex."),
    _card("battle-count-card", "Battle count card", "A card that counts link battles."),
    _card("box-swablu", "Pokemon Box Swablu egg", "A Swablu egg that hatches knowing False Swipe.", 333, GAMECUBE),
    _card("box-zigzagoon", "Pokemon Box Zigzagoon egg", "A Zigzagoon egg that hatches knowing ExtremeSpeed.",
          263, GAMECUBE),
    _card("box-skitty", "Pokemon Box Skitty egg", "A Skitty egg that hatches knowing Pay Day.", 300, GAMECUBE),
    _card("surf-pichu", "Surfing Pichu egg", "A Pichu egg from Pokemon Box that hatches knowing Surf.", 172,
          GAMECUBE),
)
EVENT_PRESETS = (
    _event("WISHMKR Jirachi", 385, "The Colosseum Bonus Disc Jirachi, level 5.", GAMECUBE),
    _event("CHANNEL Jirachi", 385, "The Pokemon Channel Jirachi, level 5.", GAMECUBE),
    _event("Colosseum Pikachu", 25,
           "The Japanese Colosseum bonus disc Pikachu, level 10. Its Japanese trainer name shows as dots.",
           GAMECUBE),
    _event("AGETO Celebi", 251,
           "The Japanese Colosseum bonus disc Celebi, level 10. Its Japanese trainer name shows as dots.",
           GAMECUBE),
    _event("MATTLE Ho-Oh", 250, "The Ho-Oh Colosseum gave for 100 Mt. Battle wins, level 70.", GAMECUBE),
    _event("DUKING Plusle", 311, "Duking's Plusle from Pokemon Colosseum, level 13.", GAMECUBE),
    _event("XD Eevee", 133, "The starter Eevee from Pokemon XD: Gale of Darkness, level 10.", GAMECUBE),
    _event("XD Chikorita", 152, "Mt. Battle prize from Pokemon XD, level 5, knowing Frenzy Plant.", GAMECUBE),
    _event("XD Cyndaquil", 155, "Mt. Battle prize from Pokemon XD, level 5, knowing Blast Burn.", GAMECUBE),
    _event("XD Totodile", 158, "Mt. Battle prize from Pokemon XD, level 5, knowing Hydro Cannon.", GAMECUBE),
    _event("XD Lugia", 249, "The purified Shadow Lugia from Pokemon XD, level 50.", GAMECUBE),
    _event("RUBY Zigzagoon", 263, "The Berry Glitch Fix shiny Zigzagoon (Ruby), level 5.", shiny=True),
    _event("SAPHIRE Zigzagoon", 263, "The Berry Glitch Fix shiny Zigzagoon (Sapphire), level 5.", shiny=True),
    _event("Aura Mew", 151, "The Aura Mew, level 10."),
    _event("MYSTRY Mew", 151, "The MYSTRY Mew, level 10."),
    _event("DOEL Deoxys", 386, "The DOEL Deoxys, level 70."),
    _event("SPACE C Deoxys", 386, "The SPACE C Deoxys, level 70."),
    _event("ROCKS Metang", 375, "The ROCKS Metang, level 30, with the National Ribbon."),
    *(_event(f"10 ANIV {name}", species, "Level 70, from the 10th anniversary.", ANNIVERSARY)
      for species, name in ((1, "Bulbasaur"), (6, "Charizard"), (9, "Blastoise"), (25, "Pikachu"),
                            (65, "Alakazam"), (144, "Articuno"), (145, "Zapdos"), (146, "Moltres"),
                            (149, "Dragonite"), (157, "Typhlosion"), (196, "Espeon"), (197, "Umbreon"),
                            (243, "Raikou"), (244, "Entei"), (245, "Suicune"), (248, "Tyranitar"),
                            (251, "Celebi"), (257, "Blaziken"), (359, "Absol"), (380, "Latias"), (381, "Latios"))),
)


POKEMON_TOOLS = "Change a Pokemon"
GAME_CHANGES = "Game changes"
MORE_GIFTS = "More gifts"
# A card the delivery man turns into a per-frame hook; it stops any game boost [docs/frlg_gift.md].
STOPS_BOOSTS = " Turns off any game boost that is on."
DELIVERY_MAN = "After the card is saved, talk to the delivery man on 2F of any Pokemon Center."


def _team(slug, label, group, summary, species_id=0):
    """A GB-Link Team card [team_cards.py]: the player talks to the delivery man to use it."""
    return Preset(slug, label, group, summary, ("--gift", slug), when=DELIVERY_MAN, species_id=species_id)


def _code(key, label, summary, *args):
    return Preset(key, label, "Read the save", summary, args,
                  when="Receive it through Mystery Gift, then read the results in the Session log. "
                       "Your save and Wonder Card are kept.")


@dataclass(frozen=True)
class Option:
    """One setting: a switch when `choices` is empty, else (value, label) pairs."""
    key: str
    label: str
    default: object
    choices: tuple = ()
    help: str = ""


def _settings(options, chosen):
    """`chosen` with every unknown or missing setting at its default."""
    chosen = chosen if isinstance(chosen, dict) else {}
    out = {}
    for option in options:
        value = chosen.get(option.key, option.default)
        valid = isinstance(value, bool) if not option.choices else value in {k for k, _ in option.choices}
        out[option.key] = value if valid else option.default
    return out


@dataclass(frozen=True)
class Boost:
    """One resident hook [docs/frlg_rom.md, install-resident] and the settings the app shows for it."""
    key: str
    label: str
    summary: str
    hook: str
    compose: Callable = field(compare=False)    # settings -> (hook parameters, [what the console gets])
    options: tuple = ()


# Several hooks run at once as a chain [buffer_script.CHAIN]; the save keeps one set.
BOOSTS = "Game boosts"
BOOSTS_INTRO = ("A game boost is a change to how your game plays, such as walking through walls or a faster "
                "game. Select the boosts and send them through Mystery Gift. They start immediately and "
                "stop when you restart the game or turn off the console. To restore them later, save them "
                "in the game and send Mom's gift below.")
GROUP_INTROS = {
    BOOSTS: BOOSTS_INTRO,
    "Read the save": "Read your Trainer ID (TID), Secret ID (SID), or your party's stats in the Session log. "
                     "The TID appears on your Trainer Card; the SID is normally hidden. IVs are a Pokemon's "
                     "six individual stat values, from 0 to 31. EVs are stat points gained through training. "
                     "These tools keep your save and Wonder Card unchanged.",
}
MOM = "Mom restores your boosts"
R, B, SELECT = "0x100", "0x2", "0x4"
# L opens the Help System; only R's toggle has a flag the hooks hold off [docs/frlg_rom.md, turbo].
BUTTONS = ((R, "Hold R"), (B, "Hold B (also runs)"), (SELECT, "Hold Select (also uses the registered item)"))
BUTTON_NAME = {R: "R", B: "B", SELECT: "Select"}
MOM_STEPS = (f'After sending the saved boosts, send "{MOM}" once. After each restart, talk to Mom at home '
             "in Pallet Town to turn them back on. Send Mom's gift again if you receive another Wonder Card.")
KEEP = Option("keep", "Save boosts for later", False,
              help="Keep a copy of these boosts in your save. " + MOM_STEPS)
SPEEDS = (("1", "x1"), ("2", "x2"), ("3", "x3"), ("4", "x4"))
WHERE = (("both", "Overworld and battles"), ("field", "Overworld only"), ("battle", "Battles only"))
SLOWER = (("1", "x2 slower"), ("3", "x4 slower"), ("7", "x8 slower"))
LEGENDARIES = (("mewtwo", "Mewtwo"), ("birds", "Articuno, Zapdos or Moltres"))
# A pass budget in scanlines: measured smooth at field=3 battle=3, stuttering without it [frlg_rom.md].
BUDGET = 228
RESIDENT_AREA = 0x400                       # native_script.RESIDENT_BASE..RESIDENT_END


def _turbo(o):
    speed, text = int(o["speed"]), o["text"]
    if speed == 1 and not text:
        raise ValueError("Speed up the game: pick a speed above x1 or faster text.")
    params = {"extra": 4 if text else 0,
              "field": speed - 1 if o["where"] in ("both", "field") else 0,
              "battle": speed - 1 if o["where"] in ("both", "battle") else 0,
              "hold": 0 if o["button"] == "always" else int(o["button"], 0)}
    if speed >= 3:
        params["budget"] = BUDGET
    lines = []
    if speed > 1:
        how = "all the time" if o["button"] == "always" else f"while {BUTTON_NAME[o['button']]} is held"
        lines.append(f"{dict(WHERE)[o['where']]} run up to x{speed} {how}")
    if text:
        lines.append("Text prints faster")
    return params, lines


def _shiny(o):
    return {"slow": int(o["button"], 0), "slow_frames": int(o["slower"])}, [
        "Counts down to the next shiny wild Pokemon in the grass, top right of the screen",
        f"The game runs {dict(SLOWER)[o['slower']]} while {BUTTON_NAME[o['button']]} is held, to hit the frame"]


def _legendary(o):
    if o["legendary"] == "mewtwo":
        how = ("Stand facing it and press A yourself. At its cry, touch no button: the game presses A by "
               "itself on a shiny frame and the battle starts. If the countdown passes 0, wait for the next "
               "one. Do not walk or battle first: a wild battle stops the presses until you send it again")
    else:
        how = ("Stand in front of it. Once the map shows after the recap, tap Up once to face it, then "
               "hold B. The game presses A by itself on a shiny frame; if the countdown passes 0 with "
               "nothing, keep holding B for the next one")
    return {"offset": buffer_script.SHINY_PRESS_OFFSETS[o["legendary"]]}, [
        f"Counts down to the next shiny {dict(LEGENDARIES)[o['legendary']]}, top right of the screen",
        how + ". This can take a few minutes"]


def _noclip(o):
    return {"hold": int(o["button"], 0)}, [
        f"Walk through walls, trees and water while {BUTTON_NAME[o['button']]} is held; people still block the way"]


def _plain(*lines):
    return lambda o: ({}, list(lines))


BOOST_LIST = (
    Boost("hook-turbo", "Speed up the game", "x2, x3 or x4 in the overworld and in battle, and faster text.",
          "turbo-lite", _turbo, (Option("speed", "Game speed", "2", SPEEDS), Option("where", "Where", "both", WHERE),
                            Option("button", "When", R, (("always", "Always on"),) + BUTTONS),
                            Option("text", "Faster text", True, help="Dialogue prints several letters a frame."))),
    Boost("hook-noclip", "Walk through walls", "Hold a button to walk through walls, trees and water.",
          "noclip", _noclip, (Option("button", "When", R, BUTTONS),)),
    Boost("hook-noencounter", "No wild encounters", "No grass, water or roaming encounters.", "noencounter",
          _plain("No grass, water or roaming encounters; fishing and Sweet Scent still work")),
    Boost("hook-shiny", "Shiny countdown", "Counts down to the next shiny in the grass.", "shiny", _shiny,
          (Option("button", "Slow the game down", R, BUTTONS), Option("slower", "By", "3", SLOWER))),
    Boost("hook-shiny-press", "Shiny legendary", "Presses A for you on a shiny frame in front of a legendary.",
          "shiny-press", _legendary, (Option("legendary", "Pokemon", "mewtwo", LEGENDARIES),)),
    Boost("hook-ivs", "Lead's IVs on screen", "The lead Pokemon's IVs and nature, top right.", "ivs",
          _plain("The lead Pokemon's six IVs and its nature, top right of the overworld")),
    Boost("hook-follower", "Pokemon follower", "Your lead Pokemon walks behind you.", "follower",
          _plain("The lead Pokemon walks behind you, hops ledges with you, and smiles and cries when you face "
                 "it and press A")),
)
BOOST = {b.key: b for b in BOOST_LIST}
# Each draws in the top-right corner [docs/frlg_rom.md, turbo overlay]; one at a time.
DRAWING = ("hook-shiny", "hook-shiny-press", "hook-ivs")


def _hook_args(name, params, keep):
    script = (("--buffer-script", "save-write") if keep
              else ("--buffer-script", "install-resident", "--write-unsafe"))
    out = [*script, "--resident", name]
    for key, value in params.items():
        out += ["--resident-param", f"{key}={value}"]
    return tuple(out)


@dataclass(frozen=True)
class Boosts:
    """The Game boosts preset: the ticked boosts, each with its settings, sent as one chain. Settings:
    {"on": [boost keys], "keep": bool, boost key: {its settings}}."""
    key: str = "boosts"
    label: str = "Game boosts"
    group: str = BOOSTS
    summary: str = "Select boosts to run together. Save them for Mom to restore after a restart."
    members: tuple = BOOST_LIST
    state = None

    @property
    def args(self):
        return self.arguments()

    def settings(self, chosen=None) -> dict:
        chosen = chosen if isinstance(chosen, dict) else {}
        on = chosen.get("on", ["hook-turbo"])
        out = {"on": [b.key for b in self.members if isinstance(on, list) and b.key in on],
               **_settings((KEEP,), chosen)}
        for boost in self.members:
            out[boost.key] = _settings(boost.options, chosen.get(boost.key))
        return out

    def size(self, chosen=None) -> int:
        """Bytes of the resident area the ticked boosts take."""
        from pokeldn.frlg.rom.resident_stubs import STUBS
        return sum(len(STUBS[BOOST[key].hook][0]) for key in self.settings(chosen)["on"])

    def built(self, chosen=None):
        """-> (launcher args, [what the console gets], kept because too large); raises ValueError."""
        s = self.settings(chosen)
        on = [BOOST[key] for key in s["on"]]
        if not on:
            raise ValueError("Tick at least one boost.")
        if len(on) > 1 and BOOST["hook-follower"] in on:
            raise ValueError("The Pokemon follower runs alone: untick the other boosts.")
        drawing = [b.label for b in on if b.key in DRAWING]
        if len(drawing) > 1:
            raise ValueError(f"{' and '.join(drawing)} both draw in the top-right corner: untick one.")
        if self.size(s) > RESIDENT_AREA:
            raise ValueError(f"These boosts take {self.size(s)} bytes together; the console has room for "
                             f"{RESIDENT_AREA}. Untick one.")
        name = buffer_script.CHAIN.join(b.hook for b in on)
        params, lines = {}, []
        for boost in on:
            own, said = boost.compose(s[boost.key])
            params.update({(f"{boost.hook}.{k}" if len(on) > 1 else k): v for k, v in own.items()})
            lines += said
        too_large = False
        try:
            for code in CARTRIDGES:
                buffer_script.build_resident_save_blob(name, build=code, **params)
            buffer_script.build_install_resident(name, build="BPRF", **params)
        except buffer_script.BufferScriptError as exc:
            if "receive buffer" not in str(exc):
                raise ValueError(str(exc)) from None
            too_large = True
        keep = s["keep"] or too_large
        lines.append(("These boosts are saved in your game. " + MOM_STEPS) if keep else
                     "These boosts stop when you restart the game or turn off the console.")
        return _hook_args(name, params, keep), lines, too_large

    def arguments(self, chosen=None) -> tuple:
        """The launcher's flags; settings problem() refuses fall back to the defaults'."""
        try:
            return self.built(chosen)[0]
        except ValueError:
            return self.built()[0]

    def effects(self, chosen=None) -> list:
        try:
            return self.built(chosen)[1]
        except ValueError:
            return []

    def problem(self, chosen=None) -> str:
        try:
            self.built(chosen)
        except ValueError as exc:
            return str(exc)
        return ""


PRESETS = (
    _card("beast-cutscene", "Legendary beast", "Two berries, a Master Ball and a battle with the beast "
          "that follows the starter."),
    _card("celebi", "Celebi", "A level 50 Celebi from the delivery man.", 251),
    _card("altering-cave", "Altering Cave", "Changes which Pokemon live in Altering Cave."),
    *(p for p in GBA_CARDS if p.group == WONDER_CARDS),
    _card("porygon-tm-gift", "Porygon TM gift", "A Porygon and a TM.", 137),
    _card("solrock-stamp", "Sun and Moon Rally: Solrock", "A rally stamp."),
    _card("lunatone-stamp", "Sun and Moon Rally: Lunatone", "A rally stamp."),
    _card("visiting-trainer", "Visiting trainer", "A trainer who waits in the Pokemon Center."),
    _card("worlds-xp", "Worlds XP", "The Worlds card."),
    _team("nature-mint", "Nature mint", POKEMON_TOOLS, "Pick which stat a Pokemon's nature raises and lowers."),
    _team("ability-capsule", "Ability capsule", POKEMON_TOOLS, "Switches a Pokemon to its other ability."),
    _team("poke-ball-changer", "Poke Ball changer", POKEMON_TOOLS, "Moves a Pokemon into the ball you choose."),
    _team("pokemon-gender", "Gender change", POKEMON_TOOLS, "Switches a Pokemon between male and female."),
    _team("nickname", "Nickname change", POKEMON_TOOLS, "A new nickname, or the species name back."),
    _team("stat-judge", "IV and EV judge", POKEMON_TOOLS, "Shows a Pokemon's nature, six IVs and EVs on screen."),
    _team("hidden-power", "Hidden Power and max IVs", POKEMON_TOOLS,
          "Shows its Hidden Power, then can set every IV to 31."),
    _team("hidden-power-type", "Hidden Power type", POKEMON_TOOLS, "Gives Hidden Power the type you pick."),
    _team("ev-training", "EV training", POKEMON_TOOLS, "Resets EVs or maxes the stats you pick, no battles."),
    _team("friendship", "Friendship checker", POKEMON_TOOLS, "Shows friendship and can max it."),
    _team("pp-max", "PP Max", POKEMON_TOOLS, "Every move in the party gets its most PP."),
    _team("max-conditions", "Max conditions", POKEMON_TOOLS, "Contest stats to the max; Feebas then evolves."),
    _team("pokerus", "Pokerus", POKEMON_TOOLS, "The party catches Pokerus, which doubles EVs earned."),
    _team("unown-letters", "Unown letter", POKEMON_TOOLS, "Gives an Unown any letter."),
    _team("trade-evolution", "Trade evolution", POKEMON_TOOLS, "Evolves a trade-evolution Pokemon, no trade."),
    _team("espeon-umbreon", "Espeon or Umbreon", POKEMON_TOOLS, "A friendly Eevee evolves into the one you pick."),
    _team("move-tutor", "Move relearner and deleter", POKEMON_TOOLS,
          "Relearn or forget a move; the move tutors teach again."),
    _team("speed-2", "Double speed", GAME_CHANGES, "R turns double speed on and off." + STOPS_BOOSTS),
    _team("speed-3", "Triple speed", GAME_CHANGES, "R turns triple speed on and off." + STOPS_BOOSTS),
    _team("speed-4", "Quadruple speed", GAME_CHANGES, "R turns x4 speed on and off." + STOPS_BOOSTS),
    _team("speed-0-75", "Slower game", GAME_CHANGES, "R plays a little slower." + STOPS_BOOSTS),
    _team("speed-0-5", "Half speed", GAME_CHANGES, "R plays at half speed." + STOPS_BOOSTS),
    _team("fast-text", "Fast text", GAME_CHANGES, "All text prints at once until the game is reset."
          + STOPS_BOOSTS),
    _team("travel-anywhere", "Fly with R", GAME_CHANGES, "R flies from outdoors, no HM; run and bike anywhere."
          + STOPS_BOOSTS),
    _team("pc-anywhere", "PC anywhere", GAME_CHANGES, "R opens the Pokemon boxes from anywhere." + STOPS_BOOSTS),
    _team("hm-moves", "HM moves without HMs", GAME_CHANGES, "Cut, Surf, Strength and more with only the badge."
          + STOPS_BOOSTS),
    _team("reusable-tms", "Reusable TMs", GAME_CHANGES, "Teaching a TM no longer uses it up." + STOPS_BOOSTS),
    _team("physical-special-split", "Physical/special split", GAME_CHANGES,
          "Each move is physical or special as in later games." + STOPS_BOOSTS),
    _team("exp-share", "Exp. Share for all", GAME_CHANGES, "The whole party gets Exp. from every battle."
          + STOPS_BOOSTS),
    _team("shiny-hunting", "Shiny chain", GAME_CHANGES, "Meeting one species again and again makes it shiny "
          "more often; R shows the chain." + STOPS_BOOSTS),
    _team("roamer", "Roaming Pokemon finder", GAME_CHANGES, "Says where the roaming Pokemon is and can lure it."
          + STOPS_BOOSTS),
    _team("no-encounters", "No encounters or repel", GAME_CHANGES, "No wild Pokemon, or only stronger ones, "
          "until the game is reset."),
    _team("legendary-respawn", "Legendary respawn", GAME_CHANGES, "Legendaries you beat without catching come back."),
    _team("instant-eggs", "Instant eggs", GAME_CHANGES, "Hatches the eggs you carry, or readies the Day Care egg."),
    _team("gift-box", "Gift box", MORE_GIFTS, "100,000 money, 99 Rare Candies and 1,000 coins."),
    _team("pocket-casino", "Pocket casino", MORE_GIFTS, "Play the slot machines from the delivery man."),
    _team("gift-ribbons", "Gift ribbons", MORE_GIFTS, "The party gets the seven event ribbons."),
    _team("trainer-ids", "Trainer ID and Secret ID on screen", MORE_GIFTS,
          "The delivery man tells your Trainer ID and Secret ID."),
    _team("gender-swap", "New trainer name or look", MORE_GIFTS, "Rename yourself, or switch between boy and girl."),
    _team("rival-name", "Rename your rival", MORE_GIFTS, "Gives your rival a new name."),
    *(p for p in GBA_CARDS if p.group == GAMECUBE),
    *EVENT_PRESETS,
    Preset("news-pokeldn", "One berry in Cerulean City", "Wonder News",
           "A short news; the man in Cerulean City hands over a berry.", ("--news", "pokeldn")),
    Preset("news-berry", "Ten-line news", "Wonder News", "A long news that scrolls, with a berry.",
           ("--news", "berry")),
    Boosts(),
    Preset("mom-resident", MOM, BOOSTS, "Send after saving your boosts. Talk to Mom in Pallet Town to restore "
           "them after each restart. Another Wonder Card replaces this gift.",
           ("--gift", "resident-save"),
           when="First send boosts saved in your game, using Save boosts for later when available. "
                "Then send this gift. After each restart, talk to Mom at home in Pallet Town to turn the "
                "boosts back on. Send this gift again if you receive another Wonder Card."),
    Preset("bad-apple", "Bad Apple!! (video + 4-ch audio)", BOOSTS,
           "Plays the full 3m39s Bad Apple!! video with 4-channel GBA chiptune audio as a Pallet Town "
           "cutout portal when you talk to Mom (SELECT cycles styles; ~8 min transfer, resumable).",
           ("--bad-apple", "compact"),
           when="Keep your console on Mystery Gift -> Wonder Cards -> Friend while the 56 KiB payload "
                "transfers (~8 min). Once it saves, talk to Mom in Pallet Town to play Bad Apple!! "
                "Press SELECT to cycle styles, or B / START to return. Stays loaded until you close the game."),
    Preset("doom-e1m1", "DOOM (GBADoom E1M1)", BOOSTS,
           "Real playable DOOM (GBADoom v3.1 + Squashware E1M1, ~676 KiB LZMA) when you use the game console "
           "in your room in Pallet Town. DOOM never touches your Pokemon save; closing the game brings FireRed/LeafGreen back.",
           ("--doom",),
           when="Keep your console on Mystery Gift -> Wonder Cards -> Friend while DOOM streams (about 40 minutes; "
                "starting again resumes an interrupted transfer). Then keep playing: save, use the game console in your room in "
                "Pallet Town and answer YES to restart into DOOM. It stays loaded until you close the game or start DOOM; "
                "to return to Pokemon, close the game and open it again. DOOM cannot keep its own saves. "
                "Controls: D-Pad move, B fire, A use/sprint, L/R strafe, A+L/R weapon, SELECT map, START menu."),
    _code("trainer-id", "Trainer ID (TID) and Secret ID (SID)",
          "Shows both IDs in the Session log: your Trainer Card's ID and the normally hidden Secret ID.",
          "--buffer-script", "trainer-id-probe"),
    _code("dump-sav2", "Trainer name, IDs and play time", "Shows your name, Trainer ID (TID), Secret ID (SID) "
          "and play time in the Session log. Saves a copy of the read data in Received.",
          "--buffer-script", "save-dump", "--dump-block", "sav2"),
    _code("dump-sav1", "Your party's IVs and natures", "Shows each Pokemon in your last saved party: nature, "
          "six IVs (0-31) and EVs in the Session log. Saves a copy of the read data in Received.",
          "--buffer-script", "save-dump", "--dump-block", "sav1", "--dump-offset", "0x34", "--dump-size", "608"),
)
# On the command line but not in the app yet: move an entry into PRESETS, and its flags out, to ship it.
UNRELEASED = (
    Preset("kanto3d", "Kanto 3D (tilt, first person, flyover)", BOOSTS,
           "Three 3D views of any live FireRed/LeafGreen map, from the game's own tiles, palettes and NPCs: "
           "R+B leans the camera back while you keep playing, R+SELECT swoops into first person, "
           "R+START flies a drone over the map.",
           ("--kanto3d", "default"),
           when="Connect via Mystery Gift -> Wonder Cards -> Friend (~9 min transfer, 58 KiB). Once it "
                "saves: R+B leans the camera (again: steeper, then flat). R+SELECT or a talk with Mom goes "
                "first person: D-Pad moves/turns, L/R strafes, B runs, A talks and reads. R+START flies: "
                "D-Pad moves/turns, L/R sideways, A up, B down. In both SELECT hides the map and START "
                "returns to 2D. Wild Pokemon and trainers battle in first person, not in flight."),
    Preset("roamers", "Roaming Pokemon", BOOSTS,
           "The wild Pokemon of FireRed/LeafGreen walk about in the grass, caves and water where you can see them, "
           "each with the species, level and nature you will battle. Random encounters stop.",
           ("--roamers",),
           when="Connect via Mystery Gift -> Wonder Cards -> Friend. Once it saves, go where wild Pokemon live: walk into "
                "one, or press A in front of it, to battle it. Some chase you, some run away, and a shiny one "
                "sparkles. A talk with Mom calls them back or lets them out again. They are gone when the game is "
                "closed; send them again to have them back."),
    Preset("minecraft", "Minecraft", BOOSTS,
           "Mine and build on the map of FireRed/LeafGreen: trees, cliffs, fences and the ground come apart in blocks, "
           "and blocks go anywhere, bridges over water too. Crafting, TNT, and it all stays from map to map.",
           ("--minecraft",),
           when="Connect via Mystery Gift -> Wonder Cards -> Friend. Once it saves, press R on the map: L/R choose a "
                "block, hold A to mine, B places it or lights TNT, START crafts it, SELECT puts the hotbar away. A talk "
                "with Mom puts everything back or brings it out again. Your save never holds a block, and they are "
                "gone when the game is closed."),
    Preset("linux", "Linux", BOOSTS,
           "Linux 7.4 with a BusyBox shell on the Game Boy Advance inside FireRed/LeafGreen, with an on-screen "
           "keyboard: ls, vi, ps, dmesg and more. It never touches your Pokemon save.",
           ("--linux",),
           when="Keep your console on Mystery Gift -> Wonder Cards -> Friend while Linux streams (about 45 minutes; "
                "starting again resumes an interrupted transfer). Then save, use the PC in your room in Pallet Town and answer "
                "YES; the shell is there after about 20 seconds. D-Pad and A type, B erases, START is Enter, SELECT hides "
                "the keyboard, L is shift, R a space. Close the game to return to Pokemon; Linux and its files are "
                "then gone."),
)
UNRELEASED_FLAGS = frozenset({"--kanto3d", "--roamers", "--minecraft", "--linux", "--rom-homebrew", "--trigger"})  # not in the app's All options
PRESET = {p.key: p for p in PRESETS}
# Presets an older settings file may name -> (preset, settings).
ALIASES = {**{b.key: ("boosts", {"on": [b.key]}) for b in BOOST_LIST},
           "save-shiny": ("boosts", {"on": ["hook-shiny"], "keep": True}),
           "save-noclip": ("boosts", {"on": ["hook-noclip"], "keep": True}),
           # GB-Link Team cards the shared event and Pokemon Box presets replace
           "colosseum-pikachu": ("event-colosseum-pikachu", {}), "ageto-celebi": ("event-ageto-celebi", {}),
           "mattle-ho-oh": ("event-mattle-ho-oh", {}), "box-eggs": ("box-swablu", {})}


def blank():
    return {"kind": "card", "giver": "deliveryman",
            "card": {"title": "MYSTERY GIFT", "subtitle": "A gift from pokeldn", "body": ["", "", "", ""],
                     "icon": 25, "flag_id": 1003, "repeatable": False, "shareable": False},
            "steps": [{"type": "pokemon", "species": 25, "level": 5, "item": 0, "moves": [0, 0, 0, 0]},
                      {"type": "message", "text": "{PLAYER} received a gift!"}],
            "news": {"title": "POKELDN NEWS", "lines": ["Hello from pokeldn!"], "id": 1},
            "code": {"source": custom_code.TEMPLATE, "binary": "", "expect": "", "dump_size": "", "build": ""}}


# Form state <-> composer actions

def _action(step):
    kind = step.get("type")
    number = lambda key, default=0: int(step.get(key) or default)
    moves = tuple(int(m) for m in step.get("moves", ()) if int(m or 0))
    if kind == "pokemon":
        return gc.GivePokemon(number("species"), number("level", 5), held_item=number("item"),
                              moves=moves, fateful_encounter=True, failure_message=FULL)
    if kind == "egg":
        return gc.GiveEgg(number("species"), moves=moves, failure_message=FULL)
    if kind == "item":
        return gc.GiveItem(number("item"), number("quantity", 1), failure_message=FULL)
    if kind == "battle":
        return gc.BattlePokemon(number("species"), number("level", 5), held_item=number("item"))
    if kind == "message":
        return gc.Message(str(step.get("text") or "").replace("\r", ""))
    raise ValueError(f"Unknown step {kind!r}.")


def _step(action):
    if isinstance(action, gc.GivePokemon):
        return {"type": "pokemon", "species": action.species, "level": action.level,
                "item": action.held_item, "moves": list(action.moves) + [0] * (4 - len(action.moves))}
    if isinstance(action, gc.GiveEgg):
        return {"type": "egg", "species": action.species}
    if isinstance(action, gc.GiveItem):
        return {"type": "item", "item": action.item, "quantity": action.quantity}
    if isinstance(action, gc.BattlePokemon):
        return {"type": "battle", "species": action.species, "level": action.level, "item": action.held_item}
    if isinstance(action, gc.Message):
        return {"type": "message", "text": action.text}
    return None


def state_of(definition):
    """A registered card as a form state, or None when it uses more than the form offers."""
    if (definition is None or not isinstance(definition.event, gc.GiftSpec) or definition.mevent
            or definition.trainer or definition.for_build is not None):
        return None
    plan = definition.delivery
    if plan.pre_stages or plan.post_stages:
        return None
    steps = []
    for stage in plan.delivery:
        if stage.condition is not None:
            return None
        for action in stage.actions:
            if (step := _step(action)) is None:
                return None
            steps.append(step)
    card = definition.card
    state = blank()
    state["card"] = {"title": card.title, "subtitle": card.subtitle,
                     "body": list(card.body) + [""] * (4 - len(card.body)), "icon": card.icon_species,
                     "flag_id": card.default_flag_id,
                     "repeatable": definition.event.repeatable,
                     "shareable": definition.event.shareable != gc.SHARE_NEVER}
    state["steps"] = steps
    return state


def definition(state):
    card, steps = state.get("card", {}), state.get("steps", [])
    actions = tuple(_action(step) for step in steps)
    if not actions:
        raise ValueError("Add at least one step to the gift.")
    giver = next((g for g in GIVERS if g[0] == state.get("giver")), GIVERS[0])
    mevent = None
    if giver[3] is not None:
        mevent = events.build_mevent_npc_script(map_group=giver[3], map_num=giver[4], object_id=giver[5],
                                                actions=actions)
        actions = (gc.Message(f"{giver[1]} has your gift."),)
    return gc.WonderGift(
        slug="built", intro_message="A MYSTERY GIFT arrived!",
        card=gc.WonderCardSpec(icon_species=int(card.get("icon") or 25), title=card.get("title", ""),
                               subtitle=card.get("subtitle", ""),
                               body=tuple(line for line in card.get("body", ()) if line),
                               footer1="pokeldn",
                               default_flag_id=int(card.get("flag_id") or 1003)),
        event=gc.GiftSpec(repeatable=bool(card.get("repeatable")),
                          shareable=gc.SHARE_ALWAYS if card.get("shareable") else gc.SHARE_NEVER),
        delivery=gc.DeliveryPlan(delivery=tuple(gc.DeliveryStage(action) for action in actions)),
        mevent=mevent)


def code_bytes(code_state):
    """The machine code a code state names: the opened .bin, else the assembled source."""
    if path := code_state.get("binary"):
        with open(path, "rb") as stream:
            return stream.read(0x401)
    return _assembled(code_state.get("source", ""))


_ASSEMBLED, _CHECKED = {}, {}


def _assembled(source):
    key = hashlib.sha256(source.encode()).hexdigest()
    if key not in _ASSEMBLED:
        _ASSEMBLED[key] = custom_code.assemble(source)
    return _ASSEMBLED[key]


def checked(code):
    """custom_code.check, once per distinct payload."""
    if code not in _CHECKED:
        _CHECKED[code] = custom_code.check(code)
    return _CHECKED[code]


def compile(state):
    """Form state -> gifts.Gift with a variant for every cartridge. Raises ValueError with what to fix."""
    kind = state.get("kind", "card")
    if kind == "news":
        news = state.get("news", {})
        lines = [line for line in news.get("lines", ()) if line]
        raw = wonder_news.build_wonder_news(news_id=int(news.get("id") or 1), title=news.get("title", ""),
                                            body=lines)
        per_build = {code: MysteryGiftDistribution(card=None, ram_script=None, news=wonder_news.for_build(raw, code)) for code in CARTRIDGES}
        return gift_file.from_distributions(news.get("title") or "Wonder News", per_build)
    if kind == "code":
        code_state = state.get("code", {})
        expect, size = code_state.get("expect", ""), code_state.get("dump_size", "")
        code = code_bytes(code_state)
        checked(code)
        gift = gift_file.from_code(code, build="BPRF", name="Console code",
                                   expect=int(expect, 0) if str(expect).strip() else None,
                                   dump_size=int(size, 0) if str(size).strip() else None)
        targets = [code_state["build"]] if code_state.get("build") in CARTRIDGES else CARTRIDGES
        return gifts.Gift("frlg", gift.name, {target: gift.variants["BPRF"] for target in targets})
    try:
        built = definition(state)
        per_build = {code: gc.compile_definition(built, build=builds.BUILDS[code]) for code in CARTRIDGES}
    except gc.GiftValidationError as exc:
        raise ValueError(f"{_where(exc.path)}: {exc.message}") from None
    return gift_file.from_distributions(built.card.title or "Mystery Gift", per_build)


def _where(path):
    """A composer path as the form names it: "Step 2", "Card title"."""
    if match := re.search(r"actions\[(\d+)\]", path):
        return f"Step {int(match[1]) + 1}"
    if match := re.search(r"card\.(\w+)(?:\[(\d+)\])?", path):
        return f"Card {match[1]}" + (f" line {int(match[2]) + 1}" if match[2] else "")
    return "The gift"


def _step_line(step, name):
    kind = step.get("type")
    if kind == "pokemon":
        return f"Gives {name('species', step.get('species'))}, level {step.get('level') or 5}"
    if kind == "egg":
        return f"Gives a {name('species', step.get('species'))} egg"
    if kind == "item":
        quantity = int(step.get("quantity") or 1)
        return f"Gives {name('item', step.get('item'))}" + (f" x{quantity}" if quantity > 1 else "")
    if kind == "battle":
        return f"Starts a battle with a wild {name('species', step.get('species'))}, level {step.get('level') or 5}"
    return f"Says “{str(step.get('text', '')).splitlines()[0] if step.get('text') else ''}”"


def _name(kind, n):
    return species_name(n) if kind == "species" else f"{kind} #{n}"


def describe(state, name=_name):
    """(when it runs, [what happens]) for the summary before sending; `name(kind, id)` names an item, or a
    species by its cartridge id."""
    kind = state.get("kind", "card")
    if kind == "news":
        return "Shown on the Wonder News screen as soon as it is received.", [
            f"News “{state.get('news', {}).get('title', '')}”"]
    if kind == "code":
        code = state.get("code", {})
        target = CARTRIDGES.get(code.get("build"), "any cartridge; call no ROM address")
        return "Runs on the console while it receives, inside the Mystery Gift menu.", [
            "Your ARM code, checked offline before it is sent", f"Built for {target}"]
    giver = next((g for g in GIVERS if g[0] == state.get("giver")), GIVERS[0])
    when = (f"Runs when the player talks to {giver[1].lower()}, {giver[2]}." if giver[0] == "deliveryman"
            else f"Runs when the player talks to {giver[1].lower()} in {giver[2]}. "
                 "The card is not shown while that person holds the gift.")
    lines = [_step_line(step, name) for step in state.get("steps", [])]
    card = state.get("card", {})
    if giver[0] != "deliveryman":
        # build_bound_script ends in `end` with no receipt flag [gift_composer.py].
        lines.append(f"Every time the player talks to {giver[1].lower()}, until another gift is received")
    else:
        lines.append("Can be received again" if card.get("repeatable") else "Received once per save")
    if card.get("shareable"):
        lines.append("The player can pass the card on")
    return when, lines
