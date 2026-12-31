#pragma once
#include "bus.h"
#include "decode.h"

// Observe the same list heads the local proxy checks before selecting its
// next submission. Never write a request, force a commit or change an ack.
struct PendingCommands : GuestFields {
    static constexpr u32 capture = 0x1cb0a78;
    u32 proxy{};
    u64 visits{};
    int quiet{};
    bool drained(int mask, int64_t elapsedMs) {
        quiet = mask == 0 ? quiet + 1 : 0;
        return elapsedMs >= 1500 && (quiet >= 3 || (mask < 0 && !visits));
    }
    void install(Bus& b, u32 base) {
        check(guestBytesMatch(b.require(base + 0x1cb0a6c, 298, RX), 298, 0x54521700) &&
                  guestBytesMatch(b.require(base + 0x1cb36ec, 186, RX), 186, 0xab8f10e2),
              "unknown local request queues");
        b.thumbTrap(base + capture, 46);
    }
    int outstanding(Bus& b, u32 base) const {
        auto p = at(b, proxy, 0, 108);
        if (!p) return -1;
        const auto vt = word(p);
        if (vt != base + 0x2c40630 && vt != base + 0x2d217f4) return -1;
        int mask = 0;
        for (auto offset : {72u, 88u, 100u}) {
            mask <<= 1;
            auto head = proxy + offset;
            auto next = word(p + offset);
            if (!next || (next != head && !at(b, next, 0, 4))) return -1;
            if (next != head) mask |= 1;
        }
        return mask;
    }
};

enum class RefreshMode : u32 { Guest, Native, Compare };
enum class PrerequisiteMode : u32 { Guest, Serial, Native, Compare };
struct Options {
    PrerequisiteMode prerequisites = PrerequisiteMode::Guest;
    RefreshMode spatialIndex = RefreshMode::Guest;
    RefreshMode cityTotals = RefreshMode::Guest, questCounts = RefreshMode::Guest;
    bool incremental() const { return cityTotals != RefreshMode::Guest || questCounts != RefreshMode::Guest; }
    map<string, u32> exports;
    string goal, language = "zh";
    u32 width = 2560, height = 1440, dpi = 480, frames = 1;
    string apk = "/data/app/com.socialquantum.acity/base.apk";
    string doc = "/sdcard/Android/data/com.socialquantum.acity";
    string cache = doc + "/cache";
    bool verbose = false, window = false, visible = false, fullscreen = false, ta = false;
    u32 fps = 60, downloadWindow = 16;
    bool parallel = false, metrics = false, fastPng = false, verifyPng = false, autoBudget = false,
         assetCache = false, persistent = false, player = false, pixels = false, fastLz4 = false,
         fastQuests = false, verifyQuests = false, singleLevel = false, sprites = false, verifySprites = false,
         fastCity = false, verifyCity = false, fastStrings = false, verifyStrings = false;
    bool upstream = false;
    bool fastDeflate = false, verifyDeflate = false;
    double uiScale = 1.;
    double scale(double w, double h) const { return uiScale * min(w / 960., h / 640.) * 0.8343750000000001; }
};

struct VirtualFiles {
    using Data = vector<u8>;
    struct File {
        string path;
        shared_ptr<Data> data;
        size_t pos = 0;
        bool writable = false, append = false, eof = false;
    };
    map<string, shared_ptr<Data>> content;
    map<string, u64> accessed;
    u64 clock = 0;
    bool assetsDirty = false;
    map<u32, File> fds;
    struct Dir {
        vector<pair<string, u8>> names;
        size_t pos = 0;
        u32 entry = 0;
    };
    map<u32, Dir> dirs;
    u32 newFd(const map<u32, SOCKET>& sockets) const {
        u32 id = 10;
        while (fds.contains(id) || dirs.contains(opaque(id)) || sockets.contains(id))
            ++id;
        check(id < 32768, "descriptor limit");
        return id;
    }
    static string normalize(const string& path) {
        string s;
        for (char ch : path) {
            if (ch == '/' && !s.empty() && s.back() == '/') continue;
            s += ch;
        }
        if (s.size() > 1 && s.back() == '/') s.pop_back();
        return s;
    }
    static u32 opaque(u32 fd) { return 0x64000000 + fd * 128; }
    static u32 descriptor(u32 ptr) {
        if (ptr >= 0x60430000 && ptr < 0x60430000 + 3 * 84) return (ptr - 0x60430000) / 84;
        return ptr >= 0x64000000 ? (ptr - 0x64000000) / 128 : ptr;
    }
    set<string> directories;
};

// JNI strings are sequences of UTF-16 code units. Modified UTF-8 encodes NUL
// with two bytes and supplementary characters as two three-byte sequences.
inline string modified(const u16string& text) {
    string out;
    for (u16 c : text) {
        if (c > 0 && c < 128)
            out += char(c);
        else {
            if (c < 2048)
                out += char(192 | (c >> 6));
            else {
                out += char(224 | (c >> 12));
                out += char(128 | ((c >> 6) & 63));
            }
            out += char(128 | (c & 63));
        }
    }
    return out;
}
inline u16string decodeModified(const string& s) {
    u16string result;
    for (size_t i = 0; i < s.size();) {
        const u8 lead = u8(s[i++]);
        if (lead < 128) {
            result.push_back(lead);
            continue;
        }
        check(lead >= 192 && lead < 240, "invalid MUTF8 lead");
        u32 cp = lead & (lead < 224 ? 31 : 15);
        for (int n = (lead < 224 ? 1 : 2); n; n--) {
            check(i < s.size() && (s[i] & 0xc0) == 0x80, "invalid MUTF8 sequence");
            cp = (cp << 6) | (s[i++] & 63);
        }
        result.push_back(char16_t(cp));
    }
    return result;
}
constexpr auto GAME = "com/socialquantum/acountry/GameMain";
constexpr auto PLATFORM = "com/socialquantum/acountry/PlatformUI";
constexpr auto IAP = "com/socialquantum/acountry/iap/InAppPurchase";
struct Object {
    string type;
    u16string text;
    vector<u8> bytes;
    vector<u32> elements;
    map<string, shared_ptr<Object>> dictionary;
    vector<shared_ptr<Object>> objects;
    span<u8> arrayBytes() {
        if (type == "[B") return bytes;
        check(type == "[I", "unsupported primitive array");
        return {reinterpret_cast<u8*>(elements.data()), elements.size() * sizeof(u32)};
    }
};
struct Member {
    string type, name, desc;
    bool stat;
};
struct Java {
    using Obj = shared_ptr<Object>;
    array<string, 233> slots;
    map<u32, Obj> refs;
    map<u32, Member> members;
    map<u32, pair<Obj, u32>> pins;
    map<string, Obj> classes, singletons;
    map<string, variant<u64, u16string>> prefs;
    map<string, u32> ids;
    set<string> declarations;
    u32 singleton(const string& type) {
        if (type == GAME) return ref(game);
        auto& o = singletons[type];
        if (!o) o = make_shared<Object>(Object{type});
        return ref(o);
    }
    map<string, u32> stats;
    Obj game = make_shared<Object>(Object{GAME});
    bool devServer = false, loggedIn = false;
    string userAgent;
    u32 next = 0x65000000;
    Obj get(u32 handle) const {
        if (!handle) return {};
        auto it = refs.find(handle);
        if (it == refs.end()) throw runtime_error("invalid JNI handle " + hex32(handle));
        return it->second;
    }
    Obj expect(u32 handle, const char* type) const {
        auto o = get(handle);
        check(o && o->type == type, string("expected ") + type + " at " + hex32(handle));
        return o;
    }
    u32 ref(Obj o, bool global = false) {
        if (!o) return 0;
        check(next < 0x65fffff0, "JNI handle limit");
        u32 id = (next += 4) | (global ? 2 : 1);
        refs[id] = move(o);
        return id;
    }
    u32 cls(const string& name) {
        auto& o = classes[name];
        if (!o) o = make_shared<Object>(Object{"java/lang/Class", decodeModified(name)});
        return ref(o);
    }
    u32 str(const u16string& s) { return ref(make_shared<Object>(Object{"java/lang/String", s})); }
    u32 str(const string& s) { return str(decodeModified(s)); }
    string stringAt(u32 h) const { return modified(expect(h, "java/lang/String")->text); }
    void clearLocals() {
        erase_if(refs, [](const auto& kv) { return (kv.first & 3) == 1; });
    }
};
