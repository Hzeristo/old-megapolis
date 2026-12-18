.syntax unified
.thumb

// 4.07.22480, armeabi-v7a. VMAs and original bytes are in the patch ledger.
// Keep the query string alive across consecutive misses in the catalog walk.
// A match releases it at the original site before list insertion can throw.
// The original exception path from the matcher still sees a live query.

.section .child_lookup_match, "ax"
    ldr     r0, [r6, #20]

.section .child_lookup_release, "ax"
    bl      release_relay

.section .child_lookup_next, "ax"
    b.w     advance_relay

.section .child_lookup_relays, "ax"
.thumb_func
release_relay:
    b.w     release_after_match
.thumb_func
advance_relay:
    b.w     advance_child_lookup

.macro resume_at target
    ldr.w   r12, .Loffset\@
    .balign 4
.Ljump\@:
    add     r12, pc
    bx      r12
.Loffset\@:
    .word   \target - (.Ljump\@ + 4)
.endm

.section .child_lookup_body, "ax"
.thumb_func
release_after_match:
    cmp     r5, #1
    ite     eq
    moveq   r1, #0
    movne   r1, #1
    str     r1, [sp]                // unused word below native temporaries
    beq     1f
    bx      lr
1:
    b.w     destroy_query_string

.thumb_func
advance_child_lookup:
    ldr     r0, [sp]
    cmp     r6, r10
    beq     2f
    cbz     r0, 1f
    resume_at match_child
1:
    resume_at construct_query
2:
    cbz     r0, 3f
    mov     r0, r11
    bl      destroy_query_string
3:
    resume_at finish_child_lookup
