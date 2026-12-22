/* fetch: a Poke Ball and what the machine is, without a C library: the shell would read /proc a byte per system call. */
#include <asm/unistd.h>
#include <linux/sysinfo.h>
#include <linux/utsname.h>

static long sys(long n, long a, long b, long c) {
    register long a0 __asm__("a0") = a, a1 __asm__("a1") = b, a2 __asm__("a2") = c, a7 __asm__("a7") = n;
    __asm__ volatile("ecall" : "+r"(a0) : "r"(a1), "r"(a2), "r"(a7) : "memory");
    return a0;
}

#define R "\033[91m"
#define W "\033[97m"
#define K "\033[90m"
#define N "\033[0m"
/* \1 release, \2 memory used, \3 all of it, \4 seconds since the start */
const char picture[] = "\n"
    R "     ▄▄▄▄▄▄     " R "red" N "@" R "pallet-town" N "\n"
    R "   ▄████████▄   " W "OS" N "     Linux \1\n"
    R "  ███" K "▄▄██▄▄" R "███  " W "Host" N "   FireRed/LeafGreen\n"
    K "  ▀▀▀▀" W "█  █" K "▀▀▀▀  " W "CPU" N "    RV32IMA on an ARM7TDMI\n"
    W "  ███▄▄" K "▀▀" W "▄▄███  " W "Shell" N "  hush, from BusyBox\n"
    W "   ▀████████▀   " W "Memory" N " \2 of \3 KiB\n"
    W "     ▀▀▀▀▀▀     " W "Up" N "     \4 seconds\n\n";

struct sysinfo info;                    /* not static: elf2flt wants a GOT */
struct new_utsname name;
char out[1024];

static char *decimal(char *to, unsigned long v) {
    char digits[12];
    int n = 0;
    do digits[n++] = (char)('0' + v % 10); while (v /= 10);
    while (n) *to++ = digits[--n];
    return to;
}

void _start(void) {
    char *to = out;
    sys(__NR_sysinfo, (long)&info, 0, 0);
    sys(__NR_uname, (long)&name, 0, 0);
    for (const char *p = picture; *p; p++) {
        if (*p == 1) for (const char *q = name.release; *q;) *to++ = *q++;
        else if (*p == 2) to = decimal(to, (info.totalram - info.freeram - info.bufferram) * info.mem_unit >> 10);
        else if (*p == 3) to = decimal(to, info.totalram * info.mem_unit >> 10);
        else if (*p == 4) to = decimal(to, (unsigned long)info.uptime);
        else *to++ = *p;
    }
    sys(__NR_write, 1, (long)out, to - out);
    sys(__NR_exit, 0, 0, 0);
}
