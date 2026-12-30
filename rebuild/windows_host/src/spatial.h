#pragma once
#include "state.h"

// The scene index contains non-owning object pointers. Only the ordinary,
// side-effect-free leaf in the field's main list may be elided. All drawing,
// dirty geometry, vector growth and post-processing remain guest operations.
struct SpatialIndex : GuestFields {
    using Registers = array<u32, 16>;
    using Clock = chrono::steady_clock;
    static constexpr u32 visit = 0x175ab8a, finish = 0x175ad86;
    static constexpr u32 mainBox = 0x175a3bc, partBox = 0x175a47e, extraBox = 0x175a58c;
    static constexpr u32 limit = 128;

    struct Box {
        int32_t left, top, right, bottom;
        bool operator==(const Box&) const = default;
        static Box edges(u32 x, u32 y, u32 x2, u32 y2) {
            return {int32_t(x), int32_t(y), int32_t(x2), int32_t(y2)};
        }
        bool intersects(const Box& b) const {
            return left <= b.right && top <= b.bottom && right >= b.left && bottom >= b.top;
        }
        // VCVT truncates each component before the wrapping integer adds.
        // Leave all inexact conversions (including FPSCR flags) on ARM.
        static bool exact(const u8* p, Box& box) {
            u32 v[4];
            for (unsigned i = 0; i < 4; ++i) {
                const auto x = bit_cast<float>(word(p + i * 4));
                if (!(x >= -16777216.f && x <= 16777216.f) || float(int32_t(x)) != x) return false;
                v[i] = u32(int32_t(x));
            }
            box = edges(v[0], v[1], v[0] + v[2], v[1] + v[3]);
            return true;
        }
    };
    struct Cell {
        Box box{};
        u32 node{}, begin{}, end{}, cap{};
    };
    // Field+196 iterates main drawables. Their slot 68 optionally fills
    // a temporary vector in sorted tree order, then appends a trailing
    // drawable. This is pure when the exclusion map is empty.
    struct Parts {
        array<u32, 15> items{};
        u32 size{};
        bool append(u32 value) {
            if (!value || size == items.size()) return false;
            items[size++] = value;
            return true;
        }
        bool walk(Bus& b, u32 node, u32 parent, u32& budget) {
            if (!node) return true;
            if (!budget || b.blockSize(node) != 28) return false;
            --budget;
            auto p = b.arena + (node - Heap::BASE);
            return word(p + 4) == parent && walk(b, word(p + 8), node, budget) && append(word(p + 20)) &&
                   walk(b, word(p + 12), node, budget);
        }
        bool collect(Bus& b, u32 obj) {
            size = 0;
            auto p = at(b, obj, 0, 428);
            if (!p || word(p + 412)) return false;
            u32 n = word(p + 392);
            auto last = word(p + 396);
            if (!n || n > items.size() - bool(last)) return false;
            const u32 head = obj + 376;
            if (!walk(b, word(p + 380), head, n) || n) return false;
            auto left = at(b, word(p + 384), 20, 4);
            auto right = at(b, word(p + 388), 20, 4);
            if (!left || !right || word(left) != items.front() || word(right) != items[size - 1])
                return false;
            return !last || append(last);
        }
    };
    struct Object {
        Box box{};
        u32 next{}, ptr{}, control{}, refs{};
        bool road{};
        Parts parts;
        array<Box, 15> child{};
    };
    struct Counts {
        u32 objects{}, direct{}, roads{}, hits{}, writes{}, growth{}, batches{}, boxes{}, checked{}, lists{},
            parts{}, reused{};
    } row;
    u64 passes{}, bypass{}, objects{}, direct{}, roads{}, hits{}, writes{}, growth{}, batches{}, boxes{},
        checked{}, lists{}, partsCount{}, reused{};
    bool compare{}, enabled{};
    u32 sp{}, field{}, count{};
    array<Cell, limit> cells{};
    array<vector<u32>, limit> expected;
    Object prediction{};
    bool sawMain{}, sawList{};
    unsigned seen{};
    Clock::time_point start;
    ofstream trace;
    bool occupied() const { return sp != 0; }

    // Re-open live allocations after *every* trip through ARM. An append
    // can relocate a cell buffer, even if the rectangle list is unchanged.
    bool snapshot(Bus& b) {
        const u32 oldCount = exchange(count, 0);
        auto head = field + 2000;
        const auto list = at(b, field, 2000, 8);
        if (!list) return false;
        u32 n = 0, prev = head;
        bool changed = false, geometryChanged = false;
        for (u32 a = word(list); a != head;) {
            if (n >= limit || b.blockSize(a) != 40) return false;
            auto p = b.arena + (a - Heap::BASE);
            if (word(p + 4) != prev) return false;
            auto x = word(p + 8), y = word(p + 12);
            Cell c{Box::edges(x, y, x + word(p + 16), y + word(p + 20)), a, word(p + 24), word(p + 28),
                   word(p + 32)};
            if ((c.begin | c.end | c.cap) & 3 || c.end < c.begin || c.end > c.cap ||
                (c.begin ? (c.cap <= c.begin || b.blockSize(c.begin) != c.cap - c.begin) : c.cap != 0))
                return false;
            geometryChanged |= cells[n].box != c.box;
            changed |= cells[n].begin != c.begin || cells[n].node != a;
            cells[n++] = c;
            prev = a;
            a = word(p);
        }
        if (!n || word(list + 4) != prev) return false;
        if (changed || n != oldCount) {
            array<u32, 2 * limit> ranges;
            u32 k = 0;
            for (u32 i = 0; i < n; ++i) {
                ranges[k++] = cells[i].node;
                if (cells[i].begin) ranges[k++] = cells[i].begin;
            }
            auto e = ranges.begin() + k;
            sort(ranges.begin(), e);
            if (adjacent_find(ranges.begin(), e) != e) return false;
        }
        if (geometryChanged || n != oldCount) {
            memo.clear();
        }
        count = n;
        return true;
    }

    // Slot 7 of the attachment either delegates to this exact parent
    // or projects a single static SQI texture. There is no dynamic atlas
    // or option lookup on the accepted path. Read each input afresh.
    static bool textureBox(int32_t x, int32_t y, const u8* info, Box& out) {
        const int32_t w = int32_t(word(info)), h = int32_t(word(info + 4));
        const int32_t ax = int32_t(word(info + 8)), ay = int32_t(word(info + 12));
        auto bounded = [](int32_t n) { return n >= -65536 && n <= 65536; };
        // Every intermediate must be exactly representable in binary32.
        if (!bounded(x) || !bounded(y) || !bounded(ax) || !bounded(ay) || !bounded(w) || !bounded(h) ||
            w <= 0 || h <= 0)
            return false;
        const int32_t px = (x + y) * 50;
        const int32_t py = (y - x) * 25;
        // Truncate toward zero to an even pixel BEFORE subtracting the
        // anchor. Masking with ~1 alone rounds negative odd values down.
        const int32_t left = px - ax, top = py - py % 2 - (h - ay);
        out = {left, top, left + w, top + h};
        return true;
    }
    bool projectPart(Bus& b, u32 base, const Object& obj, u32 part, Box& out) const {
        auto p = at(b, part, 0, 16);
        if (!p || word(p + 12) != obj.ptr) return false;
        auto methods = at(b, word(p), 28, 4);
        if (!methods) return false;
        if (word(methods) == base + 0x152ee9d) {
            out = obj.box;
            return true;
        }
        if (word(methods) != base + 0x152fa23 || !(p = at(b, part, 0, 132))) return false;
        auto first = word(p + 32);
        if (word(p + 36) - first != 56) return false;
        auto entry = at(b, first, 0, 56);
        auto texture = entry ? at(b, word(entry + 8), 0, 16) : nullptr;
        auto vt = texture ? at(b, word(texture), 0, 96) : nullptr;
        if (!vt || word(vt + 44) != base + 0x1e22065 || word(vt + 16) != base + 0x1e21b19 ||
            word(vt + 92) != base + 0x1e221c1)
            return false;
        auto info = at(b, word(texture + 12), 36, 16);
        return info && textureBox(int32_t(word(p + 124)), int32_t(word(p + 128)), info, out);
    }
    bool projectParts(Bus& b, u32 base, Object& obj) const {
        auto ctx = at(b, b.load<u32>(sp + 44), 0, 4);
        auto method = ctx ? at(b, word(ctx), 12, 4) : nullptr;
        auto geometry = at(b, base, 0x2e810bc, 9);
        if (!method || word(method) != base + 0x16bd0c9 || !geometry || !(geometry[8] & 1) ||
            word(geometry) != bit_cast<u32>(50.f) || word(geometry + 4) != bit_cast<u32>(25.f) ||
            b.load<u32>(base + 0x2d5879c) != base + 0x111db8d || !obj.parts.collect(b, obj.ptr))
            return false;
        for (u32 i = 0; i < obj.parts.size; ++i)
            if (!projectPart(b, base, obj, obj.parts.items[i], obj.child[i])) return false;
        return true;
    }

    bool leaf(Bus& b, u32 base, u32 node, Object& out) const {
        if (b.blockSize(node) != 16) return false;
        auto link = b.arena + (node - Heap::BASE);
        auto obj = word(link + 8), ctrl = word(link + 12);
        if (!obj || obj != ctrl + 24 || b.blockSize(ctrl) < 24 + 400) return false;
        auto p = b.arena + (obj - Heap::BASE);
        const u32 refs = word(p - 20);
        // No possible last-owner action in the two temporary shared_ptr
        // pairs, and no virtual rebuilding of the cached drawing box.
        if (!refs || refs > 0x7ffffffd || p[360]) return false;
        const u32 vt = word(p);
        auto table = at(b, vt, 0, 280);
        if (!table || word(table + 28) != base + 0x14afa95 || word(table + 272) != base + 0x14b314d)
            return false;
        const bool road = word(table + 276) != base + 0x140b87b;
        if (road) {
            // sqc_road_base itself, offset-to-top zero. The exact RTTI
            // conversion is the identity and slot 274 just returns false.
            if (vt != base + 0x2cb3074 || word(table + 276) != base + 0x1414009 || b.load<u32>(vt - 8) ||
                b.load<u32>(vt - 4) != base + 0x2cb5038 || b.load<u32>(vt + 1096) != base + 0x14141db ||
                b.load<u32>(sp + 12) != base + 0x2cb5038 || b.load<u32>(sp + 16) != base + 0x2d0ab7c)
                return false;
        }
        auto next = word(link);
        auto successor = at(b, next, 0, 8);
        if (next == node || !successor || word(successor + 4) != node || !Box::exact(p + 336, out.box))
            return false;
        out.next = next;
        out.ptr = obj;
        out.control = ctrl;
        out.refs = refs;
        out.road = road;
        out.parts.size = 0;
        return (word(p + 384) == obj + 376 && !word(p + 396)) || projectParts(b, base, out);
    }
    // The hint is the main list position, including ARM-only rows.
    // A failed projection must not shift the cache of every later row.
    // A match is a destination cell and an ordered mask (parent at bit 0).
    // No object address, cursor, vector pointer or allocation survives here.
    struct Match {
        uint16_t index, mask;
    };
    struct Placement {
        bool valid{};
        Box box{};
        vector<Box> parts;
        vector<Match> cells;
        bool matches(const Object& obj) const {
            return valid && box == obj.box && parts.size() == obj.parts.size &&
                   equal(parts.begin(), parts.end(), obj.child.begin());
        }
    };
    vector<Placement> memo;
    const vector<Match>& destinations(const Object& obj, bool& reuse) {
        if (memo.size() < row.objects) memo.resize(row.objects);
        auto& slot = memo[row.objects - 1];
        reuse = slot.matches(obj);
        if (!reuse) {
            slot.valid = true;
            slot.box = obj.box;
            slot.parts.assign(obj.child.begin(), obj.child.begin() + obj.parts.size);
            slot.cells.clear();
            if (slot.cells.capacity() == 0) slot.cells.reserve(6);
            for (u32 i = 0; i < count; ++i) {
                auto& c = cells[i];
                unsigned mask = c.box.intersects(obj.box) ? 1 : 0;
                for (u32 j = 0; j < obj.parts.size; ++j)
                    if (c.box.intersects(obj.child[j])) mask |= 2u << j;
                if (mask) slot.cells.push_back({uint16_t(i), uint16_t(mask)});
            }
        }
        return slot.cells;
    }

    // One main object and all of its parts form a commit unit. If even
    // the last cell would grow, delegate before touching the first cursor.
    bool scatter(Bus& b, u32 node, const Object& obj) {
        bool reuse;
        const auto& matches = destinations(obj, reuse);
        u32 hitsHere = 0;
        for (auto [index, mask] : matches) {
            const auto& c = cells[index];
            const auto required = u32(popcount(mask));
            if (required > (c.cap - c.end) / 4) {
                ++row.growth;
                return false;
            }
            if (c.begin == node || c.begin == obj.control || c.begin == obj.next) return false;
            hitsHere += required;
        }
        if (reuse) row.reused += 1 + obj.parts.size;
        for (auto [index, bits] : matches) {
            auto& c = cells[index];
            for (u32 mask = bits; mask; mask &= mask - 1) {
                auto bit = countr_zero(mask);
                const u32 ptr = bit ? obj.parts.items[bit - 1] : obj.ptr;
                if (compare) {
                    expected[index].push_back(ptr);
                    continue;
                }
                // A clear only resets end. Reuse surviving words
                // after checking both position and live identity.
                auto slot = b.arena + (c.end - Heap::BASE);
                if (word(slot) != ptr) {
                    memcpy(slot, &ptr, 4);
                    ++row.writes;
                }
                c.end += 4;
            }
            if (!compare) memcpy(b.arena + (c.node - Heap::BASE) + 28, &c.end, 4);
        }
        row.hits += hitsHere;
        ++row.direct;
        row.roads += obj.road;
        row.lists += obj.parts.size != 0;
        row.parts += obj.parts.size;
        return true;
    }

    void verifyParts(Bus& b) {
        const auto& parts = prediction.parts;
        auto ptr = b.load<u32>(sp + 128);
        check(!sawList && b.load<u32>(sp + 132) - ptr == 4 * parts.size &&
                  (!parts.size ||
                   !memcmp(b.require(ptr, 4 * parts.size, 4), parts.items.data(), 4 * parts.size)),
              "scene parts differ from ARM");
        sawList = true;
    }
    void begin(Bus& b, Registers& r, bool ready) {
        start = Clock::now();
        sp = r[13];
        field = r[5];
        row = {};
        prediction = {};
        enabled = ready && r[8] == field + 2000 && at(b, field, 0, 2060) && at(b, sp, 0, 200) &&
                  b.load<u32>(sp + 32) == field + 196 && b.load<u32>(sp + 52) == field;
        if (enabled) enabled = snapshot(b);
        if (!enabled) count = 0;
        if (compare && enabled) {
            for (unsigned i = 0; i < count; ++i) {
                auto& c = cells[i];
                auto& v = expected[i];
                v.clear();
                for (u32 a = c.begin; a != c.end; a += 4) v.push_back(word(b.arena + (a - Heap::BASE)));
            }
        }
    }
    void verifyLeaf(Bus& b) {
        if (!prediction.ptr) return;
        check(sawMain && sawList && seen == prediction.parts.size &&
                  b.load<u32>(prediction.control + 4) == prediction.refs,
              "scene ownership or bounds");
        prediction = {};
    }

    // Compare follows the original machine code. Read the actual
    // post-VCVT registers for all three producers. Keep repeated pointers,
    // the guest's prefix and the exact insertion order of every part.
    void observe(Bus& b, Registers& r, u32 svc, bool main) {
        const u32 offset = svc == 78 ? 56 : svc == 79 ? 72 : 64;
        if (!main || !enabled || !sp || sp != r[13] + offset) return;
        u32 obj;
        Box box;
        if (svc == 78) {
            obj = b.load<u32>(r[9]);
            box = Box::edges(r[11], r[10], r[8], r[4]);
            if (prediction.ptr) {
                check(!sawMain && obj == prediction.ptr && box == prediction.box,
                      "scene projection differs from ARM");
                sawMain = true;
            }
        } else {
            obj = b.load<u32>(r[13] + (svc == 79 ? 28 : 20));
            box = svc == 79 ? Box::edges(r[9], r[8], r[11], r[10]) : Box::edges(r[10], r[9], r[5], r[11]);
        }
        if (prediction.ptr && svc != 78) {
            check(svc == 79 && sawList && seen < prediction.parts.size &&
                      obj == prediction.parts.items[seen] && box == prediction.child[seen],
                  "scene part projection differs from ARM");
            ++seen;
        }
        ++row.boxes;
        // The predicted rows already came from the actual cached placement
        // and scatter logic. Complete the shadow with ARM-only drawables.
        if (prediction.ptr) return;
        for (unsigned i = 0; i < count; ++i)
            if (cells[i].box.intersects(box)) expected[i].push_back(obj);
    }
    void verifyVectors(Bus& b) {
        verifyLeaf(b);
        const auto size = count;
        check(snapshot(b) && size == count, "scene grid changed");
        for (unsigned i = 0; i < count; ++i) {
            const auto& c = cells[i];
            const auto& v = expected[i];
            auto bytes = c.end - c.begin;
            check(bytes == v.size() * 4 &&
                      (!bytes || !memcmp(v.data(), b.arena + (c.begin - Heap::BASE), bytes)),
                  "scene index mismatch at cell " + to_string(i));
            row.checked += u32(v.size());
        }
    }

    void advance(Bus& b, Registers& r, u32 base) {
        if (compare) verifyLeaf(b);
        bool loaded = false;
        while (r[4] != field + 196) {
            ++row.objects;
            Object obj;
            if (!enabled || r[8] != field + 2000 || r[5] != field || row.objects > 131072 ||
                !leaf(b, base, r[4], obj))
                return;
            if (!loaded) {
                if (b.load<u32>(field + 2052) != b.load<u32>(field + 2056)) return;
                if (!snapshot(b)) {
                    enabled = false;
                    return;
                }
                ++row.batches;
                loaded = true;
            }
            if (!scatter(b, r[4], obj)) return;
            if (compare) {
                prediction = obj;
                sawMain = sawList = false;
                seen = 0;
                return;
            }
            r[4] = obj.next;
        }
    }

    void end(Bus& b, u64 frame) {
        if (compare && enabled) verifyVectors(b);
        ++passes;
        bypass += !enabled;
        objects += row.objects;
        direct += row.direct;
        roads += row.roads;
        hits += row.hits;
        writes += row.writes;
        growth += row.growth;
        batches += row.batches;
        boxes += row.boxes;
        checked += row.checked;
        lists += row.lists;
        partsCount += row.parts;
        reused += row.reused;
        if (trace.is_open()) {
            auto us = chrono::duration_cast<chrono::microseconds>(Clock::now() - start).count();
            trace << frame << ',' << (enabled ? (compare ? "compare" : "native") : "guest") << ',' << count
                  << ',' << row.objects << ',' << row.direct << ',' << row.roads << ',' << row.hits << ','
                  << row.writes << ',' << row.growth << ',' << row.batches << ',' << row.boxes << ','
                  << row.checked << ',' << row.lists << ',' << row.parts << ',' << row.reused << ',' << us
                  << '\n';
        }
        sp = 0;
    }
    void trap(Bus& b, Registers& r, u32 base, u32 svc, bool main, bool ready, u64 frame) {
        const u32 sites[] = {visit, finish, mainBox, partBox, extraBox, 0x175ac58};
        check(svc >= 76 && svc <= 81 && r[15] == base + sites[svc - 76] + 2, "scene site");
        if (svc == 81) {
            check(compare, "unexpected scene parts check");
            if (main && r[13] == sp && prediction.ptr) verifyParts(b);
            r[0] = r[8];
            return;
        }
        r[15] += 2;
        if (svc == 76) {
            if (main && !occupied()) begin(b, r, ready);
            if (main && r[13] == sp) {
                advance(b, r, base);
                if (r[4] == field + 196) {
                    r[15] = base + finish;
                    return;
                }
            }
            r[0] = b.load<u32>(r[4] + 8);
            r[1] = b.load<u32>(r[4] + 12);
        } else if (svc == 77) {
            if (main && r[13] == sp) end(b, frame);
            r[0] = b.load<u32>(r[13] + 164);
            r[1] = b.load<u32>(r[13] + 168);
        } else {
            check(compare, "unexpected scene comparison");
            if (svc == 78) r[8] = r[0] + r[11];
            if (svc == 79) r[11] = r[0] + r[9];
            if (svc == 80) r[5] = r[0] + r[10];
            observe(b, r, svc, main);
        }
    }
    static void validateCode(Bus& b, u32 base) {
        struct Site {
            u32 pc, size, crc;
        };
        static constexpr Site code[] = {
            {0x175a35c, 176, 0x9899814d},  {0x175a414, 188, 0x2b8d6c7f}, {0x175a52c, 176, 0x842079b5},
            {0x175a650, 2050, 0x5c562fe0}, {0x14b31dc, 26, 0xc930785c},  {0x14afa94, 168, 0xe870fcc0},
            {0x14b314c, 136, 0x79a5fe91},  {0x140b87a, 4, 0xde8e3439},   {0x1414008, 4, 0x6632535c},
            {0x14141da, 4, 0xde8e3439},    {0x21f4b68, 54, 0x423127ce},  {0x111db8c, 148, 0x0f9757d5},
            {0x1651bd0, 12, 0xf9566212},   {0x281884, 12, 0x26e98357},   {0x152ee9c, 18, 0x2363424e},
            {0x152fa22, 48, 0xf72ccc72},   {0x14afb48, 140, 0xe16dc5bd}, {0x16bd0c8, 26, 0xe246273b},
            {0x16bcf24, 420, 0x85c97c1c},  {0x1e14584, 56, 0xdb47afad},  {0x1e218e4, 106, 0x0a1e0847},
            {0x1e22064, 108, 0x12da0e80},  {0x1e21b18, 24, 0x7d8db29b},  {0x1e221c0, 4, 0xd64a0647},
            {0x1e7c918, 558, 0x1889b0f0}};
        for (auto [pc, size, crc] : code)
            check(guestBytesMatch(b.require(base + pc, size, RX), size, crc),
                  "unsupported scene code " + hex32(pc));
    }
    void install(Bus& b, u32 base, RefreshMode mode, bool metrics) {
        compare = mode == RefreshMode::Compare;
        b.enableSpanIndex();
        validateCode(b, base);
        b.thumbTrap(base + visit, 76);
        b.thumbTrap(base + finish, 77);
        if (compare) {
            b.thumbTrap(base + mainBox, 78);
            b.thumbTrap(base + partBox, 79);
            b.thumbTrap(base + extraBox, 80);
            b.thumbTrap(base + 0x175ac58, 81);
        }
        if (metrics) {
            trace.open("spatial.csv");
            check(trace.good(), "scene index log");
            trace
                << "frame,path,cells,objects,direct,roads,hits,writes,growth,batches,boxes,checked,lists,parts,reused,elapsed_us\n";
        }
    }
    void report(bool complete) {
        if (complete) check(!occupied(), "incomplete scene pass");
        printf(
            "spatial passes=%llu bypass=%llu objects=%llu direct=%llu roads=%llu hits=%llu writes=%llu "
            "growth=%llu batches=%llu boxes=%llu checked=%llu lists=%llu parts=%llu reused=%llu pending=%u\n",
            passes, bypass, objects, direct, roads, hits, writes, growth, batches, boxes, checked, lists,
            partsCount, reused, unsigned(occupied()));
    }
};
