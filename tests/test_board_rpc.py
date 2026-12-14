"""Mock the Arduino: it reports sensor values and component states, then applies the one action returned."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from src.api import create_app
from src.brain.service import Brain
from src.config import TIMEZONE, WEATHER_HUMIDITY_MODEL_PATH, WEATHER_TEMP_MODEL_PATH
from src.weather.features import HUM_COL, TEMP_COL
from src.weather.service import WeatherService
from src.weather.store import WeatherStore


class FakeCamera:
    def __init__(self) -> None:
        self.alert: dict | None = None

    def latest_alert(self) -> dict | None:
        return self.alert


class BoardMock:
    """Firmware stand-in: remember outputs, send a tick, apply the returned order."""

    def __init__(self, client: TestClient, components: dict[str, bool] | None = None) -> None:
        self.client = client
        self.components = dict(components or {"alarme": False, "pompe": False})
        self.temperature_c = 18.2
        self.humidity_pct = 64.0

    def rpc(self, function: str, kwargs: dict | None = None) -> dict:
        response = self.client.post("/rpc", json={"function": function, "kwargs": kwargs or {}})
        assert response.status_code == 200
        return response.json()

    def tick(self, observed_at: str | None = None) -> dict:
        kwargs: dict = {
            "temperature_c": self.temperature_c,
            "humidity_pct": self.humidity_pct,
            "components": self.components,
        }
        if observed_at is not None:
            kwargs["observed_at"] = observed_at
        body = self.rpc("tick", kwargs)
        self.apply(body)
        return body

    def apply(self, body: dict) -> None:
        assert body["status"] == "ok"
        function = body["function"]
        kwargs = body["kwargs"]
        if function == "set_output":
            self.components[kwargs["name"]] = kwargs["on"]
        elif function == "alert":
            name = kwargs.get("name", "alarme")
            self.components[name] = kwargs["on"]
        elif function in {"noop", "pong", "status", "predict_night", "enqueue"}:
            return
        else:
            raise AssertionError(f"board cannot apply {function}")


def _app(tmp_path: Path, camera: FakeCamera | None = None) -> TestClient:
    weather = WeatherService(store=WeatherStore(tmp_path / "weather.db"))
    brain = Brain(weather=weather, camera=camera, db_path=tmp_path / "brain.db")
    app = create_app(weather=weather, brain=brain, live=brain.live, bootstrap_weather=False, load_vision=False)
    return TestClient(app)


def test_ping(tmp_path: Path):
    with _app(tmp_path) as client:
        body = BoardMock(client).rpc("ping")
    assert body == {"status": "ok", "function": "pong", "kwargs": {}}


def test_unknown_function(tmp_path: Path):
    with _app(tmp_path) as client:
        body = BoardMock(client).rpc("dance")
    assert body["status"] == "error"
    assert body["function"] == "noop"
    assert body["kwargs"]["detail"] == "unknown function"


def test_three_ticks_accumulate_in_weather_status(tmp_path: Path):
    with _app(tmp_path) as client:
        board = BoardMock(client)
        cycle = (pd.Timestamp.now(tz=TIMEZONE) - pd.Timedelta(hours=8)).floor("D")
        for hour in (8, 9, 10):
            stamp = cycle + pd.Timedelta(hours=hour)
            board.tick(observed_at=stamp.isoformat())
            assert board.components["alarme"] is False
        status = client.get("/weather/status").json()
    assert status["history"]["readings"] == 3
    assert status["day_hours_present"] == [8, 9, 10]


def test_board_applies_relay_once_and_skips_when_already_done(tmp_path: Path):
    with _app(tmp_path) as client:
        board = BoardMock(client)
        board.tick()
        queued = board.rpc("enqueue", {"function": "set_output", "kwargs": {"name": "pompe", "on": True}})
        assert queued["status"] == "ok"

        first = board.tick()
        assert first["function"] == "set_output"
        assert first["kwargs"] == {"name": "pompe", "on": True}
        assert board.components["pompe"] is True

        second = board.tick()
        assert second["function"] == "noop"
        assert board.components["pompe"] is True

        again = board.rpc("enqueue", {"function": "set_output", "kwargs": {"name": "pompe", "on": True}})
        assert again["status"] == "ok"
        skipped = board.tick()
        assert skipped["function"] == "noop"
        status = board.rpc("status")
        assert status["kwargs"]["queue_size"] == 0
        assert status["kwargs"]["components"]["pompe"] is True


def test_enqueue_refuses_unknown_component(tmp_path: Path):
    with _app(tmp_path) as client:
        board = BoardMock(client)
        board.tick()
        refused = board.rpc("enqueue", {"function": "set_output", "kwargs": {"name": "servo", "on": True}})
    assert refused["status"] == "error"
    assert "unknown component" in refused["kwargs"]["detail"]


def test_predict_night_not_ready_then_ready(tmp_path: Path):
    assert WEATHER_TEMP_MODEL_PATH.exists()
    assert WEATHER_HUMIDITY_MODEL_PATH.exists()
    with _app(tmp_path) as client:
        board = BoardMock(client)
        missing = board.rpc("predict_night")
        assert missing["kwargs"]["status"] == "not_ready"
        assert missing["kwargs"]["missing"]

        store = WeatherStore(tmp_path / "weather.db")
        end = pd.Timestamp.now(tz=TIMEZONE).floor("h") + pd.Timedelta(hours=14)
        start = end - pd.Timedelta(days=50)
        index = pd.date_range(start, end, freq="h", tz=TIMEZONE)
        frame = pd.DataFrame({TEMP_COL: 11.0, HUM_COL: 70.0}, index=index)
        store.insert_openmeteo_batch(frame)

        ready = board.rpc("predict_night")
    assert ready["status"] == "ok"
    assert ready["function"] == "predict_night"
    assert ready["kwargs"]["status"] == "ok"
    assert isinstance(ready["kwargs"]["temperature_night_c"], float)
    assert isinstance(ready["kwargs"]["humidity_night_pct"], float)


def test_camera_alert_precedes_queue_unless_relay_already_on(tmp_path: Path):
    camera = FakeCamera()
    with _app(tmp_path, camera=camera) as client:
        board = BoardMock(client, {"alarme": False, "pompe": False})
        board.tick()
        board.rpc("enqueue", {"function": "set_output", "kwargs": {"name": "pompe", "on": True}})
        camera.alert = {
            "function": "alert",
            "kwargs": {"on": True, "reason": "renard", "name": "alarme"},
        }

        alerted = board.tick()
        assert alerted["function"] == "alert"
        assert alerted["kwargs"]["reason"] == "renard"
        assert board.components["alarme"] is True
        assert board.components["pompe"] is False

        waiting = board.rpc("status")
        assert waiting["kwargs"]["queue_size"] == 1

        followed = board.tick()
        assert followed["function"] == "set_output"
        assert board.components["pompe"] is True

        quiet = board.tick()
        assert quiet["function"] == "noop"

        board.components["alarme"] = False
        again = board.tick()
        assert again["function"] == "alert"
        assert board.components["alarme"] is True


def test_camera_clear_turns_alarm_off_when_no_longer_danger(tmp_path: Path):
    camera = FakeCamera()
    with _app(tmp_path, camera=camera) as client:
        board = BoardMock(client, {"alarme": True, "pompe": False})
        board.tick()

        camera.alert = {
            "function": "alert",
            "kwargs": {"on": False, "reason": "passant", "name": "alarme"},
        }
        cleared = board.tick()
        assert cleared["function"] == "alert"
        assert cleared["kwargs"]["on"] is False
        assert board.components["alarme"] is False

        quiet = board.tick()
        assert quiet["function"] == "noop"
        assert board.components["alarme"] is False
