from __future__ import annotations

from pathlib import Path

import joblib
import pandas as pd

from src.config import (
    DEFAULT_LAT,
    DEFAULT_LON,
    TIMEZONE,
    WEATHER_HUMIDITY_MODEL_PATH,
    WEATHER_TEMP_MODEL_PATH,
)
from src.weather.features import (
    HUM_COL,
    TEMP_COL,
    build_combined_temp_features,
    build_single_cycle_features,
    check_prediction_ready,
    cycle_date_for_timestamp,
)
from src.weather.openmeteo import fetch_bootstrap_history
from src.weather.store import WeatherStore


class WeatherService:
    def __init__(
        self,
        store: WeatherStore | None = None,
        temp_model_path: Path | None = None,
        humidity_model_path: Path | None = None,
        lat: float = DEFAULT_LAT,
        lon: float = DEFAULT_LON,
    ) -> None:
        self.store = store or WeatherStore()
        self.temp_model_path = temp_model_path or WEATHER_TEMP_MODEL_PATH
        self.humidity_model_path = humidity_model_path or WEATHER_HUMIDITY_MODEL_PATH
        self.lat = lat
        self.lon = lon
        self._temp_model = None
        self._humidity_model = None

    def load_models(self) -> None:
        if self.temp_model_path.exists():
            self._temp_model = joblib.load(self.temp_model_path)
        if self.humidity_model_path.exists():
            self._humidity_model = joblib.load(self.humidity_model_path)

    def bootstrap_openmeteo(self) -> int:
        hourly = fetch_bootstrap_history(lat=self.lat, lon=self.lon)
        return self.store.insert_openmeteo_batch(hourly)

    def record_board_reading(
        self,
        observed_at: pd.Timestamp,
        temperature_c: float,
        humidity_pct: float,
    ) -> None:
        self.store.insert_reading(
            observed_at=observed_at,
            temperature_c=temperature_c,
            humidity_pct=humidity_pct,
            source="board",
        )

    def hourly_data(self) -> pd.DataFrame:
        return self.store.to_hourly_dataframe()

    def status(self, cycle_date: pd.Timestamp | None = None) -> dict:
        hourly = self.hourly_data()
        if cycle_date is None:
            cycle_date = cycle_date_for_timestamp(pd.Timestamp.now(tz=TIMEZONE))
        ready, missing = check_prediction_ready(hourly, cycle_date)
        day_hours_present = [
            h for h in range(8, 19) if self._has_hour(hourly, cycle_date, h)
        ]
        return {
            "cycle_date": cycle_date.date().isoformat(),
            "ready": ready,
            "missing": missing,
            "day_hours_present": day_hours_present,
            "history": self.store.history_depth(),
            "models_loaded": {
                "temperature": self._temp_model is not None,
                "humidity": self._humidity_model is not None,
            },
        }

    def predict(self, cycle_date: pd.Timestamp | None = None) -> dict:
        hourly = self.hourly_data()
        if cycle_date is None:
            cycle_date = cycle_date_for_timestamp(pd.Timestamp.now(tz=TIMEZONE))

        ready, missing = check_prediction_ready(hourly, cycle_date)
        if not ready:
            return {
                "status": "not_ready",
                "cycle_date": cycle_date.date().isoformat(),
                "missing": missing,
            }

        if self._temp_model is None or self._humidity_model is None:
            return {
                "status": "not_ready",
                "cycle_date": cycle_date.date().isoformat(),
                "missing": ["models_not_exported"],
            }

        x_temp = build_combined_temp_features(hourly, cycle_date)
        x_hum = build_single_cycle_features(hourly, cycle_date, HUM_COL)
        if x_temp is None or x_hum is None:
            return {
                "status": "not_ready",
                "cycle_date": cycle_date.date().isoformat(),
                "missing": ["feature_build_failed"],
            }

        temp_pred = float(self._temp_model.predict(x_temp.to_frame().T)[0])
        hum_pred = float(self._humidity_model.predict(x_hum.to_frame().T)[0])

        return {
            "status": "ok",
            "cycle_date": cycle_date.date().isoformat(),
            "temperature_night_c": round(temp_pred, 2),
            "humidity_night_pct": round(hum_pred, 2),
        }

    @staticmethod
    def _has_hour(hourly: pd.DataFrame, cycle_date: pd.Timestamp, hour: int) -> bool:
        if hourly.empty:
            return False
        ts = cycle_date + pd.Timedelta(hours=hour)
        return ts in hourly.index
