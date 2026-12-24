---
title: Code organization
---

# Code organization

The CLI and desktop app share the tool catalog in [`pokeldn/app/catalog.py`](https://github.com/Decryptu/pokeldn/blob/main/pokeldn/app/catalog.py).
Launchers in `bin/` own argument parsing and session orchestration. Game packages own wire formats
and state machines. The shared LDN and Pia transport in `pokeldn/ldn/` is game-independent.
[`services/pkhex/`](https://github.com/Decryptu/pokeldn/tree/main/services/pkhex) builds and validates Pokémon for both interfaces.

## Pokémon preparation

PKHeX checks the final offer before a trade. An imported Pokémon keeps its original trainer unless
the user explicitly requests a change. See [Original trainer](gui.md#original-trainer) and
[The HOME tracker setting](gui.md#the-home-tracker-setting).

In FireRed and LeafGreen, the Unown letter depends on its PID. PKHeX's Method H generator ignores
shiny requests, and its encounter data lists Z for Viapois Chamber's 1% slot, where the game lists !
([wild_encounter.c](https://github.com/pret/pokefirered/blob/master/src/wild_encounter.c)). The builder
rolls Tanoby slots itself. PKHeX's legality check accepts that !.

### Choosing the encounter

Choose an encounter to restrict the search to one location, kind and game version, or to one gift
card. The picker shows the level range, the species originally met and whether it can be shiny.
A build without a selection searches the available encounters for a legal match.

### Showdown sets

Paste a Showdown set to fill an offer. The trade queue accepts multiple sets in order. Unsupported
options that can be skipped produce a note. Unreadable sets and illegal requests are refused.

### Trade back

Send it back (`--trade-back`) follows each queued trade with a return trade. Trade again when
prompted to receive the same record back, including any evolution the console applies. This mode
is for local trades.

An emulated French FireRed traded a Kadabra and received it back as a legal Alakazam. An emulated
Shield traded Kubfu for Onix, received Kubfu back for the Onix and then left on B.

### Pokemon the console shows

Save the Pokemon the console shows (`--save-shown FOLDER`) writes shown records before trade
confirmation. The app keeps those files in `Shown`, separate from received trades and the Bank.

### Ending a run

A host normally stops after the console leaves following a trade. FireRed and LeafGreen hosts also
stop if the console leaves before trading. A joiner follows the console's session. Scarlet/Violet,
Legends Arceus and Legends Z-A can resume searching after a seat with no trade.

The time limit (`--seconds` for a host, `--hold` for a joiner's seat) counts from the last completed
trade, so it closes an idle session and never a queue that is still trading.

Use `--hold-after-trade N` to leave N seconds after the last queued trade.

## Verification

The [CI workflow](https://github.com/Decryptu/pokeldn/blob/main/.github/workflows/check.yml)
defines the build and test commands.
