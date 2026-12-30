#pragma once
#include <dxgi1_4.h>
#include "decode.h"
#pragma comment(lib, "dxgi.lib")

// Query the WDDM budget of ANGLE's actual adapter, never the first adapter by assumption.
class VideoMemory {
    Microsoft::WRL::ComPtr<IDXGIAdapter3> adapter;

public:
    u64 dedicated{}, budget{}, usage{};
    static constexpr u64 MiB = 1024ull * 1024;
    // A driver can expand ETC and 16-bit textures. Leave room for the swap
    // chain, UI surfaces and other processes, and stay below signed 32-bit.
    u64 suggestedMiB() const {
        const u64 vram = min(budget, dedicated) / MiB;
        if (vram <= 2048 || usage / MiB + 1024 >= vram) return 512;
        return clamp<u64>((vram - 1024) / 3 / 128 * 128, 512, 1792);
    }
    void sample() {
        DXGI_QUERY_VIDEO_MEMORY_INFO memory{};
        if (adapter && SUCCEEDED(adapter->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &memory))) {
            budget = memory.Budget;
            usage = memory.CurrentUsage;
        }
    }
    void attach(const char* renderer) {
        using Microsoft::WRL::ComPtr;
        ComPtr<IDXGIFactory1> factory;
        if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) return;
        for (UINT i = 0;; i++) {
            ComPtr<IDXGIAdapter1> candidate;
            if (FAILED(factory->EnumAdapters1(i, &candidate))) break;
            DXGI_ADAPTER_DESC1 desc{};
            if (FAILED(candidate->GetDesc1(&desc)) || (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)) continue;
            char name[512]{};
            if (!WideCharToMultiByte(CP_UTF8, 0, desc.Description, -1, name, sizeof name, nullptr, nullptr) ||
                !*name || !strstr(renderer, name))
                continue;
            if (FAILED(candidate.As(&adapter))) continue;
            dedicated = desc.DedicatedVideoMemory;
            sample();
            printf("adapter %s dedicated=%llu budget=%llu process_local=%llu\n", name, dedicated, budget,
                   usage);
            return;
        }
    }
};

// Bind the framework only for the duration of onResume. The original method
// runs unchanged. After it returns the texture manager owns a 64-bit budget.
struct TextureBudget {
    static constexpr u32 SLOT = 0x02c38218 + 40 * 4, QUERY = 0x01cf35ed, GATE = 0x60001100;
    u32 framework = 0, address = 0;
    u64 applied = 512;
    void observe(Bus& bus, u32 base) {
        static constexpr u8 resume[] = {0xe0, 0x69, 0x4a, 0x46, 0x00, 0x23, 0x00,
                                        0xf5, 0xcc, 0x70, 0x4f, 0xf1, 0x4b, 0xf9};
        static constexpr u8 setter[] = {0xc0, 0xe9, 0x14, 0x23, 0x70, 0x47};
        check(bus.load<u32>(base + SLOT) == base + QUERY &&
                  !memcmp(bus.require(base + 0x01cf4d92, sizeof resume, 4), resume, sizeof resume) &&
                  !memcmp(bus.require(base + 0x01e44036, sizeof setter, 4), setter, sizeof setter),
              "4.07 texture budget contract");
        bus.map(GATE, RX, {11, 0xdf, 0x00, 0xde});
        bus.store(base + SLOT, GATE + 1);
    }
    void restore(Bus& bus, u32 base, const VideoMemory& video) {
        bus.store(base + SLOT, base + QUERY);
        if (!framework) {
            puts("texture budget: onResume did not request a limit");
            return;
        }
        auto resource = bus.load<u32>(framework + 28);
        address = resource + 408 + 80;
        check(bus.locate(address, 8, RW) && bus.load<u64>(address) == 512 * VideoMemory::MiB,
              "unexpected guest VRAM budget");
        set(bus, video.suggestedMiB());
    }
    void set(Bus& bus, u64 target) {
        if (target == applied) return;
        check(target >= 512 && target <= 1792 && bus.load<u64>(address) == applied * VideoMemory::MiB,
              "budget owner changed");
        bus.store(address, target * VideoMemory::MiB);
        printf("texture budget %llu -> %llu MiB\n", applied, target);
        applied = target;
    }
    void sample(Bus& bus, VideoMemory& video) {
        video.sample();
        if (!address || !video.budget) return;
        const auto freeMiB = (video.budget - min(video.budget, video.usage)) / VideoMemory::MiB;
        if (freeMiB < 640)
            set(bus, max<u64>(512, applied - 256));
        else if (freeMiB > 1536)
            set(bus, min(applied + 128, video.suggestedMiB()));
    }
};

// 0013 binds all four queue decisions to the same cap. Adjust the
// immediate values in the JIT fetch view only, never in the supplied APK.
inline void setDownloadWindow(Bus& bus, u32 base, u32 limit) {
    check(limit == 32 || limit == 48 || limit == 96, "invalid texture request count");
    auto replaceImmediate = [&](u32 at, u32 delta, u32 expected, u32 length) {
        auto where = base + at;
        auto op = length == 2 ? u32(bus.load<u16>(where)) : bus.load<u32>(where);
        check(op == expected, "unexpected 0013 downloader instruction");
        auto word = (where + delta) & ~3u;
        auto shift = ((where + delta) & 3) * 8;
        auto value = bus.load<u32>(word);
        bus.fetchOverrides.emplace(word, (value & ~(255u << shift)) | (limit << shift));
    };
    replaceImmediate(0x01e43202, 0, 0x2910, 2);
    for (u32 at : {0x01e43228u, 0x01e43232u, 0x01e43238u})
        replaceImmediate(at, 2, 0x0910f04f, 4);
    printf("texture request window %u\n", limit);
}

// The 4.07 SQ image allocator initializes a new GL_TEXTURE_2D with
// GL_LINEAR and defines only level zero. Its later writes are subimages.
// ETC and other clients retain their own level chains and allocation paths.
struct ImageStorage {
    u32 candidate{};
    u64 allocated{}, packed{}, original{}, savedLevels{};
    void parameter(u32 id, u32 caller, u32 name, u32 value) {
        if (name == GL_TEXTURE_MIN_FILTER) candidate = (caller == 0x1f242ae && value == GL_LINEAR) ? id : 0;
    }
    static GLenum format(GLenum color, GLenum type) {
        if (type == GL_UNSIGNED_BYTE && color == GL_RGBA) return 0x8058; // RGBA8
        if (type == GL_UNSIGNED_BYTE && color == GL_RGB) return 0x8051;  // RGB8
        if (type == GL_UNSIGNED_SHORT_4_4_4_4 && color == GL_RGBA) return GL_RGBA4;
        if (type == GL_UNSIGNED_SHORT_5_6_5 && color == GL_RGB) return GL_RGB565;
        return 0;
    }
    bool define(Angle& gl, u32 id, u32 caller, GLenum target, u32 level, u32 internal, u32 w, u32 h, u32 border,
                GLenum color, GLenum type, const void* pixels) {
        auto initialized = exchange(candidate, 0u);
        auto sized = format(color, type);
        if (!gl.storage2D || !id || id != initialized || caller != 0x1f96142 || target != GL_TEXTURE_2D ||
            internal != color || level || border || !w || !h || !sized) {
            ++original;
            return false;
        }
        gl.storage2D(target, 1, sized, w, h);
        if (pixels) GLES(glTexSubImage2D)(target, 0, 0, 0, w, h, color, type, pixels);
        ++allocated;
        if (type != GL_UNSIGNED_BYTE) ++packed;
        savedLevels += bit_width(max(w, h)) - 1;
        return true;
    }
};

struct TextureStats {
    ImageStorage images;
    VideoMemory video;
    using Clock = chrono::steady_clock;
    ofstream trace;
    u64 decoded{}, decodeUs{}, uploaded{}, uploadUs{}, retired{};
    u32 unit = 0;
    array<u32, 32> bindings{};
    map<u32, u64> storage;
    u64 textureBytes = 0, peakBytes = 0;
    void open() {
        trace.open("frames.csv");
        check(trace.good(), "frame metrics");
        trace << "unix_us,frame,frame_us,draws,uploads,upload_bytes,upload_us,decoded,decode_us,deleted,"
                 "texture_bytes,gpu_local,budget\n";
    }
    void frame(u64 frame, Clock::time_point start, u64 draws, u64 uploads) {
        trace << utcMicros() << ',' << frame << ','
              << chrono::duration_cast<chrono::microseconds>(Clock::now() - start).count() << ',' << draws
              << ',' << uploads << ',' << uploaded << ',' << uploadUs << ',' << decoded << ',' << decodeUs
              << ',' << retired << ',' << textureBytes << ',' << video.usage << ',' << video.budget << '\n';
        if (frame % 30 == 0) trace.flush();
    }
    void remove(u32 texture) {
        auto it = storage.find(texture);
        if (it != storage.end()) {
            textureBytes -= it->second;
            storage.erase(it);
            ++retired;
        }
        for (auto& b : bindings)
            if (b == texture) b = 0;
    }
    void upload(Clock::time_point start, u64 bytes, bool allocation, u32 level) {
        uploadUs += chrono::duration_cast<chrono::microseconds>(Clock::now() - start).count();
        uploaded += bytes;
        if (!allocation || !bindings.at(unit)) return;
        auto& size = storage[bindings.at(unit)];
        if (!level) {
            textureBytes -= size;
            size = 0;
        }
        size += bytes;
        textureBytes += bytes;
        peakBytes = max(peakBytes, textureBytes);
    }
};

struct PngBridge {
    struct Job {
        const u8* input{};
        u8* output{};
        u8* position{};
        u32 size{}, width{}, height{}, pitch{}, start{}, minimum{};
        bool run(u32& end) const {
            size_t used{};
            if (!decodePng(input, size, width, height, pitch, output, &used) || used > size ||
                used + start < minimum)
                return false;
            end = start + u32(used);
            if (position) memcpy(position, &end, sizeof end);
            return true;
        }
    };
    static constexpr u32 GATES = 0x60001000;
    struct Source {
        u32 object{}, handle{}, pos{};
    };
    struct Call {
        u32 lr{}, width{}, height{}, pitch{}, start{}, stream{};
        TextureStats::Clock::time_point entry;
        u32 expectedOffset{};
        vector<u8> expected;
    };
    map<u32, Source> inputs;
    map<u32, Call> active;
    u64 native{}, verified{}, fallback{}, hostUs{}, diverged{};
    bool prepare(Bus&, Call&, const Source&, u32 rows, bool compare, Job&);
    void install(Bus& bus, u32 base) {
        check(bus.load<u32>(base + 0x2d591d0) == base + 0x1fa15b9 &&
                  bus.load<u32>(base + 0x2d5920c) == base + 0x1fa0ff9,
              "4.07 PNG linkage");
        bus.map(GATES, RX, {8, 0xdf, 0x70, 0x47, 9, 0xdf, 0x70, 0x47, 10, 0xdf, 0x70, 0x47});
        bus.store(base + 0x2d591d0, GATES + 1);
        bus.store(base + 0x2d5920c, GATES + 5);
    }
};
