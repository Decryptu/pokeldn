/* Guest RAM: its home is the ROM copy, which only `swi 0x48` writes, 4 KiB at a time. The pages being written are in
 * EWRAM; the oldest goes home when another needs its place. */
#include "gba.h"

#define SLOTS 50
static EWRAM u32 slots[SLOTS][PAGE / 4];
static EWRAM short owner[SLOTS];
static u32 hand;
extern u8 maybe_changed[PAGES];

void memory_init(void) {
    for (u32 p = 0; p < PAGES; p++) maps[p].data = HOME - RAM_BASE, maps[p].code = 0;
    for (u32 i = 0; i < SLOTS; i++) owner[i] = -1;
    hand = 0;
}

void page_in(u32 page) {
    u32 slot = hand;
    int old = owner[slot];
    hand = slot + 1 == SLOTS ? 0 : slot + 1;
    if (old >= 0) {
        put_page((HOME >> 12 & 0xFFF) + (u32)old, slots[slot]);
        maps[old].data = HOME - RAM_BASE;
    }
    copy_words(slots[slot], (void *)(HOME + page * PAGE), PAGE / 4);
    owner[slot] = (short)page;
    maps[page].data = (u32)slots[slot] - RAM_BASE - page * PAGE;
    maybe_changed[page] |= 1;
}

/* fence.i: what was written since the last one. A page still in EWRAM may be written again without a word. */
void changed_reset(void) {
    for (u32 p = 0; p < PAGES; p++) maybe_changed[p] = 0;
    for (u32 i = 0; i < SLOTS; i++) if (owner[i] >= 0) maybe_changed[owner[i]] = 1;
}

u8 *writable(u32 at) {
    u32 p = (at - RAM_BASE) >> 12;
    if (maps[p].data + at >> 27 & 1) page_in(p);
    return (u8 *)(maps[p].data + at);
}

u32 rd32(u32 at) { return *(const u32 *)readable(at); }
u32 rd16(u32 at) { return *(const u16 *)readable(at); }
u32 rd8(u32 at) { return *readable(at); }
void wr32(u32 at, u32 v) { *(u32 *)writable(at) = v; }
void wr16(u32 at, u32 v) { *(u16 *)writable(at) = (u16)v; }
void wr8(u32 at, u32 v) { *writable(at) = (u8)v; }

static u32 in_ram(u32 at, u32 size) { return size <= RAM_SIZE && at - RAM_BASE <= RAM_SIZE - size; }

void host_copy(u32 to, u32 from, u32 size) {
    if (!in_ram(to, size) || !in_ram(from, size)) return;
    while (size) {
        u32 n = PAGE - (to & PAGE - 1), m = PAGE - (from & PAGE - 1);
        if (n > m) n = m;
        if (n > size) n = size;
        u8 *t = writable(to);                       /* first: it may send `from` home */
        const u8 *f = readable(from);
        to += n, from += n, size -= n;
        if (!((u32)t + (u32)f & 3) || !((u32)t - (u32)f & 3)) {
            while (n && ((u32)t & 3)) *t++ = *f++, n--;
            if (n >= 4 && !((u32)f & 3)) copy_words(t, f, n >> 2), t += n & ~3u, f += n & ~3u, n &= 3;
        }
        while (n) *t++ = *f++, n--;
    }
}

void host_fill(u32 to, u32 byte, u32 size) {
    if (!in_ram(to, size)) return;
    u32 v = (byte & 255) * 0x01010101;
    while (size) {
        u32 n = PAGE - (to & PAGE - 1);
        if (n > size) n = size;
        u8 *t = writable(to);
        to += n, size -= n;
        while (n && ((u32)t & 3)) *t++ = (u8)v, n--;
        for (; n >= 16; n -= 16, t += 16) ((u32 *)t)[0] = v, ((u32 *)t)[1] = v, ((u32 *)t)[2] = v, ((u32 *)t)[3] = v;
        while (n) *t++ = (u8)v, n--;
    }
}
