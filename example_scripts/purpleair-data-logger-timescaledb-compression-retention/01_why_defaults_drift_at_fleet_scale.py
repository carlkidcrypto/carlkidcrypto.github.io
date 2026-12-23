#!/usr/bin/env python3
"""Example script for: TimescaleDB Compression & Retention Tuning for PurpleAir
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-timescaledb-compression-retention.html
"""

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
