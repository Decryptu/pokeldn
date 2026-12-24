---
title: Mods
parent: FireRed and LeafGreen
nav_order: 3
---
# Mods

A mod is a program that runs inside FireRed or LeafGreen on the Switch. The app's **Mods** page sends
the ones that come with it (DOOM, Linux, Kanto 3D, Bad Apple!!, Kanto by Night, Pocket Nurse) and any `.pokemod` file. Plugins extend the
app ([Plugins](plugins.md)); mods run in the game.

## Use a mod

1. Back up the save (Your save), then save in the game.
2. Pick a mod and press Start. On the console: Mystery Gift, Wonder Cards, Friend, then POKELDN.
3. Start it from the place its page names: Mom in Pallet Town, or the PC, the game console or the TV of the
   player's house ([The PC, the game console and the TV](frlg_gift.md#the-pc-the-game-console-and-the-tv)).

A mod is written to the running copy of the game, never to the game's file, and is gone once the game is closed. A
transfer that was cut goes on from the parts already written.

**Add a mod** or a dropped `.pokemod` keeps the file in `Documents/pokeldn/Mods`. The app shows who made it and what it
holds, and asks before keeping it. A mod is code from its author: it can change the save. The app's checks find damaged
or unsafe files, not bad intent.

**Tweaks**, the page's second tab, holds the game boosts and small game changes.

### Mods together

Eight small mods can be on the console at once. Some larger ones share the same memory:

| | small mods | Linux | DOOM | Kanto 3D | Bad Apple!! |
|---|---|---|---|---|---|
| ROM blocks | `0x718` to `0x7F7` | `0x800` to `0x9D9` | `0x9DA` to `0xBFF` | `0xF40` to `0xF6F` | from `0xF40` |

A homebrew ROM takes `0x718` to `0xBFF`, so it goes with neither small mods, Linux nor DOOM. A Wonder Card whose menu
keeps its script at `0x0203F768` uses the small mods' memory and cannot be used with them. A boost sent after a small
mod stops it until the mod is turned on again from its place.

## Make a mod

**Make a mod** writes a folder in `Mods/Projects` with a mod that works: `mod.toml`, `mod.c` and `pokeldn.h`. Change
`mod.c`, press **Build**, and it joins your mods. **Export .pokemod** gives the file to share. The same from a source
checkout:

```bash
python -m pokeldn.frlg.mods.kit new my-mod --name "My mod" --icon heart --color pink
python -m pokeldn.frlg.mods.kit build my-mod
python -m pokeldn.frlg.mods.kit check my-mod-1.0.pokemod
```

Building needs the GNU Arm tools ([Console code](gifts.md#desktop-app)) and either clang or `arm-none-eabi-gcc`.
An assistant connected to the app can write and build a mod too ([AI assistants](ai_assistants.md)).

`examples/mods/night` and `examples/mods/nurse` are the sources of Kanto by Night and Pocket Nurse. A mod of your own needs another
`id`: the ones that come with the app are taken.

### mod.c

```c
#include "pokeldn.h"

struct Memory { u32 held; };

void mod_frame(void) {                  /* every frame */
    struct Memory *memory = STATE(struct Memory);
    u32 held = keys_held(), pressed = held & ~memory->held;
    memory->held = held;
    if (!is_free()) return;
    take_keys(KEY_R);
    if (pressed & KEY_R) {
        game->specials[SPECIAL_HEAL_PARTY]();
        say(_("Your party is healed!"));
    }
}
```

- `mod_frame` runs in the game's V-blank interrupt, after the game's own work. Keep it to a few thousand instructions.
- `mod_talk(u32 yes)` is optional: it runs once the player has answered the mod's question.
- `game->` holds the game's functions and addresses for the cartridge the mod is sent to. One build serves all twelve.
- No global variable can change. `STATE(struct ...)` gives 100 bytes, zeroed when the game starts, and 128 more for each
  further 112 KiB of code. The save moves in memory: read `*game->save1` again each time.
- `_("...")` is text in the game's letters; `\n` is a new line, `\p` a new box. `say()` shows it, only while `is_free()`.
- `take_keys()` hides new presses from the game. R and L open the help otherwise.

`pokeldn.h` (`pokeldn/frlg/data/mods/pokeldn.h`) lists everything there is.

### mod.toml

```toml
schema = 1
id = "my-mod"
name = "My mod"
version = "1.0"
author = "me"
summary = "One line for the list"
description = "More, for the mod's own page."
icon = "heart"
color = "pink"
screenshots = ["one.png"]
controls = [{ press = "R", does = "Heal your party" }]

[program]
kind = "resident"
source = "mod.c"
question = "Turn My mod on?"
```

| key | takes |
|---|---|
| `id` | 2 to 40 lowercase letters, digits and dashes; an update keeps it |
| `name`, `summary` | 20 and 90 characters |
| `version` | numbers and dots |
| `icon` | a name of the icon library: the **Make a mod** picker shows them all; from [Pixelarticons](https://pixelarticons.com) (MIT) |
| `color` | `blue`, `teal`, `green`, `yellow`, `orange`, `red`, `pink`, `purple` or `silver` |
| `place` | `person` (default), `pc`, `console` or `tv` |
| `cartridges` | the game codes it runs on; all twelve when left out |
| `screenshots` | up to 6 PNG files of at most 1 MB and 2048 pixels a side |
| `controls` | up to 12 |
| `author`, `description`, `homepage`, `license`, `minutes` | optional |

`[program]`:

| `kind` | the program |
|---|---|
| `resident` | a small mod: C built by the kit, up to 896 KiB, runs beside the game |
| `rom` | a whole Game Boy Advance homebrew ROM (`file = "program.gba"`), up to 4.9 MB; the game restarts into it |
| `gift` | a `.pokegift` |

`question`, `on`, `off` and `gone` are what the game says, two lines of 36 characters each.

A ROM that seems to use save memory is refused: on the Switch that window is the FireRed or LeafGreen save. Build
homebrew without saves.

## The .pokemod file

A ZIP with `mod.toml`, the program, the source, the screenshots, and `README.md` and `LICENSE` when there are any. At most
32 files, 6 MB each, 12 MB in all, with plain names and no folders. Nothing is extracted. The same folder gives the same
bytes.

### Share through a source

A plugin source ([Sources](plugins.md#sources)) can list mods. The Mods page shows them under **From your sources**.

```bash
python scripts/plugin_source.py my-mod-1.0.pokemod -o pokeldn-source.json --name "My mods" \
    --download "https://github.com/me/my-mods/releases/download/{id}-{version}/{file}"
```

## How a small mod runs

A slot is 28 blocks (112 KiB) of ROM that is `0xFF` on the twelve cartridges, and 128 bytes at `0x0203F780`. A longer mod
takes several in a row. The kit links the code twice, `0x100000` apart, to find the words that are addresses; the app moves
them to the slot the mod gets. The host reads the slots first: a mod already there keeps its place, a new one takes the
first free.

| in the slot | |
|---|---|
| `+0x000` | `PKMD`, the entries, the memory's address, the mod's word (CRC-32 of its id) |
| `+0x020` | `struct Game` for the cartridge |
| `+0x200` | the scripts and `asm/field/mod-hook.s` |
| `+0x400` | the code |

`mod-hook.s` is copied to `0x03002980` and takes the V-blank vector. It calls the handler it found, then each mod that is on.
Starting a second mod does not install it twice.

`tests/test_mods.py` runs the hook, the slots and the sessions for the twelve cartridges on an emulated CPU. Small mods run in mGBA on
French FireRed. None has run on a retail Switch yet.
