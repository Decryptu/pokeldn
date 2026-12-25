"""The app's own mods, in pokeldn/frlg/data/mods: a mod.toml for a program the launcher has a session for, a .pokemod
for the ones the kit built from examples/mods."""

import functools
from importlib import resources

from pokeldn.frlg.mods import manifest, package
from pokeldn.frlg.mods.manifest import BUILTIN, ModError

PACKAGED = ("quality-of-life", "nuzlocke", "randomizer", "kanto-night", "pocket-nurse")
BUNDLED = ("doom", "linux", "kanto-3d", "bad-apple", *PACKAGED)
# What each writes, as [first block, end): two of them that meet cannot be on the console together. A mod with a hook of
# its own stops small mods until someone who starts one is asked again.
AREAS = {"doom": (0x9DA, 0xC00), "linux": (0x800, 0x9DA), "kanto-3d": (0xF40, 0xF70), "bad-apple": (0xF40, 0xF80)}


@functools.cache
def bundled():
    """-> {id: Mod}, in the order they are shown."""
    folder, out = resources.files("pokeldn.frlg").joinpath("data/mods"), {}
    for name in BUNDLED:
        if name in PACKAGED:
            out[name] = package.loads(folder.joinpath(f"{name}.{package.EXTENSION}").read_bytes())
            continue
        meta = manifest.parse(folder.joinpath(f"{name}.toml").read_bytes(), builtin=True)
        out[name] = package.Mod(meta, b"", {shot: folder.joinpath(shot).read_bytes() for shot in meta.screenshots})
    return out


def find(name):
    """-> the Mod of a built-in's id, or of a .pokemod's path."""
    if name in BUNDLED:
        return bundled()[name]
    if not str(name).endswith(f".{package.EXTENSION}"):
        raise ModError(f"{name} is not a mod: give one of {', '.join(BUNDLED)}, or a .{package.EXTENSION} file.")
    return package.read(name)


def area(mod):
    """-> the [first block, end) `mod` always takes, or None for one that takes a free slot."""
    from pokeldn.frlg.gift import rom_transfer
    from pokeldn.frlg.mods import homebrew
    if mod.manifest.kind == BUILTIN:
        return AREAS[mod.id]
    if mod.manifest.kind == manifest.ROM:
        return homebrew.END_BLOCK - len(rom_transfer.blocks_of(mod.program)) - 1, homebrew.END_BLOCK
    return None


def clashes(mod, others):
    """-> those of `others` that cannot be on the console with `mod`."""
    mine = area(mod)
    if mine is None:
        return []
    return [other for other in others if other.id != mod.id and (theirs := area(other)) is not None
            and mine[0] < theirs[1] and theirs[0] < mine[1]]


def minutes(mod):
    """About how long it takes to send: measured for the app's own, else from its size."""
    if mod.manifest.minutes and mod.manifest.kind == BUILTIN:
        return mod.manifest.minutes
    if mod.manifest.kind == manifest.ROM:       # DOOM: 40 minutes for 550 blocks
        return max(2, round(mod.blocks * 40 / 550))
    return max(1, round(mod.blocks * 12 / 19))  # Kanto 3D: 12 minutes for 19
