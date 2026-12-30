#pragma once
constexpr u32 MAIN_THREAD = 0x68000000;
enum class Wait { Ready, Condition, Sleep, Join, Lock, Finished, Running, Decode };
using Micros = int64_t;
inline Micros utcMicros() {
    return chrono::duration_cast<chrono::microseconds>(chrono::system_clock::now().time_since_epoch()).count();
}
struct GuestThread {
    u32 id = 0, stackTop = TOP, mutex = 0, waitOn = 0, joinResult = 0, result = 0;
    Wait wait = Wait::Ready;
    bool detached = false, exiting = false, reaped = false;
    u32 exitCalls = 0;
    u32 pendingSvc = 0;
    int niceness = 0;
    Micros wake = 0;
    Pending cpu{};
    vector<Pending> nesting;
    map<u32, u32> values;
};
