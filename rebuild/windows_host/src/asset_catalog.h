#pragma once
#include "state.h"

// The 4.07 revision entry, not an individual path, is the eviction unit.
// The client trusts revision_hi even when only a thumbnail survived.
class AssetCatalog {
    using Data = VirtualFiles::Data;
    struct File {
        string key;
        shared_ptr<Data> data;
    };
    struct Group {
        vector<File> files;
        size_t bytes{};
        u64 recent{};
        bool high{}, low{}, invalid{};
        string_view revision;
    };
    map<string, Group, less<>> groups;
    shared_ptr<Data> index;

    // Read just the records emitted by the pinned 4.07 cache writer. Preserve
    // all kept bytes verbatim. Unknown layouts cause a cold cache miss.
    static bool revision(string_view& s, string_view prefix, bool& present) {
        if (!s.starts_with(prefix)) return false;
        s.remove_prefix(prefix.size());
        const auto end = s.find('\'');
        if (!end || end == s.npos || s.substr(0, end).find_first_not_of("0123456789") != s.npos) return false;
        present = s.substr(0, end).find_first_not_of('0') != s.npos;
        s.remove_prefix(end + 1);
        return true;
    }

public:
    struct Selection {
        vector<File> files;
        size_t bytes{}, missing{}, evicted{};
    };

    void add(string key, const shared_ptr<Data>& data, u64 recent = 0) {
        if (key == "revisions2.xml") {
            index = data;
            return;
        }
        const auto dot = key.rfind('.');
        if (dot == string::npos || dot <= 3 || !data || data->empty()) return;
        string_view name(key.data() + 3, dot - 3); // discard the two-digit cache bucket
        const auto ext = string_view(key).substr(dot + 1);
        if (name.starts_with("subdivs/")) name.remove_prefix(8);
        auto& g = groups[string(name)];
        if (!g.files.empty()) {
            // An image in another cache bucket cannot satisfy this path.
            const auto& prior = g.files.front().key;
            if (prior.rfind('.') != dot || prior.compare(0, dot, key, 0, dot) != 0) g.invalid = true;
        }
        if (ext == "sqi" || ext == "sqi2") {
            const bool low = ext == "sqi2";
            if (data->size() < 14 || memcmp(data->data(), "SQimZ", 5) || bool((*data)[5] & 0x40) != low)
                g.invalid = true;
            if (low)
                g.low = true;
            else
                g.high = true;
        } else if (ext == "nqm" || ext == "sqf") {
            g.high = true;
        }
        g.recent = max(g.recent, recent);
        g.bytes += data->size();
        g.files.push_back({move(key), data});
    }

    Selection select(size_t cap, size_t countLimit, size_t fileLimit) && {
        if (!index || index->empty() || !countLimit) return {};
        constexpr string_view close = "</cache>", endEntry = "</entry>";
        string_view xml(reinterpret_cast<const char*>(index->data()), index->size());
        const auto root = xml.find("<cache ");
        const auto start = xml.find('>', root);
        if (start == xml.npos || !xml.ends_with(close) || start + 1 + close.size() > xml.size()) return {};
        const auto header = xml.substr(0, start + 1);
        xml.remove_prefix(header.size());
        xml.remove_suffix(close.size());
        Selection out;
        vector<Group*> candidates;
        while (!xml.empty()) {
            const auto record = xml;
            bool high, low;
            if (!revision(xml, "<entry revision_hi='", high) || !revision(xml, " revision_low='", low) ||
                !xml.starts_with(" >"))
                return {};
            xml.remove_prefix(2);
            const auto end = xml.find(endEntry);
            if (end == xml.npos) return {};
            const auto it = groups.find(xml.substr(0, end));
            xml.remove_prefix(end + endEntry.size());
            if (it == groups.end() || it->second.invalid || !high || !it->second.high ||
                it->second.low != low) {
                ++out.missing;
                continue;
            }
            auto& g = it->second;
            if (!g.revision.empty()) return {};
            g.revision = record.substr(0, record.size() - xml.size());
            candidates.push_back(&g);
        }
        stable_sort(candidates.begin(), candidates.end(),
                    [](auto a, auto b) { return a->recent > b->recent; });
        auto manifest = make_shared<Data>(header.begin(), header.end());
        out.bytes = header.size() + close.size();
        if (out.bytes > min(cap, fileLimit)) return {};
        out.files.push_back({"revisions2.xml", manifest});
        for (auto* g : candidates) {
            const auto row = g->revision;
            const size_t cost = row.size() + g->bytes;
            if (out.bytes + cost > cap || out.files.size() + g->files.size() > countLimit ||
                manifest->size() + row.size() + close.size() > fileLimit ||
                any_of(g->files.begin(), g->files.end(),
                       [&](auto& f) { return f.data->size() > fileLimit; })) {
                ++out.evicted;
                continue;
            }
            out.bytes += cost;
            manifest->insert(manifest->end(), row.begin(), row.end());
            for (auto& file : g->files) out.files.push_back(move(file));
        }
        manifest->insert(manifest->end(), close.begin(), close.end());
        return out;
    }
};
