/* The machine Linux runs on: one RV32IMA hart, machine and user mode, no MMU, RAM at 0x80000000. Its devices are CSRs
 * [tools/frlg/linux/timer-gba.c, hvc_gba.c]. Used by the console program and by the reference on a computer. */
#ifndef RV_H
#define RV_H
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef int s32;
typedef unsigned long long u64;
typedef long long s64;

#define RAM_BASE 0x80000000u
#define RAM_SIZE 0x00600000u            /* gba.dts says it too */
#define PAGE 4096u

#define MIP_TIMER 0x80u                 /* interrupt 7 */
#define MIP_KEY 0x800u                  /* interrupt 11 */
#define MSTATUS_MIE 8u
#define MSTATUS_MPIE 0x80u
#define MSTATUS_MPP 0x1800u

/* Registers are kept in the order of rv_slot: the first PINNED ones live in r3 to r12 while translated code runs. */
#define PINNED 10
extern const u8 rv_slot[32];
#define X(c, n) (c)->x[rv_slot[n]]

struct Cpu {
    u32 x[32];                          /* by slot; x0, the last one, stays 0 */
    u32 pc;
    u32 attention;                      /* not 0: an interrupt is to be taken; the translated code looks at it */
    u32 call[16];                       /* core.s's routines, for the translated code */
    u32 save[6];
    u32 mstatus, mie;
    volatile u32 mip;
    u32 mtvec, mscratch, mepc, mcause, mtval;
    u32 user;                           /* 1 in user mode */
    u32 reserved;                       /* lr.w's address, or 1 */
    volatile u32 alarm_on;
    u32 alarm;                          /* the low word of the time the timer interrupt comes at */
    u32 text;                           /* CSR 0x7C1 */
    u32 waiting;                        /* in wfi */
    u32 insn;                           /* the last one fetched here */
    u32 fast[20];                       /* more of core.s: h_lw_r3 to h_lw_r12, h_sw_r3 to h_sw_r12 */
};

/* What each side provides. */
u32 rd32(u32 at), rd16(u32 at), rd8(u32 at);
void wr32(u32 at, u32 v), wr16(u32 at, u32 v), wr8(u32 at, u32 v);
u64 host_time(void);
void host_print(struct Cpu *c, u32 at, u32 size);
int host_key(void);
void host_power(struct Cpu *c, u32 how);
void host_code_changed(struct Cpu *c);  /* fence.i */
void host_copy(u32 to, u32 from, u32 size);
void host_fill(u32 to, u32 byte, u32 size);

#ifndef IRQ_OFF                         /* the console's V-blank changes mip and attention too */
#define IRQ_OFF()
#define IRQ_ON()
#endif

void rv_reset(struct Cpu *c);
void rv_step(struct Cpu *c);            /* one instruction at pc */
void rv_interrupt(struct Cpu *c);       /* takes an interrupt if one is due; sets attention */
void rv_attention(struct Cpu *c);
#endif
