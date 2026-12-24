"""Pokemon Automation Computer Control against pokeldn.pad: its TCP controller and its JSON files.

The commands and files are written out from its sources (SysbotBase3_ControllerState.h,
SysbotBase3_ProController.cpp, NintendoSwitch_ProControllerState.cpp, TurboMacroTable.cpp)."""
import asyncio
import json
import time

import pytest

from pokeldn.app import macros
from pokeldn.pad import computer_control, macro, service, sysbot

A, B, NEUTRAL = macro.state(["A"]), macro.state(["B"]), macro.NEUTRAL
REST = "0000" * 4


def command(seqnum, ms, buttons="0000000000000000", sticks=REST):
    """seqnum u64, milliseconds u64, buttons u64, four s16, all little-endian, in hex."""
    return f"cqControllerState {seqnum:02x}{'00' * 7}{ms:02x}{'00' * 7}{buttons}{sticks}\r\n"


HOLD_A, HOLD_B = "0100000000000000", "0200000000000000"


def test_a_command_is_read_as_the_board_report():
    # Home (bit 18), Capture (19), Up (13) and Left (12); left stick fully left, right stick fully up.
    seqnum, ms, report = sysbot.parse_command(
        "0700000000000000" "e803000000000000" "00300c0000000000" "0080" "0000" "0000" "ff7f")
    assert (seqnum, ms) == (7, 1000)
    assert report == macro.state(["HOME", "CAPTURE", "UPLEFT"], left=(-1, 0), right=(0, 1))


@pytest.mark.parametrize("bit, name", [
    (0, "A"), (1, "B"), (2, "X"), (3, "Y"), (4, "LSTICK"), (5, "RSTICK"), (6, "L"), (7, "R"), (8, "ZL"),
    (9, "ZR"), (10, "PLUS"), (11, "MINUS"), (12, "LEFT"), (13, "UP"), (14, "RIGHT"), (15, "DOWN")])
def test_every_button_bit(bit, name):
    text = "00" * 16 + (1 << bit).to_bytes(8, "little").hex() + REST
    assert sysbot.parse_command(text)[2] == macro.state([name])


class Board:
    def __init__(self):
        self.connected, self.sent, self.stops, self.lost = True, [], 0, False

    async def send(self, report):
        if self.lost:
            raise ConnectionError("gone")
        self.sent.append((time.monotonic(), report))

    async def stop(self):
        self.stops += 1

    async def close(self):
        self.connected = False

    async def load(self, program):
        pass

    async def play(self):
        pass

    @property
    def reports(self):
        return [r for _, r in self.sent]


def with_service(scenario, monkeypatch):
    board = Board()

    async def connect_any(port=""):
        return board

    monkeypatch.setattr(service, "connect_any", connect_any)

    async def run():
        svc = service.Service()
        reply = await svc.handle({"op": "automation", "on": True, "port": 0})
        host, port = reply["automation"]["address"].split(":")
        assert host == "127.0.0.1"
        try:
            async with asyncio.timeout(20):
                await scenario(svc, board, int(port))
        finally:
            await svc.automation.stop()

    asyncio.run(run())


async def connect(port):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"configure echoCommands 0\r\ngetVersion\r\n")
    # Computer Control takes a line holding "." as the version and wants it to start with "3.".
    assert (await reader.readline()).startswith(b"3.")
    writer.write(b"configure enablePA 1\r\n")
    return reader, writer


async def until(condition):
    while not condition():
        await asyncio.sleep(0.005)


def test_a_program_presses_in_time_and_gets_each_command_back(monkeypatch):
    async def scenario(svc, board, port):
        reader, writer = await connect(port)
        writer.write(b"ping 42\r\n")
        assert await reader.readline() == b"ping 42\r\n"
        writer.write((command(1, 100, HOLD_A) + command(2, 100) + command(3, 100, HOLD_B)).encode())
        acks = [await reader.readline() for _ in range(3)]
        assert acks == [b"cqCommandFinished %d\r\n" % n for n in (1, 2, 3)]
        assert board.reports == [A, NEUTRAL, B, NEUTRAL]
        assert 0.29 <= board.sent[3][0] - board.sent[0][0] < 0.6
        assert board.stops == 1             # the macro the board may play, once
        writer.close()

    with_service(scenario, monkeypatch)


def test_cancel_releases_and_replace_keeps_the_button_held(monkeypatch):
    async def scenario(svc, board, port):
        reader, writer = await connect(port)
        writer.write((command(1, 255, HOLD_A) + command(2, 255, HOLD_B)).encode())
        await until(lambda: board.reports == [A])
        assert (await svc.handle({"op": "play", "macro": macro.Macro(loop=[{"press": "A"}]).dumps()}))["ok"] is False
        writer.write(b"cqReplaceOnNext\r\n" + command(3, 255, HOLD_A).encode())
        await until(lambda: len(board.sent) == 2)
        assert board.reports == [A, A]      # never released, B never pressed
        writer.write(b"cqCancel\r\n")
        await until(lambda: len(board.sent) == 3)
        assert board.reports[-1] == NEUTRAL and not svc.automation.busy
        writer.write(command(4, 10, HOLD_B).encode())
        assert await reader.readline() == b"cqCommandFinished 4\r\n"     # cancelled ones are not answered
        writer.close()

    with_service(scenario, monkeypatch)


def test_a_program_that_vanishes_leaves_no_button_held(monkeypatch):
    async def scenario(svc, board, port):
        _, writer = await connect(port)
        writer.write(command(1, 255, HOLD_A).encode())
        await until(lambda: board.sent)
        writer.close()
        await until(lambda: not svc.automation.state()["client"])
        assert board.reports == [A, NEUTRAL]

    with_service(scenario, monkeypatch)


def test_a_lost_board_ends_the_connection(monkeypatch):
    """Going on would run a program whose presses never reached the console."""
    async def scenario(svc, board, port):
        reader, writer = await connect(port)
        board.lost = True
        writer.write(command(1, 20, HOLD_A).encode())
        assert await reader.read() == b""
        assert svc.pad is None and svc.automation.on
        writer.close()

    with_service(scenario, monkeypatch)


def test_a_new_connection_takes_the_place_of_the_last_and_disconnect_stops_serving(monkeypatch):
    async def scenario(svc, board, port):
        first, w1 = await connect(port)
        second, w2 = await connect(port)
        assert await first.read() == b""
        assert svc.automation.state()["client"]
        await svc.handle({"op": "disconnect"})
        assert await second.read() == b""
        assert svc.automation.state() == {"on": False, "address": "", "client": False}
        w1.close(), w2.close()

    with_service(scenario, monkeypatch)


def test_the_service_takes_a_macro_longer_than_64_kib(monkeypatch):
    """asyncio's default line limit ended the app's link on the play request of a long macro."""
    board = Board()

    async def connect_any(port=""):
        return board

    monkeypatch.setattr(service, "connect_any", connect_any)
    text = macro.Macro(loop=[{"press": ["A"], "note": "x" * 40}] * 3000).dumps()
    assert len(text) > 65536

    async def run():
        serving = asyncio.create_task(service.serve(0))
        real, ports = asyncio.start_server, []

        async def start(*args, **kwargs):
            server = await real(*args, **kwargs)
            ports.append(server.sockets[0].getsockname()[1])
            return server
        monkeypatch.setattr(asyncio, "start_server", start)
        await until(lambda: ports)
        reader, writer = await asyncio.open_connection("127.0.0.1", ports[0])
        writer.write(json.dumps({"op": "play", "macro": text}).encode() + b"\n")
        reply = json.loads(await reader.readline())
        writer.close()
        serving.cancel()
        await asyncio.gather(serving, return_exceptions=True)
        return reply

    monkeypatch.setattr("pokeldn.app.runner.at_app_close", lambda action: None)
    assert asyncio.run(run())["entries"] == 6000


def held(m):
    """What the board plays: (report, ms)."""
    return macro.compile_macro(m).entries


def test_a_recording_becomes_a_macro(tmp_path):
    path = tmp_path / "sandwich run.json"
    path.write_text(json.dumps({"controller_class": "NS1: Pro Controller", "history": [
        {"ms": 500},
        {"buttons": "A ZL", "dpad": "up-left", "ms": 120},
        {"ms": 80},
        {"lxf": 0.0, "lyf": 1.0, "ms": 1000},
        {"buttons": "+", "ms": 50},
        {"is_neutral": True, "duration_in_ms": 30}]}))
    m = macros.read(path)
    assert m.name == "sandwich run" and m.loops == 1
    assert m.loop[:2] == [{"wait": 500}, {"press": ["A", "ZL", "UPLEFT"], "ms": 120, "after": 80}]
    assert held(m) == [(NEUTRAL, 500), (macro.state(["A", "ZL", "UPLEFT"]), 120), (NEUTRAL, 80),
                       (macro.state(left=(0, 1)), 1000), (macro.state(["PLUS"]), 50), (NEUTRAL, 30)]
    assert macro.loads(m.dumps()) == m


def test_a_saved_table_with_text_durations_and_byte_sticks(tmp_path):
    path = tmp_path / "table.json"
    path.write_text(json.dumps({"ControllerClass": "NS1: Pro Controller", "Schedule": [
        {"lx": 0, "ly": 128, "ms": "2,000 ms"}, {"rx": 128, "ry": 0, "ms": "1 s + 5 ms"}]}))
    assert held(macros.read(path)) == [(macro.state(left=(-1, 0)), 2000), (macro.state(right=(0, 1)), 1005),
                                       (NEUTRAL, 1)]


def test_a_turbo_macro_table():
    m = computer_control.loads(json.dumps([
        {"Action": "button-A", "HoldMs": "80 ms", "ReleaseMs": "120 ms"},
        {"Action": "no-action"},
        {"Action": "left-joystick", "MoveDirectionX": 255, "MoveDirectionY": 128, "Hold": 10, "Release": 5},
        {"Action": "wait", "WaitMs": "1000 ms"}]), "turbo")
    assert held(m) == [(A, 80), (NEUTRAL, 120), (macro.state(left=(1, 0)), 80), (NEUTRAL, 1040)]


@pytest.mark.parametrize("data, message", [
    ({"controller_class": "NS1: Left Joycon", "history": []}, "Left Joycon"),
    ({"controller_class": "NS1: Pro Controller", "history": [{"buttons": "GL", "ms": 5}]}, "row 1.*'GL'"),
    ({"controller_class": "NS1: Pro Controller", "history": [{"ms": "soon"}]}, "row 1.*'soon'"),
    ({"controller_class": "NS1: Pro Controller", "history": [{"buttons": "A"}]}, "row 1.*duration"),
    ({"controller_class": "NS1: Pro Controller", "history": []}, "no steps"),
    ([{"Action": "button-Q", "HoldMs": "5"}], "row 1.*button-Q"),
    ({"some": "json"}, "not a macro file"),
])
def test_a_file_that_cannot_be_imported_says_why(tmp_path, data, message):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(data))
    with pytest.raises(macro.MacroError, match=message):
        macros.read(path)


def test_the_assistant_lists_a_macro_with_its_steps(monkeypatch, tmp_path):
    """It read a field macros do not have and listed every one as broken."""
    from gui import assistant_ops
    monkeypatch.setattr(macros, "MACROS", tmp_path)
    macros.save(macro.Macro(name="Two", setup=[{"press": "A"}], loop=[{"wait": 5}]))
    (row,) = assistant_ops.list_macros()
    assert row["steps"] == 2 and "error" not in row
