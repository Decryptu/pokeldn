"""The mods the app shows: its own [pokeldn/frlg/mods/library.py], then the .pokemod files of the player's Mods folder.
Mod projects, the folders the mod kit builds, sit in its Projects folder [docs/frlg_mods.md]."""

import dataclasses
import os
import threading
from pathlib import Path

from pokeldn.app.paths import MODS
from pokeldn.frlg.mods import kit, library, manifest, package
from pokeldn.frlg.mods.manifest import ModError

EXTENSION = package.EXTENSION
PROJECTS = "Projects"
_read, _lock = {}, threading.Lock()


def folder() -> Path:
    return MODS


def is_bundled(mod_id: str) -> bool:
    return mod_id in library.BUNDLED


def _path(mod_id: str) -> Path:
    if not manifest.ID.fullmatch(mod_id):
        raise ModError("That is not a mod's id.")
    return MODS / f"{mod_id}.{EXTENSION}"


def _load(path: Path):
    """-> the Mod in a file, or the ModError it gives; read again only when the file changes."""
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _lock:
        if key in _read:
            return _read[key]
    try:
        found = package.read(path)
        if is_bundled(found.id):
            raise ModError(f"{found.id} is the id of one of pokeldn's own mods.")
    except ModError as error:
        found = error
    with _lock:
        for old in [k for k in _read if k[0] == key[0]]:
            del _read[old]
        _read[key] = found
    return found


def added() -> list:
    """The player's mods, by name; a file put in the folder by hand is one too."""
    found = {}
    for path in sorted(MODS.glob(f"*.{EXTENSION}")) if MODS.is_dir() else ():
        try:
            mod = _load(path)
        except OSError:
            continue
        if isinstance(mod, package.Mod):
            found.setdefault(mod.id, mod)
    return sorted(found.values(), key=lambda m: m.manifest.name.casefold())


def broken() -> list[tuple[Path, str]]:
    """Files of the folder that are not mods, each with why."""
    out = []
    for path in sorted(MODS.glob(f"*.{EXTENSION}")) if MODS.is_dir() else ():
        try:
            found = _load(path)
        except OSError as error:
            found = error
        if isinstance(found, Exception):
            out.append((path, str(found)))
    return out


def every() -> list:
    return [*library.bundled().values(), *added()]


def get(mod_id: str):
    return library.bundled().get(mod_id) or next((m for m in added() if m.id == mod_id), None)


def launch_name(mod_id: str) -> str:
    """What --mod takes: a bundled mod's id, or the file."""
    mod = get(mod_id)
    return mod.path if mod is not None and mod.path else mod_id


def chosen_options(mod, stored) -> dict:
    """What `stored` ({option: value}) still says about `mod`: an update may have dropped an option or its value."""
    out = {}
    for option in mod.manifest.options:
        try:
            out[option.key] = option.read((stored or {})[option.key])
        except (KeyError, TypeError, ModError):
            out[option.key] = option.default
    return out


def options_text(mod_id: str, stored) -> str:
    """What --mod-options takes: the options that are not at their default."""
    mod = get(mod_id)
    if mod is None:
        return ""
    chosen = chosen_options(mod, stored)
    return ",".join(f"{o.key}={chosen[o.key]}" for o in mod.manifest.options if chosen[o.key] != o.default)


def add(source) -> package.Mod:
    """Keep a .pokemod, a path or a Mod already read; it takes the place of an older one with its id."""
    mod = source if isinstance(source, package.Mod) else package.read(source)
    if is_bundled(mod.id):
        raise ModError(f"This mod's id, {mod.id}, is the one of a mod that comes with pokeldn. Its author must choose another.")
    MODS.mkdir(parents=True, exist_ok=True)
    held = next((m for m in added() if m.id == mod.id), None)
    package.write(_path(mod.id), mod)
    if held is not None and Path(held.path) != _path(mod.id):
        Path(held.path).unlink(missing_ok=True)
    return _load(_path(mod.id))


def remove(mod_id: str) -> None:
    mod = get(mod_id)
    if mod is None or is_bundled(mod_id):
        raise ModError("That mod cannot be removed.")
    path = Path(mod.path)
    if path.parent.resolve() != MODS.resolve():
        raise ModError("That mod is not in your Mods folder.")
    path.unlink()


def export(mod_id: str, destination: str) -> str:
    mod = get(mod_id)
    if mod is None or is_bundled(mod_id):
        raise ModError("Only a mod you added can be exported.")
    return str(package.write(destination, mod))


def restyle(mod_id: str, icon: str, color: str) -> package.Mod:
    """Another icon and colour for one of the player's mods."""
    mod = get(mod_id)
    if mod is None or is_bundled(mod_id):
        raise ModError("Only a mod you added can be changed.")
    meta = manifest.parse(manifest.dumps(dataclasses.replace(mod.manifest, icon=icon, color=color)))
    return add(dataclasses.replace(mod, manifest=meta))


def compare(new, held) -> str:
    """install, update, reinstall or downgrade."""
    from pokeldn.app import plugin_store
    if held is None:
        return "install"
    ours, theirs = (plugin_store._version(m.manifest.version) for m in (held, new))
    return "update" if theirs > ours else "downgrade" if theirs < ours else "reinstall"


# Projects

def projects_folder() -> Path:
    return MODS / PROJECTS


@dataclasses.dataclass(frozen=True)
class Project:
    folder: Path
    manifest: manifest.Manifest | None
    error: str = ""

    @property
    def name(self) -> str:
        return self.manifest.name if self.manifest else self.folder.name


def projects() -> list[Project]:
    out = []
    home = projects_folder()
    for path in sorted(home.iterdir()) if home.is_dir() else ():
        if not (path / manifest.FILE).is_file():
            continue
        try:
            out.append(Project(path, manifest.parse((path / manifest.FILE).read_bytes())))
        except (OSError, ModError) as error:
            out.append(Project(path, None, str(error)))
    return out


def project(name: str) -> Path:
    """The folder of a project, by its folder's name."""
    path = projects_folder() / name
    if not name or os.path.basename(name) != name or name in (".", "..") or not (path / manifest.FILE).is_file():
        raise ModError(f"There is no mod project named {name}.")
    return path


def new_project(name: str, author: str = "", icon: str = manifest.DEFAULT_ICON,
                color: str = manifest.DEFAULT_COLOR) -> Project:
    mod_id = kit.slug(name)
    if is_bundled(mod_id):
        raise ModError(f"{name} is one of pokeldn's own mods. Choose another name.")
    path = projects_folder() / mod_id
    return Project(path, kit.new(path, name=name, author=author, icon=icon, color=color))


def build_project(path) -> package.Mod:
    """Build a project and keep the mod in the library."""
    return add(kit.build(path))
