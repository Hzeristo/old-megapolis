#include "megapolis/static_loader.h"

#include "megapolis/native_contract.h"

#include <cstddef>
#include <cstdlib>
#include <fstream>
#include <limits>
#include <string_view>
#include <utility>

namespace {

bool read_integer_attribute(const std::string& xml, std::string_view name, int& value) noexcept {
    const std::string needle = std::string(name) + "=\"";
    const std::size_t begin = xml.find(needle);
    if (begin == std::string::npos) {
        return false;
    }
    const std::size_t value_begin = begin + needle.size();
    const std::size_t value_end = xml.find('"', value_begin);
    if (value_end == std::string::npos || value_end == value_begin) {
        return false;
    }
    const std::string number = xml.substr(value_begin, value_end - value_begin);
    char* end = nullptr;
    const long parsed = std::strtol(number.c_str(), &end, 10);
    if (end == number.c_str() || *end != '\0' || parsed < std::numeric_limits<int>::min() || parsed > std::numeric_limits<int>::max()) {
        return false;
    }
    value = static_cast<int>(parsed);
    return true;
}

std::string join_path(const std::string& root, const std::string& relative) {
    if (root.empty()) {
        return relative;
    }
    if (root.back() == '/' || root.back() == '\\') {
        return root + relative;
    }
    return root + "/" + relative;
}

}  // namespace

namespace megapolis::native_contract {

extern "C" const char* reconstruction_version() noexcept {
    return "megapolis-native-reconstruction/0.1";
}

}  // namespace megapolis::native_contract

namespace megapolis::reconstruction {

RevisionInfo parse_revision_xml(const std::string& xml) noexcept {
    RevisionInfo result;
    const bool has_revision = read_integer_attribute(xml, "revision", result.revision);
    const bool has_minimum = read_integer_attribute(xml, "min_revision", result.minimum_revision);
    result.valid = has_revision && (has_minimum || xml.find("<revision>") != std::string::npos);
    return result;
}

StaticObjectStore::StaticObjectStore(std::string root_directory)
    : root_directory_(std::move(root_directory)) {}

void StaticObjectStore::add_entry(StaticObjectEntry entry) {
    entries_.push_back(std::move(entry));
}

FileCheckResult StaticObjectStore::check(const StaticObjectEntry& entry) const noexcept {
    std::ifstream input(join_path(root_directory_, entry.relative_path), std::ios::binary | std::ios::ate);
    if (!input) {
        return FileCheckResult::missing;
    }
    const std::streampos end = input.tellg();
    if (end < 0 || static_cast<std::uint64_t>(end) != entry.expected_size) {
        return FileCheckResult::size_mismatch;
    }
    return FileCheckResult::present;
}

bool StaticObjectStore::all_present() const noexcept {
    for (const StaticObjectEntry& entry : entries_) {
        if (check(entry) != FileCheckResult::present) {
            return false;
        }
    }
    return true;
}

const std::vector<StaticObjectEntry>& StaticObjectStore::entries() const noexcept {
    return entries_;
}

}  // namespace megapolis::reconstruction

