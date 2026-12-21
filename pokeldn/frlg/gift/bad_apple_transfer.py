"""Stream a Bad Apple!! ROM-tail payload into 0x08F40000 over Mystery Gift and bind Mom's RAM script
in a single session. Reuses asm/rom-transfer.s (OP_SURVEY + OP_DATA) without touching live ROM blocks
or rebooting the console."""

import itertools

from pokeldn.frlg.gift import rom_transfer, save_transfer, wonder_card_events
from pokeldn.frlg.gift.mg_server import SVR_MSG_GIFT_SENT_1, SVR_MSG_NOTHING_SENT, _encode_message
from pokeldn.frlg.gift.mystery_gift import (
    MG_LINK_BUFFER_SIZE, MG_LINKID_CLIENT_SCRIPT, MG_LINKID_NEWS, MG_LINKID_RAM_SCRIPT,
    MG_LINKID_RESPONSE,
)

C = save_transfer.C
BLOCK = rom_transfer.BLOCK
FIRST_BLOCK = 0xF40                    # 0x08F40000: unused 0xFF tail on all 12 FRLG cartridges
MAX_BLOCKS = 0x1000 - FIRST_BLOCK      # 192 blocks (768 KiB)
MAGIC = b"BADA"

READY_MSG = _encode_message("Bad Apple!! is ready!\nTalk to MOM in PALLET TOWN.", None)
FAILED_MSG = _encode_message("Bad Apple could not be written.\nNothing was saved.", None)


def bundled_payload(name="compact"):
    """Load a bundled Bad Apple!! payload from pokeldn/frlg/data."""
    from importlib import resources
    if name != "compact":
        raise ValueError(f"unknown bundled Bad Apple!! payload {name!r}; expected 'compact'")
    source = resources.files("pokeldn.frlg").joinpath("data/bad_apple_compact.bada")
    if not source.is_file():
        raise FileNotFoundError("bundled Bad Apple!! payload pokeldn/frlg/data/bad_apple_compact.bada is missing")
    return source.read_bytes()


def payload_blocks(payload):
    """Validate a Bad Apple!! payload and split it into 4 KiB ROM blocks."""
    raw = bytes(payload)
    if len(raw) < 0x520 or raw[:4] != MAGIC:
        raise ValueError("not a Bad Apple!! payload (missing BADA magic)")
    if len(raw) % BLOCK:
        raw = raw.ljust((len(raw) + BLOCK - 1) // BLOCK * BLOCK, b"\xff")
    count = len(raw) // BLOCK
    if count > MAX_BLOCKS:
        raise ValueError(f"payload is {count} blocks; at most {MAX_BLOCKS} fit at 0x08F40000")
    return [raw[i * BLOCK:(i + 1) * BLOCK] for i in range(count)]


class BadAppleTransferServer(save_transfer._Server):
    """Write `payload` to ROM blocks 0xF40..0xF40+N-1, verify by hash, then bind Mom's RAM script."""

    def __init__(self, payload, **kwargs):
        self.blocks = payload_blocks(payload)
        self.hashes = [rom_transfer.block_hash(b) for b in self.blocks]
        self.written = 0
        self.failed = None
        self._tags = itertools.count(1)
        super().__init__(**kwargs)

    def _survey_tail(self):
        """Hash only the N blocks at FIRST_BLOCK..FIRST_BLOCK+N-1."""
        tag = next(self._tags)
        total = len(self.blocks)
        runs = -(-total // rom_transfer.SURVEY_PER_RUN)
        hashes = []
        while runs:
            count = min(runs, save_transfer.MAX_PASSES)
            yield self.send(MG_LINKID_CLIENT_SCRIPT, save_transfer.passes_script(count))
            yield self.send(MG_LINKID_RAM_SCRIPT, rom_transfer.survey_message(FIRST_BLOCK, total, tag))
            for _ in range(count):
                answer = yield ("recv", MG_LINKID_RESPONSE)
                hashes += [int.from_bytes(answer[at:at + 4], "little")
                           for at in range(0, len(answer), 4)]
            runs -= count
        return hashes[:total]

    def _script(self):
        build = yield from self._game_data()
        if build is None:
            yield from self._finished()
            return

        # 1. Install asm/rom-transfer.s (leave sound engine running: we only touch unused 0xFF tail).
        yield self.send(MG_LINKID_CLIENT_SCRIPT,
                        C.client_script(*save_transfer._reporting(MG_LINKID_RAM_SCRIPT)))
        yield self.send(MG_LINKID_RAM_SCRIPT, rom_transfer.code(None))
        yield ("recv", MG_LINKID_RESPONSE)

        # 2. Survey just our tail blocks so a resumed session skips blocks already present.
        have = yield from self._survey_tail()
        writes = [(FIRST_BLOCK + i, raw) for i, raw in enumerate(self.blocks)
                  if have[i] != self.hashes[i]]
        already = len(self.blocks) - len(writes)
        if already:
            self.info(f"Bad Apple: {already}/{len(self.blocks)} blocks already on console, "
                      f"writing {len(writes)} remaining.")
        else:
            self.info(f"Bad Apple: writing {len(writes)} blocks ({len(writes) * 4} KiB) to 0x08F40000.")

        # 3. Stream missing blocks in batches.
        if writes:
            items = rom_transfer.write_messages(writes)
            self.written = already
            self.progress(self.written, len(self.blocks))
            for batch in rom_transfer.batches(items):
                yield self.send(MG_LINKID_CLIENT_SCRIPT, save_transfer.batch_script(len(batch)))
                for message, done_blocks, *quiet in batch:
                    yield self.send(MG_LINKID_NEWS, message, after=quiet[0] if quiet else 0)
                    if done_blocks:
                        self.written += done_blocks
                        self.progress(self.written, len(self.blocks))
                status = yield ("recv", MG_LINKID_RESPONSE)
                failed, first, overflowed = (
                    int.from_bytes(status[at:at + 4], "little") for at in (0, 4, 8)
                )
                if failed or overflowed:
                    self.failed = first
                    self.outcome = "not-written"
                    self.info(f"Bad Apple: {failed} blocks read back wrong (first: 0x{first:03X}), "
                              f"{overflowed} overflowed.")
                    yield from self._end(FAILED_MSG, False, SVR_MSG_NOTHING_SENT)
                    yield from self._finished()
                    return

        # 4. Verify all tail blocks match expected hashes.
        after = yield from self._survey_tail()
        mismatch = [FIRST_BLOCK + i for i, h in enumerate(self.hashes) if after[i] != h]
        if mismatch:
            self.failed = mismatch[0]
            self.outcome = "not-written"
            self.info(f"Bad Apple: {len(mismatch)} blocks failed hash check (first: 0x{mismatch[0]:03X}).")
            yield from self._end(FAILED_MSG, False, SVR_MSG_NOTHING_SENT)
            yield from self._finished()
            return

        # 5. Bind Mom's RAM script in the same session and save cleanly.
        yield self.send(MG_LINKID_CLIENT_SCRIPT, C.CLIENT_SCRIPT_RUN_MEVENT)
        yield self.send(MG_LINKID_RAM_SCRIPT, wonder_card_events.build_bad_apple_script(),
                        MG_LINK_BUFFER_SIZE)
        resp = yield ("recv", MG_LINKID_RESPONSE)
        self.mevent_status = int.from_bytes(resp[:4], "little")
        self.info(f"Bad Apple: all {len(self.blocks)} blocks verified; Mom RAM script bound "
                  f"(mevent status {self.mevent_status}).")
        self.outcome = "ready"
        yield from self._end(READY_MSG, True, SVR_MSG_GIFT_SENT_1)
        yield from self._finished()
