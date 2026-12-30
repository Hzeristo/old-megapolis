// Keep the engine's metadata, transform choices and ownership. Only substitute
// the read_image call for bounded, in-memory streams with a contiguous row table.
bool PngBridge::prepare(Bus& bus, Call& c, const Source& src, u32 rows, bool compare, Job& job) {
    if (!c.width || c.width > 4096 || !c.height || c.height > 4096 ||
        (c.pitch != c.width * 3 && c.pitch != c.width * 4))
        return false;
    auto base = bus.load<u32>(c.stream + 4);
    auto length = bus.load<u32>(c.stream + 8);
    auto position = bus.load<u32>(c.stream + 12);
    if (src.pos >= length || position > length || position < src.pos || length > 64 * 1024 * 1024) return false;
    if (!bus.locate(rows, 4 * c.height, 4)) return false;
    for (u32 i = 0; i < c.height; ++i)
        if (bus.load<u32>(rows + 4 * i) != c.start + c.pitch * i) return false;
    auto block = bus.locate(base, length, 4);
    auto dest = bus.locate(c.start, c.height * c.pitch, 2);
    if (!block || !dest) return false;
    if (compare) {
        c.expected.resize(c.height * c.pitch);
        dest = c.expected.data();
    }
    job = {block + src.pos,  dest,    compare ? nullptr : bus.require(c.stream + 12, 4, 2),
           length - src.pos, c.width, c.height,
           c.pitch,          src.pos, position};
    return true;
}

void Machine::pngTrap(u32 n, bool foregroundWork) {
    auto& r = cpu.Regs();
    check(r[15] == PngBridge::GATES + 2 + 4 * (n - 8) && (cpu.Cpsr() & 32), "invalid PNG gate");
    if (n == 8) {
        // sqc::png::png_image::decode installs a memory stream, whose read
        // callback at +0x1f69042 bounds memcpy by the remaining bytes.
        png.inputs.erase(threadId);
        if (r[2] == imageBase + 0x1f74b35 && r[14] == imageBase + 0x1f745df && bus.locate(r[1], 16, RW) &&
            bus.load<u32>(r[1]) == imageBase + 0x2d39c08 &&
            bus.load<u32>(imageBase + 0x2d39c08 + 20) == imageBase + 0x1f69043)
            png.inputs[threadId] = {r[1], r[0], bus.load<u32>(r[1] + 12)};
        r[15] = imageBase + 0x1fa15b8;
        return;
    }
    if (n == 9) {
        auto it = png.inputs.find(threadId);
        if (it != png.inputs.end()) {
            const auto src = it->second;
            png.inputs.erase(it);
            if (r[14] == imageBase + 0x1f74809 && src.handle == r[0]) {
                check(!png.active.contains(threadId), "nested PNG read");
                PngBridge::Call c{
                    r[14],      bus.load<u32>(r[9]),        bus.load<u32>(r[9] + 4), r[8], bus.load<u32>(r[1]),
                    src.object, chrono::steady_clock::now()};
                PngBridge::Job job;
                bool native =
                    (opt.fastPng || opt.verifyPng) && png.prepare(bus, c, src, r[1], opt.verifyPng, job);
                if (native) {
                    if (decodePool && threadId != MAIN_THREAD &&
                        images.submit(*decodePool, bus, threadId, c, r[1], job, r[0])) {
                        threads.at(threadId).wait = Wait::Decode;
                        yielding = true;
                        return;
                    }
                    // Preserve the original second-core experiment when the pool is off.
                    if (!decodePool && foregroundWork && c.pitch * c.height >= 131072 &&
                        dispatchWorker(job)) {
                        // The caller owns both buffers until read_image returns.
                        // Keep the metadata until native completion or ARM fallback.
                        png.active[threadId] = move(c);
                        return;
                    }
                    const auto before = TextureStats::Clock::now();
                    native = job.run(c.expectedOffset);
                    png.hostUs +=
                        chrono::duration_cast<chrono::microseconds>(TextureStats::Clock::now() - before)
                            .count();
                    if (!native) c.expected.clear();
                }
                if (native && !opt.verifyPng) {
                    ++png.native;
                    textures.decodeUs +=
                        chrono::duration_cast<chrono::microseconds>(chrono::steady_clock::now() - c.entry)
                            .count();
                    ++textures.decoded;
                    return;
                }
                if (!native) ++png.fallback;
                png.active[threadId] = move(c);
                r[14] = PngBridge::GATES + 9;
            }
        }
        r[15] = imageBase + 0x1fa0ff8;
        return;
    }
    auto c = move(png.active.at(threadId));
    png.active.erase(threadId);
    if (!c.expected.empty()) {
        const auto end = bus.load<u32>(c.stream + 12);
        const bool different =
            memcmp(c.expected.data(), bus.require(c.start, c.expected.size(), 4), c.expected.size()) != 0;
        if (different || end != c.expectedOffset) {
            if (++png.diverged <= 10)
                fprintf(stderr, "PNG mismatch %ux%u stride=%u input ARM=%u host=%u pixels=%d\n", c.width,
                        c.height, c.pitch, end, c.expectedOffset, different);
        } else
            ++png.verified;
    }
    textures.decodeUs +=
        chrono::duration_cast<chrono::microseconds>(chrono::steady_clock::now() - c.entry).count();
    ++textures.decoded;
    r[14] = c.lr;
}
