#include "bank.h"
#define BOOST_ALL_NO_LIB
#include <boost/json/src.hpp>
#include <chrono>

namespace json = boost::json;

bool OfflineBank::queryPrices(const std::string& request) {
    boost::system::error_code error;
    const auto root = json::parse(request, error);
    if (error || !root.is_object()) return false;
    const auto list = root.as_object().if_contains("list");
    if (!list || !list->is_array()) return false;
    Prices products;
    for (const auto& item : list->as_array())
        if (item.is_string() && !item.as_string().empty())
            products.emplace(item.as_string().data(), item.as_string().size());
    if (products.empty()) return false;
    pending.emplace_back(std::move(products));
    return true;
}

bool OfflineBank::purchase(const std::string& product) {
    if (product.empty()) return false;
    using namespace std::chrono;
    const auto ms = duration_cast<milliseconds>(system_clock::now().time_since_epoch()).count();
    const auto order = "LOCAL." + std::to_string(ms) + "." + std::to_string(++sequence);
    const json::object data{{"orderId", order},
                            {"packageName", "com.socialquantum.acity"},
                            {"productId", product},
                            {"purchaseTime", ms},
                            {"purchaseState", 0},
                            {"purchaseToken", "local_token_" + order}};
    const json::object receipt{{"signedData", json::serialize(data)},
                               {"orderId", order},
                               {"signedData_signature", "local_offline_sig"}};
    pending.emplace_back(Purchase{product, json::serialize(receipt)});
    return true;
}
