cmake_minimum_required(VERSION 3.22.1...4.1)
project(template_native LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_VISIBILITY_INLINES_HIDDEN ON)

find_package(shadowhook REQUIRED CONFIG)

add_library(template_native SHARED
        template_native.cpp
        feature_runtime.cpp
        module_features.cpp
        native_utils.cpp
        library_observer.cpp
        il2cpp_runtime.cpp
        il2cpp_observer.cpp
)

if(NOT DEFINED TEMPLATE_VERBOSE_LOGS)
    set(TEMPLATE_VERBOSE_LOGS 0)
endif()

target_compile_definitions(template_native PRIVATE
        TEMPLATE_VERBOSE_LOGS=${TEMPLATE_VERBOSE_LOGS}
)

target_compile_options(template_native PRIVATE
        -Wall -Wextra -Wno-unused-parameter
        -ffunction-sections -fdata-sections
        -fno-rtti -fexceptions
)

target_link_options(template_native PRIVATE
        -Wl,--gc-sections
        -Wl,--exclude-libs,ALL
)

target_link_libraries(template_native PRIVATE
        shadowhook::shadowhook
        log
        android
        dl
)
