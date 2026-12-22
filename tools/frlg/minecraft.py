#!/usr/bin/env python3
"""Build the Minecraft payload (asm/rom/minecraft.c, minecraft_art.py -> pokeldn/frlg/data/minecraft.pkmc).

    ./.venv/bin/python tools/frlg/minecraft.py                # build
    ./.venv/bin/python tools/frlg/minecraft.py --addresses    # read each cartridge's addresses off its ROM

--addresses prints minecraft_transfer.ADDRESSES, found as roamers.py finds its own.
"""

import argparse
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).resolve().parent)]

import minecraft_art  # noqa: E402
import roamers  # noqa: E402
from pokeldn.frlg.gift import minecraft_transfer  # noqa: E402
from pokeldn.frlg.rom import builds, custom_code  # noqa: E402

SOURCE = ROOT / "asm" / "rom" / "minecraft.c"
DEFAULT_OUT = ROOT / "pokeldn" / "frlg" / "data" / "minecraft.pkmc"

# French FireRed, bytes compared [pokefirered src/field_camera.c, src/overworld.c]
CURRENT_MAP_DRAW_METATILE_AT = (0x0805E1E8, 0x34)
DRAW_METATILE = (0x0805E2B4, 0xB4)
MAP_HEADER_BY_GROUP_AND_ID = (0x08058B4C, 0x18)


def read_addresses(build, french):
    rom = roamers.cartridge(build).read_bytes()

    def find(name, at, size):
        found = [m.start() + roamers.ROM for m in roamers.pattern(french, at, size).finditer(rom, 0, 0x200000)]
        if len(found) != 1:
            raise SystemExit(f"{build.game_code}: {name} found {len(found)} times")
        return found[0]
    draw = find("CurrentMapDrawMetatileAt", *CURRENT_MAP_DRAW_METATILE_AT)
    camera = roamers.literals(rom, draw, 0x30)[0]
    buffers = sorted(set(roamers.literals(rom, find("DrawMetatile", *DRAW_METATILE), 0xAC)))
    if len(buffers) != 3 or buffers[2] - buffers[0] != 8 or camera >> 24 != 3:
        raise SystemExit(f"{build.game_code}: {[hex(b) for b in buffers]} are not gBGTilemapBuffers1 to 3")
    return camera, buffers[0], find("Overworld_GetMapHeaderByGroupAndId", *MAP_HEADER_BY_GROUP_AND_ID)


def compile_code():
    """-> (code linked at CODE_ADDR with mc_mom first, {name: address} of its functions)."""
    tools = custom_code.toolchain()
    beside = lambda name: str(pathlib.Path(tools[1]).with_name(f"arm-none-eabi-{name}"))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "minecraft-art.h").write_text(minecraft_art.header(), encoding="utf-8")
        (tmp / "link.ld").write_text(
            f"SECTIONS {{ . = 0x{minecraft_transfer.CODE_ADDR:08X}; "
            ".text : { *(.text.entry) *(.text*) *(.rodata*) } /DISCARD/ : { *(.ARM.*) *(.comment) *(.note*) } "
            ".forbidden : { *(.data*) *(.bss*) *(COMMON) } "
            "ASSERT(SIZEOF(.forbidden) == 0, \"writable data has no home\") }\n", encoding="utf-8")
        (tmp / "rt.s").write_text(roamers.RUNTIME, encoding="utf-8")
        subprocess.run(["clang", *roamers.CLANG_FLAGS, f"-I{tmp}", "-c", str(SOURCE), "-o", str(tmp / "a.o")], check=True)
        subprocess.run([tools[0], "-mcpu=arm7tdmi", "-mthumb-interwork", str(tmp / "rt.s"), "-o", str(tmp / "rt.o")], check=True)
        subprocess.run([beside("ld"), "-z", "noexecstack", "-T", str(tmp / "link.ld"), str(tmp / "a.o"), str(tmp / "rt.o"),
                        "-o", str(tmp / "a.elf")], check=True)
        subprocess.run([tools[1], "-O", "binary", str(tmp / "a.elf"), str(tmp / "a.bin")], check=True)
        names = subprocess.run([beside("nm"), str(tmp / "a.elf")], capture_output=True, text=True, check=True).stdout
        symbols = {name: int(at, 16) for at, _, name in (line.split() for line in names.splitlines())}
        if symbols["mc_mom"] & ~1 != minecraft_transfer.CODE_ADDR:
            raise SystemExit("mc_mom is not where Mom's script calls it")
        return (tmp / "a.bin").read_bytes(), symbols


def build_payload():
    code, symbols = compile_code()
    return minecraft_transfer.pack(code, symbols["mc_vblank"] | 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT)
    parser.add_argument("--addresses", action="store_true")
    args = parser.parse_args()
    if args.addresses:
        french = roamers.cartridge(builds.BPRF).read_bytes()
        for build in builds.BUILDS.values():
            print(f'    "{build.game_code}": (' + ", ".join(f"0x{v:08X}" for v in read_addresses(build, french)) + "),")
        return
    payload = build_payload()
    args.out.write_bytes(payload)
    print(f"wrote {args.out} ({len(payload)} bytes, {-(-len(payload) // 0x1000)} ROM blocks)")


if __name__ == "__main__":
    main()
