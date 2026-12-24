"""Offline verification for the FRLG Bad Apple!! player (asm/bad-apple.s), Mom Mystery Gift,
and single-session Switch Mystery Gift transfer (BadAppleTransferServer)."""

import shutil
import struct

import pytest

from pokeldn.frlg.gift import bad_apple_transfer, gift_registry, mg_script, rom_transfer
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.rom import buffer_script as bs, native_script as ns
from test_save_transfer import drive, session
from tools.frlg import bad_apple as ba

STOP = 0x02030000


def test_bad_apple_gift_builds_and_registers():
    dist = gift_registry.GIFT_REGISTRY.build_distribution(wce.GIFT_BAD_APPLE)
    assert dist.card
    assert dist.ram_script or dist.mevent_payload or dist.client_scripts
    assert len(wce.BAD_APPLE_GUARD_STUB) == 24


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_guard_stub_returns_cleanly_when_rom_tail_unloaded():
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, arm_const as a

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x02000000, 0x40000)
    uc.mem_map(0x03000000, 0x8000)
    uc.mem_map(ba.ROM_LOAD_ADDR, 0x1000)
    uc.mem_write(ba.ROM_LOAD_ADDR, b"\xff" * 0x1000)
    uc.mem_write(ns.SCRATCH, wce.BAD_APPLE_GUARD_STUB)

    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | (1 << 5))
    uc.emu_start(ns.SCRATCH | 1, STOP, count=1000)
    assert uc.reg_read(a.UC_ARM_REG_PC) == STOP


def _make_synthetic_payload(mode):
    code = ba.assemble_player()
    if mode == ba.MODE_COMPACT:
        f0 = bytes(255 if ((x + y) & 1) else 0 for y in range(ba.CMP_PIX_H) for x in range(ba.CMP_PIX_W))
        f1 = bytes([255] * (ba.CMP_PIX_W * ba.CMP_PIX_H))
        xors = ba.pack_frames_compact([f0, f1])
        chunk_fr = ba.CMP_CHUNK_FRAMES
    else:
        f0 = bytes(255 if ((x + y) & 1) else 0 for y in range(ba.HQ_PIX_H) for x in range(ba.HQ_PIX_W))
        f1 = bytes([255] * (ba.HQ_PIX_W * ba.HQ_PIX_H))
        xors = ba.pack_frames_hq([f0, f1])
        chunk_fr = ba.HQ_CHUNK_FRAMES
    v_chunk = ba.gba_lz77_compress(b"".join(xors))
    # Two LZ77 audio chunks chained via 0x88 -> tests multi-chunk audio decompression too
    a0 = ba.gba_lz77_compress(bytes([0x81, 0x00, 0x06, 0x83, 0x80, 0x05, 0x01, 0x88]))
    a1 = ba.gba_lz77_compress(bytes([0x85, 0x00, 0x04, 0x87, 0xD1, 0x57, 0x05, 0x80]))
    return ba.pack_payload(code, [v_chunk], 2, [a0, a1], mode=mode,
                           chunk_frames=chunk_fr, vblanks_per_frame=4)


@pytest.mark.parametrize("mode", [ba.MODE_COMPACT, ba.MODE_HQ])
@pytest.mark.skipif(
    not bs.emulation_available() or not shutil.which("arm-none-eabi-as"),
    reason="needs unicorn and arm-none-eabi-as",
)
def test_bad_apple_player_renders_plays_psg_and_restores_overworld(mode):
    from unicorn import (
        Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_INTR, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
        arm_const as a,
    )

    payload = _make_synthetic_payload(mode)

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x02000000, 0x40000)
    uc.mem_map(0x03000000, 0x8000)
    uc.mem_map(0x04000000, 0x1000)
    uc.mem_map(0x05000000, 0x1000)
    uc.mem_map(0x06000000, 0x18000)
    uc.mem_map(ba.ROM_LOAD_ADDR, len(payload))
    uc.mem_write(ba.ROM_LOAD_ADDR, payload)
    uc.mem_write(ns.SCRATCH, wce.BAD_APPLE_GUARD_STUB)

    orig_tiles = bytes((i * 37 + 11) & 0xFF for i in range(512))
    orig_map = bytes((i * 13 + 7) & 0xFF for i in range(2048))
    orig_pal = bytes((i * 29 + 3) & 0xFF for i in range(32))
    orig_pal0 = 0x4321
    uc.mem_write(0x0600C000, orig_tiles)
    uc.mem_write(0x0600F800, orig_map)
    uc.mem_write(0x050001E0, orig_pal)
    uc.mem_write(0x05000000, struct.pack("<H", orig_pal0))
    orig_io = {
        0x04000000: 0x1F40, 0x04000008: 0x1E08, 0x04000050: 0x0041,
        0x04000080: 0x0000, 0x04000082: 0x9A0E, 0x04000084: 0x0080, 0x04000208: 0x0001,
    }
    for addr, val in orig_io.items():
        uc.mem_write(addr, struct.pack("<H", val))
    uc.mem_write(0x04000130, struct.pack("<H", 0x03FF))

    obs = {"vcount_reads": 0, "swi11": 0, "psg_writes": 0, "mid_nonzero_tiles": 0}

    def on_read(uc, access, addr, size, val, ud):
        if addr == 0x04000006:
            v = 160 if (obs["vcount_reads"] & 1) else 0
            obs["vcount_reads"] += 1
            if v == 160 and obs["vcount_reads"] == 12:
                sb = uc.mem_read(0x0600F800, 2048)
                # In Cutout default (style 0), lit frame 1 (all white) writes transparent tile 0xF000
                # while pillarboxes hold solid black 0xF00F!
                obs["mid_nonzero_tiles"] = sum(
                    1 for i in range(0, 2048, 2) if int.from_bytes(sb[i:i + 2], "little") == 0xF000
                )
            uc.mem_write(0x04000006, struct.pack("<H", v))

    def on_write(uc, access, addr, size, val, ud):
        if 0x04000060 <= addr <= 0x0400007E:
            obs["psg_writes"] += 1

    def on_intr(uc, intno, ud):
        src = uc.reg_read(a.UC_ARM_REG_R0)
        dst = uc.reg_read(a.UC_ARM_REG_R1)
        hdr = bytes(uc.mem_read(src, 4))
        assert hdr[0] == 0x10
        out_len = hdr[1] | (hdr[2] << 8) | (hdr[3] << 16)
        p = src + 4
        out = bytearray()
        while len(out) < out_len:
            flags = uc.mem_read(p, 1)[0]; p += 1
            for bit in range(8):
                if len(out) >= out_len:
                    break
                if flags & (0x80 >> bit):
                    b1, b2 = uc.mem_read(p, 2); p += 2
                    length = (b1 >> 4) + 3
                    disp = ((b1 & 0x0F) << 8) | b2
                    for _ in range(length):
                        out.append(out[len(out) - disp - 1])
                else:
                    out.append(uc.mem_read(p, 1)[0]); p += 1
        uc.mem_write(dst, bytes(out))
        obs["swi11"] += 1

    uc.hook_add(UC_HOOK_MEM_READ, on_read, begin=0x04000006, end=0x04000007)
    uc.hook_add(UC_HOOK_MEM_WRITE, on_write, begin=0x04000060, end=0x0400007F)
    uc.hook_add(UC_HOOK_INTR, on_intr)

    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | (1 << 5))
    uc.emu_start(ns.SCRATCH | 1, STOP, count=2_000_000)

    assert uc.reg_read(a.UC_ARM_REG_PC) == STOP
    assert obs["swi11"] == 3  # audio chunk 0 + video chunk 0 + audio chunk 1
    assert obs["psg_writes"] >= 8
    assert obs["mid_nonzero_tiles"] == 28 * 20
    assert bytes(uc.mem_read(0x0600C000, 512)) == orig_tiles
    assert bytes(uc.mem_read(0x0600F800, 2048)) == orig_map
    assert bytes(uc.mem_read(0x050001E0, 32)) == orig_pal
    assert struct.unpack("<H", uc.mem_read(0x05000000, 2))[0] == orig_pal0
    for addr, val in orig_io.items():
        assert struct.unpack("<H", uc.mem_read(addr, 2))[0] == val


@pytest.mark.skipif(
    not bs.emulation_available() or not shutil.which("arm-none-eabi-as"),
    reason="needs unicorn and arm-none-eabi-as",
)
def test_bad_apple_transfer_writes_tail_binds_mom_and_resumes_cleanly():
    payload = _make_synthetic_payload(ba.MODE_COMPACT)
    # Pad to 3 blocks (12 KiB) to exercise multi-block survey + write + verify + mevent
    payload = payload.ljust(3 * 0x1000, b"\xaa")
    empty_rom = b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK)

    # First session: writes all 3 tail blocks and binds Mom's RAM script in one session
    server = bad_apple_transfer.BadAppleTransferServer(payload)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: empty_rom}
    drive(host, client, ticks=500_000)

    assert server.outcome == "ready"
    assert client.result == mg_script.CLI_MSG_BUFFER_SUCCESS
    assert not client.rebooted
    assert len(client.activation_scripts) == 1
    written_rom = bytes(client.machine.uc.mem_read(ba.ROM_LOAD_ADDR, len(payload)))
    assert written_rom == payload

    # Second session on the same ROM copy: skips all 3 blocks already present
    rom_copy = bytes(client.machine.uc.mem_read(bs.ROM_BASE, len(empty_rom)))
    server2 = bad_apple_transfer.BadAppleTransferServer(payload)
    host2, client2 = session(server2, b"\xff" * 0x20000)
    client2.rom_stubs = {bs.ROM_BASE: rom_copy}
    drive(host2, client2, ticks=500_000)

    assert server2.outcome == "ready"
    assert server2.written == 0
    assert client2.result == mg_script.CLI_MSG_BUFFER_SUCCESS


def test_bundled_payloads_are_valid():
    from pokeldn.frlg.mods import library
    compact = bad_apple_transfer.bundled_payload("compact")
    assert compact[:4] == b"BADA"
    assert 1 <= len(bad_apple_transfer.payload_blocks(compact)) <= 20
    hq = bad_apple_transfer.bundled_payload("hq")
    assert hq[:4] == b"BADA"
    assert 20 <= len(bad_apple_transfer.payload_blocks(hq)) <= bad_apple_transfer.MAX_BLOCKS
    assert struct.unpack_from("<I", hq, ba.HDR_OFF + 24)[0] == ba.MODE_HQ
    assert library.bundled()["bad-apple"].manifest.program == "bad-apple"
