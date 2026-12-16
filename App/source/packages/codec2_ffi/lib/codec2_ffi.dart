/// Codec2 speech codec (8 kHz, 16 bit mono) via Dart FFI.
library;

import 'dart:ffi';
import 'dart:io' show Platform;
import 'dart:typed_data';

import 'package:ffi/ffi.dart';

typedef _CreateN = Pointer<Void> Function(Int32);
typedef _CreateD = Pointer<Void> Function(int);
typedef _VoidN = Void Function(Pointer<Void>);
typedef _VoidD = void Function(Pointer<Void>);
typedef _IntN = Int32 Function(Pointer<Void>);
typedef _IntD = int Function(Pointer<Void>);
typedef _EncN = Void Function(Pointer<Void>, Pointer<Uint8>, Pointer<Int16>);
typedef _EncD = void Function(Pointer<Void>, Pointer<Uint8>, Pointer<Int16>);
typedef _DecN = Void Function(Pointer<Void>, Pointer<Int16>, Pointer<Uint8>);
typedef _DecD = void Function(Pointer<Void>, Pointer<Int16>, Pointer<Uint8>);

class _Lib {
  final _CreateD create;
  final _VoidD destroy;
  final _IntD samples, bytes;
  final _EncD encode;
  final _DecD decode;
  _Lib(DynamicLibrary l)
      : create = l.lookupFunction<_CreateN, _CreateD>('rc_c2_create'),
        destroy = l.lookupFunction<_VoidN, _VoidD>('rc_c2_destroy'),
        samples = l.lookupFunction<_IntN, _IntD>('rc_c2_samples'),
        bytes = l.lookupFunction<_IntN, _IntD>('rc_c2_bytes'),
        encode = l.lookupFunction<_EncN, _EncD>('rc_c2_encode'),
        decode = l.lookupFunction<_DecN, _DecD>('rc_c2_decode');
}

_Lib? _lib;
bool _tried = false;

_Lib? _load() {
  if (_tried) return _lib;
  _tried = true;
  try {
    final DynamicLibrary d;
    if (Platform.isIOS || Platform.isMacOS) {
      d = DynamicLibrary.open('codec2_ffi.framework/codec2_ffi');
    } else if (Platform.isWindows) {
      d = DynamicLibrary.open('codec2_ffi.dll');
    } else {
      d = DynamicLibrary.open('libcodec2_ffi.so');
    }
    _lib = _Lib(d);
  } catch (_) {
    _lib = null;
  }
  return _lib;
}

class Codec2 {
  static const mode3200 = 0, mode2400 = 1, mode1600 = 2, mode1400 = 3, mode1300 = 4, mode1200 = 5, mode700c = 8;
  static const sampleRate = 8000;

  /// Codec2 file header (as written by c2enc): magic C0 DE C2, version 1.2, mode, flags.
  static const headerLength = 7;

  static bool get available => _load() != null;

  /// Bits per second of a mode (for display).
  static int bitrate(int mode) => switch (mode) {
        mode3200 => 3200,
        mode2400 => 2400,
        mode1600 => 1600,
        mode1400 => 1400,
        mode1300 => 1300,
        mode1200 => 1200,
        mode700c => 700,
        _ => 0,
      };

  /// 8-kHz PCM -> Codec2 file (header + frames).
  static Uint8List encode(Int16List pcm, int mode) {
    final l = _load();
    if (l == null) throw UnsupportedError('Codec2 not available');
    final c = l.create(mode);
    if (c == nullptr) throw ArgumentError('Codec2 mode $mode');
    final n = l.samples(c), nb = l.bytes(c);
    final pin = calloc<Int16>(n), bout = calloc<Uint8>(nb);
    final out = BytesBuilder(copy: false)..add([0xC0, 0xDE, 0xC2, 1, 2, mode, 0]);
    try {
      final frames = (pcm.length + n - 1) ~/ n;
      for (var f = 0; f < frames; f++) {
        final src = pin.asTypedList(n);
        for (var i = 0; i < n; i++) {
          final k = f * n + i;
          src[i] = k < pcm.length ? pcm[k] : 0;
        }
        l.encode(c, bout, pin);
        out.add(Uint8List.fromList(bout.asTypedList(nb)));
      }
    } finally {
      calloc.free(pin);
      calloc.free(bout);
      l.destroy(c);
    }
    return out.takeBytes();
  }

  /// Codec2 file -> 8-kHz PCM. Throws [FormatException] if the header is missing.
  static Int16List decode(Uint8List file) {
    if (file.length < headerLength || file[0] != 0xC0 || file[1] != 0xDE || file[2] != 0xC2) {
      throw const FormatException('no Codec2 file');
    }
    final l = _load();
    if (l == null) throw UnsupportedError('Codec2 not available');
    final c = l.create(file[5]);
    if (c == nullptr) throw FormatException('Codec2 mode ${file[5]}');
    final n = l.samples(c), nb = l.bytes(c);
    final frames = (file.length - headerLength) ~/ nb;
    final out = Int16List(frames * n);
    final bin = calloc<Uint8>(nb), pout = calloc<Int16>(n);
    try {
      for (var f = 0; f < frames; f++) {
        bin.asTypedList(nb).setAll(0, file.sublist(headerLength + f * nb, headerLength + (f + 1) * nb));
        l.decode(c, pout, bin);
        out.setAll(f * n, pout.asTypedList(n));
      }
    } finally {
      calloc.free(bin);
      calloc.free(pout);
      l.destroy(c);
    }
    return out;
  }
}
