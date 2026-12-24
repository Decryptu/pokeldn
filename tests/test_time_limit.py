"""A run's time limit (--seconds, --hold) counts from its last completed trade (pokeldn.ldn.time_is_up)."""

import pathlib
import types

import pytest

from pokeldn import ldn

BIN = pathlib.Path(__file__).resolve().parents[1] / "bin"
LAUNCHERS = ["bdsp_host", "lgpe_host", "pla_host", "sv_host", "swsh_host", "za_host",
             "lgpe_join", "pla_join", "sv_join", "swsh_connect", "za_join"]


def test_a_completed_trade_starts_the_limit_over(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ldn, "_time", types.SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(ldn, "_done", {})
    monkeypatch.setattr(ldn, "_done_at", None)
    assert not ldn.time_is_up(899, 900) and ldn.time_is_up(900, 900)
    for trade in range(1, 41):                      # one every 45 seconds: 30 minutes
        now[0] += 45
        ldn.show_done()
        assert not ldn.time_is_up(45 * trade, 900)
    now[0] += 899
    assert not ldn.time_is_up(40 * 45 + 899, 900)
    now[0] += 1
    assert ldn.time_is_up(40 * 45 + 900, 900)


def test_a_raid_keeps_its_own_limit(monkeypatch):
    monkeypatch.setattr(ldn, "_done", {})
    monkeypatch.setattr(ldn, "_done_at", None)
    ldn.show_done("raid")
    assert ldn.time_is_up(600, 600)


@pytest.mark.parametrize("name", LAUNCHERS)
def test_every_trade_launcher_ends_by_it(name):
    text = (BIN / f"{name}.py").read_text(encoding="utf-8")
    assert "time_is_up(" in text and "+ args.seconds\n    seen" not in text
