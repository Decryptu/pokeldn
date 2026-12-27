---
title: Mods
parent: FireRed and LeafGreen
nav_order: 3
---
# Mods

A mod is a program that runs inside FireRed or LeafGreen on the Switch. The app's **Mods** page sends
the ones that come with it (DOOM, Linux, Kanto 3D, [Roaming Pokemon](frlg_gift.md#roaming-pokemon),
[Minecraft](frlg_gift.md#minecraft), Bad Apple!!, [Quality of Life](#quality-of-life), [Nuzlocke](#nuzlocke),
[Randomizer](#randomizer), [Survivors](#survivors), Kanto by Night, Pocket Nurse) and any `.pokemod` file. Plugins extend the app ([Plugins](plugins.md)); mods run in the game.

## Use a mod

1. Back up the save (Your save), then save in the game.
2. Pick a mod, set its options if it has some, and press Start. On the console: Mystery Gift, Wonder Cards, Friend, then POKELDN.
3. Start it from the place its page names: Mom in Pallet Town, or the PC, the game console or the TV of the
   player's house ([The PC, the game console and the TV](frlg_gift.md#the-pc-the-game-console-and-the-tv)).

A mod is written to the running copy of the game, never to the game's file, and is gone once the game is closed. After a
soft reset (A, B, START and SELECT) the small mods that were on come back by themselves. A transfer that was cut goes on
from the parts already written. To change the options of a mod the console has, send it again.

**Add a mod** or a dropped `.pokemod` keeps the file in `Documents/pokeldn/Mods`. The app shows who made it and what it
holds, and asks before keeping it. A mod is code from its author: it can change the save. The app's checks find damaged
or unsafe files, not bad intent.

**Tweaks**, the page's second tab, holds the game boosts and small game changes.

### Mods together

Eight small mods can be on the console at once. Some larger ones share the same memory:

| | small mods | Linux | DOOM | Kanto 3D | Roaming Pokemon | Minecraft | Bad Apple!! |
|---|---|---|---|---|---|---|---|
| ROM blocks | `0x718` to `0x7F7` | `0x800` to `0x9D9` | `0x9DA` to `0xBFF` | `0xF40` to `0xF6F` | `0xF80` to `0xF81` | `0xF90` to `0xFFF` | from `0xF40` |

Kanto 3D, Roaming Pokemon and Minecraft each start from the V-blank, one at a time: the last one sent works. The first two
go with the small mods, in any order. Minecraft keeps its world in the small mods' memory (`0x0203F780`): close the game
between Minecraft and a small mod.

A tweak or a boost takes the place of Kanto 3D, Roaming Pokemon or Minecraft. What pairs with them is an option of the mod,
off by default:

| Mod | Option |
|---|---|
| Roaming Pokemon | [Shiny chain](frlg_gift.md#roaming-pokemon) |
| Kanto 3D, Minecraft | No wild Pokemon |

A homebrew ROM takes `0x718` to `0xBFF`, so it goes with neither small mods, Linux nor DOOM. A Wonder Card whose menu
keeps its script at `0x0203F768` uses the small mods' memory and cannot be used with them. A boost sent after a small
mod stops it until the mod is turned on again from its place.

## Quality of Life

Each change has its own switch.

| | |
|---|---|
| Run anywhere | before the Running Shoes and indoors too |
| HMs without teaching them | the HM in the bag and its badge are enough; FLY and FLASH are in the party menu |
| Ask to use another Repel | when one runs out and the bag has more |
| Poison stops at 1 HP | on the map |
| PC boxes anywhere | R or L on the map |
| Instant text | |
| Shiny chain | off by default. A win adds 1, a catch 2; another species starts again, one that flees ends it. That species is then shiny 1 time in 1024 to 1 in 64 (chain of 30). L shows the chain, or R when L opens the PC. Not Unown |
| Show how effective a move is | beside its type; it leaves out abilities |
| Stat changes and weather | SELECT in the battle menu, once for each Pokémon and once for the weather |
| EXP for catching | what a win would give |
| EXP rate | x0.5 to x4 |
| EXP for the whole party | half or all of it for those who did not fight |
| TMs can be used again | |
| Evolve without trading | level up, holding the item if the trade asks for one |

## Nuzlocke

It asks "Start a NUZLOCKE?" once the player has a Pokémon. From then on:

- The first wild Pokémon met in an area is the only one that can be caught there: the bag refuses a ball for the others.
  Families already caught and shiny Pokémon do not count, unless their options are off. Gifts, trades and one-time battles
  are always free.
- A Pokémon that faints is moved to the last box with room, named GRAVES, after the battle. No REVIVE brings it back, and
  one taken out of its box returns there.
- A caught Pokémon gets a nickname, without the question.
- The run is over when everyone has fainted.
- L on the map tells whether the area still has its Pokémon, how many were lost, and the level limit.

The level limit (off by default) stops EXP at the best level of the next Gym Leader, then of the Elite Four. Set battle
style (off by default) keeps the game's option on SET.

The run is in the save: 24 bytes at `0x3A94` of SaveBlock1 and a bit for each species caught at `0x35E0`, which the game
never uses. Without the mod the rules are not applied, and the run goes on when the mod is sent again.

## Randomizer

The seed (0 to 9999) and the options decide everything: the same ones give the same game on any cartridge of the same
version, whenever the mod is sent.

| | |
|---|---|
| Pokémon to draw from | the first 151, or all 386 |
| Wild Pokémon | one replacement for each species of an area, about as strong; UNOWN stays |
| Starters | three that evolve, with a base total from 240 to 340; the rival keeps the one he took and evolves it |
| Gifts and one-time battles | a legendary gives a legendary; the ghost MAROWAK stays |
| In-game trades | the one asked for lives on a route |
| Trainers' teams | the same levels and items |
| Items you find | on the ground, hidden or given; key items, HMs and the MASTER BALL stay |
| Shops | balls and Potions stay; TMs only in the shop that sells TMs |
| Moves learned by level | the first ones always do damage |
| Evolutions | into something stronger of the first 151; those by trade come at level 36, those by the time of day with friendship |
| Base stats | the same six numbers in another order, the same order for a whole family |
| Types | the same for a whole family |
| Type, power and accuracy of moves | |

The last three are off by default. Which TMs a Pokémon can learn does not change. A Pokémon already caught keeps its
moves; its stats follow the new numbers when they are next worked out.

Turning the mod off at Mom puts the game's own tables back.

## Survivors

A game of its own inside FireRed and LeafGreen, after Vampire Survivors: the first Pokémon of the party against waves of
wild ones, for ten minutes, then a boss. L and R together on the map open it (an option: L and SELECT, or no buttons), and so
does the answer YES to its question. The Pokémon's level, stats and type set how it starts and its first move; nothing
happens to it or to the party.

| | |
|---|---|
| D-Pad | move; the moves fire by themselves |
| A or B | dash through the foes |
| START | pause, the build, give up |
| SELECT | other cards at a level up |

- **Level up**: three or four cards, a new move, a held item or a better level of one. Rarer ones give more. Four moves and
  four items at most.
- **Evolve**: a move at level 8 evolves in the next ball opened, if its item is held.
- **On the ground**: Poké Balls (the first is free, each costs more coins), shrines (stand in one for a bonus, call strong
  foes, or trade tougher foes for more coins), berries, magnets that call every gem. An arrow points to the nearest.
- **Bosses**: at 2:30, 5:00 and 7:30, and the last at 10:00. Once it is beaten, stop there or go on against tougher and
  tougher foes.

| move | evolves with | into |
|---|---|---|
| EMBER | CHARCOAL | FIRE BLAST |
| RAZOR LEAF | QUICK CLAW | PETAL DANCE |
| BUBBLE | MYSTIC WATER | SURF |
| THUNDERSHOCK | MAGNET | THUNDER |
| ROLLOUT | HARD STONE | ANCIENTPOWER |
| SMOG | LEFTOVERS | TOXIC |
| BONEMERANG | CARBOS | BONE RUSH |
| PSYWAVE | SCOPE LENS | SHADOW BALL |

Clearing a place opens the next and gives an item once:

| place | last boss | item |
|---|---|---|
| Route 1 | SNORLAX | RARE CANDY |
| Mt. Moon | ONIX | MOON STONE |
| Pokémon Tower | GENGAR | LEFTOVERS |
| Seafoam Islands | ARTICUNO | PP MAX |
| Cerulean Cave | MEWTWO | MASTER BALL |

A run also pays up to $5000. The option **Items and money for your game** turns the items and the money off. The coins of a
run buy upgrades for good, and SELECT gives them all back.

Coins, upgrades, best times and cleared places are in the save: 40 bytes at `0x3AAC` of SaveBlock1, which the game never
uses. They are kept once the player saves in the game. The pictures and the music are the cartridge's own.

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

`examples/mods` holds the sources of the small mods that come with the app: `nurse` is the shortest, `night` changes
colours, `qol`, `nuzlocke` and `randomizer` use options and hooks, `survivors` takes the whole screen for a game of its own. A mod of your own needs another `id`: the ones that come with the app are taken.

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
- A mod that draws many sprites puts those that matter first in OAM: a line of the screen has room for about 1210 pixels of
  them, and the last ones vanish on it ([the rule](frlg_rom.md)).
- `game->` holds the game's functions and addresses for the cartridge the mod is sent to. One build serves all twelve.
- No global variable can change. `STATE(struct ...)` gives 100 bytes, zeroed when the game starts, and 128 more for each
  further 112 KiB of code. The save moves in memory: read `*game->save1` again each time.
- `_("...")` is text in the game's letters; `\n` is a new line, `\p` a new box, `{PLAYER}` the player's name, `{STR_VAR_1}` and
  `{STR_VAR_2}` what `game->text_1` and `text_2` hold. `say()` shows it, only while `is_free()`.
- `ask(text, then)` asks yes or no, then calls `then`; `*game->script_result` is 1 for yes.
- `party_mon(place)` and `of_party(place, MON_...)` read the party.
- `option(key)` is what the player chose for an [option](#options).
- `take_keys()` hides new presses from the game. R and L open the help otherwise.

`pokeldn.h` (`pokeldn/frlg/data/mods/pokeldn.h`) lists everything there is.

### Hooks

`HOOK(name)` runs around one of the game's own functions, outside the V-blank interrupt:

```c
HOOK(running_disallowed) {              /* the game asks whether running is forbidden here */
    if (call->after) call->result = 0;
}
```

It runs twice: before the function (`call->after` is 0), when it can change the arguments in `call->r[0]` to `r[3]`, or set
`call->result` and `call->done` so that the function does not run; and after it, when it can change `call->result`.
`call->original` is the function without its hooks. Several mods can hook the same function: they run in the order of
their slots. The names, 34 of them, are in `pokeldn.h` with their arguments.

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

### Options

What the player sets on the mod's page before it is sent, at most 16:

```toml
[[options]]
key = "run"
label = "Run anywhere"
help = "From the start, and indoors too"
default = true
group = "On the map"

[[options]]
key = "rate"
label = "EXP rate"
values = ["x1", "x2", "x4"]
default = "x2"

[[options]]
key = "seed"
label = "Seed"
min = 0
max = 9999
```

`option(run)` in C is 0 or 1, `option(rate)` the place in `values`, `option(seed)` the number. `help` and `group` are
optional. From the command line: `bin/frlg_mg_host.py --mod my-mod-1.0.pokemod --mod-options run=off,rate=x4`.

A ROM that seems to use save memory is refused: on the Switch that window is the FireRed or LeafGreen save. Build
homebrew without saves. A small mod whose own code seems to use it is accepted with a warning in red; the game's own save
function does not count.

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
| `+0x240` | the options, two bytes each |
| `+0x280` | the scripts and `asm/field/mod-hook.s` |
| `+0x400` | the code |

`mod-hook.s` is copied to `0x03002980` and takes the V-blank vector. It calls the handler it found, then each mod that is on.
Starting a second mod does not install it twice.

### How a hook works

Block `0x7F8` holds `asm/field/mod-hooks.s` and an entry of 64 bytes for each function that can be hooked. The function's
first instructions become a jump to its entry, which calls the handlers of the mods that are on, then the instructions the
jump took the place of. `pokeldn/frlg/mods/addresses.py` has the functions and variables of the twelve cartridges, found by
`tools/frlg/mod_addresses.py`.

`tests/test_mods.py` runs the hook, the slots and the sessions for the twelve cartridges on an emulated CPU. Small mods run in mGBA on
French and English FireRed. Kanto by Night and Pocket Nurse work on a retail Switch.
