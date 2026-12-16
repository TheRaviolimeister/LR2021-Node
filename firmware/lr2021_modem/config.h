// LR2021 Modem-Firmware – Konfiguration
// Eine Firmware für beide ESP32. Die Rolle wird beim Kompilieren gewählt:
//   MODEM_ROLE_A  -> ESP32 A, LR2021 HF (Core2021-HF, 850–930 MHz + 2,4 GHz)
//   MODEM_ROLE_B  -> ESP32 B, LR2021 LF (Core2021-LF, 410–510 MHz + 2,4 GHz)
#pragma once
#include <stdint.h>

#define FW_VERSION_MAJOR 1
#define FW_VERSION_MINOR 2
#define FW_VERSION_PATCH 4

#if !defined(MODEM_ROLE_A) && !defined(MODEM_ROLE_B)
  #define MODEM_ROLE_A
#endif

// ---------------------------------------------------------------------------
// Pinbelegung laut Verdrahtungsplan (Schritt 3 / Schritt 4)
// ---------------------------------------------------------------------------
#if defined(MODEM_ROLE_A)
  #define MODEM_ROLE_CHAR   'A'
  #define MODEM_BAND_ID     1           // 1 = HF-Modul (868)
  #define PIN_LR_CS         17
  #define PIN_LR_IRQ        4           // LR2021 DIO11
  #define PIN_LR_RST        6
  #define PIN_LR_BUSY       5
  #define PIN_LR_MISO       7
  #define PIN_LR_MOSI       15
  #define PIN_LR_SCK        16
  // erlaubter Sub-GHz-Bereich des Moduls (Hz)
  #define SUBGHZ_MIN_HZ     850000000UL
  #define SUBGHZ_MAX_HZ     930000000UL
  // Startkonfiguration: Meshtastic EU_868 LongFast (nur Empfangsbereit, sendet nicht von selbst)
  #define DEF_FREQ_HZ       869525000UL
  #define DEF_BW_HZ         250000UL
  #define DEF_SF            11
  #define DEF_CR            5
  #define DEF_SYNC          0x2B
  #define DEF_POWER_DBM     14
  #define DEF_PREAMBLE      16
  // 868-MHz-Frontend SE2435L (PA bis 1 W, LNA mit Bypass) auf der Trägerplatine ab v1.3.
  // Wird beim Start erkannt: CSD hat dort 10k nach GND, mit internem Pull-up liest der Pin LOW.
  #define PIN_FE_CSD        42          // Frontend an (LOW = Schlaf)
  #define PIN_FE_CPS        41          // HIGH = LNA an, LOW = Bypass
  #define PIN_FE_CTX        40          // HIGH = Senden über den PA
#else
  #define MODEM_ROLE_CHAR   'B'
  #define MODEM_BAND_ID     2           // 2 = LF-Modul (433)
  #define PIN_LR_CS         18
  #define PIN_LR_IRQ        10          // LR2021 DIO11
  #define PIN_LR_RST        7
  #define PIN_LR_BUSY       15
  #define PIN_LR_MISO       6
  #define PIN_LR_MOSI       16
  #define PIN_LR_SCK        17
  #define SUBGHZ_MIN_HZ     410000000UL
  #define SUBGHZ_MAX_HZ     510000000UL
  // Startkonfiguration: 433,875 MHz, 125 kHz, SF9 (frei änderbar)
  #define DEF_FREQ_HZ       433875000UL
  #define DEF_BW_HZ         125000UL
  #define DEF_SF            9
  #define DEF_CR            5
  #define DEF_SYNC          0x12
  #define DEF_POWER_DBM     10
  #define DEF_PREAMBLE      8
  #define PIN_FE_CSD        -1          // kein Frontend am 433-MHz-Modul
  #define PIN_FE_CPS        -1
  #define PIN_FE_CTX        -1
#endif

// Frontend-Kennwerte (SE2435L-Datenblatt 860–870 MHz, VCC 4,7 V) und Steckfilter (SAW 868–870 MHz).
// Die Leistung in SET_LORA/SET_FSK gilt mit Frontend an der Antennenbuchse; die Firmware rechnet sie
// auf den LR2021-Pegel um. Richtwerte – bei Bedarf mit einem Messgerät nachstellen.
#define FE_PA_GAIN_DB       26          // Kleinsignal-Verstärkung des PA
#define FE_LNA_GAIN_DB      16
#define FE_BYPASS_LOSS_DB   2
#define FE_FILTER_LOSS_DB   3           // Steckfilter zwischen Modul und Frontend
#define FE_OUT_MAX_DBM      30          // Hardware-Maximum an der Antennenbuchse
#define FE_DRIVE_MAX_DBM    8           // LR2021-Pegel höchstens (TR-Eingang des SE2435L: max. +10 dBm)
#define FE_LEGAL_CAP        1           // EU-SRD-Grenzen immer einhalten (ERP, Antenne bis 2,15 dBi)
#define FE_FREQ_TOL_HZ      40000UL     // Toleranz an den Bandgrenzen für die Quarzkorrektur der App
// Empfangs-Automatik (Sub-GHz, beide Module): Rauschboden jede Minute messen, LNA und Rx-Boost danach stellen
#define RX_AUTO_PERIOD_MS   60000UL
#define RX_AUTO_FIRST_MS    1500UL      // erste Messung nach dem Einstellen einer Frequenz
#define RX_LNA_ON_DB        1.0f        // LNA an, wenn er den Empfang um mehr als so viel dB verbessert ...
#define RX_LNA_OFF_DB       0.3f        // ... und aus, wenn er weniger bringt
#define RX_OVERLOAD_DBM     -80.0f      // Rauschen/Störer am LR2021 darüber: LNA aus (Übersteuerung droht)
#define RX_CHIP_NF_DB       6.0f        // Rauschzahl des LR2021 (Sub-GHz, ohne Boost)
#define RX_BOOST_ON_DB      4.0f        // Rx-Boost an, wenn das Rauschen weniger als so viel über dem Eigenrauschen liegt
#define RX_BOOST_OFF_DB     6.0f
// Kalibrierung: Die vier Kennwerte oben sind nur die Startwerte. Gemessene Werte (0,1 dB genau) werden per
// FE_SET übertragen und im Flash gespeichert. Erlaubte Bereiche in 0,1 dB (Plausibilität, Tippfehler abfangen).
// Der LR2021-Pegel bleibt in jedem Fall <= FE_DRIVE_MAX_DBM, die gesetzliche Grenze wird immer angewendet.
#define FE_CAL_PA_MIN10     150
#define FE_CAL_PA_MAX10     320
#define FE_CAL_LNA_MIN10    50
#define FE_CAL_LNA_MAX10    220
#define FE_CAL_BYP_MIN10    0
#define FE_CAL_BYP_MAX10    60
#define FE_CAL_FILT_MIN10   0
#define FE_CAL_FILT_MAX10   80

// Firmware-Update über die Modem-Verbindung (OTA in den freien App-Slot der Partitionstabelle)
#define OTA_CHUNK_MAX       256         // Nutzdaten je OTA_DATA
#define OTA_IDLE_TIMEOUT_MS 30000UL     // keine OTA-Daten so lange -> Update abbrechen, Funk wieder an
#define OTA_MIN_MAJOR       1           // ältere Firmware (ohne OTA/Frontend-Steuerung) wird nicht angenommen
#define OTA_MIN_MINOR       2
#define OTA_CONFIRM_MS      120000UL    // neue Firmware: bis dahin muss ein gültiger Rahmen kommen, sonst zurück

// 2,4-GHz-Bereich (beide Module)
#define HF24_MIN_HZ         2400000000UL
#define HF24_MAX_HZ         2500000000UL

// ---------------------------------------------------------------------------
// Verbindung zum Orange Pi (UART1) und USB-Konsole (UART0)
// ---------------------------------------------------------------------------
#define PIN_HOST_RX         1           // ESP32 RX  <- Pi TX
#define PIN_HOST_TX         2           // ESP32 TX  -> Pi RX
// 500000 statt 460800: Der UART des Orange Pi Zero 2W (H618) hat 24 MHz und nur ganzzahlige Teiler
// (24 MHz / 16 / n) – 460800 würde dort zu 500000 (+8,5 %) und nichts käme an.
// 500000 ist auf beiden Seiten exakt (ESP32-S3: 80 MHz / 160, H618: 24 MHz / 16 / 3).
#define HOST_BAUD           500000
#define USB_BAUD            115200

// SPI-Takt zum LR2021. 4 MHz ist auf Lochraster mit Lackdraht sicher.
#define LR_SPI_HZ           4000000

// Status-LED (WS2812 auf dem DevKitC-1, je nach Board-Version GPIO48 oder GPIO38)
#define PIN_RGB_LED         48
#define LED_BRIGHTNESS      12

// Sicherheit: Grenzwerte, die ab Werk gelten (per Befehl änderbar, im Flash speicherbar)
#define DEF_ALLOW_SUBGHZ_TX 1
#define DEF_ALLOW_24_TX     0           // 2,4 GHz Senden aus, bis Antennen dran sind
#define DEF_MAX_PWR_SUBGHZ  22
#define DEF_MAX_PWR_24      12
#define DEF_DUTY_PERMILLE   0           // 0 = keine Begrenzung, 10 = 1 % pro Stunde

#define TX_QUEUE_LEN        8
#define CAD_TIMEOUT_MS      500
#define TX_TIMEOUT_MARGIN   1.5f        // TX-Watchdog: Faktor auf die berechnete Sendezeit
