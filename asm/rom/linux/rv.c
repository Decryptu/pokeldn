/* One RISC-V instruction at a time [rv.h]. The console's translator sends here what it does not translate. */
#include "rv.h"

#ifndef COLD
#define COLD
#endif

/* By how often the kernel and BusyBox use them [reference.c -p]. */
const u8 rv_slot[32] = {
    31, 9, 4, 10, 11, 12, 13, 14, 3, 6, 2, 7, 8, 5, 1, 0,
    15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30};

COLD void rv_reset(struct Cpu *c) {
    u32 *w = (u32 *)c;
    for (u32 i = 0; i < sizeof *c / 4; i++) w[i] = 0;
    c->pc = RAM_BASE;
    c->reserved = 1;
}

/* Every change of mip, mie, mstatus.MIE or the mode comes through here. */
void rv_attention(struct Cpu *c) {
    IRQ_OFF();
    c->attention = (c->user || (c->mstatus & MSTATUS_MIE)) && (c->mip & c->mie);
    IRQ_ON();
}

static void trap(struct Cpu *c, u32 cause, u32 value) {
    c->mepc = c->pc;
    c->mcause = cause;
    c->mtval = value;
    c->mstatus = (c->mstatus & ~(MSTATUS_MIE | MSTATUS_MPIE | MSTATUS_MPP)) | (c->mstatus & MSTATUS_MIE ? MSTATUS_MPIE : 0)
                 | (c->user ? 0 : MSTATUS_MPP);
    c->user = 0;
    c->pc = c->mtvec & ~3u;
    rv_attention(c);
}

void rv_interrupt(struct Cpu *c) {
    u32 due = c->mip & c->mie;
    if ((c->user || (c->mstatus & MSTATUS_MIE)) && due) {
        u32 which = due & MIP_KEY ? 11 : 7;
        if (which == 11) { IRQ_OFF(); c->mip &= ~MIP_KEY; IRQ_ON(); }
        trap(c, 0x80000000u | which, 0);
    }
    rv_attention(c);
}

COLD static int csr_read(struct Cpu *c, u32 n, u32 *v) {
    switch (n) {
    case 0x300: *v = c->mstatus; break;
    case 0x304: *v = c->mie; break;
    case 0x305: *v = c->mtvec; break;
    case 0x340: *v = c->mscratch; break;
    case 0x341: *v = c->mepc; break;
    case 0x342: *v = c->mcause; break;
    case 0x343: *v = c->mtval; break;
    case 0x344: *v = c->mip; break;
    case 0x301: *v = 0x40001101; break;             /* RV32IMA */
    case 0x7C3: *v = (u32)host_key(); break;
    case 0x7C1: *v = c->text; break;
    case 0xC00: case 0xC01: *v = (u32)host_time(); break;
    case 0xC80: case 0xC81: *v = (u32)(host_time() >> 32); break;
    case 0xF11: case 0xF12: case 0xF13: case 0xF14: case 0x7C0: case 0x7C2: case 0x7C4: *v = 0; break;
    default: return 0;
    }
    return 1;
}

COLD static int csr_write(struct Cpu *c, u32 n, u32 v) {
    switch (n) {
    case 0x300: c->mstatus = v & (MSTATUS_MIE | MSTATUS_MPIE | MSTATUS_MPP); break;
    case 0x304: c->mie = v; break;
    case 0x305: c->mtvec = v; break;
    case 0x340: c->mscratch = v; break;
    case 0x341: c->mepc = v & ~3u; break;
    case 0x342: c->mcause = v; break;
    case 0x343: c->mtval = v; break;
    case 0x344: break;
    case 0x7C0:
        IRQ_OFF();
        c->alarm = (u32)host_time() + v;
        c->mip &= ~MIP_TIMER;
        c->alarm_on = 1;
        IRQ_ON();
        break;
    case 0x7C1: c->text = v; break;
    case 0x7C2: host_print(c, c->text, v); break;
    case 0x7C3: break;
    case 0x7C4: host_power(c, v); break;
    default: return 0;
    }
    return 1;
}

COLD static void system(struct Cpu *c, u32 i, u32 a) {
    u32 f = i >> 12 & 7, n = i >> 20, rd = i >> 7 & 31, old = 0;
    if (f == 0) {
        if (n == 0) { trap(c, c->user ? 8 : 11, 0); return; }
        if (n == 1) { trap(c, 3, c->pc); return; }
        if (n == 0x302 && !c->user) {               /* mret */
            c->user = !(c->mstatus & MSTATUS_MPP);
            c->mstatus = (c->mstatus & ~(MSTATUS_MIE | MSTATUS_MPP)) | (c->mstatus & MSTATUS_MPIE ? MSTATUS_MIE : 0)
                         | MSTATUS_MPIE;
            c->pc = c->mepc;
            rv_attention(c);
            return;
        }
        if (n == 0x105) {                           /* wfi */
            c->waiting = !(c->mip & c->mie);
            c->pc += 4;
            return;
        }
        trap(c, 2, i);
        return;
    }
    if (n >= 0x300 && n < 0x800 && c->user) { trap(c, 2, i); return; }
    if (n == 0x800 && f == 1) {                     /* ours: x10 to, x11 from, x12 size, copied by the console itself */
        host_copy(X(c, 10), X(c, 11), X(c, 12));
        c->pc += 4;
        return;
    }
    if (n == 0x801 && f == 1) {                     /* ours: x10 to, x11 the byte, x12 size */
        host_fill(X(c, 10), X(c, 11), X(c, 12));
        c->pc += 4;
        return;
    }
    u32 v = f & 4 ? i >> 15 & 31 : a, writes = (f & 3) == 1 || (i >> 15 & 31);
    if (!((f & 3) == 1 && !rd) && !csr_read(c, n, &old)) { trap(c, 2, i); return; }
    if (writes) {
        if ((f & 3) == 2) v = old | v;
        if ((f & 3) == 3) v = old & ~v;
        if (!csr_write(c, n, v)) { trap(c, 2, i); return; }
    }
    if (rd) X(c, rd) = old;
    c->pc += 4;
    rv_attention(c);
}

static u32 divide(u32 a, u32 b, u32 *rest) {
    u32 q = 0, r = 0;
    if (!(a >> 16)) {
        if (a < b) { *rest = a; return 0; }
        for (int i = 15; i >= 0; i--) { r = r << 1 | (a >> i & 1); q <<= 1; if (r >= b) r -= b, q |= 1; }
    } else
        for (int i = 31; i >= 0; i--) {
            u32 top = r >> 31;
            r = r << 1 | (a >> i & 1);
            q <<= 1;
            if (top || r >= b) r -= b, q |= 1;
        }
    *rest = r;
    return q;
}

static u32 muldiv(u32 f, u32 a, u32 b) {
    u32 r, q, na, nb;
    switch (f) {
    case 0: return a * b;
    case 1: return (u32)((s64)(s32)a * (s32)b >> 32);
    case 2: return (u32)((s64)(s32)a * (s64)(u64)b >> 32);
    case 3: return (u32)((u64)a * b >> 32);
    case 5: return b ? divide(a, b, &r) : 0xFFFFFFFFu;
    case 7: if (!b) return a; divide(a, b, &r); return r;
    }
    if (!b) return f == 4 ? 0xFFFFFFFFu : a;
    na = a >> 31, nb = b >> 31;
    q = divide(na ? -a : a, nb ? -b : b, &r);
    return f == 4 ? (na != nb ? -q : q) : (na ? -r : r);
}

static u32 alu(u32 f, u32 a, u32 b, u32 alt) {
    switch (f) {
    case 0: return alt ? a - b : a + b;
    case 1: return a << (b & 31);
    case 2: return (s32)a < (s32)b;
    case 3: return a < b;
    case 4: return a ^ b;
    case 5: return alt ? (u32)((s32)a >> (b & 31)) : a >> (b & 31);
    case 6: return a | b;
    }
    return a & b;
}

static int outside(u32 at, u32 size) { return at - RAM_BASE > RAM_SIZE - size; }

void rv_step(struct Cpu *c) {
    u32 pc = c->pc, i, a, b, rd, f, v = 0, at;
    if (pc - RAM_BASE >= RAM_SIZE || (pc & 3)) { trap(c, pc & 3 ? 0 : 1, pc); return; }
    c->insn = i = rd32(pc);
    rd = i >> 7 & 31;
    f = i >> 12 & 7;
    a = X(c, i >> 15 & 31);
    b = X(c, i >> 20 & 31);
    switch (i & 0x7F) {
    case 0x37: v = i & 0xFFFFF000; break;
    case 0x17: v = pc + (i & 0xFFFFF000); break;
    case 0x6F:
        v = pc + 4;
        c->pc = pc + ((u32)((s32)i >> 11) & 0xFFF00000) + (i & 0xFF000) + (i >> 9 & 0x800) + (i >> 20 & 0x7FE);
        goto jumped;
    case 0x67:
        v = pc + 4;
        c->pc = (a + ((s32)i >> 20)) & ~1u;
        goto jumped;
    case 0x63:
        switch (f) {
        case 0: v = a == b; break;
        case 1: v = a != b; break;
        case 4: v = (s32)a < (s32)b; break;
        case 5: v = (s32)a >= (s32)b; break;
        case 6: v = a < b; break;
        case 7: v = a >= b; break;
        default: trap(c, 2, i); return;
        }
        c->pc = v ? pc + ((u32)((s32)i >> 19) & 0xFFFFF000) + (i << 4 & 0x800) + (i >> 20 & 0x7E0) + (i >> 7 & 0x1E) : pc + 4;
        return;
    case 0x03:
        at = a + ((s32)i >> 20);
        if (outside(at, 1u << (f & 3))) { trap(c, 5, at); return; }
        if (at & (1u << (f & 3)) - 1) {             /* in bytes */
            v = rd8(at) | rd8(at + 1) << 8;
            if (f == 2) v |= rd8(at + 2) << 16 | rd8(at + 3) << 24;
            if (f == 1) v = (u32)(s32)(short)v;
        } else switch (f) {
        case 0: v = (u32)(s32)(signed char)rd8(at); break;
        case 1: v = (u32)(s32)(short)rd16(at); break;
        case 2: v = rd32(at); break;
        case 4: v = rd8(at); break;
        case 5: v = rd16(at); break;
        default: trap(c, 2, i); return;
        }
        break;
    case 0x23:
        at = a + (((s32)i >> 25) * 32 + (s32)rd);
        if (outside(at, 1u << (f & 3))) { trap(c, 7, at); return; }
        if (at & (1u << (f & 3)) - 1)
            for (v = 0; v < 1u << f; v++) wr8(at + v, b >> v * 8);
        else switch (f) {
        case 0: wr8(at, b); break;
        case 1: wr16(at, b); break;
        case 2: wr32(at, b); break;
        default: trap(c, 2, i); return;
        }
        c->pc = pc + 4;
        return;
    case 0x13: v = alu(f, a, (u32)((s32)i >> 20), f == 5 && (i >> 30 & 1)); break;
    case 0x33: v = i >> 25 == 1 ? muldiv(f, a, b) : alu(f, a, b, i >> 30 & 1); break;
    case 0x0F:
        if (f == 1) host_code_changed(c);
        c->pc = pc + 4;
        return;
    case 0x73: system(c, i, a); return;
    case 0x2F:
        if (f != 2) { trap(c, 2, i); return; }
        if (outside(a, 4)) { trap(c, 7, a); return; }
        if (a & 3) { trap(c, 6, a); return; }
        v = rd32(a);
        switch (i >> 27) {
        case 0x02: c->reserved = a; break;
        case 0x03:
            v = c->reserved != a;
            c->reserved = 1;
            if (!v) wr32(a, b);
            break;
        case 0x00: wr32(a, v + b); break;
        case 0x01: wr32(a, b); break;
        case 0x04: wr32(a, v ^ b); break;
        case 0x08: wr32(a, v | b); break;
        case 0x0C: wr32(a, v & b); break;
        case 0x10: wr32(a, (s32)v < (s32)b ? v : b); break;
        case 0x14: wr32(a, (s32)v > (s32)b ? v : b); break;
        case 0x18: wr32(a, v < b ? v : b); break;
        case 0x1C: wr32(a, v > b ? v : b); break;
        default: trap(c, 2, i); return;
        }
        break;
    default: trap(c, 2, i); return;
    }
    if (rd) X(c, rd) = v;
    c->pc = pc + 4;
    return;
jumped:
    if (rd) X(c, rd) = v;
}
