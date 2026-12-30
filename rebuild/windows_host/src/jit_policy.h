#pragma once
#include "bus.h"

// These settings must be available before the first translated constructor.
// The launcher sets all values explicitly rather than inheriting experiments.
inline wstring hostSetting(const wchar_t* key) {
    wchar_t value[32]{};
    auto n = GetEnvironmentVariableW(key, value, size(value));
    check(n < size(value), "invalid host setting");
    return {value, n};
}

struct RegisterPolicy {
    enum Mode { Guarded, Control, Eliminate };
    Mode mode = Guarded;
    explicit RegisterPolicy(wstring_view option) {
        if (option == L"control")
            mode = Control;
        else if (option == L"eliminate")
            mode = Eliminate;
        else
            check(option.empty() || option == L"guarded", "unknown register mode");
    }
    void configure(A32::UserConfig& c) const {
        // The pinned x64 A32 backend runs A32GetSetElimination only if
        // check_halt_on_memory_access is false. Isolate the two changes.
        c.check_halt_on_memory_access = mode == Guarded;
        if (mode == Control)
            c.optimizations = c.optimizations & ~Dynarmic::OptimizationFlag::GetSetElimination;
        check(!c.unsafe_optimizations &&
                  c.HasOptimization(Dynarmic::OptimizationFlag::GetSetElimination) == (mode != Control),
              "unexpected Dynarmic optimizer flags");
    }
    const char* name() const {
        return mode == Guarded ? "guarded" : mode == Control ? "control" : "eliminate";
    }
};
