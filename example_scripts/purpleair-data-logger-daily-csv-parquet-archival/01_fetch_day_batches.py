#!/usr/bin/env python3
"""Example script for: Daily CSV and Parquet Archival Exports from PurpleAir TimescaleDB
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-daily-csv-parquet-archival.html
"""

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
