from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.brain.camera import DirectoryCamera
from src.brain.live import LiveState
from src.brain.store import CommandStore
from src.config import ALERT_COMPONENT, BRAIN_DB_PATH, TIMEZONE
from src.weather.service import WeatherService

BOARD_ORDERS = {"set_output", "alert"}


class Brain:
    def __init__(
        self,
        weather: WeatherService | None = None,
        camera: DirectoryCamera | None = None,
        db_path: Path | None = None,
        live: LiveState | None = None,
    ) -> None:
        self.weather = weather or WeatherService()
        self.camera = camera
        self.store = CommandStore(db_path or BRAIN_DB_PATH)
        self.components = self.store.load_components()
        self.live = live or LiveState()
        if self.components:
            self.live.components = dict(self.components)
        self.live.set_queue_size(self.store.count())

    def handle(self, function: str, kwargs: dict | None = None) -> dict:
        kwargs = dict(kwargs or {})
        handler = {
            "ping": self._ping,
            "tick": self._tick,
            "predict_night": self._predict_night,
            "status": self._status,
            "enqueue": self._enqueue,
        }.get(function)
        if handler is None:
            response = {"status": "error", "function": "noop", "kwargs": {"detail": "unknown function"}}
        else:
            try:
                response = handler(kwargs)
            except ValueError as exc:
                response = {"status": "error", "function": "noop", "kwargs": {"detail": str(exc)}}
        self.live.record_rpc(function, kwargs, response)
        self.live.set_queue_size(self.store.count())
        if function == "status" and response.get("status") == "ok":
            weather = (response.get("kwargs") or {}).get("weather")
            if isinstance(weather, dict):
                self.live.set_weather_status(weather)
        if function == "predict_night" and response.get("status") == "ok":
            self.live.set_prediction(response.get("kwargs") or {})
        return response

    def _ping(self, kwargs: dict) -> dict:
        return {"status": "ok", "function": "pong", "kwargs": {}}

    def _status(self, kwargs: dict) -> dict:
        weather = self.weather.status()
        return {
            "status": "ok",
            "function": "status",
            "kwargs": {
                "queue_size": self.store.count(),
                "components": self.components,
                "weather": weather,
            },
        }

    def _predict_night(self, kwargs: dict) -> dict:
        prediction = self.weather.predict()
        if prediction.get("status") != "ok":
            return {
                "status": "ok",
                "function": "predict_night",
                "kwargs": {
                    "status": "not_ready",
                    "missing": prediction.get("missing", []),
                    "cycle_date": prediction.get("cycle_date"),
                },
            }
        return {
            "status": "ok",
            "function": "predict_night",
            "kwargs": {
                "status": "ok",
                "cycle_date": prediction["cycle_date"],
                "temperature_night_c": prediction["temperature_night_c"],
                "humidity_night_pct": prediction["humidity_night_pct"],
            },
        }

    def _enqueue(self, kwargs: dict) -> dict:
        function = kwargs.get("function")
        inner = kwargs.get("kwargs") or {}
        if function not in BOARD_ORDERS:
            raise ValueError("enqueue only accepts set_output or alert")
        if not isinstance(inner, dict):
            raise ValueError("enqueue kwargs must be an object")
        self._validate_order(function, inner)
        if not self._target_known(function, inner):
            name = inner.get("name", ALERT_COMPONENT)
            raise ValueError(f"unknown component: {name}")
        order_id = self.store.enqueue(function, inner)
        return {"status": "ok", "function": "enqueue", "kwargs": {"id": order_id}}

    def _tick(self, kwargs: dict) -> dict:
        if "components" in kwargs:
            self._replace_components(kwargs["components"])
        self._record_climate(kwargs)
        action = self._select_action()
        if action["function"] == "noop":
            action["kwargs"] = self._noop_kwargs()
        return {"status": "ok", "function": action["function"], "kwargs": action["kwargs"]}

    def _record_climate(self, kwargs: dict) -> None:
        has_temp = "temperature_c" in kwargs
        has_humidity = "humidity_pct" in kwargs
        if has_temp != has_humidity:
            raise ValueError("temperature_c and humidity_pct are both required")
        if not has_temp:
            return
        temperature = kwargs["temperature_c"]
        humidity = kwargs["humidity_pct"]
        if isinstance(temperature, bool) or isinstance(humidity, bool):
            raise ValueError("measurements must be numbers")
        if not isinstance(temperature, (int, float)) or not isinstance(humidity, (int, float)):
            raise ValueError("measurements must be numbers")
        if not 0 <= float(humidity) <= 100:
            raise ValueError("humidity_pct out of range")
        observed_at = kwargs.get("observed_at")
        timestamp = pd.Timestamp.now(tz=TIMEZONE) if observed_at is None else pd.Timestamp(observed_at)
        self.weather.record_board_reading(timestamp, float(temperature), float(humidity))

    def _replace_components(self, raw: object) -> None:
        if not isinstance(raw, dict):
            raise ValueError("components must be an object")
        parsed: dict[str, bool] = {}
        for name, value in raw.items():
            if not isinstance(name, str) or not isinstance(value, bool):
                raise ValueError("component state must be a boolean")
            parsed[name] = value
        self.components = parsed
        self.store.save_components(parsed)

    def _select_action(self) -> dict:
        alert = self._vision_alert()
        if alert is not None and self._changes_state(alert["function"], alert["kwargs"]):
            return alert
        for order in self.store.list_orders():
            if not self._target_known(order.function, order.kwargs):
                continue
            if not self._changes_state(order.function, order.kwargs):
                self.store.delete(order.id)
                continue
            self.store.delete(order.id)
            return {"function": order.function, "kwargs": order.kwargs}
        return {"function": "noop", "kwargs": {}}

    def _vision_alert(self) -> dict | None:
        if self.camera is None:
            return None
        return self.camera.latest_alert()

    def _validate_order(self, function: str, kwargs: dict) -> None:
        if function == "set_output":
            if not isinstance(kwargs.get("name"), str) or not isinstance(kwargs.get("on"), bool):
                raise ValueError("set_output requires name and on")
            return
        if not isinstance(kwargs.get("on"), bool):
            raise ValueError("alert requires on")
        kwargs.setdefault("name", ALERT_COMPONENT)

    def _target_known(self, function: str, kwargs: dict) -> bool:
        name = kwargs.get("name", ALERT_COMPONENT)
        return isinstance(name, str) and name in self.components

    def _changes_state(self, function: str, kwargs: dict) -> bool:
        if not self._target_known(function, kwargs):
            return False
        name = kwargs.get("name", ALERT_COMPONENT)
        return self.components[name] is not kwargs["on"]

    def _noop_kwargs(self) -> dict:
        prediction = self.weather.predict()
        if prediction.get("status") != "ok":
            return {}
        return {
            "temperature_night_c": prediction["temperature_night_c"],
            "humidity_night_pct": prediction["humidity_night_pct"],
            "cycle_date": prediction["cycle_date"],
        }
