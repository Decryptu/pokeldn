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
