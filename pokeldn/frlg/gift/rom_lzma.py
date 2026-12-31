"""The ROM transfer's LZMA stream: what asm/rom-lzma.c decodes [docs/rse_switch_build.md, The LZMA
stream]. lc = 0, lp = 0, pb = 2, a model reset every chunk. The matches are liblzma's [_parse] when the
stream has little but itself to copy from, and a greedy search's when it has a cartridge.

The dictionary is the console's ROM copy as it stands while the stream decodes: virtual position
v < BLOCKS * BLOCK is the copy's byte v, and past it the stream's own output, block k of it being ROM
block order[k]. A copy block is a source only while it still holds what the host knows of it: not
yet overwritten by the stream, and known from the survey. The order puts a block before the copy
blocks it would copy from [order]."""

import bisect
import heapq
import re
import struct
from array import array

try:
    import lzma
except ImportError:                     # a Python built without it: the greedy search alone
    lzma = None

BLOCK = 0x1000
BLOCKS = 0x1000
BASE = BLOCKS * BLOCK
PB_MASK = 3
MATCH_MAX = 273
CHAIN = 24
HASH_BITS = 22
# asm/rom-lzma.c's per-frame accounting: a symbol costs SYMBOL_COST, a copied byte 1, BUDGET a frame
# (tests/test_rom_transfer.py reads both from the source).
SYMBOL_COST = 6
BUDGET = 900
MARK_STEP = 256
NOT_FF = re.compile(rb"[^\xff]")

NEXT_LIT = (0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 4, 5)
UNKNOWN, EMITTED, LIVE, SLOT, STILL = range(5)


class _Encoder:
    def __init__(self):
        self.low, self.range, self.cache, self.csize, self.out = 0, 0xFFFFFFFF, 0, 1, bytearray()

    def _shift(self):
        if self.low < 0xFF000000 or self.low >= 1 << 32:
            carry, temp = self.low >> 32, self.cache
            while True:
                self.out.append((temp + carry) & 0xFF)
                temp = 0xFF
                self.csize -= 1
                if not self.csize:
                    break
            self.cache = (self.low >> 24) & 0xFF
        self.csize += 1
        self.low = (self.low & 0x00FFFFFF) << 8

    def bit(self, probs, i, b):
        p = probs[i]
        bound = (self.range >> 11) * p
        if b:
            self.low += bound
            self.range -= bound
            probs[i] = p - (p >> 5)
        else:
            self.range = bound
            probs[i] = p + ((2048 - p) >> 5)
        while self.range < 1 << 24:
            self.range <<= 8
            self._shift()

    def direct(self, value, n):
        for k in range(n - 1, -1, -1):
            self.range >>= 1
            if (value >> k) & 1:
                self.low += self.range
            while self.range < 1 << 24:
                self.range <<= 8
                self._shift()

    def tree(self, probs, base, nbits, sym):
        m = 1
        for k in range(nbits - 1, -1, -1):
            b = (sym >> k) & 1
            self.bit(probs, base + m, b)
            m = (m << 1) | b

    def rtree(self, probs, base, nbits, sym):
        m = 1
        for _ in range(nbits):
            b = sym & 1
            sym >>= 1
            self.bit(probs, base + m, b)
            m = (m << 1) | b

    def flush(self):
        for _ in range(5):
            self._shift()


class _Model:
    def __init__(self):
        self.match, self.rep0long = [1024] * 192, [1024] * 192
        self.rep, self.repg0, self.repg1, self.repg2 = ([1024] * 12 for _ in range(4))
        self.slot, self.spec, self.align, self.lit = [1024] * 256, [1024] * 114, [1024] * 16, [1024] * 0x300
        self.lens = [[1024] * 514, [1024] * 514]            # choice, choice2, low[16][8], mid[16][8], high


def _length(enc, probs, n, ps):
    n -= 2
    if n < 8:
        enc.bit(probs, 0, 0)
        enc.tree(probs, 2 + (ps << 3), 3, n)
    elif n < 16:
        enc.bit(probs, 0, 1)
        enc.bit(probs, 1, 0)
        enc.tree(probs, 130 + (ps << 3), 3, n - 8)
    else:
        enc.bit(probs, 0, 1)
        enc.bit(probs, 1, 1)
        enc.tree(probs, 258, 8, n - 16)


def _distance(enc, model, dist, n):
    if dist < 4:
        slot = dist
    else:
        top = dist.bit_length() - 1
        slot = (top << 1) | ((dist >> (top - 1)) & 1)
    enc.tree(model.slot, min(n - 2, 3) << 6, 6, slot)
    if slot >= 4:
        nd = (slot >> 1) - 1
        base = (2 | (slot & 1)) << nd
        rest = dist - base
        if slot < 14:
            enc.rtree(model.spec, base - slot - 1, nd, rest)
        else:
            enc.direct(rest >> 4, nd - 4)
            enc.rtree(model.align, 0, 4, rest & 15)


def order(refs, blocks, live, least=8):
    """-> an emission order for `blocks`: a block that copies at least `least` bytes from copy block m
    goes before m (Kahn's sort, the highest block first among the free; a cycle is broken at the
    highest block left). `refs`: block -> {copy block: bytes}, from Stream.references()."""
    blocks, live = set(blocks), set(live)
    after = {b: set() for b in blocks}
    indeg = dict.fromkeys(blocks, 0)
    for c, d in refs.items():
        for m, n in d.items():
            if n >= least and m != c and c in blocks and m in blocks and m not in live and m not in after[c]:
                after[c].add(m)
                indeg[m] += 1
    ready = [-b for b in blocks if not indeg[b]]
    heapq.heapify(ready)
    out, done = [], set()
    while len(out) < len(blocks):
        if ready:
            b = -heapq.heappop(ready)
            if b in done:
                continue
        else:
            b = max(blocks - done)
        done.add(b)
        out.append(b)
        for m in after[b]:
            indeg[m] -= 1
            if not indeg[m] and m not in done:
                heapq.heappush(ready, -m)
    return out


def _parse(data):
    """-> liblzma's matches in `data`, [(position, length, distance - 1)] in order; the rest is literals. It searches
    far better than a loop here can, but knows neither the chunks nor the copy: its stream is only read for them."""
    packed = lzma.compress(data, lzma.FORMAT_RAW, filters=[{
        "id": lzma.FILTER_LZMA1, "dict_size": max(1 << 16, len(data)), "lc": 0, "lp": 0, "pb": 2, "mode": lzma.MODE_NORMAL,
        "mf": lzma.MF_BT4, "nice_len": MATCH_MAX, "depth": 1000}])
    size, at, out = len(data), 5, []
    rng, code = 0xFFFFFFFF, int.from_bytes(packed[1:5], "big")
    packed += bytes(8)
    model = _Model()

    def bit(probs, i):
        nonlocal rng, code, at
        p = probs[i]
        bound = (rng >> 11) * p
        if code < bound:
            rng, b = bound, 0
            probs[i] = p + ((2048 - p) >> 5)
        else:
            code -= bound
            rng -= bound
            b = 1
            probs[i] = p - (p >> 5)
        if rng < 1 << 24:
            rng <<= 8
            code = code << 8 | packed[at]
            at += 1
        return b

    def tree(probs, base, n):
        m = 1
        for _ in range(n):
            m = m << 1 | bit(probs, base + m)
        return m - (1 << n)

    def rtree(probs, base, n):
        m, sym = 1, 0
        for k in range(n):
            b = bit(probs, base + m)
            m = m << 1 | b
            sym |= b << k
        return sym

    def length(probs):
        if not bit(probs, 0):
            return tree(probs, 2 + (ps << 3), 3) + 2
        if not bit(probs, 1):
            return tree(probs, 130 + (ps << 3), 3) + 10
        return tree(probs, 258, 8) + 18

    i, state, reps, lit = 0, 0, [0, 0, 0, 0], model.lit
    while i < size:
        ps = i & PB_MASK
        if not bit(model.match, (state << 4) + ps):
            sym = 1
            if state >= 7:
                mb, offs = data[i - reps[0] - 1], 0x100
                while sym < 0x100:
                    mb <<= 1
                    b = bit(lit, offs + (mb & offs) + sym)
                    sym = sym << 1 | b
                    offs &= mb if b else ~mb
            else:
                while sym < 0x100:
                    sym = sym << 1 | bit(lit, sym)
            state = NEXT_LIT[state]
            i += 1
            continue
        if bit(model.rep, state):
            if not bit(model.repg0, state):
                if not bit(model.rep0long, (state << 4) + ps):
                    out.append((i, 1, reps[0]))
                    state = 9 if state < 7 else 11
                    i += 1
                    continue
            elif not bit(model.repg1, state):
                reps.insert(0, reps.pop(1))
            else:
                reps.insert(0, reps.pop(2 + bit(model.repg2, state)))
            n = length(model.lens[1])
            state = 8 if state < 7 else 11
        else:
            n = length(model.lens[0])
            dist = slot = tree(model.slot, min(n - 2, 3) << 6, 6)
            if slot >= 4:
                nd = (slot >> 1) - 1
                dist = (2 | slot & 1) << nd
                if slot < 14:
                    dist += rtree(model.spec, dist - slot - 1, nd)
                else:
                    v = 0
                    for _ in range(nd - 4):
                        rng >>= 1
                        v <<= 1
                        if code >= rng:
                            code -= rng
                            v |= 1
                        if rng < 1 << 24:
                            rng <<= 8
                            code = code << 8 | packed[at]
                            at += 1
                    dist += (v << 4) + rtree(model.align, 0, 4)
            reps = [dist] + reps[:3]
            state = 7 if state < 7 else 10
        out.append((i, n, reps[0]))
        i += n
    return out


PLAN_BLOCKS = 1024                      # of the copy at most for `plan`: a resumed stream's own, not a cartridge


def planned(known, order, slots):
    """Whether liblzma finds the matches: the stream overwrites nothing it could copy from, and what is left of the copy
    is small. Then `order` need not be chosen."""
    return (lzma is not None and not slots and not any(known[b] for b in order)
            and sum(map(bool, known)) <= PLAN_BLOCKS)


class Stream:
    """`copy`: the host's model of the console's 16 MB copy; `known[m]`: whether block m of it is
    what the copy holds. `targets`: block -> its 4 KB; `order`: the blocks in emission order;
    `slots`: live block -> its staging block. `free=True` ignores what the stream overwrites, for
    references()."""

    def __init__(self, copy, known, targets, order, slots, free=False):
        self.order, self.slots, self.free = list(order), dict(slots), free
        self.pos = {b: k for k, b in enumerate(self.order)}
        self.owner = {slot: block for block, slot in self.slots.items()}
        self.kind = bytearray(BLOCKS)
        for m in range(BLOCKS):
            if not known[m]:
                self.kind[m] = UNKNOWN
            elif m in self.owner:
                self.kind[m] = SLOT
            elif m in self.slots:
                self.kind[m] = LIVE
            elif m in self.pos:
                self.kind[m] = EMITTED
            else:
                self.kind[m] = STILL
        self.refs = {}
        self.v = bytes(copy) + b"".join(targets[b] for b in self.order)
        self.matches = self._plan() if not free and planned(known, self.order, slots) else None
        if self.matches is None:
            self._index()

    def _plan(self):
        """-> liblzma's matches [(virtual position, length, distance - 1)], after the blocks of the copy to copy from."""
        still = [m for m in range(BLOCKS) if self.kind[m] == STILL]
        size = len(still) * BLOCK
        out = []
        for i, n, dist in _parse(b"".join(self.v[m * BLOCK:(m + 1) * BLOCK] for m in still) + self.v[BASE:]):
            while n and i >= size:
                src = i - dist - 1
                run, at = n, BASE + i - size
                if src >= size:
                    out.append((at, n, dist))
                    break
                k = src >> 12                   # in the copy: to the end of blocks that follow each other there
                last = k
                while last + 1 < len(still) and still[last + 1] == still[last] + 1:
                    last += 1
                end = (last + 1) * BLOCK
                run = min(n, end - src)
                keep = run - (src + run == end)     # a literal after it reads one byte more
                if keep:
                    out.append((at, keep, at - (still[k] * BLOCK + (src & (BLOCK - 1))) - 1))
                i, n = i + run, n - run
        return out

    def _index(self):
        """Hash chains over every 4-byte key, copy and stream alike; a chain skips 0xFF runs."""
        v, mask = self.v, (1 << HASH_BITS) - 1
        head = array("i", [-1]) * (1 << HASH_BITS)
        prev = array("i", [-1]) * len(v)
        unpack = struct.Struct("<I").unpack_from
        start, end = 0, len(v) - 3
        while start < end:
            for i in range(start, end):
                word = unpack(v, i)[0]
                if word == 0xFFFFFFFF:
                    break
                h = ((word * 2654435761) & 0xFFFFFFFF) >> (32 - HASH_BITS) & mask
                prev[i] = head[h]
                head[h] = i
            else:
                break
            data = NOT_FF.search(v, i + 4)
            start = data.start() - 3 if data else end
        self.prev = prev

    def _available(self, m, current):
        """`current`: the emission position being decoded."""
        kind = self.kind[m]
        if kind == UNKNOWN:
            return False
        if self.free:
            return True
        if kind == EMITTED:
            return self.pos[m] >= current
        if kind == SLOT:
            return self.pos[self.owner[m]] >= current
        return True

    def references(self):
        """-> {block: {copy block: bytes}} its matches take from the copy, the stream unconstrained."""
        self.free, self.refs = True, {}
        self.chunks()
        self.free = False
        return self.refs

    def _limit(self, src, current):
        """How far a match from copy byte `src` may run before a block it may not read."""
        m = src >> 12
        while m < BLOCKS and self._available(m, current):
            if (m << 12) - src >= MATCH_MAX + 1:
                return MATCH_MAX
            m += 1
        # A literal after the match is coded against the next byte: it must be one the host knows.
        return (m << 12) - src - (m < BLOCKS and self.kind[m] == UNKNOWN)

    def chunks(self, size=64):
        """-> [(bytes emitted before the chunk, blocks in it, its LZMA bytes, marks)]; a mark (byte,
        cost) says decoding needs the stream up to `byte` to have spent `cost` units of the
        decoder's budget, one mark per MARK_STEP units."""
        out, total = [], len(self.order)
        for first in range(0, total, size):
            count = min(size, total - first)
            out.append((first * BLOCK, count, *self._chunk(BASE + first * BLOCK, BASE + (first + count) * BLOCK)))
        return out

    def _chunk(self, begin, end):
        enc, model, v, prev = _Encoder(), _Model(), self.v, None if self.matches is not None else self.prev
        state, reps, i = 0, [0, 0, 0, 0], begin
        cost, marks = 0, []
        plan = self.matches
        nth = bisect.bisect_right(plan, begin, key=lambda m: m[0] + m[1]) if plan is not None else 0
        while i < end:
            if cost >= (len(marks) + 1) * MARK_STEP:
                marks.append((len(enc.out) + enc.csize, cost))
            current = (i - BASE) >> 12
            room = min(MATCH_MAX, end - i)

            def run(src):
                limit = room
                if src < BASE:
                    # The block finishing at the boundary is written to the ROM copy then: past it,
                    # a match reads only bytes still there for the next block.
                    edge = ((i - BASE) | (BLOCK - 1)) + 1 + BASE - i
                    limit = min(room, self._limit(src, current), max(edge, self._limit(src, current + 1)))
                n = 0
                while n < limit and v[src + n] == v[i + n]:
                    n += 1
                return n

            def usable(src):
                return 0 <= src < i and (src >= BASE or self._available(src >> 12, current))

            rep_k, rep_n = -1, 0
            for k, r in enumerate(reps if plan is None else ()):
                src = i - r - 1
                if usable(src):
                    n = run(src)
                    if n > rep_n:
                        rep_k, rep_n = k, n
            best_n, best_d, c, tries = 0, 0, prev[i] if plan is None and i < len(prev) else -1, 0
            while c >= 0 and tries < CHAIN:
                if usable(c):
                    n = run(c)
                    if n > best_n:
                        best_n, best_d = n, i - c - 1
                        if n == room:
                            break
                c, tries = prev[c], tries + 1
            if plan is not None:
                while nth < len(plan) and plan[nth][0] + plan[nth][1] <= i:
                    nth += 1
                if nth < len(plan) and plan[nth][0] <= i:
                    at, n, dist = plan[nth]
                    n = min(at + n - i, room)
                    if dist in reps:
                        rep_k, rep_n = reps.index(dist), n
                    else:
                        best_n, best_d = n, dist
            ps = (i - BASE) & PB_MASK
            if rep_n >= 2 and rep_n + 1 >= best_n:
                enc.bit(model.match, (state << 4) + ps, 1)
                enc.bit(model.rep, state, 1)
                if rep_k == 0:
                    enc.bit(model.repg0, state, 0)
                    enc.bit(model.rep0long, (state << 4) + ps, 1)
                else:
                    enc.bit(model.repg0, state, 1)
                    enc.bit(model.repg1, state, rep_k != 1)
                    if rep_k > 1:
                        enc.bit(model.repg2, state, rep_k - 2)
                    reps.insert(0, reps.pop(rep_k))
                _length(enc, model.lens[1], rep_n, ps)
                state = 8 if state < 7 else 11
                i += rep_n
                cost += SYMBOL_COST + rep_n
            elif best_n >= 3 or (best_n == 2 and best_d < 128 << (4 if plan else 0)):
                if self.free and i - best_d - 1 < BASE:
                    taken = self.refs.setdefault(self.order[current], {})
                    m = (i - best_d - 1) >> 12
                    taken[m] = taken.get(m, 0) + best_n
                enc.bit(model.match, (state << 4) + ps, 1)
                enc.bit(model.rep, state, 0)
                _length(enc, model.lens[0], best_n, ps)
                _distance(enc, model, best_d, best_n)
                reps = [best_d] + reps[:3]
                state = 7 if state < 7 else 10
                i += best_n
                cost += SYMBOL_COST + best_n
            else:
                enc.bit(model.match, (state << 4) + ps, 0)
                byte = v[i]
                if state >= 7:                  # a matched literal against what the console holds
                    src = i - reps[0] - 1
                    mb, offs, sym = self._held(src, current), 0x100, byte | 0x100
                    while sym < 0x10000:
                        mb <<= 1
                        enc.bit(model.lit, offs + (mb & offs) + (sym >> 8), (sym >> 7) & 1)
                        sym <<= 1
                        offs &= ~(mb ^ sym)
                else:
                    enc.tree(model.lit, 0, 8, byte)
                state = NEXT_LIT[state]
                i += 1
                cost += SYMBOL_COST
        enc.flush()
        return bytes(enc.out), marks

    def _held(self, src, current):
        """The byte the console reads at virtual `src`, where the stream may have replaced the copy."""
        if src >= BASE or self._available(src >> 12, current):
            return self.v[src]
        m = src >> 12                          # overwritten: by its own target, or a staged block
        return self.v[BASE + self.pos[self.owner.get(m, m)] * BLOCK + (src & (BLOCK - 1))]
