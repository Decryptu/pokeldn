@ Resident V-blank hook for the roaming Pokemon. What it does is in the ROM tail (asm/rom/roamers.c,
@ at 0x08F80000 with magic "PKRM"): this only runs the game's handler and then roamers_vblank(idle).
@ Without the tail it is the game's handler alone.

    .syntax unified
    .thumb
    .text
    .align 2

    .equ TAIL,          0x08F80000      @ struct Header: magic, roamers_vblank
    .equ PKRM_MAGIC,    0x4D524B50      @ "PKRM"

    .global roamers_hook
roamers_hook:
    push    {r4, lr}
    ldr     r0, p_gmain
    ldrh    r4, [r0, #0x1C]             @ gMain.intrCheck bit 0 clear: the main loop is parked
    ldr     r3, p_original
    bl      call_r3                     @ the game's VBlankIntr first: its transfers keep their time
    ldr     r1, p_tail
    ldr     r0, [r1]
    ldr     r2, p_magic
    cmp     r0, r2
    bne     9f
    ldr     r3, [r1, #4]
    movs    r0, #1
    bics    r0, r4
    bl      call_r3
9:  pop     {r4}
    pop     {r0}
    bx      r0

call_r3:
    bx      r3

    .align 2
    .global p_original, p_gmain
p_original:         .word 0x0800071D
p_gmain:            .word 0x030022D0
p_tail:             .word TAIL
p_magic:            .word PKRM_MAGIC
