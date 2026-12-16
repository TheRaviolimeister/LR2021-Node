#!/bin/sh
# Builds windows/codec2_ffi.dll with MinGW-w64 (Linux/WSL: apt install gcc-mingw-w64-x86-64).
set -e
cd "$(dirname "$0")/../src"
x86_64-w64-mingw32-gcc -O2 -w -shared -static-libgcc -I. -Icodec2 -o ../windows/codec2_ffi.dll codec2/*.c rc_codec2.c -lm
x86_64-w64-mingw32-strip ../windows/codec2_ffi.dll
ls -l ../windows/codec2_ffi.dll
