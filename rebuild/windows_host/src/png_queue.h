#pragma once
#include "decode_pool.h"
#include "texture.h"

// Only the VM owner touches this adapter. A pending read suspends the
// requesting guest pthread, not a host CPU. The caller retains its stream
// and row table for the duration of png_read_image.
struct PngQueue : GuestFields {
    struct Read {
        PngBridge::Call call;
        decoding::Ticket job;
        u32 rows, start, position, source, streamType, handle;
    };
    map<u32, Read> reads;
    u64 queued{}, committed{}, fallback{}, waitedUs{};
    bool submit(decoding::Executor& executor, Bus& b, u32 id, PngBridge::Call& call, u32 rows,
                const PngBridge::Job& req, u32 handle) {
        const auto size = req.pitch * req.height;
        if (size < 64 * 1024) return false;
        const u32 source = b.load<u32>(call.stream + 4);
        if (u64(source) + req.start + req.size > (1ull << 32) ||
            (u64(source) + req.start < u64(call.start) + size &&
             u64(call.start) < u64(source) + req.start + req.size))
            return false;
        auto job = executor.submit({decoding::Kind::Png, size, req.width, req.height, req.pitch},
                                   {req.input, req.size});
        if (!job) return false;
        check(!reads.contains(id), "duplicate async PNG");
        vector<u8>{}.swap(call.expected);
        const auto type = b.load<u32>(call.stream);
        reads.emplace(id, Read{move(call), move(job), rows, req.start, req.minimum, source, type, handle});
        ++queued;
        return true;
    }
    static bool unchanged(Bus& b, const Read& item) {
        const auto& c = item.call;
        const auto& job = *item.job;
        auto stream = at(b, c.stream, 0, 16);
        auto rows = at(b, item.rows, 0, c.height * 4);
        if (!stream || !rows || word(stream) != item.streamType || word(stream + 4) != item.source ||
            word(stream + 8) != item.start + job.input.size() || word(stream + 12) != item.position ||
            !b.locate(c.stream + 12, 4, 2) || !b.locate(c.start, job.output.size(), 2))
            return false;
        for (u32 y = 0; y < c.height; ++y)
            if (word(rows + 4 * y) != c.start + y * c.pitch) return false;
        auto src = at(b, item.source, item.start, u32(job.input.size()));
        return src && memcmp(src, job.input.data(), job.input.size()) == 0;
    }
    void finish(Bus& b, Read& item, PngBridge& png, TextureStats& stats, u32 id, array<u32, 16>& r, u32 base,
                bool compare) {
        auto& c = item.call;
        auto& job = *item.job;
        check(job.ready() && r[15] == PngBridge::GATES + 6 && r[14] == c.lr && r[0] == item.handle &&
                  r[1] == item.rows && r[8] == c.pitch,
              "async PNG continuation");
        png.hostUs += job.micros;
        const bool ok = job.success && job.used <= job.input.size() &&
                        item.start + job.used >= item.position && unchanged(b, item);
        if (ok) {
            c.expectedOffset = item.start + u32(job.used);
            ++committed;
            if (!compare) {
                memcpy(b.require(c.start, job.output.size(), 2), job.output.data(), job.output.size());
                b.store(c.stream + 12, c.expectedOffset);
                ++png.native;
                ++stats.decoded;
                stats.decodeUs += job.micros;
                return;
            }
            c.expected = move(job.output);
        } else {
            ++png.fallback;
            ++fallback;
        }
        // Original decoder is the oracle in compare mode, and the fallback
        // when the request changed. No speculative bytes have been published.
        png.active.emplace(id, move(c));
        r[14] = PngBridge::GATES + 9;
        r[15] = base + 0x1fa0ff8;
    }
};
