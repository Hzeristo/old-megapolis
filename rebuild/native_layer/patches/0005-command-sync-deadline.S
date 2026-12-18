.syntax unified
.thumb

// 4.07.22480, armeabi-v7a. The ledger gives the section VMAs.
// native_arm_timer = 0x01ca17f1 (Thumb); schedule_tail is in .sync_schedule_tail.

.section .sync_stamp, "ax"
.thumb_func
stamp_pending_command:
    // Replacement epilogue for the list-node constructor. The allocation
    // grows from 56 to 64 bytes. Use the existing timer's 64-bit clock;
    // its store at +24 lands at node+56, beyond the original fields.
    add.w   r0, r9, #32
    movw    r2, #300
    movs    r3, #0
    bl      native_arm_timer
    mov     r0, r9
    pop.w   {r8, r9, r11}
    pop     {r4, r5, r6, r7, pc}

.section .sync_schedule, "ax"
.thumb_func
schedule_pending_commands:
    // Caller has checked that the pending list is nonempty. The links at
    // proxy+88/+92 point to the first and last nodes respectively.
    ldr     r2, [r0, #92]
    ldrd    r3, r12, [r2, #56]      // last enqueue + 300 ms
    ldr     r2, [r0, #88]
    ldrd    r1, r2, [r2, #56]
    adds.w  r1, r1, #700           // first enqueue + 1000 ms
    it      cs
    addcs   r2, #1
    b.w     schedule_tail

.section .sync_schedule_tail, "ax"
.thumb_func
schedule_tail:
    cmp     r12, r2
    it      eq
    cmpeq   r3, r1
    bhs     1f
    mov     r1, r3
    mov     r2, r12
1:
    strd    r1, r2, [r0, #24]      // min of the two absolute deadlines
    bx      lr

.section .sync_stamp_hook, "ax"
.thumb_func
stamp_hook:
    b.w     stamp_pending_command
    nop
    nop

.macro schedule_hook name
    .section .sync_\name, "ax"
    .thumb_func
    \name:
        bl  schedule_pending_commands
        nop
        nop
        nop
.endm

schedule_hook enqueue
schedule_hook acknowledge
schedule_hook restore
