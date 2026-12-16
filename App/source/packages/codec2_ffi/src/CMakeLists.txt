# Codec2 speech codec (David Rowe, LGPL-2.1, see codec2/COPYING) as a shared library for Dart FFI.
# Only the speech codec is built (no FreeDV modem). Windows uses the prebuilt DLL from tool/build_windows_dll.sh,
# because MSVC cannot compile Codec2 (variable length arrays).
cmake_minimum_required(VERSION 3.10)
project(codec2_ffi_library VERSION 1.0.0 LANGUAGES C)

file(GLOB C2_SRC "${CMAKE_CURRENT_SOURCE_DIR}/codec2/*.c")
add_library(codec2_ffi SHARED ${C2_SRC} "rc_codec2.c")
target_include_directories(codec2_ffi PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}" "${CMAKE_CURRENT_SOURCE_DIR}/codec2")
set_target_properties(codec2_ffi PROPERTIES OUTPUT_NAME "codec2_ffi" C_VISIBILITY_PRESET hidden)
target_compile_options(codec2_ffi PRIVATE -O2 -w)
if (NOT WIN32)
  target_link_libraries(codec2_ffi PRIVATE m)
endif()
if (ANDROID)
  # Android 15: 16 KB pages
  target_link_options(codec2_ffi PRIVATE "-Wl,-z,max-page-size=16384")
endif()
