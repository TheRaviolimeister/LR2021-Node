import 'dart:typed_data';

import 'voice_codec_stub.dart' if (dart.library.ffi) 'voice_codec_ffi.dart' as c2;
import '../i18n.dart';

/// Sprachnachrichten mit Codec2: WAV lesen/schreiben, auf 8 kHz bringen, packen/entpacken.
/// Codec2 braucht 8 kHz, 16 bit, mono. 1600 bit/s = 200 Byte pro Sekunde (AAC 24 kbit/s: 3000 Byte).
class Voice {
  static const aac = -1; // Einstellung voiceCodec: -1 = AAC wie bisher, sonst Codec2-Betriebsart
  static const modes = [0, 2, 5, 8]; // 3200, 1600, 1200, 700C

  static bool get codec2 => c2.codec2Available();

  static int bitrate(int mode) => switch (mode) { 0 => 3200, 1 => 2400, 2 => 1600, 3 => 1400, 4 => 1300, 5 => 1200, 8 => 700, _ => 0 };

  static bool isCodec2File(Uint8List d) => d.length >= 7 && d[0] == 0xC0 && d[1] == 0xDE && d[2] == 0xC2;

  /// WAV-Aufnahme -> Codec2-Datei.
  static Uint8List encodeWav(Uint8List wav, int mode) => c2.codec2Encode(to8k(parseWav(wav)), mode);

  /// Codec2-Datei -> WAV (8 kHz) zum Abspielen.
  static Uint8List decodeToWav(Uint8List file) => wavBytes(c2.codec2Decode(file), 8000);

  /// PCM einer WAV-Datei (16 bit); mehrere Kanäle werden gemittelt.
  static ({Int16List pcm, int rate}) parseWav(Uint8List d) {
    final b = ByteData.sublistView(d);
    if (d.length < 12 || String.fromCharCodes(d.sublist(0, 4)) != 'RIFF' || String.fromCharCodes(d.sublist(8, 12)) != 'WAVE') {
      throw FormatException(tr('keine WAV-Datei'));
    }
    var pos = 12, rate = 8000, ch = 1, bits = 16;
    while (pos + 8 <= d.length) {
      final id = String.fromCharCodes(d.sublist(pos, pos + 4));
      var len = b.getUint32(pos + 4, Endian.little);
      final body = pos + 8;
      if (id == 'fmt ') {
        ch = b.getUint16(body + 2, Endian.little);
        rate = b.getUint32(body + 4, Endian.little);
        bits = b.getUint16(body + 14, Endian.little);
      } else if (id == 'data') {
        if (bits != 16) throw FormatException(tr('WAV mit {0} bit', [bits]));
        if (len == 0 || len == 0xFFFFFFFF || body + len > d.length) len = d.length - body; // Aufnahme nicht sauber beendet
        final frames = len ~/ (2 * ch);
        final out = Int16List(frames);
        for (var i = 0; i < frames; i++) {
          var s = 0;
          for (var c = 0; c < ch; c++) {
            s += b.getInt16(body + (i * ch + c) * 2, Endian.little);
          }
          out[i] = s ~/ ch;
        }
        return (pcm: out, rate: rate);
      }
      pos = body + len + (len & 1);
    }
    throw const FormatException('WAV ohne Daten');
  }

  /// Auf 8 kHz umrechnen (linear; bei höheren Raten vorher gemittelt gegen Rückfaltung).
  static Int16List to8k(({Int16List pcm, int rate}) w) {
    final src = w.pcm, r = w.rate;
    if (r == 8000) return src;
    final n = (src.length * 8000 / r).floor();
    final out = Int16List(n);
    final step = r / 8000;
    final win = step > 1 ? step.floor() : 1;
    for (var i = 0; i < n; i++) {
      final x = i * step;
      final k = x.floor();
      if (win > 1) {
        var s = 0;
        for (var j = 0; j < win && k + j < src.length; j++) {
          s += src[k + j];
        }
        out[i] = s ~/ win;
      } else {
        final a = src[k], bb = k + 1 < src.length ? src[k + 1] : a;
        out[i] = (a + (bb - a) * (x - k)).round();
      }
    }
    return out;
  }

  static Uint8List wavBytes(Int16List pcm, int rate) {
    final b = ByteData(44 + pcm.length * 2);
    void s(int o, String t) {
      for (var i = 0; i < 4; i++) {
        b.setUint8(o + i, t.codeUnitAt(i));
      }
    }

    s(0, 'RIFF');
    b.setUint32(4, 36 + pcm.length * 2, Endian.little);
    s(8, 'WAVE');
    s(12, 'fmt ');
    b.setUint32(16, 16, Endian.little);
    b.setUint16(20, 1, Endian.little);
    b.setUint16(22, 1, Endian.little);
    b.setUint32(24, rate, Endian.little);
    b.setUint32(28, rate * 2, Endian.little);
    b.setUint16(32, 2, Endian.little);
    b.setUint16(34, 16, Endian.little);
    s(36, 'data');
    b.setUint32(40, pcm.length * 2, Endian.little);
    for (var i = 0; i < pcm.length; i++) {
      b.setInt16(44 + i * 2, pcm[i], Endian.little);
    }
    return b.buffer.asUint8List();
  }
}
