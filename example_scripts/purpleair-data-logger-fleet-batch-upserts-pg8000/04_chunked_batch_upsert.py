#!/usr/bin/env python3
"""Example script for: purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-fleet-batch-upserts-pg8000.html
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

ALLOWED_TABLES: dict[str, tuple[str, ...]] = {
    "pm2_5_fields": (
        "data_time_stamp",
        "sensor_index",
        "pm2_5_atm",
        "pm2_5_cf_1",
    ),
    "environmental_fields": (
        "data_time_stamp",
        "sensor_index",
        "humidity",
        "temperature",
        "pressure",
    ),
}


@dataclass(frozen=True)
class FlushMetrics:
    attempted: int
    inserted: int
    duplicates_skipped: int
    elapsed_ms: float


def build_batch_upsert_sql(
    table: str,
    row_count: int,
) -> tuple[str, tuple[str, ...]]:
    if table not in ALLOWED_TABLES:
        raise ValueError(f"Unsupported table: {table!r}")
    if row_count <= 0:
        raise ValueError("row_count must be positive")

    columns = ALLOWED_TABLES[table]
    col_list = ", ".join(columns)
    row_placeholder = "(" + ", ".join(["%s"] * len(columns)) + ")"
    values_sql = ", ".join([row_placeholder] * row_count)
    sql = (
        f"INSERT INTO {table} ({col_list}) "
        f"VALUES {values_sql} "
        "ON CONFLICT (data_time_stamp, sensor_index) DO NOTHING "
        "RETURNING 1"
    )
    return sql, columns


def chunked_batch_upsert(
    conn: Any,
    table: str,
    rows: Sequence[dict[str, Any]],
    chunk_size: int = 200,
) -> FlushMetrics:
    if not rows:
        return FlushMetrics(0, 0, 0, 0.0)

    # Stay well under PostgreSQL's 65,535 parameter limit.
    col_count = len(ALLOWED_TABLES[table])
    max_safe_chunk = max(1, 60000 // col_count)
    effective_chunk = min(chunk_size, max_safe_chunk)

    started = time.monotonic()
    inserted = 0
    cur = conn.cursor()
    try:
        for offset in range(0, len(rows), effective_chunk):
            batch = rows[offset : offset + effective_chunk]
            sql, columns = build_batch_upsert_sql(table, len(batch))
            params: list[Any] = []
            for row in batch:
                for col in columns:
                    params.append(row.get(col))
            cur.execute(sql, params)
            inserted += len(cur.fetchall())
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()

    elapsed_ms = (time.monotonic() - started) * 1000.0
    return FlushMetrics(
        attempted=len(rows),
        inserted=inserted,
        duplicates_skipped=len(rows) - inserted,
        elapsed_ms=round(elapsed_ms, 2),
    )


class StubCursor:
    def __init__(self, seen: set[tuple[Any, Any]]) -> None:
        self.seen = seen
        self._last_inserted = 0
        self.calls: list[tuple[str, int]] = []

    def execute(self, sql: str, params: list[Any]) -> None:
        width = 4 if "pm2_5_fields" in sql else 5
        self.calls.append((sql.splitlines()[0], len(params)))
        count = 0
        for i in range(0, len(params), width):
            key = (params[i], params[i + 1])
            if key not in self.seen:
                self.seen.add(key)
                count += 1
        self._last_inserted = count

    def fetchall(self) -> list[tuple[int]]:
        return [(1,)] * self._last_inserted

    def close(self) -> None:
        pass


class StubConn:
    def __init__(self) -> None:
        self.seen: set[tuple[Any, Any]] = set()
        self.commits = 0
        self.rollbacks = 0

    def cursor(self) -> StubCursor:
        return StubCursor(self.seen)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


if __name__ == "__main__":
    conn = StubConn()
    sample_ts = datetime.fromtimestamp(1766764800, tz=timezone.utc)
    sample_rows = [
        {
            "data_time_stamp": sample_ts,
            "sensor_index": 1000 + i,
            "pm2_5_atm": 6.5 + (i % 5),
            "pm2_5_cf_1": 7.0 + (i % 5),
        }
        for i in range(120)
    ]
    # Include 5 duplicates to confirm RETURNING 1 accounting.
    sample_rows.extend(sample_rows[:5])

    first = chunked_batch_upsert(
        conn,
        "pm2_5_fields",
        sample_rows,
        chunk_size=50,
    )
    print("Flush metrics:", first)
    print("Commits:", conn.commits, "Rollbacks:", conn.rollbacks)
