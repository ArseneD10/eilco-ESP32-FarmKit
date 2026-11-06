from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from src.config import TIMEZONE, WEATHER_DB_PATH
from src.weather.features import HUM_COL, TEMP_COL

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    observed_at TEXT NOT NULL,
    temperature_c REAL NOT NULL,
    humidity_pct REAL NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('openmeteo', 'board'))
);
CREATE INDEX IF NOT EXISTS idx_readings_observed_at ON readings(observed_at);
"""


def floor_hour(ts: pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize(TIMEZONE, ambiguous="NaT", nonexistent="shift_forward")
    return ts.tz_convert("UTC").floor("h").tz_convert(TIMEZONE)


class WeatherStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or WEATHER_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def insert_reading(
        self,
        observed_at: pd.Timestamp,
        temperature_c: float,
        humidity_pct: float,
        source: str,
    ) -> None:
        ts = floor_hour(observed_at)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO readings (observed_at, temperature_c, humidity_pct, source)
                VALUES (?, ?, ?, ?)
                """,
                (ts.isoformat(), float(temperature_c), float(humidity_pct), source),
            )

    def insert_openmeteo_batch(self, hourly: pd.DataFrame) -> int:
        count = 0
        with self._connect() as conn:
            for ts, row in hourly.iterrows():
                ts = floor_hour(pd.Timestamp(ts))
                iso = ts.isoformat()
                board_exists = conn.execute(
                    "SELECT 1 FROM readings WHERE observed_at = ? AND source = 'board' LIMIT 1",
                    (iso,),
                ).fetchone()
                if board_exists:
                    continue
                conn.execute(
                    "DELETE FROM readings WHERE observed_at = ? AND source = 'openmeteo'",
                    (iso,),
                )
                conn.execute(
                    """
                    INSERT INTO readings (observed_at, temperature_c, humidity_pct, source)
                    VALUES (?, ?, ?, 'openmeteo')
                    """,
                    (iso, float(row[TEMP_COL]), float(row[HUM_COL])),
                )
                count += 1
        return count

    def load_raw_readings(self) -> pd.DataFrame:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT observed_at, temperature_c, humidity_pct, source FROM readings ORDER BY observed_at"
            ).fetchall()
        if not rows:
            return pd.DataFrame(columns=[TEMP_COL, HUM_COL, "source"])

        df = pd.DataFrame([dict(r) for r in rows])
        df["observed_at"] = df["observed_at"].map(lambda value: pd.Timestamp(value).tz_convert(TIMEZONE))
        return df

    def to_hourly_dataframe(self) -> pd.DataFrame:
        raw = self.load_raw_readings()
        if raw.empty:
            return pd.DataFrame(
                columns=[TEMP_COL, HUM_COL],
                index=pd.DatetimeIndex([], tz=TIMEZONE, name="time"),
            )

        raw["hour"] = raw["observed_at"].dt.tz_convert("UTC").dt.floor("h").dt.tz_convert(TIMEZONE)
        parts: list[pd.DataFrame] = []
        for hour, group in raw.groupby("hour"):
            board = group[group["source"] == "board"]
            chosen = board if not board.empty else group
            parts.append(
                pd.DataFrame(
                    {
                        TEMP_COL: [chosen["temperature_c"].mean()],
                        HUM_COL: [chosen["humidity_pct"].mean()],
                    },
                    index=pd.DatetimeIndex([hour]),
                )
            )
        hourly = pd.concat(parts).sort_index()
        hourly.index.name = "time"
        return hourly

    def history_depth(self) -> dict[str, int | str | None]:
        hourly = self.to_hourly_dataframe()
        if hourly.empty:
            return {"readings": 0, "first": None, "last": None}
        return {
            "readings": len(hourly),
            "first": hourly.index.min().isoformat(),
            "last": hourly.index.max().isoformat(),
        }
