import 'dart:convert';
import 'dart:io';
import '../core/plat.dart';

/// Ein Feld der Abdeckungskarte (etwa 110 × 70 m): wie gut an dieser Stelle empfangen wurde.
class CovCell {
  final double lat, lon; // Mitte des Feldes
  int n;
  double snrSum, snrMax, rssiMax;
  int last; // ms seit 1970

  CovCell(this.lat, this.lon, {this.n = 0, this.snrSum = 0, this.snrMax = -99, this.rssiMax = -199, this.last = 0});

  double get snr => n == 0 ? -99 : snrSum / n;

  List<dynamic> toJson() => [lat, lon, n, double.parse(snrSum.toStringAsFixed(1)), snrMax, rssiMax, last];

  static CovCell? fromJson(dynamic j) {
    if (j is! List || j.length < 7) return null;
    return CovCell((j[0] as num).toDouble(), (j[1] as num).toDouble(),
        n: (j[2] as num).toInt(),
        snrSum: (j[3] as num).toDouble(),
        snrMax: (j[4] as num).toDouble(),
        rssiMax: (j[5] as num).toDouble(),
        last: (j[6] as num).toInt());
  }
}

/// Abdeckungskarte: für jedes empfangene Paket wird der Empfang an der eigenen Position (GPS) festgehalten.
/// Unterwegs entsteht so eine Karte, wo die Node gut hört und wo nicht.
class Coverage {
  static const cellDeg = 0.001;
  static const maxCells = 60000;

  final Map<String, CovCell> cells = {};
  File? _file;
  bool _dirty = false;

  Future<void> load(String dir) async {
    _file = File('$dir${Plat.sep}coverage.json');
    try {
      if (await _file!.exists()) {
        for (final j in (jsonDecode(await _file!.readAsString()) as List)) {
          final c = CovCell.fromJson(j);
          if (c != null) cells[_key(c.lat, c.lon)] = c;
        }
      }
    } catch (_) {}
  }

  static String _key(double lat, double lon) => '${(lat / cellDeg).floor()}:${(lon / cellDeg).floor()}';

  void add(double lat, double lon, double rssi, double snr, DateTime at) {
    if (lat == 0 && lon == 0) return;
    final k = _key(lat, lon);
    final c = cells.putIfAbsent(
        k, () => CovCell(((lat / cellDeg).floor() + 0.5) * cellDeg, ((lon / cellDeg).floor() + 0.5) * cellDeg));
    c.n++;
    c.snrSum += snr;
    if (snr > c.snrMax) c.snrMax = snr;
    if (rssi > c.rssiMax) c.rssiMax = rssi;
    c.last = at.millisecondsSinceEpoch;
    _dirty = true;
    if (cells.length > maxCells) {
      final old = cells.entries.toList()..sort((a, b) => a.value.last.compareTo(b.value.last));
      for (final e in old.take(cells.length - maxCells)) {
        cells.remove(e.key);
      }
    }
  }

  Future<void> save() async {
    final f = _file;
    if (f == null || !_dirty) return;
    _dirty = false;
    try {
      final tmp = File('${f.path}.neu');
      await tmp.writeAsString(jsonEncode([for (final c in cells.values) c.toJson()]), flush: true);
      await tmp.rename(f.path);
    } catch (_) {
      _dirty = true;
    }
  }

  Future<void> clear() async {
    cells.clear();
    _dirty = true;
    await save();
  }
}
