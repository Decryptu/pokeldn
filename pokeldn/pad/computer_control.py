"""Pokemon Automation Computer Control's controller files as macros [docs/hardware_pad.md, Pokemon
Automation]: a recording ("Record Keyboard Controller"), a saved controller table and a saved turbo
macro table."""
import json
import re

from pokeldn.pad.macro import MAX_MS, Macro, MacroError, check_steps

PRO_CONTROLLER = "NS1: Pro Controller"
BUTTONS = {
    **{name: name for name in ("A", "B", "X", "Y", "L", "R", "ZL", "ZR")},
    "-": "MINUS", "+": "PLUS", "LJ": "LSTICK", "RJ": "RSTICK", "HOME": "HOME", "Home": "HOME",
    "CAPTURE": "CAPTURE", "Capture": "CAPTURE",
    "Up": "UP", "Down": "DOWN", "Left": "LEFT", "Right": "RIGHT",
}
DPAD = {"none": "", "up": "UP", "up-right": "UPRIGHT", "right": "RIGHT", "down-right": "DOWNRIGHT",
        "down": "DOWN", "down-left": "DOWNLEFT", "left": "LEFT", "up-left": "UPLEFT"}
TURBO = {
    **{f"button-{name}": name for name in ("A", "B", "X", "Y", "L", "R", "ZL", "ZR")},
    "button-plus": "PLUS", "button-minus": "MINUS", "left-joy-click": "LSTICK",
    "right-joy-click": "RSTICK", "dpad-left": "LEFT", "dpad-right": "RIGHT", "dpad-up": "UP",
    "dpad-down": "DOWN",
}
UNITS = {"": 1, "ms": 1, "millisecond": 1, "milliseconds": 1,
         "s": 1000, "secs": 1000, "second": 1000, "seconds": 1000,
         "min": 60_000, "minute": 60_000, "minutes": 60_000,
         "h": 3_600_000, "hour": 3_600_000, "hours": 3_600_000}
TICK_MS = 8     # the older files' whole-number durations count 8 ms ticks


def _duration(value, at: str) -> int:
    """Milliseconds from a number or a text such as "2000 ms" or "1 min + 30 s"."""
    total = None
    if isinstance(value, int) and not isinstance(value, bool):
        total = value
    elif isinstance(value, str):
        terms = [re.fullmatch(r"\s*(\d+)\s*([a-z]*)\s*", term) for term in value.replace(",", "").split("+")]
        if all(term and term[2] in UNITS for term in terms):
            total = sum(int(term[1]) * UNITS[term[2]] for term in terms)
    if total is None:
        raise MacroError(f"{at}: the duration {value!r} is not understood")
    if not 0 <= total <= MAX_MS:
        raise MacroError(f"{at}: the duration must be from 0 to {MAX_MS} ms")
    return total


def _axis(value, at: str) -> float:
    """A 0..255 axis, 128 at rest, as -1.0 .. 1.0."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 255:
        raise MacroError(f"{at}: a stick position must be from 0 to 255")
    return (value - 128) / (128 if value <= 128 else 127)


def _stick(row: dict, side: str, at: str) -> list | None:
    """[x, y], y up; None at rest. The float fields win over the older 0..255 ones, whose y is down."""
    letter = side[0]
    x = _axis(row.get(f"{letter}x", row.get(f"{side}_x", 128)), at)
    y = -_axis(row.get(f"{letter}y", row.get(f"{side}_y", 128)), at)
    out = []
    for value in (row.get(f"{letter}xf", x), row.get(f"{letter}yf", y)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise MacroError(f"{at}: a stick position must be a number")
        out.append(round(max(-1.0, min(1.0, value)), 4) + 0.0)
    return out if any(out) else None


def _state(row: dict, at: str) -> dict:
    """The held input of one row as a press step without its times; empty when nothing is held."""
    if row.get("is_neutral") is True:
        return {}
    buttons, dpad = row.get("buttons", ""), row.get("dpad", "none")
    if not isinstance(buttons, str) or not isinstance(dpad, str):
        raise MacroError(f"{at}: buttons and dpad must be text")
    keys = []
    for name in buttons.split():
        if name == "none":
            continue
        if name not in BUTTONS:
            raise MacroError(f"{at}: the controller board has no button {name!r}")
        keys.append(BUTTONS[name])
    if dpad not in DPAD:
        raise MacroError(f"{at}: unknown D-pad position {dpad!r}")
    if DPAD[dpad]:
        keys.append(DPAD[dpad])
    held = {"press": list(dict.fromkeys(keys))} if keys else {}
    for side in ("left", "right"):
        if stick := _stick(row, side, at):
            held[side] = stick
    if held:
        held.setdefault("press", [])
    return held


def _schedule(data: dict) -> list[tuple[dict, int]]:
    kind = data.get("controller_class", data.get("ControllerClass"))
    if kind != PRO_CONTROLLER:
        raise MacroError(f"this file is for the controller {kind!r}; only {PRO_CONTROLLER!r} can be imported")
    rows = data.get("history", data.get("Schedule"))
    if not isinstance(rows, list):
        raise MacroError("this Pokémon Automation file holds no steps")
    out = []
    for n, row in enumerate(rows, 1):
        at = f"row {n}"
        if not isinstance(row, dict):
            raise MacroError(f"{at} must be an object")
        out.append((_state(row, at), _duration(row.get("ms", row.get("duration_in_ms")), at)))
    return out


def _timed(row: dict, name: str, at: str, missing=None) -> int:
    if f"{name}Ms" in row:
        return _duration(row[f"{name}Ms"], at)
    ticks = row.get(name)
    if isinstance(ticks, int) and not isinstance(ticks, bool):
        return _duration(ticks * TICK_MS, at)
    if missing is None:
        raise MacroError(f"{at} has no {name.lower()} duration")
    return missing


def _turbo(rows: list) -> list[tuple[dict, int]]:
    out = []
    for n, row in enumerate(rows, 1):
        at = f"row {n}"
        action = row.get("Action") if isinstance(row, dict) else None
        if action == "no-action":
            continue
        if action == "wait":
            out.append(({}, _timed(row, "Wait", at)))
            continue
        if action in ("left-joystick", "right-joystick"):
            side = action.split("-")[0]
            stick = _stick({f"{side}_x": row.get("MoveDirectionX", 128),
                            f"{side}_y": row.get("MoveDirectionY", 128)}, side, at)
            held = {"press": [], side: stick} if stick else {}
        elif action in TURBO:
            held = {"press": [TURBO[action]]}
        else:
            raise MacroError(f"{at}: unknown action {action!r}")
        out.append((held, _timed(row, "Hold", at)))
        out.append(({}, _timed(row, "Release", at, 0)))
    return out


def recognises(data) -> bool:
    """Whether parsed JSON is one of Computer Control's controller files."""
    if isinstance(data, list):
        return bool(data) and all(isinstance(row, dict) and "Action" in row for row in data)
    return isinstance(data, dict) and ("controller_class" in data or "ControllerClass" in data)


def from_data(data, name: str) -> Macro:
    rows = _turbo(data) if isinstance(data, list) else _schedule(data)
    steps = []
    for held, ms in rows:
        if ms == 0:
            continue
        if held:
            steps.append({**held, "ms": ms, "after": 0})
        elif steps and "press" in steps[-1] and steps[-1]["after"] == 0:
            steps[-1]["after"] = ms
        else:
            steps.append({"wait": ms})
    if not steps:
        raise MacroError("this Pokémon Automation file holds no steps")
    check_steps(steps)
    return Macro(name=name, loop=steps)


def loads(text: str, name: str) -> Macro | None:
    """The macro in a Computer Control file, None when `text` is something else."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return from_data(data, name) if recognises(data) else None
