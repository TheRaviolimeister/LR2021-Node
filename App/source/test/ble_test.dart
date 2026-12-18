// Bluetooth Low Energy zur Node: App-Seite gegen eine simulierte Node (Brücke wie serialbridge.py).
import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:lr2021_app/core/ble_transport.dart';
import 'package:lr2021_app/core/node_serial.dart';
import 'package:universal_ble/universal_ble.dart';

const _dev = 'AA:BB:CC:DD:EE:01';

/// Simulierte Node: nimmt Schreibvorgänge auf RX an, antwortet wie die Brücke in Stücken bis MTU-3 auf TX.
class FakeNode extends UniversalBlePlatform {
  final int mtu;
  final List<int> rxLens = [];
  final List<int> _in = [];
  final List<List<int>> frames = [];
  bool notifying = false;
  int maxNotify = 0;
  FakeNode(this.mtu);

  void _send(List<int> bytes) {
    for (var i = 0; i < bytes.length; i += mtu - 3) {
      final end = i + mtu - 3 < bytes.length ? i + mtu - 3 : bytes.length;
      final chunk = Uint8List.fromList(bytes.sublist(i, end));
      if (chunk.length > maxNotify) maxNotify = chunk.length;
      scheduleMicrotask(() => updateCharacteristicValue(_dev, bleTx, chunk, null, serviceId: bleService));
    }
  }

  void sendFrame(int ch, List<int> body) => _send([ch, ...body, 0]);

  @override
  Future<void> writeValue(String deviceId, String service, String characteristic, Uint8List value, BleOutputProperty p) async {
    expect(BleUuidParser.compareStrings(characteristic, bleRx), isTrue);
    rxLens.add(value.length);
    for (final b in value) {
      if (b != 0) {
        _in.add(b);
        continue;
      }
      if (_in.isEmpty) continue;
      final fr = List<int>.from(_in);
      _in.clear();
      frames.add(fr);
      if (fr[0] == 0x7F && fr.length > 1 && fr[1] == 0x50) sendFrame(0x7F, [0x70, 0x32]); // Pong, Brücke 2
      if (fr[0] == 4) sendFrame(4, utf8.encode(jsonEncode({'op': 'echo', 'data': 'x' * 3000})));
    }
  }

  @override
  Future<AvailabilityState> getBluetoothAvailabilityState() async => AvailabilityState.poweredOn;
  @override
  Future<void> startScan({ScanFilter? scanFilter, PlatformConfig? platformConfig}) async {
    expect(scanFilter?.withServices.map((s) => s.toLowerCase()), contains(bleService));
    scheduleMicrotask(() => updateScanResult(BleDevice(deviceId: _dev, name: 'RavCom-6AEC', services: [bleService])));
  }

  @override
  Future<void> stopScan() async {}
  @override
  Future<bool> isScanning() async => false;
  @override
  Future<List<BleDevice>> getSystemDevices(List<String>? withServices) async => [];
  @override
  Future<void> connect(String deviceId, {bool autoConnect = false, Duration? connectionTimeout, ConnectionPlatformConfig? platformConfig}) async {
    scheduleMicrotask(() => updateConnection(deviceId, true));
  }

  @override
  Future<void> disconnect(String deviceId) async => scheduleMicrotask(() => updateConnection(deviceId, false));
  @override
  Future<List<BleService>> discoverServices(String deviceId, bool withDescriptors, {DiscoverServicesPlatformConfig? platformConfig}) async => [
        BleService(bleService, [
          BleCharacteristic(bleRx, [CharacteristicProperty.write, CharacteristicProperty.writeWithoutResponse], []),
          BleCharacteristic(bleTx, [CharacteristicProperty.notify], []),
        ]),
      ];
  @override
  Future<void> setNotifiable(String deviceId, String service, String characteristic, BleInputProperty p) async {
    notifying = p != BleInputProperty.disabled;
  }

  @override
  Future<int> requestMtu(String deviceId, int expectedMtu) async => mtu;
  @override
  Future<BleConnectionState> getConnectionState(String deviceId) async => BleConnectionState.connected;
  @override
  Future<bool> enableBluetooth() async => true;
  @override
  Future<bool> disableBluetooth() async => false;
  @override
  Future<bool> isPaired(String deviceId) async => true;
  @override
  Future<bool> pair(String deviceId) async => true;
  @override
  Future<void> unpair(String deviceId) async {}
  @override
  Future<int> readRssi(String deviceId) async => -50;
  @override
  Future<void> requestConnectionPriority(String deviceId, BleConnectionPriority priority) async {}
  @override
  Future<BleDevice> requestDevice({ScanFilter? scanFilter, PickerPlatformConfig? platformConfig}) => throw UnimplementedError();
  @override
  Future<Uint8List> readValue(String deviceId, String service, String characteristic, {Duration? timeout}) =>
      throw UnimplementedError();
  @override
  Future<Uint8List> readDescriptorValue(String deviceId, String service, String characteristic, String descriptor, {Duration? timeout}) =>
      throw UnimplementedError();
  @override
  Future<void> writeDescriptorValue(String deviceId, String service, String characteristic, String descriptor, Uint8List value) =>
      throw UnimplementedError();
}

void main() {
  for (final mtu in [23, 185]) {
    test('BLE zur Node: Suche, Brücke, Modem-Rahmen und Postfach (MTU $mtu)', () async {
      final node = FakeNode(mtu);
      UniversalBle.setInstance(node);
      bleForceSupported = true;
      final ports = await scanBleNodes(time: const Duration(milliseconds: 50));
      expect(ports, hasLength(1));
      expect(ports.first.id.toLowerCase(), '$blePrefix$_dev'.toLowerCase());
      expect(ports.first.label, startsWith('RavCom-6AEC'));

      final link = await NodeSerialLink.open(ports.first, bluetooth: true);
      expect(link.bridgeVersion, '2');
      expect(node.notifying, isTrue);
      expect(link.hasBox, isTrue);

      // Modem A: ein langer Rahmen geht in Stücken bis MTU-3 hinaus und kommt bei der Node ganz an
      final a = await NodeSerialLink.channel(ports.first, 'A', bluetooth: true);
      final frame = Uint8List.fromList([for (var i = 0; i < 400; i++) 1 + i % 250, 0]);
      await a.write(frame);
      expect(node.rxLens.every((n) => n <= mtu - 3), isTrue);
      expect(node.frames.last, [1, ...frame.sublist(0, 400)]);

      // Postfach: lange Antwortzeile kommt in vielen Benachrichtigungen und wird wieder zusammengesetzt
      link.useBox();
      final line = link.boxLines.first;
      await link.sendBox('{"op":"hello"}');
      final got = jsonDecode(await line.timeout(const Duration(seconds: 2))) as Map;
      expect(got['op'], 'echo');
      expect((got['data'] as String).length, 3000);
      expect(node.maxNotify, mtu - 3);

      await a.close();
      await link.releaseBox();
      expect(link.closed, isTrue);
    });
  }
}
