.syntax unified
.arch armv7-a
.fpu vfpv3
.text
.arm
.global _start
_start:
    mov r0, #21
    adr r3, .Ltwice
    orr r3, r3, #1
    blx r3
    svc #4
    udf #0
.thumb
.Ltwice:
    adds r0, r0, r0
    bx lr

.org 0x40
.thumb_func
outer:
    push {r4, r5, r6, lr}
    mov r5, r0
    movs r4, #42
    vmov s4, r4
    adr.w r1, init
    orr r1, r1, #1
    bl once_stub
    cbnz r0, .Lbad
    cmp r4, #42
    bne .Lbad
    vmov r6, s4
    cmp r6, #42
    bne .Lbad
    ldr r0, [r5, #4]
    pop {r4, r5, r6, pc}
.Lbad:
    udf #1
.thumb_func
once_stub:
    svc #1
    bx lr

.org 0x80
.thumb_func
init:
    push {r4, r5, r6, r7, r8, lr}
    movs r4, #99
    vmov s4, r4
    bl tid_stub
    movw r1, #0x1000
    movt r1, #0x3000
    str r0, [r1, #4]
    pop {r4, r5, r6, r7, r8, pc}
.thumb_func
tid_stub:
    svc #2
    bx lr

.org 0xc0
.thumb_func
return_trap:
    svc #3
    udf #2

.org 0x100
.thumb_func
exclusive:
    movs r3, #0
    dmb sy
.Lretry:
    adds r3, #1
    ldrex r1, [r0]
    cmp r3, #1
    bne 1f
    svc #26
1:
    adds r1, #1
    strex r2, r1, [r0]
    cmp r2, #0
    bne .Lretry
    dmb sy
    ldr r0, [r0]
    bx lr

.org 0x140
.thumb_func
invalid_store:
    str r1, [r0]
    bx lr
.org 0x160
.thumb_func
spin:
    b .
.org 0x180
.thumb_func
unknown:
    svc #123
    bx lr

.org 0x1a0
.thumb_func
probe_word:
    ldr r0, [r0]
    bx lr

.org 0x1c0
.thumb_func
probe_store:
    str r1, [r0]
    bx lr

.org 0x1d0
.thumb_func
contended_increment:
    str r0, [r1]
    dmb sy
2:  ldr r3, [r2]
    cmp r3, #0
    beq 2b
    movw r1, #8000
1:  ldrex r2, [r0]
    adds r2, #1
    strex r3, r2, [r0]
    cmp r3, #0
    bne 1b
    subs r1, #1
    bne 1b
    dmb sy
    bx lr

// Hot, non-blocking import leaves. Keep the 32-bit pointers entirely inside
// the guest. No changes to the library or its instruction stream.
.org 0x200
.thumb_func
local_strcmp:
1:  ldrb r2, [r0], #1
    ldrb r3, [r1], #1
    cmp r2, r3
    bne 2f
    cmp r2, #0
    bne 1b
2:  subs r0, r2, r3
    bx lr

.org 0x240
.thumb_func
local_strlen:
    mov r1, r0
1:  ldrb r2, [r1], #1
    cmp r2, #0
    bne 1b
    subs r0, r1, r0
    subs r0, #1
    bx lr

.org 0x280
.thumb_func
local_memcmp:
    cmp r2, #64
    bhi .Lbulk
    cbz r2, 2f
    push {r4, lr}
1:  ldrb r3, [r0], #1
    ldrb r4, [r1], #1
    cmp r3, r4
    bne 3f
    subs r2, #1
    bne 1b
3:  subs r0, r3, r4
    pop {r4, pc}
2:  movs r0, #0
    bx lr
.org 0x2b0
.Lbulk:
    svc #7
    bx lr

// Keep tiny, frequent ABI leaves in translated code. No JIT reentry.
.org 0x2c0
.thumb_func
local_strcasecmp:
1:  ldrb r2, [r0], #1
    ldrb r3, [r1], #1
    cmp r2, r3
    bne 2f
    cmp r2, #0
    bne 1b
    movs r0, #0
    bx lr
2:  sub.w r12, r2, #65
    cmp r12, #25
    it ls
    addls r2, #32
    sub.w r12, r3, #65
    cmp r12, #25
    it ls
    addls r3, #32
    cmp r2, r3
    beq 1b
    subs r0, r2, r3
    bx lr

.org 0x300
.arch_extension idiv
.thumb_func
local_div:
    cbz r2, .Ldiverror
    cmn r2, #1
    bne 1f
    cmp.w r1, #0x80000000
    beq .Ldiverror
1:  sdiv r3, r1, r2
    mls r1, r3, r2, r1
    str r3, [r0]
    str r1, [r0, #4]
    bx lr
.org 0x320
.Ldiverror:
    svc #27
    udf #0

.org 0x340
.thumb_func
local_iswspace:
    cmp r0, #127
    bhi .Lwide
    cmp r0, #32
    beq 1f
    subs r0, #9
    cmp r0, #4
    bhi 2f
1:  movs r0, #1
    bx lr
2:  movs r0, #0
    bx lr
.org 0x360
.Lwide:
    svc #27
    bx lr

.org 0x380
.thumb_func
local___aeabi_memclr4:
    cbz r1, 2f
    cmp r1, #64
    bhi .Lclear
    orr.w r2, r0, r1
    tst r2, #3
    bne .Lclear
    movs r2, #0
1:  subs r1, #4
    str r2, [r0, r1]
    bne 1b
2:  bx lr
.org 0x3a0
.Lclear:
    svc #27
    bx lr

.org 0x3c0
.thumb_func
local___aeabi_memcpy8:
    cbz r2, 2f
    cmp r2, #64
    bhi .Lcopy
    orr.w r3, r0, r1
    orrs r3, r2
    tst r3, #3
    bne .Lcopy
    subs r3, r0, r1
    cmp r3, r2
    blo .Lcopy
    mov r3, r0
1:  ldr r12, [r1], #4
    str r12, [r3], #4
    subs r2, #4
    bne 1b
2:  bx lr
.org 0x400
.Lcopy:
    svc #27
    bx lr

// One foreground call. r0=view, r1=zoom, r2/r3=requested scroll (soft-float).
// Slots and the projection offset are checked by CityCamera::verify.
.org 0x410
.thumb_func
city_camera_commit:
    push {r2-r6, lr}            // aligned stack, requested point at sp
    mov r4, r0
    ldr r5, [r4]
    movs r2, #0
    ldr.w r3, [r5, #308]        // [77] zoom with native limits and inertia reset
    blx r3
    mov r0, r4
    mov r1, sp
    movs r2, #1
    ldr.w r3, [r5, #216]        // [54] clip scroll at the new zoom
    blx r3
    add.w r0, r4, #1192         // sret for the scene's pixel-aligned projection
    mov r1, r4
    ldr.w r3, [r5, #208]        // [52] read back the actual scroll
    blx r3
    mov r0, r4
    ldr.w r3, [r5, #324]        // [81] publish the consistent view
    blx r3
    pop {r2-r6, pc}
