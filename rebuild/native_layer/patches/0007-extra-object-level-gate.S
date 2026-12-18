.syntax unified
.thumb
.text

// Megapolis 4.07.22480. Both original calls return to 0x175cb7c.
// Run the game-context getter at the native call site so its exception
// unwinding uses the native frame and original cleanup information.
.macro relative_address reg, target
    ldr.w \reg, .Loffset\@
    .balign 4
.Lpc\@:
    add \reg, pc
    b .Lloaded\@
    .balign 4
.Loffset\@:
    .word \target - (0x02f41000 + .Lpc\@ - .text + 4)
.Lloaded\@:
.endm

// At 0x175cb72 r5 = aligned native stack temporary, r6 = field, r8 = info.
// r9, r4 and r10 hold the existing requirement arguments.
prepare_requirement:
    ldr r0, [r7, #4]
    relative_address r1, 0x01767023
    cmp r0, r1
    bne .Lcall_requirement
    ldr.w r0, [r8, #1096]
    cmp r0, #1
    bne .Lcall_requirement
    ldr r0, [r6, #84]
    cbz r0, .Lcall_requirement
    orr r5, r5, #1
    relative_address r12, 0x0175cb79
    bx r12

// Both branches reach the native return address, with bit 0 of r5 identifying
// the context lookup. No handler, synthetic stack frame or mutable cache.
.org 96
after_call:
    tst r5, #1
    beq .Lresult
    bic r5, r5, #1
    cbz r0, .Lcall_requirement
    ldr.w r1, [r0, #600]
    cmp r1, #2
    beq .Lcall_requirement
    ldr r1, [r0, #76]
    ldr.w r2, [r8, #20]
    cmp r2, r1
    ble .Lcall_requirement
    movs r0, #0
.Lresult:
    mov r4, r0
    ldr.w r9, [sp, #24]
    relative_address r12, 0x0175cb83
    bx r12

.Lcall_requirement:
    mov r0, r9
    mov r1, r4
    add.w r2, r8, #924
    mov r3, r10
    relative_address lr, 0x0175cb7d
    relative_address r12, 0x00c96d25
    bx r12
