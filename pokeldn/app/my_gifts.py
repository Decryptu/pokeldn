"""The gifts a player made or was given, kept as files in the Gifts folder: .pokegift, .wc3 and .wc8."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from pokeldn import gifts
from pokeldn.app import library
from pokeldn.app.paths import GIFTS

NATIVE = {"frlg": "wc3", "rse": "wc3", "swsh": "wc8"}


@dataclass(frozen=True)
class Kept:
    path: str
    name: str


def folder() -> Path:
    return GIFTS


def _names(game: str) -> tuple[str, ...]:
    return (f".{gifts.EXTENSION}", f".{NATIVE[game]}")


def entries(game: str) -> list[Kept]:
    """The kept gifts `game` can send, newest first."""
    out = []
    for entry in library.entries(GIFTS):
        if entry.path.suffix.lower() not in _names(game):
            continue
        try:
            gifts.load(str(entry.path), game=game)
        except (OSError, ValueError, KeyError, TypeError):
            continue                    # another game's
        out.append(Kept(str(entry.path), entry.path.stem))
    return out


def _free(stem: str, suffix: str) -> Path:
    GIFTS.mkdir(parents=True, exist_ok=True)
    stem = "".join(c if c.isalnum() or c in " -_" else "" for c in stem).strip()[:60] or "Gift"
    path, n = GIFTS / f"{stem}{suffix}", 2
    while path.exists():
        path, n = GIFTS / f"{stem} {n}{suffix}", n + 1
    return path


def add(path: str, game: str) -> Kept:
    """Copy a gift file into the folder; ValueError when `game` cannot send it."""
    source = Path(path)
    gifts.load(str(source), game=game)
    if source.parent.resolve() == GIFTS.resolve():
        return Kept(str(source), source.stem)
    target = _free(source.stem, source.suffix.lower())
    shutil.copyfile(source, target)
    return Kept(str(target), target.stem)


def keep(gift, name: str) -> Kept:
    path = _free(name, f".{gifts.EXTENSION}")
    gifts.save(str(path), gift)
    return Kept(str(path), path.stem)


def _entry(path: str) -> library.Entry:
    stat = Path(path).stat()
    return library.Entry(Path(path), stat.st_size, stat.st_mtime)


def rename(path: str, name: str) -> str:
    return str(library.rename(GIFTS, _entry(path), name))


def delete(path: str) -> None:
    library.delete(GIFTS, _entry(path))
