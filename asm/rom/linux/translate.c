/* RISC-V to ARM, a page of 1024 instructions at a time, into the ROM copy. A translated page is 1024 halfwords, where each
 * instruction's ARM code starts, in words from the page's start, then the code. Every instruction can be jumped to:
 * nothing is kept from one to the next but the guest registers of slots 0 to 9, in r3 to r12 [core.s]. */
#include "gba.h"

#define SCRATCH 32768                   /* the block being filled, then a page's table and code: 28 KiB at most */
EWRAM u32 scratch[SCRATCH / 4];         /* load() uses it too */
static EWRAM u16 fixes[1024][2];        /* forward branches: where, and to which instruction */
static EWRAM u32 sums[PAGES];
static EWRAM const u16 *kept[PAGES];    /* code of a page that may have changed since */
EWRAM u8 maybe_changed[PAGES];
void changed_reset(void);

static u32 next_block, filled;          /* of the ROM copy, for the next page; the bytes of it that are taken */
static u32 *w;

enum { LB, LBU, LH, LHU, LW, SB, SH, SW, JAL, CALL, JUMP, STEP, LOOP, CSRRCI, GROUP_READ, GROUP_WRITE };
#define CALL_AT(n) (136 + 4 * (n))
#define FAST __builtin_offsetof(struct Cpu, fast)
#define LW_AT(r) (FAST + 4 * ((r) - 3))          /* h_lw_r3 to h_lw_r12, then h_sw_r3 to h_sw_r12 */
#define SW_AT(r) (FAST + 4 * ((r) + 7))

enum { EQ = 0u, NE = 1u << 28, CS = 2u << 28, CC = 3u << 28, GE = 10u << 28, LT = 11u << 28, AL = 14u << 28 };
enum { AND = 0, EOR = 1 << 21, SUB = 2 << 21, RSB = 3 << 21, ADD = 4 << 21, CMP = 0x15 << 20, CMN = 0x17 << 20, ORR = 12 << 21,
       MOV = 13 << 21, BIC = 14 << 21, MVN = 15 << 21, IMM = 1 << 25 };
#define N(r) ((u32)(r) << 16)
#define D(r) ((u32)(r) << 12)

void translate_init(void) {
    next_block = CODE_START >> 12 & 0xFFF, filled = 0;
    for (u32 p = 0; p < PAGES; p++) maps[p].code = 0, kept[p] = 0, maybe_changed[p] = 0;
    cpu.call[LB] = (u32)h_lb, cpu.call[LBU] = (u32)h_lbu, cpu.call[LH] = (u32)h_lh, cpu.call[LHU] = (u32)h_lhu;
    cpu.call[LW] = (u32)h_lw, cpu.call[SB] = (u32)h_sb, cpu.call[SH] = (u32)h_sh, cpu.call[SW] = (u32)h_sw;
    cpu.call[JAL] = (u32)h_jal, cpu.call[CALL] = (u32)h_call, cpu.call[JUMP] = (u32)h_jump, cpu.call[STEP] = (u32)h_step;
    cpu.call[LOOP] = (u32)h_loop, cpu.call[CSRRCI] = (u32)h_csrrci_mstatus;
    cpu.call[GROUP_READ] = (u32)h_group_read, cpu.call[GROUP_WRITE] = (u32)h_group_write;
    for (u32 n = 0; n < 20; n++) cpu.fast[n] = (u32)h_lw_r3 + (n < 10 ? n * 84 : (n - 10) * 84 + 36);
}

/* An ARM data-processing immediate, or -1. */
static s32 encode(u32 v) {
    if (v < 256) return (s32)v;
    for (u32 r = 2; r < 32; r += 2) {
        u32 x = v << r | v >> (32 - r);
        if (x < 256) return (s32)(r << 7 | x);
    }
    return -1;
}

static void put(u32 i) { *w++ = i; }

static void constant(u32 rd, u32 v) {
    s32 e = encode(v);
    if (e >= 0) { put(AL | IMM | MOV | D(rd) | (u32)e); return; }
    e = encode(~v);
    if (e >= 0) { put(AL | IMM | MVN | D(rd) | (u32)e); return; }
    put(0xE59F0000 | D(rd));                        /* ldr rd, [pc] */
    put(0xEA000000);                                /* over the word */
    put(v);
}

static void call_at(u32 at) {
    put(0xE1A0E00F);                                /* mov lr, pc */
    put(0xE59DF000 | at);                           /* ldr pc, [sp, #] */
}
static void call(u32 n) { call_at(CALL_AT(n)); }

static u32 host(u32 r) { return rv_slot[r] < PINNED ? rv_slot[r] + 3u : 0; }

/* Guest register r as an ARM one: its own, or `t` loaded with it. */
static u32 from(u32 r, u32 t) {
    u32 h = host(r);
    if (h) return h;
    if (r) put(0xE59D0000 | D(t) | rv_slot[r] * 4u);
    else put(AL | IMM | MOV | D(t));
    return t;
}
static u32 to(u32 r) { return host(r); }            /* r0 if it has none; stored() after */
static void stored(u32 r) { if (!host(r)) put(0xE58D0000 | rv_slot[r] * 4u); }

static void add_imm(u32 rd, u32 rn, s32 v) {
    u32 op = v < 0 ? SUB : ADD, m = v < 0 ? (u32)-v : (u32)v;
    if (!m) { if (rd != rn) put(AL | MOV | D(rd) | rn); return; }
    s32 e = encode(m);
    if (e >= 0) { put(AL | IMM | op | N(rn) | D(rd) | (u32)e); return; }
    put(AL | IMM | op | N(rn) | D(rd) | (u32)encode(m & 0xF00));
    put(AL | IMM | op | N(rd) | D(rd) | (m & 0xFF));
}

static void compare_imm(u32 rn, s32 v) {
    s32 e = encode((u32)v);
    if (e >= 0) { put(AL | IMM | CMP | N(rn) | (u32)e); return; }
    e = encode((u32)-v);
    if (e >= 0) { put(AL | IMM | CMN | N(rn) | (u32)e); return; }
    constant(1, (u32)v);
    put(AL | CMP | N(rn) | 1);
}

static void set_if(u32 rd, u32 condition) {
    put(AL | IMM | MOV | D(rd));
    put(condition | IMM | MOV | D(rd) | 1);
}

static void step(u32 pc) { call(STEP); put(pc); }

static void op_imm(u32 i, u32 pc) {
    u32 rd = i >> 7 & 31, f = i >> 12 & 7, rs = i >> 15 & 31, d, n;
    s32 v = (s32)i >> 20, e;
    if (!rd) return;
    d = to(rd);
    if (!rs && f == 0) { constant(d, (u32)v); stored(rd); return; }
    n = from(rs, 0);
    switch (f) {
    case 0: add_imm(d, n, v); break;
    case 1: put(AL | MOV | D(d) | (u32)(v & 31) << 7 | n); break;
    case 2: compare_imm(n, v); set_if(d, LT); break;
    case 3: compare_imm(n, v); set_if(d, CC); break;
    case 4:
        if (v == -1) { put(AL | MVN | D(d) | n); break; }
        if ((e = encode((u32)v)) >= 0) { put(AL | IMM | EOR | N(n) | D(d) | (u32)e); break; }
        constant(1, (u32)v);
        put(AL | EOR | N(n) | D(d) | 1);
        break;
    case 5:
        if (!(v & 31)) put(AL | MOV | D(d) | n);
        else put(AL | MOV | D(d) | (u32)(v & 31) << 7 | (v & 0x400 ? 0x40 : 0x20) | n);
        break;
    case 6:
        if ((e = encode((u32)v)) >= 0) { put(AL | IMM | ORR | N(n) | D(d) | (u32)e); break; }
        constant(1, (u32)v);
        put(AL | ORR | N(n) | D(d) | 1);
        break;
    case 7:
        if ((e = encode((u32)v)) >= 0) { put(AL | IMM | AND | N(n) | D(d) | (u32)e); break; }
        if ((e = encode((u32)~v)) >= 0) { put(AL | IMM | BIC | N(n) | D(d) | (u32)e); break; }
        constant(1, (u32)v);
        put(AL | AND | N(n) | D(d) | 1);
        break;
    }
    stored(rd);
}

static void op_reg(u32 i, u32 pc) {
    u32 rd = i >> 7 & 31, f = i >> 12 & 7, d, n, m, top = i >> 25;
    if (top == 1 && (f == 2 || f >= 4)) { step(pc); return; }       /* mulhsu and division */
    if (top > 1 && top != 32) { step(pc); return; }
    if (!rd) return;
    d = to(rd);
    n = from(i >> 15 & 31, 0);
    m = from(i >> 20 & 31, 1);
    if (top == 1) {
        if (f == 0) {                               /* mul: rd is not the first operand */
            if (d == n && d == m) put(AL | MOV | D(0) | n), n = 0;
            else if (d == n) n = m, m = d;
            if (d == n) put(AL | MOV | D(2) | n), n = 2;
            put(0xE0000090 | N(d) | m << 8 | n);
        } else {                                    /* the low word to r2, the high one to lr */
            put((f == 1 ? 0xE0C00090u : 0xE0800090u) | N(14) | D(2) | m << 8 | n);
            put(AL | MOV | D(d) | 14);
        }
        stored(rd);
        return;
    }
    switch (f) {
    case 0: put(AL | (top ? SUB : ADD) | N(n) | D(d) | m); break;
    case 1: case 5:
        put(AL | IMM | AND | N(m) | D(1) | 31);
        put(AL | MOV | D(d) | 1 << 8 | (f == 1 ? 0x10 : top ? 0x50 : 0x30) | n);
        break;
    case 2: put(AL | CMP | N(n) | m); set_if(d, LT); break;
    case 3: put(AL | CMP | N(n) | m); set_if(d, CC); break;
    case 4: put(AL | EOR | N(n) | D(d) | m); break;
    case 6: put(AL | ORR | N(n) | D(d) | m); break;
    case 7: put(AL | AND | N(n) | D(d) | m); break;
    }
    stored(rd);
}

static s32 offset(u32 i) { return i & 0x20 ? ((s32)i >> 25) * 32 + (s32)(i >> 7 & 31) : (s32)i >> 20; }

/* Loads and stores from the same register, with what is computed between them: the page is looked for once. The same
 * instructions follow one by one, for when it is not one page, and for jumps past the first. */
static u32 *group(const u32 *guest, u32 k, u32 pc, u32 *after) {
    u32 base = guest[k] >> 15 & 31, end = k, count = 0, words = 0, stores = 0, turn = 0, *over;
    s32 low = 4096, high = -4096;
    for (u32 j = k; j < 1024 && j < k + 24; j++) {
        u32 i = guest[j], o = i & 0x7F, f = i >> 12 & 7, load = o == 3;
        if (load || o == 0x23) {
            s32 at = offset(i), last = at + (1 << (f & 3)) - 1;
            if ((i >> 15 & 31) != base || (load ? f == 3 || f > 5 : f > 2) || (load && !(i >> 7 & 31))) break;
            if ((f & 3) == 2) {
                if (words && ((u32)at & 3) != turn) break;
                turn = (u32)at & 3, words = 1;
            }
            if (at > low) at = low;
            if (last < high) last = high;
            if (last - at > 250) break;
            low = at, high = last, count++, end = j + 1;
            if (!load) stores = 1;
            else if ((i >> 7 & 31) == base) break;
        } else if (o == 0x13 || o == 0x37 || o == 0x17 || (o == 0x33 && (i >> 25 == 0 || i >> 25 == 32))) {
            if ((i >> 7 & 31) == base) break;
        } else break;
    }
    if (count < 2 || !words) return 0;
    low -= (s32)(((u32)low - turn) & 3);
    for (u32 j = k; j < end; j++)                   /* halfwords where words are not */
        if ((guest[j] & 0x5F) == 3 && (guest[j] >> 12 & 3) == 1 && ((u32)(offset(guest[j]) - low) & 1)) return 0;
    add_imm(0, from(base, 0), low);
    put(AL | IMM | MOV | D(1) | (u32)(high - low));
    call(stores ? GROUP_WRITE : GROUP_READ);
    over = w++;
    for (u32 j = k; j < end; j++, pc += 4) {
        u32 i = guest[j], o = i & 0x7F, f = i >> 12 & 7, at = (u32)(offset(i) - low), rd = i >> 7 & 31, r;
        static const u32 half[8] = {0xD0, 0xF0, 0, 0, 0, 0xB0, 0, 0};
        if (o == 0x13) op_imm(i, pc);
        else if (o == 0x33) op_reg(i, pc);
        else if (o == 0x37 || o == 0x17) { if (rd) constant(to(rd), (i & 0xFFFFF000) + (i & 0x20 ? 0 : pc)), stored(rd); }
        else if (o == 3) {
            r = to(rd);
            if (f == 2 || f == 4) put((f == 2 ? 0xE5900000u : 0xE5D00000u) | N(14) | D(r) | at);
            else put(0xE1D00000 | half[f] | N(14) | D(r) | (at & 0xF0) << 4 | (at & 15));
            stored(rd);
        } else {
            r = from(i >> 20 & 31, 1);
            if (f != 1) put((f ? 0xE5800000u : 0xE5C00000u) | N(14) | D(r) | at);
            else put(0xE1C000B0 | N(14) | D(r) | (at & 0xF0) << 4 | (at & 15));
        }
    }
    *over = 0xEA000000 | ((u32)(w + 1 - over - 2) & 0xFFFFFF);
    *after = end;
    return w++;                                     /* for a jump past the same, one by one */
}

/* page -> its code; `plain`: 1 without groups, 2 every instruction by rv_step, for a page whose
 * translation would not fit. */
static u32 build(u32 page, u32 plain) {
    const u32 *guest = (const u32 *)readable(RAM_BASE + page * PAGE);
    u32 *out = scratch + filled / 4;
    u16 *table = (u16 *)out;
    u32 pc = RAM_BASE + page * PAGE, n_fixes = 0, base = pc;
    static const u8 load[8] = {LB, LH, LW, 255, LBU, LHU, 255, 255};
    static const u32 no[8] = {NE, EQ, 0, 0, GE, LT, CS, CC};
    u32 *over = 0, group_end = 0;
    w = out + 512;
    for (u32 k = 0; k < 1024; k++, pc += 4) {
        u32 i = guest[k], rd = i >> 7 & 31, f = i >> 12 & 7, n, t;
        if (over && k == group_end) *over = 0xEA000000 | ((u32)(w - over - 2) & 0xFFFFFF), over = 0;
        table[k] = (u16)(w - out);
        if (plain > 1) { step(pc); continue; }
        if (w > out + (SCRATCH - PAGE) / 4 - 160) return 0;
        if (!plain && k >= group_end && (i & 0x5F) == 3) over = group(guest, k, pc, &group_end);
        switch (i & 0x7F) {
        case 0x37: case 0x17:
            if (!rd) break;
            constant(to(rd), (i & 0xFFFFF000) + (i & 0x20 ? 0 : pc));
            stored(rd);
            break;
        case 0x13: op_imm(i, pc); break;
        case 0x33: op_reg(i, pc); break;
        case 0x03:
            if (load[f] == 255) { step(pc); break; }
            add_imm(0, from(i >> 15 & 31, 0), (s32)i >> 20);
            if (f == 2 && host(rd)) { call_at(LW_AT(host(rd))); break; }
            call(load[f]);
            if (!rd) break;
            if (host(rd)) put(AL | MOV | D(host(rd)));
            else stored(rd);
            break;
        case 0x23:
            if (f > 2) { step(pc); break; }
            add_imm(0, from(i >> 15 & 31, 0), ((s32)i >> 25) * 32 + (s32)rd);
            n = from(i >> 20 & 31, 1);
            if (f == 2 && n != 1) { call_at(SW_AT(n)); break; }
            if (n != 1) put(AL | MOV | D(1) | n);
            call(SB + f);
            break;
        case 0x63:
            if (f == 2 || f == 3) { step(pc); break; }
            t = pc + ((u32)((s32)i >> 19) & 0xFFFFF000) + (i << 4 & 0x800) + (i >> 20 & 0x7E0) + (i >> 7 & 0x1E);
            n = from(i >> 15 & 31, 0);
            if (i >> 20 & 31) put(AL | CMP | N(n) | from(i >> 20 & 31, 1));
            else put(AL | IMM | CMP | N(n));
            if (t - base >= PAGE) {
                put(no[f] | 0x0A000002);            /* over the next three */
                call(JAL);
                put(t);
            } else if (t > pc) {
                fixes[n_fixes][0] = (u16)(w - out), fixes[n_fixes++][1] = (u16)((t - base) >> 2);
                put((no[f] ^ NE) | 0x0A000000);
            } else {
                put(no[f] | 0x0A000005);
                put(0xE59D0000 | 132);              /* ldr r0, [sp, #attention] */
                put(AL | IMM | CMP | N(0));
                put(EQ | 0x0A000000 | ((u32)(table[(t - base) >> 2] - (w - out) - 2) & 0xFFFFFF));
                call(LOOP);
                put(t);
            }
            break;
        case 0x6F:
            t = pc + ((u32)((s32)i >> 11) & 0xFFF00000) + (i & 0xFF000) + (i >> 9 & 0x800) + (i >> 20 & 0x7FE);
            if (t - base >= PAGE) {
                if (rd == 1) { call(CALL); put(t); put(pc + 4); break; }
                if (rd) { constant(to(rd), pc + 4); stored(rd); }
                call(JAL);
                put(t);
                break;
            }
            if (rd) { constant(to(rd), pc + 4); stored(rd); }
            if (t > pc) {
                fixes[n_fixes][0] = (u16)(w - out), fixes[n_fixes++][1] = (u16)((t - base) >> 2);
                put(0xEA000000);
                break;
            }
            put(0xE59D0000 | 132);
            put(AL | IMM | CMP | N(0));
            put(EQ | 0x0A000000 | ((u32)(table[(t - base) >> 2] - (w - out) - 2) & 0xFFFFFF));
            call(LOOP);
            put(t);
            break;
        case 0x67:
            add_imm(0, from(i >> 15 & 31, 0), (s32)i >> 20);
            if (rd == 1) constant(to(1), pc + 4);
            else if (rd) {                          /* the target is in r0 */
                constant(1, pc + 4);
                if (host(rd)) put(AL | MOV | D(host(rd)) | 1);
                else put(0xE58D0000 | D(1) | rv_slot[rd] * 4u);
            }
            put(0xE59DF000 | CALL_AT(JUMP));
            break;
        case 0x0F: if (f) step(pc); break;
        case 0x73:
            if (i >> 12 == 0x30047) {               /* csrrci rd, mstatus, 8 */
                call(CSRRCI);
                put(pc);
                if (!rd) break;
                if (host(rd)) put(AL | MOV | D(host(rd)));
                else stored(rd);
                break;
            }
            step(pc);
            break;
        default: step(pc);
        }
    }
    if (over) *over = 0xEA000000 | ((u32)(w - over - 2) & 0xFFFFFF);
    call(JAL);
    put(pc);
    for (u32 k = 0; k < n_fixes; k++) {
        u32 at = fixes[k][0];
        out[at] |= (u32)(table[fixes[k][1]] - at - 2) & 0xFFFFFF;
    }
    return (u32)(w - out) * 4;
}

void translate(u32 page) {
    const u8 *guest = readable(RAM_BASE + page * PAGE);
    u32 sum = page_sum(guest), size;
    if (kept[page] && sums[page] == sum) { maps[page].code = kept[page]; return; }
    size = build(page, 0);
    if (!size) size = build(page, 1);
    if (!size) size = build(page, 2);
    if (next_block + (filled + size + PAGE - 1) / PAGE > (CODE_END >> 12 & 0xFFF)) {        /* full: all of it goes */
        next_block = CODE_START >> 12 & 0xFFF;
        for (u32 p = 0; p < PAGES; p++) maps[p].code = 0, kept[p] = 0;
    }
    maps[page].code = kept[page] = (const u16 *)(0x08000000 + next_block * PAGE + filled);
    sums[page] = sum;
    size += filled;
    for (u32 done = 0; done < size; done += PAGE) {
        put_page(next_block, scratch + done / 4);
        filled = size - done;
        if (filled < PAGE) { if (done) copy_words(scratch, scratch + done / 4, filled / 4); }
        else next_block++, filled = 0;
    }
}

/* fence.i: a page that may have changed is looked at again before its code runs. */
void host_code_changed(struct Cpu *c) {
    for (u32 p = 0; p < PAGES; p++) if (maybe_changed[p]) maps[p].code = 0;
    changed_reset();
}

/* The guest instruction whose translation is before `at`. */
u32 guest_pc(u32 at) {
    u32 page = 0, best = 0;
    for (u32 p = 0; p < PAGES; p++) {
        u32 t = (u32)kept[p];
        if (t && t < at && t > best) best = t, page = p;
    }
    const u16 *table = (const u16 *)best;
    u32 offset = (at - best) / 4 - 1, low = 0, high = 1023;
    while (low < high) {
        u32 middle = (low + high + 1) >> 1;
        if (table[middle] <= offset) low = middle;
        else high = middle - 1;
    }
    return RAM_BASE + page * PAGE + low * 4;
}
