# Vendored GB-Link Team cards

The ARM sources of the GB-Link Team's custom Wonder Cards for the Switch's FireRed and LeafGreen.
`scripts/gen_team_cards.py` assembles them into `pokeldn/frlg/data/team_cards.json`
([docs/frlg_gift.md](../../docs/frlg_gift.md#gb-link-team-cards)).

## Upstream

- Project: <https://github.com/GB-Link/GB-Link-Switch-LDN>, directory `cards/`, itself from
  gblink-wondercards (`tools/native-cards`)
- Upstream revision: `c1a3a97f3ab5c60e87307089d6b7db10e3fd5993`
- Reviewed through: `03a54d191e9a3f390ba65ebc83d2d833fd661608`, nothing taken; the commits after `c972db408` touch the bridge firmware,
  the ESP adapter and the web client, never `cards/`. `0a252ba51` lets the
  Nature Mint reorder the secure data through `GetSubstruct`: the vendored card, which keeps the
  order, finds every nature for 150 random and 150 shiny personalities on English FireRed
  (`tests/test_team_cards.py` runs all 25). `walls.s`, `savebackup.s`, `saverestore.s`, `verify.s` and
  the predicted ROM tables have pokeldn counterparts (noclip, save backup and restore, the measured
  build tables); `bd644edb5` marks cards shareable in the web server. `60ff8cb53` sets the bridge's
  S3 USB buffer and the 1 KB zstd literal buffer `vendor/zstd/CMakeLists.txt` already uses; `03a54d191`
  lets their web emulator play unknown ROMs; `1b11362bc` moves their web client's server.
- License: GPL-3.0 (the repository is AGPL-3.0); the license text is in `LICENSE`.

`build.mjs` is not vendored, nor the sources of the cards pokeldn makes its own way (`berries.s`, `starter.s`, `follow.s`): `scripts/gen_team_cards.py` is its port, the same script commands, cards
and texts. `kept/` holds the six Wonder Cards `build.mjs` keeps whole from its payload file (the five
speed cards and the Pocket Casino), cut from those payloads.

## Local changes

- `symbols.json` replaces `roms.mjs`: its English entries, plus the same symbols found on the French
  cartridges `BPRF` and `BPGF`.
- `shiny.s`, `roamer.s`, `fly.s`, `tm.s`, `split.s`, `pc.s`, `fieldmoves.s`, `expshare.s`:
  `install` points `gIntrTable[4]` at `VBlankIntr` before its copy, and the hook calls `VBlankIntr`
  instead of a handler kept in `STATE`, which a failed link clears (lines marked `pokeldn:`).
- `speed.s`: `install` leaves the copy calling `VBLANK_INTR` instead of the handler it finds.
- Every hook: `RESIDENT` is `0x03002B00`, not `0x0203FC00`
  ([docs/frlg_rom.md](../../docs/frlg_rom.md#where-a-payload-can-live)).

Keep this file current whenever the vendored copy is rebased or modified.
