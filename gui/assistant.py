"""What an AI assistant can do in the app (pokeldn.app.mcp, docs/ai_assistants.md): the same pages and the same
Start a person presses, so every check the app makes still applies and the person sees each step happen.

Reads run on the server's thread; whatever changes a page's state runs on the UI loop (call_ui). Actions
open a pop-up first unless Settings' "Ask before each action" is off or the person chose "Allow until pokeldn
closes"."""
import difflib
import os
from pathlib import Path
import threading
import time

import flet as ft

from gui import board, theme as t
from pokeldn import __version__, plugins, pokemon
from pokeldn.app import bank, command, events_gallery, macros, mcp, saves
from pokeldn.app.i18n import t as tr
from pokeldn.app.paths import ROOT
from pokeldn.app.settings import GEN3, TRAINER_LANGUAGES, VERSION_GAME, switch_ids_valid

# What a model may change: setting -> (type, what it is). Paths and plugins stay with the person.
SETTINGS = {
    "receiver_owns": (bool, "Traded Pokemon the app builds get the receiving console's trainer."),
    "per_game_trainer": (bool, "Keep a separate trainer per game/version instead of one shared trainer."),
    "retry_trades": (bool, "A failed trade run retries up to 3 times."),
    "board_screen": (bool, "Show the board's screen in the Session panel."),
    "capture": (bool, "Record every session for bug reports."),
    "private_logs": (bool, "Mask names, IDs and paths in the logs (and in session_status)."),
    "board_trace": (bool, "Record the board's serial traffic in session records."),
    "check_updates": (bool, "Check for app updates at launch."),
    "sprites": (bool, "Download Pokemon sprites."),
    "allow_illegal": (bool, "Allow Pokemon PKHeX flags as non-legal (never on the GTS)."),
    "bank_illegal": (bool, "Keep non-legal Pokemon when importing into the bank."),
    "home_tracker": (("empty", "made"), "HOME tracker for built Pokemon: empty or made."),
    "ot": (str, "Default trainer name (OT) for built Pokemon."),
    "gender": ((0, 1), "Default trainer gender: 0 male, 1 female."),
    "language": (tuple(sorted(TRAINER_LANGUAGES)),
                 "Trainer language (PKHeX id): 1 JPN, 2 ENG, 3 FRE, 4 ITA, 5 GER, 7 SPA, 8 KOR, 9 CHS, 10 CHT."),
    "tid": (int, "Gen 3 trainer ID, 0-65535."),
    "sid": (int, "Gen 3 secret ID, 0-65535."),
    "switch_tid": (int, "Switch games' six-digit trainer ID, 0-999999."),
    "switch_sid": (int, "Switch games' secret ID part, 0-4294."),
    "tx_power": ((0, 8.5, 11, 15, 20), "Board transmit power cap in dBm; 0 is automatic."),
}
LIMITS = {"tid": (0, 65535), "sid": (0, 65535), "switch_tid": (0, 999_999), "switch_sid": (0, 4294)}
SIMPLE = {"text", "number", "choice", "switch", "code", "linkcode", "multi", "species", "move", "item", "ball",
          "raidseed", "lairseed", "file"}
STRUCTURED = {"rewards", "encounter", "raidpartners", "raideventboss", "raidevent", "raidden"}
PAGES = ("games", "board", "bank", "gts", "controller", "docs", "plugins", "settings")
STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")
EXT_GAME = {".pk9": "sv", ".pk8": "swsh", ".pb8": "bdsp", ".pa8": "pla", ".pa9": "za", ".pb7": "lgpe", ".pk3": "frlg"}
DOCS_DIR = Path(ROOT) / "docs"
WAIT_ANSWER = 180      # seconds a confirmation waits for the person


_serving = None      # the Assistant whose server runs: one per process, however many pages it served


class Assistant:
    def __init__(self, app, view):
        """`view(key)` -> that page's view, built if needed, called on the UI loop (gui/main.py)."""
        self.app, self.view = app, view
        self.allow_all = False      # "Allow until pokeldn closes"
        self.http: mcp.Http | None = None
        self.server: mcp.Server | None = None
        self.calls = 0
        self.last_tool = ""
        self.listeners: list = []   # Settings' status line, called on the UI loop after a call
        self._ask_lock = threading.Lock()

    # The server

    def start(self) -> str:
        """Starts the server; -> its URL, or raises OSError."""
        global _serving
        if self.http is not None:
            return self.http.url
        if _serving is not None and _serving is not self:
            _serving.stop()     # a page that reconnected replaces the one before, which keeps the port otherwise
        s = self.app.settings
        if not s.mcp_token:
            s.mcp_token = mcp.new_token()
            s.save()
        server = mcp.Server(
            self.tools(), self.ask, __version__,
            resources=self.resources(),
            resource_templates=self.resource_templates(),
            prompts=self.prompts(),
        )
        server.on_call = self._called
        self.server = server
        self.http = mcp.Http(server, s.mcp_token)
        _serving = self
        return self.http.url

    def stop(self) -> None:
        global _serving
        if _serving is self:
            _serving = None
        if self.http is not None:
            self.http.stop()
            self.http = None
        self.server = None
        self.allow_all = False

    def rotate_token(self) -> str:
        """Generates a fresh bearer token and restarts the HTTP server so old HTTP tokens stop working."""
        s = self.app.settings
        s.mcp_token = mcp.new_token()
        s.save()
        was_running = self.http is not None
        if was_running:
            self.stop()
            return self.start()
        return ""

    def reset_allow_all(self) -> None:
        self.allow_all = False
        self.app.ui(lambda: [f() for f in list(self.listeners)])

    @property
    def client_name(self) -> str:
        return self.server.client if self.server else ""

    def _called(self, name: str) -> None:
        self.calls += 1
        self.last_tool = name
        self.app.ui(lambda: [f() for f in list(self.listeners)])

    # Confirmation

    def ask(self, tool: mcp.Tool, arguments: dict, client: str) -> bool:
        with self._ask_lock:
            if not self.app.settings.mcp_ask or self.allow_all:
                return True
            answer, done, opened = [False], threading.Event(), [False]
            who = client or tr("assistant.an_assistant", "An AI assistant")
            shown = dict(arguments)
            if isinstance(shown.get("tool"), str):     # the tool as the Games page names it, not its key
                try:
                    game, found = self.find(shown["tool"])
                    shown["tool"] = f"{game.name} · {found.name}"
                except mcp.ToolError:
                    pass

            def show():
                def close(value, always=False):
                    def go(e):
                        answer[0] = value
                        self.allow_all = self.allow_all or always
                        if opened[0]:
                            opened[0] = False
                            self.app.page.pop_dialog()
                        done.set()
                        if always:
                            for f in list(self.listeners):
                                f()
                    return go
                dialog = t.dialog(
                    title=ft.Row([t.pixel_icon("sparkles", color=t.BLUE),
                                  t.text(tr("assistant.wants_to", "{who} wants to", who=who), 17,
                                         weight=ft.FontWeight.W_600)], spacing=10),
                    content=ft.Column([t.text(mcp.describe(tool, shown), 14, t.TEXT, selectable=True),
                                       t.text(tr("assistant.ask_hint", "Turn this question off in Settings, AI assistants."),
                                              12, t.FAINT)], tight=True, spacing=10, width=440),
                    actions=[t.secondary_button(tr("assistant.deny", "Deny"), close(False)),
                             t.secondary_button(tr("assistant.allow_all", "Allow until pokeldn closes"), close(True, True)),
                             t.button(tr("assistant.allow", "Allow"), close(True), "check")])

                def dismissed(e):
                    opened[0] = False
                    done.set()
                dialog.on_dismiss = dismissed
                opened[0] = True
                self.app.page.show_dialog(dialog)

            self.app.ui(show)
            if not done.wait(WAIT_ANSWER):
                def cleanup():
                    if opened[0]:
                        opened[0] = False
                        try:
                            self.app.page.pop_dialog()
                        except Exception:  # noqa: BLE001
                            pass
                self.app.ui(cleanup)
            return answer[0]

    # Helpers

    def call_ui(self, fn, timeout: float = 30):
        """fn() on the UI loop -> its result; its exception is raised here."""
        out, done = {}, threading.Event()

        def run():
            try:
                out["value"] = fn()
            except BaseException as exc:  # noqa: BLE001
                out["error"] = exc
            finally:
                done.set()
        self.app.ui(run)
        if not done.wait(timeout):
            raise mcp.ToolError("The app did not answer in time; is its window frozen?")
        if "error" in out:
            raise out["error"]
        return out.get("value")

    def catalog(self):
        return plugins.games()

    def find(self, key: str):
        for game in self.catalog():
            for tool in game.tools:
                if tool.key == key:
                    return game, tool
        keys = [x.key for g in self.catalog() for x in g.tools]
        close = difflib.get_close_matches(key, keys, 3, 0.5)
        raise mcp.ToolError(f"No tool {key!r}." + (f" Did you mean {', '.join(close)}?" if close else "")
                            + " list_tools gives the keys.")

    def values(self, tool) -> dict:
        return self.app.settings.tool_values.get(tool.key, {}).get("values", {})

    def trainer(self, game: str) -> dict:
        return self.app.settings.trainer(game)

    def _version_for(self, tool) -> str:
        from gui.views.pokemon import VERSIONS
        return VERSIONS.get(str(self.values(tool).get("--version", "")), "")

    def _resolve_species(self, game_key: str, game_name: str, species: str) -> dict:
        wanted = species.strip().lower()
        if not wanted:
            raise mcp.ToolError("species is required.")
        known = pokemon.SERVICE.species(game_key)
        match = (next((x for x in known if x["name"].lower() == wanted), None)
                 or next((x for x in known if x["name"].lower().startswith(wanted)), None))
        if match is None:
            names = [x["name"] for x in known]
            close = difflib.get_close_matches(species.strip(), names, 4, 0.55)
            hint = f" Did you mean {', '.join(close)}?" if close else ""
            raise mcp.ToolError(f"{game_name} has no species {species!r}.{hint}")
        return match

    def offer_field(self, tool, events: bool | None = None):
        fields = [f for f in tool.fields if f.kind == "pokemon" and (events is None or f.events == events)]
        if not fields:
            raise mcp.ToolError(f"{tool.name} takes no {'Mystery Gift ' if events else ''}Pokemon. "
                                "describe_tool shows what it takes.")
        return fields[0]

    def enqueue(self, tool, field, item: dict) -> dict:
        def put():
            stored = self.app.settings.tool_values.setdefault(tool.key, {"values": {}, "extra": {}})
            queue = [v for v in command.offers(stored["values"].get(field.key, field.default)) if v.get("file")]
            if field.queue <= 1:
                queue = []          # one slot: the new one replaces it
            elif len(queue) >= field.queue:
                raise mcp.ToolError(f"{tool.name} already has {field.queue} Pokemon queued; clear_offers first.")
            stored["values"][field.key] = queue + [item]
            self.app.settings.save()
            self.redraw(tool)
            return len(queue) + 1
        count = self.call_ui(put)
        return {"queued": item.get("summary", ""), "legal": item.get("legal"), "tool": tool.key,
                "in_queue": count, "queue_size": field.queue}

    def enqueue_many(self, tool, field, items: list[dict]) -> dict:
        def put():
            stored = self.app.settings.tool_values.setdefault(tool.key, {"values": {}, "extra": {}})
            queue = [v for v in command.offers(stored["values"].get(field.key, field.default)) if v.get("file")]
            if field.queue <= 1:
                queue = []
                batch = items[:1]
            else:
                room = field.queue - len(queue)
                if room <= 0:
                    raise mcp.ToolError(f"{tool.name} already has {field.queue} Pokemon queued; clear_offers first.")
                batch = items[:room]
            stored["values"][field.key] = queue + batch
            self.app.settings.save()
            self.redraw(tool)
            return len(queue) + len(batch), len(batch)
        count, added = self.call_ui(put)
        return {"added": added, "in_queue": count, "queue_size": field.queue, "tool": tool.key}

    def redraw(self, tool=None) -> None:
        """On the UI loop: the Games page shows what changed when it shows that tool."""
        games = self.view("games")
        if tool is None or games.tool is tool or games.tool.key == getattr(tool, "key", None):
            games.select(games.game, games.tool, update=games.visible)

    def _refresh_bank_view(self) -> None:
        view = self.view("bank", build=False)
        if view is not None and hasattr(view, "reload"):
            try:
                view.reload()
            except Exception:  # noqa: BLE001
                pass

    def _refresh_settings_view(self) -> None:
        settings_view = self.view("settings", build=False)
        if settings_view is not None:
            settings_view.render()
            if settings_view.shown:
                settings_view.column.update()

    def session(self):
        return self.view("games").session

    def state(self, lines: int = 0) -> dict:
        session = self.session()
        process = self.app.process
        running = bool(process and process.running and session.run and session.run[0] is process)
        tool = session.running_tool
        out = {"running": running, "tool": tool.key if tool else None, "tool_name": tool.name if tool else None,
               "status": session.status.tooltip or "Idle", "elapsed_seconds": session.elapsed,
               "trades_done": session.traded,
               "problem": session.failure.text if session.failure is not None else None,
               "other_task": self.app.process_label if process and process.running and not running else None}
        watch = session.watch
        if running and watch is not None and watch.linking:
            out["console"] = "connected" if watch.present else "left" if watch.linked else "waiting"
        if lines:
            combined = list(session.log.lines) + list(session.log.pending)
            out["log"] = combined[-lines:]
        return out

    # Resources & Prompts

    def resources(self) -> list[mcp.Resource]:
        return [
            mcp.Resource("pokeldn://status", "App status",
                         "Current app version, board, radio, keys and running session.", self.app_status),
            mcp.Resource("pokeldn://session/log", "Session log",
                         "Recent log lines from the running or last session.",
                         lambda: "\n".join(self.session_status(lines=200).get("log", [])),
                         mime_type="text/plain"),
            mcp.Resource("pokeldn://catalog", "Games & tools catalog",
                         "All games and their available tools.", self.list_tools),
            mcp.Resource("pokeldn://settings", "Settings",
                         "Current trainer, trade and logging settings.", self.get_settings),
            mcp.Resource("pokeldn://bank", "Pokemon bank",
                         "Pokemon stored in the app's bank.", lambda: self.list_bank(limit=200)),
        ]

    def resource_templates(self) -> list[mcp.ResourceTemplate]:
        return [
            mcp.ResourceTemplate("pokeldn://docs/{name}", "pokeldn documentation",
                                 "Read a pokeldn documentation page from docs/ (e.g. ai_assistants, gui, sv, swsh, frlg).",
                                 self._read_doc, mime_type="text/markdown"),
        ]

    def _read_doc(self, name: str) -> str:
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

    def prompts(self) -> list[mcp.Prompt]:
        PA = mcp.PromptArgument
        return [
            mcp.Prompt("host_trade", "Build or pick a Pokemon and host a local wireless trade.",
                       lambda game="", pokemon="": (
                           f"Help me host a local trade in pokeldn"
                           f"{f' for {game}' if game else ''}{f' with {pokemon}' if pokemon else ''}. "
                           "1. Call app_status to verify the board, keys and current session. "
                           "2. Call list_tools and describe_tool for the game's trade host tool. "
                           "3. Use pokemon_options if needed, then build_pokemon (or queue from bank/file/Showdown). "
                           "4. Start the session with start_session and clearly give me the console steps."
                       ),
                       (PA("game", "Game key, e.g. sv, swsh, bdsp, pla, lgpe, frlg, za."),
                        PA("pokemon", "Pokemon description (species, shiny, nature, moves, etc.)."))),
            mcp.Prompt("send_mystery_gift", "Find a Mystery Gift in PKHeX's event database and send it.",
                       lambda game="", search="": (
                           f"Help me send a Mystery Gift in pokeldn"
                           f"{f' for {game}' if game else ''}{f' matching {search!r}' if search else ''}. "
                           "1. Call app_status and list_mystery_gifts to find eligible gifts for my Settings trainer. "
                           "2. Confirm any refused reason (e.g. trainer language) if needed. "
                           "3. Queue the gift with queue_mystery_gift on the game's gift tool, start_session, and give me the console steps."
                       ),
                       (PA("game", "Game key, e.g. sv, swsh, bdsp, pla, lgpe, frlg.", required=True),
                        PA("search", "Species, title, card ID or OT to search for."))),
            mcp.Prompt("import_showdown_team", "Import a Pokemon Showdown paste/team and queue it for trade.",
                       lambda game="", paste="": (
                           f"Import this Showdown paste into pokeldn for {game or 'the appropriate game'} and queue it on the trade host tool:\n\n{paste}\n\n"
                           "Use list_tools to find the trade host tool, clear_offers if needed, call import_showdown, "
                           "report any legality notes, then ask if I am ready to call start_session."
                       ),
                       (PA("game", "Game key, e.g. sv, swsh, bdsp.", required=True),
                        PA("paste", "Showdown set or team text.", required=True))),
            mcp.Prompt("diagnose_session", "Explain why the last or current session failed and how to fix it.",
                       lambda: (
                           "Diagnose my pokeldn session. Call app_status, session_status(lines=100), and list_boards. "
                           "Check for missing Switch keys, outdated board firmware, blocking tool options, or errors in the log, "
                           "and give concrete next steps."
                       )),
        ]

    # The tools

    def tools(self) -> list[mcp.Tool]:
        T, s, n, b, o, a = (mcp.Tool, {"type": "string"}, {"type": "integer"}, {"type": "boolean"},
                            {"type": "object"}, {"type": "array"})
        tool_arg = {"tool": {**s, "description": "A tool key from list_tools, e.g. sv-trade-host."}}
        stat_obj = {**o, "description": "Stat map with keys from hp, atk, def, spa, spd, spe."}
        return [
            T("app_status", "Overview: app version, board, radio, keys, the running session and any update. "
              "Call this first.", self.app_status, idempotent=True),
            T("list_tools", "Every game and its tools (trade, Mystery Gift, raid, online...) with keys, whether "
              "pokeldn hosts or joins, and why one cannot run yet.", self.list_tools,
              {"game": {**s, "description": "Only this game key, e.g. sv, swsh, frlg."}}, idempotent=True),
            T("describe_tool", "A tool's options with their current values and allowed choices, the steps the person "
              "follows on the console, and what still blocks Start.", self.describe_tool, tool_arg, ("tool",),
              idempotent=True),
            T("set_tool_options", "Set a tool's options by key (from describe_tool), e.g. {\"--code\": \"12345678\"}. "
              "Pokemon fields use the queue_* / build_pokemon / import_showdown tools instead.", self.set_tool_options,
              {**tool_arg, "values": {**o, "description": "option key -> value"}}, ("tool", "values"),
              action="Change {tool} options: {values}", read_only=False, idempotent=True),
            T("list_mystery_gifts", "A game's Mystery Gift Pokemon from PKHeX's event database, as the trainer in "
              "Settings would receive each. Search matches title, species, form, card ID, OT or trainer ID.",
              self.list_mystery_gifts,
              {"game": s, "search": {**s, "description": "Part of the title, species, form, card ID or OT."},
               "limit": {**n, "description": "Default 25, max 200."}}, ("game",), idempotent=True),
            T("queue_mystery_gift", "Make a fresh copy of a Mystery Gift (a key from list_mystery_gifts) and queue it "
              "on a gift tool.", self.queue_mystery_gift, {**tool_arg, "gift": s}, ("tool", "gift"),
              action="Queue Mystery Gift {gift} on {tool}", read_only=False),
            T("pokemon_options", "Legal forms, natures, abilities, balls, held items, tera types, encounters and flags "
              "for a species in a game. Call this before build_pokemon when customizing competitive or special builds.",
              self.pokemon_options,
              {"game": s, "species": {**s, "description": "English species name."},
               "form": {**s, "description": "Optional form name or index."},
               "version": {**s, "description": "Optional version key (e.g. firered, leafgreen)."}},
              ("game", "species"), idempotent=True),
            T("build_pokemon", "Build a legal Pokemon with PKHeX for the trainer in Settings and queue it on a trade "
              "tool. Accepts human-readable names for form, nature, ability, held_item, ball, moves, tera and encounter.",
              self.build_pokemon,
              {**tool_arg,
               "species": {**s, "description": "English species name."},
               "level": {**n, "description": "Level 1-100 (0 for encounter default)."},
               "shiny": b,
               "nickname": {**s, "description": "Optional nickname."},
               "form": {**s, "description": "Form name or id (from pokemon_options)."},
               "nature": {**s, "description": "Nature name, e.g. Adamant, Timid."},
               "ability": {**s, "description": "Ability name."},
               "gender": {**s, "enum": ["male", "female"], "description": "male or female."},
               "held_item": {**s, "description": "Held item name, e.g. Choice Specs."},
               "ball": {**s, "description": "Poke Ball name, e.g. Moon Ball."},
               "moves": {**a, "items": s, "description": "Up to 4 English move names."},
               "ivs": stat_obj,
               "evs": stat_obj,
               "alpha": {**b, "description": "Legends Arceus / Z-A Alpha flag."},
               "tera": {**s, "description": "Scarlet/Violet Tera Type name, e.g. Fairy or Stellar."},
               "gigantamax": {**b, "description": "Sword/Shield Gigantamax factor."},
               "dynamax_level": {**n, "description": "Sword/Shield Dynamax level (0-10)."},
               "friendship": {**n, "description": "Friendship (0-255)."},
               "size": {**n, "description": "Size/scale (0-255, Let's Go onward)."},
               "encounter": {**s, "description": "Encounter key from pokemon_options."}},
              ("tool", "species"), action="Build a {species} and queue it on {tool}", read_only=False),
            T("import_showdown", "Parse a Pokemon Showdown paste (one Pokemon or a full team), build each legal "
              "Pokemon with PKHeX, and queue them on a trade tool.", self.import_showdown,
              {**tool_arg, "paste": {**s, "description": "Showdown or PKHeX set/team text."}},
              ("tool", "paste"), action="Import Showdown paste and queue on {tool}", read_only=False),
            T("inspect_pokemon", "Read and legality-check a Pokemon file on disk (.pk9, .pk8, .pb8, .pa8, .pa9, "
              ".pb7, .pk3) with PKHeX, including files from list_received.", self.inspect_pokemon,
              {"path": s, "game": {**s, "description": "Optional game key; inferred from file extension when omitted."}},
              ("path",), idempotent=True),
            T("list_bank", "Pokemon kept in the app's bank.", self.list_bank,
              {"search": s, "limit": {**n, "description": "Default 50."}}, idempotent=True),
            T("bank_destinations", "Which games a banked Pokemon (an id from list_bank) can legally move to.",
              self.bank_destinations, {"id": s}, ("id",), idempotent=True),
            T("import_to_bank", "Import a Pokemon file (e.g. from list_received) or a save file into the app's bank.",
              self.import_to_bank, {"path": s}, ("path",), action="Import {path} into the bank", read_only=False),
            T("remove_from_bank", "Delete a Pokemon from the app's bank.", self.remove_from_bank,
              {"id": s}, ("id",), action="Remove banked Pokemon {id}", read_only=False, destructive=True),
            T("queue_bank_pokemon", "Queue a banked Pokemon (an id from list_bank) on a trade tool; PKHeX moves it to "
              "that game.", self.queue_bank_pokemon, {**tool_arg, "id": s}, ("tool", "id"),
              action="Queue banked Pokemon {id} on {tool}", read_only=False),
            T("queue_pokemon_file", "Queue a Pokemon file on this computer (.pk8, .pk9, .pb8, .pk3...) on a trade "
              "tool; foreign formats are converted automatically by PKHeX.",
              self.queue_pokemon_file, {**tool_arg, "path": s}, ("tool", "path"),
              action="Queue the file {path} on {tool}", read_only=False),
            T("clear_offers", "Empty a tool's queued Pokemon.", self.clear_offers, tool_arg, ("tool",),
              action="Clear the Pokemon queued on {tool}", read_only=False, destructive=True, idempotent=True),
            T("start_session", "Start a tool's session, as pressing Start does. Tell the person the console steps "
              "from describe_tool. One session at a time: a running one stops first.", self.start_session,
              tool_arg, ("tool",), action="Start {tool}", read_only=False),
            T("stop_session", "Stop the running session; the board leaves the network.", self.stop_session,
              action="Stop the running session", read_only=False, destructive=True),
            T("session_status", "The running or last session: status, console link, trades done, why it failed, and "
              "the log's last lines.", self.session_status, {"lines": {**n, "description": "Log lines, default 40."}},
              idempotent=True),
            T("list_received", "Pokemon files received from the console, newest first.", self.list_received,
              {"limit": n}, idempotent=True),
            T("get_settings", "The settings an assistant may read and change, with what each does.",
              self.get_settings, idempotent=True),
            T("update_settings", "Change settings from get_settings, e.g. {\"retry_trades\": true}.",
              self.update_settings, {"changes": o}, ("changes",), action="Change settings: {changes}",
              read_only=False, idempotent=True),
            T("get_trainers", "View the shared trainer, per-game trainer overrides, selected game versions, and any "
              "console trainers detected from recent runs.", self.get_trainers, idempotent=True),
            T("set_game_trainer", "Set or clear a per-game trainer override (e.g. scarlet, violet, sword, firered, "
              "za), or adopt the trainer detected from a console run (use_found: true).", self.set_game_trainer,
              {"game": {**s, "description": "Game or version key (e.g. scarlet, sword, firered, za) or gba/switch with use_found."},
               "ot": s, "gender": n, "language": n, "tid": n, "sid": n,
               "clear": {**b, "description": "Remove this game's override so it inherits the shared trainer."},
               "use_found": {**b, "description": "Adopt the newest console trainer detected for this game."}},
              ("game",), action="Update trainer for {game}", read_only=False, idempotent=True),
            T("list_raid_events", "List downloaded Scarlet/Violet Tera Raid events or Sword/Shield Wild Area News "
              "events from the app's Events Gallery.", self.list_raid_events,
              {"game": {**s, "enum": ["sv", "swsh"], "description": "sv (default) or swsh."},
               "search": {**s, "description": "Filter by event title or boss species."},
               "limit": {**n, "description": "Default 25."}}, idempotent=True),
            T("list_saves", "List FireRed/LeafGreen save files kept in the app's save library.",
              self.list_saves, idempotent=True),
            T("inspect_save", "Read a FireRed/LeafGreen save's trainer, party legality, and optionally one PC box "
              "(1-14).", self.inspect_save,
              {"save": {**s, "description": "Save name from list_saves or path to a .sav file."},
               "box": {**n, "description": "Optional PC box number (1 to 14)."}},
              ("save",), idempotent=True),
            T("gts_status", "Read-only GTS overview: relay connection count, your own listings/offers, and optional "
              "open listings filtered by species.", self.gts_status,
              {"species": {**s, "description": "Filter open listings offering this species name."},
               "wanted": {**s, "description": "Filter open listings asking for this species name."},
               "limit": {**n, "description": "Max open listings returned, default 20."}},
              idempotent=True, open_world=True),
            T("list_macros", "List saved Switch controller macros (.pokemacro) in the library.",
              self.list_macros, idempotent=True),
            T("list_boards", "Boards plugged in: port, firmware, version, and whether an update exists.",
              self.list_boards, idempotent=True),
            T("install_firmware", "Open the board's firmware install in the app: radio (Wireless, for sessions) or "
              "pad (Controller). The person confirms in the app's own dialog; it takes about a minute.",
              self.install_firmware, {"kind": {**s, "enum": ["radio", "pad"]}}, ("kind",),
              read_only=False, destructive=True),
            T("open_page", "Show a page of the app: " + ", ".join(PAGES) + ".", self.open_page,
              {"page": {**s, "enum": list(PAGES)}, "tool": {**s, "description": "With games: show this tool."}},
              ("page",), read_only=False, idempotent=True),
        ]

    def app_status(self) -> dict:
        s = self.app.settings
        from gui.app import keys_problem
        status = self.app.board_status()
        return {"app": "pokeldn", "version": __version__,
                "board": {"state": status.state, "title": status.title, "detail": status.detail, "port": status.port},
                "radio": s.radio or "board",
                "switch_keys": keys_problem(s.keys) or "ok",
                "update_available": self.app.update.version if self.app.update else None,
                "session": self.call_ui(self.state),
                "confirmations": "off" if not s.mcp_ask else "allowed until the app closes" if self.allow_all else "on"}

    def list_tools(self, game: str = "") -> list:
        from gui.views.games import tool_role
        from pokeldn.app.catalog import activity_of
        out = []
        for g in self.catalog():
            if game and g.key != game:
                continue
            out.append({"game": g.key, "name": g.name, "tools": [
                {"key": x.key, "name": x.name, "activity": activity_of(g, x).name, "role": tool_role(x),
                 "summary": x.summary, "needs_board": x.radio, **({"unavailable": x.unavailable} if x.unavailable else {})}
                for x in g.tools]})
        if game and not out:
            raise mcp.ToolError(f"No game {game!r}; games: " + ", ".join(g.key for g in self.catalog()))
        return out

    def describe_tool(self, tool: str) -> dict:
        game, tool = self.find(tool)
        values = self.values(tool)
        fields = []
        for f in tool.fields:
            if not command.applies(f, tool, values):
                continue
            value = command.value_of(f, values)
            entry = {"key": f.key, "label": f.label, "kind": f.kind, "help": f.help, "value": _shown(f, value)}
            if f.choices:
                entry["choices"] = [{"value": k, "label": v} for k, v in f.choices]
            if f.required:
                entry["required"] = True
            if f.kind == "pokemon":
                entry["queue_size"] = f.queue
                entry["how"] = ("queue_mystery_gift" if f.events else
                                "build_pokemon, import_showdown, queue_bank_pokemon or queue_pokemon_file")
                if f.random:
                    entry["empty_means"] = "a random legal Pokemon"
            elif f.kind not in SIMPLE:
                entry["note"] = "Structured value: set it as JSON in the shape the app stores; the app checks it at Start."
            if f.hidden:
                entry["advanced"] = True
            fields.append(entry)
        blocking = [p for p in (command.missing_offer(tool, values), *command.problems(tool, values)) if p]
        return {"key": tool.key, "name": tool.name, "game": game.name, "summary": tool.summary,
                "needs_board": tool.radio, "console_steps": command.steps(tool, values), "options": fields,
                "blocking": blocking, **({"unavailable": tool.unavailable} if tool.unavailable else {})}

    def set_tool_options(self, tool: str, values: dict) -> dict:
        game, tool = self.find(tool)
        fields = {f.key: f for f in tool.fields}
        by_label = {f.label.lower(): f for f in tool.fields}
        changes = {}
        for key, value in values.items():
            f = fields.get(key) or by_label.get(str(key).lower())
            if f is None:
                raise mcp.ToolError(f"{tool.name} has no option {key!r}; describe_tool lists them.")
            if f.kind == "pokemon" or f.kind == "builder":
                raise mcp.ToolError(f"{f.label}: use queue_mystery_gift, build_pokemon, import_showdown, "
                                    "queue_bank_pokemon or queue_pokemon_file.")
            if f.kind == "switch":
                if not isinstance(value, bool):
                    raise mcp.ToolError(f"{f.label}: true or false.")
            elif f.kind in STRUCTURED:
                pass
            elif f.choices:
                value = "" if value is None else str(value)
                if value not in {k for k, _ in f.choices}:
                    raise mcp.ToolError(f"{f.label}: one of " + ", ".join(k for k, _ in f.choices))
            else:
                value = "" if value is None else str(value)
            changes[f.key] = value

        def put():
            stored = self.app.settings.tool_values.setdefault(tool.key, {"values": {}, "extra": {}})
            stored["values"].update(changes)
            self.app.settings.save()
            self.redraw(tool)
        self.call_ui(put)
        values = self.values(tool)
        return {"set": changes, "blocking": [p for p in (command.missing_offer(tool, values),
                                                         *command.problems(tool, values)) if p]}

    def list_mystery_gifts(self, game: str, search: str = "", limit: int = 25) -> list:
        gifts = pokemon.SERVICE.gift_events(game, self.trainer(game))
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

    def queue_mystery_gift(self, tool: str, gift: str) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=True)
        info = pokemon.SERVICE.gift_event(game.key, gift, self.trainer(game.key), version=self._version_for(tool))
        if info["refused"]:
            raise mcp.ToolError(f"The trainer in Settings cannot receive this gift: {info['refused']}.")
        item = {"file": info["file"], "event": gift, "title": info["title"], "species": info["species_id"],
                "shiny": info["shiny"], "form_id": info.get("form_id", 0), "summary": pokemon.summary(info),
                "legal": info["legal"], "home_tracker": info.get("home_tracker", ""),
                "encounter": info.get("canonical", info)["encounter"], "moves": info.get("canonical", info)["moves"],
                "ot": info["ot"], "your_ot": info["your_ot"], "handled": info.get("handled", False)}
        result = self.enqueue(tool, field, item)
        if info.get("home_tracker"):
            result["home_tracker_note"] = pokemon.HOME_TRACKER_WARNINGS.get(info["home_tracker"], info["home_tracker"])
        return result

    def pokemon_options(self, game: str, species: str, form: str = "", version: str = "") -> dict:
        from gui.views.pokemon import VERSIONS
        match = self._resolve_species(game, game, species)
        pk_version = VERSIONS.get(version, version)
        trainer = self.trainer(game)
        form_id = 0
        if form:
            base = pokemon.SERVICE.options(game, match["id"], trainer, pk_version, 0)
            form_id = _resolve_named(base.get("forms", []), form, "form")["id"]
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

    def build_pokemon(self, tool: str, species: str, level: int = 0, shiny: bool = False,
                      nickname: str = "", form: str = "", nature: str = "", ability: str = "",
                      gender: str = "", held_item: str = "", ball: str = "", moves: list | None = None,
                      ivs: dict | None = None, evs: dict | None = None, alpha: bool | None = None,
                      tera: str = "", gigantamax: bool | None = None, dynamax_level: int | None = None,
                      friendship: int | None = None, size: int | None = None, encounter: str = "") -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        match = self._resolve_species(game.key, game.name, species)
        version = self._version_for(tool)
        trainer = self.trainer(game.key)
        options: dict = {}

        need_opts = any(x not in ("", None, []) for x in (form, ability, held_item, ball, tera))
        opts = pokemon.SERVICE.options(game.key, match["id"], trainer, version, 0) if need_opts else None
        if form:
            form_id = _resolve_named(opts.get("forms", []), form, "form")["id"]
            options["form"] = form_id
            if any(x not in ("", None, []) for x in (ability, held_item, ball, tera)):
                opts = pokemon.SERVICE.options(game.key, match["id"], trainer, version, form_id)
        if nature:
            nature_items = [{"id": i, "name": name} for i, name in enumerate(pokemon.NATURES)]
            options["nature"] = _resolve_named(nature_items, nature, "nature")["id"]
        if ability:
            options["ability"] = _resolve_named(opts.get("abilities", []), ability, "ability")["id"]
        if gender:
            options["gender"] = 0 if gender == "male" else 1
        if held_item:
            options["held_item"] = _resolve_named(opts.get("held", []), held_item, "held_item")["id"]
        if ball:
            options["ball"] = _resolve_named(opts.get("balls", []), ball, "ball")["id"]
        if tera:
            if not opts.get("tera"):
                raise mcp.ToolError(f"{game.name} does not support Tera Types.")
            options["tera"] = _resolve_named(opts["tera"], tera, "tera")["id"]
        if moves:
            if len(moves) > 4:
                raise mcp.ToolError("A Pokemon can have at most 4 moves.")
            move_names = pokemon.SERVICE.names(game.key, "moves")
            options["moves"] = [_resolve_named(move_names, str(m), "move")["id"] for m in moves]
        if ivs:
            options["ivs"] = _validate_stats(ivs, "ivs", 0, 31)
        if evs:
            options["effort"] = _validate_stats(evs, "evs", 0, 252)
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

        info = pokemon.SERVICE.make(game.key, match["id"], trainer, level=int(level or 0),
                                    shiny=bool(shiny), nickname=nickname, version=version, options=options)
        if not info.get("legal") and not pokemon.SERVICE.allow_illegal:
            raise mcp.ToolError(f"PKHeX built no legal {match['name']} with these choices in {game.name}: "
                                f"{info.get('problems') or info.get('report') or 'illegal'}")
        return self.enqueue(tool, field, {"file": info["file"], "summary": pokemon.summary(info),
                                          "legal": bool(info.get("legal")), "species": info.get("species_id"),
                                          "shiny": bool(info.get("shiny")), "form_id": info.get("form_id", 0)})

    def import_showdown(self, tool: str, paste: str) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        if not paste.strip():
            raise mcp.ToolError("paste is empty.")
        version = self._version_for(tool)
        trainer = self.trainer(game.key)
        sets = pokemon.SERVICE.paste(game.key, paste, trainer, version)
        if not sets:
            raise mcp.ToolError("No Showdown sets found in paste.")
        errors = [f"{s.get('species') or f'Set {i}'}: {err}"
                  for i, s in enumerate(sets, start=1) for err in s.get("errors", [])]
        if errors:
            raise mcp.ToolError("Showdown paste errors: " + "; ".join(errors))
        built, details = [], []
        for s in sets[:max(1, field.queue)]:
            info = pokemon.SERVICE.make(game.key, s["species_id"], trainer, level=int(s.get("level") or 0),
                                        shiny=bool(s.get("shiny")), nickname=s.get("nickname", ""),
                                        version=version, options=s.get("options") or {})
            if not info.get("legal") and not pokemon.SERVICE.allow_illegal:
                raise mcp.ToolError(f"PKHeX could not build a legal {s.get('species')}: "
                                    f"{info.get('problems') or info.get('report') or 'illegal'}")
            item = {"file": info["file"], "summary": pokemon.summary(info),
                    "legal": bool(info.get("legal")), "species": info.get("species_id"),
                    "shiny": bool(info.get("shiny")), "form_id": info.get("form_id", 0)}
            built.append(item)
            details.append({"summary": item["summary"], "legal": item["legal"],
                            **({"notes": s["notes"]} if s.get("notes") else {})})
        queued = self.enqueue_many(tool, field, built)
        queued["pokemon"] = details[:queued["added"]]
        if len(sets) > queued["added"]:
            queued["note"] = f"Paste had {len(sets)} Pokemon; queued the first {queued['added']} (queue limit)."
        return queued

    def inspect_pokemon(self, path: str, game: str = "") -> dict:
        resolved = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(resolved):
            raise mcp.ToolError(f"No file at {resolved}.")
        if not game:
            ext = os.path.splitext(resolved)[1].lower()
            game = EXT_GAME.get(ext, "")
            if not game:
                raise mcp.ToolError(f"Cannot infer game from {ext!r}; pass game (e.g. sv, swsh, bdsp, pla, za, lgpe, frlg).")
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

    def list_bank(self, search: str = "", limit: int = 50) -> list:
        words = search.lower().split()
        return [{"id": e.id, "game": e.game, "summary": e.summary, "shiny": e.shiny, "legal": e.legal, "added": e.when}
                for e in bank.entries() if all(w in f"{e.summary} {e.game}".lower() for w in words)][:max(1, limit)]

    def bank_destinations(self, id: str) -> dict:   # noqa: A002
        entry = bank.find(id)
        if entry is None:
            raise mcp.ToolError(f"No banked Pokemon {id!r}; list_bank gives the ids.")
        return {"id": entry.id, "summary": entry.summary, "game": entry.game,
                "destinations": bank.destinations(entry, self.trainer(entry.game))}

    def import_to_bank(self, path: str) -> dict:
        resolved = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(resolved):
            raise mcp.ToolError(f"No file at {resolved}.")
        trainers = {g: self.trainer(g) for g in pokemon.EXTENSIONS}
        imported = bank.import_file(resolved, trainers)
        self.call_ui(self._refresh_bank_view)
        return {"added": [{"id": p.entry.id, "game": p.entry.game, "summary": p.entry.summary, "legal": p.entry.legal}
                          for p in imported.added],
                "duplicates": imported.duplicates,
                "skipped": [{"summary": s.summary, "reason": s.reason} for s in imported.skipped]}

    def remove_from_bank(self, id: str) -> dict:   # noqa: A002
        entry = bank.find(id)
        if entry is None:
            raise mcp.ToolError(f"No banked Pokemon {id!r}; list_bank gives the ids.")
        bank.remove(id)

        def clean():
            bank.dequeue(self.app.settings, id)
            self._refresh_bank_view()
        self.call_ui(clean)
        return {"removed": id, "summary": entry.summary}

    def queue_bank_pokemon(self, tool: str, id: str) -> dict:   # noqa: A002  - the tool's argument name
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        entry = bank.find(id)
        if entry is None:
            raise mcp.ToolError(f"No banked Pokemon {id!r}; list_bank gives the ids.")
        return self.enqueue(tool, field, bank.offer(entry, game.key, self.trainer(game.key)))

    def queue_pokemon_file(self, tool: str, path: str) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        resolved = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(resolved):
            raise mcp.ToolError(f"No file at {resolved}.")
        info = pokemon.SERVICE.import_file(game.key, resolved, receiver=self.trainer(game.key))
        item = {"file": info["file"], "summary": pokemon.summary(info), "legal": bool(info.get("legal")),
                "species": info.get("species_id"), "shiny": bool(info.get("shiny")),
                "form_id": info.get("form_id", 0), "source": resolved}
        result = self.enqueue(tool, field, item)
        if info.get("converted_from"):
            result["converted_from"] = info["converted_from"]
        if info.get("repaired"):
            result["repaired"] = info["repaired"]
        return result

    def clear_offers(self, tool: str) -> dict:
        game, tool = self.find(tool)

        def clear():
            stored = self.app.settings.tool_values.setdefault(tool.key, {"values": {}, "extra": {}})
            for f in tool.fields:
                if f.kind == "pokemon":
                    stored["values"][f.key] = []
            self.app.settings.save()
            self.redraw(tool)
        self.call_ui(clear)
        return {"cleared": tool.key}

    def start_session(self, tool: str) -> dict:
        game, tool = self.find(tool)
        if tool.unavailable:
            raise mcp.ToolError(f"{tool.name} cannot run yet: {tool.unavailable}")

        def go():
            self.app.navigate("games", game=game.key, tool=tool.key)
            self.session()._start(None, target=(game, tool))
        self.call_ui(go)
        time.sleep(1.5)         # the checks and the first lines

        def after():
            state = self.state(lines=15)
            session = self.session()
            state["started"] = state["running"] and state["tool"] == tool.key
            if session.restart is not None:
                state["note"] = "The running session is stopping first; this one starts after it."
            elif not state["started"]:
                why = [line[6:] for line in state.get("log", []) if line.startswith("[app] ")]
                state["not_started_because"] = why or ["The app did not start it; open_page games shows why."]
            return state
        state = self.call_ui(after)
        state["console_steps"] = command.steps(tool, self.values(tool))
        return state

    def stop_session(self) -> dict:
        def stop():
            session = self.session()
            process = self.app.process
            if not (process and process.running and session.run and session.run[0] is process):
                raise mcp.ToolError("No session is running.")
            session._stop(None)
        self.call_ui(stop)
        time.sleep(1)
        return self.call_ui(self.state)

    def session_status(self, lines: int = 40) -> dict:
        return self.call_ui(lambda: self.state(lines=max(0, min(int(lines), 300))))

    def list_received(self, limit: int = 20) -> list:
        folder = os.path.expanduser(self.app.settings.received)
        try:
            files = [e for e in os.scandir(folder) if e.is_file() and not e.name.startswith(".")]
        except OSError:
            return []
        files.sort(key=lambda e: e.stat().st_mtime, reverse=True)
        return [{"name": e.name, "path": e.path, "received": time.strftime("%Y-%m-%d %H:%M", time.localtime(e.stat().st_mtime))}
                for e in files[:max(1, limit)]]

    def get_settings(self) -> dict:
        s = self.app.settings
        return {k: {"value": getattr(s, k), "about": about} for k, (_, about) in SETTINGS.items()}

    def update_settings(self, changes: dict) -> dict:
        s = self.app.settings
        clean = {}
        for key, value in changes.items():
            if key not in SETTINGS:
                raise mcp.ToolError(f"{key!r} cannot be changed here; get_settings lists what can.")
            kind = SETTINGS[key][0]
            if kind is bool and not isinstance(value, bool):
                raise mcp.ToolError(f"{key}: true or false.")
            if kind is int:
                if isinstance(value, bool) or not isinstance(value, int):
                    raise mcp.ToolError(f"{key}: a whole number.")
                low, high = LIMITS[key]
                if not low <= value <= high:
                    raise mcp.ToolError(f"{key}: {low} to {high}.")
            if kind is str:
                value = str(value).strip()
                if key == "ot" and not 1 <= len(value) <= 12:
                    raise mcp.ToolError("ot: 1 to 12 characters.")
            if isinstance(kind, tuple) and value not in kind:
                raise mcp.ToolError(f"{key}: one of " + ", ".join(map(str, kind)))
            clean[key] = float(value) if key == "tx_power" else value
        if {"switch_tid", "switch_sid"} & clean.keys():
            new_tid = clean.get("switch_tid", s.switch_tid)
            new_sid = clean.get("switch_sid", s.switch_sid)
            if not switch_ids_valid(new_tid, new_sid):
                raise mcp.ToolError("switch_tid and switch_sid exceed the 32-bit trainer ID limit (max 4294967295).")

        def put():
            for key, value in clean.items():
                setattr(s, key, value)
            if {"tid", "sid"} & clean.keys() and not {"switch_tid", "switch_sid"} & clean.keys():
                s.switch_sid, s.switch_tid = divmod(s.sid << 16 | s.tid, 1_000_000)
            pokemon.SERVICE.allow_illegal = s.allow_illegal
            pokemon.SERVICE.bank_illegal = s.bank_illegal
            pokemon.SERVICE.home_tracker = s.home_tracker
            s.save()
            self._refresh_settings_view()
        self.call_ui(put)
        return {"changed": clean}

    def get_trainers(self) -> dict:
        s = self.app.settings
        return {
            "per_game_trainer": s.per_game_trainer,
            "receiver_owns": s.receiver_owns,
            "shared": {"ot": s.ot, "gender": s.gender, "language": s.language,
                       "tid": s.tid, "sid": s.sid, "switch_tid": s.switch_tid, "switch_sid": s.switch_sid},
            "game_trainers": dict(s.game_trainers),
            "played_versions": dict(s.played),
            "found_trainers": dict(s.found_trainers),
        }

    def set_game_trainer(self, game: str, ot: str | None = None, gender: int | None = None,
                         language: int | None = None, tid: int | None = None, sid: int | None = None,
                         clear: bool = False, use_found: bool = False) -> dict:
        s = self.app.settings
        base_game = VERSION_GAME.get(game, game)
        valid_games = set(pokemon.EXTENSIONS) | set(VERSION_GAME) | ({"gba", "switch"} if use_found else set())
        if game not in valid_games:
            raise mcp.ToolError(f"Unknown game/version {game!r}.")
        if use_found:
            def adopt():
                taken = s.take_found(game)
                if taken is None:
                    raise mcp.ToolError(f"No console trainer has been detected for {game!r} yet.")
                if game not in ("gba", "switch"):
                    s.per_game_trainer = True
                    s.save()
                self._refresh_settings_view()
                return taken
            taken = self.call_ui(adopt)
            return {"adopted": game, "trainer": taken}
        if clear:
            def drop():
                s.clear_own(game)
                self._refresh_settings_view()
            self.call_ui(drop)
            return {"cleared": game}

        updates: dict = {}
        if ot is not None:
            ot = ot.strip()
            if not 1 <= len(ot) <= 12:
                raise mcp.ToolError("ot: 1 to 12 characters.")
            updates["ot"] = ot
        if gender is not None:
            if gender not in (0, 1):
                raise mcp.ToolError("gender: 0 (male) or 1 (female).")
            updates["gender"] = gender
        if language is not None:
            allowed = TRAINER_LANGUAGES | ({11} if base_game == "za" else set())
            if language not in allowed:
                raise mcp.ToolError(f"language: one of {', '.join(map(str, sorted(allowed)))}.")
            updates["language"] = language
        if tid is not None or sid is not None:
            current = s.own(game)
            new_tid = current["tid"] if tid is None else tid
            new_sid = current["sid"] if sid is None else sid
            if base_game in GEN3:
                if not (0 <= new_tid <= 65535 and 0 <= new_sid <= 65535):
                    raise mcp.ToolError("Gen 3 tid and sid: 0 to 65535.")
            elif not switch_ids_valid(new_tid, new_sid):
                raise mcp.ToolError("Switch tid (0-999999) and sid (0-4294) exceed 32-bit limit.")
            if tid is not None:
                updates["tid"] = tid
            if sid is not None:
                updates["sid"] = sid
        if not updates:
            raise mcp.ToolError("Provide at least one trainer field (ot, gender, language, tid, sid), clear=true, or use_found=true.")

        def apply():
            s.per_game_trainer = True
            for k, v in updates.items():
                s.set_own(game, k, v)
            self._refresh_settings_view()
        self.call_ui(apply)
        return {"game": game, "trainer": s.own(game)}

    def list_raid_events(self, game: str = "sv", search: str = "", limit: int = 25) -> dict:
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

    def list_saves(self) -> list:
        return [{"name": e.name, "path": e.path, "cartridge": e.cartridge, "source": e.source,
                 "saved": e.when, "sound": e.sound, "trainer": e.trainer}
                for e in saves.entries()]

    def inspect_save(self, save: str, box: int | None = None) -> dict:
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

    def gts_status(self, species: str = "", wanted: str = "", limit: int = 20) -> dict:
        from gui.views.gts import service as gts_service
        svc = gts_service(self.app)
        has_id = _species_id_by_name(species) if species else None
        wants_id = _species_id_by_name(wanted) if wanted else None
        mine = [{"id": m.get("id"), "kind": m.get("kind"), "status": m.get("status"),
                 "pokemon": m.get("pokemon", {}).get("summary"), "game": m.get("game")}
                for m in svc.mine()]
        listings = svc.open_listings(has=has_id, wants=wants_id) if (species or wanted or svc.loaded()) else []
        return {
            "relays_connected": svc.connected(),
            "loaded_listings": svc.loaded(),
            "mine": mine,
            "open_listings": [{"id": x.d, "trainer": x.trainer, "game": x.game,
                               "pokemon": x.pokemon.get("summary"), "wants": [w.species for w in x.wants]}
                              for x in listings[:max(1, min(limit, 50))]],
        }

    def list_macros(self) -> list:
        out = []
        for e in macros.entries():
            row = {"name": e.name, "path": str(e.path)}
            if e.error:
                row["error"] = e.error
            else:
                try:
                    loaded = macros.load(e.path)
                    row["steps"] = len(loaded.steps)
                except Exception as exc:  # noqa: BLE001
                    row["error"] = str(exc)
            out.append(row)
        return out

    def list_boards(self) -> list:
        out = []
        for port in board.ports():
            ident = self.app.identities.get(port.device)
            entry = {"port": port.device, "chip_bridge": port.bridge,
                     "selected": port.device == self.app.radio_port()}
            if isinstance(ident, board.Identity):
                entry.update(firmware=ident.kind, version=ident.firmware_version, chip=ident.chip,
                             current=ident.current, update=board.update_for(ident.firmware_version, ident.kind, ident.chip) or None)
            elif isinstance(ident, board.PadIdentity):
                entry.update(firmware="pad", version=ident.version)
            else:
                entry["firmware"] = ident if isinstance(ident, str) else "not checked yet: open_page board checks it"
            out.append(entry)
        if self.app.controllers:
            out.append({"port": "bluetooth", "firmware": "pad", "note": "A Controller board on USB."})
        return out

    def install_firmware(self, kind: str) -> str:
        fw = board.FIRMWARE_BY_KIND.get(kind)
        if fw is None:
            raise mcp.ToolError("kind: radio or pad.")
        if self.app.busy:
            raise mcp.ToolError("A session, check or install is running; stop it first.")

        def go():
            self.app.navigate("board")
            view = self.view("board")
            if not view.selected:
                raise mcp.ToolError("No board is selected: plug one in.")
            if not view.available(fw):
                raise mcp.ToolError("This copy of the app has no firmware image: press Download the firmware on the Board page.")
            view.confirm(fw)
        self.call_ui(go)
        return ("The app shows the install dialog. Ask the person to keep the board plugged in and press Install; "
                "then list_boards shows the new version.")

    def open_page(self, page: str, tool: str = "") -> str:
        if page not in PAGES:
            raise mcp.ToolError("page: one of " + ", ".join(PAGES))
        kwargs = {}
        if page == "games" and tool:
            game, found = self.find(tool)
            kwargs = {"game": game.key, "tool": found.key}
        self.call_ui(lambda: self.app.navigate(page, **kwargs))
        return f"Showing {page}."


def _resolve_named(items: list[dict], wanted: str, label: str) -> dict:
    """Resolve a PKHeX {id, name} entry by numeric ID, exact name, or prefix."""
    raw = str(wanted).strip()
    if raw.isdigit():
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


def _validate_stats(stats: dict, label: str, low: int, high: int) -> dict:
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


def _species_id_by_name(name: str) -> int:
    known = pokemon.SERVICE.species("sv")
    wanted = name.strip().lower()
    match = (next((x for x in known if x["name"].lower() == wanted), None)
             or next((x for x in known if x["name"].lower().startswith(wanted)), None))
    if match is None:
        raise mcp.ToolError(f"Unknown species {name!r}.")
    return match["id"]


def _shown(field, value):
    """A field's value as a model reads it: an offer's summaries, never its record."""
    if field.kind == "pokemon":
        return [v.get("summary", "") for v in command.offers(value) if v.get("file")]
    if field.kind == "builder":
        return "(set in the app)"
    return value
