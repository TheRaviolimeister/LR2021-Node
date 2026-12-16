import 'dart:convert';
import 'dart:typed_data';

/// LoRa-APRS (Funkamateure, 433,775 MHz, SF12/125 kHz, CR 4/5, Sync 0x12): Rahmen `<` 0xFF 0x01 + APRS-Text (TNC2).
const aprsFreqHz = 433775000;
const aprsTocall = 'APZRAV'; // APZ = Versuchssoftware (kein eingetragenes Kennzeichen nötig)
const _hdr = [0x3C, 0xFF, 0x01];

class AprsPacket {
  final String src, dest;
  final List<String> path;
  final String info;
  double? lat, lon;
  String symTable = '/', symCode = '>';
  String comment = '';
  String? msgTo, msgText, msgId; // Nachricht
  String? ackId, rejId; // Bestätigung / Ablehnung
  String? status;

  AprsPacket(this.src, this.dest, this.path, this.info);

  String get tnc2 => '$src>${[dest, ...path].join(',')}:$info';
  bool get hasPos => lat != null && lon != null;
}

/// Empfangenes LoRa-Paket lesen (mit oder ohne Kopf). null = kein APRS.
AprsPacket? parseAprs(Uint8List data) {
  var b = data;
  if (b.length >= 3 && b[0] == _hdr[0] && b[1] == _hdr[1] && b[2] == _hdr[2]) b = Uint8List.sublistView(b, 3);
  final t = utf8.decode(b, allowMalformed: true).trimRight();
  return parseTnc2(t);
}

AprsPacket? parseTnc2(String t) {
  final gt = t.indexOf('>');
  final colon = t.indexOf(':');
  if (gt < 1 || colon < gt) return null;
  final src = t.substring(0, gt).trim();
  if (!RegExp(r'^[A-Z0-9]{1,6}(-[0-9A-Z]{1,2})?$').hasMatch(src.toUpperCase())) return null;
  final hops = t.substring(gt + 1, colon).split(',');
  if (hops.isEmpty || hops.first.isEmpty) return null;
  final p = AprsPacket(src, hops.first, hops.sublist(1), t.substring(colon + 1));
  _decodeInfo(p);
  return p;
}

void _decodeInfo(AprsPacket p) {
  final i = p.info;
  if (i.isEmpty) return;
  final type = i[0];
  try {
    switch (type) {
      case '!':
      case '=':
        _pos(p, i.substring(1));
        break;
      case '/':
      case '@':
        if (i.length > 8) _pos(p, i.substring(8)); // 7 Zeichen Zeitstempel
        break;
      case ':':
        if (i.length >= 11 && i[10] == ':') {
          p.msgTo = i.substring(1, 10).trim();
          var text = i.substring(11);
          if (text.startsWith('ack') && text.length <= 8) {
            p.ackId = text.substring(3).replaceAll('}', '').trim();
          } else if (text.startsWith('rej') && text.length <= 8) {
            p.rejId = text.substring(3).trim();
          } else {
            final br = text.lastIndexOf('{');
            if (br >= 0) {
              p.msgId = text.substring(br + 1).split('}').first.trim();
              text = text.substring(0, br);
            }
            p.msgText = text;
          }
        }
        break;
      case '>':
        p.status = i.substring(1);
        break;
    }
  } catch (_) {}
}

void _pos(AprsPacket p, String s) {
  if (s.isEmpty) return;
  final c0 = s.codeUnitAt(0);
  if (c0 >= 0x30 && c0 <= 0x39) {
    // unkomprimiert: 4903.50N/07201.75W>
    if (s.length < 19) return;
    final lat = _dm(s.substring(0, 7), 2) * (s[7] == 'S' ? -1 : 1);
    final lon = _dm(s.substring(9, 17), 3) * (s[17] == 'W' ? -1 : 1);
    p.lat = lat;
    p.lon = lon;
    p.symTable = s[8];
    p.symCode = s[18];
    p.comment = s.substring(19).trim();
  } else {
    // komprimiert: /YYYYXXXX$csT
    if (s.length < 13) return;
    int b91(String x) => x.codeUnits.fold(0, (a, c) => a * 91 + (c - 33));
    p.symTable = s[0];
    p.lat = 90 - b91(s.substring(1, 5)) / 380926.0;
    p.lon = -180 + b91(s.substring(5, 9)) / 190463.0;
    p.symCode = s[9];
    p.comment = s.substring(13).trim();
  }
  if (p.lat!.abs() > 90 || p.lon!.abs() > 180) {
    p.lat = null;
    p.lon = null;
  }
}

double _dm(String v, int degDigits) {
  final d = double.parse(v.substring(0, degDigits));
  final m = double.parse(v.substring(degDigits).replaceAll(' ', '0'));
  return d + m / 60.0;
}

String _pad(int v, int w) => v.toString().padLeft(w, '0');

/// Position unkomprimiert („!“ = ohne Zeitstempel, Nachrichten möglich).
String aprsPositionInfo(double lat, double lon, {String symTable = '/', String symCode = '>', String comment = ''}) {
  String fmt(double v, int degDigits, String pos, String neg) {
    final a = v.abs();
    var d = a.floor();
    var m = ((a - d) * 60 * 100).round() / 100.0;
    if (m >= 60) {
      d += 1;
      m = 0;
    }
    final mi = m.floor();
    final hund = ((m - mi) * 100).round();
    return '${_pad(d, degDigits)}${_pad(mi, 2)}.${_pad(hund, 2)}${v < 0 ? neg : pos}';
  }

  return '=${fmt(lat, 2, 'N', 'S')}$symTable${fmt(lon, 3, 'E', 'W')}$symCode$comment';
}

String aprsMessageInfo(String to, String text, [String? id]) =>
    ':${to.toUpperCase().padRight(9).substring(0, 9)}:$text${id != null ? '{$id' : ''}';

String aprsAckInfo(String to, String id) => ':${to.toUpperCase().padRight(9).substring(0, 9)}:ack$id';

/// Fertiges LoRa-Paket.
Uint8List buildAprs(String src, String info, {List<String> path = const ['WIDE1-1']}) =>
    Uint8List.fromList([..._hdr, ...utf8.encode('${src.toUpperCase()}>${[aprsTocall, ...path].join(',')}:$info')]);

/// Digipeater (WIDE1-1): erstes unbenutztes WIDE1-1 durch das eigene Rufzeichen ersetzen. null = nicht weiterleiten.
Uint8List? aprsDigipeat(AprsPacket p, String myCall) {
  final i = p.path.indexWhere((h) => h.toUpperCase() == 'WIDE1-1');
  if (i < 0) return null;
  if (p.path.any((h) => h.toUpperCase().startsWith('${myCall.toUpperCase()}*') || h.toUpperCase() == myCall.toUpperCase())) return null;
  final path = [...p.path];
  path[i] = '${myCall.toUpperCase()}*';
  return Uint8List.fromList([..._hdr, ...utf8.encode('${p.src}>${[p.dest, ...path].join(',')}:${p.info}')]);
}

/// APRS-IS-Passcode zum Rufzeichen (ohne SSID).
int aprsPasscode(String call) {
  final c = call.toUpperCase().split('-').first;
  var h = 0x73e2;
  for (var i = 0; i < c.length; i += 2) {
    h ^= c.codeUnitAt(i) << 8;
    if (i + 1 < c.length) h ^= c.codeUnitAt(i + 1);
  }
  return h & 0x7fff;
}

/// Darf ins Internet (APRS-IS)? Nicht bei NOGATE/RFONLY/TCPIP und nicht bei Abfragen.
bool aprsGateable(AprsPacket p) {
  final up = [p.dest, ...p.path].map((h) => h.toUpperCase());
  if (up.any((h) => h.startsWith('NOGATE') || h.startsWith('RFONLY') || h.startsWith('TCPIP') || h.startsWith('TCPXX'))) return false;
  return !p.info.startsWith('?');
}
