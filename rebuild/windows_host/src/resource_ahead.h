#pragma once
#include "bus.h"
#include "decode_pool.h"

// The owner supplies immutable payloads to an executor. A cache key is
// only a shortlist: match every byte again before publishing a result.
// Late predictions never stall a read. All other formats keep their
// existing synchronous decoder and the ARM comparison path.
class ResourceAhead : GuestFields {
    using Kind = decoding::Kind;
    using Key = tuple<Kind, u32, u32, u32, u32>;
    struct Entry {
        decoding::Ticket job;
        u64 use;
    };
    struct Stats {
        u64 issued{}, ready{}, late{}, failed{}, bytes{};
    };
    map<Key, Entry> entries;
    u64 order{}, reserved{};
    static constexpr u64 budget = 40ull << 20;
    decoding::Executor& executor;
    Stats frames, textures;
    const bool animation, texture;
    Stats& stats(Kind k) { return k == Kind::Lz4 ? textures : frames; }
    static Key key(Kind kind, const u8* p, u32 n, u32 cap) {
        return {kind, cap, n, word(p), word(p + n - 4)};
    }
    void drop(map<Key, Entry>::iterator it) {
        reserved -= get<1>(it->first) + get<2>(it->first);
        entries.erase(it);
    }
    void offer(Kind kind, const u8* p, u32 n, u32 cap, decoding::Lz4 codec = nullptr) {
        if (cap < 32768 || cap > 8u << 20 || n < 8 || n > 8u << 20) return;
        auto k = key(kind, p, n, cap);
        if (auto it = entries.find(k); it != entries.end()) {
            if (!memcmp(it->second.job->input.data(), p, n)) {
                it->second.use = ++order;
                return;
            }
            drop(it);
        }
        while (entries.size() >= 192 || reserved + n + cap > budget)
            drop(min_element(entries.begin(), entries.end(),
                             [](auto& a, auto& b) { return a.second.use < b.second.use; }));
        auto job = executor.submit({kind, cap, 0, 0, 0, codec}, {p, n});
        if (!job) return;
        ++stats(kind).issued;
        reserved += n + cap;
        entries.emplace(k, Entry{move(job), ++order});
    }
    static bool frameHeader(const u8* p, u32 n) {
        // Five 4.07 named-storage entries: group, frame id, two dimensions,
        // raw DEFLATE bytes. The group length includes the last four headers.
        return n >= 8 && n <= 8u << 20 && p[0] == 7 && word(p + 1) == 0xdd3ea8a5 && word(p + 5) == n + 36 &&
               p[9] == 2 && word(p + 10) == 0x03480064 && p[18] == 2 && word(p + 19) == 0xd5a78968 &&
               p[27] == 2 && word(p + 28) == 0xd5466a68 && p[36] == 6 && word(p + 37) == 0xf366a9eb &&
               word(p + 41) == n;
    }

public:
    ResourceAhead(decoding::Executor& e, bool sqf, bool sqi) : executor(e), animation(sqf), texture(sqi) {}
    void nextFrames(Bus& b, u32 src, u32 n, u32 cap) {
        if (!animation || src < 45 || n > 8u << 20) return;
        auto p = at(b, src - 45, 0, n + 45);
        if (!p || !frameHeader(p, n)) return;
        u32 cursor = 45 + n;
        for (u32 i = 0; i < 2; ++i) {
            // Require all bytes, from the current header to the next payload,
            // to be inside the very same live guest allocation.
            if (!at(b, src - 45, 0, cursor + 45)) break;
            const auto* next = p + cursor;
            const u32 size = word(next + 41);
            if (!frameHeader(next, size) || word(next + 14) != word(p + 14) + i + 1 ||
                word(next + 23) != word(p + 23) || word(next + 32) != word(p + 32) ||
                !at(b, src - 45, 0, cursor + 45 + size))
                break;
            offer(Kind::Deflate, next + 45, size, cap);
            cursor += 45 + size;
        }
    }
    void image(span<const u8> data, decoding::Lz4 codec) {
        if (!texture || !codec || data.size() < 22 || memcmp(data.data(), "SQimZ", 5)) return;
        const auto* p = data.data();
        const auto flags = p[5] & ~0x40;
        if (flags < 0x10 || flags > 0x12) return;
        const u32 width = p[6] | (p[7] << 8), height = p[8] | (p[9] << 8), size = word(p + 10);
        if (width > 4096 || height > 4096 || size != data.size() - 14) return;
        const u32 cap = width * height * (flags == 0x10 ? 4 : flags == 0x11 ? 2 : 3);
        if (cap >= 131072 && size < cap) offer(Kind::Lz4, p + 14, size, cap, codec);
    }
    bool copyReady(Kind kind, const u8* src, u32 size, u8* out, u32 cap) {
        if (size < 8) return false;
        auto it = entries.find(key(kind, src, size, cap));
        if (it == entries.end()) return false;
        auto& job = *it->second.job;
        if (memcmp(src, job.input.data(), size)) return false;
        auto& s = stats(kind);
        if (!job.ready()) {
            ++s.late;
            return false;
        }
        if (!job.success) {
            ++s.failed;
            drop(it);
            return false;
        }
        it->second.use = ++order;
        memcpy(out, job.output.data(), cap);
        ++s.ready;
        s.bytes += cap;
        return true;
    }
    void report() const {
        auto emit = [](const char* kind, const Stats& s) {
            printf("prefetch %s issued=%llu hits=%llu late=%llu failed=%llu bytes=%llu\n", kind, s.issued,
                   s.ready, s.late, s.failed, s.bytes);
        };
        emit("sqf", frames);
        emit("sqi", textures);
    }
};
