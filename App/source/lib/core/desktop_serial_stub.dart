import 'transport.dart';

/// Im Browser gibt es keine seriellen Anschlüsse.
Future<List<PortChoice>> listDesktopPorts() async => const [];

Future<Transport> openDesktopSerial(String name, int baud) async => throw UnsupportedError('serial');
