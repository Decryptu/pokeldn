"""Things in the player's house that start a gift in place of a person: the PC and the game console upstairs, the TV
downstairs [docs/frlg_gift.md, The PC, the game console and the TV].

The game looks for a RAM script on people alone [field_control_avatar.c GetInteractedObjectEventScript]. A thing's script
is an address in its map's events, in ROM; asm/rom-point.s changes it in the running ROM copy, to a block no cartridge
uses. The thing is the game's own again once the game is closed and opened again."""

import itertools
import struct
from dataclasses import dataclass
from types import MappingProxyType

from pokeldn.frlg.gift import rom_transfer, save_transfer
from pokeldn.frlg.gift.gift_composer import build_ask_script
from pokeldn.frlg.gift.mg_server import SVR_MSG_NOTHING_SENT, _encode_message
from pokeldn.frlg.gift.mystery_gift import (
    MG_LINK_BUFFER_SIZE, MG_LINKID_CLIENT_SCRIPT, MG_LINKID_NEWS, MG_LINKID_RAM_SCRIPT, MG_LINKID_RESPONSE,
)
from pokeldn.frlg.rom import mystery_event, native_script
from pokeldn.frlg.rom.buffer_payloads import PAYLOADS
from pokeldn.frlg.rom.scrcmd import OP_FACEPLAYER, OP_GOTO, OP_LOCK, OP_LOCKALL, OP_SETVADDRESS

C = save_transfer.C
PERSON = "person"                       # Mom, the delivery man: whoever the gift is written for


@dataclass(frozen=True)
class Place:
    block: int                          # of its script: 0xF10 to 0xF12 are 0xFF on all 12 cartridges
    label: str                          # after "Use the": with it, 31 characters at most
    where: str


PLACES = MappingProxyType({
    "pc": Place(0xF10, "PC in your room", "the PC in your room in Pallet Town"),
    "console": Place(0xF11, "console in your room", "the game console in your room in Pallet Town"),
    "tv": Place(0xF12, "TV at home", "the TV downstairs at home in Pallet Town"),
})
CHOICES = (PERSON, *PLACES)

# Off the 12 cartridges [tools/frlg/places.py]: for each place, where its event holds its script's address, and that script.
EVENTS = MappingProxyType({
    "BPRD": {"pc": (0x083B77F0, 0x0816C8CF), "console": (0x083B77E4, 0x0816C8BD), "tv": (0x083B77BC, 0x0816C84D)},
    "BPRE": {"pc": (0x083B7278, 0x0816C3EC), "console": (0x083B726C, 0x0816C3DA), "tv": (0x083B7244, 0x0816C36A)},
    "BPRF": {"pc": (0x083B1D1C, 0x0816C98B), "console": (0x083B1D10, 0x0816C979), "tv": (0x083B1CE8, 0x0816C909)},
    "BPRI": {"pc": (0x083B09AC, 0x0816C90F), "console": (0x083B09A0, 0x0816C8FD), "tv": (0x083B0978, 0x0816C88D)},
    "BPRJ": {"pc": (0x08377044, 0x0817F535), "console": (0x08377038, 0x0817F523), "tv": (0x08377010, 0x0817F332)},
    "BPRS": {"pc": (0x083B3094, 0x0816C9FB), "console": (0x083B3088, 0x0816C9E9), "tv": (0x083B3060, 0x0816C979)},
    "BPGD": {"pc": (0x083B77D0, 0x0816C8AB), "console": (0x083B77C4, 0x0816C899), "tv": (0x083B779C, 0x0816C829)},
    "BPGE": {"pc": (0x083B7258, 0x0816C3C8), "console": (0x083B724C, 0x0816C3B6), "tv": (0x083B7224, 0x0816C346)},
    "BPGF": {"pc": (0x083B1CFC, 0x0816C967), "console": (0x083B1CF0, 0x0816C955), "tv": (0x083B1CC8, 0x0816C8E5)},
    "BPGI": {"pc": (0x083B098C, 0x0816C8EB), "console": (0x083B0980, 0x0816C8D9), "tv": (0x083B0958, 0x0816C869)},
    "BPGJ": {"pc": (0x08377024, 0x0817F511), "console": (0x08377018, 0x0817F4FF), "tv": (0x08376FF0, 0x0817F30E)},
    "BPGS": {"pc": (0x083B3074, 0x0816C9D7), "console": (0x083B3068, 0x0816C9C5), "tv": (0x083B3040, 0x0816C955)},
})

QUESTION = "Use the MYSTERY GIFT that is\nin here?"
EMPTY = "There is no MYSTERY GIFT\nto be found."
GIFT_AT, STUB_AT = 0x400, 0xF00         # in the block: a gift's own script, asm/field/saved-script.s
FAILED_MSG = _encode_message("It could not be put there.\nTry sending it again.", None)


def for_a_thing(script):
    """-> a gift's field script with `lockall` for its `lock` and `faceplayer`: nobody is there to turn round."""
    at = 5 if script[:1] == bytes([OP_SETVADDRESS]) else 0
    if script[at:at + 2] == bytes([OP_LOCK, OP_FACEPLAYER]):
        return script[:at] + bytes([OP_LOCKALL, 0]) + script[at + 2:]
    return script


def field_script_of(mevent):
    """-> the field script a Mystery Event script binds to someone."""
    for opcode, _, operands in mystery_event.decode(mevent):
        if opcode == mystery_event.ME_INITRAMSCRIPT:
            start, end = operands[-2:]
            return bytes(mevent[start:end])
    raise ValueError("this Mystery Event script binds nobody")


def _block(parts):
    out = bytearray(b"\xff" * rom_transfer.BLOCK)
    end = 0
    for at, data in parts:
        if at < end or at + len(data) > len(out):
            raise ValueError("a place's scripts do not fit in its block")
        out[at:at + len(data)] = data
        end = at + len(data)
    return bytes(out)


def script_block(name, build, server=None):
    """-> the block for `name`. With a `server` [DoomTransferServer...], what it sends starts there; else the script
    the save holds does, whichever gift it came from. NO is the thing's own script."""
    own, base = EVENTS[build.game_code][name][1], 0x08000000 + PLACES[name].block * rom_transfer.BLOCK
    if hasattr(server, "field_script"):
        return _block([(0, server.field_script(otherwise=own))])
    if server is not None:
        go = bytes([OP_GOTO]) + (base + GIFT_AT).to_bytes(4, "little")
        return _block([(0, build_ask_script(QUESTION, go, EMPTY, otherwise=own, slug=name)),
                       (GIFT_AT, for_a_thing(field_script_of(server.mom_script())))])
    stub = native_script.stub("saved-script", selected=build.selected_object, sb1ptr=build.sb1ptr,
                              magic=native_script.RAMSCRIPT_MAGIC_OFFSET, setup=build.setup_script | 1)
    return _block([(0, build_ask_script(QUESTION, native_script.callnative_at(base + STUB_AT), EMPTY, otherwise=own, slug=name)),
                   (STUB_AT, stub)])


def point_payload(name, build):
    """asm/rom-point.s for `name`: its event goes from its own script to its block."""
    image = bytearray(PAYLOADS["rom-point"][0])
    struct.pack_into("<3I", image, 4, *EVENTS[build.game_code][name], 0x08000000 + PLACES[name].block * rom_transfer.BLOCK)
    return bytes(image)


def install(server, build, name, payload=None):
    """Session steps: write the block of `name`, read it back, then point its event there. -> whether it is done; the
    session is ended where it is not."""
    block, raw = PLACES[name].block, script_block(name, build, payload)
    tags = getattr(server, "_tags", None) or itertools.count(1)
    yield server.send(MG_LINKID_CLIENT_SCRIPT, C.client_script(*save_transfer._reporting(MG_LINKID_RAM_SCRIPT)))
    yield server.send(MG_LINKID_RAM_SCRIPT, rom_transfer.code(None))
    yield ("recv", MG_LINKID_RESPONSE)
    for batch in rom_transfer.batches(rom_transfer.write_messages([(block, raw)])):
        yield server.send(MG_LINKID_CLIENT_SCRIPT, save_transfer.batch_script(len(batch)))
        for message, _, *quiet in batch:
            yield server.send(MG_LINKID_NEWS, message, after=quiet[0] if quiet else 0)
        yield ("recv", MG_LINKID_RESPONSE)
    yield server.send(MG_LINKID_CLIENT_SCRIPT, save_transfer.passes_script(1))
    yield server.send(MG_LINKID_RAM_SCRIPT, rom_transfer.survey_message(block, 1, next(tags)))
    held = int.from_bytes((yield ("recv", MG_LINKID_RESPONSE))[:4], "little")
    problem = None if held == rom_transfer.block_hash(raw) else f"block 0x{block:03X} did not read back"
    if problem is None:
        yield server.send(MG_LINKID_CLIENT_SCRIPT, C.client_script(*save_transfer._reporting(MG_LINKID_RAM_SCRIPT)))
        yield server.send(MG_LINKID_RAM_SCRIPT, point_payload(name, build))
        found, now = struct.unpack_from("<2I", (yield ("recv", MG_LINKID_RESPONSE)))
        if now != 0x08000000 + block * rom_transfer.BLOCK:
            problem = f"its event holds 0x{now:08X} (0x{found:08X} before)"
    if problem is None:
        return True
    server.outcome = "not-written"
    server.info(f"{PLACES[name].where} was not changed: {problem}.")
    yield from server._end(FAILED_MSG, False, SVR_MSG_NOTHING_SENT)
    return False


def bind(server, build, mevent):
    """Session steps: `server.place`, or the person `mevent` binds. -> whether it is done."""
    if server.place in PLACES:
        return (yield from install(server, build, server.place, server))
    yield server.send(MG_LINKID_CLIENT_SCRIPT, C.CLIENT_SCRIPT_RUN_MEVENT)
    yield server.send(MG_LINKID_RAM_SCRIPT, mevent, MG_LINK_BUFFER_SIZE)
    server.mevent_status = int.from_bytes((yield ("recv", MG_LINKID_RESPONSE))[:4], "little")
    return True


def bound(server):
    """For the log, after `bind`."""
    if server.place in PLACES:
        return f"{PLACES[server.place].where} starts it"
    return f"Mom's script bound (mevent status {server.mevent_status})"


def ready(server):
    """-> what the console shows at the end."""
    if server.place in PLACES:
        return _encode_message(f"{server.NAME} is ready!\nUse the {PLACES[server.place].label}.", None)
    return server.READY_MSG


class PlacedGiftServer(save_transfer._Server):
    """Make `name` start the script the save holds, then run `gift`, the server of an ordinary gift: whoever it is
    written for has it too, and still does once the game has been closed."""

    def __init__(self, name, gift, **kwargs):
        self.gift = gift
        super().__init__(**kwargs)
        self.place = name

    def _script(self):
        build = yield from self._game_data()
        if build is None or not (yield from install(self, build, self.place)):
            yield from self._finished()
        self.info(f"{PLACES[self.place].where} starts the gift until the game is closed.")
        self.mevent_status = None
        while True:
            action = self.gift.run()
            if action[0] == "send":
                yield action
                self.gift.on_sent()
            elif action[0] == "recv":
                self.gift.on_received(action[1], (yield action))
            else:
                break
        self.result, self.game_data = self.gift.result, self.gift.game_data
        self.mevent_status = getattr(self.gift, "mevent_status", None)
        yield from self._finished()
