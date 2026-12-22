#!/usr/bin/env python3
"""Build the Kanto 3D ROM-tail payload (asm/rom/kanto3d.c -> pokeldn/frlg/data/kanto3d.pk3d).

Usage:
    ./.venv/bin/python tools/frlg/kanto3d.py
    ./.venv/bin/python tools/frlg/kanto3d.py --out path/to/kanto3d.pk3d
"""

import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pokeldn.frlg.gift import kanto3d_transfer  # noqa: E402
from pokeldn.frlg.rom import builds, custom_code  # noqa: E402

SRC = ROOT / "asm" / "rom"
DEFAULT_OUT = ROOT / "pokeldn" / "frlg" / "data" / "kanto3d.pk3d"

CODE_ADDR = kanto3d_transfer.CODE_ADDR

CLANG_FLAGS = [
    "--target=armv4t-none-eabi",
    "-mcpu=arm7tdmi",
    "-ffreestanding",
    "-fno-builtin",
    "-fomit-frame-pointer",
    "-fno-unwind-tables",
    "-nostdlib",
    "-Wall",
    "-Werror",
]
# (source, extra flags): the set-up is THUMB from ROM, the renderer ARM copied to IWRAM.
C_SOURCES = (("kanto3d.c", ("-mthumb", "-Os")), ("kanto3d-hot.c", ("-marm", "-O2")),
             ("kanto3d-voxel.c", ("-marm", "-O2")))
ASM_SOURCES = ("kanto3d-spans.s", "kanto3d-rt.s")


def check_relocated(elf, code, tools):
    """The renderers run from a copy in IWRAM: a call out of a copied section would land anywhere."""
    nm = pathlib.Path(tools[1]).with_name("arm-none-eabi-nm")
    listing = subprocess.run([str(nm), str(elf)], capture_output=True, text=True, check=True).stdout
    symbols = {name: int(at, 16) for at, _, name in (line.split() for line in listing.splitlines())}
    for section in ("hot", "prep", "roof", "extra", "floor", "aside", "vox", "live", "mix"):
        start, end = symbols[f"__{section}_start"], symbols[f"__{section}_end"]
        for at in range(start, end, 4):
            word = int.from_bytes(code[at - CODE_ADDR:at - CODE_ADDR + 4], "little")
            if word >> 24 != 0xEB:                              # bl
                continue
            offset = (word & 0xFFFFFF) - ((word & 0x800000) << 1)
            if not start <= at + 8 + offset * 4 < end:
                raise SystemExit(f"0x{at:08X} in .{section} calls 0x{at + 8 + offset * 4:08X}, outside its copy")


def compile_engine(source_dir=SRC):
    """Compile asm/rom/kanto3d*.{c,s} into raw machine code linked at 0x08F40040."""
    tools = custom_code.toolchain()
    ld = pathlib.Path(tools[1]).with_name("arm-none-eabi-ld")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "link.ld").write_text(
            f"SECTIONS {{ . = 0x{CODE_ADDR:08X}; "
            ".text : { *(.text.entry) *kanto3d.o(.text*) *kanto3d.o(.rodata*) *kanto3d-rt.o(.text*) "
            ". = ALIGN(4); __hot_start = .; *kanto3d-hot.o(.text* .rodata*) *(.hot*) . = ALIGN(4); __hot_end = .; "
            "__prep_start = .; *(.prep*) . = ALIGN(4); __prep_end = .; "
            "__roof_start = .; *(.roof*) . = ALIGN(4); __roof_end = .; "
            "__extra_start = .; *(.extra*) . = ALIGN(4); __extra_end = .; "
            "__floor_start = .; *(.floor*) . = ALIGN(4); __floor_end = .; "
            "__aside_start = .; *(.aside*) . = ALIGN(4); __aside_end = .; "
            "__vox_start = .; *(.vox*) . = ALIGN(4); __vox_end = .; "
            "__live_start = .; *(.live*) . = ALIGN(4); __live_end = .; "
            "__mix_start = .; *(.mix*) . = ALIGN(4); __mix_end = .; } "
            "/DISCARD/ : { *(.ARM.*) *(.comment) *(.note*) } "
            ".forbidden : { *kanto3d-voxel.o(.text* .rodata*) *(.data*) *(.bss*) *(COMMON) } "
            "ASSERT(SIZEOF(.forbidden) == 0, \"writable data, or flyover code outside IWRAM, has no home\") "
            f"ASSERT(__hot_end - __hot_start <= {kanto3d_transfer.IWRAM_BLOCK}, \"the renderer outgrew its IWRAM\") "
            f"ASSERT(__prep_end - __prep_start <= {kanto3d_transfer.IWRAM_BLOCK}, \"so did getting ready\") "
            f"ASSERT(__floor_end - __floor_start <= {kanto3d_transfer.IWRAM_BLOCK_2 - 0x16C}, \"so did the floor\") "
            f"ASSERT(__extra_end - __extra_start <= {kanto3d_transfer.IWRAM_BLOCK_3}, \"so did what stands on the floor\") "
            f"ASSERT(__mix_end - __mix_start <= {kanto3d_transfer.IWRAM_BLOCK_3}, \"so did a battle's colours\") "
            "ASSERT(__roof_end - __roof_start <= 832, \"ROOF_BYTES of kanto3d.h\") "
            "ASSERT(__aside_end - __aside_start <= 0x1300, \"so did what VRAM has room for\") "
            "ASSERT(__vox_end - __vox_start <= 3008, \"VOX_CODE of kanto3d-fly.h\") "
            "ASSERT(__live_end - __live_start <= 4 * 84, \"PAINT_WORDS of kanto3d-tilt.h\") }\n",
            encoding="utf-8",
        )
        objects = []
        for name, flags in C_SOURCES:
            objects.append(str(tmp / name.replace(".c", ".o")))
            subprocess.run(["clang", *CLANG_FLAGS, *flags, "-c", str(source_dir / name),
                            "-o", objects[-1]], check=True)
        for name in ASM_SOURCES:
            objects.append(str(tmp / name.replace(".s", ".o")))
            subprocess.run([tools[0], "-mcpu=arm7tdmi", "-mthumb-interwork", str(source_dir / name),
                            "-o", objects[-1]], check=True)
        subprocess.run([str(ld), "-z", "noexecstack", "-T", str(tmp / "link.ld"), *objects, "-o", str(tmp / "kanto3d.elf")],
                       check=True)
        subprocess.run([tools[1], "-O", "binary", str(tmp / "kanto3d.elf"), str(tmp / "kanto3d.bin")],
                       check=True)
        if os.environ.get("KANTO3D_ELF"):
            shutil.copy(tmp / "kanto3d.elf", os.environ["KANTO3D_ELF"])
        code = (tmp / "kanto3d.bin").read_bytes()
        check_relocated(tmp / "kanto3d.elf", code, tools)
        return code


def build_payload(build=None, source_dir=SRC):
    """Compile and pack a complete Kanto 3D ROM-tail image."""
    build = builds.resolve(build)
    return kanto3d_transfer.patch_header_for_build(kanto3d_transfer.header(build) + compile_engine(source_dir), build)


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
