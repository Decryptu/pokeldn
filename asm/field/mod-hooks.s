@ What lets mods change the game's own functions: one page of ROM every small mod shares [pokeldn/frlg/mods/hooks.py].
@ A hooked function starts with a jump to its entry in the page, which pushes {r0-r3, lr}, puts its number in r0 and
@ comes to `dispatch`. Off, erased or updated mods are passed over, so a jump never has to be taken out.
@
@ dispatch   each mod's handlers for the function, the function unless one said `done`, the handlers again.
@ apply      writes the jumps: p_patches, {address, bytes, what is there [12], what goes there [12]}, 0 ends it.
@            -> how many functions held something else and were left alone.
@ rom_write  (to, from, bytes): writes ROM through 4 KiB of p_buffer. Main thread only.
@
@ struct Call, on the stack: 0x00 r0-r3, 0x10 result, 0x14 done, 0x18 after, 0x1C the function's number,
@ 0x20 the function without its hooks.

    .syntax unified
    .thumb
    .text
    .align 2
    .global dispatch, apply, rom_write, bx_r3
    .global p_first, p_stride, p_entries, p_patches, p_buffer, p_install

    .equ SLOTS,     8
    .equ CALL,      0x24
    .equ REINSTALL, 1                       @ function 0: the field comes up for the first time

    .ascii  "PKHK"
bx_r3:
.Lbx_r3:
    bx      r3
    nop

dispatch:                                   @ sp: r0, r1, r2, r3, lr
    push    {r4, r5, r6, r7}
    sub     sp, #CALL
    mov     r4, sp
    str     r0, [r4, #0x1C]
    add     r1, sp, #CALL + 0x10
    ldmia   r1!, {r2, r3, r5, r6}
    movs    r1, r4
    stmia   r1!, {r2, r3, r5, r6}
    movs    r1, #0
    str     r1, [r4, #0x10]
    str     r1, [r4, #0x14]
    str     r1, [r4, #0x18]
    lsls    r0, r0, #6
    ldr     r1, p_entries                   @ 64 bytes each: 12 that come here, then the function without its hooks
    adds    r1, r0
    str     r1, [r4, #0x20]
    bl      handlers
    ldr     r0, [r4, #0x14]
    cmp     r0, #0
    bne     1f
    mov     ip, r4
    ldr     r5, [r4, #0x20]
    ldmia   r4!, {r0, r1, r2, r3}
    mov     r4, ip
    bl      bx_r5
    str     r0, [r4, #0x10]
1:  ldr     r0, [r4, #0x1C]
    cmp     r0, #REINSTALL
    bhs     2f
    bl      reinstall
2:  movs    r0, #1
    str     r0, [r4, #0x18]
    bl      handlers
    ldr     r0, [r4, #0x10]
    add     sp, #CALL
    pop     {r4, r5, r6, r7}
    ldr     r3, [sp, #0x10]
    add     sp, #0x14
    bx      r3

@ r4: the call -> each handler of the mods that are on
handlers:
    push    {r5, r6, r7, lr}
    ldr     r5, p_first
    movs    r6, #SLOTS
1:  movs    r0, r5
    bl      slot_on
    beq     4f
    ldr     r7, [r5, #0x1C]
    cmp     r7, #0
    beq     4f
2:  ldr     r0, [r7]
    adds    r1, r0, #1
    beq     4f
    ldr     r1, [r4, #0x1C]
    cmp     r0, r1
    bne     3f
    ldr     r3, [r7, #4]
    movs    r0, r4
    bl      .Lbx_r3
3:  adds    r7, #8
    b       2b
4:  ldr     r0, p_stride
    adds    r5, r0
    subs    r6, #1
    bne     1b
    pop     {r5, r6, r7}
    pop     {r0}
    bx      r0

@ r0: a slot -> Z clear when it holds a mod that is on. Its state is cleared the first time and after a boot, as
@ mod-hook.s does: a handler can be what runs first.
slot_on:
    ldr     r1, [r0]
    ldr     r2, p_magic
    cmp     r1, r2
    bne     3f
    ldr     r1, [r0, #0x0C]
    ldr     r2, [r1]
    ldr     r3, [r0, #0x10]
    cmp     r2, r3
    beq     2f
    push    {r4}
    ldr     r2, [r0, #0x14]
    movs    r4, #0
1:  subs    r2, #4
    str     r4, [r1, r2]
    bne     1b
    str     r3, [r1]
    ldr     r2, p_off
    ldr     r2, [r0, r2]
    str     r2, [r1, #4]
    pop     {r4}
2:  ldr     r0, [r1, #4]
    cmp     r0, #1
    bx      lr
3:  movs    r0, #0
    bx      lr

reinstall:
    push    {r5, r6, lr}
    ldr     r5, p_first
    movs    r6, #SLOTS
1:  ldr     r0, [r5]
    ldr     r1, p_magic
    cmp     r0, r1
    beq     2f
    ldr     r0, p_stride
    adds    r5, r0
    subs    r6, #1
    bne     1b
    b       3f
2:  ldr     r3, p_install
    adds    r3, r5
    bl      .Lbx_r3
3:  pop     {r5, r6}
    pop     {r0}
    bx      r0

apply:
    push    {r4, r5, r6, lr}
    ldr     r4, p_patches
    movs    r5, #0
1:  ldr     r0, [r4]
    cmp     r0, #0
    beq     4f
    movs    r1, r4
    adds    r1, #20
    bl      same
    beq     3f                              @ it is there already
    movs    r1, r4
    adds    r1, #8
    bl      same
    beq     2f
    adds    r5, #1
    b       3f
2:  ldr     r0, [r4]
    movs    r1, r4
    adds    r1, #20
    ldr     r2, [r4, #4]
    bl      .Lrom_write
3:  adds    r4, #32
    b       1b
4:  movs    r0, r5
    pop     {r4, r5, r6}
    pop     {r1}
    bx      r1

@ r4: a patch, r1: bytes -> Z set when they are at its address. r0-r3 are lost.
same:
    push    {r5, lr}
    ldr     r0, [r4]
    ldr     r2, [r4, #4]
1:  subs    r2, #2
    ldrh    r3, [r0, r2]
    ldrh    r5, [r1, r2]
    cmp     r3, r5
    bne     2f
    cmp     r2, #0
    bne     1b
2:  pop     {r5}
    pop     {r3}
    bx      r3

rom_write:
.Lrom_write:
    push    {r4, r5, r6, r7, lr}
    movs    r4, r0
    movs    r5, r1
    movs    r6, r2
1:  cmp     r6, #0
    beq     5f
    lsrs    r7, r4, #12
    lsls    r7, r7, #12                     @ the block
    movs    r0, r7
    ldr     r1, p_buffer
    movs    r2, #1
    lsls    r2, r2, #10
2:  ldmia   r0!, {r3}
    stmia   r1!, {r3}
    subs    r2, #1
    bne     2b
    ldr     r1, p_buffer
    subs    r0, r4, r7
    adds    r1, r0
    movs    r2, #1
    lsls    r2, r2, #12
    subs    r2, r0                          @ what is left of the block
    cmp     r2, r6
    bls     3f
    movs    r2, r6
3:  subs    r6, r2
    adds    r4, r2
4:  ldrb    r3, [r5]
    strb    r3, [r1]
    adds    r5, #1
    adds    r1, #1
    subs    r2, #1
    bne     4b
    lsls    r0, r7, #5
    lsrs    r0, r0, #17                     @ the block's number
    ldr     r1, p_fold
    adds    r0, r1
    ldr     r1, p_buffer
    push    {r4, r5, r6}
    swi     0x48
    pop     {r4, r5, r6}
    b       1b
5:  pop     {r4, r5, r6, r7}
    pop     {r0}
    bx      r0

bx_r5:
    bx      r5

    .align 2
p_first:        .word 0
p_stride:       .word 0
p_entries:      .word 0
p_patches:      .word 0
p_buffer:       .word 0
p_install:      .word 0                     @ mod-hook.s's install in a slot, in Thumb
p_magic:        .word 0x444D4B50            @ "PKMD"
p_off:          .word 0x27C
p_fold:         .word 0xFA000
