@ Copies a program kept in unused ROM over the start of the ROM copy and restarts the console into it.
@ Mom's script calls it in the field [pokeldn/frlg/gift/doom_transfer.py]; it runs from ROM and does
@ not return. The game itself is back when the application is closed and opened again.
@ 0x00 b start, 0x04 "DOOM" (the script's guard), 0x08 first stored block, 0x0C block count.

    .arm
    .text
    .global _start
_start:
    b       start
    .ascii  "DOOM"
first:
    .word   0
count:
    .word   0
start:
    mov     r0, #0x04000000
    mov     r2, #0
    add     r1, r0, #0x200
    strh    r2, [r1, #8]                    @ REG_IME
    strh    r2, [r0, #0xBA]                 @ DMA0CNT_H .. DMA3CNT_H
    strh    r2, [r0, #0xC6]
    strh    r2, [r0, #0xD2]
    strh    r2, [r0, #0xDE]
    strh    r2, [r0, #0x84]                 @ REG_SOUNDCNT_X: sound off
    mov     r1, #0x80
    strh    r1, [r0]                        @ REG_DISPCNT: forced blank
    ldr     r4, first
    ldr     r5, count
    mov     r6, #0
1:  ldr     r0, fold
    add     r0, r0, r6
    add     r1, r4, r6
    mov     r1, r1, lsl #12
    add     r1, r1, #0x08000000
    adr     r3, write_sector + 1            @ 4 KB from r1 into ROM copy block r6
    mov     lr, pc
    bx      r3
    add     r6, r6, #1
    cmp     r6, r5
    blo     1b
    mov     r0, #0xDD                       @ all but IWRAM (the stack) and the serial registers, as
    adr     r3, ram_reset + 1               @ DoSoftReset leaves them [main.c]
    mov     lr, pc
    bx      r3
    ldr     r0, reset_flag                  @ 0: SoftReset returns to 0x08000000 [GBATEK]
    mov     r1, #0
    strb    r1, [r0]
    adr     r3, soft_reset + 1
    bx      r3

    .thumb
    .align  1
write_sector:                               @ the syscalls are measured from Thumb [docs/frlg_rom.md]
    swi     0x48
    bx      lr
ram_reset:
    swi     0x01
    bx      lr
soft_reset:
    swi     0x00
    b       .
    .arm
    .align  2
fold:
    .word   0xFA000
reset_flag:
    .word   0x03007FFA
