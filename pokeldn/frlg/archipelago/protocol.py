"""RFU wire protocol and HostSession activity engine for FRLG Archipelago.

Runs directly on pokeldn's RFULeader (skip_parent_ni=True) + HostSession:
  - Console -> Host: 14-byte child UNI slot every frame
  - Host -> Console: 14-byte parent Row 0 slot every frame (7 u16 words)

Delivery is at-most-once and crash-safe: the host keeps sending item `recv_idx`
until the console advances and acknowledges `recv_idx + 1`.
"""

from collections import deque
import struct
import time
from dataclasses import dataclass

from pokeldn.frlg.archipelago import catalog, maps
from pokeldn.frlg.text import charmap

# Magic headers in word 0 (top byte != 0x00 and distinct from stock RFU commands)
CHILD_MAGIC = 0xA901
HOST_MAGIC = 0xA902

# Child -> Host packet kinds (byte 2)
C_HELLO = 0x01          # seed_hash(u32), recv_idx(u16), flags(u8), death_seq(u8)
C_CHECK_PAGE = 0x02     # page(u8: 0..3), mask(8 bytes = 64 location bits)
C_ACK_ITEM = 0x03       # recv_idx(u16) after applying item
C_DEATH = 0x04          # death_seq(u8) player whited out
C_GOAL = 0x05           # goal completed
C_TELEMETRY = 0x06      # map_section(u8), party_count(u8), badges_mask(u8), dex_caught(u8), money(u32), toast_seq(u8)

# Host -> Console packet kinds (byte 2)
H_STATUS = 0x00         # status_flags(u8), total_recv(u16), total_checked(u16), death_seq(u8), seed_hash_lo(u16)
H_GIVE_ITEM = 0x01      # item_idx(u16), wire_kind(u8), wire_id(u16), wire_param(u16)
H_ITEM_TEXT = 0x02      # chunk_idx(u8: 0..2), 10 bytes of FRLG charmap text (30 bytes total!)
H_DEATH_LINK = 0x03     # death_seq(u8)
H_TOAST = 0x04          # toast_seq(u8) displays current 30-byte label on console

HSTATUS_CONNECTED = 0x01
HSTATUS_GOAL_SHIFT = 1
HSTATUS_GOAL_MASK = 0x03
HSTATUS_GOAL_DONE = 0x08

GOAL_CHAMPION = 0
GOAL_EIGHT_BADGES = 1
GOAL_POKEDEX_50 = 2
GOAL_MEWTWO = 3
GOAL_NAMES = {
    GOAL_CHAMPION: "champion",
    GOAL_EIGHT_BADGES: "eight_badges",
    GOAL_POKEDEX_50: "pokedex_50",
    GOAL_MEWTWO: "mewtwo",
}


@dataclass(frozen=True)
class QueuedItem:
    index: int          # 0-based Archipelago received item index
    wire_kind: int
    wire_id: int
    wire_param: int
    label: str = ""     # e.g. "HM03 Surf (Alice)"

    @classmethod
    def from_ap_id(cls, index, ap_id, sender=""):
        item = catalog.ITEMS_BY_ID.get(ap_id)
        if item is None:
            # Unknown AP item -> safe fallback: Poke Ball x1
            return cls(index, catalog.KIND_BAG_ITEM, catalog.ITEM_POKE_BALL, 1,
                       f"AP Item ({sender})" if sender else "AP Item")
        label = f"{item.name} ({sender})" if sender else item.name
        return cls(index, item.wire_kind, item.wire_id, item.wire_param, label)


def encode_label(text, max_len=29):
    """Encode short ASCII notification into FRLG charmap, 0xFF-terminated, padded to 30 bytes."""
    clean = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in text)[:max_len]
    raw = bytearray()
    for ch in clean:
        enc = charmap.encode("’" if ch == "'" else ch)
        if enc:
            raw += enc
        if len(raw) >= max_len:
            break
    raw.append(0xFF)
    return bytes(raw[:30]).ljust(30, b"\xff")


def _pack_words(raw14):
    raw = bytes(raw14)[:14].ljust(14, b"\x00")
    return list(struct.unpack("<7H", raw))


def pack_host_status(ap_connected, total_recv, total_checked, death_seq, seed_hash=0,
                     *, goal_mode=0, goal_done=False):
    flags = (HSTATUS_CONNECTED if ap_connected else 0)
    flags |= (int(goal_mode) & HSTATUS_GOAL_MASK) << HSTATUS_GOAL_SHIFT
    if goal_done:
        flags |= HSTATUS_GOAL_DONE
    raw = struct.pack(
        "<HBBHHBH2x",
        HOST_MAGIC, H_STATUS, flags,
        total_recv & 0xFFFF, total_checked & 0xFFFF,
        death_seq & 0xFF, seed_hash & 0xFFFF,
    )
    return _pack_words(raw)


def pack_host_item(item: QueuedItem):
    raw = struct.pack(
        "<HBBHBHH2x",
        HOST_MAGIC, H_GIVE_ITEM, item.wire_kind & 0xFF,
        item.index & 0xFFFF, 0,
        item.wire_id & 0xFFFF, item.wire_param & 0xFFFF,
    )
    return _pack_words(raw)


def pack_host_text(chunk_idx, encoded30):
    chunk = encoded30[chunk_idx * 10:(chunk_idx + 1) * 10].ljust(10, b"\xff")
    raw = struct.pack("<HBB", HOST_MAGIC, H_ITEM_TEXT, chunk_idx & 0xFF) + chunk
    return _pack_words(raw)


def pack_host_death(death_seq):
    raw = struct.pack("<HBB10x", HOST_MAGIC, H_DEATH_LINK, death_seq & 0xFF)
    return _pack_words(raw)


def pack_host_toast(toast_seq):
    raw = struct.pack("<HBB10x", HOST_MAGIC, H_TOAST, toast_seq & 0xFF)
    return _pack_words(raw)


def parse_child_slot(slot14):
    """Parse a 14-byte child UNI slot -> dict or None if idle/unknown."""
    raw = bytes(slot14)[:14].ljust(14, b"\x00")
    magic, kind, seq = struct.unpack_from("<HBB", raw, 0)
    if magic != CHILD_MAGIC:
        return None
    if kind == C_HELLO:
        seed_hash, recv_idx, flags, death_seq = struct.unpack_from("<IHBB", raw, 4)
        return {"kind": C_HELLO, "seq": seq, "seed_hash": seed_hash,
                "recv_idx": recv_idx, "flags": flags, "death_seq": death_seq}
    if kind == C_CHECK_PAGE:
        page = raw[4]
        bits = int.from_bytes(raw[6:14], "little")
        return {"kind": C_CHECK_PAGE, "seq": seq, "page": page, "bits": bits}
    if kind == C_ACK_ITEM:
        (recv_idx,) = struct.unpack_from("<H", raw, 4)
        return {"kind": C_ACK_ITEM, "seq": seq, "recv_idx": recv_idx}
    if kind == C_DEATH:
        return {"kind": C_DEATH, "seq": seq, "death_seq": raw[4]}
    if kind == C_GOAL:
        return {"kind": C_GOAL, "seq": seq}
    if kind == C_TELEMETRY:
        map_sec, party, badges, dex, money, toast_seq = struct.unpack_from("<BBBBIB", raw, 4)
        return {
            "kind": C_TELEMETRY, "seq": seq, "map_section": map_sec, "party_count": party,
            "badges_mask": badges, "dex_caught": dex, "money": money, "toast_seq": toast_seq,
        }
    return None


class ArchipelagoEngine:
    """HostSession activity engine that syncs FRLG checks, items, DeathLink, and goal."""

    def __init__(self, *, on_checks=None, on_death=None, on_goal=None, log=print):
        self.on_checks = on_checks or (lambda ids: None)
        self.on_death = on_death or (lambda: None)
        self.on_goal = on_goal or (lambda: None)
        self.log = log
        self.info = getattr(log, "info", log)

        # HostSession telemetry fields
        self.echo_backlog = 0
        self.echo_progress = 0
        self.last_echo_cmd = None
        self.echo_emissions = 0
        self.echo_blocks = []
        self.echo_dropped = 0
        self.echo_coalesced = 0
        self.echo_backlog_peak = 0
        self.disconnect_requested = False
        self.done = False

        # AP bridge state
        self.ap_connected = False
        self.seed_hash = 0
        self.received_items: list[QueuedItem] = []
        self.console_recv_idx: int | None = None
        self.console_seed_hash: int | None = None
        self.checked_bits: set[int] = set()
        self.sent_ap_checks: set[int] = set()
        self.host_death_seq = 0
        self.console_death_seq = 0
        self.last_child_death_seq = 0
        self.goal_reported = False
        self.goal_mode = GOAL_CHAMPION
        self.hello_seen = False
        self._tick_phase = 0
        self._last_child_pkt = None
        self._death_cooldown_until = 0.0
        self.death_link_cooldown_s = 15.0
        # Live console telemetry (populated by C_TELEMETRY)
        self.map_section = 0
        self.map_name = "Unknown"
        self.party_count = 0
        self.badges_mask = 0
        self.dex_caught = 0
        self.money = 0
        # Remote toast queue: deque of (seq, text)
        self._toast_queue: deque[tuple[int, str]] = deque()
        self._next_toast_seq = 1
        self.console_toast_seq = 0

    def queue_toast(self, text):
        """Queue a short message (<=29 chars) to display as an in-game notification on the console."""
        seq = self._next_toast_seq
        self._next_toast_seq = (seq % 255) + 1
        self._toast_queue.append((seq, str(text)[:29]))
        return seq

    def set_ap_connected(self, connected, seed_hash=0):
        self.ap_connected = bool(connected)
        if seed_hash:
            self.seed_hash = seed_hash & 0xFFFFFFFF

    def set_goal_mode(self, goal_mode):
        self.goal_mode = int(goal_mode) & HSTATUS_GOAL_MASK
        self._check_goal()

    def _check_goal(self):
        if self.goal_reported:
            return
        if self.goal_mode == GOAL_CHAMPION and 11 in self.checked_bits:
            self.goal_reported = True
            self.info("[AP] Hall of Fame checked -> GOAL reached!")
            self.on_goal()
        elif self.goal_mode == GOAL_EIGHT_BADGES and all(b in self.checked_bits for b in range(8)):
            self.goal_reported = True
            self.info("[AP] All 8 badges checked -> GOAL reached!")
            self.on_goal()
        elif self.goal_mode == GOAL_POKEDEX_50 and 20 in self.checked_bits:
            self.goal_reported = True
            self.info("[AP] Pokedex 50 species checked -> GOAL reached!")
            self.on_goal()
        elif self.goal_mode == GOAL_MEWTWO and 26 in self.checked_bits:
            self.goal_reported = True
            self.info("[AP] Cerulean Cave Mewtwo checked -> GOAL reached!")
            self.on_goal()

    def set_received_items(self, items: list[QueuedItem]):
        """Replace/extend the authoritative received items list from the AP server."""
        self.received_items = list(items)

    def push_received_item(self, item: QueuedItem):
        if item.index == len(self.received_items):
            self.received_items.append(item)
        elif item.index < len(self.received_items):
            self.received_items[item.index] = item

    def trigger_death_link(self):
        now = time.monotonic()
        if now < self._death_cooldown_until:
            return False
        self._death_cooldown_until = now + self.death_link_cooldown_s
        self.host_death_seq = (self.host_death_seq + 1) & 0xFF
        if self.host_death_seq == 0:
            self.host_death_seq = 1
        return True

    def mark_disconnect_sent(self):
        self.disconnect_requested = False

    @property
    def established(self):
        return self.hello_seen

    def feed_child_slot(self, slot14):
        pkt = parse_child_slot(slot14)
        if pkt is None:
            return
        self._last_child_pkt = pkt
        kind = pkt["kind"]
        if kind == C_HELLO:
            first = not self.hello_seen
            self.hello_seen = True
            self.console_seed_hash = pkt["seed_hash"]
            if self.console_recv_idx is None or pkt["recv_idx"] > self.console_recv_idx:
                self.console_recv_idx = pkt["recv_idx"]
            self.console_death_seq = pkt["death_seq"]
            if first:
                self.info(
                    f"[AP] Console connected: seed=0x{pkt['seed_hash']:08X} "
                    f"recv_idx={pkt['recv_idx']} death_seq={pkt['death_seq']}"
                )
        elif kind == C_CHECK_PAGE:
            page = pkt["page"]
            if page < 4:
                bits = pkt["bits"]
                new_ap_ids = []
                for b in range(64):
                    if (bits >> b) & 1:
                        bit_idx = page * 64 + b
                        if bit_idx not in self.checked_bits:
                            self.checked_bits.add(bit_idx)
                            loc = catalog.LOCATIONS_BY_BIT.get(bit_idx)
                            if loc is not None and loc.ap_id not in self.sent_ap_checks:
                                self.sent_ap_checks.add(loc.ap_id)
                                new_ap_ids.append(loc.ap_id)
                                self.info(f"[AP] Check completed: {loc.name} (bit {bit_idx})")
                if new_ap_ids:
                    self.on_checks(new_ap_ids)
                self._check_goal()
        elif kind == C_ACK_ITEM:
            idx = pkt["recv_idx"]
            if self.console_recv_idx is None or idx > self.console_recv_idx:
                self.console_recv_idx = idx
                self.info(f"[AP] Console confirmed item delivery up to index {idx}")
        elif kind == C_DEATH:
            seq = pkt["death_seq"]
            if seq != self.last_child_death_seq:
                self.last_child_death_seq = seq
                now = time.monotonic()
                if now >= self._death_cooldown_until:
                    self._death_cooldown_until = now + self.death_link_cooldown_s
                    self.info(f"[AP] Console reported DeathLink (seq {seq})")
                    self.on_death()
        elif kind == C_GOAL:
            if not self.goal_reported:
                self.goal_reported = True
                self.info("[AP] Console reported GOAL reached!")
                self.on_goal()
        elif kind == C_TELEMETRY:
            self.map_section = pkt["map_section"]
            self.map_name = maps.section_name(self.map_section) if self.map_section else "Unknown"
            self.party_count = pkt["party_count"]
            self.badges_mask = pkt["badges_mask"]
            self.dex_caught = pkt["dex_caught"]
            self.money = pkt["money"]
            self.console_toast_seq = pkt["toast_seq"]
            if self._toast_queue and self._toast_queue[0][0] == self.console_toast_seq:
                self._toast_queue.popleft()

    def tick(self):
        """Return 7 u16 words (14 bytes) for Row 0 of the parent UNI table."""
        self._tick_phase = (self._tick_phase + 1) & 0xFF

        # Priority 1: Pending DeathLink to console
        if self.hello_seen and self.host_death_seq and self.console_death_seq != self.host_death_seq:
            if (self._tick_phase & 1) == 0:
                return pack_host_death(self.host_death_seq)

        # Priority 2: Next undelivered Archipelago item (interleaved with its 30-byte label)
        if self.console_recv_idx is not None and self.console_recv_idx < len(self.received_items):
            item = self.received_items[self.console_recv_idx]
            encoded = encode_label(item.label)
            phase = self._tick_phase % 4
            if phase < 3:
                return pack_host_text(phase, encoded)
            return pack_host_item(item)

        # Priority 3: Pending remote toast message (interleaved with its 30-byte label)
        if self.hello_seen and self._toast_queue:
            tseq, ttext = self._toast_queue[0]
            encoded = encode_label(ttext)
            phase = self._tick_phase % 4
            if phase < 3:
                return pack_host_text(phase, encoded)
            return pack_host_toast(tseq)

        # Default: heartbeat status
        return pack_host_status(
            self.ap_connected,
            len(self.received_items),
            len(self.checked_bits),
            self.host_death_seq,
            self.seed_hash,
            goal_mode=self.goal_mode,
            goal_done=self.goal_reported,
        )
