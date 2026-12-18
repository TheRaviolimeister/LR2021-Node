import 'dart:async';
import 'dart:typed_data';

import 'package:flutter_classic_bluetooth/flutter_classic_bluetooth.dart';
import 'package:usb_serial/usb_serial.dart';
import '../i18n.dart';
import 'ble_transport.dart';
import 'desktop_serial_stub.dart' if (dart.library.ffi) 'desktop_serial.dart';
import 'netsock.dart';
import 'plat.dart';

/// Alle Wege zum Modem sprechen dasselbe Byte-Protokoll (COBS-Rahmen).
abstract class Transport {
  String get label;
  Stream<Uint8List> get input;
  Future<void> write(Uint8List data);
  Future<void> close();
}

enum TransportKind { node, network, usb, demo, bluetooth }

/// Verbindungsarten, die auf diesem System möglich sind (iOS hat keinen USB-Seriell-Zugriff; Bluetooth zur Node
/// läuft dort über Bluetooth Low Energy, denn iOS erlaubt serielles Bluetooth nur für MFi-Zubehör).
List<TransportKind> get availableTransportKinds {
  if (Plat.web) return const [TransportKind.network, TransportKind.demo];
  if (Plat.isIOS) return const [TransportKind.bluetooth, TransportKind.network, TransportKind.demo];
  if (Plat.isAndroid) {
    return const [TransportKind.bluetooth, TransportKind.network, TransportKind.node, TransportKind.usb, TransportKind.demo];
  }
  return const [TransportKind.node, TransportKind.network, TransportKind.usb, TransportKind.demo];
}

String transportKindName(TransportKind k) => switch (k) {
      TransportKind.node => 'Node-Kabel',
      TransportKind.usb => 'ESP32-USB',
      TransportKind.network => tr('Netzwerk (Pi)'),
      TransportKind.demo => tr('Demo'),
      TransportKind.bluetooth => tr('Bluetooth (Node)'),
    };

/// Verbindung läuft über die Node (Pi) – dann gibt es dort das Postfach, und beim Trennen bleibt das Modem
/// auf Empfang.
bool viaNode(TransportKind k) => k == TransportKind.node || k == TransportKind.network || k == TransportKind.bluetooth;

// ---------------------------------------------------------------- Bluetooth (Android, zur Node)
/// Android 12+: „Geräte in der Nähe“ – Verbinden UND Suchen (beim Verbinden bricht Android eine laufende Suche ab,
/// das braucht BLUETOOTH_SCAN). Fragt nach, falls noch nicht erlaubt.
Future<void>? _btPermRunning;
Future<void> ensureBtPermissions() async {
  if (!Plat.isAndroid) return;
  // A und B verbinden gleichzeitig – nur eine Anfrage auf einmal (sonst wirft das Paket „pendingOperation“)
  final running = _btPermRunning;
  if (running != null) return running;
  final f = _askBtPermissions();
  _btPermRunning = f;
  try {
    await f;
  } finally {
    _btPermRunning = null;
  }
}

Future<void> _askBtPermissions() async {
  final bt = FlutterClassicBluetooth();
  final want = {BtcPermission.connect, BtcPermission.scan};
  var st = await bt.checkPermissions(permissions: want);
  if (st != BtcPermissionStatus.granted && st != BtcPermissionStatus.notRequired) {
    st = await bt.requestPermissions(permissions: want);
  }
  if (st != BtcPermissionStatus.granted && st != BtcPermissionStatus.notRequired) {
    throw Exception(tr('Bluetooth-Berechtigung „Geräte in der Nähe“ fehlt – bitte erlauben (Android-Einstellungen → Apps → RavCom → Berechtigungen).'));
  }
}

/// Bluetooth-Nodes: Android = gekoppelte Geräte (klassisch, Nodes „LR2021-…“/„RavCom-…“ zuerst) und Nodes in der Nähe
/// per Bluetooth Low Energy; iPhone = nur Bluetooth Low Energy.
Future<List<PortChoice>> listBtNodes() async {
  if (Plat.isIOS) return scanBleNodes();
  if (!Plat.isAndroid) return const [];
  await ensureBtPermissions();
  final devs = await FlutterClassicBluetooth().getPairedDevices();
  final out = [
    for (final d in devs)
      PortChoice(d.address, '${d.displayName}  ·  ${d.address}', cp210x: d.displayName.toUpperCase().startsWith('LR2021') || d.displayName.toUpperCase().startsWith('RAVCOM')),
  ];
  out.sort((a, b) => (b.cp210x ? 1 : 0) - (a.cp210x ? 1 : 0));
  try {
    out.addAll(await scanBleNodes(time: const Duration(seconds: 3)));
  } catch (_) {
    // BLE-Suche ist auf Android nur eine Ergänzung – klassische Geräte trotzdem anzeigen
  }
  return out;
}

/// Bluetooth zur Node öffnen: klassisch (SPP, Android) oder Low Energy (Kennung „ble:…“).
Future<Transport> openBluetooth(PortChoice dev) async {
  if (isBlePort(dev)) {
    if (Plat.isAndroid) await ensureBtPermissions();
    return BleTransport.open(dev);
  }
  return BtTransport.open(dev);
}

/// Serielle Bluetooth-Verbindung (SPP). Die Node meldet dort ihren Sammelkanal an.
class BtTransport implements Transport {
  final BtcConnection _c;
  @override
  final String label;
  final StreamController<Uint8List> _ctrl = StreamController<Uint8List>.broadcast();
  StreamSubscription<Uint8List>? _sub;

  BtTransport._(this._c, this.label) {
    _sub = _c.input.listen(_ctrl.add, onError: _ctrl.addError, onDone: () => _ctrl.close());
  }

  static Future<BtTransport> open(PortChoice dev) async {
    await ensureBtPermissions();
    final c = await FlutterClassicBluetooth()
        .connect(address: dev.id, uuid: '00001101-0000-1000-8000-00805F9B34FB', timeout: const Duration(seconds: 15));
    return BtTransport._(c, dev.label.split('  ·  ').first);
  }

  @override
  Stream<Uint8List> get input => _ctrl.stream;

  @override
  Future<void> write(Uint8List data) async => _c.output.add(data);

  @override
  Future<void> close() async {
    await _sub?.cancel();
    try {
      await _c.close();
    } catch (_) {}
    if (!_ctrl.isClosed) await _ctrl.close();
  }
}

/// Ein auswählbarer Anschluss.
class PortChoice {
  final String id;
  final String label;
  final bool looksLikeEsp;
  final bool cp210x; // USB-Seriell-Wandler der Node-Konsole
  final Object? handle;
  const PortChoice(this.id, this.label, {this.looksLikeEsp = false, this.cp210x = false, this.handle});
}

/// USB serial converter of the node console: CP210x (cable/module) or CH340/CH341 (USB-C on the carrier board).
bool _isConsole(int? vid, int? pid) => vid == 0x10C4 || (vid == 0x1A86 && (pid == 0x7523 || pid == 0x5523));

/// USB port of an ESP32 board: native USB (Espressif), CH343 or CP210x on the DevKit.
bool _isEspVid(int? vid, int? pid) => vid == 0x303A || (vid == 0x1A86 && pid == 0x55D3) || vid == 0x10C4;

Future<List<PortChoice>> listUsbPorts() async {
  if (Plat.isIOS) return const [];
  if (Plat.isAndroid) {
    final devs = await UsbSerial.listDevices();
    return devs
        .map((d) => PortChoice(
              '${d.deviceId}',
              '${d.productName ?? tr('USB-Gerät')}  ${(d.vid ?? 0).toRadixString(16).padLeft(4, '0')}:${(d.pid ?? 0).toRadixString(16).padLeft(4, '0')}',
              looksLikeEsp: _isEspVid(d.vid, d.pid),
              cp210x: _isConsole(d.vid, d.pid),
              handle: d,
            ))
        .toList();
  }
  return listDesktopPorts();
}

Future<Transport> openUsb(PortChoice c, {int baud = 115200}) async {
  if (Plat.isAndroid) return AndroidUsbTransport.open(c.handle as UsbDevice, baud);
  return openDesktopSerial(c.id, baud);
}

// ---------------------------------------------------------------- Android (USB-OTG)
class AndroidUsbTransport implements Transport {
  final UsbPort _port;
  @override
  final String label;
  final StreamController<Uint8List> _ctrl = StreamController<Uint8List>.broadcast();
  StreamSubscription<Uint8List>? _sub;

  AndroidUsbTransport._(this._port, this.label) {
    final s = _port.inputStream;
    if (s != null) {
      _sub = s.listen(_ctrl.add, onError: _ctrl.addError, onDone: () => _ctrl.close());
    }
  }

  static Future<AndroidUsbTransport> open(UsbDevice d, int baud) async {
    // CH343 (ESP32-S3-DevKit „COM“) ist CDC-ACM-kompatibel
    var type = '';
    if (d.vid == 0x1A86 && d.pid == 0x55D3) type = UsbSerial.CDC;
    if (d.vid == 0x303A) type = UsbSerial.CDC;
    final port = await d.create(type);
    if (port == null) throw Exception(tr('USB-Gerät wird nicht unterstützt'));
    if (!await port.open()) throw Exception(tr('USB-Zugriff verweigert oder Gerät belegt'));
    await port.setDTR(false);
    await port.setRTS(false);
    await port.setPortParameters(baud, UsbPort.DATABITS_8, UsbPort.STOPBITS_1, UsbPort.PARITY_NONE);
    return AndroidUsbTransport._(port, d.productName ?? 'USB');
  }

  @override
  Stream<Uint8List> get input => _ctrl.stream;

  @override
  Future<void> write(Uint8List data) => _port.write(data);

  @override
  Future<void> close() async {
    await _sub?.cancel();
    try {
      await _port.close();
    } catch (_) {}
    if (!_ctrl.isClosed) await _ctrl.close();
  }
}

// ---------------------------------------------------------------- Netzwerk (Orange Pi)
/// Der Pi reicht später jedes Modem als TCP-Port durch (A = 2021, B = 2022).
class TcpTransport implements Transport {
  final NetStream _s;
  @override
  final String label;
  final StreamController<Uint8List> _ctrl = StreamController<Uint8List>.broadcast();

  TcpTransport._(this._s, this.label) {
    _s.input.listen(_ctrl.add, onError: _ctrl.addError, onDone: () => _ctrl.close());
  }

  static Future<TcpTransport> open(String host, int port) async {
    final s = await netConnect(host, port);
    return TcpTransport._(s, '$host:$port');
  }

  @override
  Stream<Uint8List> get input => _ctrl.stream;

  @override
  Future<void> write(Uint8List data) async {
    _s.add(data);
    await _s.flush();
  }

  @override
  Future<void> close() => _s.close();
}
