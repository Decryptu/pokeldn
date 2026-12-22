/* Process 1, without a C library: mounts /proc, gives the console a shell, and another when it ends; and
 * stops or restarts the machine when poweroff, halt or reboot tell it to. */
#include <asm/unistd.h>

static long sys(long n, long a, long b, long c, long d, long e) {
    register long a0 __asm__("a0") = a, a1 __asm__("a1") = b, a2 __asm__("a2") = c, a3 __asm__("a3") = d, a4 __asm__("a4") = e;
    register long a7 __asm__("a7") = n;
    __asm__ volatile("ecall" : "+r"(a0) : "r"(a1), "r"(a2), "r"(a3), "r"(a4), "r"(a7) : "memory");
    return a0;
}
void *memcpy(void *to, const void *from, unsigned long size) {
    for (unsigned long i = 0; i < size; i++) ((volatile char *)to)[i] = ((const char *)from)[i];
    return to;
}
#define S(p) ((long)(p))
#define VFORK_VM 0x4111                 /* CLONE_VFORK | CLONE_VM | SIGCHLD */
#define TIOCSCTTY 0x540E

int ended[32];                          /* not static: elf2flt wants a GOT */
char stack[1024] __attribute__((aligned(16)));

static void child(void) {
    char *arguments[] = {"-sh", 0};
    char *environment[] = {"HOME=/root", "PATH=/bin", "TERM=linux", "USER=red", "PS1=\\[\\e[91m\\]red\\[\\e[0m\\]:\\w$ ", "ENV=/etc/profile", 0};
    sys(__NR_setsid, 0, 0, 0, 0, 0);
    long tty = sys(__NR_openat, -100, S("/dev/hvc0"), 2, 0, 0);
    sys(__NR_ioctl, tty, TIOCSCTTY, 1, 0, 0);
    for (int i = 0; i < 3; i++) if (i != tty) sys(__NR_dup3, tty, i, 0, 0, 0);
    if (tty > 2) sys(__NR_close, tty, 0, 0, 0, 0);
    sys(__NR_execve, S("/bin/sh"), S(arguments), S(environment), 0, 0);
    sys(__NR_exit, 127, 0, 0, 0, 0);
}
/* clone with a stack of its own: the parent sleeps until the child runs the shell. */
long spawn(long flags, char *top, void (*run)(void));
__asm__(".text\n.globl spawn\nspawn:\n mv t0, a2\n li a2, 0\n li a3, 0\n li a4, 0\n li a7, 220\n ecall\n bnez a0, 1f\n jr t0\n1: ret\n");

struct action { void (*run)(int); unsigned long flags, mask[2]; };

static void stop(int signal) {          /* BusyBox: SIGUSR1 halt, SIGUSR2 poweroff, SIGTERM reboot */
    sys(__NR_reboot, 0xFEE1DEAD, 672274793, signal == 15 ? 0x01234567 : 0x4321FEDC, 0, 0);
}

void _start(void) {
    struct action action = {stop, 0, {0, 0}};
    sys(__NR_rt_sigaction, 10, S(&action), 0, 8, 0);
    sys(__NR_rt_sigaction, 12, S(&action), 0, 8, 0);
    sys(__NR_rt_sigaction, 15, S(&action), 0, 8, 0);
    sys(__NR_mount, S("proc"), S("/proc"), S("proc"), 0, 0);
    sys(__NR_chdir, S("/root"), 0, 0, 0, 0);
    for (;;) {
        long pid = spawn(VFORK_VM, stack + sizeof stack, child);
        do sys(__NR_waitid, 0, 0, S(ended), 4, 0); while (ended[3] != pid);    /* si_pid */
    }
}
