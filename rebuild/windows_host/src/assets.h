#pragma once
#include "asset_catalog.h"

// This store is limited to disposable resource files. Virtual path names
// remain keys in a single pack, never paths passed to the PC filesystem.
struct AssetStore {
    static constexpr u32 version = 0x31435153, maxFiles = 65536;
    static constexpr size_t cap = 1536ull << 20, maxFile = 32ull << 20;
    static bool asset(const string& name) {
        if (name == "revisions2.xml") return true;
        if (name.size() < 6 || name.size() > 320 || name[2] != '/' ||
            !isxdigit(static_cast<unsigned char>(name[0])) ||
            !isxdigit(static_cast<unsigned char>(name[1])) || name.find("..") != string::npos ||
            name.find("//") != string::npos || any_of(name.begin(), name.end(), [](unsigned char ch) {
                return ch < 32 || ch == '\\' || ch == ':';
            }))
            return false;
        return name.ends_with(".sqi") || name.ends_with(".sqi2") || name.ends_with(".nqm") ||
               name.ends_with(".sqf") || name.ends_with(".plist");
    }
    static void insert(VirtualFiles& v, const string& root, const string& name,
                       shared_ptr<VirtualFiles::Data> data) {
        const string path = root + "/" + name;
        for (auto i = path.rfind('/'); i > root.size(); i = path.rfind('/', i - 1))
            v.directories.insert(path.substr(0, i));
        v.content.emplace(path, move(data));
    }
    static void restore(VirtualFiles& v, const string& root) {
        ifstream in("textures.in", ios::binary);
        if (!in) return;
        auto read = [&]() {
            u32 n = 0;
            check(bool(in.read(reinterpret_cast<char*>(&n), 4)), "short texture cache");
            return n;
        };
        check(read() == version, "texture cache version");
        AssetCatalog catalog;
        u64 total = 0;
        u32 count = 0;
        for (;;) {
            auto n = read();
            if (!n) break;
            check(n <= 320 && ++count <= maxFiles, "texture entry count");
            string key(n, '\0');
            check(bool(in.read(key.data(), n)) && asset(key), "texture entry name");
            auto len = read();
            check(len > 0 && len <= maxFile && (total += len) <= cap, "texture cache size");
            auto data = make_shared<VirtualFiles::Data>(len);
            check(bool(in.read(reinterpret_cast<char*>(data->data()), len)), "texture data");
            catalog.add(move(key), data);
        }
        auto plan = move(catalog).select(cap, maxFiles, maxFile);
        if (plan.files.empty()) {
            puts("texture cache ignored: missing or unsupported revisions2.xml");
            return;
        }
        if (plan.missing || plan.files.size() != count) {
            v.assetsDirty = true;
            printf("texture cache repaired missing=%zu discarded=%zu\n", plan.missing,
                   count - plan.files.size());
        }
        printf("texture cache restored=%zu bytes=%zu\n", plan.files.size(), plan.bytes);
        for (auto& file : plan.files) insert(v, root, file.key, move(file.data));
    }
    static void save(const VirtualFiles& v, const string& root, bool metrics) {
        if (!v.assetsDirty) {
            puts("texture cache unchanged");
            return;
        }
        const auto prefix = root + "/";
        map<string, pair<u32, u64>> groups;
        AssetCatalog catalog;
        for (auto& [path, file] : v.content) {
            if (!path.starts_with(prefix) || file->empty()) continue;
            auto key = path.substr(prefix.size());
            if (metrics) {
                auto ext = key.rfind('.');
                auto& item = groups[ext == string::npos ? "-" : key.substr(ext)];
                ++item.first;
                item.second += file->size();
            }
            if (!asset(key)) continue;
            auto pos = v.accessed.find(path);
            catalog.add(move(key), file, pos == v.accessed.end() ? 0 : pos->second);
        }
        const auto plan = move(catalog).select(cap, maxFiles, maxFile);
        if (plan.files.empty()) {
            puts("texture cache not saved: missing or unsupported revisions2.xml");
            return;
        }
        ofstream out("textures.new", ios::binary);
        if (!out) {
            puts("texture cache unavailable");
            return;
        }
        auto write = [&](u32 n) { out.write(reinterpret_cast<const char*>(&n), 4); };
        write(version);
        for (const auto& [key, file] : plan.files) {
            write(u32(key.size()));
            out.write(key.data(), key.size());
            write(u32(file->size()));
            out.write(reinterpret_cast<const char*>(file->data()), file->size());
        }
        write(0);
        out.close();
        if (metrics)
            for (auto& [k, vv] : groups)
                printf("asset %.28s count=%u bytes=%llu\n", k.c_str(), vv.first, vv.second);
        printf("texture cache entries=%zu bytes=%zu missing=%zu evicted=%zu\n", plan.files.size(), plan.bytes,
               plan.missing, plan.evicted);
        if (!out.good() || !MoveFileExW(L"textures.new", L"textures.out", MOVEFILE_WRITE_THROUGH))
            fprintf(stderr, "cannot publish texture pack %lu\n", GetLastError());
    }
};
