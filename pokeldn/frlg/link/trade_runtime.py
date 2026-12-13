"""Role-neutral runtime helpers shared by FRLG trade entry points."""

import os
import time

from pokeldn import console_trainer, for_receiver
from pokeldn.app import screen
from pokeldn.frlg.save import mon as monmod


def console_party(party, lp, owned, log=print):
    """-> `party` with each entry `owned` marks (1-based, file order) made the save's own that the console's
    LinkPlayer `lp` names; None for a LinkPlayer not yet seen (pokeldn.for_receiver.remake)."""
    heard = console_trainer.link_player_fields(lp) if lp is not None else None
    records = [mon.party_bytes() for mon in party]
    made = for_receiver.remake("frlg", records, set(owned), heard, bytes, log=log)
    return [mon if new == old else monmod.Mon.from_pk3(new) for mon, old, new in zip(party, records, made)]


class ConsoleLog:
    def __init__(self, verbose, prefix="", *, start=None, output=print):
        self.verbose = bool(verbose)
        self.prefix = prefix
        self.start = time.monotonic() if start is None else start
        self.output = output

    def _ts(self):
        return f"[{time.monotonic() - self.start:7.1f}s]"

    def __call__(self, *parts):
        if self.verbose:
            if self.prefix:
                self.output(self._ts(), self.prefix, *parts)
            else:
                self.output(self._ts(), *parts)

    def info(self, *parts):
        if not self.verbose:
            self.output(self._ts(), *parts)


def parse_slots(spec, trades, party_len):
    if not spec:
        return None
    try:
        slots = [int(value) for value in spec.split(",") if value != ""]
    except ValueError as exc:
        raise ValueError(f"--slots must be a comma list of integers, got {spec!r}") from exc
    if len(slots) != trades:
        raise ValueError(f"--slots must have {trades} entries (== --trades), got {len(slots)}")
    wire_party = min(party_len, 6)
    extra_reuses = len(slots) - len(set(slots))
    if extra_reuses > max(0, party_len - 6):
        raise ValueError(f"--slots must be distinct (a slot can't be offered twice): {slots}")
    if any(not 0 <= slot < wire_party for slot in slots):
        raise ValueError(f"--slots must each be 0..{wire_party - 1} (party size): {slots}")
    return slots


def load_party(paths, log=lambda *parts: None):
    party = [monmod.Mon.from_file(path) for path in paths]
    for index, pokemon in enumerate(party):
        log(f"  party slot {index}: {pokemon.describe()}")
    return party


def show_offer(engine):
    """The party entry this round offers, on the board's screen (docs/hardware_esp32.md)."""
    if engine.round < engine.trades:
        offered = engine.party[engine.offered_slots[engine.round]]
        screen.offer("frlg", monmod.to_decrypted(offered.raw))


def show_trade_started(engine):
    """START_TRADE: the console's animation begins with the Pokemon it is about to deliver."""
    incoming = engine.incoming_mon()
    screen.received("frlg", monmod.to_decrypted(incoming.raw) if incoming else None)


def show_received(engine):
    """The commit, after the console's animation: the Pokemon is in, then the next round's offer."""
    screen.arrived()
    show_offer(engine)


def received_paths(mons, output_path, output_format, trades):
    if trades == 1:
        return [output_path] if mons else []
    stem, _ = os.path.splitext(output_path)
    paths = []
    for index, pokemon in enumerate(mons, 1):
        species = "".join(char for char in pokemon.species_name if char.isalnum()) \
            or f"sp{pokemon.species}"
        paths.append(f"{stem}_trade{index}_{species}.{output_format}")
    return paths


def shown_party(folder):
    """--save-shown: a callback writing each Pokemon of the console's party, traded or not, as a
    decrypted 100-byte PK3 named by its PID; the trade menu shows the whole party."""
    folder = os.path.expanduser(folder)

    def save(party):
        os.makedirs(folder, exist_ok=True)
        for i in range(len(party) // monmod.PARTY_MON_SIZE):
            pokemon = monmod.Mon(party[i * monmod.PARTY_MON_SIZE:(i + 1) * monmod.PARTY_MON_SIZE])
            if pokemon.is_empty or not pokemon.checksum_ok:
                continue
            path = os.path.join(folder, f"frlg-{pokemon.pid:08x}.pk3")
            pokemon.save_pk3(path)
            print(f"[pokemon] saved the Pokemon the console showed, {path}", flush=True)
    return save


def save_received_mons(mons, *, output_path, output_size, output_format, trades,
                       log=lambda *parts: None, output=print):
    mons = list(mons)
    if not mons:
        return 0
    paths = received_paths(mons, output_path, output_format, trades)
    if trades == 1:
        pokemon, path = mons[0], paths[0]
        saver = pokemon.save_ek3 if output_format == "ek3" else pokemon.save_pk3
        saver(path, size=output_size)
        log(f"\nReceived: {pokemon.describe()}")
        getattr(log, "info", log)(f"Received: {pokemon.species_name} (#{pokemon.species})")
        output(f"Saved -> {path} ({output_format}, {output_size}B)")
        return 1

    log(f"\nReceived {len(mons)} mon(s) over {trades} trade(s):")
    getattr(log, "info", log)(f"Received {len(mons)} mon(s) over {trades} trade(s):")
    for index, (pokemon, path) in enumerate(zip(mons, paths), 1):
        saver = pokemon.save_ek3 if output_format == "ek3" else pokemon.save_pk3
        saver(path, size=output_size)
        log(f"  trade {index}: {pokemon.describe()}")
        getattr(log, "info", log)(f"  trade {index}: {pokemon.species_name} (#{pokemon.species})")
        output(f"    saved -> {path} ({output_format}, {output_size}B)")
    return len(mons)
