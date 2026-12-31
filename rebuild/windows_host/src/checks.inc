// No game files, server or display needed for these checks.
static void testMotion() {
    using Call = pair<string, vector<u32>>;
    vector<Call> calls;
    auto collect = [&](const char* name, vector<u32> values = {}) { calls.emplace_back(name, move(values)); };
    for (auto kind : {Desktop::Down, Desktop::Move, Desktop::Up})
        motion({kind, 13, 29}, 1440, collect);
    const vector<u32> pos = {0, bit_cast<u32>(13.f), bit_cast<u32>(1410.f)};
    check(calls == vector<Call>{{"nativeMotionDown", {1}},
                                {"nativeMotionAppendPoint", pos},
                                {"nativeMotionSend", {}},
                                {"nativeMotionMove", {}},
                                {"nativeMotionAppendPoint", pos},
                                {"nativeMotionSend", {}},
                                {"nativeMotionUp", {}},
                                {"nativeMotionAppendPoint", pos},
                                {"nativeMotionSend", {}}},
          "single pointer dispatch");
    calls.clear();
    motion({Desktop::Wheel, 4, 2, 120}, 1440, collect);
    check(calls.empty(), "wheel generated a touch");
    puts("PASS touch origin, pointer lifecycle and wheel isolation");
}

static void testEditor() {
    Desktop window;
    window.open(640, 400, false, false, false, false);
    using E = WindowsEditor;
    auto next = [&](E::Action action) {
        auto events = window.drain();
        check(events.size() == 1 && events.front().edit && events.front().edit->action == action,
              "editor event ordering");
        return *events.front().edit;
    };
    window.edit({E::Show, 1, u"公园"});
    next(E::Show);
    auto edit = FindWindowExW(window.hwnd, nullptr, L"Edit", nullptr);
    check(edit && SendMessageW(edit, EM_GETSEL, 0, 0) == MAKELONG(2, 2), "native editor prefill");
    SendMessageW(edit, WM_IME_STARTCOMPOSITION, 0, 0);
    SendMessageW(edit, EM_SETSEL, 0, 1);
    SendMessageW(edit, EM_REPLACESEL, TRUE, LPARAM(L"花"));
    check(window.drain().empty(), "IME preedit reached guest");
    SendMessageW(edit, WM_IME_ENDCOMPOSITION, 0, 0);
    auto update = next(E::Change);
    check(update.text == u"花园" && update.caret == 1, "committed IME selection");
    SendMessageW(edit, WM_CHAR, L'木', 0);
    auto newer = next(E::Change);
    window.edit({E::Change, 1, u"花", 1, update.revision});
    check(GetWindowTextLengthW(edit) == 3, "late edit correction overwrote typing");
    window.edit({E::Change, 1, u"花木", 2, newer.revision});
    check(GetWindowTextLengthW(edit) == 2 && window.drain().empty(), "guest write echoed");
    SendMessageW(edit, WM_KEYDOWN, VK_RETURN, 0);
    next(E::Enter);
    window.edit({E::Hide, 1});
    window.edit({E::Show, 2});
    next(E::Show);
    SendMessageW(edit, WM_KEYDOWN, VK_ESCAPE, 0);
    check(next(E::Hide).session == 2, "editor Escape fell through");

    const u32 codes[] = {0x1f3e1};
    const auto bitmap = smileBitmap(codes, 32);
    const auto* tail = bitmap.data() + bitmap.size() - 4;
    check(tail[0] * tail[1] + 4 == bitmap.size() && bit_cast<float>(tail[3]) > 0 &&
              any_of(bitmap.data(), tail, [](u32 pixel) { return pixel >> 24; }),
          "invalid SmileService bitmap or metrics");
}

static void testWheel() {
    using Input = Desktop::Input;
    const Input none{Desktop::Wheel};
    CityCamera c;
    c.view = 1;
    c.x = -37;
    c.y = 91;
    c.width = 800;
    c.height = 450;
    c.low = .14f;
    c.high = 1.f;
    c.zoom = .3f;
    const auto initial = c;
    WheelZoom wheel;
    WheelZoom::Clock::time_point t{};
    auto tick = [&](Input in, int ms) {
        t += chrono::milliseconds(ms);
        return wheel.advance(c, in, 3200, 1800, t);
    };
    auto run = [&](int delta, int count, int ms) {
        const auto before = c;
        int frames = 0;
        for (int i = 0; i < count || wheel.active(); ++i) {
            check(i < 200, "zoom never settled");
            auto s = tick({Desktop::Wheel, 200, 199, i < count ? delta : 0}, i == 3 ? 250 : ms);
            if (!s.zoom) continue;
            check((s.zoom - c.zoom) * delta > 0 && abs(log(s.zoom / c.zoom)) < .067,
                  "non-monotone zoom or hitch");
            // Independent device-space projection, including the bottom origin.
            check(abs((before.x + 50.) / before.zoom * s.zoom - s.x - 50.) < .001 &&
                      abs((before.y + 400.) / before.zoom * s.zoom - s.y - 400.) < .001,
                  "cursor drift");
            c.zoom = s.zoom;
            c.x = s.x;
            c.y = s.y;
            wheel.last = c;
            ++frames;
        }
        return frames;
    };
    check(run(120, 1, 10) >= 5 && abs(c.zoom - .4f) < 1e-6, "single detent");
    for (auto count : {1, 4, 8, 120}) {
        c = initial;
        run(120 / count, count, 7);
        check(abs(c.zoom - .4f) < 1e-6, "lost sub-detent input");
        run(-120, 1, 17);
        check(abs(c.zoom - .3f) < 1e-6, "opposite detents did not cancel");
    }
    run(2400, 1, 10);
    check(c.zoom == c.high && !run(120, 1, 10), "maximum zoom");
    run(-2400, 1, 10);
    check(c.zoom == c.low && !run(-120, 1, 10), "minimum zoom");
    c = initial;
    const Input up{Desktop::Wheel, 100, 80, 120};
    auto first = tick(up, 10);
    check(first.zoom > c.zoom, "zoom did not start");
    c.zoom = first.zoom;
    c.x = first.x;
    c.y = first.y;
    wheel.last = c;
    auto reversed = tick({Desktop::Wheel, 2800, 1699, -120}, 16);
    check(reversed.zoom < first.zoom && reversed.zoom > initial.zoom &&
              abs((initial.x + 25.) * reversed.zoom / initial.zoom - reversed.x - 25.) < .001 &&
              abs((initial.y + 429.75) * reversed.zoom / initial.zoom - reversed.y - 429.75) < .001,
          "pointer drift on a continuous reversal");
    auto packet = [&](int ms, float x, int delta) {
        const auto at = t + chrono::milliseconds(ms);
        return Input{Desktop::Wheel, x, 199, delta, at, at};
    };
    auto burst = packet(160, 800, 45);
    burst.prependWheel(packet(90, 400, 15));
    check(burst.delta == 60 && burst.x == 400, "coalesced wheel moved its pivot");
    auto next = packet(341, 1200, 60);
    next.prependWheel(burst);
    check(next.delta == 120 && next.x == 1200, "old wheel pivot crossed a pause");
    tick(burst, 420);
    check(wheel.ax == 25, "render stall broke a continuous gesture");
    tick(next, 10);
    check(wheel.ax == 300, "new gesture did not retarget");
    wheel.cancel();
    c.zoom = c.high;
    check(!tick(up, 10).zoom && !wheel.active(), "zoom beyond upper bound");
    tick({Desktop::Wheel, 2800, 1699, -120}, 38);
    check(wheel.ax == 25 && wheel.active(), "zoom limit lost the gesture pivot");
    ++c.view;
    check(!tick(none, 10).zoom && !wheel.active(), "zoom followed a stale scene");
    c = initial;
    tick(up, 10);
    c.x += 1;
    check(!tick(none, 10).zoom && !wheel.active(), "external navigation overridden");
    tick(up, 10);
    c = {};
    check(!tick(up, 10).zoom && !wheel.active(), "zoom without a camera");
    puts("PASS wheel anchor, precision, timing, bounds and cancellation");
}

static void testCameraCommit(Machine& m) {
    auto& b = m.bus;
    const u32 view = b.allocate(1232, true), table = b.allocate(384, true);
    b.store(view, table);
    // Each synthetic method returns its vtable slot via SVC, then BX LR.
    constexpr u32 methods = CODE + 4096;
    vector<u8> stubs;
    for (u32 slot : {52u, 54u, 77u, 81u}) {
        b.store(table + slot * 4, methods + u32(stubs.size()) + 1);
        stubs.insert(stubs.end(), {u8(slot), 0xdf, 0x70, 0x47});
    }
    b.map(methods, RX, move(stubs));
    m.start(CityCamera::commit, view);
    auto& r = m.cpu.Regs();
    r[1] = bit_cast<u32>(.375f);
    r[2] = bit_cast<u32>(102.25f);
    r[3] = bit_cast<u32>(-84.f);
    r[4] = 99;
    r[5] = 101;
    m.markCall();
    check(m.stop() == 77 && r[0] == view && r[1] == bit_cast<u32>(.375f) && r[2] == 0, "camera zoom ABI");
    check(m.stop() == 54 && r[0] == view && r[2] == 1 && b.load<float>(r[1]) == 102.25f &&
              b.load<float>(r[1] + 4) == -84.f,
          "camera scroll ABI");
    check(m.stop() == 52 && r[1] == view && r[0] == view + 1192, "camera projection ABI");
    b.store(r[0], 91.f);
    b.store(r[0] + 4, -83.5f);
    check(m.stop() == 81 && r[0] == view && b.load<float>(view + 1192) == 91.f &&
              b.load<float>(view + 1196) == -83.5f,
          "camera published before projection");
    check(m.stop() == 3 && r[13] == TOP, "camera stack");
    m.checkReturn();
    b.release(table);
    b.release(view);
    puts("PASS ARM camera transaction and aligned projection publication");
}

static void testCameraBinding() {
    Bus b;
    constexpr u32 base = 0x50000000;
    auto block = [&](u32 size) { return b.allocate(size, true); };
    const auto fw = block(624), core = block(8), server = block(128), root = block(152);
    const auto parent = block(160), scene = block(1232);
    b.map(base + QuestQueries::frameworkSlot, RW, vector<u8>(4));
    b.store(base + QuestQueries::frameworkSlot, fw);
    b.store(fw, base + 0x02c38218);
    b.store(fw + 28, core);
    b.store(fw + 620, parent);
    b.store(core + 4, server);
    b.store(server, base + 0x02d23f98);
    b.store(server + 8, root);
    b.store(server + 120, server + 120);
    b.store(server + 124, server + 120);
    b.store(root, base + 0x02d34d98);
    b.store(root + 148, server);
    b.store(parent, base + 0x02cead78);
    b.store(parent + 12, root);
    b.store(parent + 152, scene);
    b.store(scene, base + 0x02ceb230);
    b.store(scene + 4, scene);
    b.store(scene + 12, parent);
    b.store(scene + 1000, base + 0x02ceb454);
    b.store(scene + 36, 800.f);
    b.store(scene + 40, 450.f);
    b.store(scene + 392, 4000.f);
    b.store(scene + 396, 1500.f);
    b.store<u8>(scene + 576, 1);
    b.store(scene + 600, .4f);
    b.store(scene + 604, .14f);
    b.store(scene + 608, .95f);
    auto read = [&] { return CityCamera::read(b, base); };
    auto camera = read();
    check(camera.view == scene && camera.low == .3f && camera.high == .95f, "camera geometry");
    b.store(server + 120, scene);
    check(!read().view, "camera behind a modal");
    b.store(server + 120, server + 120);
    b.store(parent + 12, 0u);
    check(!read().view, "detached country");
    b.store(parent + 12, root);
    check(read().view == scene, "reattached country");
    b.release(scene);
    check(!read().view && !b.fault, "dangling scene");
    check(block(1232) == scene && !read().view, "recycled scene allocation");
    puts("PASS city camera binding and modal isolation");
}

static void testTextureCatalog() {
    using Data = VirtualFiles::Data;
    auto text = [](const string& value) { return make_shared<Data>(value.begin(), value.end()); };
    auto image = [&](bool low) {
        auto bytes = text("SQimZ");
        bytes->push_back(low ? 0x50 : 0x10);
        bytes->insert(bytes->end(), {1, 0, 1, 0, 4, 0, 0, 0, 12, 23, 45, 255});
        return bytes;
    };
    const string header = "<cache version='108' migrate='1' >", footer = "</cache>";
    const string city = "<entry revision_hi='103' revision_low='103' >tower</entry>";
    const string tile = "<entry revision_hi='108' revision_low='0' >earth_mip</entry>";
    auto fixture = [&] {
        AssetCatalog c;
        c.add("revisions2.xml", text(header + city + tile + footer));
        c.add("01/tower.sqi2", image(true), 10);
        c.add("02/subdivs/earth_mip.sqi", image(false), 8);
        return c;
    };
    auto names = [](const auto& plan) {
        set<string> paths;
        for (const auto& f : plan.files) paths.insert(f.key);
        return paths;
    };
    auto manifest = [](const auto& plan) {
        const auto& value = *plan.files.at(0).data;
        return string(value.begin(), value.end());
    };
    auto partial = fixture();
    partial.add("03/unknown.sqi2", image(true));
    auto fixed = move(partial).select(4096, 10, 1024);
    check(names(fixed) == set<string>{"revisions2.xml", "02/subdivs/earth_mip.sqi"} &&
              manifest(fixed) == header + tile + footer && fixed.missing == 1,
          "cache advertised missing originals");
    auto wrong = fixture();
    wrong.add("01/tower.sqi", image(true));
    check(names(move(wrong).select(4096, 10, 1024)) == names(fixed), "thumbnail used as full image");
    auto otherBucket = fixture();
    otherBucket.add("02/tower.sqi", image(false));
    check(names(move(otherBucket).select(4096, 10, 1024)) == names(fixed), "cross-bucket texture pair");
    auto whole = [&] {
        auto c = fixture();
        c.add("01/tower.sqi", image(false), 1);
        c.add("01/tower.plist", text("atlas"), 2);
        return c;
    };
    // Only the thumbnail was recently used. All its siblings have to follow it.
    const size_t cap = (header + city + footer).size() + 2 * 18 + 5;
    auto full = whole().select(cap, 10, 1024);
    check(names(full) == set<string>{"revisions2.xml", "01/tower.sqi", "01/tower.sqi2", "01/tower.plist"} &&
              full.bytes == cap && full.evicted == 1 && manifest(full) == header + city + footer,
          "non-atomic cache eviction");
    check(names(whole().select(cap - 1, 10, 1024)) == names(fixed) &&
              names(whole().select(4096, 3, 1024)) == names(fixed),
          "partial group crossed byte or entry limit");
    AssetCatalog again;
    for (const auto& file : full.files) again.add(file.key, file.data);
    auto restored = move(again).select(cap, 10, 1024);
    check(names(restored) == names(full) && manifest(restored) == manifest(full) && !restored.missing,
          "evicted asset reappeared after restore");
    auto bad = fixture();
    bad.add("revisions2.xml", text(header + "<entry broken/>" + footer));
    check(move(bad).select(4096, 10, 1024).files.empty(), "bad index should load cold");
    puts("PASS texture revisions, paired eviction and legacy cache recovery");
}

static void testTextures() {
    // A two-pixel RGBA scanline with a half-transparent and a transparent pixel.
    const u8 image[] = {137, 80, 78,  71,  13, 10, 26,  10,  0,  0,   0,   13,  73,  72,  68, 82, 0,  0,   0,
                        2,   0,  0,   0,   1,  8,  6,   0,   0,  0,   244, 34,  127, 138, 0,  0,  0,  17,  73,
                        68,  65, 84,  120, 1,  99, 248, 239, 32, 208, 32,  194, 244, 159, 1,  0,  14, 245, 2,
                        229, 11, 238, 239, 56, 0,  0,   0,   0,  73,  69,  78,  68,  174, 66, 96, 130};
    u8 rgba[8]{};
    size_t used = 0;
    const u8 plain[] = {255, 64, 16, 128, 20, 2, 255, 0};
    check(decodePng(image, sizeof image, 2, 1, 8, rgba, &used) && used == 58 &&
              !memcmp(rgba, plain, sizeof rgba),
          "PNG data or stream position");
    check(!decodePng(image, 47, 2, 1, 8, rgba, &used) && !decodePng(image, sizeof image, 3, 1, 12, rgba, &used),
          "truncated or mismatched PNG");
    {
        decoding::Pool pool(2, 2 * (sizeof image + 8));
        decoding::Request request{decoding::Kind::Png, 8, 2, 1, 8};
        vector<u8> source(begin(image), end(image));
        auto a = pool.submit(request, source);
        auto bad = pool.submit(request, {source.data(), 47});
        source.assign(source.size(), 0);
        check(a && bad && !pool.submit(request, image), "decode budget");
        pool.stop();
        check(a->ready() && a->success && a->used == used &&
                  equal(a->output.begin(), a->output.end(), begin(plain)) && bad->ready() && !bad->success &&
                  pool.finished == 2 && pool.failed == 1 && !pool.submit(request, image),
              "decode lifetime, truncation or shutdown");
        Bus b;
        const auto rows = b.allocate(4), stream = b.allocate(16, true), src = b.copy(image, sizeof image);
        const auto dst = b.allocate(8, true);
        b.store(stream + 4, src);
        b.store(stream + 8, u32(sizeof image));
        b.store(stream + 12, 32u);
        b.store(rows, dst);
        PngQueue::Read item{{123, 2, 1, 8, dst, stream}, a, rows, 0, 32, src, 0, 0};
        check(PngQueue::unchanged(b, item), "PNG snapshot");
        b.store(rows, dst + 1);
        check(!PngQueue::unchanged(b, item), "stale PNG rows");
        b.store(rows, dst);
        b.store<u8>(src + 10, 0xff);
        check(!PngQueue::unchanged(b, item), "stale PNG bytes");
        PngQueue pending;
        PngBridge bridge;
        TextureStats stats;
        array<u32, 16> regs{};
        regs[1] = rows;
        regs[8] = 8;
        regs[14] = 123;
        regs[15] = PngBridge::GATES + 6;
        pending.finish(b, item, bridge, stats, 5, regs, 0x10000000, false);
        check(regs[15] == 0x11fa0ff8 && regs[14] == PngBridge::GATES + 9 && bridge.fallback == 1 &&
                  b.load<u64>(dst) == 0 && b.load<u32>(stream + 12) == 32,
              "stale PNG published");
        puts("PASS decode workers, bounded input snapshots, invalidation and shutdown");
    }
    memcpy(rgba, plain, sizeof rgba);
    PixelLoops::transform(PixelLoops::Premultiply, rgba, rgba, 2);
    const u8 premult[] = {128, 32, 8, 128, 0, 0, 0, 0};
    check(!memcmp(rgba, premult, sizeof rgba), "alpha premultiplication");
    u8 packed[4]{};
    PixelLoops::transform(PixelLoops::RGBA4, packed, plain, 2);
    check(packed[0] == 0x18 && packed[1] == 0xf4 && packed[2] == 0xf0 && packed[3] == 0x10, "RGBA4444");
    const u8 primaries[] = {255, 0, 0, 0, 255, 0};
    PixelLoops::transform(PixelLoops::RGB565, packed, primaries, 2);
    check(packed[0] == 0 && packed[1] == 0xf8 && packed[2] == 0xe0 && packed[3] == 7, "RGB565");
    const u8 square[] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16};
    PixelLoops::transform(PixelLoops::Reduce, packed, square, 1, 8, 8);
    check(packed[0] == 7 && packed[1] == 8 && packed[2] == 9 && packed[3] == 10, "mipmap box filter");
    check(AssetStore::asset("77/subdivs/earth.sqi") && AssetStore::asset("revisions2.xml") &&
              !AssetStore::asset("AB/../file.sqi") && !AssetStore::asset("AB/a.sqi.tmp") &&
              !AssetStore::asset("social_quantum_test_requests.xml") &&
              !AssetStore::asset("AB/preferences.txt"),
          "texture cache allowlist");
    VideoMemory video;
    check(video.suggestedMiB() == 512, "unavailable WDDM budget");
    video.dedicated = 8ull << 30;
    video.budget = 7ull << 30;
    video.usage = 128ull << 20;
    check(video.suggestedMiB() > 1024 && video.suggestedMiB() < 2048, "discrete texture budget");
    video.usage = video.budget - 1;
    check(video.suggestedMiB() == 512, "memory pressure");
    puts("PASS native PNG, SQim pixels, cache isolation and DXGI budget");
}

// Only the local integration gate sends this page from a verified APK.
// Execute the same four loops with generated inputs twice. In particular,
// some layouts (RGB565) need not occur in the current player's city.
static void comparePixelLoops(Machine& m) {
    _setmode(_fileno(stdin), _O_BINARY);
    constexpr u32 base = 0x10000000, page = base + 0x01f6d000;
    vector<u8> code(4096);
    receive(code.data(), code.size());
    m.bus.map(page, RX, move(code));
    m.pixelLoops.install(m.bus, base);
    constexpr u32 src = 0x31000000, dst = src + 0x4000;
    m.bus.map(src, RW, vector<u8>(32768));
    auto* data = m.bus.require(src, 32768, 2);
    for (u32 kind = 0; kind < PixelLoops::Count; kind++) {
        for (u32 n : {1u, 2u, 13u, 64u, 257u}) {
            vector<u8> original;
            array<u32, 16> regs{};
            u32 cpsr = 0;
            for (bool reference : {true, false}) {
                for (u32 i = 0; i < 32768; i++)
                    data[i] = u8(i * 103 + kind + n + (i >> 5));
                m.start((base + PixelLoops::blocks[kind].start) | 1);
                auto& r = m.cpu.Regs();
                r[13] = TOP - 128;
                if (kind == PixelLoops::Premultiply) {
                    r[1] = src + 1;
                    r[0] = n * 4;
                    r[12] = 0x80808081;
                } else if (kind == PixelLoops::Reduce) {
                    r[1] = n;
                    r[14] = 8;
                    r[3] = 8 * n;
                    r[6] = r[3] + 8;
                    r[5] = src;
                    r[4] = dst + 1;
                    m.bus.store(r[13] + 40, r[6]);
                } else {
                    r[6] = n;
                    r[0] = dst;
                    r[5] = src;
                    r[12] = 0xf000;
                    r[14] = 0xf00;
                    r[3] = 0xf0;
                }
                check(m.stop() == 12, "pixel dispatch");
                m.pixelLoops.enter(m.bus, r, base, MAIN_THREAD, reference);
                check(m.stop() == 13, "pixel loop completion");
                m.pixelLoops.leave(m.bus, r, base, MAIN_THREAD);
                if (reference) {
                    original.assign(data, data + 32768);
                    regs = r;
                    cpsr = m.cpu.Cpsr();
                } else {
                    check(!memcmp(original.data(), data, 32768), "different pixels or overwritten canary");
                    check(regs == r && cpsr == m.cpu.Cpsr(), "pixel loop register mismatch");
                }
            }
        }
    }
    check(!m.pixelLoops.slow && m.pixelLoops.verified == 20, "pixel gate bypassed");
    puts("PASS guest vs native pixels, all registers, flags and canaries");
}

static void testQuestQueries() {
    Bus mem;
    QuestQueries q;
    auto zero = [&](u32 n) { return mem.allocate(n, true); };
    auto str2 = [&](const char* text) {
        u32 p = zero(15);
        mem.store(p, 2u);
        mem.store(p + 4, 2u);
        memcpy(mem.require(p + 12, 3, 2), text, 3);
        return p + 12;
    };
    const auto tag = str2("Aa"), other = str2("B@");
    u32 key = zero(4), app = zero(616), provider = zero(100), root = zero(24), left = zero(24);
    mem.store(key, tag);
    mem.store(app + 608, provider);
    mem.store(provider + 96, root);
    mem.store(root + 8, left);
    u32 tags = zero(8), meta = zero(292);
    mem.store(tags, other);
    mem.store(tags + 4, tag);
    mem.store(meta + 284, tags);
    mem.store(meta + 288, tags + 8);
    for (auto [node, id] : {pair{root, 4u}, pair{left, 0xffffffffu}}) {
        mem.store(node + 16, id);
        mem.store(node + 20, meta);
    }
    u32 list = zero(32);
    u32 pos = list;
    for (u32 id : {4u, 4u, 0xffffffffu, 17u}) {
        auto obj = zero(12);
        mem.store(obj + 8, id);
        mem.store(pos, obj);
        pos += 8;
    }
    check(q.count(mem, app, list, pos, key) == 2, "quest distinct signed types");
    check(q.count(mem, app, list, pos, key, true) == 2 && q.count(mem, app, list, pos, key, true) == 2 &&
              q.reused == 1,
          "quest pass reuse");
    mem.store(mem.load<u32>(list + 16) + 8, 4u);
    check(q.count(mem, app, list, pos, key, true) == 1 && q.reused == 1, "quest type changed in place");
    mem.store(mem.load<u32>(list + 16) + 8, 0xffffffffu);
    check(q.count(mem, app, list, pos, key, true) == 2, "quest independent refresh");
    mem.store(meta + 288, tags + 4);
    check(q.count(mem, app, list, pos, key) == 0, "quest changed category");
    mem.store(left + 8, left);
    check(!q.infoFor(mem, root, 0xfffffffeu), "quest malformed tree");
    check(!q.count(mem, app, list, pos - 1, key) && !q.count(mem, app, list, pos + 8, key),
          "quest invalid field range");
    // "Aa" and "B@" have identical 33x hashes. Walk past a colliding node.
    {
        constexpr u32 link = 316;
        auto table = zero(24), buckets = zero(12), head = zero(4), first = zero(link + 8),
             last = zero(link + 8);
        mem.store(table + 4, 3u);
        mem.store(table + 8, 2u);
        mem.store(table + 20, buckets);
        mem.store(buckets + 4, head);
        mem.store(head, first + link);
        mem.store(first, other);
        mem.store(first + link, last + link);
        mem.store(first + link + 4, 5862151u);
        mem.store(last, tag);
        mem.store(last + link + 4, 5862151u);
        check(q.find(mem, table, str2("Aa")) == last, "quest colliding key");
        mem.store(first + link, first + link);
        check(!q.find(mem, table, tag), "quest invalid bucket");
        mem.store(table + 4, 0u);
        check(!q.find(mem, table, other) && !mem.fault, "quest fallback must not fault");
    }
    const u32 field = zero(16), a = zero(32), b = zero(32), point = zero(8);
    mem.store(field + 12, a);
    mem.store(a, b);
    mem.store(b, field + 12);
    for (auto region : {a, b}) {
        mem.store(region + 12, u32(-5));
        mem.store(region + 16, u32(-3));
        mem.store(region + 20, region == a ? 10u : 12u);
        mem.store(region + 24, 6u);
        mem.store(region + 28, region == a ? 1u : 2u);
    }
    check(q.area(mem, field, point) == 1, "first of overlapping bounds");
    mem.store(point, 5u);
    check(q.area(mem, field, point) == 2, "exclusive right edge");
    mem.store(point + 4, 3u);
    check(q.area(mem, field, point) == 0, "default area outside all bounds");
    mem.store(b, 0u);
    check(!q.area(mem, field, point), "invalid area list must defer to guest");
    puts("PASS transient quest sets, collisions, changing inputs and invalid layouts");
}

// Exercise the actual guest layouts with two independently specified objects.
// Expected counters start from the fixture data, never from a prior host result.
static void testIncremental() {
    Bus b;
    auto old = b.allocate(821);
    b.enableSpanIndex();
    check(b.spanPrefix(old + 17, 804) == b.locate(old + 17, 804, 4) && !b.spanPrefix(old + 17, 805),
          "indexed span bounds");
    b.release(old);
    check(!b.spanPrefix(old, 1), "indexed span after free");
    auto shorter = b.allocate(525), other = b.allocate(5200);
    check(shorter == old && !b.spanPrefix(old + 524, 2) &&
              b.spanPrefix(other + 4400, 800) == b.locate(other + 4400, 800, 4),
          "shorter allocation and interior slow lookup");
    b.release(shorter);
    b.release(other);
    check(!b.spanPrefix(shorter, 1) && !b.spanPrefix(other, 1), "coalesced indexed spans");
    const auto make = [&](u32 n) { return b.allocate(n, true); };
    const auto put = [&](u32 p, u32 v) { b.store<u32>(p, v); };
    const auto name = [&](string_view text) {
        const auto p = make(13 + u32(text.size()));
        put(p, u32(text.size()));
        put(p + 4, u32(text.size()));
        memcpy(b.require(p + 12, text.size() + 1, RW), text.data(), text.size());
        return p + 12;
    };
    constexpr u32 base = 0x50000000, iv = base + 0x2820008;
    const u32 app = make(600), game = make(1960), field = make(216), provider = make(104),
              catalog = make(560);
    b.map(base + QuestQueries::frameworkSlot, RW, vector<u8>(4));
    b.map(base + 0x2ed665c, RW, vector<u8>(24));
    b.map(iv - 8, RW, vector<u8>(216));
    put(base + QuestQueries::frameworkSlot, app);
    put(base + 0x2ed665c + 12, base + 0x2ed665c + 4);
    put(app + 584, game);
    put(game + 40, field);
    put(game + 24, catalog);
    put(provider, field);
    put(iv - 4, base + 0x2ca5b20);
    for (auto [off, fn] : initializer_list<pair<u32, u32>>{
             {96, 0xcd5391}, {100, 0xcd5397}, {104, 0xcd539d}, {108, 0xcd53a3}, {200, 0xcd5453}})
        put(iv + off, base + fn);
    const u32 methods = make(496);
    for (auto [off, fn] : initializer_list<pair<u32, u32>>{
             {280, 0x140b87f}, {340, 0x140b897}, {408, 0x1a30299}, {412, 0x1a302a5}, {492, 0x1a30a91}})
        put(methods + off, base + fn);
    const u32 key = name("A"), keys = make(4), info = make(504);
    put(keys, key);
    put(info, iv);
    put(info + 204, name("shop"));
    put(info + 212, name("shooting_building"));
    put(info + 284, keys);
    put(info + 288, keys + 4);
    put(info + 480, 3);
    put(info + 484, 10);
    put(info + 488, 2);
    put(info + 492, 4);
    const u32 area = make(32), head = field + 196, a = make(16), z = make(16), first = make(204),
              second = make(204);
    put(field + 12, area);
    put(area, field + 12);
    put(area + 20, 3);
    put(area + 24, 2);
    put(area + 28, 9);
    put(head, a);
    put(head + 4, z);
    put(a, z);
    put(a + 4, head);
    put(a + 8, first);
    put(z, head);
    put(z + 4, a);
    put(z + 8, second);
    for (u32 p : {first, second}) {
        put(p, methods);
        put(p + 16, info);
    }
    put(first + 120, 2);
    put(second + 24, 3);
    CityTotals city;
    auto totals = [&](const CityTotals::Sum& expected) {
        memset(b.require(game + 1248, 16, RW), 0, 16);
        put(game + 1952, 0);
        city.begin(game, TOP, field);
        bool seeded = city.ready;
        check(city.prepare(b, base, false) && city.fast() == seeded, "city refresh path");
        if (!seeded) {
            memcpy(b.require(game + 1248, 16, RW), expected.data(), 16);
            put(game + 1952, expected[4]);
        }
        city.verify(b);
        check(city.ready && city.totals == expected, "city fixture disagrees");
    };
    totals({6, 10, 4, 4, 2});
    put(second + 120, 2);
    totals({6, 20, 4, 8, 2});
    check(city.changed == 1, "one newly built object");
    totals({6, 20, 4, 8, 2});
    check(!city.changed, "unchanged city");
    put(info + 480, 4);
    totals({8, 20, 4, 8, 2});
    put(iv + 96, 0);
    city.begin(game, TOP, field);
    check(!city.prepare(b, base, false) && b.load<u32>(game + 1248) == 8, "unknown utility callback");
    put(iv + 96, base + 0xcd5391);
    const u32 map = provider + 8, buckets = make(8), slot = make(324);
    put(map + 4, 1);
    put(map + 8, 1);
    put(map + 20, buckets);
    put(buckets, buckets + 4);
    put(buckets + 4, slot + 316);
    put(slot, key);
    put(slot + 320, 5381 * 33 + 'A');
    put(slot + 4, 2);
    put(slot + 8 + 2 * 4, 2);
    put(slot + 36 + (7 * 8 + 2) * 4, 1);
    IncrementalRefresh harness;
    auto& q = harness.quests;
    b.map(TOP - 4096, RW, vector<u8>(4096));
    auto visitSecondary = [&] {
        Options opt;
        opt.questCounts = RefreshMode::Native;
        array<u32, 16> regs{};
        regs[4] = slot;
        regs[13] = TOP - 192;
        regs[15] = base + 0x135cf30;
        put(regs[13] + 12, provider);
        harness.trap(b, regs, base, 59, opt, true, true, 0);
        check(regs[15] == base + 0x135cf60 && !q.remainingAdds, "duplicate contribution");
    };
    auto project = [&]() {
        q.begin(provider, TOP, field);
        return q.prepare(b, base, false);
    };
    check(project() && !q.fast(), "counter first observation");
    q.verify(b);
    check(q.ready && project() && q.fast() && !q.changed && !q.updatedKeys, "clean acknowledgement");
    q.verify(b);
    put(first + 120, 5);
    put(second + 24, 1);
    check(project() && q.fast() && q.changed == 2 && q.updatedKeys == 1 && q.side.empty(),
          "state and region change");
    check(b.load<u32>(slot + 4) == 2 && b.load<u32>(slot + 16) == 1 && b.load<u32>(slot + 28) == 1 &&
              b.load<u32>(slot + 36 + (7 * 8 + 5) * 4) == 1 && b.load<u32>(slot + 36 + (7 * 8 + 2) * 4) == 1,
          "per-area delta");
    q.verify(b);
    put(second + 120, 3);
    check(project() && q.fast() && q.next() == z && q.next() == head && b.load<u32>(slot + 4) == 2 &&
              b.load<u32>(slot + 8 + 3 * 4) == 1 && b.load<u32>(slot + 36 + (7 * 8 + 3) * 4) == 1,
          "ARM residual row");
    check(q.remainingAdds == 1, "one residual classification");
    visitSecondary();
    q.verify(b);
    check(project() && q.fast() && q.updatedKeys == 2 && q.next() == z,
          "unchanged residual row must not write");
    visitSecondary();
    q.verify(b);
    put(slot + 4, 20);
    check(project() && !q.fast() && b.load<u32>(slot + 4) == 20, "external counter change");
    q.verify(b);
    check(!q.ready, "invalid seed reused");
    put(slot + 4, 2);
    check(project(), "rebind");
    q.verify(b);
    b.store<u8>(key, 'B');
    check(!q.table(b, false), "changed label");
    b.store<u8>(key, 'A');
    put(area + 28, 2);
    check(project() && !q.fast(), "area changed in place");
    put(area + 28, 9);
    check(project(), "reset area");
    q.verify(b);
    b.release(slot);
    check(!q.table(b, false) && !b.fault, "recycled counter storage");
    puts("PASS incremental state, area, totals, ARM side paths and stale bindings");
}

// Self-contained ARM32 fixtures exercise the actual publication, validation,
// branch and fall-through paths. No APK, JNI, timer or database is involved.
static void testPrerequisites() {
    using Engine = QuestPrerequisites;
    using Kind = Engine::Kind;
    using Verdict = Engine::Verdict;
    Engine::Work sample;
    auto plan = make_shared<Engine::Plan>();
    sample.plan = plan;
    sample.targets = {{0, true, false, false}};
    Engine::Rule rule{11, 12, 0, Kind::Id, 1};
    auto expect = [&](Verdict wanted) {
        check(Engine::evaluate(sample, rule) == wanted, "quest ID condition");
    };
    for (auto [state, mode, ok] : initializer_list<tuple<u32, u8, bool>>{{0, 1, false},
                                                                         {0, 2, true},
                                                                         {0, 3, false},
                                                                         {1, 1, true},
                                                                         {1, 2, false},
                                                                         {2, 3, true},
                                                                         {2, 1, false},
                                                                         {4, 1, false}}) {
        sample.targets[0].state = state;
        rule.mode = mode;
        expect(ok ? Verdict::Pass : Verdict::Fail);
    }
    sample.targets[0].special = true;
    expect(Verdict::Pass);
    sample.targets[0].timed = true;
    expect(Verdict::Fail);
    sample.targets[0].timed = false;
    rule.kind = Kind::League;
    expect(Verdict::Unknown);
    rule.mode = 5;
    expect(Verdict::Unknown);
    rule.mode = 1;
    sample.targets[0].known = false;
    expect(Verdict::Unknown);
    rule.kind = Kind::Parent;
    expect(Verdict::Unknown);
    sample.parents = {-1, 12, 20};
    sample.hasParents = true;
    expect(Verdict::Pass);
    rule.key = 11;
    expect(Verdict::Fail);
    rule.kind = Kind::Level;
    sample.level = 10;
    expect(Verdict::Fail);
    sample.level = 11;
    expect(Verdict::Pass);
    rule.kind = Kind::Event;
    expect(Verdict::Unknown);
    sample.noEvents = true;
    expect(Verdict::NoEvent);
    plan->rooms = {1, 3};
    rule.count = 2;
    sample.room = 0;
    expect(Verdict::Outside);
    sample.room = 3;
    expect(Verdict::NoEvent);

    // The worker sees only the detached values, even when the caller replaces
    // its plan while an old job is still executing.
    plan->rules.assign(512, rule);
    sample.answers.resize(plan->rules.size());
    plan.reset();
    {
        Engine::Worker worker;
        for (unsigned run = 0; run < 8; ++run) {
            sample.ticket = run + 1;
            sample.room = (run & 1) ? 0 : 1;
            worker.issue(move(sample));
            auto deadline = chrono::steady_clock::now() + chrono::seconds(2);
            while (!worker.collect(sample)) {
                check(chrono::steady_clock::now() < deadline, "forecast worker stalled");
                this_thread::yield();
            }
            check(sample.ticket == run + 1 && sample.answers.size() == 512 && worker.vacant() &&
                      all_of(sample.answers.begin(), sample.answers.end(),
                             [&](auto v) { return v == ((run & 1) ? Verdict::Outside : Verdict::NoEvent); }),
                  "forecast acquire/release");
        }
        worker.issue(move(sample)); // shutdown also owns the outstanding packet
    }
    Bus b;
    b.enableSpanIndex();
    const auto mem = [&](u32 n) { return b.allocate(n, true); };
    const auto put = [&](u32 at, u32 x) { b.store<u32>(at, x); };
    constexpr u32 base = 0x50000000;
    b.map(base + QuestQueries::frameworkSlot, RW, vector<u8>(4));
    b.map(base + 0x2d53338, RW, vector<u8>(4));
    b.map(TOP - 4096, RW, vector<u8>(4096));
    u32 f = mem(728), vt = mem(284), game = mem(680), proc = mem(540), refs = mem(12), log = mem(4);
    put(base + QuestQueries::frameworkSlot, f);
    put(f, vt);
    put(vt + 280, base + 0x19ec523);
    put(f + 584, game);
    put(f + 720, proc);
    put(f + 588, refs);
    put(f + 724, refs);
    put(refs + 4, 2);
    put(base + 0x2d53338, log);
    put(game + 76, 101);
    put(proc, base + 0x2c6c048);
    put(proc + 16, base + 0x2c6c14c);
    b.store<u8>(proc + 489, 1);
    u32 list = mem(24), key = mem(4), rqs = mem(8), dep = mem(56), parent = mem(28);
    u32 first = mem(432), second = mem(432), third = mem(432), target = mem(584);
    put(proc + 52, list);
    put(proc + 56, list + 24);
    put(list, first);
    put(list + 8, second);
    put(list + 16, third);
    for (auto item : {first, second, third}) {
        put(item, base + 0x2c6c920);
        b.store<u8>(item + 360, 1);
        b.store<u8>(item + 419, 1);
    }
    put(first + 76, 100);
    put(second + 76, 101);
    put(third + 76, 102);
    put(first + 288, rqs);
    put(first + 292, rqs + 4);
    put(rqs, dep);
    put(dep, base + 0x2c6d308);
    put(dep + 20, key);
    put(dep + 24, key + 4);
    put(key, 42);
    put(dep + 36, 1);
    put(second + 288, rqs + 4);
    put(second + 292, rqs + 8);
    put(rqs + 4, parent);
    put(parent, base + 0x2d14820);
    put(parent + 20, 77);
    put(parent + 24, proc + 400);
    put(third, base + 0x2c6cbb4);
    u32 index = mem(8), node = mem(20);
    put(proc + 32, 1);
    put(proc + 36, 1);
    put(proc + 48, index);
    put(index, index + 4);
    put(index + 4, node + 12);
    put(node, 42);
    put(node + 4, target);
    put(node + 8, refs);
    put(node + 16, 42);
    put(target, base + 0x2c6cbb4);
    put(target + 76, 42);
    check(Engine::lookup(b, base, proc, 42).known && !Engine::lookup(b, base, proc, 43).known,
          "live ID binding");
    put(target + 512, 10);
    check(!Engine::lookup(b, base, proc, 42).known, "deadline must use ARM");
    put(target + 512, 0);
    put(target + 568, 42);
    check(!Engine::lookup(b, base, proc, 42).known, "custom clock");
    put(target + 568, 0);
    Engine e;
    e.serial = true;
    array<u32, 16> r{};
    const auto setup = [&](u64 frame) {
        r = {};
        r[4] = proc;
        r[6] = list;
        r[0] = list + 24;
        r[8] = game;
        r[13] = TOP - 1024;
        e.begin(b, base, r, frame, true);
        r[8] = 0;
    };
    const auto scan = [&] {
        if (!e.running) return;
        for (u32 cursor = list; cursor < list + 24; cursor = r[6] + 8) {
            r[6] = cursor;
            r[15] = base + Engine::visitPC + 2;
            e.visit(b, base, r);
        }
        e.finish();
    };
    e.publish(b, base, f, 1, true);
    setup(2);
    scan();
    check(e.skipped == 3 && e.conditions == 2 && e.emptyEvents == 1, "fast sequence");
    // Change three independent inputs after publication.
    e.publish(b, base, f, 2, true);
    setup(3);
    u32 tree = mem(20);
    put(tree + 16, 77);
    put(proc + 408, tree);
    put(proc + 420, 1);
    put(target + 428, 1);
    put(proc + 516, list + 8);
    scan();
    check(e.skipped == 3 && e.other == 3, "changed status, parent and event must resume ARM");
    put(target + 428, 0);
    put(proc + 408, 0);
    put(proc + 420, 0);
    put(proc + 516, 0);
    e.publish(b, base, f, 3, true);
    put(game + 668, 4);
    setup(4);
    scan();
    check(e.stale == 1 && e.skipped == 3, "room switch");
    put(game + 668, 0);
    e.publish(b, base, f, 4, true);
    setup(5);
    put(key, 72);
    b.store<u8>(second + 360, 0);
    put(third + 428, 2);
    scan();
    check(e.skipped == 3 && e.invalidate, "changed definition or guarded branch");
    e.publish(b, base, f, 5, true);
    setup(7);
    scan();
    check(e.stale == 2 && e.skipped == 3, "missed frame");
    e.worker = make_unique<Engine::Worker>();
    e.pendingTicket = 100;
    setup(8);
    scan();
    check(e.late == 1 && !e.occupied() && e.skipped == 3, "absent result did not fall through");
    b.release(target);
    check(!Engine::lookup(b, base, proc, 42).known && !b.fault, "released target");
    puts("PASS quest prerequisites, nonblocking handoff, side effects and invalidation");
}

static void testCityScans(Bus& b) {
    for (const auto& [value, skippable] : initializer_list<pair<u64, bool>>{
             {0, true}, {1, false}, {7, false}, {8, true}, {9, true}, {UINT64_MAX, true}})
        check(CityScans::ignoreTime(value, 8, false, true) == skippable, "next field time");
    check(!CityScans::ignoreTime(100, 0, false, false) &&
              !CityScans::ignoreTime(0x100000007, 0x100000007, true, false) &&
              CityScans::ignoreTime(7, 0x100000007, true, false),
          "full-width field time");
    check(!CityScans::miss({2, 3, 1, 1}, {6, 6, 0, 0}, 3, 2, 0, 0, true) &&
              CityScans::miss({2, 3, 1, 1}, {9, 6, 0, 0}, 3, 2, 0, 0, true) &&
              CityScans::miss({2, 3, 1, 1}, {8, 8, 0, 0}, 3, 2, 0, 0, true),
          "half-open traffic cell");
    check(!CityScans::miss({u32(-4), 5, 1, 1}, {u32(-7), 10, 2, 2}, 2, 2, 0, 0, false) &&
              CityScans::miss({2, 3, 2, 3}, {100, 0, 1, 1}, 2, 2, 0, 0, false),
          "traffic geometry");
    auto zero = [&](u32 n) { return b.allocate(n, true); };
    constexpr u32 base = 0x50000000;
    auto obj = zero(100), info = zero(280), methods = zero(512);
    b.store(obj, methods);
    for (auto [offset, entry] : initializer_list<pair<u32, u32>>{{80, 0x140b7b5},
                                                                 {84, 0x140b7b9},
                                                                 {88, 0x140b7bd},
                                                                 {280, 0x140b87f},
                                                                 {340, 0x140b897},
                                                                 {412, 0x1a302a5},
                                                                 {492, 0x1a30a91},
                                                                 {436, 0x1a300cf},
                                                                 {440, 0x1a300f1}})
        b.store(methods + offset, base + entry);
    b.store(obj + 16, info);
    b.store(obj + 24, 11u);
    b.store(obj + 28, 9u);
    b.store(info + 12, 0x00050003u);
    CityScans scans;
    scans.views.resize(1u << CityScans::viewBits);
    auto box = scans.bounds(b, base, obj);
    check(box && box->x == 11 && box->y == 9 && box->w == 3 && box->h == 5, "field geometry");
    b.store<u8>(obj + 32, 1);
    box = scans.bounds(b, base, obj);
    check(box && box->w == 5 && box->h == 3, "rotation changed in place");
    const auto custom = zero(100), vt = zero(12), dims = zero(16);
    b.store(info + 264, custom);
    b.store(custom, vt);
    b.store(vt + 8, base + 0x13fac47);
    b.store(custom + 96, dims);
    b.store(dims, u32(-3));
    b.store(dims + 4, 4u);
    b.store(dims + 8, u32(-1));
    b.store(dims + 12, u32(-2));
    box = scans.bounds(b, base, obj);
    check(box && box->x == 8 && box->y == 13 && box->w == 1 && box->h == 2, "relative drawing bounds");
    b.store(dims + 8, 2u);
    box = scans.bounds(b, base, obj);
    check(box && box->x == u32(-3) && box->y == 4 && box->w == 2, "absolute drawing bounds");
    b.store(vt + 8, base + 0x1406079);
    check(!scans.bounds(b, base, obj), "unknown drawing must call ARM");
    auto node = zero(12), end = zero(12);
    b.store(node, end);
    b.store(node + 8, obj);
    array<u32, 16> r{};
    r[4] = end;
    r[5] = node;
    r[6] = 123;
    r[9] = 456;
    scans.field(b, r, base, true);
    check(r[5] == end && b.load<u32>(obj + 88) == 123 && b.load<u32>(obj + 92) == 456, "plain field stores");
    b.store(methods + 440, base + 0x14fe195);
    r[5] = node;
    r[6] = 999;
    scans.field(b, r, base, true);
    check(r[5] == node && r[0] == obj && b.load<u32>(obj + 88) == 123, "special field callback bypassed");
    auto timeSlot = zero(12), more = zero(16), ref = zero(12), head = zero(16);
    b.store(methods + 364, base + 0x140b8b7);
    b.store(ref + 4, 5u);
    b.store(head, more);
    b.store(head + 8, obj);
    b.store(head + 12, ref);
    b.store(more, end);
    b.store(more + 8, obj);
    b.store(more + 12, ref);
    auto runScan = [&](bool equal, bool concurrent = false) {
        r[6] = equal ? end : head;
        r[10] = equal ? head : end;
        r[8] = timeSlot;
        r[9] = equal ? 2 : timeSlot + 8;
        r[11] = 17;
        r[15] = base + CityScans::timeBegin[equal] + 2;
        scans.timeScan(b, r, base, MAIN_THREAD, 40 + equal, concurrent);
        return r[equal ? 10 : 6];
    };
    b.store(timeSlot, u64(9));
    b.store(timeSlot + 8, 11u);
    b.store(obj + 40, u64(10));
    check(runScan(false) == end && runScan(true) == end && b.load<u32>(ref + 4) == 5,
          "field scan altered ownership");
    check(runScan(false, true) == head && r[4] == ref && r[5] == obj, "concurrent field reference");
    b.store(obj + 40, u64(1));
    check(runScan(false) == head, "lost immediate field update");
    b.store(obj + 40, (u64(2) << 32) + 17);
    check(runScan(true) == head, "lost matching field entry");
    b.store(methods + 364, base + 0x14c906d);
    check(runScan(false) == head, "custom field getter");
    auto moving = zero(52), dimsVt = zero(120);
    b.store(moving, dimsVt);
    b.store(dimsVt + 116, base + 0x164b915);
    b.store(moving + 12, 10u);
    b.store(moving + 16, 15u);
    b.store(moving + 28, 3u);
    b.store(moving + 32, 5u);
    b.store(moving + 36, 1u);
    b.store(moving + 40, 2u);
    b.store(moving + 44, 16u);
    b.store(moving + 48, 14u);
    auto walker = scans.walker(b, base, moving);
    check(walker && walker->x == 13 && walker->y == 19 && walker->w == 7 && walker->h == 3, "walker union");
    b.store(dimsVt + 116, base + 0x16548c9);
    walker = scans.walker(b, base, moving);
    check(walker && walker->x == 13 && walker->y == 20 && walker->w == 1 && walker->h == 2, "spline bounds");
    check(scans.at(b, moving, 0, 52) != nullptr, "moving span");
    b.release(moving);
    check(!scans.at(b, moving, 0, 52), "released span");
    auto smaller = b.allocate(49);
    check(smaller == moving && !scans.at(b, smaller, 0, 52) && scans.at(b, smaller, 0, 49),
          "recycled span size");
    for (auto ptr :
         {node, end, custom, vt, dims, obj, methods, info, timeSlot, more, ref, head, smaller, dimsVt})
        b.release(ptr);
    puts("PASS traffic geometry, live rotation, drawing variants and field callback fallback");
}

static void testShortStrings(Bus& b) {
    ShortStrings s;
    constexpr u32 base = 0x50000000;
    array<u32, 16> r{};
    const auto original = b.used, handle = b.allocate(4), source = b.text("brickjazz");
    auto dispatch = [&](u32 k, bool concurrent = false) {
        r[15] = base + ShortStrings::open[k] + 2;
        s.trap(b, r, base, MAIN_THREAD, 34 + k, concurrent);
        return r[15] == base + ShortStrings::done[k];
    };
    r[4] = source;
    r[1] = source + 5;
    check(dispatch(0) && b.cstr(r[5]) == "brick", "short string range");
    const auto old = r[5];
    b.store(handle, old);
    auto append = [&](u32 text, u32 suffix, u32 count) {
        r[4] = handle;
        r[1] = suffix;
        r[2] = b.load<u32>(text - 12);
        r[3] = text;
        r[5] = count;
        r[0] = b.load<u32>(text - 8);
        return dispatch(2);
    };
    check(!append(old, old, 2) && b.cstr(old) == "brick", "self append must use guest");
    b.store(old - 4, 1u);
    check(!append(old, source, 2), "shared append must use guest");
    auto drop = [&](u32 text, bool concurrent = false) {
        r[0] = text - 12;
        r[2] = text;
        return dispatch(1, concurrent);
    };
    check(!drop(old, true) && b.load<u32>(old - 4) == 1, "parallel COW release");
    check(drop(old) && b.load<u32>(old - 4) == 0, "shared release");
    check(append(old, source + 5, 3) && !b.remaining(old - 12), "reserve and release");
    auto now = b.load<u32>(handle);
    check(b.cstr(now) == "brickjaz" && b.load<u32>(now - 8) == 10, "capacity growth");
    check(append(now, source + 8, 1) && b.load<u32>(handle) == now && b.cstr(now) == "brickjazz",
          "append without allocation");
    check(drop(now) && !b.remaining(now - 12), "final release");
    // Verified frees are tied to the call and pointer even if a new object
    // already occupies this slot at the return instruction.
    r[4] = source;
    r[1] = source + 5;
    check(dispatch(0), "construct for reuse");
    const auto rep = r[5];
    s.compare = true;
    check(!drop(rep), "comparison must preserve ARM release");
    b.store(rep - 4, UINT32_MAX);
    s.observeFree(b, base, MAIN_THREAD, rep - 12, base + 0x2206a09);
    b.release(rep - 12);
    const auto replacement = b.allocate(18);
    check(replacement == rep - 12, "slot was not reused");
    r[15] = base + ShortStrings::done[1] + 2;
    s.trap(b, r, base, MAIN_THREAD, 38, false);
    check(s.checks[1] == 1 && b.remaining(replacement) == 18, "free observer consumed a new allocation");
    b.release(replacement);
    b.release(source);
    b.release(handle);
    check(b.used == original, "temporary string storage leaked");
    puts("PASS bounded string creation, aliasing, reserve, append and COW release");
}

static void testImportLeaves(Machine& m) {
    constexpr u32 dst = DATA + 512, src = DATA + 1024;
    auto invoke = [&](u32 offset, u32 a, u32 b = 0, u32 c = 0) {
        m.start(CODE + offset + 1, a);
        m.cpu.Regs()[1] = b;
        m.cpu.Regs()[2] = c;
        return m.drive();
    };
    for (auto [a, b] : {pair{123, 7}, pair{-123, 7}, pair{123, -7}, pair{INT32_MIN, 37}, pair{7, -1}}) {
        invoke(0x300, dst, u32(a), u32(b));
        check(int32_t(m.bus.load<u32>(dst)) == a / b && int32_t(m.bus.load<u32>(dst + 4)) == a % b,
              "signed div_t ABI");
    }
    for (auto [a, b] : {pair{INT32_MIN, -1}, pair{4, 0}}) {
        bool rejected = false;
        try {
            invoke(0x300, dst, u32(a), u32(b));
        } catch (const runtime_error& e) {
            rejected = string_view(e.what()) == "division fault";
        }
        check(rejected, "invalid division");
    }
    for (u32 ch = 0; ch <= 0x3100; ++ch) {
        const bool expected = (ch >= 9 && ch <= 13) || ch == 0x20 || ch == 0x85 || ch == 0xa0 || ch == 0x1680 ||
                              (ch >= 0x2000 && ch <= 0x200a) || ch == 0x2028 || ch == 0x2029 || ch == 0x202f ||
                              ch == 0x205f || ch == 0x3000;
        check(invoke(0x340, ch) == u32(expected), "space classification");
    }
    auto a = m.bus.require(dst, 192, RW), b = m.bus.require(src, 192, RW);
    for (auto [l, r] :
         {pair{"", ""}, pair{"street", "sTReEt"}, pair{"A1", "a9"}, pair{"AbCd", "aB"}, pair{"\xc3", "\x80"}}) {
        memcpy(a, l, strlen(l) + 1);
        memcpy(b, r, strlen(r) + 1);
        check(invoke(0x2c0, dst, src) == m.bus.compare(dst, src, 128, true), "case insensitive comparison");
    }
    for (u32 n = 0; n <= 96; ++n) {
        array<u8, 192> expected;
        for (size_t i = 0; i < expected.size(); i++)
            expected[i] = b[i] = u8(1 + i);
        memset(a, 0x91, 192);
        invoke(0x3c0, dst, src, n);
        check(!memcmp(a, b, n) && a[n] == 0x91, "bounded helper copy");
        memset(a, 0xa1, 192);
        invoke(0x380, dst, n);
        check(all_of(a, a + n, [](u8 x) { return !x; }) && a[n] == 0xa1, "bounded helper clear");
        memmove(expected.data() + 8, expected.data(), n);
        invoke(0x3c0, src + 8, src, n);
        check(!memcmp(expected.data(), b, 192), "overlapping helper copy");
    }
    puts("PASS translated import leaves, ABI, fallbacks and overlapping spans");
}

static void testSplineLengths(Bus& b) {
    SplineLengths s;
    auto path = b.allocate(16, true), knots = b.allocate(180, true), frame = b.allocate(32, true);
    const auto data = b.require(knots, 180, RW);
    b.store(knots + 60, 3.f);
    b.store(knots + 64, 4.f);
    b.store(knots + 120, 3.f);
    b.store(knots + 124, 4.f);
    b.store(knots + 128, 12.f);
    for (auto weights : {span<const SplineLengths::Weights>(s.table<4>()),
                         span<const SplineLengths::Weights>(s.table<64>())}) {
        check(s.measure(data, 3, {0, 0, 0}, weights) && abs(s.lengths[0] - 5.f) < .0001f &&
                  abs(s.lengths[1] - 17.f) < .0001f && s.last == SplineLengths::Point{3, 4, 12},
              "orthogonal path lengths");
    }
    // A curve with dissimilar tangents has midpoint (2,1,2).
    b.store(knots + 28, 4.f);
    b.store(knots + 36, 16.f);
    b.store(knots + 80, 8.f);
    const SplineLengths::Weights half{.5f, .125f, .5f, -.125f};
    check(s.measure(data, 2, {0, 0, 0}, {&half, 1}) && s.lengths[0] == 3.f &&
              s.last == SplineLengths::Point{2, 1, 2},
          "spline tangent and direction");
    constexpr u32 base = 0x10000000;
    b.store(path, knots);
    b.store(path + 4, knots + 180);
    array<u32, 16> r{};
    r[0] = knots;
    r[1] = knots + 180;
    r[5] = path;
    r[9] = 7;
    r[13] = frame;
    r[15] = base + SplineLengths::enter + 2;
    s.trap(b, r, base, MAIN_THREAD, 47, 0, false);
    check(!s.calls && r[11] == 1 && r[15] == base + SplineLengths::enter + 4 && !b.load<u32>(path + 12),
          "unsupported spline sample count");
    r[9] = 64;
    r[15] = base + SplineLengths::enter + 2;
    s.trap(b, r, base, MAIN_THREAD, 47, 0, false);
    check(s.calls == 1 && s.samples == 128 && b.load<float>(knots + 72) > 5.f &&
              b.load<float>(path + 12) == b.load<float>(knots + 132) && b.load<float>(knots + 36) == 16.f &&
              !b.fault,
          "spline lengths or knot layout");
    b.release(path);
    b.release(knots);
    b.release(frame);
    puts("PASS cubic Hermite weights, endpoints, cumulative lengths and guest fallback");
}

static void testDeflateBlocks(Bus& b) {
    // BFINAL stored block with LEN=3 and NLEN=0xfffc. A partial decode
    // must not expose any bytes before the original guest sees its buffers.
    const u8 block[] = {1, 3, 0, 252, 255, 'S', 'Q', '!', 0};
    u8 out[4]{};
    check(decodeDeflateBlock(block, 8, out, 3) && !memcmp(out, "SQ!", 3), "stored DEFLATE block");
    check(!decodeDeflateBlock(block, 7, out, 3) && !decodeDeflateBlock(block, 9, out, 3) &&
              !decodeDeflateBlock(block, 8, out, 2) && !decodeDeflateBlock(block, 8, out, 4),
          "unbounded DEFLATE decode");
    ResourceBlocks z;
    auto src = b.copy(block, sizeof block), dst = b.allocate(8);
    constexpr u32 base = 0x10000000;
    array<u32, 16> regs{};
    auto run = [&](u32 pc, u32 n, u32 p) {
        regs[14] = base + pc;
        regs[13] = regs[5] = TOP - 96;
        regs[15] = base + ResourceBlocks::entry + 2;
        regs[4] = src;
        regs[8] = n;
        regs[9] = p;
        regs[6] = 3;
        z.trap(b, regs, base, MAIN_THREAD, 49);
    };
    b.store(dst, 0x5a5a5a5au);
    run(0x1f4b7a9, 7, dst);
    run(0x1f4b7a9, 8, src + 1);
    run(0x1f4b7ab, 8, dst);
    check(z.fallback == 3 && !z.decoded && b.load<u32>(dst) == 0x5a5a5a5a && regs[0] == TOP - 96 &&
              regs[15] == base + ResourceBlocks::entry + 2,
          "DEFLATE fallback changed inputs");
    run(0x1f4b7a9, 8, dst);
    check(z.decoded == 1 && z.bytes == 3 && regs[15] == base + ResourceBlocks::done && regs[4] == 1 &&
              !memcmp(b.require(dst, 4, 4), "SQ!Z", 4),
          "DEFLATE output extent or resume");
    b.release(src);
    const auto archive = b.allocate(12);
    src = archive + 4;
    memcpy(b.require(src, 8, 2), block, 8);
    b.store(archive, 4u);
    b.store(dst, 0x5a5a5a5au);
    run(0x1f4a877, 12, dst);
    b.store(archive, 3u);
    run(0x1f4a877, 13, dst);
    run(0x1f4a877, 4, dst);
    check(z.fallback == 6 && !z.prefixed && b.load<u32>(dst) == 0x5a5a5a5a, "bad length prefix accepted");
    run(0x1f4a877, 12, dst);
    check(z.decoded == 2 && z.prefixed == 1 && !memcmp(b.require(dst, 4, 4), "SQ!Z", 4),
          "length-prefixed resource block");
    b.release(archive);
    b.release(dst);
    puts("PASS bounded DEFLATE blocks, original input and write extent");
}

static void testCloseDuringSubmit(Bus& b) {
    PendingCommands c;
    constexpr u32 base = 0x10000000;
    auto root = b.allocate(108, true), req = b.allocate(16, true);
    c.proxy = root;
    check(c.outstanding(b, base) < 0, "unrecognised proxy must not appear idle");
    b.store(root, base + 0x2c40630);
    for (auto n : {72u, 88u, 100u})
        b.store(root + n, root + n);
    auto step = [&](int ms) { return c.drained(c.outstanding(b, base), ms); };
    check(!step(200) && !step(300) && !step(1400), "insufficient close grace period");
    ++c.visits;
    b.store(root + 88, req);
    check(!step(1499) && !step(1501), "closed with a new local command");
    b.store(root + 88, root + 88);
    b.store(root + 72, req);
    check(!step(1600), "closed with an in-flight command");
    b.store(root + 72, root + 72);
    b.store(root + 100, req);
    check(!step(1700), "closed with a pending acknowledgement");
    b.store(root + 100, root + 100);
    check(!step(1720) && !step(1740) && step(1760), "stable drain detection");
    b.store(root + 88, 0u);
    check(!step(1780) && c.outstanding(b, base) < 0, "invalid queue head accepted");
    b.release(root);
    b.release(req);
    puts("PASS late command, in-flight and acknowledgement at close");
}

static void testOfflineBank(Machine& m) {
    auto& java = m.java;
    auto& r = m.cpu.Regs();
    auto call = [&](const string& name, const string& desc, const string& arg = {}) {
        const u32 slot = desc == "()I" ? 49 : 37;
        java.slots[slot] = slot == 49 ? "CallIntMethod" : "CallBooleanMethod";
        const u32 id = java.next += 4;
        java.members.emplace(id, Member{IAP, name, desc, false});
        r[15] = GATE + slot * 4 + 2;
        r[3] = java.str(arg);
        check(m.javaMethod(IAP, name, java.singleton(IAP), id), "missing bank method " + name);
        java.members.erase(id);
        java.clearLocals();
        return r[0];
    };
    check(call("isPurchaseAvailable", "()I") == 0 && call("isQueryPricesSupported", "()Z") == 1,
          "bank availability and price support");
    const string signature = "(Ljava/lang/String;)Z";
    for (const auto* bad : {"{", "{}", R"({"list":false})", R"({"list":["",null]})"})
        check(!call("queryPrices", signature, bad), "invalid price list accepted");
    check(!call("purchase", signature, "") && m.bank.pending.empty(), "invalid bank callback queued");
    check(call("queryPrices", signature, R"({"list":["coins","bucks","coins",""]})") &&
              call("purchase", signature, "com.socialquantum.acity.sq.3mega") &&
              call("purchase", signature, "com.socialquantum.acity.350000coins"),
          "offline bank request");
    auto& events = m.bank.pending;
    check(events.size() == 3 &&
              get<OfflineBank::Prices>(events.front()) == OfflineBank::Prices{"coins", "bucks"},
          "deferred bank prices");
    events.pop_front();
    for (const auto& event : events)
        printf("test receipt %s\n", get<OfflineBank::Purchase>(event).transaction.c_str());
    events.clear();
}

static void testServices(Machine& m) {
    {
        const string q = "execute_command : pick";
        string line = q + " and " + q;
        auto bytes = reinterpret_cast<const u8*>(line.data());
        ostringstream marks;
        logCommandFrame(marks, bytes, 0, q.size() - 1, 8);
        logCommandFrame(marks, bytes, q.size() - 1, 2, 9);
        logCommandFrame(marks, bytes, q.size() + 1, 3, 10);
        logCommandFrame(marks, bytes, q.size() + 4, line.size() - q.size() - 4, 11);
        check(marks.str() == "command_frame 9 pick\ncommand_frame 11 pick\n", "guest log frame boundaries");
    }
    {
        string data(9000, 'x');
        data[400] = '\n';
        data[8191] = '\0';
        data[8192] = '\n';
        ostringstream out;
        mirrorLog(out, reinterpret_cast<const u8*>(data.data()), data.size());
        check(out.str() == "guest " + data + "\n", "truncated multi-record guest log");
    }
    testMotion();
    testEditor();
    testWheel();
    testCameraBinding();
    testCameraCommit(m);
    testDispatchPhases();
    testJitSampler(m);
    testIndexRanges();
    testResourceAhead();
    testSpriteRuns();
    testTextureCatalog();
    testTextures();
    testQuestQueries();
    testIncremental();
    testPrerequisites();
    testSpatialIndex();
    testCityScans(m.bus);
    testShortStrings(m.bus);
    testCloseDuringSubmit(m.bus);
    testSplineLengths(m.bus);
    testDeflateBlocks(m.bus);
    testImportLeaves(m);
    auto& b = m.bus;
    u32 a = b.allocate(559), mid = b.allocate(546), right = b.allocate(549);
    check(b.remaining(mid + 24) == 522, "cached large span");
    b.release(mid);
    check(!b.locate(mid + 24, 1, 4), "released interior address still cached");
    b.release(a);
    u32 merged = b.allocate(1118, true);
    check(a == merged && b.load<u32>(a) == 0 && !b.locate(merged + 1117, 2, 4), "heap merge/bounds");
    b.release(merged);
    b.release(right);
    check(b.cursor == Heap::BASE && !b.used && b.bySize.empty() && b.live.empty(), "heap reset");
    bool rejected = false;
    try {
        b.release(a);
    } catch (const runtime_error&) {
        rejected = true;
    }
    check(rejected, "double free accepted");
    for (u32 size : {1u, 7u, 16u, 29u, 127u, 512u, 513u}) {
        auto ptr = b.allocate(size);
        check(b.allocationSize(ptr) == size && b.locate(ptr + size - 1, 1, 4) &&
                  !b.locate(ptr + size - 1, 2, 4),
              "allocation extent");
        b.release(ptr);
        check(!b.locate(ptr, 1, 4), "free was not recorded");
        auto again = b.allocate(size, true);
        check(again == ptr && !b.load<u8>(again), "block reuse");
        b.release(again);
    }
    puts("PASS heap coalescing, slab reuse, allocation bounds and double-free rejection");
    const u32 lhs = b.allocate(512, true), rhs = b.allocate(512, true);
    for (u32 n : {0u, 1u, 2u, 7u, 63u, 64u, 65u, 255u}) {
        auto* x = b.require(lhs, 512, 2);
        auto* y = b.require(rhs, 512, 2);
        memset(x, 'a', n);
        memset(y, 'a', n);
        x[n] = y[n] = 0;
        m.start(CODE + 0x241, lhs);
        check(m.drive() == n, "ARM strlen");
        auto diff = [&](u32 ptr, u32 len) {
            m.start(ptr, lhs);
            m.cpu.Regs()[1] = rhs;
            m.cpu.Regs()[2] = len;
            return int32_t(m.drive());
        };
        check(diff(CODE + 0x201, 0) == 0 && diff(CODE + 0x281, n) == 0, "ARM string equality");
        y[n] = 255;
        check(diff(CODE + 0x201, 0) < 0 && diff(CODE + 0x281, n) == 0 && diff(CODE + 0x281, n + 1) < 0,
              "ARM unsigned byte ordering or length limit");
        y[n] = 0;
    }
    b.release(lhs);
    b.release(rhs);
    puts("PASS ARM byte comparison leaves including long fallback");

    u16string s = u"city \u4e0a\u6d77";
    s.push_back(0);
    s += u"\U0001f3d9";
    auto encoded = modified(s);
    check(encoded.find('\0') == string::npos && decodeModified(encoded) == s &&
              utf8(s).size() + 3 == encoded.size(),
          "MUTF-8 surrogate and embedded NUL");
    m.threadId = MAIN_THREAD;
    auto& r = m.cpu.Regs();
    m.start(CODE + 0x101, DATA);
    b.map(GUEST_ERRNO, RW, vector<u8>(4096));
    const auto handle = m.java.str(s);
    auto invoke = [&](u32 slot, u32 receiver, u32 arg) {
        r[15] = GATE + 4 * slot + 2;
        r[0] = b.envBase;
        r[1] = receiver;
        r[2] = arg;
        b.fetched[slot] = 1;
        m.jniTrap();
        return r[0];
    };
    check(invoke(164, handle, 0) == s.size(), "UTF-16 length");
    u32 str = invoke(169, handle, 0);
    check(b.cstr(str) == encoded && m.java.pins.size() == 1, "UTF-8 pin");
    invoke(170, handle, str);
    check(m.java.pins.empty(), "pin was not released");
    const auto global = invoke(21, handle, 0);
    m.java.clearLocals();
    check(!m.java.refs.contains(handle) && m.java.stringAt(global) == encoded, "reference lifetime");
    invoke(22, global, 0);
    check(m.java.refs.empty(), "global ref leak");
    puts("PASS UTF-16/modified UTF-8, JNI string pinning and reference lifetime");
    testOfflineBank(m);
    m.setupStdio();
    auto path = b.text("/virtual");
    r[0] = path;
    r[1] = b.text("wb+");
    check(m.fileCall("fopen") && r[0], "open virtual");
    const auto fp = r[0];
    r[0] = b.text("abcdef");
    r[1] = 2;
    r[2] = 3;
    r[3] = fp;
    check(m.fileCall("fwrite") && r[0] == 3, "write virtual");
    r[0] = fp;
    r[1] = u32(-3);
    r[2] = 2;
    check(m.fileCall("fseek") && !r[0], "seek virtual");
    r[0] = DATA;
    r[1] = 1;
    r[2] = 4;
    r[3] = fp;
    check(m.fileCall("fread") && r[0] == 3 && !memcmp(b.require(DATA, 3, 4), "def", 3), "read virtual");
    r[0] = fp;
    check(m.fileCall("feof") && r[0] == 1, "file EOF");
    r[0] = fp;
    check(m.fileCall("fclose") && !r[0], "close virtual");
    r[0] = path;
    check(m.fileCall("remove") && !r[0], "remove virtual");
    r[0] = path;
    r[1] = b.text("r");
    check(m.fileCall("fopen") && !r[0] && b.load<u32>(GUEST_ERRNO) == 2, "file must be absent");
    puts("PASS virtual IO count, offset, EOF and unlink");
    m.opt.assetCache = true;
    const auto tempFile = b.text(m.opt.cache + "/AE/bridge.sqi.tmp");
    const auto finalFile = b.text(m.opt.cache + "/AE/bridge.sqi");
    r[0] = tempFile;
    r[1] = b.text("wb");
    check(m.fileCall("fopen") && r[0] && m.fileCall("fclose") && !m.files.assetsDirty,
          "partial file changed texture cache");
    r[0] = tempFile;
    r[1] = finalFile;
    check(m.fileCall("rename") && !r[0] && m.files.assetsDirty, "cache rename not recorded");
    m.files.assetsDirty = false;
    r[0] = finalFile;
    r[1] = b.text("rb");
    check(m.fileCall("fopen") && r[0] && m.fileCall("fclose") && !m.files.assetsDirty,
          "read-only use caused a cache rewrite");
    r[0] = finalFile;
    check(m.fileCall("remove") && !r[0] && m.files.assetsDirty, "cache eviction not recorded");
    puts("PASS cache writes only after resource changes");
    r[0] = b.text("not-routable.invalid");
    r[1] = 0;
    r[2] = 0;
    r[3] = DATA;
    check(m.netCall("getaddrinfo") && r[0] == 8 && !b.load<u32>(DATA) && m.network.sockets.empty(),
          "external name unexpectedly resolved");
    puts("PASS offline resolution");
    deque<u32> active;
    for (int i = 0; i < 1800; i++) {
        r[0] = 2;
        r[1] = 1;
        r[2] = 6;
        check(m.netCall("socket") && r[0] < 1024 && m.network.sockets.contains(r[0]), "guest descriptor leak");
        active.push_back(r[0]);
        if (active.size() == 16) {
            r[0] = active.front();
            active.pop_front();
            check(m.netCall("close") && !r[0], "close guest socket");
        }
    }
    for (auto id : active) {
        r[0] = id;
        check(m.netCall("close") && !r[0], "release guest socket");
    }
    check(!m.network.exhausted && m.network.peak == 16 && m.network.sockets.empty(), "socket reuse or leak");
    puts("PASS rolling socket pool with later descriptors still live");
    m.start(CODE + 0x101);
    m.envReady = true;
    constexpr u32 mutex = DATA + 8, key_addr = DATA + 12, worker_addr = DATA + 16, counter = DATA + 20,
                  joinResult = DATA + 24;
    auto call = [&](const char* name, u32 x, u32 y = 0, u32 z = 0, u32 w = 0) {
        r[0] = x;
        r[1] = y;
        r[2] = z;
        r[3] = w;
        check(m.threadCall(name) && !b.fault, "thread call");
        return r[0];
    };
    check(!call("pthread_key_create", key_addr), "create key");
    u32 key = b.load<u32>(key_addr);
    check(!call("pthread_setspecific", key, 42), "set main key");
    check(!call("pthread_mutex_init", mutex) && !call("pthread_mutex_lock", mutex), "main lock");
    b.store(counter, 16u);
    check(!call("pthread_create", worker_addr, 0, CODE + 0x101, counter), "worker create");
    auto worker = b.load<u32>(worker_addr);
    for (int pass = 0; pass < 2; pass++) {
        m.schedule();
        check(m.threadId == worker && r[13] != TOP && r[0] == counter, "worker context");
        check(!call("pthread_getspecific", key), "TLS leaked into worker");
        call("pthread_setspecific", key, 99);
        call("pthread_mutex_lock", mutex);
        m.schedule();
        check(m.threadId == MAIN_THREAD && call("pthread_getspecific", key) == 42, "main context");
        call("pthread_mutex_unlock", mutex);
        m.schedule();
        check(m.threadId == worker && call("pthread_getspecific", key) == 99, "worker TLS lost");
        call("pthread_mutex_unlock", mutex);
        r[0] = counter;
        m.drive(false, true);
        check(m.threadId == MAIN_THREAD && !call("pthread_join", worker, joinResult), "join worker");
        m.schedule();
        check(b.load<u32>(joinResult) == u32(17 + pass), "wrong worker result");
        if (!pass) {
            call("pthread_mutex_lock", mutex);
            call("pthread_create", worker_addr, 0, CODE + 0x101, counter);
            check(b.load<u32>(worker_addr) == worker, "joined slot was not reused");
        }
    }
    puts("PASS ARM worker scheduling, contended mutex, TLS isolation, join and reuse");
    if (m.inlineExclusive) {
        m.workerCore = make_unique<WorkerCore>(m.config(), b);
        auto& core = *m.workerCore;
        b.store(counter, 0u);
        for (u32 pass = 1; pass <= 6; ++pass) {
            m.start(CODE + 0x1d1, counter, 100000000);
            r[1] = DATA + 32;
            r[2] = DATA + 36;
            b.store(r[1], 0u);
            b.store(r[2], 0u);
            auto other = Pending{r, m.cpu.ExtRegs(), m.cpu.Cpsr(), m.cpu.Fpscr(), 0};
            swap(other.gpr[1], other.gpr[2]);
            other.gpr[13] = m.threads.at(worker).stackTop;
            core.submit(b, worker, other);
            while (!m.stop()) {
            }
            check(core.collect(true), "missing second core");
            for (u32 step = 0; !core.svc() && step < 8; ++step) {
                const auto next = core.result.context;
                core.submit(b, worker, next);
                check(core.collect(true), "missing continuation");
            }
            check(b.svc == 3 && core.svc() == 3 && b.load<u32>(DATA + 32) == counter &&
                      b.load<u32>(DATA + 36) == counter && b.load<u32>(counter) == 16000u * pass,
                  "lost cross-core increments");
        }
        b.store(counter, 40u);
        call("pthread_create", worker_addr, 0, CODE + 0x101, counter);
        m.schedule();
        check(m.threadId == worker && m.dispatchWorker(), "worker dispatch");
        m.schedule();
        check(m.threadId == MAIN_THREAD && !call("pthread_join", worker, joinResult), "parallel join");
        m.schedule();
        check(m.threadId == worker && m.pendingSvc == 26, "missing worker SVC");
        m.drive(false, true);
        check(m.threadId == MAIN_THREAD && b.load<u32>(joinResult) == 41 && !m.pendingSvc, "worker resume");
        // Pages committed and partial mappings added after core construction
        // must see the same bytes, with the same write protection.
        constexpr u32 edge = 0x33000000;
        b.map(edge, RW, vector<u8>(100));
        auto testAccess = [&](u32 pc, u32 address) {
            m.start(pc, address);
            r[1] = 0x12345678;
            const Pending other{r, m.cpu.ExtRegs(), m.cpu.Cpsr(), m.cpu.Fpscr(), 0};
            core.submit(b, worker, other);
            check(core.collect(true) && core.svc() == 3, "worker access handoff");
            return core.result.context.gpr[0];
        };
        const u32 block = b.allocate(16384);
        for (u32 p : {block + 4094, edge + 96}) {
            testAccess(CODE + 0x1c1, p);
            check(b.load<u32>(p) == 0x12345678, "worker store");
            b.store(p, 0x11223344u);
            check(testAccess(CODE + 0x1a1, p) == 0x11223344, "worker load");
        }
        b.release(block);
        const auto before = b.load<u32>(CODE);
        bool refusedWrite = false;
        try {
            testAccess(CODE + 0x1c1, CODE);
        } catch (const runtime_error& e) {
            refusedWrite = string_view(e.what()).starts_with("ARM worker write");
        }
        check(refusedWrite && b.load<u32>(CODE) == before, "worker RX guard");
        m.workerCore.reset();
        puts("PASS two ARM cores, shared exclusives, owner SVC and join");
    }
}
