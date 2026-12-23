#!/usr/bin/env python3
"""Example script for: Daily CSV and Parquet Archival Exports from PurpleAir TimescaleDB
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-daily-csv-parquet-archival.html
"""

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
                with io.TextIOWrapper(gz_bin, encoding="utf-8", newline="") as gz_text:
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
