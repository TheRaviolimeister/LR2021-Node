// Meldungen der ESP32-Firmware (deutsch) für die englische Oberfläche. %s = eingesetzter Wert, gleiche Reihenfolge.
import 'i18n.dart';

const _fw = <String, String>{
  '868-MHz-Frontend erkannt (PA bis %s dBm, LNA %s, Kalibrierung %s: PA %s, Filter %s, LNA %s, Bypass %s dB)':
      '868 MHz front end found (PA up to %s dBm, LNA %s, calibration %s: PA %s, filter %s, LNA %s, bypass %s dB)',
  'LR2021 Init fehlgeschlagen, RadioLib-Code %s': 'LR2021 init failed, RadioLib code %s',
  'Frontend: %s dBm bei %s MHz nicht erlaubt, sende mit %s dBm': 'Front end: %s dBm at %s MHz not permitted, transmitting with %s dBm',
  'LR2021 BUSY (GPIO%s) bleibt HIGH nach Reset (RST=GPIO%s). BUSY-Leitung, RST-Leitung oder 3,3 V zum Modul pruefen.':
      'LR2021 BUSY (GPIO%s) stays HIGH after reset (RST=GPIO%s). Check the BUSY line, the RST line or 3.3 V to the module.',
  'LR2021 Reset ok: BUSY war %s waehrend Reset, nach %s ms LOW': 'LR2021 reset ok: BUSY was %s during reset, LOW after %s ms',
  'LBT: Kanalprüfung fehlgeschlagen (%s), sende trotzdem': 'LBT: channel check failed (%s), transmitting anyway',
  'startTransmit Fehler %s': 'startTransmit error %s',
  'Empfangsfehler %s (%s weitere unterdrückt)': 'Receive error %s (%s more suppressed)',
  'TX-Ende nach %s ms (berechnet %s): Flags=%s Chipfehler=%s, %s Fehl-IRQs, Quelle %s':
      'TX end after %s ms (calculated %s): flags=%s chip error=%s, %s false IRQs, source %s',
  'TX ok nach %s ms (berechnet %s), %s Fehl-IRQs ignoriert': 'TX ok after %s ms (calculated %s), %s false IRQs ignored',
  'IRQ-Leitung (DIO11 -> GPIO%s) meldete nichts, Ereignis per SPI erkannt.': 'IRQ line (DIO11 -> GPIO%s) reported nothing, event detected via SPI.',
  'TX-Zeitüberschreitung (IRQ kam nicht)': 'TX timeout (no IRQ)',
  'Rx-Boost stellen: Fehler %s': 'Setting the RX boost: error %s',
  'Frontend: LNA %s (Rauschen am LR2021 mit LNA %s, ohne %s dBm, Gewinn durch LNA %s dB)':
      'Front end: LNA %s (noise at the LR2021 with LNA %s, without %s dBm, gain from the LNA %s dB)',
  'Empfang: Rx-Boost %s (Rauschen am LR2021 %s dBm, %s dB über dem Eigenrauschen)':
      'Receiver: RX boost %s (noise at the LR2021 %s dBm, %s dB above its own noise)',
  'Frontend-Kalibrierung: PA %s, Filter %s, LNA %s, Bypass %s dB': 'Front end calibration: PA %s, filter %s, LNA %s, bypass %s dB',
  'App-Slot %s (neu, wartet auf Bestaetigung)': 'App slot %s (new, waiting for confirmation)',
  'App-Slot %s': 'App slot %s',
  'Neue Firmware bestaetigt (%s)': 'New firmware confirmed (%s)',
  'Neue Firmware nicht bestaetigt, zurueck zur vorherigen': 'New firmware not confirmed, back to the previous one',
  'Firmware-Update: %s Bytes in den App-Slot (%s Bytes)': 'Firmware update: %s bytes into the app slot (%s bytes)',
  'Firmware-Update abgebrochen (Status %s)': 'Firmware update cancelled (status %s)',
  'Firmware-Update abgebrochen (keine Daten)': 'Firmware update cancelled (no data)',
  'Firmware-Update abgebrochen': 'Firmware update cancelled',
  'Firmware-Update geprueft, Neustart': 'Firmware update checked, restarting',
  'Firmware-Update fehlgeschlagen (Status %s, Fehler %s)': 'Firmware update failed (status %s, error %s)',
  'an': 'on',
  'aus': 'off',
  'automatisch': 'automatic',
  'gespeichert': 'stored',
  'Werkswerte': 'factory values',
};

final List<(RegExp, List<String>)> _patterns = [
  for (final e in _fw.entries)
    if (e.key.contains('%s')) (RegExp('^${e.key.split('%s').map(RegExp.escape).join('(.*?)')}\$', dotAll: true), e.value.split('%s'))
];

/// Meldung der Firmware in der Sprache der App.
String fwText(String s) {
  if (!L.en) return s;
  final fixed = _fw[s];
  if (fixed != null) return fixed;
  for (final (re, parts) in _patterns) {
    final m = re.firstMatch(s);
    if (m == null) continue;
    final b = StringBuffer(parts.first);
    for (var i = 1; i < parts.length; i++) {
      b
        ..write(_fw[m.group(i)] ?? m.group(i))
        ..write(parts[i]);
    }
    return b.toString();
  }
  return s;
}
