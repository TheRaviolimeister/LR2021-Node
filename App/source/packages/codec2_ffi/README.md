# codec2_ffi

Codec2 speech codec for RavCom voice messages (Dart FFI plugin).

- `src/codec2/`: Codec2 by David Rowe, https://github.com/drowe67/codec2, licence LGPL-2.1 (`src/codec2/COPYING`).
  Only the speech codec (no FreeDV modem). The codebook files `codebook*.c` are generated from the codebook
  text files of that project with its `generate_codebook` tool. Source revision: see `src/codec2/REVISION`.
- `src/rc_codec2.c`: export layer for Dart.
- Android, Linux and iOS compile the sources with the app. Windows uses `windows/codec2_ffi.dll`, built with
  `tool/build_windows_dll.sh` (MinGW-w64), because MSVC cannot compile Codec2.

The library is loaded dynamically; replacing `codec2_ffi.dll` / `libcodec2_ffi.so` with your own build of
Codec2 is possible (LGPL).
