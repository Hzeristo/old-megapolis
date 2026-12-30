#pragma once
#define _CRT_RAND_S
// Win64 A32 host. Guest addresses never alias native pointers.
#include <dynarmic/interface/A32/a32.h>
#include <dynarmic/interface/exclusive_monitor.h>
#include <algorithm>
#include <bit>
#include <chrono>
#include <thread>
#include <cmath>
#include <deque>
#include <limits>
#include <set>
#include <unordered_map>
#include <variant>
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <array>
#include <map>
#include <span>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>
#include <fcntl.h>
#include <io.h>

namespace A32 = Dynarmic::A32;
using HR = Dynarmic::HaltReason;
using namespace std;
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
constexpr u32 CODE = 0x10000, RET = CODE + 0xc1, DATA = 0x30001000, TOP = 0x70010000;
constexpr u32 RX = 5, RW = 6;
constexpr u32 VM = 0x61000000, JNIGATE = 0x61001000, GUEST_ERRNO = 0x61002000;
inline void check(bool pass, const char* why) {
    if (!pass) throw runtime_error(why);
}
inline void check(bool pass, const string& why) {
    if (!pass) throw runtime_error(why);
}
inline string hex32(u32 val) {
    char str[11];
    snprintf(str, sizeof str, "0x%08x", val);
    return str;
}

struct UserClose {};
struct Region {
    u32 base, flags;
    vector<u8> owned;
    span<u8> bytes;
};

constexpr u32 GATE = 0x63001000;
#include "heap.h"
struct Bus final : A32::UserCallbacks, Heap {
    Bus() = default;
    struct CallbackView {};
    explicit Bus(CallbackView) : Heap(true) {}
    u32 envBase = 0x63000000, envReads{}, tableReads{};
    array<u32, 233> fetched{};
    A32::Jit* cpu{};
    vector<Region> regions;
    u64 ticks{};
    u64 slice = UINT64_MAX;
    u32 svc{}, address{}, attempts{}, stores{}, errors{};
    const char* fault{};
    bool invalidCallback{};
    u32 vmReads{};

    void map(u32 at, u32 flags, vector<u8> bytes) {
        const u64 end = u64(at) + bytes.size();
        check(at >= 4096 && end <= 0x100000000ULL && !bytes.empty(), "invalid mapping");
        for (const auto& r : regions)
            check(end <= r.base || at >= r.base + r.bytes.size(), "overlapping mapping");
        check(end <= BASE || at >= LIMIT, "mapping overlaps heap arena");
        span<u8> memory = bytes;
        const u64 lo = (u64(at) + 4095) & ~4095ull, hi = end & ~4095ull;
        const bool whole = lo == at && hi == end;
        if (direct && hi > lo && (flags == RX || (flags == RW && whole))) {
            // Guest executable pages are data to Dynarmic. Only publish
            // complete pages. A partial RX edge can still use the canonical
            // ELF bytes, while writable mappings always have a single owner.
            auto mapped = direct + lo;
            check(VirtualAlloc(mapped, hi - lo, MEM_COMMIT, PAGE_READWRITE) == mapped, "guest page commit");
            memcpy(mapped, bytes.data() + (lo - at), hi - lo);
            if (flags == RX) {
                DWORD old{};
                check(VirtualProtect(mapped, hi - lo, PAGE_READONLY, &old) != 0, "guest RX protection");
            }
            if (whole) {
                memory = {mapped, size_t(hi - lo)};
                bytes = vector<u8>{};
            }
        }
        if (flags == RW) {
            for (u64 p = (u64(at) + 4095) & ~4095ull; p + 4096 <= end; p += 4096)
                (*pages)[p >> 12] = memory.data() + (p - at);
        }
        regions.push_back({at, flags, move(bytes), memory});
    }
    u8* require(u32 a, size_t size, u32 perm) {
        auto* ptr = locate(a, size, perm);
        if (!ptr) {
            abortAt("range", a);
            throw runtime_error("invalid guest range " + hex32(a) + " size=" + to_string(size));
        }
        return ptr;
    }
    pair<const u8*, size_t> spanAt(u32 addr) {
        if (addr >= BASE && addr < LIMIT) {
            if (auto n = remaining(addr)) return {arena + (addr - BASE), n};
        } else {
            for (auto& r : regions) {
                size_t off = addr - r.base;
                if (off < r.bytes.size() && (r.flags & 4)) return {r.bytes.data() + off, r.bytes.size() - off};
            }
        }
        throw runtime_error("invalid string address " + hex32(addr));
    }
    string_view view(u32 addr, size_t limit = 1 << 24) {
        auto [p, n] = spanAt(addr);
        auto end = static_cast<const u8*>(memchr(p, 0, min(n, limit)));
        if (!end) throw runtime_error("unterminated string at " + hex32(addr));
        return {reinterpret_cast<const char*>(p), size_t(end - p)};
    }
    string cstr(u32 addr, u32 limit = 1 << 20) { return string(view(addr, limit)); }
    u32 compare(u32 a, u32 b, u32 n, bool insensitive) {
        if (!n) return 0;
        auto [s, sn] = spanAt(a);
        auto [t, tn] = spanAt(b);
        const auto size = min({sn, tn, size_t(n)});
        for (size_t i = 0; i < size; i++) {
            auto l = s[i], r = t[i];
            if (l != r) {
                if (!insensitive) return u32(l) - r;
                auto delta = tolower(l) - tolower(r);
                if (delta) return u32(delta);
            }
            if (!l) return 0;
        }
        check(size == n, "unterminated comparison");
        return 0;
    }
    u32 copy(const void* ptr, u32 size) {
        const auto out = allocate(size);
        if (size) memcpy(require(out, size, 2), ptr, size);
        return out;
    }
    u32 text(const string& s) { return copy(s.c_str(), u32(s.size() + 1)); }
    u8* locate(u32 addr, size_t n, u32 perm) {
        if (addr >= BASE && addr < LIMIT) return (perm & 1) ? nullptr : locateLive(addr, n);
        for (auto& r : regions) {
            if (addr >= r.base && u64(addr) + n <= r.base + r.bytes.size() && (r.flags & perm) == perm)
                return r.bytes.data() + (addr - r.base);
        }
        return nullptr;
    }
    void abortAt(const char* msg, u32 addr) {
        if (!fault) {
            fault = msg;
            address = addr;
        }
        if (cpu && cpu->IsExecuting()) cpu->HaltExecution(HR::MemoryAbort);
    }
    template <class T> T load(u32 a) {
        if (u64(a) + sizeof(T) > VM && a < VM + 4096) ++vmReads;
        if (a == envBase) ++envReads;
        const u32 ft = envBase + 0x100;
        if (a >= ft && a < ft + 4 * fetched.size()) {
            ++fetched[(a - ft) / 4];
            ++tableReads;
        }
        T v{};
        if (auto p = locate(a, sizeof(T), 4))
            memcpy(&v, p, sizeof v);
        else
            abortAt("read", a);
        return v;
    }
    template <class T> void store(u32 a, T v) {
        if (auto p = locate(a, sizeof(T), 2))
            memcpy(p, &v, sizeof v);
        else
            abortAt("write", a);
    }
    // Preserve write checks for RX pages, but let Dynarmic fold immutable literals.
    // Eight bytes cover the largest load the A32 constant-read pass can replace.
    bool IsReadOnlyMemory(u32 addr) override { return locate(addr, 8, RX) != nullptr; }
    std::map<u32, u32> fetchOverrides;
    void thumbTrap(u32 pc, u8 svcNumber) {
        check(!(pc & 1) && svcNumber, "invalid Thumb trap");
        const auto at = pc & ~3u;
        const auto shift = (pc & 2) * 8;
        const auto original = load<u32>(at);
        const auto word = (original & ~(0xffffu << shift)) | ((0xdf00u + svcNumber) << shift);
        check(!fault && locate(at, 4, RX) && fetchOverrides.emplace(at, word).second, "overlapping Thumb trap");
        // Runtime options arrive after .init_array and JNI_OnLoad. Common
        // C++ helpers can already have translated blocks covering this word.
        if (cpu) {
            check(!cpu->IsExecuting(), "install during JIT execution");
            cpu->InvalidateCacheRange(at, 4);
        }
    }
    optional<u32> MemoryReadCode(u32 a) override {
        if (auto it = fetchOverrides.find(a); it != fetchOverrides.end()) return it->second;
        if (auto p = locate(a, 4, 1)) {
            u32 v;
            memcpy(&v, p, 4);
            return v;
        }
        return nullopt;
    }
    // Dynarmic holds the shared exclusive monitor during this callback.
    template <class T> bool exclusive(u32 a, T v, T expected) {
        ++attempts;
        auto ptr = locate(a, sizeof(T), RW);
        if (!ptr) {
            abortAt("write", a);
            return false;
        }
        T current;
        memcpy(&current, ptr, sizeof(T));
        if (current != expected || fault) return false;
        memcpy(ptr, &v, sizeof(T));
        ++stores;
        return true;
    }
#define ACCESS(width)                                                                                          \
    u##width MemoryRead##width(u32 a) override { return load<u##width>(a); }                                   \
    void MemoryWrite##width(u32 a, u##width v) override { store(a, v); }                                       \
    bool MemoryWriteExclusive##width(u32 a, u##width v, u##width old) override { return exclusive(a, v, old); }
    ACCESS(8)
    ACCESS(16)
    ACCESS(32)
    ACCESS(64)
#undef ACCESS
    void CallSVC(u32 n) override {
        if (svc || !cpu->IsExecuting()) invalidCallback = true;
        svc = n;
        cpu->HaltExecution(HR::UserDefined1);
    }
    void InterpreterFallback(u32 pc, size_t) override { abortAt("interpreter fallback", pc); }
    void ExceptionRaised(u32 pc, A32::Exception e) override {
        errors = u32(e);
        abortAt("cpu exception", pc);
    }
    void AddTicks(u64 n) override { ticks -= min(ticks, n); }
    u64 GetTicksRemaining() override { return min(ticks, slice); }
};

// A failed speculative read returns control to the original ARM instructions
// without latching a data fault or accepting a wrapped address.
struct GuestFields {
    static u32 word(const u8* p) {
        u32 result;
        memcpy(&result, p, 4);
        return result;
    }
    static const u8* at(Bus& bus, u32 p, u32 offset, u32 size) {
        if (!p || u64(p) + offset + size > (1ull << 32)) return nullptr;
        return bus.locate(p + offset, size, 4);
    }
};
