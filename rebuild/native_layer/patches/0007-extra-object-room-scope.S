.syntax unified
.thumb
.text

.macro resume target
    ldr.w r12, .Loffset\@
    .balign 4
.Lpc\@:
    add r12, pc
    bx r12
    .balign 4
.Loffset\@:
    .word \target - (0x02f42000 + .Lpc\@ - .text + 4)
.endm

// r0 is the room returned by the native context getter, and r1 is the
// candidate's room. The branch displacement at the original site is in the
// middle of the forced loop. On the unforced path the next entry can enter
// native cleanup before reaching the room check, so use the native advance.
advance_room:
    beq .Lsame_room
    ldr r1, [r7, #4]
    ldr.w r12, .Lcaller_offset
    .balign 4
.Lcaller_pc:
    add r12, pc
    cmp r1, r12
    bne .Lnative_advance
    cmp.w r10, #0
    beq .Lnative_advance
    ldr.w r2, [r5, #592]
.Lnext_candidate:
    add.w r11, r11, #12
    cmp r11, r2
    beq .Lfinish
    ldr.w r1, [r11]
    ldr r1, [r1, #8]
    cmp r1, r0
    beq .Lnext_in_room
    // The original loop zeroes this before rejecting the entry's room.
    str.w r6, [r11, #8]
    b .Lnext_candidate
.Lsame_room:
    resume 0x0175ca95
.Lnative_advance:
    resume 0x0175ccb9
.Lnext_in_room:
    resume 0x0175ca5f
.Lfinish:
    resume 0x0175d049
.Lcaller_offset:
    .word 0x01767023 - (0x02f42000 + .Lcaller_pc - .text + 4)
