/*
 * ShadowSense receiver — board B
 *
 * Joins the transmitter's AP, turns on promiscuous mode, and records the
 * channel state information (CSI) of every data frame it overhears. Each
 * snapshot is queued from the Wi-Fi task and written to USB as a ShadowSense
 * frame (see software/protocol.py).
 *
 * Target: ESP32-S3 DevKit, Arduino ESP32 core 3.x
 *   Tools -> Board: ESP32S3 Dev Module
 *   Tools -> USB CDC On Boot: Enabled      <-- required, or USB stays silent
 *
 * Byte order note: ESP-IDF stores each subcarrier as (imag, real). The host
 * decodes it that way; do not reorder here.
 */

#include <WiFi.h>
#include "esp_wifi.h"
#include "esp_timer.h"

static const char *AP_SSID = "ShadowSense-AP";
static const char *AP_PASS = "shadowsense";
static const uint32_t SERIAL_BAUD = 921600;

static const uint8_t LED_PIN = 7;
static const uint16_t MAX_CSI_BYTES = 256;  // HT40 worst case

static const uint8_t MSG_CSI = 0x01;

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

static uint16_t frameSeq = 0;

static void sendCsiFrame(const CsiEvent &ev) {
  uint8_t payload[8 + MAX_CSI_BYTES];
  size_t p = 0;

  payload[p++] = (uint8_t)(ev.ms & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 8) & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 16) & 0xFF);
  payload[p++] = (uint8_t)((ev.ms >> 24) & 0xFF);
  payload[p++] = (uint8_t)ev.rssi;
  payload[p++] = (uint8_t)0;              // noise floor: not reported by CSI
  payload[p++] = (uint8_t)(ev.len / 2);   // subcarrier count
  memcpy(payload + p, ev.data, ev.len);
  p += ev.len;

  uint8_t header[5];
  header[0] = MSG_CSI;
  header[1] = (uint8_t)(frameSeq & 0xFF);
  header[2] = (uint8_t)(frameSeq >> 8);
  header[3] = (uint8_t)(p & 0xFF);
  header[4] = (uint8_t)(p >> 8);
  frameSeq++;

  // CRC covers type..payload, exactly like the host decoder expects.
  uint8_t body[5 + sizeof(payload)];
  memcpy(body, header, sizeof(header));
  memcpy(body + sizeof(header), payload, p);
  uint16_t crc = crc16Ccitt(body, sizeof(header) + p);

  uint8_t out[2 + sizeof(body) + 2];
  size_t n = 0;
  out[n++] = 0xAA;
  out[n++] = 0x55;
  memcpy(out + n, body, sizeof(header) + p);
  n += sizeof(header) + p;
  out[n++] = (uint8_t)(crc & 0xFF);
  out[n++] = (uint8_t)(crc >> 8);

  Serial.write(out, n);
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  Serial.setTxTimeoutMs(0);  // never block the loop on a full USB buffer
  pinMode(LED_PIN, OUTPUT);

  csiQueue = xQueueCreate(96, sizeof(CsiEvent));
  if (csiQueue == nullptr) {
    Serial.println("queue alloc failed");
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
  filter.filter_mask = WIFI_PROMIS_FILTER_MASK_DATA;  // data frames only
  esp_wifi_set_promiscuous_filter(&filter);
  esp_wifi_set_promiscuous(true);
  esp_wifi_set_csi(true);

  // Status frames are plain ascii on the same port; the host ignores them.
  Serial.printf("csi ready channel=%u\n", WiFi.channel());
}

void loop() {
  CsiEvent ev;
  uint16_t flushed = 0;

  while (xQueueReceive(csiQueue, &ev, 0) == pdTRUE) {
    sendCsiFrame(ev);
    if (++flushed >= 16) break;  // stay responsive to the queue
  }

  static uint32_t lastReport = 0;
  static uint32_t lastCount = 0;
  if (millis() - lastReport >= 5000) {
    uint32_t now = captured;
    Serial.printf("# csi=%lu rate=%lu/s dropped=%lu\n",
                  (unsigned long)now,
                  (unsigned long)((now - lastCount) / 5),
                  (unsigned long)dropped);
    lastCount = now;
    lastReport = millis();
  }
}
