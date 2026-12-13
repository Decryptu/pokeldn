"""`pokeldn --mcp`: what a stdio MCP client (Claude Desktop, Claude Code, Gemini CLI...) starts. It relays each
line to the server inside the running app (pokeldn.app.mcp), opening the app first when it is closed, so the
person sets nothing up beyond Settings' one button (docs/ai_assistants.md)."""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

from pokeldn.app import mcp

WAIT = 40.0          # seconds the first message waits for the app to open and start its server
OFF = ("pokeldn is not reachable. Open pokeldn, then turn on Settings > AI assistants > Let AI assistants "
       "use pokeldn, and restart this chat app.")


def launch_app() -> None:
    """Opens the app in the background, detached from this bridge."""
    frozen = getattr(sys, "frozen", False)
    if frozen and sys.platform == "darwin" and ".app/Contents/MacOS/" in sys.executable:
        bundle = sys.executable.split(".app/Contents/MacOS/")[0] + ".app"
        argv = ["open", "-g", bundle]
    elif frozen:
        argv = [sys.executable]
    else:
        argv = [sys.executable, os.path.join(mcp.ROOT, "gui", "main.py")]
    options = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    subprocess.Popen(argv, **options)


class Bridge:
    def __init__(self, post=None, launch=launch_app, wait: float = WAIT, connection=mcp.read_connection):
        self.post = post or _post
        self.launch, self.wait, self.connection = launch, wait, connection
        self.launched = False
        self.was_offline = False
        self.list_changed_pending = False

    def _send(self, message) -> dict | list | None:
        """-> the app's reply; raises OSError when no app answers."""
        found = self.connection()
        if not found:
            raise OSError("no connection file")
        return self.post(found["url"], found["token"], message)

    def _connected(self, reply):
        if self.was_offline:
            self.was_offline = False
            self.list_changed_pending = True
        return reply

    def relay(self, message) -> dict | list | None:
        try:
            return self._connected(self._send(message))
        except OSError:
            pass
        if not self.launched:
            self.launched = True
            try:
                self.launch()
            except OSError:
                pass
        deadline = time.monotonic() + self.wait
        while time.monotonic() < deadline:
            time.sleep(0.5)
            try:
                return self._connected(self._send(message))
            except OSError:
                continue
        self.wait = 2.0      # later messages fail fast
        self.was_offline = True
        return offline(message)


def offline(message):
    """The answers while no app answers: the client connects and the model reads why nothing works."""
    if isinstance(message, list):
        return [r for r in (offline(m) for m in message) if r is not None] or None
    if not isinstance(message, dict) or "id" not in message:
        return None
    method, ident = message.get("method"), message["id"]
    if method == "initialize":
        asked = (message.get("params") or {}).get("protocolVersion")
        result = {"protocolVersion": asked if asked in mcp.PROTOCOLS else mcp.PROTOCOLS[0],
                  "capabilities": {
                      "tools": {"listChanged": True},
                      "resources": {"subscribe": False, "listChanged": True},
                      "prompts": {"listChanged": True},
                  },
                  "serverInfo": {"name": mcp.NAME, "title": "pokeldn", "version": ""},
                  "instructions": OFF}
    elif method == "tools/list":
        result = {"tools": [{"name": "app_status", "description": "Why pokeldn is not reachable.",
                             "inputSchema": {"type": "object", "properties": {}}}]}
    elif method == "resources/list":
        result = {"resources": []}
    elif method == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif method == "prompts/list":
        result = {"prompts": []}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": OFF}], "isError": True}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32000, "message": OFF}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _post(url: str, token: str, message):
    request = urllib.request.Request(url, json.dumps(message).encode(), method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {token}"})
    # A confirmation in the app may wait for the person: the call may take minutes.
    try:
        with urllib.request.urlopen(request, timeout=600) as reply:
            body = reply.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise OSError("token") from exc
        raise OSError(str(exc)) from exc
    return json.loads(body) if body else None


def main(stdin=None, stdout=None, bridge: Bridge | None = None) -> int:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    bridge = bridge or Bridge()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            try:
                reply = bridge.relay(message)
            except (ValueError, OSError) as exc:      # an unreadable reply from the app
                reply = offline(message) if not isinstance(message, dict) or message.get("method") == "initialize" else \
                    {"jsonrpc": "2.0", "id": message.get("id"), "error": {"code": -32000, "message": str(exc)}}
        if bridge.list_changed_pending:
            bridge.list_changed_pending = False
            for note in ("notifications/tools/list_changed",
                         "notifications/resources/list_changed",
                         "notifications/prompts/list_changed"):
                stdout.write(json.dumps({"jsonrpc": "2.0", "method": note}) + "\n")
            stdout.flush()
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
