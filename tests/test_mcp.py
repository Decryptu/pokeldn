"""Local AI access: the MCP server, its HTTP transport, the stdio bridge and the client setup (docs/ai_assistants.md)."""
import io
import json
import urllib.error
import urllib.request

import pytest

from pokeldn.app import mcp, mcp_bridge


def echo(text: str = "hi"):
    return {"echo": text}


def fail():
    raise mcp.ToolError("no board")


TOOLS = [mcp.Tool("echo", "Echo.", echo, {"text": {"type": "string"}}),
         mcp.Tool("fail", "Fails.", fail),
         mcp.Tool("act", "Acts.", lambda: "done", action="Start {tool}", read_only=False,
                  properties={"tool": {"type": "string"}})]


def rpc(server, method, params=None, ident=1):
    return server.handle({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}})


def test_initialize_answers_a_known_protocol_and_the_newest_otherwise():
    server = mcp.Server(TOOLS, version="1.0")
    reply = rpc(server, "initialize", {"protocolVersion": "2025-03-26", "clientInfo": {"name": "claude-ai"}})
    assert reply["result"]["protocolVersion"] == "2025-03-26"
    assert reply["result"]["serverInfo"]["version"] == "1.0"
    assert server.client == "claude-ai"
    assert rpc(server, "initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == mcp.PROTOCOLS[0]


def test_tools_list_and_calls():
    server = mcp.Server(TOOLS)
    listed = rpc(server, "tools/list")["result"]["tools"]
    assert [t["name"] for t in listed] == ["echo", "fail", "act"]
    assert listed[2]["annotations"]["readOnlyHint"] is False
    ok = rpc(server, "tools/call", {"name": "echo", "arguments": {"text": "yo"}})["result"]
    assert ok["isError"] is False and ok["structuredContent"] == {"echo": "yo"}
    failed = rpc(server, "tools/call", {"name": "fail"})["result"]
    assert failed["isError"] and failed["content"][0]["text"] == "no board"
    unknown = rpc(server, "tools/call", {"name": "echo", "arguments": {"bad": 1}})["result"]
    assert unknown["isError"] and "bad" in unknown["content"][0]["text"]
    assert rpc(server, "tools/call", {"name": "nope"})["error"]["code"] == -32602
    assert rpc(server, "nope/nope")["error"]["code"] == -32601


def test_notifications_get_no_reply_and_batches_work():
    server = mcp.Server(TOOLS)
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    replies = server.handle([{"jsonrpc": "2.0", "method": "notifications/initialized"},
                             {"jsonrpc": "2.0", "id": 7, "method": "ping"}])
    assert replies == [{"jsonrpc": "2.0", "id": 7, "result": {}}]
    assert server.handle({"id": 1})["error"]["code"] == -32600


def test_actions_ask_first_and_a_refusal_runs_nothing():
    asked = []
    server = mcp.Server(TOOLS, allow=lambda tool, args, client: asked.append(mcp.describe(tool, args)) or False)
    reply = rpc(server, "tools/call", {"name": "act", "arguments": {"tool": "sv-trade-host"}})["result"]
    assert reply["isError"] and asked == ["Start sv-trade-host"]
    server.allow = lambda *_: True
    assert rpc(server, "tools/call", {"name": "act", "arguments": {}})["result"]["content"][0]["text"] == "done"
    asked.clear()
    rpc(server, "tools/call", {"name": "echo"})      # reads never ask
    assert asked == []


@pytest.fixture
def http():
    served = mcp.Http(mcp.Server(TOOLS), "secret", port=0)
    yield served
    served.stop()


def post(url, body, token="secret", origin=None):
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    if origin:
        headers["Origin"] = origin
    request = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            data = reply.read()
            return reply.status, json.loads(data) if data else None
    except urllib.error.HTTPError as exc:
        return exc.code, None


def test_http_needs_the_token_and_refuses_web_pages(http):
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert post(http.url, ping) == (200, {"jsonrpc": "2.0", "id": 1, "result": {}})
    assert post(http.url, ping, token="wrong")[0] == 401
    assert post(http.url, ping, origin="https://evil.example")[0] == 403
    assert post(http.url, ping, origin=f"http://localhost:{http.port}")[0] == 200
    assert post(http.url, {"jsonrpc": "2.0", "method": "notifications/initialized"})[0] == 202
    assert post(http.url.replace("/mcp", "/other"), ping)[0] == 404


def test_http_writes_and_clears_the_connection_file(http):
    found = mcp.read_connection()
    assert found["url"] == http.url and found["token"] == "secret"
    http.stop()
    assert mcp.read_connection() is None
    http.stop = lambda: None      # the fixture's stop


def test_bridge_relays_lines_to_the_app(http):
    out = io.StringIO()
    lines = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"echo"}}\n'
                        '{"jsonrpc":"2.0","method":"notifications/initialized"}\nnot json\n')
    mcp_bridge.main(lines, out, mcp_bridge.Bridge(launch=lambda: None, wait=0))
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0]["result"]["structuredContent"] == {"echo": "hi"}
    assert replies[1]["error"]["code"] == -32700
    assert len(replies) == 2


def test_bridge_opens_the_app_once_then_explains_why_nothing_answers():
    launched = []
    bridge = mcp_bridge.Bridge(launch=lambda: launched.append(1), wait=0, connection=lambda: None)
    init = bridge.relay({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert "Settings" in init["result"]["instructions"]
    called = bridge.relay({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "app_status"}})
    assert called["result"]["isError"]
    assert launched == [1]


def test_client_config_keeps_other_servers(tmp_path):
    path = tmp_path / "Claude" / "claude_desktop_config.json"
    mcp.add_to_json_config(path, entry={"command": "x"})
    assert mcp.in_json_config(path)
    path.write_text(json.dumps({"mcpServers": {"other": {"command": "y"}}, "theme": "dark"}))
    mcp.add_to_json_config(path, entry={"command": "x"})
    data = json.loads(path.read_text())
    assert data["mcpServers"] == {"other": {"command": "y"}, "pokeldn": {"command": "x"}} and data["theme"] == "dark"
    assert (tmp_path / "Claude" / "claude_desktop_config.json.bak").exists()
    assert mcp.remove_from_json_config(path) is True
    assert not mcp.in_json_config(path)
    assert json.loads(path.read_text())["mcpServers"] == {"other": {"command": "y"}}
    assert mcp.remove_from_json_config(path) is False
    path.write_text("{broken")
    with pytest.raises(ValueError):
        mcp.add_to_json_config(path)
    assert path.read_text() == "{broken"


def test_snippets_name_the_bridge_command():
    snippets = mcp.snippets("http://127.0.0.1:1/mcp", "tok")
    assert "--mcp" in snippets["Claude Code"]
    assert json.loads(snippets["HTTP clients (URL and token)"])["mcpServers"]["pokeldn"]["headers"] == \
        {"Authorization": "Bearer tok"}


def test_settings_start_with_ai_access_off():
    from pokeldn.app.settings import Settings
    s = Settings()
    assert s.mcp is False and s.mcp_ask is True


class FakeGames:
    visible = False

    def __init__(self, tool):
        self.game, self.tool, self.selected = None, tool, 0

    def select(self, game, tool, update=True):
        self.selected += 1


class FakeApp:
    def __init__(self):
        from pokeldn.app.settings import Settings
        self.settings = Settings()
        self.settings.save = lambda: None

    def ui(self, fn):
        fn()


def assistant():
    pytest.importorskip("flet")
    from gui.assistant import Assistant
    from pokeldn import plugins
    tool = plugins.games()[0].tools[0]
    games = FakeGames(tool)
    return Assistant(FakeApp(), lambda key, build=True: games if key == "games" else None), tool, games


def test_assistant_lists_and_describes_the_catalog():
    a, tool, _ = assistant()
    listed = a.list_tools()
    assert any(t["key"] == tool.key for g in listed for t in g["tools"])
    described = a.describe_tool(tool.key)
    assert described["key"] == tool.key and isinstance(described["console_steps"], list)
    with pytest.raises(mcp.ToolError):
        a.describe_tool("no-such-tool")


def test_assistant_settings_are_checked_before_they_change():
    a, _, _ = assistant()
    assert a.update_settings({"retry_trades": True, "ot": " ASH "}) == {"changed": {"retry_trades": True, "ot": "ASH"}}
    assert a.app.settings.retry_trades and a.app.settings.ot == "ASH"
    for bad in ({"keys": "/tmp/x"}, {"retry_trades": "yes"}, {"tid": 70000}, {"ot": ""}, {"language": 6},
                {"tid": True}):
        with pytest.raises(mcp.ToolError):
            a.update_settings(bad)
    a.update_settings({"tid": 1, "sid": 2})
    assert (a.app.settings.switch_sid, a.app.settings.switch_tid) == divmod(2 << 16 | 1, 1_000_000)


def test_assistant_tool_options_follow_their_fields():
    a, tool, games = assistant()
    simple = next((f for f in tool.fields if f.kind == "switch"), None)
    if simple is None:
        pytest.skip("the first tool has no switch")
    a.set_tool_options(tool.key, {simple.key: True})
    assert a.app.settings.tool_values[tool.key]["values"][simple.key] is True
    assert games.selected == 1
    with pytest.raises(mcp.ToolError):
        a.set_tool_options(tool.key, {simple.key: "on"})
    with pytest.raises(mcp.ToolError):
        a.set_tool_options(tool.key, {"--nope": 1})


def test_a_reconnected_page_takes_over_the_one_server():
    first, _, _ = assistant()
    second, _, _ = assistant()
    try:
        first.app.settings.mcp_token = second.app.settings.mcp_token = "t"
        first.start()
        second.start()
        assert first.http is None and mcp.read_connection()["url"] == second.http.url
    finally:
        first.stop()
        second.stop()


def test_tool_argument_type_and_enum_validation():
    typed = [
        mcp.Tool("typed", "Typed tool.", lambda count=1, flag=False, mode="a": {"ok": True},
                 {"count": {"type": "integer"}, "flag": {"type": "boolean"},
                  "mode": {"type": "string", "enum": ["a", "b"]}},
                 destructive=True, idempotent=True),
    ]
    server = mcp.Server(typed)
    schema = rpc(server, "tools/list")["result"]["tools"][0]
    assert schema["annotations"]["destructiveHint"] is True
    assert schema["annotations"]["idempotentHint"] is True
    assert rpc(server, "tools/call", {"name": "typed", "arguments": {"count": "5"}})["result"]["isError"] is True
    assert rpc(server, "tools/call", {"name": "typed", "arguments": {"count": True}})["result"]["isError"] is True
    assert rpc(server, "tools/call", {"name": "typed", "arguments": {"flag": "yes"}})["result"]["isError"] is True
    assert rpc(server, "tools/call", {"name": "typed", "arguments": {"mode": "z"}})["result"]["isError"] is True
    assert rpc(server, "tools/call", {"name": "typed", "arguments": {"count": 2, "flag": True, "mode": "b"}})["result"]["isError"] is False


def test_resources_templates_and_prompts():
    resources = [mcp.Resource("pokeldn://ping", "Ping", "Ping state.", lambda: {"ok": True})]
    templates = [mcp.ResourceTemplate("pokeldn://doc/{name}", "Doc", "Read doc.", lambda name: f"# {name}")]
    prompts = [mcp.Prompt("greet", "Greet.", lambda who="world": f"Hello {who}",
                          (mcp.PromptArgument("who", "Name", required=True),))]
    server = mcp.Server(TOOLS, resources=resources, resource_templates=templates, prompts=prompts)
    init = rpc(server, "initialize", {"protocolVersion": "2025-06-18"})["result"]
    assert "resources" in init["capabilities"] and "prompts" in init["capabilities"]
    assert rpc(server, "resources/list")["result"]["resources"][0]["uri"] == "pokeldn://ping"
    assert rpc(server, "resources/templates/list")["result"]["resourceTemplates"][0]["uriTemplate"] == "pokeldn://doc/{name}"
    read = rpc(server, "resources/read", {"uri": "pokeldn://ping"})["result"]["contents"][0]
    assert json.loads(read["text"]) == {"ok": True}
    templated = rpc(server, "resources/read", {"uri": "pokeldn://doc/guide"})["result"]["contents"][0]
    assert templated["text"] == "# guide"
    assert rpc(server, "resources/read", {"uri": "pokeldn://missing"})["error"]["code"] == -32602
    assert rpc(server, "prompts/list")["result"]["prompts"][0]["name"] == "greet"
    got = rpc(server, "prompts/get", {"name": "greet", "arguments": {"who": "Ash"}})["result"]
    assert got["messages"][0]["content"]["text"] == "Hello Ash"
    assert rpc(server, "prompts/get", {"name": "greet", "arguments": {}})["error"]["code"] == -32602


def test_local_origin_checks_hostname_safely():
    assert mcp._local_origin("http://localhost:8080")
    assert mcp._local_origin("http://127.0.0.1:47615")
    assert mcp._local_origin("http://[::1]:47615")
    assert not mcp._local_origin("http://localhost.evil.com")
    assert not mcp._local_origin("https://evil.example")
    assert not mcp._local_origin("file:///tmp/x")


def test_bridge_emits_list_changed_when_app_comes_online():
    online = [False]
    state = {"url": "http://127.0.0.1:1/mcp", "token": "t"}

    def fake_post(url, token, message):
        if not online[0]:
            raise OSError("down")
        return {"jsonrpc": "2.0", "id": message["id"], "result": {"ok": True}}

    bridge = mcp_bridge.Bridge(post=fake_post, launch=lambda: None, wait=0, connection=lambda: state)
    out = io.StringIO()
    lines = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
    mcp_bridge.main(lines, out, bridge)
    assert bridge.was_offline is True

    online[0] = True
    out2 = io.StringIO()
    lines2 = io.StringIO('{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
    mcp_bridge.main(lines2, out2, bridge)
    msgs = [json.loads(line) for line in out2.getvalue().splitlines()]
    assert [m.get("method") for m in msgs[:3]] == [
        "notifications/tools/list_changed",
        "notifications/resources/list_changed",
        "notifications/prompts/list_changed",
    ]
    assert msgs[3]["result"] == {"ok": True}


def test_assistant_doc_resource_blocks_path_traversal():
    from gui import assistant_ops as ops
    text = ops.read_doc("ai_assistants")
    assert "AI assistants" in text
    for bad in ("../README", "a/b", "..\\x", "no_such_doc_xyz"):
        with pytest.raises(mcp.ToolError):
            ops.read_doc(bad)


def test_assistant_settings_supports_chinese_and_validates_switch_ids():
    a, _, _ = assistant()
    assert a.update_settings({"language": 9, "per_game_trainer": True}) == {
        "changed": {"language": 9, "per_game_trainer": True}
    }
    assert a.app.settings.language == 9 and a.app.settings.per_game_trainer is True
    with pytest.raises(mcp.ToolError):
        a.update_settings({"switch_sid": 4294, "switch_tid": 999_999})   # > 2**32 - 1


def test_assistant_trainers_and_helpers():
    a, _, _ = assistant()
    info = a.get_trainers()
    assert "shared" in info and "game_trainers" in info
    res = a.set_game_trainer("scarlet", ot="RED", gender=0, language=2, tid=123456, sid=12)
    assert res["trainer"]["ot"] == "RED" and a.app.settings.per_game_trainer is True
    assert a.set_game_trainer("scarlet", clear=True) == {"cleared": "scarlet"}
    assert "scarlet" not in a.app.settings.game_trainers
    with pytest.raises(mcp.ToolError):
        a.set_game_trainer("scarlet", use_found=True)


def test_assistant_stat_and_name_helpers(monkeypatch):
    from gui.assistant_ops import resolve_named, species_id_by_name, validate_stats
    from pokeldn import pokemon as pk
    items = [{"id": 1, "name": "Adamant"}, {"id": 2, "name": "Timid"}, {"id": 3, "name": "Modest"}]
    assert resolve_named(items, "adamant", "nature")["id"] == 1
    assert resolve_named(items, "2", "nature")["name"] == "Timid"
    assert resolve_named(items, "Mod", "nature")["id"] == 3
    with pytest.raises(mcp.ToolError):
        resolve_named(items, "NotANature", "nature")
    assert validate_stats({"hp": 31, "spa": 0}, "ivs", 0, 31) == {"hp": 31, "spa": 0}
    with pytest.raises(mcp.ToolError):
        validate_stats({"hp": 32}, "ivs", 0, 31)
    with pytest.raises(mcp.ToolError):
        validate_stats({"hp": 252, "atk": 252, "spe": 252}, "evs", 0, 252)

    # Cross-game GTS species lookup finds non-SV species too.
    monkeypatch.setattr(pk.SERVICE, "species", lambda game: (
        [{"id": 25, "name": "Pikachu"}] if game == "sv" else
        [{"id": 34, "name": "Nidoking"}] if game == "swsh" else []
    ))
    assert species_id_by_name("Nidoking") == 34

    # gts_status does not start relays if GTS has not been opened.
    a, _, _ = assistant()
    st = a.gts_status()
    assert st["started"] is False and st["relays_connected"] == 0


def test_assistant_rotate_token_and_state_log_slice():
    a, _, _ = assistant()
    a.app.settings.mcp_token = "old"
    a.rotate_token()
    assert a.app.settings.mcp_token != "old" and len(a.app.settings.mcp_token) >= 20

    class FakeLog:
        lines = [f"l{i}" for i in range(10)]
        pending = [(f"p{i}", False) for i in range(10)]

    class FakeStatus:
        tooltip = "Running"

    class FakeSession:
        run = None
        running_tool = None
        status = FakeStatus()
        elapsed = 0
        traded = 0
        failure = None
        watch = None
        log = FakeLog()

    a.app.process = None
    a.app.process_label = ""
    a.session = lambda: FakeSession()
    st = a.state(lines=5)
    assert len(st["log"]) == 5 and st["log"] == ["p5", "p6", "p7", "p8", "p9"]


def test_assistant_registers_all_tools_resources_and_prompts():
    a, _, _ = assistant()
    names = {t.name for t in a.tools()}
    for expected in (
        "app_status", "list_tools", "describe_tool", "set_tool_options",
        "list_mystery_gifts", "queue_mystery_gift", "pokemon_options", "build_pokemon",
        "import_showdown", "inspect_pokemon", "list_bank", "bank_destinations",
        "import_to_bank", "remove_from_bank", "queue_bank_pokemon", "queue_pokemon_file",
        "clear_offers", "start_session", "stop_session", "session_status", "list_received",
        "get_settings", "update_settings", "get_trainers", "set_game_trainer",
        "list_raid_events", "list_saves", "inspect_save", "gts_status", "list_macros",
        "list_boards", "install_firmware", "open_page", "list_mods", "mod_kit", "create_mod", "read_mod_project",
        "write_mod_file", "build_mod", "check_mod", "choose_mod",
    ):
        assert expected in names
    assert {r.uri for r in a.resources()} >= {"pokeldn://status", "pokeldn://session/log", "pokeldn://catalog"}
    assert {p.name for p in a.prompts()} >= {"host_trade", "send_mystery_gift", "import_showdown_team", "diagnose_session"}


def test_assistant_build_pokemon_and_showdown_and_queue_file(monkeypatch, tmp_path):
    from pokeldn import pokemon as pk
    a, _, _ = assistant()
    sv_trade = next(t for g in a.catalog() if g.key == "sv" for t in g.tools
                    if any(f.kind == "pokemon" and not f.events for f in t.fields))

    monkeypatch.setattr(pk.SERVICE, "species", lambda game: [{"id": 25, "name": "Pikachu"}])
    monkeypatch.setattr(pk.SERVICE, "options", lambda game, sp, tr, ver="", form=0: {
        "forms": [{"id": 0, "name": "Normal"}],
        "abilities": [{"id": 9, "name": "Static"}, {"id": 31, "name": "Lightning Rod"}],
        "balls": [{"id": 4, "name": "Poke Ball"}, {"id": 12, "name": "Premier Ball"}],
        "held": [{"id": 236, "name": "Light Ball"}],
        "tera": [{"id": 12, "name": "Electric"}, {"id": 99, "name": "Stellar"}],
        "gendered": True,
    })
    monkeypatch.setattr(pk.SERVICE, "names", lambda game, kind: [
        {"id": 85, "name": "Thunderbolt"}, {"id": 98, "name": "Quick Attack"},
    ])
    captured = {}

    def fake_make(game, species, trainer, level=0, shiny=False, nickname="", version="", options=None):
        captured.update(game=game, species=species, level=level, shiny=shiny, nickname=nickname, options=options)
        return {"file": str(tmp_path / "pika.pk9"), "species": "Pikachu", "species_id": 25, "level": level or 50,
                "shiny": shiny, "legal": True, "form_id": 0}

    monkeypatch.setattr(pk.SERVICE, "make", fake_make)
    res = a.build_pokemon(sv_trade.key, "Pikachu", level=50, shiny=True, nickname="Sparky",
                          nature="Timid", ability="Lightning Rod", gender="female", held_item="Light Ball",
                          ball="Premier Ball", moves=["Thunderbolt", "Quick Attack"],
                          ivs={"spa": 31, "spe": 31}, evs={"spa": 252, "spe": 252}, tera="Stellar")
    assert res["legal"] is True and res["in_queue"] == 1
    assert captured["options"]["nature"] == pk.NATURES.index("Timid")
    assert captured["options"]["ability"] == 31
    assert captured["options"]["ball"] == 12
    assert captured["options"]["held_item"] == 236
    assert captured["options"]["tera"] == 99
    assert captured["options"]["moves"] == [85, 98]
    assert captured["options"]["effort"] == {"spa": 252, "spe": 252}

    monkeypatch.setattr(pk.SERVICE, "paste", lambda game, text, trainer, ver="": [
        {"species_id": 25, "species": "Pikachu", "form": "", "level": 50, "shiny": False,
         "nickname": "", "options": {"nature": 10}, "errors": [], "notes": ["note1"]},
    ])
    pasted = a.import_showdown(sv_trade.key, "Pikachu\nLevel: 50\nTimid Nature")
    assert pasted["added"] == 1 and pasted["pokemon"][0]["notes"] == ["note1"]

    dummy = tmp_path / "mon.pk8"
    dummy.write_bytes(b"0" * 344)
    monkeypatch.setattr(pk.SERVICE, "import_file", lambda game, path, trainer=None, receiver=None: {
        "file": str(tmp_path / "converted.pk9"), "species": "Pikachu", "species_id": 25, "level": 50,
        "shiny": True, "legal": True, "form_id": 0, "converted_from": "swsh", "repaired": [],
    })
    queued_file = a.queue_pokemon_file(sv_trade.key, str(dummy))
    assert queued_file["converted_from"] == "swsh" and queued_file["legal"] is True
