import 'dart:math';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:lr2021_app/core/voice.dart';

void main() {
  test('WAV lesen, auf 8 kHz umrechnen, WAV schreiben', () {
    final pcm = Int16List.fromList([for (var i = 0; i < 16000; i++) (8000 * sin(2 * pi * 440 * i / 16000)).round()]);
    final wav = Voice.wavBytes(pcm, 16000);
    final w = Voice.parseWav(wav);
    expect(w.rate, 16000);
    expect(w.pcm.length, 16000);
    final p8 = Voice.to8k(w);
    expect(p8.length, 8000);
    // 440-Hz-Ton bleibt erhalten (Nulldurchgänge zählen)
    var z = 0;
    for (var i = 1; i < p8.length; i++) {
      if ((p8[i - 1] < 0) != (p8[i] < 0)) z++;
    }
    expect(z, inInclusiveRange(870, 890));
    expect(Voice.isCodec2File(Uint8List.fromList([0xC0, 0xDE, 0xC2, 1, 2, 2, 0])), isTrue);
  });
}
