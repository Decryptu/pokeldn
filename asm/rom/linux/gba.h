#ifndef GBA_H
#define GBA_H
#define REG16(a) (*(volatile u16 *)(0x04000000 + (a)))
#define REG32(a) (*(volatile u32 *)(0x04000000 + (a)))
#define IRQ_OFF() (REG16(0x208) = 0)
#define IRQ_ON() (REG16(0x208) = 1)
#include "rv.h"

#define EWRAM __attribute__((section(".ewram")))
#define IWRAM __attribute__((section(".iwbss")))

/* The 16 MiB ROM copy, all of it ours once this runs. */
#define CODE_START 0x08000000u          /* translated code */
#define CODE_END 0x08800000u
#define HOME 0x08A00000u                /* guest RAM, RAM_SIZE */

/* What core.s reads: MAPS. */
struct Map { u32 data; const u16 *code; };
#define maps ((struct Map *)0x03000000)
#define PAGES (RAM_SIZE / PAGE)

extern struct Cpu cpu;

/* core.s */
void run(void) __attribute__((noreturn));
void copy_words(void *to, const void *from, u32 words);
u32 page_sum(const void *at);
void put_page(u32 block, const void *from);
void halt(void);
void h_lb(void), h_lbu(void), h_lh(void), h_lhu(void), h_lw(void), h_sb(void), h_sh(void), h_sw(void), h_jal(void), h_call(void),
    h_jump(void), h_step(void), h_loop(void), h_csrrci_mstatus(void), h_group_read(void), h_group_write(void), h_lw_r3(void);

/* memory.c */
void memory_init(void);
void page_in(u32 page);
static inline const u8 *readable(u32 at) { return (const u8 *)(maps[(at - RAM_BASE) >> 12].data + at); }
u8 *writable(u32 at);

/* translate.c */
void translate_init(void);
void translate(u32 page);
u32 guest_pc(u32 host);

/* console.c, Thumb from ROM */
void console_init(void);
void console_put(const u8 *text, u32 size);
int console_frame(void);                /* in the V-blank interrupt; 1: a key came */
void console_message(const char *text);
int key_get(void);
#endif
