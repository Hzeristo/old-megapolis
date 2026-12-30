#pragma once
#include "bus.h"
#include "decode.h"

// The four tight, branch-local Thumb loops that materialize 4.07's SQim files.
// They run before the file cache and GLES upload, on the guest asset worker.
// Leave the last pixel on ARM, so the original register/flag side effects are
// preserved. In comparison mode ARM runs the entire loop, then we compare bytes.
struct PixelLoops {
    enum Kind { Premultiply, RGBA4, RGB565, Reduce, Count };
    struct Block {
        u32 start, bytes, crc;
    };
    static constexpr array<Block, Count> blocks{{{0x01f6d288, 64, 0x13397ef4},
                                                 {0x01f6d630, 36, 0x9192d48b},
                                                 {0x01f6d69e, 38, 0x46a329ac},
                                                 {0x01f6d914, 134, 0xafa3b66a}}};
    static constexpr u32 alias = 0x60002000;
    struct Expected {
        u32 addr;
        vector<u8> data;
    };
    map<u32, Expected> pending;
    array<u64, Count> pixels{};
    u64 slow{}, verified{}, hostNs{};

    void install(Bus& bus, u32 base) {
        vector<u8> page(4096);
        for (u32 i = 0; i < Count; i++) {
            const auto [offset, n, crc] = blocks[i];
            const auto pc = base + offset;
            auto original = bus.require(pc, n, RX);
            check(guestBytesMatch(original, n, crc), "unexpected 4.07 pixel loop");
            auto p = page.data() + i * 256;
            memcpy(p, original, n);
            p[n] = 13;
            p[n + 1] = 0xdf; // SVC 13 after the original backward conditional branch.
            const auto shift = 8 * (pc & 2);
            const auto word = bus.load<u32>(pc & ~3u);
            // Override only the translator's instruction fetch. The runtime ELF
            // image, guest data reads and files on disk are unchanged.
            bus.fetchOverrides.emplace(pc & ~3u, (word & ~(0xffffu << shift)) | (0xdf0cu << shift));
        }
        bus.map(alias, RX, move(page));
    }
    static void transform(u32 kind, u8* dst, const u8* src, u32 n, u32 step = 0, u32 row = 0) {
        if (kind == Premultiply) {
            for (u32 i = 0; i < n; i++, dst += 4, src += 4) {
                const unsigned a = src[3];
                for (int j = 0; j < 3; j++)
                    dst[j] = u8((unsigned(src[j]) * a) / 255);
                dst[3] = u8(a);
            }
        } else if (kind == RGBA4) {
            for (u32 i = 0; i < n; i++, dst += 2, src += 4) {
                dst[0] = (src[2] & 0xf0) | (src[3] >> 4);
                dst[1] = (src[0] & 0xf0) | (src[1] >> 4);
            }
        } else if (kind == RGB565) {
            for (u32 i = 0; i < n; i++, dst += 2, src += 3) {
                dst[0] = u8(((src[1] & 0xfc) << 3) | (src[2] >> 3));
                dst[1] = (src[0] & 0xf8) | (src[1] >> 5);
            }
        } else {
            for (u32 i = 0; i < n; i++, src += step, dst += 4) {
                for (unsigned j = 0; j < 4; j++)
                    dst[j] = u8((src[j] + src[j + step - 4] + src[j + row] + src[j + row + step - 4]) >> 2);
            }
        }
    }
    void enter(Bus& bus, array<u32, 16>& r, u32 base, u32 worker, bool compare) {
        u32 kind = 0;
        while (kind < Count && base + blocks[kind].start + 2 != r[15])
            ++kind;
        check(kind < Count, "unexpected pixel loop entry");
        r[15] = alias + kind * 256;
        u32 src = r[5], dst = r[0], count = r[6], step = 4, row = 0, out = 2;
        if (kind == Premultiply) {
            if (r[12] != 0x80808081 || r[0] % 4) {
                ++slow;
                return;
            }
            src = dst = r[1] - 1;
            out = 4;
            count = r[0] / 4;
        } else if (kind == RGB565)
            step = 3;
        else if (kind == Reduce) {
            count = r[1];
            step = r[14];
            row = r[3];
            dst = r[4] - 1;
            out = 4;
            if (step < 4 || step > 16384 || row > 0x10000000 || r[6] != row + step) {
                ++slow;
                return;
            }
        }
        if (!count || count > (1u << 24)) {
            ++slow;
            return;
        }
        const u64 readBytes = u64(count) * step + row;
        const u32 writeBytes = count * out;
        if (kind != Premultiply && u64(src) + readBytes > dst && u64(dst) + writeBytes > src) {
            ++slow;
            return;
        }
        const auto* input = bus.locate(src, readBytes, 4);
        auto* output = bus.locate(dst, writeBytes, 2);
        if (!input || !output) {
            ++slow;
            return;
        }
        if (compare) {
            check(!pending.contains(worker), "nested pixel loop");
            auto& record = pending[worker];
            record.addr = dst;
            record.data.resize(writeBytes);
            output = record.data.data();
        }
        const auto n = compare ? count : count - 1;
        const auto start = chrono::steady_clock::now();
        transform(kind, output, input, n, step, row);
        hostNs += chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now() - start).count();
        pixels[kind] += n;
        if (compare) return;
        if (kind == Premultiply) {
            r[0] = 4;
            r[1] += 4 * n;
        } else if (kind == Reduce) {
            r[1] = 1;
            r[4] += 4 * n;
            r[5] += step * n;
        } else {
            r[0] += 2 * n;
            r[5] += step * n;
            r[6] = 1;
        }
    }
    void leave(Bus& bus, array<u32, 16>& r, u32 base, u32 worker) {
        const auto kind = (r[15] - alias) / 256;
        check(kind < Count && r[15] == alias + kind * 256 + blocks[kind].bytes + 2,
              "unexpected pixel loop exit");
        if (auto it = pending.find(worker); it != pending.end()) {
            auto& record = it->second;
            auto actual = bus.require(record.addr, record.data.size(), 4);
            if (memcmp(record.data.data(), actual, record.data.size()))
                throw runtime_error("different native pixel output at " + hex32(blocks[kind].start));
            ++verified;
            pending.erase(it);
        }
        r[15] = base + blocks[kind].start + blocks[kind].bytes;
    }
};
