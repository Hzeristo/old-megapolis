#pragma once
#include "bus.h"
struct Pending {
    array<u32, 16> gpr;
    array<u32, 64> ext;
    u32 cpsr, fpscr, control;
};
#include "state.h"
#include "assets.h"
#include "cooperative.h"
#include "network.h"
#include "angle.h"
#include "window.h"
#include "wheel.h"
#include "stats.h"
#include "texture.h"
#include "parallel.h"
#include "pixels.h"
#include "pack.h"
#include "resources.h"
#include "quests.h"
#include "refresh.h"
#include "prerequisites.h"
#include "spatial.h"
#include "city.h"
#include "spline.h"
#include "short_strings.h"
#include "sprites.h"
#include "quads.h"
struct Machine {
    Bus bus;
    u64 lcg = 0x1234abcd330eULL;
    Options opt;
    Java java;
    VirtualFiles files;
    LocalNet network;
    PendingCommands commands;
    bool netCall(const string&);
    Desktop desktop; // Keep the HWND alive until after EGL has released the swap chain.
    WheelZoom wheel;
    Angle gl;
    TextureStats textures;
    SpriteBatch sprites;
    QuadBridge quads;
    TextureBudget vram;
    PngBridge png;
    PixelLoops pixelLoops;
    Lz4Bridge lz4;
    ResourceBlocks resources;
    QuestQueries quests;
    IncrementalRefresh refresh;
    QuestPrerequisites prerequisites;
    SpatialIndex spatial;
    CityScans city;
    SplineLengths splines;
    ShortStrings shortStrings;
    void pngTrap(u32 n, bool foregroundWork);
    void dispatchInput();
    void updateWheel(Desktop::Input event);
    void sendMotion(Desktop::Input event);
    u64 controlId = 0, lastRequest = 0;
    void startControl();
    string checkControl();
    void controlAck(const string&);
    void checkStop();
    bool requestedCapture = false, canFinish = false;
    void finishSession();
    string stage = "constructors";
    bool tracing = false;
    Samples costs;
    FrameTimer limiter;
    bool inScene = false;
    const char* lastImport = "none";
    map<u32, GuestThread> threads;
    map<u32, u32> mutexOwner;
    u64 switches = 0;
    u32 nextWorker = 1, lastSlice = 0;
    u32 exidx = 0, unwindCount = 0, unwindQueries = 0;
    bool yielding = false;
    u32 errnoPtr() const { return threadId == MAIN_THREAD ? GUEST_ERRNO : threadId; }
    u32 tid() const { return 407 + (threadId - MAIN_THREAD) / 4096; }
    void schedule();
    void idle(chrono::steady_clock::time_point deadline);
    void threadExit(u32 value);
    bool threadCall(const string&);
    void switchTo(GuestThread&);
    void save(GuestThread&);
    u32 lastLR = 0;
    void boot();
    void until(const string& goal);
    static constexpr u64 mainBudget = 48000000000ULL;
    u32 callMain(u32 entry, array<u32, 4> args, span<const u32> stack = {});
    u32 invoke(const string& name, vector<u32> args = {}, bool isStatic = false);
    void onCreate();
    bool javaMethod(const string&, const string&, u32, u32);
    bool fileCall(const string&);
    bool bionic(const string&);
    void glCall(const string&);
    void argsTrace(const string&);
    void loadOptions();
    void setupEnv();
    Dynarmic::ExclusiveMonitor monitor;
    const bool inlineExclusive = bus.direct && GetEnvironmentVariableW(L"CITY_INLINE_ATOMICS", nullptr, 0);
    enum class Retry { None, Change, Switch } retry{};
    A32::Jit cpu;
    unique_ptr<WorkerCore> workerCore;
    u32 pendingSvc = 0;
    bool dispatchWorker(const PngBridge::Job& pngJob = {});
    bool collectWorker(bool block);
    vector<Pending> suspended;
    u32 runs{}, depth{}, peak{}, tidCalls{}, onceCalls{}, initCalls{}, maxPending{}, helperExits{};
    A32::UserConfig config() {
        A32::UserConfig c{};
        c.callbacks = &bus;
        c.global_monitor = &monitor;
        c.arch_version = A32::ArchVersion::v7;
        c.check_halt_on_memory_access = true;
        if (!GetEnvironmentVariableW(L"A32_CHECKED", nullptr, 0)) {
            c.page_table = bus.pages.get();
            if (bus.direct) {
                c.fastmem_pointer = reinterpret_cast<uintptr_t>(bus.direct);
                c.fastmem_exclusive_access = inlineExclusive;
            }
            c.detect_misaligned_access_via_page_table = 8 | 16 | 32 | 64;
            c.only_detect_misalignment_via_page_table_on_page_boundary = true;
        }
        c.code_cache_size = 256 * 1024 * 1024;
        return c;
    }
    explicit Machine(const char* guest, bool dual) : monitor(dual ? 2 : 1), cpu(config()) {
        bus.cpu = &cpu;
        printf("memory mode=%s\n",
               bus.direct ? "direct"
                          : GetEnvironmentVariableW(L"A32_CHECKED", nullptr, 0) ? "checked" : "pages");
        printf("exclusive mode=%s\n", inlineExclusive ? "inline" : "callback");
        ifstream f(guest, ios::binary);
        check(bool(f), "no guest.bin");
        vector<u8> text(istreambuf_iterator<char>(f), {});
        check(text.size() == 0x404, "unexpected guest length");
        text.resize(4096);
        bus.map(CODE, RX, move(text));
        bus.map(DATA, RW, vector<u8>(4096));
        bus.map(TOP - 0x100000, RW, vector<u8>(0x100000));
    }
    void enter(u32 fn) {
        check(bus.locate(fn & ~1u, 2, 1) != nullptr, "bad guest entry");
        cpu.SetCpsr(0x10 | ((fn & 1) << 5));
        cpu.Regs()[15] = fn & ~1u;
        cpu.Regs()[14] = RET;
    }
    void start(u32 fn, u32 arg = 0, u64 budget = 100000) {
        check(!cpu.IsExecuting() && suspended.empty(), "invalid start");
        cpu.Reset();
        // Reset clears halt_reason, including pending range invalidations.
        // Re-arm it so a trap installed between runs also affects cached code.
        if (!bus.fetchOverrides.empty()) cpu.HaltExecution(HR::CacheInvalidation);
        monitor.Clear();
        bus.ticks = budget;
        bus.fault = nullptr;
        bus.address = 0;
        bus.errors = 0;
        cpu.Regs()[0] = arg;
        cpu.Regs()[13] = TOP;
        enter(fn);
    }
    u32 stop() {
        check(!cpu.IsExecuting() && !depth, "recursive Run");
        if (pendingSvc) {
            ++runs;
            return exchange(pendingSvc, 0);
        }
        bus.svc = 0;
        ++runs;
        peak = max(peak, ++depth);
        auto reason = cpu.Run();
        --depth;
        if (workerCore && workerCore->id && workerCore->executing.load(memory_order_relaxed))
            ++workerCore->overlap;
        check(!cpu.IsExecuting() && !bus.invalidCallback, "invalid callback state");
        if (bus.fault) {
            check((reason & HR::MemoryAbort) == HR::MemoryAbort, "fault missing MemoryAbort");
            throw runtime_error(bus.fault);
        }
        if (opt.ta && controlId && !(runs & 0x3ffff)) checkStop();
        if (desktop.quit && !(opt.persistent && canFinish)) throw UserClose{};
        if (!bus.ticks) throw runtime_error("budget");
        if (reason == HR{} && !bus.svc && threads.size() > 1) return 0;
        check(reason == HR::UserDefined1 && bus.svc, "unknown halt reason");
        check((cpu.Regs()[13] & 7) == 0, "unaligned public SP");
        return bus.svc;
    }
    void once() {
        auto& r = cpu.Regs();
        ++onceCalls;
        const u32 control = r[0], fn = r[1];
        check(bus.locate(control, 4, RW) && !(control & 3), "bad once pointer");
        const u32 state = bus.load<u32>(control);
        if (state == 2) {
            r[0] = 0;
            return;
        }
        check(!state && suspended.size() < 16, "unexpected once state or depth");
        suspended.push_back({r, cpu.ExtRegs(), cpu.Cpsr(), cpu.Fpscr(), control});
        bus.store(control, 1u);
        ++initCalls;
        maxPending = max(maxPending, u32(suspended.size()));
        cpu.ClearExclusiveState();
        enter(fn);
    }
    void resume() {
        const auto f = suspended.back();
        suspended.pop_back();
        check(cpu.Regs()[13] == f.gpr[13], "init SP not restored");
        cpu.ClearExclusiveState();
        cpu.Regs() = f.gpr;
        cpu.ExtRegs() = f.ext;
        cpu.SetCpsr(f.cpsr);
        cpu.SetFpscr(f.fpscr);
        bus.store(f.control, 2u);
        completedOnce.push_back(f.control);
        cpu.Regs()[0] = 0;
    }
    vector<string> names;
    array<unsigned, 1024> hits{};
    vector<array<u32, 3>> destructors;
    vector<u32> completedOnce;
    // Only one guest thread exists. Save guest destructor addresses without calling them.
    map<u32, pair<u32, u32>> tls;
    bool fromElf = false;
    u32 slot = 0, current = 0, imageBase = 0;
    array<u32, 8> preserved{};
    array<u32, 16> vfp{};
    void markCall() {
        copy_n(cpu.Regs().begin() + 4, 8, preserved.begin());
        copy_n(cpu.ExtRegs().begin() + 16, 16, vfp.begin());
    }
    void checkReturn() {
        check(equal(preserved.begin(), preserved.end(), cpu.Regs().begin() + 4), "callee-saved GPR changed");
        check(equal(vfp.begin(), vfp.end(), cpu.ExtRegs().begin() + 16), "callee-saved D8-D15 changed");
    }
    void initArray();
    void setupStdio();
    bool onload = false, failAlt = false;
    u32 altPtr = 0, altSize = 0;
    map<u32, array<u32, 4>> signals;
    string maps;
    u32 mapReads = 0;
    size_t cursor = 0;
    bool opened = false, denyMaps = false;
    void jniOnLoad();
    bool envReady = false;
    u32 threadId{}, local{}, global{}, globalOwner{}, jniCount{}, pthreadSelfCalls{};
    void jniTrap();
    void signalCall(const string&);
    bool onloadCall(const string&);
    void imports();
    u32 drive(bool trace = false, bool workerOnly = false) {
        auto& r = cpu.Regs();
        for (size_t i = 0; i < (envReady ? 300000000u : 1000000u); ++i) {
            if (i && i % 25000000 == 0)
                printf("progress stage=%s exits=%zu tid=%u pc=%08x caller=%08x heap=%u\n", stage.c_str(), i,
                       tid(), r[15], r[14], bus.used);
            if (workerOnly && threadId == MAIN_THREAD) return 0;
            const bool sample = opt.metrics && (runs % 251 == 0);
            Samples::Clock::time_point t0{}, t1{};
            if (sample) t0 = Samples::Clock::now();
            const auto n = stop();
            if (sample) t1 = Samples::Clock::now();
            if (opt.metrics && n != 5 && n != 6) ++costs.rows[1025].calls;
            if (trace)
                printf("  svc=%u resume_pc=%08x sp=%08x r4=%u s4=%u pending=%zu once=%u data=%u\n", n, r[15],
                       r[13], r[4], cpu.ExtRegs()[4], suspended.size(), bus.load<u32>(DATA),
                       bus.load<u32>(DATA + 4));
            if (!n) {
                if (workerCore && threadId != MAIN_THREAD && !workerOnly) dispatchWorker();
                if (opt.metrics)
                    costs.slices << costs.frames << ',' << tid() << ',' << r[15] - imageBase << ','
                                 << r[14] - imageBase << '\n';
                schedule();
                continue;
            }
            if (onload && n >= 0x43 && n <= 0x47)
                throw runtime_error("unimplemented JavaVM slot " + to_string(n - 0x40));
            if (fromElf)
                check(n == 3 || n == 5 ||
                          (envReady &&
                           (n == 6 || (n >= 8 && n <= 16) || (opt.fastQuests && n >= 17 && n <= 24))) ||
                          n == 7 || n == 27 ||
                          (opt.fastCity && envReady && ((n >= 28 && n <= 33) || (n >= 40 && n <= 43))) ||
                          (opt.fastStrings && envReady && n >= 34 && n <= 39) ||
                          (opt.upstream && envReady && (n == 44 || n == 45)) ||
                          (opt.persistent && envReady && n == 46) ||
                          (opt.fastCity && envReady && (n == 47 || n == 48)) ||
                          (opt.fastDeflate && envReady && (n == 49 || n == 50)) ||
                          (opt.incremental() && envReady && n >= 51 && n <= 59) ||
                          (opt.spatialIndex != RefreshMode::Guest && envReady && n >= 76 && n <= 81) ||
                          (opt.prerequisites != PrerequisiteMode::Guest && envReady &&
                           ((n >= 60 && n <= 66) || (n >= 72 && n <= 75))),
                      "unexpected SVC in ELF path");
            switch (n) {
            case 1:
                once();
                break;
            case 2:
                ++tidCalls;
                r[0] = 7;
                break;
            case 26:
                // Only the synthetic exclusive-access fixture uses this gate.
                check(!fromElf && r[3] == 1 && (retry == Retry::None || r[1] == 40), "exclusive probe");
                if (retry == Retry::Change) bus.store(r[0], 50u);
                if (retry == Retry::Switch) {
                    cpu.ClearExclusiveState();
                    monitor.ClearProcessor(0);
                }
                break;
            case 27:
                ++helperExits;
                if (r[15] == CODE + 0x322) throw runtime_error("division fault");
                if (r[15] == CODE + 0x362) {
                    check(bionic("iswspace"), "wide space fallback");
                } else if (r[15] == CODE + 0x3a2) {
                    memset(bus.require(r[0], r[1], 2), 0, r[1]);
                } else if (r[15] == CODE + 0x402) {
                    memmove(bus.require(r[0], r[2], 2), bus.require(r[1], r[2], 4), r[2]);
                } else
                    throw runtime_error("unknown guest helper");
                break;
            case 3:
                check(r[15] == RET + 1 && (cpu.Cpsr() & 32), "wrong return trap");
                if (suspended.empty()) {
                    if (envReady && threadId != MAIN_THREAD) {
                        threadExit(r[0]);
                        schedule();
                        continue;
                    }
                    if (!envReady) check(r[13] == TOP, "unbalanced guest stack");
                    return r[0];
                }
                resume();
                break;
            case 5: {
                const u32 idx = (r[15] - 0x60000002u) / 4;
                imports();
                if (opt.metrics) {
                    auto& row = costs.rows.at(idx);
                    ++row.calls;
                    if (sample) {
                        const auto now = Samples::Clock::now();
                        ++row.samples;
                        row.nativeNs += chrono::duration_cast<chrono::nanoseconds>(t1 - t0).count();
                        row.shimNs += chrono::duration_cast<chrono::nanoseconds>(now - t1).count();
                    }
                }
                break;
            }
            case 6:
                check(envReady, "unexpected JNI gate");
                if (opt.metrics) ++costs.rows[1024].calls;
                jniTrap();
                break;
            case 17:
            case 18:
            case 19:
            case 20:
            case 21:
            case 22:
            case 23:
            case 24:
                quests.trap(bus, r, imageBase, threadId, n, opt.verifyQuests);
                break;
            case 28:
            case 29:
            case 30:
            case 31:
            case 32:
            case 33:
                city.trap(bus, r, imageBase, threadId, n);
                break;
            case 34:
            case 35:
            case 36:
            case 37:
            case 38:
            case 39:
                shortStrings.trap(bus, r, imageBase, threadId, n, workerCore && workerCore->id);
                break;
            case 40:
            case 41:
            case 42:
            case 43:
                city.timeScan(bus, r, imageBase, threadId, n, workerCore && workerCore->id);
                break;
            case 44:
                check(r[15] == imageBase + QuadBridge::call + 2 && (cpu.Cpsr() & 32), "unexpected quad call");
                if (threadId == MAIN_THREAD && stage == "nativeGLRender" && !(workerCore && workerCore->id) &&
                    !(cpu.Fpscr() & 0x01c00000) && quads.draw(bus, imageBase, r, gl, textures, sprites)) {
                    r[15] = imageBase + QuadBridge::resume;
                } else {
                    r[14] = imageBase + QuadBridge::resume + 1;
                    r[15] = imageBase + QuadBridge::submit;
                }
                break;
            case 45:
                check(opt.verifySprites && r[15] == imageBase + QuadBridge::resume + 2,
                      "unexpected quad return");
                if (threadId == MAIN_THREAD) quads.verify(bus, r, textures);
                r[0] = bus.load<u32>(imageBase + 0x1f31358);
                break;
            case 47:
            case 48:
                splines.trap(bus, r, imageBase, threadId, n, cpu.Fpscr(), workerCore && workerCore->id);
                break;
            case 49:
            case 50:
                resources.trap(bus, r, imageBase, threadId, n);
                break;
            case 76:
            case 77:
            case 78:
            case 79:
            case 80:
            case 81:
                check((cpu.Cpsr() & 32) && opt.spatialIndex != RefreshMode::Guest,
                      "invalid scene index service");
                spatial.trap(bus, r, imageBase, n, threadId == MAIN_THREAD,
                             stage == "nativeGLRender" && !(workerCore && workerCore->id), costs.frames + 1);
                break;
            case 60:
            case 61:
            case 62:
            case 63:
            case 64:
            case 65:
            case 66:
            case 72:
            case 73:
            case 74:
            case 75:
                check((cpu.Cpsr() & 32) && opt.prerequisites != PrerequisiteMode::Guest,
                      "invalid prerequisite service");
                prerequisites.trap(bus, r, imageBase, n, threadId == MAIN_THREAD,
                                   stage == "nativeGLRender" && !(workerCore && workerCore->id),
                                   costs.frames + 1);
                break;
            case 51:
            case 52:
            case 53:
            case 54:
            case 55:
            case 56:
            case 57:
            case 58:
            case 59:
                check((cpu.Cpsr() & 32) && opt.incremental(), "invalid refresh service");
                refresh.trap(bus, r, imageBase, n, opt, threadId == MAIN_THREAD,
                             stage == "nativeGLRender" && !(workerCore && workerCore->id), costs.frames + 1);
                break;
            case 46:
                check(r[15] == imageBase + PendingCommands::capture + 2, "invalid local proxy");
                commands.proxy = r[9] = r[0];
                ++commands.visits;
                break;
            case 14:
            case 15:
            case 16:
                lz4.trap(bus, r, imageBase, threadId, n, opt.verifyPng);
                break;
            case 12:
                pixelLoops.enter(bus, r, imageBase, threadId, opt.verifyPng);
                break;
            case 13:
                pixelLoops.leave(bus, r, imageBase, threadId);
                break;
            case 11:
                check(r[15] == TextureBudget::GATE + 2 && r[14] == imageBase + 0x1cf4c5b &&
                          bus.load<u32>(r[0]) == imageBase + 0x2c38218,
                      "texture budget query");
                vram.framework = r[0];
                r[15] = imageBase + TextureBudget::QUERY - 1;
                break;
            case 8:
            case 9:
            case 10:
                pngTrap(n, !workerOnly);
                break;
            case 7: {
                ++helperExits;
                check(r[15] == CODE + 0x2b2 && r[2] > 64, "unexpected bulk memcmp");
                auto a = bus.require(r[0], r[2], 4);
                auto b = bus.require(r[1], r[2], 4);
                r[0] = u32(memcmp(a, b, r[2]));
                break;
            }
            default:
                throw runtime_error("unknown svc");
            }
            check(!bus.fault, "host data fault");
            if (!threads.empty() && (yielding || runs - lastSlice >= 2048 ||
                                     (workerCore && workerCore->id && !(runs & 127) && workerCore->ready())))
                schedule();
        }
        throw runtime_error("trap limit");
    }
    void synthetic() {
        start(CODE);
        check(stop() == 4 && cpu.Regs()[0] == 42 && !(cpu.Cpsr() & 32) && cpu.Regs()[15] == CODE + 20,
              "ARM interwork");
        puts("PASS ARM -> Thumb -> ARM: r0=42, ARM SVC resume PC=0x10014");
        constexpr u32 partial = 0x32345000;
        bus.map(partial, RW, vector<u8>(100));
        for (auto addr : {DATA + 8, partial + 4}) {
            for (auto event : {Retry::None, Retry::Change, Retry::Switch}) {
                start(CODE + 0x101, addr);
                bus.store(addr, 40u);
                retry = event;
                bus.attempts = bus.stores = 0;
                auto result = drive();
                check(result == (event == Retry::Change ? 51u : 41u) && bus.load<u32>(addr) == result &&
                          cpu.Regs()[3] == (event == Retry::None ? 1u : 2u),
                      "exclusive retry");
                if (!inlineExclusive || addr == partial + 4) check(bus.stores == 1, "exclusive callback count");
                printf("PASS LDREX/STREX event=%d attempts=%u result=%u\n", int(event), cpu.Regs()[3], result);
            }
        }
        retry = Retry::None;
        start(CODE + 0x41, DATA);
        check(drive(true) == 7 && bus.load<u32>(DATA) == 2 && bus.load<u32>(DATA + 4) == 7, "first once");
        start(CODE + 0x41, DATA);
        check(drive() == 7 && onceCalls == 2 && tidCalls == 1 && initCalls == 1 && peak == 1, "repeat once");
        printf("PASS once=%u init=%u gettid=%u result=7 peak_Run=%u\n", onceCalls, initCalls, tidCalls, peak);
        const u32 old = bus.load<u32>(CODE);
        auto reject = [&](u32 entry, u32 arg, const string& why) {
            start(entry, arg, 500);
            try {
                drive();
            } catch (const runtime_error& e) {
                if (why != e.what()) throw;
                if (why == "write" || why == "read") check(bus.address == arg, "wrong fault VA");
                printf("PASS reject %s at %08x\n", e.what(), arg);
                return;
            }
            throw runtime_error("guest failure was swallowed");
        };
        reject(CODE + 0x141, TOP - 0x100004, "write");
        reject(CODE + 0x141, CODE, "write");
        check(old == bus.load<u32>(CODE), "RX modified");
        // Exercise the real memory instructions, including partial pages and
        // a word straddling the end of a mapping.
        for (u32 addr : {DATA + 12, TOP - 4098, partial + 96}) {
            start(CODE + 0x1c1, addr);
            cpu.Regs()[1] = 0x56781234;
            drive();
            check(bus.load<u32>(addr) == 0x56781234, "guest store visibility");
            bus.store(addr, 0x12345678u);
            start(CODE + 0x1a1, addr);
            check(drive() == 0x12345678, "guest read visibility");
        }
        reject(CODE + 0x1a1, partial + 98, "read");
        reject(CODE + 0x1a1, TOP - 2, "read");
        reject(CODE + 0x1c1, TOP - 2, "write");
        reject(CODE + 0x1a1, 0xfffffffdu, "read");
        start(CODE + 0x1a1, CODE);
        check(drive() == old, "RX read failed after invalid writes");
        reject(CODE + 0x161, 0, "budget");
        reject(CODE + 0x181, 0, "unknown svc");
        const auto original = bus.load<u16>(CODE + 0x180);
        bus.thumbTrap(CODE + 0x180, 4);
        start(CODE + 0x181);
        check(stop() == 4 && bus.load<u16>(CODE + 0x180) == original, "stale translated Thumb gate");
    }
};
