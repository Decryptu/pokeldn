"""Mods [docs/frlg_mods.md]: the file, the kit, the slots, the hook on a real cartridge's addresses, and the sessions."""

import dataclasses
import io
import pathlib
import shutil
import struct
import zipfile

import pytest

from pokeldn.frlg.gift import doom_transfer, rom_transfer
from pokeldn.frlg.mods import homebrew, kit, library, manifest, package, resident, transfer
from pokeldn.frlg.mods.manifest import ModError
from pokeldn.frlg.rom import buffer_script as bs, builds, native_script
from test_save_transfer import drive, session

ROOT = pathlib.Path(__file__).resolve().parents[1]
ROMS = ROOT / "scratchpad" / "frlg_languages"
emulated = pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
compiled = pytest.mark.skipif(bool(kit.ready()), reason="needs a C compiler for Arm and binutils")

TOML = """
schema = 1
id = "night"
name = "Night"
version = "1.2"
summary = "Kanto after dark"
icon = "moon"
color = "purple"
controls = [{ press = "R", does = "Day or night" }]

[program]
kind = "resident"
"""
# movs r0, #1; bx lr; then a word that points at it
PROGRAM = resident.Program(bytes.fromhex("01207047") + struct.pack("<I", resident.CODE_OFFSET), 1, 0, (4,))


def _mod(mod_id="night", program=PROGRAM, **changes):
    meta = dataclasses.replace(manifest.parse(TOML), id=mod_id, **changes)
    return package.build(meta, {"program.bin": program.dumps()})


def test_a_manifest_says_the_same_after_a_round_trip():
    m = manifest.parse(TOML)
    assert (m.id, m.icon, m.color, m.place, m.controls[0].press) == ("night", "moon", "purple", "person", "R")
    assert m.question == "Turn Night on?" and manifest.parse(manifest.dumps(m)) == m


@pytest.mark.parametrize("old, new, says", [
    ('icon = "moon"', 'icon = "nope"', "not in the library"), ('"purple"', '"#ff00ff"', "color is one of"),
    ('id = "night"', 'id = "../night"', "id takes"), ("schema = 1", "schema = 2", "newer pokeldn"),
    ('kind = "resident"', 'kind = "builtin"', "kind is one of"), ('name = "Night"', 'name = "' + "N" * 21 + '"', "at most 20"),
    ('kind = "resident"', 'kind = "resident"\nfile = "../x"', "plain file name"),
    ('summary = "Kanto after dark"', "", "summary is missing"),
    ('version = "1.2"', 'version = "1.2"\nhomepage = "javascript:x"', "https://")])
def test_a_manifest_that_is_wrong_says_what(old, new, says):
    with pytest.raises(ModError, match=says):
        manifest.parse(TOML.replace(old, new))


def test_the_icons_are_bundled_and_the_apps_own_mods_follow_the_rules():
    icons = {p.stem for p in (ROOT / "gui" / "assets" / "icons").glob("*.svg")}
    assert set(manifest.ICONS) <= icons and len(set(manifest.ICONS)) == len(manifest.ICONS)
    mods = library.bundled()
    assert list(mods) == list(library.BUNDLED) and all((m.manifest.controls or m.manifest.options) and library.minutes(m) for m in mods.values())
    assert [m.id for m in library.clashes(mods["kanto-3d"], mods.values())] == ["roaming-pokemon", "minecraft", "bad-apple"]
    assert [m.id for m in library.memory_clashes(mods["minecraft"], mods.values())] == list(library.PACKAGED)
    assert [m.id for m in library.memory_clashes(_mod(), mods.values())] == ["minecraft"]
    assert not library.memory_clashes(mods["roaming-pokemon"], mods.values())
    assert not library.clashes(mods["doom"], mods.values()) and not library.clashes(_mod(), mods.values())
    with pytest.raises(ModError):
        library.find("nothing")


def test_a_package_is_the_same_twice_and_reads_back(tmp_path):
    mod = _mod()
    path = package.write(tmp_path / "night.pokemod", mod)
    back = package.read(path)
    assert back.manifest == mod.manifest and back.program == mod.program and package.dumps(back) == package.dumps(mod)


def _zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize("data, says", [
    (b"not a zip", "not a mod file"), (_zip({"readme.txt": b""}), "no mod.toml"),
    (_zip({"mod.toml": TOML, "../program.bin": PROGRAM.dumps()}), "not a mod file|top of its package"),
    (_zip({"mod.toml": TOML, "a/program.bin": PROGRAM.dumps()}), "top of its package"),
    (_zip({"mod.toml": TOML}), "has no program.bin"), (_zip({"mod.toml": TOML, "program.bin": b"junk"}), "mod kit"),
    (_zip({"mod.toml": TOML, "program.bin": PROGRAM.dumps()[:-4]}), "cut short")])
def test_a_package_from_a_stranger_is_refused_with_a_reason(data, says):
    with pytest.raises(ModError, match=says):
        package.loads(data)


def test_a_program_cannot_point_outside_itself():
    with pytest.raises(ModError, match="outside"):
        resident.Program(bytes.fromhex("01207047") + struct.pack("<I", 0x08000000), 1, 0, (4,))
    with pytest.raises(ModError, match="functions"):
        resident.Program(bytes(8), 0x101)


def test_the_slots_are_blank_on_every_cartridge_and_meet_no_other_mod():
    end = resident.FIRST_BLOCK + resident.SLOTS * resident.SLOT_BLOCKS
    assert end <= min(first for first, _ in library.AREAS.values())
    assert resident.STATE + resident.SLOTS * resident.STATE_BYTES <= 0x0203FBAC
    found = sorted(ROMS.glob("*.gba"))
    if len(found) < 12:
        pytest.skip("needs the 12 cartridges")
    for rom in found:
        with open(rom, "rb") as image:
            image.seek(resident.FIRST_BLOCK * resident.BLOCK)
            assert set(image.read((end - resident.FIRST_BLOCK) * resident.BLOCK)) == {0xFF}, rom.name


def _header(mod_id, blocks=1):
    return resident.MAGIC + bytes(12) + struct.pack("<3I", resident.mod_word(mod_id), 0x80, blocks) + bytes(4)


def test_a_mod_keeps_its_slot_and_a_new_one_takes_the_first_free():
    blank = b"\xff" * 32
    held = [_header("a", 29), blank, _header("b"), *[blank] * 5]        # "a" fills two slots
    assert resident.choose_slot(held, "b") == (2, []) and resident.choose_slot(held, "c") == (3, [])
    assert resident.choose_slot([_header("a"), _header("b"), *[blank] * 6], "a", 2) == (2, [0])     # it grew: moved
    with pytest.raises(ModError, match="no room"):
        resident.choose_slot([_header(str(n)) for n in range(8)], "c")


@pytest.mark.parametrize("code", sorted(builds.BUILDS))
def test_an_image_is_the_slots_and_the_cartridges(code):
    build = builds.BUILDS[code]
    for slot in (0, 7):
        image, base = PROGRAM.image(slot, "night", build), resident.slot_base(slot)
        assert struct.unpack_from("<4sII", image) == (b"PKMD", base + resident.CODE_OFFSET | 1, 0)
        assert struct.unpack_from("<I", image, resident.CODE_OFFSET + 4)[0] == base + resident.CODE_OFFSET
        assert resident.read_slot(image).word == resident.mod_word("night")
    table = dict(resident.game_table(build))
    assert table["cartridge"].to_bytes(4, "little") == code.encode()
    assert all(value >> 24 in (2, 3, 8) for name, value in table.items() if name != "cartridge")


def test_struct_game_is_the_table_in_order():
    import re
    text = kit.data("pokeldn.h")
    body = text[text.index("struct Game {"):text.index("struct Slot {")]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    names = []
    for line in body.split("\n")[1:]:
        if found := re.search(r"\(\*+(?:const \*)?(\w+)\)[(\[]", line):
            names.append(found[1])
        elif ";" in line and "}" not in line:
            names += re.findall(r"(\w+)\s*(?=[,;])", line)
    table = [name for name, _ in resident.game_table(builds.BUILDS["BPRE"])]
    assert ["gmain" if name == "main" else name for name in names] == table


def _session(mod, rom, place=None, code=b"BPRF"):
    server = transfer.server(mod)
    server.place = place
    host, client = session(server, b"\xff" * 0x20000, code)
    client.rom_stubs = {bs.ROM_BASE: rom}
    drive(host, client, ticks=500_000)
    after = bytes(client.machine.uc.mem_read(bs.ROM_BASE, len(rom))) if client.machine else rom
    return server, after, client


@emulated
def test_mods_go_beside_each_other_and_an_update_takes_the_place_of_the_old():
    rom = b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK)
    newer = resident.Program(bytes.fromhex("02207047") + struct.pack("<I", resident.CODE_OFFSET), 1, 0, (4,))
    for mod, slot, written in ((_mod(), 0, 2), (_mod(), 0, 0), (_mod("rain"), 1, 1), (_mod(program=newer), 0, 2)):
        server, rom, client = _session(mod, rom)
        assert (server.outcome, server.slot, server.written) == ("ready", slot, written)
        assert len(client.activation_scripts) == 1
        image = resident.Program.loads(mod.program).image(slot, mod.id, server.build)
        assert rom[resident.slot_base(slot) - 0x08000000:][:len(image)] == image
    assert resident.read_slot(rom[resident.slot_base(1) - 0x08000000:][:32]).word == resident.mod_word("rain")


@emulated
@pytest.mark.parametrize("rom", [False, True])
def test_the_host_of_a_mod_goes_on_the_air_and_keeps_the_mods_options_apart_from_its_own(rom):
    from pokeldn.frlg.config import LdnConfig, MysteryGiftRunConfig
    from pokeldn.frlg.gift import host_mg_app
    config, on_air = MysteryGiftRunConfig(ldn=LdnConfig(phy="phy7", keys_path=__file__)), {}
    kwargs = {"transport_factory": lambda **asked: on_air.update(asked), "log": lambda *_: None}
    if rom:
        meta = dataclasses.replace(manifest.parse(TOML.replace('"resident"', '"rom"')), id="pong")
        app = host_mg_app.RomModHostApplication(config, mod=package.build(meta, {"program.gba": _rom()}), **kwargs)
    else:
        app = host_mg_app.ModHostApplication(config, mod=library.find("survivors"), options={"rewards": 0}, **kwargs)
    app._log_identity(app._build_components())
    assert on_air["channel"] == config.role.channel and on_air["scene_id"] == config.role.scene_id
    if not rom:
        assert app.session.activity.server.options[-1] == 0


def test_a_mod_for_another_cartridge_writes_nothing():
    rom = b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK)
    server, after, _ = _session(_mod(cartridges=("BPRE",)), rom)
    assert server.outcome == "refused" and after == rom


@emulated
@pytest.mark.parametrize("code", sorted(builds.BUILDS))
def test_the_hook_runs_every_mod_that_is_on_after_the_handler_it_found(code):
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc, arm_const as a

    build, uc = builds.BUILDS[code], Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x04000000, 0x1000), (0x08000000, 0x1000000)):
        uc.mem_map(base, size)
    word = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]
    for slot, mod_id in ((0, "night"), (3, "rain")):
        uc.mem_write(resident.slot_base(slot), PROGRAM.image(slot, mod_id, build))
    other = 0x03002B00                                          # another hook, already there
    uc.mem_write(other, bytes.fromhex("7047"))
    uc.mem_write(build.intr_vblank, struct.pack("<I", other | 1))
    answer = build.callable_function("VarGet") & ~1
    ran = []
    watched = {other: "other", **{resident.slot_base(s) + resident.CODE_OFFSET: s for s in (0, 3)}}
    uc.hook_add(UC_HOOK_CODE, lambda _, at, *__: ran.append(watched[at]) if at in watched else None)

    def call(at):
        ran.clear()
        uc.reg_write(a.UC_ARM_REG_SP, 0x03007E00)
        uc.reg_write(a.UC_ARM_REG_LR, 0x02030001)
        uc.emu_start(at | 1, 0x02030000, count=100_000)
        return list(ran)

    def talk(slot, yes):
        uc.mem_write(answer, bytes([yes]) + bytes.fromhex("207047"))     # movs r0, #yes; bx lr
        uc.ctl_remove_cache(answer, answer + 4)
        call(resident.talk_address(slot))

    talk(0, 1)
    assert word(build.intr_vblank) == resident.HOOK_DEST + resident.STUBS["mod-hook"][2]["hook"] | 1
    vblank = lambda: call(word(build.intr_vblank))
    assert vblank() == ["other", 0, 3]
    assert word(resident.STATE) == resident.mod_word("night") and word(resident.STATE + 3 * 0x80) == resident.mod_word("rain")
    talk(0, 0)
    assert vblank() == ["other", 3]
    talk(0, 1)
    assert vblank() == ["other", 0, 3]
    uc.mem_write(build.intr_check, b"\1\0")                     # the main loop is still at work: only the game's
    assert vblank() == ["other"]
    uc.mem_write(build.intr_check, b"\0\0")
    uc.mem_write(build.intr_vblank, struct.pack("<I", build.vblank_intr | 1))     # a soft reset
    uc.mem_write(build.vblank_intr & ~1, bytes.fromhex("7047"))
    uc.mem_write(0x02000000, bytes(0x40000))
    talk(3, 1)
    assert vblank() == [0, 3]


# ROMs

def _rom(body=b"", size=0x2000):
    head = bytearray(0xC0)
    head[3], head[0xB2] = 0xEA, 0x96
    return (bytes(head) + body).ljust(size, b"\1")


def test_a_rom_that_would_write_over_the_save_is_refused():
    homebrew.check(_rom())
    doom = doom_transfer.bundled_doom()
    untagged = lambda rom: rom.replace(b"SRAM_V110", bytes(9))
    assert homebrew.save_access(untagged(doom)) is not None
    assert homebrew.save_access(untagged(doom_transfer.without_save_access(doom))) is None
    for body in (b"SRAM_V113", bytes.fromhex("e0231b05"), struct.pack("<I", 0xE3A0340E),
                 bytes.fromhex("00487047") + struct.pack("<I", 0x0E000000)):
        with pytest.raises(ModError, match="save"):
            homebrew.check(_rom(body))
    with pytest.raises(ModError, match="not a GBA ROM"):
        homebrew.check(b"\0" * 0x1000)
    with pytest.raises(ModError, match="at most"):
        homebrew.check(_rom(size=homebrew.MOST_BLOCKS * 0x1000 + 1))


def test_a_rom_mod_starts_only_its_own_rom():
    meta = dataclasses.replace(manifest.parse(TOML.replace('"resident"', '"rom"')), id="pong")
    mod = package.build(meta, {"program.gba": _rom()})
    server = transfer.server(mod)
    assert server.FIRST_BLOCK == homebrew.END_BLOCK - 3 and library.area(mod) == (server.FIRST_BLOCK, homebrew.END_BLOCK)
    launcher = server.blocks[0][homebrew.LAUNCHER_AT:]
    assert struct.unpack_from("<3I", launcher, 4) == (resident.mod_word("pong"), server.FIRST_BLOCK + 1, 2)
    word = native_script.stage(resident.mod_word("pong").to_bytes(4, "little"), native_script.SCRATCH + 20)
    assert word in server.field_script() and server.mom_script()
    assert [m.id for m in library.clashes(mod, library.bundled().values())] == ["doom"]


# The kit

def test_text_becomes_the_games_letters_and_comments_stay():
    source = 'x = _("Hi\\n" "A"); // _("no")\n/* _("no") */ y = "_";'
    out = kit.with_text(source)
    assert "{194,221,254,187,255}" in out and out.count('_("no")') == 2 and out.count("\n") == source.count("\n")
    with pytest.raises(ModError, match="Line 2: the game has no letter"):
        kit.with_text('\n_("\u4e2d")')


@compiled
def test_a_new_mod_builds_and_moves_anywhere(tmp_path):
    kit.new(tmp_path / "nurse", name="Pocket Nurse", icon="heart", color="pink")
    mod = kit.build(tmp_path / "nurse")
    program = resident.Program.loads(mod.program)
    assert mod.id == "pocket-nurse" and program.relocations and not program.talk
    assert package.loads(package.dumps(mod)).files["mod.c"]
    with pytest.raises(ModError, match="not empty"):
        kit.new(tmp_path / "nurse", name="Again")


@compiled
@pytest.mark.parametrize("source, says", [
    ('#include "pokeldn.h"\nvoid mod_frame(void) { nope(); }', "mod.c:2"),
    ('#include "pokeldn.h"\nint n;\nvoid mod_frame(void) { n++; }', "STATE"),
    ('#include "pokeldn.h"\nstruct Big { u8 b[200]; };\nvoid mod_frame(void) { STATE(struct Big)->b[0] = 1; }', "past the mod's memory"),
    ('#include "pokeldn.h"\nvoid mod_talk(u32 yes) {}', "mod_frame")])
def test_a_mistake_in_the_source_is_named(source, says):
    with pytest.raises(ModError, match=says):
        kit.compile_mod(source)


@compiled
def test_what_the_compiler_calls_is_in_the_runtime():
    program = kit.compile_mod('#include "pokeldn.h"\nstruct S { s32 a, b; u8 more[60]; };\n'
                              "void mod_frame(void) { struct S *s = STATE(struct S); s->a = s->a / (s->b | 1) + s->a % 7;\n"
                              " struct S t = *s; t.b = (u32)s->b / 10; for (u32 i = 0; i < 60; i++) t.more[i] = 0; *s = t; }\n"
                              "void mod_talk(u32 yes) { game->sound(yes); }")
    assert program.talk


@pytest.mark.skipif(bool(kit.ready()) or not shutil.which("mgba") or not (ROMS / "FireRed_f.gba").is_file(),
                    reason="needs the kit's tools, mGBA and a cartridge")
def test_the_title_screen_goes_on_with_a_mod_running(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "tools" / "frlg"))
    try:
        import mgba_run
    finally:
        sys.path.pop(0)
    build = builds.BUILDS["BPRF"]
    program = kit.compile_mod('#include "pokeldn.h"\nvoid mod_frame(void) { ++*STATE(u32); }')
    gba = mgba_run.Gba(ROMS / "FireRed_f.gba")
    gba.run(300)
    gba.write(resident.slot_base(2), program.image(2, "count", build))
    gba.write(resident.HOOK_DEST, resident.hook(build))
    gba.write(build.intr_vblank, struct.pack("<I", resident.HOOK_DEST + resident.STUBS["mod-hook"][2]["hook"] | 1))
    before = gba.rgb()
    gba.run(600)
    counted = gba.u32(resident.STATE + 2 * 0x80 + 28)
    assert 400 < counted <= 600 and gba.rgb() != before


OPTIONS = """
[[options]]
key = "rate"
label = "EXP rate"
values = ["x0.5", "x1", "x2"]
default = "x1"
group = "Battle"

[[options]]
key = "run"
label = "Run indoors"
default = true

[[options]]
key = "seed"
label = "Seed"
min = 0
max = 9999
"""


def _with_options(text=OPTIONS):
    return manifest.parse(manifest.dumps(_mod().manifest) + text)


def test_options_say_the_same_after_a_round_trip_and_read_what_people_type():
    meta = _with_options()
    assert manifest.parse(manifest.dumps(meta)) == meta
    assert [o.kind for o in meta.options] == ["choice", "switch", "number"]
    assert manifest.choose(meta.options, {}) == (1, 1, 0)
    assert manifest.choose(meta.options, manifest.options_of("rate=x2, run=off,seed=512")) == (2, 0, 512)
    for bad, says in (({"rate": "x9"}, "takes x0.5"), ({"seed": 10000}, "0 to 9999"), ({"run": 2}, "on or off"), ({"no": 1}, "no option")):
        with pytest.raises(ModError, match=says):
            manifest.choose(meta.options, bad)


@pytest.mark.parametrize("old, new, says", [
    ('key = "run"', 'key = "rate"', "same key"), ('default = "x1"', 'default = "x3"', "default of rate"),
    ('values = ["x0.5", "x1", "x2"]', 'values = ["x1", "x1"]', "are the same"), ("max = 9999", "max = 70000", "from 0 to 65535"),
    ('key = "seed"', 'key = "Seed"', "lowercase")])
def test_an_option_that_is_wrong_says_what(old, new, says):
    with pytest.raises(ModError, match=says):
        _with_options(OPTIONS.replace(old, new))


def test_a_mod_reads_its_options_where_the_slot_has_them():
    if kit.ready():
        pytest.skip(kit.ready())
    meta = _with_options()
    program = kit.compile_mod('#include "pokeldn.h"\nvoid mod_frame(void) { STATE(struct { u32 a; })->a = option(seed) + option(run); }\n',
                              options=meta.options)
    image = program.image(1, "night", builds.BUILDS["BPRE"], (2, 1, 512))
    assert struct.unpack_from("<3H", image, resident.OPTIONS_OFFSET) == (2, 1, 512)
    assert struct.unpack_from("<I", image, resident.OFF_OFFSET)[0] == 0 and len(image) == resident.CODE_OFFSET + len(program.code)
    with pytest.raises(ModError, match="does not compile"):
        kit.compile_mod('#include "pokeldn.h"\nvoid mod_frame(void) { option(nothing); }\n', options=meta.options)
