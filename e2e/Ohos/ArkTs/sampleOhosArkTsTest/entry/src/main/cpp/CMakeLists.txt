cmake_minimum_required(VERSION 3.5.0)
project(kylin_e2e)

set(NATIVERENDER_ROOT_PATH ${CMAKE_CURRENT_SOURCE_DIR})

include_directories(${NATIVERENDER_ROOT_PATH}
                    ${NATIVERENDER_ROOT_PATH}/include)

# The runner stages the core slice (`libs/<abi>/libkylin_audio.so`) and the public
# header (`cpp/include/kylin_audio.h`) into the copied project before invoking
# hvigor, so the build never reaches outside the staged tree.
set(KYLINAUDIO_LIBS_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../../libs/${OHOS_ARCH}")

add_library(kylin_e2e SHARED kylin_e2e_napi.cpp)

target_link_libraries(kylin_e2e PUBLIC
    ${KYLINAUDIO_LIBS_DIR}/libkylin_audio.so
    libace_napi.z.so)
