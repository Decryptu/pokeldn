@ Resident V-blank hook for Kanto 3D: press R + SELECT anywhere in the overworld to enter
@ First-Person 3D mode (loaded at 0x08F40000 with magic "PK3D").
@
@ Uses R + SELECT (never L, which opens FRLG's Help System and wipes BG palettes/VRAM!).
@ Suppresses R-button Help System via gHelpSystemToggleWithRButtonDisabled = 1. The frame the
@ keys go down callback1 is ours, so SELECT's registered item does not fire.

    .syntax unified
    .thumb
    .text
    .align 2

    .equ MAGIC_ADDR,    0x08F40000
    .equ ENTRY_ADDR,    0x08F40041
    .equ PK3D_MAGIC,    0x44334B50      @ "PK3D"
    .equ IN_3D_FLAG,    0x0203FF7F
    .equ DEBOUNCE_FLAG, 0x0203FF7E
    .equ AUTO_PHASE,    0x0203FF48      @ struct Auto of asm/rom/kanto3d.c
    .equ TRIGGER_MASK,  0x0104          @ KEY_R | KEY_SELECT

    .global kanto3d_hook
kanto3d_hook:
    push    {r4, r5, lr}
    ldr     r0, p_gmain
    ldrh    r1, [r0, #0x1C]             @ gMain.intrCheck bit 0 clear: idle frame
    ldr     r2, [r0, #4]                @ gMain.callback2
    ldr     r3, p_cb2_overworld
    eors    r2, r3
    lsls    r1, r1, #31
    orrs    r2, r1
    push    {r2}
    ldr     r3, p_original
    bl      call_r3                     @ run FRLG's VBlankIntr first
    pop     {r2}
    cmp     r2, #0
    bne     9f

    @ Suppress R-button Help System while hook is resident in overworld
    ldr     r0, p_help
    movs    r1, #1
    strb    r1, [r0]

    @ Skip while already in 3D mode
    ldr     r4, p_in_3d
    ldrb    r0, [r4]
    cmp     r0, #0
    bne     9f

    @ Between two stretches of 3D (a door, a talk) the engine runs every frame
    ldr     r5, p_gmain
    movs    r0, r4
    subs    r0, #(IN_3D_FLAG - AUTO_PHASE)
    ldrb    r0, [r0]
    cmp     r0, #0
    bne     2f

    @ Check if R + SELECT held
    @ (from the hardware: by the time gMain has them the field has used SELECT's item)
    ldr     r0, p_keyinput
    ldrh    r0, [r0]                    @ pressed keys read 0
    ldr     r1, p_trigger_mask
    tst     r0, r1
    beq     1f
    @ Released: clear debounce
    movs    r0, #0
    subs    r4, #1                      @ DEBOUNCE_FLAG = IN_3D_FLAG - 1
    strb    r0, [r4]
    b       9f

1:  @ Check debounce
    subs    r4, #1
    ldrb    r0, [r4]
    cmp     r0, #0
    bne     9f

    @ Arm debounce
    movs    r0, #1
    strb    r0, [r4]

2:  @ Only arm when callback1 == CB1_Overworld and ROM tail has "PK3D" magic
    ldr     r0, [r5, #0]
    ldr     r1, p_cb1_overworld
    cmp     r0, r1
    bne     9f
    ldr     r0, p_magic_addr
    ldr     r1, [r0]
    ldr     r2, p_magic_val
    cmp     r1, r2
    bne     9f

    @ Swap gMain.callback1 -> enter_shim | 1
    adr     r0, enter_shim
    adds    r0, #1
    str     r0, [r5, #0]

9:  pop     {r4, r5}
    pop     {r0}
    bx      r0

call_r3:
    bx      r3

    .align 2
    .thumb_func
enter_shim:
    push    {r4, lr}
    ldr     r0, p_gmain
    ldr     r1, p_cb1_overworld
    str     r1, [r0, #0]                @ restore CB1_Overworld immediately
    ldr     r3, p_entry
    movs    r0, #1                      @ from the hook
    bl      call_r3                     @ run kanto3d_main() in main-loop context
    pop     {r4}
    pop     {r0}
    bx      r0

    .align 2
    .global p_original, p_gmain, p_cb1_overworld, p_cb2_overworld, p_help
p_original:         .word 0x0800071D
p_gmain:            .word 0x030022D0
p_cb1_overworld:    .word 0x08059E49
p_cb2_overworld:    .word 0x08059EC9
p_help:             .word 0x0203F171
p_in_3d:            .word IN_3D_FLAG
p_trigger_mask:     .word TRIGGER_MASK
p_keyinput:         .word 0x04000130
p_magic_addr:       .word MAGIC_ADDR
p_magic_val:        .word PK3D_MAGIC
p_entry:            .word ENTRY_ADDR
