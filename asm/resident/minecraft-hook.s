@ Resident V-blank hook for Minecraft. What it does is in the ROM tail (asm/rom/minecraft.c, at 0x08F90000
@ with magic "PKMC"): this only runs the game's handler and then mc_vblank(idle). Without the tail it is
@ the game's handler alone.

    .syntax unified
    .thumb
    .text
    .align 2

    .equ TAIL,          0x08F90000      @ struct Header: magic, mc_vblank
    .equ PKMC_MAGIC,    0x434D4B50      @ "PKMC"

    .global minecraft_hook
minecraft_hook:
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
p_magic:            .word PKMC_MAGIC
