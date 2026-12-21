@ The compiler helpers Kanto 3D's THUMB code needs: nothing else is linked.

    .syntax unified
    .arm
    .text
    .align 2

@ r0 / r1 -> r0, remainder r1. Unsigned; x / 0 = 0.
    .global __aeabi_uidiv, __aeabi_uidivmod
    .type __aeabi_uidiv, %function
    .type __aeabi_uidivmod, %function
__aeabi_uidiv:
__aeabi_uidivmod:
    mov     r2, r1
    mov     r3, #0
    cmp     r1, #0
    moveq   r0, #0
    bxeq    lr
    mov     r12, #1
1:  cmp     r2, #0x80000000
    cmplo   r2, r0
    movlo   r2, r2, lsl #1
    movlo   r12, r12, lsl #1
    blo     1b
2:  cmp     r0, r2
    subhs   r0, r0, r2
    orrhs   r3, r3, r12
    mov     r2, r2, lsr #1
    movs    r12, r12, lsr #1
    bne     2b
    mov     r1, r0
    mov     r0, r3
    bx      lr

@ Signed, truncating; the remainder takes the dividend's sign.
    .global __aeabi_idiv, __aeabi_idivmod
    .type __aeabi_idiv, %function
    .type __aeabi_idivmod, %function
__aeabi_idiv:
__aeabi_idivmod:
    push    {r4, r5, lr}
    mov     r4, r0
    eor     r5, r0, r1
    cmp     r0, #0
    rsblt   r0, r0, #0
    cmp     r1, #0
    rsblt   r1, r1, #0
    bl      __aeabi_uidivmod
    cmp     r5, #0
    rsblt   r0, r0, #0
    cmp     r4, #0
    rsblt   r1, r1, #0
    pop     {r4, r5, lr}
    bx      lr

    .global __aeabi_memcpy, __aeabi_memcpy4, __aeabi_memcpy8
    .type __aeabi_memcpy, %function
    .type __aeabi_memcpy4, %function
    .type __aeabi_memcpy8, %function
__aeabi_memcpy:
__aeabi_memcpy4:
__aeabi_memcpy8:
    subs    r2, r2, #1
    ldrbhs  r3, [r1], #1
    strbhs  r3, [r0], #1
    bhi     __aeabi_memcpy
    bx      lr

    .global __aeabi_memclr, __aeabi_memclr4, __aeabi_memclr8
    .type __aeabi_memclr, %function
    .type __aeabi_memclr4, %function
    .type __aeabi_memclr8, %function
__aeabi_memclr:
__aeabi_memclr4:
__aeabi_memclr8:
    mov     r2, #0
1:  subs    r1, r1, #1
    strbhs  r2, [r0], #1
    bhi     1b
    bx      lr
