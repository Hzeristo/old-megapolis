#pragma once
// Guest-only data arena. Host pages are RW, never executable. Host services
// also check the particular live allocation, even when JIT page lookup is on.
using PageTable = array<u8*, A32::UserConfig::NUM_PAGE_TABLE_ENTRIES>;

struct Heap {
    static constexpr u32 BASE = 0x80000000, LIMIT = 0xe0000000, CHUNK = 1 << 20;
    u8* arena{};
    u8* direct = nullptr;
    u32 cursor = BASE, committed = BASE;
    u32 highWater = 0, used = 0, allocCount = 0;
    u64 freeCount = 0;
    // Small allocations dominate the runtime, notably the city catalog and
    // temporary strings. Slabs grow downwards, the coalescing heap grows up.
    // Allocation metadata stays outside guest memory.
    static constexpr u32 slabBytes = 65536, smallLimit = 512;
    struct Slab {
        u32 stride;
        vector<u16> lengths;
    };
    vector<Slab> slabs;
    array<vector<u32>, smallLimit / 16> freeSlots;
    u32 ceiling = LIMIT;
    map<u32, u32> live;
    // At most one large allocation can start in any smallLimit-byte
    // interval. Index only the first bytes of a span for the two city
    // passes. A miss still gets the complete live-range lookup.
    struct Start {
        u32 base{}, size{};
    };
    vector<Start> starts;
    void indexSpan(u32 p, u32 n) {
        const auto idx = (p - BASE) / smallLimit;
        if (idx >= starts.size()) starts.resize(idx + CHUNK / smallLimit);
        starts[idx] = {p, n};
    }
    void enableSpanIndex() {
        if (!starts.empty()) return;
        starts.resize(CHUNK / smallLimit);
        for (auto [p, n] : live) indexSpan(p, n);
    }
    const u8* spanPrefix(u32 addr, u32 n) {
        if (addr < BASE || addr >= LIMIT) return nullptr;
        if (addr < ceiling && !starts.empty()) {
            auto k = (addr - BASE) / smallLimit;
            if (k < starts.size()) {
                for (unsigned j = 0; j <= 1 && j <= k; ++j) {
                    auto item = starts[k - j];
                    auto delta = addr - item.base;
                    if (delta < item.size && n <= item.size - delta) return arena + (addr - BASE);
                }
            }
        }
        return locateLive(addr, n);
    }
    struct LiveRange {
        u32 start{}, size{};
        u64 epoch{};
    };
    array<LiveRange, 256> recent{};
    u64 epoch = 1;
    using Bins = multimap<u32, u32>;
    Bins bySize;
    map<u32, Bins::iterator> byAddress;
    unique_ptr<PageTable> pages;
    explicit Heap(bool callbacksOnly = false) {
        if (callbacksOnly) return;
        pages = make_unique<PageTable>();
        if (GetEnvironmentVariableW(L"CITY_FAST_MEMORY", nullptr, 0) &&
            !GetEnvironmentVariableW(L"A32_CHECKED", nullptr, 0)) {
            // Reserve VA, not RAM. The last guard also covers a word at
            // 0xffffffff. Only the actual guest mappings are committed.
            direct = static_cast<u8*>(VirtualAlloc(nullptr, (1ull << 32) + 65536, MEM_RESERVE, PAGE_NOACCESS));
        }
        arena = direct ? direct + BASE
                       : static_cast<u8*>(VirtualAlloc(nullptr, LIMIT - BASE, MEM_RESERVE, PAGE_NOACCESS));
        check(arena != nullptr, "virtual heap reservation failed");
    }
    ~Heap() {
        if (arena) VirtualFree(direct ? direct : arena, 0, MEM_RELEASE);
    }
    Heap(const Heap&) = delete;
    Heap& operator=(const Heap&) = delete;
    static u32 rounded(u32 n) { return (n + 15) & ~15u; }
    void remember(u32 p, u32 n) { byAddress.emplace(p, bySize.emplace(n, p)); }
    void commit(u32 first, u32 end) {
        check(VirtualAlloc(arena + (first - BASE), end - first, MEM_COMMIT, PAGE_READWRITE) != nullptr,
              "guest heap commit");
        for (u32 p = first; p < end; p += 4096)
            (*pages)[p >> 12] = arena + (p - BASE);
    }
    Slab& slab(u32 p) { return slabs[(LIMIT - 1 - p) / slabBytes]; }
    u16& slotAt(u32 p) {
        auto& s = slab(p);
        auto delta = p % slabBytes;
        check(delta % s.stride == 0 && delta / s.stride < s.lengths.size(), "invalid slab slot");
        return s.lengths[delta / s.stride];
    }
    u32 takeSlot(u32 n, u32 stride) {
        auto& slots = freeSlots[stride / 16 - 1];
        if (slots.empty()) {
            check(ceiling - committed >= slabBytes, "guest slab arena full");
            ceiling -= slabBytes;
            commit(ceiling, ceiling + slabBytes);
            const auto count = slabBytes / stride;
            slabs.push_back({stride, vector<u16>(count)});
            for (auto i = count; i; i--)
                slots.push_back(ceiling + (i - 1) * stride);
        }
        const auto start = slots.back();
        slots.pop_back();
        slotAt(start) = u16(n);
        return start;
    }
    u32 allocate(u64 requested, bool clear = false) {
        if (requested > 0x10000000) throw runtime_error("large guest allocation " + to_string(requested));
        const u32 n = max<u32>(u32(requested), 1);
        const u32 addr = n <= smallLimit ? takeSlot(n, rounded(n)) : takeSpan(n);
        if (clear) memset(arena + (addr - BASE), 0, n);
        used += n;
        highWater = max(highWater, used);
        ++allocCount;
        return addr;
    }
    u32 takeSpan(u32 n) {
        const u32 length = rounded(n);
        auto bin = bySize.lower_bound(length);
        u32 start;
        if (bin != bySize.end()) {
            const u32 left = bin->first - length;
            start = bin->second;
            byAddress.erase(start);
            bySize.erase(bin);
            if (left) remember(start + length, left);
        } else {
            check(length <= ceiling - cursor, "guest heap full");
            start = cursor;
            cursor += length;
            if (cursor > committed) {
                const u32 end = min(ceiling, (cursor + CHUNK - 1) & ~(CHUNK - 1));
                commit(committed, end);
                committed = end;
            }
        }
        live.emplace(start, n);
        if (!starts.empty()) indexSpan(start, n);
        return start;
    }
    void release(u32 p) {
        if (!p) return;
        if (p >= ceiling && p < LIMIT) {
            auto& n = slotAt(p);
            check(n != 0, "duplicate small free");
            used -= n;
            freeSlots[slab(p).stride / 16 - 1].push_back(p);
            n = 0;
            ++freeCount;
            return;
        }
        auto it = live.find(p);
        if (it == live.end()) throw runtime_error("invalid guest free " + hex32(p));
        used -= it->second;
        u32 len = rounded(it->second);
        if (!starts.empty()) starts[(p - BASE) / smallLimit] = {};
        live.erase(it);
        ++epoch;
        auto next = byAddress.lower_bound(p);
        if (next != byAddress.end() && next->first == p + len) {
            len += next->second->first;
            bySize.erase(next->second);
            next = byAddress.erase(next);
        }
        if (next != byAddress.begin()) {
            auto left = prev(next);
            if (left->first + left->second->first == p) {
                p = left->first;
                len += left->second->first;
                bySize.erase(left->second);
                byAddress.erase(left);
            }
        }
        if (p + len == cursor)
            cursor = p;
        else
            remember(p, len);
        ++freeCount;
    }
    // Exact starts only. Call enableSpanIndex before using this bounded
    // lookup for large objects. A stale address or an interior pointer is
    // never a valid independent vector allocation.
    u32 blockSize(u32 p) {
        if (p < BASE || p >= LIMIT) return 0;
        if (p < ceiling) {
            size_t k = (p - BASE) / smallLimit;
            return k < starts.size() && starts[k].base == p ? starts[k].size : 0;
        }
        auto& s = slab(p);
        u32 offset = p % slabBytes;
        auto i = offset / s.stride;
        return !(offset % s.stride) && i < s.lengths.size() ? s.lengths[i] : 0;
    }
    u32 allocationSize(u32 p) {
        if (p < ceiling || p >= LIMIT) return live.at(p);
        auto n = slotAt(p);
        check(n != 0, "invalid realloc");
        return n;
    }
    u32 remaining(u32 addr) {
        if (addr >= ceiling) {
            auto& s = slab(addr);
            const u32 index = (addr % slabBytes) / s.stride;
            const u32 offset = (addr % slabBytes) % s.stride;
            if (index < s.lengths.size() && offset < s.lengths[index]) return s.lengths[index] - offset;
            return 0;
        }
        // The guest never resizes live spans in place. Expire *all*
        // entries on large frees, including cached interior pages.
        auto& cached = recent[(addr >> 12) & 255];
        if (cached.epoch == epoch && addr - cached.start < cached.size)
            return cached.size - (addr - cached.start);
        auto it = live.upper_bound(addr);
        if (it == live.begin()) return 0;
        --it;
        cached = {it->first, it->second, epoch};
        u32 delta = addr - it->first;
        return delta < it->second ? it->second - delta : 0;
    }
    u8* locateLive(u32 addr, size_t n) {
        const auto extent = remaining(addr);
        return extent && n <= extent ? arena + (addr - BASE) : nullptr;
    }
};
