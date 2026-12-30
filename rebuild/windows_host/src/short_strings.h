#pragma once
#include "bus.h"
#include "decode.h"

// This client's GNU basic_string stores length, capacity and a signed COW
// count immediately before the bytes. Only operate on exact, ordinary slab
// allocations. The shared empty representation, aliased appends, large
// allocations and exceptional cases keep the original code.
struct ShortStrings : GuestFields {
    static constexpr u32 open[3] = {0x19b9a04, 0x22069e6, 0x2206df4};
    static constexpr u32 done[3] = {0x19b9a42, 0x22069da, 0x2206e32};
    struct Expected {
        u32 sp{}, cap{}, old{}, refs{};
        bool released{};
        vector<u8> bytes;
    };
    map<pair<u32, u32>, Expected> pending;
    array<u64, 3> hits{}, checks{}, misses{};
    bool compare{};
    void observeFree(Bus& b, u32 base, u32 tid, u32 addr, u32 lr) {
        // A different pthread can reuse a slab slot after free and before
        // the destructor epilogue. Observe the original call while still live.
        const auto kind = lr - base == 0x2206a09 ? 1u : lr - base == 0x2206b99 ? 2u : 0u;
        if (!kind) return;
        auto it = pending.find({tid, kind});
        if (it == pending.end()) return;
        auto& q = it->second;
        check(!q.released && addr + 12 == q.old && b.load<u32>(addr + 8) == q.refs - 1,
              "guest string release address or reference count mismatch");
        q.released = true;
    }
    void install(Bus& b, u32 base, bool verify) {
        struct Site {
            u32 start, size, crc;
        };
        static constexpr Site sites[] = {{0x019b99f4, 172, 0x994ab8d5}, {0x0220796c, 96, 0xc9603fd9},
                                         {0x022069c8, 88, 0xe3dad575},  {0x02206ddc, 112, 0x274e095f},
                                         {0x02206ab8, 260, 0x564e1cd0}, {0x021d5c0c, 84, 0x5a8254c5}};
        for (auto [addr, n, crc] : sites)
            check(guestBytesMatch(b.require(base + addr, n, RX), n, crc),
                  "unknown 4.07 string routine " + hex32(addr));
        compare = verify;
        for (u32 i = 0; i < 3; ++i) {
            b.thumbTrap(base + open[i], u8(34 + i));
            if (verify) b.thumbTrap(base + done[i], u8(37 + i));
        }
    }
    static void write(u8* p, u32 v) { memcpy(p, &v, 4); }
    static u8* header(Bus& b, u32 text) {
        const u32 rep = text - 12;
        if (rep < b.ceiling || rep >= Heap::LIMIT) return nullptr;
        auto& slab = b.slab(rep);
        const auto off = rep % Heap::slabBytes;
        if (off % slab.stride || off / slab.stride >= slab.lengths.size()) return nullptr;
        const u32 allocated = slab.lengths[off / slab.stride];
        if (allocated < 13) return nullptr;
        auto p = b.arena + (rep - Heap::BASE);
        if (word(p + 4) != allocated - 13 || word(p) > word(p + 4) || p[12 + word(p)] != 0) return nullptr;
        return p;
    }
    static u32 make(Bus& b, u32 cap, const u8* prefix, u32 n, const u8* suffix, u32 count) {
        u32 a = b.allocate(cap + 13);
        auto p = b.arena + (a - Heap::BASE);
        write(p, n + count);
        write(p + 4, cap);
        write(p + 8, 0);
        if (n) memcpy(p + 12, prefix, n);
        memcpy(p + 12 + n, suffix, count);
        p[12 + n + count] = 0;
        return a + 12;
    }
    void returned(Bus& b, array<u32, 16>& r, u32 tid, u32 kind) {
        if (auto it = pending.find({tid, kind}); it != pending.end()) {
            auto& q = it->second;
            check(q.sp == r[13], "string check stack");
            if (kind == 1) {
                if (int32_t(q.refs) > 0)
                    check(b.load<u32>(q.old - 4) == q.refs - 1, "COW release mismatch");
                else
                    check(q.released, "guest missed string release");
            } else {
                auto address = kind == 0 ? r[5] : b.load<u32>(r[4]);
                auto h = header(b, address);
                check(h && word(h) == q.bytes.size() && word(h + 4) == q.cap && word(h + 8) == 0 &&
                          memcmp(h + 12, q.bytes.data(), q.bytes.size()) == 0,
                      "ARM string layout or content mismatch");
                if (q.old) check(q.released, "append did not release prior storage");
            }
            pending.erase(it);
            ++checks[kind];
        }
        r[0] = kind == 0 ? r[5] : r[4];
    }
    void trap(Bus& b, array<u32, 16>& r, u32 base, u32 tid, u32 svc, bool concurrent) {
        const auto k = (svc - 34) % 3;
        if (svc >= 37) {
            check(compare && r[15] == base + done[k] + 2, "invalid string return");
            return returned(b, r, tid, k);
        }
        check(r[15] == base + open[k] + 2, "invalid string operation");
        auto expect = [&]() -> Expected& {
            auto [it, ok] = pending.try_emplace({tid, k});
            check(ok, "nested string operation");
            it->second.sp = r[13];
            return it->second;
        };
        if (k == 0) {
            const u32 n = r[1] - r[4];
            r[8] = n;
            r[15] += 2;
            if (n && n <= Heap::smallLimit - 13) {
                if (auto source = at(b, r[4], 0, n)) {
                    if (compare) {
                        auto& q = expect();
                        q.cap = n;
                        q.bytes.assign(source, source + n);
                    } else {
                        r[5] = make(b, n, nullptr, 0, source, n);
                        r[15] = base + done[0];
                    }
                    ++hits[0];
                    return;
                }
            }
        } else if (k == 1) {
            // The next CMP overwrites flags from the displaced SUBS.
            const u32 data = r[2];
            r[2] -= 4;
            if (!concurrent && r[0] == data - 12) {
                if (auto p = header(b, data)) {
                    auto refs = word(p + 8);
                    if (compare) {
                        auto& q = expect();
                        q.old = data;
                        q.refs = refs;
                    } else {
                        write(p + 8, refs - 1);
                        if (int32_t(refs) <= 0) b.release(data - 12);
                        r[15] = base + done[1];
                    }
                    ++hits[1];
                    return;
                }
            }
        } else {
            const u32 dst = r[3], suffix = r[1], n = r[2], count = r[5], oldCap = r[0];
            r[7] = n + count;
            if (!concurrent && n && count && n <= oldCap && oldCap <= Heap::smallLimit - 13 &&
                count <= Heap::smallLimit - 13 &&
                (u64(suffix) + count <= dst - 12 || u64(dst) + oldCap + 1 <= suffix)) {
                auto p = header(b, dst);
                auto src = at(b, suffix, 0, count);
                auto slot = b.locate(r[4], 4, RW);
                auto cap = (n + count <= oldCap) ? oldCap : max(n + count, oldCap * 2);
                if (p && src && slot && word(slot) == dst && word(p) == n && word(p + 4) == oldCap &&
                    int32_t(word(p + 8)) <= 0 && cap <= Heap::smallLimit - 13) {
                    if (compare) {
                        auto& q = expect();
                        q.cap = cap;
                        q.old = cap != oldCap ? dst : 0;
                        q.refs = word(p + 8);
                        q.bytes.assign(p + 12, p + 12 + n);
                        q.bytes.insert(q.bytes.end(), src, src + count);
                    } else {
                        if (cap != oldCap) {
                            const auto fresh = make(b, cap, p + 12, n, src, count);
                            write(p + 8, word(p + 8) - 1);
                            b.release(dst - 12);
                            write(slot, fresh);
                        } else {
                            memcpy(p + 12 + n, src, count);
                            write(p, n + count);
                            write(p + 8, 0);
                            p[12 + n + count] = 0;
                        }
                        r[15] = base + done[2];
                    }
                    ++hits[2];
                    return;
                }
            }
        }
        ++misses[k];
    }
    void report() const {
        check(pending.empty() && (!compare || checks == hits), "unfinished string verification");
        printf("strings hits=%llu,%llu,%llu checked=%llu,%llu,%llu fallback=%llu,%llu,%llu\n", hits[0], hits[1],
               hits[2], checks[0], checks[1], checks[2], misses[0], misses[1], misses[2]);
    }
};
