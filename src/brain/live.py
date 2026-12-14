from __future__ import annotations

import asyncio
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LiveState:
    """In-memory feed of API activity for the live dashboard (SSE + snapshot)."""

    def __init__(self, max_events: int = 80) -> None:
        self._lock = threading.Lock()
        self.version = 0
        self.events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self.last_tick: dict[str, Any] | None = None
        self.last_action: dict[str, Any] | None = None
        self.last_rpc: dict[str, Any] | None = None
        self.components: dict[str, bool] = {}
        self.queue_size = 0
        self.weather_status: dict[str, Any] | None = None
        self.prediction: dict[str, Any] | None = None
        self._waiters: list[asyncio.Event] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "version": self.version,
                "updated_at": _utc_now(),
                "last_tick": self.last_tick,
                "last_action": self.last_action,
                "last_rpc": self.last_rpc,
                "components": dict(self.components),
                "queue_size": self.queue_size,
                "weather_status": self.weather_status,
                "prediction": self.prediction,
                "events": list(self.events),
            }

    def record_rpc(self, function: str, kwargs: dict, response: dict) -> None:
        event = {
            "at": _utc_now(),
            "kind": "rpc",
            "function": function,
            "request_kwargs": kwargs,
            "response": response,
        }
        with self._lock:
            self.version += 1
            self.last_rpc = {
                "at": event["at"],
                "function": function,
                "response_function": response.get("function"),
                "status": response.get("status"),
            }
            if function == "tick":
                self.last_tick = {
                    "at": event["at"],
                    "temperature_c": kwargs.get("temperature_c"),
                    "humidity_pct": kwargs.get("humidity_pct"),
                    "components": kwargs.get("components") or {},
                }
                if isinstance(kwargs.get("components"), dict):
                    self.components = {
                        str(k): bool(v) for k, v in kwargs["components"].items()
                    }
                self.last_action = {
                    "at": event["at"],
                    "function": response.get("function"),
                    "kwargs": response.get("kwargs") or {},
                    "status": response.get("status"),
                }
            self.events.appendleft(event)
        self._notify()

    def set_queue_size(self, size: int) -> None:
        with self._lock:
            if self.queue_size == size:
                return
            self.version += 1
            self.queue_size = size
        self._notify()

    def set_weather_status(self, status: dict[str, Any]) -> None:
        with self._lock:
            self.version += 1
            self.weather_status = status
        self._notify()

    def set_prediction(self, prediction: dict[str, Any]) -> None:
        with self._lock:
            self.version += 1
            self.prediction = prediction
        self._notify()

    def register_waiter(self) -> asyncio.Event:
        event = asyncio.Event()
        with self._lock:
            self._waiters.append(event)
        return event

    def unregister_waiter(self, event: asyncio.Event) -> None:
        with self._lock:
            if event in self._waiters:
                self._waiters.remove(event)

    def _notify(self) -> None:
        with self._lock:
            waiters = list(self._waiters)
        loop = self._loop
        for waiter in waiters:
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(waiter.set)
            else:
                try:
                    waiter.set()
                except RuntimeError:
                    pass
