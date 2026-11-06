"""Feature engineering aligned with note.ipynb day/night cycles (8h -> 8h)."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

from src.config import TIMEZONE

TEMP_COL = "temperature_2m"
HUM_COL = "relative_humidity_2m"
DAY_HOURS = list(range(8, 19))  # 8h .. 18h inclusive
NIGHT_HOURS = list(range(19, 24)) + list(range(0, 8))  # 19h .. 7h


def _normalize_cycle_date(cycle_date: pd.Timestamp, tz) -> pd.Timestamp:
    cycle_date = pd.Timestamp(cycle_date).normalize()
    if tz is None:
        return cycle_date
    if cycle_date.tzinfo is None:
        return cycle_date.tz_localize(tz)
    return cycle_date.tz_convert(tz)


def _ensure_hourly_index(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        raise TypeError("hourly dataframe must use a DatetimeIndex")
    if out.index.tz is None:
        out.index = out.index.tz_localize(
            TIMEZONE,
            ambiguous="NaT",
            nonexistent="shift_forward",
        )
        out = out.loc[out.index.notna()]
    else:
        out.index = out.index.tz_convert(TIMEZONE)
    out = out.sort_index()
    return out


def _attach_cycle_columns(df: pd.DataFrame) -> pd.DataFrame:
    data = _ensure_hourly_index(df)
    shifted = data.index - pd.Timedelta(hours=8)
    data = data.assign(
        cycle_date=shifted.floor("D").normalize(),
        cycle_hour=shifted.hour,
    )
    return data


def feature_columns_for_target(target_col: str) -> list[str]:
    hour_cols = [f"{target_col}_jour_{h}h" for h in DAY_HOURS]
    stat_cols = [
        f"{target_col}_mean_jour_J",
        f"{target_col}_std_jour_J",
        f"{target_col}_mean_nuit_J-1",
        f"{target_col}_mean_jour_7j",
        f"{target_col}_mean_jour_30j",
        f"{target_col}_mean_nuit_7j",
        f"{target_col}_mean_nuit_30j",
        "month_sin",
        "month_cos",
    ]
    return hour_cols + stat_cols


def build_day_night_dataset(
    df: pd.DataFrame,
    target_col: str,
    target_mode: Literal["mean", "min", "hourly"] = "mean",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Training dataset (drops incomplete cycles), same contract as the notebook."""
    data = _attach_cycle_columns(df[[target_col]].copy())

    day_df = data[data["cycle_hour"] < 11]
    night_df = data[data["cycle_hour"] >= 11]

    valid_days = day_df.groupby("cycle_date").size() == 11
    valid_nights = night_df.groupby("cycle_date").size() == 13
    valid_cycles = valid_days & valid_nights
    valid_dates = valid_cycles[valid_cycles].index

    day_df = day_df[day_df["cycle_date"].isin(valid_dates)]
    night_df = night_df[night_df["cycle_date"].isin(valid_dates)]

    x_day_hours = day_df.pivot(index="cycle_date", columns="cycle_hour", values=target_col)
    x_day_hours.columns = [f"{target_col}_jour_{h + 8}h" for h in x_day_hours.columns]

    day_mean = day_df.groupby("cycle_date")[target_col].mean()
    night_mean = night_df.groupby("cycle_date")[target_col].mean()

    features = pd.DataFrame(index=valid_dates)
    features[f"{target_col}_mean_jour_J"] = day_mean
    features[f"{target_col}_std_jour_J"] = day_df.groupby("cycle_date")[target_col].std()
    features[f"{target_col}_mean_nuit_J-1"] = night_mean.shift(1)
    features[f"{target_col}_mean_jour_7j"] = day_mean.rolling(window=7, min_periods=7).mean()
    features[f"{target_col}_mean_jour_30j"] = day_mean.rolling(window=30, min_periods=30).mean()
    features[f"{target_col}_mean_nuit_7j"] = night_mean.shift(1).rolling(window=7, min_periods=7).mean()
    features[f"{target_col}_mean_nuit_30j"] = night_mean.shift(1).rolling(window=30, min_periods=30).mean()
    features["month_sin"] = np.sin(2 * np.pi * features.index.month / 12)
    features["month_cos"] = np.cos(2 * np.pi * features.index.month / 12)

    x = pd.concat([x_day_hours, features], axis=1)

    if target_mode == "mean":
        y = night_mean.rename(f"target_{target_col}_nuit_mean").to_frame()
    elif target_mode == "min":
        y = (
            night_df.groupby("cycle_date")[target_col]
            .min()
            .rename(f"target_{target_col}_nuit_min")
            .to_frame()
        )
    elif target_mode == "hourly":
        y = night_df.pivot(index="cycle_date", columns="cycle_hour", values=target_col)
        y.columns = [f"target_{target_col}_{(h + 8) % 24}h" for h in y.columns]
    else:
        raise ValueError("target_mode must be 'mean', 'min', or 'hourly'")

    dataset = pd.concat([x, y], axis=1).dropna()
    return dataset[x.columns], dataset[y.columns]


def _cycle_day_night_means(hourly: pd.DataFrame, col: str) -> tuple[pd.Series, pd.Series]:
    data = _attach_cycle_columns(hourly[[col]].copy())
    day = data[data["cycle_hour"] < 11].groupby("cycle_date")[col].mean()
    night = data[data["cycle_hour"] >= 11].groupby("cycle_date")[col].mean()
    return day, night


def _hourly_values_for_cycle(hourly: pd.DataFrame, cycle_date: pd.Timestamp, col: str) -> dict[int, float]:
    cycle_date = _normalize_cycle_date(cycle_date, hourly.index.tz)

    values: dict[int, float] = {}
    for hour in DAY_HOURS:
        ts = cycle_date + pd.Timedelta(hours=hour)
        if ts in hourly.index:
            values[hour] = float(hourly.loc[ts, col])
        else:
            nearest = hourly.loc[(hourly.index >= ts - pd.Timedelta(minutes=30)) & (hourly.index < ts + pd.Timedelta(minutes=30))]
            if not nearest.empty:
                values[hour] = float(nearest[col].iloc[0])
    return values


def build_single_cycle_features(
    hourly: pd.DataFrame,
    cycle_date: pd.Timestamp,
    target_col: str,
) -> pd.Series | None:
    """Build one feature row for inference; None if rolling stats are not ready."""
    hourly = _ensure_hourly_index(hourly)
    cycle_date = _normalize_cycle_date(cycle_date, hourly.index.tz)

    day_vals = _hourly_values_for_cycle(hourly, cycle_date, target_col)
    if len(day_vals) != len(DAY_HOURS):
        return None

    day_mean_series, night_mean_series = _cycle_day_night_means(hourly, target_col)
    if cycle_date not in day_mean_series.index:
        return None

    day_mean = float(day_mean_series.loc[cycle_date])
    day_std = float(pd.Series([day_vals[h] for h in DAY_HOURS]).std())

    prev_night_date = cycle_date - pd.Timedelta(days=1)
    if prev_night_date not in night_mean_series.index:
        return None
    prev_night_mean = float(night_mean_series.loc[prev_night_date])

    day_hist = day_mean_series.loc[:cycle_date]
    night_hist = night_mean_series.loc[:prev_night_date]

    if len(day_hist) < 30 or len(night_hist) < 30:
        return None

    mean_jour_7j = float(day_hist.tail(7).mean())
    mean_jour_30j = float(day_hist.tail(30).mean())
    mean_nuit_7j = float(night_hist.tail(7).mean())
    mean_nuit_30j = float(night_hist.tail(30).mean())

    row: dict[str, float] = {}
    for hour in DAY_HOURS:
        row[f"{target_col}_jour_{hour}h"] = day_vals[hour]
    row[f"{target_col}_mean_jour_J"] = day_mean
    row[f"{target_col}_std_jour_J"] = day_std
    row[f"{target_col}_mean_nuit_J-1"] = prev_night_mean
    row[f"{target_col}_mean_jour_7j"] = mean_jour_7j
    row[f"{target_col}_mean_jour_30j"] = mean_jour_30j
    row[f"{target_col}_mean_nuit_7j"] = mean_nuit_7j
    row[f"{target_col}_mean_nuit_30j"] = mean_nuit_30j
    row["month_sin"] = float(np.sin(2 * np.pi * cycle_date.month / 12))
    row["month_cos"] = float(np.cos(2 * np.pi * cycle_date.month / 12))

    columns = feature_columns_for_target(target_col)
    return pd.Series(row, index=columns, name=cycle_date)


def build_combined_temp_features(hourly: pd.DataFrame, cycle_date: pd.Timestamp) -> pd.Series | None:
    temp = build_single_cycle_features(hourly, cycle_date, TEMP_COL)
    hum = build_single_cycle_features(hourly, cycle_date, HUM_COL)
    if temp is None or hum is None:
        return None
    hum_without_season = hum.drop(labels=["month_sin", "month_cos"])
    return pd.concat([temp, hum_without_season])


def check_prediction_ready(hourly: pd.DataFrame, cycle_date: pd.Timestamp | None = None) -> tuple[bool, list[str]]:
    """Return readiness and human-readable missing items."""
    hourly = _ensure_hourly_index(hourly)
    if cycle_date is None:
        shifted = pd.Timestamp.now(tz=hourly.index.tz) - pd.Timedelta(hours=8)
        cycle_date = shifted.floor("D").normalize()
    else:
        cycle_date = _normalize_cycle_date(cycle_date, hourly.index.tz)

    missing: list[str] = []

    for col, label in ((TEMP_COL, "temperature"), (HUM_COL, "humidity")):
        day_vals = _hourly_values_for_cycle(hourly, cycle_date, col)
        for hour in DAY_HOURS:
            if hour not in day_vals:
                missing.append(f"{label}_jour_{hour}h")

    _, night_mean = _cycle_day_night_means(hourly, TEMP_COL)
    prev = cycle_date - pd.Timedelta(days=1)
    if prev not in night_mean.index:
        missing.append("previous_night_incomplete")

    day_mean, _ = _cycle_day_night_means(hourly, TEMP_COL)
    if len(day_mean.loc[:cycle_date]) < 30:
        missing.append("need_30_day_cycles")
    if len(night_mean.loc[: prev]) < 30:
        missing.append("need_30_night_cycles")

    return len(missing) == 0, missing


def cycle_date_for_timestamp(ts: pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    if ts.tz is None:
        ts = ts.tz_localize(TIMEZONE)
    else:
        ts = ts.tz_convert(TIMEZONE)
    return (ts - pd.Timedelta(hours=8)).floor("D").normalize()
