// Thin export layer for Dart FFI (Codec2 itself has no DLL exports on Windows).
#include <stdint.h>
#include "codec2/codec2.h"

#if defined(_WIN32)
#define RC_EXPORT __declspec(dllexport)
#else
#define RC_EXPORT __attribute__((visibility("default"))) __attribute__((used))
#endif

RC_EXPORT void *rc_c2_create(int mode) { return codec2_create(mode); }
RC_EXPORT void rc_c2_destroy(void *c) { if (c) codec2_destroy((struct CODEC2 *)c); }
RC_EXPORT int rc_c2_samples(void *c) { return codec2_samples_per_frame((struct CODEC2 *)c); }
RC_EXPORT int rc_c2_bytes(void *c) { return codec2_bytes_per_frame((struct CODEC2 *)c); }
RC_EXPORT void rc_c2_encode(void *c, uint8_t *bits, int16_t *pcm) { codec2_encode((struct CODEC2 *)c, bits, pcm); }
RC_EXPORT void rc_c2_decode(void *c, int16_t *pcm, const uint8_t *bits) { codec2_decode((struct CODEC2 *)c, pcm, bits); }
