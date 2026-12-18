#!/usr/bin/env python3
"""Long-polling Telegram bot: same Brain as the API, separate process (option B)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.brain.camera import DirectoryCamera
from src.brain.service import Brain
from src.config import VISION_WEIGHTS_PATH
from src.telegram.bot import build_application
from src.telegram.config import load_telegram_config
from src.vision.inference import VisionInference
from src.weather.service import WeatherService


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def main() -> None:
    _load_dotenv(ROOT / ".env")
    token, allowed = load_telegram_config()

    vision = VisionInference()
    if VISION_WEIGHTS_PATH.exists():
        try:
            vision.load()
        except FileNotFoundError:
            pass

    weather = WeatherService()
    weather.load_models()

    brain = Brain(weather=weather, camera=DirectoryCamera(vision=vision))

    app = build_application(token, brain, allowed)
    app.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
