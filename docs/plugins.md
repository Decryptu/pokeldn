---
title: Plugins
---
# Plugins

A plugin adds tools, games, radios, board firmware and battle servers to pokeldn, and can join or host an LDN network
of its own. It is a folder of Python files with a `plugin.toml`, shipped as one `.pokeplugin` file.
Third-party plugins are not distributed, reviewed or supported by pokeldn.

Start with the [hello plugin](https://github.com/Decryptu/pokeldn/blob/main/examples/plugins/hello/plugin.toml) or the
[Plugin Test Kit](#the-plugin-test-kit).

## Installing a plugin

On **Plugins** (bottom of the side menu), press **Install** under **Browse**, or drop a `.pokeplugin`
on **Installed** or press **Add a plugin**; then accept the risk screen. Its tools appear on the Games
page marked "Plugin: ...". A card per plugin turns it on and off, updates it from a file, shows its
folder and page, and removes it (optionally with its saved data). Every install and update shows the
risk screen; a plugin copied in by hand asks for it when first turned on. A plugin that closes or
freezes the app while starting is turned off at the next start.

A plugin runs as Python inside pokeldn with full access to files, keys, the network and the board.
Nothing in a package runs before it is installed and turned on.

### Sources

A source is a published JSON listing of plugins. **Sources** follows them; **Browse** lists their
plugins. `Decryptu/pokeldn-decrypt-plugins` is always followed. Removing a source keeps its plugins.

| typed under Sources | the listing read |
|---|---|
| `OWNER/REPO` or `https://github.com/OWNER/REPO` | `https://raw.githubusercontent.com/OWNER/REPO/HEAD/pokeldn-source.json` |
| an HTTPS address ending in `.json` | that file |
| any other HTTPS address | `pokeldn-source.json` in that folder |

```json
{"schema": 1, "name": "My plugins", "homepage": "https://github.com/me/my-plugins",
 "plugins": [{"id": "my-plugin", "name": "My plugin", "version": "1.0.0", "api": "1.6",
   "description": "...", "author": "me", "download": "https://.../my-plugin-1.0.0.pokeplugin",
   "sha256": "64 hex digits", "size": 46302, "icon": "https://.../icon.png", "homepage": "https://..."}]}
```

An entry lacking `id`, `version`, an HTTPS `download` or `sha256`, or repeating an id, is left out; a
`schema` other than 1 is refused; a download whose SHA-256 differs is refused before it is read; a
package whose id differs from the entry's is refused. A package of the built-in source is refused unless Decrypt's key
signed it (fingerprint `J4LO-AFRT-JCX3-7N7V`). A `mods` list beside `plugins` offers FireRed/LeafGreen
mods the same way ([Share through a source](frlg_mods.md#share-through-a-source)). The risk screen and signature check still run.
Sources are read at start (Settings, Updates on) and on refresh; the last listing is cached in
`plugins/.source-cache/`, the followed list is `plugins/.sources.json`. A plugin updates from the
source it came from; one installed from a file, from the first source listing it, else its `updates`.

```bash
python scripts/plugin_source.py my-plugin-1.0.0.pokeplugin -o pokeldn-source.json --name "My plugins" \
    --download "https://github.com/me/my-plugins/releases/download/{id}-{version}/{file}"
```

An entry already listed at a higher version is kept.

### Guardrails

Both checks run in the same process as the plugin, so neither is a sandbox: code written to get around them
(`ctypes`, a compiled module) can. Install only plugins you trust.

The install screen lists what a reading of the `.py` files finds: network use, other programs, deletions, native or
hidden code, files it does not read, and names of places that hold keys, sign-ins or what starts with the computer.

While a plugin's code runs, or a thread it started, an audit hook (`pokeldn/plugin_guard.py`) refuses:

| refused | except |
|---|---|
| changing, moving or deleting an existing file | in the plugin's own folder, `plugin-data`, its library, the session, log and temporary folders |
| any change in the plugins folder | in the plugin's own folder |
| adding a file where programs start with the computer or a shell, in `~/.ssh`, or as pokeldn's settings or update | |
| erase, format, administrator and scheduling commands (`rm`, `diskpart`, `sudo`, `schtasks`, `launchctl`...), `reg add` and `reg delete`, encoded PowerShell | |
| changing the Windows registry | |

A tool's script is a `.py` file. A plugin's id does not end in a dot and is not a Windows device name.

## Making a plugin

Copy the [hello example](https://github.com/Decryptu/pokeldn/blob/main/examples/plugins/hello/plugin.toml) and give it a unique ID.
The module that defines `register(api)` is `plugin.py` by default.

`register(api)` runs when the plugin is on, in the app and in every run it starts:

```python
from pokeldn.plugins import Field, Game, Tool

def register(api):
    api.add_tool("frlg", Tool(
        "my-hello", "Hello", "hello.py", "Says hello.",       # key, name, script, summary
        ("Nothing to do on the console.", "Press Start."),    # console steps
        fields=(Field("--name", "Your name", default="Red"),),
        fixed=("--trainer", "{ot}"),                          # always passed
    ))
```

### A tool's row (1.12)

A game's list shows one row per activity ([The Games page](gui.md#the-games-page)). A tool with no
`activity` is a row of its own. A tool with `activity` set joins that row and is shown by its
`variant` buttons:

```python
Tool("my-lan-trade", "Trade over my LAN", "lan.py", "Trades over this computer's network.", (),
     activity="trade", variant=(("role", "host"), ("link", "lan")))
```

| `activity` | the row |
|---|---|
| `trade`, `gift`, `max-raid`, `lair`, `tera-raid`, `circle` | Trade, Mystery Gift, Max Raid, Dynamax Adventure, Tera Raid, Union Circle |

| axis | options | buttons |
|---|---|---|
| `role` | `host`, `join` | Who hosts: pokeldn (your console joins), Console (pokeldn joins) |
| `link` | `board`, `lan`, `online` | Connection: Board, Wi-Fi with no board, Online |
| `mode` | `quests`, `encounters` | Mode |

`pokeldn.app.catalog.AXES` and `ACTIVITIES` are the lists. `add_tool` refuses an unknown activity or
option, and a variant another tool of that game's row already has: the app could never show it.

### A tool's script

The app imports the script for `build_parser()` (the Advanced tab), then runs it as a child process
in the session folder. Work belongs under `if __name__ == "__main__"`; top-level work breaks the Games
page.

| the script | the app |
|---|---|
| prints a line | shows it in the output |
| prints `[done] trade N complete` (`pokeldn.ldn.show_done()`) | ticks one queued trade off |
| exits 0 / non-zero or raises | done / failed with the traceback |
| receives `KeyboardInterrupt` | Stop was pressed; leave within 15 s or the process is ended |
| `pokeldn.popup` (1.2), `popup.choose` (1.7) | a pop-up over any page; the answer comes back |
| `pokeldn.progress.show(done, total, title, unit)` (1.7) | a bar with rate and time left ([Progress](gui.md#progress)) |
| `pokeldn.panel` (1.8) | status cards and library notes ([Status cards](#status-cards-18)) |

A pop-up returns its id at once; the answer arrives later as a callback, on any thread:

```python
answers = queue.Queue()
popup.set_dispatcher(answers.put)       # run callbacks from the loop below
asked = popup.confirm("Trade the shiny?", "Your partner offers a shiny Gholdengo.", "Trade", "Skip",
                      on_agree=lambda: print("trading"), on_disagree=lambda: print("skipping"),
                      tone="warning")
while not finished():
    try:
        answers.get(timeout=0.5)()
    except queue.Empty:
        pass
popup.cancel(asked)                     # closes it; no callback fires
```

### Running a launcher (1.13)

A tool's script can prepare its files and then run a built-in launcher in its own run, with the radio
and Stop as the launcher has them. Give its parser `--keys` and the app passes Settings' `prod.keys`.

```python
from pokeldn.plugins import run_launcher

status = run_launcher("bin/frlg_mg_host.py", ["--live", "--keys", args.keys, "--save-backup", path])
```

`run_launcher` returns the launcher's exit status; 130 is Stop. The script keeps running after it, so
one tool can run several sessions in turn. Stable flags of `bin/frlg_mg_host.py`:

| flag | session |
|---|---|
| `--save-backup FILE`, `--save-resume-dir DIR` | the console's save into `FILE` |
| `--version emerald` with `--save-backup FILE` or `--save-restore FILE` | the same from a console running a streamed Emerald; the restore takes a FireRed or LeafGreen save |
| `--save-restore-emerald FILE` | an Emerald save beside the console's newest one, for the ROM transfer that follows in the same launch |
| `--rom-transfer ROM`, `--rom-base ROM` or `none`, `--block-repeat N`, `--inter-block-gap-frames N` | a ROM into the running game ([The ROM transfer](rse_switch_build.md#the-rom-transfer)) |

### What a plugin can import

The released app carries Python 3.13 and no `pip`:

| what | from |
|---|---|
| the standard library | bundled, except `multiprocessing`, `tkinter`, `curses`, `venv`, `ensurepip`, `profile`, `cProfile`, `pstats`, `trace`, `compileall`, `modulefinder`, `pyclbr`, `tabnanny` and other platforms' modules (`scripts/pack_app.py`, `PLUGIN_STDLIB`) |
| `trio`, `pycryptodome` (`Crypto`), `zstandard`, `pyserial` (`serial`), `websockets`, `certifi`, `bleak`, `unicorn`, `flet` | pokeldn's own dependencies, at the versions in `requirements.txt` |
| `ldn`, `pokeldn` | only the tables below are stable |
| pure-Python modules | the plugin's folder |

Compiled packages (`numpy`, `Pillow`) work only in a source run that has them.

### Fields

| `kind` | the input | passed as |
|---|---|---|
| `text` (default) | a text box | `--flag VALUE` |
| `number` | a number box | `--flag VALUE` |
| `choice` | a dropdown of `choices=((value, label), ...)` | `--flag VALUE` |
| `switch` | an on/off switch | `--flag` when on |
| `file` | a file chooser, `exts=("bin",)` | `--flag PATH` |

`help=`, `default=` and `hidden=True` (Advanced tab) apply to any field; the rest is in
`pokeldn/app/catalog.py`. `Field.identity` (1.5) is a stable settings key for a translated positional
field. `fixed` may carry `{ot}`, `{tid}`, `{sid}`, `{language}`, `{gender}`, `{received}`, `{stamp}` and
`{keys}` (1.7, Settings' `prod.keys`; a parser taking `--keys` gets it regardless).

### What a plugin keeps

An update replaces the folder. Lasting files go in `api.data` or, from a script,
`pokeldn.plugins.data_folder("my-plugin")`: `plugin-data/<id>`, deleted on removal only if asked.

### A library (1.7)

`library = "My files"` is `Documents/pokeldn/My files` (under `POKELDN_DATA` when set), returned by
`api.library` or `pokeldn.plugins.library_folder("my-plugin")`, created on first use. The guardrails
allow any write in it, the install screen names it, and removing the plugin leaves it. The Games page
lists its files under the plugin's tools, where the player adds, renames and deletes them; names
starting with `.` or ending in `.part` are hidden (write under one, then rename). Order is the
player's pick, else `library_sort` (`name`, `name-desc`, `date`, `date-desc`, `size`, `size-desc`),
else `date-desc`; names sort naturally. A name is up to 40 letters, digits, spaces, `.`, `-`, `_`;
pokeldn's own folders (`Bank`, `Saves`, `Received`...), Windows device names and another plugin's
library are refused.

### Status cards (1.8)

`pokeldn.panel` prints `[panel]` lines; the app draws cards on the tool's page and notes on library
files, keeps them in `plugin-panels/<id>.json` and deletes them with the plugin.

```python
panel.show("console", "Pokémon: Let's Go, Pikachu!", ["System version\t23.0.1"],
           image=icon, chips=[("Version", "1.0.2")], tone="ok")
panel.annotate("Game 1.0.2.nsp", state="ok", text="Every signature checks", image=icon)
```

| call | shows |
|---|---|
| `panel.show(id, title, lines=(), *, image=None, chips=(), tone="info")` | card `id`, replacing the last; a line is text or `label<TAB>value`; `tone` is `info`, `ok`, `warning`, `error` |
| `panel.clear(id)` | removes it |
| `panel.annotate(name, *, state="ok", text="", image=None)` | marks a library file `ok`, `bad` or `checking` |
| `panel.unannotate(name)` | removes the note |

Limits: id of 1 to 32 `[a-z0-9_-]`; 8 cards per plugin; title 80 chars, 12 lines of 200, 6 chips of
40; image a PNG or JPEG up to 2 MB in the data folder or library. A note follows the file name.
Exceeding a limit raises `ValueError`; an unreadable `[panel]` line shows in the output.

### A game of its own

```python
api.add_game(Game("my-game", "My game", "Mine", "", (tool_one, tool_two)), icon="icon.png")
```

`Game(key, name, short, doc, tools)`; `api.add_tool("my-game", tool)` adds more.

### A radio

`api.add_radio(scheme, install, label)` lists a radio under Plugins, **Radio**; a run calls
`install(argument, log)` before its first wireless call. `install` calls
`ldn.wlan.set_factory(factory)` with an async context manager yielding an `ldn.wlan.Factory`;
`pokeldn/ldn/esp32_wlan.py` is the reference. The app runs it as `POKELDN_RADIO=myradio:`; on the
command line the argument follows the colon.

### A board firmware (1.14)

A plugin can bring its own build of the radio firmware, for a board or a screen design pokeldn does not
ship. It is listed on the Board page under the plugin's name and installed, recognised and updated like
the built-in ones.

```python
def sprite(slot, rows):          # slot: "ours", "theirs", "gift"; rows of (r, g, b, a)
    return my_colour_commands(slot, rows)

def register(api):
    api.add_firmware("my_colour", "My colour screen", "radio.bin", "ESP32-S3",
                     "Full colour on my board.", sprite=sprite)
```

| argument | what it is |
|---|---|
| `display` | the NAME in the build's `display=NAME` ([The screen](hardware_esp32.md#the-screen)): `POKELDN_DISPLAY` in lower case, letters, digits and `_`; not a built-in display |
| `name`, `summary` | the Board page's row |
| `image` | the merged image (`idf.py merge-bin`) in the plugin's folder; its version decides updates |
| `chip` | `ESP32`, `ESP32-S2`, `ESP32-S3`, `ESP32-C3` or `ESP32-C6`; an install on another is refused |
| `sprite` | optional: more DISPLAY commands after each sprite |

Build it from `firmware/esp32` and keep its serial protocol: the board is still the radio. It receives
every built-in DISPLAY command (shows, one-bit sprites, lobbies, texts) and may draw them its own way;
the sounds are the build's too. `sprite(slot, rows)` gets the sprite's own pixels, uncropped, and
returns at most 4 commands of up to 1024 bytes whose first byte, the op, is `0x80` or above. They are
sent after the SPRITE command and before its show, only to a board running this build. One that raises
or returns anything else is logged and adds nothing; the session goes on. A portable beacon's stored
screen carries no plugin commands.

### LDN networks (1.7)

`pokeldn.ldn.network` joins or hosts a network with the radio's IPv4 stack (ESP32 board or the USB Wi-Fi adapter through ldnd).

```python
with network.join(COMM_ID, keys=args.keys, password=PASSPHRASE, name="My game") as net:
    net.add_protocol(6, lambda src, dst, segment: segments.put((src, segment)))
    while not net.send_ip(6, net.host_ip, first_segment):    # False until ARP resolves
        time.sleep(0.1)
```

| name | what it is |
|---|---|
| `join(comm_id, *, keys, password, nickname, app_version, name, log, timeout)` | joins the network advertising `comm_id`; `RuntimeError` when none answers |
| `host(comm_id, *, keys, password, nickname, application_data, scene_id, app_version, max_participants, channel, protocol, log, timeout)` | opens a network consoles join |
| `Network.ip`, `.mac`, `.host_ip`, `.broadcast`, `.ssid`, `.comm_id`, `.application_data` | addresses and advertisement |
| `Network.participants` | seated stations: `.index`, `.ip`, `.mac`, `.name` |
| `Network.add_protocol(number, handler)`, `.remove_protocol(number)` | `handler(src_ip, dst_ip, payload)` per reassembled IPv4 packet, on the radio loop; UDP (17) stays the stack's; exceptions drop the packet |
| `Network.send_ip(protocol, dst_ip, payload)` | one packet, fragmented at 1500; `False` while ARP is pending |
| `Network.udp_socket(port)` | `sendto`, `recvfrom`, `setblocking`, `settimeout`, `fileno`, `close` |
| `Network.set_application_data(data)` | a new advertisement |
| `Network.error`, `.close()` | why it ended; leaves. A context manager |
| `pokeldn.ldn.radio_lost()` | why the radio left, which tells it apart from Stop |

Throughput over the board is about 0.5 MB/s.

### A battle server

A battle server runs a Scarlet / Violet raid battle for `bin/sv_host.py --raid-serve [NAME]`
([Serving the battle](sv_raid.md#serving-the-battle)). `api.add_battle_server("sv", name, factory,
label)` registers it; `factory(bootstrap, partners)` is called off the network loop with the
bootstrap bytes and the two partners' 0x158-byte records.

| member | does |
|---|---|
| `start(now)` | first frame; returns frames that moved the battle |
| `run(until)` | frames at 30/s up to `until` (at least one); same return |
| `t` | the server clock, seconds |
| `receive(slot, message)` | a 32-byte header plus body from `slot` |
| `sent(slot)` | messages queued for `slot` since the last call |
| `choose(slot)` | optional (1.15): `(move, position, boss_move, boss_position)` for a player slot the host plays; without it, that Pokemon and the boss use their first moves on each other |

Slots: 0 the program's Pokemon, 1 the boss, 2 the console, 3 and 4 the partners. An exception stops
serving and the console fights its own battle.

### Offer edits (1.10)

`api.add_offer_edit(game, edit, label="")` runs `edit(record) -> record` on every Pokemon a built-in
launcher of `game` (`frlg`, `lgpe`, `swsh`, `bdsp`, `pla`, `sv`, `za`) prepares from a file: trade
offers, queued offers, a raid partner, a Mystery Gift Pokemon remade for its receiver. The record is
the file's bytes as PKHeX reads them (`pokeldn.pokemon.RECORD_SIZES`, encrypted or not);
`SERVICE.check(game, path)` reads one. The edit returns the record to offer.

```python
def rename(record):              # FireRed: the nickname at +0x08 is outside the checksum
    out = bytearray(record)
    out[8:18] = bytes((0xC6, 0xBE, 0xC8)) + b"\xff" * 7      # "LDN"
    return bytes(out)

def register(api):
    api.add_offer_edit("frlg", rename, "Renamer")
```

| step | |
|---|---|
| 1 | the launcher's own edits (offer options, a fresh PID, a game's format) |
| 2 | each plugin's offer edit, in load order; the run logs `the plugin LABEL edited the offer` |
| 3 | PKHeX's legality check |

PKHeX's legality check is the last step of every offer, and no plugin turns it off: an edit whose
result PKHeX refuses stops the run with PKHeX's reason. An edit that raises, or returns no bytes,
stops it with the plugin's label. Edits run when the launcher reads a file, and again on a Mystery
Gift Pokemon remade during the trade.

### Packing, testing, signing and updates

```bash
python scripts/pack_plugin.py my-plugin --key ~/my-plugin-signing.pem
POKELDN_PLUGINS=~/my-plugin python -m pokeldn --plugins            # lists plugins and load errors
POKELDN_PLUGINS=~/my-plugin python -m pokeldn my-hello -- --name Blue
POKELDN_PLUGINS=~/my-plugin python gui/main.py
```

Install the generated `.pokeplugin` in the app. Use `POKELDN_PLUGINS` to try the source folder
for one process. A Python package can register through the `pokeldn.plugins` entry-point group.

`--key` signs the package and prints its fingerprint, creating a key on first use. Keep the key
private and backed up, and publish the fingerprint.

| the app sees | it |
|---|---|
| a signature that does not match | refuses the file |
| a new signed plugin | shows the fingerprint and remembers the key per id |
| an update with the remembered key | shows "Signed by the same author" |
| another key, or unsigned after signed | warns in red and asks a second acknowledgement |
| unsigned, never signed | shows "Not signed" |

| `updates` | the app reads |
|---|---|
| `https://github.com/OWNER/REPO` | the latest release's tag (`v1.3.0` or `1.3.0`) and first `.pokeplugin` |
| any other HTTPS address | `{"version": "1.3.0", "url": "https://.../my-plugin-1.3.0.pokeplugin", "page": "..."}` |

With Settings, Updates on, these are checked at start and on refresh; a newer version shows
**Update to 1.3.0**, which downloads and opens the install screen. HTTP is accepted only for
`127.0.0.1` and `localhost`.

## Language packs (1.5)

A language pack is a data-only plugin; `name` shows in Settings, App language, and `locale` is its tag.

```toml
id = "community-zh-hans"
name = "简体中文"
version = "1.0.0"
api = "1.5"
locale = "zh-Hans"
strings = "strings.toml"
```

`strings.toml` holds text values under quoted keys (`"bank.bank_676c47" = "宝可梦银行"`). Bad TOML,
non-text values and bad format syntax are refused at install; a damaged pack falls back to English.
Choosing a pack turns it on and needs a restart. A missing key uses its inline English default.
Placeholders like `{value0}` may move but keep their names and specs; `{{` and `}}` are literal braces;
a translation that fails to format uses English.

```bash
python scripts/extract_strings.py [--check]     # writes pokeldn/app/data/strings.en.toml
python scripts/pack_plugin.py examples/plugins/pseudo -o pseudo.pokeplugin
python scripts/check_language_pack.py PACK_FOLDER   # what the pack lacks against this release
```

`check_language_pack.py` lists untranslated strings and tool help, keys the release no longer has,
and translations whose placeholders differ from English; it exits 1 on a placeholder difference.

Tests check the template matches the source and refuse a key with two defaults. A pack starts as a
translated copy of the template; `examples/plugins/pseudo` is a partial pseudo-locale.

### Additional resources (1.9)

```toml
api = "1.9"
messages = "messages.toml"
templates = "templates.toml"
terms = "terms.toml"
help = "help.toml"
documents = "docs"
font_family = "Noto Sans CJK SC"
```

| entry | key | value |
|---|---|---|
| `messages` | a module's English text, verbatim | its translation |
| `templates` | `"Could not open {path}: {reason}"` | the translation with the same fields |
| `terms` | a game term (1 to 200 chars, at most 10000) | its translation |
| `help` | `"TOOL-KEY:--option"` | the flag's Advanced-tab description |
| `documents` | a folder of `guide.md` and `docs/` pages by name | |
| `font_family` | a font, at most 100 chars | the text font; CJK fallback stays |

When a plugin registers a tool, the app looks up its name, summary and each console step in
`messages` and `templates`. Unmatched text stays as supplied. For a conditional step, translate only
the text, leaving the flag and its value unchanged.

Paths stay inside the plugin folder. These translate text from game modules, PKHeX and plugins: a
message is tried whole in `messages`, then `templates`, then per sentence, then with `terms` replaced
at word boundaries. A template has 1 to 8 plain named fields separated by literal text, at most 2048
chars, matched literally, longest first, on messages up to 4096 chars; a field named `term...` or
`message...` is itself translated, to depth 4. A value that is one species, move, ability, nature,
type or ball name whole, and that no term covers, takes PKHeX's name. PKHeX names and legality
reports follow the locale for `ja`, `fr`, `it`, `de`, `es`, `ko`, `zh-Hans`, `zh-Hant` (`zh` with
`TW`, `HK`, `MO` is `zh-Hant`).
Translated pages keep the English anchors when heading counts match, else `<a id="NAME"></a>` sets
one; a front-matter `title` renames a page in the sidebar.

File names, Bank and queue summaries, GTS listings, settings, the session log, radio output and
`[done]` lines stay English. Trainer language in Settings sets the language of built Pokemon.

## The Plugin Test Kit

`examples/plugins/test_kit` adds Self-test (checks every API part, prints PASS or FAIL, leaves a Last
self-test card), Simulated session (trade steps and `[done]` lines), Fail on purpose, "Hello from a
plugin" under FireRed & LeafGreen, and the Test Kit radio, which carries nothing.

## Versions

The API is `major.level`; a plugin's `api` is the lowest it needs. An addition raises the level (a
higher need is refused with "Update pokeldn"); a removal or change of meaning raises the major. An old
major still served is listed in `DEPRECATED` with its last release; one dropped falls below
`API_OLDEST` and is refused. A plugin's own `version` only decides update, reinstall or downgrade.

| API | added |
|---|---|
| 1.0 | `add_tool`, `add_game`, `add_radio`, `folder`, `version` |
| 1.1 | `api.data`, `api.level`, `pokeldn.plugins.data_folder(plugin_id)` |
| 1.2 | `pokeldn.popup` |
| 1.3 | the program surface: builders, gift files, PKHeX and the board |
| 1.4 | Bank imports, records, destinations, offers and trade completion |
| 1.5 | language-pack plugins and string lookup |
| 1.6 | `add_battle_server` |
| 1.7 | `pokeldn.ldn.network`, `pokeldn.ldn.radio_lost`, `library` and `api.library`, `pokeldn.popup.choose`, `pokeldn.progress`, the `{keys}` token |
| 1.8 | `pokeldn.panel`, `library_sort` |
| 1.9 | language-pack messages, templates, terms, tool help, documents and font preference |
| 1.10 | `add_offer_edit` |
| 1.11 | FireRed/LeafGreen RNG: `lcg`, `rng_countdown.mon_from`, `scan`, `buffer_script.read_rng_trace` |
| 1.12 | a `Tool`'s `activity` and `variant` ([A tool's row](#a-tools-row-112)) |
| 1.13 | `run_launcher`, `pokeldn.switch.cartridge.read`, the ROM flags of `bin/frlg_mg_host.py` ([Running a launcher](#running-a-launcher-113)) |
| 1.14 | `add_firmware` ([A board firmware](#a-board-firmware-114)) |
| 1.15 | a battle server's `choose` ([A battle server](#a-battle-server)) |

## The API, version 1

| name | what it is |
|---|---|
| `api.add_tool(game, tool)` | a `Tool` under `frlg`, `lgpe`, `swsh`, `bdsp`, `pla`, `sv`, `za` or a plugin's game |
| `api.add_game(game, icon="")` | a game section |
| `api.add_radio(scheme, install, label="")` | a radio |
| `api.add_battle_server(game, name, factory, label="")` | a raid battle server (1.6) |
| `api.add_firmware(display, name, image, chip, summary="", sprite=None)` | a radio firmware for a board (1.14, [A board firmware](#a-board-firmware-114)) |
| `api.add_offer_edit(game, edit, label="")` | an edit to every offer of a built-in launcher, before PKHeX's check (1.10, [Offer edits](#offer-edits-110)) |
| `api.folder` | the plugin's folder, or None for a package |
| `api.version`, `api.level` | the API major and level served by this installation |
| `api.data` | the kept data folder (1.1) |
| `pokeldn.plugins.data_folder(plugin_id)` | the same from a script (1.1) |
| `api.library`, `pokeldn.plugins.library_folder(plugin_id)` | the library folder (1.7, [A library](#a-library-17)) |
| `Tool`, `Field`, `Game` | catalog types from `pokeldn.plugins` |
| `pokeldn.plugins.run_launcher(script, argv)` | a built-in launcher inside this run; -> its exit status (1.13) |
| `pokeldn.ldn.show_done()` | prints the trade-done line |
| `pokeldn.popup.acknowledge(title, text="", *, id, label="OK", on_ack, tone)` | a one-button pop-up; -> id (1.2, [Pop-ups](gui.md#pop-ups)) |
| `pokeldn.popup.confirm(title, text, agree, disagree, *, id, on_agree, on_disagree, on_dismiss, tone)` | two buttons; Esc or outside dismisses; -> id (1.2) |
| `pokeldn.popup.choose(title, text, options, *, id, on_choice, on_dismiss, tone)` | 2 to 8 options, `on_choice(index)`; -> id (1.7) |
| `pokeldn.progress.show(done, total, title, unit="bytes")` | a progress bar; `unit` `bytes` or `items` (1.7) |
| `pokeldn.panel.show(id, title, lines=(), *, image, chips, tone)`, `clear(id)`, `annotate(name, *, state, text, image)`, `unannotate(name)` | status cards (1.8, [Status cards](#status-cards-18)) |
| `pokeldn.ldn.network` | LDN networks (1.7, [LDN networks](#ldn-networks-17)) |
| `pokeldn.ldn.radio_lost()` | why the radio left, or empty (1.7) |
| `pokeldn.popup.cancel(id)`, `available()`, `set_dispatcher(dispatch)` | close a pop-up; whether pop-ups show; where callbacks run (1.2) |

This table and the next are the supported surface; any other import can change in any release.

## The program surface (1.3, Bank added in 1.4, language packs in 1.5, RNG in 1.11, cartridges in 1.13)

A plugin or a separate program on a pokeldn checkout can use these; `tests/test_plugin_surface.py`
resolves each.

| name | what it is |
|---|---|
| `python -m pokeldn --list`, `python -m pokeldn TOOL -- ARGS` | tool keys; a run with Settings' trainer |
| `pokeldn.app.i18n.t(key, default, **fmt)`, `select(plugin_id)` | string lookup; select a pack, or English with `""` (1.5) |
| `pokeldn.app.catalog.GAMES` | built-in games and their `Tool`s; a flag the app passes keeps its name |
| `pokeldn.pokemon.SERVICE.species(game)`, `.names(game, kind)` | species, `moves`, `items`, `bag`, `held`, `balls` as `{"id", "name"}` lists |
| `pokeldn.pokemon.SERVICE.options(game, species, trainer)` | forms, natures, abilities, items and balls for an offer |
| `pokeldn.pokemon.SERVICE.make(game, species, trainer, level, shiny, nickname, version, options)` | a legal Pokemon; -> values and `"file"` |
| `pokeldn.pokemon.SERVICE.paste(game, text, trainer)` | Showdown sets as `make` values with `errors` |
| `pokeldn.pokemon.BuilderError` | PKHeX refused or missing, with a sentence for the player |
| `pokeldn.pokemon.NATURES` | the 25 nature names by index |
| `pokeldn.gifts.load(path, game=)`, `pokeldn.gifts.save(path, gift)` | `.pokegift`, `.wc3`, `.wc8` ([Mystery Gift files](gifts.md)) |
| `pokeldn.swsh.gift_builder.KINDS`, `PRESETS`, `PRESET`, `OUTFITS` | Sword/Shield gift kinds, presets and outfits |
| `pokeldn.swsh.gift_builder.blank(**changes)`, `record(state)`, `compile(state)`, `describe(state, name)` | form state, 720-byte record, gift, player lines; `ValueError` names a bad field |
| `pokeldn.swsh.events.load()`, `by_key()`, `gift(key)` | official Sword/Shield event cards |
| `pokeldn.frlg.gift.builder.KINDS`, `PRESETS`, `PRESET`, `GIVERS`, `CARTRIDGES` | FireRed/LeafGreen kinds, presets, givers, cartridges |
| `pokeldn.frlg.gift.builder.blank()`, `compile(state)`, `describe(state, name)` | the same for a Wonder Card, News or console code; `name` gets a species by its cartridge id |
| `gui.board.ports()`, `identify(port, blink=)`, `detect_chip(port)` | serial ports and a board's `.firmware`, `.firmware_version`, `.protocol`, `.current` |
| `gui.board.download_firmware(say=)`, `image_for(kind, chip)`, `image_version(path)`, `flash(port, kind=)` | checked release images and flashing |
| `pokeldn.app.bank.library()` | the default Bank folder; listing never creates it (1.4) |
| `pokeldn.app.bank.Entry`, `Imported`, `ImportedPokemon` | Bank result types (1.4) |
| `pokeldn.app.bank.Imported.count(state)` | results in a state (1.4) |
| `pokeldn.app.bank.entries(folder=)`, `find(entry_id, folder=)`, `data(entry)` | records newest first, one or `None`, its bytes (1.4) |
| `pokeldn.app.bank.import_file(path, trainers, folder=)` | import a Pokemon file or save; -> `Imported` (1.4) |
| `pokeldn.app.bank.deposit(game, source, info, folder=)` | bank a received file; -> `Entry` or `None` if already banked (1.4) |
| `pokeldn.pokemon.SERVICE.check(game, path)` | PKHeX inspection, the `info` for `deposit` (1.4) |
| `pokeldn.app.bank.destinations(entry, trainer)`, `offer(entry, game, trainer)` | conversions per game; a converted offer (1.4) |
| `pokeldn.app.bank.edit(entry, fields)`, `remove(entry_id, folder=)` | edit nickname, level up, moves, held item; delete a record (1.4) |
| `pokeldn.app.bank.TradeSession(offers, folder=)` | the run's ordered offers (1.4) |
| `pokeldn.app.bank.TradeSession.advance(count)` | apply a cumulative trade count; `.completed` is the highest seen (1.4) |
| `pokeldn.app.received.trades_done(line)` | the count in a `[done] trade N complete` line, or `None` (1.4) |
| `pokeldn.frlg.rom.lcg.step(value)`, `.advance(value, n)`, `.distance(start, target)`, `.draws(value, count)` | FireRed/LeafGreen's `gRngValue` generator: the next state, n ahead, the steps between two, the next `count` `Random()` results and the state left (1.11, [The RNG](frlg_rng.md)) |
| `pokeldn.frlg.rom.lcg.recover_wild_state(personality, ivs, max_gap=)` | the states that build a Pokemon, IVs in stored order (1.11) |
| `pokeldn.frlg.rom.rng_countdown.mon_from(state, tid, sid)`, `.scan(state, tid, sid, frames=, want=)` | the scripted `CreateMon` a state builds: `personality`, `ivs`, `nature`, `shiny`; the shiny presses within `frames` (1.11) |
| `pokeldn.switch.cartridge.read(path, keys=)` | the GBA image in a `.gba` or a FireRed/LeafGreen game package; `ValueError` names what is wrong (1.13) |
| `pokeldn.frlg.rom.buffer_script.read_rng_trace(dump)` | the samples of a `--buffer-script rng-trace` session's `--dump-file` (1.11) |

Stop a launcher run with SIGINT to its PID, then SIGTERM after 15 s; never `pkill -f`.

## Bank integrations (1.4)

An external frontend uses `pokeldn.app.bank` and owns its own queue and processes; conversion needs
the PKHeX helper (`dotnet build -c Release services/pkhex` from source).

`trainers` maps game keys to `{ot, tid, sid, language, gender}`. Imports remember every record ever
imported. An offer leaves the Bank record in place; pass its `file` as the launcher's `--offer-file`
without `--fresh-pid`, and keep it until the run ends. Run the catalog tool's script directly, since
`python -m pokeldn TOOL` does not take an offer.

```python
from pokeldn.app import bank, received

trainer = {"ot": "ASH", "tid": 1111, "sid": 2222, "language": 2, "gender": 0}
bank.import_file("main", {g: trainer for g in ("frlg", "lgpe", "swsh", "bdsp", "pla", "sv", "za")},
                 folder="tradebox-bank")
entry = next(iter(bank.entries(folder="tradebox-bank")), None)
if entry is None:
    raise ValueError("No Pokemon available in the Bank.")
if not bank.destinations(entry, trainer)["swsh"]["ok"]:
    raise ValueError("cannot go to Sword/Shield")
session = bank.TradeSession([bank.offer(entry, "swsh", trainer)], folder="tradebox-bank")

def on_launcher_line(line):
    if (count := received.trades_done(line)) is not None:
        session.advance(count)
```

One `TradeSession` per run, in exact offer order, built offers included. Feed it confirmed counts only;
uncompleted records stay. `advance` raises `ValueError` on a bad count and can be retried after
`OSError`. File errors raise `OSError`; PKHeX failures raise `BuilderError`. `deposit` trusts
`SERVICE.check`; player files enter through `import_file`. `folder` defaults to `library()`. Set
`POKELDN_DATA` before import to isolate all files. Calls are synchronous: keep PKHeX off the UI
thread. One writer per Bank folder; a frontend beside the desktop app uses its own folder.
`TradeSession` changes only the Bank.
