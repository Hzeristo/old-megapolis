#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace megapolis::reconstruction {

struct RevisionInfo {
    int revision = 0;
    int minimum_revision = 0;
    bool valid = false;
};

enum class FileCheckResult {
    present,
    missing,
    size_mismatch,
};

struct StaticObjectEntry {
    std::string relative_path;
    std::uint64_t expected_size = 0;
};

// Small, deterministic replacement for the recovered revision/static-object
// boundary. It deliberately verifies existence and size only; the original
// CRC/named-storage semantics are still an independent recovery target.
RevisionInfo parse_revision_xml(const std::string& xml) noexcept;

class StaticObjectStore {
public:
    explicit StaticObjectStore(std::string root_directory);

    void add_entry(StaticObjectEntry entry);
    FileCheckResult check(const StaticObjectEntry& entry) const noexcept;
    bool all_present() const noexcept;
    const std::vector<StaticObjectEntry>& entries() const noexcept;

private:
    std::string root_directory_;
    std::vector<StaticObjectEntry> entries_;
};

}  // namespace megapolis::reconstruction

