from __future__ import annotations

import csv
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover — Windows fallback
    fcntl = None  # type: ignore[assignment]

from src.config import (
    BRAIN_COMPONENTS_CSV_PATH,
    BRAIN_DB_PATH,
    BRAIN_EVENTS_CSV_PATH,
    BRAIN_ORDERS_CSV_PATH,
    BRAIN_TELEMETRY_CSV_PATH,
)

ORDERS_COLUMNS = ["id", "function", "kwargs_json", "created_at"]
COMPONENTS_COLUMNS = ["name", "state", "updated_at"]
EVENTS_COLUMNS = ["at", "source", "function", "detail", "status"]

TELEMETRY_FLOAT_FIELDS = {
    "temperature_c",
    "humidity_pct",
    "soil_humidity_pct",
    "water_level_pct",
    "light_pct",
}
TELEMETRY_INT_FIELDS = {
    "light_raw",
    "rain_raw",
    "distance_cm",
    "irrigation_count",
}
TELEMETRY_BOOL_FIELDS = {
    "raining",
    "pir_motion",
    "night_mode",
    "water_low",
    "alarm_armed",
    "manual_pompe",
    "manual_led",
    "manual_ventilateur",
    "manual_porte",
    "pir_only_at_night",
    "pump_cooldown",
    "temp_anomaly",
}
TELEMETRY_COLUMNS = [
    "recorded_at",
    "temperature_c",
    "humidity_pct",
    "soil_humidity_pct",
    "water_level_pct",
    "light_raw",
    "light_pct",
    "rain_raw",
    "raining",
    "distance_cm",
    "pir_motion",
    "night_mode",
    "water_low",
    "alarm_armed",
    "irrigation_count",
    "manual_pompe",
    "manual_led",
    "manual_ventilateur",
    "manual_porte",
    "pir_only_at_night",
    "pump_cooldown",
    "temp_anomaly",
]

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


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("true", "1", "yes")


@dataclass(frozen=True)
class Order:
    id: int
    function: str
    kwargs: dict


class CommandStore:
    """Persistance 100 % CSV (orders, components, telemetry, events) avec verrou inter-processus."""

    def __init__(self, db_path: Path | None = None) -> None:
        if db_path is None or Path(db_path).resolve() == BRAIN_DB_PATH.resolve():
            self.db_path = BRAIN_DB_PATH
            self.orders_csv_path = BRAIN_ORDERS_CSV_PATH
            self.components_csv_path = BRAIN_COMPONENTS_CSV_PATH
            self.telemetry_csv_path = BRAIN_TELEMETRY_CSV_PATH
            self.events_csv_path = BRAIN_EVENTS_CSV_PATH
        else:
            p = Path(db_path)
            self.db_path = p.with_suffix(".csv") if p.suffix == ".db" else p
            stem = p.stem
            self.orders_csv_path = p.parent / f"{stem}_orders.csv"
            self.components_csv_path = p.parent / f"{stem}_components.csv"
            self.telemetry_csv_path = p.parent / f"{stem}_telemetry.csv"
            self.events_csv_path = p.parent / f"{stem}_events.csv"

        self._last_order_id = 0
        self.orders_csv_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_csv(self.orders_csv_path, ORDERS_COLUMNS)
        self._init_csv(self.components_csv_path, COMPONENTS_COLUMNS)
        self._init_csv(self.telemetry_csv_path, TELEMETRY_COLUMNS)
        self._init_csv(self.events_csv_path, EVENTS_COLUMNS)

    @contextmanager
    def _locked(self, csv_path: Path):
        tlock = _get_thread_lock(csv_path)
        lock_path = csv_path.parent / f".{csv_path.name}.lock"
        with tlock:
            csv_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "a+", encoding="utf-8") as lock_file:
                if fcntl is not None:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    if fcntl is not None:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _init_csv(self, csv_path: Path, columns: list[str]) -> None:
        with self._locked(csv_path):
            if not csv_path.exists() or csv_path.stat().st_size == 0:
                self._write_rows_unlocked(csv_path, columns, [])

    @staticmethod
    def _read_rows_unlocked(csv_path: Path) -> list[dict[str, str]]:
        if not csv_path.exists() or csv_path.stat().st_size == 0:
            return []
        with open(csv_path, "r", newline="", encoding="utf-8") as f:
            return [dict(row) for row in csv.DictReader(f)]

    @staticmethod
    def _write_rows_unlocked(
        csv_path: Path, columns: list[str], rows: list[dict[str, object]]
    ) -> None:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{csv_path.stem}_", suffix=".tmp", dir=csv_path.parent
        )
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=columns)
                writer.writeheader()
                for row in rows:
                    writer.writerow({col: row.get(col, "") for col in columns})
            os.replace(tmp_name, csv_path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    @staticmethod
    def _append_row_unlocked(
        csv_path: Path, columns: list[str], row: dict[str, object]
    ) -> None:
        need_header = not csv_path.exists() or csv_path.stat().st_size == 0
        with open(csv_path, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            if need_header:
                writer.writeheader()
            writer.writerow({col: row.get(col, "") for col in columns})

    # --- File d'ordres (orders.csv) ---

    def enqueue(self, function: str, kwargs: dict) -> int:
        with self._locked(self.orders_csv_path):
            rows = self._read_rows_unlocked(self.orders_csv_path)
            existing_ids = [int(r["id"]) for r in rows if r.get("id")]
            next_id = max(existing_ids + [self._last_order_id], default=0) + 1
            self._last_order_id = next_id
            rows.append(
                {
                    "id": str(next_id),
                    "function": function,
                    "kwargs_json": json.dumps(kwargs, ensure_ascii=False),
                    "created_at": _utc_now(),
                }
            )
            self._write_rows_unlocked(self.orders_csv_path, ORDERS_COLUMNS, rows)
            return next_id

    def list_orders(self) -> list[Order]:
        with self._locked(self.orders_csv_path):
            rows = self._read_rows_unlocked(self.orders_csv_path)
        orders = [
            Order(
                id=int(row["id"]),
                function=row["function"],
                kwargs=json.loads(row["kwargs_json"]),
            )
            for row in rows
            if row.get("id")
        ]
        orders.sort(key=lambda o: o.id)
        return orders

    def delete(self, order_id: int) -> None:
        with self._locked(self.orders_csv_path):
            rows = self._read_rows_unlocked(self.orders_csv_path)
            kept = [r for r in rows if r.get("id") and int(r["id"]) != order_id]
            if len(kept) != len(rows):
                self._write_rows_unlocked(self.orders_csv_path, ORDERS_COLUMNS, kept)

    def clear_orders(self) -> int:
        with self._locked(self.orders_csv_path):
            rows = self._read_rows_unlocked(self.orders_csv_path)
            cleared = len(rows)
            if cleared > 0:
                self._write_rows_unlocked(self.orders_csv_path, ORDERS_COLUMNS, [])
            return cleared

    def count(self) -> int:
        with self._locked(self.orders_csv_path):
            return len(self._read_rows_unlocked(self.orders_csv_path))

    # --- État des composants (components.csv) ---

    def save_components(self, components: dict[str, bool]) -> None:
        now = _utc_now()
        rows = [
            {
                "name": str(name),
                "state": "true" if bool(value) else "false",
                "updated_at": now,
            }
            for name, value in components.items()
        ]
        with self._locked(self.components_csv_path):
            self._write_rows_unlocked(self.components_csv_path, COMPONENTS_COLUMNS, rows)

    def load_components(self) -> dict[str, bool]:
        with self._locked(self.components_csv_path):
            rows = self._read_rows_unlocked(self.components_csv_path)
        return {
            str(row["name"]): _parse_bool(row["state"])
            for row in rows
            if row.get("name")
        }

    # --- Télémétrie horodatée (telemetry.csv) ---

    def append_telemetry(self, telemetry: dict, recorded_at: str | None = None) -> None:
        stamp = recorded_at or _utc_now()
        row: dict[str, object] = {"recorded_at": stamp}
        for col in TELEMETRY_COLUMNS[1:]:
            if col not in telemetry or telemetry[col] is None:
                row[col] = ""
                continue
            val = telemetry[col]
            if col in TELEMETRY_BOOL_FIELDS:
                row[col] = "true" if bool(val) else "false"
            elif col in TELEMETRY_INT_FIELDS:
                row[col] = str(int(val))
            elif col in TELEMETRY_FLOAT_FIELDS:
                row[col] = repr(float(val))
            else:
                row[col] = str(val)
        with self._locked(self.telemetry_csv_path):
            self._append_row_unlocked(self.telemetry_csv_path, TELEMETRY_COLUMNS, row)

    def load_latest_telemetry(self) -> tuple[dict, str | None]:
        with self._locked(self.telemetry_csv_path):
            rows = self._read_rows_unlocked(self.telemetry_csv_path)
        if not rows:
            return {}, None
        last = rows[-1]
        recorded_at = last.get("recorded_at") or None
        parsed: dict[str, object] = {}
        for col in TELEMETRY_COLUMNS[1:]:
            raw = last.get(col, "")
            if raw == "":
                continue
            if col in TELEMETRY_BOOL_FIELDS:
                parsed[col] = _parse_bool(raw)
            elif col in TELEMETRY_INT_FIELDS:
                parsed[col] = int(float(raw))
            elif col in TELEMETRY_FLOAT_FIELDS:
                parsed[col] = float(raw)
            else:
                parsed[col] = raw
        return parsed, recorded_at

    # --- Journal d'événements (events.csv) ---

    def append_event(
        self, source: str, function: str, detail: str = "", status: str = "ok"
    ) -> None:
        row = {
            "at": _utc_now(),
            "source": source,
            "function": function,
            "detail": detail,
            "status": status,
        }
        with self._locked(self.events_csv_path):
            self._append_row_unlocked(self.events_csv_path, EVENTS_COLUMNS, row)

    def load_recent_events(self, limit: int = 20) -> list[dict[str, str]]:
        with self._locked(self.events_csv_path):
            rows = self._read_rows_unlocked(self.events_csv_path)
        if limit <= 0:
            return []
        return list(reversed(rows[-limit:]))
