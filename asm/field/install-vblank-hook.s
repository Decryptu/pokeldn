@ FIELD STUB: install the resident V-blank hook, carrying the hook with it.
@
@ A RAM script stages this into EWRAM one byte at a time and reaches it with `callnative`, so it runs
@ in the overworld when the player talks to the object the script is bound to. `save-loader.s` is the
@ other way to install the same hook, and the better one for anything large: it copies a payload out
@ of the save and the script does not grow with it. This one carries the hook in the script itself,
@ which is simpler when the hook is all there is.
@
@ THE HOOK IS DATA APPENDED AFTER THIS CODE, not three words written out by hand. An earlier version
@ wrote word 0, 1 and 2 and patched the rest, and when the hook grew from five words to fifteen the
@ installer was silently writing a third of it. The count comes from the builder and the words come
@ from the same symbol table the hook is assembled from, so the two cannot go out of step.
@
@ ORDER. The game's own handler goes back in the table before the copy, because another hook may be
@ running where this one goes, and the hook goes in last, so the table never names a half-written one.
@ The hook's tail branch is already the game's handler, so installing twice cannot chain it to itself.

    .thumb
    .align 2
    .global _start
_start:
    push    {r4, r5, r6, lr}
    ldr     r0, p_table_entry       @ &gIntrTable[4]
    ldr     r1, p_game              @ VBlankIntr, Thumb bit set
    str     r1, [r0]
    ldr     r2, p_hook_ptr          @ our hook, Thumb bit set
    ldr     r3, p_resident          @ where the hook goes
    adr     r4, .Lwords             @ and where it comes from, PC-relative
    ldr     r5, p_words
.Lcopy:
    ldr     r6, [r4]
    str     r6, [r3]
    add     r4, #4
    add     r3, #4
    sub     r5, #1
    bne     .Lcopy
    ldr     r4, p_counter
    mov     r5, #0
    str     r5, [r4]                @ the counter starts at zero
    str     r2, [r0]                @ install, last
    pop     {r4, r5, r6, pc}

    .align 2
    .global p_table_entry, p_hook_ptr, p_resident, p_counter, p_game, p_words
p_table_entry:  .word 0x03002730    @ gIntrTable[4] [docs/frlg_rom.md, The per-frame hook]
p_hook_ptr:     .word 0x03002B01    @ patched: where the hook will live, Thumb bit set
p_resident:     .word 0x03002B00    @ patched: the same, Thumb bit clear
p_counter:      .word 0x0203FC40    @ patched: the frame counter
p_game:         .word 0x0800071D    @ patched: VBlankIntr, Thumb bit set
p_words:        .word 5             @ patched: how many words the hook is

    .align 2
    .global _words
.Lwords:
_words:
    .word   0                       @ the builder appends the hook here
