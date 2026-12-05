/*
 * ShadowSense radar bridge — DFRobot C1001 (SEN0623)
 *
 * Reads the radar over UART1 and re-emits presence / fall / motion as
 * ShadowSense radar frames on USB, so the host sees radar packets in the same
 * format as CSI packets.
 *
 * API verified against DFRobot_HumanDetection V1.0 (2024-06-03):
 *     DFRobot_HumanDetection(Stream *s)
 *     uint8_t  begin(void)                    // 0 = ok, 1 = failed
 *     uint8_t  configWorkMode(eWorkMode)      // eFallingMode = 0x01
 *     uint16_t dmHumanData(eDmHuman)          // eExistence, eMotion, eBodyMove
 *     uint16_t getFallData(eDmFall)           // eFallState, estaticResidencyState
 *     void     dmInstallHeight(uint16_t)      // centimetres
 *
 * There are no getPresenceState()/getFallState()/getMotionState() methods in
 * this library. If you are on a different release, compare against
 *     Arduino IDE -> File -> Examples -> DFRobot_HumanDetection
 *
 * Wiring (see docs/wiring.md):
 *   C1001 VIN -> 5 V regulated      C1001 TX -> GPIO 4 (UART1 RX)
 *   C1001 GND -> GND                C1001 RX -> GPIO 5 (UART1 TX)
 *
 * Requires the library: arduino-cli lib install "DFRobot_HumanDetection"
 */

#include <DFRobot_HumanDetection.h>

static const uint32_t SERIAL_BAUD = 921600;  // to the laptop
static const uint32_t RADAR_BAUD = 115200;   // to the radar
static const int RADAR_RX_PIN = 4;           // ESP32 RX <- C1001 TX
static const int RADAR_TX_PIN = 5;           // ESP32 TX -> C1001 RX

// Fall detection is calibrated for an overhead mount facing straight down.
// Set this to your measured height in centimetres; every later measurement
// depends on it, so write the same number in the test log.
static const uint16_t INSTALL_HEIGHT_CM = 270;

static const uint8_t MSG_RADAR = 0x02;
static const uint32_t SAMPLE_MS = 200;  // 5 Hz, matches config.RADAR_RATE_HZ

DFRobot_HumanDetection radar(&Serial1);

// ---------------------------------------------------------------------------
// ShadowSense frame writer (mirror of software/protocol.py)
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

static void sendRadarFrame(bool presence, bool fall, uint8_t motion) {
  uint32_t ms = millis();
  uint8_t payload[7] = {
      (uint8_t)(ms & 0xFF), (uint8_t)((ms >> 8) & 0xFF),
      (uint8_t)((ms >> 16) & 0xFF), (uint8_t)((ms >> 24) & 0xFF),
      (uint8_t)(presence ? 1 : 0), (uint8_t)(fall ? 1 : 0), motion};

  uint8_t body[5 + sizeof(payload)];
  body[0] = MSG_RADAR;
  body[1] = 0;  // seq unused for radar
  body[2] = 0;
  body[3] = (uint8_t)sizeof(payload);
  body[4] = 0;
  memcpy(body + 5, payload, sizeof(payload));

  uint16_t crc = crc16Ccitt(body, sizeof(body));

  uint8_t out[2 + sizeof(body) + 2];
  out[0] = 0xAA;
  out[1] = 0x55;
  memcpy(out + 2, body, sizeof(body));
  out[2 + sizeof(body)] = (uint8_t)(crc & 0xFF);
  out[3 + sizeof(body)] = (uint8_t)(crc >> 8);

  Serial.write(out, sizeof(out));
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  Serial.setTxTimeoutMs(0);
  Serial1.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
  delay(300);  // the module boots slower than the ESP32

  uint32_t start = millis();
  while (radar.begin() != 0) {
    if (millis() - start > 10000) {
      // Refusing to run half-configured is better than emitting plausible
      // zeros: a silent radar looks exactly like a quiet room on the dashboard.
      Serial.println("# radar init failed: check 5V, common GND and TX/RX swap");
      while (true) delay(1000);
    }
    delay(500);
  }

  // Without fall mode the module reports sleep-mode data and eFallState is
  // meaningless. This call is not optional.
  if (radar.configWorkMode(radar.eFallingMode) != 0) {
    Serial.println("# configWorkMode(eFallingMode) failed");
  }
  radar.dmInstallHeight(INSTALL_HEIGHT_CM);

  Serial.printf("# radar bridge ready height=%ucm\n", INSTALL_HEIGHT_CM);
}

void loop() {
  static uint32_t last = 0;
  uint32_t now = millis();
  if (now - last < SAMPLE_MS) {
    return;
  }
  last = now;

  // Four short UART transactions at 5 Hz; each is a request/response pair, so
  // keep the order stable and do not call these from an ISR.
  uint16_t presence = radar.dmHumanData(radar.eExistence);
  uint16_t motion = radar.dmHumanData(radar.eMotion);
  uint16_t fall = radar.getFallData(radar.eFallState);

  // estaticResidencyState would say "has stopped moving", which is exactly the
  // confirmation signal fusion wants. It is not in the frame yet; adding it
  // means a payload change on both sides. Noted in docs/roadmap.md.
  sendRadarFrame(presence != 0, fall == 1, (uint8_t)min((uint16_t)255, motion));
}
