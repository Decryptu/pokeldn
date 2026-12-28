---
title: Archipelago Multiworld
parent: FireRed and LeafGreen
nav_order: 9
---

# FireRed / LeafGreen Archipelago Multiworld

`pokeldn` bridges a Switch running FireRed or LeafGreen (any of the 12 regional editions) to an
Archipelago MultiServer over the game's native RFU/LDN wireless layer. A resident mod installed via
Mystery Gift drives the RFU client from the overworld, while `bin/frlg_ap_host.py` acts as the
RFU/LDN leader (`PKAP`) and WebSocket client.

## Components

| component | path | role |
|---|---|---|
| Resident mod | `examples/mods/archipelago/mod.c`, `pokeldn/frlg/data/mods/archipelago.pokemod` | Runs on the console (3 ROM blocks, 13 options); scans for `PKAP`, syncs 120 checks, delivers items/heals/traps/DeathLink, and provides optional AP QoL & seeded randomizers |
| Catalog & wire protocol | `pokeldn/frlg/archipelago/catalog.py`, `protocol.py` | Shared 120-location / 63-item catalog (`BASE_ID = 0x46520000`) and 14-byte UNI packet framing |
| WebSocket client & mock | `pokeldn/frlg/archipelago/ws_client.py` | Background `asyncio` Archipelago MultiServer client plus an in-process `MockAPServer` |
| RFU/LDN bridge, CLI & tracker | `pokeldn/frlg/archipelago/bridge.py`, `tracker.py`, `bin/frlg_ap_host.py` | Bridges `HostSession` (`RFULeader(skip_parent_ni=True)`) to the WebSocket client with interactive terminal commands and optional `--web-port` live HTTP tracker |
| Tracker page | `pokeldn/frlg/archipelago/web/`, `scripts/gen_tracker_font.py` | Town Map, Trainer Card, Bag and Wireless screens drawn as pixel art at a whole-number scale: `art.js` holds every picture, the script draws `pixel.woff2` |
| APWorld | `pokeldn/frlg/archipelago/apworld/pokeldn_frlg/` | Self-contained `pokeldn_frlg.apworld` (`Pokemon FRLG (pokeldn)`) |

## Console Memory Map

- **Persistent state (`SaveBlock2 + 0xE00`, 48 bytes)**: unused `filler_B20` on all 12 cartridges.
  Stores magic `"PAP1"` (`0x31504150`), `seed_hash`, `recv_idx`, `death_seq`, `my_death_seq`,
  `item_checks`, `hidden_checks`, `goal_sent`, and a 256-bit `checked[32]` location bitmask.
- **RFU buffers (`0x0203FC80..0x0203FCFF`, top of EWRAM)**: 70-byte parent UNI receive buffer
  (`rx`), 14-byte child UNI transmit buffer (`tx`), and 30-byte FRLG-charmap notification label
  (`label` + `label_mask`).

## RFU Link & Wire Protocol

The resident mod uses the cartridge's `rfu_LMAN` stack (`swi 0x40` adapter power-on, `TYPE_UNI = 0x10`,
`rfu_LMAN_REQ_sendData` in the MSC callback, `rfu_UNI_readySendData(0)` for slot 0). The UNI receive
buffer is armed during `RFU_CONNECT` before `CHILD_NI` ends so the host's first parent UNI frame
never triggers `ERR_RECV_BUFF_OVER` (`0x701`). The host runs `RFULeader(skip_parent_ni=True)`.

Every frame carries one 14-byte child UNI slot (`magic = 0xA901`) and one 14-byte parent Row 0 slot
(`magic = 0xA902`):

| direction | cmd | name | payload |
|---|---|---|---|
| Child -> Host | `0x01` | `C_HELLO` | `seed_hash(u32)`, `recv_idx(u16)`, `flags(u8)`, `death_seq(u8)` |
| Child -> Host | `0x02` | `C_CHECK_PAGE` | `page(u8: 0..3)`, 8-byte slice (64 bits) of `checked[32]` |
| Child -> Host | `0x03` | `C_ACK_ITEM` | `recv_idx(u16)` after applying an item |
| Child -> Host | `0x04` | `C_DEATH` | `my_death_seq(u8)` on white-out |
| Child -> Host | `0x05` | `C_GOAL` | goal completed |
| Child -> Host | `0x06` | `C_TELEMETRY` | `map_section(u8)`, `party_count(u8)`, `badges_mask(u8)`, `dex_caught(u8)`, `money(u32)`, `toast_seq(u8)` |
| Host -> Child | `0x00` | `H_STATUS` | `flags(u8)` (bit 0 AP online, bits 1-2 goal mode, bit 3 goal done), `total_recv(u16)`, `total_checked(u16)`, `death_seq(u8)`, `seed_hash_lo(u16)` |
| Host -> Child | `0x01` | `H_GIVE_ITEM` | `wire_kind(u8)`, `index(u16)`, `pad(u8)`, `wire_id(u16)`, `wire_param(u16)` |
| Host -> Child | `0x02` | `H_ITEM_TEXT` | `chunk(u8: 0..2)`, 10 bytes of FRLG-charmap label (30 bytes total) |
| Host -> Child | `0x03` | `H_DEATH_LINK` | `death_seq(u8)` |
| Host -> Child | `0x04` | `H_TOAST` | `toast_seq(u8)` displays the 30-byte `H_ITEM_TEXT` label as an in-game notification |

Delivery is at-most-once and idempotent: the host cycles the 3 label chunks and `H_GIVE_ITEM` for
`console_recv_idx` until the console applies the item, increments `ApSave.recv_idx`, and reports
`recv_idx + 1` via `C_ACK_ITEM` or `C_HELLO`.

## Locations, Items, and Goals

- **120 Locations** (`ap_id = 0x46520000 + bit`): 8 badges (`0..7`), 8 story milestones (`8..15`),
  8 Pokédex caught milestones (`16..20`, `112..114`), 6 static boss/legendary checks (`21..26`),
  5 HM NPCs (`27..31`), 32 overworld item balls (`32..63`), 10 key NPC gifts (`64..73`), 8 Gym Leader
  TM gifts (`74..81`), 14 extra Kanto NPC/static checks (`82..95`), 16 hidden items (`96..111`), and
  5 Sevii Islands/postgame checks (`115..119`). All event flag IDs are verified from
  `pokefirered/include/constants/flags.h`.
- **Item Kinds**: `KIND_BAG_ITEM (1)`, `KIND_BADGE (2)`, `KIND_MONEY (3)`, `KIND_POKEMON (4)`,
  `KIND_TRAP (5)` (Poison, Paralyze, Team Rocket Tax, Burn, Sleep, Freeze), `KIND_KEY_FLAG (6)`
  (Running Shoes, National Dex, Mystic Ticket, Aurora Ticket), `KIND_HEAL (7)` (Full Party Heal).
- **Goals**: `0` Champion (Hall of Fame `0x82C`), `1` Eight Badges (`0x820..0x827`), `2` Pokédex 50
  Species Caught, `3` Defeat Mewtwo (`0x2BC`).

## Usage

Install the mod via Mystery Gift (`Mystery Gift -> Wonder Cards -> Friend`):

```bash
# Retail Switch over ESP32:
POKELDN_RADIO=esp32:auto ./.venv/bin/python -u bin/frlg_mg_host.py \
    --live --keys prod.keys --mod pokeldn/frlg/data/mods/archipelago.pokemod

# Patched Switch emulator over LAN:
./.venv/bin/python -u bin/frlg_mg_host.py --over-ip auto --mod pokeldn/frlg/data/mods/archipelago.pokemod
```

Run the Archipelago bridge:

```bash
# Local emulator + built-in MockAPServer + live browser tracker:
./.venv/bin/python -u bin/frlg_ap_host.py --over-ip auto --mock-server --web-port 8765

# Retail Switch + Archipelago server:
POKELDN_RADIO=esp32:auto ./.venv/bin/python -u bin/frlg_ap_host.py \
    --live --keys prod.keys --server archipelago.gg:38281 --slot Red
```

Generate a player YAML or `.apworld`:

```bash
./.venv/bin/python bin/frlg_ap_host.py --write-yaml Red.yaml --slot Red --goal champion
./.venv/bin/python bin/frlg_ap_host.py --build-apworld pokeldn_frlg.apworld
```

Interactive terminal commands while the bridge is running: `/status`, `/goal`, `/items`, `/checks`,
`/missing`, `/give <item>`, `/toast <msg>`, `/death [cause]`, `/help`, or any Archipelago chat /
`!hint <item>` line.
