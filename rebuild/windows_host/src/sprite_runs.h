#pragma once
#include "bus.h"
#include "decode.h"
#include "road_sprites.h"

// Ordinary, resident SQI objects only. The iterator does not own GL state:
// submit() has the same acceptance/fallback boundary as a single SVC 44.
struct SpriteRuns : GuestFields {
    using Registers = array<u32, 16>;
    static constexpr u32 visit = 0x177718a, advance = 0x1777346;
    struct Packet {
        u32 image{}, item{}, position{}, sp{}, data{};
        u8 flags{};
        bool road{};
        array<float, 8> xy{};
        array<float, 8> uv = {0, 0, 0, 1, 1, 0, 1, 1};
        const u8* coords() const { return reinterpret_cast<const u8*>(xy.data()); }
        const u8* texcoords() const { return reinterpret_cast<const u8*>(uv.data()); }
    };
    bool enabled{}, compare{}, observed{};
    Packet pending{};
    u64 roadObjects{}, roadChecks{}, roadBatches{};
    u64 visits{}, batches{}, objects{}, checked{}, longest{}, misses{};
    enum Reject { Busy, Context, Vector, Material, Object, Residency, Surface, Geometry, Submit, Reasons };
    array<u64, Reasons> rejected{};
    Reject reason{};
    bool reject(Reject why) {
        reason = why;
        return false;
    }
    bool occupied() const { return pending.image != 0; }

    void install(Bus& b, u32 base, bool verify) {
        struct Site {
            u32 start, size, crc;
        };
        constexpr Site sites[] = {
            {0x17770e0, 880, 0x35aa1eec}, {0x1e21ccc, 348, 0xf3cf689d}, {0x1e21b30, 412, 0xd6660efb},
            {0x1e3e39a, 408, 0xc774bdbf}, {0x1e213a6, 24, 0xaf51ba4b},  {0x1e4cc4c, 6, 0x670f8c04},
            {0x1e220ea, 36, 0x0bbde125},  {0x1e1623c, 8, 0xc7ddfd36},   {0x1e218e4, 116, 0x48c0fc10},
            {0x1e7c918, 560, 0x9e045847}, {0x1f31ba4, 472, 0xeac1a39f}, {0x1f2765c, 24, 0x43a62521},
            {0x1f2308c, 92, 0x0c828d5f},  {0x1f232cc, 88, 0x5602b413},  {0x1f28068, 8, 0x5637f0f1},
            {0x1f2a522, 50, 0xffc6c55f},  {0x1f35e2c, 444, 0x4f5a50aa}, {0x1f35fe8, 368, 0xec218786},
            {0x1e21b18, 24, 0x7d8db29b},  {0x1e221c0, 4, 0xd64a0647},   {0x1f20916, 24, 0x3abfafda},
        };
        for (auto [pc, size, crc] : sites)
            check(guestBytesMatch(b.require(base + pc, size, RX), size, crc),
                  "unknown 4.07 sprite traversal " + hex32(pc));
        RoadSprites::install(b, base, verify);
        enabled = true;
        compare = verify;
        b.thumbTrap(base + visit, 82);
        if (compare) b.thumbTrap(base + advance, 83);
    }
    // On resident descriptors with no observers both resource touches
    // have the same two writes. Loads, evictions and observers stay on ARM.
    bool resident(Bus& b, u32 base, u32 obj, u32 batch, Packet& out) {
        auto sqi = at(b, obj, 0, 20);
        const u32 dimension = out.road ? 512 : 128;
        if (!sqi || word(sqi) != base + (out.road ? 0x2d2b510 : 0x2d2b5b8)) return reject(Object);
        auto manager = at(b, word(sqi + 4), 0, 66);
        auto desc = at(b, word(sqi + 12), 0, 52);
        auto data = b.locate(word(sqi + 16), 29, RW);
        if (!manager || word(manager) != base + 0x2d2a4d0 || !desc || word(desc) != base + 0x2d2a76c ||
            word(desc + 12) || !data || word(data) != base + 0x2d2b3c4 || word(data + 4) > 3 ||
            word(data + 16) != word(sqi + 12))
            return reject(Residency);
        out.flags = !out.road && manager[65] ? data[28] : u8(data[28] & 0xfc);
        const u32 state = word(desc + 16), rank = (state >> 16) & 0x3fff;
        if ((state & 0xc0000000u) != 0x80000000u || (out.road ? rank != 100 : rank < 0x2000 && rank >= 100) ||
            word(desc + 36) != dimension || word(desc + 40) != dimension || word(desc + 44) ||
            word(desc + 48))
            return reject(Geometry);
        reason = Surface;
        auto surface = at(b, word(data + 20), 0, 12);
        if (!surface || word(surface) != base + 0x2d37f1c) return false;
        auto image = at(b, word(surface + 8), 0, 61);
        if (!image || word(image) != base + 0x2d37a44 || word(image + 16) != batch ||
            word(image + 24) != bit_cast<u32>(float(dimension)) ||
            word(image + 28) != bit_cast<u32>(float(dimension)) || image[36] || word(image + 40) ||
            word(image + 48) != bit_cast<u32>(1.f) || image[60])
            return false;
        auto texture = at(b, word(image + 8), 0, 28);
        if (!texture || word(texture) != base + 0x2d3ab20 || word(texture + 8) != (out.road ? 0u : 3u) ||
            word(texture + 12) != dimension || word(texture + 16) != dimension || !word(texture + 24))
            return false;
        out.data = word(sqi + 16);
        out.image = word(surface + 8);
        return true;
    }
    struct Span {
        u32 batch{}, cursor{}, end{};
    };
    static Span context(Bus& b, u32 base, const Registers& r, RoadSprites* road) {
        auto stack = at(b, r[13], 0, 184);
        if (!stack) return {};
        auto ctx = at(b, road ? r[1] : word(stack + 4), 0, 84);
        if (!ctx || word(ctx) != base + 0x2ceb8e0 || word(ctx + 40) || word(ctx + 80) != bit_cast<u32>(1.f))
            return {};
        auto batch = at(b, word(ctx + 8), 0, 404);
        if (!batch || word(batch) != base + 0x2d37a8c || word(batch + 368) || word(batch + 376) ||
            batch[256] != unsigned(road != nullptr))
            return {};
        if (road) {
            if (!road->open(b, base, r)) return {};
            return {word(ctx + 8), road->cursor, road->end};
        }
        if (r[5] != r[13] + 88 || r[10] != 1 || word(stack + 176) || word(stack + 180)) return {};
        auto list = at(b, r[9], 40, 8);
        if (!list || word(list) > r[8]) return {};
        return {word(ctx + 8), r[8], word(list + 4)};
    }
    bool next(Bus& b, u32 base, u32 batch, RoadSprites* road, Packet& out) {
        if (road) {
            out.road = true;
            const auto sqi = road->geometry(b, base, out);
            if (!sqi) return reject(Geometry);
            return resident(b, base, sqi, batch, out);
        }
        const auto p = at(b, out.item, 0, 25);
        if (!p || (p[24] & 127) == 9) return reject(Material);
        if (!resident(b, base, word(p + 8), batch, out)) return false;
        const float x = bit_cast<float>(word(p)), y = bit_cast<float>(word(p + 4));
        if (!isfinite(x) || !isfinite(y) || abs(x) > 1e6f || abs(y) > 1e6f) return reject(Geometry);
        out.xy = {x, y + 128.f, x, y, x + 128.f, y + 128.f, x + 128.f, y};
        return true;
    }
    // Consume only a proven prefix. The original loop advances past the
    // last completed object. Rejection leaves the current item untouched.
    template <class Sink> void walk(Bus& b, u32 base, Registers& r, bool allowed, bool road, Sink&& submit) {
        if (!road || compare)
            check(r[15] == base + (road ? RoadSprites::entry : visit) + 2, "sprite run entry");
        ++visits;
        RoadSprites roads;
        auto path = road ? &roads : nullptr;
        const auto span = allowed ? context(b, base, r, path) : Span{};
        const auto [batch, cursor, end] = span;
        reason = !allowed ? Busy : !batch ? Context : Vector;
        u32 count = 0;
        if (batch && end > cursor && !((end | cursor) & 3) && end - cursor <= 1u << 20 &&
            at(b, cursor, 0, end - cursor)) {
            const auto begin = road && !compare ? cursor + 4 : cursor;
            for (u32 pos = begin; pos < end && count < 256; pos += 4) {
                Packet packet;
                packet.item = b.load<u32>(pos);
                packet.position = pos;
                packet.sp = r[13];
                if (!next(b, base, batch, path, packet)) break;
                if (compare) {
                    check(!occupied(), "nested sprite proof");
                    pending = packet;
                    observed = false;
                    break;
                }
                if (!submit(packet)) {
                    reason = Submit;
                    break;
                }
                b.store(packet.data + 4, 3u);
                b.store(packet.data + 28, packet.flags);
                if (road) {
                    // Only the outer loop's cursor changes. Its r8/r11 are
                    // dead at resume and reloaded on both outgoing paths.
                    b.store(r[13] + 96, pos);
                } else {
                    r[6] = packet.item;
                    r[8] = pos;
                }
                ++count;
            }
        }
        if (count) {
            ++batches;
            objects += count;
            if (road) {
                ++roadBatches;
                roadObjects += count;
            }
            longest = max<u64>(longest, count);
            if (!road) r[15] = base + advance;
        } else {
            if (!occupied()) {
                ++misses;
                ++rejected[reason];
            }
            if (road) {
                if (compare) RoadSprites::original(b, r);
            } else {
                r[6] = b.load<u32>(r[8]);
                r[15] = base + visit + 4;
            }
        }
    }
    void observe(Bus& b, u32 base, const Registers& r) {
        if (!occupied()) return;
        check(!observed && r[0] == pending.image && !r[3] && !b.load<u32>(r[13]) &&
                  !memcmp(b.require(r[1], 32, 4), pending.texcoords(), 32) &&
                  !memcmp(b.require(r[2], 32, 4), pending.coords(), 32),
              "sprite traversal packet mismatch");
        if (pending.road) {
            Registers caller{};
            RoadSprites road;
            check(RoadSprites::caller(b, base, r, caller) && caller[13] == pending.sp &&
                      caller[0] == pending.item && road.open(b, base, caller) &&
                      road.cursor == pending.position,
                  "road iterator reconstruction");
        }
        observed = true;
    }
    void finish(Bus& b, u32 base, Registers& r, bool road) {
        const auto pc = base + (road ? RoadSprites::resume : advance);
        check(compare && r[15] == pc + 2, "sprite traversal return");
        if (occupied()) {
            const bool same =
                road ? r[8] == pending.item && r[11] == pending.item &&
                           b.load<u32>(r[13] + 96) == pending.position
                     : r[5] == r[13] + 88 && r[6] == pending.item && r[8] == pending.position && r[10] == 1;
            check(observed && pending.road == road && same && r[13] == pending.sp &&
                      b.load<u32>(pending.data + 4) == 3 && b.load<u8>(pending.data + 28) == pending.flags,
                  "sprite traversal continuation mismatch");
            ++checked;
            if (road) ++roadChecks;
            pending = {};
        }
        r[0] = road ? b.load<u8>(r[9] + 109) : b.load<u32>(r[9] + 44);
        r[15] = pc + 4;
    }
    void report(bool complete) const {
        if (complete) check(!occupied(), "incomplete sprite traversal");
        printf("sprite runs visits=%llu batches=%llu objects=%llu checked=%llu longest=%llu misses=%llu "
               "roads=%llu road_batches=%llu road_checks=%llu\n",
               visits, batches, objects, checked, longest, misses, roadObjects, roadBatches, roadChecks);
        printf("sprite rejects busy=%llu context=%llu vector=%llu material=%llu object=%llu "
               "residency=%llu surface=%llu geometry=%llu submit=%llu\n",
               rejected[Busy], rejected[Context], rejected[Vector], rejected[Material], rejected[Object],
               rejected[Residency], rejected[Surface], rejected[Geometry], rejected[Submit]);
    }
};
