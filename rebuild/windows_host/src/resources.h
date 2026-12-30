#pragma once
#include "bus.h"
#include "decode.h"
#include "resource_ahead.h"

// The game's one-shot raw DEFLATE wrapper takes (out, capacity, in, size).
// Streaming zlib, ZIP files, partial frames and unusual sizes stay on ARM.
struct ResourceBlocks : GuestFields {
    static constexpr u32 entry = 0x1f4a554, done = 0x1f4a59a;
    struct Work {
        vector<u8> scratch;
        u32 sp{}, output{}, inputSize{};
    };
    map<u32, Work> work;
    bool compare{};
    u64 decoded{}, checked{}, fallback{}, bytes{}, hostUs{}, prefixed{};
    void install(Bus& b, u32 base, bool verify) {
        check(guestBytesMatch(b.require(base + 0x1f4a534, 154, RX), 154, 0xd580f7da) &&
                  guestBytesMatch(b.require(base + 0x1f4a80c, 732, RX), 732, 0xf4579a8d) &&
                  guestBytesMatch(b.require(base + 0x1f4b5e4, 500, RX), 500, 0xffd2346c),
              "unknown 4.07 raw resource block");
        compare = verify;
        b.thumbTrap(base + entry, 49);
        if (compare) b.thumbTrap(base + done, 50);
    }
    void trap(Bus& b, array<u32, 16>& r, u32 base, u32 tid, u32 svc, ResourceAhead* ahead = nullptr) {
        if (svc == 50) {
            check(compare && r[15] == base + done + 2, "bad DEFLATE return");
            if (auto it = work.find(tid); it != work.end() && it->second.sp) {
                auto& q = it->second;
                check(q.sp == r[13] && r[4] == 1 && r[9] == q.output && b.load<u32>(q.sp + 8) == q.inputSize &&
                          b.load<u32>(q.sp + 20) == q.scratch.size() &&
                          memcmp(q.scratch.data(), b.require(q.output, q.scratch.size(), 4),
                                 q.scratch.size()) == 0,
                      "guest resource inflate mismatch");
                q.sp = 0;
                ++checked;
            }
            r[0] = b.load<u32>(base + 0x1f4a5cc);
            return;
        }
        check(r[15] == base + entry + 2 && r[5] == r[13], "bad DEFLATE entry");
        r[0] = r[5];
        const u32 lr = r[14] - base, src = r[4], stored = r[8], dst = r[9], capacity = r[6];
        // Only 0x1f4a846 advances the input past a u32 output length while
        // forwarding the *container* size in r3. Bound the complete original
        // allocation and pass only its payload to zlib. Do not read past it.
        const u32 prefix = lr == 0x1f4a877 ? 4 : 0;
        if ((!prefix && lr != 0x1f4b777 && lr != 0x1f4b7a9) || src <= prefix || stored <= prefix || !capacity ||
            stored > 64u << 20 || capacity > 64u << 20 ||
            (u64(src - prefix) + stored > dst && u64(dst) + capacity > src - prefix)) {
            ++fallback;
            return;
        }
        const u32 size = stored - prefix;
        auto input = b.locate(src - prefix, stored, 4);
        auto output = b.locate(dst, capacity, 2);
        if (!input || !output || (prefix && word(input) != capacity)) {
            ++fallback;
            return;
        }
        auto& q = work[tid];
        check(!q.sp, "nested DEFLATE check");
        auto begin = chrono::steady_clock::now();
        q.scratch.resize(capacity);
        if (!prefix && ahead) ahead->nextFrames(b, src, size, capacity);
        const bool ready = ahead && ahead->copyReady(decoding::Kind::Deflate, input + prefix, size,
                                                     q.scratch.data(), capacity);
        bool ok = ready || decodeDeflateBlock(input + prefix, size, q.scratch.data(), capacity);
        if (ok && !compare) memcpy(output, q.scratch.data(), capacity);
        hostUs += chrono::duration_cast<chrono::microseconds>(chrono::steady_clock::now() - begin).count();
        if (!ok) {
            ++fallback;
            return;
        }
        ++decoded;
        if (prefix) ++prefixed;
        bytes += capacity;
        if (compare) {
            q.sp = r[13];
            q.output = dst;
            q.inputSize = size;
        } else {
            r[4] = 1;
            r[15] = base + done;
        }
    }
    void report() const {
        check(!compare || decoded == checked, "unfinished DEFLATE checks");
        printf("resources decoded=%llu bytes=%llu checked=%llu fallback=%llu host_us=%llu prefixed=%llu\n",
               decoded, bytes, checked, fallback, hostUs, prefixed);
    }
};
