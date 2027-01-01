"""The shared service validates the bytes every game adapter actually sends."""
import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pokeldn import gen8, gen9, pokemon
from pokeldn.app import command
from pokeldn.app.catalog import GAMES
from pokeldn.app.settings import Settings
from pokeldn.lgpe import pb7
from pokeldn.pla import pokemon as pa8
from pokeldn.swsh import wc8

TRAINER = {"ot": "POKELDN", "tid": 12345, "sid": 54321, "language": 2, "gender": 0}
FORMATS = {"frlg": "PK3", "lgpe": "PB7", "swsh": "PK8", "bdsp": "PB8", "pla": "PA8", "sv": "PK9", "za": "PA9"}


@pytest.fixture
def display(service, monkeypatch):
    """gui.localization's display service in a chosen pack locale, over the shared PKHeX process."""
    from gui.localization import DisplayService
    from pokeldn.app import i18n

    def make(language):
        monkeypatch.setattr(i18n, "locale", lambda: language)
        return DisplayService()
    return make


@pytest.mark.parametrize("language,game,kind,names", [
    ("zh-Hans", "frlg", "species", {25: "皮卡丘", 252: "木守宫"}),
    ("zh-Hans", "frlg", "species3", {25: "皮卡丘", 277: "木守宫"}),          # Treecko: national 252, cartridge 277
    ("zh-Hans", "frlg", "items", {42: "黑色玻璃哨", 68: "神奇糖果", 374: "蓝宝石"}),   # Gen 3 item ids
    ("fr-FR", "sv", "species", {7: "Carapuce"}),
    ("de", "sv", "species", {4: "Glumanda"}),
    ("unknown-XX", "sv", "species", {4: "Charmander"}),
])
def test_a_display_language_names_the_same_ids(service, display, language, game, kind, names):
    shown = {n["id"]: n["name"] for n in display(language).names(game, kind)}
    english = service.names(game, kind)
    assert {n: shown[n] for n in names} == names
    assert set(shown) == {n["id"] for n in english}


def test_encounter_places_follow_the_display_language(service, display):
    english = service.encounters("sv", 25, TRAINER)
    chinese = display("zh-Hans").encounters("sv", 25, TRAINER)
    assert [n["key"] for n in chinese] == [n["key"] for n in english]
    assert [{k: v for k, v in n.items() if k not in ("species", "place", "kind")} for n in chinese] == [
        {k: v for k, v in n.items() if k not in ("species", "place", "kind")} for n in english]
    wild = [(a, b) for a, b in zip(english, chinese) if not a["gift"] and a["place"]]
    assert any(a["place"] != b["place"] and any('\u3400' <= c <= '\u9fff' for c in b["place"]) for a, b in wild)
    service.species_cache.clear()
    assert service.encounters("sv", 25, TRAINER) == english


@pytest.mark.parametrize("mode", ["empty", "made"])
def test_a_display_language_builds_the_same_record_with_english_names_kept(service, display, mode):
    service.home_tracker = mode
    try:
        shown = display("zh-Hans")
        found = shown.paste("sv", "Pikachu @ Light Ball\nAbility: Static\nTimid Nature\n- Thunderbolt", TRAINER)[0]
        assert not found["errors"] and found["species"] == "皮卡丘" and found["moves"] == ["十万伏特"]
        assert (found["options"]["held_item"], found["options"]["ability"]) == (236, 9)
        built = shown.make("swsh", 809, TRAINER)
        assert built["species"] == "美录梅塔" and built["legal"] and built["home_tracker"] == mode
        assert (built["tracker"] != "0") == (mode == "made")
        info = shown.make("sv", 25, TRAINER)
        assert info["canonical"]["species"] == "Pikachu" and info["is_nicknamed"] is False
        assert pokemon.summary(info).startswith("Pikachu · level ") and "'" not in pokemon.summary(info)
        assert Path(info["file"]).name.startswith("Pikachu-")
        assert service.check_bytes("sv", base64.b64decode(info["data"]))["legal"]
    finally:
        service.home_tracker = "empty"


@pytest.mark.parametrize("failure, error, requests", [
    ("interrupted", None, 2),
    ("persistent", "could not complete its legality analysis after restarting", 2),
    ("illegal", "Invalid: encounter mismatch", 1),
    ("interrupted-then-illegal", "Invalid: encounter mismatch", 2),
])
def test_an_interrupted_analysis_is_retried_in_a_fresh_process(tmp_path, monkeypatch,
                                                             failure, error, requests):
    """A JSON-line validator whose analysis fails until restart; completed illegal checks stay refused."""
    helper = tmp_path / "validator.py"
    trace = tmp_path / "requests.jsonl"
    helper.write_text('''import json, sys
from pathlib import Path
from uuid import uuid4

trace, failure = Path(sys.argv[1]), sys.argv[2]
first_process = not trace.exists()
process = uuid4().hex
for line in sys.stdin:
    request = json.loads(line)
    with trace.open("a") as out:
        out.write(json.dumps({"process": process, "request": request}) + "\\n")
    parsed = not (failure == "persistent" or (first_process and failure.startswith("interrupted")))
    legal = parsed and "illegal" not in failure
    print(json.dumps({"ok": True, "parsed": parsed, "legal": legal, "data": request["data"],
                      "report": "Legal!" if legal else "Invalid: encounter mismatch" if parsed else
                                "Analysis not available for this Pokémon."}), flush=True)
''', encoding="utf-8")
    monkeypatch.setattr(pokemon, "_command", lambda: [sys.executable, str(helper), str(trace), failure])
    from pokeldn.pla.trade_box import REFERENCE_RECORD
    instance = pokemon.Service()
    try:
        if error:
            with pytest.raises(pokemon.BuilderError, match=error):
                instance.prepare("pla", REFERENCE_RECORD, fresh=True, fields={"ot_name": "HOST"})
        else:
            assert instance.prepare("pla", REFERENCE_RECORD, fresh=True,
                                    fields={"ot_name": "HOST"}) == REFERENCE_RECORD
    finally:
        instance.close()
    recorded = [json.loads(line) for line in trace.read_text().splitlines()]
    assert len(recorded) == requests
    assert len({row["process"] for row in recorded}) == requests
    assert all(row["request"] == {"cmd": "check", "game": "pla", "fresh": True,
                                  "data": base64.b64encode(REFERENCE_RECORD).decode(),
                                  "fields": {"ot_name": "HOST"}, "repair": True, "home_tracker": "empty",
                                  "allow_illegal": False} for row in recorded)


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    try:
        pokemon._command()
    except pokemon.BuilderError:
        if not shutil.which("dotnet"):
            pytest.skip("PKHeX integration needs the .NET 10 SDK or a published service")
        subprocess.run(["dotnet", "build", "-c", "Release", pokemon.HERE, "-warnaserror"], check=True)
    patch = pytest.MonkeyPatch()
    patch.setattr(pokemon, "POKEMON", tmp_path_factory.mktemp("pokemon"))
    patch.setattr(pokemon, "SESSION", tmp_path_factory.mktemp("session"))
    instance = pokemon.Service()
    patch.setattr(pokemon, "SERVICE", instance)
    yield instance
    instance.close()
    patch.undo()


@pytest.mark.parametrize("game", FORMATS)
def test_creation_import_and_launcher_preparation_remain_legal(service, game):
    built = service.make(game, 25, TRAINER)
    imported = service.import_file(game, built["file"])
    assert imported["legal"] and imported["format"] == FORMATS[game]
    assert imported["file"] != built["file"]
    offer = pokemon.prepare_file(game, imported["file"], fresh=True)   # the launchers' --fresh-pid
    final = service.check_bytes(game, Path(offer).read_bytes())
    assert final["legal"] and final["ot"] == imported["ot"]
    assert "Event" not in built["encounter"]   # Pikachu has wild and egg encounters in every game


JAPANESE = dict(TRAINER, ot="GIAN", language=1)


def _renamed(service, game, tmp_path, trainer=JAPANESE, options=None, **fields) -> Path:
    """A legal record given a name its game refuses, as a file the player drops."""
    built = service.make(game, 133, trainer, options=options)
    named = service.check_bytes(game, base64.b64decode(built["data"]), fields=fields)
    assert built["legal"] and not named["legal"]
    path = tmp_path / f"renamed.{FORMATS[game].lower()}"
    path.write_bytes(base64.b64decode(named["data"]))
    return path


@pytest.mark.parametrize("game,trainer,options,fields,expect", [
    # A Japanese-language Pokemon GO record keeps a Latin username of up to 12 characters; the game takes 6.
    ("lgpe", JAPANESE, {"encounter": "go|GO|133|0|Wild"}, {"ot_name": "xGianPOGO18"}, {"ot": "xGianP"}),
    *[(game, JAPANESE, None, {"ot_name": "xGianPOGO18"}, {"ot": "xGianP"}) for game in ("sv", "swsh", "bdsp", "pla", "za")],
    ("sv", dict(TRAINER, ot="GIAN"), None, {"ot_name": "Ash12345678"}, {"ot": "Ash12345"}),   # at most 5 digits
    ("sv", JAPANESE, None, {"nickname": "Evoliiiiiii"}, {"is_nicknamed": False}),
])
def test_a_name_the_game_refuses_is_cut_until_pkhex_accepts_it(service, tmp_path, game, trainer, options, fields, expect):
    path = _renamed(service, game, tmp_path, trainer, options, **fields)
    imported = service.import_file(game, str(path))
    assert imported["legal"] and {k: imported[k] for k in expect} == expect
    assert len(imported["repaired"]) == 1
    offer = service.prepare(game, path.read_bytes())    # a launcher's offer is cut the same way
    assert service.check_bytes(game, offer)["legal"]
    assert not service.check_bytes(game, path.read_bytes())["legal"]    # nothing is cut unasked


def test_a_refused_name_is_cut_on_the_way_through_home(service, tmp_path):
    path = _renamed(service, "lgpe", tmp_path, options={"encounter": "go|GO|133|0|Wild"}, ot_name="xGianPOGO18")
    moved = service.import_file("sv", str(path), receiver=dict(TRAINER, language=2))
    assert moved["legal"] and moved["ot"] == "xGianP" and moved["converted_from"] == "PB7"
    banked = service.import_records(path.read_bytes(), path.name, {g: TRAINER for g in FORMATS})["pokemon"]
    assert [(b["ot"], len(b["notes"])) for b in banked] == [("xGianP", 1)]


@pytest.mark.parametrize("game", FORMATS)
def test_a_non_legal_pokemon_is_refused_until_the_setting_allows_it(service, game, monkeypatch):
    asked = dict(options={"nature": 3, "gender": 1, "moves": [147], "ivs": dict.fromkeys(("hp", "atk", "def", "spa", "spd", "spe"), 7)},
                 level=7, shiny=True, nickname="HAX")
    with pytest.raises(pokemon.BuilderError):
        service.make(game, 25, TRAINER, **asked)
    monkeypatch.setattr(service, "allow_illegal", True)
    built = service.make(game, 25, TRAINER, **asked)
    assert not built["legal"] and built["report"]
    data = Path(built["file"]).read_bytes()
    read = service.check_bytes(game, data)
    assert (read["species_id"], read["level"], read["shiny"], read["nickname"]) == (25, 7, True, "HAX")
    assert "Spore" in read["moves"] and read["battle"]["ivs"] == [7] * 6
    assert read["nature"] == "Adamant"
    assert service.prepare(game, data)
    listed = service.options(game, 25, TRAINER)
    assert len(listed["balls"]) > 4 and (game in ("frlg", "za") or len(listed["abilities"]) > 100)
    monkeypatch.setattr(service, "allow_illegal", False)
    with pytest.raises(pokemon.BuilderError):
        service.prepare(game, data)


@pytest.mark.parametrize("game", FORMATS)
def test_a_built_pokemon_shows_the_trainer_typed_in_settings(service, game):
    """FireRed shows the 16-bit TID; a Switch title shows the 32-bit id as six digits and a secret ID,
    here the largest pair 32 bits hold. PKHeX's DisplayTID reads them back. Z-A matches the gender too."""
    settings = Settings(tid=12345, sid=54321, switch_tid=967295, switch_sid=4294, gender=1)
    built = service.make(game, 25, settings.trainer(game))
    shown = (12345, 54321) if game == "frlg" else (967295, 4294)
    assert (built["trainer_id"], built["secret_id"], built["ot_gender"]) == (*shown, 1) and built["legal"]


@pytest.mark.parametrize("game", FORMATS)
def test_a_file_imported_with_the_players_trainer_keeps_its_shine(service, game):
    """A file someone else made, offered as the player's own (the offer card's original trainer switch):
    their name, IDs and gender replace the file's and a shiny stays shiny: from Gen 7 the PID's high half moves;
    an encounter tying the PID to its IVs (Gen 3, a Sword overworld seed) is rolled again for the new IDs."""
    settings = Settings(tid=4321, sid=8765, switch_tid=123456, switch_sid=789, gender=1, ot="PKLDN")
    built = service.make(game, 25, TRAINER, shiny=True)
    assert built["shiny"]
    retrained = service.import_file(game, built["file"], settings.trainer(game))
    shown = (4321, 8765) if game == "frlg" else (123456, 789)
    assert (retrained["ot"], retrained["trainer_id"], retrained["secret_id"], retrained["ot_gender"]) == \
        ("PKLDN", *shown, 1) and retrained["legal"]
    assert retrained["shiny"] and ("note" not in retrained or game in ("frlg", "swsh"))


@pytest.mark.parametrize("game, species, place", [("frlg", 3, "Pallet"), ("frlg", 144, "Seafoam"),
                                                  ("swsh", 143, "Max Lair")])
def test_an_encounter_bound_to_its_trainer_is_rolled_again_for_the_receiver(service, game, species, place):
    """Gen 3 starters and statics tie the PID to the IVs and an evolved one's nickname bytes to the OT's length; a
    Max Lair catch carries OT bytes of its trainer. Each was refused or lost its shine under a short new OT name."""
    keys = [e["key"] for e in service.encounters(game, species, TRAINER) if place in e["place"] or place in e["kind"]]
    for shiny in (True, False):
        built = service.make(game, species, TRAINER, shiny=shiny, options={"encounter": keys[0]})
        assert built["legal"] and built["shiny"] == shiny
        retrained = service.check_bytes(game, base64.b64decode(built["data"]),
                                        fields={"trainer": {"ot": "Ash", "tid": 777, "sid": 4242, "gender": 0}})
        assert retrained["legal"] and retrained["shiny"] == shiny, retrained["report"]


def test_a_seeded_static_encounter_stays_shiny_for_a_new_trainer(service):
    """A shiny Virizion (Giant's Bed static, its EC, PID and IVs from one seed) made the receiver's own traded
    as a plain one before: the old PID failed the seed check and was restored, shiny only for its first trainer."""
    built = service.make("swsh", 640, TRAINER, shiny=True)
    assert built["shiny"] and "Giant" in built["encounter_place"]
    for tid in (1000, 8777, 16554):
        retrained = service.check_bytes("swsh", base64.b64decode(built["data"]),
                                        fields={"trainer": {"ot": "Ash", "tid": tid, "sid": 4242, "gender": 0}})
        assert retrained["legal"] and retrained["shiny"] and retrained["trainer_id"] != built["trainer_id"]


@pytest.mark.parametrize("game", FORMATS)
def test_an_offer_is_made_the_receivers_own_in_each_wire_form(service, game):
    """--receiver-owns (pokeldn.for_receiver.remake): each launcher's send form goes through PKHeX's Retrain and
    back, legal, under the session's trainer; the gender a session lacks comes from the record."""
    from pokeldn import for_receiver
    from pokeldn.bdsp import pokemon as bdsp
    from pokeldn.frlg.save.mon import Mon
    from pokeldn.lgpe import pb7
    from pokeldn.pla import pokemon as pla
    from pokeldn.sv import trade as sv
    from pokeldn.swsh import pokemon as swsh

    loaders = {"frlg": lambda raw: Mon.from_pk3(raw).party_bytes(),
               "lgpe": lambda raw: raw if pb7.valid(raw) else pb7.encrypt(raw),
               "swsh": lambda raw: swsh.build_from(raw), "bdsp": bdsp.build_from,
               "pla": lambda raw: pla.encrypt(pla.load(raw)), "sv": sv.load_offer, "za": bytes}
    data = loaders[game](pokemon.offer_bytes(game, Path(service.make(game, 25, TRAINER)["file"]).read_bytes()))
    heard = {"ot": "Link", "tid": 53699, "sid": 611, "gender": 1, "language": 2}
    said, popups = [], []
    kept, made = for_receiver.remake(game, [data, data], {2}, heard, loaders[game], log=said.append,
                                 notify=lambda *a: popups.append(a))
    assert kept == data and popups == []
    owner = service.owner(game, pokemon.entity_bytes(game, made))
    assert service.check_bytes(game, pokemon.entity_bytes(game, made))["legal"]
    assert {key: owner[key] for key in ("ot", "tid", "sid", "gender", "species")} == {
        "ot": "Link", "tid": 53699, "sid": 611, "gender": 1, "species": 25}
    assert said[-1].startswith("[receiver] offer 2 made Link's own")


def test_a_fixed_trainer_event_marked_as_the_receivers_goes_as_given(service):
    """Melmetal reaches Sword only as an event with its own trainer: PKHeX refuses another, and the offer goes
    as it is, with the app's pop-up (pokeldn.for_receiver.remake)."""
    from pokeldn import for_receiver
    from pokeldn.swsh import pokemon as swsh

    event = swsh.build_from(Path(service.make("swsh", 809, TRAINER)["file"]).read_bytes())
    popups = []
    heard = {"ot": "SwordSave", "tid": 65000, "sid": 54321, "gender": 1, "language": 2}
    assert for_receiver.remake("swsh", [event], {1}, heard, swsh.build_from, log=lambda line: None,
                           notify=lambda *a: popups.append(a)) == [event]
    assert popups and popups[0][0] == for_receiver.OWN_TITLE and popups[0][1].startswith(
        "Offer 1 could not be made the receiving player's own")


@pytest.mark.parametrize("version", ["FR", "LG", "R", "S", "E"])
def test_the_gba_link_player_makes_the_party_its_own_in_both_roles(service, version):
    """Leader and Follower remake the marked entry when the console's LinkPlayer arrives, before their party
    goes out (pokeldn.frlg.link.trade_runtime.console_party); the unmarked entry keeps its trainer."""
    from pokeldn.frlg.link import host_trade, linkplayer, trade
    from pokeldn.frlg.save import mon

    versions = {"FR": linkplayer.VERSION_FIRE_RED, "LG": linkplayer.VERSION_LEAF_GREEN,
                "R": linkplayer.VERSION_RUBY, "S": linkplayer.VERSION_SAPPHIRE,
                "E": linkplayer.VERSION_EMERALD}
    built = service.make("frlg", 25, TRAINER, version=version)
    party = [mon.Mon.from_file(built["file"]), mon.Mon.from_file(built["file"])]
    lp = linkplayer.LinkPlayer(name="Link", trainer_id=0xBEEF1234, gender=1, version=versions[version])
    packet = linkplayer.build_block(lp).ljust(200, b"\0")

    follower = trade.TradeEngine(party, trade_slot=0, owned=(2,))
    follower._on_host_block(trade.COUNT_PARTY, packet)
    assert follower._party_blocks == mon.party_blocks(mon.build_player_party(follower.party))

    leader = host_trade.HostTradeEngine(party, owned=(2,))
    leader._expected = "link_player"
    leader._after_child_block(trade.COUNT_PARTY, packet)

    for engine in (follower, leader):
        owners = [service.owner("frlg", m.party_bytes()) for m in engine.party]
        assert [(o["ot"], o["tid"], o["sid"], o["gender"]) for o in owners] == [
            (TRAINER["ot"], TRAINER["tid"], TRAINER["sid"], TRAINER["gender"]), ("Link", 0x1234, 0xBEEF, 1)]
        assert not engine.owned


def test_sword_offer_preserves_identity_by_default_and_protects_tracked_records(service, capsys):
    egg = next(entry for entry in service.encounters("swsh", 706, TRAINER) if entry["egg"])
    built = service.make("swsh", 706, TRAINER, options={"encounter": egg["key"]})
    data = base64.b64decode(built["data"])
    fields = ("pid", "encryption_constant", "tracker")

    def identity(info):
        return tuple(info[field] for field in fields)

    def offer(record, fresh=False):
        return service.check_bytes("swsh", pokemon.prepare_offer("swsh", record, fresh=fresh))

    assert identity(offer(data)) == identity(built)
    assert identity(offer(data, fresh=True)) != identity(built)

    tracked = bytearray(gen8.load(data))
    tracked[0x135:0x13D] = (123456789).to_bytes(8, "little")  # PKHeX PK8.Tracker
    tracked = gen8.encrypt(tracked)
    original = service.check_bytes("swsh", tracked)
    assert original["tracker"] == "123456789"
    assert identity(offer(tracked, fresh=True)) == identity(original)
    assert "because it has a HOME tracker" in capsys.readouterr().out


def test_an_event_pokemon_offered_under_a_new_pid_keeps_its_own(service, capsys):
    """Melmetal reaches Sword only as an event; its PID is part of the event."""
    built = service.make("swsh", 809, TRAINER)
    assert "Event" in built["encounter"] or "Gift" in built["encounter"]
    offer = Path(pokemon.prepare_file("swsh", built["file"], fresh=True)).read_bytes()
    assert service.check_bytes("swsh", offer)["legal"]
    assert offer[:4] == base64.b64decode(built["data"])[:4]   # the encryption constant
    assert "to preserve encounter legality" in capsys.readouterr().out


@pytest.mark.parametrize("mode", ["empty", "made"])
def test_an_event_that_reached_the_game_through_home_gets_the_tracker_the_setting_asks_for(service, monkeypatch,
                                                                                         mode):
    """Melmetal reached Sword only through HOME, so PKHeX wants a HOME tracker on it [HomeTrackerUtil]. "made"
    fills one; "empty" leaves it unset, and that one problem is accepted there and by the launcher's check."""
    monkeypatch.setattr(service, "home_tracker", mode)
    built = service.make("swsh", 809, TRAINER)
    assert built["legal"] and built["home_tracker"] == mode and (built["tracker"] != "0") == (mode == "made")
    offer = Path(pokemon.prepare_file("swsh", built["file"])).read_bytes()
    assert service.check_bytes("swsh", offer)["legal"]
    monkeypatch.setattr(service, "home_tracker", "made")
    refused = service.check_bytes("swsh", base64.b64decode(built["data"]))
    assert refused["legal"] == (mode == "made") and refused["home_tracker"] == ("empty" if mode == "empty" else "")


@pytest.mark.parametrize("game, species, edit, encounter", [
    ("swsh", 823, {}, "Wild"),          # Corviknight: PKHeX lists an egg and dozens of raid dens before Route 10
    ("frlg", 16, {}, "Wild"),
    ("sv", 963, {"level": 1}, "Egg"),   # Finizen: only an egg is level 1, and PKHeX lists it after 300 others
])
def test_a_species_is_built_as_a_catch_and_hatched_only_when_nothing_else_carries_the_request(service, game, species,
                                                                                               edit, encounter):
    built = service.make(game, species, TRAINER, **edit)
    assert built["legal"] and built["encounter"].startswith(encounter)


@pytest.mark.parametrize("game, species, edit", [
    ("frlg", 132, {"shiny": True}),                      # a Gen 3 PID is chosen with the encounter, not patched in
    ("frlg", 132, {"shiny": True, "version": "LG"}),
    ("frlg", 6, {"shiny": True}),                        # an evolved starter must be raised to its evolution level
    ("frlg", 2, {}),
    ("pla", 36, {"level": 50}),                          # height and weight follow the evolved species
    ("za", 16, {"level": 50}),                           # plus-move flags follow the level
    ("bdsp", 12, {}),                                    # the ability names the species the encounter was
    ("bdsp", 186, {}),                                   # a trade evolution needs a second handler
    ("lgpe", 65, {}),
    ("za", 1000, {}),                                    # a repair that fixes one species must not be applied first to another
    ("bdsp", 416, {}),                                   # a female-only species comes only from a female encounter
    ("bdsp", 292, {}),                                   # Shedinja is genderless though Nincada is not
    ("za", 865, {}),                                     # Galarian Farfetch'd evolves into a species with one form
    ("bdsp", 350, {}),                                   # Milotic evolves at Beauty 170, which needs Sheen
    ("za", 801, {}),                                     # a gift that arrives already handled
])
def test_a_shiny_level_or_evolved_request_is_built_legal(service, game, species, edit):
    built = service.make(game, species, TRAINER, **edit)
    assert built["legal"]
    assert built["shiny"] == edit.get("shiny", False)
    if "level" in edit:
        assert built["level"] == edit["level"]


@pytest.mark.parametrize("game, species, moves", [
    # Venusaur's last four in the game's learnset; a Bulbasaur caught at level 1 and raised is legal with Tackle and Growl.
    ("lgpe", 3, {"Razor Leaf", "Growth", "Double-Edge", "Solar Beam"}),
    ("sv", 3, {"Synthesis", "Worry Seed", "Power Whip", "Solar Beam"}),
    ("swsh", 25, {"Discharge", "Thunderbolt", "Light Screen", "Thunder"}),
])
def test_a_raised_pokemon_knows_the_moves_of_its_level(service, game, species, moves):
    for _ in range(3):   # the encounter's level is rolled, and it decided the moves
        built = service.make(game, species, TRAINER, level=100)
        assert built["legal"] and set(built["moves"]) == moves


def test_a_named_move_stays_on_a_raised_pokemon(service):
    assert service.make("lgpe", 3, TRAINER, level=100, options={"moves": [22]})["moves"] == ["Vine Whip"]


# Growlithe, Arcanine, Voltorb, Electrode, Typhlosion, Qwilfish, Samurott, Lilligant, Basculin, Zorua, Zoroark,
# Braviary, Sliggoo, Goodra, Avalugg, Decidueye: Legends Arceus has them only in a Hisuian form.
HISUIAN_ONLY = [58, 59, 100, 101, 157, 211, 503, 549, 550, 570, 571, 628, 705, 706, 713, 724]


def test_the_legends_arceus_list_is_the_hisui_dex_and_a_hisuian_only_species_builds(service):
    listed = {s["id"] for s in service.species("pla")}
    assert len(listed) == 242 and set(HISUIAN_ONLY) <= listed
    for species in HISUIAN_ONLY:
        built = service.make("pla", species, TRAINER)
        assert built["legal"] and pa8.read(pa8.load(base64.b64decode(built["data"])))["form"] != 0, species
    zorua, = service.paste("pla", "Zorua\n", TRAINER)
    assert not zorua["errors"] and zorua["form"]


def test_a_wild_slot_level_range_does_not_make_a_request_fail_at_random(service):
    # Chingling's slots straddle level 50; one roll in ten landed above it and the build was refused.
    for _ in range(40):
        assert service.make("pla", 433, TRAINER, level=50)["level"] == 50


def test_a_tr_move_in_the_suggested_moveset_does_not_make_a_request_fail_at_random(service):
    # An egg Porygon2's suggested moves include TR moves; without their record flags half the builds failed.
    for _ in range(10):
        assert service.make("swsh", 233, TRAINER, shiny=True, level=50)["legal"]


@pytest.mark.parametrize("game, species, edit, message", [
    ("sv", 150, {"level": 50}, "cannot be lower than level"),  # a fixed-level encounter names its level
    ("sv", 377, {}, "no legal"),                               # an encounter PKHeX does not have
    ("swsh", 802, {"shiny": True}, "cannot be shiny"),         # every encounter is shiny-locked
    ("pla", 483, {"options": {"alpha": True}}, "cannot be an Alpha"),   # Dialga's encounters are not Alphas
    ("za", 150, {"options": {"alpha": True}}, "cannot be an Alpha"),
    ("swsh", 25, {"options": {"alpha": True}}, "Only Legends Arceus and Legends Z-A"),
])
def test_an_impossible_request_is_refused_with_its_reason(service, game, species, edit, message):
    with pytest.raises(pokemon.BuilderError, match=message):
        service.make(game, species, TRAINER, **edit)


@pytest.mark.parametrize("game, species, alpha", [
    ("pla", 399, True), ("pla", 25, True), ("pla", 215, False),
    ("za", 4, True), ("za", 6, True), ("za", 4, False),     # the shiny Alpha Charmander a player made in PKHeX
])
def test_an_alpha_request_is_built_legal_and_shiny_with_its_alpha_move(service, game, species, alpha):
    assert service.options(game, species, TRAINER)["alpha"]
    built = service.make(game, species, TRAINER, shiny=True, options={"alpha": alpha})
    assert built["legal"] and built["shiny"] and built["alpha"] == alpha
    if game == "pla":
        f = pa8.read(pa8.load(base64.b64decode(built["data"])))
        assert f["is_alpha"] == alpha and (f["alpha_move"] != 0) == alpha


def test_only_a_species_with_an_alpha_encounter_offers_the_choice(service):
    assert service.options("pla", 483, TRAINER)["alpha"] is False
    assert service.options("swsh", 25, TRAINER)["alpha"] is None


def named(names, name):
    return next(n["id"] for n in names if n["name"] == name)


@pytest.mark.parametrize("game", ["swsh", "bdsp", "sv"])
def test_offer_options_land_in_the_record_the_launcher_sends(service, game):
    listed = service.options(game, 25, TRAINER)
    options = {"nature": 3, "ability": named(listed["abilities"], "Lightning Rod"), "gender": 1,
               "held_item": named(listed["held"], "Light Ball"), "ball": named(listed["balls"], "Ultra Ball"),
               "ivs": {"hp": 31, "atk": 0, "spe": 31}, "effort": {"hp": 252, "spe": 4}}
    built = service.make(game, 25, TRAINER, level=30, options=options)
    offer = Path(pokemon.prepare_file(game, built["file"])).read_bytes()
    if game == "sv":
        f = gen9.read(gen9.load(offer))
        nature, ball = f["stat_nature"], f["ball"]
    else:
        plain = gen8.load(offer)
        f = gen8.read(plain)
        nature, ball = plain[0x21], plain[gen8.OFF_BALL]    # G8PKM StatAlignment, the nature stats are read from
    # Record order is HP, Atk, Def, Spe, SpA, SpD.
    assert (nature, f["ability"], f["gender"], f["held_item"], ball) == (
        3, options["ability"], 1, options["held_item"], options["ball"])
    assert (f["ivs"][0], f["ivs"][1], f["ivs"][3]) == (31, 0, 31)
    assert f["evs"] == (252, 0, 0, 4, 0, 0)


def test_a_chosen_encounter_is_the_one_the_record_was_met_at(service):
    """Settings' builder lists encounter groups (services/pkhex EncounterList); one chosen is where the build comes
    from, not the first legal one."""
    listed = service.encounters("sv", 25, TRAINER)
    first = service.make("sv", 25, TRAINER)
    chosen = [n for n in listed if not (n["species"] or n["egg"] or n["gift"])][-1]
    location = int(chosen["key"].split("|")[4])
    built = service.make("sv", 25, TRAINER, options={"encounter": chosen["key"]})
    f = gen9.read(gen9.load(Path(pokemon.prepare_file("sv", built["file"])).read_bytes()))
    assert built["legal"] and f["met_location"] == location != gen9.read(gen9.load(
        Path(pokemon.prepare_file("sv", first["file"])).read_bytes()))["met_location"]
    assert chosen["level_min"] <= f["met_level"] <= chosen["level_max"] and built["encounter_place"] == chosen["place"]
    with pytest.raises(pokemon.BuilderError, match="lower than level"):
        service.make("sv", 25, TRAINER, level=chosen["level_min"] - 1, options={"encounter": chosen["key"]})


def test_lets_go_builds_from_the_go_park(service):
    """Alolan Rattata reaches Let's Go only through the GO Park complex, from Pokemon GO; one choice covers each kind
    of GO encounter over every dated window."""
    listed = service.encounters("lgpe", 19, TRAINER, form=1)
    go = [n for n in listed if n["version"] == "GO"]
    assert go and len({n["kind"] for n in go}) == len(go)
    built = service.make("lgpe", 19, TRAINER, options={"form": 1, "encounter": go[0]["key"]})
    assert built["legal"] and built["encounter_place"] == go[0]["place"] and "GO" in built["encounter"]


def test_a_gift_legal_only_with_a_handler_is_not_given_the_players_trainer(service):
    """A save clears the handler of a Pokemon whose original trainer is its own (docs/za.md, What the trade writes
    into a received record); HOME's Magearna is then refused by PKHeX ("Current handler cannot be the OT")."""
    built = service.make("swsh", 801, TRAINER)
    assert built["legal"]
    with pytest.raises(pokemon.BuilderError, match="handler"):
        service.import_file("swsh", built["file"], Settings(ot="PKLDN", switch_tid=123456, switch_sid=789).trainer("swsh"))


def test_variants_and_the_sv_tera_type_land_in_the_record(service):
    """Alcremie's sweet is its form argument; a Tera Shard's type is the override byte, Stellar 99 [TeraTypeUtil]."""
    listed = service.options("sv", 869, TRAINER, form=7)
    assert listed["sweets"] == 7 and listed["tera"][-1] == {"id": 99, "name": "Stellar"} and not listed["gigantamax"]
    built = service.make("sv", 869, TRAINER, options={"form": 7, "sweet": 4, "tera": 99})
    f = gen9.read(gen9.load(Path(pokemon.prepare_file("sv", built["file"])).read_bytes()))
    assert built["legal"] and (f["form"], f["form_argument"], f["tera_type_override"]) == (7, 4, 99)
    with pytest.raises(pokemon.BuilderError, match="sweet"):
        service.make("sv", 869, TRAINER, options={"sweet": 7})


@pytest.mark.parametrize("game, species, form, item", [
    ("za", 676, 1, 0),          # a Furfrou trim lasts five days, its form argument
    ("za", 647, 1, 0),          # Resolute Keldeo knows Secret Sword
    ("bdsp", 493, 1, 303),      # Arceus holds the Fist Plate
    ("bdsp", 201, 3, 0),        # Unown D lives in one room
    ("swsh", 487, 1, 112),      # Origin Giratina: the Griseous Orb and Levitate
    ("swsh", 773, 9, 912),      # Silvally, evolved from Type: Null, holds the Fire Memory
    ("swsh", 642, 1, 0),        # Therian Thundurus has one ability
    ("sv", 1017, 1, 2407),      # Ogerpon: the mask, its ability and its Tera Type
    ("pla", 487, 0, 0),
])
def test_a_chosen_form_brings_what_it_needs(service, game, species, form, item):
    built = service.make(game, species, TRAINER, options={"form": form})
    assert built["legal"] and (built["form_id"], built["held_item_id"]) == (form, item)


def test_a_form_that_exists_only_in_battle_is_not_offered(service):
    assert [f["id"] for f in service.options("za", 658, TRAINER)["forms"]] == [0, 1]
    assert [f["id"] for f in service.options("sv", 774, TRAINER)["forms"]] == list(range(7, 14))


@pytest.mark.parametrize("game, species", [("lgpe", 19), ("frlg", 19), ("swsh", 819), ("bdsp", 399), ("sv", 921), ("za", 25)])
def test_effort_left_unchosen_is_zero_and_legal(service, game, species):
    """A player who never touched AVs or EVs gets none, past Let's Go's floor for levels gained, never 200 AVs."""
    built = service.make(game, species, TRAINER, level=10)
    assert built["legal"] and max(service.import_file(game, built["file"])["battle"]["effort"]) < 10
    typed = service.make(game, species, TRAINER, level=10, options={"effort": {"hp": 7}})
    assert typed["legal"] and service.import_file(game, typed["file"])["battle"]["effort"][0] == 7


@pytest.mark.parametrize("game, species, evs", [
    ("swsh", 869, (0, 0, 6, 0, 252, 252)),     # Alcremie: SpD 121, SpA 110, Def 75; record order HP Atk Def Spe SpA SpD
    ("swsh", 448, (0, 252, 0, 6, 252, 0)),     # Lucario: SpA 115, Atk 110, Spe 90
])
def test_the_max_buttons_build_a_legal_record_with_their_values(service, monkeypatch, game, species, evs):
    """More options' Max IVs, Max EVs and Max friendship (gui/views/pokemon.py), as the record carries them."""
    ft = pytest.importorskip("flet")
    from types import SimpleNamespace
    from gui.views.pokemon import OfferOptions
    monkeypatch.setattr(ft.BaseControl, "update", lambda self: None)
    picker = SimpleNamespace(value={"species": species}, game=game, version="", show_sprite=lambda: None,
                             load_variants=lambda: None)
    options = OfferOptions(picker)
    options.found = {**service.options(game, species, TRAINER), "encounters": [], "move_names": []}
    for group in ("ivs", "effort", "friendship"):
        options._max(group)
    built = service.make(game, species, TRAINER, options=options.chosen)
    f = gen8.read(gen8.load(Path(pokemon.prepare_file(game, built["file"])).read_bytes()))
    assert built["legal"] and f["evs"] == evs and f["ot_friendship"] == 255
    assert all(iv == 31 or trained for iv, trained in zip(f["ivs"], f["hyper_trained"]))


def test_sword_gigantamax_and_dynamax_level_land_in_the_record(service):
    """PK8 keeps the Gigantamax factor at 0x16 bit 4 and the Dynamax level at 0x90 [PKHeX G8PKM]."""
    listed = service.options("swsh", 6, TRAINER)
    assert listed["gigantamax"] and listed["dynamax"] and not listed["tera"]
    assert not service.options("swsh", 888, TRAINER)["dynamax"]      # Zacian never Dynamaxes
    built = service.make("swsh", 6, TRAINER, options={"gigantamax": True, "dynamax_level": 10})
    plain = gen8.load(Path(pokemon.prepare_file("swsh", built["file"])).read_bytes())
    assert built["legal"] and plain[0x16] & 0x10 and plain[0x90] == 10


@pytest.mark.parametrize("game, species, offsets", [
    ("swsh", 25, (0x50,)),             # PK8 HeightScalar [PKHeX PK8]
    ("bdsp", 25, (0x50,)),             # PB8, the same layout
    ("sv", 25, (0x48, 0x4A)),          # PK9 HeightScalar and Scale [PKHeX PK9]
])
def test_size_lands_in_the_scalar_the_game_shows(service, game, species, offsets):
    assert service.options(game, species, TRAINER)["size"]
    built = service.make(game, species, TRAINER, options={"size": 255})
    plain = (gen9 if game == "sv" else gen8).load(Path(pokemon.prepare_file(game, built["file"])).read_bytes())
    assert built["legal"] and [plain[o] for o in offsets] == [255] * len(offsets)


@pytest.mark.parametrize("game", ["lgpe", "pla", "za"])
def test_a_chosen_size_stays_legal_where_absolutes_follow_it(service, game):
    """Let's Go and Legends Arceus store height and weight from the scalars; Z-A ties both to Scale."""
    assert service.options(game, 25, TRAINER)["size"] and not service.options("frlg", 25, TRAINER)["size"]
    for size in (0, 255):
        assert service.make(game, 25, TRAINER, options={"size": size})["legal"]


@pytest.mark.parametrize("game, species, handled", [
    ("swsh", 447, 0),      # Riolu, evolved at friendship 160 on level-up
    ("sv", 447, 0),
    ("bdsp", 68, 1),       # Machamp, a trade evolution: the build gains a handler, whose friendship is its own
])
def test_friendship_lands_in_the_original_trainers_byte(service, game, species, handled):
    """A console keeps the original trainer's friendship when its player is that trainer (docs/architecture.md)."""
    built = service.make(game, species, TRAINER, options={"friendship": 222})
    offer = Path(pokemon.prepare_file(game, built["file"])).read_bytes()
    f = gen9.read(gen9.load(offer)) if game == "sv" else gen8.read(gen8.load(offer))
    assert built["legal"] and (f["current_handler"], f["ot_friendship"]) == (handled, 222)


@pytest.mark.parametrize("game", ["frlg", "lgpe", "pla", "za"])
def test_every_listed_ability_and_ball_builds_legal(service, game):
    listed = service.options(game, 25, TRAINER)
    for option in [{"ability": a["id"]} for a in listed["abilities"]] + [{"ball": b["id"]} for b in listed["balls"]]:
        assert service.make(game, 25, TRAINER, options=option)["legal"], option


def test_an_option_the_game_cannot_give_is_refused_not_dropped(service):
    lightning_rod = named(service.options("swsh", 25, TRAINER)["abilities"], "Lightning Rod")
    assert all(a["id"] != lightning_rod for a in service.options("lgpe", 25, TRAINER)["abilities"])
    with pytest.raises(pokemon.BuilderError, match="Ability"):
        service.make("lgpe", 25, TRAINER, options={"ability": lightning_rod})


def test_gen3_evs_past_the_vitamin_cap_build_at_the_level_met(service):
    # A Gen 3 EV above 100 is legal only once the Pokemon has gained experience since it was met.
    built = service.make("frlg", 203, TRAINER, options={"effort": {"hp": 252, "atk": 252, "spe": 4}})
    record = base64.b64decode(built["data"])
    assert built["legal"] and tuple(record[0x38:0x3E]) == (252, 252, 0, 4, 0, 0)   # PK3 EVs, decrypted, Spe fourth


@pytest.mark.parametrize("letter, shiny", [(5, False), (26, False), (27, False), (0, True), (26, True)])
def test_a_gen3_unown_is_built_with_the_letter_chosen(service, letter, shiny):
    # Gen 3 keeps the letter in the PID, so PKHeX's personal table lists one form; the picker offers all 28.
    # ! comes only from the Viapois slot PKHeX's data calls Z [pokefirered wild_encounter.c:62].
    assert len(service.options("frlg", 201, TRAINER, "LG")["forms"]) == 28
    built = service.make("frlg", 201, TRAINER, level=25, shiny=shiny, version="LG", options={"form": letter})
    record = base64.b64decode(built["data"])
    pid, ids = int.from_bytes(record[:4], "little"), int.from_bytes(record[4:8], "little")
    # PKHeX's Unown roll ignores Shiny; a PID shone afterwards breaks the Method H frame and is refused.
    assert not shiny or ((pid ^ ids) >> 16 ^ (pid ^ ids) & 0xFFFF) < 8
    shifts = (24, 16, 8, 0)    # [pokefirered GetUnownLetterByPersonality]
    assert built["legal"] and sum(((pid >> s) & 3) << (6 - 2 * i) for i, s in enumerate(shifts)) % 28 == letter


def test_an_arceus_effort_level_is_stored_net_of_its_iv_bias(service):
    # The level the game shows is the stored value plus 3 at IV 31; storing 10 there is illegal.
    built = service.make("pla", 491, TRAINER, options={"ivs": {"hp": 31, "atk": 0}, "effort": {"hp": 10, "atk": 10}})
    f = pa8.read(pa8.load(base64.b64decode(built["data"])))
    assert built["legal"] and (f["ivs"][0], f["ivs"][1]) == (31, 0)
    assert f["gvs"][:2] == (7, 10)


@pytest.mark.parametrize("game", ["sv", "za", "bdsp", "pla", "lgpe", "frlg"])
def test_a_legal_sword_record_cannot_be_sent_to_another_game(service, game):
    data = base64.b64decode(service.make("swsh", 25, TRAINER)["data"])
    with pytest.raises(pokemon.BuilderError):
        service.prepare(game, data)


def test_corrupt_records_and_illegal_final_edits_are_refused(service):
    data = bytearray(base64.b64decode(service.make("swsh", 25, TRAINER)["data"]))
    data[6] ^= 1
    with pytest.raises(pokemon.BuilderError, match="checksum"):
        service.prepare("swsh", data)
    good = service.make("swsh", 25, TRAINER)
    with pytest.raises(pokemon.BuilderError, match="Unsupported edit"):
        service.prepare("swsh", base64.b64decode(good["data"]), fields={"imaginary": 1})


HOME_GIFTS = {9021, 9022, 9023, 9024, 9035}   # Scarlet/Violet's gifts HOME gave, at PKHeX.Core 26.8.26


def made_under(game, gifts, events, mode):
    """Each of `events` reads legal; the gifts HOME gave have the tracker `mode` gives them, the others none."""
    assert {e["card_id"] for e in events if e["home_tracker"]} == gifts
    assert all(e["legal"] and e["home_tracker"] == (mode if e["card_id"] in gifts else "") for e in events)


@pytest.mark.parametrize("mode", ["empty", "made"])
def test_every_scarlet_violet_mystery_gift_pokemon_is_made_for_a_trade(service, monkeypatch, mode):
    """Mystery Gift - Simulated (docs/gift_simulated.md): every Pokemon card PKHeX knows, newest first, made
    fresh for the app's trainer, passes the check the host runs on its offer, under a new PID where
    the card allows one. HOME's gifts get the HOME tracker the setting asks for (docs/gui.md, The HOME
    tracker setting): none under "empty", a made one under "made"."""
    monkeypatch.setattr(service, "home_tracker", mode)
    events = service.gift_events("sv", TRAINER)
    assert len(events) >= 100 and len({e["key"] for e in events}) == len(events)
    dates = [e["date"] for e in events if e["date"]]
    assert dates == sorted(dates, reverse=True)
    made_under("sv", HOME_GIFTS, events, mode)
    for event in events:
        built = service.gift_event("sv", event["key"], TRAINER)
        assert (built["legal"], built["home_tracker"]) == (True, event["home_tracker"]), event["title"]
        assert (built["tracker"] != "0") == (built["home_tracker"] == "made"), event["title"]
        assert built["species_id"] == event["species_id"]
        assert built["form_id"] == event["form_id"]
        offer = service.check_bytes("sv", Path(pokemon.prepare_file("sv", built["file"], fresh=True)).read_bytes())
        assert offer["legal"], event["title"]


def test_a_sword_shield_gift_is_met_while_its_card_was_given(service):
    """The met date (docs/gift_simulated.md): the day services/pkhex/GiftDates.cs names where PKHeX holds no window,
    both in Mystery Gift – Simulated and in Link Trade's Make builder, still on the copy the host offers under a new
    PID. A Poke Ball Plus's Mew has no such day."""
    events = {e["key"]: e for e in service.gift_events("swsh", TRAINER)}
    assert {key for key, e in events.items() if not e["date"]} == {"2001-151-0"}
    assert {key: events[key]["date"] for key in ("1627-25-1", "1634-25-9", "1639-888-0", "0001-145-1")} == {
        "1627-25-1": "2020-09-29", "1634-25-9": "2020-10-30", "1639-888-0": "2021-10-22", "0001-145-1": "2022-03-14"}
    for key, event in events.items():
        built = service.gift_event("swsh", key, TRAINER)
        raw = Path(pokemon.prepare_file("swsh", built["file"], fresh=True)).read_bytes()
        assert built["legal"] and service.check_bytes("swsh", raw)["legal"], event["title"]
        if event["date"] and event["card_id"] < 9000:      # PKHeX picks the day inside its own windows
            year, month, day = gen8.read(gen8.load(raw))["met_date"]
            assert f"20{year:02}-{month:02}-{day:02}" == event["date"], event["title"]
    # Link Trade's Make builder picks the same WC8 encounters for shiny-locked legends and Cap Pikachu.
    for expected, kwargs in (
        ("2021-10-22", dict(species=888, shiny=True)),
        ("2021-10-22", dict(species=889, shiny=True)),
        ("2022-09-16", dict(species=890, shiny=True)),
        ("2020-09-29", dict(species=25, options={"form": 1})),
    ):
        made = service.make("swsh", trainer=TRAINER, **kwargs)
        raw = Path(pokemon.prepare_file("swsh", made["file"], fresh=True)).read_bytes()
        assert made["legal"] and service.check_bytes("swsh", raw)["legal"]
        year, month, day = gen8.read(gen8.load(raw))["met_date"]
        assert f"20{year:02}-{month:02}-{day:02}" == expected


def test_lets_go_and_bdsp_gifts_are_met_while_their_cards_were_given(service):
    """The met date (docs/gift_simulated.md) for Let's Go (WB7) and BDSP (WB8): every dated card gets its opening day
    in both Mystery Gift – Simulated and Make; Poke Ball Plus's Mew in Let's Go has no such day."""
    lgpe_events = {e["key"]: e for e in service.gift_events("lgpe", TRAINER)}
    assert {key for key, e in lgpe_events.items() if not e["date"]} == {"2001-151-0"}
    for key, event in lgpe_events.items():
        built = service.gift_event("lgpe", key, TRAINER)
        raw = base64.b64decode(built["data"])
        assert built["legal"] and service.check_bytes("lgpe", raw)["legal"], event["title"]
        if event["date"] and event["card_id"] < 9000:
            year, month, day = pb7.decrypt(raw[:pb7.BOX_SIZE])[0xD4:0xD7]
            assert f"20{year:02}-{month:02}-{day:02}" == event["date"], event["title"]
    # Link Trade's Make builder picks a WB7 card for LGPE's Celebrate Chansey when asked.
    made_lgpe = service.make("lgpe", species=113, trainer=TRAINER, options={"moves": [606]})
    assert made_lgpe["legal"]
    year, month, day = pb7.decrypt(Path(made_lgpe["file"]).read_bytes()[:pb7.BOX_SIZE])[0xD4:0xD7]
    assert f"20{year:02}-{month:02}-{day:02}" == "2018-11-16"

    bdsp_events = {e["key"]: e for e in service.gift_events("bdsp", TRAINER)}
    assert {key for key, e in bdsp_events.items() if not e["date"]} == set()
    for key, event in bdsp_events.items():
        built = service.gift_event("bdsp", key, TRAINER)
        raw = Path(pokemon.prepare_file("bdsp", built["file"], fresh=True)).read_bytes()
        assert built["legal"] and service.check_bytes("bdsp", raw)["legal"], event["title"]
        if event["card_id"] < 9000:
            year, month, day = gen8.read(gen8.load(raw))["met_date"]
            assert f"20{year:02}-{month:02}-{day:02}" == event["date"], event["title"]


OTHER_HOME_GIFTS = {"lgpe": set(), "bdsp": {9015, 9016, 9017, 9026}, "pla": {9018, 9019, 9020, 9027},
                    "za": {9031, 9032, 9033, 9034}}   # at PKHeX.Core 26.8.26
CHINESE_ONLY = {"1501-808-0", "1502-809-0"}     # Let's Go's Chinese Meltan and Melmetal, for the receiver's trainer


LGPE_GIFT_TRAINERS = {
    "0001-113-0": ("ポケセン", 181116),
    "0002-150-0": ("はかせ", 980718),
    "0004-98-0": ("ひみつ", 132),
    "0501-25-0": ("Bullseye", 190511),
    "0501-133-0": ("Bullseye", 190511),
    "0502-150-0": ("Giovanni", 190801),
    "0503-150-0": ("Giovanni", 191104),
    "1001-25-0": ("베스트프렌드", 190501),
    "1001-133-0": ("베스트프렌드", 190501),
    "1006-150-0": ("박사", 200930),
    "1501-808-0": ("", None),
    "1502-809-0": ("", None),
    "1503-24-0": ("新年快乐", 250129),
    "2001-151-0": ("", None),
    "9028-808-0": ("HOME", 250212),
}


def test_lgpe_gifts_carry_the_trainer_id_the_game_shows_and_a_number_finds_one_card(service):
    """Both Giovanni Mewtwo share a title and OT; the card and trainer IDs tell them apart, with leading zeros or
    without, and card 502 is never 1502."""
    pytest.importorskip("flet")
    from gui.views.event_gifts import matches

    events = service.gift_events("lgpe", TRAINER)
    assert {e["key"]: (e["ot"], e["trainer_id"]) for e in events} == LGPE_GIFT_TRAINERS
    dated = [e for e in events if e["date"]]
    assert [e["date"] for e in dated] == sorted((e["date"] for e in dated), reverse=True)
    assert [e["key"] for e in events[len(dated):]] == ["2001-151-0"]

    def found(*words):
        return {e["key"] for e in events if matches(e, list(words))}

    assert found("giovanni") == {"0502-150-0", "0503-150-0"}
    for card, tid in (("0502", "190801"), ("0503", "191104")):
        for words in ([card], [card.lstrip("0")], [f"#{card}"], [tid], ["mewtwo", card, tid]):
            assert found(*words) == {f"{card}-150-0"}
    assert found("502") == {"0502-150-0"}
    assert found("0001") == {"0001-113-0"}      # 000132 is Krabby's trainer ID
    assert found("000132") == {"0004-98-0"}


@pytest.mark.parametrize("mode", ["empty", "made"])
@pytest.mark.parametrize("game", OTHER_HOME_GIFTS)
def test_every_mystery_gift_pokemon_of_the_other_switch_games_is_made_for_a_trade(service, monkeypatch, game, mode):
    """Mystery Gift - Simulated on Let's Go, Brilliant Diamond/Shining Pearl, Legends Arceus and Legends Z-A
    (docs/gift_simulated.md): every gift an English save received is made and passes the host's offer check under
    a new PID, HOME's with the tracker the setting asks for. Let's Go's HOME Meltan keeps HOME's height and weight;
    Z-A's HOME starters get HOME's IVs."""
    monkeypatch.setattr(service, "home_tracker", mode)
    events = service.gift_events(game, TRAINER)
    assert len(events) >= 8 and len({e["key"] for e in events}) == len(events)
    assert {e["key"] for e in events if e["refused"]} == (CHINESE_ONLY if game == "lgpe" else set())
    events = [e for e in events if not e["refused"]]
    made_under(game, OTHER_HOME_GIFTS[game], events, mode)
    for event in events:
        built = service.gift_event(game, event["key"], TRAINER)
        assert (built["legal"], built["home_tracker"]) == (True, event["home_tracker"]), event["title"]
        offer = service.check_bytes(game, Path(pokemon.prepare_file(game, built["file"], fresh=True)).read_bytes())
        assert offer["legal"], event["title"]


def test_a_mystery_gift_pokemon_keeps_what_its_card_gave(service, monkeypatch):
    """The card's own trainer, moves and item, or the receiver's trainer where the card gave none; a
    card one version received alone comes out legal; a HOME gift gets the tracker the setting asks for."""
    events = {e["key"]: e for e in service.gift_events("sv", TRAINER)}
    palafin = events["0503-964-0-10"]
    assert (palafin["title"], palafin["ot"], palafin["held_item"], palafin["moves"]) == (
        "Gavin’s Palafin Gift", "Gavin", "Mystic Water", ["Jet Punch", "Wave Crash", "Haze", "Protect"])
    assert events["1501-25-0-2"]["ot"] == "" and events["1501-25-0-2"]["tera"] == "Flying"
    assert service.gift_event("sv", "1501-25-0-2", TRAINER)["ot"] == TRAINER["ot"]
    koraidon = service.gift_event("sv", "1540-1007-0-1", TRAINER)     # Violet's card
    assert koraidon["legal"] and koraidon["shiny"] and koraidon["ot"] == "Paldea"
    monkeypatch.setattr(service, "home_tracker", "empty")
    home = service.gift_event("sv", "9021-906-0-11", TRAINER)
    assert (home["legal"], home["home_tracker"], home["tracker"]) == (True, "empty", "0")
    monkeypatch.setattr(service, "home_tracker", "made")
    tracked = service.gift_event("sv", "9021-906-0-11", TRAINER)
    assert (tracked["legal"], tracked["home_tracker"]) == (True, "made") and tracked["tracker"] != "0"
    with pytest.raises(pokemon.BuilderError, match="no Mystery Gift Pokemon"):
        service.gift_event("sv", "9999-1-0-0", TRAINER)


def test_a_mystery_gift_pokemon_is_made_for_the_receiving_save(service):
    """Made for the receiving player (docs/gift_simulated.md): a card that gives the receiver's trainer says so, and
    with `version` the copy is made on that version alone, as that save receives it; a card that fixes its
    version keeps it, and one with its own trainer is never refused."""
    save = {"ot": "Nemona", "tid": 4660, "sid": 66, "language": 5, "gender": 1}

    def made(key, version):
        reply = service.gift_event("sv", key, save, version=version, keep=False)
        return reply, gen9.read(gen9.load(base64.b64decode(reply["data"])))
    pikachu, fields = made("1501-25-0-2", "VL")
    assert pikachu["your_ot"] and pikachu["legal"] and "file" not in pikachu
    assert (fields["ot_name"], fields["trainer_id"], fields["secret_id"], fields["language"], fields["ot_gender"],
            fields["version"]) == ("Nemona", 4660, 66, 5, 1, gen9.VERSION_VIOLET)
    assert made("1501-25-0-2", "SL")[1]["version"] == gen9.VERSION_SCARLET
    assert made("9021-906-0-11", "VL")[1]["version"] == gen9.VERSION_SCARLET      # HOME's Sprigatito
    assert not service.gift_event("sv", "0503-964-0-10", save, keep=False)["your_ot"]     # Gavin's Palafin
    # Violet's Koraidon, which no Scarlet save received, has the card's own trainer: a traded Pokemon either holds.
    for version in ("SL", "VL"):
        koraidon = service.gift_event("sv", "1540-1007-0-1", save, version=version, keep=False)
        assert (koraidon["refused"], koraidon["legal"], koraidon["ot"]) == ("", True, "Paldea")


def test_a_card_no_save_in_the_trainers_language_received_is_refused(service):
    """A card that gives the receiver's own trainer reached saves in the languages it was given in, which PKHeX's
    check knows: Let's Go's Chinese Meltan and Melmetal reached Simplified Chinese saves alone. Made for a trainer
    in another language the copy is refused, never kept, and listed as illegal with the reason; for a Simplified
    Chinese trainer it is made. Let's Go's Mew takes any language."""
    chinese = dict(TRAINER, language=9)
    for key in sorted(CHINESE_ONLY):
        refused = service.gift_event("lgpe", key, TRAINER)
        assert refused["your_ot"] and "file" not in refused
        assert refused["refused"] == f"card {key[:4]} gave it in Simplified Chinese alone, never to a save in English"
        made = service.gift_event("lgpe", key, chinese, keep=False)
        assert (made["refused"], made["legal"], made["ot"]) == ("", True, TRAINER["ot"])
    listed = {e["key"]: e for e in service.gift_events("lgpe", TRAINER)}
    assert (listed["1502-809-0"]["legal"], listed["1502-809-0"]["language"]) == (False, 9)
    assert listed["1502-809-0"]["refused"] == refused["refused"]
    assert (listed["2001-151-0"]["legal"], listed["2001-151-0"]["refused"]) == (True, "")
    assert service.gift_event("lgpe", "2001-151-0", dict(TRAINER, language=1), keep=False)["refused"] == ""


# A card that names its receiver, one that fixes its trainer, a save's version and the copy's, per game. HOME's
# Turtwig names Brilliant Diamond whichever the save is, as HOME's Sprigatito names Scarlet.
RECEIVER_GIFTS = {"lgpe": ("2001-151-0", "0002-150-0", "GE", 43), "bdsp": ("9015-387-0", "9026-490-0", "SP", 48),
                  "pla": ("9018-722-0", "9027-905-0", "PLA", 47), "sv": ("1501-25-0-2", "0503-964-0-10", "VL", 51),
                  "za": ("1601-280-0", "0101-531-0", "ZA", 52)}


@pytest.mark.parametrize("game", RECEIVER_GIFTS)
def test_a_host_makes_again_only_the_gifts_that_name_their_receiver(service, game):
    """--for-receiver (pokeldn.for_receiver): the copy of a card that names its receiver is made again for the
    console's save on its version, through the checks the host's own offers take (its --fresh-pid, PKHeX's
    offer check, its loader), and PKHeX still finds it legal as the host sends it; one whose card fixes its
    trainer goes as made. The console's offer, in each host's own format, reads back as that save's."""
    import lgpe_host
    import za_host
    from pokeldn import for_receiver
    from pokeldn.bdsp import pokemon as bdsp_pokemon
    from pokeldn.pla import pokemon as pla_pokemon
    from pokeldn.sv import trade
    load = {"lgpe": lgpe_host.boxed, "bdsp": bdsp_pokemon.build_from,       # the trade box ends on PKHeX's check
            "pla": lambda raw: pokemon.validate("pla", pla_pokemon.encrypt(pla_pokemon.load(raw))),
            "sv": trade.load_offer, "za": za_host.gift_offer}[game]
    yours, fixed, version, number = RECEIVER_GIFTS[game]
    assert for_receiver.rounds(game, [yours, fixed], [b"yours", b"fixed"], log=lambda line: None) == [
        (yours, b"yours"), ("", b"fixed")]
    save = {"ot": "Nemona", "tid": 4660, "sid": 66, "language": 5, "gender": 1}
    body, what = for_receiver.maker(game, load, fresh=True)(yours, save, version)
    assert service.check_bytes(game, body)["legal"]
    read = for_receiver.owner_reader(game)
    f = read(body)
    assert (f["ot"], f["tid"], f["sid"], f["gender"], f["version"], f["egg"]) == ("Nemona", 4660, 66, 1, number, False)
    assert {"handler", "ht_name", "ht_gender", "ht_language"} <= set(f)
    assert " · level " in what
    try:                                    # an empty slot names no one, if it reads at all
        assert for_receiver.unknown(game, read(bytes(len(body))))
    except ValueError:
        pass


@pytest.mark.parametrize("game", RECEIVER_GIFTS)
def test_a_gift_made_for_its_own_trainer_needs_no_handler(service, game):
    """A save that receives a Pokemon whose OT is its own clears the handler (docs/sv.md, What a trade rewrites):
    a card made for the receiving player must be legal without one. HOME's starters on Scarlet/Violet and
    Legends Z-A are legal only with a handler, so they go with the trainer from Settings."""
    save = {"ot": "Nemona", "tid": 4660, "sid": 66, "language": 2, "gender": 1}
    handled = []
    for event in service.gift_events(game, save):
        info = service.gift_event(game, event["key"], save, keep=False)
        if info["your_ot"] and not info["refused"]:
            assert service.owner(game, base64.b64decode(info["data"]))["handler"] == 0, event["key"]
        if info["handled"]:
            assert not info["your_ot"]
            handled.append(event["key"].split("-")[0])
    assert sorted(handled) == {"sv": ["9021", "9022", "9023"], "za": ["9031", "9032", "9033"]}.get(game, [])


def test_a_fixed_event_trainer_cannot_be_overwritten(service):
    built = service.make("swsh", 809, TRAINER)
    assert built["ot"] != TRAINER["ot"]
    with pytest.raises(pokemon.BuilderError):
        service.prepare("swsh", base64.b64decode(built["data"]), fields={"ot_name": "Changed"})


def test_full_pb7_import_is_saved_in_the_launchers_box_format(service, tmp_path):
    box = base64.b64decode(service.make("lgpe", 25, TRAINER)["data"])[:232]
    full = tmp_path / "full.pb7"
    full.write_bytes(box + bytes(260 - len(box)))
    imported = service.import_file("lgpe", str(full))
    assert imported["legal"]
    assert len(Path(imported["file"]).read_bytes()) == 260
    assert len(Path(pokemon.prepare_file("lgpe", imported["file"])).read_bytes()) == 232


def test_gifts_need_no_game_image_and_reject_unsafe_ids(service):
    good = wc8.pokemon_card(25, level=25)
    assert service.validate_gift(good)["valid"]
    # 3 is the game's random gender (main 0x010b62ac); 4 has no meaning
    assert service.validate_gift(wc8.pokemon_card(25, gender=3))["valid"]
    with pytest.raises(pokemon.BuilderError, match="gender"):
        service.validate_gift(wc8.pokemon_card(25, gender=4))
    with pytest.raises(pokemon.BuilderError, match="checksum"):
        service.validate_gift(bytes(720))
    for fields in ({"held_item": 65535}, {"move1": 65535}, {"species": 9999}):
        args = {"species": 25, **fields}
        with pytest.raises(pokemon.BuilderError):
            service.validate_gift(wc8.pokemon_card(**args))
    with pytest.raises(pokemon.BuilderError, match="species"):
        service.validate_gift(wc8.pokemon_card(1, form=255))


GARCHOMP = """Garchomp @ Choice Scarf
Ability: Rough Skin
Tera Type: Steel
EVs: 252 Atk / 4 SpD / 252 Spe
Jolly Nature
- Outrage
- Earthquake
- Stone Edge
- Spikes
"""
ROTOM = """Sparky (Rotom-Wash) (M) @ Leftovers
Ability: Levitate
Level: 50
Shiny: Yes
EVs: 252 HP / 252 SpA / 4 Spe
Modest Nature
IVs: 0 Atk
- Hydro Pump
- Volt Switch
- Will-O-Wisp
- Protect
"""
CHARIZARD = """Charizard @ Leftovers
Ability: Blaze
Timid Nature
- Flamethrower
- Fly
- Dragon Claw
"""
# PKHeX's own French and Japanese exports (ShowdownSet.GetText) of CHARIZARD and of part of GARCHOMP.
CHARIZARD_FR = """Dracaufeu @ Restes
Talent : Brasier
Nature : Timide
- Lance-Flammes
- Vol
- Draco-Griffe
"""
GARCHOMP_JA = """ガブリアス @ こだわりスカーフ
特性 さめはだ
努力値 252 攻撃 / 4 特防 / 252 素早さ
ようき性格
- げきりん
- じしん
"""


@pytest.mark.parametrize("game, text, expect", [
    ("sv", GARCHOMP, {"species": "Garchomp", "nature": "Jolly", "ability": "Rough Skin", "level": 100,
                      "held_item": "Choice Scarf", "moves": ["Outrage", "Earthquake", "Stone Edge", "Spikes"]}),
    ("swsh", ROTOM, {"species": "Rotom", "form": "Wash", "nickname": "Sparky", "shiny": True, "level": 50,
                     "nature": "Modest", "held_item": "Leftovers",
                     "moves": ["Hydro Pump", "Volt Switch", "Will-O-Wisp", "Protect"]}),
    ("frlg", CHARIZARD, {"species": "Charizard", "nature": "Timid", "held_item": "Leftovers",
                         "moves": ["Flamethrower", "Fly", "Dragon Claw"]}),
    ("frlg", CHARIZARD_FR, {"species": "Charizard", "nature": "Timid", "held_item": "Leftovers",
                            "moves": ["Flamethrower", "Fly", "Dragon Claw"]}),
    ("sv", GARCHOMP_JA, {"species": "Garchomp", "nature": "Jolly", "ability": "Rough Skin",
                         "held_item": "Choice Scarf", "moves": ["Outrage", "Earthquake"]}),
])
def test_a_showdown_set_builds_a_legal_pokemon_carrying_what_it_names(service, game, text, expect):
    found, = service.paste(game, text, TRAINER)
    assert found["errors"] == []
    built = service.make(game, found["species_id"], TRAINER, found["level"], found["shiny"], found["nickname"],
                         options=found["options"])
    assert built["legal"]
    for key, value in expect.items():
        assert built[key] == value, key


def test_a_paste_reads_stats_in_the_order_its_text_names_them(service):
    """PKHeX's parser holds Speed fourth; the text says 252 Spe and 4 SpD."""
    found, = service.paste("sv", GARCHOMP, TRAINER)
    assert found["options"]["effort"] == {"hp": 0, "atk": 252, "def": 0, "spe": 252, "spa": 0, "spd": 4}
    assert found["options"]["tera"] == 8     # Tera Type: Steel, PKHeX's type 8
    rotom, = service.paste("swsh", ROTOM, TRAINER)
    assert rotom["options"]["ivs"]["atk"] == 0 and rotom["options"]["ivs"]["spe"] == 31


@pytest.mark.parametrize("game, text, error", [
    ("frlg", GARCHOMP, "Garchomp is not in this game."),
    ("sv", "Pikachu\nAbility: Levitate", "Pikachu cannot have Levitate."),
    ("sv", "Pikachu\n- Thunderbolt\n- Flarp", "Move not recognized: Flarp"),
    ("sv", "hello\nfoo", "The first line names no Pokemon."),
])
def test_a_set_the_game_cannot_take_is_refused_with_the_reason(service, game, text, error):
    found = service.paste(game, text, TRAINER)[0]
    assert error in found["errors"]


@pytest.mark.parametrize("game, text, note", [
    ("swsh", GARCHOMP, "Tera Type"),
    ("lgpe", "Pikachu\nEVs: 252 Spe\n- Thunderbolt", "no EVs"),
])
def test_a_value_the_builder_does_not_set_is_reported(service, game, text, note):
    found, = service.paste(game, text, TRAINER)
    assert any(note in n for n in found["notes"])
    assert "effort" not in found["options"] or game != "lgpe"


@pytest.mark.parametrize("game, text, friendship", [
    ("swsh", "Riolu\nFriendship: 255\n- Quick Attack", 255),
    ("swsh", "Riolu\nHappiness: 0", 0),
    ("swsh", CHARIZARD_FR + "Bonheur : 200", 200),
    ("bdsp", "Manaphy\nLevel: 1", None),     # an event whose friendship is fixed: Showdown's 255 would refuse it
])
def test_a_set_asks_for_friendship_only_by_naming_it(service, game, text, friendship):
    found, = service.paste(game, text, TRAINER)
    assert found["errors"] == [] and found["options"].get("friendship") == friendship
    assert service.make(game, found["species_id"], TRAINER, found["level"], options=found["options"])["legal"]


@pytest.mark.parametrize("game, text, ivs", [
    ("swsh", "Wooloo\nLevel: 12", None),   # Showdown's six 31s would allow only a raid or an egg
    ("swsh", CHARIZARD_FR + "IVs : 0 Atq", {"hp": 31, "atk": 0, "def": 31, "spe": 31, "spa": 31, "spd": 31}),
])
def test_a_set_asks_for_ivs_only_by_naming_them(service, game, text, ivs):
    found, = service.paste(game, text, TRAINER)
    assert found["errors"] == [] and found["options"].get("ivs") == ivs
    built = service.make(game, found["species_id"], TRAINER, found["level"], options=found["options"])
    assert built["legal"] and (ivs is not None or built["encounter"].startswith("Wild"))


def test_a_team_paste_returns_every_set_in_order(service):
    """Showdown's team export opens with a header line, and a paste may mix languages."""
    sets = service.paste("sv", "=== [gen9] Team ===\n\n" + GARCHOMP + "\n\n" + ROTOM + "\n" + GARCHOMP_JA, TRAINER)
    assert [s["species"] for s in sets] == ["Garchomp", "Rotom", "Garchomp"]
    assert all(s["errors"] == [] for s in sets)


def test_the_frlg_item_list_names_gen_3_ids(service):
    """The FRLG gift script carries the game's own item id [pokefirered include/constants/items.h]."""
    names = {n["id"]: n["name"] for n in service.names("frlg", "items")}
    assert (names[42], names[50], names[68], names[374]) == ("Black Flute", "Yellow Shard", "Rare Candy", "Sapphire")
    assert max(names) == 374


def test_the_sv_bag_holds_every_reward_a_raid_seed_gives(service):
    """A raid reward goes straight into the bag: the list a reward row is chosen from is the bag's
    pouches without key items and unreleased items, and holds everything the raid tables award."""
    from pokeldn.sv import raid_encounter
    bag = {n["id"] for n in service.names("sv", "bag")}
    tables = raid_encounter.tables()
    awarded = {e["item"] for rows in (*tables["fixed_rewards"].values(), *tables["lottery_rewards"].values())
               for e in rows if e["item"]}
    awarded |= {int(i) for i in tables["material_items"].values() if int(i)} | set(raid_encounter.TERA_SHARDS)
    assert awarded <= bag
    assert 16 not in bag and 1230 not in bag          # Cherish Ball and TM00, unreleased
    assert 1829 not in bag and 2405 not in bag        # key items of PKHeX's Event pouch


def test_a_hanging_parser_is_killed_and_the_next_check_recovers(tmp_path, monkeypatch):
    helper = tmp_path / 'parser.py'
    marker = tmp_path / 'first-request'
    helper.write_text('''import json, sys, threading
from pathlib import Path
marker = Path(sys.argv[1])
for line in sys.stdin:
    request = json.loads(line)
    if not marker.exists():
        marker.write_text('started')
        threading.Event().wait()
    print(json.dumps({'ok': True, 'legal': True, 'parsed': True, 'data': request['data']}), flush=True)
''', encoding='utf-8')
    monkeypatch.setattr(pokemon, '_command', lambda: [sys.executable, str(helper), str(marker)])
    monkeypatch.setattr(pokemon, 'CHECK_TIMEOUT', 0.5)
    from pokeldn.pla.trade_box import REFERENCE_RECORD
    instance = pokemon.Service()
    try:
        with pytest.raises(pokemon.BuilderError, match='took too long'):
            instance.check_bytes('pla', REFERENCE_RECORD)
        assert marker.exists() and instance.proc is None
        assert instance.prepare('pla', REFERENCE_RECORD) == REFERENCE_RECORD
    finally:
        instance.close()


@pytest.mark.parametrize("command,library", [
    # GitHub's macOS runner: Python itself lives in Python.framework, and a test's helper runs on it.
    (["/Users/runner/hostedtoolcache/Python/3.13.15/arm64/Python.framework/Versions/3.13/bin/python3"], False),
    (["/private/var/containers/Bundle/Application/X/pokeldn.app/Frameworks/pokeldn_pkhex.framework/pokeldn_pkhex"], True),
    (["/tmp/pkhex-osx/pokeldn-pkhex.dylib"], True),
    (["dotnet", "/tmp/pokeldn-pkhex.dll"], False),
])
def test_only_the_helper_built_as_a_library_runs_in_process(command, library):
    assert pokemon._library(command) is library


@pytest.mark.parametrize("service", ["pokemon.SERVICE", "raid_scan._service()"])
def test_a_long_lived_helper_is_closed_when_the_interpreter_exits(service):
    """raid_scan's own helper process outlived the interpreter: its pipes and process were finalized
    at shutdown, a ResourceWarning on every worker that had run a seed scan."""
    helper = "import sys\nfor line in sys.stdin: print('{\"ok\": true}', flush=True)\n"
    script = (f"import sys\nfrom pokeldn import pokemon\nfrom pokeldn.sv import raid_scan\n"
              f"pokemon._command = lambda: [sys.executable, '-c', {helper!r}]\n"
              f"assert {service}._ask({{'cmd': 'species'}}) == {{'ok': True}}\n")
    done = subprocess.run([sys.executable, "-W", "always::ResourceWarning", "-c", script],
                          cwd=Path(__file__).parent.parent, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "ResourceWarning" not in done.stderr, done.stderr


def test_a_firered_gift_summary_names_its_species_in_the_display_language(service, display):
    from pokeldn.frlg.gift import builder
    shown = {n["id"]: n["name"] for n in display("zh-Hans").names("frlg", "species3")}
    state = builder.blank()
    state["steps"] = [{"type": "egg", "species": 277}, {"type": "pokemon", "species": 25, "level": 9}]
    lines = builder.describe(state, lambda kind, n: shown[n] if kind == "species" else f"{kind} #{n}")[1]
    assert lines[:2] == ["Gives a 木守宫 egg", "Gives 皮卡丘, level 9"]
    assert builder.describe(state)[1][:2] == ["Gives a Treecko egg", "Gives Pikachu, level 9"]


def test_a_game_name_from_module_data_reads_in_the_display_language(service, display, monkeypatch):
    import string
    from types import SimpleNamespace
    from gui import localization
    from pokeldn.app import i18n
    monkeypatch.setattr(localization, "SERVICE", display("zh-Hans"))
    monkeypatch.setattr(localization, "_game_names", {})
    monkeypatch.setattr(i18n, "_pack", SimpleNamespace(resources={"terms": {"Calm": "冷静"}, "messages": {}}))
    monkeypatch.setattr(i18n, "_terms_pattern", None)
    monkeypatch.setattr(i18n, "_message_rules", [(tuple(string.Formatter().parse("{term0}, level {level}")),
                                                  "{term0}，{level} 级")])
    # A raid partner's species, Tera type and move; a pack's own term wins; a sentence is never cut up.
    assert [localization.translate(v) for v in ("Pawniard", "Steel", "Water Pulse", "Calm")] == \
        ["驹刀小兵", "钢", "水之波动", "冷静"]
    assert localization.translate("Moltres, level 70") == "火焰鸟，70 级"
    assert localization.translate("Return to the menu") == "Return to the menu"


OFFER_EDIT_PLUGIN = '''
SEEN = []

def rename(record):
    """Gen 3 nickname at +0x08, outside the checksummed substructures: "LDN", then the terminator."""
    out = bytearray(record)
    out[8:18] = bytes((0xC6, 0xBE, 0xC8)) + b"\\xff" * 7
    return bytes(out)

def break_checksum(record):
    out = bytearray(record)
    out[0x1C] ^= 1
    return bytes(out)

def register(api):
    import os
    for game in ("frlg", "lgpe", "swsh", "bdsp", "pla", "sv", "za"):
        api.add_offer_edit(game, lambda record, game=game: SEEN.append((game, len(record))) or record)
    api.add_offer_edit("frlg", break_checksum if os.environ.get("BREAK") else rename, "Renamer")
'''


@pytest.fixture
def offer_plugin(tmp_path, monkeypatch):
    from pokeldn import plugins
    folder = tmp_path / "offer-edit"
    folder.mkdir()
    (folder / "plugin.toml").write_text('id = "offer-edit"\nname = "Offer edit"\napi = "1.10"\n')
    (folder / "plugin.py").write_text(OFFER_EDIT_PLUGIN)
    monkeypatch.setenv("POKELDN_PLUGINS", str(folder))
    plugins._reset()
    yield lambda: sys.modules["pokeldn_plugin_offer-edit"]
    plugins._reset()


@pytest.mark.parametrize("game", FORMATS)
def test_a_plugin_edits_every_games_offer_before_pkhex_checks_it(service, offer_plugin, game, capsys):
    """Through `prepare_file`, the step every launcher's offer takes: each game's edit sees the record,
    and FireRed's rename reaches the bytes the launcher sends."""
    built = service.make(game, 25, TRAINER)
    offer = Path(pokemon.prepare_file(game, built["file"])).read_bytes()
    assert offer_plugin().SEEN == [(game, len(pokemon.entity_bytes(game, Path(built["file"]).read_bytes())))]
    if game == "frlg":
        assert service.check_bytes("frlg", offer)["nickname"] == "LDN"
        assert "the plugin Renamer edited the offer" in capsys.readouterr().out


def test_a_plugin_edit_that_makes_the_pokemon_illegal_is_refused(service, offer_plugin, monkeypatch):
    monkeypatch.setenv("BREAK", "1")
    built = service.make("frlg", 25, TRAINER)
    with pytest.raises(pokemon.BuilderError, match="(?i)checksum"):
        pokemon.prepare_file("frlg", built["file"])


TRADE_TOOLS = [(game.key, tool.key) for game in GAMES for tool in game.tools
               for field in tool.fields if field.random]


@pytest.mark.parametrize("game,key", TRADE_TOOLS, ids=[k for _, k in TRADE_TOOLS])
def test_an_empty_offer_starts_every_trade_tool_with_a_random_legal_pokemon(service, game, key):
    """Every title's trade tool takes an empty offer the same way: Start builds a random legal Pokemon
    of that game, the launcher receives its file, and the saved values stay empty for the next run."""
    tool = next(t for g in GAMES for t in g.tools if t.key == key)
    field = next(f for f in tool.fields if f.random)
    values = {}
    assert command.missing_offer(tool, values) == ""
    filled = command.prepare(tool, values, game, Settings().trainer(game))
    assert values == {}
    (entry,) = command.offers(filled[field.key])
    assert entry["legal"] and service.check(game, entry["file"])["legal"]
    args = command.build(tool, filled, {}, Settings())
    assert entry["file"] in args


def _raid_catch(service, boss_pk8, tid=24680, sid=13579):
    """`boss_pk8` as a guest's catch keeps it: the catcher as its trainer, the PID's shine under the den
    record's TID/SID carried to the catcher's [PKHeX RaidRNG.TryApply, Captured], met at a shared den
    (PKHeX Encounters8Nest.SharedNest 162) at its level, in a Poke Ball, by an English Sword."""
    from pokeldn.swsh import pokemon as swsh_pokemon
    plain = gen8.decrypt(boss_pk8)
    got = gen8.read(plain)
    pid = got["pid"]
    shine = lambda ids: (ids ^ (pid >> 16) ^ (pid & 0xFFFF)) < 16
    if shine(got["trainer_id"] ^ got["secret_id"]) and not shine(tid ^ sid):
        pid = (tid ^ sid ^ (pid & 0xFFFF)) << 16 | pid & 0xFFFF
    elif not shine(got["trainer_id"] ^ got["secret_id"]) and shine(tid ^ sid):
        pid ^= 0x10000000
    name = next(s["name"] for s in service.names("swsh", "species") if s["id"] == got["species"])
    caught = gen8.write(plain, trainer_id=tid, secret_id=sid, ot_name="CATCHER", ot_gender=0, pid=pid,
                        met_location=162, met_level=got["level"], ball=4, version=44, language=2,
                        met_date=(26, 10, 1), nickname=name, is_nicknamed=False)
    return swsh_pokemon.encrypt(caught)


@pytest.mark.parametrize("species,level,shiny,gigantamax", [
    (706, 71, False, False),       # Goodra at a level no den gives: a player's PKHeX refused its catch
    (706, 62, True, False),
    (849, 60, False, True),        # Gigantamax Toxtricity
    (831, 15, False, False),
])
def test_a_hosted_raid_boss_caught_by_a_guest_passes_pkhex(service, species, level, shiny, gigantamax):
    from pokeldn.swsh import pokemon as swsh_pokemon, raid
    made = service.make("swsh", species, TRAINER, level=level, shiny=shiny,
                        options={"gigantamax": True} if gigantamax else {})
    plain = gen8.load(base64.b64decode(made["data"]))
    rolled = service.raid_boss(swsh_pokemon.encrypt(plain), raid.rank_for_level(level))
    boss = raid.boss_record(rolled["data"], rolled=True)
    got = gen8.read(gen8.decrypt(boss))
    assert 15 + 10 * rolled["rank"] <= got["level"] <= 20 + 10 * rolled["rank"]
    assert got["species"] == species
    # A den level below the build's replaces a move it cannot know; the catch below is the contract.
    if got["level"] >= level:
        assert got["moves"] == gen8.read(plain)["moves"]
    caught = service.check_bytes("swsh", _raid_catch(service, boss))
    assert caught["legal"], caught
    assert caught["shiny"] == shiny
    # The file's own values, sent as they are, are the catch a player's PKHeX refused.
    assert not service.check_bytes("swsh", _raid_catch(service, raid.boss_record(swsh_pokemon.encrypt(plain))))["legal"]


def test_an_event_raid_boss_caught_by_a_guest_passes_pkhex(service, tmp_path):
    import random
    from pokeldn.swsh import raid_event
    from tests.test_swsh_raid_event import SWORD, boss, event_folder
    event = raid_event.load(event_folder(tmp_path / "Index 010"))
    for seed in range(4):
        record = raid_event.boss_pk8(boss(event, SWORD, 5, 849), random.Random(seed))
        caught = service.check_bytes("swsh", _raid_catch(service, record))
        assert caught["legal"], caught


@pytest.mark.parametrize("record,level,pid_high", [("caught_wooloo", 17, None), ("caught_shiny_wooloo", 18, 0x6539)])
def test_an_emulated_guests_catch_of_a_hosted_boss_keeps_the_roll_and_passes_pkhex(service, record, level, pid_high):
    """An emulated Shield guest caught Wooloos hosted from two den seeds: the record keeps the roll's
    encryption constant, IVs, nature, gender and size and the boss's level, and takes the catcher's
    trainer, met location 162 and a Poke Ball. The plain one keeps the roll's PID; the shiny one's high
    half moved to shine 1 under the catcher's TID/SID (the roll's was 5 under its own). PKHeX takes both."""
    from pokeldn.swsh import raid
    ads = json.loads((Path(__file__).parent / "data" / "swsh_raid_adverts.json").read_text())
    caught = bytes.fromhex(ads[record])
    plain = gen8.decrypt(caught)
    got = gen8.read(plain)
    drawn = raid.roll(int(ads[record + "_seed"], 16), 1, (0, 1), 127)
    assert int.from_bytes(plain[:4], "little") == drawn["encryption_constant"]
    assert got["pid"] == (drawn["pid"] if pid_high is None else pid_high << 16 | drawn["pid"] & 0xFFFF)
    assert (got["ivs"], got["nature"], got["gender"]) == (drawn["ivs"], drawn["nature"], drawn["gender"])
    assert (plain[raid.OFF_HEIGHT], plain[raid.OFF_WEIGHT]) == (drawn["height"], drawn["weight"])
    assert (got["species"], got["level"], got["met_level"], got["met_location"], got["ball"]) == (831, level, level, 162, 4)
    assert (got["ot_name"], got["trainer_id"], got["secret_id"]) == ("Guest", 1234, 5678)
    checked = service.check_bytes("swsh", caught)
    assert checked["legal"] and checked["shiny"] == (pid_high is not None)


@pytest.mark.parametrize("game", FORMATS)
def test_every_listed_ribbon_stays_legal_through_the_launcher_and_an_unlisted_one_is_refused(service, game):
    built = service.make(game, 25, TRAINER, level=100)
    listed = service.ribbons(game, built["file"])
    assert all(not r["id"].startswith("RibbonMark") and r["legal"] for r in listed)
    for ribbon in listed:
        worn = service.check(game, built["file"], {"ribbons": {ribbon["id"]: ribbon["legal"]}})
        assert worn["legal"], (ribbon["id"], worn["report"])
        offer = pokemon.prepare_file(game, service.keep(game, worn))
        again = {r["id"]: r["value"] for r in service.ribbons(game, offer)}
        assert again[ribbon["id"]] == ribbon["legal"]
    # A wild Pikachu never carries an event's Classic ribbon, so the list leaves it out and PKHeX refuses it.
    if game not in ("frlg", "lgpe"):
        assert "RibbonClassic" not in {r["id"] for r in listed}
        assert not service.check(game, built["file"], {"ribbons": {"RibbonClassic": 1}})["legal"]


def test_gen3_deoxys_options_base_stats_follow_version_and_showdown_paste_builds(service):
    assert service.options("frlg", 386, TRAINER, "FR")["base"] == [50, 180, 20, 180, 20, 150]
    assert service.options("frlg", 386, TRAINER, "LG")["base"] == [50, 70, 160, 70, 160, 90]
    assert service.options("rse", 386, TRAINER, "E")["base"] == [50, 95, 90, 95, 90, 180]
    assert service.options("rse", 386, TRAINER, "R")["base"] == [50, 150, 50, 150, 50, 150]
    for version, text in (("FR", "Deoxys-Attack\n- Psycho Boost"), ("LG", "Deoxys-Defense\n- Iron Defense")):
        pasted = service.paste("frlg", text, TRAINER, version)
        assert len(pasted) == 1 and not pasted[0]["errors"]
        assert "form" not in pasted[0]["options"]
        built = service.make("frlg", 386, TRAINER, level=pasted[0]["level"], version=version, options=pasted[0]["options"])
        assert built["legal"], built["report"]
