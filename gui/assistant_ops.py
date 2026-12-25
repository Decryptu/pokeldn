"""Pure and domain-level operations for the AI assistant (gui/assistant.py): Pokemon resolution and building,
Showdown parsing, file/save inspection, bank/event/macro/received queries, and doc lookup."""
import difflib
import os
from pathlib import Path
import time

from pokeldn import pokemon
from pokeldn.app import bank, command, events_gallery, macros, mcp, mods, saves
from pokeldn.app.paths import ROOT

STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")
DOCS_DIR = Path(ROOT) / "docs"


def read_doc(name: str) -> str:
    clean = name[:-3] if name.endswith(".md") else name
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        raise mcp.ToolError("Invalid doc name.")
    path = (DOCS_DIR / f"{clean}.md").resolve()
    try:
        path.relative_to(DOCS_DIR.resolve())
    except ValueError:
        raise mcp.ToolError("Invalid doc name.") from None
    if not path.is_file():
        available = sorted(p.stem for p in DOCS_DIR.glob("*.md")) if DOCS_DIR.is_dir() else []
        raise mcp.ToolError(f"No doc {clean!r}. Available: {', '.join(available[:25])}")
    return path.read_text(encoding="utf-8")


def resolve_named(items: list[dict], wanted: str, label: str, *, allow_id: bool = True) -> dict:
    """Resolve a PKHeX {id, name} entry by optional numeric ID, exact name, or unambiguous prefix."""
    raw = str(wanted).strip()
    if not raw:
        raise mcp.ToolError(f"{label} is required.")
    if allow_id and raw.isdigit():
        num = int(raw)
        by_id = next((x for x in items if x.get("id") == num), None)
        if by_id is not None:
            return by_id
    low = raw.lower()
    exact = next((x for x in items if str(x.get("name", "")).lower() == low), None)
    if exact is not None:
        return exact
    prefixed = [x for x in items if str(x.get("name", "")).lower().startswith(low)]
    if len(prefixed) == 1:
        return prefixed[0]
    names = [str(x.get("name", "")) for x in items if x.get("name")]
    close = difflib.get_close_matches(raw, names, 4, 0.55)
    hint = f" Did you mean {', '.join(close)}?" if close else ""
    raise mcp.ToolError(f"Unknown {label} {wanted!r}.{hint}")


def resolve_species(game_key: str, game_name: str, species: str) -> dict:
    try:
        return resolve_named(pokemon.SERVICE.species(game_key), species, f"species in {game_name}", allow_id=False)
    except mcp.ToolError as exc:
        if "is required" in str(exc):
            raise mcp.ToolError("species is required.") from None
        raise


def species_id_by_name(name: str) -> int:
    """Resolve a species name across every game PKHeX supports (for cross-game GTS queries)."""
    merged: dict[int, dict] = {}
    for game in pokemon.EXTENSIONS:
        try:
            for item in pokemon.SERVICE.species(game):
                merged.setdefault(item["id"], item)
        except Exception:  # noqa: BLE001
            continue
    return resolve_named(list(merged.values()), name, "species", allow_id=False)["id"]


def validate_stats(stats: dict, label: str, low: int, high: int) -> dict:
    out = {}
    for k, v in stats.items():
        key = str(k).lower()
        if key not in STAT_KEYS:
            raise mcp.ToolError(f"{label}: unknown stat {k!r}; use {', '.join(STAT_KEYS)}.")
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise mcp.ToolError(f"{label}.{key}: integer {low} to {high}.")
        out[key] = v
    if label == "evs" and sum(out.values()) > 510:
        raise mcp.ToolError("evs: total EVs cannot exceed 510.")
    return out


def offer_item(info: dict, **extra) -> dict:
    item = {"file": info["file"], "summary": pokemon.summary(info), "legal": bool(info.get("legal")),
            "species": info.get("species_id"), "shiny": bool(info.get("shiny")), "form_id": info.get("form_id", 0)}
    item.update(extra)
    return item


def shown_value(field, value):
    """A field's value as a model reads it: an offer's summaries, never its record."""
    if field.kind == "pokemon":
        return [v.get("summary", "") for v in command.offers(value) if v.get("file")]
    if field.kind == "builder":
        return "(set in the app)"
    return value


def list_mystery_gifts(game: str, trainer: dict, search: str = "", limit: int = 25) -> list:
    gifts = pokemon.SERVICE.gift_events(game, trainer)
    words = search.lower().split()
    found = []
    for g in gifts:
        haystack = " ".join(str(g.get(k, "") or "") for k in ("title", "species", "form", "card_id", "ot", "trainer_id")).lower()
        if all(w in haystack for w in words):
            found.append(g)
    out = []
    for g in found[:max(1, min(limit, 200))]:
        row = {"gift": g["key"], "title": g.get("title"), "date": g.get("date"), "species": g.get("species"),
               "level": g.get("level"), "shiny": g.get("shiny"), "legal": g.get("legal")}
        for extra in ("card_id", "form", "ot", "trainer_id", "language", "ball", "held_item", "moves", "tera"):
            if g.get(extra):
                row[extra] = g[extra]
        if g.get("home_tracker"):
            row["home_tracker"] = pokemon.HOME_TRACKER_WARNINGS.get(g["home_tracker"], g["home_tracker"])
        if g.get("refused"):
            row["refused"] = g["refused"]
        out.append(row)
    return out


def pokemon_options(game: str, species: str, trainer: dict, form: str = "", version: str = "") -> dict:
    from gui.views.pokemon import VERSIONS
    match = resolve_species(game, game, species)
    pk_version = VERSIONS.get(version, version)
    form_id = 0
    if form:
        base = pokemon.SERVICE.options(game, match["id"], trainer, pk_version, 0)
        form_id = resolve_named(base.get("forms", []), form, "form")["id"]
    opts = pokemon.SERVICE.options(game, match["id"], trainer, pk_version, form_id)
    encounters = pokemon.SERVICE.encounters(game, match["id"], trainer, pk_version, form_id)
    out = {
        "species": match["name"], "species_id": match["id"], "form_id": form_id,
        "forms": [f["name"] for f in opts.get("forms", [])],
        "natures": list(pokemon.NATURES),
        "abilities": [a["name"] for a in opts.get("abilities", [])],
        "balls": [b["name"] for b in opts.get("balls", [])],
        "held_items_count": len(opts.get("held", [])),
        "gendered": bool(opts.get("gendered")),
        "encounters": [{"key": e["key"], "kind": e.get("kind"), "place": e.get("place"),
                        "level_min": e.get("level_min"), "level_max": e.get("level_max"),
                        "shiny": e.get("shiny")} for e in encounters[:25]],
    }
    if opts.get("tera"):
        out["tera_types"] = [x["name"] for x in opts["tera"]]
    for flag in ("alpha", "gigantamax", "dynamax", "size"):
        if opts.get(flag) is not None:
            out[flag] = opts[flag]
    return out


def build_pokemon_item(game_key: str, game_name: str, trainer: dict, version: str, species: str,
                       level: int = 0, shiny: bool = False, nickname: str = "", form: str = "",
                       nature: str = "", ability: str = "", gender: str = "", held_item: str = "",
                       ball: str = "", moves: list | None = None, ivs: dict | None = None,
                       evs: dict | None = None, alpha: bool | None = None, tera: str = "",
                       gigantamax: bool | None = None, dynamax_level: int | None = None,
                       friendship: int | None = None, size: int | None = None, encounter: str = "") -> dict:
    match = resolve_species(game_key, game_name, species)
    options: dict = {}
    need_opts = any(x not in ("", None, []) for x in (form, ability, held_item, ball, tera))
    opts = pokemon.SERVICE.options(game_key, match["id"], trainer, version, 0) if need_opts else None
    if form:
        form_id = resolve_named(opts.get("forms", []), form, "form")["id"]
        options["form"] = form_id
        if any(x not in ("", None, []) for x in (ability, held_item, ball, tera)):
            opts = pokemon.SERVICE.options(game_key, match["id"], trainer, version, form_id)
    if nature:
        nature_items = [{"id": i, "name": name} for i, name in enumerate(pokemon.NATURES)]
        options["nature"] = resolve_named(nature_items, nature, "nature")["id"]
    if ability:
        options["ability"] = resolve_named(opts.get("abilities", []), ability, "ability")["id"]
    if gender:
        options["gender"] = 0 if gender == "male" else 1
    if held_item:
        options["held_item"] = resolve_named(opts.get("held", []), held_item, "held_item")["id"]
    if ball:
        options["ball"] = resolve_named(opts.get("balls", []), ball, "ball")["id"]
    if tera:
        if not opts.get("tera"):
            raise mcp.ToolError(f"{game_name} does not support Tera Types.")
        options["tera"] = resolve_named(opts["tera"], tera, "tera")["id"]
    if moves:
        if len(moves) > 4:
            raise mcp.ToolError("A Pokemon can have at most 4 moves.")
        move_names = pokemon.SERVICE.names(game_key, "moves")
        options["moves"] = [resolve_named(move_names, str(m), "move")["id"] for m in moves]
    if ivs:
        options["ivs"] = validate_stats(ivs, "ivs", 0, 31)
    if evs:
        options["effort"] = validate_stats(evs, "evs", 0, 252)
    if alpha is not None:
        options["alpha"] = bool(alpha)
    if gigantamax is not None:
        options["gigantamax"] = bool(gigantamax)
    if dynamax_level is not None:
        if not 0 <= dynamax_level <= 10:
            raise mcp.ToolError("dynamax_level: 0 to 10.")
        options["dynamax_level"] = dynamax_level
    if friendship is not None:
        if not 0 <= friendship <= 255:
            raise mcp.ToolError("friendship: 0 to 255.")
        options["friendship"] = friendship
    if size is not None:
        if not 0 <= size <= 255:
            raise mcp.ToolError("size: 0 to 255.")
        options["size"] = size
    if encounter:
        options["encounter"] = encounter

    info = pokemon.SERVICE.make(game_key, match["id"], trainer, level=int(level or 0),
                                shiny=bool(shiny), nickname=nickname, version=version, options=options)
    if not info.get("legal") and not pokemon.SERVICE.allow_illegal:
        raise mcp.ToolError(f"PKHeX built no legal {match['name']} with these choices in {game_name}: "
                            f"{info.get('problems') or info.get('report') or 'illegal'}")
    return offer_item(info)


def build_showdown_items(game_key: str, trainer: dict, version: str, paste: str,
                         max_count: int | None) -> tuple[list[dict], list[dict], int]:
    if not paste.strip():
        raise mcp.ToolError("paste is empty.")
    sets = pokemon.SERVICE.paste(game_key, paste, trainer, version)
    if not sets:
        raise mcp.ToolError("No Showdown sets found in paste.")
    errors = [f"{s.get('species') or f'Set {i}'}: {err}"
              for i, s in enumerate(sets, start=1) for err in s.get("errors", [])]
    if errors:
        raise mcp.ToolError("Showdown paste errors: " + "; ".join(errors))
    built, details = [], []
    chosen_sets = sets if max_count is None else sets[:max(1, max_count)]
    for s in chosen_sets:
        info = pokemon.SERVICE.make(game_key, s["species_id"], trainer, level=int(s.get("level") or 0),
                                    shiny=bool(s.get("shiny")), nickname=s.get("nickname", ""),
                                    version=version, options=s.get("options") or {})
        if not info.get("legal") and not pokemon.SERVICE.allow_illegal:
            raise mcp.ToolError(f"PKHeX could not build a legal {s.get('species')}: "
                                f"{info.get('problems') or info.get('report') or 'illegal'}")
        item = offer_item(info)
        built.append(item)
        details.append({"summary": item["summary"], "legal": item["legal"],
                        **({"notes": s["notes"]} if s.get("notes") else {})})
    return built, details, len(sets)


def inspect_pokemon(path: str, game: str = "") -> dict:
    resolved = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(resolved):
        raise mcp.ToolError(f"No file at {resolved}.")
    if not game:
        ext = os.path.splitext(resolved)[1].lower().lstrip(".")
        game = bank.GAME_OF.get(ext, "")
        if not game:
            raise mcp.ToolError(f"Cannot infer game from '.{ext}'; pass game (e.g. sv, swsh, bdsp, pla, za, lgpe, frlg).")
    info = pokemon.SERVICE.check(game, resolved)
    out = {"file": resolved, "game": game, "summary": pokemon.summary(info), "legal": bool(info.get("legal"))}
    for k in ("species", "form", "level", "shiny", "alpha", "nickname", "nature", "ability", "gender",
              "ball", "held_item", "moves", "ivs", "evs", "ot", "tid", "sid", "language",
              "encounter", "place", "problems", "report"):
        if info.get(k) not in (None, "", []):
            out[k] = info[k]
    if info.get("home_tracker"):
        out["home_tracker"] = pokemon.HOME_TRACKER_WARNINGS.get(info["home_tracker"], info["home_tracker"])
    return out


def list_bank(search: str = "", limit: int = 50) -> list:
    words = search.lower().split()
    return [{"id": e.id, "game": e.game, "summary": e.summary, "shiny": e.shiny, "legal": e.legal, "added": e.when}
            for e in bank.entries() if all(w in f"{e.summary} {e.game}".lower() for w in words)][:max(1, limit)]


def bank_destinations(id: str, trainer_for) -> dict:   # noqa: A002
    entry = bank.find(id)
    if entry is None:
        raise mcp.ToolError(f"No banked Pokemon {id!r}; list_bank gives the ids.")
    return {"id": entry.id, "summary": entry.summary, "game": entry.game,
            "destinations": bank.destinations(entry, trainer_for(entry.game))}


def list_received(folder: str, limit: int = 20) -> list:
    resolved = os.path.expanduser(folder)
    try:
        files = [e for e in os.scandir(resolved) if e.is_file() and not e.name.startswith(".")]
    except OSError:
        return []
    files.sort(key=lambda e: e.stat().st_mtime, reverse=True)
    return [{"name": e.name, "path": e.path, "received": time.strftime("%Y-%m-%d %H:%M", time.localtime(e.stat().st_mtime))}
            for e in files[:max(1, limit)]]


def list_raid_events(game: str = "sv", search: str = "", limit: int = 25) -> dict:
    if game not in ("sv", "swsh"):
        raise mcp.ToolError("game: sv or swsh.")
    if not events_gallery.present(game=game):
        return {"game": game, "downloaded": False, "events": [],
                "note": "Events Gallery is not downloaded yet; download it from the raid tool in the app."}
    entries = events_gallery.index(game=game)
    words = search.lower().split()
    matched = [e for e in entries
               if all(w in f"{e.title} {' '.join(e.species)} {e.key}".lower() for w in words)]
    return {"game": game, "downloaded": True, "total": len(entries),
            "events": [{"key": e.key, "title": e.title, "number": e.number,
                        "species": list(e.species), "catch_once": list(e.catch_once)}
                       for e in matched[:max(1, min(limit, 100))]]}


def list_saves() -> list:
    return [{"name": e.name, "path": e.path, "cartridge": e.cartridge, "source": e.source,
             "saved": e.when, "sound": e.sound, "trainer": e.trainer}
            for e in saves.entries()]


def inspect_save(save: str, box: int | None = None) -> dict:
    target = os.path.abspath(os.path.expanduser(save))
    if not os.path.isfile(target):
        found = next((e for e in saves.entries() if e.name.lower() == save.strip().lower()), None)
        if found is None:
            raise mcp.ToolError(f"No save {save!r}; list_saves lists saved files or pass a .sav path.")
        target = found.path
    data = Path(target).read_bytes()
    info = pokemon.SERVICE.save_read(data)
    out = {"path": target, "trainer": info.get("trainer"), "party": info.get("party"),
           "boxes": info.get("boxes")}
    if box is not None:
        if not 1 <= box <= 14:
            raise mcp.ToolError("box: 1 to 14.")
        mons = pokemon.SERVICE.save_box(data, box - 1)
        out["box"] = box
        out["box_pokemon"] = [{"slot": i + 1, **m} for i, m in enumerate(mons) if m is not None]
    return out


def list_macros() -> list:
    out = []
    for e in macros.entries():
        row = {"name": e.name, "path": str(e.path)}
        if e.error:
            row["error"] = e.error
        else:
            try:
                loaded = macros.load(e.path)
                row["steps"] = len(loaded.setup) + len(loaded.loop)
            except Exception as exc:  # noqa: BLE001
                row["error"] = str(exc)
        out.append(row)
    return out


# FireRed and LeafGreen mods (docs/frlg_mods.md)

MOD_FILES = (".c", ".h", ".toml", ".md")
MAX_MOD_FILE = 256 * 1024


def list_mods() -> dict:
    from pokeldn.frlg.mods import kit, library
    return {
        "mods": [{"id": m.id, "name": m.manifest.name, "version": m.manifest.version, "summary": m.manifest.summary,
                  "comes_with_pokeldn": mods.is_bundled(m.id), "kind": m.manifest.kind, "starts_from": m.manifest.place,
                  "minutes_to_send": library.minutes(m),
                  "controls": {c.press: c.does for c in m.manifest.controls},
                  "options": [{"key": o.key, "label": o.label, "help": o.help, "default": o.show(o.default),
                               "takes": list(o.values) or ("on or off" if o.kind == "switch" else f"{o.low} to {o.high}")}
                              for o in m.manifest.options]} for m in mods.every()],
        "projects": [{"project": p.folder.name, "name": p.name, "folder": str(p.folder), "error": p.error} for p in mods.projects()],
        "unreadable": [{"file": path.name, "why": why} for path, why in mods.broken()],
        "can_build": not kit.ready(), "to_build": kit.ready()}


def mod_kit() -> dict:
    """What there is to know to write a mod: the header, a mod that works, the looks a mod can have."""
    from pokeldn.frlg.mods import kit, manifest
    return {"guide": "pokeldn://docs/frlg_mods", "pokeldn.h": kit.data(kit.HEADER), "example mod.c": kit.data("template.c"),
            "icons": list(manifest.ICONS), "colors": list(manifest.COLORS), "to_build": kit.ready()}


def _project(project: str) -> Path:
    try:
        return mods.project(project)
    except mods.ModError as error:
        raise mcp.ToolError(str(error)) from None


def _mod_file(project: str, file: str) -> Path:
    from pokeldn.frlg.mods import manifest
    folder = _project(project)
    if not manifest.FILE_NAME.fullmatch(file) or not file.lower().endswith(MOD_FILES):
        raise mcp.ToolError(f"A project's text files are named like mod.c and end in {', '.join(MOD_FILES)}.")
    path = folder / file
    if path.is_symlink():
        raise mcp.ToolError(f"{file} is a link to another file.")
    return path


def read_mod_project(project: str) -> dict:
    folder, files = _project(project), {}
    for path in sorted(folder.iterdir()):
        if path.is_file() and not path.is_symlink() and path.suffix.lower() in MOD_FILES and path.name != "pokeldn.h" \
                and path.stat().st_size <= MAX_MOD_FILE:
            files[path.name] = path.read_text(encoding="utf-8", errors="replace")
    return {"project": folder.name, "folder": str(folder), "files": files}


def write_mod_file(project: str, file: str, content: str) -> dict:
    path = _mod_file(project, file)
    if len(content.encode()) > MAX_MOD_FILE:
        raise mcp.ToolError("That file is too long for a mod's source.")
    path.write_text(content, encoding="utf-8")
    return {"written": file, "lines": content.count("\n") + 1, "next": "build_mod"}


def check_mod(path: str) -> dict:
    from pokeldn.frlg.mods import kit, package
    try:
        mod = package.read(os.path.abspath(os.path.expanduser(path)))
    except mods.ModError as error:
        return {"works": False, "why": str(error)}
    return {"works": True, "report": kit.report(mod), "description": mod.manifest.description,
            "source": mod.files.get(mod.manifest.source, b"").decode("utf-8", "replace")}
