from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from src.brain.camera import DirectoryCamera
from src.brain.live import LiveState
from src.brain.service import Brain
from src.config import TIMEZONE
from src.dashboard.routes import mount_dashboard
from src.vision.inference import VisionInference
from src.weather.service import WeatherService


class WeatherReadingIn(BaseModel):
    observed_at: datetime | None = None
    temperature_c: float = Field(..., description="Température en °C")
    humidity_pct: float = Field(..., ge=0, le=100, description="Humidité relative en %")


class RpcIn(BaseModel):
    function: str
    kwargs: dict = Field(default_factory=dict)


def create_app(
    *,
    weather: WeatherService | None = None,
    vision: VisionInference | None = None,
    brain: Brain | None = None,
    live: LiveState | None = None,
    bootstrap_weather: bool = True,
    load_vision: bool = True,
) -> FastAPI:
    weather_service = weather or WeatherService()
    vision_inference = vision or VisionInference()
    live_state = live or (brain.live if brain is not None else LiveState())
    brain_service = brain or Brain(
        weather=weather_service,
        camera=DirectoryCamera(vision=vision_inference),
        live=live_state,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        import asyncio

        brain_service.live.bind_loop(asyncio.get_running_loop())
        weather_service.load_models()
        if bootstrap_weather:
            inserted = weather_service.bootstrap_openmeteo()
            print(f"Open-Meteo bootstrap: {inserted} hourly rows stored")
        if load_vision:
            try:
                vision_inference.load()
                print("Vision model loaded")
            except FileNotFoundError as exc:
                print(f"Vision model not loaded: {exc}")
        yield

    app = FastAPI(title="Projet Electronique Inference API", lifespan=lifespan)

    @app.get("/")
    def health():
        return {
            "status": "success",
            "message": "Connecté avec succès depuis un autre appareil !",
            "dashboard": "/dashboard",
        }

    @app.post("/rpc")
    def rpc(body: RpcIn):
        return brain_service.handle(body.function, body.kwargs)

    @app.post("/vision")
    async def vision_predict(file: Annotated[UploadFile, File(...)]):
        if vision_inference.model is None:
            raise HTTPException(
                status_code=503,
                detail="Vision model not exported. Run scripts/export_vision.py first.",
            )
        content = await file.read()
        try:
            result = vision_inference.predict_bytes(content)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid image: {exc}") from exc
        return {"status": "ok", **result}

    @app.post("/weather/reading")
    def weather_reading(body: WeatherReadingIn):
        observed_at = body.observed_at
        if observed_at is None:
            observed_at = pd.Timestamp.now(tz=TIMEZONE)
        else:
            observed_at = pd.Timestamp(observed_at)
            if observed_at.tzinfo is None:
                observed_at = observed_at.tz_localize(TIMEZONE)
            else:
                observed_at = observed_at.tz_convert(TIMEZONE)

        weather_service.record_board_reading(
            observed_at=observed_at,
            temperature_c=body.temperature_c,
            humidity_pct=body.humidity_pct,
        )
        return {"status": "ok", "observed_at": observed_at.isoformat()}

    @app.get("/weather/predict")
    def weather_predict():
        return weather_service.predict()

    @app.get("/weather/status")
    def weather_status():
        return weather_service.status()

    mount_dashboard(app, brain_service)
    return app


app = create_app()
