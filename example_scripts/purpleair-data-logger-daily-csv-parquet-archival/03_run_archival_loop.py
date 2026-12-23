#!/usr/bin/env python3
"""Example script for: Daily CSV and Parquet Archival Exports from PurpleAir TimescaleDB
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-daily-csv-parquet-archival.html
"""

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

        yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date()

        if last_exported_day == yesterday:
            next_check = time.monotonic() + poll_interval_s
            continue

        manifest_file = (
            output_dir / f"purpleair_{table_name}_{yesterday.isoformat()}.manifest.json"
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
