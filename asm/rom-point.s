@ CLI_RUN_BUFFER_SCRIPT payload: changes one word of the running ROM copy, a script's address in a map's
@ events [pokeldn/frlg/gift/places.py]. Its 4 KB block goes through STAGING (gDecompressionBuffer + 0x800, as
@ asm/rom-transfer.s) and back with swi 0x48; every other byte is the console's own.
@ Nothing is written unless the word is `old`; the host takes `new` found there as done.
@ 0x00 b start, 0x04 site, 0x08 old, 0x0C new, 0x10 answer: the word found, the word read back.

    .arm
    .text
    .global _start
_start:
    b       start
site:
    .word   0
old:
    .word   0
new:
    .word   0
answer:
    .word   0, 0
start:
    push    {r4-r7, lr}
    mov     r4, r0
    adr     r7, site
    ldmia   r7, {r1, r2, r3}
    ldr     r5, [r1]
    str     r5, [r7, #12]
    cmp     r5, r2
    bne     3f
    mov     r6, r1, lsr #12                 @ 0x08000 + block
    mov     r1, r6, lsl #12
    ldr     r2, staging
    mov     r3, #0x1000
1:  ldr     ip, [r1], #4
    str     ip, [r2], #4
    subs    r3, r3, #4
    bne     1b
    ldmia   r7, {r1, r2, r3}
    sub     r1, r1, r6, lsl #12
    ldr     r2, staging
    str     r3, [r2, r1]
    mov     r1, r2
    ldr     r0, fold
    add     r0, r0, r6
    adr     r3, write_sector + 1
    mov     lr, pc
    bx      r3
3:  ldr     r1, [r7]
    ldr     r1, [r1]
    str     r1, [r7, #16]
    add     r1, r7, #12
    str     r1, [r4, #0x3C]                 @ link.sendBuffer
    mov     r1, #8
    strh    r1, [r4, #0x34]                 @ link.sendSize
    mov     r0, #1
    pop     {r4-r7, lr}
    bx      lr
staging:
    .word   0x0201C800
fold:
    .word   0xFA000 - 0x8000

    .thumb
    .align  1
write_sector:
    swi     0x48
    bx      lr
    .align  2
