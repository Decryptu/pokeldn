"""Save backup and restore, whole stack: our Mystery Gift host against the scripted console, whose save
chip and memory persist through the session and whose payloads run under unicorn
[docs/frlg_gift.md, Save backup and restore]."""

import dataclasses
import pathlib
import random

import pytest

from pokeldn.frlg.gift import host_mystery_gift, mg_client, mg_script, save_transfer
from pokeldn.frlg.link import linkplayer
from pokeldn.frlg.rom import buffer_script, builds
from pokeldn.frlg.save import sav
from pokeldn.frlg.save.save_inject import sector_checksum
from pokeldn.frlg.text import charmap
from pokeldn.gba import rfu
from pokeldn.rse import constants as rse_constants

pytestmark = pytest.mark.skipif(not buffer_script.emulation_available(), reason="needs unicorn")

ROMS = pathlib.Path("scratchpad/frlg_languages")


def synthetic_save(counter, *, seed, name="ASH", layout="latin"):
    """Both slots whole, the newer at `counter`; data with runs and noise, as a real save has."""
    rng = random.Random(seed)
    image = bytearray(b"\xff" * sav.SAVE_SIZE)
    for slot, count in ((counter % 2, counter), (1 - counter % 2, counter - 1)):
        rotate = rng.randrange(14)
        for position in range(14):
            ident = (position + 14 - rotate) % 14
            sizes = {"emerald": sav.EMERALD_CHUNK_SIZES, "rs": sav.RS_CHUNK_SIZES}.get(layout) or sav.CHUNK_SIZES[layout]
            size = sizes[ident]
            data = bytearray(rng.choice((0, 0xFF)) for _ in range(size))
            for _ in range(40):
                at = rng.randrange(size - 64)
                data[at:at + 64] = rng.randbytes(64)
            if ident == 0:
                data[0:8] = charmap.encode(name).ljust(8, b"\xff")
                data[0x0A:0x0E] = (0xBEEF1234 + seed).to_bytes(4, "little")
            if ident == 1:      # one of the player's own Pokemon: its OT ID and language are in the clear
                data[0x34] = 1
                data[0x38:0x3C] = rng.randbytes(4)
                data[0x3C:0x40] = (0xBEEF1234 + seed).to_bytes(4, "little")
                data[0x38 + 0x12] = 1 if layout == "japanese" else 2
            raw = bytearray(4096)
            raw[:size] = data
            raw[0xFF4:0xFF6] = ident.to_bytes(2, "little")
            raw[0xFF6:0xFF8] = sector_checksum(raw, size).to_bytes(2, "little")
            raw[0xFF8:0xFFC] = (0x08012025).to_bytes(4, "little")
            raw[0xFFC:0x1000] = count.to_bytes(4, "little")
            n = slot * 14 + position
            image[n * 4096:(n + 1) * 4096] = raw
    for n in sav.EXTRA_SECTORS:
        image[n * 4096:n * 4096 + 512] = rng.randbytes(512)
    return bytes(image)


def session(server, flash, game_code=b"BPRF"):
    host = host_mystery_gift.HostMysteryGiftEngine(
        server=server, link_player=linkplayer.LinkPlayer(name="EMU", version=linkplayer.VERSION_FIRE_RED),
        timing=host_mystery_gift.MysteryGiftTiming(client_ready_idle_frames=10))
    client = mg_client.MysteryGiftClientEngine(
        linkplayer.LinkPlayer(name="POKELDN", version=linkplayer.VERSION_FIRE_RED),
        version="firered", game_code=game_code, flash=flash)
    return host, client


def drive(host, client, ticks=400_000, stop=lambda: False):
    """-> True when the link closed, False when `stop()` cut it first."""
    slot, child = rfu.SlotBuilder(), rfu.idle_slot()
    for t in range(ticks):
        if stop():
            return False
        table = rfu.pack_recv_cmds([rfu.serialize(host.tick()), child])
        record = {"type": "T", "ts": t, "slot_len": 73, "llsf_state": 4,
                  "slots": [(m, table[m * 14:(m + 1) * 14]) for m in range(2)], "payload": table}
        record["positional"] = record["slots"]
        client.feed_in_frame(record)
        child = slot.build(client.tick() or [0] * 7)
        host.feed_child_slot(child)
        if host.disconnect_requested:
            host.mark_disconnect_sent()
            return True
    raise AssertionError(f"flow did not finish: host={host.state} client={client.status()}")


def loaded_blocks(image):
    summary = sav.describe(image)
    return summary.newest.counter, [sav.block(image, ident, summary) for ident in range(14)]


@pytest.mark.parametrize("game_code", [code.encode() for code in sorted(builds.BUILDS)])
def test_a_backup_returns_the_chip_byte_for_byte_and_the_console_saves_nothing(game_code):
    chip = synthetic_save(51, seed=1, layout="japanese" if game_code.endswith(b"J") else "latin")
    server = save_transfer.SaveBackupServer()
    host, client = session(server, chip, game_code)
    assert drive(host, client)
    assert server.save == chip and server.outcome == "backed-up"
    assert client.result == mg_script.CLI_MSG_BUFFER_FAILURE      # the exit that does not save
    assert client.flash == chip


def test_a_backup_the_link_cut_goes_on_from_where_it_stopped(tmp_path):
    chip = synthetic_save(9, seed=2)
    seen = []
    first = save_transfer.SaveBackupServer(resume_dir=str(tmp_path), progress=lambda d, n: seen.append(d))
    host, client = session(first, chip)
    assert not drive(host, client, stop=lambda: bool(seen) and seen[-1] > 40_000)
    kept = seen[-1]
    assert first.save is None

    starts = []
    second = save_transfer.SaveBackupServer(resume_dir=str(tmp_path), progress=lambda d, n: starts.append(d))
    host, client = session(second, chip)
    assert drive(host, client)
    assert starts[0] == kept
    assert second.save == chip
    assert not list(tmp_path.glob("*.partial"))


def test_a_restore_puts_the_file_on_the_chip_and_the_game_loads_it():
    chip, wanted = synthetic_save(205, seed=3), synthetic_save(1377, seed=4, name="MISTY")
    server = save_transfer.SaveRestoreServer(wanted)
    host, client = session(server, chip)
    assert drive(host, client)
    assert server.outcome == "restored"
    assert client.result == mg_script.CLI_MSG_BUFFER_SUCCESS       # the console saves what it loaded
    after = client.flash
    counter, blocks = loaded_blocks(after)
    assert counter == 206 and blocks == loaded_blocks(wanted)[1]
    assert client.machine.loads == [(1, 206)]
    assert all(sav.sector(after, n) == sav.sector(wanted, n) for n in sav.EXTRA_SECTORS)
    assert sav.trainer(after)["name"] == "MISTY"
    # The console's own copy stays whole in the other slot until the game's save replaces it.
    old = sav.describe(chip).newest
    assert sav.slot(after, old.index).sound and sav.slot(after, old.index).counter == 205


def test_an_emerald_save_goes_on_the_chip_unloaded_and_the_console_keeps_its_own():
    assert sav.EMERALD_CHUNK_SIZES == rse_constants.CHUNK_SIZES
    chip, wanted = synthetic_save(205, seed=3), synthetic_save(1377, seed=4, name="MAY", layout="emerald")
    assert not sav.describe(wanted).sound                       # the plain restore refuses it
    server = save_transfer.SaveRestoreServer(wanted, emerald=True)
    host, client = session(server, chip, b"BPRE")
    assert drive(host, client)
    assert server.outcome == "written" and client.machine.loads == []
    after = client.flash
    first = sav.emerald_first(after)
    source = sav.emerald_first(wanted)
    assert all(sav.sector(after, first + i)[:0xFF4] == sav.sector(wanted, source + i)[:0xFF4] for i in range(14))
    assert sav.footer(after, first)[3] == 206
    old = sav.describe(chip).newest                             # FireRed's copy still loads in FireRed
    assert sav.describe(after).newest.index == old.index and sav.describe(after).newest.counter == 205


def test_a_second_emerald_save_replaces_the_emerald_copy_and_keeps_the_firered_one():
    """The chip's newest copy is Emerald's own; chip_newest alone would aim at FireRed's slot."""
    first_save, wanted = synthetic_save(900, seed=15, name="MAY", layout="emerald"), synthetic_save(50, seed=16, layout="emerald")
    chip = bytearray(synthetic_save(205, seed=3))
    emerald_slot = 1 - sav.describe(chip).newest.index
    start = emerald_slot * 14 * sav.SECTOR_SIZE
    other = sav.emerald_first(first_save) * sav.SECTOR_SIZE
    chip[start:start + 14 * sav.SECTOR_SIZE] = first_save[other:other + 14 * sav.SECTOR_SIZE]
    assert sav.chip_newest(b"".join(sav.sector(chip, n)[0xFF4:] for n in range(28)))[1] == 900
    server = save_transfer.SaveRestoreServer(wanted, emerald=True)
    host, client = session(server, bytes(chip), b"BPRE")
    assert drive(host, client)
    assert server.outcome == "written"
    after = client.flash
    assert sav.describe(after).newest.counter == 205
    assert sav.emerald_first(after) == emerald_slot * 14 and sav.footer(after, emerald_slot * 14)[3] == 206


# The emulated console's memory layout: FireRed's, with gSaveCounter where Emerald keeps it.
EMERALD_BUILD = dataclasses.replace(builds.BUILDS["BPRE"], save_counter=rse_constants.SWITCH_EMERALD.save_counter)


def emerald_session(server, flash, counter, software_version=0x0A):
    """The console runs the Emerald Switch build, its gSaveCounter at `counter`."""
    host, _ = session(server, flash)
    return host, mg_client.MysteryGiftClientEngine(
        linkplayer.LinkPlayer(name="MAY", version=linkplayer.VERSION_EMERALD), game_code=b"BPEE", flash=flash,
        software_version=software_version, build=EMERALD_BUILD,
        rom_stubs={EMERALD_BUILD.save_counter: counter.to_bytes(4, "little")})


def with_emerald_copy(chip, slot, counter):
    """`chip` with a whole Emerald copy in `slot` at `counter`."""
    chip, emerald = bytearray(chip), synthetic_save(counter, seed=21, name="MAY", layout="emerald")
    source = sav.emerald_first(emerald) * sav.SECTOR_SIZE
    chip[slot * 14 * 4096:(slot + 1) * 14 * 4096] = emerald[source:source + 14 * 4096]
    for n in range(slot * 14, (slot + 1) * 14):
        chip[n * 4096 + 0xFFC:(n + 1) * 4096] = counter.to_bytes(4, "little")
    return bytes(chip)


@pytest.mark.parametrize("both_slots, firered, emerald", [
    (False, 205, 206),          # FireRed's copy still on the chip, Emerald's the newest
    (False, 205, 204),          # FireRed's the newest: Emerald's copy still stays
    (True, 0, 206),             # Emerald saved over FireRed's copy: FireRed offers NEW GAME only
])
def test_a_firered_save_goes_back_from_emerald_and_the_chip_is_stored(both_slots, firered, emerald):
    wanted = synthetic_save(1377, seed=4, name="MISTY")
    slot = emerald % 2
    if both_slots:
        chip = with_emerald_copy(with_emerald_copy(b"\xff" * sav.SAVE_SIZE, slot, emerald), 1 - slot, emerald - 1)
        assert not sav.describe(chip).sound
    else:
        chip = with_emerald_copy(synthetic_save(firered, seed=3), slot, emerald)
        assert sav.describe(chip).newest.counter == firered
    server = save_transfer.SaveRestoreServer(wanted, under_emerald=True)
    host, client = emerald_session(server, chip, emerald)
    assert drive(host, client)
    assert server.outcome == "put-back" and client.machine.loads == []
    assert client.result == mg_script.CLI_MSG_BUFFER_FAILURE           # Emerald saves nothing after it
    after = client.machine.stored                                      # what the next launch reads
    assert after == client.flash
    assert loaded_blocks(after)[1] == loaded_blocks(wanted)[1] and sav.trainer(after)["name"] == "MISTY"
    kept = slice(slot * 14 * 4096, (slot + 1) * 14 * 4096)
    assert after[kept] == chip[kept] and sav.emerald_first(after) == slot * 14


def test_a_restore_under_emerald_cut_short_stores_nothing():
    chip = with_emerald_copy(synthetic_save(205, seed=3), 0, 206)
    reports = []
    server = save_transfer.SaveRestoreServer(synthetic_save(1377, seed=4), under_emerald=True,
                                             progress=lambda d, n: reports.append(d))
    host, client = emerald_session(server, chip, 206)
    assert not drive(host, client, stop=lambda: bool(reports) and reports[-1] >= 8)
    assert client.machine.stored is None


def test_a_backup_runs_under_emerald_too():
    chip = with_emerald_copy(synthetic_save(205, seed=3), 0, 206)
    server = save_transfer.SaveBackupServer(under_emerald=True)
    host, client = emerald_session(server, chip, 206)
    assert drive(host, client)
    assert server.save == chip and client.flash == chip and client.machine.stored is None


@pytest.mark.parametrize("under_emerald, game", [(True, "firered"), (False, "emerald"), (True, "another emerald")])
def test_a_save_session_for_the_other_game_touches_nothing(under_emerald, game):
    chip = synthetic_save(205, seed=3)
    server = save_transfer.SaveRestoreServer(synthetic_save(8, seed=8), under_emerald=under_emerald)
    host, client = (session(server, chip, b"BPRE") if game == "firered"
                    else emerald_session(server, chip, 206, 0x0A if game == "emerald" else 0))
    assert drive(host, client)
    assert server.outcome == "refused" and client.buffer_scripts == [] and client.flash == chip


@pytest.mark.parametrize("code", ["BPRE", "BPGE", "BPRF", "BPGF", "BPRD", "BPGD", "BPRI", "BPGI", "BPRS", "BPGS"])
def test_the_emerald_addresses_are_the_ones_in_each_switch_build(code):
    """GetRfuSendQueueLength's literals, and gSaveCounter from the linker's map."""
    rom = pathlib.Path.home() / "pokeemerald_switch" / f"pokeemerald_switch_{code}.gba"
    if not rom.exists():
        pytest.skip(f"{rom} is not on this machine")
    build, data = rse_constants.SWITCH_EMERALD, rom.read_bytes()
    reader = bytes.fromhex("024803494018007870470000")
    assert data[0xAC:0xB0] == build.game_code.encode() and data[0xBC] == build.software_version
    assert data.count(reader + (build.rfu_send_queue - 0xC1A).to_bytes(4, "little") + (0xC1A).to_bytes(4, "little")) == 1
    [line] = [text for text in rom.with_suffix(".map").read_text().splitlines() if " gSaveCounter = ." in text]
    assert int(line.split()[0], 16) == build.save_counter


def test_a_firered_copy_is_never_taken_for_the_emerald_save_in_a_console_backup():
    chip = bytearray(synthetic_save(205, seed=3))
    emerald = synthetic_save(100, seed=4, name="MAY", layout="emerald")
    newest = sav.describe(chip).newest.index
    start, source = (1 - newest) * 14 * sav.SECTOR_SIZE, sav.emerald_first(emerald) * sav.SECTOR_SIZE
    chip[start:start + 14 * sav.SECTOR_SIZE] = emerald[source:source + 14 * sav.SECTOR_SIZE]
    assert sav.emerald_first(chip) == (1 - newest) * 14
    with pytest.raises(sav.SaveError):
        sav.emerald_first(synthetic_save(205, seed=3))


def test_a_firered_copy_is_never_taken_for_the_rs_save_and_restored_rs_keeps_firered():
    chip = synthetic_save(205, seed=3)
    rs = synthetic_save(100, seed=4, name="BRENDAN", layout="rs")
    assert sav.rs_first(rs) == 0
    with pytest.raises(sav.SaveError):
        sav.rs_first(chip)
    server = save_transfer.SaveRestoreServer(rs, rs=True)
    host, client = session(server, chip, b"BPRE")
    assert drive(host, client)
    assert server.outcome == "written"
    assert client.machine.loads == []
    # FireRed still loads its own slot (counter 205) because the written R/S slot carries RS_SENTINEL at 0xF20.
    summary = sav.describe(client.flash)
    assert summary.sound and summary.newest.counter == 205
    # And Ruby/Sapphire finds its written copy in the other slot (counter 206).
    assert sav.rs_first(client.flash) == (1 - summary.newest.index) * 14
    # A second restore from a console holding both games picks the R/S copy, never FireRed's.
    assert sav.rs_first(client.flash) != summary.newest.first


def test_a_file_with_no_whole_rs_copy_is_refused_with_nothing_written():
    chip = synthetic_save(205, seed=3)
    broken = bytearray(synthetic_save(8, seed=8, layout="rs"))
    for index in range(2):
        broken[index * 14 * sav.SECTOR_SIZE] ^= 1
    server = save_transfer.SaveRestoreServer(bytes(broken), rs=True)
    host, client = session(server, chip, b"BPRE")
    assert drive(host, client)
    assert server.outcome == "refused" and client.flash == chip


def test_a_file_with_no_whole_emerald_copy_is_refused_with_nothing_written():
    chip = synthetic_save(205, seed=3)
    broken = bytearray(synthetic_save(8, seed=8, layout="emerald"))
    for index in range(2):
        broken[index * 14 * sav.SECTOR_SIZE] ^= 1
    server = save_transfer.SaveRestoreServer(bytes(broken), emerald=True)
    host, client = session(server, chip, b"BPRE")
    assert drive(host, client)
    assert server.outcome == "refused" and client.flash == chip


def test_a_restore_cut_short_leaves_the_console_loading_its_own_save():
    chip, wanted = synthetic_save(205, seed=5), synthetic_save(1377, seed=6)
    reports = []
    server = save_transfer.SaveRestoreServer(wanted, progress=lambda d, n: reports.append(d))
    host, client = session(server, chip)
    assert not drive(host, client, stop=lambda: bool(reports) and reports[-1] >= 8)
    assert loaded_blocks(client.flash) == loaded_blocks(chip)


def test_a_sector_that_fails_in_a_batch_keeps_the_new_id_0_off_the_chip(monkeypatch):
    """A batch reports once; the new id 0 is held back until the rest of its slot read back whole."""
    chip, wanted = synthetic_save(205, seed=13), synthetic_save(1377, seed=14)
    target = 1 - sav.describe(chip).newest.index
    plan = sav.sectors_to_write(wanted, b"".join(sav.sector(chip, n)[0xFF4:] for n in range(28)))
    bad = next(n for n, raw in plan if raw[0xFF4] != 0 and n // 14 == target)
    real = buffer_script._Machine._on_swi

    def unreliable(machine, uc, intno, user_data=None):
        real(machine, uc, intno, user_data)
        if machine.flash_writes and machine.flash_writes[-1][1] == bad:
            machine.flash[bad * 4096] ^= 0xFF
    monkeypatch.setattr(buffer_script._Machine, "_on_swi", unreliable)
    server = save_transfer.SaveRestoreServer(wanted)
    host, client = session(server, chip)
    assert drive(host, client)
    assert server.outcome == "not-restored" and server.failed == 1 << bad
    assert client.machine.loads == []
    footers = [sav.sector(client.flash, n)[0xFF4:] for n in range(target * 14, target * 14 + 14)]
    assert [f for f in footers if f[:2] == bytes(2) and f[4:8] == (0x08012025).to_bytes(4, "little")] == []
    assert loaded_blocks(client.flash) == loaded_blocks(chip)


@pytest.mark.parametrize("game_code, layout", [(b"BPRF", "japanese"), (b"BPRJ", "latin")])
def test_a_save_of_the_other_layout_is_refused_with_nothing_written(game_code, layout):
    chip = synthetic_save(7, seed=7, layout="japanese" if layout == "latin" else "latin")
    server = save_transfer.SaveRestoreServer(synthetic_save(8, seed=8, layout=layout))
    host, client = session(server, chip, game_code)
    assert drive(host, client)
    assert server.outcome == "refused" and client.buffer_scripts == []
    assert client.flash == chip
    assert client.result == mg_script.CLI_MSG_BUFFER_FAILURE


@pytest.mark.parametrize("code", sorted(builds.BUILDS))
def test_the_save_addresses_are_the_functions_on_each_cartridge(code):
    """LoadGameSave opens `push {r4-r6,lr}; lsls r0,#24` and pools gDecompressionBuffer; the queue count
    is read by `ldr r0,=gRfu; ldr r1,=0x8D2; adds; ldrb` [decomp:src/save.c:803, link_rfu_2.c:3131]."""
    build = builds.BUILDS[code]
    names = {"E": "e", "F": "f", "D": "d", "I": "i", "S": "s", "J": "j"}
    path = ROMS / f"{'FireRed' if build.version == 'firered' else 'LeafGreen'}_{names[code[3]]}.gba"
    if not path.exists():
        pytest.skip(f"{path} is not on this machine")
    rom = path.read_bytes()
    at = build.load_game_save - 0x08000000
    assert rom[at:at + 4] == bytes.fromhex("70b50006")
    assert (0x0201C000).to_bytes(4, "little") in rom[at:at + 0x90]
    rfu_base = (build.rfu_send_queue - 0x8D2).to_bytes(4, "little")
    reader = bytes.fromhex("024803494018007870470000") + rfu_base + (0x8D2).to_bytes(4, "little")
    assert rom.count(reader) == 1


@pytest.mark.parametrize("code", sorted(builds.BUILDS))
def test_the_backup_runs_through_each_cartridges_own_client_and_waits_on_its_send_queue(code):
    """Every pass through the retail image's Client_RunBufferScript [mystery_gift_client.c:276], one
    frame per call; nothing moves while gRfu.sendQueue.count, as the cartridge's own 12-byte reader
    finds it [link_rfu_2.c:3131], is not zero."""
    import re
    from unicorn import arm_const as a
    build = builds.BUILDS[code]
    path = ROMS / f"{'FireRed' if build.version == 'firered' else 'LeafGreen'}_{code[3].lower()}.gba"
    if not path.exists():
        pytest.skip(f"{path} is not on this machine")
    rom = path.read_bytes()
    [reader] = re.finditer(re.escape(bytes.fromhex("024803494018007870470000")) + b"(....)" + re.escape(
        (0x8D2).to_bytes(4, "little")), rom, re.S)
    queue = int.from_bytes(reader.group(1), "little") + 0x8D2
    chip = synthetic_save(51, seed=12, layout="japanese" if code.endswith("J") else "latin")
    payload = save_transfer.backup_code(build)
    machine = buffer_script._Machine(payload, rom=rom, build=build,
                                     memory={buffer_script.FLASH_BASE: chip})
    uc = machine.uc

    def word(offset, size=4):
        return int.from_bytes(uc.mem_read(buffer_script._CLIENT_ADDRESS + offset, size), "little")

    def frame():
        uc.reg_write(a.UC_ARM_REG_R0, buffer_script._CLIENT_ADDRESS)
        uc.reg_write(a.UC_ARM_REG_SP, buffer_script.STACK_POINTER)
        uc.reg_write(a.UC_ARM_REG_LR, buffer_script._RETURN_ADDRESS | 1)
        uc.emu_start(build.client_run_buffer_script | 1, buffer_script._RETURN_ADDRESS, count=2_000_000)
        assert uc.reg_read(a.UC_ARM_REG_PC) == buffer_script._RETURN_ADDRESS
        return word(buffer_script.CLIENT_FUNC_ID) == 4         # FUNC_RUN once the payload returns 1

    image, at, param = bytearray(sav.SAVE_SIZE), 0, 0
    uc.mem_write(queue, b"\x05")
    while at < sav.SAVE_SIZE:
        machine.load(payload, param=param)
        uc.mem_write(buffer_script._CLIENT_ADDRESS + buffer_script.CLIENT_FUNC_ID, bytes(4))
        if at == 0:
            assert not any(frame() for _ in range(3))
            assert uc.mem_read(buffer_script.GDECOMPRESSION_BUFFER + 0x2800, 4) == bytes(4)   # nothing staged
            uc.mem_write(queue, b"\x00")
        assert any(frame() for _ in range(8))
        param = word(buffer_script.CLIENT_PARAM)
        send = uc.mem_read(word(buffer_script.CLIENT_LINK + buffer_script.LINK_SEND_BUFFER),
                           word(buffer_script.CLIENT_LINK + buffer_script.LINK_SEND_SIZE, 2))
        at = sav.inflate(bytes(send), image, at)
    assert bytes(image) == chip


def test_the_apps_backup_lands_in_its_library_named_for_the_trainer_and_cartridge(monkeypatch, tmp_path):
    import frlg_mg_host
    from pokeldn.app import catalog, command, saves
    from pokeldn.app.settings import Settings
    monkeypatch.setattr(saves, "SAVES", tmp_path)
    tool = next(t for g in catalog.GAMES for t in g.tools if t.key == "frlg-gift")
    values = {"--gift-file": {"mode": "save", "save": {"action": "backup"}}}
    assert command.problems(tool, values) == []
    args = command.build(tool, values, {}, Settings(), stamp="20261006-120000")
    parsed = frlg_mg_host.build_parser().parse_args(args)
    assert parsed.save_backup == str(tmp_path / "backup-20261006-120000.sav")

    chip = synthetic_save(77, seed=9, name="LEAF")
    server = save_transfer.SaveBackupServer(resume_dir=parsed.save_resume_dir)
    host, client = session(server, chip, b"BPGF")
    assert drive(host, client)
    save_transfer.write_backup(parsed.save_backup, server)
    [entry] = saves.entries()
    assert (entry.name, entry.cartridge, entry.trainer["name"]) == ("LEAF's LeafGreen", "LeafGreen", "LEAF")


def test_the_app_will_not_start_a_restore_of_a_save_with_no_whole_copy(tmp_path):
    from pokeldn.app import catalog, command
    tool = next(t for g in catalog.GAMES for t in g.tools if t.key == "frlg-gift")
    broken = bytearray(synthetic_save(5, seed=10))
    for n in range(28):
        broken[n * 4096] ^= 0xFF          # every sector's checksum now fails
    path = tmp_path / "broken.sav"
    path.write_bytes(bytes(broken))
    values = {"--gift-file": {"mode": "save", "save": {"action": "restore", "file": str(path)}}}
    assert command.problems(tool, values) == ["This save has no whole copy of a game in it."]


@pytest.mark.parametrize("backup, done, total, shown", [
    ("x.sav", 40960, sav.SAVE_SIZE, ("backup", 40, 128)), (None, 7, 19, ("restore", 7, 19))])
def test_the_launchers_progress_lines_are_the_ones_the_app_draws(backup, done, total, shown, capsys):
    from types import SimpleNamespace
    from pokeldn.app import received
    from pokeldn.frlg.gift.host_mg_app import SaveTransferHostApplication
    SaveTransferHostApplication._progress(SimpleNamespace(backup_path=backup, _shown=-1), done, total)
    assert received.save_progress(capsys.readouterr().out) == shown


def test_a_restore_waits_for_pkhex_and_then_for_restore_anyway_over_an_illegal_party(tmp_path, monkeypatch):
    from pokeldn.app import catalog, command, saves
    tool = next(t for g in catalog.GAMES for t in g.tools if t.key == "frlg-gift")
    path = tmp_path / "chosen.sav"
    path.write_bytes(synthetic_save(5, seed=11))
    chosen = {"action": "restore", "file": str(path)}
    values = {"--gift-file": {"mode": "save", "save": chosen}}
    assert command.problems(tool, values) == ["Checking the save's party with PKHeX..."]
    from pokeldn import pokemon
    monkeypatch.setattr(pokemon.SERVICE, "save_read", lambda data: {"party": [{"species": "Mew", "legal": False}]})
    saves.party_check(str(path))
    assert "Mew" in command.problems(tool, values)[0]
    chosen["anyway"] = True
    assert command.problems(tool, values) == []
