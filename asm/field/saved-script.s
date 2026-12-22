@ FIELD STUB: goes on with the script Mystery Gift keeps in the save, from a script that no person carries
@ [pokeldn/frlg/gift/places.py]. It runs from ROM, by `callnative`. The saved script runs where it is
@ [script.c GetRamScript], as from the person it is bound to, so one that holds code of its own finds it.
@ `lock` and `faceplayer` act on gSelectedObjectEvent, which is still whoever was last talked to: it becomes
@ slot 15, which the player's house never fills. With no script in the save it returns, and the caller's script goes on.

    .syntax unified
    .text
    .thumb
    .global _start
    .thumb_func
_start:
    ldr     r0, p_selected
    movs    r1, #15
    strb    r1, [r0]
    ldr     r0, p_sb1ptr
    ldr     r0, [r0]
    ldr     r1, p_magic
    adds    r0, r0, r1
    ldrb    r1, [r0]
    cmp     r1, #51                         @ RAM_SCRIPT_MAGIC [script.c:12]
    bne     1f
    adds    r0, #4                          @ past magic, map group, map, object
    ldr     r1, p_setup
    bx      r1                              @ ScriptContext_SetupScript(script)
1:  bx      lr

    .align  2
    .global p_selected, p_sb1ptr, p_magic, p_setup
p_selected: .word 0x03004294                @ patched: gSelectedObjectEvent
p_sb1ptr:   .word 0x03004228                @ patched: &gSaveBlock1Ptr
p_magic:    .word 0x00003620                @ SaveBlock1 -> ramScript.data.magic
p_setup:    .word 0x0806D3D5                @ patched: ScriptContext_SetupScript, Thumb
