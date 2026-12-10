---
title: Host implementation
parent: FireRed and LeafGreen
nav_order: 7
---

# Host implementation

The FireRed and LeafGreen trade and Mystery Gift hosts share the
[FRLG link code](https://github.com/Decryptu/pokeldn/tree/main/pokeldn/frlg/link).

## Trade and room-exit lifecycle

After the last trade, select **CANCEL** and confirm **YES** on the console. The room ends only
when both players cancel [trade.c:1716].

If `--hold-after-trade N` expires before the console cancels, the console shows a wireless link
error. Press A to return to the counter with the completed trades in the reloaded save
[link.c:1540-1560].

## Retail departure timing

In 13 retail FireRed host trades the console sent `D` 0.1 s after its first
`READY_CLOSE_LINK` and left LDN 0.5 to 4.0 s after it. The post-close grace therefore
did not expire during a normal close.

## Multiple peers

The host serves one Switch. More peers would need separate Pia state and an RFU policy for
multiple players.
