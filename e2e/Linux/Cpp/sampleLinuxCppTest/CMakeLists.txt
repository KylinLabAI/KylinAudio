cmake_minimum_required(VERSION 3.16)
project(sampleLinuxCppTest CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Resolve the public header relative to this sample, never from an absolute path.
set(KYLIN_REPO_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../../..")
get_filename_component(KYLIN_REPO_ROOT "${KYLIN_REPO_ROOT}" ABSOLUTE)

add_executable(sampleLinuxCppTest main.cpp)
target_include_directories(sampleLinuxCppTest PRIVATE "${KYLIN_REPO_ROOT}/core/local/include")
target_compile_definitions(sampleLinuxCppTest PRIVATE "KYLIN_REPO_ROOT=\"${KYLIN_REPO_ROOT}\"")
target_link_libraries(sampleLinuxCppTest PRIVATE ${CMAKE_DL_LIBS})
