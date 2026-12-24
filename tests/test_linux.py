"""Linux for Mom: the bundled program and kernel, the kernel's boot on the reference machine, the transfer into unused ROM,
and Mom's guard. The boot on the console's own program is in docs/frlg_gift.md, Linux."""

import importlib.util
import pathlib
import random
import shutil
import struct
import subprocess

import pytest

from pokeldn.frlg.gift import builder, doom_transfer, linux_transfer, mg_script, rom_lzma, rom_transfer
from pokeldn.frlg.mods import library
from pokeldn.frlg.gift import wonder_card_events as wce
from pokeldn.frlg.rom import buffer_script as bs, native_script as ns
from test_doom import game_rom, rom_of
from test_save_transfer import drive, session

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIRST = linux_transfer.FIRST_BLOCK
needs_unicorn = pytest.mark.skipif(not bs.emulation_available(), reason="needs unicorn")


def _tool():
    spec = importlib.util.spec_from_file_location("linux_tool", ROOT / "tools" / "frlg" / "linux.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _kernel():
    return linux_transfer.bundled_linux()[linux_transfer.IMAGE_AT:]


@pytest.fixture(scope="module")
def reference(tmp_path_factory):
    """-> run(keys): what the bundled kernel prints on the same CPU built for this computer."""
    compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not compiler:
        pytest.skip("needs a C compiler")
    out = tmp_path_factory.mktemp("linux")
    source = ROOT / "asm" / "rom" / "linux"
    built = subprocess.run([compiler, "-O2", "-w", "-I", source, ROOT / "tools/frlg/linux/reference.c", source / "rv.c", "-o",
                            out / "reference"], capture_output=True)
    if built.returncode:
        pytest.skip("the reference machine does not build here")
    (out / "Image").write_bytes(_tool().relative_calls(_kernel()))

    def run(keys):
        done = subprocess.run([out / "reference", out / "Image", "-n", "60000000", "-k", keys], capture_output=True, timeout=120)
        return done.stdout.decode("utf-8", "replace"), done.stderr.decode()
    return run


def test_the_app_offers_it():
    assert library.bundled()["linux"].manifest.program == "linux"
    assert "--linux" not in builder.UNRELEASED_FLAGS and "linux" not in [p.key for p in builder.UNRELEASED]


def test_the_bundled_linux_is_whole_and_clear_of_its_memory():
    image = linux_transfer.bundled_linux()
    assert image[:4] == bytes.fromhex("020000ea")                       # b begin
    assert FIRST + len(rom_transfer.blocks_of(image)) <= doom_transfer.FIRST_BLOCK < linux_transfer.RAM_BLOCK
    for broken in (image[:-4096], image[:4] + b"DOOM" + image[8:], b""):
        with pytest.raises(ValueError):
            linux_transfer.checked(broken)


def test_the_console_program_holds_no_address_of_the_save_chip():
    program = linux_transfer.bundled_linux()[:linux_transfer.IMAGE_AT]
    words = struct.unpack(f"<{len(program) // 4}I", program)
    assert not [hex(w) for w in words if 0x0E000000 <= w < 0x0E010000]
    half = struct.unpack(f"<{len(program) // 2}H", program)
    assert not [i for i, h in enumerate(half) if h >> 11 == 4 and h & 0xFF in (0x0E, 0xE0)
                and any(n >> 11 == 0 and (h & 0xFF) << (n >> 6 & 31) == 0x0E000000 for n in half[i + 1:i + 6])]


def test_the_calls_of_the_kernel_come_back_from_their_stored_form():
    tool = _tool()
    kernel = tool.relative_calls(_kernel())
    assert tool.absolute_calls(kernel) == _kernel() and kernel != _kernel()
    assert kernel[0x30:0x38] == b"RISCV\0\0\0"                          # [Documentation/arch/riscv/boot-image-header]


def test_linux_boots_to_a_shell_that_works(reference):
    screen, notes = reference("echo $((6*7))x\nls /\ncat /proc/uptime | wc -l\npoweroff\n")
    assert "Linux version 7.4.0-firered" in screen and "pallet-town" in screen
    assert "\n42x" in screen.replace("\r", "") and "proc" in screen
    assert "Oops" not in screen and "panic" not in screen
    assert "[power 1" in notes


@pytest.mark.parametrize("asked, gap, repeat", [({}, 8, 1), ({"inter_block_gap_frames": 20, "block_repeat": 3}, 20, 3)])
def test_the_stream_has_its_own_pacing_unless_the_command_line_gives_one(asked, gap, repeat):
    from pokeldn.frlg.config import LdnConfig, MysteryGiftRunConfig
    from pokeldn.frlg.gift import host_mg_app
    app = host_mg_app.LinuxHostApplication(
        MysteryGiftRunConfig(ldn=LdnConfig(phy="phy7", keys_path=__file__), **asked), image=small_linux(),
        transport_factory=lambda **_: None, log=lambda *_: None)
    app._build_components()
    timing = app.session.activity.timing
    assert (timing.inter_block_gap_frames, timing.block_repeat) == (gap, repeat)
    assert isinstance(app.session.activity.server, linux_transfer.LinuxTransferServer)


def small_linux(blocks=12):
    size = blocks * 4096 - linux_transfer.IMAGE_AT - 8
    body = (random.Random(5).randbytes(700) * (size // 700 + 1))[:size]
    head = b"\x02\0\0\xea" + b"LINX" + struct.pack("<II", 0x08000000 + FIRST * 4096 + linux_transfer.IMAGE_AT, size)
    return linux_transfer.checked(head.ljust(linux_transfer.IMAGE_AT, b"\0") + body)


@needs_unicorn
def test_the_transfer_writes_only_unused_rom_and_binds_mom():
    image, before = small_linux(), game_rom()
    server = linux_transfer.LinuxTransferServer(image, encoder_process=False)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: before}
    drive(host, client, ticks=2_000_000, stop=lambda: False)
    assert server.outcome == "ready" and not client.rebooted
    assert client.result == mg_script.CLI_MSG_BUFFER_SUCCESS and len(client.activation_scripts) == 1
    blocks = set(range(FIRST, FIRST + len(rom_transfer.blocks_of(image))))
    assert rom_of(client)[FIRST * 4096:FIRST * 4096 + len(image)] == image
    assert blocks <= {n for n, _ in client.machine.rom_writes} <= blocks | rom_transfer.RESERVED


@needs_unicorn
def test_an_interrupted_transfer_goes_on_below_the_blocks_written(monkeypatch):
    """The rest copies from the blocks already there, and the console's own decoder gets it right."""
    image, rom = small_linux(), bytearray(game_rom())
    rom[(FIRST + 7) * 4096:FIRST * 4096 + len(image)] = image[7 * 4096:]
    planned = []
    real = rom_lzma.planned
    monkeypatch.setattr(rom_lzma, "planned", lambda *args: planned.append(real(*args)) or planned[-1])
    server = linux_transfer.LinuxTransferServer(image, encoder_process=False)
    host, client = session(server, b"\xff" * 0x20000)
    client.rom_stubs = {bs.ROM_BASE: bytes(rom)}
    drive(host, client, ticks=2_000_000, stop=lambda: False)
    assert server.outcome == "ready" and all(planned) and planned
    assert rom_of(client)[FIRST * 4096:FIRST * 4096 + len(image)] == image
    assert {n for n, _ in client.machine.rom_writes} <= set(range(FIRST, FIRST + 7)) | rom_transfer.RESERVED


@needs_unicorn
@pytest.mark.parametrize("loaded", [True, False])
def test_mom_starts_linux_only_while_it_is_loaded(loaded):
    import unicorn
    from unicorn import arm_const as a
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    for base, size in ((0x02000000, 0x40000), (0x03000000, 0x8000), (0x08000000, 0x1000000)):
        uc.mem_map(base, size)
    if loaded:
        uc.mem_write(0x08000000 + FIRST * 4096, linux_transfer.bundled_linux())
    uc.mem_write(ns.SCRATCH, wce.LINUX_GUARD_STUB)
    entered = []
    uc.hook_add(unicorn.UC_HOOK_CODE, lambda uc, at, size, _: (entered.append(uc.reg_read(a.UC_ARM_REG_CPSR) >> 5 & 1), uc.emu_stop()),
                begin=0x08800000, end=0x08800003)
    stop = 0x02030000
    uc.reg_write(a.UC_ARM_REG_SP, 0x03007D00)
    uc.reg_write(a.UC_ARM_REG_LR, stop | 1)
    uc.reg_write(a.UC_ARM_REG_CPSR, uc.reg_read(a.UC_ARM_REG_CPSR) | 0x20)
    uc.emu_start(ns.SCRATCH | 1, stop, count=100)
    assert entered == ([0] if loaded else [])                           # in ARM state
