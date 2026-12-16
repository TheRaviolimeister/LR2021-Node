import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:lr2021_app/core/modem.dart';
import 'package:lr2021_app/core/regulatory.dart';
import 'package:lr2021_app/geo/nmea.dart';
import 'package:lr2021_app/mesh/meshtastic.dart';
import 'package:lr2021_app/state/models.dart';
import 'package:lr2021_app/ui/i2c_section.dart';

void main() {
  test('I²C: Adresse lesen, Messwerte anzeigen', () {
    expect(parseI2cAddr('0x3C'), 0x3C);
    expect(parseI2cAddr(' 3c '), 0x3C);
    expect(parseI2cAddr('76'), 0x76);
    expect(parseI2cAddr('0x78'), null);
    expect(parseI2cAddr('xyz'), null);
    expect(i2cAddr(8), '0x08');
    expect(i2cValues({'temp': 21.26, 'hum': 48.4, 'press': 1013.2}, const {}), '21.3 °C · 48 % · 1013 hPa');
    expect(i2cValues({'value': 12.345}, const {'unit': 'kg', 'digits': 2}), '12.35 kg');
  });
  test('FeInfo: Rauschen am Standort, ältere Firmware', () {
    final b = ByteData(24);
    void i16(int o, double v) => b.setInt16(o, (v * 10).round(), Endian.little);
    // ohne Frontend: -94,4 dBm bei 125 kHz, Eigenrauschen -117 dBm
    i16(22, -94.4);
    var f = FeInfo.parse(b.buffer.asUint8List())!;
    expect(f.present, false);
    expect(f.rxBoost, false);
    expect(f.siteNoiseDb(125000)!, closeTo(22.6, 0.2));
    // mit Frontend, ruhig: -118 dBm bei 250 kHz, Boost an
    b.setUint8(0, 1);
    i16(4, -118);
    i16(6, -113);
    b.setUint8(21, 1);
    f = FeInfo.parse(b.buffer.asUint8List())!;
    expect(f.rxBoost, true);
    expect(f.siteNoiseDb(250000)!, lessThan(0.1));
    f = FeInfo.parse(b.buffer.asUint8List(0, 21))!;
    expect(f.rxBoost, null);
    expect(f.siteNoiseDb(250000), null);
  });
  test('NMEA GGA', () {
    final f = NmeaParser().feed(r'$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47')!;
    expect(f.lat, closeTo(48.1173, 1e-4));
    expect(f.lon, closeTo(11.516667, 1e-4));
    expect(f.alt, closeTo(545.4, 1e-6));
    expect(NmeaParser().feed(r'$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*48'), isNull);
  });

  test('Meshtastic-Frequenzen wie Firmware', () {
    expect(mtFrequency(mtRegion868, 250000, 'LongFast'), 869525000);
    expect(mtFrequency(mtRegion433, 250000, 'LongFast'), 433875000);
    expect(mtFrequency(mtRegion433, 250000, 'MediumFast'), 433125000);
    expect(mtFrequency(mtRegion868, 125000, 'LongModerate'), 869462500);
  });

  test('Leistungsgrenzen', () {
    expect(powerLimit(869525000, bwHz: 250000, licensed: false).maxDbm, 22);
    expect(powerLimit(868100000, bwHz: 125000, licensed: false).maxDbm, 14);
    expect(powerLimit(433875000, bwHz: 125000, licensed: false).maxDbm, 10);
    expect(powerLimit(433875000, bwHz: 125000, licensed: true).maxDbm, 22);
    expect(powerLimit(869525000, bwHz: 250000, licensed: true).maxDbm, 22);
    expect(powerLimit(435000000, licensed: false).allowed, isFalse);
    expect(powerLimit(433875000, bwHz: 125000, licensed: false, antennaGainDbi: 5.15).maxDbm, 7);
    // LR-Funk-Standardkanal liegt im lizenzfreien Teil (10 dBm) und im 70-cm-Band (mit Lizenz voll)
    expect(powerLimit(433650000, bwHz: 125000, licensed: false).maxDbm, 10);
    expect(powerLimit(433650000, bwHz: 125000, licensed: true).maxDbm, 22);
  });

  test('LR-Funk-Standardkanal 433,650 MHz, alter Standard wird einmal umgestellt', () {
    expect(Settings().lrCfg.freqHz, 433650000);
    final old = loraToJson(LoraCfg(freqHz: 433875000, bwHz: 125000, sf: 9, cr: 5, sync: 0x12, powerDbm: 10, preamble: 8));
    expect((Settings()..load({'lr': old})).lrCfg.freqHz, 433650000);
    // nach der Umstellung bleibt eine bewusst gewählte 433,875 MHz erhalten
    expect((Settings()..load({'lr': old, 'lrMig': 1})).lrCfg.freqHz, 433875000);
    final own = loraToJson(LoraCfg(freqHz: 434400000, bwHz: 125000, sf: 9, cr: 5, sync: 0x12, powerDbm: 10, preamble: 8));
    expect((Settings()..load({'lr': own})).lrCfg.freqHz, 434400000);
  });
}
