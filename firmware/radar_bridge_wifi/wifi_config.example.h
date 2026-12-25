// Copy this file to wifi_config.h (same folder) and fill in your network.
// wifi_config.h is git-ignored so your password is not committed.
//
// Direct-to-laptop mode: the ceiling ESP32 joins your 2.4 GHz Wi-Fi and sends
// radar frames straight to the laptop's IPv4 address on UDP 5556.

#define SHADOWSENSE_WIFI_SSID "your-2.4ghz-ssid"
#define SHADOWSENSE_WIFI_PASS "your-wifi-password"
#define SHADOWSENSE_RADAR_TARGET_IP "192.168.0.111"  // the laptop's IPv4 address
