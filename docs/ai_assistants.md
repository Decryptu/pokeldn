---
title: AI assistants
---
# AI assistants

pokeldn can let an AI assistant on your computer (Claude, ChatGPT, Gemini, Cursor, LM Studio...) use the app
for you: host or join a trade, queue a Mystery Gift, build a Pokemon, start and stop a session, read the log,
change settings and open a firmware install. It uses the Model Context Protocol (MCP), which most assistants
support. It is off by default.

## Turn it on

1. Open **Settings > AI assistants** and turn on **Let AI assistants use pokeldn**.
2. Press **Add to Claude Desktop**, then quit and reopen Claude Desktop. For another app, press **Other apps...**
   and paste the line it shows for that app.
3. Ask your assistant, for example: "Host a Scarlet/Violet trade with a shiny Pikachu", "Which Mystery Gifts
   can I get in Sword?" or "Why did my last session fail?"

If the app is closed when the assistant needs it, the command opens it. Keep pokeldn open while you use it.

ChatGPT and Gemini in a web browser cannot reach apps on your computer. Their desktop and command-line apps can,
if they take MCP servers.

## What it can do

| Tool | What it does |
| --- | --- |
| `app_status` | Board, keys, radio, the running session, any update |
| `list_tools`, `describe_tool` | Games and their tools, each tool's options and console steps |
| `set_tool_options` | Change a tool's options, as the Options pane does |
| `list_mystery_gifts`, `queue_mystery_gift` | Find a gift in PKHeX's event database and queue a fresh copy |
| `build_pokemon`, `list_bank`, `queue_bank_pokemon`, `queue_pokemon_file`, `clear_offers` | Fill a trade's queue |
| `start_session`, `stop_session`, `session_status` | Press Start or Stop, follow the session and its log |
| `list_received` | Pokemon received from the console |
| `get_settings`, `update_settings` | Trainer, trades and logging settings. The keys path, plugins and radio stay with you |
| `list_boards`, `install_firmware` | See the boards and open a firmware install, which you confirm in the app |
| `open_page` | Show a page of the app |

Starting a session goes through the same checks as pressing Start. The person at the console still follows the
console steps, and the assistant reads them to you.

## Safety

- **Off by default.** Nothing listens until you turn it on. Turning it off stops the server at once.
- **This computer only.** The server listens on `127.0.0.1`, needs a token that only this computer's setup
  holds, and refuses requests from web pages.
- **You approve actions.** Before an assistant changes anything or starts a session, the app asks: **Deny**,
  **Allow**, or **Allow until pokeldn closes**. Reads never ask. **Ask before an assistant changes anything**
  turns the question off.
- **Firmware** is never written without your press on the app's own Install dialog.

## How it works

The server is in `pokeldn/app/mcp.py`. It uses only Python's standard library, so it adds no weight or start-up
time. It speaks MCP's Streamable HTTP transport with JSON replies at `http://127.0.0.1:47615/mcp`, or another
port when that one is taken. While it runs, `mcp.json` in the data folder names its URL and token. `pokeldn --mcp`
(`pokeldn/app/mcp_bridge.py`) is what stdio clients start: it relays each line to the app, opening it first
if needed. The tools are in `gui/assistant.py`. They drive the same views as the buttons, so the window shows
everything an assistant does.
