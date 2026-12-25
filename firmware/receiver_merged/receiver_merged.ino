/*
 * ShadowSense combined receiver + radar — board B, single USB cable
 *
 * Same CSI capture as firmware/receiver/receiver.ino, plus the DFRobot C1001
 * on UART1. Both packet types go out one serial port; the host routes them by
 * frame type (software/protocol.py), so the dashboard needs
 * "Radar port = none" and nothing else changes.
 *
 * Why this exists: one board instead of two, one USB cable instead of two, no
 * USB-TTL adapter, and one less power supply to fail during a demo. The cost
 * is that a blocking radar read can starve the CSI queue, so the radar is
 * initialised non-fatally: if it does not answer, CSI still streams and the
 * host degrades to CSI-only exactly as it does when the radar is unplugged.
 *
 * Option B bench fallback: radar wired to this board (GPIO4/5), one USB cable.
 * Option C ceiling radar (firmware/radar_bridge_wifi on a normal ESP32): set
 * USE_LOCAL_RADAR = false below. This board then skips the radar UART and
 * relays radar frames received on UDP 5556 to USB beside the CSI frames.
 * Option H ceiling radar (Bluetooth, firmware/radar_bridge_bt): do NOT use this
 * sketch; flash the smaller firmware/receiver/receiver.ino to board B (CSI
 * only) and open the Bluetooth COM port as Radar port on the laptop.
 *
 * Alert output (board B): the host monitor sends a 1-byte ALERT frame
 * (type 0x04, see software/protocol.py) over this same USB port while a
 * confirmed fall is unacknowledged. GPIO 6 goes HIGH for a red LED
 * (GPIO6 -> 330 ohm -> LED anode, cathode -> GND) or an active buzzer driven
 * through an NPN transistor (never a bare buzzer straight from the pin). It
 * goes LOW on the host's OFF frame, on acknowledge/session close, or after
 * 3 s with no heartbeat ON frame (USB unplugged or monitor closed).
 *
 * Target: ESP32-S3 DevKit, Arduino ESP32 core 3.x
 *   Tools -> Board: ESP32S3 Dev Module
 *   Tools -> USB CDC On Boot: Enabled      <-- required, or USB stays silent
 *
 * Libraries: DFRobot_HumanDetection
 */

#include <WiFi.h>
#include <WiFiUdp.h>
#include "esp_wifi.h"
#include "esp_timer.h"
#include <DFRobot_HumanDetection.h>

static const char *AP_SSID = "ShadowSense-AP";
static const char *AP_PASS = "shadowsense";
static const uint32_t SERIAL_BAUD = 921600;

static const uint8_t LED_PIN = 7;    // status LED: blinks while joining the AP
static const uint8_t ALARM_PIN = 6;  // red LED / active buzzer driver (active HIGH)
static const uint16_t MAX_CSI_BYTES = 256;  // HT40 worst case

static const uint8_t MSG_CSI = 0x01;
static const uint8_t MSG_RADAR = 0x02;
static const uint8_t MSG_ALERT = 0x04;  // host -> board, payload 1 byte (1 = on)

static const uint32_t ALARM_TIMEOUT_MS = 3000;  // fail-safe: host heartbeat is 1 s

// ---- radar ---------------------------------------------------------------
// Option B (bench fallback): radar wired straight to this board (USE_LOCAL_RADAR = true).
// Option C ceiling radar over Wi-Fi: flash firmware/radar_bridge_wifi to a classic
// ESP32 at the ceiling, set USE_LOCAL_RADAR = false here, and this board listens
// on UDP 5556 and relays each verified radar frame to USB beside the CSI frames.
// Option H (Bluetooth) does not use this sketch: use firmware/receiver on board B.
// Even with true, if the local radar does not answer within 8 s the UDP
// listener takes over, so forgetting to flip this only costs the boot delay.
static const bool USE_LOCAL_RADAR = true;
static const uint16_t RADAR_UDP_PORT = 5556;

static const uint32_t RADAR_BAUD = 115200;
static const int RADAR_RX_PIN = 4;  // ESP32 RX <- C1001 TX
static const int RADAR_TX_PIN = 5;  // ESP32 TX -> C1001 RX
static const uint16_t INSTALL_HEIGHT_CM = 270;
static const uint32_t RADAR_SAMPLE_MS = 200;  // 5 Hz

DFRobot_HumanDetection radar(&Serial1);
static bool radarReady = false;
static WiFiUDP radarUdp;
static bool radarUdpReady = false;
static uint32_t udpRadarFrames = 0;

// ---- CSI -----------------------------------------------------------------
struct CsiEvent {
  uint32_t ms;
  uint16_t len;
  int8_t rssi;
  int8_t data[MAX_CSI_BYTES];
};

static QueueHandle_t csiQueue = nullptr;
static volatile uint32_t dropped = 0;
static volatile uint32_t captured = 0;

// Runs in the Wi-Fi task: copy and leave. Never block, never print.
static void IRAM_ATTR onCsi(void *ctx, wifi_csi_info_t *info) {
  if (info == nullptr || info->buf == nullptr || info->len == 0) {
    return;
  }
  CsiEvent ev;
  ev.ms = (uint32_t)(esp_timer_get_time() / 1000ULL);
  ev.len = (uint16_t)min((int)info->len, (int)MAX_CSI_BYTES);
  // ESP32 core 3.x: wifi_csi_info_t::rx_ctrl is a struct value, not a pointer.
  ev.rssi = (int8_t)info->rx_ctrl.rssi;
  memcpy(ev.data, info->buf, ev.len);

  if (xQueueSend(csiQueue, &ev, 0) != pdTRUE) {
    dropped++;
  } else {
    captured++;
  }
}

// ---- ShadowSense framing (mirror of software/protocol.py) ----------------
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

static uint16_t frameSeq = 0;

// Both writers share this so the framing can only be right in one place.
static void emitFrame(uint8_t type, uint8_t *payload, uint16_t payloadLen) {
  uint8_t body[5 + 12 + MAX_CSI_BYTES];
  body[0] = type;
  body[1] = (uint8_t)(frameSeq & 0xFF);
  body[2] = (uint8_t)(frameSeq >> 8);
  body[3] = (uint8_t)(payloadLen & 0xFF);
  body[4] = (uint8_t)(payloadLen >> 8);
  frameSeq++;
  memcpy(body + 5, payload, payloadLen);

  uint16_t crc = crc16Ccitt(body, 5 + payloadLen);
  uint8_t head[2] = {0xAA, 0x55};

  Serial.write(head, 2);
  Serial.write(body, 5 + payloadLen);
  Serial.write((uint8_t)(crc & 0xFF));
  Serial.write((uint8_t)(crc >> 8));
}

static void sendCsiFrame(const CsiEvent &ev) {
  uint8_t payload[7 + MAX_CSI_BYTES];
  size_t p = 0;
  payload[p++] = (uint8_t)(ev.ms & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 8) & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 16) & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 24) & 0xFF);
  payload[p++] = (uint8_t)ev.rssi;
  payload[p++] = (uint8_t)0;             // noise floor: not reported by CSI
  payload[p++] = (uint8_t)(ev.len / 2);  // subcarrier count
  memcpy(payload + p, ev.data, ev.len);
  p += ev.len;

  emitFrame(MSG_CSI, payload, (uint16_t)p);
}

static void sendRadarFrame(bool presence, bool fall, uint8_t motion) {
  uint32_t ms = millis();
  uint8_t payload[7] = {
      (uint8_t)(ms & 0xFF), (uint8_t)((ms >> 8) & 0xFF),
      (uint8_t)((ms >> 16) & 0xFF), (uint8_t)((ms >> 24) & 0xFF),
      (uint8_t)(presence ? 1 : 0), (uint8_t)(fall ? 1 : 0), motion};
  emitFrame(MSG_RADAR, payload, sizeof(payload));
}

// ---------------------------------------------------------------------------
// Host -> board ALERT frames (full duplex on the same USB CDC port)
// ---------------------------------------------------------------------------
static bool alarmOn = false;
static uint32_t alarmHeardMs = 0;
static uint8_t hostBuf[16];
static uint8_t hostLen = 0;

static void setBoardAlarm(bool on) {
  alarmHeardMs = millis();
  if (on == alarmOn) {
    return;  // heartbeat while already on: timestamp refreshed above
  }
  alarmOn = on;
  digitalWrite(ALARM_PIN, on ? HIGH : LOW);
}

static void dropHostByte() {
  if (hostLen > 1) {
    memmove(hostBuf, hostBuf + 1, hostLen - 1);
  }
  hostLen--;
}

static void pollHostCommands() {
  while (Serial.available() > 0) {
    int c = Serial.read();
    if (c < 0) break;
    if (hostLen < sizeof(hostBuf)) hostBuf[hostLen++] = (uint8_t)c;

    // Keep only a buffer that starts with sync AA 55.
    while (hostLen > 0) {
      if (hostBuf[0] != 0xAA) {
        dropHostByte();
      } else if (hostLen >= 2 && hostBuf[1] != 0x55) {
        dropHostByte();
      } else {
        break;
      }
    }
    if (hostLen < 7) continue;  // sync(2) + type(1) + seq(2) + len(2)
    uint8_t type = hostBuf[2];
    uint16_t plen = (uint16_t)hostBuf[5] | ((uint16_t)hostBuf[6] << 8);
    if (type != MSG_ALERT || plen != 1) {
      dropHostByte();
      continue;
    }
    const uint16_t total = 2 + 5 + 1 + 2;  // 10 bytes
    if (hostLen < total) continue;
    uint16_t crc = (uint16_t)hostBuf[total - 2] | ((uint16_t)hostBuf[total - 1] << 8);
    if (crc16Ccitt(hostBuf + 2, 5 + 1) != crc) {
      dropHostByte();
      continue;
    }
    setBoardAlarm(hostBuf[7] != 0);
    memmove(hostBuf, hostBuf + total, hostLen - total);
    hostLen -= total;
  }
}

static void serviceBoardAlarm() {
  if (alarmOn && (uint32_t)(millis() - alarmHeardMs) > ALARM_TIMEOUT_MS) {
    alarmOn = false;
    digitalWrite(ALARM_PIN, LOW);
  }
}

// Relay a 16-byte radar frame received on UDP 5556 to USB, but only after its
// sync word, type, length and CRC check out. A bad datagram is dropped rather
// than sent on as a plausible-looking radar reading.
static void pollRadarUdp() {
  if (!radarUdpReady) {
    return;
  }
  while (radarUdp.parsePacket() > 0) {
    if (radarUdp.available() != 16) {
      radarUdp.flush();
      continue;
    }
    uint8_t frame[16];
    if (radarUdp.read(frame, sizeof(frame)) != 16) {
      continue;
    }
    if (frame[0] != 0xAA || frame[1] != 0x55 || frame[2] != MSG_RADAR) {
      continue;
    }
    uint16_t payloadLen = (uint16_t)frame[5] | ((uint16_t)frame[6] << 8);
    if (payloadLen != 7) {
      continue;
    }
    uint16_t crc = (uint16_t)frame[14] | ((uint16_t)frame[15] << 8);
    if (crc16Ccitt(frame + 2, 12) != crc) {
      continue;
    }
    Serial.write(frame, sizeof(frame));
    udpRadarFrames++;
  }
}

// ---------------------------------------------------------------------------
static void startRadar() {
  if (!USE_LOCAL_RADAR) {
    Serial.println("# local radar disabled: listening for UDP radar on 5556");
    return;
  }
  Serial1.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
  delay(300);

  uint32_t start = millis();
  while (radar.begin() != 0) {
    if (millis() - start > 8000) {
      // Degrade, do not die: CSI still streams and loop() relays UDP radar.
      Serial.println("# local radar silent: waiting for UDP radar on 5556");
      return;
    }
    delay(500);
  }
  if (radar.configWorkMode(radar.eFallingMode) != 0) {
    Serial.println("# configWorkMode(eFallingMode) failed: waiting for UDP radar on 5556");
    return;
  }
  radar.dmInstallHeight(INSTALL_HEIGHT_CM);
  radarReady = true;
  Serial.printf("# radar ready height=%ucm\n", INSTALL_HEIGHT_CM);
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  Serial.setTxTimeoutMs(0);
  pinMode(LED_PIN, OUTPUT);
  pinMode(ALARM_PIN, OUTPUT);
  digitalWrite(ALARM_PIN, LOW);

  csiQueue = xQueueCreate(96, sizeof(CsiEvent));
  if (csiQueue == nullptr) {
    while (true) delay(1000);
  }

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(AP_SSID, AP_PASS);

  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    delay(200);
    digitalWrite(LED_PIN, !digitalRead(LED_PIN));
  }
  digitalWrite(LED_PIN, LOW);

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("AP join failed: check that board A is powered and on channel 6");
    while (true) delay(1000);
  }

  esp_wifi_set_ps(WIFI_PS_NONE);

  wifi_csi_config_t csi = {};
  csi.lltf_en = true;
  csi.htltf_en = true;
  csi.stbc_htltf2_en = true;
  csi.ltf_merge_en = true;
  csi.channel_filter_en = false;
  csi.manu_scale = false;

  esp_wifi_set_csi_config(&csi);
  esp_wifi_set_csi_rx_cb(&onCsi, nullptr);

  wifi_promiscuous_filter_t filter = {};
  filter.filter_mask = WIFI_PROMIS_FILTER_MASK_DATA;
  esp_wifi_set_promiscuous_filter(&filter);
  esp_wifi_set_promiscuous(true);
  esp_wifi_set_csi(true);

  Serial.printf("csi ready channel=%u\n", WiFi.channel());
  Serial.printf("# board ip=%s\n", WiFi.localIP().toString().c_str());

  radarUdp.begin(RADAR_UDP_PORT);
  radarUdpReady = true;
  Serial.printf("# radar UDP listener on :%u\n", RADAR_UDP_PORT);

  startRadar();
}

void loop() {
  pollHostCommands();
  serviceBoardAlarm();

  // CSI first: the queue is the thing that overflows.
  CsiEvent ev;
  uint16_t flushed = 0;
  while (xQueueReceive(csiQueue, &ev, 0) == pdTRUE) {
    sendCsiFrame(ev);
    if (++flushed >= 16) break;
  }

  static uint32_t lastRadar = 0;
  if (radarReady && millis() - lastRadar >= RADAR_SAMPLE_MS) {
    lastRadar = millis();
    uint16_t presence = radar.dmHumanData(radar.eExistence);
    uint16_t motion = radar.dmHumanData(radar.eMotion);
    uint16_t fall = radar.getFallData(radar.eFallState);
    sendRadarFrame(presence != 0, fall == 1, (uint8_t)min((uint16_t)255, motion));
  }
  if (!radarReady) {
    pollRadarUdp();
  }

  static uint32_t lastReport = 0;
  static uint32_t lastCount = 0;
  if (millis() - lastReport >= 5000) {
    uint32_t now = captured;
    Serial.printf("# csi=%lu rate=%lu/s dropped=%lu radar=%d udp_radar=%lu alarm=%d\n",
                  (unsigned long)now,
                  (unsigned long)((now - lastCount) / 5),
                  (unsigned long)dropped,
                  radarReady ? 1 : 0,
                  (unsigned long)udpRadarFrames,
                  alarmOn ? 1 : 0);
    lastCount = now;
    lastReport = millis();
  }
}
