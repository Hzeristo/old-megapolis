#pragma once
#include "bus.h"

// Stop at a jittered guest tick budget, independently of scheduler slices.
// Resume in place: no pthread switch, synthetic SVC or extra time quantum.
// A hit at a service boundary is annotated separately from an interior PC.
class JitSampler {
    struct Hit {
        u32 pc, lr, svc, worker;
        u64 frame;
    };
    vector<Hit> hits;
    u32 period{}, state = 0x319407, remaining{};
    u32 interval() {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        return period / 2 + state % period;
    }

public:
    u64 total{};
    void start(u32 ticks) {
        check(!ticks || (ticks >= 1024 && ticks <= 10000000), "invalid JIT sampling interval");
        period = ticks;
        if (ticks) remaining = interval();
    }
    bool enabled() const { return period != 0; }
    HR run(A32::Jit& cpu, Bus& bus, u64 frame, u32 worker) {
        const u64 original = bus.slice;
        u64 left = original;
        for (;;) {
            const auto before = bus.ticks;
            bus.slice = min<u64>(remaining, left);
            const HR reason = cpu.Run();
            bus.slice = original;
            const auto spent = before - bus.ticks;
            if (spent >= remaining) {
                const auto& r = cpu.Regs();
                hits.push_back({r[15], r[14], bus.svc, worker, frame});
                ++total;
                remaining = interval();
            } else {
                remaining -= u32(spent);
            }
            if (reason != HR{} || bus.svc || !bus.ticks || spent >= left || !spent) return reason;
            left -= spent;
        }
    }
    void drain(ostream& out, u32 base, const char* core) {
        const auto rva = [=](u32 p) { return p >= base && p - base < 0x4000000 ? (p - base) & ~1u : 0; };
        for (auto [pc, lr, svc, worker, frame] : hits) {
            // Import/JNI gates and helpers are outside the image. When the
            // PC is outside it, report a caller hit rather than invent an RVA.
            const auto where = rva(svc ? pc - 2 : pc);
            const auto caller = rva(lr);
            out << frame << ',' << worker << ',' << core << ',' << svc << ','
                << (where ? "pc" : caller ? "caller" : "external") << ',' << (where ? where : caller) << ','
                << caller << '\n';
        }
        hits.clear();
    }
};
