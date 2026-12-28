"""Stream Kanto 3D (asm/rom/kanto3d.c: tilted field, first person, flyover) into 0x08F40000 over Mystery
Gift, install its resident V-blank hook, and bind Mom's RAM script in a single session."""

import itertools
import struct

from pokeldn.frlg.gift import places, rom_transfer, save_transfer, wonder_card_events
from pokeldn.frlg.gift.mg_server import SVR_MSG_GIFT_SENT_1, SVR_MSG_NOTHING_SENT, _encode_message
from pokeldn.frlg.gift.mystery_gift import (
    MG_LINKID_CLIENT_SCRIPT, MG_LINKID_NEWS, MG_LINKID_RAM_SCRIPT,
    MG_LINKID_RESPONSE,
)
from pokeldn.frlg.rom import buffer_script as bs

C = save_transfer.C
BLOCK = rom_transfer.BLOCK
FIRST_BLOCK = 0xF40                    # 0x08F40000: unused 0xFF tail on all 12 FRLG cartridges
MAX_BLOCKS = 0xF70 - FIRST_BLOCK       # then what asm/rom/kanto3d-fight.h writes itself
HEADER_SIZE = 0x40
CODE_ADDR = 0x08F40040
MAGIC = b"PK3D"
# IWRAM asm/rom/kanto3d.c borrows while it runs, and puts back: the first two hold link state, idle in the field.
IWRAM_BLOCK = 0x1000
IWRAM_BLOCK_2 = 0x7A0                  # code, then 0x16C bytes of struct Columns
IWRAM_BLOCK_3 = 0x800                  # gDma3Requests [dma3_manager.c], at 0x030000C8 on all 12 cartridges

READY_MSG = _encode_message("Kanto 3D is ready!\nHold R: B, SELECT or START.", None)
FAILED_MSG = _encode_message("Kanto 3D could not be written.\nNothing was saved.", None)


# sFontNormalLatinGlyphs [text.c], followed by its widths: what the engine writes its own text boxes with. The
# Japanese cartridges have another font, and talk in 2D.
FONT_OFFSET = 0x50                      # then StandardWildEncounter, ScriptContext_SetupScript, gSpecials and gPlttBufferUnfaded, behind the entry points
FONTS = {"BPRE": 0x081F2D04, "BPGE": 0x081F2CE0, "BPRF": 0x081ED76C, "BPGF": 0x081ED748,
         "BPRD": 0x081F3230, "BPGD": 0x081F320C, "BPRI": 0x081EC404, "BPGI": 0x081EC3E0,
         "BPRS": 0x081EEACC, "BPGS": 0x081EEAA8}

# gSpecials [data/specials.inc], for the few a script that only talks may call.
SPECIALS = {"BPRE": 0x08163468, "BPGE": 0x08163444, "BPRF": 0x081639FC, "BPGF": 0x081639D8,
            "BPRD": 0x08163940, "BPGD": 0x0816391C, "BPRI": 0x08163980, "BPGI": 0x0816395C,
            "BPRS": 0x08163A6C, "BPGS": 0x08163A48, "BPRJ": 0x08166644, "BPGJ": 0x08166620}


def bundled_payload(name="default"):
    """Load the bundled Kanto 3D payload from pokeldn/frlg/data."""
    from importlib import resources
    if name != "default":
        raise ValueError(f"unknown bundled Kanto 3D payload {name!r}; expected 'default'")
    source = resources.files("pokeldn.frlg").joinpath("data/kanto3d.pk3d")
    if not source.is_file():
        raise FileNotFoundError("bundled Kanto 3D payload pokeldn/frlg/data/kanto3d.pk3d is missing")
    return source.read_bytes()


def header(build):
    """The 64-byte header asm/rom/kanto3d.c reads its addresses from (struct Header), for `build`."""
    ew = build.ewram
    return struct.pack(
        "<4s15I",
        MAGIC,
        CODE_ADDR | 1,
        build.gmain,
        build.vmap,
        ew.get("map_header", 0x02036DF8),
        ew.get("objects", 0x02036E34),
        ew.get("avatar", 0x02037074),
        build.sb1ptr,
        build.script_context + 0xEC,            # sLockFieldControls [script.c:34]
        build.cb2_overworld | 1,
        ew.get("help", 0x0203F171),
        (build.rng - 0x10 - IWRAM_BLOCK) & ~0xF,            # gLink, the cable driver's 4 KiB [link.c]
        build.callable_function("FlagGet"),
        build.obj_gfx_info,
        (build.spawn_object + 0x10F4) | 1,      # UpdateObjectEventsForCameraUpdate [event_object_movement.c]
        (build.rfu_send_queue - IWRAM_BLOCK_2) & ~0xF,     # gRfu's packet queues [link_rfu_2.c]
    )


def patch_header_for_build(payload, build):
    """`payload` with its header replaced by `build`'s."""
    raw = bytes(payload)
    if len(raw) < HEADER_SIZE or raw[:4] != MAGIC:
        raise ValueError("not a Kanto 3D payload (missing PK3D magic)")
    more = struct.pack("<5I", FONTS.get(build.game_code, 0), build.standard_wild_encounter | 1,
                       build.setup_script | 1, SPECIALS[build.game_code],
                       build.ewram.get("pal_unfaded", 0x020375D4) - 0x3E0)     # the build's is OBJ palette 15
    return header(build) + raw[HEADER_SIZE:FONT_OFFSET] + more + raw[FONT_OFFSET + len(more):]


def payload_blocks(payload):
    """Validate a Kanto 3D payload and split it into 4 KiB ROM blocks."""
    raw = bytes(payload)
    if len(raw) < HEADER_SIZE + 16 or raw[:4] != MAGIC:
        raise ValueError("not a Kanto 3D payload (missing PK3D magic)")
    if len(raw) % BLOCK:
        raw = raw.ljust((len(raw) + BLOCK - 1) // BLOCK * BLOCK, b"\xff")
    count = len(raw) // BLOCK
    if count > MAX_BLOCKS:
        raise ValueError(f"payload is {count} blocks; at most {MAX_BLOCKS} fit at 0x08F40000")
    return [raw[i * BLOCK:(i + 1) * BLOCK] for i in range(count)]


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


class Kanto3DTransferServer(save_transfer._Server):
    """Write Kanto 3D to 0x08F40000, install the resident hook, and bind Mom's RAM script. A subclass sends another
    payload the same way [roamers_transfer.py]."""

    NAME = "Kanto 3D"
    FIRST_BLOCK = FIRST_BLOCK
    HOOK = "kanto3d-hook"
    OPTION_HOOK = "noencounter"         # what its option adds behind HOOK; None: the payload's header takes the options
    BESIDE_MODS = True                  # the small mods on the console go on
    READY_MSG, FAILED_MSG = READY_MSG, FAILED_MSG
    payload_blocks = staticmethod(payload_blocks)
    patch_for_build = staticmethod(patch_header_for_build)

    @staticmethod
    def mom_script():
        return wonder_card_events.build_kanto3d_script()

    def __init__(self, payload, options=(), **kwargs):
        self.option_values = tuple(options)     # of its mod.toml, in order
        self._raw_payload = bytes(payload)
        self.blocks = self.payload_blocks(self._raw_payload)
        self.hashes = [rom_transfer.block_hash(b) for b in self.blocks]
        self.written = 0
        self.failed = None
        self.hook_status = None
        self.mevent_status = None
        self._tags = itertools.count(1)
        super().__init__(**kwargs)

    def _hook(self):
        return f"{self.HOOK}{bs.CHAIN}{self.OPTION_HOOK}" if self.OPTION_HOOK and any(self.option_values) else self.HOOK

    def _patched(self, build):
        return self.patch_for_build(self._raw_payload, build, *(() if self.OPTION_HOOK else self.option_values))

    def _call(self, address):
        """Call a Thumb function of the ROM. -> what it returned."""
        # The client copies param into the send buffer when LOAD_TOSS_RESPONSE runs.
        yield self.send(MG_LINKID_CLIENT_SCRIPT, C.CLIENT_SCRIPT_RUN_BUFFER)
        yield self.send(MG_LINKID_RAM_SCRIPT, _call_rom(address))
        return int.from_bytes((yield ("recv", MG_LINKID_RESPONSE))[:4], "little")

    def _read_slots(self, build):
        """-> the first bytes of each small mod's slot."""
        from pokeldn.frlg.mods import resident
        size, headers = 0x20, []
        yield self.send(MG_LINKID_CLIENT_SCRIPT, C.client_script_dump_memory(resident.SLOTS))
        yield self.send(MG_LINKID_RAM_SCRIPT, bs.build_memory_dump_scatter(
            [resident.slot_base(slot) for slot in range(resident.SLOTS)], size, build=build))
        for _ in range(resident.SLOTS):
            headers.append(bytes((yield ("recv", MG_LINKID_RESPONSE))[:size]))
        return headers

    def _keep_mods(self, build):
        """The small mods on the console go on in front of the hook just installed."""
        from pokeldn.frlg.mods import resident
        headers = yield from self._read_slots(build)
        slot = next((n for n, header in enumerate(headers) if resident.read_slot(header)), None)
        if slot is not None:
            yield from self._call(resident.install_address(slot))

    def _survey_tail(self):
        tag = next(self._tags)
        total = len(self.blocks)
        runs = -(-total // rom_transfer.SURVEY_PER_RUN)
        hashes = []
        while runs:
            count = min(runs, save_transfer.MAX_PASSES)
            yield self.send(MG_LINKID_CLIENT_SCRIPT, save_transfer.passes_script(count))
            yield self.send(MG_LINKID_RAM_SCRIPT, rom_transfer.survey_message(self.FIRST_BLOCK, total, tag))
            for _ in range(count):
                answer = yield ("recv", MG_LINKID_RESPONSE)
                hashes += [int.from_bytes(answer[at:at + 4], "little")
                           for at in range(0, len(answer), 4)]
            runs -= count
        return hashes[:total]

    def _install_writer(self):
        """asm/rom-transfer.s into the buffer script runner."""
        yield self.send(MG_LINKID_CLIENT_SCRIPT,
                        C.client_script(*save_transfer._reporting(MG_LINKID_RAM_SCRIPT)))
        yield self.send(MG_LINKID_RAM_SCRIPT, rom_transfer.code(None))
        yield ("recv", MG_LINKID_RESPONSE)

    def _write_blocks(self, writes, already, total):
        """[(block, bytes)] in order; -> False after ending the session on a block that failed."""
        self.written = already
        self.progress(self.written, total)
        for batch in rom_transfer.batches(rom_transfer.write_messages(writes)):
            yield self.send(MG_LINKID_CLIENT_SCRIPT, save_transfer.batch_script(len(batch)))
            for message, done_blocks, *quiet in batch:
                yield self.send(MG_LINKID_NEWS, message, after=quiet[0] if quiet else 0)
                if done_blocks:
                    self.written += done_blocks
                    self.progress(self.written, total)
            status = yield ("recv", MG_LINKID_RESPONSE)
            failed, first, overflowed = (
                int.from_bytes(status[at:at + 4], "little") for at in (0, 4, 8)
            )
            if failed or overflowed:
                self.failed = first
                self.outcome = "not-written"
                self.info(f"{self.NAME}: {failed} blocks read back wrong (first: 0x{first:03X}), "
                          f"{overflowed} overflowed.")
                yield from self._end(self.FAILED_MSG, False, SVR_MSG_NOTHING_SENT)
                return False
        return True

    def _check_blocks(self):
        """-> whether every block reads back as sent; the session is ended where one does not."""
        after = yield from self._survey_tail()
        mismatch = [self.FIRST_BLOCK + i for i, h in enumerate(self.hashes) if after[i] != h]
        if mismatch:
            self.failed = mismatch[0]
            self.outcome = "not-written"
            self.info(f"{self.NAME}: {len(mismatch)} blocks failed hash check (first: 0x{mismatch[0]:03X}).")
            yield from self._end(self.FAILED_MSG, False, SVR_MSG_NOTHING_SENT)
        return not mismatch

    def _bind(self, build):
        """Mom, or `place`, starts it; then the session ends well."""
        if not (yield from places.bind(self, build, self.mom_script())):
            yield from self._finished()
        self.info(f"{self.NAME}: all {len(self.blocks)} blocks verified; resident hook installed "
                  f"(status 0x{self.hook_status:08X}); {places.bound(self)}.")
        self.outcome = "ready"
        yield from self._end(places.ready(self), True, SVR_MSG_GIFT_SENT_1)
        yield from self._finished()

    def _script(self):
        build = yield from self._game_data()
        if build is None:
            yield from self._finished()
            return

        # The addresses of this console's cartridge (all 12 FRLG versions).
        patched = self._patched(build)
        self.blocks = self.payload_blocks(patched)
        self.hashes = [rom_transfer.block_hash(b) for b in self.blocks]
        yield from self._install_writer()

        # A resumed session skips the blocks already present.
        have = yield from self._survey_tail()
        writes = [(self.FIRST_BLOCK + i, raw) for i, raw in enumerate(self.blocks)
                  if have[i] != self.hashes[i]]
        already = len(self.blocks) - len(writes)
        if already:
            self.info(f"{self.NAME}: {already}/{len(self.blocks)} blocks already on console, "
                      f"writing {len(writes)} remaining.")
        else:
            self.info(f"{self.NAME}: writing {len(writes)} blocks ({len(writes) * 4} KiB) to 0x{0x08000000 + self.FIRST_BLOCK * BLOCK:08X} "
                      f"for {build.game_code}.")
        if writes and not (yield from self._write_blocks(writes, already, len(self.blocks))):
            yield from self._finished()
            return
        if not (yield from self._check_blocks()):
            yield from self._finished()
            return

        install_hook = bs.build_install_resident(self._hook(), build=build)
        yield self.send(MG_LINKID_CLIENT_SCRIPT,
                        C.client_script(*save_transfer._reporting(MG_LINKID_RAM_SCRIPT)))
        yield self.send(MG_LINKID_RAM_SCRIPT, install_hook)
        hook_resp = yield ("recv", MG_LINKID_RESPONSE)
        self.hook_status = int.from_bytes(hook_resp[:4], "little")
        if self.BESIDE_MODS:
            yield from self._keep_mods(build)
        yield from self._bind(build)
