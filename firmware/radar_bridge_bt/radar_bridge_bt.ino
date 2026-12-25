/*
 * ShadowSense ceiling radar node — DFRobot C1001 on a classic ESP32, Bluetooth SPP
 *
 * Target: a NORMAL ESP32 board (ESP32-WROOM-32 DevKit, Arduino board
 * "ESP32 Dev Module"), NOT an ESP32-S3. ESP32-S3 has BLE only and cannot run
 * Bluetooth Classic SPP. Flash this sketch to the ceiling board (board C).
 *
 * It reads the radar over UART2 at 5 Hz and writes the same 16-byte AA 55
 * radar frames the USB bridge uses to BluetoothSerial (SPP, slave). Pair the
 * laptop once with "ShadowSense-Radar" (PIN 1234 if Windows asks), then open
 * the outgoing Bluetooth COM port in the monitor as Radar port.
 *
 * On the laptop (Hardware mode):
 *   CSI port   = board B's USB COM port  (receiver.ino, CSI only)
 *   Radar port = Bluetooth outgoing COM port (e.g. COM6)
 *   Board A    = transmitter.ino (CSI AP), board B = receiver.ino (CSI only)
 *   No host software change is needed; SerialSource opens both ports.
 *
 * Wiring (classic ESP32):
 *   C1001 VIN -> board VIN/5V pin (board USB-powered)  C1001 GND -> GND
 *   C1001 TX  -> GPIO 16 (RX2, UART2 RX)           C1001 RX  -> GPIO 17 (TX2, UART2 TX)
 *   GPIO 16/17 are labelled RX2/TX2 on most classic ESP32 DevKit boards.
 *   These are NOT the ESP32-S3 pins: do not copy GPIO 4/5 from the S3 sketches.
 *   If your board does not break out GPIO 16/17, change the two constants below.
 *
 *   Power the radar from a regulated 5 V supply (5 V / 1 A USB adapter).
 *   Never 3V3. Put a 100 uF capacitor across the radar's 5 V and GND if the
 *   supply wires are long. Set INSTALL_HEIGHT_CM to the measured ceiling
 *   height (radar faces straight down, non-metal mount, nothing blocking it).
 *
 * Arduino IDE: Board = "ESP32 Dev Module". Serial Monitor = 115200 baud.
 * arduino-cli:
 *   arduino-cli compile --fqbn "esp32:esp32:esp32" firmware/radar_bridge_bt
 *   arduino-cli upload  --fqbn "esp32:esp32:esp32" -p COM5 firmware/radar_bridge_bt
 *
 * Pairing on Windows: Settings -> Bluetooth & devices -> Add device ->
 * "ShadowSense-Radar" (PIN 1234). Then More Bluetooth options -> COM Ports;
 * a port labelled "Outgoing" appears (number assigned by Windows, e.g. COM6).
 *
 * Library: DFRobot_HumanDetection (same as the other radar sketches).
 * Status: compiles clean with arduino-cli 1.6.1 / esp32 core 3.3.12 for
 * esp32:esp32:esp32 (2026-12-25). Not yet flashed or run on hardware.
 */

#include <BluetoothSerial.h>
#include <DFRobot_HumanDetection.h>

#if !defined(CONFIG_BT_ENABLED) || !defined(CONFIG_BLUEDROID_ENABLED)
#error "Bluetooth Classic is not enabled. Select a classic ESP32 board (ESP32 Dev Module), not ESP32-S3."
#endif

// ---- Bluetooth Classic SPP ------------------------------------------------
static const char *BT_DEVICE_NAME = "ShadowSense-Radar";
static const char *BT_PIN = "1234";  // legacy pairing PIN if Windows asks

// ---- Radar / UART2 (classic ESP32) ---------------------------------------
static const uint32_t RADAR_BAUD = 115200;
static const int RADAR_RX_PIN = 16;  // ESP32 GPIO16 (RX2) <- C1001 TX
static const int RADAR_TX_PIN = 17;  // ESP32 GPIO17 (TX2) -> C1001 RX
static const uint16_t INSTALL_HEIGHT_CM = 270;
static const uint32_t SAMPLE_MS = 200;       // 5 Hz, matches config.RADAR_RATE_HZ
static const uint32_t RADAR_RETRY_MS = 5000;

static const uint8_t MSG_RADAR = 0x02;

DFRobot_HumanDetection radar(&Serial2);
BluetoothSerial SerialBT;

static bool btReady = false;
static bool radarReady = false;
static uint32_t lastRadarAttempt = 0;
static uint32_t lastReport = 0;
static uint32_t lastSample = 0;
static uint32_t sentFrames = 0;
static uint16_t frameSeq = 0;

// ---------------------------------------------------------------------------
// ShadowSense frame writer (mirror of software/protocol.py and radar_bridge)
// ---------------------------------------------------------------------------
static uint16_t crc16Ccitt(const uint8_t *data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t b = 0; b < 8; b++) {
      crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
  }
  return crc;
}

static bool sendRadarFrame(bool presence, bool fall, uint8_t motion) {
  if (!btReady || !SerialBT.hasClient()) {
    return false;
  }

  uint32_t ms = millis();

  // Header (type, seq, length) + 7-byte radar payload = 12 bytes covered by CRC.
  uint8_t body[12];
  body[0] = MSG_RADAR;
  body[1] = (uint8_t)(frameSeq & 0xFF);
  body[2] = (uint8_t)(frameSeq >> 8);
  body[3] = 7;  // payload length, little endian
  body[4] = 0;
  body[5] = (uint8_t)(ms & 0xFF);
  body[6] = (uint8_t)((ms >> 8) & 0xFF);
  body[7] = (uint8_t)((ms >> 16) & 0xFF);
  body[8] = (uint8_t)((ms >> 24) & 0xFF);
  body[9] = presence ? 1 : 0;
  body[10] = fall ? 1 : 0;
  body[11] = motion;

  uint16_t crc = crc16Ccitt(body, sizeof(body));
  uint8_t frame[16];
  frame[0] = 0xAA;
  frame[1] = 0x55;
  memcpy(frame + 2, body, sizeof(body));
  frame[14] = (uint8_t)(crc & 0xFF);
  frame[15] = (uint8_t)(crc >> 8);

  if (SerialBT.write(frame, sizeof(frame)) != sizeof(frame)) {
    return false;
  }
  frameSeq++;
  sentFrames++;
  return true;
}

// ---------------------------------------------------------------------------
static void tryStartRadar() {
  lastRadarAttempt = millis();
  if (radar.begin() != 0) {
    Serial.println("# radar init failed: check 5V, common GND and TX/RX (GPIO16/17)");
    return;
  }

  // Without fall mode the module reports sleep-mode data and eFallState is
  // meaningless. This call is not optional.
  if (radar.configWorkMode(radar.eFallingMode) != 0) {
    Serial.println("# configWorkMode(eFallingMode) failed - retrying");
    return;
  }
  radar.dmInstallHeight(INSTALL_HEIGHT_CM);
  radarReady = true;
  Serial.printf("# radar ready height=%ucm\n", INSTALL_HEIGHT_CM);
}

void setup() {
  Serial.begin(115200);
  delay(200);

  // Classic ESP32 has three UARTs: Serial is USB debug, Serial2 is the radar.
  Serial2.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
  delay(300);  // the radar module boots slower than the ESP32

  btReady = SerialBT.begin(BT_DEVICE_NAME);
  if (btReady) {
    // Core 3.x signature: setPin(const char *pin, uint8_t pin_code_len), and
    // it must be called after begin() (as in the core's Legacy example).
    if (!SerialBT.setPin(BT_PIN, 4)) {
      Serial.println("# warning: legacy pairing PIN could not be set");
    }
    Serial.printf("# Bluetooth SPP '%s' ready (pair PIN %s)\n", BT_DEVICE_NAME, BT_PIN);
  } else {
    Serial.println("# Bluetooth SPP begin failed - check classic ESP32 board");
  }

  tryStartRadar();
  lastReport = millis();
}

void loop() {
  if (!radarReady) {
    if (millis() - lastRadarAttempt >= RADAR_RETRY_MS) {
      tryStartRadar();
    }
  } else if (millis() - lastSample >= SAMPLE_MS) {
    lastSample = millis();

    // Three short UART transactions at 5 Hz. Keep the order stable and do not
    // call these from an ISR.
    uint16_t presence = radar.dmHumanData(radar.eExistence);
    uint16_t motion = radar.dmHumanData(radar.eMotion);
    uint16_t fall = radar.getFallData(radar.eFallState);

    uint8_t motion8 = motion > 255 ? 255 : (uint8_t)motion;
    sendRadarFrame(presence != 0, fall == 1, motion8);
  }

  if (millis() - lastReport >= 5000) {
    lastReport = millis();
    Serial.printf("# bt=%s client=%d name=%s radar=%d sent=%lu seq=%u\n",
                  btReady ? "ready" : "down",
                  (btReady && SerialBT.hasClient()) ? 1 : 0,
                  BT_DEVICE_NAME,
                  radarReady ? 1 : 0,
                  (unsigned long)sentFrames,
                  (unsigned)frameSeq);
  }
}
