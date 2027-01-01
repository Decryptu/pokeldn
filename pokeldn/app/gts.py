"""The GTS as the app runs it: a banked Pokemon deposited against a wanted species, offers on other
players' listings, and the answers. Each listing and offer is a folder in the GTS folder holding its
key, its record and its signed events, so an app opened later answers and settles where it stopped
[pokeldn.online.gts, docs/online.md, The GTS]."""
import json
from collections import deque
import os
import shutil
import threading
import time
from pathlib import Path

from pokeldn.app import bank
from pokeldn.app.paths import GTS
from pokeldn.online import gts, relays
from pokeldn.pokemon import EXTENSIONS

TICK = 5.0
REPUBLISH = 6 * 3600
PURGE_AFTER = 60 * 86400
LISTINGS_SHOWN = 300
OFFERS_HELD = 256
ANSWERS_KEPT = 256
CHECKS_PER_MINUTE = 6
CHECK_TRIES = 3         # checks one record gets in a launch when PKHeX gives no verdict


class GtsError(Exception):
    pass


class Unchecked(GtsError):
    """PKHeX gave no verdict, which says nothing about the record: it is checked again."""


def check(game, record):
    """-> (why the GTS refuses it or "", what PKHeX said), or Unchecked. Nobody watches an answer go out,
    so only a Pokemon PKHeX finds legal is deposited, offered or taken."""
    from pokeldn import pokemon
    try:
        reply = pokemon.SERVICE.check_bytes(game, record)
    except (OSError, pokemon.NoVerdict) as exc:
        raise Unchecked(f"PKHeX could not check it ({exc})") from exc
    except pokemon.BuilderError as exc:
        return f"PKHeX could not read it ({exc})", {}
    if not reply.get("legal"):
        report = [line.strip() for line in str(reply.get("report", "")).splitlines() if line.strip()]
        return f"PKHeX finds it not legal ({report[0] if report else 'not legal'})", reply
    return "", reply


def wanted(state) -> tuple:
    """A listing state's wants: "wants" holds the first, "also" (absent before it existed) the rest."""
    return tuple(gts.Wants(**w) for w in [state["wants"], *state.get("also", [])])


class Service:
    """States: each one a dict saved as <folder>/<id>/state.json.

    listing: status active, traded, withdrawn or ended; answers maps each offer id to the signed wrap
    that answered it. offer: status waiting, traded or returned; "cancel" is the signed wrap that takes it back."""

    def __init__(self, folder=None, bank_dir=None, trainer="", app="", validate=check, log=print,
                 pool_factory=None, clock=time.time):
        self.folder = Path(folder or GTS)
        self.bank_dir = bank_dir
        self.trainer, self.app, self.validate, self.log, self.clock = trainer, app, validate, log, clock
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.states: dict[str, dict] = {}
        self.listings: dict[tuple, gts.Listing] = {}   # (key, d) -> the newest seen
        self.browsed: set[str] = set()                  # relays that finished sending stored listings
        self.caught_up = 0.0                            # when a relay last finished sending our wraps
        self.held: list[tuple] = []                     # offers stored before that, answered oldest first
        self.cancelled: set[tuple] = set()              # (offer id, the key that sent both) taken back
        self.tries: dict[str, int] = {}                 # wrap id -> its checks without a verdict
        self.unchecked: set[str] = set()                # our offers whose trade PKHeX has not checked yet
        self.listeners: list = []
        self.last_republish = 0.0
        self.checks = deque()
        factory = pool_factory or (lambda on_event, on_eose, on_change: relays.RelayPool(
            gts.relay_urls(), on_event, log=log, on_eose=on_eose, on_change=on_change,
            max_size=gts.EVENT_LIMIT + 256))
        self.pool = factory(self._on_event, self._on_eose, self._on_relay)
        self.thread = threading.Thread(target=self._run, name="gts", daemon=True)

    # Lifetime

    def start(self, thread=True):
        self._load()
        self._subscribe()
        self.pool.start()
        if thread:
            self.thread.start()

    def close(self):
        self.closed.set()
        threading.Thread(target=self.pool.close, name="gts close", daemon=True).start()

    def connected(self) -> int:
        return self.pool.connected()

    def _load(self):
        if not self.folder.is_dir():
            return
        for path in self.folder.glob("*/state.json"):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(state, dict) and state.get("id") == path.parent.name:
                self.states[state["id"]] = state

    def _save(self, state):
        state["changed"] = self.clock()
        home = self.folder / state["id"]
        home.mkdir(parents=True, exist_ok=True)
        tmp = home / "state.tmp"
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        os.replace(tmp, home / "state.json")

    def _changed(self):
        for listener in list(self.listeners):
            try:
                listener()
            except Exception as exc:
                self.log(f"[gts] a listener failed: {type(exc).__name__} {exc}")

    # What the page shows

    def mine(self) -> list[dict]:
        with self.lock:
            return sorted((dict(s) for s in self.states.values()), key=lambda s: s.get("created", 0),
                          reverse=True)

    def browse(self, has: int | None = None, wants: int | None = None):
        """Ask the relays for open listings, all of them or those with or wanting one species."""
        tag = gts.has_tag(has) if has else gts.wants_tag(wants) if wants else gts.TAG
        with self.lock:
            self.browsed = set()
        self.pool.subscribe("gts-browse", {"kinds": [gts.LISTING], "#t": [tag], "limit": LISTINGS_SHOWN})

    def open_listings(self, has: int | None = None, wants: int | None = None,
                      shiny: bool = False) -> list[gts.Listing]:
        """`shiny` keeps listings whose offered Pokemon is shiny."""
        now = self.clock()
        with self.lock:
            own = {s["key"] for s in self.states.values() if s["role"] == "listing"}
            found = [x for x in self.listings.values() if x.open(now) and x.key not in own
                     and (not has or x.pokemon.get("species_id") == has)
                     and (not wants or any(w.species == wants for w in x.wanted))
                     and (not shiny or x.pokemon.get("shiny"))]
        return sorted(found, key=lambda x: x.created, reverse=True)

    def offered(self, listing: gts.Listing) -> dict | None:
        """Our offer waiting on this listing; the listing stays open to others until the lister's app answers."""
        with self.lock:
            return next((dict(s) for s in self.states.values()
                         if s["role"] == "offer" and s["status"] == "waiting" and s["listing"]["pubkey"] == listing.key
                         and gts._tag(s["listing"], "d") == listing.d), None)

    def loaded(self) -> int:
        """Relays that finished sending the stored listings asked for."""
        with self.lock:
            return len(self.browsed)

    # The player's actions

    def deposit(self, entry: bank.Entry, *wants: gts.Wants) -> dict:
        """Take a banked Pokemon out of the bank and list it until LIFETIME passes or an offer matching
        any of `wants` (1 to gts.MAX_WANTS) arrives."""
        if not 1 <= len(wants) <= gts.MAX_WANTS:
            raise GtsError(f"A listing asks for 1 to {gts.MAX_WANTS} Pokemon.")
        record = bank.data(entry)
        reason, info = self.validate(entry.game, record)
        if reason:
            raise GtsError(reason)
        identity = relays.Identity()
        now = self.clock()
        d = os.urandom(8).hex()
        expires = int(now + gts.LIFETIME)
        event = gts.listing_event(identity, d, entry.game, info, record, wants, self.trainer, self.app,
                                  expires, created_at=int(now))
        state = {"role": "listing", "id": d, "secret": identity.secret.hex(), "key": identity.public,
                 "game": entry.game, "entry": entry.id, "info": {k: info.get(k) for k in gts.SHOWN},
                 "wants": wants[0].wire(), "expires": expires, "status": "active", "event": event,
                 "answers": {}, "winner": "", "received": "", "partner": "", "created": now}
        if len(wants) > 1:
            state["also"] = [w.wire() for w in wants[1:]]
        with self.lock:
            self._take(state, entry)
            self.states[d] = state
            self._save(state)
        self.pool.publish(event)
        self._subscribe()
        self.log(f"[gts] listed {info.get('species')} for {' or '.join(w.text() for w in wants)}")
        self._changed()
        return state

    def withdraw(self, state_id: str):
        """Take a listing down and put its Pokemon back in the bank. An offer that arrives later is
        refused."""
        with self.lock:
            state = self.states[state_id]
            if state["status"] != "active":
                raise GtsError("This listing is no longer open.")
            event = self._relist(state, "withdrawn", expires=min(state["expires"], int(self.clock()) + 3 * 86400))
            state["status"] = "withdrawn"
            self._give_back(state)
            self._save(state)
        self.pool.publish(event)
        self._changed()

    def offer(self, listing: gts.Listing, entry: bank.Entry) -> dict:
        """Send a banked Pokemon to a listing. It waits outside the bank until the lister's app answers:
        their Pokemon comes back, or a refusal and ours comes back."""
        now = self.clock()
        if not listing.open(now):
            raise GtsError("This listing is no longer open.")
        if self.offered(listing):
            raise GtsError("Your offer on this listing is already waiting for the lister.")
        record = bank.data(entry)
        reason, info = self.validate(entry.game, record)
        if reason:
            raise GtsError(reason)
        why = gts.refusal(listing.wanted, int(info.get("species_id") or 0), int(info.get("level") or 0),
                          bool(info.get("shiny")))
        if why:
            raise GtsError(why[0].upper() + why[1:] + ".")
        identity = relays.Identity()
        event = gts.wrap(identity, listing.key, gts.offer_body(listing, entry.game, record, self.trainer),
                         expires=listing.expires + gts.SKEW)
        state = {"role": "offer", "id": "o" + event["id"][:16], "secret": identity.secret.hex(),
                 "key": identity.public, "game": entry.game, "entry": entry.id,
                 "info": {k: info.get(k) for k in gts.SHOWN}, "listing": listing.event,
                 "expires": listing.expires, "status": "waiting", "event": event, "why": "",
                 "received": "", "created": now}
        with self.lock:
            self._take(state, entry)
            self.states[state["id"]] = state
            self._save(state)
        self.pool.publish(event)
        self._subscribe()
        self.log(f"[gts] offered {info.get('species')} for {listing.pokemon.get('species')}")
        self._changed()
        return state

    def take_back(self, state_id: str):
        """Cancel a waiting offer and put its Pokemon back in the bank. A trade the lister's app made before
        it learned of this still arrives, and _settle then makes the exchange."""
        if not self.caught_up:
            raise GtsError("The relays have not sent the lister's answers yet. Try again in a moment.")
        with self.lock:
            state = self.states[state_id]
            if state["status"] != "waiting":
                raise GtsError("This offer is no longer waiting.")
            if state_id in self.unchecked:
                raise GtsError("The lister already traded; PKHeX still has to check what came back.")
            identity = relays.Identity(bytes.fromhex(state["secret"]))
            listing = gts.parse_listing(state["listing"])
            state["cancel"] = gts.wrap(identity, listing.key, gts.cancel_body(listing.d, state["event"]["id"]),
                                       expires=listing.expires + gts.SKEW)
            self._return(state, "you took it back")
            self.pool.publish(state["cancel"])
            self._delete(state, identity)
        self._subscribe()
        self._changed()

    def forget(self, state_id: str):
        """Drop a finished listing or offer from the page; its Pokemon is wherever it ended."""
        with self.lock:
            state = self.states.get(state_id)
            if state is None or state["status"] in ("active", "waiting"):
                return
            if state.get("to_bank") and not self._bank_trade(state):
                return
            self.states.pop(state_id)
            shutil.rmtree(self.folder / state_id, ignore_errors=True)
        self._subscribe()
        self._changed()

    # Moving the record between the bank and the GTS folder

    def _take(self, state, entry):
        home = self.folder / state["id"]
        home.mkdir(parents=True, exist_ok=True)
        extension = Path(entry.path).suffix
        shutil.move(entry.path, home / f"record{extension}")
        meta = Path(entry.path).with_suffix(".json")
        if meta.exists():
            shutil.move(str(meta), home / "record.json")
        state["file"] = f"record{extension}"

    def _record(self, state) -> bytes:
        return (self.folder / state["id"] / state["file"]).read_bytes()

    def _give_back(self, state):
        home = self.folder / state["id"]
        target = Path(self.bank_dir or bank.BANK)
        target.mkdir(parents=True, exist_ok=True)
        record = home / state["file"]
        if record.exists():
            shutil.move(str(record), target / f"{state['entry']}{record.suffix}")
        if (home / "record.json").exists():
            shutil.move(str(home / "record.json"), target / f"{state['entry']}.json")

    def _let_go(self, state):
        """The Pokemon went to the other player."""
        for name in (state["file"], "record.json"):
            (self.folder / state["id"] / name).unlink(missing_ok=True)

    def _received(self, state, game) -> Path:
        return self.folder / state["id"] / f"received.{EXTENSIONS[game]}"

    def _bank_received(self, state, game, record, info) -> str:
        path = self._received(state, game)
        path.write_bytes(record)
        entry = bank.deposit(game, str(path), info, folder=self.bank_dir)
        return entry.id if entry else ""

    def _bank_trade(self, state) -> bool:
        """Bank what a taken offer brought. Its record and "to_bank" were saved before the answer left, so
        the clock repeats this until it works, in this launch or a later one; the bank keeps no second copy."""
        kept = state["to_bank"]
        try:
            entry = bank.deposit(kept["game"], str(self._received(state, kept["game"])), kept["info"],
                                 folder=self.bank_dir)
            self._let_go(state)
        except OSError:
            return False
        state["received"] = entry.id if entry else ""
        del state["to_bank"]
        self._save(state)
        return True

    def _relist(self, state, status, expires=None, winner=""):
        identity = relays.Identity(bytes.fromhex(state["secret"]))
        state["expires"] = expires or state["expires"]
        state["event"] = gts.listing_event(
            identity, state["id"], state["game"], state["info"], self._record(state),
            wanted(state), self.trainer, self.app, state["expires"], status=status,
            winner=winner, created_at=max(int(self.clock()), state["event"]["created_at"] + 1))
        return state["event"]

    # Relays

    def _subscribe(self):
        with self.lock:
            keys = [s["key"] for s in self.states.values()
                    if (s["role"] == "listing" and s["status"] != "ended") or s["status"] == "waiting" or s.get("cancel")]
            waiting = [gts.parse_listing(s["listing"]) for s in self.states.values()
                       if s["role"] == "offer" and s["status"] == "waiting"]
        filters = [{"kinds": [gts.WRAP], "#p": keys}] if keys else []
        if any(waiting):
            filters.append({"kinds": [gts.LISTING], "authors": sorted({x.key for x in waiting if x}),
                            "#d": sorted({x.d for x in waiting if x})})
        if filters:
            self.pool.subscribe("gts-mine", *filters)

    def _live(self) -> list[dict]:
        """Every event of ours a relay should still hold."""
        now = self.clock()
        events = []
        with self.lock:
            for state in self.states.values():
                if state["role"] == "listing":
                    if state["status"] != "ended" and now < state["expires"]:
                        events.append(state["event"])
                    events += list(state["answers"].values())
                elif state["status"] == "waiting":
                    events.append(state["event"])
                if state.get("cancel"):
                    events.append(state["cancel"])
                if state.get("deletion"):
                    events.append(state["deletion"])
        # A relay refuses an event past its NIP-40 expiration; a traded listing and its answers outlive theirs.
        return [e for e in events if int(gts.expiration(e) or now + 1) > now]

    def _on_relay(self, relay):
        if relay.connected:
            for event in self._live():
                relay.send(["EVENT", event])

    def _on_eose(self, url, sub_id):
        with self.lock:
            if sub_id == "gts-browse":
                self.browsed.add(url)
            elif sub_id == "gts-mine":
                self.caught_up = self.clock()
                held, self.held = sorted(self.held, key=lambda h: h[0]), []
                for _, state_id, body in held:
                    if state_id in self.states:
                        self._resume(self.states[state_id], body)
        self._changed()

    def _on_event(self, event):
        if not isinstance(event, dict):
            return
        kind = event.get("kind")
        if kind == gts.LISTING:
            listing = gts.parse_listing(event)
            if listing is None or listing.created > self.clock() + gts.SKEW:
                return
            with self.lock:
                known = self.listings.get((listing.key, listing.d))
                if known is None or listing.created > known.created:
                    if known is None and len(self.listings) >= LISTINGS_SHOWN:
                        oldest = min(self.listings, key=lambda k: self.listings[k].created)
                        if listing.created <= self.listings[oldest].created:
                            oldest = None
                        if oldest is not None:
                            del self.listings[oldest]
                    if known is not None or len(self.listings) < LISTINGS_SHOWN:
                        self.listings[(listing.key, listing.d)] = listing
                for state in list(self.states.values()):
                    if (state["role"] == "offer" and state["status"] == "waiting"
                            and state["listing"]["pubkey"] == listing.key
                            and gts._tag(state["listing"], "d") == listing.d
                            and listing.created >= state["listing"]["created_at"]):
                        self._listing_moved(state, listing)
            self._changed()
        elif kind == gts.WRAP:
            if not gts._event(event, gts.WRAP):
                return
            to = gts._tag(event, "p")
            with self.lock:
                state = next((s for s in self.states.values() if s["key"] == to), None)
                if state is None:
                    return
                body = gts.unwrap(relays.Identity(bytes.fromhex(state["secret"])), event)
                if body is None:
                    return
                if state["role"] == "listing" and body.get("t") == "offer":
                    if body["listing"] != state["id"]:
                        return
                    if self.caught_up:
                        self._answer(state, body)
                    else:       # a relay sends stored events newest first; the first offer made wins
                        self._hold(event["created_at"], state, body)
                elif state["role"] == "listing" and body.get("t") == "cancel":
                    if len(self.cancelled) < OFFERS_HELD:
                        self.cancelled.add((body["offer"], body["from"]))
                elif (state["role"] == "offer" and body.get("t") in ("trade", "refused")
                      and body.get("offer") == state["event"]["id"] and body["from"] == state["listing"]["pubkey"]):
                    listing = gts.parse_listing(state["listing"])
                    if listing and body["listing"] == listing.d:
                        self._settle(state, body)
            self._changed()

    # The lister's app answers an offer

    def _hold(self, created, state, body):
        if (len(self.held) < OFFERS_HELD
                and not any(h[2]["id"] == body["id"] for h in self.held)):
            self.held.append((created, state["id"], body))

    def _resume(self, state, body):
        (self._answer if state["role"] == "listing" else self._settle)(state, body)

    def _retry(self, state, body, problem) -> bool:
        """Hold a wrap PKHeX gave no verdict on for another check; False once it had CHECK_TRIES."""
        tries = self.tries.pop(body["id"], 0) + 1
        self.log(f"[gts] check {tries} of {CHECK_TRIES} for {state['info'].get('species')}: {problem}")
        if tries >= CHECK_TRIES:
            return False
        self.tries[body["id"]] = tries
        self._hold(self.clock(), state, body)
        return True

    def _answer(self, state, body):
        offer_id = body["id"]
        if offer_id in state["answers"]:
            self.pool.publish(state["answers"][offer_id])
            return
        if (offer_id, body["from"]) in self.cancelled:
            return
        if len(state["answers"]) >= ANSWERS_KEPT and state["status"] != "active":
            return
        now = self.clock()
        while self.checks and now - self.checks[0] >= 60:
            self.checks.popleft()
        if len(self.checks) >= CHECKS_PER_MINUTE:
            self._hold(now, state, body)
            return
        self.checks.append(now)
        identity = relays.Identity(bytes.fromhex(state["secret"]))
        record, game = gts.record_of(body), body.get("game")
        info = {}
        if state["status"] == "traded":
            why = "another offer was taken first"
        elif state["status"] != "active" or now >= state["expires"]:
            why = "the listing has ended"
        elif game not in EXTENSIONS or record is None:
            why = "the offer carries no Pokemon"
        else:
            try:
                why, info = self.validate(game, record)
            except Unchecked as exc:
                if self._retry(state, body, exc):
                    return
                why = str(exc)
            why = why or gts.refusal(wanted(state), int(info.get("species_id") or 0),
                                     int(info.get("level") or 0), bool(info.get("shiny")))
        expires = int(now + gts.LIFETIME)
        if why:
            reply = gts.wrap(identity, body["from"], gts.refusal_body(state["id"], offer_id, why), expires)
            if len(state["answers"]) < ANSWERS_KEPT:
                state["answers"][offer_id] = reply
                self._save(state)
            self.pool.publish(reply)
            self.log(f"[gts] refused an offer on {state['info'].get('species')}: {why}")
            return
        self._received(state, game).write_bytes(record)     # a full disk stops here, with nothing answered
        reply = gts.wrap(identity, body["from"],
                         gts.trade_body(state["id"], offer_id, state["game"], self._record(state)), expires)
        sold = self._relist(state, "traded", winner=offer_id)
        state.update(status="traded", winner=offer_id, partner=str(body.get("trainer", ""))[:24])
        if len(state["answers"]) >= ANSWERS_KEPT:
            del state["answers"][next(iter(state["answers"]))]
        state["answers"][offer_id] = reply
        state["to_bank"] = {"game": game, "info": {k: v for k, v in info.items() if k not in ("data", "report")}}
        self._save(state)           # before anything leaves: a restart publishes the same answer again
        self.pool.publish(reply)
        self.pool.publish(sold)
        self.log(f"[gts] traded {state['info'].get('species')} for {info.get('species')}")
        if not self._bank_trade(state):
            self.log(f"[gts] {info.get('species')} could not be written to the bank yet: trying again")

    # The offering app learns the answer

    def _settle(self, state, body):
        taken_back = state.get("cancel") and state["status"] == "returned"
        if state["status"] != "waiting" and not (taken_back and body["t"] == "trade"):
            return
        identity = relays.Identity(bytes.fromhex(state["secret"]))
        if body["t"] == "refused":
            self._return(state, str(body.get("why", ""))[:200] or "refused")
        else:
            record, game = gts.record_of(body), body.get("game")
            listing = gts.parse_listing(state["listing"])
            if listing is None or record is None or game not in EXTENSIONS:
                why = "the lister's answer carries no Pokemon"
            elif game != listing.game:
                why = "it is not the game the listing showed"
            elif gts.digest(record) != listing.sha256:
                why = "it is not the Pokemon the listing showed"
            else:
                try:
                    why, info = self.validate(game, record)
                except Unchecked as exc:
                    # The lister already traded: giving ours back now would lose theirs. The offer keeps
                    # waiting, and the relays send this answer again at the next launch.
                    self.unchecked.add(state["id"])
                    self._retry(state, body, exc)
                    state["why"] = f"the lister traded, but {exc}"
                    self._save(state)
                    return
            if why:
                if not taken_back:
                    self._return(state, why)
            else:
                state["received"] = self._bank_received(state, game, record, info)
                state.update(status="traded", why="")
                if taken_back:
                    state["why"] = "the lister had already traded when you took it back"
                    bank.remove(state["entry"], folder=self.bank_dir, forget=False)
                self._let_go(state)
                self._save(state)
                self.log(f"[gts] received {info.get('species', 'a Pokemon')} for {state['info'].get('species')}")
        self._delete(state, identity)
        self._subscribe()

    def _delete(self, state, identity):
        """Kept, and sent again to each relay that connects: a relay down now still drops the event."""
        state["deletion"] = gts.deletion(identity, [state["event"]])
        self._save(state)
        self.pool.publish(state["deletion"])

    def _listing_moved(self, state, listing):
        if listing.status == "traded" and listing.winner and listing.winner != state["event"]["id"]:
            self._return(state, "another offer was taken first")
        elif listing.status == "withdrawn":
            self._return(state, "the lister took the listing down")

    def _return(self, state, why):
        state.update(status="returned", why=why)
        self._give_back(state)
        self._save(state)
        self.log(f"[gts] {state['info'].get('species')} is back in the bank: {why}")

    # The clock

    def _run(self):
        while not self.closed.wait(TICK):
            self.tick()

    def tick(self):
        try:
            changed = self._tick()
        except Exception as exc:
            self.log(f"[gts] {type(exc).__name__}: {exc}")
            return
        if changed:
            self._changed()

    def _tick(self) -> bool:
        now = self.clock()
        changed = False
        with self.lock:
            for state in self.states.values():
                if state.get("to_bank"):
                    changed |= self._bank_trade(state)
            if self.caught_up and self.held:
                held, self.held = sorted(self.held, key=lambda h: h[0]), []
                for _, state_id, body in held:
                    state = self.states.get(state_id)
                    if state is not None:
                        before = (state["status"], len(state.get("answers", ())))
                        self._resume(state, body)
                        changed |= before != (state["status"], len(state.get("answers", ())))
            for state in list(self.states.values()):
                if state["role"] == "listing" and state["status"] == "active" and now >= state["expires"]:
                    # Ended unanswered: no offer is taken after this, whatever arrives.
                    state["status"] = "ended"
                    self._give_back(state)
                    self._save(state)
                    self._delete(state, relays.Identity(bytes.fromhex(state["secret"])))
                    changed = True
                elif (state["role"] == "offer" and state["status"] == "waiting" and self.caught_up >
                      state["expires"] + gts.SKEW + (gts.LIFETIME if state["id"] in self.unchecked else 0)):
                    # The relays sent every stored answer after the listing ended, and none was ours; a trade
                    # PKHeX has not checked stays on them up to LIFETIME longer.
                    self._return(state, "the listing ended with no answer")
                    changed = True
                elif (state["status"] not in ("active", "waiting")
                      and now - state.get("changed", now) > PURGE_AFTER and not state.get("to_bank")):
                    self.states.pop(state["id"])
                    shutil.rmtree(self.folder / state["id"], ignore_errors=True)
                    changed = True
        if now - self.last_republish > REPUBLISH:
            self.last_republish = now
            for event in self._live():
                self.pool.publish(event)
        if changed:
            self._subscribe()
        return changed
