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
SOUND_STUB = 0x02030100


def test_kanto3d_gift_preset_and_bundled_payload():
    dist = gift_registry.GIFT_REGISTRY.build_distribution(wce.GIFT_KANTO3D)
    assert dist.card
    assert dist.ram_script or dist.mevent_payload or dist.client_scripts
    assert len(wce.KANTO3D_GUARD_STUB) == 24
    assert builder.PRESET["kanto3d"].args == ("--kanto3d", "default")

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


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_engine_renders_textured_3d_npcs_and_restores_overworld():
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_READ, UC_HOOK_CODE, arm_const as a

    build = builds.BPRF
    raw = kanto3d_transfer.patch_header_for_build(kanto3d_transfer.bundled_payload("default"), build)
    # Point sound_main in header to our local THUMB `bx lr` stub so we can count calls cleanly
    patched = bytearray(raw)
    struct.pack_into("<I", patched, 32, SOUND_STUB | 1)
    payload = bytes(patched)

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x02000000, 0x40000)
    uc.mem_map(0x03000000, 0x8000)
    uc.mem_map(0x04000000, 0x1000)
    uc.mem_map(0x05000000, 0x1000)
    uc.mem_map(0x06000000, 0x18000)
    rom_size = ((len(payload) + 0xFFF) // 0x1000) * 0x1000
    uc.mem_map(0x08F40000, rom_size)
    uc.mem_write(0x08F40000, payload)
    uc.mem_write(ns.SCRATCH, wce.KANTO3D_GUARD_STUB)
    # THUMB `bx lr` at SOUND_STUB
    uc.mem_write(SOUND_STUB, bytes.fromhex("7047"))

    # Setup mock FRLG overworld in EWRAM/IWRAM/VRAM
    # 1. VMap (16x16 room: border walls collision=1 metatile=1, interior floor collision=0 metatile=2)
    vmap_data_addr = 0x02031DF8
    grid = []
    for y in range(16):
        for x in range(16):
            if x == 0 or y == 0 or x == 15 or y == 15 or (x == 8 and y == 10):
                grid.append(1 | (1 << 10))  # solid wall metatile 1
            else:
                grid.append(2)              # walkable floor metatile 2
    uc.mem_write(vmap_data_addr, struct.pack(f"<{len(grid)}H", *grid))
    uc.mem_write(build.vmap, struct.pack("<iiI", 16, 16, vmap_data_addr))

    # 2. MapHeader -> MapLayout -> primaryTileset -> metatiles
    layout_addr = 0x02038000
    tileset_addr = 0x02038040
    metatiles_addr = 0x02038080
    # Metatile 0: empty, Metatile 1: tile 1 pal 1, Metatile 2: tile 2 pal 2
    mt_entries = [0] * 8 + [1 | (1 << 12)] * 8 + [2 | (2 << 12)] * 8
    uc.mem_write(metatiles_addr, struct.pack(f"<{len(mt_entries)}H", *mt_entries))
    uc.mem_write(tileset_addr, struct.pack("<BBHIIIII", 0, 0, 0, 0, 0, metatiles_addr, 0, 0))
    uc.mem_write(layout_addr, struct.pack("<iiIIII", 16, 16, 0, 0, tileset_addr, tileset_addr))
    uc.mem_write(0x02036DF8, struct.pack("<I", layout_addr))
    uc.mem_write(0x02036DF8 + 0x17, bytes([1]))  # MAP_TYPE_TOWN (outdoor)

    # 3. BG VRAM tiles 1 (brick pattern) & 2 (grass pattern) + BG palettes 1 & 2
    uc.mem_write(0x06000000 + 32, bytes([0x12] * 32))
    uc.mem_write(0x06000000 + 64, bytes([0x34] * 32))
    for i in range(16):
        uc.mem_write(0x05000000 + (16 + i) * 2, struct.pack("<H", 0x021F - i))  # warm wall colors
        uc.mem_write(0x05000000 + (32 + i) * 2, struct.pack("<H", 0x03E0))      # green grass

    # 4. Player (obj 0 at 8,7 facing DOWN) + NPC (obj 1 at 8,9, sprite 1)
    uc.mem_write(0x02037074 + 5, bytes([0]))
    obj0 = bytearray(0x24)
    obj0[0] = 1  # active
    struct.pack_into("<hh", obj0, 0x10, 8, 7)
    obj0[0x18] = 1  # facing DOWN
    obj1 = bytearray(0x24)
    obj1[0] = 1
    obj1[4] = 1  # spriteId = 1
    struct.pack_into("<hh", obj1, 0x10, 8, 9)
    uc.mem_write(0x02036E34, bytes(obj0) + bytes(obj1))
    # Sprite 1 OAM: 16x16 square (shape=0, size=1), tile 4, pal 0
    uc.mem_write(0x0202063C + 0x44, struct.pack("<HHH", 0x0000, 0x4000, 0x0004))
    uc.mem_write(0x06010000 + 4 * 32, bytes([0x55] * 128))
    uc.mem_write(0x05000200 + 5 * 2, struct.pack("<H", 0x7C1F))  # magenta NPC

    # 5. Original VRAM / Palettes / IO to verify exact restore on exit
    orig_sb = bytes((i * 17 + 5) & 0xFF for i in range(8192))
    orig_obj = bytes((i * 23 + 9) & 0xFF for i in range(4224))
    orig_pal13_15 = bytes((i * 31 + 3) & 0xFF for i in range(96))
    uc.mem_write(0x0600E000, orig_sb)
    uc.mem_write(0x06010000, orig_obj)
    uc.mem_write(0x050001A0, orig_pal13_15)
    orig_vblank_cb = 0x08059999
    uc.mem_write(build.gmain + 0x0C, struct.pack("<I", orig_vblank_cb))
    uc.mem_write(0x04000000, struct.pack("<H", 0x1F40))  # Mode 0
    uc.mem_write(0x04000050, struct.pack("<H", 0x0041))
    uc.mem_write(0x04000130, struct.pack("<H", 0x03FF))  # no keys held

    obs = {"vcount": 0, "frames": 0, "sound_calls": 0, "dispcnt_3d": 0, "nonzero_m4": 0, "bg2x_vals": set()}

    def on_read(uc, access, addr, size, val, ud):
        if addr == 0x04000006:
            v = 160 if (obs["vcount"] & 1) else 0
            obs["vcount"] += 1
            uc.mem_write(0x04000006, struct.pack("<H", v))

    def on_code(uc, addr, size, ud):
        if addr == SOUND_STUB:
            obs["sound_calls"] += 1
            obs["frames"] += 1
            obs["dispcnt_3d"] = struct.unpack("<H", uc.mem_read(0x04000000, 2))[0]
            obs["bg2x_vals"].add(struct.unpack("<i", uc.mem_read(0x04000028, 4))[0])
            if obs["frames"] == 1:
                fb = uc.mem_read(0x0600A000, 120 * 240)
                obs["nonzero_m4"] = sum(1 for b in fb if b != 0)
                # Frame 2: walk forward + turn right
                uc.mem_write(0x04000130, struct.pack("<H", 0x03FF & ~(0x0040 | 0x0010)))
            elif obs["frames"] >= 2:
                # Frame 3: press B to exit cleanly
                uc.mem_write(0x04000130, struct.pack("<H", 0x03FF & ~0x0002))

    uc.hook_add(UC_HOOK_MEM_READ, on_read, begin=0x04000006, end=0x04000007)
    uc.hook_add(UC_HOOK_CODE, on_code, begin=SOUND_STUB, end=SOUND_STUB + 2)

    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | (1 << 5))
    uc.emu_start(ns.SCRATCH | 1, STOP, count=20_000_000)

    assert uc.reg_read(a.UC_ARM_REG_PC) == STOP
    assert obs["sound_calls"] >= 2
    assert obs["dispcnt_3d"] == 0x0414
    assert obs["nonzero_m4"] > 10000
    assert obs["bg2x_vals"] == {0, 120 << 8}

    # Exact byte-for-byte restore of FRLG overworld state
    assert bytes(uc.mem_read(0x0600E000, 8192)) == orig_sb
    assert bytes(uc.mem_read(0x06010000, 4224)) == orig_obj
    assert bytes(uc.mem_read(0x050001A0, 96)) == orig_pal13_15
    assert struct.unpack("<H", uc.mem_read(0x04000000, 2))[0] == 0x1F40
    assert struct.unpack("<H", uc.mem_read(0x04000050, 2))[0] == 0x0041
    assert struct.unpack("<I", uc.mem_read(build.gmain + 0x0C, 4))[0] == orig_vblank_cb
    assert uc.mem_read(0x0203FF7F, 1)[0] == 0


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_kanto3d_resident_hook_arms_enter_shim_on_lr():
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, arm_const as a

    build = builds.BPRF
    blob, entry_off, _ = bs.resident_blob("kanto3d-hook", build=build)
    hook_addr = ns.RESIDENT_BASE

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x02000000, 0x40000)
    uc.mem_map(0x03000000, 0x8000)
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
    uc.mem_write(build.gmain + 0x2C, struct.pack("<H", 0x0104))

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

    # First session: writes blocks, installs L+R resident hook, binds Mom in one session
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
