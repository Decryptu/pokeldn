@ Resident V-blank hook for Kanto 3D. What it does is in the ROM tail (asm/rom/kanto3d.c, loaded at
@ 0x08F40000 with magic "PK3D"): this only runs the game's handler and then kanto3d_vblank(idle).
@ Without the tail (the game was closed) it is the game's handler alone.

    .syntax unified
    .thumb
    .text
    .align 2

    .equ MAGIC_ADDR,    0x08F40000
    .equ ENTRY_ADDR,    0x08F40049      @ kanto3d_vblank
    .equ PK3D_MAGIC,    0x44334B50      @ "PK3D"
    .equ VIEW_LIVE,     0x0203FF5F      @ struct View of asm/rom/kanto3d-tilt.h
    .equ DMA0CNT_H,     0x040000BA

    .global kanto3d_hook
kanto3d_hook:
    push    {r4, r5, lr}
    ldr     r0, p_magic_addr
    ldr     r5, [r0]
    ldr     r2, p_magic_val
    subs    r5, r2                      @ 0 when the tail is there
    bne     1f
    ldr     r0, p_view_live             @ our HBlank DMA stops first: what runs after is the game's
    ldrb    r0, [r0]
    cmp     r0, #0
    beq     1f
    ldr     r0, p_dma0
    movs    r1, #0
    strh    r1, [r0]
1:  ldr     r0, p_gmain
    ldrh    r4, [r0, #0x1C]             @ gMain.intrCheck bit 0 clear: idle frame
    ldr     r3, p_original
    bl      call_r3                     @ run FRLG's VBlankIntr first
    cmp     r5, #0
    bne     9f
    movs    r0, #1
    bics    r0, r4
    ldr     r3, p_entry
    bl      call_r3
9:  pop     {r4, r5}
    pop     {r0}
    bx      r0

call_r3:
    bx      r3

    .align 2
    .global p_original, p_gmain
p_original:         .word 0x0800071D
p_gmain:            .word 0x030022D0
p_magic_addr:       .word MAGIC_ADDR
p_magic_val:        .word PK3D_MAGIC
p_entry:            .word ENTRY_ADDR
p_view_live:        .word VIEW_LIVE
p_dma0:             .word DMA0CNT_H
