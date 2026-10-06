#pragma once

// ABI notes for the 4.07 native reconstruction.  This header intentionally
// does not declare a fake implementation of the stripped game library.

namespace megapolis::native_contract {

inline constexpr const char* kLibraryName = "aCity";
inline constexpr const char* kAbi = "armeabi-v7a";
inline constexpr const char* kBlockingStorage = "city_items_2.bin";
inline constexpr int kRequestedStorageVersion = 2;

// Stable C-facing probe used by the reconstruction library and future JNI
// adapter. It intentionally does not claim compatibility with the original
// Java_com_socialquantum_* entry points yet.
extern "C" const char* reconstruction_version() noexcept;

}  // namespace megapolis::native_contract

