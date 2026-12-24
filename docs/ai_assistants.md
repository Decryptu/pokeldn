---
title: AI assistants
---
# AI assistants

pokeldn can let an AI assistant on your computer (Claude, ChatGPT, Gemini, Cursor, LM Studio...) use the app
for you: host or join a trade, queue a Mystery Gift, build a Pokemon, start and stop a session, read the log,
write a FireRed/LeafGreen mod, change settings and open a firmware install. It uses the Model Context Protocol (MCP), which most assistants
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

### Tools

| Tool | What it does |
| --- | --- |
| `app_status` | Board, keys, radio, the running session, any update |
| `list_tools`, `describe_tool` | Games and their tools, each tool's options and console steps |
| `set_tool_options` | Change a tool's options, as the Options pane does |
| `list_mystery_gifts`, `queue_mystery_gift` | Search PKHeX's event database (title, species, form, card ID, OT, trainer ID) and queue a fresh copy |
| `pokemon_options`, `build_pokemon`, `import_showdown`, `inspect_pokemon` | Inspect legal build options, build a customized legal Pokemon (nature, ability, ball, held item, moves, IVs/EVs, Tera, Alpha, Gigantamax, form, encounter...), import a Showdown paste/team, or legality-check a file |
| `list_bank`, `bank_destinations`, `import_to_bank`, `remove_from_bank`, `queue_bank_pokemon`, `queue_pokemon_file`, `clear_offers` | Manage the Pokemon bank and fill or clear a trade's queue (foreign files convert automatically) |
| `start_session`, `stop_session`, `session_status` | Press Start or Stop, follow the session and its log |
| `list_received` | Pokemon files received from the console |
| `get_settings`, `update_settings` | Trainer, trades and logging settings. The keys path, plugins and radio stay with you |
| `get_trainers`, `set_game_trainer` | View or update per-game trainers and adopt a trainer detected from a console run |
| `list_raid_events` | Browse downloaded Scarlet/Violet Tera Raid events and Sword/Shield Wild Area News |
| `list_saves`, `inspect_save` | List FireRed/LeafGreen saves and inspect trainer, party and PC boxes |
| `gts_status` | Read-only GTS relay status, your listings/offers, and open listings |
| `list_mods`, `choose_mod`, `check_mod` | See the FireRed/LeafGreen mods, pick the one to send, check a `.pokemod` file. Adding someone else's mod stays with you |
| `mod_kit`, `create_mod`, `read_mod_project`, `write_mod_file`, `build_mod` | Write a [mod](frlg_mods.md#make-a-mod) in C and build it; only the text files of a mod project can be written |
| `list_macros` | List saved Switch controller macros |
| `list_boards`, `install_firmware` | See the boards and open a firmware install, which you confirm in the app |
| `open_page` | Show a page of the app |

### Resources and prompts

Assistants that support MCP resources can read `pokeldn://status`, `pokeldn://session/log`, `pokeldn://catalog`,
`pokeldn://settings`, `pokeldn://bank`, and any documentation page at `pokeldn://docs/{name}` (for example
`pokeldn://docs/gui` or `pokeldn://docs/sv`). Built-in prompts (`host_trade`, `send_mystery_gift`,
`import_showdown_team`, `make_a_mod`, `diagnose_session`) provide guided workflows for common tasks.

Starting a session goes through the same checks as pressing Start. The person at the console still follows the
console steps, and the assistant reads them to you.

## Safety

- **Off by default.** Nothing listens until you turn it on. Turning it off stops the server at once.
- **This computer only.** The server listens on `127.0.0.1`, needs a token that only this computer's setup
  holds, and refuses requests from web pages. **New token** in Settings replaces the token at any time.
- **You approve actions.** Before an assistant changes anything or starts a session, the app asks: **Deny**,
  **Allow**, or **Allow until pokeldn closes**. Parallel requests queue one dialog at a time, and timed-out
  dialogs dismiss automatically. Reads never ask. **Ask again** re-enables prompts after "Allow until pokeldn
  closes", and **Ask before an assistant changes anything** turns the question off.
- **Firmware** is never written without your press on the app's own Install dialog.

## How it works

The server is in `pokeldn/app/mcp.py`. It uses only Python's standard library, so it adds no weight or start-up
time. It speaks MCP's Streamable HTTP transport with JSON replies at `http://127.0.0.1:47615/mcp`, or another
port when that one is taken. While it runs, `mcp.json` in the data folder names its URL and token. `pokeldn --mcp`
(`pokeldn/app/mcp_bridge.py`) is what stdio clients start: it relays each line to the app, opening it first
if needed. The tools are in `gui/assistant.py`. They drive the same views as the buttons, so the window shows
everything an assistant does.
