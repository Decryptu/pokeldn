"""What an AI assistant can do in the app (pokeldn.app.mcp, docs/ai_assistants.md): the same pages and the same
Start a person presses, so every check the app makes still applies and the person sees each step happen.

Reads run on the server's thread; whatever changes a page's state runs on the UI loop (call_ui). Actions
open a pop-up first unless Settings' "Ask before each action" is off or the person chose "Allow until pokeldn
closes"."""
import os
import threading
import time

import flet as ft

from gui import board, theme as t
from pokeldn import __version__, plugins, pokemon
from pokeldn.app import bank, command, mcp
from pokeldn.app.i18n import t as tr

# What a model may change: setting -> (type, what it is). Paths and plugins stay with the person.
SETTINGS = {
    "receiver_owns": (bool, "Traded Pokemon the app builds get the receiving console's trainer."),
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
    "language": ((1, 2, 3, 4, 5, 7, 8), "Trainer language (PKHeX id): 1 JPN, 2 ENG, 3 FRE, 4 ITA, 5 GER, 7 SPA, 8 KOR."),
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
        self.calls = 0
        self.listeners: list = []   # Settings' status line, called on the UI loop after a call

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
        server = mcp.Server(self.tools(), self.ask, __version__)
        server.on_call = self._called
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
        self.allow_all = False

    def _called(self, name: str) -> None:
        self.calls += 1
        self.app.ui(lambda: [f() for f in list(self.listeners)])

    # Confirmation

    def ask(self, tool: mcp.Tool, arguments: dict, client: str) -> bool:
        if not self.app.settings.mcp_ask or self.allow_all:
            return True
        answer, done = [False], threading.Event()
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
                    self.app.page.pop_dialog()
                    done.set()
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
            dialog.on_dismiss = lambda e: done.set()
            self.app.page.show_dialog(dialog)

        self.app.ui(show)
        done.wait(WAIT_ANSWER)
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
        import difflib
        keys = [x.key for g in self.catalog() for x in g.tools]
        close = difflib.get_close_matches(key, keys, 3, 0.5)
        raise mcp.ToolError(f"No tool {key!r}." + (f" Did you mean {', '.join(close)}?" if close else "")
                            + " list_tools gives the keys.")

    def values(self, tool) -> dict:
        return self.app.settings.tool_values.get(tool.key, {}).get("values", {})

    def trainer(self, game: str) -> dict:
        return self.app.settings.trainer(game)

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

    def redraw(self, tool=None) -> None:
        """On the UI loop: the Games page shows what changed when it shows that tool."""
        games = self.view("games")
        if tool is None or games.tool is tool or games.tool.key == getattr(tool, "key", None):
            games.select(games.game, games.tool, update=games.visible)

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
            out["log"] = list(session.log.lines)[-lines:] + list(session.log.pending)[-lines:]
        return out

    # The tools

    def tools(self) -> list[mcp.Tool]:
        T, s, n, b, o = mcp.Tool, {"type": "string"}, {"type": "integer"}, {"type": "boolean"}, {"type": "object"}
        tool_arg = {"tool": {**s, "description": "A tool key from list_tools, e.g. sv-trade-host."}}
        return [
            T("app_status", "Overview: app version, board, radio, keys, the running session and any update. "
              "Call this first.", self.app_status),
            T("list_tools", "Every game and its tools (trade, Mystery Gift, raid, online...) with keys, whether "
              "pokeldn hosts or joins, and why one cannot run yet.", self.list_tools,
              {"game": {**s, "description": "Only this game key, e.g. sv, swsh, frlg."}}),
            T("describe_tool", "A tool's options with their current values and allowed choices, the steps the person "
              "follows on the console, and what still blocks Start.", self.describe_tool, tool_arg, ("tool",)),
            T("set_tool_options", "Set a tool's options by key (from describe_tool), e.g. {\"--code\": \"12345678\"}. "
              "Pokemon fields use the queue_* tools instead.", self.set_tool_options,
              {**tool_arg, "values": {**o, "description": "option key -> value"}}, ("tool", "values"),
              action="Change {tool} options: {values}", read_only=False),
            T("list_mystery_gifts", "A game's Mystery Gift Pokemon from PKHeX's event database, as the trainer in "
              "Settings would receive each.", self.list_mystery_gifts,
              {"game": s, "search": {**s, "description": "Part of the title or species."},
               "limit": {**n, "description": "Default 25."}}, ("game",)),
            T("queue_mystery_gift", "Make a fresh copy of a Mystery Gift (a key from list_mystery_gifts) and queue it "
              "on a gift tool.", self.queue_mystery_gift, {**tool_arg, "gift": s}, ("tool", "gift"),
              action="Queue Mystery Gift {gift} on {tool}", read_only=False),
            T("build_pokemon", "Build a legal Pokemon with PKHeX for the trainer in Settings and queue it on a trade "
              "tool.", self.build_pokemon,
              {**tool_arg, "species": {**s, "description": "English species name."}, "level": n, "shiny": b},
              ("tool", "species"), action="Build a {species} and queue it on {tool}", read_only=False),
            T("list_bank", "Pokemon kept in the app's bank.", self.list_bank,
              {"search": s, "limit": {**n, "description": "Default 50."}}),
            T("queue_bank_pokemon", "Queue a banked Pokemon (an id from list_bank) on a trade tool; PKHeX moves it to "
              "that game.", self.queue_bank_pokemon, {**tool_arg, "id": s}, ("tool", "id"),
              action="Queue banked Pokemon {id} on {tool}", read_only=False),
            T("queue_pokemon_file", "Queue a Pokemon file on this computer (.pk8, .pk9, .pb8, .pk3...) on a trade tool.",
              self.queue_pokemon_file, {**tool_arg, "path": s}, ("tool", "path"),
              action="Queue the file {path} on {tool}", read_only=False),
            T("clear_offers", "Empty a tool's queued Pokemon.", self.clear_offers, tool_arg, ("tool",),
              action="Clear the Pokemon queued on {tool}", read_only=False),
            T("start_session", "Start a tool's session, as pressing Start does. Tell the person the console steps "
              "from describe_tool. One session at a time: a running one stops first.", self.start_session,
              tool_arg, ("tool",), action="Start {tool}", read_only=False),
            T("stop_session", "Stop the running session; the board leaves the network.", self.stop_session,
              action="Stop the running session", read_only=False),
            T("session_status", "The running or last session: status, console link, trades done, why it failed, and "
              "the log's last lines.", self.session_status, {"lines": {**n, "description": "Log lines, default 40."}}),
            T("list_received", "Pokemon files received from the console, newest first.", self.list_received,
              {"limit": n}),
            T("get_settings", "The settings an assistant may read and change, with what each does.", self.get_settings),
            T("update_settings", "Change settings from get_settings, e.g. {\"retry_trades\": true}.",
              self.update_settings, {"changes": o}, ("changes",), action="Change settings: {changes}",
              read_only=False),
            T("list_boards", "Boards plugged in: port, firmware, version, and whether an update exists.",
              self.list_boards),
            T("install_firmware", "Open the board's firmware install in the app: radio (Wireless, for sessions) or "
              "pad (Controller). The person confirms in the app's own dialog; it takes about a minute.",
              self.install_firmware, {"kind": {**s, "enum": ["radio", "pad"]}}, ("kind",), read_only=False),
            T("open_page", "Show a page of the app: " + ", ".join(PAGES) + ".", self.open_page,
              {"page": {**s, "enum": list(PAGES)}, "tool": {**s, "description": "With games: show this tool."}},
              ("page",), read_only=False),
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
                                "build_pokemon, queue_bank_pokemon or queue_pokemon_file")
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
                raise mcp.ToolError(f"{f.label}: use queue_mystery_gift, build_pokemon, queue_bank_pokemon or "
                                    "queue_pokemon_file.")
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
        found = [g for g in gifts if all(w in f"{g.get('title', '')} {g.get('species', '')}".lower() for w in words)]
        return [{"gift": g["key"], "title": g.get("title"), "date": g.get("date"), "species": g.get("species"),
                 "level": g.get("level"), "shiny": g.get("shiny"), "legal": g.get("legal"),
                 **({"refused": g["refused"]} if g.get("refused") else {})} for g in found[:max(1, min(limit, 200))]]

    def queue_mystery_gift(self, tool: str, gift: str) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=True)
        info = pokemon.SERVICE.gift_event(game.key, gift, self.trainer(game.key))
        if info["refused"]:
            raise mcp.ToolError(f"The trainer in Settings cannot receive this gift: {info['refused']}.")
        item = {"file": info["file"], "event": gift, "title": info["title"], "species": info["species_id"],
                "shiny": info["shiny"], "form_id": info.get("form_id", 0), "summary": pokemon.summary(info),
                "legal": info["legal"], "home_tracker": info.get("home_tracker", ""),
                "encounter": info.get("canonical", info)["encounter"], "moves": info.get("canonical", info)["moves"],
                "ot": info["ot"], "your_ot": info["your_ot"], "handled": info.get("handled", False)}
        return self.enqueue(tool, field, item)

    def build_pokemon(self, tool: str, species: str, level: int = 0, shiny: bool = False) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        wanted = species.strip().lower()
        known = pokemon.SERVICE.species(game.key)
        match = next((x for x in known if x["name"].lower() == wanted), None) or \
            next((x for x in known if x["name"].lower().startswith(wanted)), None)
        if match is None:
            raise mcp.ToolError(f"{game.name} has no species {species!r}.")
        from gui.views.pokemon import VERSIONS
        version = VERSIONS.get(str(self.values(tool).get("--version", "")), "")
        info = pokemon.SERVICE.make(game.key, match["id"], self.trainer(game.key), level=int(level or 0),
                                    shiny=bool(shiny), version=version)
        if not info.get("legal") and not pokemon.SERVICE.allow_illegal:
            raise mcp.ToolError(f"PKHeX built no legal {match['name']} with these choices in {game.name}.")
        return self.enqueue(tool, field, {"file": info["file"], "summary": pokemon.summary(info),
                                          "legal": bool(info.get("legal")), "species": info.get("species_id"),
                                          "shiny": bool(info.get("shiny"))})

    def list_bank(self, search: str = "", limit: int = 50) -> list:
        words = search.lower().split()
        return [{"id": e.id, "game": e.game, "summary": e.summary, "shiny": e.shiny, "legal": e.legal, "added": e.when}
                for e in bank.entries() if all(w in f"{e.summary} {e.game}".lower() for w in words)][:max(1, limit)]

    def queue_bank_pokemon(self, tool: str, id: str) -> dict:   # noqa: A002  - the tool's argument name
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        entry = bank.find(id)
        if entry is None:
            raise mcp.ToolError(f"No banked Pokemon {id!r}; list_bank gives the ids.")
        return self.enqueue(tool, field, bank.offer(entry, game.key, self.trainer(entry.game)))

    def queue_pokemon_file(self, tool: str, path: str) -> dict:
        game, tool = self.find(tool)
        field = self.offer_field(tool, events=False)
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(path):
            raise mcp.ToolError(f"No file at {path}.")
        info = pokemon.SERVICE.check(game.key, path)
        return self.enqueue(tool, field, {"file": path, "summary": pokemon.summary(info),
                                          "legal": bool(info.get("legal")), "source": path})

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

        def put():
            for key, value in clean.items():
                setattr(s, key, value)
            if {"tid", "sid"} & clean.keys() and not {"switch_tid", "switch_sid"} & clean.keys():
                s.switch_sid, s.switch_tid = divmod(s.sid << 16 | s.tid, 1_000_000)
            pokemon.SERVICE.allow_illegal = s.allow_illegal
            pokemon.SERVICE.bank_illegal = s.bank_illegal
            pokemon.SERVICE.home_tracker = s.home_tracker
            s.save()
            settings_view = self.view("settings", build=False)
            if settings_view is not None:
                settings_view.render()
                if settings_view.shown:
                    settings_view.column.update()
        self.call_ui(put)
        return {"changed": clean}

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


def _shown(field, value):
    """A field's value as a model reads it: an offer's summaries, never its record."""
    if field.kind == "pokemon":
        return [v.get("summary", "") for v in command.offers(value) if v.get("file")]
    if field.kind == "builder":
        return "(set in the app)"
    return value
