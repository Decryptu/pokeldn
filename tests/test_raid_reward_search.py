"""Sword/Shield Max Raid (Host): the bosses that give a wanted reward, and the rewards a pick leaves
(pokeldn.swsh.raid.reward_bosses, pokeldn.app.raid_rewards)."""
import pytest

from pokeldn.app import raid_rewards
from pokeldn.swsh import raid

BOTTLE_CAP, EXP_CANDY_L = 795, 1129


def test_every_boss_found_is_one_a_guest_accepts_the_item_from():
    found = raid.reward_bosses(BOTTLE_CAP)
    assert found
    for species, form, gigantamax, rank, count in found:
        row = raid.hosted_row(species, form, gigantamax)
        assert raid.fitting_rewards(row, rank, [(BOTTLE_CAP, count or 1)])[1] == []


def test_a_boss_is_found_only_at_the_ranks_a_den_holds_it_at():
    # Gigantamax Charizard: five-star dens only.
    ranks = {b[3] for b in raid.reward_bosses(BOTTLE_CAP) if b[:3] == (6, 0, True)}
    assert ranks == {4}


def test_a_bonus_row_keeps_its_count_and_a_drop_has_none():
    assert all(count is None for *_, count in raid.reward_bosses(BOTTLE_CAP))
    assert all(count for *_, count in raid.reward_bosses(EXP_CANDY_L))


def test_the_highest_rank_comes_first():
    ranks = [b[3] for b in raid.reward_bosses(EXP_CANDY_L)]
    assert ranks == sorted(ranks, reverse=True)


def test_every_item_offered_finds_a_boss():
    assert all(raid.reward_bosses(item) for item in sorted(raid.reward_items())[:40])


@pytest.mark.parametrize("rows, own, item, count, expected", [
    # No rows: the den's own already hold it, so they stay the den's own.
    ([], [(1, 1), (2, 5)], 2, 5, []),
    # The den's own cut at the record's rows lose it: written out, the item last.
    ([], [(i, 1) for i in range(1, 21)], 18, None,
     [{"item_id": str(i), "quantity": "1"} for i in range(1, 15)] + [{"item_id": "18", "quantity": "1"}]),
    # Rows the new den refuses go; the item joins at its bonus count.
    ([{"item_id": "1", "quantity": "1"}, {"item_id": "9", "quantity": "1"}], [(1, 1)], 3, 2,
     [{"item_id": "1", "quantity": "1"}, {"item_id": "3", "quantity": "2"}]),
    # A bonus at another count than the den's is refused.
    ([{"item_id": "3", "quantity": "7"}], [(1, 1), (3, 2)], 3, 2, []),
    # Already there: unchanged.
    ([{"item_id": "1", "quantity": "4"}], [(1, 1)], 1, None, [{"item_id": "1", "quantity": "4"}]),
])
def test_the_rewards_a_pick_leaves(rows, own, item, count, expected):
    choices = {1: None, 3: 2, **{i: None for i, _ in own if i not in (1, 3)}}
    assert raid_rewards.with_wanted(rows, choices, own, item, count) == expected
