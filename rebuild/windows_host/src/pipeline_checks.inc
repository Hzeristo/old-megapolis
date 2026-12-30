static void testDispatchPhases() {
    Samples s;
    auto dispatch = [&](string_view entry, bool idle = false, u32 code = 3,
                        bool handoff = false) -> const Samples::Bucket& {
        const auto scope = s.measure(entry, idle, true);
        auto r = s.begin(scope, 5, !idle && !handoff, handoff);
        Samples::entered(r, code, 0x60000002, 0);
        s.end(r);
        return *scope.bucket;
    };
    s.frameTag = 119;
    const auto& draw = dispatch("nativeGLRender");
    const auto& idle = dispatch("nativeGLRender", true, 5);
    s.frameTag = 120;
    check(dispatch("nativeMotionSend", false, 6).name == "nativeMotionSend" &&
              dispatch("cityCamera").name == "cityCamera",
          "input charged to rendering");
    dispatch("nativeGLRender");
    dispatch("nativeGLRender", false, 5, true);
    check(draw.name == "render" && draw.first == 118 && draw.last == 120 && draw.bySvc[0][3].calls == 2 &&
              draw.bySvc[2][5].calls == 1 && draw.rows[0].calls == 1,
          "mixed render dispatches");
    check(idle.name == "idle" && idle.last == 119 && idle.bySvc[1][5].calls == 1 && idle.rows[0].calls == 1,
          "idle charged to the last foreground entry");

    ostringstream symbols, services;
    s.write(symbols, services, {"malloc"});
    s.frameTag = 121;
    const auto& tail = dispatch("nativeGLRender");
    s.frameTag = 0;
    s.frames = 121;
    s.phase = Samples::Phase::Drain;
    const auto& drain = dispatch("nativeGLRender");
    check(tail.name == "render" && tail.first == 120 && tail.last == 121 && drain.name == "drain_render" &&
              drain.first == drain.last && drain.last == s.frames &&
              dispatch("nativeGLRender", true).name == "drain_idle",
          "render tail mixed with drain");
    s.phase = Samples::Phase::Paused;
    check(dispatch("nativeOnPause", true).name == "pause_idle" &&
              dispatch("nativeOnStop").name == "nativeOnStop",
          "idle charged to lifecycle");
}

static void testJitSampler(Machine& m) {
    // Same Thumb loop, same finite slice budget. The sampling exits are
    // invisible to the scheduler even on a loop using exclusive accesses.
    using Point = tuple<array<u32, 16>, u32, u32, u32>;
    auto& b = m.bus;
    const auto prior = b.slice;
    auto run = [&](JitSampler* sampler) {
        vector<Point> stops;
        constexpr u32 value = DATA + 2048;
        m.start(CODE + 0x1d1, value, 10000000);
        m.cpu.Regs()[1] = value + 4;
        m.cpu.Regs()[2] = value + 8;
        b.store(value, 0u);
        b.store(value + 8, 1u);
        b.slice = 8192;
        for (int n = 0; n < 100; ++n) {
            b.svc = 0;
            auto result = sampler ? sampler->run(m.cpu, b, 7, 407) : m.cpu.Run();
            check(b.slice == 8192 && !b.fault && !b.invalidCallback, "probe corrupted guest budget");
            stops.emplace_back(m.cpu.Regs(), m.cpu.Cpsr(), b.load<u32>(value), b.svc);
            if (result == HR::UserDefined1) break;
            check(result == HR{} && !b.svc, "unexpected probe yield");
        }
        check(b.svc == 3 && b.load<u32>(value) == 8000 && stops.size() > 1, "incomplete JIT loop");
        return stops;
    };
    const auto original = run(nullptr);
    JitSampler sampler;
    sampler.start(1024);
    const auto sampled = run(&sampler);
    b.slice = prior;
    check(original == sampled && sampler.total > original.size(), "JIT sampling changed schedule");
    ostringstream out;
    sampler.drain(out, CODE, "owner");
    const auto body = out.str();
    check(u64(count(body.begin(), body.end(), '\n')) == sampler.total, "JIT trace lost hits");
    puts("PASS JIT PC sampling preserves exclusive loop, registers and slice sequence");
}

static void testIndexRanges() {
    IndexBuffer buffer;
    IndexBuffer::Stats stats;
    const u16 pairs[] = {0, 1, 2, 2, 1, 3, 4, 5, 6, 6, 5, 7};
    buffer.replace(sizeof pairs, pairs);
    auto get = [&](u32 off, u32 n, u32 stride = 2) { return buffer.range(off, n, stride, stats, true); };
    check(get(0, 12).quads && get(0, 12).largest == 7 && !get(0, 13).bytes, "quad range");
    check(get(8, 4).largest == 5 && get(8, 4).largest == 5 && stats.hits == 1, "range reuse");
    check(get(8, 4, 1).largest == 3 && !get(UINT32_MAX, 1).bytes, "index width/offset key");
    const u16 high = 13;
    buffer.update(12, 2, &high);
    check(get(0, 6).quads && !get(0, 12).quads && get(8, 4).largest == 13, "stale subrange");
    buffer.replace(sizeof pairs, nullptr);
    check(!get(0, 6).bytes, "orphaned element buffer");
    buffer.replace(sizeof pairs, pairs);
    check(get(8, 4).largest == 5, "replaced index buffer");
    SpriteIndices seq;
    seq.append(0, 6, get(0, 6));
    seq.append(4, 6, get(0, 6));
    check(seq.regular() && seq.count == 12 && equal(begin(pairs), end(pairs), seq.pattern.begin()),
          "quad winding");
    seq.append(8, 3, get(2, 3));
    check(seq.mixed == vector<u16>{0, 1, 2, 2, 1, 3, 4, 5, 6, 6, 5, 7, 9, 10, 10}, "mixed prefix");
    puts("PASS index range lifetime, widths and mixed winding");
}

// Deterministically pause jobs before execution. A cache hit requires
// both completion and a byte-for-byte match, independent of worker timing.
static void testResourceAhead() {
    using namespace decoding;
    struct Manual : Executor {
        vector<Ticket> jobs;
        Ticket submit(Request r, span<const u8> input) override {
            jobs.push_back(make_shared<Job>(r, input));
            return jobs.back();
        }
    } manual;
    ResourceAhead ahead(manual, true, true);
    Bus b;
    constexpr u32 capacity = 32768, packed = capacity + 5, stride = packed + 45;
    auto first = b.allocate(3 * stride);
    for (u32 i = 0; i < 3; ++i) {
        // One uncompressed DEFLATE block with the 4.07 SQF record header.
        const u8 header[] = {7,    0xa5,  0xa8, 0x3e, 0xdd, 41,   128,  0,    0,    2,    0x64, 0,    0x48,
                             3,    u8(i), 0,    0,    0,    2,    0x68, 0x89, 0xa7, 0xd5, 128,  0,    0,
                             0,    2,     0x68, 0x6a, 0x46, 0xd5, 64,   0,    0,    0,    6,    0xeb, 0xa9,
                             0x66, 0xf3,  5,    128,  0,    0,    1,    0,    128,  255,  127};
        auto p = b.require(first + i * stride, stride, 2);
        memcpy(p, header, sizeof header);
        memset(p + sizeof header, 17 + i, capacity);
    }
    ahead.nextFrames(b, first + 45, packed, capacity);
    check(manual.jobs.size() == 2 && !b.fault, "bounded SQF lookahead");
    auto src = b.require(first + stride + 45, packed, 2);
    vector<u8> result(capacity);
    auto read = [&] { return ahead.copyReady(Kind::Deflate, src, packed, result.data(), capacity); };
    check(!read(), "waited for an unfinished prediction");
    manual.jobs.at(0)->run();
    src[100] ^= 1;
    check(!read() && result == vector<u8>(capacity), "accepted a stale payload");
    src[100] ^= 1;
    check(read() && result == vector<u8>(capacity, 18), "wrong frame prediction");
    b.store<u32>(first + stride + 41, UINT32_MAX);
    ResourceAhead isolated(manual, true, true);
    isolated.nextFrames(b, first + 45, packed, capacity);
    isolated.nextFrames(b, first + stride * 2 + 45, packed, capacity);
    check(manual.jobs.size() == 2 && !b.fault, "malformed or end-of-allocation prefetch");
    const u8 sqi[] = {'S', 'Q', 'i', 'm', 'Z', 0x10, 0, 1, 128, 0, 8, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8};
    ahead.image(sqi, [](const char* in, char* out, int n, int size) {
        memset(out, in[n - 1], size);
        return size;
    });
    check(manual.jobs.size() == 3, "SQI not scheduled");
    manual.jobs.back()->run();
    result.resize(131072);
    check(ahead.copyReady(Kind::Lz4, sqi + 14, 8, result.data(), 131072) && result == vector<u8>(131072, 8),
          "SQI result mismatch");
    puts("PASS SQF and SQI prediction, readiness, exact bytes and invalidation");
}

// Exercise the traversal with a recording sink. A failed submission must
// not touch the next object, skip a cursor or consume its resource lifetime.
static void testSpriteRuns() {
    constexpr u32 base = 0x10000000;
    Bus b;
    auto block = [&](u32 n) { return b.allocate(n, true); };
    auto put = [&](u32 p, u32 v) { b.store(p, v); };
    auto sp = block(512), ctx = block(96), batch = block(404), map = block(64), list = block(16);
    put(sp + 4, ctx);
    put(ctx, base + 0x2ceb8e0);
    put(ctx + 8, batch);
    b.store(ctx + 80, 1.f);
    put(batch, base + 0x2d37a8c);
    put(map + 40, list);
    put(map + 44, list + 16);
    auto mgr = block(80);
    put(mgr, base + 0x2d2a4d0);
    array<u32, 4> items{}, data{};
    for (u32 i = 0; i < items.size(); ++i) {
        auto a = items[i] = block(28);
        auto s = block(24), desc = block(64), holder = data[i] = block(32);
        auto surf = block(12), pixels = block(64), tex = block(32);
        put(list + 4 * i, a);
        b.store(a, -12.f + i * 128.f);
        b.store(a + 4, 17.5f);
        put(a + 8, s);
        put(s, base + 0x2d2b5b8);
        put(s + 4, mgr);
        put(s + 12, desc);
        put(s + 16, holder);
        put(desc, base + 0x2d2a76c);
        put(desc + 16, 0xbf9c006e);
        put(desc + 36, 128);
        put(desc + 40, 128);
        put(holder, base + 0x2d2b3c4);
        put(holder + 4, 2);
        put(holder + 16, desc);
        put(holder + 20, surf);
        put(holder + 28, 0x65);
        put(surf, base + 0x2d37f1c);
        put(surf + 8, pixels);
        put(pixels, base + 0x2d37a44);
        put(pixels + 8, tex);
        put(pixels + 16, batch);
        b.store(pixels + 24, 128.f);
        b.store(pixels + 28, 128.f);
        b.store(pixels + 48, 1.f);
        put(tex, base + 0x2d3ab20);
        put(tex + 8, 3);
        put(tex + 12, 128);
        put(tex + 16, 128);
        put(tex + 24, 77 + i);
    }
    SpriteRuns path;
    SpriteRuns::Registers r{};
    r[13] = sp;
    r[5] = sp + 88;
    r[8] = list;
    r[9] = map;
    r[10] = 1;
    r[15] = base + 0x177718c;
    vector<u32> received;
    path.walk(b, base, r, true, false, [&](const auto& packet) {
        if (received.size() == 2) return false;
        if (received.empty())
            check(packet.xy == array<float, 8>{-12, 145.5, -12, 17.5, 116, 145.5, 116, 17.5}, "quad XY");
        received.push_back(packet.item);
        return true;
    });
    check(received == vector<u32>{items[0], items[1]} && r[8] == list + 4 && r[6] == items[1] &&
              r[15] == base + 0x1777346 && path.longest == 2,
          "partial sprite run cursor");
    for (u32 i = 0; i < data.size(); ++i)
        check(b.load<u32>(data[i] + 4) == (i < 2 ? 3u : 2u) &&
                  b.load<u8>(data[i] + 28) == (i < 2 ? 0x64 : 0x65),
              "partial sprite write");
    put(items[2] + 24, 9);
    r[8] += 4;
    r[15] = base + 0x177718c;
    path.walk(b, base, r, true, false, [](const auto&) -> bool { throw runtime_error("material escaped"); });
    check(r[6] == items[2] && r[15] == base + 0x177718e, "material transition did not return to ARM");

    auto object = block(448), filter = block(24);
    put(object, base + 0x2cb3074);
    put(object + 20, 51);
    b.store(object + 24, -2);
    b.store(object + 28, 92);
    put(object + 432, 123);
    put(object + 440, 2);
    array<u32, 28> table{};
    table[0] = 2;
    table[1] = 3;
    RoadSprites road;
    road.table = reinterpret_cast<const u8*>(table.data());
    road.dx = 100.25f;
    road.dy = 300.5f;
    SpriteRuns::Packet packet;
    packet.item = object;
    check(road.geometry(b, base, packet) == 123 &&
              packet.xy ==
                  array<float, 8>{4396.75, 2074.5, 4396.75, 2020.5, 4504.75, 2074.5, 4504.75, 2020.5} &&
              packet.uv[0] == .6328125f && packet.uv[7] == .10546875f,
          "road atlas cell");
    put(filter + 16, 51);
    road.excluded = filter;
    check(!road.geometry(b, base, packet), "ignored hidden road");
    road.excluded = 0;
    b.store<u8>(object + 444, 1);
    check(!road.geometry(b, base, packet) && !b.fault, "overlapping road geometry");
    puts("PASS sprite prefix, exact cursor, road atlas, resource state and material fallback");
}
