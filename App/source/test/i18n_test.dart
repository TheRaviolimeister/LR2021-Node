import 'package:flutter_test/flutter_test.dart';
import 'package:lr2021_app/fw_texts.dart';
import 'package:lr2021_app/i18n.dart';
import 'package:lr2021_app/i18n_en.dart';

void main() {
  test('Sprache: Englisch Standard, Deutsch umschaltbar, Platzhalter', () {
    L.lang = 'en';
    expect(tr('Einstellungen'), 'Settings');
    expect(tr('Ziel: {0}', ['Heltec']), 'Target: Heltec');
    expect(tr('gibt es nicht'), 'gibt es nicht'); // fehlende Übersetzung -> deutsch
    L.lang = 'de';
    expect(tr('Einstellungen'), 'Einstellungen');
    expect(tr('Ziel: {0}', ['Heltec']), 'Ziel: Heltec');
    L.lang = 'en';
  });

  test('Meldungen der Firmware', () {
    L.lang = 'en';
    expect(fwText('Frontend: LNA aus (Rauschen am LR2021 mit LNA -92.1, ohne -99.4 dBm, Gewinn durch LNA 0.2 dB)'),
        'Front end: LNA off (noise at the LR2021 with LNA -92.1, without -99.4 dBm, gain from the LNA 0.2 dB)');
    expect(fwText('Firmware-Update abgebrochen (Status 3)'), 'Firmware update cancelled (status 3)');
    expect(fwText('TX-Zeitüberschreitung (IRQ kam nicht)'), 'TX timeout (no IRQ)');
    expect(fwText('etwas anderes'), 'etwas anderes');
    L.lang = 'de';
    expect(fwText('Rx-Boost stellen: Fehler -707'), 'Rx-Boost stellen: Fehler -707');
    L.lang = 'en';
  });

  test('Übersetzungen haben dieselben Platzhalter', () {
    final re = RegExp(r'\{\d+\}');
    for (final e in enTexts.entries) {
      final a = re.allMatches(e.key).map((m) => m.group(0)).toSet();
      final b = re.allMatches(e.value).map((m) => m.group(0)).toSet();
      // englisch darf einen Platzhalter weglassen (z. B. deutsche Pluralendung), aber keinen neuen erfinden
      expect(b.difference(a), isEmpty, reason: e.key);
    }
  });
}
