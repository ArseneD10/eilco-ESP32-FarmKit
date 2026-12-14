import pytest

from src.telegram.handlers import (
    AlertMonitor,
    build_control_menu_keyboard,
    format_brain_reply,
    format_menu_text,
    format_queue_reply,
    format_report_reply,
    format_sensors_reply,
    parse_actuator_mode_args,
    parse_alert_command_args,
    parse_auto_command_args,
    parse_callback_data,
    parse_csv_command_args,
    parse_pir_mode_args,
    parse_set_command_args,
    rpc_clear_queue,
    rpc_enqueue_alert,
    rpc_enqueue_manual_set,
    rpc_enqueue_mode,
    rpc_enqueue_set,
    rpc_enqueue_system,
)


def test_parse_set_pompe_on():
    name, on = parse_set_command_args(["pompe", "on"])
    assert name == "pompe"
    assert on is True
    payload = rpc_enqueue_set(name, on)
    assert payload == {
        "function": "enqueue",
        "kwargs": {"function": "set_output", "kwargs": {"name": "pompe", "on": True}},
    }


def test_parse_alert_off():
    assert parse_alert_command_args(["off"]) is False
    payload = rpc_enqueue_alert(False)
    assert payload["function"] == "enqueue"
    assert payload["kwargs"]["kwargs"]["on"] is False
    assert payload["kwargs"]["kwargs"]["name"] == "alarme"


def test_format_predict_not_ready():
    text = format_brain_reply(
        {
            "status": "ok",
            "function": "predict_night",
            "kwargs": {"status": "not_ready", "cycle_date": "2026-01-01", "missing": ["a", "b"]},
        }
    )
    assert "pas prête" in text
    assert "a" in text


def test_format_predict_ok():
    text = format_brain_reply(
        {
            "status": "ok",
            "function": "predict_night",
            "kwargs": {
                "status": "ok",
                "cycle_date": "2026-01-01",
                "temperature_night_c": 5.0,
                "humidity_night_pct": 80.0,
            },
        }
    )
    assert "5.0" in text
    assert "80.0" in text


def test_parse_actuator_mode_and_door_aliases():
    assert parse_actuator_mode_args(["ON"]) == "on"
    assert parse_actuator_mode_args(["off"]) == "off"
    assert parse_actuator_mode_args(["auto"]) == "auto"
    assert parse_actuator_mode_args(["ouvrir"], allow_door_aliases=True) == "on"
    assert parse_actuator_mode_args(["open"], allow_door_aliases=True) == "on"
    assert parse_actuator_mode_args(["fermer"], allow_door_aliases=True) == "off"
    assert parse_actuator_mode_args(["close"], allow_door_aliases=True) == "off"
    assert parse_actuator_mode_args(["auto"], allow_door_aliases=True) == "auto"

    with pytest.raises(ValueError):
        parse_actuator_mode_args([])
    with pytest.raises(ValueError):
        parse_actuator_mode_args(["ouvrir"], allow_door_aliases=False)
    with pytest.raises(ValueError):
        parse_actuator_mode_args(["invalide"])


def test_parse_pir_auto_and_csv_args():
    assert parse_pir_mode_args(["nuit"]) == "pir_night"
    assert parse_pir_mode_args(["night"]) == "pir_night"
    assert parse_pir_mode_args(["toujours"]) == "pir_always"
    assert parse_pir_mode_args(["always"]) == "pir_always"
    with pytest.raises(ValueError):
        parse_pir_mode_args(["parfois"])

    assert parse_auto_command_args([]) == "all"
    assert parse_auto_command_args(["vent"]) == "ventilateur"
    assert parse_auto_command_args(["tout"]) == "all"
    with pytest.raises(ValueError):
        parse_auto_command_args(["inexistant"])

    assert parse_csv_command_args([]) == "telemetry"
    assert parse_csv_command_args(["weather"]) == "weather"
    assert parse_csv_command_args(["events"]) == "events"
    assert parse_csv_command_args(["orders"]) == "orders"
    assert parse_csv_command_args(["components"]) == "components"
    with pytest.raises(ValueError):
        parse_csv_command_args(["sqlite"])


def test_rpc_builders_and_callback_parser():
    assert rpc_enqueue_manual_set("pompe", True) == {
        "function": "enqueue",
        "kwargs": {"function": "set_output", "kwargs": {"name": "pompe", "on": True, "force": True}},
    }
    assert rpc_enqueue_mode("led", "auto") == {
        "function": "enqueue",
        "kwargs": {"function": "set_mode", "kwargs": {"name": "led", "mode": "auto"}},
    }
    assert rpc_enqueue_system("stop_all") == {
        "function": "enqueue",
        "kwargs": {"function": "system", "kwargs": {"action": "stop_all"}},
    }
    assert rpc_clear_queue() == {"function": "clear_queue", "kwargs": {}}

    assert parse_callback_data("out:pompe:on") == ("out", "pompe", "on")
    assert parse_callback_data("mode:all:auto") == ("mode", "all", "auto")
    assert parse_callback_data("sys:pir_always") == ("sys", "pir_always")
    assert parse_callback_data("view:sensors") == ("view", "sensors")
    with pytest.raises(ValueError):
        parse_callback_data("bad:payload")


def test_menu_keyboard_and_status_formatters():
    status_body = {
        "status": "ok",
        "function": "status",
        "kwargs": {
            "queue_size": 1,
            "components": {
                "pompe": True,
                "led": False,
                "ventilateur": False,
                "porte": True,
                "alarme": False,
            },
            "telemetry": {
                "temperature_c": 24.5,
                "humidity_pct": 62.0,
                "soil_humidity_pct": 28.0,
                "water_level_pct": 15.0,
                "water_low": True,
                "light_raw": 220,
                "night_mode": True,
                "raining": False,
                "rain_raw": 3800,
                "distance_cm": 5,
                "pir_motion": False,
                "pir_only_at_night": True,
                "alarm_armed": True,
                "manual_pompe": True,
                "pump_cooldown": False,
                "temp_anomaly": False,
                "irrigation_count": 3,
            },
            "telemetry_at": "2026-12-14T15:00:00+00:00",
            "pending_orders": [{"id": 7, "function": "set_mode", "kwargs": {"name": "pompe", "mode": "auto"}}],
        },
    }
    predict_body = {
        "status": "ok",
        "function": "predict_night",
        "kwargs": {"status": "ok", "cycle_date": "2026-12-14", "temperature_night_c": 9.4, "humidity_night_pct": 78.0},
    }

    sensors_txt = format_sensors_reply(status_body)
    assert "24.5 °C" in sensors_txt
    assert "RÉSERVOIR BAS" in sensors_txt
    assert "pompe : ON [MANUEL]" in sensors_txt
    assert "porte : OUVERTE [AUTO]" in sensors_txt

    queue_txt = format_queue_reply(status_body)
    assert "#7" in queue_txt and "set_mode" in queue_txt

    report_txt = format_report_reply(status_body, predict_body)
    assert "9.4 °C" in report_txt and "File d'ordres (1 en attente)" in report_txt

    menu_txt = format_menu_text(status_body, feedback="Pompe forcée ON")
    assert "Panneau de contrôle" in menu_txt
    assert "Pompe forcée ON" in menu_txt

    kb = build_control_menu_keyboard(status_body)
    callbacks = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "out:pompe:on" in callbacks
    assert "mode:all:auto" in callbacks
    assert "sys:stop_all" in callbacks
    assert "sys:ack" in callbacks


def test_alert_monitor_transitions_and_cooldown():
    mon = AlertMonitor(pir_cooldown_s=60.0)

    # État nominal initial -> aucune alerte
    assert mon.check({"alarme": False}, {"water_low": False, "temp_anomaly": False}, now_s=0.0) == []

    # Transition eau basse + alarme + anomalie T°
    msgs1 = mon.check(
        {"alarme": True},
        {"water_low": True, "water_level_pct": 12.0, "temp_anomaly": True, "temperature_c": 36.5, "night_mode": True},
        now_s=10.0,
    )
    assert len(msgs1) == 3
    assert "RÉSERVOIR BAS" in msgs1[0]
    assert "INTRUSION / ALARME" in msgs1[1]
    assert "TEMPÉRATURE ANORMALE" in msgs1[2]

    # Sans changement -> silence
    assert mon.check({"alarme": True}, {"water_low": True, "temp_anomaly": True}, now_s=12.0) == []

    # Retour à la normale -> notifications de rétablissement (eau + alarme)
    msgs2 = mon.check({"alarme": False}, {"water_low": False, "temp_anomaly": False}, now_s=15.0)
    assert len(msgs2) == 2

    # Ré-alarme dans la fenêtre cooldown 60 s -> notification alarme supprimée (anti-spam)
    assert mon.check({"alarme": True}, {"water_low": False, "temp_anomaly": False}, now_s=30.0) == []

    # Extinction à 35 s puis nouvelle intrusion à 75 s (>= 60 s depuis t=10 s) -> ré-alerte
    mon.check({"alarme": False}, {"water_low": False, "temp_anomaly": False}, now_s=35.0)
    msgs3 = mon.check({"alarme": True}, {"water_low": False, "temp_anomaly": False}, now_s=75.0)
    assert len(msgs3) == 1
    assert "INTRUSION / ALARME" in msgs3[0]

