---
title: Online trade
---
# Online trade

An online trade joins two players far apart: each board hosts a local trade with its own console,
and the two apps pass each console's offered Pokemon through public Nostr relays, which only see
encrypted events. Code: `pokeldn/online/`; launcher flags `--online` and `--online-code`.

## The room

Two apps meet when they run the same game with the same code:

    room = sha256("pokeldn online 1|<game>|<code or 'open'>")     64 hex digits

Paired versions share a game key (`frlg`, `sv`). The code is the console's own link code where the
game has one. Two consoles on one desk find each other directly; to test on one desk, give each
console its own local code and put both boards in one room with `--online-code`.

## The relays

| relay | 8 events, one per 2 s |
|---|---|
| relay.primal.net, relay.snort.social, offchain.pub, relay.nostr.net, nostr.oxtr.dev, nostr-pub.wellorder.net | 8 delivered; the default set |
| relay.damus.io | 4 delivered, then bans the address for a while |
| nos.lol, nostr.mom | none (rate-limited) |
| nostr.wine | refuses (paid) |

`POKELDN_RELAYS` (comma-separated URLs) replaces the default set. offchain.pub refuses a burst from an
unknown key and takes paced events. Two apps pair 0.4 s after the second arrives; a 344-byte record
crosses in about 0.15 s.

### Stored events

Measured on relay.primal.net, relay.nostr.net, nostr.oxtr.dev, nos.lol, nostr.mom, offchain.pub and
nostr-pub.wellorder.net:

| event | result |
|---|---|
| from a fresh key | accepted and served back |
| 30402 with a NIP-40 `expiration` | served until expiry, not after |
| 30402 republished with the same `d` | only the newer one served within a minute |
| kind 5 naming a 30402 | only the kind 5 served within a minute |
| kind 5 naming a replaced 30402 only by its `a` address | dropped by five; nostr.oxtr.dev and nostr-pub.wellorder.net keep it until a kind 5 names its own id |
| 30402, kind 5 and kind 1059 with no `expiration` | all still served after 17 days |
| kind 5 naming a kind 1059 | dropped by all six that serve 1059 |
| kind 1059 read by its `p` key | served by six; relay.nostr.net demands AUTH and refuses it |

## Meeting

The two apps discover, invite and acknowledge peers using the protocol in
`pokeldn/online/`. Relays can see the room tag. The room code is shared by the room,
and the two partners derive a separate key for their trade messages.

## The channel

The channel carries each partner's offers, confirmations, withdrawals and
acknowledgements. If the partner leaves before an offer, a new partner can join.

## What crosses

Only the offered record and the trade's state. PKHeX checks a received record before the console
sees it (`pokeldn.online.session.checker`):

| PKHeX finds | the record |
|---|---|
| unparseable, bad checksum, species or form absent from the game, an id past the game's tables | refused, with the reason shown to the sender |
| an unreleased item or move (Sword's items stop at 1607) | refused |
| any other legality flag | offered, flag shown to the receiver |

## In a launcher

A host launcher with `--online` offers the partner's console's record. The local console's offer
goes out as `offer`; the partner's is offered to the local console; the launcher confirms only once
both consoles confirmed; `done` starts the next trade from the box.

FireRed and LeafGreen exchange whole parties. Each host holds its own block until the partner's
console sent the same pair; the console waits with no timer [trade.c:1478]. A block reaches the
console only when PKHeX reads every Pokemon in it. The cursor crosses as `pick` before the record.

A partner that leaves or goes silent 45 s counts as a withdrawal, unless the trade is past its point
of no return. A FireRed or LeafGreen console whose partner left gets `PLAYER_CANCEL_TRADE` for every
pick [trade.c:1712]; a half-done party exchange finishes with an empty party. On Sword the exchanged
record is content 50's ([Sword trades](swsh_trade.md)).

## The GTS

The GTS trades banked Pokemon between players never online together: a player lists a Pokemon from
the [bank](gui.md#the-bank) against up to three wanted species, a level range and optionally a shiny, another answers with one of
theirs, and the lister's app trades when next open. Code: `pokeldn/online/gts.py`,
`pokeldn/app/gts.py`, the app's GTS page.

Listings can request up to three species and can require a shiny. Apps through 0.40.0
show only the first requested species and can send an offer that the lister then refuses.

| step | what happens |
|---|---|
| deposit | the Pokemon must be legal; it leaves the bank and the listing is published |
| offer | legal and matching one want's species, levels and shiny requirement; it leaves the bank, sealed to the listing key; one app holds one waiting offer per listing, which stays open to other players' offers until the lister's app answers; the page marks it with a clock |
| the lister's app opens | stored offers are answered oldest first; the first valid one is traded, the rest refused |
| a trade | the answer carries the listed record; the listing is republished as traded; the received record is banked |
| the offering app opens | the record is checked against the listing's SHA-256 and banked; a refusal, a lost race or a withdrawn listing returns its own Pokemon; it deletes its offer |
| an offer is taken back | its Pokemon returns; a sealed `cancel` tells the lister's app to skip it and the relays are asked to delete it. A trade the lister's app made first still arrives: the received record is banked and the returned one leaves the bank |
| a listing ends | after 30 days its Pokemon returns; an offer's returns once relays have sent every stored answer one hour after the end |
| taken down | republished as withdrawn; its Pokemon returns; later offers are refused |

PKHeX giving no verdict (missing, stopped or over its 10 s) refuses nothing by itself: the record is
checked up to three times a launch. The lister's app then refuses the offer, which returns. The
offering app keeps waiting and checks again at the next launch, since the lister already traded.

Each listing and offer is a folder in `Documents/pokeldn/GTS` (`POKELDN_DATA/GTS` when set) holding
`state.json` (secret key, signed events, answers sent) and the record. An answer is written before it
is published and every live event is resent to each relay that connects. Finished folders are
deleted after 60 days. A round takes about 30 s. The Pokemon a taken offer brought is written there
before the answer leaves: when banking it fails or the app stops first, the app banks it later, and
the folder stays until then.

The relays are those of [Stored events](#stored-events); `POKELDN_GTS_RELAYS` replaces them.
A modified app can keep an offered Pokemon or list one it does not hold; the SHA-256 shows it only
afterwards. A fair exchange with no trusted third party is impossible (Pagnia and Gaertner, 1999).

## Unresolved

- How long a relay keeps an event beyond 24 hours, or one with no expiration.
- How a console answers a host taking its offer back while it holds it: Sword box command 2 (a
  hosting Sword on the confirmation screen began leaving 4 s after command 1 then 2), Scarlet kind 4
  ([its counters](sv.md#the-trade) are read, not measured), Z-A `0103`, Brilliant Diamond 0x45 after the console's pick. Let's Go and Legends Arceus hold.
- Whether a Z-A takes a pick with no preview, and whether a Legends Arceus takes a second selector 4.
- How long a retail console waits at the box for the partner, beyond a minute.
