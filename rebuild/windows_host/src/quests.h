#pragma once
#include "bus.h"
#include "decode.h"

// 4.07 refreshes quest indexes on a local command and again on its
// acknowledgement. Keep both refreshes. Answer only distinct-type counts,
// existing counter locations and the area ID at one verified call site.
struct QuestQueries : GuestFields {
    static constexpr u32 scan = 0x135eab4, scanDone = 0x135eb52, epilogue = 0x135eb5c;
    static constexpr u32 counters = 0x135cf10, counterReturn = 0x135cf26;
    static constexpr u32 beginPass = 0x136568a, endPass = 0x13656fa;
    static constexpr u32 region = 0x135cecc, regionResult = 0x135ced6;
    static constexpr u32 frameworkSlot = 0x2f1471c;
    vector<u32> keys, previous;
    struct Membership {
        u32 last{}, count{};
    };
    unordered_map<string, Membership> categories;
    u32 passThread{}, passSp{}, providerId{}, rootId{};
    array<u64, 3> hits{}, checked{};
    u64 outside{};
    u64 rejected{}, misses{}, visits{}, elapsed{}, reused{};
    struct PendingCheck {
        u32 kind, sp, result;
    };
    map<u32, PendingCheck> pending;
    void install(Bus& bus, u32 base, bool compare) {
        struct Site {
            u32 start, size, crc;
        };
        static constexpr Site sites[] = {
            {0x0135ea84, 240, 0x12938c98}, {0x0135cf10, 214, 0x699ee8ad}, {0x0135cec4, 44, 0x77ecabe0},
            {0x0135cfda, 26, 0x30468a0c},  {0x019d9398, 236, 0xbfdb8e6e}, {0x019d949c, 122, 0x4a920f97},
            {0x019d9516, 244, 0x7bbef6a0}, {0x019d960a, 42, 0xd335ffce},  {0x01a43ddc, 96, 0x89f64735},
            {0x019d96fc, 134, 0x9dc3724c}, {0x01a44206, 4, 0x4dca001e},   {0x01a43da0, 4, 0x3ad1da4b},
            {0x0135edb8, 124, 0xb30e8280}, {0x01365670, 172, 0x8f263a3e}, {0x019775bc, 66, 0x3047b8ab},
            {0x01970a90, 38, 0xba44851a},  {0x0197cfc4, 162, 0xb5177945}, {0x019ec492, 38, 0x57ad44b8},
            {0x01cf5990, 12, 0x2123e1b6},  {0x0135ebec, 76, 0x8060029a},  {0x01354584, 84, 0x7e2d0f52},
            {0x0135ed08, 24, 0x792e9343},  {0x00c0ff8c, 10, 0x2135f137},  {0x019ea38c, 10, 0x1c860c57}};
        for (auto [at, n, crc] : sites)
            check(guestBytesMatch(bus.require(base + at, n, RX), n, crc),
                  "unknown quest query at " + hex32(at));
        bus.thumbTrap(base + scan, 17);
        bus.thumbTrap(base + counters, 18);
        bus.thumbTrap(base + beginPass, 19);
        bus.thumbTrap(base + endPass, 22);
        bus.thumbTrap(base + region, 23);
        bus.thumbTrap(base + regionResult, 24);
        if (compare) {
            bus.thumbTrap(base + scanDone, 20);
            bus.thumbTrap(base + counterReturn, 21);
        }
    }

    static optional<string_view> str(Bus& bus, u32 p) {
        if (p < 12) return nullopt;
        auto header = bus.locate(p - 12, 12, 4);
        if (!header) return nullopt;
        u32 len = word(header);
        if (len > 4096 || len > word(header + 4)) return nullopt;
        auto bytes = bus.locate(p, len + 1, 4);
        if (!bytes || bytes[len] || memchr(bytes, 0, len)) return nullopt;
        return string_view(reinterpret_cast<const char*>(bytes), len);
    }
    // Object info is indexed by signed type ID.
    static optional<u32> infoFor(Bus& bus, u32 root, u32 key) {
        u32 node = root;
        for (unsigned i = 0; node && i < 64; i++) {
            auto child = at(bus, node, 8, 16);
            if (!child) return nullopt;
            u32 id = word(child + 8);
            if (id == key) return word(child + 12);
            node = word(child + (int32_t(id) < int32_t(key) ? 4 : 0));
        }
        if (node) return nullopt;
        return 0;
    }
    bool classify(Bus& bus, u32 info, u32 key) {
        auto span = at(bus, info, 284, 8);
        if (!span) return false;
        auto first = word(span), end = word(span + 4);
        if (end == first) return true;
        if (end < first || (end - first) % 4 || end - first > 4096 * 4) return false;
        auto strings = at(bus, first, 0, end - first);
        if (!strings) return false;
        for (u32 i = 0; i < end - first; i += 4) {
            auto s = str(bus, word(strings + i));
            if (!s) return false;
            auto& entry = categories[string(*s)];
            if (!entry.count || entry.last != key) {
                entry.last = key;
                ++entry.count;
            }
        }
        return true;
    }
    optional<u32> count(Bus& bus, u32 framework, u32 first, u32 end, u32 tag, bool samePass = false) {
        if (end == first) return 0;
        if (first > end || (end - first) % 8 || end - first > 8 * 131072) return nullopt;
        auto list = at(bus, first, 0, end - first);
        auto provider = at(bus, framework, 608, 8);
        auto name = at(bus, tag, 0, 4);
        if (!list || !provider || !name) return nullopt;
        auto filter = str(bus, word(name));
        auto tree = at(bus, word(provider), 96, 4);
        if (!tree || !filter) return nullopt;
        // The ARM loop takes and releases one shared_ptr per object.
        // Only a live, independently held provider can be borrowed here.
        if (auto owner = word(provider + 4)) {
            auto refs = at(bus, owner, 4, 4);
            if (!refs || !word(refs) || word(refs) >= INT32_MAX) return nullopt;
        }
        keys.clear();
        for (u32 i = 0; i < end - first; i += 8) {
            auto type = at(bus, word(list + i), 8, 4);
            if (!type) return nullopt;
            keys.push_back(word(type));
        }
        visits += keys.size();
        // The quest pass reads the fixed type catalog but live buildings
        // may change. Re-read every type ID, not just vector size or data().
        if (samePass && providerId == word(provider) && rootId == word(tree) && keys == previous) {
            ++reused;
        } else {
            previous.clear();
            categories.clear();
            if (samePass) previous = keys;
            sort(keys.begin(), keys.end());
            auto last = unique(keys.begin(), keys.end());
            for (auto it = keys.begin(); it != last; ++it) {
                auto info = infoFor(bus, word(tree), *it);
                if (!info || (*info && !classify(bus, *info, *it))) {
                    previous.clear();
                    return nullopt;
                }
            }
            providerId = word(provider);
            rootId = word(tree);
        }
        auto it = categories.find(string(*filter));
        return it == categories.end() ? 0 : it->second.count;
    }
    // sqc_field_bound: at this one call site the client only reads its
    // area ID. Match the first containing rectangle in the client's order.
    // On a miss 0x19d949c may copy the nearest rectangle, but 0x19d93dc
    // rechecks containment and constructs a default (ID zero) on failure.
    static optional<u32> area(Bus& bus, u32 field, u32 point) {
        auto xy = at(bus, point, 0, 8);
        auto first = at(bus, field, 12, 4);
        if (!xy || !first) return nullopt;
        const auto x = int32_t(word(xy)), y = int32_t(word(xy + 4));
        u32 node = word(first);
        for (u32 n = 0; node != field + 12 && n < 4096; ++n) {
            auto p = at(bus, node, 0, 32);
            if (!p) return nullopt;
            auto left = word(p + 12), top = word(p + 16);
            if (int32_t(left) <= x && int32_t(top) <= y && int32_t(left + word(p + 20)) > x &&
                int32_t(top + word(p + 24)) > y)
                return word(p + 28);
            node = word(p);
        }
        if (node == field + 12) return 0;
        return nullopt;
    }
    // Each bucket points at the predecessor link. A miss goes through guest operator[].
    static u32 find(Bus& bus, u32 table, u32 keyAddress) {
        constexpr u32 link = 316;
        auto h = at(bus, table, 4, 20);
        auto key = str(bus, keyAddress);
        if (!h || !key || !word(h + 4)) return 0;
        const u32 buckets = word(h);
        if (!buckets || buckets > 1u << 22) return 0;
        u32 hash = 5381;
        for (unsigned char ch : *key)
            hash = 33 * hash + ch;
        const u32 slot = hash % buckets;
        auto bucket = at(bus, word(h + 16), 4 * slot, 4);
        if (!bucket) return 0;
        auto before = at(bus, word(bucket), 0, 4);
        if (!before) return 0;
        u32 cur = word(before);
        for (u32 i = 0; cur > link && i < 64; ++i) {
            auto node = at(bus, cur - link, 0, link + 8);
            if (!node) return 0;
            u32 candidate = word(node + link + 4);
            if (candidate == hash) {
                auto name = str(bus, word(node));
                if (!name) return 0;
                if (*name == *key) return cur - link;
            } else if (candidate % buckets != slot)
                break;
            cur = word(node + link);
        }
        return 0;
    }
    void trap(Bus& bus, array<u32, 16>& r, u32 base, u32 worker, u32 svc, bool compare) {
        const u32 pc = r[15] - base - 2;
        if (svc == 23) {
            check(pc == region && r[0] == r[13] + 108 && r[0] == r[5], "quest bound call");
            auto id = area(bus, r[1], r[2]);
            if (id) {
                ++hits[2];
                check(pending.emplace(worker, PendingCheck{2, r[13], *id}).second, "nested bound comparison");
            } else
                ++outside;
            r[14] = base + region + 5;
            // Keep a real guest temporary even on the accelerated path.
            // An exceptional exit from the following loop can destroy it.
            r[15] = base + (id && !compare ? 0x1a43ddc : 0x19d9398);
            return;
        }
        if (svc == 24) {
            check(pc == regionResult, "quest bound result");
            if (auto it = pending.find(worker); it != pending.end()) {
                const auto e = it->second;
                check(e.kind == 2 && e.sp == r[13], "quest bound stack");
                if (compare) {
                    check(e.result == r[0], "ARM/x64 area mismatch");
                    ++checked[2];
                } else {
                    check(!r[0], "unexpected default area");
                    bus.store(r[13] + 128, e.result);
                    r[0] = e.result;
                }
                pending.erase(it);
            }
            r[9] = bus.load<u32>(r[11]);
            r[1] = bus.load<u32>(r[11] + 4);
            r[15] += 2;
            return;
        }
        if (svc == 19 || svc == 22) {
            check(pc == (svc == 19 ? beginPass : endPass), "quest pass gate");
            previous.clear();
            categories.clear();
            passThread = 0;
            if (svc == 19) {
                passThread = worker;
                passSp = r[13];
                r[6] = bus.load<u32>(r[5] + 8);
                r[0] = bus.load<u32>(r[5] + 12);
                r[15] += 2;
            } else
                r[0] = bus.load<u32>(base + 0x1365718);
            return;
        }
        if (svc >= 20) {
            check(compare && (pc == scanDone || pc == counterReturn), "quest check gate");
            const u32 actual = svc == 20 ? bus.load<u32>(r[13] + 28) : r[0];
            if (auto it = pending.find(worker); it != pending.end()) {
                auto e = it->second;
                check(e.kind == svc - 20 && e.sp == r[13] && e.result == actual,
                      "ARM/x64 quest mismatch at " + hex32(pc));
                ++checked[e.kind];
                pending.erase(it);
            }
            if (svc == 20)
                r[1] = bus.load<u32>(r[13] + 16);
            else
                r[4] = r[0];
            return;
        }
        check((svc == 17 && pc == scan) || (svc == 18 && pc == counters), "quest entry gate");
        // Emulate the single 32-bit instruction displaced by each trap.
        r[15] += 2;
        auto before = chrono::steady_clock::now();
        u32 result;
        if (svc == 17) {
            r[8] = bus.load<u32>(r[5]);
            r[0] = bus.load<u32>(r[5] + 4);
            bool samePass = passThread == worker && passSp == r[13] + 96 &&
                            bus.load<u32>(r[13] + 76) == base + 0x13545ab &&
                            bus.load<u32>(r[13] + 92) == base + 0x13656f3;
            auto got = count(bus, bus.load<u32>(base + frameworkSlot), r[8], r[0], r[11], samePass);
            if (!got) {
                ++rejected;
                return;
            }
            result = *got;
            if (!compare) {
                r[4] = result;
                r[15] = base + epilogue;
            }
        } else {
            r[1] = bus.load<u32>(r[9]);
            result = find(bus, bus.load<u32>(r[13] + 24), r[1]);
            if (!result) {
                ++misses;
                return;
            }
            if (!compare) {
                r[6] = r[4];
                r[4] = result;
                r[15] = base + 0x135cf2e;
            }
        }
        ++hits[svc - 17];
        elapsed += chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now() - before).count();
        if (compare)
            check(pending.emplace(worker, PendingCheck{svc - 17, r[13], result}).second,
                  "nested quest comparison");
    }
    void report(bool completed) {
        if (completed) check(pending.empty(), "unfinished quest check");
        printf("quests distinct=%llu counters=%llu regions=%llu checked=%llu,%llu,%llu fallback=%llu miss=%llu "
               "outside=%llu objects=%llu reused=%llu query_us=%llu pending=%zu\n",
               hits[0], hits[1], hits[2], checked[0], checked[1], checked[2], rejected, misses, outside, visits,
               reused, elapsed / 1000, pending.size());
    }
};
