#pragma once
#include "quests.h"
#include <unordered_set>

// 4.07 refreshes several different aggregates in one notification. Select a
// subset of the original linked list, without rewriting any of its links.
// Only the main guest thread can own a pass. Raw views do not survive a pass.
struct RefreshPass : GuestFields {
    using Clock = chrono::steady_clock;
    enum class Path { Bypass, Seed, Increment, Check };
    Path path = Path::Bypass;
    u32 owner{}, sp{}, field{}, count{}, changed{}, writes{};
    size_t cursor{};
    vector<u32> side;
    Clock::time_point started;
    u64 passes{}, seeded{}, applied{}, compared{}, fallback{}, objects{}, delegated{}, changes{}, checked{};
    const char* reason = "";
    bool active() const { return owner != 0; }
    bool fast() const { return path == Path::Increment; }
    bool matches(u32 stack) const { return active() && sp == stack; }
    bool decline(const char* cause) {
        reason = cause;
        return false;
    }
    void begin(u32 target, u32 stack, u32 list) {
        owner = target;
        sp = stack;
        field = list;
        path = Path::Bypass;
        started = Clock::now();
        count = changed = writes = 0;
        cursor = 0;
        side.clear();
        reason = "";
    }
    template <class Visit> bool walk(Bus& bus, Visit visit) {
        auto list = at(bus, field, 196, 8);
        if (!list) return decline("field");
        const u32 head = field + 196;
        u32 prev = head, node = word(list);
        while (node != head) {
            if (count >= 131072) return decline("cycle");
            auto link = at(bus, node, 0, 16);
            if (!link || word(link + 4) != prev) return decline("link");
            u32 obj = word(link + 8);
            auto p = bus.spanPrefix(obj, 204);
            if (!p) return decline("allocation");
            if (!visit(node, obj, p)) return false;
            prev = node;
            node = word(link);
            ++count;
        }
        return (count && word(list + 4) == prev) || decline("tail");
    }
    u32 next() {
        if (cursor == side.size()) return field + 196;
        return side[cursor++];
    }
    void finish(const char* label, ofstream& log, u64 frame) {
        ++passes;
        if (path == Path::Bypass)
            ++fallback;
        else {
            if (fast()) {
                check(cursor == side.size(), "incomplete residual loop");
                ++applied;
            } else if (path == Path::Check)
                ++compared;
            else
                ++seeded;
            objects += count;
            delegated += side.size();
            changes += changed;
        }
        if (log.is_open()) {
            auto us = chrono::duration_cast<chrono::microseconds>(Clock::now() - started).count();
            log << frame << ',' << label << ','
                << (fast() ? "native"
                           : path == Path::Seed ? "seed" : path == Path::Check ? "compare" : "guest")
                << ',' << count << ',' << changed << ',' << side.size() << ',' << us << ',' << writes << ','
                << reason << '\n';
        }
        owner = 0;
        path = Path::Bypass;
    }
    void report(const char* name, bool complete) const {
        if (complete) check(!active(), "unfinished incremental refresh");
        printf(
            "refresh %s passes=%llu seeded=%llu applied=%llu compared=%llu fallback=%llu objects=%llu side=%llu changes=%llu checked=%llu pending=%u\n",
            name, passes, seeded, applied, compared, fallback, objects, delegated, changes, checked,
            u32(active()));
    }
};

// Keep both auxiliary ARM maps. A factory or site with a nonempty group,
// a special catalog lookup, or an unrecognised RTTI path still runs the
// original visitor. Its scalar contribution is excluded from the seed.
struct CityTotals : RefreshPass {
    using Sum = array<u32, 5>;
    struct Item {
        u32 obj{}, info{};
        Sum value{};
    };
    vector<Item> prior;
    Sum totals{}, prefix{};
    bool ready = false;
    u32 game{}, previousField{};
    unordered_map<u32, u32> groupOffsets;
    struct Type {
        Sum value{};
        bool extra = false;
    };
    unordered_map<u32, Type> types;
    unordered_set<string_view> tracked;
    u64 mapWrites{};
    static void adjust(Sum& dst, const Sum& v, bool add) {
        for (size_t i = 0; i < v.size(); ++i) dst[i] += add ? v[i] : 0u - v[i];
    }
    // The guest looks up the type name in a std::set at provider + 536.
    bool catalog(Bus& b, u32 source) {
        tracked.clear();
        auto table = at(b, source, 536, 24);
        if (!table) return false;
        auto expected = word(table + 20);
        if (expected > 131072) return false;
        vector<u32> todo;
        if (auto root = word(table + 8)) todo.push_back(root);
        while (!todo.empty()) {
            auto p = at(b, todo.back(), 0, 20);
            todo.pop_back();
            if (!p || tracked.size() >= expected) return false;
            auto s = QuestQueries::str(b, word(p + 16));
            if (!s || !tracked.insert(*s).second) return false;
            if (auto left = word(p + 8)) todo.push_back(left);
            if (auto right = word(p + 12)) todo.push_back(right);
        }
        return tracked.size() == expected;
    }
    // Only follow primary, single-inheritance type information in this build.
    static u32 groupOffset(Bus& b, u32 base, u32 vptr) {
        if (vptr < base + 8 || vptr - base >= 0x3000000) return UINT32_MAX;
        auto pre = at(b, vptr - 8, 0, 8);
        if (!pre || word(pre)) return UINT32_MAX;
        u32 offset = 0, ti = word(pre + 4);
        for (unsigned n = 0; n < 24; ++n) {
            if (ti == base + 0x2ca5b20) return offset; // sqc_city_object_info
            if (ti == base + 0x2c76bc0) offset = 1072; // sqc_city_factory_info
            if (ti == base + 0x2c730a0) offset = 1120; // sqc_city_buildingsite_info
            auto type = at(b, ti, 0, 12);
            if (!type || ti < base || ti - base >= 0x3000000 || word(type) != base + 0x2d4f690)
                return UINT32_MAX;
            ti = word(type + 8);
        }
        return UINT32_MAX;
    }
    bool delegate(Bus& b, u32 base, u32 info, const u8* p) {
        auto s = QuestQueries::str(b, word(p + 204));
        bool extra = !s || tracked.contains(*s);
        const auto vt = word(p);
        auto [it, fresh] = groupOffsets.try_emplace(vt);
        if (fresh) it->second = groupOffset(b, base, vt);
        if (it->second == UINT32_MAX) return true;
        if (u32 offset = it->second) {
            auto name = at(b, info, offset, 4);
            auto key = name ? QuestQueries::str(b, word(name)) : nullopt;
            extra |= !key || !key->empty();
        }
        return extra;
    }
    bool prepare(Bus& b, u32 base, bool compare) {
        auto state = at(b, owner, 0, 1956);
        if (!state || word(state + 40) != field || !catalog(b, word(state + 24))) return decline("catalog");
        bool warm = ready && previousField == field && game == owner;
        if (!warm) {
            prior.clear();
            totals = {};
        }
        types.clear();
        groupOffsets.clear();
        prefix = {};
        Sum excluded{};
        bool valid = walk(b, [&](u32 node, u32 obj, const u8* p) {
            auto methods = at(b, word(p), 280, 4);
            auto info = word(p + 16);
            if (!methods || word(methods) != base + 0x140b87f) return decline("object");
            auto [it, fresh] = types.try_emplace(info);
            if (fresh) {
                auto attr = b.spanPrefix(info, 496);
                if (!attr) return decline("info");
                auto vt = at(b, word(attr), 96, 16);
                if (!vt || word(vt) != base + 0xcd5391 || word(vt + 4) != base + 0xcd5397 ||
                    word(vt + 8) != base + 0xcd539d || word(vt + 12) != base + 0xcd53a3)
                    return decline("utility");
                auto kind = QuestQueries::str(b, word(attr + 212));
                if (!kind) return decline("class");
                it->second = {{word(attr + 480), word(attr + 484), word(attr + 488), word(attr + 492),
                               u32(*kind == "shooting_building")},
                              delegate(b, base, info, attr)};
            }
            auto v = it->second.value;
            if (int32_t(word(p + 120)) < 2) v[1] = v[3] = 0;
            if (it->second.extra) {
                side.push_back(node);
                adjust(excluded, v, true);
            }
            if (count == prior.size()) prior.emplace_back();
            auto& last = prior[count];
            if (last.obj != obj || last.info != info || last.value != v) {
                adjust(totals, last.value, false);
                adjust(totals, v, true);
                last = {obj, info, v};
                ++changed;
            }
            return true;
        });
        tracked.clear();
        if (!valid) return false;
        while (prior.size() > count) {
            adjust(totals, prior.back().value, false);
            prior.pop_back();
            ++changed;
        }
        game = owner;
        previousField = field;
        if (compare)
            path = Path::Check;
        else if (!warm)
            path = Path::Seed;
        else {
            auto dst = b.locate(owner + 1248, 16, RW);
            auto shooting = b.locate(owner + 1952, 4, RW);
            if (!dst || !shooting || word(shooting) || word(dst) || word(dst + 4) || word(dst + 8) ||
                word(dst + 12))
                return decline("reset");
            Sum initial = totals;
            adjust(initial, excluded, false);
            memcpy(dst, initial.data(), 16);
            memcpy(shooting, &initial[4], 4);
            writes = 5;
            path = Path::Increment;
        }
        return true;
    }
    Sum readTotals(Bus& b) const {
        Sum result{};
        memcpy(result.data(), b.require(owner + 1248, 16, 4), 16);
        result[4] = b.load<u32>(owner + 1952);
        return result;
    }
    void checkRow(Bus& b, u32 node) {
        check(cursor < prior.size() && b.load<u32>(node + 8) == prior[cursor].obj, "city visitor order");
        adjust(prefix, prior[cursor].value, true);
        if (readTotals(b) != prefix)
            throw runtime_error("city contribution mismatch at object " + hex32(prior[cursor].obj));
        ++cursor;
        checked += 5;
    }
    void verify(Bus& b) {
        if (path == Path::Bypass) return;
        if (path == Path::Check) check(cursor == count, "incomplete city comparison");
        if (readTotals(b) != totals) {
            ready = false;
            if (path == Path::Seed) {
                path = Path::Bypass;
                reason = "seed";
                return;
            }
            throw runtime_error("city total mismatch");
        }
        ready = true;
    }
};

// Field counters live in a Boost unordered map at provider+8, followed by
// three unrelated indexes at +32, +56, +80. Never forge guest hash nodes,
// strings or shared_ptrs. ARM owns construction, growth and the other indexes.
struct QuestCounts : RefreshPass {
    using Values = array<u32, 78>;
    struct Bucket {
        string key;
        Values values{};
        u32 node{}, link{}, hash{};
        bool dirty = false;
    };
    struct Tags {
        vector<u32> indexes;
        bool seen = false;
    };
    struct Row {
        u32 obj, info, x, y, state, area;
    };
    struct Rect {
        u32 x, y, w, h, id;
        bool operator==(const Rect&) const = default;
    };
    vector<Rect> areas;
    vector<Row> prior;
    vector<Bucket> slots;
    unordered_map<string, u32> byKey;
    unordered_map<u32, Tags> byInfo;
    vector<u32> heads;
    u32 provider{}, prevField{}, tableBase{};
    bool ready = false;
    u64 updatedKeys{}, reseeds{}, remainingAdds{};
    bool boundaries(Bus& b, bool warm) {
        auto h = at(b, field, 12, 4);
        if (!h) return false;
        if (!warm) areas.clear();
        u32 k = 0;
        for (u32 p = word(h); p != field + 12;) {
            if (k >= 4096) return false;
            auto bytes = at(b, p, 0, 32);
            if (!bytes) return false;
            Rect r{word(bytes + 12), word(bytes + 16), word(bytes + 20), word(bytes + 24), word(bytes + 28)};
            if (warm) {
                if (k == areas.size() || areas[k] != r) return false;
            } else
                areas.push_back(r);
            p = word(bytes);
            ++k;
        }
        return k == areas.size();
    }
    // The end bucket is a before-begin link. Each other non-null entry
    // points at the predecessor of the first node in its hash bucket.
    bool table(Bus& b, bool bind) {
        auto t = at(b, owner, 8, 24);
        if (!t || word(t + 8) != slots.size()) return false;
        const u32 n = word(t + 4), ptr = word(t + 20);
        if (!n || n > (1u << 22) || !ptr) return false;
        const u32 size = (n + 1) * 4;
        auto list = at(b, ptr, 0, size);
        if (!list) return false;
        if (!bind) {
            if (ptr != tableBase || heads.size() != n + 1 || memcmp(heads.data(), list, size)) return false;
            for (auto& slot : slots) {
                auto p = b.locate(slot.node, 324, RW);
                if (!p || word(p + 316) != slot.link || word(p + 320) != slot.hash ||
                    memcmp(p + 4, slot.values.data(), sizeof(Values)))
                    return false;
                auto name = QuestQueries::str(b, word(p));
                if (!name || *name != slot.key) return false;
            }
            return true;
        }
        tableBase = ptr;
        heads.resize(n + 1);
        memcpy(heads.data(), list, size);
        for (auto& slot : slots) slot.node = 0;
        u32 prev = ptr + 4 * n, last = n;
        size_t visited = 0;
        for (u32 cur = heads.back(); cur;) {
            if (cur < 316 || visited == slots.size()) return false;
            auto p = b.locate(cur - 316, 324, RW);
            if (!p) return false;
            auto key = QuestQueries::str(b, word(p));
            if (!key) return false;
            auto it = byKey.find(string(*key));
            if (it == byKey.end()) return false;
            auto& slot = slots[it->second];
            if (slot.node) return false;
            if (memcmp(p + 4, slot.values.data(), sizeof(Values))) {
                if (path == Path::Check) {
                    for (size_t k = 0; k < slot.values.size(); ++k)
                        if (slot.values[k] != word(p + 4 + 4 * k))
                            throw runtime_error("counter mismatch " + slot.key + " index=" + to_string(k) +
                                                " x64=" + to_string(slot.values[k]) +
                                                " arm=" + to_string(word(p + 4 + 4 * k)));
                }
                return false;
            }
            slot.node = cur - 316;
            slot.link = word(p + 316);
            slot.hash = word(p + 320);
            u32 hash = 5381;
            for (unsigned char ch : *key) hash = 33 * hash + ch;
            if (hash != slot.hash || (hash % n != last && heads[hash % n] != prev)) return false;
            last = hash % n;
            prev = cur;
            cur = slot.link;
            ++visited;
        }
        return visited == slots.size();
    }
    bool validateTags(Bus& b, u32 base, u32 info, Tags& entry, bool warm) {
        if (entry.seen) return true;
        auto def = b.spanPrefix(info, 292);
        if (!def) return false;
        auto fn = at(b, word(def), 200, 4);
        if (!fn || word(fn) != base + 0xcd5453) return false;
        const auto first = word(def + 284), end = word(def + 288);
        if (end < first || end - first > 16384 || (end - first) % 4) return false;
        if (warm && entry.indexes.size() != (end - first) / 4) return false;
        auto list = at(b, first, 0, end - first);
        if (!list && first != end) return false;
        for (u32 i = 0; i < end - first; i += 4) {
            auto key = QuestQueries::str(b, word(list + i));
            if (!key) return false;
            if (warm) {
                if (slots[entry.indexes[i / 4]].key != *key) return false;
            } else {
                if (slots.size() >= 131072) return false;
                auto [it, added] = byKey.try_emplace(string(*key), u32(slots.size()));
                if (added) slots.push_back(Bucket{it->first});
                entry.indexes.push_back(it->second);
            }
        }
        entry.seen = true;
        return true;
    }
    static void add(Values& v, u32 state, u32 area, u32 amount) {
        v[0] += amount;
        if (state < 7) {
            v[1 + state] += amount;
            if (area >= 1 && area <= 9) v[8 + 7 * (area - 1) + state] += amount;
        }
    }
    void adjust(const Row& item, const Tags& tags, u32 amount) {
        for (auto idx : tags.indexes) {
            auto& slot = slots[idx];
            add(slot.values, item.state, item.area, amount);
            slot.dirty = true;
        }
    }
    bool project(Bus& b, u32 base, bool warm) {
        count = changed = 0;
        remainingAdds = 0;
        side.clear();
        if (!warm) {
            slots.clear();
            byKey.clear();
            byInfo.clear();
            prior.clear();
        } else {
            for (auto& [_, entry] : byInfo) entry.seen = false;
            for (auto& slot : slots) slot.dirty = false;
        }
        if (!boundaries(b, warm)) return decline("bounds");
        const u32 empty = base + 0x2ed665c;
        auto noParts = at(b, empty, 12, 4);
        if (!noParts || word(noParts) != empty + 4) return decline("empty");
        if (!walk(b, [&](u32 node, u32 obj, const u8* p) {
                auto vt = at(b, word(p), 0, 496);
                if (!vt || word(vt + 280) != base + 0x140b87f || word(vt + 492) != base + 0x1a30a91 ||
                    word(vt + 340) != base + 0x140b897 || word(vt + 412) != base + 0x1a302a5)
                    return decline("position");
                const auto info = word(p + 16), state = word(p + 120);
                auto x = word(p + 24), y = word(p + 28);
                if (warm && (count >= prior.size() || prior[count].obj != obj || prior[count].info != info))
                    return decline("members");
                auto& tags = byInfo[info];
                if (!validateTags(b, base, info, tags, warm)) return decline("labels");
                bool direct = !word(p + 192) && !word(p + 196) && state != 3;
                if (word(vt + 408) == base + 0x1420533) {
                    auto first = at(b, obj, 460, 4);
                    direct &= first && word(first) == obj + 452;
                } else if (word(vt + 408) != base + 0x1a30299)
                    return decline("parts");
                if (!direct) {
                    side.push_back(node);
                    remainingAdds += tags.indexes.size();
                }
                if (!warm) {
                    auto id = QuestQueries::area(b, field, obj + 24);
                    if (!id) return decline("area");
                    prior.push_back({obj, info, x, y, state, *id});
                    adjust(prior.back(), tags, 1);
                    ++changed;
                } else {
                    auto& old = prior[count];
                    if (old.state != state || old.x != x || old.y != y) {
                        auto id = QuestQueries::area(b, field, obj + 24);
                        if (!id) return decline("area");
                        adjust(old, tags, UINT32_MAX);
                        old = {obj, info, x, y, state, *id};
                        adjust(old, tags, 1);
                        ++changed;
                    }
                }
                return true;
            }))
            return false;
        return (count == prior.size() && !slots.empty()) || decline("size");
    }
    // Consume only the old primary table, and only after validating the
    // entire input and output. Residual visitors still update the secondary
    // indexes but bypass the already accounted additions in the primary map.
    void publish(Bus& b) {
        for (auto& slot : slots)
            if (slot.dirty) {
                auto target = b.require(slot.node + 4, sizeof(Values), RW);
                if (memcmp(target, slot.values.data(), sizeof(Values))) {
                    memcpy(target, slot.values.data(), sizeof(Values));
                    ++updatedKeys;
                    ++writes;
                }
            }
    }
    bool prepare(Bus& b, u32 base, bool compare) {
        auto framework = at(b, base, QuestQueries::frameworkSlot, 4);
        auto pair = framework ? at(b, word(framework), 584, 8) : nullptr;
        auto list = pair ? at(b, word(pair), 40, 4) : nullptr;
        if (!list || word(list) != field || !at(b, owner, 0, 104)) return decline("provider");
        bool warm = ready && provider == owner && prevField == field && table(b, false);
        if (!project(b, base, warm)) {
            if (!warm || !project(b, base, false)) return false;
            warm = false;
        }
        provider = owner;
        prevField = field;
        if (compare)
            path = Path::Check;
        else if (warm) {
            publish(b);
            path = Path::Increment;
        } else
            path = Path::Seed;
        if (!warm) ++reseeds;
        return true;
    }
    void verify(Bus& b) {
        if (path == Path::Bypass) return;
        if (fast()) {
            check(!remainingAdds, "incomplete ARM secondary pass");
            for (auto& slot : slots)
                if (slot.dirty)
                    check(!memcmp(b.require(slot.node + 4, sizeof(Values), 4), slot.values.data(),
                                  sizeof(Values)),
                          "ARM auxiliary counter mismatch");
        } else if (!table(b, true)) {
            if (path == Path::Check) throw runtime_error("incremental quest projection differs from ARM");
            ready = false;
            path = Path::Bypass;
            reason = "seed";
            return;
        }
        if (path == Path::Check) checked += slots.size() * 78;
        ready = true;
    }
};

struct IncrementalRefresh : GuestFields {
    CityTotals city;
    QuestCounts quests;
    ofstream trace;
    bool occupied() const { return city.active() || quests.active(); }
    void install(Bus& b, u32 base, const Options& opt) {
        b.enableSpanIndex();
        struct Site {
            u32 rva, size, crc;
        };
        auto verify = [&](initializer_list<Site> sites) {
            for (auto [rva, n, crc] : sites)
                check(guestBytesMatch(b.require(base + rva, n, RX), n, crc),
                      "unknown refresh code at " + hex32(rva));
        };
        if (opt.metrics) {
            trace.open("refresh.csv");
            check(trace.good(), "refresh log");
            trace << "frame,part,path,objects,changed,side,elapsed_us,writes,reason\n";
        }
        verify({{0x140b87e, 4, 0x6632535c}});
        if (opt.cityTotals != RefreshMode::Guest) {
            verify({{0xc6a804, 224, 0x0138ad6e},
                    {0xc69fa8, 580, 0x3eb4abea},
                    {0xcd5390, 24, 0x81bf4a9d},
                    {0x1a2fca8, 24, 0x650000ef},
                    {0x1978960, 72, 0xd826e262}});
            b.thumbTrap(base + 0xc6a886, 51);
            b.thumbTrap(base + 0xc6a896, 52);
            b.thumbTrap(base + 0xc6a89c, 53);
            if (opt.cityTotals == RefreshMode::Compare) {
                for (u32 p : {0xc6a098, 0xc6a104, 0xc6a154}) b.thumbTrap(base + p, 58);
            }
        }
        if (opt.questCounts != RefreshMode::Guest) {
            verify({{0x135d318, 208, 0xcae6931e},
                    {0x135ce4c, 996, 0x801d43cb},
                    {0x135ebec, 284, 0x34bf4040},
                    {0x1a30298, 46, 0xaaeb42f4},
                    {0x1420532, 6, 0x741ffa23},
                    {0x140b896, 10, 0xa04dba16},
                    {0x1a30a90, 84, 0xe9409c63},
                    {0xcd5452, 6, 0xafe67a13},
                    {0x19ec46c, 38, 0xd69d5afd},
                    {0x1a22512, 4, 0xa72e1098},
                    {0x1a1b7d0, 284, 0xef32cd4d},
                    {0xc1ff80, 154, 0x29e3633c}});
            b.thumbTrap(base + 0x135d33c, 54);
            b.thumbTrap(base + 0x135d39e, 55);
            b.thumbTrap(base + 0x135d3ae, 56);
            b.thumbTrap(base + 0x135d3b4, 57);
            if (opt.questCounts == RefreshMode::Native) b.thumbTrap(base + 0x135cf2e, 59);
        }
    }
    void trap(Bus& b, array<u32, 16>& r, u32 base, u32 svc, const Options& opt, bool main, bool available,
              u64 frame) {
        auto pc = r[15] - base - 2;
        if (svc == 59) {
            check(opt.questCounts == RefreshMode::Native && pc == 0x135cf2e, "invalid field counter");
            // 36 bytes of saved registers and a 156-byte visitor frame.
            if (main && quests.fast() && quests.matches(r[13] + 192) &&
                b.load<u32>(r[13] + 12) == quests.owner) {
                check(quests.remainingAdds != 0, "unexpected extra field counter");
                --quests.remainingAdds;
                r[15] = base + 0x135cf60;
            } else
                r[0] = b.load<u32>(r[4] + 4);
            return;
        }
        if (svc == 58) {
            check(opt.cityTotals == RefreshMode::Compare &&
                      (pc == 0xc6a098 || pc == 0xc6a104 || pc == 0xc6a154),
                  "invalid city map store");
            if (main && city.path == RefreshPass::Path::Check) {
                check(find(city.side.begin(), city.side.end(), r[11] - 8) != city.side.end(),
                      "skipped ARM map operation");
                ++city.mapWrites;
            }
            b.store(r[0], pc == 0xc6a154 ? r[6] : r[1]);
            return;
        }
        const bool stats = svc <= 53;
        constexpr u32 atPC[] = {0xc6a886, 0xc6a896, 0xc6a89c, 0x135d33c, 0x135d39e, 0x135d3ae, 0x135d3b4};
        const auto mode = stats ? opt.cityTotals : opt.questCounts;
        check(svc >= 51 && svc <= 57 && mode != RefreshMode::Guest && pc == atPC[svc - 51],
              "unexpected refresh gate");
        RefreshPass& pass = stats ? static_cast<RefreshPass&>(city) : static_cast<RefreshPass&>(quests);
        if (main && (svc == 51 || svc == 54) && !pass.active()) {
            pass.begin(r[4], r[13], stats ? r[5] : b.load<u32>(r[4]));
            if (!available) pass.decline("busy");
            const bool compare = mode == RefreshMode::Compare;
            if (stats) {
                if (!available || !city.prepare(b, base, compare)) city.ready = false;
            } else if (!available || !quests.prepare(b, base, compare))
                quests.ready = false;
        }
        const bool own = main && pass.matches(r[13]);
        const bool fast = own && pass.fast();
        if (svc == 54) {
            // add.w r0,r4,#8 and, only on a hit, bypass clear(primary).
            r[0] = r[4] + 8;
            r[15] += fast ? 6 : 2;
        } else if (svc == 51 || svc == 55) {
            // ldr r6,[r5,#196]!
            if (fast) check(r[5] == pass.field, "field changed before refresh");
            r[5] += 196;
            r[6] = fast ? pass.next() : b.load<u32>(r[5]);
            r[15] += 2;
        } else if (svc == 52 || svc == 56) {
            if (own && stats && pass.path == RefreshPass::Path::Check) city.checkRow(b, r[6]);
            r[6] = fast ? pass.next() : b.load<u32>(r[6]);
        } else {
            if (own) {
                if (stats)
                    city.verify(b);
                else
                    quests.verify(b);
                pass.finish(stats ? "city" : "quests", trace, frame);
            }
            r[0] = r[13] + (stats ? 72 : 0);
        }
    }
    void report(const Options& opt, bool complete) {
        if (opt.cityTotals != RefreshMode::Guest) {
            city.report("city", complete);
            printf("city map checks=%llu\n", city.mapWrites);
        }
        if (opt.questCounts != RefreshMode::Guest) {
            quests.report("quests", complete);
            printf("quest table reseeds=%llu writes=%llu\n", quests.reseeds, quests.updatedKeys);
        }
    }
};
