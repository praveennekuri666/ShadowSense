/*
 * ShadowSense ceiling radar node — DFRobot C1001 on a classic ESP32
 *
 * Target: a NORMAL ESP32 board (ESP32-WROOM-32 DevKit, "ESP32 Dev Module"),
 * NOT an ESP32-S3. It reads the radar over UART2 and broadcasts the same
 * 16-byte AA 55 radar frames the USB bridge uses on UDP port 5556 at 5 Hz.
 *
 * Two ways to use the frames (see docs/wiring.md, "Option C — ceiling radar"):
 *
 *   1. To the receiver (recommended, no laptop changes)
 *      Keep WIFI_SSID = "ShadowSense-AP" and WIFI_PASS = "shadowsense".
 *      Board A's SoftAP already runs on channel 6. Board B runs
 *      firmware/receiver_merged with USE_LOCAL_RADAR = false; it listens on
 *      UDP 5556 and relays CSI + radar on its single USB cable to the laptop.
 *
 *   2. Directly to the laptop (ceiling -> home Wi-Fi -> laptop, no board B relay)
 *      Create wifi_config.h in this folder (see wifi_config.example.h) with
 *      your 2.4 GHz SSID/password and the laptop's IPv4 address as
 *      SHADOWSENSE_RADAR_TARGET_IP ("" = subnet broadcast). On the laptop,
 *      allow UDP 5556 through Windows Firewall on the private profile, then
 *      choose Hardware mode with Radar port = "Wi-Fi radar (UDP 5556)".
 *
 * Wiring (classic ESP32):
 *   C1001 VIN -> board VIN/5V pin (board USB-powered)  C1001 GND -> GND
 *   C1001 TX  -> GPIO 16 (RX2, UART2 RX)           C1001 RX  -> GPIO 17 (TX2, UART2 TX)
 *   GPIO 16/17 are labelled RX2/TX2 on most classic ESP32 DevKit boards.
 *   These are NOT the ESP32-S3 pins: do not copy GPIO 4/5 from the S3 sketches.
 *   If your board does not break out GPIO 16/17, change the two constants below.
 *
 *   Power the radar from a regulated 5 V supply (5 V / 1 A). Never 3V3.
 *   Put a 100 uF capacitor across the radar's 5 V and GND if the supply is long.
 *   Set INSTALL_HEIGHT_CM to the measured ceiling height (radar faces straight
 *   down, non-metal mount, nothing blocking the cone).
 *
 * Arduino IDE: Board = "ESP32 Dev Module". Serial Monitor = 115200 baud.
 * arduino-cli:
 *   arduino-cli compile --fqbn "esp32:esp32:esp32" firmware/radar_bridge_wifi
 *   arduino-cli upload  --fqbn "esp32:esp32:esp32" -p COM5 firmware/radar_bridge_wifi
 *
 * Library: DFRobot_HumanDetection (same as the other radar sketches).
 */

#include <WiFi.h>
#include <WiFiUdp.h>
#include <DFRobot_HumanDetection.h>

// ---- Wi-Fi target ---------------------------------------------------------
// Local, untracked config file next to this sketch (copy
// wifi_config.example.h to wifi_config.h and fill in the three values):
//   SHADOWSENSE_WIFI_SSID       2.4 GHz network name
//   SHADOWSENSE_WIFI_PASS       its password
//   SHADOWSENSE_RADAR_TARGET_IP laptop IPv4, e.g. "192.168.0.111" ("" = broadcast)
// Without wifi_config.h the defaults are board A's SoftAP (receiver relay path).
#if __has_include("wifi_config.h")
#include "wifi_config.h"
#endif

#ifndef SHADOWSENSE_WIFI_SSID
#define SHADOWSENSE_WIFI_SSID "ShadowSense-AP"
#endif
#ifndef SHADOWSENSE_WIFI_PASS
#define SHADOWSENSE_WIFI_PASS "shadowsense"
#endif
#ifndef SHADOWSENSE_RADAR_TARGET_IP
#define SHADOWSENSE_RADAR_TARGET_IP ""
#endif

static const char *WIFI_SSID = SHADOWSENSE_WIFI_SSID;
static const char *WIFI_PASS = SHADOWSENSE_WIFI_PASS;
static const char *TARGET_IP = SHADOWSENSE_RADAR_TARGET_IP;

static const uint16_t RADAR_UDP_PORT = 5556;

// ---- Radar / UART2 (classic ESP32) ---------------------------------------
static const uint32_t RADAR_BAUD = 115200;
static const int RADAR_RX_PIN = 16;  // ESP32 GPIO16 (RX2) <- C1001 TX
static const int RADAR_TX_PIN = 17;  // ESP32 GPIO17 (TX2) -> C1001 RX
static const uint16_t INSTALL_HEIGHT_CM = 270;
static const uint32_t SAMPLE_MS = 200;       // 5 Hz, matches config.RADAR_RATE_HZ
static const uint32_t RADAR_RETRY_MS = 5000;
static const uint32_t WIFI_RETRY_MS = 5000;

static const uint8_t MSG_RADAR = 0x02;

DFRobot_HumanDetection radar(&Serial2);
WiFiUDP udp;

static bool radarReady = false;
static uint32_t lastRadarAttempt = 0;
static uint32_t lastWifiAttempt = 0;
static uint32_t lastSample = 0;
static uint32_t lastReport = 0;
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

static IPAddress targetAddress() {
  if (TARGET_IP[0] != '\0') {
    IPAddress configured;
    if (configured.fromString(TARGET_IP)) {
      return configured;
    }
  }
  IPAddress ip = WiFi.localIP();
  IPAddress mask = WiFi.subnetMask();
  uint8_t octets[4];
  for (int i = 0; i < 4; i++) {
    octets[i] = (uint8_t)(ip[i] | (uint8_t)~mask[i]);
  }
  return IPAddress(octets[0], octets[1], octets[2], octets[3]);
}

static bool sendRadarFrame(bool presence, bool fall, uint8_t motion) {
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

  IPAddress target = targetAddress();
  if (!udp.beginPacket(target, RADAR_UDP_PORT)) {
    return false;
  }
  udp.write(frame, sizeof(frame));
  if (udp.endPacket() == 0) {
    return false;
  }
  frameSeq++;
  sentFrames++;
  return true;
}

// ---------------------------------------------------------------------------
static void maintainWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    return;
  }
  if (millis() - lastWifiAttempt < WIFI_RETRY_MS) {
    return;
  }
  lastWifiAttempt = millis();
  Serial.println("# Wi-Fi lost - reconnecting");
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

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

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.persistent(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  lastWifiAttempt = millis();
  Serial.printf("# joining Wi-Fi '%s' ...\n", WIFI_SSID);

  tryStartRadar();
  lastReport = millis();
}

void loop() {
  maintainWifi();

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

    if (WiFi.status() == WL_CONNECTED) {
      uint8_t motion8 = motion > 255 ? 255 : (uint8_t)motion;
      sendRadarFrame(presence != 0, fall == 1, motion8);
    }
  }

  if (millis() - lastReport >= 5000) {
    lastReport = millis();
    IPAddress target = targetAddress();
    Serial.printf("# wifi=%s ip=%s target=%u.%u.%u.%u:%u radar=%d sent=%lu seq=%u\n",
                  WiFi.status() == WL_CONNECTED ? "up" : "down",
                  WiFi.localIP().toString().c_str(),
                  target[0], target[1], target[2], target[3], RADAR_UDP_PORT,
                  radarReady ? 1 : 0,
                  (unsigned long)sentFrames,
                  (unsigned)frameSeq);
  }
}
