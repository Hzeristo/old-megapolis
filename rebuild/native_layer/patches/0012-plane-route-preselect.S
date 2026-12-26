// Thumb source for 4.07 New Airport passenger-plane route auto-preselection:
// 1. .plane_route_init_hook at 0x01142e18: inside
//    city_plane_transport_station_route_dlg::on_init_dialog (vfunc[52], unique
//    to New Airport passenger planes — buses, regional/international trains,
//    and cargo planes do not execute this vfunc). Replaces the call to
//    city_train_transport_station_route_dlg::on_init_dialog (0x011357b0) with
//    a call through .plane_route_init_relay to plane_route_preselect_on_init.
// 2. .plane_route_init_relay at 0x02050f78: 4-byte tail branch inside
//    unreachable LLVM .p2align zero padding (skipped by 0x02050f70: b 0x02050f80)
//    bridging 0x01142e18 (+15.05 MiB) to 0x02f44000 (+14.95 MiB).
// 3. .plane_route_preselect at 0x02f44000: runs the native train/base
//    on_init_dialog first, then selects up to m_vehicle->max_stops ([bus+52])
//    eligible neighbors (item->state == 1) in m_friends_list ([dlg+544]) using
//    the exact same state transitions as select_friend (0x01143230), updates
//    m_selected_count ([dlg+608]), and triggers vfunc[80] (update_ui) once.
.syntax unified
.thumb

.section .plane_route_init_hook, "ax", %progbits
    bl plane_route_init_relay

.section .plane_route_init_relay, "ax", %progbits
.thumb_func
plane_route_init_relay:
    b.w plane_route_preselect_on_init

.section .plane_route_preselect, "ax", %progbits
.thumb_func
plane_route_preselect_on_init:
    // r0 = city_plane_transport_station_route_dlg* this
    push {r4, r5, r6, lr}
    mov r4, r0

    // Run original city_train_transport_station_route_dlg::on_init_dialog(this).
    ldr r12, .Ltrain_init_offset
.Ltrain_init_pc:
    add r12, pc
    blx r12

    // Read m_vehicle ([this, #468]) and contract max_stops ([m_vehicle, #52]).
    ldr.w r0, [r4, #468]
    cbz r0, .Ldone
    ldr r5, [r0, #52]
    cmp r5, #0
    ble .Ldone

    // Guard against already-populated selection count ([this, #608]).
    ldr.w r6, [r4, #608]
    cmp r6, r5
    bge .Ldone

    // Iterate m_friends_list ([this, #544] = begin, [this, #548] = end),
    // vector of 8-byte boost::shared_ptr<route_friend_item>.
    ldrd r1, r2, [r4, #544]
    cmp r1, r2
    bhs .Ldone
    mov r12, r6

.Lloop:
    ldr r0, [r1]
    cbz r0, .Lnext
    ldr r3, [r0, #8]
    cmp r3, #1
    bne .Lnext
    movs r3, #1
    strb.w r3, [r0, #40]
    movs r3, #0
    str r3, [r0, #8]
    adds r6, #1
    cmp r6, r5
    bge .Lfinish_loop

.Lnext:
    adds r1, #8
    cmp r1, r2
    blo .Lloop

.Lfinish_loop:
    cmp r6, r12
    beq .Ldone
    str.w r6, [r4, #608]
    ldr r0, [r4]
    ldr.w r1, [r0, #320]
    mov r0, r4
    blx r1

.Ldone:
    pop {r4, r5, r6, pc}

.balign 4
.Ltrain_init_offset: .word 0x011357b1 - (.Ltrain_init_pc + 4)
