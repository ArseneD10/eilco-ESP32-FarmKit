#pragma once

#include <cstdint>

// ============================================================================
// Configuration matérielle et métier — Smart Farm EILCO (Keyestudio KS0567)
// ============================================================================

#if __has_include("secrets.h")
#include "secrets.h"
#endif

// --- Paramètres réseau & serveur RPC (valeurs par défaut si secrets.h absent) ---
#ifndef WIFI_SSID
#define WIFI_SSID "VOTRE_SSID"
#endif

#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD "VOTRE_MOT_DE_PASSE"
#endif

#ifndef SERVER_HOST
#define SERVER_HOST "192.168.1.100"
#endif

#ifndef SERVER_PORT
#define SERVER_PORT 8000
#endif

#ifndef SERVER_RPC_PATH
#define SERVER_RPC_PATH "/rpc"
#endif

#ifndef TELEGRAM_BOT_TOKEN
#define TELEGRAM_BOT_TOKEN ""
#endif

#ifndef TELEGRAM_CHAT_ID
#define TELEGRAM_CHAT_ID ""
#endif

#ifndef NTP_TZ
// Fuseau horaire Europe/Paris
#define NTP_TZ "CET-1CEST,M3.5.0,M10.5.0/3"
#endif

// ============================================================================
// Brochage Keyestudio KS0567 (entrées analogiques sur ADC1 pour le Wi-Fi)
// ============================================================================

// Capteurs
constexpr uint8_t PIN_DHT11 = 17;
constexpr uint8_t PIN_SOIL_HUMIDITY = 32;
constexpr uint8_t PIN_WATER_LEVEL = 33;
constexpr uint8_t PIN_PHOTORESISTOR = 34;
constexpr uint8_t PIN_STEAM_RAIN = 35;
constexpr uint8_t PIN_PIR = 23;
constexpr uint8_t PIN_BUTTON = 5;
constexpr uint8_t PIN_ULTRASONIC_TRIG = 12;
constexpr uint8_t PIN_ULTRASONIC_ECHO = 13;

// Actionneurs
constexpr uint8_t PIN_RELAY_PUMP = 25;
constexpr uint8_t PIN_LED = 27;
constexpr uint8_t PIN_BUZZER = 16;
constexpr uint8_t PIN_FAN_IN_PLUS = 19;
constexpr uint8_t PIN_FAN_IN_MINUS = 18;
constexpr uint8_t PIN_SERVO_DOOR = 26;

// Périphériques
constexpr uint8_t BUZZER_LEDC_CHANNEL = 4;
constexpr uint8_t LCD_I2C_ADDR = 0x27;
constexpr uint8_t LCD_COLS = 16;
constexpr uint8_t LCD_ROWS = 2;

constexpr int SERVO_OPEN_ANGLE = 80;
constexpr int SERVO_CLOSED_ANGLE = 180;

// ============================================================================
// Acquisition capteurs & étalonnage ADC (0..4095 sur ESP32 12 bits)
// ============================================================================

constexpr uint32_t SENSOR_READ_INTERVAL_MS = 2000UL;
constexpr int SOIL_AVG_SAMPLES = 10;
constexpr int ANALOG_OVERSAMPLES = 16;
constexpr uint32_t ULTRASONIC_TIMEOUT_US = 25000UL;
constexpr uint32_t DHT_MAX_CONSECUTIVE_ERRORS = 5;

constexpr int SOIL_RAW_DRY = 300;
constexpr int SOIL_RAW_WET = 2800;

constexpr int WATER_RAW_EMPTY = 200;
constexpr int WATER_RAW_FULL = 2800;

constexpr int LIGHT_NIGHT_ENTER_RAW = 400;
constexpr int LIGHT_NIGHT_EXIT_RAW = 700;

constexpr int RAIN_START_RAW = 800;
constexpr int RAIN_STOP_RAW = 500;

// ============================================================================
// Sous-système A1 : Arrosage intelligent & sécurités
// ============================================================================

constexpr float SOIL_DRY_START_PCT = 30.0f;
constexpr float SOIL_WET_STOP_PCT = 50.0f;

constexpr float WATER_LEVEL_LOW_PCT = 20.0f;
constexpr float WATER_LEVEL_HIGH_PCT = 35.0f;

constexpr uint32_t PUMP_MAX_RUNTIME_MS = 60000UL;
constexpr uint32_t PUMP_COOLDOWN_MS = 120000UL;
constexpr bool SKIP_AUTO_IRRIGATION_ON_RAIN = true;

// ============================================================================
// Sous-système A2 : Environnement, ventilation & surveillance thermique
// ============================================================================

constexpr float FAN_TEMP_ON_C = 29.0f;
constexpr float FAN_TEMP_OFF_C = 26.0f;
constexpr uint32_t FAN_MAX_RUNTIME_MS = 300000UL;
constexpr uint32_t FAN_COOLDOWN_MS = 60000UL;

constexpr float TEMP_MIN_ALERT_C = 4.0f;
constexpr float TEMP_MAX_ALERT_C = 32.0f;

// ============================================================================
// Sous-système A3 : Sécurité intrusion, alarme & mangeoire
// ============================================================================

constexpr bool ALARM_PIR_ONLY_AT_NIGHT = true;
constexpr uint32_t PIR_WARMUP_MS = 5000UL;
constexpr uint32_t PIR_CONFIRM_MS = 300UL;
constexpr uint32_t ALARM_MAX_DURATION_MS = 60000UL;

constexpr uint32_t BUTTON_DEBOUNCE_MS = 50UL;
constexpr uint32_t BUTTON_LONG_PRESS_MS = 2000UL;
constexpr uint32_t BUTTON_SILENCE_COOLDOWN_MS = 10000UL;

constexpr bool FEEDER_AUTO_ENABLED = true;
constexpr int FEEDER_DIST_MIN_CM = 2;
constexpr int FEEDER_DIST_MAX_CM = 7;
constexpr uint32_t FEEDER_HOLD_MS = 3000UL;

// ============================================================================
// Sous-système A4 : Wi-Fi, RPC serveur, LCD & notifications Telegram
// ============================================================================

constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 10000UL;
constexpr uint32_t WIFI_RECONNECT_INTERVAL_MS = 30000UL;
constexpr uint32_t RPC_TICK_INTERVAL_MS = 3000UL;
constexpr int HTTP_TIMEOUT_MS = 3000;
constexpr uint32_t SERVER_OFFLINE_THRESHOLD_MS = 15000UL;

constexpr uint32_t LCD_ROTATE_INTERVAL_MS = 3000UL;
constexpr uint32_t TELEGRAM_PIR_COOLDOWN_MS = 60000UL;
constexpr uint32_t TELEGRAM_REPORT_INTERVAL_MS = 3600000UL;
