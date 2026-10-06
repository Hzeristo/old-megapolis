cmake_minimum_required(VERSION 3.22)

project(megapolis_native_layer LANGUAGES C CXX)

# This is the native reconstruction workspace.  The original stripped
# libaCity.so is imported as a prebuilt ABI anchor; no decompiler output is
# compiled as if it were recovered C++ source.
option(MEGAPOLIS_IMPORT_PREBUILT "Expose the extracted libaCity.so as an imported target" ON)
option(MEGAPOLIS_BUILD_RECONSTRUCTION "Build the evidence-backed native reconstruction components" ON)
option(MEGAPOLIS_BUILD_SMOKE_TEST "Build the native smoke test executable" OFF)
set(MEGAPOLIS_NATIVE_SO "" CACHE FILEPATH "Path to the extracted armeabi-v7a/libaCity.so")

add_library(megapolis_native_contract INTERFACE)
target_include_directories(megapolis_native_contract INTERFACE
    "${CMAKE_CURRENT_SOURCE_DIR}/include"
)

if(MEGAPOLIS_BUILD_RECONSTRUCTION)
    add_library(megapolis_native_reconstruction STATIC
        src/recovered/static_loader.cpp
    )
    target_compile_features(megapolis_native_reconstruction PUBLIC cxx_std_17)
    target_link_libraries(megapolis_native_reconstruction PUBLIC megapolis_native_contract)
endif()

if(MEGAPOLIS_BUILD_SMOKE_TEST)
    add_executable(megapolis_native_smoke tests/static_loader_smoke.cpp)
    target_compile_features(megapolis_native_smoke PRIVATE cxx_std_17)
    target_link_libraries(megapolis_native_smoke PRIVATE megapolis_native_reconstruction)
endif()

if(MEGAPOLIS_IMPORT_PREBUILT AND MEGAPOLIS_NATIVE_SO)
    if(NOT EXISTS "${MEGAPOLIS_NATIVE_SO}")
        message(FATAL_ERROR "MEGAPOLIS_NATIVE_SO does not exist: ${MEGAPOLIS_NATIVE_SO}")
    endif()
    add_library(aCity_original SHARED IMPORTED GLOBAL)
    set_target_properties(aCity_original PROPERTIES
        IMPORTED_LOCATION "${MEGAPOLIS_NATIVE_SO}"
        INTERFACE_INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/include"
    )
    target_link_libraries(aCity_original INTERFACE megapolis_native_contract)
    message(STATUS "Imported original native anchor: ${MEGAPOLIS_NATIVE_SO}")
else()
    message(STATUS "No prebuilt libaCity.so imported; configure-only contract workspace")
endif()

