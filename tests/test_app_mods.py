"""The app's mods and kept gifts, the listings that offer mods, and the assistant's tools for them [docs/frlg_mods.md]."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from pokeldn.app import gift_builder, mods, my_gifts, plugin_sources
from pokeldn.frlg.mods import kit, library, package
from pokeldn.frlg.mods.manifest import ModError
from tests.test_mods import _mod

compiled = pytest.mark.skipif(bool(kit.ready()), reason="needs the kit's tools")


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(mods, "MODS", tmp_path / "Mods")
    monkeypatch.setattr(my_gifts, "GIFTS", tmp_path / "Gifts")
    return tmp_path


def test_a_mod_is_added_restyled_exported_and_removed(folders):
    assert mods.added() == [] and [m.id for m in mods.every()] == list(library.BUNDLED)
    added = mods.add(_mod())
    assert mods.get("night").id == "night" and mods.launch_name("night") == added.path and mods.launch_name("doom") == "doom"
    assert mods.restyle("night", "moon", "pink").manifest.color == "pink"
    out = mods.export("night", str(folders / "copy.pokemod"))
    assert package.read(out).manifest.icon == "moon"
    assert len(mods.added()) == 1 and mods.compare(package.read(out), mods.get("night")) == "reinstall"
    mods.remove("night")
    assert mods.added() == []
    with pytest.raises(ModError):
        mods.remove("doom")


def test_a_mod_cannot_take_the_id_of_one_that_comes_with_the_app():
    with pytest.raises(ModError):
        mods.add(_mod("doom"))


def test_a_broken_file_is_named_and_hides_nothing():
    mods.add(_mod())
    (mods.MODS / "bad.pokemod").write_bytes(b"nope")
    assert [m.id for m in mods.added()] == ["night"]
    ((path, why),) = mods.broken()
    assert path.name == "bad.pokemod" and why


def test_the_mods_that_come_with_the_app_have_their_pictures():
    for mod in library.bundled().values():
        assert len(mod.screenshots) == len(mod.manifest.screenshots)
        assert all(data.startswith(b"\x89PNG") for data in mod.screenshots)


@pytest.mark.parametrize("name, folder", [("kanto-night", "night"), ("pocket-nurse", "nurse"), ("quality-of-life", "qol"),
                                          ("nuzlocke", "nuzlocke"), ("randomizer", "randomizer"), ("survivors", "survivors")])
def test_a_bundled_package_is_its_example(name, folder):
    """Built again after a change: python -m pokeldn.frlg.mods.kit build examples/mods/FOLDER -o pokeldn/frlg/data/mods/ID.pokemod"""
    from pathlib import Path
    from pokeldn.frlg.mods import manifest
    source = Path(__file__).resolve().parents[1] / "examples" / "mods" / folder
    mod = library.bundled()[name]
    assert mod.manifest == manifest.parse((source / "mod.toml").read_bytes())
    for file in (mod.manifest.source, *mod.manifest.screenshots):
        assert mod.files[file] == (source / file).read_bytes()


@pytest.mark.parametrize("name", ["", ".", "..", "../x", "a/b"])
def test_a_project_is_a_folder_of_the_projects(name):
    with pytest.raises(ModError):
        mods.project(name)


@compiled
def test_a_project_builds_into_the_library():
    project = mods.new_project("Trail Snacks", "Me", "heart", "pink")
    assert [p.name for p in mods.projects()] == ["Trail Snacks"]
    assert mods.build_project(project.folder).id == "trail-snacks"
    assert mods.get("trail-snacks").manifest.icon == "heart"


def test_gifts_are_kept_renamed_and_deleted(folders):
    gift = gift_builder.module("frlg").compile(gift_builder.module("frlg").PRESET["celebi"].state)
    one, two = my_gifts.keep(gift, "Celebi"), my_gifts.keep(gift, "Celebi")
    assert {k.name for k in my_gifts.entries("frlg")} == {"Celebi", "Celebi 2"} and one.path != two.path
    assert my_gifts.entries("swsh") == []
    renamed = my_gifts.rename(two.path, "For a friend")
    assert {k.name for k in my_gifts.entries("frlg")} == {"Celebi", "For a friend"}
    my_gifts.delete(renamed)
    assert [k.name for k in my_gifts.entries("frlg")] == ["Celebi"]
    assert my_gifts.add(one.path, "frlg") == one        # one already there is not copied
    with pytest.raises((ValueError, KeyError)):
        my_gifts.add(one.path, "swsh")


def _stored(**value):
    return {"frlg-gift": {"values": {"--version": "leafgreen", "--gift-file": value}, "extra": {}}}


@pytest.mark.parametrize("value, tool, expected", [
    ({"mode": "preset", "preset": "doom-e1m1"}, "frlg-mods", {"mode": "mod", "mod": "doom"}),
    ({"mode": "preset", "preset": "speed-2"}, "frlg-mods", {"mode": "preset"}),
    ({"mode": "save", "save": {"action": "restore", "file": "a.sav"}}, "frlg-save", {"mode": "save"}),
])
def test_an_older_choice_moves_to_its_new_page(value, tool, expected):
    stored = _stored(**value)
    gift_builder.migrate(stored)
    moved = stored[tool]["values"]
    assert expected.items() <= moved["--gift-file"].items() and moved["--version"] == "leafgreen"
    assert "--gift-file" not in stored["frlg-gift"]["values"]


def test_a_gift_stays_where_it_was():
    stored = _stored(mode="preset", preset="celebi")
    gift_builder.migrate(stored)
    assert list(stored) == ["frlg-gift"] and stored["frlg-gift"]["values"]["--gift-file"]["preset"] == "celebi"


def test_every_preset_is_on_one_page_and_what_is_unreleased_on_none():
    pages = [p.key for tool in ("frlg-gift", "frlg-mods", "frlg-save") for p in gift_builder.presets(tool)]
    builder = gift_builder.module("frlg")
    assert sorted(pages) == sorted(p.key for p in builder.PRESETS)
    assert not set(library.BUNDLED) & {p.key for p in builder.UNRELEASED}


def _listing(**changes):
    entry = {"id": "night", "name": "Night", "version": "1.0", "download": "https://example.com/night.pokemod",
             "sha256": "0" * 64, "icon": "moon", "color": "purple", "size": 900}
    return json.dumps({"schema": 1, "name": "Mine", "plugins": [], "mods": [{**entry, **changes}]}).encode()


def test_a_listing_offers_mods():
    (mod,) = plugin_sources.parse("https://example.com/s.json", _listing()).mods
    assert (mod.id, mod.icon, mod.color, mod.size) == ("night", "moon", "purple", 900)
    (mod,) = plugin_sources.parse("https://example.com/s.json", _listing(icon="../x", color=["red"], size=-1)).mods
    assert mod.icon == "gamepad" and mod.color == "blue" and mod.size == 0


@pytest.mark.parametrize("changes", [{"id": "doom"}, {"id": "../x"}, {"download": "http://example.com/x"},
                                     {"download": "file:///etc/passwd"}, {"sha256": "0"}, {"version": "one"}])
def test_a_listed_mod_that_cannot_be_trusted_is_left_out(changes):
    assert plugin_sources.parse("https://example.com/s.json", _listing(**changes)).mods == []


def test_a_download_that_is_not_the_listed_file_is_refused(folders, monkeypatch):
    import io
    from pokeldn.app import update
    monkeypatch.setattr(update, "_open", lambda url: io.BytesIO(b"the file"))
    right = SimpleNamespace(id="night", download="https://example.com/x", sha256=hashlib.sha256(b"the file").hexdigest())
    assert plugin_sources.download_mod(right, folders / "in").read_bytes() == b"the file"
    with pytest.raises(OSError):
        plugin_sources.download_mod(SimpleNamespace(**{**vars(right), "sha256": "0" * 64}), folders / "in")


# The page

def _panel(settings=None):
    pytest.importorskip("flet")
    from gui.views import gifts as view_module
    from gui.views.sprites import SpritePool
    from pokeldn.app.catalog import GAMES
    from pokeldn.app.settings import Settings
    tool = next(tool for game in GAMES for tool in game.tools if tool.key == "frlg-mods")
    field = next(f for f in tool.fields if f.kind == "builder")
    settings = Settings()
    settings.sprites = False
    app = SimpleNamespace(settings=settings, picker=None, ui=lambda f: None, page=None)
    view = SimpleNamespace(tool=tool, values={}, extra={}, sprite_pool=SpritePool(app), app=app)
    view.set_value = lambda field, value, rebuild=False: view.values.__setitem__(field.key, value)
    return view_module.GiftBuilder(view, field)


def _words(control):
    found = [control.value] if isinstance(getattr(control, "value", None), str) else []
    for child in [*(getattr(control, "controls", None) or []), getattr(control, "content", None)]:
        if child is not None and not isinstance(child, str):
            found += _words(child)
    return found


def test_the_mods_page_lists_every_mod_and_shows_the_chosen_one():
    from gui.views.mods import ModsPanel
    import flet as ft
    mods.add(_mod())
    builder = _panel()
    builder.value.update(mode="mod", mod="gone")
    panel = ModsPanel(builder)
    words = _words(ft.Column(panel.cards(ft.Container())))
    assert {m.manifest.name for m in mods.every()} <= set(words)
    assert builder.value["mod"] == "doom"               # a mod that left gives way to the first
    panel.pick("night")
    assert builder.value["mod"] == "night" and mods.get("night").manifest.name in _words(panel.detail)


def test_a_strangers_mod_is_kept_only_once_the_player_agrees():
    from gui.views.mods import ModsPanel
    import flet as ft
    builder, shown = _panel(), []
    builder.app.page = SimpleNamespace(show_dialog=shown.append, pop_dialog=lambda: None)
    panel = ModsPanel(builder)
    panel.cards(ft.Container())
    panel.redraw = lambda: None
    panel.consent(_mod(), "night.pokemod")
    (dialog,) = shown
    assert _mod().manifest.name in " ".join(_words(dialog.content) + _words(dialog.title)) and mods.added() == []
    dialog.actions[-1].on_click(None)
    assert [m.id for m in mods.added()] == ["night"] and builder.value["mod"] == "night"


# The assistant

@pytest.fixture
def helper():
    pytest.importorskip("flet")
    from tests.test_mcp import assistant
    return assistant()[0]


@compiled
def test_an_assistant_makes_a_mod_from_nothing(helper):
    made = helper.create_mod("Trail Snacks", icon="heart", color="pink")
    from gui import assistant_ops as ops
    assert set(made["files"]) >= {"mod.toml", "mod.c"} and made["project"] == "trail-snacks"
    ops.write_mod_file("trail-snacks", "mod.c", made["files"]["mod.c"].replace("SOUND_SUCCESS", "SOUND_SUCESS"))
    from pokeldn.app import mcp
    with pytest.raises(mcp.ToolError, match="mod.c"):
        helper.build_mod("trail-snacks")
    ops.write_mod_file("trail-snacks", "mod.c", made["files"]["mod.c"])
    built = helper.build_mod("trail-snacks")
    assert built["chosen"] == "trail-snacks" and mods.get("trail-snacks")
    chosen = helper.app.settings.tool_values["frlg-mods"]["values"]["--gift-file"]
    assert (chosen["mode"], chosen["mod"]) == ("mod", "trail-snacks")
    assert "trail-snacks" in [m["id"] for m in ops.list_mods()["mods"]]
    assert ops.check_mod(mods.get("trail-snacks").path)["works"]


@pytest.mark.parametrize("file", ["../mod.c", "run.sh", "/tmp/x.c", ".hidden.c", "program.bin"])
def test_an_assistant_writes_only_a_projects_text_files(file):
    pytest.importorskip("flet")
    from gui import assistant_ops as ops
    from pokeldn.app import mcp
    mods.new_project("Trail Snacks")
    with pytest.raises(mcp.ToolError):
        ops.write_mod_file("trail-snacks", file, "x")


def test_an_assistant_never_reads_or_writes_through_a_link(tmp_path):
    pytest.importorskip("flet")
    from gui import assistant_ops as ops
    from pokeldn.app import mcp
    folder = mods.new_project("Trail Snacks").folder
    secret = tmp_path / "secret.md"
    secret.write_text("private")
    (folder / "notes.md").symlink_to(secret)
    assert "notes.md" not in ops.read_mod_project("trail-snacks")["files"]
    with pytest.raises(mcp.ToolError):
        ops.write_mod_file("trail-snacks", "notes.md", "x")
    assert secret.read_text() == "private"


def test_an_assistant_chooses_only_a_mod_there_is(helper):
    from pokeldn.app import mcp
    with pytest.raises(mcp.ToolError):
        helper.choose_mod("nothing")
    assert helper.choose_mod("linux")["chosen"] == "linux"


def test_a_small_mod_that_writes_to_the_save_chip_itself_is_named():
    from pokeldn.frlg.mods import resident
    assert not _mod().reaches_save
    code = bytes.fromhex("00487047") + (0x0E005555).to_bytes(4, "little")       # ldr r0, [pc]; bx lr
    assert _mod(program=resident.Program(code, 1)).reaches_save
