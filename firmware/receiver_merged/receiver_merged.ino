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
 * Target: ESP32-S3 DevKit, Arduino ESP32 core 3.x
 *   Tools -> Board: ESP32S3 Dev Module
 *   Tools -> USB CDC On Boot: Enabled      <-- required, or USB stays silent
 *
 * Libraries: DFRobot_HumanDetection
 */

#include <WiFi.h>
#include "esp_wifi.h"
#include "esp_timer.h"
#include <DFRobot_HumanDetection.h>

static const char *AP_SSID = "ShadowSense-AP";
static const char *AP_PASS = "shadowsense";
static const uint32_t SERIAL_BAUD = 921600;

static const uint8_t LED_PIN = 7;
static const uint16_t MAX_CSI_BYTES = 256;  // HT40 worst case

static const uint8_t MSG_CSI = 0x01;
static const uint8_t MSG_RADAR = 0x02;

// ---- radar ---------------------------------------------------------------
static const uint32_t RADAR_BAUD = 115200;
static const int RADAR_RX_PIN = 4;  // ESP32 RX <- C1001 TX
static const int RADAR_TX_PIN = 5;  // ESP32 TX -> C1001 RX
static const uint16_t INSTALL_HEIGHT_CM = 270;
static const uint32_t RADAR_SAMPLE_MS = 200;  // 5 Hz

DFRobot_HumanDetection radar(&Serial1);
static bool radarReady = false;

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
static void startRadar() {
  Serial1.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
  delay(300);

  uint32_t start = millis();
  while (radar.begin() != 0) {
    if (millis() - start > 8000) {
      // Degrade, do not die: CSI is still worth streaming.
      Serial.println("# radar init failed: CSI-only from here");
      return;
    }
    delay(500);
  }
  if (radar.configWorkMode(radar.eFallingMode) != 0) {
    Serial.println("# configWorkMode(eFallingMode) failed");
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

  startRadar();
}

void loop() {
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

  static uint32_t lastReport = 0;
  static uint32_t lastCount = 0;
  if (millis() - lastReport >= 5000) {
    uint32_t now = captured;
    Serial.printf("# csi=%lu rate=%lu/s dropped=%lu radar=%d\n",
                  (unsigned long)now,
                  (unsigned long)((now - lastCount) / 5),
                  (unsigned long)dropped,
                  radarReady ? 1 : 0);
    lastCount = now;
    lastReport = millis();
  }
}
