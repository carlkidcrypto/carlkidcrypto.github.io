#!/usr/bin/env python3
"""Example script for: purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-fleet-batch-upserts-pg8000.html
"""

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
