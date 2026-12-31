void Machine::loadOptions() {
    u32 count = receive32();
    check(count > 0 && count <= 256, "JNI export count");
    for (u32 i = 0; i < count; ++i) {
        auto k = wireString();
        opt.exports[k] = receive32();
    }
    check(receive32() == java.slots.size(), "JNI layout");
    for (auto& s : java.slots)
        s = wireString();
    const auto declared = receive32();
    check(declared > 0 && declared <= 100000, "DEX declarations");
    for (u32 i = 0; i < declared; ++i)
        java.declarations.insert(wireString());
    opt.goal = wireString();
    opt.language = wireString();
    auto device = wireString();
    if (!device.empty()) java.prefs["social_quantum_guest_@_device_id"] = decodeModified(device);
    opt.width = receive32();
    opt.height = receive32();
    opt.dpi = receive32();
    opt.frames = receive32();
    opt.verbose = receive32() != 0;
    network.port = receive32();
    const u32 flags = receive32();
    opt.window = flags & 1;
    opt.visible = flags & 2;
    opt.fullscreen = flags & 4;
    opt.ta = flags & 8;
    opt.metrics = flags & 16;
    opt.fastPng = flags & 32;
    opt.verifyPng = flags & 64;
    opt.autoBudget = flags & 128;
    opt.assetCache = flags & 256;
    opt.persistent = flags & 512;
    opt.player = flags & 1024;
    opt.pixels = flags & 2048;
    opt.fastLz4 = flags & 4096;
    opt.fastQuests = flags & 8192;
    opt.verifyQuests = flags & 16384;
    opt.singleLevel = flags & 32768;
    // Window sizes are multiples of 16. The upper nibble holds the literal
    // limit, leaving the lower nibble for resource codec switches.
    opt.downloadWindow = (flags >> 16) & 0xf0;
    opt.fastDeflate = (flags & (1u << 16)) != 0;
    opt.verifyDeflate = (flags & (1u << 17)) != 0;
    opt.sprites = (flags & (1u << 24)) != 0;
    opt.verifySprites = (flags & (1u << 25)) != 0;
    opt.parallel = (flags & (1u << 26)) != 0;
    opt.fastCity = (flags & (1u << 27)) != 0;
    opt.verifyCity = (flags & (1u << 28)) != 0;
    opt.fastStrings = (flags & (1u << 29)) != 0;
    opt.verifyStrings = (flags & (1u << 30)) != 0;
    opt.upstream = (flags & (1u << 31)) != 0;
    check(!opt.upstream || opt.sprites, "upstream requires sprite batching");
    check(!opt.parallel || !opt.player, "parallel execution requires an isolated city");
    opt.fps = receive32();
    opt.uiScale = receive32() / 1000.;
    check(opt.uiScale >= 0.5 && opt.uiScale <= 1.5, "invalid UI multiplier");
    check(opt.fps <= 240 || opt.fps == UINT32_MAX, "invalid FPS");
    const u32 n = receive32();
    check(n < 1024, "fixture file count");
    if (flags & (1u << 18)) {
        const auto modes = receive32();
        check((modes & 3) < 3 && ((modes >> 2) & 3) < 3 && (modes >> 6) < 3, "invalid refresh modes");
        opt.cityTotals = static_cast<RefreshMode>(modes & 3);
        opt.questCounts = static_cast<RefreshMode>((modes >> 2) & 3);
        opt.prerequisites = static_cast<PrerequisiteMode>((modes >> 4) & 3);
        opt.spatialIndex = static_cast<RefreshMode>(modes >> 6);
        check(!opt.player ||
                  (opt.cityTotals != RefreshMode::Compare && opt.questCounts != RefreshMode::Compare &&
                   opt.prerequisites != PrerequisiteMode::Compare &&
                   opt.spatialIndex != RefreshMode::Compare),
              "refresh comparison requires isolation");
    }
    for (u32 i = 0; i < n; i++) {
        const auto path = wireString();
        auto& f = *(files.content[path] = make_shared<VirtualFiles::Data>());
        u32 len = receive32();
        check(len <= 256 * 1024 * 1024, "fixture file size");
        f.resize(len);
        if (len) receive(f.data(), len);
    }
    files.directories.insert(opt.doc);
    files.directories.insert(opt.cache);
    if (opt.assetCache) AssetStore::restore(files, opt.cache);
}
void Machine::argsTrace(const string& name) {
    auto& r = cpu.Regs();
    printf("call %s %08x %08x %08x %08x %08x\n", name.c_str(), r[14], r[0], r[1], r[2], r[3]);
}
// Both JNI and direct camera calls enter at a foreground dispatch boundary.
// The scheduler still owns guest worker switches and all nested callbacks.
u32 Machine::callMain(u32 entry, array<u32, 4> args, span<const u32> stack, u16string* text) {
    check(threadId == MAIN_THREAD && !bus.fault && suspended.empty() && !cpu.IsExecuting(), "guest not idle");
    check(stack.size() <= 1024, "argument size");
    current = entry;
    cpu.ClearExclusiveState();
    monitor.ClearProcessor(0);
    bus.ticks = mainBudget;
    auto& r = cpu.Regs();
    copy(args.begin(), args.end(), r.begin());
    const u32 sp = TOP - ((u32(stack.size_bytes()) + 7) & ~7u);
    r[13] = sp;
    if (!stack.empty()) memcpy(bus.require(sp, stack.size_bytes(), 2), stack.data(), stack.size_bytes());
    markCall();
    enter(entry);
    const auto result = drive();
    checkReturn();
    check(!bus.fault && suspended.empty() && threadId == MAIN_THREAD && r[13] == sp && peak == 1,
          "guest return");
    r[13] = TOP;
    if (text) *text = java.expect(result, "java/lang/String")->text;
    java.clearLocals();
    return result;
}

u32 Machine::invoke(const string& name, vector<u32> args, bool isStatic, u16string* text) {
    const auto entry = opt.exports.at(name);
    const auto prevRuns = runs, prevCalls = jniCount, prevSize = bus.used;
    stage = name;
    tracing = opt.verbose;
    if (name.starts_with("PlatformUI."))
        local = java.singleton(PLATFORM);
    else if (name.starts_with("InAppPurchase."))
        local = java.singleton(IAP);
    else
        local = isStatic ? java.cls(GAME) : java.ref(java.game);
    const auto inRegs = min<size_t>(args.size(), 2);
    array<u32, 4> regs{bus.envBase, local};
    copy_n(args.begin(), inRegs, regs.begin() + 2);
    if (tracing || name != "nativeGLRender") printf("enter %s %08x\n", name.c_str(), entry - imageBase);
    const auto result = callMain(entry, regs, span<const u32>(args).subspan(inRegs), text);
    if (tracing || name != "nativeGLRender" || runs - prevRuns > 100000)
        printf("leave %s runs=%u ticks=%llu jni=%u pins=%zu delta=%lld heap=%u\n", name.c_str(),
               runs - prevRuns, mainBudget - bus.ticks, jniCount - prevCalls, java.pins.size(),
               static_cast<long long>(bus.used) - prevSize, bus.used);
    return result;
}

void Machine::onCreate() {
    invoke("nativeCreate");
    const u32 thread = bus.load<u32>(imageBase + 0x2d5db50);
    const u32 obj = bus.load<u32>(imageBase + 0x2d5d40c);
    check(thread == threadId && global && java.get(global) == java.game &&
              bus.load<u32>(obj + 0x140) == global && bus.load<u32>(obj + 0xa0) == thread && !bus.fault,
          "nativeCreate state mismatch");
}

void Machine::until(const string& goal) {
    onCreate();
    if (goal == "create") return;
    invoke("nativeSetPaths", {java.str(opt.apk), java.str(opt.doc), java.str(opt.cache)});
    if (goal == "paths") return;
    invoke("nativeSetPlatformInfo", {java.str("android"), java.str("9"), java.str("winhost"), java.str("Local"),
                                     java.str("40700000-0000-4000-8000-000000000001"), 0});
    invoke("nativeSetMemoryInfo", {0, 1024 * 1024 * 1024, 64 * 1024 * 1024});
    invoke("nativeGetPrimaryPaymentSystem", {}, true);
    invoke("nativeSetLanguageCode", {java.str(opt.language)}, true);
    invoke("nativeSetTouchSlop", {u32(8 * opt.dpi / 160)});
    vector<u32> device{opt.width, opt.height, 1, 0};
    const double scale = opt.scale(opt.width, opt.height);
    printf("display width=%u height=%u dpi=%u scale=%.7f\n", opt.width, opt.height, opt.dpi, scale);
    for (double v : {scale, double(opt.dpi), double(opt.dpi)}) {
        const u64 bits = bit_cast<u64>(v);
        device.push_back(u32(bits));
        device.push_back(u32(bits >> 32));
    }
    invoke("nativeDeviceInfo", device);
    if (goal == "device") return;
    u32 ok = invoke("nativeInit");
    printf("nativeInit return=%u\n", ok);
    check((ok & 255) == 1, "nativeInit false");
    if (goal == "init") return;
    if (opt.window) {
        CityCamera::verify(bus, imageBase);
        desktop.open(opt.width, opt.height, opt.visible, opt.fullscreen, opt.player, opt.persistent);
    }
    const bool monitorRate = opt.fps == UINT32_MAX;
    if (monitorRate) opt.fps = desktop.refreshRate();
    printf("frame limit=%u source=%s\n", opt.fps, monitorRate ? "monitor" : "explicit");
    gl.open(opt.width, opt.height, desktop.hwnd);
    if (opt.sprites) {
        check(guestBytesMatch(bus.require(imageBase + 0x1f27710, 106, RX), 106, 0xfc35b297),
              "unexpected SQ sprite submit");
        const auto buffers = hostSetting(L"CITY_SPRITE_BUFFERS");
        gl.cacheIndices = buffers != L"direct";
        sprites.open(gl, opt.verifySprites, opt.metrics, buffers == L"stream" || buffers == L"packed",
                     buffers == L"packed" || buffers == L"shared");
    }
    if (opt.singleLevel) {
        check(guestBytesMatch(bus.require(imageBase + 0x1f960fe, 80, RX), 80, 0x1938a8b6) &&
                  guestBytesMatch(bus.require(imageBase + 0x1f2429a, 70, RX), 70, 0xe67e185b),
              "unexpected SQ texture allocator");
        if (!gl.storage2D) puts("texture storage unavailable, using original allocation");
    }
    textures.video.attach(reinterpret_cast<const char*>(GLES(glGetString)(GL_RENDERER)));
    invoke("nativeOnStart");
    const bool adjust = opt.autoBudget && textures.video.suggestedMiB() > 512;
    if (adjust) vram.observe(bus, imageBase);
    invoke("nativeOnResume");
    if (adjust) vram.restore(bus, imageBase, textures.video);
    if (goal == "resume") return;
    invoke("nativeDeviceInfo", device);
    invoke("nativeOnGLInit", {opt.width, opt.height});
    invoke("nativeOnGLResize", {opt.width, opt.height});
    if (goal == "surface") return;
    if (opt.metrics) costs.flush(names);
    if (opt.ta) startControl();
    canFinish = true;
    auto then = chrono::steady_clock::now();
    u64 lastDraws = gl.draws;
    double renderTime = 0, idleTime = 0, presentTime = 0;
    const auto ms = [](auto dur) { return chrono::duration<double, milli>(dur).count(); };
    for (u32 k = 0; k < opt.frames || opt.frames == 0; k++) {
        if (desktop.quit) throw UserClose{};
        costs.frameTag = k + 1;
        const auto start = chrono::steady_clock::now();
        if (opt.window) dispatchInput();
        dispatchBank();
        auto request = opt.ta ? checkControl() : string{};
        if (request == "stop") {
            controlAck(request);
            throw UserClose{};
        }
        const u64 n = gl.draws, earlier = quads.dispatched, samples = splines.samples;
        const u64 terrain = quads.terrainDraws;
        const u64 decoded = resources.decoded, output = resources.bytes, micros = resources.hostUs;
        auto before = runs;
        const bool redraw = (invoke("nativeGLRender") & 255) != 0;
        if (opt.metrics) dispatches.render += runs - before;
        if (opt.metrics && resources.bytes - output >= 4u * 1024 * 1024)
            printf("resource frame=%llu blocks=%llu bytes=%llu decode_us=%llu\n", costs.frames + 1,
                   resources.decoded - decoded, resources.bytes - output, resources.hostUs - micros);
        if (opt.fastCity) {
            const u64 work = splines.samples - samples;
            splines.peak = max(work, splines.peak);
            if (opt.metrics && work >= 50000)
                printf("spline frame=%llu samples=%llu\n", costs.frames + 1, work);
        }
        if (opt.sprites)
            sprites.finishFrame(gl, textures, costs.frames + 1, gl.draws - n, quads.dispatched - earlier,
                                quads.terrainDraws - terrain);
        if (gl.draws - n > 64) inScene = true;
        renderTime += ms(chrono::steady_clock::now() - start);
        ++costs.frames;
        if ((adjust || opt.metrics) && costs.frames % 60 == 0) vram.sample(bus, textures.video);
        if (opt.metrics) textures.frame(costs.frames, start, gl.draws - n, gl.uploads);
        if (k % 120 == 119) {
            const auto now = chrono::steady_clock::now();
            const double seconds = chrono::duration<double>(now - then).count();
            printf("perf frame=%u fps=%.2f draws=%llu textures=%llu heap=%u threads=%u switches=%llu exidx=%u "
                   "render_ms=%.2f idle_ms=%.2f present_ms=%.2f\n",
                   k + 1, 120 / seconds, gl.draws - lastDraws, gl.uploads, bus.used, u32(threads.size()),
                   switches, unwindQueries, renderTime / 120, idleTime / 120, presentTime / 120);
            renderTime = idleTime = presentTime = 0;
            then = now;
            lastDraws = gl.draws;
        }
        if (tracing || !k || k + 1 == opt.frames)
            printf("render %u redraw=%u draws=%llu\n", k, redraw, gl.draws);
        if ((opt.frames && (k + 1 == opt.frames || (k + 1) % 900 == 0)) || requestedCapture) {
            if (requestedCapture) {
                const auto path = L"shot-" + to_wstring(GetTickCount64()) + L".png";
                gl.capture(path.c_str());
            } else
                gl.capture();
            requestedCapture = false;
        }
        if (!request.empty()) {
            if (request == "shot") gl.capture(L"capture.png");
            controlAck(request);
        }
        const auto beforePresent = chrono::steady_clock::now();
        if (opt.window && redraw && !desktop.minimized && (opt.visible || k % 60 == 0 || k + 1 == opt.frames))
            gl.present();
        const auto beforeIdle = chrono::steady_clock::now();
        presentTime += ms(beforeIdle - beforePresent);
        // Still service guest workers between frames when the rate limiter is off.
        before = runs;
        if (k + 1 != opt.frames) idle(start + chrono::microseconds(opt.fps ? 1000000 / opt.fps : 0));
        if (opt.metrics) dispatches.idle += runs - before;
        idleTime += ms(chrono::steady_clock::now() - beforeIdle);
        if (opt.metrics && (k + 1) % 120 == 0) costs.flush(names);
    }
}
void Machine::finishSession() {
    costs.phase = Samples::Phase::Drain;
    // Stay on the owner thread. Let the client's own command processor finish
    // its queued work, without ever copying XML back into another session.
    auto pending = [&](const char* stageName, bool final = false) {
        for (auto& [name, file] : files.content)
            if (name.ends_with("_requests.xml") && name.find("/social_quantum_") != string::npos) {
                printf("command queue %s size=%zu\n", stageName, file->size());
                if (final && opt.persistent) {
                    ofstream log("client-queue.xml", ios::binary);
                    if (!file->empty()) log.write(reinterpret_cast<const char*>(file->data()), file->size());
                    log.close();
                    check(log.good(), "cannot verify final client command queue");
                }
            }
    };
    if (inScene) {
        if (opt.window) dispatchInput();
        pending("begin");
        const auto start = chrono::steady_clock::now();
        auto elapsed = [&]() {
            return chrono::duration_cast<chrono::milliseconds>(chrono::steady_clock::now() - start).count();
        };
        int prev = -2;
        u64 renders = 0;
        while (elapsed() < 8000) {
            auto t = chrono::steady_clock::now();
            dispatchBank();
            auto before = runs;
            invoke("nativeGLRender");
            if (opt.metrics) dispatches.drainRender += runs - before;
            ++renders;
            before = runs;
            idle(t + chrono::milliseconds(16));
            if (opt.metrics) dispatches.drainIdle += runs - before;
            const auto mask = commands.outstanding(bus, imageBase);
            if (prev != mask) {
                printf("drain ms=%lld queues=%d dispatches=%llu\n", static_cast<long long>(elapsed()), mask,
                       commands.visits);
                prev = mask;
            }
            if (bank.pending.empty() && commands.drained(mask, elapsed())) break;
        }
        printf("drain done ms=%lld queues=%d quiet=%d dispatches=%llu renders=%llu\n",
               static_cast<long long>(elapsed()), prev, commands.quiet, commands.visits, renders);
        if (prev != 0 && commands.visits) fprintf(stderr, "request drain incomplete, verify saved queue\n");
    }
    pending("drained");
    invoke("nativeOnPause");
    costs.phase = Samples::Phase::Paused;
    const auto before = runs;
    auto until = chrono::steady_clock::now() + chrono::milliseconds(450);
    while (chrono::steady_clock::now() < until)
        idle(chrono::steady_clock::now() + chrono::milliseconds(10));
    if (opt.metrics) dispatches.pauseIdle += runs - before;
    pending("paused");
    invoke("nativeOnStop");
    pending("stopped");
    invoke("nativeDestroy");
    pending("destroyed", true);
}
void Machine::boot() {
    threadId = MAIN_THREAD;
    const auto timing = hostSetting(L"CITY_TIMING");
    const bool early = timing == L"sample" || timing == L"full";
    if (early) {
        opt.metrics = true;
        costs.start();
    }
    initArray();
    costs.base = imageBase;
    if (early) costs.flush(names);
    jniOnLoad();
    if (early) costs.flush(names);
    onload = false;
    loadOptions();
    check(!opt.persistent || registers.mode == RegisterPolicy::Guarded, "register experiment on a save");
    check(!early || opt.metrics, "inconsistent timing mode");
    printf("registers mode=%s precise=%u elimination=%u\n", registers.name(),
           registers.mode == RegisterPolicy::Guarded, registers.mode == RegisterPolicy::Eliminate);
    if (opt.metrics) {
        if (!early) costs.start();
        textures.open();
    }
    const auto threadSetting = hostSetting(L"CITY_DECODE_THREADS");
    const auto workerCount = threadSetting.empty() ? 0u : u32(stoul(threadSetting));
    if (workerCount) {
        decodePool = make_unique<decoding::Pool>(workerCount);
        const auto mode = hostSetting(L"CITY_PREFETCH");
        if (mode != L"off")
            ahead = make_unique<ResourceAhead>(*decodePool, opt.fastDeflate && mode != L"textures",
                                               opt.fastLz4 && mode != L"frames");
    }
    if (opt.metrics || opt.fastPng || opt.verifyPng) png.install(bus, imageBase);
    if (opt.downloadWindow > 16) setDownloadWindow(bus, imageBase, opt.downloadWindow);
    if (opt.fastLz4) lz4.install(bus, imageBase);
    if (opt.fastDeflate) resources.install(bus, imageBase, opt.verifyDeflate);
    if (opt.pixels) pixelLoops.install(bus, imageBase);
    if (opt.fastQuests) quests.install(bus, imageBase, opt.verifyQuests);
    if (opt.incremental()) refresh.install(bus, imageBase, opt);
    if (opt.spatialIndex != RefreshMode::Guest)
        spatial.install(bus, imageBase, opt.spatialIndex, opt.metrics);
    if (opt.prerequisites != PrerequisiteMode::Guest)
        prerequisites.install(bus, imageBase, opt.prerequisites, opt.metrics);
    if (opt.fastCity) {
        city.install(bus, imageBase, opt.verifyCity);
        splines.install(bus, imageBase, opt.verifyCity);
    }
    if (opt.fastStrings) shortStrings.install(bus, imageBase, opt.verifyStrings);
    if (opt.upstream) {
        quads.install(bus, imageBase, opt.verifySprites);
        if (hostSetting(L"CITY_SPRITE_RUNS") == L"1") spriteRuns.install(bus, imageBase, opt.verifySprites);
    }
    if (opt.persistent) commands.install(bus, imageBase);
    setupEnv();
    if (opt.parallel && inlineExclusive && monitor.GetProcessorCount() == 2)
        workerCore = make_unique<WorkerCore>(config(), bus, opt.metrics, costs.period);
    if (opt.parallel && !workerCore) puts("parallel unavailable, using cooperative scheduling");
    bool closed = false;
    try {
        until(opt.goal);
    } catch (const UserClose&) {
        // Preserve counters even if a close request arrived mid-dispatch.
        closed = true;
    }
    if (opt.metrics) costs.flush(names);
    costs.frameTag = 0;
    if (workerCore) {
        collectWorker(true);
        const auto& w = *workerCore;
        printf("parallel jobs=%llu ticks=%llu svc=%llu png=%llu overlap=%llu waited_us=%llu\n", w.jobs, w.ticks,
               w.handoffs, w.pngJobs, w.overlap, w.waitedUs);
        workerCore.reset();
    }
    if (decodePool) {
        decodePool->stop();
        collectImages(false);
        const auto& pool = *decodePool;
        check(images.reads.empty() && images.committed + images.fallback == images.queued &&
                  pool.accepted == pool.finished,
              "unfinished resource decode");
        printf("decode pool threads=%u jobs=%llu refused=%llu failed=%llu peak=%u bytes=%zu work_us=%llu "
               "png=%llu published=%llu fallback=%llu wait_us=%llu\n",
               workerCount, pool.finished, pool.refused, pool.failed, pool.peak, pool.highWater, pool.elapsed,
               images.queued, images.committed, images.fallback, images.waitedUs);
        if (ahead) {
            ahead->report();
            ahead.reset();
        }
        decodePool.reset();
    }
    if (opt.prerequisites != PrerequisiteMode::Guest) prerequisites.retire();
    if (opt.persistent && canFinish) finishSession();
    if (opt.sprites) sprites.close(gl, textures);
    if (opt.fastQuests) quests.report(!closed || opt.persistent);
    if (opt.incremental()) refresh.report(opt, !closed || opt.persistent);
    if (opt.spatialIndex != RefreshMode::Guest) spatial.report(!closed || opt.persistent);
    if (opt.prerequisites != PrerequisiteMode::Guest) prerequisites.close(!closed || opt.persistent);
    if (opt.fastCity) {
        city.report();
        splines.report();
    }
    if (opt.fastStrings) shortStrings.report();
    if (opt.upstream) quads.report();
    if (spriteRuns.enabled) spriteRuns.report(!closed || opt.persistent);
    if (opt.singleLevel) {
        const auto& s = textures.images;
        printf("residency single=%llu packed=%llu regular=%llu extra_levels_avoided=%llu\n", s.allocated,
               s.packed, s.original, s.savedLevels);
    }
    printf("png native=%llu compared=%llu original=%llu host_us=%llu\n", png.native, png.verified, png.fallback,
           png.hostUs);
    check(!png.diverged, "native PNG decode diverged");
    if (opt.pixels) {
        printf("pixels premult=%llu rgba4=%llu rgb565=%llu mip=%llu checked=%llu slow=%llu host_us=%llu\n",
               pixelLoops.pixels[0], pixelLoops.pixels[1], pixelLoops.pixels[2], pixelLoops.pixels[3],
               pixelLoops.verified, pixelLoops.slow, pixelLoops.hostNs / 1000);
    }
    printf("sockets opened=%llu peak=%zu exhausted=%llu\n", network.opened, network.peak, network.exhausted);
    if (opt.fastDeflate) resources.report();
    if (opt.fastLz4)
        printf("LZ4 encode=%llu decode=%llu checked=%llu fallback=%llu\n", lz4.packed, lz4.unpacked,
               lz4.verified, lz4.fallback);
    if (opt.assetCache && inScene) AssetStore::save(files, opt.cache, opt.metrics);
    if (opt.metrics) {
        costs.flush(names);
        // A close can interrupt stop() before an exit reaches the dispatcher.
        const u32 interrupted = runs - u32(costs.total);
        check(!early || interrupted <= u32(closed), "lost dispatch accounting");
        printf("dispatches render=%llu idle=%llu cityCamera=%llu drain_render=%llu drain_idle=%llu "
               "pause_idle=%llu\n",
               dispatches.render, dispatches.idle, dispatches.camera, dispatches.drainRender,
               dispatches.drainIdle, dispatches.pauseIdle);
        printf("profile exits=%llu timed=%llu rate=%u period=%u hits=%llu runs32=%u interrupted=%u phases=2 "
               "camera_entries=1\n",
               costs.total, costs.timed, costs.rate, costs.period, costs.sampler.total, runs, interrupted);
        printf("textures decoded=%llu decode_us=%llu uploaded=%llu upload_us=%llu deleted=%llu peak=%llu\n",
               textures.decoded, textures.decodeUs, textures.uploaded, textures.uploadUs, textures.retired,
               textures.peakBytes);
    }
    for (auto& [name, n] : java.stats)
        printf("jni %s count=%u\n", name.c_str(), n);
    printf("summary frames=%llu draws=%llu uploads=%llu etc=%llu switches=%llu exidx=%u heap=%u peak=%u "
           "jni_pins=%zu\n",
           costs.frames, gl.draws, gl.uploads, gl.etcUploads, switches, unwindQueries, bus.used, bus.highWater,
           java.pins.size());
    if (closed)
        puts("CLOSED by user");
    else
        printf("PASS target=%s runs=%u jni=%u\n", opt.goal.c_str(), runs, jniCount);
}
