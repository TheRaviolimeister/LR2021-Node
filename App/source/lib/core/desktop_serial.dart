import 'dart:async';
import 'dart:typed_data';

import 'package:flutter_libserialport/flutter_libserialport.dart';
import '../i18n.dart';
import 'transport.dart';

/// USB serial converter of the node console: CP210x (cable/module) or CH340/CH341 (USB-C on the carrier board).
bool _isConsole(int? vid, int? pid) => vid == 0x10C4 || (vid == 0x1A86 && (pid == 0x7523 || pid == 0x5523));

/// USB port of an ESP32 board: native USB (Espressif), CH343 or CP210x on the DevKit.
bool _isEspVid(int? vid, int? pid) => vid == 0x303A || (vid == 0x1A86 && pid == 0x55D3) || vid == 0x10C4;

/// Serielle Anschlüsse unter Windows/Linux/macOS (libserialport).
Future<List<PortChoice>> listDesktopPorts() async {
  final out = <PortChoice>[];
  for (final name in SerialPort.availablePorts) {
    var label = name;
    var esp = false;
    var cp = false;
    try {
      final p = SerialPort(name);
      final desc = p.description;
      int? vid, pid;
      try {
        vid = p.vendorId;
        pid = p.productId;
      } catch (_) {}
      esp = _isEspVid(vid, pid);
      final d = (desc ?? '').toUpperCase();
      cp = _isConsole(vid, pid) || d.contains('CP210') || d.contains('CH340');
      if (desc != null && desc.isNotEmpty) label = '$name  ·  $desc';
      p.dispose();
    } catch (_) {}
    out.add(PortChoice(name, label, looksLikeEsp: esp, cp210x: cp));
  }
  out.sort((a, b) => (b.looksLikeEsp ? 1 : 0) - (a.looksLikeEsp ? 1 : 0));
  return out;
}

Future<Transport> openDesktopSerial(String name, int baud) => DesktopSerialTransport.open(name, baud);

// ---------------------------------------------------------------- Windows / Linux
class DesktopSerialTransport implements Transport {
  final SerialPort _port;
  final SerialPortReader _reader;
  @override
  final String label;
  final StreamController<Uint8List> _ctrl = StreamController<Uint8List>.broadcast();
  StreamSubscription<Uint8List>? _sub;

  DesktopSerialTransport._(this._port, this._reader, this.label) {
    _sub = _reader.stream.listen(_ctrl.add, onError: _ctrl.addError, onDone: () => _ctrl.close());
  }

  static Future<DesktopSerialTransport> open(String name, int baud) async {
    final p = SerialPort(name);
    if (!p.openReadWrite()) {
      final e = SerialPort.lastError;
      p.dispose();
      throw Exception(tr('{0} lässt sich nicht öffnen{1}. Ist ein anderes Programm (Skript, Arduino) noch verbunden?', [name, e != null ? ': ${e.message}' : '']));
    }
    final cfg = SerialPortConfig()
      ..baudRate = baud
      ..bits = 8
      ..stopBits = 1
      ..parity = SerialPortParity.none
      ..rts = SerialPortRts.off
      ..dtr = SerialPortDtr.off
      ..cts = SerialPortCts.ignore
      ..dsr = SerialPortDsr.ignore
      ..xonXoff = SerialPortXonXoff.disabled;
    p.config = cfg;
    return DesktopSerialTransport._(p, SerialPortReader(p, timeout: 20), name);
  }

  @override
  Stream<Uint8List> get input => _ctrl.stream;

  @override
  Future<void> write(Uint8List data) async {
    var off = 0;
    while (off < data.length) {
      final n = _port.write(Uint8List.sublistView(data, off), timeout: 500);
      if (n <= 0) throw Exception(tr('Schreiben auf {0} fehlgeschlagen', [label]));
      off += n;
    }
  }

  @override
  Future<void> close() async {
    await _sub?.cancel();
    try {
      _reader.close();
    } catch (_) {}
    try {
      _port.close();
      _port.dispose();
    } catch (_) {}
    if (!_ctrl.isClosed) await _ctrl.close();
  }
}

