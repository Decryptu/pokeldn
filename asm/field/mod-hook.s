@ The loader every small mod carries in its own ROM slot [pokeldn/frlg/mods/resident.py], 0x280 past the slot's start.
@ A slot starts with: 0x00 "PKMD", 0x04 mod_frame, 0x08 mod_talk (0: none), 0x0C its state in EWRAM, 0x10 its id,
@ 0x14 the state's bytes, 0x18 its blocks, 0x1C its hooks [asm/field/mod-hooks.s]; at 0x27C, 1 when it was turned off.
@ A state starts with the id and a word that is 1 while the mod is off, taken from the slot after a boot.
@
@ talk     the script of who starts the mod, with YES or NO in VAR_RESULT: on or off, then the mod's own mod_talk.
@ install  copies this blob to IWRAM and puts `hook` in front of whatever handles the V-blank: another hook goes on.
@ hook     every V-blank: that handler, then every mod's mod_frame, when the main loop is parked and nothing it was
@          doing can be cut in two.

    .syntax unified
    .thumb
    .text
    .align 2
    .global talk, install, hook
    .global p_table, p_entry, p_dest, p_length, p_original, p_gmain, p_var_get, p_first, p_stride, p_rom_write

    .equ SLOTS,         8
    .equ HOOK_OFFSET,   0x280
    .equ OFF,           0x27C
    .equ VAR_RESULT,    0x800D

start:
talk:
    push    {r4, r5, r6, lr}
.Lhere:
    mov     r5, pc                      @ .Lhere + 4
    subs    r5, #.Lhere + 4 - start
    movs    r0, #HOOK_OFFSET >> 4
    lsls    r0, r0, #4
    subs    r5, r0                      @ the slot
    bl      .Linstall
    ldr     r0, p_var_result
    ldr     r3, p_var_get
    bl      call_r3
    movs    r4, r0
    movs    r0, r5
    bl      state_of
    movs    r1, #1
    cmp     r4, #0
    beq     1f
    movs    r1, #0
1:  str     r1, [r0, #4]
    movs    r6, #OFF >> 2
    lsls    r6, r6, #2
    adds    r6, r5
    ldr     r2, [r6]
    cmp     r1, r2
    beq     3f
    push    {r1}
    movs    r0, r6
    mov     r1, sp
    movs    r2, #4
    ldr     r3, p_rom_write
    bl      call_r3
    pop     {r1}
3:  ldr     r3, [r5, #8]
    cmp     r3, #0
    beq     2f
    movs    r0, r4
    bl      call_r3
2:  pop     {r4, r5, r6}
    pop     {r0}
    bx      r0

install:
.Linstall:
    push    {r4, r5, r6, r7, lr}
    ldr     r4, p_table
    ldr     r5, [r4]                    @ what handles the V-blank now
    ldr     r6, p_entry
    cmp     r5, r6
    beq     3f
    ldr     r7, p_ime
    ldrh    r0, [r7]
    push    {r0}
    movs    r0, #0
    strh    r0, [r7]
.Lcopy:
    mov     r0, pc
    subs    r0, #.Lcopy + 4 - start
    ldr     r1, p_dest
    ldr     r2, p_length
1:  subs    r2, #4
    ldr     r3, [r0, r2]
    str     r3, [r1, r2]
    bne     1b
    adr     r2, p_original
    subs    r2, r0
    str     r5, [r1, r2]
    str     r6, [r4]
    pop     {r0}
    strh    r0, [r7]
3:  movs    r0, r5
    pop     {r4, r5, r6, r7}
    pop     {r1}
    bx      r1

@ r0: a slot -> its state, cleared the first time and after a boot
state_of:
    push    {r4, lr}
    movs    r4, r0
    ldr     r0, [r4, #0x0C]
    ldr     r1, [r4, #0x10]
    ldr     r2, [r0]
    cmp     r1, r2
    beq     2f
    ldr     r2, [r4, #0x14]
    movs    r3, #0
1:  subs    r2, #4
    str     r3, [r0, r2]
    bne     1b
    str     r1, [r0]
    movs    r1, #OFF >> 2
    lsls    r1, r1, #2
    ldr     r1, [r4, r1]
    str     r1, [r0, #4]
2:  pop     {r4}
    pop     {r1}
    bx      r1

hook:
    push    {r4, r5, r6, r7, lr}
    ldr     r0, p_gmain
    ldrh    r7, [r0, #0x1C]             @ gMain.intrCheck bit 0 clear: the main loop is parked
    ldr     r3, p_original
    bl      call_r3
    lsls    r7, r7, #31
    bne     3f
    ldr     r4, p_first
    movs    r5, #SLOTS
1:  ldr     r0, [r4]
    ldr     r1, p_magic
    cmp     r0, r1
    bne     2f
    movs    r0, r4
    bl      state_of
    ldr     r1, [r0, #4]
    cmp     r1, #0
    bne     2f
    ldr     r3, [r4, #4]
    bl      call_r3
2:  ldr     r0, p_stride
    adds    r4, r0
    subs    r5, #1
    bne     1b
3:  pop     {r4, r5, r6, r7}
    pop     {r0}
    bx      r0

call_r3:
    bx      r3

    .align 2
p_table:        .word 0
p_entry:        .word 0
p_dest:         .word 0
p_length:       .word 0
p_original:     .word 0
p_gmain:        .word 0
p_var_get:      .word 0
p_first:        .word 0
p_stride:       .word 0
p_rom_write:    .word 0
p_ime:          .word 0x04000208
p_var_result:   .word VAR_RESULT
p_magic:        .word 0x444D4B50        @ "PKMD"
