# Pokemon FireRed / LeafGreen (pokeldn) — Archipelago Setup Guide

## Requirements

- Nintendo Switch running Pokemon FireRed or LeafGreen (any of the 12 regional editions), or the patched Ryubing emulator for local testing.
- `pokeldn` with an ESP32 radio board (for a retail Switch) or `--over-ip` (for Ryubing).
- `pokeldn_frlg.apworld` installed in your Archipelago `custom_worlds/` folder.

## Generating a Multiworld

1. Place `pokeldn_frlg.apworld` in Archipelago's `custom_worlds/` directory.
2. Generate a player YAML template:
   ```bash
   python bin/frlg_ap_host.py --write-yaml Red.yaml --slot Red
   ```
3. Edit `Red.yaml` to choose your goal (`champion`, `eight_badges`, `pokedex_50`, or `mewtwo`), traps, DeathLink, and location pools, then generate the multiworld as usual.

## Installing the Mod on Your Switch

1. Send `archipelago.pokemod` to your Switch via Mystery Gift (`Mystery Gift -> Wonder Cards -> Friend`):
   ```bash
   python bin/frlg_mg_host.py --live --keys prod.keys --mod pokeldn/frlg/data/mods/archipelago.pokemod
   ```
2. Load your save into the overworld.

## Connecting to the Archipelago Server

Start the RFU/LDN bridge pointed at your Archipelago room:
```bash
python bin/frlg_ap_host.py --live --keys prod.keys --server archipelago.gg:38281 --slot Red
```
The resident mod automatically scans for `PKAP` on the overworld, links over local wireless, syncs checks, and delivers received items with in-game notifications. Press **L + SELECT** in the overworld at any time to view your status and check count.
