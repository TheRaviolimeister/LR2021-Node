import 'dart:io' as io;

import 'package:flutter/foundation.dart' show kIsWeb;

/// Betriebssystem – im Browser (Web-App von der Node) gibt es kein dart:io-Platform.
class Plat {
  static bool get web => kIsWeb;
  static bool get isAndroid => !kIsWeb && io.Platform.isAndroid;
  static bool get isIOS => !kIsWeb && io.Platform.isIOS;
  static bool get isWindows => !kIsWeb && io.Platform.isWindows;
  static bool get isLinux => !kIsWeb && io.Platform.isLinux;
  static bool get isMacOS => !kIsWeb && io.Platform.isMacOS;
  static bool get isDesktop => isWindows || isLinux || isMacOS;
  static bool get isMobile => isAndroid || isIOS;
  static String get sep => kIsWeb ? '/' : io.Platform.pathSeparator;
}
