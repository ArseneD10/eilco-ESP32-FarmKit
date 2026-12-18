from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.brain.camera import DirectoryCamera
from src.brain.live import LiveState
from src.brain.store import TELEMETRY_COLUMNS, CommandStore
from src.config import ALERT_COMPONENT, TIMEZONE
from src.weather.service import WeatherService

BOARD_ORDERS = {"set_output", "alert", "set_mode", "system"}
SYSTEM_ACTIONS = {"arm", "disarm", "ack", "pir_night", "pir_always", "stop_all"}
TELEMETRY_KEYS = set(TELEMETRY_COLUMNS[1:])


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
        self.store = CommandStore(db_path)
        self.components = self.store.load_components()
        self.telemetry, self.telemetry_at = self.store.load_latest_telemetry()
        self.live = live or LiveState()
        if self.components:
            self.live.components = dict(self.components)
        self.live.set_queue_size(self.store.count())

    def _sync_from_store(self) -> None:
        self.components = self.store.load_components()
        self.telemetry, self.telemetry_at = self.store.load_latest_telemetry()
        if self.components:
            self.live.components = dict(self.components)

    def handle(self, function: str, kwargs: dict | None = None) -> dict:
        kwargs = dict(kwargs or {})
        handler = {
            "ping": self._ping,
            "tick": self._tick,
            "predict_night": self._predict_night,
            "status": self._status,
            "enqueue": self._enqueue,
            "clear_queue": self._clear_queue,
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
        self._sync_from_store()
        weather = self.weather.status()
        orders = self.store.list_orders()
        return {
            "status": "ok",
            "function": "status",
            "kwargs": {
                "queue_size": len(orders),
                "components": dict(self.components),
                "weather": weather,
                "telemetry": dict(self.telemetry),
                "telemetry_at": self.telemetry_at,
                "pending_orders": [
                    {"id": o.id, "function": o.function, "kwargs": dict(o.kwargs)} for o in orders
                ],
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
        self._sync_from_store()
        function = kwargs.get("function")
        inner = dict(kwargs.get("kwargs") or {})
        if function not in BOARD_ORDERS:
            raise ValueError("enqueue only accepts set_output, alert, set_mode or system")
        if not isinstance(kwargs.get("kwargs") or {}, dict):
            raise ValueError("enqueue kwargs must be an object")
        self._validate_order(function, inner)
        if not self._target_known(function, inner):
            name = inner.get("name", ALERT_COMPONENT)
            raise ValueError(f"unknown component: {name}")
        order_id = self.store.enqueue(function, inner)
        self.store.append_event(
            "rpc", f"enqueue:{function}", json.dumps(inner, ensure_ascii=False)
        )
        return {"status": "ok", "function": "enqueue", "kwargs": {"id": order_id}}

    def _clear_queue(self, kwargs: dict) -> dict:
        cleared = self.store.clear_orders()
        self.store.append_event("rpc", "clear_queue", f"cleared={cleared}")
        return {"status": "ok", "function": "clear_queue", "kwargs": {"cleared": cleared}}

    def _tick(self, kwargs: dict) -> dict:
        if "components" in kwargs:
            self._replace_components(kwargs["components"])
        else:
            self.components = self.store.load_components()
        self._record_climate(kwargs)
        self._record_telemetry(kwargs)
        action = self._select_action()
        if action["function"] != "noop":
            self.store.append_event(
                "board",
                action["function"],
                json.dumps(action["kwargs"], ensure_ascii=False),
            )
        else:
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

    def _record_telemetry(self, kwargs: dict) -> None:
        payload = {k: kwargs[k] for k in TELEMETRY_KEYS if k in kwargs and kwargs[k] is not None}
        if not payload and "components" not in kwargs:
            return
        stamp = datetime.now(timezone.utc).isoformat()
        self.store.append_telemetry(payload, recorded_at=stamp)
        self.telemetry = payload
        self.telemetry_at = stamp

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
        self.components = self.store.load_components() or self.components
        self.telemetry, self.telemetry_at = self.store.load_latest_telemetry()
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
            out_kwargs = dict(order.kwargs)
            if order.function == "set_output":
                out_kwargs.pop("force", None)
            return {"function": order.function, "kwargs": out_kwargs}
        return {"function": "noop", "kwargs": {}}

    def _vision_alert(self) -> dict | None:
        if self.camera is None:
            return None
        return self.camera.latest_alert()

    def _validate_order(self, function: str, kwargs: dict) -> None:
        if function == "set_output":
            name = kwargs.get("name")
            if not isinstance(name, str) or not name or not isinstance(kwargs.get("on"), bool):
                raise ValueError("set_output requires name and on")
            if "force" in kwargs and not isinstance(kwargs["force"], bool):
                raise ValueError("force must be a boolean")
            return
        if function == "set_mode":
            name = kwargs.get("name")
            if not isinstance(name, str) or not name or kwargs.get("mode") != "auto":
                raise ValueError("set_mode requires name and mode='auto'")
            return
        if function == "system":
            action = kwargs.get("action")
            if not isinstance(action, str) or action not in SYSTEM_ACTIONS:
                raise ValueError(f"system action must be one of {sorted(SYSTEM_ACTIONS)}")
            return
        if not isinstance(kwargs.get("on"), bool):
            raise ValueError("alert requires on")
        kwargs.setdefault("name", ALERT_COMPONENT)

    def _target_known(self, function: str, kwargs: dict) -> bool:
        if function == "system":
            return True
        if function == "set_mode":
            name = kwargs.get("name")
            return isinstance(name, str) and (name == "all" or name in self.components)
        name = kwargs.get("name", ALERT_COMPONENT)
        return isinstance(name, str) and name in self.components

    def _changes_state(self, function: str, kwargs: dict) -> bool:
        if not self._target_known(function, kwargs):
            return False
        if function in ("set_mode", "system"):
            return True
        name = kwargs.get("name", ALERT_COMPONENT)
        if function == "set_output" and kwargs.get("force") is True:
            is_manual = bool(self.telemetry.get(f"manual_{name}", False))
            return (self.components[name] is not kwargs["on"]) or (not is_manual)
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
