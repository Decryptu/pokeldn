@ Kanto 3D inner loops, ARM, run from IWRAM. Destinations are Mode 4 bitmap VRAM, where a byte
@ write lands in both halves of its halfword: one store paints a 2x1 pixel.

    .syntax unified
    .arm
    .section .hot.spans, "ax", %progbits
    .align 2

@ u32 march(struct Ray *ray)
@ Step the ray from cell to cell until something other than open ground, or the box it is already
@ inside, comes up: a taller box, another shape, the rim (END_CELL) or the ray's limit. Returns the
@ cell's id. 16 cycles a step over open ground.
    .macro  step
    cmp     r1, r2
    movlt   r12, r1
    addlt   r1, r1, r3
    ldrblt  lr, [r7, r5]!
    movge   r12, r2
    addge   r2, r2, r4
    ldrbge  lr, [r7, r6]!
    .endm

    .global march
    .type march, %function
march:
    push    {r4-r10, lr}
    ldmia   r0, {r1-r10}            @ sx sy ddx ddy stepx stepy cell last shape limit
    cmp     r8, #0
    bne     3f
1:  step
2:  cmp     lr, #1                  @ go on while id == 0 && dist < limit
    cmplt   r12, r10
    blt     1b
    mov     r8, #0
    b       4f
3:  step
    cmp     lr, #0
    beq     2b
    ldrb    r4, [r9, lr]
    cmp     r4, r8
    ldr     r4, [r0, #12]
    bgt     4f
    cmp     r12, r10
    blt     3b
4:  stmia   r0, {r1-r8}
    str     r12, [r0, #40]          @ dist
    mov     r0, lr
    pop     {r4-r10, lr}
    bx      lr

@ void draw_columns(const struct Hit *hits, const u8 *counts, u32 columns, u32 bytes)
@ Each column has `bytes` of hits, nearest first; draw them farthest first. Texel 0 is transparent.
@ 9 cycles a row, 10 when shaded.
    .macro  rows shaded
1:  subs    r7, r7, #8
    blt     2f
    .rept 8
    ldrb    r12, [r4, r5, lsr #24]
    add     r5, r5, r6
    cmp     r12, #0
    .if \shaded
    addne   r12, r12, r8
    strbne  r12, [lr, #(240 * ((. - 1b - 8) / 20))]
    .else
    strbne  r12, [lr, #(240 * ((. - 1b - 8) / 16))]
    .endif
    .endr
    add     lr, lr, #1920
    b       1b
2:  adds    r7, r7, #8
    beq     hit_next
3:  ldrb    r12, [r4, r5, lsr #24]
    add     r5, r5, r6
    cmp     r12, #0
    addne   r12, r12, r8
    strbne  r12, [lr]
    add     lr, lr, #240
    subs    r7, r7, #1
    bne     3b
    b       hit_next
    .endm

    .global draw_columns
    .type draw_columns, %function
draw_columns:
    push    {r4-r11, lr}
    mov     r11, #20                @ sizeof(struct Hit)
next_column:
    ldrb    r9, [r1], #1
    mla     r10, r9, r11, r0        @ past the last hit
    add     r0, r0, r3
hit_next:
    subs    r9, r9, #1
    blt     column_done
    ldr     lr, [r10, #-20]!
    ldmib   r10, {r4-r7}            @ tex, v, dv, rows | shade << 16
    movs    r8, r7, lsr #16
    bic     r7, r7, r8, lsl #16
    bne     shaded_rows
    rows    0
shaded_rows:
    rows    1
column_done:
    subs    r2, r2, #1
    bne     next_column
    pop     {r4-r11, lr}
    bx      lr

    .section .floor.spans, "ax", %progbits
    .align 2

@ void floor_near_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count)
@ uv packs v (high half) and u (low half) as 5.11 tiles, wrapping at the 32-tile window.
    .global floor_near_span
    .type floor_near_span, %function
floor_near_span:
    push    {r4-r9, lr}
    ldr     r4, [sp, #28]           @ duv
    ldr     r5, [sp, #32]           @ count
    mov     r6, #0x1F
    mov     r7, #0xF0
    mov     r8, #0x0F
1:  subs    r5, r5, #2
    blt     2f
    .rept 2
    and     r12, r6, r3, lsr #11    @ tile x
    mov     lr, r3, lsr #27         @ tile y
    orr     r12, r12, lr, lsl #5
    ldrb    r12, [r2, r12]          @ slot
    and     lr, r7, r3, lsr #19     @ texel y << 4
    orr     r12, lr, r12, lsl #8
    and     lr, r8, r3, lsr #7      @ texel x
    orr     r12, r12, lr
    ldrb    r12, [r1, r12]
    add     r3, r3, r4
    strb    r12, [r0], #2
    .endr
    b       1b
2:  adds    r5, r5, #2
    beq     4f
3:  and     r12, r6, r3, lsr #11
    mov     lr, r3, lsr #27
    orr     r12, r12, lr, lsl #5
    ldrb    r12, [r2, r12]
    and     lr, r7, r3, lsr #19
    orr     r12, lr, r12, lsl #8
    and     lr, r8, r3, lsr #7
    orr     r12, r12, lr
    ldrb    r12, [r1, r12]
    add     r3, r3, r4
    strb    r12, [r0], #2
4:  pop     {r4-r9, lr}
    bx      lr

@ The same for rows so near that a texel is over four pixels wide: `count` pairs of columns, on a
@ word boundary.
    .global floor_wide_span
    .type floor_wide_span, %function
floor_wide_span:
    push    {r4-r9, lr}
    ldr     r4, [sp, #28]
    ldr     r5, [sp, #32]
    mov     r6, #0x1F
    mov     r7, #0xF0
    mov     r8, #0x0F
1:  and     r12, r6, r3, lsr #11
    mov     lr, r3, lsr #27
    orr     r12, r12, lr, lsl #5
    ldrb    r12, [r2, r12]
    and     lr, r7, r3, lsr #19
    orr     r12, lr, r12, lsl #8
    and     lr, r8, r3, lsr #7
    orr     r12, r12, lr
    ldrb    r12, [r1, r12]
    add     r3, r3, r4
    orr     r12, r12, r12, lsl #8
    orr     r12, r12, r12, lsl #16
    str     r12, [r0], #4
    subs    r5, r5, #1
    bne     1b
    pop     {r4-r9, lr}
    bx      lr

@ The same as floor_near_span with 8x8-texel slots.
    .global floor_far_span
    .type floor_far_span, %function
floor_far_span:
    push    {r4-r9, lr}
    ldr     r4, [sp, #28]
    ldr     r5, [sp, #32]
    mov     r6, #0x1F
    mov     r7, #0x38
    mov     r8, #0x07
1:  and     r12, r6, r3, lsr #11
    mov     lr, r3, lsr #27
    orr     r12, r12, lr, lsl #5
    ldrb    r12, [r2, r12]
    and     lr, r7, r3, lsr #21
    orr     r12, lr, r12, lsl #6
    and     lr, r8, r3, lsr #8
    orr     r12, r12, lr
    ldrb    r12, [r1, r12]
    add     r3, r3, r4
    strb    r12, [r0], #2
    subs    r5, r5, #1
    bne     1b
    pop     {r4-r9, lr}
    bx      lr

@ The live camera's (kanto3d-tilt.h), alone in its section because it runs from the stack: a map tile's
@ two layers as one 256-colour tile. No address in here may be absolute.
@ void hot_paint(const u32 *bottom, const u32 *top, u32 key, u32 *out); key: their two map entries.
    .section .live, "ax", %progbits
    .global hot_paint
    .type hot_paint, %function
    .align 2
.macro MIRROR v
    mov     \v, \v, ror #16
    and     r12, r4, \v, lsr #8
    and     \v, \v, r4
    orr     \v, r12, \v, lsl #8
    and     r12, r5, \v, lsr #4
    and     \v, \v, r5
    orr     \v, r12, \v, lsl #4
.endm
.macro SPREAD to, from, palette                 @ four pixels, a byte each; r12 = F0 where there is one
    mov     \to, \from, lsl #16
    mov     \to, \to, lsr #16
    orr     \to, \to, \to, lsl #8
    and     \to, \to, r4
    orr     \to, \to, \to, lsl #4
    and     \to, \to, r5
    add     r12, \to, r5
    bic     r12, r12, r5
    rsb     r12, r12, r12, lsl #4
    and     lr, r12, \palette
    orr     \to, \to, lr
.endm
hot_paint:
    push    {r4-r11, lr}
    ldr     r4, .Lbytes
    ldr     r5, .Lnibbles
    mov     r6, r2, lsl #16
    mov     r6, r6, lsr #28
    orr     r6, r6, r6, lsl #8
    orr     r6, r6, r6, lsl #16
    mov     r6, r6, lsl #4                      @ the palettes, in every byte
    mov     r7, r2, lsr #28
    orr     r7, r7, r7, lsl #8
    orr     r7, r7, r7, lsl #16
    mov     r7, r7, lsl #4
    bic     r2, r2, #0x300                      @ the tile number's bits count the 16 groups of pixels
    bic     r2, r2, #0xFF
    tst     r2, #0x800
    addne   r0, r0, #28
    tst     r2, #0x8000000
    addne   r1, r1, #28
.Lrow:
    tst     r2, #0x800
    ldreq   r8, [r0], #4
    ldrne   r8, [r0], #-4
    tst     r2, #0x8000000
    ldreq   r9, [r1], #4
    ldrne   r9, [r1], #-4
    tst     r2, #0x400
    beq     1f
    MIRROR  r8
1:  tst     r2, #0x4000000
    beq     .Lhalf
    MIRROR  r9
.Lhalf:
    SPREAD  r10, r8, r6
    SPREAD  r11, r9, r7
    orr     r12, r12, r12, lsr #4
    bic     r10, r10, r12
    orr     r10, r10, r11
    str     r10, [r3], #4
    mov     r8, r8, lsr #16
    mov     r9, r9, lsr #16
    add     r2, r2, #0x10
    tst     r2, #0x10
    bne     .Lhalf
    tst     r2, #0x100
    beq     .Lrow
    pop     {r4-r11, lr}
    bx      lr
.Lbytes:
    .word   0x00FF00FF
.Lnibbles:
    .word   0x0F0F0F0F

@ The flyover's inner loop: `count` columns of one slice, all inside the map. 29 cycles for a column
@ with nothing to draw.
@ void voxel_span(const struct Span *s); the fields are in the order of the registers.
    .section .vox, "ax", %progbits
    .global voxel_span, voxel_stride
    .type voxel_span, %function
    .align 2
@ r0 x, r1 y (16.16 cells), r2, r3 their steps, r4 grid, r5 tiles, r6 rows a texel (16.16),
@ r7 the row of height 0 (16.16), r8 clip, r9 count
voxel_span:
    push    {r4-r11, lr}
    ldr     r10, [r0, #40]                      @ colours
    ldr     r11, [r0, #44]                      @ page, see below
    push    {r10, r11}
    ldmia   r0, {r0-r9}
.Lcolumn:
    mov     r10, r1, lsr #16
voxel_stride:                                   @ fly() makes it #8 for maps wider than 128
    add     r10, r4, r10, lsl #7
    ldrb    r10, [r10, r0, lsr #16]
    and     r11, r1, #0xE000
    and     lr, r0, #0xE000
    orr     r11, lr, r11, lsl #3
    add     r10, r5, r10, lsl #7
    add     r10, r10, r11, lsr #12
    ldrh    r10, [r10]                          @ height << 8 | colour
    ldrb    r12, [r8], #1
    mov     r11, r10, lsr #8
    mul     r11, r6, r11
    rsb     r11, r11, r7
    cmp     r12, r11, asr #16
    bgt     .Ldraw
.Lnext:
    add     r0, r0, r2
    add     r1, r1, r3
    subs    r9, r9, #1
    bne     .Lcolumn
    add     sp, sp, #8
    pop     {r4-r11, lr}
    bx      lr
.Ldraw:
    movs    r11, r11, asr #16
    movmi   r11, #0
    subs    lr, r12, r11                        @ rows to fill
    beq     .Lnext
    strb    r11, [r8, #-1]
    ldr     r11, [sp]
    and     r10, r10, #0xFF
    ldrb    r10, [r11, r10]
    ldr     r11, [sp, #4]                       @ page - STRIDE - 2 * (clip + 1): here + 2 * r8 + 240 * r12
    add     r11, r11, r8, lsl #1                @ is the lowest pixel
    add     r11, r11, r12, lsl #8
    sub     r11, r11, r12, lsl #4
1:  strb    r10, [r11], #-240
    subs    lr, lr, #1
    strbne  r10, [r11], #-240
    subsne  lr, lr, #1
    bne     1b
    b       .Lnext
