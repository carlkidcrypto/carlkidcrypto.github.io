.. meta::
   :description: Tune TimescaleDB chunk intervals, compression keys, and
      retention policies for purpleair_data_logger and Grafana dashboards.
   :keywords: purpleair_data_logger, TimescaleDB, PostgreSQL, compression,
      retention policy, hypertable, chunk interval, pg8000, Grafana, Python
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: TimescaleDB Compression & Retention Tuning for PurpleAir
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-data-logger-timescaledb-compression-retention.html
   :property=og:description: Learn how to size TimescaleDB chunks, pick
      segmentby/orderby keys on sensor_index, and benchmark compressed queries.
   :name=twitter:card: summary
   :name=twitter:title: TimescaleDB Compression & Retention Tuning for PurpleAir
   :name=twitter:description: Size hypertable chunks, tune compression policies,
      and benchmark Grafana time_bucket queries in purpleair_data_logger.

========================================================
TimescaleDB Compression & Retention Tuning for PurpleAir
========================================================

.. note::

   * **Published:** December 20, 2026
   * **Authors:** Written by Gemini Tasks AI, Co-Authored & Reviewed by
     Carlos Santos (@carlkidcrypto)
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** purpleair_data_logger • TimescaleDB • PostgreSQL • Compression •
     Retention • pg8000 • Grafana

When `purpleair_data_logger`_ writes air-quality telemetry into PostgreSQL,
``PurpleAirPSQLDataLogger`` automatically creates the category tables,
converts them into TimescaleDB hypertables, enables compression policies, and
sets up continuous aggregates. Those defaults work well for a handful of
sensors, yet fleets running for months or years eventually hit two classic
pain points: disk footprint creeps up faster than expected, and multi-week
Grafana panels begin scanning too many uncompressed chunks.

This guide walks through tuning chunk intervals, choosing the right
``segmentby`` and ``orderby`` keys on the actual ``pm2_5_fields`` and
``environmental_fields`` hypertables, pairing compression with retention
policies, and benchmarking compressed ``time_bucket()`` queries with
``pg8000``.

.. _purpleair_data_logger:
   https://github.com/carlkidcrypto/purpleair_data_logger

Why Defaults Drift at Fleet Scale
=================================

In ``purpleair_data_logger``, incoming readings are split across category
hypertables such as ``pm2_5_fields`` and ``environmental_fields``, each keyed
on ``(data_time_stamp, sensor_index)``. When you initialize the logger:

.. code-block:: python

   import os
   import pg8000
   from purpleair_data_logger.PurpleAirPSQLDataLogger import (
       PurpleAirPSQLDataLogger,
   )

   conn = pg8000.connect(
       host=os.environ["PGHOST"],
       port=int(os.environ.get("PGPORT", "5432")),
       database=os.environ["PGDATABASE"],
       user=os.environ["PGUSER"],
       password=os.environ["PGPASSWORD"],
   )
   logger = PurpleAirPSQLDataLogger(
       PurpleAirAPIReadKey=os.environ["PURPLEAIR_READ_KEY"],
       PurpleAirAPIWriteKey=os.environ.get("PURPLEAIR_WRITE_KEY", ""),
       psql_db_conn=conn,
   )

📥 `Download this script: 01_why_defaults_drift_at_fleet_scale.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-timescaledb-compression-retention/01_why_defaults_drift_at_fleet_scale.py>`_

Every chunk stores rows covering a fixed slice of ``data_time_stamp``. If the
chunk interval is too large for a dense fleet, active chunks and their B-tree
indexes spill out of PostgreSQL ``shared_buffers``, turning routine inserts
into random disk I/O. If the interval is too small for a quiet home setup,
the database accumulates thousands of tiny chunks and wastes planning time
during wide Grafana range queries.

Sizing Hypertable Chunk Intervals
=================================

TimescaleDB's practical rule of thumb is to size active chunks so that all
recent chunks—plus their indexes—fit comfortably inside 25% of total RAM.
PurpleAir sensors typically report every 120 seconds (about 720 rows per
sensor per day). For a 50-sensor fleet, that is roughly 36,000 rows per day
per category hypertable—still modest enough that a 7-day chunk stays small,
whereas a 1,000-sensor regional network benefits from a 1-day chunk.

Inspect the current chunk dimensions and sizes first:

.. code-block:: sql

   SELECT
       hypertable_name,
       chunk_name,
       range_start,
       range_end,
       is_compressed,
       pg_size_pretty(total_bytes) AS total_size
   FROM timescaledb_information.chunks
   LEFT JOIN LATERAL chunks_detailed_size(
       format('%I.%I', chunk_schema, chunk_name)::regclass
   ) ON true
   WHERE hypertable_name IN ('pm2_5_fields', 'environmental_fields')
   ORDER BY hypertable_name, range_start DESC
   LIMIT 20;

If active chunks are far larger or smaller than your RAM budget, adjust the
interval for *future* chunks with ``set_chunk_time_interval()``:

.. code-block:: sql

   SELECT set_chunk_time_interval('pm2_5_fields', INTERVAL '7 days');
   SELECT set_chunk_time_interval('environmental_fields', INTERVAL '7 days');

Note that ``set_chunk_time_interval()`` only affects newly created chunks.
Existing historical chunks keep their original time boundaries until they age
out through retention.

Choosing ``segmentby`` and ``orderby`` Keys
===========================================

Columnar compression in TimescaleDB groups rows by ``segmentby`` and sorts
each compressed segment according to ``orderby``. For ``purpleair_data_logger``
workloads, Grafana dashboards almost always filter by one or a few sensors
over a time range (``WHERE sensor_index = $1 AND data_time_stamp >= ...``).

That query pattern maps directly to:

1. **``timescaledb.segmentby = 'sensor_index'``**:

   - Packs every reading for a given sensor into contiguous compressed arrays,
     so single-sensor dashboards skip unrelated sensors via segment metadata.
   - Works best when each chunk holds at least ~1,000 rows per sensor; with
     2-minute polling and a 7-day chunk, each sensor yields ~5,040 rows—right
     in the sweet spot for delta-of-delta and Gorilla float compression.

2. **``timescaledb.orderby = 'data_time_stamp DESC'``**:

   - Matches the most common dashboard sort order (newest readings first),
     allowing index-like segment pruning on time ranges.
   - Avoids unnecessary in-memory reverse sorting when reading recent history.

Apply these compression settings explicitly to both category hypertables:

.. code-block:: sql

   ALTER TABLE pm2_5_fields SET (
       timescaledb.compress,
       timescaledb.compress_segmentby = 'sensor_index',
       timescaledb.compress_orderby = 'data_time_stamp DESC'
   );

   ALTER TABLE environmental_fields SET (
       timescaledb.compress,
       timescaledb.compress_segmentby = 'sensor_index',
       timescaledb.compress_orderby = 'data_time_stamp DESC'
   );

Wait—what about late-arriving backfill data? If you occasionally backfill
older timestamps (for instance, recovering from logger downtime), avoid
compressing chunks immediately. Leave a warm buffer window—commonly 7 to 14
days—where recent chunks remain row-oriented and easy to upsert.

Pairing Compression & Retention Policies
========================================

Compression and retention work best as a coordinated lifecycle:

- **Hot tier (0–14 days):** Uncompressed chunks for fast upserts and edits.
- **Warm tier (14 days–2 years):** Compressed chunks that commonly shrink
  85%–95% on disk while remaining directly queryable via standard SQL.
- **Expiry (> 2 years):** Automatic chunk drops via ``add_retention_policy()``
  (keep continuous aggregates longer if you want multi-year trends).

Check existing background jobs before adding new ones so you do not hit
duplicate policy errors:

.. code-block:: sql

   SELECT
       job_id,
       proc_name,
       hypertable_name,
       schedule_interval,
       config
   FROM timescaledb_information.jobs
   WHERE hypertable_name IN ('pm2_5_fields', 'environmental_fields')
   ORDER BY hypertable_name, proc_name;

To replace or add a 14-day compression schedule and a 730-day retention
policy:

.. code-block:: sql

   SELECT remove_compression_policy('pm2_5_fields', if_exists => true);
   SELECT add_compression_policy('pm2_5_fields', INTERVAL '14 days');

   SELECT remove_retention_policy('pm2_5_fields', if_exists => true);
   SELECT add_retention_policy('pm2_5_fields', INTERVAL '730 days');

   SELECT remove_compression_policy('environmental_fields', if_exists => true);
   SELECT add_compression_policy('environmental_fields', INTERVAL '14 days');

   SELECT remove_retention_policy('environmental_fields', if_exists => true);
   SELECT add_retention_policy('environmental_fields', INTERVAL '730 days');

Always verify that compression actually runs and quantify real savings using
``hypertable_compression_stats()``:

.. code-block:: sql

   SELECT
       total_chunks,
       number_compressed_chunks,
       pg_size_pretty(before_compression_total_bytes) AS before_size,
       pg_size_pretty(after_compression_total_bytes) AS after_size,
       round(
           100.0 * (
               1.0 - after_compression_total_bytes::numeric
               / NULLIF(before_compression_total_bytes, 0)
           ),
           1
       ) AS pct_saved
   FROM hypertable_compression_stats('pm2_5_fields');

Benchmarking Compressed Grafana Queries
=======================================

Never guess whether a tuning change helped—measure it. The script below uses
``pg8000`` and ``time.monotonic()`` to benchmark a typical 30-day Grafana
``time_bucket()`` aggregation across ``pm2_5_fields`` and report median
execution latency.

.. code-block:: python

   import os
   import statistics
   import time
   import pg8000

   QUERY = """
   SELECT
       time_bucket('1 hour', data_time_stamp) AS bucket,
       avg(pm2_5_atm) AS avg_pm2_5
   FROM pm2_5_fields
   WHERE sensor_index = %s
     AND data_time_stamp >= now() - INTERVAL '30 days'
   GROUP BY bucket
   ORDER BY bucket DESC;
   """


   def benchmark_query(sensor_index: int, runs: int = 5) -> None:
       conn = pg8000.connect(
           host=os.environ["PGHOST"],
           port=int(os.environ.get("PGPORT", "5432")),
           database=os.environ["PGDATABASE"],
           user=os.environ["PGUSER"],
           password=os.environ["PGPASSWORD"],
       )
       try:
           cur = conn.cursor()
           elapsed_ms: list[float] = []
           for _ in range(runs):
               start = time.monotonic()
               cur.execute(QUERY, (sensor_index,))
               rows = cur.fetchall()
               elapsed_ms.append((time.monotonic() - start) * 1000.0)
           med = statistics.median(elapsed_ms)
           print(f"sensor={sensor_index} rows={len(rows)} median={med:.1f}ms")
           cur.close()
       finally:
           conn.close()


   if __name__ == "__main__":
       target = int(os.environ.get("SENSOR_INDEX", "12345"))
       benchmark_query(sensor_index=target, runs=5)

📥 `Download this script: 02_benchmark_query.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-timescaledb-compression-retention/02_benchmark_query.py>`_

Run this script once before compressing older chunks and once after the
compression job finishes. Compare both median query latency and the
``pg_size_pretty`` values from ``hypertable_compression_stats()``. If your
Grafana queries filter across *all* sensors instead of a single
``sensor_index``, try benchmarking ``EXPLAIN (ANALYZE, BUFFERS)`` in
``psql``: if you see excessive segment decompression, consider tightening the
chunk interval or querying a precomputed hourly continuous aggregate instead
of scanning raw compressed chunks.

Further Reading
===============

- `purpleair_data_logger on GitHub`_
- `purpleair-data-logger on PyPI`_
- `More technical articles <https://carlkidcrypto.github.io/blog/>`_

.. _purpleair_data_logger on GitHub:
   https://github.com/carlkidcrypto/purpleair_data_logger
.. _purpleair-data-logger on PyPI:
   https://pypi.org/project/purpleair-data-logger/

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
