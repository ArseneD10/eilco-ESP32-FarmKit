from src.telegram.handlers import (
    format_brain_reply,
    parse_alert_command_args,
    parse_set_command_args,
    rpc_enqueue_alert,
    rpc_enqueue_set,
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
