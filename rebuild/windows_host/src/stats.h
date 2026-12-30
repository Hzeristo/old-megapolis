#pragma once
#include "jit_policy.h"
#include "jit_profile.h"

inline const char* svcGroup(u32 n) {
    switch (n) {
    case 0: return "quantum";
    case 1: return "once";
    case 2: return "tid";
    case 3: return "return";
    case 5: return "import";
    case 6: return "jni";
    case 7: return "memcmp";
    case 8:
    case 9:
    case 10: return "png";
    case 11: return "video_budget";
    case 12:
    case 13: return "pixels";
    case 14:
    case 15:
    case 16: return "lz4";
    case 27: return "leaf";
    case 44:
    case 45: return "quad";
    case 46: return "commands";
    case 47:
    case 48: return "spline";
    case 49:
    case 50: return "deflate";
    }
    if (n >= 17 && n <= 24) return "quest_query";
    if (n >= 28 && n <= 33) return "city";
    if (n >= 34 && n <= 39) return "strings";
    if (n >= 40 && n <= 43) return "city_timer";
    if (n >= 51 && n <= 59) return "refresh";
    if ((n >= 60 && n <= 66) || (n >= 72 && n <= 75)) return "prerequisite";
    if (n >= 76 && n <= 81) return "spatial";
    if (n == 82 || n == 83) return "terrain_run";
    if (n == 84 || n == 85) return "road_run";
    return "other";
}

// No symbol lookup, guest memory or CSV formatting in the dispatch fast path.
// Exact counts/ticks, optional sampled or exhaustive wall-clock measurements.
struct Samples {
    using Clock = chrono::steady_clock;
    struct Record {
        u64 ticks{};
        u32 role{}, number{}, symbol{};
        bool timed{};
        Clock::time_point begin{}, dispatch{};
    };
    struct Row {
        u64 calls{}, ticks{}, samples{}, nativeNs{}, shimNs{};
        void add(const Record& r, u64 jit, u64 shim) {
            ++calls;
            ticks += r.ticks;
            samples += r.timed;
            nativeNs += jit;
            shimNs += shim;
        }
    };
    static constexpr u32 codes = 128;
    ofstream csv, slices, wheel, services, hotspots, auxiliary;
    array<Row, 1026> rows{};
    array<array<Row, codes>, 3> bySvc{};
    JitSampler sampler;
    u64 frames{}, lastFrame{}, frameTag{}, total{}, timed{};
    u32 period{}, base{}, rate = 251;
    Clock::time_point previous{};
    void start() {
        rate = hostSetting(L"CITY_TIMING") == L"full" ? 1 : 251;
        const auto setting = hostSetting(L"CITY_JIT_PERIOD");
        period = setting.empty() ? 65536u : u32(stoul(setting));
        sampler.start(period);
        slices.open("slices.csv");
        csv.open("costs.csv");
        wheel.open("wheel.csv");
        services.open("svc.csv");
        hotspots.open("jit.csv");
        auxiliary.open("worker.csv");
        check(csv.good() && wheel.good() && slices.good() && services.good() && hotspots.good() &&
                  auxiliary.good(),
              "cost logs");
        slices << "frame,worker,pc_rva,lr_rva\n";
        wheel.precision(10);
        wheel << "frame,delta,available,anchor_x,anchor_y,old_zoom,old_x,old_y,requested,zoom,x,y,input_us\n";
        csv << "stage,start_frame,end_frame,elapsed_ms,name,calls,samples,jit_ns,shim_ns\n";
        services << "stage,start_frame,end_frame,role,svc,group,calls,ticks,samples,jit_ns,shim_ns\n";
        hotspots << "frame,worker,core,svc,source,pc_rva,lr_rva\n";
        auxiliary << "frame,worker,svc,ticks,jit_ns,decode_us\n";
        previous = Clock::now();
    }
    Record begin(u64 ticks, bool main, bool handoff) const {
        Record r;
        r.ticks = ticks;
        r.role = handoff ? 2 : main ? 0 : 1;
        r.timed = total % rate == 0;
        if (r.timed) r.begin = Clock::now();
        return r;
    }
    static void entered(Record& r, u32 code, u32 resume, u64 remaining) {
        if (r.timed) r.dispatch = Clock::now();
        r.number = code;
        r.ticks -= remaining;
        r.symbol = code == 5 ? (resume - 0x60000002u) / 4 : code == 6 ? 1024u : 1025u;
    }
    void end(const Record& r) {
        u64 jit = 0, shim = 0;
        if (r.timed) {
            shim = chrono::duration_cast<chrono::nanoseconds>(Clock::now() - r.dispatch).count();
            // A handed-off SVC has already run on the secondary CPU.
            if (r.role != 2) jit = chrono::duration_cast<chrono::nanoseconds>(r.dispatch - r.begin).count();
            ++timed;
        }
        rows.at(r.symbol).add(r, jit, shim);
        bySvc[r.role].at(r.number).add(r, jit, shim);
        ++total;
    }
    void flush(const string& name, const vector<string>& imports) {
        const auto now = Clock::now();
        const auto millis = chrono::duration_cast<chrono::milliseconds>(now - previous).count();
        for (size_t i = 0; i < rows.size(); ++i) {
            auto& r = rows[i];
            if (!r.calls) continue;
            const auto symbol = i == 1024 ? "jni" : i == 1025 ? "yield" : imports.at(i);
            csv << name << ',' << lastFrame << ',' << frames << ',' << millis << ',' << symbol << ','
                << r.calls << ',' << r.samples << ',' << r.nativeNs << ',' << r.shimNs << '\n';
            r = {};
        }
        constexpr const char* roles[] = {"main", "guest", "handoff"};
        for (size_t i = 0; i < bySvc.size(); ++i) {
            for (u32 n = 0; n < codes; ++n) {
                auto& r = bySvc[i][n];
                if (!r.calls) continue;
                services << name << ',' << lastFrame << ',' << frames << ',' << roles[i] << ',' << n << ','
                         << svcGroup(n) << ',' << r.calls << ',' << r.ticks << ',' << r.samples << ','
                         << r.nativeNs << ',' << r.shimNs << '\n';
                r = {};
            }
        }
        sampler.drain(hotspots, base, "owner");
        csv.flush();
        slices.flush();
        services.flush();
        hotspots.flush();
        check(csv.good() && services.good() && hotspots.good(), "cost trace write");
        lastFrame = frames;
        previous = now;
    }
};

// A per-host timer avoids changing the timer period for the rest of Windows.
class FrameTimer {
    HANDLE event = CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                          TIMER_MODIFY_STATE | SYNCHRONIZE);

public:
    ~FrameTimer() {
        if (event) CloseHandle(event);
    }
    void waitUntil(Samples::Clock::time_point deadline) {
        auto left = chrono::duration_cast<chrono::nanoseconds>(deadline - Samples::Clock::now()).count();
        if (left <= 0) return;
        LARGE_INTEGER due{};
        due.QuadPart = -max<int64_t>(1, left / 100);
        if (event && SetWaitableTimer(event, &due, 0, nullptr, nullptr, FALSE)) {
            if (WaitForSingleObject(event, 1000) == WAIT_OBJECT_0) return;
        }
        this_thread::sleep_until(deadline);
    }
};
