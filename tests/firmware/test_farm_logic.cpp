#include "config.h"
#include "farm_logic.h"
#include "rpc_protocol.h"

#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace {

SensorSnapshot makeBaseSensors() {
    SensorSnapshot s;
    s.dht_valid = true;
    s.temperature_c = 21.0f;
    s.humidity_pct = 55.0f;
    s.dht_error_count = 0;
    s.soil_raw = 1800;
    s.water_raw = 2000;
    s.light_raw = 2000;
    s.rain_raw = 100;
    s.distance_cm = 30;
    s.pir_raw = false;
    return s;
}

FarmConfig makeTestConfig() {
    FarmConfig cfg;
    cfg.soil_avg_samples = SOIL_AVG_SAMPLES;
    cfg.soil_raw_dry = SOIL_RAW_DRY;
    cfg.soil_raw_wet = SOIL_RAW_WET;
    cfg.water_raw_empty = WATER_RAW_EMPTY;
    cfg.water_raw_full = WATER_RAW_FULL;
    cfg.light_night_enter_raw = LIGHT_NIGHT_ENTER_RAW;
    cfg.light_night_exit_raw = LIGHT_NIGHT_EXIT_RAW;
    cfg.rain_start_raw = RAIN_START_RAW;
    cfg.rain_stop_raw = RAIN_STOP_RAW;
    cfg.dht_max_consecutive_errors = DHT_MAX_CONSECUTIVE_ERRORS;
    cfg.soil_dry_start_pct = SOIL_DRY_START_PCT;
    cfg.soil_wet_stop_pct = SOIL_WET_STOP_PCT;
    cfg.water_level_low_pct = WATER_LEVEL_LOW_PCT;
    cfg.water_level_high_pct = WATER_LEVEL_HIGH_PCT;
    cfg.pump_max_runtime_ms = PUMP_MAX_RUNTIME_MS;
    cfg.pump_cooldown_ms = PUMP_COOLDOWN_MS;
    cfg.skip_auto_irrigation_on_rain = SKIP_AUTO_IRRIGATION_ON_RAIN;
    cfg.fan_temp_on_c = FAN_TEMP_ON_C;
    cfg.fan_temp_off_c = FAN_TEMP_OFF_C;
    cfg.fan_max_runtime_ms = FAN_MAX_RUNTIME_MS;
    cfg.fan_cooldown_ms = FAN_COOLDOWN_MS;
    cfg.temp_min_alert_c = TEMP_MIN_ALERT_C;
    cfg.temp_max_alert_c = TEMP_MAX_ALERT_C;
    cfg.alarm_pir_only_at_night = ALARM_PIR_ONLY_AT_NIGHT;
    cfg.pir_warmup_ms = PIR_WARMUP_MS;
    cfg.pir_confirm_ms = PIR_CONFIRM_MS;
    cfg.alarm_max_duration_ms = ALARM_MAX_DURATION_MS;
    cfg.button_silence_cooldown_ms = BUTTON_SILENCE_COOLDOWN_MS;
    cfg.feeder_auto_enabled = FEEDER_AUTO_ENABLED;
    cfg.feeder_dist_min_cm = FEEDER_DIST_MIN_CM;
    cfg.feeder_dist_max_cm = FEEDER_DIST_MAX_CM;
    cfg.feeder_hold_ms = FEEDER_HOLD_MS;
    cfg.server_offline_threshold_ms = SERVER_OFFLINE_THRESHOLD_MS;
    cfg.telegram_pir_cooldown_ms = TELEGRAM_PIR_COOLDOWN_MS;
    return cfg;
}

// T01 : Moyenne glissante sur 10 échantillons + arrosage auto avec hystérésis
void test_T01_soil_rolling_average_and_irrigation() {
    FarmController fc;
    fc.init(makeTestConfig(), 1000, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.soil_raw = 2000;
    for (int i = 0; i < 10; ++i) {
        fc.updateSensors(s, 1000 + i * 2000U, 1700000000);
        fc.step(1000 + i * 2000U, 1700000000, true);
        assert(!fc.outputs().pompe);
    }

    s.soil_raw = 300;
    fc.updateSensors(s, 25000, 1700000025);
    fc.step(25000, 1700000025, true);
    assert(fc.sensors().soil_pct > 50.0f);
    assert(!fc.outputs().pompe);

    for (int i = 0; i < 9; ++i) {
        fc.updateSensors(s, 27000 + i * 2000U, 1700000030);
        fc.step(27000 + i * 2000U, 1700000030, true);
    }
    assert(fc.sensors().soil_pct < 30.0f);
    assert(fc.outputs().pompe);
    assert(fc.irrigationCount() == 1);

    s.soil_raw = 1300;
    for (int i = 0; i < 10; ++i) {
        fc.updateSensors(s, 50000 + i * 1000U, 1700000050);
        fc.step(50000 + i * 1000U, 1700000050, true);
    }
    assert(fc.sensors().soil_pct >= 30.0f && fc.sensors().soil_pct < 50.0f);
    assert(fc.outputs().pompe);

    s.soil_raw = 1800;
    for (int i = 0; i < 10; ++i) {
        fc.updateSensors(s, 65000 + i * 1000U, 1700000065);
        fc.step(65000 + i * 1000U, 1700000065, true);
    }
    assert(fc.sensors().soil_pct >= 50.0f);
    assert(!fc.outputs().pompe);
}

// T02 : Niveau d'eau bas (< 20 %), coupure immédiate, hystérésis 35 % et blocage RPC
void test_T02_water_level_hysteresis_and_dry_run_block() {
    FarmController fc;
    fc.init(makeTestConfig(), 0, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.soil_raw = 400;
    s.water_raw = 1800;
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(fc.outputs().pompe);
    assert(!fc.isWaterLow());

    s.water_raw = 590;
    fc.updateSensors(s, 3000, 1700000003);
    fc.step(3000, 1700000003, true);
    assert(fc.isWaterLow());
    assert(!fc.outputs().pompe);
    assert(fc.soundMode() == SOUND_WATER_LOW);
    assert(fc.consumePendingWaterLowAlert());
    assert(!fc.consumePendingWaterLowAlert());

    RpcResponse rpc;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"set_output\",\"kwargs\":{\"name\":\"pompe\",\"on\":true}}", &rpc));
    fc.applyRpcAction(rpc, 4000, 1700000004);
    fc.step(4000, 1700000004, true);
    assert(!fc.outputs().pompe);

    s.water_raw = 900;
    fc.updateSensors(s, 5000, 1700000005);
    fc.step(5000, 1700000005, true);
    assert(fc.isWaterLow());
    assert(!fc.outputs().pompe);

    s.water_raw = 1240;
    fc.updateSensors(s, 7000, 1700000007);
    fc.step(7000, 1700000007, true);
    assert(!fc.isWaterLow());
    assert(fc.soundMode() == SOUND_NONE);
    assert(fc.outputs().pompe);
}

// T03 : Temporisation sécurité pompe 60 s + gestion du débordement millis() à 49,7 jours
void test_T03_pump_60s_safety_cutoff_and_millis_rollover() {
    FarmController fc;
    uint32_t t0 = 0xFFFFFF00U;
    fc.init(makeTestConfig(), t0, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.soil_raw = 400;
    s.water_raw = 2200;
    fc.updateSensors(s, t0 + 100U, 1700000000);
    fc.step(t0 + 100U, 1700000000, true);
    assert(fc.outputs().pompe);

    uint32_t just_before = (t0 + 100U) + 59999U;
    fc.step(just_before, 1700000060, true);
    assert(fc.outputs().pompe);
    assert(!fc.isPumpInCooldown());

    uint32_t cutoff_t = (t0 + 100U) + 60000U;
    fc.step(cutoff_t, 1700000061, true);
    assert(!fc.outputs().pompe);
    assert(fc.isPumpInCooldown());
    assert(fc.pumpSafetyCutoffs() == 1);

    RpcResponse rpc;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"set_output\",\"kwargs\":{\"name\":\"pompe\",\"on\":true}}", &rpc));
    fc.applyRpcAction(rpc, cutoff_t + 5000U, 1700000066);
    fc.step(cutoff_t + 5000U, 1700000066, true);
    assert(!fc.outputs().pompe);

    uint32_t after_cooldown = cutoff_t + 120000U;
    fc.step(after_cooldown, 1700000181, true);
    assert(!fc.isPumpInCooldown());
    assert(fc.outputs().pompe);
}

// T04 : Pluie détectée suspend l'arrosage automatique
void test_T04_rain_blocks_auto_irrigation() {
    FarmController fc;
    fc.init(makeTestConfig(), 1000, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.soil_raw = 400;
    s.rain_raw = 1200;
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(fc.sensors().raining);
    assert(!fc.outputs().pompe);

    s.rain_raw = 600;
    fc.updateSensors(s, 3000, 1700000003);
    fc.step(3000, 1700000003, true);
    assert(fc.sensors().raining);
    assert(!fc.outputs().pompe);

    s.rain_raw = 300;
    fc.updateSensors(s, 5000, 1700000005);
    fc.step(5000, 1700000005, true);
    assert(!fc.sensors().raining);
    assert(fc.outputs().pompe);
}

// T05 : Luminosité, hystérésis mode nuit et éclairage veilleuse
void test_T05_luminosity_night_mode_and_led_hysteresis() {
    FarmController fc;
    fc.init(makeTestConfig(), 1000, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.light_raw = 1800;
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(!fc.isNightMode());
    assert(!fc.outputs().led);

    s.light_raw = 500;
    fc.updateSensors(s, 3000, 1700000003);
    fc.step(3000, 1700000003, true);
    assert(!fc.isNightMode());
    assert(!fc.outputs().led);

    s.light_raw = 300;
    fc.updateSensors(s, 5000, 1700000005);
    fc.step(5000, 1700000005, true);
    assert(fc.isNightMode());
    assert(fc.outputs().led);

    RpcResponse rpc;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"set_output\",\"kwargs\":{\"name\":\"led\",\"on\":false}}", &rpc));
    fc.applyRpcAction(rpc, 6000, 1700000006);
    fc.step(6000, 1700000006, true);
    assert(!fc.outputs().led);

    s.light_raw = 800;
    fc.updateSensors(s, 9000, 1700000009);
    fc.step(9000, 1700000009, true);
    assert(!fc.isNightMode());
    assert(!fc.outputs().led);
    NightReportStats rep;
    assert(fc.consumePendingNightReport(&rep));
}

// T06 : Ventilation automatique par hystérésis, sécurité durée et température anormale
void test_T06_temperature_fan_hysteresis_safety_and_anomaly() {
    FarmController fc;
    fc.init(makeTestConfig(), 1000, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.temperature_c = 25.0f;
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(!fc.outputs().ventilateur);
    assert(!fc.isTempAnomaly());

    s.temperature_c = 29.5f;
    fc.updateSensors(s, 3000, 1700000003);
    fc.step(3000, 1700000003, true);
    assert(fc.outputs().ventilateur);

    s.temperature_c = 27.5f;
    fc.updateSensors(s, 5000, 1700000005);
    fc.step(5000, 1700000005, true);
    assert(fc.outputs().ventilateur);

    s.temperature_c = 33.0f;
    fc.updateSensors(s, 7000, 1700000007);
    fc.step(7000, 1700000007, true);
    assert(fc.isTempAnomaly());
    assert(fc.outputs().ventilateur);

    fc.step(3000 + 300000U, 1700000303, true);
    assert(!fc.outputs().ventilateur);
    assert(fc.isFanInCooldown());

    s.temperature_c = 24.0f;
    fc.updateSensors(s, 303000U + 60000U, 1700000363);
    fc.step(303000U + 60000U, 1700000363, true);
    assert(!fc.isFanInCooldown());
    assert(!fc.isTempAnomaly());
    assert(!fc.outputs().ventilateur);
}

// T07 : Détection PIR nocturne (warmup, confirmation 300 ms, cooldown Telegram 60 s, fermeture porte)
void test_T07_pir_night_only_warmup_confirmation_cooldown_and_door_lock() {
    FarmController fc;
    fc.init(makeTestConfig(), 0, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.light_raw = 200;
    s.pir_raw = true;
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(!fc.outputs().alarme);

    s.light_raw = 2000;
    fc.updateSensors(s, 6000, 1700000006);
    fc.updateSensors(s, 6500, 1700000006);
    fc.step(6500, 1700000006, true);
    assert(!fc.isNightMode());
    assert(!fc.outputs().alarme);

    s.light_raw = 200;
    s.pir_raw = false;
    s.distance_cm = 4;
    fc.updateSensors(s, 8000, 1700000008);
    fc.step(8000, 1700000008, true);
    assert(fc.outputs().porte);

    s.pir_raw = true;
    fc.updateSensors(s, 9000, 1700000009);
    fc.step(9000, 1700000009, true);
    assert(!fc.outputs().alarme);

    fc.updateSensors(s, 9350, 1700000009);
    fc.step(9350, 1700000009, true);
    assert(fc.outputs().alarme);
    assert(fc.soundMode() == SOUND_PIR_INTRUSION);
    assert(!fc.outputs().porte);
    assert(fc.consumePendingPirAlert(9350));

    s.pir_raw = false;
    fc.updateSensors(s, 10000, 1700000010);
    fc.step(10000, 1700000010, true);
    assert(fc.outputs().alarme);

    fc.step(9350 + 60000U, 1700000069, true);
    assert(!fc.outputs().alarme);

    FarmController fc2;
    fc2.init(makeTestConfig(), 0, 1700000000);
    SensorSnapshot s2 = makeBaseSensors();
    s2.light_raw = 200;
    s2.pir_raw = true;
    fc2.updateSensors(s2, 6000, 1700000006);
    fc2.updateSensors(s2, 6400, 1700000006);
    fc2.step(6400, 1700000006, true);
    assert(fc2.consumePendingPirAlert(6400));

    assert(fc2.onButtonShortPress(7000, 1700000007) == BTN_SILENCED_ALARM);
    s2.pir_raw = false;
    fc2.updateSensors(s2, 18000, 1700000018);
    s2.pir_raw = true;
    fc2.updateSensors(s2, 24000, 1700000024);
    fc2.updateSensors(s2, 24400, 1700000024);
    fc2.step(24400, 1700000024, true);
    assert(fc2.outputs().alarme);
    assert(!fc2.consumePendingPirAlert(24400));

    assert(fc2.onButtonShortPress(25000, 1700000025) == BTN_SILENCED_ALARM);
    s2.pir_raw = false;
    fc2.updateSensors(s2, 85000, 1700000085);
    s2.pir_raw = true;
    fc2.updateSensors(s2, 90000, 1700000090);
    fc2.updateSensors(s2, 90400, 1700000090);
    fc2.step(90400, 1700000090, true);
    assert(fc2.consumePendingPirAlert(90400));
}

// T08 : Bouton poussoir (arrêt alarme, silence eau basse, armer/désarmer, appui long)
void test_T08_button_short_and_long_press() {
    FarmController fc;
    fc.init(makeTestConfig(), 0, 1700000000);

    assert(fc.isAlarmArmed());
    assert(fc.onButtonShortPress(1000, 1700000001) == BTN_DISARMED);
    assert(!fc.isAlarmArmed());
    assert(fc.onButtonShortPress(2000, 1700000002) == BTN_ARMED);
    assert(fc.isAlarmArmed());

    SensorSnapshot s = makeBaseSensors();
    s.water_raw = 300;
    fc.updateSensors(s, 3000, 1700000003);
    fc.step(3000, 1700000003, true);
    assert(fc.soundMode() == SOUND_WATER_LOW);
    assert(fc.onButtonShortPress(3500, 1700000003) == BTN_MUTED_WATER);
    assert(fc.soundMode() == SOUND_NONE);

    RpcResponse rpc;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"alert\",\"kwargs\":{\"on\":true,\"reason\":\"renard\",\"name\":\"alarme\"}}", &rpc));
    fc.applyRpcAction(rpc, 4000, 1700000004);
    fc.step(4000, 1700000004, true);
    assert(fc.outputs().alarme);
    assert(fc.soundMode() == SOUND_SERVER_ALERT);
    assert(fc.onButtonShortPress(4500, 1700000004) == BTN_SILENCED_ALARM);
    assert(!fc.outputs().alarme);

    assert(fc.onButtonLongPress(6000, 1700000006) == BTN_LONG_RESET);
    assert(!fc.outputs().alarme);
    assert(!fc.isPumpInCooldown());
}

// T09 : Mangeoire automatique par ultrasons et servomoteur
void test_T09_feeder_ultrasonic_and_servo_door() {
    FarmController fc;
    fc.init(makeTestConfig(), 0, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.distance_cm = -1;
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(!fc.outputs().porte);

    s.distance_cm = 5;
    fc.updateSensors(s, 2000, 1700000002);
    fc.step(2000, 1700000002, true);
    assert(fc.outputs().porte);

    s.distance_cm = 20;
    fc.updateSensors(s, 4000, 1700000004);
    fc.step(4000, 1700000004, true);
    assert(fc.outputs().porte);

    fc.step(5000, 1700000005, true);
    assert(!fc.outputs().porte);
}

// T10 : Contrat JSON POST /rpc (sérialisation et parsing de toutes les réponses)
void test_T10_rpc_serialization_and_response_parsing() {
    FarmController fc;
    fc.init(makeTestConfig(), 1000, 1700000000);
    SensorSnapshot s = makeBaseSensors();
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);

    char json[768];
    size_t n = buildTickRequestJson(fc.sensors(), fc.outputs(), fc.statusMeta(), json, sizeof(json));
    assert(n > 0);
    assert(std::strstr(json, "\"function\":\"tick\"") != nullptr);
    assert(std::strstr(json, "\"temperature_c\":21.00") != nullptr);
    assert(std::strstr(json, "\"humidity_pct\":55.0") != nullptr);
    assert(std::strstr(json, "\"components\":{\"alarme\":false,\"pompe\":false,\"led\":false,\"ventilateur\":false,\"porte\":false}") != nullptr);

    s.dht_valid = false;
    s.dht_error_count = 5;
    fc.updateSensors(s, 3000, 1700000003);
    n = buildTickRequestJson(fc.sensors(), fc.outputs(), fc.statusMeta(), json, sizeof(json));
    assert(n > 0);
    assert(std::strstr(json, "\"temperature_c\"") == nullptr);
    assert(std::strstr(json, "\"humidity_pct\"") == nullptr);

    RpcResponse resp;
    assert(parseRpcResponseJson(
        "{\"status\":\"ok\",\"function\":\"noop\",\"kwargs\":{\"temperature_night_c\":11.4,\"humidity_night_pct\":76.5,\"cycle_date\":\"2026-12-14\"}}",
        &resp
    ));
    assert(resp.status_ok);
    assert(resp.type == RPC_NOOP);
    assert(resp.has_forecast);
    assert(std::fabs(resp.temperature_night_c - 11.4f) < 0.01f);
    assert(std::fabs(resp.humidity_night_pct - 76.5f) < 0.01f);
    assert(std::strcmp(resp.cycle_date, "2026-12-14") == 0);
    fc.applyRpcAction(resp, 4000, 1700000004);
    assert(fc.forecast().valid);

    const char* comps[] = {"pompe", "led", "ventilateur", "porte", "alarme"};
    for (int i = 0; i < 5; ++i) {
        char payload[256];
        std::snprintf(
            payload,
            sizeof(payload),
            "{\"status\":\"ok\",\"function\":\"set_output\",\"kwargs\":{\"name\":\"%s\",\"on\":true}}",
            comps[i]
        );
        assert(parseRpcResponseJson(payload, &resp));
        assert(resp.status_ok && resp.type == RPC_SET_OUTPUT && resp.has_on && resp.on);
        assert(std::strcmp(resp.name, comps[i]) == 0);
    }

    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"alert\",\"kwargs\":{\"on\":true}}", &resp));
    assert(resp.status_ok && resp.type == RPC_ALERT && resp.on);
    assert(std::strcmp(resp.name, "alarme") == 0);

    assert(parseRpcResponseJson("{\"status\":\"error\",\"function\":\"noop\",\"kwargs\":{\"detail\":\"unknown function\"}}", &resp));
    assert(!resp.status_ok);
    assert(std::strcmp(resp.detail, "unknown function") == 0);

    assert(!parseRpcResponseJson("{invalid", &resp));
    assert(!parseRpcResponseJson("{\"status\":\"ok\"}", &resp));
}

// T11 : Mode autonome hors ligne et extinction sécurisée d'une alarme serveur sans réseau
void test_T11_offline_fallback_and_server_alarm_timeout() {
    FarmController fc;
    fc.init(makeTestConfig(), 0, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.soil_raw = 400;
    s.light_raw = 250;
    fc.updateSensors(s, 1000, 1700000001);

    RpcResponse alert_on;
    assert(parseRpcResponseJson(
        "{\"status\":\"ok\",\"function\":\"alert\",\"kwargs\":{\"on\":true,\"reason\":\"renard\",\"name\":\"alarme\"}}",
        &alert_on
    ));
    fc.applyRpcAction(alert_on, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(fc.outputs().alarme);
    assert(fc.outputs().pompe);
    assert(fc.outputs().led);

    fc.step(65000, 1700000065, false);
    assert(!fc.outputs().alarme);
}

// T12 : Journal circulaire d'événements et rapport nocturne complet
void test_T12_events_and_night_report() {
    FarmController fc;
    fc.init(makeTestConfig(), 0, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.light_raw = 200;
    s.temperature_c = 3.0f;
    s.humidity_pct = 82.0f;
    s.soil_raw = 400;
    fc.updateSensors(s, 6000, 1700000006);
    fc.step(6000, 1700000006, true);

    s.pir_raw = true;
    fc.updateSensors(s, 7000, 1700000007);
    fc.updateSensors(s, 7400, 1700000007);
    fc.step(7400, 1700000007, true);

    RpcResponse fc_resp;
    assert(parseRpcResponseJson(
        "{\"status\":\"ok\",\"function\":\"noop\",\"kwargs\":{\"temperature_night_c\":9.2,\"humidity_night_pct\":80.0,\"cycle_date\":\"2026-12-14\"}}",
        &fc_resp
    ));
    fc.applyRpcAction(fc_resp, 8000, 1700000008);

    s.light_raw = 1200;
    s.pir_raw = false;
    s.temperature_c = 12.0f;
    fc.updateSensors(s, 12000, 1700000012);
    fc.step(12000, 1700000012, true);

    NightReportStats rep;
    assert(fc.consumePendingNightReport(&rep));
    assert(!rep.active);
    assert(rep.has_climate_samples);
    assert(std::fabs(rep.min_temp_c - 3.0f) < 0.01f);
    assert(rep.irrigation_count == 1);
    assert(rep.pir_intrusions == 1);
    assert(rep.temp_anomalies == 1);

    char txt[512];
    size_t len = rep.formatNightReport(txt, sizeof(txt), fc.forecast());
    assert(len > 0);
    assert(std::strstr(txt, "Rapport nocturne (termine)") != nullptr);
    assert(std::strstr(txt, "Arrosages: 1") != nullptr);
    assert(std::strstr(txt, "Intrusions PIR: 1") != nullptr);
    assert(std::strstr(txt, "Prevision serveur") != nullptr);

    EventRingBuffer ring;
    for (int i = 0; i < 80; ++i) {
        ring.push(1700000000 + i, static_cast<uint32_t>(i * 100), EVT_BOOT, static_cast<float>(i), "ring");
    }
    assert(ring.count() == EventRingBuffer::kCapacity);
    FarmEvent newest;
    FarmEvent oldest;
    assert(ring.getNewest(0, &newest) && static_cast<int>(newest.value) == 79);
    assert(ring.getOldest(0, &oldest) && static_cast<int>(oldest.value) == 16);
}

// T13 : Forçage manuel set_output, retour auto via set_mode, actions system et sérialisation JSON
void test_T13_manual_auto_mode_and_system_actions() {
    FarmController fc;
    fc.init(makeTestConfig(), 0, 1700000000);

    SensorSnapshot s = makeBaseSensors();
    s.soil_raw = 3500;
    s.water_raw = 2500;
    s.light_raw = 2000;
    s.temperature_c = 20.0f;
    s.humidity_pct = 55.0f;
    s.distance_cm = 50.0f;
    fc.updateSensors(s, 1000, 1700000001);
    fc.step(1000, 1700000001, true);
    assert(!fc.outputs().pompe && !fc.outputs().led && !fc.outputs().ventilateur && !fc.outputs().porte);

    const char* comps[] = {"pompe", "led", "ventilateur", "porte"};
    for (int i = 0; i < 4; ++i) {
        char payload[160];
        std::snprintf(
            payload,
            sizeof(payload),
            "{\"status\":\"ok\",\"function\":\"set_output\",\"kwargs\":{\"name\":\"%s\",\"on\":true}}",
            comps[i]
        );
        RpcResponse r;
        assert(parseRpcResponseJson(payload, &r));
        assert(r.type == RPC_SET_OUTPUT);
        fc.applyRpcAction(r, 2000 + static_cast<uint32_t>(i * 100), 1700000002);
    }
    fc.step(3000, 1700000003, true);
    assert(fc.outputs().pompe && fc.outputs().led && fc.outputs().ventilateur && fc.outputs().porte);
    assert(fc.statusMeta().manual_pompe);
    assert(fc.statusMeta().manual_led);
    assert(fc.statusMeta().manual_ventilateur);
    assert(fc.statusMeta().manual_porte);

    fc.updateSensors(s, 5000, 1700000005);
    fc.step(5000, 1700000005, true);
    assert(fc.outputs().pompe && fc.outputs().led && fc.outputs().ventilateur && fc.outputs().porte);

    RpcResponse mode_pompe;
    assert(parseRpcResponseJson(
        "{\"status\":\"ok\",\"function\":\"set_mode\",\"kwargs\":{\"name\":\"pompe\",\"mode\":\"auto\"}}",
        &mode_pompe
    ));
    assert(mode_pompe.type == RPC_SET_MODE);
    assert(std::strcmp(mode_pompe.name, "pompe") == 0);
    assert(std::strcmp(mode_pompe.mode, "auto") == 0);
    fc.applyRpcAction(mode_pompe, 6000, 1700000006);
    fc.step(6000, 1700000006, true);
    assert(!fc.statusMeta().manual_pompe);
    assert(!fc.outputs().pompe);
    assert(fc.statusMeta().manual_led && fc.statusMeta().manual_ventilateur && fc.statusMeta().manual_porte);

    RpcResponse mode_all;
    assert(parseRpcResponseJson(
        "{\"status\":\"ok\",\"function\":\"set_mode\",\"kwargs\":{\"name\":\"all\",\"mode\":\"auto\"}}",
        &mode_all
    ));
    fc.applyRpcAction(mode_all, 7000, 1700000007);
    fc.step(7000, 1700000007, true);
    assert(!fc.statusMeta().manual_led && !fc.statusMeta().manual_ventilateur && !fc.statusMeta().manual_porte);
    assert(!fc.outputs().led && !fc.outputs().ventilateur && !fc.outputs().porte);

    RpcResponse sys_pir_always;
    assert(parseRpcResponseJson(
        "{\"status\":\"ok\",\"function\":\"system\",\"kwargs\":{\"action\":\"pir_always\"}}",
        &sys_pir_always
    ));
    assert(sys_pir_always.type == RPC_SYSTEM);
    assert(std::strcmp(sys_pir_always.action, "pir_always") == 0);
    fc.applyRpcAction(sys_pir_always, 8000, 1700000008);
    fc.step(8000, 1700000008, true);
    assert(!fc.statusMeta().pir_only_at_night);

    s.pir_raw = true;
    fc.updateSensors(s, 9000, 1700000009);
    fc.updateSensors(s, 9400, 1700000009);
    fc.step(9400, 1700000009, true);
    assert(fc.outputs().alarme);

    RpcResponse sys_ack;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"system\",\"kwargs\":{\"action\":\"ack\"}}", &sys_ack));
    fc.applyRpcAction(sys_ack, 9600, 1700000010);
    s.pir_raw = false;
    fc.updateSensors(s, 9600, 1700000010);
    fc.step(9600, 1700000010, true);
    assert(!fc.outputs().alarme);

    RpcResponse sys_disarm;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"system\",\"kwargs\":{\"action\":\"disarm\"}}", &sys_disarm));
    fc.applyRpcAction(sys_disarm, 10000, 1700000010);
    s.pir_raw = true;
    fc.updateSensors(s, 11000, 1700000011);
    fc.updateSensors(s, 11400, 1700000011);
    fc.step(11400, 1700000011, true);
    assert(!fc.outputs().alarme);

    RpcResponse sys_arm;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"system\",\"kwargs\":{\"action\":\"arm\"}}", &sys_arm));
    fc.applyRpcAction(sys_arm, 12000, 1700000012);
    RpcResponse sys_pir_night;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"system\",\"kwargs\":{\"action\":\"pir_night\"}}", &sys_pir_night));
    fc.applyRpcAction(sys_pir_night, 12100, 1700000012);
    assert(fc.statusMeta().pir_only_at_night);
    s.pir_raw = false;
    fc.updateSensors(s, 12200, 1700000012);
    fc.step(12200, 1700000012, true);

    RpcResponse force_led;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"set_output\",\"kwargs\":{\"name\":\"led\",\"on\":true}}", &force_led));
    fc.applyRpcAction(force_led, 13000, 1700000013);
    fc.step(13000, 1700000013, true);
    assert(fc.outputs().led && fc.statusMeta().manual_led);

    char tick_json[1024];
    size_t tick_len = buildTickRequestJson(fc.sensors(), fc.outputs(), fc.statusMeta(), tick_json, sizeof(tick_json));
    assert(tick_len > 0);
    assert(std::strstr(tick_json, "\"manual_led\":true") != nullptr);
    assert(std::strstr(tick_json, "\"manual_pompe\":false") != nullptr);
    assert(std::strstr(tick_json, "\"pir_only_at_night\":true") != nullptr);
    assert(std::strstr(tick_json, "\"pump_cooldown\":") != nullptr);
    assert(std::strstr(tick_json, "\"temp_anomaly\":") != nullptr);

    RpcResponse sys_stop;
    assert(parseRpcResponseJson("{\"status\":\"ok\",\"function\":\"system\",\"kwargs\":{\"action\":\"stop_all\"}}", &sys_stop));
    fc.applyRpcAction(sys_stop, 14000, 1700000014);
    s.soil_raw = 400;
    for (int i = 0; i < 12; ++i) {
        fc.updateSensors(s, 14000 + static_cast<uint32_t>(i * 10), 1700000014);
    }
    fc.step(14200, 1700000014, true);
    assert(!fc.outputs().pompe && !fc.outputs().led && !fc.outputs().ventilateur && !fc.outputs().porte && !fc.outputs().alarme);
    assert(fc.statusMeta().manual_pompe && fc.statusMeta().manual_led && fc.statusMeta().manual_ventilateur && fc.statusMeta().manual_porte);

    fc.applyRpcAction(mode_all, 15000, 1700000015);
    fc.step(15000, 1700000015, true);
    assert(!fc.statusMeta().manual_pompe && !fc.statusMeta().manual_led);
    assert(fc.outputs().pompe);
}

// Mode CLI utilisé par tests/test_firmware_rpc_contract.py
int runCliMode(int argc, char** argv) {
    if (std::strcmp(argv[1], "--emit-tick") == 0) {
        FarmController fc;
        fc.init(makeTestConfig(), 1000, 1700000000);
        SensorSnapshot s = makeBaseSensors();
        s.temperature_c = 18.2f;
        s.humidity_pct = 64.0f;
        fc.updateSensors(s, 1000, 1700000001);
        fc.step(1000, 1700000001, true);

        ActuatorOutputs out = fc.outputs();
        if (argc >= 7) {
            out.alarme = (std::atoi(argv[2]) != 0);
            out.pompe = (std::atoi(argv[3]) != 0);
            out.led = (std::atoi(argv[4]) != 0);
            out.ventilateur = (std::atoi(argv[5]) != 0);
            out.porte = (std::atoi(argv[6]) != 0);
        }

        char json[1024];
        size_t n = buildTickRequestJson(fc.sensors(), out, fc.statusMeta(), json, sizeof(json));
        if (n == 0) {
            return 2;
        }
        std::printf("%s\n", json);
        return 0;
    }

    if (std::strcmp(argv[1], "--emit-tick-no-dht") == 0) {
        FarmController fc;
        fc.init(makeTestConfig(), 1000, 1700000000);
        SensorSnapshot s = makeBaseSensors();
        s.dht_valid = false;
        s.dht_error_count = 3;
        fc.updateSensors(s, 1000, 1700000001);
        fc.step(1000, 1700000001, true);

        char json[1024];
        size_t n = buildTickRequestJson(fc.sensors(), fc.outputs(), fc.statusMeta(), json, sizeof(json));
        if (n == 0) {
            return 2;
        }
        std::printf("%s\n", json);
        return 0;
    }

    if (std::strcmp(argv[1], "--parse-response") == 0 && argc >= 3) {
        RpcResponse resp;
        if (!parseRpcResponseJson(argv[2], &resp)) {
            return 1;
        }
        std::printf(
            "status_ok=%d type=%d fn=%s name=%s has_on=%d on=%d reason=%s detail=%s has_forecast=%d t=%.2f h=%.1f date=%s mode=%s action=%s\n",
            resp.status_ok ? 1 : 0,
            static_cast<int>(resp.type),
            resp.function_name,
            resp.name,
            resp.has_on ? 1 : 0,
            resp.on ? 1 : 0,
            resp.reason,
            resp.detail,
            resp.has_forecast ? 1 : 0,
            resp.temperature_night_c,
            resp.humidity_night_pct,
            resp.cycle_date,
            resp.mode,
            resp.action
        );
        return 0;
    }

    return 2;
}

}

int main(int argc, char** argv) {
    if (argc > 1) {
        return runCliMode(argc, argv);
    }

    test_T01_soil_rolling_average_and_irrigation();
    test_T02_water_level_hysteresis_and_dry_run_block();
    test_T03_pump_60s_safety_cutoff_and_millis_rollover();
    test_T04_rain_blocks_auto_irrigation();
    test_T05_luminosity_night_mode_and_led_hysteresis();
    test_T06_temperature_fan_hysteresis_safety_and_anomaly();
    test_T07_pir_night_only_warmup_confirmation_cooldown_and_door_lock();
    test_T08_button_short_and_long_press();
    test_T09_feeder_ultrasonic_and_servo_door();
    test_T10_rpc_serialization_and_response_parsing();
    test_T11_offline_fallback_and_server_alarm_timeout();
    test_T12_events_and_night_report();
    test_T13_manual_auto_mode_and_system_actions();

    std::printf("Tous les tests T01..T13 du firmware Smart Farm ont reussi !\n");
    return 0;
}
