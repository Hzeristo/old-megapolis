#include "megapolis/native_contract.h"
#include "megapolis/static_loader.h"

#include <cassert>
#include <string>

int main() {
    const auto revision = megapolis::reconstruction::parse_revision_xml(
        "<revision_info revision=\"108\" min_revision=\"0\"/>"
    );
    assert(revision.valid);
    assert(revision.revision == 108);
    assert(revision.minimum_revision == 0);
    assert(std::string(megapolis::native_contract::reconstruction_version()).find("reconstruction/") != std::string::npos);
    return 0;
}

