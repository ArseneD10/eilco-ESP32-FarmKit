from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from src.brain.service import Brain

PAGE_PATH = Path(__file__).with_name("page.html")


def enrich_snapshot(brain: Brain) -> dict:
    snap = brain.live.snapshot()
    snap["components"] = dict(brain.components)
    snap["queue_size"] = brain.store.count()
    try:
        snap["weather_status"] = brain.weather.status()
    except Exception as exc:  # noqa: BLE001 — dashboard must stay up
        snap["weather_status"] = {"error": str(exc)}
    try:
        prediction = brain.weather.predict()
        if prediction.get("status") == "ok":
            snap["prediction"] = {
                "status": "ok",
                "cycle_date": prediction.get("cycle_date"),
                "temperature_night_c": prediction.get("temperature_night_c"),
                "humidity_night_pct": prediction.get("humidity_night_pct"),
            }
        else:
            snap["prediction"] = {
                "status": "not_ready",
                "cycle_date": prediction.get("cycle_date"),
                "missing": prediction.get("missing", []),
            }
    except Exception as exc:  # noqa: BLE001
        snap["prediction"] = {"status": "error", "detail": str(exc)}
    return snap


def mount_dashboard(app: FastAPI, brain: Brain) -> None:
    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard_page():
        return PAGE_PATH.read_text(encoding="utf-8")

    @app.get("/dashboard/state")
    def dashboard_state():
        return enrich_snapshot(brain)

    @app.get("/dashboard/stream")
    async def dashboard_stream(request: Request):
        live = brain.live
        if live._loop is None:
            live.bind_loop(asyncio.get_running_loop())

        async def event_gen():
            waiter = live.register_waiter()
            try:
                payload = enrich_snapshot(brain)
                yield f"data: {json.dumps(payload, default=str)}\n\n"
                last_version = payload["version"]
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        await asyncio.wait_for(waiter.wait(), timeout=2.0)
                    except TimeoutError:
                        payload = enrich_snapshot(brain)
                        yield f"data: {json.dumps(payload, default=str)}\n\n"
                        last_version = payload["version"]
                        continue
                    waiter.clear()
                    payload = enrich_snapshot(brain)
                    if payload["version"] != last_version:
                        last_version = payload["version"]
                        yield f"data: {json.dumps(payload, default=str)}\n\n"
            finally:
                live.unregister_waiter(waiter)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
