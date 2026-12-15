"""The board's screen shows a host's offer before any console joins (issue 89: Z-A, 0.70.3 for
Sword/Shield). Each host stops here at its radio, so nothing past the first draw runs."""
import pytest

import za_host
from pokeldn.app import screen


class RadioReached(Exception):
    pass


def stop_at_radio(*args, **kwargs):
    raise RadioReached


@pytest.mark.parametrize("extra", [[], ["--trade-back"]])
def test_the_za_host_draws_its_offer_before_a_console_joins(monkeypatch, extra):
    offer = bytes.fromhex("0101b90300bc815801") + bytes(344) + b"\x01"
    drawn = []
    monkeypatch.setattr(screen, "offer", lambda game, record=None, **kw: drawn.append((game, record)))
    monkeypatch.setattr(za_host.pokemon_service, "prepare_file", lambda game, path, fresh=False: path)
    monkeypatch.setattr(za_host, "load_payloads", lambda args: (b"", b"", b"", [offer]))
    monkeypatch.setattr(za_host.for_receiver, "setup", lambda *a, **kw: None)
    monkeypatch.setattr(za_host, "IpHostTransport", stop_at_radio)
    with pytest.raises(RadioReached):
        za_host.main(["--ip-host", "--trade-offer", "offer.bin", *extra])
    assert drawn == [("za", offer)]


def test_the_za_host_draws_nothing_of_its_own_online(monkeypatch):
    drawn = []
    monkeypatch.setattr(screen, "offer", lambda game, record=None, **kw: drawn.append(game))
    monkeypatch.setattr(za_host, "load_payloads", lambda args: (b"", b"", b"", []))
    monkeypatch.setattr(za_host.online, "partner", lambda *a, **kw: None, raising=False)
    monkeypatch.setattr(za_host, "IpHostTransport", stop_at_radio)
    with pytest.raises((RadioReached, SystemExit)):
        za_host.main(["--ip-host", "--online", "x", "--trade-offer", "offer.bin"])
    assert drawn == []


@pytest.mark.parametrize("extra", [[], ["--trade-back"]])
def test_the_bdsp_host_draws_its_offer_before_a_console_joins(monkeypatch, tmp_path, extra):
    import types

    import bdsp_host
    record = bytes(range(256)) * 2
    (tmp_path / "offer.pb8").write_bytes(record)
    (tmp_path / "prod.keys").write_text("")
    drawn = []
    monkeypatch.setattr(screen, "offer", lambda game, record=None, **kw: drawn.append((game, record)))
    monkeypatch.setattr(bdsp_host.pokemon_service, "prepare_file", lambda game, path, fresh=False: path)
    monkeypatch.setattr(bdsp_host, "needs_root", lambda: False)
    monkeypatch.setattr(bdsp_host, "resolve_keys", lambda path: str(tmp_path / "prod.keys"))
    monkeypatch.setattr(bdsp_host, "pokemon", types.SimpleNamespace(
        build_from=lambda raw: raw,
        read=lambda raw: {"species": 1, "nickname": "", "ot_name": "", "pid": 0}))
    monkeypatch.setattr(bdsp_host.for_receiver, "setup", lambda *a, **kw: None)
    monkeypatch.setattr(bdsp_host, "HostTransport", stop_at_radio)
    with pytest.raises(RadioReached):
        bdsp_host.main(["--phy", "phy0", "--offer", str(tmp_path / "offer.pb8"), *extra])
    # A plain trade's TradePartner draws its own; a stand-in partner's is drawn by the launcher.
    assert drawn == [("bdsp", record)]
