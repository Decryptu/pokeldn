@ What a C compiler calls without being asked, for mods: division by the BIOS-free way, copies, calls through a register.
    .syntax unified
    .thumb

    .macro  function name
    .section .text.\name, "ax", %progbits
    .align  1
    .weak   \name
    .thumb_func
\name:
    .endm

    .section .text.uidiv, "ax", %progbits
    .align  1
    .weak   __aeabi_uidivmod, __aeabi_uidiv, __udivsi3
    .thumb_func
__aeabi_uidivmod:
    .thumb_func
__aeabi_uidiv:
    .thumb_func
__udivsi3:
    push    {r2, r3, r4, lr}
    movs    r2, #0
    movs    r3, #1
    cmp     r1, #0
    beq     4f
1:  lsrs    r4, r0, #1
    cmp     r1, r4
    bhi     2f
    lsls    r1, r1, #1
    lsls    r3, r3, #1
    b       1b
2:  cmp     r0, r1
    blo     3f
    subs    r0, r0, r1
    adds    r2, r2, r3
3:  lsrs    r1, r1, #1
    lsrs    r3, r3, #1
    bne     2b
4:  movs    r1, r0
    movs    r0, r2
    pop     {r2, r3, r4}
    pop     {r3}
    bx      r3

    .section .text.idiv, "ax", %progbits
    .align  1
    .weak   __aeabi_idivmod, __aeabi_idiv, __divsi3
    .thumb_func
__aeabi_idivmod:
    .thumb_func
__aeabi_idiv:
    .thumb_func
__divsi3:
    push    {r4, r5, lr}
    asrs    r4, r0, #31             @ the remainder's sign
    asrs    r5, r1, #31
    eors    r0, r4
    subs    r0, r0, r4
    eors    r1, r5
    subs    r1, r1, r5
    eors    r5, r4                  @ the quotient's
    bl      __aeabi_uidivmod
    eors    r0, r5
    subs    r0, r0, r5
    eors    r1, r4
    subs    r1, r1, r4
    pop     {r4, r5}
    pop     {r3}
    bx      r3

    .section .text.umodsi3, "ax", %progbits
    .align  1
    .weak   __umodsi3
    .thumb_func
__umodsi3:
    push    {lr}
    bl      __aeabi_uidivmod
    movs    r0, r1
    pop     {r3}
    bx      r3

    .section .text.modsi3, "ax", %progbits
    .align  1
    .weak   __modsi3
    .thumb_func
__modsi3:
    push    {lr}
    bl      __aeabi_idivmod
    movs    r0, r1
    pop     {r3}
    bx      r3

    .section .text.memcpy, "ax", %progbits
    .align  1
    .weak   memcpy, __aeabi_memcpy, __aeabi_memcpy4, __aeabi_memcpy8
    .thumb_func
memcpy:
    .thumb_func
__aeabi_memcpy:
    .thumb_func
__aeabi_memcpy4:
    .thumb_func
__aeabi_memcpy8:
    push    {r0, r4, lr}
    movs    r3, #0
    b       2f
1:  ldrb    r4, [r1, r3]
    strb    r4, [r0, r3]
    adds    r3, #1
2:  cmp     r3, r2
    blo     1b
    pop     {r0, r4}
    pop     {r3}
    bx      r3

    .section .text.memset, "ax", %progbits
    .align  1
    .weak   memset, __aeabi_memset, __aeabi_memset4, __aeabi_memset8, __aeabi_memclr, __aeabi_memclr4, __aeabi_memclr8
    .thumb_func
__aeabi_memclr:
    .thumb_func
__aeabi_memclr4:
    .thumb_func
__aeabi_memclr8:
    movs    r2, #0
    .thumb_func
__aeabi_memset:                     @ (to, bytes, value)
    .thumb_func
__aeabi_memset4:
    .thumb_func
__aeabi_memset8:
    movs    r3, r1
    movs    r1, r2
    movs    r2, r3
    .thumb_func
memset:                             @ (to, value, bytes)
    movs    r3, #0
    b       2f
1:  strb    r1, [r0, r3]
    adds    r3, #1
2:  cmp     r3, r2
    blo     1b
    bx      lr

    .irp    n, 0, 1, 2, 3, 4, 5, 6, 7
    function _call_via_r\n
    bx      r\n
    .endr
