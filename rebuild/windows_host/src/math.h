#pragma once
#include "bus.h"

inline double readDouble(u32 lo, u32 hi) {
    return bit_cast<double>((u64(hi) << 32) | lo);
}
static bool mathCall(const string& name, Bus& bus, array<u32, 16>& r) {
    static const set<string> fp{"atan2f", "round", "ceil",  "floor", "floorf", "cosf",  "sinf",  "exp",
                                "acos",   "logf",  "exp2f", "pow",   "ldexp",  "log10", "log",   "modf",
                                "sinh",   "asin",  "atan2", "atan",  "cosh",   "tanh",  "tan",   "roundf",
                                "sqrt",   "sqrtf", "ceilf", "frexp", "cos",    "tanf",  "acosf", "sin"};
    if (!fp.contains(name)) return false;
    if (name.ends_with('f') && name != "modf") {
        auto a = bit_cast<float>(r[0]);
        float ret = name == "atan2f"
                        ? atan2f(a, bit_cast<float>(r[1]))
                        : name == "floorf"
                              ? floorf(a)
                              : name == "cosf"
                                    ? cosf(a)
                                    : name == "sinf"
                                          ? sinf(a)
                                          : name == "logf"
                                                ? logf(a)
                                                : name == "exp2f"
                                                      ? exp2f(a)
                                                      : name == "roundf"
                                                            ? roundf(a)
                                                            : name == "sqrtf"
                                                                  ? sqrtf(a)
                                                                  : name == "ceilf"
                                                                        ? ceilf(a)
                                                                        : name == "tanf" ? tanf(a) : acosf(a);
        r[0] = bit_cast<u32>(ret);
    } else {
        double a = readDouble(r[0], r[1]), b = readDouble(r[2], r[3]), v;
        if (name == "modf") {
            double integral;
            v = modf(a, &integral);
            bus.store(r[2], integral);
        } else if (name == "frexp") {
            int e;
            v = frexp(a, &e);
            bus.store(r[2], e);
        } else
            v = name == "round"
                    ? round(a)
                    : name == "ceil"
                          ? ceil(a)
                          : name == "floor"
                                ? floor(a)
                                : name == "exp"
                                      ? exp(a)
                                      : name == "acos"
                                            ? acos(a)
                                            : name == "pow"
                                                  ? pow(a, b)
                                                  : name == "ldexp"
                                                        ? ldexp(a, int32_t(r[2]))
                                                        : name == "log10"
                                                              ? log10(a)
                                                              : name == "log"
                                                                    ? log(a)
                                                                    : name == "sinh"
                                                                          ? sinh(a)
                                                                          : name == "asin"
                                                                                ? asin(a)
                                                                                : name == "atan2"
                                                                                      ? atan2(a, b)
                                                                                      : name == "atan"
                                                                                            ? atan(a)
                                                                                            : name == "cosh"
                                                                                                  ? cosh(a)
                                                                                                  : name == "ta"
                                                                                                            "nh"
                                                                                                        ? tanh(
                                                                                                              a)
                                                                                                        : name == "tan"
                                                                                                              ? tan(a)
                                                                                                              : name == "sqrt"
                                                                                                                    ? sqrt(
                                                                                                                          a)
                                                                                                                    : name == "cos"
                                                                                                                          ? cos(a)
                                                                                                                          : sin(a);
        u64 bits = bit_cast<u64>(v);
        r[0] = u32(bits);
        r[1] = u32(bits >> 32);
    }
    return true;
}
