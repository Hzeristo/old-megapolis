#pragma once
#include "bus.h"
#include "resource_ahead.h"

// Desktop cache blocks must remain readable by the bundled 4.07 decoder.
// Use the bounded LZ4 API only. No guest library or host path comes from the app.
class Lz4Bridge {
    using Codec = decoding::Lz4;
    HMODULE library{};
    Codec encode{}, decode{};
    static constexpr u32 GATE = 0x60004000;
    static constexpr u32 ENCODE = 0x1ff289b, DECODE = 0x1ff28b1;
    struct CrossCheck {
        array<u32, 16> regs;
        u32 address, result, expect;
        bool compress;
    };
    map<u32, CrossCheck> checks;

public:
    u64 packed{}, unpacked{}, verified{}, fallback{};
    Codec decoder() const { return decode; }
    ~Lz4Bridge() {
        if (library) FreeLibrary(library);
    }
    void install(Bus& bus, u32 base) {
        wstring path = CITY_LZ4_DLL;
        replace(path.begin(), path.end(), L'/', L'\\');
        library = LoadLibraryExW(path.c_str(), nullptr,
                                 LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!library) {
            puts("LZ4 library unavailable, using guest codec");
            return;
        }
        encode = bit_cast<Codec>(GetProcAddress(library, "LZ4_compress_default"));
        decode = bit_cast<Codec>(GetProcAddress(library, "LZ4_decompress_safe"));
        if (!encode || !decode) {
            puts("LZ4 API unavailable, using guest codec");
            return;
        }
        check(bus.load<u32>(base + 0x2d59158) == base + ENCODE &&
                  bus.load<u32>(base + 0x2d58e48) == base + DECODE,
              "4.07 LZ4 linkage");
        bus.map(GATE, RX, {14, 0xdf, 0x70, 0x47, 15, 0xdf, 0x70, 0x47, 16, 0xdf, 0x70, 0x47});
        bus.store(base + 0x2d59158, GATE + 1);
        bus.store(base + 0x2d58e48, GATE + 5);
    }
    void trap(Bus& bus, array<u32, 16>& r, u32 base, u32 thread, u32 svc, bool compare,
              ResourceAhead* ahead = nullptr) {
        check(r[15] == GATE + 4 * (svc - 14) + 2, "LZ4 exit");
        if (svc == 16) {
            auto job = checks.at(thread);
            const u32 length = job.compress ? job.regs[2] : job.result;
            check(r[0] == length &&
                      !memcmp(bus.require(job.address, length, 4), bus.require(job.expect, length, 4), length),
                  "guest and native LZ4 outputs differ");
            bus.release(job.address);
            r = job.regs;
            r[0] = job.result;
            checks.erase(thread);
            ++verified;
            return;
        }
        const bool compress = svc == 14;
        const u32 from = r[0], to = r[1], n = r[2], cap = r[3];
        auto slow = [&]() {
            ++fallback;
            r[15] = base + (compress ? ENCODE : DECODE) - 1;
        };
        if (!n || !cap || n > 64u << 20 || cap > 64u << 20 || (u64(from) + n > to && u64(to) + cap > from))
            return slow();
        auto* src = bus.locate(from, n, 4);
        auto* out = bus.locate(to, cap, 2);
        if (!src || !out) return slow();
        const bool ready = !compress && ahead && ahead->copyReady(decoding::Kind::Lz4, src, n, out, cap);
        const int got = ready ? int(cap)
                              : (compress ? encode : decode)(reinterpret_cast<const char*>(src),
                                                             reinterpret_cast<char*>(out), int(n), int(cap));
        if (got <= 0 || u32(got) > cap) return slow();
        if (compress)
            ++packed;
        else
            ++unpacked;
        if (!compare) {
            r[0] = u32(got);
            return;
        }
        // Run the old ARM decoder over the new compressed block (or the original
        // source on a decode). Resume the caller only after all bytes agree.
        check(!checks.contains(thread), "nested LZ4 verification");
        const u32 room = compress ? n : cap;
        auto scratch = bus.allocate(room);
        checks.emplace(thread, CrossCheck{r, scratch, u32(got), compress ? from : to, compress});
        r[0] = compress ? to : from;
        r[1] = scratch;
        r[2] = compress ? u32(got) : n;
        r[3] = room;
        r[14] = GATE + 9;
        r[15] = base + DECODE - 1;
    }
};
