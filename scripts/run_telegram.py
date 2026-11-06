#!/usr/bin/env python3
"""Long-polling Telegram bot: same Brain as the API, separate process (option B)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.brain.camera import DirectoryCamera
from src.brain.service import Brain
from src.config import WEATHER_HUMIDITY_MODEL_PATH, WEATHER_TEMP_MODEL_PATH
from src.telegram.bot import build_application
from src.telegram.config import load_telegram_config
from src.vision.inference import VisionInference
from src.weather.service import WeatherService


def main() -> None:
    token, allowed = load_telegram_config()

    vision = VisionInference()
    if WEATHER_TEMP_MODEL_PATH.exists() and WEATHER_HUMIDITY_MODEL_PATH.exists():
        try:
            vision.load()
        except FileNotFoundError:
            pass

    weather = WeatherService()
    weather.load_models()

    brain = Brain(weather=weather, camera=DirectoryCamera(vision=vision))

    app = build_application(token, brain, allowed)
    app.run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
