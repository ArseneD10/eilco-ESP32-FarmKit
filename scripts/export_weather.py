#!/usr/bin/env python3
"""Train Ridge weather models and export joblib artifacts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import joblib
import pandas as pd
import requests
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.config import MODELS_DIR, WEATHER_HUMIDITY_MODEL_PATH, WEATHER_TEMP_MODEL_PATH
from src.weather.features import HUM_COL, TEMP_COL, build_day_night_dataset


def fetch_weather_data(start: str, end: str, lat: float, lon: float) -> pd.DataFrame:
    url = "https://archive-api.open-meteo.com/v1/archive"
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start,
        "end_date": end,
        "hourly": [TEMP_COL, HUM_COL],
        "timezone": "Europe/Paris",
    }
    response = requests.get(url, params=params, timeout=180)
    response.raise_for_status()
    payload = response.json()
    df = pd.DataFrame(payload["hourly"])
    df["time"] = pd.to_datetime(df["time"])
    return df.set_index("time")


def train_and_evaluate(X: pd.DataFrame, y: pd.DataFrame, label: str, test_ratio: float = 0.2):
    split_idx = int(len(X) * (1 - test_ratio))
    x_train, x_test = X.iloc[:split_idx], X.iloc[split_idx:]
    y_train, y_test = y.iloc[:split_idx], y.iloc[split_idx:]

    model = Pipeline([("scaler", StandardScaler()), ("linear", Ridge(alpha=1.0))])
    model.fit(x_train, y_train)
    y_pred = model.predict(x_test)

    mae = mean_absolute_error(y_test, y_pred)
    rmse = root_mean_squared_error(y_test, y_pred)
    r2 = r2_score(y_test, y_pred)
    print(f"=== {label} ===")
    print(f"MAE: {mae:.2f} | RMSE: {rmse:.2f} | R²: {r2:.3f}")

    model.fit(X, y.values.ravel())
    return model


def main() -> None:
    parser = argparse.ArgumentParser(description="Export weather Ridge models")
    parser.add_argument("--start", default="2018-01-01")
    parser.add_argument("--end", default="2025-12-31")
    parser.add_argument("--lat", type=float, default=50.6292)
    parser.add_argument("--lon", type=float, default=3.0573)
    args = parser.parse_args()

    print("Downloading Open-Meteo archive...")
    df_raw = fetch_weather_data(args.start, args.end, args.lat, args.lon)

    x_temp, y_temp = build_day_night_dataset(df_raw, target_col=TEMP_COL, target_mode="mean")
    x_hum, y_hum = build_day_night_dataset(df_raw, target_col=HUM_COL, target_mode="mean")
    x_combined = pd.concat([x_temp, x_hum.drop(columns=["month_sin", "month_cos"])], axis=1)

    print(f"Samples: temp={len(x_temp)}, hum={len(x_hum)}, combined={len(x_combined)}")

    temp_model = train_and_evaluate(x_combined, y_temp, "Température nuit (features temp+hum)")
    hum_model = train_and_evaluate(x_hum, y_hum, "Humidité nuit")

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(temp_model, WEATHER_TEMP_MODEL_PATH)
    joblib.dump(hum_model, WEATHER_HUMIDITY_MODEL_PATH)
    print(f"Saved {WEATHER_TEMP_MODEL_PATH}")
    print(f"Saved {WEATHER_HUMIDITY_MODEL_PATH}")


if __name__ == "__main__":
    main()
