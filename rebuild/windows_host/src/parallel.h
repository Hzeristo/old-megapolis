#pragma once
#include <atomic>
#include "jit_profile.h"

// One extra A32 core. Only the owner interprets SVCs and manages guest objects.
// A guest pthread on this core is unavailable to the cooperative scheduler
// until the continuation has been published back with release/acquire.
class WorkerCore {
    enum class State { Idle, Issued, Done, Shutdown };
    using Clock = chrono::steady_clock;
    Bus callbacks{Bus::CallbackView{}};
    Dynarmic::ExclusiveMonitor& monitor;
    A32::Jit cpu;
    atomic<State> state{State::Idle};
    exception_ptr failure;
    thread worker;
    bool measure{};
    static constexpr u64 quantum = 350000;
    static A32::UserConfig configure(A32::UserConfig c, Bus& view) {
        check(c.fastmem_pointer && c.fastmem_exclusive_access && c.global_monitor &&
                  c.global_monitor->GetProcessorCount() >= 2,
              "parallel memory configuration");
        c.processor_id = 1;
        c.callbacks = &view;
        c.code_cache_size = 64 * 1024 * 1024;
        return c;
    }
    void execute() {
        callbacks.svc = 0;
        callbacks.ticks = quantum;
        callbacks.fault = nullptr;
        result.decodeUs = 0;
        result.decoded = false;
        if (result.png.input) {
            const auto start = Clock::now();
            result.decoded = result.png.run(result.offset);
            result.decodeUs = chrono::duration_cast<chrono::microseconds>(Clock::now() - start).count();
            if (!result.decoded) return;
        }
        cpu.ClearExclusiveState();
        monitor.ClearProcessor(1);
        auto& saved = result.context;
        cpu.Regs() = saved.gpr;
        cpu.ExtRegs() = saved.ext;
        cpu.SetCpsr(saved.cpsr);
        cpu.SetFpscr(saved.fpscr);
        executing.store(true, memory_order_relaxed);
        const auto begin = measure ? Clock::now() : Clock::time_point{};
        const auto reason = sampler.enabled()
                                ? sampler.run(cpu, callbacks, result.frame, 407 + (id - MAIN_THREAD) / 4096)
                                : cpu.Run();
        if (measure) {
            result.jitNs = chrono::duration_cast<chrono::nanoseconds>(Clock::now() - begin).count();
            result.ticks = quantum - callbacks.ticks;
        }
        executing.store(false, memory_order_relaxed);
        monitor.ClearProcessor(1);
        if (callbacks.fault)
            throw runtime_error(string("ARM worker ") + callbacks.fault + " at " + hex32(callbacks.address));
        check(!callbacks.invalidCallback && !cpu.IsExecuting(), "worker callback");
        check((reason == HR{} && !callbacks.svc && !callbacks.ticks) ||
                  (reason == HR::UserDefined1 && callbacks.svc && !(cpu.Regs()[13] & 7)),
              "worker halt");
        saved = {cpu.Regs(), cpu.ExtRegs(), cpu.Cpsr(), cpu.Fpscr(), 0};
    }
    void loop() {
        for (;;) {
            const auto s = state.load(memory_order_acquire);
            if (s == State::Shutdown) return;
            if (s != State::Issued) {
                state.wait(s, memory_order_acquire);
                continue;
            }
            try {
                execute();
            } catch (...) {
                failure = current_exception();
            }
            state.store(State::Done, memory_order_release);
            state.notify_one();
        }
    }
    void wait() { state.wait(State::Issued, memory_order_acquire); }

public:
    struct Result {
        Pending context{};
        PngBridge::Job png{};
        bool decoded{};
        u32 offset{};
        u64 decodeUs{}, jitNs{}, ticks{}, frame{};
    } result;
    JitSampler sampler;
    atomic<bool> executing{false};
    u32 id{};
    u64 jobs{}, handoffs{}, ticks{}, pngJobs{}, overlap{}, waitedUs{};
    explicit WorkerCore(A32::UserConfig c, const Bus& owner, bool metrics = false, u32 period = 0)
        : monitor(*c.global_monitor), cpu(configure(c, callbacks)), measure(metrics) {
        sampler.start(period);
        callbacks.cpu = &cpu;
        callbacks.fetchOverrides = owner.fetchOverrides;
        callbacks.envBase = owner.envBase;
        worker = thread([this] { loop(); });
    }
    ~WorkerCore() {
        wait();
        state.store(State::Shutdown, memory_order_release);
        state.notify_one();
        worker.join();
    }
    void submit(const Bus& owner, u32 tid, const Pending& saved, const PngBridge::Job& png = {},
                u64 frame = 0) {
        check(!id && tid != MAIN_THREAD && state.load(memory_order_acquire) == State::Idle,
              "duplicate worker dispatch");
        // Non-heap mappings only ever grow. Keep our own spans for code,
        // partial pages and read-only callbacks. Heap metadata is owner-only.
        // The primary page table and direct arena publish complete heap pages.
        for (size_t i = callbacks.regions.size(); i < owner.regions.size(); ++i) {
            auto& r = owner.regions[i];
            callbacks.regions.push_back({r.base, r.flags, {}, r.bytes});
        }
        id = tid;
        result = {saved, png};
        result.frame = frame;
        state.store(State::Issued, memory_order_release);
        state.notify_one();
    }
    bool collect(bool block) {
        if (!id) return false;
        if (state.load(memory_order_acquire) != State::Done) {
            if (!block) return false;
            const auto start = Clock::now();
            wait();
            waitedUs += chrono::duration_cast<chrono::microseconds>(Clock::now() - start).count();
        }
        if (failure) rethrow_exception(failure);
        id = 0;
        ++jobs;
        if (result.png.input) ++pngJobs;
        ticks += quantum - callbacks.ticks;
        if (callbacks.svc) ++handoffs;
        state.store(State::Idle, memory_order_release);
        return true;
    }
    u32 svc() const { return callbacks.svc; }
    bool ready() const { return state.load(memory_order_acquire) == State::Done; }
};
