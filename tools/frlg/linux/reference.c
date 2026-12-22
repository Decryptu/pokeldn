/* The same machine on a computer, to try an image and count what it runs: reference IMAGE [-n INSNS] [-k KEYS] [-p].
 * KEYS go in one at a time once the console asks and waits. -p prints a profile to stderr. The clock is counted from the
 * instructions run, RATE a second. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../../../asm/rom/linux/rv.h"

static u8 ram[RAM_SIZE];
static u64 insns, idle, RATE = 1500000;
static const char *keys = "";
static struct Cpu cpu;
static u32 fences, copied;
static u8 page_written[RAM_SIZE / PAGE];
#define IN(at, n) ((at) - RAM_BASE <= RAM_SIZE - (n))
u32 rd32(u32 at) { u32 v; memcpy(&v, ram + at - RAM_BASE, 4); return v; }
u32 rd16(u32 at) { u16 v; memcpy(&v, ram + at - RAM_BASE, 2); return v; }
u32 rd8(u32 at) { return ram[at - RAM_BASE]; }
static void touch(u32 at) { page_written[(at - RAM_BASE) / PAGE] = 1; }
void wr32(u32 at, u32 v) { touch(at); memcpy(ram + at - RAM_BASE, &v, 4); }
void wr16(u32 at, u32 v) { touch(at); u16 h = v; memcpy(ram + at - RAM_BASE, &h, 2); }
void wr8(u32 at, u32 v) { touch(at); ram[at - RAM_BASE] = v; }
u64 host_time(void) { return (insns + idle) * 262144 / RATE; }
void host_print(struct Cpu *c, u32 at, u32 n) { if (IN(at, n)) fwrite(ram + at - RAM_BASE, 1, n, stdout), fflush(stdout); }
int host_key(void) { return *keys && cpu.waiting != 2 ? (cpu.waiting = 2, (u8)*keys++) : -1; }
void host_power(struct Cpu *c, u32 how) { fprintf(stderr, "\n[power %u after %llu instructions]\n", how, insns); exit(0); }
void host_code_changed(struct Cpu *c) { fences++; }
void host_copy(u32 to, u32 from, u32 n) { if (IN(to, n) && IN(from, n)) memcpy(ram + to - RAM_BASE, ram + from - RAM_BASE, n), copied += n; }
void host_fill(u32 to, u32 b, u32 n) { if (IN(to, n)) memset(ram + to - RAM_BASE, b, n), copied += n; }

int main(int argc, char **argv) {
    u64 most = 2000000000;
    int profile = 0;
    static u64 rare[4096][8], op[128][8], reg[32], hot[RAM_SIZE / 4];
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "-n")) most = strtoull(argv[++i], 0, 0);
        else if (!strcmp(argv[i], "-k")) keys = argv[++i];
        else if (!strcmp(argv[i], "-p")) profile = 1;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) return 1;
    memset(ram, 0xA5, sizeof ram);                  /* nothing may count on zeros */
    size_t size = fread(ram, 1, sizeof ram, f);
    fclose(f);
    rv_reset(&cpu);
    u64 quiet = 0;
    while (insns < most) {
        if (cpu.alarm_on && (s32)((u32)host_time() - cpu.alarm) >= 0) cpu.alarm_on = 0, cpu.mip |= MIP_TIMER, rv_attention(&cpu);
        if (cpu.attention) cpu.waiting = 0, rv_interrupt(&cpu);
        if (cpu.waiting) {
            static u64 said;
            if (said != insns && insns - said > 100000) fprintf(stderr, "[waits after %llu instructions]", insns);
            said = insns;
            if (*keys && ++quiet > 40000) { quiet = 0; cpu.waiting = 0; cpu.mip |= MIP_KEY; rv_attention(&cpu); continue; }
            if (!*keys && ++quiet > 3000000) break; /* idle for good */
            idle += 64;
            if (cpu.mip & cpu.mie) cpu.waiting = 0;
            continue;
        }
        if (profile) hot[(cpu.pc - RAM_BASE) / 4 % (RAM_SIZE / 4)]++;
        rv_step(&cpu);
        insns++;
        if (profile) {
            u32 i = cpu.insn;
            op[i & 127][i >> 12 & 7]++;
            if ((i & 0x7F) == 0x73 || (i & 0x7F) == 0x2F) rare[(i & 0x7F) == 0x73 ? i >> 20 : i >> 27][i >> 12 & 7]++;
            if ((i & 0x7F) != 0x37 && (i & 0x7F) != 0x17 && (i & 0x7F) != 0x6F) reg[i >> 15 & 31]++;
            if ((i & 0x7F) == 0x33 || (i & 0x7F) == 0x63 || (i & 0x7F) == 0x23) reg[i >> 20 & 31]++;
            if ((i & 0x7F) != 0x63 && (i & 0x7F) != 0x23) reg[i >> 7 & 31]++;
        }
    }
    int pages = 0;
    for (u32 i = 0; i < RAM_SIZE / PAGE; i++) pages += page_written[i];
    fprintf(stderr, "\n[image %zu bytes, %llu instructions, %u fence.i, %d pages written, pc %08x, cause %x tval %x]\n", size, insns, fences, pages,
            cpu.pc, cpu.mcause, cpu.mtval);
    if (profile) {
        for (int i = 0; i < 128; i++) for (int j = 0; j < 8; j++) if (op[i][j] * 200 > insns) fprintf(stderr, "op %02x.%d %5.2f%%\n", i, j, 100. * op[i][j] / insns);
        for (int i = 0; i < 4096; i++) for (int j = 0; j < 8; j++) if (rare[i][j] * 2000 > insns) fprintf(stderr, "%s %x.%d %.2f%%\n", i < 32 ? "amo" : "csr", i, j, 100. * rare[i][j] / insns);
        for (int i = 0; i < 32; i++) fprintf(stderr, "x%d %.1f%s", i, 100. * reg[i] / insns, i % 8 == 7 ? "\n" : "  ");
        int code = 0;
        for (u32 p = 0; p < RAM_SIZE / PAGE; p++) { int any = 0; for (int j = 0; j < 1024; j++) any |= hot[p * 1024 + j] != 0; code += any; }
        fprintf(stderr, "%d pages of code run\n", code);
        for (int n = 0; n < 40; n++) {
            u32 best = 0;
            u64 sum = 0;
            for (u32 i = 0; i < RAM_SIZE / 4; i++) if (hot[i] > hot[best]) best = i;
            for (u32 i = best & ~15u; i < (best & ~15u) + 16; i++) sum += hot[i], hot[i] = 0;
            fprintf(stderr, "%08x %5.2f%%\n", RAM_BASE + (best & ~15u) * 4, 100. * sum / insns);
        }
    }
    return 0;
}
