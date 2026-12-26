"""The .pokemod file: a ZIP with mod.toml, the program, and what else the author put in. It is read as something a
stranger made: nothing is extracted, and every size and name is checked first."""

import hashlib
import io
import os
import struct
import zipfile
from dataclasses import dataclass, field

from pokeldn.app import archives
from pokeldn.frlg.mods import manifest, resident
from pokeldn.frlg.mods.manifest import GIFT, RESIDENT, ROM, ModError

EXTENSION = "pokemod"
MAX_FILES = 32
MAX_FILE = 6 << 20
MAX_BYTES = 12 << 20
MAX_SHOT = 1 << 20


@dataclass(frozen=True)
class Mod:
    manifest: manifest.Manifest
    program: bytes                      # empty for one of the app's own
    files: dict = field(default_factory=dict, compare=False)
    path: str = ""
    digest: str = ""

    @property
    def id(self):
        return self.manifest.id

    @property
    def screenshots(self):
        return [self.files[name] for name in self.manifest.screenshots if name in self.files]

    @property
    def blocks(self):
        return -(-len(self.program) // 0x1000)

    @property
    def reaches_save(self):
        """True for a small mod whose own code seems to use the save chip, past the game's functions."""
        from pokeldn.frlg.mods import homebrew
        return self.manifest.kind == RESIDENT and homebrew.save_access(resident.Program.loads(self.program).code) is not None


def _check_png(name, data):
    if len(data) > MAX_SHOT or data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) < 33:
        raise ModError(f"{name} is not a PNG of at most 1 MB.")
    width, height = struct.unpack_from(">II", data, 16)
    if not (0 < width <= 2048 and 0 < height <= 2048):
        raise ModError(f"{name} is larger than 2048 pixels.")


def build(meta, files):
    """-> the checked Mod of a Manifest and its files {name: bytes}."""
    if meta.program not in files:
        raise ModError(f"The mod has no {meta.program}.")
    program = files[meta.program]
    for name in meta.screenshots:
        if name not in files:
            raise ModError(f"The mod has no {name}, which mod.toml lists.")
        _check_png(name, files[name])
    if meta.kind == RESIDENT:
        resident.Program.loads(program)
    elif meta.kind == ROM:
        from pokeldn.frlg.mods import homebrew
        homebrew.check(program)
    elif meta.kind == GIFT:
        from pokeldn import gifts
        try:
            gifts.loads(program, game="frlg")
        except (ValueError, KeyError, TypeError) as error:
            raise ModError(f"{meta.program} is not a FireRed and LeafGreen gift: {error}") from None
    return Mod(meta, program, dict(files))


def loads(data, path=""):
    """-> the Mod in the bytes of a .pokemod."""
    data = bytes(data)
    if len(data) > MAX_BYTES:
        raise ModError("The file is too large to be a mod.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = [i for i in archive.infolist() if not i.is_dir()]
            archives.bounded(((i.filename, i.file_size, i) for i in infos), MAX_FILES, MAX_BYTES, MAX_FILE)
            if any("/" in i.filename or (i.external_attr >> 16) & 0o170000 == 0o120000 for i in infos):
                raise ModError("A mod's files all sit at the top of its package.")
            files = {i.filename: archive.read(i) for i in infos}
    except ModError:
        raise
    except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError, ValueError, EOFError) as error:
        raise ModError(f"This is not a mod file ({error}).") from None
    if manifest.FILE not in files:
        raise ModError("This is not a mod file: it has no mod.toml.")
    mod = build(manifest.parse(files[manifest.FILE]), files)
    return Mod(mod.manifest, mod.program, mod.files, str(path), hashlib.sha256(data).hexdigest())


def read(path):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            raise ModError("The file is too large to be a mod.")
        with open(path, "rb") as source:
            return loads(source.read(), path)
    except OSError as error:
        raise ModError(f"{os.path.basename(str(path))} could not be read ({error.strerror or error}).") from None


def dumps(mod):
    """-> the bytes of a .pokemod, the same for the same mod."""
    files = {**mod.files, mod.manifest.program: mod.program}
    files.pop(manifest.FILE, None)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in [(manifest.FILE, manifest.dumps(mod.manifest).encode()), *sorted(files.items())]:
            info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            archive.writestr(info, data)
    return out.getvalue()


def write(path, mod):
    data = dumps(mod)
    loads(data)                         # what the app would refuse is never written
    partial = f"{path}.part"
    with open(partial, "wb") as out:
        out.write(data)
    os.replace(partial, path)
    return path
