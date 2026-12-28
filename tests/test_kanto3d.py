"""Offline verification for Kanto 3D (asm/rom/kanto3d.c, asm/resident/kanto3d-hook.s),
Mom Mystery Gift, and single-session Switch LDN transfer (Kanto3DTransferServer)."""

import itertools
import pathlib
import re
import shutil
import struct

import pytest

from pokeldn.frlg.gift import builder, gift_registry, kanto3d_transfer, mg_script, rom_transfer
from pokeldn.frlg.mods import library, resident
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.rom import buffer_script as bs, builds, native_script as ns
from test_save_transfer import drive, session

STOP = 0x02030000


def test_kanto3d_gift_preset_and_bundled_payload():
    dist = gift_registry.GIFT_REGISTRY.build_distribution(wce.GIFT_KANTO3D)
    assert dist.card
    assert dist.ram_script or dist.mevent_payload or dist.client_scripts
    assert len(wce.KANTO3D_GUARD_STUB) == 24
    assert library.bundled()["kanto-3d"].manifest.program == "kanto3d"     # the app offers it
    assert "--kanto3d" not in builder.UNRELEASED_FLAGS

    data = kanto3d_transfer.bundled_payload("default")
    blocks = kanto3d_transfer.payload_blocks(data)
    with pytest.raises(ValueError):                             # 0xF70 on is the battle's picture
        kanto3d_transfer.payload_blocks(data.ljust((0xF70 - 0xF40) * 4096 + 1, b"\0"))
    assert data[:4] == b"PK3D"
    assert 1 <= len(blocks) <= 20

    # Header patching works for every supported FRLG build (Latin + Japanese)
    for code in ("BPRF", "BPRE", "BPGF", "BPGE", "BPRJ", "BPGJ"):
        b = builds.resolve(code)
        patched = kanto3d_transfer.patch_header_for_build(data, b)
        magic, entry, gmain, vmap = struct.unpack_from("<4s3I", patched, 0)
        assert magic == b"PK3D"
        assert entry == 0x08F40041
        assert gmain == b.gmain
        assert vmap == b.vmap
        # what follows the two entry points: the game's font (not on the Japanese cartridges), StandardWildEncounter,
        # ScriptContext_SetupScript, gSpecials, gPlttBufferUnfaded
        font, wild, setup, specials, palettes = struct.unpack_from("<5I", patched, kanto3d_transfer.FONT_OFFSET)
        assert font == kanto3d_transfer.FONTS.get(code, 0) and bool(font) == (code[3] != "J")
        assert wild == b.standard_wild_encounter | 1
        assert setup == b.setup_script | 1
        assert specials == kanto3d_transfer.SPECIALS[code]
        assert palettes == b.ewram.get("pal_unfaded", 0x020375D4) - 0x3E0
        assert patched[kanto3d_transfer.FONT_OFFSET + 20:] == data[kanto3d_transfer.FONT_OFFSET + 20:]
        assert patched[:kanto3d_transfer.FONT_OFFSET][0x40:] == data[0x40:kanto3d_transfer.FONT_OFFSET]


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_guard_stub_returns_cleanly_when_unloaded():
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, arm_const as a

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x02000000, 0x40000)
    uc.mem_map(0x03000000, 0x8000)
    uc.mem_map(0x08F40000, 0x1000)
    uc.mem_write(0x08F40000, b"\xff" * 0x1000)
    uc.mem_write(ns.SCRATCH, wce.KANTO3D_GUARD_STUB)

    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | (1 << 5))
    uc.emu_start(ns.SCRATCH | 1, STOP, count=1000)
    assert uc.reg_read(a.UC_ARM_REG_PC) == STOP


VIEW = 0x0203FF5C                       # struct View of asm/rom/kanto3d-tilt.h
GO_FLY = 2
IWRAM_3 = 0x030000C8                                            # gDma3Requests; its lock is the byte after


def _field(build, free=0x1BFF0):
    """A 16x16 walled town with one NPC two tiles south of the player, and the engine in the ROM tail."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_INTR, UC_HOOK_MEM_WRITE, arm_const as a

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x04000000, 0x1000),
                       (0x05000000, 0x1000), (0x06000000, 0x18000), (0x07000000, 0x1000),
                       (0x08000000, 0x1000000)):
        uc.mem_map(base, size)
    u32 = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]
    put = lambda at, fmt, *values: uc.mem_write(at, struct.pack("<" + fmt, *values))

    def swi(uc, number, _):                                     # CpuFastSet, and the emulator's ROM write
        if uc.mem_read(uc.reg_read(a.UC_ARM_REG_PC) - 2, 1)[0] == 0x48:
            block, src = uc.reg_read(a.UC_ARM_REG_R0) - 0xFA000, uc.reg_read(a.UC_ARM_REG_R1)
            if getattr(uc, "rom_writes", True):
                uc.mem_write(0x08000000 + block * 4096, bytes(uc.mem_read(src, 4096)))
            return
        src, dst, words = (uc.reg_read(r) for r in (a.UC_ARM_REG_R0, a.UC_ARM_REG_R1, a.UC_ARM_REG_R2))
        uc.mem_write(dst, bytes(uc.mem_read(src, (words & 0x1FFFFF) * 4)))
    uc.hook_add(UC_HOOK_INTR, swi)

    stale = []

    def dma3(uc, access, at, size, value, _):                   # the overlays of the third block, and the sky
        if at == 0x040000DC and size == 4 and value >> 31:
            src, dst = u32(0x040000D4), u32(0x040000D8)
            size = (value & 0xFFFF) * (4 if value & 1 << 26 else 2)
            uc.mem_write(dst, bytes(uc.mem_read(src, size)))
            if dst >> 24 == 3:                                  # it still has the last overlay translated: stop for
                stale.append(1) if not stale else stale.clear()     # _engine_field to drop that, and store again
                if stale:
                    uc.emu_stop()
    uc.hook_add(UC_HOOK_MEM_WRITE, dma3, None, 0x040000DC, 0x040000DF)

    uc.mem_write(0x08000000, bytes.fromhex("7047") * 0x80000)   # every game routine is `bx lr`
    uc.mem_write(0x08F40000, kanto3d_transfer.patch_header_for_build(
        kanto3d_transfer.bundled_payload("default"), build))

    # One free heap block, and link state that has to survive
    heap = struct.pack("<HHIII", 0, 0xA3A3, free, 0x02000000, 0x02000000)
    uc.mem_write(0x02000000, heap)
    head = struct.unpack("<16I", kanto3d_transfer.header(build))
    link = [(head[11], kanto3d_transfer.IWRAM_BLOCK), (head[15], kanto3d_transfer.IWRAM_BLOCK_2),
            (IWRAM_3, kanto3d_transfer.IWRAM_BLOCK_3)]
    before = []
    for at, size in link:
        before.append(bytes((i * 17 + 5) & 0xFF for i in range(size)))
        uc.mem_write(at, before[-1])

    # The map: metatile 1 walls round metatile 2 floor
    grid = [1 | 1 << 10 if x in (0, 15) or y in (0, 15) else 2 for y in range(16) for x in range(16)]
    put(0x02031DF8, "256H", *grid)
    put(build.vmap, "iiI", 16, 16, 0x02031DF8)
    put(0x02038080, "24H", *[0] * 8, *[1 | 1 << 12] * 8, *[2 | 2 << 12] * 8)
    put(0x02038200, "1024I", *[0] * 1024)                       # attributes: nothing special
    put(0x02038040, "BBHIIIII", 0, 0, 0, 0, 0, 0x02038080, 0, 0x02038200)
    put(0x02038070, "4H", 1, 1, 1, 1)                           # past its edge: walls
    put(0x02038000, "iiIIII", 16, 16, 0x02038070, 0, 0x02038040, 0x02038040)
    put(head[4], "IIII", 0x02038000, 0, 0, 0)
    put(head[4] + 0x17, "B", 1)                                 # MAP_TYPE_TOWN
    uc.mem_write(0x06000020, b"\x12" * 32 + b"\x34" * 32)
    put(0x05000020, "16H", *[0x021F - i for i in range(16)])
    put(0x05000040, "16H", *[0x03E0] * 16)

    # The player at (8,7) facing south, an NPC with graphics 1 at (8,9)
    put(head[6], "8B", 0, 0, 0, 0, 0, 0, 0, 0)
    for i, (x, y) in enumerate(((8, 7), (8, 9))):
        obj = bytearray(0x24)
        obj[0], obj[5], obj[8], obj[0xB], obj[0x18] = 1, i, i + 1, 3, 0x11
        struct.pack_into("<hh", obj, 0x10, x, y)
        uc.mem_write(head[5] + i * 0x24, bytes(obj))
    put(build.obj_gfx_info + 4, "I", 0x08500000)
    put(0x08500000, "4HhhBBHIIII", 0, 0, 0, 128, 16, 16, 0, 0, 0, 0, 0, 0, 0x08500100)
    put(0x08500100, "IHH" * 3, *(0x08500200, 128, 0) * 3)
    uc.mem_write(0x08500200, b"\x55" * 128)
    put(0x0500020A, "H", 0x7C1F)                                # magenta, colour 5
    put(build.sb1ptr, "I", 0x02025000)
    put(0x02025000, "hhBB", 1, 0, 3, 0)

    put(build.gmain, "4I", build.cb1_overworld | 1, build.cb2_overworld | 1, 0, 0x08059999)
    return uc, head, link, before, heap


def _engine_field(build, keys, go=0, town=None, free=0x1BFF0):
    """The 3D engine in `_field`, run until it returns to 2D. `keys(frames)` is what the pad holds once
    that many pages are shown; `go` is what the hook asked for, `town(uc, head)` changes the map first."""
    from unicorn import UC_HOOK_CODE, arm_const as a

    uc, head, link, before, heap = _field(build, free)
    if town:
        town(uc, head)
    u32 = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]
    put = lambda at, fmt, *values: uc.mem_write(at, struct.pack("<" + fmt, *values))
    put(VIEW, "HBBBB", 0x4B33, 0, 0, 0, go)
    called = []
    for name, at in (("objects", head[14] & ~1), ("field", build.cb2_overworld + 0x354 & ~1)):
        uc.hook_add(UC_HOOK_CODE, lambda uc, at, size, name: called.append(name), name, at, at)

    regs = [getattr(a, f"UC_ARM_REG_{r}") for r in
            (*(f"R{i}" for i in range(13)), "SP", "LR", "CPSR", "PC")]
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | 1 << 5)
    uc.reg_write(a.UC_ARM_REG_SP, 0x03007E00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_R0, 1)
    pc, pages, shown = 0x08F40041, [], 0
    for _ in range(4000):
        put(0x04000130, "H", 0x03FF & ~keys(len(pages)))
        uc.ctl_remove_cache(IWRAM_3, IWRAM_3 + kanto3d_transfer.IWRAM_BLOCK_3)
        uc.emu_start(pc, STOP, count=60_000)
        if uc.reg_read(a.UC_ARM_REG_PC) == STOP:
            break
        # The V-blank interrupt: gMain.vblankCallback, then back to where it was
        saved = [uc.reg_read(r) for r in regs]
        if u32(build.gmain + 12) != 0x08059999:
            uc.reg_write(a.UC_ARM_REG_SP, 0x03007F80)
            uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
            uc.reg_write(a.UC_ARM_REG_CPSR, saved[15] | 1 << 5)
            uc.emu_start(u32(build.gmain + 12) | 1, STOP, count=1000)
        for reg, value in zip(regs, saved):
            uc.reg_write(reg, value)
        pc = saved[16] | (saved[15] >> 5 & 1)
        if u32(0x0201FF88) > shown < 100:
            shown = u32(0x0201FF88)
            dispcnt = struct.unpack("<H", uc.mem_read(0x04000000, 2))[0]
            pages.append((dispcnt, bytes(uc.mem_read(0x0600A000 if dispcnt & 0x10 else 0x06000000, 240 * 80)),
                          struct.unpack("<256H", uc.mem_read(0x05000000, 512))))
    else:
        raise AssertionError("the engine never came back")
    for (at, size), was in zip(link, before):
        assert bytes(uc.mem_read(at, size)) == was
    assert uc.mem_read(IWRAM_3 + kanto3d_transfer.IWRAM_BLOCK_3, 1)[0] == 0     # the game's copies go on
    assert bytes(uc.mem_read(0x02000000, 16)) == heap
    return uc, head, pages, called


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("code", ["BPRF", "BPRE", "BPRJ"])
def test_kanto3d_engine_draws_walks_and_returns_to_the_field(code):
    build = builds.resolve(code)
    # Turned to the west, a few steps, then START; farther round they lead off the map
    uc, head, pages, called = _engine_field(
        build, lambda n: 0x0020 if 2 <= n < 27 else 0x0040 if 27 <= n < 57 else 0x0008 if n >= 67 else 0)

    assert len(pages) >= 60
    assert {dispcnt for dispcnt, _, _ in pages} == {0x1444, 0x1454}     # both Mode 4 pages, OBJ window
    _, first, palette = pages[0]
    assert len(set(first[240 * 40:])) > 1
    assert palette[first[240 * 48 + 120]] == 0x7C1F                     # the NPC, straight ahead
    assert pages[-1][1] != first

    # People near the new place are brought in before the field comes back, once each
    assert called == ["objects", "field"]
    assert struct.unpack("<I", uc.mem_read(build.gmain + 12, 4))[0] == 0x08059999
    assert uc.mem_read(0x0203FF7F, 1)[0] == 0
    # The 2D player stands where the walk ended, and the camera follows
    x, y = struct.unpack("<hh", uc.mem_read(head[5] + 0x10, 4))
    assert (x, y) != (8, 7) and 1 <= x <= 14 and 1 <= y <= 14
    assert struct.unpack("<hh", uc.mem_read(0x02025000, 4)) == (x - 7, y - 7)


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("facing, ahead", [(1, (0, 1)), (2, (0, -1)), (3, (-1, 0)), (4, (1, 0))])
def test_kanto3d_first_person_map_turns_with_the_player(facing, ahead):
    """What is ahead is up on the map, and what is to the right is right. East and west were swapped."""
    matrix = []

    def town(uc, head):
        uc.mem_write(head[5] + 0x18, bytes([facing * 0x11]))
        town.uc = uc

    def keys(n):
        if n:
            matrix.append(struct.unpack("<h6xh6xh6xh", town.uc.mem_read(0x07000006, 26)))
        return 0x0008 if n >= 4 else 0

    _engine_field(builds.resolve("BPRF"), keys, town=town)
    pa, pb, pc, pd = matrix[0]                                  # screen to map, in 1/256
    assert (-pb, -pd) == pytest.approx([256 * v for v in ahead], abs=2)
    assert (pa, pc) == pytest.approx([256 * v for v in (-ahead[1], ahead[0])], abs=2)


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_borrowed_memory_misses_the_stack_and_the_games_variables():
    for build in builds.BUILDS.values():
        head = struct.unpack("<16I", kanto3d_transfer.header(build))
        assert head[11] + kanto3d_transfer.IWRAM_BLOCK <= build.rng
        assert build.vmap + 12 <= head[15]
        assert head[15] + kanto3d_transfer.IWRAM_BLOCK_2 <= build.rfu_send_queue


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("code", ["BPRF", "BPRE", "BPRJ"])
def test_kanto3d_flyover_draws_the_town_and_leaves_the_player_alone(code):
    build = builds.resolve(code)
    uc, head, pages, called = _engine_field(
        build, lambda n: 0x0040 if 5 <= n < 30 else 0x0008 if n >= 40 else 0, GO_FLY)
    assert len(pages) >= 40
    _, first, palette = pages[0]
    colours = {palette[c] for c in first}
    assert {0x021F - 2, 0x03E0} <= colours                      # walls, floor
    assert any(palette[c] == 0x7C1F for _, page, _ in pages for c in set(page))     # the NPC, once lower
    assert pages[35][1] != first                                # it moved
    assert called == ["objects", "field"]
    assert struct.unpack("<hh", uc.mem_read(head[5] + 0x10, 4)) == (8, 7)
    assert struct.unpack("<hh", uc.mem_read(0x02025000, 4)) == (1, 0)


def _house(uc, head):
    """Seven tiles wide and four deep, seven south of the player; its rows are colours 1 to 4 from the back."""
    for i, (x, y) in enumerate(((8, 3), (2, 3))):
        uc.mem_write(head[5] + i * 0x24 + 0x10, struct.pack("<hh", x, y))
    uc.mem_write(0x02025000, struct.pack("<hh", 1, -4))
    for row in range(4):
        uc.mem_write(0x02038080 + 16 * (3 + row), struct.pack("<8H", *[3 + row | 1 << 12] * 8))
        uc.mem_write(0x06000000 + 32 * (3 + row), bytes([0x11 * (row + 1)]) * 32)
        for x in range(5, 12):
            uc.mem_write(0x02031DF8 + 2 * (16 * (10 + row) + x), struct.pack("<H", 3 + row | 1 << 10))


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_first_person_roofs_lean_back_over_an_upright_front():
    _, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: 0x0008 if n >= 4 else 0, town=_house)
    _, page, palette = pages[0]
    column = [palette[page[240 * y + 120]] for y in range(80)]
    roof, *front = (column.count(0x021F - i) for i in (1, 2, 3, 4))
    assert min(front) >= 12 and max(front) - min(front) <= 2    # upright: the same height each
    assert 1 <= roof <= 4                                       # seen at a slant
    assert not {column[0], column[5]} & {0x021F - i for i in range(1, 5)}       # and sky over it


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_first_person_paints_every_pixel():
    """What rounding, or a roof with a ragged top, left to nobody showed the picture before."""
    fresh, seen = 0xFF, []

    def town(uc, head):
        _house(uc, head)
        uc.mem_write(head[5] + 0x10, struct.pack("<hh", 8, 8))
        uc.mem_write(0x02025000, struct.pack("<hh", 1, 1))
        town.uc = uc

    def keys(n):
        if n % 4 == 2 and n not in seen:                        # both pages; the next but one is all new
            seen.append(n)
            for page in (0x06000000, 0x0600A000):
                town.uc.mem_write(page, bytes([fresh]) * (240 * 80))
        return 0x0008 if n >= 60 else 0x0050 if n < 30 else 0x0040 if n < 45 else 0x0020

    _, _, pages, _ = _engine_field(builds.resolve("BPRF"), keys, town=town)
    assert len(seen) > 10
    for n in seen[:-1]:
        for _, page, _ in pages[n + 1:n + 4]:
            assert not [(x, y) for y in range(80) for x in range(0, 240, 2) if page[240 * y + x] == fresh]


def _house_with_a_door(at, facing):
    """A `_house` with walls of colour 3, a post of colour 7 at either end and a door of colour 5, seen by a player
    `at` a place, `facing` a way. The west post stands two pixels off the edge of its tile."""
    def town(uc, head):
        _house(uc, head)
        uc.mem_write(head[5] + 0x10, struct.pack("<hh", *at))
        uc.mem_write(head[5] + 0x18, bytes([facing * 0x11]))
        uc.mem_write(0x02025000, struct.pack("<hh", at[0] - 7, at[1] - 7))
        for tile, row in ((7, "00773333"), (8, "33333777"), (9, "33333333"), (10, "55555555")):
            uc.mem_write(0x06000000 + 32 * tile, bytes.fromhex("".join(row[i + 1] + row[i] for i in (0, 2, 4, 6))) * 8)
        west, east, wall, door = 7, 8, 9, 10
        kinds = ((west, wall), (wall, east), (wall, wall), (door, door))
        for y, first in ((12, 7), (13, 11)):                    # a building's rows are not the same tiles
            for i, (left, right) in enumerate(kinds):
                uc.mem_write(0x02038080 + 16 * (first + i), struct.pack("<8H", *[t | 1 << 12 for t in (left, right)] * 4))
            uc.mem_write(0x02031DF8 + 2 * (16 * y + 5),
                         struct.pack("<7H", *(first + i | 1 << 10 for i in (0, 2, 2, 3, 2, 2, 1))))
    return town


def _runs(page, y):
    """The colours along a row of a page, each once for as long as it goes on. Every other pixel: VRAM doubles a
    byte that is written to it, and unicorn does not."""
    row = page[240 * y:240 * y + 240:2]
    return [c for i, c in enumerate(row) if not i or row[i - 1] != c]


WALL, DOOR, POST = 0x021F - 3, 0x021F - 5, 0x021F - 7
SIDE_WALL, SIDE_POST = 0x0D73, 0x0D70   # in the shade of a west or an east side


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_first_person_backs_of_buildings_have_no_door():
    _, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: 0x0008 if n >= 4 else 0,
                                   town=_house_with_a_door((8, 3), 1))
    _, page, palette = pages[0]
    for y in (46, 47, 48):                                      # under the town's far edge
        assert [palette[c] for c in _runs(page, y)][1:-1] == [POST, WALL, POST]
    assert DOOR not in {palette[c] for c in page}


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_first_person_doorways_are_as_flat_as_the_wall_around_them():
    pages = []
    for walkable in (False, True):
        def town(uc, head):
            _house_with_a_door((8, 15), 2)(uc, head)
            if walkable:                                        # an open doorway, MB_CAVE_DOOR
                uc.mem_write(0x02031DF8 + 2 * (16 * 13 + 8), struct.pack("<H", 14))
                uc.mem_write(0x02038200 + 4 * 14, struct.pack("<I", 0x60))
        _, _, shown, _ = _engine_field(builds.resolve("BPRF"), lambda n: 0x0008 if n >= 4 else 0, town=town)
        _, page, palette = shown[0]
        pages.append([[palette[c] for c in _runs(page, y)] for y in range(20, 60)])
    assert DOOR in pages[0][20]                                 # the row across the middle
    assert pages[0] == pages[1]


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("at, facing, side", [
    ((1, 11), 4, [SIDE_POST, SIDE_WALL, SIDE_POST]),
    ((14, 11), 3, [SIDE_WALL, SIDE_POST]),                      # its south end is out of the picture
])
def test_kanto3d_first_person_sides_of_buildings_are_one_wall(at, facing, side):
    _, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: 0x0008 if n >= 4 else 0,
                                   town=_house_with_a_door(at, facing))
    _, page, palette = pages[0]
    for y in (44, 48, 52):                                      # four tiles deep: no post and no gap at each of them
        runs = [palette[c] for c in _runs(page, y)]
        first = runs.index(side[0])
        assert runs[first:first + len(side)] == side
        assert not {SIDE_WALL, SIDE_POST} & {*runs[:first], *runs[first + len(side):]}


# Made-up metatiles that hash to one of kanto3d-odd.h's, in tiles of the colours 1 to 4 over the floor's
SEAT = (0x2002, 0x2002, 0x2402, 0x2802, 0x1804, 0x1005, 0x1C06, 0x1C03)
ROCK = (0x2002, 0x2002, 0x2402, 0x2002, 0x1406, 0x1805, 0x1805, 0x1C03)
OWN = {0x021F - i for i in (1, 2, 3, 4)}
NEAR = 47                               # what is under this row is not the town's far edge, which has these colours too


def _odd_one(entries, at, facing, solid):
    """A town with one metatile of `entries` at (8,8), seen by a player `at` a place, `facing` a way. Metatiles 79
    and 7C, which rock is made of, are colours 7 and 8; they are on the map too, so that their colours are."""
    def town(uc, head):
        for i, (x, y) in enumerate((at, (2, 3))):
            uc.mem_write(head[5] + i * 0x24 + 0x10, struct.pack("<hh", x, y))
        uc.mem_write(head[5] + 0x18, bytes([facing * 0x11]))
        uc.mem_write(0x02025000, struct.pack("<hh", at[0] - 7, at[1] - 7))
        uc.mem_write(0x02034000, bytes(uc.mem_read(0x02038080, 16 * 3)))        # room for more metatiles
        uc.mem_write(0x0203804C, struct.pack("<I", 0x02034000))
        for tile, colour in ((3, 1), (4, 2), (5, 3), (6, 4), (7, 7), (8, 8)):
            uc.mem_write(0x06000000 + 32 * tile, bytes([0x11 * colour]) * 32)
        uc.mem_write(0x05000020 + 2 * 8, struct.pack("<H", 0x7C00))             # one still told from 7 in the shade
        uc.mem_write(0x02034000 + 16 * 0x79, struct.pack("<8H", *[2 | 2 << 12] * 4, *[7 | 1 << 12] * 4))
        uc.mem_write(0x02034000 + 16 * 0x7C, struct.pack("<8H", *[8 | 1 << 12] * 4, *[0] * 4))
        uc.mem_write(0x02034000 + 16 * 3, struct.pack("<8H", *entries))
        uc.mem_write(0x02031DF8 + 2 * (16 * 8 + 8), struct.pack("<H", 3 | solid << 10))
        uc.mem_write(0x02031DF8 + 2 * (16 * 2 + 1), struct.pack("<2H", 0x79 | 1 << 10, 0x7C | 1 << 10))
    return town


def test_kanto3d_odd_metatiles_are_in_the_order_they_are_looked_up_in():
    text = (pathlib.Path(__file__).parents[1] / "asm" / "rom" / "kanto3d-odd.h").read_text()
    names = re.search(r"enum \{ (.*?) \}", text).group(1).split(", ")
    odd = [int(v, 16) for v in re.findall(r"0x([0-9A-F]{8})\b", text)]
    assert odd == sorted(odd) and len({v >> 8 for v in odd}) == len(odd)
    assert {names[v & 0xFF] for v in odd} == {*names} - {"ODD_NONE"}


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_first_person_chairs_stand_on_the_floor():
    for entries, tall in ((SEAT, 25), (SEAT[:7] + (SEAT[7] ^ 0x400,), 0)):      # and the same picture that is no chair
        _, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: 0x0008 if n >= 4 else 0,
                                       town=_odd_one(entries, (8, 5), 1, 0))
        _, page, palette = pages[0]
        column = [palette[page[240 * y + 120]] for y in range(80)]
        assert sum(c in OWN for c in column) >= tall
        assert tall or not OWN & {*column[NEAR:]}               # flat, in the floor's colours


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("at, facing", [((8, 5), 1), ((8, 11), 2), ((5, 8), 4), ((11, 8), 3)])
def test_kanto3d_first_person_rock_is_the_same_wall_from_every_side(at, facing):
    _, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: 0x0008 if n >= 4 else 0,
                                   town=_odd_one(ROCK, at, facing, 1))
    _, page, palette = pages[0]
    runs = [(palette[c], len(list(g))) for c, g in itertools.groupby(page[240 * y + 120] for y in range(80))]
    upper, foot = [run for run in runs if run[1] > 9][:2]       # one metatile on the other
    if facing < 3:
        assert (upper[0], foot[0]) == (0x7C00, 0x021F - 7)
    assert upper[0] != foot[0] and 25 <= upper[1] <= 40 and 25 <= foot[1] <= 40
    assert not OWN & {palette[c] for c in page[240 * NEAR:]}


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_first_person_safari_trees_are_whole_and_seen_through():
    """Crown, trunk and bushes over each other, from three rows of the map, and none of the ground in their picture."""
    LEAF, BARK, MINT, BUSH = colours = [r | g << 5 | b << 10 for r, g, b in ((22, 29, 10), (11, 12, 6), (7, 21, 19), (11, 20, 6))]
    rows = {7: {0x2FD: 1, 0x2FE: 1, 0x2FF: 1}, 8: {0x305: 3, 0x306: 2, 0x307: 3}, 9: {0x30D: 4, 0x30E: 4, 0x30F: 4}}
    looks = {0x318: 1, 0x319: 1, 0x31A: 1, 0x308: 0, 0x309: 0, 0x30A: 0} | rows[7] | rows[8] | rows[9]

    def town(uc, head):
        for i, (x, y) in enumerate(((8, 12), (2, 3))):
            uc.mem_write(head[5] + i * 0x24 + 0x10, struct.pack("<hh", x, y))
        uc.mem_write(head[5] + 0x18, b"\x22")
        uc.mem_write(0x02025000, struct.pack("<hh", 1, 5))
        uc.mem_write(0x02034000, bytes(uc.mem_read(0x02038080, 16 * 3)))
        uc.mem_write(0x0203804C, struct.pack("<I", 0x02034000))
        uc.mem_write(0x05000000 + 2 * 0x51, struct.pack("<4H", *colours))
        for i in range(1, 5):
            uc.mem_write(0x06000000 + 32 * (8 + i), bytes([0x11 * i]) * 32)
        for meta, look in looks.items():
            tile = 8 + look | 5 << 12 if look else 0
            uc.mem_write(0x02034000 + 16 * (meta - 640), struct.pack("<8H", *[2 | 2 << 12] * 4, *[tile] * 4))
        for y, row in rows.items():
            uc.mem_write(0x02031DF8 + 2 * (16 * y + 7), struct.pack("<3H", *(m | 1 << 10 for m in row)))
    _, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: START if n >= 4 else 0, town=town)
    _, page, palette = pages[0]
    middle, beside = ([palette[page[240 * y + x]] for y in range(80)] for x in (120, 144))
    assert [c for c, _ in itertools.groupby(c for c in middle if c in colours)] == [LEAF, BARK, BUSH]
    seen = [c for c, _ in itertools.groupby(c if c in colours else 0 for c in beside)]
    assert seen[seen.index(LEAF):][:3] == [LEAF, 0, BUSH]       # what is behind it, between the crown and the bushes
    assert MINT not in {palette[c] for c in page}


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_first_person_stays_off_the_sound_drivers_memory():
    """The stack ends at the sound driver's variables. 0x7A0 bytes, before interrupts, left 0x11C free in mGBA;
    a build that took 0x980 froze the game."""
    from unicorn import UC_HOOK_MEM_WRITE

    lowest = [0x03007E00]

    def town(uc, head):
        _house_with_a_door((1, 11), 4)(uc, head)
        uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, access, at, *_: lowest.__setitem__(0, min(lowest[0], at)),
                    None, 0x03007480, 0x03007DFF)
    _engine_field(builds.resolve("BPRF"), lambda n: 0x0020 if n < 20 else 0x0008 if n >= 24 else 0, town=town)
    assert 0x03007E00 - lowest[0] <= 0x7A0


AUTO = 0x0203FF48                       # struct Auto of asm/rom/kanto3d.c, its phase first
AUTO_TALK = 2
A, START = 0x0001, 0x0008
SCRIPT, TEXT = 0x08600000, 0x08600100


def _sign(script, text=b"\xbb\xbc\xff"):
    """The town with a sign just south of the player that runs `script`. `boxes` gets the text box's OAM."""
    boxes = []

    def town(uc, head):
        uc.mem_write(SCRIPT, script)
        uc.mem_write(TEXT, text)
        uc.mem_write(0x08500300, struct.pack("<hhBBHI", 1, 1, 0, 0, 0, SCRIPT))
        uc.mem_write(0x08500320, struct.pack("<4B4I", 0, 0, 0, 1, 0, 0, 0, 0x08500300))
        uc.mem_write(head[4] + 4, struct.pack("<I", 0x08500320))
        town.uc = uc

    def keys(n):
        boxes.append(struct.unpack("<H", town.uc.mem_read(0x07000010, 2))[0])
        open_ = boxes[-1] == 126 | 0x4000
        return (A if len(boxes) & 4 else 0) if open_ or 4 <= n < 8 else START if n >= 12 else 0
    return town, keys, boxes


SAY = b"\x0f\x00" + struct.pack("<I", TEXT) + b"\x09\x03\x02"            # msgbox TEXT, MSGBOX_SIGN; end


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("code, script, text, talks", [
    ("BPRF", SAY, b"\xbb\xfe\xbc\xfb\xbd\xff", True),
    ("BPRE", b"\x69\x05" + struct.pack("<I", SCRIPT + 6) + SAY, b"\xbb\xff", True),        # lockall, goto
    ("BPRF", b"\x29\x01\x00" + SAY, b"\xbb\xff", True),                 # setflag: noted, and written after
    ("BPRF", b"\x44\x01\x00\x01\x00" + SAY, b"\xbb\xff", False),        # additem: the game's to run
    ("BPRF", SAY, b"\xbb\xfd\x02\xff", False),                          # a string only the game can fill in
    ("BPRJ", SAY, b"\xbb\xff", False),                                 # no such font
])
def test_kanto3d_reads_a_sign_in_3d_when_its_script_only_talks(code, script, text, talks):
    town, keys, boxes = _sign(script, text)
    uc, _, pages, called = _engine_field(builds.resolve(code), keys, town=town)
    assert ((126 | 0x4000) in boxes) == talks
    assert (len(pages) >= 12) == talks
    assert uc.mem_read(AUTO, 1)[0] == (0 if talks else AUTO_TALK)
    assert called == ["objects", "field"]


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_talking_in_3d_writes_down_what_the_script_does():
    """setflag 0x123; msgbox; clearflag 0x124: both once each time it is read, by the game's own routines."""
    from unicorn import UC_HOOK_CODE, arm_const as a

    sign, keys, boxes = _sign(b"\x29\x23\x01\x2a\x24\x01" + SAY)
    wrote = []

    def town(uc, head):
        sign(uc, head)
        for name, back in (("set", 0x50), ("clear", 0x28)):
            at = (head[12] & ~1) - back
            uc.hook_add(UC_HOOK_CODE, lambda uc, at, size, name: wrote.append(
                (name, uc.reg_read(a.UC_ARM_REG_R0), 126 | 0x4000 in boxes)), name, at, at)
    _engine_field(builds.resolve("BPRF"), keys, town=town)
    read = sum(was != 126 | 0x4000 == now for was, now in zip(boxes, boxes[1:]))     # the pad may ask again
    assert read >= 1
    assert wrote == [("set", 0x123, True), ("clear", 0x124, True)] * read


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_leaves_no_map_edge_to_be_crossed_twice():
    """gCamera.active is still set after a map's edge. The game's update moved everyone by a map's length again,
    and the player stood among the trees of Route 1."""
    from unicorn import UC_HOOK_CODE

    active = []

    def town(uc, head):
        camera = head[5] - 0x20
        uc.mem_write(camera, struct.pack("<Iii", 1, 0, 40))
        at = head[14] & ~1
        uc.hook_add(UC_HOOK_CODE, lambda uc, *_: active.append(uc.mem_read(camera, 1)[0]), None, at, at)
    _engine_field(builds.resolve("BPRF"), lambda n: START if n >= 4 else 0, town=town)
    assert active == [0]


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("value, starts", [(3, True), (4, False)])
def test_kanto3d_hands_a_step_onto_a_waiting_script_to_the_game(value, starts):
    AUTO_STEP, UP, VAR = 5, 0x0040, 0x02039000

    def town(uc, head):                                         # a script on (8,8), when variable 0x4050 is 3
        uc.mem_write(0x08500300, struct.pack("<hhBxHHxxI", 1, 1, 3, 0x4050, 3, SCRIPT))
        uc.mem_write(0x08500320, struct.pack("<4B4I", 0, 0, 1, 0, 0, 0, 0x08500300, 0))
        uc.mem_write(head[4] + 4, struct.pack("<I", 0x08500320))
        uc.mem_write(head[5] + 0xB, b"\x33")
        uc.mem_write((head[12] & ~1) - 0x27C, struct.pack("<HHI", 0x4800, 0x4770, VAR))     # GetVarPointer
        uc.mem_write(VAR, struct.pack("<H", value))
    uc, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: START if n >= 60 else UP if n >= 2 else 0, town=town)
    assert uc.mem_read(AUTO, 1)[0] == (AUTO_STEP if starts else 0)
    assert (len(pages) < 60) == starts


SHOT = 0x08F70000                       # struct Shot of asm/rom/kanto3d-fight.h
BATTLE = b"\x5a\x5c\x03" + struct.pack("<HHI", 5, 0, TEXT)      # faceplayer, trainerbattle_no_intro


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("script, writes, taken", [(BATTLE, True, True), (BATTLE, False, False), (b"\x5a\x02", True, False)])
def test_kanto3d_takes_a_picture_of_the_place_only_for_a_battle(script, writes, taken):
    """Of a script that comes to a battle; and where nothing writes the ROM, the battle is left as it was."""
    AUTO_STEP, UP, VAR = 5, 0x0040, 0x02039000

    def town(uc, head):
        uc.rom_writes = writes
        uc.mem_write(SHOT - 4096, b"\xff" * 0x20000)
        uc.mem_write(SCRIPT, script.ljust(700, b"\0"))
        uc.mem_write(0x08500300, struct.pack("<hhBxHHxxI", 1, 1, 3, 0x4050, 3, SCRIPT))
        uc.mem_write(0x08500320, struct.pack("<4B4I", 0, 0, 1, 0, 0, 0, 0x08500300, 0))
        uc.mem_write(head[4] + 4, struct.pack("<I", 0x08500320))
        uc.mem_write(head[5] + 0xB, b"\x33")
        uc.mem_write((head[12] & ~1) - 0x27C, struct.pack("<HHI", 0x4800, 0x4770, VAR))     # GetVarPointer
        uc.mem_write(VAR, struct.pack("<H", 3))
    uc, _, _, _ = _engine_field(builds.resolve("BPRF"), lambda n: START if n >= 60 else UP if n >= 2 else 0, town=town)
    assert uc.mem_read(AUTO, 1)[0] == AUTO_STEP
    tiles = bytes(uc.mem_read(SHOT, 36 * 14 * 32))
    assert uc.mem_read(SHOT + len(tiles), 4) == (b"SHOT" if taken else b"\xff" * 4)
    assert (len(set(tiles)) > 8) == taken
    assert bytes(uc.mem_read(SHOT - 4096, 4096)) == b"\xff" * 4096     # and not a byte outside its five blocks
    assert bytes(uc.mem_read(SHOT + 5 * 4096, 4096)) == b"\xff" * 4096


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_floor_stays_right_among_more_metatiles_than_it_has_textures_for():
    """A green square among 90 kinds of orange floor, with room for 54: walking it wiped the table of those in use."""
    w, h, kinds = 90, 48, 90

    def town(uc, head):
        cells = [1 | 1 << 10 if x in (0, w - 1) or y in (0, h - 1) else 2 if 40 <= x <= 54 and 10 <= y <= 28 else 3 + (x * 7 + y * 11) % kinds
                 for y in range(h) for x in range(w)]
        uc.mem_write(0x02028000, struct.pack(f"<{w * h}H", *cells))
        uc.mem_write(builds.resolve("BPRF").vmap, struct.pack("<iiI", w, h, 0x02028000))
        metatiles = [0] * 8 + [1 | 1 << 12] * 8 + [2 | 2 << 12] * 8
        for k in range(kinds):                                  # four tiles of fifteen: a picture of its own each
            metatiles += [3 + (k // 15 ** i) % 15 | 1 << 12 for i in range(4)] * 2
        uc.mem_write(0x02030000, struct.pack(f"<{len(metatiles)}H", *metatiles))
        for i in range(15):
            uc.mem_write(0x06000000 + 32 * (3 + i), bytes([0x11 * (i + 1)]) * 32)
        uc.mem_write(0x02038040 + 12, struct.pack("<I", 0x02030000))
        uc.mem_write(head[5] + 0x10, struct.pack("<hh", 44, 24))
        uc.mem_write(0x02025000, struct.pack("<hh", 37, 17))
        uc.mem_write(head[5] + 0x24 + 0x10, struct.pack("<hh", 8, 20))      # the NPC out of the way
        uc.mem_write(0x02038000, struct.pack("<ii", w - 15, h - 14))

    LEFT, UP = 0x0020, 0x0040
    uc, head, pages, _ = _engine_field(
        builds.resolve("BPRF"), lambda n: LEFT if 2 <= n < 30 else UP if 34 <= n < 95 else START if n >= 97 else 0, town=town)
    x, y = struct.unpack("<hh", uc.mem_read(head[5] + 0x10, 4))
    assert abs(x - 44) + abs(y - 24) >= 3                         # it walked
    for _, page, palette in pages[30:]:
        assert {palette[page[240 * 78 + x]] for x in range(100, 140)} == {0x03E0}   # and green underfoot all the way


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_flyover_fits_the_largest_map():
    """135x54 cells, and the heap the field leaves there: the views took too much of it once."""
    def town(uc, head):
        w, h = 135, 54
        cells = [1 | 1 << 10 if x in (0, w - 1) or y in (0, h - 1) else 2 for y in range(h) for x in range(w)]
        uc.mem_write(0x02028000, struct.pack(f"<{w * h}H", *cells))
        uc.mem_write(builds.resolve("BPRF").vmap, struct.pack("<iiI", w, h, 0x02028000))
    _, _, pages, _ = _engine_field(builds.resolve("BPRF"), lambda n: START if n >= 4 else 0, GO_FLY, town, 103072)
    assert len(pages) >= 4


def _call(uc, at, r0):
    from unicorn import arm_const as a
    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_R0, r0)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | (1 << 5))
    uc.emu_start(at | 1, STOP, count=2_000_000)
    assert uc.reg_read(a.UC_ARM_REG_PC) == STOP


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("build", builds.BUILDS.values(), ids=lambda b: f"{b.game_code}{b.version}")
def test_kanto3d_tilt_leans_the_live_field_and_puts_everything_back(build):
    uc, head, _, _, heap = _field(build)
    u16 = lambda at: struct.unpack("<H", uc.mem_read(at, 2))[0]
    u32 = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]
    pad = lambda keys: uc.mem_write(0x04000130, struct.pack("<H", 0x03FF & ~keys))
    regs = [0x7F60, 0, 0, 0, 0x1F08, 0x1D41, 0x1C42, 0x1E43] + [0] * 8
    uc.mem_write(0x03000000, struct.pack("<16H", *regs))        # sGpuRegBuffer
    uc.mem_write(0x04000000, struct.pack("<16H", *regs))
    uc.mem_write(build.gmain + 0x38, struct.pack("<4H", 0x0200, 0, 0, 0) * 128)
    vram = bytes(uc.mem_read(0x06000000, 0x3400))

    def frame(keys=0):
        pad(keys)
        uc.mem_write(0x040000BA, bytes(2))                      # the hook stops our DMA first
        _call(uc, 0x08F40048, 1)
    frame(0x0102)                                               # R+B
    for _ in range(40):
        frame()
    assert uc.mem_read(VIEW + 2, 2) == bytes((1, 1))            # level 1, live
    assert u32(build.gmain) == build.cb1_overworld | 1          # and the game runs on
    assert u16(0x04000000) == 0x7F60 & 0xE0F8 | 0x1D02
    assert u16(0x040000BA) == 0xA660 and u32(0x040000B4) == 0x04000020
    table = u32(0x040000B0)
    scale = [struct.unpack("<H", uc.mem_read(table + 32 * row, 2))[0] for row in range(158)]
    assert scale == sorted(scale, reverse=True) and scale[0] > 0x130 > 0x100 > scale[-1]    # farther at the top
    free = struct.unpack("<HHIII", uc.mem_read(0x02000000, 16))
    assert free[0] == 0 and free[4] != 0x02000000               # our block sits behind the free one
    taken = struct.unpack("<HHIII", uc.mem_read(free[4], 16))
    assert taken[:2] == (1, 0xA3A3) and taken[3:] == (0x02000000, 0x02000000)
    assert bytes(uc.mem_read(0x06000000, 0x3400)) != vram

    # A field move's cut-in is unpacked over our state: flat until its script lets go of the player
    uc.mem_write(head[8], b"\x01")
    uc.mem_write(0x0201C000, b"\x11" * 0x800)
    for _ in range(12):
        frame()
        assert uc.mem_read(VIEW + 3, 1)[0] == 0
        assert bytes(uc.mem_read(0x0201C000, 0x800)) == b"\x11" * 0x800
    assert bytes(uc.mem_read(0x06000000, 0x3400)) == vram
    uc.mem_write(head[8], b"\x00")
    for _ in range(40):
        frame()
    assert uc.mem_read(VIEW + 2, 2) == bytes((1, 1))

    for _ in range(2):                                          # steeper, then flat
        frame(0x0102)
        frame()
    for _ in range(40):
        frame()
    assert uc.mem_read(VIEW + 2, 2) == bytes(2)
    assert bytes(uc.mem_read(0x06000000, 0x3400)) == vram
    assert bytes(uc.mem_read(0x04000000, 2)) == struct.pack("<H", 0x7F60)
    assert bytes(uc.mem_read(0x04000008, 24)) == struct.pack("<12H", *regs[4:])
    assert bytes(uc.mem_read(0x02000000, 16)) == heap


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_tilt_draws_identical_tiles_once():
    """Lavender Town has more combinations of tiles than an affine background can hold, but not more pictures."""
    build = builds.resolve("BPRF")
    uc, *_ = _field(build)
    uc.mem_write(build.gmain + 0x38, struct.pack("<4H", 0x0200, 0, 0, 0) * 128)
    uc.mem_write(0x02038080 + 16 * 3, struct.pack("<8H", *[3 | 2 << 12] * 8))   # the floor's twin
    uc.mem_write(0x06000060, bytes(uc.mem_read(0x06000040, 32)))
    for x in range(1, 15):
        uc.mem_write(0x02031DF8 + 2 * (16 * 8 + x), struct.pack("<H", 3))
    for i in range(40):
        uc.mem_write(0x04000130, struct.pack("<H", 0x03FF & ~(0 if i else 0x0102)))
        uc.mem_write(0x040000BA, bytes(2))
        _call(uc, 0x08F40048, 1)
    shown = set(uc.mem_read(0x0600D000, 0x1000))
    assert len(shown) == 3                                      # nothing, a wall, the floor
    pictures = {bytes(uc.mem_read(0x06008000 + 64 * t, 64)) for t in shown}
    assert len(pictures) == 3


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("scanline_effect, frames", [(True, 1), (False, 70)])
def test_kanto3d_way_out_never_leaves_the_field_hidden(scanline_effect, frames):
    """The camera cannot come up in a dark cave (its circle of light owns DMA0) nor with a full heap."""
    uc, *_ = _field(builds.BPRF)
    uc.mem_write(0x03000000, struct.pack("<H", 0x7F60))
    uc.mem_write(0x02000000, struct.pack("<HHIII", 1, 0xA3A3, 0x1BFF0, 0x02000000, 0x02000000))
    uc.mem_write(VIEW, struct.pack("<H7B", 0x4B33, 0, 0, 2, 0, 0, 0, 64))       # FLIP_OUT
    uc.mem_write(0x04000130, struct.pack("<H", 0x03FF))
    for _ in range(frames):
        uc.mem_write(0x040000BA, struct.pack("<H", 0xA640 if scanline_effect else 0))
        _call(uc, 0x08F40048, 1)
    assert struct.unpack("<H", uc.mem_read(0x04000000, 2))[0] == 0x7F60
    assert uc.mem_read(VIEW + 4, 1)[0] == 0


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("keys, go", [(0x0104, 1), (0x0108, GO_FLY)])
def test_kanto3d_chords_take_callback1_only_in_an_idle_field(keys, go):
    build = builds.BPRF
    uc, head, *_ = _field(build)
    uc.mem_write(0x04000130, struct.pack("<H", 0x03FF & ~keys))
    cb1 = lambda: struct.unpack("<I", uc.mem_read(build.gmain, 4))[0]
    uc.mem_write(head[8], b"\x01")                              # a script holds the field
    _call(uc, 0x08F40048, 1)
    assert cb1() == build.cb1_overworld | 1
    uc.mem_write(head[8], b"\x00")
    uc.mem_write(VIEW, bytes(0x20))
    _call(uc, 0x08F40048, 1)
    assert 0x08F40000 < cb1() < 0x09000000
    assert uc.mem_read(VIEW + 5, 1)[0] == go
    assert uc.mem_read(head[10], 1)[0] == 1                     # Help System suppressed


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("loaded, live, check, expected", [
    (True, 1, 0, [("game", 0), ("ours", 1)]), (True, 0, 1, [("game", 0xA660), ("ours", 0)]),
    (False, 1, 0, [("game", 0xA660)])])
def test_kanto3d_resident_hook_runs_the_games_handler_then_the_tail(loaded, live, check, expected):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, arm_const as a

    build = builds.BPRF
    blob, entry_off, _ = bs.resident_blob("kanto3d-hook", build=build)
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x04000000, 0x1000),
                       (0x08000000, 0x1000), (0x08F40000, 0x1000)):
        uc.mem_map(base, size)
    uc.mem_write(ns.RESIDENT_BASE, blob)
    uc.mem_write(build.vblank_intr, bytes.fromhex("7047"))
    uc.mem_write(0x08F40000, b"PK3D" if loaded else b"\xff" * 4)
    uc.mem_write(0x08F40048, bytes.fromhex("7047"))
    uc.mem_write(VIEW + 3, bytes((live,)))
    uc.mem_write(0x040000BA, struct.pack("<H", 0xA660))
    uc.mem_write(build.gmain + 0x1C, struct.pack("<H", check))
    ran = []
    uc.hook_add(UC_HOOK_CODE, lambda uc, *_: ran.append(
        ("game", struct.unpack("<H", uc.mem_read(0x040000BA, 2))[0])), None, build.vblank_intr, build.vblank_intr)
    uc.hook_add(UC_HOOK_CODE, lambda uc, *_: ran.append(("ours", uc.reg_read(a.UC_ARM_REG_R0))),
                None, 0x08F40048, 0x08F40048)
    _call(uc, ns.RESIDENT_BASE + entry_off, 0)
    assert ran == expected


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_without_wild_pokemon_beside_a_small_mod():
    from unicorn import arm_const as a

    build, mod = builds.BPRF, library.bundled()["pocket-nurse"]
    rom = bytearray(b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK))
    image = resident.Program.loads(mod.program).image(3, mod.id, build)
    at = resident.slot_base(3) - bs.ROM_BASE
    rom[at:at + len(image)] = image
    host, client = session(kanto3d_transfer.Kanto3DTransferServer(
        kanto3d_transfer.bundled_payload("default"), (True,)), b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: bytes(rom)}
    drive(host, client, ticks=500_000)
    word = lambda at: struct.unpack("<I", client.machine.uc.mem_read(at, 4))[0]
    blob, entry, original = bs.resident_blob("kanto3d-hook+noencounter", build=build)
    assert word(build.intr_vblank) == resident.HOOK_ENTRY
    assert word(resident.HOOK_ORIGINAL) == ns.RESIDENT_BASE + entry | 1

    code = bs.build_install_resident("kanto3d-hook+noencounter", build=build)
    machine = bs._Machine(code, memory={build.intr_vblank: struct.pack("<I", build.vblank_intr | 1),
                                        build.vblank_intr & ~1: bytes.fromhex("7047")}, build=build)
    machine.call()
    uc = machine.uc
    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | (1 << 5))
    uc.emu_start(ns.RESIDENT_BASE + entry | 1, STOP, count=1000)
    flag = build.ewram.get("flag", 0x020386D8)                      # sWildEncountersDisabled
    assert uc.mem_read(flag, 1)[0] == 1


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_rom_call_sends_the_current_return_value():
    address = bs.ROM_BASE + 0x1000

    class CallServer(kanto3d_transfer.Kanto3DTransferServer):
        def _script(self):
            first = yield from self._call(address)
            second = yield from self._call(address + 4)
            self.answers = (first, second)
            yield from self._finished()

    server = CallServer(kanto3d_transfer.bundled_payload("default"))
    host, client = session(server, b"\xff" * 0x20000)
    # Two Thumb functions: movs r0, #42 or #73, then bx lr.
    client.rom_stubs = {address: bytes.fromhex("2a20704749207047")}
    drive(host, client, stop=lambda: server.done)
    assert server.answers == (42, 73)


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_transfer_writes_tail_installs_hook_binds_mom_and_resumes():
    payload = kanto3d_transfer.bundled_payload("default")
    empty_rom = b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK)

    # First session: writes blocks, installs R+SELECT resident hook, binds Mom in one session
    server = kanto3d_transfer.Kanto3DTransferServer(payload)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: empty_rom}
    drive(host, client, ticks=500_000)

    assert server.outcome == "ready"
    assert client.result == mg_script.CLI_MSG_BUFFER_SUCCESS
    assert not client.rebooted
    assert len(client.activation_scripts) == 1
    assert bytes(client.machine.uc.mem_read(0x08F40000, 4)) == b"PK3D"

    # Second session on the same ROM copy skips all blocks already present
    rom_copy = bytes(client.machine.uc.mem_read(bs.ROM_BASE, len(empty_rom)))
    server2 = kanto3d_transfer.Kanto3DTransferServer(payload)
    host2, client2 = session(server2, b"\xff" * 0x20000)
    client2.rom_stubs = {bs.ROM_BASE: rom_copy}
    drive(host2, client2, ticks=500_000)

    assert server2.outcome == "ready"
    assert server2.written == 0
    assert client2.result == mg_script.CLI_MSG_BUFFER_SUCCESS
