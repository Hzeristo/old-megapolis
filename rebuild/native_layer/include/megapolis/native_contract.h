#pragma once

// ABI notes for the 4.07 native reconstruction.  This header intentionally
// does not declare a fake implementation of the stripped game library.

namespace megapolis::native_contract {

inline constexpr const char* kLibraryName = "aCity";
inline constexpr const char* kAbi = "armeabi-v7a";
inline constexpr const char* kBlockingStorage = "city_items_2.bin";
inline constexpr int kRequestedStorageVersion = 2;

}  // namespace megapolis::native_contract

