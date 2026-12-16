cmake_minimum_required(VERSION 3.14)
set(PROJECT_NAME "codec2_ffi")
project(${PROJECT_NAME} LANGUAGES CXX)
# Prebuilt with MinGW (tool/build_windows_dll.sh) – MSVC cannot compile Codec2.
set(codec2_ffi_bundled_libraries
  "${CMAKE_CURRENT_SOURCE_DIR}/codec2_ffi.dll"
  PARENT_SCOPE
)
