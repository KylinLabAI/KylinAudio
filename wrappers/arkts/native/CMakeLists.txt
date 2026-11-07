cmake_minimum_required(VERSION 3.5)
project(kylin_native_asr CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(NOT DEFINED OHOS_NDK AND DEFINED ENV{OHOS_NDK})
    set(OHOS_NDK $ENV{OHOS_NDK})
endif()

if(NOT DEFINED OHOS_ARCH)
    set(OHOS_ARCH arm64-v8a)
endif()

# libkylin_audio.so for the device ABI. In the published bundle it lives next to
# the wrapper under vendor/; pass -DKYLINAUDIO_LIB=... when building from a tree.
set(KYLINAUDIO_LIB "" CACHE FILEPATH "libkylin_audio.so for ${OHOS_ARCH}")
if(NOT KYLINAUDIO_LIB)
    set(KYLINAUDIO_LIB
        "${CMAKE_CURRENT_SOURCE_DIR}/../../../vendor/ohos-${OHOS_ARCH}/libkylin_audio.so")
endif()
if(NOT EXISTS "${KYLINAUDIO_LIB}")
    message(FATAL_ERROR
        "KYLINAUDIO_LIB not found: '${KYLINAUDIO_LIB}'. Pass -DKYLINAUDIO_LIB=<path to libkylin_audio.so>.")
endif()

add_library(kylin_native_asr SHARED kylin_napi.cpp)

# `include/` exists in the published bundle; `core/local/include` in the repo tree.
target_include_directories(kylin_native_asr PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/../../../include"
    "${CMAKE_CURRENT_SOURCE_DIR}/../../../core/local/include")
if(OHOS_NDK)
    target_include_directories(kylin_native_asr PRIVATE
        "${OHOS_NDK}/sysroot/usr/include")
endif()

target_link_libraries(kylin_native_asr PUBLIC
    "${KYLINAUDIO_LIB}"
    ace_napi.z)

set_target_properties(kylin_native_asr PROPERTIES
    OUTPUT_NAME "kylin_native_asr"
    BUILD_RPATH "$ORIGIN"
    INSTALL_RPATH "$ORIGIN")
