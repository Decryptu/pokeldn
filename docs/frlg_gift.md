---
title: Mystery Gift
parent: FireRed and LeafGreen
nav_order: 2
---

# Mystery Gift

FireRed/LeafGreen Mystery Gift over Friend accepts a Wonder Card, a delivery script, Wonder News, a
visiting Battle Tower trainer, and a Pokemon straight into the party, with no Pokemon Center. The
Mystery Event VM and native ARM code are on [Code on the console](frlg_rom.md).

## The session

The console's client boots with `{CLI_RECV, MG_LINKID_CLIENT_SCRIPT}, {CLI_COPY_RECV}`
[mystery_gift_scripts.c:15] and executes any `MysteryGiftClientCmd` array it receives
[mystery_gift_client.c:87].

    console joins  ->  SEND_PLAYER_IDS  ->  LinkPlayer block exchange  ->  one standby barrier
      server -> CLIENT_SCRIPT (sClientScript_SendGameData, 32 B)
      client -> GAME_DATA     (MysteryGiftLinkGameData, 96 B)   -- validated, card flag compared
      server -> CLIENT_SCRIPT (sClientScript_SaveCard, 48 B)
      server -> CARD          (struct WonderCard, 332 B)
      server -> RAM_SCRIPT    (1024 B: the delivery bytecode, zero-padded)
      client -> READY_END     (1024 B)
    close-link handshake  ->  disconnect

### Framing rules

- Size 0 means 1024 [mystery_gift_link.c:55]; `SVR_COPY_SAVED_RAM_SCRIPT` never sets
  `ramScriptSize` [mystery_gift_server.c:275], so the RAM script and READY_END are full 1024-byte
  messages. The CRC covers the padded buffer.
- Block pacing has no acknowledgement: `SEND_BLOCK_INIT` is ignored unless the receiver's slot is
  `RECV_STATE_READY` [link_rfu_2.c:1146]. `MysteryGiftTiming.inter_block_gap_frames` is 36; a dropped
  block leaves the console waiting forever. A payload the client calls over several frames holds the
  slot that long: a server sends such a message with `after`, the frames the console stays busy once
  its last block is out. The next message's header block may land in that time; the host holds its
  second block until the console is free.
- Stalls while the console sends follow
  [the mirror rule](frlg_link.md#row-one-of-the-parents-table-is-the-consoles-own-command-mirrored-back).

## Running it

    (them) Mystery Gift -> Wonder Cards (Recevoir) -> Friend (Ami), wait on the search screen
    (you)  POKELDN_RADIO=esp32:auto ./.venv/bin/python -u bin/frlg_mg_host.py --live --phy auto \
               --keys PROD_KEYS --gift beast-cutscene --flag-id 1005
    (them) join the host when it appears; YES on the replace-card prompt if one shows

Radio setup: [The ESP32 radio](hardware_esp32.md). One console per run; the host stops once it has
left LDN ([Host implementation](frlg_host.md)). `tests/test_mystery_gift_flow.py` and
`tests/test_mystery_gift_end_to_end.py` model the console's receive path.

`--save-to-board` stores the gift on the ESP32 board instead and exits; powered from any USB
charger, the board then plays this session itself for every console that joins, one at a time,
with each cartridge's own bytes ([A host image](hardware_esp32.md#a-host-image)).

    (you)  POKELDN_RADIO=esp32:auto ./.venv/bin/python -u bin/frlg_mg_host.py --live \
               --keys PROD_KEYS --gift celebi --save-to-board

## What the link can carry

Three of the 22 client instructions [include/mystery_gift_client.h:18] execute something:

| instruction | what the console does |
|---|---|
| `CLI_SAVE_RAM_SCRIPT` (17) | stores a field script; it runs on the next NPC interaction |
| `CLI_RUN_MEVENT_SCRIPT` (15) | runs a Mystery Event bytecode script (17-opcode VM) |
| `CLI_RUN_BUFFER_SCRIPT` (21) | `func = (void *)gDecompressionBuffer; func(&param, gSaveBlock2Ptr, gSaveBlock1Ptr)`; up to 1024 bytes of ARM |

## The one RAM script slot

A console holds a Wonder Card or a bound RAM script, never both. `ValidateSavedWonderCard` ends in
`ValidateRamScript` [mystery_gift.c:186], which requires `RAM_SCRIPT_MAGIC`, map `MAP_UNDEFINED` and
`objectId == 0xFF` [script.c:538]; the field runs one only at the coordinates of the object talked to
[field_control_avatar.c:458]. `CLI_SAVE_RAM_SCRIPT` writes MAP_UNDEFINED/0xFF [script.c:578]; the
Mystery Event VM's `initramscript` writes real coordinates. With a bound script the card stays in the
save but the menu hides it and GameData reports `flagId` 0 [mystery_gift.c:349].

The next Wonder Card rebinds the slot and the card comes back; a buffer script leaves the slot
alone. A card rewrites SaveBlock1 +0x32E0 (card) and +0x361C (RAM script), one sector, nothing in
SaveBlock2.

The save itself can carry the same pair: `pokeldn/frlg/save/save_inject.py` writes a valid card and
a RamScript into a raw save (`inject_gift`, `build_ram_script_struct`), so a save imported over a
Wonder Card runs the script at its NPC with no live host. The script's `callnative` opcode reaches
guest ARM, and the `resident-save` gift uses it to bind MOM's loader.

`ramScript.checksum` is `CalcCRC16WithTable` over 1000 bytes, the 999 declared and one zeroed
padding byte [script.c:500] (`CalculateRamScriptChecksum` `0x0806D43C` BPRE, `0x0806D5A0` BPRF). A
slot whose CRC covers 999 bytes is wiped the first time its object is talked to [script.c:526].

## The gift catalogue

`--gift NAME`; `--help` lists flag ids (1000..1019). Only the held card matters: the same id means
"already has this card" (`MysteryGift_CompareCardFlags`). A console already holding the card takes
a Mystery Event gift alone, with no prompt.

| gift | what it does |
|---|---|
| `beast-cutscene-share` | the repeatable legendary-beast cutscene; the default demo card |
| `celebi` | the composed level-50 Celebi card |
| `porygon-tm-gift` | a Porygon card, a Clefairy scene, TM29 Psychic then TM46 Thief |
| `solrock-stamp` / `lunatone-stamp` | the two halves of one Stamp Rally card |
| `altering-cave` | the official Altering Cave event, ported |
| `wish-egg`, `pokepark-egg`, `pc-japan-egg` | the official distribution eggs |
| `event-pokemon` | a Gen 3 distribution Pokemon, straight into the party |
| `starter-egg` | an egg of one of the nine first partners, drawn by `random` |
| `rare-berries` | an Enigma, a Lansat and a Starf Berry, one stage each |
| `national-dex` | `EnableNationalPokedex` (special 367) unless `FLAG_SYS_NATIONAL_DEX` (`0x840`) is set |
| `rare-candy` | five Rare Candies |
| `box-swablu`, `box-zigzagoon`, `box-skitty`, `surf-pichu` | the Pokemon Box Ruby & Sapphire bonus eggs |
| `nature-mint`, `pc-anywhere` and 42 more | the GB-Link Team cards |
| `battle-count-card` | the official Battle Count Card |
| `visiting-trainer` | a Battle Tower trainer as ident 26 (FireRed only) |
| `mystery-event-probe` | `givenationaldex; setstatus 42; checksum`, the VM's self-test |
| `mystery-event-celebi` | `givepokemon`: a Lv30 Celebi holding mail, straight into the party |
| `mystery-event-npc` | `initramscript`: binds a field script to the Pallet Town fat man |
| `rng-seed-reader`, `rng-rate-probe`, `rng-shiny-hunt`, `rng-mon-hunt`, `rng-mon-hunt-both`, `rng-mon-hunt-log` | see [the RNG](frlg_rng.md) |

### The legendary beast

A deliveryman gives the Lansat and Liechi Berries and a Master Ball, then starts a repeatable
level-65 battle: Suicune for a Bulbasaur save, Entei for Squirtle, Raikou for Charmander.

### Porygon TM gift

A Porygon-icon card and a Clefairy sprite three tiles right of the player give TM29 then TM46 at
separate checkpoints. Default flag id 1007; the viewer shows `flag_id % 100`.

### The Stamp Rally

Two events share one `SUN AND MOON RALLY` card (Claydol icon, two stamp slots, flag id 1006), in
either order. Each stamp gives a level-30 Solrock or Lunatone; both give a level-50 Celebi.

| state | meaning |
|---|---|
| `VAR_MYSTERY_GIFT_1` | Celebi completion cursor |
| `VAR_MYSTERY_GIFT_2 = 0/1/2` | Solrock absent / active / received |
| `VAR_MYSTERY_GIFT_3 = 0/1/2` | Lunatone absent / active / received |
| `FLAG_MYSTERY_GIFT_DONE` | rally completion |

```text
matching = saved flag ID == distribution flag ID and max stamps == 2 and icon species == CLAYDOL
if no card:                install shared card + delivery script + selected stamp, run activation
else if not matching:      offer the toss prompt; on accept, install as above
else if stamp species or ID already exists:   HAS_STAMP
else if neither slot empty:                   NO_ROOM_STAMPS
else:                      save the stamp, run activation, STAMP_RECEIVED
```

The activation is a Mystery Event wrapper. `IsStampInMetadata` [mystery_gift.c:272] rejects a
colliding stamp; `CLI_SAVE_STAMP` writes only `cardMetadata.stampData` [mystery_gift.c:307].

### Altering Cave

The official script [data/mystery_event_msg.s:325] adds 1 to `VAR_ALTERING_CAVE_WILD_SET` (0x4024,
SaveBlock1 + 0x1048), wrapping at 10; values 9 and above read table 0 [wild_encounter.c:192].

| var | species | | var | species |
|---|---|---|---|---|
| 0 | Zubat | | 5 | Aipom |
| 1 | Mareep | | 6 | Shuckle |
| 2 | Pineco | | 7 | Stantler |
| 3 | Houndour | | 8 | Smeargle |
| 4 | Teddiursa | | | |

### Distribution eggs

Three Japanese distributions, from GB-Link-Switch-LDN's `web/js/gift/official.js`. The card picks one
egg with `random` [scrcmd.c:455]; it gets the distribution's moves, the fateful-encounter bit and met
location 0xFF. A full party refuses before the draw.

| card | eggs |
|---|---|
| `wish-egg` (Pokemon Center New York) | Chansey, Drowzee, Exeggcute, Farfetch'd, Kangaskhan, Lickitung; each knows Wish |
| `pokepark-egg` (PokePark Market Fantasia) | Cacnea, Corphish, Corsola, Igglybuff, Minun, Pichu, Plusle, Psyduck, Skitty, Spinda, Spoink, Surskit, Taillow, Whismur, Wynaut |
| `pc-japan-egg` (Pokemon Center Japan) | Bellsprout (Teeter Dance), Meowth (Petal Dance), Oddish (Leech Seed), Poliwag (Sweet Kiss) |

### Cards every GBA title shares

`wonder_card_events.gba_cards(rules)` builds the cards FireRed, LeafGreen and Emerald all offer:
`master-ball`, `rare-candy`, the three distribution eggs, `starter-egg`, `rare-berries`, `national-dex`,
`battle-count-card` and the four Pokemon Box eggs. The battle count and national dex cards take their
special and flag numbers from `rules` (`GameRules`); the rest compile under either game's numbers as
they are. `pokeldn.frlg.gift.builder.GBA_CARDS` and `EVENT_PRESETS` are the app's presets for them,
which [Emerald's gifts](rse_gift.md) list too.

| Pokemon Box egg | moves [PKHeX EncountersWC3] |
|---|---|
| Swablu | Peck, Growl, False Swipe |
| Zigzagoon | Tackle, Growl, Tail Whip, ExtremeSpeed |
| Skitty | Growl, Tackle, Tail Whip, Pay Day |
| Pichu | ThunderShock, Charm, Surf |

Each egg is a fateful encounter met at location `0xFF`, as `GiveEgg` writes it.

### Event Pokemon

`--gift event-pokemon --event-pokemon NAME` sends a Gen 3 distribution made by PKHeX.Core,
legality-checked, through the Mystery Event `givepokemon` when the card is saved. A full party answers
status 3 and the card can be received again. The default is the WISHMKR Jirachi.

`NAME` is trainer name and species from `EncounterGift3` (non-egg, non-Japanese, by its PID/IV
method): `WISHMKR Jirachi`, `CHANNEL Jirachi`, `RUBY Zigzagoon`, `SAPHIRE Zigzagoon`, `Aura Mew`,
`MYSTRY Mew`, `DOEL Deoxys`, `SPACE C Deoxys`, `ROCKS Metang`, every `10 ANIV` species, and the
European `10ANNIV`, `10JAHRE`, `10ANNI` and `10ANIV` releases; `--language` picks among languages. The
GameCube gifts that transfer to a GBA game come from PKHeX's Colosseum and XD tables, found by
species: `MATTLE Ho-Oh`, `DUKING Plusle`, `Colosseum Pikachu`, `AGETO Celebi` (both Japanese),
`XD Eevee`, `XD Chikorita`, `XD Cyndaquil`, `XD Totodile` and `XD Lugia`.

Two PKHeX generation traps, handled in `services/pkhex`:

- `SAPHIRE Zigzagoon` (`BACD_RBCD`) is generated from `RUBY`'s fixed seed `0x00D5` and fails
  `PIDTypeMismatch`; the helper scans the 256 eight-bit seeds, of which 103 are valid.
- A random trainer id and secret id fail an XD gift about 37% of the time ("not obtainable from any
  RNG seed"); the helper draws them from two consecutive `XDRNG` steps, as XD makes a save.

The card is build-independent; `tests/test_frlg_english_cartridges.py` runs it through each
cartridge's `RunMysteryEventScript`.

### GB-Link Team cards

The GB-Link Team's custom cards (GB-Link-Switch-LDN `cards/`, GPL-3.0) are a Wonder Card plus a RAM
script that calls THUMB code through `callnative`. Sources are in `vendor/gblink-cards/`;
`scripts/gen_team_cards.py` builds `pokeldn/frlg/data/team_cards.json`, reproducing all 44 of their
`BPRE 1.10` payloads byte for byte, and `team_cards.py` registers each id without `custom-`.
`starter-egg`, `rare-berries` (items 173-175) and `national-dex` (`FLAG_SYS_NATIONAL_DEX` 0x840) are
rebuilt with the composer.

| group | cards |
|---|---|
| change a Pokemon | `nature-mint`, `ability-capsule`, `poke-ball-changer`, `pokemon-gender`, `nickname`, `stat-judge`, `hidden-power`, `hidden-power-type`, `ev-training`, `friendship`, `pp-max`, `max-conditions`, `pokerus`, `unown-letters`, `trade-evolution`, `espeon-umbreon`, `move-tutor` |
| per-frame hooks | `speed-2`, `speed-3`, `speed-4`, `speed-0-75`, `speed-0-5`, `fast-text`, `travel-anywhere`, `pc-anywhere`, `hm-moves`, `reusable-tms`, `physical-special-split`, `exp-share`, `shiny-hunting`, `roamer` |
| other | `no-encounters`, `legendary-respawn`, `instant-eggs`, `gift-box`, `pocket-casino`, `gift-ribbons`, `trainer-ids`, `gender-swap`, `rival-name` |
| event Pokemon | `box-eggs`, `colosseum-pikachu`, `ageto-celebi`, `mattle-ho-oh` (command line only; the app lists the shared Pokemon Box eggs and PKHeX's event copies) |

Differences from their build:

- All twelve revision `0x0A` cartridges: `vendor/gblink-cards/symbols.json` holds the 167 addresses
  per ROM, `tests/test_team_cards.py` checks them, and each script checks the header's game,
  language and revision ([The cartridge maps](frlg_rom_map.md#the-international-revision-0x0a-cartridges)).
- The relocated script (996 bytes) and menu list (80 bytes) live at `0x0203F768` and `0x0203FB50`,
  below the data of the resident hooks ([Where a payload can live](frlg_rom.md#where-a-payload-can-live)).
- Hooks run at `0x03002B00` and call `VBlankIntr`, like pokeldn's own, so a hook card and a game boost replace each
  other and a failed link does not freeze the game. Their state is at `0x0203FF60`.
- Ids above 1019 have no `sReceivedGiftFlags` bit; the registry sends 1000 + id mod 20.
- `hm-moves` and `physical-special-split` texts are shortened to fit 995 bytes.

Every card runs bound to Mom under mGBA on all twelve cartridges. On the other game's cartridge a
payload answers "This gift doesn't work with this version of the game." ("Wrong game." in Japanese).
`colosseum-pikachu` and `ageto-celebi` carry Japanese trainer names, drawn as dots on a European
cartridge.

### The Battle Count Card

`MysteryEventScript_BattleCard` [data/mystery_event_msg.s:162] gives a POTION at exactly three
`GET_CARD_BATTLES_WON` (special 390); the port gates on its own var, so it repeats. The counters advance
only if the u16 after the 96-byte trainer card equals the held card's flag id
[union_room.c:1777] (`frlg_trade_host.py --card-flag-id N`).

| what increments | where | the rule |
|---|---|---|
| `numTrades` | a completed trade [trade_scene.c:2609] | a trainer id the card has not counted |
| `battlesWon` / `battlesLost` | a cable club battle [cable_club.c:792] | the same, 5 ids per stat |

Union Room battles count nothing; only [the colosseum](frlg_link.md#the-cable-club-colosseum) does.
The counters sit at SaveBlock1 + 0x3434 with no CRC [mystery_gift.c:490]:

    0x3434: 0000 0000 0100 2300     trades 1, icon 35 (CARD_TYPE_LINK_STAT)

A `CARD_TYPE_GIFT` card stays at zero even when the special runs.

### The visiting trainer

`CLI_RECV_EREADER_TRAINER` (18, ident 26) copies the buffer into
`gSaveBlock2Ptr->battleTower.ereaderTrainer` [mystery_gift_client.c:233]. The struct is 188 bytes
[global.h:286]:

    0x00 u8  unk0                  0x10 u16 greeting[6]            0x34 BattleTowerPokemon party[3]
    0x01 u8  trainerClass          0x1C u16 farewellPlayerLost[6]  0xB8 u32 checksum
    0x02 u16 winStreak             0x28 u16 farewellPlayerWon[6]
    0x04 u8  name[8]
    0x0C u8  trainerId[4]

Valid when the first 46 words are not all zero and the u32 is their sum [battle_tower.c:1354,
:1384]. The old woman in `SevenIsland_House_Room1` then offers a repeatable 3v3 built by
`CreateBattleTowerMon` [battle_tower.c:928]; no level rule or banlist applies. FRLG shows five name
bytes [battle_tower.c:1343]. `--gift visiting-trainer` sends card, RAM script and trainer together;
with the same card held, the trainer alone.

### Kanto 3D

`--kanto3d` writes three 3D views of the live overworld (`asm/rom/kanto3d*`, 75 KiB, 19 blocks) to
`0x08F40000`, installs `asm/resident/kanto3d-hook.s` and binds Mom's RAM script. It is gone when the
game is closed. The hook runs after the game's V-blank handler and hands over to the ROM tail.

| Keys in the field | View |
|---|---|
| R+B | leans the camera back 27 degrees, then 40, then flat; the game goes on under it |
| R+SELECT, or a talk with Mom | the camera swoops to the player's eyes: first person |
| R+START | flies over the map |

| Key | First person | Flyover |
|---|---|---|
| Up, Down / Left, Right | walk / turn | fly / turn |
| L, R | step sideways | fly sideways |
| A | talk, read, use what is in front | climb |
| B | run | descend |
| SELECT | show or hide the map | show or hide the map |
| START | back to the field | land; the player has not moved |

**Tilt** (`kanto3d-tilt.h`). The field's backgrounds become two affine ones and HBlank DMA gives each
scanline its scale and origin; sprites are projected and scaled. Battles, menus, doors, map edges and
dialogue work under it. It goes flat by itself while something needs what it borrows: a window whose tiles
it holds, a scanline effect on DMA0 (the circle of light in a dark cave), and a field move's cut-in or
a script's Pokemon picture, both unpacked to `gDecompressionBuffer`. It returns when the script lets go of the player.
Map tiles that make the same picture share one: Lavender Town has more combinations than the 227 an affine
background has room for. Where they run out, the metatiles nobody can stand on or in front of go to the other
background, which has 144; the start then takes 125 frames instead of 83. A tile that still finds no room looks like
one with the same number, else with the same palette, and is never black. Drawing a row of tiles stops 64 lines before the
HBlank DMA needs its table; when it did not, single frames of garbage showed in Saffron and Lavender Town.

**First person** (`kanto3d.c`). Doors, stairs, exit mats and map edges are walked through by the 2D game,
out of sight: the last picture stays up across a map edge, the screen stays black through a door, and 3D
resumes. A scene that starts on the other side is shown in 2D, and 3D resumes after it. So is one that waits for a
step on a tile (`coordEvents`) or that the map runs by itself (`MAP_SCRIPT_ON_FRAME_TABLE`): the player is stopped
there and the script handed to the game.

`gCamera.active` stays set from a map edge to the next step in 2D. `UpdateObjectEventsForCameraUpdate`, called on
the way out of 3D, then moves everyone by a map's length again. A version that did not clear it put the player
among the trees of Route 1, unable to move (seen on a console, below).

The lower half of a building's picture stands upright and the rest leans back as its roof.
The game only draws fronts. A side is made from the end tile of the front (`skin_walls`): the tile as it is up to the
first column that is only wall, that column stretched along the side, and the tile mirrored at the far end. The
column is the one whose colours are most common in the tile and change least sideways; green ones do not count, and grass at the foot of that column is painted over with the wall above it. A back has
its two end tiles, and the west one's column between them, so it has no door and no windows. Hedges and other
pictures with holes, fences, trees and furniture keep their own picture on every side, and so does the flyover.
Trees are whole pictures that face the viewer, with their shade on the ground, the yellow ones of Berry Forest too, and the
Safari Zone's, whose map shows few of them whole: crown, trunk and bushes come from different ones; what
is under them is the grass found beside trees, not the pier or the paving next to one; tall grass and flowers stand on
it, up to four tiles away; open water drifts. People are where the game's own copy of the map's list
(`SaveBlock1.objectEventTemplates`) has them, with the picture their variable names if they have one.

The Safari Zone's round bushes stand one by one, without the grass in their picture, and so does the fence before a tree. The
flowers of Viridian Forest and Berry Forest are drawn on a net of leaves in 2D; here they have stalks, and leaves at their foot.

Fronts are flat. An open doorway (behaviour 0x60 under a wall) and the lower ends of a gym's front are cells the game lets
one walk on, and earlier versions drew them as notches as deep as a tile. The front now goes on there. The doorway is
walked through; the gym's ends hold whoever comes from outside, and let out a player who was standing there.

Walls show through the gap under a tree's crown. Walls more than seven tiles away keep the shade of their side,
except in caves, whose colours are too few for it.

What no rule tells apart from a wall seen from the south is looked up in `kanto3d-odd.h`: 479 metatiles, by a
hash of their eight entries, so that a tileset's numbers can be shared. Chairs and stools stand and can be walked onto; fences,
signs and hedges are no part of the wall behind them; rails and ledges that run north are thin and show their
side; the roof over Vermilion's quay is over the path; Celadon's fountain is one picture. Rock,
outdoors, in caves and on Mt. Ember, is a wall two metatiles high, three where more rock is behind it, with the same face
on every side and a top that leans back. The bushes of Celadon's gym stand one by one. The tiles of a doorway do not count as
ground, or the walls that share its bricks would have holes.

A column of the picture has room for six pieces of wall. One that finds none hides nothing either, and a roof with a
ragged top hides only from where it is solid: a row that nobody draws would show the picture before.

Floors have 54 textures. The metatiles nearest to the player get them, and farther ones share that of the
closest colour, dealt again every three steps; Vermilion has up to 118 kinds within 16 tiles. The versions
before this one emptied the table while it was in use, and showed other floors in towns after a few steps.

*Talking* (`kanto3d-talk.h`). A script is read before anything is run. If all it does is test and
set flags and variables, show texts of letters and names, play a sound, turn the speaker or tell the Fame Checker,
the texts come up over the 3D picture in the game's own font, and what it sets is written through the game's
routines once all is said. Any other (shops, nurses, questions, items, moving scenes, rematches) is left to the 2D game: the player is put in front of it, A is pressed, and
3D resumes when the field is idle. A script Mystery Gift bound to that person counts as another. Read off English FireRed,
1052 of its 2103 people and signs talk in 3D with every flag clear, 1109 with every flag set. The Japanese
cartridges have another font and always talk in 2D.

*Wild Pokemon and trainers.* A step on ground with encounters is one in 12 to leave for the field, not within
four steps of the last, under a Repel, or before the first Pokemon. There `StandardWildEncounter` is asked
until it starts a battle, so which Pokemon it is, and its level, are the game's. Trainers who only ever look one
way and have not lost yet get their battle when the player steps into their sight; those who look around do
not. 3D resumes where it was left.

*Battles* (`kanto3d-fight.h`). The game's own, fought where the player stands. The battle engine fills video memory
and leaves 18 to 19 KB of heap, so nothing can be cast while it runs. The place is drawn once, on the way out of first
person: 288x112 pixels, one ray a pixel, with the horizon and the eye where the battle's sprites have them. The view
first turns to the roomiest of eight directions; what stands within 4.5 tiles and who stands within eight are left out,
since the fighters go there. In a building the view goes back from a near wall, as far as there is floor behind the player:
the wall would be left out too, and the black round the room seen. On the water it turns to where there is most water.
While a wild Pokemon's picture is made the screen flashes, as it does before the game's battles.
The picture becomes 504 tiles in three palettes, which is what the battle's scenery on BG3 has [battle_bg.c, `LoadBattleTerrainGfx`], and the console writes it to ROM blocks `0xF70` to `0xF74` with `swi 0x48`.
The menus and some moves wipe or replace the scenery, and the game loads its own again after them: a checksum of the
tile map (`0x0600D000`) tells whose is there, and the picture goes back over the game's.

The camera moves for real while the player chooses: under a camera that goes sideways and turns to keep something in
its middle, a row of floor shifts by what is linear in how far it is under the horizon, and so do the fighters on it.
HBlank DMA0 gives each scanline of BG3 its shift. The camera leans down for the choice of a move, and is back in the
middle for the move itself. A move that uses DMA0 has it. What a move does to palettes 2 and 3
[`GetBattlePalettesMask`] is read off two colours nobody sees and done to the third palette too.

A picture is taken for a wild Pokemon, a trainer whose sight is stepped into, a trainer or gym leader one talks to, and
a script that comes to `trainerbattle_no_intro`, `trainerbattle_earlyrival` or `setwildbattle`: their bytes are looked
for in the 620 that follow the start of a scene waiting for a step, 300 for a talk. Battles from the 2D or tilted
field, from flight, and those of a scene that starts by itself have the game's scenery. So does every battle where
`swi 0x48` writes nothing, a plain mGBA for one: the picture is read back first.

**Flyover** (`kanto3d-fly.h`, `kanto3d-voxel.c`). The map is a height field of 8x8 cells per metatile, 255
different metatiles at most. Buildings have textured walls on their four sides and a roof with eaves, trees
are domes, fences and signs thin sheets. 30 of the 65 maps of group 3 that were counted need more than 255
(Saffron 555, Celadon 496): the ones closest in height and colour share, so some details there are another
building's. No wild encounter or trainer battle starts in flight. Both 3D views show a dark cave lit.

The views borrow memory the idle field does not use and put it back: the largest free block of the
heap, `gDecompressionBuffer`, 4 KiB of `gLink` and `0x7A0` bytes of `gRfu`'s packet queues in IWRAM. First person also takes the `0x800` bytes of
`gDma3Requests` (`0x030000C8` on all 12 cartridges) and holds `gDma3ManagerLocked`, the byte after them, at 1:
the game's V-blank handler would run what is there as copies and clear it.
The tilt holds 41 KB of the heap and the first 13 KiB of VRAM, whose tiles it keeps in that block.
The stack must stay above the sound driver: an earlier build with larger stack buffers crashed the
English cartridges only, whose variables sit `0xB0` higher. Another froze in Pewter City when the compiler gave the
entry point and first person a frame each; the views are `noinline` now, and a test limits the depth.

Measured 2026-12-23 on this version, in mGBA only, on French FireRed, against the version before:

- First person on 59 places in four directions: 42.7 to 42.95 pages a second, worst 23 both. Only the seven views with
  forest flowers changed. The gain is `span` and what draws near walls compiled for speed. The Safari
  Zone is slower, for one sees between its trees: 12 views went from 49.5 to 42 a second, the slowest from 36 to 28.
- No pixel left unpainted: 236 views, 552 along random walks, 145 along random walks in the Safari Zone.
- From a wild Pokemon to its battle: the last picture stood still for 42 to 49 frames, then flashed for 32. It flashes from
  the first frame now, and falls into the dark over 64 frames instead of 48, since the game takes 84 there. The whole is as long.
- Wild battles on 24 maps, seven on the water, 15 trainers in eight gyms: the picture was taken and shown. In
  Pewter's gym a black band ran behind the fighters, and one of the seven on the water was fought on a lawn; not any more.
- The lowest the stack was seen is `0x03007774`, `0x03007768` before.
- This version has not been on a console.

Measured 2026-12-22 on the version before it, in mGBA only, on French FireRed, against the version before:

- First person on 59 places in four directions: 39.2 to 42.7 pages a second, worst 19 to 23. A page takes 414,000 cycles
  for 456,000. The loop that places the columns of a wall is in assembly now (`place_run`), a texel of a wall is read
  once for all the rows it covers, and a floor's takes two instructions less.
- Pixels nobody painted, found by filling both pages with a colour not in use: 157 in 7 of these 236 views, and 251 in 20
  of 576 along random walks; none in either now (236 and 582 views).
- Tilt on eight maps, standing and walking: Lavender Town had 72 and 157 frames with black patches, none now. The black
  round the harbour of Cinnabar is the map's edge.
- The flyover's speed is the same, 20.7 pages a second on 30 maps.
- The lowest the stack was seen is `0x03007768`, `0x0300765C` before.
- That version has not been on a console.

Measured the same day on the version before that, in mGBA with `swi 0x48` added, with a copy of the save from the console run below:

- A wild battle on 108 maps of groups 1 to 3, random keys until one starts, then A until it ends: the picture was
  taken and shown, and the player was back in the field, on all of them. On 66 more no battle came in 2500 frames.
- Seen on French FireRed: Brock, a trainer who steps up, a double battle, the rival in Silph Co., Snorlax, surfing; bag
  and party and back; Psychic, Hyper Beam, Earthquake, Surf, Fly, Solar Beam; a win and a whiteout. A wild battle on
  Route 1 on all 12 cartridges, the Japanese ones from a new game.
- The picture takes 38 to 47 frames, during which first person stands still. The stack stays `0x180` bytes above the
  sound driver in nine places on three cartridges. In a battle the hook takes 13 of the V-blank's 68 lines.
- First person on 12 places, against the version before: the same, 24 to 52 pages a second.
- In towns with more tiles than the tilt has room for (Vermilion), the swoop into first person showed four bursts of
  about five frames of garbage: the search for room took several frames in the V-blank interrupt, and the HBlank DMA ran
  off its table. It is spread over frames now and not repeated before the next step. The first frame of every swoop
  had a garbled top, for the scanline table was made after the V-blank had begun; it is made a frame earlier.
- That version has not been on a console.

Measured the same day on the version before that, in mGBA only:

- First person on 150 places, against the version before: 39.5 to 37.1 pages a second, worst 22 to 20.5. 54 are slower by more
  than two; the most is a place in Mt. Moon, 35.5 to 23.5. Walls seen under trees cost five pages a second until
  only walls near enough to show there were looked for.
- The stack stays `0x194` bytes above the sound driver in the four places looked at, `0x158` before.
- 247 maps enter and leave both views; 354 border crossings, 180 doors, 97 triggers and 397 talks: as below. Random keys
  in 24 runs end able to walk, but for one that ends in a dead end of Route 1, where the version before cannot either.
- That version has not been on a console.

Measured the same day on the version before that, in mGBA only:

- First person on 180 places, against the version before: 41.2 to 40.6 pages a second, worst 20 both, eight
  slower by more than two (58 to 54 at most). It starts four frames later (80 for 76 in Pallet Town).
- The sides and backs of the buildings of nine towns were looked at in pictures. In Pewter, Viridian, Cerulean and
  Vermilion the column of one kind of large building goes through a window, which becomes a long one.
- The stack stays `0x158` bytes above the sound driver, `0x11C` before.
- The borders, doors, talks, the 249 maps, the ten Latin cartridges and the flyover's speed: as below. The picture is
  held 75 to 164 frames at a border, the screen black 70 to 334 through a door.
- 616 crossings with random keys: each ends able to walk.

Measured the same day on the version before that, in mGBA only:

- French FireRed, 92 map borders, 354 crossings on foot in first person: the player, the save and the camera
  agree after each, and 2D works from there. The picture is held 70 to 147 frames, 90 to 99 for most. For one
  frame the top two lines can show the game loading.
- 180 doors, stairs and mats, with no 2D frame shown: 65 to 317 frames of black, mostly about 170.
- 97 story triggers stepped on. 90 scenes start on screen; the other seven are in one room whose tiles cannot be
  walked onto from where the test stood, in 2D either.
- 397 people and signs talked to in 3D, then in 2D from the same state: flags and variables end the same.
- First person on 180 places: 41.2 pages a second before and after, none slower by more than two. 24 views are the
  same to the pixel. It starts in 64 to 108 frames where it took 92 to 165.
- The 249 maps of groups 1 to 3: two (1.79, 1.80) never reach an idle field; the others start, draw and come back
  in both views, with the borrowed memory as it was.
- The ten Latin cartridges: first person, a sign in 3D, a wild battle on Route 1, and back. The Japanese ones: the
  tests only.
- 561 crossings and doors with random keys mashed through them, the view keys too: each ends with the player where
  the save says, able to walk.
- That version has not been on a console.

On a console, 2026-12-22, the version before that (14 blocks):

- Retail Switch, French FireRed, classic ESP32, channel 11, `--live --phy auto --kanto3d default`. All blocks
  verified, hook status 0, Mom bound, 510 s for the session. First person was played.
- Walking from Pallet Town to Route 1 and back in first person left the player among trees, unable to move; a soft
  reset got out. In mGBA, with the same payload: the save says (12,39), the player's object (12,79).
- Every map edge and most talks showed the 2D game for a moment.

Measured 2026-12-22 on that version, in mGBA only:

- French FireRed, the 249 maps of groups 1 to 3: three (1.79, 1.80, 2.22) never reach an idle field; on the
  others both 3D views start, draw and come back, with the borrowed memory as it was.
- First person, 180 random places and directions on 18 maps, against the version before: mean 33.5 to 41.1 pages
  a second, worst 20 both. 145 are faster and six slower by more than two (56 to 60 before, 32 to 42 now in five
  of them, where trees fill the view; Saffron 30 to 27.5). One place found by hand, on Route 2, is 20 to 18.
- The longest wait in a run through Vermilion is 8 frames, when the floor textures are dealt again.
- The flyover's speed is the same on the 66 maps of group 3.
- The ten Latin cartridges, with a French save: first person, a sign read in 3D and a wild battle on Route 1,
  and back. The stack stays `0xF8` bytes or more above the sound driver on all of them. The Japanese ones: the
  tests only.
- People and signs of eight maps: each talked in 3D or in 2D as a separate reader of its script said.

Measured the same day on the version before it, in mGBA only:

- French FireRed, the 249 maps of groups 1 to 3: three (1.79, 1.80, 2.22) never reach an idle field; on the
  others both 3D views start, draw and come back. French LeafGreen: all the views on four maps.
- Scanlines a picture takes (228 are a 60th of a second), 12 maps, before and after the new models: first
  person mean 290 to 313, worst 515 to 545; flyover mean 579 to 510, worst 1049 to 632. All 60 flyover views
  are at 20 pages a second or more; 8 were not.
- From the keys to the flyover: mean 135 to 196 frames, worst 219 to 303 (Celadon).
- Not run in the Switch wrapper, over LDN or on a console.

Measured 2026-12-21 on the version before that:

- French FireRed in the Switch wrapper on a computer, written through the GDB stub, keys fed through a
  patched `REG_KEYINPUT` address: the three chords, both tilts at 60 fps, first person 32 pages a
  second and the flyover 20 in Cerulean. An earlier first-person build went over LDN: 6 blocks in about
  200 s, 220 s the whole session. The 10 blocks of the next version were not sent over LDN.
- mGBA, French FireRed: every map of groups 1, 2 and 3 (249), except where a script holds the player on
  arrival. The tilt drops up to 1 game frame in 150, 9 beside Cinnabar's water. The flyover starts in 1 to
  4 s and draws 20 to 30 pages a second.
- mGBA, the other nine Latin cartridges: all the views in one room. The Japanese ones: the tests only.
- Not run on a console. Cycling under the tilt was not tried.

### Roaming Pokemon

`--roamers` writes `asm/rom/roamers.c` (6.8 KiB, 2 blocks) to `0x08F80000`, past Kanto 3D, installs
`asm/resident/roamers-hook.s` and binds Mom's RAM script. Up to six wild Pokemon of the map walk about in its
grass, caves and water, and random encounters stop. It is gone when the game is closed. One resident hook is
installed at a time: it replaces Kanto 3D's or the follower's.

| What | How |
|---|---|
| battle | walk into one, press A in front of it, or be caught by one |
| ATTACK-raising natures | see the player at 5 tiles, show the "!" and give chase |
| SPEED-raising natures, and the roaming beast | run away at 3 tiles |
| turnover | each leaves after its own 30 to 60 seconds, and another comes; menus and battles do not count |
| shiny | its colours, with the game's sparkle and chime when it comes and every 10 seconds; it never leaves, and waits on its tile when the player walks off, until the map changes |
| Mom | YES lets them out, NO calls them back and random encounters return |

- Species, level, nature, Unown's letter and repel are the game's own routines on the map's table
  [wild_encounter.c]. The battle is made with the personality seen on the map, so the nature and shininess are the
  ones shown. Safari Zone, ghost and roaming beast battles are the game's.
- Each is an object event, local id `0xE0` + slot, at elevation 14, which no tile has: nothing collides with it or
  talks to it. It wears the party icon on OBJ palettes 11 and 10. At least three of the 16 object events stay free.
- The start menu takes them off the field and puts them back, so SAVE stores none.
- `sWildEncountersDisabled` is set while they are out. Set by anything else, as in the recap after CONTINUE, it
  keeps them in.
- The icons have no shiny palette. Each icon colour moves by what the nearest colour of the species' battle palette
  becomes in its shiny one; dark outlines stay.
- The game draws a reflection with OBJ palette 11 for a sprite on 10 or 11 (`gReflectionEffectPaletteMap`
  [field_effect_helpers.c]). One on 10 gets its own palette back in OAM each V-blank, or a shiny one is mirrored in the
  colours of the other.
- The game moves an object event a frame after it is told to. A tile one has set off for is taken until then: two
  could choose the same one.
- In water and tall grass the lowest rows of the sprite are cleared from its tiles, 7 and 5 pixels and never more
  than a third of it. Cave floors hide nothing. They come up and go down the same way.
- State is at `0x0203FD00` (`struct State`). `tools/frlg/roamers.py` builds the payload; `--addresses` finds each
  cartridge's functions by their code.

Measured 2026-12-22, in mGBA only:

- The 12 cartridges, Route 1: they appear, and touching one starts its battle, same personality. The Japanese ones
  with a party copied into memory.
- French FireRed, the 124 maps with a wild table, random keys, about 4300 battles: no reset, none off its ground,
  none outside the map's table. None appeared in the seven Tanoby chambers, which have no table while locked, on
  1.107 and 1.108, with five usable tiles, and on 2.22, where a trainer battle starts first.
- Steps: 1 pixel a frame, 2 when running away, never more.
- Standing still for 150 seconds: 18 others came, staying 36 to 59 seconds, and the shiny one stayed.
- A SAVE from the menu: the save holds the map's three object events and none of these.
- Cycling was not tried.

Measured 2026-12-24, in mGBA only, French FireRed, every 8th one made shiny, against the version before:

- Route 1, 40,000 frames, each made to act every few frames: two on one tile 10 times before, never now.
- Viridian City's pond, 12,000 frames: a reflection in the wrong colours on 9461 frames before, on none now.

On a console, 2026-12-22: retail Switch, French FireRed, classic ESP32 (radio 1.14.0), channel 11, `--roamers`. Both
blocks verified, hook status 0, Mom bound, 100 s from hosting to that point and 110 s to the close. Played
afterwards on the console, the player reports that it all works.

### Minecraft

`--minecraft` writes `asm/rom/minecraft.c` (15.6 KiB, 4 blocks) to `0x08F90000`, past the roaming Pokemon, installs
`asm/resident/minecraft-hook.s` and binds Mom's RAM script. What stands in front of the player is mined and built in
blocks, on the map itself. It is gone when the game is closed; a soft reset keeps it, and Mom brings it back. One
resident hook is installed at a time.

| Button | What it does |
|---|---|
| R | brings out the hotbar; then R and L choose a block. The game's help does not open meanwhile |
| A, held | mines what the frame is on. In front of a person, a sign, a machine or water, A is the game's |
| B | places the block, or lights TNT; over water or a hole the block is a floor to walk on |
| START | crafts the chosen block |
| SELECT | puts the hotbar away: B, START and SELECT are the game's again |
| Mom | NO puts every map back as it was, YES brings the blocks out |

| Block | From | Crafted from |
|---|---|---|
| dirt, sand, stone | ground, paths, cliffs, by the colours of what stands there, not of the ground under it | dirt: 2 leaves |
| log, leaves | a whole tree: 2 and 2 | |
| planks, glass, bricks | fences, windows, red walls | 1 log for 4; 1 sand; 2 dirt |
| TNT | | 4 sand. It clears 2 cells around and lights other TNT |

- An edit is one cell: what is under (the map's own, cleared, a hole, a floor) and the block on it. 336 a map, 99 of
  each block carried. Warps, signs, hidden items and script triggers cannot be mined or built on, nor the cell under a
  door.
- A cleared cell becomes the ground around it. Outdoors, what the tileset draws over grass (trees, fences, houses)
  leaves plain grass; for the rest, ground that goes on both ways is taken before the edge of a path.
- A fence is known by its metatile in the outdoor tileset, or by the tiles of it that a town's own metatile shares.
- The grid (`VMap.map`) takes the collision and a metatile of the map. The block is drawn over it, in the tilemaps,
  with 64 tiles and a palette that no metatile of the map uses. It stands half a cell high.
- The grid holds the map's own cells whenever the controls are locked, so a SAVE stores no edit. A SAVE made where only
  an edit lets the player stand (a bridge, a felled tree) continues at the last place the party was healed: it sets
  `continueGameWarp` and bit 0 of `specialSaveWarpFlags`.
- Each map edited has a 4 KiB page of the ROM copy, `0x08FA0000` to the end: 96 maps, the oldest given up first. It is
  written with `swi 0x48` when the map is left, the hotbar put away or Mom asked.
- After its first frame the V-blank's vector points to the hook's copy at `0x08F90100`; Mom sets it there too. It does nothing in the link rooms (map group 0).
- State is at `0x0203F780` (`struct World`) and `0x0203FC80` (`struct Live`). `tools/frlg/minecraft.py` builds the
  payload, with the pictures of `tools/frlg/minecraft_art.py`; `--addresses` finds each cartridge's functions.

Measured 2026-12-22, in mGBA:

- The 12 cartridges, Viridian City: the nine blocks placed, a hole dug, one crafted, the start menu over it with the
  map's own cells in the grid, a visit to Route 1 and back.
- French FireRed, every map of groups 1 to 42 with a cell to stand on, 900 frames of random keys each: no reset, and
  none of the 64 tiles nor the palette in use by the map.
- A tree felled whole, a bridge over the pond, six TNT set off by one, the 336 edits full and the next refused, blocks
  seen across the border of Viridian City and Route 1, a wild battle and the blocks after it.
- SAVE, soft reset, CONTINUE without the payload: at the same place with the map's own cells; from a bridge, at the
  Pokemon Center.
- Walking in the middle of 336 blocks: 565 of 600 frames kept. With none: 600.
- Pallet Town on the 12 cartridges: trees felled on its west side and two fences mined leave plain grass, and each
  fence gives planks.
- Surfing, cycling and Safari Zone were not tried on purpose.

On a console, 2026-12-22: retail Switch, French FireRed, classic ESP32, channel 11, `--minecraft`. The 4 blocks
verified, hook status 0, Mom bound, 160 s from hosting to that point and 171 s to the close. Played afterwards, the
player reports that it works very well, but for path edges left under felled trees and fences that gave leaves. Both
were corrected after that run, and the correction checked in mGBA only.

### The PC, the game console and the TV

`--trigger pc`, `console` or `tv` makes a thing in the player's house start a gift: the PC or the game console in the
bedroom, or the TV downstairs (`pokeldn/frlg/gift/places.py`). `--trigger person` is Mom or the delivery man. Without the
option Linux is on the PC, DOOM on the game console, and every other gift with its person.

The game looks for a RAM script on people only [field_control_avatar.c `GetInteractedObjectEventScript`]. A thing's script
is an address in its map's events, in ROM, so `asm/rom-point.s` changes those four bytes in the running ROM copy, if they are
the game's, to a script written to a block that is `0xFF` on the 12 cartridges:

| | block | its event (French FireRed) |
|---|---|---|
| PC | `0x08F10000` | `0x083B1D1C` |
| game console | `0x08F11000` | `0x083B1D10` |
| TV | `0x08F12000` | `0x083B1CE8` |

It asks first; NO runs the thing's own script, so the PC still opens its storage. YES depends on the gift:

- What is streamed to ROM (`--doom`, `--linux`, `--kanto3d`, `--roamers`, `--minecraft`, `--bad-apple`) starts from there. The
  save's one RAM script is not used: Mom or the delivery man keep the gift they had.
- An ordinary gift is saved as always, and the thing goes on with the script the save holds, where it is
  (`asm/field/saved-script.s`). The delivery man has it too, and it is handed over once in all.

Closing the game makes the thing the game's own again. A gift with its person outlives that; one streamed to ROM never does.

Checked 2026-12-22 on a computer: the sessions against the scripted console (`tests/test_places.py`); then mGBA, French
FireRed, a save in front of the house, the ROM changed as a session leaves it, walking to each: the PC with NO (its storage
opens) and YES (Linux's prompt), the console with NO (its own message) and YES (DOOM), the TV with the Master Ball gift
(given, then "already collected") and with no gift in the save. After a NO or a gift the player walks on, and the save file
reads back equal. Not on a console yet.

### DOOM

`--doom` writes GBADoom with the Squashware E1M1 to `0x089DA000`, ROM the game leaves unused, as LZMA
([The LZMA stream](rse_switch_build.md#the-lzma-stream)), and makes the bedroom's game console start it
([The PC, the game console and the TV](#the-pc-the-game-console-and-the-tv)) (`pokeldn/frlg/gift/doom_transfer.py`). The game runs on. A session refuses a console that holds
anything but `0x00`, `0xFF` or DOOM there, and an interrupted one goes on from the blocks written.

| ROM copy | |
|---|---|
| `0x089DA400` | `asm/doom-launch.s` |
| `0x089DB000` | DOOM, 549 blocks |
| `0x08F00000` | not written: `0xFF` on every cartridge, where DOOM's save accesses go |

It is clear of Linux's blocks, so either can be sent while the other is loaded. Until 2026-12-22 it was at `0x08800000`.

The console asks "Play DOOM?". On YES the launcher copies the 549 blocks over the start of the ROM copy with
`swi 0x48`, clears the RAM and registers `DoSoftReset` clears, and soft-resets into them. Unsaved progress
is lost. FireRed or LeafGreen is back once the game is closed and opened again; DOOM is then gone, and
the game console the game's own. With `--trigger person` Mom starts it; her script stays in the save, and says that
DOOM is gone.

**The save.** GBADoom stores eight slots at `0x0E000000` (0x300 bytes) and its settings at `0x0E000300`
(0x18), as on a cartridge with SRAM. There, it is the window onto the game's flash chip. The application
drops such stores ([Reading flash](frlg_rom.md#reading-flash-a-64-kib-window-over-a-128-kib-chip)), and
the copy sent makes none: every constant that forms one of those addresses points at the blank ROM
instead. DOOM says "game saved", but its slots stay empty.

Checked 2026-12-22, all on a computer:

- The blocks used, the decoder's and its order table's are empty on the twelve cartridges (read from the
  Switch packages).
- The whole transfer against the scripted console holding French FireRed: 676,159 bytes of LZMA, 550
  blocks verified, 287,005 frames, which is 80 minutes at the console's rate. Since then liblzma finds the
  matches ([The LZMA stream](rse_switch_build.md#the-lzma-stream)): 569,726 bytes, 243,006 frames, 68 minutes, the same
  550 blocks; not yet on hardware.
- mGBA, French FireRed: Mom's script (run through the script engine), YES, NO and "DOOM is gone"; the
  launcher, its `swi 0x48` copy done by the harness as mGBA has none; then DOOM played, saved and its
  options changed. All 128 KiB of the save chip read back equal to the `.sav`. As a cartridge with SRAM,
  one DOOM save changes 93 bytes in the bundled ROM and none in the copy sent.

On a retail Switch the same day, French FireRed over LDN with a classic ESP32 on channel 11: 550 blocks in
one session of 98 minutes (683 messages), the link closed as after a card. The operator launched DOOM from
Mom and reports it ran very well, then closed and reopened the game. Save backups before the transfer and
after it all: the save counter went up by one, the transfer's own save; the 14 blocks hold the same bytes
except Mom's RAM script (`0x361C` in SaveBlock1), and the older slot and the rest of the chip are identical.

### Linux

`--linux` writes Linux 7.4 and a BusyBox 1.38.0 shell to `0x08800000` as `--doom` does, and makes the
bedroom's PC start it (`pokeldn/frlg/gift/linux_transfer.py`). It asks "Start Linux?"; on YES the script jumps to the program
there, which never returns. It copies nothing over the game first and needs no soft reset. FireRed or LeafGreen is
back once the game is closed and opened again; Linux and its files are then gone.

The kernel is built for RISC-V without an MMU (RV32IMA). A program for the Game Boy Advance (`asm/rom/linux`)
is that processor and its machine:

| ROM copy | |
|---|---|
| `0x08000000` | the ARM code the RISC-V code is translated to, over the game |
| `0x08800000` | the program (32 KiB), then the kernel with its files inside; 470 blocks |
| `0x08A00000` | Linux's 6 MiB of memory |

- **Memory.** The ROM copy is read as it is. A page Linux writes is first copied to one of 50 places in EWRAM; the
  oldest goes back with `swi 0x48`. Two words for each page, in IWRAM, tell where it is and where its translation is.
- **Processor.** A page of RISC-V code is translated to ARM the first time it runs (`translate.c`) and kept in the ROM
  copy. Ten guest registers stay in ARM ones. Loads and stores that follow each other from the same register look
  the page up once. What is rare (CSRs, atomics, division) goes through an interpreter (`rv.c`), which also runs on
  a computer (`tools/frlg/linux/reference.c`).
- **Devices** are CSRs: the timer (`timer-gba.c`), the console (`hvc_gba.c`), power, and block copies and fills, which
  the kernel's `memcpy` and `memset` use from 12 bytes on.
- **Screen.** 48 columns by 20 lines, 16 colours, 12 lines above to read back. The D-pad moves on the keyboard, A types,
  B erases, START is Enter, SELECT hides the keyboard, L is shift, R a space. With it hidden the D-pad is the arrow keys,
  A is Enter, B is Ctrl+C, and L with up or down reads back. After `poweroff`, START boots again.
- **The save.** Nothing in the program makes an address of the save chip, and the guest cannot: every address is
  checked against Linux's memory. `swi 0x48` is only given blocks of the ROM copy.

**Building it.** `tools/frlg/linux/build.sh` makes the kernel image in a Debian container from the published sources
(checksums inside), the configurations beside it and `patch_kernel.py`; `tools/frlg/linux.py --image Image` compiles
the program and writes `pokeldn/frlg/data/linux.pklx`. Linux and BusyBox are GPL-2.0, uClibc-ng LGPL-2.1; the
font is Spleen 5x8 (BSD-2-Clause, `asm/rom/linux/FONT_LICENSE`).

Checked 2026-12-22, all on a computer:

- The whole transfer against the scripted console holding French FireRed, through its own decoder: 689,534 bytes of LZMA in
  695 messages, 470 blocks verified, 124,791 frames, which is 35 minutes at the console's rate. By default the host leaves
  8 frames between blocks and sends each once, as for [Emerald](rse_switch_build.md#the-lzma-stream); with a card's pacing
  it is 82 minutes.
- mGBA with `swi 0x48` (`tools/frlg/mgba_run.py`), French FireRed: Mom's script (run through the script engine), YES and
  "Linux is gone"; the save file read back equal. A prompt 18 seconds after the start; `ls` takes about 2 seconds. The
  keyboard by its buttons; pipes, loops, `vi`, `less`, Ctrl+C, `poweroff`, START and `reboot`; 48 commands in a row, which
  filled the ROM copy's 8 MiB of translated code twice.
- The Switch application on an emulated Switch, French FireRed, the program put in the ROM copy by the debugger: a prompt after
  21 seconds, `ls -l /`, the same picture, and the save file unchanged.
- The same kernel on a computer (`tests/test_linux.py`).

Transferred to a retail Switch 2026-12-22, French FireRed, classic ESP32 board, 8 frames between blocks and each sent once:
695 messages in one session, 470 blocks verified and Mom's script bound 42 minutes after the host started, the link closed as
after a card. The operator started it from Mom: Linux boots on the console.

## Wonder News

`struct WonderNews` [global.h:646] is 444 bytes:

| offset | size | field | notes |
|---|---|---|---|
| 0x000 | 2 | `id` | must not be 0, the only check [mystery_gift.c:113] |
| 0x002 | 1 | `sendType` | `SEND_TYPE_DISALLOWED` hides "Send" [mystery_gift.c:120] |
| 0x003 | 1 | `bgType` | `>= NUM_WONDER_BGS` reads 0 [mystery_gift_show_news.c:110] |
| 0x004 | 40 | `titleText` | centred in a 224 px window |
| 0x02C | 400 | `bodyText[10][40]` | eight lines on screen; a line past index 7 turns on the scroll indicator [:346] |

`IsWonderNewsSameAsSaved` compares all 444 bytes [mystery_gift.c:140] (`--news-id N` makes news
new). News and cards never displace each other.

- `build_wonder_news_app_data` advertises activity 22 [src/data/union_room.h:406].
- The console answers `MG_LINKID_RESPONSE` (ident 19): `FALSE` saved, `TRUE` already held
  [mystery_gift_client.c:210; mystery_gift_scripts.c:126].
- News from a Friend rolls a berry between `ITEM_RAZZ_BERRY` and `ITEM_NOMEL_BERRY`, given by the man
  in `CeruleanCity_House4`, up to five, then 500 steps [mystery_gift_menu.c:1367, wonder_news.c:21].
  The four-berry reward needs the closed Wireless path.

`--news` (`--news berry`, `--news-id N`). Message order (about 18 s):

    ident 16  sClientScript_SendGameData
    ident 17  MysteryGiftLinkGameData
    ident 16  sClientScript_SaveNews
    ident 23  MG_LINKID_NEWS - 444 bytes in three blocks
    ident 19  MG_LINKID_RESPONSE - FALSE: the console saved it
    ident 16  sClientScript_NewsReceived
    ident 20  READY_END                              -> SVR_MSG_NEWS_SENT

## The questionnaire as a password gate

`SVR_CHECK_QUESTIONNAIRE` compares the four Poke Mart questionnaire words
[mystery_gift.c:422]; `mg_server.gate_on_questionnaire(script)` splices it after the game-data prefix:

    bin/frlg_mg_host.py --gift ... --questionnaire species:55,FEELINGS/60,move:177,why

A word is an English name, `species:N`, `move:N`, `GROUP/INDEX` or a raw id. A wrong phrase gets the
host's 64-byte message (`CLIENT_SCRIPT_DYNAMIC_ERROR`) and nothing is sent. Every session logs the
console's four words from GameData [mystery_gift.c:361]:

    questionnaire: POKEMON/55  done [FEELINGS/60]  MOVE_1/177  why [MISC/37]

`EC_GROUP_POKEMON` indexes by species, `EC_GROUP_MOVE_1` by move id; see
[the French Easy Chat vocabulary](frlg_rom_map.md#the-french-easy-chat-vocabulary).

## What the console volunteers about itself

GameData carries the Easy Chat profile and the card stats [mystery_gift.c:361]. `--game-data-log
PATH` (`game_data_log.py`) appends each session to a JSONL ledger and prints what moved since that
console's last one; `tools/frlg/game_data_read.py PATH` reads it. A counter is evidence only as a
difference on the same card flag id.

## Save backup and restore

A Wonder Cards, Friend session copies the console's whole 128 KiB save chip to the host, or writes a
`.sav` onto it and makes the game load and save it; no card is sent. `asm/save-backup.s` and
`asm/save-restore.s` are ported from the GB-Link Team's `cards/savebackup.s` and
`cards/saverestore.s` (GPL-3.0); the host is `pokeldn.frlg.gift.save_transfer` (`--save-backup FILE`,
`--save-restore FILE`), and the app's Your save tab ([Your saves](gui.md#your-saves)). Both run on
all twelve cartridges ([Save backup and restore](frlg_rom_map.md#save-backup-and-restore)).

### The token coding

A byte `n < 0x80` is followed by `n + 1` literal bytes; `n >= 0x80` by one byte repeated
`n - 0x80 + 3` times (runs of 3 to 130, literals up to 128).

### Backup

The client script repeats `CLI_LOAD_TOSS_RESPONSE, CLI_RUN_BUFFER_SCRIPT, CLI_SEND_LOADED` up to 32
times per script. Each pass sends up to 1 KiB of tokens for at most 8 KiB of the chip, never across
the 64 KiB bank edge; the chip offset is `client->param = 0x5A << 24 | offset`
[mystery_gift_client.c:276], and a `param` without `0x5A` starts at `first`.

| payload word | offset | value |
|---|---|---|
| `first` | `0x004` | the chip offset the first pass starts at |
| `send_queue` | `0x008` | `&gRfu.sendQueue.count` |

A pass stages `0x800` bytes a frame into `gDecompressionBuffer + 0x800`, compresses into `+ 0x400`,
and sets `link.sendBuffer` (`param + 0x3C`) and `link.sendSize` (`param + 0x34`). It waits while
`gRfu.sendQueue.count` is not zero. The session ends on `CLI_MSG_BUFFER_FAILURE` with a message, so
the console does not save [mystery_gift_menu.c:1379]. A cut-short backup resumes by game code and
trainer id.

### Restore

1. The first message is the 636-byte image; `install` copies it to `gDecompressionBuffer + 0x400`
   and answers with the 12-byte footers (id, checksum, signature, counter at `+0xFF4`) of the 28 slot
   sectors, then the game's `gSaveCounter`.
2. The host finds the newest whole slot as `GetSaveValidStatus` would and writes the file's copy into
   the other slot with counter `newest + 1`, then sectors 28 to 31 as the file has them.
3. It erases the target slot's id-0 sector first and writes the new id 0 last, so the chip's own
   copy loads until the new one is whole.
4. Later messages start `b RESIDENT + 4` (`0xEA0000FF`), then an op. `OP_DATA` (1) carries sector,
   write flag, u16 offset, u16 token length and tokens into a 4 KiB buffer; the sector's last
   message writes it with `swi 0x48` and verifies it, setting a fail-mask bit on mismatch.
   One client script carries up to 62 data messages, several sectors, and the console reports the
   accumulated fail mask once at its end. The new id 0 opens a batch of its own, so it is sent only
   after the rest of its slot read back whole.
5. `OP_FINISH` (2) calls `LoadGameSave(SAVE_NORMAL)` if nothing failed [save.c:803]. On
   `SAVE_STATUS_OK` the session ends on `CLI_MSG_BUFFER_SUCCESS` and the console saves the loaded
   game; otherwise on `CLI_MSG_BUFFER_FAILURE` and the old save stays.

| payload word | offset | value |
|---|---|---|
| `b install` | `0x000` | the first message's entry |
| `b entry` | `0x004` | every later message's entry, at `gDecompressionBuffer + 0x404` |
| `load_game_save` | `0x008` | `LoadGameSave \| 1` |

The host refuses a save whose loaded copy is not whole or of the other layout: Japanese SaveBlock1
is 40 bytes shorter, read from the language byte (`+0x12`) of the trainer's own Pokemon.

`tests/test_save_transfer.py` covers backup, resume, restore and an interrupted restore against the
scripted console. On retail, backup works on French and English FireRed, and restore on English
FireRed, a French save included. The console's next save differs from the file in sectors 1 to 7,
which carry the encryption key `LoadGameSave` re-rolls.

## Authoring gifts

`pokeldn.frlg.gift.gift_composer` builds cards and delivery scripts from `WonderGift` definitions:

```python
MEWTWO_GIFT = WonderGift(
    slug="mewtwo-encounter",
    card=WonderCardSpec(icon_species=150, title="MYSTERIOUS ENCOUNTER",
                        body=("Visit the deliveryman.",), default_flag_id=1008),
    intro_message="A powerful presence is waiting!",
    event=GiftSpec(shareable="once"),          # or StampRallySpec(...)
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(Message("Take this."), GiveItem(1)),  # Master Ball
        DeliveryStage(ShowSprite(0, RelativeToPlayer(dx=1)), BattleLegendary(150, level=70)),
    )),
    completed_message="That mysterious encounter is over.",
)
```

The compiler checkpoints each completed stage. Use separate stages for rewards that can
fail, such as a Pokémon and an item. A full party or bag can then stop delivery without
giving a reward twice. Conditional stages can be skipped.

### Fateful-encounter marking

`GivePokemon(..., fateful_encounter=True)` (and `GiveEgg`) emits `setmonmodernfatefulencounter`
(`0xCD`) and `setmonmetlocation` (`0xD2`, 0xFF) [data/mystery_event_msg.s:71]. The first command does
not bounds-check its index [scrcmd.c:2239]; the index is the party count before the give, and a full
party jumps to the failure label. The summary line comes from the met location alone
[pokemon_summary_screen.c:2665, 2799]; `modernFatefulEncounter` is bit 31 of Misc+0x08
[include/pokemon.h:40-82].

### `initramscript` in the composer

`gift_composer.build_bound_script(actions)` and `build_mevent_npc_script(actions=...)` compile actions
into the field script `initramscript` binds. It has no stage cursor and reruns whole, so a once-only
effect needs its own `SetVar` or condition.

### Registration and validation

```python
from pokeldn.frlg.gift.gift_registry import GIFT_REGISTRY
GIFT_REGISTRY.register_definition(MEWTWO_GIFT)
```

## Static tools

```bash
./.venv/bin/python -m pokeldn.frlg.gift.gift_to_bin --gift beast-cutscene --flag-id 1005 --out-dir exported-gift
./.venv/bin/python -m pokeldn.frlg.save.save_inject game.sav --gift beast-cutscene --flag-id 1005
```

`gift_to_bin` writes a 336-byte Wonder Card and a 1004-byte RAM script for
`pokemon-gen3-mysterygift-tool`. `save_inject` writes both into the active slot, fixes the card,
RAM-script and sector checksums, and saves `<save>.gift.sav` (`--in-place` overwrites;
`--make-artifact` writes a `.ram.lst` listing under `artifacts/`).

## Closed paths

### Wireless Communication (JoySpot)

The Wireless path is blocked at the RFU serial-number gate:

| | Friend | Wireless Communication |
|---|---|---|
| listener | `Task_ListenForCompatiblePartners` [union_room.c:3757] | `Task_ListenForWonderDistributor` [union_room.c:3799] |
| accepts RFU serial | `{0x0002, 0x7F7D}` | `== 0x7F7D` only [link_rfu_3.c:920] |
| selection | the player picks from a list | auto-connects |
| reachable from a Switch | yes | no |

`Task_CardOrNewsOverWireless` [union_room.c:2415] keeps candidate 0 only if its `serialNo` is
`0x7F7D`, then checks the spawn state, the `hasCard` bit (SE_BOO on failure) and reconnects. The
Switch bridge reports `0x0002`, and the advertisement has no serial field; `svc_47` [sloopsvc.c:34]
takes 24 bytes with no serial. A native advertisement:

```
50 10 | c1 cc bf bf c8 ff 00 00 | 65 ac | 00 00 00 00 | 84 15 | 00 00 00 00 00 00
TID   | uname                   | parent| unexplained | search| unexplained
```

The search word at `record[16:18]` is
`activity:7 | bit7 | version:3 | language:3 | hasCard?:1 | startedActivity:1`.

No tried advertisement variant (scene id, app versions, `0x7F7D` at every free offset, activity,
`hasCard`, bit 7) drew an authentication from the Wireless path. Untested: `local_communication_id`,
a scene brute force, combinations.

### The e-Reader itself

Trainer Tower e-Reader sets use `LINKTYPE_EREADER_FRLG` over the GBA serial link (`ereader_screen.c`),
not the wireless adapter.

### The Aurora and Mystic Tickets

The Switch release grants both tickets and their `FLAG_RECEIVED_*` flags on the first Hall of Fame
entry [post_battle_event_funcs.c:52, `REVISION >= 0xA`], so a ticket card gives nothing after it. A
card's `iconSpecies` other than `SPECIES_NONE` draws an icon; past `SPECIES_UNOWN_B - 1` it draws the
question mark [mystery_gift_show_card.c:466, pokemon_icon.c:1102]. The Old Sea Map is Emerald-only
[mystery_gift.c:30].

## Traps

- `charmap.encode` drops unknown characters, newline included. The line break is 0xFE; `mg_server`
  refuses a third line or one wider than 31 characters [strings.c:1291] (window 28 tiles by 4,
  [mystery_gift_menu.c:97,524]).
- A new payload goes into `DUMP_SCRIPTS` and `DECODED_SCRIPTS` in `buffer_script.py` and the
  launcher's `--dump-file` line.
