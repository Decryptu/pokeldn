"""Local AI access: a Model Context Protocol server inside the app, off until Settings turns it on
(docs/ai_assistants.md).

Standard library only, so it adds nothing to the app's size or start time. It speaks MCP's Streamable HTTP
transport with plain JSON replies on 127.0.0.1, behind a bearer token, and refuses a browser page's request
(its Origin header), so no website can reach it. Clients that start a command instead (Claude Desktop) run
`pokeldn --mcp`, pokeldn.app.mcp_bridge, which relays stdio to this server.
"""
import hmac
import json
import os
import re
import secrets
import socket
import sys
import threading
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from pokeldn.app.paths import DATA, ROOT

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")   # newest first
PORT = 47615               # tried first, so a client set up with the URL keeps working across launches
CONNECTION = DATA / "mcp.json"   # {"url", "token", "pid"} while the server runs; the bridge reads it
NAME = "pokeldn"
INSTRUCTIONS = (
    "pokeldn runs local wireless sessions with a Nintendo Switch or a GBA game through a USB radio board: "
    "trades, Mystery Gifts, raids and other hosted or joined sessions. Start with app_status, then list_tools "
    "to find a tool key and describe_tool for its options. Set options with set_tool_options or queue Pokemon "
    "with queue_mystery_gift, queue_bank_pokemon, queue_pokemon_file, build_pokemon or import_showdown, then "
    "start_session and read session_status for progress. Use inspect_pokemon to check files, pokemon_options to "
    "see legal choices for a species, and resources (pokeldn://status, pokeldn://docs/{name}) for reference. "
    "One session runs at a time. The person at the console must follow the console steps describe_tool returns: "
    "tell them. Actions may wait for the person to allow them in the app.")


class ToolError(Exception):
    """A tool's failure the model can act on: sent as the tool's result with isError, never as a protocol error."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    run: Callable[..., object]          # keyword arguments from the call -> a JSON-able result or text
    properties: dict = field(default_factory=dict)
    required: tuple[str, ...] = ()
    action: str = ""                    # "": reads only; else what the confirmation names, "{arg}" filled in
    read_only: bool = True
    destructive: bool = False
    idempotent: bool = False
    open_world: bool = False

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description,
                "inputSchema": {"type": "object", "properties": self.properties,
                                "required": list(self.required), "additionalProperties": False},
                "annotations": {"readOnlyHint": self.read_only, "destructiveHint": self.destructive,
                                "idempotentHint": self.idempotent, "openWorldHint": self.open_world}}


@dataclass(frozen=True)
class Resource:
    uri: str
    name: str
    description: str
    read: Callable[[], object]
    mime_type: str = "application/json"

    def schema(self) -> dict:
        return {"uri": self.uri, "name": self.name, "description": self.description, "mimeType": self.mime_type}


@dataclass(frozen=True)
class ResourceTemplate:
    uri_template: str
    name: str
    description: str
    read: Callable[..., object]
    mime_type: str = "text/markdown"

    def schema(self) -> dict:
        return {"uriTemplate": self.uri_template, "name": self.name,
                "description": self.description, "mimeType": self.mime_type}

    def match(self, uri: str) -> dict[str, str] | None:
        pattern = "^" + re.sub(r"\\\{([A-Za-z_][A-Za-z0-9_]*)\\\}", r"(?P<\1>[^/]+)", re.escape(self.uri_template)) + "$"
        found = re.match(pattern, uri)
        return found.groupdict() if found else None


@dataclass(frozen=True)
class PromptArgument:
    name: str
    description: str
    required: bool = False

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description, "required": self.required}


@dataclass(frozen=True)
class Prompt:
    name: str
    description: str
    render: Callable[..., object]
    arguments: tuple[PromptArgument, ...] = ()

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description,
                "arguments": [a.schema() for a in self.arguments]}


def _check_type(name: str, value, spec: dict) -> str | None:
    """Validate one argument against its JSON Schema snippet -> error message or None."""
    kind = spec.get("type")
    if kind == "string" and not isinstance(value, str):
        return f"{name} must be a string."
    if kind == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
        return f"{name} must be an integer."
    if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
        return f"{name} must be a number."
    if kind == "boolean" and not isinstance(value, bool):
        return f"{name} must be a boolean."
    if kind == "object" and not isinstance(value, dict):
        return f"{name} must be an object."
    if kind == "array" and not isinstance(value, list):
        return f"{name} must be an array."
    if "enum" in spec and value not in spec["enum"]:
        return f"{name} must be one of: {', '.join(map(str, spec['enum']))}."
    return None


def describe(tool: Tool, arguments: dict) -> str:
    """What an action asks for, as its confirmation shows it."""
    try:
        return tool.action.format(**{k: _short(v) for k, v in arguments.items()})
    except (KeyError, IndexError, ValueError):
        return tool.action


def _short(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 80 else text[:77] + "..."


class Server:
    """JSON-RPC over MCP. `allow(tool, arguments, client) -> bool` asks the person before an action runs."""

    def __init__(self, tools: list[Tool], allow: Callable[[Tool, dict, str], bool] = lambda *_: True,
                 version: str = "", resources: list[Resource] | None = None,
                 resource_templates: list[ResourceTemplate] | None = None,
                 prompts: list[Prompt] | None = None):
        self.tools = {t.name: t for t in tools}
        self.resources = {r.uri: r for r in (resources or ())}
        self.resource_templates = list(resource_templates or ())
        self.prompts = {p.name: p for p in (prompts or ())}
        self.allow = allow
        self.version = version
        self.client = ""            # the name the last initialize gave, for the confirmation
        self.last_tool = ""
        self.on_call: Callable[[str], None] = lambda name: None

    def handle(self, message) -> dict | list | None:
        """One JSON-RPC message or batch -> the reply, or None for notifications alone."""
        if isinstance(message, list):
            replies = [r for r in (self._one(m) for m in message) if r is not None]
            return replies or None
        return self._one(message)

    def _one(self, message) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            if isinstance(message, dict) and ("result" in message or "error" in message):
                return None        # a client's reply; the server asks nothing
            return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid request")
        method, params, ident = message["method"], message.get("params") or {}, message.get("id")
        if "id" not in message:
            return None            # notifications/initialized, cancelled and the like need no answer
        try:
            if method == "initialize":
                result = self._initialize(params)
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [t.schema() for t in self.tools.values()]}
            elif method == "tools/call":
                result = self._call(params)
            elif method == "resources/list":
                result = {"resources": [r.schema() for r in self.resources.values()]}
            elif method == "resources/templates/list":
                result = {"resourceTemplates": [rt.schema() for rt in self.resource_templates]}
            elif method == "resources/read":
                result = self._read_resource(params)
            elif method == "prompts/list":
                result = {"prompts": [p.schema() for p in self.prompts.values()]}
            elif method == "prompts/get":
                result = self._get_prompt(params)
            else:
                return _error(ident, -32601, f"Method not found: {method}")
        except _Invalid as exc:
            return _error(ident, -32602, str(exc))
        except ToolError as exc:
            return _error(ident, -32000, str(exc))
        return {"jsonrpc": "2.0", "id": ident, "result": result}

    def _initialize(self, params: dict) -> dict:
        info = params.get("clientInfo") or {}
        self.client = str(info.get("title") or info.get("name") or "")[:60]
        asked = params.get("protocolVersion")
        caps: dict = {"tools": {"listChanged": False}}
        if self.resources or self.resource_templates:
            caps["resources"] = {"subscribe": False, "listChanged": False}
        if self.prompts:
            caps["prompts"] = {"listChanged": False}
        return {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                "capabilities": caps,
                "serverInfo": {"name": NAME, "title": "pokeldn", "version": self.version},
                "instructions": INSTRUCTIONS}

    def _call(self, params: dict) -> dict:
        tool = self.tools.get(params.get("name"))
        if tool is None:
            raise _Invalid(f"Unknown tool: {params.get('name')}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise _Invalid("arguments must be an object")
        missing = [k for k in tool.required if k not in arguments]
        unknown = [k for k in arguments if k not in tool.properties]
        if missing or unknown:
            return _text(("Missing: " + ", ".join(missing) if missing else "Unknown arguments: " + ", ".join(unknown)), True)
        for k, v in arguments.items():
            problem = _check_type(k, v, tool.properties[k])
            if problem:
                return _text(problem, True)
        self.last_tool = tool.name
        self.on_call(tool.name)
        if tool.action and not self.allow(tool, arguments, self.client):
            return _text("The person using pokeldn declined this, or did not answer in time. Ask them before trying again.", True)
        try:
            result = tool.run(**arguments)
        except ToolError as exc:
            return _text(str(exc), True)
        except Exception as exc:  # noqa: BLE001  - any failure goes back to the model, never kills the server
            return _text(f"{type(exc).__name__}: {exc}", True)
        if isinstance(result, str):
            return _text(result)
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str)}],
                "structuredContent": result if isinstance(result, dict) else {"items": result},
                "isError": False}

    def _read_resource(self, params: dict) -> dict:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise _Invalid("uri is required")
        res = self.resources.get(uri)
        if res is not None:
            value = res.read()
            mime = res.mime_type
        else:
            for template in self.resource_templates:
                matched = template.match(uri)
                if matched is not None:
                    value = template.read(**matched)
                    mime = template.mime_type
                    break
            else:
                raise _Invalid(f"Unknown resource: {uri}")
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, default=str)
        return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}

    def _get_prompt(self, params: dict) -> dict:
        name = params.get("name")
        prompt = self.prompts.get(name)
        if prompt is None:
            raise _Invalid(f"Unknown prompt: {name}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise _Invalid("arguments must be an object")
        known = {a.name for a in prompt.arguments}
        missing = [a.name for a in prompt.arguments if a.required and not arguments.get(a.name)]
        if missing:
            raise _Invalid("Missing prompt arguments: " + ", ".join(missing))
        filtered = {k: str(v) for k, v in arguments.items() if k in known}
        rendered = prompt.render(**filtered)
        if isinstance(rendered, str):
            messages = [{"role": "user", "content": {"type": "text", "text": rendered}}]
        else:
            messages = list(rendered)
        return {"description": prompt.description, "messages": messages}


class _Invalid(Exception):
    pass


def _text(text: str, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": error}


def _error(ident, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def _local_origin(origin: str) -> bool:
    parsed = urllib.parse.urlparse(origin)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("localhost", "127.0.0.1", "::1")


class _Handler(BaseHTTPRequestHandler):
    server_version = "pokeldn-mcp"
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):    # the app's log is the session's; requests stay out of it
        pass

    def _send(self, code: int, body: dict | list | None = None, headers: dict | None = None) -> None:
        data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("MCP-Protocol-Version", PROTOCOLS[0])
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _refused(self) -> bool:
        http = self.server.http
        origin = self.headers.get("Origin")
        if origin and not _local_origin(origin):     # a web page: DNS rebinding and drive-by requests
            self._send(403, {"error": "Origin not allowed"})
            return True
        if self.path.split("?")[0].rstrip("/") not in ("/mcp", ""):
            self._send(404, {"error": "Not found"})
            return True
        given = self.headers.get("Authorization", "")
        if not hmac.compare_digest(given.encode(), f"Bearer {http.token}".encode()):
            self._send(401, {"error": "Missing or wrong token: copy the setup again from pokeldn's Settings."},
                       {"WWW-Authenticate": "Bearer"})
            return True
        return False

    def do_POST(self):
        if self._refused():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1 << 20:
                raise ValueError
            message = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            self._send(400, _error(None, -32700, "Parse error"))
            return
        reply = self.server.http.server.handle(message)
        if reply is None:
            self._send(202)
        else:
            self._send(200, reply)

    def do_GET(self):        # no server-initiated stream: the transport allows 405
        if not self._refused():
            self._send(405, None, {"Allow": "POST"})

    def do_DELETE(self):
        if not self._refused():
            self._send(200, {})


class Http:
    """The server on 127.0.0.1, in a daemon thread. stop() ends it and removes the connection file."""

    def __init__(self, server: Server, token: str, port: int = PORT):
        self.server, self.token = server, token
        self.httpd = _bind(port)
        self.httpd.http = self
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="mcp", daemon=True)
        self.thread.start()
        write_connection(self.url, token)

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        clear_connection(self.url)


def _bind(port: int) -> ThreadingHTTPServer:
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    except OSError:          # another pokeldn or program holds it: any free port; the bridge reads which
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.daemon_threads = True
    return httpd


def new_token() -> str:
    return secrets.token_urlsafe(24)


def write_connection(url: str, token: str) -> None:
    CONNECTION.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONNECTION.with_suffix(".tmp")
    tmp.write_text(json.dumps({"url": url, "token": token, "pid": os.getpid()}), encoding="utf-8")
    if os.name != "nt":
        os.chmod(tmp, 0o600)
    os.replace(tmp, CONNECTION)


def read_connection() -> dict | None:
    try:
        data = json.loads(CONNECTION.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("url") and data.get("token") else None
    except (OSError, ValueError):
        return None


def clear_connection(url: str) -> None:
    found = read_connection()
    if found and found.get("url") == url and found.get("pid") == os.getpid():
        try:
            CONNECTION.unlink()
        except OSError:
            pass


def port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


# Setting up a client, so nobody edits a file by hand

def bridge_command() -> list[str]:
    """The command a stdio client starts: the packaged app itself, or this checkout's Python."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mcp"]
    return [sys.executable, os.path.join(ROOT, "pokeldn", "app", "entry.py"), "--mcp"]


def claude_desktop_config() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Claude" / "claude_desktop_config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Claude" / "claude_desktop_config.json"


def stdio_entry() -> dict:
    command, *args = bridge_command()
    return {"command": command, "args": args}


def add_to_json_config(path: Path, key: str = "mcpServers", entry: dict | None = None) -> None:
    """Adds or replaces pokeldn in a client's JSON config, keeping everything else; a file that is not
    JSON is left alone and raises ValueError, so nobody's setup is lost."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get(key, {}), dict):
        raise ValueError(f"{path} is not a config this app can edit safely.")
    data.setdefault(key, {})[NAME] = entry or stdio_entry()
    path.parent.mkdir(parents=True, exist_ok=True)
    if text:
        path.with_name(path.name + ".bak").write_text(text, encoding="utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def in_json_config(path: Path, key: str = "mcpServers") -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(data, dict) and NAME in (data.get(key) or {})
    except (OSError, ValueError, TypeError):
        return False


def remove_from_json_config(path: Path, key: str = "mcpServers") -> bool:
    """Removes pokeldn from a client's JSON config, keeping everything else. -> True if removed."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get(key, {}), dict):
        raise ValueError(f"{path} is not a config this app can edit safely.")
    servers = data.get(key)
    if not isinstance(servers, dict) or NAME not in servers:
        return False
    del servers[NAME]
    path.with_name(path.name + ".bak").write_text(text, encoding="utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return True


def snippets(url: str, token: str) -> dict[str, str]:
    """Copy-paste setup for other clients, by name."""
    stdio = json.dumps({"mcpServers": {NAME: stdio_entry()}}, indent=2)
    http = json.dumps({"mcpServers": {NAME: {"type": "http", "url": url,
                                             "headers": {"Authorization": f"Bearer {token}"}}}}, indent=2)
    quoted = " ".join(_quote(a) for a in bridge_command())
    return {
        "Claude Code": f"claude mcp add --scope user {NAME} -- {quoted}",
        "Gemini CLI": f"gemini mcp add {NAME} {quoted}",
        "Codex CLI": f"codex mcp add {NAME} -- {quoted}",
        "Cursor, LM Studio, Windsurf and others (JSON)": stdio,
        "HTTP clients (URL and token)": http,
    }


def _quote(arg: str) -> str:
    if os.name == "nt":
        return f'"{arg}"' if " " in arg else arg
    import shlex
    return shlex.quote(arg)
