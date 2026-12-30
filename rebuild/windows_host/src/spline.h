#pragma once
#include "bus.h"
#include "decode.h"

// Length of a 4.07 cubic Hermite path. Leave construction of knots,
// tangents and the initial point to the guest. A knot occupies 60 bytes.
// Only the cumulative lengths at +12 and the path total are persistent.
struct SplineLengths : GuestFields {
    static constexpr u32 enter = 0x21b9430, leave = 0x21b94fe;
    struct Weights {
        float left, out, right, in;
    };
    using Point = array<float, 3>;
    vector<float> lengths;
    Point last{};
    u32 verifySp{}, path{}, start{};
    u64 calls{}, segments{}, samples{}, verified{}, fallback{}, peak{};
    bool compare{};

    void install(Bus& b, u32 base, bool checking) {
        check(guestBytesMatch(b.require(base + 0x21b93d8, 352, RX), 352, 0xdaad0d6f) &&
                  guestBytesMatch(b.require(base + 0x1654100, 226, RX), 226, 0xececf132),
              "unknown spline interpolation");
        compare = checking;
        b.thumbTrap(base + enter, 47);
        if (compare) b.thumbTrap(base + leave, 48);
    }
    // Preserve the exact VFP rounding order, including repeated addition
    // of the angle. The original sinf import also uses the host CRT.
    template <size_t N> static const array<Weights, N>& table() {
        static const auto weights = [] {
            array<Weights, N> out{};
            const float step = float(3.14159265358979323846 / double(N * 2));
            float a = step;
            for (auto& c : out) {
                const float t = ::sinf(a), square = t * t, cube = square * t;
                const float twice = (t + t) * t, triple = (t * 3.f) * t;
                c = {(twice * t - triple) + 1.f, (cube - twice) + t, triple + ((t * -2.f) * t) * t,
                     cube - square};
                a += step;
            }
            return out;
        }();
        return weights;
    }
    static Point read(const u8* p) {
        Point a;
        memcpy(a.data(), p, 12);
        return a;
    }
    bool measure(const u8* data, u32 count, Point previous, span<const Weights> basis) {
        lengths.resize(count - 1);
        float total = 0;
        for (u32 i = 1; i < count; ++i) {
            auto a = read(data), out = read(data + 28);
            data += 60;
            auto b = read(data), in = read(data + 16);
            float length = 0;
            for (auto c : basis) {
                Point delta;
                for (u32 k = 0; k < 3; ++k) {
                    const float value = ((c.left * a[k] + c.out * out[k]) + c.right * b[k]) + c.in * in[k];
                    delta[k] = value - previous[k];
                    previous[k] = value;
                }
                length += sqrtf((delta[0] * delta[0] + delta[1] * delta[1]) + delta[2] * delta[2]);
            }
            total += length;
            if (!isfinite(total)) return false;
            lengths[i - 1] = total;
        }
        last = previous;
        return true;
    }
    void trap(Bus& b, array<u32, 16>& r, u32 base, u32 id, u32 svc, u32 fpscr, bool concurrent) {
        if (svc == 48) {
            check(compare && r[15] == base + leave + 2, "unexpected spline postcondition");
            if (verifySp && id == MAIN_THREAD) {
                check(verifySp == r[13] && path == r[5] && b.load<u32>(path) == start &&
                          b.load<u32>(path + 4) == start + (lengths.size() + 1) * 60,
                      "changed spline during comparison");
                auto p = b.require(start, (lengths.size() + 1) * 60, 4);
                for (size_t i = 0; i < lengths.size(); ++i) {
                    if (word(p + 60 * (i + 1) + 12) != bit_cast<u32>(lengths[i]))
                        throw runtime_error("spline length mismatch at segment " + to_string(i));
                }
                check(b.load<u32>(path + 12) == bit_cast<u32>(lengths.back()) &&
                          !memcmp(b.require(verifySp + 16, 12, 4), last.data(), 12),
                      "spline total or endpoint mismatch");
                verified += lengths.size();
                verifySp = 0;
            }
            r[0] = b.load<u32>(base + 0x21b9530);
            return;
        }
        check(r[15] == base + enter + 2 && (id != MAIN_THREAD || !verifySp), "unexpected spline entry");
        r[11] = 1;
        r[15] += 2;
        const auto first = r[0], end = r[1], steps = r[9];
        if (id != MAIN_THREAD || concurrent || (fpscr & 0x01c00000) || (steps != 4 && steps != 64) ||
            end <= first || (end - first) % 60 || end - first < 120 || end - first > 16384 * 60) {
            ++fallback;
            return;
        }
        auto object = b.locate(r[5], 16, RW);
        auto data = b.locate(first, end - first, RW);
        auto point = at(b, r[13], 16, 12);
        const u32 count = (end - first) / 60;
        if (!object || !data || !point || word(object) != first || word(object + 4) != end ||
            word(object + 12) ||
            !measure(data, count, read(point),
                     steps == 4 ? span<const Weights>(table<4>()) : span<const Weights>(table<64>()))) {
            ++fallback;
            return;
        }
        ++calls;
        segments += count - 1;
        samples += u64(count - 1) * steps;
        if (compare) {
            verifySp = r[13];
            path = r[5];
            start = first;
        } else {
            for (u32 i = 1; i < count; ++i)
                memcpy(data + 60 * i + 12, &lengths[i - 1], 4);
            memcpy(object + 12, &lengths.back(), 4);
            r[15] = base + leave;
        }
    }
    void report() const {
        check(!verifySp && (!compare || verified == segments), "unverified spline lengths");
        printf("splines paths=%llu segments=%llu samples=%llu checked=%llu fallback=%llu peak=%llu\n", calls,
               segments, samples, verified, fallback, peak);
    }
};
