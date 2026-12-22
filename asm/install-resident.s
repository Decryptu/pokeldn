@ CLI_RUN_BUFFER_SCRIPT payload: install a resident V-blank hook carried in this image.
@
@ Copies `length` bytes of THUMB code to `dest` (IWRAM, docs/frlg_rom.md "Where a payload can live")
@ and points gIntrTable[4] at the blob's entry. The hook then runs every frame until a soft reset.
@ Its p_original is already the cartridge's VBlankIntr: a second install, or one over another hook,
@ replaces what was there.
@
@ IME is cleared around the copy and the table write, so no V-blank runs a half-written hook.
@ The body is THUMB, half the size of ARM, so a hook has that much more of the 1024-byte buffer.
@
@ Image, offsets from _start, patched by buffer_script.build_install_resident:
@   0x000  b .Lcode
@   0x004  dest          where the blob goes, word aligned
@   0x008  length        bytes, a multiple of 4
@   0x00C  table         &gIntrTable[4]
@   0x010  entry_off     the hook's entry inside the blob
@   0x014  blob_off      where the blob starts in this image: the builder appends it after the code

    .arm
    .text
    .global _start
_start:
    b       .Lcode
.Ldest:     .word 0                 @ 0x004
.Llength:   .word 0                 @ 0x008
.Ltable:    .word 0                 @ 0x00C
.Lentry:    .word 0                 @ 0x010
.Lblobof:   .word 0                 @ 0x014

.Lcode:
    add     r3, pc, #1              @ pc reads .Lcode + 8: .Lthumb, THUMB bit set
    bx      r3

    .thumb
.Lthumb:
    push    {r4, r5, r6, r7, lr}
    mov     r7, r0                  @ &client->param
.Lhere:
    mov     r4, pc                  @ .Lhere + 4
    sub     r4, #.Lhere + 4 - _start
    ldr     r5, [r4, #0x04]         @ dest

    bl      .Lime_address
    ldrh    r6, [r3]                @ REG_IME, kept
    mov     r0, #0
    strh    r0, [r3]                @ no interrupts while the hook is half written

    ldr     r0, [r4, #0x0C]
    ldr     r1, [r0]                @ what handles V-blank now
    str     r1, [r7]                @ the answer: the handler found in the table

    ldr     r0, [r4, #0x08]         @ length, a multiple of 4
    ldr     r3, [r4, #0x14]
    add     r3, r4                  @ the blob
.Lcopy:
    sub     r0, #4
    bmi     .Lcopied
    ldr     r2, [r3, r0]
    str     r2, [r5, r0]
    b       .Lcopy
.Lcopied:
    ldr     r2, [r4, #0x10]
    add     r2, r5
    add     r2, #1                  @ our entry, THUMB bit set
    ldr     r0, [r4, #0x0C]
    str     r2, [r0]                @ gIntrTable[4], last

    bl      .Lime_address
    strh    r6, [r3]                @ REG_IME back
    mov     r0, #1                  @ done
    pop     {r4, r5, r6, r7}
    pop     {r3}
    bx      r3                      @ to the ARM caller

.Lime_address:                      @ r3 = REG_IME, 0x04000208
    mov     r3, #0x82
    lsl     r3, r3, #2
    mov     r2, #4
    lsl     r2, r2, #24
    add     r3, r2
    bx      lr

    .align 2
