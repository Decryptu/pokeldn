"""How many reward rows a hosted raid's record holds, per game, and the rewards a hosted Sword/Shield
den can give; the rewards editor's bundles are in gui/views/rewards.py."""
from pathlib import Path

from pokeldn.sv.raid import REWARD_ROWS as SV_ROWS
from pokeldn.swsh.raid import REWARD_SLOTS as SWSH_ROWS

ROWS = {"sv": SV_ROWS, "swsh": SWSH_ROWS}


def rows(game: str) -> int:
    return ROWS.get(game, SV_ROWS)


def swsh_den(boss_file: str = "", gigantamax: bool = False, event=None, event_boss: str = ""):
    """-> {item: count or None} a guest accepts from the den a hosted Sword/Shield raid shows, as
    `bin/swsh_host.py` builds it (docs/swsh_raid.md, The boss record); a count of None is any count.
    `event` and `event_boss` ("version:stars:number:area") name an event boss in place of `boss_file`.
    None when no boss is chosen or no base den holds it: a guest then refuses the raid at its boss."""
    from pokeldn import gen8
    from pokeldn.pokemon import SERVICE, BuilderError
    from pokeldn.swsh import pokemon, raid, raid_event
    try:
        if event is not None:
            version, stars, number, area = event_boss.split(":", 3)
            rank = int(stars) - 1
            versions = {name.lower(): n for n, name in raid_event.VERSIONS.items()}
            boss = event.choices(versions[version], rank, area)[int(number) - 1]
            boss_pk8 = raid_event.boss_pk8(boss)
        elif boss_file:
            plain = bytearray(gen8.load(Path(boss_file).expanduser().read_bytes()))
            if gigantamax:
                plain[raid.PK8_GIGANTAMAX] |= 0x10
            boss_pk8 = raid.boss_record(pokemon.encrypt(bytes(plain)))
            # The host advertises the rank of the den seed it rolls the boss from.
            rank = SERVICE.raid_boss(pokemon.encrypt(bytes(plain)),
                                     raid.rank_for_level(gen8.read(bytes(plain))["level"]))["rank"]
        else:
            return None
        row, rank = raid.boss_den(boss_pk8, rank)
    except (OSError, ValueError, KeyError, IndexError, BuilderError):
        return None
    return None if row is None else raid.reward_choices(row, rank)


def bosses_giving(item: int, event=None) -> list[tuple]:
    """-> (species, form, gigantamax, rank, count or None, event boss key or "") for each Sword/Shield
    boss a hosted raid can show whose den rewards a guest accepts `item` in (docs/swsh_raid.md, The boss
    record), highest rank first. With `event`, its hostable bosses at their own rank, each with the key
    the Event boss field takes ("version:stars:number:area"); else every base den boss at each rank a den
    holds it at. A count of None is a drop, sent at any count; a number is the bonus row's fixed count."""
    from pokeldn.swsh import raid, raid_event
    if event is None:
        return [(*boss, "") for boss in raid.reward_bosses(item)]
    out = []
    for version, stars, number, area, boss in raid_event.hostable(event):
        row = raid.hosted_row(boss.species, boss.form, boss.gigantamax)
        choices = raid.reward_choices(row, stars - 1) if row is not None else {}
        if item in choices:
            out.append((boss.species, boss.form, bool(boss.gigantamax), stars - 1, choices[item],
                        f"{version}:{stars}:{number}:{area}"))
    return sorted(out, key=lambda b: (-b[3], b[0], b[1], b[2], b[5]))


def with_wanted(rows: list[dict], choices: dict, own: list[tuple], item: int, count: int | None) -> list[dict]:
    """-> the Rewards field's rows for a new boss chosen to give `item`: the rows its den `choices` accept
    (a bonus at its count), with `item` among them. No rows (the den's own, `own`, the first SWSH_ROWS a
    host sends) stays so when `item` is one of those; else the den's own are written out with `item` in
    place of the last that does not fit."""
    kept = [dict(row) for row in rows
            if str(row.get("item_id", "")).isdigit() and int(row["item_id"]) in choices
            and choices[int(row["item_id"])] in (None, int(row["quantity"]) if str(row.get("quantity", "")).isdigit() else -1)]
    if not rows or not kept:
        if any(i == item for i, _ in own[:SWSH_ROWS]):
            return []
        kept = [{"item_id": str(i), "quantity": str(n)} for i, n in own[:SWSH_ROWS]]
    if any(int(row["item_id"]) == item for row in kept):
        return kept
    wanted = {"item_id": str(item), "quantity": str(count or 1)}
    return kept[:SWSH_ROWS - 1] + [wanted]
