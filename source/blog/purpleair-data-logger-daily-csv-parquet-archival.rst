.. meta::
   :description: Build automated daily CSV.gz and Parquet archival exports from purpleair_data_logger TimescaleDB hypertables using pg8000, PyArrow, and atomic staging.
   :keywords: purpleair_data_logger, TimescaleDB, PostgreSQL, pg8000, Parquet, PyArrow, CSV, archival, time.monotonic, telemetry
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Daily CSV and Parquet Archival Exports from PurpleAir TimescaleDB
   :property=og:description: Build automated daily CSV.gz and Parquet archival exports from purpleair_data_logger TimescaleDB hypertables using pg8000, PyArrow, and atomic staging.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-data-logger-daily-csv-parquet-archival.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Daily CSV and Parquet Archival Exports from PurpleAir TimescaleDB
   :name=twitter:description: Build automated daily CSV.gz and Parquet archival exports from purpleair_data_logger TimescaleDB hypertables using pg8000, PyArrow, and atomic staging.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

=================================================================
Daily CSV and Parquet Archival Exports from PurpleAir TimescaleDB
=================================================================

.. note::

   * **Published:** December 18, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `purpleair_data_logger` • `TimescaleDB` • `Parquet` • `pg8000`

Why Archive Completed TimescaleDB Partitions?
=============================================

Running `purpleair_data_logger
<https://github.com/carlkidcrypto/purpleair_data_logger>`_ continuously with
``PurpleAirPSQLDataLogger`` gives you an automated, queryable TimescaleDB
database of indoor and outdoor air quality metrics. Passing a
``pg8000.connect(...)`` handle into ``PurpleAirPSQLDataLogger`` and calling
``validate_parameters_and_run(...)`` automatically provisions 9 domain-grouped
hypertables (including ``pm2_5_fields``, ``environmental_fields``,
``pm1_0_fields``, ``pm10_0_fields``, and
``station_information_and_status_fields``), 14-day native compression policies
segmented by ``sensor_index`` and ordered by ``data_time_stamp``, and a 1-hour
continuous aggregate.

Over months of 2-minute polling across dozens of sensors, however, raw
telemetry grows steadily. Even with TimescaleDB native chunk compression,
keeping multi-year history on a single NVMe volume or Raspberry Pi SD card
raises backup times and storage costs. Exporting each completed UTC day to
immutable, compressed CSV (``.csv.gz``) and Apache Parquet (``.parquet``)
archives gives you:

* **Portable cold storage**: Sync daily files to S3, Backblaze B2, or a
  local NAS without needing a live PostgreSQL instance to read them.
* **Columnar analytics**: Load months of Parquet archives directly into
  DuckDB or Polars for fast PM2.5 trend analysis.
* **Human-readable fallback**: Keep ``.csv.gz`` files alongside Parquet for
  quick inspection with standard shell tools or spreadsheet imports.

In this guide, we build a standalone Python archival worker using ``pg8000``,
``pyarrow``, ``time.monotonic()``, and atomic file promotion so daily exports
never corrupt partial files or collide with active ingestion.

Ingestion vs. Archival Boundaries
=================================

Before writing an exporter, it helps to separate the ingestion path from the
archival path. ``PurpleAirPSQLDataLogger`` writes incoming sensor payloads into
the active TimescaleDB hypertable chunks keyed by ``(data_time_stamp,
sensor_index)`` as each polling cycle completes.

If an archival job queries "the last 24 hours" using a rolling window, it will
capture incomplete data for the current UTC day and risk missing late-arriving
rows. Instead, always export **closed UTC calendar day windows** using
half-open bounds:

.. code-block:: text

   [YYYY-MM-DD 00:00:00+00:00, YYYY-MM-(DD+1) 00:00:00+00:00)

Using a half-open interval guarantees that midnight boundaries never
double-count a row at ``00:00:00`` or drop a row at ``23:59:59.999999``. It
also ensures each daily archive file is deterministic and idempotent: if an
export fails halfway through, re-running it for the same UTC date produces the
exact same dataset.

Connecting with ``pg8000`` and Inspecting Partitions
----------------------------------------------------

Because ``purpleair_data_logger`` already depends on ``pg8000``—a pure-Python
PostgreSQL driver that installs cleanly without ``libpq`` C-extension build
dependencies—we can reuse the same driver for our archival exporter.

When querying a large hypertable, avoid ``fetchall()`` on an entire day of
multi-sensor telemetry. Enforce a strict allowlist matching the 9 hypertables
created by ``PurpleAirPSQLDataLogger``, and stream rows with
``cursor.fetchmany(batch_size)`` so memory usage stays bounded regardless of
sensor count:

.. code-block:: python

   from datetime import date, datetime, timedelta, timezone
   import pg8000

   ALLOWED_TABLES = frozenset(
       {
           "station_information_and_status_fields",
           "environmental_fields",
           "miscellaneous_fields",
           "pm1_0_fields",
           "pm2_5_fields",
           "pm2_5_pseudo_average_fields",
           "pm10_0_fields",
           "particle_count_fields",
           "thingspeak_fields",
       }
   )


   def utc_day_bounds(target_day: date) -> tuple[datetime, datetime]:
       start = datetime(
           target_day.year,
           target_day.month,
           target_day.day,
           tzinfo=timezone.utc,
       )
       end = start + timedelta(days=1)
       return start, end


   def fetch_day_batches(
       conn: pg8000.Connection,
       table_name: str,
       target_day: date,
       batch_size: int = 5000,
   ):
       if table_name not in ALLOWED_TABLES:
           raise ValueError(f"Unsupported PurpleAir table: {table_name!r}")

       start, end = utc_day_bounds(target_day)
       query = (
           f"SELECT * FROM {table_name} "
           "WHERE data_time_stamp >= %s AND data_time_stamp < %s "
           "ORDER BY data_time_stamp ASC, sensor_index ASC"
       )
       cursor = conn.cursor()
       try:
           cursor.execute(query, (start, end))
           columns = [desc[0] for desc in cursor.description]
           while True:
               rows = cursor.fetchmany(batch_size)
               if not rows:
                   break
               yield columns, rows
       finally:
           cursor.close()

📥 `Download this script: 01_fetch_day_batches.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-daily-csv-parquet-archival/01_fetch_day_batches.py>`_

Validating ``table_name`` against ``ALLOWED_TABLES`` prevents SQL identifier
injection before interpolating the table name, while ``start`` and ``end`` are
passed as bound parameters. Ordering by ``data_time_stamp ASC, sensor_index
ASC`` matches the composite primary key on every ``purpleair_data_logger``
hypertable and ensures deterministic row order across repeated exports.

Streaming Daily Archives to ``.csv.gz`` and ``.parquet``
========================================================

Once rows stream out in bounded batches, we can write both formats in a
single pass from staged files. Writing ``.csv.gz`` uses Python's built-in
``csv`` and ``gzip`` modules, while writing ``.parquet`` uses ``pyarrow`` and
``pyarrow.parquet``.

.. note::

   While in-memory Arrow tables enable zero-copy interchange between Arrow-based
   engines, exporting a Parquet file with ``compression="zstd"`` incurs CPU
   serialization and compression overhead as columns are encoded and flushed
   to disk. Scheduling exports during off-peak UTC hours keeps that CPU work
   away from interactive dashboard queries.

Atomic Staging and Checksum Verification
----------------------------------------

Never write directly to the final archive path. If the host loses power or a
cron job hits a timeout mid-write, a truncated ``.parquet`` or ``.csv.gz``
file will look like a valid archive to downstream sync scripts.

Instead, follow a three-step atomic promotion pattern:

1. **Write to a hidden temporary file**:

   Stream batches into ``.<name>.tmp`` in the same target directory so the
   staging file lives on the same filesystem mount.

2. **Close, sync, and hash**:

   Close the gzip and Parquet writers so all footers and trailers are flushed,
   call ``os.fsync()`` on each staged file descriptor, and compute the SHA-256
   digest over the completed file bytes.

3. **Promote atomically with ``os.replace()``**:

   Rename ``.<name>.tmp`` to the final ``.csv.gz`` or ``.parquet`` path, then
   atomically write a small JSON manifest recording the table name, row count,
   and SHA-256 digests.

Here is a self-contained exporter implementing both formats with atomic
promotion:

.. code-block:: python

   import csv
   from datetime import date, datetime, timedelta, timezone
   import gzip
   import hashlib
   import io
   import json
   import os
   from pathlib import Path
   import pyarrow as pa
   import pyarrow.parquet as pq

   ALLOWED_TABLES = frozenset(
       {
           "station_information_and_status_fields",
           "environmental_fields",
           "miscellaneous_fields",
           "pm1_0_fields",
           "pm2_5_fields",
           "pm2_5_pseudo_average_fields",
           "pm10_0_fields",
           "particle_count_fields",
           "thingspeak_fields",
       }
   )


   def utc_day_bounds(target_day: date) -> tuple[datetime, datetime]:
       start = datetime(
           target_day.year,
           target_day.month,
           target_day.day,
           tzinfo=timezone.utc,
       )
       return start, start + timedelta(days=1)


   def fetch_day_batches(
       conn,
       table_name: str,
       target_day: date,
       batch_size: int = 5000,
   ):
       if table_name not in ALLOWED_TABLES:
           raise ValueError(f"Unsupported PurpleAir table: {table_name!r}")
       start, end = utc_day_bounds(target_day)
       query = (
           f"SELECT * FROM {table_name} "
           "WHERE data_time_stamp >= %s AND data_time_stamp < %s "
           "ORDER BY data_time_stamp ASC, sensor_index ASC"
       )
       cursor = conn.cursor()
       try:
           cursor.execute(query, (start, end))
           columns = [desc[0] for desc in cursor.description]
           while True:
               rows = cursor.fetchmany(batch_size)
               if not rows:
                   break
               yield columns, rows
       finally:
           cursor.close()


   def sha256_file(path: Path) -> str:
       digest = hashlib.sha256()
       with path.open("rb") as handle:
           for chunk in iter(lambda: handle.read(65536), b""):
               digest.update(chunk)
       return digest.hexdigest()


   def fsync_path(path: Path) -> None:
       with path.open("rb") as handle:
           os.fsync(handle.fileno())


   def export_daily_archives(
       conn,
       table_name: str,
       target_day: date,
       output_dir: Path,
       batch_size: int = 5000,
       arrow_schema: pa.Schema | None = None,
   ) -> dict:
       output_dir.mkdir(parents=True, exist_ok=True)
       stem = f"purpleair_{table_name}_{target_day.isoformat()}"
       csv_tmp = output_dir / f".{stem}.csv.gz.tmp"
       csv_final = output_dir / f"{stem}.csv.gz"
       pq_tmp = output_dir / f".{stem}.parquet.tmp"
       pq_final = output_dir / f"{stem}.parquet"
       manifest_path = output_dir / f"{stem}.manifest.json"

       row_count = 0
       pq_writer = None
       schema = arrow_schema

       try:
           with csv_tmp.open("wb") as raw_csv:
               with gzip.GzipFile(fileobj=raw_csv, mode="wb") as gz_bin:
                   with io.TextIOWrapper(
                       gz_bin, encoding="utf-8", newline=""
                   ) as gz_text:
                       writer = csv.writer(gz_text)
                       wrote_header = False

                       for columns, rows in fetch_day_batches(
                           conn, table_name, target_day, batch_size=batch_size
                       ):
                           if not wrote_header:
                               writer.writerow(columns)
                               wrote_header = True

                           writer.writerows(rows)
                           row_count += len(rows)

                           col_arrays = {
                               col: [row[idx] for row in rows]
                               for idx, col in enumerate(columns)
                           }
                           batch_table = pa.table(col_arrays, schema=schema)
                           if pq_writer is None:
                               schema = batch_table.schema
                               pq_writer = pq.ParquetWriter(
                                   pq_tmp, schema, compression="zstd"
                               )
                           pq_writer.write_table(batch_table)

               raw_csv.flush()
               os.fsync(raw_csv.fileno())
       finally:
           if pq_writer is not None:
               pq_writer.close()

       if row_count == 0:
           csv_tmp.unlink(missing_ok=True)
           pq_tmp.unlink(missing_ok=True)
           return {
               "table": table_name,
               "date": target_day.isoformat(),
               "rows": 0,
           }

       fsync_path(pq_tmp)
       os.replace(csv_tmp, csv_final)
       os.replace(pq_tmp, pq_final)

       manifest = {
           "table": table_name,
           "date": target_day.isoformat(),
           "rows": row_count,
           "csv_gz": {
               "file": csv_final.name,
               "sha256": sha256_file(csv_final),
           },
           "parquet": {
               "file": pq_final.name,
               "sha256": sha256_file(pq_final),
           },
       }
       manifest_tmp = output_dir / f".{stem}.manifest.json.tmp"
       with manifest_tmp.open("w", encoding="utf-8") as handle:
           json.dump(manifest, handle, indent=2)
           handle.write("\n")
           handle.flush()
           os.fsync(handle.fileno())
       os.replace(manifest_tmp, manifest_path)
       return manifest

📥 `Download this script: 02_export_daily_archives.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-daily-csv-parquet-archival/02_export_daily_archives.py>`_

Notice two subtle details here:

* **Gzip trailer durability**: Closing ``TextIOWrapper`` and ``GzipFile``
  *before* calling ``raw_csv.flush()`` and ``os.fsync(raw_csv.fileno())``
  ensures the final compressed block and gzip CRC/length trailer are synced to
  disk before ``os.replace()``.
* **Schema stability across batches**: Passing an explicit ``arrow_schema``
  (for example, typing nullable float columns like ``pm2_5_alt_b`` as
  ``pa.float64()``) prevents PyArrow from inferring ``pa.null()`` on an
  all-``NULL`` first batch and failing on a later batch with non-null floats.
  If the query returns zero rows (for example, during an extended sensor
  outage), no empty archive files are left behind.

Scheduling Safely with ``time.monotonic()``
===========================================

If you run the archival worker as a long-lived systemd service or Docker
sidecar alongside ``purpleair_data_logger``, avoid using ``time.time()`` to
compute sleep intervals or retry cooldowns. NTP step adjustments or host
clock skew can cause ``time.time()`` deltas to jump backward or skip cycles.

Instead, use ``time.monotonic()`` for loop pacing and failure cooldowns,
while reserving ``datetime.now(timezone.utc)`` strictly for determining which
completed UTC calendar day should be exported next:

.. code-block:: python

   from collections.abc import Callable
   from datetime import date, datetime, timedelta, timezone
   from pathlib import Path
   import time
   import pg8000


   def run_archival_loop(
       db_config: dict,
       output_dir: Path,
       exporter: Callable[[pg8000.Connection, str, date, Path], dict],
       table_name: str = "pm2_5_fields",
       poll_interval_s: float = 3600.0,
       error_cooldown_s: float = 300.0,
   ) -> None:
       last_exported_day = None
       next_check = time.monotonic()

       while True:
           now_mono = time.monotonic()
           if now_mono < next_check:
               time.sleep(next_check - now_mono)

           yesterday = (
               datetime.now(timezone.utc) - timedelta(days=1)
           ).date()

           if last_exported_day == yesterday:
               next_check = time.monotonic() + poll_interval_s
               continue

           manifest_file = (
               output_dir
               / f"purpleair_{table_name}_{yesterday.isoformat()}.manifest.json"
           )
           if manifest_file.exists():
               last_exported_day = yesterday
               next_check = time.monotonic() + poll_interval_s
               continue

           conn = None
           try:
               conn = pg8000.connect(**db_config)
               exporter(conn, table_name, yesterday, output_dir)
               last_exported_day = yesterday
               next_check = time.monotonic() + poll_interval_s
           except Exception as exc:
               print(f"Archival export failed for {yesterday}: {exc}")
               next_check = time.monotonic() + error_cooldown_s
           finally:
               if conn is not None:
                   conn.close()

📥 `Download this script: 03_run_archival_loop.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-data-logger-daily-csv-parquet-archival/03_run_archival_loop.py>`_

Checking for the existing ``.manifest.json`` file before opening a database
connection makes restarts idempotent: if the container restarts at 02:15 UTC,
it immediately sees that yesterday's archive is already complete and sleeps
until the next hourly check. You can run this loop across any subset of the 9
``purpleair_data_logger`` hypertables (such as ``pm2_5_fields`` and
``environmental_fields``).

Verifying Archived Files Before Pruning
=======================================

Once your daily manifests are safely synced to off-box storage, you can
validate archive integrity locally with ``sha256sum`` or a quick Python
check before dropping old TimescaleDB chunks:

.. code-block:: bash

   python3 -c "
   import json, hashlib, pathlib
   manifest_p = pathlib.Path('purpleair_pm2_5_fields_2026-12-17.manifest.json')
   m = json.loads(manifest_p.read_text())
   for key in ('csv_gz', 'parquet'):
       p = pathlib.Path(m[key]['file'])
       h = hashlib.sha256(p.read_bytes()).hexdigest()
       assert h == m[key]['sha256'], f'Mismatch on {p}'
   print('Verified', m['rows'], 'rows for', m['table'])
   "

Pairing deterministic UTC day boundaries on ``data_time_stamp``, allowlisted
hypertable queries, bounded ``pg8000`` batches, atomic ``os.replace()``
staging, and ``time.monotonic()`` scheduling gives your
``purpleair_data_logger`` deployment a reliable cold-storage pipeline that
scales cleanly alongside live telemetry ingestion.

Useful Links & Community
========================

* **Source Repository**:
  `carlkidcrypto/purpleair_data_logger on GitHub
  <https://github.com/carlkidcrypto/purpleair_data_logger>`_
* **PyPI Distribution**:
  `purpleair-data-logger on PyPI
  <https://pypi.org/project/purpleair-data-logger/>`_
* **Blog Index**:
  `Carlos Santos Blog Updates <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
