#pragma once
#include "bus.h"

// Per-interval counts are exact. Timing covers a rotating sample of 1/251
// trap exits, including the JIT segment immediately before each one.
struct Samples {
    struct Row {
        u64 calls{}, samples{}, nativeNs{}, shimNs{};
    };
    using Clock = chrono::steady_clock;
    ofstream csv, slices, wheel;
    array<Row, 1026> rows{};
    u64 frames{}, lastFrame{}, total{};
    Clock::time_point time = Clock::now(), previous = time;
    void start() {
        slices.open("slices.csv");
        slices << "frame,worker,pc_rva,lr_rva\n";
        csv.open("costs.csv");
        wheel.open("wheel.csv");
        check(csv.good() && wheel.good(), "cost log");
        wheel.precision(10);
        wheel << "frame,delta,available,anchor_x,anchor_y,old_zoom,old_x,old_y,requested,zoom,x,y,input_us\n";
        csv << "stage,start_frame,end_frame,elapsed_ms,name,calls,samples,jit_ns,shim_ns\n";
        previous = time = Clock::now();
    }
    void flush(const string& name, const vector<string>& imports) {
        const auto now = Clock::now();
        const auto millis = chrono::duration_cast<chrono::milliseconds>(now - previous).count();
        for (size_t i = 0; i < rows.size(); ++i) {
            const auto& row = rows[i];
            if (!row.calls) continue;
            string symbol = i == 1024 ? "jni" : i == 1025 ? "yield" : imports.at(i);
            csv << name << ',' << lastFrame << ',' << frames << ',' << millis << ',' << symbol << ','
                << row.calls << ',' << row.samples << ',' << row.nativeNs << ',' << row.shimNs << '\n';
        }
        csv.flush();
        slices.flush();
        rows.fill(Row{});
        previous = now;
        lastFrame = frames;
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
