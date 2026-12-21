"""Offline verification for bundled GBADoom E1M1 and standalone homebrew ROM transfers."""

import pytest

from pokeldn.frlg.gift import builder, rom_transfer
from pokeldn.frlg.rom import buffer_script as bs
from test_save_transfer import drive, session


def test_bundled_doom_and_preset():
    doom = rom_transfer.bundled_doom()
    assert len(doom) > 1_000_000
    preset = next(p for p in builder.UNRELEASED if p.key == "doom-e1m1")
    assert "doom-e1m1" not in builder.PRESET
    assert preset.args == ("--rom-transfer", "doom", "--rom-base", "none", "--rom-homebrew")


@pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")
def test_homebrew_rom_transfer_boots_without_librfu_check():
    homebrew = b"DOOM" * 4096  # 16 KiB standalone ROM with no librfu
    empty_rom = b"\xff" * (rom_transfer.BLOCKS * rom_transfer.BLOCK)
    server = rom_transfer.RomTransferServer(
        homebrew, live={0, 1}, base=b"", patch_librfu=False, encoder_process=False)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: empty_rom}
    drive(host, client, ticks=2_000_000, stop=lambda: client.rebooted)

    assert server.outcome == "booted"
    assert client.rebooted
    got = bytes(client.machine.uc.mem_read(bs.ROM_BASE, len(homebrew)))
    assert got == homebrew
