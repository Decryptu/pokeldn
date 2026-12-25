"""The sessions that send a mod: write it to ROM the game does not use, check it, and make someone or something in the
player's house start it."""

from pokeldn.frlg.gift import doom_transfer, kanto3d_transfer, rom_transfer, save_transfer, wonder_card_events
from pokeldn.frlg.gift.gift_composer import build_ask_script, build_switch_script
from pokeldn.frlg.gift.mg_server import SVR_MSG_NOTHING_SENT, _encode_message
from pokeldn.frlg.gift.mystery_gift import MG_LINKID_CLIENT_SCRIPT, MG_LINKID_RAM_SCRIPT, MG_LINKID_RESPONSE
from pokeldn.frlg.mods import homebrew, hooks, resident
from pokeldn.frlg.mods.manifest import GIFT, RESIDENT, ROM, ModError, choose
from pokeldn.frlg.rom import buffer_script as bs, native_script

C = save_transfer.C
BLOCK = resident.BLOCK
_EMPTY = b"\xff" * BLOCK

# asm/doom-launch.s behind a check of the word after its first [wonder_card_events.DOOM_GUARD_STUB]
_GUARD = wonder_card_events.DOOM_GUARD_STUB[:16]


def _call_rom(address):
    """A buffer script that calls the Thumb function at `address` and answers what it returned."""
    words = (0xE92D4010,                # push {r4, lr}
             0xE1A04000,                # mov r4, r0
             0xE59F3014,                # ldr r3, [pc, #20]
             0xE1A0E00F,                # mov lr, pc
             0xE12FFF13,                # bx r3
             0xE5840000,                # str r0, [r4]
             0xE3A00001,                # mov r0, #1
             0xE8BD4010,                # pop {r4, lr}
             0xE12FFF1E,                # bx lr
             address | 1)
    return b"".join(word.to_bytes(4, "little") for word in words)


def _ready(name):
    return _encode_message(f"{name} is ready!\nTalk to MOM in PALLET TOWN.", None)


def _refuse_cartridge(server, manifest, build):
    """Session steps: -> True after ending the session on a cartridge the mod was not made for."""
    if build.game_code in manifest.cartridges:
        return False
    server.outcome = "refused"
    server.info(f"Nothing was written: {manifest.name} is for {manifest.cartridges_text}, not {build.name}.")
    yield from server._end(_encode_message("This mod is for another\nversion of the game.", None), False, SVR_MSG_NOTHING_SENT)
    return True


class ResidentTransferServer(kanto3d_transfer.Kanto3DTransferServer):
    """A small mod [resident.py], beside those the console already holds."""

    def __init__(self, mod, options=None, **kwargs):
        self.mod, self.manifest = mod, mod.manifest
        self.options = choose(mod.manifest.options, options or {})
        self.program = resident.Program.loads(mod.program)
        self.NAME = mod.manifest.name
        self.READY_MSG = _ready(self.NAME)
        self.FAILED_MSG = _encode_message("The mod could not be written.\nNothing was saved.", None)
        self.slot = 0
        super().__init__(mod.program, **kwargs)

    @staticmethod
    def payload_blocks(payload):
        raw = payload.ljust(-(-len(payload) // BLOCK) * BLOCK, b"\xff")
        return [raw[at:at + BLOCK] for at in range(0, len(raw), BLOCK)]

    def mom_script(self):
        m, base = self.manifest, resident.slot_base(self.slot)
        word = resident.mod_word(m.id).to_bytes(4, "little")
        return wonder_card_events.build_mevent_npc_script(
            field_script=build_switch_script(
                m.question, native_script.callnative_at(resident.talk_address(self.slot)), m.on, m.off, m.gone,
                guard=[(base + 0x10 + i, byte) for i, byte in enumerate(word)], slug=m.id),
            **wonder_card_events._at_mom({}))

    def _read_slots(self, build):
        """-> the first bytes of each slot."""
        size = 0x20
        yield self.send(MG_LINKID_CLIENT_SCRIPT, C.client_script_dump_memory(resident.SLOTS))
        yield self.send(MG_LINKID_RAM_SCRIPT, bs.build_memory_dump_scatter(
            [resident.slot_base(slot) for slot in range(resident.SLOTS)], size, build=build))
        headers = []
        for _ in range(resident.SLOTS):
            headers.append(bytes((yield ("recv", MG_LINKID_RESPONSE))[:size]))
        return headers

    def _hash_of(self, first, count):
        """-> the hashes of `count` blocks from `first`."""
        kept = self.FIRST_BLOCK, self.blocks
        self.FIRST_BLOCK, self.blocks = first, [None] * count
        found = yield from self._survey_tail()
        self.FIRST_BLOCK, self.blocks = kept
        return found

    def _call(self, address):
        """Call a Thumb function of the ROM. -> what it returned."""
        yield self.send(MG_LINKID_CLIENT_SCRIPT, C.client_script(*save_transfer._reporting(MG_LINKID_RAM_SCRIPT)))
        yield self.send(MG_LINKID_RAM_SCRIPT, _call_rom(address))
        return int.from_bytes((yield ("recv", MG_LINKID_RESPONSE))[:4], "little")

    def _script(self):
        build = yield from self._game_data()
        if build is None or (yield from _refuse_cartridge(self, self.manifest, build)):
            yield from self._finished()
        headers = yield from self._read_slots(build)
        try:
            self.slot, old = resident.choose_slot(headers, self.manifest.id, self.program.slots)
        except ModError as error:
            self.outcome = "refused"
            self.info(f"Nothing was written: {error}")
            yield from self._end(_encode_message("There is no room for this mod.\nClose the game and try again.", None),
                                 False, SVR_MSG_NOTHING_SENT)
            yield from self._finished()
        self.FIRST_BLOCK = resident.slot_block(self.slot)
        self.blocks = self.payload_blocks(self.program.image(self.slot, self.manifest.id, build, self.options))
        self.hashes = [rom_transfer.block_hash(b) for b in self.blocks]
        yield from self._install_writer()
        have = yield from self._survey_tail()
        wrong = [n for n, value in enumerate(have) if value != self.hashes[n]]
        # Its first block makes a mod run: it goes away before the others change, and comes back last.
        first, writes = self.FIRST_BLOCK, []
        if wrong and resident.read_slot(headers[self.slot]):
            writes.append((first, _EMPTY))
        writes += [(resident.slot_block(slot), _EMPTY) for slot in old]
        writes += [(first + n, self.blocks[n]) for n in wrong if n]
        if wrong:
            writes.append((first, self.blocks[0]))
        page = hooks.page(build)
        shared = [(hooks.PAGE_BLOCK + n, page[at:at + BLOCK]) for n, at in enumerate(range(0, len(page), BLOCK))]
        if (yield from self._hash_of(hooks.PAGE_BLOCK, len(shared))) != [rom_transfer.block_hash(raw) for _, raw in shared]:
            writes = [*shared, *writes]
        self.info(f"{self.NAME}: slot {self.slot + 1} of {resident.SLOTS}, {len(self.blocks)} blocks at "
                  f"0x{resident.slot_base(self.slot):08X}, {len(writes)} to write.")
        if not (yield from self._write_blocks(writes, 0, len(writes))) or not (yield from self._check_blocks()):
            yield from self._finished()
        if missed := (yield from self._call(hooks.apply_address())):
            self.info(f"{missed} of the game's functions are not as they were: what mods change there does nothing.")
        self.hook_status = yield from self._call(resident.install_address(self.slot))
        yield from self._bind(build)


class RomTransferServer(doom_transfer.DoomTransferServer):
    """A homebrew ROM [homebrew.py], as DOOM is sent."""

    def __init__(self, mod, **kwargs):
        self.mod, self.manifest = mod, mod.manifest
        self.NAME = mod.manifest.name
        self.word = resident.mod_word(mod.manifest.id)
        self.FIRST_BLOCK, image = homebrew.stored_image(mod.program, self.word)
        self.READY_MSG = _ready(self.NAME)
        self.OCCUPIED_MSG = _encode_message("There is no room for this mod.\nClose the game and try again.", None)
        super().__init__(image, **kwargs)

    def field_script(self, otherwise=None):
        tag = 0x08000000 + self.FIRST_BLOCK * BLOCK + homebrew.LAUNCHER_AT + 4
        guard = _GUARD + tag.to_bytes(4, "little") + self.word.to_bytes(4, "little")
        launch = native_script.stage(guard) + native_script.callnative_at(native_script.SCRATCH)
        return build_ask_script(self.manifest.question, launch, self.manifest.gone, otherwise=otherwise, slug=self.manifest.id)

    def mom_script(self):
        return wonder_card_events.build_mevent_npc_script(field_script=self.field_script(), **wonder_card_events._at_mom({}))

    def _game_data(self):
        build = yield from super()._game_data()
        if build is not None and (yield from _refuse_cartridge(self, self.manifest, build)):
            return None
        return build


def server(mod, **kwargs):
    """-> the session that sends `mod`."""
    kinds = {RESIDENT: ResidentTransferServer, ROM: RomTransferServer}
    if mod.manifest.kind not in kinds:
        raise ModError(f"a {mod.manifest.kind} mod has no session of its own" if mod.manifest.kind != GIFT
                       else "This mod is a gift: it is sent as one.")
    return kinds[mod.manifest.kind](mod, **kwargs)
