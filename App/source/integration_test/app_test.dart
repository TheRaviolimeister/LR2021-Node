// Smoke test on a real device or simulator (used for iOS in CI): start the app, connect both modems in demo
// mode, open every page and the Bluetooth search. Each page stays visible for a few seconds so that screenshots
// can be taken from outside.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:lr2021_app/core/transport.dart';
import 'package:lr2021_app/main.dart';
import 'package:lr2021_app/state/app.dart';

Future<void> _hold(WidgetTester tester, String name, {int seconds = 4}) async {
  // ignore: avoid_print
  print('PAGE $name');
  for (var i = 0; i < seconds * 4; i++) {
    await tester.pump(const Duration(milliseconds: 250));
  }
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('all pages open without errors', (tester) async {
    final errors = <String>[];
    final old = FlutterError.onError;
    FlutterError.onError = (d) {
      errors.add(d.exceptionAsString());
      old?.call(d);
    };
    await app.init();
    await tester.pumpWidget(const Lr2021App());
    await _hold(tester, 'start');

    // iPhone: Bluetooth must be offered (BLE to the node)
    // ignore: avoid_print
    print('TRANSPORTS ${availableTransportKinds.map((k) => k.name).join(',')}');

    for (final s in app.slots) {
      app.setKind(s, TransportKind.demo);
      await app.connect(s);
    }
    await _hold(tester, 'demo connected');

    const icons = [Icons.forum_outlined, Icons.hub_outlined, Icons.map_outlined, Icons.settings_input_antenna_outlined,
      Icons.terminal_outlined, Icons.tune_outlined];
    const names = ['chat', 'nodes', 'map', 'radio', 'monitor', 'settings'];
    for (var i = 0; i < icons.length; i++) {
      final f = find.byIcon(icons[i]);
      if (f.evaluate().isNotEmpty) {
        await tester.tap(f.first);
      }
      await _hold(tester, names[i], seconds: i == 2 ? 6 : 4);
    }

    // Radio page: switch modem A to Bluetooth and search (the simulator has no Bluetooth: must not crash)
    await tester.tap(find.byIcon(Icons.settings_input_antenna_outlined).first);
    await _hold(tester, 'radio again', seconds: 2);
    if (availableTransportKinds.contains(TransportKind.bluetooth)) {
      app.setKind(app.a, TransportKind.bluetooth);
      await app.refreshPorts(app.a);
      // ignore: avoid_print
      print('BLE ports ${app.a.ports.length} error ${app.a.error}');
      app.changed();
      await _hold(tester, 'bluetooth search');
    }
    FlutterError.onError = old;
    // ignore: avoid_print
    print('ERRORS ${errors.length}');
    for (final e in errors) {
      // ignore: avoid_print
      print('ERROR $e');
    }
    expect(errors.where((e) => !e.contains('overflowed')), isEmpty);
  });
}
