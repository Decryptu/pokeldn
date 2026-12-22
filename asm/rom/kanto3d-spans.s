@ Kanto 3D inner loops, ARM, run from IWRAM. Destinations are Mode 4 bitmap VRAM, where a byte
@ write lands in both halves of its halfword: one store paints a 2x1 pixel.

    .syntax unified
    .arm
    .section .roof.spans, "ax", %progbits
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

@ void draw_column(u8 *dst, const u8 *tex, u32 v, u32 dv, u32 rows): one column of a sprite, in the third block;
@ with 2 << 16 in `rows` two of them.
    .section .extra.spans, "ax", %progbits
    .align 2
    .global draw_column
    .type draw_column, %function
draw_column:
    push    {r4, r5, lr}
    ldr     r4, [sp, #12]
    mov     r5, r4, lsr #16
    bic     r4, r4, r5, lsl #16
    add     r5, r5, r0
1:  subs    r4, r4, #4
    blt     2f
    .irp    n, 0, 1, 2, 3
    ldrb    r12, [r1, r2, lsr #24]
    add     r2, r2, r3
    cmp     r12, #0
    strbne  r12, [r0, #(240 * \n)]
    strbne  r12, [r5, #(240 * \n)]
    .endr
    add     r0, r0, #(240 * 4)
    add     r5, r5, #(240 * 4)
    b       1b
2:  adds    r4, r4, #4
    beq     4f
3:  ldrb    r12, [r1, r2, lsr #24]
    add     r2, r2, r3
    cmp     r12, #0
    strbne  r12, [r0]
    strbne  r12, [r5], #240
    addeq   r5, r5, #240
    add     r0, r0, #240
    subs    r4, r4, #1
    bne     3b
4:  pop     {r4, r5, lr}
    bx      lr

@ void draw_columns(const struct Hit *hits, const u8 *counts, u32 columns, u32 bytes)
@ Each column has `bytes` of hits, nearest first; draw them farthest first. Texel 0 is transparent.
@ A texel is mostly several rows tall: it is read once, when the position's fraction carries into the next. 5 cycles a
@ row and 4 a texel, 1 more a row when shaded; where texels are passed over, 11 a row.
    .macro  rows shaded
    .irp    n, 0, 1, 2, 3
    cmp     r12, #0
    .if \shaded
    addne   r3, r12, r8
    strbne  r3, [lr, #(240 * \n)]
    .else
    strbne  r12, [lr, #(240 * \n)]
    .endif
    adds    r5, r5, r6
    ldrbcs  r12, [r4, #1]!
    .endr
    add     lr, lr, #(240 * 4)
    .endm

    .global draw_columns
    .type draw_columns, %function
draw_columns:
    push    {r3-r11, lr}
next_column:
    ldrb    r9, [r1], #1
    add     r10, r9, r9, lsl #2     @ sizeof(struct Hit) is 20
    add     r10, r0, r10, lsl #2    @ past the last hit
    ldr     r3, [sp]
    add     r0, r0, r3
hit_next:
    subs    r9, r9, #1
    blt     column_done
    ldr     lr, [r10, #-20]!
    ldmib   r10, {r4-r7}            @ tex, v, dv, rows | shade << 16
    mov     r8, r7, lsr #16
    bic     r7, r7, r8, lsl #16
    cmp     r6, #1 << 24
    bhs     far_rows
    add     r4, r4, r5, lsr #24
    mov     r5, r5, lsl #8
    mov     r6, r6, lsl #8
    ldrb    r12, [r4]
    rsb     r3, r7, #0              @ the first time round less than four, or all of them
    ands    r3, r3, #3
    add     r7, r7, r3
    sub     lr, lr, r3, lsl #8      @ rows before the first
    add     lr, lr, r3, lsl #4
    cmp     r8, #0
    bne     shaded_rows
    add     pc, pc, r3, lsl #4      @ four instructions a row
    nop
1:  rows    0
    subs    r7, r7, #4
    bgt     1b
    b       hit_next
shaded_rows:
    add     r3, r3, r3, lsl #2      @ five
    add     pc, pc, r3, lsl #2
    nop
1:  rows    1
    subs    r7, r7, #4
    bgt     1b
    b       hit_next
far_rows:
    ldrb    r12, [r4, r5, lsr #24]
    add     r5, r5, r6
    cmp     r12, #0
    addne   r12, r12, r8
    strbne  r12, [lr]
    add     lr, lr, #240
    subs    r7, r7, #1
    bne     far_rows
    b       hit_next
column_done:
    subs    r2, r2, #1
    bne     next_column
    pop     {r3-r11, lr}
    bx      lr

@ u32 place_run(struct Run *r): one face over some columns. Offsets are struct Run's (its struct FaceLook comes first) and
@ struct Column's.
@ r4 d, r5 size, r6 u, r7 column, r8 its first byte, r9 the run, r10 the row of the wall's top (24.8)
    .equ    L_STRIP, 12
    .equ    L_ROOF, 20
    .equ    L_HEIGHT, 24
    .equ    L_WALL, 28
    .equ    L_EAVE, 32
    .equ    L_FULL, 36
    .equ    L_FAR, 40
    .equ    L_SHADE, 44
    .equ    L_SKIN, 56
    .equ    L_LAST, 60
    .equ    L_OTHER, 64
    .equ    L_WHOLE, 68
    .equ    R_D, 72
    .equ    R_WIDTH, 92
    .equ    R_STEPS, 116
    .equ    R_TEXELS, 132
    .equ    R_STRIDE, 136
    .equ    R_TEX, 140
    .equ    R_FIRST, 144
    .equ    R_RIDGE, 148
    .equ    R_RSIZE, 152
    .equ    R_DR, 156
    .equ    R_DRS, 160
    .equ    R_DV, 164
    .equ    R_ROWS, 168
    .equ    R_HORIZON, 172
    .equ    R_REACH, 176
    .equ    R_H, 180
    .equ    R_TEXTURE, 184
    .equ    R_ROOF, 188
    .equ    R_DONE, 192
    .equ    R_KEPT, 196
    .equ    C_LIMIT, 8
    .equ    C_FLOOR, 12
    .equ    C_ZDIST, 14
    .equ    C_CLIP, 16
    .equ    C_ZCLIP, 17
    .equ    C_DONE, 18
    .equ    C_GAP, 19

    .section .hot.place, "ax", %progbits
    .align 2
    .global place_run
    .type place_run, %function
place_run:
    push    {r4-r11, lr}
    mov     r9, r0
    mov     r1, #0
    str     r1, [r9, #R_DONE]
    add     r0, r0, #R_D
    ldmia   r0, {r4-r8}
.Lplace:
    ldrb    r1, [r7, #C_DONE]
    ldr     r0, [r7, #C_LIMIT]
    cmp     r1, #0
    bne     .Lbeside
    cmp     r4, r0
    bge     .Lfull
    add     r12, r9, #R_WIDTH
    ldmia   r12, {r0-r3, r11, lr}   @ width, wrap, occ, level, eye, front
    cmp     r6, r0
    bhs     .Lbeside                @ a tree
    and     r1, r1, r6, lsr #8      @ texels across the whole of it
    mul     r12, r5, r11
    add     r3, r3, r12, asr #8     @ the ground there, 24.8
    mul     r12, r5, lr
    sub     r10, r3, r12
    ldr     r12, [r9, #L_SKIN]
    mov     r11, r1                 @ across its wall
    cmp     r12, #0
    mov     lr, r1, lsr #4          @ which metatile
    bne     .Lskin
.Lskinned:
    ldrb    r2, [r2, r1]
    ldrb    r12, [r7, #C_GAP]       @ nothing shows from here down: a gap is under what hides the rest
    cmp     r12, #0
    ldrbeq  r12, [r7, #C_CLIP]
    add     r0, r9, #R_KEPT
    stmia   r0, {r1-r3, r12}

    add     r0, r3, #128
    mov     r0, r0, asr #8
    cmp     r0, r12
    movgt   r0, r12
    add     r1, r10, #127
    movs    r1, r1, asr #8          @ first row,
    movmi   r1, #0
    subs    r0, r0, r1              @ and how many
    ble     .Lhide
    ldmia   r7, {r2, r12}
    cmp     r2, r12
    beq     .Lfull                  @ no room to draw it, so it may not hide anything either
    ldr     r12, [r9, #L_STRIP]
    cmp     r12, lr
    bne     .Lstrip
.Lstripped:
    ldr     r3, [r9, #R_DV]
    mov     r12, r4, lsr #4
    mul     r3, r12, r3
    mov     r12, r1, lsl #8
    add     r12, r12, #128
    sub     r12, r12, r10
    mov     r2, r3, lsr #12
    mul     r2, r12, r2             @ the first row's texel, 8.24
    mov     r3, r3, lsr #4          @ and from one row to the next
    sub     r0, r0, #1
    mla     r12, r3, r0, r2
    ldr     lr, [r9, #R_TEXELS]
1:  cmp     r12, lr                 @ rounding past the last texel: from a little higher up, or the last row stays bare
    blo     2f
    sub     r12, r12, lr
    cmp     r2, r12
    subhi   r2, r2, r12
    subhi   r2, r2, #1
    bhi     2f
    add     r12, r12, lr
    sub     r12, r12, r3
    subs    r0, r0, #1
    bpl     1b
    b       .Lhide
2:  ldr     r12, [r9, #L_FAR]
    and     lr, r11, #15
    mov     lr, lr, lsr r12
    mov     r11, r3, lsr r12
    mov     r3, r2, lsr r12
    ldr     r12, [r9, #R_STRIDE]
    ldr     r2, [r9, #R_TEX]
    mla     r2, lr, r12, r2
    ldr     r12, [r9, #L_SHADE]
    add     r0, r0, #1
    orr     r12, r12, r0
    rsb     r1, r1, r1, lsl #4
    add     r1, r8, r1, lsl #4
    ldr     r0, [r7]
    stmia   r0!, {r1-r3, r11, r12}  @ struct Hit
    str     r0, [r7]
.Lhide:
    add     r0, r9, #R_KEPT
    ldmia   r0, {r1-r3, r12}
    cmp     r2, #0
    beq     .Lbeside
    ldr     r0, [r9, #L_ROOF]
    and     r11, r2, #127           @ what hides the rest: how high,
    mov     lr, r4, lsr #8          @ how far
    cmp     r0, #0
    ldrne   r0, [r9, #L_WALL]
    cmpne   r11, r0
    bhi     .Lroof                  @ not taken on 0 = 0
    mul     r0, r5, r11
    sub     r0, r3, r0, lsr #4
.Lroofed:
    add     r0, r0, #255
    movs    r0, r0, asr #8          @ the first row it hides
    movmi   r0, #0
    ldrh    r1, [r7, #C_ZDIST]
    add     r1, r1, #1
    cmp     r1, #0x10000
    bne     3f
    mov     r1, r4, lsr #8
    strh    r1, [r7, #C_ZDIST]
    ldr     r1, [r9, #R_ROWS]
    cmp     r0, r1
    movle   r1, r0
    strb    r1, [r7, #C_ZCLIP]
3:  tst     r2, #0x80               @ OCC_GAP
    bne     .Lgap
    cmp     r0, r12
    bge     4f
    ldr     r2, [r9, #R_HORIZON]
    ldrb    r1, [r7, #C_GAP]
    cmp     r1, #0
    strbne  r0, [r7, #C_GAP]
    cmp     r0, r2                  @ the floor still shows over anything lower than the eye, and under a gap
    bgt     4f
    mov     r1, #0
    strb    r1, [r7, #C_GAP]
    ldrsh   r1, [r7, #C_FLOOR]
    cmp     r1, r2
    bne     4f
    ldr     r2, [r9, #R_ROWS]
    add     r3, r3, #128
    mov     r3, r3, asr #8
    cmp     r3, r2
    movgt   r3, r2
    suble   r3, r3, #3              @ under the wall's edge, which rounding may leave short
    suble   r3, r3, r5, asr #14
    strh    r3, [r7, #C_FLOOR]
4:  ldrb    r1, [r7, #C_CLIP]
    cmp     r0, r1
    bge     5f
    strb    r0, [r7, #C_CLIP]
    ldr     r1, [r9, #R_REACH]
    add     r1, r1, r11, lsl #1
    ldrh    r1, [r1]
    mul     r3, r1, lr
    ldrb    r1, [r7, #C_GAP]
    ldr     r2, [r7, #C_LIMIT]
    cmp     r1, #0
    beq     6f
    cmp     r3, r4, lsl #1          @ about where one sees the ground through it
    movlt   r3, r4, lsl #1
6:  cmp     r3, r2
    strlt   r3, [r7, #C_LIMIT]
5:  ldr     r1, [r7, #C_CLIP]
    tst     r1, #0xFF
    tsteq   r1, #0xFF000000         @ the gap
    beq     .Lfull
.Lbeside:
    add     r12, r9, #R_STEPS
    ldmia   r12, {r0-r3}
    add     r7, r7, #20
    add     r8, r8, #2
    add     r4, r4, r0
    add     r5, r5, r1
    add     r6, r6, r2
    cmp     r7, r3
    bne     .Lplace
    ldr     r0, [r9, #R_DONE]
    pop     {r4-r11, lr}
    bx      lr
.Lfull:
    mov     r1, #1
    strb    r1, [r7, #C_DONE]
    ldr     r0, [r9, #R_DONE]
    add     r0, r0, #1
    str     r0, [r9, #R_DONE]
    b       .Lbeside
.Lgap:
    ldrb    r1, [r7, #C_CLIP]
    ldr     r2, [r9, #R_HORIZON]
    cmp     r1, r2
    strbgt  r12, [r7, #C_GAP]
    b       4b
.Lskin:
    mov     r0, r12, lsr #8
    and     r0, r0, #15
    eor     r11, r11, r0
    ldr     r0, [r9, #L_LAST]
    sub     r0, r0, r11
    cmp     r11, r0
    movhi   r11, r0
    mov     r0, r12, lsr #16
    and     r0, r0, #15
    cmp     r11, r0
    movhi   r11, r0
    eor     r11, r11, r12, lsr #24
    ldr     lr, [r9, #L_OTHER]
    ldr     r0, [r9, #L_WHOLE]
    cmp     r0, #0
    movne   r1, r11                 @ else only the wall is another's: the roof goes on
    b       .Lskinned
.Lstrip:
    str     lr, [r9, #L_STRIP]
    push    {r0, r1}
    ldr     r0, [r9, #R_H]
    mov     r1, r9
    mov     r2, lr
    ldr     r3, [r9, #R_TEXTURE]
    mov     lr, pc
    bx      r3
    ldr     r1, [r9, #L_EAVE]
    add     r0, r0, r1
    str     r0, [r9, #R_TEX]
    pop     {r0, r1}
    b       .Lstripped
.Lroof:                             @ of the lower rows it is the wall that hides, or the roof up to its ridge
    ldr     r0, [r9, #R_H]
    mov     r1, r9
    mov     r2, #0
    ldr     r3, [r9, #R_TEXTURE]
    mov     lr, pc
    bx      r3
    mov     r3, r0
    ldr     r12, [r9, #R_FIRST]
    sub     r12, r8, r12
    mov     r11, r12, lsr #1        @ how many columns on
    ldr     r0, [r9, #R_DRS]
    ldr     r1, [r9, #R_RSIZE]
    mla     r0, r11, r0, r1
    ldr     r1, [r9, #R_KEPT]
    mov     r2, r8
    push    {r0-r3}                 @ rsize, u, at, tex
    ldr     r0, [r9, #R_H]
    mov     r1, r7
    mov     r2, r9
    mov     r3, r10
    ldr     r12, [r9, #R_ROOF]
    mov     lr, pc
    bx      r12
    add     sp, sp, #16
    ldr     r1, [r9, #R_DR]
    ldr     r2, [r9, #R_RIDGE]
    mla     lr, r11, r1, r2
    mov     lr, lr, lsr #8
    add     r3, r9, #R_KEPT
    ldmia   r3, {r1-r3, r12}
    str     r0, [r9, #R_KEPT]       @ the texel is done with
    ldr     r11, [r9, #L_WALL]
    mvn     r1, #0x80000000         @ no roof in sight
    cmp     r0, r1
    beq     7f
    and     r0, r2, #127
    ldr     r1, [r9, #L_FULL]
    cmp     r0, r1
    ldrhs   r1, [r9, #L_ROOF]
    blo     7f
    add     r11, r11, r1, lsl #3
    ldr     r1, [r9, #L_HEIGHT]
    rsb     r1, r0, r1, lsl #4      @ of its ragged top so much is bare, at most as many rows of so many texels:
    ldr     r0, [r9, #R_KEPT]       @ the ridge's row
    sub     r12, r10, r0
    mul     r1, r12, r1
    add     r0, r0, r1, asr #4      @ what is behind shows that far down
    ldr     r12, [r9, #(R_KEPT + 12)]
    b       .Lroofed
7:  mov     r0, r10
    mov     lr, r4, lsr #8
    b       .Lroofed

    .section .floor.spans, "ax", %progbits
    .align 2

@ void floor_near_span(u8 *dst, const u8 *tex, const u8 *window, u32 uv, u32 duv, u32 count)
@ uv packs v (high half) and u (low half) as 5.11 tiles, wrapping at the 32-tile window. One mask takes the same bits of
@ both, and adding u's to them higher up puts the two side by side: the tile's at bit 22, the texel's under bit 27.
    .macro  texel fold, low, size
    and     r12, r6, r3
    orr     r12, r12, r12, lsl #11
    ldrb    r12, [r2, r12, lsr #22] @ slot
    and     lr, r7, r3
    orr     lr, lr, lr, lsl #\fold
    add     r12, r1, r12, lsl #\size
    ldrb    r12, [r12, lr, lsr #\low]
    add     r3, r3, r4
    .endm
    .macro  span name, times, mask, fold, low, size
    .global \name
    .type \name, %function
\name:
    push    {r4-r7, lr}
    add     r12, sp, #20
    ldmia   r12, {r4, r5}           @ duv, count
    ldr     r6, .Ltiles
    ldr     r7, .L\name
    rsb     r12, r5, #0             @ the first time round only what is over
    ands    r12, r12, #(\times - 1)
    add     r12, r12, r12, lsl #3   @ nine instructions each
    add     pc, pc, r12, lsl #2
.L\name:
    .word   \mask
1:
    .rept   \times
    texel   \fold, \low, \size
    strb    r12, [r0], #2
    .endr
    subs    r5, r5, #\times
    bgt     1b
    pop     {r4-r7, lr}
    bx      lr
    .endm
    span    floor_near_span, 4, 0x07800780, 12, 19, 8
.Ltiles:
    .word   0xF800F800

@ The same with 8x8-texel slots.
    span    floor_far_span, 2, 0x07000700, 13, 21, 6

@ The same as floor_near_span for rows so near that a texel is over four pixels wide: `count` pairs of columns, on a
@ word boundary.
    .global floor_wide_span
    .type floor_wide_span, %function
floor_wide_span:
    push    {r4-r7, lr}
    add     r12, sp, #20
    ldmia   r12, {r4, r5}
    ldr     r6, .Ltiles
    ldr     r7, .Lfloor_near_span
1:  texel   12, 19, 8
    orr     r12, r12, r12, lsl #8
    orr     r12, r12, r12, lsl #16
    str     r12, [r0], #4
    subs    r5, r5, #1
    bne     1b
    pop     {r4-r7, lr}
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

@ The flyover's inner loop: `count` columns of one slice, all inside the map. 33 cycles for a column
@ with nothing to draw, 42 with one row of ground, 16 for one nothing can rise above any more.
@ void voxel_span(const struct Span *s); the fields are in the order of the registers.
    .section .vox, "ax", %progbits
    .global voxel_span, voxel_stride, voxel_haze, voxel_hazed
    .type voxel_span, %function
    .align 2
@ r0 x, r1 y (16.16 cells, counted from r5), r2, r3 their steps, r4 the page, r5 tiles, r6 rows a texel (16.16),
@ r7 the row of height 0 (16.16), r8 clip, r9 count | (the row of the greatest height) << 16
    .equ    SIDE, 0x40000000                    @ in a wall's address: seen from the side too (WALL_SIDES)
voxel_span:
    push    {r4-r11, lr}
    add     r12, r0, #40                        @ colours, walls, wall texels a row, eye x, y
    ldmia   r12, {r1-r5}
    push    {r1-r5}
    ldmia   r0, {r0-r9}
.Lcolumn:
    ldrb    r12, [r8], #1
    cmp     r12, r9, lsr #16
    ble     .Lnext
    mov     r10, r1, asr #16
voxel_stride:                                   @ fly() makes it the map's
    add     r10, r5, r10, lsl #7
    ldrb    r10, [r10, r0, lsr #16]
    and     r11, r1, #0xE000
    and     lr, r0, #0xE000
    orr     r11, lr, r11, lsl #3
    add     r10, r5, r10, lsl #7
    add     r10, r10, r11, lsr #12
    ldrh    lr, [r10]                           @ height << 8 | colour
    mov     r11, lr, lsr #8
    mul     r11, r6, r11
    rsb     r11, r11, r7
    cmp     r12, r11, asr #16
    ble     .Lnext
voxel_haze:                                     @ hot_voxel() makes it `b voxel_hazed` for the hazed slices
    sub     r11, r12, r11, asr #16              @ rows to fill
.Lclear:
    cmp     r11, #1
    bne     .Ldraw
    sub     r11, r12, #1                        @ mostly ground, and mostly one
    strb    r11, [r8, #-1]
    rsb     r12, r12, r12, lsl #4               @ page - STRIDE - 2 * (clip + 1), which is r4, + 2 * r8 + 240 * r12
    add     r12, r8, r12, lsl #3
    strb    lr, [r4, r12, lsl #1]
.Lnext:
    add     r0, r0, r2
    add     r1, r1, r3
    sub     r9, r9, #1
    tst     r9, #0xFF
    bne     .Lcolumn
    add     sp, sp, #20
    pop     {r4-r11, lr}
    bx      lr
voxel_hazed:
    sub     r11, r12, r11, asr #16
    cmp     r11, #2
    bhi     .Lclear                             @ .Lwall and .Ldraw look the colour up themselves
    and     lr, lr, #0xFF
    ldr     r10, [sp]
    ldrb    lr, [r10, lr]
    b       .Lclear
.Ldraw:
    cmp     r11, r12
    movgt   r11, r12                            @ up to row 0
    sub     r12, r12, r11
    strb    r12, [r8, #-1]
    add     r12, r12, r11
    cmp     r11, #2
    bhi     .Lwall
1:  rsb     r12, r12, r12, lsl #4
    add     r12, r8, r12, lsl #3
    add     r10, r4, r12, lsl #1
    strb    lr, [r10], #-240
    strb    lr, [r10]
    b       .Lnext
.Lflat:                                         @ three rows or more
    and     lr, lr, #0xFF
    ldr     r10, [sp]
    ldrb    lr, [r10, lr]
    rsb     r12, r12, r12, lsl #4
    add     r12, r8, r12, lsl #3
    add     r10, r4, r12, lsl #1
1:  strb    lr, [r10], #-240
    subs    r11, r11, #1
    strbne  lr, [r10], #-240
    subsne  r11, r11, #1
    bne     1b
    b       .Lnext

@ Something stands up here: its picture, by the height of every row. Texel 0 is the tile's own colour.
.Lwall:
    push    {r0-r3}
    sub     r10, r10, r5                        @ tile << 7 | y << 4 | x << 1
    ldr     r0, [sp, #20]
    mov     r1, r10, lsr #7
    ldr     r0, [r0, r1, lsl #2]
    cmp     r0, #0
    beq     2f
    and     lr, lr, #0xFF
    ldr     r2, [sp, #16]
    ldrb    lr, [r2, lr]
    tst     r0, #SIDE
    beq     3f
    ldr     r3, [sp]                            @ which side of the cell the line of sight came in by
    mov     r1, r3, lsl #16
    ldr     r12, [sp, #28]
    subs    r3, r3, r12
    mov     r3, r3, asr #8                      @ how far east, and in from the edge it crossed there
    mvnmi   r1, r1
    rsbmi   r3, r3, #0
    push    {r1, r3}
    ldr     r3, [sp, #12]
    mov     r1, r3, lsl #16
    ldr     r12, [sp, #40]
    subs    r3, r3, r12
    mov     r3, r3, asr #8
    mvnmi   r1, r1
    rsbmi   r3, r3, #0
    mov     r1, r1, lsr #16
    pop     {r12}
    mov     r12, r12, lsr #16
    mul     r12, r3, r12
    pop     {r3}
    mul     r1, r3, r1
    cmp     r1, r12                             @ the east or west one is nearer: that is it
    bichi   r0, r0, #SIDE
    andhi   r1, r10, #0x70
    addhi   r0, r0, r1, lsl #1
    addhi   r2, r2, #104                        @ PAL_MAX: the darkened colours
    bhi     4f
    bic     r0, r0, #SIDE
3:  and     r1, r10, #0x0E
    add     r0, r0, r1, lsl #4
4:  ldrb    r12, [r8, #-1]
    add     r12, r12, r11                       @ the clip as it was
    ldr     r3, [sp, #24]
    sub     r1, r7, r12, lsl #16
    add     r1, r1, #0x8000
    mov     r1, r1, asr #12
    mul     r1, r3, r1
    mov     r1, r1, asr #4                      @ the texel at the lowest row, 16.16
    rsb     r12, r12, r12, lsl #4
    add     r12, r8, r12, lsl #3
    add     r10, r4, r12, lsl #1
1:  ldrb    r12, [r0, r1, lsr #16]
    add     r1, r1, r3
    cmp     r12, #0
    ldrbne  r12, [r2, r12]
    moveq   r12, lr
    strb    r12, [r10], #-240
    subs    r11, r11, #1
    bne     1b
    pop     {r0-r3}
    b       .Lnext
2:  pop     {r0-r3}
    b       .Lflat
