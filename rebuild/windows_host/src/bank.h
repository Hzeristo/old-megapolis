#pragma once
#include <deque>
#include <set>
#include <string>
#include <variant>

// Match the offline PaymentSystemGP_R3 adapter. Keep values, never JNI local
// handles, while waiting for the next foreground dispatch boundary.
struct OfflineBank {
    using Prices = std::set<std::string>;
    struct Purchase {
        std::string product, transaction;
    };
    std::deque<std::variant<Prices, Purchase>> pending;
    unsigned sequence{};
    bool queryPrices(const std::string& request);
    bool purchase(const std::string& product);
};
