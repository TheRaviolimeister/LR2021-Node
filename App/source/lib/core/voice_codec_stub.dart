import 'dart:typed_data';

/// Im Browser gibt es kein Codec2 (native Bibliothek).
bool codec2Available() => false;
Uint8List codec2Encode(Int16List pcm, int mode) => throw UnsupportedError('Codec2');
Int16List codec2Decode(Uint8List file) => throw UnsupportedError('Codec2');
