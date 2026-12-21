// Thumb sources for 4.07 multi-room room_information & live field-bounds navigation:
// 1. .skip_room_info_bounds at 0x0175820a: bypasses sqc_field_bounds::load_from_country_info's
//    room_information override so exact <field bounds=...> rectangles always drive Shop -> Expand
//    and act_of_expanding while <country room_information=...> populates country+892 for all-room
//    (same-room and cross-room) zone navigation and room availability checks.
// 2. .zone_hook at 0x011dc3a4, .zone_relay at 0x0212e6e4, and .zone_fallback at 0x02f43000:
//    generalizes 0010-room0-bounds to any active room (r5 == [game, #668]) as a zero-latency
//    in-session fallback on a room-map miss before the next XML refresh reparses country+892.
.syntax unified
.thumb

.section .skip_room_info_bounds, "ax", %progbits
    b.w skip_room_info_bounds_target

.section .zone_hook, "ax", %progbits
    b.w zone_relay

.section .zone_relay, "ax", %progbits
.thumb_func
zone_relay:
    b.w active_room_bounds_fallback

.section .zone_fallback, "ax", %progbits
.thumb_func
active_room_bounds_fallback:
    // r0 = native room-map result, r5 = target room, r8 = the bound key (std::string*).
    mov r4, r0
    cbnz r4, .Lreturn
    ldr r0, [r8]
    ldr r1, [r0, #-12]
    cmp r1, #7
    blo .Lreturn
    ldm r0, {r1, r2}
    ldr r3, =0x657a6973  // "size"
    cmp r1, r3
    bne .Lreturn
    lsls r2, r2, #8      // drop byte 7, keep bytes 4..6 ("_x_") in top 24 bits
    ldr r3, =0x5f785f00  // "\0_x_"
    cmp r2, r3
    bne .Lreturn

    // Use the live field bounds queried by the expansion shop only when
    // target room (r5) matches the currently loaded room ([game, #668]).
    ldr r12, .Lgame_offset
.Lgame_pc:
    add r12, pc
    blx r12
    cbz r0, .Lreturn
    ldr r1, [r0, #668]
    cmp r1, r5
    bne .Lreturn
    ldr r6, [r0, #40]
    cbz r6, .Lreturn
    sub sp, #48
    mov r0, sp
    ldr r12, .Lconstruct_offset
.Lconstruct_pc:
    add r12, pc
    blx r12
    mov r0, r6
    mov r1, r8
    mov r2, sp
    ldr r12, .Llookup_offset
.Llookup_pc:
    add r12, pc
    blx r12
    cbz r0, .Ldestroy
    ldr r0, [sp, #12]
    ldr r1, [sp, #16]
    cmp r0, #0
    it gt
    cmpgt r1, #0
    it gt
    movgt r4, #1
.Ldestroy:
    mov r0, sp
    ldr r12, .Ldestroy_offset
.Ldestroy_pc:
    add r12, pc
    blx r12
    add sp, #48
.Lreturn:
    ldr r12, .Lreturn_offset
.Lreturn_pc:
    add r12, pc
    bx r12
.balign 4
.Lgame_offset:      .word 0x00c16f69 - (.Lgame_pc + 4)
.Lconstruct_offset: .word 0x01a43ddd - (.Lconstruct_pc + 4)
.Llookup_offset:    .word 0x019d9045 - (.Llookup_pc + 4)
.Ldestroy_offset:   .word 0x01a44195 - (.Ldestroy_pc + 4)
.Lreturn_offset:    .word 0x011dc461 - (.Lreturn_pc + 4)
.ltorg
