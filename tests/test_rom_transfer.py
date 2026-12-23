"""The ROM transfer, whole stack: our Mystery Gift host against the scripted console, whose ROM copy
outlives the session and whose asm/rom-transfer.s runs under unicorn [docs/rse_switch_build.md,
Delivery without Atmosphere]."""

import os
import random
import time

import pytest

from pokeldn.frlg.gift import rom_transfer
from pokeldn.frlg.rom import buffer_script, builds
from test_save_transfer import ROMS, drive, session

pytestmark = pytest.mark.skipif(not buffer_script.emulation_available(), reason="needs unicorn")

LIVE = {0, 5, 40, 60}           # 60 is past the new image: it becomes 0xFF and is never staged
SIO32ID = 0x08010000            # where the test images keep the scripted console's (BPRF) librfu
CARTRIDGES = dict(builds.SIO32ID)


@pytest.fixture(autouse=True)
def small_librfu(monkeypatch):
    monkeypatch.setattr(builds, "SIO32ID", {**builds.SIO32ID, "BPRF": SIO32ID})


def image(seed, kb, side):
    """Runs and noise, as a ROM has, ending short of a block, with librfu's patch sites as the
    cartridge (side 1) or the ROM copy (side 2) holds them."""
    rng, data = random.Random(seed), bytearray()
    while len(data) < kb * 1024:
        data += rng.choice((rng.randbytes(rng.randrange(1, 300)), bytes([rng.randrange(256)]) * rng.randrange(3, 400)))
    data = data[:kb * 1024 - 7]
    for at, *sides in builds.WRAPPER_PATCHES:
        at += SIO32ID - 0x08000000
        data[at:at + len(sides[0])] = sides[side - 1]
    return bytes(data)


OLD, NEW, NEW_COPY = image(1, 300, 2), image(2, 200, 1), image(2, 200, 2)
OLD = OLD[:0xAC] + b"BPRF" + OLD[0xB0:]           # as the base image below, header and all


def run(server, rom, stop=lambda: False):
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {buffer_script.ROM_BASE: rom.ljust(rom_transfer.BLOCKS * rom_transfer.BLOCK, b"\xff")}
    drive(host, client, ticks=3_000_000, stop=lambda: client.rebooted or stop())
    return client


def rom_of(client):
    return bytes(client.machine.uc.mem_read(buffer_script.ROM_BASE, rom_transfer.BLOCKS * rom_transfer.BLOCK))


def test_the_console_boots_the_new_rom_and_its_live_blocks_change_only_at_the_boot():
    server = rom_transfer.RomTransferServer(NEW, live=LIVE)
    client = run(server, OLD)
    assert server.outcome == "booted" and client.rebooted and client.machine.soft_resets == 1
    assert rom_of(client) == NEW_COPY.ljust(len(rom_of(client)), b"\xff")
    writes = [n for n, _ in client.machine.rom_writes]
    boot = len(writes) - (len(LIVE & set(range(50))) + rom_transfer.BLOCKS - 50)
    assert not LIVE & set(writes[:boot])
    assert sorted(writes[boot:boot + 3]) == [0, 5, 40]


def test_without_the_boot_every_block_is_written_and_checked_and_the_live_ones_hold_the_old_bytes():
    server = rom_transfer.RomTransferServer(NEW, live=LIVE, boot=False)
    client = run(server, OLD)
    assert server.outcome == "written" and not client.rebooted
    rom, blocks = rom_of(client), rom_transfer.blocks_of(NEW)
    old = OLD.ljust(len(rom), b"\xff")
    for n in range(len(blocks)):
        expected = old if n in LIVE else NEW_COPY.ljust(len(rom), b"\xff")
        assert rom[n * 4096:(n + 1) * 4096] == expected[n * 4096:(n + 1) * 4096], n
    _, _, start, moved = server.plan([0] * rom_transfer.BLOCKS)
    assert [rom[(start + i) * 4096:(start + i + 1) * 4096] for i in range(len(moved))] == [blocks[n] for n in moved]
    assert 0x10 not in LIVE and rom[0x10 * 4096:0x11 * 4096] == rom_transfer.blocks_of(NEW_COPY)[0x10]


def test_a_transfer_the_link_cut_goes_on_with_only_the_blocks_still_missing():
    seen = []
    first = rom_transfer.RomTransferServer(NEW, live=LIVE, progress=lambda d, n: seen.append((d, n)))
    client = run(first, OLD, stop=lambda: bool(seen) and seen[-1][0] >= 20)
    assert first.outcome is None
    totals = []
    second = rom_transfer.RomTransferServer(NEW, live=LIVE, progress=lambda d, n: totals.append(n))
    client = run(second, rom_of(client)[:len(OLD)])
    assert second.outcome == "booted"
    assert totals[0] <= seen[0][1] - 20
    assert rom_of(client) == NEW_COPY.ljust(len(rom_of(client)), b"\xff")


def test_a_block_that_reads_back_wrong_ends_the_session_with_no_boot(monkeypatch):
    real = buffer_script._Machine._on_swi

    def unreliable(machine, uc, intno, user_data=None):
        real(machine, uc, intno, user_data)
        if machine.rom_writes and machine.rom_writes[-1][0] == 7:
            uc.mem_write(buffer_script.ROM_BASE + 7 * 4096, b"\x00")
    monkeypatch.setattr(buffer_script._Machine, "_on_swi", unreliable)
    server = rom_transfer.RomTransferServer(NEW, live=LIVE)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {buffer_script.ROM_BASE: OLD.ljust(rom_transfer.BLOCKS * rom_transfer.BLOCK, b"\xff")}
    assert drive(host, client, ticks=3_000_000)
    assert server.outcome == "not-written" and server.failed == 7 and not client.rebooted


def test_an_image_with_no_librfu_where_the_cartridge_has_it_is_refused_with_nothing_written():
    """The application's link patches go at the cartridge's librfu; a ROM built for another cartridge
    would have them land on other code."""
    server = rom_transfer.RomTransferServer(image(2, 200, 1)[:SIO32ID - 0x08000000] + bytes(4096), live=LIVE)
    client = run(server, OLD)
    assert server.outcome == "refused" and client.machine is None


@pytest.mark.parametrize("code", sorted(builds.SIO32ID))
def test_the_wrapper_patch_sites_hold_the_cartridges_own_instructions(code, monkeypatch):
    """The table's cartridge bytes, read at each site of each cartridge [docs/frlg_rom.md, The
    breakpoint hooks]."""
    monkeypatch.setattr(builds, "SIO32ID", CARTRIDGES)
    build = builds.BUILDS[code]
    path = ROMS / f"{'FireRed' if build.version == 'firered' else 'LeafGreen'}_{code[3].lower()}.gba"
    if not path.exists():
        pytest.skip(f"{path} is not on this machine")
    rom = path.read_bytes()
    assert [rom[at:at + len(original)] for at, original, _ in builds.wrapper_patches(code)] == \
        [original for _, original, _ in builds.WRAPPER_PATCHES]


def test_a_live_set_with_no_room_past_the_image_is_refused():
    with pytest.raises(ValueError):
        rom_transfer.staging_start(10, rom_transfer.BLOCKS - 5, ())
    assert rom_transfer.staging_start(3, 50, {50, 52, 60}) == 53


def test_the_survey_hash_is_the_payloads():
    """block_hash against the payload's own OP_SURVEY over a ROM it hashes."""
    blocks = rom_transfer.blocks_of(OLD)[:3]
    machine = buffer_script.session_machine(rom_transfer.code(), memory={buffer_script.ROM_BASE: b"".join(blocks)})
    machine.call()
    machine.load(rom_transfer.survey_message(0, 3, 9), param=0)
    run = machine.call()
    assert [int.from_bytes(run.pending_send[at:at + 4], "little") for at in range(0, 12, 4)] == \
        [rom_transfer.block_hash(raw) for raw in blocks]


def test_blocks_of_one_byte_go_as_fills_and_the_sound_engine_stops_at_install():
    """A run of one-byte blocks is a single OP_FILL message; install zeroes gSoundInfo.ident, so
    SoundMain reads no song or wave data from the ROM being replaced."""
    build = builds.BUILDS["BPRF"]
    blocks = rom_transfer.blocks_of(NEW)
    new = b"".join(blocks[:20]) + bytes(40 * 4096) + b"\x5a" * 4096 + b"".join(blocks[20:])
    copy = image(2, 200, 2)
    expected = b"".join(rom_transfer.blocks_of(copy)[:20]) + bytes(40 * 4096) + b"\x5a" * 4096 \
        + b"".join(rom_transfer.blocks_of(copy)[20:])
    server = rom_transfer.RomTransferServer(new, live=set())
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {buffer_script.ROM_BASE: OLD.ljust(rom_transfer.BLOCKS * rom_transfer.BLOCK, b"\xff"),
                        build.sound_info: b"Smsh"}
    fills = []
    real = rom_transfer.fill_message
    rom_transfer.fill_message = lambda *a: fills.append(a) or real(*a)
    try:
        drive(host, client, ticks=3_000_000, stop=lambda: client.rebooted)
    finally:
        rom_transfer.fill_message = real
    assert server.outcome == "booted"
    assert (0, 20, 8) in fills and (0, 52, 8) in fills and (0x5A, 60, 1) in fills
    rom = rom_of(client)
    assert rom == expected.rstrip(b"\xff").ljust(len(rom), b"\xff")
    assert client.machine.uc.mem_read(build.sound_info, 4) == bytes(4)


def test_with_the_cartridge_rom_the_stream_is_lzma_and_the_console_boots_the_same_rom():
    """The decoder goes to block 0xFFF and the emission order to 0xFFD-0xFFE, the blocks go as LZMA
    against the console's copy, the boot leaves the ROM the token path leaves."""
    sent = []
    base = bytearray(image(1, 300, 1))
    base[0xAC:0xB0] = b"BPRF"                       # the console the scripted session plays
    server = rom_transfer.RomTransferServer(NEW, live=LIVE, base=bytes(base), encoder_process=False)
    real = server.send
    server.send = lambda ident, payload, size=None, after=0: sent.append(bytes(payload)) or real(ident, payload, size, after)
    client = run(server, OLD)
    assert server.outcome == "booted" and client.rebooted
    assert rom_of(client) == NEW_COPY.ljust(len(rom_of(client)), b"\xff")
    lz = [m for m in sent if len(m) > 4 and m[4] == 7]
    tokens = [m for m in sent if len(m) > 4 and m[4] == rom_transfer.OP_DATA
              and int.from_bytes(m[6:8], "little") not in rom_transfer.RESERVED]
    assert lz and not tokens


def test_the_host_counts_the_decoders_work_with_the_decoders_own_numbers():
    """lz_cuts bounds a message by the decoding it causes, in the units asm/rom-lzma.c spends."""
    import pathlib
    import re
    from pokeldn.frlg.gift import rom_lzma
    source = (pathlib.Path(__file__).parent.parent / "asm" / "rom-lzma.c").read_text()
    assert int(re.search(r"#define BUDGET (\d+)", source)[1]) == rom_lzma.BUDGET
    assert int(re.search(r"#define SYMBOL_COST (\d+)", source)[1]) == rom_lzma.SYMBOL_COST


def test_after_a_long_decode_the_host_waits_so_the_console_drops_no_block():
    """Zero blocks are a few stream bytes and many frames of decoding; at the emulated runs' pacing
    (gap 8, each fragment once) the next message would land while the console still decodes."""
    from pokeldn.frlg.gift import host_mystery_gift, mg_client
    from pokeldn.frlg.link import linkplayer
    blocks = rom_transfer.blocks_of(NEW)
    new = b"".join(blocks[:20]) + bytes(48 * 4096) + b"".join(blocks[20:])
    base = bytearray(image(1, 300, 1))
    base[0xAC:0xB0] = b"BPRF"
    server = rom_transfer.RomTransferServer(new, live=LIVE, base=bytes(base), encoder_process=False)
    host = host_mystery_gift.HostMysteryGiftEngine(
        server=server, link_player=linkplayer.LinkPlayer(name="EMU", version=linkplayer.VERSION_FIRE_RED),
        timing=host_mystery_gift.MysteryGiftTiming(client_ready_idle_frames=10, inter_block_gap_frames=8,
                                                   block_repeat=1))
    client = mg_client.MysteryGiftClientEngine(
        linkplayer.LinkPlayer(name="POKELDN", version=linkplayer.VERSION_FIRE_RED),
        version="firered", game_code=b"BPRF", flash=b"\xff" * 0x20000)
    client.rom_stubs = {buffer_script.ROM_BASE: OLD.ljust(rom_transfer.BLOCKS * rom_transfer.BLOCK, b"\xff")}
    drive(host, client, ticks=3_000_000, stop=lambda: client.rebooted)
    assert client.dropped_blocks == 0 and server.outcome == "booted"


def test_a_console_that_stalls_mid_stream_drops_no_block():
    """The block after a header reached an emulated console still decoding, 0.4 s into a stall of its
    frames: it dropped the block, the next header filled its place and the CRC failed."""
    from pokeldn.frlg.gift import host_mystery_gift, mg_client
    from pokeldn.frlg.link import linkplayer
    from pokeldn.gba import rfu
    blocks = rom_transfer.blocks_of(NEW)
    new = b"".join(blocks[:20]) + bytes(48 * 4096) + b"".join(blocks[20:])
    base = bytearray(image(1, 300, 1))
    base[0xAC:0xB0] = b"BPRF"
    server = rom_transfer.RomTransferServer(new, live=LIVE, base=bytes(base), encoder_process=False)
    host = host_mystery_gift.HostMysteryGiftEngine(
        server=server, link_player=linkplayer.LinkPlayer(name="EMU", version=linkplayer.VERSION_FIRE_RED),
        timing=host_mystery_gift.MysteryGiftTiming(client_ready_idle_frames=10, inter_block_gap_frames=8,
                                                   block_repeat=1))
    client = mg_client.MysteryGiftClientEngine(
        linkplayer.LinkPlayer(name="POKELDN", version=linkplayer.VERSION_FIRE_RED),
        version="firered", game_code=b"BPRF", flash=b"\xff" * 0x20000)
    client.rom_stubs = {buffer_script.ROM_BASE: OLD.ljust(rom_transfer.BLOCKS * rom_transfer.BLOCK, b"\xff")}
    slot, child = rfu.SlotBuilder(), rfu.idle_slot()
    for tick in range(3_000_000):
        if client.rebooted:
            break
        table = rfu.pack_recv_cmds([rfu.serialize(host.tick()), child])
        record = {"type": "T", "ts": tick, "slot_len": 73, "llsf_state": 4,
                  "slots": [(m, table[m * 14:(m + 1) * 14]) for m in range(2)], "payload": b""}
        record["positional"] = record["slots"]
        client.feed_in_frame(record)
        if tick % 211 >= 20:                  # the host's frames arrive; the game runs no frame, sends none
            child = slot.build(client.tick() or [0] * 7)
            host.feed_child_slot(child)
    assert client.dropped_blocks == 0 and server.outcome == "booted"


def test_a_block_that_copies_from_a_higher_one_is_emitted_before_it_and_still_lands():
    """Block 10 of the new image is block 30 of the old: in descending order block 30 is gone by
    the time block 10 decodes; the reference order emits 10 first, and the stream is smaller."""
    old = bytearray(OLD)
    new_blocks = list(rom_transfer.blocks_of(NEW))
    new_blocks[10] = bytes(old[30 * 4096:31 * 4096])
    new = b"".join(new_blocks)
    base = bytearray(image(1, 300, 1))
    base[0xAC:0xB0] = b"BPRF"
    base[30 * 4096:31 * 4096] = old[30 * 4096:31 * 4096]
    server = rom_transfer.RomTransferServer(new, live=LIVE, base=bytes(base), encoder_process=False)
    client = run(server, OLD)
    assert server.outcome == "booted"
    assert server.order.index(10) < server.order.index(30)
    expected = bytearray(NEW_COPY.ljust(len(rom_of(client)), b"\xff"))
    expected[10 * 4096:11 * 4096] = old[30 * 4096:31 * 4096]
    assert rom_of(client) == bytes(expected)


def test_the_encoder_runs_as_a_child_of_the_app_and_gives_what_the_inline_one_gives():
    """A packaged app carries no multiprocessing: a child of the app does the encoding."""
    rom = bytearray(random.Random(3).randbytes(0x1E4000))
    for at, original, _ in builds.wrapper_patches("BPRE"):
        rom[at:at + len(original)] = original
    job = ("BPRE", [None] * rom_transfer.BLOCKS, 7, {2: 0x400})
    child = rom_transfer.encoder(bytes(rom), b"")
    assert isinstance(child, rom_transfer._Child)
    done = child.submit(rom_transfer._worker_encode, *job)
    while not done.done():
        time.sleep(0.02)
    result, folder = done.result(), child.folder
    child.shutdown()
    assert not os.path.exists(folder)
    rom_transfer.encoder(bytes(rom), b"", False)
    assert result == rom_transfer._worker_encode(*job)


def test_the_matches_read_from_liblzma_rebuild_the_data_and_make_a_smaller_stream():
    from pokeldn.frlg.gift import rom_lzma
    rng = random.Random(9)
    words = [rng.randbytes(rng.randrange(2, 14)) for _ in range(300)]
    data = b"".join(rng.choice(words) for _ in range(12000))
    data = data[:len(data) // 4096 * 4096]
    covered = 0
    for at, n, dist in rom_lzma._parse(data):
        for i in range(at, at + n):
            assert data[i] == data[i - dist - 1]
        covered += n
    assert covered > len(data) * 0.9
    blocks = rom_transfer.blocks_of(data)
    job = (bytes(rom_transfer.BLOCKS * 4096), [False] * rom_transfer.BLOCKS, dict(enumerate(blocks)), range(len(blocks) - 1, -1, -1), {})
    size = sum(len(c[2]) for c in rom_lzma.Stream(*job).chunks())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rom_lzma, "lzma", None)
        greedy = sum(len(c[2]) for c in rom_lzma.Stream(*job).chunks())
    assert size < greedy * 0.97


def test_with_no_cartridge_the_stream_is_lzma_all_the_same():
    """An empty base: LZMA that names no block of the console's copy."""
    sent = []
    server = rom_transfer.RomTransferServer(NEW, live=LIVE, base=b"", encoder_process=False)
    real = server.send
    server.send = lambda ident, payload, size=None, after=0: sent.append(bytes(payload)) or real(ident, payload, size, after)
    client = run(server, OLD)
    assert server.outcome == "booted" and client.rebooted
    assert rom_of(client) == NEW_COPY.ljust(len(rom_of(client)), b"\xff")
    assert [m for m in sent if len(m) > 4 and m[4] == 7]


def test_more_live_blocks_than_english_firered_has_still_decode_and_boot():
    """Every Latin cartridge but BPRE has 197 to 212 live blocks [rom_live_blocks.json]; the decoder's
    table once held 160, and the entries past it overwrote its input buffer."""
    old, new, new_copy = image(3, 900, 2), image(4, 860, 1), image(4, 860, 2)
    old = old[:0xAC] + b"BPRF" + old[0xB0:]
    live = set(range(1, 215))
    server = rom_transfer.RomTransferServer(new, live=live, base=b"", encoder_process=False)
    client = run(server, old)
    assert server.outcome == "booted" and client.rebooted
    assert rom_of(client) == new_copy.ljust(len(rom_of(client)), b"\xff")


def test_a_cut_stream_leaves_the_way_back_to_mystery_gift_and_the_next_one_finishes():
    """The blocks the title and menus read stay the cartridge's own until the boot, wherever the cut falls."""
    back = {"BPRF": {7, 8, 41}}
    seen = []
    first = rom_transfer.RomTransferServer(NEW, live={"BPRF": LIVE}, back=back, base=OLD, encoder_process=False,
                                           progress=lambda d, n: seen.append(d))
    client = run(first, OLD, stop=lambda: bool(seen) and seen[-1] >= 20)
    rom = rom_of(client)
    old = OLD.ljust(len(rom), b"\xff")
    assert first.outcome is None and first.comes_back
    for n in LIVE | back["BPRF"]:
        assert rom[n * 4096:(n + 1) * 4096] == old[n * 4096:(n + 1) * 4096], n
    second = rom_transfer.RomTransferServer(NEW, live={"BPRF": LIVE}, back=back, base=OLD, encoder_process=False)
    client = run(second, rom)
    assert second.outcome == "booted" and client.rebooted
    assert rom_of(client) == NEW_COPY.ljust(len(rom), b"\xff")


@pytest.mark.parametrize("code", sorted(rom_transfer.live_blocks()))
def test_every_cartridge_stages_its_way_back_beside_emerald(code):
    blocks = 3645                                            # the Emerald Switch build
    moved = set(rom_transfer.live_blocks()[code]) | set(rom_transfer.return_blocks()[code])
    staged = [n for n in moved if n < blocks]
    assert len(staged) <= rom_transfer.MAX_STAGED
    rom_transfer.staging_start(len(staged), blocks, moved | rom_transfer.RESERVED)


def test_an_image_with_no_room_for_the_way_back_keeps_the_live_blocks_alone():
    server = rom_transfer.RomTransferServer(NEW, live=LIVE, back={"BPRF": range(rom_transfer.BLOCKS)})
    server._keep_the_way_back("BPRF")
    assert server.live == LIVE and not server.comes_back


def test_a_block_of_zeros_over_a_block_of_ff_is_written():
    """French FireRed's copy holds 0xFF where Emerald holds zeros; a survey hash that XORs the words
    gave both 0, and the host skipped the block as already written."""
    old, new, new_copy = bytearray(OLD), bytearray(NEW), bytearray(NEW_COPY)
    old[0x20000:0x22000] = b"\xff" * 0x2000
    new[0x20000:0x22000] = new_copy[0x20000:0x22000] = bytes(0x2000)
    assert rom_transfer.block_hash(bytes(0x1000)) != rom_transfer.block_hash(b"\xff" * 0x1000)
    server = rom_transfer.RomTransferServer(bytes(new), live=LIVE)
    client = run(server, bytes(old))
    assert server.outcome == "booted"
    assert rom_of(client) == bytes(new_copy).ljust(len(rom_of(client)), b"\xff")


def test_a_match_crossing_into_the_next_block_never_reads_the_block_just_written():
    """Blocks 21 and 20 copy from each other, so they go last and back to back. A match that starts in
    21's last byte reads the console's old 21; at the boundary the console writes the new 21 over it."""
    base = bytearray(image(1, 300, 1))
    base[0xAC:0xB0] = b"BPRF"
    rng = random.Random(9)
    base[20 * 4096:22 * 4096] = rng.randbytes(2 * 4096)          # each run of it found only there
    old = b"".join(rom_transfer.with_wrapper_patches(rom_transfer.blocks_of(base), "BPRF"))
    p20, p21 = old[20 * 4096:21 * 4096], old[21 * 4096:22 * 4096]
    new21 = p20[100:200] + rng.randbytes(4096 - 101) + p21[1000:1001]
    new20 = p21[1001:1273] + rng.randbytes(4096 - 272)
    new = bytearray(NEW)
    new[20 * 4096:21 * 4096], new[21 * 4096:22 * 4096] = new20, new21
    copy = bytearray(NEW_COPY)
    copy[20 * 4096:21 * 4096], copy[21 * 4096:22 * 4096] = new20, new21
    server = rom_transfer.RomTransferServer(bytes(new), live=LIVE, base=bytes(base), encoder_process=False)
    client = run(server, old)
    assert server.outcome == "booted"
    assert rom_of(client) == bytes(copy).ljust(len(rom_of(client)), b"\xff")
