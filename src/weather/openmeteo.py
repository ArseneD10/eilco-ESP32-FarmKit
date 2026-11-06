from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import requests

from src.config import DEFAULT_LAT, DEFAULT_LON, OPENMETEO_ARCHIVE_MONTHS, OPENMETEO_PAST_DAYS, TIMEZONE
from src.weather.features import HUM_COL, TEMP_COL

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def _parse_hourly_payload(payload: dict) -> pd.DataFrame:
    hourly = payload.get("hourly")
    if not hourly:
        raise ValueError(f"Open-Meteo response missing hourly data: {payload}")
    df = pd.DataFrame(hourly)
    df["time"] = pd.to_datetime(df["time"])
    df = df.set_index("time")
    df.index = df.index.tz_localize(TIMEZONE, ambiguous="NaT", nonexistent="shift_forward")
    df = df.loc[df.index.notna()]
    return df[[TEMP_COL, HUM_COL]].astype(float)


def fetch_archive(
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
    start: date | None = None,
    end: date | None = None,
) -> pd.DataFrame:
    if end is None:
        end = date.today() - timedelta(days=5)
    if start is None:
        start = end - timedelta(days=30 * OPENMETEO_ARCHIVE_MONTHS)

    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": [TEMP_COL, HUM_COL],
        "timezone": TIMEZONE,
    }
    response = requests.get(ARCHIVE_URL, params=params, timeout=120)
    response.raise_for_status()
    return _parse_hourly_payload(response.json())


def fetch_recent_past_days(
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
    past_days: int = OPENMETEO_PAST_DAYS,
) -> pd.DataFrame:
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": [TEMP_COL, HUM_COL],
        "timezone": TIMEZONE,
        "past_days": past_days,
        "forecast_days": 0,
    }
    response = requests.get(FORECAST_URL, params=params, timeout=120)
    response.raise_for_status()
    return _parse_hourly_payload(response.json())


def fetch_bootstrap_history(
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
) -> pd.DataFrame:
    archive = fetch_archive(lat=lat, lon=lon)
    recent = fetch_recent_past_days(lat=lat, lon=lon)
    combined = pd.concat([archive, recent])
    combined = combined[~combined.index.duplicated(keep="last")].sort_index()
    return combined
