import 'dart:typed_data';

import 'package:codec2_ffi/codec2_ffi.dart';

bool codec2Available() => Codec2.available;
Uint8List codec2Encode(Int16List pcm, int mode) => Codec2.encode(pcm, mode);
Int16List codec2Decode(Uint8List file) => Codec2.decode(file);
