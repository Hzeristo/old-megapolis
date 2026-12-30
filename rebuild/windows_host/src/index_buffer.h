#pragma once
#include "bus.h"

// A range borrows its bytes only until the next GL operation. No cache is
// retained for guest pointers: scratch arrays can change after every draw.
struct IndexRange {
    const u8* bytes{};
    u32 largest{};
    bool quads{};
    static u32 maximum(const u8* p, u32 count, u32 stride) {
        u32 high = 0;
        for (u32 i = 0; i < count; ++i) {
            u32 v = 0;
            memcpy(&v, p + size_t(i) * stride, stride);
            high = max(high, v);
        }
        return high;
    }
};

// Own a shadow of the GL storage, not an address in the guest. Replacing
// storage invalidates both the verified quad prefix and arbitrary ranges.
class IndexBuffer {
    struct Entry {
        u32 offset{}, count{}, stride{}, largest{};
    };
    array<Entry, 8> cache{};
    vector<u8> data;
    bool initialized{};
    u32 verified{}, cursor{};
    void invalidate() {
        cache = {};
        verified = cursor = 0;
    }
    void verifyPrefix() {
        // The first quad defines winding. Every subsequent quad must have
        // exactly that six-index sequence translated by four vertices.
        array<u16, 6> first{};
        if (data.size() < sizeof first) return;
        memcpy(first.data(), data.data(), sizeof first);
        u32 used = 0;
        for (u16 k : first) {
            if (k > 3) return;
            used |= 1u << k;
        }
        if (used != 15) return;
        verified = 6;
        for (u32 start = 4; start < 65536 && 2 * (verified + 6) <= data.size(); start += 4) {
            for (u32 i = 0; i < 6; ++i) {
                u16 index;
                memcpy(&index, data.data() + 2 * (verified + i), 2);
                if (index != start + first[i]) return;
            }
            verified += 6;
        }
    }

public:
    struct Stats {
        u64 hits{}, scans{}, regular{};
    };
    void replace(size_t size, const void* p) {
        invalidate();
        data.resize(size);
        initialized = p && size;
        if (initialized) {
            memcpy(data.data(), p, size);
            verifyPrefix();
        }
    }
    void update(u32 offset, u32 length, const void* p) {
        check(u64(offset) + length <= data.size() && p, "index subrange");
        invalidate();
        memcpy(data.data() + offset, p, length);
        if (!offset && length == data.size()) initialized = true;
        if (initialized) verifyPrefix();
    }
    bool contains(u32 offset, size_t length) const { return u64(offset) + length <= data.size(); }
    IndexRange range(u32 offset, u32 count, u32 stride, Stats& stats, bool reuse) {
        if (!initialized || !count || (stride != 1 && stride != 2 && stride != 4) ||
            !contains(offset, size_t(count) * stride))
            return {};
        const auto* p = data.data() + offset;
        if (reuse) {
            if (!offset && stride == 2 && count <= verified && count % 6 == 0) {
                ++stats.regular;
                return {p, count / 6 * 4 - 1, true};
            }
            for (auto& k : cache) {
                if (k.offset == offset && k.count == count && k.stride == stride) {
                    ++stats.hits;
                    return {p, k.largest, false};
                }
            }
        }
        ++stats.scans;
        const auto largest = IndexRange::maximum(p, count, stride);
        if (reuse) cache[cursor++ % cache.size()] = {offset, count, stride, largest};
        return {p, largest, false};
    }
};
