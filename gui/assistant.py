"""What an AI assistant can do in the app (pokeldn.app.mcp, docs/ai_assistants.md): the same pages and the same
Start a person presses, so every check the app makes still applies and the person sees each step happen.

Reads run on the server's thread; whatever changes a page's state runs on the UI loop (call_ui). Actions
open a pop-up first unless Settings' "Ask before each action" is off or the person chose "Allow until pokeldn
closes"."""
import difflib
import os
import threading
import time

import flet as ft

from gui import assistant_ops as ops, board, theme as t
from pokeldn import __version__, plugins, pokemon
from pokeldn.app import bank, command, mcp, mods
from pokeldn.app.i18n import t as tr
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
        if self.http is not None:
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

    def offer_field(self, tool, events: bool | None = None):
        fields = [f for f in tool.fields if f.kind == "pokemon" and (events is None or f.events == events)]
        if not fields:
            raise mcp.ToolError(f"{tool.name} takes no {'Mystery Gift ' if events else ''}Pokemon. "
                                "describe_tool shows what it takes.")
        return fields[0]

    def enqueue_many(self, tool, field, items: list[dict]) -> dict:
        def put():
            stored = self.app.settings.tool_values.setdefault(tool.key, {"values": {}, "extra": {}})
            queue = [v for v in command.offers(stored["values"].get(field.key, field.default)) if v.get("file")]
            if not field.queued:
                queue, batch = [], items[:1]
            elif field.queue is not None:
                room = field.queue - len(queue)
                if room <= 0:
                    raise mcp.ToolError(f"{tool.name} already has {field.queue} Pokemon queued; clear_offers first.")
                batch = items[:room]
            else:
                batch = list(items)
            stored["values"][field.key] = queue + batch
            self.app.settings.save()
            self.redraw(tool)
            return len(queue) + len(batch), len(batch)
        count, added = self.call_ui(put)
        size = field.queue if field.queue is not None else "unlimited"
        return {"added": added, "in_queue": count, "queue_size": size, "tool": tool.key}

    def enqueue(self, tool, field, item: dict) -> dict:
        res = self.enqueue_many(tool, field, [item])
        return {"queued": item.get("summary", ""), "legal": item.get("legal"), "tool": tool.key,
                "in_queue": res["in_queue"], "queue_size": res["queue_size"]}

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
            combined = list(session.log.lines) + [line for line, _ in list(session.log.pending)]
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
                                 ops.read_doc, mime_type="text/markdown"),
        ]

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
            mcp.Prompt("make_a_mod", "Write a mod that runs inside FireRed and LeafGreen, build it and send it.",
                       lambda idea="": (
                           f"Help me make a FireRed/LeafGreen mod{f': {idea}' if idea else ''}. "
                           "1. Call mod_kit and read pokeldn://docs/frlg_mods: use only what they describe. "
                           "2. create_mod with a short name, an icon and a color that fit. "
                           "3. Write mod.c and mod.toml with write_mod_file, then build_mod; fix what it names and build again. "
                           "4. Tell me what it does and its controls, suggest a save backup (tool frlg-save), and when I say so "
                           "start_session on frlg-mods and give me the console steps."
                       ),
                       (PA("idea", "What the mod should do."),)),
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
              ".pb7, .pk3) with PKHeX, including files from list_received.", ops.inspect_pokemon,
              {"path": s, "game": {**s, "description": "Optional game key; inferred from file extension when omitted."}},
              ("path",), idempotent=True),
            T("list_bank", "Pokemon kept in the app's bank.", ops.list_bank,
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
              "events from the app's Events Gallery.", ops.list_raid_events,
              {"game": {**s, "enum": ["sv", "swsh"], "description": "sv (default) or swsh."},
               "search": {**s, "description": "Filter by event title or boss species."},
               "limit": {**n, "description": "Default 25."}}, idempotent=True),
            T("list_saves", "List FireRed/LeafGreen save files kept in the app's save library.",
              ops.list_saves, idempotent=True),
            T("inspect_save", "Read a FireRed/LeafGreen save's trainer, party legality, and optionally one PC box "
              "(1-14).", ops.inspect_save,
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
              ops.list_macros, idempotent=True),
            T("list_mods", "FireRed/LeafGreen mods: programs that run inside the game. Those in the app, the person's mod "
              "projects, and whether this computer can build one.", ops.list_mods, idempotent=True),
            T("mod_kit", "What is needed to write a mod in C: the header with every game function and address, an example "
              "that works, and the icon and color names. Read it and pokeldn://docs/frlg_mods before writing one.",
              ops.mod_kit, idempotent=True),
            T("create_mod", "Start a mod project from the example that works (press R to heal the party).", self.create_mod,
              {"name": {**s, "description": "At most 20 letters."}, "author": s,
               "icon": {**s, "description": "A name from mod_kit's icons."},
               "color": {**s, "description": "A name from mod_kit's colors."}}, ("name",),
              action="Start a mod project named {name}", read_only=False),
            T("read_mod_project", "A mod project's files: mod.toml, mod.c and its notes.", ops.read_mod_project,
              {"project": {**s, "description": "A project from list_mods."}}, ("project",), idempotent=True),
            T("write_mod_file", "Write one text file of a mod project, whole: mod.c, mod.toml or a .h or .md.",
              ops.write_mod_file, {"project": s, "file": s, "content": s}, ("project", "file", "content"),
              action="Write {file} in the mod project {project}", read_only=False, destructive=True, idempotent=True),
            T("build_mod", "Compile a mod project, check it, and put the mod in the app. Errors name the line to fix.",
              self.build_mod, {"project": s}, ("project",), action="Build the mod project {project}", read_only=False),
            T("check_mod", "Check a .pokemod file on this computer without adding it. Adding someone else's mod is for the "
              "person, in the app.", ops.check_mod, {"path": s}, ("path",), idempotent=True),
            T("choose_mod", "Pick the mod the Mods page sends; then start_session with frlg-mods sends it.", self.choose_mod,
              {"id": {**s, "description": "An id from list_mods."},
               "options": {"type": "object", "description": "Options from list_mods to change, {key: value}; the others "
                           "stay as the person set them."}}, ("id",), action="Choose the mod {id}", read_only=False,
              idempotent=True),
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

    # Methods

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
            entry = {"key": f.key, "label": f.label, "kind": f.kind, "help": f.help, "value": ops.shown_value(f, value)}
            if f.choices:
                entry["choices"] = [{"value": k, "label": v} for k, v in f.choices]
            if f.required:
                entry["required"] = True
            if f.kind == "pokemon":
                entry["queue_size"] = f.queue if f.queue is not None else "unlimited"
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
            if f.kind in ("pokemon", "builder"):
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
        return ops.list_mystery_gifts(game, self.trainer(game), search=search, limit=limit)

    def queue_mystery_gift(self, tool: str, gift: str) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=True)
        info = pokemon.SERVICE.gift_event(game.key, gift, self.trainer(game.key), version=self._version_for(tool))
        if info["refused"]:
            raise mcp.ToolError(f"The trainer in Settings cannot receive this gift: {info['refused']}.")
        canon = info.get("canonical", info)
        item = ops.offer_item(info, event=gift, title=info["title"], home_tracker=info.get("home_tracker", ""),
                              encounter=canon["encounter"], moves=canon["moves"], ot=info["ot"],
                              your_ot=info["your_ot"], handled=info.get("handled", False))
        result = self.enqueue(tool, field, item)
        if info.get("home_tracker"):
            result["home_tracker_note"] = pokemon.HOME_TRACKER_WARNINGS.get(info["home_tracker"], info["home_tracker"])
        return result

    def pokemon_options(self, game: str, species: str, form: str = "", version: str = "") -> dict:
        return ops.pokemon_options(game, species, self.trainer(game), form=form, version=version)

    def build_pokemon(self, tool: str, species: str, **kwargs) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        item = ops.build_pokemon_item(game.key, game.name, self.trainer(game.key),
                                      self._version_for(tool), species, **kwargs)
        return self.enqueue(tool, field, item)

    def import_showdown(self, tool: str, paste: str) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        built, details, total = ops.build_showdown_items(game.key, self.trainer(game.key),
                                                         self._version_for(tool), paste, field.queue)
        queued = self.enqueue_many(tool, field, built)
        queued["pokemon"] = details[:queued["added"]]
        if total > queued["added"]:
            queued["note"] = f"Paste had {total} Pokemon; queued the first {queued['added']} (queue limit)."
        return queued

    def inspect_pokemon(self, path: str, game: str = "") -> dict:
        return ops.inspect_pokemon(path, game=game)

    def list_bank(self, search: str = "", limit: int = 50) -> list:
        return ops.list_bank(search=search, limit=limit)

    def bank_destinations(self, id: str) -> dict:   # noqa: A002
        return ops.bank_destinations(id, self.trainer)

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

    def queue_bank_pokemon(self, tool: str, id: str) -> dict:   # noqa: A002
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
        result = self.enqueue(tool, field, ops.offer_item(info, source=resolved))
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

    def create_mod(self, name: str, author: str = "", icon: str = "", color: str = "") -> dict:
        from pokeldn.frlg.mods import manifest
        try:
            project = mods.new_project(name, author, icon or manifest.DEFAULT_ICON, color or manifest.DEFAULT_COLOR)
        except (mods.ModError, OSError) as error:
            raise mcp.ToolError(str(error)) from None
        self._redraw_mods()
        return ops.read_mod_project(project.folder.name)

    def build_mod(self, project: str) -> dict:
        from pokeldn.frlg.mods import kit
        try:
            mod = mods.build_project(mods.project(project))
        except (mods.ModError, OSError) as error:
            raise mcp.ToolError(str(error)) from None
        return {"built": mod.id, "report": kit.report(mod), **self.choose_mod(mod.id)}

    def choose_mod(self, id: str, options: dict | None = None) -> dict:   # noqa: A002
        from pokeldn.frlg.mods import manifest
        mod = mods.get(id)
        if mod is None:
            raise mcp.ToolError(f"No mod {id!r}; list_mods gives the ids.")
        try:
            manifest.choose(mod.manifest.options, options or {})
        except mods.ModError as error:
            raise mcp.ToolError(str(error)) from None
        chosen = {}

        def put():
            stored = self.app.settings.tool_values.setdefault("frlg-mods", {"values": {}, "extra": {}})
            value = stored["values"].get("--gift-file")
            value = {**(value if isinstance(value, dict) else {}), "mode": "mod", "mod": id}
            held = value.get("mod_options") if isinstance(value.get("mod_options"), dict) else {}
            chosen.update(mods.chosen_options(mod, {**(held.get(id) or {}), **(options or {})}))
            stored["values"]["--gift-file"] = {**value, "mod_options": {**held, id: dict(chosen)}}
            self.app.settings.save()
        self.call_ui(put)
        self._redraw_mods()
        return {"chosen": id, **({"options": {o.key: o.show(chosen[o.key]) for o in mod.manifest.options}} if chosen else {}),
                "send_with": "start_session frlg-mods"}

    def _redraw_mods(self) -> None:
        self.call_ui(lambda: self.redraw(self.find("frlg-mods")[1]))

    def list_received(self, limit: int = 20) -> list:
        return ops.list_received(self.app.settings.received, limit=limit)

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
            return {"adopted": game, "trainer": self.call_ui(adopt)}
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

    def gts_status(self, species: str = "", wanted: str = "", limit: int = 20) -> dict:
        svc = self.call_ui(lambda: getattr(self.app, "gts", None))
        if svc is None:
            return {"started": False, "relays_connected": 0, "loaded_listings": 0, "mine": [], "open_listings": [],
                    "note": "GTS is not connected yet; open_page gts in pokeldn to connect to relays."}
        has_id = ops.species_id_by_name(species) if species else None
        wants_id = ops.species_id_by_name(wanted) if wanted else None
        mine = [{"id": m.get("id"), "kind": m.get("kind"), "status": m.get("status"),
                 "pokemon": m.get("pokemon", {}).get("summary"), "game": m.get("game")}
                for m in svc.mine()]
        listings = svc.open_listings(has=has_id, wants=wants_id) if (species or wanted or svc.loaded()) else []
        return {
            "started": True,
            "relays_connected": svc.connected(),
            "loaded_listings": svc.loaded(),
            "mine": mine,
            "open_listings": [{"id": x.d, "trainer": x.trainer, "game": x.game,
                               "pokemon": x.pokemon.get("summary"), "wants": [w.species for w in x.wants]}
                              for x in listings[:max(1, min(limit, 50))]],
        }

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
