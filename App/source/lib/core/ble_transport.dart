import 'dart:async';
import 'dart:typed_data';

import 'package:universal_ble/universal_ble.dart';

import '../i18n.dart';
import 'plat.dart';
import 'transport.dart';

/// Bluetooth Low Energy zur Node (iPhone und Android). Die Node (blelink.py) bietet einen Dienst mit zwei
/// Merkmalen: RX (App → Node, schreiben) und TX (Node → App, Benachrichtigungen). Darüber läuft derselbe Bytestrom
/// wie über den Bluetooth-Sammelkanal und das Node-Kabel (Rahmen [Kanal][Daten]0x00, siehe node_serial.dart).
const bleService = '52415643-0000-4c52-8021-4e4f44450000';
const bleRx = '52415643-0001-4c52-8021-4e4f44450000';
const bleTx = '52415643-0002-4c52-8021-4e4f44450000';
const blePrefix = 'ble:';

/// Für Tests: BLE auch auf dem PC zulassen.
bool bleForceSupported = false;

bool get bleSupported => bleForceSupported || Plat.isAndroid || Plat.isIOS;

bool isBlePort(PortChoice p) => p.id.startsWith(blePrefix);

String _bleName(BleDevice d) {
  final n = (d.name ?? '').trim();
  if (n.isNotEmpty) return n;
  final id = d.deviceId.replaceAll(RegExp(r'[^0-9A-Fa-f]'), '');
  return 'RavCom ${id.length >= 4 ? id.substring(id.length - 4).toUpperCase() : d.deviceId}';
}

/// Nodes in der Nähe suchen (nur Geräte mit dem RavCom-Dienst).
Future<List<PortChoice>> scanBleNodes({Duration time = const Duration(seconds: 4)}) async {
  if (!bleSupported) return const [];
  final st = await UniversalBle.getBluetoothAvailabilityState();
  if (st == AvailabilityState.poweredOff) throw Exception(tr('Bluetooth ist am Handy ausgeschaltet.'));
  if (st == AvailabilityState.unauthorized) {
    throw Exception(tr('RavCom darf Bluetooth nicht benutzen – bitte in den Einstellungen des Handys erlauben.'));
  }
  if (st == AvailabilityState.unsupported) return const [];
  final found = <String, BleDevice>{};
  final sub = UniversalBle.scanStream.listen((d) => found[d.deviceId] = d);
  try {
    await UniversalBle.startScan(scanFilter: ScanFilter(withServices: [bleService]));
    await Future<void>.delayed(time);
  } finally {
    try {
      await UniversalBle.stopScan();
    } catch (_) {}
    await sub.cancel();
  }
  // Schon verbundene Node (z. B. von einer anderen App-Sitzung) zeigt sich nicht in der Suche
  try {
    for (final d in await UniversalBle.getSystemDevices(withServices: [bleService])) {
      found.putIfAbsent(d.deviceId, () => d);
    }
  } catch (_) {}
  return [for (final d in found.values) PortChoice('$blePrefix${d.deviceId}', '${_bleName(d)}  ·  BLE', cp210x: true)];
}

class BleTransport implements Transport {
  final String id;
  @override
  final String label;
  final StreamController<Uint8List> _ctrl = StreamController<Uint8List>.broadcast();
  StreamSubscription<Uint8List>? _valSub;
  StreamSubscription<bool>? _conSub;
  int _chunk = 20;
  Future<void> _queue = Future<void>.value();
  bool _closed = false;

  BleTransport._(this.id, this.label);

  static Future<BleTransport> open(PortChoice p) async {
    final t = BleTransport._(p.id.substring(blePrefix.length), p.label.split('  ·  ').first);
    try {
      await t._open();
    } catch (e) {
      await t.close();
      throw Exception(tr('Bluetooth-Verbindung zur Node fehlgeschlagen: {0}', [e]));
    }
    return t;
  }

  Future<void> _open() async {
    await UniversalBle.connect(id, timeout: const Duration(seconds: 15));
    _conSub = UniversalBle.connectionStream(id).listen((c) {
      if (!c) _lost();
    });
    final svcs = await UniversalBle.discoverServices(id);
    if (!svcs.any((s) => BleUuidParser.compareStrings(s.uuid, bleService))) {
      throw Exception(tr('Das Gerät hat keinen RavCom-Dienst. Läuft auf der Node lr2021d 1.6.1 oder neuer?'));
    }
    try {
      final mtu = await UniversalBle.requestMtu(id, 247);
      _chunk = (mtu - 3).clamp(20, 244);
    } catch (_) {}
    _valSub = UniversalBle.characteristicValueStream(id, bleTx).listen((v) {
      if (!_ctrl.isClosed) _ctrl.add(v);
    });
    await UniversalBle.subscribeNotifications(id, bleService, bleTx);
  }

  void _lost() {
    if (_closed) return;
    _closed = true;
    _valSub?.cancel();
    if (!_ctrl.isClosed) _ctrl.close();
  }

  @override
  Stream<Uint8List> get input => _ctrl.stream;

  /// Schreibt der Reihe nach in Stücken bis MTU-3. Beim ersten Schreiben koppelt das Handy (Rückfrage des Systems),
  /// deshalb lange Wartezeit.
  @override
  Future<void> write(Uint8List data) {
    final f = _queue.then((_) async {
      if (_closed) throw Exception(tr('Verbindung zur Node getrennt'));
      for (var i = 0; i < data.length; i += _chunk) {
        final end = i + _chunk < data.length ? i + _chunk : data.length;
        await UniversalBle.write(id, bleService, bleRx, Uint8List.sublistView(data, i, end),
            timeout: const Duration(seconds: 40));
      }
    });
    _queue = f.catchError((Object _) {});
    return f;
  }

  @override
  Future<void> close() async {
    final was = _closed;
    _closed = true;
    await _valSub?.cancel();
    await _conSub?.cancel();
    if (!was) {
      try {
        await UniversalBle.unsubscribe(id, bleService, bleTx);
      } catch (_) {}
    }
    try {
      await UniversalBle.disconnect(id);
    } catch (_) {}
    if (!_ctrl.isClosed) await _ctrl.close();
  }
}
