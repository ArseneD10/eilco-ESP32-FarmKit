from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from src.config import BRAIN_DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    function TEXT NOT NULL,
    kwargs TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshot (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    components TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Order:
    id: int
    function: str
    kwargs: dict


class CommandStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or BRAIN_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def enqueue(self, function: str, kwargs: dict) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO orders (function, kwargs, created_at) VALUES (?, ?, ?)",
                (function, json.dumps(kwargs), datetime.now(timezone.utc).isoformat()),
            )
            return int(cursor.lastrowid)

    def list_orders(self) -> list[Order]:
        with self._connect() as conn:
            rows = conn.execute("SELECT id, function, kwargs FROM orders ORDER BY id").fetchall()
        return [Order(id=row["id"], function=row["function"], kwargs=json.loads(row["kwargs"])) for row in rows]

    def delete(self, order_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM orders WHERE id = ?", (order_id,))

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()
        return int(row["n"])

    def save_components(self, components: dict[str, bool]) -> None:
        payload = json.dumps(components)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO snapshot (id, components) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET components = excluded.components
                """,
                (payload,),
            )

    def load_components(self) -> dict[str, bool]:
        with self._connect() as conn:
            row = conn.execute("SELECT components FROM snapshot WHERE id = 1").fetchone()
        if row is None:
            return {}
        raw = json.loads(row["components"])
        return {str(name): bool(value) for name, value in raw.items()}
