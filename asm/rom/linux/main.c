/* Linux on the Game Boy Advance: start, time, interrupts, waiting [docs/frlg_gift.md, Linux]. */
#include "gba.h"

struct Cpu cpu IWRAM;
static volatile u32 wraps, last;        /* of the 32-bit clock, 262144 Hz */
static u32 power;
extern u32 scratch[];
extern const u32 _start[];

static u32 clock_now(void) {
    u32 high, low;
    do high = REG16(0x10C), low = REG16(0x108); while (high != REG16(0x10C));
    return high << 16 | low;
}

u64 host_time(void) {
    IRQ_OFF();
    u32 low = clock_now(), top = wraps + (low < last);  /* it may have wrapped since the last V-blank */
    IRQ_ON();
    return (u64)top << 32 | low;
}

/* In the interrupt of each V-blank. */
void vblank(void) {
    u32 low = clock_now();
    if (low < last) wraps++;
    last = low;
    if (cpu.alarm_on && (s32)(low - cpu.alarm) >= 0) cpu.alarm_on = 0, cpu.mip |= MIP_TIMER;
    if (console_frame()) cpu.mip |= MIP_KEY;
    if ((cpu.user || (cpu.mstatus & MSTATUS_MIE)) && (cpu.mip & cpu.mie)) cpu.attention = 1;
}

int host_key(void) { return key_get(); }

void host_print(struct Cpu *c, u32 at, u32 size) {
    while (size) {
        u32 n = PAGE - (at & (PAGE - 1));
        if (n > size) n = size;
        if (at - RAM_BASE >= RAM_SIZE) return;
        console_put(readable(at), n);
        at += n, size -= n;
    }
}

/* The stored kernel has the targets of its calls absolute, for the compressor [tools/frlg/linux.py]. */
static void load(void) {
    console_message("Loading Linux...\r\n");
    const u32 *image = (const u32 *)_start[2];
    u32 words = _start[3] / 4, pc = 0;
    memory_init();
    for (u32 block = 0; block * (PAGE / 4) < words; block++) {
        for (u32 k = 0; k < PAGE / 4; k++, pc += 4) {
            u32 i = *image++;
            if ((i & 0xFFF) == 0xEF) {              /* jal ra: its 20 bits are target / 2 */
                u32 d = ((i >> 12) << 1) - pc;
                i = 0xEF | (d & 0xFF000) | (d >> 11 & 1) << 20 | (d >> 1 & 0x3FF) << 21 | (d >> 20 & 1) << 31;
            }
            scratch[k] = i;
        }
        put_page((HOME >> 12 & 0xFFF) + block, scratch);
    }
    IRQ_OFF();
    rv_reset(&cpu);
    translate_init();
    IRQ_ON();
}

void host_power(struct Cpu *c, u32 how) { power = how; }

/* The instruction at pc, by rv_step. 1: the next one follows it in the translated code too. */
u32 rv_slow(struct Cpu *c) {
    u32 pc = c->pc;
    rv_step(c);
    if (c->waiting) {
        while (!(c->mip & c->mie)) halt();
        c->waiting = 0;
        rv_attention(c);
    }
    if (power) {
        if (power == 1) {
            console_message("\r\n\033[93mLinux is off.\033[0m Close the game to\r\ngo back to Kanto, or press START to\r\nboot again.\r\n");
            while (REG16(0x130) & 8) halt();
        }
        power = 0;
        console_init();
        load();
        run();
    }
    if (c->attention) rv_interrupt(c);
    return c->pc == pc + 4 && (c->insn & 0x7F) != 0x0F;
}

int main(void) {
    REG16(0x10A) = 0, REG16(0x10E) = 0;
    REG16(0x108) = 0, REG16(0x10C) = 0;
    REG16(0x10E) = 0x84;                            /* timer 3 counts timer 2's overflows */
    REG16(0x10A) = 0x81;                            /* timer 2 at 16.78 MHz / 64 */
    REG16(0x204) = 0x4317;                          /* the cartridge at its fastest, and prefetch */
    console_init();
    memory_init();
    REG16(0x4) = 8;                                 /* V-blank interrupts */
    REG16(0x202) = 0xFFFF;
    REG16(0x200) = 1;
    IRQ_ON();
    load();
    run();
}
