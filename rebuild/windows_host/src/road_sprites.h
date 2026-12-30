#pragma once
#include "bus.h"
#include "decode.h"

// sqc_city_field::vfunc[22] iterates a vector of visible objects. Only
// consecutive plain sqc_road_base objects in the normal field pass have
// an empty temporary tool result, single atlas cell and no live references
// to adjust between draws. Stop *before* any other object.
struct RoadSprites : GuestFields {
    using Registers = array<u32, 16>;
    static constexpr u32 entry = 0x14f1bc2, resume = 0x17540fc;
    static constexpr u32 atlas = 0x2b42330;
    static void install(Bus& b, u32 base, bool compare) {
        struct Site {
            u32 start, size, crc;
        };
        constexpr Site sites[] = {
            {0x17541fe, 184, 0xc5868361}, {0x1753a9a, 62, 0x41f64d5f},  {0x1753f98, 478, 0x955ebbbb},
            {0x18fded4, 72, 0x333afd63},  {0x140b7b4, 12, 0xfbd0b5a0},  {0x140b87e, 36, 0x2245ef16},
            {atlas, 112, 0x2afa8342},     {entry, 96, 0x061a4e9c},      {0x14f1cb8, 388, 0x10349057},
            {0x14f1e3c, 36, 0x649fa0bc},  {0x14f1e60, 136, 0x9e000c7e}, {0x18fed10, 14, 0xbb72d096},
            {0x1a35484, 832, 0xc010c802}, {0x19deda0, 8, 0x9b3b0f7f},   {0x16bcf24, 420, 0x85c97c1c},
            {0x16bd0c8, 26, 0xe246273b},  {0x1c27b4c, 28, 0xc60e2b40},  {0x1e219e4, 308, 0xb804d847},
            {0x1e21094, 36, 0x6bb56b71},  {0x1e14584, 56, 0xdb47afad},  {0x19bb560, 40, 0x42b94d12},
            {0x19bb680, 12, 0x46537acf},  {0x1e145c2, 64, 0x2c6e828e},  {0x22069c8, 84, 0x929cc5a1},
        };
        for (auto [pc, n, crc] : sites)
            check(guestBytesMatch(b.require(base + pc, n, RX), n, crc),
                  "unknown road traversal at " + hex32(pc));
        if (compare) {
            b.thumbTrap(base + entry, 84);
            b.thumbTrap(base + resume, 85);
        }
    }
    // The first road still traverses all original checks. At its final
    // quad, recover the outer iterator only for the exact single-cell chain.
    // Reuse that SVC, never trap each road just to ask if it is supported.
    static bool caller(Bus& b, u32 base, const Registers& quad, Registers& r) {
        if (quad[13] < TOP - 0x100000 || quad[13] > TOP - 996 || quad[7] != quad[13] + 120) return false;
        const u32 sp = quad[13] + 504;
        auto p = at(b, quad[13], 0, 996);
        if (!p) return false;
        p += 504;
        if (word(p - 220) != base + 0x14f1d5b || word(p - 224) != sp - 48 ||
            word(p - 380) != base + 0x1f31d0d || word(p - 384) != sp - 312 ||
            word(p - 308) != base + 0x1e21beb || word(p - 312) != sp - 224 ||
            word(p - 44) != base + 0x14f1c05 || word(p - 48) != sp - 8 || word(p - 4) != base + resume + 1 ||
            word(p - 8) != sp + 968)
            return false;
        r[13] = sp;
        r[14] = word(p - 4);
        r[0] = r[8] = word(p - 32);
        r[9] = word(p - 28);
        r[11] = word(p - 24);
        r[1] = r[10] = word(p - 68);
        r[2] = word(p + 92);
        r[3] = sp + 472;
        r[4] = word(p - 20);
        r[5] = word(p - 16);
        r[6] = word(p - 12);
        return true;
    }
    static void original(Bus& b, Registers& r) {
        // The entry trap replaced push {r4,r5,r6,r7,lr}.
        r[13] -= 20;
        for (u32 i = 0; i < 4; ++i) b.store(r[13] + i * 4, r[4 + i]);
        b.store(r[13] + 16, r[14]);
    }
    u32 cursor{}, end{}, excluded{};
    const u8* table{};
    float dx{}, dy{};

    bool open(Bus& b, u32 base, const Registers& r) {
        const u32 sp = r[13];
        if (r[14] != base + resume + 1 || r[6] != base + entry + 1 || r[0] != r[8] || r[0] != r[11] ||
            r[1] != r[10] || r[2] < 1000 || r[3] != sp + 472 || r[4] != sp + 208 || r[5] != sp + 128)
            return false;
        auto stack = at(b, sp, 0, 492);
        auto field = at(b, r[9], 0, 2080);
        auto view = at(b, r[2] - 1000, 0, 1200);
        if (!stack || !field || !view || word(field) != base + 0x2cef93c || word(view) != base + 0x2ceb230 ||
            word(view + 1000) != base + 0x2ceb454 || word(stack + 92) != r[2] ||
            word(stack + 80) != sp + 228 || field[109] || field[110] || !field[429] || word(field + 1908) ||
            stack[477] != 1 || stack[488] != 1)
            return false;
        // Require the same empty object state that the guest constructs
        // and destroys on each iteration, including the empty COW string.
        auto state = at(b, word(field + 100), 0, 24);
        if (!state || word(state + 20) || word(stack + 208) || word(stack + 212) ||
            word(stack + 216) != UINT32_MAX || word(stack + 220) != UINT32_MAX || word(stack + 224) != 6 ||
            word(stack + 228) != base + 0x2f3f8d8 || (word(stack + 232) & 0xffffff))
            return false;
        if (auto filter = word(field + 2076)) {
            const auto p = at(b, filter, 0, 52);
            if (!p || word(p) != base + 0x2d01054) return false;
            excluded = word(p + 48);
        }
        cursor = word(stack + 96);
        end = word(stack + 84);
        auto list = at(b, cursor, 0, end - cursor);
        if (end <= cursor || !list || end - cursor > 1048576 || ((end | cursor) & 3) || word(list) != r[0])
            return false;
        if (!(b.load<u8>(base + 0x2e810c4) & 1) || b.load<float>(base + 0x2e810bc) != 50.f ||
            b.load<float>(base + 0x2e810c0) != 25.f)
            return false;
        const float zoom = bit_cast<float>(word(view + 600));
        if (!(zoom > 0) || !isfinite(zoom)) return false;
        dx = bit_cast<float>(word(view + 1192)) / zoom;
        dy = bit_cast<float>(word(view + 1196)) / zoom;
        table = at(b, base, atlas, 112);
        return table && isfinite(dx) && isfinite(dy);
    }
    bool visible(Bus& b, int id) const {
        auto node = excluded;
        for (int i = 0; node && i < 64; ++i) {
            auto p = at(b, node, 0, 20);
            if (!p || int32_t(word(p + 16)) == id) return false;
            node = word(p + (int32_t(word(p + 16)) < id ? 12 : 8));
        }
        return !node;
    }
    template <class Packet> u32 geometry(Bus& b, u32 base, Packet& out) const {
        const auto p = at(b, out.item, 0, 445);
        if (!p || word(p) != base + 0x2cb3074 || p[444] || !visible(b, int32_t(word(p + 20)))) return 0;
        const u32 direction = word(p + 440) == 1000 ? 0 : word(p + 440);
        if (direction > 22 || !((0x7ef007u >> direction) & 1)) return 0;
        u32 cell = UINT32_MAX;
        for (u32 i = 0; i < 14; i++)
            if (word(table + i * 8) == direction) cell = word(table + i * 8 + 4);
        if (cell >= 25) return 0;
        const int x = int32_t(word(p + 24)), y = int32_t(word(p + 28));
        if (x < -4096 || x > 4096 || y < -4096 || y > 4096) return 0;
        // Round the isometric ordinate to an even integer towards zero
        // before applying the view offset. Preserve the ARM subtraction order.
        const float left = (float((x + y) * 50) - dx) - 3.f;
        const float bottom = (float((y - x) * 25 / 2 * 2) - dy - float((x - y) % 2)) - 29.f;
        const float right = left + 108.f, top = bottom + 54.f;
        const float u = float(cell % 5 * 108) / 512.f, v = float(cell / 5 * 54) / 512.f;
        const float u1 = u + 108.f / 512.f, v1 = v + 54.f / 512.f;
        out.xy = {left, top, left, bottom, right, top, right, bottom};
        out.uv = {u, v, u, v1, u1, v, u1, v1};
        return word(p + 432);
    }
};
