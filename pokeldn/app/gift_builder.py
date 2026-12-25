"""A gift tool's one value: a preset, a built gift, an opened file, a mod or a save. Each game's builder module
(pokeldn.frlg.gift.builder, pokeldn.swsh.gift_builder) supplies KINDS, PRESETS, blank(), compile()
and describe(); a built gift reaches the launcher as a .pokegift through --gift-file."""

import importlib
import os

from pokeldn import gifts
from pokeldn.app.paths import SESSION

GAMES = {"frlg-gift": "frlg", "frlg-mods": "frlg", "frlg-save": "frlg", "rse-gift": "rse", "swsh-gift": "swsh"}
MODULES = {"frlg": "pokeldn.frlg.gift.builder", "rse": "pokeldn.rse.gift_builder",
           "swsh": "pokeldn.swsh.gift_builder"}
MODES = (("preset", "Gifts", "gift"), ("event", "Official events", "book-open"),
         ("build", "Create", "sliders-horizontal"), ("file", "My gifts", "folder"),
         ("mod", "Mods", "blocks"), ("save", "Your save", "save"))
# FireRed and LeafGreen split what one launcher does over three tools: the modes of each, and what a preset is there.
SECTIONS = {"frlg-gift": ("preset", "build", "file"), "frlg-mods": ("mod", "preset"), "frlg-save": ("save", "preset")}
PRESET_NAMES = {"frlg-mods": ("Tweaks", "sliders-horizontal"), "frlg-save": ("Read", "eye")}
SAVE_ACTIONS = ("backup", "restore")
# Presets that were cards of the Mystery Gift tool -> the mod each is now.
MOVED = {"doom-e1m1": "doom", "linux": "linux", "kanto3d": "kanto-3d", "bad-apple": "bad-apple"}


def modes(game, tool=""):
    """The modes a tool offers; without one, all of its game's."""
    builder, offered = module(game), SECTIONS.get(tool)
    out = []
    for key, label, icon in MODES:
        if key == "preset" and tool in PRESET_NAMES:
            label, icon = PRESET_NAMES[tool]
        if ((key != "event" or hasattr(builder, "OFFICIAL")) and (key not in ("save", "mod") or game == "frlg")
                and (key != "build" or getattr(builder, "BUILD", True)) and (not offered or key in offered)):
            out.append((key, label, icon))
    return sorted(out, key=lambda m: offered.index(m[0])) if offered else out


def section(preset):
    """The FireRed and LeafGreen tool a preset belongs to."""
    from pokeldn.frlg.gift import builder
    return {builder.BOOSTS: "frlg-mods", builder.GAME_CHANGES: "frlg-mods",
            builder.READOUTS: "frlg-save"}.get(preset.group, "frlg-gift")


def presets(tool):
    """The presets a tool shows."""
    found = module(GAMES[tool]).PRESETS
    if tool not in SECTIONS:
        return list(found)
    return sorted((p for p in found if section(p) == tool), key=lambda p: not hasattr(p, "members"))   # the boosts first


def for_tool(tool, value):
    """-> `value` as `tool` shows it: a mode or a preset of another of the game's tools goes back to its first."""
    offered = [m[0] for m in modes(GAMES[tool], tool)]
    value = normalized(GAMES[tool], value or {"mode": offered[0]})
    if value["mode"] not in offered:
        value["mode"] = offered[0]
    shown = presets(tool)
    if value["preset"] not in {p.key for p in shown}:
        value["preset"] = shown[0].key
    return value


def first(tool):
    """The value of a tool nobody has touched."""
    return for_tool(tool, None)


def migrate(tool_values):
    """Settings written when the Mystery Gift tool also held the mods and the save: that choice goes to its own tool."""
    stored = tool_values.get("frlg-gift", {})
    held = stored.get("values", {}) if isinstance(stored, dict) else {}
    value = held.get("--gift-file") if isinstance(held, dict) else None
    if not isinstance(value, dict):
        return
    old = value.get("preset")
    if value.get("mode") == "save":
        target = "frlg-save"
    elif value.get("mode", "preset") == "preset" and old in MOVED:
        target, value = "frlg-mods", {**value, "mode": "mod", "mod": MOVED[old]}
    elif value.get("mode", "preset") == "preset" and old:
        target = section(module("frlg").PRESET[normalized("frlg", dict(value))["preset"]])
    else:
        return
    if target != "frlg-gift":
        others = {k: v for k, v in held.items() if k in ("--version", "--language", "--channel")}
        tool_values.setdefault(target, {"values": {**others, "--gift-file": value}, "extra": {}})
        held.pop("--gift-file")


def module(game):
    return importlib.import_module(MODULES[game])


def normalized(game, value):
    """Any stored value -> {"mode", "preset", "options", "build", "file"}; a bare path is an opened file.
    "options" holds each preset's settings by preset key."""
    builder = module(game)
    if isinstance(value, str):
        value = {"mode": "file" if value else "preset", "file": value}
    value = dict(value or {})
    value.setdefault("mode", "preset")
    if not isinstance(value.get("options"), dict):
        value["options"] = {}
    if value.get("preset") in getattr(builder, "ALIASES", {}):
        value["preset"], settings = builder.ALIASES[value["preset"]]
        value["options"][value["preset"]] = {**value["options"].get(value["preset"], {}), **settings}
    if value["mode"] not in {m[0] for m in modes(game)}:
        value["mode"] = "preset"
    if hasattr(builder, "OFFICIAL") and value.get("event") not in builder.OFFICIAL.by_key():
        value["event"] = builder.OFFICIAL.load()[0]["key"]
    if not isinstance(value.get("event_ids"), dict):
        value["event_ids"] = {}         # a card id chosen per event card, over the one it was distributed with
    if value.get("preset") not in builder.PRESET:
        value["preset"] = builder.PRESETS[0].key
    value.setdefault("file", "")
    if not isinstance(value.get("mod"), str) or not value["mod"]:
        value["mod"] = "doom"
    if not isinstance(value.get("mod_options"), dict):
        value["mod_options"] = {}       # {mod: {option: what it reads}}, only what is not its default
    if not isinstance(value.get("save"), dict):
        value["save"] = {}
    value["save"].setdefault("action", "backup")
    if value["save"]["action"] not in SAVE_ACTIONS:
        value["save"]["action"] = "backup"
    value["save"].setdefault("file", "")
    if not isinstance(value.get("build"), dict):
        value["build"] = builder.blank()
    return value


def preset_args(game, value):
    """The flags a preset sent as flags passes, its settings applied."""
    preset = module(game).PRESET[value["preset"]]
    arguments = getattr(preset, "arguments", None)
    return list(arguments(value["options"].get(preset.key)) if arguments else preset.args)


def owned_flags(tool) -> frozenset[str]:
    """Every flag the builder can send. An All options value for one of them came after the builder's
    and overrode it: a stale --gift beat --gift event-pokemon, a --buffer-script clashed with a
    preset's --gift, and the launcher refused both before the radio opened."""
    game = GAMES[tool.key]
    found = {"--gift-file"}
    if game == "frlg":
        found |= {"--save-backup", "--save-restore", "--save-resume-dir"} | module(game).MOD_FLAGS
    found |= getattr(module(game), "UNRELEASED_FLAGS", frozenset())
    for preset in module(game).PRESETS:
        variants = [preset.args]
        for member in getattr(preset, "members", ()):
            variants += [preset.arguments({"on": [member.key], "keep": keep}) for keep in (False, True)]
        found |= {arg for args in variants for arg in args if str(arg).startswith("--")}
    return frozenset(found)


def output(tool):
    return str(SESSION / "gifts" / f"{tool.key}.pokegift")


def _built_state(game, value):
    """The form state the launcher gets as a file, or None when a preset goes as flags."""
    if value["mode"] == "event":
        return {}
    if value["mode"] == "build":
        return value["build"]
    if value["mode"] == "preset":
        preset = module(game).PRESET[value["preset"]]
        return None if preset.args else preset.state
    return None


def save_args(value):
    """--save-backup into the library under the run's {stamp}, or --save-restore of the chosen file."""
    from pokeldn.app import saves
    chosen = value["save"]
    if chosen["action"] == "restore":
        return ["--save-restore", chosen["file"]] if chosen["file"] else []
    return ["--save-backup", saves.backup_target(), "--save-resume-dir", saves.partial_dir()]


def save_problem(value):
    from pokeldn.frlg.save import sav
    chosen = value["save"]
    if chosen["action"] != "restore":
        return ""
    if not chosen["file"]:
        return "Choose the save to put on the console."
    try:
        with open(chosen["file"], "rb") as handle:
            if not sav.describe(handle.read()).sound:
                return "This save has no whole copy of a game in it."
    except (OSError, sav.SaveError) as exc:
        return str(exc)
    if not chosen.get("anyway"):
        from pokeldn.app import saves
        check = saves.cached_check(chosen["file"])     # the save panel reads it off the UI thread
        if check is None:
            return "Checking the save's party with PKHeX..."
        illegal = check["illegal"]
        if illegal:
            return (f"PKHeX finds {', '.join(illegal)} in this save's party not legal. Fix it in the "
                    "editor, or turn on Restore anyway.")
    return ""


def args(tool, value):
    game = GAMES[tool.key]
    value = normalized(game, value or first(tool.key))
    if value["mode"] == "save":
        return save_args(value)
    if value["mode"] == "mod":
        from pokeldn.app import mods
        chosen = mods.options_text(value["mod"], value["mod_options"].get(value["mod"]))
        return ["--mod", mods.launch_name(value["mod"]), *(["--mod-options", chosen] if chosen else [])]
    if value["mode"] == "file":
        if not value["file"]:
            return []
        return ["--gift-file", output(tool) if value.get("icon") is not None else value["file"]]
    if _built_state(game, value) is None:
        return preset_args(game, value)
    return ["--gift-file", output(tool)]


def compile(tool, value):
    game = GAMES[tool.key]
    value = normalized(game, value or first(tool.key))
    if value["mode"] == "save":
        raise ValueError("A save backup or restore sends no gift.")
    if value["mode"] == "mod":
        raise ValueError("A mod is not a gift: export it from its page.")
    if value["mode"] == "file":
        if not value["file"]:
            raise ValueError("Add a file or keep a gift first, then pick it here.")
        gift = gifts.load(value["file"], game=game)
        if value.get("icon") is not None:
            gift = gifts.adapter(game).with_icon(gift, value["icon"])
        return gift
    if value["mode"] == "event":
        return module(game).OFFICIAL.gift(value["event"], value["event_ids"].get(value["event"]))
    return module(game).compile(_built_state(game, value))


def prepare(tool, value):
    """Write the built gift where args() points the launcher. A preset sent as flags needs nothing."""
    game = GAMES[tool.key]
    value = normalized(game, value or first(tool.key))
    if value["mode"] in ("save", "mod"):
        return
    if _built_state(game, value) is None and not (value["mode"] == "file" and value.get("icon") is not None):
        return
    path = output(tool)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    gifts.save(path, compile(tool, value))


def problem(tool, value) -> str:
    """Why the gift cannot be sent as it stands, or ""."""
    game = GAMES[tool.key]
    value = normalized(game, value or first(tool.key))
    if value["mode"] == "save":
        return save_problem(value)
    if value["mode"] == "mod":
        from pokeldn.app import mods
        return "" if mods.get(value["mod"]) else "Choose a mod to send."
    if value["mode"] == "preset" and _built_state(game, value) is None:
        preset = module(game).PRESET[value["preset"]]
        check = getattr(preset, "problem", None)
        return check(value["options"].get(preset.key)) if check else ""
    try:
        compile(tool, value)
    except (OSError, ValueError) as exc:
        return str(exc)
    return ""
