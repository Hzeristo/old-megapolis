#pragma once
#include "bus.h"
#include "decode.h"

// Fixed 4.07 traffic-manager scans. Visit candidates in guest order. Stop
// before a possible insertion or any unrecognised virtual dispatch. Neither
// the vector mutation nor the handling of a visible hit leaves the client.
struct CityScans : GuestFields {
    // A scan revisits the same building for many walkers. Retain validated
    // spans, never their contents. Region storage is stable for the machine
    // lifetime. Guest heap addresses can be recycled on any free.
    struct View {
        u32 start{}, size{};
        u64 generation{};
        const u8* data{};
    };
    static constexpr u32 viewBits = 14;
    vector<View> views;
    const u8* at(Bus& b, u32 p, u32 offset, u32 size) {
        if (!p || u64(p) + offset + size > (1ull << 32)) return nullptr;
        const u32 addr = p + offset;
        if (views.empty()) return b.locate(addr, size, 4);
        auto& record = views[(addr * 2654435761u) >> (32 - viewBits)];
        const u64 generation = addr >= Heap::BASE && addr < Heap::LIMIT ? b.freeCount : 0;
        if (record.start == addr && record.generation == generation && record.size >= size) return record.data;
        auto ptr = b.locate(addr, size, 4);
        if (ptr) record = {addr, size, generation, ptr};
        return ptr;
    }
    static constexpr u32 begin[3] = {0x164a726, 0x164aaba, 0x19dff34};
    static constexpr u32 next[3] = {0x164a7fc, 0x164ac10, 0x19dff42};
    static constexpr u32 timeBegin[2] = {0x19e21de, 0x19e257c};
    static constexpr u32 timeNext[2] = {0x19e227e, 0x19e261a};
    array<u64, 2> timers{}, timeChecks{};
    struct TimeCheck {
        u32 node{}, sp{}, slot{}, ref{}, count{};
        u64 value{};
    };
    array<TimeCheck, 2> timePending{};
    struct Box {
        u32 x, y, w, h;
    };
    struct PendingStep {
        u32 cursor{}, rest{}, sp{}, slot{}, a{}, b{};
    };
    array<PendingStep, 3> pending{};
    array<u64, 3> accepted{}, verified{}, fallback{}, groups{};
    bool compare{};
    void install(Bus& bus, u32 base, bool checking) {
        views.resize(1u << viewBits);
        struct Site {
            u32 start, size, crc;
        };
        static constexpr Site sites[] = {
            {0x0164a640, 696, 0x206774a0}, {0x0164a934, 928, 0x79358644}, {0x0149ad38, 140, 0x5c4936b5},
            {0x01a30a90, 84, 0xe9409c63},  {0x0140b7b4, 12, 0xfbd0b5a0},  {0x0140b87e, 4, 0x6632535c},
            {0x0140b896, 10, 0xa04dba16},  {0x01a302a4, 34, 0xd52ec5b4},  {0x01973980, 6, 0xd849490d},
            {0x013fac46, 14, 0x94ac7190},  {0x0196ee00, 4, 0xde8e3439},   {0x019dff08, 324, 0x24b8a6ec},
            {0x01a300ce, 36, 0x8c5501ae},  {0x0152eebc, 12, 0xd8c99eaa},  {0x0149172c, 4, 0xde8e3439},
            {0x0164b90c, 4, 0x6632535c},   {0x0140b87a, 4, 0xde8e3439},   {0x01414008, 4, 0x6632535c},
            {0x0164b914, 100, 0xd7ac3893}, {0x0164dd40, 128, 0x32074989}, {0x016548c8, 32, 0x10a71fe8},
            {0x019e21c4, 394, 0x914269d2}, {0x019e2550, 352, 0x5acc1915}, {0x0140b8b6, 6, 0x2fc03fb4}};
        for (auto [a, n, sum] : sites)
            check(guestBytesMatch(bus.require(base + a, n, RX), n, sum), "unexpected city scan at " + hex32(a));
        compare = checking;
        for (u32 i = 0; i < 3; ++i) {
            bus.thumbTrap(base + begin[i], u8(28 + i));
            if (compare) bus.thumbTrap(base + next[i], u8(31 + i));
        }
        for (u32 i = 0; i < 2; ++i) {
            bus.thumbTrap(base + timeBegin[i], u8(40 + i));
            if (compare) bus.thumbTrap(base + timeNext[i], u8(42 + i));
        }
    }
    static Box readBox(const u8* p) { return {word(p), word(p + 4), word(p + 8), word(p + 12)}; }
    optional<Box> bounds(Bus& b, u32 base, u32 obj, const u8* p = nullptr) {
        if (!p) p = at(b, obj, 0, 33);
        if (!p) return {};
        auto methods = at(b, word(p), 80, 416);
        if (!methods || word(methods) != base + 0x140b7b5 || word(methods + 4) != base + 0x140b7b9 ||
            word(methods + 8) != base + 0x140b7bd || word(methods + 200) != base + 0x140b87f)
            return {};
        const auto info = word(p + 16);
        const u8* attr = info ? at(b, info, 0, 268) : nullptr;
        if (info && !attr) return {};
        const auto model = attr ? word(attr + 264) : 0;
        optional<Box> custom;
        if (model) {
            auto node = at(b, model, 0, 4);
            if (!node) return {};
            auto fn = at(b, word(node), 8, 4);
            if (!fn) return {};
            if (word(fn) == base + 0x13fac47) {
                auto key = at(b, model, 96, 4);
                if (!key) return {};
                if (auto ptr = word(key)) {
                    auto box = at(b, ptr, 0, 16);
                    if (!box) return {};
                    custom = readBox(box);
                    if (int32_t(custom->w) >= 0 || int32_t(custom->h) >= 0) return custom;
                }
            } else if (word(fn) != base + 0x196ee01)
                return {};
        }
        if (word(methods + 412) != base + 0x1a30a91 || word(methods + 260) != base + 0x140b897 ||
            word(methods + 332) != base + 0x1a302a5)
            return {};
        Box box{word(p + 24), word(p + 28), 1, 1};
        if (custom) {
            box.x += custom->x;
            box.y += custom->y;
            box.w = 0u - custom->w;
            box.h = 0u - custom->h;
        } else if (attr) {
            const u32 packed = word(attr + 12);
            box.w = u32(int16_t(packed));
            box.h = u32(int16_t(packed >> 16));
            if (p[32]) swap(box.w, box.h);
        }
        return box;
    }
    static bool lt(u32 a, u32 b) { return int32_t(a) < int32_t(b); }
    // Moving objects expose either a spline box or the union of current
    // and previous positions, both relative to the same rectangle origin.
    optional<Box> walker(Bus& b, u32 base, u32 obj) {
        auto p = at(b, obj, 0, 52);
        if (!p) return {};
        auto fn = at(b, word(p), 116, 4);
        if (!fn) return {};
        auto x = word(p + 28), y = word(p + 32), w = word(p + 36), h = word(p + 40);
        Box box{x + word(p + 12), y + word(p + 16), w, h};
        if (word(fn) == base + 0x16548c9) return box;
        if (word(fn) != base + 0x164b915) return {};
        x += word(p + 44);
        y += word(p + 48);
        auto right = lt(box.x + w, x + w) ? x + w : box.x + w;
        auto bottom = lt(box.y + h, y + h) ? y + h : box.y + h;
        if (lt(x, box.x)) box.x = x;
        if (lt(y, box.y)) box.y = y;
        box.w = right - box.x;
        box.h = bottom - box.y;
        return box;
    }
    bool skipSpecial(Bus& b, u32 base, u32 obj, const u8* p, const u8* methods, bool point, const Box& car,
                     u32 sx, u32 sy, u32 mobile) {
        const u32 a = word(methods) - base, m = word(methods + 4) - base, z = word(methods + 8) - base;
        if (a == 0x152eebd) {
            if (!point) return true;
            if (m != 0x152eec1 || z != 0x152eec5) return false;
            auto child = at(b, word(p + 12), 0, 4);
            if (!child) return false;
            auto test = at(b, word(child), 276, 4);
            if (!test) return false;
            if (word(test) == base + 0x140b87b) return true;
            if (word(test) != base + 0x1414009) return false;
            auto pos = at(b, obj, 124, 8);
            if (!pos) return false;
            const auto x = word(pos) * sx, y = word(pos + 4) * sy, t = car.x + car.y;
            return lt(t, x + y) || lt(x + y + sx + sy - 2, t) || !lt(car.x, x + sx) || lt(car.y, y);
        }
        if (a != 0x149172d) return false;
        if (!point) return true;
        if (z != 0x140b7bd) return false;
        if (m == 0x140b7b9) return true;
        if (m != 0x164b90d) return false;
        auto u = walker(b, base, mobile), v = walker(b, base, obj);
        if (!u || !v) return false;
        // A potential overlap can invoke the guest type/name callback.
        return lt(u->x + u->y + u->w + u->h - 2, v->x + v->y) ||
               lt(v->x + v->y + v->w + v->h - 2, u->x + u->y) || !lt(v->y, u->y + u->h) ||
               !lt(u->x, v->x + v->w);
    }
    // Match ARM signed comparisons and 32-bit modular intermediate sums.
    static bool miss(Box box, const Box& car, u32 sx, u32 sy, u32 dx, u32 dy, bool point) {
        const u32 x = box.x * sx, y = box.y * sy;
        if (point)
            return box.w != 1 || box.h != 1 || lt(car.x, x) || lt(car.y, y) || !lt(car.y, y + sy) ||
                   !lt(car.x, x + sx);
        const u32 right = x + box.w * sx, bottom = y + box.h * sy;
        const u32 cx = car.x + car.w, cy = car.y + car.h;
        if (!lt(car.x, right) || !lt(y, cy)) return true;
        if (lt(x, cx) && lt(car.y, bottom)) return false;
        if (!lt(cx + cy - 2, x + y) && !lt(right + bottom - 2, car.x + car.y)) return false;
        return !lt(x + dx, cx) || !lt(car.y, bottom + dy);
    }
    void traffic(Bus& b, array<u32, 16>& r, u32 base, u32 k, bool owner) {
        const bool point = k == 1;
        auto& cursor = r[point ? 4 : 8];
        auto& left = r[point ? 9 : 5];
        auto row = owner && left && left <= 262144 && !(left & 3) ? at(b, cursor, 0, left) : nullptr;
        auto sp = at(b, r[13], 0, 80);
        auto scales = point ? at(b, r[8], 4, 8) : sp ? sp + 40 : nullptr;
        auto car = point ? at(b, r[10], 12, 8) : sp ? sp + 64 : nullptr;
        u32 n = 0;
        if (row && sp && scales && car) {
            const auto target = point ? Box{word(car), word(car + 4), 0, 0} : readBox(car);
            auto sx = word(scales + (point ? 0 : 4)), sy = word(scales + (point ? 4 : 0));
            for (; n < left; n += 4) {
                auto obj = word(row + n);
                auto item = at(b, obj, 0, 33);
                if (!item) break;
                auto methods = at(b, word(item), 80, 12);
                if (!methods) break;
                if (word(methods) == base + 0x140b7b5) {
                    auto box = bounds(b, base, obj, item);
                    if (!box || !miss(*box, target, sx, sy, word(sp + 32), word(sp + 28), point)) break;
                } else if (!skipSpecial(b, base, obj, item, methods, point, target, sx, sy, r[10]))
                    break;
                if (compare) {
                    pending[k] = {cursor, left - 4, r[13], word(sp + 24)};
                    n += 4;
                    break;
                }
            }
        }
        if (n) {
            ++groups[k];
            accepted[k] += n / 4;
            if (!compare) {
                cursor += n;
                left -= n;
                if (!point) r[9] = word(sp + 36);
                if (!left) {
                    r[15] = base + (point ? 0x164ac18 : 0x164a8b2);
                    return;
                }
            }
        }
        if (!compare || !n) ++fallback[k];
        r[point ? 11 : 6] = b.load<u32>(cursor);
        r[15] += 2;
    }
    void field(Bus& b, array<u32, 16>& r, u32 base, bool owner) {
        // Only the identity callback followed by two stores may be folded.
        // Bus stations and city hall have distinct callbacks.
        u32 n = 0;
        while (owner && r[5] != r[4] && n < 65536) {
            auto node = at(b, r[5], 0, 12);
            if (!node) break;
            const u32 obj = word(node + 8);
            auto p = at(b, obj, 0, 96);
            if (!p) break;
            auto vt = at(b, word(p), 436, 8);
            if (!vt || word(vt) != base + 0x1a300cf || word(vt + 4) != base + 0x1a300f1) break;
            auto dest = b.locate(obj + 88, 8, 2);
            if (!dest) break;
            ++n;
            if (compare) {
                pending[2] = {r[5], 0, r[13], obj, r[6], r[9]};
                break;
            }
            memcpy(dest, &r[6], 4);
            memcpy(dest + 4, &r[9], 4);
            r[5] = word(node);
        }
        if (n) ++groups[2];
        accepted[2] += n;
        if (!compare && r[5] == r[4]) {
            r[15] = base + 0x19dff48;
            return;
        }
        if (!compare || !n) ++fallback[2];
        r[0] = b.load<u32>(r[5] + 8);
    }
    // Field time scans. Let ARM perform every actual minimum update, match,
    // vector growth and custom getter. Only elide paired refcount operations
    // on known live objects when no other guest core is running.
    static bool ignoreTime(u64 value, u64 target, bool equal, bool found) {
        if (equal) return value != target;
        return int64_t(value) <= 0 || (value != 1 && found && value >= target);
    }
    void timeScan(Bus& b, array<u32, 16>& r, u32 base, u32 id, u32 svc, bool concurrent) {
        const u32 k = (svc - 40) & 1;
        const bool equal = k != 0;
        auto& node = r[equal ? 10 : 6];
        const auto last = r[equal ? 6 : 10];
        auto& test = timePending[k];
        const bool owner = id == MAIN_THREAD;
        if (svc >= 42) {
            check(compare && r[15] == base + timeNext[k] + 2, "bad field scan verifier");
            if (owner && test.node) {
                check(test.node == node && r[13] == test.sp &&
                          b.load<u32>(equal ? r[8] + 4 : r[9]) == test.slot &&
                          (equal || b.load<u64>(r[8]) == test.value) &&
                          (!test.ref || b.load<u32>(test.ref + 4) == test.count),
                      "field query mismatch");
                test = {};
                ++timeChecks[k];
            }
            node = b.load<u32>(node);
            if (equal) r[15] += 2;
            return;
        }
        check(r[15] == base + timeBegin[k] + 2 && !(owner && test.node), "bad field query");
        if (owner && !concurrent) {
            auto slot = b.load<u32>(equal ? r[8] + 4 : r[9]);
            auto target = equal ? (u64(r[9]) << 32 | r[11]) : b.load<u64>(r[8]);
            for (u32 i = 0; node != last && i < 65536; ++i) {
                auto link = at(b, node, 0, 16);
                if (!link) break;
                auto obj = at(b, word(link + 8), 0, 48);
                if (!obj) break;
                auto get = at(b, word(obj), 364, 4);
                if (!get || word(get) != base + 0x140b8b7) break;
                const u32 ref = word(link + 12);
                auto count = ref ? at(b, ref, 4, 4) : nullptr;
                if (ref && (!count || !word(count) || word(count) >= INT32_MAX)) break;
                u64 value;
                memcpy(&value, obj + 40, 8);
                if (!ignoreTime(value, target, equal, slot != 0)) break;
                ++timers[k];
                if (compare) {
                    test = {node, r[13], slot, ref, count ? word(count) : 0, target};
                    break;
                }
                node = word(link);
            }
            if (node == last) {
                r[15] = base + (equal ? 0x19e2622 : 0x19e2284);
                return;
            }
        }
        r[5] = b.load<u32>(node + 8);
        r[4] = b.load<u32>(node + 12);
        r[15] += 2;
    }
    void trap(Bus& b, array<u32, 16>& r, u32 base, u32 id, u32 svc) {
        const u32 k = (svc - 28) % 3;
        auto& test = pending[k];
        bool owner = id == MAIN_THREAD;
        if (svc <= 30) {
            check(r[15] == base + begin[k] + 2 && !(owner && test.cursor), "unexpected scan entry");
            if (k == 2)
                field(b, r, base, owner);
            else
                traffic(b, r, base, k, owner);
            return;
        }
        check(compare && r[15] == base + next[k] + 2, "scan verification gate");
        auto& cursor = r[k == 2 ? 5 : k == 1 ? 4 : 8];
        if (owner && test.cursor) {
            check(cursor == test.cursor && r[13] == test.sp, "unexpected scan exit");
            if (k == 2)
                check(b.load<u32>(cursor + 8) == test.slot && b.load<u32>(test.slot + 88) == test.a &&
                          b.load<u32>(test.slot + 92) == test.b,
                      "field update mismatch");
            else
                check(r[k == 1 ? 9 : 5] == test.rest && b.load<u32>(r[13] + 24) == test.slot,
                      "traffic insertion mismatch");
            test = {};
            ++verified[k];
        }
        if (k == 2)
            cursor = b.load<u32>(cursor);
        else {
            cursor += 4;
            r[15] += 2;
        }
    }
    void report() const {
        if (compare) check(accepted == verified && timers == timeChecks, "unfinished city scan comparison");
        printf("city accepted=%llu,%llu,%llu checked=%llu,%llu,%llu groups=%llu,%llu,%llu "
               "fallback=%llu,%llu,%llu timers=%llu,%llu time_checks=%llu,%llu\n",
               accepted[0], accepted[1], accepted[2], verified[0], verified[1], verified[2], groups[0],
               groups[1], groups[2], fallback[0], fallback[1], fallback[2], timers[0], timers[1], timeChecks[0],
               timeChecks[1]);
    }
};
