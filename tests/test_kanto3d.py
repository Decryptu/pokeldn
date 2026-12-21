"""Offline verification for Kanto 3D (asm/rom/kanto3d.c, asm/resident/kanto3d-hook.s),
Mom Mystery Gift, and single-session Switch LDN transfer (Kanto3DTransferServer)."""

import shutil
import struct

import pytest

from pokeldn.frlg.gift import builder, gift_registry, kanto3d_transfer, mg_script, rom_transfer
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.rom import buffer_script as bs, builds, native_script as ns
from test_save_transfer import drive, session

STOP = 0x02030000


def test_kanto3d_gift_preset_and_bundled_payload():
    dist = gift_registry.GIFT_REGISTRY.build_distribution(wce.GIFT_KANTO3D)
    assert dist.card
    assert dist.ram_script or dist.mevent_payload or dist.client_scripts
    assert len(wce.KANTO3D_GUARD_STUB) == 24
    preset = next(p for p in builder.UNRELEASED if p.key == "kanto3d")
    assert preset.args == ("--kanto3d", "default")

    data = kanto3d_transfer.bundled_payload("default")
    blocks = kanto3d_transfer.payload_blocks(data)
    assert data[:4] == b"PK3D"
    assert 1 <= len(blocks) <= 8

    # Header patching works for every supported FRLG build (Latin + Japanese)
    for code in ("BPRF", "BPRE", "BPGF", "BPGE", "BPRJ", "BPGJ"):
        b = builds.resolve(code)
        patched = kanto3d_transfer.patch_header_for_build(data, b)
        magic, entry, gmain, vmap = struct.unpack_from("<4s3I", patched, 0)
        assert magic == b"PK3D"
        assert entry == 0x08F40041
        assert gmain == b.gmain
        assert vmap == b.vmap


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


def _engine_field(build, keys):
    """The 3D engine in a 16x16 walled town with one NPC two tiles south of the player, run until it
    returns to 2D. `keys(frames)` is what the pad holds once that many pages are shown."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, arm_const as a

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x04000000, 0x1000),
                       (0x05000000, 0x1000), (0x06000000, 0x18000), (0x07000000, 0x1000),
                       (0x08000000, 0x1000000)):
        uc.mem_map(base, size)
    u32 = lambda at: struct.unpack("<I", uc.mem_read(at, 4))[0]
    put = lambda at, fmt, *values: uc.mem_write(at, struct.pack("<" + fmt, *values))

    uc.mem_write(0x08000000, bytes.fromhex("7047") * 0x80000)   # every game routine is `bx lr`
    uc.mem_write(0x08F40000, kanto3d_transfer.patch_header_for_build(
        kanto3d_transfer.bundled_payload("default"), build))

    # One free heap block, and link state that has to survive
    heap = struct.pack("<HHIII", 0, 0xA3A3, 0x1BFF0, 0x02000000, 0x02000000)
    uc.mem_write(0x02000000, heap)
    head = struct.unpack("<16I", kanto3d_transfer.header(build))
    link = [(head[11], kanto3d_transfer.IWRAM_BLOCK), (head[15], kanto3d_transfer.IWRAM_BLOCK_2)]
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
    put(0x02038000, "iiIIII", 16, 16, 0, 0, 0x02038040, 0x02038040)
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
    for _ in range(3000):
        put(0x04000130, "H", 0x03FF & ~keys(len(pages)))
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
    assert bytes(uc.mem_read(0x02000000, 16)) == heap
    return uc, head, pages, called


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
@pytest.mark.parametrize("code", ["BPRF", "BPRE", "BPRJ"])
def test_kanto3d_engine_draws_walks_and_returns_to_the_field(code):
    build = builds.resolve(code)
    # Turned to the west, a few steps, then START
    uc, head, pages, called = _engine_field(
        build, lambda n: 0x0020 if 2 <= n < 30 else 0x0040 if 30 <= n < 60 else 0x0008 if n >= 70 else 0)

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
def test_kanto3d_borrowed_memory_misses_the_stack_and_the_games_variables():
    for build in builds.BUILDS.values():
        head = struct.unpack("<16I", kanto3d_transfer.header(build))
        assert head[11] + kanto3d_transfer.IWRAM_BLOCK <= build.rng
        assert build.vmap + 12 <= head[15]
        assert head[15] + kanto3d_transfer.IWRAM_BLOCK_2 <= build.rfu_send_queue


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_resident_hook_arms_enter_shim_on_r_select():
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, arm_const as a

    build = builds.BPRF
    blob, entry_off, _ = bs.resident_blob("kanto3d-hook", build=build)
    hook_addr = ns.RESIDENT_BASE

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x02000000, 0x40000)
    uc.mem_map(0x03000000, 0x8000)
    uc.mem_map(0x04000000, 0x1000)
    uc.mem_map(0x08000000, 0x1000)
    uc.mem_map(0x08F40000, 0x1000)
    uc.mem_write(hook_addr, blob)
    # Stub VBlankIntr (`bx lr`) at build.vblank_intr
    uc.mem_write(build.vblank_intr, bytes.fromhex("7047"))
    # PK3D magic + `bx lr` stub at 0x08F40040
    uc.mem_write(0x08F40000, b"PK3D")
    uc.mem_write(0x08F40040, bytes.fromhex("7047"))

    # Idle CB1/CB2 overworld with R+SELECT held (0x0104)
    uc.mem_write(build.gmain + 0x00, struct.pack("<I", build.cb1_overworld | 1))
    uc.mem_write(build.gmain + 0x04, struct.pack("<I", build.cb2_overworld | 1))
    uc.mem_write(build.gmain + 0x1C, struct.pack("<H", 0))
    uc.mem_write(0x04000130, struct.pack("<H", 0x03FF & ~0x0104))   # REG_KEYINPUT: pressed reads 0

    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | (1 << 5))
    uc.emu_start((hook_addr + entry_off) | 1, STOP, count=1000)

    assert uc.reg_read(a.UC_ARM_REG_PC) == STOP
    new_cb1 = struct.unpack("<I", uc.mem_read(build.gmain + 0x00, 4))[0]
    assert new_cb1 != (build.cb1_overworld | 1)
    assert uc.mem_read(0x0203F171, 1)[0] == 1  # Help system suppressed

    # Running the armed callback1 shim restores CB1_Overworld and calls 0x08F40041
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.emu_start(new_cb1, STOP, count=1000)
    assert uc.reg_read(a.UC_ARM_REG_PC) == STOP
    restored_cb1 = struct.unpack("<I", uc.mem_read(build.gmain + 0x00, 4))[0]
    assert restored_cb1 == (build.cb1_overworld | 1)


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
