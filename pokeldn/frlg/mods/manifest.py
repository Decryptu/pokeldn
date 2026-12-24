"""mod.toml: what a mod says about itself, the same for the app's own mods and for everyone's [docs/frlg_mods.md]."""

import re
import tomllib
from dataclasses import dataclass, field

from pokeldn.frlg.gift import places
from pokeldn.frlg.rom import builds

SCHEMA = 1
FILE = "mod.toml"
RESIDENT, ROM, GIFT, BUILTIN = "resident", "rom", "gift", "builtin"
KINDS = (RESIDENT, ROM, GIFT)           # what a package may hold; BUILTIN is for the app's own
ID = re.compile(r"[a-z0-9][a-z0-9-]{1,39}")
VERSION = re.compile(r"\d{1,5}(\.\d{1,5}){0,3}")
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

# The colours an icon can have, by name: a mod never brings its own.
COLORS = {"blue": "#47AEFA", "teal": "#2FD3C9", "green": "#3DD68C", "yellow": "#FFD60A", "orange": "#FF9F0A",
          "red": "#FD474D", "pink": "#F77FBE", "purple": "#B48CFF", "silver": "#BCC3CE"}
# The icons, all from Pixelarticons (gui/assets/icons).
ICONS = (
    "gamepad", "joystick", "sword", "shield", "skull", "potion", "heart", "crown", "trophy", "castle",
    "sparkles", "star", "zap", "fire", "snowflake", "sun", "moon", "cloud", "cloud-moon", "wind", "waves",
    "leaf", "tree", "tree-pine", "feather", "fish", "dog", "snail", "snake", "t-rex", "bug", "alien",
    "map", "map-pin", "compass", "globe", "earth", "home", "tent", "store", "flag", "ship", "helicopter", "car",
    "truck", "bus", "music", "headphone", "volume-2", "drum", "video", "clapperboard", "camera", "image", "tv",
    "monitor", "computer", "laptop", "terminal", "code", "cpu", "circuit-board", "memory-stick", "robot", "binary",
    "eye", "eye-off", "lightbulb", "magic-edit", "wand", "brush", "colors-swatch", "pipette", "box", "blocks",
    "grid-3x3", "package", "gift", "coins", "diamond-gem", "key", "lock", "clock", "hourglass", "alarm-clock",
    "speed-fast", "speed-slow", "chess", "target", "goal", "bomb", "balloon", "party-popper", "cake", "coffee",
    "user", "users", "human", "message", "script", "book-open", "backpack", "shirt", "tools", "gear", "shuffle",
    "repeat", "bed", "smile", "building",
)
DEFAULT_ICON, DEFAULT_COLOR = "gamepad", "blue"


class ModError(ValueError):
    """What is wrong with a mod, in a sentence the player or the author can act on."""


@dataclass(frozen=True)
class Control:
    press: str
    does: str


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    kind: str
    program: str                        # the package's file with the program, or a built-in's name
    summary: str = ""
    author: str = ""
    description: str = ""
    icon: str = DEFAULT_ICON
    color: str = DEFAULT_COLOR
    controls: tuple = ()
    cartridges: tuple = tuple(sorted(builds.BUILDS))
    place: str = places.PERSON
    homepage: str = ""
    license: str = ""
    source: str = ""                    # the C file it is built from
    screenshots: tuple = ()
    question: str = ""
    on: str = ""
    off: str = ""
    gone: str = ""
    minutes: int = 0                    # measured, for the app's own; else from its size
    extra: dict = field(default_factory=dict, compare=False)

    @property
    def cartridges_text(self):
        """"" when it runs on all twelve."""
        if set(self.cartridges) == set(builds.BUILDS):
            return ""
        return ", ".join(builds.BUILDS[code].name for code in self.cartridges)


def _text(table, key, limit, where, *, required=False, lines=1):
    value = table.get(key, "")
    if not isinstance(value, str):
        raise ModError(f"{where}{key} must be text.")
    value = value.strip()
    if required and not value:
        raise ModError(f"{where}{key} is missing.")
    if len(value) > limit:
        raise ModError(f"{where}{key} is {len(value)} characters; at most {limit} fit.")
    if value.count("\n") >= lines or any(ord(c) < 32 and c != "\n" for c in value):
        raise ModError(f"{where}{key} takes {'one line' if lines == 1 else f'{lines} lines'} at most.")
    return value


def _question(table, key, default):
    """A line the game shows: at most two lines of 36 characters."""
    value = _text(table, key, 74, "[program] ", lines=2) or default
    if any(len(line) > 36 for line in value.split("\n")):
        raise ModError(f"[program] {key} has a line past 36 characters.")
    return value


def _file(value, where):
    if not isinstance(value, str) or not FILE_NAME.fullmatch(value) or ".." in value:
        raise ModError(f"{where} must be a plain file name beside mod.toml.")
    return value


def parse(text, *, builtin=False):
    """-> the Manifest in `text` (a mod.toml), or ModError. Unknown keys are kept in `extra`, so an older app opens a
    newer mod."""
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            raise ModError("mod.toml is not UTF-8 text.") from None
    try:
        data = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError) as error:
        raise ModError(f"mod.toml does not parse: {error}") from None
    schema = data.pop("schema", None)
    if type(schema) is not int or schema < 1:
        raise ModError("mod.toml needs schema = 1.")
    if schema > SCHEMA:
        raise ModError("This mod was made for a newer pokeldn. Update the app first.")
    program = data.pop("program", None)
    if not isinstance(program, dict):
        raise ModError("mod.toml has no [program] table.")
    mod_id = data.pop("id", None)
    if not isinstance(mod_id, str) or not ID.fullmatch(mod_id):
        raise ModError("id takes 2 to 40 lowercase letters, digits and dashes.")
    version = data.pop("version", None)
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ModError('version must be numbers and dots, as in "1.0".')
    name = _text(data, "name", 20, "", required=True)
    kind = program.get("kind")
    if kind not in KINDS and not (builtin and kind == BUILTIN):
        raise ModError(f"[program] kind is one of {', '.join(KINDS)}.")
    if kind == BUILTIN:
        file = _text(program, "file", 40, "[program] ", required=True)
    else:
        file = _file(program.get("file", {ROM: "program.gba", GIFT: "gift.pokegift"}.get(kind, "program.bin")), "[program] file")
    source = _file(program["source"], "[program] source") if program.get("source") else ""
    icon, color = data.get("icon", DEFAULT_ICON), data.get("color", DEFAULT_COLOR)
    if icon not in ICONS:
        raise ModError(f"icon {icon!r} is not in the library. Pick one of: {', '.join(ICONS)}.")
    if color not in COLORS:
        raise ModError(f"color is one of {', '.join(COLORS)}.")
    controls = data.get("controls", [])
    if not isinstance(controls, list) or len(controls) > 12 or not all(isinstance(c, dict) for c in controls):
        raise ModError("controls is a list of at most 12 tables, each with press and does.")
    controls = tuple(Control(_text(c, "press", 24, "controls: ", required=True),
                             _text(c, "does", 60, "controls: ", required=True)) for c in controls)
    cartridges = data.get("cartridges", sorted(builds.BUILDS))
    if not isinstance(cartridges, list) or not cartridges or any(c not in builds.BUILDS for c in cartridges):
        raise ModError(f"cartridges lists some of {', '.join(sorted(builds.BUILDS))}.")
    place = data.get("place", places.PERSON)
    if place not in places.CHOICES:
        raise ModError(f"place is one of {', '.join(places.CHOICES)}.")
    screenshots = data.get("screenshots", [])
    if not isinstance(screenshots, list) or len(screenshots) > 6:
        raise ModError("screenshots is a list of at most 6 files.")
    screenshots = tuple(_file(s, "screenshots") for s in screenshots)
    if any(not s.lower().endswith(".png") for s in screenshots):
        raise ModError("Screenshots are PNG files.")
    homepage = _text(data, "homepage", 200, "")
    if homepage and not homepage.startswith("https://"):
        raise ModError("homepage must start with https://.")
    minutes = data.get("minutes", 0)
    if type(minutes) is not int or not 0 <= minutes <= 600:
        raise ModError("minutes is a whole number.")
    asked = f"Play {name}? The game\nrestarts: save before you do!" if kind == ROM else f"Turn {name} on?"
    known = {"name", "summary", "author", "description", "icon", "color", "controls", "cartridges", "place", "homepage",
             "license", "screenshots", "minutes"}
    return Manifest(
        id=mod_id, name=name, version=version, kind=kind, program=file, source=source, icon=icon, color=color,
        summary=_text(data, "summary", 90, "", required=True), author=_text(data, "author", 60, ""),
        description=_text(data, "description", 1500, "", lines=40), controls=controls,
        cartridges=tuple(sorted(set(cartridges))), place=place, homepage=homepage, license=_text(data, "license", 60, ""),
        screenshots=screenshots, minutes=minutes,
        question=_question(program, "question", asked),
        on=_question(program, "on", f"{name} is on."), off=_question(program, "off", f"{name} is off."),
        gone=_question(program, "gone", f"{name} is gone: the game\nwas closed. Send it again."),
        extra={k: v for k, v in data.items() if k not in known})


def _quoted(value):
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def dumps(m):
    """-> the mod.toml of a Manifest; parse(dumps(m)) == m."""
    lines = [f"schema = {SCHEMA}", f"id = {_quoted(m.id)}", f"name = {_quoted(m.name)}", f"version = {_quoted(m.version)}",
             f"summary = {_quoted(m.summary)}"]
    for key in ("author", "description", "homepage", "license"):
        if getattr(m, key):
            lines.append(f"{key} = {_quoted(getattr(m, key))}")
    lines += [f"icon = {_quoted(m.icon)}", f"color = {_quoted(m.color)}", f"place = {_quoted(m.place)}"]
    if m.minutes:
        lines.append(f"minutes = {m.minutes}")
    if set(m.cartridges) != set(builds.BUILDS):
        lines.append("cartridges = [" + ", ".join(map(_quoted, m.cartridges)) + "]")
    if m.screenshots:
        lines.append("screenshots = [" + ", ".join(map(_quoted, m.screenshots)) + "]")
    if m.controls:
        lines.append("controls = [")
        lines += [f"    {{ press = {_quoted(c.press)}, does = {_quoted(c.does)} }}," for c in m.controls]
        lines.append("]")
    lines += ["", "[program]", f"kind = {_quoted(m.kind)}", f"file = {_quoted(m.program)}"]
    if m.source:
        lines.append(f"source = {_quoted(m.source)}")
    if m.kind in (RESIDENT, ROM):
        lines.append(f"question = {_quoted(m.question)}")
        if m.kind == RESIDENT:
            lines += [f"on = {_quoted(m.on)}", f"off = {_quoted(m.off)}"]
        lines.append(f"gone = {_quoted(m.gone)}")
    return "\n".join(lines) + "\n"
