from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path


BASELINE_SHA256 = "6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310"

PATCH_SETS = {
    "fixed-lighthouse-barn-placement": (
        {
            "name": "finish-lighthouse-barn-tool-on-apply",
            "virtual_address": 0x1AA12EE,
            "file_offset": 0x1AA12EE,
            "original": bytes.fromhex("01 20 0a e0"),
            "replacement": bytes.fromhex("a5 f7 55 bd"),
            "reason": "After buy-tool setup, immediately confirm only the mayak barn tool.",
        },
        {
            "name": "use-the-lighthouse-site-in-the-native-command",
            "virtual_address": 0x1AB8F5C,
            "file_offset": 0x1AB8F5C,
            "original": bytes.fromhex("f6 f7 e6 ff"),
            "replacement": bytes.fromhex("63 f3 ae f1"),
            "reason": "Use the original mayak anchor for the barn command instead of validating its movable preview.",
        },
        {
            "name": "identify-the-mayak-barn-tool",
            "virtual_address": 0x16522A8,
            "file_offset": 0x16522A8,
            "original": bytes(40),
            # Test vfunc[13] against city_move_from_barn_tool and compare the
            # tool's type string with "mayak\0". Return the result in EQ.
            "replacement": bytes.fromhex(
                "20 68 40 6b 06 a1 06 4a 11 44 88 42 06 d1 61 68 08 68 04 4a "
                "90 42 01 d1 88 88 6b 28 70 47 00 bf cd 23 01 00 6d 61 79 61"
            ),
            "reason": "Scope automatic confirmation to mayak in the ordinary warehouse.",
        },
        {
            "name": "confirm-or-cancel-the-fixed-barn-tool",
            "virtual_address": 0x1A46D9C,
            "file_offset": 0x1A46D9C,
            "original": bytes(38),
            # Dispatch the built-in confirm action (0), or cancel (4) when
            # it cannot queue a command. Other items return from setup as usual.
            "replacement": bytes.fromhex(
                "0b f4 84 fa 0c d1 20 46 00 21 52 46 43 46 1d f4 73 fc 28 b9 "
                "20 46 04 21 52 46 43 46 1d f4 6c fc 01 20 5a f0 a3 ba"
            ),
            "reason": "Reuse the native barn command and tool teardown without a second click.",
        },
        {
            "name": "set-the-fixed-barn-coordinates",
            "virtual_address": 0x221C2BC,
            "file_offset": 0x221C2BC,
            "original": bytes(28),
            # r10 is the inventory type ID. The picked object's position is
            # read from offsets 24 and 28 when building the barn command.
            "replacement": bytes.fromhex(
                "43 f2 c9 0c e2 45 07 d1 d1 f8 00 c0 44 20 11 22 cc e9 06 02 "
                "01 20 70 47 93 f4 2a b6"
            ),
            "reason": "Fix item 12489 at (68,17); tail-call the usual placement validator for every other item.",
        },
    ),
    "skip-version2-repacker-branch": (
        {
            "name": "skip-version2-repacker-branch",
            "virtual_address": 0x1A3387E,
            "file_offset": 0x1A3387E,
            "original": bytes.fromhex("37 d1"),
            "replacement": bytes.fromhex("37 e0"),
            "reason": "diagnostic: skip the requested-version conditional gate at 0x1a3387e; 4.07 repacker_2 -> storage_container/open-section is statically located, but payload format and successful reader outcome remain unverified",
        },
    ),
    "force-read-binary-success": (
        {
            "name": "force-framework-read-binary-success",
            "virtual_address": 0x19EE220,
            "file_offset": 0x19EE220,
            "original": bytes.fromhex("20 b1"),
            "replacement": bytes.fromhex("ff e7"),
            "reason": "diagnostic: bypass framework_base error branch after read_binary_information and enter its normal continuation",
        },
    ),
}

PATCH_SETS["offline-gameplay"] = PATCH_SETS["fixed-lighthouse-barn-placement"] + (
    {
        "name": "combine-slot-bonuses-with-a-maximum",
        "virtual_address": 0x147AD7C,
        "file_offset": 0x147AD7C,
        "original": bytes.fromhex("41 69 0d 44"),
        "replacement": bytes.fromhex("d7 f1 a8 fa"),
        "reason": "Call the per-seat reward reducer while preserving the native group iteration and seat count.",
    },
    {
        "name": "take-the-largest-active-per-seat-bonus",
        "virtual_address": 0x16522D0,
        "file_offset": 0x16522D0,
        "original": bytes(10),
        # ldr r1,[r0,#20]; cmp r5,r1; it lt; movlt r5,r1; bx lr
        "replacement": bytes.fromhex("41 69 8d 42 b8 bf 0d 46 70 47"),
        "reason": "Multiple simultaneously active building groups supply one rate per visitor.",
    },
)

# See patches/0005-command-sync-deadline.S for the assembled Thumb source.
PATCH_SETS["command-sync-deadline"] = (
    {
        "name": "reserve-a-monotonic-timestamp-in-queue-nodes",
        "virtual_address": 0x1CBBFC0,
        "file_offset": 0x1CBBFC0,
        "original": bytes.fromhex("38 20"),
        "replacement": bytes.fromhex("40 20"),
        "reason": "Extend each native command-list node by 8 bytes.",
    },
    {
        "name": "stamp-new-queue-nodes",
        "virtual_address": 0x1CBC002,
        "file_offset": 0x1CBC002,
        "original": bytes.fromhex("48 46 bd e8 00 0b f0 bd"),
        "replacement": bytes.fromhex("60 f1 69 b1 00 bf 00 bf"),
        "reason": "Write a monotonic deadline after the native node constructor initializes all original fields.",
    },
    {
        "name": "record-enqueue-time-plus-300ms",
        "virtual_address": 0x221C2D8,
        "file_offset": 0x221C2D8,
        "original": bytes(22),
        "replacement": bytes.fromhex("09 f1 20 00 40 f2 2c 12 00 23 85 f6 85 f2 48 46 bd e8 00 0b f0 bd"),
        "reason": "Stamp the appended slot via the existing monotonic timer helper and return the native node.",
    },
    {
        "name": "compute-quiet-and-max-age-deadlines",
        "virtual_address": 0xE68CCC,
        "file_offset": 0xE68CCC,
        "original": bytes(24),
        "replacement": bytes.fromhex("c2 6d d2 e9 0e 3c 82 6d d2 e9 0e 12 11 f5 2f 71 28 bf 01 32 f4 f3 3e bb"),
        "reason": "Read last enqueue +300ms and compute first enqueue +1000ms with 64-bit carry.",
    },
    {
        "name": "arm-the-earlier-deadline",
        "virtual_address": 0x125D360,
        "file_offset": 0x125D360,
        "original": bytes(18),
        "replacement": bytes.fromhex("94 45 08 bf 8b 42 01 d2 19 46 62 46 c0 e9 06 12 70 47"),
        "reason": "Write the earlier 64-bit deadline into the normal sync timer.",
    },
    {
        "name": "schedule-after-inserting-a-command",
        "virtual_address": 0x1CB2226,
        "file_offset": 0x1CB2226,
        "original": bytes.fromhex("41 f2 88 32 00 23 ef f7 e0 fa"),
        "replacement": bytes.fromhex("b6 f5 51 d5 00 bf 00 bf 00 bf"),
        "reason": "Replace the resetting 5-second delay with the bounded debounce.",
    },
    {
        "name": "schedule-pending-commands-after-ack",
        "virtual_address": 0x1CB4CF2,
        "file_offset": 0x1CB4CF2,
        "original": bytes.fromhex("41 f2 88 32 00 23 ec f7 7a fd"),
        "replacement": bytes.fromhex("b3 f5 eb d7 00 bf 00 bf 00 bf"),
        "reason": "Keep the deadlines of queued commands across acknowledgement of the previous request.",
    },
    {
        "name": "schedule-after-restoring-the-queue",
        "virtual_address": 0x1CB5F46,
        "file_offset": 0x1CB5F46,
        "original": bytes.fromhex("41 f2 88 32 00 23 eb f7 50 fc"),
        "replacement": bytes.fromhex("b2 f5 c1 d6 00 bf 00 bf 00 bf"),
        "reason": "Use fresh monotonic timestamps on nodes loaded from the persistent request queue.",
    },
)
PATCH_SETS["offline-gameplay-low-latency"] = (
    PATCH_SETS["offline-gameplay"] + PATCH_SETS["command-sync-deadline"]
)

# See patches/0006-catalog-child-lookup.S for the assembled Thumb source.
PATCH_SETS["catalog-child-lookup"] = (
    {
        "name": "load-the-catalog-entry-at-the-matcher",
        "virtual_address": 0x1978B9A,
        "file_offset": 0x1978B9A,
        "original": bytes.fromhex("28 46"),
        "replacement": bytes.fromhex("70 69"),
        "reason": "Load the next entry when reusing the existing query string.",
    },
    {
        "name": "release-the-query-before-inserting-a-match",
        "virtual_address": 0x1978BA6,
        "file_offset": 0x1978BA6,
        "original": bytes.fromhex("8d f0 0f df"),
        "replacement": bytes.fromhex("e8 f1 6f f5"),
        "reason": "Keep the original exception cleanup for matching and insertion.",
    },
    {
        "name": "reuse-the-query-after-a-miss",
        "virtual_address": 0x1978C04,
        "file_offset": 0x1978C04,
        "original": bytes.fromhex("56 45 c2 d1"),
        "replacement": bytes.fromhex("e8 f1 42 b5"),
        "reason": "Continue matching with the live string, or release it when the catalog is exhausted.",
    },
    {
        "name": "catalog-query-relays",
        "virtual_address": 0x1F61688,
        "file_offset": 0x1F61688,
        "original": bytes(8),
        "replacement": bytes.fromhex("de f3 ba 94 de f3 c1 94"),
        "reason": "Reach the new executable segment using native relative branches.",
    },
)
PATCH_SETS["offline-gameplay-catalog-lookup"] = (
    PATCH_SETS["offline-gameplay-low-latency"] + PATCH_SETS["catalog-child-lookup"]
)
PATCH_SETS["offline-gameplay-extra-object-level-gate"] = PATCH_SETS["offline-gameplay-catalog-lookup"] + (
    {
        "name": "check-the-extra-object-level-gate-before-requirements",
        "virtual_address": 0x175CB72,
        "file_offset": 0x175CB72,
        "original": bytes.fromhex("48 46 21 46 53 46 3a f5 d4 d8 04 46 dd f8 18 90"),
        "replacement": bytes.fromhex("9e f0 51 9c 00 bf c3 f4 02 da 9e f0 4e 9c 00 bf"),
        "reason": "Use the native call frame for the context getter and requirement evaluator.",
    },
    {
        "name": "extra-object-level-gate-relays",
        "virtual_address": 0x1FFB418,
        "file_offset": 0x1FFB418,
        "original": bytes(8),
        "replacement": bytes.fromhex("45 f3 f2 95 45 f3 20 96"),
        "reason": "Reach the two extra-object gate entry points using relative branches.",
    },
)
PATCH_SETS["offline-gameplay-extra-object-room-scope"] = PATCH_SETS["offline-gameplay-extra-object-level-gate"] + (
    {
        "name": "advance-over-out-of-room-extra-objects",
        "virtual_address": 0x175CA90,
        "file_offset": 0x175CA90,
        "original": bytes.fromhex("40 f0 12 81"),
        "replacement": bytes.fromhex("d1 f1 26 9e"),
        "reason": "Use the already verified room to advance over consecutive out-of-room entries.",
    },
    {
        "name": "extra-object-room-scope-relay",
        "virtual_address": 0x212E6E0,
        "file_offset": 0x212E6E0,
        "original": bytes(4),
        "replacement": bytes.fromhex("13 f2 8e 94"),
        "reason": "Reach the room-scope code using a relative branch.",
    },
)
PATCH_SETS["offline-gameplay-lowland-bounds"] = PATCH_SETS["offline-gameplay-extra-object-room-scope"] + (
    {
        "name": "check-live-lowland-bounds-after-room-map-miss",
        "virtual_address": 0x11DC3A4,
        "file_offset": 0x11DC3A4,
        "original": bytes.fromhex("04 46 5b e0"),
        "replacement": bytes.fromhex("52 f3 9e 91"),
        "reason": "Use the current room's field bounds when Lowland is absent from the room map.",
    },
    {
        "name": "lowland-bounds-relay",
        "virtual_address": 0x212E6E4,
        "file_offset": 0x212E6E4,
        "original": bytes(4),
        "replacement": bytes.fromhex("14 f2 8c 94"),
        "reason": "Reach the Lowland fallback with relative Thumb branches.",
    },
)
PATCH_SETS["offline-gameplay-produce-button-layout"] = PATCH_SETS["offline-gameplay-lowland-bounds"] + (
    {
        "name": "produce-button-use-zero-offset-buy-rects",
        "virtual_address": 0x003306DC,
        "file_offset": 0x003306DC,
        "original": bytes.fromhex("28 c0 a4 02"),
        "replacement": bytes.fromhex("b0 c0 a4 02"),
        "reason": "Point produce_button (0x003309d0) to buy_button's (0, 0, 65/78, 24/30) rects so it fits its parent container hitbox instead of shifting up by 20 logical px.",
    },
    {
        "name": "require-material-plate-phone-y-8",
        "virtual_address": 0x0033B172,
        "file_offset": 0x0033B172,
        "original": bytes.fromhex("dd f8 28 05"),
        "replacement": bytes.fromhex("4f f0 82 40"),
        "reason": "Lift phone require_material_plate y from 3.0f to 8.0f so the plate cleanly frames the aligned Produce button.",
    },
    {
        "name": "require-material-plate-phone-cy-44",
        "virtual_address": 0x0033B186,
        "file_offset": 0x0033B186,
        "original": bytes.fromhex("dd f8 c8 04"),
        "replacement": bytes.fromhex("dd f8 68 04"),
        "reason": "Increase phone require_material_plate height from 39.0f to 44.0f ([sp, #1128]) so two-input cost text and icons sit cleanly above the Produce button with zero touching.",
    },
    {
        "name": "require-material-plate-tablet-y-20",
        "virtual_address": 0x0033B1A2,
        "file_offset": 0x0033B1A2,
        "original": bytes.fromhex("dd f8 e4 04"),
        "replacement": bytes.fromhex("dd f8 b8 04"),
        "reason": "Lift tablet require_material_plate y from 6.0f to 20.0f ([sp, #1208]) to align with tablet button container y=24.0f.",
    },
)
PATCH_SETS["offline-gameplay-room0-bounds"] = PATCH_SETS["offline-gameplay-produce-button-layout"]
PATCH_SETS["offline-gameplay-room-info-bounds"] = PATCH_SETS["offline-gameplay-room0-bounds"] + (
    {
        "name": "skip-room-information-field-bounds-override",
        "virtual_address": 0x0175820A,
        "file_offset": 0x0175820A,
        "original": bytes.fromhex("00 f0 fd 83"),
        "replacement": bytes.fromhex("00 f0 fd bb"),
        "reason": "Bypass sqc_field_bounds::load_from_country_info's room_information override so exact <field bounds=...> rectangles remain authoritative for Shop -> Expand while country+892 serves all-room navigation.",
    },
)
# See patches/0012-plane-route-preselect.S for the assembled Thumb source.
PATCH_SETS["offline-gameplay-plane-route-preselect"] = PATCH_SETS["offline-gameplay-room-info-bounds"] + (
    {
        "name": "hook-plane-route-dialog-on-init",
        "virtual_address": 0x01142E18,
        "file_offset": 0x01142E18,
        "original": bytes.fromhex("f2 f7 ca fc"),
        "replacement": bytes.fromhex("0e f3 ae d0"),
        "reason": "Call plane_route_preselect_on_init via relay inside city_plane_transport_station_route_dlg::on_init_dialog (vfunc[52]).",
    },
    {
        "name": "plane-route-preselect-relay",
        "virtual_address": 0x02050F78,
        "file_offset": 0x02050F78,
        "original": bytes(4),
        "replacement": bytes.fromhex("f3 f2 42 90"),
        "reason": "Reach plane_route_preselect_on_init at 0x02f44000 with relative Thumb branches.",
    },
)
# See patches/0013-fast-texture-load.json for the in-place Thumb-2 edits.
PATCH_SETS["offline-gameplay-fast-texture-load"] = PATCH_SETS["offline-gameplay-plane-route-preselect"] + (
    {
        "name": "bypass-66ms-anim-texture-load-block",
        "virtual_address": 0x01E451AE,
        "file_offset": 0x01E451AE,
        "original": bytes.fromhex("9b f8 78 00"),
        "replacement": bytes.fromhex("4f f0 00 00"),
        "reason": "Replace ldrb.w r0, [r11, #120] with mov.w r0, #0 in sqc_resources_manager::process_memory_mgt so scrolling/inertia animations do not skip texture loading for 66ms.",
    },
    {
        "name": "bypass-200ms-need-reload-clear",
        "virtual_address": 0x01E4522E,
        "file_offset": 0x01E4522E,
        "original": bytes.fromhex("9b f8 b8 00"),
        "replacement": bytes.fromhex("4f f0 00 00"),
        "reason": "Replace ldrb.w r0, [r11, #184] with mov.w r0, #0 in sqc_resources_manager::process_memory_mgt so map panning does not clear the need_reload queue for 200ms.",
    },
    {
        "name": "bypass-1000ms-batch-load-throttle",
        "virtual_address": 0x01E45264,
        "file_offset": 0x01E45264,
        "original": bytes.fromhex("9b f8 a0 30"),
        "replacement": bytes.fromhex("4f f0 00 03"),
        "reason": "Replace ldrb.w r3, [r11, #160] with mov.w r3, #0 in sqc_resources_manager::process_memory_mgt so earth tiles batch-load up to the 33ms frame budget immediately instead of falling back to 1 texture/frame for 1000ms after every touch/scroll/zoom.",
    },
    {
        "name": "raise-downloader-early-exit-cap-to-16",
        "virtual_address": 0x01E43202,
        "file_offset": 0x01E43202,
        "original": bytes.fromhex("05 29"),
        "replacement": bytes.fromhex("10 29"),
        "reason": "Raise sqc_resources_downloader::tick early-exit active-request threshold from 5 to 16.",
    },
    {
        "name": "raise-downloader-earth-tile-concurrency-to-16",
        "virtual_address": 0x01E43228,
        "file_offset": 0x01E43228,
        "original": bytes.fromhex("4f f0 02 09"),
        "replacement": bytes.fromhex("4f f0 10 09"),
        "reason": "Raise sqc_resources_downloader::tick priority-0 (earth tile) concurrency limit from 2 to 16.",
    },
    {
        "name": "raise-downloader-normal-concurrency-to-16",
        "virtual_address": 0x01E43232,
        "file_offset": 0x01E43232,
        "original": bytes.fromhex("4f f0 05 09"),
        "replacement": bytes.fromhex("4f f0 10 09"),
        "reason": "Raise sqc_resources_downloader::tick non-zero priority concurrency limit from 5 to 16.",
    },
    {
        "name": "raise-downloader-empty-queue-cap-to-16",
        "virtual_address": 0x01E43238,
        "file_offset": 0x01E43238,
        "original": bytes.fromhex("4f f0 05 09"),
        "replacement": bytes.fromhex("4f f0 10 09"),
        "reason": "Raise sqc_resources_downloader::tick fallback concurrency limit from 5 to 16 for consistency.",
    },
)

# The build-ID note bytes remain in the first PT_LOAD. Reuse their PT_NOTE
# header slot, keeping the original program-header table size and layout.
CATALOG_LOOKUP_NOTE_HEADER_OFFSET = 52 + 4 * 32
CATALOG_LOOKUP_NOTE_HEADER = struct.pack("<8I", 4, 0x114, 0x114, 0x114, 0x24, 0x24, 4, 4)
CATALOG_LOOKUP_ADDRESS = 0x2F40000
CATALOG_LOOKUP_CODE = bytes.fromhex(
    "01 2d 0c bf 00 21 01 21 00 91 00 d0 70 47 c6 f6 db 94 00 98 56 45 0d d0 "
    "30 b1 df f8 08 c0 00 bf fc 44 60 47 77 8b a3 fe df f8 04 c0 fc 44 60 47 "
    "61 8b a3 fe 10 b1 58 46 c6 f6 c6 d4 df f8 04 c0 fc 44 60 47 c5 8b a3 fe"
)
EXTRA_OBJECT_GATE_ADDRESS = 0x2F41000
EXTRA_OBJECT_GATE_CODE = bytes.fromhex(
    "78 68 df f8 08 10 00 bf 79 44 01 e0 17 60 82 fe 88 42 40 d1 d8 f8 48 04 "
    "01 28 3c d1 70 6d d0 b3 45 f0 01 05 df f8 04 c0 fc 44 01 e0 4d bb 81 fe "
    "60 47"
) + bytes(46) + bytes.fromhex(
    "15 f0 01 0f 0c d0 25 f0 01 05 a0 b1 d0 f8 58 12 02 29 10 d0 c1 6c d8 f8 "
    "14 20 8a 42 0b dd 00 20 04 46 dd f8 18 90 df f8 08 c0 00 bf fc 44 01 e0 "
    "f3 ba 81 fe 60 47 48 46 21 46 08 f5 67 72 53 46 df f8 04 e0 fe 44 01 e0 "
    "d5 ba 81 fe df f8 04 c0 fc 44 01 e0 71 5c d5 fd 60 47"
)
EXTRA_OBJECT_ROOM_SCOPE_ADDRESS = 0x2F42000
EXTRA_OBJECT_ROOM_SCOPE_CODE = bytes.fromhex(
    "16 d0 79 68 df f8 58 c0 fc 44 61 45 16 d1 ba f1 00 0f 13 d0 d5 f8 50 22 "
    "0b f1 0c 0b 93 45 19 d0 db f8 00 10 89 68 81 42 0e d0 cb f8 08 60 f3 e7 "
    "df f8 04 c0 fc 44 60 47 5d aa 81 fe df f8 04 c0 fc 44 60 47 75 ac 81 fe "
    "df f8 04 c0 fc 44 60 47 0f aa 81 fe df f8 04 c0 fc 44 60 47 ed af 81 fe "
    "17 50 82 fe"
)
LOWLAND_BOUNDS_ADDRESS = 0x2F43000
LOWLAND_BOUNDS_CODE = bytes.fromhex(
    "04 46 9c bb 95 bb d8 f8 00 00 50 f8 0c 1c 08 29 2c d1 90 e8 06 00 1c 4b "
    "99 42 27 d1 1b 4b 9a 42 24 d1 df f8 50 c0 fc 44 e0 47 f8 b1 d0 f8 9c 12 "
    "e1 b9 86 6a d6 b1 8c b0 68 46 df f8 3c c0 fc 44 e0 47 30 46 41 46 6a 46 "
    "df f8 30 c0 fc 44 e0 47 30 b1 03 98 04 99 00 28 c8 bf 00 29 c8 bf 01 24 "
    "68 46 df f8 1c c0 fc 44 e0 47 0c b0 df f8 14 c0 fc 44 60 47 3f 3f cd fd "
    "9b 0d b0 fe f5 5f a9 fe 2b 11 b0 fe ed 93 29 fe 73 69 7a 65 5f 78 5f 35"
)
# See patches/0010-room0-bounds.S for the assembled Thumb source.
ROOM0_BOUNDS_CODE = bytes.fromhex(
    "04 46 a4 bb 9d bb d8 f8 00 00 50 f8 0c 1c 07 29 2d d3 90 e8 06 00 1d 4b "
    "99 42 28 d1 12 02 1c 4b 9a 42 24 d1 df f8 50 c0 fc 44 e0 47 f8 b1 d0 f8 "
    "9c 12 e1 b9 86 6a d6 b1 8c b0 68 46 df f8 3c c0 fc 44 e0 47 30 46 41 46 "
    "6a 46 df f8 34 c0 fc 44 e0 47 30 b1 03 98 04 99 00 28 c8 bf 00 29 c8 bf "
    "01 24 68 46 df f8 1c c0 fc 44 e0 47 0c b0 df f8 18 c0 fc 44 60 47 00 bf "
    "3d 3f cd fd 99 0d b0 fe f3 5f a9 fe 29 11 b0 fe eb 93 29 fe 73 69 7a 65 "
    "00 5f 78 5f"
)
# See patches/0011-room-info-field-bounds.S for the assembled Thumb source.
ACTIVE_ROOM_BOUNDS_CODE = bytes.fromhex(
    "04 46 a4 bb d8 f8 00 00 50 f8 0c 1c 07 29 2e d3 90 e8 06 00 1d 4b 99 42 "
    "29 d1 12 02 1c 4b 9a 42 25 d1 df f8 54 c0 fc 44 e0 47 00 b3 d0 f8 9c 12 "
    "a9 42 1c d1 86 6a d6 b1 8c b0 68 46 df f8 3c c0 fc 44 e0 47 30 46 41 46 "
    "6a 46 df f8 34 c0 fc 44 e0 47 30 b1 03 98 04 99 00 28 c8 bf 00 29 c8 bf "
    "01 24 68 46 df f8 1c c0 fc 44 e0 47 0c b0 df f8 18 c0 fc 44 60 47 00 bf "
    "3f 3f cd fd 99 0d b0 fe f3 5f a9 fe 29 11 b0 fe eb 93 29 fe 73 69 7a 65 "
    "00 5f 78 5f"
)
# See patches/0012-plane-route-preselect.S for the assembled Thumb source.
PLANE_ROUTE_PRESELECT_ADDRESS = 0x2F44000
PLANE_ROUTE_PRESELECT_CODE = bytes.fromhex(
    "70 b5 04 46 df f8 58 c0 fc 44 e0 47 d4 f8 d4 01 20 b3 45 6b 00 2d 21 dd "
    "d4 f8 60 62 ae 42 1d da d4 e9 88 12 91 42 19 d2 b4 46 08 68 50 b1 83 68 "
    "01 2b 07 d1 01 23 80 f8 28 30 00 23 83 60 01 36 ae 42 02 da 08 31 91 42 "
    "ef d3 66 45 06 d0 c4 f8 60 62 20 68 d0 f8 40 11 20 46 88 47 70 bd 00 bf "
    "a5 17 1f fe"
)


def append_catalog_lookup_code(
    data: bytearray, *, include_extra_object_gate: bool = False, include_room_scope: bool = False,
    include_lowland_bounds: bool = False, include_room0_bounds: bool = False,
    include_active_room_bounds: bool = False, include_plane_route_preselect: bool = False,
) -> list[dict]:
    offset = CATALOG_LOOKUP_NOTE_HEADER_OFFSET
    end = offset + len(CATALOG_LOOKUP_NOTE_HEADER)
    if data[offset:end] != CATALOG_LOOKUP_NOTE_HEADER:
        raise ValueError("catalog lookup expected the original build-ID note program header")
    alignment = 4096
    code_offset = (len(data) + alignment - 1) & -alignment
    payloads = [
        (
            "catalog-query-string-lifetime",
            CATALOG_LOOKUP_ADDRESS,
            CATALOG_LOOKUP_CODE,
            "Reuse the native string between misses without changing native matching or result order.",
        )
    ]
    if include_extra_object_gate or include_room_scope:
        payloads.append(
            (
                "early-level-gate-for-extra-object-requirements",
                EXTRA_OBJECT_GATE_ADDRESS,
                EXTRA_OBJECT_GATE_CODE,
                "Skip requirements only if the native AND gate already rejects the candidate.",
            )
        )
    if include_room_scope:
        payloads.append(
            (
                "advance-through-out-of-room-runs",
                EXTRA_OBJECT_ROOM_SCOPE_ADDRESS,
                EXTRA_OBJECT_ROOM_SCOPE_CODE,
                "Preserve each rejected entry's native bookkeeping and resume in original order.",
            )
        )
    if include_active_room_bounds:
        payloads.append(
            (
                "resolve-active-room-from-current-field-bounds",
                LOWLAND_BOUNDS_ADDRESS,
                ACTIVE_ROOM_BOUNDS_CODE,
                "Recognize any existing positive active-room size_x_* field bound on room-map miss.",
            )
        )
    elif include_room0_bounds:
        payloads.append(
            (
                "resolve-room0-from-current-field-bounds",
                LOWLAND_BOUNDS_ADDRESS,
                ROOM0_BOUNDS_CODE,
                "Recognize any existing positive Room-0 size_x_* field bound on room-map miss.",
            )
        )
    elif include_lowland_bounds:
        payloads.append(
            (
                "resolve-lowland-from-current-field-bounds",
                LOWLAND_BOUNDS_ADDRESS,
                LOWLAND_BOUNDS_CODE,
                "Recognize an existing positive Lowland bound in Room 0.",
            )
        )
    if include_plane_route_preselect:
        payloads.append(
            (
                "auto-preselect-new-airport-plane-route-friends",
                PLANE_ROUTE_PRESELECT_ADDRESS,
                PLANE_ROUTE_PRESELECT_CODE,
                "Auto-preselect up to max_stops eligible neighbors when opening New Airport passenger-plane route dialog.",
            )
        )
    _, last_address, last_code, _ = payloads[-1]
    size = last_address - CATALOG_LOOKUP_ADDRESS + len(last_code)
    header = struct.pack(
        "<8I", 1, code_offset, CATALOG_LOOKUP_ADDRESS, CATALOG_LOOKUP_ADDRESS, size, size, 5, alignment,
    )
    data[offset:end] = header
    data.extend(bytes(code_offset - len(data)))
    writes = [
        {
            "name": "map-the-catalog-lookup-code",
            "virtual_address": offset,
            "file_offset": offset,
            "original_bytes": CATALOG_LOOKUP_NOTE_HEADER.hex(" "),
            "replacement_bytes": header.hex(" "),
            "reason": "Map one additional read-execute segment for the lookup code.",
        },
    ]
    for name, address, code, reason in payloads:
        target_offset = code_offset + address - CATALOG_LOOKUP_ADDRESS
        data.extend(bytes(target_offset - len(data)))
        data.extend(code)
        writes.append(
            {
                "name": name,
                "virtual_address": address,
                "file_offset": target_offset,
                "original_bytes": "",
                "replacement_bytes": code.hex(" "),
                "reason": reason,
            }
        )
    return writes


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def patch_library(input_path: Path, output_path: Path, report_path: Path, patch_set: str) -> None:
    input_hash = sha256(input_path)
    if input_hash != BASELINE_SHA256:
        raise ValueError(f"unexpected input SHA-256: {input_hash}; expected baseline {BASELINE_SHA256}")

    data = bytearray(input_path.read_bytes())
    applied = []
    for patch in PATCH_SETS[patch_set]:
        offset = patch["file_offset"]
        original = patch["original"]
        replacement = patch["replacement"]
        actual = bytes(data[offset : offset + len(original)])
        if actual != original:
            raise ValueError(
                f"patch precondition failed at 0x{offset:x}: got {actual.hex(' ')}, expected {original.hex(' ')}"
            )
        if len(original) != len(replacement):
            raise ValueError(f"patch at 0x{offset:x} changes the file layout")
        data[offset : offset + len(replacement)] = replacement
        applied.append(
            {
                "name": patch["name"],
                "virtual_address": patch["virtual_address"],
                "file_offset": offset,
                "original_bytes": original.hex(" "),
                "replacement_bytes": replacement.hex(" "),
                "reason": patch["reason"],
            }
        )

    if patch_set in {
        "catalog-child-lookup",
        "offline-gameplay-catalog-lookup",
        "offline-gameplay-extra-object-level-gate",
        "offline-gameplay-extra-object-room-scope",
        "offline-gameplay-lowland-bounds",
        "offline-gameplay-produce-button-layout",
        "offline-gameplay-room0-bounds",
        "offline-gameplay-room-info-bounds",
        "offline-gameplay-plane-route-preselect",
        "offline-gameplay-fast-texture-load",
    }:
        applied.extend(
            append_catalog_lookup_code(
                data,
                include_extra_object_gate=patch_set == "offline-gameplay-extra-object-level-gate",
                include_room_scope=patch_set in {
                    "offline-gameplay-extra-object-room-scope",
                    "offline-gameplay-lowland-bounds",
                    "offline-gameplay-produce-button-layout",
                    "offline-gameplay-room0-bounds",
                    "offline-gameplay-room-info-bounds",
                    "offline-gameplay-plane-route-preselect",
                    "offline-gameplay-fast-texture-load",
                },
                include_lowland_bounds=patch_set in {
                    "offline-gameplay-lowland-bounds",
                    "offline-gameplay-produce-button-layout",
                },
                include_room0_bounds=patch_set == "offline-gameplay-room0-bounds",
                include_active_room_bounds=patch_set in {
                    "offline-gameplay-room-info-bounds",
                    "offline-gameplay-plane-route-preselect",
                    "offline-gameplay-fast-texture-load",
                },
                include_plane_route_preselect=patch_set in {
                    "offline-gameplay-plane-route-preselect",
                    "offline-gameplay-fast-texture-load",
                },
            )
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(data)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(
            {
                "input": str(input_path),
                "output": str(output_path),
                "input_sha256": input_hash,
                "output_sha256": sha256(output_path),
                "output_size": len(data),
                "patch_set": patch_set,
                "patches": applied,
                "status": (
                    "diagnostic_candidate"
                    if patch_set in {
                        "skip-version2-repacker-branch",
                        "force-read-binary-success",
                        "offline-gameplay-extra-object-level-gate",
                    }
                    else "feature_patch"
                ),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply a guarded patch to libaCity.so")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--patch-set", choices=sorted(PATCH_SETS), required=True)
    args = parser.parse_args()
    patch_library(args.input, args.output, args.report, args.patch_set)
    print(f"patched: {args.output}")
    print(f"report: {args.report}")


if __name__ == "__main__":
    main()

