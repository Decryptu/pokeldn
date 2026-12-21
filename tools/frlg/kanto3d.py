#!/usr/bin/env python3
"""Build the Kanto 3D ROM-tail payload (asm/rom/kanto3d.c -> pokeldn/frlg/data/kanto3d.pk3d).

Usage:
    ./.venv/bin/python tools/frlg/kanto3d.py
    ./.venv/bin/python tools/frlg/kanto3d.py --out path/to/kanto3d.pk3d
"""

import argparse
import pathlib
import struct
import subprocess
import tempfile

from pokeldn.frlg.rom import builds, custom_code

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC_C = ROOT / "asm" / "rom" / "kanto3d.c"
DEFAULT_OUT = ROOT / "pokeldn" / "frlg" / "data" / "kanto3d.pk3d"

ROM_LOAD_ADDR = 0x08F40000
HEADER_SIZE = 0x40
CODE_ADDR = ROM_LOAD_ADDR + HEADER_SIZE
MAGIC = b"PK3D"

CLANG_FLAGS = [
    "--target=armv4t-none-eabi",
    "-mthumb",
    "-O3",
    "-ffreestanding",
    "-fno-builtin",
    "-nostdlib",
    "-Wall",
    "-Werror",
]


def compile_engine(source_path=SRC_C):
    """Compile asm/rom/kanto3d.c into raw THUMB machine code linked at 0x08F40040."""
    tools = custom_code.toolchain()
    ld = pathlib.Path(tools[1]).with_name("arm-none-eabi-ld")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "link.ld").write_text(
            f"SECTIONS {{ . = 0x{CODE_ADDR:08X}; "
            ".text : { *(.text.entry) *(.text*) *(.rodata*) } "
            "/DISCARD/ : { *(.data*) *(.bss*) *(.ARM.*) *(.comment) } }\n",
            encoding="utf-8",
        )
        subprocess.run(
            ["clang", *CLANG_FLAGS, "-c", str(source_path), "-o", str(tmp / "kanto3d.o")],
            check=True,
        )
        subprocess.run(
            [str(ld), "-T", str(tmp / "link.ld"), str(tmp / "kanto3d.o"), "-o", str(tmp / "kanto3d.elf")],
            check=True,
        )
        subprocess.run(
            [tools[1], "-O", "binary", str(tmp / "kanto3d.elf"), str(tmp / "kanto3d.bin")],
            check=True,
        )
        return (tmp / "kanto3d.bin").read_bytes()


def pack_header(build=None):
    """Build the 64-byte Kanto3DHeader patched for `build` (defaults to French FireRed BPRF)."""
    if build is None:
        build = builds.BPRF
    ew = build.ewram
    return struct.pack(
        "<4s15I",
        MAGIC,
        CODE_ADDR | 1,
        build.gmain,
        build.vmap,
        ew.get("map_header", 0x02036DF8),
        ew.get("objects", 0x02036E34),
        ew.get("avatar", 0x02037074),
        ew.get("sprites", 0x0202063C),
        build.sound_main | 1,
        build.cb2_overworld | 1,
        ew.get("help", 0x0203F171),
        0, 0, 0, 0, 0,
    )


def patch_payload_for_build(payload, build):
    """Return a copy of `payload` with its 64-byte header patched for `build`."""
    raw = bytearray(payload)
    if len(raw) < HEADER_SIZE or raw[:4] != MAGIC:
        raise ValueError("not a Kanto 3D payload (missing PK3D magic)")
    raw[:HEADER_SIZE] = pack_header(build)
    return bytes(raw)


def build_payload(build=None, source_path=SRC_C):
    """Compile and pack a complete Kanto 3D ROM-tail image."""
    code = compile_engine(source_path)
    return pack_header(build) + code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT,
                        help=f"output .pk3d path (default: {DEFAULT_OUT})")
    args = parser.parse_args()
    payload = build_payload()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(payload)
    blocks = (len(payload) + 0xFFF) // 0x1000
    print(f"wrote {args.out} ({len(payload)} bytes, {blocks} ROM blocks)")


if __name__ == "__main__":
    main()
