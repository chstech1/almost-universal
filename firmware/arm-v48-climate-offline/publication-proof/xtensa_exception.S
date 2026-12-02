/* Synthetic QEMU exception observer. Return the cause and failing test instruction. */
.section .vectors,"ax",@progbits
.org 0x300
    rsr a6, exccause
    rsr a7, epc1
    rsr a8, excvaddr
    addi a4, a1, -32
    s32i a6, a4, 0
    s32i a7, a4, 4
    s32i a8, a4, 8
    movi.n a5, 12
    movi.n a3, 1
    movi.n a2, 4
    simcall
    movi a3, 125
    movi.n a2, 1
    simcall
