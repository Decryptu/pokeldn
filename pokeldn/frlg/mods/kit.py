"""The mod kit: a folder with mod.toml and a C file -> a .pokemod [docs/frlg_mods.md].

    python -m pokeldn.frlg.mods.kit new my-mod --name "My mod"
    python -m pokeldn.frlg.mods.kit build my-mod
    python -m pokeldn.frlg.mods.kit check my-mod.pokemod"""

import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from importlib import resources

from pokeldn.frlg.mods import manifest, package, resident
from pokeldn.frlg.mods.manifest import RESIDENT, ModError
from pokeldn.frlg.rom import custom_code
from pokeldn.frlg.text import charmap
from pokeldn.windowless import NO_WINDOW

HEADER = "pokeldn.h"
FLAGS = ["-mthumb", "-mcpu=arm7tdmi", "-Os", "-std=gnu11", "-ffreestanding", "-fno-builtin", "-fomit-frame-pointer",
         "-fno-unwind-tables", "-fno-asynchronous-unwind-tables", "-ffunction-sections", "-fdata-sections", "-fno-common",
         "-nostdlib", "-Wall", "-Wno-main", "-Werror=implicit-function-declaration"]
CLANG = ["--target=armv4t-none-eabi", "-fno-pic", "-Wno-unused-command-line-argument"]
GCC = ["-mthumb-interwork", "-fno-pie"]
STRIDE = 0x100000                       # between the two links that show which words are addresses
MAX_SOURCE = 4 << 20
_STRING = re.compile(r'\b_\(\s*((?:"(?:[^"\\\n]|\\.)*"\s*)+)\)')
_SKIP = re.compile(r'//[^\n]*|/\*.*?\*/|\'(?:[^\'\\\n]|\\.)+\'', re.S)


def data(name):
    return resources.files("pokeldn.frlg").joinpath("data/mods", name).read_text(encoding="utf-8")


def compiler():
    """-> (the C compiler, its flags), or None."""
    path = os.pathsep.join([os.environ.get("PATH", ""), *custom_code.SEARCH,
                            *(custom_code._windows_installs() if sys.platform == "win32" else [])])
    if gcc := shutil.which("arm-none-eabi-gcc", path=path):
        return gcc, GCC
    if clang := shutil.which("clang", path=path):
        return clang, CLANG
    return None


def ready():
    """-> "" when this computer can build a mod, or what to install."""
    if custom_code.toolchain() is None:
        command, page = custom_code.install_hint()
        return f"Building a mod needs the GNU Arm tools: {command or 'get them from ' + page}."
    if compiler() is None:
        return "Building a mod needs a C compiler for Arm: install clang, or arm-none-eabi-gcc."
    return ""


PLACEHOLDERS = {**{name: bytes((0xFD, code)) for name, code in (("{PLAYER}", 1), ("{STR_VAR_1}", 2), ("{STR_VAR_2}", 3),
                                                                ("{STR_VAR_3}", 4), ("{RIVAL}", 6))},
                "{PAUSE_UNTIL_PRESS}": b"\xfc\x09"}


def encode_text(text, line=0):
    """-> the bytes of a _("...") in the game's letters."""
    out = bytearray()
    at, codes = 0, {"n": 0xFE, "p": 0xFB, "l": 0xFA}
    while at < len(text):
        c = text[at]
        if name := next((name for name in PLACEHOLDERS if text.startswith(name, at)), None):
            out += PLACEHOLDERS[name]
            at += len(name)
            continue
        if c == "\\" and at + 1 < len(text):
            escape = text[at + 1]
            at += 2
            if escape in codes:
                out.append(codes[escape])
                continue
            c = escape
        else:
            at += 1
        letter = charmap.encode("’" if c == "'" else c)
        if not letter:
            raise ModError(f"Line {line}: the game has no letter for {c!r}.")
        out += letter
    return bytes(out) + b"\xff"


def with_text(source):
    """`source` with every _("...") as an array the compiler reads. Comments stay as they are."""
    out, at = [], 0
    pattern = re.compile(f"(?P<skip>{_SKIP.pattern})|(?P<text>{_STRING.pattern})", re.S)
    for found in pattern.finditer(source):
        if found["text"] is None:
            continue
        line = source.count("\n", 0, found.start()) + 1
        text = "".join(re.findall(r'"((?:[^"\\\n]|\\.)*)"', found["text"]))
        values = ",".join(map(str, encode_text(text, line)))
        out += [source[at:found.start()], f"({{ static const u8 t[] = {{{values}}}; t; }})", "\n" * found[0].count("\n")]
        at = found.end()
    return "".join(out) + source[at:]


def _run(command, folder, what):
    result = subprocess.run(command, capture_output=True, text=True, cwd=folder, timeout=120, **NO_WINDOW)
    if result.returncode:
        raise ModError(f"{what}:\n{(result.stderr or result.stdout).strip()[:4000]}")
    return result.stdout


def compile_mod(source, name="mod.c", options=()):
    """C source -> resident.Program; `options` are the manifest's, in order."""
    if missing := ready():
        raise ModError(missing)
    if len(source) > MAX_SOURCE:
        raise ModError(f"{name} is too large.")
    assembler, objcopy = custom_code.toolchain()
    beside = lambda tool: str(pathlib.Path(objcopy).with_name(pathlib.Path(objcopy).name.replace("objcopy", tool)))
    cc, flags = compiler()
    with tempfile.TemporaryDirectory(prefix="pokeldn-mod-") as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / HEADER).write_text(data(HEADER), encoding="utf-8")
        numbers = f"enum {{ {', '.join(f'OPTION_{o.key}' for o in options)} }};\n" if options else ""
        (tmp / "mod.c").write_text(numbers + f'#line 1 "{name}"\n' + with_text(source), encoding="utf-8")
        (tmp / "runtime.s").write_text(data("runtime.s"), encoding="utf-8")
        _run([cc, *flags, *FLAGS, "-I.", "-c", "mod.c", "-o", "mod.o"], tmp, f"{name} does not compile")
        _run([assembler, "-mcpu=arm7tdmi", "-mthumb-interwork", "runtime.s", "-o", "runtime.o"], tmp, "The kit's runtime")
        images = []
        for n, base in enumerate((0, STRIDE)):
            (tmp / "link.ld").write_text(
                f"ENTRY(mod_frame) EXTERN(mod_talk_or_none)\nSECTIONS {{ mod_slot = 0x{base:X}; . = 0x{base + resident.CODE_OFFSET:X}; "
                ".text : { *(.text .text.*) *(.rodata .rodata.*) . = ALIGN(4); "
                "mod_hooks = .; KEEP(*(.hooks)) mod_hooks_end = .; LONG(0xFFFFFFFF) } "
                "/DISCARD/ : { *(.ARM.*) *(.comment) *(.note*) *(.eh_frame*) } "
                ".writable : { *(.data .data.*) *(.bss .bss.*) *(COMMON) } "
                "ASSERT(SIZEOF(.writable) == 0, \"a mod has no global variables that change: put them in STATE()\") }\n"
                "mod_talk_or_none = DEFINED(mod_talk) ? mod_talk : 0;\n", encoding="utf-8")
            _run([beside("ld"), "-z", "noexecstack", "--gc-sections", "-T", "link.ld", "mod.o", "runtime.o", "-o", "mod.elf"],
                 tmp, f"{name} does not link")
            _run([objcopy, "-O", "binary", "-j", ".text", "mod.elf", "mod.bin"], tmp, "objcopy")
            names = _run([beside("nm"), "mod.elf"], tmp, "nm")
            symbols = {parts[2]: int(parts[0], 16) for parts in map(str.split, names.splitlines()) if len(parts) == 3}
            code = (tmp / "mod.bin").read_bytes()
            images.append((code.ljust(-(-len(code) // 4) * 4, b"\0"), symbols, base))
    (code, symbols, _), (moved, _, base) = images
    if len(code) != len(moved):
        raise ModError("The two links differ in size: the code cannot be moved.")
    relocations = []
    for at in range(0, len(code), 4):
        one, two = (int.from_bytes(image[at:at + 4], "little") for image in (code, moved))
        if one != two:
            if two - one != base:
                raise ModError(f"The code at 0x{at:X} depends on where it is in a way the kit cannot move.")
            relocations.append(at)
    entry = lambda name: (symbols[name] & ~1) - resident.CODE_OFFSET | 1
    if "mod_frame" not in symbols:
        raise ModError(f"{name} has no mod_frame().")
    hooked = symbols["mod_hooks"] - resident.CODE_OFFSET if symbols["mod_hooks_end"] > symbols["mod_hooks"] else 0
    return resident.Program(code, entry("mod_frame"), entry("mod_talk") if "mod_talk" in symbols else 0, tuple(relocations),
                            hooked)


def build(folder):
    """-> the Mod of a source folder: its program is built when mod.toml names a source."""
    folder = pathlib.Path(folder)
    try:
        meta = manifest.parse((folder / manifest.FILE).read_bytes())
        files = {}
        if meta.source:
            if meta.kind != RESIDENT:
                raise ModError("[program] source goes with kind = \"resident\".")
            source = (folder / meta.source).read_text(encoding="utf-8")
            files[meta.source] = source.encode()
            files[meta.program] = compile_mod(source, meta.source, meta.options).dumps()
        else:
            files[meta.program] = (folder / meta.program).read_bytes()
        for name in (*meta.screenshots, "README.md", "LICENSE"):
            if name in meta.screenshots or (folder / name).is_file():
                files[name] = (folder / name).read_bytes()
    except FileNotFoundError as error:
        raise ModError(f"{folder.name} has no {pathlib.Path(error.filename).name}.") from None
    except (OSError, UnicodeDecodeError) as error:
        raise ModError(f"{folder.name} could not be read: {error}") from None
    return package.build(meta, files)


def slug(name):
    out = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return out if manifest.ID.fullmatch(out) else f"mod-{out}"[:40].strip("-")


def new(folder, *, name, mod_id="", author="", icon=manifest.DEFAULT_ICON, color=manifest.DEFAULT_COLOR,
        summary="Press R to heal your party anywhere"):
    """Write a mod that works to a new `folder`. -> its Manifest."""
    folder = pathlib.Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise ModError(f"{folder.name} already exists and is not empty.")
    meta = manifest.Manifest(
        id=mod_id or slug(name), name=name, version="1.0", kind=RESIDENT, program="program.bin", source="mod.c",
        summary=summary, author=author, icon=icon, color=color, controls=(manifest.Control("R", "Heal your party"),),
        question=f"Turn {name} on?", on=f"{name} is on.", off=f"{name} is off.",
        gone=f"{name} is gone: the game\nwas closed. Send it again.")
    meta = manifest.parse(manifest.dumps(meta))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / manifest.FILE).write_text(manifest.dumps(meta), encoding="utf-8")
    (folder / "mod.c").write_text(data("template.c"), encoding="utf-8")
    (folder / HEADER).write_text(data(HEADER), encoding="utf-8")
    return meta


def report(mod):
    """What there is to know of a checked mod, a line each."""
    m = mod.manifest
    out = [f"{m.name} {m.version} ({m.id})", m.summary]
    if m.kind == RESIDENT:
        program = resident.Program.loads(mod.program)
        out.append(f"{len(program.code)} bytes of code: {program.blocks} blocks, {program.slots} of the {resident.SLOTS} slots")
    else:
        out.append(f"{m.kind}: {len(mod.program)} bytes")
    if mod.reaches_save:
        out.append("Its code seems to write to the save memory itself. It could destroy a save.")
    if m.options:
        out.append("Options: " + "; ".join(f"{o.label} ({o.show(o.default)})" for o in m.options))
    out.append("Runs on " + (m.cartridges_text or "every FireRed and LeafGreen"))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m pokeldn.frlg.mods.kit", description="Make mods for FireRed and LeafGreen.")
    commands = parser.add_subparsers(dest="command", required=True)
    making = commands.add_parser("new", help="write a mod that works, to start from")
    making.add_argument("folder")
    making.add_argument("--name", required=True)
    making.add_argument("--author", default="")
    making.add_argument("--icon", default=manifest.DEFAULT_ICON, help="one of: " + ", ".join(manifest.ICONS))
    making.add_argument("--color", default=manifest.DEFAULT_COLOR, choices=sorted(manifest.COLORS))
    building = commands.add_parser("build", help="build a mod's folder into a .pokemod")
    building.add_argument("folder")
    building.add_argument("-o", "--output", help="default: ID-VERSION.pokemod in the current folder")
    checking = commands.add_parser("check", help="check a .pokemod as the app does")
    checking.add_argument("file")
    args = parser.parse_args(argv)
    try:
        if args.command == "new":
            meta = new(args.folder, name=args.name, author=args.author, icon=args.icon, color=args.color)
            print(f"{args.folder}: {meta.name}. Change mod.c, then: python -m pokeldn.frlg.mods.kit build {args.folder}")
        elif args.command == "build":
            mod = build(args.folder)
            output = args.output or f"{mod.id}-{mod.manifest.version}.{package.EXTENSION}"
            package.write(output, mod)
            print("\n".join([*report(mod), f"Wrote {output}"]))
        else:
            print("\n".join(report(package.read(args.file))))
    except ModError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
