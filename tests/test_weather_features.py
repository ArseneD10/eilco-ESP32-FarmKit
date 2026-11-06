from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import TIMEZONE
from src.weather.features import (
    HUM_COL,
    TEMP_COL,
    build_combined_temp_features,
    build_single_cycle_features,
    check_prediction_ready,
    feature_columns_for_target,
)


def _synthetic_hourly(days: int = 45, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2024-01-01 00:00", tz=TIMEZONE)
    index = pd.date_range(start, periods=days * 24, freq="h", tz=TIMEZONE)
    temp = 10 + 5 * np.sin(np.arange(len(index)) / 24) + rng.normal(0, 0.3, len(index))
    hum = 60 + 10 * np.cos(np.arange(len(index)) / 24) + rng.normal(0, 1.0, len(index))
    return pd.DataFrame({TEMP_COL: temp, HUM_COL: hum}, index=index)


def test_feature_columns_match_notebook_contract():
    cols = feature_columns_for_target(TEMP_COL)
    assert cols[0] == "temperature_2m_jour_8h"
    assert cols[10] == "temperature_2m_jour_18h"
    assert cols[-2:] == ["month_sin", "month_cos"]
    assert len(cols) == 20


def test_complete_cycle_produces_finite_features():
    hourly = _synthetic_hourly()
    cycle_date = pd.Timestamp("2024-02-10", tz=TIMEZONE)
    temp_row = build_single_cycle_features(hourly, cycle_date, TEMP_COL)
    hum_row = build_single_cycle_features(hourly, cycle_date, HUM_COL)
    combined = build_combined_temp_features(hourly, cycle_date)

    assert temp_row is not None
    assert hum_row is not None
    assert combined is not None
    assert np.isfinite(temp_row.values).all()
    assert np.isfinite(hum_row.values).all()
    assert len(combined) == 38


def test_missing_day_hour_makes_prediction_not_ready():
    hourly = _synthetic_hourly()
    cycle_date = pd.Timestamp("2024-02-10", tz=TIMEZONE)
    drop_ts = cycle_date + pd.Timedelta(hours=12)
    hourly = hourly.drop(index=drop_ts)

    ready, missing = check_prediction_ready(hourly, cycle_date)
    assert ready is False
    assert any("temperature_jour_12h" in item for item in missing)
