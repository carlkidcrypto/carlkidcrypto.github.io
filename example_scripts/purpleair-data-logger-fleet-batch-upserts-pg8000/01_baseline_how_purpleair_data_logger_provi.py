#!/usr/bin/env python3
"""Example script for: purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-fleet-batch-upserts-pg8000.html
"""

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
