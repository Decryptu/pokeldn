"""A sys-botbase 3 controller for Pokemon Automation Computer Control: its programs press the
controller board's buttons [docs/hardware_pad.md, Pokemon Automation].

Only the controller half of the protocol is served, on this computer alone; nothing reads a console's
memory here.
"""
import asyncio
import struct
from collections import deque

from pokeldn.pad import macro

HOST, PORT = "127.0.0.1", 6000
VERSION = "3.0 (pokeldn controller board)"   # Computer Control asks for a version starting "3."
MAX_LINE = 4096
MAX_QUEUE = 1024        # Computer Control keeps 64 commands in flight
SEND_SECONDS = 5
# A send that ends later than this moves the schedule instead of shortening the next presses.
LATE_SECONDS = 0.02

COMMAND = struct.Struct("<QQQhhhh")     # seqnum, ms, buttons, left x y, right x y (y up)
# libnx HidNpadButton bits.
BUTTONS = {0: "A", 1: "B", 2: "X", 3: "Y", 4: "LSTICK", 5: "RSTICK", 6: "L", 7: "R", 8: "ZL", 9: "ZR",
           10: "PLUS", 11: "MINUS", 12: "LEFT", 13: "UP", 14: "RIGHT", 15: "DOWN", 18: "HOME", 19: "CAPTURE"}


def parse_command(text: str) -> tuple[int, int, bytes]:
    """(seqnum, ms, report) of a cqControllerState argument."""
    raw = bytes.fromhex(text)
    if len(raw) != COMMAND.size:
        raise ValueError(f"a controller command is {COMMAND.size} bytes, not {len(raw)}")
    seqnum, ms, buttons, lx, ly, rx, ry = COMMAND.unpack(raw)
    keys = [name for bit, name in BUTTONS.items() if buttons >> bit & 1]
    left, right = ((max(-1.0, x / 32767), max(-1.0, y / 32767)) for x, y in ((lx, ly), (rx, ry)))
    return seqnum, ms, macro.state(keys, left, right)


class Player:
    """The command queue: each state is held for its time, then acknowledged as the next one starts."""

    def __init__(self, send, finished):
        self.send, self.finished = send, finished
        self.queue: deque = deque()
        self.changed = asyncio.Event()      # the queue was filled, cancelled or replaced
        self.generation = 0                 # bumped by a cancel or a replace
        self.current = None                 # the seqnum being held
        self.replace_next = False

    @property
    def busy(self) -> bool:
        return bool(self.queue) or self.current is not None

    def add(self, command: tuple[int, int, bytes]) -> None:
        if self.replace_next:
            self.cancel()
        if len(self.queue) >= MAX_QUEUE:
            raise ValueError("too many commands queued")
        self.queue.append(command)
        self.changed.set()

    def cancel(self) -> None:
        self.replace_next = False
        self.queue.clear()
        self.current = None
        self.generation += 1
        self.changed.set()

    def _finish(self) -> None:
        done, self.current = self.current, None
        if done is not None:
            self.finished(done)

    async def run(self) -> None:
        clock = asyncio.get_running_loop().time
        held, due = False, None
        while True:
            self.changed.clear()
            generation = self.generation
            if not self.queue:
                if held:
                    await self.send(macro.NEUTRAL)
                    held = False
                if generation == self.generation:
                    self._finish()
                due = None
                if not self.queue:
                    await self.changed.wait()
                continue
            seqnum, ms, report = self.queue.popleft()
            await self.send(report)
            held = report != macro.NEUTRAL
            if generation != self.generation:
                continue
            self._finish()
            self.current = seqnum
            now = clock()
            start = due if due is not None and now - due < LATE_SECONDS else now
            due = start + ms / 1000
            while generation == self.generation and (left := due - clock()) > 0:
                self.changed.clear()
                # macOS ends a timer late by a share of its length: 40 ms waits ended up to 11 ms off.
                try:
                    await asyncio.wait_for(self.changed.wait(), left * 0.8 if left > 0.002 else left)
                except TimeoutError:
                    pass
            if generation != self.generation:
                due = None


class Server:
    """One Computer Control at a time; a new connection takes the place of the last.

    `ready` connects the board, `send` gives it a report, `takeover` stops the macro it plays (a
    playing macro owns the report), `failed` is told that the board was lost.
    """

    def __init__(self, ready, send, takeover, failed):
        self.ready, self.send, self.takeover, self.failed = ready, send, takeover, failed
        self.server = None
        self.address = ""
        self.player: Player | None = None
        self.task: asyncio.Task | None = None
        self.owned = False      # the board plays no macro since this client's last command

    @property
    def on(self) -> bool:
        return self.server is not None

    @property
    def busy(self) -> bool:
        return self.player is not None and self.player.busy

    def state(self) -> dict:
        return {"on": self.on, "address": self.address, "client": self.player is not None}

    async def start(self, port: int = PORT) -> None:
        if self.on:
            return
        self.server = await asyncio.start_server(self._client, HOST, port, limit=MAX_LINE)
        self.address = "{}:{}".format(*self.server.sockets[0].getsockname()[:2])

    async def stop(self) -> None:
        server, self.server, self.address = self.server, None, ""
        if server is not None:
            server.close()
        await self._end_client()

    async def _end_client(self) -> None:
        while (task := self.task) is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.wait([task])

    async def _send(self, report: bytes) -> None:
        async with asyncio.timeout(SEND_SECONDS):
            if not self.owned:
                await self.takeover()
                self.owned = True
            await self.send(report)

    async def _client(self, reader, writer) -> None:
        await self._end_client()
        if not self.on:
            writer.close()
            return
        self.task = asyncio.current_task()
        self.owned = False
        play = read = None
        player = Player(self._send, lambda seqnum: _reply(writer, f"cqCommandFinished {seqnum}"))
        try:
            await self.ready()
            self.player = player
            play = asyncio.create_task(player.run())
            read = asyncio.create_task(self._read(reader, writer, player))
            await asyncio.wait([play, read], return_when=asyncio.FIRST_COMPLETED)
            if play.done():
                raise play.exception()
        except Exception as error:
            print(f"[pad] Pokemon Automation: {error or type(error).__name__}", flush=True)
            self.failed()
        except asyncio.CancelledError:
            pass        # stop() or a newer client; the board is released below
        finally:
            tasks = [task for task in (play, read) if task is not None]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if self.owned:
                try:
                    async with asyncio.timeout(SEND_SECONDS):
                        await self.send(macro.NEUTRAL)
                except Exception:
                    pass
            self.player = self.task = None
            writer.close()

    async def _read(self, reader, writer, player: Player) -> None:
        while True:
            try:
                line = await reader.readline()
            except (ValueError, ConnectionError):   # an endless line, a reset
                return
            if not line:
                return
            command, _, argument = line.decode("ascii", "replace").strip().partition(" ")
            if command == "cqControllerState":
                try:
                    player.add(parse_command(argument.strip()))
                except ValueError as error:
                    print(f"[pad] Pokemon Automation: {error}", flush=True)
                    return      # dropped: a program that lost a press must not go on
            elif command == "cqReplaceOnNext":
                player.replace_next = True
            elif command in ("cqCancel", "detachController"):
                player.cancel()
            elif command == "ping":
                _reply(writer, f"ping {argument.strip()}")
            elif command == "getVersion":
                _reply(writer, VERSION)


def _reply(writer, text: str) -> None:
    if not writer.is_closing():
        writer.write(text.encode() + b"\r\n")
