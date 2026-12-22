#!/usr/bin/env python3
"""Build the roaming Pokemon payload (asm/rom/roamers.c -> pokeldn/frlg/data/roamers.pkrm).

    ./.venv/bin/python tools/frlg/roamers.py                # build
    ./.venv/bin/python tools/frlg/roamers.py --addresses    # read each cartridge's addresses off its ROM

--addresses prints roamers_transfer.ADDRESSES. A function is the French one's code found again, `bl` targets
and literal pools masked, once and only once; RAM and tables are literals of functions so found.
"""

import argparse
import pathlib
import re
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pokeldn.frlg.gift import roamers_transfer  # noqa: E402
from pokeldn.frlg.rom import builds, custom_code  # noqa: E402

SOURCE = ROOT / "asm" / "rom" / "roamers.c"
DEFAULT_OUT = ROOT / "pokeldn" / "frlg" / "data" / "roamers.pkrm"
ROMS = ROOT / "scratchpad" / "frlg_languages"
ROM = 0x08000000
CLANG_FLAGS = ["--target=armv4t-none-eabi", "-mcpu=arm7tdmi", "-mthumb", "-Os", "-ffreestanding", "-fno-builtin",
               "-fomit-frame-pointer", "-fno-unwind-tables", "-nostdlib", "-Wall", "-Werror"]

# name: (French FireRed address, bytes compared, which match) [english_names.py; pokefirered src/wild_encounter.c,
# battle_setup.c, roamer.c, pokemon.c, sound.c, field_effect.c, start_menu.c, task.c]
FUNCTIONS = {
    "choose_land": (0x08085FB8, 0x60), "choose_water": (0x08086074, 0x40), "choose_level": (0x08086164, 0x3C),
    "repel_allows": (0x08086978, 0x60), "generate": (0x08086268, 0x60), "zero_enemies": (0x08041130, 0x20, 1),
    "start_wild": (0x08082F5C, 0x44), "start_beast": (0x08082FE4, 0x50), "beast_at": (0x08145CB8, 0x40),
    "create_beast": (0x08145CF8, 0x60), "is_ghost": (0x08082F24, 0x38), "task_active": (0x0807AECC, 0x38),
    "start_menu_task": (0x08072A64, 0x40), "cry": (0x08075668, 0x28), "sound": (0x08075B44, 0x20),
    "effect": (0x08086CB0, 0x40), "mon_palette": (0x080477F0, 0x54),
}


def cartridge(build):
    name = "FireRed" if build.version == "firered" else "LeafGreen"
    return ROMS / f"{name}_{'d' if build.language == 'german' else build.language[0]}.gba"


def pattern(rom, at, size):
    """The code at `at` as a regular expression over any build's ROM."""
    base, keep = at - ROM, bytearray(b"\1" * size)
    for i in range(0, size, 2):
        half = struct.unpack_from("<H", rom, base + i)[0]
        if not keep[i]:
            continue
        if half >> 11 == 0x1E:                              # bl
            keep[i:i + 4] = bytes(4)
        elif half >> 11 == 9:                               # ldr rX, [pc, #n]
            pool = (at + i + 4 & ~3) + (half & 255) * 4 - at
            if 0 <= pool <= size - 4:
                keep[pool:pool + 4] = bytes(4)
    return re.compile(b"".join(re.escape(rom[base + i:base + i + 1]) if k else b"."
                               for i, k in enumerate(keep[:size])), re.S)


def literals(rom, at, size):
    """The words the code at `at` loads from its pool, in order."""
    out = []
    for i in range(0, size, 2):
        half = struct.unpack_from("<H", rom, at - ROM + i)[0]
        if half >> 11 == 9:
            out.append(struct.unpack_from("<I", rom, (at + i + 4 & ~3) - ROM + (half & 255) * 4)[0])
    return out


def read_addresses(build, french):
    rom, out = cartridge(build).read_bytes(), {}
    for name, (at, size, *which) in FUNCTIONS.items():
        found = [m.start() + ROM for m in pattern(french, at, size).finditer(rom, 0, 0x200000)]
        if len(found) != (which[0] + 1 if which else 1):
            raise SystemExit(f"{build.game_code}: {name} found {len(found)} times")
        out[name] = found[-1]
    out["enemy_party"] = literals(rom, out["zero_enemies"], 0x20)[0]
    # gWildMonHeaders: the one ROM table GetCurrentMapWildMonHeaderId reads
    tables = {w for w in literals(rom, build.get_header_id, 0x80) if ROM + 0x300000 < w < ROM + 0x1000000}
    if len(tables) != 1:
        raise SystemExit(f"{build.game_code}: {len(tables)} tables in GetCurrentMapWildMonHeaderId")
    out["wild_headers"] = tables.pop()
    # gFieldEffectArguments: FldEff_Sparkle's first literal
    sparkle = [m.start() + ROM for m in pattern(french, 0x080E071C, 0x60).finditer(rom, 0, 0x200000)]
    if len(sparkle) != 1:
        raise SystemExit(f"{build.game_code}: FldEff_Sparkle found {len(sparkle)} times")
    out["effect_arguments"] = literals(rom, sparkle[0], 0x20)[0]
    return out


def compile_code():
    """-> (code linked at CODE_ADDR with roamers_mom first, the address of roamers_vblank)."""
    tools = custom_code.toolchain()
    beside = lambda name: str(pathlib.Path(tools[1]).with_name(f"arm-none-eabi-{name}"))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "link.ld").write_text(
            f"SECTIONS {{ . = 0x{roamers_transfer.CODE_ADDR:08X}; "
            ".text : { *(.text.entry) *(.text*) *(.rodata*) } /DISCARD/ : { *(.ARM.*) *(.comment) *(.note*) } "
            ".forbidden : { *(.data*) *(.bss*) *(COMMON) } "
            "ASSERT(SIZEOF(.forbidden) == 0, \"writable data has no home\") }\n", encoding="utf-8")
        (tmp / "rt.s").write_text(RUNTIME, encoding="utf-8")
        subprocess.run(["clang", *CLANG_FLAGS, "-c", str(SOURCE), "-o", str(tmp / "a.o")], check=True)
        subprocess.run([tools[0], "-mcpu=arm7tdmi", "-mthumb-interwork", str(tmp / "rt.s"), "-o", str(tmp / "rt.o")], check=True)
        subprocess.run([beside("ld"), "-z", "noexecstack", "-T", str(tmp / "link.ld"), str(tmp / "a.o"), str(tmp / "rt.o"),
                        "-o", str(tmp / "a.elf")], check=True)
        subprocess.run([tools[1], "-O", "binary", str(tmp / "a.elf"), str(tmp / "a.bin")], check=True)
        names = subprocess.run([beside("nm"), str(tmp / "a.elf")], capture_output=True, text=True, check=True).stdout
        symbols = {name: int(at, 16) for at, _, name in (line.split() for line in names.splitlines())}
        if symbols["roamers_mom"] & ~1 != roamers_transfer.CODE_ADDR:
            raise SystemExit("roamers_mom is not where Mom's script calls it")
        return (tmp / "a.bin").read_bytes(), symbols["roamers_vblank"] | 1


# What clang calls that is not here: the EABI's unsigned division, by the BIOS.
RUNTIME = """
    .syntax unified
    .thumb
    .text
    .global __aeabi_uidivmod, __aeabi_uidiv
    .thumb_func
__aeabi_uidivmod:
    .thumb_func
__aeabi_uidiv:
    push {r2, r3, r4, lr}
    movs r2, #0
    movs r3, #1
1:  lsrs r4, r0, #1
    cmp  r1, r4
    bhi  2f
    lsls r1, r1, #1
    lsls r3, r3, #1
    b    1b
2:  cmp  r0, r1
    blo  3f
    subs r0, r0, r1
    adds r2, r2, r3
3:  lsrs r1, r1, #1
    lsrs r3, r3, #1
    bne  2b
    movs r1, r0
    movs r0, r2
    pop  {r2, r3, r4, pc}
"""


def build_payload():
    code, entry = compile_code()
    return roamers_transfer.pack(code, entry)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT)
    parser.add_argument("--addresses", action="store_true")
    args = parser.parse_args()
    if args.addresses:
        french = cartridge(builds.BPRF).read_bytes()
        for build in builds.BUILDS.values():
            found = read_addresses(build, french)
            print(f'    "{build.game_code}": dict(')
            items = [f"{k}=0x{v:08X}" for k, v in found.items()]
            for i in range(0, len(items), 4):
                print("        " + ", ".join(items[i:i + 4]) + ("," if i + 4 < len(items) else "),"))
        return
    payload = build_payload()
    args.out.write_bytes(payload)
    print(f"wrote {args.out} ({len(payload)} bytes, {-(-len(payload) // 0x1000)} ROM blocks)")


if __name__ == "__main__":
    main()
