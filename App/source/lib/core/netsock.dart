import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:web_socket_channel/web_socket_channel.dart';

/// Eine Datenverbindung zur Node: TCP oder – im Browser, der kein TCP kann – WebSocket.
/// Die Node reicht ihre Ports dafür unter http://NODE/ws/<port> durch.
class NetStream {
  final Stream<Uint8List> input;
  final void Function(List<int> data) add;
  final Future<void> Function() flush;
  final Future<void> Function() close;
  NetStream(this.input, this.add, this.flush, this.close);
}

Future<NetStream> netConnect(String host, int port, {Duration timeout = const Duration(seconds: 5)}) async {
  if (kIsWeb) {
    // Die Web-App kommt immer von der Node selbst – deren Adresse gilt, nicht die Einstellung.
    final base = Uri.base;
    final uri = Uri(scheme: base.scheme == 'https' ? 'wss' : 'ws', host: base.host, port: base.port, path: '/ws/$port');
    final ch = WebSocketChannel.connect(uri);
    await ch.ready.timeout(timeout);
    final input = ch.stream.map<Uint8List>((m) => m is String ? Uint8List.fromList(utf8.encode(m)) : Uint8List.fromList((m as List).cast<int>()));
    return NetStream(input, (d) => ch.sink.add(Uint8List.fromList(d)), () async {}, () async {
      try {
        await ch.sink.close();
      } catch (_) {}
    });
  }
  final s = await Socket.connect(host, port, timeout: timeout);
  s.setOption(SocketOption.tcpNoDelay, true);
  return NetStream(s, s.add, s.flush, () async {
    try {
      await s.close();
    } catch (_) {}
    s.destroy();
  });
}
