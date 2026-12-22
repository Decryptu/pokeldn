@ Entry, interrupt, and the routines translated code calls [translate.c]. All ARM; what follows .iwram runs from IWRAM.
@ While translated code runs: r3 to r12 hold the guest registers of slots 0 to 9 [rv.h], sp is &cpu, r0 to r2 and lr are
@ free. Guest page n has two words at MAPS + 8 * n: what to add to a guest address in it to read it, and its translated
@ code or 0. A page in EWRAM can be written; one in ROM is brought to EWRAM first.

    .equ MAPS, 0x03000000
    .equ RAM_SIZE, 0x00600000
    .equ PC, 128
    .equ ATTENTION, 132
    .equ SAVE, 200
    .equ RA, 9                          @ the host register of ra

    .section .header, "ax"
    .arm
    .global _start
_start:
    b       begin
    .ascii  "LINX"                      @ Mom's script looks for it
    .word   __image                     @ where the kernel is stored
    .word   0                           @ its size, filled in by tools/frlg/linux.py
begin:
    mov     r0, #0x04000000
    mov     r2, #0
    add     r1, r0, #0x200
    strh    r2, [r1, #8]                @ REG_IME
    strh    r2, [r0, #0xBA]             @ the four DMAs
    strh    r2, [r0, #0xC6]
    strh    r2, [r0, #0xD2]
    strh    r2, [r0, #0xDE]
    strh    r2, [r0, #0x84]             @ sound off
    mov     r2, #0x80
    strh    r2, [r0]                    @ forced blank
    msr     cpsr_c, #0xD2               @ interrupt mode, its stack
    ldr     sp, =0x03007FA0
    msr     cpsr_c, #0x1F               @ system mode, interrupts on
    ldr     sp, =__stack
    ldr     r0, =MAPS                   @ clear IWRAM to the stack, then EWRAM
    ldr     r1, =__stack - 0x400
    bl      clear
    mov     r0, #0x02000000
    add     r1, r0, #0x40000
    bl      clear
    ldr     r0, =__iwram_start
    ldr     r1, =__iwram_end
    ldr     r2, =__iwram_load
1:  ldr     r3, [r2], #4
    str     r3, [r0], #4
    cmp     r0, r1
    blo     1b
    ldr     r0, =irq
    ldr     r1, =0x03007FFC
    str     r0, [r1]
    ldr     r0, =main
    mov     lr, pc
    bx      r0
    b       .
clear:
    mov     r2, #0
1:  str     r2, [r0], #4
    cmp     r0, r1
    blo     1b
    mov     pc, lr
    .ltorg

    .section .iwram, "ax"
    .arm

@ The BIOS calls this in interrupt mode with r0 to r3, r12 and lr saved.
irq:
    mov     r0, #0x04000000
    add     r0, r0, #0x200
    ldrh    r1, [r0, #2]                @ REG_IF
    strh    r1, [r0, #2]
    ldr     r2, =0x03007FF8
    ldrh    r3, [r2]
    orr     r3, r3, r1
    strh    r3, [r2]
    ldr     r0, =vblank
    str     lr, [sp, #-4]!
    mov     lr, pc
    bx      r0
    ldr     pc, [sp], #4

@ run(cpu): never returns.
    .global run
run:
    ldr     sp, =cpu
    ldmia   sp, {r3-r12}
    ldr     r0, [sp, #PC]
    b       jump_now

@ r0 = guest address -> r0
    .global h_lw
h_lw:
    mov     r1, r0, ror #2              @ a misaligned address leaves the range too
    sub     r1, r1, #0x20000000
    cmp     r1, #RAM_SIZE / 4
    bhs     again
    mov     r2, #MAPS
    mov     r1, r1, lsr #10
    ldr     r1, [r2, r1, lsl #3]
    ldr     r0, [r1, r0]
    mov     pc, lr
    .global h_lbu
h_lbu:
    sub     r1, r0, #0x80000000
    cmp     r1, #RAM_SIZE
    bhs     again
    mov     r2, #MAPS
    mov     r1, r1, lsr #12
    ldr     r1, [r2, r1, lsl #3]
    ldrb    r0, [r1, r0]
    mov     pc, lr
    .global h_lb
h_lb:
    sub     r1, r0, #0x80000000
    cmp     r1, #RAM_SIZE
    bhs     again
    mov     r2, #MAPS
    mov     r1, r1, lsr #12
    ldr     r1, [r2, r1, lsl #3]
    ldrsb   r0, [r1, r0]
    mov     pc, lr
    .global h_lhu
h_lhu:
    mov     r1, r0, ror #1
    sub     r1, r1, #0x40000000
    cmp     r1, #RAM_SIZE / 2
    bhs     again
    mov     r2, #MAPS
    mov     r1, r1, lsr #11
    ldr     r1, [r2, r1, lsl #3]
    ldrh    r0, [r1, r0]
    mov     pc, lr
    .global h_lh
h_lh:
    mov     r1, r0, ror #1
    sub     r1, r1, #0x40000000
    cmp     r1, #RAM_SIZE / 2
    bhs     again
    mov     r2, #MAPS
    mov     r1, r1, lsr #11
    ldr     r1, [r2, r1, lsl #3]
    ldrsh   r0, [r1, r0]
    mov     pc, lr

@ r0 = guest address, r1 = value
    .global h_sw
h_sw:
    mov     r2, r0, ror #2
    sub     r2, r2, #0x20000000
    cmp     r2, #RAM_SIZE / 4
    bhs     again
    mov     r2, r2, lsr #10
    mov     r2, r2, lsl #3
    add     r2, r2, #MAPS
    ldr     r2, [r2]
    add     r2, r2, r0
    tst     r2, #0x08000000
    streq   r1, [r2]
    moveq   pc, lr
    b       bring_in
    .global h_sb
h_sb:
    sub     r2, r0, #0x80000000
    cmp     r2, #RAM_SIZE
    bhs     again
    mov     r2, r2, lsr #12
    mov     r2, r2, lsl #3
    add     r2, r2, #MAPS
    ldr     r2, [r2]
    add     r2, r2, r0
    tst     r2, #0x08000000
    streqb  r1, [r2]
    moveq   pc, lr
    b       bring_in
    .global h_sh
h_sh:
    mov     r2, r0, ror #1
    sub     r2, r2, #0x40000000
    cmp     r2, #RAM_SIZE / 2
    bhs     again
    mov     r2, r2, lsr #11
    mov     r2, r2, lsl #3
    add     r2, r2, #MAPS
    ldr     r2, [r2]
    add     r2, r2, r0
    tst     r2, #0x08000000
    streqh  r1, [r2]
    moveq   pc, lr
    b       bring_in
@ The same for a guest register r3 to r12, which the value goes to or comes from.
    .irp r, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12
    .global h_lw_r\r, h_sw_r\r
h_lw_r\r:
    mov     r1, r0, ror #2
    sub     r1, r1, #0x20000000
    cmp     r1, #RAM_SIZE / 4
    bhs     again
    mov     r2, #MAPS
    mov     r1, r1, lsr #10
    ldr     r1, [r2, r1, lsl #3]
    ldr     r\r, [r1, r0]
    mov     pc, lr
h_sw_r\r:
    mov     r2, r0, ror #2
    sub     r2, r2, #0x20000000
    cmp     r2, #RAM_SIZE / 4
    bhs     again
    mov     r2, r2, lsr #10
    mov     r1, #MAPS
    ldr     r2, [r1, r2, lsl #3]
    add     r2, r2, r0
    tst     r2, #0x08000000
    streq   r\r, [r2]
    moveq   pc, lr
    b       bring_in
    .endr

@ Several accesses from one register [translate.c, group]: r0 = the first guest address, r1 = from there to the last byte.
@ All in one page of RAM and aligned: goes on after the next instruction with lr = where r0 is; if not, returns to it.
    .global h_group_read
h_group_read:
    mov     r2, r0, ror #2
    sub     r2, r2, #0x20000000
    cmp     r2, #RAM_SIZE / 4
    movhs   pc, lr
    add     r1, r1, r0
    eor     r1, r1, r0
    movs    r1, r1, lsr #12
    movne   pc, lr
    mov     r2, r2, lsr #10
    mov     r1, #MAPS
    ldr     r2, [r1, r2, lsl #3]
    mov     r1, lr
    add     lr, r2, r0
    add     pc, r1, #4
    .global h_group_write
h_group_write:
    mov     r2, r0, ror #2
    sub     r2, r2, #0x20000000
    cmp     r2, #RAM_SIZE / 4
    movhs   pc, lr
    add     r2, r1, r0
    eor     r2, r2, r0
    movs    r2, r2, lsr #12
    movne   pc, lr
    sub     r2, r0, #0x80000000
    mov     r2, r2, lsr #12
    mov     r2, r2, lsl #3
    add     r2, r2, #MAPS
    ldr     r2, [r2]
    add     r2, r2, r0
    tst     r2, #0x08000000
    bne     bring_in
    mov     r1, lr
    mov     lr, r2
    add     pc, r1, #4

@ The page is in ROM: bring it to EWRAM and do the store again, from the `mov lr, pc` before it.
bring_in:
    str     lr, [sp, #SAVE + 16]
    add     lr, sp, #SAVE
    stmia   lr, {r0, r1, r3, r12}
    ldr     sp, =__stack
    sub     r0, r0, #0x80000000
    mov     r0, r0, lsr #12
    bl      page_in
    ldr     sp, =cpu
    add     lr, sp, #SAVE
    ldmia   lr, {r0, r1, r3, r12}
    ldr     lr, [sp, #SAVE + 16]
    sub     pc, lr, #8

@ Outside RAM or misaligned: the instruction whose translation is before lr is done by rv_step.
again:
    stmia   sp, {r3-r12}
    mov     r0, lr
    ldr     sp, =__stack
    bl      guest_pc
    ldr     sp, =cpu
    str     r0, [sp, #PC]
    b       one

@ The word at lr is the guest pc of an instruction for rv_step.
    .global h_step
h_step:
    ldr     r0, [lr], #4
    stmia   sp, {r3-r12}
    str     r0, [sp, #PC]
    str     lr, [sp, #SAVE + 16]
    mov     r0, sp
    ldr     sp, =__stack
    bl      rv_slow
    ldr     sp, =cpu
    ldmia   sp, {r3-r12}
    cmp     r0, #0
    ldrne   pc, [sp, #SAVE + 16]
    ldr     r0, [sp, #PC]
    b       jump_now

    .global h_csrrci_mstatus
@ csrrci rd, mstatus, 8 -> r0
h_csrrci_mstatus:
    ldr     r0, [sp, #MSTATUS]
    bic     r1, r0, #8
    str     r1, [sp, #MSTATUS]
    ldr     r1, [sp, #USER]
    cmp     r1, #0
    bne     undo
    str     r1, [sp, #ATTENTION]        @ no interrupt can be due now
    add     pc, lr, #4
undo:
    str     r0, [sp, #MSTATUS]
    b       h_step
    .equ MSTATUS, 224
    .equ USER, 256

@ A loop goes round while something is due: the word at lr is where it goes.
    .global h_loop
h_loop:
    ldr     r0, [lr]
attention:
    stmia   sp, {r3-r12}
    str     r0, [sp, #PC]
    mov     r0, sp
    ldr     sp, =__stack
    bl      rv_interrupt
    b       resume

    .global h_call
h_call:
    ldr     r12, [lr, #4]
    .global h_jal
h_jal:
    ldr     r0, [lr]
    .global h_jump
h_jump:
    ldr     r1, [sp, #ATTENTION]
    cmp     r1, #0
    bne     attention
jump_now:
    bic     r0, r0, #1
    mov     r1, r0, ror #2
    sub     r1, r1, #0x20000000
    cmp     r1, #RAM_SIZE / 4
    bhs     nowhere
    mov     r2, r1, lsr #10
    mov     lr, #MAPS
    add     lr, lr, r2, lsl #3
    ldr     r2, [lr, #4]
    cmp     r2, #0
    beq     untranslated
    mov     r1, r1, lsl #22
    add     lr, r2, r1, lsr #21
    ldrh    r1, [lr]
    add     pc, r2, r1, lsl #2

untranslated:
    stmia   sp, {r3-r12}
    str     r0, [sp, #PC]
    mov     r0, r1, lsr #10
    ldr     sp, =__stack
    bl      translate
resume:
    ldr     sp, =cpu
    ldmia   sp, {r3-r12}
    ldr     r0, [sp, #PC]
    b       jump_now
nowhere:
    stmia   sp, {r3-r12}
    str     r0, [sp, #PC]
one:
    mov     r0, sp
    ldr     sp, =__stack
    bl      rv_slow
    b       resume
    .ltorg

@ copy_words(to, from, words): words is not 0
    .global copy_words
copy_words:
    stmfd   sp!, {r4-r10}
1:  subs    r2, r2, #8
    ldmgeia r1!, {r3-r10}
    stmgeia r0!, {r3-r10}
    bgt     1b
    beq     3f
    add     r2, r2, #8
2:  ldr     r3, [r1], #4
    str     r3, [r0], #4
    subs    r2, r2, #1
    bne     2b
3:  ldmfd   sp!, {r4-r10}
    bx      lr

@ page_sum(at): of 4 KiB
    .global page_sum
page_sum:
    stmfd   sp!, {r4-r8}
    mov     r1, #0x400
    mov     r2, #0
1:  ldmia   r0!, {r3-r8, r12}
    add     r2, r3, r2, ror #5
    add     r2, r4, r2, ror #5
    add     r2, r5, r2, ror #5
    add     r2, r6, r2, ror #5
    add     r2, r7, r2, ror #5
    add     r2, r8, r2, ror #5
    add     r2, r12, r2, ror #5
    subs    r1, r1, #7
    cmp     r1, #7
    bge     1b
2:  ldr     r3, [r0], #4                @ 1024 = 146 * 7 + 2
    add     r2, r3, r2, ror #5
    subs    r1, r1, #1
    bne     2b
    mov     r0, r2
    ldmfd   sp!, {r4-r8}
    bx      lr

    .text
    .thumb
@ put_page(block, from): 4 KiB of the ROM copy [docs/frlg_rom.md, The flash sector path]
    .global put_page
    .thumb_func
put_page:
    push    {r4, lr}
    ldr     r2, =0xFA000
    add     r0, r0, r2
    swi     0x48
    pop     {r4}
    pop     {r3}
    bx      r3
    .global halt
    .thumb_func
halt:
    swi     0x02
    bx      lr
    .ltorg
