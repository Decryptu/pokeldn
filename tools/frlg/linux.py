#!/usr/bin/env python3
"""Build Linux for the Game Boy Advance: asm/rom/linux and a kernel image -> pokeldn/frlg/data/linux.pklx.

    ./.venv/bin/python tools/frlg/linux.py [--image Image] [--out FILE] [--gba FILE]

The kernel image is built by tools/frlg/linux/build.sh and kept in the output; without --image, the one there is used
again. --gba also writes a cartridge that starts it, for an emulator with `swi 0x48` (tools/frlg/mgba_run.py).
"""

import argparse
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pokeldn.frlg.rom import custom_code  # noqa: E402

SRC = ROOT / "asm" / "rom" / "linux"
OUT = ROOT / "pokeldn" / "frlg" / "data" / "linux.pklx"
ADDRESS = 0x08800000                    # doom_transfer.FIRST_BLOCK
PROGRAM_SIZE = 0x8000                   # then the kernel

FLAGS = ["--target=armv4t-none-eabi", "-mcpu=arm7tdmi", "-ffreestanding", "-fno-builtin", "-fomit-frame-pointer",
         "-fno-unwind-tables", "-nostdlib", "-Wall", "-Wno-parentheses"]
SOURCES = (("main.c", ("-mthumb", "-Os")), ("console.c", ("-mthumb", "-O2")), ("rv.c", ("-marm", "-O2")),
           ("memory.c", ("-marm", "-O2")), ("translate.c", ("-marm", "-Os")))
LINK = f"""
SECTIONS {{
  . = 0x{ADDRESS:08X};
  .rom : {{ *(.header) *main.o(.text* .rodata*) *console.o(.text* .rodata*) *core.o(.text*) . = ALIGN(4); __iwram_load = .; }}
  .iwram 0x03003000 : AT(__iwram_load) {{ __iwram_start = .; *(.iwram*) *(.text* .rodata*) . = ALIGN(4); __iwram_end = .; }}
  .iwbss (NOLOAD) : {{ *(.iwbss*) *(.bss* COMMON) . = ALIGN(4); __iwbss_end = .; }}
  .ewram 0x02000000 (NOLOAD) : {{ *(.ewram*) }}
  .forbidden : {{ *(.data*) }}
  /DISCARD/ : {{ *(.ARM.*) *(.comment) *(.note*) }}
  __stack = 0x03007E00;
  __image = 0x{ADDRESS + PROGRAM_SIZE:08X};
  ASSERT(SIZEOF(.forbidden) == 0, "initialized data has no home")
  ASSERT(__iwbss_end <= __stack - 0x400, "IWRAM is full")
  ASSERT(__iwram_load + SIZEOF(.iwram) <= __image, "the program outgrew its blocks")
  ASSERT(SIZEOF(.ewram) <= 0x40000, "EWRAM is full")
}}
"""


def compile_program(elf=None):
    tools = custom_code.toolchain()
    ld = pathlib.Path(tools[1]).with_name("arm-none-eabi-ld")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "link.ld").write_text(LINK, encoding="utf-8")
        objects = [str(tmp / "core.o")]
        subprocess.run([tools[0], "-mcpu=arm7tdmi", "-mthumb-interwork", str(SRC / "core.s"), "-o", objects[0]], check=True)
        for name, flags in SOURCES:
            objects.append(str(tmp / name.replace(".c", ".o")))
            subprocess.run(["clang", *FLAGS, *flags, "-include", str(SRC / "gba.h"), "-c", str(SRC / name), "-o", objects[-1]],
                           check=True)
        out = pathlib.Path(elf) if elf else tmp / "linux.elf"
        subprocess.run([str(ld), "-z", "noexecstack", "-T", str(tmp / "link.ld"), *objects, "-o", str(out)], check=True)
        subprocess.run([tools[1], "-O", "binary", "-j", ".rom", "-j", ".iwram", str(out), str(tmp / "linux.bin")], check=True)
        return (tmp / "linux.bin").read_bytes()


def absolute_calls(image):
    """`jal ra` with its target in place of the distance: the same call is the same bytes, which LZMA finds."""
    image = bytearray(image.ljust(-(-len(image) // 4) * 4, b"\0"))
    for at in range(0, len(image), 4):
        i = int.from_bytes(image[at:at + 4], "little")
        if i & 0xFFF == 0xEF:
            distance = (i >> 31) << 20 | (i & 0xFF000) | (i >> 20 & 1) << 11 | (i >> 21 & 0x3FF) << 1
            image[at:at + 4] = ((((at + distance) >> 1) & 0xFFFFF) << 12 | 0xEF).to_bytes(4, "little")
    return bytes(image)


def relative_calls(image):
    """What absolute_calls was given, as asm/rom/linux/main.c gets it back."""
    image = bytearray(image)
    for at in range(0, len(image), 4):
        i = int.from_bytes(image[at:at + 4], "little")
        if i & 0xFFF == 0xEF:
            d = ((i >> 12) << 1) - at
            image[at:at + 4] = (0xEF | d & 0xFF000 | (d >> 11 & 1) << 20 | (d >> 1 & 0x3FF) << 21
                                | (d >> 20 & 1) << 31).to_bytes(4, "little")
    return bytes(image)


def build(image=None, stored=None, elf=None):
    """`image`: a kernel as built; `stored`: one already as absolute_calls gives it."""
    stored = absolute_calls(image) if image is not None else stored
    program = bytearray(compile_program(elf))
    program[12:16] = len(stored).to_bytes(4, "little")
    return bytes(program).ljust(PROGRAM_SIZE, b"\0") + stored


def stub_cartridge(payload):
    """A 16 MiB cartridge that jumps to the payload."""
    rom = bytearray(b"\xff" * 0x1000000)
    rom[:4] = (0xEA000000 | (0xC0 - 8) // 4).to_bytes(4, "little")
    rom[4:0xC0] = bytes(0xBC)
    rom[0xB2] = 0x96
    rom[0xC0:0xC8] = bytes.fromhex("04f01fe5") + ADDRESS.to_bytes(4, "little")      # ldr pc, [pc, #-4]
    rom[ADDRESS & 0xFFFFFF:(ADDRESS & 0xFFFFFF) + len(payload)] = payload
    return bytes(rom)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path, default=OUT)
    parser.add_argument("--gba", type=pathlib.Path)
    parser.add_argument("--elf", type=pathlib.Path)
    args = parser.parse_args()
    if args.image:
        payload = build(args.image.read_bytes(), elf=args.elf)
    else:
        payload = build(stored=OUT.read_bytes()[PROGRAM_SIZE:], elf=args.elf)
    args.out.write_bytes(payload)
    if args.gba:
        args.gba.write_bytes(stub_cartridge(payload))
    print(f"wrote {args.out} ({len(payload)} bytes, {-(-len(payload) // 0x1000)} blocks)")


if __name__ == "__main__":
    main()
