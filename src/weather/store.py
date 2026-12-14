from __future__ import annotations

import csv
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

try:
    import fcntl
except ImportError:  # pragma: no cover — Windows fallback
    fcntl = None  # type: ignore[assignment]

from src.config import TIMEZONE, WEATHER_CSV_PATH
from src.weather.features import HUM_COL, TEMP_COL

WEATHER_COLUMNS = ["observed_at", "temperature_c", "humidity_pct", "source"]

_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[Path, threading.RLock] = {}


def _get_thread_lock(path: Path) -> threading.RLock:
    resolved = path.resolve()
    with _LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _THREAD_LOCKS[resolved] = lock
        return lock


def floor_hour(ts: pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize(TIMEZONE, ambiguous="NaT", nonexistent="shift_forward")
    return ts.tz_convert("UTC").floor("h").tz_convert(TIMEZONE)


class WeatherStore:
    def __init__(self, db_path: Path | None = None) -> None:
        if db_path is None:
            self.csv_path = WEATHER_CSV_PATH
        else:
            p = Path(db_path)
            self.csv_path = p.with_suffix(".csv") if p.suffix == ".db" else p
        self.db_path = self.csv_path
        self._lock_path = self.csv_path.parent / f".{self.csv_path.name}.lock"
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_header()

    @contextmanager
    def _locked(self):
        tlock = _get_thread_lock(self.csv_path)
        with tlock:
            self.csv_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._lock_path, "a+", encoding="utf-8") as lock_file:
                if fcntl is not None:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    if fcntl is not None:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _ensure_header(self) -> None:
        with self._locked():
            if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
                self._write_rows_unlocked([])

    def _read_rows_unlocked(self) -> list[dict[str, str]]:
        if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
            return []
        with open(self.csv_path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            return [dict(row) for row in reader if row.get("observed_at")]

    def _write_rows_unlocked(self, rows: list[dict[str, object]]) -> None:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{self.csv_path.stem}_", suffix=".tmp", dir=self.csv_path.parent
        )
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=WEATHER_COLUMNS)
                writer.writeheader()
                for row in rows:
                    writer.writerow({col: row.get(col, "") for col in WEATHER_COLUMNS})
            os.replace(tmp_name, self.csv_path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def insert_reading(
        self,
        observed_at: pd.Timestamp,
        temperature_c: float,
        humidity_pct: float,
        source: str,
    ) -> None:
        if source not in ("openmeteo", "board"):
            raise ValueError(f"invalid weather source: {source}")
        ts = floor_hour(observed_at)
        new_row = {
            "observed_at": ts.isoformat(),
            "temperature_c": repr(float(temperature_c)),
            "humidity_pct": repr(float(humidity_pct)),
            "source": source,
        }
        with self._locked():
            need_header = not self.csv_path.exists() or self.csv_path.stat().st_size == 0
            with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=WEATHER_COLUMNS)
                if need_header:
                    writer.writeheader()
                writer.writerow(new_row)

    def insert_openmeteo_batch(self, hourly: pd.DataFrame) -> int:
        with self._locked():
            existing = self._read_rows_unlocked()
            board_hours = {
                row["observed_at"] for row in existing if row.get("source") == "board"
            }

            incoming: dict[str, dict[str, str]] = {}
            count = 0
            for ts, row in hourly.iterrows():
                ts_norm = floor_hour(pd.Timestamp(ts))
                iso = ts_norm.isoformat()
                if iso in board_hours:
                    continue
                incoming[iso] = {
                    "observed_at": iso,
                    "temperature_c": repr(float(row[TEMP_COL])),
                    "humidity_pct": repr(float(row[HUM_COL])),
                    "source": "openmeteo",
                }
                count += 1

            kept = [
                row
                for row in existing
                if not (row.get("source") == "openmeteo" and row.get("observed_at") in incoming)
            ]
            kept.extend(incoming.values())
            self._write_rows_unlocked(kept)
            return count

    def load_raw_readings(self) -> pd.DataFrame:
        with self._locked():
            rows = self._read_rows_unlocked()
        if not rows:
            return pd.DataFrame(columns=[TEMP_COL, HUM_COL, "source"])

        parsed = [
            {
                "observed_at": pd.Timestamp(r["observed_at"]).tz_convert(TIMEZONE),
                "temperature_c": float(r["temperature_c"]),
                "humidity_pct": float(r["humidity_pct"]),
                "source": r["source"],
            }
            for r in rows
        ]
        df = pd.DataFrame(parsed)
        return df.sort_values("observed_at").reset_index(drop=True)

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
