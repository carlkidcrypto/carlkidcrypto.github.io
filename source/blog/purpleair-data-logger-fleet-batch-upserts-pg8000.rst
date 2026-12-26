.. meta::
   :description: Scale PurpleAir telemetry ingestion to 100+ sensors in PostgreSQL and TimescaleDB with purpleair_data_logger and pg8000 using bounded batch upserts, connection reuse, and accurate RETURNING counts.
   :keywords: purpleair_data_logger, pg8000, TimescaleDB, PostgreSQL, batch upsert, Python, air quality, telemetry, performance
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-data-logger-fleet-batch-upserts-pg8000.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :property=og:description: Minimize DB round-trips and connection churn when logging 100+ PurpleAir sensors concurrently with pg8000.
   :name=twitter:card: summary
   :name=twitter:title: purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
   :name=twitter:description: High-scale TimescaleDB batch upserts with pg8000, RETURNING row counts, and monotonic flush pacing.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

=================================================================
purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
=================================================================

.. note::

   * **Published:** December 26, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `purpleair_data_logger` • `pg8000` • `TimescaleDB` • `PostgreSQL` • `Python` • `Batch Upserts` • `Performance`

Logging a handful of backyard air quality sensors is forgiving: opening
a connection, inserting one row per category table, and committing takes
only a few milliseconds. Once a fleet grows past 100 sensors polling
every two minutes, per-row commits and short-lived TCP connections turn
network latency and WAL fsync overhead into the primary bottleneck.

In this guide, we'll look at how to build high-throughput batch upserts
with pure-Python ``pg8000`` alongside the schema provisioned by
`purpleair_data_logger
<https://github.com/carlkidcrypto/purpleair_data_logger>`_, cutting
database round-trips while keeping idempotent row counts exact and
preserving full error visibility.

Baseline: How purpleair_data_logger Provisions Storage
======================================================

For standard deployments, ``PurpleAirPSQLDataLogger`` handles database
setup automatically when given a ``pg8000.connect(...)`` connection:

.. code-block:: python

   import pg8000
   from purpleair_data_logger.PurpleAirPSQLDataLogger import (
       PurpleAirPSQLDataLogger,
   )

   conn = pg8000.connect(
       user="purpleair",
       password="change-me",
       host="127.0.0.1",
       port=5432,
       database="purpleair_telemetry",
   )
   logger = PurpleAirPSQLDataLogger(
       PurpleAirAPIReadKey="YOUR_READ_KEY",
       PurpleAirAPIWriteKey="YOUR_WRITE_KEY",
       psql_db_conn=conn,
   )

📥 `Download this script: 01_baseline_how_purpleair_data_logger_provi.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-fleet-batch-upserts-pg8000/01_baseline_how_purpleair_data_logger_provi.py>`_

Out of the box, ``PurpleAirPSQLDataLogger`` creates the category tables
(including ``pm2_5_fields`` and ``environmental_fields`` keyed on
``(data_time_stamp, sensor_index)`` where ``data_time_stamp`` is
``TIMESTAMPTZ NOT NULL``), converts them to TimescaleDB hypertables,
attaches compression policies, and configures continuous aggregates.
You can launch standard collection directly via
``validate_parameters_and_run(paa_single_sensor_request_json_file=...)``
or the ``purpleair_data_logger`` CLI command.

When you extend that pipeline for 100+ concurrent sensors, three
database patterns dominate throughput:

* **Connection reuse**: Opening a fresh ``pg8000.connect(...)`` per
  poll pays TCP handshake, TLS negotiation, and PostgreSQL backend
  forking costs every cycle.
* **Multi-row batch statements**: Sending 100–250 rows in a single
  parameterized ``INSERT ... VALUES (...), (...), ...`` cuts round-trips
  and transaction ``fsync`` calls by two orders of magnitude.
* **Exact conflict accounting**: With ``ON CONFLICT DO NOTHING``,
  ``RETURNING 1`` reports the true number of newly inserted rows instead
  of silently over-counting duplicates.

Step 1: Reuse a Single Writer Connection Safely
===============================================

Because ``pg8000`` connections are not safe to share concurrently
across threads, keep all database writes inside a single dedicated
writer loop (or thread) that owns one persistent connection. If the
connection drops, roll back or close it cleanly, log the error, and
reconnect on the next flush interval using ``time.monotonic()``—never
``time.time()``, which jumps under NTP adjustments.

.. code-block:: python

   from __future__ import annotations

   import time
   from dataclasses import dataclass


   @dataclass(frozen=True)
   class FlushMetrics:
       attempted: int
       inserted: int
       duplicates_skipped: int
       elapsed_ms: float


   class MonotonicFlushGate:
       def __init__(
           self,
           max_batch_size: int = 200,
           max_wait_seconds: float = 5.0,
       ) -> None:
           self.max_batch_size = max_batch_size
           self.max_wait_seconds = max_wait_seconds
           self._last_flush = time.monotonic()

       def should_flush(self, buffered_count: int) -> bool:
           if buffered_count <= 0:
               return False
           if buffered_count >= self.max_batch_size:
               return True
           return (
               time.monotonic() - self._last_flush
               >= self.max_wait_seconds
           )

       def mark_flushed(self) -> None:
           self._last_flush = time.monotonic()

📥 `Download this script: 02_mark_flushed.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-fleet-batch-upserts-pg8000/02_mark_flushed.py>`_

Step 2: Build Bounded Multi-Row Upserts with RETURNING
======================================================

Unlike ``psycopg`` (which exposes ``execute_values``), ``pg8000`` is a
compact pure-Python DB-API 2.0 driver. Building a bounded multi-row
``VALUES`` clause explicitly gives you full control over PostgreSQL's
parameter limit (65,535 bind parameters per statement) and lets you
count *actual* inserts with ``RETURNING 1``.

The helper below targets the real category tables keyed on
``(data_time_stamp, sensor_index)``: ``pm2_5_fields`` and
``environmental_fields``. It uses an explicit table allowlist so SQL
identifiers are never interpolated from untrusted input.

.. code-block:: python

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

📥 `Download this script: 03_build_batch_upsert_sql.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-fleet-batch-upserts-pg8000/03_build_batch_upsert_sql.py>`_

Why ``ON CONFLICT DO NOTHING RETURNING 1``? During network retries or
overlapping collector polls, duplicate ``(data_time_stamp,
sensor_index)`` rows are routine. Calling ``len(cur.fetchall())`` after
``RETURNING 1`` records the exact insert count rather than assuming
every attempted row was new.

Step 3: Flush in Chunks with Explicit Rollback
==============================================

Never swallow database exceptions and return an empty or zero-error
summary. On any execution failure, roll back the transaction so the
connection does not remain stuck in an aborted state, then re-raise (or
record an explicit error state in your supervisor). Because
``data_time_stamp`` is defined as ``TIMESTAMPTZ NOT NULL``, pass
timezone-aware ``datetime`` objects (such as
``datetime.fromtimestamp(ts, tz=timezone.utc)``) rather than raw Unix
integers.

.. code-block:: python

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

📥 `Download this script: 04_chunked_batch_upsert.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-fleet-batch-upserts-pg8000/04_chunked_batch_upsert.py>`_

Running this script outputs:

.. code-block:: text

   Flush metrics: FlushMetrics(attempted=125, inserted=120,
     duplicates_skipped=5, elapsed_ms=0.21)
   Commits: 1 Rollbacks: 0

All 125 rows land in three ``VALUES`` statements inside a single
transaction commit, and the 5 duplicate keys are reported accurately
via ``duplicates_skipped=5`` instead of inflating insert totals.

Fleet Sizing & Tuning Checklist
===============================

When rolling this pattern out across 100+ sensors:

1. **Choose chunk sizes for your row width**:

   * Keep ``chunk_size * len(columns)`` comfortably below PostgreSQL's
     65,535 bind-parameter ceiling (200–500 rows works well for
     ``pm2_5_fields`` and ``environmental_fields``).

2. **Watch TimescaleDB chunk locality**:

   * Sorting buffered rows by ``data_time_stamp`` before flushing keeps
     writes concentrated in the active hypertable chunk rather than
     thrashing older compressed chunks.

3. **Pair batching with upstream backpressure**:

   * Cap your in-memory buffer with a bounded ``queue.Queue`` so a
     database outage slows or explicitly drops oldest telemetry instead
     of exhausting host RAM.

4. **Monitor duplicate ratios**:

   * A sudden rise in ``duplicates_skipped`` from ``RETURNING 1`` often
     points to overlapping poll timers or retry loops hitting the same
     sensor timestamp repeatedly.

Further Reading
===============

* `purpleair_data_logger repository <https://github.com/carlkidcrypto/purpleair_data_logger>`_
* `More technical posts on carlkidcrypto.github.io <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does review this, but we are only human.
